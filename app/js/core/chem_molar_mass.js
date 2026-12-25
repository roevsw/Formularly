/**
 * Molar mass and percent composition for chemical formulas.
 *
 * Self-contained ES module: it has no runtime dependencies beyond the shared
 * element data in ./chem_atomic_weights.js and works in the browser, in a
 * service worker and under Node.
 *
 * Features
 *  - Formula parser: elements, nested () and [] groups, hydrates (CuSO4·5H2O),
 *    charges (Fe2+, Fe^2+, Fe^{2+}, SO4^2-, [Fe(CN)6]3-, MnO4^-), isotopes
 *    (^238U, ^{238}_{92}U, [13C], D2O), coefficients (2H2O), state symbols
 *    ((s), (l), (g), (aq)) and LaTeX/Unicode input (H₂O, SO₄²⁻, \ce{...}).
 *  - Exact decimal arithmetic (BigInt, 15 decimal places) so sums and
 *    percentages never accumulate binary floating-point error.
 *  - Molar mass (g/mol) formatted to five significant figures by default,
 *    percent composition, mass fractions, element mass in a sample and
 *    hydrate (water of crystallisation) breakdowns.
 *
 * Atomic weights: CIAAW/IUPAC standard atomic weights (2021, 2024 revisions),
 * see data/atomic_weights.json and docs/DATA-NOTES.md.
 */
import { ATOMIC_WEIGHTS, ISOTOPE_MASSES } from './chem_atomic_weights.js';

// ---------------------------------------------------------------------------
// Errors
// ---------------------------------------------------------------------------

export class FormulaParseError extends Error {
  constructor(message, input = '', index = -1) {
    super(message);
    this.name = 'FormulaParseError';
    this.input = input;
    this.index = index;
  }
}

// ---------------------------------------------------------------------------
// Element and nuclide tables
// ---------------------------------------------------------------------------

export const ELEMENT_DATA = ATOMIC_WEIGHTS.elements;
export const ISOTOPE_DATA = ISOTOPE_MASSES.isotopes;
export const DATA_SOURCE = ATOMIC_WEIGHTS.source;

const ELEMENTS_BY_SYMBOL = new Map(ELEMENT_DATA.map((el) => [el.symbol, el]));
const ELEMENTS_BY_Z = new Map(ELEMENT_DATA.map((el) => [el.Z, el]));
const ISOTOPES_BY_KEY = new Map(
  ISOTOPE_DATA.map((iso) => [`${iso.element}-${iso.massNumber}`, iso]),
);

const SCALE_DIGITS = 15;
const SCALE = 10n ** BigInt(SCALE_DIGITS);

// CODATA 2018 electron molar mass, g/mol (used only for a literal e- term).
export const ELECTRON_MOLAR_MASS = '0.000548579909065';
const ELECTRON_SCALED = (() => {
  const t = '000548579909065';
  return BigInt(t);
})();

// ---------------------------------------------------------------------------
// Small exact-decimal helpers
// ---------------------------------------------------------------------------

/** Parse a decimal string (optionally with an exponent) into a BigInt scaled by 10^15. */
function decimalToScaled(value, inputForError = '') {
  let s = String(value).trim();
  const m = /^([+-]?)(\d+)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/.exec(s);
  if (!m) {
    throw new Error(`Not a decimal number: "${value}"${inputForError ? ` in "${inputForError}"` : ''}`);
  }
  const sign = m[1] === '-' ? -1n : 1n;
  const frac = m[3] || '';
  const exp = m[4] ? parseInt(m[4], 10) : 0;
  let digits = m[2] + frac;
  let pointPos = m[2].length;
  pointPos += exp; // decimal point moves right by exp
  let intPart;
  let fracPart;
  if (pointPos <= 0) {
    intPart = '0';
    fracPart = '0'.repeat(-pointPos) + digits;
  } else if (pointPos >= digits.length) {
    intPart = digits + '0'.repeat(pointPos - digits.length);
    fracPart = '';
  } else {
    intPart = digits.slice(0, pointPos);
    fracPart = digits.slice(pointPos);
  }
  if (fracPart.length > SCALE_DIGITS) {
    // Round half-up to 15 decimal places.
    const keep = fracPart.slice(0, SCALE_DIGITS);
    const rest = fracPart.slice(SCALE_DIGITS);
    let scaled = BigInt((intPart + keep).replace(/^0+(?=\d)/, '') || '0');
    if (rest && rest[0] >= '5') scaled += 1n;
    return sign * scaled;
  }
  const padded = (intPart + fracPart.padEnd(SCALE_DIGITS, '0')).replace(/^0+(?=\d)/, '') || '0';
  return sign * BigInt(padded);
}

/** Exact decimal string for a scaled BigInt, with trailing fractional zeros removed. */
function canonicalDecimal(scaled, scaleDigits = SCALE_DIGITS) {
  const neg = scaled < 0n;
  const abs = neg ? -scaled : scaled;
  const s = abs.toString().padStart(scaleDigits + 1, '0');
  const intPart = s.slice(0, s.length - scaleDigits) || '0';
  const frac = s.slice(s.length - scaleDigits).replace(/0+$/, '');
  return (neg ? '-' : '') + intPart + (frac ? '.' + frac : '');
}

/** Number of significant digits in a canonical decimal string (no leading/trailing zeros). */
function significantDigitCount(canonical) {
  const abs = canonical.replace('-', '');
  const [ip, fp = ''] = abs.split('.');
  const all = (ip.replace(/^0+/, '') + fp);
  if (!all) return 0;
  return all.replace(/0+$/, '').length || all.length;
}

/** Floor(log10(|value|)) for a non-zero canonical decimal string. */
function decimalExponent(canonical) {
  const abs = canonical.replace('-', '');
  const [ip, fp = ''] = abs.split('.');
  const intTrim = ip.replace(/^0+/, '');
  if (intTrim) return intTrim.length - 1;
  const idx = fp.search(/[1-9]/);
  return idx < 0 ? 0 : -(idx + 1);
}

/** Round a scaled value to `sigFigs` significant digits, half-up. */
function roundToSignificant(scaled, sigFigs) {
  if (scaled === 0n) return 0n;
  const canon = canonicalDecimal(scaled);
  if (significantDigitCount(canon) <= sigFigs) return scaled;
  const exp = decimalExponent(canon);
  const gExp = SCALE_DIGITS + exp - sigFigs + 1;
  if (gExp <= 0) return scaled;
  const g = 10n ** BigInt(gExp);
  const neg = scaled < 0n;
  const abs = neg ? -scaled : scaled;
  let q = abs / g;
  const r = abs % g;
  if (r * 2n >= g) q += 1n;
  let out = q * g;
  if (neg) out = -out;
  return out;
}

/** Format a scaled value using either significant figures or fixed decimal places. */
function formatScaled(scaled, { sigFigs = 5, decimals = null } = {}) {
  if (decimals !== null && decimals !== undefined) {
    const d = Math.max(0, Math.trunc(Number(decimals)));
    if (!Number.isFinite(d)) throw new Error('decimals must be a finite number');
    if (d === 0) {
      const neg = scaled < 0n;
      const abs = neg ? -scaled : scaled;
      let q = abs / SCALE;
      const r = abs % SCALE;
      if (r * 2n >= SCALE) q += 1n;
      return (neg ? '-' : '') + q.toString();
    }
    const factor = 10n ** BigInt(d);
    const neg = scaled < 0n;
    const abs = neg ? -scaled : scaled;
    let q = (abs * factor) / SCALE;
    const r = (abs * factor) % SCALE;
    if (r * 2n >= SCALE) q += 1n;
    const s = q.toString().padStart(d + 1, '0');
    return (neg ? '-' : '') + s.slice(0, s.length - d) + '.' + s.slice(s.length - d);
  }
  const sf = Math.max(1, Math.trunc(Number(sigFigs) || 5));
  return canonicalDecimal(roundToSignificant(scaled, sf));
}

/** Round num/den to `decimals` decimal places and return the fixed-point string. */
function formatFixedRatio(num, den, decimals) {
  if (den === 0n) throw new Error('Division by zero');
  const d = Math.max(0, Math.trunc(Number(decimals)));
  if (d === 0) {
    let q = num / den;
    const r = num % den;
    if (r * 2n >= den) q += 1n;
    return q.toString();
  }
  const factor = 10n ** BigInt(d);
  let q = (num * factor) / den;
  const r = (num * factor) % den;
  if (r * 2n >= den) q += 1n;
  const s = q.toString().padStart(d + 1, '0');
  return s.slice(0, s.length - d) + '.' + s.slice(s.length - d);
}

// ---------------------------------------------------------------------------
// Public element lookups
// ---------------------------------------------------------------------------

export function allElements() {
  return ELEMENT_DATA.slice();
}

export function elementBySymbol(symbol) {
  return ELEMENTS_BY_SYMBOL.get(String(symbol)) || null;
}

export function elementByZ(z) {
  return ELEMENTS_BY_Z.get(Number(z)) || null;
}

export function isElementSymbol(symbol) {
  return ELEMENTS_BY_SYMBOL.has(String(symbol));
}

export function atomicNumber(symbol) {
  const el = ELEMENTS_BY_SYMBOL.get(String(symbol));
  return el ? el.Z : 0;
}

export function elementName(symbol) {
  const el = ELEMENTS_BY_SYMBOL.get(String(symbol));
  return el ? el.name : String(symbol);
}

/** Standard atomic weight (abridged/conventional value used for calculations). */
export function atomicWeight(symbol) {
  const el = ELEMENTS_BY_SYMBOL.get(String(symbol));
  return el ? Number(el.weight) : null;
}

export function atomicWeightString(symbol) {
  const el = ELEMENTS_BY_SYMBOL.get(String(symbol));
  return el ? el.weight : null;
}

/** Exact nuclide mass from the NIST table, or null when not tabulated. */
export function isotopeMass(element, massNumber) {
  const iso = ISOTOPES_BY_KEY.get(`${element}-${Number(massNumber)}`);
  return iso ? Number(iso.mass) : null;
}

/** CIAAW interval or standard uncertainty for an element's atomic weight. */
export function atomicWeightRange(symbol) {
  const el = ELEMENTS_BY_SYMBOL.get(String(symbol));
  if (!el) return null;
  if (el.interval) {
    return {
      low: Number(canonicalDecimal(decimalToScaled(String(el.interval[0])))),
      high: Number(canonicalDecimal(decimalToScaled(String(el.interval[1])))),
      kind: 'interval',
    };
  }
  if (el.uncertainty !== null && el.uncertainty !== undefined) {
    const w = decimalToScaled(el.weight);
    const u = decimalToScaled(String(el.uncertainty));
    return {
      low: Number(canonicalDecimal(w - u)),
      high: Number(canonicalDecimal(w + u)),
      kind: 'uncertainty',
    };
  }
  const w = Number(el.weight);
  return { low: w, high: w, kind: 'mass-number' };
}

// ---------------------------------------------------------------------------
// Formula normalisation
// ---------------------------------------------------------------------------

const SUBSCRIPT_DIGITS = {
  '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4',
  '₅': '5', '₆': '6', '₇': '7', '₈': '8', '₉': '9',
};
const SUPERSCRIPT_CHARS = {
  '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4',
  '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9',
  '⁺': '+', '⁻': '-',
};

/**
 * Normalise a formula typed as plain text, Unicode sub/superscript chemistry
 * or simple LaTeX (\\ce{...}, \\mathrm{...}, H_2O, SO_4^{2-}).
 */
export function normalizeFormula(input) {
  let s = String(input ?? '').trim();
  if (!s) return '';
  // Math delimiters
  s = s.replace(/^\$+/, '').replace(/\$+$/, '').trim();
  s = s.replace(/^\\\(/, '').replace(/\\\)$/, '').trim();
  // Unwrap LaTeX wrappers around the whole formula
  for (let guard = 0; guard < 8; guard++) {
    const m = /^\\(?:ce|pu|mathrm|text|mathbf|mathit|operatorname|cee)\s*\{([\s\S]*)\}$/.exec(s);
    if (!m) break;
    s = m[1].trim();
  }
  s = s.replace(/\\left|\\right/g, '');
  s = s.replace(/\\[,;:!]/g, ' ');
  s = s.replace(/\\(?:quad|qquad|space)\b/g, ' ');
  s = s.replace(/\\(?:cdot|cdotp|bullet|ast)\b/g, '·');
  // Unwrap inline \mathrm{...} / \text{...} groups (repeat for nesting)
  for (let guard = 0; guard < 8; guard++) {
    const next = s.replace(/\\(?:mathrm|text|mathbf|mathit|operatorname)\s*\{([^{}]*)\}/g, '$1');
    if (next === s) break;
    s = next;
  }
  // Unicode superscripts become ^... (Fe²⁺ -> Fe^2+; ²³⁸U -> ^238U)
  s = s.replace(/[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+/g, (run) =>
    '^' + Array.from(run, (ch) => SUPERSCRIPT_CHARS[ch]).join(''));
  // Unicode subscript digits
  s = s.replace(/[₀₁₂₃₄₅₆₇₈₉]/g, (ch) => SUBSCRIPT_DIGITS[ch]);
  // Unicode signs and dots
  s = s.replace(/[−–]/g, '-');
  s = s.replace(/[•∙⋅●]/g, '·');
  s = s.replace(/[↑↓]/g, (ch) => (ch === '↑' ? ' ↑ ' : ' ↓ '));
  s = s.replace(/\s+/g, ' ').trim();
  return s;
}

// ---------------------------------------------------------------------------
// Formula parser
// ---------------------------------------------------------------------------

function readSignRun(src, i) {
  const ch = src[i];
  if (ch !== '+' && ch !== '-' && ch !== '−') return null;
  const sign = ch === '+' ? 1 : -1;
  let j = i;
  while (j < src.length) {
    const c = src[j];
    if (c !== '+' && c !== '-' && c !== '−') break;
    if ((c === '+' ? 1 : -1) !== sign) break;
    j++;
  }
  return { sign, length: j - i };
}

function isTerminalPosition(src, i) {
  let j = i;
  while (j < src.length && (src[j] === ' ' || src[j] === '\t')) j++;
  if (j >= src.length) return true;
  const c = src[j];
  return c === ')' || c === ']' || c === '·' || c === '.' || c === '*' || c === ',' || c === ';';
}

function readCaretCharge(src, i, inputForError) {
  // src[i] === '^'
  let j = i + 1;
  let braced = false;
  if (src[j] === '{') { braced = true; j++; }
  let d1 = '';
  while (j < src.length && /\d/.test(src[j])) { d1 += src[j]; j++; }
  let sign = '';
  if (src[j] === '+' || src[j] === '-' || src[j] === '−') {
    sign = src[j] === '+' ? '+' : '-';
    j++;
  }
  let d2 = '';
  while (j < src.length && /\d/.test(src[j])) { d2 += src[j]; j++; }
  if (braced) {
    if (src[j] !== '}') {
      throw new FormulaParseError(`Unclosed charge group in "${src}"`, inputForError, i);
    }
    j++;
  }
  if (!sign) {
    throw new FormulaParseError(`Expected a charge sign after "^" in "${src}"`, inputForError, i);
  }
  if (d1 && d2) {
    throw new FormulaParseError(`Ambiguous charge after "^" in "${src}"`, inputForError, i);
  }
  const digits = d1 || d2;
  const magnitude = digits ? parseInt(digits, 10) : 1;
  if (!(magnitude >= 1)) {
    throw new FormulaParseError(`Invalid charge magnitude in "${src}"`, inputForError, i);
  }
  return { charge: (sign === '+' ? 1 : -1) * magnitude, next: j };
}

function readCountAndCharge(src, i, atomsSeenBefore, inputForError) {
  let countStr = '';
  if (src[i] === '_') {
    i++;
    if (src[i] === '{') {
      const j = src.indexOf('}', i);
      if (j < 0) {
        throw new FormulaParseError(`Unclosed subscript in "${src}"`, inputForError, i);
      }
      countStr = src.slice(i + 1, j);
      i = j + 1;
    } else {
      const m = /^\d+/.exec(src.slice(i));
      if (!m) {
        throw new FormulaParseError(`Expected subscript digits after "_" in "${src}"`, inputForError, i);
      }
      countStr = m[0];
      i += m[0].length;
    }
    if (!/^\d+$/.test(countStr)) {
      throw new FormulaParseError(`Invalid subscript "${countStr}" in "${src}"`, inputForError, i);
    }
  } else if (/\d/.test(src[i] || '')) {
    const m = /^\d+/.exec(src.slice(i));
    countStr = m[0];
    i += m[0].length;
  }
  let count = countStr ? parseInt(countStr, 10) : 1;
  // Caret: either a charge (SO4^2-, Fe^{3+}, MnO4^-) or the next
  // isotope prefix (^{13}C^{18}O2).
  if (src[i] === '^') {
    if (tryParseCaretIsotope(src, i)) return { count, charge: 0, next: i };
    const c = readCaretCharge(src, i, inputForError);
    return { count, charge: c.charge, next: c.next };
  }
  // Sign-then-digits charge: Fe+3, SO4-2
  const sd = /^([+-])(\d+)/.exec(src.slice(i));
  if (sd && isTerminalPosition(src, i + sd[0].length)) {
    return {
      count,
      charge: (sd[1] === '+' ? 1 : -1) * parseInt(sd[2], 10),
      next: i + sd[0].length,
    };
  }
  // Trailing sign(s): Fe2+, NH4+, SO42-, Fe+++
  const run = readSignRun(src, i);
  if (run) {
    const terminal = isTerminalPosition(src, i + run.length);
    if (!terminal) {
      return { count, charge: run.sign * run.length, next: i + run.length };
    }
    let magnitude;
    if (run.length > 1) {
      magnitude = run.length;
    } else if (countStr) {
      const lastDigit = countStr[countStr.length - 1];
      if (countStr.length === 1) {
        if (atomsSeenBefore === 0) {
          magnitude = parseInt(countStr, 10);
          count = 1;
        } else {
          magnitude = 1;
        }
      } else if (countStr.length === 2 && lastDigit !== '0') {
        count = parseInt(countStr[0], 10);
        magnitude = parseInt(countStr[1], 10);
      } else {
        magnitude = 1;
      }
    } else {
      magnitude = 1;
    }
    if (!(magnitude >= 1)) {
      throw new FormulaParseError(`Invalid charge magnitude in "${src}"`, inputForError, i);
    }
    return { count, charge: run.sign * magnitude, next: i + run.length };
  }
  return { count, charge: 0, next: i };
}

function findClosingBracket(src, i, inputForError) {
  const stack = [];
  for (let j = i; j < src.length; j++) {
    const c = src[j];
    if (c === '(') stack.push(')');
    else if (c === '[') stack.push(']');
    else if (c === ')' || c === ']') {
      if (!stack.length || stack[stack.length - 1] !== c) {
        throw new FormulaParseError(`Mismatched bracket "${c}" in "${src}"`, inputForError, j);
      }
      stack.pop();
      if (!stack.length) return { index: j };
    }
  }
  throw new FormulaParseError(`Unclosed bracket in "${src}"`, inputForError, i);
}

function readGroupSuffix(src, i, inputForError) {
  let mult = 1;
  let suffixCharge = 0;
  if (src[i] === '^') {
    const c = readCaretCharge(src, i, inputForError);
    return { mult, suffixCharge: c.charge, next: c.next };
  }
  let multStr = '';
  if (src[i] === '_') {
    i++;
    if (src[i] === '{') {
      const j = src.indexOf('}', i);
      if (j < 0) throw new FormulaParseError(`Unclosed subscript in "${src}"`, inputForError, i);
      multStr = src.slice(i + 1, j);
      i = j + 1;
    } else {
      const m = /^\d+/.exec(src.slice(i));
      if (!m) throw new FormulaParseError(`Expected subscript digits after "_" in "${src}"`, inputForError, i);
      multStr = m[0];
      i += m[0].length;
    }
    if (!/^\d+$/.test(multStr)) {
      throw new FormulaParseError(`Invalid subscript "${multStr}" in "${src}"`, inputForError, i);
    }
  } else if (/\d/.test(src[i] || '')) {
    const m = /^\d+/.exec(src.slice(i));
    multStr = m[0];
    i += m[0].length;
  }
  if (multStr && src[i] === '^') {
    const c = readCaretCharge(src, i, inputForError);
    return { mult: parseInt(multStr, 10), suffixCharge: c.charge, next: c.next };
  }
  if (multStr) {
    const run = readSignRun(src, i);
    if (run && isTerminalPosition(src, i + run.length)) {
      // [Fe(CN)6]3- : digits followed by a terminal sign are the charge
      const magnitude = run.length > 1 ? run.length : parseInt(multStr, 10);
      return { mult: 1, suffixCharge: run.sign * magnitude, next: i + run.length };
    }
    mult = parseInt(multStr, 10);
  }
  if (src[i] === '^') {
    const c = readCaretCharge(src, i, inputForError);
    return { mult, suffixCharge: c.charge, next: c.next };
  }
  const sd = /^([+-])(\d+)/.exec(src.slice(i));
  if (sd && isTerminalPosition(src, i + sd[0].length)) {
    return {
      mult,
      suffixCharge: (sd[1] === '+' ? 1 : -1) * parseInt(sd[2], 10),
      next: i + sd[0].length,
    };
  }
  const run = readSignRun(src, i);
  if (run) {
    return { mult, suffixCharge: run.sign * run.length, next: i + run.length };
  }
  return { mult, suffixCharge: 0, next: i };
}

function validSymbolFrom(candidate) {
  if (ELEMENTS_BY_SYMBOL.has(candidate)) return candidate;
  if (candidate.length === 2 && ELEMENTS_BY_SYMBOL.has(candidate[0])) return candidate[0];
  return null;
}

function tryParseCaretIsotope(src, i) {
  // ^238U, ^{238}U, ^{238}_{92}U
  const rest = src.slice(i);
  const m = /^\^(?:\{(\d+)\}|(\d+))(?:_{?(\d+)\}?)?([A-Z][a-z]?)/.exec(rest);
  if (!m) return null;
  const massNumber = parseInt(m[1] || m[2], 10);
  const atomicNumber = m[3] ? parseInt(m[3], 10) : null;
  const rawSym = m[4];
  let sym = validSymbolFrom(rawSym);
  if (!sym) return null;
  let consumed = m[0].length;
  if (sym.length < rawSym.length) consumed -= rawSym.length - sym.length;
  return { element: sym, massNumber, atomicNumber, next: i + consumed };
}

function tryParseUnderscoreIsotope(src, i) {
  // _{92}^{238}U and _92^238U
  const rest = src.slice(i);
  const m = /^_(?:\{(\d+)\}|(\d+))\^(?:\{(\d+)\}|(\d+))([A-Z][a-z]?)/.exec(rest);
  if (!m) return null;
  const atomicNumber = parseInt(m[1] || m[2], 10);
  const massNumber = parseInt(m[3] || m[4], 10);
  const rawSym = m[5];
  const sym = validSymbolFrom(rawSym);
  if (!sym) return null;
  let consumed = m[0].length;
  if (sym.length < rawSym.length) consumed -= rawSym.length - sym.length;
  return { element: sym, massNumber, atomicNumber, next: i + consumed };
}

function tryParseBracketIsotope(src, i) {
  // [238U], [13C]
  const rest = src.slice(i);
  const m = /^\[(\d+)([A-Z][a-z]?)\]/.exec(rest);
  if (!m) return null;
  const sym = validSymbolFrom(m[2]);
  if (!sym || sym.length !== m[2].length) return null;
  return { element: sym, massNumber: parseInt(m[1], 10), next: i + m[0].length };
}

function parseSequence(src, inputForError) {
  const counts = new Map();
  const order = [];
  const isotopes = new Map();
  let charge = 0;
  let atomsSeen = 0;
  let freeElectrons = 0;
  let i = 0;
  const n = src.length;

  const addCount = (key, sym, count, isoMeta) => {
    if (!Number.isInteger(count) || count <= 0) {
      throw new FormulaParseError(`Invalid atom count ${count} in "${src}"`, inputForError, i);
    }
    counts.set(key, (counts.get(key) || 0) + count);
    if (!order.includes(sym)) order.push(sym);
    atomsSeen += count;
    if (isoMeta) {
      const prev = isotopes.get(key);
      if (prev) prev.count += count;
      else isotopes.set(key, {
        element: sym,
        massNumber: isoMeta.massNumber,
        count,
        label: isoMeta.label ?? null,
      });
    }
  };

  while (i < n) {
    const ch = src[i];
    if (ch === ' ' || ch === '\t') { i++; continue; }

    if (ch === '[') {
      const iso = tryParseBracketIsotope(src, i);
      if (iso) {
        i = iso.next;
        const suffix = readCountAndCharge(src, i, atomsSeen, inputForError);
        i = suffix.next;
        addCount(`${iso.element}-${iso.massNumber}`, iso.element, suffix.count, {
          massNumber: iso.massNumber,
        });
        charge += suffix.charge;
        continue;
      }
    }

    if (ch === '(' || ch === '[') {
      const close = findClosingBracket(src, i, inputForError);
      const inner = src.slice(i + 1, close.index);
      const innerRes = parseSequence(inner, inputForError);
      i = close.index + 1;
      const suffix = readGroupSuffix(src, i, inputForError);
      i = suffix.next;
      const mult = suffix.mult;
      for (const [key, cnt] of innerRes.counts) {
        counts.set(key, (counts.get(key) || 0) + cnt * mult);
      }
      for (const sym of innerRes.order) {
        if (!order.includes(sym)) order.push(sym);
      }
      for (const [key, meta] of innerRes.isotopes) {
        const prev = isotopes.get(key);
        if (prev) prev.count += meta.count * mult;
        else isotopes.set(key, { ...meta, count: meta.count * mult });
      }
      atomsSeen += innerRes.atomsSeen * mult;
      charge += innerRes.charge * mult + suffix.suffixCharge;
      freeElectrons += innerRes.freeElectrons * mult;
      continue;
    }

    if (ch === '^') {
      const iso = tryParseCaretIsotope(src, i);
      if (!iso) {
        throw new FormulaParseError(`Unexpected "^" in "${src}"`, inputForError, i);
      }
      i = iso.next;
      const suffix = readCountAndCharge(src, i, atomsSeen, inputForError);
      i = suffix.next;
      addCount(`${iso.element}-${iso.massNumber}`, iso.element, suffix.count, {
        massNumber: iso.massNumber,
      });
      charge += suffix.charge;
      continue;
    }

    if (ch === '_') {
      const iso = tryParseUnderscoreIsotope(src, i);
      if (!iso) {
        throw new FormulaParseError(`Unexpected "_" in "${src}"`, inputForError, i);
      }
      i = iso.next;
      const suffix = readCountAndCharge(src, i, atomsSeen, inputForError);
      i = suffix.next;
      addCount(`${iso.element}-${iso.massNumber}`, iso.element, suffix.count, {
        massNumber: iso.massNumber,
      });
      charge += suffix.charge;
      continue;
    }

    if (ch === 'e') {
      const m = /^e(?:\^)?\{?([+-])\}?/.exec(src.slice(i));
      if (m) {
        const sign = m[1] === '+' ? 1 : -1;
        charge += sign;
        freeElectrons += 1;
        atomsSeen += 1;
        i += m[0].length;
        continue;
      }
    }

    const em = /^[A-Z][a-z]?/.exec(src.slice(i));
    if (em) {
      let candidate = em[0];
      let sym = null;
      let isoMass = null;
      let isoLabel = null;
      if (ELEMENTS_BY_SYMBOL.has(candidate)) {
        sym = candidate;
      } else if (candidate.length === 2 && ELEMENTS_BY_SYMBOL.has(candidate[0])) {
        candidate = candidate[0];
        sym = candidate;
      } else if (candidate === 'D') {
        candidate = 'D';
        sym = 'H';
        isoMass = 2;
        isoLabel = 'D';
      } else if (candidate === 'T') {
        candidate = 'T';
        sym = 'H';
        isoMass = 3;
        isoLabel = 'T';
      } else {
        throw new FormulaParseError(
          `Unknown element symbol "${candidate}" in "${src}"`, inputForError, i,
        );
      }
      i += candidate.length;
      const suffix = readCountAndCharge(src, i, atomsSeen, inputForError);
      i = suffix.next;
      if (isoMass !== null) {
        addCount(`${sym}-${isoMass}`, sym, suffix.count, { massNumber: isoMass, label: isoLabel });
      } else {
        addCount(sym, sym, suffix.count, null);
      }
      charge += suffix.charge;
      continue;
    }

    throw new FormulaParseError(
      `Unexpected character "${ch}" in formula "${src}"`, inputForError, i,
    );
  }

  return { counts, charge, order, atomsSeen, isotopes, freeElectrons };
}

function splitHydrateParts(text) {
  const parts = [];
  let depth = 0;
  let cur = '';
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (ch === '(' || ch === '[') depth++;
    else if (ch === ')' || ch === ']') depth = Math.max(0, depth - 1);
    if (depth === 0 && (ch === '·' || ch === '.' || ch === '*' || ch === '⋅')) {
      parts.push(cur);
      cur = '';
    } else {
      cur += ch;
    }
  }
  parts.push(cur);
  return parts.map((p) => p.trim()).filter((p) => p.length > 0);
}

function isWaterComposition(elements, charge) {
  if (charge !== 0) return false;
  const keys = Object.keys(elements);
  return keys.length === 2 && elements.H === 2 * elements.O && elements.O > 0;
}

/**
 * Parse a single chemical species.
 *
 * @param {string} input formula text
 * @returns {object} parsed species with elements, counts, charge, state, components
 */
export function parseFormula(input) {
  if (typeof input !== 'string') throw new TypeError('Formula must be a string');
  const original = input;
  if (!input.trim()) throw new FormulaParseError('Empty formula', original, 0);
  const normalized = normalizeFormula(input);
  if (!normalized) throw new FormulaParseError('Empty formula', original, 0);
  if (/->|<-|→|←|⇌|⇄|=>|⟶|⟹|⟺|=/.test(normalized)) {
    throw new FormulaParseError(
      `"${input}" looks like an equation; parse a single species at a time`,
      original,
      0,
    );
  }

  const states = [];
  let work = normalized;
  work = work.replace(/\(\s*(s|l|g|aq|cr|am)\s*\)/g, (_m, st) => {
    states.push(st);
    return ' ';
  });
  work = work.replace(/↑/g, () => { states.push('g'); return ' '; });
  work = work.replace(/↓/g, () => { states.push('s'); return ' '; });
  work = work.replace(/\s+/g, ' ').trim();
  if (!work) throw new FormulaParseError(`No chemical formula in "${input}"`, original, 0);

  // Element-massNumber nuclide notation: U-238, C-14 (mass number must be >= Z).
  const dashIso = /^([A-Z][a-z]?)-(\d+)$/.exec(work);
  if (dashIso) {
    const sym = validSymbolFrom(dashIso[1]);
    const massNumber = parseInt(dashIso[2], 10);
    if (sym && massNumber >= atomicNumber(sym)) {
      const elements = { [sym]: 1 };
      return {
        input: original,
        formula: work,
        coefficient: 1,
        elements,
        elementOrder: [sym],
        counts: { [`${sym}-${massNumber}`]: 1 },
        charge: 0,
        state: states[0] || null,
        states,
        components: [{
          formula: work,
          coefficient: 1,
          elements: { ...elements },
          countMap: { [`${sym}-${massNumber}`]: 1 },
          charge: 0,
          water: false,
        }],
        waterOfCrystallization: 0,
        isotopes: [{ element: sym, massNumber, count: 1, label: null }],
        hasIsotopes: true,
        freeElectrons: 0,
      };
    }
  }

  // Leading stoichiometric coefficient applies to the whole species.
  let coefficient = 1;
  const lead = /^(\d+(?:\.\d+)?)\s*/.exec(work);
  if (lead) {
    const rest = work.slice(lead[0].length).trim();
    if (!rest) {
      throw new FormulaParseError('A coefficient must be followed by a formula', original, 0);
    }
    coefficient = Number(lead[1]);
    if (!Number.isFinite(coefficient) || coefficient <= 0) {
      throw new FormulaParseError(`Invalid coefficient "${lead[1]}"`, original, 0);
    }
    work = rest;
  }

  const rawParts = splitHydrateParts(work);
  if (!rawParts.length) throw new FormulaParseError(`No chemical formula in "${input}"`, original, 0);

  const totalCounts = new Map();
  const totalIsotopes = new Map();
  const elementOrder = [];
  const components = [];
  let totalCharge = 0;
  let freeElectrons = 0;
  let waterOfCrystallization = 0;

  for (let idx = 0; idx < rawParts.length; idx++) {
    let partBody = rawParts[idx];
    let partCoeff = 1;
    const pm = /^(\d+(?:\.\d+)?)\s*/.exec(partBody);
    if (pm) {
      const rest = partBody.slice(pm[0].length).trim();
      if (!rest) {
        throw new FormulaParseError(`Hydrate multiplier "${pm[1]}" has no formula`, original, 0);
      }
      partCoeff = Number(pm[1]);
      if (!Number.isFinite(partCoeff) || partCoeff <= 0) {
        throw new FormulaParseError(`Invalid hydrate multiplier "${pm[1]}"`, original, 0);
      }
      partBody = rest;
    }
    if (idx === 0) partCoeff = 1; // the leading number is the overall coefficient

    const res = parseSequence(partBody, original);
    const partElements = {};
    for (const sym of res.order) partElements[sym] = 0;
    for (const [key, cnt] of res.counts) {
      const sym = key.includes('-') ? key.slice(0, key.lastIndexOf('-')) : key;
      partElements[sym] = (partElements[sym] || 0) + cnt;
      totalCounts.set(key, (totalCounts.get(key) || 0) + cnt * partCoeff);
      if (!elementOrder.includes(sym)) elementOrder.push(sym);
    }
    for (const [key, meta] of res.isotopes) {
      const prev = totalIsotopes.get(key);
      if (prev) prev.count += meta.count * partCoeff;
      else totalIsotopes.set(key, { ...meta, count: meta.count * partCoeff });
    }
    totalCharge += res.charge * partCoeff;
    freeElectrons += res.freeElectrons * partCoeff;
    const water = isWaterComposition(partElements, res.charge);
    if (idx > 0 && water) waterOfCrystallization += (partElements.O || 0) * partCoeff;
    components.push({
      formula: partBody,
      coefficient: idx === 0 ? 1 : partCoeff,
      elements: partElements,
      countMap: Object.fromEntries(res.counts),
      charge: res.charge,
      water,
    });
  }

  const elements = {};
  for (const sym of elementOrder) elements[sym] = 0;
  const counts = {};
  for (const [key, cnt] of totalCounts) {
    counts[key] = cnt;
    const sym = key.includes('-') ? key.slice(0, key.lastIndexOf('-')) : key;
    elements[sym] += cnt;
  }

  return {
    input: original,
    formula: work,
    coefficient,
    elements,
    elementOrder,
    counts,
    charge: totalCharge,
    state: states[0] || null,
    states,
    components,
    waterOfCrystallization,
    isotopes: Array.from(totalIsotopes.values()),
    hasIsotopes: totalIsotopes.size > 0,
    freeElectrons,
  };
}

// ---------------------------------------------------------------------------
// Species normalisation for objects and count maps
// ---------------------------------------------------------------------------

function normaliseCountsObject(counts, inputLabel) {
  const out = new Map();
  for (const [rawKey, rawCount] of Object.entries(counts)) {
    let key = String(rawKey);
    const count = typeof rawCount === 'number' ? rawCount : Number(rawCount);
    if (!Number.isFinite(count) || count < 0) {
      throw new Error(`Invalid count for "${key}" in ${inputLabel}`);
    }
    if (count === 0) continue;
    if (!Number.isInteger(count)) {
      throw new Error(`Count for "${key}" in ${inputLabel} must be a whole number`);
    }
    if (key === 'D') key = 'H-2';
    else if (key === 'T') key = 'H-3';
    if (key.includes('-')) {
      const idx = key.lastIndexOf('-');
      const sym = key.slice(0, idx);
      const mn = parseInt(key.slice(idx + 1), 10);
      if (!ELEMENTS_BY_SYMBOL.has(sym) || !Number.isFinite(mn) || mn <= 0) {
        throw new Error(`Unknown nuclide "${key}" in ${inputLabel}`);
      }
    } else if (!ELEMENTS_BY_SYMBOL.has(key)) {
      throw new Error(`Unknown element "${key}" in ${inputLabel}`);
    }
    out.set(key, (out.get(key) || 0) + count);
  }
  return out;
}

function speciesFromCounts(countMap, extra = {}) {
  const counts = {};
  const elements = {};
  const elementOrder = [];
  const isotopes = [];
  for (const [key, cnt] of countMap) {
    counts[key] = cnt;
    const sym = key.includes('-') ? key.slice(0, key.lastIndexOf('-')) : key;
    if (!(sym in elements)) { elements[sym] = 0; elementOrder.push(sym); }
    elements[sym] += cnt;
    if (key.includes('-')) {
      isotopes.push({
        element: sym,
        massNumber: parseInt(key.slice(key.lastIndexOf('-') + 1), 10),
        count: cnt,
        label: null,
      });
    }
  }
  const formula = extra.formula || formulaFromCounts(elements, { order: elementOrder });
  const components = extra.components || [{
    formula,
    coefficient: 1,
    elements: { ...elements },
    countMap: { ...counts },
    charge: extra.charge || 0,
    water: false,
  }];
  return {
    input: extra.input ?? null,
    formula,
    coefficient: extra.coefficient ?? 1,
    elements,
    elementOrder,
    counts,
    charge: extra.charge ?? 0,
    state: extra.state ?? null,
    states: extra.states ?? [],
    components,
    waterOfCrystallization: extra.waterOfCrystallization ?? 0,
    isotopes,
    hasIsotopes: isotopes.length > 0,
    freeElectrons: extra.freeElectrons ?? 0,
  };
}

function toSpecies(input) {
  if (typeof input === 'string') return parseFormula(input);
  if (input instanceof Map) {
    return speciesFromCounts(normaliseCountsObject(Object.fromEntries(input), 'count map'));
  }
  if (input && typeof input === 'object') {
    if (input.counts && typeof input.counts === 'object') {
      const map = normaliseCountsObject(input.counts, 'parsed formula');
      return speciesFromCounts(map, {
        formula: input.formula,
        coefficient: input.coefficient,
        charge: input.charge,
        state: input.state,
        states: input.states,
        components: input.components,
        waterOfCrystallization: input.waterOfCrystallization,
        freeElectrons: input.freeElectrons,
        input: input.input,
      });
    }
    if (input.elements && typeof input.elements === 'object') {
      const map = normaliseCountsObject(input.elements, 'element counts');
      return speciesFromCounts(map, {
        formula: input.raw || input.formula,
        charge: input.charge ?? 0,
        state: input.state ?? null,
        states: input.states ?? [],
        freeElectrons: input.freeElectrons ?? 0,
        input: input.input ?? null,
      });
    }
    const map = normaliseCountsObject(input, 'count map');
    return speciesFromCounts(map);
  }
  throw new TypeError('Expected a formula string, element-count map or parsed formula');
}

// ---------------------------------------------------------------------------
// Mass and composition
// ---------------------------------------------------------------------------

function scaledWeightForKey(key, options, warnings) {
  const overrides = options && options.weights ? options.weights : null;
  if (overrides && overrides[key] !== undefined && overrides[key] !== null) {
    return decimalToScaled(String(overrides[key]), key);
  }
  if (key.includes('-')) {
    const idx = key.lastIndexOf('-');
    const sym = key.slice(0, idx);
    const massNumber = parseInt(key.slice(idx + 1), 10);
    if (overrides && overrides[sym] !== undefined && overrides[sym] !== null) {
      // An element-level override applies to all of its nuclides unless the
      // exact nuclide key was supplied.
      return decimalToScaled(String(overrides[sym]), key);
    }
    const iso = ISOTOPES_BY_KEY.get(key);
    if (iso) return decimalToScaled(iso.mass, key);
    warnings.push(
      `Nuclide ${key} is not in the isotope mass table; mass number ${massNumber} was used.`,
    );
    return BigInt(massNumber) * SCALE;
  }
  if (overrides && overrides[key] !== undefined && overrides[key] !== null) {
    return decimalToScaled(String(overrides[key]), key);
  }
  const el = ELEMENTS_BY_SYMBOL.get(key);
  if (!el) throw new Error(`Unknown element "${key}"`);
  return decimalToScaled(el.weight, key);
}

function elementOfKey(key) {
  return key.includes('-') ? key.slice(0, key.lastIndexOf('-')) : key;
}

function computeMass(species, options) {
  const warnings = [];
  const perElement = new Map();
  const perElementCount = new Map();
  let total = 0n;
  for (const [key, cnt] of Object.entries(species.counts)) {
    const w = scaledWeightForKey(key, options, warnings);
    const subtotal = w * BigInt(cnt);
    total += subtotal;
    const sym = elementOfKey(key);
    perElement.set(sym, (perElement.get(sym) || 0n) + subtotal);
    perElementCount.set(sym, (perElementCount.get(sym) || 0) + cnt);
  }
  if (species.freeElectrons) {
    total += ELECTRON_SCALED * BigInt(species.freeElectrons);
  }
  return { total, perElement, perElementCount, warnings };
}

function compositionEntries(species, massInfo, options) {
  const percentDecimals = options.percentDecimals === undefined ? 2 : options.percentDecimals;
  const total = massInfo.total;
  const entries = [];
  let percentSumUnits = 0n;
  const unitFactor = 10n ** BigInt(Math.max(0, Math.trunc(percentDecimals)));
  for (const sym of species.elementOrder) {
    const massScaled = massInfo.perElement.get(sym) || 0n;
    const count = massInfo.perElementCount.get(sym) || 0;
    const el = ELEMENTS_BY_SYMBOL.get(sym);
    const percentText = total === 0n ? '0' : formatFixedRatio(massScaled * 100n, total, percentDecimals);
    const percentUnits = total === 0n
      ? 0n
      : (() => {
        let q = (massScaled * 100n * unitFactor) / total;
        const r = (massScaled * 100n * unitFactor) % total;
        if (r * 2n >= total) q += 1n;
        return q;
      })();
    percentSumUnits += percentUnits;
    const massFraction = total === 0n ? 0 : Number(massScaled) / Number(total);
    entries.push({
      element: sym,
      name: el ? el.name : sym,
      count,
      atomicWeight: el ? Number(el.weight) : null,
      atomicWeightText: el ? el.weight : null,
      mass: Number(canonicalDecimal(massScaled)),
      massText: canonicalDecimal(massScaled),
      massFraction,
      percentValue: massFraction * 100,
      percent: Number(percentText),
      percentText,
    });
  }
  let percentSumText = formatFixedUnits(percentSumUnits, percentDecimals);
  let percentSum = Number(percentSumText);
  let residualUnits = 0n;
  if (percentSumUnits !== 100n * unitFactor) {
    residualUnits = 100n * unitFactor - percentSumUnits;
  }
  if (options.adjustTo100 && residualUnits !== 0n && entries.length > 0) {
    let best = 0;
    for (let i = 1; i < entries.length; i++) {
      if (entries[i].percent > entries[best].percent) best = i;
    }
    const e = entries[best];
    const scaled = BigInt(Math.round(e.percent * Number(unitFactor))) + residualUnits;
    const text = formatFixedUnits(scaled, percentDecimals);
    e.percentText = text;
    e.percent = Number(text);
    percentSumUnits = 100n * unitFactor;
    percentSumText = formatFixedUnits(percentSumUnits, percentDecimals);
    percentSum = Number(percentSumText);
  }
  return { entries, percentSum, percentSumText, percentResidual: Number(formatFixedUnits(
    residualUnits === 0n ? 0n : residualUnits, percentDecimals,
  )) };
}

function formatFixedUnits(units, decimals) {
  const d = Math.max(0, Math.trunc(decimals));
  const neg = units < 0n;
  const abs = neg ? -units : units;
  const s = abs.toString().padStart(d + 1, '0');
  const body = d === 0 ? s : s.slice(0, s.length - d) + '.' + s.slice(s.length - d);
  return (neg ? '-' : '') + body;
}

/**
 * Full molar-mass and percent-composition report for a formula.
 *
 * @param {string|object} formula formula text, parsed formula or element map
 * @param {object} [options]
 * @param {number} [options.sigFigs=5] significant figures for the molar mass
 * @param {number|null} [options.decimals=null] fixed decimal places (overrides sigFigs)
 * @param {number} [options.percentDecimals=2] decimal places for percentages
 * @param {boolean} [options.adjustTo100=false] adjust the largest percentage so they sum to 100
 * @param {object} [options.weights] optional atomic-weight overrides, e.g. {H: 1.008}
 */
export function analyzeFormula(formula, options = {}) {
  const species = toSpecies(formula);
  const massInfo = computeMass(species, options);
  const exact = canonicalDecimal(massInfo.total);
  const formatted = formatScaled(massInfo.total, options);
  const comp = compositionEntries(species, massInfo, options);
  const value = Number(exact);
  const components = (species.components || []).map((c) => {
    const map = normaliseCountsObject(c.countMap || c.elements, 'component');
    let subtotal = 0n;
    for (const [key, cnt] of map) subtotal += scaledWeightForKey(key, options, []) * BigInt(cnt);
    subtotal *= BigInt(c.coefficient || 1);
    return {
      formula: c.formula,
      coefficient: c.coefficient || 1,
      elements: { ...c.elements },
      charge: c.charge || 0,
      water: !!c.water,
      mass: Number(canonicalDecimal(subtotal)),
      massText: canonicalDecimal(subtotal),
    };
  });
  return {
    input: species.input,
    formula: species.formula,
    coefficient: species.coefficient,
    charge: species.charge,
    state: species.state,
    states: species.states,
    elements: { ...species.elements },
    elementOrder: species.elementOrder.slice(),
    counts: { ...species.counts },
    isotopes: species.isotopes.map((x) => ({ ...x })),
    hasIsotopes: species.hasIsotopes,
    freeElectrons: species.freeElectrons,
    waterOfCrystallization: species.waterOfCrystallization,
    components,
    molarMass: value,
    value,
    rounded: Number(formatted),
    exact,
    formatted,
    unit: 'g/mol',
    display: `${formatted} g/mol`,
    sigFigs: options.sigFigs === undefined ? 5 : options.sigFigs,
    decimals: options.decimals === undefined ? null : options.decimals,
    composition: comp.entries,
    percentComposition: comp.entries,
    percentSum: comp.percentSum,
    percentSumText: comp.percentSumText,
    percentResidual: comp.percentResidual,
    warnings: massInfo.warnings,
    approximateIsotopes: massInfo.warnings.length > 0,
  };
}

/** Molar mass in g/mol (exact decimal value as a JavaScript number). */
export function molarMass(formula, options = {}) {
  return analyzeFormula(formula, options).molarMass;
}

/** Molar mass formatted without the unit, e.g. "18.015". */
export function molarMassString(formula, options = {}) {
  return analyzeFormula(formula, options).formatted;
}

/** Molar mass formatted with its unit, e.g. "18.015 g/mol". */
export function formatMolarMass(formula, options = {}) {
  return analyzeFormula(formula, options).display;
}

/** Detailed report; alias of analyzeFormula. */
export function molarMassDetails(formula, options = {}) {
  return analyzeFormula(formula, options);
}

/** Detailed report; alias of analyzeFormula. */
export function compositionReport(formula, options = {}) {
  return analyzeFormula(formula, options);
}

/** Percent composition entries in formula order. */
export function percentComposition(formula, options = {}) {
  return analyzeFormula(formula, options).composition;
}

/** One-line percent composition, e.g. "H 11.19%, O 88.81%". */
export function formatPercentComposition(formula, options = {}) {
  const report = analyzeFormula(formula, options);
  return report.composition.map((e) => `${e.element} ${e.percentText}%`).join(', ');
}

/** Percent composition as a plain object, e.g. {H: 11.19, O: 88.81}. */
export function percentCompositionMap(formula, options = {}) {
  const out = {};
  for (const entry of percentComposition(formula, options)) out[entry.element] = entry.percent;
  return out;
}

/** Mass fractions as a plain object, e.g. {H: 0.1119..., O: 0.8880...}. */
export function massFractionMap(formula, options = {}) {
  const out = {};
  for (const entry of percentComposition(formula, options)) out[entry.element] = entry.massFraction;
  return out;
}

/** Mass fraction (0..1) of one element in a formula. */
export function massFraction(formula, element, options = {}) {
  const report = analyzeFormula(formula, options);
  const sym = String(element);
  const entry = report.composition.find((e) => e.element === sym);
  if (!entry) throw new Error(`Element "${sym}" is not present in "${report.formula}"`);
  return entry.massFraction;
}

/** Mass in grams of one element in a sample of the given mass. */
export function massOfElement(formula, element, sampleMass = 100, options = {}) {
  const fraction = massFraction(formula, element, options);
  if (!Number.isFinite(Number(sampleMass))) throw new Error('sampleMass must be a number');
  return Number(sampleMass) * fraction;
}

/** Molar mass from a plain element-count object, e.g. {H: 2, O: 1}. */
export function molarMassFromCounts(elements, options = {}) {
  return molarMass(elements, options);
}

/** Formula string for an element-count object in the given or first-seen order. */
export function formulaFromCounts(counts, { order = null } = {}) {
  const entries = counts instanceof Map ? Array.from(counts.entries()) : Object.entries(counts);
  const map = new Map();
  for (const [rawKey, rawCount] of entries) {
    const key = rawKey === 'D' ? 'H-2' : rawKey === 'T' ? 'H-3' : rawKey;
    const n = Number(rawCount);
    if (!Number.isFinite(n) || n <= 0) continue;
    map.set(key, (map.get(key) || 0) + n);
  }
  const keys = order
    ? order.filter((k) => map.has(k)).concat(Array.from(map.keys()).filter((k) => !order.includes(k)))
    : Array.from(map.keys());
  let out = '';
  for (const key of keys) {
    const n = map.get(key);
    out += key;
    if (n !== 1) out += String(n);
  }
  return out;
}

/** Hill-order formula (C, H, then alphabetical; alphabetical when no carbon). */
export function hillFormula(counts) {
  const entries = counts instanceof Map ? Array.from(counts.entries()) : Object.entries(counts);
  const map = new Map();
  for (const [rawKey, rawCount] of entries) {
    const key = rawKey === 'D' ? 'H-2' : rawKey === 'T' ? 'H-3' : rawKey;
    const n = Number(rawCount);
    if (!Number.isFinite(n) || n <= 0) continue;
    map.set(key, (map.get(key) || 0) + n);
  }
  const keys = Array.from(map.keys());
  const order = [];
  if (map.has('C')) {
    order.push('C');
    if (map.has('H')) order.push('H');
    for (const k of keys.slice().sort()) {
      if (k !== 'C' && k !== 'H') order.push(k);
    }
  } else {
    order.push(...keys.slice().sort());
  }
  let out = '';
  for (const key of order) {
    const n = map.get(key);
    out += key;
    if (n !== 1) out += String(n);
  }
  return out;
}

/** Moles in a given mass: n = m / M. */
export function molesFromMass(formula, grams, options = {}) {
  const m = molarMass(formula, options);
  if (!(m > 0)) throw new Error('Molar mass must be positive');
  return Number(grams) / m;
}

/** Mass in grams of a given number of moles: m = n M. */
export function massFromMoles(formula, moles, options = {}) {
  return Number(moles) * molarMass(formula, options);
}

/**
 * Hydrate breakdown: anhydrous part and water of crystallisation by mass.
 * Throws when the formula has no hydrate dot / water component.
 */
export function hydrateReport(formula, options = {}) {
  const report = analyzeFormula(formula, options);
  const percentDecimals = options.percentDecimals === undefined ? 2 : options.percentDecimals;
  const components = report.components.map((c) => {
    const scaled = decimalToScaled(c.massText);
    const percentText = report.molarMass === 0
      ? '0'
      : formatFixedRatio(scaled * 100n, decimalToScaled(report.exact), percentDecimals);
    return {
      ...c,
      percent: Number(percentText),
      percentText,
    };
  });
  if (report.waterOfCrystallization === 0) {
    throw new Error(`"${report.formula}" does not contain water of crystallisation`);
  }
  const waterMassScaled = components
    .filter((c) => c.water)
    .reduce((acc, c) => acc + decimalToScaled(c.massText), 0n);
  const anhydrousScaled = decimalToScaled(report.exact) - waterMassScaled;
  const waterPercentText = formatFixedRatio(waterMassScaled * 100n, decimalToScaled(report.exact), percentDecimals);
  return {
    input: report.input,
    formula: report.formula,
    molarMass: report.molarMass,
    exact: report.exact,
    formatted: report.formatted,
    display: report.display,
    waterOfCrystallization: report.waterOfCrystallization,
    components,
    anhydrousMass: Number(canonicalDecimal(anhydrousScaled)),
    anhydrousMassText: canonicalDecimal(anhydrousScaled),
    waterMass: Number(canonicalDecimal(waterMassScaled)),
    waterMassText: canonicalDecimal(waterMassScaled),
    waterPercent: Number(waterPercentText),
    waterPercentText,
  };
}

/**
 * Lower/upper bounds of the molar mass implied by the CIAAW interval or
 * standard uncertainty of each element's atomic weight.
 */
export function molarMassInterval(formula) {
  const species = toSpecies(formula);
  let low = 0n;
  let high = 0n;
  let approximate = false;
  for (const [key, cnt] of Object.entries(species.counts)) {
    const n = BigInt(cnt);
    if (key.includes('-')) {
      const iso = ISOTOPES_BY_KEY.get(key);
      if (iso) {
        const m = decimalToScaled(iso.mass);
        low += m * n;
        high += m * n;
      } else {
        approximate = true;
        const m = BigInt(parseInt(key.slice(key.lastIndexOf('-') + 1), 10)) * SCALE;
        low += m * n;
        high += m * n;
      }
    } else {
      const el = ELEMENTS_BY_SYMBOL.get(key);
      if (el.interval) {
        low += decimalToScaled(String(el.interval[0])) * n;
        high += decimalToScaled(String(el.interval[1])) * n;
      } else if (el.uncertainty !== null && el.uncertainty !== undefined) {
        const w = decimalToScaled(el.weight);
        const u = decimalToScaled(String(el.uncertainty));
        low += (w - u) * n;
        high += (w + u) * n;
      } else {
        const w = decimalToScaled(el.weight);
        low += w * n;
        high += w * n;
      }
    }
  }
  if (species.freeElectrons) {
    low += ELECTRON_SCALED * BigInt(species.freeElectrons);
    high += ELECTRON_SCALED * BigInt(species.freeElectrons);
  }
  return {
    low: Number(canonicalDecimal(low)),
    high: Number(canonicalDecimal(high)),
    lowText: formatScaled(low, { sigFigs: 5 }),
    highText: formatScaled(high, { sigFigs: 5 }),
    approximateIsotopes: approximate,
  };
}

export default {
  parseFormula,
  normalizeFormula,
  analyzeFormula,
  molarMass,
  molarMassString,
  formatMolarMass,
  molarMassDetails,
  compositionReport,
  percentComposition,
  percentCompositionMap,
  massFractionMap,
  formatPercentComposition,
  massFraction,
  massOfElement,
  molarMassFromCounts,
  formulaFromCounts,
  hillFormula,
  molesFromMass,
  massFromMoles,
  hydrateReport,
  molarMassInterval,
  atomicWeight,
  atomicWeightString,
  atomicNumber,
  elementName,
  elementBySymbol,
  elementByZ,
  isotopeMass,
  atomicWeightRange,
  allElements,
  isElementSymbol,
  FormulaParseError,
};
