/**
 * Multivariate Newton solver for small systems of nonlinear equations.
 * Real solutions are located from deterministic multi-start seeds, refined by
 * damped Newton steps (Levenberg-Marquardt style normal equations), and
 * snapped to exact rationals when the rounded values satisfy the original
 * equations exactly over Q.
 */

import * as A from './ast.js';
import * as R from './rational.js';
import { guessRational } from './roots.js';

function evaluateSystem(equations, variables, x) {
  const env = {};
  for (let i = 0; i < variables.length; i += 1) env[variables[i]] = x[i];
  const values = new Array(equations.length);
  for (let i = 0; i < equations.length; i += 1) {
    const eq = equations[i];
    const lhs = A.evaluateReal(eq.lhs, env);
    const rhs = A.evaluateReal(eq.rhs, env);
    values[i] = lhs - rhs;
  }
  return values;
}

function maxAbs(values) {
  let m = 0;
  for (const v of values) {
    if (!Number.isFinite(v)) return Infinity;
    m = Math.max(m, Math.abs(v));
  }
  return m;
}

function jacobian(equations, variables, x) {
  const m = equations.length;
  const n = variables.length;
  const J = Array.from({ length: m }, () => new Array(n).fill(0));
  for (let j = 0; j < n; j += 1) {
    const h = 1e-4 * Math.max(1, Math.abs(x[j]));
    for (let i = 0; i < m; i += 1) {
      const shifts = [2, 1, -1, -2];
      const coeffs = [-1, 8, -8, 1];
      let sum = 0;
      let good = true;
      for (let k = 0; k < 4; k += 1) {
        const point = x.slice();
        point[j] += shifts[k] * h;
        const fv = evaluateSystem([equations[i]], variables, point)[0];
        if (!Number.isFinite(fv)) { good = false; break; }
        sum += coeffs[k] * fv;
      }
      J[i][j] = good ? sum / (12 * h) : NaN;
    }
  }
  return J;
}

/** Solve A x = b by Gaussian elimination with partial pivoting (doubles). */
function solveDoubleLinear(A, b) {
  const n = b.length;
  const M = A.map((row, i) => [...row, b[i]]);
  for (let col = 0; col < n; col += 1) {
    let pivot = col;
    for (let r = col + 1; r < n; r += 1) {
      if (Math.abs(M[r][col]) > Math.abs(M[pivot][col])) pivot = r;
    }
    if (!Number.isFinite(M[pivot][col]) || Math.abs(M[pivot][col]) < 1e-14) return null;
    if (pivot !== col) {
      const tmp = M[col]; M[col] = M[pivot]; M[pivot] = tmp;
    }
    const p = M[col][col];
    for (let r = 0; r < n; r += 1) {
      if (r === col) continue;
      const factor = M[r][col] / p;
      if (factor === 0) continue;
      for (let c = col; c <= n; c += 1) M[r][c] -= factor * M[col][c];
    }
  }
  const x = new Array(n);
  for (let i = 0; i < n; i += 1) x[i] = M[i][n] / M[i][i];
  return x.every(Number.isFinite) ? x : null;
}

function normalStep(J, F, lambda) {
  const m = J.length;
  const n = J[0].length;
  const A = Array.from({ length: n }, () => new Array(n).fill(0));
  const b = new Array(n).fill(0);
  for (let i = 0; i < n; i += 1) {
    for (let j = 0; j < n; j += 1) {
      let sum = 0;
      for (let k = 0; k < m; k += 1) sum += J[k][i] * J[k][j];
      A[i][j] = sum;
    }
    A[i][i] += lambda;
    let sum = 0;
    for (let k = 0; k < m; k += 1) sum += J[k][i] * F[k];
    b[i] = -sum;
  }
  return solveDoubleLinear(A, b);
}

function runNewton(equations, variables, seed, opts) {
  const n = variables.length;
  const ftol = opts.tolerance ?? 1e-10;
  const xtol = opts.stepTolerance ?? 1e-12;
  const maxIterations = opts.maxIterations ?? 80;
  let x = seed.slice();
  let F = evaluateSystem(equations, variables, x);
  let norm = maxAbs(F);
  if (!Number.isFinite(norm)) return { converged: false, reason: 'invalid_seed', x, norm };
  let iterations = 0;
  let lambda = 1e-12;
  for (let iter = 1; iter <= maxIterations; iter += 1) {
    iterations = iter;
    if (norm <= ftol) return { converged: true, x, norm, iterations };
    const J = jacobian(equations, variables, x);
    if (J.some((row) => row.some((v) => !Number.isFinite(v)))) {
      return { converged: false, reason: 'non_finite_jacobian', x, norm, iterations };
    }
    let dx = null;
    for (let attempt = 0; attempt < 8 && !dx; attempt += 1) {
      dx = normalStep(J, F, lambda);
      if (!dx) lambda = Math.max(lambda * 100, 1e-10);
    }
    if (!dx) return { converged: false, reason: 'singular_jacobian', x, norm, iterations };
    // Backtracking line search on the residual norm.
    let alpha = 1;
    let accepted = false;
    let nextX = x;
    let nextF = F;
    let nextNorm = norm;
    for (let ls = 0; ls < 24; ls += 1) {
      const candidate = x.map((v, i) => v + alpha * dx[i]);
      if (candidate.some((v) => !Number.isFinite(v) || Math.abs(v) > 1e8)) {
        alpha *= 0.5;
        continue;
      }
      const Fc = evaluateSystem(equations, variables, candidate);
      const normC = maxAbs(Fc);
      if (Number.isFinite(normC) && normC < norm) {
        nextX = candidate;
        nextF = Fc;
        nextNorm = normC;
        accepted = true;
        break;
      }
      alpha *= 0.5;
    }
    if (!accepted) {
      return { converged: norm <= Math.max(ftol, 1e-7), x, norm, iterations, reason: 'line_search_failed' };
    }
    const step = Math.max(...nextX.map((v, i) => Math.abs(v - x[i])));
    x = nextX;
    F = nextF;
    norm = nextNorm;
    if (norm <= ftol) return { converged: true, x, norm, iterations };
    if (step <= xtol * Math.max(1, Math.max(...x.map(Math.abs)))) {
      return { converged: norm <= Math.max(ftol * 100, 1e-8), x, norm, iterations, reason: 'step_too_small' };
    }
  }
  return { converged: norm <= Math.max(ftol * 100, 1e-8), x, norm, iterations, reason: 'max_iterations' };
}

function* seedGenerator(n) {
  yield new Array(n).fill(0);
  if (n === 1) {
    for (const v of [-3, -1, 1, 3, 0.5, -0.5]) yield [v];
    return;
  }
  if (n === 2) {
    const values = [-3, -1.5, 0, 1.5, 3];
    for (const a of values) for (const b of values) if (a !== 0 || b !== 0) yield [a, b];
    for (const r of [0.7, 4.5]) {
      for (let k = 0; k < 8; k += 1) {
        const angle = (2 * Math.PI * k) / 8 + 0.3;
        yield [r * Math.cos(angle), r * Math.sin(angle)];
      }
    }
    return;
  }
  if (n === 3) {
    for (const a of [-2, 0, 2]) for (const b of [-2, 0, 2]) for (const c of [-2, 0, 2]) {
      if (a !== 0 || b !== 0 || c !== 0) yield [a, b, c];
    }
    for (const r of [1.2, 3.5]) {
      for (let k = 0; k < 6; k += 1) {
        const angle = (2 * Math.PI * k) / 6 + 0.2;
        yield [r * Math.cos(angle), r * Math.sin(angle), (k % 2 ? 1 : -1) * r * 0.8];
      }
    }
    return;
  }
  // Deterministic pseudo-random seeds for larger systems.
  let state = 0x9e3779b9;
  const next = () => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return state / 0x100000000;
  };
  for (let k = 0; k < 48; k += 1) {
    yield Array.from({ length: n }, () => (next() * 2 - 1) * 3);
  }
}

function roundSignificant(x, sig = 12) {
  if (!Number.isFinite(x) || x === 0) return x;
  const magnitude = Math.ceil(Math.log10(Math.abs(x)));
  const factor = 10 ** (sig - magnitude);
  const r = Math.round(x * factor) / factor;
  return Object.is(r, -0) ? 0 : r;
}

function rationalFromDecimalNumber(x) {
  if (!Number.isFinite(x)) return null;
  if (Number.isInteger(x)) return R.rational(BigInt(x));
  // Use a fixed 12-significant-digit decimal representation for exact checks.
  const rounded = roundSignificant(x, 12);
  const text = rounded.toExponential(11);
  try { return R.parseRational(text); } catch { return null; }
}

function exactResiduals(equations, variables, rationalValues) {
  const env = {};
  for (let i = 0; i < variables.length; i += 1) env[variables[i]] = rationalValues[i];
  for (const eq of equations) {
    const diff = A.sub(eq.lhs, eq.rhs);
    const v = A.evaluateExact(diff, env);
    if (v === null || !R.isZero(v)) return false;
  }
  return true;
}

/**
 * Solve a system of nonlinear equations.  `equations` are AST equation nodes
 * ({ lhs, rhs }) and `variables` is the ordered list of variable names.
 */
export function solveNonlinearSystem(equations, variables, opts = {}) {
  const n = variables.length;
  const m = equations.length;
  if (m === 0 || n === 0) {
    return { status: 'no_solution', solutions: [], seedsTried: 0, message: 'The system has no equations or no variables.' };
  }
  if (m < n) {
    return {
      status: 'underdetermined',
      solutions: [],
      seedsTried: 0,
      message: `The system has ${m} equation${m === 1 ? '' : 's'} for ${n} unknowns, so it is underdetermined.`,
    };
  }
  const ftol = opts.tolerance ?? 1e-10;
  const maxSeeds = opts.maxSeeds ?? (opts.initialGuess ? 1 : 48);
  const seeds = [];
  if (Array.isArray(opts.initialGuess)) seeds.push(opts.initialGuess.map(Number));
  if (Array.isArray(opts.seeds)) for (const s of opts.seeds) seeds.push(s.map(Number));
  if (seeds.length === 0) {
    for (const s of seedGenerator(n)) {
      seeds.push(s);
      if (seeds.length >= maxSeeds) break;
    }
  }
  const found = [];
  let seedsTried = 0;
  let totalIterations = 0;
  for (const seed of seeds) {
    seedsTried += 1;
    const res = runNewton(equations, variables, seed, opts);
    totalIterations += res.iterations;
    if (!res.converged) continue;
    if (res.norm > Math.max(ftol * 100, 1e-7)) continue;
    const rounded = res.x.map((v) => roundSignificant(v, 12));
    if (found.some((s) => s.numeric.every((v, i) => Math.abs(v - rounded[i]) <= 1e-5 * Math.max(1, Math.abs(v))))) continue;
    const rationals = rounded.map((v) => {
      const guessed = guessRational(v, { tolerance: 1e-8, maxDenominator: 1000 });
      return guessed ?? rationalFromDecimalNumber(v);
    });
    const exact = rationals.every((r) => r !== null) && exactResiduals(equations, variables, rationals);
    // If the guessed rationals fail exact substitution, keep the decimal approximations.
    const finalRationals = exact ? rationals : rounded.map(rationalFromDecimalNumber);
    const finalExact = exact && exactResiduals(equations, variables, finalRationals);
    const values = {};
    for (let i = 0; i < n; i += 1) {
      values[variables[i]] = {
        numeric: finalExact ? R.toNumber(finalRationals[i]) : rounded[i],
        rational: finalExact ? finalRationals[i] : null,
        exact: finalExact,
      };
    }
    found.push({ values, numeric: rounded, rationals: finalExact ? finalRationals : null, exact: finalExact, residual: res.norm });
  }
  const solutions = found.map((s) => s);
  // Prefer exact solutions first, then lexicographic numeric order.
  solutions.sort((a, b) => {
    if (a.exact !== b.exact) return a.exact ? -1 : 1;
    for (let i = 0; i < n; i += 1) {
      if (a.numeric[i] !== b.numeric[i]) return a.numeric[i] - b.numeric[i];
    }
    return 0;
  });
  return {
    status: solutions.length ? 'solved' : 'no_solution',
    solutions,
    seedsTried,
    iterations: totalIterations,
    message: solutions.length ? null : 'No real solution was found from the starting points tried.',
  };
}

export default { solveNonlinearSystem };
