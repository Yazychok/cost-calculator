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
  const REGION_KEY = 'cost-calculator-region-v1';
  const staticCatalog = window.PRODUCT_CATALOG || { updated: '', categories: [] };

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
  // Состояние бэкенда, региона и аналитики
  // ------------------------------------------------------------------ //

  let apiMode = false;
  let regions = [];
  let selectedRegion = null;
  let selectedCity = null;
  let citySuggestions = [];
  let cityTimer = null;
  let analyticsGroupId = null;
  let priceProduct = null;
  let activeView = 'calc';
  let catalog = normalizeStaticCatalog(staticCatalog);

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
    toastTimer = setTimeout(() => node.classList.add('hidden'), 3000);
  }

  // ------------------------------------------------------------------ //
  // Нормализация каталога (локальный catalog.js и ответ API — в одну форму)
  // ------------------------------------------------------------------ //

  function normalizeStaticCatalog(raw) {
    return {
      updated: raw.updated || 'декабрь 2026',
      categories: (raw.categories || []).map((cat) => ({
        id: cat.id,
        name: cat.name,
        groups: (cat.groups || []).map((group) => ({
          id: group.id == null ? null : group.id,
          name: group.name,
          products: (group.products || []).map((p) => ({
            id: p.id,
            dbId: null,
            brand: p.brand,
            name: p.name,
            group: group.name,
            categoryId: cat.id,
            categoryName: cat.name,
            packLabel: p.packLabel,
            packAmount: Number(p.amount),
            amount: Number(p.amount),
            unit: p.unit,
            price: Number(p.price),
            basePrice: Number(p.price),
            priceSource: 'catalog',
            changePercent: 0,
            store: null,
            cityName: null,
          })),
        })),
      })),
    };
  }

  function normalizeApiCatalog(data) {
    return {
      updated: staticCatalog.updated || 'декабрь 2026',
      categories: (data.categories || []).map((cat) => ({
        id: cat.id,
        name: cat.name,
        groups: (cat.groups || []).map((group) => ({
          id: group.id,
          name: group.name,
          products: (group.items || []).map((item) => ({
            id: item.external_id,
            dbId: item.id,
            brand: item.brand,
            name: item.name,
            group: group.name,
            categoryId: cat.id,
            categoryName: cat.name,
            packLabel: item.pack_label,
            packAmount: Number(item.pack_amount),
            amount: Number(item.pack_amount),
            unit: item.unit,
            price: Number(item.price),
            basePrice: Number(item.base_price),
            priceSource: item.price_source,
            changePercent: Number(item.change_percent || 0),
            store: item.store || null,
            cityName: item.city_name || null,
            priceUpdatedAt: item.price_updated_at || null,
          })),
        })),
      })),
    };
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
  // API-помощники
  // ------------------------------------------------------------------ //

  async function apiJson(path, options = {}) {
    const opts = { method: options.method || 'GET', headers: { Accept: 'application/json' } };
    if (options.body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(options.body);
    }
    if (options.headers) Object.assign(opts.headers, options.headers);
    const response = await fetch(path, opts);
    let data = null;
    try {
      data = await response.json();
    } catch (err) {
      data = null;
    }
    if (!response.ok) {
      let detail = data && data.detail ? data.detail : 'Ошибка сервера (' + response.status + ')';
      if (Array.isArray(detail)) detail = detail.map((d) => d.msg || String(d)).join('; ');
      throw new Error(detail);
    }
    return data;
  }

  async function detectBackend() {
    try {
      const response = await fetch('/api/health', { headers: { Accept: 'application/json' } });
      if (!response.ok) return false;
      const data = await response.json();
      return Boolean(data && data.status === 'ok');
    } catch (err) {
      return false;
    }
  }

  // ------------------------------------------------------------------ //
  // Регион и город
  // ------------------------------------------------------------------ //

  function loadRegionPrefs() {
    try {
      const raw = JSON.parse(localStorage.getItem(REGION_KEY) || 'null');
      return raw && typeof raw === 'object' ? raw : null;
    } catch (err) {
      return null;
    }
  }

  function saveRegionPrefs() {
    try {
      localStorage.setItem(REGION_KEY, JSON.stringify({
        regionId: selectedRegion ? selectedRegion.id : null,
        cityId: selectedCity ? selectedCity.id : null,
        cityName: selectedCity ? selectedCity.name : null,
      }));
    } catch (err) {
      /* ignore */
    }
  }

  function populateRegionSelect() {
    const select = $('region-select');
    select.innerHTML = '';
    const none = el('option', '', 'Россия — ориентировочные цены');
    none.value = '';
    select.appendChild(none);
    for (const region of regions) {
      const option = el('option', '', region.name);
      option.value = String(region.id);
      select.appendChild(option);
    }
    select.value = selectedRegion ? String(selectedRegion.id) : '';
  }

  function restoreRegionPrefs() {
    const prefs = loadRegionPrefs();
    selectedRegion = prefs && prefs.regionId
      ? regions.find((r) => r.id === Number(prefs.regionId)) || null
      : null;
    selectedCity = null;
    if (selectedRegion && prefs.cityId && prefs.cityName) {
      selectedCity = { id: Number(prefs.cityId), name: prefs.cityName, region_id: selectedRegion.id };
    }
    populateRegionSelect();
    $('city-input').disabled = !selectedRegion;
    $('city-input').placeholder = selectedRegion ? 'Город (необязательно)' : 'Сначала выберите регион';
    $('city-input').value = selectedCity ? selectedCity.name : '';
    updateRegionStatus();
  }

  function updateRegionStatus() {
    if (!apiMode) return;
    const status = $('region-status');
    if (selectedCity && selectedRegion) {
      status.textContent = 'Цены: ' + selectedCity.name + ' (' + selectedRegion.name + ')';
    } else if (selectedRegion) {
      status.textContent = 'Цены: ' + selectedRegion.name + ' · по региону';
    } else {
      status.textContent = 'Ориентир: средние цены по России';
    }
    $('catalog-geo').textContent = selectedCity
      ? 'Сейчас: ' + selectedCity.name + ', ' + selectedRegion.name + ' — региональные цены.'
      : selectedRegion
        ? 'Сейчас: ' + selectedRegion.name + ' — цены региона (где наблюдений нет — ориентир).'
        : 'Сейчас: федеральные ориентировочные цены. Выберите регион в шапке, чтобы видеть цены региона.';
  }

  async function loadCatalogFromApi() {
    if (!apiMode) return;
    try {
      const params = new URLSearchParams();
      if (selectedRegion) params.set('region_id', String(selectedRegion.id));
      const qs = params.toString();
      const data = await apiJson('/api/catalog' + (qs ? '?' + qs : ''));
      catalog = normalizeApiCatalog(data);
      populateCategorySelects();
      if (!$('catalog-modal').classList.contains('hidden')) renderCatalog();
    } catch (err) {
      console.warn('Не удалось загрузить каталог с сервера:', err);
    }
  }

  async function refreshRegionData() {
    await loadCatalogFromApi();
    if (activeView === 'analytics') await loadAnalytics();
  }

  async function onRegionChange() {
    const value = $('region-select').value;
    selectedRegion = value ? regions.find((r) => String(r.id) === value) || null : null;
    selectedCity = null;
    citySuggestions = [];
    $('city-list').innerHTML = '';
    $('city-input').value = '';
    $('city-input').disabled = !selectedRegion;
    $('city-input').placeholder = selectedRegion ? 'Город (необязательно)' : 'Сначала выберите регион';
    saveRegionPrefs();
    updateRegionStatus();
    await refreshRegionData();
  }

  function applyCitySelection(city) {
    if (!city) {
      if (!selectedCity) return;
      selectedCity = null;
      saveRegionPrefs();
      updateRegionStatus();
      refreshRegionData();
      return;
    }
    if (selectedCity && selectedCity.id === city.id) return;
    selectedCity = { id: city.id, name: city.name, region_id: selectedRegion ? selectedRegion.id : null };
    saveRegionPrefs();
    updateRegionStatus();
    refreshRegionData();
  }

  function onCityInput() {
    if (!selectedRegion) return;
    const value = $('city-input').value.trim();
    const exact = value
      ? citySuggestions.find((c) => c.name.toLowerCase() === value.toLowerCase())
      : null;
    if (exact) applyCitySelection(exact);
    else if (selectedCity) applyCitySelection(null);

    clearTimeout(cityTimer);
    if (value.length < 2) {
      $('city-list').innerHTML = '';
      return;
    }
    const regionId = selectedRegion.id;
    cityTimer = setTimeout(async () => {
      try {
        const data = await apiJson('/api/regions/' + regionId + '/cities?q=' + encodeURIComponent(value));
        if (!selectedRegion || selectedRegion.id !== regionId) return;
        citySuggestions = (data.cities || []).slice(0, 30);
        const datalist = $('city-list');
        datalist.innerHTML = '';
        for (const city of citySuggestions) {
          const option = document.createElement('option');
          option.value = city.name;
          datalist.appendChild(option);
        }
      } catch (err) {
        /* ignore */
      }
    }, 250);
  }

  function onCityChange() {
    if (!selectedRegion) return;
    const value = $('city-input').value.trim();
    if (!value) {
      applyCitySelection(null);
      return;
    }
    const exact = citySuggestions.find((c) => c.name.toLowerCase() === value.toLowerCase());
    if (exact) {
      applyCitySelection(exact);
      return;
    }
    const regionId = selectedRegion.id;
    apiJson('/api/regions/' + regionId + '/cities?q=' + encodeURIComponent(value))
      .then((data) => {
        if (!selectedRegion || selectedRegion.id !== regionId) return;
        const found = (data.cities || []).find((c) => c.name.toLowerCase() === value.toLowerCase());
        if (found) applyCitySelection(found);
      })
      .catch(() => {});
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

  async function syncPricesFromCatalog() {
    if (!apiMode) return;
    try {
      const data = await apiJson('/api/catalog' + (selectedRegion ? '?region_id=' + selectedRegion.id : ''));
      const map = new Map();
      for (const cat of data.categories || []) {
        for (const group of cat.groups || []) {
          for (const item of group.items || []) map.set(item.external_id, item);
        }
      }
      let updated = 0;
      for (const ing of state.ingredients) {
        if (!ing.catalogId) continue;
        const item = map.get(ing.catalogId);
        if (!item) continue;
        const newPrice = Number(item.price);
        if (Number.isFinite(newPrice) && newPrice > 0 && ing.price !== newPrice) {
          ing.price = newPrice;
          updated += 1;
        }
      }
      saveState();
      renderLibrary();
      refreshDerived();
      showToast(updated ? 'Обновлено цен: ' + updated + ' — пересчитали себестоимость' : 'Все цены уже актуальны');
    } catch (err) {
      showToast('Не удалось обновить цены: ' + err.message);
    }
  }

  // ------------------------------------------------------------------ //
  // Каталог товаров
  // ------------------------------------------------------------------ //

  function populateCategorySelects() {
    const catalogSelect = $('catalog-category');
    const previousCatalogValue = catalogSelect.value || 'all';
    catalogSelect.innerHTML = '';
    const all = el('option', '', 'Все категории (' + catalog.categories.length + ')');
    all.value = 'all';
    catalogSelect.appendChild(all);
    for (const category of catalog.categories) {
      const option = el('option', '', category.name);
      option.value = category.id;
      catalogSelect.appendChild(option);
    }
    catalogSelect.value = Array.from(catalogSelect.options).some((o) => o.value === previousCatalogValue)
      ? previousCatalogValue
      : 'all';

    const customSelect = $('custom-category');
    const previousCustomValue = customSelect.value;
    customSelect.innerHTML = '';
    for (const category of catalog.categories) {
      const option = el('option', '', category.name);
      option.value = category.id;
      customSelect.appendChild(option);
    }
    const other = el('option', '', 'Другое');
    other.value = 'other';
    customSelect.appendChild(other);
    if (Array.from(customSelect.options).some((o) => o.value === previousCustomValue)) {
      customSelect.value = previousCustomValue;
    }

    $('catalog-updated').textContent = catalog.updated || 'декабрь 2026';
  }

  function openCatalog() {
    $('catalog-modal').classList.remove('hidden');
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

  function changeChip(value) {
    if (value === null || value === undefined) return '<span class="change-chip change-none">нет данных</span>';
    const cls = value > 0 ? 'change-up' : value < 0 ? 'change-down' : 'change-zero';
    const sign = value > 0 ? '+' : '';
    return '<span class="change-chip ' + cls + '">' + sign + fmtNum(value, 2) + '%</span>';
  }

  function buildCatalogRow(rowData, best) {
    const p = rowData.p;
    const isBest = best !== null && Math.abs(rowData.base - best) < 0.005;
    const row = el('div', 'cat-row' + (isBest ? ' best' : ''));

    const nameCell = el('div', 'cat-cell cat-cell-name');
    nameCell.appendChild(el('span', 'cat-brand', p.brand));
    if (isBest) nameCell.appendChild(el('span', 'badge-best', 'выгоднее'));
    if (p.priceSource === 'user') {
      nameCell.appendChild(el('span', 'badge-region', 'цена региона'));
      if (p.changePercent) {
        const chip = el('span', '');
        chip.innerHTML = changeChip(p.changePercent);
        nameCell.appendChild(chip.firstChild);
      }
    }

    const packCell = el('div', 'cat-cell cat-cell-pack', p.packLabel);
    const priceCell = el('div', 'cat-cell cat-cell-price', fmtMoney(p.price));

    const unitCell = el('div', 'cat-cell cat-cell-unit');
    unitCell.appendChild(el('strong', '', fmtNum(rowData.base, 2) + ' ₽/' + perBaseLabel(p.unit)));
    if (rowData.per100 != null) {
      unitCell.appendChild(el('span', 'cat-per100', fmtNum(rowData.per100, 2) + ' ₽ / ' + per100Label(p.unit)));
    }

    const actions = el('div', 'cat-actions');
    const addBtn = el('button', 'btn btn-sm', '');
    addBtn.type = 'button';
    const setAdded = (flag) => {
      addBtn.disabled = flag;
      addBtn.textContent = flag ? '✓ В справочнике' : '＋ В справочник';
      addBtn.className = 'btn btn-sm ' + (flag ? 'btn-added' : 'btn-soft');
    };
    setAdded(state.ingredients.some((i) => i.catalogId === p.id));
    addBtn.addEventListener('click', () => {
      if (state.ingredients.some((i) => i.catalogId === p.id)) {
        setAdded(true);
        return;
      }
      addFromCatalog(p);
      setAdded(true);
    });
    actions.appendChild(addBtn);

    if (apiMode && p.dbId != null) {
      const priceBtn = el('button', 'btn btn-ghost btn-sm btn-price', '₽ Внести цену');
      priceBtn.type = 'button';
      priceBtn.title = 'Указать цену этой упаковки в магазине';
      priceBtn.addEventListener('click', () => openPriceModal(p));
      actions.appendChild(priceBtn);
    }

    row.append(nameCell, packCell, priceCell, unitCell, actions);
    return row;
  }

  function renderCatalog() {
    const list = $('catalog-list');
    list.innerHTML = '';

    const query = ($('catalog-search').value || '').trim().toLowerCase();
    const categoryId = $('catalog-category').value || 'all';
    let shownProducts = 0;
    let shownGroups = 0;

    updateRegionStatus();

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
  // Внести цену (краудсорсинг)
  // ------------------------------------------------------------------ //

  function openPriceModal(product) {
    priceProduct = product;
    $('price-product').innerHTML =
      '<strong>' + escapeHtml(product.name) + '</strong>' +
      '<span>' + escapeHtml(product.packLabel) + ' · сейчас в каталоге: ' + fmtMoney(product.price) +
      ' (' + (product.priceSource === 'user' ? 'цена региона' : 'федеральный ориентир') + ')</span>';
    const geo = $('price-geo');
    if (selectedCity && selectedRegion) geo.textContent = selectedCity.name + ', ' + selectedRegion.name;
    else if (selectedRegion) geo.textContent = selectedRegion.name + ' (город не выбран)';
    else geo.textContent = 'Регион не выбран — выберите регион в шапке сайта';
    $('price-store').value = '';
    $('price-value').value = '';
    $('price-note').value = '';
    $('price-error').classList.add('hidden');
    $('price-modal').classList.remove('hidden');
    $('btn-price-submit').disabled = !selectedRegion;
    $('price-value').focus();
  }

  function closePriceModal() {
    $('price-modal').classList.add('hidden');
    priceProduct = null;
  }

  async function submitPrice() {
    if (!priceProduct) return;
    const errorEl = $('price-error');
    const priceValue = nonNegative($('price-value').value);
    if (!selectedRegion) {
      errorEl.textContent = 'Сначала выберите регион или город в шапке сайта.';
      errorEl.classList.remove('hidden');
      return;
    }
    if (!(priceValue > 0)) {
      errorEl.textContent = 'Укажите цену больше нуля.';
      errorEl.classList.remove('hidden');
      return;
    }
    const payload = {
      item_id: priceProduct.dbId,
      price: priceValue,
      store: $('price-store').value.trim() || null,
      note: $('price-note').value.trim() || null,
    };
    if (selectedCity) payload.city_id = selectedCity.id;
    else payload.region_id = selectedRegion.id;

    const submitBtn = $('btn-price-submit');
    submitBtn.disabled = true;
    try {
      const data = await apiJson('/api/prices', { method: 'POST', body: payload });
      const pending = data.observation && data.observation.status === 'pending';
      closePriceModal();
      showToast('Спасибо! ' + data.message + (pending ? ' После проверки цена появится в каталоге.' : ''));
      if (activeView === 'analytics') loadAnalytics();
    } catch (err) {
      errorEl.textContent = 'Не удалось отправить цену: ' + err.message;
      errorEl.classList.remove('hidden');
      submitBtn.disabled = false;
    }
  }

  // ------------------------------------------------------------------ //
  // Разделы: калькулятор и аналитика
  // ------------------------------------------------------------------ //

  function setActiveView(view) {
    if (view === 'analytics' && !apiMode) return;
    activeView = view;
    const calc = view === 'calc';
    $('calc-view').classList.toggle('hidden', !calc);
    $('analytics-view').classList.toggle('hidden', calc);
    $('tab-calc').classList.toggle('active', calc);
    $('tab-analytics').classList.toggle('active', !calc);
    if (!calc) loadAnalytics();
  }

  async function loadAnalytics() {
    if (!apiMode) return;
    const container = $('analytics-content');
    container.innerHTML = '<div class="an-card card"><p class="hint">Загружаем аналитику…</p></div>';
    try {
      const regionQuery = selectedRegion ? '?region_id=' + selectedRegion.id : '';
      const dynamicsQuery = selectedRegion
        ? '?region_id=' + selectedRegion.id + '&days=90'
        : '?days=90';
      const [data, dynamics, insightsData] = await Promise.all([
        apiJson('/api/analytics/summary' + regionQuery),
        apiJson('/api/analytics/dynamics' + dynamicsQuery).catch(() => null),
        apiJson('/api/insights' + regionQuery).catch(() => null),
      ]);
      $('analytics-region-label').textContent = data.region
        ? 'Регион: ' + data.region.name + (selectedCity ? ' · город: ' + selectedCity.name : '')
        : 'Россия — федеральные ориентировочные цены. Выберите регион в шапке, чтобы увидеть цены и отклонения по региону.';
      renderAnalyticsSummary(data);
      renderInsights(insightsData);
      renderDynamics(dynamics);
      populateAnalyticsGroupSelect(data);
      await loadGroupAnalytics();
    } catch (err) {
      container.innerHTML = '<div class="an-card card"><div class="empty-state">Не удалось загрузить аналитику: ' + escapeHtml(err.message) + '</div></div>';
    }
  }

  function renderAnalyticsSummary(summary) {
    const cov = summary.coverage;
    const statsHtml = [
      ['Товаров в каталоге', cov.items_total],
      ['С ценами региона', cov.items_with_region_data],
      ['Одобрено наблюдений', cov.observations_approved],
      ['На модерации', cov.observations_pending],
      ['Регионов с данными', cov.regions_with_data],
    ].map(([label, value]) => '<div class="stat"><span>' + label + '</span><strong>' + value + '</strong></div>').join('');

    const categoriesHtml = summary.categories.map((cat) =>
      '<tr>' +
      '<td><strong>' + escapeHtml(cat.name) + '</strong></td>' +
      '<td class="num">' + cat.items + '</td>' +
      '<td class="num">' + cat.groups_count + '</td>' +
      '<td class="num">' + (cat.avg_spread_percent == null ? '—' : fmtNum(cat.avg_spread_percent, 1) + '%') + '</td>' +
      '<td class="num">' + (cat.avg_change_vs_base_percent == null ? '<span class="change-chip change-none">нет данных</span>' : changeChip(cat.avg_change_vs_base_percent)) + '</td>' +
      '</tr>'
    ).join('');

    const maxSpread = summary.top_spread_groups.length ? summary.top_spread_groups[0].spread_percent : 1;
    const spreadHtml = summary.top_spread_groups.length
      ? summary.top_spread_groups.map((g, i) => {
          const width = Math.max(6, Math.min(100, g.spread_percent / maxSpread * 100)).toFixed(1);
          return '<li class="spread-row">' +
            '<div class="spread-main">' +
            '<span class="spread-rank">' + (i + 1) + '</span>' +
            '<div class="spread-info">' +
            '<button type="button" class="link-btn" data-group-id="' + g.group_id + '">' + escapeHtml(g.group_name) + '</button>' +
            '<span class="spread-sub">' + escapeHtml(g.category_name) + ' · ' + escapeHtml(g.cheapest_brand) + ' — ' + escapeHtml(g.priciest_brand) + ' · ' + g.items_count + ' ' + plural(g.items_count, 'марка', 'марки', 'марок') + '</span>' +
            '</div>' +
            '<span class="spread-value">+' + fmtNum(g.spread_percent, 1) + '%</span>' +
            '</div>' +
            '<div class="spread-bar"><span style="width:' + width + '%"></span></div>' +
            '<div class="spread-sub2">от ' + fmtNum(g.min_per_base, 2) + ' до ' + fmtNum(g.max_per_base, 2) + ' ₽/' + escapeHtml(g.per_base_label) + '</div>' +
            '</li>';
        }).join('')
      : '<li class="struct-empty">Нет групп с несколькими марками.</li>';

    const changes = summary.top_changes || [];
    const changesHtml = changes.length
      ? '<ul class="change-list">' + changes.map((ch) =>
          '<li class="change-row">' +
          '<div class="change-info"><strong>' + escapeHtml(ch.name) + '</strong><span class="spread-sub">' + escapeHtml(ch.group_name) + ' · ' + escapeHtml(ch.pack_label) + '</span></div>' +
          '<div class="change-prices"><span class="price-old">' + fmtMoney(ch.base_price) + '</span> → <strong>' + fmtMoney(ch.price) + '</strong> <span class="spread-sub">(' + fmtNum(ch.per_base_price, 2) + ' ₽/' + escapeHtml(ch.per_base_label) + ')</span></div>' +
          '<div>' + changeChip(ch.change_percent) + '</div>' +
          '</li>'
        ).join('') + '</ul>'
      : '<div class="empty-state">' + (summary.region
          ? 'В регионе пока нет одобренных цен для сравнения. Внесите цену на товар в каталоге — после проверки она появится здесь.'
          : 'Выберите регион в шапке сайта, чтобы сравнить его цены с федеральными. Сейчас показаны федеральные ориентиры.') + '</div>';

    let html = '<div id="analytics-insights"></div><div class="an-card card"><div class="stats-grid-inline">' + statsHtml + '</div></div>';
    html += '<div class="an-card card">' +
      '<h3 class="an-title">📊 Разброс цен по категориям</h3>' +
      '<p class="hint an-hint">Средний разброс — насколько в среднем различаются цены между марками внутри групп категории. «Изменение к базе» считается по товарам, для которых есть одобренные цены региона.</p>' +
      '<div class="table-wrap"><table class="an-table"><thead><tr><th>Категория</th><th class="num">Товаров</th><th class="num">Групп</th><th class="num">Средний разброс</th><th class="num">Изменение к базе</th></tr></thead><tbody>' + categoriesHtml + '</tbody></table></div>' +
      '</div>';
    html += '<div class="an-grid">' +
      '<div class="an-card card">' +
      '<h3 class="an-title">🏆 Где марки сильнее всего различаются по цене</h3>' +
      '<p class="hint an-hint">Топ-10 групп: разница между самой выгодной и самой дорогой маркой в пересчёте на кг / л / шт.</p>' +
      '<ul class="spread-list">' + spreadHtml + '</ul>' +
      '</div>' +
      '<div class="an-card card">' +
      '<h3 class="an-title">💰 Цены региона против федеральных</h3>' +
      '<p class="hint an-hint">Товары, по которым цена региона сильнее всего отличается от базового ориентира.</p>' +
      changesHtml +
      '</div>' +
      '</div>';
    html += '<div id="analytics-dynamics"></div>';
    html += '<div class="an-card card">' +
      '<div class="an-card-head">' +
      '<h3 class="an-title">🔎 Сравнение марок в группе</h3>' +
      '<select id="analytics-group-select" class="analytics-group-select" aria-label="Товарная группа"></select>' +
      '</div>' +
      '<div id="analytics-group"><p class="hint">Загружаем…</p></div>' +
      '</div>';

    $('analytics-content').innerHTML = html;
  }

  function formatShortDate(iso) {
    const parts = String(iso || '').split('-');
    return parts.length === 3 ? parts[2] + '.' + parts[1] : String(iso || '');
  }

  function formatDateTimeShort(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso);
    return d.toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
  }

  const INSIGHT_ICONS = { positive: '✅', warning: '⚠️', info: 'ℹ️', opportunity: '💡' };
  const INSIGHT_KINDS = ['positive', 'warning', 'info', 'opportunity'];

  function renderInsights(data) {
    const container = $('analytics-insights');
    if (!container) return;
    if (!data || !Array.isArray(data.insights) || !data.insights.length) {
      container.innerHTML = '';
      return;
    }
    const sourceMap = { yandexgpt: 'ИИ: YandexGPT', gigachat: 'ИИ: GigaChat', mock: 'ИИ: демо-режим', rules: 'Правила' };
    const sourceLabel = sourceMap[data.source] || data.source || 'Правила';
    const isAi = data.source && data.source !== 'rules';
    const items = data.insights.map((item) => {
      const kind = INSIGHT_KINDS.includes(item.kind) ? item.kind : 'info';
      return '<li class="insight-item insight-' + kind + '">' +
        '<div class="insight-icon" aria-hidden="true">' + INSIGHT_ICONS[kind] + '</div>' +
        '<div class="insight-body">' +
        '<div class="insight-title">' + escapeHtml(item.title) + '</div>' +
        '<div class="insight-text">' + escapeHtml(item.text) + '</div>' +
        '</div></li>';
    }).join('');
    const note = isAi
      ? 'Сформулировано ИИ по готовым цифрам бэкенда — числа не изменяются. '
      : 'Автоматические выводы по цифрам выше — работают без ИИ и без оплаты. ';
    container.innerHTML = '<div class="an-card card insights-card">' +
      '<div class="an-card-head">' +
      '<h3 class="an-title">💡 Что это значит</h3>' +
      '<span class="insight-source" title="Источник выводов">' + escapeHtml(sourceLabel) + '</span>' +
      '</div>' +
      '<p class="hint an-hint">' + note + 'Обновлено: ' + escapeHtml(formatDateTimeShort(data.generated_at)) + (data.cached ? ' (из кэша)' : '') + '</p>' +
      '<ul class="insight-list">' + items + '</ul>' +
      '</div>';
  }

  function renderDynamics(dynamics) {
    const container = $('analytics-dynamics');
    if (!container) return;
    if (!dynamics || !dynamics.dates || !dynamics.dates.length) {
      container.innerHTML = '<div class="an-card card">' +
        '<h3 class="an-title">📈 Динамика цен</h3>' +
        '<p class="hint an-hint">История цен ещё не накоплена. Снимки делаются автоматически раз в день; как только появятся два снимка, здесь будет график индекса цен и список изменившихся товаров.</p>' +
        '</div>';
      return;
    }

    const series = dynamics.series || [];
    const firstDate = dynamics.dates[0];
    const lastDate = dynamics.dates[dynamics.dates.length - 1];
    const last = series[series.length - 1];
    const periodLabel = firstDate === lastDate ? escapeHtml(formatShortDate(firstDate)) : escapeHtml(formatShortDate(firstDate)) + ' — ' + escapeHtml(formatShortDate(lastDate));

    let html = '<div class="an-card card">' +
      '<h3 class="an-title">📈 Динамика цен за ' + dynamics.days + ' дн.</h3>' +
      '<p class="hint an-hint">Индекс цен по ежедневным снимкам (' + periodLabel + '): 100 — уровень первого снимка. Снимки делаются автоматически раз в день.</p>';

    if (series.length >= 2) {
      const width = 640;
      const height = 170;
      const padX = 34;
      const padY = 18;
      const values = series.map((s) => s.index);
      let minV = Math.min.apply(null, values);
      let maxV = Math.max.apply(null, values);
      if (maxV - minV < 0.5) {
        minV -= 1;
        maxV += 1;
      }
      const stepX = (width - padX * 2) / (series.length - 1);
      const points = series.map((s, i) => ({
        x: padX + stepX * i,
        y: height - padY - ((s.index - minV) / (maxV - minV)) * (height - padY * 2),
        date: s.date,
        index: s.index,
      }));
      const polyline = points.map((p) => p.x.toFixed(1) + ',' + p.y.toFixed(1)).join(' ');
      const area = 'M ' + points[0].x.toFixed(1) + ' ' + (height - padY).toFixed(1) + ' ' +
        points.map((p) => 'L ' + p.x.toFixed(1) + ' ' + p.y.toFixed(1)).join(' ') +
        ' L ' + points[points.length - 1].x.toFixed(1) + ' ' + (height - padY).toFixed(1) + ' Z';
      const labelIndexes = series.length <= 5
        ? series.map((_, i) => i)
        : [0, Math.floor((series.length - 1) / 2), series.length - 1];
      const labelsHtml = labelIndexes.map((i) => {
        const p = points[i];
        const anchor = i === 0 ? 'start' : i === series.length - 1 ? 'end' : 'middle';
        return '<text x="' + p.x.toFixed(1) + '" y="' + (height - 3) + '" text-anchor="' + anchor + '" class="dyn-label">' + escapeHtml(formatShortDate(p.date)) + '</text>';
      }).join('');
      const dots = points.map((p) =>
        '<circle cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="' + (series.length > 30 ? 2 : 3.2) + '" class="dyn-dot"><title>' + escapeHtml(p.date) + ': ' + fmtNum(p.index, 2) + '</title></circle>'
      ).join('');
      const svg = '<svg viewBox="0 0 ' + width + ' ' + height + '" class="dyn-chart" role="img" aria-label="График индекса цен">' +
        '<line x1="' + padX + '" y1="' + (height - padY) + '" x2="' + (width - padX) + '" y2="' + (height - padY) + '" class="dyn-axis"></line>' +
        '<path d="' + area + '" class="dyn-area"></path>' +
        '<polyline points="' + polyline + '" class="dyn-line"></polyline>' +
        dots + labelsHtml +
        '</svg>';
      const indexChange = last.index - 100;
      const summaryHtml = '<div class="dyn-summary">' +
        '<div class="mini-stat"><span>Снимков</span><strong>' + series.length + '</strong></div>' +
        '<div class="mini-stat"><span>Индекс сейчас</span><strong>' + fmtNum(last.index, 2) + '</strong></div>' +
        '<div class="mini-stat"><span>Изменение</span><strong>' + (indexChange > 0 ? '+' : '') + fmtNum(indexChange, 2) + '%</strong></div>' +
        '<div class="mini-stat"><span>Товаров в сравнении</span><strong>' + dynamics.items_tracked + '</strong></div>' +
        '</div>';

      const changes = dynamics.changes || [];
      const changesHtml = changes.length
        ? '<ul class="change-list dyn-changes">' + changes.map((ch) =>
            '<li class="change-row">' +
            '<div class="change-info"><strong>' + escapeHtml(ch.name) + '</strong><span class="spread-sub">' + escapeHtml(ch.group_name) + ' · ' + escapeHtml(ch.pack_label) + '</span></div>' +
            '<div class="change-prices"><span class="price-old">' + fmtMoney(ch.first_price) + '</span> → <strong>' + fmtMoney(ch.last_price) + '</strong> <span class="spread-sub">(' + fmtNum(ch.last_per_base, 2) + ' ₽/' + escapeHtml(ch.per_base_label) + ')</span></div>' +
            '<div>' + changeChip(ch.change_percent) + '</div>' +
            '</li>'
          ).join('') + '</ul>'
        : '<p class="hint an-hint" style="margin:10px 0 0">За период цены не изменились.</p>';

      html += '<div class="dyn-wrap">' + svg + summaryHtml + '</div>' + changesHtml;
    } else {
      html += '<div class="empty-state">Пока есть только один снимок (' + escapeHtml(formatShortDate(firstDate)) +
        '). Как только появится второй (на следующий день или после ручного снимка в админке), здесь появится график и список подорожавших или подешевевших товаров.</div>';
    }

    html += '</div>';
    container.innerHTML = html;
  }

  function populateAnalyticsGroupSelect(summary) {
    const select = $('analytics-group-select');
    if (!select) return;
    select.innerHTML = '';
    const groups = [];
    for (const cat of catalog.categories) {
      const options = cat.groups.filter((g) => g.id != null);
      if (!options.length) continue;
      const optgroup = document.createElement('optgroup');
      optgroup.label = cat.name;
      for (const group of options) {
        const option = el('option', '', group.name);
        option.value = String(group.id);
        optgroup.appendChild(option);
        groups.push(group.id);
      }
      select.appendChild(optgroup);
    }
    if (!groups.length) {
      analyticsGroupId = null;
      return;
    }
    const topGroupId = summary.top_spread_groups[0] ? summary.top_spread_groups[0].group_id : null;
    if (analyticsGroupId == null || !groups.includes(analyticsGroupId)) {
      analyticsGroupId = topGroupId != null && groups.includes(topGroupId) ? topGroupId : groups[0];
    }
    select.value = String(analyticsGroupId);
  }

  async function loadGroupAnalytics() {
    const container = $('analytics-group');
    if (!container || analyticsGroupId == null) return;
    container.innerHTML = '<p class="hint">Загружаем…</p>';
    try {
      const params = new URLSearchParams();
      if (selectedRegion) params.set('region_id', String(selectedRegion.id));
      const qs = params.toString();
      const data = await apiJson('/api/analytics/groups/' + analyticsGroupId + (qs ? '?' + qs : ''));
      renderGroupAnalytics(data);
    } catch (err) {
      container.innerHTML = '<div class="empty-state">Не удалось загрузить данные группы: ' + escapeHtml(err.message) + '</div>';
    }
  }

  function renderGroupAnalytics(data) {
    const container = $('analytics-group');
    if (!container) return;
    const st = data.stats;
    const chips = [
      ['Мин', fmtNum(st.min_per_base, 2) + ' ₽/' + st.per_base_label],
      ['Макс', fmtNum(st.max_per_base, 2) + ' ₽/' + st.per_base_label],
      ['Среднее', fmtNum(st.avg_per_base, 2) + ' ₽/' + st.per_base_label],
      ['Медиана', fmtNum(st.median_per_base, 2) + ' ₽/' + st.per_base_label],
      ['Разброс', fmtNum(st.spread_percent, 1) + '%'],
      ['Выгоднее', st.cheapest_brand || '—'],
    ].map(([label, value]) => '<div class="mini-stat"><span>' + label + '</span><strong>' + escapeHtml(value) + '</strong></div>').join('');

    const rows = data.items.map((item) =>
      '<tr' + (item.id === st.cheapest_item_id && st.count > 1 ? ' class="best-row"' : '') + '>' +
      '<td><strong>' + escapeHtml(item.brand) + '</strong>' + (item.id === st.cheapest_item_id && st.count > 1 ? ' <span class="badge-best">выгоднее</span>' : '') + '</td>' +
      '<td>' + escapeHtml(item.pack_label) + '</td>' +
      '<td class="num">' + fmtMoney(item.price) + '</td>' +
      '<td class="num"><strong>' + fmtNum(item.per_base_price, 2) + ' ₽/' + escapeHtml(item.per_base_label) + '</strong>' +
        (item.per100_price != null ? '<span class="cat-per100"> · ' + fmtNum(item.per100_price, 2) + ' ₽ / ' + escapeHtml(item.per100_label) + '</span>' : '') + '</td>' +
      '<td>' + (item.price_source === 'user' ? '<span class="badge-region">цена региона</span>' : '<span class="badge-base">ориентир</span>') + '</td>' +
      '<td class="num">' + (item.price_source === 'user' ? changeChip(item.change_percent) : '—') + '</td>' +
      '</tr>'
    ).join('');

    container.innerHTML = '<div class="mini-stats">' + chips + '</div>' +
      '<div class="table-wrap"><table class="an-table"><thead><tr><th>Марка</th><th>Упаковка</th><th class="num">Цена</th><th class="num">За единицу</th><th>Источник</th><th class="num">К базе</th></tr></thead><tbody>' + rows + '</tbody></table></div>';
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
    $('btn-sync-prices').addEventListener('click', syncPricesFromCatalog);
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

    // Внести цену
    $('btn-close-price').addEventListener('click', closePriceModal);
    $('btn-price-cancel').addEventListener('click', closePriceModal);
    $('btn-price-submit').addEventListener('click', submitPrice);
    $('price-value').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') submitPrice();
    });

    // Регион и город
    $('region-select').addEventListener('change', onRegionChange);
    $('city-input').addEventListener('input', onCityInput);
    $('city-input').addEventListener('change', onCityChange);

    // Вкладки и аналитика
    $('tab-calc').addEventListener('click', () => setActiveView('calc'));
    $('tab-analytics').addEventListener('click', () => setActiveView('analytics'));
    $('btn-analytics-refresh').addEventListener('click', () => {
      if (activeView === 'analytics') loadAnalytics();
    });
    $('analytics-content').addEventListener('change', (e) => {
      if (e.target && e.target.id === 'analytics-group-select') {
        analyticsGroupId = Number(e.target.value);
        loadGroupAnalytics();
      }
    });
    $('analytics-content').addEventListener('click', (e) => {
      const btn = e.target.closest('.link-btn[data-group-id]');
      if (!btn) return;
      analyticsGroupId = Number(btn.dataset.groupId);
      const select = $('analytics-group-select');
      if (select) select.value = String(analyticsGroupId);
      loadGroupAnalytics();
      const section = $('analytics-group');
      if (section && section.scrollIntoView) section.scrollIntoView({ behavior: 'smooth', block: 'center' });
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
    $('price-modal').addEventListener('click', (e) => {
      if (e.target === $('price-modal')) closePriceModal();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key !== 'Escape') return;
      if (!$('price-modal').classList.contains('hidden')) { closePriceModal(); return; }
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

  async function initBackend() {
    apiMode = await detectBackend();
    if (!apiMode) return;
    try {
      const data = await apiJson('/api/regions');
      regions = data.regions || [];
    } catch (err) {
      console.warn('Не удалось загрузить регионы:', err);
      apiMode = false;
      return;
    }
    $('region-bar').classList.remove('hidden');
    $('tab-analytics').classList.remove('hidden');
    $('btn-sync-prices').classList.remove('hidden');
    restoreRegionPrefs();
    updateRegionStatus();
    await loadCatalogFromApi();
  }

  document.addEventListener('DOMContentLoaded', () => {
    populateCategorySelects();
    bindEvents();
    renderEditor();
    initBackend();
  });
})();
