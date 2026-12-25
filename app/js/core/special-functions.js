/**
 * High-accuracy special functions used by the statistics engine:
 * log-gamma, gamma, beta, regularized incomplete gamma/beta, error functions
 * and the standard normal distribution.
 *
 * Double precision (IEEE-754) with accuracy close to machine epsilon over the
 * range a scientific calculator needs. Pure ES module, no dependencies.
 */
import {
  StatisticsError,
  assertFinite,
  assertPositive,
  assertProbability,
  _setLogGammaReference,
} from './statistics-common.js';

const LN_SQRT_2PI = 0.5 * Math.log(2 * Math.PI);
const SQRT_2PI = Math.sqrt(2 * Math.PI);
const INV_SQRT_2PI = 1 / SQRT_2PI;
const SQRT_2 = Math.SQRT2;
const TWO_OVER_SQRT_PI = 2 / Math.sqrt(Math.PI);

const EPS = 1e-16;
const FPMIN = 1e-300;
// Series and continued fractions need O(sqrt(a)) terms near the transition
// point x ≈ a; 100000 terms covers shape parameters up to ~10^8.
const MAX_ITER = 100000;

// Lanczos approximation (g = 7, 9 coefficients) — |error| < 1e-15 for x > 0.
const LANCZOS_G = 7;
const LANCZOS = [
  0.99999999999980993,
  676.5203681218851,
  -1259.1392167224028,
  771.32342877765313,
  -176.61502916214059,
  12.507343278686905,
  -0.13857109526572012,
  9.9843695780195716e-6,
  1.5056327351493116e-7,
];

/**
 * Natural logarithm of the absolute value of the gamma function.
 * Returns +Infinity at the poles (0 and negative integers).
 */
export function logGamma(x) {
  if (typeof x !== 'number' || Number.isNaN(x)) return NaN;
  if (x === Infinity) return Infinity;
  if (x <= 0 && Number.isInteger(x)) return Infinity;
  if (x < 0.5) {
    return Math.log(Math.PI / Math.abs(Math.sin(Math.PI * x))) - logGamma(1 - x);
  }
  const z = x - 1;
  let sum = LANCZOS[0];
  const t = z + LANCZOS_G + 0.5;
  for (let i = 1; i < LANCZOS.length; i++) sum += LANCZOS[i] / (z + i);
  return LN_SQRT_2PI + (z + 0.5) * Math.log(t) - t + Math.log(sum);
}

/** Gamma function Γ(x); returns NaN at negative integers and 0, Infinity on overflow. */
export function gamma(x) {
  if (typeof x !== 'number' || Number.isNaN(x)) return NaN;
  if (x === Infinity) return Infinity;
  if (x === -Infinity) return NaN;
  if (Number.isInteger(x)) {
    if (x <= 0) return x === 0 ? Infinity : NaN;
    if (x > 171.6243769563027) return Infinity;
    let result = 1;
    for (let i = 2; i < x; i++) result *= i;
    return result;
  }
  if (x < 0.5) {
    return Math.PI / (Math.sin(Math.PI * x) * gamma(1 - x));
  }
  const l = logGamma(x);
  if (l > 709.782712893384) return Infinity;
  return Math.exp(l);
}

/** ln B(a, b) = ln Γ(a) + ln Γ(b) - ln Γ(a + b). */
export function logBeta(a, b) {
  assertPositive(a, 'a');
  assertPositive(b, 'b');
  return logGamma(a) + logGamma(b) - logGamma(a + b);
}

/** Beta function B(a, b) = Γ(a)Γ(b)/Γ(a + b). */
export function beta(a, b) {
  return Math.exp(logBeta(a, b));
}

// ---------------------------------------------------------------------------
// Regularized incomplete gamma P(a, x) and Q(a, x)
// ---------------------------------------------------------------------------

function gammaSeriesP(a, x) {
  let ap = a;
  let sum = 1 / a;
  let del = sum;
  for (let n = 1; n <= MAX_ITER; n++) {
    ap += 1;
    del *= x / ap;
    sum += del;
    if (Math.abs(del) < Math.abs(sum) * EPS) break;
  }
  return sum * Math.exp(-x + a * Math.log(x) - logGamma(a));
}

function gammaContinuedFractionQ(a, x) {
  let b = x + 1 - a;
  let c = 1 / FPMIN;
  let d = 1 / b;
  let h = d;
  for (let i = 1; i <= MAX_ITER; i++) {
    const an = -i * (i - a);
    b += 2;
    d = an * d + b;
    if (Math.abs(d) < FPMIN) d = FPMIN;
    c = b + an / c;
    if (Math.abs(c) < FPMIN) c = FPMIN;
    d = 1 / d;
    const del = d * c;
    h *= del;
    if (Math.abs(del - 1) < EPS) break;
  }
  return Math.exp(-x + a * Math.log(x) - logGamma(a)) * h;
}

/** Regularized lower incomplete gamma P(a, x) = γ(a, x) / Γ(a), a > 0. */
export function gammaP(a, x) {
  assertPositive(a, 'a');
  if (typeof x !== 'number' || Number.isNaN(x)) return NaN;
  if (x <= 0) return 0;
  if (x === Infinity) return 1;
  if (x < a + 1) return gammaSeriesP(a, x);
  return 1 - gammaContinuedFractionQ(a, x);
}

/** Regularized upper incomplete gamma Q(a, x) = Γ(a, x) / Γ(a), a > 0. */
export function gammaQ(a, x) {
  assertPositive(a, 'a');
  if (typeof x !== 'number' || Number.isNaN(x)) return NaN;
  if (x <= 0) return 1;
  if (x === Infinity) return 0;
  if (x < a + 1) return 1 - gammaSeriesP(a, x);
  return gammaContinuedFractionQ(a, x);
}

// ---------------------------------------------------------------------------
// Error functions
// ---------------------------------------------------------------------------

/** Error function erf(x) = (2/√π) ∫₀ˣ e^{-t²} dt. */
export function erf(x) {
  if (typeof x !== 'number' || Number.isNaN(x)) return NaN;
  if (x === 0) return 0;
  if (x === Infinity) return 1;
  if (x === -Infinity) return -1;
  const ax = Math.abs(x);
  if (ax < 1e-4) {
    // Direct series avoids underflow of x² for tiny arguments.
    const x2 = ax * ax;
    const series = ax * (1 - x2 / 3 + (x2 * x2) / 10);
    return (x < 0 ? -1 : 1) * TWO_OVER_SQRT_PI * series;
  }
  const p = gammaP(0.5, ax * ax);
  return x < 0 ? -p : p;
}

/** Complementary error function erfc(x) = 1 - erf(x), accurate in the upper tail. */
export function erfc(x) {
  if (typeof x !== 'number' || Number.isNaN(x)) return NaN;
  if (x === Infinity) return 0;
  if (x === -Infinity) return 2;
  if (x === 0) return 1;
  if (x < 0) return 1 + erf(-x);
  if (x < 1e-4) {
    const x2 = x * x;
    return 1 - TWO_OVER_SQRT_PI * x * (1 - x2 / 3 + (x2 * x2) / 10);
  }
  return gammaQ(0.5, x * x);
}

// ---------------------------------------------------------------------------
// Regularized incomplete beta I_x(a, b)
// ---------------------------------------------------------------------------

function betaContinuedFraction(a, b, x) {
  const qab = a + b;
  const qap = a + 1;
  const qam = a - 1;
  let c = 1;
  let d = 1 - (qab * x) / qap;
  if (Math.abs(d) < FPMIN) d = FPMIN;
  d = 1 / d;
  let h = d;
  for (let m = 1; m <= MAX_ITER; m++) {
    const m2 = 2 * m;
    let aa = (m * (b - m) * x) / ((qam + m2) * (a + m2));
    d = 1 + aa * d;
    if (Math.abs(d) < FPMIN) d = FPMIN;
    c = 1 + aa / c;
    if (Math.abs(c) < FPMIN) c = FPMIN;
    d = 1 / d;
    h *= d * c;
    aa = (-(a + m) * (qab + m) * x) / ((a + m2) * (qap + m2));
    d = 1 + aa * d;
    if (Math.abs(d) < FPMIN) d = FPMIN;
    c = 1 + aa / c;
    if (Math.abs(c) < FPMIN) c = FPMIN;
    d = 1 / d;
    const del = d * c;
    h *= del;
    if (Math.abs(del - 1) < EPS) break;
  }
  return h;
}

/** Regularized incomplete beta function I_x(a, b) for a, b > 0. */
export function betaI(x, a, b) {
  assertPositive(a, 'a');
  assertPositive(b, 'b');
  if (typeof x !== 'number' || Number.isNaN(x)) return NaN;
  if (x <= 0) return 0;
  if (x >= 1) return 1;
  // Beta(a, a) is symmetric about 1/2, so I_{1/2}(a, a) is exactly 1/2.
  if (x === 0.5 && a === b) return 0.5;
  const logFront =
    logGamma(a + b) - logGamma(a) - logGamma(b) + a * Math.log(x) + b * Math.log1p(-x);
  const front = Math.exp(logFront);
  if (x < (a + 1) / (a + b + 2)) {
    return (front * betaContinuedFraction(a, b, x)) / a;
  }
  return 1 - (front * betaContinuedFraction(b, a, 1 - x)) / b;
}

// ---------------------------------------------------------------------------
// Standard normal distribution and inverse error function
// ---------------------------------------------------------------------------

/** Standard normal probability density φ(z). */
export function standardNormalPdf(z) {
  if (typeof z !== 'number' || Number.isNaN(z)) return NaN;
  return INV_SQRT_2PI * Math.exp(-0.5 * z * z);
}

/** Standard normal cumulative distribution Φ(z). */
export function standardNormalCdf(z) {
  if (typeof z !== 'number' || Number.isNaN(z)) return NaN;
  if (z === Infinity) return 1;
  if (z === -Infinity) return 0;
  return 0.5 * erfc(-z / SQRT_2);
}

/** Standard normal survival function 1 - Φ(z), accurate for large positive z. */
export function standardNormalSf(z) {
  if (typeof z !== 'number' || Number.isNaN(z)) return NaN;
  if (z === Infinity) return 0;
  if (z === -Infinity) return 1;
  return 0.5 * erfc(z / SQRT_2);
}

// Acklam's rational approximation, refined with Halley steps to machine precision.
const ACK_A = [
  -3.969683028665376e1,
  2.209460984245205e2,
  -2.759285104469687e2,
  1.38357751867269e2,
  -3.066479806614716e1,
  2.506628277459239,
];
const ACK_B = [
  -5.447609879822406e1,
  1.615858368580409e2,
  -1.556989798598866e2,
  6.680131188771972e1,
  -1.328068155288572e1,
];
const ACK_C = [
  -7.784894002430293e-3,
  -3.223964580411365e-1,
  -2.400758277161838,
  -2.549732539343734,
  4.374664141464968,
  2.938163982698783,
];
const ACK_D = [7.784695709041462e-3, 3.224671290700398e-1, 2.445134137142996, 3.754408661907416];
const ACK_PLOW = 0.02425;
const ACK_PHIGH = 1 - ACK_PLOW;

/**
 * Inverse standard normal CDF (probit). p must lie in [0, 1].
 * Uses Acklam's approximation followed by Halley refinement; relative accuracy
 * is near machine epsilon across the full range of representable p.
 */
export function standardNormalInvCdf(p) {
  assertProbability(p, 'p');
  if (p === 0) return -Infinity;
  if (p === 1) return Infinity;
  let x;
  if (p < ACK_PLOW) {
    const q = Math.sqrt(-2 * Math.log(p));
    x =
      (((((ACK_C[0] * q + ACK_C[1]) * q + ACK_C[2]) * q + ACK_C[3]) * q + ACK_C[4]) * q +
        ACK_C[5]) /
      ((((ACK_D[0] * q + ACK_D[1]) * q + ACK_D[2]) * q + ACK_D[3]) * q + 1);
  } else if (p <= ACK_PHIGH) {
    const q = p - 0.5;
    const r = q * q;
    x =
      ((((((ACK_A[0] * r + ACK_A[1]) * r + ACK_A[2]) * r + ACK_A[3]) * r + ACK_A[4]) * r +
        ACK_A[5]) *
        q) /
      (((((ACK_B[0] * r + ACK_B[1]) * r + ACK_B[2]) * r + ACK_B[3]) * r + ACK_B[4]) * r + 1);
  } else {
    const q = Math.sqrt(-2 * Math.log(1 - p));
    x =
      -(
        (((((ACK_C[0] * q + ACK_C[1]) * q + ACK_C[2]) * q + ACK_C[3]) * q + ACK_C[4]) * q +
          ACK_C[5]) /
        ((((ACK_D[0] * q + ACK_D[1]) * q + ACK_D[2]) * q + ACK_D[3]) * q + 1)
      );
  }
  // Refine with Halley steps. For p > 0.5 solve the survival equation
  // S(x) = 1 - p with the accurately computed erfc tail, avoiding the
  // cancellation of 1 - S(x) - p near the upper end of the distribution.
  if (p <= 0.5) {
    for (let i = 0; i < 2; i++) {
      const err = 0.5 * erfc(-x / SQRT_2) - p;
      const pdf = INV_SQRT_2PI * Math.exp(-0.5 * x * x);
      if (pdf === 0 || !Number.isFinite(pdf)) break;
      const u = err / pdf;
      const next = x - u / (1 + 0.5 * x * u);
      if (!Number.isFinite(next) || next === x) break;
      x = next;
    }
  } else {
    const q = 1 - p;
    for (let i = 0; i < 2; i++) {
      const err = 0.5 * erfc(x / SQRT_2) - q;
      const pdf = INV_SQRT_2PI * Math.exp(-0.5 * x * x);
      if (pdf === 0 || !Number.isFinite(pdf)) break;
      const u = err / pdf;
      const next = x + u / (1 - 0.5 * x * u);
      if (!Number.isFinite(next) || next === x) break;
      x = next;
    }
  }
  return x;
}

/** Inverse error function on (-1, 1); returns ±Infinity at ±1. */
export function erfInv(y) {
  assertFinite(y, 'y');
  if (y < -1 || y > 1) {
    throw new StatisticsError(`y must be between -1 and 1 (received ${y})`, 'EDOMAIN');
  }
  if (y === -1) return -Infinity;
  if (y === 1) return Infinity;
  return standardNormalInvCdf((1 + y) / 2) / SQRT_2;
}

// Share the accurate logGamma with combinatorics helpers in statistics-common.js.
_setLogGammaReference(logGamma);

export default {
  logGamma,
  gamma,
  logBeta,
  beta,
  gammaP,
  gammaQ,
  erf,
  erfc,
  erfInv,
  betaI,
  standardNormalPdf,
  standardNormalCdf,
  standardNormalSf,
  standardNormalInvCdf,
};
