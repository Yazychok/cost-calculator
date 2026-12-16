/*
 * Ядро расчётов калькулятора себестоимости.
 * Чистые функции без привязки к DOM — используются в браузере (window.CostCalc)
 * и в тестах Node (require('../calc.js')).
 *
 * Единицы измерения:
 *   масса:  г (g) = 1, кг (kg) = 1000
 *   объём:  мл (ml) = 1, л (l) = 1000
 *   штуки:  шт (pcs) = 1
 */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.CostCalc = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const UNITS = {
    g: { label: 'г', dim: 'mass', factor: 1 },
    kg: { label: 'кг', dim: 'mass', factor: 1000 },
    ml: { label: 'мл', dim: 'volume', factor: 1 },
    l: { label: 'л', dim: 'volume', factor: 1000 },
    pcs: { label: 'шт', dim: 'count', factor: 1 },
  };

  const DIMS = {
    mass: { perLabel: 'кг', per100Label: '100 г', base: 'g', perBaseCount: 1000 },
    volume: { perLabel: 'л', per100Label: '100 мл', base: 'ml', perBaseCount: 1000 },
    count: { perLabel: 'шт', per100Label: null, base: 'pcs', perBaseCount: 1 },
  };

  function toNumber(value, fallback = 0) {
    if (typeof value === 'number') return Number.isFinite(value) ? value : fallback;
    if (value === null || value === undefined) return fallback;
    const n = parseFloat(String(value).replace(/\s+/g, '').replace(',', '.'));
    return Number.isFinite(n) ? n : fallback;
  }

  function nonNegative(value) {
    return Math.max(0, toNumber(value, 0));
  }

  function normalizeUnit(unit, fallback = 'g') {
    return UNITS[unit] ? unit : fallback;
  }

  function unitLabel(unit) {
    return UNITS[normalizeUnit(unit)].label;
  }

  function unitDim(unit) {
    return UNITS[normalizeUnit(unit)].dim;
  }

  /** Единицы, совместимые с данной (для одной размерности). */
  function compatibleUnits(unit) {
    const dim = unitDim(unit);
    return Object.keys(UNITS).filter((u) => UNITS[u].dim === dim);
  }

  /** Цена за 1 единицу выбранной размерности: ₽/кг, ₽/л или ₽/шт. */
  function perBaseLabel(unit) {
    return DIMS[unitDim(unit)].perLabel;
  }

  /** Подпись для цены за 100 г / 100 мл; для штук — null. */
  function per100Label(unit) {
    return DIMS[unitDim(unit)].per100Label;
  }

  /** Округляет цену вверх до кратного step. step <= 1 — без округления. */
  function roundUpTo(value, step) {
    const v = nonNegative(value);
    const s = toNumber(step, 0);
    if (s <= 1) return v;
    const result = Math.ceil(v / s - 1e-9) * s;
    return result === 0 ? 0 : result;
  }

  /** Стоимость одной единицы упаковки (1 г / 1 кг / 1 мл / 1 л / 1 шт — как указано в товаре). */
  function ingredientUnitCost(ingredient) {
    if (!ingredient) return 0;
    const amount = nonNegative(ingredient.packAmount);
    if (amount <= 0) return 0;
    return nonNegative(ingredient.price) / amount;
  }

  /** Себестоимость 1 базовой единицы: 1 г, 1 мл или 1 шт. */
  function costPerBase(ingredient) {
    if (!ingredient) return 0;
    const unit = normalizeUnit(ingredient.unit);
    const packBase = nonNegative(ingredient.packAmount) * UNITS[unit].factor;
    if (packBase <= 0) return 0;
    return nonNegative(ingredient.price) / packBase;
  }

  /** Сравнимая цена: ₽/кг, ₽/л или ₽/шт. */
  function perBasePrice(ingredient) {
    const unit = normalizeUnit(ingredient && ingredient.unit);
    return costPerBase(ingredient) * DIMS[UNITS[unit].dim].perBaseCount;
  }

  /** Цена за 100 г / 100 мл; для штук — null. */
  function per100Price(ingredient) {
    const unit = normalizeUnit(ingredient && ingredient.unit);
    const dim = UNITS[unit].dim;
    if (dim === 'count') return null;
    return costPerBase(ingredient) * 100;
  }

  /**
   * Стоимость amount единиц unit для ингредиента.
   * Если unit несовместим с единицей ингредиента (например, граммы для жидкости),
   * используется единица ингредиента.
   */
  function ingredientCost(ingredient, amount, unit) {
    if (!ingredient) return 0;
    const ingUnit = normalizeUnit(ingredient.unit);
    const useUnit = compatibleUnits(ingUnit).includes(unit) ? unit : ingUnit;
    const packAmount = nonNegative(ingredient.packAmount);
    if (packAmount <= 0) return 0;
    const ratio = UNITS[useUnit].factor / UNITS[ingUnit].factor;
    return (nonNegative(ingredient.price) / packAmount) * nonNegative(amount) * ratio;
  }

  /**
   * Полный расчёт рецепта.
   * @param {object} recipe
   * @param {Array} ingredients — справочник ингредиентов
   */
  function calcRecipe(recipe, ingredients) {
    const byId = new Map((ingredients || []).map((ing) => [ing.id, ing]));

    const items = [];
    let ingredientsCost = 0;
    for (const item of (recipe && recipe.items) || []) {
      const ing = byId.get(item.ingredientId) || null;
      const amount = nonNegative(item.amount);
      const ingUnit = ing ? normalizeUnit(ing.unit) : 'g';
      const unit = ing && compatibleUnits(ingUnit).includes(item.unit) ? item.unit : ingUnit;
      const cost = ing ? ingredientCost(ing, amount, unit) : 0;
      ingredientsCost += cost;
      items.push({ ingredientId: item.ingredientId, ingredient: ing, amount, unit, cost });
    }

    const wastePercent = nonNegative(recipe && recipe.wastePercent);
    const wasteCost = ingredientsCost * wastePercent / 100;

    const extras = (recipe && recipe.extraCosts) || {};
    const packaging = nonNegative(extras.packaging);
    const utilities = nonNegative(extras.utilities);
    const delivery = nonNegative(extras.delivery);
    const other = nonNegative(extras.other);
    const laborHours = nonNegative(extras.laborHours);
    const hourlyRate = nonNegative(extras.hourlyRate);
    const laborCost = laborHours * hourlyRate;

    const totalCost =
      ingredientsCost + wasteCost + packaging + utilities + delivery + other + laborCost;

    const rawYield = nonNegative(recipe && recipe.yieldCount);
    const yieldCount = rawYield > 0 ? rawYield : 1;
    const unitCost = totalCost / yieldCount;

    const markupPercent = nonNegative(recipe && recipe.markupPercent);
    const rawUnitPrice = unitCost * (1 + markupPercent / 100);
    const unitPrice = roundUpTo(rawUnitPrice, recipe && recipe.roundTo);
    const revenue = unitPrice * yieldCount;
    const profit = revenue - totalCost;
    const marginPercent = revenue > 0 ? (profit / revenue) * 100 : 0;
    const markupActualPercent = totalCost > 0 ? (profit / totalCost) * 100 : 0;

    const structure = [];
    for (const item of items) {
      if (item.cost > 0) {
        structure.push({
          key: 'ing:' + item.ingredientId,
          label: (item.ingredient && item.ingredient.name) || 'Без названия',
          cost: item.cost,
        });
      }
    }
    if (wasteCost > 0) structure.push({ key: 'waste', label: 'Брак и потери', cost: wasteCost });
    if (laborCost > 0) structure.push({ key: 'labor', label: 'Работа', cost: laborCost });
    if (packaging > 0) structure.push({ key: 'packaging', label: 'Упаковка', cost: packaging });
    if (utilities > 0) structure.push({ key: 'utilities', label: 'Электричество и прочее', cost: utilities });
    if (delivery > 0) structure.push({ key: 'delivery', label: 'Доставка', cost: delivery });
    if (other > 0) structure.push({ key: 'other', label: 'Прочие расходы', cost: other });

    for (const row of structure) {
      row.sharePercent = totalCost > 0 ? row.cost / totalCost * 100 : 0;
    }
    structure.sort((a, b) => b.cost - a.cost);

    return {
      items,
      ingredientsCost,
      wastePercent,
      wasteCost,
      packaging,
      utilities,
      delivery,
      other,
      laborHours,
      hourlyRate,
      laborCost,
      totalCost,
      yieldCount,
      unitCost,
      markupPercent,
      rawUnitPrice,
      unitPrice,
      revenue,
      profit,
      marginPercent,
      markupActualPercent,
      structure,
    };
  }

  return {
    UNITS,
    DIMS,
    toNumber,
    nonNegative,
    normalizeUnit,
    unitLabel,
    compatibleUnits,
    perBaseLabel,
    per100Label,
    roundUpTo,
    ingredientUnitCost,
    costPerBase,
    perBasePrice,
    per100Price,
    ingredientCost,
    calcRecipe,
  };
});
