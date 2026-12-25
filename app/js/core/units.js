/**
 * Physical units, dimensional analysis and quantity arithmetic.
 *
 * The engine is self-contained (no dependencies, no eval) and exact where the
 * conversion factors are exact: every unit factor and quantity value is held as
 * a BigInt rational, so 1 in = 2.54 cm and 0.1 m + 0.2 m = 0.3 m hold exactly.
 * Irrational definitions (degrees, revolutions) use a 60-digit value of pi;
 * decimal output is rounded to the requested number of significant digits.
 *
 * Amounts are represented by the Quantity class. Units may be written with
 * symbols or words, unicode superscripts or caret exponents, multiplication by
 * space, dot or asterisk, and division by slash or "per".
 */

// ---------------------------------------------------------------------------
// Errors
// ---------------------------------------------------------------------------

export class UnitError extends Error {
  constructor(message, code = 'UNIT_ERROR', details = undefined) {
    super(message);
    this.name = 'UnitError';
    this.code = code;
    if (details !== undefined) this.details = details;
  }
}

function describeValue(value) {
  if (typeof value === 'bigint') return `${value}n`;
  if (typeof value === 'string') return JSON.stringify(value);
  if (value instanceof Rational) return value.toString();
  try { return String(value); } catch { return typeof value; }
}

// ---------------------------------------------------------------------------
// Exact rational arithmetic
// ---------------------------------------------------------------------------

const MAX_DECIMAL_EXPONENT = 100000;
const POW10_CACHE = new Map([[0, 1n]]);

function pow10(k) {
  if (!Number.isInteger(k) || Math.abs(k) > MAX_DECIMAL_EXPONENT) {
    throw new UnitError(`Decimal exponent out of range: ${k}`, 'RANGE');
  }
  let v = POW10_CACHE.get(k);
  if (v === undefined) {
    v = 10n ** BigInt(k);
    if (POW10_CACHE.size < 512) POW10_CACHE.set(k, v);
  }
  return v;
}

function bigAbs(x) { return x < 0n ? -x : x; }

function bigGcd(a, b) {
  a = bigAbs(a); b = bigAbs(b);
  while (b !== 0n) { const t = a % b; a = b; b = t; }
  return a;
}

function bigBitLength(x) {
  return x <= 0n ? 0 : x.toString(2).length;
}

function bigIntSqrtFloor(x) {
  if (x < 0n) throw new UnitError('Square root of a negative integer', 'DOMAIN');
  if (x < 2n) return x;
  let x0 = x;
  let x1 = (x0 + 1n) >> 1n;
  while (x1 < x0) {
    x0 = x1;
    x1 = (x1 + x / x1) >> 1n;
  }
  return x0;
}

function bigIntNthRootFloor(x, n) {
  if (x < 0n) throw new UnitError('Even root of a negative integer', 'DOMAIN');
  if (n <= 0n) throw new UnitError('Root index must be positive', 'DOMAIN');
  if (n === 1n || x < 2n) return x;
  let lo = 0n;
  let hi = 1n << BigInt(Math.ceil(bigBitLength(x) / Number(n)) + 1);
  while (lo < hi) {
    const mid = (lo + hi + 1n) >> 1n;
    if (mid ** n <= x) lo = mid; else hi = mid - 1n;
  }
  return lo;
}

function divRoundNonNegative(num, den, mode) {
  // num >= 0, den > 0
  const q = num / den;
  const r = num % den;
  if (r === 0n) return q;
  switch (mode) {
    case 'truncate':
      return q;
    case 'half-up':
      return r * 2n >= den ? q + 1n : q;
    case 'half-even': {
      const twice = r * 2n;
      if (twice > den) return q + 1n;
      if (twice < den) return q;
      return q % 2n === 0n ? q : q + 1n;
    }
    case 'floor':
      return q;
    case 'ceiling':
      return q + 1n;
    default:
      throw new UnitError(`Unknown rounding mode: ${mode}`, 'ROUNDING_MODE');
  }
}

function roundQuotientSigned(num, den, mode) {
  // Round the rational num/den (den > 0) according to mode.
  if (mode === 'floor' || mode === 'ceiling') {
    if (num >= 0n) return divRoundNonNegative(num, den, mode);
    const a = -num;
    if (mode === 'floor') return -divRoundNonNegative(a, den, 'ceiling');
    return -divRoundNonNegative(a, den, 'floor');
  }
  if (num >= 0n) return divRoundNonNegative(num, den, mode);
  return -divRoundNonNegative(-num, den, mode);
}

function trimFraction(text) {
  if (!text.includes('.')) return text;
  return text.replace(/0+$/, '').replace(/\.$/, '');
}

function superscriptInteger(value) {
  const map = { '0': '⁰', '1': '¹', '2': '²', '3': '³', '4': '⁴', '5': '⁵', '6': '⁶', '7': '⁷', '8': '⁸', '9': '⁹', '-': '⁻' };
  return String(value).split('').map(ch => map[ch] ?? ch).join('');
}

const ROUNDING_MODES = Object.freeze(['half-up', 'half-even', 'truncate', 'floor', 'ceiling']);
const NUMBER_FORMATS = Object.freeze(['auto', 'normal', 'scientific', 'engineering']);

export class Rational {
  constructor(numerator, denominator = 1n) {
    let n = typeof numerator === 'bigint' ? numerator : BigInt(numerator);
    let d = typeof denominator === 'bigint' ? denominator : BigInt(denominator);
    if (d === 0n) throw new UnitError('Division by zero', 'DIV_ZERO');
    if (d < 0n) { n = -n; d = -d; }
    if (n === 0n) { d = 1n; } else {
      const g = bigGcd(n, d);
      if (g !== 1n) { n /= g; d /= g; }
    }
    this.n = n;
    this.d = d;
    Object.freeze(this);
  }

  static from(value) {
    if (value instanceof Rational) return value;
    if (typeof value === 'bigint') return new Rational(value, 1n);
    if (typeof value === 'number') {
      if (!Number.isFinite(value)) throw new UnitError(`Not a finite number: ${value}`, 'INVALID_NUMBER');
      return Rational.fromString(String(value));
    }
    if (typeof value === 'string') return Rational.fromString(value);
    if (Array.isArray(value) && value.length === 2) return new Rational(BigInt(value[0]), BigInt(value[1]));
    if (value && typeof value === 'object' && 'n' in value && 'd' in value) {
      return new Rational(BigInt(value.n), BigInt(value.d));
    }
    throw new UnitError(`Cannot interpret ${describeValue(value)} as a number`, 'INVALID_NUMBER');
  }

  static fromString(text) {
    if (typeof text !== 'string') throw new UnitError(`Expected a number string, got ${describeValue(text)}`, 'INVALID_NUMBER');
    const s = text.trim().replace(/[−–—]/g, '-').replace(/\u00a0/g, '');
    if (!s) throw new UnitError('Empty number', 'INVALID_NUMBER');
    const frac = s.match(/^([+-]?\d+)\s*\/\s*([+-]?\d+)$/);
    if (frac) return new Rational(BigInt(frac[1]), BigInt(frac[2]));
    const m = s.match(/^([+-]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))(?:[eE]([+-]?\d+))?$/);
    if (!m) throw new UnitError(`Cannot parse number: "${text}"`, 'INVALID_NUMBER');
    const sign = m[1] === '-' ? -1n : 1n;
    const intPart = m[2] ?? '0';
    const fracPart = m[3] !== undefined ? m[3] : (m[4] ?? '');
    const exp = m[5] ? Number(m[5]) : 0;
    if (!Number.isFinite(exp) || Math.abs(exp) > MAX_DECIMAL_EXPONENT) {
      throw new UnitError(`Decimal exponent out of range in "${text}"`, 'RANGE');
    }
    const digits = (intPart + fracPart).replace(/^0+(?=\d)/, '') || '0';
    const scale = exp - fracPart.length;
    const magnitude = BigInt(digits);
    if (scale >= 0) return new Rational(sign * magnitude * pow10(scale), 1n);
    return new Rational(sign * magnitude, pow10(-scale));
  }

  static parse(value) { return Rational.from(value); }

  clone() { return this; }

  isZero() { return this.n === 0n; }
  isOne() { return this.n === 1n && this.d === 1n; }
  isInteger() { return this.d === 1n; }
  isNegative() { return this.n < 0n; }
  isPositive() { return this.n > 0n; }
  sign() { return this.n < 0n ? -1 : this.n > 0n ? 1 : 0; }

  add(other) {
    const b = Rational.from(other);
    if (this.d === b.d) return new Rational(this.n + b.n, this.d);
    return new Rational(this.n * b.d + b.n * this.d, this.d * b.d);
  }
  sub(other) {
    const b = Rational.from(other);
    if (this.d === b.d) return new Rational(this.n - b.n, this.d);
    return new Rational(this.n * b.d - b.n * this.d, this.d * b.d);
  }
  mul(other) {
    const b = Rational.from(other);
    if (this.n === 0n || b.n === 0n) return Rational.ZERO;
    // Cross-cancel before multiplying keeps intermediates small.
    const g1 = bigGcd(this.n, b.d);
    const g2 = bigGcd(b.n, this.d);
    return new Rational((this.n / g1) * (b.n / g2), (this.d / g2) * (b.d / g1));
  }
  div(other) {
    const b = Rational.from(other);
    if (b.n === 0n) throw new UnitError('Division by zero', 'DIV_ZERO');
    if (this.n === 0n) return Rational.ZERO;
    const g1 = bigGcd(this.n, b.n);
    const g2 = bigGcd(b.d, this.d);
    return new Rational((this.n / g1) * (b.d / g2), (this.d / g2) * (b.n / g1));
  }
  inv() {
    if (this.n === 0n) throw new UnitError('Division by zero', 'DIV_ZERO');
    return new Rational(this.d, this.n);
  }
  neg() { return new Rational(-this.n, this.d); }
  abs() { return this.n < 0n ? new Rational(-this.n, this.d) : this; }

  pow(exponent) {
    let k;
    if (typeof exponent === 'bigint') k = exponent;
    else if (typeof exponent === 'number') {
      if (!Number.isInteger(exponent)) throw new UnitError('Rational.pow expects an integer exponent', 'DOMAIN');
      k = BigInt(exponent);
    } else if (typeof exponent === 'string') {
      const r = Rational.fromString(exponent);
      if (r.d !== 1n) throw new UnitError('Rational.pow expects an integer exponent', 'DOMAIN');
      k = r.n;
    } else if (exponent instanceof Rational) {
      if (exponent.d !== 1n) throw new UnitError('Rational.pow expects an integer exponent', 'DOMAIN');
      k = exponent.n;
    } else {
      throw new UnitError('Rational.pow expects an integer exponent', 'DOMAIN');
    }
    if (k === 0n) return Rational.ONE;
    if (k < 0n) return this.inv().pow(-k);
    if (k > 100000n) throw new UnitError('Exponent too large', 'RANGE');
    let result = Rational.ONE;
    let base = this;
    let e = k;
    while (e > 0n) {
      if (e & 1n) result = result.mul(base);
      e >>= 1n;
      if (e > 0n) base = base.mul(base);
    }
    return result;
  }

  /** Exact square root as a Rational, or null when the root is irrational. */
  sqrtExact() {
    if (this.n < 0n) return null;
    const a = bigIntSqrtFloor(this.n);
    if (a * a !== this.n) return null;
    const b = bigIntSqrtFloor(this.d);
    if (b * b !== this.d) return null;
    return new Rational(a, b);
  }

  /** Exact n-th root as a Rational, or null when no exact root exists. */
  nthRootExact(index) {
    const n = typeof index === 'bigint' ? index : BigInt(index);
    if (n <= 0n) throw new UnitError('Root index must be positive', 'DOMAIN');
    if (n === 1n) return this;
    if (this.n < 0n && n % 2n === 0n) return null;
    const negative = this.n < 0n;
    const a = bigAbs(this.n);
    const ra = bigIntNthRootFloor(a, n);
    if (ra ** n !== a) return null;
    const rb = bigIntNthRootFloor(this.d, n);
    if (rb ** n !== this.d) return null;
    const r = new Rational(ra, rb);
    return negative ? r.neg() : r;
  }

  /** Comparison with another rational: -1, 0 or 1. */
  compare(other) {
    const b = Rational.from(other);
    const left = this.n * b.d;
    const right = b.n * this.d;
    return left < right ? -1 : left > right ? 1 : 0;
  }
  equals(other) { return this.compare(other) === 0; }

  floor() {
    let q = this.n / this.d;
    if (this.n < 0n && this.n % this.d !== 0n) q -= 1n;
    return q;
  }
  ceil() {
    let q = this.n / this.d;
    if (this.n > 0n && this.n % this.d !== 0n) q += 1n;
    return q;
  }
  round(mode = 'half-up') { return roundQuotientSigned(this.n, this.d, mode); }
  trunc() { return this.n / this.d; }

  mod(other) {
    const b = Rational.from(other);
    if (b.n === 0n) throw new UnitError('Modulo by zero', 'DIV_ZERO');
    const q = this.div(b).floor();
    return this.sub(b.mul(q));
  }

  /** True when the reduced denominator only has factors 2 and 5. */
  isTerminatingDecimal() {
    let d = this.d;
    while (d % 2n === 0n) d /= 2n;
    while (d % 5n === 0n) d /= 5n;
    return d === 1n;
  }

  /** Exact decimal string when the expansion terminates, otherwise null. */
  toExactDecimalString() {
    if (!this.isTerminatingDecimal()) return null;
    if (this.d === 1n) return this.n.toString();
    let d = this.d;
    let twos = 0, fives = 0;
    while (d % 2n === 0n) { d /= 2n; twos++; }
    while (d % 5n === 0n) { d /= 5n; fives++; }
    const places = Math.max(twos, fives);
    const scaled = this.n * pow10(places) / this.d;
    const sign = scaled < 0n ? '-' : '';
    let digits = bigAbs(scaled).toString().padStart(places + 1, '0');
    const whole = digits.slice(0, digits.length - places);
    const frac = digits.slice(digits.length - places);
    return `${sign}${whole}.${frac}`.replace(/\.0+$/, '').replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
  }

  /**
   * Format as a decimal string.
   * Options: sigfigs (default 12), format ('normal'|'scientific'|'engineering'|'auto'),
   * rounding ('half-up'|'half-even'|'truncate'|'floor'|'ceiling'), notation
   * ('e'|'E'|'×10^'), exponentSign (default true), scientificBelow, scientificAbove.
   */
  toDecimal(options = {}) {
    const sigfigs = options.sigfigs ?? options.digits ?? 12;
    if (!Number.isInteger(sigfigs) || sigfigs < 1 || sigfigs > 10000) {
      throw new UnitError(`Invalid number of significant digits: ${sigfigs}`, 'FORMAT_OPTIONS');
    }
    const rounding = options.rounding ?? 'half-up';
    if (!ROUNDING_MODES.includes(rounding)) {
      throw new UnitError(`Unknown rounding mode: ${rounding}`, 'ROUNDING_MODE');
    }
    let format = options.format ?? 'normal';
    if (!NUMBER_FORMATS.includes(format)) {
      throw new UnitError(`Unknown number format: ${format}`, 'NUMBER_FORMAT');
    }
    const notation = options.notation ?? 'e';
    if (!['e', 'E', '×10^'].includes(notation)) {
      throw new UnitError(`Unknown exponent notation: ${notation}`, 'FORMAT_OPTIONS');
    }
    if (this.n === 0n) return '0';

    const a = bigAbs(this.n);
    const b = this.d;
    // Locate the decimal exponent e such that 10^e <= a/b < 10^(e+1).
    let e = a.toString().length - b.toString().length;
    const compareWithPower10 = (exp) => {
      if (exp >= 0) {
        const rhs = b * pow10(exp);
        return a < rhs ? -1 : a > rhs ? 1 : 0;
      }
      const lhs = a * pow10(-exp);
      return lhs < b ? -1 : lhs > b ? 1 : 0;
    };
    while (compareWithPower10(e) < 0) e--;
    while (compareWithPower10(e + 1) >= 0) e++;

    if (format === 'auto') {
      const low = options.scientificBelow ?? -9;
      const high = options.scientificAbove ?? 15;
      format = (e < low || e >= high) ? 'scientific' : 'normal';
    }

    const step = e - sigfigs + 1;
    let num = this.n;
    let den = this.d;
    if (step >= 0) den *= pow10(step);
    else num *= pow10(-step);
    const qSigned = roundQuotientSigned(num, den, rounding);
    if (qSigned === 0n) return '0';
    const negative = qSigned < 0n;
    const qAbs = negative ? -qSigned : qSigned;
    const sign = negative ? '-' : '';
    const digits = qAbs.toString();

    const scientificExponent = step + digits.length - 1;
    const renderExponent = (exp) => {
      const signChar = exp < 0 ? '-' : (options.exponentSign === false ? '' : '+');
      return `${signChar}${Math.abs(exp)}`;
    };
    const renderPower = (exp) => {
      if (notation === '×10^') {
        return options.unicodeExponent === false
          ? `×10^${exp < 0 ? '-' : ''}${Math.abs(exp)}`
          : `×10${superscriptInteger(exp)}`;
      }
      const sep = notation === 'E' ? 'E' : 'e';
      return `${sep}${renderExponent(exp)}`;
    };

    if (format === 'scientific') {
      const first = digits[0];
      const rest = digits.slice(1).replace(/0+$/, '');
      return `${sign}${rest ? `${first}.${rest}` : first}${renderPower(scientificExponent)}`;
    }

    if (format === 'engineering') {
      const E = Math.floor(e / 3) * 3;
      const shift = step - E;
      let mantissa;
      if (shift >= 0) {
        mantissa = digits + '0'.repeat(shift);
      } else {
        const point = digits.length + shift;
        if (point > 0) mantissa = `${digits.slice(0, point)}.${digits.slice(point)}`;
        else mantissa = `0.${'0'.repeat(-point)}${digits}`;
        mantissa = trimFraction(mantissa);
      }
      return `${sign}${mantissa}${renderPower(E)}`;
    }

    // Normal notation.
    let out;
    if (step >= 0) {
      out = digits + '0'.repeat(step);
    } else {
      const point = digits.length + step;
      if (point > 0) out = `${digits.slice(0, point)}.${digits.slice(point)}`;
      else out = `0.${'0'.repeat(-point)}${digits}`;
      out = trimFraction(out);
    }
    return sign + out;
  }

  toString(options) {
    if (options && Object.keys(options).length) return this.toDecimal(options);
    return this.d === 1n ? this.n.toString() : `${this.n}/${this.d}`;
  }

  toJSON() { return this.toString(); }
  toNumber() {
    if (this.n === 0n) return 0;
    const s = this.toDecimal({ sigfigs: 17, format: 'scientific', notation: 'e' });
    return Number(s);
  }

  /** Approximate a rational power, returning { value, exact }. */
  static power(base, exponent) {
    const r = Rational.from(base);
    const exp = exponent instanceof Rational ? exponent : Rational.from(exponent);
    if (exp.d === 1n) return { value: r.pow(exp.n), exact: true };
    const root = r.nthRootExact(exp.d);
    if (root !== null) return { value: root.pow(exp.n), exact: true };
    // Approximate root with 40 decimal digits, then raise to the numerator.
    const decimals = 40;
    let negative = r.n < 0n;
    if (negative && exp.d % 2n === 0n) {
      throw new UnitError('Even root of a negative number is not real', 'DOMAIN');
    }
    const a = bigAbs(r.n);
    const scaled = a * pow10(decimals * Number(exp.d)) / r.d;
    const rootInt = bigIntNthRootFloor(scaled, exp.d);
    let approx = new Rational(negative ? -rootInt : rootInt, pow10(decimals));
    approx = approx.pow(exp.n);
    return { value: approx, exact: false };
  }
}

Rational.ZERO = new Rational(0n);
Rational.ONE = new Rational(1n);

// ---------------------------------------------------------------------------
// Number formatting helpers
// ---------------------------------------------------------------------------

/**
 * Format a number (number, bigint, decimal string, fraction string or Rational).
 * Options are those of Rational#toDecimal plus fraction/mixed.
 */
export function formatNumber(value, options = {}) {
  const r = Rational.from(value);
  if (options.fraction || options.mixed) {
    if (r.d === 1n) return r.n.toString();
    if (options.mixed) {
      const negative = r.n < 0n;
      const a = bigAbs(r.n);
      const whole = a / r.d;
      const rem = a % r.d;
      if (whole === 0n) return `${negative ? '-' : ''}${rem}/${r.d}`;
      return `${negative ? '-' : ''}${whole} ${rem}/${r.d}`;
    }
    return r.toString();
  }
  return r.toDecimal(options);
}

export function formatRational(value, options = {}) {
  return formatNumber(value, { ...options, fraction: true });
}

// ---------------------------------------------------------------------------
// Dimensions
// ---------------------------------------------------------------------------

export const DIMS_NAMES = Object.freeze({
  L: 'length',
  M: 'mass',
  T: 'time',
  I: 'electric current',
  Θ: 'temperature',
  N: 'amount',
  J: 'luminous intensity',
  B: 'information',
  A: 'angle',
});

// Base unit symbol for each dimension, used when reducing to SI base units.
const BASE_SYMBOLS = Object.freeze({
  L: 'm', M: 'kg', T: 's', I: 'A', Θ: 'K', N: 'mol', J: 'cd', B: 'bit', A: 'rad',
});

function dimsToMap(dims) {
  const map = new Map();
  if (!dims) return map;
  for (const [key, value] of Object.entries(dims)) {
    const r = Rational.from(value);
    if (r.n !== 0n) map.set(key, r);
  }
  return map;
}

function dimsFromMap(map) {
  const out = {};
  for (const key of [...map.keys()].sort()) {
    const r = map.get(key);
    if (r.n !== 0n) out[key] = r.d === 1n ? Number(r.n) : `${r.n}/${r.d}`;
  }
  return out;
}

function normalizeDims(dims) {
  return dimsFromMap(dimsToMap(dims));
}

function dimsAddMaps(a, b, sign = 1) {
  const out = new Map(a);
  for (const [key, value] of b) {
    const next = (out.get(key) ?? Rational.ZERO).add(sign === 1 ? value : value.neg());
    if (next.n === 0n) out.delete(key); else out.set(key, next);
  }
  return out;
}

function dimsScaleMap(map, factor) {
  const out = new Map();
  for (const [key, value] of map) {
    const next = value.mul(factor);
    if (next.n !== 0n) out.set(key, next);
  }
  return out;
}

function dimsKey(dims) {
  const entries = Object.entries(normalizeDims(dims));
  return entries.map(([k, v]) => `${k}:${v}`).join('|');
}

function dimsEqual(a, b) {
  return dimsKey(a) === dimsKey(b);
}

/** Human-readable dimension label such as "length · time^-1". */
export function dimensionLabel(dims) {
  const normalized = normalizeDims(dims);
  const keys = Object.keys(normalized).sort();
  if (!keys.length) return 'dimensionless';
  return keys.map(key => {
    const exp = normalized[key];
    return `${DIMS_NAMES[key] ?? key}${exp === 1 ? '' : `^${exp}`}`;
  }).join(' · ');
}

function formatExponent(exp, unicode) {
  if (exp.d === 1n) {
    if (exp.n === 1n) return '';
    if (unicode) return superscriptInteger(exp.n.toString());
    return `^${exp.n}`;
  }
  return `^(${exp.n}/${exp.d})`;
}

// ---------------------------------------------------------------------------
// Units
// ---------------------------------------------------------------------------

const PI_DIGITS = '3.141592653589793238462643383279502884197169399375105820974944';
const PI_RATIONAL = Rational.from(PI_DIGITS);
const DEGREE_FACTOR = PI_RATIONAL.div(180);

export class Unit {
  constructor({
    parts = {},
    factor = Rational.ONE,
    offset = Rational.ZERO,
    dims = {},
    kind = 'linear',
    exactFactor = true,
    symbol = undefined,
    name = undefined,
    id = undefined,
    prefixable = false,
    shortSymbol = undefined,
  } = {}) {
    const normalizedParts = {};
    for (const [key, value] of Object.entries(parts)) {
      const r = Rational.from(value);
      if (r.n !== 0n) normalizedParts[key] = r;
    }
    this.parts = Object.freeze(normalizedParts);
    this.factor = Rational.from(factor);
    this.offset = Rational.from(offset);
    this.dims = normalizeDims(dims);
    this.kind = kind;
    this.exactFactor = exactFactor;
    this.symbol = symbol;
    this.name = name;
    this.id = id;
    this.prefixable = prefixable;
    this.shortSymbol = shortSymbol;
    Object.freeze(this);
  }

  static dimensionless() { return DIMENSIONLESS; }

  get dimsKey() { return dimsKey(this.dims); }
  isDimensionless() { return Object.keys(this.dims).length === 0; }
  isTemperatureScale() { return this.kind === 'temp'; }
  isAffine() { return this.kind === 'temp' && this.offset.n !== 0n; }
  compatible(other) { return dimsEqual(this.dims, other.dims); }

  equals(other) {
    return this.kind === other.kind
      && this.factor.equals(other.factor)
      && this.offset.equals(other.offset)
      && dimsEqual(this.dims, other.dims)
      && formatUnit(this, { unicode: false }) === formatUnit(other, { unicode: false });
  }

  pow(exponent) { return powerUnit(this, Rational.from(exponent)); }
  root(index) { return powerUnit(this, new Rational(1n, BigInt(index))); }
  mul(other) { return multiplyUnits(this, other); }
  div(other) { return divideUnits(this, other); }
  format(options) { return formatUnit(this, options); }
  toString(options) { return formatUnit(this, options); }
  toJSON() {
    return {
      unit: formatUnit(this, { unicode: false }),
      dims: this.dims,
      factor: this.factor.toString(),
      offset: this.offset.toString(),
      kind: this.kind,
    };
  }
}

const DIMENSIONLESS = new Unit({ parts: {}, factor: Rational.ONE, dims: {}, kind: 'linear', exactFactor: true });

/** Format a unit with unicode superscripts (default) or ASCII exponents. */
export function formatUnit(unit, options = {}) {
  const u = unit instanceof Unit ? unit : parseUnit(unit);
  const unicode = options.unicode !== false && options.ascii !== true;
  const entries = Object.entries(u.parts).map(([symbol, exp]) => [symbol, Rational.from(exp)]);
  if (!entries.length) return '';
  const numerator = [];
  const denominator = [];
  for (const [symbol, exp] of entries) {
    if (exp.n > 0n) numerator.push(`${symbol}${formatExponent(exp, unicode)}`);
    else if (exp.n < 0n) denominator.push(`${symbol}${formatExponent(exp.neg(), unicode)}`);
  }
  const join = unicode ? '·' : '*';
  if (!denominator.length) return numerator.join(join);
  const top = numerator.length ? numerator.join(join) : '1';
  const bottom = denominator.length > 1 ? `(${denominator.join(join)})` : denominator[0];
  return `${top}/${bottom}`;
}

function unitPartsMap(unit) {
  const map = new Map();
  for (const [key, value] of Object.entries(unit.parts)) map.set(key, Rational.from(value));
  return map;
}

function mergePartsMaps(a, b, sign = 1) {
  const out = new Map(a);
  for (const [key, value] of b) {
    const next = (out.get(key) ?? Rational.ZERO).add(sign === 1 ? value : value.neg());
    if (next.n === 0n) out.delete(key); else out.set(key, next);
  }
  return out;
}

function assertComposable(unit, operation) {
  if (unit.kind === 'temp' && unit.offset.n !== 0n) {
    throw new UnitError(
      `Temperature unit "${formatUnit(unit)}" has an offset and cannot be used in ${operation}; convert it to K or use a temperature difference (Δ°C or Δ°F)`,
      'AFFINE_TEMPERATURE',
    );
  }
}

function makeCompositeUnit(partsMap, factor, dimsMap, exactFactor, kind = 'linear') {
  const parts = {};
  for (const [key, value] of partsMap) parts[key] = value;
  return new Unit({
    parts,
    factor,
    offset: Rational.ZERO,
    dims: dimsFromMap(dimsMap),
    kind,
    exactFactor,
  });
}

function multiplyUnits(a, b) {
  assertComposable(a, 'a product');
  assertComposable(b, 'a product');
  const dimsMap = dimsAddMaps(dimsToMap(a.dims), dimsToMap(b.dims));
  const partsMap = mergePartsMaps(unitPartsMap(a), unitPartsMap(b));
  return makeCompositeUnit(partsMap, a.factor.mul(b.factor), dimsMap, a.exactFactor && b.exactFactor);
}

function divideUnits(a, b) {
  assertComposable(a, 'a quotient');
  assertComposable(b, 'a quotient');
  const dimsMap = dimsAddMaps(dimsToMap(a.dims), dimsToMap(b.dims), -1);
  const partsMap = mergePartsMaps(unitPartsMap(a), unitPartsMap(b), -1);
  return makeCompositeUnit(partsMap, a.factor.div(b.factor), dimsMap, a.exactFactor && b.exactFactor);
}

function powerUnit(unit, exponent) {
  const exp = Rational.from(exponent);
  if (exp.isOne()) return unit;
  if (exp.isZero()) return DIMENSIONLESS;
  assertComposable(unit, 'a power');
  const result = Rational.power(unit.factor, exp);
  const dimsMap = dimsScaleMap(dimsToMap(unit.dims), exp);
  const partsMap = new Map();
  for (const [key, value] of unitPartsMap(unit)) {
    const next = value.mul(exp);
    if (next.n !== 0n) partsMap.set(key, next);
  }
  return new CompositePowerUnit(partsMap, result.value, dimsMap, unit.exactFactor && result.exact);
}

// powerUnit returns a Unit; the helper class avoids re-wrapping after Rational.power.
class CompositePowerUnit extends Unit {
  constructor(partsMap, factor, dimsMap, exactFactor) {
    const parts = {};
    for (const [key, value] of partsMap) parts[key] = value;
    super({ parts, factor, offset: Rational.ZERO, dims: dimsFromMap(dimsMap), kind: 'linear', exactFactor });
  }
}

// ---------------------------------------------------------------------------
// Unit registry
// ---------------------------------------------------------------------------

export const UNITS = new Map();
const PREFIXED_CACHE = new Map();
const UNIT_DEFINITIONS = [];

function defineUnit(symbol, aliases, factorSpec, dimsSpec, options = {}) {
  const factor = Rational.from(factorSpec);
  const offset = Rational.from(options.offset ?? 0);
  const kind = options.kind ?? (offset.n === 0n ? 'linear' : 'temp');
  const unit = new Unit({
    parts: { [symbol]: 1 },
    factor,
    offset,
    dims: dimsSpec,
    kind,
    exactFactor: options.exactFactor ?? true,
    symbol,
    name: options.name ?? symbol,
    id: options.id ?? symbol,
    prefixable: options.prefixable ?? false,
    shortSymbol: options.shortSymbol,
  });
  const allAliases = [symbol, ...(aliases ?? [])];
  for (const alias of allAliases) {
    if (alias === undefined || alias === null || alias === '') continue;
    UNITS.set(alias, unit);
  }
  UNIT_DEFINITIONS.push({ unit, aliases: allAliases, symbol, options });
  return unit;
}

function defineDimensionlessAliases(unit, aliases) {
  for (const alias of aliases) UNITS.set(alias, unit);
}

defineDimensionlessAliases(DIMENSIONLESS, ['1', 'one', 'ratio']);

// Ratios and dimensionless counts
defineUnit('%', ['percent', 'pct'], '0.01', {});
defineUnit('‰', ['permille'], '0.001', {});
defineUnit('ppm', [], '1e-6', {});
defineUnit('ppb', [], '1e-9', {});
defineUnit('sr', ['steradian', 'steradians'], 1, {});

// Length
defineUnit('m', ['meter', 'meters', 'metre', 'metres'], 1, { L: 1 }, { name: 'meter', prefixable: true });
defineUnit('in', ['inch', 'inches', '"'], '0.0254', { L: 1 }, { name: 'inch' });
defineUnit('ft', ['foot', 'feet', "'"], '0.3048', { L: 1 }, { name: 'foot' });
defineUnit('yd', ['yard', 'yards'], '0.9144', { L: 1 }, { name: 'yard' });
defineUnit('mi', ['mile', 'miles'], '1609.344', { L: 1 }, { name: 'mile' });
defineUnit('nmi', ['nauticalmile', 'nautical mile', 'nautical miles'], 1852, { L: 1 }, { name: 'nautical mile' });
defineUnit('Å', ['angstrom', 'angstroms', 'A_ang'], '1e-10', { L: 1 }, { name: 'angstrom' });
defineUnit('au', ['astronomicalunit', 'astronomical unit', 'astronomical units', 'AU'], '149597870700', { L: 1 }, { name: 'astronomical unit' });
defineUnit('ly', ['lightyear', 'light year', 'light years'], '9460730472580800', { L: 1 }, { name: 'light year' });
defineUnit('pc', ['parsec', 'parsecs'], '3.0856775814913673e16', { L: 1 }, { name: 'parsec' });
defineUnit('fm', ['fermi', 'fermis'], '1e-15', { L: 1 }, { name: 'fermi' });
defineUnit('mil', ['mils', 'thou'], '2.54e-5', { L: 1 }, { name: 'mil' });

// Mass (SI base kilogram)
defineUnit('kg', ['kilogram', 'kilograms'], 1, { M: 1 }, { name: 'kilogram' });
defineUnit('g', ['gram', 'grams'], '1e-3', { M: 1 }, { name: 'gram', prefixable: true });
defineUnit('lb', ['lbs', 'pound', 'pounds'], '0.45359237', { M: 1 }, { name: 'pound' });
defineUnit('oz', ['ounce', 'ounces'], '0.028349523125', { M: 1 }, { name: 'ounce' });
defineUnit('st', ['stone', 'stones'], '6.35029318', { M: 1 }, { name: 'stone' });
defineUnit('t', ['tonne', 'tonnes', 'metric ton', 'metric tons'], 1000, { M: 1 }, { name: 'tonne' });
defineUnit('ton', ['short ton', 'short tons'], '907.18474', { M: 1 }, { name: 'short ton' });
defineUnit('longton', ['long ton', 'long tons'], '1016.0469088', { M: 1 }, { name: 'long ton' });
defineUnit('ct', ['carat', 'carats'], '0.0002', { M: 1 }, { name: 'carat' });
defineUnit('u', ['amu', 'dalton', 'daltons', 'Da', 'atomic mass unit', 'atomic mass units'], '1.66053906892e-27', { M: 1 }, { name: 'atomic mass unit' });
defineUnit('slug', ['slugs'], '14.593902937206364', { M: 1 }, { name: 'slug' });
defineUnit('gr', ['grain', 'grains'], '6.479891e-5', { M: 1 }, { name: 'grain' });

// Time
defineUnit('s', ['sec', 'second', 'seconds'], 1, { T: 1 }, { name: 'second', prefixable: true });
defineUnit('min', ['minute', 'minutes'], 60, { T: 1 }, { name: 'minute' });
defineUnit('h', ['hr', 'hour', 'hours'], 3600, { T: 1 }, { name: 'hour' });
defineUnit('d', ['day', 'days'], 86400, { T: 1 }, { name: 'day' });
defineUnit('week', ['weeks', 'wk'], 604800, { T: 1 }, { name: 'week' });
defineUnit('year', ['years', 'yr'], 31557600, { T: 1 }, { name: 'Julian year' });
defineUnit('month', ['months', 'mo'], 2629800, { T: 1 }, { name: 'month (1/12 Julian year)' });

// Electric current, charge, potential, resistance, capacitance, inductance, magnetism
defineUnit('A', ['amp', 'amps', 'ampere', 'amperes'], 1, { I: 1 }, { name: 'ampere', prefixable: true });
defineUnit('C', ['coulomb', 'coulombs'], 1, { I: 1, T: 1 }, { name: 'coulomb', prefixable: true });
defineUnit('Ah', ['amp hour', 'amp-hour', 'amp hours'], 3600, { I: 1, T: 1 }, { name: 'ampere hour', prefixable: true });
defineUnit('mAh', [], 3.6, { I: 1, T: 1 }, { name: 'milliampere hour' });
defineUnit('V', ['volt', 'volts'], 1, { M: 1, L: 2, T: -3, I: -1 }, { name: 'volt', prefixable: true });
defineUnit('Ω', ['ohm', 'ohms', 'Ohm', 'Ohms'], 1, { M: 1, L: 2, T: -3, I: -2 }, { name: 'ohm', prefixable: true });
defineUnit('S', ['siemens'], 1, { M: -1, L: -2, T: 3, I: 2 }, { name: 'siemens', prefixable: true });
defineUnit('F', ['farad', 'farads'], 1, { M: -1, L: -2, T: 4, I: 2 }, { name: 'farad', prefixable: true });
defineUnit('H', ['henry', 'henries'], 1, { M: 1, L: 2, T: -2, I: -2 }, { name: 'henry', prefixable: true });
defineUnit('Wb', ['weber', 'webers'], 1, { M: 1, L: 2, T: -2, I: -1 }, { name: 'weber', prefixable: true });
defineUnit('T', ['tesla', 'teslas'], 1, { M: 1, T: -2, I: -1 }, { name: 'tesla', prefixable: true });
defineUnit('G', ['gauss'], '1e-4', { M: 1, T: -2, I: -1 }, { name: 'gauss' });

// Temperature scales and differences
defineUnit('K', ['kelvin', 'kelvins'], 1, { Θ: 1 }, { name: 'kelvin', kind: 'temp', prefixable: true });
defineUnit('°C', ['℃', 'celsius', 'degree celsius', 'degrees celsius', 'degC', 'Celsius'], 1, { Θ: 1 }, { name: 'degree Celsius', kind: 'temp', offset: [5463, 20] });
defineUnit('°F', ['℉', 'fahrenheit', 'degree fahrenheit', 'degrees fahrenheit', 'degF', 'Fahrenheit'], [5, 9], { Θ: 1 }, { name: 'degree Fahrenheit', kind: 'temp', offset: [45967, 180] });
defineUnit('°R', ['R', 'rankine', 'degree rankine', 'degrees rankine', 'degR', 'Rankine'], [5, 9], { Θ: 1 }, { name: 'degree Rankine', kind: 'temp' });
defineUnit('Δ°C', ['delta°C', 'deltaC', 'ΔC', 'degC_delta'], 1, { Θ: 1 }, { name: 'degree Celsius difference', kind: 'tempDiff' });
defineUnit('Δ°F', ['delta°F', 'deltaF', 'ΔF', 'degF_delta'], [5, 9], { Θ: 1 }, { name: 'degree Fahrenheit difference', kind: 'tempDiff' });
defineUnit('ΔK', ['deltaK', 'K_delta'], 1, { Θ: 1 }, { name: 'kelvin difference', kind: 'tempDiff' });

// Amount, luminous intensity, angle, information
defineUnit('mol', ['mole', 'moles'], 1, { N: 1 }, { name: 'mole', prefixable: true });
defineUnit('kmol', [], 1000, { N: 1 }, { name: 'kilomole' });
defineUnit('cd', ['candela', 'candelas'], 1, { J: 1 }, { name: 'candela', prefixable: true });
defineUnit('rad', ['radian', 'radians'], 1, { A: 1 }, { name: 'radian', prefixable: true });
defineUnit('°', ['deg', 'degree', 'degrees'], DEGREE_FACTOR, { A: 1 }, { name: 'degree', exactFactor: false });
defineUnit('arcmin', ['arcminute', 'arcminutes', '′'], PI_RATIONAL.div(10800), { A: 1 }, { name: 'arcminute', exactFactor: false });
defineUnit('arcsec', ['arcsecond', 'arcseconds', '″'], PI_RATIONAL.div(648000), { A: 1 }, { name: 'arcsecond', exactFactor: false });
defineUnit('rev', ['revolution', 'revolutions', 'turn', 'turns'], PI_RATIONAL.mul(2), { A: 1 }, { name: 'revolution', exactFactor: false });
defineUnit('grad', ['gradian', 'gradians', 'gon'], PI_RATIONAL.div(200), { A: 1 }, { name: 'gradian', exactFactor: false });
defineUnit('bit', ['bits', 'b'], 1, { B: 1 }, { name: 'bit', prefixable: true, shortSymbol: 'b' });
defineUnit('byte', ['bytes', 'B'], 8, { B: 1 }, { name: 'byte', prefixable: true, shortSymbol: 'B' });
defineUnit('kB', ['KB', 'kilobyte', 'kilobytes'], 8000, { B: 1 }, { name: 'kilobyte' });
defineUnit('MB', ['megabyte', 'megabytes'], 8e6, { B: 1 }, { name: 'megabyte' });
defineUnit('GB', ['gigabyte', 'gigabytes'], 8e9, { B: 1 }, { name: 'gigabyte' });
defineUnit('TB', ['terabyte', 'terabytes'], 8e12, { B: 1 }, { name: 'terabyte' });
defineUnit('KiB', ['kibibyte', 'kibibytes'], 8 * 1024, { B: 1 }, { name: 'kibibyte' });
defineUnit('MiB', ['mebibyte', 'mebibytes'], 8 * 1024 ** 2, { B: 1 }, { name: 'mebibyte' });
defineUnit('GiB', ['gibibyte', 'gibibytes'], 8 * 1024 ** 3, { B: 1 }, { name: 'gibibyte' });
defineUnit('TiB', ['tebibyte', 'tebibytes'], 8 * 1024 ** 4, { B: 1 }, { name: 'tebibyte' });

// Area and volume
defineUnit('ha', ['hectare', 'hectares'], 1e4, { L: 2 }, { name: 'hectare' });
defineUnit('acre', ['acres'], '4046.8564224', { L: 2 }, { name: 'acre' });
defineUnit('sqm', ['sq m'], 1, { L: 2 }, { name: 'square meter' });
defineUnit('sqft', [], '0.09290304', { L: 2 }, { name: 'square foot' });
defineUnit('sqin', [], '0.00064516', { L: 2 }, { name: 'square inch' });
defineUnit('sqmi', [], '2589988.110336', { L: 2 }, { name: 'square mile' });
defineUnit('L', ['l', 'liter', 'liters', 'litre', 'litres'], '1e-3', { L: 3 }, { name: 'liter', prefixable: true });
defineUnit('cbm', [], 1, { L: 3 }, { name: 'cubic meter' });
defineUnit('cc', [], '1e-6', { L: 3 }, { name: 'cubic centimeter' });
defineUnit('cuft', ['ft3', 'cu ft'], '0.028316846592', { L: 3 }, { name: 'cubic foot' });
defineUnit('cuin', ['in3', 'cu in'], '1.6387064e-5', { L: 3 }, { name: 'cubic inch' });
defineUnit('gal', ['gallon', 'gallons', 'US gallon', 'US gallons', 'usgal'], '0.003785411784', { L: 3 }, { name: 'US gallon' });
defineUnit('qt', ['quart', 'quarts'], '0.000946352946', { L: 3 }, { name: 'US quart' });
defineUnit('pt', ['pint', 'pints'], '0.000473176473', { L: 3 }, { name: 'US pint' });
defineUnit('cup', ['cups'], '0.0002365882365', { L: 3 }, { name: 'US cup' });
defineUnit('floz', ['fl oz', 'fl. oz.', 'fluid ounce', 'fluid ounces'], '2.95735295625e-5', { L: 3 }, { name: 'US fluid ounce' });
defineUnit('tbsp', ['tablespoon', 'tablespoons'], '1.478676478125e-5', { L: 3 }, { name: 'tablespoon' });
defineUnit('tsp', ['teaspoon', 'teaspoons'], '4.92892159375e-6', { L: 3 }, { name: 'teaspoon' });
defineUnit('impgal', ['imperial gallon', 'imperial gallons'], '0.00454609', { L: 3 }, { name: 'imperial gallon' });

// Force, energy, power, pressure, frequency
defineUnit('N', ['newton', 'newtons'], 1, { M: 1, L: 1, T: -2 }, { name: 'newton', prefixable: true });
defineUnit('J', ['joule', 'joules'], 1, { M: 1, L: 2, T: -2 }, { name: 'joule', prefixable: true });
defineUnit('erg', ['ergs'], '1e-7', { M: 1, L: 2, T: -2 }, { name: 'erg' });
defineUnit('cal', ['calorie', 'calories'], '4.184', { M: 1, L: 2, T: -2 }, { name: 'calorie', prefixable: true });
defineUnit('kcal', ['Cal', 'kilocalorie', 'kilocalories'], '4184', { M: 1, L: 2, T: -2 }, { name: 'kilocalorie' });
defineUnit('eV', ['electronvolt', 'electronvolts'], '1.602176634e-19', { M: 1, L: 2, T: -2 }, { name: 'electronvolt', prefixable: true });
defineUnit('Wh', ['watt hour', 'watt-hour', 'watt hours'], 3600, { M: 1, L: 2, T: -2 }, { name: 'watt hour', prefixable: true });
defineUnit('BTU', ['btu'], '1055.05585262', { M: 1, L: 2, T: -2 }, { name: 'British thermal unit' });
defineUnit('W', ['watt', 'watts'], 1, { M: 1, L: 2, T: -3 }, { name: 'watt', prefixable: true });
defineUnit('hp', ['horsepower'], '745.6998715822702', { M: 1, L: 2, T: -3 }, { name: 'horsepower' });
defineUnit('Pa', ['pascal', 'pascals'], 1, { M: 1, L: -1, T: -2 }, { name: 'pascal', prefixable: true });
defineUnit('bar', ['bars'], 1e5, { M: 1, L: -1, T: -2 }, { name: 'bar', prefixable: true });
defineUnit('atm', ['atmosphere', 'atmospheres'], 101325, { M: 1, L: -1, T: -2 }, { name: 'standard atmosphere' });
defineUnit('torr', ['Torr', 'mmHg'], [101325, 760], { M: 1, L: -1, T: -2 }, { name: 'torr' });
defineUnit('psi', [], '6894.757293168', { M: 1, L: -1, T: -2 }, { name: 'pound per square inch' });
defineUnit('dyn', ['dyne', 'dynes'], '1e-5', { M: 1, L: 1, T: -2 }, { name: 'dyne' });
defineUnit('lbf', ['pound-force', 'pound force'], '4.4482216152605', { M: 1, L: 1, T: -2 }, { name: 'pound-force' });
defineUnit('kgf', ['kilogram-force'], '9.80665', { M: 1, L: 1, T: -2 }, { name: 'kilogram-force' });
defineUnit('Hz', ['hertz'], 1, { T: -1 }, { name: 'hertz', prefixable: true });
defineUnit('rpm', ['revolutions per minute'], PI_RATIONAL.mul(2).div(60), { T: -1, A: 1 }, { name: 'revolution per minute', exactFactor: false });

// Speed
defineUnit('mph', ['mi/h', 'miles per hour'], [1609344, 3600000], { L: 1, T: -1 }, { name: 'mile per hour' });
defineUnit('km/h', ['kph', 'kmh', 'kilometers per hour', 'kilometres per hour'], [1000, 3600], { L: 1, T: -1 }, { name: 'kilometer per hour' });
defineUnit('knot', ['knots', 'kn', 'kt'], [1852, 3600], { L: 1, T: -1 }, { name: 'knot' });
defineUnit('fps', ['ft/s'], '0.3048', { L: 1, T: -1 }, { name: 'foot per second' });

// Radiation, photometry, chemistry, viscosity
defineUnit('Bq', ['becquerel', 'becquerels'], 1, { T: -1 }, { name: 'becquerel', prefixable: true });
defineUnit('Gy', ['gray', 'grays'], 1, { L: 2, T: -2 }, { name: 'gray', prefixable: true });
defineUnit('Sv', ['sievert', 'sieverts'], 1, { L: 2, T: -2 }, { name: 'sievert', prefixable: true });
defineUnit('Ci', ['curie', 'curies'], 3.7e10, { T: -1 }, { name: 'curie' });
defineUnit('kat', ['katal', 'katals'], 1, { N: 1, T: -1 }, { name: 'katal', prefixable: true });
defineUnit('lm', ['lumen', 'lumens'], 1, { J: 1 }, { name: 'lumen', prefixable: true });
defineUnit('lx', ['lux'], 1, { J: 1, L: -2 }, { name: 'lux', prefixable: true });
defineUnit('M', ['molar', 'molarity'], 1000, { N: 1, L: -3 }, { name: 'molar', prefixable: true });
defineUnit('P', ['poise'], '0.1', { M: 1, L: -1, T: -1 }, { name: 'poise' });
defineUnit('St', ['stokes'], '1e-4', { L: 2, T: -1 }, { name: 'stokes' });

// ---------------------------------------------------------------------------
// Prefixes
// ---------------------------------------------------------------------------

function prefixFactorFromDecimal(spec) {
  if (typeof spec === 'number' && Number.isInteger(spec)) return new Rational(BigInt(spec), 1n);
  if (typeof spec === 'number') return Rational.from(spec);
  return Rational.from(spec);
}

const PREFIX_DEFS = [
  // symbol, name, factor
  ['Q', 'quetta', '1e30'], ['R', 'ronna', '1e27'], ['Y', 'yotta', '1e24'], ['Z', 'zetta', '1e21'],
  ['E', 'exa', '1e18'], ['P', 'peta', '1e15'], ['T', 'tera', '1e12'], ['G', 'giga', '1e9'],
  ['M', 'mega', '1e6'], ['k', 'kilo', '1e3'], ['h', 'hecto', '1e2'], ['da', 'deca', '1e1'],
  ['d', 'deci', '1e-1'], ['c', 'centi', '1e-2'], ['m', 'milli', '1e-3'],
  ['µ', 'micro', '1e-6'], ['u', null, '1e-6'], ['μ', null, '1e-6'],
  ['n', 'nano', '1e-9'], ['p', 'pico', '1e-12'], ['f', 'femto', '1e-15'], ['a', 'atto', '1e-18'],
  ['z', 'zepto', '1e-21'], ['y', 'yocto', '1e-24'], ['r', 'ronto', '1e-27'], ['q', 'quecto', '1e-30'],
  ['Ki', 'kibi', '1024'], ['Mi', 'mebi', '1048576'], ['Gi', 'gibi', '1073741824'],
  ['Ti', 'tebi', '1099511627776'], ['Pi', 'pebi', '1125899906842624'], ['Ei', 'exbi', '1152921504606846976'],
  ['Zi', 'zebi', '1180591620717411303424'], ['Yi', 'yobi', '1208925819614629174706176'],
];

export const PREFIXES = Object.freeze(PREFIX_DEFS.map(([symbol, name, factor]) => Object.freeze({
  symbol,
  name,
  factor: prefixFactorFromDecimal(factor),
})));

const PREFIX_BY_SYMBOL = [...PREFIXES].sort((a, b) => b.symbol.length - a.symbol.length);
const PREFIX_BY_NAME = [...PREFIXES]
  .filter(p => p.name)
  .sort((a, b) => b.name.length - a.name.length);

function makePrefixedUnit(prefix, base) {
  const cacheKey = `${prefix.symbol}|${base.id}`;
  const cached = PREFIXED_CACHE.get(cacheKey);
  if (cached) return cached;
  const symbol = prefix.symbol + (base.shortSymbol ?? base.symbol);
  const name = prefix.name ? prefix.name + base.name : symbol;
  const unit = new Unit({
    parts: { [symbol]: 1 },
    factor: prefix.factor.mul(base.factor),
    offset: Rational.ZERO,
    dims: base.dims,
    kind: base.kind === 'temp' ? 'temp' : 'linear',
    exactFactor: base.exactFactor,
    symbol,
    name,
    id: cacheKey,
    prefixable: false,
  });
  PREFIXED_CACHE.set(cacheKey, unit);
  return unit;
}

function isWordToken(text) {
  return /^[\p{L}]+$/u.test(text);
}

function lookupDirectOrPlural(token) {
  if (!token) return null;
  const direct = UNITS.get(token);
  if (direct) return direct;
  if (isWordToken(token) && token.length >= 2) {
    const lower = token.toLowerCase();
    const byLower = UNITS.get(lower);
    if (byLower) return byLower;
    if (token.length > 3) {
      const candidates = [];
      if (lower.endsWith('ies')) candidates.push(lower.slice(0, -3) + 'y');
      if (lower.endsWith('es')) candidates.push(lower.slice(0, -2));
      if (lower.endsWith('s')) candidates.push(lower.slice(0, -1));
      for (const candidate of candidates) {
        const unit = UNITS.get(candidate);
        if (unit) return unit;
      }
    }
  }
  return null;
}

/** Resolve a single unit token (symbol, name, plural or prefixed form). */
export function lookupUnit(token) {
  const text = String(token ?? '').trim();
  if (!text) return null;
  const direct = lookupDirectOrPlural(text);
  if (direct) return direct;
  for (const prefix of PREFIX_BY_SYMBOL) {
    if (text.length > prefix.symbol.length && text.startsWith(prefix.symbol)) {
      const base = lookupDirectOrPlural(text.slice(prefix.symbol.length));
      if (base && base.prefixable && base.offset.n === 0n) return makePrefixedUnit(prefix, base);
    }
  }
  const lower = text.toLowerCase();
  for (const prefix of PREFIX_BY_NAME) {
    if (lower.length > prefix.name.length && lower.startsWith(prefix.name)) {
      const base = lookupDirectOrPlural(text.slice(prefix.name.length));
      if (base && base.prefixable && base.offset.n === 0n) return makePrefixedUnit(prefix, base);
    }
  }
  return null;
}

/** List the registered unit definitions in registration order. */
export function listUnits() {
  return UNIT_DEFINITIONS.map(({ aliases, symbol, unit }) => ({
    symbol,
    aliases: aliases.filter(a => a !== symbol),
    name: unit.name,
    dims: unit.dims,
    factor: unit.factor.toString(),
    offset: unit.offset.toString(),
    kind: unit.kind,
    prefixable: unit.prefixable,
  }));
}

// Multi-word aliases are rewritten before tokenization so "nautical mile" or
// "fluid ounce" resolves inside compound expressions as well.
const MULTIWORD_ALIASES = [];
for (const [alias, unit] of UNITS.entries()) {
  if (/\s/.test(alias)) MULTIWORD_ALIASES.push({ phrase: alias, symbol: unit.symbol });
}
MULTIWORD_ALIASES.sort((a, b) => b.phrase.length - a.phrase.length);

function escapeRegExp(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

const SUPERSCRIPT_MAP = { '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9', '⁻': '-', '⁺': '+' };

function normalizeUnitText(text) {
  let s = String(text ?? '');
  s = s.replace(/[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]+/g, run => '^' + run.split('').map(ch => SUPERSCRIPT_MAP[ch] ?? ch).join(''));
  s = s.replace(/[−–—]/g, '-').replace(/[·⋅×∙]/g, '*').replace(/[÷⁄]/g, '/');
  s = s.replace(/([\p{L}])-([\p{L}])/gu, '$1 $2');
  s = s.replace(/\bsquare\s+([\p{L}°µμΩÅ]+)/giu, '$1^2');
  s = s.replace(/\bcubic\s+([\p{L}°µμΩÅ]+)/giu, '$1^3');
  for (const { phrase, symbol } of MULTIWORD_ALIASES) {
    if (!symbol) continue;
    const re = new RegExp(`(?<![\\p{L}])${escapeRegExp(phrase)}(?![\\p{L}])`, 'giu');
    s = s.replace(re, ` ${symbol} `);
  }
  s = s.replace(/\bper\b/gi, '/');
  s = s.replace(/\s+/g, ' ').trim();
  return s;
}

// ---------------------------------------------------------------------------
// Unit expression parser
// ---------------------------------------------------------------------------

const IDENT_CHAR_RE = /^[\p{L}%‰′″"'_°℃℉]+/u;
const NUMBER_TOKEN_RE = /^[+-]?\d+(?:\.\d+)?/;

function tokenizeUnit(text, original) {
  const tokens = [];
  let i = 0;
  while (i < text.length) {
    const ch = text[i];
    if (/\s/.test(ch)) { i++; continue; }
    if ('()*/^'.includes(ch)) {
      tokens.push({ type: 'op', value: ch, start: i, end: i + 1 });
      i++;
      continue;
    }
    const rest = text.slice(i);
    const num = rest.match(NUMBER_TOKEN_RE);
    if (num) {
      tokens.push({ type: 'number', value: num[0], start: i, end: i + num[0].length });
      i += num[0].length;
      continue;
    }
    const ident = rest.match(IDENT_CHAR_RE);
    if (ident) {
      tokens.push({ type: 'ident', value: ident[0], start: i, end: i + ident[0].length });
      i += ident[0].length;
      continue;
    }
    throw new UnitError(
      `Unrecognized unit syntax near "${original.slice(i, i + 12)}" (position ${i})`,
      'UNIT_SYNTAX',
      { position: i, expression: original },
    );
  }
  return tokens;
}

/**
 * Parse a unit expression into a Unit.
 * Accepts symbols and names, prefixes, '^', unicode superscripts, '*', '·',
 * implicit multiplication by space, '/' and "per", parentheses and rational
 * exponents such as m^(1/2).
 */
export function parseUnit(expression) {
  if (expression instanceof Unit) return expression;
  if (expression === undefined || expression === null) return DIMENSIONLESS;
  const original = String(expression);
  const normalized = normalizeUnitText(original);
  if (!normalized) return DIMENSIONLESS;
  const direct = lookupUnit(normalized);
  if (direct) return direct;

  const tokens = tokenizeUnit(normalized, original);
  if (!tokens.length) return DIMENSIONLESS;
  let index = 0;
  const peek = (offset = 0) => tokens[index + offset];
  const take = () => tokens[index++];
  const syntax = (message, token = peek()) => new UnitError(
    token ? `${message} at position ${token.start} in "${original}"` : `${message} at end of "${original}"`,
    'UNIT_SYNTAX',
    { position: token ? token.start : original.length, expression: original },
  );

  function parseExponent() {
    const open = peek();
    if (open && open.type === 'op' && open.value === '(') {
      take();
      const first = take();
      if (!first || first.type !== 'number') throw syntax('Expected an exponent number', first);
      let exp = Rational.from(first.value);
      if (peek() && peek().type === 'op' && peek().value === '/') {
        take();
        const second = take();
        if (!second || second.type !== 'number') throw syntax('Expected an exponent denominator', second);
        exp = exp.div(Rational.from(second.value));
      }
      const close = take();
      if (!close || close.type !== 'op' || close.value !== ')') throw syntax('Missing ")" after exponent', close);
      return exp;
    }
    const first = take();
    if (!first || first.type !== 'number') throw syntax('Expected an exponent after "^"', first);
    let exp = Rational.from(first.value);
    const slash = peek();
    const denominator = peek(1);
    if (slash && slash.type === 'op' && slash.value === '/' && denominator && denominator.type === 'number'
        && slash.start === first.end && denominator.start === slash.end) {
      take();
      take();
      exp = exp.div(Rational.from(denominator.value));
    }
    return exp;
  }

  function maybeExponent(unit, previousEnd) {
    const next = peek();
    if (next && next.type === 'op' && next.value === '^') {
      take();
      return powerUnit(unit, parseExponent());
    }
    if (next && next.type === 'number' && next.start === previousEnd) {
      take();
      return powerUnit(unit, Rational.from(next.value));
    }
    return unit;
  }

  function parseFactor() {
    const token = peek();
    if (!token) throw syntax('Unexpected end of unit expression');
    if (token.type === 'op' && token.value === '(') {
      take();
      const inner = parseExpression();
      const close = take();
      if (!close || close.type !== 'op' || close.value !== ')') throw syntax('Missing closing parenthesis', close);
      return maybeExponent(inner, close.end);
    }
    if (token.type === 'ident') {
      take();
      const unit = lookupUnit(token.value);
      if (!unit) {
        throw new UnitError(
          `Unknown unit: "${token.value}" in "${original}" (position ${token.start})`,
          'UNKNOWN_UNIT',
          { unit: token.value, position: token.start, expression: original },
        );
      }
      return maybeExponent(unit, token.end);
    }
    if (token.type === 'number') {
      take();
      const value = Rational.from(token.value);
      if (!value.equals(1)) throw syntax(`Unexpected number "${token.value}" in unit expression`, token);
      return DIMENSIONLESS;
    }
    throw syntax(`Unexpected token "${token.value}"`, token);
  }

  function parseTerm() {
    let unit = parseFactor();
    for (;;) {
      const next = peek();
      if (!next) break;
      if (next.type === 'op' && next.value === '*') {
        take();
        unit = multiplyUnits(unit, parseFactor());
      } else if (next.type === 'ident' || (next.type === 'op' && next.value === '(')) {
        unit = multiplyUnits(unit, parseFactor());
      } else if (next.type === 'number') {
        unit = multiplyUnits(unit, parseFactor());
      } else {
        break;
      }
    }
    return unit;
  }

  function parseExpression() {
    let unit;
    const first = peek();
    if (first && first.type === 'op' && first.value === '/') {
      unit = DIMENSIONLESS;
    } else {
      unit = parseTerm();
    }
    while (peek() && peek().type === 'op' && peek().value === '/') {
      take();
      unit = divideUnits(unit, parseTerm());
    }
    return unit;
  }

  const result = parseExpression();
  if (index < tokens.length) throw syntax(`Unexpected token "${tokens[index].value}"`, tokens[index]);
  return result;
}

// ---------------------------------------------------------------------------
// Quantities
// ---------------------------------------------------------------------------

const DERIVED_SI = [
  ['Hz', { T: -1 }],
  ['N', { M: 1, L: 1, T: -2 }],
  ['Pa', { M: 1, L: -1, T: -2 }],
  ['J', { M: 1, L: 2, T: -2 }],
  ['W', { M: 1, L: 2, T: -3 }],
  ['C', { I: 1, T: 1 }],
  ['V', { M: 1, L: 2, T: -3, I: -1 }],
  ['F', { M: -1, L: -2, T: 4, I: 2 }],
  ['Ω', { M: 1, L: 2, T: -3, I: -2 }],
  ['S', { M: -1, L: -2, T: 3, I: 2 }],
  ['Wb', { M: 1, L: 2, T: -2, I: -1 }],
  ['T', { M: 1, T: -2, I: -1 }],
  ['H', { M: 1, L: 2, T: -2, I: -2 }],
  ['lx', { J: 1, L: -2 }],
  ['lm', { J: 1 }],
  ['Bq', { T: -1 }],
  ['Gy', { L: 2, T: -2 }],
  ['Sv', { L: 2, T: -2 }],
  ['kat', { N: 1, T: -1 }],
];
const DERIVED_BY_DIMS = new Map();
for (const [symbol, dims] of DERIVED_SI) {
  const key = dimsKey(dims);
  if (!DERIVED_BY_DIMS.has(key)) DERIVED_BY_DIMS.set(key, UNITS.get(symbol));
}

function coerceQuantity(value) {
  return value instanceof Quantity ? value : new Quantity(value, '');
}

function describeQuantity(quantity) {
  return quantity.format();
}

function isAffineTemperature(quantity) {
  return quantity.unit.kind === 'temp' && quantity.unit.offset.n !== 0n;
}

function isAbsoluteTemperature(quantity) {
  return quantity.unit.kind === 'temp' || quantity.unit.kind === 'tempDiff';
}

function dimensionlessUnit() { return DIMENSIONLESS; }

function foldDimensionless(value, unit) {
  if (Object.keys(unit.dims).length === 0) {
    const folded = value.mul(unit.factor);
    return new Quantity(folded, DIMENSIONLESS);
  }
  return new Quantity(value, unit);
}

export class Quantity {
  constructor(value, unit = undefined) {
    if (value instanceof Quantity) {
      this.value = value.value;
      this.unit = value.unit;
      this.approximate = value.approximate;
      return;
    }
    if (typeof value === 'string' && (unit === undefined || unit === '')) {
      const parsed = parseQuantity(value);
      this.value = parsed.value;
      this.unit = parsed.unit;
      this.approximate = parsed.approximate;
      return;
    }
    this.value = Rational.from(value);
    this.unit = unit === undefined || unit === '' ? DIMENSIONLESS : (unit instanceof Unit ? unit : parseUnit(unit));
    this.approximate = !this.unit.exactFactor;
  }

  static parse(text) { return parseQuantity(text); }
  static fromJSON(data) { return new Quantity(Rational.from(data.value), parseUnit(data.unit)); }
  static dimensionless(value) { return new Quantity(value, DIMENSIONLESS); }

  get dimensions() { return this.unit.dims; }
  get dimensionLabel() { return dimensionLabel(this.unit.dims); }
  get isDimensionless() { return Object.keys(this.unit.dims).length === 0; }
  get isApproximate() { return this.approximate || !this.unit.exactFactor; }

  clone() {
    const q = new Quantity(this.value, this.unit);
    q.approximate = this.approximate;
    return q;
  }

  /** Convert this quantity to another unit of the same dimension. */
  to(targetUnit) {
    const to = targetUnit instanceof Unit ? targetUnit : parseUnit(targetUnit);
    return convertQuantity(this, to);
  }

  toBase() {
    const from = this.unit;
    const baseUnit = baseUnitForDims(from.dims);
    if (from.kind === 'temp') {
      if (from.kind !== 'temp' || baseUnit.kind !== 'temp') { /* fall through to generic conversion */ }
      const kelvin = this.value.mul(from.factor).add(from.offset);
      return new Quantity(kelvin, baseUnit);
    }
    if (from.kind === 'tempDiff') {
      return new Quantity(this.value.mul(from.factor), UNITS.get('ΔK'));
    }
    return foldDimensionless(this.value.mul(from.factor), baseUnit);
  }

  add(other) {
    const b = coerceQuantity(other);
    if (!this.unit.compatible(b.unit)) {
      throw new UnitError(
        `Cannot add ${describeQuantity(this)} and ${describeQuantity(b)}: incompatible dimensions (${this.dimensionLabel} vs ${b.dimensionLabel})`,
        'INCOMPATIBLE_DIMENSIONS',
      );
    }
    const aKind = this.unit.kind;
    const bKind = b.unit.kind;
    const aAffine = aKind === 'temp' && this.unit.offset.n !== 0n;
    const bAffine = bKind === 'temp' && b.unit.offset.n !== 0n;
    if (aAffine && bAffine) {
      throw new UnitError(
        'Cannot add two absolute temperatures; subtract them to get a temperature difference or add a difference in Δ°C/Δ°F',
        'AFFINE_TEMPERATURE',
      );
    }
    if (aKind === 'temp' && bKind === 'temp') {
      if (aAffine || bAffine) {
        // One side is an affine scale, the other is K or °R: the zero-offset
        // side is treated as a temperature difference.
        const kelvin = this.value.mul(this.unit.factor).add(this.unit.offset)
          .add(b.value.mul(b.unit.factor).add(b.unit.offset));
        const value = kelvin.sub(this.unit.offset).div(this.unit.factor);
        return new Quantity(value, this.unit);
      }
      const converted = b.value.mul(b.unit.factor).div(this.unit.factor);
      return new Quantity(this.value.add(converted), this.unit);
    }
    if ((aKind === 'temp' || aKind === 'tempDiff') && (bKind === 'temp' || bKind === 'tempDiff')) {
      // Absolute temperature plus/minus a difference.
      if (aKind === 'temp') {
        const deltaK = b.value.mul(b.unit.factor);
        const kelvin = this.value.mul(this.unit.factor).add(this.unit.offset).add(deltaK);
        return new Quantity(kelvin.sub(this.unit.offset).div(this.unit.factor), this.unit);
      }
      if (bKind === 'temp') {
        const deltaK = this.value.mul(this.unit.factor);
        const kelvin = b.value.mul(b.unit.factor).add(b.unit.offset).add(deltaK);
        return new Quantity(kelvin.sub(b.unit.offset).div(b.unit.factor), b.unit);
      }
    }
    const converted = b.value.mul(b.unit.factor).div(this.unit.factor);
    return new Quantity(this.value.add(converted), this.unit);
  }

  sub(other) {
    const b = coerceQuantity(other);
    if (!this.unit.compatible(b.unit)) {
      throw new UnitError(
        `Cannot subtract ${describeQuantity(b)} from ${describeQuantity(this)}: incompatible dimensions (${this.dimensionLabel} vs ${b.dimensionLabel})`,
        'INCOMPATIBLE_DIMENSIONS',
      );
    }
    const aKind = this.unit.kind;
    const bKind = b.unit.kind;
    if (aKind === 'temp' && bKind === 'temp') {
      const aAffine = this.unit.offset.n !== 0n;
      const bAffine = b.unit.offset.n !== 0n;
      if (aAffine && bAffine) {
        const kelvin = this.value.mul(this.unit.factor).add(this.unit.offset)
          .sub(b.value.mul(b.unit.factor).add(b.unit.offset));
        return new Quantity(kelvin, UNITS.get('ΔK'));
      }
      if (aAffine && !bAffine) {
        // An affine scale minus K/°R treats the right operand as a temperature difference.
        const kelvin = this.value.mul(this.unit.factor).add(this.unit.offset)
          .sub(b.value.mul(b.unit.factor));
        return new Quantity(kelvin.sub(this.unit.offset).div(this.unit.factor), this.unit);
      }
      if (!aAffine && bAffine) {
        const kelvin = this.value.mul(this.unit.factor)
          .sub(b.value.mul(b.unit.factor).add(b.unit.offset));
        return new Quantity(kelvin, UNITS.get('ΔK'));
      }
      // Both K or °R: linear subtraction in the left unit.
      const converted = b.value.mul(b.unit.factor).div(this.unit.factor);
      return new Quantity(this.value.sub(converted), this.unit);
    }
    if (aKind === 'temp' && bKind === 'tempDiff') {
      const deltaK = b.value.mul(b.unit.factor);
      const kelvin = this.value.mul(this.unit.factor).add(this.unit.offset).sub(deltaK);
      return new Quantity(kelvin.sub(this.unit.offset).div(this.unit.factor), this.unit);
    }
    if (aKind === 'tempDiff' && bKind === 'temp') {
      const deltaK = this.value.mul(this.unit.factor)
        .sub(b.value.mul(b.unit.factor).add(b.unit.offset));
      return new Quantity(deltaK, UNITS.get('ΔK'));
    }
    if (aKind === 'tempDiff' && bKind === 'tempDiff') {
      const converted = b.value.mul(b.unit.factor).div(this.unit.factor);
      return new Quantity(this.value.sub(converted), this.unit);
    }
    const converted = b.value.mul(b.unit.factor).div(this.unit.factor);
    return new Quantity(this.value.sub(converted), this.unit);
  }

  mul(other) {
    const b = coerceQuantity(other);
    assertComposable(this.unit, 'multiplication');
    assertComposable(b.unit, 'multiplication');
    const unit = multiplyUnits(this.unit, b.unit);
    let value = this.value.mul(b.value);
    if (Object.keys(unit.dims).length === 0) {
      value = value.mul(unit.factor);
      const q = new Quantity(value, DIMENSIONLESS);
      q.approximate = this.isApproximate || b.isApproximate;
      return q;
    }
    const q = new Quantity(value, unit);
    q.approximate = this.isApproximate || b.isApproximate;
    return q;
  }

  div(other) {
    const b = coerceQuantity(other);
    if (b.value.isZero()) throw new UnitError('Division by zero', 'DIV_ZERO');
    assertComposable(this.unit, 'division');
    assertComposable(b.unit, 'division');
    const unit = divideUnits(this.unit, b.unit);
    let value = this.value.div(b.value);
    if (Object.keys(unit.dims).length === 0) {
      value = value.mul(unit.factor);
      const q = new Quantity(value, DIMENSIONLESS);
      q.approximate = this.isApproximate || b.isApproximate;
      return q;
    }
    const q = new Quantity(value, unit);
    q.approximate = this.isApproximate || b.isApproximate;
    return q;
  }

  pow(exponent) {
    let exp;
    if (exponent instanceof Quantity) {
      if (!exponent.isDimensionless) {
        throw new UnitError('Exponent must be dimensionless', 'DIMENSION');
      }
      exp = exponent.toBase().value;
    } else {
      exp = Rational.from(exponent);
    }
    assertComposable(this.unit, 'a power');
    const unitPower = powerUnit(this.unit, exp);
    const valuePower = Rational.power(this.value, exp);
    let q;
    if (Object.keys(unitPower.dims).length === 0) {
      q = new Quantity(valuePower.value.mul(unitPower.factor), DIMENSIONLESS);
    } else {
      q = new Quantity(valuePower.value, unitPower);
    }
    q.approximate = this.isApproximate || !valuePower.exact || !unitPower.exactFactor;
    return q;
  }

  root(index) {
    const n = typeof index === 'bigint' ? index : BigInt(index);
    if (n <= 0n) throw new UnitError('Root index must be positive', 'DOMAIN');
    return this.pow(new Rational(1n, n));
  }

  sqrt() { return this.root(2n); }
  cbrt() { return this.root(3n); }

  neg() {
    const q = new Quantity(this.value.neg(), this.unit);
    q.approximate = this.approximate;
    return q;
  }
  abs() {
    const q = new Quantity(this.value.abs(), this.unit);
    q.approximate = this.approximate;
    return q;
  }

  /** Compare in base units; returns -1, 0 or 1. */
  compare(other) {
    const b = coerceQuantity(other);
    if (!this.unit.compatible(b.unit)) {
      throw new UnitError(
        `Cannot compare ${describeQuantity(this)} and ${describeQuantity(b)}: incompatible dimensions (${this.dimensionLabel} vs ${b.dimensionLabel})`,
        'INCOMPATIBLE_DIMENSIONS',
      );
    }
    const av = this.toBase().value;
    const bv = b.toBase().value;
    return av.compare(bv);
  }

  equals(other) {
    try {
      return this.compare(other) === 0;
    } catch {
      return false;
    }
  }

  approxEquals(other, tolerance = 1e-12) {
    const b = coerceQuantity(other);
    if (!this.unit.compatible(b.unit)) return false;
    const av = this.toBase().value.toNumber();
    const bv = b.toBase().value.toNumber();
    const scale = Math.max(1, Math.abs(av), Math.abs(bv));
    return Math.abs(av - bv) <= Math.abs(tolerance) * scale;
  }

  /** Fold dimensionless ratios and replace coherent SI combinations by named units. */
  simplify() {
    if (this.isDimensionless) {
      return new Quantity(this.value.mul(this.unit.factor), DIMENSIONLESS);
    }
    if (this.unit.kind !== 'temp' && this.unit.kind !== 'tempDiff'
        && this.unit.factor.equals(Rational.ONE) && this.unit.exactFactor) {
      const derived = DERIVED_BY_DIMS.get(this.unit.dimsKey);
      if (derived) {
        const q = new Quantity(this.value, derived);
        q.approximate = this.approximate;
        return q;
      }
    }
    return this.clone();
  }

  format(options = {}) {
    const sigfigs = options.sigfigs ?? options.digits ?? 12;
    const numberOptions = {
      sigfigs,
      format: options.format ?? 'auto',
      rounding: options.rounding ?? 'half-up',
      notation: options.notation ?? 'e',
      exponentSign: options.exponentSign,
      scientificBelow: options.scientificBelow,
      scientificAbove: options.scientificAbove,
      fraction: options.fraction,
      mixed: options.mixed,
      unicodeExponent: options.unicodeExponent,
    };
    let numberText;
    if (options.approxPrefix && this.isApproximate) {
      numberText = `≈ ${formatNumber(this.value, numberOptions)}`;
    } else {
      numberText = formatNumber(this.value, numberOptions);
    }
    if (options.unit === false) return numberText;
    const unitText = formatUnit(this.unit, { unicode: options.unicode !== false && options.ascii !== true });
    if (!unitText) return numberText;
    const noSpace = unitText === '%' || unitText === '‰' || unitText === '°' || unitText === '′' || unitText === '″';
    const space = options.space === undefined ? !noSpace : options.space;
    return space ? `${numberText} ${unitText}` : `${numberText}${unitText}`;
  }

  toString(options) { return this.format(options); }

  toJSON() {
    return {
      value: this.value.toString(),
      unit: formatUnit(this.unit, { unicode: false }),
    };
  }
}

function baseUnitForDims(dims) {
  const normalized = normalizeDims(dims);
  const entries = Object.entries(normalized);
  if (!entries.length) return DIMENSIONLESS;
  // Temperature dimension alone uses K; temperature differences keep ΔK.
  if (entries.length === 1 && entries[0][0] === 'Θ' && entries[0][1] === 1) return UNITS.get('K');
  const parts = {};
  for (const [key, expSpec] of entries) {
    const symbol = BASE_SYMBOLS[key];
    if (!symbol) throw new UnitError(`Unknown dimension: ${key}`, 'DIMENSION');
    parts[symbol] = Rational.from(expSpec);
  }
  const unit = new Unit({ parts, factor: Rational.ONE, dims: normalized, kind: 'linear', exactFactor: true });
  return unit;
}

function convertQuantity(quantity, toUnit) {
  const from = quantity.unit;
  const to = toUnit instanceof Unit ? toUnit : parseUnit(toUnit);
  if (!from.compatible(to)) {
    throw new UnitError(
      `Incompatible dimensions: ${formatUnit(from) || '1'} is ${dimensionLabel(from.dims)}, while ${formatUnit(to) || '1'} is ${dimensionLabel(to.dims)}`,
      'INCOMPATIBLE_DIMENSIONS',
      { from: from.dims, to: to.dims },
    );
  }
  if (from.kind === 'temp' && to.kind === 'temp') {
    const kelvin = quantity.value.mul(from.factor).add(from.offset);
    const value = kelvin.sub(to.offset).div(to.factor);
    const q = new Quantity(value, to);
    q.approximate = quantity.approximate || !to.exactFactor;
    return q;
  }
  if (from.kind === 'tempDiff' || to.kind === 'tempDiff') {
    if ((from.kind === 'temp' && from.offset.n !== 0n) || (to.kind === 'temp' && to.offset.n !== 0n)) {
      throw new UnitError(
        'Cannot convert between an absolute temperature scale (°C/°F) and a temperature difference; use Δ°C or Δ°F for differences',
        'TEMPERATURE_KIND',
      );
    }
    const value = quantity.value.mul(from.factor).div(to.factor);
    const q = new Quantity(value, to);
    q.approximate = quantity.approximate || !to.exactFactor;
    return q;
  }
  const value = quantity.value.mul(from.factor).div(to.factor);
  const q = new Quantity(value, to);
  q.approximate = quantity.approximate || !to.exactFactor;
  return q;
}

/** Parse text such as "9.81 m/s^2", "-40 °C", "1/2 in" or "3 1/2 ft". */
export function parseQuantity(text) {
  if (text instanceof Quantity) return text;
  const original = String(text ?? '').trim().replace(/[−–—]/g, '-');
  if (!original) throw new UnitError('Empty quantity', 'QUANTITY_SYNTAX');
  let value;
  let rest;
  let m = original.match(/^([+-]?\d+)\s+(\d+)\s*\/\s*(\d+)\s*(.*)$/);
  if (m) {
    value = Rational.from(m[1]).add(Rational.from(m[2]).div(Rational.from(m[3])));
    rest = m[4];
  } else {
    m = original.match(/^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*\/\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*(.*)$/);
    if (m) {
      value = Rational.from(m[1]).div(Rational.from(m[2]));
      rest = m[3];
    } else {
      m = original.match(/^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(.*)$/);
      if (!m) throw new UnitError(`Expected a number at the start of "${original}"`, 'QUANTITY_SYNTAX', { expression: original });
      value = Rational.from(m[1]);
      rest = m[2];
    }
  }
  rest = rest.trim();
  const unit = rest ? parseUnit(rest) : DIMENSIONLESS;
  const q = new Quantity(value, unit);
  q.approximate = !unit.exactFactor;
  return q;
}

export function quantity(value, unit = undefined) {
  return new Quantity(value, unit);
}

export function formatQuantity(value, options = {}) {
  return (value instanceof Quantity ? value : parseQuantity(value)).format(options);
}

// ---------------------------------------------------------------------------
// Conversion helpers and natural-language queries
// ---------------------------------------------------------------------------

function formatFactor(value) {
  return formatNumber(value, { sigfigs: 10, format: 'auto' });
}

/**
 * Convert a value between two units and return a detailed result object.
 * The result shape mirrors the Python service API: ok, result, value,
 * formatted, expression, dimensions, dimension_label, exact, steps.
 */
export function convert(value, fromUnit, toUnit) {
  const from = fromUnit instanceof Unit ? fromUnit : parseUnit(fromUnit);
  const to = toUnit instanceof Unit ? toUnit : parseUnit(toUnit);
  if (!from.compatible(to)) {
    throw new UnitError(
      `Incompatible dimensions: ${fromUnit} is ${dimensionLabel(from.dims)}, while ${toUnit} is ${dimensionLabel(to.dims)}`,
      'INCOMPATIBLE_DIMENSIONS',
      { from: from.dims, to: to.dims },
    );
  }
  const inputValue = Rational.from(value);
  const quantityValue = new Quantity(inputValue, from);
  const converted = convertQuantity(quantityValue, to);
  const numeric = converted.value.toNumber();
  const fromText = typeof fromUnit === 'string' ? fromUnit.trim() : formatUnit(from);
  const toText = typeof toUnit === 'string' ? toUnit.trim() : formatUnit(to);
  const formattedNumber = formatNumber(converted.value, { sigfigs: 10, format: 'auto' });
  const formatted = `${formattedNumber} ${toText}`;
  const temperature = from.kind === 'temp' || to.kind === 'temp';
  const steps = [
    `Identify dimensions: ${dimensionLabel(from.dims)} = ${dimensionLabel(to.dims)}`,
    temperature
      ? 'Convert via kelvin using the affine temperature scales.'
      : `Multiply by ${formatFactor(from.factor)} to SI base, then divide by ${formatFactor(to.factor)}.`,
    `${formatNumber(inputValue, { sigfigs: 10, format: 'auto' })} ${fromText} = ${formatted}`,
  ];
  return {
    ok: true,
    input_value: inputValue.toNumber(),
    from_unit: fromText,
    to_unit: toText,
    result: numeric,
    value: numeric,
    exact: converted.value.toString(),
    exact_decimal: converted.value.toDecimal({ sigfigs: 15, format: 'auto' }),
    formatted,
    expression: formatted,
    dimensions: from.dims,
    dimension_label: dimensionLabel(from.dims),
    factor_from: from.factor.toNumber(),
    factor_to: to.factor.toNumber(),
    steps,
  };
}

export function convertValue(value, fromUnit, toUnit) {
  return convert(value, fromUnit, toUnit).result;
}

export function convertExact(value, fromUnit, toUnit) {
  const from = fromUnit instanceof Unit ? fromUnit : parseUnit(fromUnit);
  const to = toUnit instanceof Unit ? toUnit : parseUnit(toUnit);
  return convertQuantity(new Quantity(value, from), to).value;
}

const QUERY_SEPARATOR_RE = /\s*(?:->|→|⟶|\binto\b|\bto\b|\bin\b|\bas\b|=)\s*/giu;

function parseQuerySide(text, fallback) {
  const s = text.trim();
  if (!s) return null;
  const m = s.match(/^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?(?:\s*\/\s*\d+(?:\.\d*)?)?)\s*(.*)$/);
  if (m) {
    const numeric = m[1].includes('/')
      ? m[1].split('/').reduce((acc, part) => acc.div(Rational.from(part.trim())), Rational.ONE)
      : Rational.from(m[1]);
    return { value: numeric, unit: m[2].trim() };
  }
  if (fallback !== undefined && fallback !== null) {
    return { value: Rational.from(fallback), unit: s };
  }
  return null;
}

/**
 * Parse a natural-language conversion query such as "60 mph to m/s",
 * "1 kWh in J", "convert 72 °F to °C" or "5 kg m/s^2 -> N".
 */
export function parseQuery(query, defaultValue = undefined) {
  const raw = String(query ?? '').trim().replace(/,/g, '').replace(/[−–—]/g, '-');
  if (!raw) throw new UnitError('Empty conversion query', 'QUERY_SYNTAX');

  // "how many <target> in <value> <source>"
  let reverse = raw.match(/^how many\s+(.+?)\s+(?:in|are in)\s+([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(.+)$/i);
  if (reverse) {
    return convert(Rational.from(reverse[2]), reverse[3].trim(), reverse[1].trim());
  }

  let s = raw.replace(/^\s*(?:convert|how many|what is)\s+/i, '').trim();
  let match;
  QUERY_SEPARATOR_RE.lastIndex = 0;
  const candidates = [];
  while ((match = QUERY_SEPARATOR_RE.exec(s)) !== null) {
    candidates.push({ index: match.index, length: match[0].length });
    if (match[0].length === 0) QUERY_SEPARATOR_RE.lastIndex++;
  }
  let deferredError = null;
  let deferredUnknown = null;
  for (const candidate of candidates) {
    const left = s.slice(0, candidate.index).trim();
    const right = s.slice(candidate.index + candidate.length).trim();
    if (!left || !right) continue;
    const parsed = parseQuerySide(left, defaultValue);
    if (!parsed) continue;
    try {
      const fromUnit = parseUnit(parsed.unit);
      const toUnit = parseUnit(right);
      return convert(parsed.value, fromUnit, toUnit);
    } catch (error) {
      if (!(error instanceof UnitError)) throw error;
      // Keep the first dimensional error in case no split works; syntax errors
      // usually mean the separator was found inside a unit name (e.g. "1 in to cm").
      if (deferredError === null && (error.code === 'INCOMPATIBLE_DIMENSIONS' || error.code === 'TEMPERATURE_KIND')) {
        deferredError = error;
      }
      // An unknown unit name is a real mistake in the query, not a bad split.
      if (deferredUnknown === null && error.code === 'UNKNOWN_UNIT') {
        deferredUnknown = error;
      }
    }
  }
  if (deferredError) throw deferredError;
  if (deferredUnknown) throw deferredUnknown;
  throw new UnitError('Could not parse conversion query. Try "10 km to miles" or "72 °F in °C".', 'QUERY_SYNTAX');
}

function firstArgument(args, keys) {
  if (!args || typeof args !== 'object') return undefined;
  for (const key of keys) {
    const value = args[key];
    if (value !== undefined && value !== null && value !== '') return value;
  }
  return undefined;
}

/** Entry point mirroring the Python convert_units handler. */
export function convertUnitsTool(args = {}) {
  const a = args && typeof args === 'object' ? args : {};
  const query = firstArgument(a, ['query', 'input', 'expression', 'text']);
  const value = a.value;
  const fromUnit = firstArgument(a, ['from_unit', 'from', 'source_unit']);
  const toUnit = firstArgument(a, ['to_unit', 'to', 'target_unit']);
  let result;
  if (query && !(fromUnit && toUnit)) {
    result = parseQuery(String(query), value === undefined || value === null ? undefined : Rational.from(value));
  } else if (fromUnit && toUnit && value !== undefined && value !== null) {
    result = convert(Rational.from(value), String(fromUnit), String(toUnit));
  } else {
    throw new UnitError('Provide a unit query or value + from_unit + to_unit.', 'QUERY_SYNTAX');
  }
  if (query !== undefined) result.query = query;
  result.tool = 'convert_units';
  if (typeof result.formatted === 'string') {
    result.latex = result.formatted;
    result.result_latex = result.formatted;
    result.summary = result.formatted;
  }
  return result;
}

/** Failure-safe wrapper for the convert_units tool (never throws). */
export function convertUnitsSafe(args = {}) {
  try {
    return convertUnitsTool(args);
  } catch (err) {
    if (err instanceof UnitError) {
      return { ok: false, tool: 'convert_units', error: err.message, code: 'unit_error', unit_code: err.code };
    }
    return { ok: false, tool: 'convert_units', error: err && err.message ? err.message : String(err), code: 'unit_error' };
  }
}

// ---------------------------------------------------------------------------
// Dimensional consistency checking for equations
// ---------------------------------------------------------------------------

const CHECK_SUPERSCRIPT_DIGITS = { '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9' };
const CHECK_SUPERSCRIPT_SIGNS = { '⁻': '-', '⁺': '+' };
const CHECK_GREEK_COMMANDS = {
  alpha: 'α', beta: 'β', gamma: 'γ', delta: 'δ', epsilon: 'ε', varepsilon: 'ε',
  zeta: 'ζ', eta: 'η', theta: 'θ', vartheta: 'ϑ', iota: 'ι', kappa: 'κ',
  lambda: 'λ', mu: 'μ', nu: 'ν', xi: 'ξ', pi: 'π', rho: 'ρ', sigma: 'σ',
  tau: 'τ', upsilon: 'υ', phi: 'φ', varphi: 'φ', chi: 'χ', psi: 'ψ', omega: 'ω',
  Gamma: 'Γ', Delta: 'Δ', Theta: 'Θ', Lambda: 'Λ', Xi: 'Ξ', Pi: 'Π',
  Sigma: 'Σ', Phi: 'Φ', Psi: 'Ψ', Omega: 'Ω',
};
const CHECK_FUNCTIONS = new Set([
  'sqrt', 'abs', 'sin', 'cos', 'tan', 'cot', 'sec', 'csc', 'arcsin', 'arccos', 'arctan',
  'sinh', 'cosh', 'tanh', 'ln', 'log', 'exp',
]);

function checkBraceGroup(text, index) {
  let i = index;
  while (i < text.length && /\s/.test(text[i])) i++;
  if (i >= text.length || text[i] !== '{') {
    throw new UnitError(`Expected "{" at position ${i} in "${text}"`, 'CHECK_SYNTAX');
  }
  let depth = 0;
  const start = i + 1;
  while (i < text.length) {
    if (text[i] === '{') depth++;
    else if (text[i] === '}') {
      depth--;
      if (depth === 0) return { content: text.slice(start, i), end: i + 1 };
    }
    i++;
  }
  throw new UnitError(`Unbalanced braces in "${text}"`, 'CHECK_SYNTAX');
}

function checkSuperscripts(text) {
  let out = '';
  let i = 0;
  while (i < text.length) {
    const ch = text[i];
    if (ch in CHECK_SUPERSCRIPT_DIGITS || ch in CHECK_SUPERSCRIPT_SIGNS) {
      let run = '';
      while (i < text.length && (text[i] in CHECK_SUPERSCRIPT_DIGITS || text[i] in CHECK_SUPERSCRIPT_SIGNS)) {
        run += CHECK_SUPERSCRIPT_DIGITS[text[i]] ?? CHECK_SUPERSCRIPT_SIGNS[text[i]];
        i++;
      }
      out += `^${run}`;
    } else {
      out += ch;
      i++;
    }
  }
  return out;
}

function normalizeCheckText(text, markup) {
  let s = String(text ?? '').trim();
  if (s.startsWith('$$') && s.endsWith('$$') && s.length >= 4) s = s.slice(2, -2);
  else if (s.startsWith('$') && s.endsWith('$') && s.length >= 2) s = s.slice(1, -1);
  s = s.replace(/\\\[/g, ' ').replace(/\\\]/g, ' ').replace(/\\\(/g, ' ').replace(/\\\)/g, ' ');
  s = s.replace(/[−–—]/g, '-');
  s = s.replace(/[×·⋅∙]/g, '*').replace(/÷/g, '/');
  s = s.replace(/\*\*/g, '^');
  s = checkSuperscripts(s);
  s = s.replace(/½/g, '((1)/(2))').replace(/¼/g, '((1)/(4))').replace(/¾/g, '((3)/(4))');
  s = s.replace(/\\[,;:!]/g, ' ').replace(/\\quad\b|\\qquad\b/g, ' ').replace(/\\ /g, ' ');
  s = s.replace(/\\(?:left|right|big|Big|bigg|Bigg|bigl|bigr|Bigl|Bigr)\b/g, '');
  s = s.replace(/\^\s*\{?\s*\\circ\s*\}?/g, '°').replace(/\\circ\b|\\degree\b/g, '°');
  s = s.replace(/\\cdot\b|\\times\b/g, '*').replace(/\\div\b/g, '/');
  s = s.replace(/\\leq\b|\\le\b/g, '<=').replace(/\\geq\b|\\ge\b/g, '>=')
    .replace(/\\neq\b|\\ne\b/g, '!=').replace(/\\approx\b/g, '≈').replace(/\\equiv\b/g, '≡');
  s = s.replace(/\\%/g, '%');
  for (let pass = 0; pass < 6 && /\d,\d{3}\b/.test(s); pass++) s = s.replace(/(\d),(\d{3}\b)/g, '$1$2');
  // Numeric fractions such as 3/2 m are coefficients of the following unit,
  // not division by a unit-bearing denominator.
  for (let pass = 0; pass < 3; pass++) {
    let changed = false;
    s = s.replace(/(^|[^\d.])(\d+(?:\.\d+)?)\s*\/\s*(\d+(?:\.\d+)?)(?![\d.])/g, (match, lead, num, den) => {
      changed = true;
      return `${lead}((${num})/(${den}))`;
    });
    if (!changed) break;
  }

  let out = '';
  let i = 0;
  while (i < s.length) {
    if (s.startsWith('\\frac', i) && (i + 5 === s.length || !/[A-Za-z]/.test(s[i + 5]))) {
      const num = checkBraceGroup(s, i + 5);
      const den = checkBraceGroup(s, num.end);
      out += '((' + normalizeCheckText(num.content, markup) + ')/(' + normalizeCheckText(den.content, markup) + '))';
      i = den.end;
      continue;
    }
    if (s.startsWith('\\sqrt', i) && (i + 5 === s.length || !/[A-Za-z]/.test(s[i + 5]))) {
      let j = i + 5;
      while (j < s.length && /\s/.test(s[j])) j++;
      let indexText = null;
      if (s[j] === '[') {
        const end = s.indexOf(']', j);
        if (end === -1) throw new UnitError(`Unbalanced root index in "${s}"`, 'CHECK_SYNTAX');
        indexText = s.slice(j + 1, end);
        j = end + 1;
      }
      const body = checkBraceGroup(s, j);
      const bodyText = normalizeCheckText(body.content, markup);
      if (indexText === null) out += `sqrt(${bodyText})`;
      else out += `((${bodyText})^(1/(${normalizeCheckText(indexText, markup)})))`;
      i = body.end;
      continue;
    }
    let matchedMarkup = false;
    for (const command of ['mathrm', 'text', 'operatorname']) {
      const token = '\\' + command;
      if (s.startsWith(token, i) && (i + token.length === s.length || !/[A-Za-z]/.test(s[i + token.length]))) {
        const group = checkBraceGroup(s, i + token.length);
        let inner = group.content.trim().replace(/\\([A-Za-z]+)/g, (_m, name) => CHECK_GREEK_COMMANDS[name] ?? name);
        inner = compactUnitSpacing(inner);
        const rest = s.slice(group.end, group.end + 2).trimStart();
        if (inner.toLowerCase() === 'd' && /^[A-Za-z]/.test(rest)) {
          out += ' d ';
        } else {
          markup.push({ markup: inner });
          out += `\u0000U${markup.length - 1}\u0000`;
        }
        i = group.end;
        matchedMarkup = true;
        break;
      }
    }
    if (matchedMarkup) continue;
    out += s[i];
    i++;
  }
  s = out.replace(/\\([A-Za-z]+)/g, (_m, name) => CHECK_GREEK_COMMANDS[name] ?? name);
  return s.replace(/\s+/g, ' ').trim();
}

function checkIdentStart(ch) {
  return /^\p{L}$/u.test(ch) || "%‰°′″µμΩÅΔ_'".includes(ch);
}

function checkIdentContinue(ch) {
  return /^[\p{L}\p{N}]$/u.test(ch) || '_°′″'.includes(ch);
}

function compactUnitSpacing(text) {
  return text
    .replace(/([µμ])\s+(?=[A-Za-z])/g, '$1')
    .replace(/°\s+([CFR])/g, '°$1')
    .replace(/Δ °/g, 'Δ°');
}

function checkTokenize(text) {
  const tokens = [];
  let i = 0;
  while (i < text.length) {
    const ch = text[i];
    if (/\s/.test(ch)) { i++; continue; }
    if (ch === '\u0000') {
      const rest = text.slice(i);
      const m = rest.match(/^\u0000U(\d+)\u0000/);
      if (!m) throw new UnitError(`Invalid unit marker in "${text}"`, 'CHECK_SYNTAX');
      tokens.push({ type: 'unit', value: Number(m[1]), text: m[0], start: i, end: i + m[0].length });
      i += m[0].length;
      continue;
    }
    if (/\d/.test(ch) || (ch === '.' && /\d/.test(text[i + 1] ?? ''))) {
      const m = text.slice(i).match(/^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?/);
      if (!m) throw new UnitError(`Invalid number in "${text}"`, 'CHECK_SYNTAX');
      tokens.push({ type: 'num', value: m[0], text: m[0], start: i, end: i + m[0].length });
      i += m[0].length;
      continue;
    }
    if ('+-*/^(),'.includes(ch)) {
      tokens.push({ type: 'op', value: ch, text: ch, start: i, end: i + 1 });
      i++;
      continue;
    }
    const two = text.slice(i, i + 2);
    if (['<=', '>=', '!=', '=='].includes(two)) {
      tokens.push({ type: 'rel', value: two === '==' ? '=' : two, text: two, start: i, end: i + 2 });
      i += 2;
      continue;
    }
    if ('=<>≈≡'.includes(ch)) {
      tokens.push({ type: 'rel', value: ch, text: ch, start: i, end: i + 1 });
      i++;
      continue;
    }
    if (checkIdentStart(ch)) {
      let j = i + 1;
      while (j < text.length && checkIdentContinue(text[j])) j++;
      tokens.push({ type: 'ident', value: text.slice(i, j), text: text.slice(i, j), start: i, end: j });
      i = j;
      continue;
    }
    throw new UnitError(`Unexpected character "${ch}" in "${text}"`, 'CHECK_SYNTAX');
  }
  return tokens;
}

function dimsMapPlain(map) {
  if (map === null || map === undefined) return null;
  return dimsFromMap(map);
}

function dimsMapText(map) {
  if (map === null || map === undefined) return 'unknown';
  return dimensionLabel(dimsFromMap(map));
}

function dimsMapEqual(a, b) {
  if (a === null || a === undefined || b === null || b === undefined) return false;
  return dimsKey(dimsFromMap(a)) === dimsKey(dimsFromMap(b));
}

class CheckValue {
  constructor(q = null, dims = null) {
    this.q = q;
    if (q !== null) this.dims = dimsToMap(q.unit.dims);
    else this.dims = dims;
  }

  get label() { return dimsMapText(this.dims); }
}

class CheckParser {
  constructor(tokens, markup, usedUnits, source) {
    this.tokens = tokens;
    this.pos = 0;
    this.markup = markup;
    this.usedUnits = usedUnits;
    this.source = source;
  }

  peek(offset = 0) {
    const idx = this.pos + offset;
    return idx >= 0 && idx < this.tokens.length ? this.tokens[idx] : null;
  }

  take() {
    const tok = this.peek();
    if (tok === null) throw new UnitError(`Unexpected end of expression in "${this.source}"`, 'CHECK_SYNTAX');
    this.pos++;
    return tok;
  }

  parse() {
    const value = this.parseExpr();
    if (this.pos !== this.tokens.length) {
      const tok = this.peek();
      throw new UnitError(`Unexpected "${tok.text}" in "${this.source}"`, 'CHECK_SYNTAX');
    }
    return value;
  }

  parseExpr() {
    let value = this.parseTerm();
    for (;;) {
      const tok = this.peek();
      if (tok === null || tok.type !== 'op' || !['+', '-'].includes(tok.value)) break;
      this.take();
      const rhs = this.parseTerm();
      value = this.combineAdd(value, rhs, tok.value === '-');
    }
    return value;
  }

  parseTerm() {
    let value = this.parseUnary();
    for (;;) {
      const tok = this.peek();
      if (tok === null) break;
      if (tok.type === 'op' && ['*', '/'].includes(tok.value)) {
        this.take();
        const rhs = this.parseUnary();
        value = this.combineMul(value, rhs, tok.value === '/');
        continue;
      }
      if (this.startsPrimary(tok)) {
        let rhs;
        if (tok.type === 'ident' && lookupUnit(tok.value) && value.dims !== null && value.dims.size === 0) {
          this.take();
          const unit = lookupUnit(tok.value);
          this.noteUnit(unit);
          rhs = new CheckValue(new Quantity(1, unit));
        } else {
          rhs = this.parseUnary();
        }
        value = this.combineMul(value, rhs, false);
        continue;
      }
      break;
    }
    return value;
  }

  parseUnary() {
    const tok = this.peek();
    if (tok !== null && tok.type === 'op' && ['+', '-'].includes(tok.value)) {
      this.take();
      const value = this.parseUnary();
      if (tok.value === '-' && value.q !== null) return new CheckValue(value.q.neg());
      return value;
    }
    return this.parsePower();
  }

  parsePower() {
    const base = this.parsePrimary();
    const tok = this.peek();
    if (tok !== null && tok.type === 'op' && tok.value === '^') {
      this.take();
      const exp = this.parseUnary();
      return this.combinePower(base, exp);
    }
    return base;
  }

  startsPrimary(tok) {
    if (['num', 'ident', 'unit'].includes(tok.type)) return true;
    return tok.type === 'op' && tok.value === '(';
  }

  noteUnit(unit) {
    const text = formatUnit(unit);
    if (text && !this.usedUnits.includes(text)) this.usedUnits.push(text);
  }

  unitCandidate(start) {
    const limit = Math.min(this.tokens.length, start + 14);
    for (let end = limit; end > start; end--) {
      const chunk = this.tokens.slice(start, end);
      const parts = [];
      let allowed = true;
      for (const tok of chunk) {
        if (tok.type === 'rel') { allowed = false; break; }
        if (tok.type === 'unit') parts.push(this.markup[tok.value].markup);
        else if (['ident', 'op', 'num'].includes(tok.type)) parts.push(String(tok.value));
        else { allowed = false; break; }
      }
      if (!allowed) continue;
      const candidate = compactUnitSpacing(parts.join(' ').trim());
      if (!candidate) continue;
      try {
        const unit = parseUnit(candidate);
        if (formatUnit(unit) === '' && !parts.some(part => lookupUnit(part) !== undefined && lookupUnit(part) !== null)) continue;
        return { unit, end };
      } catch (error) {
        if (!(error instanceof UnitError)) throw error;
      }
    }
    return null;
  }

  parsePrimary() {
    const tok = this.take();
    if (tok.type === 'num') {
      const value = Rational.from(tok.value);
      const attached = this.unitCandidate(this.pos);
      if (attached !== null) {
        this.pos = attached.end;
        this.noteUnit(attached.unit);
        return new CheckValue(new Quantity(value, attached.unit));
      }
      return new CheckValue(new Quantity(value, DIMENSIONLESS));
    }
    if (tok.type === 'unit') {
      const unit = parseUnit(this.markup[tok.value].markup);
      this.noteUnit(unit);
      return new CheckValue(new Quantity(1, unit));
    }
    if (tok.type === 'ident') {
      const name = tok.value;
      const lower = name.toLowerCase();
      const nxt = this.peek();
      if (CHECK_FUNCTIONS.has(lower) && nxt !== null && ((nxt.type === 'op' && nxt.value === '(') || this.startsPrimary(nxt))) {
        let arg;
        if (nxt.type === 'op' && nxt.value === '(') {
          this.take();
          arg = this.parseExpr();
          const close = this.take();
          if (close.type !== 'op' || close.value !== ')') {
            throw new UnitError(`Expected ")" in "${this.source}"`, 'CHECK_SYNTAX');
          }
        } else {
          arg = this.parseUnary();
        }
        return this.applyFunction(lower, arg);
      }
      return new CheckValue(null, null);
    }
    if (tok.type === 'op' && tok.value === '(') {
      const value = this.parseExpr();
      const close = this.take();
      if (close.type !== 'op' || close.value !== ')') {
        throw new UnitError(`Expected ")" in "${this.source}"`, 'CHECK_SYNTAX');
      }
      return value;
    }
    throw new UnitError(`Unexpected "${tok.text}" in "${this.source}"`, 'CHECK_SYNTAX');
  }

  applyFunction(name, arg) {
    if (name === 'abs') {
      if (arg.q !== null) return new CheckValue(arg.q.abs());
      return new CheckValue(null, arg.dims);
    }
    if (name === 'sqrt') {
      if (arg.q !== null) return new CheckValue(arg.q.sqrt());
      if (arg.dims !== null) return new CheckValue(null, dimsScaleMap(arg.dims, Rational.from('1/2')));
      return new CheckValue(null, null);
    }
    if (arg.dims !== null && arg.dims.size > 0) {
      throw new UnitError(`${name}() needs a dimensionless argument, got ${arg.label}`, 'NON_DIMENSIONLESS_ARGUMENT');
    }
    return new CheckValue(null, new Map());
  }

  combineAdd(a, b, subtract) {
    if (a.q !== null && b.q !== null) {
      const q = subtract ? a.q.sub(b.q) : a.q.add(b.q);
      return new CheckValue(q);
    }
    if (a.dims !== null && b.dims !== null && !dimsMapEqual(a.dims, b.dims)) {
      const verb = subtract ? 'subtract' : 'add';
      throw new UnitError(
        `Cannot ${verb} a ${a.label} term and a ${b.label} term: incompatible dimensions`,
        'INCOMPATIBLE_DIMENSIONS',
        { left: dimsMapPlain(a.dims), right: dimsMapPlain(b.dims) },
      );
    }
    const dims = a.dims !== null ? a.dims : b.dims;
    return new CheckValue(null, dims);
  }

  combineMul(a, b, divide) {
    if (a.q !== null && b.q !== null) {
      const q = divide ? a.q.div(b.q) : a.q.mul(b.q);
      return new CheckValue(q);
    }
    if (a.dims === null || b.dims === null) return new CheckValue(null, null);
    const dims = dimsAddMaps(a.dims, b.dims, divide ? -1 : 1);
    return new CheckValue(null, dims);
  }

  combinePower(base, exp) {
    if (exp.dims !== null && exp.dims.size > 0) {
      throw new UnitError(`Exponent must be dimensionless, got ${exp.label}`, 'DIMENSION');
    }
    let expFraction = null;
    if (exp.q !== null) expFraction = exp.q.toBase().value;
    if (expFraction !== null && expFraction.isZero()) return new CheckValue(new Quantity(1, DIMENSIONLESS));
    if (expFraction === null) return new CheckValue(null, null);
    if (base.q !== null) return new CheckValue(base.q.pow(expFraction));
    if (base.dims !== null) return new CheckValue(null, dimsScaleMap(base.dims, expFraction));
    return new CheckValue(null, null);
  }
}

function checkValueEqual(left, right, operator) {
  let lv;
  let rv;
  try {
    lv = left.toBase().value;
    rv = right.toBase().value;
  } catch (error) {
    if (error instanceof UnitError) return null;
    throw error;
  }
  if (operator === '≈') {
    const lf = lv.toNumber();
    const rf = rv.toNumber();
    const scale = Math.max(1, Math.abs(lf), Math.abs(rf));
    return Math.abs(lf - rf) <= 1e-9 * scale;
  }
  if (operator === '=' || operator === '≡') return lv.equals(rv);
  const cmp = lv.compare(rv);
  if (operator === '<') return cmp < 0;
  if (operator === '>') return cmp > 0;
  if (operator === '<=') return cmp <= 0;
  if (operator === '>=') return cmp >= 0;
  return null;
}

/**
 * Check dimensional consistency of quantities inside an equation.
 *
 * Quantities are written with numbers followed by units ("5 m + 30 cm"),
 * unit markup ("\\mathrm{kg}" / "\\text{m/s}") or LaTeX fractions of
 * quantities. Unknown symbols are treated as unconstrained dimensions so
 * purely symbolic equations are reported as having no units to check.
 */
export function checkUnits(equation) {
  const original = String(equation ?? '').trim();
  if (!original) throw new UnitError('Empty equation', 'QUANTITY_SYNTAX');
  const markup = [];
  const normalized = normalizeCheckText(original, markup);
  const tokens = checkTokenize(normalized);
  if (!tokens.length) throw new UnitError('Empty equation', 'QUANTITY_SYNTAX');

  const operands = [[]];
  const operators = [];
  for (const tok of tokens) {
    if (tok.type === 'rel') {
      if (!operands[operands.length - 1].length) {
        throw new UnitError(`Missing left side before "${tok.text}"`, 'CHECK_SYNTAX');
      }
      operators.push(tok.value);
      operands.push([]);
    } else {
      operands[operands.length - 1].push(tok);
    }
  }
  if (!operands[operands.length - 1].length) {
    throw new UnitError(`Missing right side after "${operators[operators.length - 1] ?? '='}"`, 'CHECK_SYNTAX');
  }

  const usedUnits = [];
  const diagnostics = [];
  const warnings = [];
  const evaluated = [];
  const sideTexts = [];
  for (const operandTokens of operands) {
    const firstTok = operandTokens[0];
    const lastTok = operandTokens[operandTokens.length - 1];
    const side = normalized.slice(firstTok.start, lastTok.end).trim()
      .replace(/\u0000U(\d+)\u0000/g, (_m, index) => markup[Number(index)].markup);
    sideTexts.push(side);
    const parser = new CheckParser(operandTokens, markup, usedUnits, original);
    try {
      evaluated.push(parser.parse());
    } catch (error) {
      if (!(error instanceof UnitError)) throw error;
      if (error.code === 'CHECK_SYNTAX') throw error;
      diagnostics.push({
        code: error.code,
        severity: 'error',
        message: error.message,
        side: evaluated.length,
        side_text: sideTexts[sideTexts.length - 1],
        expression: original,
      });
      evaluated.push(null);
    }
  }

  const hasUnits = usedUnits.length > 0 || markup.length > 0;
  const relations = [];
  const steps = [];
  const valueResults = [];
  let consistent = true;
  let message = '';

  if (operators.length) {
    for (let idx = 0; idx < operators.length; idx++) {
      const op = operators[idx];
      const left = idx < evaluated.length ? evaluated[idx] : null;
      const right = idx + 1 < evaluated.length ? evaluated[idx + 1] : null;
      const leftLabel = left !== null ? left.label : 'invalid';
      const rightLabel = right !== null ? right.label : 'invalid';
      let relationOk = true;
      let valueOk = null;
      let relationMessage = '';
      if (left === null || right === null) {
        relationOk = false;
        relationMessage = 'One side could not be evaluated because of a unit error.';
      } else if (left.dims !== null && right.dims !== null && !dimsMapEqual(left.dims, right.dims)) {
        relationOk = false;
        relationMessage = `Left side is ${leftLabel}, right side is ${rightLabel}: the dimensions do not match.`;
        diagnostics.push({
          code: 'INCOMPATIBLE_DIMENSIONS',
          severity: 'error',
          message: relationMessage,
          side: 'relation',
          relation: idx,
          expected: dimsMapPlain(left.dims),
          got: dimsMapPlain(right.dims),
        });
      } else if (left.dims === null || right.dims === null) {
        const unknownSide = left.dims === null ? 'left' : 'right';
        warnings.push(`The ${unknownSide} side has no units to determine its dimension.`);
        relationMessage = `Dimensions are compatible; the ${unknownSide} side is symbolic.`;
      } else {
        relationMessage = `Both sides are ${leftLabel}.`;
      }
      if (relationOk && left !== null && right !== null && left.q !== null && right.q !== null) {
        valueOk = checkValueEqual(left.q, right.q, op);
        if (valueOk === false) relationMessage += ' The values are not equal.';
        else if (valueOk === true) relationMessage += ' The values are equal.';
      }
      if (!relationOk) consistent = false;
      valueResults.push(valueOk);
      relations.push({
        index: idx,
        operator: op,
        left: sideTexts[idx] ?? original,
        left_dimension: left !== null ? dimsMapPlain(left.dims) : null,
        left_label: leftLabel,
        right: sideTexts[idx + 1] ?? original,
        right_dimension: right !== null ? dimsMapPlain(right.dims) : null,
        right_label: rightLabel,
        consistent: relationOk,
        value_ok: valueOk,
        message: relationMessage,
      });
      steps.push({ rule: 'Compare dimensions', detail: relationMessage });
    }
  } else {
    const value = evaluated.length ? evaluated[0] : null;
    if (value === null) {
      consistent = false;
      message = diagnostics.length ? diagnostics[0].message : 'The expression could not be evaluated.';
    } else if (value.dims === null) {
      message = 'The expression is symbolic and has no units to check.';
      warnings.push(message);
    } else {
      const label = value.label;
      message = label !== 'dimensionless' ? `The expression has dimension ${label}.` : 'The expression is dimensionless.';
    }
    steps.push({ rule: 'Evaluate dimensions', detail: message });
  }

  let verdict;
  if (!hasUnits) {
    verdict = 'no_units';
    if (consistent) {
      message = 'No units to check: the expression is symbolic or dimensionless.';
      warnings.push(message);
    }
  } else if (!consistent) {
    verdict = 'inconsistent';
    message = diagnostics.length ? diagnostics[0].message : 'The dimensions are not consistent.';
  } else if (valueResults.some(v => v === false)) {
    verdict = 'value_mismatch';
    message = 'The dimensions are consistent, but at least one numerical value does not match.';
  } else if (valueResults.some(v => v === true) && valueResults.every(v => v !== null)) {
    verdict = 'true';
    message = 'The equation is dimensionally consistent and the numerical values match.';
  } else {
    verdict = 'consistent';
    message = 'The equation is dimensionally consistent.';
  }

  let verified = null;
  if (operators.length) {
    if (valueResults.some(v => v === false)) verified = false;
    else if (valueResults.length && valueResults.every(v => v === true)) verified = true;
  }

  return {
    ok: true,
    equation: original,
    has_units: hasUnits,
    consistent,
    verified,
    is_true: verified,
    verdict,
    summary: message,
    explanation: message,
    units: usedUnits,
    relations,
    diagnostics,
    warnings,
    steps,
  };
}

export function checkUnitsTool(args = {}) {
  let text = '';
  for (const key of ['equation', 'latex', 'expression', 'input', 'text', 'query']) {
    const value = args ? args[key] : undefined;
    if (typeof value === 'string' && value.trim()) { text = value.trim(); break; }
  }
  if (!text) throw new UnitError("Missing required 'equation'", 'QUANTITY_SYNTAX');
  const result = checkUnits(text);
  result.tool = 'check_units';
  return result;
}

export default {
  UnitError,
  Rational,
  formatNumber,
  formatRational,
  Unit,
  Quantity,
  parseUnit,
  formatUnit,
  parseQuantity,
  quantity,
  formatQuantity,
  convert,
  convertValue,
  convertExact,
  parseQuery,
  convertUnitsTool,
  convertUnitsSafe,
  checkUnits,
  checkUnitsTool,
  lookupUnit,
  listUnits,
  dimensionLabel,
  DIMS_NAMES,
  UNITS,
  PREFIXES,
};
