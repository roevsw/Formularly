// Formularly calculator acceptance adapter (JavaScript).
//
// Routes each operation of the acceptance protocol to Formularly's browser
// engine modules: the expression core (calc-engine.js), the equation solver
// (solver/), the symbolic CAS (cas/), exact matrices (matrix.js), statistics
// and distributions (statistics.js) and base conversion (calculator/bases.js).

import * as Adv from '../../../app/js/core/calc-engine.js';
import * as Solver from '../../../app/js/core/solver/index.js';
import * as CAS from '../../../app/js/core/cas/index.js';
import * as Matrix from '../../../app/js/core/matrix.js';
import * as Stats from '../../../app/js/core/statistics.js';
import * as Bases from '../../../app/js/calculator/bases.js';

const ERROR_CODE_MAP = {
  unexpected_token: 'syntax_error',
  unbalanced_parenthesis: 'syntax_error',
  syntax_error: 'syntax_error',
  unknown_function: 'unknown_function',
  unknown_variable: 'unknown_variable',
  undefined_symbol: 'unknown_variable',
  free_variable: 'unknown_variable',
  division_by_zero: 'division_by_zero',
  complex_not_enabled: 'domain_error',
  domain_error: 'domain_error',
  invalid_argument: 'invalid_argument',
  dimension_mismatch: 'dimension_error',
  dimension_error: 'dimension_error',
  singular_matrix: 'invalid_argument',
  not_square: 'invalid_argument',
  limit_does_not_exist: 'limit_does_not_exist',
  no_solution: 'no_solution',
  infinite_solutions: 'no_solution',
  not_supported: 'unsupported_operation',
  no_closed_form: 'unsupported_operation',
  wrong_arity: 'invalid_argument',
  not_a_number: 'invalid_argument',
  parse_error: 'syntax_error',
};

function protocolError(code, message, position) {
  let mapped = ERROR_CODE_MAP[code] || 'invalid_argument';
  const msg = String(message || 'Evaluation failed');
  if (code === 'domain_error') {
    if (/Factorial is defined|nCr|nPr|Root index|root index|expects non-negative integers|expects r <= n/i.test(msg)) mapped = 'invalid_argument';
  }
  const error = { code: mapped, message: msg };
  if (Number.isInteger(position) && position >= 0) error.position = position;
  return { ok: false, error };
}

function errorFromEnvelope(envelope) {
  const err = (envelope && envelope.error) || {};
  return protocolError(err.code, err.message || 'Evaluation failed', err.position);
}

function engineOptions(options = {}) {
  const numberFormat = options.format ?? options.numberFormat ?? 'normal';
  return {
    angleMode: options.angleMode ?? 'rad',
    complex: options.complex === true,
    precision: Number.isFinite(options.precision) ? options.precision : 12,
    numberFormat: ['normal', 'scientific', 'engineering'].includes(numberFormat) ? numberFormat : 'normal',
    rounding: options.rounding ?? 'halfAwayFromZero',
    exact: options.exact !== false,
    base: options.base ?? 'dec',
    wordSize: options.wordSize ?? 32,
    seed: options.seed,
  };
}

function gcdBig(a, b) {
  let x = a < 0n ? -a : a;
  let y = b < 0n ? -b : b;
  while (y) { const t = x % y; x = y; y = t; }
  return x;
}

function ratLiteral(n, d = 1n) {
  if (d === 0n) return null;
  if (d < 0n) { n = -n; d = -d; }
  const g = gcdBig(n, d) || 1n;
  const nn = n / g;
  const dd = d / g;
  return dd === 1n ? nn.toString() : `${nn}/${dd}`;
}

function parseRatLiteral(text) {
  const s = String(text).trim();
  const slash = s.indexOf('/');
  if (slash >= 0) return { n: BigInt(s.slice(0, slash)), d: BigInt(s.slice(slash + 1)) };
  return { n: BigInt(s), d: 1n };
}

function complexLiteral(re, im) {
  if (im === 0n) return ratLiteral(re);
  const imAbs = im < 0n ? -im : im;
  const imText = ratLiteral(imAbs);
  const imPart = imText === '1' ? 'i' : `${imText}i`;
  if (re === 0n) return `${im < 0n ? '-' : ''}${imPart}`;
  return `${ratLiteral(re)}${im < 0n ? '-' : '+'}${imPart}`;
}

function literalFromSerialized(value) {
  if (value === null || value === undefined) return null;
  if (typeof value === 'string' || typeof value === 'number') return String(value);
  if (typeof value !== 'object') return null;
  switch (value.type) {
    case 'rational':
      return ratLiteral(BigInt(value.n), BigInt(value.d));
    case 'float':
      return String(value.value);
    case 'complex_rational': {
      const d = BigInt(value.d || '1');
      const re = BigInt(value.re);
      const im = BigInt(value.im);
      if (im === 0n) return ratLiteral(re, d);
      const imAbs = im < 0n ? -im : im;
      const imStr = ratLiteral(imAbs, d);
      const imPart = imStr === '1' ? 'i' : `${imStr}i`;
      if (re === 0n) return `${im < 0n ? '-' : ''}${imPart}`;
      return `${ratLiteral(re, d)}${im < 0n ? '-' : '+'}${imPart}`;
    }
    case 'complex': {
      const re = Number(value.re);
      const im = Number(value.im);
      return numericComplexLiteral(re, im);
    }
    case 'text': return String(value.value);
    case 'boolean': return value.value ? 'true' : 'false';
    case 'symbolic': return String(value.text);
    case 'assignment': return literalFromSerialized(value.value);
    default: return null;
  }
}

function numericComplexLiteral(re, im) {
  const clean = (v) => (Math.abs(v) < 1e-12 ? 0 : v);
  const r = clean(re);
  const i = clean(im);
  if (i === 0) return String(r);
  const imAbs = String(Math.abs(i));
  const imPart = imAbs === '1' ? 'i' : `${imAbs}i`;
  if (r === 0) return `${i < 0 ? '-' : ''}${imPart}`;
  return `${r}${i < 0 ? '-' : '+'}${imPart}`;
}

function parseDecimalComplexText(text) {
  const s = String(text).trim();
  if (!s.includes('i')) {
    const n = Number(s);
    return Number.isFinite(n) ? n : undefined;
  }
  const body = s.slice(0, -1);
  const m = /^([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)?([+-])?(?:(\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)?$/i.exec(body);
  if (m) {
    const hasReal = m[1] !== undefined && m[1] !== '' && m[1] !== '+' && m[1] !== '-';
    if (hasReal) {
      const re = Number(m[1]);
      const sign = m[2] === '-' ? -1 : 1;
      const coeff = m[3] !== undefined && m[3] !== '' ? Number(m[3]) : 1;
      const im = sign * coeff;
      if (Number.isFinite(re) && Number.isFinite(im)) return { re, im };
    } else {
      let coeffText = m[3] !== undefined && m[3] !== '' ? m[3] : '1';
      if (m[2] === '-') coeffText = `-${coeffText}`;
      else if (m[1] === '-') coeffText = `-${coeffText}`;
      const im = Number(coeffText);
      if (Number.isFinite(im)) return { re: 0, im };
    }
  }
  return undefined;
}

function approxFromSerialized(value, decimalText, exactMode = true) {
  if (value && typeof value === 'object') {
    if (value.type === 'float') return Number.isFinite(value.value) ? value.value : undefined;
    if (value.type === 'complex') {
      if (Number.isFinite(value.re) && Number.isFinite(value.im)) return { re: value.re, im: value.im };
    }
    if (value.type === 'complex_rational') {
      if (!exactMode && decimalText) {
        const parsed = parseDecimalComplexText(decimalText);
        if (parsed !== undefined) return parsed;
      }
      const d = Number(value.d || '1');
      const re = Number(value.re) / d;
      const im = Number(value.im) / d;
      if (Number.isFinite(re) && Number.isFinite(im)) return { re, im };
    }
    if (value.type === 'rational') {
      if (!exactMode && decimalText) {
        const parsed = parseDecimalComplexText(decimalText);
        if (parsed !== undefined) return parsed;
      }
      const n = Number(value.n);
      const d = Number(value.d);
      if (Number.isFinite(n) && Number.isFinite(d) && d !== 0) return n / d;
      if (decimalText) return parseDecimalComplexText(decimalText);
    }
    if (value.type === 'symbolic') return undefined;
  }
  if (decimalText && typeof decimalText === 'string') return parseDecimalComplexText(decimalText);
  return undefined;
}

function resultFromReport(report, options = {}) {
  const exactMode = options.exact !== false;
  const kindMap = {
    number: 'number',
    complex: 'complex',
    symbolic: 'expression',
    equation: 'expression',
    text: 'text',
    boolean: 'boolean',
    matrix: 'matrix',
    vector: 'list',
    solution: 'solutions',
    definition: 'text',
    assignment: 'number',
  };
  const kind = kindMap[report.kind] || 'number';
  if (kind === 'solutions') {
    const sols = (report.value && report.value.solutions) || [];
    return {
      ok: true,
      result: { kind: 'solutions', solutions: sols.map((entry) => ({ [entry.variable]: literalFromSerialized(entry.value) })) },
      steps: report.steps || [],
    };
  }
  if (kind === 'matrix' || kind === 'list') {
    const serialized = report.value && (report.value.rows || report.value.items);
    const rows = serialized ? serialized.map((row) => (Array.isArray(row) ? row.map((v) => literalFromSerialized(v)) : literalFromSerialized(row))) : [];
    return { ok: true, result: { kind, value: rows }, steps: report.steps || [] };
  }
  const exact = report.exact ?? null;
  const decimal = report.decimal ?? null;
  const value = exactMode ? (exact ?? decimal) : (decimal ?? exact);
  const result = { kind, exact, decimal, value };
  if (kind === 'expression') {
    result.value = exact ?? decimal;
  }
  const approx = approxFromSerialized(report.value, decimal, exactMode);
  if (approx !== undefined) result.approx = approx;
  if (report.latex) result.latex = report.latex;
  return { ok: true, result, steps: report.steps || [] };
}

const FREE_WORDS = new Set([
  ...Adv.FUNCTION_NAMES.map((n) => n.toLowerCase()),
  'pi', 'e', 'tau', 'phi', 'i', 'infinity', 'inf', 'ans',
  'sqrt', 'cbrt', 'nthroot', 'root', 'abs', 'sign', 'exp', 'ln', 'log', 'log10', 'log2',
  'sin', 'cos', 'tan', 'cot', 'sec', 'csc', 'asin', 'acos', 'atan', 'sinh', 'cosh', 'tanh',
  'asinh', 'acosh', 'atanh', 'floor', 'ceil', 'round', 'trunc', 'fact', 'factorial',
]);

function firstUnknownVariable(text, input) {
  const src = String(text || '');
  const re = /[A-Za-z_][A-Za-z0-9_]*/g;
  let m;
  while ((m = re.exec(src)) !== null) {
    const name = m[0];
    const lower = name.toLowerCase();
    if (FREE_WORDS.has(lower)) continue;
    if (lower === 'true' || lower === 'false') continue;
    const idx = String(input).indexOf(name);
    return { name, position: idx >= 0 ? idx : 0 };
  }
  return null;
}

function handleEvaluate(request) {
  const rawInput = String(request.input ?? '');
  const opts = engineOptions(request.options);
  const report = Adv.evaluate(rawInput, opts);
  if (!report || report.ok === false) return errorFromEnvelope(report);
  if (report.kind === 'symbolic') {
    const text = report.exact || (report.value && report.value.text) || '';
    const unknown = firstUnknownVariable(text, rawInput);
    if (unknown) return protocolError('unknown_variable', `Unknown variable: ${unknown.name}`, unknown.position);
  }
  return resultFromReport(report, opts);
}

function stepsPlain(steps) {
  if (!Array.isArray(steps)) return [];
  return steps.map((step) => {
    if (typeof step === 'string') return step;
    if (step && typeof step === 'object') {
      const out = { ...step };
      for (const key of Object.keys(out)) {
        if (!/^(latex|tex|mathml|katex)$/i.test(key) && typeof out[key] === 'string' && /\\[A-Za-z]+/.test(out[key])) {
          out[key] = out[key].replace(/\\[A-Za-z]+/g, '');
        }
      }
      return out;
    }
    return String(step);
  });
}

function handleSolve(request) {
  const input = request.input;
  const options = request.options || {};
  const domain = options.domain ?? 'complex';
  let solved;
  try {
    solved = Solver.solve(input, { variable: options.variable, domain });
  } catch (err) {
    return protocolError(err && err.code, err && err.message ? err.message : String(err));
  }
  if (!solved || solved.ok === false) return protocolError(solved && solved.code, (solved && solved.error) || 'Could not solve');
  if (['inconsistent', 'no_solution', 'none', 'underdetermined'].includes(solved.status)) {
    return protocolError('no_solution', solved.error || solved.result || 'No solution');
  }
  const exactList = Array.isArray(solved.solutions_exact) && solved.solutions_exact.length ? solved.solutions_exact : solved.solutions;
  const numericList = Array.isArray(solved.solutions_numeric) ? solved.solutions_numeric : [];
  const isSystem = Array.isArray(exactList) && exactList.length > 0 && typeof exactList[0] === 'object' && exactList[0] !== null && !Array.isArray(exactList[0]);
  const realOk = (entry) => {
    if (domain !== 'real') return true;
    if (entry && typeof entry === 'object') {
      return Object.values(entry).every((v) => !v || Math.abs(v.im ?? 0) <= 1e-9);
    }
    return true;
  };
  if (isSystem) {
    const out = [];
    for (let i = 0; i < exactList.length; i += 1) {
      const num = numericList[i];
      if (domain === 'real' && num && typeof num === 'object') {
        const values = Object.values(num);
        if (values.some((v) => v && typeof v === 'object' && Math.abs(v.im ?? 0) > 1e-9)) continue;
      }
      const assignment = {};
      if (exactList[i] && typeof exactList[i] === 'object') {
        for (const [k, v] of Object.entries(exactList[i])) assignment[k] = String(v);
      } else if (num && typeof num === 'object') {
        for (const [k, v] of Object.entries(num)) assignment[k] = v && typeof v === 'object' ? numericComplexLiteral(v.re, v.im) : String(v);
      }
      if (Object.keys(assignment).length) out.push(assignment);
    }
    if (!out.length) return protocolError('no_solution', 'No solution in the requested domain');
    return { ok: true, result: { kind: 'solutions', solutions: out }, steps: stepsPlain(solved.steps) };
  }
  const variable = solved.variable || options.variable || 'x';
  const literals = [];
  if (exactList && exactList.length) {
    for (let i = 0; i < exactList.length; i += 1) {
      const num = numericList[i];
      if (domain === 'real' && num && typeof num === 'object' && Math.abs(num.im ?? 0) > 1e-9) continue;
      if (domain === 'real' && num && typeof num === 'object' && Number.isFinite(num.im) && !Number.isFinite(num.re)) continue;
      const text = String(exactList[i]);
      if (domain === 'real' && /i\b/.test(text) && !/^[^i]*$/.test(text)) {
        // exact literal that is complex; keep only when its numeric form is real
        if (!num || Math.abs(num.im ?? 0) > 1e-9) continue;
      }
      literals.push(text);
    }
  }
  if (!literals.length && numericList.length) {
    for (const num of numericList) {
      if (!num || typeof num !== 'object') continue;
      if (domain === 'real' && Math.abs(num.im ?? 0) > 1e-9) continue;
      literals.push(numericComplexLiteral(num.re, num.im ?? 0));
    }
  }
  if (!literals.length) return protocolError('no_solution', 'No solution in the requested domain');
  return { ok: true, result: { kind: 'solutions', solutions: { [variable]: literals } }, steps: stepsPlain(solved.steps) };
}

function symbolicExpressionResult(node) {
  const text = CAS.toText(node);
  const latex = CAS.toLatex(node);
  let free = [];
  try {
    const found = CAS.freeSymbols(node);
    free = found instanceof Set ? [...found] : Array.from(found || []);
  } catch { free = []; }
  if (!free || free.length === 0) {
    return { ok: true, result: { kind: 'number', exact: text, decimal: text, value: text, approx: Number(text) } };
  }
  return { ok: true, result: { value: text, latex } };
}

function handleCas(request) {
  const options = request.options || {};
  const input = String(request.input ?? '');
  try {
    switch (request.op) {
      case 'simplify': return symbolicExpressionResult(CAS.simplify(input));
      case 'expand': return symbolicExpressionResult(CAS.expand(input));
      case 'factor': return symbolicExpressionResult(CAS.factor(input));
      case 'partialFractions': return symbolicExpressionResult(CAS.partialFractions(input));
      case 'substitute': {
        const variable = options.variable ?? 'x';
        return symbolicExpressionResult(CAS.substitute(input, { [variable]: String(options.value ?? '0') }));
      }
      default: return protocolError('unsupported_operation', `Unsupported operation ${request.op}`);
    }
  } catch (err) {
    return protocolError(err && err.code, err && err.message ? err.message : String(err), err && (err.position ?? err.extra?.position));
  }
}

function substituteExpression(exprText, variable, valueText) {
  const report = Adv.evaluate(`substitute((${exprText}), ${variable}, (${valueText}))`, engineOptions({}));
  return report;
}

function handleDifferentiate(request) {
  const options = request.options || {};
  const variable = options.variable ?? 'x';
  const order = Number.isInteger(options.order) && options.order > 0 ? options.order : 1;
  const input = String(request.input ?? '');
  const call = order > 1
    ? `diff((${input}), ${variable}, ${order})`
    : `diff((${input}), ${variable})`;
  const report = Adv.evaluate(call, engineOptions({ ...options, complex: true }));
  if (!report || report.ok === false) return errorFromEnvelope(report);
  if (options.at !== undefined) {
    const atReport = Adv.evaluate(`substitute((${report.exact}), ${variable}, (${String(options.at)}))`, engineOptions({ ...options, complex: true }));
    if (!atReport || atReport.ok === false) return errorFromEnvelope(atReport);
    return resultFromReport(atReport, { exact: true });
  }
  return { ok: true, result: { kind: 'expression', value: report.exact, latex: report.latex || '' }, steps: report.steps || [] };
}

function handleIntegrate(request) {
  const options = request.options || {};
  const variable = options.variable ?? 'x';
  const input = String(request.input ?? '');
  const hasLower = options.lower !== undefined && options.lower !== null;
  const hasUpper = options.upper !== undefined && options.upper !== null;
  const call = hasLower && hasUpper
    ? `integrate((${input}), ${variable}, (${String(options.lower)}), (${String(options.upper)}))`
    : `integrate((${input}), ${variable})`;
  const report = Adv.evaluate(call, engineOptions({ ...options, complex: true }));
  if (!report || report.ok === false) return errorFromEnvelope(report);
  if (!hasLower || !hasUpper) {
    const text = report.exact || report.decimal || '';
    const value = /C\b/.test(text) ? text : `${text} + C`;
    return { ok: true, result: { kind: 'expression', value, latex: report.latex || '' }, steps: report.steps || [] };
  }
  return resultFromReport(report, { exact: true });
}

function handleCalculusSum(request) {
  const options = request.options || {};
  const variable = options.variable ?? 'k';
  const input = String(request.input ?? '');
  const fn = request.op === 'product' ? 'product' : 'sum';
  const call = `${fn}((${input}), ${variable}, (${String(options.lower ?? '0')}), (${String(options.upper ?? '0')}))`;
  const report = Adv.evaluate(call, engineOptions({ ...options, complex: true }));
  if (!report || report.ok === false) return errorFromEnvelope(report);
  return resultFromReport(report, { exact: true });
}

function handleLimit(request) {
  const options = request.options || {};
  const variable = options.variable ?? 'x';
  const direction = options.direction ?? 'both';
  const point = String(options.point ?? '0');
  const call = `limit((${String(request.input ?? '')}), ${variable}, (${point}), ${direction})`;
  const report = Adv.evaluate(call, engineOptions({ ...options, complex: true }));
  if (!report || report.ok === false) return errorFromEnvelope(report);
  return resultFromReport(report, { exact: true });
}

function handleSeries(request) {
  const options = request.options || {};
  const variable = options.variable ?? 'x';
  const at = String(options.at ?? '0');
  const order = Number.isInteger(options.order) ? options.order : 5;
  const call = `series((${String(request.input ?? '')}), ${variable}, (${at}), ${order})`;
  const report = Adv.evaluate(call, engineOptions({ ...options, complex: true }));
  if (!report || report.ok === false) return errorFromEnvelope(report);
  return { ok: true, result: { kind: 'expression', value: report.exact, latex: report.latex || '' }, steps: report.steps || [] };
}

function numberValue(n) {
  const text = String(n);
  return { ok: true, result: { kind: 'number', exact: text, decimal: text, value: text, approx: n } };
}

function handleMatrix(request) {
  const options = request.options || {};
  const op = String(options.operation ?? '').toLowerCase();
  const vectorOps = new Set(['dot', 'cross', 'norm', 'angle']);
  try {
    if (vectorOps.has(op)) {
      const out = Matrix.vectorOperations({ ...options, angleUnit: options.angleMode ?? 'rad' });
      if (op === 'dot' || op === 'norm' || op === 'angle') {
        const text = Array.isArray(out.result) ? out.result[0] : String(out.result);
        const approx = Number(text);
        return { ok: true, result: { kind: 'number', exact: text, decimal: text, value: text, ...(Number.isFinite(approx) ? { approx } : {}) } };
      }
      if (op === 'cross') return { ok: true, result: { kind: 'list', value: out.result.map(String) } };
    }
    const out = Matrix.matrixOperations(options);
    if (out && out.ok === false) return protocolError(out.code, out.error);
    const value = out.result;
    if (op === 'eigenvalues') {
      const items = Array.isArray(value) ? value.map((it) => (it && typeof it === 'object' ? String(it.value) : String(it))) : [];
      return { ok: true, result: { kind: 'list', value: items } };
    }
    if (op === 'nullspace') {
      const rows = [];
      for (const basis of Array.isArray(value) ? value : []) {
        if (Array.isArray(basis)) rows.push(basis.map((entry) => (Array.isArray(entry) ? String(entry[0]) : String(entry))));
      }
      return { ok: true, result: { kind: 'matrix', value: rows } };
    }
    if (op === 'solve') {
      let vector = value;
      if (Array.isArray(value) && value.length && value.every((row) => Array.isArray(row))) vector = value.map((row) => row[0]);
      return { ok: true, result: { kind: 'list', value: (Array.isArray(vector) ? vector : []).map((v) => (Array.isArray(v) ? String(v[0]) : String(v))) } };
    }
    if (Array.isArray(value)) {
      return { ok: true, result: { kind: 'matrix', value: value.map((row) => (Array.isArray(row) ? row.map((v) => (Array.isArray(v) ? String(v[0]) : String(v))) : [String(row)])) } };
    }
    const text = String(value);
    const approx = Number(text);
    return { ok: true, result: { kind: 'number', exact: text, decimal: text, value: text, ...(Number.isFinite(approx) ? { approx } : {}) } };
  } catch (err) {
    return protocolError(err && err.code, err && err.message ? err.message : String(err));
  }
}

function distributionParams(options) {
  const name = String(options.distribution ?? '').toLowerCase();
  const parameters = options.parameters || {};
  const num = (key, fallback) => {
    const v = parameters[key];
    return v === undefined || v === null || v === '' ? fallback : Number(v);
  };
  switch (name) {
    case 'normal': return { name: 'normal', params: [num('mean', 0), num('sd', 1)] };
    case 'binomial': return { name: 'binomial', params: [num('n', 1), num('p', 0.5)] };
    case 'poisson': return { name: 'poisson', params: [num('lambda', 1)] };
    case 'geometric': return { name: 'geometric', params: [num('p', 0.5)] };
    case 'hypergeometric': return { name: 'hypergeometric', params: [num('N', 1), num('K', 0), num('n', 0)] };
    case 'chisquare': return { name: 'chiSquare', params: [num('df', 1)] };
    case 'studentt': return { name: 'studentT', params: [num('df', 1)] };
    default: return null;
  }
}

function handleDistribution(request) {
  const options = request.options || {};
  const info = distributionParams(options);
  if (!info) return protocolError('invalid_argument', `Unknown distribution ${options.distribution}`);
  const operation = String(options.operation ?? '').toLowerCase();
  let dist;
  try {
    dist = Stats.getDistribution(info.name);
    const args = info.params.map((v) => {
      if (!Number.isFinite(v)) throw Object.assign(new Error('Distribution parameter must be a number'), { code: 'EINVAL' });
      return v;
    });
    let value;
    switch (operation) {
      case 'pdf':
        if (typeof dist.pdf !== 'function') throw Object.assign(new Error(`${info.name} has no PDF`), { code: 'EINVAL' });
        value = dist.pdf(Number(options.x), ...args);
        break;
      case 'pmf':
      case 'pdfOrPmf': {
        const fn = dist.pdf ?? dist.pmf;
        if (typeof fn !== 'function') throw Object.assign(new Error(`${info.name} has no PMF`), { code: 'EINVAL' });
        value = fn(Number(options.x), ...args);
        break;
      }
      case 'cdf':
        value = dist.cdf(Number(options.x), ...args);
        break;
      case 'inversecdf':
        value = dist.invCdf(Number(options.p), ...args);
        break;
      case 'mean':
        value = dist.mean(...args);
        break;
      case 'variance':
        value = dist.variance(...args);
        break;
      default:
        return protocolError('unsupported_operation', `Unsupported distribution operation ${options.operation}`);
    }
    if (typeof value !== 'number' || !Number.isFinite(value)) {
      return protocolError('invalid_argument', 'The distribution operation is undefined for these parameters');
    }
    return numberValue(value);
  } catch (err) {
    return protocolError('invalid_argument', err && err.message ? err.message : String(err));
  }
}

function handleStat(request) {
  const options = request.options || {};
  const op = String(options.operation ?? '').toLowerCase();
  try {
    const data = Array.isArray(options.data) ? options.data.map(Number) : [];
    switch (op) {
      case 'mean': return numberValue(Stats.mean(data));
      case 'median': return numberValue(Stats.median(data));
      case 'mode': {
        const values = Stats.mode(data);
        if (values.length === 1) return numberValue(values[0]);
        return { ok: true, result: { kind: 'list', value: values.map((v) => String(v)) } };
      }
      case 'sum': return numberValue(Stats.sum(data));
      case 'min': return numberValue(Stats.min(data));
      case 'max': return numberValue(Stats.max(data));
      case 'range': return numberValue(Stats.range(data));
      case 'variance': return numberValue(Stats.variance(data, { sample: options.sample === true }));
      case 'std': return numberValue(Stats.std(data, { sample: options.sample === true }));
      case 'correlation': return numberValue(Stats.correlation((options.xs || []).map(Number), (options.ys || []).map(Number)));
      case 'regression': {
        const fit = Stats.regress(String(options.model ?? 'linear'), (options.xs || []).map(Number), (options.ys || []).map(Number));
        let fields;
        const model = String(options.model ?? 'linear').toLowerCase();
        if (model === 'linear') fields = { slope: fit.slope, intercept: fit.intercept, r: fit.r };
        else if (model === 'quadratic') {
          const coeffs = fit.coefficients || [0, 0, 0];
          fields = { a: coeffs[2], b: coeffs[1], c: coeffs[0] };
        } else if (model === 'exponential') fields = { a: fit.a, b: fit.base ?? Math.exp(fit.b) };
        else if (model === 'log' || model === 'logarithmic') fields = { a: fit.a, b: fit.b };
        else if (model === 'power') fields = { a: fit.a, b: fit.b };
        else return protocolError('invalid_argument', `Unknown regression model ${options.model}`);
        return { ok: true, result: { kind: 'regression', model, ...fields } };
      }
      default: return protocolError('unsupported_operation', `Unsupported statistic ${options.operation}`);
    }
  } catch (err) {
    return protocolError('invalid_argument', err && err.message ? err.message : String(err));
  }
}

function baseRadix(name) {
  switch (String(name ?? 'dec').toLowerCase()) {
    case 'bin': case 'binary': case '2': return 2;
    case 'oct': case 'octal': case '8': return 8;
    case 'dec': case 'decimal': case '10': return 10;
    case 'hex': case 'hexadecimal': case '16': return 16;
    default: return null;
  }
}

function handleConvertBase(request) {
  const options = request.options || {};
  const fromText = String(options.from ?? 'auto').toLowerCase();
  const toText = String(options.to ?? 'dec').toLowerCase();
  const toRadix = baseRadix(toText);
  if (toRadix === null) return protocolError('invalid_argument', `Unknown base ${options.to}`);
  const fromRadix = fromText === 'auto' ? 'auto' : baseRadix(fromText);
  if (fromRadix === null) return protocolError('invalid_argument', `Unknown base ${options.from}`);
  try {
    const parsed = Bases.parseRational(String(request.input), { base: fromRadix });
    let numerator = parsed.numerator;
    const denominator = parsed.denominator;
    if (denominator === 1n && numerator < 0n && options.wordSize !== undefined && options.wordSize !== null) {
      const width = Number(options.wordSize);
      if (Number.isInteger(width) && width > 0 && width <= 1024) numerator = (1n << BigInt(width)) + numerator;
    }
    const text = Bases.formatRational({ numerator, denominator }, toRadix, { uppercase: true, trim: true, precision: 200 });
    return { ok: true, result: { kind: 'text', value: text } };
  } catch (err) {
    return protocolError('invalid_argument', err && err.message ? err.message : String(err));
  }
}

function handleBitwise(request) {
  const options = request.options || {};
  const op = String(options.operation ?? '').toLowerCase();
  const width = Number(options.width ?? options.wordSize ?? 32);
  const a = BigInt(options.a ?? 0);
  const b = options.b !== undefined && options.b !== null ? BigInt(options.b) : 0n;
  const mask = (1n << BigInt(width)) - 1n;
  let value;
  try {
    switch (op) {
      case 'and': value = a & b; break;
      case 'or': value = a | b; break;
      case 'xor': value = a ^ b; break;
      case 'not': value = mask ^ (a & mask); break;
      case 'shl': value = a << b; break;
      case 'shr': value = a >> b; break;
      case 'rol': {
        const shift = ((Number(b) % width) + width) % width;
        const u = a & mask;
        value = shift === 0 ? u : (((u << BigInt(shift)) | (u >> BigInt(width - shift))) & mask);
        break;
      }
      case 'ror': {
        const shift = ((Number(b) % width) + width) % width;
        const u = a & mask;
        value = shift === 0 ? u : (((u >> BigInt(shift)) | (u << BigInt(width - shift))) & mask);
        break;
      }
      default: return protocolError('unsupported_operation', `Unsupported bitwise operation ${options.operation}`);
    }
  } catch (err) {
    return protocolError('invalid_argument', err && err.message ? err.message : String(err));
  }
  const text = value.toString();
  return { ok: true, result: { kind: 'number', exact: text, decimal: text, value: text, approx: Number(value) } };
}

function handleSession(request) {
  const options = request.options || {};
  const statements = Array.isArray(options.statements) ? options.statements : [];
  if (!statements.length) return protocolError('invalid_argument', 'session needs at least one statement');
  let variables = {};
  let functions = {};
  let ans = null;
  const values = [];
  for (const statement of statements) {
    const opts = engineOptions({ ...options, complex: true });
    const callOpts = { ...opts, variables: { ...variables, ...(ans !== null ? { Ans: ans } : {}) }, functions };
    const report = Adv.evaluate(String(statement), callOpts);
    if (!report || report.ok === false) return errorFromEnvelope(report);
    if (report.variables) variables = { ...report.variables };
    if (report.functions) functions = { ...report.functions };
    if (report.kind === 'assignment') {
      const literal = literalFromSerialized(report.value && report.value.value);
      const entry = { kind: 'number', exact: literal, decimal: literal, value: literal };
      values.push(entry);
      if (literal !== null) ans = literal;
    } else if (report.kind === 'definition') {
      const text = report.exact || '';
      values.push(text);
    } else {
      const built = resultFromReport(report, { exact: true });
      values.push(built.result);
      if (built.result && (built.result.kind === 'number' || built.result.kind === 'complex')) {
        ans = built.result.exact ?? built.result.value ?? null;
      }
    }
  }
  return { ok: true, result: { kind: 'list', value: values } };
}

export default function invoke(request) {
  const op = request && request.op;
  const options = (request && request.options) || {};
  switch (op) {
    case 'evaluate': return handleEvaluate(request);
    case 'solve': return handleSolve(request);
    case 'differentiate': return handleDifferentiate(request);
    case 'integrate': return handleIntegrate(request);
    case 'limit': return handleLimit(request);
    case 'sum':
    case 'product': return handleCalculusSum(request);
    case 'series': return handleSeries(request);
    case 'simplify':
    case 'expand':
    case 'factor':
    case 'partialFractions':
    case 'substitute': return handleCas(request);
    case 'matrix': return handleMatrix(request);
    case 'stat': return handleStat(request);
    case 'distribution': return handleDistribution(request);
    case 'convertBase': return handleConvertBase(request);
    case 'bitwise': return handleBitwise(request);
    case 'session': return handleSession(request);
    default: return protocolError('unsupported_operation', `Unsupported operation ${op}`);
  }
}
