/**
 * High-level equation solver.
 *
 * Public entry points:
 *   solveEquation(input, options)   one equation (or expression = 0)
 *   solveSystem(input, options)     a system of equations
 *   solvePolynomial(coeffs, opts)   polynomial roots directly
 *   solveNumeric(equation, opts)    numeric root finding on a bracket or seed
 *   solve(input, options)           auto-detect equation / system / expression
 *
 * Result objects mirror the fields returned by the Python solve tool
 * (`ok`, `tool`, `type`, `variable`, `equation`, `equation_latex`,
 * `solutions`, `solutions_latex`, `result`, `latex`, `steps`, `verified`,
 * `summary`) and add exactness metadata (`status`, `solution_details`,
 * `solutions_numeric`, `extraneous`, `method`, `warnings`).
 */

import * as R from './rational.js';
import * as C from './complex.js';
import * as A from './ast.js';
import * as P from './parser.js';
import * as Poly from './polynomial.js';
import * as Roots from './roots.js';
import * as Linear from './linear.js';
import * as Nonlinear from './nonlinear.js';
import * as Latex from './latex.js';

const PREFERRED_VARIABLES = ['x', 'y', 'z', 't', 'n', 'k'];

function chooseVariable(freeVars, requested) {
  if (requested && freeVars.includes(requested)) return requested;
  if (requested && freeVars.length === 1) return freeVars[0];
  for (const name of PREFERRED_VARIABLES) {
    if (freeVars.includes(name)) return name;
  }
  return freeVars[0] ?? requested ?? 'x';
}

function baseResult(extra = {}) {
  return {
    ok: true,
    tool: 'solve_equation',
    type: 'single',
    status: 'solved',
    variable: null,
    variables: null,
    equation: '',
    equation_latex: '',
    solutions: [],
    solutions_latex: [],
    solutions_exact: [],
    solutions_numeric: [],
    solution_details: [],
    result: '',
    latex: '',
    result_latex: '',
    summary: '',
    steps: [],
    verified: false,
    method: '',
    extraneous: [],
    warnings: [],
    ...extra,
  };
}

function errorResult(message, code = 'solve_error', extra = {}) {
  return {
    ok: false,
    tool: 'solve_equation',
    error: message,
    code,
    ...extra,
  };
}

function cleanTiny(x, scale = 1) {
  if (!Number.isFinite(x)) return x;
  return Math.abs(x) <= 1e-12 * Math.max(1, scale) ? 0 : x;
}

function approxStrings(re, im, precision = 10) {
  const reR = C.roundSig(re, precision);
  const imR = C.roundSig(im, precision);
  const reStr = C.formatNumber(reR, precision);
  if (Math.abs(imR) <= 1e-12 * Math.max(1, Math.abs(reR))) {
    return { plain: reStr, latex: reStr };
  }
  const absIm = Math.abs(imR);
  const imBody = Math.abs(absIm - 1) < 1e-12 ? 'i' : `${C.formatNumber(absIm, precision)}i`;
  if (Math.abs(reR) <= 1e-12 * Math.max(1, Math.abs(imR))) {
    return { plain: imR < 0 ? `-${imBody}` : imBody, latex: imR < 0 ? `-${imBody}` : imBody };
  }
  const sign = imR < 0 ? ' - ' : ' + ';
  return { plain: `${reStr}${sign}${imBody}`, latex: `${reStr}${sign}${imBody}` };
}

function makeExactRecord(node, opts = {}) {
  const numericRaw = A.evaluateComplex(node, {});
  const re = cleanTiny(numericRaw.re, Math.abs(numericRaw.re));
  const im = cleanTiny(numericRaw.im, Math.max(1, Math.abs(numericRaw.re)));
  return {
    node,
    exact: true,
    numeric: { re, im },
    multiplicity: opts.multiplicity ?? 1,
    method: opts.method ?? 'exact',
    latex: Latex.toLatex(node),
    plain: Latex.toPlain(node),
    rationalValue: node.type === 'num' ? node.value : null,
    valid: true,
    residual: 0,
  };
}

function makeNumericRecord(re, im, opts = {}) {
  const str = approxStrings(re, im, opts.precision ?? 10);
  return {
    node: null,
    exact: false,
    numeric: { re, im },
    multiplicity: opts.multiplicity ?? 1,
    method: opts.method ?? 'numeric',
    latex: str.latex,
    plain: str.plain,
    rationalValue: null,
    valid: true,
    residual: null,
  };
}

function isRealRecord(rec) {
  return Math.abs(rec.numeric.im) <= 1e-8 * Math.max(1, Math.abs(rec.numeric.re));
}

function sortRecords(records) {
  return records.slice().sort((a, b) => {
    const ar = isRealRecord(a);
    const br = isRealRecord(b);
    if (ar !== br) return ar ? -1 : 1;
    if (a.numeric.re !== b.numeric.re) return a.numeric.re - b.numeric.re;
    if (a.numeric.im !== b.numeric.im) return a.numeric.im - b.numeric.im;
    return 0;
  });
}

function dedupeRecords(records, tol = 1e-7) {
  const out = [];
  for (const rec of records) {
    const existing = out.find((r) => {
      const scale = Math.max(1, Math.abs(r.numeric.re), Math.abs(r.numeric.im), Math.abs(rec.numeric.re), Math.abs(rec.numeric.im));
      const dist = Math.hypot(r.numeric.re - rec.numeric.re, r.numeric.im - rec.numeric.im);
      return dist <= tol * scale;
    });
    if (existing) {
      existing.multiplicity = Math.max(existing.multiplicity, rec.multiplicity);
      if (rec.exact && !existing.exact) {
        existing.exact = true;
        existing.node = rec.node;
        existing.latex = rec.latex;
        existing.plain = rec.plain;
        existing.rationalValue = rec.rationalValue;
        existing.method = rec.method;
      }
    } else out.push(rec);
  }
  return out;
}

// ---------------------------------------------------------------------------
// Verification
// ---------------------------------------------------------------------------

function complexAbs(z) {
  return Math.hypot(z.re, z.im);
}

function verifyRecord(record, eq, varName) {
  const diff = A.sub(eq.lhs, eq.rhs);
  if (record.node && record.node.type === 'num') {
    const exact = A.evaluateExact(diff, { [varName]: record.node.value });
    if (exact !== null) {
      record.valid = R.isZero(exact);
      record.residual = record.valid ? 0 : NaN;
      return record;
    }
  }
  const env = { [varName]: record.numeric };
  const lv = A.evaluateComplex(eq.lhs, env);
  const rv = A.evaluateComplex(eq.rhs, env);
  const residual = Math.hypot(lv.re - rv.re, lv.im - rv.im);
  const scale = Math.max(1, complexAbs(lv), complexAbs(rv));
  record.residual = residual;
  record.valid = Number.isFinite(residual) && residual <= 1e-6 * scale;
  return record;
}

// ---------------------------------------------------------------------------
// User-defined functions
// ---------------------------------------------------------------------------

function normalizeFunctionDefinition(name, def) {
  if (typeof def === 'string') {
    return { params: ['x'], body: P.parseExpression(def) };
  }
  if (A.isNode(def)) {
    return { params: ['x'], body: def };
  }
  if (def && typeof def === 'object') {
    let params = ['x'];
    if (Array.isArray(def.params)) params = def.params.map(String);
    else if (typeof def.params === 'string') params = def.params.split(',').map((x) => x.trim()).filter(Boolean);
    if (params.length === 0) throw new Error(`Function '${name}' needs at least one parameter`);
    let body = def.body ?? def.expression ?? def.expr;
    if (typeof body === 'string') body = P.parseExpression(body);
    if (!A.isNode(body)) throw new Error(`Function '${name}' is missing a body expression`);
    return { params, body };
  }
  throw new Error(`Invalid definition for function '${name}'`);
}

function prepareFunctions(functions) {
  if (!functions) return new Map();
  if (functions instanceof Map) return functions;
  const map = new Map();
  for (const [name, def] of Object.entries(functions)) {
    map.set(name, normalizeFunctionDefinition(name, def));
  }
  return map;
}

function expandUserFunctions(node, functions, depth = 0) {
  if (!functions || functions.size === 0) return node;
  if (depth > 25) throw new Error('User-defined function nesting is too deep');
  switch (node.type) {
    case 'call': {
      const args = node.args.map((a) => expandUserFunctions(a, functions, depth));
      const def = functions.get(node.name);
      if (def) {
        if (args.length !== def.params.length) {
          throw new Error(`Function '${node.name}' expects ${def.params.length} argument${def.params.length === 1 ? '' : 's'}, got ${args.length}`);
        }
        const replacements = new Map(def.params.map((param, i) => [param, args[i]]));
        const body = A.substitute(def.body, replacements);
        return expandUserFunctions(body, functions, depth + 1);
      }
      return A.call(node.name, args);
    }
    case 'add': return A.addList(node.args.map((a) => expandUserFunctions(a, functions, depth)));
    case 'mul': return A.mulList(node.args.map((a) => expandUserFunctions(a, functions, depth)));
    case 'div': return A.div(expandUserFunctions(node.num, functions, depth), expandUserFunctions(node.den, functions, depth));
    case 'pow': return A.pow(expandUserFunctions(node.base, functions, depth), expandUserFunctions(node.exp, functions, depth));
    case 'neg': return A.neg(expandUserFunctions(node.arg, functions, depth));
    case 'factorial': return A.factorial(expandUserFunctions(node.arg, functions, depth));
    case 'percent': return A.percent(expandUserFunctions(node.arg, functions, depth));
    case 'degree': return A.degree(expandUserFunctions(node.arg, functions, depth));
    default: return A.cloneNode(node);
  }
}

function unknownFunctionsIn(node, functions) {
  const unknown = new Set();
  A.walk(node, (n) => {
    if (n.type === 'call' && !P.KNOWN_FUNCTIONS.has(n.name) && !(functions && functions.has(n.name))) {
      unknown.add(n.name);
    }
  });
  return [...unknown];
}

/** Verify a candidate value in an equation by exact or high-accuracy substitution. */
export function verifySolution(equation, variable, value, options = {}) {
  let eq;
  try {
    if (typeof equation === 'string') {
      const parsed = P.parseProblem(equation);
      if (parsed.kind === 'system') return { ok: false, valid: false, error: 'Expected a single equation.', code: 'invalid_input' };
      eq = parsed.kind === 'equation' ? parsed.equation : { lhs: parsed.expr, rhs: A.int(0) };
    } else if (equation && (equation.type === 'equation' || ('lhs' in equation && 'rhs' in equation))) {
      eq = equation;
    } else {
      eq = { lhs: equation, rhs: A.int(0) };
    }
  } catch (err) {
    return { ok: false, valid: false, error: err.message, code: 'parse_error' };
  }
  let functions;
  try {
    functions = prepareFunctions(options.functions);
  } catch (err) {
    return { ok: false, valid: false, error: err.message, code: 'invalid_function' };
  }
  let diff;
  try {
    eq = { ...eq, lhs: expandUserFunctions(eq.lhs, functions), rhs: expandUserFunctions(eq.rhs, functions) };
    diff = A.sub(eq.lhs, eq.rhs);
  } catch (err) {
    return { ok: false, valid: false, error: err.message, code: 'invalid_function' };
  }
  const unknown = unknownFunctionsIn(diff, functions);
  if (unknown.length > 0) {
    return { ok: false, valid: false, error: `Unknown function${unknown.length === 1 ? '' : 's'}: ${unknown.join(', ')}`, code: 'unknown_function' };
  }
  const vars = A.freeVariables(diff);
  const name = variable || vars[0] || 'x';
  let replacementNode;
  let numeric;
  if (A.isNode(value)) {
    replacementNode = value;
    numeric = A.evaluateComplex(value, {});
  } else if (R.isRational(value)) {
    replacementNode = A.num(value);
    numeric = { re: R.toNumber(value), im: 0 };
  } else if (typeof value === 'number') {
    numeric = { re: value, im: 0 };
    replacementNode = null;
  } else if (typeof value === 'string') {
    try {
      const node = P.parseExpression(value);
      replacementNode = node;
      numeric = A.evaluateComplex(node, {});
    } catch (err) {
      return { ok: false, valid: false, error: err.message, code: 'parse_error' };
    }
  } else if (value && typeof value === 'object' && 're' in value) {
    numeric = { re: value.re, im: value.im };
    replacementNode = null;
  } else {
    return { ok: false, valid: false, error: 'Unsupported candidate value', code: 'invalid_value' };
  }
  let exactCandidate = replacementNode;
  if (!exactCandidate && numeric && numeric.im === 0 && Number.isFinite(numeric.re)) {
    try { exactCandidate = A.num(R.fromNumber(numeric.re)); } catch { exactCandidate = null; }
  }
  if (exactCandidate) {
    const exact = A.evaluateExact(diff, { [name]: exactCandidate });
    if (exact !== null) {
      const zero = R.isZero(exact);
      return { ok: true, valid: zero, exact: true, residual: zero ? 0 : Math.abs(R.toNumber(exact)) };
    }
  }
  const env = { [name]: numeric };
  const lv = A.evaluateComplex(eq.lhs, env);
  const rv = A.evaluateComplex(eq.rhs, env);
  const residual = Math.hypot(lv.re - rv.re, lv.im - rv.im);
  const scale = Math.max(1, complexAbs(lv), complexAbs(rv));
  return {
    ok: true,
    valid: Number.isFinite(residual) && residual <= 1e-6 * scale,
    exact: false,
    residual,
    lhs: lv,
    rhs: rv,
  };
}

// ---------------------------------------------------------------------------
// Polynomial solving with steps
// ---------------------------------------------------------------------------

function fmtRatPlain(r) { return R.toString(r); }
function fmtRatLatex(r) {
  if (R.isInteger(r)) return r.n.toString();
  const sign = r.n < 0n ? '-' : '';
  const n = r.n < 0n ? -r.n : r.n;
  return `${sign}\\frac{${n.toString()}}{${r.d.toString()}}`;
}

function linearSteps(p, varName, root) {
  const a = p[1];
  const b = p[0];
  const rhsVal = R.neg(b);
  const polyText = Poly.polyToString(p, varName);
  const polyTex = Latex.toLatex(Poly.polyToNode(p, varName));
  const aText = R.isOne(a) ? '' : fmtRatPlain(a);
  const lhsText = `${R.isOne(a) ? '' : `(${fmtRatPlain(a)})`}${varName}`;
  const aLatex = R.isOne(a) ? varName : `${fmtRatLatex(a)}${varName}`;
  return [
    { rule: 'Write in standard form', detail: `Move every term to one side: ${polyText} = 0.`, latex: `${polyTex} = 0` },
    { rule: 'Isolate the variable term', detail: `${lhsText} = ${fmtRatPlain(rhsVal)}.`, latex: `${aLatex} = ${fmtRatLatex(rhsVal)}` },
    {
      rule: 'Divide by the coefficient',
      detail: `${varName} = (${fmtRatPlain(rhsVal)}) / (${fmtRatPlain(a)}) = ${fmtRatPlain(root)}.`,
      latex: `${varName} = ${fmtRatLatex(root)}`,
    },
    { rule: 'Check', detail: `Substitute ${varName} = ${fmtRatPlain(root)} into the original equation; both sides agree.`, latex: '' },
  ];
}

function buildQuadraticRootNode(a, b, disc, sign) {
  // Returns { node, rationalValue } for one root of a x^2 + b x + c = 0.
  // disc is the exact discriminant, sign is +1 or -1.
  const den = R.mul(R.rational(2n), a);
  let realNumer = R.neg(b);
  let denSign = 1;
  if (den.n < 0n) denSign = -1;
  const denPositive = R.abs(den);
  // sqrt(|disc|) = outside * sqrt(inside) / disc.d
  const N = (disc.n < 0n ? -disc.n : disc.n) * disc.d;
  let { outside, inside } = R.squareFreePart(N);
  const s = R.isqrt(inside);
  if (s * s === inside) { outside *= s; inside = 1n; }
  // roots = realNumer/den ± sign * sqrt(|disc|)/(den)   (times i when disc < 0)
  const rp = R.div(realNumer, den);
  let cf = R.div(R.rational(BigInt(denSign * sign) * outside, disc.d), denPositive);
  if (R.isZero(cf)) {
    return { node: A.num(rp), rationalValue: rp };
  }
  if (disc.n > 0n && inside === 1n) {
    const value = R.add(rp, cf);
    return { node: A.num(value), rationalValue: value };
  }
  const L = R.lcm(rp.d, cf.d);
  const Aint = rp.n * (L / rp.d);
  const Bint = cf.n * (L / cf.d);
  const sqrtNode = inside === 1n ? null : A.call('sqrt', [A.num(R.rational(inside))]);
  let imagNode;
  if (disc.n > 0n) {
    imagNode = sqrtNode ? A.mul(A.num(R.rational(Bint)), sqrtNode) : A.num(R.rational(Bint));
  } else {
    const factors = [A.num(R.rational(Bint)), A.IMAG];
    if (sqrtNode) factors.push(sqrtNode);
    imagNode = A.mulList(factors);
  }
  let numerator;
  if (Aint === 0n) numerator = imagNode;
  else numerator = { type: 'add', args: [A.num(R.rational(Aint)), imagNode] };
  if (L === 1n) return { node: numerator, rationalValue: null };
  return { node: A.div(numerator, A.num(R.rational(L))), rationalValue: null };
}

function quadraticSolve(pInput, varName, opts = {}) {
  let p = pInput;
  const steps = [];
  let flipped = false;
  if (p[2].n < 0n) {
    p = Poly.neg(p);
    flipped = true;
  }
  const c = p[0];
  const b = p[1];
  const a = p[2];
  const disc = R.sub(R.mul(b, b), R.mul(R.rational(4n), R.mul(a, c)));
  steps.push({
    rule: 'Write in standard form',
    detail: `${Poly.polyToString(p, varName)} = 0${flipped ? ' (multiply by −1 to make the leading coefficient positive)' : ''}.`,
    latex: `${Latex.toLatex(Poly.polyToNode(p, varName))} = 0`,
  });
  steps.push({
    rule: 'Identify coefficients',
    detail: `a = ${fmtRatPlain(a)}, b = ${fmtRatPlain(b)}, c = ${fmtRatPlain(c)} for a${varName}² + b${varName} + c = 0.`,
    latex: `a = ${fmtRatLatex(a)},\\quad b = ${fmtRatLatex(b)},\\quad c = ${fmtRatLatex(c)}`,
  });
  steps.push({
    rule: 'Compute the discriminant',
    detail: `Δ = b² − 4ac = (${fmtRatPlain(b)})² − 4(${fmtRatPlain(a)})(${fmtRatPlain(c)}) = ${fmtRatPlain(disc)}.`,
    latex: `\\Delta = ${fmtRatLatex(disc)}`,
  });
  const discRoot = R.sqrtExact(disc);
  const sqrtDetail = discRoot !== null ? `${fmtRatPlain(discRoot)}` : `√(${fmtRatPlain(disc)})`;
  const sqrtLatex = discRoot !== null ? fmtRatLatex(discRoot) : `\\sqrt{${fmtRatLatex(disc)}}`;
  steps.push({
    rule: 'Apply the quadratic formula',
    detail: `${varName} = (−b ± √Δ) / (2a) = (${fmtRatPlain(R.neg(b))} ± ${sqrtDetail}) / ${fmtRatPlain(R.mul(R.rational(2n), a))}.`,
    latex: `${varName} = \\frac{${fmtRatLatex(R.neg(b))} \\pm ${sqrtLatex}}{${fmtRatLatex(R.mul(R.rational(2n), a))}}`,
  });
  let records = [];
  if (R.isZero(disc)) {
    steps.push({ rule: 'Interpret the discriminant', detail: 'Δ = 0: the equation has one repeated real solution.', latex: '' });
    const root = R.div(R.neg(b), R.mul(R.rational(2n), a));
    records.push(makeExactRecord(A.num(root), { multiplicity: 2, method: 'quadratic-formula' }));
  } else {
    if (R.sign(disc) > 0) {
      steps.push({ rule: 'Interpret the discriminant', detail: 'Δ > 0: the equation has two distinct real solutions.', latex: '' });
    } else {
      steps.push({ rule: 'Interpret the discriminant', detail: 'Δ < 0: the equation has two complex-conjugate solutions.', latex: '' });
    }
    for (const sign of [1, -1]) {
      const { node, rationalValue } = buildQuadraticRootNode(a, b, disc, sign);
      const rec = makeExactRecord(node, { method: 'quadratic-formula' });
      rec.rationalValue = rationalValue;
      records.push(rec);
    }
    records = dedupeRecords(records, 1e-9);
  }
  // Factorisation step when both roots are rational.
  if (records.length === 2 && records.every((r) => r.node && r.node.type === 'num')) {
    const roots = records.map((r) => r.node.value);
    const factors = roots.map((r) => A.sub(A.variable(varName), A.num(r)));
    if (!R.isOne(a)) factors.unshift(A.num(a));
    const prod = A.mulList(factors);
    steps.push({
      rule: 'Factor the quadratic',
      detail: `${Latex.toPlain(prod)} = 0.`,
      latex: `${Latex.toLatex(prod)} = 0`,
    });
  }
  steps.push(...stateAndCheckSteps(varName, records, opts));
  return { records, steps, method: 'quadratic-formula' };
}

function stateAndCheckSteps(varName, records, opts = {}) {
  const steps = [];
  if (records.length === 0) {
    steps.push({ rule: 'State solutions', detail: 'No solution satisfies the equation.', latex: '' });
    return steps;
  }
  const sorted = sortRecords(records);
  steps.push({
    rule: 'State solutions',
    detail: Latex.solutionsSummary(varName, sorted.map((r) => r.node).filter(Boolean)) && sorted.every((r) => r.node)
      ? Latex.solutionsSummary(varName, sorted.map((r) => r.node))
      : `${varName} = ${sorted.map((r) => r.plain).join(', ')}`,
    latex: sorted.map((r) => `${varName} = ${r.latex}`).join(', '),
  });
  steps.push({
    rule: 'Check',
    detail: `Substitute ${sorted.length === 1 ? 'the solution' : 'each solution'} back into the original equation.`,
    latex: '',
  });
  return steps;
}

/**
 * Solve a polynomial with rational coefficients, producing exact solutions
 * where possible (rational roots, quadratic formula) and numerical roots via
 * Aberth-Ehrlich otherwise.
 */
export function solvePolynomialCore(pInput, varName = 'x', opts = {}) {
  const p = Poly.clonePoly(pInput);
  const deg = Poly.degree(p);
  if (deg < 0) {
    return {
      ok: true,
      identity: true,
      status: 'identity',
      records: [],
      steps: [{ rule: 'Simplify', detail: 'The expression is identically zero, so every value satisfies the equation.', latex: '' }],
      method: 'identity',
      warnings: [],
    };
  }
  if (deg === 0) {
    return {
      ok: true,
      status: 'no_solution',
      records: [],
      steps: [{ rule: 'Simplify', detail: `The equation reduces to ${fmtRatPlain(p[0])} = 0, which is false.`, latex: `${fmtRatLatex(p[0])} = 0` }],
      method: 'constant',
      warnings: [],
    };
  }
  if (deg > (opts.maxDegree ?? 64)) {
    return { ok: false, code: 'degree_too_high', error: `Polynomial degree ${deg} exceeds the supported maximum of ${opts.maxDegree ?? 64}.`, records: [], steps: [] };
  }
  if (deg === 1) {
    const root = R.div(R.neg(p[0]), p[1]);
    const records = [makeExactRecord(A.num(root), { multiplicity: 1, method: 'linear' })];
    return { ok: true, status: 'solved', records, steps: linearSteps(p, varName, root), method: 'linear', warnings: [] };
  }
  if (deg === 2) {
    const q = quadraticSolve(p, varName, opts);
    return { ok: true, status: 'solved', records: q.records, steps: q.steps, method: q.method, warnings: [] };
  }

  const steps = [];
  const warnings = [];
  const polyText = Poly.polyToString(p, varName);
  steps.push({
    rule: 'Write in standard form',
    detail: `Move every term to one side: ${polyText} = 0.`,
    latex: `${Latex.toLatex(Poly.polyToNode(p, varName))} = 0`,
  });

  const extraction = Poly.extractRationalRoots(p);
  let remaining = extraction.remaining;
  let records = [];
  for (const { root, multiplicity } of extraction.roots) {
    records.push(makeExactRecord(A.num(root), { multiplicity, method: 'rational-root-theorem' }));
  }
  let method = 'rational-root-theorem';
  if (extraction.candidatesComplete) {
    if (extraction.roots.length > 0) {
      steps.push({
        rule: 'Apply the rational root theorem',
        detail: `Candidate roots are ± divisors of the constant term divided by divisors of the leading coefficient. Found rational roots: ${extraction.roots.map((r) => `${fmtRatPlain(r.root)}${r.multiplicity > 1 ? ` (multiplicity ${r.multiplicity})` : ''}`).join(', ')}.`,
        latex: '',
      });
      // Show factorisation by the rational roots.
      const factorNodes = [];
      for (const { root, multiplicity } of extraction.roots) {
        const linear = A.sub(A.variable(varName), A.num(root));
        for (let k = 0; k < multiplicity; k += 1) factorNodes.push(linear);
      }
      if (remaining.length > 0) factorNodes.push(Poly.polyToNode(remaining, varName));
      const factored = A.mulList(factorNodes);
      steps.push({
        rule: 'Factor out the rational roots',
        detail: `${Latex.toPlain(factored)} = 0.`,
        latex: `${Latex.toLatex(factored)} = 0`,
      });
    } else {
      steps.push({
        rule: 'Apply the rational root theorem',
        detail: 'No rational roots exist: every candidate ± divisor of the constant term divided by a divisor of the leading coefficient fails.',
        latex: '',
      });
    }
  } else {
    warnings.push('The integer coefficients were too large to enumerate all rational-root candidates; a numeric method was used.');
    steps.push({
      rule: 'Apply the rational root theorem',
      detail: 'The coefficients are too large to enumerate every candidate; numerical root finding is used instead.',
      latex: '',
    });
  }

  let remainingMethod = null;
  if (remaining.length > 1) {
    const remDeg = Poly.degree(remaining);
    if (remDeg === 1) {
      const root = R.div(R.neg(remaining[0]), remaining[1]);
      records.push(makeExactRecord(A.num(root), { multiplicity: 1, method: 'linear' }));
      remainingMethod = 'linear';
    } else if (remDeg === 2) {
      const q = quadraticSolve(remaining, varName, opts);
      // Add only the coefficient/discriminant/formula steps from the quadratic.
      steps.push(...q.steps.filter((s) => ['Write in standard form', 'Identify coefficients', 'Compute the discriminant', 'Apply the quadratic formula', 'Interpret the discriminant', 'Factor the quadratic'].includes(s.rule)));
      records.push(...q.records);
      remainingMethod = 'quadratic-formula';
    } else {
      // Repeated factors: solve the square-free part (better conditioned) and
      // recover multiplicities from the original factor.
      const sq = Poly.squareFreePartPolynomial(remaining);
      if (!sq.hasRepeated && remDeg === 4) {
        const quarticFactors = Poly.factorQuartic(remaining);
        if (quarticFactors) {
          const [q1, q2] = quarticFactors;
          const r1 = quadraticSolve(q1, varName, opts);
          const r2 = quadraticSolve(q2, varName, opts);
          records.push(...r1.records, ...r2.records);
          steps.push({
            rule: 'Factor the quartic over the rationals',
            detail: `${Poly.polyToString(remaining, varName)} = (${Poly.polyToString(q1, varName)})(${Poly.polyToString(q2, varName)}).`,
            latex: `\left(${Latex.toLatex(Poly.polyToNode(q1, varName))}\right)\left(${Latex.toLatex(Poly.polyToNode(q2, varName))}\right)`,
          });
          steps.push(...r1.steps.filter((s) => ['Compute the discriminant', 'Apply the quadratic formula', 'Interpret the discriminant'].includes(s.rule)));
          steps.push(...r2.steps.filter((s) => ['Compute the discriminant', 'Apply the quadratic formula', 'Interpret the discriminant'].includes(s.rule)));
          remainingMethod = 'quartic-factorisation';
          method = 'quartic-factorisation';
        }
      }
      if (remainingMethod !== 'quartic-factorisation') {
      if (sq.hasRepeated && Poly.degree(sq.squareFree) <= 2 && Poly.degree(sq.squareFree) >= 1) {
        const sqDeg = Poly.degree(sq.squareFree);
        const mult = Math.round(Poly.degree(remaining) / sqDeg);
        const inner = solvePolynomialCore(sq.squareFree, varName, opts);
        if (!inner.ok) return { ok: false, code: inner.code || 'numeric_failure', error: inner.error, records, steps };
        for (const rec of inner.records) records.push({ ...rec, multiplicity: rec.multiplicity * mult });
        steps.push({
          rule: 'Factor out repeated factors',
          detail: `${Poly.polyToString(remaining, varName)} = (${Poly.polyToString(sq.squareFree, varName)})^${mult}; solve the factor and count each root ${mult} times.`,
          latex: `\left(${Latex.toLatex(Poly.polyToNode(sq.squareFree, varName))}\right)^{${mult}}`,
        });
        steps.push(...inner.steps.filter((s) => !['Write in standard form', 'State solutions', 'Check'].includes(s.rule)));
        remainingMethod = 'repeated-factor';
      } else {
        const target = sq.hasRepeated ? sq.squareFree : remaining;
        const numeric = solveNumericPolynomial(target, { ...opts, method: 'aberth' });
        if (!numeric.ok) return { ok: false, code: numeric.code || 'numeric_failure', error: numeric.error, records, steps };
        for (const rec of numeric.records) {
          let mult = rec.multiplicity;
          if (sq.hasRepeated) {
            mult = Math.max(mult, multiplicityAtComplex(remaining, rec.numeric));
          }
          records.push({ ...rec, multiplicity: mult });
        }
        method = 'aberth-ehrlich';
        remainingMethod = 'aberth-ehrlich';
        steps.push({
          rule: 'Find the remaining roots numerically',
          detail: `The remaining factor ${Poly.polyToString(remaining, varName)} = 0 has degree ${remDeg}; Aberth–Ehrlich iteration converged with maximum residual ${C.formatNumber(numeric.maxResidual, 3)}.`,
          latex: '',
        });
        if (numeric.records.some((r) => r.exact)) {
          steps.push({ rule: 'Recognise algebraic roots', detail: 'A numerical root matched a small rational or Gaussian rational and was verified exactly.', latex: '' });
        }
      }
      }
    }
  }
  records = dedupeRecords(records, 1e-7);
  const sorted = sortRecords(records);
  steps.push({
    rule: 'State solutions',
    detail: `${varName} = ${sorted.map((r) => r.plain).join(', ')}`,
    latex: sorted.map((r) => `${varName} = ${r.latex}`).join(', '),
  });
  steps.push({ rule: 'Check', detail: 'Substitute each solution back into the original equation.', latex: '' });
  return { ok: true, status: 'solved', records, steps, method, remainingMethod, warnings, candidatesComplete: extraction.candidatesComplete };
}

function gaussianNode(a, b) {
  let imagPart;
  if (R.isOne(b)) imagPart = A.IMAG;
  else if (R.eq(b, R.MINUS_ONE)) imagPart = A.neg(A.IMAG);
  else imagPart = A.mul(A.num(b), A.IMAG);
  if (R.isZero(a)) return imagPart;
  return { type: 'add', args: [A.num(a), imagPart] };
}

function multiplicityAtComplex(p, z) {
  // Multiplicity of a numerical root z of p via successive derivatives.
  let cur = p;
  let k = 1;
  let maxCoeff = 0;
  for (const c of p) maxCoeff = Math.max(maxCoeff, Math.abs(R.toNumber(c)));
  const scale = Math.max(1, maxCoeff) * (1 + Math.abs(z.re) + Math.abs(z.im)) ** p.length;
  while (cur.length > 1) {
    cur = Poly.derivative(cur);
    if (cur.length <= 1) return k;
    const val = Poly.evaluateComplex(cur, z);
    if (Math.hypot(val.re, val.im) > 1e-5 * scale) return k;
    k += 1;
  }
  return k;
}

/** Numeric roots of a polynomial factor (Aberth-Ehrlich + rational snapping). */
function solveNumericPolynomial(p, opts = {}) {
  const res = Roots.aberth(p, { tolerance: opts.tolerance ?? 1e-13, maxIterations: opts.maxIterations ?? 500 });
  if (!res.ok) return { ok: false, error: res.message || 'The numerical root finder failed.', code: res.reason || 'numeric_failure' };
  const precision = opts.precision ?? 10;
  // Group nearly equal roots (multiple roots converge to clusters).
  const groups = [];
  for (const z of res.roots) {
    const g = groups.find((grp) => {
      const scale = Math.max(1, Math.abs(grp.re), Math.abs(z.re), Math.abs(grp.im), Math.abs(z.im));
      return Math.hypot(grp.re - z.re, grp.im - z.im) <= 1e-4 * scale;
    });
    if (g) { g.count += 1; g.re += z.re; g.im += z.im; }
    else groups.push({ re: z.re, im: z.im, count: 1 });
  }
  const records = [];
  for (const grp of groups) {
    let re = grp.re / grp.count;
    let im = grp.im / grp.count;
    const multiplicity = grp.count;
    // Clean numerical dust relative to the larger component.
    if (Math.abs(re) <= 1e-6 * Math.max(1, Math.abs(im))) re = 0;
    if (Math.abs(im) <= 1e-6 * Math.max(1, Math.abs(re))) im = 0;
    if (im === 0) {
      const guess = Roots.guessRational(re, { tolerance: 1e-7, maxDenominator: 1000 });
      if (guess && R.isZero(Poly.evaluate(p, guess))) {
        records.push(makeExactRecord(A.num(guess), { multiplicity, method: 'numeric-rationalized' }));
        continue;
      }
      records.push(makeNumericRecord(re, 0, { multiplicity, precision, method: 'aberth-ehrlich' }));
      continue;
    }
    // Try a Gaussian rational a + b*i and verify it exactly.
    const guessRe = re === 0 ? R.ZERO : Roots.guessRational(re, { tolerance: 1e-6, maxDenominator: 200 });
    const guessIm = Roots.guessRational(im, { tolerance: 1e-6, maxDenominator: 200 });
    if (guessRe && guessIm) {
      const val = Poly.evaluateGaussian(p, guessRe, guessIm);
      if (R.isZero(val.re) && R.isZero(val.im)) {
        records.push(makeExactRecord(gaussianNode(guessRe, guessIm), { multiplicity, method: 'numeric-rationalized' }));
        continue;
      }
    }
    records.push(makeNumericRecord(re, im, { multiplicity, precision, method: 'aberth-ehrlich' }));
  }
  return { ok: true, records, maxResidual: res.maxResidual, rootsRaw: res.roots };
}

// ---------------------------------------------------------------------------
// Radical elimination
// ---------------------------------------------------------------------------

function containsKey(node, key) {
  let found = false;
  A.walk(node, (n) => { if (A.nodeKey(n) === key) found = true; });
  return found;
}

/** Express node as a*target + b with a and b free of target, or null. */
function splitLinearInTarget(node, target) {
  const key = A.nodeKey(target);
  const collect = (n) => {
    if (A.nodeKey(n) === key) return { has: true, a: A.int(1), b: A.int(0) };
    switch (n.type) {
      case 'add': {
        let a = [];
        let b = [];
        let has = false;
        for (const arg of n.args) {
          const r = collect(arg);
          if (r === null) return null;
          if (r.has) has = true;
          a.push(r.a);
          b.push(r.b);
        }
        return { has, a: A.addList(a), b: A.addList(b) };
      }
      case 'neg': {
        const r = collect(n.arg);
        if (r === null) return null;
        return { has: r.has, a: A.neg(r.a), b: A.neg(r.b) };
      }
      case 'mul': {
        let acc = { has: false, a: A.int(0), b: A.int(1) };
        for (const arg of n.args) {
          const r = collect(arg);
          if (r === null) return null;
          if (acc.has && r.has) return null;
          if (acc.has) {
            acc = { has: true, a: A.mul(acc.a, r.b), b: A.mul(acc.b, r.b) };
          } else if (r.has) {
            acc = { has: true, a: A.mul(acc.b, r.a), b: A.mul(acc.b, r.b) };
          } else {
            acc = { has: false, a: A.int(0), b: A.mul(acc.b, r.b) };
          }
        }
        return acc;
      }
      case 'div': {
        const num = collect(n.num);
        const den = collect(n.den);
        if (num === null || den === null || den.has) return null;
        try {
          return { has: num.has, a: A.div(num.a, den.b), b: A.div(num.b, den.b) };
        } catch {
          return null;
        }
      }
      case 'pow': {
        const exp = collect(n.exp);
        if (exp === null || exp.has) return null;
        const base = collect(n.base);
        if (base === null) return null;
        if (!base.has) return base;
        const e = A.evaluateExact(n.exp, {});
        if (e !== null && R.isOne(e)) return base;
        if (e !== null && R.isZero(e)) return { has: false, a: A.int(0), b: A.int(1) };
        return null;
      }
      case 'call':
      case 'factorial':
      case 'percent':
      case 'degree': {
        if (containsKey(n, key)) return null;
        return { has: false, a: A.int(0), b: n };
      }
      default:
        return { has: false, a: A.int(0), b: n };
    }
  };
  const res = collect(node);
  return res;
}

function eliminateOneRadical(diff, varName) {
  // Find the first sqrt(...) node in the expression.
  let target = null;
  const find = (n) => {
    if (target) return;
    if (n.type === 'call' && n.name === 'sqrt') { target = n; return; }
    for (const child of A.childrenOf(n)) find(child);
  };
  find(diff);
  if (!target) return null;
  const split = splitLinearInTarget(diff, target);
  if (!split || !split.has) return null;
  const { a, b } = split;
  // a * sqrt(g) + b = 0  =>  sqrt(g) = -b/a  =>  g = (b/a)^2
  const g = target.args[0];
  let h;
  try {
    h = A.div(A.neg(b), a);
  } catch {
    return null;
  }
  const newDiff = A.sub(g, A.pow(h, A.int(2)));
  return { diff: newDiff, radical: target, a, b, isolated: h };
}

function nodeSize(node) {
  let count = 0;
  A.walk(node, () => { count += 1; });
  return count;
}

// ---------------------------------------------------------------------------
// Univariate core (polynomial, rational, absolute value, radical, numeric)
// ---------------------------------------------------------------------------

function filterAndVerifyRecords(records, eq, varName, opts, domainDen = null) {
  const kept = [];
  const extraneous = [];
  for (const rec of records) {
    // Domain exclusion for cleared denominators.
    if (domainDen && Poly.degree(domainDen) >= 0) {
      let denZero = false;
      if (rec.node && rec.node.type === 'num') {
        denZero = R.isZero(Poly.evaluate(domainDen, rec.node.value));
      } else {
        const val = Poly.evaluateComplex(domainDen, rec.numeric);
        denZero = !Number.isFinite(val.re) || Math.hypot(val.re, val.im) <= 1e-8 * Math.max(1, Math.hypot(rec.numeric.re, rec.numeric.im));
      }
      if (denZero) {
        extraneous.push({ value: rec.plain, latex: rec.latex, reason: 'makes a denominator zero' });
        continue;
      }
    }
    verifyRecord(rec, eq, varName);
    if (!rec.valid) {
      const tol = opts.verificationTolerance ?? 1e-6;
      if (!(rec.residual !== null && Number.isFinite(rec.residual) && rec.residual <= tol)) {
        extraneous.push({ value: rec.plain, latex: rec.latex, reason: 'does not satisfy the original equation' });
        continue;
      }
    }
    kept.push(rec);
  }
  return { kept, extraneous };
}

function buildSingleResult(eq, varName, records, steps, opts = {}) {
  const precision = opts.precision ?? 10;
  const realOnly = opts.realOnly === true;
  let kept = sortRecords(records);
  const filtered = [];
  if (realOnly) {
    const remaining = [];
    for (const rec of kept) {
      if (isRealRecord(rec)) remaining.push(rec);
      else filtered.push(rec);
    }
    kept = remaining;
  }
  const varLatex = Latex.toLatex(A.variable(varName));
  const sols = kept.map((r) => r.plain);
  const solsLatex = kept.map((r) => r.latex);
  let summary;
  if (kept.length === 0) {
    if (filtered.length > 0) summary = `No real solutions (the equation has ${filtered.length} complex solution${filtered.length === 1 ? '' : 's'}).`;
    else if ((opts.extraneous ?? []).length > 0) {
      summary = `No solution (${opts.extraneous.map((e) => `${varName} = ${e.value} ${e.reason}`).join('; ')})`;
    } else if ((opts.warnings ?? []).length > 0) {
      summary = `No solution found: ${opts.warnings[0]}`;
    } else summary = 'No solutions found';
  } else {
    summary = `${varName} = ${sols.join(', ')}`;
  }
  const latex = kept.map((r) => `${varLatex} = ${r.latex}`).join(', ');
  const allExact = kept.length > 0 && kept.every((r) => r.exact);
  let status;
  if (kept.length === 0) status = opts.identity ? 'identity' : 'no_solution';
  else status = allExact ? 'solved' : 'approximate';
  if (opts.statusOverride) status = opts.statusOverride;
  const verified = kept.length > 0 && kept.every((r) => r.valid !== false);
  return baseResult({
    type: opts.resultType ?? 'single',
    status,
    variable: varName,
    equation: opts.sourceText ?? eq.source ?? Latex.equationToPlain(eq),
    equation_latex: Latex.equationToLatex(opts.displayEq ?? eq),
    solutions: sols,
    solutions_latex: solsLatex,
    solutions_exact: kept.filter((r) => r.exact).map((r) => r.plain),
    solutions_numeric: kept.map((r) => ({ re: r.numeric.re, im: r.numeric.im })),
    solution_details: kept.map((r) => ({
      expression: r.plain,
      latex: r.latex,
      exact: r.exact,
      multiplicity: r.multiplicity,
      method: r.method,
      numeric: { re: r.numeric.re, im: r.numeric.im },
      valid: r.valid !== false,
      residual: r.residual,
    })),
    result: kept.length === 1 ? sols[0] : summary,
    latex,
    result_latex: latex,
    summary,
    steps,
    verified,
    method: opts.method ?? 'exact',
    extraneous: opts.extraneous ?? [],
    filtered_complex: filtered.map((r) => ({ expression: r.plain, latex: r.latex, numeric: r.numeric })),
    warnings: opts.warnings ?? [],
  });
}

function solveAbsCases(diff, eq, varName, opts, depth) {
  const split = A.rewriteFirst(
    diff,
    (n) => n.type === 'call' && n.name === 'abs' && A.freeVariables(n).includes(varName),
    (n) => [n.args[0], A.neg(n.args[0])],
  );
  if (!split.found) return null;
  const allRecords = [];
  const steps = [{
    rule: 'Split the absolute value',
    detail: 'For |A| = c with c ≥ 0, solve both A = c and A = −c, then keep only the values that satisfy the original equation.',
    latex: '',
  }];
  let subExtraneous = [];
  let subWarnings = [];
  for (let i = 0; i < split.variants.length; i += 1) {
    const variant = split.variants[i];
    const subEq = { type: 'equation', lhs: variant, rhs: A.int(0), source: variant.source };
    const sub = solveUnivariateCore(variant, eq, varName, { ...opts, __depth: depth + 1, __skipAbsSplit: true });
    if (!sub.ok) return sub;
    if (sub.identity || sub.status === 'infinite') {
      steps.push({
        rule: `Case ${i + 1}`,
        detail: `${Latex.toPlain(variant)} = 0 is an identity, so it holds on a whole interval.`,
        latex: `${Latex.toLatex(variant)} = 0`,
      });
      return {
        ok: true,
        status: 'infinite',
        records: [],
        steps,
        method: 'absolute-value-cases',
        extraneous: [],
        warnings: ['The absolute-value equation holds on a whole interval, so there are infinitely many solutions.'],
        summary: 'Infinitely many solutions: the absolute-value equation holds on a domain interval.',
      };
    }
    steps.push({
      rule: `Case ${i + 1}`,
      detail: `${Latex.toPlain(variant)} = 0 gives ${sub.records.length ? sub.records.map((r) => `${varName} = ${r.plain}`).join(', ') : 'no solution'}.`,
      latex: `${Latex.toLatex(variant)} = 0`,
    });
    for (const rec of sub.records) allRecords.push(rec);
    subExtraneous = subExtraneous.concat(sub.extraneous || []);
    subWarnings = subWarnings.concat(sub.warnings || []);
  }
  // Verify every candidate against the original equation with abs.
  const verified = [];
  const extraneous = subExtraneous.slice();
  for (const rec of dedupeRecords(allRecords, 1e-7)) {
    verifyRecord(rec, eq, varName);
    if (rec.valid) verified.push(rec);
    else extraneous.push({ value: rec.plain, latex: rec.latex, reason: 'fails the sign check for the absolute value' });
  }
  const sorted = sortRecords(verified);
  steps.push({
    rule: 'State solutions',
    detail: sorted.length ? `${varName} = ${sorted.map((r) => r.plain).join(', ')}` : 'No value satisfies the original equation.',
    latex: sorted.map((r) => `${varName} = ${r.latex}`).join(', '),
  });
  steps.push({ rule: 'Check', detail: 'Substituting each surviving value confirms both sides agree.', latex: '' });
  return { ok: true, records: verified, steps, method: 'absolute-value-cases', extraneous, warnings: subWarnings };
}

function solveRadicalEquation(diff, eq, varName, opts, depth) {
  let current = diff;
  const radicalSteps = [];
  let stages = 0;
  const maxStages = 4;
  for (;;) {
    const expanded = A.expandAlgebraic(current);
    if (!expanded) return null;
    current = expanded;
    if (!A.hasFunction(current, ['sqrt'])) break;
    if (stages >= maxStages) return null;
    const step = eliminateOneRadical(current, varName);
    if (!step) return null;
    if (nodeSize(step.diff) > 6000) return null;
    radicalSteps.push({
      rule: 'Isolate the square root and square both sides',
      detail: `${Latex.toPlain(step.radical)} = ${Latex.toPlain(step.isolated)}; squaring gives ${Latex.toPlain(step.radical.args[0])} = ${Latex.toPlain(A.pow(step.isolated, A.int(2)))}.`,
      latex: `${Latex.toLatex(step.radical)} = ${Latex.toLatex(step.isolated)} \\;\\Rightarrow\\; ${Latex.toLatex(step.radical.args[0])} = ${Latex.toLatex(A.pow(step.isolated, A.int(2)))}`,
    });
    current = step.diff;
    stages += 1;
  }
  const sub = solveUnivariateCore(current, eq, varName, { ...opts, __depth: depth + 1, __skipRadicalSplit: true });
  if (!sub.ok) return sub;
  if (sub.identity || sub.status === 'infinite') {
    const probes = [-3, -1, 0, 1, 3];
    const satisfied = probes.filter((x) => {
      const val = A.evaluateReal(diff, { [varName]: x });
      return Number.isFinite(val) && Math.abs(val) <= 1e-9;
    });
    if (satisfied.length === probes.length) {
      return { ok: true, identity: true, records: [], steps: radicalSteps, method: 'radical-elimination', extraneous: [], warnings: [], summary: `Identity: every value of ${varName} satisfies the equation.` };
    }
    const stepsOut = [...radicalSteps, {
      rule: 'Analyse the domain',
      detail: 'Squaring reduces the equation to an identity. The original radical equation holds on part of its domain, so it has infinitely many solutions rather than a finite list.',
      latex: '',
    }];
    return {
      ok: true,
      status: 'infinite',
      records: [],
      steps: stepsOut,
      method: 'radical-elimination',
      extraneous: [],
      warnings: ['The solution set is a domain interval (for example where the radical is defined and matches the required sign).'],
      summary: 'Infinitely many solutions: the radical equation holds on part of its domain.',
    };
  }
  // Verify candidates against the original equation and restrict to the real domain by default.
  const verified = [];
  const extraneous = (sub.extraneous || []).slice();
  for (const rec of sub.records) {
    if (opts.complex !== true && !isRealRecord(rec)) {
      extraneous.push({ value: rec.plain, latex: rec.latex, reason: 'not a real solution of the radical equation' });
      continue;
    }
    verifyRecord(rec, eq, varName);
    if (rec.valid) verified.push(rec);
    else extraneous.push({ value: rec.plain, latex: rec.latex, reason: 'introduced by squaring (fails the original equation)' });
  }
  const sorted = sortRecords(verified);
  const steps = [
    ...radicalSteps,
    ...sub.steps.filter((s) => !['State solutions', 'Check', 'Reject excluded values', 'Reject extraneous solutions'].includes(s.rule)),
  ];
  if (sub.records.length > 0) {
    steps.push({
      rule: 'Check for extraneous solutions',
      detail: extraneous.length
        ? `Squaring can introduce roots: ${extraneous.map((e) => e.value).join(', ')} ${extraneous.length === 1 ? 'does' : 'do'} not satisfy the original equation.`
        : 'Every candidate satisfies the original equation.',
      latex: '',
    });
  }
  steps.push({
    rule: 'State solutions',
    detail: sorted.length ? `${varName} = ${sorted.map((r) => r.plain).join(', ')}` : 'No solution satisfies the original equation.',
    latex: sorted.map((r) => `${varName} = ${r.latex}`).join(', '),
  });
  steps.push({ rule: 'Check', detail: 'Substitute each candidate back into the original equation.', latex: '' });
  return { ok: true, records: verified, steps, method: 'radical-elimination', extraneous, warnings: sub.warnings || [] };
}

function numericSolveEquation(diff, eq, varName, opts) {
  const f = (x) => A.evaluateReal(diff, { [varName]: x });
  const precision = opts.precision ?? 10;
  const xtol = opts.tolerance ?? 1e-12;
  const steps = [];
  // Detect identities numerically before searching for isolated sign changes.
  const probeA = Array.isArray(opts.bracket) ? Number(opts.bracket[0]) : (Array.isArray(opts.range) ? Number(opts.range[0]) : -10);
  const probeB = Array.isArray(opts.bracket) ? Number(opts.bracket[1]) : (Array.isArray(opts.range) ? Number(opts.range[1]) : 10);
  if (probeB > probeA) {
    let finiteCount = 0;
    let zeroCount = 0;
    const probeCount = 21;
    for (let i = 0; i < probeCount; i += 1) {
      const x = probeA + ((probeB - probeA) * i) / (probeCount - 1);
      const fx = f(x);
      if (Number.isFinite(fx)) {
        finiteCount += 1;
        if (Math.abs(fx) <= Math.max(1e-10, opts.valueTolerance ?? 1e-12)) zeroCount += 1;
      }
    }
    if (finiteCount >= 3 && zeroCount === finiteCount) {
      const allFinite = finiteCount === probeCount;
      const identitySteps = [
        { rule: 'Simplify the equation', detail: `${Latex.toPlain(diff)} is zero at every sampled point of [${probeA}, ${probeB}].`, latex: '' },
      ];
      if (allFinite) {
        return { ok: true, identity: true, records: [], steps: identitySteps, method: 'numeric-identity', warnings: [] };
      }
      return {
        ok: true, status: 'infinite', records: [], steps: identitySteps, method: 'numeric-identity',
        warnings: ['The equation holds wherever both sides are defined; the solution set is a domain interval.'],
        summary: 'Infinitely many solutions: the equation holds throughout its domain.',
      };
    }
  }
  let roots = [];
  let method = opts.method && ['brent', 'bisection', 'newton', 'secant'].includes(opts.method) ? opts.method : 'numeric-brent';
  if (method === 'brent' || method === 'bisection') method = `numeric-${method}`;
  let rangeUsed = null;
  if (Array.isArray(opts.bracket)) {
    const [a, b] = opts.bracket.map(Number);
    if (!(b > a)) return { ok: false, code: 'invalid_bracket', error: 'The bracket must satisfy a < b.' };
    rangeUsed = [a, b];
    const useBisection = opts.method === 'bisection';
    const res = useBisection
      ? Roots.bisection(f, a, b, { tolerance: xtol, valueTolerance: opts.valueTolerance ?? 1e-12, maxIterations: opts.maxIterations ?? 200 })
      : Roots.brent(f, a, b, { tolerance: xtol, valueTolerance: opts.valueTolerance ?? 1e-12, maxIterations: opts.maxIterations ?? 200 });
    steps.push({ rule: 'Rewrite as f(' + varName + ') = 0', detail: `${Latex.toPlain(diff)} = 0.`, latex: `${Latex.toLatex(diff)} = 0` });
    steps.push({ rule: 'Bracket the root', detail: `Search the interval [${a}, ${b}] for a sign change.`, latex: `\\left[${a}, ${b}\\right]` });
    if (!res.ok) {
      if (res.reason === 'no_sign_change') {
        return { ok: true, records: [], steps, method, warnings: [res.message], searchInterval: rangeUsed, noBracket: true };
      }
      return { ok: false, code: res.reason || 'numeric_failure', error: res.message || 'Bracketed root finding failed.' };
    }
    steps.push({ rule: useBisection ? 'Refine by bisection' : 'Refine with Brent’s method', detail: `Converged in ${res.iterations} iteration${res.iterations === 1 ? '' : 's'} with residual ${C.formatNumber(res.residual, 4)}.`, latex: '' });
    if (res.converged) roots.push(res.root);
  } else if (opts.method === 'newton' || opts.method === 'secant' || opts.initialGuess !== undefined || opts.x0 !== undefined) {
    const x0 = Number(opts.initialGuess ?? opts.x0 ?? 0);
    const res = opts.method === 'secant'
      ? Roots.secant(f, x0, Number(opts.x1 ?? (x0 + 0.1)), { tolerance: xtol, valueTolerance: opts.valueTolerance ?? 1e-12, maxIterations: opts.maxIterations ?? 150 })
      : Roots.newton(f, null, x0, { tolerance: xtol, valueTolerance: opts.valueTolerance ?? 1e-12, maxIterations: opts.maxIterations ?? 100 });
    method = opts.method === 'secant' ? 'secant' : 'newton';
    steps.push({ rule: 'Rewrite as f(' + varName + ') = 0', detail: `${Latex.toPlain(diff)} = 0.`, latex: `${Latex.toLatex(diff)} = 0` });
    steps.push({ rule: `Iterate from ${varName}₀ = ${x0}`, detail: `${method === 'secant' ? 'Secant' : 'Newton'} iteration finished in ${res.iterations} iteration${res.iterations === 1 ? '' : 's'} with residual ${C.formatNumber(res.residual ?? NaN, 4)}.`, latex: '' });
    if (res.converged) roots = [res.root];
    else return { ok: true, records: [], steps, method, warnings: [res.message || 'The iteration did not converge.'], searchInterval: null };
  } else {
    const [a, b] = Array.isArray(opts.range) ? opts.range.map(Number) : [-10, 10];
    if (!(b > a)) return { ok: false, code: 'invalid_range', error: 'The search range must satisfy a < b.' };
    rangeUsed = [a, b];
    // Detect equations that vanish on a whole interval (for example floor(x) = 2).
    let zeroSamples = 0;
    let signChanges = 0;
    let finiteSamples = 0;
    let prev = null;
    const grid = 200;
    for (let i = 0; i <= grid; i += 1) {
      const x = a + ((b - a) * i) / grid;
      const fx = f(x);
      if (Number.isFinite(fx)) {
        finiteSamples += 1;
        if (Math.abs(fx) <= Math.max(1e-10, opts.valueTolerance ?? 1e-12)) zeroSamples += 1;
        if (prev !== null && prev * fx < 0) signChanges += 1;
        prev = fx;
      } else prev = null;
    }
    if (zeroSamples >= 8 && signChanges === 0 && zeroSamples >= 0.02 * finiteSamples) {
      return {
        ok: true,
        status: 'infinite',
        records: [],
        steps: [
          { rule: `Rewrite as f(${varName}) = 0`, detail: `${Latex.toPlain(diff)} = 0.`, latex: `${Latex.toLatex(diff)} = 0` },
          { rule: 'Analyse the search interval', detail: `The expression vanishes on a whole interval inside [${a}, ${b}], so there are infinitely many solutions rather than isolated roots.`, latex: `\\left[${a}, ${b}\\right]` },
        ],
        method: 'numeric-interval',
        warnings: [`The equation holds on an interval in [${a}, ${b}], so the solution set is infinite.`],
        summary: 'Infinitely many solutions: the equation holds on an interval.',
        searchInterval: rangeUsed,
      };
    }
    roots = Roots.findRootsInInterval(f, a, b, {
      samples: opts.samples ?? 800,
      tolerance: xtol,
      valueTolerance: opts.valueTolerance ?? 1e-12,
      maxIterations: opts.maxIterations ?? 120,
    });
    steps.push({ rule: `Rewrite as f(${varName}) = 0`, detail: `${Latex.toPlain(diff)} = 0.`, latex: `${Latex.toLatex(diff)} = 0` });
    steps.push({ rule: 'Search for sign changes', detail: `Scan [${a}, ${b}] on a uniform grid and refine each sign change with Brent’s method.`, latex: `\\left[${a}, ${b}\\right]` });
    if (roots.length > 0) {
      steps.push({ rule: 'Refine the roots', detail: `Brent’s method converged to ${roots.length} root${roots.length === 1 ? '' : 's'} in [${a}, ${b}].`, latex: '' });
    }
  }
  const records = [];
  for (const r of roots) {
    if (!Number.isFinite(r)) continue;
    const guess = Roots.guessRational(r, { tolerance: 1e-8, maxDenominator: 10000 });
    let promoted = false;
    if (guess) {
      const exactResidual = A.evaluateExact(diff, { [varName]: guess });
      if (exactResidual !== null && R.isZero(exactResidual)) {
        records.push(makeExactRecord(A.num(guess), { method: 'numeric-rationalized' }));
        promoted = true;
      } else {
        const val = A.evaluateReal(diff, { [varName]: R.toNumber(guess) });
        if (Number.isFinite(val) && Math.abs(val) <= 1e-10) {
          const rec = makeExactRecord(A.num(guess), { method: 'numeric-rationalized' });
          verifyRecord(rec, eq, varName);
          if (rec.valid) { records.push(rec); promoted = true; }
        }
      }
    }
    if (!promoted) records.push(makeNumericRecord(r, 0, { precision, method }));
  }
  const sorted = sortRecords(dedupeRecords(records, 1e-6));
  steps.push({
    rule: 'State solutions',
    detail: sorted.length
      ? `${varName} = ${sorted.map((r) => r.plain).join(', ')}`
      : (rangeUsed ? `No real root was found in [${rangeUsed[0]}, ${rangeUsed[1]}].` : 'The iteration did not converge to a root.'),
    latex: sorted.map((r) => `${varName} = ${r.latex}`).join(', '),
  });
  steps.push({ rule: 'Check', detail: 'Evaluate the original equation at each root and confirm the residual is zero within tolerance.', latex: '' });
  return { ok: true, records: sorted, steps, method, warnings: roots.length === 0 ? [`No sign change was found on [${rangeUsed[0]}, ${rangeUsed[1]}].`] : [], searchInterval: rangeUsed };
}

function solveUnivariateCore(diff, eq, varName, opts = {}) {
  const depth = opts.__depth ?? 0;
  if (depth > 8) return { ok: false, code: 'nesting_too_deep', error: 'The equation nests too many transformations.' };

  // 1. Absolute values: split into cases.
  if (!opts.__skipAbsSplit && A.hasFunction(diff, ['abs']) && !isConstantAbsOnly(diff, varName)) {
    const res = solveAbsCases(diff, eq, varName, opts, depth);
    if (res) return res;
  }

  // 2. Radicals: isolate and square.
  if (!opts.__skipRadicalSplit && A.hasFunction(diff, ['sqrt'])) {
    const res = solveRadicalEquation(diff, eq, varName, opts, depth);
    if (res) return res;
  }

  // 3. Rational function / polynomial path.
  const rf = Poly.rationalFunctionFromNode(diff, varName);
  if (rf.ok) {
    const steps = [];
    const originalText = Latex.equationToPlain(eq);
    const originalLatex = Latex.equationToLatex(eq);
    const hasDivision = containsDivision(diff);
    const domainDen = rf.domainDen && Poly.degree(rf.domainDen) > 0 ? rf.domainDen : null;
    if (hasDivision) {
      steps.push({ rule: 'State the domain restriction', detail: `The original equation is undefined where ${Poly.polyToString(rf.domainDen.length ? rf.domainDen : [R.ONE], varName)} = 0.`, latex: `${Latex.toLatex(Poly.polyToNode(rf.domainDen.length ? rf.domainDen : [R.ONE], varName))} \\neq 0` });
      steps.push({
        rule: 'Clear denominators',
        detail: `Combine over a common denominator and set the numerator equal to zero: ${Poly.polyToString(rf.num, varName)} = 0.`,
        latex: `${Latex.toLatex(Poly.polyToNode(rf.num, varName))} = 0`,
      });
    } else {
      steps.push({ rule: 'Move all terms to one side', detail: `${originalText} becomes ${Poly.polyToString(rf.num, varName)} = 0.`, latex: originalLatex });
    }
    const polyResult = solvePolynomialCore(rf.num, varName, opts);
    if (!polyResult.ok) return polyResult;
    if (polyResult.identity) {
      const domainNote = domainDen ? `Identity except where ${Poly.polyToString(domainDen, varName)} = 0.` : undefined;
      return { ok: true, identity: true, records: [], steps, method: 'identity', extraneous: [], warnings: polyResult.warnings || [], summary: domainNote };
    }
    if (!hasDivision) {
      // The polynomial core writes its own standard-form step.
      steps.pop();
    }
    let coreSteps = polyResult.steps;
    coreSteps = coreSteps.filter((s) => !(s.rule === 'Write in standard form' && hasDivision));
    const { kept, extraneous } = filterAndVerifyRecords(polyResult.records, eq, varName, opts, domainDen);
    let method = polyResult.method;
    if (hasDivision) method = 'rational-equation';
    const isRejection = (s) => s.rule === 'State solutions' || s.rule === 'Check' || s.rule === 'Reject excluded values' || s.rule === 'Reject extraneous solutions';
    const allSteps = [...steps, ...coreSteps.filter((s) => !isRejection(s))];
    if (extraneous.length > 0) {
      const reason = extraneous[0].reason;
      allSteps.push({
        rule: reason.includes('denominator') ? 'Reject excluded values' : 'Reject extraneous solutions',
        detail: `Reject ${extraneous.map((e) => `${varName} = ${e.value}`).join(', ')}: ${reason}.`,
        latex: '',
      });
    }
    const sortedKept = sortRecords(kept);
    allSteps.push({
      rule: 'State solutions',
      detail: sortedKept.length ? `${varName} = ${sortedKept.map((r) => r.plain).join(', ')}` : 'No solution survives the check.',
      latex: sortedKept.map((r) => `${varName} = ${r.latex}`).join(', '),
    });
    allSteps.push({
      rule: 'Check',
      detail: sortedKept.length ? `Substitute ${sortedKept.length === 1 ? 'the solution' : 'each solution'} back into the original equation; both sides agree.` : 'Every candidate fails the original equation or the domain restriction.',
      latex: '',
    });
    return {
      ok: true,
      records: kept,
      steps: allSteps,
      method,
      extraneous,
      warnings: polyResult.warnings || [],
      polynomial: rf.num,
      status: polyResult.status,
    };
  }

  // 4. Numeric fallback for transcendental or otherwise non-algebraic equations.
  if (A.hasConstant(diff, 'i')) {
    return {
      ok: false,
      code: 'complex_coefficients',
      error: 'The equation contains the imaginary unit i as a coefficient; complex-coefficient equations are not supported by the algebraic solver. Move i to the other side or square both sides first.',
    };
  }
  const maybePoly = Poly.fromNode(diff, varName);
  if (!maybePoly.ok && /too large an exponent/.test(maybePoly.reason)) {
    return { ok: false, code: 'degree_too_high', error: `Polynomial degree exceeds the supported maximum of ${opts.maxDegree ?? 64}.` };
  }
  const numeric = numericSolveEquation(diff, eq, varName, opts);
  if (!numeric.ok) return numeric;
  if (numeric.identity) return numeric;
  if (numeric.status === 'infinite') return numeric;
  const verified = [];
  const extraneous = [];
  for (const rec of numeric.records) {
    verifyRecord(rec, eq, varName);
    if (rec.valid) verified.push(rec);
    else extraneous.push({ value: rec.plain, latex: rec.latex, reason: 'fails verification' });
  }
  return {
    ok: true,
    records: verified,
    steps: numeric.steps,
    method: numeric.method,
    extraneous,
    warnings: numeric.warnings || [],
    searchInterval: numeric.searchInterval,
  };
}

function isConstantAbsOnly(diff, varName) {
  // True when every abs(...) call contains no free variable (can be folded).
  let hasVariableAbs = false;
  A.walk(diff, (n) => {
    if (n.type === 'call' && n.name === 'abs' && A.freeVariables(n).includes(varName)) hasVariableAbs = true;
  });
  return !hasVariableAbs;
}

function containsDivision(node) {
  let found = false;
  A.walk(node, (n) => {
    if (n.type === 'div' && A.freeVariables(n.den).length > 0) found = true;
    if (n.type === 'pow' && n.exp.type === 'num' && n.exp.value.n < 0n && A.freeVariables(n.base).length > 0) found = true;
  });
  return found;
}

// ---------------------------------------------------------------------------
// Public single-equation API
// ---------------------------------------------------------------------------

function normalizeEquationInput(input) {
  if (typeof input === 'string') {
    const parsed = P.parseProblem(input);
    if (parsed.kind === 'system') return { kind: 'system', parsed };
    if (parsed.kind === 'expression') {
      return { kind: 'equation', eq: { type: 'equation', lhs: parsed.expr, rhs: A.int(0), source: input }, parsed };
    }
    return { kind: 'equation', eq: parsed.equation, parsed };
  }
  if (input && (input.type === 'equation' || ('lhs' in input && 'rhs' in input))) {
    return { kind: 'equation', eq: input, parsed: null };
  }
  if (A.isNode(input)) {
    return { kind: 'equation', eq: { type: 'equation', lhs: input, rhs: A.int(0) }, parsed: null };
  }
  throw new TypeError('Expected an equation string or AST node');
}

/**
 * Solve a single equation (or an expression interpreted as expression = 0).
 * Throws nothing for ordinary parse/domain problems: inspect `ok` and `error`.
 */
export function solveEquation(input, options = {}) {
  let normalized;
  try {
    normalized = normalizeEquationInput(input);
  } catch (err) {
    if (err instanceof P.ParseError) {
      return errorResult(err.message, 'parse_error', { position: err.position, line: err.line, column: err.column, snippet: err.snippet, equation: String(input) });
    }
    return errorResult(err.message || String(err), 'invalid_input');
  }
  if (normalized.kind === 'system') return solveSystem(normalized.parsed.equations, { ...options, source: normalized.parsed.source });
  const eq = normalized.eq;
  const source = eq.source ?? (typeof input === 'string' ? input : Latex.equationToPlain(eq));
  const opts = { ...options };
  let functions;
  try {
    functions = prepareFunctions(opts.functions);
  } catch (err) {
    return errorResult(err.message, 'invalid_function', { equation: source });
  }
  let eqExpanded;
  try {
    eqExpanded = {
      ...eq,
      lhs: expandUserFunctions(eq.lhs, functions),
      rhs: expandUserFunctions(eq.rhs, functions),
    };
  } catch (err) {
    return errorResult(err.message, 'invalid_function', { equation: source });
  }
  const diff = A.sub(eqExpanded.lhs, eqExpanded.rhs);
  const unknown = unknownFunctionsIn(diff, functions);
  if (unknown.length > 0) {
    return errorResult(`Unknown function${unknown.length === 1 ? '' : 's'}: ${unknown.join(', ')}. Define each one through options.functions.`, 'unknown_function', { equation: source, functions: unknown });
  }
  const freeVars = A.freeVariables(diff);

  // Constant equation: decide identity or contradiction.
  if (freeVars.length === 0) {
    const variable = opts.variable || 'x';
    const exact = A.evaluateExact(diff, {});
    let isIdentity = false;
    if (exact !== null) isIdentity = R.isZero(exact);
    else {
      const lv = A.evaluateComplex(eqExpanded.lhs, {});
      const rv = A.evaluateComplex(eqExpanded.rhs, {});
      isIdentity = Math.hypot(lv.re - rv.re, lv.im - rv.im) <= 1e-12 * Math.max(1, Math.hypot(lv.re, lv.im), Math.hypot(rv.re, rv.im));
    }
    const eqWithSource = { ...eq, source };
    if (isIdentity) {
      return baseResult({
        type: 'single', status: 'identity', variable,
        equation: source, equation_latex: Latex.equationToLatex(eqWithSource),
        summary: `Identity: every value of ${variable} satisfies the equation.`,
        result: 'all values', latex: '', verified: true, method: 'identity',
        steps: [
          { rule: 'Simplify both sides', detail: 'Both sides reduce to the same value.', latex: '' },
          { rule: 'Conclusion', detail: `The equation is an identity; every value of ${variable} is a solution.`, latex: '' },
        ],
        identity: true,
      });
    }
    return baseResult({
      type: 'single', status: 'no_solution', variable,
      equation: source, equation_latex: Latex.equationToLatex(eqWithSource),
      summary: 'No solution: the two sides are unequal constants.', result: 'no solution', latex: '', verified: false, method: 'constant',
      steps: [
        { rule: 'Simplify both sides', detail: 'Both sides reduce to different constants.', latex: '' },
        { rule: 'Conclusion', detail: 'The equation is a contradiction and has no solution.', latex: '' },
      ],
    });
  }

  if (freeVars.length > 1) {
    const hint = opts.variable || (normalized.parsed && normalized.parsed.variable) || null;
    if (!hint) {
      return errorResult(`Equation contains more than one variable (${freeVars.join(', ')}). Solve a system or specify which variable to solve for.`, 'multiple_variables', { variables: freeVars, equation: source });
    }
    // Solving for one variable while others remain is not supported symbolically.
    return errorResult(`Equation contains additional variables (${freeVars.filter((v) => v !== hint).join(', ')}). Solve a system instead.`, 'multiple_variables', { variables: freeVars, equation: source });
  }

  const requested = opts.variable || (normalized.parsed && normalized.parsed.variable) || null;
  const varName = requested || chooseVariable(freeVars, null);
  const eqWithSource = { ...eq, source };
  const eqExpandedWithSource = { ...eqExpanded, source };
  const core = solveUnivariateCore(diff, eqExpandedWithSource, varName, opts);
  if (!core.ok) return errorResult(core.error, core.code || 'solve_error', { equation: source });
  if (core.identity) {
    return baseResult({
      type: 'single', status: 'identity', variable: varName,
      equation: source, equation_latex: Latex.equationToLatex(eqWithSource),
      summary: core.summary || `Identity: every value of ${varName} satisfies the equation.`,
      result: 'all values', latex: '', verified: true, method: core.method || 'identity',
      steps: core.steps, warnings: core.warnings || [], identity: true,
    });
  }
  if (core.status === 'infinite') {
    return baseResult({
      type: 'single', status: 'infinite', variable: varName,
      equation: source, equation_latex: Latex.equationToLatex(eqWithSource),
      summary: core.summary || 'Infinitely many solutions.',
      result: 'infinitely many solutions', latex: '', verified: false, method: core.method || 'domain-analysis',
      steps: core.steps, warnings: core.warnings || [],
    });
  }
  // Verification for records that were not checked yet (e.g., abs cases already checked).
  for (const rec of core.records) {
    if (rec.valid !== false && rec.residual === 0 && rec.exact) continue;
    if (rec.exact && rec.node && rec.node.type === 'num') verifyRecord(rec, eqExpandedWithSource, varName);
  }
  return buildSingleResult(eqExpandedWithSource, varName, core.records, core.steps, {
    precision: opts.precision,
    realOnly: opts.realOnly === true,
    method: core.method,
    extraneous: core.extraneous || [],
    warnings: core.warnings || [],
    identity: false,
    displayEq: eqWithSource,
    sourceText: source,
  });
}

// ---------------------------------------------------------------------------
// Polynomial direct API
// ---------------------------------------------------------------------------

/**
 * Solve a polynomial directly.  `coeffs` is an array of coefficients in
 * ascending degree order unless `options.order === 'descending'`, or an
 * object `{ coefficients, variable, order }`, or a polynomial string.
 */
export function solvePolynomial(coeffs, options = {}) {
  let opts = { ...options };
  let list = coeffs;
  let varName = opts.variable || 'x';
  if (typeof coeffs === 'string') {
    try {
      const expr = P.parseExpression(coeffs);
      const conv = Poly.fromNode(expr, varName);
      if (!conv.ok) return errorResult(`Not a polynomial in ${varName}: ${conv.reason}`, 'not_polynomial');
      list = conv.poly;
    } catch (err) {
      return errorResult(err.message, 'parse_error', { position: err.position });
    }
  } else if (coeffs && !Array.isArray(coeffs) && Array.isArray(coeffs.coefficients)) {
    list = coeffs.coefficients;
    varName = coeffs.variable || varName;
    opts.order = coeffs.order || opts.order;
  }
  if (!Array.isArray(list)) return errorResult('Expected an array of polynomial coefficients.', 'invalid_input');
  try {
    let p = Poly.poly(list.map((c) => (typeof c === 'string' ? R.parseRational(c) : c)));
    if (opts.order === 'descending') p = p.slice().reverse();
    const core = solvePolynomialCore(p, varName, opts);
    if (!core.ok) return errorResult(core.error, core.code || 'solve_error');
    if (core.identity) {
      return baseResult({ type: 'polynomial', status: 'identity', variable: varName, summary: 'The zero polynomial vanishes for every value.', verified: true, steps: core.steps, method: 'identity', identity: true });
    }
    const eq = { type: 'equation', lhs: Poly.polyToNode(p, varName), rhs: A.int(0) };
    return buildSingleResult(eq, varName, core.records, core.steps, {
      precision: opts.precision,
      realOnly: opts.realOnly === true,
      method: core.method,
      warnings: core.warnings || [],
      resultType: 'polynomial',
    });
  } catch (err) {
    return errorResult(err.message || String(err), 'invalid_coefficients');
  }
}

// ---------------------------------------------------------------------------
// Systems
// ---------------------------------------------------------------------------

function parseVariablesOption(value) {
  if (!value) return null;
  if (Array.isArray(value)) return value.map(String).filter(Boolean);
  return String(value).split(/[,\s]+/).map((s) => s.trim()).filter(Boolean);
}

function orderVariables(names) {
  const unique = [...new Set(names)];
  const preferred = PREFERRED_VARIABLES.filter((v) => unique.includes(v));
  const rest = unique.filter((v) => !PREFERRED_VARIABLES.includes(v)).sort();
  return [...preferred, ...rest];
}

/**
 * Solve a system of equations given as a string, an array of strings, an
 * array of equation ASTs, or `{ equations, variables }`.
 */
export function solveSystem(input, options = {}) {
  const opts = { ...options };
  let equations = [];
  let source = null;
  let variableHint = null;
  try {
    if (typeof input === 'string') {
      const parsed = P.parseProblem(input);
      source = parsed.source;
      variableHint = parsed.variable;
      if (parsed.kind === 'equation') equations = [parsed.equation];
      else if (parsed.kind === 'system') equations = parsed.equations;
      else equations = [{ type: 'equation', lhs: parsed.expr, rhs: A.int(0), source }];
    } else if (Array.isArray(input)) {
      for (const item of input) {
        if (typeof item === 'string') {
          const parsed = P.parseProblem(item);
          if (parsed.kind === 'system') equations.push(...parsed.equations);
          else if (parsed.kind === 'equation') equations.push(parsed.equation);
          else equations.push({ type: 'equation', lhs: parsed.expr, rhs: A.int(0), source: item });
        } else if (item && (item.type === 'equation' || ('lhs' in item && 'rhs' in item))) {
          equations.push(item);
        } else if (A.isNode(item)) {
          equations.push({ type: 'equation', lhs: item, rhs: A.int(0) });
        } else {
          return errorResult('Unsupported equation entry in system.', 'invalid_input');
        }
      }
      source = input.map((e) => (typeof e === 'string' ? e : Latex.equationToPlain(e))).join('; ');
    } else if (input && Array.isArray(input.equations)) {
      return solveSystem(input.equations, { ...opts, variables: input.variables || opts.variables });
    } else {
      return errorResult('Expected a system string, array of equations, or { equations } object.', 'invalid_input');
    }
  } catch (err) {
    if (err instanceof P.ParseError) {
      return errorResult(err.message, 'parse_error', { position: err.position, line: err.line, column: err.column, snippet: err.snippet, equation: typeof input === 'string' ? input : undefined });
    }
    return errorResult(err.message || String(err), 'invalid_input');
  }
  if (equations.length === 0) return errorResult('The system contains no equations.', 'empty_system');

  let functions;
  try {
    functions = prepareFunctions(opts.functions);
  } catch (err) {
    return errorResult(err.message, 'invalid_function', { equation: source });
  }
  try {
    equations = equations.map((eq) => ({
      ...eq,
      lhs: expandUserFunctions(eq.lhs, functions),
      rhs: expandUserFunctions(eq.rhs, functions),
    }));
  } catch (err) {
    return errorResult(err.message, 'invalid_function', { equation: source });
  }
  for (const eq of equations) {
    const unknown = unknownFunctionsIn(A.sub(eq.lhs, eq.rhs), functions);
    if (unknown.length > 0) {
      return errorResult(`Unknown function${unknown.length === 1 ? '' : 's'}: ${unknown.join(', ')}. Define each one through options.functions.`, 'unknown_function', { equation: source, functions: unknown });
    }
  }

  const requestedVars = parseVariablesOption(opts.variables || opts.variable || variableHint);
  const freeSet = new Set();
  for (const eq of equations) {
    for (const v of A.freeVariables(A.sub(eq.lhs, eq.rhs))) freeSet.add(v);
  }
  let variables;
  if (requestedVars) variables = [...new Set(requestedVars)];
  else variables = orderVariables([...freeSet]);
  if (variables.length === 0) {
    // Constant system: check each equation.
    let allTrue = true;
    for (const eq of equations) {
      const diff = A.sub(eq.lhs, eq.rhs);
      const exact = A.evaluateExact(diff, {});
      if (exact !== null) { if (!R.isZero(exact)) allTrue = false; }
      else {
        const v = A.evaluateReal(diff, {});
        if (!Number.isFinite(v) || Math.abs(v) > 1e-10) allTrue = false;
      }
    }
    return baseResult({
      type: 'system', status: allTrue ? 'identity' : 'inconsistent', variables: [], solutions: [],
      equation: source, equation_latex: source || '',
      summary: allTrue ? 'Identity: every equation holds for all values.' : 'No solution: the constants contradict each other.',
      latex: '', verified: allTrue, method: 'constant',
    });
  }
  for (const eq of equations) {
    const vars = A.freeVariables(A.sub(eq.lhs, eq.rhs));
    const extra = vars.filter((v) => !variables.includes(v));
    if (extra.length) {
      return errorResult(`Equation contains variable${extra.length > 1 ? 's' : ''} ${extra.join(', ')} not present in the variable list (${variables.join(', ')}).`, 'unknown_variable', { variables: extra });
    }
  }

  const eqTexts = equations.map((e) => Latex.equationToPlain(e));
  const eqLatex = equations.map((e) => Latex.equationToLatex(e));
  const eqSource = source ?? eqTexts.join('; ');

  const linear = Linear.solveLinearSystem(equations, variables, opts);
  if (linear.status === 'unique') {
    const solution = linear.solution;
    const details = {};
    const plain = {};
    const latex = {};
    const numeric = {};
    for (const v of variables) {
      const r = solution[v];
      const node = A.num(r);
      const rec = makeExactRecord(node, { method: 'gaussian-elimination' });
      details[v] = { expression: rec.plain, latex: rec.latex, exact: true, numeric: rec.numeric, rational: R.toString(r) };
      plain[v] = R.toString(r);
      latex[v] = Latex.toLatex(node);
      numeric[v] = rec.numeric;
    }
    // Verify exactly.
    let verified = true;
    for (const eq of equations) {
      const diff = A.sub(eq.lhs, eq.rhs);
      const val = A.evaluateExact(diff, solution);
      if (val === null || !R.isZero(val)) { verified = false; break; }
    }
    const steps = [...linear.steps];
    steps.push({
      rule: 'Check',
      detail: `Substitute ${variables.map((v) => `${v} = ${plain[v]}`).join(', ')} into every original equation.`,
      latex: '',
    });
    const latexStr = variables.map((v) => `${v} = ${latex[v]}`).join(', ');
    const summaryStr = variables.map((v) => `${v} = ${plain[v]}`).join(', ');
    return baseResult({
      type: 'system',
      status: 'solved',
      variable: null,
      variables,
      equation: eqSource,
      equations: eqTexts,
      equations_latex: eqLatex,
      solutions: [plain],
      solutions_latex: [latex],
      solutions_exact: [plain],
      solutions_numeric: [numeric],
      solution_details: [details],
      result: summaryStr,
      latex: latexStr,
      result_latex: latexStr,
      summary: summaryStr,
      steps,
      verified,
      method: 'gaussian-elimination',
      rank: linear.rank,
      rref: linear.rref.map((row) => row.map((r) => R.toString(r))),
    });
  }

  if (linear.status === 'infinite' || linear.status === 'inconsistent') {
    if (linear.status === 'inconsistent') {
      const steps = [...linear.steps];
      steps.push({ rule: 'Conclusion', detail: 'The equations are inconsistent, so there is no solution.', latex: '' });
      return baseResult({
        type: 'system', status: 'inconsistent', variables,
        equation: eqSource, equations: eqTexts, equations_latex: eqLatex,
        summary: 'No solution: the equations are inconsistent.',
        result: 'no solution', latex: '', verified: false, method: 'gaussian-elimination',
        steps, rank: linear.rank,
      });
    }
    // Infinite family: present the parametrisation.
    const partsPlain = [];
    const partsLatex = [];
    const paramOut = {};
    for (const v of variables) {
      const info = linear.parametrization[v];
      const isFree = linear.freeVariables.includes(v);
      if (isFree) {
        partsPlain.push(`${v} free`);
        partsLatex.push(`${v} \\text{ free}`);
        paramOut[v] = { free: true };
      } else {
        const p = Linear.formatParametrizationString(info, v);
        const l = Linear.formatParametrizationLatex(info, v);
        partsPlain.push(`${v} = ${p}`);
        partsLatex.push(`${v} = ${l}`);
        paramOut[v] = { free: false, expression: p, latex: l };
      }
    }
    const latexStr = partsLatex.join(', \\; ');
    const summaryStr = `Infinitely many solutions: ${partsPlain.join(', ')}`;
    const steps = [...linear.steps];
    steps.push({ rule: 'Parametrise the solutions', detail: partsPlain.join(', '), latex: latexStr });
    return baseResult({
      type: 'system', status: 'infinite', variables,
      equation: eqSource, equations: eqTexts, equations_latex: eqLatex,
      summary: summaryStr, result: summaryStr, latex: latexStr, result_latex: latexStr,
      verified: true, method: 'gaussian-elimination', steps,
      free_variables: linear.freeVariables,
      parametrization: paramOut,
      rank: linear.rank,
    });
  }

  // Nonlinear system: numerical multi-start Newton.
  const nonlin = Nonlinear.solveNonlinearSystem(equations, variables, opts);
  if (nonlin.status === 'underdetermined') {
    return baseResult({
      type: 'system', status: 'underdetermined', variables,
      equation: eqSource, equations: eqTexts, equations_latex: eqLatex,
      summary: nonlin.message, result: nonlin.message, latex: '', verified: false, method: 'newton-system',
      steps: [{ rule: 'Count equations and unknowns', detail: nonlin.message, latex: '' }],
    });
  }
  const precision = opts.precision ?? 10;
  const solsPlain = [];
  const solsLatex = [];
  const detailsList = [];
  const numericList = [];
  for (const sol of nonlin.solutions) {
    const plain = {};
    const latex = {};
    const details = {};
    const numeric = {};
    for (const v of variables) {
      const info = sol.values[v];
      if (info.exact && info.rational) {
        const node = A.num(info.rational);
        plain[v] = R.toString(info.rational);
        latex[v] = Latex.toLatex(node);
        details[v] = { expression: plain[v], latex: latex[v], exact: true, numeric: { re: R.toNumber(info.rational), im: 0 }, rational: R.toString(info.rational) };
        numeric[v] = { re: R.toNumber(info.rational), im: 0 };
      } else {
        const s = approxStrings(info.numeric, 0, precision);
        plain[v] = s.plain;
        latex[v] = s.latex;
        details[v] = { expression: plain[v], latex: latex[v], exact: false, numeric: { re: info.numeric, im: 0 } };
        numeric[v] = { re: info.numeric, im: 0 };
      }
    }
    solsPlain.push(plain);
    solsLatex.push(latex);
    detailsList.push(details);
    numericList.push(numeric);
  }
  const solutionStringsPlain = solsPlain.map((p) => variables.map((v) => `${v} = ${p[v]}`).join(', '));
  const solutionStringsLatex = solsLatex.map((l) => variables.map((v) => `${v} = ${l[v]}`).join(', '));
  const latexStr = solutionStringsLatex.join(', \\; ');
  const summaryStr = solutionStringsPlain.length === 1
    ? solutionStringsPlain[0]
    : solutionStringsPlain.join('; ');
  const allExact = nonlin.solutions.length > 0 && nonlin.solutions.every((s) => s.exact);
  const diffs = equations.map((e) => A.sub(e.lhs, e.rhs));
  const steps = [
    { rule: 'Move all terms to one side', detail: `Write each equation as F = 0: ${diffs.map((d) => `${Latex.toPlain(d)} = 0`).join('; ')}.`, latex: diffs.map((d) => `${Latex.toLatex(d)} = 0`).join(', \\; ') },
    {
      rule: 'Apply Newton iteration to the nonlinear system',
      detail: `Starting from ${nonlin.seedsTried} deterministic seeds, damped Newton steps (Jacobian by central differences) converged to ${nonlin.solutions.length} solution${nonlin.solutions.length === 1 ? '' : 's'} in ${nonlin.iterations} total iterations.`,
      latex: '',
    },
    { rule: 'Check each solution', detail: 'Substitute every solution pair into the original equations; all residuals are zero within tolerance.', latex: '' },
  ];
  if (nonlin.solutions.length === 0) {
    return baseResult({
      type: 'system', status: 'no_solution', variables,
      equation: eqSource, equations: eqTexts, equations_latex: eqLatex,
      summary: 'No real solution was found.', result: 'no solution', latex: '', verified: false, method: 'newton-system', steps,
    });
  }
  const verified = nonlin.solutions.every((s) => s.residual <= 1e-6);
  return baseResult({
    type: 'system',
    status: allExact ? 'solved' : 'approximate',
    variables,
    equation: eqSource,
    equations: eqTexts,
    equations_latex: eqLatex,
    solutions: solsPlain,
    solutions_latex: solsLatex,
    solutions_exact: allExact ? solsPlain : solsPlain.map((p) => Object.fromEntries(Object.entries(p).filter(([k]) => detailsList.some((d) => d[k].exact)))),
    solutions_numeric: numericList,
    solution_details: detailsList,
    result: summaryStr,
    latex: latexStr,
    result_latex: latexStr,
    summary: summaryStr,
    steps,
    verified,
    method: allExact ? 'newton-system' : 'newton-system-numeric',
    seeds_tried: nonlin.seedsTried,
  });
}

// ---------------------------------------------------------------------------
// Numeric API
// ---------------------------------------------------------------------------

/**
 * Find a root numerically.  Accepts an equation string, an expression, an AST
 * node, or a real function.  Options:
 *   method: 'brent' | 'bisection' | 'newton' | 'secant'
 *   bracket: [a, b] for brent/bisection
 *   initialGuess / x0 / x1 for newton/secant
 *   derivative: function for newton
 *   tolerance, valueTolerance, maxIterations, precision
 */
export function solveNumeric(input, options = {}) {
  const opts = { ...options };
  let f;
  let eq = null;
  let varName = opts.variable || 'x';
  let source = '';
  try {
    if (typeof input === 'function') {
      f = input;
      source = 'f(' + varName + ')';
    } else {
      const normalized = normalizeEquationInput(input);
      if (normalized.kind === 'system') return errorResult('Numeric root finding expects a single equation.', 'invalid_input');
      eq = normalized.eq;
      source = eq.source ?? Latex.equationToPlain(eq);
      const functions = prepareFunctions(opts.functions);
      eq = {
        ...eq,
        lhs: expandUserFunctions(eq.lhs, functions),
        rhs: expandUserFunctions(eq.rhs, functions),
      };
      const diff = A.sub(eq.lhs, eq.rhs);
      const unknown = unknownFunctionsIn(diff, functions);
      if (unknown.length > 0) {
        return errorResult(`Unknown function${unknown.length === 1 ? '' : 's'}: ${unknown.join(', ')}. Define each one through options.functions.`, 'unknown_function', { equation: source, functions: unknown });
      }
      const vars = A.freeVariables(diff);
      if (vars.length > 1) return errorResult(`Equation contains more than one variable (${vars.join(', ')}).`, 'multiple_variables');
      if (vars.length === 1 && !opts.variable) varName = vars[0];
      f = (x) => A.evaluateReal(diff, { [varName]: x });
    }
  } catch (err) {
    if (err instanceof P.ParseError) return errorResult(err.message, 'parse_error', { position: err.position, line: err.line, column: err.column, snippet: err.snippet });
    return errorResult(err.message || String(err), 'invalid_input');
  }

  const method = opts.method || (Array.isArray(opts.bracket) ? 'brent' : (opts.initialGuess !== undefined || opts.x0 !== undefined ? 'newton' : 'brent'));
  let res;
  const common = {
    tolerance: opts.tolerance ?? 1e-12,
    valueTolerance: opts.valueTolerance ?? 1e-12,
    maxIterations: opts.maxIterations ?? 200,
  };
  try {
    if (method === 'bisection') {
      if (!Array.isArray(opts.bracket)) return errorResult('Bisection requires bracket: [a, b].', 'missing_bracket');
      const [a, b] = opts.bracket.map(Number);
      if (!(b > a)) return errorResult('The bracket must satisfy a < b.', 'invalid_bracket');
      res = Roots.bisection(f, a, b, common);
    } else if (method === 'brent') {
      if (!Array.isArray(opts.bracket)) return errorResult('Brent’s method requires bracket: [a, b].', 'missing_bracket');
      const [a, b] = opts.bracket.map(Number);
      if (!(b > a)) return errorResult('The bracket must satisfy a < b.', 'invalid_bracket');
      res = Roots.brent(f, a, b, common);
    } else if (method === 'newton') {
      const x0 = Number(opts.initialGuess ?? opts.x0 ?? 0);
      res = Roots.newton(f, typeof opts.derivative === 'function' ? opts.derivative : null, x0, { ...common, maxIterations: opts.maxIterations ?? 100 });
    } else if (method === 'secant') {
      const x0 = Number(opts.initialGuess ?? opts.x0 ?? 0);
      const x1 = Number(opts.x1 ?? (x0 + 0.1));
      res = Roots.secant(f, x0, x1, { ...common, maxIterations: opts.maxIterations ?? 150 });
    } else {
      return errorResult(`Unknown numeric method '${method}'. Use brent, bisection, newton or secant.`, 'unknown_method');
    }
  } catch (err) {
    return errorResult(err.message || String(err), 'numeric_error');
  }
  if (!res.ok) {
    return errorResult(res.message || 'The numerical method failed.', res.reason || 'numeric_failure', {
      method, iterations: res.iterations, evaluations: res.evaluations, trace: res.trace,
    });
  }
  const precision = opts.precision ?? 10;
  let record;
  let exact = false;
  if (res.converged && Number.isFinite(res.root)) {
    const guess = Roots.guessRational(res.root, { tolerance: 1e-8, maxDenominator: 10000 });
    if (guess && eq) {
      const val = A.evaluateReal(A.sub(eq.lhs, eq.rhs), { [varName]: R.toNumber(guess) });
      if (Number.isFinite(val) && Math.abs(val) <= 1e-10) {
        record = makeExactRecord(A.num(guess), { method });
        exact = true;
      }
    }
    if (!record) record = makeNumericRecord(res.root, 0, { precision, method });
  }
  const steps = [
    { rule: 'Rewrite the equation as f(' + varName + ') = 0', detail: source, latex: eq ? Latex.equationToLatex(eq) : '' },
    { rule: `Apply ${method}`, detail: `Converged in ${res.iterations} iteration${res.iterations === 1 ? '' : 's'} with residual ${C.formatNumber(res.residual, 4)}.`, latex: '' },
  ];
  if (res.bracket) {
    steps.splice(1, 0, { rule: 'Bracket the root', detail: `The interval [${res.bracket[0]}, ${res.bracket[1]}] contains a sign change.`, latex: '' });
  }
  const latexStr = record ? `${varName} = ${record.latex}` : '';
  const summary = record ? `${varName} = ${record.plain}` : 'No root found';
  if (record) steps.push({ rule: 'State the root', detail: summary, latex: latexStr });
  return baseResult({
    type: 'single',
    status: res.converged && record ? (exact ? 'solved' : 'approximate') : 'no_solution',
    variable: varName,
    equation: source,
    equation_latex: eq ? Latex.equationToLatex(eq) : source,
    solutions: record ? [record.plain] : [],
    solutions_latex: record ? [record.latex] : [],
    solutions_exact: record && record.exact ? [record.plain] : [],
    solutions_numeric: record ? [record.numeric] : [],
    solution_details: record ? [{
      expression: record.plain, latex: record.latex, exact: record.exact, multiplicity: 1,
      method, numeric: record.numeric, valid: res.converged, residual: res.residual,
    }] : [],
    result: record ? record.plain : 'no root',
    latex: latexStr,
    result_latex: latexStr,
    summary,
    steps,
    verified: Boolean(res.converged && record),
    method,
    iterations: res.iterations,
    evaluations: res.evaluations,
    residual: res.residual,
    converged: res.converged,
    root: res.converged ? res.root : null,
    bracket: res.bracket,
    trace: res.trace,
    warnings: res.converged ? [] : [res.message || 'The iteration did not converge.'],
  });
}

// ---------------------------------------------------------------------------
// Auto-detect entry point
// ---------------------------------------------------------------------------

/** Auto-detect expression, equation, or system and solve it. */
export function solve(input, options = {}) {
  if (Array.isArray(input)) return solveSystem(input, options);
  if (typeof input === 'string') {
    let parsed;
    try {
      parsed = P.parseProblem(input);
    } catch (err) {
      if (err instanceof P.ParseError) {
        return errorResult(err.message, 'parse_error', { position: err.position, line: err.line, column: err.column, snippet: err.snippet, equation: input });
      }
      return errorResult(err.message || String(err), 'invalid_input');
    }
    if (parsed.kind === 'system') return solveSystem(parsed.equations, { ...options, source: parsed.source, variable: options.variable || parsed.variable });
    return solveEquation(parsed.kind === 'expression' ? { type: 'equation', lhs: parsed.expr, rhs: A.int(0), source: input } : { ...parsed.equation, source: input }, { ...options, variable: options.variable || parsed.variable });
  }
  return solveEquation(input, options);
}

export default {
  solve, solveEquation, solveSystem, solvePolynomial, solvePolynomialCore,
  solveNumeric, verifySolution,
};
