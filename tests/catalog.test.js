'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');

const catalog = require('../catalog.js');
const { perBasePrice, per100Price, perBaseLabel, UNITS } = require('../calc.js');

test('каталог: структура, объём и корректность данных', () => {
  assert.ok(Array.isArray(catalog.categories));
  assert.ok(catalog.categories.length >= 14, 'ожидаем не меньше 14 категорий');

  const ids = new Set();
  let groupsCount = 0;
  let productsCount = 0;

  for (const category of catalog.categories) {
    assert.ok(category.id && category.name, 'у категории должны быть id и name');
    assert.ok(category.groups.length > 0, `категория ${category.id} пуста`);
    for (const group of category.groups) {
      groupsCount += 1;
      assert.ok(group.name && group.products.length > 0);
      for (const p of group.products) {
        productsCount += 1;
        assert.ok(!ids.has(p.id), `дубликат id: ${p.id}`);
        ids.add(p.id);
        assert.ok(UNITS[p.unit], `неизвестная единица ${p.unit} у ${p.id}`);
        assert.ok(p.brand && p.packLabel && p.group && p.categoryName);
        assert.equal(p.name, `${p.group} «${p.brand}»`);
        assert.ok(p.amount > 0, `количество должно быть > 0 у ${p.id}`);
        assert.ok(p.price > 0, `цена должна быть > 0 у ${p.id}`);
        assert.ok(Number.isFinite(perBasePrice(p)) && perBasePrice(p) > 0);
      }
    }
  }

  assert.ok(groupsCount >= 90, `ожидаем не меньше 90 товарных групп, получили ${groupsCount}`);
  assert.ok(productsCount >= 300, `ожидаем не меньше 300 товаров, получили ${productsCount}`);
});

test('каталог: группа «Молоко 2,5%» — 10 марок, выгодная определяется по цене за литр', () => {
  const dairy = catalog.categories.find((c) => c.id === 'dairy');
  const milk = dairy.groups.find((g) => g.name === 'Молоко 2,5%');
  assert.equal(milk.products.length, 10);

  const rows = milk.products
    .map((p) => ({ brand: p.brand, pack: p.packLabel, price: p.price, base: perBasePrice(p), per100: per100Price(p) }))
    .sort((a, b) => a.base - b.base);

  // Самая выгодная по цене за литр — «Красная цена» (72 ₽/л), хотя упаковка «Моя цена» дешевле (74 ₽ за 0,9 л)
  assert.equal(rows[0].brand, 'Красная цена');
  assert.ok(Math.abs(rows[0].base - 72) < 1e-9);

  const myPrice = rows.find((r) => r.brand === 'Моя цена');
  assert.ok(Math.abs(myPrice.base - 74 / 0.9) < 1e-9);
  assert.ok(myPrice.base > rows[0].base, 'дешёвая упаковка не всегда выгоднее по литру');

  for (const row of rows) {
    assert.equal(perBaseLabel(milk.products[0].unit), 'л');
    assert.ok(Math.abs(row.per100 - row.base / 10) < 1e-9);
  }
});

test('каталог: все категории непустые и id уникальны', () => {
  const catIds = catalog.categories.map((c) => c.id);
  assert.equal(new Set(catIds).size, catIds.length);
  for (const category of catalog.categories) {
    const allProducts = category.groups.flatMap((g) => g.products);
    assert.ok(allProducts.length > 0, category.id);
    for (const p of allProducts) assert.equal(p.categoryId, category.id);
  }
});
