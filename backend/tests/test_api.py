from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import ADMIN_TOKEN, ROOT_DIR, make_settings


# --------------------------------------------------------------------------- #
# Вспомогательные функции
# --------------------------------------------------------------------------- #


def _milk_group(client: TestClient, region_id: int | None = None) -> dict:
    params = {"category": "dairy"}
    if region_id is not None:
        params["region_id"] = region_id
    data = client.get("/api/catalog", params=params).json()
    dairy = next(c for c in data["categories"] if c["id"] == "dairy")
    return next(g for g in dairy["groups"] if g["name"] == "Молоко 2,5%")


def _milk_item(client: TestClient, brand: str, region_id: int | None = None) -> dict:
    group = _milk_group(client, region_id)
    return next(item for item in group["items"] if item["brand"] == brand)


def _submit(client: TestClient, **payload) -> dict:
    response = client.post("/api/prices", json=payload)
    assert response.status_code == 201, response.text
    return response.json()["observation"]


# --------------------------------------------------------------------------- #
# Справочники и каталог
# --------------------------------------------------------------------------- #


def test_health_and_seed(client: TestClient):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    counts = body["counts"]
    assert counts["regions"] == 89
    assert counts["cities"] >= 10000
    assert counts["catalog_groups"] == 100
    assert counts["catalog_items"] == 310
    assert counts["price_observations"] == 0


def test_regions_and_cities(client: TestClient):
    regions = client.get("/api/regions").json()
    assert regions["total"] == 89
    names = [r["name"] for r in regions["regions"]]
    assert "Москва" in names
    assert "Московская область" in names
    assert names == sorted(names, key=str.lower)

    moscow = next(r for r in regions["regions"] if r["name"] == "Москва")
    assert moscow["id"] == 1
    assert moscow["cities_count"] == 1

    tatarstan = client.get("/api/regions/1624/cities").json()
    assert tatarstan["region"]["name"] == "Республика Татарстан"
    assert tatarstan["total"] == len(tatarstan["cities"]) > 100

    filtered = client.get("/api/regions/1624/cities", params={"q": "казан"}).json()
    assert any(c["name"] == "Казань" for c in filtered["cities"])
    assert all("казан" in c["name"].lower() for c in filtered["cities"])

    assert client.get("/api/regions/999999/cities").status_code == 404


def test_catalog_structure_and_units(client: TestClient):
    data = client.get("/api/catalog").json()
    assert data["region"] is None
    assert data["total_items"] == 310
    assert len(data["categories"]) == 14
    assert sum(len(c["groups"]) for c in data["categories"]) == 100
    # порядок категорий сохраняется как в каталоге
    assert data["categories"][0]["id"] == "dairy"

    milk = _milk_group(client)
    assert len(milk["items"]) == 10

    cheapest = milk["items"][0]
    assert cheapest["brand"] == "Красная цена"
    assert cheapest["price"] == 72.0
    assert cheapest["base_price"] == 72.0
    assert cheapest["price_source"] == "catalog"
    assert cheapest["price_updated_at"] is None
    assert cheapest["unit"] == "l"
    assert cheapest["per_base_label"] == "л"
    assert cheapest["per_base_price"] == 72.0
    assert cheapest["per100_price"] == 7.2
    assert cheapest["per100_label"] == "100 мл"
    assert cheapest["change_percent"] == 0.0

    # дешёвая упаковка 0,9 л не выгоднее по литру
    my_price = next(i for i in milk["items"] if i["brand"] == "Моя цена")
    assert my_price["pack_label"] == "0,9 л"
    assert my_price["price"] == 74.0
    assert abs(my_price["per_base_price"] - 74 / 0.9) < 0.001
    assert my_price["per_base_price"] > cheapest["per_base_price"]

    prices = [i["per_base_price"] for i in milk["items"]]
    assert prices == sorted(prices)
    assert milk["items"][-1]["brand"] == "ВкусВилл"


def test_catalog_filters(client: TestClient):
    dairy = client.get("/api/catalog", params={"category": "dairy"}).json()
    assert dairy["total_items"] == 66

    found = client.get("/api/catalog", params={"q": "простоквашино"}).json()
    assert found["total_items"] == 13
    for category in found["categories"]:
        for group in category["groups"]:
            for item in group["items"]:
                assert "простоквашино" in item["name"].lower()

    assert client.get("/api/catalog", params={"q": "несуществующий товар"}).json()["total_items"] == 0
    assert client.get("/api/catalog", params={"region_id": 999999}).status_code == 404


def test_catalog_item_units_kg_and_pcs(client: TestClient):
    data = client.get("/api/catalog", params={"category": "eggs"}).json()
    eggs = data["categories"][0]["groups"][0]["items"]
    first = eggs[0]  # Каждый день, 10 шт, 89 ₽? отсортировано по цене за шт
    assert first["unit"] == "pcs"
    assert first["per_base_label"] == "шт"
    assert first["per100_price"] is None
    assert first["per100_label"] is None
    assert first["per_base_price"] == first["price"] / 10

    baking = client.get("/api/catalog", params={"category": "baking"}).json()
    flour_group = next(g for g in baking["categories"][0]["groups"] if g["name"] == "Мука пшеничная")
    flour = next(i for i in flour_group["items"] if i["brand"] == "Каждый день")
    assert flour["unit"] == "kg"
    assert flour["pack_amount"] == 2.0
    assert flour["per_base_price"] == 54.5  # 109 ₽ / 2 кг
    assert flour["per_base_label"] == "кг"
    assert flour["per100_price"] == 5.45


# --------------------------------------------------------------------------- #
# Аналитика без региональных данных
# --------------------------------------------------------------------------- #


def test_group_analytics_federal(client: TestClient):
    milk = _milk_group(client)
    response = client.get(f"/api/analytics/groups/{milk['id']}")
    assert response.status_code == 200
    data = response.json()
    assert data["region"] is None
    assert data["group"]["name"] == "Молоко 2,5%"

    stats = data["stats"]
    assert stats["count"] == 10
    assert stats["with_region_data"] == 0
    assert stats["cheapest_brand"] == "Красная цена"
    assert stats["priciest_brand"] == "ВкусВилл"
    assert stats["min_per_base"] == 72.0
    assert stats["max_per_base"] == 125.0
    assert stats["median_per_base"] == 93.5
    assert stats["per_base_label"] == "л"
    assert stats["spread_percent"] == round((125 - 72) / 72 * 100, 2)
    assert stats["cheapest_item_id"] == data["items"][0]["id"]
    assert stats["priciest_item_id"] == data["items"][-1]["id"]

    prices = [item["per_base_price"] for item in data["items"]]
    assert prices == sorted(prices)

    assert client.get("/api/analytics/groups/999999").status_code == 404
    assert client.get(f"/api/analytics/groups/{milk['id']}", params={"region_id": 999999}).status_code == 404


def test_summary_federal(client: TestClient):
    data = client.get("/api/analytics/summary").json()
    assert data["region"] is None

    coverage = data["coverage"]
    assert coverage["items_total"] == 310
    assert coverage["items_with_region_data"] == 0
    assert coverage["observations_approved"] == 0
    assert coverage["observations_pending"] == 0
    assert coverage["regions_with_data"] == 0

    assert len(data["categories"]) == 14
    for category in data["categories"]:
        assert category["items"] > 0
        assert category["items_with_region_data"] == 0
        assert category["avg_change_vs_base_percent"] is None
    dairy = next(c for c in data["categories"] if c["id"] == "dairy")
    assert dairy["items"] == 66
    assert dairy["groups_count"] == 14
    assert dairy["avg_spread_percent"] is not None and dairy["avg_spread_percent"] > 0
    eggs = next(c for c in data["categories"] if c["id"] == "eggs")
    assert eggs["items"] == 10

    top = data["top_spread_groups"]
    assert len(top) == 10
    spreads = [g["spread_percent"] for g in top]
    assert spreads == sorted(spreads, reverse=True)
    assert top[0]["group_name"] == "Ванильный сахар"
    assert top[0]["spread_percent"] == 222.22
    for group in top:
        assert group["spread_percent"] > 0
        assert group["min_per_base"] <= group["max_per_base"]
        assert group["cheapest_brand"] and group["priciest_brand"]

    assert data["top_changes"] == []


# --------------------------------------------------------------------------- #
# Наблюдения цен: модерация и влияние на каталог/аналитику
# --------------------------------------------------------------------------- #


def test_price_submission_moderation_and_effect(client: TestClient, admin_headers: dict):
    milk = _milk_group(client)
    group_id = milk["id"]
    prostokvashino = next(i for i in milk["items"] if i["brand"] == "Простоквашино")
    item_id = prostokvashino["id"]
    base_price = prostokvashino["price"]
    assert base_price == 92.0

    response = client.post(
        "/api/prices",
        json={"item_id": item_id, "price": 85, "region_id": 1, "store": "Магнит", "note": "акция"},
    )
    assert response.status_code == 201
    payload = response.json()
    assert "модерацию" in payload["message"]
    obs = payload["observation"]
    assert obs["status"] == "pending"
    assert obs["source"] == "user"
    assert obs["item_name"] == "Молоко 2,5% «Простоквашино»"
    assert obs["region_name"] == "Москва"
    assert obs["city_name"] is None
    assert obs["store"] == "Магнит"
    assert obs["reviewed_at"] is None
    obs_id = obs["id"]

    # до модерации цена не влияет ни на каталог, ни на аналитику
    pending_item = next(i for i in _milk_group(client, region_id=1)["items"] if i["id"] == item_id)
    assert pending_item["price"] == 92.0 and pending_item["price_source"] == "catalog"
    summary = client.get("/api/analytics/summary", params={"region_id": 1}).json()
    assert summary["coverage"]["items_with_region_data"] == 0
    assert summary["coverage"]["observations_pending"] == 1
    assert summary["coverage"]["observations_approved"] == 0
    assert summary["top_changes"] == []

    # без токена и с неверным токеном админка недоступна
    assert client.get("/api/admin/observations").status_code == 401
    assert client.get("/api/admin/observations", headers={"X-Admin-Token": "wrong"}).status_code == 401
    assert client.post(f"/api/admin/observations/{obs_id}/approve").status_code == 401
    assert client.post("/api/admin/observations/999999/approve", headers=admin_headers).status_code == 404

    pending = client.get("/api/admin/observations", params={"status": "pending"}, headers=admin_headers).json()
    assert pending["total"] == 1
    assert pending["observations"][0]["id"] == obs_id

    approved = client.post(f"/api/admin/observations/{obs_id}/approve", headers=admin_headers)
    assert approved.status_code == 200
    approved_obs = approved.json()["observation"]
    assert approved_obs["status"] == "approved"
    assert approved_obs["reviewed_at"] is not None

    # повторная обработка уже обработанного наблюдения — 409
    assert client.post(f"/api/admin/observations/{obs_id}/approve", headers=admin_headers).status_code == 409
    assert client.post(f"/api/admin/observations/{obs_id}/reject", headers=admin_headers).status_code == 409

    # в Москве теперь цена 85 ₽/л, в Татарстане — базовая 92 ₽/л
    moscow_group = _milk_group(client, region_id=1)
    moscow_item = next(i for i in moscow_group["items"] if i["id"] == item_id)
    assert moscow_item["price"] == 85.0
    assert moscow_item["base_price"] == 92.0
    assert moscow_item["price_source"] == "user"
    assert moscow_item["store"] == "Магнит"
    assert moscow_item["city_name"] is None
    assert moscow_item["per_base_price"] == 85.0
    assert moscow_item["per100_price"] == 8.5
    assert moscow_item["price_updated_at"] is not None
    expected_change = round((85 - 92) / 92 * 100, 2)
    assert moscow_item["change_percent"] == expected_change

    # сортировка по цене за литр пересчиталась: 85 ₽/л — между «Моя цена» (82,22) и «Село Зелёное» (89)
    brands = [i["brand"] for i in moscow_group["items"]]
    assert brands[:2] == ["Красная цена", "Каждый день"]
    assert brands.index("Простоквашино") == 3
    assert brands.index("Простоквашино") < brands.index("Село Зелёное")

    tatarstan_group = _milk_group(client, region_id=1624)
    tatarstan_item = next(i for i in tatarstan_group["items"] if i["id"] == item_id)
    assert tatarstan_item["price"] == 92.0 and tatarstan_item["price_source"] == "catalog"

    # сводная аналитика Москвы
    summary = client.get("/api/analytics/summary", params={"region_id": 1}).json()
    assert summary["region"]["name"] == "Москва"
    coverage = summary["coverage"]
    assert coverage["items_total"] == 310
    assert coverage["items_with_region_data"] == 1
    assert coverage["observations_approved"] == 1
    assert coverage["observations_pending"] == 0
    assert coverage["regions_with_data"] == 1

    dairy = next(c for c in summary["categories"] if c["id"] == "dairy")
    assert dairy["items_with_region_data"] == 1
    assert dairy["avg_change_vs_base_percent"] == expected_change
    eggs = next(c for c in summary["categories"] if c["id"] == "eggs")
    assert eggs["avg_change_vs_base_percent"] is None

    assert len(summary["top_changes"]) == 1
    change = summary["top_changes"][0]
    assert change["item_id"] == item_id
    assert change["price"] == 85.0 and change["base_price"] == 92.0
    assert change["change_percent"] == expected_change

    # аналитика группы с учётом региона
    group_data = client.get(f"/api/analytics/groups/{group_id}", params={"region_id": 1}).json()
    assert group_data["region"]["name"] == "Москва"
    assert group_data["stats"]["with_region_data"] == 1
    assert group_data["stats"]["cheapest_brand"] == "Красная цена"
    assert group_data["stats"]["min_per_base"] == 72.0
    assert group_data["stats"]["max_per_base"] == 125.0
    regional_items = {i["id"]: i for i in group_data["items"]}
    assert regional_items[item_id]["price"] == 85.0
    assert regional_items[item_id]["price_source"] == "user"


def test_latest_observation_wins(client: TestClient, admin_headers: dict):
    item = _milk_item(client, "Простоквашино")
    older = _submit(client, item_id=item["id"], price=80, region_id=1, observed_at="2026-12-01T10:00:00Z")
    newer = _submit(client, item_id=item["id"], price=88, region_id=1, observed_at="2026-12-10T10:00:00Z")
    for obs in (newer, older):  # одобряем в «неправильном» порядке — важно observed_at, а не порядок модерации
        assert client.post(f"/api/admin/observations/{obs['id']}/approve", headers=admin_headers).status_code == 200

    current = next(i for i in _milk_group(client, region_id=1)["items"] if i["id"] == item["id"])
    assert current["price"] == 88.0
    assert current["price_updated_at"].startswith("2026-12-10")

    summary = client.get("/api/analytics/summary", params={"region_id": 1}).json()
    # два одобренных наблюдения по одному товару, но товар с региональной ценой один
    assert summary["coverage"]["observations_approved"] == 2
    assert summary["coverage"]["items_with_region_data"] == 1


def test_city_derives_region_reject_and_validation(client: TestClient, admin_headers: dict):
    cities = client.get("/api/regions/1624/cities", params={"q": "Казань"}).json()["cities"]
    kazan = next(c for c in cities if c["name"] == "Казань")
    item = _milk_item(client, "Каждый день")

    # указываем только город — регион определяется автоматически
    obs = _submit(client, item_id=item["id"], price=70, city_id=kazan["id"], store="Пятёрочка")
    assert obs["region_id"] == 1624
    assert obs["region_name"] == "Республика Татарстан"
    assert obs["city_name"] == "Казань"

    # несоответствие города и региона
    bad = client.post("/api/prices", json={"item_id": item["id"], "price": 70, "city_id": kazan["id"], "region_id": 1})
    assert bad.status_code == 422
    # не указан ни регион, ни город
    assert client.post("/api/prices", json={"item_id": item["id"], "price": 70}).status_code == 422
    # неизвестные сущности
    assert client.post("/api/prices", json={"item_id": 999999, "price": 70, "region_id": 1}).status_code == 404
    assert client.post("/api/prices", json={"item_id": item["id"], "price": 70, "region_id": 999999}).status_code == 422
    assert client.post("/api/prices", json={"item_id": item["id"], "price": 70, "city_id": 99999999}).status_code == 422
    # некорректная цена и дата из будущего
    assert client.post("/api/prices", json={"item_id": item["id"], "price": 0, "region_id": 1}).status_code == 422
    assert client.post("/api/prices", json={"item_id": item["id"], "price": -5, "region_id": 1}).status_code == 422
    assert client.post(
        "/api/prices",
        json={"item_id": item["id"], "price": 70, "region_id": 1, "observed_at": "2999-01-01T00:00:00Z"},
    ).status_code == 422
    # пустые поля очищаются
    obs_clean = _submit(client, item_id=item["id"], price=71, region_id=1, store="   ", note="  ")
    assert obs_clean["store"] is None and obs_clean["note"] is None

    # отклонение заявки
    rejected = client.post(f"/api/admin/observations/{obs['id']}/reject", headers=admin_headers)
    assert rejected.status_code == 200
    assert rejected.json()["observation"]["status"] == "rejected"

    summary = client.get("/api/analytics/summary", params={"region_id": 1624}).json()
    assert summary["coverage"]["observations_approved"] == 0
    assert summary["coverage"]["observations_pending"] == 0
    assert summary["coverage"]["items_with_region_data"] == 0
    assert summary["coverage"]["regions_with_data"] == 0

    rejected_list = client.get(
        "/api/admin/observations", params={"status": "rejected"}, headers=admin_headers
    ).json()
    assert rejected_list["total"] == 1
    assert rejected_list["observations"][0]["id"] == obs["id"]


def test_auto_approve_mode(tmp_path):
    app = create_app(make_settings(str(tmp_path / "auto.db"), auto_approve=True))
    with TestClient(app) as client:
        item = _milk_item(client, "Простоквашино")
        obs = _submit(client, item_id=item["id"], price=85, region_id=1)
        assert obs["status"] == "approved"
        current = next(i for i in _milk_group(client, region_id=1)["items"] if i["id"] == item["id"])
        assert current["price"] == 85.0 and current["price_source"] == "user"


# --------------------------------------------------------------------------- #
# Раздача фронтенда
# --------------------------------------------------------------------------- #


def test_frontend_served_and_backend_hidden(tmp_path):
    app = create_app(make_settings(str(tmp_path / "front.db"), frontend_dir=str(ROOT_DIR)))
    with TestClient(app) as client:
        index = client.get("/")
        assert index.status_code == 200
        assert "Калькулятор себестоимости" in index.text

        calc_js = client.get("/calc.js")
        assert calc_js.status_code == 200
        assert "calcRecipe" in calc_js.text

        # бэкенд, данные и служебные файлы наружу не отдаются
        assert client.get("/backend/data/catalog.json").status_code == 404
        assert client.get("/backend/app/main.py").status_code == 404
        assert client.get("/.gitignore").status_code == 404
        assert client.get("/README.md").status_code == 404
        assert client.get("/no-such-file.js").status_code == 404


# --------------------------------------------------------------------------- #
# Админка и Swagger
# --------------------------------------------------------------------------- #


def test_admin_stats_and_admin_page(client: TestClient, admin_headers: dict):
    # без токена и с неверным токеном статистика недоступна
    assert client.get("/api/admin/stats").status_code == 401
    assert client.get("/api/admin/stats", headers={"X-Admin-Token": "wrong"}).status_code == 401

    stats = client.get("/api/admin/stats", headers=admin_headers).json()
    assert stats["observations"] == {"pending": 0, "approved": 0, "rejected": 0, "total": 0}
    assert stats["regions_total"] == 89
    assert stats["items_total"] == 310
    assert stats["groups_total"] == 100
    assert stats["regions_with_data"] == 0

    item = _milk_item(client, "Простоквашино")
    obs = _submit(client, item_id=item["id"], price=85, region_id=1)
    stats = client.get("/api/admin/stats", headers=admin_headers).json()
    assert stats["observations"]["pending"] == 1
    assert stats["observations"]["total"] == 1

    assert client.post(f"/api/admin/observations/{obs['id']}/approve", headers=admin_headers).status_code == 200
    stats = client.get("/api/admin/stats", headers=admin_headers).json()
    assert stats["observations"]["pending"] == 0
    assert stats["observations"]["approved"] == 1
    assert stats["observations"]["total"] == 1
    assert stats["regions_with_data"] == 1

    # страница администратора отдаётся даже без фронтенда и не требует Swagger
    page = client.get("/admin")
    assert page.status_code == 200
    assert "Модерация цен" in page.text
    assert "/api/admin/observations" in page.text
    assert client.get("/admin/").status_code == 200


def test_docs_can_be_disabled(tmp_path):
    app = create_app(make_settings(str(tmp_path / "nodocs.db"), docs_enabled=False))
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404
        assert client.get("/redoc").status_code == 404
