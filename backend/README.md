# 🛠 Бэкенд калькулятора себестоимости

Локальный серверный слой: **FastAPI + SQLite**. Отдаёт каталог товаров России, регионы и города, принимает цены с полок (краудсорсинг) с модерацией и считает аналитику по категориям, маркам и регионам.

## Быстрый старт

```powershell
cd C:\Projects\cost-calculator\backend

# 1. Виртуальное окружение и зависимости (один раз)
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Запуск сервера
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

После запуска:

- **Сайт (калькулятор):** http://127.0.0.1:8000/
- **Swagger-документация API:** http://127.0.0.1:8000/docs
- **Проверка:** http://127.0.0.1:8000/api/health

При первом запуске автоматически создаётся база `data/app.db` и заполняется каталогом (100 групп, 310 товаров) и регионами (89 регионов, 16 446 городов и населённых пунктов). Повторный запуск данные не дублирует.

## Переменные окружения

| Переменная | По умолчанию | Описание |
|---|---|---|
| `DB_PATH` | `backend/data/app.db` | Путь к файлу SQLite |
| `ADMIN_TOKEN` | `dev-admin-token` | Токен для админских эндпоинтов (`X-Admin-Token`). **В продакшене обязательно заменить** |
| `AUTO_APPROVE` | `0` | `1` — новые цены сразу получают статус `approved` (без модерации); полезно для локальных экспериментов |
| `FRONTEND_DIR` | корень проекта | Папка со статикой фронтенда (`index.html`, `calc.js`, …); пусто — не раздавать |
| `CATALOG_JSON` | `backend/data/catalog.json` | Каталог для первичного заполнения БД |
| `REGIONS_JSON` | `backend/data/regions.json` | Справочник регионов и городов |
| `CORS_ORIGINS` | `*` | Разрешённые origin через запятую (для локальной разработки фронтенда с другого порта) |

Пример запуска с другим токеном (PowerShell):

```powershell
$env:ADMIN_TOKEN = "мой-секретный-токен"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

## API

| Метод | Путь | Что делает |
|---|---|---|
| GET | `/api/health` | Статус и количество записей в таблицах |
| GET | `/api/regions` | 89 регионов России (id, название, число городов) |
| GET | `/api/regions/{id}/cities?q=` | Города региона, поиск по подстроке (без учёта регистра) |
| GET | `/api/catalog?region_id=&category=&q=` | Каталог: категории → группы → товары. Для каждого товара: базовая цена (`base_price`), эффективная цена региона (`price`), источник (`price_source`: `catalog` / `user`), цена за кг/л/шт (`per_base_price`), цена за 100 г/мл (`per100_price`), отклонение от базовой (`change_percent`). Товары внутри группы отсортированы по цене за единицу |
| GET | `/api/analytics/summary?region_id=` | Сводка: покрытие данными, изменения по категориям, топ-10 групп по разбросу цен между марками, топ-10 отклонений региональных цен от базовых |
| GET | `/api/analytics/groups/{group_id}?region_id=` | Сравнение марок внутри группы: товары + статистика (мин/макс/среднее/медиана, разброс %, самая выгодная и самая дорогая марка) |
| POST | `/api/prices` | Внести цену товара в магазине (регион или город, магазин, цена, дата). Создаёт наблюдение в статусе `pending` (или `approved` при `AUTO_APPROVE=1`) |
| GET | `/api/admin/observations?status=&region_id=` | Список наблюдений для модерации (нужен `X-Admin-Token`) |
| POST | `/api/admin/observations/{id}/approve` | Одобрить наблюдение (`pending` → `approved`) |
| POST | `/api/admin/observations/{id}/reject` | Отклонить наблюдение (`pending` → `rejected`) |

### Как считается цена региона

1. Для пары «товар + регион» берётся **самое свежее одобренное наблюдение** (по `observed_at`, затем по `id`).
2. Если наблюдений нет — используется **базовая цена каталога** (федеральный ориентир), `price_source = "catalog"`.
3. После одобрения цены в регионе каталог, сортировка марок, статистика группы и сводная аналитика пересчитываются автоматически.

### Пример: внести цену и одобрить

```python
import httpx

BASE = "http://127.0.0.1:8000"
ADMIN = {"X-Admin-Token": "dev-admin-token"}

with httpx.Client(base_url=BASE) as c:
    # 1. Находим товар: молоко 2,5% «Простоквашино» (id=1)
    item = c.get("/api/catalog", params={"q": "Простоквашино", "category": "dairy"}).json()["categories"][0]["groups"][0]["items"][0]

    # 2. Вносим цену по Москве (region_id=1) — она попадёт на модерацию
    r = c.post("/api/prices", json={"item_id": item["id"], "price": 85, "region_id": 1, "store": "Магнит"})
    print(r.status_code, r.json()["message"])
    obs_id = r.json()["observation"]["id"]

    # 3. Админ одобряет
    r = c.post(f"/api/admin/observations/{obs_id}/approve", headers=ADMIN)
    print(r.json()["observation"]["status"])  # approved

    # 4. Смотрим результат по Москве
    summary = c.get("/api/analytics/summary", params={"region_id": 1}).json()
    print(summary["coverage"])
    print(summary["top_changes"][0])
```

Тот же сценарий удобно повторять в Swagger UI (`/docs`): сначала `POST /api/prices`, затем `POST /api/admin/observations/{id}/approve` с заголовком `X-Admin-Token: dev-admin-token`.

## Данные

- **`data/catalog.json`** — экспорт фронтенд-каталога (`../catalog.js`). После правок `catalog.js` пересоздать:
  ```powershell
  node scripts\export_catalog.js
  ```
  Цены в каталоге ориентировочные (средние по России, декабрь 2026) — это базовые цены для регионов без наблюдений.
- **`data/regions.json`** — регионы и населённые пункты из открытого API `hh.ru/areas` (89 регионов, 16 446 городов и сёл, снимок от 2026-12-16). Обновить:
  ```powershell
  .\.venv\Scripts\python.exe scripts\fetch_regions.py
  ```
- **`data/app.db`** — рабочая база SQLite (в git не попадает).

## Структура

```
backend/
├── app/
│   ├── config.py     # настройки из переменных окружения
│   ├── units.py      # единицы г/кг/мл/л/шт и пересчёт цен за кг/л/шт
│   ├── db.py         # схема SQLite и все запросы (регионы, каталог, наблюдения)
│   ├── analytics.py  # эффективные цены, разбросы, сводная аналитика
│   ├── schemas.py    # Pydantic-модели запросов
│   └── main.py       # FastAPI-приложение, роуты, модерация, раздача фронтенда
├── data/
│   ├── catalog.json  # 14 категорий, 100 групп, 310 товаров
│   ├── regions.json  # 89 регионов, 16 446 городов
│   └── app.db        # рабочая БД (создаётся при запуске, в git не хранится)
├── scripts/
│   ├── export_catalog.js  # catalog.js → data/catalog.json
│   └── fetch_regions.py   # hh.ru/areas → data/regions.json
├── tests/            # pytest: API, модерация, аналитика, единицы, статика
├── requirements.txt
├── pytest.ini
└── README.md
```

## Тесты

```powershell
cd C:\Projects\cost-calculator\backend
.\.venv\Scripts\python.exe -X utf8 -m pytest -v
```

Покрыто: заполнение БД, регионы и города, каталог и единицы измерения, фильтры, аналитика группы и сводка, полный цикл «внёс цену → модерация → цена в регионе и аналитике», выбор самого свежего наблюдения, автоопределение региона по городу, валидация ошибок, права админа, режим `AUTO_APPROVE`, раздача фронтенда без доступа к файлам бэкенда.

## Идеи для развития

- Пользовательские сессии/подписи наблюдений, ограничение частоты запросов (rate limit), капча/антиспам для `POST /api/prices`.
- Отклонение уже одобренных наблюдений и история цен (сейчас хранится только последняя эффективная цена).
- Импорт QR-чеков ФНС (`source = "receipt"`).
- Эндпоинт сравнения регионов между собой и динамики по месяцам.
- PostgreSQL и миграции (Alembic) при переезде на хостинг.
- Подключение фронтенда: выбор региона, каталог и аналитика из API, форма «внести цену».
