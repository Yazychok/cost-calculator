from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

ADMIN_TOKEN = "secret-token"


def make_settings(db_path: str, **overrides) -> Settings:
    values = dict(
        db_path=db_path,
        admin_token=ADMIN_TOKEN,
        catalog_json=str(BACKEND_DIR / "data" / "catalog.json"),
        regions_json=str(BACKEND_DIR / "data" / "regions.json"),
        frontend_dir=None,
        auto_approve=False,
        cors_origins=("*",),
        docs_enabled=True,
        # в обычных API-тестах автоматизация и авто-модерация выключены,
        # чтобы поведение «всё в pending» было предсказуемым; включаются точечно
        auto_moderate=False,
        automation_enabled=False,
        backup_dir=str(Path(db_path).parent / "backups"),
    )
    values.update(overrides)
    return Settings(**values)


@pytest.fixture()
def client(tmp_path):
    app = create_app(make_settings(str(tmp_path / "test.db")))
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def admin_headers() -> dict[str, str]:
    return {"X-Admin-Token": ADMIN_TOKEN}
