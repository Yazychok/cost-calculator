import pytest

from app.units import (
    cost_per_base,
    normalize_unit,
    per100_label,
    per100_price,
    per_base_label,
    per_base_price,
    unit_label,
)


def test_labels_and_normalize():
    assert normalize_unit("kg") == "kg"
    assert normalize_unit("unknown") == "g"
    assert normalize_unit(None, "pcs") == "pcs"
    assert unit_label("kg") == "кг"
    assert per_base_label("g") == "кг"
    assert per_base_label("ml") == "л"
    assert per_base_label("pcs") == "шт"
    assert per100_label("kg") == "100 г"
    assert per100_label("l") == "100 мл"
    assert per100_label("pcs") is None


def test_per_base_and_per100():
    assert per_base_price(149, 2, "kg") == pytest.approx(74.5)
    assert per_base_price(149, 2000, "g") == pytest.approx(74.5)
    assert per_base_price(92, 1, "l") == pytest.approx(92.0)
    assert per_base_price(74, 0.9, "l") == pytest.approx(74 / 0.9)
    assert per_base_price(120, 10, "pcs") == pytest.approx(12.0)
    assert per_base_price(100, 0, "kg") == 0.0

    assert per100_price(149, 2, "kg") == pytest.approx(7.45)
    assert per100_price(92, 1, "l") == pytest.approx(9.2)
    assert per100_price(120, 10, "pcs") is None
    assert cost_per_base(140, 500, "ml") == pytest.approx(0.28)
