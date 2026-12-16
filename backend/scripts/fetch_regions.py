"""Загружает справочник регионов и городов России из открытого API hh.ru и сохраняет
компактный JSON в backend/data/regions.json.

Запуск (из папки backend):
    .\\.venv\\Scripts\\python.exe scripts\\fetch_regions.py
"""
from __future__ import annotations

import json
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "regions.json"
URL = "https://api.hh.ru/areas"
COUNTRY_ID = 113  # Россия


def collect_cities(nodes: list[dict]) -> list[dict]:
    """Рекурсивно собирает все населённые пункты региона (HH иногда вкладывает районы)."""
    cities: dict[int, str] = {}
    for node in nodes or []:
        node_id = node.get("id")
        name = (node.get("name") or "").strip()
        if node_id is not None and name:
            cities[int(node_id)] = name
        for child in collect_cities(node.get("areas") or []):
            cities[child["id"]] = child["name"]
    return [{"id": cid, "name": name} for cid, name in cities.items()]


def main() -> None:
    req = urllib.request.Request(URL, headers={"User-Agent": "cost-calculator/0.1 (local dev)"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    country = next((c for c in data if str(c.get("id")) == str(COUNTRY_ID)), None)
    if country is None:
        raise SystemExit("Не найден раздел России (id=113) в ответе hh.ru")

    regions = []
    total_cities = 0
    for region in country.get("areas") or []:
        raw_cities = collect_cities(region.get("areas") or [])
        # на случай, если у региона нет вложенных городов — используем сам регион как город
        if not raw_cities:
            raw_cities = [{"id": region["id"], "name": region["name"]}]
        cities = sorted(raw_cities, key=lambda c: c["name"].lower())
        total_cities += len(cities)
        regions.append({"id": int(region["id"]), "name": region["name"].strip(), "cities": cities})

    regions.sort(key=lambda r: r["name"].lower())
    payload = {
        "source": "hh.ru/areas (открытый API)",
        "updated": date.today().isoformat(),
        "regions_count": len(regions),
        "cities_count": total_cities,
        "regions": regions,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Сохранено: {OUT}")
    print(f"Регионов: {len(regions)}, городов: {total_cities}, размер: {OUT.stat().st_size / 1024:.1f} КБ")
    sample = ", ".join(r["name"] for r in regions[:5])
    print("Примеры регионов:", sample)


if __name__ == "__main__":
    main()
