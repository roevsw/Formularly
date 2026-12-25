/**
 * Formularly chemistry — solutions, concentrations and dilution.
 *
 * Pure ES module with no build step and no runtime dependencies. Arithmetic is
 * exact rational arithmetic over BigInt, so decimal inputs are never disturbed
 * by binary floating-point artefacts; rounding happens only when a value is
 * formatted for display.
 *
 * Every public calculation returns a plain JSON-ready object:
 *
 *   { ok: true, kind, value, exact, unit, formatted, ..., steps }
 *
 * or, for input that cannot be calculated,
 *
 *   { ok: false, error: { code, message } }
 *
 * Atomic weights are the CIAAW Abridged Standard Atomic Weights 2024, read from
 * the generated shared table ./atomic-weights-data.js (canonical source:
 * data/atomic_weights.json; see THIRD_PARTY_NOTICES.md). Constants are listed
 * in data/constants.json.
 */

import { ATOMIC_WEIGHT_TABLE } from './atomic-weights-data.js';

const ELEMENT_ROWS = ATOMIC_WEIGHT_TABLE;

const ELEMENT_BY_SYMBOL = new Map(ELEMENT_ROWS.map(e => [e.symbol, e]));

export const ELEMENTS = ELEMENT_ROWS;
export const ELEMENT_SYMBOLS = Object.freeze(ELEMENT_ROWS.map(e => e.symbol));
export const ATOMIC_WEIGHTS = Object.freeze(Object.fromEntries(ELEMENT_ROWS.map(e => [e.symbol, Number(e.weight)])));

export const CONSTANTS = Object.freeze({
  R_SI: '8.31446261815324',
  R_L_atm: '0.082057366080960',
  N_A: '6.02214076e23',
  Kb_water: '0.512',
  Kf_water: '1.86',
  density_water_25C: '0.997',
});

// ---------------------------------------------------------------------------
// Exact rational arithmetic
// ---------------------------------------------------------------------------

function gcdBig(a, b) {
  a = a < 0n ? -a : a;
  b = b < 0n ? -b : b;
  while (b) {
    const t = a % b;
    a = b;
    b = t;
  }
  return a;
}

class Q {
  constructor(n, d = 1n) {
    if (typeof n !== 'bigint' || typeof d !== 'bigint') throw new TypeError('Q expects BigInt values');
    if (d === 0n) throw new RangeError('Division by zero');
    if (d < 0n) { n = -n; d = -d; }
    if (n === 0n) { this.n = 0n; this.d = 1n; return; }
    const g = gcdBig(n, d);
    this.n = n / g;
    this.d = d / g;
  }
  add(o) { return new Q(this.n * o.d + o.n * this.d, this.d * o.d); }
  sub(o) { return new Q(this.n * o.d - o.n * this.d, this.d * o.d); }
  mul(o) { return new Q(this.n * o.n, this.d * o.d); }
  div(o) {
    if (o.n === 0n) throw new RangeError('Division by zero');
    return new Q(this.n * o.d, this.d * o.n);
  }
  neg() { return new Q(-this.n, this.d); }
  abs() { return this.n < 0n ? new Q(-this.n, this.d) : this; }
  isZero() { return this.n === 0n; }
  cmp(o) {
    const l = this.n * o.d;
    const r = o.n * this.d;
    return l < r ? -1 : l > r ? 1 : 0;
  }
  toNumber() {
    if (this.n === 0n) return 0;
    const neg = this.n < 0n;
    const n = neg ? -this.n : this.n;
    const d = this.d;
    let e = n.toString(2).length - d.toString(2).length;
    const cmpPow2 = k => {
      if (k >= 0) {
        const rhs = d << BigInt(k);
        return n < rhs ? -1 : n > rhs ? 1 : 0;
      }
      const lhs = n << BigInt(-k);
      return lhs < d ? -1 : lhs > d ? 1 : 0;
    };
    while (cmpPow2(e) < 0) e -= 1;
    while (cmpPow2(e + 1) >= 0) e += 1;
    const shift = 52 - e;
    let num = n;
    let den = d;
    if (shift >= 0) num <<= BigInt(shift);
    else den <<= BigInt(-shift);
    let q = num / den;
    const r = num % den;
    const twice = 2n * r;
    if (twice > den || (twice === den && (q & 1n) === 1n)) q += 1n;
    let exp = e;
    if (q === (1n << 53n)) {
      q >>= 1n;
      exp += 1;
    }
    const value = Number(q) * Math.pow(2, exp - 52);
    if (!Number.isFinite(value)) return neg ? -Infinity : Infinity;
    return neg ? -value : value;
  }
}

function Qint(k) { return new Q(BigInt(k)); }

class Fail extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

function fail(code, message) { throw new Fail(code, message); }

function guard(fn) {
  try {
    return fn();
  } catch (e) {
    if (e instanceof Fail) return { ok: false, error: { code: e.code, message: e.message } };
    throw e;
  }
}

function parseDecimalString(s, label) {
  const m = s.match(/^([+-]?)(\d*)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/);
  if (!m || (!m[2] && !m[3])) fail('INVALID_INPUT', `${label} is not a valid number: '${s}'`);
  const sign = m[1] === '-' ? -1n : 1n;
  const intPart = m[2] || '0';
  const fracPart = m[3] || '';
  let num = BigInt(intPart + fracPart);
  let den = 10n ** BigInt(fracPart.length);
  const exp = m[4] ? parseInt(m[4], 10) : 0;
  if (exp > 0) num *= 10n ** BigInt(exp);
  else if (exp < 0) den *= 10n ** BigInt(-exp);
  return new Q(sign * num, den);
}

function qFrom(value, label = 'value') {
  if (value instanceof Q) return value;
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) fail('INVALID_INPUT', `${label} must be a finite number`);
    return parseDecimalString(String(value), label);
  }
  if (typeof value === 'bigint') return new Q(value);
  if (typeof value === 'string') {
    const s = value.trim().replace(/\u2212/g, '-');
    if (!s) fail('INVALID_INPUT', `${label} is required`);
    return parseDecimalString(s, label);
  }
  fail('INVALID_INPUT', `${label} must be a number`);
}

function nonNegQ(value, label) {
  const q = qFrom(value, label);
  if (q.n < 0n) fail('INVALID_INPUT', `${label} must be non-negative`);
  return q;
}

function positiveQ(value, label) {
  const q = qFrom(value, label);
  if (q.n <= 0n) fail('INVALID_INPUT', `${label} must be greater than zero`);
  return q;
}

function isMissing(v) {
  return v === undefined || v === null || (typeof v === 'string' && v.trim() === '');
}

function pickField(obj, keys, label) {
  for (const k of keys) {
    if (!isMissing(obj[k])) return { key: k, value: obj[k] };
  }
  fail('INVALID_INPUT', `${label} is required`);
}

// ---------------------------------------------------------------------------
// Number formatting
// ---------------------------------------------------------------------------

function cmpPow10(a, e) {
  const lhs = e >= 0 ? a.n : a.n * 10n ** BigInt(-e);
  const rhs = e >= 0 ? a.d * 10n ** BigInt(e) : a.d;
  return lhs < rhs ? -1 : lhs > rhs ? 1 : 0;
}

function floorLog10(a) {
  let e = a.n.toString().length - a.d.toString().length;
  while (cmpPow10(a, e) < 0) e -= 1;
  while (cmpPow10(a, e + 1) >= 0) e += 1;
  return e;
}

function validateSigFigs(sig) {
  if (!Number.isInteger(sig) || sig < 1 || sig > 15) {
    fail('INVALID_INPUT', 'sigFigs must be an integer between 1 and 15');
  }
  return sig;
}

function roundSig(a, sig) {
  validateSigFigs(sig);
  if (a.n === 0n) return { digits: '0', exp: 0, neg: false };
  const neg = a.n < 0n;
  const x = neg ? a.neg() : a;
  let e = floorLog10(x);
  const scale = sig - 1 - e;
  let num = x.n;
  let den = x.d;
  if (scale >= 0) num *= 10n ** BigInt(scale);
  else den *= 10n ** BigInt(-scale);
  // Round half away from zero.
  let m = (2n * num + den) / (2n * den);
  if (m >= 10n ** BigInt(sig)) {
    m /= 10n;
    e += 1;
  }
  let digits = m.toString();
  if (digits.length < sig) digits = digits.padStart(sig, '0');
  return { digits, exp: e, neg };
}

const SUPERSCRIPT = {
  '0': '⁰', '1': '¹', '2': '²', '3': '³', '4': '⁴',
  '5': '⁵', '6': '⁶', '7': '⁷', '8': '⁸', '9': '⁹', '-': '⁻', '+': '',
};

function superscript(n) {
  return String(n).split('').map(c => SUPERSCRIPT[c] ?? c).join('');
}

function fixedFromDigits(digits, exp, trim) {
  let intPart;
  let fracPart;
  if (exp >= 0) {
    if (digits.length <= exp + 1) {
      intPart = digits + '0'.repeat(exp + 1 - digits.length);
      fracPart = '';
    } else {
      intPart = digits.slice(0, exp + 1);
      fracPart = digits.slice(exp + 1);
    }
  } else {
    intPart = '0';
    fracPart = '0'.repeat(-exp - 1) + digits;
  }
  if (trim) fracPart = fracPart.replace(/0+$/, '');
  return fracPart ? `${intPart}.${fracPart}` : intPart;
}

function formatQ(q, opts = {}) {
  let sig = 5;
  let scientific = 'auto';
  let trim = true;
  if (typeof opts === 'number') sig = opts;
  else {
    if (opts.sigFigs !== undefined && opts.sigFigs !== null) sig = opts.sigFigs;
    if (opts.scientific !== undefined) scientific = opts.scientific;
    if (opts.trim !== undefined) trim = opts.trim;
  }
  validateSigFigs(sig);
  if (q.n === 0n) return '0';
  const { digits, exp, neg } = roundSig(q, sig);
  // Trailing zeros are only dropped when the rounded value equals the exact
  // value; a rounded result keeps its significant zeros (for example 12.00%).
  const absQ = neg ? q.neg() : q;
  const decShift = sig - 1 - exp;
  const roundedAbs = decShift >= 0
    ? new Q(BigInt(digits), 10n ** BigInt(decShift))
    : new Q(BigInt(digits) * 10n ** BigInt(-decShift), 1n);
  const trimNow = trim && roundedAbs.cmp(absQ) === 0;
  let body;
  const useSci = scientific === true || (scientific === 'auto' && (exp < -4 || exp >= 7));
  if (useSci) {
    let mant = digits[0];
    let rest = digits.slice(1);
    if (trimNow) rest = rest.replace(/0+$/, '');
    if (rest) mant += '.' + rest;
    body = `${mant}×10${superscript(exp)}`;
  } else {
    body = fixedFromDigits(digits, exp, trimNow);
  }
  return neg ? '-' + body : body;
}

/** Format a number (or numeric string) with significant figures. */
export function formatNumber(value, sigFigs = 5) {
  return guard(() => formatQ(qFrom(value, 'value'), { sigFigs }));
}

function exactDecimal(q) {
  if (q.n === 0n) return '0';
  let d = q.d;
  let c2 = 0;
  let c5 = 0;
  while (d % 2n === 0n) { d /= 2n; c2 += 1; }
  while (d % 5n === 0n) { d /= 5n; c5 += 1; }
  if (d !== 1n) return null;
  const k = Math.max(c2, c5);
  const scaled = (q.n * 10n ** BigInt(k)) / q.d;
  const neg = scaled < 0n;
  let digits = (neg ? -scaled : scaled).toString();
  let out;
  if (k === 0) out = digits;
  else {
    digits = digits.padStart(k + 1, '0');
    const intPart = digits.slice(0, digits.length - k);
    const frac = digits.slice(digits.length - k).replace(/0+$/, '');
    out = frac ? `${intPart}.${frac}` : intPart;
  }
  return neg && out !== '0' ? '-' + out : out;
}

function withUnit(str, unit) {
  if (!unit) return str;
  if (unit === '%') return str + '%';
  return str + ' ' + unit;
}

function scalarResult(kind, q, unit, opts = {}) {
  const sig = opts.sigFigs ?? 5;
  const res = {
    ok: true,
    kind,
    value: q.toNumber(),
    exact: exactDecimal(q),
    unit,
    formatted: withUnit(formatQ(q, { sigFigs: sig }), unit),
  };
  if (opts.fields) {
    for (const [k, v] of Object.entries(opts.fields)) res[k] = v;
  }
  res.steps = opts.steps ? opts.steps.slice() : [];
  return res;
}

// ---------------------------------------------------------------------------
// Formula parser
// ---------------------------------------------------------------------------

const SUBSCRIPT_DIGITS = {
  '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4',
  '₅': '5', '₆': '6', '₇': '7', '₈': '8', '₉': '9',
};
const SUPERSCRIPT_ASCII = {
  '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4',
  '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9', '⁺': '+', '⁻': '-',
};

function extractCharge(s) {
  let core = s;
  let m = core.match(/\^\{?(\d*)([+-])\}?$/);
  if (m) {
    const mag = m[1] ? parseInt(m[1], 10) : 1;
    return { core: core.slice(0, m.index), charge: (m[2] === '+' ? 1 : -1) * mag };
  }
  m = core.match(/([+-]+)$/);
  if (!m) return { core, charge: 0 };
  const signs = m[1];
  if (signs.includes('+') && signs.includes('-')) {
    fail('INVALID_INPUT', `Invalid charge in formula '${s}'`);
  }
  const sign = signs[0] === '+' ? 1 : -1;
  const signCount = signs.length;
  core = core.slice(0, m.index);
  const dm = core.match(/^(.*?)(\d+)$/);
  if (dm) {
    const base = dm[1];
    const digits = dm[2];
    if (signCount > 1) {
      return { core, charge: sign * signCount };
    }
    if (/^[A-Z][a-z]?$/.test(base)) {
      // Single-element ion such as Fe2+ or O2-: the digits are the charge.
      return { core: base, charge: sign * parseInt(digits, 10) };
    }
    if (digits.length >= 2) {
      // SO42-, CO32-, PO43-: the last digit is the charge, the rest a subscript.
      const chargeMag = parseInt(digits[digits.length - 1], 10);
      return { core: base + digits.slice(0, -1), charge: sign * chargeMag };
    }
    // NH4+, NO3-, H3O+: the digit is a subscript and the charge is ±1.
    return { core, charge: sign };
  }
  return { core, charge: sign * signCount };
}

function parseCoreAtoms(s, context) {
  const atoms = new Map();
  let i = 0;
  while (i < s.length) {
    const ch = s[i];
    if (ch === '(' || ch === '[' || ch === '{') {
      const close = ch === '(' ? ')' : ch === '[' ? ']' : '}';
      let depth = 0;
      let j = i;
      for (; j < s.length; j++) {
        if (s[j] === ch) depth += 1;
        else if (s[j] === close) {
          depth -= 1;
          if (depth === 0) break;
        }
      }
      if (j >= s.length) fail('INVALID_INPUT', `Unbalanced '${ch}' in formula '${context}'`);
      const inner = s.slice(i + 1, j);
      if (!inner) fail('INVALID_INPUT', `Empty group in formula '${context}'`);
      let k = j + 1;
      const dStart = k;
      while (k < s.length && /\d/.test(s[k])) k += 1;
      const mult = k > dStart ? parseInt(s.slice(dStart, k), 10) : 1;
      if (!(mult > 0)) fail('INVALID_INPUT', `Subscript must be positive in formula '${context}'`);
      const innerAtoms = parseCoreAtoms(inner, context);
      for (const [sym, count] of innerAtoms) {
        atoms.set(sym, (atoms.get(sym) || 0) + count * mult);
      }
      i = k;
      continue;
    }
    if (/[A-Z]/.test(ch)) {
      let sym = ch;
      if (i + 1 < s.length && /[a-z]/.test(s[i + 1])) sym += s[i + 1];
      if (!ELEMENT_BY_SYMBOL.has(sym) && sym.length === 2 && ELEMENT_BY_SYMBOL.has(sym[0])) sym = sym[0];
      if (!ELEMENT_BY_SYMBOL.has(sym)) {
        fail('UNKNOWN_ELEMENT', `Unknown element '${sym}' in formula '${context}'`);
      }
      i += sym.length;
      let j = i;
      while (j < s.length && /\d/.test(s[j])) j += 1;
      const count = j > i ? parseInt(s.slice(i, j), 10) : 1;
      if (!(count > 0)) fail('INVALID_INPUT', `Subscript must be positive in formula '${context}'`);
      atoms.set(sym, (atoms.get(sym) || 0) + count);
      i = j;
      continue;
    }
    fail('INVALID_INPUT', `Unexpected character '${ch}' in formula '${context}'`);
  }
  return atoms;
}

function parseFormulaInternal(input) {
  let raw = String(input ?? '').trim();
  if (!raw) fail('INVALID_INPUT', 'Formula is required');
  let s = raw.replace(/^\\ce\s*\{([\s\S]*)\}$/, '$1');
  s = s.replace(/[₀-₉]/g, ch => SUBSCRIPT_DIGITS[ch]);
  s = s.replace(/[−–]/g, '-');
  s = s.replace(/([⁰¹²³⁴⁵⁶⁷⁸⁹]+[⁺⁻]|[⁺⁻])$/, m => '^' + [...m].map(c => SUPERSCRIPT_ASCII[c]).join(''));
  s = s.replace(/\s+/g, '');
  let state = null;
  let sm;
  while ((sm = s.match(/\((aq|s|l|g|cr|am)\)$/))) {
    if (!state) state = sm[1];
    s = s.slice(0, sm.index);
  }
  if (!s) fail('INVALID_INPUT', 'Formula is required');
  const parts = [];
  let depth = 0;
  let cur = '';
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (ch === '(' || ch === '[' || ch === '{') depth += 1;
    else if (ch === ')' || ch === ']' || ch === '}') depth = Math.max(0, depth - 1);
    if (depth === 0 && '·⋅•.*'.includes(ch)) {
      parts.push(cur);
      cur = '';
    } else {
      cur += ch;
    }
  }
  parts.push(cur);
  if (parts.some(p => p === '')) fail('INVALID_INPUT', `Invalid hydrate notation in formula '${raw}'`);
  const atoms = new Map();
  let charge = 0;
  let coefficient = 1;
  for (let idx = 0; idx < parts.length; idx++) {
    let part = parts[idx];
    let mult = 1;
    const mm = part.match(/^(\d+)(.+)$/);
    if (mm) {
      mult = parseInt(mm[1], 10);
      if (!(mult > 0)) fail('INVALID_INPUT', `Multiplier must be positive in formula '${raw}'`);
      part = mm[2];
      if (idx === 0 && parts.length === 1) coefficient = mult;
    }
    const { core, charge: c } = extractCharge(part);
    if (!core) fail('INVALID_INPUT', `Missing formula before charge in '${raw}'`);
    const compAtoms = parseCoreAtoms(core, raw);
    for (const [sym, count] of compAtoms) {
      atoms.set(sym, (atoms.get(sym) || 0) + count * mult);
    }
    charge += c * mult;
  }
  if (atoms.size === 0) fail('INVALID_INPUT', `No elements found in formula '${raw}'`);
  const atomsObj = {};
  for (const [sym, count] of atoms) atomsObj[sym] = count;
  return { formula: raw, atoms: atomsObj, charge, state, coefficient };
}

/** Parse a chemical formula into element counts and net charge. */
export function parseFormula(formula) {
  return guard(() => {
    const p = parseFormulaInternal(formula);
    return {
      ok: true,
      kind: 'formula',
      formula: p.formula,
      atoms: p.atoms,
      charge: p.charge,
      state: p.state,
      coefficient: p.coefficient,
    };
  });
}

function molarMassQFromParsed(parsed) {
  let total = new Q(0n);
  for (const [sym, count] of Object.entries(parsed.atoms)) {
    const el = ELEMENT_BY_SYMBOL.get(sym);
    total = total.add(qFrom(el.weight, `atomic weight of ${sym}`).mul(Qint(count)));
  }
  return total;
}

/** Molar mass of a formula in g/mol. */
export function molarMass(formula, options = {}) {
  return guard(() => {
    const opts = options || {};
    const sig = opts.sigFigs ?? 5;
    const p = parseFormulaInternal(formula);
    const total = molarMassQFromParsed(p);
    const terms = [];
    for (const [sym, count] of Object.entries(p.atoms)) {
      const w = ELEMENT_BY_SYMBOL.get(sym).weight;
      terms.push(count === 1 ? w : `${count} × ${w}`);
    }
    const steps = [
      `M(${p.formula}) = ${terms.join(' + ')} g/mol`,
      `M(${p.formula}) = ${formatQ(total, { sigFigs: sig })} g/mol`,
    ];
    return scalarResult('molar-mass', total, 'g/mol', {
      sigFigs: sig,
      fields: { formula: p.formula, atoms: p.atoms, charge: p.charge },
      steps,
    });
  });
}

/** Percent composition by mass for a formula. */
export function percentComposition(formula, options = {}) {
  return guard(() => {
    const opts = options || {};
    const sig = opts.sigFigs ?? 4;
    validateSigFigs(sig);
    const p = parseFormulaInternal(formula);
    const total = molarMassQFromParsed(p);
    const composition = [];
    const formattedLines = [];
    const steps = [`M(${p.formula}) = ${formatQ(total, { sigFigs: 5 })} g/mol`];
    for (const [sym, count] of Object.entries(p.atoms)) {
      const el = ELEMENT_BY_SYMBOL.get(sym);
      const w = qFrom(el.weight, `atomic weight of ${sym}`);
      const mass = w.mul(Qint(count));
      const fraction = mass.div(total);
      const pct = fraction.mul(Qint(100));
      const pctStr = formatQ(pct, { sigFigs: sig });
      composition.push({
        element: sym,
        count,
        massGPerMol: mass.toNumber(),
        massGPerMolFormatted: withUnit(formatQ(mass, { sigFigs: 5 }), 'g/mol'),
        massFraction: fraction.toNumber(),
        massFractionFormatted: formatQ(fraction, { sigFigs: 5 }),
        percent: pct.toNumber(),
        percentExact: exactDecimal(pct),
        formatted: pctStr + '%',
      });
      formattedLines.push(`${sym} ${pctStr}%`);
      steps.push(`${sym}: (${count} × ${el.weight} / ${formatQ(total, { sigFigs: 5 })}) × 100% = ${pctStr}%`);
    }
    return {
      ok: true,
      kind: 'percent-composition',
      formula: p.formula,
      molarMass: total.toNumber(),
      molarMassExact: exactDecimal(total),
      molarMassFormatted: withUnit(formatQ(total, { sigFigs: 5 }), 'g/mol'),
      composition,
      formattedLines,
      sumPercent: 100,
      steps,
    };
  });
}

// ---------------------------------------------------------------------------
// Units and quantities
// ---------------------------------------------------------------------------

function unitKey(u) {
  return String(u ?? '').trim()
    .replace(/[μµ]/g, 'u')
    .replace(/³/g, '^3')
    .replace(/²/g, '^2')
    .replace(/·/g, '/')
    .replace(/\s+/g, '');
}

function buildUnitTable(rows) {
  const table = new Map();
  for (const [aliases, factor, canonical] of rows) {
    for (const alias of aliases) {
      table.set(unitKey(alias), { factor: qFrom(factor), canonical });
    }
  }
  return table;
}

const VOLUME_UNITS = buildUnitTable([
  [['L', 'l', 'liter', 'liters', 'litre', 'litres', 'dm^3', 'dm3', 'dm³'], '1', 'L'],
  [['mL', 'ml', 'milliliter', 'milliliters', 'millilitre', 'millilitres', 'cm^3', 'cm3', 'cm³', 'cc'], '0.001', 'mL'],
  [['uL', 'ul', 'microliter', 'microliters', 'microlitre', 'microlitres', 'mm^3', 'mm3', 'mm³'], '0.000001', 'µL'],
  [['m^3', 'm3', 'm³', 'cubicmeter', 'cubicmetre'], '1000', 'm³'],
]);

const MASS_UNITS = buildUnitTable([
  [['kg', 'kilogram', 'kilograms'], '1000', 'kg'],
  [['g', 'gram', 'grams'], '1', 'g'],
  [['mg', 'milligram', 'milligrams'], '0.001', 'mg'],
  [['ug', 'µg', 'microgram', 'micrograms'], '0.000001', 'µg'],
  [['ng', 'nanogram', 'nanograms'], '0.000000001', 'ng'],
]);

const MOLARITY_UNITS = buildUnitTable([
  [['M', 'mol/L', 'mol/dm^3', 'mol/dm3', 'molar'], '1', 'M'],
  [['mM', 'mmol/L', 'millimolar'], '0.001', 'mM'],
  [['uM', 'umol/L', 'micromolar'], '0.000001', 'µM'],
  [['nM', 'nmol/L', 'nanomolar'], '0.000000001', 'nM'],
  [['pM', 'pmol/L', 'picomolar'], '0.000000000001', 'pM'],
  [['mol/m^3', 'mol/m3'], '0.001', 'mol/m³'],
  [['mmol/mL'], '1', 'mmol/mL'],
  [['umol/mL', 'µmol/mL'], '0.001', 'µmol/mL'],
]);

const MASS_CONCENTRATION_UNITS = buildUnitTable([
  [['g/L', 'g/dm^3', 'g/dm3'], '1', 'g/L'],
  [['mg/L', 'mg/dm^3', 'mg/dm3'], '0.001', 'mg/L'],
  [['ug/L', 'µg/L'], '0.000001', 'µg/L'],
  [['ng/L'], '0.000000001', 'ng/L'],
  [['g/mL', 'g/cm^3', 'g/cm3'], '1000', 'g/mL'],
  [['mg/mL'], '1', 'mg/mL'],
  [['ug/mL', 'µg/mL'], '0.001', 'µg/mL'],
  [['ng/mL'], '0.000001', 'ng/mL'],
  [['kg/m^3', 'kg/m3'], '1', 'kg/m³'],
  [['g/m^3', 'g/m3'], '0.001', 'g/m³'],
  [['mg/m^3', 'mg/m3'], '0.000001', 'mg/m³'],
  [['%w/v', 'g/100mL', 'g/dL'], '10', '% w/v'],
  [['mg/dL'], '0.01', 'mg/dL'],
]);

const MOLALITY_UNITS = buildUnitTable([
  [['mol/kg', 'molal'], '1', 'mol/kg'],
  [['mmol/kg', 'millimolal'], '0.001', 'mmol/kg'],
  [['umol/kg', 'µmol/kg'], '0.000001', 'µmol/kg'],
]);

const MASS_FRACTION_UNITS = buildUnitTable([
  [['1', 'fraction', 'massfraction'], '1', ''],
  [['%', 'percent', '%w/w', 'wt%', 'mass%'], '0.01', '%'],
  [['ppm', 'ppmw', 'mg/kg'], '0.000001', 'ppm'],
  [['ppb', 'ppbw', 'ug/kg', 'µg/kg'], '0.000000001', 'ppb'],
  [['ppt', 'ng/kg'], '0.000000000001', 'ppt'],
  [['ppq', 'pg/kg'], '0.000000000000001', 'ppq'],
  [['g/kg'], '0.001', 'g/kg'],
]);

const VOLUME_FRACTION_UNITS = buildUnitTable([
  [['1', 'fraction'], '1', ''],
  [['%v/v', 'v/v', 'vol%', 'mL/mL', 'L/L'], '0.01', '% v/v'],
]);

const DENSITY_UNITS = buildUnitTable([
  [['g/mL', 'g/cm^3', 'g/cm3', 'kg/L', 'kg/dm^3', 'kg/dm3'], '1', 'g/mL'],
  [['kg/m^3', 'kg/m3', 'g/L'], '0.001', 'g/mL'],
  [['g/m^3', 'g/m3'], '0.000001', 'g/mL'],
  [['mg/mL', 'mg/cm^3', 'mg/cm3'], '0.001', 'g/mL'],
]);

function lookupUnit(table, unit, label) {
  const key = unitKey(unit);
  const info = table.get(key);
  if (!info) fail('UNKNOWN_UNIT', `Unit '${unit}' is not supported for ${label}`);
  return info;
}

function readQuantity(value, defaultUnit = null, label = 'value') {
  if (value && typeof value === 'object' && !(value instanceof Q)) {
    const raw = value.value !== undefined ? value.value : value.amount;
    if (raw === undefined) fail('INVALID_INPUT', `${label} is not a valid quantity`);
    const unit = value.unit !== undefined && value.unit !== null && String(value.unit).trim() !== ''
      ? String(value.unit)
      : defaultUnit;
    return { q: qFrom(raw, label), unit };
  }
  if (typeof value === 'string') {
    const m = value.trim().match(/^([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*(.*)$/);
    if (!m) fail('INVALID_INPUT', `${label} is not a valid number: '${value}'`);
    const unit = m[2].trim() || defaultUnit;
    return { q: qFrom(m[1], label), unit };
  }
  return { q: qFrom(value, label), unit: defaultUnit };
}

function readMassGFrom(value, defaultUnit = 'g', label = 'mass') {
  const pq = readQuantity(value, defaultUnit, label);
  const info = lookupUnit(MASS_UNITS, pq.unit, 'mass');
  const grams = pq.q.mul(info.factor);
  if (grams.n < 0n) fail('INVALID_INPUT', `${label} must be non-negative`);
  return { q: grams, value: pq.q, unit: info.canonical };
}

function readVolumeLFrom(value, defaultUnit = 'L', label = 'volume') {
  const pq = readQuantity(value, defaultUnit, label);
  const info = lookupUnit(VOLUME_UNITS, pq.unit, 'volume');
  const litres = pq.q.mul(info.factor);
  if (litres.n < 0n) fail('INVALID_INPUT', `${label} must be non-negative`);
  return { q: litres, value: pq.q, unit: info.canonical };
}

function readConcentrationMFrom(value, defaultUnit = 'M', label = 'concentration') {
  const pq = readQuantity(value, defaultUnit, label);
  const info = lookupUnit(MOLARITY_UNITS, pq.unit, 'concentration');
  const molarity = pq.q.mul(info.factor);
  if (molarity.n < 0n) fail('INVALID_INPUT', `${label} must be non-negative`);
  return { q: molarity, value: pq.q, unit: info.canonical };
}

function readAnyVolumeL(obj, opts = {}) {
  const defaultUnit = opts.defaultUnit ?? 'L';
  const label = opts.label ?? 'volume';
  let found = null;
  let count = 0;
  if (!isMissing(obj.volumeL)) {
    count += 1;
    const pq = readQuantity(obj.volumeL, 'L', 'volumeL');
    const q = pq.q.mul(lookupUnit(VOLUME_UNITS, pq.unit, 'volume').factor);
    if (q.n < 0n) fail('INVALID_INPUT', 'volumeL must be non-negative');
    found = { q, value: pq.q, unit: 'L' };
  }
  if (!isMissing(obj.volumeML)) {
    count += 1;
    const pq = readQuantity(obj.volumeML, 'mL', 'volumeML');
    const q = pq.q.mul(lookupUnit(VOLUME_UNITS, pq.unit, 'volume').factor);
    if (q.n < 0n) fail('INVALID_INPUT', 'volumeML must be non-negative');
    found = { q, value: pq.q, unit: 'mL' };
  }
  if (!isMissing(obj.volume)) {
    count += 1;
    found = readVolumeLFrom(obj.volume, defaultUnit, label);
  }
  if (count === 0) fail('INVALID_INPUT', 'A volume is required (volumeL, volumeML or volume)');
  if (count > 1) fail('INVALID_INPUT', 'Provide only one of volumeL, volumeML or volume');
  return found;
}

function readDensityGPerML(obj, required = true) {
  let raw;
  if (!isMissing(obj.densityGPerML)) raw = obj.densityGPerML;
  else if (!isMissing(obj.density)) raw = obj.density;
  else {
    if (required) fail('MISSING_DATA', 'Density is required (densityGPerML or density)');
    return null;
  }
  const pq = readQuantity(raw, 'g/mL', 'density');
  const info = lookupUnit(DENSITY_UNITS, pq.unit, 'density');
  const q = pq.q.mul(info.factor);
  if (q.n <= 0n) fail('INVALID_INPUT', 'density must be greater than zero');
  return q;
}

function readSoluteDensityGPerML(obj) {
  let raw;
  if (!isMissing(obj.soluteDensityGPerML)) raw = obj.soluteDensityGPerML;
  else if (!isMissing(obj.soluteDensity)) raw = obj.soluteDensity;
  else fail('MISSING_DATA', 'Solute density is required (soluteDensityGPerML or soluteDensity)');
  const pq = readQuantity(raw, 'g/mL', 'soluteDensity');
  const info = lookupUnit(DENSITY_UNITS, pq.unit, 'density');
  const q = pq.q.mul(info.factor);
  if (q.n <= 0n) fail('INVALID_INPUT', 'soluteDensity must be greater than zero');
  return q;
}

function readPercentValue(value, label = 'percent') {
  const pq = readQuantity(value, '%', label);
  const key = unitKey(pq.unit);
  if (key === '%' || key === 'percent' || key === '') return pq.q;
  if (key === '1' || key === 'fraction') return pq.q.mul(Qint(100));
  fail('UNKNOWN_UNIT', `Unit '${pq.unit}' is not supported for ${label}`);
}

function resolveMolarMass(obj) {
  if (!isMissing(obj.molarMass)) {
    const pq = readQuantity(obj.molarMass, 'g/mol', 'molarMass');
    const key = unitKey(pq.unit);
    let q;
    if (key === 'g/mol' || key === 'gmol') q = pq.q;
    else if (key === 'kg/mol') q = pq.q.mul(Qint(1000));
    else fail('UNKNOWN_UNIT', `Unit '${pq.unit}' is not supported for molarMass`);
    if (q.n <= 0n) fail('INVALID_INPUT', 'molarMass must be greater than zero');
    return q;
  }
  if (!isMissing(obj.formula)) {
    const p = parseFormulaInternal(obj.formula);
    const q = molarMassQFromParsed(p);
    if (q.n <= 0n) fail('INVALID_INPUT', 'molarMass must be greater than zero');
    return q;
  }
  fail('MISSING_DATA', 'A formula or molarMass is required');
}

function readSolventMassKg(obj) {
  if (!isMissing(obj.solventMassKg)) {
    const q = qFrom(obj.solventMassKg, 'solventMassKg');
    if (q.n < 0n) fail('INVALID_INPUT', 'solventMassKg must be non-negative');
    return { kg: q, value: q, unit: 'kg' };
  }
  if (!isMissing(obj.solventMassG)) {
    const q = qFrom(obj.solventMassG, 'solventMassG');
    if (q.n < 0n) fail('INVALID_INPUT', 'solventMassG must be non-negative');
    return { kg: q.mul(qFrom('0.001')), value: q, unit: 'g' };
  }
  if (!isMissing(obj.solventMass)) {
    const r = readMassGFrom(obj.solventMass, 'g', 'solventMass');
    return { kg: r.q.mul(qFrom('0.001')), value: r.value, unit: r.unit };
  }
  fail('INVALID_INPUT', 'A solvent mass is required (solventMassKg, solventMassG or solventMass)');
}

// ---------------------------------------------------------------------------
// Moles, molarity, molality and mass
// ---------------------------------------------------------------------------

/** Convert a mass in grams to moles. */
export function molesFromMass(input = {}) {
  return guard(() => {
    const obj = input || {};
    const mass = readMassGFrom(pickField(obj, ['massG', 'mass'], 'mass').value, 'g', 'mass');
    const mm = resolveMolarMass(obj);
    const n = mass.q.div(mm);
    const steps = [
      `n = m / M`,
      `n = ${formatQ(mass.q)} g / ${formatQ(mm)} g/mol = ${formatQ(n)} mol`,
    ];
    return scalarResult('moles-from-mass', n, 'mol', {
      fields: { massG: mass.q.toNumber(), molarMass: mm.toNumber() },
      steps,
    });
  });
}

/** Convert moles to a mass in grams. */
export function massFromMoles(input = {}) {
  return guard(() => {
    const obj = input || {};
    const n = nonNegQ(pickField(obj, ['moles'], 'moles').value, 'moles');
    const mm = resolveMolarMass(obj);
    const mass = n.mul(mm);
    const steps = [
      `m = n × M`,
      `m = ${formatQ(n)} mol × ${formatQ(mm)} g/mol = ${formatQ(mass)} g`,
    ];
    return scalarResult('mass-from-moles', mass, 'g', {
      fields: { moles: n.toNumber(), molarMass: mm.toNumber() },
      steps,
    });
  });
}

/** Molarity from moles and solution volume. */
export function molarity(input = {}) {
  return guard(() => {
    const obj = input || {};
    const n = nonNegQ(pickField(obj, ['moles'], 'moles').value, 'moles');
    const vol = readAnyVolumeL(obj, { defaultUnit: 'L', label: 'volume' });
    if (vol.q.isZero()) fail('DIVIDE_BY_ZERO', 'Volume must be greater than zero');
    const M = n.div(vol.q);
    const steps = [
      'C = n / V',
      `C = ${formatQ(n)} mol / ${formatQ(vol.q)} L = ${formatQ(M)} mol/L`,
    ];
    return scalarResult('molarity', M, 'M', {
      fields: { moles: n.toNumber(), volumeL: vol.q.toNumber() },
      steps,
    });
  });
}

/** Moles of solute from molarity and solution volume. */
export function molesFromMolarity(input = {}) {
  return guard(() => {
    const obj = input || {};
    const conc = readConcentrationMFrom(pickField(obj, ['molarity', 'concentration'], 'molarity').value, 'M', 'molarity');
    const vol = readAnyVolumeL(obj, { defaultUnit: 'L', label: 'volume' });
    const n = conc.q.mul(vol.q);
    const steps = [
      'n = C × V',
      `n = ${formatQ(conc.q)} mol/L × ${formatQ(vol.q)} L = ${formatQ(n)} mol`,
    ];
    return scalarResult('moles-from-molarity', n, 'mol', {
      fields: { molarity: conc.q.toNumber(), volumeL: vol.q.toNumber() },
      steps,
    });
  });
}

/** Molarity from solute mass, molar mass and solution volume. */
export function molarityFromMass(input = {}) {
  return guard(() => {
    const obj = input || {};
    const mass = readMassGFrom(pickField(obj, ['massG', 'mass'], 'mass').value, 'g', 'mass');
    const mm = resolveMolarMass(obj);
    const vol = readAnyVolumeL(obj, { defaultUnit: 'L', label: 'volume' });
    if (vol.q.isZero()) fail('DIVIDE_BY_ZERO', 'Volume must be greater than zero');
    const n = mass.q.div(mm);
    const M = n.div(vol.q);
    const steps = [
      `n = m / M = ${formatQ(mass.q)} g / ${formatQ(mm)} g/mol = ${formatQ(n)} mol`,
      `C = n / V = ${formatQ(n)} mol / ${formatQ(vol.q)} L = ${formatQ(M)} mol/L`,
    ];
    return scalarResult('molarity-from-mass', M, 'M', {
      fields: {
        massG: mass.q.toNumber(),
        molarMass: mm.toNumber(),
        moles: n.toNumber(),
        volumeL: vol.q.toNumber(),
      },
      steps,
    });
  });
}

/** Mass of solute needed to prepare a solution of given molarity and volume. */
export function massOfSolute(input = {}) {
  return guard(() => {
    const obj = input || {};
    const conc = readConcentrationMFrom(pickField(obj, ['molarity', 'concentration'], 'molarity').value, 'M', 'molarity');
    const vol = readAnyVolumeL(obj, { defaultUnit: 'L', label: 'volume' });
    const mm = resolveMolarMass(obj);
    const n = conc.q.mul(vol.q);
    const mass = n.mul(mm);
    const steps = [
      `n = C × V = ${formatQ(conc.q)} mol/L × ${formatQ(vol.q)} L = ${formatQ(n)} mol`,
      `m = n × M = ${formatQ(n)} mol × ${formatQ(mm)} g/mol = ${formatQ(mass)} g`,
    ];
    return scalarResult('mass-of-solute', mass, 'g', {
      fields: {
        molarity: conc.q.toNumber(),
        volumeL: vol.q.toNumber(),
        moles: n.toNumber(),
        molarMass: mm.toNumber(),
      },
      steps,
    });
  });
}

/** Volume of solution that contains a given amount of solute. */
export function volumeForSolution(input = {}) {
  return guard(() => {
    const obj = input || {};
    let n;
    if (!isMissing(obj.moles)) n = nonNegQ(obj.moles, 'moles');
    else {
      const mass = readMassGFrom(pickField(obj, ['massG', 'mass'], 'mass').value, 'g', 'mass');
      const mm = resolveMolarMass(obj);
      n = mass.q.div(mm);
    }
    const conc = readConcentrationMFrom(pickField(obj, ['molarity', 'concentration'], 'molarity').value, 'M', 'molarity');
    if (conc.q.isZero()) fail('DIVIDE_BY_ZERO', 'Concentration must be greater than zero');
    const volumeL = n.div(conc.q);
    const outUnit = obj.unit ?? 'mL';
    const info = lookupUnit(VOLUME_UNITS, outUnit, 'volume');
    const valueQ = volumeL.div(info.factor);
    const steps = [
      'V = n / C',
      `V = ${formatQ(n)} mol / ${formatQ(conc.q)} mol/L = ${formatQ(volumeL)} L`,
    ];
    if (info.canonical !== 'L') steps.push(`V = ${formatQ(volumeL)} L = ${formatQ(valueQ)} ${info.canonical}`);
    return scalarResult('volume-for-solution', valueQ, info.canonical, {
      fields: { moles: n.toNumber(), molarity: conc.q.toNumber(), volumeL: volumeL.toNumber() },
      steps,
    });
  });
}

/** Molality from moles of solute and mass of solvent. */
export function molality(input = {}) {
  return guard(() => {
    const obj = input || {};
    const n = nonNegQ(pickField(obj, ['moles'], 'moles').value, 'moles');
    const solv = readSolventMassKg(obj);
    if (solv.kg.isZero()) fail('DIVIDE_BY_ZERO', 'Solvent mass must be greater than zero');
    const m = n.div(solv.kg);
    const steps = [
      'm = n_solute / kg_solvent',
      `m = ${formatQ(n)} mol / ${formatQ(solv.kg)} kg = ${formatQ(m)} mol/kg`,
    ];
    return scalarResult('molality', m, 'mol/kg', {
      fields: { moles: n.toNumber(), solventMassKg: solv.kg.toNumber() },
      steps,
    });
  });
}

/** Moles of solute from molality and mass of solvent. */
export function molesFromMolality(input = {}) {
  return guard(() => {
    const obj = input || {};
    const pq = readQuantity(pickField(obj, ['molality'], 'molality').value, 'mol/kg', 'molality');
    const info = lookupUnit(MOLALITY_UNITS, pq.unit, 'molality');
    const m = pq.q.mul(info.factor);
    if (m.n < 0n) fail('INVALID_INPUT', 'molality must be non-negative');
    const solv = readSolventMassKg(obj);
    const n = m.mul(solv.kg);
    const steps = [
      'n = m × kg_solvent',
      `n = ${formatQ(m)} mol/kg × ${formatQ(solv.kg)} kg = ${formatQ(n)} mol`,
    ];
    return scalarResult('moles-from-molality', n, 'mol', {
      fields: { molality: m.toNumber(), solventMassKg: solv.kg.toNumber() },
      steps,
    });
  });
}

/** Mass of solvent needed for a given moles of solute and molality. */
export function solventMassForMolality(input = {}) {
  return guard(() => {
    const obj = input || {};
    const pq = readQuantity(pickField(obj, ['molality'], 'molality').value, 'mol/kg', 'molality');
    const info = lookupUnit(MOLALITY_UNITS, pq.unit, 'molality');
    const m = pq.q.mul(info.factor);
    if (m.n <= 0n) fail('INVALID_INPUT', 'molality must be greater than zero');
    const n = nonNegQ(pickField(obj, ['moles'], 'moles').value, 'moles');
    const kg = n.div(m);
    const outUnit = obj.unit ?? 'kg';
    const uinfo = lookupUnit(MASS_UNITS, outUnit, 'mass');
    const valueQ = kg.mul(Qint(1000)).div(uinfo.factor);
    const steps = [
      'kg_solvent = n_solute / m',
      `kg_solvent = ${formatQ(n)} mol / ${formatQ(m)} mol/kg = ${formatQ(kg)} kg`,
    ];
    return scalarResult('solvent-mass', valueQ, uinfo.canonical, {
      fields: { moles: n.toNumber(), molality: m.toNumber(), solventMassKg: kg.toNumber() },
      steps,
    });
  });
}

// ---------------------------------------------------------------------------
// Percent, mole fraction, ppm/ppb and density
// ---------------------------------------------------------------------------

/** Mass percent (w/w) of a solution. */
export function massPercent(input = {}) {
  return guard(() => {
    const obj = input || {};
    const solute = readMassGFrom(pickField(obj, ['soluteMassG', 'soluteMass'], 'soluteMass').value, 'g', 'soluteMass');
    const solution = readMassGFrom(pickField(obj, ['solutionMassG', 'solutionMass'], 'solutionMass').value, 'g', 'solutionMass');
    if (solution.q.isZero()) fail('DIVIDE_BY_ZERO', 'Solution mass must be greater than zero');
    if (solute.q.cmp(solution.q) > 0) fail('INVALID_INPUT', 'Solute mass cannot exceed solution mass');
    const fraction = solute.q.div(solution.q);
    const pct = fraction.mul(Qint(100));
    const steps = [
      'w/w % = (m_solute / m_solution) × 100%',
      `w/w % = (${formatQ(solute.q)} g / ${formatQ(solution.q)} g) × 100% = ${formatQ(pct)}%`,
    ];
    return scalarResult('mass-percent', pct, '%', {
      fields: {
        soluteMassG: solute.q.toNumber(),
        solutionMassG: solution.q.toNumber(),
        massFraction: fraction.toNumber(),
      },
      steps,
    });
  });
}

/** Mass of solute in a solution of given mass percent. */
export function soluteMassFromPercent(input = {}) {
  return guard(() => {
    const obj = input || {};
    const pct = nonNegQ(readPercentValue(pickField(obj, ['massPercent', 'percent'], 'massPercent').value, 'massPercent'), 'massPercent');
    if (pct.cmp(Qint(100)) > 0) fail('INVALID_INPUT', 'Mass percent cannot exceed 100%');
    const solution = readMassGFrom(pickField(obj, ['solutionMassG', 'solutionMass'], 'solutionMass').value, 'g', 'solutionMass');
    const mass = solution.q.mul(pct).div(Qint(100));
    const steps = [
      'm_solute = (w/w % / 100) × m_solution',
      `m_solute = (${formatQ(pct)} / 100) × ${formatQ(solution.q)} g = ${formatQ(mass)} g`,
    ];
    return scalarResult('solute-mass-from-percent', mass, 'g', {
      fields: { massPercent: pct.toNumber(), solutionMassG: solution.q.toNumber() },
      steps,
    });
  });
}

/** Total mass of solution that contains a given mass of solute at a given mass percent. */
export function solutionMassFromPercent(input = {}) {
  return guard(() => {
    const obj = input || {};
    const pct = positiveQ(readPercentValue(pickField(obj, ['massPercent', 'percent'], 'massPercent').value, 'massPercent'), 'massPercent');
    if (pct.cmp(Qint(100)) > 0) fail('INVALID_INPUT', 'Mass percent cannot exceed 100%');
    const solute = readMassGFrom(pickField(obj, ['soluteMassG', 'soluteMass'], 'soluteMass').value, 'g', 'soluteMass');
    const solution = solute.q.mul(Qint(100)).div(pct);
    const steps = [
      'm_solution = m_solute / (w/w % / 100)',
      `m_solution = ${formatQ(solute.q)} g / (${formatQ(pct)} / 100) = ${formatQ(solution)} g`,
    ];
    return scalarResult('solution-mass-from-percent', solution, 'g', {
      fields: { massPercent: pct.toNumber(), soluteMassG: solute.q.toNumber() },
      steps,
    });
  });
}

/** Volume percent (v/v) of a solution. */
export function volumePercent(input = {}) {
  return guard(() => {
    const obj = input || {};
    const solute = readVolumeLFrom(pickField(obj, ['soluteVolumeML', 'soluteVolume'], 'soluteVolume').value, 'mL', 'soluteVolume');
    const solution = readVolumeLFrom(pickField(obj, ['solutionVolumeML', 'solutionVolume'], 'solutionVolume').value, 'mL', 'solutionVolume');
    if (solution.q.isZero()) fail('DIVIDE_BY_ZERO', 'Solution volume must be greater than zero');
    if (solute.q.cmp(solution.q) > 0) fail('INVALID_INPUT', 'Solute volume cannot exceed solution volume');
    const pct = solute.q.div(solution.q).mul(Qint(100));
    const steps = [
      'v/v % = (V_solute / V_solution) × 100%',
      `v/v % = (${formatQ(solute.q)} L / ${formatQ(solution.q)} L) × 100% = ${formatQ(pct)}%`,
    ];
    return scalarResult('volume-percent', pct, '%', {
      fields: { soluteVolumeL: solute.q.toNumber(), solutionVolumeL: solution.q.toNumber() },
      steps,
    });
  });
}

/** Mass/volume percent (% w/v, grams of solute per 100 mL of solution). */
export function massVolumePercent(input = {}) {
  return guard(() => {
    const obj = input || {};
    const solute = readMassGFrom(pickField(obj, ['soluteMassG', 'soluteMass'], 'soluteMass').value, 'g', 'soluteMass');
    const solution = readVolumeLFrom(pickField(obj, ['solutionVolumeML', 'solutionVolume'], 'solutionVolume').value, 'mL', 'solutionVolume');
    if (solution.q.isZero()) fail('DIVIDE_BY_ZERO', 'Solution volume must be greater than zero');
    const volumeML = solution.q.mul(Qint(1000));
    const pct = solute.q.div(volumeML).mul(Qint(100));
    const gramsPerL = solute.q.div(solution.q);
    const steps = [
      '% w/v = (g_solute / mL_solution) × 100%',
      `% w/v = (${formatQ(solute.q)} g / ${formatQ(volumeML)} mL) × 100% = ${formatQ(pct)}%`,
    ];
    return scalarResult('mass-volume-percent', pct, '%', {
      fields: { soluteMassG: solute.q.toNumber(), solutionVolumeL: solution.q.toNumber(), gramsPerL: gramsPerL.toNumber() },
      steps,
    });
  });
}

/** Mole fractions of a mixture from component moles. */
export function moleFraction(input = {}) {
  return guard(() => {
    const obj = input || {};
    let comps;
    if (Array.isArray(obj.components)) {
      if (obj.components.length === 0) fail('INVALID_INPUT', 'components must not be empty');
      comps = obj.components.map((c, idx) => {
        const item = c || {};
        if (isMissing(item.moles)) fail('INVALID_INPUT', `components[${idx}].moles is required`);
        return {
          name: item.name !== undefined ? String(item.name) : (item.formula !== undefined ? String(item.formula) : `component ${idx + 1}`),
          moles: nonNegQ(item.moles, `components[${idx}].moles`),
        };
      });
    } else if (!isMissing(obj.molesA) || !isMissing(obj.molesB)) {
      if (isMissing(obj.molesA) || isMissing(obj.molesB)) fail('INVALID_INPUT', 'Provide both molesA and molesB');
      comps = [
        { name: obj.nameA !== undefined ? String(obj.nameA) : 'A', moles: nonNegQ(obj.molesA, 'molesA') },
        { name: obj.nameB !== undefined ? String(obj.nameB) : 'B', moles: nonNegQ(obj.molesB, 'molesB') },
      ];
    } else {
      fail('INVALID_INPUT', 'Provide components or molesA and molesB');
    }
    let total = new Q(0n);
    for (const c of comps) total = total.add(c.moles);
    if (total.isZero()) fail('DIVIDE_BY_ZERO', 'Total moles must be greater than zero');
    const xs = comps.map(c => c.moles.div(total));
    const fractions = comps.map((c, idx) => {
      const x = xs[idx];
      return {
        name: c.name,
        moles: c.moles.toNumber(),
        moleFraction: x.toNumber(),
        moleFractionFormatted: formatQ(x, { sigFigs: 4 }),
        percent: x.mul(Qint(100)).toNumber(),
        formatted: formatQ(x, { sigFigs: 4 }),
      };
    });
    const first = xs[0];
    const steps = ['x_i = n_i / n_total', `n_total = ${formatQ(total)} mol`];
    comps.forEach((c, idx) => {
      steps.push(`x_${c.name} = ${formatQ(c.moles)} mol / ${formatQ(total)} mol = ${formatQ(xs[idx], { sigFigs: 4 })}`);
    });
    return scalarResult('mole-fraction', first, '', {
      sigFigs: 4,
      fields: { totalMoles: total.toNumber(), fractions },
      steps,
    });
  });
}

function massRatioParts(obj) {
  const solute = readMassGFrom(pickField(obj, ['soluteMassG', 'soluteMass'], 'soluteMass').value, 'g', 'soluteMass');
  const solution = readMassGFrom(pickField(obj, ['solutionMassG', 'solutionMass'], 'solutionMass').value, 'g', 'solutionMass');
  if (solution.q.isZero()) fail('DIVIDE_BY_ZERO', 'Solution mass must be greater than zero');
  if (solute.q.cmp(solution.q) > 0) fail('INVALID_INPUT', 'Solute mass cannot exceed solution mass');
  return { solute, solution, fraction: solute.q.div(solution.q) };
}

/** Concentration in parts per million by mass. */
export function ppm(input = {}) {
  return guard(() => {
    const { solute, solution, fraction } = massRatioParts(input || {});
    const value = fraction.mul(Qint(1000000));
    const steps = [
      'ppm = (m_solute / m_solution) × 10⁶',
      `ppm = (${formatQ(solute.q)} g / ${formatQ(solution.q)} g) × 10⁶ = ${formatQ(value)} ppm`,
    ];
    return scalarResult('ppm', value, 'ppm', {
      fields: { soluteMassG: solute.q.toNumber(), solutionMassG: solution.q.toNumber(), massFraction: fraction.toNumber() },
      steps,
    });
  });
}

/** Concentration in parts per billion by mass. */
export function ppb(input = {}) {
  return guard(() => {
    const { solute, solution, fraction } = massRatioParts(input || {});
    const value = fraction.mul(Qint(1000000000));
    const steps = [
      'ppb = (m_solute / m_solution) × 10⁹',
      `ppb = (${formatQ(solute.q)} g / ${formatQ(solution.q)} g) × 10⁹ = ${formatQ(value)} ppb`,
    ];
    return scalarResult('ppb', value, 'ppb', {
      fields: { soluteMassG: solute.q.toNumber(), solutionMassG: solution.q.toNumber(), massFraction: fraction.toNumber() },
      steps,
    });
  });
}

/** Density of a sample from its mass and volume. */
export function density(input = {}) {
  return guard(() => {
    const obj = input || {};
    const mass = readMassGFrom(pickField(obj, ['massG', 'mass'], 'mass').value, 'g', 'mass');
    const vol = readAnyVolumeL(obj, { defaultUnit: 'mL', label: 'volume' });
    if (vol.q.isZero()) fail('DIVIDE_BY_ZERO', 'Volume must be greater than zero');
    const volumeML = vol.q.mul(Qint(1000));
    const rho = mass.q.div(volumeML);
    const kgPerM3 = rho.mul(Qint(1000));
    const steps = [
      'ρ = m / V',
      `ρ = ${formatQ(mass.q)} g / ${formatQ(volumeML)} mL = ${formatQ(rho)} g/mL`,
    ];
    return scalarResult('density', rho, 'g/mL', {
      fields: { massG: mass.q.toNumber(), volumeML: volumeML.toNumber(), kgPerM3: kgPerM3.toNumber() },
      steps,
    });
  });
}

// ---------------------------------------------------------------------------
// Interconversion of concentration scales
// ---------------------------------------------------------------------------

/** Molarity from mass percent, density and molar mass. */
export function molarityFromMassPercent(input = {}) {
  return guard(() => {
    const obj = input || {};
    const pct = nonNegQ(readPercentValue(pickField(obj, ['massPercent', 'percent'], 'massPercent').value, 'massPercent'), 'massPercent');
    if (pct.cmp(Qint(100)) > 0) fail('INVALID_INPUT', 'Mass percent cannot exceed 100%');
    const rho = readDensityGPerML(obj, true);
    const mm = resolveMolarMass(obj);
    const w = pct.div(Qint(100));
    const M = Qint(1000).mul(rho).mul(w).div(mm);
    const steps = [
      `w = ${formatQ(pct)}% / 100 = ${formatQ(w)}`,
      `ρ = ${formatQ(rho)} g/mL = ${formatQ(rho.mul(Qint(1000)))} g/L`,
      'M = (1000 × ρ × w) / M_solute',
      `M = (1000 × ${formatQ(rho)} × ${formatQ(w)}) / ${formatQ(mm)} = ${formatQ(M)} mol/L`,
    ];
    return scalarResult('molarity-from-mass-percent', M, 'M', {
      fields: {
        massPercent: pct.toNumber(),
        massFraction: w.toNumber(),
        densityGPerML: rho.toNumber(),
        molarMass: mm.toNumber(),
      },
      steps,
    });
  });
}

/** Mass percent from molarity, density and molar mass. */
export function massPercentFromMolarity(input = {}) {
  return guard(() => {
    const obj = input || {};
    const conc = readConcentrationMFrom(pickField(obj, ['molarity', 'concentration'], 'molarity').value, 'M', 'molarity');
    const rho = readDensityGPerML(obj, true);
    const mm = resolveMolarMass(obj);
    const w = conc.q.mul(mm).div(Qint(1000).mul(rho));
    const pct = w.mul(Qint(100));
    const steps = [
      'w = (M × M_solute) / (1000 × ρ)',
      `w = (${formatQ(conc.q)} × ${formatQ(mm)}) / (1000 × ${formatQ(rho)}) = ${formatQ(w)}`,
      `w/w % = ${formatQ(w)} × 100% = ${formatQ(pct)}%`,
    ];
    return scalarResult('mass-percent-from-molarity', pct, '%', {
      fields: {
        molarity: conc.q.toNumber(),
        massFraction: w.toNumber(),
        densityGPerML: rho.toNumber(),
        molarMass: mm.toNumber(),
      },
      steps,
    });
  });
}

/** Molality from molarity, density and molar mass. */
export function molalityFromMolarity(input = {}) {
  return guard(() => {
    const obj = input || {};
    const conc = readConcentrationMFrom(pickField(obj, ['molarity', 'concentration'], 'molarity').value, 'M', 'molarity');
    const rho = readDensityGPerML(obj, true);
    const mm = resolveMolarMass(obj);
    const den = Qint(1000).mul(rho).sub(conc.q.mul(mm));
    if (den.n <= 0n) fail('INVALID_INPUT', 'Solution density is too low for this molarity (solvent mass would be non-positive)');
    const m = Qint(1000).mul(conc.q).div(den);
    const steps = [
      'm = 1000 × M / (1000 × ρ − M × M_solute)',
      `m = (1000 × ${formatQ(conc.q)}) / (1000 × ${formatQ(rho)} − ${formatQ(conc.q)} × ${formatQ(mm)}) = ${formatQ(m)} mol/kg`,
    ];
    return scalarResult('molality-from-molarity', m, 'mol/kg', {
      fields: {
        molarity: conc.q.toNumber(),
        densityGPerML: rho.toNumber(),
        molarMass: mm.toNumber(),
      },
      steps,
    });
  });
}

/** Molarity from molality, density and molar mass. */
export function molarityFromMolality(input = {}) {
  return guard(() => {
    const obj = input || {};
    const pq = readQuantity(pickField(obj, ['molality'], 'molality').value, 'mol/kg', 'molality');
    const info = lookupUnit(MOLALITY_UNITS, pq.unit, 'molality');
    const m = pq.q.mul(info.factor);
    if (m.n < 0n) fail('INVALID_INPUT', 'molality must be non-negative');
    const rho = readDensityGPerML(obj, true);
    const mm = resolveMolarMass(obj);
    const den = Qint(1000).add(m.mul(mm));
    const M = Qint(1000).mul(rho).mul(m).div(den);
    const steps = [
      'M = (1000 × ρ × m) / (1000 + m × M_solute)',
      `M = (1000 × ${formatQ(rho)} × ${formatQ(m)}) / (1000 + ${formatQ(m)} × ${formatQ(mm)}) = ${formatQ(M)} mol/L`,
    ];
    return scalarResult('molarity-from-molality', M, 'M', {
      fields: {
        molality: m.toNumber(),
        densityGPerML: rho.toNumber(),
        molarMass: mm.toNumber(),
      },
      steps,
    });
  });
}

/** Molality from mass percent and molar mass. */
export function molalityFromMassPercent(input = {}) {
  return guard(() => {
    const obj = input || {};
    const pct = nonNegQ(readPercentValue(pickField(obj, ['massPercent', 'percent'], 'massPercent').value, 'massPercent'), 'massPercent');
    if (pct.cmp(Qint(100)) >= 0) fail('INVALID_INPUT', 'Mass percent must be less than 100%');
    const mm = resolveMolarMass(obj);
    const w = pct.div(Qint(100));
    const den = mm.mul(new Q(1n).sub(w));
    const m = Qint(1000).mul(w).div(den);
    const steps = [
      'm = (1000 × w) / (M_solute × (1 − w))',
      `m = (1000 × ${formatQ(w)}) / (${formatQ(mm)} × (1 − ${formatQ(w)})) = ${formatQ(m)} mol/kg`,
    ];
    return scalarResult('molality-from-mass-percent', m, 'mol/kg', {
      fields: { massPercent: pct.toNumber(), massFraction: w.toNumber(), molarMass: mm.toNumber() },
      steps,
    });
  });
}

/** Mass percent from molality and molar mass. */
export function massPercentFromMolality(input = {}) {
  return guard(() => {
    const obj = input || {};
    const pq = readQuantity(pickField(obj, ['molality'], 'molality').value, 'mol/kg', 'molality');
    const info = lookupUnit(MOLALITY_UNITS, pq.unit, 'molality');
    const m = pq.q.mul(info.factor);
    if (m.n < 0n) fail('INVALID_INPUT', 'molality must be non-negative');
    const mm = resolveMolarMass(obj);
    const den = Qint(1000).add(m.mul(mm));
    const w = m.mul(mm).div(den);
    const pct = w.mul(Qint(100));
    const steps = [
      'w = (m × M_solute) / (1000 + m × M_solute)',
      `w = (${formatQ(m)} × ${formatQ(mm)}) / (1000 + ${formatQ(m)} × ${formatQ(mm)}) = ${formatQ(w)}`,
      `w/w % = ${formatQ(w)} × 100% = ${formatQ(pct)}%`,
    ];
    return scalarResult('mass-percent-from-molality', pct, '%', {
      fields: { molality: m.toNumber(), massFraction: w.toNumber(), molarMass: mm.toNumber() },
      steps,
    });
  });
}

function concentrationUnitInfo(unit, preferredFamily = null) {
  const key = unitKey(unit);
  if (preferredFamily === 'volumeFraction' && (key === '1' || key === 'fraction')) {
    const info = VOLUME_FRACTION_UNITS.get(key);
    return { family: 'volumeFraction', factor: info.factor, canonical: info.canonical, key };
  }
  const tables = [
    ['molarity', MOLARITY_UNITS],
    ['massConcentration', MASS_CONCENTRATION_UNITS],
    ['molality', MOLALITY_UNITS],
    ['massFraction', MASS_FRACTION_UNITS],
    ['volumeFraction', VOLUME_FRACTION_UNITS],
  ];
  for (const [family, table] of tables) {
    if (table.has(key)) {
      const info = table.get(key);
      return { family, factor: info.factor, canonical: info.canonical, key };
    }
  }
  fail('UNKNOWN_UNIT', `Unit '${unit}' is not supported for concentration`);
}

function convertBaseValue(value, fromFam, toFam, mmFn, rhoFn, rhoSFn) {
  if (fromFam === toFam) return value;
  if (fromFam === 'massConcentration' && toFam === 'massFraction') {
    return value.div(Qint(1000).mul(rhoFn()));
  }
  if (fromFam === 'massFraction' && toFam === 'massConcentration') {
    return value.mul(Qint(1000).mul(rhoFn()));
  }
  if (fromFam === 'molality' && toFam === 'massFraction') {
    const mm = mmFn();
    return value.mul(mm).div(Qint(1000).add(value.mul(mm)));
  }
  if (fromFam === 'massFraction' && toFam === 'molality') {
    const mm = mmFn();
    const oneMinus = new Q(1n).sub(value);
    if (oneMinus.n <= 0n) fail('INVALID_INPUT', 'Mass fraction must be less than 1');
    return Qint(1000).mul(value).div(mm.mul(oneMinus));
  }
  if (fromFam === 'massConcentration' && toFam === 'molality') {
    const mm = mmFn();
    const rho = rhoFn();
    const den = Qint(1000).mul(rho).sub(value);
    if (den.n <= 0n) fail('INVALID_INPUT', 'Solute concentration exceeds solution mass');
    return Qint(1000).mul(value).div(mm.mul(den));
  }
  if (fromFam === 'molality' && toFam === 'massConcentration') {
    const mm = mmFn();
    const rho = rhoFn();
    const den = Qint(1000).add(value.mul(mm));
    return Qint(1000).mul(rho).mul(value).mul(mm).div(den);
  }
  if (fromFam === 'volumeFraction' && toFam === 'massConcentration') {
    return Qint(1000).mul(rhoSFn()).mul(value);
  }
  if (fromFam === 'massConcentration' && toFam === 'volumeFraction') {
    return value.div(Qint(1000).mul(rhoSFn()));
  }
  let M;
  if (fromFam === 'molarity') M = value;
  else if (fromFam === 'massConcentration') {
    const mm = mmFn();
    M = value.div(mm);
  } else if (fromFam === 'molality') {
    const mm = mmFn();
    const rho = rhoFn();
    M = Qint(1000).mul(rho).mul(value).div(Qint(1000).add(value.mul(mm)));
  } else if (fromFam === 'massFraction') {
    const mm = mmFn();
    const rho = rhoFn();
    M = Qint(1000).mul(rho).mul(value).div(mm);
  } else if (fromFam === 'volumeFraction') {
    const mm = mmFn();
    const rhoS = rhoSFn();
    M = Qint(1000).mul(rhoS).mul(value).div(mm);
  } else {
    fail('NOT_SUPPORTED', `Conversion from ${fromFam} is not supported`);
  }
  if (toFam === 'molarity') return M;
  if (toFam === 'massConcentration') return M.mul(mmFn());
  if (toFam === 'molality') {
    const mm = mmFn();
    const rho = rhoFn();
    const den = Qint(1000).mul(rho).sub(M.mul(mm));
    if (den.n <= 0n) fail('INVALID_INPUT', 'Solution density is too low for this concentration');
    return Qint(1000).mul(M).div(den);
  }
  if (toFam === 'massFraction') {
    const mm = mmFn();
    const rho = rhoFn();
    return M.mul(mm).div(Qint(1000).mul(rho));
  }
  if (toFam === 'volumeFraction') {
    const mm = mmFn();
    const rhoS = rhoSFn();
    return M.mul(mm).div(Qint(1000).mul(rhoS));
  }
  fail('NOT_SUPPORTED', `Conversion to ${toFam} is not supported`);
}

/** Convert a concentration between any supported units. */
export function convertConcentration(input = {}) {
  return guard(() => {
    const obj = input || {};
    const pq = readQuantity(obj.value, obj.from ?? null, 'value');
    const fromUnit = pq.unit;
    const toUnit = obj.to;
    if (isMissing(fromUnit)) fail('INVALID_INPUT', 'from unit is required');
    if (isMissing(toUnit)) fail('INVALID_INPUT', 'to unit is required');
    let fromInfo = concentrationUnitInfo(fromUnit);
    const toInfo = concentrationUnitInfo(toUnit, fromInfo.family);
    if (fromInfo.family === 'massFraction' && (unitKey(fromUnit) === '1' || unitKey(fromUnit) === 'fraction') && toInfo.family === 'volumeFraction') {
      fromInfo = concentrationUnitInfo(fromUnit, 'volumeFraction');
    }
    if (pq.q.n < 0n) fail('INVALID_INPUT', 'value must be non-negative');
    const sourceBase = pq.q.mul(fromInfo.factor);
    let mmCache = null;
    let rhoCache = null;
    let rhoSCache = null;
    const mmFn = () => {
      if (mmCache === null) mmCache = resolveMolarMass(obj);
      return mmCache;
    };
    const rhoFn = () => {
      if (rhoCache === null) rhoCache = readDensityGPerML(obj, true);
      return rhoCache;
    };
    const rhoSFn = () => {
      if (rhoSCache === null) rhoSCache = readSoluteDensityGPerML(obj);
      return rhoSCache;
    };
    const targetBase = convertBaseValue(sourceBase, fromInfo.family, toInfo.family, mmFn, rhoFn, rhoSFn);
    const resultQ = targetBase.div(toInfo.factor);
    const steps = [
      `${withUnit(formatQ(pq.q), fromInfo.canonical)} = ${withUnit(formatQ(resultQ), toInfo.canonical)}`,
    ];
    if (mmCache !== null) steps.push(`M_solute = ${formatQ(mmCache)} g/mol`);
    if (rhoCache !== null) steps.push(`ρ_solution = ${formatQ(rhoCache)} g/mL`);
    if (rhoSCache !== null) steps.push(`ρ_solute = ${formatQ(rhoSCache)} g/mL`);
    return scalarResult('concentration-conversion', resultQ, toInfo.canonical, {
      fields: {
        from: fromInfo.canonical,
        to: toInfo.canonical,
        inputValue: pq.q.toNumber(),
        fromFamily: fromInfo.family,
        toFamily: toInfo.family,
      },
      steps,
    });
  });
}

/** Convert a volume between supported units. */
export function convertVolume(input = {}) {
  return guard(() => {
    const obj = input || {};
    const pq = readQuantity(obj.value, obj.from ?? null, 'value');
    const fromUnit = pq.unit;
    const toUnit = obj.to;
    if (isMissing(fromUnit)) fail('INVALID_INPUT', 'from unit is required');
    if (isMissing(toUnit)) fail('INVALID_INPUT', 'to unit is required');
    if (pq.q.n < 0n) fail('INVALID_INPUT', 'value must be non-negative');
    const fromInfo = lookupUnit(VOLUME_UNITS, fromUnit, 'volume');
    const toInfo = lookupUnit(VOLUME_UNITS, toUnit, 'volume');
    const resultQ = pq.q.mul(fromInfo.factor).div(toInfo.factor);
    const steps = [
      `${withUnit(formatQ(pq.q), fromInfo.canonical)} = ${withUnit(formatQ(resultQ), toInfo.canonical)}`,
    ];
    return scalarResult('volume-conversion', resultQ, toInfo.canonical, {
      fields: { from: fromInfo.canonical, to: toInfo.canonical, inputValue: pq.q.toNumber() },
      steps,
    });
  });
}

/** Convert a mass between supported units. */
export function convertMass(input = {}) {
  return guard(() => {
    const obj = input || {};
    const pq = readQuantity(obj.value, obj.from ?? null, 'value');
    const fromUnit = pq.unit;
    const toUnit = obj.to;
    if (isMissing(fromUnit)) fail('INVALID_INPUT', 'from unit is required');
    if (isMissing(toUnit)) fail('INVALID_INPUT', 'to unit is required');
    if (pq.q.n < 0n) fail('INVALID_INPUT', 'value must be non-negative');
    const fromInfo = lookupUnit(MASS_UNITS, fromUnit, 'mass');
    const toInfo = lookupUnit(MASS_UNITS, toUnit, 'mass');
    const resultQ = pq.q.mul(fromInfo.factor).div(toInfo.factor);
    const steps = [
      `${withUnit(formatQ(pq.q), fromInfo.canonical)} = ${withUnit(formatQ(resultQ), toInfo.canonical)}`,
    ];
    return scalarResult('mass-conversion', resultQ, toInfo.canonical, {
      fields: { from: fromInfo.canonical, to: toInfo.canonical, inputValue: pq.q.toNumber() },
      steps,
    });
  });
}

// ---------------------------------------------------------------------------
// Dilution and mixing
// ---------------------------------------------------------------------------

/** Solve C1V1 = C2V2 for any one missing quantity. */
export function dilution(input = {}) {
  return guard(() => {
    const obj = input || {};
    const cDefault = isMissing(obj.cUnit) ? 'M' : obj.cUnit;
    const vDefault = isMissing(obj.vUnit) ? 'mL' : obj.vUnit;
    const cInfoOut = lookupUnit(MOLARITY_UNITS, cDefault, 'concentration');
    const vInfoOut = lookupUnit(VOLUME_UNITS, vDefault, 'volume');
    const keys = ['c1', 'v1', 'c2', 'v2'];
    const missing = keys.filter(k => isMissing(obj[k]));
    if (missing.length === 0) fail('INVALID_INPUT', 'Leave exactly one of c1, v1, c2 and v2 empty to solve for it');
    if (missing.length > 1) fail('INVALID_INPUT', 'Provide exactly three of c1, v1, c2 and v2');
    let C1 = null, V1 = null, C2 = null, V2 = null;
    if (!isMissing(obj.c1)) C1 = readConcentrationMFrom(obj.c1, cDefault, 'c1').q;
    if (!isMissing(obj.c2)) C2 = readConcentrationMFrom(obj.c2, cDefault, 'c2').q;
    if (!isMissing(obj.v1)) V1 = readVolumeLFrom(obj.v1, vDefault, 'v1').q;
    if (!isMissing(obj.v2)) V2 = readVolumeLFrom(obj.v2, vDefault, 'v2').q;
    const target = missing[0];
    let baseValue;
    let outValue;
    let outUnit;
    const steps = ['C1V1 = C2V2'];
    if (target === 'v2') {
      if (C2.isZero()) fail('DIVIDE_BY_ZERO', 'c2 must be greater than zero');
      const n = C1.mul(V1);
      baseValue = n.div(C2);
      V2 = baseValue;
      outUnit = vInfoOut.canonical;
      outValue = baseValue.div(vInfoOut.factor);
      steps.push(`n = C1 × V1 = ${formatQ(C1)} mol/L × ${formatQ(V1)} L = ${formatQ(n)} mol`);
      steps.push(`V2 = n / C2 = ${formatQ(n)} mol / ${formatQ(C2)} mol/L = ${formatQ(baseValue)} L`);
      steps.push(`V2 = ${formatQ(baseValue)} L = ${formatQ(outValue)} ${outUnit}`);
    } else if (target === 'c2') {
      if (V2.isZero()) fail('DIVIDE_BY_ZERO', 'v2 must be greater than zero');
      const n = C1.mul(V1);
      baseValue = n.div(V2);
      C2 = baseValue;
      outUnit = cInfoOut.canonical;
      outValue = baseValue.div(cInfoOut.factor);
      steps.push(`n = C1 × V1 = ${formatQ(C1)} mol/L × ${formatQ(V1)} L = ${formatQ(n)} mol`);
      steps.push(`C2 = n / V2 = ${formatQ(n)} mol / ${formatQ(V2)} L = ${formatQ(baseValue)} mol/L`);
      steps.push(`C2 = ${formatQ(baseValue)} mol/L = ${formatQ(outValue)} ${outUnit}`);
    } else if (target === 'v1') {
      if (C1.isZero()) fail('DIVIDE_BY_ZERO', 'c1 must be greater than zero');
      const n = C2.mul(V2);
      baseValue = n.div(C1);
      V1 = baseValue;
      outUnit = vInfoOut.canonical;
      outValue = baseValue.div(vInfoOut.factor);
      steps.push(`n = C2 × V2 = ${formatQ(C2)} mol/L × ${formatQ(V2)} L = ${formatQ(n)} mol`);
      steps.push(`V1 = n / C1 = ${formatQ(n)} mol / ${formatQ(C1)} mol/L = ${formatQ(baseValue)} L`);
      steps.push(`V1 = ${formatQ(baseValue)} L = ${formatQ(outValue)} ${outUnit}`);
    } else {
      if (V1.isZero()) fail('DIVIDE_BY_ZERO', 'v1 must be greater than zero');
      const n = C2.mul(V2);
      baseValue = n.div(V1);
      C1 = baseValue;
      outUnit = cInfoOut.canonical;
      outValue = baseValue.div(cInfoOut.factor);
      steps.push(`n = C2 × V2 = ${formatQ(C2)} mol/L × ${formatQ(V2)} L = ${formatQ(n)} mol`);
      steps.push(`C1 = n / V1 = ${formatQ(n)} mol / ${formatQ(V1)} L = ${formatQ(baseValue)} mol/L`);
      steps.push(`C1 = ${formatQ(baseValue)} mol/L = ${formatQ(outValue)} ${outUnit}`);
    }
    const quantities = {
      c1: { value: C1.div(cInfoOut.factor).toNumber(), unit: cInfoOut.canonical, formatted: withUnit(formatQ(C1.div(cInfoOut.factor)), cInfoOut.canonical) },
      v1: { value: V1.div(vInfoOut.factor).toNumber(), unit: vInfoOut.canonical, formatted: withUnit(formatQ(V1.div(vInfoOut.factor)), vInfoOut.canonical) },
      c2: { value: C2.div(cInfoOut.factor).toNumber(), unit: cInfoOut.canonical, formatted: withUnit(formatQ(C2.div(cInfoOut.factor)), cInfoOut.canonical) },
      v2: { value: V2.div(vInfoOut.factor).toNumber(), unit: vInfoOut.canonical, formatted: withUnit(formatQ(V2.div(vInfoOut.factor)), vInfoOut.canonical) },
    };
    return scalarResult('dilution', outValue, outUnit, {
      fields: { quantities },
      steps,
    });
  });
}

/** Mix solutions of the same solute: C_final = Σ(C_i V_i) / ΣV_i. */
export function mixSolutions(solutionsInput, options = {}) {
  return guard(() => {
    let arr;
    let opts;
    if (Array.isArray(solutionsInput)) {
      arr = solutionsInput;
      opts = options || {};
    } else {
      const obj = solutionsInput || {};
      arr = obj.solutions;
      opts = obj;
    }
    if (!Array.isArray(arr) || arr.length === 0) fail('INVALID_INPUT', 'solutions must be a non-empty array');
    const cDefault = isMissing(opts.cUnit) ? 'M' : opts.cUnit;
    const vDefault = isMissing(opts.vUnit) ? 'mL' : opts.vUnit;
    const cInfoOut = lookupUnit(MOLARITY_UNITS, cDefault, 'concentration');
    const vInfoOut = lookupUnit(VOLUME_UNITS, vDefault, 'volume');
    let totalN = new Q(0n);
    let totalV = new Q(0n);
    const terms = [];
    for (let idx = 0; idx < arr.length; idx++) {
      const s = arr[idx] || {};
      const cRaw = !isMissing(s.concentration) ? s.concentration : s.c;
      const vRaw = !isMissing(s.volume) ? s.volume : s.v;
      if (isMissing(cRaw)) fail('INVALID_INPUT', `solutions[${idx}] requires a concentration`);
      if (isMissing(vRaw)) fail('INVALID_INPUT', `solutions[${idx}] requires a volume`);
      const c = readConcentrationMFrom(cRaw, cDefault, `solutions[${idx}].concentration`).q;
      const v = readVolumeLFrom(vRaw, vDefault, `solutions[${idx}].volume`).q;
      if (v.isZero()) fail('DIVIDE_BY_ZERO', 'Each solution volume must be greater than zero');
      totalN = totalN.add(c.mul(v));
      totalV = totalV.add(v);
      terms.push(`${formatQ(c)} mol/L × ${formatQ(v)} L`);
    }
    const Cf = totalN.div(totalV);
    const outValue = Cf.div(cInfoOut.factor);
    const finalVolume = totalV.div(vInfoOut.factor);
    const steps = [
      'C_final = (C1V1 + C2V2 + ...) / (V1 + V2 + ...)',
      `Σ(CV) = ${terms.join(' + ')} = ${formatQ(totalN)} mol`,
      `V_total = ${formatQ(totalV)} L`,
      `C_final = ${formatQ(totalN)} mol / ${formatQ(totalV)} L = ${formatQ(Cf)} mol/L`,
    ];
    return scalarResult('mix-solutions', outValue, cInfoOut.canonical, {
      fields: {
        totalMoles: totalN.toNumber(),
        totalVolumeL: totalV.toNumber(),
        finalVolume: {
          value: finalVolume.toNumber(),
          unit: vInfoOut.canonical,
          formatted: withUnit(formatQ(finalVolume), vInfoOut.canonical),
        },
      },
      steps,
    });
  });
}

/** Mix solutions of the same solute given their mass percents and masses. */
export function mixMassPercent(input = {}) {
  return guard(() => {
    const obj = input || {};
    const arr = Array.isArray(obj.parts) ? obj.parts : (Array.isArray(obj.solutions) ? obj.solutions : null);
    if (!arr || arr.length === 0) fail('INVALID_INPUT', 'parts must be a non-empty array');
    let totalMass = new Q(0n);
    let weighted = new Q(0n);
    const terms = [];
    for (let idx = 0; idx < arr.length; idx++) {
      const p = arr[idx] || {};
      const pctRaw = !isMissing(p.massPercent) ? p.massPercent : (!isMissing(p.percent) ? p.percent : p.massFraction);
      if (isMissing(pctRaw)) fail('INVALID_INPUT', `parts[${idx}] requires a massPercent`);
      let pct;
      if (!isMissing(p.massFraction)) {
        const w = nonNegQ(p.massFraction, `parts[${idx}].massFraction`);
        pct = w.mul(Qint(100));
      } else {
        pct = nonNegQ(readPercentValue(pctRaw, `parts[${idx}].massPercent`), `parts[${idx}].massPercent`);
      }
      if (pct.cmp(Qint(100)) > 0) fail('INVALID_INPUT', 'Mass percent cannot exceed 100%');
      const massRaw = !isMissing(p.massG) ? p.massG : p.mass;
      if (isMissing(massRaw)) fail('INVALID_INPUT', `parts[${idx}] requires a mass`);
      const mass = readMassGFrom(massRaw, 'g', `parts[${idx}].mass`).q;
      if (mass.isZero()) fail('INVALID_INPUT', 'Part mass must be greater than zero');
      totalMass = totalMass.add(mass);
      weighted = weighted.add(mass.mul(pct));
      terms.push(`${formatQ(pct)}% × ${formatQ(mass)} g`);
    }
    const pctFinal = weighted.div(totalMass);
    const steps = [
      'w_final = Σ(w_i × m_i) / Σm_i',
      `Σ(w × m) = ${terms.join(' + ')} = ${formatQ(weighted)} g·%`,
      `w_final = ${formatQ(weighted)} g·% / ${formatQ(totalMass)} g = ${formatQ(pctFinal)}%`,
    ];
    return scalarResult('mix-mass-percent', pctFinal, '%', {
      fields: { totalMassG: totalMass.toNumber() },
      steps,
    });
  });
}

/** Volume of concentrated stock and solvent needed to prepare a diluted solution. */
export function prepareDilution(input = {}) {
  return guard(() => {
    const obj = input || {};
    const targetVol = readAnyVolumeL({
      volumeL: obj.targetVolumeL,
      volumeML: obj.targetVolumeML,
      volume: obj.targetVolume,
    }, { defaultUnit: obj.targetVolumeUnit ?? 'mL', label: 'targetVolume' });
    const targetConcRaw = !isMissing(obj.targetMolarity) ? obj.targetMolarity : obj.targetConcentration;
    if (isMissing(targetConcRaw)) fail('INVALID_INPUT', 'targetMolarity is required');
    const targetMolarity = readConcentrationMFrom(targetConcRaw, 'M', 'targetMolarity').q;
    if (targetVol.q.isZero()) fail('DIVIDE_BY_ZERO', 'Target volume must be greater than zero');
    let stockMolarity;
    const steps = [];
    if (!isMissing(obj.stockMolarity)) {
      stockMolarity = readConcentrationMFrom(obj.stockMolarity, 'M', 'stockMolarity').q;
    } else if (!isMissing(obj.stockConcentration)) {
      stockMolarity = readConcentrationMFrom(obj.stockConcentration, 'M', 'stockConcentration').q;
    } else if (!isMissing(obj.stockPercent) || !isMissing(obj.stockMassPercent) || !isMissing(obj.percent)) {
      const pctRaw = !isMissing(obj.stockPercent) ? obj.stockPercent : (!isMissing(obj.stockMassPercent) ? obj.stockMassPercent : obj.percent);
      const pct = nonNegQ(readPercentValue(pctRaw, 'stockPercent'), 'stockPercent');
      if (pct.cmp(Qint(100)) > 0) fail('INVALID_INPUT', 'Mass percent cannot exceed 100%');
      const rho = readDensityGPerML({
        densityGPerML: obj.stockDensityGPerML,
        density: !isMissing(obj.stockDensity) ? obj.stockDensity : obj.density,
      }, true);
      const mm = resolveMolarMass(obj);
      const w = pct.div(Qint(100));
      stockMolarity = Qint(1000).mul(rho).mul(w).div(mm);
      steps.push(`M_stock = (1000 × ρ × w) / M_solute = (1000 × ${formatQ(rho)} × ${formatQ(w)}) / ${formatQ(mm)} = ${formatQ(stockMolarity)} mol/L`);
    } else {
      fail('INVALID_INPUT', 'Provide stockMolarity or a stock mass percent with density and formula');
    }
    if (stockMolarity.isZero()) fail('DIVIDE_BY_ZERO', 'Stock concentration must be greater than zero');
    if (targetMolarity.cmp(stockMolarity) > 0) {
      fail('INVALID_INPUT', 'Target concentration cannot exceed the stock concentration without adding solute');
    }
    const stockVolL = targetMolarity.mul(targetVol.q).div(stockMolarity);
    const solventVolL = targetVol.q.sub(stockVolL);
    const stockVolML = stockVolL.mul(Qint(1000));
    const solventVolML = solventVolL.mul(Qint(1000));
    const targetVolML = targetVol.q.mul(Qint(1000));
    const vInfo = lookupUnit(VOLUME_UNITS, obj.stockVolumeUnit ?? 'mL', 'volume');
    const outValue = stockVolL.div(vInfo.factor);
    steps.push(`V_stock = (C_target × V_target) / C_stock = (${formatQ(targetMolarity)} × ${formatQ(targetVol.q)}) / ${formatQ(stockMolarity)} = ${formatQ(stockVolL)} L`);
    steps.push(`V_solvent = V_final − V_stock = ${formatQ(targetVol.q)} L − ${formatQ(stockVolL)} L = ${formatQ(solventVolL)} L`);
    return scalarResult('prepare-dilution', outValue, vInfo.canonical, {
      fields: {
        stockMolarity: stockMolarity.toNumber(),
        stockVolumeML: stockVolML.toNumber(),
        solventVolumeML: solventVolML.toNumber(),
        finalVolumeML: targetVolML.toNumber(),
        targetMolarity: targetMolarity.toNumber(),
      },
      steps,
    });
  });
}

// ---------------------------------------------------------------------------
// Solution stoichiometry and titration
// ---------------------------------------------------------------------------

function speciesKeyFromAtoms(atoms, charge) {
  const keys = Object.keys(atoms).sort();
  return keys.map(k => `${k}${atoms[k]}`).join('') + `|${charge}`;
}

function parseSpeciesForEquation(text) {
  const t = String(text ?? '').trim();
  if (!t) fail('INVALID_INPUT', 'Empty species in equation');
  if (/^(e-|e\^-|e−|e\^−)$/.test(t)) {
    return { formula: 'e-', atoms: {}, charge: -1, key: speciesKeyFromAtoms({}, -1) };
  }
  const p = parseFormulaInternal(t);
  return { formula: p.formula, atoms: p.atoms, charge: p.charge, key: speciesKeyFromAtoms(p.atoms, p.charge) };
}

function splitSideTerms(side) {
  const terms = [];
  let depth = 0;
  let cur = '';
  for (let i = 0; i < side.length; i++) {
    const ch = side[i];
    if (ch === '(' || ch === '[' || ch === '{') depth += 1;
    else if (ch === ')' || ch === ']' || ch === '}') depth = Math.max(0, depth - 1);
    if (ch === '+' && depth === 0) {
      const prev = side.slice(0, i).trimEnd().slice(-1);
      const nextNon = side.slice(i + 1).trimStart()[0] || '';
      const isSeparator = prev !== '^' && /[A-Z0-9([]/.test(nextNon);
      if (isSeparator) {
        terms.push(cur);
        cur = '';
        continue;
      }
    }
    cur += ch;
  }
  terms.push(cur);
  return terms.map(t => t.trim()).filter(t => t.length > 0);
}

function parseTerm(term) {
  let t = term.trim();
  const m = t.match(/^(\d+)\s*(.+)$/);
  let coefficient = 1;
  if (m) {
    coefficient = parseInt(m[1], 10);
    t = m[2];
  }
  if (!(coefficient > 0)) fail('INVALID_INPUT', `Invalid coefficient in term '${term}'`);
  const sp = parseSpeciesForEquation(t);
  return { coefficient, ...sp };
}

function parseBalancedEquationInternal(eqRaw) {
  if (isMissing(eqRaw)) fail('INVALID_INPUT', 'equation is required');
  let eq = String(eqRaw).trim();
  eq = eq.replace(/^\\ce\s*\{([\s\S]*)\}$/, '$1').replace(/\\ce\s*\{([^{}]*)\}/g, '$1');
  eq = eq.replace(/\\longrightarrow|\\rightarrow|\\to\b/g, '→')
         .replace(/\\rightleftharpoons|\\leftrightharpoons/g, '⇌');
  eq = eq.replace(/\((aq|s|l|g|cr|am)\)/g, '');
  const arrowRe = /(<=>|<->|-->|->|⇌|⇄|→|⟶|↔|=)/;
  const am = eq.match(arrowRe);
  if (!am) fail('INVALID_INPUT', 'equation must contain a reaction arrow');
  const leftRaw = eq.slice(0, am.index);
  const rightRaw = eq.slice(am.index + am[0].length);
  const leftTerms = splitSideTerms(leftRaw);
  const rightTerms = splitSideTerms(rightRaw);
  if (leftTerms.length === 0 || rightTerms.length === 0) fail('INVALID_INPUT', 'equation must have species on both sides');
  const left = leftTerms.map(parseTerm);
  const right = rightTerms.map(parseTerm);
  const elementOrder = [];
  const seen = new Set();
  for (const sp of [...left, ...right]) {
    for (const el of Object.keys(sp.atoms)) {
      if (!seen.has(el)) { seen.add(el); elementOrder.push(el); }
    }
  }
  let chargeLeft = 0;
  let chargeRight = 0;
  for (const sp of left) chargeLeft += sp.coefficient * sp.charge;
  for (const sp of right) chargeRight += sp.coefficient * sp.charge;
  for (const el of elementOrder) {
    let l = 0;
    let r = 0;
    for (const sp of left) l += sp.coefficient * (sp.atoms[el] || 0);
    for (const sp of right) r += sp.coefficient * (sp.atoms[el] || 0);
    if (l !== r) fail('UNBALANCED_EQUATION', `Equation is not balanced: ${el} has ${l} on the left and ${r} on the right`);
  }
  if (chargeLeft !== chargeRight) {
    fail('UNBALANCED_EQUATION', `Equation is not balanced: charge is ${chargeLeft} on the left and ${chargeRight} on the right`);
  }
  return { equation: eq, left, right };
}

function findEquationSpecies(parsedEq, speciesRaw, sidePref, label) {
  if (isMissing(speciesRaw)) fail('INVALID_INPUT', `${label}.species is required`);
  const sp = parseSpeciesForEquation(speciesRaw);
  const matches = [];
  for (const sideName of ['left', 'right']) {
    if (sidePref && sidePref !== sideName) continue;
    for (const term of parsedEq[sideName]) {
      if (term.key === sp.key) matches.push({ ...term, side: sideName });
    }
  }
  if (matches.length === 0) fail('UNKNOWN_SPECIES', `${label} species '${speciesRaw}' is not in the equation`);
  if (matches.length > 1) {
    fail('INVALID_INPUT', `${label} species '${speciesRaw}' appears more than once in the equation; add ${label}.side ('left' or 'right')`);
  }
  return matches[0];
}

function solutionStoichiometryInternal(obj) {
  const parsedEq = parseBalancedEquationInternal(obj.equation);
  const given = obj.given || {};
  const target = obj.target || {};
  const gSp = findEquationSpecies(parsedEq, given.species, given.side, 'given');
  const tSp = findEquationSpecies(parsedEq, target.species, target.side, 'target');
  const steps = [`Balanced ratio: ${tSp.coefficient}/${gSp.coefficient} = ${tSp.coefficient / gSp.coefficient} mol ${tSp.formula} per mol ${gSp.formula}`];
  let nGiven;
  if (!isMissing(given.moles)) {
    nGiven = nonNegQ(given.moles, 'given.moles');
  } else if (!isMissing(given.massG) || !isMissing(given.mass)) {
    const mass = readMassGFrom(pickField(given, ['massG', 'mass'], 'given.mass').value, 'g', 'given.mass');
    const mmGiven = resolveMolarMass({ formula: gSp.formula });
    nGiven = mass.q.div(mmGiven);
    steps.push(`n(${gSp.formula}) = m / M = ${formatQ(mass.q)} g / ${formatQ(mmGiven)} g/mol = ${formatQ(nGiven)} mol`);
  } else if (!isMissing(given.concentration) || !isMissing(given.molarity)) {
    const cRaw = !isMissing(given.molarity) ? given.molarity : given.concentration;
    const conc = readConcentrationMFrom(cRaw, 'M', 'given.concentration').q;
    const gVolObj = { volumeL: given.volumeL, volumeML: given.volumeML, volume: given.volume };
    const vol = readAnyVolumeL(gVolObj, { defaultUnit: given.volumeUnit ?? 'mL', label: 'given.volume' });
    nGiven = conc.mul(vol.q);
    steps.push(`n(${gSp.formula}) = C × V = ${formatQ(conc)} mol/L × ${formatQ(vol.q)} L = ${formatQ(nGiven)} mol`);
  } else {
    fail('INVALID_INPUT', 'given requires moles, massG or mass, or concentration/molarity with volume');
  }
  const nTarget = nGiven.mul(Qint(tSp.coefficient)).div(Qint(gSp.coefficient));
  steps.push(`n(${tSp.formula}) = n(${gSp.formula}) × ${tSp.coefficient}/${gSp.coefficient} = ${formatQ(nGiven)} mol × ${tSp.coefficient}/${gSp.coefficient} = ${formatQ(nTarget)} mol`);
  const mmTarget = resolveMolarMass({ formula: tSp.formula });
  const massTarget = nTarget.mul(mmTarget);
  const hasTargetConc = !isMissing(target.concentration) || !isMissing(target.molarity);
  let targetConc = null;
  let volumeTargetL = null;
  if (hasTargetConc) {
    const cRaw = !isMissing(target.molarity) ? target.molarity : target.concentration;
    targetConc = readConcentrationMFrom(cRaw, 'M', 'target.concentration').q;
    if (targetConc.isZero()) fail('DIVIDE_BY_ZERO', 'Target concentration must be greater than zero');
    volumeTargetL = nTarget.div(targetConc);
  }
  let mode;
  let outUnit;
  const unitOpt = target.unit;
  if (!isMissing(unitOpt)) {
    const key = unitKey(unitOpt);
    if (MASS_UNITS.has(key)) mode = 'mass';
    else if (VOLUME_UNITS.has(key)) mode = 'volume';
    else if (key === 'mol' || key === 'mmol' || key === 'umol') mode = 'moles';
    else fail('UNKNOWN_UNIT', `Unit '${unitOpt}' is not supported for the target amount`);
  } else {
    mode = hasTargetConc ? 'volume' : 'mass';
  }
  let outValue;
  if (mode === 'volume') {
    if (volumeTargetL === null) fail('MISSING_DATA', 'Target concentration is required to compute a volume');
    const vUnit = isMissing(unitOpt) ? 'mL' : unitOpt;
    const vInfo = lookupUnit(VOLUME_UNITS, vUnit, 'volume');
    outUnit = vInfo.canonical;
    outValue = volumeTargetL.div(vInfo.factor);
    steps.push(`V(${tSp.formula}) = n / C = ${formatQ(nTarget)} mol / ${formatQ(targetConc)} mol/L = ${formatQ(volumeTargetL)} L`);
    if (outUnit !== 'L') steps.push(`V(${tSp.formula}) = ${formatQ(volumeTargetL)} L = ${formatQ(outValue)} ${outUnit}`);
  } else if (mode === 'moles') {
    const mUnit = isMissing(unitOpt) ? 'mol' : unitOpt;
    if (unitKey(mUnit) === 'mmol') { outUnit = 'mmol'; outValue = nTarget.mul(Qint(1000)); }
    else if (unitKey(mUnit) === 'umol' || unitKey(mUnit) === 'µmol') { outUnit = 'µmol'; outValue = nTarget.mul(Qint(1000000)); }
    else { outUnit = 'mol'; outValue = nTarget; }
    steps.push(`n(${tSp.formula}) = ${formatQ(outValue)} ${outUnit}`);
  } else {
    const mUnit = isMissing(unitOpt) ? 'g' : unitOpt;
    const mInfo = lookupUnit(MASS_UNITS, mUnit, 'mass');
    outUnit = mInfo.canonical;
    outValue = massTarget.div(mInfo.factor);
    steps.push(`m(${tSp.formula}) = n × M = ${formatQ(nTarget)} mol × ${formatQ(mmTarget)} g/mol = ${formatQ(massTarget)} g`);
    if (outUnit !== 'g') steps.push(`m(${tSp.formula}) = ${formatQ(massTarget)} g = ${formatQ(outValue)} ${outUnit}`);
  }
  const res = scalarResult('solution-stoichiometry', outValue, outUnit, {
    fields: {
      equation: parsedEq.equation,
      givenSpecies: gSp.formula,
      targetSpecies: tSp.formula,
      coefficientRatio: tSp.coefficient / gSp.coefficient,
      molesGiven: nGiven.toNumber(),
      molesTarget: nTarget.toNumber(),
      massTargetG: massTarget.toNumber(),
      targetMolarity: targetConc === null ? null : targetConc.toNumber(),
      volumeTargetL: volumeTargetL === null ? null : volumeTargetL.toNumber(),
    },
    steps,
  });
  return res;
}

/** Solve a solution reaction from a balanced equation: moles, mass or volume of a target species. */
export function solutionStoichiometry(input = {}) {
  return guard(() => solutionStoichiometryInternal(input || {}));
}

/** Titration volume from a balanced equation, analyte amount and titrant concentration. */
export function titration(input = {}) {
  return guard(() => {
    const obj = input || {};
    if (!obj.analyte || !obj.titrant) fail('INVALID_INPUT', 'analyte and titrant are required');
    const target = { ...obj.titrant };
    if (isMissing(target.unit)) target.unit = obj.unit ?? 'mL';
    const res = solutionStoichiometryInternal({ equation: obj.equation, given: obj.analyte, target });
    res.kind = 'titration';
    return res;
  });
}

// ---------------------------------------------------------------------------
// Colligative properties
// ---------------------------------------------------------------------------

const VAN_T_HOFF_FORMULAS = {
  NaCl: 2, KCl: 2, LiCl: 2, KBr: 2, NaBr: 2, KI: 2, NaI: 2, CsCl: 2, RbCl: 2,
  HCl: 2, HBr: 2, HI: 2, HNO3: 2, HClO4: 2, NaOH: 2, KOH: 2, LiOH: 2, RbOH: 2, CsOH: 2,
  NH4Cl: 2, NH4NO3: 2, NH4Br: 2, NaNO3: 2, KNO3: 2, AgNO3: 2, NaHCO3: 2, KHCO3: 2, NaHSO4: 2,
  NaF: 2, KF: 2, NaClO3: 2, KClO3: 2, NaIO3: 2,
  CaCl2: 3, MgCl2: 3, BaCl2: 3, SrCl2: 3, CaBr2: 3, MgBr2: 3, CaI2: 3, MgI2: 3,
  'Ca(OH)2': 3, 'Ba(OH)2': 3, 'Sr(OH)2': 3, 'Mg(OH)2': 3,
  Na2SO4: 3, K2SO4: 3, '(NH4)2SO4': 3, Na2CO3: 3, K2CO3: 3, Na2SO3: 3, K2SO3: 3, Na2S: 3, K2S: 3,
  H2SO4: 3, H2CO3: 3, H2SO3: 3,
  AlCl3: 4, AlBr3: 4, AlI3: 4, FeCl3: 4, FeBr3: 4, FeCl2: 3, CoCl2: 3, NiCl2: 3, CuCl2: 3, ZnCl2: 3,
  MnCl2: 3, SnCl2: 3, 'Pb(NO3)2': 3,
  Na3PO4: 4, K3PO4: 4, Na3PO3: 4,
  'Al2(SO4)3': 5, 'Fe2(SO4)3': 5, 'Cr2(SO4)3': 5,
  'Ca3(PO4)2': 5, 'Mg3(PO4)2': 5,
  CH3COOH: 1, C2H4O2: 1, NH3: 1, C2H5OH: 1, C2H6O: 1, CH3OH: 1, CH4O: 1,
  C6H12O6: 1, C12H22O11: 1, C3H8O3: 1, 'CO(NH2)2': 1, CH4N2O: 1,
};
let VAN_T_HOFF = null;

function vanHoffTable() {
  if (VAN_T_HOFF === null) {
    VAN_T_HOFF = new Map();
    for (const [formula, i] of Object.entries(VAN_T_HOFF_FORMULAS)) {
      const p = parseFormulaInternal(formula);
      VAN_T_HOFF.set(speciesKeyFromAtoms(p.atoms, p.charge), i);
    }
  }
  return VAN_T_HOFF;
}

function readVanHoff(obj) {
  if (!isMissing(obj.i)) return positiveQ(obj.i, 'i');
  if (!isMissing(obj.formula)) {
    const p = parseFormulaInternal(obj.formula);
    const key = speciesKeyFromAtoms(p.atoms, p.charge);
    const i = vanHoffTable().get(key);
    if (i === undefined) {
      fail('UNKNOWN_SPECIES', `No ideal van't Hoff factor is tabulated for '${obj.formula}'; supply i explicitly`);
    }
    return Qint(i);
  }
  fail('MISSING_DATA', "Supply i or a formula for the solute");
}

function readMolalityQ(obj) {
  const pq = readQuantity(pickField(obj, ['molality'], 'molality').value, 'mol/kg', 'molality');
  const info = lookupUnit(MOLALITY_UNITS, pq.unit, 'molality');
  const m = pq.q.mul(info.factor);
  if (m.n < 0n) fail('INVALID_INPUT', 'molality must be non-negative');
  return m;
}

/** Ideal van't Hoff factor for a tabulated solute, or an explicit i. */
export function vanHoffFactor(input = {}) {
  return guard(() => {
    let obj;
    if (typeof input === 'string') obj = { formula: input };
    else obj = input || {};
    let i;
    let name = null;
    if (!isMissing(obj.i)) {
      i = positiveQ(obj.i, 'i');
      name = obj.formula ? String(obj.formula) : null;
    } else {
      if (isMissing(obj.formula)) fail('INVALID_INPUT', 'A formula or i is required');
      name = String(obj.formula);
      const p = parseFormulaInternal(obj.formula);
      const key = speciesKeyFromAtoms(p.atoms, p.charge);
      const tabulated = vanHoffTable().get(key);
      if (tabulated === undefined) {
        fail('UNKNOWN_SPECIES', `No ideal van't Hoff factor is tabulated for '${obj.formula}'; supply i explicitly`);
      }
      i = Qint(tabulated);
    }
    return scalarResult('van-t-hoff-factor', i, '', {
      fields: { formula: name },
      steps: [`i = ${formatQ(i)}`],
    });
  });
}

/** Boiling-point elevation ΔTb = i·Kb·m. */
export function boilingPointElevation(input = {}) {
  return guard(() => {
    const obj = input || {};
    const m = readMolalityQ(obj);
    const i = readVanHoff(obj);
    let kb;
    if (isMissing(obj.kb)) kb = qFrom(CONSTANTS.Kb_water);
    else {
      const pq = readQuantity(obj.kb, '°C·kg/mol', 'kb');
      kb = pq.q;
    }
    if (kb.n <= 0n) fail('INVALID_INPUT', 'kb must be greater than zero');
    const deltaT = i.mul(kb).mul(m);
    const t0 = isMissing(obj.solventBoilingPointC) ? Qint(100) : qFrom(obj.solventBoilingPointC, 'solventBoilingPointC');
    const bp = t0.add(deltaT);
    const steps = [
      'ΔTb = i × Kb × m',
      `ΔTb = ${formatQ(i)} × ${formatQ(kb)} °C·kg/mol × ${formatQ(m)} mol/kg = ${formatQ(deltaT)} °C`,
      `Tb = Tb° + ΔTb = ${formatQ(t0)} °C + ${formatQ(deltaT)} °C = ${formatQ(bp)} °C`,
    ];
    return scalarResult('boiling-point-elevation', deltaT, '°C', {
      fields: {
        molality: m.toNumber(),
        i: i.toNumber(),
        kb: kb.toNumber(),
        boilingPointC: bp.toNumber(),
      },
      steps,
    });
  });
}

/** Freezing-point depression ΔTf = i·Kf·m. */
export function freezingPointDepression(input = {}) {
  return guard(() => {
    const obj = input || {};
    const m = readMolalityQ(obj);
    const i = readVanHoff(obj);
    let kf;
    if (isMissing(obj.kf)) kf = qFrom(CONSTANTS.Kf_water);
    else {
      const pq = readQuantity(obj.kf, '°C·kg/mol', 'kf');
      kf = pq.q;
    }
    if (kf.n <= 0n) fail('INVALID_INPUT', 'kf must be greater than zero');
    const deltaT = i.mul(kf).mul(m);
    const t0 = isMissing(obj.solventFreezingPointC) ? new Q(0n) : qFrom(obj.solventFreezingPointC, 'solventFreezingPointC');
    const fp = t0.sub(deltaT);
    const steps = [
      'ΔTf = i × Kf × m',
      `ΔTf = ${formatQ(i)} × ${formatQ(kf)} °C·kg/mol × ${formatQ(m)} mol/kg = ${formatQ(deltaT)} °C`,
      `Tf = Tf° − ΔTf = ${formatQ(t0)} °C − ${formatQ(deltaT)} °C = ${formatQ(fp)} °C`,
    ];
    return scalarResult('freezing-point-depression', deltaT, '°C', {
      fields: {
        molality: m.toNumber(),
        i: i.toNumber(),
        kf: kf.toNumber(),
        freezingPointC: fp.toNumber(),
      },
      steps,
    });
  });
}

/** Osmotic pressure π = i·M·R·T (atm). */
export function osmoticPressure(input = {}) {
  return guard(() => {
    const obj = input || {};
    const conc = readConcentrationMFrom(pickField(obj, ['molarity', 'concentration'], 'molarity').value, 'M', 'molarity');
    const i = readVanHoff(obj);
    const T = isMissing(obj.temperatureK) ? qFrom('298.15') : positiveQ(obj.temperatureK, 'temperatureK');
    const R = qFrom(CONSTANTS.R_L_atm);
    const atm = i.mul(conc.q).mul(R).mul(T);
    const kPa = atm.mul(qFrom('101.325'));
    const steps = [
      'π = i × M × R × T',
      `π = ${formatQ(i)} × ${formatQ(conc.q)} mol/L × ${formatQ(R)} L·atm/(mol·K) × ${formatQ(T)} K = ${formatQ(atm)} atm`,
      `π = ${formatQ(atm)} atm × 101.325 kPa/atm = ${formatQ(kPa)} kPa`,
    ];
    return scalarResult('osmotic-pressure', atm, 'atm', {
      fields: {
        molarity: conc.q.toNumber(),
        i: i.toNumber(),
        temperatureK: T.toNumber(),
        kPa: kPa.toNumber(),
      },
      steps,
    });
  });
}
