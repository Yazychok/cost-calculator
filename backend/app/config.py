from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent


@dataclass(frozen=True)
class Settings:
    db_path: str
    admin_token: str = "dev-admin-token"
    catalog_json: str = str(BACKEND_DIR / "data" / "catalog.json")
    regions_json: str = str(BACKEND_DIR / "data" / "regions.json")
    frontend_dir: str | None = str(ROOT_DIR)
    auto_approve: bool = False
    cors_origins: tuple[str, ...] = ("*",)
    docs_enabled: bool = True


def load_settings() -> Settings:
    """Настройки из переменных окружения (все необязательные, кроме продакшена)."""
    frontend_env = os.getenv("FRONTEND_DIR")
    if frontend_env is None:
        frontend_dir: str | None = str(ROOT_DIR) if (ROOT_DIR / "index.html").is_file() else None
    else:
        frontend_dir = frontend_env.strip() or None

    return Settings(
        db_path=os.getenv("DB_PATH", str(BACKEND_DIR / "data" / "app.db")),
        admin_token=os.getenv("ADMIN_TOKEN", "dev-admin-token"),
        catalog_json=os.getenv("CATALOG_JSON", str(BACKEND_DIR / "data" / "catalog.json")),
        regions_json=os.getenv("REGIONS_JSON", str(BACKEND_DIR / "data" / "regions.json")),
        frontend_dir=frontend_dir,
        auto_approve=os.getenv("AUTO_APPROVE", "0").strip().lower() in ("1", "true", "yes"),
        cors_origins=tuple(
            origin.strip() for origin in os.getenv("CORS_ORIGINS", "*").split(",") if origin.strip()
        ) or ("*",),
        docs_enabled=os.getenv("DOCS_ENABLED", "1").strip().lower() in ("1", "true", "yes"),
    )
