from __future__ import annotations

import asyncio
import secrets
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app import analytics, automation, importer, insights
from app.config import Settings, load_settings
from app.db import Database
from app.schemas import PriceObservationCreate

VERSION = "0.1.0"
STATIC_SUFFIXES = {
    ".html", ".css", ".js", ".json", ".png", ".svg", ".ico", ".jpg", ".jpeg", ".webp",
    ".woff2", ".webmanifest",
}
OBSERVATION_STATUSES = ("pending", "approved", "rejected")


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def require_admin(
    x_admin_token: str | None = Header(default=None, alias="X-Admin-Token"),
    settings: Settings = Depends(get_settings),
) -> None:
    if (
        not settings.admin_token
        or not x_admin_token
        or not secrets.compare_digest(x_admin_token, settings.admin_token)
    ):
        raise HTTPException(
            status_code=401,
            detail="Неверный или отсутствующий токен администратора (заголовок X-Admin-Token)",
        )


def _review_observation(db: Database, observation_id: int, new_status: str) -> dict:
    obs = db.get_observation(observation_id)
    if obs is None:
        raise HTTPException(status_code=404, detail="Наблюдение не найдено")
    if not db.set_observation_status(observation_id, new_status):
        raise HTTPException(
            status_code=409,
            detail=f"Наблюдение уже обработано (текущий статус: {obs['status']})",
        )
    return {"observation": db.get_observation(observation_id)}


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    db = Database(settings.db_path)
    db.init_schema()
    seeded_regions = db.seed_regions(settings.regions_json)
    seeded_items = db.seed_catalog(settings.catalog_json)

    docs_kwargs: dict = {}
    if not settings.docs_enabled:
        docs_kwargs = {"docs_url": None, "redoc_url": None, "openapi_url": None}

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        task = None
        if settings.automation_enabled:
            task = asyncio.create_task(automation.automation_loop(db, settings))
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(
        title="Калькулятор себестоимости API",
        version=VERSION,
        description=(
            "Бэкенд калькулятора себестоимости: каталог товаров России, регионы и города, "
            "наблюдения цен с авто-модерацией, аналитика, снимки цен, импорт прайсов, резервные копии."
        ),
        lifespan=lifespan,
        **docs_kwargs,
    )
    app.state.db = db
    app.state.settings = settings
    app.state.seed_info = {"regions": seeded_regions, "items": seeded_items}

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    # ------------------------------------------------------------------ #
    # Служебные и справочные эндпоинты
    # ------------------------------------------------------------------ #

    @app.get("/api/health", tags=["service"], summary="Проверка состояния и размеры таблиц")
    def health(db: Database = Depends(get_db)) -> dict:
        return {"status": "ok", "version": VERSION, "counts": db.counts()}

    @app.get("/api/regions", tags=["geo"], summary="Список регионов России")
    def regions(db: Database = Depends(get_db)) -> dict:
        items = db.list_regions()
        return {"total": len(items), "regions": items}

    @app.get("/api/regions/{region_id}/cities", tags=["geo"], summary="Города региона (с поиском)")
    def region_cities(
        region_id: int,
        q: str | None = Query(default=None, max_length=80, description="Поиск по названию города"),
        db: Database = Depends(get_db),
    ) -> dict:
        region = db.get_region(region_id)
        if region is None:
            raise HTTPException(status_code=404, detail="Регион не найден")
        cities = db.list_cities(region_id)
        if q and q.strip():
            needle = q.strip().lower()
            cities = [city for city in cities if needle in city["name"].lower()]
        return {"region": region, "total": len(cities), "cities": cities}

    # ------------------------------------------------------------------ #
    # Каталог и аналитика
    # ------------------------------------------------------------------ #

    @app.get("/api/catalog", tags=["catalog"], summary="Каталог с ценами для региона (или федеральными)")
    def catalog(
        region_id: int | None = Query(default=None, ge=1),
        category: str | None = Query(default=None, max_length=64),
        q: str | None = Query(default=None, max_length=100),
        db: Database = Depends(get_db),
    ) -> dict:
        if region_id is not None and db.get_region(region_id) is None:
            raise HTTPException(status_code=404, detail="Регион не найден")
        return analytics.build_catalog(db, region_id=region_id, category_id=category, q=q)

    @app.get("/api/analytics/summary", tags=["analytics"], summary="Сводная аналитика по категориям и разбросам цен")
    def analytics_summary(
        region_id: int | None = Query(default=None, ge=1),
        db: Database = Depends(get_db),
    ) -> dict:
        if region_id is not None and db.get_region(region_id) is None:
            raise HTTPException(status_code=404, detail="Регион не найден")
        return analytics.analytics_summary(db, region_id=region_id)

    @app.get("/api/analytics/groups/{group_id}", tags=["analytics"], summary="Сравнение марок внутри товарной группы")
    def analytics_group(
        group_id: int,
        region_id: int | None = Query(default=None, ge=1),
        db: Database = Depends(get_db),
    ) -> dict:
        if region_id is not None and db.get_region(region_id) is None:
            raise HTTPException(status_code=404, detail="Регион не найден")
        result = analytics.group_analytics(db, group_id, region_id=region_id)
        if result is None:
            raise HTTPException(status_code=404, detail="Группа товаров не найдена")
        return result

    @app.get("/api/analytics/dynamics", tags=["analytics"], summary="Динамика цен по снимкам (индекс и изменения)")
    def analytics_dynamics(
        region_id: int | None = Query(default=None, ge=1),
        days: int = Query(default=90, ge=1, le=365),
        db: Database = Depends(get_db),
    ) -> dict:
        if region_id is not None and db.get_region(region_id) is None:
            raise HTTPException(status_code=404, detail="Регион не найден")
        return analytics.analytics_dynamics(db, region_id=region_id, days=days)

    @app.get("/api/insights", tags=["analytics"], summary="Выводы «Что это значит» (правила + опционально ИИ, с кэшем)")
    def insights_endpoint(
        region_id: int | None = Query(default=None, ge=1),
        refresh: bool = Query(default=False),
        x_admin_token: str | None = Header(default=None, alias="X-Admin-Token"),
        db: Database = Depends(get_db),
        settings: Settings = Depends(get_settings),
    ) -> dict:
        if region_id is not None and db.get_region(region_id) is None:
            raise HTTPException(status_code=404, detail="Регион не найден")
        is_admin = bool(
            x_admin_token
            and settings.admin_token
            and secrets.compare_digest(x_admin_token, settings.admin_token)
        )
        # если подключён платный ИИ-провайдер, принудительную перегенерацию разрешаем только админу
        if refresh and insights.ai_provider_configured(settings) and not is_admin:
            refresh = False
        return insights.get_insights(db, settings, region_id=region_id, refresh=refresh)

    # ------------------------------------------------------------------ #
    # Наблюдения цен (краудсорсинг)
    # ------------------------------------------------------------------ #

    @app.post("/api/prices", status_code=201, tags=["prices"], summary="Внести цену товара в магазине")
    def submit_price(
        payload: PriceObservationCreate,
        db: Database = Depends(get_db),
        settings: Settings = Depends(get_settings),
    ) -> dict:
        item = db.get_item(payload.item_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Товар не найден")

        region_id = payload.region_id
        city_id = payload.city_id
        if city_id is not None:
            city = db.get_city(city_id)
            if city is None:
                raise HTTPException(status_code=422, detail="Город не найден")
            if region_id is not None and int(city["region_id"]) != int(region_id):
                raise HTTPException(status_code=422, detail="Город не относится к выбранному региону")
            region_id = int(city["region_id"])
        if region_id is None:
            raise HTTPException(status_code=422, detail="Укажите регион или город")
        if db.get_region(region_id) is None:
            raise HTTPException(status_code=422, detail="Регион не найден")

        now = datetime.now(timezone.utc)
        observed_at = payload.observed_at or now
        if observed_at.tzinfo is None:
            observed_at = observed_at.replace(tzinfo=timezone.utc)
        observed_at = observed_at.astimezone(timezone.utc)
        if observed_at > now + timedelta(days=1):
            raise HTTPException(status_code=422, detail="Дата наблюдения не может быть в будущем")

        # Текущая цена региона (последнее одобренное наблюдение) или базовая цена каталога
        current = db.latest_approved_for_item(payload.item_id, region_id)
        reference_price = float(current["price"]) if current else float(item["base_price"])

        if settings.auto_approve:
            status = "approved"
            moderation_note = "Автоматическое одобрение (AUTO_APPROVE=1)"
        else:
            status, moderation_note = automation.moderate_price(
                float(payload.price),
                base_price=float(item["base_price"]),
                reference_price=reference_price,
                auto_moderate=settings.auto_moderate,
                auto_approve_max_deviation=settings.auto_approve_max_deviation,
            )

        observation_id = db.create_observation(
            item_id=payload.item_id,
            region_id=region_id,
            city_id=city_id,
            store=payload.store,
            price=float(payload.price),
            observed_at=observed_at.isoformat(timespec="seconds"),
            status=status,
            source="user",
            note=payload.note,
            moderation_note=moderation_note,
        )

        if status == "approved":
            message = "Цена принята и уже учтена в каталоге"
        elif status == "rejected":
            message = "Цена отклонена автоматической проверкой. " + (moderation_note or "")
        else:
            message = "Цена принята и отправлена на модерацию"
        return {"observation": db.get_observation(observation_id), "message": message}

    # ------------------------------------------------------------------ #
    # Администрирование / модерация
    # ------------------------------------------------------------------ #

    @app.get("/api/admin/stats", tags=["admin"], summary="Сводка для админки (нужен X-Admin-Token)")
    def admin_stats(
        db: Database = Depends(get_db),
        _: None = Depends(require_admin),
    ) -> dict:
        counts = db.counts()
        return {
            "observations": db.observations_by_status(),
            "regions_with_data": db.count_regions_with_approved(),
            "regions_total": counts["regions"],
            "items_total": counts["catalog_items"],
            "groups_total": counts["catalog_groups"],
        }

    @app.get("/api/admin/observations", tags=["admin"], summary="Список наблюдений (нужен X-Admin-Token)")
    def admin_list_observations(
        status_filter: str | None = Query(
            default=None, alias="status", pattern="^(pending|approved|rejected)$"
        ),
        region_id: int | None = Query(default=None, ge=1),
        limit: int = Query(default=200, ge=1, le=1000),
        db: Database = Depends(get_db),
        _: None = Depends(require_admin),
    ) -> dict:
        items = db.list_observations(status=status_filter, region_id=region_id, limit=limit)
        return {"total": len(items), "observations": items}

    @app.post("/api/admin/observations/{observation_id}/approve", tags=["admin"], summary="Одобрить наблюдение")
    def admin_approve(
        observation_id: int,
        db: Database = Depends(get_db),
        _: None = Depends(require_admin),
    ) -> dict:
        return _review_observation(db, observation_id, "approved")

    @app.post("/api/admin/observations/{observation_id}/reject", tags=["admin"], summary="Отклонить наблюдение")
    def admin_reject(
        observation_id: int,
        db: Database = Depends(get_db),
        _: None = Depends(require_admin),
    ) -> dict:
        return _review_observation(db, observation_id, "rejected")

    # ------------------------------------------------------------------ #
    # Автоматизация: снимки цен, резервные копии, импорт прайсов
    # ------------------------------------------------------------------ #

    @app.post("/api/admin/snapshots", tags=["admin"], summary="Создать снимок цен (сейчас или на дату)")
    def admin_create_snapshot(
        date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
        db: Database = Depends(get_db),
        settings: Settings = Depends(get_settings),
        _: None = Depends(require_admin),
    ) -> dict:
        if date is not None:
            try:
                datetime.strptime(date, "%Y-%m-%d")
            except ValueError as exc:
                raise HTTPException(status_code=422, detail="Дата должна быть в формате ГГГГ-ММ-ДД") from exc
        return {"snapshot": automation.create_snapshot(db, date, settings.timezone)}

    @app.get("/api/admin/snapshots", tags=["admin"], summary="Список снимков цен по датам")
    def admin_list_snapshots(
        limit: int = Query(default=30, ge=1, le=365),
        db: Database = Depends(get_db),
        _: None = Depends(require_admin),
    ) -> dict:
        items = db.list_snapshots(limit=limit)
        return {"total": len(items), "snapshots": items}

    @app.post("/api/admin/backup", tags=["admin"], summary="Создать резервную копию базы")
    def admin_create_backup(
        db: Database = Depends(get_db),
        settings: Settings = Depends(get_settings),
        _: None = Depends(require_admin),
    ) -> dict:
        return {"backup": automation.create_backup(db.path, settings.backup_dir, settings.backup_keep)}

    @app.get("/api/admin/backups", tags=["admin"], summary="Список резервных копий")
    def admin_list_backups(
        settings: Settings = Depends(get_settings),
        _: None = Depends(require_admin),
    ) -> dict:
        items = automation.list_backups(settings.backup_dir)
        return {"total": len(items), "backups": items}

    @app.post(
        "/api/admin/import/prices",
        tags=["admin"],
        summary="Импорт прайса из CSV/XLSX (mode=preview — проверка, mode=apply — загрузка)",
    )
    async def admin_import_prices(
        file: UploadFile = File(...),
        mode: str = Query(default="preview", pattern="^(preview|apply)$"),
        region_id: int | None = Query(default=None, ge=1),
        store: str | None = Query(default=None, max_length=120),
        db: Database = Depends(get_db),
        _: None = Depends(require_admin),
    ) -> dict:
        if region_id is not None and db.get_region(region_id) is None:
            raise HTTPException(status_code=422, detail="Регион не найден")
        content = await file.read()
        try:
            rows = importer.parse_price_file(file.filename or "", content)
        except importer.ImportFileError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return importer.process_price_rows(
            db,
            rows,
            default_region_id=region_id,
            default_store=store,
            filename=file.filename or "",
            mode=mode,
        )

    # ------------------------------------------------------------------ #
    # Страница администратора (простая модерация без Swagger)
    # ------------------------------------------------------------------ #

    admin_page_path = Path(__file__).resolve().parent.parent / "admin" / "index.html"

    @app.get("/admin", include_in_schema=False)
    @app.get("/admin/", include_in_schema=False)
    def admin_page() -> FileResponse:
        if not admin_page_path.is_file():
            raise HTTPException(status_code=404, detail="Страница администратора не найдена")
        return FileResponse(admin_page_path, media_type="text/html; charset=utf-8")

    # ------------------------------------------------------------------ #
    # Раздача фронтенда (только файлы из корня проекта, backend скрыт)
    # ------------------------------------------------------------------ #

    if settings.frontend_dir:
        frontend_dir = Path(settings.frontend_dir)

        @app.get("/", include_in_schema=False)
        def index_page() -> FileResponse:
            index = frontend_dir / "index.html"
            if not index.is_file():
                raise HTTPException(status_code=404, detail="index.html не найден")
            return FileResponse(index)

        @app.get("/{filename}", include_in_schema=False)
        def frontend_file(filename: str) -> FileResponse:
            if filename.startswith(".") or "/" in filename or "\\" in filename:
                raise HTTPException(status_code=404, detail="Файл не найден")
            path = frontend_dir / filename
            if path.is_file() and path.suffix.lower() in STATIC_SUFFIXES:
                return FileResponse(path)
            raise HTTPException(status_code=404, detail="Файл не найден")

    return app


app = create_app()
