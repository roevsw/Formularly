/**
 * Formularly — Insert Symbol dialog.
 *
 * Browses the symbol table by font, style or description, shows the selected
 * character's Unicode code, font position, keystroke and current shortcut,
 * assigns or removes a shortcut in the dialog, and inserts symbols without
 * closing so several can be inserted in a row.  Shortcuts assigned here are
 * kept across sessions and registered in the shared shortcut registry.
 */
import {
  parseCombo, formatCombo, comboFromEvent, storageCombo, detectPlatform,
} from '../core/keyboard.js';
import { browserLocalStorage } from '../core/web-storage.js';
import { DEFAULT_EQP } from '../core/preferences.js';
import { orderSymbols } from '../core/symbol-palette.js';
import { FALLBACK_FONTS } from './installed-fonts.js';

export const SYMBOL_SHORTCUT_STORAGE_KEY = 'eqe.symbolShortcuts';
export const INSERT_SYMBOL_VIEW_STORAGE_KEY = 'eqe.insertSymbol';
export const SYMBOL_PAGE_SIZE = 128;

/** Font family that carries each Unicode block of the symbol table. */
export const SYMBOL_BLOCK_FONTS = Object.freeze({
  'Greek and Coptic': 'STIX Two Math',
  'Letterlike Symbols': 'STIX Two Math',
  'Number Forms': 'STIX Two Math',
  'Arrows': 'STIX Two Math',
  'Mathematical Operators': 'STIX Two Math',
  'Miscellaneous Technical': 'STIX Two Math',
  'Supplemental Arrows-A': 'STIX Two Math',
  'Supplemental Arrows-B': 'STIX Two Math',
  'Miscellaneous Mathematical Symbols-A': 'STIX Two Math',
  'Miscellaneous Mathematical Symbols-B': 'STIX Two Math',
  'Supplemental Mathematical Operators': 'STIX Two Math',
  'Mathematical Alphanumeric Symbols': 'STIX Two Math',
  'Superscripts and Subscripts': 'STIX Two Math',
  'General Punctuation': 'STIX Two Text',
  'Curated': 'STIX Two Text',
  'Miscellaneous Symbols': 'DejaVu Sans',
  'Miscellaneous Symbols and Arrows': 'DejaVu Sans',
  'Dingbats': 'DejaVu Sans',
  'Geometric Shapes': 'DejaVu Sans',
  'Enclosed Alphanumerics': 'DejaVu Sans',
});

const MODIFIER_KEYS = new Set(['Shift', 'Control', 'Ctrl', 'Alt', 'AltGraph', 'Meta', 'OS', 'Super', 'Hyper']);
const SPACE_DISPLAY = '\u2423';

function h(doc, tag, attrs = {}, children = []) {
  const el = doc.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value == null || value === false) continue;
    if (key === 'class') el.className = value;
    else if (key === 'text') el.textContent = value;
    else if (key === 'hidden' || key === 'disabled' || key === 'readonly') { if (value) el.setAttribute(key, ''); }
    else el.setAttribute(key, value === true ? '' : String(value));
  }
  for (const child of Array.isArray(children) ? children : [children]) {
    if (child == null || child === false) continue;
    el.appendChild(typeof child === 'string' ? doc.createTextNode(child) : child);
  }
  return el;
}

function clearElement(el) {
  while (el.firstChild) el.removeChild(el.firstChild);
}

function parseCodePoint(value) {
  const match = /^(?:U\+|0x)?([0-9a-f]{1,6})$/i.exec(String(value ?? '').trim());
  return match ? parseInt(match[1], 16) : NaN;
}

/** Numeric Unicode code point of a symbol table entry. */
export function symbolCodePointNumber(symbol) {
  if (symbol && typeof symbol === 'object') {
    if (typeof symbol.char === 'string' && symbol.char.length) {
      const cp = symbol.char.codePointAt(0);
      if (Number.isFinite(cp)) return cp;
    }
    const parsed = parseCodePoint(symbol.codePoint);
    if (Number.isFinite(parsed)) return parsed;
  }
  if (typeof symbol === 'number' && Number.isFinite(symbol)) return symbol;
  if (typeof symbol === 'string' && symbol.length) {
    const cp = symbol.codePointAt(0);
    if (Number.isFinite(cp)) return cp;
    const parsed = parseCodePoint(symbol);
    if (Number.isFinite(parsed)) return parsed;
  }
  return NaN;
}

function hexCode(symbol, upper = true) {
  const cp = symbolCodePointNumber(symbol);
  if (!Number.isFinite(cp)) return '';
  const text = cp.toString(16).padStart(4, '0');
  return upper ? text.toUpperCase() : text;
}

/** Unicode value shown in the dialog, such as `U+0020 · 0x0020`. */
export function symbolUnicodeText(symbol) {
  const hex = hexCode(symbol, true);
  if (!hex) return '';
  return `U+${hex} · 0x${hex.toLowerCase()}`;
}

/** Position inside the font, such as `0x20`. */
export function symbolPositionText(symbol) {
  const cp = symbolCodePointNumber(symbol);
  if (!Number.isFinite(cp)) return '';
  return `0x${cp.toString(16)}`;
}

/** Font family that displays the symbol in Font view. */
export function symbolFont(symbol) {
  if (symbol && typeof symbol === 'object' && symbol.font) return String(symbol.font);
  const block = symbol && typeof symbol === 'object' ? symbol.block : '';
  return SYMBOL_BLOCK_FONTS[block] || 'STIX Two Math';
}

/** Description of the symbol, used for details and description search. */
export function symbolDescription(symbol) {
  if (!symbol || typeof symbol !== 'object') return '';
  return String(symbol.description || symbol.name || '').trim();
}

/** Key that types the character directly, when one exists. */
export function symbolKeystroke(symbol) {
  const ch = symbol && typeof symbol === 'object' ? symbol.char : '';
  if (ch === ' ' || ch === '\u00a0') return 'Space';
  if (typeof ch === 'string' && [...ch].length === 1) {
    const cp = ch.codePointAt(0);
    if (cp >= 0x21 && cp <= 0x7e) return ch;
  }
  return '';
}

/** Font list for Font view: installed fonts that carry characters in the table. */
export function symbolFonts(symbols) {
  const present = new Set((symbols || []).map(symbolFont));
  const ordered = [];
  for (const font of FALLBACK_FONTS) if (present.has(font) && !ordered.includes(font)) ordered.push(font);
  for (const font of present) if (!ordered.includes(font)) ordered.push(font);
  return ordered;
}

/** Style names and the font family each style uses. */
export function symbolStyleFonts(styles = DEFAULT_EQP.styles) {
  return Object.entries(styles || {}).map(([name, spec]) => ({
    name,
    font: String(spec || '').split(',')[0].trim(),
  }));
}

/**
 * Description search matching: every word or quoted phrase must appear, a
 * leading minus excludes a word, matching is case-insensitive and inside
 * words.
 */
export function matchesDescription(text, query) {
  const haystack = String(text ?? '').toLowerCase();
  const tokens = String(query ?? '').match(/-?"[^"]*"|\S+/g) || [];
  for (const raw of tokens) {
    let token = raw;
    let negate = false;
    if (token.startsWith('-')) { negate = true; token = token.slice(1); }
    if (token.startsWith('"') && token.endsWith('"') && token.length >= 2) token = token.slice(1, -1);
    token = token.trim().toLowerCase();
    if (!token) continue;
    const found = haystack.includes(token);
    if (negate ? found : !found) return false;
  }
  return true;
}

/** Stable shortcut registry id for a symbol, such as `symbol.u03B1`. */
export function symbolShortcutId(symbol) {
  const hex = hexCode(symbol, true);
  return hex ? `symbol.u${hex}` : '';
}

function normalizeCombos(input, platform) {
  const list = Array.isArray(input) ? input : String(input ?? '').split(',');
  const out = [];
  for (const item of list) {
    const text = String(item ?? '').trim();
    if (!text) continue;
    try {
      const normalized = storageCombo(parseCombo(text, platform), platform);
      if (!out.includes(normalized)) out.push(normalized);
    } catch { /* ignore an incomplete or invalid combination */ }
  }
  return out;
}

function formatStored(combos, platform) {
  return combos.map(combo => {
    try { return formatCombo(parseCombo(combo, platform), platform); }
    catch { return String(combo); }
  });
}

/**
 * Persistent symbol shortcuts, stored apart from the command overrides so a
 * symbol can be bound without inventing a default key.
 */
export class SymbolShortcutStore {
  constructor({ storage = browserLocalStorage(), storageKey = SYMBOL_SHORTCUT_STORAGE_KEY } = {}) {
    this.storage = storage;
    this.storageKey = storageKey;
    this._map = new Map();
    this._load();
  }

  _load() {
    let raw = null;
    try { raw = this.storage && typeof this.storage.getItem === 'function' ? this.storage.getItem(this.storageKey) : null; }
    catch { raw = null; }
    if (!raw) return;
    let data = raw;
    if (typeof raw === 'string') {
      try { data = JSON.parse(raw); } catch { return; }
    }
    const shortcuts = data && typeof data === 'object' && data.shortcuts && typeof data.shortcuts === 'object'
      ? data.shortcuts : (data && typeof data === 'object' ? data : {});
    for (const [id, value] of Object.entries(shortcuts)) {
      const combos = (Array.isArray(value) ? value : [value]).map(item => String(item ?? '').trim()).filter(Boolean);
      if (id && combos.length) this._map.set(id, combos.slice(0, 2));
    }
  }

  _save() {
    if (!this.storage || typeof this.storage.setItem !== 'function') return false;
    try {
      this.storage.setItem(this.storageKey, JSON.stringify({ version: 1, shortcuts: Object.fromEntries(this._map) }));
      return true;
    } catch { return false; }
  }

  get(id) { return [...(this._map.get(id) || [])]; }
  has(id) { return this._map.has(id); }
  entries() { return [...this._map.entries()].map(([id, combos]) => ({ id, combos: [...combos] })); }

  set(id, combos) {
    const list = (Array.isArray(combos) ? combos : [combos]).map(item => String(item ?? '').trim()).filter(Boolean);
    if (!id) return false;
    if (list.length) this._map.set(id, list.slice(0, 2));
    else this._map.delete(id);
    this._save();
    return true;
  }

  remove(id) {
    const had = this._map.delete(id);
    if (had) this._save();
    return had;
  }
}

/** Register one symbol's shortcut in the shared shortcut registry. */
export function registerSymbolShortcut(registry, symbol, combos, onInsert, options = {}) {
  if (!registry || !symbol) return false;
  const id = symbolShortcutId(symbol);
  if (!id) return false;
  try { registry.unregister(id); } catch { /* no old binding */ }
  const list = (Array.isArray(combos) ? combos : [combos]).filter(Boolean);
  if (!list.length || typeof onInsert !== 'function') return false;
  const name = symbolDescription(symbol) || symbol.char;
  registry.register(list, event => { onInsert(symbol, { source: 'shortcut', event }); return true; }, {
    id,
    label: `Insert ${symbol.char}`,
    description: `Insert the ${name} symbol at the caret.`,
    group: 'Symbols',
    scope: options.scope || 'editor',
    order: 9000,
  });
  return true;
}

/** Restore every stored symbol shortcut into the shortcut registry. */
export function installSymbolShortcuts({ registry, store, symbols, onInsert, scope = 'editor' } = {}) {
  if (!registry || !store) return 0;
  const byId = new Map();
  for (const symbol of symbols || []) {
    const id = symbolShortcutId(symbol);
    if (id) byId.set(id, symbol);
  }
  let count = 0;
  for (const entry of store.entries()) {
    const symbol = byId.get(entry.id);
    if (!symbol) continue;
    if (registerSymbolShortcut(registry, symbol, entry.combos, onInsert, { scope })) count += 1;
  }
  return count;
}

function loadDialogPrefs(storage) {
  let saved = {};
  try {
    const raw = storage && typeof storage.getItem === 'function' ? storage.getItem(INSERT_SYMBOL_VIEW_STORAGE_KEY) : null;
    if (raw) saved = JSON.parse(raw) || {};
  } catch { saved = {}; }
  return saved && typeof saved === 'object' ? saved : {};
}

function saveDialogPrefs(storage, prefs) {
  try {
    if (storage && typeof storage.setItem === 'function') {
      storage.setItem(INSERT_SYMBOL_VIEW_STORAGE_KEY, JSON.stringify(prefs));
    }
  } catch { /* storage unavailable */ }
}

function derivedBlocks(symbols) {
  const byName = new Map();
  for (const symbol of symbols || []) {
    const name = symbol.block || 'Other';
    const cp = symbolCodePointNumber(symbol);
    if (!Number.isFinite(cp)) continue;
    const entry = byName.get(name) || { name, start: cp, end: cp, tag: '' };
    entry.start = Math.min(entry.start, cp);
    entry.end = Math.max(entry.end, cp);
    byName.set(name, entry);
  }
  return [...byName.values()].map(block => ({
    ...block,
    start: `U+${block.start.toString(16).toUpperCase().padStart(4, '0')}`,
    end: `U+${block.end.toString(16).toUpperCase().padStart(4, '0')}`,
  }));
}

/**
 * Mount the Insert Symbol dialog into `host`.
 *
 * The host is filled with the view controls, the pageable symbol grid, the
 * selected character's details and the shortcut editor.  Insert passes the
 * chosen symbol to `options.onInsert` and leaves the dialog open; Close calls
 * `options.onClose`.
 */
export function mountInsertSymbolDialog(host, options = {}) {
  if (!host) throw new TypeError('mountInsertSymbolDialog needs a host element.');
  const doc = options.document || host.ownerDocument || globalThis.document;
  if (!doc) throw new Error('mountInsertSymbolDialog requires a document.');
  const symbols = Array.isArray(options.symbols) ? options.symbols : [];
  const platform = options.platform || detectPlatform();
  const storage = options.storage !== undefined ? options.storage : browserLocalStorage();
  const registry = options.registry || null;
  const shortcutStore = options.shortcutStore || new SymbolShortcutStore({ storage });
  const onInsert = typeof options.onInsert === 'function' ? options.onInsert : () => {};
  const onClose = typeof options.onClose === 'function' ? options.onClose : () => {};
  const onAnnounce = typeof options.onAnnounce === 'function' ? options.onAnnounce : null;
  const blocks = Array.isArray(options.blocks) && options.blocks.length ? options.blocks : derivedBlocks(symbols);
  const styleFonts = symbolStyleFonts(options.styles || DEFAULT_EQP.styles);
  const styleNames = styleFonts.map(entry => entry.name);
  const fonts = symbolFonts(symbols);
  const prefs = loadDialogPrefs(storage);

  const state = {
    view: ['font', 'style', 'description'].includes(prefs.view) ? prefs.view : 'font',
    font: fonts.includes(prefs.font) ? prefs.font : (fonts[0] || 'STIX Two Math'),
    style: styleNames.includes(prefs.style) ? prefs.style : (styleNames.includes('Variable') ? 'Variable' : (styleNames[0] || 'Variable')),
    bold: !!prefs.bold,
    italic: !!prefs.italic,
    range: ['all', 'font', 'unicode'].includes(prefs.range) ? prefs.range : 'all',
    rangeBlock: typeof prefs.rangeBlock === 'string' ? prefs.rangeBlock : '',
    showAllRanges: !!prefs.showAllRanges,
    description: typeof prefs.description === 'string' ? prefs.description : '',
    showOneOfEach: !!prefs.showOneOfEach,
    page: 0,
    selected: null,
    pending: [],
    awaitingSecond: false,
    status: '',
  };

  const wholeFontCache = new Map();
  const allBlocks = blocks.map(block => block.name);

  function currentPrefs() {
    return {
      view: state.view, font: state.font, style: state.style,
      bold: state.bold, italic: state.italic,
      range: state.range, rangeBlock: state.rangeBlock,
      showAllRanges: state.showAllRanges, description: state.description,
      showOneOfEach: state.showOneOfEach,
    };
  }
  function persist() { saveDialogPrefs(storage, currentPrefs()); }

  function currentFontFamily() {
    if (state.view === 'style') {
      const entry = styleFonts.find(item => item.name === state.style);
      return entry ? entry.font : '';
    }
    return state.font;
  }

  function wholeFontSymbols(family) {
    if (wholeFontCache.has(family)) return wholeFontCache.get(family);
    const knownByChar = new Map(symbols.map(symbol => [symbol.char, symbol]));
    const out = [];
    for (const block of blocks) {
      if ((SYMBOL_BLOCK_FONTS[block.name] || 'STIX Two Math') !== family) continue;
      const start = parseCodePoint(block.start);
      const end = parseCodePoint(block.end);
      if (!Number.isFinite(start) || !Number.isFinite(end)) continue;
      for (let cp = start; cp <= end; cp += 1) {
        const ch = String.fromCodePoint(cp);
        const known = knownByChar.get(ch);
        if (known) { out.push(known); continue; }
        const hex = cp.toString(16).toUpperCase().padStart(4, '0');
        out.push({
          char: ch, codePoint: `U+${hex}`, name: '', block: block.name, category: '',
          latex: [], tags: [], description: '', font: family, synthetic: true,
        });
      }
    }
    wholeFontCache.set(family, out);
    return out;
  }

  function visibleSymbols() {
    if (state.view === 'description') {
      const matched = symbols.filter(symbol => matchesDescription(
        `${symbol.description || ''} ${symbol.name || ''}`, state.description));
      const ordered = orderSymbols(matched);
      if (!state.showOneOfEach) return ordered;
      const seen = new Set();
      const out = [];
      for (const symbol of ordered) {
        const key = String(symbol.description || symbol.name || symbol.char).trim().toLowerCase();
        if (seen.has(key)) continue;
        seen.add(key);
        out.push(symbol);
      }
      return out;
    }
    const family = currentFontFamily();
    let base = state.range === 'font'
      ? wholeFontSymbols(family)
      : symbols.filter(symbol => symbolFont(symbol) === family);
    if (state.range === 'unicode' && state.rangeBlock) base = base.filter(symbol => symbol.block === state.rangeBlock);
    return orderSymbols(base);
  }

  function rangeBlockChoices(family) {
    if (state.showAllRanges) return allBlocks.slice();
    return allBlocks.filter(name => (SYMBOL_BLOCK_FONTS[name] || 'STIX Two Math') === family);
  }

  function shortcutDisplayCombos(symbol) {
    if (!symbol) return [];
    const id = symbolShortcutId(symbol);
    if (!id) return [];
    if (registry && typeof registry.has === 'function' && registry.has(id)) {
      const entry = registry.get(id);
      return entry ? entry.combos.map(combo => formatCombo(combo.parsed, platform)) : [];
    }
    return formatStored(shortcutStore.get(id), platform);
  }

  function shortcutStorageCombos(symbol) {
    if (!symbol) return [];
    const id = symbolShortcutId(symbol);
    if (!id) return [];
    if (registry && typeof registry.has === 'function' && registry.has(id)) {
      const entry = registry.get(id);
      return entry ? entry.combos.map(combo => storageCombo(combo.parsed, platform)) : [];
    }
    return shortcutStore.get(id);
  }

  // ---------------------------------------------------------------------------
  // Controls
  // ---------------------------------------------------------------------------
  const viewSelect = h(doc, 'select', { id: 'insert-symbol-view', class: 'select', 'data-symbol-view': '' }, [
    h(doc, 'option', { value: 'font', text: 'Font' }),
    h(doc, 'option', { value: 'style', text: 'Style' }),
    h(doc, 'option', { value: 'description', text: 'Description' }),
  ]);
  viewSelect.value = state.view;

  const fontSelect = h(doc, 'select', { id: 'insert-symbol-font', class: 'select', 'data-symbol-font': '' });
  for (const font of fonts) fontSelect.appendChild(h(doc, 'option', { value: font, text: font }));
  if (!fonts.length) fontSelect.appendChild(h(doc, 'option', { value: '', text: 'No fonts' }));
  fontSelect.value = state.font;

  const styleSelect = h(doc, 'select', { id: 'insert-symbol-style', class: 'select', 'data-symbol-style': '' });
  for (const name of styleNames) styleSelect.appendChild(h(doc, 'option', { value: name, text: name }));
  styleSelect.value = state.style;

  const boldBox = h(doc, 'input', { type: 'checkbox', id: 'insert-symbol-bold', 'data-symbol-bold': '' });
  boldBox.checked = state.bold;
  const italicBox = h(doc, 'input', { type: 'checkbox', id: 'insert-symbol-italic', 'data-symbol-italic': '' });
  italicBox.checked = state.italic;

  const rangeSelect = h(doc, 'select', { id: 'insert-symbol-range', class: 'select', 'data-symbol-range': '' }, [
    h(doc, 'option', { value: 'all', text: 'All known characters' }),
    h(doc, 'option', { value: 'font', text: 'Entire font' }),
    h(doc, 'option', { value: 'unicode', text: 'Unicode ranges' }),
  ]);
  rangeSelect.value = state.range;

  const rangeBlockSelect = h(doc, 'select', { id: 'insert-symbol-range-block', class: 'select', 'data-symbol-range-block': '', 'aria-label': 'Unicode block' });
  const showAllRangesBox = h(doc, 'input', { type: 'checkbox', id: 'insert-symbol-show-all-ranges', 'data-symbol-show-all-ranges': '' });
  showAllRangesBox.checked = state.showAllRanges;

  const descriptionInput = h(doc, 'input', {
    id: 'insert-symbol-description', type: 'text', class: 'field-input', 'data-symbol-description': '',
    placeholder: 'Search words', autocomplete: 'off', spellcheck: 'false',
  });
  descriptionInput.value = state.description;
  const newSearchBtn = h(doc, 'button', { type: 'button', class: 'small-btn', 'data-symbol-action': 'new-search', text: 'New search' });
  const showOneBox = h(doc, 'input', { type: 'checkbox', id: 'insert-symbol-show-one', 'data-symbol-show-one': '' });
  showOneBox.checked = state.showOneOfEach;

  const fontField = h(doc, 'span', { class: 'symbol-dialog-field', 'data-symbol-font-field': '' }, [
    h(doc, 'label', { class: 'field-label', for: 'insert-symbol-font', text: 'Font' }),
    fontSelect,
  ]);
  const styleField = h(doc, 'span', { class: 'symbol-dialog-field', 'data-symbol-style-field': '' }, [
    h(doc, 'label', { class: 'field-label', for: 'insert-symbol-style', text: 'Style' }),
    styleSelect,
  ]);
  const faceField = h(doc, 'span', { class: 'symbol-dialog-checks', 'data-symbol-face-field': '' }, [
    h(doc, 'label', { class: 'symbol-dialog-check', for: 'insert-symbol-bold' }, [boldBox, ' Bold']),
    h(doc, 'label', { class: 'symbol-dialog-check', for: 'insert-symbol-italic' }, [italicBox, ' Italic']),
  ]);
  const rangeField = h(doc, 'span', { class: 'symbol-dialog-field', 'data-symbol-range-field': '' }, [
    h(doc, 'label', { class: 'field-label', for: 'insert-symbol-range', text: 'Range' }),
    rangeSelect,
    rangeBlockSelect,
    h(doc, 'label', { class: 'symbol-dialog-check', for: 'insert-symbol-show-all-ranges' }, [showAllRangesBox, ' Show all ranges']),
  ]);
  const descriptionField = h(doc, 'span', { class: 'symbol-dialog-field', 'data-symbol-description-field': '' }, [
    h(doc, 'label', { class: 'field-label', for: 'insert-symbol-description', text: 'Description contains' }),
    descriptionInput,
    newSearchBtn,
    h(doc, 'label', { class: 'symbol-dialog-check', for: 'insert-symbol-show-one' }, [showOneBox, ' Show one of each']),
  ]);

  const tools = h(doc, 'div', { class: 'symbol-dialog-tools' }, [
    h(doc, 'span', { class: 'symbol-dialog-field' }, [
      h(doc, 'label', { class: 'field-label', for: 'insert-symbol-view', text: 'View by' }),
      viewSelect,
    ]),
    fontField, styleField, faceField, rangeField, descriptionField,
  ]);

  const countEl = h(doc, 'div', { class: 'muted symbol-dialog-count', 'data-symbol-count': '' });
  const grid = h(doc, 'div', { id: 'insert-symbol-grid', class: 'insert-symbol-grid', role: 'listbox', 'aria-label': 'Symbols', 'data-symbol-grid': '' });

  const prevPageBtn = h(doc, 'button', { type: 'button', class: 'small-btn', 'data-symbol-action': 'prev-page', text: 'Previous' });
  const nextPageBtn = h(doc, 'button', { type: 'button', class: 'small-btn', 'data-symbol-action': 'next-page', text: 'Next' });
  const pageEl = h(doc, 'span', { class: 'muted', 'data-symbol-page': '' });
  const pager = h(doc, 'div', { class: 'symbol-dialog-pager' }, [prevPageBtn, pageEl, nextPageBtn]);

  const fontLine = h(doc, 'span', { 'data-symbol-font-line': '' });
  const encodingLine = h(doc, 'span', { 'data-symbol-encoding-line': '' });
  const descriptionLine = h(doc, 'span', { 'data-symbol-description-line': '' });
  const unicodeEl = h(doc, 'span', { class: 'symbol-detail-value', 'data-symbol-unicode': '' });
  const positionEl = h(doc, 'span', { class: 'symbol-detail-value', 'data-symbol-position': '' });
  const keystrokeEl = h(doc, 'span', { class: 'symbol-detail-value', 'data-symbol-keystroke': '' });
  const details = h(doc, 'div', { class: 'symbol-details', 'data-symbol-details': '' }, [
    h(doc, 'div', { class: 'symbol-detail-lines' }, [fontLine, ' ', encodingLine, ' ', descriptionLine]),
    h(doc, 'div', { class: 'symbol-detail-row' }, [
      h(doc, 'span', { class: 'field-label', text: 'Unicode' }), ': ', unicodeEl, ' ',
      h(doc, 'span', { class: 'field-label', text: 'Font position' }), ': ', positionEl, ' ',
      h(doc, 'span', { class: 'field-label', text: 'Keystroke' }), ': ', keystrokeEl,
    ]),
  ]);

  const shortcutInput = h(doc, 'input', {
    id: 'insert-symbol-new-shortcut', type: 'text', class: 'field-input', 'data-symbol-new-shortcut': '',
    readonly: true, placeholder: 'Press the key combination…', autocomplete: 'off', spellcheck: 'false',
  });
  const currentKeysList = h(doc, 'ul', { class: 'symbol-current-keys', 'data-symbol-current-keys': '' });
  const assignBtn = h(doc, 'button', { type: 'button', class: 'small-btn', 'data-symbol-action': 'assign', text: 'Assign' });
  const removeBtn = h(doc, 'button', { type: 'button', class: 'small-btn', 'data-symbol-action': 'remove', text: 'Remove' });
  const assignedToEl = h(doc, 'span', { class: 'muted', 'data-symbol-assigned-to': '' });
  const statusEl = h(doc, 'span', { class: 'symbol-dialog-status', role: 'status', 'aria-live': 'polite', 'data-symbol-status': '' });
  const shortcutEditor = h(doc, 'div', { class: 'symbol-shortcut-editor' }, [
    h(doc, 'span', { class: 'symbol-dialog-field' }, [
      h(doc, 'label', { class: 'field-label', for: 'insert-symbol-new-shortcut', text: 'Enter new shortcut key(s)' }),
      shortcutInput,
    ]),
    h(doc, 'span', { class: 'symbol-dialog-field' }, [
      h(doc, 'span', { class: 'field-label', text: 'Current keys' }), currentKeysList,
    ]),
    assignBtn, removeBtn, assignedToEl, statusEl,
  ]);

  const insertBtn = h(doc, 'button', { type: 'button', class: 'btn primary', 'data-symbol-action': 'insert', text: 'Insert' });
  const closeBtn = h(doc, 'button', { type: 'button', class: 'btn secondary', 'data-symbol-action': 'close', text: 'Close' });
  const footer = h(doc, 'div', { class: 'symbol-dialog-footer' }, [insertBtn, closeBtn]);

  const root = h(doc, 'div', { class: 'symbol-dialog', 'data-insert-symbol-dialog': '' }, [
    tools, countEl, grid, pager, details, shortcutEditor, footer,
  ]);
  clearElement(host);
  host.appendChild(root);

  // ---------------------------------------------------------------------------
  // Rendering
  // ---------------------------------------------------------------------------
  let pageItems = [];

  function setStatus(message, kind = 'info') {
    state.status = String(message || '');
    statusEl.textContent = state.status;
    statusEl.className = `symbol-dialog-status${kind === 'error' ? ' is-error' : kind === 'success' ? ' is-success' : ''}`;
    if (onAnnounce && state.status) {
      try { onAnnounce(state.status, kind); } catch { /* announcements must not break the dialog */ }
    }
  }

  function updateControlVisibility() {
    const isDescription = state.view === 'description';
    fontField.hidden = state.view !== 'font';
    styleField.hidden = state.view !== 'style';
    faceField.hidden = isDescription;
    rangeField.hidden = isDescription;
    descriptionField.hidden = !isDescription;
    rangeSelect.value = state.range;
    rangeBlockSelect.hidden = state.range !== 'unicode';
    if (!isDescription) {
      const family = currentFontFamily();
      const choices = rangeBlockChoices(family);
      clearElement(rangeBlockSelect);
      for (const name of choices) rangeBlockSelect.appendChild(h(doc, 'option', { value: name, text: name }));
      if (!choices.includes(state.rangeBlock)) state.rangeBlock = choices[0] || '';
      rangeBlockSelect.value = state.rangeBlock;
    }
  }

  function updateDetails() {
    const symbol = state.selected;
    if (!symbol) {
      fontLine.textContent = 'Font: —';
      encodingLine.textContent = 'Encoding: —';
      descriptionLine.textContent = 'Description: —';
      unicodeEl.textContent = '';
      positionEl.textContent = '';
      keystrokeEl.textContent = '';
      clearElement(currentKeysList);
      return;
    }
    fontLine.textContent = `Font: ${symbolFont(symbol)}`;
    encodingLine.textContent = 'Encoding: Unicode';
    descriptionLine.textContent = `Description: ${symbolDescription(symbol) || '—'}`;
    unicodeEl.textContent = symbolUnicodeText(symbol);
    positionEl.textContent = symbolPositionText(symbol);
    keystrokeEl.textContent = symbolKeystroke(symbol);
    clearElement(currentKeysList);
    for (const combo of shortcutDisplayCombos(symbol)) {
      currentKeysList.appendChild(h(doc, 'li', { 'data-symbol-current-key': combo, text: combo }));
    }
    assignedToEl.textContent = '';
  }

  function selectSymbol(symbol) {
    if (!symbol) return;
    state.selected = symbol;
    state.pending = [];
    state.awaitingSecond = false;
    shortcutInput.value = '';
    for (const button of grid.querySelectorAll('[data-symbol]')) {
      const selected = button.getAttribute('data-symbol') === symbol.char;
      button.classList.toggle('is-selected', selected);
      button.setAttribute('aria-selected', selected ? 'true' : 'false');
    }
    updateDetails();
  }

  function renderGrid() {
    updateControlVisibility();
    const all = visibleSymbols();
    const pageCount = Math.max(1, Math.ceil(all.length / SYMBOL_PAGE_SIZE));
    if (state.page >= pageCount) state.page = pageCount - 1;
    if (state.page < 0) state.page = 0;
    pageItems = all.slice(state.page * SYMBOL_PAGE_SIZE, (state.page + 1) * SYMBOL_PAGE_SIZE);
    if (!state.selected || !all.some(symbol => symbol.char === state.selected.char)) {
      state.selected = all[0] || null;
    }
    countEl.textContent = `${all.length} symbol${all.length === 1 ? '' : 's'} · page ${state.page + 1} of ${pageCount}`;
    pageEl.textContent = `Page ${state.page + 1} of ${pageCount}`;
    prevPageBtn.disabled = state.page <= 0;
    nextPageBtn.disabled = state.page >= pageCount - 1;
    clearElement(grid);
    for (const symbol of pageItems) {
      const display = symbol.char === ' ' || symbol.char === '\u00a0' ? SPACE_DISPLAY : symbol.char;
      const combos = shortcutDisplayCombos(symbol);
      const button = h(doc, 'button', {
        type: 'button', class: 'symbol-btn insert-symbol-btn', role: 'option',
        'data-symbol': symbol.char, 'data-codepoint': symbol.codePoint || '',
        'aria-selected': state.selected && symbol.char === state.selected.char ? 'true' : 'false',
        title: `${symbolDescription(symbol) || symbol.name || symbol.char} · ${symbolUnicodeText(symbol)}${combos.length ? ` · ${combos.join(', ')}` : ''}`,
        'aria-label': symbolDescription(symbol) || symbol.name || symbol.char,
      }, [display]);
      if (combos.length) {
        button.classList.add('has-shortcut');
        button.appendChild(h(doc, 'span', { class: 'symbol-shortcut-badge', text: combos[0] }));
      }
      if (state.selected && symbol.char === state.selected.char) button.classList.add('is-selected');
      if (symbol.synthetic) button.classList.add('is-synthetic');
      if (state.bold) button.style.fontWeight = '700';
      if (state.italic) button.style.fontStyle = 'italic';
      grid.appendChild(button);
    }
    if (!pageItems.length) {
      grid.appendChild(h(doc, 'div', { class: 'symbol-empty', text: 'No symbols match this search.' }));
    }
    updateDetails();
  }

  // ---------------------------------------------------------------------------
  // Actions
  // ---------------------------------------------------------------------------
  function insertSelected() {
    const symbol = state.selected;
    if (!symbol) { setStatus('Select a symbol first.', 'error'); return false; }
    try {
      onInsert(symbol, { bold: state.bold, italic: state.italic });
    } catch (error) {
      setStatus(`Could not insert the symbol: ${error?.message || error}`, 'error');
      return false;
    }
    setStatus(`Inserted ${symbolUnicodeText(symbol)}`, 'success');
    return true;
  }

  function assignShortcut(input = state.pending) {
    const symbol = state.selected;
    if (!symbol) return { ok: false, error: 'Select a symbol first.' };
    const combos = normalizeCombos(input, platform);
    if (!combos.length) {
      const message = 'Enter a shortcut key combination first.';
      setStatus(message, 'error');
      return { ok: false, error: message };
    }
    const id = symbolShortcutId(symbol);
    let conflicts = [];
    if (registry && typeof registry.conflictsFor === 'function') {
      try { conflicts = registry.conflictsFor(id, combos) || []; } catch { conflicts = []; }
    }
    shortcutStore.set(id, combos);
    if (registry && typeof onInsert === 'function') {
      registerSymbolShortcut(registry, symbol, combos, onInsert, { scope: options.shortcutScope || 'editor' });
    }
    state.pending = [];
    state.awaitingSecond = false;
    shortcutInput.value = '';
    state.assignedTo = conflicts.length ? conflicts[0].label || conflicts[0].id : '';
    refreshShortcutView();
    if (conflicts.length) {
      assignedToEl.textContent = `Assigned to: ${state.assignedTo}`;
      setStatus(`Shortcut ${formatStored(combos, platform).join(', ')} assigned; it replaces the shortcut of ${state.assignedTo}.`, 'success');
    } else {
      setStatus(`Shortcut ${formatStored(combos, platform).join(', ')} assigned.`, 'success');
    }
    return { ok: true, combos, conflicts };
  }

  function removeShortcut() {
    const symbol = state.selected;
    if (!symbol) return { ok: false, error: 'Select a symbol first.' };
    const id = symbolShortcutId(symbol);
    shortcutStore.remove(id);
    if (registry && typeof registry.unregister === 'function') {
      try { registry.unregister(id); } catch { /* no binding */ }
    }
    state.pending = [];
    state.awaitingSecond = false;
    shortcutInput.value = '';
    state.assignedTo = '';
    refreshShortcutView();
    setStatus('Shortcut removed.', 'success');
    return { ok: true };
  }

  function refreshShortcutView() {
    clearElement(currentKeysList);
    const symbol = state.selected;
    if (!symbol) return;
    for (const combo of shortcutDisplayCombos(symbol)) {
      currentKeysList.appendChild(h(doc, 'li', { 'data-symbol-current-key': combo, text: combo }));
    }
    for (const button of grid.querySelectorAll('[data-symbol]')) {
      const match = pageItems.find(item => item.char === button.getAttribute('data-symbol'));
      const combos = match ? shortcutDisplayCombos(match) : [];
      const badge = button.querySelector('.symbol-shortcut-badge');
      if (combos.length) {
        button.classList.add('has-shortcut');
        if (badge) badge.textContent = combos[0];
        else button.appendChild(h(doc, 'span', { class: 'symbol-shortcut-badge', text: combos[0] }));
      } else {
        button.classList.remove('has-shortcut');
        if (badge) badge.remove();
      }
    }
  }

  function onShortcutKeyDown(event) {
    if (event.key === 'Escape') {
      state.pending = [];
      state.awaitingSecond = false;
      shortcutInput.value = '';
      event.preventDefault?.();
      return;
    }
    if (MODIFIER_KEYS.has(event.key)) return;
    event.preventDefault?.();
    event.stopPropagation?.();
    if (event.key === ',' || event.key === 'Comma') {
      if (state.pending.length === 1) {
        state.awaitingSecond = true;
        shortcutInput.value = `${formatStored([state.pending[0]], platform)[0]}, `;
      }
      return;
    }
    const combo = comboFromEvent(event, platform);
    if (!combo) return;
    if (state.pending.length >= 2 || (state.pending.length === 1 && !state.awaitingSecond)) state.pending = [combo];
    else state.pending.push(combo);
    if (state.pending.length > 2) state.pending = state.pending.slice(0, 2);
    state.awaitingSecond = false;
    shortcutInput.value = formatStored(state.pending, platform).join(', ');
  }

  // ---------------------------------------------------------------------------
  // Events
  // ---------------------------------------------------------------------------
  viewSelect.addEventListener('change', () => {
    state.view = viewSelect.value;
    state.page = 0;
    persist();
    renderGrid();
  });
  fontSelect.addEventListener('change', () => {
    state.font = fontSelect.value;
    state.rangeBlock = '';
    state.page = 0;
    persist();
    renderGrid();
  });
  styleSelect.addEventListener('change', () => {
    state.style = styleSelect.value;
    state.rangeBlock = '';
    state.page = 0;
    persist();
    renderGrid();
  });
  boldBox.addEventListener('change', () => { state.bold = !!boldBox.checked; persist(); renderGrid(); });
  italicBox.addEventListener('change', () => { state.italic = !!italicBox.checked; persist(); renderGrid(); });
  rangeSelect.addEventListener('change', () => {
    state.range = rangeSelect.value;
    state.page = 0;
    persist();
    renderGrid();
  });
  rangeBlockSelect.addEventListener('change', () => {
    state.rangeBlock = rangeBlockSelect.value;
    state.page = 0;
    persist();
    renderGrid();
  });
  showAllRangesBox.addEventListener('change', () => {
    state.showAllRanges = !!showAllRangesBox.checked;
    persist();
    renderGrid();
  });
  descriptionInput.addEventListener('input', () => {
    state.description = descriptionInput.value;
    state.page = 0;
    persist();
    renderGrid();
  });
  showOneBox.addEventListener('change', () => {
    state.showOneOfEach = !!showOneBox.checked;
    state.page = 0;
    persist();
    renderGrid();
  });
  newSearchBtn.addEventListener('click', () => {
    descriptionInput.focus?.();
    descriptionInput.select?.();
    state.description = descriptionInput.value;
    state.page = 0;
    renderGrid();
  });
  shortcutInput.addEventListener('keydown', onShortcutKeyDown);

  grid.addEventListener('click', event => {
    const button = event.target && typeof event.target.closest === 'function' ? event.target.closest('[data-symbol]') : null;
    if (!button) return;
    const match = pageItems.find(item => item.char === button.getAttribute('data-symbol'));
    if (match) selectSymbol(match);
  });
  grid.addEventListener('dblclick', event => {
    const button = event.target && typeof event.target.closest === 'function' ? event.target.closest('[data-symbol]') : null;
    if (!button) return;
    const match = pageItems.find(item => item.char === button.getAttribute('data-symbol'));
    if (match) { selectSymbol(match); insertSelected(); }
  });
  root.addEventListener('click', event => {
    const button = event.target && typeof event.target.closest === 'function' ? event.target.closest('[data-symbol-action]') : null;
    if (!button) return;
    const action = button.getAttribute('data-symbol-action');
    if (action === 'insert') insertSelected();
    else if (action === 'close') onClose();
    else if (action === 'assign') assignShortcut();
    else if (action === 'remove') removeShortcut();
    else if (action === 'prev-page') { state.page = Math.max(0, state.page - 1); renderGrid(); }
    else if (action === 'next-page') { state.page += 1; renderGrid(); }
  });

  renderGrid();

  return {
    element: root,
    getState: () => ({
      view: state.view, font: state.font, style: state.style,
      bold: state.bold, italic: state.italic,
      range: state.range, rangeBlock: state.rangeBlock, showAllRanges: state.showAllRanges,
      description: state.description, showOneOfEach: state.showOneOfEach,
      page: state.page, pending: state.pending.map(combo => formatStored([combo], platform)[0]),
      selected: state.selected,
      currentKeys: shortcutDisplayCombos(state.selected),
      status: state.status,
    }),
    selectSymbol(charOrSymbol) {
      const char = typeof charOrSymbol === 'string' ? charOrSymbol : charOrSymbol?.char;
      const match = pageItems.find(item => item.char === char) || symbols.find(item => item.char === char);
      if (!match) return false;
      if (!pageItems.some(item => item.char === char)) {
        const all = visibleSymbols();
        const index = all.findIndex(item => item.char === char);
        if (index >= 0) state.page = Math.floor(index / SYMBOL_PAGE_SIZE);
        renderGrid();
        const button = grid.querySelectorAll('[data-symbol]').find(el => el.getAttribute('data-symbol') === char);
        if (button) button.click?.();
        return true;
      }
      selectSymbol(match);
      return true;
    },
    insertSelected,
    assignShortcut,
    removeShortcut,
    close: () => onClose(),
    destroy() { clearElement(host); },
  };
}

export default {
  SYMBOL_SHORTCUT_STORAGE_KEY, INSERT_SYMBOL_VIEW_STORAGE_KEY, SYMBOL_PAGE_SIZE,
  SYMBOL_BLOCK_FONTS, symbolCodePointNumber, symbolUnicodeText, symbolPositionText,
  symbolFont, symbolDescription, symbolKeystroke, symbolFonts, symbolStyleFonts,
  matchesDescription, symbolShortcutId, SymbolShortcutStore, registerSymbolShortcut,
  installSymbolShortcuts, mountInsertSymbolDialog,
};
