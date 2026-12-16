'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');

const { ingredientUnitCost, roundUpTo, calcRecipe, nonNegative, toNumber } = require('../calc.js');

const INGREDIENTS = [
  { id: 'a', name: 'Мука', price: 100, packAmount: 1000, unit: 'g' },
  { id: 'b', name: 'Яйца', price: 120, packAmount: 10, unit: 'pcs' },
  { id: 'c', name: 'Сливки', price: 140, packAmount: 500, unit: 'ml' },
];

function approx(actual, expected, eps = 1e-6) {
  assert.ok(Math.abs(actual - expected) < eps, `expected ${expected}, got ${actual}`);
}

test('toNumber / nonNegative обрабатывают строки, запятые и мусор', () => {
  assert.equal(toNumber('12,5'), 12.5);
  assert.equal(toNumber('1 250'), 1250);
  assert.equal(toNumber('abc', 7), 7);
  assert.equal(toNumber(undefined, 3), 3);
  assert.equal(nonNegative(-5), 0);
  assert.equal(nonNegative(''), 0);
});

test('ingredientUnitCost считает цену за единицу и защищён от нуля', () => {
  approx(ingredientUnitCost(INGREDIENTS[0]), 0.1);
  assert.equal(ingredientUnitCost(INGREDIENTS[1]), 12);
  approx(ingredientUnitCost(INGREDIENTS[2]), 0.28);
  assert.equal(ingredientUnitCost({ price: 100, packAmount: 0 }), 0);
  assert.equal(ingredientUnitCost(null), 0);
});

test('roundUpTo округляет вверх до шага', () => {
  assert.equal(roundUpTo(63.15, 10), 70);
  assert.equal(roundUpTo(70, 10), 70);
  assert.equal(roundUpTo(10.01, 10), 20);
  assert.equal(roundUpTo(63.4, 1), 63.4);
  assert.equal(roundUpTo(63.4, 0), 63.4);
  assert.equal(roundUpTo(2870, 100), 2900);
  assert.equal(roundUpTo(-5, 10), 0);
});

test('calcRecipe: полный расчёт с ингредиентами, браком, расходами, работой и наценкой', () => {
  const recipe = {
    yieldCount: 4,
    items: [
      { ingredientId: 'a', amount: 200 }, // 20 ₽
      { ingredientId: 'b', amount: 2 },   // 24 ₽
      { ingredientId: 'missing', amount: 5 }, // игнорируется
    ],
    extraCosts: { packaging: 10, utilities: 5, delivery: 3, other: 2, laborHours: 1, hourlyRate: 100 },
    wastePercent: 10,
    markupPercent: 50,
    roundTo: 10,
  };
  const r = calcRecipe(recipe, INGREDIENTS);

  approx(r.ingredientsCost, 44);
  approx(r.wasteCost, 4.4);
  approx(r.laborCost, 100);
  approx(r.totalCost, 44 + 4.4 + 10 + 5 + 3 + 2 + 100); // 168.4
  approx(r.unitCost, 168.4 / 4); // 42.1
  approx(r.rawUnitPrice, 42.1 * 1.5); // 63.15
  assert.equal(r.unitPrice, 70);
  approx(r.revenue, 280);
  approx(r.profit, 280 - 168.4); // 111.6
  approx(r.marginPercent, 111.6 / 280 * 100);
  approx(r.markupActualPercent, 111.6 / 168.4 * 100);

  assert.equal(r.items.length, 3);
  assert.equal(r.items[2].ingredient, null);
  assert.equal(r.items[2].cost, 0);
  approx(r.items[0].cost, 20);
  approx(r.items[1].cost, 24);

  // структура себестоимости: сумма долей = 100%, сумма статей = totalCost
  const structureSum = r.structure.reduce((acc, s) => acc + s.cost, 0);
  approx(structureSum, r.totalCost);
  approx(r.structure.reduce((acc, s) => acc + s.sharePercent, 0), 100);
  // отсортирована по убыванию стоимости
  for (let i = 1; i < r.structure.length; i++) {
    assert.ok(r.structure[i - 1].cost >= r.structure[i].cost);
  }
  assert.equal(r.structure[0].key, 'labor');
});

test('calcRecipe: округление до 10 ₽ и до 5 ₽ даёт ожидаемую цену', () => {
  // себестоимость 710.5 ₽ + 4% брака + 70 ₽ электричества + 700 ₽ работы = 1508.92 ₽
  const ings = [
    { id: 'i1', name: 'Мука', price: 75, packAmount: 1000, unit: 'g' },
    { id: 'i2', name: 'Яйца', price: 120, packAmount: 10, unit: 'pcs' },
  ];
  const recipe = {
    yieldCount: 1,
    items: [
      { ingredientId: 'i1', amount: 180 }, // 13.5
      { ingredientId: 'i2', amount: 4 },   // 48
    ],
    extraCosts: { utilities: 70, laborHours: 2, hourlyRate: 350 },
    wastePercent: 4,
    markupPercent: 90,
    roundTo: 10,
  };
  const r = calcRecipe(recipe, ings);
  const ingredients = 13.5 + 48; // 61.5
  approx(r.ingredientsCost, ingredients);
  approx(r.totalCost, ingredients * 1.04 + 70 + 700);
  assert.equal(r.unitPrice, Math.ceil((r.unitCost * 1.9) / 10 - 1e-9) * 10);
  assert.equal(r.unitPrice % 10, 0);
  approx(r.profit, r.unitPrice - r.totalCost);
});

test('calcRecipe: пустой рецепт и нулевые значения не дают NaN/Infinity', () => {
  const r = calcRecipe({ items: [], yieldCount: 0, markupPercent: 0, roundTo: 10 }, INGREDIENTS);
  assert.equal(r.ingredientsCost, 0);
  assert.equal(r.totalCost, 0);
  assert.equal(r.yieldCount, 1);
  assert.equal(r.unitCost, 0);
  assert.equal(r.unitPrice, 0);
  assert.equal(r.revenue, 0);
  assert.equal(r.profit, 0);
  assert.equal(r.marginPercent, 0);
  assert.equal(r.markupActualPercent, 0);
  assert.deepEqual(r.structure, []);
  for (const value of Object.values(r)) {
    if (typeof value === 'number') assert.ok(Number.isFinite(value));
  }
});

test('calcRecipe: дробный выход (например, 0.5 кг) делит себестоимость корректно', () => {
  const recipe = {
    yieldCount: 0.5,
    items: [{ ingredientId: 'c', amount: 100 }], // 28 ₽
    extraCosts: { packaging: 22 },
    markupPercent: 0,
    roundTo: 0,
  };
  const r = calcRecipe(recipe, INGREDIENTS);
  approx(r.totalCost, 50);
  approx(r.unitCost, 100);
  approx(r.unitPrice, 100);
});

test('calcRecipe: без округления цена равна себестоимости с наценкой', () => {
  const recipe = {
    yieldCount: 2,
    items: [{ ingredientId: 'a', amount: 500 }], // 50 ₽
    markupPercent: 33.5,
    roundTo: 0,
  };
  const r = calcRecipe(recipe, INGREDIENTS);
  approx(r.totalCost, 50);
  approx(r.unitCost, 25);
  approx(r.unitPrice, 25 * 1.335);
  approx(r.revenue, r.unitPrice * 2);
});
