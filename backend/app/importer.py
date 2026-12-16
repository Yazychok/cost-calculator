"""Импорт прайсов из CSV / Excel (.xlsx) для администратора.

Ожидаемые столбцы (регистр и пробелы не важны, есть русские псевдонимы):
    external_id или item_id — идентификатор товара из каталога
    price                    — цена за упаковку, ₽
    region_id / city_id      — регион или город (можно не указывать, если регион выбран в форме)
    store                    — магазин / сеть (необязательно)
    observed_at              — дата наблюдения (необязательно)
    note                     — комментарий (необязательно)
"""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from app.db import Database

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ROWS = 5000

HEADER_ALIASES = {
    "external_id": "external_id",
    "externalid": "external_id",
    "код": "external_id",
    "код_товара": "external_id",
    "артикул": "external_id",
    "внешний_id": "external_id",
    "item_id": "item_id",
    "id": "item_id",
    "id_товара": "item_id",
    "price": "price",
    "цена": "price",
    "цена_руб": "price",
    "region_id": "region_id",
    "регион": "region_id",
    "region": "region_id",
    "city_id": "city_id",
    "город": "city_id",
    "city": "city_id",
    "store": "store",
    "магазин": "store",
    "сеть": "store",
    "observed_at": "observed_at",
    "дата": "observed_at",
    "дата_наблюдения": "observed_at",
    "note": "note",
    "комментарий": "note",
    "примечание": "note",
}


class ImportFileError(ValueError):
    """Ошибка чтения файла импорта (понятный текст для пользователя)."""


def _normalize_header(value: Any) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"[\s\-]+", "_", text)
    return HEADER_ALIASES.get(text, text)


def _rows_from_csv(content: bytes) -> list[tuple[int, dict]]:
    text: str | None = None
    for encoding in ("utf-8-sig", "cp1251", "utf-8"):
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ImportFileError("Не удалось определить кодировку файла (поддерживаются UTF-8 и Windows-1251)")

    lines = text.splitlines()
    sample = "\n".join(lines[:10])
    delimiter = ";"
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=";,\t")
        delimiter = dialect.delimiter
    except csv.Error:
        first_line = lines[0] if lines else ""
        delimiter = "," if first_line.count(",") > first_line.count(";") else ";"

    try:
        all_rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    except csv.Error as exc:
        raise ImportFileError(f"Не удалось разобрать CSV: {exc}") from exc
    if not all_rows:
        raise ImportFileError("Файл пуст")

    headers = [_normalize_header(h) for h in all_rows[0]]
    if not any(h in ("external_id", "item_id") for h in headers):
        raise ImportFileError("В первой строке нужны заголовки столбцов: external_id (или item_id), price, …")
    if "price" not in headers:
        raise ImportFileError("В файле нет столбца price (цена)")

    rows: list[tuple[int, dict]] = []
    for index, raw in enumerate(all_rows[1:], start=2):
        if not any(str(cell).strip() for cell in raw):
            continue
        data: dict[str, str] = {}
        for col, header in enumerate(headers):
            if not header:
                continue
            value = raw[col] if col < len(raw) else ""
            data[header] = str(value).strip()
        rows.append((index, data))
    return rows


def _rows_from_xlsx(content: bytes) -> list[tuple[int, dict]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover
        raise ImportFileError("Для импорта Excel установите пакет openpyxl") from exc
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise ImportFileError("Не удалось открыть Excel-файл (.xlsx)") from exc

    try:
        sheet = workbook.worksheets[0]
        all_rows: list[list[Any]] = []
        for row in sheet.iter_rows(values_only=True):
            values = list(row)
            if any(str(v).strip() for v in values if v is not None):
                all_rows.append(values)
    finally:
        workbook.close()

    if not all_rows:
        raise ImportFileError("Файл пуст")

    headers = [_normalize_header(h) for h in all_rows[0]]
    if not any(h in ("external_id", "item_id") for h in headers):
        raise ImportFileError("В первой строке нужны заголовки столбцов: external_id (или item_id), price, …")
    if "price" not in headers:
        raise ImportFileError("В файле нет столбца price (цена)")

    rows: list[tuple[int, dict]] = []
    for index, raw in enumerate(all_rows[1:], start=2):
        data: dict[str, str] = {}
        for col, header in enumerate(headers):
            if not header:
                continue
            value = raw[col] if col < len(raw) else ""
            if value is None:
                value = ""
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            data[header] = str(value).strip()
        rows.append((index, data))
    return rows


def parse_price_file(filename: str, content: bytes) -> list[tuple[int, dict]]:
    """Читает CSV или XLSX и возвращает список (номер_строки, {столбец: значение})."""
    if not content:
        raise ImportFileError("Файл пуст")
    if len(content) > MAX_FILE_BYTES:
        raise ImportFileError("Файл слишком большой (максимум 5 МБ)")
    name = (filename or "").lower()
    if name.endswith((".xlsx", ".xlsm")):
        rows = _rows_from_xlsx(content)
    elif name.endswith((".csv", ".txt")):
        rows = _rows_from_csv(content)
    else:
        raise ImportFileError("Поддерживаются файлы .csv и .xlsx")
    if len(rows) > MAX_ROWS:
        raise ImportFileError(f"Слишком много строк (максимум {MAX_ROWS})")
    return rows


def _parse_int(value: Any) -> int | None:
    if value is None:
        return None
    text = str(value).strip().replace(" ", "")
    if not text:
        return None
    try:
        number = float(text.replace(",", "."))
    except ValueError:
        return None
    if not number.is_integer():
        return None
    return int(number)


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        result = value
    else:
        text = str(value or "").strip()
        if not text:
            return None
        result = None
        for candidate in (text, text.replace("Z", "+00:00")):
            try:
                result = datetime.fromisoformat(candidate)
                break
            except ValueError:
                continue
        if result is None:
            for fmt in ("%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d.%m.%Y"):
                try:
                    result = datetime.strptime(text, fmt)
                    break
                except ValueError:
                    continue
        if result is None:
            return None
    if result.tzinfo is None:
        result = result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def process_price_rows(
    db: Database,
    rows: list[tuple[int, dict]],
    *,
    default_region_id: int | None = None,
    default_store: str | None = None,
    filename: str = "",
    mode: str = "preview",
) -> dict:
    """Проверяет строки и (в режиме apply) создаёт одобренные наблюдения source='manual'."""
    now = datetime.now(timezone.utc)
    errors: list[dict] = []
    valid: list[dict] = []

    for row_number, data in rows:
        try:
            item = None
            item_id_raw = data.get("item_id")
            external_id = str(data.get("external_id") or "").strip()
            if item_id_raw not in ("", None):
                item_id = _parse_int(item_id_raw)
                if item_id is None:
                    raise ValueError("item_id должен быть целым числом")
                item = db.get_item(item_id)
            elif external_id:
                item = db.get_item_by_external_id(external_id)
            if item is None:
                raise ValueError("товар не найден (проверьте item_id / external_id)")

            price_text = str(data.get("price") or "").replace(" ", "").replace(",", ".")
            try:
                price = float(price_text)
            except ValueError as exc:
                raise ValueError("цена должна быть числом") from exc
            if not (0 < price <= 1_000_000):
                raise ValueError("цена должна быть больше 0 и не больше 1 000 000")

            region_id = default_region_id
            if data.get("region_id") not in ("", None):
                row_region = _parse_int(data.get("region_id"))
                if row_region is None:
                    raise ValueError("region_id должен быть целым числом")
                region_id = row_region

            city_id: int | None = None
            if data.get("city_id") not in ("", None):
                city_id = _parse_int(data.get("city_id"))
                city = db.get_city(city_id) if city_id is not None else None
                if city is None:
                    raise ValueError("город не найден (city_id)")
                if region_id is not None and int(city["region_id"]) != int(region_id):
                    raise ValueError("город не относится к указанному региону")
                region_id = int(city["region_id"])

            if region_id is None:
                raise ValueError(
                    "не указан регион (выберите регион в форме или добавьте столбец region_id / city_id)"
                )
            if db.get_region(region_id) is None:
                raise ValueError("регион не найден (region_id)")

            observed_at = now
            if data.get("observed_at") not in ("", None):
                parsed = _parse_datetime(data.get("observed_at"))
                if parsed is None:
                    raise ValueError("не удалось разобрать дату observed_at (нужен формат ГГГГ-ММ-ДД или ДД.ММ.ГГГГ)")
                observed_at = parsed
            if observed_at > now + timedelta(days=1):
                raise ValueError("дата наблюдения не может быть в будущем")

            store = str(data.get("store") or "").strip() or str(default_store or "").strip() or None
            if store and len(store) > 120:
                store = store[:120]
            note = str(data.get("note") or "").strip() or None
            if note and len(note) > 300:
                note = note[:300]

            valid.append(
                {
                    "row": row_number,
                    "item_id": int(item["id"]),
                    "item_name": item["name"],
                    "pack_label": item["pack_label"],
                    "price": round(price, 2),
                    "region_id": int(region_id),
                    "city_id": city_id,
                    "store": store,
                    "observed_at": observed_at.isoformat(timespec="seconds"),
                    "note": note,
                }
            )
        except ValueError as exc:
            errors.append({"row": row_number, "error": str(exc)})

    created = 0
    if mode == "apply":
        moderation_note = "Импорт прайса: " + (filename or "файл")
        for row in valid:
            db.create_observation(
                item_id=row["item_id"],
                region_id=row["region_id"],
                city_id=row["city_id"],
                store=row["store"],
                price=row["price"],
                observed_at=row["observed_at"],
                status="approved",
                source="manual",
                note=row["note"],
                moderation_note=moderation_note,
            )
            created += 1

    sample = [
        {
            key: row[key]
            for key in ("row", "item_name", "pack_label", "price", "region_id", "city_id", "store", "observed_at")
        }
        for row in valid[:5]
    ]

    return {
        "mode": mode,
        "filename": filename or "",
        "total_rows": len(rows),
        "valid_rows": len(valid),
        "created": created,
        "errors_count": len(errors),
        "errors": errors[:50],
        "sample": sample,
    }
