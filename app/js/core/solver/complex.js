/**
 * Double-precision complex arithmetic used by the numerical root finders.
 * Exact solutions are built as expression trees; this module is only for
 * floating-point iteration, polishing and residual checks.
 */

export const I = Object.freeze({ re: 0, im: 1 });
export const ZERO = Object.freeze({ re: 0, im: 0 });
export const ONE = Object.freeze({ re: 1, im: 0 });

export function complex(re = 0, im = 0) {
  return { re: Number(re), im: Number(im) };
}

export function isComplex(z) {
  return !!z && typeof z === 'object' && typeof z.re === 'number' && typeof z.im === 'number';
}

export function add(a, b) {
  return { re: a.re + b.re, im: a.im + b.im };
}

export function sub(a, b) {
  return { re: a.re - b.re, im: a.im - b.im };
}

export function neg(a) {
  return { re: -a.re, im: -a.im };
}

export function mul(a, b) {
  return {
    re: a.re * b.re - a.im * b.im,
    im: a.re * b.im + a.im * b.re,
  };
}

export function scale(a, k) {
  return { re: a.re * k, im: a.im * k };
}

export function div(a, b) {
  const denom = b.re * b.re + b.im * b.im;
  if (denom === 0) return { re: NaN, im: NaN };
  return {
    re: (a.re * b.re + a.im * b.im) / denom,
    im: (a.im * b.re - a.re * b.im) / denom,
  };
}

export function conj(a) {
  return { re: a.re, im: -a.im };
}

export function abs2(a) {
  return a.re * a.re + a.im * a.im;
}

export function abs(a) {
  return Math.hypot(a.re, a.im);
}

export function arg(a) {
  return Math.atan2(a.im, a.re);
}

export function exp(a) {
  const r = Math.exp(a.re);
  return { re: r * Math.cos(a.im), im: r * Math.sin(a.im) };
}

export function log(a) {
  return { re: Math.log(Math.hypot(a.re, a.im)), im: Math.atan2(a.im, a.re) };
}

export function sqrt(a) {
  const r = Math.hypot(a.re, a.im);
  const re = Math.sqrt((r + a.re) / 2);
  const im = Math.sqrt(Math.max(0, (r - a.re) / 2));
  return { re, im: a.im < 0 ? -im : im };
}

export function pow(a, b) {
  if (a.re === 0 && a.im === 0) {
    if (b.re === 0 && b.im === 0) return ONE;
    return ZERO;
  }
  return exp(mul(b, log(a)));
}

/** Integer power by repeated squaring. */
export function powInt(a, n) {
  if (n === 0) return ONE;
  let k = Math.abs(n);
  let base = a;
  let result = ONE;
  while (k > 0) {
    if (k & 1) result = mul(result, base);
    base = mul(base, base);
    k = Math.floor(k / 2);
  }
  return n < 0 ? div(ONE, result) : result;
}

export function isFiniteComplex(a) {
  return Number.isFinite(a.re) && Number.isFinite(a.im);
}

export function isNearZero(a, eps = 1e-12) {
  return Math.hypot(a.re, a.im) <= eps;
}

export function equals(a, b, eps = 1e-9) {
  return Math.hypot(a.re - b.re, a.im - b.im) <= eps;
}

export function toString(a, precision = 12) {
  if (!isFiniteComplex(a)) return 'NaN';
  const re = roundSig(a.re, precision);
  const im = roundSig(a.im, precision);
  if (Math.abs(a.im) < 1e-12) return formatNumber(re, precision);
  if (Math.abs(a.re) < 1e-12) {
    const v = formatNumber(im, precision);
    if (v === '1') return 'i';
    if (v === '-1') return '-i';
    return `${v}i`;
  }
  const imAbs = Math.abs(im);
  const imPart = imAbs === 1 ? 'i' : `${formatNumber(imAbs, precision)}i`;
  return `${formatNumber(re, precision)} ${a.im < 0 ? '-' : '+'} ${imPart}`;
}

/** Round to a number of significant digits and remove floating-point fuzz. */
export function roundSig(x, sig = 12) {
  if (!Number.isFinite(x)) return x;
  if (x === 0) return 0;
  const magnitude = Math.ceil(Math.log10(Math.abs(x)));
  const factor = 10 ** (sig - magnitude);
  const r = Math.round(x * factor) / factor;
  return Object.is(r, -0) ? 0 : r;
}

export function formatNumber(x, precision = 12) {
  if (!Number.isFinite(x)) return String(x);
  if (x === 0) return '0';
  const r = roundSig(x, precision);
  const abs = Math.abs(r);
  if (abs >= 1e-9 && abs < 1e15) {
    // Use up to precision significant digits without exponent noise.
    let s = r.toPrecision(Math.min(precision, 15));
    if (s.includes('e')) return trimNumber(s);
    if (s.includes('.')) s = s.replace(/0+$/, '').replace(/\.$/, '');
    return s;
  }
  return trimNumber(r.toExponential(Math.max(0, precision - 1)));
}

function trimNumber(s) {
  // Normalise exponent form: 1.2300e+3 -> 1.23e3
  return s.replace(/(\.\d*?)0+(e|$)/i, '$1$2').replace(/\.(e|$)/i, '$1')
    .replace(/e\+?(-?)0*(\d+)/i, 'e$1$2');
}

export default {
  I, ZERO, ONE, complex, isComplex, add, sub, neg, mul, scale, div, conj, abs2, abs,
  arg, exp, log, sqrt, pow, powInt, isFiniteComplex, isNearZero, equals, toString,
  roundSig, formatNumber,
};
