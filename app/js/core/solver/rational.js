/**
 * Exact rational arithmetic over BigInt.
 *
 * A rational is a plain object `{ n, d }` with BigInt numerator `n`,
 * positive BigInt denominator `d`, and gcd(|n|, d) = 1.  Zero is `{ n: 0n, d: 1n }`.
 * Every operation returns a new reduced rational; inputs are never mutated.
 */

export const ZERO = Object.freeze({ n: 0n, d: 1n });
export const ONE = Object.freeze({ n: 1n, d: 1n });
export const MINUS_ONE = Object.freeze({ n: -1n, d: 1n });

export function gcd(a, b) {
  let x = a < 0n ? -a : a;
  let y = b < 0n ? -b : b;
  while (y) {
    const t = x % y;
    x = y;
    y = t;
  }
  return x;
}

export function lcm(a, b) {
  if (a === 0n || b === 0n) return 0n;
  const g = gcd(a, b);
  const q = (a < 0n ? -a : a) / g;
  const r = (b < 0n ? -b : b) / g;
  return q * r * g;
}

function asBigInt(x) {
  if (typeof x === 'bigint') return x;
  if (typeof x === 'number') {
    if (!Number.isFinite(x)) throw new RangeError(`Cannot convert ${x} to an integer`);
    if (!Number.isInteger(x)) throw new RangeError(`Expected an integer, got ${x}`);
    return BigInt(x);
  }
  if (typeof x === 'string') {
    const s = x.trim();
    if (!/^[+-]?\d+$/.test(s)) throw new SyntaxError(`Invalid integer literal: ${x}`);
    return BigInt(s);
  }
  throw new TypeError(`Expected an integer, got ${typeof x}`);
}

/** Normalize numerator/denominator into a reduced rational. */
export function rational(n, d = 1n) {
  let num = asBigInt(n);
  let den = asBigInt(d);
  if (den === 0n) throw new RangeError('Division by zero');
  if (den < 0n) {
    num = -num;
    den = -den;
  }
  if (num === 0n) return { n: 0n, d: 1n };
  const g = gcd(num, den);
  return { n: num / g, d: den / g };
}

export function isRational(x) {
  return !!x && typeof x === 'object' && typeof x.n === 'bigint' && typeof x.d === 'bigint' && x.d > 0n;
}

export function isZero(a) { return a.n === 0n; }
export function isOne(a) { return a.n === 1n && a.d === 1n; }
export function isInteger(a) { return a.d === 1n; }
export function sign(a) { return a.n > 0n ? 1 : a.n < 0n ? -1 : 0; }

export function add(a, b) {
  if (a.d === b.d) return rational(a.n + b.n, a.d);
  return rational(a.n * b.d + b.n * a.d, a.d * b.d);
}

export function sub(a, b) {
  if (a.d === b.d) return rational(a.n - b.n, a.d);
  return rational(a.n * b.d - b.n * a.d, a.d * b.d);
}

export function mul(a, b) {
  return rational(a.n * b.n, a.d * b.d);
}

export function div(a, b) {
  if (b.n === 0n) throw new RangeError('Division by zero');
  return rational(a.n * b.d, a.d * b.n);
}

export function neg(a) { return { n: -a.n, d: a.d }; }
export function abs(a) { return a.n < 0n ? { n: -a.n, d: a.d } : a; }
export function inv(a) {
  if (a.n === 0n) throw new RangeError('Division by zero');
  return rational(a.d, a.n);
}

export function cmp(a, b) {
  const l = a.n * b.d;
  const r = b.n * a.d;
  return l < r ? -1 : l > r ? 1 : 0;
}

export function eq(a, b) { return a.n === b.n && a.d === b.d; }
export function eqInt(a, k) { return a.d === 1n && a.n === BigInt(k); }

export function min(a, b) { return cmp(a, b) <= 0 ? a : b; }
export function max(a, b) { return cmp(a, b) >= 0 ? a : b; }

/** Exact integer power; negative exponents invert a non-zero base. */
export function powInt(a, exp) {
  let e = typeof exp === 'bigint' ? exp : asBigInt(exp);
  if (e === 0n) return ONE;
  if (e < 0n) {
    if (a.n === 0n) throw new RangeError('Zero cannot be raised to a negative power');
    a = inv(a);
    e = -e;
  }
  if (e > 1000000n) throw new RangeError('Exponent is too large');
  let n = 1n;
  let d = 1n;
  let en = a.n;
  let ed = a.d;
  let k = e;
  while (k > 0n) {
    if (k & 1n) {
      n *= en;
      d *= ed;
    }
    k >>= 1n;
    if (k > 0n) {
      en *= en;
      ed *= ed;
    }
  }
  return rational(n, d);
}

export function toNumber(a) {
  if (a.d === 1n) {
    const v = Number(a.n);
    if (Number.isFinite(v)) return v;
  }
  const whole = a.n / a.d;
  const rem = a.n % a.d;
  return Number(whole) + Number(rem) / Number(a.d);
}

/** Convert a finite JS number using its shortest decimal representation. */
export function fromNumber(x) {
  if (typeof x !== 'number' || !Number.isFinite(x)) {
    throw new RangeError(`Cannot convert ${x} to an exact rational`);
  }
  if (Number.isInteger(x)) return rational(BigInt(x));
  return parseRational(String(x));
}

/** Parse an integer decimal literal with optional fraction and/or exponent. */
export function parseDecimal(text) {
  const s = String(text).trim();
  const m = /^([+-]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))(?:[eE]([+-]?\d+))?$/.exec(s);
  if (!m) throw new SyntaxError(`Invalid decimal literal: ${text}`);
  const signText = m[1];
  const intPart = m[2] || '0';
  const fracPart = m[3] !== undefined ? m[3] : (m[4] || '');
  const exp = m[5] ? parseInt(m[5], 10) : 0;
  const digits = (intPart + fracPart).replace(/^0+(?=\d)/, '') || '0';
  const scale = fracPart.length - exp;
  const n = BigInt(signText + digits);
  if (scale <= 0) return rational(n * 10n ** BigInt(-scale), 1n);
  return rational(n, 10n ** BigInt(scale));
}

/** Parse "3/4", "-0.25", "1.2e-3" or an integer literal. */
export function parseRational(text) {
  const s = String(text).trim();
  const slash = s.indexOf('/');
  if (slash >= 0) {
    const a = parseDecimal(s.slice(0, slash));
    const b = parseDecimal(s.slice(slash + 1));
    return div(a, b);
  }
  return parseDecimal(s);
}

export function toString(a) {
  if (a.d === 1n) return a.n.toString();
  return `${a.n.toString()}/${a.d.toString()}`;
}

/** Exact decimal expansion with optional digit limit and rounding. */
export function toDecimalString(a, opts = {}) {
  const maxDigits = opts.maxDigits ?? 20;
  const rounding = opts.rounding ?? 'half-even';
  if (a.d === 1n) return a.n.toString();
  const negative = a.n < 0n;
  let value = negative ? -a.n : a.n;
  const whole = value / a.d;
  let rem = value % a.d;
  let digits = '';
  let roundUp = false;
  for (let i = 0; i < maxDigits && rem !== 0n; i += 1) {
    rem *= 10n;
    const digit = rem / a.d;
    rem %= a.d;
    digits += digit.toString();
  }
  if (rem !== 0n) {
    // Inspect the next digit and the remainder for rounding.
    const doubled = rem * 2n;
    if (doubled > a.d) roundUp = true;
    else if (doubled === a.d) {
      roundUp = rounding === 'half-up' ? true : (Number(digits[digits.length - 1] ?? '0') % 2 === 1);
    }
  }
  let wholeStr = whole.toString();
  if (roundUp) {
    // Increment the decimal digit string.
    const chars = (wholeStr + digits).split('');
    let i = chars.length - 1;
    let carry = 1;
    while (i >= 0 && carry) {
      const v = Number(chars[i]) + carry;
      chars[i] = String(v % 10);
      carry = Math.floor(v / 10);
      i -= 1;
    }
    if (carry) chars.unshift('1');
    const joined = chars.join('');
    wholeStr = joined.slice(0, joined.length - digits.length) || '0';
    digits = joined.slice(joined.length - digits.length);
  }
  // Trim trailing zeros in the fractional part.
  const frac = digits.replace(/0+$/, '');
  const out = frac ? `${wholeStr}.${frac}` : wholeStr;
  return negative && out !== '0' ? `-${out}` : out;
}

/** Integer square root floor(sqrt(n)) for n >= 0. */
export function isqrt(n) {
  if (n < 0n) throw new RangeError('isqrt expects a non-negative integer');
  if (n < 2n) return n;
  let x = n;
  let y = (x + 1n) >> 1n;
  while (y < x) {
    x = y;
    y = (x + n / x) >> 1n;
  }
  return x;
}

/** Floor of the k-th root of a non-negative BigInt. */
export function iroot(n, k) {
  if (k <= 0) throw new RangeError('Root index must be positive');
  if (n < 0n) throw new RangeError('iroot expects a non-negative integer');
  if (k === 1 || n < 2n) return n;
  if (k === 2) return isqrt(n);
  let lo = 1n;
  let hi = 1n;
  while (hi ** BigInt(k) <= n) hi <<= 1n;
  while (hi - lo > 1n) {
    const mid = (lo + hi) >> 1n;
    if (mid ** BigInt(k) <= n) lo = mid;
    else hi = mid;
  }
  return lo;
}

/** Exact k-th root of a rational, or null when it is irrational. */
export function nthRootExact(a, k) {
  const kk = Number(k);
  if (!Number.isInteger(kk) || kk <= 0) return null;
  if (kk === 1) return a;
  if (a.n === 0n) return ZERO;
  if (a.n < 0n) {
    if (kk % 2 === 0) return null;
    const rn = iroot(-a.n, kk);
    const rd = iroot(a.d, kk);
    if (rn ** BigInt(kk) !== -a.n || rd ** BigInt(kk) !== a.d) return null;
    return rational(-rn, rd);
  }
  const rn = iroot(a.n, kk);
  const rd = iroot(a.d, kk);
  if (rn ** BigInt(kk) !== a.n || rd ** BigInt(kk) !== a.d) return null;
  return rational(rn, rd);
}

export function sqrtExact(a) { return nthRootExact(a, 2); }

/**
 * Write a non-negative integer n as outside^2 * inside with `inside` as
 * square-free as trial division can establish.  Very large factors are left
 * inside the radical rather than attempting full factorisation.
 */
export function squareFreePart(n) {
  if (n < 0n) throw new RangeError('squareFreePart expects a non-negative integer');
  if (n === 0n) return { outside: 0n, inside: 0n };
  let rest = n;
  let outside = 1n;
  // Pull out small square factors.  The bound keeps huge discriminants cheap.
  const limit = 100000n;
  let p = 2n;
  while (p <= limit && p * p <= rest) {
    let count = 0;
    while (rest % p === 0n) {
      rest /= p;
      count += 1;
    }
    if (count > 0) {
      const half = count >> 1;
      if (half > 0) {
        const factor = p ** BigInt(half);
        outside *= factor;
      }
      if (count % 2 === 1) rest *= p;
      // Recompute: we divided p^count out, put back one p if odd.
    }
    p = p === 2n ? 3n : p + 2n;
  }
  return { outside, inside: rest };
}

/** Prime factorisation for moderately sized integers; null if too costly. */
export function factorInteger(n) {
  let x = n < 0n ? -n : n;
  if (x < 2n) return new Map();
  const factors = new Map();
  let count = 0;
  while (x % 2n === 0n) { x /= 2n; count += 1; }
  if (count) factors.set(2n, count);
  let p = 3n;
  let steps = 0;
  while (p * p <= x) {
    steps += 1;
    if (steps > 200000) return null;
    if (x % p === 0n) {
      let c = 0;
      while (x % p === 0n) { x /= p; c += 1; }
      factors.set(p, c);
    }
    p += 2n;
  }
  if (x > 1n) factors.set(x, (factors.get(x) || 0) + 1);
  return factors;
}

/** All positive divisors of n, or null when factorisation is too expensive. */
export function divisors(n) {
  const x = n < 0n ? -n : n;
  if (x === 0n) return null;
  const factors = factorInteger(x);
  if (!factors) return null;
  let list = [1n];
  for (const [p, e] of factors) {
    const next = [];
    let power = 1n;
    for (let i = 0; i <= e; i += 1) {
      for (const d of list) next.push(d * power);
      power *= p;
    }
    list = next;
  }
  return list.sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
}

/** Absolute integer value of a rational when it is integral. */
export function numerator(a) { return a.n; }
export function denominator(a) { return a.d; }

export function clone(a) { return { n: a.n, d: a.d }; }
