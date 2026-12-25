/**
 * Complex numbers with an exact Gaussian-rational representation and a
 * double-precision fallback.
 *
 * A Complex value keeps exact Rational real and imaginary parts whenever both
 * inputs are exact (integers, decimal literals, or Rational values). Operations
 * stay exact while both operands are exact; transcendental functions fall back
 * to double precision and return inexact values. Branch choices follow the
 * usual principal branches: arg in (-pi, pi], log cut on the negative real
 * axis, sqrt with non-negative real part, and the standard inverse-function
 * cuts documented on each method.
 */

import {
  Rational,
  NumericError,
  DivisionByZeroError,
  fractionString,
  formatFloat,
} from './numeric.js';

export class ComplexError extends NumericError {
  constructor(message, code = 'ERR_COMPLEX') {
    super(message, code);
    this.name = 'ComplexError';
  }
}

const MAX_EXACT_EXPONENT = 10000n;

function normalizeZero(x) {
  return x === 0 ? 0 : x;
}

function partToRational(value) {
  if (value instanceof Rational) return value;
  if (typeof value === 'bigint') return new Rational(value, 1n);
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return null;
    return Rational.fromNumber(value);
  }
  throw new TypeError('Complex parts must be numbers, BigInts, or Rational values');
}

function partToNumber(value) {
  if (value instanceof Rational) return value.toNumber();
  if (typeof value === 'bigint') return Number(value);
  if (typeof value === 'number') return value;
  throw new TypeError('Complex parts must be numbers, BigInts, or Rational values');
}

function isExactZeroPart(rat) {
  return rat !== null && rat.n === 0n;
}

function rationalSign(rat) {
  return rat.n < 0n ? -1 : rat.n > 0n ? 1 : 0;
}

/** Continued-fraction approximation of a double by a small rational. */
function approximateRational(x, maxDenominator = 10000) {
  if (!Number.isFinite(x)) return null;
  if (x === 0) return Rational.ZERO;
  if (Math.abs(x) < 1e-15) return Rational.ZERO;
  const sign = x < 0 ? -1n : 1n;
  const ax = Math.abs(x);
  if (ax > 1e15) {
    const integer = BigInt(Math.round(ax));
    return new Rational(sign * integer, 1n);
  }
  let h0 = 0n;
  let h1 = 1n;
  let k0 = 1n;
  let k1 = 0n;
  let frac = ax;
  const limit = BigInt(maxDenominator);
  for (let i = 0; i < 64; i += 1) {
    const a = Math.floor(frac);
    const h2 = BigInt(a) * h1 + h0;
    const k2 = BigInt(a) * k1 + k0;
    if (k2 > limit) break;
    h0 = h1;
    h1 = h2;
    k0 = k1;
    k1 = k2;
    const rem = frac - a;
    if (rem < 1e-14) break;
    frac = 1 / rem;
    if (!Number.isFinite(frac)) break;
  }
  if (k1 === 0n) return null;
  return new Rational(sign * h1, k1);
}

function tryExactRootCandidate(candidateNumeric, degree, target) {
  if (!Number.isFinite(candidateNumeric.re) || !Number.isFinite(candidateNumeric.im)) return null;
  const maxDen = degree <= 4 ? 10000 : degree <= 8 ? 1000 : 200;
  const reRat = approximateRational(candidateNumeric.re, maxDen);
  const imRat = approximateRational(candidateNumeric.im, maxDen);
  if (!reRat || !imRat) return null;
  if (reRat.n === 0n && imRat.n === 0n) return null;
  const candidate = Complex.fromRat(reRat, imRat);
  try {
    const powered = candidate.powInt(degree);
    if (powered.exact && powered.equals(target)) return candidate;
  } catch {
    return null;
  }
  return null;
}

/** Principal square root of an exact Gaussian rational, or null if not rational. */
function exactSqrtOfExact(z) {
  if (!z.exact) return null;
  const a = z.reRat;
  const b = z.imRat;
  if (a.isZero() && b.isZero()) return Complex.ZERO;
  if (b.isZero()) {
    if (a.sign() > 0) {
      const s = a.sqrtExact();
      return s ? Complex.fromRat(s, Rational.ZERO) : null;
    }
    const s = a.abs().sqrtExact();
    return s ? Complex.fromRat(Rational.ZERO, s) : null;
  }
  const normSquared = a.mul(a).add(b.mul(b));
  const magnitude = normSquared.sqrtExact();
  if (!magnitude) return null;
  const half = new Rational(1n, 2n);
  const uSquared = magnitude.add(a).mul(half);
  const vSquared = magnitude.sub(a).mul(half);
  const u = uSquared.sqrtExact();
  const v = vSquared.sqrtExact();
  if (!u || !v) return null;
  const uu = u.sign() < 0 ? u.neg() : u;
  const vv = b.sign() < 0 ? v.neg() : v;
  return Complex.fromRat(uu, vv);
}

function exactRootOfExact(z, degree) {
  if (!z.exact) return null;
  if (z.isZero()) return Complex.ZERO;
  if (degree === 1) return z;
  if (degree === 2) return exactSqrtOfExact(z);
  if (z.imRat.isZero() && z.reRat.sign() > 0) {
    const root = z.reRat.nthRootExact(degree);
    if (root) return Complex.fromRat(root, Rational.ZERO);
  }
  if (degree > 32) return null;
  const numeric = z.rootNumeric(degree);
  return tryExactRootCandidate(numeric, degree, z);
}

function floatMul(a, b) {
  return Complex.fromFloat(
    a.re * b.re - a.im * b.im,
    a.re * b.im + a.im * b.re,
  );
}

function floatDiv(a, b) {
  const c = b.re;
  const d = b.im;
  if (c === 0 && d === 0) throw new DivisionByZeroError();
  const x = a.re;
  const y = a.im;
  if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(c) || !Number.isFinite(d)) {
    const denominator = c * c + d * d;
    return Complex.fromFloat((x * c + y * d) / denominator, (y * c - x * d) / denominator);
  }
  if (Math.abs(c) >= Math.abs(d)) {
    const r = d / c;
    const den = c + d * r;
    return Complex.fromFloat((x + y * r) / den, (y - x * r) / den);
  }
  const r = c / d;
  const den = c * r + d;
  return Complex.fromFloat((x * r + y) / den, (y * r - x) / den);
}

function floatPowInt(base, exponentBigInt) {
  const negative = exponentBigInt < 0n;
  let e = negative ? -exponentBigInt : exponentBigInt;
  if (e === 0n) return Complex.ONE;
  if (base.re === 0 && base.im === 0) {
    if (negative) throw new DivisionByZeroError();
    return Complex.ZERO;
  }
  let result = Complex.ONE;
  let factor = base;
  while (e > 0n) {
    if (e & 1n) result = floatMul(result, factor);
    e >>= 1n;
    if (e > 0n) factor = floatMul(factor, factor);
  }
  return negative ? floatDiv(Complex.ONE, result) : result;
}

// ---------------------------------------------------------------------------
// Exact trigonometric values for rational degrees
// ---------------------------------------------------------------------------

const HALF = new Rational(1n, 2n);
const NEG_HALF = new Rational(-1n, 2n);

const SIN_EXACT_DEGREES = new Map([
  [0, Rational.ZERO],
  [30, HALF],
  [90, Rational.ONE],
  [150, HALF],
  [180, Rational.ZERO],
  [210, NEG_HALF],
  [270, new Rational(-1n, 1n)],
  [330, NEG_HALF],
]);

const COS_EXACT_DEGREES = new Map([
  [0, Rational.ONE],
  [60, HALF],
  [90, Rational.ZERO],
  [120, NEG_HALF],
  [180, new Rational(-1n, 1n)],
  [240, NEG_HALF],
  [270, Rational.ZERO],
  [300, HALF],
]);

const TAN_EXACT_DEGREES = new Map([
  [0, Rational.ZERO],
  [45, Rational.ONE],
  [135, new Rational(-1n, 1n)],
  [180, Rational.ZERO],
  [225, Rational.ONE],
  [315, new Rational(-1n, 1n)],
]);

function reduceIntegerDegrees(degrees) {
  if (!(degrees instanceof Rational) || !degrees.isInteger()) return null;
  let k = degrees.n % 360n;
  if (k < 0n) k += 360n;
  return Number(k);
}

/**
 * Exact value of sin, cos, or tan at an exact degree measure when the result
 * is rational. Returns { value: Complex }, { undefined: true } for tan poles,
 * or null when no rational value exists.
 */
export function exactTrigFromDegrees(degrees, fn) {
  if (!(degrees instanceof Rational)) degrees = Rational.of(degrees);
  const k = reduceIntegerDegrees(degrees);
  if (k === null) return null;
  if (fn === 'sin') {
    const value = SIN_EXACT_DEGREES.get(k);
    return value === undefined ? null : { value: Complex.fromRat(value, Rational.ZERO) };
  }
  if (fn === 'cos') {
    const value = COS_EXACT_DEGREES.get(k);
    return value === undefined ? null : { value: Complex.fromRat(value, Rational.ZERO) };
  }
  if (fn === 'tan') {
    if (k === 90 || k === 270) return { undefined: true };
    const value = TAN_EXACT_DEGREES.get(k);
    return value === undefined ? null : { value: Complex.fromRat(value, Rational.ZERO) };
  }
  throw new RangeError(`Unknown trigonometric function: ${fn}`);
}

/** Exact polar form for a rational radius and an exact degree measure when possible. */
export function exactPolarDegrees(radius, degrees) {
  if (!(radius instanceof Rational)) radius = Rational.of(radius);
  if (!(degrees instanceof Rational)) degrees = Rational.of(degrees);
  const k = reduceIntegerDegrees(degrees);
  if (k === null) return null;
  const sin = SIN_EXACT_DEGREES.get(k);
  const cos = COS_EXACT_DEGREES.get(k);
  if (sin === undefined || cos === undefined) return null;
  return Complex.fromRat(radius.mul(cos), radius.mul(sin));
}

const SQRT3_OVER_2 = Math.sqrt(3) / 2;
const SQRT2_OVER_2 = Math.SQRT1_2;

const SPECIAL_SIN_DEGREES = new Map([
  [0, 0], [30, 0.5], [45, SQRT2_OVER_2], [60, SQRT3_OVER_2],
  [90, 1], [120, SQRT3_OVER_2], [135, SQRT2_OVER_2], [150, 0.5],
  [180, 0], [210, -0.5], [225, -SQRT2_OVER_2], [240, -SQRT3_OVER_2],
  [270, -1], [300, -SQRT3_OVER_2], [315, -SQRT2_OVER_2], [330, -0.5],
]);

const SPECIAL_COS_DEGREES = new Map([
  [0, 1], [30, SQRT3_OVER_2], [45, SQRT2_OVER_2], [60, 0.5],
  [90, 0], [120, -0.5], [135, -SQRT2_OVER_2], [150, -SQRT3_OVER_2],
  [180, -1], [210, -SQRT3_OVER_2], [225, -SQRT2_OVER_2], [240, -0.5],
  [270, 0], [300, 0.5], [315, SQRT2_OVER_2], [330, SQRT3_OVER_2],
]);

/**
 * Double-precision sin/cos for integer degree measures that are multiples of
 * 15 degrees, using exact radical values where they avoid rounding drift.
 * Returns null when the angle is not a special multiple.
 */
export function specialSinCosDegrees(degrees) {
  if (typeof degrees !== 'number' || !Number.isFinite(degrees)) return null;
  const rounded = Math.round(degrees);
  if (Math.abs(degrees - rounded) > 1e-12) return null;
  let k = rounded % 360;
  if (k < 0) k += 360;
  if (k % 15 !== 0) return null;
  // Multiples of 15 that are not multiples of 30 or 45 are computed directly.
  const sinTable = SPECIAL_SIN_DEGREES.get(k);
  const cosTable = SPECIAL_COS_DEGREES.get(k);
  if (sinTable !== undefined && cosTable !== undefined) {
    return { sin: sinTable, cos: cosTable };
  }
  const rad = (k * Math.PI) / 180;
  return { sin: Math.sin(rad), cos: Math.cos(rad) };
}

/**
 * Complex number with exact Gaussian-rational parts when possible.
 * Instances expose numeric `re` and `im` plus exact `reRat`/`imRat` when
 * `exact` is true.
 */
export class Complex {
  constructor(re = 0, im = 0) {
    const reRat = partToRational(re);
    const imRat = partToRational(im);
    if (reRat !== null && imRat !== null) {
      this.exact = true;
      this.reRat = reRat;
      this.imRat = imRat;
      this.re = normalizeZero(reRat.toNumber());
      this.im = normalizeZero(imRat.toNumber());
    } else {
      this.exact = false;
      this.reRat = null;
      this.imRat = null;
      this.re = normalizeZero(partToNumber(re));
      this.im = normalizeZero(partToNumber(im));
    }
  }

  static fromRat(reRat, imRat = Rational.ZERO) {
    return new Complex(
      reRat instanceof Rational ? reRat : Rational.of(reRat),
      imRat instanceof Rational ? imRat : Rational.of(imRat),
    );
  }

  static fromFloat(re = 0, im = 0) {
    const value = Object.create(Complex.prototype);
    value.exact = false;
    value.reRat = null;
    value.imRat = null;
    value.re = normalizeZero(Number(re));
    value.im = normalizeZero(Number(im));
    return value;
  }

  static fromNumber(re = 0, im = 0) {
    return new Complex(re, im);
  }

  static from(value) {
    if (value instanceof Complex) return value;
    if (value instanceof Rational || typeof value === 'bigint' || typeof value === 'number') {
      return new Complex(value, 0);
    }
    throw new TypeError('Cannot convert value to a Complex number');
  }

  static of(value) {
    return Complex.from(value);
  }

  static fromPolar(radius, theta, unitOrOptions = 'rad') {
    const unit = typeof unitOrOptions === 'string'
      ? unitOrOptions
      : (unitOrOptions && unitOrOptions.unit) || 'rad';
    if (!['rad', 'deg', 'grad'].includes(unit)) {
      throw new RangeError(`Unknown angle unit: ${unit}`);
    }
    const radiusValue = radius instanceof Complex ? radius.re : partToNumber(radius);
    const thetaValue = theta instanceof Complex
      ? (theta.isReal() ? theta.re : NaN)
      : theta instanceof Rational
        ? theta.toNumber()
        : partToNumber(theta);
    if (!Number.isFinite(radiusValue) || !Number.isFinite(thetaValue)) {
      return Complex.fromFloat(NaN, NaN);
    }
    if (radius instanceof Rational || typeof radius === 'number' || typeof radius === 'bigint' || radius instanceof Complex) {
      let rRat = null;
      if (radius instanceof Rational) rRat = radius;
      else if (radius instanceof Complex) {
        if (radius.exact && radius.imRat.n === 0n) rRat = radius.reRat;
      } else {
        rRat = partToRational(radius);
      }
      if (rRat !== null) {
        const thetaRat = theta instanceof Rational
          ? theta
          : theta instanceof Complex
            ? (theta.exact && theta.imRat.n === 0n ? theta.reRat : null)
            : partToRational(theta);
        if (unit === 'deg') {
          if (thetaRat !== null) {
            const exact = exactPolarDegrees(rRat, thetaRat);
            if (exact) return exact;
          }
        } else if (unit === 'grad') {
          if (thetaRat !== null) {
            const degrees = thetaRat.mul(new Rational(9n, 10n));
            const exact = exactPolarDegrees(rRat, degrees);
            if (exact) return exact;
          }
        } else if (thetaValue === 0) {
          return Complex.fromRat(rRat, Rational.ZERO);
        }
      }
    }
    const radians = unit === 'deg'
      ? (thetaValue * Math.PI) / 180
      : unit === 'grad'
        ? (thetaValue * Math.PI) / 200
        : thetaValue;
    if (unit === 'deg' || unit === 'grad') {
      const degrees = unit === 'deg' ? thetaValue : thetaValue * 0.9;
      const special = specialSinCosDegrees(degrees);
      if (special) {
        return Complex.fromFloat(radiusValue * special.cos, radiusValue * special.sin);
      }
    }
    return Complex.fromFloat(radiusValue * Math.cos(radians), radiusValue * Math.sin(radians));
  }

  static cis(theta, unit = 'rad') {
    return Complex.fromPolar(1, theta, unit);
  }

  // -------------------------------------------------------------------------
  // Inspection
  // -------------------------------------------------------------------------

  isExact() {
    return this.exact;
  }

  isReal() {
    return this.exact ? this.imRat.n === 0n : this.im === 0;
  }

  isImaginary() {
    return this.exact ? this.reRat.n === 0n : this.re === 0;
  }

  isZero() {
    if (this.exact) return this.reRat.n === 0n && this.imRat.n === 0n;
    return this.re === 0 && this.im === 0;
  }

  isFinite() {
    return Number.isFinite(this.re) && Number.isFinite(this.im);
  }

  isNaN() {
    return Number.isNaN(this.re) || Number.isNaN(this.im);
  }

  isInteger() {
    if (this.exact) return this.reRat.isInteger() && this.imRat.isInteger();
    return Number.isInteger(this.re) && Number.isInteger(this.im);
  }

  clone() {
    return this.exact ? Complex.fromRat(this.reRat, this.imRat) : Complex.fromFloat(this.re, this.im);
  }

  // -------------------------------------------------------------------------
  // Basic arithmetic
  // -------------------------------------------------------------------------

  neg() {
    if (this.exact) return Complex.fromRat(this.reRat.neg(), this.imRat.neg());
    return Complex.fromFloat(-this.re, -this.im);
  }

  conjugate() {
    if (this.exact) return Complex.fromRat(this.reRat, this.imRat.neg());
    return Complex.fromFloat(this.re, -this.im);
  }

  conj() {
    return this.conjugate();
  }

  add(other) {
    const o = Complex.from(other);
    if (this.exact && o.exact) {
      return Complex.fromRat(this.reRat.add(o.reRat), this.imRat.add(o.imRat));
    }
    return Complex.fromFloat(this.re + o.re, this.im + o.im);
  }

  sub(other) {
    const o = Complex.from(other);
    if (this.exact && o.exact) {
      return Complex.fromRat(this.reRat.sub(o.reRat), this.imRat.sub(o.imRat));
    }
    return Complex.fromFloat(this.re - o.re, this.im - o.im);
  }

  mul(other) {
    const o = Complex.from(other);
    if (this.exact && o.exact) {
      return Complex.fromRat(
        this.reRat.mul(o.reRat).sub(this.imRat.mul(o.imRat)),
        this.reRat.mul(o.imRat).add(this.imRat.mul(o.reRat)),
      );
    }
    return Complex.fromFloat(
      this.re * o.re - this.im * o.im,
      this.re * o.im + this.im * o.re,
    );
  }

  div(other) {
    const o = Complex.from(other);
    if (this.exact && o.exact) {
      if (o.reRat.n === 0n && o.imRat.n === 0n) throw new DivisionByZeroError();
      const denominator = o.reRat.mul(o.reRat).add(o.imRat.mul(o.imRat));
      return Complex.fromRat(
        this.reRat.mul(o.reRat).add(this.imRat.mul(o.imRat)).div(denominator),
        this.imRat.mul(o.reRat).sub(this.reRat.mul(o.imRat)).div(denominator),
      );
    }
    if (o.re === 0 && o.im === 0) throw new DivisionByZeroError();
    return floatDiv(this, o);
  }

  inv() {
    if (this.exact) {
      const denominator = this.reRat.mul(this.reRat).add(this.imRat.mul(this.imRat));
      if (denominator.n === 0n) throw new DivisionByZeroError();
      return Complex.fromRat(this.reRat.div(denominator), this.imRat.neg().div(denominator));
    }
    if (this.re === 0 && this.im === 0) throw new DivisionByZeroError();
    return floatDiv(Complex.ONE, this);
  }

  // -------------------------------------------------------------------------
  // Magnitude, argument, polar form
  // -------------------------------------------------------------------------

  abs() {
    if (this.exact) {
      const exact = this.absExact();
      if (exact) return exact.toNumber();
    }
    return Math.hypot(this.re, this.im);
  }

  /** Exact magnitude when |z| is rational, otherwise null. */
  absExact() {
    if (!this.exact) return null;
    const normSquared = this.reRat.mul(this.reRat).add(this.imRat.mul(this.imRat));
    return normSquared.sqrtExact();
  }

  arg() {
    if (this.isZero()) return 0;
    const angle = Math.atan2(this.im, this.re);
    return normalizeZero(angle);
  }

  argDegrees() {
    return (this.arg() * 180) / Math.PI;
  }

  argGradians() {
    return (this.arg() * 200) / Math.PI;
  }

  toPolar(options = {}) {
    const unit = typeof options === 'string' ? options : options.unit || 'rad';
    if (!['rad', 'deg', 'grad'].includes(unit)) throw new RangeError(`Unknown angle unit: ${unit}`);
    const r = this.abs();
    const theta = unit === 'deg' ? this.argDegrees() : unit === 'grad' ? this.argGradians() : this.arg();
    return { r, theta, unit };
  }

  // -------------------------------------------------------------------------
  // Powers and roots
  // -------------------------------------------------------------------------

  powInt(exponent) {
    let e;
    if (typeof exponent === 'bigint') e = exponent;
    else if (typeof exponent === 'number' && Number.isInteger(exponent)) e = BigInt(exponent);
    else throw new NumericError('Exponent must be an integer', 'ERR_BAD_EXPONENT');
    if (e === 0n) return Complex.ONE;
    if (this.exact && (e < 0n ? -e : e) <= MAX_EXACT_EXPONENT) {
      let base = this;
      let result = Complex.ONE;
      let negative = e < 0n;
      let k = negative ? -e : e;
      while (k > 0n) {
        if (k & 1n) result = result.mul(base);
        k >>= 1n;
        if (k > 0n) base = base.mul(base);
      }
      if (negative) {
        if (result.isZero()) throw new DivisionByZeroError();
        result = result.inv();
      }
      return result;
    }
    return floatPowInt(this, e);
  }

  rootNumeric(degree) {
    if (this.isZero()) return Complex.fromFloat(0, 0);
    const r = Math.pow(this.abs(), 1 / degree);
    const theta = this.arg() / degree;
    return Complex.fromFloat(r * Math.cos(theta), r * Math.sin(theta));
  }

  /** Principal n-th root; exact when the root is a Gaussian rational. */
  root(degree) {
    if (typeof degree !== 'number' || !Number.isInteger(degree) || degree < 1) {
      throw new NumericError('Root degree must be a positive integer', 'ERR_BAD_ROOT');
    }
    if (degree === 1) return this.clone();
    if (this.isZero()) return this.exact ? Complex.ZERO : Complex.fromFloat(0, 0);
    if (degree === 2) return this.sqrt();
    if (this.exact) {
      const exact = exactRootOfExact(this, degree);
      if (exact) return exact;
    }
    return this.rootNumeric(degree);
  }

  nthRoot(degree) {
    return this.root(degree);
  }

  /** All n roots in de Moivre order, starting with the principal root. */
  roots(degree) {
    if (typeof degree !== 'number' || !Number.isInteger(degree) || degree < 1) {
      throw new NumericError('Root degree must be a positive integer', 'ERR_BAD_ROOT');
    }
    if (degree > 10000) throw new RangeError('Too many roots requested');
    if (degree === 1) return [this.clone()];
    if (this.isZero()) {
      const zero = this.exact ? Complex.ZERO : Complex.fromFloat(0, 0);
      return Array.from({ length: degree }, () => zero);
    }
    if (this.exact && degree === 2) {
      const principal = this.sqrt();
      if (principal.exact) return [principal, principal.neg()];
    }
    const r = Math.pow(this.abs(), 1 / degree);
    const baseAngle = this.arg() / degree;
    const result = [];
    for (let k = 0; k < degree; k += 1) {
      const angle = baseAngle + (2 * Math.PI * k) / degree;
      const numeric = Complex.fromFloat(r * Math.cos(angle), r * Math.sin(angle));
      let value = numeric;
      if (this.exact && degree <= 32) {
        const exact = tryExactRootCandidate(numeric, degree, this);
        if (exact) value = exact;
      }
      result.push(value);
    }
    return result;
  }

  /** General complex power using the principal branch z^w = exp(w ln z). */
  pow(exponent) {
    const w = Complex.from(exponent);
    if (w.isZero()) return Complex.ONE;
    if (this.isZero()) {
      if (w.exact && w.imRat.n === 0n) {
        const sign = rationalSign(w.reRat);
        if (sign > 0) return this.exact ? Complex.ZERO : Complex.fromFloat(0, 0);
        if (sign < 0) throw new DivisionByZeroError('Zero cannot be raised to a negative power');
        return Complex.ONE;
      }
      const reSign = w.re > 0 ? 1 : w.re < 0 ? -1 : 0;
      if (reSign > 0) return Complex.fromFloat(0, 0);
      if (reSign < 0) throw new DivisionByZeroError('Zero cannot be raised to a negative power');
      throw new ComplexError('Zero raised to a non-real exponent is undefined', 'ERR_DOMAIN');
    }
    if (this.exact && this.isReal() && this.reRat.equals(1n)) return Complex.ONE;
    if (w.exact && w.imRat.n === 0n) {
      const q = w.reRat.d;
      const p = w.reRat.n;
      if (q === 1n) return this.powInt(p);
      if (q <= 64n) {
        const root = this.root(Number(q));
        return root.powInt(p);
      }
    }
    return w.mul(this.ln()).exp();
  }

  // -------------------------------------------------------------------------
  // Elementary functions
  // -------------------------------------------------------------------------

  exp() {
    if (this.exact && this.reRat.n === 0n && this.imRat.n === 0n) return Complex.ONE;
    if (this.re === 0 && this.im === 0) return Complex.ONE;
    const magnitude = Math.exp(this.re);
    return Complex.fromFloat(magnitude * Math.cos(this.im), magnitude * Math.sin(this.im));
  }

  ln() {
    if (this.isZero()) return Complex.fromFloat(-Infinity, 0);
    if (this.exact && this.isReal() && this.reRat.equals(1n)) return Complex.ZERO;
    return Complex.fromFloat(Math.log(this.abs()), this.arg());
  }

  log(base = 10) {
    if (this.exact && this.isReal() && this.reRat.equals(1n)) return Complex.ZERO;
    const b = Complex.from(base);
    if (b.isZero()) throw new ComplexError('Logarithm base must be non-zero', 'ERR_DOMAIN');
    if (b.exact && b.isReal() && b.reRat.equals(1n)) {
      throw new ComplexError('Logarithm base 1 is undefined', 'ERR_DOMAIN');
    }
    if (this.exact && this.isReal() && this.reRat.sign() > 0 && b.exact && b.isReal() && b.reRat.sign() > 0) {
      const exact = exactIntegerLog(this.reRat, b.reRat);
      if (exact !== null) return Complex.fromRat(new Rational(exact, 1n), Rational.ZERO);
    }
    return this.ln().div(b.ln());
  }

  log10() {
    return this.log(10);
  }

  log2() {
    return this.log(2);
  }

  sqrt() {
    if (this.exact) {
      const exact = exactSqrtOfExact(this);
      if (exact) return exact;
    }
    if (this.isZero()) return Complex.fromFloat(0, 0);
    const x = this.re;
    const y = this.im;
    if (y === 0) {
      if (x >= 0) return Complex.fromFloat(Math.sqrt(x), 0);
      return Complex.fromFloat(0, Math.sqrt(-x));
    }
    const r = Math.hypot(x, y);
    if (x >= 0) {
      const u = Math.sqrt(r / 2 + x / 2);
      const v = y / (2 * u);
      return Complex.fromFloat(u, v);
    }
    const v = Math.sign(y) * Math.sqrt(r / 2 - x / 2);
    const u = y / (2 * v);
    return Complex.fromFloat(u, v);
  }

  cbrt() {
    return this.root(3);
  }

  // Trigonometric functions -------------------------------------------------

  sin() {
    if (this.exact && this.isZero()) return Complex.ZERO;
    const x = this.re;
    const y = this.im;
    if (y === 0) return Complex.fromFloat(Math.sin(x), 0);
    return Complex.fromFloat(Math.sin(x) * Math.cosh(y), Math.cos(x) * Math.sinh(y));
  }

  cos() {
    if (this.exact && this.isZero()) return Complex.ONE;
    const x = this.re;
    const y = this.im;
    if (y === 0) return Complex.fromFloat(Math.cos(x), 0);
    return Complex.fromFloat(Math.cos(x) * Math.cosh(y), -Math.sin(x) * Math.sinh(y));
  }

  tan() {
    if (this.exact && this.isZero()) return Complex.ZERO;
    const x = this.re;
    const y = this.im;
    if (Math.abs(y) > 20) return Complex.fromFloat(0, Math.sign(y));
    const denom = Math.cos(2 * x) + Math.cosh(2 * y);
    if (denom === 0) return Complex.fromFloat(Infinity, 0);
    return Complex.fromFloat(Math.sin(2 * x) / denom, Math.sinh(2 * y) / denom);
  }

  sec() {
    return this.cos().inv();
  }

  csc() {
    return this.sin().inv();
  }

  cot() {
    return this.tan().inv();
  }

  // Hyperbolic functions ----------------------------------------------------

  sinh() {
    if (this.exact && this.isZero()) return Complex.ZERO;
    const x = this.re;
    const y = this.im;
    if (y === 0) return Complex.fromFloat(Math.sinh(x), 0);
    return Complex.fromFloat(Math.sinh(x) * Math.cos(y), Math.cosh(x) * Math.sin(y));
  }

  cosh() {
    if (this.exact && this.isZero()) return Complex.ONE;
    const x = this.re;
    const y = this.im;
    if (y === 0) return Complex.fromFloat(Math.cosh(x), 0);
    return Complex.fromFloat(Math.cosh(x) * Math.cos(y), Math.sinh(x) * Math.sin(y));
  }

  tanh() {
    if (this.exact && this.isZero()) return Complex.ZERO;
    const x = this.re;
    const y = this.im;
    if (Math.abs(x) > 20) return Complex.fromFloat(Math.sign(x), 0);
    const denom = Math.cosh(2 * x) + Math.cos(2 * y);
    if (denom === 0) return Complex.fromFloat(Infinity, 0);
    return Complex.fromFloat(Math.sinh(2 * x) / denom, Math.sin(2 * y) / denom);
  }

  sech() {
    return this.cosh().inv();
  }

  csch() {
    return this.sinh().inv();
  }

  coth() {
    return this.tanh().inv();
  }

  // Inverse trigonometric functions ----------------------------------------
  // Principal branches:
  //   asin: cuts (-inf,-1) and (1,inf); asin(2) = pi/2 + i acosh(2)
  //   acos: cuts (-inf,-1) and (1,inf)
  //   atan: cuts (-i inf,-i) and (i,i inf)

  asin() {
    if (this.exact && this.isZero()) return Complex.ZERO;
    if (this.isReal() && Math.abs(this.re) > 1) {
      const x = this.re;
      return Complex.fromFloat(
        Math.sign(x) * (Math.PI / 2),
        Math.acosh(Math.abs(x)),
      );
    }
    const iz = Complex.fromFloat(-this.im, this.re);
    const root = Complex.ONE.sub(this.mul(this)).sqrt();
    const logged = iz.add(root).ln();
    return Complex.fromFloat(logged.im, -logged.re);
  }

  acos() {
    if (this.exact && this.isReal() && this.reRat.equals(1n)) return Complex.ZERO;
    return Complex.fromFloat(Math.PI / 2, 0).sub(this.asin());
  }

  atan() {
    if (this.exact && this.isZero()) return Complex.ZERO;
    // On the imaginary branch cut, keep the principal side with Re = +pi/2.
    if (this.re === 0 && Math.abs(this.im) > 1) {
      const y = Math.abs(this.im);
      return Complex.fromFloat(Math.PI / 2, Math.sign(this.im) * 0.5 * Math.log((y + 1) / (y - 1)));
    }
    // atan(z) = (i/2) * (ln(1 - i z) - ln(1 + i z))
    const iz = Complex.fromFloat(-this.im, this.re);
    const one = Complex.ONE;
    const a = one.sub(iz).ln();
    const b = one.add(iz).ln();
    const diff = a.sub(b);
    const halfI = Complex.fromFloat(0, 0.5);
    return halfI.mul(diff);
  }

  asec() {
    return this.inv().acos();
  }

  acsc() {
    return this.inv().asin();
  }

  acot() {
    if (this.isZero()) return Complex.fromFloat(Math.PI / 2, 0);
    return this.inv().atan();
  }

  // Inverse hyperbolic functions -------------------------------------------

  asinh() {
    if (this.exact && this.isZero()) return Complex.ZERO;
    if (this.isReal()) return Complex.fromFloat(Math.asinh(this.re), 0);
    // On the imaginary branch cut outside [-i, i], keep Re >= 0.
    if (this.re === 0 && Math.abs(this.im) > 1) {
      return Complex.fromFloat(Math.acosh(Math.abs(this.im)), Math.sign(this.im) * (Math.PI / 2));
    }
    return this.add(this.mul(this).add(Complex.ONE).sqrt()).ln();
  }

  acosh() {
    if (this.exact && this.isReal() && this.reRat.equals(1n)) return Complex.ZERO;
    const z = this;
    const root = z.sub(Complex.ONE).sqrt().mul(z.add(Complex.ONE).sqrt());
    return z.add(root).ln();
  }

  atanh() {
    if (this.exact && this.isZero()) return Complex.ZERO;
    if (this.im === 0 && Math.abs(this.re) === 1) {
      throw new ComplexError('atanh is undefined at 1 and -1', 'ERR_DOMAIN');
    }
    const ratio = Complex.ONE.add(this).div(Complex.ONE.sub(this));
    return ratio.ln().mul(new Complex(new Rational(1n, 2n), 0));
  }

  asech() {
    return this.inv().acosh();
  }

  acsch() {
    return this.inv().asinh();
  }

  acoth() {
    if (this.isZero()) return Complex.fromFloat(0, Math.PI / 2);
    return this.inv().atanh();
  }

  sign() {
    if (this.isZero()) return Complex.ZERO;
    if (this.exact) {
      const magnitude = this.absExact();
      if (magnitude) return this.div(Complex.fromRat(magnitude, Rational.ZERO));
    }
    const magnitude = this.abs();
    return Complex.fromFloat(this.re / magnitude, this.im / magnitude);
  }

  // -------------------------------------------------------------------------
  // Comparison and serialization
  // -------------------------------------------------------------------------

  equals(other) {
    const o = Complex.from(other);
    if (this.exact && o.exact) {
      return this.reRat.equals(o.reRat) && this.imRat.equals(o.imRat);
    }
    return this.re === o.re && this.im === o.im;
  }

  approxEquals(other, tolerance = 1e-9) {
    const o = Complex.from(other);
    if (this.exact && o.exact && this.equals(o)) return true;
    if (this.isNaN() || o.isNaN()) return false;
    if (!this.isFinite() || !o.isFinite()) {
      return this.re === o.re && this.im === o.im;
    }
    const scale = Math.max(1, this.abs(), o.abs());
    return (
      Math.abs(this.re - o.re) <= tolerance * scale &&
      Math.abs(this.im - o.im) <= tolerance * scale
    );
  }

  toJSON() {
    if (this.exact) {
      return { exact: true, re: this.reRat.toString(), im: this.imRat.toString() };
    }
    return { exact: false, re: this.re, im: this.im };
  }

  toString() {
    if (this.exact) {
      const reStr = fractionString(this.reRat);
      const imStr = fractionString(this.imRat);
      return joinRectParts(reStr, this.imRat, imStr, this.reRat.n === 0n);
    }
    if (this.isNaN()) return 'NaN';
    const reStr = formatFloat(this.re);
    const imStr = formatFloat(this.im);
    const imSign = this.im < 0 ? -1 : 1;
    const absImStr = formatFloat(Math.abs(this.im));
    const imagTerm = this.im === 0 ? '' : (absImStr === '1' ? 'i' : `${absImStr}i`);
    if (this.re === 0 && this.im === 0) return '0';
    if (this.im === 0) return reStr;
    if (this.re === 0) return `${imSign < 0 ? '-' : ''}${imagTerm}`;
    return `${reStr}${imSign < 0 ? '-' : '+'}${imagTerm}`;
  }
}

function joinRectParts(reStr, imRat, imStr, realIsZero) {
  if (imRat.n === 0n) return reStr;
  const neg = imRat.n < 0n;
  const magnitude = imRat.abs();
  const isOne = magnitude.d === 1n && magnitude.n === 1n;
  let coeff = fractionString(magnitude);
  if (isOne) coeff = '';
  else if (coeff.includes('/')) coeff = `(${coeff})`;
  const imagTerm = `${coeff}i`;
  if (realIsZero) return `${neg ? '-' : ''}${imagTerm}`;
  return `${reStr}${neg ? '-' : '+'}${imagTerm}`;
}

/** Exact integer logarithm when value = base^k for an integer k, else null. */
function exactIntegerLog(value, base) {
  if (value.sign() <= 0 || base.sign() <= 0) return null;
  if (value.equals(1n)) return 0;
  if (base.equals(1n)) return null;
  if (value.equals(base)) return 1;
  let v = value;
  let b = base;
  let sign = 1;
  if (v.compare(1n) < 0) {
    v = v.inv();
    sign = -sign;
  }
  if (b.compare(1n) < 0) {
    b = b.inv();
    sign = -sign;
  }
  // Now v > 1 and b > 1.
  if (b.isInteger()) {
    if (!v.isInteger()) return null;
    let current = v.n;
    const baseInt = b.n;
    if (baseInt <= 1n) return null;
    let k = 0;
    while (current > 1n && k <= 1000) {
      if (current % baseInt !== 0n) return null;
      current /= baseInt;
      k += 1;
      if (current === 1n) return sign * k;
    }
    return null;
  }
  let current = v;
  let k = 0;
  while (current.compare(1n) > 0 && k <= 1000) {
    current = current.div(b);
    k += 1;
    if (current.equals(1n)) return sign * k;
    if (current.compare(1n) < 0) return null;
  }
  return null;
}

Complex.ZERO = Complex.fromRat(Rational.ZERO, Rational.ZERO);
Complex.ONE = Complex.fromRat(Rational.ONE, Rational.ZERO);
Complex.I = Complex.fromRat(Rational.ZERO, Rational.ONE);
Complex.NEG_ONE = Complex.fromRat(Rational.ONE.neg(), Rational.ZERO);

/** Factory helper. */
export function complex(re = 0, im = 0) {
  return new Complex(re, im);
}

export function fromPolar(radius, theta, unit = 'rad') {
  return Complex.fromPolar(radius, theta, unit);
}

export function cis(theta, unit = 'rad') {
  return Complex.cis(theta, unit);
}

export { Rational, NumericError, DivisionByZeroError };
