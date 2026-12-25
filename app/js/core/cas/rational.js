/**
 * Exact arithmetic over the rationals using BigInt.
 *
 * Every finite decimal literal is an exact fraction, so 0.1 + 0.2 is
 * represented as 3/10 rather than a binary floating-point approximation.
 */

import { CasError, DivisionByZeroError } from './errors.js';

// ---------------------------------------------------------------------------
// BigInt helpers
// ---------------------------------------------------------------------------

export function absBig(a) {
  return a < 0n ? -a : a;
}

export function gcdBig(a, b) {
  a = absBig(a);
  b = absBig(b);
  while (b) {
    const t = a % b;
    a = b;
    b = t;
  }
  return a;
}

export function lcmBig(a, b) {
  a = absBig(a);
  b = absBig(b);
  if (a === 0n || b === 0n) return 0n;
  return (a / gcdBig(a, b)) * b;
}

export function powBig(base, exp) {
  exp = BigInt(exp);
  if (exp < 0n) throw new CasError('Negative exponent in integer power', 'domain_error');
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

export function bitLengthBig(n) {
  n = absBig(n);
  return n === 0n ? 0 : n.toString(2).length;
}

/** Floor of the square root of a non-negative BigInt. */
export function isqrtBig(n) {
  if (n < 0n) throw new CasError('Square root of a negative integer', 'domain_error');
  if (n < 2n) return n;
  let x = 1n << BigInt((bitLengthBig(n) + 1) >> 1);
  let y = (x + n / x) >> 1n;
  while (y < x) {
    x = y;
    y = (x + n / x) >> 1n;
  }
  return x;
}

/** Floor of the k-th root of n (n >= 0, k >= 1). */
export function irootBig(n, k) {
  n = BigInt(n);
  k = BigInt(k);
  if (n < 0n) throw new CasError('Even/odd root of a negative integer', 'domain_error');
  if (k <= 0n) throw new CasError('Root index must be positive', 'domain_error');
  if (k === 1n || n < 2n) return n;
  if (k === 2n) return isqrtBig(n);
  const bits = bitLengthBig(n);
  if (k >= BigInt(bits)) return 1n;
  let low = 1n;
  let high = 1n << BigInt(Math.ceil(bits / Number(k)) + 1);
  while (low < high) {
    const mid = (low + high + 1n) >> 1n;
    if (powBig(mid, k) <= n) low = mid;
    else high = mid - 1n;
  }
  return low;
}

/** Exact k-th root, or null when n is not a perfect k-th power. */
export function irootExact(n, k) {
  n = BigInt(n);
  k = BigInt(k);
  if (n < 0n) {
    if (k % 2n === 0n) return null;
    const r = irootExact(-n, k);
    return r === null ? null : -r;
  }
  if (k <= 0n) return null;
  if (n < 2n || k === 1n) return n;
  if (k === 2n) {
    const r = isqrtBig(n);
    return r * r === n ? r : null;
  }
  const r = irootBig(n, k);
  return powBig(r, k) === n ? r : null;
}

function modPowBig(base, exp, mod) {
  let result = 1n;
  let b = base % mod;
  let e = exp;
  while (e > 0n) {
    if (e & 1n) result = (result * b) % mod;
    e >>= 1n;
    if (e) b = (b * b) % mod;
  }
  return result;
}

const SMALL_PRIMES = [2n, 3n, 5n, 7n, 11n, 13n, 17n, 19n, 23n, 29n, 31n, 37n, 41n, 43n, 47n];
const MR_BASES = [2n, 3n, 5n, 7n, 11n, 13n, 17n, 19n, 23n, 29n, 31n, 37n];

export function isProbablePrimeBig(n) {
  n = BigInt(n);
  if (n < 2n) return false;
  for (const p of SMALL_PRIMES) {
    if (n === p) return true;
    if (n % p === 0n) return false;
  }
  let d = n - 1n;
  let s = 0n;
  while ((d & 1n) === 0n) {
    d >>= 1n;
    s += 1n;
  }
  for (const a of MR_BASES) {
    if (a >= n) continue;
    let x = modPowBig(a, d, n);
    if (x === 1n || x === n - 1n) continue;
    let composite = true;
    for (let r = 1n; r < s; r += 1n) {
      x = (x * x) % n;
      if (x === n - 1n) {
        composite = false;
        break;
      }
    }
    if (composite) return false;
  }
  return true;
}

function pollardRhoBig(n) {
  if (n % 2n === 0n) return 2n;
  if (n % 3n === 0n) return 3n;
  for (let c = 1n; c <= 64n; c += 1n) {
    let x = 2n;
    let y = 2n;
    let d = 1n;
    let steps = 0;
    const f = (v) => (v * v + c) % n;
    while (d === 1n && steps < 200000) {
      x = f(x);
      y = f(f(y));
      const diff = x > y ? x - y : y - x;
      d = gcdBig(diff, n);
      steps += 1;
    }
    if (d > 1n && d < n) return d;
  }
  throw new CasError('Integer factorisation did not converge', 'factor_error');
}

const factorCache = new Map();

/** Prime factorisation of a positive integer as a Map<bigint, number>. */
export function factorBigInt(n) {
  n = absBig(BigInt(n));
  if (n === 0n) throw new CasError('Cannot factor zero', 'domain_error');
  if (n === 1n) return new Map();
  const cached = factorCache.get(n.toString());
  if (cached) return new Map(cached);
  const result = new Map();
  const visit = (m) => {
    if (m === 1n) return;
    if (isProbablePrimeBig(m)) {
      result.set(m, (result.get(m) || 0) + 1);
      return;
    }
    const d = pollardRhoBig(m);
    visit(d);
    visit(m / d);
  };
  visit(n);
  if (factorCache.size < 2000) factorCache.set(n.toString(), new Map(result));
  return result;
}

/** All positive divisors of n, in ascending order. */
export function divisorsBigInt(n, limit = 100000) {
  n = absBig(BigInt(n));
  if (n === 0n) throw new CasError('Cannot list divisors of zero', 'domain_error');
  if (n === 1n) return [1n];
  const factors = [...factorBigInt(n).entries()].sort((a, b) => (a[0] < b[0] ? -1 : 1));
  let divisors = [1n];
  for (const [p, e] of factors) {
    const next = [];
    let power = 1n;
    for (let k = 0; k <= e; k += 1) {
      for (const d of divisors) next.push(d * power);
      power *= p;
      if (next.length > limit) {
        throw new CasError('Too many integer divisors to enumerate', 'limit');
      }
    }
    divisors = next;
  }
  divisors.sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
  return divisors;
}

// ---------------------------------------------------------------------------
// Rational
// ---------------------------------------------------------------------------

export class Rational {
  constructor(n, d = 1n) {
    let num = BigInt(n);
    let den = BigInt(d);
    if (den === 0n) throw new DivisionByZeroError();
    if (den < 0n) {
      num = -num;
      den = -den;
    }
    if (num === 0n) {
      this.n = 0n;
      this.d = 1n;
    } else {
      const g = gcdBig(num, den);
      this.n = num / g;
      this.d = den / g;
    }
    Object.freeze(this);
  }

  static of(value) {
    if (value instanceof Rational) return value;
    if (typeof value === 'bigint') return new Rational(value);
    if (typeof value === 'number') {
      if (!Number.isFinite(value)) throw new CasError('Non-finite number', 'invalid_number');
      if (Number.isInteger(value)) return new Rational(BigInt(value));
      return Rational.parse(String(value));
    }
    if (typeof value === 'string') return Rational.parse(value);
    throw new CasError(`Cannot convert ${typeof value} to a rational`, 'invalid_number');
  }

  static parse(text) {
    const raw = String(text).trim();
    const frac = /^([+-]?\d+)\s*\/\s*([+-]?\d+)$/.exec(raw);
    if (frac) return new Rational(BigInt(frac[1]), BigInt(frac[2]));
    const m = /^([+-]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))(?:[eE]([+-]?\d+))?$/.exec(raw);
    if (!m) throw new CasError(`Invalid number: ${raw}`, 'invalid_number');
    const sign = m[1] === '-' ? -1n : 1n;
    const intPart = m[2] || '0';
    const fracPart = m[3] !== undefined ? m[3] : (m[4] || '');
    const expPart = m[5] ? parseInt(m[5], 10) : 0;
    let num = BigInt(intPart + fracPart);
    let den = 10n ** BigInt(fracPart.length);
    if (expPart > 0) num *= 10n ** BigInt(expPart);
    else if (expPart < 0) den *= 10n ** BigInt(-expPart);
    return new Rational(sign * num, den);
  }

  static fromNumber(n) {
    return Rational.of(n);
  }

  isZero() { return this.n === 0n; }
  isOne() { return this.n === 1n && this.d === 1n; }
  isInteger() { return this.d === 1n; }
  isPositive() { return this.n > 0n; }
  isNegative() { return this.n < 0n; }

  sign() {
    return this.n > 0n ? 1 : this.n < 0n ? -1 : 0;
  }

  neg() { return new Rational(-this.n, this.d); }
  abs() { return new Rational(this.n < 0n ? -this.n : this.n, this.d); }
  inv() {
    if (this.n === 0n) throw new DivisionByZeroError();
    return new Rational(this.d, this.n);
  }

  add(other) {
    const o = Rational.of(other);
    if (this.d === o.d) return new Rational(this.n + o.n, this.d);
    return new Rational(this.n * o.d + o.n * this.d, this.d * o.d);
  }

  sub(other) {
    const o = Rational.of(other);
    return new Rational(this.n * o.d - o.n * this.d, this.d * o.d);
  }

  mul(other) {
    const o = Rational.of(other);
    if (this.n === 0n || o.n === 0n) return RATIONAL_ZERO;
    return new Rational(this.n * o.n, this.d * o.d);
  }

  div(other) {
    const o = Rational.of(other);
    if (o.n === 0n) throw new DivisionByZeroError();
    return new Rational(this.n * o.d, this.d * o.n);
  }

  pow(exp) {
    let e = typeof exp === 'bigint' ? exp : BigInt(exp);
    if (e === 0n) return RATIONAL_ONE;
    if (this.n === 0n) {
      if (e < 0n) throw new DivisionByZeroError('Zero cannot be raised to a negative power');
      return RATIONAL_ZERO;
    }
    if (e < 0n) {
      e = -e;
      return new Rational(powBig(this.d, e), powBig(this.n, e));
    }
    return new Rational(powBig(this.n, e), powBig(this.d, e));
  }

  /** Exact value of this^exp when exp is rational and the result is rational; otherwise null. */
  powRational(exp) {
    const e = Rational.of(exp);
    if (e.d === 1n) return this.pow(e.n);
    const decomp = radicalDecompose(this, e);
    if (!decomp) return null;
    if (decomp.radicand.isOne()) return decomp.coeff;
    return null;
  }

  compare(other) {
    const o = Rational.of(other);
    const diff = this.n * o.d - o.n * this.d;
    return diff < 0n ? -1 : diff > 0n ? 1 : 0;
  }

  equals(other) {
    try {
      const o = Rational.of(other);
      return this.n === o.n && this.d === o.d;
    } catch {
      return false;
    }
  }

  toBigIntExact() {
    if (this.d !== 1n) throw new CasError('Rational is not an integer', 'domain_error');
    return this.n;
  }

  toNumber() {
    return Number(this.n) / Number(this.d);
  }

  toString() {
    return this.d === 1n ? this.n.toString() : `${this.n}/${this.d}`;
  }

  toJSON() {
    return this.toString();
  }

  /**
   * Decimal approximation rounded to at most `significantDigits` significant
   * digits. Terminating decimals are printed exactly and trailing zeros are
   * removed.
   */
  toDecimalString(significantDigits = 12) {
    const sig = Math.max(1, Math.min(1000, Math.trunc(significantDigits)));
    if (this.n === 0n) return '0';
    const negative = this.n < 0n;
    const num = negative ? -this.n : this.n;
    const den = this.d;
    if (den === 1n) return (negative ? '-' : '') + num.toString();

    const numLen = num.toString().length;
    const denLen = den.toString().length;
    let e = numLen - denLen;
    if (e >= 0) {
      if (num < den * 10n ** BigInt(e)) e -= 1;
    } else if (num * 10n ** BigInt(-e) < den) {
      e -= 1;
    }

    const places = sig - 1 - e;
    let scaledNum;
    let scaledDen;
    if (places >= 0) {
      scaledNum = num * 10n ** BigInt(places);
      scaledDen = den;
    } else {
      scaledNum = num;
      scaledDen = den * 10n ** BigInt(-places);
    }
    let q = scaledNum / scaledDen;
    const r = scaledNum % scaledDen;
    if (r * 2n >= scaledDen) q += 1n;
    let digits = q.toString();
    let result;
    if (places <= 0) {
      result = digits + '0'.repeat(-places);
    } else if (digits.length <= places) {
      result = '0.' + '0'.repeat(places - digits.length) + digits;
    } else {
      const cut = digits.length - places;
      result = digits.slice(0, cut) + '.' + digits.slice(cut);
    }
    if (result.includes('.')) {
      result = result.replace(/0+$/, '').replace(/\.$/, '');
    }
    if (result === '' || /^0*$/.test(result.replace('.', ''))) return '0';
    return (negative ? '-' : '') + result;
  }
}

export const RATIONAL_ZERO = new Rational(0n);
export const RATIONAL_ONE = new Rational(1n);
export const RATIONAL_MINUS_ONE = new Rational(-1n);

/** Convenience constructor: Q(1, 2) === 1/2. */
export function Q(n, d = 1n) {
  return new Rational(n, d);
}

function floorDivBig(a, b) {
  // b > 0
  let q = a / b;
  let r = a % b;
  if (r < 0n) {
    r += b;
    q -= 1n;
  }
  return [q, r];
}

/**
 * For a positive rational P and integer q >= 2, writes
 *   P^(1/q) = coeff * radicand^(1/q)
 * where coeff is a positive rational and radicand is a positive integer with
 * no q-th power factor. Returns null when the numbers are too large to
 * factor safely.
 */
export function rootParts(P, q) {
  const qb = BigInt(q);
  if (qb < 2n) throw new CasError('Root index must be at least 2', 'domain_error');
  if (qb > 64n) return null;
  P = Rational.of(P);
  if (P.isZero()) return { coeff: RATIONAL_ZERO, radicand: 1n };
  if (P.n < 0n) return null;
  // Fast path: exact q-th roots by integer root extraction.
  const rn = irootExact(P.n, qb);
  const rd = irootExact(P.d, qb);
  if (rn !== null && rd !== null) {
    return { coeff: new Rational(rn, rd), radicand: 1n };
  }
  if (bitLengthBig(P.n) > 80 || bitLengthBig(P.d) > 80) return null;

  const fn = factorBigInt(P.n);
  const fd = factorBigInt(P.d);
  const qNum = Number(qb);
  let an = 1n;
  let ad = 1n;
  let rdPart = 1n;
  const rnRem = new Map();
  const rdRem = new Map();
  for (const [p, e] of fn.entries()) {
    const quot = Math.floor(e / qNum);
    const rem = e % qNum;
    if (quot) an *= powBig(p, quot);
    if (rem) rnRem.set(p, rem);
  }
  for (const [p, e] of fd.entries()) {
    const quot = Math.floor(e / qNum);
    const rem = e % qNum;
    if (quot) ad *= powBig(p, quot);
    if (rem) {
      rdRem.set(p, rem);
      rdPart *= powBig(p, rem);
    }
  }
  // Rationalise the denominator: (rn/rd)^(1/q) = (rn * rd^(q-1))^(1/q) / rd.
  let c = 1n;
  let radicand = 1n;
  const primes = new Set([...rnRem.keys(), ...rdRem.keys()]);
  for (const p of primes) {
    const e = (rnRem.get(p) || 0) + (qNum - 1) * (rdRem.get(p) || 0);
    const quot = Math.floor(e / qNum);
    const rem = e % qNum;
    if (quot) c *= powBig(p, quot);
    if (rem) radicand *= powBig(p, rem);
  }
  const coeff = new Rational(an * c, ad * rdPart);
  return { coeff, radicand };
}

/**
 * Rewrites base^exp as coeff * radicand^(1/rootIndex) when the radicand has
 * extractable perfect powers. Returns null when exp is not a rational with a
 * useful small denominator, or when base is negative with an even root.
 */
export function radicalDecompose(base, exp) {
  const b = Rational.of(base);
  const e = Rational.of(exp);
  if (e.d === 1n) {
    return { coeff: b.pow(e.n), radicand: RATIONAL_ONE, rootIndex: 1 };
  }
  if (e.d > 64n) return null;
  if (b.isZero()) {
    if (e.n > 0n) return { coeff: RATIONAL_ZERO, radicand: RATIONAL_ONE, rootIndex: 1 };
    return null;
  }
  const [k, r] = floorDivBig(e.n, e.d);
  const scalar = b.pow(k);
  if (r === 0n) return { coeff: scalar, radicand: RATIONAL_ONE, rootIndex: 1 };
  if (b.n < 0n && e.d % 2n === 0n) return null;
  const sign = b.n < 0n && r % 2n === 1n ? -1n : 1n;
  const P = b.abs().pow(r);
  const parts = rootParts(P, e.d);
  if (!parts) return null;
  const coeff = scalar.mul(new Rational(sign)).mul(parts.coeff);
  return { coeff, radicand: new Rational(parts.radicand), rootIndex: Number(e.d) };
}

export default Rational;
