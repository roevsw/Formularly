/**
 * Periodic table data and helpers for the element picker (Z = 1..118).
 *
 * The element records are generated from app/data/elements.json by
 * scripts/build_periodic_table_data.py and re-exported here as ELEMENTS, so
 * the picker and the modal table read the same canonical database.
 * Atomic weights are CIAAW 2024 abridged values with their uncertainty;
 * elements without a standard atomic weight carry the mass number of the
 * longest-lived known isotope in square brackets (massNumberOnly = true).
 * Electron configurations, Pauling electronegativity, oxidation states,
 * standard state, melting/boiling points (K), density (g/cm3) and discovery
 * year come from the same records.
 *
 * Layout follows the 18-column periodic table: periods 1-7 use grid columns
 * 1-18 (table = "main"); the lanthanides (57-71) and actinides (89-103) sit
 * in two 15-cell rows below (table = "lanthanide" | "actinide", columns 3-17).
 */

import { ELEMENTS } from './periodic-table-records.js';
export { ELEMENTS };


export const CATEGORIES = [
  { id: "alkali-metal", label: "Alkali metal" },
  { id: "alkaline-earth-metal", label: "Alkaline earth metal" },
  { id: "transition-metal", label: "Transition metal" },
  { id: "post-transition-metal", label: "Post-transition metal" },
  { id: "metalloid", label: "Metalloid" },
  { id: "nonmetal", label: "Nonmetal" },
  { id: "halogen", label: "Halogen" },
  { id: "noble-gas", label: "Noble gas" },
  { id: "lanthanide", label: "Lanthanide" },
  { id: "actinide", label: "Actinide" },
];


// ---------------------------------------------------------------------------
// Lookup
// ---------------------------------------------------------------------------
const BY_LOWER_SYMBOL = new Map(ELEMENTS.map(el => [el.symbol.toLowerCase(), el]));
const BY_LOWER_NAME = new Map(ELEMENTS.map(el => [el.name.toLowerCase(), el]));

export const ELEMENT_BY_Z = new Map(ELEMENTS.map(el => [el.z, el]));
export const ELEMENT_BY_SYMBOL = new Map(ELEMENTS.map(el => [el.symbol, el]));
export const ELEMENT_SYMBOLS = ELEMENTS.map(el => el.symbol);
export const ELEMENT_NAMES = Object.fromEntries(ELEMENTS.map(el => [el.symbol, el.name]));

/** Element record for an atomic number (1..118), or null. */
export function elementByZ(z) {
  const n = typeof z === 'string' && z.trim() !== '' ? Number(z) : z;
  return Number.isInteger(n) ? ELEMENT_BY_Z.get(n) || null : null;
}

/** Element record for a symbol in any letter case ("Fe", "fe", "FE"), or null. */
export function elementBySymbol(symbol) {
  const s = String(symbol ?? '').trim();
  if (!s) return null;
  return ELEMENT_BY_SYMBOL.get(s) || BY_LOWER_SYMBOL.get(s.toLowerCase()) || null;
}

/** Element from a number, symbol or full name; null when nothing matches. */
export function lookupElement(query) {
  const q = String(query ?? '').trim();
  if (!q) return null;
  if (/^\d+$/.test(q)) return elementByZ(Number(q));
  return elementBySymbol(q) || BY_LOWER_NAME.get(q.toLowerCase()) || null;
}

// ---------------------------------------------------------------------------
// Categories
// ---------------------------------------------------------------------------
export const CATEGORY_BY_ID = new Map(CATEGORIES.map(c => [c.id, c]));

export function categoryLabel(id) {
  return CATEGORY_BY_ID.get(id)?.label || String(id ?? '');
}

export const CATEGORY_COUNTS = Object.freeze(CATEGORIES.reduce((acc, c) => {
  acc[c.id] = ELEMENTS.filter(el => el.category === c.id).length;
  return acc;
}, {}));

// ---------------------------------------------------------------------------
// 18-column layout
// ---------------------------------------------------------------------------
export const GRID = Object.freeze({ columns: 18, periods: 7, rows: 9, headerRows: 1 });

/** Placeholder cells that stand in for the two f-block series in the main grid. */
export const PLACEHOLDERS = Object.freeze([
  Object.freeze({ id: 'lanthanides', table: 'lanthanide', row: 6, col: 3, label: '57–71', range: 'La–Lu', name: 'Lanthanides', firstZ: 57, lastZ: 71 }),
  Object.freeze({ id: 'actinides', table: 'actinide', row: 7, col: 3, label: '89–103', range: 'Ac–Lr', name: 'Actinides', firstZ: 89, lastZ: 103 }),
]);

let _gridRows = null;

/**
 * Rows for the table renderer: seven 18-column periods followed by the two
 * 15-column f-block rows. Every cell carries its 1-based grid column so the
 * renderer and the keyboard navigation agree on the geometry.
 */
export function buildGridRows() {
  if (_gridRows) return _gridRows;
  const occupied = new Map();
  for (const el of ELEMENTS) occupied.set(`${el.row}:${el.col}`, { type: 'element', col: el.col, element: el });
  for (const ph of PLACEHOLDERS) occupied.set(`${ph.row}:${ph.col}`, { type: 'placeholder', col: ph.col, placeholder: ph });

  const rows = [];
  for (let r = 1; r <= 7; r++) {
    const cells = [];
    for (let c = 1; c <= 18; c++) cells.push(occupied.get(`${r}:${c}`) || { type: 'empty', col: c });
    rows.push({ id: `period-${r}`, kind: 'period', row: r, period: r, label: String(r), leading: 0, trailing: 0, cells });
  }
  for (const [row, table, label, period] of [[8, 'lanthanide', 'Lanthanides', 6], [9, 'actinide', 'Actinides', 7]]) {
    const cells = [];
    for (let c = 3; c <= 17; c++) {
      const cell = occupied.get(`${row}:${c}`) || { type: 'empty', col: c };
      cells.push(cell);
    }
    rows.push({ id: table, kind: 'series', row, table, period, label, leading: 2, trailing: 1, cells });
  }
  _gridRows = rows;
  return rows;
}

// ---------------------------------------------------------------------------
// Search and filtering
// ---------------------------------------------------------------------------
function queryRank(el, q) {
  const sym = el.symbol.toLowerCase();
  const name = el.name.toLowerCase();
  if (sym === q) return 0;
  if (sym.startsWith(q)) return 1;
  if (name === q) return 2;
  if (name.startsWith(q)) return 3;
  if (String(el.z) === q) return 4;
  if (name.includes(q)) return 5;
  if (categoryLabel(el.category).toLowerCase().includes(q)) return 6;
  return Infinity;
}

export function matchesQuery(el, query) {
  const q = String(query ?? '').trim().toLowerCase();
  if (!q) return true;
  return queryRank(el, q) !== Infinity;
}

/**
 * Filter elements by query plus optional category, state, block, period and group.
 * Query matches symbol, name, atomic number or category name; results are
 * ordered by relevance (exact symbol first) and then by atomic number.
 */
export function searchElements(filters = {}) {
  const query = String(filters.query ?? '').trim();
  const q = query.toLowerCase();
  const category = filters.category || '';
  const state = filters.state || '';
  const block = filters.block || '';
  const period = filters.period != null && filters.period !== '' ? Number(filters.period) : null;
  const group = filters.group != null && filters.group !== '' ? Number(filters.group) : null;

  const out = [];
  for (const el of ELEMENTS) {
    if (category && el.category !== category) continue;
    if (state && el.state !== state) continue;
    if (block && el.block !== block) continue;
    if (period != null && el.period !== period) continue;
    if (group != null && el.group !== group) continue;
    if (q && queryRank(el, q) === Infinity) continue;
    out.push(el);
  }
  if (q) out.sort((a, b) => queryRank(a, q) - queryRank(b, q) || a.z - b.z);
  return out;
}

export function hasActiveFilter(filters = {}) {
  return Boolean(
    String(filters.query ?? '').trim() || filters.category || filters.state || filters.block
    || (filters.period != null && filters.period !== '') || (filters.group != null && filters.group !== ''),
  );
}

// ---------------------------------------------------------------------------
// Display formatting
// ---------------------------------------------------------------------------
const MINUS = '\u2212';

function trimDecimal(text) {
  if (!text.includes('.')) return text;
  return text.replace(/\.?0+$/, '');
}

function escapeHtml(value) {
  return String(value ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

/** "15.999" or "[98]" — never units. */
export function formatWeightValue(el) {
  if (!el) return '—';
  return el.massNumberOnly ? `[${el.weight}]` : el.weightText;
}

/** "15.999 u" or "[98] u" (mass number in brackets when no standard weight exists). */
export function formatAtomicWeight(el, { unit = true } = {}) {
  if (!el) return '—';
  const value = formatWeightValue(el);
  return unit ? `${value} u` : value;
}

export function formatWeightUncertainty(el) {
  if (!el || el.weightUncertainty == null) return '';
  return `± ${el.weightUncertainty}`;
}

/** "[He] 2s2 2p4" plus " (predicted)" when the configuration is calculated. */
export function formatElectronConfiguration(el) {
  if (!el) return '—';
  return el.configPredicted ? `${el.electronConfiguration} (predicted)` : el.electronConfiguration;
}

/** Electron configuration as safe HTML with superscript counts. */
export function electronConfigurationHtml(el) {
  if (!el) return '—';
  let html = escapeHtml(el.electronConfiguration).replace(/([spdf])(\d+)/g, '$1<sup>$2</sup>');
  if (el.configPredicted) html += ' <span class="ep-note">(predicted)</span>';
  return html;
}

export function formatElectronegativity(el) {
  if (!el || el.electronegativity == null) return '—';
  return Number(el.electronegativity).toFixed(2);
}

export function formatOxidationStates(el) {
  if (!el || !el.oxidationStates || !el.oxidationStates.length) return '—';
  return el.oxidationStates
    .map(v => (v > 0 ? `+${v}` : v < 0 ? `${MINUS}${Math.abs(v)}` : '0'))
    .join(', ');
}

export function formatState(el) {
  if (!el) return '—';
  const label = { solid: 'Solid', liquid: 'Liquid', gas: 'Gas' }[el.state];
  if (!label) return '—';
  return el.statePredicted ? `${label} (predicted)` : label;
}

/** Kelvin with optional Celsius: "54.36 K (−218.79 °C)". */
export function formatTemperature(kelvin, { celsius = true } = {}) {
  if (kelvin == null || !Number.isFinite(Number(kelvin))) return '—';
  const k = Number(kelvin);
  const kText = `${trimDecimal(k.toFixed(2))} K`;
  if (!celsius) return kText;
  const c = k - 273.15;
  const sign = c < 0 ? MINUS : '';
  return `${kText} (${sign}${trimDecimal(Math.abs(c).toFixed(2))} °C)`;
}

export function formatDensity(el) {
  if (!el || el.density == null || !Number.isFinite(Number(el.density))) return '—';
  const d = Number(el.density);
  let text;
  if (d >= 100) text = trimDecimal(d.toFixed(1));
  else if (d >= 1) text = trimDecimal(d.toFixed(3));
  else text = trimDecimal(Number(d.toPrecision(4)).toString());
  return `${text} g/cm³`;
}

export function formatDiscovered(el) {
  if (!el || el.discovered == null || el.discovered === '') return '—';
  return String(el.discovered);
}

export function formatGroup(el) {
  return el && el.group != null ? String(el.group) : '—';
}

export function formatPeriod(el) {
  return el && el.period != null ? String(el.period) : '—';
}

export function formatBlock(el) {
  return el && el.block ? `${el.block}-block` : '—';
}

/** Accessible name for an element cell. */
export function elementAriaLabel(el) {
  if (!el) return '';
  return `${el.name}, ${el.symbol}, atomic number ${el.z}, atomic weight ${formatAtomicWeight(el)}`;
}

/** Tooltip / one-line summary. */
export function elementTitle(el) {
  if (!el) return '';
  return `${el.name} (${el.symbol}) · ${categoryLabel(el.category)} · ${formatAtomicWeight(el)}`;
}

/** "Oxygen (O), Z = 8, 15.999 u" */
export function describeElement(el) {
  if (!el) return '';
  return `${el.name} (${el.symbol}), Z = ${el.z}, ${formatAtomicWeight(el)}`;
}

// ---------------------------------------------------------------------------
// Self-check used by tests and the demo page
// ---------------------------------------------------------------------------
const NOBLE_CORE = { He: 2, Ne: 10, Ar: 18, Kr: 36, Xe: 54, Rn: 86 };

export function validateElements() {
  const errors = [];
  if (ELEMENTS.length !== 118) errors.push(`expected 118 elements, found ${ELEMENTS.length}`);
  const zs = new Set();
  const syms = new Set();
  const positions = new Map();
  for (const el of ELEMENTS) {
    if (!Number.isInteger(el.z) || el.z < 1 || el.z > 118) errors.push(`bad atomic number ${el.z}`);
    if (zs.has(el.z)) errors.push(`duplicate atomic number ${el.z}`);
    zs.add(el.z);
    if (syms.has(el.symbol)) errors.push(`duplicate symbol ${el.symbol}`);
    syms.add(el.symbol);
    if (!(el.weight > 0)) errors.push(`${el.symbol}: bad atomic weight`);
    if (!CATEGORY_BY_ID.has(el.category)) errors.push(`${el.symbol}: unknown category ${el.category}`);
    if (el.electronegativity != null && !(el.electronegativity > 0)) errors.push(`${el.symbol}: bad electronegativity`);
    if (!['solid', 'liquid', 'gas'].includes(el.state)) errors.push(`${el.symbol}: bad state ${el.state}`);
    const key = `${el.row}:${el.col}`;
    if (positions.has(key)) errors.push(`layout collision at ${key}: ${positions.get(key)} and ${el.symbol}`);
    positions.set(key, el.symbol);
    if (el.row <= 7 && (el.col < 1 || el.col > 18)) errors.push(`${el.symbol}: column ${el.col} outside 1..18`);
    if (el.row >= 8 && (el.col < 3 || el.col > 17)) errors.push(`${el.symbol}: column ${el.col} outside f-block 3..17`);
    const m = /^\[([A-Z][a-z]?)\]\s*(.*)$/.exec(el.electronConfiguration);
    let total = 0;
    let rest = el.electronConfiguration;
    if (m) { total += NOBLE_CORE[m[1]] || 0; rest = m[2]; }
    for (const om of rest.matchAll(/(\d)[spdf](\d+)/g)) total += Number(om[2]);
    if (total !== el.z) errors.push(`${el.symbol}: electron configuration has ${total} electrons, expected ${el.z}`);
  }
  for (let z = 1; z <= 118; z++) if (!zs.has(z)) errors.push(`missing atomic number ${z}`);
  if (PLACEHOLDERS.some(ph => positions.has(`${ph.row}:${ph.col}`))) errors.push('placeholder overlaps an element');
  return { ok: errors.length === 0, errors };
}

export default {
  ELEMENTS, CATEGORIES, ELEMENT_BY_Z, ELEMENT_BY_SYMBOL, ELEMENT_SYMBOLS, ELEMENT_NAMES,
  CATEGORY_BY_ID, CATEGORY_COUNTS, GRID, PLACEHOLDERS, buildGridRows,
  elementByZ, elementBySymbol, lookupElement, categoryLabel,
  matchesQuery, searchElements, hasActiveFilter,
  formatWeightValue, formatAtomicWeight, formatWeightUncertainty,
  formatElectronConfiguration, electronConfigurationHtml, formatElectronegativity,
  formatOxidationStates, formatState, formatTemperature, formatDensity, formatDiscovered,
  formatGroup, formatPeriod, formatBlock, elementAriaLabel, elementTitle, describeElement,
  validateElements,
};
