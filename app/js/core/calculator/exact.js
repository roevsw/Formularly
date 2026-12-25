/**
 * Exact-vs-decimal value layer for the calculator.
 *
 * `CalcNumber` is either
 *   - exact:   a rational number (BigInt numerator/denominator), or
 *   - decimal: a finite decimal approximation (irrational results, or results
 *              of a decimal-mode evaluation).
 *
 * Policy (`normalizePolicy`) controls precision (significant digits shown),
 * rounding mode, guard digits, `mode` ('auto' | 'exact' | 'decimal') and the
 * active angle unit ('rad' | 'deg' | 'grad').
 *
 * In 'auto' mode arithmetic stays exact whenever both operands are exact:
 *   0.1 + 0.2      -> exact 3/10, displayed as 0.3 (decimal literals carry a
 *                     display hint so terminating results print as decimals)
 *   1/3 + 1/6      -> exact 1/2 (displayed as 1/2; decimal mode prints 0.5)
 *   sqrt(4)        -> exact 2
 *   sqrt(2)        -> decimal 1.4142135623730950488...
 *   sin(30) in deg -> exact 1/2
 *
 * Decimal results are evaluated with guard digits (precision + guardDigits
 * significant digits internally, default 12 extra) and rounded to the
 * configured precision only when formatted or compared for display.
 */

import { CalcError, ErrorCodes, divisionByZero, domainError } from './errors.js';
import { normalizeRounding } from './rounding.js';
import {
  Rational, bigintFactorial, bigintBinomial, bigintPermutation,
} from './rational.js';
import { Decimal, DecimalContext, roundDecimal } from './decimal.js';
import * as fmt from './format.js';

// ---------------------------------------------------------------------------
// Policy
// ---------------------------------------------------------------------------

const CONTEXT_CACHE = new Map();

export function decimalContextFor(precision, rounding, guardDigits) {
  const key = `${precision}|${rounding}|${guardDigits}`;
  let ctx = CONTEXT_CACHE.get(key);
  if (!ctx) {
    if (CONTEXT_CACHE.size > 64) CONTEXT_CACHE.clear();
    ctx = new DecimalContext({
      precision: precision + guardDigits,
      rounding: 'half-even',
      guardDigits,
    });
    CONTEXT_CACHE.set(key, ctx);
  }
  return ctx;
}

export const DEFAULT_POLICY = Object.freeze({
  precision: 20,
  rounding: 'half-even',
  guardDigits: 12,
  mode: 'auto',
  angleUnit: 'rad',
});

const POLICY_CACHE = new Map();

/**
 * Validate and normalise policy options. Recognised keys:
 * precision, rounding, guardDigits, mode ('auto'|'exact'|'decimal'),
 * angleUnit ('rad'|'deg'|'grad').
 */
export function normalizePolicy(options = {}) {
  const precision = options.precision ?? DEFAULT_POLICY.precision;
  if (!Number.isInteger(precision) || precision < 1 || precision > 100000) {
    throw new CalcError(ErrorCodes.INVALID_PRECISION, 'Precision must be a positive integer', { precision });
  }
  const rounding = normalizeRounding(options.rounding ?? DEFAULT_POLICY.rounding);
  const guardDigits = options.guardDigits ?? DEFAULT_POLICY.guardDigits;
  if (!Number.isInteger(guardDigits) || guardDigits < 0 || guardDigits > 1000) {
    throw new CalcError(ErrorCodes.INVALID_INPUT, 'guardDigits must be a non-negative integer', { guardDigits });
  }
  const mode = String(options.mode ?? DEFAULT_POLICY.mode).toLowerCase();
  if (!['auto', 'exact', 'decimal'].includes(mode)) {
    throw new CalcError(ErrorCodes.INVALID_INPUT, `Unknown evaluation mode "${options.mode}"`, { mode });
  }
  const angleUnit = String(options.angleUnit ?? DEFAULT_POLICY.angleUnit).toLowerCase();
  if (!['rad', 'deg', 'grad'].includes(angleUnit)) {
    throw new CalcError(ErrorCodes.INVALID_INPUT, `Unknown angle unit "${options.angleUnit}"`, { angleUnit });
  }
  const key = `${precision}|${rounding}|${guardDigits}|${mode}|${angleUnit}`;
  let policy = POLICY_CACHE.get(key);
  if (!policy) {
    if (POLICY_CACHE.size > 128) POLICY_CACHE.clear();
    policy = Object.freeze({
      precision,
      rounding,
      guardDigits,
      mode,
      angleUnit,
      decimal: decimalContextFor(precision, rounding, guardDigits),
    });
    POLICY_CACHE.set(key, policy);
  }
  return policy;
}

/** Accept either a normalised policy or a raw options object. */
export function asPolicy(policy) {
  if (policy && policy.decimal instanceof DecimalContext) return policy;
  return normalizePolicy(policy || {});
}

// ---------------------------------------------------------------------------
// CalcNumber
// ---------------------------------------------------------------------------

export class CalcNumber {
  /**
   * @param {'exact'|'decimal'} kind
   * @param {Rational|Decimal} value
   * @param {boolean} [decimalHint]
   */
  constructor(kind, value, decimalHint = false) {
    this.kind = kind;
    this.value = value;
    this.decimalHint = !!decimalHint;
    Object.freeze(this);
  }

  // -- construction ---------------------------------------------------------

  static exact(n, d = 1n) {
    return new CalcNumber('exact', new Rational(n, d), false);
  }

  static fromInt(n) {
    return new CalcNumber('exact', new Rational(BigInt(n), 1n), false);
  }

  static fromBigInt(n) {
    return new CalcNumber('exact', new Rational(n, 1n), false);
  }

  static fromRational(r, decimalHint = false) {
    const rat = r instanceof Rational ? r : Rational.fromString(String(r));
    return new CalcNumber('exact', rat, decimalHint);
  }

  static fromDecimal(dec, decimalHint = false) {
    const d = dec instanceof Decimal ? dec : Decimal.fromString(String(dec));
    return new CalcNumber('decimal', d, decimalHint);
  }

  /**
   * Parse a literal: "3/4" (exact fraction), "12" (exact integer), "0.1" or
   * "1.5e-3" (exact decimal rational carrying a decimal display hint).
   */
  static fromString(text) {
    const s = String(text).trim().replace(/\u2212/g, '-');
    if (s === '') throw new CalcError(ErrorCodes.INVALID_INPUT, 'Empty number');
    if (s.includes('/')) return new CalcNumber('exact', Rational.fromString(s), false);
    const decimalLiteral = /[.eE]/.test(s);
    return new CalcNumber('exact', Rational.fromString(s), decimalLiteral);
  }

  /** Like fromString but returns null instead of throwing on malformed input. */
  static tryFromString(text) {
    try {
      return CalcNumber.fromString(text);
    } catch {
      return null;
    }
  }

  /** Exact value of a JavaScript number read through its decimal text. */
  static fromNumber(x) {
    if (typeof x !== 'number' || !Number.isFinite(x)) {
      throw new CalcError(ErrorCodes.INVALID_INPUT, 'Expected a finite number', { value: String(x) });
    }
    const s = String(x);
    const decimalLiteral = /[.eE]/.test(s) && !Number.isInteger(x);
    return new CalcNumber('exact', Rational.fromString(s), decimalLiteral);
  }

  static fromJSON(json) {
    if (!json || typeof json !== 'object') throw new CalcError(ErrorCodes.INVALID_INPUT, 'Invalid CalcNumber JSON');
    if (json.kind === 'exact') {
      return new CalcNumber('exact', Rational.fromJSON(json.rational), !!json.decimalHint);
    }
    if (json.kind === 'decimal') {
      return new CalcNumber('decimal', Decimal.fromJSON(json.decimal), !!json.decimalHint);
    }
    throw new CalcError(ErrorCodes.INVALID_INPUT, 'Unknown CalcNumber kind');
  }

  toJSON() {
    if (this.kind === 'exact') {
      return { kind: 'exact', rational: this.value.toJSON(), decimalHint: this.decimalHint };
    }
    return { kind: 'decimal', decimal: this.value.toJSON(), decimalHint: this.decimalHint };
  }

  // -- queries --------------------------------------------------------------

  get isExact() { return this.kind === 'exact'; }
  get isApproximate() { return this.kind === 'decimal'; }
  get numerator() { return this.kind === 'exact' ? this.value.n : null; }
  get denominator() { return this.kind === 'exact' ? this.value.d : null; }
  get fraction() { return this.kind === 'exact' ? this.value : null; }
  get decimal() { return this.kind === 'decimal' ? this.value : null; }

  isZero() { return this.kind === 'exact' ? this.value.isZero() : this.value.isZero(); }
  isNegative() { return this.kind === 'exact' ? this.value.isNegative() : this.value.isNegative(); }
  isPositive() { return this.kind === 'exact' ? this.value.isPositive() : this.value.isPositive(); }
  sign() { return this.kind === 'exact' ? this.value.sign() : this.value.signum(); }
  isInteger() { return this.kind === 'exact' ? this.value.isInteger() : this.value.isInteger(); }

  toNumber() { return this.value.toNumber(); }

  /** Exact rational value (a decimal is a finite decimal, hence rational). */
  toRational() {
    return this.kind === 'exact' ? this.value : this.value.toRational();
  }

  /** Decimal value at the policy's internal working precision. */
  toDecimal(policy) {
    const p = asPolicy(policy);
    if (this.kind === 'decimal') return this.value;
    return Decimal.fromRational(this.value, p.precision + p.guardDigits, 'half-even');
  }

  toBigIntExact() {
    if (this.kind === 'exact') return this.value.isInteger() ? this.value.n : null;
    return this.value.toBigIntExact();
  }

  neg() {
    if (this.kind === 'exact') return new CalcNumber('exact', this.value.neg(), this.decimalHint);
    return new CalcNumber('decimal', this.value.neg(), this.decimalHint);
  }

  abs() {
    if (this.kind === 'exact') return new CalcNumber('exact', this.value.abs(), this.decimalHint);
    return new CalcNumber('decimal', this.value.abs(), this.decimalHint);
  }

  /** Display string using the policy's mode, precision and rounding. */
  format(options = {}) {
    return formatValue(this, options);
  }

  toLatex(options = {}) {
    return toLatexValue(this, options);
  }

  toString() {
    return formatValue(this);
  }
}

// ---------------------------------------------------------------------------
// Internal helpers
// ---------------------------------------------------------------------------

function workPrecision(policy) {
  return policy.precision + policy.guardDigits;
}

function decOf(value, policy) {
  if (value.kind === 'decimal') return value.value;
  return Decimal.fromRational(value.value, workPrecision(policy), 'half-even');
}

function finishDecimal(dec, policy, decimalHint = false) {
  const P = workPrecision(policy);
  const rounded = dec.digitCount() > P ? roundDecimal(dec, P, 'half-even') : dec;
  return new CalcNumber('decimal', rounded, decimalHint);
}

function bothExact(a, b, policy) {
  return policy.mode !== 'decimal' && a.kind === 'exact' && b.kind === 'exact';
}

function toNonNegativeBigInt(value, label) {
  if (value.kind === 'exact') {
    if (!value.value.isInteger() || value.value.n < 0n) {
      throw new CalcError(ErrorCodes.DOMAIN_ERROR, `${label} requires a non-negative integer`);
    }
    return value.value.n;
  }
  if (!value.value.isInteger() || value.value.sign < 0) {
    throw new CalcError(ErrorCodes.DOMAIN_ERROR, `${label} requires a non-negative integer`);
  }
  const b = value.value.toBigIntExact();
  if (b === null) throw new CalcError(ErrorCodes.RANGE_ERROR, `${label} argument is too large`);
  return b;
}

// ---------------------------------------------------------------------------
// Arithmetic
// ---------------------------------------------------------------------------

export function add(a, b, policy) {
  const p = asPolicy(policy);
  if (bothExact(a, b, p)) {
    return new CalcNumber('exact', a.value.add(b.value), a.decimalHint || b.decimalHint);
  }
  return finishDecimal(p.decimal.add(decOf(a, p), decOf(b, p)), p);
}

export function sub(a, b, policy) {
  const p = asPolicy(policy);
  if (bothExact(a, b, p)) {
    return new CalcNumber('exact', a.value.sub(b.value), a.decimalHint || b.decimalHint);
  }
  return finishDecimal(p.decimal.sub(decOf(a, p), decOf(b, p)), p);
}

export function mul(a, b, policy) {
  const p = asPolicy(policy);
  if (bothExact(a, b, p)) {
    return new CalcNumber('exact', a.value.mul(b.value), a.decimalHint || b.decimalHint);
  }
  return finishDecimal(p.decimal.mul(decOf(a, p), decOf(b, p)), p);
}

export function div(a, b, policy) {
  const p = asPolicy(policy);
  if (bothExact(a, b, p)) {
    if (b.value.isZero()) throw divisionByZero();
    return new CalcNumber('exact', a.value.div(b.value), a.decimalHint || b.decimalHint);
  }
  return finishDecimal(p.decimal.div(decOf(a, p), decOf(b, p)), p);
}

export function neg(a) {
  return a.neg();
}

export function abs(a) {
  return a.abs();
}

export function inv(a, policy) {
  return div(CalcNumber.fromInt(1), a, policy);
}

export function percent(a, policy) {
  return div(a, CalcNumber.fromInt(100), policy);
}

export function pow(base, exponent, policy) {
  const p = asPolicy(policy);
  if (bothExact(base, exponent, p)) {
    const b = base.value;
    const e = exponent.value;
    const hint = base.decimalHint || exponent.decimalHint;
    if (e.isInteger()) {
      if (e.n > 1000000n || e.n < -1000000n) {
        throw new CalcError(ErrorCodes.RANGE_ERROR, 'Exponent is too large for exact evaluation');
      }
      if (b.isZero() && e.n < 0n) throw divisionByZero();
      return new CalcNumber('exact', b.pow(e.n), hint);
    }
    if (b.isZero()) {
      if (e.n < 0n) throw divisionByZero();
      return new CalcNumber('exact', Rational.ZERO, hint);
    }
    if (b.sign() < 0 && e.d % 2n === 0n) {
      throw domainError('Negative base with a fractional exponent is not real');
    }
    if (e.d <= 10000n) {
      const root = b.abs().nthRootExact(Number(e.d));
      if (root !== null) {
        let result = root.pow(e.n);
        if (b.sign() < 0 && e.n % 2n !== 0n) result = result.neg();
        return new CalcNumber('exact', result, hint);
      }
      // No exact root: evaluate the real root numerically with the odd index.
      if (b.sign() < 0) {
        const root = p.decimal.nthRoot(decOf(base.abs(), p), Number(e.d));
        let res = p.decimal.pow(root, Decimal.fromBigInt(e.n));
        if (e.n % 2n !== 0n) res = res.neg();
        return finishDecimal(res, p);
      }
    }
  }
  return finishDecimal(p.decimal.pow(decOf(base, p), decOf(exponent, p)), p);
}

// ---------------------------------------------------------------------------
// Roots
// ---------------------------------------------------------------------------

export function sqrt(a, policy) {
  const p = asPolicy(policy);
  if (p.mode !== 'decimal' && a.kind === 'exact') {
    if (a.value.isNegative()) throw domainError('Square root of a negative number is not real');
    const root = a.value.sqrtExact();
    if (root !== null) return new CalcNumber('exact', root, a.decimalHint);
  }
  return finishDecimal(p.decimal.sqrt(decOf(a, p)), p);
}

export function cbrt(a, policy) {
  return nthRoot(a, 3, policy);
}

export function nthRoot(a, n, policy) {
  const p = asPolicy(policy);
  const k = typeof n === 'bigint' ? Number(n) : Number(n);
  if (!Number.isInteger(k) || k < 1) {
    throw new CalcError(ErrorCodes.INVALID_INPUT, 'Root index must be a positive integer');
  }
  if (k === 1) return a;
  if (p.mode !== 'decimal' && a.kind === 'exact') {
    if (a.value.isNegative() && k % 2 === 0) throw domainError('Even root of a negative number is not real');
    const root = a.value.nthRootExact(k);
    if (root !== null) return new CalcNumber('exact', root, a.decimalHint);
  }
  return finishDecimal(p.decimal.nthRoot(decOf(a, p), k), p);
}

// ---------------------------------------------------------------------------
// Exponential and logarithmic
// ---------------------------------------------------------------------------

export function exp(a, policy) {
  const p = asPolicy(policy);
  if (a.kind === 'exact' && a.value.isZero()) return CalcNumber.fromInt(1);
  return finishDecimal(p.decimal.exp(decOf(a, p)), p);
}

export function ln(a, policy) {
  const p = asPolicy(policy);
  if (a.kind === 'exact') {
    if (a.value.isZero() || a.value.isNegative()) {
      throw domainError('Logarithm is defined for positive numbers only');
    }
    if (a.value.isOne()) return CalcNumber.fromInt(0);
  } else if (a.value.sign <= 0 || a.value.coeff === 0n) {
    throw domainError('Logarithm is defined for positive numbers only');
  }
  return finishDecimal(p.decimal.ln(decOf(a, p)), p);
}

function exactIntegerLog10(r) {
  if (r.n <= 0n) return null;
  if (r.d === 1n) {
    let n = r.n;
    let k = 0n;
    while (n % 10n === 0n) { n /= 10n; k += 1n; }
    return n === 1n ? k : null;
  }
  if (r.n === 1n) {
    let d = r.d;
    let k = 0n;
    while (d % 10n === 0n) { d /= 10n; k += 1n; }
    return d === 1n ? -k : null;
  }
  return null;
}

/**
 * Exact integer k with a = base^k, or null. Handles bases above and below 1.
 */
function exactIntegerLog(a, base) {
  if (a.n <= 0n || base.n <= 0n || base.eq(1n)) return null;
  if (a.eq(1n)) return 0n;
  let b = base;
  let x = a;
  let sign = 1n;
  if (b.lt(1n)) {
    b = b.inv();
    x = x.inv();
  }
  if (x.lt(1n)) {
    x = x.inv();
    sign = -1n;
  }
  let v = Rational.ONE;
  let k = 0n;
  while (v.lt(x) && k < 10000n) {
    v = v.mul(b);
    k += 1n;
  }
  return v.eq(x) ? sign * k : null;
}

export function log10(a, policy) {
  const p = asPolicy(policy);
  if (a.kind === 'exact' && p.mode !== 'decimal') {
    if (a.value.n <= 0n) throw domainError('Logarithm is defined for positive numbers only');
    const k = exactIntegerLog10(a.value);
    if (k !== null) return new CalcNumber('exact', new Rational(k, 1n), false);
  } else if (a.kind === 'decimal' && (a.value.sign <= 0 || a.value.coeff === 0n)) {
    throw domainError('Logarithm is defined for positive numbers only');
  }
  return finishDecimal(p.decimal.log10(decOf(a, p)), p);
}

export function log(a, base, policy) {
  const p = asPolicy(policy);
  if (a.kind === 'exact' && a.value.n <= 0n) throw domainError('Logarithm is defined for positive numbers only');
  if (base.kind === 'exact') {
    if (base.value.n <= 0n) throw domainError('Logarithm base must be positive');
    if (base.value.isOne()) throw domainError('Logarithm base must not be 1');
  } else if (base.value.sign <= 0 || base.value.coeff === 0n) {
    throw domainError('Logarithm base must be positive');
  }
  if (a.kind === 'exact' && a.value.isOne()) return CalcNumber.fromInt(0);
  if (bothExact(a, base, p) && p.mode !== 'decimal') {
    const k = exactIntegerLog(a.value, base.value);
    if (k !== null) return new CalcNumber('exact', new Rational(k, 1n), false);
  }
  return finishDecimal(p.decimal.log(decOf(a, p), decOf(base, p)), p);
}

// ---------------------------------------------------------------------------
// Trigonometry and hyperbolic functions
// ---------------------------------------------------------------------------

const TRIG_EXACT = {
  sin: {
    '0': 0, '30': 0.5, '90': 1, '150': 0.5, '180': 0, '210': -0.5, '270': -1, '330': -0.5,
  },
  cos: {
    '0': 1, '60': 0.5, '90': 0, '120': -0.5, '180': -1, '240': -0.5, '270': 0, '300': 0.5,
  },
  tan: {
    '0': 0, '45': 1, '135': -1, '180': 0, '225': 1, '315': -1,
  },
};

const TRIG_UNDEFINED_DEGREES = new Set(['90', '270']);

function exactTrigValue(fn, angle, unit) {
  if (angle.isZero()) {
    return fn === 'cos' ? Rational.ONE : Rational.ZERO;
  }
  let deg;
  if (unit === 'deg') deg = angle;
  else if (unit === 'grad') deg = angle.mul(new Rational(9n, 10n));
  else return null; // radians: pi is not rational in this layer
  let t = deg.mod(360);
  if (t.isNegative()) t = t.add(360);
  const key = t.toString();
  if (fn === 'tan' && TRIG_UNDEFINED_DEGREES.has(key)) {
    throw new CalcError(ErrorCodes.UNDEFINED, 'Tangent is undefined at odd multiples of 90 degrees');
  }
  const table = TRIG_EXACT[fn];
  if (Object.prototype.hasOwnProperty.call(table, key)) {
    const v = table[key];
    if (Number.isInteger(v)) return new Rational(BigInt(v), 1n);
    return new Rational(BigInt(Math.round(v * 2)), 2n);
  }
  return null;
}

function trigDispatch(fn, x, policy) {
  const p = asPolicy(policy);
  if (p.mode !== 'decimal' && x.kind === 'exact') {
    const exactVal = exactTrigValue(fn, x.value, p.angleUnit);
    if (exactVal !== null) return new CalcNumber('exact', exactVal, x.decimalHint);
  }
  const dec = decOf(x, p);
  const ctx = p.decimal;
  const out = fn === 'sin' ? ctx.sin(dec, p.angleUnit)
    : fn === 'cos' ? ctx.cos(dec, p.angleUnit)
      : ctx.tan(dec, p.angleUnit);
  return finishDecimal(out, p);
}

export function sin(x, policy) { return trigDispatch('sin', x, policy); }
export function cos(x, policy) { return trigDispatch('cos', x, policy); }
export function tan(x, policy) { return trigDispatch('tan', x, policy); }

export function asin(x, policy) {
  const p = asPolicy(policy);
  if (x.kind === 'exact') {
    if (x.value.isZero()) return CalcNumber.fromInt(0);
    if (x.value.abs().gt(1n)) throw domainError('Arcsine is defined on [-1, 1]');
  } else if (x.value.abs().gt(Decimal.ONE)) {
    throw domainError('Arcsine is defined on [-1, 1]');
  }
  return finishDecimal(p.decimal.asin(decOf(x, p)), p);
}

export function acos(x, policy) {
  const p = asPolicy(policy);
  if (x.kind === 'exact') {
    if (x.value.eq(1n)) return CalcNumber.fromInt(0);
    if (x.value.abs().gt(1n)) throw domainError('Arccosine is defined on [-1, 1]');
  } else if (x.value.abs().gt(Decimal.ONE)) {
    throw domainError('Arccosine is defined on [-1, 1]');
  }
  return finishDecimal(p.decimal.acos(decOf(x, p)), p);
}

export function atan(x, policy) {
  const p = asPolicy(policy);
  if (x.kind === 'exact' && x.value.isZero()) return CalcNumber.fromInt(0);
  return finishDecimal(p.decimal.atan(decOf(x, p)), p);
}

export function atan2(y, x, policy) {
  const p = asPolicy(policy);
  return finishDecimal(p.decimal.atan2(decOf(y, p), decOf(x, p)), p);
}

export function sinh(x, policy) {
  const p = asPolicy(policy);
  if (x.kind === 'exact' && x.value.isZero()) return CalcNumber.fromInt(0);
  return finishDecimal(p.decimal.sinh(decOf(x, p)), p);
}

export function cosh(x, policy) {
  const p = asPolicy(policy);
  if (x.kind === 'exact' && x.value.isZero()) return CalcNumber.fromInt(1);
  return finishDecimal(p.decimal.cosh(decOf(x, p)), p);
}

export function tanh(x, policy) {
  const p = asPolicy(policy);
  if (x.kind === 'exact' && x.value.isZero()) return CalcNumber.fromInt(0);
  return finishDecimal(p.decimal.tanh(decOf(x, p)), p);
}

export function asinh(x, policy) {
  const p = asPolicy(policy);
  if (x.kind === 'exact' && x.value.isZero()) return CalcNumber.fromInt(0);
  return finishDecimal(p.decimal.asinh(decOf(x, p)), p);
}

export function acosh(x, policy) {
  const p = asPolicy(policy);
  if (x.kind === 'exact') {
    if (x.value.lt(1n)) throw domainError('Arcosh is defined for x >= 1');
    if (x.value.eq(1n)) return CalcNumber.fromInt(0);
  } else if (x.value.lt(Decimal.ONE)) {
    throw domainError('Arcosh is defined for x >= 1');
  }
  return finishDecimal(p.decimal.acosh(decOf(x, p)), p);
}

export function atanh(x, policy) {
  const p = asPolicy(policy);
  if (x.kind === 'exact') {
    if (x.value.abs().gte(1n)) throw domainError('Arctanh is defined on (-1, 1)');
    if (x.value.isZero()) return CalcNumber.fromInt(0);
  } else if (x.value.abs().gte(Decimal.ONE)) {
    throw domainError('Arctanh is defined on (-1, 1)');
  }
  return finishDecimal(p.decimal.atanh(decOf(x, p)), p);
}

// ---------------------------------------------------------------------------
// Integer functions
// ---------------------------------------------------------------------------

export function factorial(x) {
  const n = toNonNegativeBigInt(x, 'Factorial');
  return new CalcNumber('exact', new Rational(bigintFactorial(n), 1n), false);
}

export function binomial(n, k) {
  const N = toNonNegativeBigInt(n, 'Binomial coefficient');
  const K = toNonNegativeBigInt(k, 'Binomial coefficient');
  return new CalcNumber('exact', new Rational(bigintBinomial(N, K), 1n), false);
}

export function permutation(n, k) {
  const N = toNonNegativeBigInt(n, 'Permutation');
  const K = toNonNegativeBigInt(k, 'Permutation');
  return new CalcNumber('exact', new Rational(bigintPermutation(N, K), 1n), false);
}

function rationalOfExactOrDecimal(v) {
  if (v.kind === 'exact') return v.value;
  return v.value.toRational();
}

function integerPairResult(result, a, b) {
  if (a.kind === 'exact' && b.kind === 'exact') {
    return new CalcNumber('exact', result, a.decimalHint || b.decimalHint);
  }
  return new CalcNumber('decimal', Decimal.fromRational(result, 40, 'half-even'), false);
}

export function gcd(a, b) {
  const ra = rationalOfExactOrDecimal(a);
  const rb = rationalOfExactOrDecimal(b);
  return integerPairResult(ra.gcd(rb), a, b);
}

export function lcm(a, b) {
  const ra = rationalOfExactOrDecimal(a);
  const rb = rationalOfExactOrDecimal(b);
  return integerPairResult(ra.lcm(rb), a, b);
}

export function mod(a, b) {
  const ra = rationalOfExactOrDecimal(a);
  const rb = rationalOfExactOrDecimal(b);
  if (rb.isZero()) throw divisionByZero();
  return integerPairResult(ra.mod(rb), a, b);
}

export function rem(a, b) {
  const ra = rationalOfExactOrDecimal(a);
  const rb = rationalOfExactOrDecimal(b);
  if (rb.isZero()) throw divisionByZero();
  return integerPairResult(ra.rem(rb), a, b);
}

export function floor(x) {
  if (x.kind === 'exact') return new CalcNumber('exact', new Rational(x.value.floor(), 1n), false);
  return new CalcNumber('exact', new Rational(x.value.floorBigInt(), 1n), false);
}

export function ceil(x) {
  if (x.kind === 'exact') return new CalcNumber('exact', new Rational(x.value.ceil(), 1n), false);
  return new CalcNumber('exact', new Rational(x.value.ceilBigInt(), 1n), false);
}

export function trunc(x) {
  if (x.kind === 'exact') return new CalcNumber('exact', new Rational(x.value.trunc(), 1n), false);
  return new CalcNumber('exact', new Rational(x.value.truncBigInt(), 1n), false);
}

/**
 * Round to an integer. For decimals the rounding is applied to the value as
 * stored; use roundTo() to round to a fixed number of decimal places.
 */
export function round(x, mode = 'half-even') {
  const m = normalizeRounding(mode);
  if (x.kind === 'exact') return new CalcNumber('exact', new Rational(x.value.round(m), 1n), false);
  return new CalcNumber('exact', new Rational(x.value.roundToBigInt(m), 1n), false);
}

/**
 * Round to `digits` decimal places (negative digits round to tens, hundreds...).
 */
export function roundTo(x, digits = 0, mode = 'half-even', policy) {
  const p = asPolicy(policy);
  if (!Number.isInteger(digits) || Math.abs(digits) > 100000) {
    throw new CalcError(ErrorCodes.INVALID_INPUT, 'Round digits must be an integer');
  }
  const m = normalizeRounding(mode);
  const r = rationalOfExactOrDecimal(x);
  let result;
  if (digits >= 0) {
    const scale = 10n ** BigInt(digits);
    result = new Rational(r.mul(scale).round(m), scale);
  } else {
    const scale = 10n ** BigInt(-digits);
    result = new Rational(r.div(scale).round(m) * scale, 1n);
  }
  if (x.kind === 'exact') return new CalcNumber('exact', result, x.decimalHint || digits >= 0);
  return finishDecimal(Decimal.fromRational(result, workPrecision(p), 'half-even'), p);
}

export function sign(x) {
  return new CalcNumber('exact', new Rational(BigInt(x.sign()), 1n), false);
}

// ---------------------------------------------------------------------------
// Comparison
// ---------------------------------------------------------------------------

export function cmp(a, b, policy) {
  const p = asPolicy(policy);
  if (a.kind === 'exact' && b.kind === 'exact') return a.value.cmp(b.value);
  if (a.kind === 'decimal' && b.kind === 'decimal') return a.value.cmp(b.value);
  // Mixed: evaluate both at a precision beyond the decimal operand's digits.
  const decOperand = a.kind === 'decimal' ? a.value : b.value;
  const precision = Math.max(60, decOperand.digitCount() + 20);
  const da = a.kind === 'decimal' ? a.value : Decimal.fromRational(a.value, precision, 'half-even');
  const db = b.kind === 'decimal' ? b.value : Decimal.fromRational(b.value, precision, 'half-even');
  return da.cmp(db);
}

export function eq(a, b, policy) { return cmp(a, b, policy) === 0; }
export function lt(a, b, policy) { return cmp(a, b, policy) < 0; }
export function lte(a, b, policy) { return cmp(a, b, policy) <= 0; }
export function gt(a, b, policy) { return cmp(a, b, policy) > 0; }
export function gte(a, b, policy) { return cmp(a, b, policy) >= 0; }

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

export function piValue(policy) {
  const p = asPolicy(policy);
  return finishDecimal(p.decimal.pi(), p);
}

export function eValue(policy) {
  const p = asPolicy(policy);
  return finishDecimal(p.decimal.e(), p);
}

export function tauValue(policy) {
  const p = asPolicy(policy);
  return finishDecimal(p.decimal.mul(p.decimal.pi(), Decimal.TWO), p);
}

export function phiValue(policy) {
  const p = asPolicy(policy);
  const ctx = p.decimal;
  const root = ctx.sqrt(Decimal.fromInt(5));
  return finishDecimal(ctx.div(ctx.add(Decimal.ONE, root), Decimal.TWO), p);
}

// ---------------------------------------------------------------------------
// Formatting
// ---------------------------------------------------------------------------

export function formatValue(value, options = {}) {
  const p = asPolicy(options);
  const precision = options.precision ?? p.precision;
  const rounding = options.rounding ?? p.rounding;
  const style = options.style;
  if (value.kind === 'exact') {
    const r = value.value;
    if (r.d === 1n) return fmt.formatInteger(r.n, options);
    if (p.mode === 'decimal' || style === 'decimal' || style === 'scientific' || style === 'engineering' || style === 'recurring' || style === 'mixed') {
      return fmt.formatRational(r, { ...options, style: style ?? 'decimal', precision, rounding });
    }
    if (p.mode === 'auto' && (style === undefined || style === 'auto') && value.decimalHint && fmt.terminatingDecimal(r)) {
      return fmt.formatRational(r, { ...options, style: 'decimal', precision, rounding });
    }
    return fmt.formatRational(r, { ...options, style: 'fraction' });
  }
  return fmt.formatDecimal(value.value, { ...options, precision, rounding });
}

export function toLatexValue(value, options = {}) {
  const p = asPolicy(options);
  const precision = options.precision ?? p.precision;
  const rounding = options.rounding ?? p.rounding;
  const style = options.style;
  if (value.kind === 'exact') {
    const r = value.value;
    if (r.d === 1n) return r.n.toString();
    if (p.mode === 'decimal' || style === 'decimal' || style === 'scientific' || style === 'engineering' || style === 'recurring' || style === 'mixed') {
      return fmt.toLatexRational(r, { ...options, style: style ?? 'decimal', precision, rounding });
    }
    if (p.mode === 'auto' && (style === undefined || style === 'auto') && value.decimalHint && fmt.terminatingDecimal(r)) {
      return fmt.toLatexRational(r, { ...options, style: 'decimal', precision, rounding });
    }
    return fmt.toLatexRational(r, { ...options, style: 'fraction' });
  }
  return fmt.toLatexDecimal(value.value, { ...options, precision, rounding });
}

/** JSON string round-trip helpers for session persistence. */
export function serializeValue(value) {
  return JSON.stringify(value.toJSON());
}

export function deserializeValue(text) {
  return CalcNumber.fromJSON(JSON.parse(text));
}

export default CalcNumber;
