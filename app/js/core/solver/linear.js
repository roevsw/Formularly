/**
 * Exact linear algebra for systems of linear equations over the rationals.
 * Gaussian elimination is performed on the augmented matrix with an explicit
 * record of each row operation so the solution can be presented with steps.
 */

import * as R from './rational.js';
import * as A from './ast.js';

function zeroForm(n) {
  return { a: new Array(n).fill(R.ZERO), b: R.ZERO };
}

function hasVariablePart(form) {
  return form.a.some((c) => !R.isZero(c));
}

function addForms(f, g) {
  return {
    a: f.a.map((c, i) => R.add(c, g.a[i])),
    b: R.add(f.b, g.b),
  };
}

function negForm(f) {
  return { a: f.a.map(R.neg), b: R.neg(f.b) };
}

function scaleForm(f, k) {
  return { a: f.a.map((c) => R.mul(c, k)), b: R.mul(f.b, k) };
}

function constantExact(node) {
  if (A.freeVariables(node).length > 0) return null;
  return A.evaluateExact(node, {});
}

/**
 * Express an AST as a linear form sum(a_i * x_i) + b over the rationals.
 * Returns `{ ok: true, a, b }` or `{ ok: false, reason }`.
 */
export function linearForm(node, variables) {
  const index = new Map(variables.map((name, i) => [name, i]));
  const n = variables.length;

  const visit = (n0) => {
    if (!A.isNode(n0)) return { ok: false, reason: 'not an expression' };
    switch (n0.type) {
      case 'num':
        return { ok: true, form: { a: new Array(n).fill(R.ZERO), b: n0.value } };
      case 'var': {
        if (!index.has(n0.name)) return { ok: false, reason: `contains another variable '${n0.name}'` };
        const a = new Array(n).fill(R.ZERO);
        a[index.get(n0.name)] = R.ONE;
        return { ok: true, form: { a, b: R.ZERO } };
      }
      case 'const':
        return { ok: false, reason: `contains the non-rational constant '${n0.name}'` };
      case 'add': {
        let acc = zeroForm(n);
        for (const arg of n0.args) {
          const r = visit(arg);
          if (!r.ok) return r;
          acc = addForms(acc, r.form);
        }
        return { ok: true, form: acc };
      }
      case 'neg': {
        const r = visit(n0.arg);
        return r.ok ? { ok: true, form: negForm(r.form) } : r;
      }
      case 'mul': {
        let acc = { a: new Array(n).fill(R.ZERO), b: R.ONE };
        for (const arg of n0.args) {
          const r = visit(arg);
          if (!r.ok) return r;
          if (hasVariablePart(acc) && hasVariablePart(r.form)) {
            return { ok: false, reason: 'contains a product of variables' };
          }
          if (!hasVariablePart(acc)) {
            const k = acc.b;
            acc = scaleForm(r.form, k);
          } else {
            acc = scaleForm(acc, r.form.b);
          }
        }
        return { ok: true, form: acc };
      }
      case 'div': {
        const num = visit(n0.num);
        if (!num.ok) return num;
        const den = visit(n0.den);
        if (!den.ok) return den;
        if (hasVariablePart(den.form)) return { ok: false, reason: 'contains a variable in a denominator' };
        if (R.isZero(den.form.b)) return { ok: false, reason: 'contains division by zero' };
        return { ok: true, form: scaleForm(num.form, R.inv(den.form.b)) };
      }
      case 'pow': {
        const expConst = constantExact(n0.exp);
        if (expConst !== null && R.isInteger(expConst)) {
          const e = expConst.n;
          if (e === 0n) return { ok: true, form: { a: new Array(n).fill(R.ZERO), b: R.ONE } };
          if (e === 1n) return visit(n0.base);
          const base = visit(n0.base);
          if (!base.ok) return base;
          if (hasVariablePart(base.form)) {
            if (e < 0n) return { ok: false, reason: 'contains a variable in a denominator' };
            return { ok: false, reason: 'contains a nonlinear power of a variable' };
          }
          return { ok: true, form: { a: new Array(n).fill(R.ZERO), b: R.powInt(base.form.b, e) } };
        }
        if (A.freeVariables(n0).length === 0) {
          const value = A.evaluateExact(n0, {});
          if (value !== null) return { ok: true, form: { a: new Array(n).fill(R.ZERO), b: value } };
        }
        return { ok: false, reason: 'contains a variable exponent' };
      }
      case 'call':
      case 'factorial':
      case 'degree': {
        if (A.freeVariables(n0).length === 0) {
          const value = A.evaluateExact(n0, {});
          if (value !== null) return { ok: true, form: { a: new Array(n).fill(R.ZERO), b: value } };
          return { ok: false, reason: `contains the non-rational constant '${n0.name ?? n0.type}'` };
        }
        return { ok: false, reason: `contains the nonlinear function '${n0.name ?? n0.type}'` };
      }
      case 'percent': {
        const r = visit(n0.arg);
        return r.ok ? { ok: true, form: scaleForm(r.form, R.rational(1n, 100n)) } : r;
      }
      default:
        return { ok: false, reason: `unsupported expression '${n0.type}'` };
    }
  };

  const res = visit(node);
  if (!res.ok) return res;
  return { ok: true, a: res.form.a, b: res.form.b };
}

// ---------------------------------------------------------------------------
// Exact row reduction
// ---------------------------------------------------------------------------

function fmtRat(r) {
  if (R.isInteger(r)) return r.n.toString();
  return `${r.n.toString()}/${r.d.toString()}`;
}

function matrixToLatex(matrix) {
  const rows = matrix.map((row) => row.map(fmtRat).join(' & '));
  return `\\begin{pmatrix} ${rows.join(' \\\\ ')} \\end{pmatrix}`;
}

/**
 * Solve the linear system given as rows `{ coeffs: Rational[], constant: Rational }`
 * representing sum(coeffs[i] * x_i) = constant.
 *
 * Returns a structured result:
 *   { status: 'unique'|'infinite'|'inconsistent', variables, rref, rank, ... }
 */
export function solveLinearRows(rows, variables, opts = {}) {
  const n = variables.length;
  const m = rows.length;
  const maxSteps = opts.maxSteps ?? 80;
  const steps = [];
  const addStep = (rule, detail, latex = '') => {
    if (steps.length < maxSteps) steps.push({ rule, detail, latex });
  };
  if (m === 0 || n === 0) {
    return {
      status: 'inconsistent', variables, rank: 0, rankAug: 0, rref: [], solution: null,
      particular: null, parametrization: null, freeVariables: [], steps: [],
      message: 'The system has no equations or no variables.',
    };
  }
  let matrix = rows.map((row) => [...row.coeffs, row.constant]);
  if (opts.includeInitialStep !== false) {
    addStep('Write the augmented matrix', 'Each row holds the coefficients of the variables followed by the constant term.', matrixToLatex(matrix));
  }

  let pivotRow = 0;
  const pivotCols = [];
  for (let col = 0; col < n && pivotRow < m; col += 1) {
    // Pick the first non-zero entry in this column (exact arithmetic needs no
    // pivoting for size, but a non-zero row must exist below the current one).
    let sel = -1;
    for (let r = pivotRow; r < m; r += 1) {
      if (!R.isZero(matrix[r][col])) { sel = r; break; }
    }
    if (sel < 0) continue;
    if (sel !== pivotRow) {
      const tmp = matrix[pivotRow];
      matrix[pivotRow] = matrix[sel];
      matrix[sel] = tmp;
      addStep('Swap rows', `R${pivotRow + 1} ↔ R${sel + 1}`, matrixToLatex(matrix));
    }
    const pivot = matrix[pivotRow][col];
    if (!R.isOne(pivot)) {
      matrix[pivotRow] = matrix[pivotRow].map((v) => R.div(v, pivot));
      addStep('Normalize the pivot row', `R${pivotRow + 1} ← R${pivotRow + 1} ÷ (${fmtRat(pivot)})`, matrixToLatex(matrix));
    }
    // Eliminate the column from every other row.
    for (let r = 0; r < m; r += 1) {
      if (r === pivotRow) continue;
      const factor = matrix[r][col];
      if (R.isZero(factor)) continue;
      matrix[r] = matrix[r].map((v, j) => R.sub(v, R.mul(factor, matrix[pivotRow][j])));
      const sign = R.sign(factor) < 0 ? '+' : '−';
      const mag = R.abs(factor);
      const coeff = R.isOne(mag) ? '' : `${fmtRat(mag)} `;
      addStep('Eliminate a column entry', `R${r + 1} ← R${r + 1} ${sign} ${coeff}R${pivotRow + 1}`, matrixToLatex(matrix));
    }
    pivotCols.push(col);
    pivotRow += 1;
  }

  const rank = pivotCols.length;
  let inconsistent = false;
  for (let r = 0; r < m; r += 1) {
    let allZero = true;
    for (let c = 0; c < n; c += 1) {
      if (!R.isZero(matrix[r][c])) { allZero = false; break; }
    }
    if (allZero && !R.isZero(matrix[r][n])) { inconsistent = true; break; }
  }
  const rankAug = rank + (inconsistent ? 1 : 0);

  if (inconsistent) {
    addStep('Inspect the reduced matrix', 'A row of the form [0 … 0 | c] with c ≠ 0 appears, so the equations contradict each other.', matrixToLatex(matrix));
    return {
      status: 'inconsistent',
      variables,
      rank,
      rankAug,
      rref: matrix,
      solution: null,
      particular: null,
      parametrization: null,
      freeVariables: [],
      steps,
      message: 'No solution: the equations are inconsistent.',
    };
  }

  const pivotOfRow = new Map(pivotCols.map((col, r) => [r, col]));
  const pivotSet = new Set(pivotCols);
  const freeCols = [];
  for (let c = 0; c < n; c += 1) if (!pivotSet.has(c)) freeCols.push(c);
  const freeVariables = freeCols.map((c) => variables[c]);

  const particular = {};
  const parametrization = {};
  for (let c = 0; c < n; c += 1) {
    if (!pivotSet.has(c)) {
      particular[variables[c]] = R.ZERO;
      const coeffs = {};
      for (const f of freeCols) coeffs[variables[f]] = f === c ? R.ONE : R.ZERO;
      parametrization[variables[c]] = { constant: R.ZERO, coefficients: coeffs };
    }
  }
  for (let r = 0; r < rank; r += 1) {
    const col = pivotOfRow.get(r);
    const name = variables[col];
    particular[name] = matrix[r][n];
    const coeffs = {};
    for (const f of freeCols) coeffs[variables[f]] = R.neg(matrix[r][f]);
    parametrization[name] = { constant: matrix[r][n], coefficients: coeffs };
  }

  if (freeCols.length === 0) {
    const solution = {};
    for (let c = 0; c < n; c += 1) solution[variables[c]] = particular[variables[c]];
    addStep('Read the reduced row echelon form', 'Every variable is a pivot variable, so the solution is unique.', matrixToLatex(matrix));
    return {
      status: 'unique',
      variables,
      rank,
      rankAug,
      rref: matrix,
      solution,
      particular,
      parametrization,
      freeVariables: [],
      steps,
      message: null,
    };
  }

  addStep('Read the reduced row echelon form', `The system is consistent with ${freeCols.length} free variable${freeCols.length === 1 ? '' : 's'}: ${freeVariables.join(', ')}.`, matrixToLatex(matrix));
  return {
    status: 'infinite',
    variables,
    rank,
    rankAug,
    rref: matrix,
    solution: null,
    particular,
    parametrization,
    freeVariables,
    steps,
    message: 'Infinitely many solutions; the free variables parametrise the solution set.',
  };
}

/**
 * Solve a system of equation AST nodes ({ lhs, rhs }) exactly over the
 * rationals.  Returns `{ status: 'nonlinear', reason }` when any equation is
 * not linear in the supplied variables.
 */
export function solveLinearSystem(equations, variables, opts = {}) {
  const rows = [];
  for (let i = 0; i < equations.length; i += 1) {
    const eq = equations[i];
    const lhs = eq.lhs ?? eq;
    const rhs = eq.rhs ?? A.int(0);
    const diff = A.sub(lhs, rhs);
    const form = linearForm(diff, variables);
    if (!form.ok) return { status: 'nonlinear', reason: form.reason, equationIndex: i };
    rows.push({ coeffs: form.a, constant: R.neg(form.b) });
  }
  return solveLinearRows(rows, variables, opts);
}

export function formatParametrizationString(param, variable) {
  const { constant, coefficients } = param;
  const terms = [];
  let text = '';
  if (!R.isZero(constant)) text = fmtRat(constant);
  for (const [name, coeff] of Object.entries(coefficients)) {
    if (R.isZero(coeff)) continue;
    const negative = coeff.n < 0n;
    const abs = R.abs(coeff);
    const body = R.isOne(abs) ? name : (R.isInteger(abs) ? `${R.toString(abs)}${name}` : `(${R.toString(abs)})${name}`);
    if (!text) text = negative ? `-${body}` : body;
    else text += negative ? ` - ${body}` : ` + ${body}`;
  }
  return text || '0';
}

export function formatParametrizationLatex(param, variable) {
  const { constant, coefficients } = param;
  const parts = [];
  if (!R.isZero(constant)) parts.push(fmtRatLatex(constant));
  for (const [name, coeff] of Object.entries(coefficients)) {
    if (R.isZero(coeff)) continue;
    const negative = coeff.n < 0n;
    const abs = R.abs(coeff);
    const body = R.isOne(abs) ? name : `${fmtRatLatex(abs)}${name}`;
    if (parts.length === 0) parts.push(negative ? `-${body}` : body);
    else parts.push(negative ? `- ${body}` : `+ ${body}`);
  }
  return parts.length ? parts.join(' ') : '0';
}

function fmtRatLatex(r) {
  if (R.isInteger(r)) return r.n < 0n ? `-${(-r.n).toString()}` : r.n.toString();
  const sign = r.n < 0n ? '-' : '';
  const n = r.n < 0n ? -r.n : r.n;
  return `${sign}\\frac{${n.toString()}}{${r.d.toString()}}`;
}

export default {
  linearForm, solveLinearRows, solveLinearSystem, formatParametrizationString,
  formatParametrizationLatex,
};
