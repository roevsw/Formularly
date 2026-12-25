/**
 * Periodic table helpers and the modal/embed adapter for the interactive table.
 *
 * The rendering component lives in one place: ElementPicker in
 * ./element-picker.js, which is mounted both in the workspace panel and in
 * the calculator's periodic-table modal.  This module keeps the data helpers
 * (lookup, search, filtering, formatting, grid geometry, keyboard navigation
 * and the pure state reducer) and exposes them over the same canonical
 * element records, so callers of the historical API keep working while every
 * table on screen is the same component.
 *
 * Element records come from app/data/elements.json through the generated
 * periodic-table-records module.  Any array of element records (or an object
 * with an `elements` array) can still be supplied to the helpers; missing
 * properties are filled from the built-in table by atomic number.
 */

import { PERIODIC_TABLE_ELEMENTS, PERIODIC_TABLE_META } from './periodic-table-data.js';
import { createElementPicker } from './element-picker.js';

export { PERIODIC_TABLE_ELEMENTS, PERIODIC_TABLE_META };

// ---------------------------------------------------------------------------
// Static tables
// ---------------------------------------------------------------------------

export const GRID_COLUMNS = 18;
export const MAIN_ROWS = 7;
export const LANTHANIDE_ROW = 7;
export const ACTINIDE_ROW = 8;
export const TOTAL_ROWS = 9;
export const F_BLOCK_START_COLUMN = 2;

export const CATEGORIES = Object.freeze([
  Object.freeze({ id: 'alkali-metal', label: 'Alkali metals' }),
  Object.freeze({ id: 'alkaline-earth-metal', label: 'Alkaline earth metals' }),
  Object.freeze({ id: 'transition-metal', label: 'Transition metals' }),
  Object.freeze({ id: 'post-transition-metal', label: 'Post-transition metals' }),
  Object.freeze({ id: 'metalloid', label: 'Metalloids' }),
  Object.freeze({ id: 'reactive-nonmetal', label: 'Reactive nonmetals' }),
  Object.freeze({ id: 'halogen', label: 'Halogens' }),
  Object.freeze({ id: 'noble-gas', label: 'Noble gases' }),
  Object.freeze({ id: 'lanthanide', label: 'Lanthanides' }),
  Object.freeze({ id: 'actinide', label: 'Actinides' }),
]);

export const CATEGORY_IDS = Object.freeze(CATEGORIES.map(category => category.id));
const CATEGORY_LABEL_MAP = new Map(CATEGORIES.map(category => [category.id, category.label]));
const CATEGORY_ORDER = new Map(CATEGORY_IDS.map((id, index) => [id, index]));

const CATEGORY_SYNONYMS = {
  'alkali': 'alkali-metal',
  'alkali-metal': 'alkali-metal',
  'alkaline-earth': 'alkaline-earth-metal',
  'alkaline-earth-metal': 'alkaline-earth-metal',
  'alkaline-earth-metals': 'alkaline-earth-metal',
  'transition': 'transition-metal',
  'transition-metal': 'transition-metal',
  'transition-metals': 'transition-metal',
  'post-transition': 'post-transition-metal',
  'post-transition-metal': 'post-transition-metal',
  'post-transition-metals': 'post-transition-metal',
  'poor-metal': 'post-transition-metal',
  'metalloid': 'metalloid',
  'metalloids': 'metalloid',
  'semimetal': 'metalloid',
  'nonmetal': 'reactive-nonmetal',
  'nonmetals': 'reactive-nonmetal',
  'reactive-nonmetal': 'reactive-nonmetal',
  'reactive-nonmetals': 'reactive-nonmetal',
  'other-nonmetal': 'reactive-nonmetal',
  'diatomic-nonmetal': 'reactive-nonmetal',
  'polyatomic-nonmetal': 'reactive-nonmetal',
  'unknown-chemical-properties': 'unknown',
  'halogen': 'halogen',
  'halogens': 'halogen',
  'noble-gas': 'noble-gas',
  'noble-gases': 'noble-gas',
  'noble': 'noble-gas',
  'lanthanide': 'lanthanide',
  'lanthanides': 'lanthanide',
  'lanthanoid': 'lanthanide',
  'lanthanoids': 'lanthanide',
  'actinide': 'actinide',
  'actinides': 'actinide',
  'actinoid': 'actinide',
  'actinoids': 'actinide',
  'unknown': 'unknown',
};

export const PLACEHOLDERS = Object.freeze([
  Object.freeze({ row: 5, col: 2, label: '57–71', areaLabel: 'Lanthanides, atomic numbers 57 to 71' }),
  Object.freeze({ row: 6, col: 2, label: '89–103', areaLabel: 'Actinides, atomic numbers 89 to 103' }),
]);

const F_BLOCK_ROWS = Object.freeze([
  Object.freeze({ row: LANTHANIDE_ROW, label: 'Lanthanides' }),
  Object.freeze({ row: ACTINIDE_ROW, label: 'Actinides' }),
]);

const SUPERSCRIPT_DIGITS = Object.freeze({
  '0': '⁰', '1': '¹', '2': '²', '3': '³', '4': '⁴',
  '5': '⁵', '6': '⁶', '7': '⁷', '8': '⁸', '9': '⁹',
});

const RAW_BY_Z = new Map(PERIODIC_TABLE_ELEMENTS.map(element => [element.z, element]));
const RAW_BY_SYMBOL = new Map(PERIODIC_TABLE_ELEMENTS.map(element => [element.symbol.toLowerCase(), element]));

// ---------------------------------------------------------------------------
// Small utilities
// ---------------------------------------------------------------------------

function pick(source, keys) {
  if (!source || typeof source !== 'object') return undefined;
  for (const key of keys) {
    if (source[key] !== undefined && source[key] !== null) return source[key];
  }
  return undefined;
}

function toInteger(value) {
  if (typeof value === 'number' && Number.isFinite(value)) return Math.trunc(value);
  if (typeof value === 'string' && /^\s*\d+\s*$/.test(value)) return parseInt(value, 10);
  return null;
}

function toNumberOrNull(value) {
  if (value === null || value === undefined || value === '') return null;
  const number = typeof value === 'number' ? value : Number(String(value).replace(/[−–—]/g, '-').trim());
  return Number.isFinite(number) ? number : null;
}

function deepFreeze(value) {
  if (value && typeof value === 'object' && !Object.isFrozen(value)) {
    Object.freeze(value);
    for (const key of Object.keys(value)) deepFreeze(value[key]);
  }
  return value;
}

/** Escape text for safe interpolation into HTML. */
export function escapeHTML(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/** Lower-case, accent-stripped search text. */
export function normalizeSearchText(value) {
  return String(value ?? '')
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[−–—]/g, '-')
    .toLowerCase()
    .trim();
}

// ---------------------------------------------------------------------------
// Element records
// ---------------------------------------------------------------------------

/** Map a category name or identifier to a canonical category id. */
export function normalizeCategory(value) {
  if (value === null || value === undefined) return 'unknown';
  const key = String(value).toLowerCase().trim().replace(/[\s_]+/g, '-').replace(/[^a-z-]/g, '');
  return CATEGORY_SYNONYMS[key] || (CATEGORY_LABEL_MAP.has(key) ? key : 'unknown');
}

/** Human-readable label for a category id. */
export function categoryLabel(category) {
  const id = normalizeCategory(category);
  if (CATEGORY_LABEL_MAP.has(id)) return CATEGORY_LABEL_MAP.get(id);
  return id === 'unknown' ? 'Unknown' : id.split('-').map(part => part.charAt(0).toUpperCase() + part.slice(1)).join(' ');
}

function parseWeight(rawValue, base) {
  if (rawValue === undefined || rawValue === null || rawValue === '') {
    if (!base) return { atomicWeight: null, atomicWeightText: '', atomicWeightKind: 'standard', atomicWeightInterval: undefined };
    return {
      atomicWeight: base.atomicWeight,
      atomicWeightText: base.atomicWeightText,
      atomicWeightKind: base.atomicWeightKind,
      atomicWeightInterval: base.atomicWeightInterval,
    };
  }
  if (typeof rawValue === 'string') {
    const trimmed = rawValue.trim();
    const bracket = trimmed.match(/^\[?\s*([0-9]+(?:\.[0-9]+)?)\s*\]?$/);
    if (trimmed.startsWith('[') || trimmed.endsWith(']')) {
      const text = bracket ? bracket[1] : trimmed.replace(/[\[\]\s]/g, '');
      return { atomicWeight: Number(text), atomicWeightText: text, atomicWeightKind: 'mass-number', atomicWeightInterval: undefined };
    }
    if (bracket) {
      return { atomicWeight: Number(bracket[1]), atomicWeightText: trimmed, atomicWeightKind: base?.atomicWeightKind === 'mass-number' ? 'standard' : (base?.atomicWeightKind || 'standard'), atomicWeightInterval: base?.atomicWeightInterval };
    }
  }
  const numeric = toNumberOrNull(rawValue);
  if (numeric === null) {
    if (!base) return { atomicWeight: null, atomicWeightText: '', atomicWeightKind: 'standard', atomicWeightInterval: undefined };
    return {
      atomicWeight: base.atomicWeight,
      atomicWeightText: base.atomicWeightText,
      atomicWeightKind: base.atomicWeightKind,
      atomicWeightInterval: base.atomicWeightInterval,
    };
  }
  return {
    atomicWeight: numeric,
    atomicWeightText: String(rawValue).trim(),
    atomicWeightKind: base?.atomicWeightKind || 'standard',
    atomicWeightInterval: base?.atomicWeightInterval,
  };
}

function parseOxidationStates(rawValue, base) {
  if (rawValue === undefined || rawValue === null) return base?.oxidationStates ? [...base.oxidationStates] : [];
  if (Array.isArray(rawValue)) {
    return rawValue.map(value => toNumberOrNull(value)).filter(value => value !== null);
  }
  if (typeof rawValue === 'string') {
    return rawValue.split(/[,;/]/).map(part => toNumberOrNull(part)).filter(value => value !== null);
  }
  return [];
}

function parseAliases(rawValue, base) {
  const list = rawValue === undefined || rawValue === null ? (base?.aliases || []) : (Array.isArray(rawValue) ? rawValue : [rawValue]);
  return list.map(alias => String(alias).trim()).filter(Boolean);
}

/**
 * Coerce one element record into the canonical shape.
 *
 * Accepted aliases include atomicNumber/Z, atomic_weight, atomicMass,
 * electron_configuration, oxidation_states, phase/stateAtSTP and
 * electronegativityPauling.  Missing properties are filled from the built-in
 * table by atomic number, which makes the adapter tolerant of sparse
 * external datasets.
 */
export function normalizeElement(raw) {
  if (!raw || typeof raw !== 'object') throw new TypeError('Element record must be an object');
  let z = toInteger(pick(raw, ['z', 'Z', 'atomicNumber', 'atomic_number', 'number']));
  let symbol = pick(raw, ['symbol', 'Symbol', 'code']);
  if (typeof symbol === 'string') symbol = symbol.trim();
  if (z === null && symbol) {
    const found = RAW_BY_SYMBOL.get(symbol.toLowerCase());
    if (found) z = found.z;
  }
  if ((!symbol || typeof symbol !== 'string') && z !== null) {
    const found = RAW_BY_Z.get(z);
    if (found) symbol = found.symbol;
  }
  if (z === null) {
    const rawZ = pick(raw, ['z', 'Z', 'atomicNumber', 'atomic_number', 'number']);
    if (rawZ === undefined || rawZ === null) throw new TypeError('Element record needs an atomic number or symbol');
    throw new RangeError(`Element atomic number must be an integer from 1 to 118 (got ${String(rawZ)})`);
  }
  if (!Number.isInteger(z) || z < 1 || z > 118) {
    throw new RangeError(`Element atomic number must be an integer from 1 to 118 (got ${String(z)})`);
  }
  if (!symbol) symbol = `E${z}`;

  const base = RAW_BY_Z.get(z) || {};
  const rawWeightValue = pick(raw, ['atomicWeight', 'atomic_weight', 'atomicMass', 'atomic_mass', 'weight', 'mass']);
  let weight;
  if (raw.atomicWeightText !== undefined && raw.atomicWeightText !== null && raw.atomicWeightText !== ''
      && (rawWeightValue === undefined || Number(String(rawWeightValue).replace(/[\[\]\s]/g, '')) === Number(raw.atomicWeightText))) {
    weight = {
      atomicWeight: toNumberOrNull(rawWeightValue) ?? toNumberOrNull(raw.atomicWeightText),
      atomicWeightText: String(raw.atomicWeightText),
      atomicWeightKind: raw.atomicWeightKind || base.atomicWeightKind || 'standard',
      atomicWeightInterval: raw.atomicWeightInterval || base.atomicWeightInterval,
    };
  } else {
    weight = parseWeight(rawWeightValue, base);
  }
  const rawCategory = pick(raw, ['category', 'series', 'classification', 'chemicalSeries', 'chemical_series', 'groupClass']);
  const category = rawCategory !== undefined ? normalizeCategory(rawCategory) : normalizeCategory(base.category);
  const groupValue = pick(raw, ['group', 'groupNumber', 'group_number']);
  const periodValue = pick(raw, ['period', 'periodNumber', 'period_number']);
  const group = groupValue !== undefined ? toInteger(groupValue) : (base.group ?? null);
  const period = periodValue !== undefined ? toInteger(periodValue) : (base.period ?? null);
  const blockRaw = pick(raw, ['block', 'orbitalBlock', 'orbital_block']);
  const block = blockRaw !== undefined ? String(blockRaw).toLowerCase() : (base.block || deriveBlock(symbol, z, group, category));
  const config = pick(raw, ['electronConfiguration', 'electron_configuration', 'configuration', 'electronicConfiguration', 'electronic_configuration', 'config']);
  const electronegativity = pick(raw, ['electronegativity', 'electronegativityPauling', 'electronegativity_pauling', 'paulingElectronegativity', 'en']);
  const oxRaw = pick(raw, ['oxidationStates', 'oxidation_states', 'commonOxidationStates', 'common_oxidation_states', 'oxStates']);
  const stateRaw = pick(raw, ['state', 'phase', 'stateAtSTP', 'state_at_stp', 'standardState', 'standard_state']);
  const nameRaw = pick(raw, ['name', 'elementName', 'element_name', 'englishName']);

  const record = {
    z,
    symbol,
    name: nameRaw !== undefined ? String(nameRaw) : (base.name || symbol),
    atomicWeight: weight.atomicWeight,
    atomicWeightText: weight.atomicWeightText,
    atomicWeightKind: weight.atomicWeightKind,
    category,
    group,
    period,
    block,
    electronConfiguration: config !== undefined ? String(config) : (base.electronConfiguration || ''),
    electronegativity: electronegativity !== undefined ? toNumberOrNull(electronegativity) : (base.electronegativity ?? null),
    oxidationStates: parseOxidationStates(oxRaw, base),
    state: stateRaw !== undefined ? normalizeState(stateRaw) : normalizeState(base.state),
    aliases: parseAliases(pick(raw, ['aliases', 'alias', 'alternativeNames']), base),
  };
  if (weight.atomicWeightInterval) record.atomicWeightInterval = [...weight.atomicWeightInterval];
  else if (raw.atomicWeightInterval || raw.atomic_weight_interval) {
    const interval = raw.atomicWeightInterval || raw.atomic_weight_interval;
    if (Array.isArray(interval) && interval.length === 2) record.atomicWeightInterval = [Number(interval[0]), Number(interval[1])];
    else if (interval && typeof interval === 'object' && interval.low !== undefined && interval.high !== undefined) record.atomicWeightInterval = [Number(interval.low), Number(interval.high)];
  }
  // Preserve optional physical properties supplied by richer datasets.
  for (const key of ['density', 'densityUnit', 'meltingPoint', 'boilingPoint', 'temperatureUnit', 'discovered', 'discoverer', 'namedBy', 'description', 'massNumber']) {
    if (raw[key] !== undefined) record[key] = raw[key];
  }
  return record;
}

function deriveBlock(symbol, z, group, category) {
  if (z >= 57 && z <= 71) return 'f';
  if (z >= 89 && z <= 103) return 'f';
  if (symbol === 'He' || (group !== null && group <= 2)) return 's';
  if (group !== null && group >= 13) return 'p';
  if (group !== null) return 'd';
  return category === 'lanthanide' || category === 'actinide' ? 'f' : '';
}

function normalizeState(value) {
  if (value === null || value === undefined) return 'unknown';
  const key = String(value).toLowerCase().trim();
  if (key === 's' || key === 'solid') return 'solid';
  if (key === 'l' || key === 'liquid') return 'liquid';
  if (key === 'g' || key === 'gas') return 'gas';
  if (key === 'aq' || key === 'aqueous') return 'aqueous';
  return 'unknown';
}

/**
 * Normalize a dataset: an array of records, an object `{ elements: [...] }`,
 * or an object keyed by symbol/atomic number.  Records are returned sorted by
 * atomic number.  Passing null/undefined yields the built-in 118-element table.
 */
export function normalizeElements(source) {
  if (source === null || source === undefined) return FALLBACK_ELEMENTS;
  let list;
  if (Array.isArray(source)) list = source;
  else if (Array.isArray(source.elements)) list = source.elements;
  else if (Array.isArray(source.ELEMENTS)) list = source.ELEMENTS;
  else if (typeof source === 'object') {
    list = Object.entries(source).map(([key, value]) => {
      if (!value || typeof value !== 'object') return null;
      const hasIdentity = value.symbol !== undefined || value.z !== undefined || value.Z !== undefined
        || value.atomicNumber !== undefined || value.atomic_number !== undefined;
      if (!hasIdentity && /^[A-Z][a-z]?$/.test(key)) return { ...value, symbol: key };
      if (!hasIdentity && /^\d+$/.test(key)) return { ...value, z: Number(key) };
      return value;
    }).filter(Boolean);
  } else {
    throw new TypeError('Element data must be an array, an object with an elements array, or a map keyed by symbol');
  }
  const byZ = new Map();
  for (const raw of list) {
    let record;
    try {
      record = normalizeElement(raw);
    } catch (error) {
      if (error instanceof RangeError || error instanceof TypeError) continue;
      throw error;
    }
    byZ.set(record.z, record);
  }
  if (byZ.size === 0) throw new TypeError('Element data contains no valid element records');
  return [...byZ.values()].sort((a, b) => a.z - b.z);
}

/** Wrap a normalized record so accidental mutation cannot corrupt shared data. */
function freezeRecord(record) {
  if (record.oxidationStates) Object.freeze(record.oxidationStates);
  if (record.aliases) Object.freeze(record.aliases);
  if (record.atomicWeightInterval) Object.freeze(record.atomicWeightInterval);
  return Object.freeze(record);
}

export const FALLBACK_ELEMENTS = Object.freeze(
  normalizeElements(PERIODIC_TABLE_ELEMENTS).map(freezeRecord),
);

// ---------------------------------------------------------------------------
// Lookup, search and filtering
// ---------------------------------------------------------------------------

/** Find an element by atomic number, symbol, name or alias (case-insensitive). */
export function getElement(elements, key) {
  if (key === null || key === undefined) return null;
  const list = elements || FALLBACK_ELEMENTS;
  if (typeof key === 'object') return getElement(list, key.z ?? key.symbol ?? key.name);
  if (typeof key === 'number' || (typeof key === 'string' && /^\s*\d+\s*$/.test(key))) {
    const z = toInteger(key);
    return list.find(element => element.z === z) || null;
  }
  const needle = normalizeSearchText(key);
  if (!needle) return null;
  for (const element of list) {
    if (normalizeSearchText(element.symbol) === needle) return element;
  }
  for (const element of list) {
    if (normalizeSearchText(element.name) === needle) return element;
    if ((element.aliases || []).some(alias => normalizeSearchText(alias) === needle)) return element;
  }
  return null;
}

function matchScore(element, query) {
  if (!query) return 0;
  const symbol = String(element.symbol || '').toLowerCase();
  const name = normalizeSearchText(element.name);
  const aliases = (element.aliases || []).map(normalizeSearchText);
  const zText = String(element.z);
  if (symbol === query || name === query || zText === query || aliases.includes(query)) return 0;
  if (symbol.startsWith(query)) return 1;
  if (name.startsWith(query) || aliases.some(alias => alias.startsWith(query))) return 2;
  if (name.includes(query) || aliases.some(alias => alias.includes(query))) return 3;
  if (zText.startsWith(query)) return 4;
  const categoryId = String(element.category || '').toLowerCase();
  const categoryText = categoryLabel(element.category).toLowerCase();
  if (query.length >= 3) {
    const categoryWords = categoryText.split(/\s+/).filter(Boolean);
    if (categoryWords.some(word => word === query || word === `${query}s`)) return 5;
  }
  if (/\s/.test(query) || (/[a-z]/.test(query) && /\d/.test(query))) {
    const tokens = query.split(/\s+/).filter(Boolean);
    const haystack = [
      zText,
      symbol,
      name,
      ...aliases,
      categoryId,
      categoryText,
      String(element.group ?? ''),
      String(element.period ?? ''),
      String(element.block ?? '').toLowerCase(),
      normalizeSearchText(element.electronConfiguration || ''),
    ].join(' ');
    const words = haystack.split(/\s+/).filter(Boolean);
    const tokenMatches = token => words.some(word => word === token || word === `${token}s` || (token === 'gas' && word === 'gases'));
    if (tokens.every(tokenMatches)) return 6;
  }
  return -1;
}

/** True when an element satisfies a free-text query. */
export function matchesQuery(element, query) {
  return matchScore(element, normalizeSearchText(query)) >= 0;
}

/**
 * Rank elements against a free-text query.
 *
 * Matches exact symbol/name/alias/atomic number first, then symbol prefixes,
 * name prefixes, name substrings, atomic-number prefixes, category names and
 * finally multi-token or notation matches (for example "noble gas" or "3d6").
 */
export function searchElements(elements, query) {
  const list = elements || FALLBACK_ELEMENTS;
  const needle = normalizeSearchText(query);
  if (!needle) return [...list].sort((a, b) => a.z - b.z);
  return list
    .map(element => ({ element, score: matchScore(element, needle) }))
    .filter(entry => entry.score >= 0)
    .sort((a, b) => a.score - b.score || a.element.z - b.element.z)
    .map(entry => entry.element);
}

export function normalizeCategories(input) {
  if (input === null || input === undefined) return [];
  const values = typeof input === 'string' ? [input] : (input instanceof Set ? [...input] : (Array.isArray(input) ? input : []));
  const set = new Set();
  for (const value of values) {
    const id = normalizeCategory(value);
    if (CATEGORY_ORDER.has(id)) set.add(id);
  }
  return [...set].sort((a, b) => CATEGORY_ORDER.get(a) - CATEGORY_ORDER.get(b));
}

/** Filter elements by categories and/or query; result is ordered by atomic number. */
export function filterElements(elements, filters = {}) {
  const list = elements || FALLBACK_ELEMENTS;
  const categories = new Set(normalizeCategories(filters.categories));
  const query = normalizeSearchText(filters.query ?? '');
  return list
    .filter(element => (categories.size === 0 || categories.has(element.category)) && matchScore(element, query) >= 0)
    .sort((a, b) => a.z - b.z);
}

/** Count elements in each known category. */
export function categoryCounts(elements) {
  const counts = {};
  for (const id of CATEGORY_IDS) counts[id] = 0;
  for (const element of elements || FALLBACK_ELEMENTS) {
    const id = normalizeCategory(element.category);
    if (id in counts) counts[id] += 1;
  }
  return counts;
}

// ---------------------------------------------------------------------------
// Formatting
// ---------------------------------------------------------------------------

/** Format an atomic weight, for example "55.845 g/mol" or "[98] g/mol". */
export function formatAtomicWeight(element, options = {}) {
  if (!element) return '—';
  const unit = options.unit === false ? '' : ' g/mol';
  const kind = element.atomicWeightKind || 'standard';
  if (kind === 'mass-number') {
    const text = element.atomicWeightText || String(element.atomicWeight ?? '');
    return `[${text}]${unit}`;
  }
  const text = element.atomicWeightText || (element.atomicWeight !== null && element.atomicWeight !== undefined ? String(element.atomicWeight) : '—');
  return text === '—' ? '—' : `${text}${unit}`;
}

/** Convert "3d6 4s2" into typeset Unicode superscripts: "3d⁶ 4s²". */
export function formatElectronConfiguration(configuration) {
  const plain = String(configuration ?? '').replace(/\s*\^\s*/g, '');
  return plain.replace(/([spdf])(\d+)/g, (_, letter, digits) => letter + [...digits].map(digit => SUPERSCRIPT_DIGITS[digit] || digit).join(''));
}

/** HTML version of the electron configuration using <sup> elements. */
export function formatElectronConfigurationHTML(configuration) {
  const plain = escapeHTML(String(configuration ?? '').replace(/\s*\^\s*/g, ''));
  return plain.replace(/([spdf])(\d+)/g, '$1<sup>$2</sup>');
}

/** Format oxidation states with a typographic minus: "−2, −1, +1". */
export function formatOxidationStates(states) {
  if (!Array.isArray(states) || states.length === 0) return '—';
  return states.map(value => {
    const number = Number(value);
    if (!Number.isFinite(number)) return String(value);
    if (number > 0) return `+${number}`;
    if (number < 0) return `−${Math.abs(number)}`;
    return '0';
  }).join(', ');
}

export function formatElectronegativity(value) {
  const number = toNumberOrNull(value);
  return number === null ? '—' : number.toFixed(2);
}

export function formatState(state) {
  switch (normalizeState(state)) {
    case 'solid': return 'Solid';
    case 'liquid': return 'Liquid';
    case 'gas': return 'Gas';
    case 'aqueous': return 'Aqueous';
    default: return 'Unknown';
  }
}

function formatOptionalNumber(value) {
  const number = toNumberOrNull(value);
  if (number === null) return null;
  return Number.isInteger(number) ? String(number) : String(Number(number.toPrecision(12)));
}

/** Accessible name for a periodic-table cell. */
export function elementAriaLabel(element) {
  if (!element) return '';
  return `${element.name}, ${element.symbol}, atomic number ${element.z}, atomic weight ${formatAtomicWeight(element, { unit: false })}`;
}

// ---------------------------------------------------------------------------
// Grid geometry and keyboard navigation
// ---------------------------------------------------------------------------

/** Row (0-based) and column (0-based, 18 columns) of an element in the grid. */
export function gridPosition(element) {
  const z = element && typeof element === 'object' ? element.z : element;
  if (z >= 57 && z <= 71) return { row: LANTHANIDE_ROW, col: F_BLOCK_START_COLUMN + (z - 57), area: 'f' };
  if (z >= 89 && z <= 103) return { row: ACTINIDE_ROW, col: F_BLOCK_START_COLUMN + (z - 89), area: 'f' };
  const normalized = element && typeof element === 'object' ? element : RAW_BY_Z.get(z);
  if (!normalized) return null;
  return { row: (normalized.period ?? 1) - 1, col: (normalized.group ?? 1) - 1, area: 'main' };
}

function allowedElements(elements, matches) {
  const list = elements || FALLBACK_ELEMENTS;
  if (!matches) return [...list].sort((a, b) => a.z - b.z);
  const allowed = matches instanceof Set ? matches : new Set(matches);
  return list.filter(element => allowed.has(element.z)).sort((a, b) => a.z - b.z);
}

/**
 * Move roving focus with arrow keys, Home/End and PageUp/PageDown.
 *
 * Movement is spatial: left/right stay within a row, up/down stay within a
 * column and skip empty grid positions or filtered-out elements.  Home/End
 * go to the first/last element of the current row; PageUp/PageDown (or
 * Home/End with Ctrl or Meta) go to the first/last element of the table.
 */
export function moveFocus(elements, fromZ, key, options = {}) {
  const list = allowedElements(elements, options.matches);
  if (list.length === 0) return null;
  if (key === null || key === undefined) return list[0].z;
  const name = String(key);
  if (name === 'PageUp' || (name === 'Home' && (options.ctrlKey || options.metaKey))) return list[0].z;
  if (name === 'PageDown' || (name === 'End' && (options.ctrlKey || options.metaKey))) return list[list.length - 1].z;

  const positioned = list.map(element => ({ element, ...gridPosition(element) }));
  const byZ = new Map(positioned.map(entry => [entry.element.z, entry]));
  const current = byZ.get(fromZ) || positioned[0];
  const rowCells = row => positioned.filter(entry => entry.row === row).sort((a, b) => a.col - b.col);
  const colCells = col => positioned.filter(entry => entry.col === col).sort((a, b) => a.row - b.row);

  switch (name) {
    case 'ArrowLeft': {
      const row = rowCells(current.row);
      const index = row.findIndex(entry => entry.element.z === current.element.z);
      return (row[index - 1] || current).element.z;
    }
    case 'ArrowRight': {
      const row = rowCells(current.row);
      const index = row.findIndex(entry => entry.element.z === current.element.z);
      return (row[index + 1] || current).element.z;
    }
    case 'ArrowUp': {
      const column = colCells(current.col);
      const index = column.findIndex(entry => entry.element.z === current.element.z);
      return (column[index - 1] || current).element.z;
    }
    case 'ArrowDown': {
      const column = colCells(current.col);
      const index = column.findIndex(entry => entry.element.z === current.element.z);
      return (column[index + 1] || current).element.z;
    }
    case 'Home': {
      const row = rowCells(current.row);
      return row[0].element.z;
    }
    case 'End': {
      const row = rowCells(current.row);
      return row[row.length - 1].element.z;
    }
    default:
      return current.element.z;
  }
}

/**
 * Find the element selected by a typed letter sequence ("f", "fe", "fe" again
 * cycles to the next match).  Symbol matches are preferred, then names.
 */
export function typeAheadMatch(elements, buffer, fromZ, options = {}) {
  const list = allowedElements(elements, options.matches);
  const needle = normalizeSearchText(buffer);
  if (!list.length || !needle) return null;
  let candidates = list.filter(element => element.symbol.toLowerCase().startsWith(needle));
  if (candidates.length === 0) candidates = list.filter(element => normalizeSearchText(element.name).startsWith(needle));
  if (candidates.length === 0) return null;
  const currentIndex = list.findIndex(element => element.z === fromZ);
  if (currentIndex < 0) return candidates[0].z;
  const after = candidates.find(element => list.indexOf(element) > currentIndex);
  return (after || candidates[0]).z;
}

// ---------------------------------------------------------------------------
// State and reducer
// ---------------------------------------------------------------------------

function firstMatchZ(elements, matches) {
  let best = null;
  for (const element of elements) {
    if (matches.has(element.z) && (best === null || element.z < best)) best = element.z;
  }
  return best;
}

/** Set of atomic numbers passing the current query and category filters. */
export function getMatches(elements, state) {
  const list = elements || FALLBACK_ELEMENTS;
  const categories = new Set(state.categories || []);
  const query = state.query ?? '';
  const matches = new Set();
  for (const element of list) {
    if (categories.size > 0 && !categories.has(element.category)) continue;
    if (!matchesQuery(element, query)) continue;
    matches.add(element.z);
  }
  return matches;
}

/** Keep roving focus on a visible element whenever possible. */
export function reconcileFocus(state, elements) {
  const list = elements || FALLBACK_ELEMENTS;
  const matches = getMatches(list, state);
  if (matches.size === 0) return state.focusZ === null ? state : { ...state, focusZ: null };
  if (state.focusZ !== null && state.focusZ !== undefined && matches.has(state.focusZ)) return state;
  const next = firstMatchZ(list, matches);
  return next === state.focusZ ? state : { ...state, focusZ: next };
}

/** Create the initial UI state. */
export function createInitialState(options = {}) {
  const elements = options.elements || FALLBACK_ELEMENTS;
  const query = typeof options.query === 'string' ? options.query : '';
  const categories = normalizeCategories(options.categories);
  const selected = getElement(elements, options.selectedZ ?? options.selected ?? null);
  const focus = getElement(elements, options.focusZ ?? null);
  const base = { query, categories, selectedZ: selected ? selected.z : null, focusZ: focus ? focus.z : null };
  const withFocus = base.focusZ !== null ? base : { ...base, focusZ: base.selectedZ };
  return reconcileFocus(withFocus, elements);
}

/**
 * Pure state reducer.
 *
 * Actions: SET_QUERY, CLEAR_QUERY, SET_CATEGORIES, TOGGLE_CATEGORY,
 * CLEAR_FILTERS, SELECT, FOCUS, MOVE_FOCUS, RESET.
 */
export function reduceState(state, action, elements = FALLBACK_ELEMENTS) {
  const current = state || createInitialState({ elements });
  const list = elements || FALLBACK_ELEMENTS;
  if (!action || typeof action !== 'object') return current;
  switch (action.type) {
    case 'SET_QUERY': {
      const query = action.query === null || action.query === undefined ? '' : String(action.query);
      if (query === current.query) return current;
      return reconcileFocus({ ...current, query }, list);
    }
    case 'CLEAR_QUERY':
      return current.query === '' ? current : reconcileFocus({ ...current, query: '' }, list);
    case 'SET_CATEGORIES': {
      const categories = normalizeCategories(action.categories);
      return reconcileFocus({ ...current, categories }, list);
    }
    case 'TOGGLE_CATEGORY': {
      const id = normalizeCategory(action.category);
      if (!CATEGORY_ORDER.has(id)) return current;
      const active = new Set(current.categories || []);
      if (active.has(id)) active.delete(id); else active.add(id);
      const categories = normalizeCategories(active);
      return reconcileFocus({ ...current, categories }, list);
    }
    case 'CLEAR_FILTERS': {
      if (current.query === '' && (current.categories || []).length === 0) return current;
      return reconcileFocus({ ...current, query: '', categories: [] }, list);
    }
    case 'SELECT': {
      const element = getElement(list, action.z);
      if (!element) {
        if (action.z === null || action.z === undefined) return current.selectedZ === null ? current : { ...current, selectedZ: null };
        return current;
      }
      const next = { ...current, selectedZ: element.z };
      if (action.focus !== false) next.focusZ = element.z;
      return reconcileFocus(next, list);
    }
    case 'FOCUS': {
      const element = getElement(list, action.z);
      if (!element) return current;
      const matches = getMatches(list, current);
      if (!matches.has(element.z)) return current;
      if (current.focusZ === element.z) return current;
      return { ...current, focusZ: element.z };
    }
    case 'MOVE_FOCUS': {
      const matches = getMatches(list, current);
      const nextZ = moveFocus(list, current.focusZ, action.key, {
        matches,
        ctrlKey: !!action.ctrlKey,
        metaKey: !!action.metaKey,
      });
      if (nextZ === null || nextZ === current.focusZ) return current;
      return { ...current, focusZ: nextZ };
    }
    case 'RESET':
      return createInitialState({ elements: list });
    default:
      return current;
  }
}

// ---------------------------------------------------------------------------
// ElementPicker adapter used by the modal and custom element
// ---------------------------------------------------------------------------

const HTMLElementBase = typeof HTMLElement !== 'undefined' ? HTMLElement : class {
  constructor() { this._attributes = new Map(); }
  setAttribute(name, value) {
    const text = String(value);
    const previous = this._attributes.has(name) ? this._attributes.get(name) : null;
    this._attributes.set(name, text);
    if (typeof this.attributeChangedCallback === 'function' && previous !== text) {
      this.attributeChangedCallback(name, previous, text);
    }
  }
  getAttribute(name) { return this._attributes.has(name) ? this._attributes.get(name) : null; }
  hasAttribute(name) { return this._attributes.has(name); }
  removeAttribute(name) {
    if (!this._attributes.has(name)) return;
    const previous = this._attributes.get(name);
    this._attributes.delete(name);
    if (typeof this.attributeChangedCallback === 'function') this.attributeChangedCallback(name, previous, null);
  }
  addEventListener() {}
  removeEventListener() {}
  dispatchEvent() { return true; }
  appendChild(child) { return child; }
  removeChild(child) { return child; }
};

const OBSERVED_ATTRIBUTES = [
  'theme', 'query', 'categories', 'selected-z', 'insert-on-click', 'hide-legend',
  'compact', 'title', 'subtitle', 'show-brand', 'show-filters', 'initial-selection',
];

function selectDetail(element, meta = {}) {
  return {
    element,
    z: element.z,
    symbol: element.symbol,
    name: element.name,
    atomicWeight: element.atomicWeight ?? element.weight ?? null,
    source: meta.source || 'api',
  };
}

function insertDetail(element, meta = {}) {
  const detail = selectDetail(element, meta);
  return {
    ...detail,
    token: element.symbol,
    latex: `\\ce{${element.symbol}}`,
  };
}

function parseBooleanAttribute(value) {
  return value !== null && value !== undefined && value !== 'false' && value !== '0';
}

/**
 * Controller around the shared ElementPicker component.  It maps the options,
 * methods and events of the historical periodic-table API onto the picker and
 * is returned by mountPeriodicTable(); the custom element below proxies to it.
 */
export class PeriodicTableController {
  constructor(container, options = {}) {
    this.container = typeof container === 'string' ? document.querySelector(container) : container;
    if (!this.container) throw new Error(`PeriodicTable: container not found (${container})`);
    this.options = { ...options };
    this.attributes = new Map();
    this.picker = null;
    this._hideLegend = !!options.hideLegend;
    this._suppressSelect = false;
    this._suppressInsert = false;
    this._mount();
    this._applyInitialAttributes();
  }

  _mount() {
    const options = this.options;
    const pickerOptions = {
      initialSelection: options.selectedZ ?? options.initialSelection ?? null,
      initialQuery: options.query ?? '',
      showFilters: options.hideLegend ? false : options.showFilters !== false,
      insertOnActivate: options.insertOnClick === false ? false : options.insertOnActivate !== false,
      onSelect: (element, meta) => {
        this.lastSelected = element;
        const detail = selectDetail(element, meta);
        if (!this._suppressSelect && typeof options.onSelect === 'function') options.onSelect(detail);
        if (!this._suppressSelect) this._emit('element-select', detail);
      },
      onInsert: (element, meta) => {
        this.lastInserted = element;
        const detail = insertDetail(element, meta);
        if (this._suppressInsert) return;
        let proceed = true;
        if (typeof options.onInsert === 'function') proceed = options.onInsert(detail) !== false;
        if (proceed) this._emit('element-insert', detail, { cancelable: true });
      },
    };
    for (const key of ['title', 'subtitle', 'showBrand', 'compact', 'insertLabel']) {
      if (options[key] !== undefined) pickerOptions[key] = options[key];
    }
    this.picker = createElementPicker(this.container, pickerOptions);
    return this.picker;
  }

  _applyInitialAttributes() {
    for (const [name, value] of this.attributes) this._applyAttribute(name, value);
  }

  _applyAttribute(name, value) {
    const picker = this.picker;
    if (!picker) return;
    if (name === 'query') picker.setFilters({ query: value ?? '' });
    else if (name === 'categories') {
      const categories = normalizeCategories(value);
      picker.setFilters({ category: categories[0] || '' });
    } else if (name === 'selected-z' || name === 'initial-selection') {
      if (value !== null && value !== undefined && value !== '') this.selectElement(value, { emit: false });
    } else if (name === 'insert-on-click') {
      picker.options.insertOnActivate = parseBooleanAttribute(value);
    } else if (name === 'hide-legend' || name === 'show-filters') {
      const filters = picker.root && typeof picker.root.querySelector === 'function'
        ? picker.root.querySelector('.ep-filters') : null;
      const hide = name === 'hide-legend' ? value !== null : value === 'false';
      if (name === 'hide-legend') this._hideLegend = hide;
      if (filters) filters.hidden = hide;
    } else if (name === 'theme') {
      if (value === null) picker.root.removeAttribute('data-theme');
      else picker.root.setAttribute('data-theme', value);
    }
  }

  _emit(type, detail, { cancelable = false } = {}) {
    if (typeof CustomEvent !== 'function') return true;
    const event = new CustomEvent(type, { detail, bubbles: true, composed: true, cancelable });
    return this.container.dispatchEvent(event);
  }

  // Event listeners attach to the mount container, where events are dispatched.
  addEventListener(type, listener, options) {
    this.container.addEventListener(type, listener, options);
    return this;
  }

  removeEventListener(type, listener, options) {
    this.container.removeEventListener(type, listener, options);
    return this;
  }

  dispatchEvent(event) { return this.container.dispatchEvent(event); }

  // Attribute-style API so the controller can stand in for the old element.
  setAttribute(name, value) {
    this.attributes.set(name, String(value));
    this._applyAttribute(name, String(value));
    return this;
  }

  getAttribute(name) { return this.attributes.has(name) ? this.attributes.get(name) : null; }

  hasAttribute(name) { return this.attributes.has(name); }

  removeAttribute(name) {
    if (this.attributes.has(name)) this.attributes.delete(name);
    if (name === 'hide-legend' || name === 'show-filters') this._applyAttribute(name, null);
    else if (name === 'theme') this._applyAttribute(name, null);
    return this;
  }

  get elements() { return FALLBACK_ELEMENTS; }

  set elements(_source) { /* the modal always shows the canonical 118-element table */ }

  get selectedZ() { return this.picker?.selected?.z ?? null; }

  set selectedZ(z) { this.selectElement(z, { emit: false }); }

  get selectedElement() { return this.picker?.selected ?? null; }

  get insertOnClick() { return this.picker ? this.picker.options.insertOnActivate !== false : true; }

  set insertOnClick(value) { if (this.picker) this.picker.options.insertOnActivate = !!value; }

  get hideLegend() { return this._hideLegend; }

  set hideLegend(value) {
    this._hideLegend = !!value;
    const filters = this.picker?.root?.querySelector?.('.ep-filters');
    if (filters) filters.hidden = this._hideLegend;
  }

  get query() { return this.getState().query; }

  set query(value) { this.setQuery(value ?? ''); }

  getState() {
    const filters = this.picker ? this.picker.getFilters() : { query: '', category: '' };
    return {
      query: filters.query || '',
      categories: filters.category ? [filters.category] : [],
      selectedZ: this.selectedZ,
      focusZ: this.picker?.activeZ ?? this.picker?.selected?.z ?? null,
    };
  }

  selectElement(z, { emit = true } = {}) {
    const picker = this.picker;
    if (!picker) return null;
    const previous = this._suppressSelect;
    this._suppressSelect = !emit;
    try {
      return picker.select(z);
    } finally {
      this._suppressSelect = previous;
    }
  }

  insertElement(z) {
    const picker = this.picker;
    if (!picker) return null;
    return picker.activate(z);
  }

  focusElement(z) {
    const picker = this.picker;
    if (!picker) return null;
    return picker.select(z, { focus: true });
  }

  setQuery(query) {
    if (!this.picker) return this;
    this.picker.setFilters({ query: query ?? '' });
    return this;
  }

  setCategories(categories) {
    if (!this.picker) return this;
    const ids = normalizeCategories(categories);
    this.picker.setFilters({ category: ids[0] || '' });
    return this;
  }

  toggleCategory(category) {
    if (!this.picker) return this;
    const id = normalizeCategory(category);
    if (!CATEGORY_ORDER.has(id)) return this;
    const active = this.picker.getFilters().category === id ? '' : id;
    this.picker.setFilters({ category: active });
    return this;
  }

  clearFilters() {
    if (!this.picker) return this;
    this.picker.clearFilters();
    return this;
  }

  reset() {
    if (!this.picker) return this;
    this.picker.clearFilters();
    this._suppressSelect = true;
    try {
      this.picker.clearSelection();
    } finally {
      this._suppressSelect = false;
    }
    return this;
  }

  focusGrid() { this.picker?.focusGrid(); return this; }
  focusSearch() { this.picker?.focusSearch(); return this; }
  openSeries(id) { return this.picker ? this.picker.openSeries(id) : null; }

  destroy() {
    if (this.picker) this.picker.destroy();
    this.picker = null;
  }
}

/** Mount the shared periodic-table component and return its controller. */
export function mountPeriodicTable(container, options = {}) {
  return new PeriodicTableController(container, options);
}

/** Custom element wrapper around the same controller. */
export class FormularlyPeriodicTable extends HTMLElementBase {
  static get observedAttributes() { return OBSERVED_ATTRIBUTES; }

  constructor() {
    super();
    this.controller = null;
    this._options = {};
  }

  connectedCallback() {
    if (this.controller) return;
    this.controller = new PeriodicTableController(this, this._options);
    for (const name of OBSERVED_ATTRIBUTES) {
      const value = this.getAttribute(name);
      if (value !== null && value !== undefined) this.controller.setAttribute(name, value);
    }
  }

  disconnectedCallback() {
    if (this.controller) {
      this.controller.destroy();
      this.controller = null;
    }
  }

  attributeChangedCallback(name, oldValue, newValue) {
    if (!this.controller || oldValue === newValue) return;
    if (newValue === null) this.controller.removeAttribute(name);
    else this.controller.setAttribute(name, newValue);
  }

  _requireController() {
    if (!this.controller) this.connectedCallback();
    return this.controller;
  }

  get picker() { return this._requireController()?.picker ?? null; }
  get elements() { return FALLBACK_ELEMENTS; }
  get selectedZ() { return this._requireController()?.selectedZ ?? null; }
  set selectedZ(z) { this._requireController().selectedZ = z; }
  get selectedElement() { return this._requireController()?.selectedElement ?? null; }
  get insertOnClick() { return this._requireController()?.insertOnClick ?? true; }
  set insertOnClick(value) { if (this.controller) this.controller.insertOnClick = value; }
  get hideLegend() { return this._requireController()?.hideLegend ?? false; }
  set hideLegend(value) { this._requireController().hideLegend = value; }
  get query() { return this._requireController()?.query ?? ''; }
  set query(value) { this._requireController().query = value; }

  getState() { return this._requireController().getState(); }
  selectElement(z, options) { return this._requireController().selectElement(z, options); }
  insertElement(z) { return this._requireController().insertElement(z); }
  focusElement(z) { return this._requireController().focusElement(z); }
  setQuery(query) { this._requireController().setQuery(query); return this; }
  setCategories(categories) { this._requireController().setCategories(categories); return this; }
  toggleCategory(category) { this._requireController().toggleCategory(category); return this; }
  clearFilters() { this._requireController().clearFilters(); return this; }
  reset() { this._requireController().reset(); return this; }
  focusGrid() { this._requireController().focusGrid(); return this; }
  focusSearch() { this._requireController().focusSearch(); return this; }
}

export function definePeriodicTable(tagName = 'formularly-periodic-table') {
  if (typeof customElements === 'undefined' || typeof HTMLElement === 'undefined') return false;
  if (customElements.get(tagName)) return false;
  customElements.define(tagName, FormularlyPeriodicTable);
  return true;
}

if (typeof customElements !== 'undefined' && typeof HTMLElement !== 'undefined') {
  definePeriodicTable();
}

export default {
  PERIODIC_TABLE_META,
  PERIODIC_TABLE_ELEMENTS,
  FALLBACK_ELEMENTS,
  CATEGORIES,
  PLACEHOLDERS,
  GRID_COLUMNS,
  TOTAL_ROWS,
  normalizeElement,
  normalizeElements,
  normalizeCategory,
  normalizeCategories,
  categoryLabel,
  getElement,
  searchElements,
  filterElements,
  matchesQuery,
  categoryCounts,
  formatAtomicWeight,
  formatElectronConfiguration,
  formatElectronConfigurationHTML,
  formatOxidationStates,
  formatElectronegativity,
  formatState,
  elementAriaLabel,
  gridPosition,
  moveFocus,
  typeAheadMatch,
  createInitialState,
  reduceState,
  reconcileFocus,
  getMatches,
  PeriodicTableController,
  FormularlyPeriodicTable,
  definePeriodicTable,
  mountPeriodicTable,
};
