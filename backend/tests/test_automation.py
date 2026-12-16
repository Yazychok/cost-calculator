from __future__ import annotations

import io
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app import automation, importer
from app.config import Settings
from app.db import Database
from app.main import create_app
from tests.conftest import BACKEND_DIR, make_settings


def _milk_group(client: TestClient, region_id: int | None = None) -> dict:
    params = {"category": "dairy"}
    if region_id is not None:
        params["region_id"] = region_id
    data = client.get("/api/catalog", params=params).json()
    dairy = next(c for c in data["categories"] if c["id"] == "dairy")
    return next(g for g in dairy["groups"] if g["name"] == "Молоко 2,5%")


def _milk_item(client: TestClient, brand: str, region_id: int | None = None) -> dict:
    return next(i for i in _milk_group(client, region_id)["items"] if i["brand"] == brand)


def _submit(client: TestClient, **payload):
    return client.post("/api/prices", json=payload)


# --------------------------------------------------------------------------- #
# Правила авто-модерации
# --------------------------------------------------------------------------- #


def test_moderate_price_rules():
    # в пределах ±15% от текущей цены — автоодобрение
    status, note = automation.moderate_price(85, base_price=92, reference_price=92, auto_moderate=True)
    assert status == "approved" and "в пределах" in note
    status, _ = automation.moderate_price(80.5, base_price=92, reference_price=92, auto_moderate=True)  # -12.5%
    assert status == "approved"
    status, _ = automation.moderate_price(105.8, base_price=92, reference_price=92, auto_moderate=True)  # +15%
    assert status == "approved"

    # заметное отклонение — на ручную проверку
    status, note = automation.moderate_price(70, base_price=92, reference_price=92, auto_moderate=True)  # -23.9%
    assert status == "pending" and "ручная проверка" in note
    status, _ = automation.moderate_price(120, base_price=92, reference_price=92, auto_moderate=True)  # +30.4%
    assert status == "pending"

    # явно недостоверные цены — автоотклонение
    status, note = automation.moderate_price(1000, base_price=92, reference_price=92, auto_moderate=True)
    assert status == "rejected" and "недостоверно" in note
    status, _ = automation.moderate_price(1, base_price=92, reference_price=92, auto_moderate=True)
    assert status == "rejected"

    # сравнение идёт с текущей ценой региона, а не только с базовой
    status, _ = automation.moderate_price(70, base_price=92, reference_price=70, auto_moderate=True)
    assert status == "approved"

    # выключенная авто-модерация — всегда pending
    status, note = automation.moderate_price(85, base_price=92, reference_price=92, auto_moderate=False)
    assert status == "pending" and note is None


def test_auto_moderation_via_api(tmp_path):
    app = create_app(make_settings(str(tmp_path / "auto.db"), auto_moderate=True))
    admin = {"X-Admin-Token": "secret-token"}
    with TestClient(app) as client:
        item = _milk_item(client, "Простоквашино")
        assert item["price"] == 92.0

        # 1. Небольшое отклонение (−7,6%) — сразу одобрено и учтено в каталоге
        r = _submit(client, item_id=item["id"], price=85, region_id=1, store="Магнит")
        assert r.status_code == 201
        body = r.json()
        assert body["observation"]["status"] == "approved"
        assert "Автомодерация" in body["observation"]["moderation_note"]
        assert body["observation"]["reviewed_at"] is None
        assert "учтена" in body["message"]
        current = _milk_item(client, "Простоквашино", region_id=1)
        assert current["price"] == 85.0 and current["price_source"] == "user"

        # 2. Следующая цена сравнивается уже с 85 ₽: 72 ₽ → −15,3% → на ручную проверку
        r = _submit(client, item_id=item["id"], price=72, region_id=1)
        body = r.json()
        assert body["observation"]["status"] == "pending"
        assert "ручная проверка" in body["observation"]["moderation_note"]
        assert "модерацию" in body["message"]
        assert _milk_item(client, "Простоквашино", region_id=1)["price"] == 85.0

        # 3. Недостоверно высокая цена — автоотклонение
        r = _submit(client, item_id=item["id"], price=5000, region_id=1)
        body = r.json()
        assert body["observation"]["status"] == "rejected"
        assert "недостоверно" in body["observation"]["moderation_note"]
        assert _milk_item(client, "Простоквашино", region_id=1)["price"] == 85.0

        stats = client.get("/api/admin/stats", headers=admin).json()
        assert stats["observations"] == {"pending": 1, "approved": 1, "rejected": 1, "total": 3}

        # ручная модерация по-прежнему может одобрить или отклонить pending-заявку
        pending = client.get("/api/admin/observations", params={"status": "pending"}, headers=admin).json()
        pending_id = pending["observations"][0]["id"]
        assert client.post(f"/api/admin/observations/{pending_id}/approve", headers=admin).status_code == 200
        assert _milk_item(client, "Простоквашино", region_id=1)["price"] == 72.0


# --------------------------------------------------------------------------- #
# Снимки цен и динамика
# --------------------------------------------------------------------------- #


def test_snapshots_and_dynamics(client: TestClient, admin_headers: dict):
    item = _milk_item(client, "Простоквашино")
    today = datetime.now(ZoneInfo("Europe/Moscow")).date().isoformat()

    # без токена снимки недоступны
    assert client.post("/api/admin/snapshots").status_code == 401
    assert client.get("/api/admin/snapshots").status_code == 401
    assert client.post("/api/admin/snapshots", params={"date": "2026-13-40"}, headers=admin_headers).status_code == 422

    # 1. Цена 85 ₽ (наблюдение от 1 декабря), одобряем, снимаем снимок на 1 декабря
    obs_old = _submit(client, item_id=item["id"], price=85, region_id=1, observed_at="2026-12-01T10:00:00Z").json()["observation"]
    assert client.post(f"/api/admin/observations/{obs_old['id']}/approve", headers=admin_headers).status_code == 200

    snap1 = client.post("/api/admin/snapshots", params={"date": "2026-12-01"}, headers=admin_headers)
    assert snap1.status_code == 200
    s1 = snap1.json()["snapshot"]
    assert s1["date"] == "2026-12-01"
    assert s1["federal_items"] == 310
    assert s1["regions"] == 1 and s1["region_rows"] == 1
    assert s1["total_rows"] == 311

    # 2. Новая цена 80 ₽ (наблюдение от 10 декабря), одобряем, снимок на 15 декабря
    obs_new = _submit(client, item_id=item["id"], price=80, region_id=1, observed_at="2026-12-10T10:00:00Z").json()["observation"]
    assert client.post(f"/api/admin/observations/{obs_new['id']}/approve", headers=admin_headers).status_code == 200
    snap2 = client.post("/api/admin/snapshots", params={"date": "2026-12-15"}, headers=admin_headers).json()["snapshot"]
    assert snap2["regions"] == 1 and snap2["region_rows"] == 1

    # повторный снимок на ту же дату не плодит дубли
    before = client.get("/api/admin/snapshots", headers=admin_headers).json()["snapshots"]
    again = client.post("/api/admin/snapshots", params={"date": "2026-12-15"}, headers=admin_headers).json()["snapshot"]
    assert again["total_rows"] == snap2["total_rows"]
    after = client.get("/api/admin/snapshots", headers=admin_headers).json()
    assert after["total"] == len(before)
    dates = {row["snapshot_date"]: row for row in after["snapshots"]}
    assert dates["2026-12-01"]["federal_rows"] == 310 and dates["2026-12-01"]["regions_count"] == 1
    assert dates["2026-12-15"]["items_count"] == 310
    assert dates["2026-12-15"]["rows_count"] == 311
    # повторный снимок на ту же дату перезаписал строки, а не добавил дубли
    assert client.get("/api/health").json()["counts"]["price_snapshots"] == 622

    # динамика по региону: 85 → 80 ₽/л (индекс 94,12), изменение −5,88%
    dyn = client.get("/api/analytics/dynamics", params={"region_id": 1, "days": 365}).json()
    assert dyn["region"]["name"] == "Москва"
    assert dyn["dates"] == ["2026-12-01", "2026-12-15"]
    assert [s["date"] for s in dyn["series"]] == ["2026-12-01", "2026-12-15"]
    assert dyn["series"][0]["index"] == 100.0
    assert dyn["series"][1]["index"] == round(80 / 85 * 100, 2)
    assert dyn["items_tracked"] == 1
    assert len(dyn["changes"]) == 1
    change = dyn["changes"][0]
    assert change["item_id"] == item["id"]
    assert change["first_price"] == 85.0 and change["last_price"] == 80.0
    assert change["change_percent"] == round((80 - 85) / 85 * 100, 2)
    assert change["per_base_label"] == "л"

    # федеральная динамика: базовые цены не менялись — индекс 100 на обеих датах, изменений нет
    fed = client.get("/api/analytics/dynamics", params={"days": 365}).json()
    assert fed["region"] is None
    assert fed["dates"] == ["2026-12-01", "2026-12-15"]
    assert [s["index"] for s in fed["series"]] == [100.0, 100.0]
    assert fed["changes"] == []

    # без снимков (свежий регион) — пустая динамика без ошибок
    empty = client.get("/api/analytics/dynamics", params={"region_id": 1624}).json()
    assert empty["dates"] == [] and empty["series"] == [] and empty["changes"] == []

    assert client.get("/api/analytics/dynamics", params={"region_id": 999999}).status_code == 404
    assert client.get("/api/analytics/dynamics", params={"days": 0}).status_code == 422


# --------------------------------------------------------------------------- #
# Резервные копии и ежедневный цикл
# --------------------------------------------------------------------------- #


def test_backup_and_daily_automation(tmp_path):
    db_path = str(tmp_path / "auto.db")
    settings: Settings = make_settings(db_path, automation_enabled=True, backup_dir=str(tmp_path / "backups"))
    app = create_app(settings)
    admin = {"X-Admin-Token": "secret-token"}

    with TestClient(app) as client:
        assert client.post("/api/admin/backup").status_code == 401
        created = client.post("/api/admin/backup", headers=admin)
        assert created.status_code == 200
        backup = created.json()["backup"]
        assert backup["filename"].startswith("app-") and backup["filename"].endswith(".db")
        assert backup["size_bytes"] > 0

        listed = client.get("/api/admin/backups", headers=admin).json()
        # как минимум ручная копия (плюс копия, созданная фоновым циклом при старте)
        assert listed["total"] >= 1
        assert any(item["filename"] == backup["filename"] for item in listed["backups"])

        backup_file = tmp_path / "backups" / backup["filename"]
        assert backup_file.is_file()
        con = sqlite3.connect(str(backup_file))
        try:
            (items_count,) = con.execute("SELECT COUNT(*) FROM catalog_items").fetchone()
            (regions_count,) = con.execute("SELECT COUNT(*) FROM regions").fetchone()
        finally:
            con.close()
        assert items_count == 310 and regions_count == 89

        # сервер работал с automation_enabled=True: фоновый цикл уже сделал снимок и копию за сегодня
        today = datetime.now(ZoneInfo("Europe/Moscow")).date().isoformat()
        snapshots = client.get("/api/admin/snapshots", headers=admin).json()["snapshots"]
        assert any(row["snapshot_date"] == today for row in snapshots)
        assert client.get("/api/analytics/dynamics").json()["dates"][-1] == today

    # ротация копий: храним только keep последних
    for i in range(4):
        automation.create_backup(db_path, str(tmp_path / "backups"), keep=2, now=datetime(2026, 12, 16, 10, 0, i))
    kept = automation.list_backups(str(tmp_path / "backups"))
    assert len(kept) == 2
    assert kept[0]["filename"] == "app-20261216-100003.db"
    assert kept[1]["filename"] == "app-20261216-100002.db"


def test_run_daily_automation_is_idempotent(tmp_path):
    db_path = str(tmp_path / "daily.db")
    db = Database(db_path)
    db.init_schema()
    db.seed_regions(BACKEND_DIR / "data" / "regions.json")
    db.seed_catalog(BACKEND_DIR / "data" / "catalog.json")
    settings = make_settings(db_path, automation_enabled=True, backup_dir=str(tmp_path / "backups"))

    now = datetime(2026, 12, 16, 9, 0, tzinfo=ZoneInfo("Europe/Moscow"))
    first = automation.run_daily_automation(db, settings, now=now)
    assert first["date"] == "2026-12-16"
    assert first["snapshot_created"] is True
    assert first["snapshot"]["federal_items"] == 310
    assert first["backup_created"] is True
    assert first["backup"]["filename"].startswith("app-20261216-")

    second = automation.run_daily_automation(db, settings, now=now)
    assert second["snapshot_created"] is False
    assert second["backup_created"] is False

    # на следующий день создаются новые снимок и копия
    next_day = datetime(2026, 12, 17, 9, 5, tzinfo=ZoneInfo("Europe/Moscow"))
    third = automation.run_daily_automation(db, settings, now=next_day)
    assert third["snapshot_created"] is True and third["snapshot"]["date"] == "2026-12-17"
    assert third["backup_created"] is True and third["backup"]["filename"].startswith("app-20261217-")
    assert len(db.list_snapshots()) == 2


# --------------------------------------------------------------------------- #
# Импорт прайсов CSV / Excel
# --------------------------------------------------------------------------- #


def test_import_csv_preview_and_apply(client: TestClient, admin_headers: dict):
    kat = _milk_item(client, "Каждый день")        # 79 ₽
    kras = _milk_item(client, "Красная цена")       # 72 ₽
    csv_text = (
        "external_id;price;store;note\n"
        f"{kat['external_id']};70;Пятёрочка;акция недели\n"
        f"{kras['external_id']};77,5;Магнит;\n"
        "no-such-item;50;Магнит;битая строка\n"
        f"{kat['external_id']};abc;Магнит;не число\n"
    )
    files = {"file": ("prices.csv", csv_text.encode("utf-8-sig"), "text/csv")}

    # без токена — нельзя
    assert client.post("/api/admin/import/prices", files=files).status_code == 401
    # регион не выбран и в файле его нет → все строки с ошибкой региона
    no_region = client.post(
        "/api/admin/import/prices", params={"mode": "preview"}, files=files, headers=admin_headers
    ).json()
    assert no_region["valid_rows"] == 0 and no_region["errors_count"] == 4
    assert "регион" in no_region["errors"][0]["error"].lower()
    # неизвестный регион в параметрах
    assert client.post(
        "/api/admin/import/prices", params={"region_id": 999999}, files=files, headers=admin_headers
    ).status_code == 422
    # неподдерживаемый тип файла
    bad_file = {"file": ("prices.pdf", b"%PDF-1.4", "application/pdf")}
    assert client.post("/api/admin/import/prices", files=bad_file, headers=admin_headers).status_code == 422

    # предпросмотр: 2 валидные строки, 2 ошибки; в БД ничего не записано
    preview = client.post(
        "/api/admin/import/prices",
        params={"mode": "preview", "region_id": 1, "store": "Лента"},
        files=files,
        headers=admin_headers,
    )
    assert preview.status_code == 200
    data = preview.json()
    assert data["mode"] == "preview"
    assert data["total_rows"] == 4 and data["valid_rows"] == 2 and data["created"] == 0
    assert data["errors_count"] == 2
    error_rows = {e["row"]: e["error"] for e in data["errors"]}
    assert set(error_rows) == {4, 5}
    assert "не найден" in error_rows[4] and "числом" in error_rows[5]
    assert data["sample"][0]["item_name"] == "Молоко 2,5% «Каждый день»"
    assert data["sample"][0]["price"] == 70.0
    assert data["sample"][1]["price"] == 77.5
    # у первой строки магазин из файла («Пятёрочка»), у второй — из формы («Лента»)
    assert _milk_item(client, "Каждый день")["price"] == 79.0
    assert client.get("/api/analytics/summary", params={"region_id": 1}).json()["coverage"]["items_with_region_data"] == 0

    # загрузка: создаются одобренные наблюдения source='manual'
    applied = client.post(
        "/api/admin/import/prices",
        params={"mode": "apply", "region_id": 1, "store": "Лента"},
        files=files,
        headers=admin_headers,
    )
    assert applied.status_code == 200
    result = applied.json()
    assert result["valid_rows"] == 2 and result["created"] == 2 and result["errors_count"] == 2

    # каталог и аналитика Москвы обновились
    kat_msk = _milk_item(client, "Каждый день", region_id=1)
    assert kat_msk["price"] == 70.0 and kat_msk["price_source"] == "user"
    kras_msk = _milk_item(client, "Красная цена", region_id=1)
    assert kras_msk["price"] == 77.5 and kras_msk["price_source"] == "user"
    summary = client.get("/api/analytics/summary", params={"region_id": 1}).json()
    assert summary["coverage"]["items_with_region_data"] == 2
    assert summary["coverage"]["observations_approved"] == 2

    obs_list = client.get("/api/admin/observations", params={"status": "approved"}, headers=admin_headers).json()
    assert obs_list["total"] == 2
    obs = next(o for o in obs_list["observations"] if o["item_id"] == kat["id"])
    assert obs["source"] == "manual"
    assert obs["store"] == "Пятёрочка"
    assert obs["moderation_note"] == "Импорт прайса: prices.csv"


def test_import_xlsx(client: TestClient, admin_headers: dict):
    item = _milk_item(client, "Простоквашино")
    wb = Workbook()
    ws = wb.active
    ws.append(["item_id", "price", "observed_at", "note"])
    ws.append([item["id"], 89, "2026-12-15T10:00:00Z", "из Excel"])
    ws.append([999999, 50, "2026-12-15", "неизвестный товар"])
    buf = io.BytesIO()
    wb.save(buf)
    content = buf.getvalue()

    files = {"file": ("price-list.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    preview = client.post(
        "/api/admin/import/prices",
        params={"mode": "preview", "region_id": 1},
        files=files,
        headers=admin_headers,
    ).json()
    assert preview["total_rows"] == 2 and preview["valid_rows"] == 1 and preview["errors_count"] == 1
    assert preview["sample"][0]["price"] == 89.0
    assert preview["sample"][0]["observed_at"].startswith("2026-12-15")

    applied = client.post(
        "/api/admin/import/prices",
        params={"mode": "apply", "region_id": 1, "store": "ВкусВилл"},
        files=files,
        headers=admin_headers,
    ).json()
    assert applied["created"] == 1
    current = _milk_item(client, "Простоквашино", region_id=1)
    assert current["price"] == 89.0 and current["price_source"] == "user"
    assert current["store"] == "ВкусВилл"


def test_importer_file_errors():
    for content, message in [
        (b"", "пуст"),
        (b"a;b;c\n1;2;3\n", "заголовки"),
        ("external_id;name\ncat-dairy-0-0;Молоко\n".encode("utf-8"), "price"),
    ]:
        with pytest.raises(importer.ImportFileError) as exc_info:
            importer.parse_price_file("file.csv", content)
        assert message in str(exc_info.value).lower()

    # файл только с заголовком — не ошибка, просто 0 строк
    assert importer.parse_price_file("file.csv", b"external_id;price\n") == []
    with pytest.raises(importer.ImportFileError):
        importer.parse_price_file("file.pdf", b"abc")
