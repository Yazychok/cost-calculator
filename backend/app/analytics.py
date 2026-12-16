"""Аналитический слой: эффективные цены с учётом региональных наблюдений,
сравнение марок, разброс цен и сводка по категориям."""
from __future__ import annotations

import statistics
from datetime import datetime, timedelta, timezone
from typing import Any

from app.db import Database, now_iso
from app.units import normalize_unit, per100_label, per100_price, per_base_label, per_base_price


def _observations_map(db: Database, region_id: int | None) -> dict[int, dict]:
    """item_id -> самое свежее подтверждённое наблюдение в регионе."""
    if region_id is None:
        return {}
    result: dict[int, dict] = {}
    for row in db.latest_approved_observations(region_id):
        if row["item_id"] not in result:
            result[row["item_id"]] = row
    return result


def _raw_per_base(row: dict, obs: dict | None) -> float:
    price = float(obs["price"]) if obs else float(row["base_price"])
    return per_base_price(price, float(row["pack_amount"]), normalize_unit(row["unit"]))


def _item_payload(row: dict, obs: dict | None) -> dict:
    base_price = float(row["base_price"])
    price = float(obs["price"]) if obs else base_price
    unit = normalize_unit(row["unit"])
    pack_amount = float(row["pack_amount"])
    per_base = per_base_price(price, pack_amount, unit)
    per100 = per100_price(price, pack_amount, unit)
    return {
        "id": int(row["id"]),
        "external_id": row["external_id"],
        "group_id": int(row["group_id"]),
        "brand": row["brand"],
        "name": row["name"],
        "pack_label": row["pack_label"],
        "pack_amount": pack_amount,
        "unit": unit,
        "base_price": round(base_price, 2),
        "price": round(price, 2),
        "price_source": "user" if obs else "catalog",
        "price_updated_at": obs["observed_at"] if obs else None,
        "store": obs["store"] if obs else None,
        "city_name": obs["city_name"] if obs else None,
        "per_base_price": round(per_base, 4),
        "per_base_label": per_base_label(unit),
        "per100_price": round(per100, 4) if per100 is not None else None,
        "per100_label": per100_label(unit),
        "change_percent": round((price - base_price) / base_price * 100.0, 2)
        if obs and base_price > 0
        else 0.0,
    }


def build_catalog(
    db: Database,
    region_id: int | None = None,
    category_id: str | None = None,
    q: str | None = None,
) -> dict:
    """Каталог категорий/групп/товаров с эффективными ценами для региона."""
    region = db.get_region(region_id) if region_id is not None else None
    rows = db.list_items(category_id=category_id)
    obs_map = _observations_map(db, region_id)
    needle = (q or "").strip().lower()

    categories: dict[str, dict] = {}
    total = 0
    for row in rows:
        if needle:
            haystack = " ".join(
                [row["name"], row["brand"], row["group_name"], row["category_name"]]
            ).lower()
            if needle not in haystack:
                continue
        payload = _item_payload(row, obs_map.get(int(row["id"])))
        category = categories.setdefault(
            row["category_id"],
            {"id": row["category_id"], "name": row["category_name"], "groups": {}},
        )
        group = category["groups"].setdefault(
            int(row["group_id"]),
            {"id": int(row["group_id"]), "name": row["group_name"], "items": []},
        )
        group["items"].append(payload)
        total += 1

    result_categories = []
    for category in categories.values():
        groups = []
        for group in category["groups"].values():
            group["items"].sort(key=lambda item: (item["per_base_price"], item["id"]))
            groups.append(group)
        result_categories.append(
            {"id": category["id"], "name": category["name"], "groups": groups}
        )

    return {
        "region": region,
        "updated_at": now_iso(),
        "total_items": total,
        "categories": result_categories,
    }


def group_analytics(db: Database, group_id: int, region_id: int | None = None) -> dict | None:
    """Сравнение марок внутри товарной группы + статистика разброса цен."""
    group = db.get_group(group_id)
    if group is None:
        return None
    region = db.get_region(region_id) if region_id is not None else None
    rows = db.list_items(group_id=group_id)
    obs_map = _observations_map(db, region_id)

    items: list[dict] = []
    raw_prices: list[float] = []
    with_region = 0
    for row in rows:
        obs = obs_map.get(int(row["id"]))
        if obs:
            with_region += 1
        raw_prices.append(_raw_per_base(row, obs))
        items.append(_item_payload(row, obs))

    items.sort(key=lambda item: (item["per_base_price"], item["id"]))

    stats: dict[str, Any] = {"count": len(items), "with_region_data": with_region}
    if items:
        cheap = items[0]
        pricey = items[-1]
        min_p = min(raw_prices)
        max_p = max(raw_prices)
        stats.update(
            {
                "min_per_base": round(min_p, 4),
                "max_per_base": round(max_p, 4),
                "avg_per_base": round(sum(raw_prices) / len(raw_prices), 4),
                "median_per_base": round(statistics.median(raw_prices), 4),
                "per_base_label": per_base_label(items[0]["unit"]),
                "spread_percent": round((max_p - min_p) / min_p * 100.0, 2)
                if len(items) > 1 and min_p > 0
                else 0.0,
                "cheapest_item_id": cheap["id"],
                "cheapest_brand": cheap["brand"],
                "cheapest_pack_label": cheap["pack_label"],
                "cheapest_per_base_price": cheap["per_base_price"],
                "priciest_item_id": pricey["id"],
                "priciest_brand": pricey["brand"],
                "priciest_pack_label": pricey["pack_label"],
                "priciest_per_base_price": pricey["per_base_price"],
            }
        )
    else:
        stats.update(
            {
                "min_per_base": 0.0,
                "max_per_base": 0.0,
                "avg_per_base": 0.0,
                "median_per_base": 0.0,
                "per_base_label": None,
                "spread_percent": 0.0,
                "cheapest_item_id": None,
                "cheapest_brand": None,
                "cheapest_pack_label": None,
                "cheapest_per_base_price": None,
                "priciest_item_id": None,
                "priciest_brand": None,
                "priciest_pack_label": None,
                "priciest_per_base_price": None,
            }
        )

    return {"group": group, "region": region, "items": items, "stats": stats}


def analytics_summary(db: Database, region_id: int | None = None) -> dict:
    """Сводка: покрытие данными, изменения по категориям, топ разбросов и топ изменений цен."""
    region = db.get_region(region_id) if region_id is not None else None
    rows = db.list_items()
    obs_map = _observations_map(db, region_id)
    category_rows = db.list_categories()

    by_category: dict[str, list[dict]] = {}
    by_group: dict[int, list[dict]] = {}
    item_by_id: dict[int, dict] = {}
    for row in rows:
        by_category.setdefault(row["category_id"], []).append(row)
        by_group.setdefault(int(row["group_id"]), []).append(row)
        item_by_id[int(row["id"])] = row

    # Разброс цен между марками внутри каждой группы (по цене за кг/л/шт)
    group_spreads: list[dict] = []
    category_group_spreads: dict[str, list[float]] = {}
    for group_id, group_rows in by_group.items():
        if len(group_rows) < 2:
            continue
        prices = [_raw_per_base(row, obs_map.get(int(row["id"]))) for row in group_rows]
        min_p = min(prices)
        max_p = max(prices)
        if min_p <= 0:
            continue
        spread = (max_p - min_p) / min_p * 100.0
        cheapest_row = group_rows[prices.index(min_p)]
        priciest_row = group_rows[prices.index(max_p)]
        first = group_rows[0]
        group_spreads.append(
            {
                "group_id": group_id,
                "group_name": first["group_name"],
                "category_id": first["category_id"],
                "category_name": first["category_name"],
                "items_count": len(group_rows),
                "min_per_base": round(min_p, 4),
                "max_per_base": round(max_p, 4),
                "per_base_label": per_base_label(first["unit"]),
                "spread_percent": round(spread, 2),
                "cheapest_brand": cheapest_row["brand"],
                "priciest_brand": priciest_row["brand"],
            }
        )
        category_group_spreads.setdefault(first["category_id"], []).append(spread)
    group_spreads.sort(key=lambda g: (-g["spread_percent"], g["group_name"]))

    categories: list[dict] = []
    for cat_row in category_rows:
        cat_id = cat_row["category_id"]
        cat_rows = by_category.get(cat_id, [])
        with_region = [row for row in cat_rows if int(row["id"]) in obs_map]
        changes: list[float] = []
        for row in with_region:
            base = float(row["base_price"])
            price = float(obs_map[int(row["id"])]["price"])
            if base > 0:
                changes.append((price - base) / base * 100.0)
        spreads = category_group_spreads.get(cat_id, [])
        categories.append(
            {
                "id": cat_id,
                "name": cat_row["category_name"],
                "items": len(cat_rows),
                "groups_count": len({int(row["group_id"]) for row in cat_rows}),
                "items_with_region_data": len(with_region),
                "avg_change_vs_base_percent": round(sum(changes) / len(changes), 2)
                if changes
                else None,
                "avg_spread_percent": round(sum(spreads) / len(spreads), 2) if spreads else None,
            }
        )

    # Самые заметные отклонения региональных цен от базовых
    top_changes: list[dict] = []
    for item_id, obs in obs_map.items():
        row = item_by_id.get(item_id)
        if row is None:
            continue
        base = float(row["base_price"])
        price = float(obs["price"])
        if base <= 0:
            continue
        unit = normalize_unit(row["unit"])
        top_changes.append(
            {
                "item_id": item_id,
                "name": row["name"],
                "brand": row["brand"],
                "group_name": row["group_name"],
                "category_name": row["category_name"],
                "pack_label": row["pack_label"],
                "base_price": round(base, 2),
                "price": round(price, 2),
                "change_percent": round((price - base) / base * 100.0, 2),
                "per_base_price": round(per_base_price(price, float(row["pack_amount"]), unit), 4),
                "per_base_label": per_base_label(unit),
            }
        )
    top_changes.sort(key=lambda t: (-abs(t["change_percent"]), t["name"]))

    coverage = {
        "items_total": len(rows),
        "items_with_region_data": sum(1 for row in rows if int(row["id"]) in obs_map),
        "observations_approved": db.count_observations(status="approved", region_id=region_id),
        "observations_pending": db.count_observations(status="pending", region_id=region_id),
        "regions_with_data": db.count_regions_with_approved(),
    }

    return {
        "region": region,
        "updated_at": now_iso(),
        "coverage": coverage,
        "categories": categories,
        "top_spread_groups": group_spreads[:10],
        "top_changes": top_changes[:10],
    }


def analytics_dynamics(db: Database, region_id: int | None = None, days: int = 90) -> dict:
    """Динамика цен по ежедневным снимкам: индекс цен и самые изменившиеся товары."""
    region = db.get_region(region_id) if region_id is not None else None
    date_from = (datetime.now(timezone.utc).date() - timedelta(days=int(days))).isoformat()
    rows = db.snapshot_rows(region_id, date_from)
    items_by_id = {int(item["id"]): item for item in db.list_items()}

    by_date: dict[str, dict[int, dict]] = {}
    for row in rows:
        by_date.setdefault(row["snapshot_date"], {})[int(row["item_id"])] = row
    dates = sorted(by_date.keys())

    result: dict[str, Any] = {
        "region": region,
        "days": int(days),
        "dates": dates,
        "series": [],
        "changes": [],
        "items_tracked": 0,
    }
    if not dates:
        return result

    def raw_per_base(snapshot_row: dict) -> float | None:
        item = items_by_id.get(int(snapshot_row["item_id"]))
        if item is None:
            return None
        return per_base_price(
            float(snapshot_row["price"]),
            float(item["pack_amount"]),
            normalize_unit(item["unit"]),
        )

    first_map = by_date[dates[0]]
    first_per_base: dict[int, float] = {}
    for item_id, snap in first_map.items():
        value = raw_per_base(snap)
        if value is not None:
            first_per_base[item_id] = value

    for day in dates:
        current = {
            item_id: raw_per_base(snap) for item_id, snap in by_date[day].items()
        }
        common = [
            item_id
            for item_id, base_value in first_per_base.items()
            if base_value > 0 and current.get(item_id) is not None
        ]
        base_sum = sum(first_per_base[item_id] for item_id in common)
        current_sum = sum(current[item_id] for item_id in common)
        index_value = round(current_sum / base_sum * 100.0, 2) if base_sum > 0 else 100.0
        result["series"].append(
            {"date": day, "index": index_value, "items_count": len(by_date[day])}
        )

    last_map = by_date[dates[-1]]
    result["items_tracked"] = len(set(first_map) & set(last_map))
    changes: list[dict] = []
    for item_id in set(first_map) & set(last_map):
        item = items_by_id.get(item_id)
        if item is None:
            continue
        first_pb = raw_per_base(first_map[item_id])
        last_pb = raw_per_base(last_map[item_id])
        if first_pb is None or last_pb is None or first_pb <= 0:
            continue
        change = (last_pb - first_pb) / first_pb * 100.0
        if abs(change) < 0.005:
            continue
        unit = normalize_unit(item["unit"])
        changes.append(
            {
                "item_id": item_id,
                "name": item["name"],
                "brand": item["brand"],
                "group_name": item["group_name"],
                "category_name": item["category_name"],
                "pack_label": item["pack_label"],
                "first_price": round(float(first_map[item_id]["price"]), 2),
                "last_price": round(float(last_map[item_id]["price"]), 2),
                "first_per_base": round(first_pb, 4),
                "last_per_base": round(last_pb, 4),
                "per_base_label": per_base_label(unit),
                "change_percent": round(change, 2),
            }
        )
    changes.sort(key=lambda c: (-abs(c["change_percent"]), c["name"]))
    result["changes"] = changes[:20]
    return result
