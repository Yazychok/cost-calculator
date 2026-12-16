/*
 * Ядро расчётов калькулятора себестоимости.
 * Чистые функции без привязки к DOM — используются в браузере (window.CostCalc)
 * и в тестах Node (require('../calc.js')).
 */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.CostCalc = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const UNITS = {
    g: { label: 'г' },
    ml: { label: 'мл' },
    pcs: { label: 'шт' },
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

  /** Округляет цену вверх до кратного step. step <= 1 — без округления. */
  function roundUpTo(value, step) {
    const v = nonNegative(value);
    const s = toNumber(step, 0);
    if (s <= 1) return v;
    const result = Math.ceil(v / s - 1e-9) * s;
    return result === 0 ? 0 : result;
  }

  /** Стоимость одной единицы ингредиента (1 г / 1 мл / 1 шт). */
  function ingredientUnitCost(ingredient) {
    if (!ingredient) return 0;
    const amount = nonNegative(ingredient.packAmount);
    if (amount <= 0) return 0;
    return nonNegative(ingredient.price) / amount;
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
      const cost = ing ? ingredientUnitCost(ing) * amount : 0;
      ingredientsCost += cost;
      items.push({ ingredientId: item.ingredientId, ingredient: ing, amount, cost });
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

  return { UNITS, toNumber, nonNegative, roundUpTo, ingredientUnitCost, calcRecipe };
});
