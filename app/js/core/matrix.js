/**
 * Exact matrix and vector engine for Formularly.
 *
 * Pure ES module with no dependencies, no eval and no Function constructor.
 * Entries are exact rationals (BigInt numerator/denominator), exact Gaussian
 * rationals, or floating approximations when a value is irrational.  Every
 * operation promotes as little as possible: rational inputs stay rational,
 * square roots of perfect squares stay exact, and only genuinely irrational
 * values (pi, e, irrational roots, transcendental functions) become decimals.
 *
 * Main entry points:
 *   parseScalar / parseMatrix / parseVector     input (plain, LaTeX, arrays)
 *   Matrix                                      immutable-style matrix value
 *   determinant, inverse, rref, rank, solveLinear, nullspace, charpoly,
 *   eigenvalues, eigenvectors, ...              matrix operations
 *   dot, cross, norm, angle, projection, ...    vector operations
 *   matrixOperations / vectorOperations         JSON-ready operation dispatchers
 *   toEditorAst / fromEditorAst                 editor AST bridge
 */

// ---------------------------------------------------------------------------
// Errors
// ---------------------------------------------------------------------------

export class MatrixError extends Error {
  constructor(message, code = 'matrix_error', details = {}) {
    super(message);
    this.name = 'MatrixError';
    this.code = code;
    if (details && typeof details === 'object') Object.assign(this, details);
  }
}

const err = (message, code = 'matrix_error', details = {}) => new MatrixError(message, code, details);

// ---------------------------------------------------------------------------
// BigInt helpers
// ---------------------------------------------------------------------------

const ZERO_B = 0n;
const ONE_B = 1n;
const TEN_B = 10n;

function bigAbs(a) { return a < 0n ? -a : a; }

function bigGcd(a, b) {
  a = bigAbs(a);
  b = bigAbs(b);
  while (b) {
    const t = a % b;
    a = b;
    b = t;
  }
  return a;
}

function bigLcm(a, b) {
  if (a === 0n || b === 0n) return 0n;
  return bigAbs((a / bigGcd(a, b)) * b);
}

/** Floor of the square root of a non-negative BigInt. */
function bigSqrtFloor(n) {
  if (n < 0n) throw err('Square root of a negative integer', 'invalid_argument');
  if (n < 2n) return n;
  // Initial guess above sqrt(n).
  let x0 = 1n << BigInt(Math.ceil(n.toString(2).length / 2) + 1);
  let x1 = (x0 + n / x0) >> 1n;
  while (x1 < x0) {
    x0 = x1;
    x1 = (x0 + n / x0) >> 1n;
  }
  return x0;
}

function bigPerfectSquare(n) {
  if (n < 0n) return null;
  const r = bigSqrtFloor(n);
  return r * r === n ? r : null;
}

/** Floor of the k-th root of a non-negative BigInt (k >= 1). */
function bigNthRootFloor(n, k) {
  if (k === 1n) return n;
  if (n < 2n) return n;
  const kb = Number(k);
  if (!Number.isInteger(kb) || kb < 1 || kb > 256) throw err('Root index out of range', 'invalid_argument');
  const bits = n.toString(2).length;
  let lo = 0n;
  let hi = 1n << BigInt(Math.ceil(bits / kb) + 1);
  while (lo + 1n < hi) {
    const mid = (lo + hi) >> 1n;
    let p = 1n;
    for (let i = 0; i < kb; i++) {
      p *= mid;
      if (p > n) break;
    }
    if (p <= n) lo = mid; else hi = mid;
  }
  return lo;
}

function bigPerfectNthRoot(n, k) {
  if (n < 0n) return null;
  const r = bigNthRootFloor(n, k);
  let p = 1n;
  for (let i = 0; i < Number(k); i++) p *= r;
  return p === n ? r : null;
}

function bigPow(base, exp) {
  if (exp < 0n) throw err('Negative exponent in integer power', 'invalid_argument');
  let result = 1n;
  let b = base;
  let e = exp;
  while (e > 0n) {
    if (e & 1n) result *= b;
    e >>= 1n;
    if (e) b *= b;
  }
  return result;
}

// ---------------------------------------------------------------------------
// Exact rational numbers
// ---------------------------------------------------------------------------

const MAX_EXPONENT = 100000;

export class Rational {
  /**
   * @param {bigint|number|string|Rational} n numerator (or a full value)
   * @param {bigint|number} [d] denominator
   */
  constructor(n, d = 1n) {
    if (n instanceof Rational) {
      if (d !== 1n) throw err('Rational numerator must be an integer', 'invalid_argument');
      this.n = n.n;
      this.d = n.d;
      return;
    }
    if (n && typeof n === 'object' && 'n' in n && 'd' in n) {
      const parsed = new Rational(BigInt(n.n), BigInt(n.d));
      this.n = parsed.n;
      this.d = parsed.d;
      return;
    }
    let nn;
    let dd;
    if (typeof n === 'bigint') nn = n;
    else if (typeof n === 'number') {
      if (!Number.isInteger(n)) throw err(`Rational numerator must be an integer, got ${n}`, 'invalid_argument');
      nn = BigInt(n);
    } else if (typeof n === 'string') {
      const parsed = Rational.parse(n);
      this.n = parsed.n;
      this.d = parsed.d;
      return;
    } else {
      throw err('Invalid rational numerator', 'invalid_argument');
    }
    if (typeof d === 'bigint') dd = d;
    else if (typeof d === 'number' && Number.isInteger(d)) dd = BigInt(d);
    else if (d instanceof Rational) dd = d.n; // rarely useful; keeps API forgiving
    else throw err('Invalid rational denominator', 'invalid_argument');
    if (dd === 0n) throw err('Division by zero', 'division_by_zero');
    if (dd < 0n) { nn = -nn; dd = -dd; }
    if (nn === 0n) { this.n = 0n; this.d = 1n; return; }
    const g = bigGcd(nn, dd);
    this.n = nn / g;
    this.d = dd / g;
  }

  static of(value) {
    if (value instanceof Rational) return value;
    if (typeof value === 'bigint') return new Rational(value, 1n);
    if (typeof value === 'number') return Rational.fromNumber(value);
    if (typeof value === 'string') return Rational.parse(value);
    if (value && typeof value === 'object' && 'n' in value && 'd' in value) {
      return new Rational(BigInt(value.n), BigInt(value.d));
    }
    throw err(`Cannot convert ${String(value)} to a rational number`, 'invalid_argument');
  }

  static fromNumber(x) {
    if (typeof x !== 'number' || !Number.isFinite(x)) throw err(`Not a finite number: ${x}`, 'invalid_argument');
    return Rational.parse(String(x));
  }

  /** Parse "3/4", "-1.25", "2e-3", "+5". */
  static parse(text) {
    const s = String(text ?? '').trim();
    if (!s) throw err('Empty number', 'parse_error');
    const frac = /^([+-]?\d+)\s*\/\s*([+-]?\d+)$/.exec(s);
    if (frac) return new Rational(BigInt(frac[1]), BigInt(frac[2]));
    const m = /^([+-]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))(?:[eE]([+-]?\d+))?$/.exec(s);
    if (!m) throw err(`Invalid number "${text}"`, 'parse_error');
    const sign = m[1] === '-' ? -1n : 1n;
    const intPart = m[2] ?? '';
    const fracPart = m[3] ?? m[4] ?? '';
    const digits = (intPart + fracPart) || '0';
    const expRaw = m[5] !== undefined ? parseInt(m[5], 10) : 0;
    if (!Number.isFinite(expRaw) || Math.abs(expRaw) > MAX_EXPONENT) {
      throw err(`Exponent out of range in "${text}"`, 'parse_error');
    }
    const exp10 = expRaw - fracPart.length;
    let num = BigInt(digits);
    let den = 1n;
    if (exp10 >= 0) num *= bigPow(TEN_B, BigInt(exp10));
    else den = bigPow(TEN_B, BigInt(-exp10));
    return new Rational(sign * num, den);
  }

  get numerator() { return this.n; }
  get denominator() { return this.d; }
  get isZero() { return this.n === 0n; }
  get isOne() { return this.n === 1n && this.d === 1n; }
  get isInteger() { return this.d === 1n; }
  get isNegative() { return this.n < 0n; }
  get sign() { return this.n === 0n ? 0 : this.n < 0n ? -1 : 1; }

  add(other) { const o = Rational.of(other); return new Rational(this.n * o.d + o.n * this.d, this.d * o.d); }
  sub(other) { const o = Rational.of(other); return new Rational(this.n * o.d - o.n * this.d, this.d * o.d); }
  mul(other) { const o = Rational.of(other); return new Rational(this.n * o.n, this.d * o.d); }
  div(other) {
    const o = Rational.of(other);
    if (o.n === 0n) throw err('Division by zero', 'division_by_zero');
    return new Rational(this.n * o.d, this.d * o.n);
  }
  neg() { return new Rational(-this.n, this.d); }
  abs() { return new Rational(bigAbs(this.n), this.d); }
  inv() {
    if (this.n === 0n) throw err('Division by zero', 'division_by_zero');
    return new Rational(this.d, this.n);
  }
  cmp(other) {
    const o = Rational.of(other);
    const left = this.n * o.d;
    const right = o.n * this.d;
    return left < right ? -1 : left > right ? 1 : 0;
  }
  eq(other) {
    if (!(other instanceof Rational)) return false;
    return this.n === other.n && this.d === other.d;
  }
  pow(exponent) {
    let e;
    if (exponent instanceof Rational) {
      if (!exponent.isInteger) throw err('Exponent must be an integer', 'invalid_argument');
      e = exponent.n;
    } else if (typeof exponent === 'bigint') e = exponent;
    else if (typeof exponent === 'number') {
      if (!Number.isInteger(exponent)) throw err('Exponent must be an integer', 'invalid_argument');
      e = BigInt(exponent);
    } else throw err('Exponent must be an integer', 'invalid_argument');
    if (bigAbs(e) > BigInt(MAX_EXPONENT)) throw err('Exponent too large', 'invalid_argument');
    if (e === 0n) return new Rational(1n, 1n);
    if (e > 0n) return new Rational(bigPow(this.n, e), bigPow(this.d, e));
    if (this.n === 0n) throw err('Division by zero', 'division_by_zero');
    const p = -e;
    return new Rational(bigPow(this.d, p), bigPow(this.n, p));
  }
  toNumber() {
    if (this.d === 1n) return Number(this.n);
    return Number(this.n) / Number(this.d);
  }
  toBigInt() {
    if (this.d !== 1n) throw err(`Not an integer: ${this.toString()}`, 'invalid_argument');
    return this.n;
  }
  /** Decimal expansion rounded to `digits` places, trailing zeros trimmed. */
  toDecimal(digits = 12) {
    if (!Number.isInteger(digits) || digits < 0 || digits > 1000) throw err('Invalid decimal precision', 'invalid_argument');
    if (this.d === 1n) return this.n.toString();
    const neg = this.n < 0n;
    const a = bigAbs(this.n);
    const scale = bigPow(TEN_B, BigInt(digits));
    const scaled = a * scale;
    let q = scaled / this.d;
    const r = scaled % this.d;
    if (r * 2n >= this.d) q += 1n;
    if (q === 0n) return '0';
    let s = q.toString();
    if (digits === 0) return neg ? `-${s}` : s;
    s = s.padStart(digits + 1, '0');
    const intPart = s.slice(0, s.length - digits);
    const fracPart = s.slice(s.length - digits).replace(/0+$/, '');
    const out = fracPart ? `${intPart}.${fracPart}` : intPart;
    return neg ? `-${out}` : out;
  }
  toString() { return this.d === 1n ? this.n.toString() : `${this.n}/${this.d}`; }
  toLatex() {
    if (this.d === 1n) return this.n.toString();
    return this.n < 0n ? `-\\frac{${-this.n}}{${this.d}}` : `\\frac{${this.n}}{${this.d}}`;
  }
  toJSON() { return this.toString(); }
}

export { Rational as Fraction };

const RAT_ZERO = new Rational(0n, 1n);
const RAT_ONE = new Rational(1n, 1n);
const RAT_TWO = new Rational(2n, 1n);

// ---------------------------------------------------------------------------
// Exact complex rationals (Gaussian rationals)
// ---------------------------------------------------------------------------

function exactRationalOf(v) {
  if (v instanceof Rational) return v;
  if (typeof v === 'bigint') return new Rational(v, 1n);
  if (typeof v === 'number') return Rational.fromNumber(v);
  if (typeof v === 'string') {
    const s = parseScalar(v);
    if (s instanceof Rational) return s;
    throw err(`Expected a real rational, got "${v}"`, 'invalid_argument');
  }
  if (v && typeof v === 'object' && 'n' in v && 'd' in v) return new Rational(BigInt(v.n), BigInt(v.d));
  throw err('Invalid rational component', 'invalid_argument');
}

export class ComplexRational {
  constructor(re = 0n, im = 0n) {
    this.re = exactRationalOf(re);
    this.im = exactRationalOf(im);
  }

  static of(re, im = 0) { return new ComplexRational(re, im); }

  static from(value) {
    if (value instanceof ComplexRational) return value;
    if (value instanceof Rational) return new ComplexRational(value, RAT_ZERO);
    return new ComplexRational(value, 0);
  }

  get isReal() { return this.im.isZero; }
  get isZero() { return this.re.isZero && this.im.isZero; }

  add(other) {
    const o = ComplexRational.from(other);
    return new ComplexRational(this.re.add(o.re), this.im.add(o.im));
  }
  sub(other) {
    const o = ComplexRational.from(other);
    return new ComplexRational(this.re.sub(o.re), this.im.sub(o.im));
  }
  mul(other) {
    const o = ComplexRational.from(other);
    return new ComplexRational(
      this.re.mul(o.re).sub(this.im.mul(o.im)),
      this.re.mul(o.im).add(this.im.mul(o.re)),
    );
  }
  div(other) {
    const o = ComplexRational.from(other);
    const denom = o.re.mul(o.re).add(o.im.mul(o.im));
    if (denom.isZero) throw err('Division by zero', 'division_by_zero');
    return new ComplexRational(
      this.re.mul(o.re).add(this.im.mul(o.im)).div(denom),
      this.im.mul(o.re).sub(this.re.mul(o.im)).div(denom),
    );
  }
  neg() { return new ComplexRational(this.re.neg(), this.im.neg()); }
  conj() { return new ComplexRational(this.re, this.im.neg()); }
  abs2() { return this.re.mul(this.re).add(this.im.mul(this.im)); }
  inv() { return ComplexRational.from(1).div(this); }
  eq(other) {
    if (!(other instanceof ComplexRational)) return false;
    return this.re.eq(other.re) && this.im.eq(other.im);
  }
  pow(exponent) {
    let e;
    if (exponent instanceof Rational) {
      if (!exponent.isInteger) throw err('Exponent must be an integer', 'invalid_argument');
      e = exponent.n;
    } else if (typeof exponent === 'bigint') e = exponent;
    else if (typeof exponent === 'number') {
      if (!Number.isInteger(exponent)) throw err('Exponent must be an integer', 'invalid_argument');
      e = BigInt(exponent);
    } else throw err('Exponent must be an integer', 'invalid_argument');
    if (bigAbs(e) > BigInt(MAX_EXPONENT)) throw err('Exponent too large', 'invalid_argument');
    if (e === 0n) return new ComplexRational(1n, 0n);
    if (e < 0n) return ComplexRational.from(1).div(this.pow(-e));
    let result = new ComplexRational(1n, 0n);
    let base = this;
    let k = e;
    while (k > 0n) {
      if (k & 1n) result = result.mul(base);
      k >>= 1n;
      if (k) base = base.mul(base);
    }
    return result;
  }
  toNumber() { return { re: this.re.toNumber(), im: this.im.toNumber() }; }
  toString() {
    if (this.im.isZero) return this.re.toString();
    const absIm = this.im.abs();
    const imText = absIm.isOne ? 'i' : `${absIm.toString()}i`;
    if (this.re.isZero) return this.im.isNegative ? `-${imText}` : imText;
    return `${this.re.toString()}${this.im.isNegative ? ' - ' : ' + '}${imText}`;
  }
  toDecimal(digits = 12) {
    const reText = this.re.toDecimal(digits);
    const imText = this.im.abs().toDecimal(digits);
    if (imText === '0') return reText;
    const imPart = imText === '1' ? 'i' : `${imText}i`;
    if (reText === '0') return this.im.isNegative ? `-${imPart}` : imPart;
    return `${reText}${this.im.isNegative ? ' - ' : ' + '}${imPart}`;
  }
  toLatex() {
    if (this.im.isZero) return this.re.toLatex();
    const absIm = this.im.abs();
    const imText = absIm.isOne ? 'i' : `${absIm.toLatex()}i`;
    if (this.re.isZero) return this.im.isNegative ? `-${imText}` : imText;
    return `${this.re.toLatex()}${this.im.isNegative ? ' - ' : ' + '}${imText}`;
  }
  toJSON() { return this.toString(); }
}

// ---------------------------------------------------------------------------
// Floating-point complex approximations
// ---------------------------------------------------------------------------

export class Approx {
  constructor(re = 0, im = 0) {
    const r = Number(re);
    const i = Number(im);
    if (Number.isNaN(r) || Number.isNaN(i)) throw err('Undefined numeric result (NaN)', 'domain_error');
    this.re = Object.is(r, -0) ? 0 : r;
    this.im = Object.is(i, -0) ? 0 : i;
  }

  static fromNumber(x) { return new Approx(x, 0); }
  static fromComplex(c) { return new Approx(c.re, c.im); }

  get isReal() { return this.im === 0; }
  get isZero() { return this.re === 0 && this.im === 0; }

  add(other) { const o = approxPair(other); return new Approx(this.re + o.re, this.im + o.im); }
  sub(other) { const o = approxPair(other); return new Approx(this.re - o.re, this.im - o.im); }
  mul(other) {
    const o = approxPair(other);
    return new Approx(this.re * o.re - this.im * o.im, this.re * o.im + this.im * o.re);
  }
  div(other) {
    const o = approxPair(other);
    const d = o.re * o.re + o.im * o.im;
    if (d === 0) throw err('Division by zero', 'division_by_zero');
    return new Approx((this.re * o.re + this.im * o.im) / d, (this.im * o.re - this.re * o.im) / d);
  }
  neg() { return new Approx(-this.re, -this.im); }
  conj() { return new Approx(this.re, -this.im); }
  abs2() { return this.re * this.re + this.im * this.im; }
  toNumber() { return { re: this.re, im: this.im }; }
  toString(opts = {}) {
    if (this.im === 0) return formatRealNumber(this.re, opts);
    const imText = formatRealNumber(Math.abs(this.im), opts);
    const imPart = imText === '1' ? 'i' : `${imText}i`;
    if (this.re === 0) return this.im < 0 ? `-${imPart}` : imPart;
    return `${formatRealNumber(this.re, opts)}${this.im < 0 ? ' - ' : ' + '}${imPart}`;
  }
  toLatex(opts = {}) {
    if (this.im === 0) return numberTextToLatex(formatRealNumber(this.re, opts));
    const absIm = numberTextToLatex(formatRealNumber(Math.abs(this.im), opts));
    const imPart = absIm === '1' ? 'i' : `${absIm}i`;
    if (this.re === 0) return this.im < 0 ? `-${imPart}` : imPart;
    const reText = numberTextToLatex(formatRealNumber(this.re, opts));
    return `${reText}${this.im < 0 ? ' - ' : ' + '}${imPart}`;
  }
  toJSON() { return this.toString(); }
}

/** Deterministic decimal formatting shared by the browser and Python engines. */
export function formatRealNumber(value, opts = {}) {
  const digits = Math.max(1, Math.min(15, Math.trunc(opts.digits ?? opts.precision ?? 12)));
  let x = Number(value);
  if (Object.is(x, -0)) x = 0;
  if (!Number.isFinite(x)) {
    if (x === Infinity) return 'Infinity';
    if (x === -Infinity) return '-Infinity';
    return 'NaN';
  }
  if (x === 0) return '0';
  const numberFormat = opts.numberFormat || opts.format || 'normal';
  const sign = x < 0 ? '-' : '';
  const ax = Math.abs(x);
  const expStr = ax.toExponential(digits - 1);
  const m = /^(\d)(?:\.(\d+))?e([+-]?\d+)$/.exec(expStr);
  if (!m) return String(x);
  const exp = parseInt(m[3], 10);
  let digitsStr = (m[1] + (m[2] || '')).replace(/0+$/, '');
  if (!digitsStr) return '0';
  const scientific = () => {
    const mantissa = digitsStr.length > 1 ? `${digitsStr[0]}.${digitsStr.slice(1)}` : digitsStr[0];
    return `${sign}${mantissa}e${exp >= 0 ? '+' : ''}${exp}`;
  };
  if (numberFormat === 'scientific') return scientific();
  if (numberFormat === 'engineering') {
    const expEng = Math.floor(exp / 3) * 3;
    const shift = exp - expEng;
    let ds = digitsStr;
    if (shift + 1 > ds.length) ds += '0'.repeat(shift + 1 - ds.length);
    const intPart = ds.slice(0, shift + 1);
    const fracPart = ds.slice(shift + 1);
    return `${sign}${intPart}${fracPart ? `.${fracPart}` : ''}e${expEng >= 0 ? '+' : ''}${expEng}`;
  }
  if (exp >= -4 && exp < digits) {
    let intPart;
    let fracPart = '';
    if (exp >= 0) {
      if (digitsStr.length <= exp + 1) {
        intPart = digitsStr + '0'.repeat(exp + 1 - digitsStr.length);
      } else {
        intPart = digitsStr.slice(0, exp + 1);
        fracPart = digitsStr.slice(exp + 1);
      }
    } else {
      intPart = '0';
      fracPart = '0'.repeat(-exp - 1) + digitsStr;
    }
    return `${sign}${intPart}${fracPart ? `.${fracPart}` : ''}`;
  }
  return scientific();
}

function numberTextToLatex(text) {
  return String(text).replace(/(-?\d+(?:\.\d+)?)e([+-]?\d+)/g, (_, mant, e) => `${mant} \\times 10^{${parseInt(e, 10)}}`);
}

function approxPair(value) {
  if (value instanceof Approx) return { re: value.re, im: value.im };
  if (value instanceof Rational) return { re: value.toNumber(), im: 0 };
  if (value instanceof ComplexRational) return value.toNumber();
  if (typeof value === 'number') return { re: value, im: 0 };
  if (typeof value === 'bigint') return { re: Number(value), im: 0 };
  if (value && typeof value === 'object' && 're' in value) return { re: Number(value.re), im: Number(value.im ?? 0) };
  return { re: Number(value), im: 0 };
}

// ---------------------------------------------------------------------------
// Scalar dispatching (Rational | ComplexRational | Approx)
// ---------------------------------------------------------------------------

export function isScalar(value) {
  return value instanceof Rational || value instanceof ComplexRational || value instanceof Approx;
}

export function isExactScalar(value) {
  return value instanceof Rational || value instanceof ComplexRational;
}

export function scalarIsExact(value) { return isExactScalar(ensureScalar(value)); }
export function scalarIsZero(value) {
  const v = ensureScalar(value);
  if (v instanceof Rational) return v.isZero;
  if (v instanceof ComplexRational) return v.isZero;
  return v.re === 0 && v.im === 0;
}
export function scalarIsReal(value) {
  const v = ensureScalar(value);
  if (v instanceof Rational) return true;
  if (v instanceof ComplexRational) return v.im.isZero;
  return v.im === 0;
}
export function scalarIsOne(value) {
  const v = ensureScalar(value);
  if (v instanceof Rational) return v.isOne;
  if (v instanceof ComplexRational) return v.re.isOne && v.im.isZero;
  return v.re === 1 && v.im === 0;
}

export function ensureScalar(value, opts = {}) {
  if (isScalar(value)) return value;
  return toScalar(value, opts);
}

export function toScalar(value, opts = {}) {
  if (isScalar(value)) return value;
  if (typeof value === 'bigint') return new Rational(value, 1n);
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw err(`Not a finite number: ${value}`, 'invalid_entry');
    return Rational.fromNumber(value);
  }
  if (typeof value === 'string') return parseScalar(value, opts);
  if (value && typeof value === 'object') {
    if ('n' in value && 'd' in value) return new Rational(BigInt(value.n), BigInt(value.d));
    if ('re' in value && 'im' in value) return new Approx(Number(value.re), Number(value.im));
    if (value instanceof Number) return toScalar(Number(value), opts);
  }
  throw err(`Cannot use ${value === null ? 'null' : typeof value} as a matrix entry`, 'invalid_entry');
}

function toComplexRationalExact(value) {
  const v = ensureScalar(value);
  if (v instanceof ComplexRational) return v;
  if (v instanceof Rational) return new ComplexRational(v, RAT_ZERO);
  throw err('Internal error: approximate value in exact operation', 'internal_error');
}

function toRealRationalExact(value) {
  const v = ensureScalar(value);
  if (v instanceof Rational) return v;
  if (v instanceof ComplexRational && v.im.isZero) return v.re;
  throw err('Internal error: non-real value in real operation', 'internal_error');
}

export function scalarAdd(a, b) {
  a = ensureScalar(a); b = ensureScalar(b);
  if (a instanceof Approx || b instanceof Approx) {
    const x = approxPair(a), y = approxPair(b);
    return new Approx(x.re + y.re, x.im + y.im);
  }
  if (a instanceof ComplexRational || b instanceof ComplexRational) {
    return toComplexRationalExact(a).add(toComplexRationalExact(b));
  }
  return toRealRationalExact(a).add(toRealRationalExact(b));
}

export function scalarSub(a, b) {
  a = ensureScalar(a); b = ensureScalar(b);
  if (a instanceof Approx || b instanceof Approx) {
    const x = approxPair(a), y = approxPair(b);
    return new Approx(x.re - y.re, x.im - y.im);
  }
  if (a instanceof ComplexRational || b instanceof ComplexRational) {
    return toComplexRationalExact(a).sub(toComplexRationalExact(b));
  }
  return toRealRationalExact(a).sub(toRealRationalExact(b));
}

export function scalarMul(a, b) {
  a = ensureScalar(a); b = ensureScalar(b);
  if (a instanceof Approx || b instanceof Approx) {
    const x = approxPair(a), y = approxPair(b);
    return new Approx(x.re * y.re - x.im * y.im, x.re * y.im + x.im * y.re);
  }
  if (a instanceof ComplexRational || b instanceof ComplexRational) {
    return toComplexRationalExact(a).mul(toComplexRationalExact(b));
  }
  return toRealRationalExact(a).mul(toRealRationalExact(b));
}

export function scalarDiv(a, b) {
  a = ensureScalar(a); b = ensureScalar(b);
  if (scalarIsZero(b)) throw err('Division by zero', 'division_by_zero');
  if (a instanceof Approx || b instanceof Approx) {
    const x = approxPair(a), y = approxPair(b);
    const d = y.re * y.re + y.im * y.im;
    return new Approx((x.re * y.re + x.im * y.im) / d, (x.im * y.re - x.re * y.im) / d);
  }
  if (a instanceof ComplexRational || b instanceof ComplexRational) {
    return toComplexRationalExact(a).div(toComplexRationalExact(b));
  }
  return toRealRationalExact(a).div(toRealRationalExact(b));
}

export function scalarNeg(a) {
  a = ensureScalar(a);
  if (a instanceof Rational) return a.neg();
  if (a instanceof ComplexRational) return a.neg();
  return a.neg();
}

export function scalarConj(a) {
  a = ensureScalar(a);
  if (a instanceof Rational) return a;
  if (a instanceof ComplexRational) return a.conj();
  return a.conj();
}

export function scalarAbs2(a) {
  a = ensureScalar(a);
  if (a instanceof Rational) return a.mul(a);
  if (a instanceof ComplexRational) return a.abs2();
  return new Approx(a.re * a.re + a.im * a.im, 0);
}

export function scalarAbs(a) {
  a = ensureScalar(a);
  if (a instanceof Rational) return a.abs();
  if (a instanceof ComplexRational) {
    const n2 = a.abs2();
    const root = sqrtRationalExact(n2);
    return root ?? new Approx(Math.hypot(a.re.toNumber(), a.im.toNumber()), 0);
  }
  return new Approx(Math.hypot(a.re, a.im), 0);
}

/** Exact square root of a rational, or null when irrational. */
function sqrtRationalExact(q) {
  if (q.isNegative) return null;
  const rn = bigPerfectSquare(q.n);
  const rd = bigPerfectSquare(q.d);
  if (rn === null || rd === null) return null;
  return new Rational(rn, rd);
}

/**
 * Exact square root of a scalar when possible (returns Rational or
 * ComplexRational), otherwise null.  Negative rationals give imaginary roots.
 */
export function sqrtScalarExact(value) {
  const v = ensureScalar(value);
  if (v instanceof Rational) {
    if (v.isZero) return RAT_ZERO;
    if (!v.isNegative) {
      const r = sqrtRationalExact(v);
      return r ?? null;
    }
    const r = sqrtRationalExact(v.abs());
    return r === null ? null : new ComplexRational(RAT_ZERO, r);
  }
  if (v instanceof ComplexRational) {
    if (v.im.isZero) return sqrtScalarExact(v.re);
    const n2 = v.abs2();
    const r = sqrtRationalExact(n2);
    if (r === null) return null;
    // u^2 = (r + a)/2, v^2 = (r - a)/2
    const u2 = r.add(v.re).div(RAT_TWO);
    const w2 = r.sub(v.re).div(RAT_TWO);
    if (u2.isNegative || w2.isNegative) return null;
    const u = sqrtRationalExact(u2);
    const w = sqrtRationalExact(w2);
    if (u === null || w === null) return null;
    // Principal branch: non-negative real part and the sign of the imaginary part.
    const ur = u;
    const wi = v.im.isNegative ? w.neg() : w;
    return new ComplexRational(ur, wi);
  }
  return null;
}

export function scalarSqrt(a) {
  a = ensureScalar(a);
  if (!(a instanceof Approx)) {
    const exact = sqrtScalarExact(a);
    if (exact !== null) return exact;
    const { re, im } = approxPair(a);
    return Approx.fromComplex(csqrt({ re, im }));
  }
  return Approx.fromComplex(csqrt({ re: a.re, im: a.im }));
}

export function scalarCbrt(a) {
  a = ensureScalar(a);
  if (a instanceof Rational) {
    const sign = a.isNegative ? -1n : 1n;
    const abs = a.abs();
    const rn = bigPerfectNthRoot(abs.n, 3n);
    const rd = bigPerfectNthRoot(abs.d, 3n);
    if (rn !== null && rd !== null) return new Rational(sign * rn, rd);
    return new Approx(Math.cbrt(a.toNumber()), 0);
  }
  if (a instanceof ComplexRational && a.im.isZero) return scalarCbrt(a.re);
  const c = approxPair(a);
  // Principal cube root via polar form.
  const r = Math.hypot(c.re, c.im);
  if (r === 0) return new Approx(0, 0);
  const theta = Math.atan2(c.im, c.re) / 3;
  const rr = Math.cbrt(r);
  return new Approx(rr * Math.cos(theta), rr * Math.sin(theta));
}

export function scalarPow(a, b) {
  a = ensureScalar(a); b = ensureScalar(b);
  if (b instanceof Rational && b.isInteger) {
    const e = b.n;
    if (a instanceof Rational) return a.pow(e);
    if (a instanceof ComplexRational) return a.pow(e);
    return Approx.fromComplex(cpow({ re: a.re, im: a.im }, { re: Number(e), im: 0 }));
  }
  if (b instanceof ComplexRational && b.im.isZero) return scalarPow(a, b.re);
  if (b instanceof Rational && !(a instanceof Approx)) {
    // Try an exact root for rational exponents p/q with small q.
    const q = b.d;
    if (q <= 64n) {
      const root = exactNthRoot(a, q);
      if (root !== null) {
        const p = b.n;
        if (root instanceof Rational) return root.pow(p);
        if (root instanceof ComplexRational) return root.pow(p);
      }
    }
  }
  const x = approxPair(a);
  const y = approxPair(b);
  return Approx.fromComplex(cpow(x, y));
}

function exactNthRoot(a, q) {
  if (q === 2n) return sqrtScalarExact(a);
  if (a instanceof ComplexRational && !a.im.isZero) return null;
  const r = a instanceof ComplexRational ? a.re : a;
  if (!(r instanceof Rational)) return null;
  if (r.isZero) return RAT_ZERO;
  const sign = r.isNegative ? -1n : 1n;
  const qn = Number(q);
  if (r.isNegative && q % 2n === 0n) {
    const pos = r.abs();
    const rn = bigPerfectNthRoot(pos.n, q);
    const rd = bigPerfectNthRoot(pos.d, q);
    if (rn === null || rd === null) return null;
    // q even and negative radicand: q-th root has argument pi/q, generally irrational.
    if (q === 2n) return new ComplexRational(RAT_ZERO, new Rational(rn, rd));
    return null;
  }
  const abs = r.abs();
  const rn = bigPerfectNthRoot(abs.n, q);
  const rd = bigPerfectNthRoot(abs.d, q);
  if (rn === null || rd === null) return null;
  let root = new Rational(rn, rd);
  if (sign < 0n && qn % 2 === 1) root = root.neg();
  return root;
}

export function scalarFactorial(a) {
  a = ensureScalar(a);
  if (!(a instanceof Rational) || !a.isInteger || a.isNegative) {
    throw err('Factorial requires a non-negative integer', 'domain_error');
  }
  const n = a.n;
  if (n > 5000n) throw err('Factorial argument is too large (limit 5000)', 'invalid_argument');
  let r = 1n;
  for (let i = 2n; i <= n; i++) r *= i;
  return new Rational(r, 1n);
}

export function scalarEqualsExact(a, b) {
  a = ensureScalar(a); b = ensureScalar(b);
  if (a instanceof Rational && b instanceof Rational) return a.eq(b);
  if (a instanceof ComplexRational || b instanceof ComplexRational) {
    if (a instanceof Approx || b instanceof Approx) return false;
    return toComplexRationalExact(a).eq(toComplexRationalExact(b));
  }
  return false;
}

export function scalarApproxEquals(a, b, tolerance = 1e-9) {
  const x = approxPair(ensureScalar(a));
  const y = approxPair(ensureScalar(b));
  const scale = Math.max(1, Math.hypot(x.re, x.im), Math.hypot(y.re, y.im));
  return Math.hypot(x.re - y.re, x.im - y.im) <= tolerance * scale;
}

export function scalarToNumber(a) {
  return approxPair(ensureScalar(a));
}

export function scalarSign(a) {
  a = ensureScalar(a);
  if (a instanceof Approx) {
    if (a.im !== 0) throw err('Sign is not defined for complex numbers', 'domain_error');
    return a.re === 0 ? 0 : a.re < 0 ? -1 : 1;
  }
  if (a instanceof ComplexRational) {
    if (!a.im.isZero) throw err('Sign is not defined for complex numbers', 'domain_error');
    return a.re.sign;
  }
  return a.sign;
}

export function scalarMagnitude(a) {
  const x = approxPair(ensureScalar(a));
  return Math.hypot(x.re, x.im);
}

// ---------------------------------------------------------------------------
// Complex floating-point helpers
// ---------------------------------------------------------------------------

function cadd(a, b) { return { re: a.re + b.re, im: a.im + b.im }; }
function csub(a, b) { return { re: a.re - b.re, im: a.im - b.im }; }
function cmul(a, b) { return { re: a.re * b.re - a.im * b.im, im: a.re * b.im + a.im * b.re }; }
function cdiv(a, b) {
  const d = b.re * b.re + b.im * b.im;
  return { re: (a.re * b.re + a.im * b.im) / d, im: (a.im * b.re - a.re * b.im) / d };
}
function cabs(a) { return Math.hypot(a.re, a.im); }
function cneg(a) { return { re: -a.re, im: -a.im }; }
function csqrt(a) {
  if (a.im === 0) {
    if (a.re >= 0) return { re: Math.sqrt(a.re), im: 0 };
    return { re: 0, im: Math.sqrt(-a.re) };
  }
  const r = Math.hypot(a.re, a.im);
  const u = Math.sqrt((r + a.re) / 2);
  const vRaw = Math.sqrt(Math.max(0, (r - a.re) / 2));
  const v = a.im < 0 ? -vRaw : vRaw;
  return { re: u, im: v };
}
function cexp(a) {
  const er = Math.exp(a.re);
  if (a.im === 0) return { re: er, im: 0 };
  return { re: er * Math.cos(a.im), im: er * Math.sin(a.im) };
}
function clog(a) {
  if (a.re === 0 && a.im === 0) throw err('Logarithm of zero is undefined', 'domain_error');
  return { re: Math.log(Math.hypot(a.re, a.im)), im: Math.atan2(a.im, a.re) };
}
function cpow(a, b) {
  if (a.re === 0 && a.im === 0) {
    if (b.re === 0 && b.im === 0) return { re: 1, im: 0 };
    if (b.im === 0 && b.re > 0) return { re: 0, im: 0 };
    throw err('Zero raised to a non-positive power is undefined', 'domain_error');
  }
  if (a.im === 0 && b.im === 0 && a.re > 0) return { re: Math.pow(a.re, b.re), im: 0 };
  return cexp(cmul(b, clog(a)));
}
function csin(a) {
  if (a.im === 0) return { re: Math.sin(a.re), im: 0 };
  return { re: Math.sin(a.re) * Math.cosh(a.im), im: Math.cos(a.re) * Math.sinh(a.im) };
}
function ccos(a) {
  if (a.im === 0) return { re: Math.cos(a.re), im: 0 };
  return { re: Math.cos(a.re) * Math.cosh(a.im), im: -Math.sin(a.re) * Math.sinh(a.im) };
}
function ctan(a) {
  if (a.im === 0) return { re: Math.tan(a.re), im: 0 };
  return cdiv(csin(a), ccos(a));
}
function csinh(a) {
  if (a.im === 0) return { re: Math.sinh(a.re), im: 0 };
  return { re: Math.sinh(a.re) * Math.cos(a.im), im: Math.cosh(a.re) * Math.sin(a.im) };
}
function ccosh(a) {
  if (a.im === 0) return { re: Math.cosh(a.re), im: 0 };
  return { re: Math.cosh(a.re) * Math.cos(a.im), im: Math.sinh(a.re) * Math.sin(a.im) };
}
function ctanh(a) { return cdiv(csinh(a), ccosh(a)); }
function casin(a) {
  if (a.im === 0 && a.re >= -1 && a.re <= 1) return { re: Math.asin(a.re), im: 0 };
  // asin z = -i log(iz + sqrt(1 - z^2))
  const iz = { re: -a.im, im: a.re };
  const oneMinusZ2 = csub({ re: 1, im: 0 }, cmul(a, a));
  const t = cadd(iz, csqrt(oneMinusZ2));
  const l = clog(t);
  return { re: l.im, im: -l.re };
}
function cacos(a) {
  const s = casin(a);
  return { re: Math.PI / 2 - s.re, im: -s.im };
}
function catan(a) {
  if (a.im === 0) return { re: Math.atan(a.re), im: 0 };
  // atan z = (i/2) log((i + z)/(i - z))
  const i = { re: 0, im: 1 };
  const num = cadd(i, a);
  const den = csub(i, a);
  const l = clog(cdiv(num, den));
  return { re: -l.im / 2, im: l.re / 2 };
}
function casinh(a) {
  if (a.im === 0) return { re: Math.asinh(a.re), im: 0 };
  const l = clog(cadd(a, csqrt(cadd(cmul(a, a), { re: 1, im: 0 }))));
  return l;
}
function cacosh(a) {
  const l = clog(cadd(a, csqrt(csub(cmul(a, a), { re: 1, im: 0 }))));
  if (l.re < 0) return cneg(l);
  return l;
}
function catanh(a) {
  if (a.im === 0 && a.re > -1 && a.re < 1) return { re: Math.atanh(a.re), im: 0 };
  const l = clog(cdiv(cadd({ re: 1, im: 0 }, a), csub({ re: 1, im: 0 }, a)));
  return { re: l.re / 2, im: l.im / 2 };
}

// ---------------------------------------------------------------------------
// Formatting scalars
// ---------------------------------------------------------------------------

export function formatScalar(value, opts = {}) {
  const v = ensureScalar(value);
  const digits = opts.digits ?? opts.precision ?? 12;
  const numberFormat = opts.numberFormat ?? 'normal';
  const decimal = opts.format === 'decimal' || opts.decimal === true;
  if (v instanceof Rational) return decimal ? v.toDecimal(digits) : v.toString();
  if (v instanceof ComplexRational) return decimal ? v.toDecimal(digits) : v.toString();
  return v.toString({ digits, numberFormat });
}

export function scalarToLatex(value, opts = {}) {
  const v = ensureScalar(value);
  if (v instanceof Rational) return v.toLatex();
  if (v instanceof ComplexRational) return v.toLatex();
  return v.toLatex({ digits: opts.digits ?? opts.precision ?? 12, numberFormat: opts.numberFormat ?? 'normal' });
}

// ---------------------------------------------------------------------------
// LaTeX / Unicode normalisation for scalar entries
// ---------------------------------------------------------------------------

function skipSpacesAt(s, i) {
  while (i < s.length && /\s/.test(s[i])) i++;
  return i;
}

/** Convert a LaTeX scalar fragment (fractions, roots, powers, symbols) to plain text. */
export function latexToPlain(source) {
  const s = String(source ?? '');
  let i = 0;

  function readArg() {
    i = skipSpacesAt(s, i);
    if (i >= s.length) throw err('Missing LaTeX argument', 'parse_error', { position: i });
    if (s[i] === '{') {
      let depth = 0;
      const start = i + 1;
      while (i < s.length) {
        if (s[i] === '\\') { i += 2; continue; }
        if (s[i] === '{') depth++;
        else if (s[i] === '}') {
          depth--;
          if (depth === 0) {
            const body = s.slice(start, i);
            i++;
            return body;
          }
        }
        i++;
      }
      throw err('Unbalanced braces in LaTeX', 'parse_error', { position: start });
    }
    if (s[i] === '\\') {
      const start = i;
      i++;
      while (i < s.length && /[A-Za-z]/.test(s[i])) i++;
      if (i === start + 1) i++;
      return s.slice(start, i);
    }
    const ch = s[i];
    i++;
    return ch;
  }

  function parseSegment(stopAtBrace) {
    let out = '';
    while (i < s.length) {
      const ch = s[i];
      if (ch === '}') {
        if (stopAtBrace) return out;
        throw err('Unbalanced braces in LaTeX', 'parse_error', { position: i });
      }
      if (ch === '{') {
        i++;
        const inner = parseSegment(true);
        i++; // consume closing brace
        out += `(${inner})`;
        continue;
      }
      if (ch === '\\') {
        const start = i;
        i++;
        if (i >= s.length) throw err('Trailing backslash in LaTeX', 'parse_error', { position: start });
        if (s[i] === '\\') {
          throw err('Unexpected row separator in a scalar expression', 'parse_error', { position: start });
        }
        if (/[A-Za-z]/.test(s[i])) {
          while (i < s.length && /[A-Za-z]/.test(s[i])) i++;
          const name = s.slice(start + 1, i);
          if (name === 'frac' || name === 'dfrac' || name === 'tfrac' || name === 'cfrac') {
            const a = readArg();
            const b = readArg();
            out += `((${latexToPlain(a)})/(${latexToPlain(b)}))`;
          } else if (name === 'sqrt') {
            i = skipSpacesAt(s, i);
            let index = null;
            if (s[i] === '[') {
              const end = s.indexOf(']', i);
              if (end < 0) throw err('Unbalanced optional argument in \\sqrt', 'parse_error', { position: i });
              index = s.slice(i + 1, end);
              i = end + 1;
            }
            const body = readArg();
            const plain = latexToPlain(body);
            out += index === null ? `sqrt(${plain})` : `((${plain})^(1/(${latexToPlain(index)})))`;
          } else if (['mathrm', 'mathbf', 'mathit', 'mathsf', 'mathtt', 'text', 'textrm', 'textbf', 'textit', 'operatorname'].includes(name)) {
            out += latexToPlain(readArg());
          } else if (name === 'left' || name === 'right') {
            i = skipSpacesAt(s, i);
            if (s[i] === '.') {
              i++;
            } else if (s[i] === '\\') {
              const st = i;
              i++;
              while (i < s.length && /[A-Za-z]/.test(s[i])) i++;
              if (i === st + 1) i++;
              const dname = s.slice(st + 1, i);
              if (dname === 'lbrace' || dname === 'langle') out += '(';
              else if (dname === 'rbrace' || dname === 'rangle') out += ')';
              else if (dname === 'vert' || dname === 'lvert' || dname === 'rvert' || dname === 'Vert' || dname === 'lVert' || dname === 'rVert') out += '|';
              else if (dname === 'lbrack') out += '(';
              else if (dname === 'rbrack') out += ')';
            } else {
              const dch = s[i];
              i++;
              if ('([{'.includes(dch) || dch === '⟨') out += '(';
              else if (')]}'.includes(dch) || dch === '⟩') out += ')';
              else if (dch === '|') out += '|';
              else out += dch;
            }
          } else if (name === 'pi' || name === 'tau' || name === 'phi' || name === 'varphi') {
            out += name === 'varphi' ? 'phi' : name;
          } else if (name === 'cdot' || name === 'times' || name === 'ast') {
            out += '*';
          } else if (name === 'div') {
            out += '/';
          } else if (name === 'quad' || name === 'qquad' || name === ' ') {
            out += ' ';
          } else if (name === 'lbrace' || name === 'langle') {
            out += '(';
          } else if (name === 'rbrace' || name === 'rangle') {
            out += ')';
          } else {
            throw err(`Unsupported LaTeX command \\${name} in scalar expression`, 'parse_error', { position: start });
          }
        } else {
          const esc = s[i];
          i++;
          if (esc === ',' || esc === ';' || esc === ':' || esc === ' ') out += ' ';
          else if (esc === '!') { /* negative thin space: drop */ }
          else if (esc === '{') out += '(';
          else if (esc === '}') out += ')';
          else if (esc === '|') out += '|';
          else if ('+-*/'.includes(esc)) out += esc;
          else throw err(`Unsupported LaTeX escape \\${esc} in scalar expression`, 'parse_error', { position: start });
        }
        continue;
      }
      if (ch === '^') {
        i++;
        const arg = readArg();
        out += `^(${latexToPlain(arg)})`;
        continue;
      }
      if (ch === '_') {
        throw err('Subscripts are not valid in a numeric matrix entry', 'parse_error', { position: i });
      }
      out += ch;
      i++;
    }
    if (stopAtBrace) throw err('Unbalanced braces in LaTeX', 'parse_error', { position: i });
    return out;
  }

  return parseSegment(false);
}

const SUPERSCRIPTS = { '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9' };

function normalizeScalarSource(source) {
  let s = String(source ?? '').trim();
  if (!s) throw err('Empty expression', 'parse_error', { position: 0 });
  s = stripMathDelimiters(s);
  if (/[\\{}]/.test(s)) s = latexToPlain(s);
  s = s.replace(/[−–—]/g, '-')
    .replace(/[×·⋅∗]/g, '*')
    .replace(/÷/g, '/')
    .replace(/π/g, 'pi')
    .replace(/τ/g, 'tau')
    .replace(/φ/g, 'phi')
    .replace(/([⁰¹²³⁴⁵⁶⁷⁸⁹]+)/g, m => '^' + [...m].map(c => SUPERSCRIPTS[c]).join(''));
  return s;
}

// ---------------------------------------------------------------------------
// Scalar expression parser
// ---------------------------------------------------------------------------

const ANGLE_MODES = new Set(['rad', 'deg', 'grad']);

const FUNCTION_NAMES = new Set([
  'sqrt', 'cbrt', 'root', 'nthroot', 'abs', 'sign', 'floor', 'ceil', 'round', 'trunc',
  'exp', 'ln', 'log', 'log10', 'log2', 'lg',
  'sin', 'cos', 'tan', 'sec', 'csc', 'cot', 'asin', 'acos', 'atan', 'arcsin', 'arccos', 'arctan', 'atan2',
  'sinh', 'cosh', 'tanh', 'asinh', 'acosh', 'atanh', 'arcsinh', 'arccosh', 'arctanh',
  're', 'im', 'conj', 'arg', 'deg', 'rad', 'min', 'max', 'gcd', 'lcm', 'mod', 'factorial',
]);

function tokenizeScalar(src) {
  const tokens = [];
  let i = 0;
  while (i < src.length) {
    const ch = src[i];
    if (/\s/.test(ch)) { i++; continue; }
    if (/[0-9.]/.test(ch)) {
      const m = /^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?/.exec(src.slice(i));
      if (!m) throw err(`Invalid number at position ${i} in "${src}"`, 'parse_error', { position: i });
      tokens.push({ t: 'num', v: Rational.parse(m[0]), pos: i });
      i += m[0].length;
      continue;
    }
    if (/[A-Za-z_\u0370-\u03ff]/.test(ch)) {
      let j = i + 1;
      while (j < src.length && /[A-Za-z0-9_\u0370-\u03ff]/.test(src[j])) j++;
      tokens.push({ t: 'ident', v: src.slice(i, j), pos: i });
      i = j;
      continue;
    }
    if (ch === '√') { tokens.push({ t: 'prefixfn', v: 'sqrt', pos: i }); i++; continue; }
    if (ch === '∛') { tokens.push({ t: 'prefixfn', v: 'cbrt', pos: i }); i++; continue; }
    if (ch === '*' && src[i + 1] === '*') { tokens.push({ t: 'op', v: '^', pos: i }); i += 2; continue; }
    if ('+-*/^(),!%°|'.includes(ch)) { tokens.push({ t: 'op', v: ch, pos: i }); i++; continue; }
    throw err(`Unexpected character "${ch}" at position ${i} in "${src}"`, 'parse_error', { position: i });
  }
  tokens.push({ t: 'eof', pos: src.length });
  return tokens;
}

function lookupConstant(name) {
  switch (name) {
    case 'pi': case 'π': return new Approx(Math.PI, 0);
    case 'e': return new Approx(Math.E, 0);
    case 'tau': case 'τ': return new Approx(2 * Math.PI, 0);
    case 'phi': case 'φ': return new Approx((1 + Math.sqrt(5)) / 2, 0);
    case 'i': return new ComplexRational(0n, 1n);
    default: return undefined;
  }
}

/**
 * Parse a scalar expression (plain text, Unicode or LaTeX fragments).
 * @param {string|number|bigint|Rational|ComplexRational|Approx} input
 * @param {{angleMode?: 'rad'|'deg'|'grad', vars?: Record<string, unknown>}} [opts]
 */
export function parseScalar(input, opts = {}) {
  if (isScalar(input)) return input;
  if (typeof input === 'bigint') return new Rational(input, 1n);
  if (typeof input === 'number') {
    if (!Number.isFinite(input)) throw err(`Not a finite number: ${input}`, 'parse_error');
    return Rational.fromNumber(input);
  }
  const rawSource = String(input ?? '');
  if (!rawSource.trim()) throw err('Empty expression', 'parse_error', { position: 0 });
  const angleMode = opts.angleMode || 'rad';
  if (!ANGLE_MODES.has(angleMode)) throw err(`Unknown angle mode "${angleMode}"`, 'invalid_argument');
  const source = normalizeScalarSource(rawSource);
  const tokens = tokenizeScalar(source);
  let pos = 0;
  const peek = (k = 0) => tokens[Math.min(pos + k, tokens.length - 1)];
  const advance = () => tokens[pos++];
  const isOp = (tok, v) => tok && tok.t === 'op' && tok.v === v;
  const fail = (message, tok = peek()) => {
    throw err(`${message} at position ${tok.pos} in "${rawSource}"`, 'parse_error', { position: tok.pos });
  };
  const canStartImplicit = tok => tok.t === 'num' || tok.t === 'ident' || tok.t === 'prefixfn' || isOp(tok, '(');

  function parsePrimary() {
    const tok = advance();
    if (tok.t === 'num') return tok.v;
    if (tok.t === 'prefixfn') {
      const arg = parseUnary();
      return callScalarFunction(tok.v, [arg], opts, tok);
    }
    if (tok.t === 'ident') {
      const rawName = tok.v;
      const lower = rawName.toLowerCase();
      if (isOp(peek(), '(')) {
        advance();
        const args = [];
        if (!isOp(peek(), ')')) {
          args.push(parseAdd());
          while (isOp(peek(), ',')) {
            advance();
            args.push(parseAdd());
          }
        }
        if (!isOp(peek(), ')')) fail('Expected ")"', peek());
        advance();
        return callScalarFunction(lower, args, opts, tok);
      }
      if (FUNCTION_NAMES.has(lower)) {
        const arg = parseUnary();
        return callScalarFunction(lower, [arg], opts, tok);
      }
      const constant = lookupConstant(lower);
      if (constant !== undefined) return constant;
      if (opts.vars) {
        if (Object.prototype.hasOwnProperty.call(opts.vars, rawName)) return toScalar(opts.vars[rawName], opts);
        if (Object.prototype.hasOwnProperty.call(opts.vars, lower)) return toScalar(opts.vars[lower], opts);
      }
      fail(`Unknown symbol "${rawName}"`, tok);
    }
    if (isOp(tok, '(')) {
      const value = parseAdd();
      if (!isOp(peek(), ')')) fail('Expected ")"', peek());
      advance();
      return value;
    }
    if (isOp(tok, '|')) {
      const value = parseAdd();
      if (!isOp(peek(), '|')) fail('Expected closing "|"', peek());
      advance();
      return scalarAbs(value);
    }
    if (tok.t === 'eof') fail('Unexpected end of expression', tok);
    fail(`Unexpected token "${tok.v ?? tok.t}"`, tok);
  }

  function parsePostfix() {
    let value = parsePrimary();
    for (;;) {
      const tok = peek();
      if (isOp(tok, '!')) {
        advance();
        value = scalarFactorial(value);
      } else if (isOp(tok, '%')) {
        advance();
        value = scalarDiv(value, new Rational(100n, 1n));
      } else if (isOp(tok, '°')) {
        advance();
        value = scalarMul(value, new Approx(Math.PI / 180, 0));
      } else break;
    }
    return value;
  }

  function parsePower() {
    const base = parsePostfix();
    if (isOp(peek(), '^')) {
      advance();
      const exponent = parseUnary();
      return scalarPow(base, exponent);
    }
    return base;
  }

  function parseUnary() {
    if (isOp(peek(), '+')) { advance(); return parseUnary(); }
    if (isOp(peek(), '-')) { advance(); return scalarNeg(parseUnary()); }
    return parsePower();
  }

  function parseMul() {
    let left = parseUnary();
    for (;;) {
      const tok = peek();
      if (isOp(tok, '*') || isOp(tok, '/')) {
        advance();
        const right = parseUnary();
        left = tok.v === '*' ? scalarMul(left, right) : scalarDiv(left, right);
      } else if (canStartImplicit(tok)) {
        const right = parseUnary();
        left = scalarMul(left, right);
      } else break;
    }
    return left;
  }

  function parseAdd() {
    let left = parseMul();
    while (isOp(peek(), '+') || isOp(peek(), '-')) {
      const op = advance().v;
      const right = parseMul();
      left = op === '+' ? scalarAdd(left, right) : scalarSub(left, right);
    }
    return left;
  }

  const result = parseAdd();
  if (peek().t !== 'eof') fail(`Unexpected token "${peek().v ?? peek().t}"`, peek());
  return result;
}

// ---------------------------------------------------------------------------
// Scalar functions
// ---------------------------------------------------------------------------

function requireArgs(name, args, min, max = min, tok = null) {
  if (args.length < min || args.length > max) {
    const expected = min === max ? `${min}` : `${min} to ${max}`;
    const where = tok ? ` at position ${tok.pos}` : '';
    throw err(`Function "${name}" expects ${expected} argument${max === 1 ? '' : 's'}, got ${args.length}${where}`, 'arity_error');
  }
}

function realNumber(value, name) {
  const v = ensureScalar(value);
  if (v instanceof Rational) return v.toNumber();
  if (v instanceof ComplexRational) {
    if (!v.im.isZero) throw err(`Function "${name}" requires a real number`, 'domain_error');
    return v.re.toNumber();
  }
  if (v.im !== 0) throw err(`Function "${name}" requires a real number`, 'domain_error');
  return v.re;
}

function floorRational(r) {
  const q = r.n / r.d;
  const rem = r.n % r.d;
  return rem < 0n ? q - 1n : q;
}

function ceilRational(r) {
  const q = r.n / r.d;
  const rem = r.n % r.d;
  return rem > 0n ? q + 1n : q;
}

function roundRationalHalfAway(r) {
  const neg = r.n < 0n;
  const a = bigAbs(r.n);
  const q = (2n * a + r.d) / (2n * r.d);
  return neg ? -q : q;
}

function applyRounding(name, value) {
  const v = ensureScalar(value);
  if (v instanceof Rational) {
    if (name === 'floor') return new Rational(floorRational(v), 1n);
    if (name === 'ceil') return new Rational(ceilRational(v), 1n);
    if (name === 'round') return new Rational(roundRationalHalfAway(v), 1n);
    return new Rational(v.n / v.d, 1n); // trunc toward zero
  }
  const x = realNumber(v, name);
  if (name === 'floor') return new Rational(BigInt(Math.floor(x)), 1n);
  if (name === 'ceil') return new Rational(BigInt(Math.ceil(x)), 1n);
  if (name === 'round') {
    const r = x < 0 ? -Math.floor(-x + 0.5) : Math.floor(x + 0.5);
    return new Rational(BigInt(r), 1n);
  }
  return new Rational(BigInt(Math.trunc(x)), 1n);
}

function cleanTrigResult(c, realInput = false) {
  let re = c.re;
  let im = c.im;
  if (realInput && Math.abs(im) < 1e-12) im = 0;
  if (Math.abs(im) < 1e-14) im = 0;
  if (Math.abs(re) < 1e-15) re = 0;
  if (Math.abs(Math.abs(re) - 1) < 1e-15) re = Math.sign(re);
  return new Approx(re, im);
}

const SIN_EXACT_DEG = {
  0: [0n, 1n], 30: [1n, 2n], 90: [1n, 1n], 150: [1n, 2n], 180: [0n, 1n],
  210: [-1n, 2n], 270: [-1n, 1n], 330: [-1n, 2n],
};
const COS_EXACT_DEG = {
  0: [1n, 1n], 60: [1n, 2n], 90: [0n, 1n], 120: [-1n, 2n], 180: [-1n, 1n],
  240: [-1n, 2n], 270: [0n, 1n], 300: [1n, 2n],
};
const TAN_EXACT_DEG = {
  0: [0n, 1n], 45: [1n, 1n], 135: [-1n, 1n], 180: [0n, 1n], 225: [1n, 1n], 315: [-1n, 1n],
};

function degreesOfAngle(arg, angleMode) {
  if (!(arg instanceof Rational)) return null;
  if (angleMode === 'deg') return arg;
  if (angleMode === 'grad') return arg.mul(new Rational(9n, 10n));
  return arg.isZero ? RAT_ZERO : null;
}

function reduceDegrees(d) {
  const den = d.d * 360n;
  let q = d.n / den;
  const r = d.n % den;
  if (r < 0n) q -= 1n;
  return d.sub(new Rational(q * 360n, 1n));
}

function exactTrig(name, arg, angleMode) {
  const deg = degreesOfAngle(arg, angleMode);
  if (deg === null) return null;
  const reduced = reduceDegrees(deg);
  if (reduced.d !== 1n) return null;
  const key = Number(reduced.n);
  if (name === 'tan' && (key === 90 || key === 270)) {
    throw err(`tan is undefined at ${key}°`, 'domain_error');
  }
  const table = name === 'sin' ? SIN_EXACT_DEG : name === 'cos' ? COS_EXACT_DEG : TAN_EXACT_DEG;
  const pair = table[key];
  if (!pair) return null;
  return new Rational(pair[0], pair[1]);
}

function angleFromRadians(rad, angleMode) {
  if (angleMode === 'deg') {
    const deg = rad * 180 / Math.PI;
    const rounded = Math.round(deg);
    if (Math.abs(deg - rounded) < 1e-11) return new Rational(BigInt(rounded), 1n);
    return new Approx(deg, 0);
  }
  if (angleMode === 'grad') {
    const grad = rad * 200 / Math.PI;
    const rounded = Math.round(grad);
    if (Math.abs(grad - rounded) < 1e-11) return new Rational(BigInt(rounded), 1n);
    return new Approx(grad, 0);
  }
  if (Math.abs(rad) < 1e-15) return RAT_ZERO;
  return new Approx(rad, 0);
}

function exactLogBase(x, base) {
  if (!(x instanceof Rational) || !(base instanceof Rational)) return null;
  if (x.isNegative || x.isZero || base.isNegative || base.isZero || base.isOne) return null;
  if (x.isOne) return RAT_ZERO;
  const baseAbove = base.cmp(RAT_ONE) > 0;
  const b = baseAbove ? base : base.inv();
  const signBase = baseAbove ? 1n : -1n;
  const xAbove = x.cmp(RAT_ONE) >= 0;
  const target = xAbove ? x : x.inv();
  const signX = xAbove ? 1n : -1n;
  let p = RAT_ONE;
  for (let k = 1n; k <= 2000n; k++) {
    p = p.mul(b);
    if (p.eq(target)) return new Rational(signBase * signX * k, 1n);
    if (p.cmp(target) > 0) break;
  }
  return null;
}

function complexLogQuotient(x, base) {
  const a = clog(approxPair(x));
  const b = clog(approxPair(base));
  return new Approx(...Object.values(cdiv(a, b)));
}

function callScalarFunction(rawName, args, opts, tok = null) {
  let name = rawName.toLowerCase();
  const aliases = {
    arcsin: 'asin', arccos: 'acos', arctan: 'atan',
    arcsinh: 'asinh', arccosh: 'acosh', arctanh: 'atanh',
    nthroot: 'root', lg: 'log10',
  };
  if (aliases[name]) name = aliases[name];
  const angleMode = opts.angleMode || 'rad';
  const at = () => (tok ? { position: tok.pos } : {});

  const unaryApprox = fn => {
    requireArgs(name, args, 1, 1, tok);
    const c = approxPair(args[0]);
    return Approx.fromComplex(fn(c));
  };

  switch (name) {
    case 'sqrt': requireArgs(name, args, 1, 1, tok); return scalarSqrt(args[0]);
    case 'cbrt': requireArgs(name, args, 1, 1, tok); return scalarCbrt(args[0]);
    case 'root': {
      requireArgs(name, args, 2, 2, tok);
      const n = ensureScalar(args[1]);
      if (!(n instanceof Rational) || !n.isInteger || n.isZero) throw err('root index must be a non-zero integer', 'domain_error', at());
      return scalarPow(args[0], new Rational(1n, 1n).div(n));
    }
    case 'abs': requireArgs(name, args, 1, 1, tok); return scalarAbs(args[0]);
    case 'sign': requireArgs(name, args, 1, 1, tok); return new Rational(scalarSign(args[0]), 1n);
    case 'floor': case 'ceil': case 'round': case 'trunc':
      requireArgs(name, args, 1, 1, tok);
      return applyRounding(name, args[0]);
    case 'exp': {
      requireArgs(name, args, 1, 1, tok);
      const a = ensureScalar(args[0]);
      if (a instanceof Rational && a.isZero) return RAT_ONE;
      if (a instanceof ComplexRational && a.isZero) return RAT_ONE;
      return unaryApprox(cexp);
    }
    case 'ln': {
      requireArgs(name, args, 1, 1, tok);
      const a = ensureScalar(args[0]);
      if (a instanceof Rational && a.isOne) return RAT_ZERO;
      if (a instanceof ComplexRational && a.isOne) return RAT_ZERO;
      return unaryApprox(clog);
    }
    case 'log10': case 'log2': {
      requireArgs(name, args, 1, 1, tok);
      const base = name === 'log10' ? new Rational(10n, 1n) : RAT_TWO;
      const exact = exactLogBase(ensureScalar(args[0]), base);
      if (exact !== null) return exact;
      return unaryApprox(c => cdiv(clog(c), clog(approxPair(base))));
    }
    case 'log': {
      if (args.length === 1) {
        const exact = exactLogBase(ensureScalar(args[0]), new Rational(10n, 1n));
        if (exact !== null) return exact;
        return unaryApprox(c => cdiv(clog(c), { re: Math.log(10), im: 0 }));
      }
      requireArgs(name, args, 2, 2, tok);
      const exact = exactLogBase(ensureScalar(args[0]), ensureScalar(args[1]));
      if (exact !== null) return exact;
      const xv = approxPair(args[0]);
      const bv = approxPair(args[1]);
      const ratio = cdiv(clog(xv), clog(bv));
      return new Approx(ratio.re, ratio.im);
    }
    case 'sin': case 'cos': case 'tan': {
      requireArgs(name, args, 1, 1, tok);
      const exact = exactTrig(name, ensureScalar(args[0]), angleMode);
      if (exact !== null) return exact;
      const a = ensureScalar(args[0]);
      const realInput = scalarIsReal(a);
      const c = approxPair(a);
      const rad = angleMode === 'deg' ? cmul(c, { re: Math.PI / 180, im: 0 })
        : angleMode === 'grad' ? cmul(c, { re: Math.PI / 200, im: 0 }) : c;
      const fn = name === 'sin' ? csin : name === 'cos' ? ccos : ctan;
      return cleanTrigResult(fn(rad), realInput);
    }
    case 'sec': case 'csc': case 'cot': {
      requireArgs(name, args, 1, 1, tok);
      const baseName = name === 'sec' ? 'cos' : name === 'csc' ? 'sin' : 'tan';
      const v = callScalarFunction(baseName, args, opts, tok);
      if (scalarIsZero(v)) throw err(`${name} is undefined at this angle`, 'domain_error', at());
      return scalarDiv(RAT_ONE, v);
    }
    case 'asin': case 'acos': case 'atan': {
      requireArgs(name, args, 1, 1, tok);
      const c = approxPair(args[0]);
      const fn = name === 'asin' ? casin : name === 'acos' ? cacos : catan;
      const r = fn(c);
      if (Math.abs(r.im) < 1e-14) return angleFromRadians(r.re, angleMode);
      return new Approx(r.re, r.im);
    }
    case 'atan2': {
      requireArgs(name, args, 2, 2, tok);
      const y = realNumber(args[0], 'atan2');
      const x = realNumber(args[1], 'atan2');
      if (x === 0 && y === 0) throw err('atan2(0, 0) is undefined', 'domain_error', at());
      return angleFromRadians(Math.atan2(y, x), angleMode);
    }
    case 'sinh': return unaryApprox(csinh);
    case 'cosh': return unaryApprox(ccosh);
    case 'tanh': return unaryApprox(ctanh);
    case 'asinh': return unaryApprox(casinh);
    case 'acosh': return unaryApprox(cacosh);
    case 'atanh': return unaryApprox(catanh);
    case 're': {
      requireArgs(name, args, 1, 1, tok);
      const a = ensureScalar(args[0]);
      if (a instanceof Rational) return a;
      if (a instanceof ComplexRational) return a.re;
      return new Approx(a.re, 0);
    }
    case 'im': {
      requireArgs(name, args, 1, 1, tok);
      const a = ensureScalar(args[0]);
      if (a instanceof Rational) return RAT_ZERO;
      if (a instanceof ComplexRational) return a.im;
      return new Approx(a.im, 0);
    }
    case 'conj': requireArgs(name, args, 1, 1, tok); return scalarConj(args[0]);
    case 'arg': {
      requireArgs(name, args, 1, 1, tok);
      const c = approxPair(args[0]);
      if (c.re === 0 && c.im === 0) throw err('arg(0) is undefined', 'domain_error', at());
      return angleFromRadians(Math.atan2(c.im, c.re), angleMode);
    }
    case 'deg': case 'rad': {
      requireArgs(name, args, 1, 1, tok);
      const x = realNumber(args[0], name);
      if (x === 0) return RAT_ZERO;
      return new Approx(name === 'deg' ? x * 180 / Math.PI : x * Math.PI / 180, 0);
    }
    case 'min': case 'max': {
      if (args.length === 0) throw err(`Function "${name}" expects at least 1 argument`, 'arity_error', at());
      let best = ensureScalar(args[0]);
      let bestVal = realNumber(best, name);
      for (let i = 1; i < args.length; i++) {
        const cur = ensureScalar(args[i]);
        const curVal = realNumber(cur, name);
        if (name === 'min' ? curVal < bestVal : curVal > bestVal) { best = cur; bestVal = curVal; }
      }
      return best;
    }
    case 'gcd': case 'lcm': {
      if (args.length < 2) throw err(`Function "${name}" expects at least 2 arguments`, 'arity_error', at());
      const ints = args.map((a, idx) => {
        const v = ensureScalar(a);
        if (!(v instanceof Rational) || !v.isInteger) throw err(`Function "${name}" requires integer arguments`, 'domain_error', at());
        return v.n;
      });
      let acc = bigAbs(ints[0]);
      for (let i = 1; i < ints.length; i++) {
        if (name === 'gcd') acc = bigGcd(acc, ints[i]);
        else acc = acc === 0n || ints[i] === 0n ? 0n : bigAbs((acc / bigGcd(acc, ints[i])) * ints[i]);
      }
      return new Rational(acc, 1n);
    }
    case 'mod': {
      requireArgs(name, args, 2, 2, tok);
      const a = ensureScalar(args[0]);
      const b = ensureScalar(args[1]);
      if (scalarIsZero(b)) throw err('Division by zero in mod', 'division_by_zero', at());
      if (a instanceof Rational && b instanceof Rational) {
        const q = a.div(b);
        const k = floorRational(q);
        return a.sub(b.mul(new Rational(k, 1n)));
      }
      const x = realNumber(a, 'mod');
      const y = realNumber(b, 'mod');
      return new Approx(x - y * Math.floor(x / y), 0);
    }
    case 'factorial': requireArgs(name, args, 1, 1, tok); return scalarFactorial(args[0]);
    default:
      throw err(`Unknown function "${rawName}"${tok ? ` at position ${tok.pos}` : ''}`, 'parse_error');
  }
}

function stripMathDelimiters(text) {
  let s = String(text ?? '').trim();
  if (s.startsWith('$$') && s.endsWith('$$') && s.length >= 4) s = s.slice(2, -2).trim();
  else if (s.startsWith('$') && s.endsWith('$') && s.length >= 2) s = s.slice(1, -1).trim();
  if (s.startsWith('\\[') && s.endsWith('\\]') && s.length >= 4) s = s.slice(2, -2).trim();
  if (s.startsWith('\\(') && s.endsWith('\\)') && s.length >= 4) s = s.slice(2, -2).trim();
  return s;
}

// ---------------------------------------------------------------------------
// Matrix text and array parsing
// ---------------------------------------------------------------------------

function splitTopLevel(text, separators) {
  const sepSet = new Set(separators);
  const parts = [];
  let depthParen = 0;
  let depthBracket = 0;
  let depthBrace = 0;
  let start = 0;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (ch === '\\' && i + 1 < text.length) {
      if (text[i + 1] === '{' || text[i + 1] === '}') { i++; continue; }
      continue;
    }
    if (ch === '(') depthParen++;
    else if (ch === ')') depthParen = Math.max(0, depthParen - 1);
    else if (ch === '[') depthBracket++;
    else if (ch === ']') depthBracket = Math.max(0, depthBracket - 1);
    else if (ch === '{') depthBrace++;
    else if (ch === '}') depthBrace = Math.max(0, depthBrace - 1);
    else if (depthParen === 0 && depthBracket === 0 && depthBrace === 0 && sepSet.has(ch)) {
      parts.push(text.slice(start, i));
      start = i + 1;
    }
  }
  parts.push(text.slice(start));
  return parts;
}

function splitLatexRows(body) {
  const rows = [];
  let start = 0;
  let depth = 0;
  for (let i = 0; i < body.length; i++) {
    const ch = body[i];
    if (ch === '\\' && body[i + 1] === '\\') {
      if (depth === 0) {
        rows.push(body.slice(start, i));
        i += 2;
        if (body[i] === '*') i++;
        while (i < body.length && /\s/.test(body[i])) i++;
        if (body[i] === '[') {
          const close = body.indexOf(']', i);
          if (close >= 0) i = close + 1;
        }
        start = i;
        i--;
        continue;
      }
      i++;
      continue;
    }
    if (ch === '{') depth++;
    else if (ch === '}') depth = Math.max(0, depth - 1);
  }
  rows.push(body.slice(start));
  return rows;
}

const OPEN_TO_CLOSE = { '[': ']', '(': ')', '<': '>', '⟨': '⟩', '{': '}' };
const CLOSE_FOR_OPEN = new Set([']', ')', '>', '⟩', '}']);

function matchingFenceEnd(text, openIndex = 0) {
  const open = text[openIndex];
  const close = OPEN_TO_CLOSE[open];
  if (!close) return -1;
  let depth = 0;
  for (let i = openIndex; i < text.length; i++) {
    if (text[i] === open) depth++;
    else if (text[i] === close) {
      depth--;
      if (depth === 0) return i;
    }
  }
  return -1;
}

function stripOuterFence(text) {
  let t = text.trim();
  if (!t) return t;
  if (t.startsWith('\\left') || t.startsWith('\\right')) {
    // handled by latex conversion for cells; here only clear a simple wrapper
  }
  if (OPEN_TO_CLOSE[t[0]]) {
    const end = matchingFenceEnd(t, 0);
    if (end === t.length - 1) return t.slice(1, -1).trim();
  }
  return t;
}

function isWrappedRow(text) {
  const t = text.trim();
  if (!t) return false;
  if (!OPEN_TO_CLOSE[t[0]]) return false;
  return matchingFenceEnd(t, 0) === t.length - 1;
}

function splitByTopLevelWhitespace(text) {
  const parts = [];
  let depthParen = 0;
  let depthBracket = 0;
  let depthBrace = 0;
  let start = -1;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (ch === '\\' && i + 1 < text.length) {
      if (start < 0) start = i;
      i++;
      continue;
    }
    if (ch === '(') depthParen++;
    else if (ch === ')') depthParen = Math.max(0, depthParen - 1);
    else if (ch === '[') depthBracket++;
    else if (ch === ']') depthBracket = Math.max(0, depthBracket - 1);
    else if (ch === '{') depthBrace++;
    else if (ch === '}') depthBrace = Math.max(0, depthBrace - 1);
    const top = depthParen === 0 && depthBracket === 0 && depthBrace === 0;
    if (top && /\s/.test(ch)) {
      if (start >= 0) { parts.push(text.slice(start, i)); start = -1; }
    } else if (start < 0) start = i;
  }
  if (start >= 0) parts.push(text.slice(start));
  return parts;
}

function canParseScalar(piece, opts) {
  try { parseScalar(piece, opts); return true; } catch { return false; }
}

function parseEntryCell(cell, rIdx, cIdx, opts) {
  const text = String(cell).trim();
  if (!text) {
    throw err(`Empty matrix entry at row ${rIdx + 1}, column ${cIdx + 1}`, 'parse_error', { row: rIdx + 1, column: cIdx + 1 });
  }
  try {
    return parseScalar(text, opts);
  } catch (e) {
    if (e instanceof MatrixError) {
      throw err(`Could not parse matrix entry "${text}" at row ${rIdx + 1}, column ${cIdx + 1}: ${e.message}`, e.code || 'parse_error', {
        position: e.position, row: rIdx + 1, column: cIdx + 1,
      });
    }
    throw e;
  }
}

function matrixFromGrid(grid, opts = {}) {
  if (!grid.length) throw err('Empty matrix', 'parse_error');
  const cols = grid[0].length;
  if (cols === 0) throw err('Empty matrix row', 'parse_error');
  grid.forEach((row, idx) => {
    if (row.length !== cols) {
      throw err(`Matrix rows have inconsistent lengths: row ${idx + 1} has ${row.length} entries, expected ${cols}`, 'dimension_error');
    }
  });
  return new Matrix(grid, { ...opts, _fromGrid: true });
}

function matrixFromNestedArray(input, opts = {}) {
  if (!Array.isArray(input) || input.length === 0) throw err('Empty matrix', 'parse_error');
  const first = input[0];
  const isNested = Array.isArray(first) || (first && typeof first === 'object' && Array.isArray(first.cells));
  let grid;
  if (!isNested) {
    grid = [input.map(v => toScalar(v, opts))];
  } else {
    grid = input.map((row, rIdx) => {
      const cells = Array.isArray(row) ? row : row && Array.isArray(row.cells) ? row.cells : null;
      if (!cells) throw err(`Matrix row ${rIdx + 1} is not an array`, 'parse_error');
      return cells.map(v => toScalar(v, opts));
    });
  }
  return matrixFromGrid(grid, opts);
}

/**
 * Parse a matrix from a nested array, a matrix-like object or text.
 * Supported text forms: [[1,2],[3,4]], [1 2; 3 4], "1,2; 3,4",
 * LaTeX pmatrix/bmatrix/Bmatrix/vmatrix/Vmatrix/matrix/array environments.
 */
export function parseMatrix(input, opts = {}) {
  if (input instanceof Matrix) return new Matrix(input.toArray({ raw: true }), { ...opts, _fromGrid: true });
  if (Array.isArray(input)) return matrixFromNestedArray(input, opts);
  if (input && typeof input === 'object') {
    if (Array.isArray(input.rows)) return parseMatrix(input.rows, opts);
    if (Array.isArray(input.matrix)) return parseMatrix(input.matrix, opts);
    if (Array.isArray(input.data)) return parseMatrix(input.data, opts);
    if (input.type === 'matrix' && Array.isArray(input.rows)) {
      const grid = input.rows.map(row => (row && Array.isArray(row.cells) ? row.cells : []));
      return matrixFromNestedArray(grid, opts);
    }
    throw err('Could not parse matrix object: expected rows, matrix or data array', 'parse_error');
  }
  const raw = String(input ?? '');
  const s = stripMathDelimiters(raw);
  if (!s) throw err('Empty matrix input', 'parse_error');

  const envMatch = /\\begin\{(pmatrix|bmatrix|Bmatrix|vmatrix|Vmatrix|smallmatrix|matrix|array)(\*?)\}/.exec(s);
  if (envMatch) {
    const envName = envMatch[1] + envMatch[2];
    let start = envMatch.index + envMatch[0].length;
    if (envMatch[1] === 'array') {
      while (start < s.length && /\s/.test(s[start])) start++;
      if (s[start] === '{') {
        let depth = 0;
        while (start < s.length) {
          if (s[start] === '{') depth++;
          else if (s[start] === '}') {
            depth--;
            if (depth === 0) { start++; break; }
          }
          start++;
        }
      }
    }
    const endToken = `\\end{${envName}}`;
    const end = s.indexOf(endToken, start);
    if (end < 0) throw err(`Missing \\end{${envName}} in matrix`, 'parse_error');
    let body = s.slice(start, end);
    body = body.replace(/\\(?:hline|hdashline)\b/g, ' ').replace(/\\cline\{[^{}]*\}/g, ' ');
    const rowTexts = splitLatexRows(body).map(r => r.trim()).filter(r => r.length > 0);
    if (!rowTexts.length) throw err('Empty matrix', 'parse_error');
    const grid = rowTexts.map((rowText, rIdx) => {
      const cells = splitTopLevel(rowText, ['&']).map(c => c.trim());
      return cells.map((cell, cIdx) => parseEntryCell(cell, rIdx, cIdx, opts));
    });
    return matrixFromGrid(grid, opts);
  }

  let t = s.trim();
  t = stripOuterFence(t);
  const latexRowSplit = t.includes('\\\\') ? splitLatexRows(t).map(x => x.trim()).filter(x => x.length > 0) : null;
  const rowSplit = splitTopLevel(t, [';', '\n']);
  let rowTexts;
  if (latexRowSplit && latexRowSplit.length > 1) {
    rowTexts = latexRowSplit;
  } else if (rowSplit.length > 1) {
    rowTexts = rowSplit.map(x => x.trim()).filter(x => x.length > 0);
  } else {
    // [[1,2],[3,4]] style: after stripping the outer fence, rows are bracketed groups
    const topComma = splitTopLevel(t, [',']);
    if (topComma.length > 1 && topComma.every(item => isWrappedRow(item))) {
      rowTexts = topComma.map(x => x.trim());
    } else {
      rowTexts = [t];
    }
  }
  if (!rowTexts.length) throw err('Empty matrix input', 'parse_error');
  const grid = rowTexts.map((rowTextRaw, rIdx) => {
    let rowText = rowTextRaw.trim();
    if (isWrappedRow(rowText) && rowTextTextLooksLikeRow(rowText)) rowText = stripOuterFence(rowText);
    let cellTexts;
    const amp = splitTopLevel(rowText, ['&']);
    if (amp.length > 1) cellTexts = amp;
    else {
      const commas = splitTopLevel(rowText, [',']);
      if (commas.length > 1) cellTexts = commas;
      else {
        const ws = splitByTopLevelWhitespace(rowText);
        if (ws.length > 1 && ws.every(piece => canParseScalar(piece, opts))) cellTexts = ws;
        else cellTexts = [rowText];
      }
    }
    const cells = cellTexts.map(c => c.trim());
    return cells.map((cell, cIdx) => parseEntryCell(cell, rIdx, cIdx, opts));
  });
  return matrixFromGrid(grid, opts);
}

function rowTextTextLooksLikeRow(text) {
  // A row such as "[1, 2]" is unwrapped; a single cell "[1,2]" (a matrix itself)
  // is also unwrapped safely because the inner commas are handled below.
  return isWrappedRow(text);
}

/** Parse a vector (1-D list of scalars) from text or arrays. */
export function parseVector(input, opts = {}) {
  if (input instanceof Matrix) return matrixToVector(input);
  if (Array.isArray(input)) {
    if (input.length === 0) throw err('Empty vector', 'parse_error');
    if (Array.isArray(input[0]) || (input[0] && Array.isArray(input[0].cells))) {
      return matrixToVector(parseMatrix(input, opts));
    }
    return input.map(v => toScalar(v, opts));
  }
  const raw = String(input ?? '').trim();
  if (!raw) throw err('Empty vector', 'parse_error');
  const s = stripMathDelimiters(raw);
  if (/\\begin\{/.test(s)) return matrixToVector(parseMatrix(s, opts));
  let t = /[\\{}]/.test(s) ? latexToPlain(s) : s;
  // Strip a single outer fence, e.g. (1, 2, 3), <1, 2, 3>, ⟨1, 2, 3⟩.
  if (OPEN_TO_CLOSE[t[0]]) {
    const end = matchingFenceEnd(t, 0);
    if (end === t.length - 1) t = t.slice(1, -1).trim();
  }
  let parts = splitTopLevel(t, [',', ';', '\n']);
  if (parts.length === 1) {
    const ws = splitByTopLevelWhitespace(t);
    if (ws.length > 1 && ws.every(piece => canParseScalar(piece, opts))) parts = ws;
  }
  parts = parts.map(p => p.trim());
  if (parts.some(p => p === '')) throw err('Empty vector component', 'parse_error');
  return parts.map((p, idx) => {
    try { return parseScalar(p, opts); }
    catch (e) {
      if (e instanceof MatrixError) throw err(`Could not parse vector component ${idx + 1} "${p}": ${e.message}`, e.code || 'parse_error', { position: e.position, index: idx + 1 });
      throw e;
    }
  });
}

export function matrixToVector(m) {
  const A = m instanceof Matrix ? m : parseMatrix(m);
  if (A.rows === 1) return A.data[0].slice();
  if (A.cols === 1) return A.data.map(row => row[0]);
  throw err(`Expected a vector (1×n or n×1 matrix), got ${A.rows}×${A.cols}`, 'not_vector');
}

export function vectorToMatrix(v, opts = {}) {
  const values = Array.isArray(v) ? v.map(x => toScalar(x)) : parseVector(v, opts);
  if (opts.column === false) return new Matrix([values], { _fromGrid: true });
  return new Matrix(values.map(x => [x]), { _fromGrid: true });
}

// ---------------------------------------------------------------------------
// Matrix value
// ---------------------------------------------------------------------------

export class Matrix {
  constructor(rows, opts = {}) {
    if (rows instanceof Matrix) {
      this.data = rows.data.map(row => row.slice());
      return;
    }
    if (!Array.isArray(rows)) {
      const parsed = parseMatrix(rows, opts);
      this.data = parsed.data.map(row => row.slice());
      return;
    }
    if (rows.length === 0) throw err('Empty matrix', 'parse_error');
    const grid = rows.map((row, rIdx) => {
      if (!Array.isArray(row)) throw err(`Matrix row ${rIdx + 1} is not an array`, 'parse_error');
      return row.map(v => toScalar(v, opts));
    });
    if (grid.some(row => row.length === 0)) throw err('Empty matrix row', 'parse_error');
    const cols = grid[0].length;
    if (grid.some(row => row.length !== cols)) {
      throw err('Matrix rows have inconsistent lengths', 'dimension_error');
    }
    this.data = grid;
  }

  static from(rows, opts = {}) { return rows instanceof Matrix ? rows.clone() : new Matrix(rows, opts); }
  static parse(text, opts = {}) { return parseMatrix(text, opts); }
  static identity(n) { return identity(n); }
  static zeros(rows, cols = rows) { return zeros(rows, cols); }
  static ones(rows, cols = rows) { return ones(rows, cols); }
  static diag(values) { return diagonal(values); }
  static column(values) { return vectorToMatrix(values, { column: true }); }
  static row(values) { return vectorToMatrix(values, { column: false }); }

  get rows() { return this.data.length; }
  get cols() { return this.data[0].length; }
  get shape() { return [this.rows, this.cols]; }

  get(i, j) {
    if (i < 0 || j < 0 || i >= this.rows || j >= this.cols) {
      throw err(`Matrix index (${i}, ${j}) out of range for ${this.rows}×${this.cols} matrix`, 'index_error');
    }
    return this.data[i][j];
  }

  set(i, j, value) {
    if (i < 0 || j < 0 || i >= this.rows || j >= this.cols) {
      throw err(`Matrix index (${i}, ${j}) out of range for ${this.rows}×${this.cols} matrix`, 'index_error');
    }
    this.data[i][j] = toScalar(value);
    return this;
  }

  clone() {
    const copy = Object.create(Matrix.prototype);
    copy.data = this.data.map(row => row.slice());
    return copy;
  }

  toArray(opts = {}) {
    if (opts.raw === true) return this.data.map(row => row.slice());
    const { format, digits, numberFormat } = opts;
    return this.data.map(row => row.map(v => formatScalar(v, { format, digits, numberFormat })));
  }

  entries() {
    return this.data.map(row => row.slice());
  }

  tolist() {
    return this.data.map(row => row.slice());
  }

  toLatex(opts = {}) {
    const envByFence = { paren: 'pmatrix', bracket: 'bmatrix', brace: 'Bmatrix', bar: 'vmatrix', norm: 'Vmatrix', none: 'matrix' };
    const env = opts.env || envByFence[opts.fence] || 'pmatrix';
    const rows = this.data.map(row => row.map(v => scalarToLatex(v, opts)).join(' & ')).join(' \\\\ ');
    return `\\begin{${env}} ${rows} \\end{${env}}`;
  }

  toString(opts = {}) {
    return `[${this.data.map(row => `[${row.map(v => formatScalar(v, opts)).join(', ')}]`).join(', ')}]`;
  }

  toJSON() { return this.toArray(); }

  equals(other, tolerance = 1e-9) {
    let B;
    try { B = other instanceof Matrix ? other : parseMatrix(other); } catch { return false; }
    if (this.rows !== B.rows || this.cols !== B.cols) return false;
    const exactBoth = allExact(this) && allExact(B);
    for (let i = 0; i < this.rows; i++) {
      for (let j = 0; j < this.cols; j++) {
        const a = this.data[i][j];
        const b = B.data[i][j];
        if (exactBoth) { if (!scalarEqualsExact(a, b)) return false; }
        else if (!scalarApproxEquals(a, b, tolerance)) return false;
      }
    }
    return true;
  }

  equalsExact(other) {
    let B;
    try { B = other instanceof Matrix ? other : parseMatrix(other); } catch { return false; }
    if (this.rows !== B.rows || this.cols !== B.cols) return false;
    for (let i = 0; i < this.rows; i++) {
      for (let j = 0; j < this.cols; j++) {
        if (!scalarEqualsExact(this.data[i][j], B.data[i][j])) return false;
      }
    }
    return true;
  }

  isSquare() { return this.rows === this.cols; }
  isVector() { return this.rows === 1 || this.cols === 1; }

  isZero(tolerance = 0) {
    const tol = tolerance * Math.max(1, maxAbsMagnitude(this));
    for (const row of this.data) for (const v of row) {
      if (allExactScalar(v) ? !scalarIsZero(v) : scalarMagnitude(v) > tol) return false;
    }
    return true;
  }

  isIdentity(tolerance = 1e-9) {
    if (!this.isSquare()) return false;
    const tol = tolerance * Math.max(1, maxAbsMagnitude(this));
    for (let i = 0; i < this.rows; i++) {
      for (let j = 0; j < this.cols; j++) {
        const v = this.data[i][j];
        const target = i === j ? 1 : 0;
        if (allExactScalar(v)) {
          if (!scalarEqualsExact(v, new Rational(BigInt(target), 1n))) return false;
        } else if (Math.hypot(v.re - target, v.im) > tol) return false;
      }
    }
    return true;
  }

  isSymmetric(tolerance = 1e-9) {
    if (!this.isSquare()) return false;
    for (let i = 0; i < this.rows; i++) {
      for (let j = i + 1; j < this.cols; j++) {
        const a = this.data[i][j];
        const b = this.data[j][i];
        if (allExactScalar(a) && allExactScalar(b)) {
          if (!scalarEqualsExact(a, b)) return false;
        } else if (!scalarApproxEquals(a, b, tolerance)) return false;
      }
    }
    return true;
  }

  add(other) { return add(this, other); }
  subtract(other) { return subtract(this, other); }
  sub(other) { return subtract(this, other); }
  multiply(other) { return multiply(this, other); }
  mul(other) { return multiply(this, other); }
  scale(k) { return scale(this, k); }
  transpose() { return transpose(this); }
  determinant() { return determinant(this); }
  det() { return determinant(this); }
  inverse() { return inverse(this); }
  inv() { return inverse(this); }
  rank(opts) { return rank(this, opts); }
  rref(opts) { return rref(this, opts); }
  trace() { return trace(this); }
  adjugate() { return adjugate(this); }
  power(n) { return power(this, n); }
}

function allExactScalar(v) {
  return v instanceof Rational || v instanceof ComplexRational;
}

function allExact(A) {
  for (const row of A.data) for (const v of row) if (!allExactScalar(v)) return false;
  return true;
}

function maxAbsMagnitude(A) {
  let m = 0;
  for (const row of A.data) for (const v of row) {
    const x = approxPair(v);
    m = Math.max(m, Math.hypot(x.re, x.im));
  }
  return m;
}

function approxComplexMatrix(A) {
  return A.data.map(row => row.map(v => approxPair(v)));
}

function complexMatrixToApprox(M) {
  return new Matrix(M.map(row => row.map(c => new Approx(c.re, c.im))), { _fromGrid: true });
}

function cleanComplexNumber(c, tol = 0) {
  let re = c.re;
  let im = c.im;
  if (Object.is(re, -0)) re = 0;
  if (Object.is(im, -0)) im = 0;
  if (tol > 0) {
    if (Math.abs(re) <= tol) re = 0;
    if (Math.abs(im) <= tol) im = 0;
  }
  return { re, im };
}

// ---------------------------------------------------------------------------
// Basic matrix operations
// ---------------------------------------------------------------------------

export function identity(n) {
  if (!Number.isInteger(n) || n < 0) throw err('Identity matrix size must be a non-negative integer', 'invalid_argument');
  return new Matrix(Array.from({ length: n }, (_, i) => Array.from({ length: n }, (_, j) => new Rational(i === j ? 1n : 0n, 1n))), { _fromGrid: true });
}

export function zeros(rows, cols = rows) {
  if (!Number.isInteger(rows) || !Number.isInteger(cols) || rows < 0 || cols < 0) throw err('Matrix dimensions must be non-negative integers', 'invalid_argument');
  if (rows === 0 || cols === 0) throw err('Matrix dimensions must be positive', 'invalid_argument');
  return new Matrix(Array.from({ length: rows }, () => Array.from({ length: cols }, () => RAT_ZERO)), { _fromGrid: true });
}

export function ones(rows, cols = rows) {
  if (!Number.isInteger(rows) || !Number.isInteger(cols) || rows < 1 || cols < 1) throw err('Matrix dimensions must be positive integers', 'invalid_argument');
  return new Matrix(Array.from({ length: rows }, () => Array.from({ length: cols }, () => RAT_ONE)), { _fromGrid: true });
}

export function diagonal(values) {
  const vals = Array.isArray(values) ? values.map(v => toScalar(v)) : parseVector(values);
  const n = vals.length;
  if (n === 0) throw err('Empty diagonal', 'invalid_argument');
  return new Matrix(Array.from({ length: n }, (_, i) => Array.from({ length: n }, (_, j) => (i === j ? vals[i] : RAT_ZERO))), { _fromGrid: true });
}

export { diagonal as diag };

function asMatrix(value, name = 'matrix') {
  if (value instanceof Matrix) return value;
  try { return parseMatrix(value); }
  catch (e) {
    if (e instanceof MatrixError) throw err(`Could not parse ${name}: ${e.message}`, e.code || 'parse_error', { position: e.position });
    throw e;
  }
}

export function add(a, b) {
  const A = asMatrix(a, 'first matrix');
  const B = asMatrix(b, 'second matrix');
  if (A.rows !== B.rows || A.cols !== B.cols) {
    throw err(`Incompatible dimensions for addition: ${A.rows}×${A.cols} and ${B.rows}×${B.cols}`, 'dimension_error');
  }
  return new Matrix(A.data.map((row, i) => row.map((v, j) => scalarAdd(v, B.data[i][j]))), { _fromGrid: true });
}

export function subtract(a, b) {
  const A = asMatrix(a, 'first matrix');
  const B = asMatrix(b, 'second matrix');
  if (A.rows !== B.rows || A.cols !== B.cols) {
    throw err(`Incompatible dimensions for subtraction: ${A.rows}×${A.cols} and ${B.rows}×${B.cols}`, 'dimension_error');
  }
  return new Matrix(A.data.map((row, i) => row.map((v, j) => scalarSub(v, B.data[i][j]))), { _fromGrid: true });
}

export { subtract as sub };

export function negate(a) {
  const A = asMatrix(a);
  return new Matrix(A.data.map(row => row.map(v => scalarNeg(v))), { _fromGrid: true });
}

export function multiply(a, b) {
  const A = asMatrix(a, 'first matrix');
  const B = asMatrix(b, 'second matrix');
  if (A.cols !== B.rows) {
    throw err(`Incompatible dimensions for multiplication: ${A.rows}×${A.cols} and ${B.rows}×${B.cols}`, 'dimension_error');
  }
  const out = Array.from({ length: A.rows }, () => new Array(B.cols));
  for (let i = 0; i < A.rows; i++) {
    for (let j = 0; j < B.cols; j++) {
      let acc = RAT_ZERO;
      for (let k = 0; k < A.cols; k++) {
        const prod = scalarMul(A.data[i][k], B.data[k][j]);
        acc = scalarAdd(acc, prod);
      }
      out[i][j] = acc;
    }
  }
  return new Matrix(out, { _fromGrid: true });
}

export { multiply as mul };

export function scale(a, k) {
  const A = asMatrix(a);
  const s = ensureScalar(k);
  return new Matrix(A.data.map(row => row.map(v => scalarMul(v, s))), { _fromGrid: true });
}

export function transpose(a) {
  const A = asMatrix(a);
  const out = Array.from({ length: A.cols }, (_, i) => Array.from({ length: A.rows }, (_, j) => A.data[j][i]));
  return new Matrix(out, { _fromGrid: true });
}

export function augment(a, b) {
  const A = asMatrix(a, 'first matrix');
  const B = asMatrix(b, 'second matrix');
  if (A.rows !== B.rows) {
    throw err(`Incompatible dimensions for augmentation: ${A.rows}×${A.cols} and ${B.rows}×${B.cols}`, 'dimension_error');
  }
  return new Matrix(A.data.map((row, i) => row.concat(B.data[i])), { _fromGrid: true });
}

export function trace(a) {
  const A = asMatrix(a);
  if (A.rows !== A.cols) throw err('Trace requires a square matrix', 'not_square');
  let acc = RAT_ZERO;
  for (let i = 0; i < A.rows; i++) acc = scalarAdd(acc, A.data[i][i]);
  return acc;
}

export function determinant(a) {
  const A = asMatrix(a);
  if (A.rows !== A.cols) throw err(`Determinant requires a square matrix, got ${A.rows}×${A.cols}`, 'not_square');
  const n = A.rows;
  if (n === 1) return A.data[0][0];
  if (n === 2) return scalarSub(scalarMul(A.data[0][0], A.data[1][1]), scalarMul(A.data[0][1], A.data[1][0]));
  if (allExact(A)) return determinantExactBareiss(A);
  return determinantApproxLU(A);
}

export { determinant as det };

function determinantExactBareiss(A) {
  const n = A.rows;
  const M = A.clone();
  let sign = RAT_ONE;
  let prev = RAT_ONE;
  for (let k = 0; k < n - 1; k++) {
    let pivotRow = -1;
    for (let r = k; r < n; r++) {
      if (!scalarIsZero(M.data[r][k])) { pivotRow = r; break; }
    }
    if (pivotRow === -1) return RAT_ZERO;
    if (pivotRow !== k) {
      const tmp = M.data[k];
      M.data[k] = M.data[pivotRow];
      M.data[pivotRow] = tmp;
      sign = scalarNeg(sign);
    }
    const pivot = M.data[k][k];
    for (let i = k + 1; i < n; i++) {
      for (let j = k + 1; j < n; j++) {
        const num = scalarSub(scalarMul(M.data[i][j], pivot), scalarMul(M.data[i][k], M.data[k][j]));
        M.data[i][j] = scalarDiv(num, prev);
      }
      M.data[i][k] = RAT_ZERO;
    }
    prev = pivot;
  }
  return scalarMul(sign, M.data[n - 1][n - 1]);
}

function determinantApproxLU(A, tolerance = 1e-12) {
  const n = A.rows;
  const M = approxComplexMatrix(A);
  const tol = tolerance * Math.max(1, maxAbsMagnitude(A));
  let det = { re: 1, im: 0 };
  let sign = 1;
  for (let k = 0; k < n; k++) {
    let pivotRow = k;
    let best = cabs(M[k][k]);
    for (let r = k + 1; r < n; r++) {
      const v = cabs(M[r][k]);
      if (v > best) { best = v; pivotRow = r; }
    }
    if (best <= tol) return new Approx(0, 0);
    if (pivotRow !== k) {
      const tmp = M[k]; M[k] = M[pivotRow]; M[pivotRow] = tmp;
      sign = -sign;
    }
    const pivot = M[k][k];
    det = cmul(det, pivot);
    for (let i = k + 1; i < n; i++) {
      const factor = cdiv(M[i][k], pivot);
      for (let j = k + 1; j < n; j++) {
        M[i][j] = csub(M[i][j], cmul(factor, M[k][j]));
      }
      M[i][k] = { re: 0, im: 0 };
    }
  }
  const cleaned = cleanComplexNumber({ re: sign * det.re, im: sign * det.im }, 0);
  return new Approx(cleaned.re, cleaned.im);
}

export function inverse(a) {
  const A = asMatrix(a);
  if (A.rows !== A.cols) throw err('Inverse requires a square matrix', 'not_square');
  const n = A.rows;
  if (n === 1) {
    const v = A.data[0][0];
    if (scalarIsZero(v)) throw err('Matrix is singular (determinant 0); inverse does not exist', 'singular_matrix');
    return new Matrix([[scalarDiv(RAT_ONE, v)]], { _fromGrid: true });
  }
  const exact = allExact(A);
  const tol = 1e-12 * Math.max(1, maxAbsMagnitude(A));
  if (exact) {
    const M = A.data.map(row => row.slice());
    const I = identity(n).data;
    const aug = M.map((row, i) => row.concat(I[i]));
    for (let col = 0; col < n; col++) {
      let pivotRow = -1;
      for (let r = col; r < n; r++) {
        if (!scalarIsZero(aug[r][col])) { pivotRow = r; break; }
      }
      if (pivotRow === -1) throw err('Matrix is singular (determinant 0); inverse does not exist', 'singular_matrix');
      if (pivotRow !== col) { const tmp = aug[col]; aug[col] = aug[pivotRow]; aug[pivotRow] = tmp; }
      const pivot = aug[col][col];
      if (!scalarIsOne(pivot)) {
        const invPivot = scalarDiv(RAT_ONE, pivot);
        for (let j = 0; j < 2 * n; j++) aug[col][j] = scalarMul(aug[col][j], invPivot);
      }
      for (let r = 0; r < n; r++) {
        if (r === col) continue;
        const factor = aug[r][col];
        if (scalarIsZero(factor)) continue;
        for (let j = 0; j < 2 * n; j++) {
          aug[r][j] = scalarSub(aug[r][j], scalarMul(factor, aug[col][j]));
        }
      }
    }
    return new Matrix(aug.map(row => row.slice(n)), { _fromGrid: true });
  }
  const M = approxComplexMatrix(A);
  const I = Array.from({ length: n }, (_, i) => Array.from({ length: n }, (_, j) => ({ re: i === j ? 1 : 0, im: 0 })));
  const aug = M.map((row, i) => row.concat(I[i]));
  for (let col = 0; col < n; col++) {
    let pivotRow = col;
    let best = cabs(aug[col][col]);
    for (let r = col + 1; r < n; r++) {
      const v = cabs(aug[r][col]);
      if (v > best) { best = v; pivotRow = r; }
    }
    if (best <= tol) throw err('Matrix is singular (determinant 0); inverse does not exist', 'singular_matrix');
    if (pivotRow !== col) { const tmp = aug[col]; aug[col] = aug[pivotRow]; aug[pivotRow] = tmp; }
    const pivot = aug[col][col];
    const invPivot = cdiv({ re: 1, im: 0 }, pivot);
    for (let j = 0; j < 2 * n; j++) aug[col][j] = cmul(aug[col][j], invPivot);
    for (let r = 0; r < n; r++) {
      if (r === col) continue;
      const factor = aug[r][col];
      if (cabs(factor) <= tol) { aug[r][col] = { re: 0, im: 0 }; continue; }
      for (let j = 0; j < 2 * n; j++) aug[r][j] = csub(aug[r][j], cmul(factor, aug[col][j]));
    }
  }
  const result = aug.map(row => row.slice(n).map(c => {
    const cleaned = cleanComplexNumber(c, tol);
    return new Approx(cleaned.re, cleaned.im);
  }));
  return new Matrix(result, { _fromGrid: true });
}

export { inverse as inv };

function scalarStepText(v) {
  if (v instanceof Rational || v instanceof ComplexRational) return v.toString();
  return v.toString({ digits: 6 });
}

function cleanApproxCells(M, tol) {
  for (let i = 0; i < M.rows; i++) {
    for (let j = 0; j < M.cols; j++) {
      const v = M.data[i][j];
      if (v instanceof Approx) {
        const cleaned = cleanComplexNumber({ re: v.re, im: v.im }, tol);
        if (cleaned.re !== v.re || cleaned.im !== v.im) M.data[i][j] = new Approx(cleaned.re, cleaned.im);
      }
    }
  }
}

/**
 * Reduced row-echelon form with the row-operation trace.
 * @returns {{matrix: Matrix, pivots: number[], steps: object[]}} pivots are 1-based.
 */
export function rrefWithSteps(a, opts = {}) {
  const A = asMatrix(a);
  const exact = allExact(A);
  const rows = A.rows;
  const cols = A.cols;
  const tol = exact ? 0 : (opts.tolerance ?? 1e-10) * Math.max(1, maxAbsMagnitude(A));
  const M = A.clone();
  const steps = [];
  const pivots = [];
  let row = 0;

  const isZeroAt = (r, c) => {
    const v = M.data[r][c];
    if (v instanceof Approx) return Math.hypot(v.re, v.im) <= tol;
    return scalarIsZero(v);
  };
  const isOneAt = (r, c) => {
    const v = M.data[r][c];
    if (v instanceof Approx) return Math.hypot(v.re - 1, v.im) <= tol;
    return scalarIsOne(v);
  };
  const pivotMagnitude = (r, c) => {
    const v = M.data[r][c];
    if (v instanceof Approx) return Math.hypot(v.re, v.im);
    return scalarMagnitude(v);
  };

  for (let col = 0; col < cols && row < rows; col++) {
    let pivotRow = -1;
    if (exact) {
      for (let r = row; r < rows; r++) {
        if (!scalarIsZero(M.data[r][col])) { pivotRow = r; break; }
      }
    } else {
      let best = tol;
      for (let r = row; r < rows; r++) {
        const m = pivotMagnitude(r, col);
        if (m > best) { best = m; pivotRow = r; }
      }
    }
    if (pivotRow === -1) continue;
    if (pivotRow !== row) {
      const tmp = M.data[row];
      M.data[row] = M.data[pivotRow];
      M.data[pivotRow] = tmp;
      steps.push({ rule: 'Row swap', detail: `Swap R${row + 1} and R${pivotRow + 1}`, matrix: M.toLatex() });
    }
    const pivot = M.data[row][col];
    if (!isOneAt(row, col)) {
      const invPivot = scalarDiv(RAT_ONE, pivot);
      for (let j = 0; j < cols; j++) M.data[row][j] = scalarMul(M.data[row][j], invPivot);
      if (!exact) cleanApproxCells(M, tol);
      steps.push({ rule: 'Scale pivot row', detail: `R${row + 1} ← R${row + 1} / (${scalarStepText(pivot)})`, matrix: M.toLatex() });
    }
    for (let r = 0; r < rows; r++) {
      if (r === row) continue;
      if (isZeroAt(r, col)) {
        if (!exact) M.data[r][col] = new Approx(0, 0);
        continue;
      }
      const factor = M.data[r][col];
      for (let j = 0; j < cols; j++) {
        M.data[r][j] = scalarSub(M.data[r][j], scalarMul(factor, M.data[row][j]));
      }
      if (!exact) {
        M.data[r][col] = new Approx(0, 0);
        cleanApproxCells(M, tol);
      } else {
        M.data[r][col] = RAT_ZERO;
      }
      steps.push({ rule: 'Eliminate column', detail: `R${r + 1} ← R${r + 1} − (${scalarStepText(factor)})·R${row + 1}`, matrix: M.toLatex() });
    }
    pivots.push(col + 1);
    row++;
  }
  if (!exact) cleanApproxCells(M, tol);
  return { matrix: M, pivots, steps };
}

export function rref(a, opts = {}) {
  return rrefWithSteps(a, opts).matrix;
}

export function rank(a, opts = {}) {
  return rrefWithSteps(a, opts).pivots.length;
}

export function adjugate(a) {
  const A = asMatrix(a);
  if (A.rows !== A.cols) throw err('Adjugate requires a square matrix', 'not_square');
  const n = A.rows;
  if (n === 1) return new Matrix([[RAT_ONE]], { _fromGrid: true });
  if (n === 2) {
    return new Matrix([
      [A.data[1][1], scalarNeg(A.data[0][1])],
      [scalarNeg(A.data[1][0]), A.data[0][0]],
    ], { _fromGrid: true });
  }
  const out = Array.from({ length: n }, () => new Array(n));
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < n; j++) {
      const minorRows = [];
      for (let r = 0; r < n; r++) {
        if (r === i) continue;
        const mr = [];
        for (let c = 0; c < n; c++) if (c !== j) mr.push(A.data[r][c]);
        minorRows.push(mr);
      }
      const minor = new Matrix(minorRows, { _fromGrid: true });
      const cofactor = determinant(minor);
      const signed = (i + j) % 2 === 0 ? cofactor : scalarNeg(cofactor);
      out[j][i] = signed;
    }
  }
  return new Matrix(out, { _fromGrid: true });
}

export { adjugate as adj };

export function cofactorMatrix(a) {
  const A = asMatrix(a);
  if (A.rows !== A.cols) throw err('Cofactor matrix requires a square matrix', 'not_square');
  const n = A.rows;
  const out = Array.from({ length: n }, () => new Array(n));
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < n; j++) {
      const minorRows = [];
      for (let r = 0; r < n; r++) {
        if (r === i) continue;
        const mr = [];
        for (let c = 0; c < n; c++) if (c !== j) mr.push(A.data[r][c]);
        minorRows.push(mr);
      }
      const minor = new Matrix(minorRows, { _fromGrid: true });
      const cof = determinant(minor);
      out[i][j] = (i + j) % 2 === 0 ? cof : scalarNeg(cof);
    }
  }
  return new Matrix(out, { _fromGrid: true });
}

export function power(a, exponent) {
  const A = asMatrix(a);
  if (A.rows !== A.cols) throw err('Matrix power requires a square matrix', 'not_square');
  let e;
  if (typeof exponent === 'number') {
    if (!Number.isInteger(exponent)) throw err('Matrix exponent must be an integer', 'invalid_argument');
    e = BigInt(exponent);
  } else if (typeof exponent === 'bigint') e = exponent;
  else {
    const s = ensureScalar(exponent);
    if (s instanceof Rational && s.isInteger) e = s.n;
    else if (s instanceof ComplexRational && s.im.isZero && s.re.isInteger) e = s.re.n;
    else if (s instanceof Approx && s.im === 0 && Number.isInteger(s.re)) e = BigInt(s.re);
    else throw err('Matrix exponent must be an integer', 'invalid_argument');
  }
  if (bigAbs(e) > 1000n) throw err('Matrix exponent is too large (limit 1000)', 'invalid_argument');
  if (e === 0n) return identity(A.rows);
  let base = A;
  let k = e;
  if (k < 0n) { base = inverse(A); k = -k; }
  let result = identity(A.rows);
  while (k > 0n) {
    if (k & 1n) result = multiply(result, base);
    k >>= 1n;
    if (k) base = multiply(base, base);
  }
  return result;
}

// ---------------------------------------------------------------------------
// Linear systems and nullspace
// ---------------------------------------------------------------------------

function nullspaceFromRref(R, pivots, cols, exact) {
  const pivotSet = new Set(pivots);
  const freeCols = [];
  for (let c = 1; c <= cols; c++) if (!pivotSet.has(c)) freeCols.push(c);
  const zero = exact ? RAT_ZERO : new Approx(0, 0);
  const one = exact ? RAT_ONE : new Approx(1, 0);
  const vectors = [];
  for (const f of freeCols) {
    const v = Array.from({ length: cols }, () => zero);
    v[f - 1] = one;
    for (let pr = 0; pr < pivots.length; pr++) {
      const pc = pivots[pr];
      v[pc - 1] = scalarNeg(R.data[pr][f - 1]);
    }
    vectors.push(new Matrix(v.map(x => [x]), { _fromGrid: true }));
  }
  return { vectors, freeCols };
}

export function nullspace(a, opts = {}) {
  const A = asMatrix(a);
  const exact = allExact(A);
  const { matrix: R, pivots } = rrefWithSteps(A, opts);
  return nullspaceFromRref(R, pivots, A.cols, exact).vectors;
}

function formatLinearCombination(constant, terms, opts = {}) {
  // terms: [{coef: Scalar, name: string}]
  const latex = opts.latex === true;
  const parts = [];
  const zero = scalarSub(constant, constant);
  const fmt = (v) => (latex ? scalarToLatex(v) : formatScalar(v));
  const addSigned = (v, name) => {
    if (scalarIsZero(v)) return;
    const negative = scalarIsReal(v) && scalarSign(v) < 0;
    const mag = negative ? scalarNeg(v) : v;
    const magText = fmt(mag);
    const isOne = scalarIsOne(mag);
    let piece;
    if (name === '') piece = magText;
    else if (isOne) piece = name;
    else {
      const needsParens = magText.includes('/') || magText.includes('+') || magText.includes(' - ') || magText.includes('e');
      piece = (needsParens && !latex ? `(${magText})` : magText) + name;
    }
    if (parts.length === 0) parts.push((negative ? '-' : '') + piece);
    else parts.push((negative ? ' - ' : ' + ') + piece);
  };
  addSigned(constant, '');
  for (const term of terms) addSigned(term.coef, term.name);
  return parts.length ? parts.join('') : '0';
}

/**
 * Solve A x = b, including rectangular, underdetermined and inconsistent systems.
 * @returns {{status: 'unique'|'infinite'|'inconsistent', consistent: boolean,
 *   solution: Matrix|null, particular: Matrix|null, nullspace: Matrix[],
 *   rank: number, augmentedRank: number, pivots: number[], freeColumns: number[],
 *   parametric?: object, steps: object[]}}
 */
export function solveLinear(a, b, opts = {}) {
  const A = asMatrix(a, 'matrix A');
  if (b === undefined || b === null) throw err("Solving Ax=b requires 'b' (a column vector or matrix)", 'missing_argument');
  let B;
  if (b instanceof Matrix) B = b;
  else if (Array.isArray(b)) {
    if (b.length > 0 && !Array.isArray(b[0]) && b.length === A.rows) {
      B = new Matrix(b.map(v => [toScalar(v)]), { _fromGrid: true });
    } else {
      B = parseMatrix(b);
    }
  } else {
    B = parseMatrix(b);
  }
  if (B.rows === 1 && B.cols === A.rows && A.rows !== 1) B = transpose(B);
  if (A.rows !== B.rows) {
    throw err(`Incompatible dimensions: A is ${A.rows}×${A.cols}, b has ${B.rows} rows`, 'dimension_error');
  }
  const m = A.cols;
  const nrhs = B.cols;
  const aug = augment(A, B);
  const exact = allExact(aug);
  const { matrix: R, pivots } = rrefWithSteps(aug, opts);
  const tol = exact ? 0 : (opts.tolerance ?? 1e-10) * Math.max(1, maxAbsMagnitude(aug));
  const pivotsA = pivots.filter(c => c <= m);
  const pivotsRhs = pivots.filter(c => c > m);
  const zero = exact ? RAT_ZERO : new Approx(0, 0);
  const one = exact ? RAT_ONE : new Approx(1, 0);
  const rankA = pivotsA.length;

  if (pivotsRhs.length > 0) {
    return {
      status: 'inconsistent', consistent: false, solution: null, particular: null, nullspace: [],
      rank: rankA, augmentedRank: pivots.length, pivots: pivotsA, freeColumns: [],
      parametric: null,
      steps: [{
        rule: 'Gaussian elimination',
        detail: 'The augmented matrix contains a contradiction 0 = c with c ≠ 0, so the system has no solution.',
        latex: '',
      }],
    };
  }

  const freeCols = [];
  for (let c = 1; c <= m; c++) if (!pivotsA.includes(c)) freeCols.push(c);
  const particularData = Array.from({ length: m }, () => Array.from({ length: nrhs }, () => zero));
  for (let pr = 0; pr < pivotsA.length; pr++) {
    const pc = pivotsA[pr];
    for (let rhs = 0; rhs < nrhs; rhs++) {
      particularData[pc - 1][rhs] = R.data[pr][m + rhs];
    }
  }
  const particular = new Matrix(particularData, { _fromGrid: true });
  const basis = nullspaceFromRref(R, pivotsA, m, exact).vectors;

  if (freeCols.length === 0) {
    return {
      status: 'unique', consistent: true, solution: particular, particular, nullspace: [],
      rank: rankA, augmentedRank: pivots.length, pivots: pivotsA, freeColumns: [], parametric: null,
      steps: [{
        rule: 'Gaussian elimination',
        detail: 'Row-reduce the augmented matrix [A | b]; solution is the last column.',
        latex: particular.toLatex(),
      }],
    };
  }

  const names = m <= 4 ? ['x', 'y', 'z', 'w'].slice(0, m) : Array.from({ length: m }, (_, i) => `x_${i + 1}`);
  const paramNames = freeCols.map((_, i) => `t_${i + 1}`);
  let latexLines = [];
  let textLines = [];
  if (nrhs === 1) {
    for (let i = 0; i < m; i++) {
      const terms = [];
      basis.forEach((vec, basisIndex) => {
        terms.push({ coef: vec.data[i][0], name: paramNames[basisIndex] });
      });
      const constVal = particular.data[i][0];
      const textExpr = formatLinearCombination(constVal, terms, { latex: false });
      const latexExpr = formatLinearCombination(constVal, terms, { latex: true });
      textLines.push(`${names[i]} = ${textExpr}`);
      latexLines.push(`${names[i]} = ${latexExpr}`);
    }
  }
  const parametric = {
    variables: names,
    parameters: paramNames,
    freeColumns: freeCols,
    particular: particular.toArray(),
    basis: basis.map(v => v.toArray()),
    text: textLines.join(', '),
    latex: latexLines.join(', \\quad '),
  };
  return {
    status: 'infinite', consistent: true, solution: particular, particular, nullspace: basis,
    rank: rankA, augmentedRank: pivots.length, pivots: pivotsA, freeColumns: freeCols, parametric,
    steps: [{
      rule: 'Gaussian elimination',
      detail: 'Row-reduce the augmented matrix [A | b]; express pivot variables in terms of the free variables.',
      latex: parametric.latex,
    }],
  };
}

export function solve(a, b, opts = {}) {
  const res = solveLinear(a, b, opts);
  if (res.status === 'inconsistent') throw err('Linear system has no solution', 'inconsistent_system');
  if (res.status === 'infinite') throw err('Linear system has infinitely many solutions; use solveLinear for the parametric form', 'infinite_solutions');
  return res.solution;
}

// ---------------------------------------------------------------------------
// Polynomials (exact arithmetic)
// ---------------------------------------------------------------------------

function polyTrim(p) {
  let i = 0;
  while (i < p.length - 1 && scalarIsZero(p[i])) i++;
  return p.slice(i);
}

function polyIsZero(p) {
  const t = polyTrim(p);
  return t.length === 1 && scalarIsZero(t[0]);
}

function polyDegree(p) {
  return polyTrim(p).length - 1;
}

function polyEval(p, x) {
  let acc = scalarSub(p[0], p[0]);
  for (const c of p) acc = scalarAdd(scalarMul(acc, x), c);
  return acc;
}

function polyEvalComplex(p, z) {
  let acc = { re: 0, im: 0 };
  for (const c of p) acc = cadd(cmul(acc, z), c);
  return acc;
}

function polyDerivative(p) {
  const f = polyTrim(p);
  const n = f.length - 1;
  const zero = scalarSub(f[0], f[0]);
  if (n <= 0) return [zero];
  const out = [];
  for (let i = 0; i < n; i++) {
    out.push(scalarMul(f[i], new Rational(BigInt(n - i), 1n)));
  }
  return polyTrim(out);
}

function polyDivMod(a, b) {
  let rem = polyTrim(a.slice());
  const dv = polyTrim(b.slice());
  if (polyIsZero(dv)) throw err('Polynomial division by zero', 'division_by_zero');
  const zero = scalarSub(dv[0], dv[0]);
  const one = scalarDiv(dv[0], dv[0]);
  if (polyIsZero(rem) || rem.length < dv.length) {
    return { quotient: [zero], remainder: polyTrim(rem) };
  }
  const qAsc = new Array(rem.length - dv.length + 1).fill(zero);
  const leadInv = scalarDiv(one, dv[0]);
  while (!polyIsZero(rem) && rem.length >= dv.length) {
    const degDiff = rem.length - dv.length;
    const factor = scalarMul(rem[0], leadInv);
    qAsc[degDiff] = factor;
    for (let i = 0; i < dv.length; i++) {
      rem[i] = scalarSub(rem[i], scalarMul(factor, dv[i]));
    }
    rem = polyTrim(rem);
  }
  const qDesc = qAsc.slice().reverse();
  return { quotient: polyTrim(qDesc), remainder: polyTrim(rem) };
}

function polyMonic(p) {
  const f = polyTrim(p);
  if (polyIsZero(f)) return f;
  const lead = f[0];
  if (scalarIsOne(lead)) return f;
  const inv = scalarDiv(scalarDiv(lead, lead), lead);
  return f.map(c => scalarMul(c, inv));
}

function polyGcd(a, b) {
  let x = polyTrim(a.slice());
  let y = polyTrim(b.slice());
  while (!polyIsZero(y)) {
    const r = polyDivMod(x, y).remainder;
    x = y;
    y = r;
  }
  return polyMonic(x);
}

function toRealRationalPoly(coeffs) {
  const out = [];
  for (const c of coeffs) {
    if (c instanceof Rational) out.push(c);
    else if (c instanceof ComplexRational && c.im.isZero) out.push(c.re);
    else return null;
  }
  return out;
}

function squareFreeFactors(coeffs) {
  const f = polyMonic(coeffs);
  if (polyDegree(f) <= 0) return [];
  const fp = polyDerivative(f);
  let c = polyGcd(f, fp);
  let w = polyDivMod(f, c).quotient;
  const factors = [];
  let i = 1;
  const maxI = polyDegree(f) + 1;
  while (!polyIsZero(w) && polyDegree(w) > 0 && i <= maxI) {
    const y = polyGcd(w, c);
    const z = polyDivMod(w, y).quotient;
    if (polyDegree(z) > 0) factors.push({ poly: polyMonic(z), multiplicity: i });
    w = y;
    c = polyDivMod(c, y).quotient;
    i++;
  }
  return factors;
}

function bigDivisorList(n) {
  // n > 0n, bounded so enumeration stays fast
  if (n <= 0n) return [];
  if (n > 1000000000n) return null;
  const divisors = [];
  const limit = bigSqrtFloor(n);
  for (let d = 1n; d <= limit; d++) {
    if (n % d === 0n) {
      divisors.push(d);
      if (d * d !== n) divisors.push(n / d);
    }
  }
  return divisors;
}

function integerPrimitivePolynomial(poly) {
  // poly: Rational coefficients leading-first with non-zero leading term
  let lcm = 1n;
  for (const c of poly) lcm = bigLcm(lcm, c.d);
  const ints = poly.map(c => c.n * (lcm / c.d));
  if (ints[0] < 0n) for (let i = 0; i < ints.length; i++) ints[i] = -ints[i];
  let g = 0n;
  for (const v of ints) g = bigGcd(g, v);
  if (g > 1n) for (let i = 0; i < ints.length; i++) ints[i] /= g;
  return ints;
}

function rationalRootOf(poly) {
  // poly: Rational coeffs leading-first, square-free, degree >= 1, non-zero constant
  const ints = integerPrimitivePolynomial(poly);
  const lead = ints[0];
  const constant = ints[ints.length - 1];
  if (constant === 0n) return null;
  const pDivs = bigDivisorList(bigAbs(constant));
  const qDivs = bigDivisorList(bigAbs(lead));
  if (pDivs === null || qDivs === null) return null;
  pDivs.sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
  qDivs.sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
  const seen = new Set();
  for (const p of pDivs) {
    for (const q of qDivs) {
      const g = bigGcd(p, q);
      const num = p / g;
      const den = q / g;
      for (const sign of [1n, -1n]) {
        const key = `${sign * num}/${den}`;
        if (seen.has(key)) continue;
        seen.add(key);
        const candidate = new Rational(sign * num, den);
        if (scalarIsZero(polyEval(poly, candidate))) return candidate;
      }
    }
  }
  return null;
}

function addExactRoot(list, value, multiplicity) {
  if (value instanceof ComplexRational && value.im.isZero) value = value.re;
  const existing = list.find(item => scalarEqualsExact(item.value, value));
  if (existing) existing.multiplicity += multiplicity;
  else list.push({ value, multiplicity, exact: true });
}

function addApproxRoot(list, value, multiplicity) {
  const clean = cleanComplexNumber(approxPair(value), 0);
  let re = clean.re;
  let im = clean.im;
  const scale = Math.max(1, Math.hypot(re, im));
  if (Math.abs(im) < 1e-12 * scale) im = 0;
  if (Math.abs(re) < 1e-14 * scale) re = 0;
  const approx = new Approx(re, im);
  const tol = 1e-6 * scale;
  for (const item of list) {
    const p = approxPair(item.value);
    if (Math.hypot(p.re - re, p.im - im) <= tol) {
      // Keep the average for stability and sum the multiplicities.
      const count = item._count ?? 1;
      const avgRe = (p.re * count + re) / (count + 1);
      const avgIm = (p.im * count + im) / (count + 1);
      item.value = new Approx(avgRe, avgIm);
      item._count = count + 1;
      item.multiplicity += multiplicity;
      return;
    }
  }
  list.push({ value: approx, multiplicity, exact: false, _count: 1 });
}

function solveQuadraticExact(poly, mult, exactRoots, approxRoots) {
  const a = poly[0];
  const b = poly[1];
  const c = poly[2];
  const four = new Rational(4n, 1n);
  const disc = scalarSub(scalarMul(b, b), scalarMul(scalarMul(four, a), c));
  const s = sqrtScalarExact(disc);
  const twoA = scalarMul(RAT_TWO, a);
  if (s !== null) {
    if (scalarIsZero(s)) {
      addExactRoot(exactRoots, scalarDiv(scalarNeg(b), twoA), mult * 2);
    } else {
      addExactRoot(exactRoots, scalarDiv(scalarAdd(scalarNeg(b), s), twoA), mult);
      addExactRoot(exactRoots, scalarDiv(scalarSub(scalarNeg(b), s), twoA), mult);
    }
  } else {
    const sq = csqrt(approxPair(disc));
    const negB = approxPair(scalarNeg(b));
    const den = approxPair(twoA);
    addApproxRoot(approxRoots, new Approx(...Object.values(cdiv(cadd(negB, sq), den))), mult);
    addApproxRoot(approxRoots, new Approx(...Object.values(cdiv(csub(negB, sq), den))), mult);
  }
}

function durandKerner(coeffsComplex) {
  // coeffsComplex: leading-first complex doubles; returns array of complex roots.
  const n = coeffsComplex.length - 1;
  if (n <= 0) return [];
  if (n === 1) return [cdiv(cneg(coeffsComplex[1]), coeffsComplex[0])];
  const lead = coeffsComplex[0];
  const monic = coeffsComplex.map(c => cdiv(c, lead));
  let maxCoeff = 0;
  for (let i = 1; i < monic.length; i++) maxCoeff = Math.max(maxCoeff, cabs(monic[i]));
  const radius = Math.max(1, Math.pow(Math.max(1, maxCoeff), 1 / n));
  const roots = [];
  for (let k = 0; k < n; k++) {
    const angle = 2 * Math.PI * k / n + 0.4;
    roots.push({ re: radius * Math.cos(angle), im: radius * Math.sin(angle) });
  }
  const deriv = [];
  for (let i = 0; i < n; i++) deriv.push(cmul(monic[i], { re: n - i, im: 0 }));
  for (let iter = 0; iter < 800; iter++) {
    let maxDelta = 0;
    const next = new Array(n);
    for (let i = 0; i < n; i++) {
      const p = polyEvalComplex(monic, roots[i]);
      let denom = { re: 1, im: 0 };
      for (let j = 0; j < n; j++) {
        if (j === i) continue;
        denom = cmul(denom, csub(roots[i], roots[j]));
      }
      if (cabs(denom) < 1e-300) { next[i] = roots[i]; continue; }
      const delta = cdiv(p, denom);
      next[i] = csub(roots[i], delta);
      maxDelta = Math.max(maxDelta, cabs(delta));
    }
    for (let i = 0; i < n; i++) roots[i] = next[i];
    if (maxDelta < 1e-14) break;
  }
  // Newton polish
  for (let i = 0; i < n; i++) {
    let z = roots[i];
    for (let it = 0; it < 5; it++) {
      const p = polyEvalComplex(monic, z);
      const dp = polyEvalComplex(deriv, z);
      if (cabs(dp) < 1e-300) break;
      z = csub(z, cdiv(p, dp));
    }
    roots[i] = z;
  }
  return roots;
}

function solveSquareFreeFactor(polyIn, mult, exactRoots, approxRoots) {
  let poly = polyTrim(polyIn);
  let degree = poly.length - 1;
  if (degree <= 0) return;

  const realPoly = toRealRationalPoly(poly);
  if (realPoly) {
    // Factor out a zero root (the factor is square-free, so at most one).
    if (scalarIsZero(realPoly[realPoly.length - 1])) {
      addExactRoot(exactRoots, RAT_ZERO, mult);
      realPoly.pop();
      poly = realPoly;
      degree = poly.length - 1;
      if (degree <= 0) return;
    }
    // Extract all rational roots.
    let guard = 0;
    while (polyDegree(poly) >= 1 && guard++ < 64) {
      if (polyDegree(poly) === 1) {
        addExactRoot(exactRoots, scalarDiv(scalarNeg(poly[1]), poly[0]), mult);
        return;
      }
      const root = rationalRootOf(poly);
      if (root === null) break;
      addExactRoot(exactRoots, root, mult);
      poly = polyDivMod(poly, [RAT_ONE, scalarNeg(root)]).quotient;
    }
    degree = polyDegree(poly);
    if (degree <= 0) return;
    if (degree === 1) {
      addExactRoot(exactRoots, scalarDiv(scalarNeg(poly[1]), poly[0]), mult);
      return;
    }
    if (degree === 2) {
      solveQuadraticExact(poly, mult, exactRoots, approxRoots);
      return;
    }
    // Even polynomial: p(x) = q(x^2).
    const isEven = poly.every((c, idx) => ((poly.length - 1 - idx) % 2 === 0) || scalarIsZero(c));
    if (isEven) {
      const q = poly.filter((_, idx) => ((poly.length - 1 - idx) % 2 === 0));
      const subExact = [];
      const subApprox = [];
      solveSquareFreeFactor(q, mult, subExact, subApprox);
      mapSquareRoots(subExact, subApprox, mult, exactRoots, approxRoots);
      return;
    }
    // Numeric fallback for the irreducible real factor.
    numericRootsOfFactor(poly, mult, approxRoots);
    return;
  }

  // Complex exact coefficients (Gaussian rationals).
  if (degree === 1) {
    addExactRoot(exactRoots, scalarDiv(scalarNeg(poly[1]), poly[0]), mult);
    return;
  }
  if (degree === 2) {
    solveQuadraticExact(poly, mult, exactRoots, approxRoots);
    return;
  }
  const isEven = poly.every((c, idx) => ((poly.length - 1 - idx) % 2 === 0) || scalarIsZero(c));
  if (isEven) {
    const q = poly.filter((_, idx) => ((poly.length - 1 - idx) % 2 === 0));
    const subExact = [];
    const subApprox = [];
    solveSquareFreeFactor(q, mult, subExact, subApprox);
    mapSquareRoots(subExact, subApprox, mult, exactRoots, approxRoots);
    return;
  }
  numericRootsOfFactor(poly, mult, approxRoots);
}

function mapSquareRoots(subExact, subApprox, mult, exactRoots, approxRoots) {
  for (const item of subExact) {
    const y = item.value;
    const m = mult * item.multiplicity;
    if (scalarIsZero(y)) {
      addExactRoot(exactRoots, RAT_ZERO, m * 2);
      continue;
    }
    const s = sqrtScalarExact(y);
    if (s !== null) {
      addExactRoot(exactRoots, s, m);
      addExactRoot(exactRoots, scalarNeg(s), m);
    } else {
      const sq = csqrt(approxPair(y));
      addApproxRoot(approxRoots, new Approx(sq.re, sq.im), m);
      addApproxRoot(approxRoots, new Approx(-sq.re, -sq.im), m);
    }
  }
  for (const item of subApprox) {
    const m = mult * item.multiplicity;
    const sq = csqrt(approxPair(item.value));
    addApproxRoot(approxRoots, new Approx(sq.re, sq.im), m);
    addApproxRoot(approxRoots, new Approx(-sq.re, -sq.im), m);
  }
}

function numericRootsOfFactor(poly, mult, approxRoots) {
  const complexPoly = poly.map(c => approxPair(c));
  const roots = durandKerner(complexPoly);
  for (const r of roots) addApproxRoot(approxRoots, new Approx(r.re, r.im), mult);
}

function quantizeSort(x) {
  if (!Number.isFinite(x) || x === 0) return x;
  return Number(x.toPrecision(10));
}

function compareEigenItems(a, b) {
  const va = approxPair(a.value);
  const vb = approxPair(b.value);
  const ar = quantizeSort(va.re);
  const br = quantizeSort(vb.re);
  if (ar !== br) return ar < br ? -1 : 1;
  const aim = quantizeSort(va.im);
  const bim = quantizeSort(vb.im);
  if (aim !== bim) return aim < bim ? -1 : 1;
  const sa = formatScalar(a.value);
  const sb = formatScalar(b.value);
  return sa < sb ? -1 : sa > sb ? 1 : 0;
}

function eigenvalueItemsFromCoefficients(coeffs) {
  const exactAll = coeffs.every(isExactScalar);
  if (!exactAll) {
    const complexPoly = coeffs.map(c => approxPair(c));
    const roots = durandKerner(complexPoly);
    const exactRoots = [];
    const approxRoots = [];
    for (const r of roots) addApproxRoot(approxRoots, new Approx(r.re, r.im), 1);
    return mergeEigenRoots(exactRoots, approxRoots);
  }
  const { exactRoots, approxRoots } = factorPolynomialExact(coeffs);
  return mergeEigenRoots(exactRoots, approxRoots);
}

function mergeEigenRoots(exactRoots, approxRoots) {
  const items = [];
  for (const item of exactRoots) {
    items.push({ value: item.value, multiplicity: item.multiplicity, exact: true });
  }
  for (const item of approxRoots) {
    const v = item.value;
    const clean = cleanComplexNumber({ re: v.re, im: v.im }, 0);
    items.push({ value: new Approx(clean.re, clean.im), multiplicity: item.multiplicity, exact: false });
  }
  items.sort(compareEigenItems);
  return items;
}

function factorPolynomialExact(coeffs) {
  const exactRoots = [];
  const approxRoots = [];
  for (const { poly, multiplicity } of squareFreeFactors(coeffs)) {
    solveSquareFreeFactor(poly, multiplicity, exactRoots, approxRoots);
  }
  // Clean up helper counters before returning.
  for (const item of approxRoots) delete item._count;
  return { exactRoots, approxRoots };
}

function polyToLatex(coeffs, varLatex = '\\lambda') {
  const n = coeffs.length - 1;
  const parts = [];
  for (let i = 0; i < coeffs.length; i++) {
    const c = coeffs[i];
    if (scalarIsZero(c)) continue;
    const degree = n - i;
    const real = scalarIsReal(c);
    const negative = real && scalarSign(c) < 0;
    const mag = negative ? scalarNeg(c) : c;
    const isOne = scalarIsOne(mag);
    let coeffText = scalarToLatex(mag);
    let varPart = '';
    if (degree > 0) {
      varPart = degree === 1 ? varLatex : `${varLatex}^{${degree}}`;
    }
    let term;
    if (isOne && degree > 0) term = varPart;
    else if (degree === 0) term = coeffText;
    else {
      const needsParens = !real || coeffText.includes('+') || coeffText.includes(' - ');
      term = (needsParens ? `\\left(${coeffText}\\right)` : coeffText) + varPart;
    }
    if (parts.length === 0) parts.push((negative ? '-' : '') + term);
    else parts.push(negative ? ` - ${term}` : ` + ${term}`);
  }
  return parts.length ? parts.join('') : '0';
}

function polyToText(coeffs, varName = 'λ') {
  const n = coeffs.length - 1;
  const parts = [];
  for (let i = 0; i < coeffs.length; i++) {
    const c = coeffs[i];
    if (scalarIsZero(c)) continue;
    const degree = n - i;
    const real = scalarIsReal(c);
    const negative = real && scalarSign(c) < 0;
    const mag = negative ? scalarNeg(c) : c;
    const isOne = scalarIsOne(mag);
    const coeffText = formatScalar(mag);
    const varPart = degree === 0 ? '' : degree === 1 ? varName : `${varName}^${degree}`;
    let term;
    if (isOne && degree > 0) term = varPart;
    else if (degree === 0) term = coeffText;
    else {
      const needsParens = !real || coeffText.includes('/') || coeffText.includes('+') || coeffText.includes(' - ') || coeffText.includes('e');
      term = (needsParens ? `(${coeffText})` : coeffText) + varPart;
    }
    if (parts.length === 0) parts.push((negative ? '-' : '') + term);
    else parts.push(negative ? ` - ${term}` : ` + ${term}`);
  }
  return parts.length ? parts.join('') : '0';
}

function matMulComplex(A, B) {
  const n = A.length;
  const m = B[0].length;
  const p = B.length;
  const out = Array.from({ length: n }, () => Array.from({ length: m }, () => ({ re: 0, im: 0 })));
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < m; j++) {
      let acc = { re: 0, im: 0 };
      for (let k = 0; k < p; k++) acc = cadd(acc, cmul(A[i][k], B[k][j]));
      out[i][j] = acc;
    }
  }
  return out;
}

function identityComplex(n) {
  return Array.from({ length: n }, (_, i) => Array.from({ length: n }, (_, j) => ({ re: i === j ? 1 : 0, im: 0 })));
}

/**
 * Characteristic polynomial det(λI − A), monic with coefficients in descending order.
 * @returns {{coefficients: Array, degree: number, variable: string,
 *   latex: string, text: string, monic: boolean}}
 */
export function charpoly(a) {
  const A = asMatrix(a);
  if (A.rows !== A.cols) throw err('Characteristic polynomial requires a square matrix', 'not_square');
  const n = A.rows;
  let coeffs;
  if (allExact(A)) {
    let B = identity(n);
    coeffs = [RAT_ONE];
    for (let k = 1; k <= n; k++) {
      const AB = multiply(A, B);
      const ck = scalarDiv(scalarNeg(trace(AB)), new Rational(BigInt(k), 1n));
      coeffs.push(ck);
      B = add(AB, scale(identity(n), ck));
    }
  } else {
    const M = approxComplexMatrix(A);
    let B = identityComplex(n);
    const cCoeffs = [{ re: 1, im: 0 }];
    for (let k = 1; k <= n; k++) {
      const AB = matMulComplex(M, B);
      let tr = { re: 0, im: 0 };
      for (let i = 0; i < n; i++) tr = cadd(tr, AB[i][i]);
      const ck = cdiv({ re: -tr.re, im: -tr.im }, { re: k, im: 0 });
      cCoeffs.push(ck);
      B = AB.map((row, i) => row.map((v, j) => (i === j ? cadd(v, ck) : v)));
    }
    coeffs = cCoeffs.map(c => new Approx(c.re, c.im));
  }
  return {
    coefficients: coeffs,
    degree: n,
    variable: 'λ',
    latex: polyToLatex(coeffs),
    text: polyToText(coeffs),
    monic: scalarIsOne(coeffs[0]),
  };
}

/** Eigenvalues with algebraic multiplicity. Exact roots stay rational or Gaussian rational. */
export function eigenvalues(a) {
  const A = asMatrix(a);
  if (A.rows !== A.cols) throw err('Eigenvalues require a square matrix', 'not_square');
  const cp = charpoly(A);
  return eigenvalueItemsFromCoefficients(cp.coefficients);
}

function nullspaceComplexNumeric(M, tolerance = 1e-7) {
  const rows = M.length;
  const cols = M[0].length;
  let maxAbs = 0;
  for (const row of M) for (const v of row) maxAbs = Math.max(maxAbs, cabs(v));
  const tol = tolerance * Math.max(1, maxAbs);
  const A = M.map(row => row.map(v => ({ re: v.re, im: v.im })));
  const pivots = [];
  let row = 0;
  for (let col = 0; col < cols && row < rows; col++) {
    let pivotRow = -1;
    let best = tol;
    for (let r = row; r < rows; r++) {
      const m = cabs(A[r][col]);
      if (m > best) { best = m; pivotRow = r; }
    }
    if (pivotRow === -1) continue;
    if (pivotRow !== row) { const tmp = A[row]; A[row] = A[pivotRow]; A[pivotRow] = tmp; }
    const pivot = A[row][col];
    const invPivot = cdiv({ re: 1, im: 0 }, pivot);
    for (let j = 0; j < cols; j++) A[row][j] = cleanComplexNumber(cmul(A[row][j], invPivot), tol);
    for (let r = 0; r < rows; r++) {
      if (r === row) continue;
      const factor = A[r][col];
      if (cabs(factor) <= tol) { A[r][col] = { re: 0, im: 0 }; continue; }
      for (let j = 0; j < cols; j++) A[r][j] = cleanComplexNumber(csub(A[r][j], cmul(factor, A[row][j])), tol);
      A[r][col] = { re: 0, im: 0 };
    }
    pivots.push(col + 1);
    row++;
  }
  const pivotSet = new Set(pivots);
  const free = [];
  for (let c = 1; c <= cols; c++) if (!pivotSet.has(c)) free.push(c);
  const basis = [];
  for (const f of free) {
    const vec = Array.from({ length: cols }, () => ({ re: 0, im: 0 }));
    vec[f - 1] = { re: 1, im: 0 };
    for (let pr = 0; pr < pivots.length; pr++) {
      const pc = pivots[pr];
      vec[pc - 1] = cleanComplexNumber(cneg(A[pr][f - 1]), tol);
    }
    basis.push(vec);
  }
  return basis;
}

/**
 * Eigenvectors for each distinct eigenvalue (grouped with algebraic multiplicity).
 * @returns {Array<{eigenvalue: Scalar, multiplicity: number, vectors: Matrix[], exact: boolean}>}
 */
export function eigenvectors(a, opts = {}) {
  const A = asMatrix(a);
  if (A.rows !== A.cols) throw err('Eigenvectors require a square matrix', 'not_square');
  const n = A.rows;
  const items = eigenvalues(A);
  const matrixExact = allExact(A);
  const results = [];
  for (const item of items) {
    const lambda = item.value;
    const useExact = matrixExact && item.exact;
    let vectors;
    if (useExact) {
      const M = new Matrix(A.data.map((row, i) => row.map((v, j) => (i === j ? scalarSub(v, lambda) : v))), { _fromGrid: true });
      const { matrix: R, pivots } = rrefWithSteps(M);
      vectors = nullspaceFromRref(R, pivots, n, true).vectors;
    } else {
      const cA = approxComplexMatrix(A);
      const lc = approxPair(lambda);
      const Mc = cA.map((row, i) => row.map((v, j) => (i === j ? csub(v, lc) : v)));
      let basis = nullspaceComplexNumeric(Mc, opts.nullspaceTolerance ?? 1e-7);
      if (basis.length === 0) basis = nullspaceComplexNumeric(Mc, opts.nullspaceTolerance ?? 1e-5);
      vectors = basis.map(vec => new Matrix(vec.map(c => [new Approx(c.re, c.im)]), { _fromGrid: true }));
    }
    results.push({ eigenvalue: lambda, multiplicity: item.multiplicity, vectors, exact: useExact });
  }
  return results;
}

// ---------------------------------------------------------------------------
// Vector operations
// ---------------------------------------------------------------------------

function asVector(value, name = 'vector') {
  try {
    if (value === undefined || value === null) throw err(`Missing ${name} input`, 'missing_argument');
    if (value instanceof Matrix) return matrixToVector(value);
    if (Array.isArray(value)) return parseVector(value);
    if (typeof value === 'string') return parseVector(value);
    throw err(`Could not parse ${name}`, 'parse_error');
  } catch (e) {
    if (e instanceof MatrixError) {
      if (e.code === 'missing_argument') throw e;
      throw err(`Could not parse ${name}: ${e.message}`, e.code || 'parse_error');
    }
    throw e;
  }
}

function requireSameLength(a, b) {
  if (a.length !== b.length) {
    throw err(`Vector dimensions do not match: ${a.length} and ${b.length}`, 'dimension_error');
  }
}

export function dot(a, b) {
  const u = asVector(a, 'first vector');
  const v = asVector(b, 'second vector');
  requireSameLength(u, v);
  if (u.length === 0) throw err('Empty vector', 'parse_error');
  let acc = scalarSub(u[0], u[0]);
  for (let i = 0; i < u.length; i++) acc = scalarAdd(acc, scalarMul(u[i], v[i]));
  return acc;
}

export function cross(a, b) {
  const u = asVector(a, 'first vector');
  const v = asVector(b, 'second vector');
  requireSameLength(u, v);
  if (u.length !== 3) throw err(`Cross product requires 3-dimensional vectors, got ${u.length}`, 'dimension_error');
  return [
    scalarSub(scalarMul(u[1], v[2]), scalarMul(u[2], v[1])),
    scalarSub(scalarMul(u[2], v[0]), scalarMul(u[0], v[2])),
    scalarSub(scalarMul(u[0], v[1]), scalarMul(u[1], v[0])),
  ];
}

export function normSquared(v) {
  const u = asVector(v, 'vector');
  let acc = scalarSub(u[0], u[0]);
  for (const x of u) acc = scalarAdd(acc, scalarAbs2(x));
  return acc;
}

export function norm(v) {
  return scalarSqrt(normSquared(v));
}

export { norm as magnitude };

export function unitVector(v) {
  const u = asVector(v, 'vector');
  const n = norm(u);
  if (scalarIsZero(n)) throw err('Cannot normalize the zero vector', 'domain_error');
  return u.map(x => scalarDiv(x, n));
}

export { unitVector as normalizeVector };

export function vectorAdd(a, b) {
  const u = asVector(a, 'first vector');
  const v = asVector(b, 'second vector');
  requireSameLength(u, v);
  return u.map((x, i) => scalarAdd(x, v[i]));
}

export function vectorSubtract(a, b) {
  const u = asVector(a, 'first vector');
  const v = asVector(b, 'second vector');
  requireSameLength(u, v);
  return u.map((x, i) => scalarSub(x, v[i]));
}

export function vectorScale(v, k) {
  const u = asVector(v, 'vector');
  const s = ensureScalar(k);
  return u.map(x => scalarMul(x, s));
}

export function vectorNegate(v) {
  return asVector(v, 'vector').map(x => scalarNeg(x));
}

export function distance(a, b) {
  return norm(vectorSubtract(a, b));
}

export function angle(a, b, opts = {}) {
  const u = asVector(a, 'first vector');
  const v = asVector(b, 'second vector');
  requireSameLength(u, v);
  const unit = opts.unit || opts.angleUnit || opts.angle_unit || 'rad';
  if (!['rad', 'deg', 'grad'].includes(unit)) throw err(`Unknown angle unit "${unit}"`, 'invalid_argument');
  const nu = norm(u);
  const nv = norm(v);
  if (scalarIsZero(nu) || scalarIsZero(nv)) throw err('Angle is undefined for the zero vector', 'domain_error');
  const d = dot(u, v);
  if (scalarIsZero(d)) {
    if (unit === 'deg') return new Rational(90n, 1n);
    if (unit === 'grad') return new Rational(100n, 1n);
    return new Approx(Math.PI / 2, 0);
  }
  // Exact rational cosine when both norms and dot are exact.
  if (isExactScalar(d) && isExactScalar(nu) && isExactScalar(nv)) {
    const cosVal = scalarDiv(d, scalarMul(nu, nv));
    if (cosVal instanceof Rational) {
      if (cosVal.eq(RAT_ONE)) return RAT_ZERO;
      if (cosVal.eq(new Rational(-1n, 1n))) {
        if (unit === 'deg') return new Rational(180n, 1n);
        if (unit === 'grad') return new Rational(200n, 1n);
        return new Approx(Math.PI, 0);
      }
      if (cosVal.eq(new Rational(1n, 2n))) {
        if (unit === 'deg') return new Rational(60n, 1n);
        if (unit === 'grad') return new Rational(200n, 3n);
        return new Approx(Math.PI / 3, 0);
      }
      if (cosVal.eq(new Rational(-1n, 2n))) {
        if (unit === 'deg') return new Rational(120n, 1n);
        if (unit === 'grad') return new Rational(400n, 3n);
        return new Approx(2 * Math.PI / 3, 0);
      }
    }
  }
  const dn = approxPair(d);
  const un = approxPair(nu);
  const vn = approxPair(nv);
  const denom = cmul(un, vn);
  const ratio = cdiv(dn, denom);
  let c = ratio.re;
  if (Math.abs(c) > 1 && Math.abs(c) - 1 < 1e-12) c = Math.sign(c);
  c = Math.max(-1, Math.min(1, c));
  const rad = Math.acos(c);
  if (unit === 'deg') {
    const deg = rad * 180 / Math.PI;
    const rounded = Math.round(deg);
    return Math.abs(deg - rounded) < 1e-10 ? new Rational(BigInt(rounded), 1n) : new Approx(deg, 0);
  }
  if (unit === 'grad') {
    const grad = rad * 200 / Math.PI;
    const rounded = Math.round(grad);
    return Math.abs(grad - rounded) < 1e-10 ? new Rational(BigInt(rounded), 1n) : new Approx(grad, 0);
  }
  return Math.abs(rad) < 1e-14 ? RAT_ZERO : new Approx(rad, 0);
}

export function projection(a, b) {
  const u = asVector(a, 'first vector');
  const v = asVector(b, 'second vector');
  requireSameLength(u, v);
  const denom = normSquared(v);
  if (scalarIsZero(denom)) throw err('Cannot project onto the zero vector', 'domain_error');
  const factor = scalarDiv(dot(u, v), denom);
  return v.map(x => scalarMul(x, factor));
}

export function rejection(a, b) {
  const u = asVector(a, 'first vector');
  const p = projection(a, b);
  return u.map((x, i) => scalarSub(x, p[i]));
}

export function areOrthogonal(a, b, tolerance = 1e-9) {
  const u = asVector(a, 'first vector');
  const v = asVector(b, 'second vector');
  requireSameLength(u, v);
  const d = dot(u, v);
  if (isExactScalar(d)) return scalarIsZero(d);
  return scalarMagnitude(d) <= tolerance * Math.max(1, scalarMagnitude(norm(u)) * scalarMagnitude(norm(v)));
}

export function areParallel(a, b, tolerance = 1e-9) {
  const u = asVector(a, 'first vector');
  const v = asVector(b, 'second vector');
  requireSameLength(u, v);
  let i0 = -1;
  for (let i = 0; i < u.length; i++) {
    if (!scalarIsZero(u[i])) { i0 = i; break; }
  }
  if (i0 === -1) return true;
  for (let i = 0; i < u.length; i++) {
    for (let j = i + 1; j < u.length; j++) {
      const lhs = scalarSub(scalarMul(u[i], v[j]), scalarMul(u[j], v[i]));
      if (isExactScalar(lhs)) {
        if (!scalarIsZero(lhs)) return false;
      } else {
        const scale = Math.max(1, scalarMagnitude(u[i]) * scalarMagnitude(v[j]), scalarMagnitude(u[j]) * scalarMagnitude(v[i]));
        if (scalarMagnitude(lhs) > tolerance * scale) return false;
      }
    }
  }
  return true;
}

export function scalarTriple(a, b, c) {
  return dot(a, cross(b, c));
}

export function vectorToText(v, opts = {}) {
  const u = asVector(v, 'vector');
  return `(${u.map(x => formatScalar(x, opts)).join(', ')})`;
}

// ---------------------------------------------------------------------------
// Editor AST bridge
// ---------------------------------------------------------------------------

function astChar(value, role) {
  return { type: 'char', value, role: role || 'symbol' };
}

function astRoleForChar(ch) {
  if (/[0-9]/.test(ch)) return 'number';
  if (ch === '.') return 'number';
  if (ch === ' ') return 'space';
  if ('+-*/^=<>'.includes(ch)) return 'operator';
  if ('([{'.includes(ch)) return 'open';
  if (')]}'.includes(ch)) return 'close';
  if (',;:'.includes(ch)) return 'punctuation';
  if (/[A-Za-z\u0370-\u03ff]/.test(ch)) return 'variable';
  return 'symbol';
}

function textToAstChars(text, role = null) {
  return [...String(text)].map(ch => astChar(ch, role || astRoleForChar(ch)));
}

function rationalToAstNodes(q) {
  if (q.d === 1n) {
    const digits = bigAbs(q.n).toString();
    const out = [];
    if (q.n < 0n) out.push(astChar('-', 'operator'));
    for (const ch of digits) out.push(astChar(ch, 'number'));
    return out;
  }
  const out = [];
  if (q.n < 0n) out.push(astChar('-', 'operator'));
  out.push({
    type: 'template',
    template: 'frac',
    slots: [rationalToAstNodes(new Rational(bigAbs(q.n), 1n)), rationalToAstNodes(new Rational(q.d, 1n))],
    props: { variant: 'bar' },
  });
  return out;
}

function scalarToAstNodes(value) {
  const v = ensureScalar(value);
  if (v instanceof Rational) return rationalToAstNodes(v);
  if (v instanceof ComplexRational) {
    const out = [];
    const reZero = v.re.isZero;
    const imZero = v.im.isZero;
    if (imZero) return rationalToAstNodes(v.re);
    if (!reZero) out.push(...rationalToAstNodes(v.re));
    if (!reZero) out.push(astChar(v.im.isNegative ? '-' : '+', 'operator'));
    else if (v.im.isNegative) out.push(astChar('-', 'operator'));
    const absIm = v.im.abs();
    if (absIm.isOne) out.push(astChar('i', 'variable'));
    else {
      out.push(...rationalToAstNodes(absIm));
      out.push(astChar('i', 'variable'));
    }
    return out;
  }
  // Approximate values become a sequence of plain characters (e.g. 1.41421356237i).
  return textToAstChars(v.toString());
}

/** Convert a matrix into an editor AST matrix node (compatible with core/ast.js). */
export function toEditorAst(matrixValue, opts = {}) {
  const A = matrixValue instanceof Matrix ? matrixValue : parseMatrix(matrixValue, opts);
  const fence = opts.fence === undefined ? 'paren' : opts.fence;
  const props = { align: opts.align || 'c', fence };
  if (opts.env) props.env = opts.env;
  return {
    type: 'matrix',
    rows: A.data.map(row => ({ cells: row.map(v => scalarToAstNodes(v)) })),
    props,
  };
}

export { toEditorAst as matrixToEditorAst };

/** Wrap a matrix result in a full editor math document. */
export function toEditorDocument(matrixValue, opts = {}) {
  return {
    version: 1,
    type: 'math',
    style: opts.style === 'inline' ? 'inline' : 'display',
    children: [toEditorAst(matrixValue, opts)],
  };
}

export function vectorToEditorAst(vectorValue, opts = {}) {
  const values = asVector(vectorValue, 'vector');
  const column = opts.column !== false;
  const rows = column ? values.map(x => [x]) : [values];
  return toEditorAst(new Matrix(rows, { _fromGrid: true }), { fence: opts.fence === undefined ? 'paren' : opts.fence, ...opts });
}

function findMatrixNode(node) {
  if (!node) return null;
  if (Array.isArray(node)) {
    for (const item of node) {
      const found = findMatrixNode(item);
      if (found) return found;
    }
    return null;
  }
  if (typeof node !== 'object') return null;
  if (node.type === 'matrix' && Array.isArray(node.rows)) return node;
  if (node.rows && Array.isArray(node.rows) && node.rows.every(r => r && Array.isArray(r.cells))) return node;
  if (Array.isArray(node.children)) {
    const found = findMatrixNode(node.children);
    if (found) return found;
  }
  if (Array.isArray(node.slots)) {
    for (const slot of node.slots) {
      const found = findMatrixNode(slot);
      if (found) return found;
    }
  }
  return null;
}

function astNodeToExpr(node) {
  if (node === null || node === undefined) return '';
  if (typeof node === 'string') return node;
  if (typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(astNodeToExpr).join('');
  switch (node.type) {
    case 'char': {
      const v = String(node.value ?? '');
      return v.replace(/[−–—]/g, '-').replace(/[×·⋅∗]/g, '*').replace(/÷/g, '/');
    }
    case 'text': return String(node.text ?? '');
    case 'space': return ' ';
    case 'template': {
      const slots = node.slots || [];
      const inner = idx => astNodeToExpr(slots[idx] || []);
      switch (node.template) {
        case 'frac': return `((${inner(0)})/(${inner(1)}))`;
        case 'root': {
          if (node.props && node.props.index && slots.length > 1) {
            return `((${inner(0)})^(1/(${inner(1)})))`;
          }
          return `sqrt(${inner(0)})`;
        }
        case 'scripts': {
          const base = inner(0);
          const sub = inner(1);
          const sup = inner(2);
          if (sub.replace(/\s+/g, '') !== '') {
            throw err('Subscripted expressions are not supported as numeric matrix entries', 'parse_error');
          }
          if (sup.replace(/\s+/g, '') === '') return base;
          return `((${base})^(${sup}))`;
        }
        case 'fence': return inner(0);
        case 'mixed': return `((${inner(0)})+((${inner(1)})/(${inner(2)})))`;
        default:
          throw err(`Unsupported template "${node.template}" in matrix entry`, 'parse_error');
      }
    }
    case 'fence': return astNodeToExpr(node.slots ? node.slots[0] : []);
    case 'row': return astNodeToExpr(node.children || []);
    default:
      throw err(`Unsupported node type "${node.type}" in matrix entry`, 'parse_error');
  }
}

/** Extract the first matrix from an editor AST/document and build a Matrix. */
export function fromEditorAst(input, opts = {}) {
  const node = findMatrixNode(input);
  if (!node) throw err('No matrix found in the equation', 'parse_error');
  const rows = node.rows || [];
  if (!rows.length) throw err('Empty matrix node', 'parse_error');
  const grid = rows.map((row, rIdx) => {
    const cells = Array.isArray(row.cells) ? row.cells : (Array.isArray(row) ? row : []);
    return cells.map((cell, cIdx) => {
      const text = astNodeToExpr(cell).trim();
      if (!text) throw err(`Empty matrix entry at row ${rIdx + 1}, column ${cIdx + 1}`, 'parse_error');
      try { return parseScalar(text, opts); }
      catch (e) {
        if (e instanceof MatrixError) throw err(`Could not evaluate matrix entry at row ${rIdx + 1}, column ${cIdx + 1}: ${e.message}`, e.code || 'parse_error');
        throw e;
      }
    });
  });
  return matrixFromGrid(grid, opts);
}

export { fromEditorAst as editorAstToMatrix };

// ---------------------------------------------------------------------------
// JSON-ready operation dispatchers
// ---------------------------------------------------------------------------

const MATRIX_OP_ALIASES = {
  det: 'determinant', determinant: 'determinant',
  inv: 'inverse', inverse: 'inverse', invert: 'inverse',
  transpose: 'transpose', t: 'transpose',
  rank: 'rank', rref: 'rref', rowreduce: 'rref', reduced_row_echelon: 'rref',
  eigenvalues: 'eigenvalues', eigen: 'eigenvalues', eigvals: 'eigenvalues',
  eigenvectors: 'eigenvectors', eigvecs: 'eigenvectors',
  multiply: 'multiply', mul: 'multiply', product: 'multiply', matmul: 'multiply',
  add: 'add', plus: 'add', subtract: 'subtract', sub: 'subtract', minus: 'subtract',
  trace: 'trace', tr: 'trace',
  adjugate: 'adjugate', adj: 'adjugate', adjoint: 'adjugate',
  solve: 'solve', linsolve: 'solve',
  nullspace: 'nullspace', null: 'nullspace', kernel: 'nullspace',
  charpoly: 'charpoly', characteristic_polynomial: 'charpoly',
  power: 'power', pow: 'power',
  scale: 'scale', scalar: 'scale', scalar_multiply: 'scale',
  cofactor: 'cofactor', cofactor_matrix: 'cofactor',
};

function firstPresent(args, keys) {
  for (const key of keys) {
    if (Object.prototype.hasOwnProperty.call(args, key)) {
      const v = args[key];
      if (v !== undefined && v !== null && !(typeof v === 'string' && v.trim() === '')) return v;
    }
  }
  return undefined;
}

function jsonMatrix(M, opts = {}) {
  return M.toArray(opts);
}

function scalarJsonLatex(v, opts = {}) {
  return scalarToLatex(v, opts);
}

function stepDeterminant(A, value) {
  return [{ rule: 'Determinant', detail: `Evaluate det(A) for a ${A.rows}×${A.cols} matrix.`, latex: scalarToLatex(value) }];
}

/**
 * JSON-ready matrix operation dispatcher matching equation_editor/matrix_ops.py.
 * Returns plain objects (arrays of strings for matrices) and throws MatrixError on failure.
 */
export function matrixOperations(args = {}) {
  const opRaw = String(firstPresent(args, ['operation', 'op', 'action']) ?? 'determinant').trim().toLowerCase();
  const op = MATRIX_OP_ALIASES[opRaw] || opRaw;
  const matrixRaw = firstPresent(args, ['matrix', 'a', 'A', 'input', 'latex', 'm']);
  if (matrixRaw === undefined) {
    throw err("Missing matrix input. Pass 'matrix' as LaTeX or JSON rows.", 'missing_argument');
  }
  const parseOpts = { angleMode: args.angleMode ?? args.angle_mode ?? 'rad' };
  if (args.tolerance !== undefined) parseOpts.tolerance = args.tolerance;
  const A = parseMatrix(matrixRaw, parseOpts);
  const bRaw = firstPresent(args, ['b', 'B', 'matrix_b', 'matrixB', 'second']);
  const B = bRaw === undefined ? null : parseMatrix(bRaw, parseOpts);
  const steps = [];
  let result = null;
  let resultLatex = null;
  let scalarValue = null;
  let isScalarResult = false;
  const extra = {};

  switch (op) {
    case 'determinant': {
      if (A.rows !== A.cols) throw err(`Determinant requires a square matrix, got ${A.rows}×${A.cols}`, 'not_square');
      const value = determinant(A);
      scalarValue = value;
      isScalarResult = true;
      result = formatScalar(value);
      resultLatex = scalarToLatex(value);
      steps.push(...stepDeterminant(A, value));
      extra.determinant = result;
      break;
    }
    case 'inverse': {
      if (A.rows !== A.cols) throw err('Inverse requires a square matrix', 'not_square');
      const det = determinant(A);
      if (scalarIsZero(det)) throw err('Matrix is singular (determinant 0); inverse does not exist', 'singular_matrix');
      const inv = inverse(A);
      result = jsonMatrix(inv);
      resultLatex = inv.toLatex();
      extra.determinant = formatScalar(det);
      steps.push({ rule: 'Adjugate / Gauss-Jordan', detail: 'Compute A⁻¹ = adj(A)/det(A) (or row-reduce [A | I]).', latex: inv.toLatex() });
      break;
    }
    case 'transpose': {
      const T = transpose(A);
      result = jsonMatrix(T);
      resultLatex = T.toLatex();
      break;
    }
    case 'rank': {
      const r = rank(A, parseOpts);
      scalarValue = r;
      isScalarResult = true;
      result = String(r);
      resultLatex = String(r);
      steps.push({ rule: 'Row reduction', detail: 'Rank = number of pivots in the reduced row-echelon form.', latex: String(r) });
      break;
    }
    case 'rref': {
      const out = rrefWithSteps(A, parseOpts);
      result = jsonMatrix(out.matrix);
      resultLatex = out.matrix.toLatex();
      extra.pivots = out.pivots;
      steps.push(...out.steps);
      steps.push({ rule: 'Reduced row-echelon form', detail: `Pivot columns: [${out.pivots.join(', ')}]`, matrix: out.matrix.toLatex() });
      break;
    }
    case 'eigenvalues': {
      if (A.rows !== A.cols) throw err('Eigenvalues require a square matrix', 'not_square');
      const cp = charpoly(A);
      const items = eigenvalues(A);
      result = items.map(it => ({ value: formatScalar(it.value), latex: scalarToLatex(it.value), multiplicity: it.multiplicity }));
      scalarValue = result.map(it => it.value);
      resultLatex = items.map(it => scalarToLatex(it.value)).join(', ');
      extra.exact = items.every(it => it.exact);
      steps.push({
        rule: 'Characteristic polynomial',
        detail: `Solve det(A − λI) = 0; characteristic polynomial: ${cp.latex}`,
        latex: cp.latex,
      });
      break;
    }
    case 'eigenvectors': {
      if (A.rows !== A.cols) throw err('Eigenvectors require a square matrix', 'not_square');
      const items = eigenvectors(A, parseOpts);
      result = items.map(it => ({
        eigenvalue: formatScalar(it.eigenvalue),
        multiplicity: it.multiplicity,
        vectors: it.vectors.map(v => jsonMatrix(v)),
        vectors_latex: it.vectors.map(v => v.toLatex()),
        exact: it.exact,
      }));
      resultLatex = items.map(it => `\\lambda = ${scalarToLatex(it.eigenvalue)}`).join(', \\quad ');
      extra.exact = items.every(it => it.exact);
      break;
    }
    case 'multiply': {
      if (B === null) throw err("Matrix multiplication requires a second matrix 'b'", 'missing_argument');
      if (A.cols !== B.rows) {
        throw err(`Incompatible dimensions for multiplication: ${A.rows}×${A.cols} and ${B.rows}×${B.cols}`, 'dimension_error');
      }
      const C = multiply(A, B);
      result = jsonMatrix(C);
      resultLatex = C.toLatex();
      steps.push({ rule: 'Matrix product', detail: 'Cᵢⱼ = Σₖ Aᵢₖ Bₖⱼ', latex: C.toLatex() });
      extra.second_matrix_latex = B.toLatex();
      break;
    }
    case 'add': {
      if (B === null) throw err("Matrix addition requires 'b'", 'missing_argument');
      if (A.rows !== B.rows || A.cols !== B.cols) {
        throw err(`Incompatible dimensions for addition: ${A.rows}×${A.cols} and ${B.rows}×${B.cols}`, 'dimension_error');
      }
      const C = add(A, B);
      result = jsonMatrix(C);
      resultLatex = C.toLatex();
      extra.second_matrix_latex = B.toLatex();
      break;
    }
    case 'subtract': {
      if (B === null) throw err("Matrix subtraction requires 'b'", 'missing_argument');
      if (A.rows !== B.rows || A.cols !== B.cols) {
        throw err(`Incompatible dimensions for subtraction: ${A.rows}×${A.cols} and ${B.rows}×${B.cols}`, 'dimension_error');
      }
      const C = subtract(A, B);
      result = jsonMatrix(C);
      resultLatex = C.toLatex();
      extra.second_matrix_latex = B.toLatex();
      break;
    }
    case 'trace': {
      if (A.rows !== A.cols) throw err('Trace requires a square matrix', 'not_square');
      const value = trace(A);
      scalarValue = value;
      isScalarResult = true;
      result = formatScalar(value);
      resultLatex = scalarToLatex(value);
      break;
    }
    case 'adjugate': {
      if (A.rows !== A.cols) throw err('Adjugate requires a square matrix', 'not_square');
      const C = adjugate(A);
      result = jsonMatrix(C);
      resultLatex = C.toLatex();
      break;
    }
    case 'cofactor': {
      if (A.rows !== A.cols) throw err('Cofactor matrix requires a square matrix', 'not_square');
      const C = cofactorMatrix(A);
      result = jsonMatrix(C);
      resultLatex = C.toLatex();
      break;
    }
    case 'solve': {
      if (bRaw === undefined) throw err("Solving Ax=b requires 'b' (a column vector or matrix)", 'missing_argument');
      const sol = solveLinear(A, bRaw, parseOpts);
      extra.status = sol.status;
      extra.consistent = sol.consistent;
      extra.rank = sol.rank;
      extra.pivots = sol.pivots;
      extra.nullity = sol.nullspace.length;
      extra.free_columns = sol.freeColumns;
      if (sol.status === 'unique') {
        result = jsonMatrix(sol.solution);
        resultLatex = sol.solution.toLatex();
        extra.solution = result;
        extra.parametric = null;
      } else if (sol.status === 'infinite') {
        result = jsonMatrix(sol.particular);
        resultLatex = sol.parametric && sol.parametric.latex ? sol.parametric.latex : sol.particular.toLatex();
        extra.particular = jsonMatrix(sol.particular);
        extra.nullspace = sol.nullspace.map(v => jsonMatrix(v));
        extra.parametric = sol.parametric;
      } else {
        result = null;
        resultLatex = null;
        extra.parametric = null;
      }
      steps.push(...sol.steps);
      break;
    }
    case 'nullspace': {
      const basis = nullspace(A, parseOpts);
      result = basis.map(v => jsonMatrix(v));
      resultLatex = basis.length ? basis.map(v => v.toLatex()).join(', ') : '';
      extra.nullity = basis.length;
      extra.basis_latex = basis.map(v => v.toLatex());
      break;
    }
    case 'charpoly': {
      if (A.rows !== A.cols) throw err('Characteristic polynomial requires a square matrix', 'not_square');
      const cp = charpoly(A);
      result = cp.text;
      resultLatex = cp.latex;
      extra.coefficients = cp.coefficients.map(c => formatScalar(c));
      extra.degree = cp.degree;
      steps.push({ rule: 'Characteristic polynomial', detail: 'det(A − λI)', latex: cp.latex });
      break;
    }
    case 'scale': {
      const scalarRaw = firstPresent(args, ['scalar', 'k', 'factor', 's']);
      if (scalarRaw === undefined) throw err("Matrix scaling requires 'scalar'", 'missing_argument');
      const factor = ensureScalar(scalarRaw);
      const C = scale(A, factor);
      result = jsonMatrix(C);
      resultLatex = C.toLatex();
      break;
    }
    case 'power': {
      const expRaw = firstPresent(args, ['exponent', 'power', 'n', 'k']);
      const exponent = expRaw === undefined ? 2 : expRaw;
      if (A.rows !== A.cols) throw err('Matrix power requires a square matrix', 'not_square');
      const P = power(A, exponent);
      result = jsonMatrix(P);
      resultLatex = P.toLatex();
      if (typeof exponent === 'bigint') extra.exponent = exponent.toString();
      else if (typeof exponent === 'number' || typeof exponent === 'string') extra.exponent = exponent;
      else extra.exponent = formatScalar(ensureScalar(exponent));
      break;
    }
    default:
      throw err(`Unknown matrix operation '${opRaw}'. Try determinant, inverse, transpose, rank, rref, eigenvalues, eigenvectors, multiply, add, subtract, trace, adjugate, solve, nullspace, charpoly, power.`, 'unknown_operation');
  }

  if (B !== null && ['multiply', 'add', 'subtract'].includes(op)) {
    extra.second_matrix_latex = B.toLatex();
  }

  const out = {
    ok: true,
    tool: 'matrix_operations',
    operation: op,
    matrix_latex: A.toLatex(),
    dimensions: [A.rows, A.cols],
    result,
    result_latex: resultLatex,
    steps,
    summary: matrixSummary(op, scalarValue, result, extra, isScalarResult),
  };
  if (isScalarResult) {
    out.scalar = Array.isArray(scalarValue) ? scalarValue.map(v => formatScalar(v)) : formatScalar(scalarValue);
    out.value = out.scalar;
    if (Array.isArray(scalarValue)) out.result_latex = scalarValue.map(v => scalarToLatex(v)).join(', ');
  }
  if (op === 'determinant') {
    out.determinant = out.value;
  }
  Object.assign(out, extra);
  return out;
}

function matrixSummary(op, scalarValue, result, extra, isScalarResult) {
  if (op === 'determinant') return `det(A) = ${formatScalar(scalarValue)}`;
  if (op === 'rank' || op === 'trace') return `${op}(A) = ${scalarValue}`;
  if (op === 'eigenvalues') return `Eigenvalues: ${result.map(it => it.value).join(', ')}`;
  if (op === 'eigenvectors') {
    return result.map(it => `λ = ${it.eigenvalue} (×${it.multiplicity})`).join('; ');
  }
  if (op === 'rref') return `RREF computed (pivot columns: [${(extra.pivots || []).join(', ')}])`;
  if (op === 'nullspace') return `Nullspace dimension: ${extra.nullity ?? 0}`;
  if (op === 'charpoly') return `Characteristic polynomial: ${result}`;
  if (op === 'solve') {
    if (extra.status === 'inconsistent') return 'Linear system has no solution';
    if (extra.status === 'infinite') return 'Linear system has infinitely many solutions';
    return 'solve: solution vector computed';
  }
  if (result && Array.isArray(result) && Array.isArray(result[0])) {
    return `${op}: ${result.length}×${result[0].length} matrix result`;
  }
  if (isScalarResult) return `${op} computed`;
  return `${op} computed`;
}

/** Non-throwing variant of matrixOperations for UI glue. */
export function matrixOperationsSafe(args = {}) {
  try {
    return matrixOperations(args);
  } catch (e) {
    if (e instanceof MatrixError) return { ok: false, tool: 'matrix_operations', error: e.message, code: e.code };
    return { ok: false, tool: 'matrix_operations', error: e && e.message ? e.message : String(e), code: 'matrix_error' };
  }
}

const VECTOR_OP_ALIASES = {
  dot: 'dot', dot_product: 'dot', scalar_product: 'dot',
  cross: 'cross', cross_product: 'cross', vector_product: 'cross',
  norm: 'norm', magnitude: 'norm', length: 'norm', abs: 'norm',
  angle: 'angle', angle_between: 'angle',
  unit: 'unit', unit_vector: 'unit', normalize: 'unit', normalise: 'unit',
  projection: 'projection', proj: 'projection',
  rejection: 'rejection',
  distance: 'distance',
  add: 'add', plus: 'add',
  subtract: 'subtract', sub: 'subtract', minus: 'subtract',
  scale: 'scale', scalar_multiply: 'scale', scalar: 'scale',
  orthogonal: 'orthogonal', is_orthogonal: 'orthogonal',
  parallel: 'parallel', is_parallel: 'parallel',
  triple: 'triple', scalar_triple: 'triple', box: 'triple',
};

/**
 * JSON-ready vector operation dispatcher.
 * Accepts vectors as arrays, "(1, 2, 3)" text, LaTeX matrices or Matrix values.
 */
export function vectorOperations(args = {}) {
  const opRaw = String(firstPresent(args, ['operation', 'op', 'action']) ?? 'dot').trim().toLowerCase();
  const op = VECTOR_OP_ALIASES[opRaw] || opRaw;
  const rawA = firstPresent(args, ['a', 'u', 'vector_a', 'vectorA', 'v1', 'vector', 'x']);
  const rawB = firstPresent(args, ['b', 'v', 'vector_b', 'vectorB', 'w', 'v2', 'y']);
  const rawC = firstPresent(args, ['c', 'z', 'v3']);
  const unit = args.unit ?? args.angleUnit ?? args.angle_unit ?? 'rad';
  const a = asVector(rawA, 'first vector');
  let result;
  let resultLatex;
  let resultText;
  let isVectorResult = false;
  let scalarResult = null;
  let vectorResult = null;
  let boolResult = null;
  let radiansValue = null;
  let degreesValue = null;

  const needB = () => {
    if (rawB === undefined) throw err(`Operation "${op}" requires a second vector 'b'`, 'missing_argument');
    return asVector(rawB, 'second vector');
  };
  const setScalar = v => {
    scalarResult = v;
    result = formatScalar(v);
    resultLatex = scalarToLatex(v);
    resultText = result;
  };
  const setVector = v => {
    isVectorResult = true;
    vectorResult = v;
    result = v.map(x => formatScalar(x));
    resultLatex = vectorToMatrix(v, { column: true }).toLatex();
    resultText = vectorToText(v);
  };

  switch (op) {
    case 'dot': {
      setScalar(dot(a, needB()));
      break;
    }
    case 'cross': {
      setVector(cross(a, needB()));
      break;
    }
    case 'norm': {
      setScalar(norm(a));
      break;
    }
    case 'angle': {
      const b = needB();
      const v = angle(a, b, { unit });
      radiansValue = approxPair(angle(a, b, { unit: 'rad' })).re;
      degreesValue = radiansValue * 180 / Math.PI;
      setScalar(v);
      break;
    }
    case 'unit': {
      setVector(unitVector(a));
      break;
    }
    case 'projection': {
      setVector(projection(a, needB()));
      break;
    }
    case 'rejection': {
      setVector(rejection(a, needB()));
      break;
    }
    case 'distance': {
      setScalar(distance(a, needB()));
      break;
    }
    case 'add': {
      setVector(vectorAdd(a, needB()));
      break;
    }
    case 'subtract': {
      setVector(vectorSubtract(a, needB()));
      break;
    }
    case 'scale': {
      const k = firstPresent(args, ['k', 'scalar', 's', 'factor']);
      if (k === undefined) throw err("Operation \"scale\" requires a scalar 'k'", 'missing_argument');
      setVector(vectorScale(a, k));
      break;
    }
    case 'orthogonal': {
      boolResult = areOrthogonal(a, needB());
      result = boolResult; resultLatex = String(boolResult); resultText = String(boolResult);
      break;
    }
    case 'parallel': {
      boolResult = areParallel(a, needB());
      result = boolResult; resultLatex = String(boolResult); resultText = String(boolResult);
      break;
    }
    case 'triple': {
      const b = needB();
      if (rawC === undefined) throw err("Operation \"triple\" requires a third vector 'c'", 'missing_argument');
      setScalar(scalarTriple(a, b, asVector(rawC, 'third vector')));
      break;
    }
    default:
      throw err(`Unknown vector operation '${opRaw}'. Try dot, cross, norm, angle, unit, projection, rejection, distance, add, subtract, scale, orthogonal, parallel, triple.`, 'unknown_operation');
  }

  let exact;
  if (boolResult !== null) exact = true;
  else if (isVectorResult) exact = vectorResult.every(isExactScalar);
  else exact = isExactScalar(scalarResult);

  const out = {
    ok: true,
    tool: 'vector_operations',
    operation: op,
    dimensions: [a.length],
    result,
    result_latex: resultLatex,
    text: resultText,
    exact,
    steps: [],
    summary: `${op} = ${resultText}`,
  };
  if (!isVectorResult) {
    out.value = result;
    out.scalar = result;
  } else {
    out.vector = result;
  }
  if (op === 'angle') {
    out.unit = unit;
    out.radians = radiansValue;
    out.degrees = degreesValue;
  }
  return out;
}

export function vectorOperationsSafe(args = {}) {
  try {
    return vectorOperations(args);
  } catch (e) {
    if (e instanceof MatrixError) return { ok: false, tool: 'vector_operations', error: e.message, code: e.code };
    return { ok: false, tool: 'vector_operations', error: e && e.message ? e.message : String(e), code: 'matrix_error' };
  }
}
