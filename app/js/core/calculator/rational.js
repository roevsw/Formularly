/**
 * Exact rational arithmetic on BigInt numerators and denominators.
 *
 * A `Rational` is immutable, always reduced to lowest terms with a positive
 * denominator, and canonicalises zero to 0/1. Every operation that can be
 * exact stays exact: nothing in this module converts through floating point.
 *
 * Usage:
 *   const a = Rational.fromString('1/3');
 *   const b = Rational.fromString('1/6');
 *   a.add(b).toString();            // '1/2'
 *   Rational.fromString('0.1').add(Rational.fromString('0.2')).toString(); // '3/10'
 */

import { CalcError, ErrorCodes, divisionByZero, invalidInput } from './errors.js';
import { normalizeRounding, roundingIncrement } from './rounding.js';

// ---------------------------------------------------------------------------
// BigInt helpers
// ---------------------------------------------------------------------------

/** Bit length of a non-negative BigInt (0 has length 0). */
export function bitLength(n) {
  if (typeof n !== 'bigint') n = BigInt(n);
  if (n < 0n) n = -n;
  if (n === 0n) return 0;
  return n.toString(2).length;
}

/** Absolute value of a BigInt. */
export function bigintAbs(n) {
  return n < 0n ? -n : n;
}

/** Binary greatest common divisor of two BigInts; always non-negative. */
export function bigintGcd(a, b) {
  a = a < 0n ? -a : a;
  b = b < 0n ? -b : b;
  if (a === 0n) return b;
  if (b === 0n) return a;
  let shift = 0n;
  while (((a | b) & 1n) === 0n) {
    a >>= 1n;
    b >>= 1n;
    shift += 1n;
  }
  while ((a & 1n) === 0n) a >>= 1n;
  do {
    while ((b & 1n) === 0n) b >>= 1n;
    if (a > b) {
      const t = a;
      a = b;
      b = t;
    }
    b -= a;
  } while (b !== 0n);
  return a << shift;
}

/** Least common multiple of two BigInts; 0 when either is 0. */
export function bigintLcm(a, b) {
  a = a < 0n ? -a : a;
  b = b < 0n ? -b : b;
  if (a === 0n || b === 0n) return 0n;
  return (a / bigintGcd(a, b)) * b;
}

/** Integer square root: floor(sqrt(n)) for n >= 0. */
export function bigintIsqrt(n) {
  if (n < 0n) throw new CalcError(ErrorCodes.DOMAIN_ERROR, 'Square root of a negative integer');
  if (n < 2n) return n;
  let x = 1n << BigInt((bitLength(n) + 1) >> 1);
  for (;;) {
    const y = (x + n / x) >> 1n;
    if (y >= x) return x;
    x = y;
  }
}

/**
 * Integer k-th root: floor(n ** (1/k)) for n >= 0, k >= 1.
 * Newton iteration from above, with a final exactness correction.
 */
export function bigintNthRoot(n, k) {
  if (typeof k !== 'number' || !Number.isInteger(k) || k < 1) {
    throw new CalcError(ErrorCodes.INVALID_INPUT, 'Root index must be a positive integer');
  }
  if (n < 0n) throw new CalcError(ErrorCodes.DOMAIN_ERROR, 'Even root of a negative integer');
  if (k === 1) return n;
  if (n < 2n) return n;
  const kb = BigInt(k);
  let x = 1n << BigInt(Math.ceil(bitLength(n) / k));
  for (;;) {
    const xToKMinus1 = x ** (kb - 1n);
    const y = ((kb - 1n) * x + n / xToKMinus1) / kb;
    if (y >= x) break;
    x = y;
  }
  // Correct any rounding drift so that x^k <= n < (x+1)^k.
  while (x ** kb > n) x -= 1n;
  while ((x + 1n) ** kb <= n) x += 1n;
  return x;
}

/** Integer power for a non-negative BigInt exponent. */
export function bigintPow(base, exponent) {
  let e = typeof exponent === 'bigint' ? exponent : BigInt(exponent);
  if (e < 0n) throw new CalcError(ErrorCodes.INVALID_INPUT, 'BigInt exponent must be non-negative');
  let b = base;
  let result = 1n;
  while (e > 0n) {
    if (e & 1n) result *= b;
    e >>= 1n;
    if (e > 0n) b *= b;
  }
  return result;
}

/** Exact factorial of a non-negative BigInt (product tree). */
export function bigintFactorial(n) {
  const N = toBigInt(n);
  if (N < 0n) throw new CalcError(ErrorCodes.DOMAIN_ERROR, 'Factorial is defined for non-negative integers');
  if (N < 2n) return 1n;
  if (N > 100000n) throw new CalcError(ErrorCodes.RANGE_ERROR, 'Factorial argument is too large', { max: 100000 });
  function product(lo, hi) {
    if (lo > hi) return 1n;
    if (lo === hi) return lo;
    const mid = (lo + hi) >> 1n;
    return product(lo, mid) * product(mid + 1n, hi);
  }
  return product(2n, N);
}

/** Exact binomial coefficient C(n, k); returns 0 for k > n. */
export function bigintBinomial(n, k) {
  const N = toBigInt(n);
  let K = toBigInt(k);
  if (N < 0n || K < 0n) throw new CalcError(ErrorCodes.DOMAIN_ERROR, 'Binomial coefficient requires non-negative integers');
  if (K > N) return 0n;
  if (K > N - K) K = N - K;
  let result = 1n;
  for (let i = 1n; i <= K; i += 1n) {
    result = (result * (N - K + i)) / i;
  }
  return result;
}

/** Exact falling factorial nPk = n! / (n-k)!; returns 0 for k > n. */
export function bigintPermutation(n, k) {
  const N = toBigInt(n);
  const K = toBigInt(k);
  if (N < 0n || K < 0n) throw new CalcError(ErrorCodes.DOMAIN_ERROR, 'Permutation requires non-negative integers');
  if (K > N) return 0n;
  let result = 1n;
  for (let i = 0n; i < K; i += 1n) result *= N - i;
  return result;
}

/** Coerce a safe integer number or integer string to BigInt. */
export function toBigInt(value, label = 'value') {
  if (typeof value === 'bigint') return value;
  if (typeof value === 'number') {
    if (!Number.isSafeInteger(value)) {
      throw new CalcError(ErrorCodes.NOT_INTEGER, `${label} must be an integer`, { value });
    }
    return BigInt(value);
  }
  if (typeof value === 'string') {
    const s = value.trim();
    if (!/^[+-]?\d+$/.test(s)) {
      throw new CalcError(ErrorCodes.INVALID_INPUT, `${label} must be an integer`, { value });
    }
    return BigInt(s);
  }
  throw new CalcError(ErrorCodes.INVALID_INPUT, `${label} must be an integer`, { value: String(value) });
}

/** Coerce a Rational, BigInt, safe integer number or integer string to Rational. */
export function toRational(value) {
  if (value instanceof Rational) return value;
  if (typeof value === 'bigint') return new Rational(value, 1n);
  if (typeof value === 'number') return new Rational(toBigInt(value), 1n);
  if (typeof value === 'string') return Rational.fromString(value);
  throw new CalcError(ErrorCodes.INVALID_INPUT, 'Expected a rational number', { value: String(value) });
}

// ---------------------------------------------------------------------------
// Parsing helpers
// ---------------------------------------------------------------------------

const DECIMAL_RE = /^([+-]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))(?:[eE]([+-]?\d+))?$/;

/**
 * Parse an exact decimal / scientific literal into { negative, digits, scale }.
 * `value = (-1)^negative * integer(digits) * 10^(-scale)` with no trailing zeros.
 */
export function parseDecimalParts(text) {
  const s = String(text).trim().replace(/\u2212/g, '-');
  const m = DECIMAL_RE.exec(s);
  if (!m) throw invalidInput(`Not a valid number: "${text}"`, { text });
  const negative = m[1] === '-';
  const intPart = m[2] ?? '';
  const fracPart = m[3] ?? m[4] ?? '';
  const exponent = m[5] ? Number(m[5]) : 0;
  if (!Number.isFinite(exponent) || Math.abs(exponent) > 1e15) {
    throw new CalcError(ErrorCodes.RANGE_ERROR, 'Exponent out of range', { text });
  }
  let digits = (intPart + fracPart).replace(/^0+(?=\d)/, '');
  let scale = fracPart.length - exponent;
  if (digits === '' || /^0+$/.test(digits)) return { negative: false, digits: '0', scale: 0 };
  const stripped = digits.replace(/0+$/, '');
  scale -= digits.length - stripped.length;
  digits = stripped;
  return { negative, digits, scale };
}

// ---------------------------------------------------------------------------
// Rational
// ---------------------------------------------------------------------------

export class Rational {
  /**
   * @param {bigint|number|string} numerator
   * @param {bigint|number|string} [denominator]
   */
  constructor(numerator, denominator = 1n) {
    let n = toBigInt(numerator, 'numerator');
    let d = toBigInt(denominator, 'denominator');
    if (d === 0n) throw divisionByZero();
    if (d < 0n) {
      n = -n;
      d = -d;
    }
    if (n === 0n) {
      this.n = 0n;
      this.d = 1n;
      return;
    }
    const g = bigintGcd(n < 0n ? -n : n, d);
    this.n = n / g;
    this.d = d / g;
  }

  // -- construction ---------------------------------------------------------

  static of(numerator, denominator = 1n) {
    return new Rational(numerator, denominator);
  }

  static fromInt(n) {
    return new Rational(toBigInt(n), 1n);
  }

  static fromBigInt(n) {
    return new Rational(toBigInt(n), 1n);
  }

  /**
   * Exact value of a JavaScript number, read through its shortest decimal
   * representation (so 0.1 becomes 1/10, not the binary approximation).
   */
  static fromNumber(x) {
    if (typeof x !== 'number' || !Number.isFinite(x)) {
      throw invalidInput('Expected a finite number', { value: String(x) });
    }
    if (Number.isInteger(x) && Math.abs(x) < 1e21) return new Rational(BigInt(x), 1n);
    return Rational.fromDecimalString(String(x));
  }

  /** Parse an exact decimal or scientific literal ("0.1", "-1.5e-3", "42"). */
  static fromDecimalString(text) {
    const { negative, digits, scale } = parseDecimalParts(text);
    if (digits === '0') return Rational.ZERO;
    let n = BigInt(digits);
    if (negative) n = -n;
    if (scale >= 0) return new Rational(n, 10n ** BigInt(scale));
    return new Rational(n * 10n ** BigInt(-scale), 1n);
  }

  /** Parse "a/b", an integer, or a decimal/scientific literal. */
  static fromString(text) {
    if (text instanceof Rational) return text;
    const s = String(text).trim().replace(/\u2212/g, '-');
    if (s === '') throw invalidInput('Empty number');
    const slash = s.indexOf('/');
    if (slash >= 0) {
      const numText = s.slice(0, slash).trim();
      const denText = s.slice(slash + 1).trim();
      if (numText === '' || denText === '') throw invalidInput(`Not a valid fraction: "${text}"`, { text });
      return new Rational(toBigInt(numText, 'numerator'), toBigInt(denText, 'denominator'));
    }
    if (/^[+-]?\d+$/.test(s)) return new Rational(BigInt(s), 1n);
    return Rational.fromDecimalString(s);
  }

  static fromJSON(json) {
    if (!json || typeof json !== 'object') throw invalidInput('Invalid rational JSON');
    return new Rational(BigInt(json.n), BigInt(json.d ?? 1));
  }

  // -- queries --------------------------------------------------------------

  isZero() { return this.n === 0n; }
  isOne() { return this.n === 1n && this.d === 1n; }
  isInteger() { return this.d === 1n; }
  isNegative() { return this.n < 0n; }
  isPositive() { return this.n > 0n; }
  /** @returns {-1|0|1} */
  sign() { return this.n === 0n ? 0 : this.n < 0n ? -1 : 1; }

  // -- arithmetic -----------------------------------------------------------

  add(other) {
    const o = toRational(other);
    if (o.n === 0n) return this;
    if (this.n === 0n) return o;
    const g = bigintGcd(this.d, o.d);
    const d1 = this.d / g;
    const d2 = o.d / g;
    const n = this.n * d2 + o.n * d1;
    const g2 = bigintGcd(n < 0n ? -n : n, g);
    return new Rational(n / g2, (d1 * o.d) / g2);
  }

  sub(other) {
    return this.add(toRational(other).neg());
  }

  mul(other) {
    const o = toRational(other);
    if (this.n === 0n || o.n === 0n) return Rational.ZERO;
    const g1 = bigintGcd(this.n < 0n ? -this.n : this.n, o.d);
    const g2 = bigintGcd(o.n < 0n ? -o.n : o.n, this.d);
    return new Rational((this.n / g1) * (o.n / g2), (this.d / g2) * (o.d / g1));
  }

  div(other) {
    const o = toRational(other);
    if (o.n === 0n) throw divisionByZero();
    return this.mul(o.inv());
  }

  neg() {
    if (this.n === 0n) return Rational.ZERO;
    return new Rational(-this.n, this.d);
  }

  abs() {
    return this.n < 0n ? new Rational(-this.n, this.d) : this;
  }

  inv() {
    if (this.n === 0n) throw divisionByZero();
    return new Rational(this.d, this.n);
  }

  /**
   * Integer power. 0^0 is 1 (the combinatorial convention); negative
   * exponents are allowed for non-zero bases.
   * @param {bigint|number} exponent
   */
  pow(exponent) {
    const e = toBigInt(exponent, 'exponent');
    if (e === 0n) return Rational.ONE;
    if (this.n === 0n) {
      if (e < 0n) throw divisionByZero();
      return Rational.ZERO;
    }
    if (e < 0n) return this.inv().pow(-e);
    return new Rational(bigintPow(this.n, e), bigintPow(this.d, e));
  }

  // -- integer rounding -----------------------------------------------------

  /** @returns {bigint} greatest integer <= this */
  floor() {
    const q = this.n / this.d;
    return this.n % this.d < 0n ? q - 1n : q;
  }

  /** @returns {bigint} least integer >= this */
  ceil() {
    const q = this.n / this.d;
    return this.n % this.d > 0n ? q + 1n : q;
  }

  /** @returns {bigint} truncation toward zero */
  trunc() {
    return this.n / this.d;
  }

  /**
   * Round to an integer using the requested rounding mode.
   * @param {string} [mode]  see rounding.js
   * @returns {bigint}
   */
  round(mode = 'half-even') {
    normalizeRounding(mode);
    const q = this.n / this.d;
    const r = this.n % this.d;
    if (r === 0n) return q;
    const sign = this.n < 0n ? -1 : 1;
    const absR = r < 0n ? -r : r;
    const twice = absR * 2n;
    const cmpHalf = twice > this.d ? 1 : twice < this.d ? -1 : 0;
    const lastDigit = Number((q < 0n ? -q : q) % 2n);
    const inc = roundingIncrement(mode, { sign, cmpHalf, anyRemainder: true, lastDigit });
    return inc ? q + BigInt(sign) : q;
  }

  /** Floor modulus: result has the sign of `other` (Python `%`). */
  mod(other) {
    const o = toRational(other);
    if (o.n === 0n) throw divisionByZero();
    const q = this.div(o).floor();
    return this.sub(o.mul(q));
  }

  /** Truncated remainder: result has the sign of this value (C `%`). */
  rem(other) {
    const o = toRational(other);
    if (o.n === 0n) throw divisionByZero();
    const q = this.div(o).trunc();
    return this.sub(o.mul(q));
  }

  // -- integer relations ----------------------------------------------------

  gcd(other) {
    const o = toRational(other);
    const num = bigintGcd(this.n, o.n);
    const den = bigintLcm(this.d, o.d);
    return new Rational(num, den);
  }

  lcm(other) {
    const o = toRational(other);
    if (this.n === 0n || o.n === 0n) return Rational.ZERO;
    const num = bigintLcm(this.n, o.n);
    const den = bigintGcd(this.d, o.d);
    return new Rational(num, den);
  }

  // -- exact roots ----------------------------------------------------------

  /** Exact square root when both parts are perfect squares, otherwise null. */
  sqrtExact() {
    if (this.n < 0n) return null;
    const rn = bigintIsqrt(this.n);
    if (rn * rn !== this.n) return null;
    const rd = bigintIsqrt(this.d);
    if (rd * rd !== this.d) return null;
    return new Rational(rn, rd);
  }

  /** Exact k-th root when it exists as a rational, otherwise null. */
  nthRootExact(k) {
    if (typeof k !== 'number' || !Number.isInteger(k) || k < 1) {
      throw new CalcError(ErrorCodes.INVALID_INPUT, 'Root index must be a positive integer');
    }
    if (k === 1) return this;
    if (this.n === 0n) return Rational.ZERO;
    if (this.n < 0n && k % 2 === 0) return null;
    const sign = this.n < 0n ? -1n : 1n;
    const an = this.n < 0n ? -this.n : this.n;
    const rn = bigintNthRoot(an, k);
    if (rn ** BigInt(k) !== an) return null;
    const rd = bigintNthRoot(this.d, k);
    if (rd ** BigInt(k) !== this.d) return null;
    return new Rational(sign * rn, rd);
  }

  // -- comparison -----------------------------------------------------------

  cmp(other) {
    const o = toRational(other);
    if (this.d === o.d) return this.n > o.n ? 1 : this.n < o.n ? -1 : 0;
    const lhs = this.n * o.d;
    const rhs = o.n * this.d;
    return lhs > rhs ? 1 : lhs < rhs ? -1 : 0;
  }

  eq(other) { return this.cmp(other) === 0; }
  lt(other) { return this.cmp(other) < 0; }
  lte(other) { return this.cmp(other) <= 0; }
  gt(other) { return this.cmp(other) > 0; }
  gte(other) { return this.cmp(other) >= 0; }

  // -- conversions ----------------------------------------------------------

  /** Nearest JavaScript number (within one ulp for representable magnitudes). */
  toNumber() {
    if (this.n === 0n) return 0;
    const neg = this.n < 0n;
    const a = neg ? -this.n : this.n;
    const b = this.d;
    const diff = bitLength(a) - bitLength(b);
    if (diff > 1025) return neg ? -Infinity : Infinity;
    if (diff < -1080) return neg ? -0 : 0;
    const e10 = Math.floor(diff * 0.3010299956639812);
    if (e10 > 309) return neg ? -Infinity : Infinity;
    if (e10 < -330) return neg ? -0 : 0;
    const shift = 25 - e10;
    let q;
    if (shift >= 0) q = (a * 10n ** BigInt(shift)) / b;
    else q = a / (b * 10n ** BigInt(-shift));
    const str = `${neg ? '-' : ''}${q.toString()}e${e10 - 25}`;
    return Number(str);
  }

  /** Canonical exact string: "n" for integers, "n/d" otherwise. */
  toString() {
    return this.d === 1n ? this.n.toString() : `${this.n}/${this.d}`;
  }

  toFractionString() {
    return this.toString();
  }

  /** Mixed-number text such as "-1 1/2" (fractions with |value| < 1 stay plain). */
  toMixedString() {
    if (this.d === 1n) return this.n.toString();
    const negative = this.n < 0n;
    const a = negative ? -this.n : this.n;
    const whole = a / this.d;
    const rem = a % this.d;
    if (whole === 0n) return `${negative ? '-' : ''}${rem}/${this.d}`;
    return `${negative ? '-' : ''}${whole} ${rem}/${this.d}`;
  }

  /** Continued-fraction terms [a0; a1, a2, ...]. */
  continuedFraction(maxTerms = 64) {
    const terms = [];
    let x = this;
    for (let i = 0; i < maxTerms; i += 1) {
      const a = x.floor();
      terms.push(a);
      const rem = x.sub(a);
      if (rem.n === 0n) break;
      x = rem.inv();
    }
    return terms;
  }

  static fromContinuedFraction(terms) {
    if (!Array.isArray(terms) || terms.length === 0) throw invalidInput('Continued fraction needs at least one term');
    let acc = new Rational(toBigInt(terms[terms.length - 1]), 1n);
    for (let i = terms.length - 2; i >= 0; i -= 1) {
      acc = acc.inv().add(toBigInt(terms[i]));
    }
    return acc;
  }

  toJSON() {
    return { n: this.n.toString(), d: this.d.toString() };
  }

  /** Stable map key for memoisation. */
  key() {
    return `${this.n}/${this.d}`;
  }
}

Rational.ZERO = new Rational(0n, 1n);
Rational.ONE = new Rational(1n, 1n);
Rational.NEG_ONE = new Rational(-1n, 1n);
Rational.TWO = new Rational(2n, 1n);
Rational.HALF = new Rational(1n, 2n);
Rational.TEN = new Rational(10n, 1n);

export const ZERO = Rational.ZERO;
export const ONE = Rational.ONE;
export const NEG_ONE = Rational.NEG_ONE;
export const TWO = Rational.TWO;
export const HALF = Rational.HALF;
export const TEN = Rational.TEN;

/** Convenience: reduce a pair of BigInts. */
export function rational(n, d = 1n) {
  return new Rational(n, d);
}

export default Rational;
