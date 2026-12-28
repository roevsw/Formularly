/**
 * Interactive periodic table for Formularly.
 *
 * Renders the complete 18-column table (periods 1-7, with the lanthanides and
 * actinides in two 15-cell rows below), category filters, search, a detail
 * panel and full keyboard navigation. Selecting an element calls `onInsert`
 * (or dispatches a `element-picker:insert` event) so the host can drop the
 * symbol into the calculator entry line or the equation editor.
 *
 * Usage:
 *   import { createElementPicker } from './ui/element-picker.js';
 *   const table = createElementPicker('#element-picker-mount', {
 *     onInsert(element, meta) { calculator.insert(element.symbol); },
 *   });
 */
import {
  ELEMENTS, CATEGORIES, CATEGORY_COUNTS, PLACEHOLDERS, buildGridRows,
  categoryLabel, searchElements, hasActiveFilter, elementByZ, lookupElement,
  formatWeightValue, formatWeightUncertainty, formatAtomicWeight,
  formatElectronegativity, formatOxidationStates, formatState, formatTemperature,
  formatDensity, formatDiscovered, formatGroup, formatPeriod, formatBlock,
  elementAriaLabel, elementTitle,
} from '../core/element-picker-data.js';

/** Clicks on these keep the selected element; a click anywhere else in the table lets it go. */
const KEEP_SELECTION_ON = Object.freeze(['button', 'input', 'select', 'textarea', 'a', 'label', '[data-z]', '[data-placeholder]', '.ep-detail']);

const SVG_NS = 'http://www.w3.org/2000/svg';
let instanceSeq = 0;

function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = String(text);
  return node;
}

function makeButton(className, text) {
  const btn = document.createElement('button');
  btn.setAttribute('type', 'button');
  if (className) btn.className = className;
  if (text != null) btn.textContent = String(text);
  return btn;
}

function makeSvg(paths) {
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('focusable', 'false');
  svg.setAttribute('class', 'ep-icon');
  for (const d of paths) {
    const path = document.createElementNS(SVG_NS, 'path');
    path.setAttribute('d', d);
    svg.appendChild(path);
  }
  return svg;
}

/** Electron configuration with superscript counts, built from DOM nodes. */
function configurationFragment(el) {
  const frag = document.createDocumentFragment();
  const tokens = String(el.electronConfiguration || '').split(' ').filter(Boolean);
  tokens.forEach((token, index) => {
    if (index) frag.appendChild(document.createTextNode(' '));
    const m = /^([1-7][spdf])(\d+)$/.exec(token);
    if (m) {
      frag.appendChild(document.createTextNode(m[1]));
      const sup = document.createElement('sup');
      sup.textContent = m[2];
      frag.appendChild(sup);
    } else {
      frag.appendChild(document.createTextNode(token));
    }
  });
  if (el.configPredicted) {
    frag.appendChild(document.createTextNode(' '));
    const note = make('span', 'ep-note', '(predicted)');
    frag.appendChild(note);
  }
  return frag;
}

const VALID_FILTER_KEYS = ['query', 'category', 'state', 'block', 'period', 'group'];

export class ElementPicker {
  /**
   * @param {Element|string} container element or selector to mount into
   * @param {object} [options]
   * @param {(element: object, meta: object) => void} [options.onInsert] called when an element is chosen
   * @param {(element: object, meta: object) => void} [options.onSelect] called when the detail selection changes
   * @param {boolean} [options.insertOnActivate=true] click / Enter inserts; set false for select-only cells
   * @param {number|string} [options.initialSelection] atomic number or symbol shown on load
   * @param {boolean} [options.showBrand=true] show the e^iπ mark in the header
   * @param {boolean} [options.showFilters=true] show the category filter row
   * @param {boolean} [options.compact=false] tighter cells
   * @param {string} [options.title] header title
   * @param {string} [options.subtitle] header subtitle
   * @param {(element: object) => string} [options.insertLabel] detail button label
   */
  constructor(container, options = {}) {
    const host = typeof container === 'string' ? document.querySelector(container) : container;
    if (!host) throw new Error(`ElementPicker: container not found (${container})`);
    this.container = host;
    this.options = {
      onInsert: null,
      onSelect: null,
      insertOnActivate: true,
      initialSelection: null,
      initialQuery: '',
      showBrand: true,
      showFilters: true,
      compact: false,
      title: 'Periodic table of elements',
      subtitle: 'Pick an element to insert its symbol',
      insertLabel: null,
      ...options,
    };
    this.uid = `ep-${++instanceSeq}`;
    this.filters = { query: '', category: '', state: '', block: '', period: null, group: null };
    this.selected = null;
    this.activeZ = 1;
    this.cells = new Map();
    this.placeholders = new Map();
    this.chipEls = new Map();
    this.geometry = new Map();
    this._matches = new Set(ELEMENTS.map(el => el.z));
    this._roving = null;
    this._typeBuffer = '';
    this._typeTimer = null;
    this._flashTimers = new Map();
    this._copyTimer = null;
    this._build();
    this._bind();
    this._watchNameFit();
    if (this.options.initialQuery) {
      this.filters.query = String(this.options.initialQuery);
      if (this.searchInput) this.searchInput.value = this.filters.query;
    }
    this._applyFilters();
    const initial = this.options.initialSelection != null ? lookupElement(this.options.initialSelection) : null;
    if (initial) this.select(initial, { source: 'initial' });
    else this._setRoving(this.cells.get(1)?.button || null);
    this._renderDetail();
  }

  // -------------------------------------------------------------------------
  // Public API
  // -------------------------------------------------------------------------

  /** Element record currently shown in the detail panel (or null). */
  get selection() { return this.selected; }

  /** Current filter values. */
  getFilters() { return { ...this.filters }; }

  /** Elements matching the current query and filters, in atomic-number order. */
  getMatches() { return ELEMENTS.filter(el => this._matches.has(el.z)); }

  /** Select an element (number, symbol, name or record) without inserting it. */
  select(value, { focus = false, source = 'api' } = {}) {
    const el = this._resolve(value);
    if (!el) return null;
    const changed = !this.selected || this.selected.z !== el.z;
    this.selected = el;
    this.activeZ = el.z;
    for (const [z, rec] of this.cells) {
      const on = z === el.z;
      rec.cell.setAttribute('aria-selected', on ? 'true' : 'false');
      rec.cell.className = on ? 'ep-cell is-selected' : 'ep-cell';
      rec.button.className = on ? 'ep-el is-selected' : 'ep-el';
      rec.button.setAttribute('tabindex', on ? '0' : '-1');
      if (on) this._roving = rec.button;
    }
    for (const rec of this.placeholders.values()) rec.button.setAttribute('tabindex', '-1');
    this._renderDetail();
    if (focus && this.cells.get(el.z)) {
      const btn = this.cells.get(el.z).button;
      if (typeof btn.focus === 'function') btn.focus();
      if (typeof btn.scrollIntoView === 'function') {
        try { btn.scrollIntoView({ block: 'nearest', inline: 'nearest' }); } catch { /* older engines */ }
      }
    }
    if (changed) this._emitSelect(el, source);
    return el;
  }

  /**
   * Clear the current selection and restore the empty detail panel. The last
   * element keeps the keyboard entry point, so Tab still reaches the table.
   * @returns {boolean} whether an element was selected
   */
  clearSelection() {
    const had = !!this.selected;
    this.selected = null;
    for (const rec of this.cells.values()) {
      rec.cell.setAttribute('aria-selected', 'false');
      rec.cell.className = 'ep-cell';
      rec.button.className = 'ep-el';
    }
    this._setRoving(this.cells.get(this.activeZ)?.button || this.cells.get(1)?.button || null);
    this._renderDetail();
    if (had) this._announce('No element selected');
    return had;
  }

  /**
   * Let the selected element go after a click on empty space. A click on a
   * control (an element, a button, the search box) or on the element details
   * keeps it. Hosts call this for clicks around the table as well.
   * @returns {boolean} whether the selection was let go
   */
  releaseOnEmptyClick(target) {
    if (!this.selected || typeof target?.closest !== 'function') return false;
    if (KEEP_SELECTION_ON.some(selector => target.closest(selector))) return false;
    return this.clearSelection();
  }

  /** Select an element and ask the host to insert its symbol. */
  activate(value, { source = 'api' } = {}) {
    const el = this._resolve(value);
    if (!el) return null;
    if (!this.selected || this.selected.z !== el.z) this.select(el, { source });
    this._flash(el.z);
    const meta = { element: el, z: el.z, symbol: el.symbol, name: el.name, source };
    if (typeof this.options.onInsert === 'function') this.options.onInsert(el, meta);
    this._dispatch('element-picker:insert', meta);
    this._announce(`Inserted ${el.symbol}, ${el.name}`);
    return el;
  }

  /** Merge filter values; empty strings clear a field. */
  setFilters(patch = {}) {
    for (const key of VALID_FILTER_KEYS) {
      if (!(key in patch)) continue;
      if (key === 'query') this.filters.query = String(patch.query ?? '');
      else if (key === 'period' || key === 'group') {
        const v = patch[key];
        this.filters[key] = v === '' || v == null ? null : Number(v);
      } else this.filters[key] = String(patch[key] ?? '');
    }
    if (this.searchInput && 'query' in patch && this.searchInput.value !== this.filters.query) {
      this.searchInput.value = this.filters.query;
    }
    this._applyFilters();
    return this.getMatches();
  }

  /** Alias for setFilters. */
  setFilter(patch = {}) { return this.setFilters(patch); }

  clearFilters({ focusSearch = false } = {}) {
    this.filters = { query: '', category: '', state: '', block: '', period: null, group: null };
    if (this.searchInput) this.searchInput.value = '';
    this._applyFilters();
    if (focusSearch) this.focusSearch();
  }

  /** Move focus to the selected cell (or hydrogen when nothing is selected). */
  focusGrid() {
    const z = this.selected?.z || this.activeZ || 1;
    const rec = this.cells.get(z) || this.cells.get(1);
    if (rec) { this._setRoving(rec.button); rec.button.focus(); }
  }

  focusSearch() {
    if (this.searchInput) {
      this.searchInput.focus();
      if (typeof this.searchInput.select === 'function') this.searchInput.select();
    }
  }

  /** Jump to the first element of a series ("lanthanides" or "actinides"). */
  openSeries(id) {
    const ph = PLACEHOLDERS.find(p => p.id === id || p.table === id);
    if (!ph) return null;
    return this.select(ph.firstZ, { focus: true, source: 'placeholder' });
  }

  /** Remove the component and its listeners from the container. */
  destroy() {
    if (this._nameFitObserver) this._nameFitObserver.disconnect();
    this._nameFitObserver = null;
    clearTimeout(this._typeTimer);
    clearTimeout(this._copyTimer);
    for (const timer of this._flashTimers.values()) clearTimeout(timer);
    this._flashTimers.clear();
    if (this.root && this.root.parentNode === this.container) this.container.removeChild(this.root);
    else this.container.textContent = '';
    this.cells.clear();
    this.placeholders.clear();
    this.chipEls.clear();
    this.geometry.clear();
    this.root = null;
  }

  /** Keep every element name whole in its cell: refit when the table is laid out, resized or its font loads. */
  _watchNameFit() {
    const refit = () => { if (this.grid) fitElementNames(this.grid); };
    const win = this.container.ownerDocument?.defaultView;
    if (win && typeof win.ResizeObserver === 'function') {
      this._nameFitObserver = new win.ResizeObserver(refit);
      this._nameFitObserver.observe(this.grid);
    }
    win?.requestAnimationFrame?.(refit);
    this.container.ownerDocument?.fonts?.ready?.then(refit, () => {});
  }

  // -------------------------------------------------------------------------
  // Construction
  // -------------------------------------------------------------------------

  _resolve(value) {
    if (value && typeof value === 'object' && typeof value.z === 'number') return elementByZ(value.z);
    return lookupElement(value);
  }

  _build() {
    const uid = this.uid;
    while (this.container.firstChild) this.container.removeChild(this.container.firstChild);

    const root = make('section', `ep${this.options.compact ? ' ep-compact' : ''}`);
    root.setAttribute('aria-labelledby', `${uid}-title`);
    this.root = root;

    // Header -----------------------------------------------------------------
    const head = make('header', 'ep-head');
    if (this.options.showBrand) {
      const brand = make('div', 'ep-brand');
      brand.setAttribute('aria-hidden', 'true');
      const e = make('span', null, 'e');
      const sup = make('sup', null, 'iπ');
      brand.appendChild(e);
      brand.appendChild(sup);
      head.appendChild(brand);
    }
    const heading = make('div', 'ep-heading');
    const title = make('h3', 'ep-title', this.options.title);
    title.setAttribute('id', `${uid}-title`);
    const subtitle = make('p', 'ep-subtitle', this.options.subtitle);
    heading.appendChild(title);
    heading.appendChild(subtitle);
    head.appendChild(heading);

    const searchWrap = make('div', 'ep-search');
    searchWrap.appendChild(makeSvg(['M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14z', 'M20 20l-3.6-3.6']));
    const search = document.createElement('input');
    search.setAttribute('type', 'search');
    search.setAttribute('id', `${uid}-search`);
    search.setAttribute('class', 'ep-search-input');
    search.setAttribute('placeholder', 'Search symbol, name or atomic number');
    search.setAttribute('aria-label', 'Search elements');
    search.setAttribute('autocomplete', 'off');
    search.setAttribute('spellcheck', 'false');
    searchWrap.appendChild(search);
    const searchClear = makeButton('ep-search-clear', 'Clear');
    searchClear.setAttribute('aria-label', 'Clear search');
    searchClear.hidden = true;
    searchWrap.appendChild(searchClear);
    head.appendChild(searchWrap);
    root.appendChild(head);
    this.searchInput = search;
    this.searchClearBtn = searchClear;

    // Category filters (also act as the colour legend) ------------------------
    if (this.options.showFilters) {
      const filters = make('div', 'ep-filters');
      filters.setAttribute('role', 'group');
      filters.setAttribute('aria-label', 'Filter by category');
      const allChip = makeButton('ep-chip is-active');
      allChip.appendChild(make('span', 'ep-chip-label', 'All'));
      allChip.appendChild(make('span', 'ep-chip-count', String(ELEMENTS.length)));
      allChip.setAttribute('data-filter-category', '');
      allChip.setAttribute('aria-pressed', 'true');
      filters.appendChild(allChip);
      this.chipEls.set('', allChip);
      for (const cat of CATEGORIES) {
        const chip = makeButton('ep-chip');
        chip.setAttribute('data-filter-category', cat.id);
        chip.setAttribute('data-category', cat.id);
        chip.setAttribute('aria-pressed', 'false');
        const swatch = make('span', 'ep-swatch');
        swatch.setAttribute('aria-hidden', 'true');
        chip.appendChild(swatch);
        chip.appendChild(make('span', 'ep-chip-label', cat.label));
        chip.appendChild(make('span', 'ep-chip-count', String(CATEGORY_COUNTS[cat.id] || 0)));
        filters.appendChild(chip);
        this.chipEls.set(cat.id, chip);
      }
      const clear = makeButton('ep-clear-filters', 'Clear filters');
      clear.hidden = true;
      filters.appendChild(clear);
      root.appendChild(filters);
      this.clearFiltersBtn = clear;
    }

    // Status ------------------------------------------------------------------
    const status = make('div', 'ep-status', `Showing all ${ELEMENTS.length} elements`);
    status.setAttribute('id', `${uid}-status`);
    status.setAttribute('role', 'status');
    status.setAttribute('aria-live', 'polite');
    root.appendChild(status);
    this.statusEl = status;

    // Body: grid + detail panel ----------------------------------------------
    const body = make('div', 'ep-body');

    const scroll = make('div', 'ep-scroll');
    const grid = make('div', 'ep-grid');
    grid.setAttribute('id', `${uid}-grid`);
    grid.setAttribute('role', 'grid');
    grid.setAttribute('aria-labelledby', `${uid}-title`);
    grid.setAttribute('aria-rowcount', '10');
    grid.setAttribute('aria-colcount', '18');
    scroll.appendChild(grid);
    body.appendChild(scroll);
    this.grid = grid;

    // Column headers (group numbers 1-18)
    const headRow = make('div', 'ep-row ep-row-head');
    headRow.setAttribute('role', 'row');
    headRow.setAttribute('aria-rowindex', '1');
    const corner = make('span', 'ep-corner');
    corner.setAttribute('role', 'presentation');
    headRow.appendChild(corner);
    for (let g = 1; g <= 18; g++) {
      const gh = make('span', 'ep-group', String(g));
      gh.setAttribute('role', 'columnheader');
      gh.setAttribute('aria-colindex', String(g));
      headRow.appendChild(gh);
    }
    grid.appendChild(headRow);

    const rows = buildGridRows();
    for (const row of rows) {
      const rowEl = make('div', `ep-row${row.kind === 'series' ? ' ep-row-series' : ''}`);
      rowEl.setAttribute('role', 'row');
      rowEl.setAttribute('data-row', String(row.row));
      rowEl.setAttribute('aria-rowindex', String(row.row + 1));
      if (row.kind === 'series') rowEl.setAttribute('aria-label', `${row.label} series`);
      if (row.kind === 'period') {
        const periodCell = make('span', 'ep-period', row.label);
        periodCell.setAttribute('role', 'rowheader');
        periodCell.setAttribute('aria-label', `Period ${row.period}`);
        rowEl.appendChild(periodCell);
      } else {
        const rowLabel = make('span', 'ep-rowlabel', row.label);
        rowLabel.setAttribute('role', 'rowheader');
        rowLabel.setAttribute('aria-label', `${row.label} series`);
        rowEl.appendChild(rowLabel);
      }

      for (const cell of row.cells) {
        if (cell.type === 'element') {
          const el = cell.element;
          const wrap = make('div', 'ep-cell');
          wrap.setAttribute('role', 'gridcell');
          wrap.setAttribute('aria-colindex', String(cell.col));
          wrap.setAttribute('aria-selected', 'false');
          const btn = makeButton('ep-el');
          btn.setAttribute('data-z', String(el.z));
          btn.setAttribute('data-symbol', el.symbol);
          btn.setAttribute('data-category', el.category);
          btn.setAttribute('tabindex', '-1');
          btn.setAttribute('aria-label', elementAriaLabel(el));
          btn.setAttribute('title', elementTitle(el));
          btn.appendChild(make('span', 'ep-z', String(el.z)));
          btn.appendChild(make('span', 'ep-sym', el.symbol));
          btn.appendChild(make('span', 'ep-name', el.name));
          btn.appendChild(make('span', 'ep-mass', formatWeightValue(el)));
          wrap.appendChild(btn);
          rowEl.appendChild(wrap);
          this.cells.set(el.z, { cell: wrap, button: btn, element: el });
          this.geometry.set(`${row.row}:${cell.col}`, { type: 'element', z: el.z });
        } else if (cell.type === 'placeholder') {
          const ph = cell.placeholder;
          const wrap = make('div', 'ep-cell ep-cell-placeholder');
          wrap.setAttribute('role', 'gridcell');
          wrap.setAttribute('aria-colindex', String(cell.col));
          const btn = makeButton('ep-placeholder');
          btn.setAttribute('data-placeholder', ph.id);
          btn.setAttribute('tabindex', '-1');
          btn.setAttribute('aria-label', `${ph.name}, elements ${ph.firstZ} to ${ph.lastZ}. Open the ${ph.name.toLowerCase()} series.`);
          btn.setAttribute('title', `${ph.name} (${ph.label})`);
          btn.appendChild(make('span', 'ep-ph-range', ph.label));
          btn.appendChild(make('span', 'ep-ph-name', ph.name));
          wrap.appendChild(btn);
          rowEl.appendChild(wrap);
          this.placeholders.set(ph.id, { cell: wrap, button: btn, placeholder: ph });
          this.geometry.set(`${row.row}:${cell.col}`, { type: 'placeholder', id: ph.id });
        } else {
          const empty = make('span', 'ep-empty');
          empty.setAttribute('role', 'presentation');
          empty.setAttribute('aria-hidden', 'true');
          rowEl.appendChild(empty);
        }
      }
      if (row.trailing) {
        for (let i = 0; i < row.trailing; i++) {
          const empty = make('span', 'ep-empty');
          empty.setAttribute('role', 'presentation');
          empty.setAttribute('aria-hidden', 'true');
          rowEl.appendChild(empty);
        }
      }
      grid.appendChild(rowEl);
    }

    // Detail panel ------------------------------------------------------------
    const detail = make('aside', 'ep-detail');
    detail.setAttribute('id', `${uid}-detail`);
    detail.setAttribute('aria-label', 'Element details');
    body.appendChild(detail);
    this.detailEl = detail;

    root.appendChild(body);

    // Footer ------------------------------------------------------------------
    const foot = make('footer', 'ep-foot');
    foot.appendChild(make('span', 'ep-hint', 'Arrow keys move · Enter inserts · / searches · Esc clears the selection, then the filters'));
    foot.appendChild(make('span', 'ep-source', 'Atomic weights: CIAAW 2024 · Element data: PubChem'));
    root.appendChild(foot);

    // Screen-reader announcement for inserts ----------------------------------
    const live = make('span', 'ep-sr');
    live.setAttribute('role', 'status');
    live.setAttribute('aria-live', 'polite');
    root.appendChild(live);
    this.liveEl = live;

    this.container.appendChild(root);
  }

  // -------------------------------------------------------------------------
  // Events
  // -------------------------------------------------------------------------

  _bind() {
    const root = this.root;

    this.searchInput.addEventListener('input', () => {
      this.filters.query = this.searchInput.value || '';
      this._applyFilters();
    });
    this.searchInput.addEventListener('keydown', e => {
      if (e.key === 'Enter') {
        e.preventDefault();
        const first = this.getMatches()[0];
        if (first) this.select(first.z, { focus: true, source: 'search' });
        else this._announce('No elements match your search.');
      } else if (e.key === 'Escape') {
        e.preventDefault();
        if (this.filters.query) {
          this.filters.query = '';
          this.searchInput.value = '';
          this._applyFilters();
        } else {
          this.focusGrid();
        }
      }
    });
    this.searchClearBtn.addEventListener('click', () => {
      this.filters.query = '';
      this.searchInput.value = '';
      this._applyFilters();
      this.searchInput.focus();
    });

    for (const [id, chip] of this.chipEls) {
      chip.addEventListener('click', () => {
        this.filters.category = this.filters.category === id ? '' : id;
        this._applyFilters();
      });
    }
    if (this.clearFiltersBtn) {
      this.clearFiltersBtn.addEventListener('click', () => this.clearFilters({ focusSearch: true }));
    }

    this.grid.addEventListener('click', e => {
      const target = e.target;
      const zBtn = target?.closest?.('[data-z]');
      if (zBtn) {
        const z = Number(zBtn.getAttribute('data-z'));
        if (this.options.insertOnActivate === false) this.select(z, { source: 'click' });
        else this.activate(z, { source: 'click' });
        return;
      }
      const phBtn = target?.closest?.('[data-placeholder]');
      if (phBtn) this.openSeries(phBtn.getAttribute('data-placeholder'));
    });

    // A click on empty space in the table lets the selected element go; the
    // controls and the element details keep it.
    this.root.addEventListener('click', e => { this.releaseOnEmptyClick(e.target); });

    // Escape anywhere in the table except the search box (which clears its own
    // text): first it lets the selected element go, then it clears the filters.
    this.root.addEventListener('keydown', e => {
      if (e.key !== 'Escape' || e.defaultPrevented) return;
      if (e.target === this.searchInput) return;
      if (this.selected) {
        e.preventDefault();
        this.clearSelection();
      } else if (hasActiveFilter(this.filters)) {
        e.preventDefault();
        this.clearFilters();
      }
    });

    this.grid.addEventListener('focusin', e => {
      const zBtn = e.target?.closest?.('[data-z]');
      if (zBtn) {
        const z = Number(zBtn.getAttribute('data-z'));
        if (!this.selected || this.selected.z !== z) this.select(z, { source: 'focus' });
      } else {
        const phBtn = e.target?.closest?.('[data-placeholder]');
        if (phBtn) this._setRoving(phBtn);
      }
    });

    this.grid.addEventListener('keydown', e => this._onGridKeydown(e));

    this.detailEl.addEventListener('click', e => {
      const action = e.target?.closest?.('[data-ep-action]')?.getAttribute('data-ep-action');
      if (!action || !this.selected) return;
      if (action === 'insert') this.activate(this.selected.z, { source: 'detail' });
      else if (action === 'copy') this._copySelectedSymbol();
    });
  }

  _onGridKeydown(e) {
    const target = e.target;
    const zBtn = target?.closest?.('[data-z]');
    const phBtn = target?.closest?.('[data-placeholder]');
    if (!zBtn && !phBtn) return;
    const key = e.key;
    const mod = e.ctrlKey || e.metaKey || e.altKey;

    if (key === 'ArrowLeft' || key === 'ArrowRight' || key === 'ArrowUp' || key === 'ArrowDown') {
      e.preventDefault();
      const cur = this._posOf(zBtn || phBtn);
      if (!cur) return;
      const next = this._step(cur, key);
      if (next) this._focusGeometry(next);
      return;
    }
    if (key === 'Home' || key === 'End') {
      e.preventDefault();
      if (e.ctrlKey || e.metaKey) {
        this.select(key === 'Home' ? 1 : 118, { focus: true, source: 'keyboard' });
        return;
      }
      const cur = this._posOf(zBtn || phBtn);
      if (!cur) return;
      const row = buildGridRows().find(r => r.row === cur.row);
      const cells = row ? row.cells.filter(c => c.type !== 'empty') : [];
      if (!cells.length) return;
      const pick = key === 'Home' ? cells[0] : cells[cells.length - 1];
      this._focusGeometry({ row: cur.row, col: pick.col });
      return;
    }
    if (key === 'Enter' || key === ' ') {
      e.preventDefault();
      if (phBtn) this.openSeries(phBtn.getAttribute('data-placeholder'));
      else if (zBtn) {
        const z = Number(zBtn.getAttribute('data-z'));
        if (this.options.insertOnActivate === false) this.select(z, { focus: true, source: 'keyboard' });
        else this.activate(z, { source: 'keyboard' });
      }
      return;
    }
    if (key === '/' && !mod) {
      e.preventDefault();
      this.focusSearch();
      return;
    }
    if (key === 'Escape') return; // handled on the table's root
    if (!mod && typeof key === 'string' && key.length === 1 && /[a-z0-9]/i.test(key)) {
      e.preventDefault();
      this._typeAhead(key);
    }
  }

  _posOf(node) {
    const zAttr = node.getAttribute('data-z');
    if (zAttr) {
      const el = elementByZ(Number(zAttr));
      return el ? { row: el.row, col: el.col, type: 'element', z: el.z } : null;
    }
    const phId = node.getAttribute('data-placeholder');
    const ph = PLACEHOLDERS.find(p => p.id === phId);
    return ph ? { row: ph.row, col: ph.col, type: 'placeholder', id: ph.id } : null;
  }

  _step(cur, key) {
    // The two series placeholders are doors to the rows below them: Down
    // opens the series, and Up from its first element returns to the door.
    if (cur.type === 'placeholder' && key === 'ArrowDown') {
      return { row: cur.row === 6 ? 8 : 9, col: 3 };
    }
    if (cur.type === 'element' && key === 'ArrowUp' && cur.col === 3 && (cur.row === 8 || cur.row === 9)) {
      return { row: cur.row === 8 ? 6 : 7, col: 3 };
    }
    const dr = key === 'ArrowUp' ? -1 : key === 'ArrowDown' ? 1 : 0;
    const dc = key === 'ArrowLeft' ? -1 : key === 'ArrowRight' ? 1 : 0;
    let r = cur.row;
    let c = cur.col;
    for (let i = 0; i < 18; i++) {
      r += dr;
      c += dc;
      if (r < 1 || r > 9 || c < 1 || c > 18) return null;
      if (this.geometry.has(`${r}:${c}`)) return { row: r, col: c };
    }
    return null;
  }

  _focusGeometry({ row, col }) {
    const target = this.geometry.get(`${row}:${col}`);
    if (!target) return;
    if (target.type === 'element') this.select(target.z, { focus: true, source: 'keyboard' });
    else if (target.type === 'placeholder') {
      const rec = this.placeholders.get(target.id);
      if (rec) { this._setRoving(rec.button); rec.button.focus(); }
    }
  }

  _setRoving(btn) {
    if (!btn) return;
    for (const rec of this.cells.values()) rec.button.setAttribute('tabindex', rec.button === btn ? '0' : '-1');
    for (const rec of this.placeholders.values()) rec.button.setAttribute('tabindex', rec.button === btn ? '0' : '-1');
    this._roving = btn;
  }

  _typeAhead(ch) {
    clearTimeout(this._typeTimer);
    this._typeTimer = setTimeout(() => { this._typeBuffer = ''; }, 700);
    const find = buffer => ELEMENTS.filter(el =>
      el.symbol.toLowerCase().startsWith(buffer)
      || el.name.toLowerCase().startsWith(buffer)
      || String(el.z).startsWith(buffer));
    let buf = this._typeBuffer + ch.toLowerCase();
    let matches = find(buf);
    if (!matches.length) {
      // A fresh character that cannot extend the buffer starts a new search.
      buf = ch.toLowerCase();
      matches = find(buf);
    }
    this._typeBuffer = buf;
    if (!matches.length) return;
    const start = this.selected?.z ?? this.activeZ ?? 0;
    const next = matches.find(el => el.z > start) || matches[0];
    this.select(next.z, { focus: true, source: 'keyboard' });
  }

  // -------------------------------------------------------------------------
  // Filters and status
  // -------------------------------------------------------------------------

  _applyFilters() {
    const matches = searchElements(this.filters);
    this._matches = new Set(matches.map(el => el.z));
    const active = hasActiveFilter(this.filters);
    for (const [z, rec] of this.cells) {
      const on = this._matches.has(z);
      rec.cell.setAttribute('data-match', on ? 'true' : 'false');
      rec.button.setAttribute('data-match', on ? 'true' : 'false');
    }
    for (const [id, chip] of this.chipEls) {
      const on = id === '' ? !this.filters.category : this.filters.category === id;
      chip.setAttribute('aria-pressed', on ? 'true' : 'false');
      chip.className = on ? 'ep-chip is-active' : 'ep-chip';
    }
    if (this.clearFiltersBtn) this.clearFiltersBtn.hidden = !active;
    if (this.searchClearBtn) this.searchClearBtn.hidden = !this.filters.query;
    // A group or search that leaves the selected element out lets it go.
    if (this.selected && !this._matches.has(this.selected.z)) this.clearSelection();

    let text;
    if (!active) {
      text = `Showing all ${ELEMENTS.length} elements`;
    } else if (!matches.length) {
      text = 'No elements match the current search and filter.';
    } else {
      const parts = [];
      if (this.filters.query.trim()) parts.push(`matching “${this.filters.query.trim()}”`);
      if (this.filters.category) parts.push(`in ${categoryLabel(this.filters.category)}`);
      if (this.filters.state) parts.push(`with ${this.filters.state} state`);
      if (this.filters.block) parts.push(`in the ${this.filters.block}-block`);
      if (this.filters.period != null) parts.push(`in period ${this.filters.period}`);
      if (this.filters.group != null) parts.push(`in group ${this.filters.group}`);
      text = `${matches.length} of ${ELEMENTS.length} elements ${parts.join(' ')}`;
    }
    if (this.statusEl) {
      this.statusEl.textContent = text;
      this.statusEl.className = active && !matches.length ? 'ep-status is-empty' : 'ep-status';
    }
  }

  // -------------------------------------------------------------------------
  // Detail panel
  // -------------------------------------------------------------------------

  _renderDetail() {
    const host = this.detailEl;
    if (!host) return;
    while (host.firstChild) host.removeChild(host.firstChild);
    const el = this.selected;
    if (!el) {
      const empty = make('div', 'ep-detail-empty');
      empty.appendChild(make('div', 'ep-detail-empty-mark', 'e'));
      empty.appendChild(make('p', 'ep-detail-empty-title', 'No element selected'));
      empty.appendChild(make('p', 'ep-detail-empty-hint', 'Click an element, or move through the table with the arrow keys, to see its properties here.'));
      host.appendChild(empty);
      return;
    }

    const card = make('div', 'ep-detail-card');
    card.setAttribute('data-category', el.category);

    const head = make('div', 'ep-detail-head');
    const badge = make('div', 'ep-detail-badge');
    badge.setAttribute('aria-hidden', 'true');
    badge.appendChild(make('span', 'ep-detail-z', String(el.z)));
    badge.appendChild(make('span', 'ep-detail-symbol', el.symbol));
    head.appendChild(badge);
    const nameWrap = make('div', 'ep-detail-name-wrap');
    const name = make('h4', 'ep-detail-name', el.name);
    nameWrap.appendChild(name);
    const meta = make('p', 'ep-detail-meta');
    const catChip = make('span', 'ep-detail-category', categoryLabel(el.category));
    meta.appendChild(catChip);
    meta.appendChild(make('span', 'ep-detail-meta-sep', '·'));
    meta.appendChild(make('span', null, `Period ${el.period}`));
    meta.appendChild(make('span', 'ep-detail-meta-sep', '·'));
    meta.appendChild(make('span', null, el.group != null ? `Group ${el.group}` : 'f-block series'));
    nameWrap.appendChild(meta);
    head.appendChild(nameWrap);
    card.appendChild(head);

    const dl = make('dl', 'ep-detail-grid');
    const addRow = (label, value, opts = {}) => {
      const row = make('div', 'ep-detail-row');
      const dt = make('dt', null, label);
      const dd = make('dd');
      if (value && typeof value === 'object' && value.nodeType) dd.appendChild(value);
      else dd.textContent = value == null ? '—' : String(value);
      if (opts.note) {
        dd.appendChild(document.createTextNode(' '));
        dd.appendChild(make('span', 'ep-note', opts.note));
      }
      if (opts.title) row.setAttribute('title', opts.title);
      row.appendChild(dt);
      row.appendChild(dd);
      dl.appendChild(row);
    };

    addRow('Atomic weight', formatAtomicWeight(el), el.massNumberOnly
      ? { note: 'longest-lived isotope', title: 'No standard atomic weight; the mass number of the longest-lived known isotope is shown in brackets.' }
      : { note: formatWeightUncertainty(el) });
    addRow('Group', formatGroup(el), el.group == null
      ? { note: 'f-block', title: 'The 18-column layout shows the lanthanides and actinides in two separate rows rather than assigning a group number.' }
      : {});
    addRow('Period', formatPeriod(el));
    addRow('Block', formatBlock(el));
    addRow('Category', categoryLabel(el.category));
    addRow('Electron configuration', configurationFragment(el));
    addRow('Electronegativity', formatElectronegativity(el), el.electronegativity != null ? { note: 'Pauling' } : {});
    addRow('Oxidation states', formatOxidationStates(el));
    addRow('State at 25 °C', formatState(el));
    addRow('Melting point', formatTemperature(el.meltingPoint));
    addRow('Boiling point', formatTemperature(el.boilingPoint));
    addRow('Density', formatDensity(el));
    addRow('Discovered', formatDiscovered(el));
    card.appendChild(dl);

    const actions = make('div', 'ep-detail-actions');
    const insertLabel = typeof this.options.insertLabel === 'function'
      ? this.options.insertLabel(el)
      : `Insert ${el.symbol}`;
    const insertBtn = makeButton('ep-btn ep-btn-primary', insertLabel);
    insertBtn.setAttribute('data-ep-action', 'insert');
    insertBtn.setAttribute('aria-label', `Insert ${el.name} (${el.symbol}) symbol`);
    actions.appendChild(insertBtn);
    const copyBtn = makeButton('ep-btn', 'Copy symbol');
    copyBtn.setAttribute('data-ep-action', 'copy');
    actions.appendChild(copyBtn);
    card.appendChild(actions);
    this.copyBtn = copyBtn;

    host.appendChild(card);
  }

  // -------------------------------------------------------------------------
  // Insertion feedback and clipboard
  // -------------------------------------------------------------------------

  _flash(z) {
    const rec = this.cells.get(z);
    if (!rec) return;
    clearTimeout(this._flashTimers.get(z));
    rec.button.className = this.selected?.z === z ? 'ep-el is-selected is-inserted' : 'ep-el is-inserted';
    this._flashTimers.set(z, setTimeout(() => {
      const rec = this.cells.get(z);
      if (rec) rec.button.className = this.selected?.z === z ? 'ep-el is-selected' : 'ep-el';
      this._flashTimers.delete(z);
    }, 650));
  }

  async _copySelectedSymbol() {
    const el = this.selected;
    if (!el) return false;
    let ok = false;
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(el.symbol);
        ok = true;
      }
    } catch { ok = false; }
    if (!ok && typeof document !== 'undefined' && document.body) {
      try {
        const ta = document.createElement('textarea');
        ta.value = el.symbol;
        ta.setAttribute('readonly', '');
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        if (typeof ta.select === 'function') ta.select();
        ok = typeof document.execCommand === 'function' && document.execCommand('copy');
        document.body.removeChild(ta);
      } catch { ok = false; }
    }
    if (this.copyBtn) {
      clearTimeout(this._copyTimer);
      const original = 'Copy symbol';
      this.copyBtn.textContent = ok ? 'Copied' : 'Copy failed';
      this._copyTimer = setTimeout(() => {
        if (this.copyBtn) this.copyBtn.textContent = original;
      }, 1400);
    }
    this._announce(ok ? `Copied ${el.symbol}` : 'Copy failed — select the symbol and copy it manually');
    this._dispatch('element-picker:copy', { element: el, z: el.z, symbol: el.symbol, copied: ok });
    return ok;
  }

  _announce(message) {
    if (this.liveEl) this.liveEl.textContent = message;
  }

  _emitSelect(el, source) {
    const detail = { element: el, z: el.z, symbol: el.symbol, name: el.name, source };
    if (typeof this.options.onSelect === 'function') this.options.onSelect(el, detail);
    this._dispatch('element-picker:select', detail);
  }

  _dispatch(type, detail) {
    if (!this.root || typeof CustomEvent !== 'function' || typeof this.root.dispatchEvent !== 'function') return;
    this.root.dispatchEvent(new CustomEvent(type, { detail, bubbles: true }));
  }
}

/** Smallest size, in px, a long element name is set at to fit its cell. */
export const NAME_MIN_PX = 5;

/**
 * Fit each shown element name in its cell. A name that is wider than its cell
 * is set a little smaller, on one line, instead of being cut off with "…";
 * only if it still does not fit at NAME_MIN_PX does it wrap onto a second line.
 * Hidden names (narrow and compact layouts) are left alone.
 * @param {ParentNode} root the grid (or any element holding .ep-name spans)
 * @returns {{fitted: number, wrapped: number}}
 */
export function fitElementNames(root) {
  let fitted = 0, wrapped = 0;
  for (const name of root.querySelectorAll('.ep-name')) {
    name.style.fontSize = '';
    name.classList.remove('ep-name-wrap');
    const have = name.clientWidth;
    if (!have || name.scrollWidth <= have) continue;
    const view = name.ownerDocument?.defaultView;
    const base = parseFloat(view?.getComputedStyle?.(name).fontSize) || 7;
    let size = Math.max(NAME_MIN_PX, Math.floor((base * have / name.scrollWidth) * 10) / 10);
    name.style.fontSize = `${size}px`;
    while (name.scrollWidth > name.clientWidth && size > NAME_MIN_PX) {
      size = Math.max(NAME_MIN_PX, Math.round((size - 0.2) * 10) / 10);
      name.style.fontSize = `${size}px`;
    }
    fitted++;
    if (name.scrollWidth > name.clientWidth) { name.classList.add('ep-name-wrap'); wrapped++; }
  }
  return { fitted, wrapped };
}

/** Create and mount a periodic table. */
export function createElementPicker(container, options = {}) {
  return new ElementPicker(container, options);
}

export default { ElementPicker, createElementPicker };
