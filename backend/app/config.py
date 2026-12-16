from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent


def _env_flag(name: str, default: bool) -> bool:
    return os.getenv(name, "1" if default else "0").strip().lower() in ("1", "true", "yes")


@dataclass(frozen=True)
class Settings:
    db_path: str
    admin_token: str = "dev-admin-token"
    timezone: str = "Europe/Moscow"
    catalog_json: str = str(BACKEND_DIR / "data" / "catalog.json")
    regions_json: str = str(BACKEND_DIR / "data" / "regions.json")
    frontend_dir: str | None = str(ROOT_DIR)
    auto_approve: bool = False
    cors_origins: tuple[str, ...] = ("*",)
    docs_enabled: bool = True
    auto_moderate: bool = True
    auto_approve_max_deviation: float = 15.0
    automation_enabled: bool = True
    automation_poll_seconds: int = 3600
    backup_dir: str = str(BACKEND_DIR / "backups")
    backup_keep: int = 7


def load_settings() -> Settings:
    """Настройки из переменных окружения (все необязательные, кроме продакшена)."""
    frontend_env = os.getenv("FRONTEND_DIR")
    if frontend_env is None:
        frontend_dir: str | None = str(ROOT_DIR) if (ROOT_DIR / "index.html").is_file() else None
    else:
        frontend_dir = frontend_env.strip() or None

    auto_approve_max_deviation = float(os.getenv("AUTO_APPROVE_MAX_DEVIATION", "15"))
    if auto_approve_max_deviation < 0:
        raise RuntimeError("AUTO_APPROVE_MAX_DEVIATION не может быть отрицательным")

    timezone = os.getenv("TIMEZONE", "Europe/Moscow").strip() or "Europe/Moscow"
    try:
        ZoneInfo(timezone)
    except Exception as exc:
        raise RuntimeError(f"Неизвестный часовой пояс TIMEZONE={timezone!r}") from exc

    return Settings(
        db_path=os.getenv("DB_PATH", str(BACKEND_DIR / "data" / "app.db")),
        admin_token=os.getenv("ADMIN_TOKEN", "dev-admin-token"),
        timezone=timezone,
        catalog_json=os.getenv("CATALOG_JSON", str(BACKEND_DIR / "data" / "catalog.json")),
        regions_json=os.getenv("REGIONS_JSON", str(BACKEND_DIR / "data" / "regions.json")),
        frontend_dir=frontend_dir,
        auto_approve=_env_flag("AUTO_APPROVE", False),
        cors_origins=tuple(
            origin.strip() for origin in os.getenv("CORS_ORIGINS", "*").split(",") if origin.strip()
        ) or ("*",),
        docs_enabled=_env_flag("DOCS_ENABLED", True),
        auto_moderate=_env_flag("AUTO_MODERATE", True),
        auto_approve_max_deviation=auto_approve_max_deviation,
        automation_enabled=_env_flag("AUTOMATION_ENABLED", True),
        automation_poll_seconds=max(10, int(os.getenv("AUTOMATION_POLL_SECONDS", "3600"))),
        backup_dir=os.getenv("BACKUP_DIR", str(BACKEND_DIR / "backups")),
        backup_keep=max(1, int(os.getenv("BACKUP_KEEP", "7"))),
    )
