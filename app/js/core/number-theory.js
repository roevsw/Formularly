/**
 * Exact integer number theory for the calculator.
 *
 * Pure ES module, no dependencies, no build step. Every integer input and
 * output is a BigInt; helper entry points accept BigInt, safe integer numbers
 * and decimal integer strings so the module can be wired straight into the
 * expression evaluator, the CAS and the Python service bridge.
 *
 * Sections
 *   1. Integer helpers       toBigInt, gcd, lcm, extendedGcd, roots, powers
 *   2. Primes                primality (deterministic below 2^64, Baillie-PSW above),
 *                            next/previous/nth prime, sieves
 *   3. Factorization         Pollard-Brent rho, divisors, sigma, phi, mu, lambda
 *   4. Modular arithmetic    pow/inverse, CRT, Jacobi/Legendre/Kronecker,
 *                            Tonelli-Shanks and general modular square roots,
 *                            multiplicative order, primitive roots, discrete log
 *   5. Combinatorics         factorial, binomial, permutations, Catalan, Fibonacci,
 *                            Stirling numbers, Bell, partitions, Bernoulli
 *   6. Rationals & CF        continued fractions, convergents, best approximation,
 *                            rational reconstruction
 */

/* ------------------------------------------------------------------ *
 * 1. Integer helpers
 * ------------------------------------------------------------------ */

/** Convert an integer value (bigint, safe integer number or decimal string) to BigInt. */
export function toBigInt(value, name = 'value') {
  if (typeof value === 'bigint') return value;
  if (typeof value === 'number') {
    if (!Number.isSafeInteger(value)) {
      throw new RangeError(`${name} must be a safe integer, got ${value}`);
    }
    return BigInt(value);
  }
  if (typeof value === 'string') {
    const text = value.trim();
    if (!/^[+-]?\d+$/.test(text)) {
      throw new TypeError(`${name} must be a decimal integer string, got "${value}"`);
    }
    return BigInt(text);
  }
  throw new TypeError(`${name} must be an integer (bigint, safe integer number, or integer string)`);
}

/** Internal non-negative absolute value. */
function absBig(n) {
  return n < 0n ? -n : n;
}

/** Internal comparison for sorting BigInt arrays. */
function compareBig(a, b) {
  return a < b ? -1 : a > b ? 1 : 0;
}

/** Number of bits in the binary expansion of a non-negative integer (0 has length 0). */
export function bitLength(n) {
  n = toBigInt(n, 'n');
  if (n < 0n) throw new RangeError('bitLength: n must be non-negative');
  if (n === 0n) return 0;
  return n.toString(2).length;
}

/** Floor division: the largest integer q with q * b <= a (b must be non-zero). */
export function floorDiv(a, b) {
  a = toBigInt(a, 'a');
  b = toBigInt(b, 'b');
  if (b === 0n) throw new RangeError('floorDiv: division by zero');
  let q = a / b;
  if (a % b !== 0n && (a < 0n) !== (b < 0n)) q -= 1n;
  return q;
}

/** Euclidean remainder in [0, |m|) (m must be non-zero). */
export function mod(a, m) {
  a = toBigInt(a, 'a');
  m = toBigInt(m, 'm');
  if (m === 0n) throw new RangeError('mod: modulus must be non-zero');
  const modulus = absBig(m);
  const r = a % modulus;
  return r < 0n ? r + modulus : r;
}

/** Euclidean division: a = quotient * b + remainder with 0 <= remainder < |b|. */
export function divMod(a, b) {
  a = toBigInt(a, 'a');
  b = toBigInt(b, 'b');
  if (b === 0n) throw new RangeError('divMod: division by zero');
  const remainder = mod(a, b);
  const quotient = (a - remainder) / b;
  return { quotient, remainder };
}

/** Greatest common divisor of one or more integers (always non-negative). */
export function gcd(...values) {
  let g = 0n;
  for (const value of values) {
    let n = absBig(toBigInt(value, 'gcd argument'));
    while (n !== 0n) {
      const t = g % n;
      g = n;
      n = t;
    }
  }
  return g;
}

/** Least common multiple of one or more integers (always non-negative; 0 if any argument is 0). */
export function lcm(...values) {
  if (values.length === 0) return 1n;
  let result = 1n;
  for (const value of values) {
    const n = absBig(toBigInt(value, 'lcm argument'));
    if (n === 0n) return 0n;
    result = (result / gcd(result, n)) * n;
  }
  return result;
}

/**
 * Extended Euclidean algorithm.
 * Returns { g, x, y } with g = gcd(|a|, |b|) >= 0 and a*x + b*y = g.
 */
export function extendedGcd(a, b) {
  a = toBigInt(a, 'a');
  b = toBigInt(b, 'b');
  let oldR = absBig(a);
  let r = absBig(b);
  let oldS = 1n;
  let s = 0n;
  let oldT = 0n;
  let t = 1n;
  while (r !== 0n) {
    const q = oldR / r;
    [oldR, r] = [r, oldR - q * r];
    [oldS, s] = [s, oldS - q * s];
    [oldT, t] = [t, oldT - q * t];
  }
  if (a < 0n) oldS = -oldS;
  if (b < 0n) oldT = -oldT;
  return { g: oldR, x: oldS, y: oldT };
}

/** Floor of the square root of a non-negative integer. */
export function integerSqrt(n) {
  n = toBigInt(n, 'n');
  if (n < 0n) throw new RangeError('integerSqrt: n must be non-negative');
  if (n < 2n) return n;
  let x = 1n << BigInt((bitLength(n) + 1) >> 1);
  for (;;) {
    const y = (x + n / x) >> 1n;
    if (y >= x) return x;
    x = y;
  }
}

/** Truncated k-th root: the integer r with |r|^k <= |n| and the sign of n (k positive). */
export function integerRoot(n, k) {
  n = toBigInt(n, 'n');
  k = toBigInt(k, 'k');
  if (k <= 0n) throw new RangeError('integerRoot: k must be a positive integer');
  if (n === 0n) return 0n;
  if (k === 1n) return n;
  if (n < 0n) {
    if (k % 2n === 0n) throw new RangeError('integerRoot: even root of a negative integer is undefined');
    return -integerRoot(-n, k);
  }
  const bits = bitLength(n);
  if (k > BigInt(bits)) return 1n;
  const kNum = Number(k);
  let x = 1n << BigInt(Math.ceil(bits / kNum));
  for (;;) {
    const y = ((k - 1n) * x + n / x ** (k - 1n)) / k;
    if (y >= x) break;
    x = y;
  }
  while ((x + 1n) ** k <= n) x += 1n;
  while (x ** k > n) x -= 1n;
  return x;
}

/** True when n is a perfect square of an integer. */
export function isPerfectSquare(n) {
  n = toBigInt(n, 'n');
  if (n < 0n) return false;
  const r = integerSqrt(n);
  return r * r === n;
}

/**
 * If |n| = base^exponent with exponent >= 2, return the representation with
 * the largest exponent; otherwise null. Negative integers only admit odd exponents.
 */
export function isPerfectPower(n) {
  n = toBigInt(n, 'n');
  const magnitude = absBig(n);
  if (magnitude < 2n) return null;
  let base = n;
  let exponent = 1;
  const candidates = sievePrimes(bitLength(magnitude));
  for (const q of candidates) {
    if (base < 0n && q === 2n) continue;
    const degree = Number(q);
    for (;;) {
      const currentMagnitude = absBig(base);
      if (bitLength(currentMagnitude) < degree) break;
      const root = integerRoot(currentMagnitude, q);
      if (root < 2n) break;
      const candidate = base < 0n ? -root : root;
      if (candidate ** q !== base) break;
      base = candidate;
      exponent *= degree;
    }
  }
  if (exponent === 1) return null;
  return { base, exponent };
}

/** Exponent of the largest power of p dividing n (n != 0, p > 1). */
export function valuation(n, p) {
  n = toBigInt(n, 'n');
  p = toBigInt(p, 'p');
  if (n === 0n) throw new RangeError('valuation: n must be non-zero');
  if (p <= 1n) throw new RangeError('valuation: p must be greater than 1');
  let m = absBig(n);
  let exponent = 0;
  while (m % p === 0n) {
    m /= p;
    exponent += 1;
  }
  return exponent;
}

/** Reduce a fraction to lowest terms with a positive denominator. */
export function reduceFraction(numerator, denominator) {
  let n = toBigInt(numerator, 'numerator');
  let d = toBigInt(denominator, 'denominator');
  if (d === 0n) throw new RangeError('reduceFraction: denominator must be non-zero');
  if (d < 0n) {
    n = -n;
    d = -d;
  }
  const g = gcd(n, d);
  if (g > 1n) {
    n /= g;
    d /= g;
  }
  if (n === 0n) d = 1n;
  return { numerator: n, denominator: d };
}

/** Convert BigInt values nested in arrays/objects into decimal strings for JSON. */
export function toJSONSafe(value) {
  if (typeof value === 'bigint') return value.toString();
  if (Array.isArray(value)) return value.map(toJSONSafe);
  if (value && typeof value === 'object') {
    const out = {};
    for (const key of Object.keys(value)) out[key] = toJSONSafe(value[key]);
    return out;
  }
  return value;
}

/* ------------------------------------------------------------------ *
 * 2. Primes
 * ------------------------------------------------------------------ */

const SMALL_PRIME_LIMIT = 1000;
const SMALL_PRIMES = (() => {
  const sieve = new Uint8Array(SMALL_PRIME_LIMIT + 1).fill(1);
  sieve[0] = 0;
  sieve[1] = 0;
  for (let i = 2; i * i <= SMALL_PRIME_LIMIT; i++) {
    if (sieve[i]) for (let j = i * i; j <= SMALL_PRIME_LIMIT; j += i) sieve[j] = 0;
  }
  const primes = [];
  for (let i = 2; i <= SMALL_PRIME_LIMIT; i++) if (sieve[i]) primes.push(BigInt(i));
  return primes;
})();

const MASK64 = 0xffffffffffffffffn;

/** Deterministic SplitMix64 step used to derive reproducible Miller-Rabin bases. */
function splitmix64(state) {
  let z = (state + 0x9e3779b97f4a7c15n) & MASK64;
  z = ((z ^ (z >> 30n)) * 0xbf58476d1ce4e5b9n) & MASK64;
  z = ((z ^ (z >> 27n)) * 0x94d049bb133111ebn) & MASK64;
  return (z ^ (z >> 31n)) & MASK64;
}

/** All primes up to limit (inclusive), as BigInts. */
export function sievePrimes(limit) {
  const bound = toBigInt(limit, 'limit');
  if (bound < 2n) return [];
  if (bound > 20_000_000n) throw new RangeError('sievePrimes: limit above 20,000,000 is not supported');
  const n = Number(bound);
  const sieve = new Uint8Array(n + 1).fill(1);
  sieve[0] = 0;
  sieve[1] = 0;
  for (let i = 2; i * i <= n; i++) {
    if (sieve[i]) for (let j = i * i; j <= n; j += i) sieve[j] = 0;
  }
  const out = [];
  for (let i = 2; i <= n; i++) if (sieve[i]) out.push(BigInt(i));
  return out;
}

/** Jacobi symbol (a/n) for positive odd n. Returns -1, 0 or 1. */
export function jacobiSymbol(a, n) {
  a = toBigInt(a, 'a');
  n = toBigInt(n, 'n');
  if (n <= 0n || (n & 1n) === 0n) {
    throw new RangeError('jacobiSymbol: n must be a positive odd integer');
  }
  a = mod(a, n);
  let result = 1;
  while (a !== 0n) {
    while ((a & 1n) === 0n) {
      a >>= 1n;
      const r = n % 8n;
      if (r === 3n || r === 5n) result = -result;
    }
    [a, n] = [n, a];
    if (a % 4n === 3n && n % 4n === 3n) result = -result;
    a %= n;
  }
  return n === 1n ? result : 0;
}

/** Legendre symbol (a/p) for an odd prime p. Returns -1, 0 or 1. */
export function legendreSymbol(a, p) {
  a = toBigInt(a, 'a');
  p = toBigInt(p, 'p');
  if (p <= 2n || (p & 1n) === 0n || !isPrime(p)) {
    throw new RangeError('legendreSymbol: p must be an odd prime');
  }
  return jacobiSymbol(a, p);
}

/** Kronecker symbol (a/n) for any integer n. Returns -1, 0 or 1. */
export function kroneckerSymbol(a, n) {
  a = toBigInt(a, 'a');
  n = toBigInt(n, 'n');
  if (n === 0n) return absBig(a) === 1n ? 1 : 0;
  let result = 1;
  if (n < 0n) {
    n = -n;
    if (a < 0n) result = -result;
  }
  let twos = 0;
  while ((n & 1n) === 0n) {
    n >>= 1n;
    twos += 1;
  }
  if (twos > 0) {
    if ((a & 1n) === 0n) return 0;
    const r = mod(a, 8n);
    const twoSymbol = r === 3n || r === 5n ? -1 : 1;
    if (twos % 2 === 1) result *= twoSymbol;
  }
  if (n === 1n) return result;
  return result * jacobiSymbol(a, n);
}

/** Strong probable-prime test of n to a single base. */
export function isStrongProbablePrime(n, base) {
  n = toBigInt(n, 'n');
  base = toBigInt(base, 'base');
  if (n < 2n) return false;
  if (n === 2n) return true;
  if ((n & 1n) === 0n) return false;
  const a = mod(base, n);
  if (a === 0n) return true;
  let d = n - 1n;
  let s = 0;
  while ((d & 1n) === 0n) {
    d >>= 1n;
    s += 1;
  }
  let x = modPow(a, d, n);
  if (x === 1n || x === n - 1n) return true;
  for (let r = 1; r < s; r++) {
    x = mod(x * x, n);
    if (x === n - 1n) return true;
    if (x === 1n) return false;
  }
  return false;
}

/**
 * Miller-Rabin test of n against the supplied bases.
 * A composite n is rejected immediately when it has a small prime factor.
 */
export function millerRabin(n, bases) {
  n = toBigInt(n, 'n');
  if (n < 2n) return false;
  for (const p of SMALL_PRIMES) {
    if (n === p) return true;
    if (n % p === 0n) return false;
  }
  if (n < 1_018_081n) return true;
  for (const base of bases) {
    if (!isStrongProbablePrime(n, base)) return false;
  }
  return true;
}

/** Internal Lucas sequence U_k, V_k and Q^k modulo n. */
function lucasSequence(k, P, Q, D, n) {
  if (k === 0n) return { U: 0n, V: mod(2n, n), Qk: mod(1n, n) };
  const bits = k.toString(2);
  const inv2 = (n + 1n) / 2n;
  let U = 1n;
  let V = mod(P, n);
  let Qk = mod(Q, n);
  for (let i = 1; i < bits.length; i++) {
    const U2 = mod(U * V, n);
    const V2 = mod(V * V - 2n * Qk, n);
    Qk = mod(Qk * Qk, n);
    U = U2;
    V = V2;
    if (bits[i] === '1') {
      const U1 = mod((P * U + V) * inv2, n);
      const V1 = mod((D * U + P * V) * inv2, n);
      Qk = mod(Qk * Q, n);
      U = U1;
      V = V1;
    }
  }
  return { U, V, Qk };
}

/**
 * Baillie-PSW probable-prime test: strong base-2 Miller-Rabin plus a strong
 * Lucas test with Selfridge parameters. No composite passing it is known.
 */
export function isBailliePswProbablePrime(n) {
  n = toBigInt(n, 'n');
  if (n < 2n) return false;
  for (const p of SMALL_PRIMES) {
    if (n === p) return true;
    if (n % p === 0n) return false;
  }
  if (n < 1_018_081n) return true;
  if (isPerfectSquare(n)) return false;
  if (!isStrongProbablePrime(n, 2n)) return false;

  let D = 0n;
  for (let k = 0; ; k++) {
    const candidate = k % 2 === 0 ? BigInt(2 * k + 5) : -BigInt(2 * k + 5);
    const symbol = jacobiSymbol(candidate, n);
    if (symbol === -1) {
      D = candidate;
      break;
    }
    if (symbol === 0) {
      const g = gcd(absBig(candidate), n);
      if (g === n) continue;
      return false;
    }
  }

  const P = 1n;
  const Q = (1n - D) / 4n;
  let d = n + 1n;
  let s = 0;
  while ((d & 1n) === 0n) {
    d >>= 1n;
    s += 1;
  }
  let { U, V, Qk } = lucasSequence(d, P, Q, D, n);
  if (U === 0n || V === 0n) return true;
  for (let r = 1; r < s; r++) {
    V = mod(V * V - 2n * Qk, n);
    Qk = mod(Qk * Qk, n);
    if (V === 0n) return true;
  }
  return false;
}

const MR_DETERMINISTIC_64 = [2n, 325n, 9375n, 28178n, 450775n, 9780504n, 1795265022n];

/**
 * Primality test.
 * Deterministic for every n < 2^64 (and for smaller n by trial division),
 * Baillie-PSW strong probable prime above that range (no counterexample known).
 */
export function isPrime(n) {
  n = toBigInt(n, 'n');
  if (n < 2n) return false;
  for (const p of SMALL_PRIMES) {
    if (n === p) return true;
    if (n % p === 0n) return false;
  }
  if (n < 1_018_081n) return true;
  if (n < 18446744073709551616n) {
    for (const base of MR_DETERMINISTIC_64) {
      if (!isStrongProbablePrime(n, base)) return false;
    }
    return true;
  }
  return isBailliePswProbablePrime(n);
}

/**
 * Probable-prime test with a documented error bound: Baillie-PSW followed by
 * `iterations` Miller-Rabin passes with reproducible bases. Exact below 2^64.
 */
export function isProbablePrime(n, iterations = 20) {
  n = toBigInt(n, 'n');
  if (!Number.isSafeInteger(iterations) || iterations < 0) {
    throw new RangeError('isProbablePrime: iterations must be a non-negative integer');
  }
  if (n < 2n) return false;
  for (const p of SMALL_PRIMES) {
    if (n === p) return true;
    if (n % p === 0n) return false;
  }
  if (n < 1_018_081n) return true;
  if (n < 18446744073709551616n) return isPrime(n);
  if (!isBailliePswProbablePrime(n)) return false;
  let state = n & MASK64;
  for (let i = 0; i < iterations; i++) {
    state = splitmix64(state);
    const base = (state % (n - 3n)) + 2n;
    if (!isStrongProbablePrime(n, base)) return false;
  }
  return true;
}

/** Smallest prime strictly greater than n. */
export function nextPrime(n) {
  n = toBigInt(n, 'n');
  if (n < 2n) return 2n;
  let candidate = n + 1n;
  if ((candidate & 1n) === 0n) candidate += 1n;
  while (!isPrime(candidate)) candidate += 2n;
  return candidate;
}

/** Largest prime strictly smaller than n. */
export function prevPrime(n) {
  n = toBigInt(n, 'n');
  if (n <= 2n) throw new RangeError('prevPrime: there is no prime below 2');
  if (n === 3n) return 2n;
  let candidate = n - 1n;
  if ((candidate & 1n) === 0n) candidate -= 1n;
  while (candidate >= 2n) {
    if (isPrime(candidate)) return candidate;
    candidate -= 2n;
  }
  return 2n;
}

/** The n-th prime, one-based (nthPrime(1) = 2). */
export function nthPrime(index) {
  index = toBigInt(index, 'index');
  if (index < 1n) throw new RangeError('nthPrime: index must be at least 1');
  if (index > 1_000_000n) throw new RangeError('nthPrime: index above 1,000,000 is not supported');
  const n = Number(index);
  if (n === 1) return 2n;
  if (n === 2) return 3n;
  if (n === 3) return 5n;
  let bound = Math.ceil(n * (Math.log(n) + Math.log(Math.log(n)))) + 16;
  for (;;) {
    const primes = sievePrimes(bound);
    if (primes.length >= n) return primes[n - 1];
    bound *= 2;
  }
}

/* ------------------------------------------------------------------ *
 * 3. Factorization and arithmetic functions
 * ------------------------------------------------------------------ */

function addFactor(counts, prime) {
  counts.set(prime, (counts.get(prime) ?? 0) + 1);
}

function spendStep(budget) {
  budget.remaining -= 1;
  if (budget.remaining < 0) {
    throw new RangeError('factorize: iteration budget exceeded; the number has a large prime factor');
  }
}

/** Brent's variant of Pollard's rho with deterministic seeds and batching. */
function pollardRho(n, budget) {
  if (n % 2n === 0n) return 2n;
  if (n % 3n === 0n) return 3n;
  if (n % 5n === 0n) return 5n;
  for (let attempt = 1; ; attempt++) {
    const seed = (n & MASK64) ^ (BigInt(attempt) * 0x9e3779b97f4a7c15n);
    let y = mod(splitmix64(seed), n - 1n) + 1n;
    const c = mod(splitmix64(seed ^ 0xdeadbeefcafebaben), n - 1n) + 1n;
    const batch = 128n;
    let g = 1n;
    let r = 1n;
    let x = 0n;
    let ys = 0n;
    while (g === 1n) {
      x = y;
      for (let i = 0n; i < r; i++) {
        y = mod(y * y + c, n);
        spendStep(budget);
      }
      let k = 0n;
      let q = 1n;
      while (k < r && g === 1n) {
        ys = y;
        const limit = r - k < batch ? r - k : batch;
        for (let i = 0n; i < limit; i++) {
          y = mod(y * y + c, n);
          q = mod(q * absBig(x - y), n);
          spendStep(budget);
        }
        g = gcd(q, n);
        k += limit;
      }
      r <<= 1n;
    }
    if (g === n) {
      g = 1n;
      while (g === 1n) {
        ys = mod(ys * ys + c, n);
        g = gcd(absBig(x - ys), n);
        spendStep(budget);
      }
    }
    if (g !== n) return g;
  }
}

function factorRec(m, counts, budget) {
  if (m === 1n) return;
  if (isPrime(m)) {
    addFactor(counts, m);
    return;
  }
  const root = integerSqrt(m);
  if (root * root === m) {
    factorRec(root, counts, budget);
    factorRec(root, counts, budget);
    return;
  }
  const divisor = pollardRho(m, budget);
  factorRec(divisor, counts, budget);
  factorRec(m / divisor, counts, budget);
}

/**
 * Prime factorization of |n| as ascending [{ prime, exponent }].
 * factorize(0) throws; factorize(1) and factorize(-1) return [].
 * The optional maxSteps bound (default 5,000,000 rho iterations) protects
 * interactive callers from numbers with very large prime factors.
 */
export function factorize(n, options = {}) {
  n = toBigInt(n, 'n');
  if (n === 0n) throw new RangeError('factorize: n must be non-zero');
  const { maxSteps = 5_000_000 } = options ?? {};
  if (!Number.isSafeInteger(maxSteps) || maxSteps < 1) {
    throw new RangeError('factorize: maxSteps must be a positive safe integer');
  }
  let m = absBig(n);
  if (m === 1n) return [];
  const counts = new Map();
  for (const p of SMALL_PRIMES) {
    if (p * p > m) break;
    while (m % p === 0n) {
      addFactor(counts, p);
      m /= p;
    }
  }
  if (m > 1n) {
    if (isPrime(m)) addFactor(counts, m);
    else factorRec(m, counts, { remaining: maxSteps });
  }
  return [...counts.entries()]
    .sort((a, b) => compareBig(a[0], b[0]))
    .map(([prime, exponent]) => ({ prime, exponent }));
}

/** Render a factorization array as "2^3 · 3^2 · 5" with an optional sign. */
export function factorizationToString(factors, sign = 1n) {
  if (!Array.isArray(factors)) throw new TypeError('factorizationToString: factors must be an array');
  const s = toBigInt(sign, 'sign');
  if (factors.length === 0) return s < 0n ? '-1' : '1';
  const parts = factors.map(({ prime, exponent }) => {
    const p = toBigInt(prime, 'prime');
    if (!Number.isSafeInteger(exponent) || exponent < 1) {
      throw new RangeError('factorizationToString: exponent must be a positive integer');
    }
    return exponent === 1 ? p.toString() : `${p}^${exponent}`;
  });
  return `${s < 0n ? '-' : ''}${parts.join(' · ')}`;
}

/** Prime factorization of an integer as display text ("360 = 2^3 · 3^2 · 5"). */
export function formatFactorization(n) {
  n = toBigInt(n, 'n');
  if (n === 0n) return '0';
  if (n === 1n) return '1';
  if (n === -1n) return '-1';
  return factorizationToString(factorize(n), n < 0n ? -1n : 1n);
}

/** Positive divisors of |n| in ascending order. */
export function divisors(n) {
  n = toBigInt(n, 'n');
  if (n === 0n) throw new RangeError('divisors: n must be non-zero');
  let result = [1n];
  for (const { prime, exponent } of factorize(n)) {
    const next = [];
    let power = 1n;
    for (let e = 0; e <= exponent; e++) {
      for (const d of result) next.push(d * power);
      power *= prime;
    }
    result = next;
  }
  return result.sort(compareBig);
}

/** Positive divisors of |n| smaller than |n|. */
export function properDivisors(n) {
  n = toBigInt(n, 'n');
  if (n === 0n) throw new RangeError('properDivisors: n must be non-zero');
  const magnitude = absBig(n);
  return divisors(magnitude).filter(d => d !== magnitude);
}

/** Number of positive divisors of |n| (tau). */
export function divisorCount(n) {
  n = toBigInt(n, 'n');
  if (n === 0n) throw new RangeError('divisorCount: n must be non-zero');
  let count = 1n;
  for (const { exponent } of factorize(n)) count *= BigInt(exponent + 1);
  return count;
}

/** Sum of the k-th powers of the positive divisors of |n| (sigma_k, k >= 0). */
export function divisorSum(n, power = 1) {
  n = toBigInt(n, 'n');
  if (n === 0n) throw new RangeError('divisorSum: n must be non-zero');
  if (!Number.isSafeInteger(power) || power < 0) {
    throw new RangeError('divisorSum: power must be a non-negative integer');
  }
  const k = BigInt(power);
  let total = 1n;
  for (const { prime, exponent } of factorize(n)) {
    let term = 1n;
    let pPower = 1n;
    for (let e = 1; e <= exponent; e++) {
      pPower *= prime;
      term += pPower ** k;
    }
    total *= term;
  }
  return total;
}

/** Alias for divisorSum(n, power). */
export function sigma(n, power = 1) {
  return divisorSum(n, power);
}

/** Sum of the proper positive divisors of |n|. */
export function aliquotSum(n) {
  n = toBigInt(n, 'n');
  if (n === 0n) throw new RangeError('aliquotSum: n must be non-zero');
  return divisorSum(n) - absBig(n);
}

/** True when n equals the sum of its proper divisors. */
export function isPerfect(n) {
  n = toBigInt(n, 'n');
  if (n < 1n) throw new RangeError('isPerfect: n must be a positive integer');
  return aliquotSum(n) === n;
}

/** True when the proper divisors sum to more than n. */
export function isAbundant(n) {
  n = toBigInt(n, 'n');
  if (n < 1n) throw new RangeError('isAbundant: n must be a positive integer');
  return aliquotSum(n) > n;
}

/** True when the proper divisors sum to less than n. */
export function isDeficient(n) {
  n = toBigInt(n, 'n');
  if (n < 1n) throw new RangeError('isDeficient: n must be a positive integer');
  return aliquotSum(n) < n;
}

/** Product of the distinct prime factors of |n|. */
export function radical(n) {
  n = toBigInt(n, 'n');
  if (n === 0n) throw new RangeError('radical: n must be non-zero');
  let result = 1n;
  for (const { prime } of factorize(n)) result *= prime;
  return result;
}

/** Möbius function μ(n): -1, 0 or 1 for n >= 1. */
export function mobius(n) {
  n = toBigInt(n, 'n');
  if (n < 1n) throw new RangeError('mobius: n must be a positive integer');
  let distinct = 0;
  for (const { exponent } of factorize(n)) {
    if (exponent > 1) return 0;
    distinct += 1;
  }
  return distinct % 2 === 0 ? 1 : -1;
}

/** Euler's totient φ(n) for n >= 1. */
export function eulerPhi(n) {
  n = toBigInt(n, 'n');
  if (n < 1n) throw new RangeError('eulerPhi: n must be a positive integer');
  let result = n;
  for (const { prime } of factorize(n)) {
    result = (result / prime) * (prime - 1n);
  }
  return result;
}

/** Carmichael function λ(n) for n >= 1. */
export function carmichael(n) {
  n = toBigInt(n, 'n');
  if (n < 1n) throw new RangeError('carmichael: n must be a positive integer');
  if (n === 1n) return 1n;
  let result = 1n;
  for (const { prime, exponent } of factorize(n)) {
    let term;
    if (prime === 2n && exponent >= 3) term = 1n << BigInt(exponent - 2);
    else term = (prime - 1n) * prime ** BigInt(exponent - 1);
    result = lcm(result, term);
  }
  return result;
}

/** True when n >= 1 has no squared prime factor. */
export function isSquareFree(n) {
  n = toBigInt(n, 'n');
  if (n < 1n) throw new RangeError('isSquareFree: n must be a positive integer');
  for (const { exponent } of factorize(n)) if (exponent > 1) return false;
  return true;
}

/** Number of distinct prime factors of n >= 1. */
export function omega(n) {
  n = toBigInt(n, 'n');
  if (n < 1n) throw new RangeError('omega: n must be a positive integer');
  return factorize(n).length;
}

/** Number of prime factors of n >= 1 counted with multiplicity. */
export function bigOmega(n) {
  n = toBigInt(n, 'n');
  if (n < 1n) throw new RangeError('bigOmega: n must be a positive integer');
  let total = 0;
  for (const { exponent } of factorize(n)) total += exponent;
  return total;
}

/** Liouville function λ(n) = (-1)^Ω(n) for n >= 1. */
export function liouville(n) {
  return bigOmega(n) % 2 === 0 ? 1 : -1;
}

/** Smallest prime factor of |n| for |n| >= 2. */
export function smallestPrimeFactor(n) {
  n = absBig(toBigInt(n, 'n'));
  if (n < 2n) throw new RangeError('smallestPrimeFactor: |n| must be at least 2');
  for (const p of SMALL_PRIMES) {
    if (n % p === 0n) return p;
  }
  return factorize(n)[0].prime;
}

/** Largest prime factor of |n| for |n| >= 2. */
export function largestPrimeFactor(n) {
  n = absBig(toBigInt(n, 'n'));
  if (n < 2n) throw new RangeError('largestPrimeFactor: |n| must be at least 2');
  return factorize(n).at(-1).prime;
}

/* ------------------------------------------------------------------ *
 * 4. Modular arithmetic
 * ------------------------------------------------------------------ */

/** Modular exponentiation base^exponent mod |modulus| (negative exponents use the inverse). */
export function modPow(base, exponent, modulus) {
  base = toBigInt(base, 'base');
  exponent = toBigInt(exponent, 'exponent');
  modulus = toBigInt(modulus, 'modulus');
  if (modulus === 0n) throw new RangeError('modPow: modulus must be non-zero');
  const m = absBig(modulus);
  if (m === 1n) return 0n;
  if (exponent < 0n) {
    const inverse = tryModInverse(base, m);
    if (inverse === null) {
      throw new RangeError('modPow: a negative exponent requires a base coprime to the modulus');
    }
    return modPow(inverse, -exponent, m);
  }
  let result = 1n;
  let b = mod(base, m);
  let e = exponent;
  while (e > 0n) {
    if (e & 1n) result = mod(result * b, m);
    b = mod(b * b, m);
    e >>= 1n;
  }
  return result;
}

/** Modular inverse of a modulo m, or null when it does not exist. */
export function tryModInverse(a, m) {
  a = toBigInt(a, 'a');
  m = toBigInt(m, 'm');
  if (m === 0n) throw new RangeError('tryModInverse: modulus must be non-zero');
  const modulus = absBig(m);
  if (modulus === 1n) return null;
  const { g, x } = extendedGcd(a, modulus);
  if (g !== 1n) return null;
  return mod(x, modulus);
}

/** Modular inverse of a modulo m in [0, |m|); throws when it does not exist. */
export function modInverse(a, m) {
  a = toBigInt(a, 'a');
  m = toBigInt(m, 'm');
  if (m === 0n) throw new RangeError('modInverse: modulus must be non-zero');
  const modulus = absBig(m);
  if (modulus === 1n) throw new RangeError('modInverse: modulus must be greater than 1');
  const { g, x } = extendedGcd(a, modulus);
  if (g !== 1n) throw new RangeError(`modInverse: ${a} is not invertible modulo ${modulus}`);
  return mod(x, modulus);
}

/**
 * Generalized Chinese remainder theorem.
 * Accepts crt(residues, moduli) or crt([[residue, modulus], ...]) or
 * crt([{ residue, modulus }, ...]); returns the canonical { value, modulus }
 * with 0 <= value < modulus. Throws when the congruences are inconsistent.
 */
export function crt(residues, moduli) {
  let pairs;
  if (moduli === undefined && Array.isArray(residues)) {
    pairs = residues.map((entry, index) => {
      if (Array.isArray(entry) && entry.length === 2) {
        return [toBigInt(entry[0], `residue ${index}`), toBigInt(entry[1], `modulus ${index}`)];
      }
      if (entry && typeof entry === 'object' && 'residue' in entry && 'modulus' in entry) {
        return [toBigInt(entry.residue, `residue ${index}`), toBigInt(entry.modulus, `modulus ${index}`)];
      }
      throw new TypeError('crt: entries must be [residue, modulus] pairs or { residue, modulus } objects');
    });
  } else {
    if (!Array.isArray(residues) || !Array.isArray(moduli)) {
      throw new TypeError('crt: residues and moduli must be arrays');
    }
    if (residues.length !== moduli.length) {
      throw new RangeError('crt: residues and moduli must have the same length');
    }
    pairs = residues.map((residue, index) => [
      toBigInt(residue, `residue ${index}`),
      toBigInt(moduli[index], `modulus ${index}`),
    ]);
  }

  let value = 0n;
  let modulus = 1n;
  for (const [rawResidue, rawModulus] of pairs) {
    if (rawModulus <= 0n) throw new RangeError('crt: every modulus must be positive');
    const residue = mod(rawResidue, rawModulus);
    if (modulus === 1n) {
      value = residue;
      modulus = rawModulus;
      continue;
    }
    const g = gcd(modulus, rawModulus);
    const difference = residue - value;
    if (difference % g !== 0n) {
      throw new RangeError('crt: the congruences are inconsistent');
    }
    const reducedModulus = rawModulus / g;
    let t;
    if (reducedModulus === 1n) {
      t = 0n;
    } else {
      const inverse = modInverse(modulus / g, reducedModulus);
      t = mod((difference / g) * inverse, reducedModulus);
    }
    value += modulus * t;
    modulus *= reducedModulus;
    value = mod(value, modulus);
  }
  return { value, modulus };
}

/** Binomial coefficient C(n, k) modulo a prime p using Lucas' theorem. */
export function binomialModPrime(n, k, p) {
  n = toBigInt(n, 'n');
  k = toBigInt(k, 'k');
  p = toBigInt(p, 'p');
  if (p <= 1n || !isPrime(p)) throw new RangeError('binomialModPrime: p must be prime');
  if (n < 0n || k < 0n) throw new RangeError('binomialModPrime: n and k must be non-negative');
  let result = 1n;
  let top = n;
  let bottom = k;
  while (top > 0n || bottom > 0n) {
    const ni = top % p;
    const ki = bottom % p;
    if (ki > ni) return 0n;
    result = mod(result * binomial(ni, ki), p);
    top /= p;
    bottom /= p;
  }
  return result;
}

/** Internal Tonelli-Shanks for an odd prime p; returns one root or null. */
function tonelliShanksUnchecked(n, p) {
  n = mod(n, p);
  if (n === 0n) return 0n;
  if (p === 2n) return n;
  if (jacobiSymbol(n, p) !== 1) return null;
  if (p % 4n === 3n) return modPow(n, (p + 1n) / 4n, p);
  let q = p - 1n;
  let s = 0n;
  while ((q & 1n) === 0n) {
    q >>= 1n;
    s += 1n;
  }
  let z = 2n;
  while (jacobiSymbol(z, p) !== -1) z += 1n;
  let c = modPow(z, q, p);
  let x = modPow(n, (q + 1n) / 2n, p);
  let t = modPow(n, q, p);
  let m = s;
  while (t !== 1n) {
    let i = 1n;
    let t2 = mod(t * t, p);
    while (t2 !== 1n) {
      t2 = mod(t2 * t2, p);
      i += 1n;
      if (i >= m) return null;
    }
    const b = modPow(c, 1n << (m - i - 1n), p);
    x = mod(x * b, p);
    const b2 = mod(b * b, p);
    t = mod(t * b2, p);
    c = b2;
    m = i;
  }
  return x;
}

/** A square root of n modulo an odd prime p (Tonelli-Shanks), or null if none exists. */
export function tonelliShanks(n, p) {
  n = toBigInt(n, 'n');
  p = toBigInt(p, 'p');
  if (p <= 2n || (p & 1n) === 0n || !isPrime(p)) {
    throw new RangeError('tonelliShanks: p must be an odd prime');
  }
  return tonelliShanksUnchecked(mod(n, p), p);
}

/** All square roots of n modulo a prime p, sorted and without duplicates. */
export function modSqrtPrime(n, p) {
  n = toBigInt(n, 'n');
  p = toBigInt(p, 'p');
  if (p === 2n) return [mod(n, 2n)];
  if (p <= 2n || (p & 1n) === 0n || !isPrime(p)) {
    throw new RangeError('modSqrtPrime: p must be an odd prime');
  }
  const residue = mod(n, p);
  if (residue === 0n) return [0n];
  const root = tonelliShanksUnchecked(residue, p);
  if (root === null) return [];
  const other = p - root;
  return root < other ? [root, other] : [other, root];
}

function rootsPrimePowerOfTwo(n, exponent) {
  const modulus = 1n << BigInt(exponent);
  const residue = mod(n, modulus);
  if (exponent === 1) return [residue & 1n];
  if (exponent === 2) {
    const r = residue % 4n;
    if (r === 0n) return [0n, 2n];
    if (r === 1n) return [1n, 3n];
    return [];
  }
  if ((residue & 1n) === 1n) {
    if (residue % 8n !== 1n) return [];
    let roots = [1n, 3n, 5n, 7n];
    for (let j = 3; j < exponent; j++) {
      const nextModulus = 1n << BigInt(j + 1);
      const half = 1n << BigInt(j);
      const next = [];
      for (const root of roots) {
        if (mod(root * root - residue, nextModulus) === 0n) {
          next.push(root, root + half);
        }
      }
      roots = next;
      if (roots.length === 0) return [];
    }
    return roots.sort(compareBig);
  }
  if (residue % 4n !== 0n) return [];
  const reduced = rootsPrimePowerOfTwo(residue / 4n, exponent - 2);
  const half = 1n << BigInt(exponent - 1);
  const roots = [];
  for (const z of reduced) {
    const x = 2n * z;
    roots.push(x, x + half);
  }
  return [...new Set(roots)].sort(compareBig);
}

function multiplesBelow(step, count, modulus) {
  if (count > 1_000_000n) throw new RangeError('modSqrt: too many solutions');
  const out = [];
  for (let k = 0n; k < count; k++) out.push(mod(k * step, modulus));
  return out;
}

function rootsOddPrimePower(n, p, exponent) {
  const modulus = p ** BigInt(exponent);
  const residue = mod(n, modulus);
  let a = 0;
  let unit = residue;
  if (unit === 0n) {
    a = exponent;
  } else {
    while (a < exponent && unit % p === 0n) {
      unit /= p;
      a += 1;
    }
  }
  if (a === exponent) {
    const step = p ** BigInt(Math.ceil(exponent / 2));
    const count = p ** BigInt(Math.floor(exponent / 2));
    return multiplesBelow(step, count, modulus);
  }
  if (a % 2 === 1) return [];
  const b = a / 2;
  const k = exponent - 2 * b;
  const unitModulus = p ** BigInt(k);
  const unitResidue = unit % unitModulus;
  const firstRoot = tonelliShanksUnchecked(unitResidue % p, p);
  if (firstRoot === null) return [];
  let roots = firstRoot === 0n ? [0n] : [firstRoot, p - firstRoot];
  let currentModulus = p;
  for (let j = 1; j < k; j++) {
    const next = [];
    for (const root of roots) {
      const c = mod((root * root - unitResidue) / currentModulus, p);
      const inverse = modInverse(mod(2n * root, p), p);
      const t = mod(-c * inverse, p);
      next.push(root + t * currentModulus);
    }
    roots = next;
    currentModulus *= p;
  }
  const lift = p ** BigInt(b);
  if (lift > 1_000_000n) throw new RangeError('modSqrt: too many solutions');
  const shift = p ** BigInt(exponent - b);
  const result = [];
  for (const root of roots) {
    for (let t = 0n; t < lift; t++) {
      result.push(mod(lift * root + t * shift, modulus));
    }
  }
  return [...new Set(result)].sort(compareBig);
}

/** All square roots of n modulo m (m >= 1), sorted and without duplicates. */
export function modSqrt(n, m) {
  n = toBigInt(n, 'n');
  m = toBigInt(m, 'm');
  if (m <= 0n) throw new RangeError('modSqrt: modulus must be positive');
  if (m === 1n) return [0n];
  const residue = mod(n, m);
  let solutions = [0n];
  let currentModulus = 1n;
  for (const { prime, exponent } of factorize(m)) {
    const primePower = prime ** BigInt(exponent);
    const local = prime === 2n
      ? rootsPrimePowerOfTwo(residue % primePower, exponent)
      : rootsOddPrimePower(residue % primePower, prime, exponent);
    if (local.length === 0) return [];
    if (solutions.length * local.length > 1_000_000) {
      throw new RangeError('modSqrt: too many solutions');
    }
    const combined = [];
    for (const a of solutions) {
      for (const b of local) {
        if (currentModulus === 1n) {
          combined.push(b);
        } else {
          const inverse = modInverse(currentModulus % primePower, primePower);
          const t = mod((b - a) * inverse, primePower);
          combined.push(mod(a + currentModulus * t, currentModulus * primePower));
        }
      }
    }
    currentModulus *= primePower;
    solutions = combined;
  }
  return [...new Set(solutions)].sort(compareBig);
}

/** True when a is a quadratic residue modulo the odd prime p (0 counts as a residue). */
export function isQuadraticResidue(a, p) {
  a = toBigInt(a, 'a');
  p = toBigInt(p, 'p');
  if (p <= 2n || (p & 1n) === 0n || !isPrime(p)) {
    throw new RangeError('isQuadraticResidue: p must be an odd prime');
  }
  return legendreSymbol(a, p) !== -1;
}

/** Multiplicative order of a modulo n (a and n coprime, n > 1). */
export function multiplicativeOrder(a, n) {
  a = toBigInt(a, 'a');
  n = toBigInt(n, 'n');
  if (n <= 1n) throw new RangeError('multiplicativeOrder: modulus must be greater than 1');
  a = mod(a, n);
  if (gcd(a, n) !== 1n) {
    throw new RangeError('multiplicativeOrder: a must be coprime to the modulus');
  }
  let order = carmichael(n);
  for (const { prime } of factorize(order)) {
    while (order % prime === 0n && modPow(a, order / prime, n) === 1n) {
      order /= prime;
    }
  }
  return order;
}

/** Smallest primitive root modulo the prime p. */
export function primitiveRoot(p) {
  p = toBigInt(p, 'p');
  if (!isPrime(p)) throw new RangeError('primitiveRoot: p must be prime');
  if (p === 2n) return 1n;
  const phi = p - 1n;
  const primeFactors = factorize(phi).map(f => f.prime);
  for (let g = 2n; g < p; g++) {
    let ok = true;
    for (const q of primeFactors) {
      if (modPow(g, phi / q, p) === 1n) {
        ok = false;
        break;
      }
    }
    if (ok) return g;
  }
  throw new Error('primitiveRoot: no primitive root found');
}

/** All primitive roots modulo the prime p, sorted. */
export function primitiveRoots(p) {
  p = toBigInt(p, 'p');
  if (!isPrime(p)) throw new RangeError('primitiveRoots: p must be prime');
  if (p === 2n) return [1n];
  if (p > 1_000_000n) throw new RangeError('primitiveRoots: p above 1,000,000 is not supported');
  const generator = primitiveRoot(p);
  const phi = p - 1n;
  const roots = [];
  let power = 1n;
  const powers = new Array(Number(phi));
  for (let k = 1; k <= Number(phi); k++) {
    power = mod(power * generator, p);
    powers[k - 1] = power;
  }
  for (let k = 1n; k <= phi; k++) {
    if (gcd(k, phi) === 1n) roots.push(powers[Number(k) - 1]);
  }
  return roots.sort(compareBig);
}

/**
 * Baby-step giant-step discrete logarithm: smallest x >= 0 with base^x = target
 * (mod modulus), or null when target is not in the generated subgroup.
 */
export function discreteLog(base, target, modulus) {
  base = toBigInt(base, 'base');
  target = toBigInt(target, 'target');
  modulus = toBigInt(modulus, 'modulus');
  if (modulus <= 1n) throw new RangeError('discreteLog: modulus must be greater than 1');
  base = mod(base, modulus);
  target = mod(target, modulus);
  if (gcd(base, modulus) !== 1n) {
    throw new RangeError('discreteLog: base must be coprime to the modulus');
  }
  if (target === 1n) return 0n;
  const order = multiplicativeOrder(base, modulus);
  const root = integerSqrt(order);
  const stepCount = root * root === order ? root : root + 1n;
  if (stepCount > 1_000_000n) {
    throw new RangeError('discreteLog: modulus is too large for baby-step giant-step');
  }
  const size = Number(stepCount);
  const table = new Map();
  let current = 1n;
  for (let j = 0; j < size; j++) {
    const key = current.toString();
    if (!table.has(key)) table.set(key, BigInt(j));
    current = mod(current * base, modulus);
  }
  const inverseBase = modInverse(base, modulus);
  const giantFactor = modPow(inverseBase, stepCount, modulus);
  let gamma = target;
  let best = null;
  for (let i = 0; i <= size; i++) {
    const j = table.get(gamma.toString());
    if (j !== undefined) {
      const candidate = BigInt(i) * stepCount + j;
      if (candidate < order && (best === null || candidate < best)) best = candidate;
    }
    gamma = mod(gamma * giantFactor, modulus);
  }
  return best;
}

/**
 * Solve a*x ≡ b (mod m) for x in [0, m). Returns
 * { solvable, x0, period, solutions } with all solutions sorted.
 */
export function linearCongruence(a, b, m) {
  a = toBigInt(a, 'a');
  b = toBigInt(b, 'b');
  m = toBigInt(m, 'm');
  if (m <= 0n) throw new RangeError('linearCongruence: modulus must be positive');
  const aa = mod(a, m);
  const bb = mod(b, m);
  const g = gcd(aa, m);
  if (bb % g !== 0n) {
    return { solvable: false, x0: null, period: null, solutions: [] };
  }
  const reducedModulus = m / g;
  let x0;
  if (reducedModulus === 1n) x0 = 0n;
  else x0 = mod((bb / g) * modInverse(aa / g, reducedModulus), reducedModulus);
  if (g > 1_000_000n) throw new RangeError('linearCongruence: too many solutions');
  const solutions = [];
  for (let k = 0n; k < g; k++) solutions.push(x0 + k * reducedModulus);
  return { solvable: true, x0, period: reducedModulus, solutions };
}

/* ------------------------------------------------------------------ *
 * 5. Combinatorics and integer sequences
 * ------------------------------------------------------------------ */

function toCount(value, name, max) {
  const big = toBigInt(value, name);
  if (big < 0n) throw new RangeError(`${name} must be a non-negative integer`);
  if (big > BigInt(max)) throw new RangeError(`${name} must not exceed ${max}`);
  return Number(big);
}

function productRange(lo, hi) {
  if (lo > hi) return 1n;
  if (lo === hi) return BigInt(lo);
  if (hi - lo === 1) return BigInt(lo) * BigInt(hi);
  const mid = (lo + hi) >> 1;
  return productRange(lo, mid) * productRange(mid + 1, hi);
}

/** Exact factorial n! for 0 <= n <= 100000. */
export function factorial(n) {
  const value = toCount(n, 'n', 100000);
  return productRange(1, value);
}

/** Double factorial n!! (with (-1)!! = 0!! = 1), 0 <= n <= 100000. */
export function doubleFactorial(n) {
  const value = toBigInt(n, 'n');
  if (value < -1n) throw new RangeError('doubleFactorial: n must be at least -1');
  if (value > 100000n) throw new RangeError('doubleFactorial: n must not exceed 100000');
  if (value <= 1n) return 1n;
  const limit = Number(value);
  let result = 1n;
  for (let k = limit; k >= 2; k -= 2) result *= BigInt(k);
  return result;
}

/** Derangement number !n, the nearest integer to n!/e, for 0 <= n <= 100000. */
export function subfactorial(n) {
  const value = toCount(n, 'n', 100000);
  if (value === 0 || value === 1) return value === 0 ? 1n : 0n;
  let previous = 1n;
  let current = 0n;
  for (let k = 2; k <= value; k++) {
    const next = BigInt(k - 1) * (current + previous);
    previous = current;
    current = next;
  }
  return current;
}

/** Alias for subfactorial(n). */
export function derangements(n) {
  return subfactorial(n);
}

/**
 * Binomial coefficient C(n, k) for integer n and k.
 * Returns 0 for k < 0 or (n >= 0 and k > n); negative n uses the identity
 * C(n, k) = (-1)^k C(k - n - 1, k).
 */
export function binomial(n, k) {
  n = toBigInt(n, 'n');
  k = toBigInt(k, 'k');
  if (k < 0n) return 0n;
  if (n >= 0n) {
    if (k > n) return 0n;
    if (k > n - k) k = n - k;
    if (k > 1_000_000n) throw new RangeError('binomial: k is too large');
    let result = 1n;
    for (let i = 1n; i <= k; i++) {
      result = (result * (n - k + i)) / i;
    }
    return result;
  }
  if (k > 1_000_000n) throw new RangeError('binomial: k is too large');
  const top = k - n - 1n;
  let result = binomial(top, k);
  if (k & 1n) result = -result;
  return result;
}

/** Number of k-permutations of n: n! / (n-k)! for 0 <= k <= n. */
export function permutations(n, k) {
  n = toBigInt(n, 'n');
  k = toBigInt(k, 'k');
  if (n < 0n || k < 0n) throw new RangeError('permutations: n and k must be non-negative');
  if (k > n) return 0n;
  if (k > 1_000_000n) throw new RangeError('permutations: k is too large');
  let result = 1n;
  for (let i = 0n; i < k; i++) result *= n - i;
  return result;
}

/** Multinomial coefficient (sum parts)! / product(part!). */
export function multinomial(...parts) {
  const values = parts.map((part, index) => {
    const value = toBigInt(part, `part ${index}`);
    if (value < 0n) throw new RangeError('multinomial: parts must be non-negative');
    return value;
  });
  let remaining = values.reduce((sum, value) => sum + value, 0n);
  let result = 1n;
  for (const value of values) {
    result *= binomial(remaining, value);
    remaining -= value;
  }
  return result;
}

/** Catalan number C_n = C(2n, n) / (n + 1). */
export function catalan(n) {
  const value = toCount(n, 'n', 100000);
  const top = BigInt(2 * value);
  return binomial(top, BigInt(value)) / BigInt(value + 1);
}

function fibPair(k) {
  if (k === 0n) return [0n, 1n];
  const [a, b] = fibPair(k >> 1n);
  const c = a * (2n * b - a);
  const d = a * a + b * b;
  if (k & 1n) return [d, c + d];
  return [c, d];
}

/** Fibonacci number F_n, defined for positive and negative n. */
export function fibonacci(n) {
  n = toBigInt(n, 'n');
  const magnitude = absBig(n);
  if (magnitude > 1_000_000n) throw new RangeError('fibonacci: |n| must not exceed 1,000,000');
  const [value] = fibPair(magnitude);
  if (n < 0n && (magnitude & 1n) === 0n) return -value;
  return value;
}

/** Lucas number L_n = F_{n-1} + F_{n+1}, defined for positive and negative n. */
export function lucas(n) {
  n = toBigInt(n, 'n');
  const magnitude = absBig(n);
  if (magnitude > 1_000_000n) throw new RangeError('lucas: |n| must not exceed 1,000,000');
  const [fn, fn1] = fibPair(magnitude);
  const value = 2n * fn1 - fn;
  if (n < 0n && (magnitude & 1n) === 1n) return -value;
  return value;
}

/** Signed Stirling number of the first kind s(n, k). */
export function stirlingFirstKind(n, k) {
  const nn = toCount(n, 'n', 1000);
  const kk = toCount(k, 'k', 1000);
  if (kk > nn) return 0n;
  const row = new Array(kk + 1).fill(0n);
  row[0] = 1n;
  for (let i = 1; i <= nn; i++) {
    const upper = Math.min(i, kk);
    for (let j = upper; j >= 1; j--) {
      row[j] = row[j - 1] - BigInt(i - 1) * row[j];
    }
    row[0] = 0n;
  }
  return row[kk];
}

/** Stirling number of the second kind S(n, k). */
export function stirlingSecondKind(n, k) {
  const nn = toCount(n, 'n', 1000);
  const kk = toCount(k, 'k', 1000);
  if (kk > nn) return 0n;
  const row = new Array(kk + 1).fill(0n);
  row[0] = 1n;
  for (let i = 1; i <= nn; i++) {
    const upper = Math.min(i, kk);
    for (let j = upper; j >= 1; j--) {
      row[j] = row[j - 1] + BigInt(j) * row[j];
    }
    row[0] = 0n;
  }
  return row[kk];
}

/** Bell number B_n (Bell triangle), 0 <= n <= 2000. */
export function bell(n) {
  const nn = toCount(n, 'n', 2000);
  let row = [1n];
  for (let i = 1; i <= nn; i++) {
    const next = new Array(i + 1);
    next[0] = row[i - 1];
    for (let j = 1; j <= i; j++) next[j] = next[j - 1] + row[j - 1];
    row = next;
  }
  return row[0];
}

/** Integer partition number p(n) by Euler's pentagonal recurrence, 0 <= n <= 10000. */
export function partition(n) {
  const nn = toCount(n, 'n', 10000);
  const values = new Array(nn + 1).fill(0n);
  values[0] = 1n;
  for (let i = 1; i <= nn; i++) {
    let total = 0n;
    for (let k = 1; ; k++) {
      const g1 = (k * (3 * k - 1)) / 2;
      if (g1 > i) break;
      const sign = k % 2 === 1 ? 1n : -1n;
      total += sign * values[i - g1];
      const g2 = (k * (3 * k + 1)) / 2;
      if (g2 <= i) total += sign * values[i - g2];
    }
    values[i] = total;
  }
  return values[nn];
}

function ratNormalize(numerator, denominator) {
  let num = numerator;
  let den = denominator;
  if (den < 0n) {
    num = -num;
    den = -den;
  }
  const g = gcd(num, den);
  if (g > 1n) {
    num /= g;
    den /= g;
  }
  return { n: num, d: den };
}

function ratSubtract(a, b) {
  return ratNormalize(a.n * b.d - b.n * a.d, a.d * b.d);
}

function ratMultiplyInt(a, k) {
  return ratNormalize(a.n * k, a.d);
}

/**
 * Bernoulli number B_n as a reduced fraction { numerator, denominator },
 * using the standard convention B_1 = -1/2. Odd indices above 1 are zero.
 */
export function bernoulli(n) {
  const nn = toCount(n, 'n', 300);
  const row = [];
  for (let m = 0; m <= nn; m++) {
    row[m] = ratNormalize(1n, BigInt(m + 1));
    for (let j = m; j >= 1; j--) {
      row[j - 1] = ratMultiplyInt(ratSubtract(row[j - 1], row[j]), BigInt(j));
    }
  }
  let result = row[0];
  if (nn === 1) result = { n: -result.n, d: result.d };
  return { numerator: result.n, denominator: result.d };
}

/* ------------------------------------------------------------------ *
 * 6. Rationals, continued fractions and reconstruction
 * ------------------------------------------------------------------ */

/**
 * Parse a decimal string (or finite number) as an exact reduced fraction.
 * Accepts signs, decimal points ("0.25", ".5", "2.") and exponents ("1e-3").
 */
export function parseDecimalFraction(value) {
  if (typeof value === 'bigint') return { numerator: value, denominator: 1n };
  let text;
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new RangeError('parseDecimalFraction: value must be finite');
    text = String(value);
  } else if (typeof value === 'string') {
    text = value.trim();
  } else {
    throw new TypeError('parseDecimalFraction: expected a decimal string or finite number');
  }
  const match = /^([+-]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))(?:[eE]([+-]?\d+))?$/.exec(text);
  if (!match) throw new SyntaxError(`parseDecimalFraction: invalid decimal "${value}"`);
  const sign = match[1] === '-' ? -1n : 1n;
  const integerPart = match[2] ?? '0';
  const fractionPart = match[3] ?? match[4] ?? '';
  const exponent = match[5] ? Number(match[5]) : 0;
  if (!Number.isSafeInteger(exponent) || Math.abs(exponent) > 100000) {
    throw new RangeError('parseDecimalFraction: exponent is out of range');
  }
  let numerator = sign * BigInt(integerPart + fractionPart);
  let denominator = 1n;
  if (fractionPart.length > 0) denominator = 10n ** BigInt(fractionPart.length);
  if (exponent > 0) numerator *= 10n ** BigInt(exponent);
  else if (exponent < 0) denominator *= 10n ** BigInt(-exponent);
  return reduceFraction(numerator, denominator);
}

/** Canonical finite simple continued fraction [a0; a1, ..., ak] of a rational. */
export function continuedFraction(numerator, denominator) {
  let n = toBigInt(numerator, 'numerator');
  let d = toBigInt(denominator, 'denominator');
  if (d === 0n) throw new RangeError('continuedFraction: denominator must be non-zero');
  if (d < 0n) {
    n = -n;
    d = -d;
  }
  const terms = [];
  for (;;) {
    const quotient = floorDiv(n, d);
    terms.push(quotient);
    const remainder = n - quotient * d;
    if (remainder === 0n) break;
    n = d;
    d = remainder;
  }
  return terms;
}

/** Value of a finite continued fraction [a0; a1, ...] as a reduced fraction. */
export function fromContinuedFraction(terms) {
  if (!Array.isArray(terms) || terms.length === 0) {
    throw new RangeError('fromContinuedFraction: terms must be a non-empty array');
  }
  let pPrev2 = 0n;
  let pPrev1 = 1n;
  let qPrev2 = 1n;
  let qPrev1 = 0n;
  for (let i = 0; i < terms.length; i++) {
    const a = toBigInt(terms[i], `term ${i}`);
    const p = a * pPrev1 + pPrev2;
    const q = a * qPrev1 + qPrev2;
    pPrev2 = pPrev1;
    pPrev1 = p;
    qPrev2 = qPrev1;
    qPrev1 = q;
  }
  return reduceFraction(pPrev1, qPrev1);
}

/** All convergents of a finite continued fraction, from index 0 to the end. */
export function convergents(terms) {
  if (!Array.isArray(terms)) throw new TypeError('convergents: terms must be an array');
  const out = [];
  let pPrev2 = 0n;
  let pPrev1 = 1n;
  let qPrev2 = 1n;
  let qPrev1 = 0n;
  for (let i = 0; i < terms.length; i++) {
    const a = toBigInt(terms[i], `term ${i}`);
    const p = a * pPrev1 + pPrev2;
    const q = a * qPrev1 + qPrev2;
    pPrev2 = pPrev1;
    pPrev1 = p;
    qPrev2 = qPrev1;
    qPrev1 = q;
    out.push(reduceFraction(p, q));
  }
  return out;
}

/**
 * Closest rational to numerator/denominator with 1 <= denominator <= maxDenominator.
 * Ties are resolved in favour of the smaller denominator.
 */
export function bestRationalApproximation(numerator, denominator, maxDenominator) {
  let n = toBigInt(numerator, 'numerator');
  let d = toBigInt(denominator, 'denominator');
  const bound = toBigInt(maxDenominator, 'maxDenominator');
  if (d === 0n) throw new RangeError('bestRationalApproximation: denominator must be non-zero');
  if (bound < 1n) throw new RangeError('bestRationalApproximation: maxDenominator must be at least 1');
  if (d < 0n) {
    n = -n;
    d = -d;
  }
  const reduced = reduceFraction(n, d);
  n = reduced.numerator;
  d = reduced.denominator;
  if (d <= bound) return { numerator: n, denominator: d };

  let pPrev2 = 0n;
  let pPrev1 = 1n;
  let qPrev2 = 1n;
  let qPrev1 = 0n;
  let a = n;
  let b = d;
  for (;;) {
    const partialQuotient = floorDiv(a, b);
    const remainder = a - partialQuotient * b;
    const p = partialQuotient * pPrev1 + pPrev2;
    const q = partialQuotient * qPrev1 + qPrev2;
    if (q > bound) {
      const k = floorDiv(bound - qPrev2, qPrev1);
      const candidateNumerator = k * pPrev1 + pPrev2;
      const candidateDenominator = k * qPrev1 + qPrev2;
      const errorPrev = absBig(n * qPrev1 - d * pPrev1) * candidateDenominator;
      const errorCandidate = absBig(n * candidateDenominator - d * candidateNumerator) * qPrev1;
      if (errorCandidate < errorPrev ||
          (errorCandidate === errorPrev && candidateDenominator < qPrev1)) {
        return reduceFraction(candidateNumerator, candidateDenominator);
      }
      return reduceFraction(pPrev1, qPrev1);
    }
    pPrev2 = pPrev1;
    pPrev1 = p;
    qPrev2 = qPrev1;
    qPrev1 = q;
    if (remainder === 0n) break;
    a = b;
    b = remainder;
  }
  return reduceFraction(pPrev1, qPrev1);
}

/**
 * Reconstruct a reduced fraction p/q with |p| <= numeratorBound and
 * 1 <= q <= denominatorBound from residue = p * q^{-1} (mod modulus).
 * Returns null when no such fraction exists; the solution is unique when
 * 2 * numeratorBound * denominatorBound < modulus.
 */
export function rationalReconstruction(residue, modulus, numeratorBound, denominatorBound = numeratorBound) {
  const m = toBigInt(modulus, 'modulus');
  const N = toBigInt(numeratorBound, 'numeratorBound');
  const D = toBigInt(denominatorBound, 'denominatorBound');
  if (m <= 1n) throw new RangeError('rationalReconstruction: modulus must be greater than 1');
  if (N < 1n || D < 1n) throw new RangeError('rationalReconstruction: bounds must be positive');
  const target = mod(residue, m);
  if (target === 0n) return { numerator: 0n, denominator: 1n };
  let r0 = m;
  let r1 = target;
  let t0 = 0n;
  let t1 = 1n;
  while (absBig(r1) > N) {
    const q = r0 / r1;
    [r0, r1] = [r1, r0 - q * r1];
    [t0, t1] = [t1, t0 - q * t1];
  }
  if (r1 === 0n || absBig(t1) > D) return null;
  if (gcd(absBig(r1), absBig(t1)) !== 1n) return null;
  let numerator = r1;
  let denominator = t1;
  if (denominator < 0n) {
    numerator = -numerator;
    denominator = -denominator;
  }
  if (denominator === 0n || denominator > D || absBig(numerator) > N) return null;
  if (mod(numerator - target * denominator, m) !== 0n) return null;
  return { numerator, denominator };
}
