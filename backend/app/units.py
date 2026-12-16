"""Единицы измерения и пересчёт цен за кг / л / шт.

Повторяет логику calc.js, чтобы сервер и клиент считали одинаково.
"""
from __future__ import annotations

UNITS = {
    "g": {"label": "г", "dim": "mass", "factor": 1.0},
    "kg": {"label": "кг", "dim": "mass", "factor": 1000.0},
    "ml": {"label": "мл", "dim": "volume", "factor": 1.0},
    "l": {"label": "л", "dim": "volume", "factor": 1000.0},
    "pcs": {"label": "шт", "dim": "count", "factor": 1.0},
}

DIMS = {
    "mass": {"per_label": "кг", "per100_label": "100 г", "per_base_count": 1000.0, "base": "g"},
    "volume": {"per_label": "л", "per100_label": "100 мл", "per_base_count": 1000.0, "base": "ml"},
    "count": {"per_label": "шт", "per100_label": None, "per_base_count": 1.0, "base": "pcs"},
}


def normalize_unit(unit: str | None, fallback: str = "g") -> str:
    return unit if unit in UNITS else fallback


def unit_label(unit: str | None) -> str:
    return UNITS[normalize_unit(unit)]["label"]


def per_base_label(unit: str | None) -> str:
    return DIMS[UNITS[normalize_unit(unit)]["dim"]]["per_label"]


def per100_label(unit: str | None) -> str | None:
    return DIMS[UNITS[normalize_unit(unit)]["dim"]]["per100_label"]


def cost_per_base(price: float, pack_amount: float, unit: str | None) -> float:
    """Себестоимость 1 базовой единицы: 1 г, 1 мл или 1 шт."""
    unit = normalize_unit(unit)
    pack_base = float(pack_amount) * UNITS[unit]["factor"]
    if pack_base <= 0:
        return 0.0
    return float(price) / pack_base


def per_base_price(price: float, pack_amount: float, unit: str | None) -> float:
    """Сравнимая цена: ₽ за кг, ₽ за л или ₽ за шт."""
    unit = normalize_unit(unit)
    return cost_per_base(price, pack_amount, unit) * DIMS[UNITS[unit]["dim"]]["per_base_count"]


def per100_price(price: float, pack_amount: float, unit: str | None) -> float | None:
    """Цена за 100 г / 100 мл; для штук — None."""
    unit = normalize_unit(unit)
    dim = UNITS[unit]["dim"]
    if dim == "count":
        return None
    return cost_per_base(price, pack_amount, unit) * 100.0
