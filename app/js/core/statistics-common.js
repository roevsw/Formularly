/**
 * Shared helpers for the statistics engine: error type, input validation,
 * exact integer combinatorics and a small seeded PRNG.
 *
 * Pure ES module — no dependencies, no dynamic code evaluation, runs in browsers,
 * Office add-in panes, Node 20+ and offline.
 */

/** Error thrown for invalid statistical input or undefined results. */
export class StatisticsError extends Error {
  constructor(message, code = 'ESTAT') {
    super(message);
    this.name = 'StatisticsError';
    this.code = code;
  }
}

function describeValue(value) {
  if (typeof value === 'number') {
    if (Number.isNaN(value)) return 'NaN';
    if (value === Infinity) return 'Infinity';
    if (value === -Infinity) return '-Infinity';
    return String(value);
  }
  if (typeof value === 'string') return JSON.stringify(value);
  if (typeof value === 'bigint') return `${value}n`;
  if (value === null) return 'null';
  if (value === undefined) return 'undefined';
  return typeof value;
}

/** True for finite numbers of type number (integers and reals). */
export function isFiniteNumber(value) {
  return typeof value === 'number' && Number.isFinite(value);
}

/** Return `value` if it is a finite number, otherwise throw StatisticsError. */
export function assertFinite(value, name = 'value') {
  if (!isFiniteNumber(value)) {
    throw new StatisticsError(`${name} must be a finite number (received ${describeValue(value)})`, 'EINVAL');
  }
  return value;
}

/** Require a finite number strictly greater than zero. */
export function assertPositive(value, name = 'value') {
  assertFinite(value, name);
  if (!(value > 0)) throw new StatisticsError(`${name} must be greater than zero (received ${describeValue(value)})`, 'EDOMAIN');
  return value;
}

/** Require a finite number greater than or equal to zero. */
export function assertNonNegative(value, name = 'value') {
  assertFinite(value, name);
  if (value < 0) throw new StatisticsError(`${name} must be non-negative (received ${describeValue(value)})`, 'EDOMAIN');
  return value;
}

/** Require an integer (any sign). */
export function assertInteger(value, name = 'value') {
  assertFinite(value, name);
  if (!Number.isInteger(value)) throw new StatisticsError(`${name} must be an integer (received ${describeValue(value)})`, 'EINVAL');
  return value;
}

/** Require a non-negative integer. */
export function assertNonNegativeInteger(value, name = 'value') {
  assertInteger(value, name);
  if (value < 0) throw new StatisticsError(`${name} must be a non-negative integer (received ${describeValue(value)})`, 'EDOMAIN');
  return value;
}

/** Require a positive integer. */
export function assertPositiveInteger(value, name = 'value') {
  assertInteger(value, name);
  if (value < 1) throw new StatisticsError(`${name} must be a positive integer (received ${describeValue(value)})`, 'EDOMAIN');
  return value;
}

/** Require a probability in the closed interval [0, 1]. */
export function assertProbability(p, name = 'p') {
  assertFinite(p, name);
  if (p < 0 || p > 1) throw new StatisticsError(`${name} must be between 0 and 1 (received ${describeValue(p)})`, 'EDOMAIN');
  return p;
}

/**
 * Convert an array-like collection into a fresh array of finite numbers.
 * BigInt entries are converted to Number. Arrays must not be empty.
 */
export function toNumbers(values, name = 'values') {
  if (values === null || values === undefined || typeof values[Symbol.iterator] !== 'function') {
    throw new StatisticsError(`${name} must be an array of numbers`, 'EINVAL');
  }
  const out = [];
  let index = 0;
  for (const item of values) {
    let n;
    if (typeof item === 'number') n = item;
    else if (typeof item === 'bigint') n = Number(item);
    else {
      throw new StatisticsError(`${name}[${index}] must be a finite number (received ${describeValue(item)})`, 'EINVAL');
    }
    if (!Number.isFinite(n)) {
      throw new StatisticsError(`${name}[${index}] must be a finite number (received ${describeValue(item)})`, 'EINVAL');
    }
    out.push(n);
    index += 1;
  }
  if (out.length === 0) throw new StatisticsError(`${name} must contain at least one value`, 'EEMPTY');
  return out;
}

/** Validate two equal-length numeric samples and return fresh arrays. */
export function toPairs(xs, ys, minLength = 2) {
  const x = toNumbers(xs, 'x');
  const y = toNumbers(ys, 'y');
  if (x.length !== y.length) {
    throw new StatisticsError(`x and y must have the same number of values (got ${x.length} and ${y.length})`, 'ESHAPE');
  }
  if (x.length < minLength) {
    throw new StatisticsError(`at least ${minLength} data pair${minLength === 1 ? '' : 's'} required (got ${x.length})`, 'EDOMAIN');
  }
  return [x, y];
}

// ---------------------------------------------------------------------------
// Integer combinatorics
// ---------------------------------------------------------------------------

const LOG_FACTORIAL_TABLE = (() => {
  const table = new Float64Array(257);
  for (let i = 2; i <= 256; i++) table[i] = table[i - 1] + Math.log(i);
  return table;
})();

/** n! as a double; exact for n <= 22, Infinity for n > 170. */
export function factorial(n) {
  assertNonNegativeInteger(n, 'n');
  if (n > 170) return Infinity;
  let result = 1;
  for (let i = 2; i <= n; i++) result *= i;
  return result;
}

/** ln(n!) for a non-negative integer n. */
export function logFactorial(n) {
  assertNonNegativeInteger(n, 'n');
  if (n <= 256) return LOG_FACTORIAL_TABLE[n];
  // Stirling/Lanczos through logGamma keeps relative accuracy near 1e-15.
  return logGammaRef(n + 1);
}

// Late-bound reference to logGamma (set by special-functions.js) so this
// module can stay free of circular imports.
let logGammaRef = n => {
  // Stirling series fallback used only if special-functions.js was not loaded.
  if (n < 1) return Infinity;
  const x = n;
  return (x - 0.5) * Math.log(x) - x + 0.5 * Math.log(2 * Math.PI) + 1 / (12 * x);
};

/** Internal hook used by special-functions.js to supply the Lanczos logGamma. */
export function _setLogGammaReference(fn) {
  logGammaRef = fn;
}

/**
 * ln C(n, k) for integers n >= 0 and any integer k.
 * Returns -Infinity when k is outside [0, n].
 */
export function logChoose(n, k) {
  assertNonNegativeInteger(n, 'n');
  assertInteger(k, 'k');
  if (k < 0 || k > n) return -Infinity;
  k = Math.min(k, n - k);
  if (k === 0) return 0;
  if (k <= 1000) {
    // Sum of logs avoids the cancellation in lgamma(n+1) - lgamma(k+1) - lgamma(n-k+1).
    let total = 0;
    for (let i = 1; i <= k; i++) total += Math.log((n - k + i) / i);
    return total;
  }
  return logGammaRef(n + 1) - logGammaRef(k + 1) - logGammaRef(n - k + 1);
}

/**
 * Binomial coefficient n choose k.
 * Exact (via BigInt) for n <= 10000; log-space double otherwise.
 */
export function nCr(n, k) {
  assertNonNegativeInteger(n, 'n');
  assertInteger(k, 'k');
  if (k < 0 || k > n) return 0;
  k = Math.min(k, n - k);
  if (k === 0) return 1;
  if (k <= 1000 || n <= 10000) {
    let result = 1n;
    let numerator = BigInt(n) - BigInt(k) + 1n;
    let denominator = 1n;
    for (let i = 0; i < k; i++) {
      result = (result * numerator) / denominator;
      numerator += 1n;
      denominator += 1n;
    }
    return Number(result);
  }
  return Math.exp(logChoose(n, k));
}

/** Number of ordered arrangements n P k = n! / (n - k)!. */
export function nPr(n, k) {
  assertNonNegativeInteger(n, 'n');
  assertInteger(k, 'k');
  if (k < 0 || k > n) return 0;
  if (k === 0) return 1;
  if (k <= 1000 || n <= 10000) {
    let result = 1n;
    const bn = BigInt(n);
    for (let i = 0; i < k; i++) result *= bn - BigInt(i);
    return Number(result);
  }
  return Math.exp(logFactorial(n) - logFactorial(n - k));
}

// ---------------------------------------------------------------------------
// Seeded pseudo-random numbers (Mulberry32)
// ---------------------------------------------------------------------------

function hashSeed(seed) {
  if (typeof seed === 'number' && Number.isFinite(seed)) {
    return (Math.floor(seed) >>> 0) || 0x9e3779b9;
  }
  const text = String(seed ?? '');
  let hash = 2166136261 >>> 0;
  for (let i = 0; i < text.length; i++) {
    hash ^= text.charCodeAt(i);
    hash = Math.imul(hash, 16777619) >>> 0;
  }
  return hash || 0x9e3779b9;
}

/**
 * Create a deterministic generator returning values in [0, 1).
 * Accepts a numeric or string seed.
 */
export function createRng(seed = 0) {
  let state = hashSeed(seed);
  const next = () => {
    state = (state + 0x6d2b79f5) | 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  next.uint32 = () => Math.floor(next() * 4294967296) >>> 0;
  next.int = (min, max) => {
    assertInteger(min, 'min');
    assertInteger(max, 'max');
    if (max < min) throw new StatisticsError('max must be greater than or equal to min', 'EDOMAIN');
    return min + Math.floor(next() * (max - min + 1));
  };
  return next;
}
