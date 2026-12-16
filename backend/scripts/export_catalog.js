/*
 * Экспортирует фронтенд-каталог (../catalog.js) в JSON для бэкенда.
 * Запуск из backend:  node scripts/export_catalog.js
 * Перезапускать после любых изменений catalog.js.
 */
'use strict';

const fs = require('node:fs');
const path = require('node:path');

const catalog = require('../../catalog.js');
const out = path.join(__dirname, '..', 'data', 'catalog.json');

const payload = {
  updated: catalog.updated,
  categories: catalog.categories.map((cat) => ({
    id: cat.id,
    name: cat.name,
    groups: cat.groups.map((group) => ({
      name: group.name,
      products: group.products.map((p) => ({
        id: p.id,
        brand: p.brand,
        name: p.name,
        pack_label: p.packLabel,
        amount: p.amount,
        unit: p.unit,
        price: p.price,
      })),
    })),
  })),
};

fs.mkdirSync(path.dirname(out), { recursive: true });
fs.writeFileSync(out, JSON.stringify(payload), 'utf8');

let groups = 0;
let products = 0;
for (const cat of catalog.categories) {
  groups += cat.groups.length;
  for (const g of cat.groups) products += g.products.length;
}
console.log(
  `catalog.json: категорий ${catalog.categories.length}, групп ${groups}, товаров ${products}, ` +
    `размер ${(fs.statSync(out).size / 1024).toFixed(1)} КБ`
);
