/**
 * Empirical and molecular formula calculations for Formularly.
 *
 * Self-contained ES module: no build step, no runtime dependencies, no network
 * access. Atomic weights come from the generated shared table in
 * ./atomic-weights-data.js, so calculations work offline in the browser and in
 * the desktop/Office panes and agree with the Python modules.
 *
 * Public calculation functions return plain JSON-serialisable objects with
 * `ok: true` on success, or `ok: false` with a stable `code` and a readable
 * `error`. `molarMass` and `percentComposition` are convenience accessors that
 * throw FormulaError on invalid input; `analyzeFormula` is the result-object
 * form.
 */

import { ATOMIC_WEIGHTS, ELEMENT_NAMES, RADIOACTIVE_ELEMENTS } from './atomic-weights-data.js';

export { ATOMIC_WEIGHTS, ELEMENT_NAMES, RADIOACTIVE_ELEMENTS };

export const DATA_SOURCE = Object.freeze({
  name: 'CIAAW Abridged Standard Atomic Weights 2024',
  basis: 'IUPAC Atomic Weights 2021 report, with 2024 revisions for Gd, Lu and Zr',
  url: 'https://ciaaw.org/abridged-atomic-weights.htm',
  radioactive_url: 'https://ciaaw.org/radioactive-elements.htm',
  retrieved: '2026-12-21',
  units: 'g/mol',
  license: 'IUPAC/CIAAW recommended scientific reference values; redistribution permitted with attribution to IUPAC/CIAAW.',
  note: 'Conventional abridged values for normal terrestrial materials. Radioactive elements without a standard atomic weight carry a representative mass number of their longest-lived isotope and are flagged radioactive. Hydrogen is quoted as 1.008.',
});


export const WATER_MOLAR_MASS = 2 * ATOMIC_WEIGHTS.H + ATOMIC_WEIGHTS.O;
export const CARBON_DIOXIDE_MOLAR_MASS = ATOMIC_WEIGHTS.C + 2 * ATOMIC_WEIGHTS.O;

const ELEMENT_ALIASES = Object.freeze({
  aluminum: 'Al',
  aluminium: 'Al',
  cesium: 'Cs',
  caesium: 'Cs',
  sulphur: 'S',
  sulfur: 'S',
});

const NAME_TO_SYMBOL = (() => {
  const map = new Map();
  for (const [symbol, name] of Object.entries(ELEMENT_NAMES)) {
    map.set(name.toLowerCase(), symbol);
    map.set(symbol.toLowerCase(), symbol);
  }
  for (const [alias, symbol] of Object.entries(ELEMENT_ALIASES)) map.set(alias, symbol);
  return map;
})();

const UNIT_INFO = Object.freeze({
  '%': { dimension: 'percent', factor: 1, label: '%' },
  percent: { dimension: 'percent', factor: 1, label: '%' },
  percentage: { dimension: 'percent', factor: 1, label: '%' },
  pct: { dimension: 'percent', factor: 1, label: '%' },
  g: { dimension: 'mass', factor: 1, label: 'g' },
  gram: { dimension: 'mass', factor: 1, label: 'g' },
  grams: { dimension: 'mass', factor: 1, label: 'g' },
  mg: { dimension: 'mass', factor: 1e-3, label: 'mg' },
  kg: { dimension: 'mass', factor: 1e3, label: 'kg' },
  mol: { dimension: 'mole', factor: 1, label: 'mol' },
  mole: { dimension: 'mole', factor: 1, label: 'mol' },
  moles: { dimension: 'mole', factor: 1, label: 'mol' },
  mmol: { dimension: 'mole', factor: 1e-3, label: 'mmol' },
  umol: { dimension: 'mole', factor: 1e-6, label: 'µmol' },
  'µmol': { dimension: 'mole', factor: 1e-6, label: 'µmol' },
  'μmol': { dimension: 'mole', factor: 1e-6, label: 'µmol' },
});

const OPTION_KEYS = new Set([
  'unit', 'defaultUnit', 'default_unit', 'tolerance', 'roundingTolerance', 'rounding_tolerance',
  'maxMultiplier', 'max_multiplier', 'allowApproximate', 'allow_approximate', 'molarMass',
  'molar_mass', 'tolerancePercent', 'tolerance_percent', 'maxDenominator', 'max_denominator',
  'isotopeMasses', 'isotope_masses', 'order',
]);

const COMMON_ION_FORMULAS = new Set([
  'NH4', 'H3O', 'OH', 'CN', 'SCN', 'OCN', 'HCO3', 'HSO4', 'HSO3', 'H2PO4', 'HPO4',
  'H2PO3', 'HPO3', 'NO2', 'NO3', 'SO3', 'SO4', 'S2O3', 'S2O4', 'S2O6', 'S2O8', 'CO3',
  'C2O4', 'CrO4', 'Cr2O7', 'MnO4', 'MnO2', 'ClO', 'ClO2', 'ClO3', 'ClO4', 'BrO',
  'BrO3', 'IO3', 'IO4', 'PO3', 'PO4', 'P2O7', 'SiO3', 'AsO4', 'BO3', 'B4O7', 'AlO2',
  'Hg2', 'C2', 'N3',
]);

const SUBSCRIPT_DIGITS = ['₀', '₁', '₂', '₃', '₄', '₅', '₆', '₇', '₈', '₉'];

export class FormulaError extends Error {
  constructor(message, code = 'FORMULA_ERROR', details = {}) {
    super(message);
    this.name = 'FormulaError';
    this.code = code;
    this.details = details;
  }
}

// ---------------------------------------------------------------------------
// Small utilities
// ---------------------------------------------------------------------------

function isPlainObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function hasOwn(object, key) {
  return Object.prototype.hasOwnProperty.call(object, key);
}

function gcd(a, b) {
  let x = Math.abs(Math.round(a));
  let y = Math.abs(Math.round(b));
  while (y) {
    const t = x % y;
    x = y;
    y = t;
  }
  return x || 1;
}

function round9(value) {
  if (!Number.isFinite(value)) return value;
  const sign = value < 0 ? -1 : 1;
  return (sign * Math.floor(Math.abs(value) * 1e9 + 0.5)) / 1e9;
}

/** Fixed-decimal formatting with half-up rounding, trimming trailing zeros. */
function fmt(value, decimals = 4) {
  if (!Number.isFinite(value)) return String(value);
  const negative = value < 0;
  const scale = 10 ** decimals;
  const n = Math.floor(Math.abs(value) * scale + 0.5);
  const intPart = Math.floor(n / scale);
  const frac = n % scale;
  let text = String(intPart);
  if (decimals > 0) {
    const fracText = String(frac).padStart(decimals, '0').replace(/0+$/, '');
    if (fracText) text += `.${fracText}`;
  }
  return `${negative ? '-' : ''}${text}`;
}

function failure(tool, code, error, extra = {}) {
  return { ok: false, tool, code, error, ...extra };
}

function jsonSafe(value) {
  if (value === undefined) return null;
  try {
    return JSON.parse(JSON.stringify(value));
  } catch {
    return String(value);
  }
}

function toFiniteNumber(value, label, code = 'INVALID_VALUE') {
  if (typeof value === 'string' && value.trim() !== '') {
    const n = Number(value);
    if (Number.isFinite(n)) return n;
  }
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  throw new FormulaError(`${label} must be a finite number.`, code);
}

function normalizeOptions(options, input = undefined) {
  const merged = { ...(isPlainObject(options) ? options : {}) };
  if (isPlainObject(input)) {
    for (const [key, value] of Object.entries(input)) {
      if (OPTION_KEYS.has(key) && merged[key] === undefined) merged[key] = value;
    }
  }
  const pick = (...keys) => {
    for (const key of keys) {
      if (merged[key] !== undefined && merged[key] !== null) return merged[key];
    }
    return undefined;
  };
  const numberOr = (value, fallback) => {
    if (value === undefined || value === null || value === '') return fallback;
    const n = Number(value);
    return Number.isFinite(n) ? n : fallback;
  };
  const integerOr = (value, fallback) => {
    const n = numberOr(value, fallback);
    return Math.max(1, Math.round(n));
  };
  const boolOr = (value, fallback) => {
    if (value === undefined || value === null) return fallback;
    if (typeof value === 'boolean') return value;
    if (typeof value === 'string') return !['false', '0', 'no', 'off'].includes(value.toLowerCase());
    return Boolean(value);
  };
  const rawMolar = pick('molarMass', 'molar_mass');
  return {
    unit: pick('unit', 'defaultUnit', 'default_unit') ?? null,
    tolerance: Math.max(0, numberOr(pick('tolerance', 'roundingTolerance', 'rounding_tolerance'), 0.05)),
    maxMultiplier: integerOr(pick('maxMultiplier', 'max_multiplier'), 20),
    allowApproximate: boolOr(pick('allowApproximate', 'allow_approximate'), false),
    molarMass: rawMolar === undefined || rawMolar === null || rawMolar === '' ? null : Number(rawMolar),
    tolerancePercent: Math.max(0, numberOr(pick('tolerancePercent', 'tolerance_percent'), 2.0)),
    maxDenominator: integerOr(pick('maxDenominator', 'max_denominator'), 4),
    isotopeMasses: pick('isotopeMasses', 'isotope_masses') ?? null,
    order: pick('order') ?? null,
  };
}

// ---------------------------------------------------------------------------
// Formula parsing
// ---------------------------------------------------------------------------

function stripLatexWrapper(text) {
  let out = String(text ?? '').trim();
  if (out.startsWith('$') && out.endsWith('$')) out = out.slice(1, -1).trim();
  let changed = true;
  while (changed) {
    changed = false;
    const match = out.match(/^\\(?:ce|pu|mathrm|text|mathbf|mathit)\{([\s\S]*)\}$/);
    if (match) {
      out = match[1].trim();
      changed = true;
    }
  }
  out = out.replace(/\\cdot\b/g, '·').replace(/\\cdots\b/g, '·');
  return out;
}

function resolveElementSymbol(token) {
  const raw = String(token ?? '').trim();
  if (!raw) throw new FormulaError('Element symbol is empty.', 'EMPTY_ELEMENT');
  if (hasOwn(ATOMIC_WEIGHTS, raw)) return raw;
  const lower = raw.toLowerCase();
  if (NAME_TO_SYMBOL.has(lower)) return NAME_TO_SYMBOL.get(lower);
  const capped = raw[0].toUpperCase() + raw.slice(1).toLowerCase();
  if (hasOwn(ATOMIC_WEIGHTS, capped)) return capped;
  throw new FormulaError(`Unknown element "${raw}".`, 'UNKNOWN_ELEMENT', { element: raw });
}

function isSingleElementPrefix(prefix) {
  const stripped = String(prefix).replace(/^\d+/, '');
  return /^[A-Z][a-z]?$/.test(stripped) && hasOwn(ATOMIC_WEIGHTS, stripped);
}

function extractCharge(input) {
  let s = input;
  let charge = 0;
  let match;

  // Fe^2+, Fe^{2+}, Fe^+, MnO4^-, SO4^{2-}, Fe^{+2}
  match = s.match(/\^(?:\{(\d*)([+\-−])\}|(\d*)([+\-−]))$/);
  if (match) {
    const digits = match[1] ?? match[3] ?? '';
    const sign = (match[2] ?? match[4]) === '+' ? 1 : -1;
    charge = sign * (digits ? parseInt(digits, 10) : 1);
    return { body: s.slice(0, match.index), charge, explicit: true };
  }
  match = s.match(/\^\{\s*([+\-−])\s*(\d+)\s*\}$/) || s.match(/\^([+\-−])(\d+)$/);
  if (match) {
    const sign = match[1] === '+' ? 1 : -1;
    charge = sign * parseInt(match[2], 10);
    return { body: s.slice(0, match.index), charge, explicit: true };
  }

  // Fe+3 / SO4-2 style (sign before magnitude)
  match = s.match(/([+\-−])(\d+)$/);
  if (match) {
    const sign = match[1] === '+' ? 1 : -1;
    charge = sign * parseInt(match[2], 10);
    return { body: s.slice(0, match.index), charge, explicit: true };
  }

  // Trailing sign: NH4+, Fe3+, [Fe(CN)6]3-, SO42-, Cr2O72-
  match = s.match(/([+\-−])$/);
  if (match) {
    const sign = match[1] === '+' ? 1 : -1;
    let body = s.slice(0, match.index);
    let magnitude = 1;
    const digits = body.match(/^(.*?)(\d+)$/);
    if (digits) {
      const prefix = digits[1];
      const count = digits[2];
      // A complete known ion or single element keeps the digits as subscripts
      // (NH4+, NO3-, ClO4-, SO42- is handled below because SO42 is not a known ion).
      const fullKnown = COMMON_ION_FORMULAS.has(prefix + count) || isSingleElementPrefix(prefix + count);
      let chargeDigits = false;
      if (!fullKnown) {
        const tryOne = count.slice(-1);
        const prefixOne = prefix + count.slice(0, -1);
        const tryTwo = count.slice(-2);
        const prefixTwo = prefix + count.slice(0, -2);
        if (prefixOne.endsWith(')') || prefixOne.endsWith(']')) {
          chargeDigits = true;
          body = prefixOne;
          magnitude = parseInt(tryOne, 10);
        } else if (isSingleElementPrefix(prefixOne) && tryOne !== '0') {
          chargeDigits = true;
          body = prefixOne;
          magnitude = parseInt(tryOne, 10);
        } else if (COMMON_ION_FORMULAS.has(prefixOne.replace(/^\d+/, '')) && tryOne !== '0') {
          chargeDigits = true;
          body = prefixOne;
          magnitude = parseInt(tryOne, 10);
        } else if (count.length >= 2) {
          const lastTwo = tryTwo;
          if (prefixTwo.endsWith(')') || prefixTwo.endsWith(']')) {
            chargeDigits = true;
            body = prefixTwo;
            magnitude = parseInt(lastTwo, 10);
          } else if (isSingleElementPrefix(prefixTwo) && lastTwo[0] !== '0') {
            chargeDigits = true;
            body = prefixTwo;
            magnitude = parseInt(lastTwo, 10);
          } else if (COMMON_ION_FORMULAS.has(prefixTwo.replace(/^\d+/, '')) && lastTwo[0] !== '0') {
            chargeDigits = true;
            body = prefixTwo;
            magnitude = parseInt(lastTwo, 10);
          }
        }
      }
      if (!chargeDigits) { body = prefix + count; magnitude = 1; }
    }
    return { body, charge: sign * magnitude, explicit: true };
  }
  return { body: s, charge: 0, explicit: false };
}

function splitHydrateComponents(body) {
  const parts = [];
  let depth = 0;
  let start = 0;
  for (let i = 0; i < body.length; i++) {
    const ch = body[i];
    if (ch === '(' || ch === '[') depth++;
    else if (ch === ')' || ch === ']') depth = Math.max(0, depth - 1);
    else if (depth === 0 && (ch === '·' || ch === '⋅' || ch === '.' || ch === '*')) {
      parts.push(body.slice(start, i));
      start = i + 1;
    }
  }
  parts.push(body.slice(start));
  return parts;
}

function parseGroupString(text, options, ctx) {
  let i = 0;
  const n = text.length;

  const readNumber = () => {
    let j = i;
    while (j < n && /[0-9]/.test(text[j])) j++;
    if (j === i) return null;
    const value = parseInt(text.slice(i, j), 10);
    i = j;
    return value;
  };

  const parseSequence = (closing) => {
    const counts = {};
    const add = (symbol, count) => {
      counts[symbol] = (counts[symbol] || 0) + count;
    };
    while (i < n) {
      const ch = text[i];
      if (closing) {
        if (ch === closing) {
          i++;
          return counts;
        }
        if (ch === ')' || ch === ']') {
          throw new FormulaError(`Mismatched bracket "${ch}" in formula "${text}".`, 'BRACKET_MISMATCH');
        }
      } else if (ch === ')' || ch === ']') {
        throw new FormulaError(`Unexpected "${ch}" in formula "${text}".`, 'BRACKET_MISMATCH');
      }

      if (ch === '(' || ch === '[') {
        const close = ch === '(' ? ')' : ']';
        i++;
        const inner = parseSequence(close);
        const mult = readNumber();
        const m = mult === null ? 1 : mult;
        if (m <= 0) throw new FormulaError('Group multiplier must be a positive integer.', 'INVALID_COUNT');
        for (const [symbol, count] of Object.entries(inner)) add(symbol, count * m);
        continue;
      }

      if (ch === '^') {
        const rest = text.slice(i);
        const iso = rest.match(/^\^\s*(?:\{\s*(\d+)\s*\}|(\d+))(?:\s*_\s*(?:\{\s*(\d+)\s*\}|(\d+)))?\s*([A-Z][a-z]?)/);
        if (!iso) throw new FormulaError(`Invalid isotope prefix in formula "${text}".`, 'INVALID_ISOTOPE');
        const massNumber = parseInt(iso[1] ?? iso[2], 10);
        let symbol = iso[5];
        if (!hasOwn(ATOMIC_WEIGHTS, symbol)) {
          if (symbol.length === 2 && hasOwn(ATOMIC_WEIGHTS, symbol[0])) symbol = symbol[0];
          else throw new FormulaError(`Unknown element "${symbol}".`, 'UNKNOWN_ELEMENT', { element: symbol });
        }
        i += iso[0].length;
        const mult = readNumber();
        const m = mult === null ? 1 : mult;
        if (m <= 0) throw new FormulaError('Isotope count must be a positive integer.', 'INVALID_COUNT');
        add(symbol, m);
        ctx.isotopes.push({ element: symbol, mass_number: massNumber, count: m });
        const source = options.isotopeMasses || options.isotope_masses || null;
        const custom = source && (source[massNumber] ?? source[String(massNumber)]);
        if (custom !== undefined && custom !== null && Number.isFinite(Number(custom))) {
          ctx.customWeights[symbol] = Number(custom);
        } else {
          ctx.warnings.push(`Isotope ${massNumber}${symbol}: no isotope mass supplied; standard atomic weight used.`);
        }
        continue;
      }

      const elementMatch = text.slice(i).match(/^([A-Z][a-z]?)/);
      if (elementMatch) {
        let symbol = elementMatch[1];
        if (!hasOwn(ATOMIC_WEIGHTS, symbol)) {
          if (symbol.length === 2 && hasOwn(ATOMIC_WEIGHTS, symbol[0])) symbol = symbol[0];
          else throw new FormulaError(`Unknown element symbol "${symbol}" in formula "${text}".`, 'UNKNOWN_ELEMENT', { element: symbol, position: i });
        }
        i += symbol.length;
        const mult = readNumber();
        const m = mult === null ? 1 : mult;
        if (m <= 0) throw new FormulaError(`Subscript for ${symbol} must be a positive integer.`, 'INVALID_COUNT');
        add(symbol, m);
        continue;
      }

      if (/[a-z]/.test(ch)) {
        throw new FormulaError(`Unexpected lowercase "${ch}" in formula "${text}".`, 'INVALID_CHARACTER', { character: ch, position: i });
      }
      throw new FormulaError(`Unexpected character "${ch}" in formula "${text}".`, 'INVALID_CHARACTER', { character: ch, position: i });
    }
    if (closing) throw new FormulaError(`Missing closing "${closing}" in formula "${text}".`, 'BRACKET_MISMATCH');
    return counts;
  };

  return parseSequence(null);
}

function weightFor(symbol, customWeights) {
  if (customWeights && customWeights[symbol] !== undefined) return customWeights[symbol];
  return ATOMIC_WEIGHTS[symbol];
}

function massOfCounts(counts, customWeights = null) {
  let total = 0;
  for (const [symbol, count] of Object.entries(counts)) total += count * weightFor(symbol, customWeights);
  return total;
}

function formatCharge(charge) {
  if (!charge) return '';
  const sign = charge > 0 ? '+' : '-';
  const magnitude = Math.abs(charge);
  return magnitude === 1 ? `^${sign}` : `^${magnitude}${sign}`;
}

function orderSymbols(symbols, mode = 'preserve') {
  const unique = [];
  for (const symbol of symbols) if (!unique.includes(symbol)) unique.push(symbol);
  if (mode === 'hill') {
    if (unique.includes('C')) {
      const rest = unique.filter(s => s !== 'C' && s !== 'H').sort();
      return ['C', ...(unique.includes('H') ? ['H'] : []), ...rest];
    }
    return [...unique].sort();
  }
  if (mode === 'empirical') {
    if (unique.includes('C') && unique.includes('H')) {
      const rest = unique.filter(s => s !== 'C' && s !== 'H').sort();
      return ['C', 'H', ...rest];
    }
    return unique;
  }
  return unique;
}

/** Format a symbol -> count map as a molecular formula. */
export function formatFormula(counts, options = {}) {
  options = options || {};
  if (!isPlainObject(counts) && !(counts instanceof Map)) {
    throw new FormulaError('formatFormula expects a symbol-to-count object.', 'INVALID_INPUT');
  }
  const entries = counts instanceof Map ? [...counts.entries()] : Object.entries(counts);
  const clean = entries.filter(([, value]) => value !== 0);
  for (const [symbol, value] of clean) {
    if (!hasOwn(ATOMIC_WEIGHTS, symbol)) throw new FormulaError(`Unknown element "${symbol}".`, 'UNKNOWN_ELEMENT');
    if (!Number.isFinite(value) || value < 0) throw new FormulaError(`Invalid count for ${symbol}.`, 'INVALID_COUNT');
    if (Math.abs(value - Math.round(value)) > 1e-9) throw new FormulaError(`Count for ${symbol} must be a whole number.`, 'INVALID_COUNT');
  }
  const map = new Map(clean.map(([symbol, value]) => [symbol, Math.round(value)]));
  const mode = options.order || 'preserve';
  const ordered = orderSymbols([...map.keys()], mode);
  return ordered.map(symbol => {
    const count = map.get(symbol);
    return count === 1 ? symbol : `${symbol}${count}`;
  }).join('');
}

/**
 * Typeset a formula with Unicode subscripts and superscript charges.
 * Digits at the start of a hydrate component stay as coefficients
 * (CuSO4·5H2O -> CuSO₄·5H₂O).
 */
export function formatFormulaUnicode(formulaOrCounts) {
  const text = typeof formulaOrCounts === 'string' ? formulaOrCounts : formatFormula(formulaOrCounts);
  const superscripts = ['⁰', '¹', '²', '³', '⁴', '⁵', '⁶', '⁷', '⁸', '⁹'];
  let out = '';
  let inCharge = false;
  let atComponentStart = true;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (ch === '^') {
      inCharge = true;
      continue;
    }
    if (inCharge) {
      if (/[0-9]/.test(ch)) { out += superscripts[Number(ch)]; continue; }
      if (ch === '+') { out += '⁺'; continue; }
      if (ch === '-' || ch === '−') { out += '⁻'; continue; }
      inCharge = false;
    }
    if (/[0-9]/.test(ch)) {
      out += atComponentStart ? ch : SUBSCRIPT_DIGITS[Number(ch)];
      continue;
    }
    out += ch;
    atComponentStart = ch === '·' || ch === '⋅' || ch === '*';
  }
  return out;
}

/** Wrap a formula string for the editor's chemistry renderer. */
export function toLatex(formula) {
  return `\\ce{${String(formula ?? '').trim()}}`;
}

function percentCompositionFromCounts(counts, customWeights = null) {
  const total = massOfCounts(counts, customWeights);
  if (!(total > 0)) return [];
  return Object.entries(counts).map(([symbol, count]) => {
    const mass = count * weightFor(symbol, customWeights);
    return {
      symbol,
      count,
      mass: round9(mass),
      percent: round9((mass / total) * 100),
    };
  });
}

function parseFormulaDetailed(formula, options = {}) {
  options = options || {};
  const original = String(formula ?? '').trim();
  if (!original) throw new FormulaError('Enter a chemical formula.', 'EMPTY_FORMULA');
  let cleaned = stripLatexWrapper(original).replace(/\s+/g, '');
  if (!cleaned) throw new FormulaError('Enter a chemical formula.', 'EMPTY_FORMULA');

  const phases = [];
  cleaned = cleaned.replace(/\((s|l|g|aq|cr|am)\)/g, (match, phase) => {
    phases.push(phase);
    return '';
  });
  if (!cleaned) throw new FormulaError('Enter a chemical formula.', 'EMPTY_FORMULA');

  const { body, charge } = extractCharge(cleaned);
  if (!body) throw new FormulaError('Enter a chemical formula.', 'EMPTY_FORMULA');

  const parts = splitHydrateComponents(body);
  const ctx = { isotopes: [], warnings: [], customWeights: {} };
  const totals = {};
  const components = [];

  for (const rawPart of parts) {
    if (!rawPart) throw new FormulaError(`Empty component in formula "${original}".`, 'INVALID_FORMULA');
    let part = rawPart;
    let multiplier = 1;
    const multMatch = part.match(/^(\d+)(?=[A-Z(\[^])/);
    if (multMatch) {
      multiplier = parseInt(multMatch[1], 10);
      part = part.slice(multMatch[0].length);
    }
    if (!part) throw new FormulaError(`Empty component in formula "${original}".`, 'INVALID_FORMULA');
    const counts = parseGroupString(part, options, ctx);
    if (Object.keys(counts).length === 0) {
      throw new FormulaError(`No elements found in component "${part}".`, 'INVALID_FORMULA');
    }
    for (const [symbol, count] of Object.entries(counts)) {
      totals[symbol] = (totals[symbol] || 0) + count * multiplier;
    }
    const baseMass = massOfCounts(counts, ctx.customWeights);
    components.push({
      formula: part,
      multiplier,
      counts,
      mass: baseMass * multiplier,
    });
  }

  const molarMass = massOfCounts(totals, ctx.customWeights);
  const canonical = body.replace(/[.⋅*]/g, '·') + formatCharge(charge);

  let hydrate = null;
  if (components.length > 1) {
    const isWater = c => {
      const keys = Object.keys(c.counts);
      return keys.length === 2 && c.counts.H === 2 && c.counts.O === 1;
    };
    const waterComponents = components.filter(isWater);
    const saltComponents = components.filter(c => !isWater(c));
    const waterMass = waterComponents.reduce((sum, c) => sum + c.mass, 0);
    hydrate = {
      components: components.map(c => ({
        formula: c.formula,
        multiplier: c.multiplier,
        molar_mass: round9(c.mass),
      })),
      anhydrous_formula: saltComponents.length
        ? formatFormula(saltComponents[0].counts, { order: 'preserve' })
        : null,
      salt_coefficient: saltComponents.length ? saltComponents[0].multiplier : null,
      water_coefficient: waterComponents.reduce((sum, c) => sum + c.multiplier, 0),
      water_mass: round9(waterMass),
      water_percent: round9((waterMass / molarMass) * 100),
    };
  }

  return {
    input: original,
    formula: cleaned,
    formula_canonical: canonical,
    counts: totals,
    charge,
    phases,
    molar_mass: molarMass,
    components,
    hydrate,
    isotopes: ctx.isotopes,
    warnings: ctx.warnings,
    customWeights: ctx.customWeights,
  };
}

/** Full formula analysis as a JSON-ready result object. */
export function analyzeFormula(formula, options = {}) {
  try {
    const info = parseFormulaDetailed(formula, options);
    const countText = Object.entries(info.counts).map(([symbol, count]) => `${symbol}${count}`).join(' ');
    const massTerms = Object.entries(info.counts)
      .map(([symbol, count]) => (count === 1
        ? `${symbol} ${fmt(weightFor(symbol, info.customWeights), 5)}`
        : `${count} × ${symbol} ${fmt(weightFor(symbol, info.customWeights), 5)}`))
      .join(' + ');
    const steps = [
      {
        rule: 'Parse formula',
        detail: `${info.formula_canonical} → ${countText}${info.charge ? ` (charge ${info.charge > 0 ? '+' : ''}${info.charge})` : ''}`,
      },
      { rule: 'Atomic weights', detail: massTerms },
      { rule: 'Molar mass', detail: `Total = ${fmt(info.molar_mass, 4)} g/mol` },
    ];
    return {
      ok: true,
      tool: 'analyze_formula',
      input: formula,
      formula: info.formula_canonical,
      input_formula: info.formula,
      formula_canonical: info.formula_canonical,
      formula_unicode: formatFormulaUnicode(info.formula_canonical),
      counts: { ...info.counts },
      elements: { ...info.counts },
      charge: info.charge,
      phases: [...info.phases],
      molar_mass: round9(info.molar_mass),
      percent_composition: percentCompositionFromCounts(info.counts, info.customWeights),
      hydrate: info.hydrate,
      isotopes: info.isotopes,
      warnings: [...info.warnings],
      steps,
      summary: `Molar mass of ${info.formula_canonical} is ${fmt(info.molar_mass, 4)} g/mol.`,
      latex: `\\ce{${info.formula_canonical}}`,
    };
  } catch (error) {
    if (error instanceof FormulaError) return failure('analyze_formula', error.code, error.message, error.details);
    return failure('analyze_formula', 'FORMULA_ERROR', error.message || String(error));
  }
}

/** Alias of analyzeFormula for callers that used the older chemistry naming. */
export function parseFormula(formula, options = {}) {
  return analyzeFormula(formula, options);
}

/** Molar mass in g/mol; throws FormulaError on invalid input. */
export function molarMass(formula, options = {}) {
  const info = parseFormulaDetailed(formula, options);
  return round9(info.molar_mass);
}

/** Percent composition by mass; throws FormulaError on invalid input. */
export function percentComposition(formula, options = {}) {
  const info = parseFormulaDetailed(formula, options);
  return percentCompositionFromCounts(info.counts, info.customWeights);
}

// ---------------------------------------------------------------------------
// Composition input normalisation
// ---------------------------------------------------------------------------

function normalizeUnitToken(unit) {
  if (unit === undefined || unit === null || unit === '') return null;
  const raw = String(unit).trim();
  const key = raw === '%' ? '%' : raw.toLowerCase();
  return UNIT_INFO[key] ? key : null;
}

function parseQuantityText(text) {
  const raw = String(text ?? '').trim();
  const match = raw.match(/^([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*([A-Za-z%µμ]*)$/);
  if (!match) throw new FormulaError(`Could not read the quantity "${raw}".`, 'INVALID_INPUT');
  const value = Number(match[1]);
  if (!Number.isFinite(value)) throw new FormulaError(`Could not read the quantity "${raw}".`, 'INVALID_INPUT');
  const rawUnit = match[2] || '';
  if (rawUnit && !normalizeUnitToken(rawUnit)) {
    throw new FormulaError(`Unknown unit "${rawUnit}". Use %, g, mg, kg, mol, mmol or µmol.`, 'UNKNOWN_UNIT', { unit: rawUnit });
  }
  return { value, unit: normalizeUnitToken(rawUnit) };
}

function parseCompositionToken(token) {
  const s = String(token ?? '').trim().replace(/−/g, '-');
  if (!s) return null;
  let match;
  // C: 40.0 %, C = 40, Carbon: 40.0
  match = s.match(/^([A-Za-z][A-Za-z]*)\s*[:=]\s*(.+)$/);
  if (match) {
    const symbol = resolveElementSymbol(match[1]);
    const qty = parseQuantityText(match[2]);
    return { symbol, value: qty.value, unit: qty.unit };
  }
  // C 40.0 %, Carbon 40.0
  match = s.match(/^([A-Za-z][A-Za-z]*)\s+([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?.*)$/);
  if (match) {
    const symbol = resolveElementSymbol(match[1]);
    const qty = parseQuantityText(match[2]);
    return { symbol, value: qty.value, unit: qty.unit };
  }
  // 40.0 % C, 40.0% of Carbon, 40.0 C
  match = s.match(/^([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*([A-Za-z%µμ]*)\s*(?:of\s+)?([A-Za-z][A-Za-z]*)$/);
  if (match) {
    const qty = parseQuantityText(`${match[1]} ${match[2]}`.trim());
    const symbol = resolveElementSymbol(match[3]);
    return { symbol, value: qty.value, unit: qty.unit };
  }
  throw new FormulaError(`Could not read the composition entry "${s}". Use forms like "C 40.0%" or "40.0% C".`, 'INVALID_INPUT');
}

function parseCompositionText(text) {
  const raw = String(text ?? '').trim();
  if (!raw) throw new FormulaError('Enter a composition.', 'EMPTY_INPUT');
  const chunks = raw.split(/[,;\n]+/).map(s => s.trim()).filter(Boolean);
  const entries = [];
  if (chunks.length > 1) {
    for (const chunk of chunks) entries.push(parseCompositionToken(chunk));
    return entries;
  }
  // Single chunk: allow space-separated pairs such as "C 40% H 6.7% O 53.3%".
  const cleaned = raw.replace(/−/g, '-');
  const pattern = /([A-Za-z][A-Za-z]*)\s*[:=]?\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*([A-Za-z%µμ]*)/g;
  let match;
  let consumed = 0;
  while ((match = pattern.exec(cleaned)) !== null) {
    const gap = cleaned.slice(consumed, match.index).trim();
    if (gap && !/^[,;\s]+$/.test(gap)) break;
    const symbol = resolveElementSymbol(match[1]);
    const unitRaw = match[3] || '';
    if (unitRaw && !normalizeUnitToken(unitRaw)) {
      throw new FormulaError(`Unknown unit "${unitRaw}". Use %, g, mg, kg, mol, mmol or µmol.`, 'UNKNOWN_UNIT', { unit: unitRaw });
    }
    entries.push({ symbol, value: Number(match[2]), unit: normalizeUnitToken(unitRaw) });
    consumed = pattern.lastIndex;
  }
  if (entries.length > 1 && cleaned.slice(consumed).trim() === '') return entries;
  return [parseCompositionToken(raw)];
}

function entriesFromArray(array) {
  const entries = [];
  for (const item of array) {
    if (Array.isArray(item)) {
      if (item.length < 2) throw new FormulaError('Each composition row needs an element and a value.', 'INVALID_INPUT');
      const symbol = resolveElementSymbol(item[0]);
      const value = toFiniteNumber(item[1], `Value for ${symbol}`);
      const unit = normalizeUnitToken(item[2]);
      if (item[2] !== undefined && item[2] !== null && item[2] !== '' && !unit) {
        throw new FormulaError(`Unknown unit "${item[2]}".`, 'UNKNOWN_UNIT', { unit: item[2] });
      }
      entries.push({ symbol, value, unit });
    } else if (isPlainObject(item)) {
      const name = item.element ?? item.symbol ?? item.name;
      if (name === undefined) throw new FormulaError('Each composition row needs an element.', 'INVALID_INPUT');
      const symbol = resolveElementSymbol(name);
      let value;
      let unit = normalizeUnitToken(item.unit);
      if (item.value !== undefined) value = toFiniteNumber(item.value, `Value for ${symbol}`);
      else if (item.amount !== undefined) value = toFiniteNumber(item.amount, `Value for ${symbol}`);
      else if (item.mass !== undefined) { value = toFiniteNumber(item.mass, `Mass for ${symbol}`); unit = unit || 'g'; }
      else if (item.percent !== undefined || item.percentage !== undefined) {
        value = toFiniteNumber(item.percent ?? item.percentage, `Percent for ${symbol}`);
        unit = unit || '%';
      } else if (item.moles !== undefined) { value = toFiniteNumber(item.moles, `Moles for ${symbol}`); unit = unit || 'mol'; }
      else throw new FormulaError(`No value supplied for ${symbol}.`, 'INVALID_INPUT');
      if (item.unit !== undefined && !normalizeUnitToken(item.unit)) {
        throw new FormulaError(`Unknown unit "${item.unit}".`, 'UNKNOWN_UNIT', { unit: item.unit });
      }
      entries.push({ symbol, value, unit });
    } else {
      throw new FormulaError('Composition rows must be pairs or objects.', 'INVALID_INPUT');
    }
  }
  return entries;
}

function entriesFromObject(object, defaultUnit = null) {
  const entries = [];
  for (const [key, rawValue] of Object.entries(object)) {
    if (OPTION_KEYS.has(key)) continue;
    const symbol = resolveElementSymbol(key);
    if (isPlainObject(rawValue)) {
      let value;
      let unit = normalizeUnitToken(rawValue.unit ?? defaultUnit);
      if (rawValue.value !== undefined) value = toFiniteNumber(rawValue.value, `Value for ${symbol}`);
      else if (rawValue.percent !== undefined) { value = toFiniteNumber(rawValue.percent, `Percent for ${symbol}`); unit = unit || '%'; }
      else if (rawValue.mass !== undefined) { value = toFiniteNumber(rawValue.mass, `Mass for ${symbol}`); unit = unit || 'g'; }
      else if (rawValue.moles !== undefined) { value = toFiniteNumber(rawValue.moles, `Moles for ${symbol}`); unit = unit || 'mol'; }
      else throw new FormulaError(`No value supplied for ${symbol}.`, 'INVALID_INPUT');
      entries.push({ symbol, value, unit });
    } else {
      entries.push({ symbol, value: toFiniteNumber(rawValue, `Value for ${symbol}`), unit: normalizeUnitToken(defaultUnit) });
    }
  }
  return entries;
}

function normalizeCompositionInput(input, options, depth = 0) {
  if (depth > 4) throw new FormulaError('Composition input is nested too deeply.', 'INVALID_INPUT');
  let rawEntries = [];
  let defaultUnit = options.unit ?? null;
  let echo = input;

  if (typeof input === 'string') {
    const trimmed = input.trim();
    if (!trimmed) throw new FormulaError('Enter a composition.', 'EMPTY_INPUT');
    if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
      let parsed;
      try {
        parsed = JSON.parse(trimmed);
      } catch {
        throw new FormulaError('Could not parse the JSON composition input.', 'INVALID_INPUT');
      }
      return normalizeCompositionInput(parsed, options, depth + 1);
    }
    rawEntries = parseCompositionText(trimmed);
  } else if (Array.isArray(input)) {
    rawEntries = entriesFromArray(input);
  } else if (isPlainObject(input)) {
    const embeddedUnit = normalizeUnitToken(input.unit);
    if (embeddedUnit && !defaultUnit) defaultUnit = embeddedUnit;
    if (input.composition !== undefined) {
      const childOptions = { ...options, unit: defaultUnit };
      return normalizeCompositionInput(input.composition, childOptions, depth + 1);
    }
    if (input.elements !== undefined && !hasOwn(ATOMIC_WEIGHTS, 'elements')) {
      const childOptions = { ...options, unit: defaultUnit };
      return normalizeCompositionInput(input.elements, childOptions, depth + 1);
    }
    if (input.percent !== undefined && isPlainObject(input.percent)) rawEntries = entriesFromObject(input.percent, '%');
    else if (input.mass_percent !== undefined && isPlainObject(input.mass_percent)) rawEntries = entriesFromObject(input.mass_percent, '%');
    else if (input.masses !== undefined && isPlainObject(input.masses)) rawEntries = entriesFromObject(input.masses, defaultUnit || 'g');
    else if (input.moles !== undefined && isPlainObject(input.moles)) rawEntries = entriesFromObject(input.moles, defaultUnit || 'mol');
    else rawEntries = entriesFromObject(input, defaultUnit);
  } else {
    throw new FormulaError('Supply a composition object, array or text.', 'INVALID_INPUT');
  }

  if (rawEntries.length === 0) throw new FormulaError('No elements were supplied.', 'EMPTY_INPUT');

  const explicitUnits = rawEntries.map(e => e.unit).filter(u => u !== null && u !== undefined);
  const explicitDims = new Set(explicitUnits.map(u => UNIT_INFO[u].dimension));
  if (explicitDims.size > 1) {
    throw new FormulaError('Composition entries mix incompatible units. Use one of percent, mass or moles.', 'MIXED_UNITS');
  }

  let chosenDimension = null;
  let chosenUnit = null;
  if (defaultUnit) {
    if (!UNIT_INFO[defaultUnit]) throw new FormulaError(`Unknown unit "${defaultUnit}".`, 'UNKNOWN_UNIT', { unit: defaultUnit });
    chosenDimension = UNIT_INFO[defaultUnit].dimension;
    chosenUnit = defaultUnit;
    if (explicitDims.size === 1 && !explicitDims.has(chosenDimension)) {
      throw new FormulaError('The default unit conflicts with the units written in the composition.', 'MIXED_UNITS');
    }
  } else if (explicitUnits.length > 0) {
    chosenUnit = explicitUnits[0];
    chosenDimension = UNIT_INFO[chosenUnit].dimension;
  } else {
    const sum = rawEntries.reduce((total, entry) => total + entry.value, 0);
    chosenDimension = sum >= 95 && sum <= 105 ? 'percent' : 'mass';
    chosenUnit = chosenDimension === 'percent' ? '%' : 'g';
  }

  const entries = rawEntries.map(entry => {
    const unit = entry.unit ?? chosenUnit;
    const info = UNIT_INFO[unit];
    if (info.dimension !== chosenDimension) {
      throw new FormulaError('Composition entries mix incompatible units. Use one of percent, mass or moles.', 'MIXED_UNITS');
    }
    return {
      symbol: entry.symbol,
      value: entry.value,
      unit,
      dimension: info.dimension,
      factor: info.factor,
    };
  });

  const warnings = [];
  if (chosenDimension === 'percent') {
    const sum = entries.reduce((total, entry) => total + entry.value, 0);
    if (Math.abs(sum - 100) > 0.5) {
      warnings.push(`Percentages sum to ${fmt(sum, 2)}%, not 100%; the ratio between elements is unchanged.`);
    }
  }

  return { entries, dimension: chosenDimension, unit: chosenUnit, warnings, echo };
}

// ---------------------------------------------------------------------------
// Ratio to formula
// ---------------------------------------------------------------------------

function findMultiplier(ratios, tolerance, maxMultiplier) {
  let best = null;
  for (let k = 1; k <= maxMultiplier; k++) {
    const scaled = ratios.map(r => r * k);
    const rounded = scaled.map(v => Math.round(v));
    if (rounded.some(v => v < 1)) continue;
    const maxDeviation = Math.max(...scaled.map((value, index) => Math.abs(value - rounded[index])));
    if (!best || maxDeviation < best.maxDeviation) {
      best = { k, scaled, rounded, maxDeviation };
    }
    if (maxDeviation <= tolerance + 1e-9) {
      return { ok: true, k, scaled, rounded, maxDeviation };
    }
  }
  return { ok: false, k: best ? best.k : 1, scaled: best ? best.scaled : [], rounded: best ? best.rounded : [], maxDeviation: best ? best.maxDeviation : Infinity };
}

function buildEmpiricalResult(entries, dimension, tolerance, maxMultiplier, allowApproximate, options = {}) {
  // Aggregate duplicate elements after conversion to a common basis.
  const aggregated = new Map();
  for (const entry of entries) {
    const baseValue = entry.dimension === 'mole'
      ? entry.value * entry.factor
      : entry.dimension === 'mass'
        ? entry.value * entry.factor
        : entry.value;
    if (!(baseValue > 0) || !Number.isFinite(baseValue)) {
      throw new FormulaError(`Amount for ${entry.symbol} must be a positive number.`, 'INVALID_VALUE', { element: entry.symbol });
    }
    if (!aggregated.has(entry.symbol)) {
      aggregated.set(entry.symbol, {
        symbol: entry.symbol,
        value: baseValue,
        unit: entry.dimension === 'percent' ? '%' : entry.dimension === 'mass' ? 'g' : 'mol',
        dimension: entry.dimension,
      });
    } else {
      aggregated.get(entry.symbol).value += baseValue;
    }
  }
  const data = [...aggregated.values()];
  const symbols = data.map(d => d.symbol);
  const moles = data.map(d => (d.dimension === 'mole' ? d.value : d.value / ATOMIC_WEIGHTS[d.symbol]));
  if (moles.some(n => !(n > 0))) throw new FormulaError('Every amount must be positive.', 'INVALID_VALUE');
  const minMoles = Math.min(...moles);
  const rawRatios = moles.map(n => n / minMoles);
  const ratioResult = findMultiplier(rawRatios, tolerance, maxMultiplier);

  if (!ratioResult.ok && !allowApproximate) {
    const nearestCounts = {};
    if (symbols.length && ratioResult.rounded.length === symbols.length) {
      let g = 0;
      for (const value of ratioResult.rounded) g = gcd(g, value);
      symbols.forEach((symbol, index) => { nearestCounts[symbol] = ratioResult.rounded[index] / (g || 1); });
    }
    const nearestFormula = Object.keys(nearestCounts).length
      ? formatFormula(nearestCounts, { order: 'empirical' })
      : null;
    return failure(
      'empirical_formula',
      'NO_INTEGER_RATIO',
      `No whole-number ratio is within ±${fmt(tolerance, 3)} up to a multiplier of ${maxMultiplier}. Increase the tolerance or check the data.`,
      {
        mode: dimension,
        ratios: Object.fromEntries(symbols.map((s, i) => [s, round9(rawRatios[i])])),
        nearest_multiplier: ratioResult.k / (ratioResult.rounded.length ? ratioResult.rounded.reduce((a, b) => gcd(a, b), 0) || 1 : 1),
        nearest_formula: nearestFormula,
        rounding_max_deviation: round9(ratioResult.maxDeviation),
        tolerance,
        max_multiplier: maxMultiplier,
      },
    );
  }

  if (!ratioResult.ok && allowApproximate && ratioResult.rounded.length === 0) {
    throw new FormulaError('No candidate formula could be approximated.', 'NO_INTEGER_RATIO');
  }
  let g = 0;
  for (const value of ratioResult.rounded) g = gcd(g, value);
  const reduced = ratioResult.rounded.map(v => v / g);
  const scaleFactor = ratioResult.k / (g || 1);
  const countMap = {};
  symbols.forEach((symbol, index) => { countMap[symbol] = reduced[index]; });
  const orderedSymbols = orderSymbols(symbols, 'empirical');
  const orderedCounts = {};
  for (const symbol of orderedSymbols) orderedCounts[symbol] = countMap[symbol];
  const formula = formatFormula(orderedCounts, { order: 'preserve' });
  const empiricalMass = massOfCounts(orderedCounts);

  const elementData = orderedSymbols.map(symbol => {
    const index = symbols.indexOf(symbol);
    return {
      symbol,
      input_value: round9(data[index].value),
      input_unit: data[index].unit,
      moles: round9(moles[index]),
      ratio: round9(rawRatios[index]),
      count: countMap[symbol],
    };
  });

  const steps = [];
  const amountDetails = data.map(d => {
    const n = d.dimension === 'mole' ? d.value : d.value / ATOMIC_WEIGHTS[d.symbol];
    const weight = ATOMIC_WEIGHTS[d.symbol];
    if (d.dimension === 'percent') return `${d.symbol}: ${fmt(d.value, 4)}% ÷ ${weight} g/mol = ${fmt(n, 4)} mol (per 100 g)`;
    if (d.dimension === 'mass') return `${d.symbol}: ${fmt(d.value, 4)} g ÷ ${weight} g/mol = ${fmt(n, 4)} mol`;
    return `${d.symbol}: ${fmt(d.value, 4)} mol`;
  });
  steps.push({ rule: 'Convert to amount', detail: amountDetails.join('; ') });
  steps.push({
    rule: 'Divide by the smallest amount',
    detail: symbols.map((symbol, index) => `${symbol} ${fmt(rawRatios[index], 4)}`).join(' : '),
  });
  const scaledDetail = symbols
    .map((symbol, index) => `${symbol}${ratioResult.rounded[index]}`)
    .join(' ');
  steps.push({
    rule: 'Clear fractions',
    detail: `Multiply by ${ratioResult.k} → ${scaledDetail} (largest deviation ${fmt(ratioResult.maxDeviation, 4)} ≤ ${fmt(tolerance, 3)})`,
  });
  if (g > 1) steps.push({ rule: 'Reduce by common factor', detail: `Divide all counts by ${g}.` });
  steps.push({
    rule: 'Empirical formula',
    detail: `${formula} (formula mass ${fmt(empiricalMass, 3)} g/mol)`,
  });

  const warnings = [];
  if (ratioResult.maxDeviation > 1e-6) {
    warnings.push(`Rounded mole ratios to whole numbers (largest deviation ${fmt(ratioResult.maxDeviation, 4)}).`);
  }
  if (!ratioResult.ok) {
    warnings.push('Approximate formula returned because allowApproximate is enabled.');
  }

  return {
    ok: true,
    tool: 'empirical_formula',
    input: options.echo ?? null,
    mode: dimension,
    empirical_formula: formula,
    formula,
    formula_unicode: formatFormulaUnicode(formula),
    counts: orderedCounts,
    elements: { ...orderedCounts },
    element_data: elementData,
    empirical_mass: round9(empiricalMass),
    molar_mass: round9(empiricalMass),
    percent_composition: percentCompositionFromCounts(orderedCounts),
    multiplier: round9(scaleFactor),
    approximate: !ratioResult.ok,
    rounding: {
      tolerance,
      max_multiplier: maxMultiplier,
      scale: ratioResult.k,
      max_deviation: round9(ratioResult.maxDeviation),
      reduced_by: g,
    },
    steps,
    warnings,
    summary: `Empirical formula: ${formula}`,
    latex: `\\ce{${formula}}`,
  };
}

/** Determine an empirical formula from percent composition, masses or moles. */
export function empiricalFormula(input, options = {}) {
  try {
    const opts = normalizeOptions(options, input);
    const normalized = normalizeCompositionInput(input, opts);
    const result = buildEmpiricalResult(
      normalized.entries,
      normalized.dimension,
      opts.tolerance,
      opts.maxMultiplier,
      opts.allowApproximate,
      { echo: jsonSafe(input) },
    );
    if (result.ok) result.warnings = [...normalized.warnings, ...(result.warnings || [])];
    return result;
  } catch (error) {
    if (error instanceof FormulaError) return failure('empirical_formula', error.code, error.message, error.details);
    return failure('empirical_formula', 'EMPIRICAL_ERROR', error.message || String(error));
  }
}

// ---------------------------------------------------------------------------
// Molecular formula
// ---------------------------------------------------------------------------

function reduceCounts(counts) {
  const values = Object.values(counts);
  let g = 0;
  for (const value of values) g = gcd(g, value);
  if (!g) g = 1;
  const reduced = {};
  for (const [symbol, count] of Object.entries(counts)) reduced[symbol] = count / g;
  return reduced;
}

/** Molecular formula from an empirical formula (or composition) and molar mass. */
export function molecularFormula(input, molarMassOrOptions, maybeOptions) {
  try {
    let opts;
    let molarMassValue = null;
    let source = input;
    if (typeof molarMassOrOptions === 'number') {
      molarMassValue = molarMassOrOptions;
      opts = normalizeOptions(maybeOptions || {});
    } else if (typeof molarMassOrOptions === 'string' && molarMassOrOptions.trim() !== '' && Number.isFinite(Number(molarMassOrOptions))) {
      molarMassValue = Number(molarMassOrOptions);
      opts = normalizeOptions(maybeOptions || {});
    } else if (isPlainObject(molarMassOrOptions)) {
      opts = normalizeOptions(molarMassOrOptions, input);
      molarMassValue = opts.molarMass;
    } else {
      opts = normalizeOptions(maybeOptions || {}, input);
      molarMassValue = opts.molarMass;
    }
    if (molarMassValue === null && isPlainObject(input)) {
      const raw = input.molarMass ?? input.molar_mass;
      if (raw !== undefined && raw !== null && raw !== '') molarMassValue = Number(raw);
    }
    if (isPlainObject(source)) {
      const empiricalText = source.empirical_formula ?? source.empiricalFormula ?? null;
      if (empiricalText !== null) source = empiricalText;
    }

    let empiricalCounts;
    let empiricalFormulaText;
    let empiricalMass;
    let empiricalCharge = 0;
    let isHydrate = false;
    let compositionSteps = [];
    let compositionWarnings = [];
    let mode = 'formula';

    if (typeof source === 'string') {
      let text = source.trim();
      if (!text) throw new FormulaError('Enter an empirical formula or a composition.', 'EMPTY_FORMULA');
      if (molarMassValue === null) {
        const embedded = text.match(/^(.+?)[,;\s]\s*([0-9]+(?:\.[0-9]+)?)\s*(?:g\s*\/\s*mol|g\s*mol\s*\^?\s*[-−]?\s*1?)?$/);
        if (embedded && /[A-Za-z]/.test(embedded[1])) {
          text = embedded[1].trim();
          molarMassValue = Number(embedded[2]);
        }
      }
      const info = parseFormulaDetailed(text, opts);
      if (info.hydrate) {
        isHydrate = true;
        empiricalCounts = { ...info.counts };
        empiricalFormulaText = info.formula_canonical;
      } else {
        empiricalCounts = reduceCounts(info.counts);
        empiricalFormulaText = formatFormula(empiricalCounts, { order: 'empirical' });
      }
      empiricalCharge = info.charge;
      empiricalMass = massOfCounts(empiricalCounts, info.customWeights);
      mode = 'formula';
      compositionWarnings = [...info.warnings];
    } else if (isPlainObject(source) || Array.isArray(source)) {
      const emp = empiricalFormula(source, opts);
      if (!emp.ok) return failure('molecular_formula', emp.code || 'EMPIRICAL_ERROR', emp.error, emp);
      empiricalCounts = { ...emp.counts };
      empiricalFormulaText = emp.empirical_formula;
      empiricalMass = emp.empirical_mass;
      compositionSteps = emp.steps || [];
      compositionWarnings = emp.warnings || [];
      mode = emp.mode;
    } else {
      throw new FormulaError('Supply an empirical formula string or a composition.', 'INVALID_INPUT');
    }

    if (molarMassValue === null || molarMassValue === undefined || Number.isNaN(Number(molarMassValue))) {
      return failure(
        'molecular_formula',
        'MOLAR_MASS_REQUIRED',
        'A molar mass in g/mol is required to find the molecular formula.',
        { empirical_formula: empiricalFormulaText, empirical_mass: round9(empiricalMass) },
      );
    }
    molarMassValue = Number(molarMassValue);
    if (!(molarMassValue > 0) || !Number.isFinite(molarMassValue)) {
      throw new FormulaError('Molar mass must be a positive number.', 'INVALID_MOLAR_MASS');
    }
    if (!(empiricalMass > 0)) throw new FormulaError('Empirical formula mass is zero.', 'INVALID_FORMULA');
    if (isHydrate && Math.round(molarMassValue / empiricalMass) !== 1) {
      return failure(
        'molecular_formula',
        'HYDRATE_SCALING_UNSUPPORTED',
        'Scaling a hydrate to a larger molecular formula is not supported; supply the hydrate formula with its molar mass.',
        { empirical_formula: empiricalFormulaText, empirical_mass: round9(empiricalMass), molar_mass: molarMassValue },
      );
    }

    const ratio = molarMassValue / empiricalMass;
    const multiplier = Math.round(ratio);
    if (multiplier < 1) {
      return failure(
        'molecular_formula',
        'MOLAR_MASS_TOO_SMALL',
        `The molar mass ${fmt(molarMassValue, 3)} g/mol is smaller than the empirical formula mass ${fmt(empiricalMass, 3)} g/mol.`,
        { empirical_formula: empiricalFormulaText, empirical_mass: round9(empiricalMass), molar_mass: molarMassValue },
      );
    }
    const formulaMass = multiplier * empiricalMass;
    const deviation = Math.abs(molarMassValue - formulaMass);
    const deviationPercent = (deviation / molarMassValue) * 100;
    const tolerancePercent = opts.tolerancePercent;

    const molecularCounts = {};
    for (const [symbol, count] of Object.entries(empiricalCounts)) molecularCounts[symbol] = count * multiplier;
    let molecularFormulaText = isHydrate
      ? empiricalFormulaText
      : formatFormula(molecularCounts, { order: 'empirical' });

    if (empiricalCharge !== 0) {
      if (multiplier !== 1) {
        return failure(
          'molecular_formula',
          'CHARGE_SCALING_UNSUPPORTED',
          'Scaling a charged empirical formula is ambiguous; supply a neutral formula or multiplier 1.',
          { empirical_formula: empiricalFormulaText, empirical_mass: round9(empiricalMass), molar_mass: molarMassValue },
        );
      }
      molecularFormulaText += formatCharge(empiricalCharge);
    }

    if (deviationPercent > tolerancePercent && !opts.allowApproximate) {
      return failure(
        'molecular_formula',
        'MOLAR_MASS_MISMATCH',
        `The molar mass ${fmt(molarMassValue, 3)} g/mol is not close to a whole-number multiple of ${empiricalFormulaText} (${fmt(empiricalMass, 3)} g/mol). Nearest is ${multiplier} × (${fmt(formulaMass, 3)} g/mol, ${fmt(deviationPercent, 2)}% away).`,
        {
          empirical_formula: empiricalFormulaText,
          empirical_mass: round9(empiricalMass),
          molar_mass: molarMassValue,
          nearest_multiplier: multiplier,
          nearest_formula: formatFormula(molecularCounts, { order: isHydrate ? 'preserve' : 'empirical' }),
          nearest_mass: round9(formulaMass),
          deviation: round9(deviation),
          deviation_percent: round9(deviationPercent),
          tolerance_percent: tolerancePercent,
        },
      );
    }

    const steps = [...compositionSteps];
    steps.push({
      rule: 'Empirical formula mass',
      detail: `${empiricalFormulaText}: ${fmt(empiricalMass, 4)} g/mol`,
    });
    steps.push({
      rule: 'Find the multiplier',
      detail: `${fmt(molarMassValue, 4)} g/mol ÷ ${fmt(empiricalMass, 4)} g/mol = ${fmt(ratio, 4)} → multiplier ${multiplier}`,
    });
    steps.push({
      rule: 'Multiply the subscripts',
      detail: `${multiplier} × ${empiricalFormulaText} = ${molecularFormulaText}`,
    });

    const warnings = [...compositionWarnings];
    if (deviationPercent > 0.05) {
      warnings.push(`Molar mass differs from the formula mass by ${fmt(deviationPercent, 2)}%.`);
    }
    if (deviationPercent > tolerancePercent && opts.allowApproximate) {
      warnings.push('Approximate molecular formula returned because allowApproximate is enabled.');
    }

    return {
      ok: true,
      tool: 'molecular_formula',
      input: jsonSafe(input),
      mode,
      empirical_formula: empiricalFormulaText,
      molecular_formula: molecularFormulaText,
      formula: molecularFormulaText,
      formula_unicode: formatFormulaUnicode(molecularFormulaText),
      counts: molecularCounts,
      elements: { ...molecularCounts },
      multiplier,
      empirical_mass: round9(empiricalMass),
      formula_mass: round9(formulaMass),
      molar_mass: round9(molarMassValue),
      deviation: round9(deviation),
      deviation_percent: round9(deviationPercent),
      tolerance_percent: tolerancePercent,
      percent_composition: percentCompositionFromCounts(molecularCounts),
      steps,
      warnings,
      summary: `Molecular formula: ${molecularFormulaText} (${multiplier} × ${empiricalFormulaText})`,
      latex: `\\ce{${molecularFormulaText}}`,
    };
  } catch (error) {
    if (error instanceof FormulaError) return failure('molecular_formula', error.code, error.message, error.details);
    return failure('molecular_formula', 'MOLECULAR_ERROR', error.message || String(error));
  }
}

// ---------------------------------------------------------------------------
// Combustion analysis
// ---------------------------------------------------------------------------

function unitMassToGrams(value, unit, fallbackUnit = 'g') {
  const chosen = normalizeUnitToken(unit ?? fallbackUnit);
  if (!chosen || UNIT_INFO[chosen].dimension !== 'mass') {
    throw new FormulaError(`Unknown mass unit "${unit ?? fallbackUnit}". Use g, mg or kg.`, 'UNKNOWN_UNIT', { unit: unit ?? fallbackUnit });
  }
  return { grams: value * UNIT_INFO[chosen].factor, unit: UNIT_INFO[chosen].label };
}

function readMassField(value, fallbackUnit) {
  if (value === undefined || value === null) return null;
  if (isPlainObject(value)) {
    const number = toFiniteNumber(value.value, 'Mass');
    const converted = unitMassToGrams(number, value.unit ?? fallbackUnit, fallbackUnit);
    return converted.grams;
  }
  const number = toFiniteNumber(value, 'Mass');
  return unitMassToGrams(number, fallbackUnit, fallbackUnit).grams;
}

function parseCombustionText(text) {
  let s = String(text ?? '').trim().toLowerCase();
  if (!s) throw new FormulaError('Enter the combustion data.', 'EMPTY_INPUT');
  s = s.replace(/₂/g, '2').replace(/co2/g, 'co2').replace(/h2o/g, 'h2o').replace(/−/g, '-');
  const unitFactor = { g: 1, mg: 1e-3, kg: 1e3 };
  const findMass = (patterns) => {
    for (const pattern of patterns) {
      const match = s.match(pattern);
      if (match) {
        const value = Number(match[1]);
        const unit = (match[2] || 'g').toLowerCase();
        if (!(unit in unitFactor)) throw new FormulaError(`Unknown mass unit "${unit}".`, 'UNKNOWN_UNIT', { unit });
        return value * unitFactor[unit];
      }
    }
    return null;
  };
  const sample = findMass([
    /(?:sample(?:\s+mass)?)\s*(?:of|:|=)?\s*([0-9]*\.?[0-9]+)\s*(mg|g|kg)?/,
    /([0-9]*\.?[0-9]+)\s*(mg|g|kg)\s*(?:of\s+)?sample/,
  ]);
  const co2 = findMass([
    /(?:co2|carbon\s+dioxide)\s*(?:mass)?\s*(?:of|:|=)?\s*([0-9]*\.?[0-9]+)\s*(mg|g|kg)?/,
    /([0-9]*\.?[0-9]+)\s*(mg|g|kg)\s*(?:of\s+)?(?:co2|carbon\s+dioxide)/,
  ]);
  const h2o = findMass([
    /(?:h2o|water)\s*(?:mass)?\s*(?:of|:|=)?\s*([0-9]*\.?[0-9]+)\s*(mg|g|kg)?/,
    /([0-9]*\.?[0-9]+)\s*(mg|g|kg)\s*(?:of\s+)?(?:h2o|water)/,
  ]);
  const o2 = findMass([
    /(?:o2|oxygen(?:\s+gas)?)\s*(?:mass)?\s*(?:of|:|=)?\s*([0-9]*\.?[0-9]+)\s*(mg|g|kg)?/,
    /([0-9]*\.?[0-9]+)\s*(mg|g|kg)\s*(?:of\s+)?(?:o2|oxygen)/,
  ]);
  let molar = null;
  const mm = s.match(/(?:molar\s+mass|molar_mass)\s*(?:of|:|=)?\s*([0-9]*\.?[0-9]+)/) || s.match(/([0-9]*\.?[0-9]+)\s*g\s*\/\s*mol/);
  if (mm) molar = Number(mm[1]);
  return { sample_g: sample, co2_g: co2, h2o_g: h2o, o2_g: o2, molar_mass: molar };
}

function normalizeCombustionInput(input, options) {
  const opts = normalizeOptions(options, input);
  const unitDefault = opts.unit || 'g';
  let data;
  if (typeof input === 'string') {
    const trimmed = input.trim();
    if (!trimmed) throw new FormulaError('Enter the combustion data.', 'EMPTY_INPUT');
    if (trimmed.startsWith('{')) {
      let parsed;
      try {
        parsed = JSON.parse(trimmed);
      } catch {
        throw new FormulaError('Could not parse the JSON combustion input.', 'INVALID_INPUT');
      }
      return normalizeCombustionInput(parsed, options);
    }
    data = parseCombustionText(trimmed);
  } else if (isPlainObject(input)) {
    const pick = (...keys) => {
      for (const key of keys) if (input[key] !== undefined && input[key] !== null) return input[key];
      return undefined;
    };
    const sampleRaw = pick('sample', 'sample_mass', 'sampleMass', 'mass_sample');
    const co2Raw = pick('co2', 'co2_mass', 'co2Mass', 'carbon_dioxide', 'carbonDioxide');
    const h2oRaw = pick('h2o', 'h2o_mass', 'h2oMass', 'water', 'water_mass', 'waterMass');
    const o2Raw = pick('o2', 'o2_mass', 'o2Mass', 'oxygen_gas', 'oxygenGas');
    const oMassRaw = pick('o_mass', 'oxygen_mass', 'oxygenMass', 'oxygen_in_sample');
    const molarRaw = pick('molar_mass', 'molarMass');
    const unit = input.unit ?? unitDefault;
    data = {
      sample_g: readMassField(sampleRaw, unit),
      co2_g: readMassField(co2Raw, unit),
      h2o_g: readMassField(h2oRaw, unit),
      o2_g: readMassField(o2Raw, unit),
      o_mass_g: readMassField(oMassRaw, unit),
      molar_mass: molarRaw === undefined ? null : toFiniteNumber(molarRaw, 'Molar mass'),
    };
  } else {
    throw new FormulaError('Supply combustion masses as an object or text.', 'INVALID_INPUT');
  }
  data.options = opts;
  return data;
}

/** Empirical/molecular formula from combustion analysis (C, H, O by difference). */
export function combustionAnalysis(input, options = {}) {
  try {
    const data = normalizeCombustionInput(input, options);
    const opts = data.options || normalizeOptions(options, input);
    if (data.sample_g === null || data.sample_g === undefined) {
      throw new FormulaError('Sample mass is required.', 'MISSING_SAMPLE_MASS');
    }
    if (data.co2_g === null || data.h2o_g === null || data.co2_g === undefined || data.h2o_g === undefined) {
      throw new FormulaError('Both CO2 mass and H2O mass are required.', 'MISSING_PRODUCT_MASS');
    }
    if (!(data.sample_g > 0)) throw new FormulaError('Sample mass must be positive.', 'INVALID_VALUE');
    if (data.co2_g < 0 || data.h2o_g < 0) throw new FormulaError('Product masses cannot be negative.', 'INVALID_VALUE');
    if (data.co2_g === 0 && data.h2o_g === 0) {
      throw new FormulaError('At least one of CO2 or H2O must have a positive mass.', 'INVALID_VALUE');
    }

    const M_C = ATOMIC_WEIGHTS.C;
    const M_H = ATOMIC_WEIGHTS.H;
    const M_O = ATOMIC_WEIGHTS.O;
    const M_CO2 = CARBON_DIOXIDE_MOLAR_MASS;
    const M_H2O = WATER_MOLAR_MASS;
    const M_O2 = 2 * M_O;

    const massC = data.co2_g * (M_C / M_CO2);
    const massH = data.h2o_g * ((2 * M_H) / M_H2O);
    const warnings = [];

    let massO;
    let oxygenByDifference = true;
    if (data.o_mass_g !== null && data.o_mass_g !== undefined) {
      massO = data.o_mass_g;
      oxygenByDifference = false;
    } else {
      massO = data.sample_g - massC - massH;
      const noiseTolerance = Math.max(1e-9, data.sample_g * 1e-3);
      if (massO < -noiseTolerance) {
        return failure(
          'combustion_analysis',
          'INCONSISTENT_MASSES',
          `The CO2 and H2O masses account for ${fmt(massC + massH, 4)} g, more than the ${fmt(data.sample_g, 4)} g sample. Check the data.`,
          {
            sample_mass: round9(data.sample_g),
            carbon_mass: round9(massC),
            hydrogen_mass: round9(massH),
            oxygen_mass: round9(massO),
          },
        );
      }
      if (massO < noiseTolerance) massO = 0;
    }
    if (massO < 0) throw new FormulaError('Oxygen mass cannot be negative.', 'INVALID_VALUE');
    if (massO === 0 && oxygenByDifference) warnings.push('No oxygen was found by difference; the formula contains only carbon and hydrogen (or oxygen was reported separately).');

    const otherMass = Math.max(0, data.sample_g - massC - massH - massO);
    if (!oxygenByDifference && otherMass > data.sample_g * 0.005) {
      warnings.push(`${fmt((otherMass / data.sample_g) * 100, 2)}% of the sample mass is not C, H or O; the formula covers only C, H and O.`);
    }

    let o2Check = null;
    if (data.o2_g !== null && data.o2_g !== undefined) {
      const expectedO2 = data.co2_g + data.h2o_g - data.sample_g;
      const mismatch = Math.abs(expectedO2 - data.o2_g);
      const percent = data.o2_g > 0 ? (mismatch / data.o2_g) * 100 : 0;
      o2Check = {
        given_o2_mass: round9(data.o2_g),
        expected_o2_mass: round9(expectedO2),
        deviation_percent: round9(percent),
        consistent: percent <= 2.0,
      };
      if (percent > 2.0) warnings.push(`O2 mass differs from mass balance by ${fmt(percent, 2)}%.`);
    }

    const moles = {};
    if (massC > 0) moles.C = massC / M_C;
    if (massH > 0) moles.H = massH / M_H;
    if (massO > 0) moles.O = massO / M_O;
    if (Object.keys(moles).length === 0) {
      throw new FormulaError('No carbon, hydrogen or oxygen could be derived from the data.', 'INVALID_VALUE');
    }

    const symbols = ['C', 'H', 'O'].filter(s => moles[s] !== undefined);
    const entries = symbols.map(symbol => ({
      symbol,
      value: moles[symbol],
      unit: 'mol',
      dimension: 'mole',
      factor: 1,
    }));
    const empirical = buildEmpiricalResult(entries, 'mole', opts.tolerance, opts.maxMultiplier, opts.allowApproximate, { echo: jsonSafe(input) });
    if (!empirical.ok) return { ...empirical, tool: 'combustion_analysis' };

    const empiricalFormulaText = empirical.empirical_formula;
    const empiricalMass = empirical.empirical_mass;
    let molecularFormulaText = null;
    let molecularResult = null;
    if (data.molar_mass !== null && data.molar_mass !== undefined) {
      molecularResult = molecularFormula(empiricalFormulaText, data.molar_mass, {
        tolerancePercent: opts.tolerancePercent,
        allowApproximate: opts.allowApproximate,
      });
      if (!molecularResult.ok) {
        return {
          ...molecularResult,
          tool: 'combustion_analysis',
          code: molecularResult.code,
        };
      }
      molecularFormulaText = molecularResult.molecular_formula;
    }

    const equationResult = combustionEquation(empiricalFormulaText);
    let molecularEquation = null;
    if (molecularFormulaText) molecularEquation = combustionEquation(molecularFormulaText);

    const steps = [
      {
        rule: 'Mass of carbon',
        detail: `${fmt(data.co2_g, 5)} g CO2 × (${M_C} g C / ${fmt(M_CO2, 3)} g CO2) = ${fmt(massC, 5)} g C`,
      },
      {
        rule: 'Mass of hydrogen',
        detail: `${fmt(data.h2o_g, 5)} g H2O × (${fmt(2 * M_H, 3)} g H / ${fmt(M_H2O, 3)} g H2O) = ${fmt(massH, 5)} g H`,
      },
      {
        rule: 'Mass of oxygen',
        detail: oxygenByDifference
          ? `${fmt(data.sample_g, 5)} g sample − ${fmt(massC, 5)} g C − ${fmt(massH, 5)} g H = ${fmt(massO, 5)} g O`
          : `Given directly: ${fmt(massO, 5)} g O`,
      },
      {
        rule: 'Moles of each element',
        detail: symbols.map(symbol => `${symbol}: ${fmt(moles[symbol], 5)} mol`).join('; '),
      },
      ...empirical.steps.slice(1),
    ];
    if (molecularResult) steps.push(...molecularResult.steps.slice(1));

    const combinedCounts = molecularResult ? molecularResult.counts : empirical.counts;
    const formula = molecularFormulaText || empiricalFormulaText;
    const formulaMass = molecularResult ? molecularResult.formula_mass : empiricalMass;
    const elementMasses = { C: round9(massC), H: round9(massH), O: round9(massO) };
    const ratios = {};
    symbols.forEach(symbol => {
      const entry = empirical.element_data.find(item => item.symbol === symbol);
      if (entry) ratios[symbol] = entry.ratio;
    });

    const allWarnings = [...warnings, ...(empirical.warnings || [])];
    if (molecularResult) allWarnings.push(...(molecularResult.warnings || []));

    return {
      ok: true,
      tool: 'combustion_analysis',
      input: jsonSafe(input),
      mode: 'combustion',
      formula,
      empirical_formula: empiricalFormulaText,
      molecular_formula: molecularFormulaText,
      formula_unicode: formatFormulaUnicode(formula),
      counts: combinedCounts,
      elements: { ...combinedCounts },
      empirical_counts: empirical.counts,
      molar_mass: round9(data.molar_mass !== null && data.molar_mass !== undefined ? data.molar_mass : empiricalMass),
      given_molar_mass: data.molar_mass !== null && data.molar_mass !== undefined ? round9(data.molar_mass) : null,
      empirical_mass: round9(empiricalMass),
      formula_mass: round9(formulaMass),
      multiplier: molecularResult ? molecularResult.multiplier : 1,
      sample_mass: round9(data.sample_g),
      co2_mass: round9(data.co2_g),
      h2o_mass: round9(data.h2o_g),
      oxygen_by_difference: oxygenByDifference,
      oxygen_mass: round9(massO),
      element_masses: elementMasses,
      other_mass: round9(otherMass),
      moles: Object.fromEntries(symbols.map(symbol => [symbol, round9(moles[symbol])])),
      ratios,
      o2_check: o2Check,
      combustion_equation: equationResult.ok ? equationResult.equation : null,
      molecular_combustion_equation: molecularEquation && molecularEquation.ok ? molecularEquation.equation : null,
      percent_composition: percentCompositionFromCounts(combinedCounts),
      steps,
      warnings: allWarnings,
      summary: molecularFormulaText
        ? `Combustion analysis gives ${empiricalFormulaText}; molar mass ${fmt(data.molar_mass, 3)} g/mol gives ${molecularFormulaText}.`
        : `Combustion analysis gives the empirical formula ${empiricalFormulaText}.`,
      latex: `\\ce{${formula}}`,
    };
  } catch (error) {
    if (error instanceof FormulaError) return failure('combustion_analysis', error.code, error.message, error.details);
    return failure('combustion_analysis', 'COMBUSTION_ERROR', error.message || String(error));
  }
}

// ---------------------------------------------------------------------------
// Combustion equation
// ---------------------------------------------------------------------------

/** Balance CxHyOz + O2 -> CO2 + H2O for a formula. */
export function combustionEquation(formula) {
  try {
    const info = parseFormulaDetailed(formula);
    const x = info.counts.C || 0;
    const y = info.counts.H || 0;
    const z = info.counts.O || 0;
    const other = Object.keys(info.counts).filter(symbol => !['C', 'H', 'O'].includes(symbol));
    if (other.length) {
      throw new FormulaError(`Combustion balancing supports only C, H and O; found ${other.join(', ')}.`, 'UNSUPPORTED_ELEMENT');
    }
    if (x === 0 && y === 0) throw new FormulaError('The formula must contain carbon or hydrogen.', 'INVALID_FORMULA');
    if (info.charge !== 0) throw new FormulaError('Combustion equations require a neutral formula.', 'CHARGED_SPECIES');
    let coefficients = [4, 4 * x + y - 2 * z, 4 * x, 2 * y];
    if (coefficients[1] <= 0) {
      throw new FormulaError('This formula does not consume oxygen in a combustion reaction.', 'NO_OXYGEN_CONSUMPTION');
    }
    let g = 0;
    for (const value of coefficients) g = gcd(g, value);
    coefficients = coefficients.map(value => value / g);
    const fuel = info.formula;
    const term = (count, species) => `${count === 1 ? '' : count}${species}`;
    const left = [term(coefficients[0], fuel), term(coefficients[1], 'O2')];
    const right = [];
    if (coefficients[2] > 0) right.push(term(coefficients[2], 'CO2'));
    if (coefficients[3] > 0) right.push(term(coefficients[3], 'H2O'));
    const equation = `${left.join(' + ')} → ${right.join(' + ')}`;
    const raw = [4, 4 * x + y - 2 * z, 4 * x, 2 * y];
    const steps = [
      { rule: 'Write unbalanced equation', detail: `${fuel} + O2 → CO2 + H2O` },
      { rule: 'Balance C, H and O', detail: `C ${x}, H ${y}, O ${z}: raw integer coefficients [${raw.join(', ')}] divided by ${g} → [${coefficients.join(', ')}]` },
      { rule: 'Balanced combustion equation', detail: equation },
    ];
    return {
      ok: true,
      tool: 'combustion_equation',
      formula: fuel,
      inputs: { fuel: fuel, oxygen: 'O2', carbon_dioxide: 'CO2', water: 'H2O' },
      coefficients: {
        fuel: coefficients[0],
        oxygen: coefficients[1],
        carbon_dioxide: coefficients[2],
        water: coefficients[3],
      },
      equation,
      latex: `\\ce{${equation.replace(/→/g, '->')}}`,
      steps,
      summary: `Combustion equation: ${equation}`,
    };
  } catch (error) {
    if (error instanceof FormulaError) return failure('combustion_equation', error.code, error.message, error.details);
    return failure('combustion_equation', 'COMBUSTION_EQUATION_ERROR', error.message || String(error));
  }
}

// ---------------------------------------------------------------------------
// Hydrates
// ---------------------------------------------------------------------------

function findHydrateRatio(ratio, tolerance, maxDenominator) {
  let best = null;
  for (let denominator = 1; denominator <= maxDenominator; denominator++) {
    const scaled = ratio * denominator;
    const numerator = Math.round(scaled);
    if (numerator < 1) continue;
    const deviation = Math.abs(scaled - numerator);
    if (!best || deviation < best.deviation) {
      best = { salt_coefficient: denominator, water_coefficient: numerator, deviation };
    }
    if (deviation <= tolerance + 1e-9) {
      return { ok: true, salt_coefficient: denominator, water_coefficient: numerator, deviation };
    }
  }
  return { ok: false, nearest: best };
}

function parseHydrateText(text, defaultUnit = 'g') {
  const s = String(text ?? '').trim();
  if (!s) throw new FormulaError('Enter the hydrate data.', 'EMPTY_INPUT');
  const unitFactor = { g: 1, mg: 1e-3, kg: 1e3 };
  const toG = (value, unit) => {
    const u = (unit || defaultUnit || 'g').toLowerCase();
    if (!(u in unitFactor)) throw new FormulaError(`Unknown mass unit "${u}".`, 'UNKNOWN_UNIT', { unit: u });
    return value * unitFactor[u];
  };

  let formula = null;
  const formulaMatch = s.match(/(?:^|[\s,;:])(\d*[A-Z][A-Za-z0-9()\[\]·⋅.]*)/);
  if (formulaMatch) formula = formulaMatch[1];
  // Prefer an explicit "anhydrous <formula>" or "<formula>:" token when present.
  const explicitFormula = s.match(/(?:anhydrous|salt)\s*(?:formula)?\s*[:=]?\s*([A-Z][A-Za-z0-9()\[\]]*)/i);
  if (explicitFormula) formula = explicitFormula[1];
  if (!formula) throw new FormulaError('Include the anhydrous formula, for example "CuSO4, 36.08% water".', 'MISSING_FORMULA');
  formula = formula.replace(/[.,;:]+$/, '');

  let percent = null;
  let pm = s.match(/([0-9]*\.?[0-9]+)\s*%\s*(?:water|h2o)?/i);
  if (pm) percent = Number(pm[1]);
  if (percent === null) {
    pm = s.match(/(?:water|h2o)\s*(?:percent|percentage|%)?\s*[:=]?\s*([0-9]*\.?[0-9]+)\s*%/i);
    if (pm) percent = Number(pm[1]);
  }

  let anhydrousMass = null;
  let waterMass = null;
  let hydrateMass = null;
  let match = s.match(/([0-9]*\.?[0-9]+)\s*(mg|g|kg)\s*(?:of\s+)?anhydrous/i);
  if (match) anhydrousMass = toG(Number(match[1]), match[2]);
  if (anhydrousMass === null) {
    match = s.match(/anhydrous(?:\s+mass)?\s*[:=]?\s*([0-9]*\.?[0-9]+)\s*(mg|g|kg)?/i);
    if (match) anhydrousMass = toG(Number(match[1]), match[2]);
  }
  match = s.match(/([0-9]*\.?[0-9]+)\s*(mg|g|kg)\s*(?:of\s+)?water/i);
  if (match) waterMass = toG(Number(match[1]), match[2]);
  if (waterMass === null) {
    match = s.match(/(?:water|h2o)(?:\s+mass)?\s*[:=]?\s*([0-9]*\.?[0-9]+)\s*(mg|g|kg)?/i);
    if (match && percent === null) waterMass = toG(Number(match[1]), match[2]);
  }
  match = s.match(/([0-9]*\.?[0-9]+)\s*(mg|g|kg)\s*(?:of\s+)?hydrate/i);
  if (match) hydrateMass = toG(Number(match[1]), match[2]);
  if (hydrateMass === null) {
    match = s.match(/hydrate(?:\s+mass)?\s*[:=]?\s*([0-9]*\.?[0-9]+)\s*(mg|g|kg)?/i);
    if (match) hydrateMass = toG(Number(match[1]), match[2]);
  }

  if (percent === null && anhydrousMass === null && waterMass === null && hydrateMass === null) {
    throw new FormulaError('Supply water percentage, or anhydrous/water/hydrate masses.', 'MISSING_DATA');
  }
  return {
    anhydrous: formula,
    anhydrous_mass_g: anhydrousMass,
    water_mass_g: waterMass,
    hydrate_mass_g: hydrateMass,
    water_percent: percent,
  };
}

function normalizeHydrateInput(input, options) {
  const opts = normalizeOptions(options, input);
  const unitDefault = opts.unit || 'g';
  let data;
  if (typeof input === 'string') {
    const trimmed = input.trim();
    if (!trimmed) throw new FormulaError('Enter the hydrate data.', 'EMPTY_INPUT');
    if (trimmed.startsWith('{')) {
      let parsed;
      try {
        parsed = JSON.parse(trimmed);
      } catch {
        throw new FormulaError('Could not parse the JSON hydrate input.', 'INVALID_INPUT');
      }
      return normalizeHydrateInput(parsed, options);
    }
    data = parseHydrateText(trimmed, unitDefault);
  } else if (isPlainObject(input)) {
    const pick = (...keys) => {
      for (const key of keys) if (input[key] !== undefined && input[key] !== null) return input[key];
      return undefined;
    };
    const unit = input.unit ?? unitDefault;
    const anhydrous = pick('anhydrous', 'anhydrous_formula', 'anhydrousFormula', 'salt', 'formula');
    if (anhydrous === undefined) throw new FormulaError('Include the anhydrous formula, for example { anhydrous: "CuSO4", water_percent: 36.08 }.', 'MISSING_FORMULA');
    const percentRaw = pick('water_percent', 'waterPercent', 'percent_water', 'percentWater', 'water_pct');
    data = {
      anhydrous,
      anhydrous_mass_g: readMassField(pick('anhydrous_mass', 'anhydrousMass', 'salt_mass', 'saltMass'), unit),
      water_mass_g: readMassField(pick('water_mass', 'waterMass', 'h2o_mass', 'h2oMass'), unit),
      hydrate_mass_g: readMassField(pick('hydrate_mass', 'hydrateMass', 'total_mass', 'totalMass'), unit),
      water_percent: percentRaw === undefined ? null : toFiniteNumber(percentRaw, 'Water percentage'),
    };
  } else {
    throw new FormulaError('Supply hydrate data as an object or text.', 'INVALID_INPUT');
  }
  data.options = opts;
  return data;
}

/** Formula of a hydrate from mass or percentage data. */
export function hydrateFormula(input, options = {}) {
  try {
    const data = normalizeHydrateInput(input, options);
    const opts = data.options || normalizeOptions(options, input);
    if (typeof data.anhydrous !== 'string' || !data.anhydrous.trim()) {
      throw new FormulaError('Include the anhydrous formula.', 'MISSING_FORMULA');
    }
    if (data.anhydrous.includes('·') || data.anhydrous.includes('⋅') || data.anhydrous.includes('.')) {
      throw new FormulaError('Supply the anhydrous formula without water of crystallisation.', 'ANHYDROUS_FORMULA_REQUIRED');
    }
    const saltInfo = parseFormulaDetailed(data.anhydrous, opts);
    if (saltInfo.charge !== 0) throw new FormulaError('The anhydrous salt must be neutral.', 'CHARGED_SPECIES');
    const saltFormula = formatFormula(saltInfo.counts, { order: 'preserve' });
    const saltMass = saltInfo.molar_mass;

    let anhydrousG = data.anhydrous_mass_g;
    let waterG = data.water_mass_g;
    let hydrateG = data.hydrate_mass_g;
    const hasPercent = data.water_percent !== null && data.water_percent !== undefined;
    const hasMasses = anhydrousG !== null || waterG !== null || hydrateG !== null;
    if (hasPercent && hasMasses) {
      throw new FormulaError('Supply either a water percentage or masses, not both.', 'AMBIGUOUS_INPUT');
    }
    if (hasPercent) {
      const percent = Number(data.water_percent);
      if (!(percent > 0 && percent < 100)) throw new FormulaError('Water percentage must be between 0 and 100.', 'INVALID_VALUE');
      waterG = percent;
      anhydrousG = 100 - percent;
      hydrateG = 100;
    } else if (hydrateG !== null && anhydrousG !== null) {
      if (!(hydrateG > 0) || !(anhydrousG > 0) || !(hydrateG > anhydrousG)) {
        throw new FormulaError('Hydrate mass must be larger than the anhydrous mass, and both must be positive.', 'INVALID_VALUE');
      }
      waterG = hydrateG - anhydrousG;
    } else if (hydrateG !== null && waterG !== null) {
      if (!(hydrateG > 0) || !(waterG > 0) || !(hydrateG > waterG)) {
        throw new FormulaError('Hydrate mass must be larger than the water mass, and both must be positive.', 'INVALID_VALUE');
      }
      anhydrousG = hydrateG - waterG;
    } else if (anhydrousG !== null && waterG !== null) {
      if (!(anhydrousG > 0) || !(waterG > 0)) throw new FormulaError('Masses must be positive.', 'INVALID_VALUE');
      hydrateG = anhydrousG + waterG;
    } else {
      throw new FormulaError('Supply anhydrous and water masses, hydrate and anhydrous masses, or a water percentage.', 'MISSING_DATA');
    }

    const nSalt = anhydrousG / saltMass;
    const nWater = waterG / WATER_MOLAR_MASS;
    const ratio = nWater / nSalt;
    const ratioResult = findHydrateRatio(ratio, opts.tolerance, opts.maxDenominator);
    if (!ratioResult.ok) {
      const nearest = ratioResult.nearest;
      return failure(
        'hydrate_formula',
        'NON_INTEGER_HYDRATE',
        `Water-to-salt ratio ${fmt(ratio, 3)} is not close to a small whole-number ratio within ±${fmt(opts.tolerance, 3)}.`,
        {
          anhydrous_formula: saltFormula,
          ratio: round9(ratio),
          nearest_salt_coefficient: nearest ? nearest.salt_coefficient : null,
          nearest_water_coefficient: nearest ? nearest.water_coefficient : null,
          nearest_formula: nearest ? `${nearest.salt_coefficient > 1 ? nearest.salt_coefficient : ''}${saltFormula}·${nearest.water_coefficient > 1 ? nearest.water_coefficient : ''}H2O` : null,
          deviation: nearest ? round9(nearest.deviation) : null,
          tolerance: opts.tolerance,
        },
      );
    }

    let d = ratioResult.salt_coefficient;
    let m = ratioResult.water_coefficient;
    const common = gcd(d, m);
    if (common > 1) { d /= common; m /= common; }
    const hydrateFormulaText = `${d > 1 ? d : ''}${saltFormula}·${m > 1 ? m : ''}H2O`;
    const counts = {};
    for (const [symbol, count] of Object.entries(saltInfo.counts)) counts[symbol] = (counts[symbol] || 0) + count * d;
    counts.H = (counts.H || 0) + 2 * m;
    counts.O = (counts.O || 0) + m;
    const orderedCounts = {};
    for (const symbol of Object.keys(counts)) orderedCounts[symbol] = counts[symbol];
    const molarMassValue = d * saltMass + m * WATER_MOLAR_MASS;
    const waterPercent = (m * WATER_MOLAR_MASS / molarMassValue) * 100;

    const steps = [
      { rule: 'Moles of anhydrous salt', detail: `${fmt(anhydrousG, 5)} g ÷ ${fmt(saltMass, 4)} g/mol = ${fmt(nSalt, 5)} mol ${saltFormula}` },
      { rule: 'Moles of water', detail: `${fmt(waterG, 5)} g ÷ ${fmt(WATER_MOLAR_MASS, 4)} g/mol = ${fmt(nWater, 5)} mol H2O` },
      { rule: 'Water-to-salt ratio', detail: `${fmt(nWater, 5)} ÷ ${fmt(nSalt, 5)} = ${fmt(ratio, 4)}` },
      { rule: 'Whole-number ratio', detail: `${fmt(ratio, 4)} → ${m} H2O per ${d === 1 ? '' : d}${saltFormula} (deviation ${fmt(ratioResult.deviation, 4)})` },
      { rule: 'Hydrate formula', detail: `${hydrateFormulaText} (molar mass ${fmt(molarMassValue, 3)} g/mol, ${fmt(waterPercent, 2)}% water)` },
    ];
    const warnings = [];
    if (ratioResult.deviation > 1e-6) warnings.push(`Rounded the water-to-salt ratio to ${m}/${d} (deviation ${fmt(ratioResult.deviation, 4)}).`);
    if (hasPercent) warnings.push('Calculations use a 100 g basis from the water percentage.');

    return {
      ok: true,
      tool: 'hydrate_formula',
      input: jsonSafe(input),
      formula: hydrateFormulaText,
      hydrate_formula: hydrateFormulaText,
      formula_unicode: formatFormulaUnicode(hydrateFormulaText),
      anhydrous_formula: saltFormula,
      salt_coefficient: d,
      water_coefficient: m,
      water_per_salt: round9(m / d),
      ratio: round9(ratio),
      deviation: round9(ratioResult.deviation),
      counts: orderedCounts,
      elements: { ...orderedCounts },
      molar_mass: round9(molarMassValue),
      anhydrous_mass: round9(d * saltMass),
      water_mass: round9(m * WATER_MOLAR_MASS),
      water_percent: round9(waterPercent),
      anhydrous_percent: round9(100 - waterPercent),
      masses: {
        anhydrous_g: round9(anhydrousG),
        water_g: round9(waterG),
        hydrate_g: round9(hydrateG),
      },
      percent_composition: percentCompositionFromCounts(orderedCounts),
      steps,
      warnings,
      summary: `Hydrate formula: ${hydrateFormulaText} (${fmt(waterPercent, 2)}% water)`,
      latex: `\\ce{${hydrateFormulaText}}`,
    };
  } catch (error) {
    if (error instanceof FormulaError) return failure('hydrate_formula', error.code, error.message, error.details);
    return failure('hydrate_formula', 'HYDRATE_ERROR', error.message || String(error));
  }
}

/** Water percentage of a hydrate written with a dot, e.g. CuSO4·5H2O. */
export function hydrateWaterPercent(formula, options = {}) {
  try {
    const info = parseFormulaDetailed(formula, options);
    if (!info.hydrate) {
      return failure('hydrate_water_percent', 'NOT_A_HYDRATE', `"${info.formula}" has no water-of-crystallisation component.`);
    }
    const isWater = component => {
      const keys = Object.keys(component.counts);
      return keys.length === 2 && component.counts.H === 2 && component.counts.O === 1;
    };
    const waterComponents = info.components.filter(isWater);
    const saltComponents = info.components.filter(c => !isWater(c));
    const waterMass = waterComponents.reduce((sum, c) => sum + c.multiplier * WATER_MOLAR_MASS, 0);
    const waterCoefficient = waterComponents.reduce((sum, c) => sum + c.multiplier, 0);
    const saltCoefficient = saltComponents.length ? saltComponents[0].multiplier : 1;
    const total = info.molar_mass;
    const waterPercent = (waterMass / total) * 100;
    const anhydrousMass = total - waterMass;
    const anhydrousFormulaText = saltComponents.length
      ? formatFormula(saltComponents[0].counts, { order: 'preserve' })
      : null;
    const display = info.formula_canonical;
    const steps = [
      {
        rule: 'Parse hydrate',
        detail: `${display} → ${saltCoefficient > 1 ? `${saltCoefficient} ` : ''}${anhydrousFormulaText ?? 'salt'} + ${waterCoefficient} H2O`,
      },
      {
        rule: 'Water mass per formula unit',
        detail: `${waterCoefficient} × ${fmt(WATER_MOLAR_MASS, 4)} g/mol = ${fmt(waterMass, 4)} g/mol`,
      },
      {
        rule: 'Water percentage',
        detail: `${fmt(waterMass, 4)} ÷ ${fmt(total, 4)} × 100 = ${fmt(waterPercent, 2)}%`,
      },
    ];
    return {
      ok: true,
      tool: 'hydrate_water_percent',
      input: formula,
      formula: display,
      input_formula: info.formula,
      formula_canonical: display,
      formula_unicode: formatFormulaUnicode(display),
      anhydrous_formula: anhydrousFormulaText,
      salt_coefficient: saltCoefficient,
      water_coefficient: waterCoefficient,
      water_per_salt: round9(waterCoefficient / saltCoefficient),
      molar_mass: round9(total),
      water_mass: round9(waterMass),
      anhydrous_mass: round9(anhydrousMass),
      water_percent: round9(waterPercent),
      anhydrous_percent: round9(100 - waterPercent),
      percent_composition: percentCompositionFromCounts(info.counts, info.customWeights),
      warnings: [...info.warnings],
      steps,
      summary: `${display} contains ${fmt(waterPercent, 2)}% water by mass.`,
      latex: `\\ce{${display}}`,
    };
  } catch (error) {
    if (error instanceof FormulaError) return failure('hydrate_water_percent', error.code, error.message, error.details);
    return failure('hydrate_water_percent', 'HYDRATE_ERROR', error.message || String(error));
  }
}

export default {
  ATOMIC_WEIGHTS,
  ELEMENT_NAMES,
  RADIOACTIVE_ELEMENTS,
  DATA_SOURCE,
  WATER_MOLAR_MASS,
  CARBON_DIOXIDE_MOLAR_MASS,
  FormulaError,
  analyzeFormula,
  parseFormula,
  molarMass,
  percentComposition,
  formatFormula,
  formatFormulaUnicode,
  toLatex,
  empiricalFormula,
  molecularFormula,
  combustionAnalysis,
  combustionEquation,
  hydrateFormula,
  hydrateWaterPercent,
};
