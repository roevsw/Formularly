/**
 * Numerical root finding: bracketed methods (bisection, Brent), open methods
 * (Newton, secant) and simultaneous complex polynomial root finders
 * (Aberth-Ehrlich and Durand-Kerner) with Newton polishing.
 */

import * as R from './rational.js';
import * as C from './complex.js';

const DEFAULT_TOL = 1e-12;
const DEFAULT_FTOL = 1e-12;

function finite(...values) {
  return values.every((v) => typeof v === 'number' && Number.isFinite(v));
}

function cleanZero(x, scale = 1) {
  return Math.abs(x) <= 1e-13 * Math.max(1, scale) ? 0 : x;
}

function makeTrace(limit = 60) {
  const entries = [];
  return {
    push(entry) { if (entries.length < limit) entries.push(entry); },
    get list() { return entries; },
  };
}

function numericalDerivative(f, x) {
  // Five-point central difference; accurate enough to polish to machine precision.
  const h = 1e-4 * Math.max(1, Math.abs(x));
  const f1 = f(x + h);
  const f2 = f(x + 2 * h);
  const f3 = f(x - h);
  const f4 = f(x - 2 * h);
  return (-f2 + 8 * f1 - 8 * f3 + f4) / (12 * h);
}

/** Bisection on a bracket [a, b] with f(a) and f(b) of opposite sign. */
export function bisection(f, a, b, opts = {}) {
  const xtol = opts.tolerance ?? opts.xtol ?? DEFAULT_TOL;
  const ftol = opts.valueTolerance ?? opts.ftol ?? DEFAULT_FTOL;
  const maxIterations = opts.maxIterations ?? 200;
  const trace = makeTrace(opts.traceLimit ?? 60);
  let evalCount = 0;
  const F = (x) => { evalCount += 1; return f(x); };

  let fa = F(a);
  let fb = F(b);
  if (!finite(fa, fb)) {
    return { ok: false, method: 'bisection', reason: 'non_finite_endpoint', message: 'The function is not finite at one or both bracket endpoints.', iterations: 0, evaluations: evalCount, trace: trace.list };
  }
  if (fa === 0) return { ok: true, converged: true, method: 'bisection', root: a, iterations: 0, evaluations: evalCount, residual: 0, bracket: [a, b], trace: trace.list };
  if (fb === 0) return { ok: true, converged: true, method: 'bisection', root: b, iterations: 0, evaluations: evalCount, residual: 0, bracket: [a, b], trace: trace.list };
  if (fa * fb > 0) {
    return { ok: false, method: 'bisection', reason: 'no_sign_change', message: `f(${a}) and f(${b}) have the same sign, so the bracket does not contain a sign change.`, iterations: 0, evaluations: evalCount, trace: trace.list };
  }

  let lo = a;
  let hi = b;
  let flo = fa;
  let fhi = fb;
  let mid = 0.5 * (lo + hi);
  let fmid = F(mid);
  let iterations = 0;
  for (let iter = 1; iter <= maxIterations; iter += 1) {
    iterations = iter;
    const left = lo;
    const right = hi;
    mid = 0.5 * (left + right);
    fmid = F(mid);
    trace.push({ iteration: iter, x: mid, fx: fmid });
    if (fmid === 0) { lo = hi = mid; flo = fhi = 0; break; }
    if (flo * fmid < 0) { hi = mid; fhi = fmid; } else { lo = mid; flo = fmid; }
    if (Math.abs(hi - lo) / 2 <= xtol * Math.max(1, Math.abs(mid)) || Math.abs(fmid) <= ftol) break;
    if (mid === left || mid === right) break;
  }
  const root = mid;
  const residual = fmid;
  const bracket = [lo, hi];
  const converged = Math.abs(residual) <= Math.max(ftol, 1e-9) || (hi - lo) / 2 <= xtol * Math.max(1, Math.abs(root));
  return {
    ok: true,
    converged,
    method: 'bisection',
    root,
    residual,
    iterations,
    evaluations: evalCount,
    bracket,
    trace: trace.list,
    message: converged ? undefined : 'Bisection reached the iteration limit without meeting the tolerance.',
  };
}

/** Newton-Raphson iteration; uses a five-point numerical derivative when df is omitted. */
export function newton(f, df, x0, opts = {}) {
  let derivative = df;
  let start = x0;
  let options = opts;
  if (typeof df !== 'function') {
    // Allow both newton(f, x0, opts) and newton(f, null, x0, opts).
    if (x0 !== null && typeof x0 === 'object') {
      options = x0;
      start = df;
    } else {
      options = opts || {};
      start = x0;
    }
    derivative = null;
  }
  const xtol = options.tolerance ?? options.xtol ?? DEFAULT_TOL;
  const ftol = options.valueTolerance ?? options.ftol ?? DEFAULT_FTOL;
  const maxIterations = options.maxIterations ?? 100;
  const trace = makeTrace(options.traceLimit ?? 60);
  let evalCount = 0;
  const F = (x) => { evalCount += 1; return f(x); };
  const DF = derivative ? (x) => { evalCount += 1; return derivative(x); } : (x) => numericalDerivative(F, x);

  let x = start;
  if (!Number.isFinite(x)) {
    return { ok: false, method: 'newton', reason: 'invalid_start', message: 'The starting value must be finite.', iterations: 0, evaluations: evalCount, trace: trace.list };
  }
  let fx = F(x);
  let iterations = 0;
  let converged = Math.abs(fx) <= ftol;
  let reason = null;
  for (let iter = 1; iter <= maxIterations && !converged; iter += 1) {
    iterations = iter;
    const dfx = DF(x);
    trace.push({ iteration: iter, x, fx, dfx });
    if (!finite(fx)) { reason = 'non_finite_value'; break; }
    if (!finite(dfx) || Math.abs(dfx) < 1e-300) { reason = 'zero_derivative'; break; }
    const step = fx / dfx;
    const next = x - step;
    if (!Number.isFinite(next)) { reason = 'diverged'; break; }
    const delta = Math.abs(next - x);
    x = next;
    fx = F(x);
    if (Math.abs(fx) <= ftol) { converged = true; break; }
    if (delta <= xtol * Math.max(1, Math.abs(x))) { converged = Math.abs(fx) <= Math.max(ftol, 1e-8); break; }
  }
  if (!converged && !reason) reason = 'max_iterations';
  if (Math.abs(fx) <= ftol) converged = true;
  return {
    ok: true,
    converged,
    method: 'newton',
    root: x,
    residual: fx,
    iterations,
    evaluations: evalCount,
    trace: trace.list,
    reason: converged ? undefined : reason,
    message: converged ? undefined : `Newton iteration did not converge (${reason}).`,
  };
}

/** Secant method with two starting values. */
export function secant(f, x0, x1, opts = {}) {
  const xtol = opts.tolerance ?? opts.xtol ?? DEFAULT_TOL;
  const ftol = opts.valueTolerance ?? opts.ftol ?? DEFAULT_FTOL;
  const maxIterations = opts.maxIterations ?? 150;
  const trace = makeTrace(opts.traceLimit ?? 60);
  let evalCount = 0;
  const F = (x) => { evalCount += 1; return f(x); };
  let a = x0;
  let b = x1;
  if (a === b) b = a + 1e-4 * Math.max(1, Math.abs(a));
  let fa = F(a);
  let fb = F(b);
  let iterations = 0;
  let converged = Math.abs(fb) <= ftol;
  let reason = null;
  for (let iter = 1; iter <= maxIterations && !converged; iter += 1) {
    iterations = iter;
    trace.push({ iteration: iter, x: b, fx: fb });
    if (!finite(fa, fb)) { reason = 'non_finite_value'; break; }
    const denom = fb - fa;
    if (denom === 0) { reason = 'zero_divided_difference'; break; }
    const next = b - fb * (b - a) / denom;
    if (!Number.isFinite(next)) { reason = 'diverged'; break; }
    const delta = Math.abs(next - b);
    a = b; fa = fb;
    b = next; fb = F(b);
    if (Math.abs(fb) <= ftol) { converged = true; break; }
    if (delta <= xtol * Math.max(1, Math.abs(b))) { converged = Math.abs(fb) <= Math.max(ftol, 1e-8); break; }
    if (Math.abs(b) > 1e300) { reason = 'diverged'; break; }
  }
  if (!converged && !reason) reason = 'max_iterations';
  return {
    ok: true,
    converged,
    method: 'secant',
    root: b,
    residual: fb,
    iterations,
    evaluations: evalCount,
    trace: trace.list,
    reason: converged ? undefined : reason,
    message: converged ? undefined : `Secant iteration did not converge (${reason}).`,
  };
}

/** Brent's method combining inverse quadratic interpolation, secant and bisection. */
export function brent(f, a, b, opts = {}) {
  const xtol = opts.tolerance ?? opts.xtol ?? DEFAULT_TOL;
  const ftol = opts.valueTolerance ?? opts.ftol ?? DEFAULT_FTOL;
  const maxIterations = opts.maxIterations ?? 200;
  const trace = makeTrace(opts.traceLimit ?? 60);
  let evalCount = 0;
  const F = (x) => { evalCount += 1; return f(x); };

  let fa = F(a);
  let fb = F(b);
  if (!finite(fa, fb)) {
    return { ok: false, method: 'brent', reason: 'non_finite_endpoint', message: 'The function is not finite at one or both bracket endpoints.', iterations: 0, evaluations: evalCount, trace: trace.list };
  }
  if (fa === 0) return { ok: true, converged: true, method: 'brent', root: a, residual: 0, iterations: 0, evaluations: evalCount, bracket: [a, b], trace: trace.list };
  if (fb === 0) return { ok: true, converged: true, method: 'brent', root: b, residual: 0, iterations: 0, evaluations: evalCount, bracket: [a, b], trace: trace.list };
  if (fa * fb > 0) {
    return { ok: false, method: 'brent', reason: 'no_sign_change', message: `f(${a}) and f(${b}) have the same sign, so the bracket does not contain a sign change.`, iterations: 0, evaluations: evalCount, trace: trace.list };
  }

  let xa = a;
  let xb = b;
  let fxa = fa;
  let fxb = fb;
  let c = xa;
  let fc = fxa;
  let d = xb - xa;
  let e = d;
  let iterations = 0;
  let converged = false;
  let reason = null;
  const tol1 = (x) => 2 * Number.EPSILON * Math.abs(x) + 0.5 * xtol;

  for (let iter = 1; iter <= maxIterations; iter += 1) {
    iterations = iter;
    if (fxb * fc > 0) {
      c = xa;
      fc = fxa;
      d = xb - xa;
      e = d;
    }
    if (Math.abs(fc) < Math.abs(fxb)) {
      xa = xb; xb = c; c = xa;
      fxa = fxb; fxb = fc; fc = fxa;
    }
    const tolerance = tol1(xb);
    const midpoint = 0.5 * (c - xb);
    trace.push({ iteration: iter, x: xb, fx: fxb, bracket: [xb, c] });
    if (Math.abs(midpoint) <= tolerance || Math.abs(fxb) <= ftol) {
      converged = true;
      break;
    }
    if (Math.abs(e) >= tolerance && Math.abs(fxa) > Math.abs(fxb)) {
      let s = fxb / fxa;
      let p;
      let q;
      if (xa === c) {
        p = 2 * midpoint * s;
        q = 1 - s;
      } else {
        q = fxa / fc;
        const r = fxb / fc;
        p = s * (2 * midpoint * q * (q - r) - (xb - xa) * (r - 1));
        q = (q - 1) * (r - 1) * (s - 1);
      }
      if (p > 0) q = -q;
      else p = -p;
      const sOld = e;
      e = d;
      if (2 * p < Math.min(3 * midpoint * q - Math.abs(tolerance * q), Math.abs(sOld * q))) {
        d = p / q;
      } else {
        d = midpoint;
        e = midpoint;
      }
    } else {
      d = midpoint;
      e = midpoint;
    }
    xa = xb;
    fxa = fxb;
    if (Math.abs(d) > tolerance) xb += d;
    else xb += midpoint >= 0 ? Math.abs(tolerance) : -Math.abs(tolerance);
    fxb = F(xb);
    if (!Number.isFinite(fxb)) { reason = 'non_finite_value'; break; }
    if (Math.abs(fxb) <= ftol) { converged = true; break; }
  }
  if (!converged && !reason) reason = 'max_iterations';
  const residual = fxb;
  return {
    ok: true,
    converged,
    method: 'brent',
    root: xb,
    residual,
    iterations,
    evaluations: evalCount,
    bracket: [Math.min(xa, c), Math.max(xa, c)],
    trace: trace.list,
    reason: converged ? undefined : reason,
    message: converged ? undefined : `Brent iteration did not converge (${reason}).`,
  };
}

/** Find all sign-change roots of f on [a, b] by scanning and refining with Brent. */
export function findRootsInInterval(f, a, b, opts = {}) {
  const samples = opts.samples ?? 400;
  const xtol = opts.tolerance ?? DEFAULT_TOL;
  const ftol = opts.valueTolerance ?? DEFAULT_FTOL;
  if (!(b > a)) throw new RangeError('Interval must satisfy b > a');
  const roots = [];
  const addRoot = (x) => {
    if (!Number.isFinite(x)) return;
    if (!roots.some((r) => Math.abs(r - x) <= Math.max(1e-7, 100 * xtol * Math.max(1, Math.abs(x))))) roots.push(x);
  };
  let prevX = a;
  let prevF = f(prevX);
  if (Number.isFinite(prevF) && Math.abs(prevF) <= ftol) addRoot(prevX);
  for (let i = 1; i <= samples; i += 1) {
    const x = a + ((b - a) * i) / samples;
    const fx = f(x);
    if (Number.isFinite(prevF) && Number.isFinite(fx)) {
      if (fx === 0 || Math.abs(fx) <= ftol) addRoot(x);
      else if (prevF * fx < 0) {
        const res = brent(f, prevX, x, { tolerance: xtol, valueTolerance: ftol, maxIterations: opts.maxIterations ?? 120 });
        if (res.ok && res.converged) addRoot(res.root);
      }
    }
    prevX = x;
    prevF = fx;
  }
  roots.sort((p, q) => p - q);
  return roots;
}

// ---------------------------------------------------------------------------
// Complex polynomial roots
// ---------------------------------------------------------------------------

function coefficientToComplex(c) {
  if (C.isComplex(c)) return { re: c.re, im: c.im };
  if (R.isRational(c)) return { re: R.toNumber(c), im: 0 };
  if (typeof c === 'number') return { re: c, im: 0 };
  if (typeof c === 'bigint') return { re: Number(c), im: 0 };
  if (typeof c === 'string') return { re: R.toNumber(R.parseRational(c)), im: 0 };
  throw new TypeError('Unsupported polynomial coefficient');
}

function normalizeCoeffs(coeffs, order = 'ascending') {
  let list = Array.from(coeffs, coefficientToComplex);
  if (order === 'descending') list = list.reverse();
  while (list.length > 0 && C.abs2(list[list.length - 1]) === 0) list.pop();
  return list;
}

function evalPolyComplexAsc(a, z) {
  let acc = { re: 0, im: 0 };
  for (let k = a.length - 1; k >= 0; k -= 1) {
    acc = C.add(C.mul(acc, z), a[k]);
  }
  return acc;
}

function evalDerivComplexAsc(a, z) {
  let acc = { re: 0, im: 0 };
  for (let k = a.length - 1; k >= 1; k -= 1) {
    acc = C.add(C.mul(acc, z), C.scale(a[k], k));
  }
  return acc;
}

function polishComplex(a, z, iterations = 6) {
  let current = z;
  let residual = C.abs(evalPolyComplexAsc(a, current));
  for (let i = 0; i < iterations; i += 1) {
    const p = evalPolyComplexAsc(a, current);
    const dp = evalDerivComplexAsc(a, current);
    if (C.abs2(dp) === 0) break;
    const next = C.sub(current, C.div(p, dp));
    const nextResidual = C.abs(evalPolyComplexAsc(a, next));
    if (!Number.isFinite(nextResidual)) break;
    if (nextResidual <= residual) {
      current = next;
      residual = nextResidual;
    } else break;
  }
  return current;
}

/**
 * Aberth-Ehrlich simultaneous root finding for a polynomial given by
 * coefficients in ascending degree order (or `{order: 'descending'}`).
 */
export function aberth(coeffs, opts = {}) {
  let a = normalizeCoeffs(coeffs, opts.order ?? 'ascending');
  const degree = a.length - 1;
  if (degree < 0) return { ok: true, method: 'aberth', roots: [], iterations: 0, maxResidual: 0, converged: true };
  if (degree === 0) return { ok: true, method: 'aberth', roots: [], iterations: 0, maxResidual: 0, converged: true };
  if (degree > 200) return { ok: false, method: 'aberth', reason: 'degree_too_high', message: 'Polynomial degree exceeds 200.', roots: [] };
  const lead = a[degree];
  a = a.map((c) => C.div(c, lead));
  const tol = opts.tolerance ?? 1e-13;
  const maxIterations = opts.maxIterations ?? 500;

  if (degree === 1) {
    const root = C.neg(a[0]);
    return { ok: true, method: 'aberth', roots: [root], iterations: 0, maxResidual: 0, converged: true };
  }
  if (degree === 2) {
    const b = a[1];
    const c = a[0];
    const disc = C.sub(C.mul(b, b), C.scale(c, 4));
    const s = C.sqrt(disc);
    const r1 = C.div(C.add(C.neg(b), s), { re: 2, im: 0 });
    const r2 = C.div(C.sub(C.neg(b), s), { re: 2, im: 0 });
    const roots = [r1, r2].map((r) => polishComplex(a, r, 4));
    return { ok: true, method: 'aberth', roots, iterations: 0, maxResidual: Math.max(...roots.map((r) => C.abs(evalPolyComplexAsc(a, r)))), converged: true };
  }

  // Cauchy bound gives an initial radius enclosing all roots.
  let bound = 0;
  for (let k = 0; k < degree; k += 1) bound = Math.max(bound, C.abs(a[k]));
  const radius = Math.min(1 + bound, 1e6);
  let roots = [];
  for (let k = 0; k < degree; k += 1) {
    const angle = (2 * Math.PI * k) / degree + 0.35;
    const r = radius * (0.75 + 0.25 * ((k % 3) / 2));
    roots.push({ re: r * Math.cos(angle), im: r * Math.sin(angle) });
  }

  let iterations = 0;
  let converged = false;
  for (let iter = 1; iter <= maxIterations; iter += 1) {
    iterations = iter;
    const next = new Array(degree);
    let maxCorrection = 0;
    for (let i = 0; i < degree; i += 1) {
      const zi = roots[i];
      const p = evalPolyComplexAsc(a, zi);
      const dp = evalDerivComplexAsc(a, zi);
      if (C.abs2(dp) < 1e-300) {
        next[i] = { re: zi.re + 1e-6, im: zi.im + 1e-6 };
        continue;
      }
      const w = C.div(p, dp);
      let sum = { re: 0, im: 0 };
      for (let j = 0; j < degree; j += 1) {
        if (j === i) continue;
        const diff = C.sub(zi, roots[j]);
        if (C.abs2(diff) < 1e-300) continue;
        sum = C.add(sum, C.div(C.ONE, diff));
      }
      const denom = C.sub(C.ONE, C.mul(w, sum));
      let corr;
      if (C.abs2(denom) < 1e-300) corr = w;
      else corr = C.div(w, denom);
      next[i] = C.sub(zi, corr);
      maxCorrection = Math.max(maxCorrection, C.abs(corr));
    }
    roots = next;
    if (maxCorrection <= tol * Math.max(1, Math.max(...roots.map(C.abs)))) {
      converged = true;
      break;
    }
  }
  roots = roots.map((r) => polishComplex(a, r, 6));
  // Clean numerical noise and sort deterministically.
  const scale = Math.max(1, ...roots.map((r) => Math.abs(r.re)), ...roots.map((r) => Math.abs(r.im)));
  roots = roots.map((r) => ({ re: cleanZero(r.re, scale), im: cleanZero(r.im, scale) }));
  roots.sort((p, q) => (p.re !== q.re ? p.re - q.re : p.im - q.im));
  const maxResidual = Math.max(...roots.map((r) => C.abs(evalPolyComplexAsc(a, r))));
  if (!Number.isFinite(maxResidual)) return { ok: false, method: 'aberth', reason: 'non_finite', roots: [] };
  return {
    ok: true,
    method: 'aberth',
    roots,
    iterations,
    converged: converged || maxResidual <= Math.max(tol, 1e-9),
    maxResidual,
    degree,
  };
}

/** Durand-Kerner (Weierstrass) simultaneous iteration, useful as an independent check. */
export function durandKerner(coeffs, opts = {}) {
  let a = normalizeCoeffs(coeffs, opts.order ?? 'ascending');
  const degree = a.length - 1;
  if (degree <= 0) return { ok: true, method: 'durand-kerner', roots: [], iterations: 0, maxResidual: 0, converged: true };
  if (degree > 200) return { ok: false, method: 'durand-kerner', reason: 'degree_too_high', message: 'Polynomial degree exceeds 200.', roots: [] };
  const lead = a[degree];
  a = a.map((c) => C.div(c, lead));
  if (degree === 1) return { ok: true, method: 'durand-kerner', roots: [C.neg(a[0])], iterations: 0, maxResidual: 0, converged: true };
  const tol = opts.tolerance ?? 1e-13;
  const maxIterations = opts.maxIterations ?? 600;
  let bound = 0;
  for (let k = 0; k < degree; k += 1) bound = Math.max(bound, C.abs(a[k]));
  const radius = Math.min(1 + bound, 1e6);
  let roots = [];
  const seed = { re: 0.4, im: 0.9 };
  let z = { re: 1, im: 0 };
  for (let k = 0; k < degree; k += 1) {
    const angle = (2 * Math.PI * k) / degree + 0.2;
    roots.push({ re: radius * Math.cos(angle), im: radius * Math.sin(angle) });
  }
  // Deterministic distinct perturbation based on a complex power seed.
  let seedPower = { re: 1, im: 0 };
  for (let k = 0; k < degree; k += 1) {
    roots[k] = C.add(roots[k], C.scale(seedPower, 1e-3 * radius));
    seedPower = C.mul(seedPower, seed);
  }
  let iterations = 0;
  let converged = false;
  for (let iter = 1; iter <= maxIterations; iter += 1) {
    iterations = iter;
    const next = new Array(degree);
    let maxStep = 0;
    for (let i = 0; i < degree; i += 1) {
      let prod = C.ONE;
      for (let j = 0; j < degree; j += 1) {
        if (j === i) continue;
        prod = C.mul(prod, C.sub(roots[i], roots[j]));
      }
      if (C.abs2(prod) < 1e-300) { next[i] = roots[i]; continue; }
      const ratio = C.div(evalPolyComplexAsc(a, roots[i]), prod);
      next[i] = C.sub(roots[i], ratio);
      maxStep = Math.max(maxStep, C.abs(ratio));
    }
    roots = next;
    if (maxStep <= tol * Math.max(1, ...roots.map(C.abs))) { converged = true; break; }
  }
  roots = roots.map((r) => polishComplex(a, r, 5));
  const scale = Math.max(1, ...roots.map((r) => Math.abs(r.re)), ...roots.map((r) => Math.abs(r.im)));
  roots = roots.map((r) => ({ re: cleanZero(r.re, scale), im: cleanZero(r.im, scale) }));
  roots.sort((p, q) => (p.re !== q.re ? p.re - q.re : p.im - q.im));
  const maxResidual = Math.max(...roots.map((r) => C.abs(evalPolyComplexAsc(a, r))));
  return {
    ok: true,
    method: 'durand-kerner',
    roots,
    iterations,
    converged: converged || maxResidual <= Math.max(tol, 1e-9),
    maxResidual,
    degree,
  };
}

/** Alias with a descriptive name. */
export function complexPolynomialRoots(coeffs, opts = {}) {
  return aberth(coeffs, opts);
}

/**
 * Best rational approximation p/q to x with q <= maxDenominator.  Returns a
 * Rational when the error is within tolerance, otherwise null.
 */
export function guessRational(x, opts = {}) {
  if (!Number.isFinite(x)) return null;
  const maxDen = opts.maxDenominator ?? 10000;
  const tol = opts.tolerance ?? 1e-10;
  if (Math.abs(x) < tol) return R.ZERO;
  // Continued-fraction convergents.
  const negative = x < 0;
  const ax = Math.abs(x);
  let p0 = 0n;
  let p1 = 1n;
  let q0 = 1n;
  let q1 = 0n;
  let value = ax;
  for (let i = 0; i < 64; i += 1) {
    const a = Math.floor(value);
    const p2 = BigInt(a) * p1 + p0;
    const q2 = BigInt(a) * q1 + q0;
    if (q2 > BigInt(maxDen)) break;
    const approx = Number(p2) / Number(q2);
    if (Math.abs(approx - ax) <= tol * Math.max(1, ax)) {
      return negative ? R.rational(-p2, q2) : R.rational(p2, q2);
    }
    p0 = p1; p1 = p2;
    q0 = q1; q1 = q2;
    const frac = value - a;
    if (frac < 1e-15) break;
    value = 1 / frac;
    if (!Number.isFinite(value) || value > 1e15) break;
  }
  // Fall back to a truncated decimal with a small power-of-ten denominator.
  for (const den of [1n, 2n, 4n, 5n, 8n, 10n, 16n, 20n, 25n, 100n, 1000n]) {
    const num = Math.round(ax * Number(den));
    if (Math.abs(num / Number(den) - ax) <= tol * Math.max(1, ax)) {
      return negative ? R.rational(-BigInt(num), den) : R.rational(BigInt(num), den);
    }
  }
  return null;
}

export default {
  bisection, newton, secant, brent, findRootsInInterval, aberth, durandKerner,
  complexPolynomialRoots, guessRational,
};
