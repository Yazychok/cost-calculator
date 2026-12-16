from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS regions (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cities (
    id INTEGER PRIMARY KEY,
    region_id INTEGER NOT NULL REFERENCES regions(id) ON DELETE CASCADE,
    name TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cities_region ON cities(region_id);
CREATE INDEX IF NOT EXISTS idx_cities_name ON cities(name);

CREATE TABLE IF NOT EXISTS catalog_groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category_id TEXT NOT NULL,
    category_name TEXT NOT NULL,
    category_order INTEGER NOT NULL DEFAULT 0,
    name TEXT NOT NULL,
    UNIQUE(category_id, name)
);

CREATE TABLE IF NOT EXISTS catalog_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    external_id TEXT NOT NULL UNIQUE,
    group_id INTEGER NOT NULL REFERENCES catalog_groups(id) ON DELETE CASCADE,
    brand TEXT NOT NULL,
    name TEXT NOT NULL,
    pack_label TEXT NOT NULL,
    pack_amount REAL NOT NULL CHECK(pack_amount > 0),
    unit TEXT NOT NULL CHECK(unit IN ('g', 'kg', 'ml', 'l', 'pcs')),
    base_price REAL NOT NULL CHECK(base_price > 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_items_group ON catalog_items(group_id);

CREATE TABLE IF NOT EXISTS price_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES catalog_items(id) ON DELETE CASCADE,
    region_id INTEGER REFERENCES regions(id) ON DELETE SET NULL,
    city_id INTEGER REFERENCES cities(id) ON DELETE SET NULL,
    store TEXT,
    price REAL NOT NULL CHECK(price > 0),
    observed_at TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'user' CHECK(source IN ('user', 'receipt', 'partner', 'manual')),
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'approved', 'rejected')),
    note TEXT,
    moderation_note TEXT,
    created_at TEXT NOT NULL,
    reviewed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_obs_item_region ON price_observations(item_id, region_id, status, observed_at);
CREATE INDEX IF NOT EXISTS idx_obs_status ON price_observations(status);

-- Ежедневные снимки эффективных цен: история и динамика.
-- region_id IS NULL — федеральные базовые цены каталога.
CREATE TABLE IF NOT EXISTS price_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_date TEXT NOT NULL,
    region_id INTEGER,
    item_id INTEGER NOT NULL REFERENCES catalog_items(id) ON DELETE CASCADE,
    price REAL NOT NULL CHECK(price > 0),
    source TEXT NOT NULL DEFAULT 'catalog',
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_snapshots_unique
    ON price_snapshots(snapshot_date, IFNULL(region_id, 0), item_id);
CREATE INDEX IF NOT EXISTS idx_snapshots_region_date ON price_snapshots(region_id, snapshot_date);

-- Кэш выводов «Что это значит» (правила или ИИ), по региону (0 — федеральные)
CREATE TABLE IF NOT EXISTS ai_insights (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope TEXT NOT NULL DEFAULT 'summary',
    region_id INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    UNIQUE(scope, region_id)
);
"""

_OBSERVATION_SELECT = """
SELECT o.id, o.item_id, i.name AS item_name, i.brand, i.pack_label, i.pack_amount, i.unit,
       g.id AS group_id, g.name AS group_name, g.category_id, g.category_name,
       o.region_id, r.name AS region_name,
       o.city_id, c.name AS city_name,
       o.store, o.price, o.observed_at, o.source, o.status, o.note, o.moderation_note,
       o.created_at, o.reviewed_at
FROM price_observations o
JOIN catalog_items i ON i.id = o.item_id
JOIN catalog_groups g ON g.id = i.group_id
LEFT JOIN regions r ON r.id = o.region_id
LEFT JOIN cities c ON c.id = o.city_id
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def _connect(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            if write:
                conn.commit()
        except Exception:
            if write:
                conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------ #
    # Инициализация и наполнение
    # ------------------------------------------------------------------ #

    def init_schema(self) -> None:
        with self._connect(write=True) as conn:
            conn.executescript(SCHEMA)
            # Миграция для баз, созданных до появления заметок автомодерации
            cur = conn.execute("PRAGMA table_info(price_observations)")
            columns = {row[1] for row in cur.fetchall()}
            if "moderation_note" not in columns:
                conn.execute("ALTER TABLE price_observations ADD COLUMN moderation_note TEXT")

    def seed_regions(self, regions_json: str | Path) -> int:
        with self._connect(write=True) as conn:
            (count,) = conn.execute("SELECT COUNT(*) FROM regions").fetchone()
            if count:
                return 0
            data = json.loads(Path(regions_json).read_text(encoding="utf-8"))
            regions = data.get("regions", [])
            conn.executemany(
                "INSERT INTO regions (id, name) VALUES (?, ?)",
                [(int(r["id"]), r["name"]) for r in regions],
            )
            city_rows = []
            for region in regions:
                for city in region.get("cities", []):
                    city_rows.append((int(city["id"]), int(region["id"]), city["name"]))
            conn.executemany(
                "INSERT OR IGNORE INTO cities (id, region_id, name) VALUES (?, ?, ?)",
                city_rows,
            )
            return len(regions)

    def seed_catalog(self, catalog_json: str | Path) -> int:
        with self._connect(write=True) as conn:
            (count,) = conn.execute("SELECT COUNT(*) FROM catalog_items").fetchone()
            if count:
                return 0
            data = json.loads(Path(catalog_json).read_text(encoding="utf-8"))
            ts = now_iso()
            items_total = 0
            for cat_order, category in enumerate(data.get("categories", [])):
                for group in category.get("groups", []):
                    cur = conn.execute(
                        "INSERT INTO catalog_groups (category_id, category_name, category_order, name) "
                        "VALUES (?, ?, ?, ?)",
                        (category["id"], category["name"], cat_order, group["name"]),
                    )
                    group_id = int(cur.lastrowid)
                    rows = [
                        (
                            p["id"], group_id, p["brand"], p["name"], p["pack_label"],
                            float(p["amount"]), p["unit"], float(p["price"]), ts, ts,
                        )
                        for p in group.get("products", [])
                    ]
                    conn.executemany(
                        """
                        INSERT INTO catalog_items
                            (external_id, group_id, brand, name, pack_label, pack_amount, unit,
                             base_price, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        rows,
                    )
                    items_total += len(rows)
            return items_total

    # ------------------------------------------------------------------ #
    # Регионы и города
    # ------------------------------------------------------------------ #

    def list_regions(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT r.id, r.name, COUNT(c.id) AS cities_count
                FROM regions r
                LEFT JOIN cities c ON c.region_id = r.id
                GROUP BY r.id
                ORDER BY r.name COLLATE NOCASE
                """
            ).fetchall()
            return self._dicts(rows)

    def get_region(self, region_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT id, name FROM regions WHERE id = ?", (region_id,)).fetchone()
            return dict(row) if row else None

    def list_cities(self, region_id: int) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, name FROM cities WHERE region_id = ? ORDER BY name COLLATE NOCASE",
                (region_id,),
            ).fetchall()
            return self._dicts(rows)

    def get_city(self, city_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT id, region_id, name FROM cities WHERE id = ?", (city_id,)).fetchone()
            return dict(row) if row else None

    # ------------------------------------------------------------------ #
    # Каталог
    # ------------------------------------------------------------------ #

    def list_categories(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT category_id, category_name, MIN(category_order) AS category_order
                FROM catalog_groups
                GROUP BY category_id, category_name
                ORDER BY category_order
                """
            ).fetchall()
            return self._dicts(rows)

    def get_group(self, group_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, category_id, category_name, category_order, name FROM catalog_groups WHERE id = ?",
                (group_id,),
            ).fetchone()
            return dict(row) if row else None

    _ITEM_SELECT = """
        SELECT i.id, i.external_id, i.group_id, g.name AS group_name,
               g.category_id, g.category_name, i.brand, i.name,
               i.pack_label, i.pack_amount, i.unit, i.base_price
        FROM catalog_items i
        JOIN catalog_groups g ON g.id = i.group_id
    """

    def get_item(self, item_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(self._ITEM_SELECT + " WHERE i.id = ?", (item_id,)).fetchone()
            return dict(row) if row else None

    def get_item_by_external_id(self, external_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(self._ITEM_SELECT + " WHERE i.external_id = ?", (external_id,)).fetchone()
            return dict(row) if row else None

    def list_items(self, group_id: int | None = None, category_id: str | None = None) -> list[dict]:
        sql = """
            SELECT i.id, i.external_id, i.group_id, g.name AS group_name,
                   g.category_id, g.category_name, g.category_order,
                   i.brand, i.name, i.pack_label, i.pack_amount, i.unit, i.base_price
            FROM catalog_items i
            JOIN catalog_groups g ON g.id = i.group_id
        """
        params: list[Any] = []
        clauses = []
        if group_id is not None:
            clauses.append("i.group_id = ?")
            params.append(group_id)
        if category_id is not None:
            clauses.append("g.category_id = ?")
            params.append(category_id)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY g.category_order, g.id, i.id"
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return self._dicts(rows)

    # ------------------------------------------------------------------ #
    # Наблюдения цен
    # ------------------------------------------------------------------ #

    def create_observation(
        self,
        *,
        item_id: int,
        region_id: int | None,
        city_id: int | None,
        store: str | None,
        price: float,
        observed_at: str,
        status: str = "pending",
        source: str = "user",
        note: str | None = None,
        moderation_note: str | None = None,
        created_at: str | None = None,
    ) -> int:
        with self._connect(write=True) as conn:
            cur = conn.execute(
                """
                INSERT INTO price_observations
                    (item_id, region_id, city_id, store, price, observed_at, source, status,
                     note, moderation_note, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item_id, region_id, city_id, store, float(price), observed_at, source, status,
                    note, moderation_note, created_at or now_iso(),
                ),
            )
            return int(cur.lastrowid)

    def get_observation(self, observation_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(_OBSERVATION_SELECT + " WHERE o.id = ?", (observation_id,)).fetchone()
            return dict(row) if row else None

    def list_observations(
        self,
        *,
        status: str | None = None,
        region_id: int | None = None,
        limit: int = 200,
    ) -> list[dict]:
        sql = _OBSERVATION_SELECT
        clauses = []
        params: list[Any] = []
        if status is not None:
            clauses.append("o.status = ?")
            params.append(status)
        if region_id is not None:
            clauses.append("o.region_id = ?")
            params.append(region_id)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY o.created_at DESC, o.id DESC LIMIT ?"
        params.append(int(limit))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return self._dicts(rows)

    def set_observation_status(self, observation_id: int, new_status: str) -> bool:
        """Переводит наблюдение из pending в approved/rejected. Возвращает False, если оно уже обработано."""
        with self._connect(write=True) as conn:
            cur = conn.execute(
                "UPDATE price_observations SET status = ?, reviewed_at = ? WHERE id = ? AND status = 'pending'",
                (new_status, now_iso(), observation_id),
            )
            return cur.rowcount > 0

    def latest_approved_observations(self, region_id: int) -> list[dict]:
        """Подтверждённые наблюдения региона, сначала самые свежие."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT o.id AS observation_id, o.item_id, o.price, o.observed_at, o.source,
                       o.store, o.city_id, c.name AS city_name
                FROM price_observations o
                LEFT JOIN cities c ON c.id = o.city_id
                WHERE o.region_id = ? AND o.status = 'approved'
                ORDER BY o.observed_at DESC, o.id DESC
                """,
                (region_id,),
            ).fetchall()
            return self._dicts(rows)

    def latest_approved_for_item(self, item_id: int, region_id: int) -> dict | None:
        """Самое свежее одобренное наблюдение по товару в регионе (текущая цена региона)."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, price, observed_at, source
                FROM price_observations
                WHERE item_id = ? AND region_id = ? AND status = 'approved'
                ORDER BY observed_at DESC, id DESC
                LIMIT 1
                """,
                (item_id, region_id),
            ).fetchone()
            return dict(row) if row else None

    def regions_with_approved(self) -> list[int]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT region_id FROM price_observations "
                "WHERE status = 'approved' AND region_id IS NOT NULL ORDER BY region_id"
            ).fetchall()
            return [int(row["region_id"]) for row in rows]

    def count_observations(self, *, status: str | None = None, region_id: int | None = None) -> int:
        sql = "SELECT COUNT(*) FROM price_observations"
        clauses = []
        params: list[Any] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if region_id is not None:
            clauses.append("region_id = ?")
            params.append(region_id)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        with self._connect() as conn:
            (count,) = conn.execute(sql, params).fetchone()
            return int(count)

    def observations_by_status(self) -> dict[str, int]:
        result = {"pending": 0, "approved": 0, "rejected": 0}
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM price_observations GROUP BY status"
            ).fetchall()
            for row in rows:
                result[row["status"]] = int(row["cnt"])
        result["total"] = sum(result.values())
        return result

    def count_regions_with_approved(self) -> int:
        with self._connect() as conn:
            (count,) = conn.execute(
                "SELECT COUNT(DISTINCT region_id) FROM price_observations "
                "WHERE status = 'approved' AND region_id IS NOT NULL"
            ).fetchone()
            return int(count)

    # ------------------------------------------------------------------ #
    # Снимки цен (история и динамика)
    # ------------------------------------------------------------------ #

    def upsert_snapshot_rows(self, rows: list[tuple]) -> None:
        """rows: (snapshot_date, region_id|None, item_id, price, source, created_at)."""
        with self._connect(write=True) as conn:
            conn.executemany(
                """
                INSERT INTO price_snapshots (snapshot_date, region_id, item_id, price, source, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT DO UPDATE SET
                    price = excluded.price,
                    source = excluded.source,
                    created_at = excluded.created_at
                """,
                rows,
            )

    def snapshot_exists_for_date(self, snapshot_date: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM price_snapshots WHERE snapshot_date = ? AND region_id IS NULL LIMIT 1",
                (snapshot_date,),
            ).fetchone()
            return row is not None

    def snapshot_dates(self, region_id: int | None, date_from: str) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT snapshot_date FROM price_snapshots "
                "WHERE region_id IS ? AND snapshot_date >= ? ORDER BY snapshot_date",
                (region_id, date_from),
            ).fetchall()
            return [row["snapshot_date"] for row in rows]

    def snapshot_rows(self, region_id: int | None, date_from: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT snapshot_date, region_id, item_id, price, source FROM price_snapshots "
                "WHERE region_id IS ? AND snapshot_date >= ? ORDER BY snapshot_date, item_id",
                (region_id, date_from),
            ).fetchall()
            return self._dicts(rows)

    def list_snapshots(self, limit: int = 30) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT snapshot_date,
                       COUNT(*) AS rows_count,
                       COUNT(DISTINCT item_id) AS items_count,
                       SUM(CASE WHEN region_id IS NULL THEN 1 ELSE 0 END) AS federal_rows,
                       COUNT(DISTINCT region_id) AS regions_count
                FROM price_snapshots
                GROUP BY snapshot_date
                ORDER BY snapshot_date DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return self._dicts(rows)

    # ------------------------------------------------------------------ #
    # Кэш выводов (ИИ / правила)
    # ------------------------------------------------------------------ #

    def get_insight_cache(self, scope: str, region_key: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT scope, region_id, source, payload_json, generated_at "
                "FROM ai_insights WHERE scope = ? AND region_id = ?",
                (scope, region_key),
            ).fetchone()
            return dict(row) if row else None

    def save_insight_cache(
        self, scope: str, region_key: int, source: str, payload_json: str, generated_at: str
    ) -> None:
        with self._connect(write=True) as conn:
            conn.execute(
                """
                INSERT INTO ai_insights (scope, region_id, source, payload_json, generated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(scope, region_id) DO UPDATE SET
                    source = excluded.source,
                    payload_json = excluded.payload_json,
                    generated_at = excluded.generated_at
                """,
                (scope, region_key, source, payload_json, generated_at),
            )

    # ------------------------------------------------------------------ #
    # Сводка
    # ------------------------------------------------------------------ #

    def counts(self) -> dict:
        with self._connect() as conn:
            result = {}
            for table in ("regions", "cities", "catalog_groups", "catalog_items", "price_observations", "price_snapshots"):
                (value,) = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
                result[table] = int(value)
            return result
