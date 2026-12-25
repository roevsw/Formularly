/**
 * Exact rational arithmetic and decimal/number formatting primitives.
 *
 * Rational values are stored as reduced BigInt numerator/denominator pairs
 * with a positive denominator. They are immutable by convention and back the
 * exact Gaussian-rational representation used by the complex engine.
 */

export class NumericError extends Error {
  constructor(message, code = 'ERR_NUMERIC') {
    super(message);
    this.name = 'NumericError';
    this.code = code;
  }
}

export class DivisionByZeroError extends NumericError {
  constructor(message = 'Division by zero') {
    super(message, 'ERR_DIVISION_BY_ZERO');
    this.name = 'DivisionByZeroError';
  }
}

const MAX_DECIMAL_EXPONENT = 100000;
const POW10_CACHE = [1n];

/** Absolute value of a BigInt. */
export function bigintAbs(x) {
  return x < 0n ? -x : x;
}

/** Greatest common divisor of two BigInts (non-negative). */
export function bigintGcd(a, b) {
  a = bigintAbs(a);
  b = bigintAbs(b);
  while (b !== 0n) {
    const t = a % b;
    a = b;
    b = t;
  }
  return a;
}

/** 10n ** n for a non-negative integer n. */
export function pow10(n) {
  if (!Number.isInteger(n) || n < 0) throw new RangeError('pow10 expects a non-negative integer');
  if (n < POW10_CACHE.length) return POW10_CACHE[n];
  if (n <= 512) {
    while (POW10_CACHE.length <= n) {
      POW10_CACHE.push(POW10_CACHE[POW10_CACHE.length - 1] * 10n);
    }
    return POW10_CACHE[n];
  }
  return 10n ** BigInt(n);
}

/** Number of bits in a non-negative BigInt. */
export function bigintBitLength(n) {
  if (n < 0n) throw new RangeError('bit length of a negative integer');
  return n === 0n ? 0 : n.toString(2).length;
}

/** Floor of the square root of a non-negative BigInt. */
export function bigintSqrt(n) {
  if (n < 0n) throw new RangeError('square root of a negative integer');
  if (n < 2n) return n;
  let x = 1n << BigInt(Math.ceil(bigintBitLength(n) / 2));
  while (true) {
    const y = (x + n / x) >> 1n;
    if (y >= x) return x;
    x = y;
  }
}

/** True when a non-negative BigInt is a perfect square. */
export function isPerfectSquareBigInt(n) {
  if (n < 0n) return false;
  if (n < 2n) return true;
  const r = bigintSqrt(n);
  return r * r === n;
}

/** Floor of the k-th root of a non-negative BigInt (k >= 1). */
export function bigintNthRootFloor(n, k) {
  if (k < 1 || !Number.isInteger(k)) throw new RangeError('root degree must be a positive integer');
  if (n < 0n) throw new RangeError('even root of a negative integer');
  if (k === 1 || n < 2n) return n;
  if (k === 2) return bigintSqrt(n);
  if (k > bigintBitLength(n)) return 1n;
  let x = 1n << BigInt(Math.ceil(bigintBitLength(n) / k));
  const kBig = BigInt(k);
  const km1 = BigInt(k - 1);
  while (true) {
    const xPow = x ** km1;
    const y = (km1 * x + n / xPow) / kBig;
    if (y >= x) break;
    x = y;
  }
  // Correct any rounding drift from the Newton step.
  while ((x + 1n) ** kBig <= n) x += 1n;
  while (x ** kBig > n) x -= 1n;
  return x;
}

/** True when a non-negative BigInt is a perfect k-th power. */
export function isPerfectNthPowerBigInt(n, k) {
  if (n < 0n) return false;
  if (k === 1) return true;
  if (n < 2n) return true;
  const r = bigintNthRootFloor(n, k);
  return r ** BigInt(k) === n;
}

/**
 * Immutable exact rational number.
 * `n` is the BigInt numerator, `d` the positive BigInt denominator.
 */
export class Rational {
  constructor(numerator = 0n, denominator = 1n) {
    let n = typeof numerator === 'bigint' ? numerator : BigInt(numerator);
    let d = typeof denominator === 'bigint' ? denominator : BigInt(denominator);
    if (d === 0n) throw new DivisionByZeroError();
    if (d < 0n) {
      n = -n;
      d = -d;
    }
    if (n === 0n) {
      d = 1n;
    } else {
      const g = bigintGcd(n, d);
      if (g !== 1n) {
        n /= g;
        d /= g;
      }
    }
    this.n = n;
    this.d = d;
  }

  static from(numerator, denominator = 1n) {
    if (numerator instanceof Rational && (denominator === 1n || denominator === 1)) return numerator;
    return new Rational(numerator, denominator);
  }

  /** Exact decimal rational for a finite number, using its shortest decimal form. */
  static fromNumber(x) {
    if (typeof x === 'bigint') return new Rational(x, 1n);
    if (typeof x !== 'number' || !Number.isFinite(x)) {
      throw new NumericError('Cannot convert a non-finite number to an exact rational', 'ERR_NOT_FINITE');
    }
    if (x === 0) return Rational.ZERO;
    return Rational.parseDecimal(String(x));
  }

  /** Parse a decimal or scientific-notation literal exactly. */
  static parseDecimal(text) {
    if (typeof text !== 'string') throw new NumericError('Decimal literal must be a string', 'ERR_BAD_DECIMAL');
    const s = text.trim();
    const m = /^([+-]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))(?:[eE]([+-]?\d+))?$/.exec(s);
    if (!m) throw new NumericError(`Malformed decimal literal: ${text}`, 'ERR_BAD_DECIMAL');
    const sign = m[1] === '-' ? -1n : 1n;
    const intDigits = m[2] ?? '0';
    const fracDigits = m[3] ?? m[4] ?? '';
    const expPart = m[5] ? Number(m[5]) : 0;
    if (!Number.isFinite(expPart) || Math.abs(expPart) > MAX_DECIMAL_EXPONENT) {
      throw new NumericError('Decimal exponent is out of range', 'ERR_DECIMAL_RANGE');
    }
    let digits = (intDigits + fracDigits).replace(/^0+(?=\d)/, '');
    let exponent = expPart - fracDigits.length;
    if (/^0+$/.test(digits)) return Rational.ZERO;
    // Trim trailing zeros into the exponent to keep the fraction small.
    let end = digits.length;
    while (end > 0 && digits[end - 1] === '0') end -= 1;
    if (end < digits.length) {
      exponent += digits.length - end;
      digits = digits.slice(0, end);
    }
    const n = BigInt(digits) * sign;
    if (exponent >= 0) return new Rational(n * pow10(exponent), 1n);
    return new Rational(n, pow10(-exponent));
  }

  add(other) {
    const o = Rational.of(other);
    return new Rational(this.n * o.d + o.n * this.d, this.d * o.d);
  }

  sub(other) {
    const o = Rational.of(other);
    return new Rational(this.n * o.d - o.n * this.d, this.d * o.d);
  }

  mul(other) {
    const o = Rational.of(other);
    return new Rational(this.n * o.n, this.d * o.d);
  }

  div(other) {
    const o = Rational.of(other);
    if (o.n === 0n) throw new DivisionByZeroError();
    return new Rational(this.n * o.d, this.d * o.n);
  }

  neg() {
    return new Rational(-this.n, this.d);
  }

  abs() {
    return this.n < 0n ? new Rational(-this.n, this.d) : this;
  }

  inv() {
    if (this.n === 0n) throw new DivisionByZeroError();
    return new Rational(this.d, this.n);
  }

  /** Integer power; negative exponents are supported for non-zero values. */
  powInt(exponent) {
    let e = typeof exponent === 'bigint' ? exponent : BigInt(exponent);
    if (e === 0n) return Rational.ONE;
    if (e < 0n) return this.inv().powInt(-e);
    let result = Rational.ONE;
    let base = this;
    let k = e;
    while (k > 0n) {
      if (k & 1n) result = result.mul(base);
      k >>= 1n;
      if (k > 0n) base = base.mul(base);
    }
    return result;
  }

  compare(other) {
    const o = Rational.of(other);
    const diff = this.n * o.d - o.n * this.d;
    return diff < 0n ? -1 : diff > 0n ? 1 : 0;
  }

  equals(other) {
    if (!(other instanceof Rational)) {
      if (typeof other === 'bigint') return this.d === 1n && this.n === other;
      if (typeof other === 'number') {
        if (!Number.isFinite(other)) return false;
        try {
          return this.equals(Rational.fromNumber(other));
        } catch {
          return false;
        }
      }
      return false;
    }
    return this.n === other.n && this.d === other.d;
  }

  sign() {
    return this.n < 0n ? -1 : this.n > 0n ? 1 : 0;
  }

  isZero() {
    return this.n === 0n;
  }

  isInteger() {
    return this.d === 1n;
  }

  /** Exact square root when the rational is a non-negative rational square. */
  sqrtExact() {
    const sign = this.sign();
    if (sign < 0) return null;
    if (sign === 0) return Rational.ZERO;
    if (!isPerfectSquareBigInt(this.n) || !isPerfectSquareBigInt(this.d)) return null;
    return new Rational(bigintSqrt(this.n), bigintSqrt(this.d));
  }

  /** Exact k-th root when this rational is a perfect k-th power (k odd for negatives). */
  nthRootExact(k) {
    if (!Number.isInteger(k) || k < 1) throw new RangeError('root degree must be a positive integer');
    if (this.n === 0n) return Rational.ZERO;
    if (this.n < 0n) {
      if (k % 2 === 0) return null;
      const root = this.abs().nthRootExact(k);
      return root ? root.neg() : null;
    }
    if (!isPerfectNthPowerBigInt(this.n, k) || !isPerfectNthPowerBigInt(this.d, k)) return null;
    return new Rational(bigintNthRootFloor(this.n, k), bigintNthRootFloor(this.d, k));
  }

  /** Convert to the nearest double, avoiding intermediate BigInt overflow. */
  toNumber() {
    if (this.n === 0n) return 0;
    const neg = this.n < 0n;
    const n = neg ? -this.n : this.n;
    const d = this.d;
    if (n <= 9007199254740991n && d <= 9007199254740991n) {
      return Number(this.n) / Number(d);
    }
    const e = decimalExponent(n, d);
    if (e > 400) return neg ? -Infinity : Infinity;
    if (e < -400) return neg ? -0 : 0;
    // Produce 20 significant decimal digits and let Number parse the exponent.
    const scale = 20 - e;
    let num = n;
    let den = d;
    if (scale >= 0) num *= pow10(scale);
    else den *= pow10(-scale);
    let q = num / den;
    const rem = num % den;
    if (rem * 2n >= den) q += 1n;
    return Number(`${neg ? '-' : ''}${q.toString()}e${-scale}`);
  }

  toString() {
    return this.d === 1n ? this.n.toString() : `${this.n}/${this.d}`;
  }

  toJSON() {
    return { n: this.n.toString(), d: this.d.toString() };
  }

  static of(value) {
    if (value instanceof Rational) return value;
    if (typeof value === 'bigint') return new Rational(value, 1n);
    if (typeof value === 'number') return Rational.fromNumber(value);
    if (typeof value === 'string') return Rational.parseDecimal(value);
    throw new NumericError('Cannot convert value to a rational', 'ERR_BAD_RATIONAL');
  }
}

Rational.ZERO = new Rational(0n, 1n);
Rational.ONE = new Rational(1n, 1n);

/** Floor(log10(n/d)) for positive BigInts. */
export function decimalExponent(n, d) {
  let e = n.toString().length - d.toString().length;
  if (e >= 0) {
    if (n < d * pow10(e)) e -= 1;
  } else if (n * pow10(-e) < d) {
    e -= 1;
  }
  return e;
}

function roundQuotient(q, rem, divisor, mode) {
  if (rem === 0n) return q;
  const twice = rem * 2n;
  if (mode === 'truncate') return q;
  if (mode === 'half-up') return twice >= divisor ? q + 1n : q;
  if (mode === 'half-down') return twice > divisor ? q + 1n : q;
  if (mode === 'half-even') {
    if (twice > divisor) return q + 1n;
    if (twice < divisor) return q;
    return q % 2n === 1n ? q + 1n : q;
  }
  throw new RangeError(`Unknown rounding mode: ${mode}`);
}

function stripTrailingFractionZeros(s) {
  if (!s.includes('.')) return s;
  let out = s.replace(/0+$/, '');
  if (out.endsWith('.')) out = out.slice(0, -1);
  return out;
}

const NOTATIONS = new Set(['auto', 'normal', 'scientific', 'engineering']);
const ROUNDING_MODES = new Set(['half-up', 'half-even', 'half-down', 'truncate']);

/**
 * Format an exact rational as a decimal string.
 *
 * Options:
 *   precision   significant digits (1..1000, default 12)
 *   notation    'auto' | 'normal' | 'scientific' | 'engineering'
 *   rounding    'half-up' | 'half-even' | 'half-down' | 'truncate'
 *   stripTrailingZeros  default true
 */
export function formatRational(value, options = {}) {
  const r = Rational.of(value);
  const precision = options.precision ?? 12;
  if (!Number.isInteger(precision) || precision < 1 || precision > 1000) {
    throw new RangeError('precision must be an integer between 1 and 1000');
  }
  const notation = options.notation || 'auto';
  if (!NOTATIONS.has(notation)) throw new RangeError(`Unknown notation: ${notation}`);
  const rounding = options.rounding || 'half-up';
  if (!ROUNDING_MODES.has(rounding)) throw new RangeError(`Unknown rounding mode: ${rounding}`);
  const strip = options.stripTrailingZeros !== false;

  if (r.n === 0n) return '0';
  const neg = r.n < 0n;
  const n = neg ? -r.n : r.n;
  const d = r.d;

  let e = decimalExponent(n, d);
  let mode = notation;
  if (mode === 'auto') mode = e < -5 || e >= precision ? 'scientific' : 'normal';
  let expTarget = mode === 'normal' ? 0 : mode === 'engineering' ? Math.floor(e / 3) * 3 : e;

  let q = 0n;
  for (let iteration = 0; iteration < 6; iteration += 1) {
    const scale = precision - 1 - e;
    let num = n;
    let den = d;
    if (scale >= 0) num *= pow10(scale);
    else den *= pow10(-scale);
    let quotient = num / den;
    const remainder = num % den;
    quotient = roundQuotient(quotient, remainder, den, rounding);
    q = quotient;
    if (q < pow10(precision)) break;
    // Rounding carried into a new power of ten.
    e += 1;
    if (mode === 'scientific') expTarget = e;
    else if (mode === 'engineering') expTarget = Math.floor(e / 3) * 3;
    else expTarget = 0;
  }

  const digits = q.toString().padStart(precision, '0');
  let out;
  if (mode === 'scientific') {
    const mantissa = digits[0] + (precision > 1 ? '.' + digits.slice(1) : '');
    out = (strip ? stripTrailingFractionZeros(mantissa) : mantissa) + `e${e >= 0 ? '+' : '-'}${Math.abs(e)}`;
  } else if (mode === 'engineering') {
    const digitsBefore = e - expTarget + 1;
    let mantissa;
    if (digitsBefore >= precision) mantissa = digits + '0'.repeat(digitsBefore - precision);
    else mantissa = digits.slice(0, digitsBefore) + '.' + digits.slice(digitsBefore);
    out = (strip ? stripTrailingFractionZeros(mantissa) : mantissa) + `e${expTarget >= 0 ? '+' : '-'}${Math.abs(expTarget)}`;
  } else {
    const pointPos = e + 1;
    let fixed;
    if (pointPos <= 0) fixed = '0.' + '0'.repeat(-pointPos) + digits;
    else if (pointPos >= digits.length) fixed = digits + '0'.repeat(pointPos - digits.length);
    else fixed = digits.slice(0, pointPos) + '.' + digits.slice(pointPos);
    out = strip ? stripTrailingFractionZeros(fixed) : fixed;
  }
  return (neg ? '-' : '') + out;
}

/** Format a finite double through its shortest exact decimal representation. */
export function formatFloat(x, options = {}) {
  if (typeof x !== 'number') throw new TypeError('formatFloat expects a number');
  if (Number.isNaN(x)) return 'NaN';
  if (x === Infinity) return '∞';
  if (x === -Infinity) return '-∞';
  if (x === 0) return '0';
  return formatRational(Rational.fromNumber(x), options);
}

/**
 * Exact decimal representation of a rational whose denominator only has
 * factors 2 and 5 and whose decimal expansion fits in maxDigits places.
 * Returns null when the expansion does not terminate within the limit.
 */
export function terminatingDecimalString(value, maxDigits = 12) {
  const r = Rational.of(value);
  const neg = r.n < 0n;
  const absN = neg ? -r.n : r.n;
  let d = r.d;
  let twos = 0;
  let fives = 0;
  while (d % 2n === 0n) {
    d /= 2n;
    twos += 1;
  }
  while (d % 5n === 0n) {
    d /= 5n;
    fives += 1;
  }
  if (d !== 1n) return null;
  const places = Math.max(twos, fives);
  if (places === 0) return (neg ? '-' : '') + r.n.toString();
  if (places > maxDigits) return null;
  const scaled = (absN * pow10(places)) / r.d;
  const digits = scaled.toString().padStart(places + 1, '0');
  const intPart = digits.slice(0, digits.length - places);
  const fracPart = digits.slice(digits.length - places).replace(/0+$/, '');
  const body = fracPart ? `${intPart}.${fracPart}` : intPart;
  return (neg ? '-' : '') + body;
}

/** Format an exact rational as an improper (or optionally mixed) fraction. */
export function fractionString(value, options = {}) {
  const r = Rational.of(value);
  if (r.d === 1n) return r.n.toString();
  const neg = r.n < 0n;
  const n = neg ? -r.n : r.n;
  if (options.mixed && n > r.d) {
    const whole = n / r.d;
    const rem = n % r.d;
    return `${neg ? '-' : ''}${whole} ${rem}/${r.d}`;
  }
  return `${neg ? '-' : ''}${n}/${r.d}`;
}
