(function () {
  'use strict';

  const {
    calcRecipe,
    ingredientUnitCost,
    nonNegative,
    normalizeUnit,
    compatibleUnits,
    unitLabel,
    perBasePrice,
    per100Price,
    perBaseLabel,
    per100Label,
  } = window.CostCalc;

  const STORAGE_KEY = 'cost-calculator-v1';
  const catalog = window.PRODUCT_CATALOG || { updated: '', categories: [] };

  const UNIT_OPTIONS = [
    ['g', 'г'],
    ['kg', 'кг'],
    ['ml', 'мл'],
    ['l', 'л'],
    ['pcs', 'шт'],
  ];
  const ALL_UNITS = UNIT_OPTIONS.map(([value]) => value);
  const PALETTE = ['#b4532a', '#d98a3d', '#2f7d5c', '#4f7cac', '#8c6bb1', '#c2536b', '#7a8b3a', '#9c8577'];

  const moneyFmt = new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 0, maximumFractionDigits: 2 });
  const $ = (id) => document.getElementById(id);

  // ------------------------------------------------------------------ //
  // Утилиты
  // ------------------------------------------------------------------ //

  function uid(prefix) {
    return prefix + '-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 7);
  }

  function fmtNum(value, digits = 2) {
    const v = Number.isFinite(value) ? value : 0;
    return new Intl.NumberFormat('ru-RU', { maximumFractionDigits: digits }).format(v);
  }

  function fmtMoney(value) {
    return moneyFmt.format(Number.isFinite(value) ? value : 0) + ' ₽';
  }

  function fmtPercent(value) {
    return fmtNum(value, 1) + '%';
  }

  function escapeHtml(text) {
    return String(text == null ? '' : text).replace(/[&<>"']/g, (ch) => ({
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#39;',
    }[ch]));
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function plural(n, one, few, many) {
    const n10 = n % 10;
    const n100 = n % 100;
    if (n10 === 1 && n100 !== 11) return one;
    if (n10 >= 2 && n10 <= 4 && (n100 < 12 || n100 > 14)) return few;
    return many;
  }

  let toastTimer = null;
  function showToast(text) {
    const node = $('toast');
    node.textContent = text;
    node.classList.remove('hidden');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => node.classList.add('hidden'), 2600);
  }

  // ------------------------------------------------------------------ //
  // Данные: демо-пример и хранилище
  // ------------------------------------------------------------------ //

  function createDemoState() {
    const ing = (id, name, price, packAmount, unit) => ({ id, name, price, packAmount, unit });
    const ingredients = [
      ing('ing-flour', 'Мука пшеничная', 75, 1000, 'g'),
      ing('ing-sugar', 'Сахар', 80, 1000, 'g'),
      ing('ing-egg', 'Яйцо куриное', 120, 10, 'pcs'),
      ing('ing-butter', 'Масло сливочное 82,5%', 210, 180, 'g'),
      ing('ing-cream', 'Сливки 33%', 140, 500, 'ml'),
      ing('ing-condensed', 'Сгущённое молоко', 130, 380, 'g'),
      ing('ing-chocolate', 'Шоколад тёмный', 120, 100, 'g'),
      ing('ing-peanut', 'Арахис жареный', 150, 500, 'g'),
      ing('ing-cocoa', 'Какао-порошок', 110, 100, 'g'),
      ing('ing-box', 'Коробка для торта', 90, 1, 'pcs'),
    ];

    const recipes = [
      {
        id: 'rec-snickers',
        name: 'Торт «Сникерс»',
        yieldCount: 1,
        yieldUnit: 'шт',
        items: [
          { ingredientId: 'ing-flour', amount: 180, unit: 'g' },
          { ingredientId: 'ing-sugar', amount: 220, unit: 'g' },
          { ingredientId: 'ing-egg', amount: 4, unit: 'pcs' },
          { ingredientId: 'ing-butter', amount: 120, unit: 'g' },
          { ingredientId: 'ing-cream', amount: 300, unit: 'ml' },
          { ingredientId: 'ing-condensed', amount: 200, unit: 'g' },
          { ingredientId: 'ing-chocolate', amount: 150, unit: 'g' },
          { ingredientId: 'ing-peanut', amount: 120, unit: 'g' },
          { ingredientId: 'ing-cocoa', amount: 30, unit: 'g' },
          { ingredientId: 'ing-box', amount: 1, unit: 'pcs' },
        ],
        extraCosts: { packaging: 0, utilities: 70, delivery: 0, other: 0, laborHours: 2, hourlyRate: 350 },
        wastePercent: 4,
        markupPercent: 90,
        roundTo: 10,
      },
      {
        id: 'rec-cupcakes',
        name: 'Капкейки ванильные (12 шт)',
        yieldCount: 12,
        yieldUnit: 'шт',
        items: [
          { ingredientId: 'ing-flour', amount: 200, unit: 'g' },
          { ingredientId: 'ing-sugar', amount: 150, unit: 'g' },
          { ingredientId: 'ing-egg', amount: 2, unit: 'pcs' },
          { ingredientId: 'ing-butter', amount: 100, unit: 'g' },
          { ingredientId: 'ing-cream', amount: 100, unit: 'ml' },
        ],
        extraCosts: { packaging: 120, utilities: 50, delivery: 0, other: 0, laborHours: 1.5, hourlyRate: 350 },
        wastePercent: 3,
        markupPercent: 120,
        roundTo: 5,
      },
    ];

    return { version: 2, ingredients, recipes, activeRecipeId: recipes[0].id };
  }

  function sanitizeState(raw) {
    if (!raw || typeof raw !== 'object') return null;
    if (!Array.isArray(raw.ingredients) || !Array.isArray(raw.recipes) || raw.recipes.length === 0) return null;

    const ingredients = raw.ingredients
      .filter((i) => i && typeof i === 'object' && i.id)
      .map((i) => {
        const unit = ALL_UNITS.includes(i.unit) ? i.unit : 'g';
        const ingredient = {
          id: String(i.id),
          name: String(i.name == null ? '' : i.name),
          price: nonNegative(i.price),
          packAmount: nonNegative(i.packAmount),
          unit: unit,
        };
        if (i.brand) ingredient.brand = String(i.brand);
        if (i.category) ingredient.category = String(i.category);
        if (i.catalogId) ingredient.catalogId = String(i.catalogId);
        if (i.source) ingredient.source = String(i.source);
        return ingredient;
      });

    const recipes = raw.recipes
      .filter((r) => r && typeof r === 'object' && r.id)
      .map((r) => ({
        id: String(r.id),
        name: String(r.name == null ? 'Без названия' : r.name),
        yieldCount: nonNegative(r.yieldCount) > 0 ? nonNegative(r.yieldCount) : 1,
        yieldUnit: String(r.yieldUnit == null ? 'шт' : r.yieldUnit),
        items: Array.isArray(r.items)
          ? r.items
              .filter((it) => it && typeof it === 'object')
              .map((it) => ({
                ingredientId: String(it.ingredientId == null ? '' : it.ingredientId),
                amount: nonNegative(it.amount),
                unit: ALL_UNITS.includes(it.unit) ? it.unit : '',
              }))
          : [],
        extraCosts: {
          packaging: nonNegative(r.extraCosts && r.extraCosts.packaging),
          utilities: nonNegative(r.extraCosts && r.extraCosts.utilities),
          delivery: nonNegative(r.extraCosts && r.extraCosts.delivery),
          other: nonNegative(r.extraCosts && r.extraCosts.other),
          laborHours: nonNegative(r.extraCosts && r.extraCosts.laborHours),
          hourlyRate: nonNegative(r.extraCosts && r.extraCosts.hourlyRate),
        },
        wastePercent: nonNegative(r.wastePercent),
        markupPercent: nonNegative(r.markupPercent),
        roundTo: nonNegative(r.roundTo),
      }));

    if (!recipes.length) return null;

    const activeRecipeId = recipes.some((r) => r.id === String(raw.activeRecipeId))
      ? String(raw.activeRecipeId)
      : recipes[0].id;

    return { version: 2, ingredients, recipes, activeRecipeId };
  }

  function loadState() {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved) {
        const data = sanitizeState(JSON.parse(saved));
        if (data) return data;
      }
    } catch (err) {
      console.warn('Не удалось прочитать сохранённые данные:', err);
    }
    return createDemoState();
  }

  function saveState() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    } catch (err) {
      console.warn('Не удалось сохранить данные:', err);
    }
  }

  let state = loadState();
  let libraryQuery = '';

  function recipe() {
    return state.recipes.find((r) => r.id === state.activeRecipeId) || state.recipes[0];
  }

  // ------------------------------------------------------------------ //
  // Редактор рецепта
  // ------------------------------------------------------------------ //

  function renderRecipeSelect() {
    const select = $('recipe-select');
    select.innerHTML = '';
    for (const r of state.recipes) {
      const option = document.createElement('option');
      option.value = r.id;
      option.textContent = r.name || 'Без названия';
      select.appendChild(option);
    }
    select.value = state.activeRecipeId;
  }

  function setInputValue(id, value) {
    $(id).value = value == null ? '' : value;
  }

  function renderEditor() {
    if (!state.recipes.some((r) => r.id === state.activeRecipeId)) {
      state.activeRecipeId = state.recipes[0].id;
    }
    const r = recipe();

    renderRecipeSelect();
    setInputValue('recipe-name', r.name);
    setInputValue('recipe-yield', r.yieldCount);
    setInputValue('recipe-yield-unit', r.yieldUnit);

    setInputValue('ex-packaging', r.extraCosts.packaging);
    setInputValue('ex-utilities', r.extraCosts.utilities);
    setInputValue('ex-delivery', r.extraCosts.delivery);
    setInputValue('ex-other', r.extraCosts.other);
    setInputValue('ex-labor-hours', r.extraCosts.laborHours);
    setInputValue('ex-hourly-rate', r.extraCosts.hourlyRate);
    setInputValue('ex-waste', r.wastePercent);
    setInputValue('ex-markup', r.markupPercent);

    const roundSelect = $('ex-round');
    const roundValue = String(r.roundTo == null ? 0 : r.roundTo);
    if (!Array.from(roundSelect.options).some((o) => o.value === roundValue)) {
      const extra = document.createElement('option');
      extra.value = roundValue;
      extra.textContent = 'До ' + roundValue + ' ₽';
      roundSelect.appendChild(extra);
    }
    roundSelect.value = roundValue;

    renderItems();
    refreshDerived();
  }

  function renderItems() {
    const r = recipe();
    const list = $('items-list');
    list.innerHTML = '';

    if (!r.items.length) {
      list.appendChild(el(
        'div',
        'empty-state',
        state.ingredients.length
          ? 'В рецепте пока нет ингредиентов. Нажмите «＋ Добавить ингредиент».'
          : 'Сначала добавьте товары в справочник (кнопка «📚 Справочник» → каталог или свой товар), затем вернитесь сюда.'
      ));
      return;
    }

    const sortedIngredients = [...state.ingredients].sort((a, b) =>
      (a.name || '').localeCompare(b.name || '', 'ru')
    );

    r.items.forEach((item, index) => {
      const row = el('div', 'item-row');
      row.dataset.index = String(index);

      const select = document.createElement('select');
      select.className = 'item-ing';
      select.setAttribute('aria-label', 'Ингредиент');
      const placeholder = document.createElement('option');
      placeholder.value = '';
      placeholder.textContent = '— выберите ингредиент —';
      select.appendChild(placeholder);
      for (const ing of sortedIngredients) {
        const option = document.createElement('option');
        option.value = ing.id;
        option.textContent = ing.name || 'Без названия';
        select.appendChild(option);
      }
      select.value = state.ingredients.some((i) => i.id === item.ingredientId) ? item.ingredientId : '';
      select.addEventListener('change', () => {
        item.ingredientId = select.value;
        const ing = state.ingredients.find((i) => i.id === item.ingredientId);
        item.unit = ing ? normalizeUnit(ing.unit) : '';
        saveState();
        refreshDerived();
      });

      const amountWrap = el('div', 'amount-wrap');
      const amount = document.createElement('input');
      amount.type = 'number';
      amount.min = '0';
      amount.step = 'any';
      amount.inputMode = 'decimal';
      amount.className = 'item-amount';
      amount.setAttribute('aria-label', 'Количество');
      amount.value = item.amount === '' || item.amount == null ? '' : item.amount;
      amount.addEventListener('input', () => {
        item.amount = amount.value === '' ? '' : nonNegative(amount.value);
        saveState();
        refreshDerived();
      });

      const unitSelect = document.createElement('select');
      unitSelect.className = 'item-unit';
      unitSelect.setAttribute('aria-label', 'Единица измерения');
      unitSelect.addEventListener('change', () => {
        item.unit = unitSelect.value;
        saveState();
        refreshDerived();
      });
      amountWrap.append(amount, unitSelect);

      const cost = el('div', 'item-cost');
      const share = el('div', 'item-share');
      share.title = 'Доля в полной себестоимости';

      const remove = el('button', 'icon-btn item-remove', '✕');
      remove.type = 'button';
      remove.title = 'Убрать ингредиент';
      remove.setAttribute('aria-label', 'Убрать ингредиент');
      remove.addEventListener('click', () => {
        r.items.splice(index, 1);
        saveState();
        renderItems();
        refreshDerived();
      });

      row.append(select, amountWrap, cost, share, remove);
      list.appendChild(row);
    });
  }

  function updateRowsDerived(result) {
    const rows = $('items-list').querySelectorAll('.item-row');
    rows.forEach((row, index) => {
      const item = result.items[index];
      if (!item) return;
      const ing = item.ingredient;
      const unitSelect = row.querySelector('.item-unit');
      const allowed = ing ? compatibleUnits(normalizeUnit(ing.unit)) : ['g', 'kg'];
      const signature = allowed.join(',');
      if (unitSelect.dataset.options !== signature) {
        unitSelect.innerHTML = '';
        for (const u of allowed) {
          const option = document.createElement('option');
          option.value = u;
          option.textContent = unitLabel(u);
          unitSelect.appendChild(option);
        }
        unitSelect.dataset.options = signature;
      }
      unitSelect.disabled = !ing;
      unitSelect.value = item.unit;

      row.querySelector('.item-cost').textContent = ing ? fmtMoney(item.cost) : '—';
      const shareEl = row.querySelector('.item-share');
      shareEl.textContent = item.cost > 0 && result.totalCost > 0
        ? fmtPercent(item.cost / result.totalCost * 100)
        : '';
    });
  }

  // ------------------------------------------------------------------ //
  // Результат
  // ------------------------------------------------------------------ //

  function renderResult(result) {
    const r = recipe();
    const unit = (r.yieldUnit || 'шт').trim() || 'шт';
    const priceDigits = Number.isInteger(result.unitPrice) ? 0 : 2;
    const roundStep = Number(r.roundTo) || 0;
    const roundLabel = roundStep > 1 ? ' · округление до ' + fmtNum(roundStep, 2) + ' ₽' : '';
    const title = r.name || 'Без названия';

    const structureHtml = result.structure.length
      ? result.structure
          .map((row, i) => {
            const color = PALETTE[i % PALETTE.length];
            const width = Math.max(1.5, Math.min(100, row.sharePercent)).toFixed(1);
            return (
              '<li class="struct-row">' +
              '<div class="struct-top">' +
              '<span class="struct-name"><i class="dot" style="background:' + color + '"></i>' + escapeHtml(row.label) + '</span>' +
              '<span class="struct-value">' + fmtMoney(row.cost) + ' · ' + fmtPercent(row.sharePercent) + '</span>' +
              '</div>' +
              '<div class="struct-bar"><span style="width:' + width + '%;background:' + color + '"></span></div>' +
              '</li>'
            );
          })
          .join('')
      : '<li class="struct-empty">Добавьте ингредиенты и расходы — здесь появится структура себестоимости.</li>';

    $('result').innerHTML =
      '<div class="result-top">' +
      '<div class="result-eyebrow">Рекомендуемая цена</div>' +
      '<div class="result-price">' + fmtNum(result.unitPrice, priceDigits) + ' ₽<span class="result-per">/ ' + escapeHtml(unit) + '</span></div>' +
      '<div class="result-sub">' + escapeHtml(title) + ' · наценка ' + fmtNum(result.markupPercent, 1) + '%' + roundLabel + '</div>' +
      '</div>' +
      '<div class="result-stats">' +
      '<div class="stat"><span>Себестоимость партии</span><strong>' + fmtMoney(result.totalCost) + '</strong></div>' +
      '<div class="stat"><span>Себестоимость единицы</span><strong>' + fmtMoney(result.unitCost) + '</strong></div>' +
      '<div class="stat"><span>Выручка с партии</span><strong>' + fmtMoney(result.revenue) + '</strong></div>' +
      '<div class="stat ' + (result.profit >= 0 ? 'positive' : 'negative') + '"><span>Прибыль с партии</span><strong>' + fmtMoney(result.profit) + '</strong></div>' +
      '<div class="stat"><span>Маржинальность</span><strong>' + fmtPercent(result.marginPercent) + '</strong></div>' +
      '<div class="stat"><span>Наценка фактическая</span><strong>' + fmtPercent(result.markupActualPercent) + '</strong></div>' +
      '</div>' +
      '<div class="structure">' +
      '<h3>Из чего складывается себестоимость</h3>' +
      '<ul>' + structureHtml + '</ul>' +
      '</div>' +
      '<p class="result-note">Выход: ' + fmtNum(result.yieldCount, 2) + ' ' + escapeHtml(unit) +
      ' · ингредиенты ' + fmtMoney(result.ingredientsCost) +
      ' · работа ' + fmtMoney(result.laborCost) + '</p>';

    $('print-title').textContent = title;
    $('print-date').textContent = 'Расчёт на ' + new Date().toLocaleDateString('ru-RU');
  }

  /** Пересчитывает результат и зависимые ячейки без перерисовки полей ввода. */
  function refreshDerived() {
    const result = calcRecipe(recipe(), state.ingredients);
    updateRowsDerived(result);
    renderResult(result);
  }

  // ------------------------------------------------------------------ //
  // Действия с рецептами
  // ------------------------------------------------------------------ //

  function addItem() {
    recipe().items.push({ ingredientId: '', amount: '', unit: '' });
    saveState();
    renderItems();
    refreshDerived();
    const rows = $('items-list').querySelectorAll('.item-row');
    const last = rows[rows.length - 1];
    if (last) last.querySelector('.item-ing').focus();
  }

  function newRecipe() {
    const r = {
      id: uid('rec'),
      name: 'Новый рецепт',
      yieldCount: 1,
      yieldUnit: 'шт',
      items: [],
      extraCosts: { packaging: 0, utilities: 0, delivery: 0, other: 0, laborHours: 0, hourlyRate: 0 },
      wastePercent: 0,
      markupPercent: 80,
      roundTo: 10,
    };
    state.recipes.push(r);
    state.activeRecipeId = r.id;
    saveState();
    renderEditor();
    $('recipe-name').focus();
    $('recipe-name').select();
  }

  function duplicateRecipe() {
    const copy = JSON.parse(JSON.stringify(recipe()));
    copy.id = uid('rec');
    copy.name = (copy.name || 'Рецепт') + ' (копия)';
    state.recipes.push(copy);
    state.activeRecipeId = copy.id;
    saveState();
    renderEditor();
  }

  function deleteRecipe() {
    if (state.recipes.length <= 1) {
      alert('Нельзя удалить единственный рецепт. Можно изменить его название и состав.');
      return;
    }
    const r = recipe();
    if (!confirm('Удалить рецепт «' + (r.name || 'Без названия') + '»?')) return;
    state.recipes = state.recipes.filter((item) => item.id !== r.id);
    state.activeRecipeId = state.recipes[0].id;
    saveState();
    renderEditor();
  }

  // ------------------------------------------------------------------ //
  // Мой справочник ингредиентов
  // ------------------------------------------------------------------ //

  function openLibrary() {
    libraryQuery = '';
    $('library-search').value = '';
    $('library-modal').classList.remove('hidden');
    renderLibrary();
  }

  function closeLibrary() {
    $('library-modal').classList.add('hidden');
    saveState();
    renderItems();
    refreshDerived();
  }

  function addIngredient() {
    state.ingredients.push({ id: uid('ing'), name: '', price: 0, packAmount: 1000, unit: 'g', source: 'custom' });
    libraryQuery = '';
    $('library-search').value = '';
    saveState();
    renderLibrary();
    const inputs = $('library-list').querySelectorAll('.lib-name');
    if (inputs.length) {
      inputs[inputs.length - 1].focus();
      $('library-list').lastElementChild.scrollIntoView({ block: 'nearest' });
    }
  }

  function removeIngredient(id) {
    const ing = state.ingredients.find((i) => i.id === id);
    if (!ing) return;
    const usedIn = state.recipes.filter((r) => r.items.some((it) => it.ingredientId === id));
    if (usedIn.length) {
      const names = usedIn.map((r) => '«' + (r.name || 'Без названия') + '»').join(', ');
      alert('Ингредиент «' + (ing.name || 'Без названия') + '» используется в рецептах: ' + names + '.\nСначала уберите его из этих рецептов.');
      return;
    }
    state.ingredients = state.ingredients.filter((i) => i.id !== id);
    saveState();
    renderLibrary();
    renderItems();
    refreshDerived();
    if (!$('catalog-modal').classList.contains('hidden')) renderCatalog();
  }

  function renderLibrary() {
    const list = $('library-list');
    list.innerHTML = '';

    if (!state.ingredients.length) {
      list.appendChild(el('div', 'empty-state', 'Справочник пуст. Откройте «🛒 Каталог товаров России» или нажмите «＋ Добавить свой товар».'));
      return;
    }

    const query = libraryQuery.trim().toLowerCase();
    const visible = query
      ? state.ingredients.filter((i) => (i.name || '').toLowerCase().includes(query))
      : state.ingredients;

    if (!visible.length) {
      list.appendChild(el('div', 'empty-state', 'Ничего не найдено по запросу «' + libraryQuery.trim() + '».'));
      return;
    }

    for (const ing of visible) {
      const row = el('div', 'lib-row');

      const name = document.createElement('input');
      name.type = 'text';
      name.className = 'lib-name';
      name.placeholder = 'Например, мука';
      name.value = ing.name;
      name.autocomplete = 'off';
      name.setAttribute('aria-label', 'Название ингредиента');
      if (ing.category) name.title = 'Категория: ' + ing.category + (ing.source === 'catalog' ? ' · из каталога' : '');

      const price = document.createElement('input');
      price.type = 'number';
      price.min = '0';
      price.step = 'any';
      price.inputMode = 'decimal';
      price.className = 'lib-price';
      price.placeholder = '0';
      price.value = ing.price;
      price.title = 'Цена за упаковку, ₽';
      price.setAttribute('aria-label', 'Цена за упаковку');

      const pack = document.createElement('input');
      pack.type = 'number';
      pack.min = '0';
      pack.step = 'any';
      pack.inputMode = 'decimal';
      pack.className = 'lib-pack';
      pack.placeholder = '1000';
      pack.value = ing.packAmount;
      pack.title = 'Количество в упаковке';
      pack.setAttribute('aria-label', 'Количество в упаковке');

      const unit = document.createElement('select');
      unit.className = 'lib-unit';
      unit.setAttribute('aria-label', 'Единица измерения');
      for (const [value, label] of UNIT_OPTIONS) {
        const option = document.createElement('option');
        option.value = value;
        option.textContent = label;
        unit.appendChild(option);
      }
      unit.value = ing.unit;

      const per = el('span', 'lib-per');
      const updatePer = () => {
        per.textContent = '= ' + fmtNum(ingredientUnitCost(ing), 4) + ' ₽/' + unitLabel(ing.unit);
      };
      updatePer();

      name.addEventListener('input', () => {
        ing.name = name.value;
        saveState();
        refreshDerived();
      });
      price.addEventListener('input', () => {
        ing.price = price.value === '' ? 0 : nonNegative(price.value);
        updatePer();
        saveState();
        refreshDerived();
      });
      pack.addEventListener('input', () => {
        ing.packAmount = pack.value === '' ? 0 : nonNegative(pack.value);
        updatePer();
        saveState();
        refreshDerived();
      });
      unit.addEventListener('change', () => {
        ing.unit = unit.value;
        updatePer();
        saveState();
        refreshDerived();
      });

      const del = el('button', 'icon-btn', '🗑');
      del.type = 'button';
      del.title = 'Удалить ингредиент';
      del.setAttribute('aria-label', 'Удалить ингредиент');
      del.addEventListener('click', () => removeIngredient(ing.id));

      row.append(name, price, pack, unit, per, del);
      list.appendChild(row);
    }
  }

  // ------------------------------------------------------------------ //
  // Каталог товаров России
  // ------------------------------------------------------------------ //

  function populateCategorySelects() {
    const catalogSelect = $('catalog-category');
    catalogSelect.innerHTML = '';
    const all = el('option', '', 'Все категории (' + catalog.categories.length + ')');
    all.value = 'all';
    catalogSelect.appendChild(all);
    for (const category of catalog.categories) {
      const option = el('option', '', category.name);
      option.value = category.id;
      catalogSelect.appendChild(option);
    }

    const customSelect = $('custom-category');
    customSelect.innerHTML = '';
    for (const category of catalog.categories) {
      const option = el('option', '', category.name);
      option.value = category.id;
      customSelect.appendChild(option);
    }
    const other = el('option', '', 'Другое');
    other.value = 'other';
    customSelect.appendChild(other);

    $('catalog-updated').textContent = catalog.updated || 'декабрь 2026';
  }

  function openCatalog() {
    $('catalog-modal').classList.remove('hidden');
    $('catalog-search').value = '';
    $('catalog-category').value = 'all';
    renderCatalog();
  }

  function closeCatalog() {
    $('catalog-modal').classList.add('hidden');
    saveState();
    renderLibrary();
    refreshDerived();
  }

  function addFromCatalog(product) {
    if (state.ingredients.some((i) => i.catalogId === product.id)) return;
    state.ingredients.push({
      id: uid('ing'),
      name: product.name,
      price: product.price,
      packAmount: product.amount,
      unit: product.unit,
      brand: product.brand,
      category: product.categoryName,
      catalogId: product.id,
      source: 'catalog',
    });
    saveState();
    showToast('«' + product.name + '» — добавлен в справочник');
    if (!$('library-modal').classList.contains('hidden')) renderLibrary();
    refreshDerived();
  }

  function buildCatalogRow(rowData, best) {
    const p = rowData.p;
    const isBest = best !== null && Math.abs(rowData.base - best) < 0.005;
    const row = el('div', 'cat-row' + (isBest ? ' best' : ''));

    const nameCell = el('div', 'cat-cell cat-cell-name');
    nameCell.appendChild(el('span', 'cat-brand', p.brand));
    if (isBest) nameCell.appendChild(el('span', 'badge-best', 'выгоднее'));

    const packCell = el('div', 'cat-cell cat-cell-pack', p.packLabel);
    const priceCell = el('div', 'cat-cell cat-cell-price', fmtMoney(p.price));

    const unitCell = el('div', 'cat-cell cat-cell-unit');
    unitCell.appendChild(el('strong', '', fmtNum(rowData.base, 2) + ' ₽/' + perBaseLabel(p.unit)));
    if (rowData.per100 != null) {
      unitCell.appendChild(el('span', 'cat-per100', fmtNum(rowData.per100, 2) + ' ₽ / ' + per100Label(p.unit)));
    }

    const btn = el('button', 'btn btn-sm', '');
    btn.type = 'button';
    const setAdded = (flag) => {
      btn.disabled = flag;
      btn.textContent = flag ? '✓ В справочнике' : '＋ В справочник';
      btn.className = 'btn btn-sm ' + (flag ? 'btn-added' : 'btn-soft');
    };
    setAdded(state.ingredients.some((i) => i.catalogId === p.id));
    btn.addEventListener('click', () => {
      if (state.ingredients.some((i) => i.catalogId === p.id)) {
        setAdded(true);
        return;
      }
      addFromCatalog(p);
      setAdded(true);
    });

    row.append(nameCell, packCell, priceCell, unitCell, btn);
    return row;
  }

  function renderCatalog() {
    const list = $('catalog-list');
    list.innerHTML = '';

    const query = ($('catalog-search').value || '').trim().toLowerCase();
    const categoryId = $('catalog-category').value || 'all';
    let shownProducts = 0;
    let shownGroups = 0;

    const colhead = el('div', 'cat-colhead');
    for (const title of ['Марка / товар', 'Упаковка', 'Цена', 'За единицу', '']) {
      colhead.appendChild(el('span', '', title));
    }
    list.appendChild(colhead);

    for (const category of catalog.categories) {
      if (categoryId !== 'all' && category.id !== categoryId) continue;

      const groupNodes = [];
      for (const group of category.groups) {
        const products = group.products.filter((p) => {
          if (!query) return true;
          return (p.group + ' ' + p.brand + ' ' + category.name).toLowerCase().includes(query);
        });
        if (!products.length) continue;

        const rows = products
          .map((p) => ({ p: p, base: perBasePrice(p), per100: per100Price(p) }))
          .sort((a, b) => a.base - b.base);
        const minBase = rows[0].base;
        const maxBase = rows[rows.length - 1].base;
        const hasBest = rows.length > 1 && maxBase - minBase > 0.005;
        const best = hasBest ? minBase : null;

        const groupNode = el('div', 'cat-group');
        const head = el('div', 'cat-group-head');
        head.appendChild(el('h4', '', group.name));
        const meta = el('span', 'cat-group-meta');
        meta.textContent = rows.length + ' ' + plural(rows.length, 'марка', 'марки', 'марок') +
          ' · от ' + fmtNum(minBase, 2) + ' ₽/' + perBaseLabel(rows[0].p.unit);
        head.appendChild(meta);
        groupNode.appendChild(head);
        for (const rowData of rows) groupNode.appendChild(buildCatalogRow(rowData, best));

        groupNodes.push(groupNode);
        shownProducts += rows.length;
        shownGroups += 1;
      }

      if (!groupNodes.length) continue;
      const section = el('section', 'cat-block');
      section.appendChild(el('h3', 'cat-title', category.name));
      for (const node of groupNodes) section.appendChild(node);
      list.appendChild(section);
    }

    if (!shownProducts) {
      list.appendChild(el(
        'div',
        'empty-state',
        'Ничего не найдено. Измените запрос или категорию — или добавьте свой товар кнопкой «➕ Нет товара? Добавить свой».'
      ));
    }

    $('catalog-count').textContent = 'Найдено товаров: ' + shownProducts + ' · групп: ' + shownGroups;
  }

  // ------------------------------------------------------------------ //
  // Свой товар (модальное окно)
  // ------------------------------------------------------------------ //

  function openCustomModal() {
    $('custom-name').value = '';
    $('custom-brand').value = '';
    $('custom-price').value = '';
    $('custom-amount').value = '';
    $('custom-unit').value = 'g';
    $('custom-category').value = catalog.categories.length ? catalog.categories[0].id : 'other';
    $('custom-error').classList.add('hidden');
    $('custom-modal').classList.remove('hidden');
    updateCustomPreview();
    $('custom-name').focus();
  }

  function closeCustomModal() {
    $('custom-modal').classList.add('hidden');
    renderLibrary();
    refreshDerived();
    if (!$('catalog-modal').classList.contains('hidden')) renderCatalog();
  }

  function updateCustomPreview() {
    const preview = $('custom-preview');
    const price = nonNegative($('custom-price').value);
    const amount = nonNegative($('custom-amount').value);
    const unit = normalizeUnit($('custom-unit').value, 'g');
    if (!(price > 0) || !(amount > 0)) {
      preview.textContent = 'Цена за единицу: —';
      return;
    }
    const temp = { price: price, packAmount: amount, unit: unit };
    const parts = ['Цена за единицу: ' + fmtNum(ingredientUnitCost(temp), 2) + ' ₽/' + unitLabel(unit)];
    // для кг, л и шт цена за единицу упаковки уже совпадает с ценой за кг/л/шт — не дублируем
    if (perBaseLabel(unit) !== unitLabel(unit)) {
      parts.push(fmtNum(perBasePrice(temp), 2) + ' ₽/' + perBaseLabel(unit));
    }
    const per100 = per100Price(temp);
    if (per100 != null) {
      parts.push(fmtNum(per100, 2) + ' ₽ за ' + per100Label(unit));
    }
    preview.textContent = parts.join(' · ');
  }

  function saveCustomProduct() {
    const name = $('custom-name').value.trim();
    const brand = $('custom-brand').value.trim();
    const categoryId = $('custom-category').value;
    const price = nonNegative($('custom-price').value);
    const amount = nonNegative($('custom-amount').value);
    const unit = normalizeUnit($('custom-unit').value, 'g');
    const errorEl = $('custom-error');

    let error = '';
    if (name.length < 2) error = 'Укажите наименование товара (минимум 2 символа).';
    else if (!(price > 0)) error = 'Укажите цену за упаковку больше нуля.';
    else if (!(amount > 0)) error = 'Укажите количество в упаковке больше нуля.';
    if (error) {
      errorEl.textContent = error;
      errorEl.classList.remove('hidden');
      return;
    }
    errorEl.classList.add('hidden');

    const fullName = brand ? name + ' «' + brand + '»' : name;
    const category = catalog.categories.find((c) => c.id === categoryId);
    state.ingredients.push({
      id: uid('ing'),
      name: fullName,
      price: price,
      packAmount: amount,
      unit: unit,
      brand: brand,
      category: category ? category.name : 'Другое',
      source: 'custom',
    });
    saveState();
    libraryQuery = '';
    $('library-search').value = '';
    closeCustomModal();
    showToast('«' + fullName + '» — добавлен в справочник');
  }

  // ------------------------------------------------------------------ //
  // Экспорт / импорт / сброс
  // ------------------------------------------------------------------ //

  function exportJson() {
    const blob = new Blob([JSON.stringify(state, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'sebestoimost-backup.json';
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function importJson(event) {
    const input = event.target;
    const file = input.files && input.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      try {
        const data = sanitizeState(JSON.parse(String(reader.result)));
        if (!data) throw new Error('Неверный формат файла');
        state = data;
        saveState();
        renderEditor();
        if (!$('library-modal').classList.contains('hidden')) renderLibrary();
        if (!$('catalog-modal').classList.contains('hidden')) renderCatalog();
        showToast('Данные из файла загружены');
      } catch (err) {
        alert('Не удалось прочитать файл: это не резервная копия калькулятора.');
      } finally {
        input.value = '';
      }
    };
    reader.readAsText(file);
  }

  function resetDemo() {
    if (!confirm('Сбросить все рецепты и справочник и загрузить демо-примеры?')) return;
    state = createDemoState();
    saveState();
    renderEditor();
    if (!$('library-modal').classList.contains('hidden')) renderLibrary();
    if (!$('catalog-modal').classList.contains('hidden')) renderCatalog();
  }

  // ------------------------------------------------------------------ //
  // События
  // ------------------------------------------------------------------ //

  function bindEvents() {
    $('recipe-select').addEventListener('change', (e) => {
      state.activeRecipeId = e.target.value;
      saveState();
      renderEditor();
    });

    $('btn-new-recipe').addEventListener('click', newRecipe);
    $('btn-dup-recipe').addEventListener('click', duplicateRecipe);
    $('btn-del-recipe').addEventListener('click', deleteRecipe);
    $('btn-add-item').addEventListener('click', addItem);

    // Мой справочник
    $('btn-open-library').addEventListener('click', openLibrary);
    $('btn-close-library').addEventListener('click', closeLibrary);
    $('btn-close-library-2').addEventListener('click', closeLibrary);
    $('btn-add-ingredient').addEventListener('click', addIngredient);
    $('library-search').addEventListener('input', (e) => {
      libraryQuery = e.target.value;
      renderLibrary();
    });

    // Каталог
    $('btn-open-catalog').addEventListener('click', openCatalog);
    $('btn-close-catalog').addEventListener('click', closeCatalog);
    $('btn-close-catalog-2').addEventListener('click', closeCatalog);
    $('catalog-search').addEventListener('input', renderCatalog);
    $('catalog-category').addEventListener('change', renderCatalog);
    $('btn-catalog-custom').addEventListener('click', openCustomModal);

    // Свой товар
    $('btn-open-custom').addEventListener('click', openCustomModal);
    $('btn-close-custom').addEventListener('click', closeCustomModal);
    $('btn-custom-cancel').addEventListener('click', closeCustomModal);
    $('btn-custom-save').addEventListener('click', saveCustomProduct);
    for (const id of ['custom-price', 'custom-amount', 'custom-unit']) {
      $(id).addEventListener('input', updateCustomPreview);
      $(id).addEventListener('change', updateCustomPreview);
    }
    $('custom-name').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') $('custom-brand').focus();
    });

    // Модальные окна: клик по фону и Escape
    $('library-modal').addEventListener('click', (e) => {
      if (e.target === $('library-modal')) closeLibrary();
    });
    $('catalog-modal').addEventListener('click', (e) => {
      if (e.target === $('catalog-modal')) closeCatalog();
    });
    $('custom-modal').addEventListener('click', (e) => {
      if (e.target === $('custom-modal')) closeCustomModal();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key !== 'Escape') return;
      if (!$('custom-modal').classList.contains('hidden')) { closeCustomModal(); return; }
      if (!$('catalog-modal').classList.contains('hidden')) { closeCatalog(); return; }
      if (!$('library-modal').classList.contains('hidden')) closeLibrary();
    });

    // Верхняя панель
    $('btn-print').addEventListener('click', () => window.print());
    $('btn-export').addEventListener('click', exportJson);
    $('import-file').addEventListener('change', importJson);
    $('btn-reset-demo').addEventListener('click', resetDemo);

    // Поля рецепта
    $('recipe-name').addEventListener('input', (e) => {
      const r = recipe();
      r.name = e.target.value;
      const option = $('recipe-select').querySelector('option[value="' + CSS.escape(r.id) + '"]');
      if (option) option.textContent = r.name || 'Без названия';
      saveState();
      refreshDerived();
    });

    $('recipe-yield').addEventListener('input', (e) => {
      recipe().yieldCount = e.target.value === '' ? '' : nonNegative(e.target.value);
      saveState();
      refreshDerived();
    });

    $('recipe-yield-unit').addEventListener('input', (e) => {
      recipe().yieldUnit = e.target.value;
      saveState();
      refreshDerived();
    });

    const extraFields = {
      'ex-packaging': 'packaging',
      'ex-utilities': 'utilities',
      'ex-delivery': 'delivery',
      'ex-other': 'other',
      'ex-labor-hours': 'laborHours',
      'ex-hourly-rate': 'hourlyRate',
    };
    for (const [elementId, key] of Object.entries(extraFields)) {
      $(elementId).addEventListener('input', (e) => {
        recipe().extraCosts[key] = e.target.value === '' ? '' : nonNegative(e.target.value);
        saveState();
        refreshDerived();
      });
    }

    $('ex-waste').addEventListener('input', (e) => {
      recipe().wastePercent = e.target.value === '' ? '' : nonNegative(e.target.value);
      saveState();
      refreshDerived();
    });

    $('ex-markup').addEventListener('input', (e) => {
      recipe().markupPercent = e.target.value === '' ? '' : nonNegative(e.target.value);
      saveState();
      refreshDerived();
    });

    $('ex-round').addEventListener('change', (e) => {
      recipe().roundTo = Number(e.target.value) || 0;
      saveState();
      refreshDerived();
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    populateCategorySelects();
    bindEvents();
    renderEditor();
  });
})();
