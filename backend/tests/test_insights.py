from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import insights
from app.config import Settings
from app.main import create_app
from tests.conftest import make_settings


def _milk_item(client: TestClient, brand: str, region_id: int | None = None) -> dict:
    params = {"category": "dairy"}
    if region_id is not None:
        params["region_id"] = region_id
    data = client.get("/api/catalog", params=params).json()
    dairy = next(c for c in data["categories"] if c["id"] == "dairy")
    group = next(g for g in dairy["groups"] if g["name"] == "Молоко 2,5%")
    return next(item for item in group["items"] if item["brand"] == brand)


# --------------------------------------------------------------------------- #
# Движок правил
# --------------------------------------------------------------------------- #


def test_rules_engine_federal_summary():
    summary = {
        "region": None,
        "coverage": {"items_total": 310, "items_with_region_data": 0, "observations_approved": 0, "observations_pending": 0},
        "categories": [{"id": "dairy", "name": "Молочные продукты", "avg_change_vs_base_percent": None}],
        "top_spread_groups": [
            {
                "group_name": "Ванильный сахар",
                "per_base_label": "кг",
                "spread_percent": 222.22,
                "min_per_base": 1125.0,
                "max_per_base": 3625.0,
                "cheapest_brand": "Каждый день",
                "priciest_brand": "Dr. Oetker",
            }
        ],
        "top_changes": [],
    }
    result = insights.build_rules_insights(summary, None)
    titles = [item["title"] for item in result]
    assert "Выбран федеральный ориентир" in titles
    assert any("разброс" in title.lower() for title in titles)
    assert any("сэкономить" in title.lower() for title in titles)
    assert all(item["kind"] in insights.INSIGHT_KINDS for item in result)
    saving = next(item for item in result if "сэкономить" in item["title"].lower())
    assert "2 500" in saving["text"]  # 3625 − 1125


def test_rules_engine_region_with_data_and_dynamics():
    summary = {
        "region": {"id": 1, "name": "Москва"},
        "coverage": {"items_total": 310, "items_with_region_data": 2, "observations_approved": 3},
        "categories": [
            {"id": "dairy", "name": "Молочные продукты", "avg_change_vs_base_percent": -7.61},
            {"id": "eggs", "name": "Яйца", "avg_change_vs_base_percent": None},
        ],
        "top_spread_groups": [],
        "top_changes": [
            {
                "name": "Молоко 2,5% «Простоквашино»",
                "base_price": 92.0,
                "price": 85.0,
                "change_percent": -7.61,
            },
            {
                "name": "Молоко 2,5% «Домик в деревне»",
                "base_price": 105.0,
                "price": 111.0,
                "change_percent": 5.71,
            },
        ],
    }
    dynamics = {
        "dates": ["2026-12-01", "2026-12-10"],
        "series": [{"date": "2026-12-01", "index": 100.0}, {"date": "2026-12-10", "index": 95.24}],
        "changes": [
            {
                "name": "Молоко 2,5% «Простоквашино»",
                "first_price": 85.0,
                "last_price": 80.0,
                "change_percent": -5.88,
            }
        ],
    }
    result = insights.build_rules_insights(summary, dynamics)
    joined = " | ".join(item["title"] + ": " + item["text"] for item in result)
    assert "Покрытие данными по региону" in joined
    assert "2 из 310" in joined
    assert "Подешевело относительно ориентира" in joined and "Простоквашино" in joined
    assert "Подорожало относительно ориентира" in joined and "Домик в деревне" in joined
    assert "Цены снижаются" in joined and "4,76" in joined
    assert "Сильнее всего подешевел" in joined
    kinds = {item["kind"] for item in result}
    assert "positive" in kinds and "warning" in kinds and "info" in kinds
    assert all(item["kind"] in insights.INSIGHT_KINDS for item in result)


def test_rules_engine_empty_region_and_single_snapshot():
    summary = {
        "region": {"id": 77, "name": "Тестовый регион"},
        "coverage": {"items_total": 310, "items_with_region_data": 0},
        "categories": [],
        "top_spread_groups": [],
        "top_changes": [],
    }
    dynamics = {"dates": ["2026-12-16"], "series": [{"date": "2026-12-16", "index": 100.0}], "changes": []}
    result = insights.build_rules_insights(summary, dynamics)
    joined = " | ".join(item["title"] + ": " + item["text"] for item in result)
    assert "Регион пока без подтверждённых цен" in joined
    assert "История цен только начинается" in joined
    assert "16.12.2026" in joined


def test_rules_engine_flat_dynamics():
    summary = {"region": None, "coverage": {"items_total": 310, "items_with_region_data": 0}, "categories": [], "top_spread_groups": [], "top_changes": []}
    dynamics = {
        "dates": ["2026-12-01", "2026-12-16"],
        "series": [{"date": "2026-12-01", "index": 100.0}, {"date": "2026-12-16", "index": 100.0}],
        "changes": [],
    }
    result = insights.build_rules_insights(summary, dynamics)
    assert any("индекс цен не изменился" in item["text"] for item in result)


# --------------------------------------------------------------------------- #
# Разбор ответа ИИ и выбор провайдера
# --------------------------------------------------------------------------- #


def test_parse_ai_insights_handles_fences_and_prose():
    text = "```json\n" + json.dumps(
        {
            "insights": [
                {"kind": "warning", "title": "Цены растут", "text": "Индекс вырос на 2%."},
                {"kind": "unknown-kind", "title": "Второй", "text": "Текст"},
                {"kind": "info", "title": "", "text": "без заголовка — пропустить"},
            ]
        },
        ensure_ascii=False,
    ) + "\n```"
    parsed = insights.parse_ai_insights(text)
    assert len(parsed) == 2
    assert parsed[0] == {"kind": "warning", "title": "Цены растут", "text": "Индекс вырос на 2%."}
    assert parsed[1]["kind"] == "info"

    prose = 'Вот результат: {"insights": [{"kind": "positive", "title": "Ок", "text": "Всё хорошо"}]} — готово.'
    assert insights.parse_ai_insights(prose)[0]["title"] == "Ок"

    for bad in ("", "нет json", "```json\n{\"insights\": []}\n```", '{"insights": [{"title": "", "text": ""}]}'):
        with pytest.raises(ValueError):
            insights.parse_ai_insights(bad)


def test_ai_provider_configured_and_switching():
    base = dict(db_path=":memory:")
    assert insights.ai_provider_configured(Settings(**base, ai_provider="none")) is False
    assert insights.ai_provider_configured(Settings(**base, ai_provider="mock")) is True
    assert insights.ai_provider_configured(Settings(**base, ai_provider="yandex")) is False
    assert insights.ai_provider_configured(Settings(**base, ai_provider="yandex", yandex_api_key="k", yandex_folder_id="f")) is True
    assert insights.ai_provider_configured(Settings(**base, ai_provider="gigachat")) is False
    assert insights.ai_provider_configured(Settings(**base, ai_provider="gigachat", gigachat_auth_key="key")) is True

    # mock-провайдер возвращает валидные выводы
    settings = Settings(**base, ai_provider="mock")
    source, items = insights.generate_with_provider(settings, {"region": {"name": "Москва"}})
    assert source == "mock" and items and "Москва" in items[0]["text"]
    with pytest.raises(RuntimeError):
        insights.generate_with_provider(Settings(**base, ai_provider="none"), {})


# --------------------------------------------------------------------------- #
# API /api/insights: правила, кэш, TTL, mock-ИИ, откат при сбое
# --------------------------------------------------------------------------- #


def test_insights_rules_api_cache_and_ttl(client: TestClient, admin_headers: dict):
    # федеральные выводы на правилах
    first = client.get("/api/insights")
    assert first.status_code == 200
    data = first.json()
    assert data["source"] == "rules"
    assert data["cached"] is False
    assert data["region"] is None
    assert len(data["insights"]) >= 3
    assert all(item["kind"] in insights.INSIGHT_KINDS for item in data["insights"])
    assert any("федеральный ориентир" in item["title"].lower() for item in data["insights"])

    # повторный запрос берётся из кэша
    second = client.get("/api/insights").json()
    assert second["cached"] is True
    assert second["source"] == "rules"
    assert second["insights"] == data["insights"]

    # в режиме правил refresh пересобирает выводы
    refreshed = client.get("/api/insights", params={"refresh": "true"}).json()
    assert refreshed["cached"] is False

    # в кэше хранится один слой на регион (0 — федеральные)
    db = client.app.state.db
    assert db.get_insight_cache("summary", 0) is not None

    # TTL: состариваем запись кэша → выводы пересчитываются
    cached = db.get_insight_cache("summary", 0)
    old_time = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat(timespec="seconds")
    db.save_insight_cache("summary", 0, cached["source"], cached["payload_json"], old_time)
    again = client.get("/api/insights").json()
    assert again["cached"] is False

    # несуществующий регион
    assert client.get("/api/insights", params={"region_id": 999999}).status_code == 404

    # региональные выводы: после одобрения цены 92 → 85 ₽ в Москве
    item = _milk_item(client, "Простоквашино")
    obs = client.post(
        "/api/prices",
        json={"item_id": item["id"], "price": 85, "region_id": 1, "store": "Магнит"},
    ).json()["observation"]
    assert client.post(f"/api/admin/observations/{obs['id']}/approve", headers=admin_headers).status_code == 200

    moscow = client.get("/api/insights", params={"region_id": 1}).json()
    assert moscow["source"] == "rules"
    assert moscow["region"]["name"] == "Москва"
    joined = " | ".join(i["title"] + ": " + i["text"] for i in moscow["insights"])
    assert "Покрытие данными по региону" in joined
    assert "1 из 310" in joined
    assert "Подешевело относительно ориентира" in joined
    assert "Простоквашино" in joined and "92" in joined and "85" in joined
    # отдельный кэш для региона, федеральный кэш не тронут
    assert db.get_insight_cache("summary", 1) is not None
    assert db.get_insight_cache("summary", 0)["payload_json"] != db.get_insight_cache("summary", 1)["payload_json"]


def test_insights_mock_provider_and_admin_refresh(tmp_path, admin_headers: dict):
    app = create_app(make_settings(str(tmp_path / "mock.db"), ai_provider="mock"))
    with TestClient(app) as client:
        data = client.get("/api/insights", params={"region_id": 1}).json()
        assert data["source"] == "mock"
        assert data["cached"] is False
        assert any("Демо-режим ИИ" in item["title"] for item in data["insights"])

        cached = client.get("/api/insights", params={"region_id": 1}).json()
        assert cached["cached"] is True and cached["source"] == "mock"

        # обычный пользователь не может принудительно перегенерировать платный ИИ-ответ
        ignored = client.get("/api/insights", params={"region_id": 1, "refresh": "true"}).json()
        assert ignored["cached"] is True

        # админ с верным токеном — может
        refreshed = client.get(
            "/api/insights", params={"region_id": 1, "refresh": "true"}, headers=admin_headers
        ).json()
        assert refreshed["cached"] is False and refreshed["source"] == "mock"


def test_insights_fallback_to_rules_on_provider_failure(tmp_path, monkeypatch):
    app = create_app(
        make_settings(
            str(tmp_path / "fail.db"),
            ai_provider="yandex",
            yandex_api_key="fake-key",
            yandex_folder_id="fake-folder",
        )
    )

    def broken_provider(settings, facts):
        raise RuntimeError("провайдер недоступен")

    monkeypatch.setattr(insights, "generate_with_provider", broken_provider)

    with TestClient(app) as client:
        data = client.get("/api/insights", params={"region_id": 1}).json()
        assert data["source"] == "rules"
        assert data["cached"] is False
        assert len(data["insights"]) >= 1
        # результат-откат тоже кэшируется, чтобы не дёргать недоступный сервис на каждый запрос
        again = client.get("/api/insights", params={"region_id": 1}).json()
        assert again["cached"] is True and again["source"] == "rules"


def test_insights_yandex_without_keys_uses_rules(tmp_path):
    app = create_app(make_settings(str(tmp_path / "nokey.db"), ai_provider="yandex"))
    with TestClient(app) as client:
        data = client.get("/api/insights").json()
        assert data["source"] == "rules"
