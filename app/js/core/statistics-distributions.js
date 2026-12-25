/**
 * Probability distributions with PDF/PMF, CDF, survival function, inverse CDF,
 * moments and sampling:
 *
 *   normal, binomial, Poisson, geometric, hypergeometric, chi-square,
 *   Student t, exponential, uniform, log-normal, beta, gamma, F and
 *   negative binomial.
 *
 * Each distribution is exported both as an object (Normal, Binomial, …) with
 * methods (pdf or pmf, cdf, sf, invCdf, mean, variance, sd, mode, …) and as
 * top-level functions (normalPdf, normalCdf, …). Inverse CDFs use bracketed
 * bisection on special functions, so they are accurate to double precision
 * and never iterate blindly.
 */
import {
  StatisticsError,
  assertFinite,
  assertPositive,
  assertNonNegative,
  assertProbability,
  assertNonNegativeInteger,
  assertPositiveInteger,
  logChoose,
  logFactorial,
  nCr,
} from './statistics-common.js';
import {
  logGamma,
  logBeta,
  gammaP,
  gammaQ,
  betaI,
  standardNormalCdf,
  standardNormalInvCdf,
} from './special-functions.js';

const SQRT_2PI = Math.sqrt(2 * Math.PI);

function checkReal(x, name = 'x') {
  if (typeof x !== 'number' || Number.isNaN(x)) {
    throw new StatisticsError(`${name} must be a number (received NaN)`, 'EINVAL');
  }
  return x;
}

function clamp01(x) {
  return x < 0 ? 0 : x > 1 ? 1 : x;
}

// Solve an increasing continuous CDF f(x) = p (f(0) = 0, f(∞) = 1) by
// bisection in t = ln x, which keeps relative accuracy for very small x.
function inverseIncreasingLog(f, p, maxIter = 120) {
  let lo;
  let hi;
  if (f(1) < p) {
    lo = 0;
    hi = 1;
    let guard = 0;
    while (f(Math.exp(hi)) < p) {
      lo = hi;
      hi = hi * 2 + 1;
      if (hi > 710 || ++guard > 24) return Infinity;
    }
  } else {
    hi = 0;
    lo = -1;
    let guard = 0;
    while (f(Math.exp(lo)) > p) {
      hi = lo;
      lo *= 2;
      if (lo < -745 || ++guard > 24) return 0;
    }
  }
  for (let i = 0; i < maxIter; i++) {
    const mid = 0.5 * (lo + hi);
    if (mid === lo || mid === hi) break;
    if (f(Math.exp(mid)) < p) lo = mid;
    else hi = mid;
  }
  return Math.exp(0.5 * (lo + hi));
}

// Solve a decreasing continuous survival function g(x) = q (g(0) = 1,
// g(∞) = 0) by bisection in t = ln x.
function inverseDecreasingLog(g, q, maxIter = 120) {
  let lo;
  let hi;
  if (g(1) > q) {
    lo = 0;
    hi = 1;
    let guard = 0;
    while (g(Math.exp(hi)) > q) {
      lo = hi;
      hi = hi * 2 + 1;
      if (hi > 710 || ++guard > 24) return Infinity;
    }
  } else {
    hi = 0;
    lo = -1;
    let guard = 0;
    while (g(Math.exp(lo)) < q) {
      hi = lo;
      lo *= 2;
      if (lo < -745 || ++guard > 24) return 0;
    }
  }
  for (let i = 0; i < maxIter; i++) {
    const mid = 0.5 * (lo + hi);
    if (mid === lo || mid === hi) break;
    if (g(Math.exp(mid)) > q) lo = mid;
    else hi = mid;
  }
  return Math.exp(0.5 * (lo + hi));
}

// ---------------------------------------------------------------------------
// Normal distribution
// ---------------------------------------------------------------------------

function checkNormal(mu, sigma) {
  assertFinite(mu, 'mu');
  assertPositive(sigma, 'sigma');
}

/** Normal density N(mu, sigma²). */
export function normalPdf(x, mu = 0, sigma = 1) {
  checkNormal(mu, sigma);
  checkReal(x, 'x');
  const z = (x - mu) / sigma;
  return Math.exp(-0.5 * z * z) / (sigma * SQRT_2PI);
}

/** Normal cumulative distribution. */
export function normalCdf(x, mu = 0, sigma = 1) {
  checkNormal(mu, sigma);
  checkReal(x, 'x');
  return standardNormalCdf((x - mu) / sigma);
}

/** Normal survival function 1 − CDF, accurate in the upper tail. */
export function normalSf(x, mu = 0, sigma = 1) {
  checkNormal(mu, sigma);
  checkReal(x, 'x');
  return standardNormalCdf(-(x - mu) / sigma);
}

/** Inverse normal CDF (quantile function). */
export function normalInvCdf(p, mu = 0, sigma = 1) {
  checkNormal(mu, sigma);
  assertProbability(p, 'p');
  return mu + sigma * standardNormalInvCdf(p);
}

export const Normal = Object.freeze({
  name: 'normal',
  kind: 'continuous',
  paramNames: ['mu', 'sigma'],
  pdf: normalPdf,
  cdf: normalCdf,
  sf: normalSf,
  invCdf: normalInvCdf,
  mean: (mu = 0, sigma = 1) => (checkNormal(mu, sigma), mu),
  variance: (mu = 0, sigma = 1) => (checkNormal(mu, sigma), sigma * sigma),
  sd: (mu = 0, sigma = 1) => (checkNormal(mu, sigma), sigma),
  mode: (mu = 0, sigma = 1) => (checkNormal(mu, sigma), mu),
  median: (mu = 0, sigma = 1) => (checkNormal(mu, sigma), mu),
  skewness: (mu = 0, sigma = 1) => (checkNormal(mu, sigma), 0),
  kurtosis: (mu = 0, sigma = 1) => (checkNormal(mu, sigma), 0),
  support: (mu = 0, sigma = 1) => (checkNormal(mu, sigma), [-Infinity, Infinity]),
});

// ---------------------------------------------------------------------------
// Binomial distribution
// ---------------------------------------------------------------------------

function checkBinomial(n, p) {
  assertNonNegativeInteger(n, 'n');
  assertProbability(p, 'p');
}

/** Binomial probability mass P(X = k) for X ~ Binomial(n, p). */
export function binomialPmf(k, n, p) {
  checkBinomial(n, p);
  checkReal(k, 'k');
  if (!Number.isInteger(k) || k < 0 || k > n) return 0;
  if (p === 0) return k === 0 ? 1 : 0;
  if (p === 1) return k === n ? 1 : 0;
  const logProbability = logChoose(n, k) + k * Math.log(p) + (n - k) * Math.log1p(-p);
  return Math.exp(logProbability);
}

/** Binomial cumulative distribution P(X <= k). */
export function binomialCdf(k, n, p) {
  checkBinomial(n, p);
  checkReal(k, 'k');
  if (k < 0) return 0;
  if (k >= n) return 1;
  if (k === Infinity) return 1;
  const kk = Math.floor(k);
  if (p === 0) return 1;
  if (p === 1) return 0;
  return betaI(1 - p, n - kk, kk + 1);
}

/** Binomial survival function P(X > k). */
export function binomialSf(k, n, p) {
  checkBinomial(n, p);
  checkReal(k, 'k');
  if (k < 0) return 1;
  if (k >= n) return 0;
  if (k === Infinity) return 0;
  const kk = Math.floor(k);
  if (p === 0) return 0;
  if (p === 1) return 1;
  return betaI(p, kk + 1, n - kk);
}

/** Smallest k in [0, n] whose CDF is at least prob. */
export function binomialInvCdf(prob, n, p) {
  checkBinomial(n, p);
  assertProbability(prob, 'prob');
  if (p === 0) return 0;
  if (p === 1) return prob === 0 ? 0 : n;
  if (prob <= 0) return 0;
  if (prob >= 1) return n;
  let lo = 0;
  let hi = n;
  while (lo < hi) {
    const mid = Math.floor((lo + hi) / 2);
    if (binomialCdf(mid, n, p) >= prob) hi = mid;
    else lo = mid + 1;
  }
  return lo;
}

export const Binomial = Object.freeze({
  name: 'binomial',
  kind: 'discrete',
  paramNames: ['n', 'p'],
  pmf: binomialPmf,
  pdf: binomialPmf,
  cdf: binomialCdf,
  sf: binomialSf,
  invCdf: binomialInvCdf,
  mean: (n, p) => (checkBinomial(n, p), n * p),
  variance: (n, p) => (checkBinomial(n, p), n * p * (1 - p)),
  sd: (n, p) => (checkBinomial(n, p), Math.sqrt(n * p * (1 - p))),
  mode: (n, p) => {
    checkBinomial(n, p);
    if (p === 0) return 0;
    if (p === 1) return n;
    return Math.min(n, Math.floor((n + 1) * p));
  },
  skewness: (n, p) => {
    checkBinomial(n, p);
    const varianceValue = n * p * (1 - p);
    if (varianceValue === 0) return NaN;
    return (1 - 2 * p) / Math.sqrt(varianceValue);
  },
  kurtosis: (n, p) => {
    checkBinomial(n, p);
    const varianceValue = n * p * (1 - p);
    if (varianceValue === 0) return NaN;
    return (1 - 6 * p * (1 - p)) / varianceValue;
  },
  support: (n, p) => (checkBinomial(n, p), [0, n]),
});

// ---------------------------------------------------------------------------
// Poisson distribution
// ---------------------------------------------------------------------------

function checkPoisson(lambda) {
  assertNonNegative(lambda, 'lambda');
}

/** Poisson probability mass P(X = k) for X ~ Poisson(lambda). */
export function poissonPmf(k, lambda) {
  checkPoisson(lambda);
  checkReal(k, 'k');
  if (!Number.isInteger(k) || k < 0) return 0;
  if (lambda === 0) return k === 0 ? 1 : 0;
  return Math.exp(-lambda + k * Math.log(lambda) - logFactorial(k));
}

/** Poisson cumulative distribution P(X <= k). */
export function poissonCdf(k, lambda) {
  checkPoisson(lambda);
  checkReal(k, 'k');
  if (k < 0) return 0;
  if (k === Infinity) return 1;
  return gammaQ(Math.floor(k) + 1, lambda);
}

/** Poisson survival function P(X > k). */
export function poissonSf(k, lambda) {
  checkPoisson(lambda);
  checkReal(k, 'k');
  if (k < 0) return 1;
  if (k === Infinity) return 0;
  return gammaP(Math.floor(k) + 1, lambda);
}

/** Smallest k >= 0 whose CDF is at least prob. */
export function poissonInvCdf(prob, lambda) {
  checkPoisson(lambda);
  assertProbability(prob, 'prob');
  if (lambda === 0) return 0;
  if (prob <= 0) return 0;
  if (prob >= 1) return Infinity;
  let hi = Math.max(1, Math.ceil(lambda));
  while (poissonCdf(hi, lambda) < prob) {
    hi = hi * 2 + 1;
    if (hi > 1e15) return Infinity;
  }
  let lo = 0;
  while (lo < hi) {
    const mid = Math.floor((lo + hi) / 2);
    if (poissonCdf(mid, lambda) >= prob) hi = mid;
    else lo = mid + 1;
  }
  return lo;
}

export const Poisson = Object.freeze({
  name: 'poisson',
  kind: 'discrete',
  paramNames: ['lambda'],
  pmf: poissonPmf,
  pdf: poissonPmf,
  cdf: poissonCdf,
  sf: poissonSf,
  invCdf: poissonInvCdf,
  mean: lambda => (checkPoisson(lambda), lambda),
  variance: lambda => (checkPoisson(lambda), lambda),
  sd: lambda => (checkPoisson(lambda), Math.sqrt(lambda)),
  mode: lambda => (checkPoisson(lambda), Math.floor(lambda)),
  skewness: lambda => (checkPoisson(lambda), lambda > 0 ? 1 / Math.sqrt(lambda) : NaN),
  kurtosis: lambda => (checkPoisson(lambda), lambda > 0 ? 1 / lambda : NaN),
  support: lambda => (checkPoisson(lambda), [0, Infinity]),
});

// ---------------------------------------------------------------------------
// Geometric distribution (number of trials until the first success, k >= 1)
// ---------------------------------------------------------------------------

function checkGeometric(p) {
  assertProbability(p, 'p');
  if (!(p > 0)) throw new StatisticsError('p must be greater than zero for the geometric distribution', 'EDOMAIN');
}

/** Geometric probability mass P(X = k) = p(1 − p)^(k − 1), k = 1, 2, … */
export function geometricPmf(k, p) {
  checkGeometric(p);
  checkReal(k, 'k');
  if (!Number.isInteger(k) || k < 1) return 0;
  if (p === 1) return k === 1 ? 1 : 0;
  return Math.exp(Math.log(p) + (k - 1) * Math.log1p(-p));
}

/** Geometric cumulative distribution P(X <= k). */
export function geometricCdf(k, p) {
  checkGeometric(p);
  checkReal(k, 'k');
  if (k < 1) return 0;
  if (k === Infinity) return 1;
  if (p === 1) return 1;
  return -Math.expm1(Math.floor(k) * Math.log1p(-p));
}

/** Geometric survival function P(X > k) = (1 − p)^k. */
export function geometricSf(k, p) {
  checkGeometric(p);
  checkReal(k, 'k');
  if (k < 1) return 1;
  if (k === Infinity) return 0;
  if (p === 1) return 0;
  return Math.exp(Math.floor(k) * Math.log1p(-p));
}

/** Smallest k >= 1 whose CDF is at least prob. */
export function geometricInvCdf(prob, p) {
  checkGeometric(p);
  assertProbability(prob, 'prob');
  if (p === 1) return 1;
  if (prob <= 0) return 1;
  if (prob >= 1) return Infinity;
  const logQ = Math.log1p(-p);
  const ratio = prob <= 0.5 ? Math.log1p(-prob) / logQ : Math.log(1 - prob) / logQ;
  let k = Math.max(1, Math.ceil(ratio));
  let guard = 0;
  while (k > 1 && geometricCdf(k - 1, p) >= prob && guard++ < 4) k--;
  guard = 0;
  while (geometricCdf(k, p) < prob && guard++ < 4) k++;
  if (geometricCdf(k, p) < prob) {
    // Floating-point saturation: fall back to a binary search with a safe bound.
    let hi = Math.max(1, k);
    while (geometricCdf(hi, p) < prob && hi < 1e300) hi *= 2;
    let lo = 1;
    while (lo < hi) {
      const mid = Math.floor((lo + hi) / 2);
      if (geometricCdf(mid, p) >= prob) hi = mid;
      else lo = mid + 1;
    }
    return lo;
  }
  return k;
}

export const Geometric = Object.freeze({
  name: 'geometric',
  kind: 'discrete',
  paramNames: ['p'],
  pmf: geometricPmf,
  pdf: geometricPmf,
  cdf: geometricCdf,
  sf: geometricSf,
  invCdf: geometricInvCdf,
  mean: p => (checkGeometric(p), 1 / p),
  variance: p => (checkGeometric(p), (1 - p) / (p * p)),
  sd: p => (checkGeometric(p), Math.sqrt(1 - p) / p),
  mode: p => (checkGeometric(p), 1),
  median: p => (checkGeometric(p), p === 1 ? 1 : Math.ceil(-Math.LN2 / Math.log1p(-p))),
  skewness: p => (checkGeometric(p), p === 1 ? NaN : (2 - p) / Math.sqrt(1 - p)),
  kurtosis: p => (checkGeometric(p), p === 1 ? NaN : 6 + (p * p) / (1 - p)),
  support: p => (checkGeometric(p), [1, Infinity]),
});

// ---------------------------------------------------------------------------
// Hypergeometric distribution
// ---------------------------------------------------------------------------

function checkHypergeometric(N, K, n) {
  assertPositiveInteger(N, 'N');
  assertNonNegativeInteger(K, 'K');
  assertNonNegativeInteger(n, 'n');
  if (K > N) throw new StatisticsError(`K must not exceed N (got K = ${K}, N = ${N})`, 'EDOMAIN');
  if (n > N) throw new StatisticsError(`n must not exceed N (got n = ${n}, N = ${N})`, 'EDOMAIN');
}

function hyperSupport(N, K, n) {
  return [Math.max(0, n - (N - K)), Math.min(n, K)];
}

function hyperPmfUnchecked(k, N, K, n) {
  const [lo, hi] = hyperSupport(N, K, n);
  if (k < lo || k > hi) return 0;
  return Math.exp(logChoose(K, k) + logChoose(N - K, n - k) - logChoose(N, n));
}

function hyperLowerSum(kk, N, K, n, lo) {
  let term = hyperPmfUnchecked(lo, N, K, n);
  let total = term;
  for (let j = lo; j < kk; j++) {
    term *= ((K - j) * (n - j)) / ((j + 1) * (N - K - n + j + 1));
    total += term;
  }
  return total;
}

function hyperUpperSum(kk, N, K, n, hi) {
  let term = hyperPmfUnchecked(hi, N, K, n);
  let total = term;
  for (let j = hi; j > kk + 1; j--) {
    term *= (j * (N - K - n + j)) / ((K - j + 1) * (n - j + 1));
    total += term;
  }
  return total;
}

/** Hypergeometric probability mass: k successes in n draws from N items with K successes. */
export function hypergeometricPmf(k, N, K, n) {
  checkHypergeometric(N, K, n);
  checkReal(k, 'k');
  if (!Number.isInteger(k)) return 0;
  return hyperPmfUnchecked(k, N, K, n);
}

/** Hypergeometric cumulative distribution P(X <= k). */
export function hypergeometricCdf(k, N, K, n) {
  checkHypergeometric(N, K, n);
  checkReal(k, 'k');
  const [lo, hi] = hyperSupport(N, K, n);
  if (k < lo) return 0;
  if (k >= hi) return 1;
  if (k === Infinity) return 1;
  const kk = Math.floor(k);
  if (kk <= (lo + hi) / 2) return clamp01(hyperLowerSum(kk, N, K, n, lo));
  return clamp01(1 - hyperUpperSum(kk, N, K, n, hi));
}

/** Hypergeometric survival function P(X > k). */
export function hypergeometricSf(k, N, K, n) {
  checkHypergeometric(N, K, n);
  checkReal(k, 'k');
  const [lo, hi] = hyperSupport(N, K, n);
  if (k < lo) return 1;
  if (k >= hi) return 0;
  const kk = Math.floor(k);
  if (kk >= (lo + hi) / 2) return clamp01(hyperUpperSum(kk, N, K, n, hi));
  return clamp01(1 - hyperLowerSum(kk, N, K, n, lo));
}

/** Smallest k in the support whose CDF is at least prob. */
export function hypergeometricInvCdf(prob, N, K, n) {
  checkHypergeometric(N, K, n);
  assertProbability(prob, 'prob');
  const [lo, hi] = hyperSupport(N, K, n);
  if (prob <= 0) return lo;
  if (prob >= 1) return hi;
  let left = lo;
  let right = hi;
  while (left < right) {
    const mid = Math.floor((left + right) / 2);
    if (hypergeometricCdf(mid, N, K, n) >= prob) right = mid;
    else left = mid + 1;
  }
  return left;
}

export const Hypergeometric = Object.freeze({
  name: 'hypergeometric',
  kind: 'discrete',
  paramNames: ['N', 'K', 'n'],
  pmf: hypergeometricPmf,
  pdf: hypergeometricPmf,
  cdf: hypergeometricCdf,
  sf: hypergeometricSf,
  invCdf: hypergeometricInvCdf,
  mean: (N, K, n) => (checkHypergeometric(N, K, n), (n * K) / N),
  variance: (N, K, n) => {
    checkHypergeometric(N, K, n);
    if (N === 1) return 0;
    const p = K / N;
    return (n * p * (1 - p) * (N - n)) / (N - 1);
  },
  sd: (N, K, n) => {
    checkHypergeometric(N, K, n);
    if (N === 1) return 0;
    const p = K / N;
    return Math.sqrt((n * p * (1 - p) * (N - n)) / (N - 1));
  },
  mode: (N, K, n) => {
    checkHypergeometric(N, K, n);
    const [lo, hi] = hyperSupport(N, K, n);
    return Math.max(lo, Math.min(hi, Math.floor(((n + 1) * (K + 1)) / (N + 2))));
  },
  skewness: (N, K, n) => {
    checkHypergeometric(N, K, n);
    const varianceValue = N === 1 ? 0 : (n * (K / N) * (1 - K / N) * (N - n)) / (N - 1);
    if (varianceValue === 0 || N <= 2) return NaN;
    return ((N - 2 * K) * Math.sqrt(N - 1) * (N - 2 * n)) / (Math.sqrt(n * K * (N - K) * (N - n)) * (N - 2));
  },
  kurtosis: (N, K, n) => {
    checkHypergeometric(N, K, n);
    const p = K / N;
    const r = p * (1 - p);
    if (r === 0 || n === 0 || n === N || N <= 3) return NaN;
    const c = N * N * N - 5 * N * N * n - N * N + 5 * N * n * n + 6 * N * n - 6 * n * n;
    const numerator = -6 * c * r + (N - 1) * (N * N - 6 * N * n + N + 6 * n * n);
    const denominator = n * r * (N - n) * (N - 2) * (N - 3);
    return numerator / denominator;
  },
  support: (N, K, n) => (checkHypergeometric(N, K, n), hyperSupport(N, K, n)),
});

// ---------------------------------------------------------------------------
// Chi-square distribution
// ---------------------------------------------------------------------------

function checkDf(df, name = 'df') {
  assertPositive(df, name);
}

/** Chi-square density with df degrees of freedom. */
export function chiSquarePdf(x, df) {
  checkDf(df);
  checkReal(x, 'x');
  if (x < 0) return 0;
  if (x === Infinity) return 0;
  const half = df / 2;
  if (x === 0) {
    if (df > 2) return 0;
    if (df === 2) return 0.5;
    return Infinity;
  }
  return Math.exp((half - 1) * Math.log(x) - x / 2 - half * Math.LN2 - logGamma(half));
}

/** Chi-square cumulative distribution. */
export function chiSquareCdf(x, df) {
  checkDf(df);
  checkReal(x, 'x');
  if (x <= 0) return 0;
  if (x === Infinity) return 1;
  return gammaP(df / 2, x / 2);
}

/** Chi-square survival function. */
export function chiSquareSf(x, df) {
  checkDf(df);
  checkReal(x, 'x');
  if (x <= 0) return 1;
  if (x === Infinity) return 0;
  return gammaQ(df / 2, x / 2);
}

/** Inverse chi-square CDF (quantile). */
export function chiSquareInvCdf(p, df) {
  checkDf(df);
  assertProbability(p, 'p');
  if (p <= 0) return 0;
  if (p >= 1) return Infinity;
  const half = df / 2;
  if (p <= 0.5) return 2 * inverseIncreasingLog(t => gammaP(half, t), p);
  return 2 * inverseDecreasingLog(t => gammaQ(half, t), 1 - p);
}

export const ChiSquare = Object.freeze({
  name: 'chiSquare',
  kind: 'continuous',
  paramNames: ['df'],
  pdf: chiSquarePdf,
  cdf: chiSquareCdf,
  sf: chiSquareSf,
  invCdf: chiSquareInvCdf,
  mean: df => (checkDf(df), df),
  variance: df => (checkDf(df), 2 * df),
  sd: df => (checkDf(df), Math.sqrt(2 * df)),
  mode: df => (checkDf(df), Math.max(df - 2, 0)),
  skewness: df => (checkDf(df), Math.sqrt(8 / df)),
  kurtosis: df => (checkDf(df), 12 / df),
  support: df => (checkDf(df), [0, Infinity]),
});

// ---------------------------------------------------------------------------
// Student t distribution
// ---------------------------------------------------------------------------

function checkStudentT(df) {
  assertPositive(df, 'df');
}

/** Student t density with df degrees of freedom. */
export function studentTPdf(x, df) {
  checkStudentT(df);
  checkReal(x, 'x');
  if (x === Infinity || x === -Infinity) return 0;
  const x2 = x * x;
  if (!Number.isFinite(x2)) return 0;
  const logConstant = logGamma((df + 1) / 2) - logGamma(df / 2) - 0.5 * Math.log(df * Math.PI);
  return Math.exp(logConstant - ((df + 1) / 2) * Math.log1p(x2 / df));
}

/** Student t cumulative distribution. */
export function studentTCdf(x, df) {
  checkStudentT(df);
  checkReal(x, 'x');
  if (x === -Infinity) return 0;
  if (x === Infinity) return 1;
  if (x === 0) return 0.5;
  const x2 = x * x;
  const t = Number.isFinite(x2) ? df / (df + x2) : 0;
  const ib = betaI(t, df / 2, 0.5);
  return x > 0 ? 1 - 0.5 * ib : 0.5 * ib;
}

/** Student t survival function. */
export function studentTSf(x, df) {
  checkStudentT(df);
  checkReal(x, 'x');
  if (x === -Infinity) return 1;
  if (x === Infinity) return 0;
  if (x === 0) return 0.5;
  const x2 = x * x;
  const t = Number.isFinite(x2) ? df / (df + x2) : 0;
  const ib = betaI(t, df / 2, 0.5);
  return x > 0 ? 0.5 * ib : 1 - 0.5 * ib;
}

/** Inverse Student t CDF (quantile). */
export function studentTInvCdf(p, df) {
  checkStudentT(df);
  assertProbability(p, 'p');
  if (p === 0) return -Infinity;
  if (p === 1) return Infinity;
  if (p === 0.5) return 0;
  if (p > 0.5) return -studentTInvCdf(1 - p, df);
  const y = inverseDecreasingLog(t => {
    const t2 = t * t;
    if (!Number.isFinite(t2)) return 0;
    return 0.5 * betaI(df / (df + t2), df / 2, 0.5);
  }, p);
  return -y;
}

export const StudentT = Object.freeze({
  name: 'studentT',
  kind: 'continuous',
  paramNames: ['df'],
  pdf: studentTPdf,
  cdf: studentTCdf,
  sf: studentTSf,
  invCdf: studentTInvCdf,
  mean: df => (checkStudentT(df), df > 1 ? 0 : NaN),
  variance: df => {
    checkStudentT(df);
    if (df > 2) return df / (df - 2);
    if (df === 2) return Infinity;
    return NaN;
  },
  sd: df => {
    checkStudentT(df);
    if (df > 2) return Math.sqrt(df / (df - 2));
    if (df === 2) return Infinity;
    return NaN;
  },
  mode: df => (checkStudentT(df), 0),
  median: df => (checkStudentT(df), 0),
  skewness: df => (checkStudentT(df), df > 3 ? 0 : NaN),
  kurtosis: df => (checkStudentT(df), df > 4 ? 6 / (df - 4) : NaN),
  support: df => (checkStudentT(df), [-Infinity, Infinity]),
});

// ---------------------------------------------------------------------------
// Exponential distribution (rate parameter λ)
// ---------------------------------------------------------------------------

function checkRate(rate) {
  assertPositive(rate, 'rate');
}

/** Exponential density with rate λ. */
export function exponentialPdf(x, rate) {
  checkRate(rate);
  checkReal(x, 'x');
  if (x < 0 || x === Infinity) return 0;
  return rate * Math.exp(-rate * x);
}

/** Exponential cumulative distribution 1 − e^(−λx). */
export function exponentialCdf(x, rate) {
  checkRate(rate);
  checkReal(x, 'x');
  if (x <= 0) return 0;
  if (x === Infinity) return 1;
  return -Math.expm1(-rate * x);
}

/** Exponential survival function e^(−λx). */
export function exponentialSf(x, rate) {
  checkRate(rate);
  checkReal(x, 'x');
  if (x <= 0) return 1;
  if (x === Infinity) return 0;
  return Math.exp(-rate * x);
}

/** Inverse exponential CDF. */
export function exponentialInvCdf(p, rate) {
  checkRate(rate);
  assertProbability(p, 'p');
  if (p <= 0) return 0;
  if (p >= 1) return Infinity;
  return p <= 0.5 ? -Math.log1p(-p) / rate : -Math.log(1 - p) / rate;
}

export const Exponential = Object.freeze({
  name: 'exponential',
  kind: 'continuous',
  paramNames: ['rate'],
  pdf: exponentialPdf,
  cdf: exponentialCdf,
  sf: exponentialSf,
  invCdf: exponentialInvCdf,
  mean: rate => (checkRate(rate), 1 / rate),
  variance: rate => (checkRate(rate), 1 / (rate * rate)),
  sd: rate => (checkRate(rate), 1 / rate),
  mode: rate => (checkRate(rate), 0),
  median: rate => (checkRate(rate), Math.LN2 / rate),
  skewness: rate => (checkRate(rate), 2),
  kurtosis: rate => (checkRate(rate), 6),
  support: rate => (checkRate(rate), [0, Infinity]),
});

// ---------------------------------------------------------------------------
// Continuous uniform distribution
// ---------------------------------------------------------------------------

function checkUniform(a, b) {
  assertFinite(a, 'a');
  assertFinite(b, 'b');
  if (!(b > a)) throw new StatisticsError(`b must be greater than a (got a = ${a}, b = ${b})`, 'EDOMAIN');
}

/** Uniform density on [a, b]. */
export function uniformPdf(x, a = 0, b = 1) {
  checkUniform(a, b);
  checkReal(x, 'x');
  if (x < a || x > b) return 0;
  return 1 / (b - a);
}

/** Uniform cumulative distribution on [a, b]. */
export function uniformCdf(x, a = 0, b = 1) {
  checkUniform(a, b);
  checkReal(x, 'x');
  if (x <= a) return 0;
  if (x >= b) return 1;
  return (x - a) / (b - a);
}

/** Uniform survival function on [a, b]. */
export function uniformSf(x, a = 0, b = 1) {
  checkUniform(a, b);
  checkReal(x, 'x');
  if (x <= a) return 1;
  if (x >= b) return 0;
  return (b - x) / (b - a);
}

/** Inverse uniform CDF. */
export function uniformInvCdf(p, a = 0, b = 1) {
  checkUniform(a, b);
  assertProbability(p, 'p');
  return a + p * (b - a);
}

export const Uniform = Object.freeze({
  name: 'uniform',
  kind: 'continuous',
  paramNames: ['a', 'b'],
  pdf: uniformPdf,
  cdf: uniformCdf,
  sf: uniformSf,
  invCdf: uniformInvCdf,
  mean: (a = 0, b = 1) => (checkUniform(a, b), (a + b) / 2),
  variance: (a = 0, b = 1) => (checkUniform(a, b), ((b - a) * (b - a)) / 12),
  sd: (a = 0, b = 1) => (checkUniform(a, b), (b - a) / Math.sqrt(12)),
  mode: (a = 0, b = 1) => (checkUniform(a, b), (a + b) / 2),
  median: (a = 0, b = 1) => (checkUniform(a, b), (a + b) / 2),
  skewness: (a = 0, b = 1) => (checkUniform(a, b), 0),
  kurtosis: (a = 0, b = 1) => (checkUniform(a, b), -6 / 5),
  support: (a = 0, b = 1) => (checkUniform(a, b), [a, b]),
});

// ---------------------------------------------------------------------------
// Log-normal distribution (parameters of the underlying normal)
// ---------------------------------------------------------------------------

function checkLogNormal(mu, sigma) {
  assertFinite(mu, 'mu');
  assertPositive(sigma, 'sigma');
}

/** Log-normal density with underlying normal parameters mu and sigma. */
export function logNormalPdf(x, mu, sigma) {
  checkLogNormal(mu, sigma);
  checkReal(x, 'x');
  if (x <= 0 || x === Infinity) return 0;
  const z = (Math.log(x) - mu) / sigma;
  return Math.exp(-0.5 * z * z) / (x * sigma * SQRT_2PI);
}

/** Log-normal cumulative distribution. */
export function logNormalCdf(x, mu, sigma) {
  checkLogNormal(mu, sigma);
  checkReal(x, 'x');
  if (x <= 0) return 0;
  if (x === Infinity) return 1;
  return standardNormalCdf((Math.log(x) - mu) / sigma);
}

/** Log-normal survival function. */
export function logNormalSf(x, mu, sigma) {
  checkLogNormal(mu, sigma);
  checkReal(x, 'x');
  if (x <= 0) return 1;
  if (x === Infinity) return 0;
  return standardNormalCdf(-(Math.log(x) - mu) / sigma);
}

/** Inverse log-normal CDF. */
export function logNormalInvCdf(p, mu, sigma) {
  checkLogNormal(mu, sigma);
  assertProbability(p, 'p');
  if (p <= 0) return 0;
  if (p >= 1) return Infinity;
  return Math.exp(mu + sigma * standardNormalInvCdf(p));
}

export const LogNormal = Object.freeze({
  name: 'logNormal',
  kind: 'continuous',
  paramNames: ['mu', 'sigma'],
  pdf: logNormalPdf,
  cdf: logNormalCdf,
  sf: logNormalSf,
  invCdf: logNormalInvCdf,
  mean: (mu, sigma) => (checkLogNormal(mu, sigma), Math.exp(mu + (sigma * sigma) / 2)),
  variance: (mu, sigma) => {
    checkLogNormal(mu, sigma);
    const s2 = sigma * sigma;
    return Math.expm1(s2) * Math.exp(2 * mu + s2);
  },
  sd: (mu, sigma) => {
    checkLogNormal(mu, sigma);
    const s2 = sigma * sigma;
    return Math.sqrt(Math.expm1(s2)) * Math.exp(mu + s2 / 2);
  },
  mode: (mu, sigma) => (checkLogNormal(mu, sigma), Math.exp(mu - sigma * sigma)),
  median: (mu, sigma) => (checkLogNormal(mu, sigma), Math.exp(mu)),
  skewness: (mu, sigma) => {
    checkLogNormal(mu, sigma);
    const s2 = sigma * sigma;
    return (Math.exp(s2) + 2) * Math.sqrt(Math.expm1(s2));
  },
  kurtosis: (mu, sigma) => {
    checkLogNormal(mu, sigma);
    const s2 = sigma * sigma;
    return Math.exp(4 * s2) + 2 * Math.exp(3 * s2) + 3 * Math.exp(2 * s2) - 6;
  },
  support: (mu, sigma) => (checkLogNormal(mu, sigma), [0, Infinity]),
});

// ---------------------------------------------------------------------------
// Beta distribution
// ---------------------------------------------------------------------------

function checkBeta(a, b) {
  assertPositive(a, 'a');
  assertPositive(b, 'b');
}

/** Beta density on [0, 1] with shape parameters a and b. */
export function betaPdf(x, a, b) {
  checkBeta(a, b);
  checkReal(x, 'x');
  if (x < 0 || x > 1) return 0;
  if (x === 0) {
    if (a > 1) return 0;
    if (a === 1) return b;
    return Infinity;
  }
  if (x === 1) {
    if (b > 1) return 0;
    if (b === 1) return a;
    return Infinity;
  }
  return Math.exp((a - 1) * Math.log(x) + (b - 1) * Math.log1p(-x) - logBeta(a, b));
}

/** Beta cumulative distribution. */
export function betaCdf(x, a, b) {
  checkBeta(a, b);
  checkReal(x, 'x');
  return betaI(x, a, b);
}

/** Beta survival function. */
export function betaSf(x, a, b) {
  checkBeta(a, b);
  checkReal(x, 'x');
  if (x <= 0) return 1;
  if (x >= 1) return 0;
  return betaI(1 - x, b, a);
}

function inverseBetaI(a, b, p) {
  if (p <= 0) return 0;
  if (p >= 1) return 1;
  if (p > 0.5) return 1 - inverseBetaI(b, a, 1 - p);
  // Solve I_x(a, b) = p for p <= 0.5 by bisecting t = ln x.
  let tLo = -1;
  let guard = 0;
  while (betaI(Math.exp(tLo), a, b) > p) {
    tLo *= 2;
    if (tLo < -745 || ++guard > 24) return 0;
  }
  let tHi = 0;
  for (let i = 0; i < 120; i++) {
    const mid = 0.5 * (tLo + tHi);
    if (betaI(Math.exp(mid), a, b) < p) tLo = mid;
    else tHi = mid;
  }
  return Math.exp(0.5 * (tLo + tHi));
}

/** Inverse beta CDF. */
export function betaInvCdf(p, a, b) {
  checkBeta(a, b);
  assertProbability(p, 'p');
  return inverseBetaI(a, b, p);
}

export const Beta = Object.freeze({
  name: 'beta',
  kind: 'continuous',
  paramNames: ['a', 'b'],
  pdf: betaPdf,
  cdf: betaCdf,
  sf: betaSf,
  invCdf: betaInvCdf,
  mean: (a, b) => (checkBeta(a, b), a / (a + b)),
  variance: (a, b) => {
    checkBeta(a, b);
    const s = a + b;
    return (a * b) / (s * s * (s + 1));
  },
  sd: (a, b) => {
    checkBeta(a, b);
    const s = a + b;
    return Math.sqrt((a * b) / (s * s * (s + 1)));
  },
  mode: (a, b) => {
    checkBeta(a, b);
    if (a > 1 && b > 1) return (a - 1) / (a + b - 2);
    if (a <= 1 && b <= 1) return NaN;
    return a <= 1 ? 0 : 1;
  },
  skewness: (a, b) => {
    checkBeta(a, b);
    const s = a + b;
    return (2 * (b - a) * Math.sqrt(s + 1)) / ((s + 2) * Math.sqrt(a * b));
  },
  kurtosis: (a, b) => {
    checkBeta(a, b);
    const s = a + b;
    return (
      (6 * ((a - b) * (a - b) * (s + 1) - a * b * (s + 2))) /
      (a * b * (s + 2) * (s + 3))
    );
  },
  support: (a, b) => (checkBeta(a, b), [0, 1]),
});

// ---------------------------------------------------------------------------
// Gamma distribution (shape α, rate β)
// ---------------------------------------------------------------------------

function checkGammaParams(shape, rate) {
  assertPositive(shape, 'shape');
  assertPositive(rate, 'rate');
}

/** Gamma density with shape α and rate β. */
export function gammaPdf(x, shape, rate) {
  checkGammaParams(shape, rate);
  checkReal(x, 'x');
  if (x < 0 || x === Infinity) return 0;
  if (x === 0) {
    if (shape > 1) return 0;
    if (shape === 1) return rate;
    return Infinity;
  }
  return Math.exp(shape * Math.log(rate) + (shape - 1) * Math.log(x) - rate * x - logGamma(shape));
}

/** Gamma cumulative distribution. */
export function gammaCdf(x, shape, rate) {
  checkGammaParams(shape, rate);
  checkReal(x, 'x');
  if (x <= 0) return 0;
  if (x === Infinity) return 1;
  return gammaP(shape, rate * x);
}

/** Gamma survival function. */
export function gammaSf(x, shape, rate) {
  checkGammaParams(shape, rate);
  checkReal(x, 'x');
  if (x <= 0) return 1;
  if (x === Infinity) return 0;
  return gammaQ(shape, rate * x);
}

/** Inverse gamma CDF. */
export function gammaInvCdf(p, shape, rate) {
  checkGammaParams(shape, rate);
  assertProbability(p, 'p');
  if (p <= 0) return 0;
  if (p >= 1) return Infinity;
  const t =
    p <= 0.5
      ? inverseIncreasingLog(u => gammaP(shape, u), p)
      : inverseDecreasingLog(u => gammaQ(shape, u), 1 - p);
  return t / rate;
}

export const Gamma = Object.freeze({
  name: 'gamma',
  kind: 'continuous',
  paramNames: ['shape', 'rate'],
  pdf: gammaPdf,
  cdf: gammaCdf,
  sf: gammaSf,
  invCdf: gammaInvCdf,
  mean: (shape, rate) => (checkGammaParams(shape, rate), shape / rate),
  variance: (shape, rate) => (checkGammaParams(shape, rate), shape / (rate * rate)),
  sd: (shape, rate) => (checkGammaParams(shape, rate), Math.sqrt(shape) / rate),
  mode: (shape, rate) => (checkGammaParams(shape, rate), shape >= 1 ? (shape - 1) / rate : 0),
  skewness: (shape, rate) => (checkGammaParams(shape, rate), 2 / Math.sqrt(shape)),
  kurtosis: (shape, rate) => (checkGammaParams(shape, rate), 6 / shape),
  support: (shape, rate) => (checkGammaParams(shape, rate), [0, Infinity]),
});

// ---------------------------------------------------------------------------
// F distribution
// ---------------------------------------------------------------------------

function checkF(df1, df2) {
  assertPositive(df1, 'df1');
  assertPositive(df2, 'df2');
}

/** F density with numerator df1 and denominator df2 degrees of freedom. */
export function fPdf(x, df1, df2) {
  checkF(df1, df2);
  checkReal(x, 'x');
  if (x <= 0 || x === Infinity) return 0;
  // log(df1·x + df2) computed with a log-sum-exp so large x cannot overflow.
  const logD1x = Math.log(df1) + Math.log(x);
  const logD2 = Math.log(df2);
  const top = Math.max(logD1x, logD2);
  const logSum = top + Math.log(Math.exp(logD1x - top) + Math.exp(logD2 - top));
  const logValue =
    0.5 * df1 * Math.log(df1) +
    0.5 * df2 * logD2 +
    (0.5 * df1 - 1) * Math.log(x) -
    0.5 * (df1 + df2) * logSum -
    logBeta(df1 / 2, df2 / 2);
  return Math.exp(logValue);
}

// Return [x / (x + df2/df1), (df2/df1) / (x + df2/df1)] without overflow.
function fSplit(x, df1, df2) {
  const logX = Math.log(x);
  const logRatio = Math.log(df2) - Math.log(df1);
  const top = Math.max(logX, logRatio);
  const logSum = top + Math.log(Math.exp(logX - top) + Math.exp(logRatio - top));
  return [Math.exp(logX - logSum), Math.exp(logRatio - logSum)];
}

/** F cumulative distribution. */
export function fCdf(x, df1, df2) {
  checkF(df1, df2);
  checkReal(x, 'x');
  if (x <= 0) return 0;
  if (x === Infinity) return 1;
  const [ratio] = fSplit(x, df1, df2);
  return betaI(ratio, df1 / 2, df2 / 2);
}

/** F survival function. */
export function fSf(x, df1, df2) {
  checkF(df1, df2);
  checkReal(x, 'x');
  if (x <= 0) return 1;
  if (x === Infinity) return 0;
  const [, ratio] = fSplit(x, df1, df2);
  return betaI(ratio, df2 / 2, df1 / 2);
}

/** Inverse F CDF. */
export function fInvCdf(p, df1, df2) {
  checkF(df1, df2);
  assertProbability(p, 'p');
  if (p <= 0) return 0;
  if (p >= 1) return Infinity;
  if (p > 0.5) return 1 / fInvCdf(1 - p, df2, df1);
  return inverseIncreasingLog(x => fCdf(x, df1, df2), p);
}

export const F = Object.freeze({
  name: 'f',
  kind: 'continuous',
  paramNames: ['df1', 'df2'],
  pdf: fPdf,
  cdf: fCdf,
  sf: fSf,
  invCdf: fInvCdf,
  mean: (df1, df2) => (checkF(df1, df2), df2 > 2 ? df2 / (df2 - 2) : Infinity),
  variance: (df1, df2) => {
    checkF(df1, df2);
    if (df2 > 4) return (2 * df2 * df2 * (df1 + df2 - 2)) / (df1 * (df2 - 2) * (df2 - 2) * (df2 - 4));
    return df2 > 2 ? Infinity : NaN;
  },
  sd: (df1, df2) => {
    checkF(df1, df2);
    if (df2 > 4) {
      return Math.sqrt((2 * df2 * df2 * (df1 + df2 - 2)) / (df1 * (df2 - 2) * (df2 - 2) * (df2 - 4)));
    }
    return df2 > 2 ? Infinity : NaN;
  },
  mode: (df1, df2) => {
    checkF(df1, df2);
    if (df1 > 2) return ((df1 - 2) / df1) * (df2 / (df2 + 2));
    return 0;
  },
  skewness: (df1, df2) => {
    checkF(df1, df2);
    if (df2 <= 6) return NaN;
    return ((2 * df1 + df2 - 2) * Math.sqrt(8 * (df2 - 4))) / ((df2 - 6) * Math.sqrt(df1 * (df1 + df2 - 2)));
  },
  kurtosis: (df1, df2) => {
    checkF(df1, df2);
    if (df2 <= 8) return NaN;
    return (
      (12 * (df1 * (5 * df2 - 22) * (df1 + df2 - 2) + (df2 - 4) * (df2 - 2) * (df2 - 2))) /
      (df1 * (df2 - 6) * (df2 - 8) * (df1 + df2 - 2))
    );
  },
  support: (df1, df2) => (checkF(df1, df2), [0, Infinity]),
});

// ---------------------------------------------------------------------------
// Negative binomial distribution (number of failures before r successes)
// ---------------------------------------------------------------------------

function checkNegativeBinomial(r, p) {
  assertPositive(r, 'r');
  assertProbability(p, 'p');
  if (!(p > 0)) throw new StatisticsError('p must be greater than zero for the negative binomial distribution', 'EDOMAIN');
}

/** Negative binomial probability mass for k failures before the r-th success. */
export function negativeBinomialPmf(k, r, p) {
  checkNegativeBinomial(r, p);
  checkReal(k, 'k');
  if (!Number.isInteger(k) || k < 0) return 0;
  if (p === 1) return k === 0 ? 1 : 0;
  if (r === 1) return p * Math.exp(k * Math.log1p(-p));
  if (Number.isInteger(r) && k <= 1000 && k + r <= 10000) {
    // Integer shape: exact binomial coefficient keeps small values exact.
    return nCr(k + r - 1, k) * Math.pow(p, r) * Math.pow(1 - p, k);
  }
  const logProbability =
    logGamma(k + r) - logGamma(r) - logFactorial(k) + r * Math.log(p) + k * Math.log1p(-p);
  return Math.exp(logProbability);
}

/** Negative binomial cumulative distribution P(X <= k). */
export function negativeBinomialCdf(k, r, p) {
  checkNegativeBinomial(r, p);
  checkReal(k, 'k');
  if (k < 0) return 0;
  if (k === Infinity) return 1;
  if (p === 1) return 1;
  return betaI(p, r, Math.floor(k) + 1);
}

/** Negative binomial survival function P(X > k). */
export function negativeBinomialSf(k, r, p) {
  checkNegativeBinomial(r, p);
  checkReal(k, 'k');
  if (k < 0) return 1;
  if (k === Infinity) return 0;
  if (p === 1) return 0;
  return betaI(1 - p, Math.floor(k) + 1, r);
}

/** Smallest k >= 0 whose CDF is at least prob. */
export function negativeBinomialInvCdf(prob, r, p) {
  checkNegativeBinomial(r, p);
  assertProbability(prob, 'prob');
  if (p === 1) return 0;
  if (prob <= 0) return 0;
  if (prob >= 1) return Infinity;
  const meanValue = (r * (1 - p)) / p;
  let hi = Math.max(1, Math.ceil(meanValue));
  while (negativeBinomialCdf(hi, r, p) < prob) {
    hi = hi * 2 + 1;
    if (hi > 1e15) return Infinity;
  }
  let lo = 0;
  while (lo < hi) {
    const mid = Math.floor((lo + hi) / 2);
    if (negativeBinomialCdf(mid, r, p) >= prob) hi = mid;
    else lo = mid + 1;
  }
  return lo;
}

export const NegativeBinomial = Object.freeze({
  name: 'negativeBinomial',
  kind: 'discrete',
  paramNames: ['r', 'p'],
  pmf: negativeBinomialPmf,
  pdf: negativeBinomialPmf,
  cdf: negativeBinomialCdf,
  sf: negativeBinomialSf,
  invCdf: negativeBinomialInvCdf,
  mean: (r, p) => (checkNegativeBinomial(r, p), (r * (1 - p)) / p),
  variance: (r, p) => (checkNegativeBinomial(r, p), (r * (1 - p)) / (p * p)),
  sd: (r, p) => (checkNegativeBinomial(r, p), Math.sqrt(r * (1 - p)) / p),
  mode: (r, p) => {
    checkNegativeBinomial(r, p);
    if (p === 1) return 0;
    return r > 1 ? Math.floor(((r - 1) * (1 - p)) / p) : 0;
  },
  skewness: (r, p) => (checkNegativeBinomial(r, p), p === 1 ? NaN : (2 - p) / Math.sqrt(r * (1 - p))),
  kurtosis: (r, p) => (checkNegativeBinomial(r, p), p === 1 ? NaN : 6 / r + (p * p) / (r * (1 - p))),
  support: (r, p) => (checkNegativeBinomial(r, p), [0, Infinity]),
});

// ---------------------------------------------------------------------------
// Registry, sampling and dispatch
// ---------------------------------------------------------------------------

/** All distributions keyed by canonical name. */
export const DISTRIBUTIONS = Object.freeze({
  normal: Normal,
  binomial: Binomial,
  poisson: Poisson,
  geometric: Geometric,
  hypergeometric: Hypergeometric,
  chiSquare: ChiSquare,
  studentT: StudentT,
  exponential: Exponential,
  uniform: Uniform,
  logNormal: LogNormal,
  beta: Beta,
  gamma: Gamma,
  f: F,
  negativeBinomial: NegativeBinomial,
});

const DISTRIBUTION_ALIASES = new Map([
  ['normal', 'normal'],
  ['gaussian', 'normal'],
  ['norm', 'normal'],
  ['binomial', 'binomial'],
  ['binom', 'binomial'],
  ['poisson', 'poisson'],
  ['pois', 'poisson'],
  ['geometric', 'geometric'],
  ['geom', 'geometric'],
  ['hypergeometric', 'hypergeometric'],
  ['hypergeom', 'hypergeometric'],
  ['chisquare', 'chiSquare'],
  ['chi2', 'chiSquare'],
  ['chi', 'chiSquare'],
  ['studentt', 'studentT'],
  ['student', 'studentT'],
  ['t', 'studentT'],
  ['exponential', 'exponential'],
  ['exp', 'exponential'],
  ['uniform', 'uniform'],
  ['lognormal', 'logNormal'],
  ['beta', 'beta'],
  ['gamma', 'gamma'],
  ['f', 'f'],
  ['fisher', 'f'],
  ['negativebinomial', 'negativeBinomial'],
  ['negbin', 'negativeBinomial'],
  ['nb', 'negativeBinomial'],
]);

/** Look up a distribution by name (case- and separator-insensitive). */
export function getDistribution(name) {
  const key = String(name ?? '')
    .toLowerCase()
    .replace(/[\s_-]/g, '');
  const canonical = DISTRIBUTION_ALIASES.get(key);
  if (!canonical) throw new StatisticsError(`unknown distribution "${name}"`, 'EINVAL');
  return DISTRIBUTIONS[canonical];
}

/**
 * Draw `size` pseudo-random variates from a distribution by inverse-transform
 * sampling. `dist` may be a distribution object or its name; `params` is an
 * array (or single value) of distribution parameters; `rng` is a function
 * returning numbers in [0, 1) (see createRng in statistics-common.js).
 */
export function sampleDistribution(dist, params = [], { size = 1, rng = Math.random } = {}) {
  const target = typeof dist === 'string' ? getDistribution(dist) : dist;
  if (!target || typeof target.invCdf !== 'function') {
    throw new StatisticsError('sampleDistribution requires a distribution with an invCdf method', 'EINVAL');
  }
  assertNonNegativeInteger(size, 'size');
  if (typeof rng !== 'function') {
    throw new StatisticsError('rng must be a function returning numbers in [0, 1)', 'EINVAL');
  }
  const list = Array.isArray(params) ? params : [params];
  const out = new Array(size);
  for (let i = 0; i < size; i++) {
    let u = rng();
    if (u === 1) u = 1 - Number.EPSILON;
    if (!(typeof u === 'number' && u >= 0 && u < 1)) {
      throw new StatisticsError('rng must return numbers in [0, 1)', 'EINVAL');
    }
    out[i] = target.invCdf(u, ...list);
  }
  return out;
}

export default {
  Normal,
  Binomial,
  Poisson,
  Geometric,
  Hypergeometric,
  ChiSquare,
  StudentT,
  Exponential,
  Uniform,
  LogNormal,
  Beta,
  Gamma,
  F,
  NegativeBinomial,
  DISTRIBUTIONS,
  getDistribution,
  sampleDistribution,
  normalPdf,
  normalCdf,
  normalSf,
  normalInvCdf,
  binomialPmf,
  binomialCdf,
  binomialSf,
  binomialInvCdf,
  poissonPmf,
  poissonCdf,
  poissonSf,
  poissonInvCdf,
  geometricPmf,
  geometricCdf,
  geometricSf,
  geometricInvCdf,
  hypergeometricPmf,
  hypergeometricCdf,
  hypergeometricSf,
  hypergeometricInvCdf,
  chiSquarePdf,
  chiSquareCdf,
  chiSquareSf,
  chiSquareInvCdf,
  studentTPdf,
  studentTCdf,
  studentTSf,
  studentTInvCdf,
  exponentialPdf,
  exponentialCdf,
  exponentialSf,
  exponentialInvCdf,
  uniformPdf,
  uniformCdf,
  uniformSf,
  uniformInvCdf,
  logNormalPdf,
  logNormalCdf,
  logNormalSf,
  logNormalInvCdf,
  betaPdf,
  betaCdf,
  betaSf,
  betaInvCdf,
  gammaPdf,
  gammaCdf,
  gammaSf,
  gammaInvCdf,
  fPdf,
  fCdf,
  fSf,
  fInvCdf,
  negativeBinomialPmf,
  negativeBinomialCdf,
  negativeBinomialSf,
  negativeBinomialInvCdf,
};
