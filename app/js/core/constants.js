/**
 * CODATA 2018 and 2022 physical constants with exact rational values.
 *
 * Values come from the NIST CODATA recommended values (see codata-data.js).
 * Measurements carry their standard uncertainty in the same unit; defining
 * constants and exact derived constants have uncertainty null. Exact constants
 * whose decimal expansion does not terminate are stored to 40 significant
 * digits (their exact flag is still true, because they follow from the SI
 * definitions).
 *
 * Lookup accepts the constant id, its symbol, its name or an alias, in plain
 * ASCII or Unicode (for example "c", "speed of light", "hbar", "epsilon0").
 */
import { Rational, Quantity, UnitError, parseUnit, formatNumber } from './units.js';
import { CODATA_ROWS, CODATA_SOURCE } from './codata-data.js';

export { CODATA_SOURCE };
export const CODATA_EDITIONS = Object.freeze(['2018', '2022']);
export const DEFAULT_EDITION = '2022';

const GREEK_AND_SCRIPT = {
  'α': 'alpha', 'β': 'beta', 'γ': 'gamma', 'δ': 'delta', 'ε': 'epsilon', 'ζ': 'zeta',
  'η': 'eta', 'θ': 'theta', 'ι': 'iota', 'κ': 'kappa', 'λ': 'lambda', 'μ': 'mu',
  'ν': 'nu', 'ξ': 'xi', 'ο': 'omicron', 'π': 'pi', 'ρ': 'rho', 'σ': 'sigma',
  'τ': 'tau', 'υ': 'upsilon', 'φ': 'phi', 'χ': 'chi', 'ψ': 'psi', 'ω': 'omega',
  'Α': 'alpha', 'Β': 'beta', 'Γ': 'gamma', 'Δ': 'delta', 'Ε': 'epsilon', 'Ζ': 'zeta',
  'Η': 'eta', 'Θ': 'theta', 'Ι': 'iota', 'Κ': 'kappa', 'Λ': 'lambda', 'Μ': 'mu',
  'Ν': 'nu', 'Ξ': 'xi', 'Ο': 'omicron', 'Π': 'pi', 'Ρ': 'rho', 'Σ': 'sigma',
  'Τ': 'tau', 'Υ': 'upsilon', 'Φ': 'phi', 'Χ': 'chi', 'Ψ': 'psi', 'Ω': 'omega',
  '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4', '₅': '5', '₆': '6',
  '₇': '7', '₈': '8', '₉': '9', 'ₑ': 'e', 'ₙ': 'n', 'ₚ': 'p', 'ₘ': 'm',
  '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6',
  '⁷': '7', '⁸': '8', '⁹': '9', '⁻': '-', '⁺': '+', '∞': 'infinity',
  'ħ': 'hbar', 'ℏ': 'hbar', '°': 'degree', '·': ' ', '×': ' ', '−': '-',
};

function looseKey(text) {
  let out = '';
  for (const ch of String(text)) out += GREEK_AND_SCRIPT[ch] ?? ch;
  return out.toLowerCase().replace(/\s+/g, ' ').trim();
}

function compactKey(text) {
  return looseKey(text).replace(/[\s_\-*^/()]+/g, '');
}

function normalizeEdition(options) {
  const edition = typeof options === 'string' ? options : (options?.edition ?? DEFAULT_EDITION);
  const text = String(edition);
  if (!CODATA_EDITIONS.includes(text)) {
    throw new UnitError(`Unknown CODATA edition "${edition}"; available editions: ${CODATA_EDITIONS.join(', ')}`, 'CODATA_EDITION');
  }
  return text;
}

const ROWS_BY_ID = new Map();
const BY_ID = new Map();
const BY_SYMBOL = new Map();
const BY_NAME = new Map();
const BY_LOOSE = new Map();

function addToIndex(map, key, id) {
  if (!key) return;
  let set = map.get(key);
  if (!set) { set = new Set(); map.set(key, set); }
  set.add(id);
}

for (const row of CODATA_ROWS) {
  ROWS_BY_ID.set(row.id, row);
  BY_ID.set(row.id.toLowerCase(), row.id);
  if (row.symbol) addToIndex(BY_SYMBOL, row.symbol, row.id);
  addToIndex(BY_NAME, row.name.toLowerCase(), row.id);
  addToIndex(BY_NAME, row.id.toLowerCase(), row.id);
  for (const alias of row.aliases ?? []) addToIndex(BY_NAME, alias.toLowerCase(), row.id);
  if (row.symbol) addToIndex(BY_LOOSE, compactKey(row.symbol), row.id);
  addToIndex(BY_LOOSE, compactKey(row.name), row.id);
  addToIndex(BY_LOOSE, compactKey(row.id), row.id);
  for (const alias of row.aliases ?? []) addToIndex(BY_LOOSE, compactKey(alias), row.id);
}

function resolveId(query) {
  if (query === undefined || query === null) throw new UnitError('A constant name or symbol is required', 'CONSTANT_LOOKUP');
  const text = String(query).trim();
  if (!text) throw new UnitError('A constant name or symbol is required', 'CONSTANT_LOOKUP');
  if (BY_ID.has(text.toLowerCase())) return BY_ID.get(text.toLowerCase());
  const exactSymbols = BY_SYMBOL.get(text);
  if (exactSymbols) {
    if (exactSymbols.size === 1) return [...exactSymbols][0];
    throw new UnitError(`Ambiguous constant symbol "${query}": ${[...exactSymbols].join(', ')}`, 'CONSTANT_AMBIGUOUS');
  }
  const byName = BY_NAME.get(text.toLowerCase());
  if (byName && byName.size === 1) return [...byName][0];
  if (byName && byName.size > 1) {
    throw new UnitError(`Ambiguous constant name "${query}": ${[...byName].join(', ')}`, 'CONSTANT_AMBIGUOUS');
  }
  // Case-insensitive symbol match when unambiguous.
  const lowerSymbols = new Set();
  for (const [symbol, ids] of BY_SYMBOL.entries()) {
    if (symbol.toLowerCase() === text.toLowerCase()) for (const id of ids) lowerSymbols.add(id);
  }
  if (lowerSymbols.size === 1) return [...lowerSymbols][0];
  if (lowerSymbols.size > 1) {
    throw new UnitError(`Ambiguous constant symbol "${query}": ${[...lowerSymbols].join(', ')}`, 'CONSTANT_AMBIGUOUS');
  }
  const loose = BY_LOOSE.get(compactKey(text));
  if (loose && loose.size === 1) return [...loose][0];
  if (loose && loose.size > 1) {
    throw new UnitError(`Ambiguous constant name "${query}": ${[...loose].join(', ')}`, 'CONSTANT_AMBIGUOUS');
  }
  throw new UnitError(`Unknown physical constant: "${query}"`, 'UNKNOWN_CONSTANT', { query: text });
}

function buildResult(row, edition) {
  const entry = row.values[edition];
  if (!entry) throw new UnitError(`Constant "${row.id}" has no value for edition ${edition}`, 'CODATA_EDITION');
  const value = Rational.fromString(entry.value);
  const uncertainty = entry.uncertainty === null || entry.uncertainty === undefined
    ? null
    : Rational.fromString(entry.uncertainty);
  const unitObject = parseUnit(row.unit);
  const quantity = new Quantity(value, unitObject);
  quantity.approximate = uncertainty !== null && !uncertainty.isZero();
  return {
    id: row.id,
    symbol: row.symbol,
    name: row.name,
    category: row.category,
    aliases: Object.freeze([...(row.aliases ?? [])]),
    edition,
    unit: row.unit,
    unitObject,
    value,
    valueString: entry.value,
    valueNumber: value.toNumber(),
    uncertainty,
    uncertaintyString: entry.uncertainty ?? null,
    exact: uncertainty === null,
    relativeUncertainty: uncertainty === null ? 0 : uncertainty.div(value).abs().toNumber(),
    quantity,
    source: `CODATA ${edition}`,
  };
}

/** Look up a constant and return its value, uncertainty, unit and Quantity. */
export function getConstant(query, options = {}) {
  const edition = normalizeEdition(options);
  const id = resolveId(query);
  const row = ROWS_BY_ID.get(id);
  return buildResult(row, edition);
}

export function hasConstant(query) {
  try { resolveId(query); return true; } catch { return false; }
}

export function constantQuantity(query, options = {}) {
  return getConstant(query, options).quantity;
}

export function constantValue(query, options = {}) {
  return getConstant(query, options).valueNumber;
}

/** All constants for an edition, optionally restricted to a category. */
export function listConstants(options = {}) {
  const edition = normalizeEdition(options);
  const category = options.category;
  return CODATA_ROWS
    .filter(row => !category || row.category === category)
    .map(row => buildResult(row, edition));
}

export function constantsByCategory(category, options = {}) {
  return listConstants({ ...options, category });
}

/** Substring search over id, name, symbol and aliases. */
export function searchConstants(query, options = {}) {
  const edition = normalizeEdition(options);
  const needle = looseKey(query);
  if (!needle) return listConstants({ edition });
  const needleCompact = compactKey(query);
  return CODATA_ROWS
    .filter(row => {
      const haystacks = [row.id, row.name, row.symbol ?? '', ...(row.aliases ?? [])];
      return haystacks.some(text => {
        const loose = looseKey(text);
        return loose.includes(needle) || compactKey(text).includes(needleCompact);
      });
    })
    .map(row => buildResult(row, edition));
}

/**
 * Format a constant for display, e.g. "299792458 m s^-1" or, with
 * { uncertainty: true }, "6.67430e-11 ± 1.5e-15 m^3 kg^-1 s^-2".
 */
export function formatConstant(query, options = {}) {
  const result = getConstant(query, options);
  const sigfigs = options.sigfigs ?? 12;
  const valueText = formatNumber(result.value, {
    sigfigs,
    format: options.format ?? 'auto',
    rounding: options.rounding ?? 'half-up',
    notation: options.notation ?? 'e',
  });
  let text;
  if (options.uncertainty && result.uncertainty) {
    const uncText = formatNumber(result.uncertainty, {
      sigfigs: Math.min(sigfigs, 4),
      format: options.format ?? 'auto',
      notation: options.notation ?? 'e',
      rounding: 'half-up',
    });
    text = `${valueText} ± ${uncText}`;
  } else {
    text = valueText;
  }
  return result.unit ? `${text} ${result.unit}` : text;
}

/** All constants keyed by id, with both editions available. */
export const PHYSICAL_CONSTANTS = Object.freeze(
  Object.fromEntries(CODATA_ROWS.map(row => [row.id, Object.freeze({
    id: row.id,
    symbol: row.symbol,
    name: row.name,
    category: row.category,
    unit: row.unit,
    aliases: Object.freeze([...(row.aliases ?? [])]),
    values: Object.freeze({
      2018: Object.freeze({ ...row.values['2018'] }),
      2022: Object.freeze({ ...row.values['2022'] }),
    }),
  })])),
);

export default {
  CODATA_EDITIONS,
  DEFAULT_EDITION,
  CODATA_SOURCE,
  PHYSICAL_CONSTANTS,
  getConstant,
  hasConstant,
  constantQuantity,
  constantValue,
  listConstants,
  constantsByCategory,
  searchConstants,
  formatConstant,
};
