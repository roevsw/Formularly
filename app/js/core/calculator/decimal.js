/**
 * Arbitrary-precision decimal arithmetic and elementary functions.
 *
 * A `Decimal` is an immutable finite decimal: (-1)^sign * coeff * 10^exp with
 * a non-negative BigInt coefficient carrying no trailing zeros. The
 * representation is canonical, so structural equality is value equality.
 *
 * `DecimalContext` fixes the working precision (significant decimal digits),
 * the rounding mode and the number of guard digits used by transcendental
 * functions. Add/subtract/multiply/divide/square-root/integer-power are
 * correctly rounded to the context precision; exp/ln/trig/inverse/hyperbolic
 * functions are evaluated at precision + guardDigits and rounded once at the
 * end, so the last digit is reliable to within the guard margin.
 *
 * Nothing here uses floating point for arithmetic; only exponent bookkeeping
 * and loop bounds touch JavaScript numbers.
 */

import { CalcError, ErrorCodes, divisionByZero } from './errors.js';
import { normalizeRounding, roundingIncrement } from './rounding.js';
import { Rational, bigintIsqrt, bigintNthRoot, bigintPow, parseDecimalParts } from './rational.js';

export const MAX_EXPONENT = 1e15;

// ---------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------

const POW10_SMALL = [1n];
/** 10^n as a BigInt for non-negative integer n. */
export function pow10(n) {
  if (!Number.isInteger(n) || n < 0) throw new CalcError(ErrorCodes.INTERNAL, 'pow10 expects a non-negative integer');
  if (n < 64) {
    while (POW10_SMALL.length <= n) POW10_SMALL.push(POW10_SMALL[POW10_SMALL.length - 1] * 10n);
    return POW10_SMALL[n];
  }
  return 10n ** BigInt(n);
}

/** Digits in a non-negative BigInt (zero counts as one digit). */
export function digitCount(n) {
  return n === 0n ? 1 : n.toString().length;
}

/** Compare coeffA * 10^expA with coeffB * 10^expB for non-negative coefficients. */
function compareScaled(coeffA, expA, coeffB, expB) {
  if (coeffA === 0n) return coeffB === 0n ? 0 : -1;
  if (coeffB === 0n) return 1;
  const oa = expA + digitCount(coeffA) - 1;
  const ob = expB + digitCount(coeffB) - 1;
  if (oa !== ob) return oa > ob ? 1 : -1;
  if (expA === expB) return coeffA > coeffB ? 1 : coeffA < coeffB ? -1 : 0;
  if (expA > expB) {
    const lhs = coeffA * pow10(expA - expB);
    return lhs > coeffB ? 1 : lhs < coeffB ? -1 : 0;
  }
  const rhs = coeffB * pow10(expB - expA);
  return coeffA > rhs ? 1 : coeffA < rhs ? -1 : 0;
}

// ---------------------------------------------------------------------------
// Decimal
// ---------------------------------------------------------------------------

export class Decimal {
  /**
   * Low-level constructor. Prefer the named factories below.
   * @param {1|-1} sign
   * @param {bigint} coeff  non-negative coefficient
   * @param {number} [exp]  power of ten
   */
  constructor(sign, coeff, exp = 0) {
    if (typeof coeff !== 'bigint') coeff = BigInt(coeff);
    if (!Number.isInteger(exp)) throw new CalcError(ErrorCodes.INTERNAL, 'Decimal exponent must be an integer');
    if (coeff < 0n) {
      sign = -sign;
      coeff = -coeff;
    }
    if (coeff === 0n) {
      this.sign = 1;
      this.coeff = 0n;
      this.exp = 0;
      this.size = 1;
      return;
    }
    let e = exp;
    const s = coeff.toString();
    let end = s.length;
    while (end > 1 && s.charCodeAt(end - 1) === 48) end -= 1;
    if (end !== s.length) {
      e += s.length - end;
      coeff = BigInt(s.slice(0, end));
    }
    this.sign = sign < 0 ? -1 : 1;
    this.coeff = coeff;
    this.exp = e;
    this.size = end;
    Object.freeze(this);
  }

  static fromBigInt(n) {
    if (typeof n !== 'bigint') n = BigInt(n);
    return new Decimal(n < 0n ? -1 : 1, n < 0n ? -n : n, 0);
  }

  static fromInt(n) {
    if (!Number.isSafeInteger(n)) {
      throw new CalcError(ErrorCodes.INVALID_INPUT, 'Expected a safe integer', { value: String(n) });
    }
    return new Decimal(n < 0 ? -1 : 1, BigInt(n < 0 ? -n : n), 0);
  }

  static fromNumber(x) {
    if (typeof x !== 'number' || !Number.isFinite(x)) {
      throw new CalcError(ErrorCodes.INVALID_INPUT, 'Expected a finite number', { value: String(x) });
    }
    if (Number.isInteger(x) && Math.abs(x) < 1e21) return Decimal.fromInt(x);
    return Decimal.fromString(String(x));
  }

  static fromString(text) {
    const { negative, digits, scale } = parseDecimalParts(text);
    if (digits === '0') return Decimal.ZERO;
    if (scale < -MAX_EXPONENT || scale > MAX_EXPONENT) {
      throw new CalcError(ErrorCodes.RANGE_ERROR, 'Number exponent out of range', { text: String(text) });
    }
    return new Decimal(negative ? -1 : 1, BigInt(digits), -scale);
  }

  /**
   * Correctly round an exact rational to `precision` significant digits.
   */
  static fromRational(r, precision = 20, rounding = 'half-even') {
    const rat = r instanceof Rational ? r : Rational.fromString(String(r));
    if (rat.n === 0n) return Decimal.ZERO;
    return divideToPrecision(rat.n < 0n ? -1 : 1, rat.n < 0n ? -rat.n : rat.n, rat.d, 0, precision, normalizeRounding(rounding));
  }

  static fromJSON(json) {
    if (!json || typeof json !== 'object') throw new CalcError(ErrorCodes.INVALID_INPUT, 'Invalid decimal JSON');
    return new Decimal(Number(json.sign) < 0 ? -1 : 1, BigInt(json.coeff), Number(json.exp));
  }

  // -- queries --------------------------------------------------------------

  isZero() { return this.coeff === 0n; }
  isNegative() { return this.sign < 0 && this.coeff !== 0n; }
  isPositive() { return this.sign > 0 && this.coeff !== 0n; }
  signum() { return this.coeff === 0n ? 0 : this.sign; }
  isInteger() { return this.exp >= 0; }
  digitCount() { return this.size; }

  /** floor(log10(|x|)) for non-zero values; -Infinity for zero. */
  order() {
    return this.coeff === 0n ? -Infinity : this.exp + this.size - 1;
  }

  neg() { return this.coeff === 0n ? Decimal.ZERO : new Decimal(-this.sign, this.coeff, this.exp); }
  abs() { return this.sign < 0 ? new Decimal(1, this.coeff, this.exp) : this; }

  withExponentShift(k) {
    if (this.coeff === 0n || k === 0) return this;
    const e = this.exp + k;
    if (!Number.isFinite(e) || Math.abs(e) > MAX_EXPONENT) {
      throw new CalcError(ErrorCodes.OVERFLOW, 'Decimal exponent out of range', { exponent: e });
    }
    return new Decimal(this.sign, this.coeff, e);
  }

  // -- comparison -----------------------------------------------------------

  _cmpMagnitude(o) {
    const oa = this.exp + this.size;
    const ob = o.exp + o.size;
    if (oa !== ob) return oa > ob ? 1 : -1;
    if (this.exp === o.exp) return this.coeff > o.coeff ? 1 : this.coeff < o.coeff ? -1 : 0;
    return compareScaled(this.coeff, this.exp, o.coeff, o.exp);
  }

  cmp(o) {
    if (this.coeff === 0n) return o.coeff === 0n ? 0 : -o.sign;
    if (o.coeff === 0n) return this.sign;
    if (this.sign !== o.sign) return this.sign < o.sign ? -1 : 1;
    const m = this._cmpMagnitude(o);
    return this.sign > 0 ? m : -m;
  }

  eq(o) { return this.sign === o.sign && this.coeff === o.coeff && this.exp === o.exp; }
  lt(o) { return this.cmp(o) < 0; }
  lte(o) { return this.cmp(o) <= 0; }
  gt(o) { return this.cmp(o) > 0; }
  gte(o) { return this.cmp(o) >= 0; }

  // -- integer conversion ---------------------------------------------------

  /** Exact BigInt value, or null when the value is not an integer or is too large. */
  toBigIntExact() {
    if (this.coeff === 0n) return 0n;
    if (this.exp < 0) return null;
    if (this.exp > 100000) return null;
    const mag = this.coeff * pow10(this.exp);
    return this.sign < 0 ? -mag : mag;
  }

  floorBigInt() {
    if (this.coeff === 0n) return 0n;
    if (this.exp >= 0) {
      if (this.exp > 100000) throw new CalcError(ErrorCodes.RANGE_ERROR, 'Number too large to convert to an integer');
      const mag = this.coeff * pow10(this.exp);
      return this.sign < 0 ? -mag : mag;
    }
    if (-this.exp > 100000) return this.sign < 0 ? -1n : 0n;
    const q = this.coeff / pow10(-this.exp);
    const r = this.coeff % pow10(-this.exp);
    if (this.sign < 0) return r === 0n ? -q : -q - 1n;
    return q;
  }

  ceilBigInt() {
    if (this.coeff === 0n) return 0n;
    if (this.exp >= 0) return this.floorBigInt();
    const f = this.floorBigInt();
    const isInt = this.exp >= 0 || this.coeff % pow10(-this.exp) === 0n;
    return isInt ? f : f + 1n;
  }

  truncBigInt() {
    if (this.coeff === 0n) return 0n;
    if (this.exp >= 0) return this.floorBigInt();
    if (-this.exp > 100000) return 0n;
    const q = this.coeff / pow10(-this.exp);
    return this.sign < 0 ? -q : q;
  }

  roundToBigInt(mode = 'half-even') {
    normalizeRounding(mode);
    if (this.coeff === 0n) return 0n;
    if (this.exp >= 0) return this.floorBigInt();
    if (-this.exp > 100000) {
      const minus = this.sign < 0;
      const incModes = mode === 'up' || (mode === 'ceiling' && !minus) || (mode === 'floor' && minus);
      return incModes ? (minus ? -1n : 1n) : 0n;
    }
    const p = pow10(-this.exp);
    const q = this.coeff / p;
    const r = this.coeff % p;
    if (r === 0n) return this.sign < 0 ? -q : q;
    const twice = r * 2n;
    const cmpHalf = twice > p ? 1 : twice < p ? -1 : 0;
    const lastDigit = Number(q % 2n);
    const inc = roundingIncrement(mode, { sign: this.sign, cmpHalf, anyRemainder: true, lastDigit });
    const mag = inc ? q + 1n : q;
    return this.sign < 0 ? -mag : mag;
  }

  // -- conversions ----------------------------------------------------------

  toNumber() {
    if (this.coeff === 0n) return 0;
    const s = this.coeff.toString();
    const keep = s.length <= 17 ? s : s.slice(0, 17);
    const shift = this.exp + (s.length - keep.length);
    return Number(`${this.sign < 0 ? '-' : ''}${keep}e${shift}`);
  }

  toRational() {
    if (this.coeff === 0n) return Rational.ZERO;
    const n = this.sign < 0 ? -this.coeff : this.coeff;
    if (this.exp >= 0) {
      if (this.exp > 100000) throw new CalcError(ErrorCodes.RANGE_ERROR, 'Number too large to convert to a rational');
      return new Rational(n * pow10(this.exp), 1n);
    }
    if (-this.exp > 100000) throw new CalcError(ErrorCodes.RANGE_ERROR, 'Number too small to convert to a rational');
    return new Rational(n, pow10(-this.exp));
  }

  /** Exact plain decimal string when compact, otherwise scientific notation. */
  toString() {
    if (this.coeff === 0n) return '0';
    const s = this.coeff.toString();
    const sign = this.sign < 0 ? '-' : '';
    if (this.exp >= 0) {
      if (this.exp <= 1000) return sign + s + '0'.repeat(this.exp);
      return `${sign}${s[0]}${s.length > 1 ? `.${s.slice(1)}` : ''}e+${this.exp + s.length - 1}`;
    }
    const point = s.length + this.exp;
    if (point > 0) return `${sign}${s.slice(0, point)}.${s.slice(point)}`;
    if (s.length - point <= 1000) return `${sign}0.${'0'.repeat(-point)}${s}`;
    return `${sign}${s[0]}${s.length > 1 ? `.${s.slice(1)}` : ''}e${this.exp + s.length - 1}`;
  }

  toJSON() {
    return { sign: this.sign, coeff: this.coeff.toString(), exp: this.exp };
  }
}

Decimal.ZERO = new Decimal(1, 0n, 0);
Decimal.ONE = new Decimal(1, 1n, 0);
Decimal.TWO = new Decimal(1, 2n, 0);
Decimal.HALF = new Decimal(1, 5n, -1);
Decimal.TEN = new Decimal(1, 1n, 1);
Decimal.NEG_ONE = new Decimal(-1, 1n, 0);

const ZERO = Decimal.ZERO;
const ONE = Decimal.ONE;
const TWO = Decimal.TWO;
const NEG_ONE = Decimal.NEG_ONE;

// ---------------------------------------------------------------------------
// Rounding and correctly rounded operations
// ---------------------------------------------------------------------------

/**
 * Round sign * (kept * 10^exp + tail) to `precision` significant digits.
 *
 * `tail` is either zero (tailSign === 0) or a non-zero quantity with the
 * given sign and magnitude strictly smaller than 10^exp. When a non-zero tail
 * is supplied, `kept` must carry at least precision + 1 digits so that the
 * tail only influences the rounding decision.
 */
export function roundRaw(sign, kept, exp, tailSign, precision, rounding) {
  if (!Number.isInteger(precision) || precision < 1) {
    throw new CalcError(ErrorCodes.INVALID_PRECISION, 'Precision must be a positive integer', { precision });
  }
  const mode = normalizeRounding(rounding);
  if (kept === 0n) {
    if (tailSign === 0) return ZERO;
    const inc = mode === 'up' || (mode === 'ceiling' && sign > 0) || (mode === 'floor' && sign < 0);
    return inc ? new Decimal(sign, 1n, exp) : ZERO;
  }
  const L = digitCount(kept);
  if (L <= precision) {
    if (tailSign === 0) return new Decimal(sign, kept, exp);
    throw new CalcError(ErrorCodes.INTERNAL, 'roundRaw needs at least precision + 1 digits with a non-zero tail');
  }
  const d = L - precision;
  const p10 = pow10(d);
  const high = kept / p10;
  const dropped = kept % p10;
  const expOut = exp + d;
  if (dropped === 0n && tailSign < 0) {
    // |value| lies strictly between the predecessor of `high` and `high`,
    // so the two rounding neighbours are predecessor(high) and high.
    const goDown = mode === 'down' || mode === 'trunc'
      || (mode === 'floor' && sign > 0)
      || (mode === 'ceiling' && sign < 0);
    if (!goDown) return new Decimal(sign, high, expOut);
    if (high === pow10(precision - 1)) {
      return new Decimal(sign, pow10(precision) - 1n, expOut - 1);
    }
    return new Decimal(sign, high - 1n, expOut);
  }
  const half = 5n * pow10(d - 1);
  let cmpHalf;
  if (dropped > half) cmpHalf = 1;
  else if (dropped < half) cmpHalf = -1;
  else cmpHalf = tailSign;
  const anyRemainder = dropped !== 0n || tailSign !== 0;
  const lastDigit = Number(high % 2n);
  const inc = roundingIncrement(mode, { sign, cmpHalf, anyRemainder, lastDigit });
  return new Decimal(sign, high + (inc ? 1n : 0n), expOut);
}

/** Round a Decimal to `precision` significant digits. */
export function roundDecimal(value, precision, rounding = 'half-even') {
  return roundRaw(value.sign, value.coeff, value.exp, 0, precision, rounding);
}

function divideToPrecision(sign, A, B, expDiff, precision, rounding) {
  // Value is sign * (A / B) * 10^expDiff with A, B > 0.
  const da = digitCount(A);
  const db = digitCount(B);
  let s = precision + 1 + db - da;
  let Q;
  let R;
  for (;;) {
    if (s >= 0) {
      const num = A * pow10(s);
      Q = num / B;
      R = num % B;
    } else {
      const den = B * pow10(-s);
      Q = A / den;
      R = A % den;
    }
    const qd = digitCount(Q);
    if (qd === precision + 1) break;
    if (qd > precision + 1) { s -= 1; continue; }
    // qd < precision + 1: only possible for precision 1 edge after decrement
    s += 1;
  }
  return roundRaw(sign, Q, expDiff - s, R !== 0n ? 1 : 0, precision, rounding);
}

function sqrtToPrecision(a, precision, rounding) {
  let C = a.coeff;
  let E = a.exp;
  if (E % 2 !== 0) {
    C *= 10n;
    E -= 1;
  }
  const L = digitCount(C);
  const rootDigits = Math.ceil(L / 2);
  const k = Math.max(0, precision + 2 - rootDigits);
  const X = C * pow10(2 * k);
  const root = bigintIsqrt(X);
  const tail = root * root === X ? 0 : 1;
  return roundRaw(1, root, E / 2 - k, tail, precision, rounding);
}

function nthRootToPrecision(a, n, precision, rounding) {
  if (a.coeff === 0n) return ZERO;
  const sign = a.sign < 0 ? -1 : 1;
  if (sign < 0 && n % 2 === 0) {
    throw new CalcError(ErrorCodes.DOMAIN_ERROR, 'Even root of a negative number is not real');
  }
  let C = a.coeff;
  let E = a.exp;
  const rem = ((E % n) + n) % n;
  if (rem !== 0) {
    C *= pow10(n - rem);
    E -= n - rem;
  }
  const L = digitCount(C);
  const rootDigits = Math.ceil(L / n);
  const k = Math.max(0, precision + 2 - rootDigits);
  const X = C * pow10(n * k);
  const root = bigintNthRoot(X, n);
  const tail = bigintPow(root, BigInt(n)) === X ? 0 : 1;
  return roundRaw(sign, root, E / n - k, tail, precision, rounding);
}

function exactAddToPrecision(a, b, precision, rounding) {
  const m = Math.min(a.exp, b.exp);
  const ca = a.coeff * pow10(a.exp - m);
  const cb = b.coeff * pow10(b.exp - m);
  if (a.sign === b.sign) {
    return roundRaw(a.sign, ca + cb, m, 0, precision, rounding);
  }
  if (ca === cb) return ZERO;
  if (ca > cb) return roundRaw(a.sign, ca - cb, m, 0, precision, rounding);
  return roundRaw(b.sign, cb - ca, m, 0, precision, rounding);
}

function addToPrecision(a, b, precision, rounding) {
  if (a.coeff === 0n) return roundDecimal(b, precision, rounding);
  if (b.coeff === 0n) return roundDecimal(a, precision, rounding);
  const c = a._cmpMagnitude(b);
  if (c === 0) {
    if (a.sign !== b.sign) return ZERO;
    return roundRaw(a.sign, a.coeff * 2n, a.exp, 0, precision, rounding);
  }
  let big = a;
  let small = b;
  if (c < 0) { big = b; small = a; }
  const opposite = big.sign !== small.sign;
  const shift = Math.abs(big.exp - small.exp);
  const EXACT_LIMIT = 100000;
  const HARD_LIMIT = 2000000;
  if (shift <= EXACT_LIMIT) {
    return exactAddToPrecision(big, small, precision, rounding);
  }
  // Sticky path: keep p + 3 leading digits of the larger operand and summarise
  // everything below them by a signed infinitesimal.
  const L = big.size;
  const smallOrder = small.exp + small.size - 1;
  const Kmax = big.exp + L - (smallOrder + 1);
  if (Kmax < precision + 3) {
    if (shift <= HARD_LIMIT) return exactAddToPrecision(big, small, precision, rounding);
    throw new CalcError(ErrorCodes.RANGE_ERROR, 'Operands are too far apart to subtract at this precision', { gap: shift });
  }
  const K = precision + 3;
  let hi;
  let lo;
  if (L <= K) {
    hi = big.coeff * pow10(K - L);
    lo = 0n;
  } else {
    const cut = pow10(L - K);
    hi = big.coeff / cut;
    lo = big.coeff % cut;
  }
  const eA = big.exp + L - K;
  let tailSign = 1;
  if (opposite) {
    const cmp = lo === 0n ? -1 : compareScaled(lo, big.exp, small.coeff, small.exp);
    tailSign = cmp > 0 ? 1 : cmp < 0 ? -1 : 0;
  }
  return roundRaw(big.sign, hi, eA, tailSign, precision, rounding);
}

function multiplyToPrecision(a, b, precision, rounding) {
  if (a.coeff === 0n || b.coeff === 0n) return ZERO;
  const e = a.exp + b.exp;
  if (Math.abs(e) > MAX_EXPONENT + 10) {
    throw new CalcError(e > 0 ? ErrorCodes.OVERFLOW : ErrorCodes.UNDERFLOW, 'Decimal exponent out of range');
  }
  return roundRaw(a.sign * b.sign, a.coeff * b.coeff, e, 0, precision, rounding);
}

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const constantCache = { pi: null, e: null, ln2: null, ln10: null };

function cachedConstant(name, needed, compute) {
  const entry = constantCache[name];
  if (entry && entry.precision >= needed) return entry.value;
  const value = compute(needed + 16);
  constantCache[name] = { precision: needed + 8, value };
  return value;
}

function rawContext(precision) {
  return new DecimalContext({ precision, rounding: 'half-even', guardDigits: 0 });
}

/** pi computed with the Gauss-Legendre AGM iteration (quadratic convergence). */
function computePi(W) {
  const work = rawContext(W + 12);
  let a = ONE;
  let b = work.div(ONE, work.sqrt(TWO));
  let t = new Decimal(1, 25n, -2);
  let p = ONE;
  for (let i = 0; i < 80; i += 1) {
    const an = work.div(work.add(a, b), TWO);
    const bn = work.sqrt(work.mul(a, b));
    const diff = work.sub(a, an);
    t = work.sub(t, work.mul(p, work.mul(diff, diff)));
    p = work.mul(p, TWO);
    a = an;
    b = bn;
    const gap = work.sub(a, b).abs();
    if (gap.isZero() || gap.order() < -(work.precision + 2)) break;
  }
  const sum = work.add(a, b);
  return work.div(work.mul(sum, sum), work.mul(Decimal.fromInt(4), t));
}

function computeE(W) {
  const work = rawContext(W + 12);
  let sum = ONE;
  let term = ONE;
  for (let k = 1; k < 10 * work.precision + 100; k += 1) {
    term = work.div(term, Decimal.fromInt(k));
    if (term.coeff === 0n || term.order() < -(work.precision + 2)) break;
    sum = work.add(sum, term);
  }
  return sum;
}

/** 2 * atanh(t) = 2 * (t + t^3/3 + t^5/5 + ...) at the working precision. */
function atanhSeries(work, t) {
  const W = work.precision;
  const t2 = work.mul(t, t);
  let term = t;
  let sum = t;
  for (let k = 1; k < 10 * W + 100; k += 1) {
    term = work.mul(term, t2);
    if (term.coeff === 0n || term.order() < -(W + 2)) break;
    sum = work.add(sum, work.div(term, Decimal.fromInt(2 * k + 1)));
  }
  return work.mul(sum, TWO);
}

function computeLn2(W) {
  const work = rawContext(W + 12);
  return atanhSeries(work, work.div(ONE, Decimal.fromInt(3)));
}

function computeLn10(W) {
  const work = rawContext(W + 12);
  const ln2 = ln2At(work.precision);
  const ln5over4 = atanhSeries(work, work.div(ONE, Decimal.fromInt(9)));
  return work.add(work.mul(ln2, Decimal.fromInt(3)), ln5over4);
}

export function piAt(W) {
  return cachedConstant('pi', W, computePi);
}

export function eAt(W) {
  return cachedConstant('e', W, computeE);
}

export function ln2At(W) {
  return cachedConstant('ln2', W, computeLn2);
}

export function ln10At(W) {
  return cachedConstant('ln10', W, computeLn10);
}

// ---------------------------------------------------------------------------
// Elementary functions (raw, at a given working precision)
// ---------------------------------------------------------------------------

/** exp(x) evaluated at working precision W (returns ~W accurate digits). */
export function expRaw(x, W) {
  if (x.coeff === 0n) return ONE;
  const orderX = x.order();
  const W2 = W + 10 + Math.max(0, orderX);
  if (orderX > MAX_EXPONENT - 10) throw new CalcError(ErrorCodes.OVERFLOW, 'Exponential argument is too large');
  const work = rawContext(W2);
  const ln10 = ln10At(W2);
  const ratio = work.div(x, ln10);
  const ratioNum = ratio.toNumber();
  if (!Number.isFinite(ratioNum) || Math.abs(ratioNum) > MAX_EXPONENT) {
    throw new CalcError(ErrorCodes.OVERFLOW, 'Exponential argument is too large');
  }
  const k = Math.round(ratioNum);
  let r = x;
  if (k !== 0) {
    r = work.sub(x, work.mul(ln10, Decimal.fromInt(k)));
  }
  // exp(r) = exp(r / 2^5)^(2^5), r in [-ln10/2, ln10/2]
  const halvings = 5;
  const u = work.div(r, Decimal.fromInt(1 << halvings));
  let sum = ONE;
  let term = ONE;
  for (let n = 1; n < 10 * W2 + 100; n += 1) {
    term = work.div(work.mul(term, u), Decimal.fromInt(n));
    if (term.coeff === 0n || term.order() < -(W2 + 2)) break;
    sum = work.add(sum, term);
  }
  for (let i = 0; i < halvings; i += 1) sum = work.mul(sum, sum);
  return k === 0 ? sum : sum.withExponentShift(k);
}

/** ln(x) evaluated at working precision W; x must be positive. */
export function lnRaw(x, W) {
  if (x.sign < 0 || x.coeff === 0n) {
    throw new CalcError(ErrorCodes.DOMAIN_ERROR, 'Logarithm is defined for positive numbers only');
  }
  if (x.eq(ONE)) return ZERO;
  const d = x.order();
  const extra = String(Math.abs(d)).length + 2;
  const W2 = W + extra + 10;
  const work = rawContext(W2);
  let m = x.withExponentShift(-d); // 1 <= m < 10
  let e = 0;
  const sqrt2 = work.sqrt(TWO);
  while (m.gt(sqrt2) && e < 4) {
    m = work.div(m, TWO);
    e += 1;
  }
  const t = work.div(work.sub(m, ONE), work.add(m, ONE));
  let result = atanhSeries(work, t);
  if (e !== 0) result = work.add(result, work.mul(ln2At(W2), Decimal.fromInt(e)));
  if (d !== 0) result = work.add(result, work.mul(ln10At(W2), Decimal.fromInt(d)));
  return result;
}

function taylorSinCos(work, r) {
  const W = work.precision;
  const r2 = work.mul(r, r);
  let term = r;
  let s = r;
  for (let k = 1; k < 4 * W + 100; k += 1) {
    term = work.div(work.mul(term, r2), Decimal.fromInt((2 * k) * (2 * k + 1))).neg();
    if (term.coeff === 0n || term.order() < -(W + 2)) break;
    s = work.add(s, term);
  }
  term = ONE;
  let c = ONE;
  for (let k = 1; k < 4 * W + 100; k += 1) {
    term = work.div(work.mul(term, r2), Decimal.fromInt((2 * k - 1) * (2 * k))).neg();
    if (term.coeff === 0n || term.order() < -(W + 2)) break;
    c = work.add(c, term);
  }
  return { sin: s, cos: c };
}

/**
 * sin and cos of a radian argument at working precision W.
 * Reduces modulo 2*pi with pi evaluated to W + order(x) digits, then to the
 * first quadrant and evaluates both Taylor series on |r| <= pi/4.
 */
export function sinCosRaw(x, W) {
  if (x.coeff === 0n) return { sin: ZERO, cos: ONE };
  const orderX = x.order();
  if (orderX > 4000) {
    throw new CalcError(ErrorCodes.RANGE_ERROR, 'Trigonometric argument is too large for the configured precision', { maxOrder: 4000 });
  }
  const W2 = W + Math.max(0, orderX) + 14;
  const work = rawContext(W2);
  const pi = piAt(W2);
  const twoPi = work.mul(pi, TWO);
  let r = x;
  if (orderX >= 0) {
    const q = work.div(x, twoPi);
    const n = q.roundToBigInt('half-even');
    if (n !== 0n) r = work.sub(x, work.mul(twoPi, Decimal.fromBigInt(n)));
  }
  // |r| <= pi; fold into [-pi/4, pi/4]
  const piOver2 = work.div(pi, TWO);
  let quad = 0;
  let r2 = r;
  if (r.abs().gt(piOver2)) {
    const q2 = work.div(r, piOver2).roundToBigInt('half-even');
    quad = Number(((q2 % 4n) + 4n) % 4n);
    r2 = work.sub(r, work.mul(piOver2, Decimal.fromBigInt(q2)));
  }
  const tc = taylorSinCos(work, r2);
  switch (quad) {
    case 1: return { sin: tc.cos, cos: tc.sin.neg() };
    case 2: return { sin: tc.sin.neg(), cos: tc.cos.neg() };
    case 3: return { sin: tc.cos.neg(), cos: tc.sin };
    default: return tc;
  }
}

function atanSeriesSmall(work, y) {
  const W = work.precision;
  const y2 = work.mul(y, y);
  let term = y;
  let sum = y;
  for (let k = 1; k < 10 * W + 100; k += 1) {
    term = work.mul(term, y2);
    if (term.coeff === 0n || term.order() < -(W + 2)) break;
    const part = work.div(term, Decimal.fromInt(2 * k + 1));
    sum = k % 2 === 1 ? work.sub(sum, part) : work.add(sum, part);
  }
  return sum;
}

function atanReduced(work, x) {
  const limit = new Decimal(1, 1n, -1); // 0.1
  let y = x;
  let steps = 0;
  while (y.abs().gt(limit) && steps < 60) {
    const root = work.sqrt(work.add(ONE, work.mul(y, y)));
    y = work.div(y, work.add(ONE, root));
    steps += 1;
  }
  let sum = atanSeriesSmall(work, y);
  if (steps > 0) sum = work.mul(sum, Decimal.fromInt(2 ** steps));
  return sum;
}

/** atan(x) at working precision W. */
export function atanRaw(x, W) {
  if (x.coeff === 0n) return ZERO;
  const W0 = W + 12;
  const work = rawContext(W0);
  if (x.abs().gt(ONE)) {
    const inv = work.div(ONE, x.abs());
    const inner = atanReduced(work, inv);
    const res = work.sub(work.div(piAt(W0), TWO), inner);
    return x.sign < 0 ? res.neg() : res;
  }
  return atanReduced(work, x);
}

/** asin(x) at working precision W; x in [-1, 1]. */
export function asinRaw(x, W) {
  if (x.coeff === 0n) return ZERO;
  const ax = x.abs();
  if (ax.gt(ONE)) throw new CalcError(ErrorCodes.DOMAIN_ERROR, 'Arcsine is defined on [-1, 1]');
  const W0 = W + 16 + Math.ceil(ax.size / 2);
  const work = rawContext(W0);
  if (ax.eq(ONE)) {
    const half = work.div(piAt(W0), TWO);
    return x.sign < 0 ? half.neg() : half;
  }
  if (ax.gt(Decimal.HALF)) {
    const oneMinus = work.sub(ONE, ax);
    const root = work.sqrt(work.div(oneMinus, TWO));
    const inner = asinRaw(root, W0 - 8);
    const res = work.sub(work.div(piAt(W0), TWO), work.mul(inner, TWO));
    return x.sign < 0 ? res.neg() : res;
  }
  const den = work.sqrt(work.sub(ONE, work.mul(ax, ax)));
  return atanRaw(work.div(x, den), W0);
}

/** acos(x) at working precision W; x in [-1, 1]. */
export function acosRaw(x, W) {
  if (x.abs().gt(ONE)) throw new CalcError(ErrorCodes.DOMAIN_ERROR, 'Arccosine is defined on [-1, 1]');
  if (x.eq(ONE)) return ZERO;
  const W0 = W + 16 + Math.ceil(x.size / 2);
  const work = rawContext(W0);
  if (x.eq(NEG_ONE)) return work.div(piAt(W0), ONE);
  if (x.coeff === 0n) return work.div(piAt(W0), TWO);
  if (x.sign > 0 && x.gt(Decimal.HALF)) {
    // acos(x) = 2 asin(sqrt((1 - x) / 2)), no cancellation near x = 1
    const oneMinus = work.sub(ONE, x);
    const root = work.sqrt(work.div(oneMinus, TWO));
    return work.mul(asinRaw(root, W0 - 8), TWO);
  }
  if (x.sign < 0 && x.abs().gt(Decimal.HALF)) {
    // acos(x) = pi - 2 asin(sqrt((1 + x) / 2))
    const onePlus = work.add(ONE, x);
    const root = work.sqrt(work.div(onePlus, TWO));
    return work.sub(piAt(W0), work.mul(asinRaw(root, W0 - 8), TWO));
  }
  return work.sub(work.div(piAt(W0), TWO), asinRaw(x, W0 - 8));
}

// ---------------------------------------------------------------------------
// DecimalContext
// ---------------------------------------------------------------------------

export class DecimalContext {
  /**
   * @param {object} [options]
   * @param {number} [options.precision=20]  significant digits kept by operations
   * @param {string} [options.rounding='half-even']
   * @param {number} [options.guardDigits=12] extra digits used inside transcendentals
   * @param {number} [options.maxExponent=1e15]
   */
  constructor(options = {}) {
    const { precision = 20, rounding = 'half-even', guardDigits = 12, maxExponent = MAX_EXPONENT } = options;
    if (!Number.isInteger(precision) || precision < 1 || precision > 100000) {
      throw new CalcError(ErrorCodes.INVALID_PRECISION, 'Precision must be an integer between 1 and 100000', { precision });
    }
    this.precision = precision;
    this.rounding = normalizeRounding(rounding);
    this.guardDigits = Number.isFinite(guardDigits) ? Math.max(0, Math.floor(guardDigits)) : 12;
    this.maxExponent = maxExponent;
    Object.freeze(this);
  }

  /** A context with the same settings but a different precision and rounding. */
  withPrecision(precision, rounding = 'half-even') {
    return new DecimalContext({ precision, rounding, guardDigits: 0, maxExponent: this.maxExponent });
  }

  /** Working precision used by transcendental functions. */
  workingPrecision() {
    return this.precision + this.guardDigits;
  }

  _finish(d) {
    if (d.coeff !== 0n) {
      const o = d.order();
      if (o > this.maxExponent) throw new CalcError(ErrorCodes.OVERFLOW, 'Result magnitude exceeds the supported range');
      if (o < -this.maxExponent) throw new CalcError(ErrorCodes.UNDERFLOW, 'Result magnitude is below the supported range');
    }
    return roundRaw(d.sign, d.coeff, d.exp, 0, this.precision, this.rounding);
  }

  // -- exact-ish arithmetic -------------------------------------------------

  round(a, precision = this.precision, rounding = this.rounding) {
    return roundRaw(a.sign, a.coeff, a.exp, 0, precision, rounding);
  }

  add(a, b) {
    const p = this.precision;
    this._checkExponent(a);
    this._checkExponent(b);
    const res = addToPrecision(a, b, p, this.rounding);
    this._checkExponent(res);
    return res;
  }

  sub(a, b) {
    return this.add(a, b.neg());
  }

  mul(a, b) {
    this._checkExponent(a);
    this._checkExponent(b);
    const e = a.exp + b.exp;
    if (Math.abs(e) > this.maxExponent + 10) {
      throw new CalcError(e > 0 ? ErrorCodes.OVERFLOW : ErrorCodes.UNDERFLOW, 'Decimal exponent out of range');
    }
    const res = multiplyToPrecision(a, b, this.precision, this.rounding);
    this._checkExponent(res);
    return res;
  }

  div(a, b) {
    if (b.coeff === 0n) throw divisionByZero();
    if (a.coeff === 0n) return ZERO;
    const e = a.exp - b.exp;
    if (Math.abs(e) > this.maxExponent + 10) {
      throw new CalcError(e > 0 ? ErrorCodes.OVERFLOW : ErrorCodes.UNDERFLOW, 'Decimal exponent out of range');
    }
    const res = divideToPrecision(a.sign * b.sign, a.coeff, b.coeff, e, this.precision, this.rounding);
    this._checkExponent(res);
    return res;
  }

  neg(a) { return a.neg(); }
  abs(a) { return a.abs(); }
  inv(a) { return this.div(ONE, a); }

  _checkExponent(d) {
    if (d.coeff === 0n) return;
    const o = d.order();
    if (o > this.maxExponent) throw new CalcError(ErrorCodes.OVERFLOW, 'Result magnitude exceeds the supported range');
    if (o < -this.maxExponent) throw new CalcError(ErrorCodes.UNDERFLOW, 'Result magnitude is below the supported range');
  }

  /** Truncated quotient and floor modulus. */
  mod(a, b) {
    if (b.coeff === 0n) throw divisionByZero();
    if (a.coeff === 0n) return ZERO;
    if (a.isInteger() && b.isInteger()) {
      const A = a.toBigIntExact();
      const B = b.toBigIntExact();
      if (A !== null && B !== null) {
        function floorDiv(x, y) {
          let q = x / y;
          if ((x % y !== 0n) && ((x < 0n) !== (y < 0n))) q -= 1n;
          return q;
        }
        return Decimal.fromBigInt(A - floorDiv(A, B) * B);
      }
    }
    const q = this.div(a, b).floorBigInt();
    return this.sub(a, this.mul(b, Decimal.fromBigInt(q)));
  }

  // -- roots and powers -----------------------------------------------------

  sqrt(a) {
    if (a.coeff === 0n) return ZERO;
    if (a.sign < 0) throw new CalcError(ErrorCodes.DOMAIN_ERROR, 'Square root of a negative number is not real');
    return this._finish(sqrtToPrecision(a, this.precision, this.rounding));
  }

  cbrt(a) {
    return this.nthRoot(a, 3);
  }

  nthRoot(a, n) {
    if (typeof n !== 'number' || !Number.isInteger(n) || n < 1) {
      throw new CalcError(ErrorCodes.INVALID_INPUT, 'Root index must be a positive integer');
    }
    if (n === 1) return this.round(a);
    if (a.coeff === 0n) return ZERO;
    if (a.sign < 0 && n % 2 === 0) {
      throw new CalcError(ErrorCodes.DOMAIN_ERROR, 'Even root of a negative number is not real');
    }
    return this._finish(nthRootToPrecision(a, n, this.precision, this.rounding));
  }

  /** Integer power with guard digits proportional to the exponent size. */
  _intPow(a, n) {
    if (n === 0n) return ONE;
    if (a.coeff === 0n) return ZERO;
    const neg = n < 0n;
    let e = neg ? -n : n;
    const guard = this.guardDigits + 6 + e.toString().length;
    const W = this.precision + guard;
    const work = this.withPrecision(W, 'half-even');
    let result = ONE;
    let base = a;
    while (e > 0n) {
      if (e & 1n) result = work.mul(result, base);
      e >>= 1n;
      if (e > 0n) base = work.mul(base, base);
    }
    if (neg) result = work.div(ONE, result);
    return roundRaw(result.sign, result.coeff, result.exp, 0, this.precision, this.rounding);
  }

  pow(a, b) {
    if (b.coeff === 0n) return ONE; // x^0 = 1, including 0^0
    if (a.coeff === 0n) {
      if (b.sign < 0) throw divisionByZero();
      return ZERO;
    }
    if (a.eq(ONE)) return ONE;
    if (b.isInteger()) {
      const n = b.toBigIntExact();
      if (n === null || (n > 1000000000n || n < -1000000000n)) {
        throw new CalcError(ErrorCodes.RANGE_ERROR, 'Exponent is too large for the supported range');
      }
      const approxOrder = a.order() * Number(n);
      if (Math.abs(approxOrder) > this.maxExponent + 2) {
        throw new CalcError(approxOrder > 0 ? ErrorCodes.OVERFLOW : ErrorCodes.UNDERFLOW, 'Result exponent out of range');
      }
      return this._intPow(a, n);
    }
    // Fractional exponent: inspect the exact rational value of b.
    const bq = b.toRational();
    const smallRational = bq.d <= 1000n && bq.n >= -1000n && bq.n <= 1000n;
    if (a.sign < 0) {
      if (!smallRational || bq.d % 2n === 0n) {
        throw new CalcError(ErrorCodes.DOMAIN_ERROR, 'Negative base with a fractional exponent is not real');
      }
      const W = this.precision + this.guardDigits + 18;
      const work = this.withPrecision(W, 'half-even');
      const root = nthRootToPrecision(a.abs(), Number(bq.d), W, 'half-even');
      let res = intPowAt(work, root, bq.n);
      if (bq.n % 2n !== 0n) res = res.neg();
      return this._finish(res);
    }
    if (smallRational && bq.d > 1n) {
      const W = this.precision + this.guardDigits + 18;
      const work = this.withPrecision(W, 'half-even');
      const root = nthRootToPrecision(a, Number(bq.d), W, 'half-even');
      const res = intPowAt(work, root, bq.n);
      return this._finish(res);
    }
    if (a.eq(ONE)) return ONE;
    const W = this.precision + this.guardDigits + 20;
    const work = this.withPrecision(W, 'half-even');
    const l = lnRaw(a, W);
    const t = work.mul(b, l);
    if (t.coeff !== 0n && t.order() > this.maxExponent) throw new CalcError(ErrorCodes.OVERFLOW, 'Result exponent out of range');
    return this._finish(expRaw(t, W));
  }

  // -- exponential and logarithmic -----------------------------------------

  exp(a) {
    return this._finish(expRaw(a, this.workingPrecision()));
  }

  ln(a) {
    if (a.eq(ONE)) return ZERO;
    return this._finish(lnRaw(a, this.workingPrecision()));
  }

  log10(a) {
    if (a.sign < 0 || a.coeff === 0n) throw new CalcError(ErrorCodes.DOMAIN_ERROR, 'Logarithm is defined for positive numbers only');
    if (a.eq(ONE)) return ZERO;
    const W = this.workingPrecision();
    const work = this.withPrecision(W + 10, 'half-even');
    const l = lnRaw(a, W + 10);
    return this._finish(work.div(l, ln10At(W + 10)));
  }

  log(a, base) {
    if (base.sign < 0 || base.coeff === 0n) throw new CalcError(ErrorCodes.DOMAIN_ERROR, 'Logarithm base must be positive');
    if (base.eq(ONE)) throw new CalcError(ErrorCodes.DOMAIN_ERROR, 'Logarithm base must not be 1');
    if (a.sign < 0 || a.coeff === 0n) throw new CalcError(ErrorCodes.DOMAIN_ERROR, 'Logarithm is defined for positive numbers only');
    if (a.eq(ONE)) return ZERO;
    const W = this.workingPrecision() + 10;
    const work = this.withPrecision(W, 'half-even');
    const l = lnRaw(a, W);
    const lb = lnRaw(base, W);
    return this._finish(work.div(l, lb));
  }

  // -- trigonometry ---------------------------------------------------------

  toRadians(x, unit = 'rad') {
    const u = normalizeAngleUnit(unit);
    if (u === 'rad') return x;
    const W = this.workingPrecision() + Math.max(0, x.order()) + 14;
    const work = this.withPrecision(W, 'half-even');
    const pi = piAt(W);
    const factor = work.div(pi, Decimal.fromInt(u === 'deg' ? 180 : 200));
    return this._finish(work.mul(x, factor));
  }

  fromRadians(x, unit = 'rad') {
    const u = normalizeAngleUnit(unit);
    if (u === 'rad') return x;
    const W = this.workingPrecision() + Math.max(0, x.order()) + 14;
    const work = this.withPrecision(W, 'half-even');
    const pi = piAt(W);
    const factor = work.div(pi, Decimal.fromInt(u === 'deg' ? 180 : 200));
    return this._finish(work.div(x, factor));
  }

  sin(x, unit = 'rad') {
    if (x.coeff === 0n) return ZERO;
    const W = this.workingPrecision();
    const rad = this.angleInRadians(x, unit, W);
    const { sin } = sinCosRaw(rad, W);
    return this._finish(sin);
  }

  cos(x, unit = 'rad') {
    if (x.coeff === 0n) return ONE;
    const W = this.workingPrecision();
    const rad = this.angleInRadians(x, unit, W);
    const { cos } = sinCosRaw(rad, W);
    return this._finish(cos);
  }

  tan(x, unit = 'rad') {
    if (x.coeff === 0n) return ZERO;
    const u = normalizeAngleUnit(unit);
    if (u !== 'rad') {
      const quarter = u === 'deg' ? 90 : 100;
      const r = x.toRational();
      if (r.d === 1n && r.n % BigInt(quarter) === 0n) {
        throw new CalcError(ErrorCodes.UNDEFINED, 'Tangent is undefined at odd multiples of 90 degrees');
      }
    }
    const W = this.workingPrecision();
    const rad = this.angleInRadians(x, u, W);
    const { sin, cos } = sinCosRaw(rad, W);
    if (cos.coeff === 0n) throw new CalcError(ErrorCodes.UNDEFINED, 'Tangent is undefined here');
    const work = this.withPrecision(W + 8, 'half-even');
    return this._finish(work.div(sin, cos));
  }

  angleInRadians(x, unit, W) {
    const u = normalizeAngleUnit(unit);
    if (u === 'rad') return x;
    const W2 = W + Math.max(0, x.order()) + 14;
    const work = this.withPrecision(W2, 'half-even');
    const pi = piAt(W2);
    const factor = work.div(pi, Decimal.fromInt(u === 'deg' ? 180 : 200));
    return work.mul(x, factor);
  }

  asin(x) {
    if (x.coeff === 0n) return ZERO;
    return this._finish(asinRaw(x, this.workingPrecision()));
  }

  acos(x) {
    return this._finish(acosRaw(x, this.workingPrecision()));
  }

  atan(x) {
    if (x.coeff === 0n) return ZERO;
    return this._finish(atanRaw(x, this.workingPrecision()));
  }

  atan2(y, x) {
    const xZero = x.coeff === 0n;
    const yZero = y.coeff === 0n;
    if (xZero && yZero) throw new CalcError(ErrorCodes.UNDEFINED, 'atan2(0, 0) is undefined');
    const W = this.workingPrecision() + 10;
    const work = this.withPrecision(W, 'half-even');
    if (xZero) {
      const half = work.div(piAt(W), TWO);
      return this._finish(yZero || y.sign > 0 ? half : half.neg());
    }
    if (x.sign > 0) return this._finish(atanRaw(work.div(y, x), W));
    if (yZero || y.sign > 0) return this._finish(work.add(atanRaw(work.div(y, x), W), piAt(W)));
    return this._finish(work.sub(atanRaw(work.div(y, x), W), piAt(W)));
  }

  // -- hyperbolic -----------------------------------------------------------

  sinh(x) {
    if (x.coeff === 0n) return ZERO;
    const W = this.workingPrecision();
    const W0 = W + 14;
    const work = this.withPrecision(W0, 'half-even');
    if (x.abs().lte(Decimal.HALF)) {
      // x + x^3/3! + x^5/5! + ...
      const x2 = work.mul(x, x);
      let term = x;
      let sum = x;
      for (let k = 1; k < 4 * W0 + 100; k += 1) {
        term = work.div(work.mul(term, x2), Decimal.fromInt((2 * k) * (2 * k + 1)));
        if (term.coeff === 0n || term.order() < -(W0 + 2)) break;
        sum = work.add(sum, term);
      }
      return this._finish(sum);
    }
    const e = expRaw(x, W0);
    const inv = work.div(ONE, e);
    return this._finish(work.div(work.sub(e, inv), TWO));
  }

  cosh(x) {
    const W = this.workingPrecision();
    const W0 = W + 14;
    const work = this.withPrecision(W0, 'half-even');
    if (x.abs().lte(Decimal.HALF)) {
      // 1 + x^2/2! + x^4/4! + ...
      const x2 = work.mul(x, x);
      let term = ONE;
      let sum = ONE;
      for (let k = 1; k < 4 * W0 + 100; k += 1) {
        term = work.div(work.mul(term, x2), Decimal.fromInt((2 * k - 1) * (2 * k)));
        if (term.coeff === 0n || term.order() < -(W0 + 2)) break;
        sum = work.add(sum, term);
      }
      return this._finish(sum);
    }
    const e = expRaw(x.abs(), W0);
    const inv = work.div(ONE, e);
    return this._finish(work.div(work.add(e, inv), TWO));
  }

  tanh(x) {
    if (x.coeff === 0n) return ZERO;
    const W = this.workingPrecision();
    const W0 = W + 14;
    // For |x| beyond W0 decimal digits, tanh saturates to +-1 at this precision.
    if (x.abs().order() >= 0 && x.abs().gt(Decimal.fromInt(Math.ceil(W0 * 2.4)))) {
      return this._finish(x.sign < 0 ? NEG_ONE : ONE);
    }
    const work = this.withPrecision(W0, 'half-even');
    if (x.abs().lte(Decimal.HALF)) {
      // sinh / cosh from their Taylor series
      const x2 = work.mul(x, x);
      let t = x;
      let sh = x;
      for (let k = 1; k < 4 * W0 + 100; k += 1) {
        t = work.div(work.mul(t, x2), Decimal.fromInt((2 * k) * (2 * k + 1)));
        if (t.coeff === 0n || t.order() < -(W0 + 2)) break;
        sh = work.add(sh, t);
      }
      t = ONE;
      let ch = ONE;
      for (let k = 1; k < 4 * W0 + 100; k += 1) {
        t = work.div(work.mul(t, x2), Decimal.fromInt((2 * k - 1) * (2 * k)));
        if (t.coeff === 0n || t.order() < -(W0 + 2)) break;
        ch = work.add(ch, t);
      }
      return this._finish(work.div(sh, ch));
    }
    const e2 = expRaw(work.mul(x.abs(), TWO), W0);
    const res = work.div(work.sub(e2, ONE), work.add(e2, ONE));
    return this._finish(x.sign < 0 ? res.neg() : res);
  }

  asinh(x) {
    if (x.coeff === 0n) return ZERO;
    const W = this.workingPrecision();
    const W0 = W + 16;
    const work = this.withPrecision(W0, 'half-even');
    if (x.abs().lte(Decimal.HALF)) {
      // x - x^3/6 + 3x^5/40 - ... computed from the derivative series:
      // asinh(x) = sum_{k>=0} (-1)^k (2k)! / (4^k (k!)^2 (2k+1)) x^(2k+1)
      const x2 = work.mul(x, x);
      let term = x;
      let sum = x;
      for (let k = 1; k < 4 * W0 + 100; k += 1) {
        // ratio term_k / term_{k-1} = -(2k-1)^2 * x^2 / (2k (2k+1))
        const num = BigInt(2 * k - 1) * BigInt(2 * k - 1);
        const den = BigInt(2 * k) * BigInt(2 * k + 1);
        term = work.div(work.mul(term, x2), new Decimal(1, den, 0));
        term = work.mul(term, new Decimal(-1, num, 0));
        if (term.coeff === 0n || term.order() < -(W0 + 2)) break;
        sum = work.add(sum, term);
      }
      return this._finish(sum);
    }
    const ax = x.abs();
    const root = work.sqrt(work.add(work.mul(ax, ax), ONE));
    const l = lnRaw(work.add(ax, root), W0);
    return this._finish(x.sign < 0 ? l.neg() : l);
  }

  acosh(x) {
    if (x.lt(ONE)) throw new CalcError(ErrorCodes.DOMAIN_ERROR, 'Arcosh is defined for x >= 1');
    if (x.eq(ONE)) return ZERO;
    const W = this.workingPrecision();
    const W0 = W + 16 + Math.ceil(x.size / 2);
    const work = this.withPrecision(W0, 'half-even');
    if (x.lt(TWO)) {
      // acosh(x) = 2 asinh(sqrt((x - 1) / 2)), free of cancellation near x = 1
      const root = work.sqrt(work.div(work.sub(x, ONE), TWO));
      const tmp = new DecimalContext({ precision: W0 + 8, rounding: 'half-even', guardDigits: 0 });
      return this._finish(work.mul(tmp.asinh(root), TWO));
    }
    const root = work.sqrt(work.sub(work.mul(x, x), ONE));
    return this._finish(lnRaw(work.add(x, root), W0));
  }

  atanh(x) {
    if (x.abs().gte(ONE)) throw new CalcError(ErrorCodes.DOMAIN_ERROR, 'Arctanh is defined on (-1, 1)');
    if (x.coeff === 0n) return ZERO;
    const W = this.workingPrecision();
    const W0 = W + 16 + Math.ceil(x.size / 2);
    const work = this.withPrecision(W0, 'half-even');
    if (x.abs().lte(new Decimal(1, 1n, -1))) {
      const x2 = work.mul(x, x);
      let term = x;
      let sum = x;
      for (let k = 1; k < 4 * W0 + 100; k += 1) {
        term = work.mul(term, x2);
        if (term.coeff === 0n || term.order() < -(W0 + 2)) break;
        sum = work.add(sum, work.div(term, Decimal.fromInt(2 * k + 1)));
      }
      return this._finish(sum);
    }
    const ratio = work.div(work.add(ONE, x), work.sub(ONE, x));
    return this._finish(work.div(lnRaw(ratio, W0), TWO));
  }

  // -- constants ------------------------------------------------------------

  pi() { return this._finish(piAt(this.workingPrecision())); }
  e() { return this._finish(eAt(this.workingPrecision())); }
  ln2() { return this._finish(ln2At(this.workingPrecision())); }
  ln10() { return this._finish(ln10At(this.workingPrecision())); }
}

function normalizeAngleUnit(unit) {
  const u = String(unit == null ? 'rad' : unit).trim().toLowerCase();
  if (u === 'rad' || u === 'radian' || u === 'radians') return 'rad';
  if (u === 'deg' || u === 'degree' || u === 'degrees') return 'deg';
  if (u === 'grad' || u === 'gradian' || u === 'gradians' || u === 'gon') return 'grad';
  throw new CalcError(ErrorCodes.INVALID_INPUT, `Unknown angle unit "${unit}"`, { unit });
}

function intPowAt(work, a, n) {
  if (n === 0n) return ONE;
  const neg = n < 0n;
  let e = neg ? -n : n;
  let result = ONE;
  let base = a;
  while (e > 0n) {
    if (e & 1n) result = work.mul(result, base);
    e >>= 1n;
    if (e > 0n) base = work.mul(base, base);
  }
  return neg ? work.div(ONE, result) : result;
}

// ---------------------------------------------------------------------------
// Default context and convenience wrappers
// ---------------------------------------------------------------------------

export const defaultContext = new DecimalContext();

function ctxOrDefault(ctx) {
  return ctx instanceof DecimalContext ? ctx : defaultContext;
}

export function add(a, b, ctx) { return ctxOrDefault(ctx).add(a, b); }
export function sub(a, b, ctx) { return ctxOrDefault(ctx).sub(a, b); }
export function mul(a, b, ctx) { return ctxOrDefault(ctx).mul(a, b); }
export function div(a, b, ctx) { return ctxOrDefault(ctx).div(a, b); }
export function pow(a, b, ctx) { return ctxOrDefault(ctx).pow(a, b); }
export function sqrt(a, ctx) { return ctxOrDefault(ctx).sqrt(a); }
export function cbrt(a, ctx) { return ctxOrDefault(ctx).cbrt(a); }
export function exp(a, ctx) { return ctxOrDefault(ctx).exp(a); }
export function ln(a, ctx) { return ctxOrDefault(ctx).ln(a); }
export function log10(a, ctx) { return ctxOrDefault(ctx).log10(a); }
export function log(a, base, ctx) { return ctxOrDefault(ctx).log(a, base); }
export function sin(x, unit, ctx) { return ctxOrDefault(ctx).sin(x, unit); }
export function cos(x, unit, ctx) { return ctxOrDefault(ctx).cos(x, unit); }
export function tan(x, unit, ctx) { return ctxOrDefault(ctx).tan(x, unit); }
export function asin(x, ctx) { return ctxOrDefault(ctx).asin(x); }
export function acos(x, ctx) { return ctxOrDefault(ctx).acos(x); }
export function atan(x, ctx) { return ctxOrDefault(ctx).atan(x); }
export function sinh(x, ctx) { return ctxOrDefault(ctx).sinh(x); }
export function cosh(x, ctx) { return ctxOrDefault(ctx).cosh(x); }
export function tanh(x, ctx) { return ctxOrDefault(ctx).tanh(x); }

export default Decimal;
