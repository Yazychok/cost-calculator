'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');

const {
  UNITS,
  compatibleUnits,
  normalizeUnit,
  unitLabel,
  perBaseLabel,
  per100Label,
  ingredientUnitCost,
  costPerBase,
  perBasePrice,
  per100Price,
  ingredientCost,
  calcRecipe,
} = require('../calc.js');

function approx(actual, expected, eps = 1e-9) {
  assert.ok(Math.abs(actual - expected) < eps, `expected ${expected}, got ${actual}`);
}

test('единицы измерения и совместимость', () => {
  assert.deepEqual(Object.keys(UNITS).sort(), ['g', 'kg', 'l', 'ml', 'pcs']);
  assert.deepEqual(compatibleUnits('g'), ['g', 'kg']);
  assert.deepEqual(compatibleUnits('kg'), ['g', 'kg']);
  assert.deepEqual(compatibleUnits('ml'), ['ml', 'l']);
  assert.deepEqual(compatibleUnits('l'), ['ml', 'l']);
  assert.deepEqual(compatibleUnits('pcs'), ['pcs']);
  assert.equal(normalizeUnit('kg'), 'kg');
  assert.equal(normalizeUnit('unknown'), 'g');
  assert.equal(normalizeUnit(undefined, 'pcs'), 'pcs');
  assert.equal(unitLabel('kg'), 'кг');
  assert.equal(unitLabel('l'), 'л');
  assert.equal(unitLabel('pcs'), 'шт');
  assert.equal(perBaseLabel('g'), 'кг');
  assert.equal(perBaseLabel('ml'), 'л');
  assert.equal(perBaseLabel('pcs'), 'шт');
  assert.equal(per100Label('kg'), '100 г');
  assert.equal(per100Label('l'), '100 мл');
  assert.equal(per100Label('pcs'), null);
});

test('цена за единицу упаковки: кг и литры', () => {
  approx(ingredientUnitCost({ price: 149, packAmount: 2, unit: 'kg' }), 74.5);
  assert.equal(ingredientUnitCost({ price: 92, packAmount: 1, unit: 'l' }), 92);
  approx(ingredientUnitCost({ price: 74, packAmount: 0.9, unit: 'l' }), 82.22222222222223);
});

test('costPerBase: 1 г / 1 мл / 1 шт', () => {
  approx(costPerBase({ price: 149, packAmount: 2, unit: 'kg' }), 0.0745);
  approx(costPerBase({ price: 149, packAmount: 2000, unit: 'g' }), 0.0745);
  assert.equal(costPerBase({ price: 92, packAmount: 1, unit: 'l' }), 0.092);
  approx(costPerBase({ price: 140, packAmount: 500, unit: 'ml' }), 0.28);
  assert.equal(costPerBase({ price: 120, packAmount: 10, unit: 'pcs' }), 12);
  assert.equal(costPerBase({ price: 100, packAmount: 0, unit: 'kg' }), 0);
  assert.equal(costPerBase(null), 0);
});

test('perBasePrice и per100Price дают сравнимые цены', () => {
  // мука 149 ₽ за 2 кг = 74,5 ₽/кг = 7,45 ₽ за 100 г
  approx(perBasePrice({ price: 149, packAmount: 2, unit: 'kg' }), 74.5);
  approx(per100Price({ price: 149, packAmount: 2, unit: 'kg' }), 7.45);
  // то же в граммах
  approx(perBasePrice({ price: 149, packAmount: 2000, unit: 'g' }), 74.5);
  // молоко 92 ₽ за 1 л = 92 ₽/л = 9,2 ₽ за 100 мл
  assert.equal(perBasePrice({ price: 92, packAmount: 1, unit: 'l' }), 92);
  approx(per100Price({ price: 92, packAmount: 1, unit: 'l' }), 9.2);
  // «Моя цена» 74 ₽ за 0,9 л = 82,22 ₽/л
  approx(perBasePrice({ price: 74, packAmount: 0.9, unit: 'l' }), 74 / 0.9);
  // яйца 120 ₽ за 10 шт = 12 ₽/шт, per100Price отсутствует
  assert.equal(perBasePrice({ price: 120, packAmount: 10, unit: 'pcs' }), 12);
  assert.equal(per100Price({ price: 120, packAmount: 10, unit: 'pcs' }), null);
});

test('ingredientCost: пересчёт между совместимыми единицами', () => {
  const flourKg = { price: 149, packAmount: 2, unit: 'kg' };
  approx(ingredientCost(flourKg, 180, 'g'), 13.41);
  approx(ingredientCost(flourKg, 0.18, 'kg'), 13.41);
  approx(ingredientCost({ price: 149, packAmount: 2000, unit: 'g' }, 0.18, 'kg'), 13.41);

  const milkL = { price: 92, packAmount: 1, unit: 'l' };
  assert.equal(ingredientCost(milkL, 300, 'ml'), 27.6);
  approx(ingredientCost(milkL, 0.3, 'l'), 27.6);
  approx(ingredientCost({ price: 140, packAmount: 500, unit: 'ml' }, 0.3, 'l'), 84);

  const eggs = { price: 120, packAmount: 10, unit: 'pcs' };
  assert.equal(ingredientCost(eggs, 4, 'pcs'), 48);

  // несовместимая единица игнорируется — берётся единица ингредиента
  assert.equal(ingredientCost(milkL, 1, 'g'), 92);
  assert.equal(ingredientCost(milkL, 0, 'ml'), 0);
});

test('calcRecipe понимает кг/л в ингредиентах и г/мл в рецепте', () => {
  const ings = [
    { id: 'flour', name: 'Мука (2 кг)', price: 149, packAmount: 2, unit: 'kg' },
    { id: 'milk', name: 'Молоко (1 л)', price: 92, packAmount: 1, unit: 'l' },
    { id: 'eggs', name: 'Яйца (10 шт)', price: 120, packAmount: 10, unit: 'pcs' },
  ];
  const recipe = {
    yieldCount: 4,
    items: [
      { ingredientId: 'flour', amount: 180, unit: 'g' },
      { ingredientId: 'milk', amount: 300, unit: 'ml' },
      { ingredientId: 'eggs', amount: 4, unit: 'pcs' },
      { ingredientId: 'unknown', amount: 10, unit: 'g' },
    ],
    markupPercent: 0,
    roundTo: 0,
  };
  const r = calcRecipe(recipe, ings);
  approx(r.items[0].cost, 13.41);
  approx(r.items[1].cost, 27.6);
  assert.equal(r.items[2].cost, 48);
  assert.equal(r.items[3].cost, 0);
  assert.deepEqual(r.items.map((i) => i.unit), ['g', 'ml', 'pcs', 'g']);
  approx(r.ingredientsCost, 13.41 + 27.6 + 48);
  approx(r.unitCost, (13.41 + 27.6 + 48) / 4);
});

test('calcRecipe: несовместимая единица в строке рецепта заменяется единицей ингредиента', () => {
  const ings = [{ id: 'milk', name: 'Молоко', price: 92, packAmount: 1, unit: 'l' }];
  const r = calcRecipe({ yieldCount: 1, items: [{ ingredientId: 'milk', amount: 1, unit: 'g' }] }, ings);
  // единица 'g' несовместима с литрами → количество трактуется в литрах
  assert.equal(r.items[0].unit, 'l');
  assert.equal(r.items[0].cost, 92);
});
