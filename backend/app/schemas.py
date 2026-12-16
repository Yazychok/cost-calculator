from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class PriceObservationCreate(BaseModel):
    """Цена, которую пользователь увидел на полке (или в чеке)."""

    item_id: int = Field(..., ge=1, description="ID товара из каталога (/api/catalog)")
    price: float = Field(..., gt=0, le=1_000_000, description="Цена за упаковку, ₽")
    region_id: int | None = Field(default=None, ge=1, description="Регион (можно не указывать, если указан город)")
    city_id: int | None = Field(default=None, ge=1, description="Город (регион определится сам)")
    store: str | None = Field(default=None, max_length=120, description="Магазин / сеть, например «Магнит»")
    note: str | None = Field(default=None, max_length=300, description="Комментарий (акция, скидка и т.п.)")
    observed_at: datetime | None = Field(default=None, description="Когда наблюдалась цена (по умолчанию — сейчас)")

    @field_validator("store", "note")
    @classmethod
    def _strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None
