"""Автоматизация бэкенда: правила авто-модерации, ежедневные снимки цен,
резервные копии базы и фоновый цикл."""
from __future__ import annotations

import asyncio
import logging
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app.config import Settings
from app.db import Database, now_iso

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Авто-модерация цен
# --------------------------------------------------------------------------- #


def moderate_price(
    price: float,
    *,
    base_price: float,
    reference_price: float,
    auto_moderate: bool = True,
    auto_approve_max_deviation: float = 15.0,
) -> tuple[str, str | None]:
    """Правила авто-модерации заявки на цену.

    Возвращает (статус, заметка модерации):
      - auto_moderate=False → всегда pending;
      - цена выглядит недостоверно (выше базовой в 5+ раз или ниже 5% базовой) → rejected;
      - отклонение от текущей цены региона (reference_price) в пределах ±N% → approved;
      - иначе → pending (нужна ручная проверка модератора).
    """
    price = float(price)
    base = float(base_price or 0)
    ref = float(reference_price or 0)

    if not auto_moderate:
        return "pending", None

    if base > 0 and (price > base * 5 or price < base * 0.05):
        deviation = (price - base) / base * 100.0
        return (
            "rejected",
            f"Автомодерация: цена выглядит недостоверно (отклонение от базовой {deviation:+.1f}%)",
        )

    if ref <= 0:
        ref = base
    deviation = (price - ref) / ref * 100.0 if ref > 0 else 0.0
    limit = float(auto_approve_max_deviation)
    if abs(deviation) <= limit + 1e-9:
        return (
            "approved",
            f"Автомодерация: отклонение от текущей цены {deviation:+.1f}% в пределах ±{limit:g}%",
        )
    return (
        "pending",
        f"Автомодерация: отклонение от текущей цены {deviation:+.1f}% — требуется ручная проверка",
    )


# --------------------------------------------------------------------------- #
# Снимки цен
# --------------------------------------------------------------------------- #


def create_snapshot(
    db: Database,
    snapshot_date: str | None = None,
    timezone_name: str = "Europe/Moscow",
) -> dict:
    """Сохраняет эффективные цены на дату: федеральные базовые + региональные наблюдения."""
    if snapshot_date is None:
        snapshot_date = datetime.now(ZoneInfo(timezone_name)).date().isoformat()
    else:
        datetime.strptime(snapshot_date, "%Y-%m-%d")  # ValueError на неверном формате

    created_at = now_iso()
    items = db.list_items()
    rows: list[tuple] = [
        (snapshot_date, None, int(item["id"]), float(item["base_price"]), "catalog", created_at)
        for item in items
    ]

    region_ids = db.regions_with_approved()
    region_rows = 0
    for region_id in region_ids:
        latest: dict[int, dict] = {}
        for obs in db.latest_approved_observations(region_id):
            item_id = int(obs["item_id"])
            if item_id not in latest:
                latest[item_id] = obs
        for item_id, obs in latest.items():
            rows.append(
                (snapshot_date, region_id, item_id, float(obs["price"]), obs["source"], created_at)
            )
            region_rows += 1

    db.upsert_snapshot_rows(rows)
    return {
        "date": snapshot_date,
        "federal_items": len(items),
        "regions": len(region_ids),
        "region_rows": region_rows,
        "total_rows": len(rows),
    }


# --------------------------------------------------------------------------- #
# Резервные копии
# --------------------------------------------------------------------------- #


def create_backup(
    db_path: str, backup_dir: str, keep: int = 7, now: datetime | None = None
) -> dict:
    """Создаёт консистентную копию SQLite-базы и оставляет `keep` последних копий."""
    directory = Path(backup_dir)
    directory.mkdir(parents=True, exist_ok=True)
    now = now or datetime.now()
    destination = directory / f"app-{now:%Y%m%d-%H%M%S}.db"
    counter = 1
    while destination.exists():
        destination = directory / f"app-{now:%Y%m%d-%H%M%S}-{counter}.db"
        counter += 1

    source = sqlite3.connect(db_path)
    target = sqlite3.connect(str(destination))
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()

    backups = sorted(
        directory.glob("app-*.db"), key=lambda path: path.stat().st_mtime, reverse=True
    )
    removed: list[str] = []
    for old in backups[max(1, int(keep)):]:
        try:
            old.unlink()
            removed.append(old.name)
        except OSError:
            pass

    return {
        "filename": destination.name,
        "size_bytes": destination.stat().st_size,
        "removed_old": removed,
    }


def list_backups(backup_dir: str) -> list[dict]:
    directory = Path(backup_dir)
    if not directory.is_dir():
        return []
    files = sorted(
        directory.glob("app-*.db"), key=lambda path: path.stat().st_mtime, reverse=True
    )
    result = []
    for path in files:
        stat = path.stat()
        result.append(
            {
                "filename": path.name,
                "size_bytes": stat.st_size,
                "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
            }
        )
    return result


# --------------------------------------------------------------------------- #
# Ежедневный цикл автоматизации
# --------------------------------------------------------------------------- #


def run_daily_automation(db: Database, settings: Settings, now: datetime | None = None) -> dict:
    """Идемпотентно за день: создаёт снимок цен и резервную копию, если их ещё нет."""
    tz = ZoneInfo(settings.timezone)
    now = now.astimezone(tz) if now is not None else datetime.now(tz)
    today = now.date().isoformat()

    result: dict = {
        "date": today,
        "snapshot_created": False,
        "snapshot": None,
        "backup_created": False,
        "backup": None,
    }

    if not db.snapshot_exists_for_date(today):
        result["snapshot"] = create_snapshot(db, today, settings.timezone)
        result["snapshot_created"] = True

    backup_dir = Path(settings.backup_dir)
    prefix = f"app-{now:%Y%m%d}"
    has_today_backup = backup_dir.is_dir() and any(backup_dir.glob(prefix + "-*.db"))
    if not has_today_backup:
        result["backup"] = create_backup(
            db.path, settings.backup_dir, settings.backup_keep, now=now
        )
        result["backup_created"] = True

    return result


async def automation_loop(db: Database, settings: Settings) -> None:
    if not settings.automation_enabled:
        logger.info("Автоматизация отключена (AUTOMATION_ENABLED=0)")
        return
    logger.info(
        "Автоматизация запущена: снимки цен и резервные копии, интервал проверки %s с, папка копий %s",
        settings.automation_poll_seconds,
        settings.backup_dir,
    )
    while True:
        try:
            result = run_daily_automation(db, settings)
            if result["snapshot_created"]:
                logger.info(
                    "Создан снимок цен на %s: %s строк",
                    result["snapshot"]["date"],
                    result["snapshot"]["total_rows"],
                )
            if result["backup_created"]:
                logger.info(
                    "Создана резервная копия: %s (%s байт)",
                    result["backup"]["filename"],
                    result["backup"]["size_bytes"],
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Ошибка в цикле автоматизации")
        await asyncio.sleep(settings.automation_poll_seconds)
