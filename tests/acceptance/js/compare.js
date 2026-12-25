// Result matchers for the acceptance harness. A matcher checks a typed result
// object (or a shorthand primitive) against the expectation written in a
// fixture, comparing exact literals as rationals, approximations within a
// tolerance, expressions by sampling, and solution sets without regard to order.

import {
  Rational, ZERO, ONE,
  parseNumberLiteral, parseComplexLiteral, canonicalText, normalizeUnicodeMath,
  formatComplex, isScientificText, isEngineeringText, countSignificantDigits,
} from './rat.js';
import { evaluateExpression, equivalentExpressions } from './expr.js';

export const MATCHER_KEYS = new Set([
  'exact', 'decimal', 'value', 'string', 'approx', 'approxComplex',
  'solutions', 'solutionsApprox', 'expression', 'expressionUpToConstant',
  'matrix', 'set', 'list', 'fields', 'anyOf', 'allOf', 'not', 'equals', 'empty',
  'intDigits', 'intPrefix', 'intSuffix', 'scientific', 'engineering', 'sigFigs',
  'prefix', 'suffix', 'minLength', 'regex', 'aspect', 'tolerance', 'variable',
]);

const MODIFIER_KEYS = new Set(['tolerance', 'variable', 'aspect']);

export const ERROR_CODES = [
  'syntax_error', 'unknown_function', 'unknown_variable', 'division_by_zero',
  'domain_error', 'invalid_argument', 'unsupported_operation', 'limit_does_not_exist',
  'convergence_error', 'dimension_error', 'no_solution',
];

export function isPlainObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function asText(value) {
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'bigint') return String(value);
  return undefined;
}

function complexTextFromParts(obj) {
  if (obj.re === undefined || obj.im === undefined) return undefined;
  try {
    const reNum = asText(obj.re);
    const imNum = asText(obj.im);
    if (reNum === undefined || imNum === undefined) return undefined;
    const re = parseNumberLiteral(reNum);
    const im = parseNumberLiteral(imNum);
    return formatComplex(re, im);
  } catch {
    return undefined;
  }
}

function isScalarResult(result) {
  if (!isPlainObject(result)) return true;
  if (result.kind === undefined) return true;
  return ['number', 'complex', 'scalar', 'text'].includes(result.kind);
}

export function resultText(result, aspect = 'value') {
  if (result === null || result === undefined) return undefined;
  if (typeof result === 'string') return aspect === 'latex' ? undefined : result;
  if (typeof result === 'number' || typeof result === 'bigint') return String(result);
  if (typeof result === 'boolean') return undefined;
  if (!isPlainObject(result)) return undefined;
  const scalar = isScalarResult(result);
  const parts = complexTextFromParts(result);
  if (aspect === 'latex') return asText(result.latex);
  if (aspect === 'value') {
    return asText(result.value) ?? asText(result.display) ?? asText(result.exact) ?? asText(result.decimal) ?? (scalar ? parts : undefined);
  }
  if (aspect === 'display') {
    return asText(result.display) ?? asText(result.value) ?? asText(result.exact) ?? asText(result.decimal) ?? (scalar ? parts : undefined);
  }
  if (aspect === 'exact') {
    return asText(result.exact) ?? (scalar ? (asText(result.value) ?? asText(result.display)) : undefined) ?? (scalar ? parts : undefined);
  }
  if (aspect === 'decimal') {
    return asText(result.decimal) ?? (scalar ? (asText(result.value) ?? asText(result.display) ?? asText(result.exact)) : undefined) ?? (scalar ? parts : undefined);
  }
  return undefined;
}

export function displayTextOf(result) {
  return resultText(result, 'display') ?? resultText(result, 'value') ?? resultText(result, 'decimal') ?? resultText(result, 'exact');
}

function literalOf(value) {
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new SyntaxError('non-finite number');
    return parseComplexLiteral(String(value));
  }
  if (typeof value === 'bigint') return { re: new Rational(value), im: ZERO };
  if (typeof value === 'string') return parseComplexLiteral(value);
  if (isPlainObject(value) && value.re !== undefined && value.im !== undefined) {
    const reText = asText(value.re);
    const imText = asText(value.im);
    if (reText === undefined || imText === undefined) throw new SyntaxError('complex parts must be numbers or strings');
    return { re: parseNumberLiteral(reText), im: parseNumberLiteral(imText) };
  }
  if (isPlainObject(value)) {
    const text = resultText(value, 'exact') ?? resultText(value, 'value');
    if (text !== undefined) return parseComplexLiteral(text);
  }
  throw new SyntaxError('not a numeric literal');
}

function literalKey(value) {
  const c = literalOf(value);
  return `${c.re.n}/${c.re.d},${c.im.n}/${c.im.d}`;
}

function approxFromText(value) {
  if (typeof value === 'number') {
    return Number.isFinite(value) ? { ok: true, re: value, im: 0 } : { ok: false, reason: 'non-finite number' };
  }
  if (typeof value === 'bigint') {
    const n = Number(value);
    return Number.isFinite(n) ? { ok: true, re: n, im: 0 } : { ok: false, reason: 'number too large' };
  }
  if (isPlainObject(value)) return approxComplexOf(value);
  if (typeof value !== 'string') return { ok: false, reason: 'not a numeric value' };
  const s = value.trim();
  if (!s) return { ok: false, reason: 'empty value' };
  if (/^(?:nan|undefined|null|infinity|-infinity)$/i.test(s)) return { ok: false, reason: `non-numeric value '${s}'` };
  try {
    const c = parseComplexLiteral(s);
    const re = c.re.toNumber();
    const im = c.im.toNumber();
    if (Number.isFinite(re) && Number.isFinite(im)) return { ok: true, re, im };
  } catch {
    // Fall through to the expression evaluator for values such as sqrt(2).
  }
  try {
    const v = evaluateExpression(s, {});
    if (Number.isFinite(v)) return { ok: true, re: v, im: 0 };
  } catch {
    // Fall through to the failure result.
  }
  return { ok: false, reason: `cannot read numeric value from '${s}'` };
}

export function approxComplexOf(result) {
  if (typeof result === 'number' || typeof result === 'bigint' || typeof result === 'string') return approxFromText(result);
  if (!isPlainObject(result)) return { ok: false, reason: 'not a numeric result' };
  if (result.approx !== undefined) {
    if (typeof result.approx === 'number') {
      return Number.isFinite(result.approx) ? { ok: true, re: result.approx, im: 0 } : { ok: false, reason: 'non-finite approx' };
    }
    if (isPlainObject(result.approx) && result.approx.re !== undefined && result.approx.im !== undefined) {
      const re = approxFromText(result.approx.re);
      const im = approxFromText(result.approx.im);
      if (re.ok && im.ok) return { ok: true, re: re.re, im: im.re };
    }
  }
  if (result.re !== undefined && result.im !== undefined && isScalarResult(result)) {
    const re = approxFromText(result.re);
    const im = approxFromText(result.im);
    if (re.ok && im.ok) return { ok: true, re: re.re, im: im.re };
  }
  for (const aspect of ['value', 'decimal', 'exact', 'display']) {
    const text = resultText(result, aspect);
    if (text !== undefined) {
      const parsed = approxFromText(text);
      if (parsed.ok) return parsed;
    }
  }
  return { ok: false, reason: 'no numeric value in result' };
}

function closeScaled(actual, expected, tolerance) {
  return Number.isFinite(actual) && Math.abs(actual - expected) <= tolerance * Math.max(1, Math.abs(expected));
}

function closeComplex(actual, expected, tolerance) {
  return closeScaled(actual.re, expected.re, tolerance) && closeScaled(actual.im, expected.im, tolerance);
}

function deepEqual(a, b) {
  if (a === b) return true;
  if (typeof a === 'number' && typeof b === 'number') return Number.isNaN(a) && Number.isNaN(b);
  if (Array.isArray(a) || Array.isArray(b)) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
    return a.every((item, i) => deepEqual(item, b[i]));
  }
  if (isPlainObject(a) && isPlainObject(b)) {
    const ka = Object.keys(a).sort();
    const kb = Object.keys(b).sort();
    if (ka.length !== kb.length || ka.some((k, i) => k !== kb[i])) return false;
    return ka.every((k) => deepEqual(a[k], b[k]));
  }
  return false;
}

function normalizeSolutions(value) {
  const expandObjectMap = (obj) => {
    const keys = Object.keys(obj);
    if (keys.length === 0) return { ok: false, reason: 'no variables in solution set' };
    let list = [{}];
    for (const key of keys) {
      const raw = obj[key];
      const values = Array.isArray(raw) ? raw : [raw];
      if (values.length === 0) return { ok: false, reason: `no values for '${key}'` };
      const next = [];
      for (const base of list) for (const val of values) next.push({ ...base, [key]: val });
      list = next;
    }
    return { ok: true, assignments: list };
  };
  if (Array.isArray(value)) {
    const assignments = [];
    for (const item of value) {
      if (isPlainObject(item)) {
        const expanded = expandObjectMap(item);
        if (!expanded.ok) return expanded;
        assignments.push(...expanded.assignments);
      } else if (typeof item === 'string' && item.includes('=')) {
        const assignment = {};
        const parts = item.split(',').map((s) => s.trim()).filter(Boolean);
        let valid = true;
        for (const part of parts) {
          const m = /^([A-Za-z_]\w*)\s*=\s*(.+)$/.exec(part);
          if (!m) { valid = false; break; }
          assignment[m[1]] = m[2].trim();
        }
        if (!valid) return { ok: false, reason: `unrecognized solution entry '${item}'` };
        assignments.push(assignment);
      } else if (typeof item === 'string' || typeof item === 'number') {
        assignments.push({ x: item });
      } else {
        return { ok: false, reason: 'unrecognized solution entry' };
      }
    }
    return { ok: true, assignments };
  }
  if (isPlainObject(value)) {
    if (value.solutions !== undefined) return normalizeSolutions(value.solutions);
    if (value.roots !== undefined) return normalizeSolutions(value.roots);
    if (value.value !== undefined && (Array.isArray(value.value) || isPlainObject(value.value))) {
      return normalizeSolutions(value.value);
    }
    const keys = Object.keys(value).filter((k) => !['kind', 'steps', 'latex', 'display', 'method', 'notes', 'warnings'].includes(k));
    if (keys.length === 0) return { ok: false, reason: 'no solutions in result' };
    const map = {};
    for (const key of keys) map[key] = value[key];
    return expandObjectMap(map);
  }
  return { ok: false, reason: 'unrecognized solution set' };
}

function assignmentKey(assignment) {
  const keys = Object.keys(assignment).sort();
  const parts = [];
  for (const key of keys) {
    try {
      parts.push(`${key}=${literalKey(assignment[key])}`);
    } catch (err) {
      return { ok: false, reason: `solution ${key} is not a numeric literal: ${err.message}` };
    }
  }
  return { ok: true, key: parts.join(';'), vars: keys.join(',') };
}

function matchSolutionsExact(actual, expected) {
  const a = normalizeSolutions(actual);
  if (!a.ok) return { pass: false, reason: `actual solutions: ${a.reason}` };
  const e = normalizeSolutions(expected);
  if (!e.ok) return { pass: false, reason: `expected solutions: ${e.reason}` };
  const counts = new Map();
  for (const assignment of a.assignments) {
    const k = assignmentKey(assignment);
    if (!k.ok) return { pass: false, reason: k.reason };
    const full = `${k.vars}|${k.key}`;
    counts.set(full, (counts.get(full) ?? 0) + 1);
  }
  const expectedCounts = new Map();
  for (const assignment of e.assignments) {
    const k = assignmentKey(assignment);
    if (!k.ok) return { pass: false, reason: k.reason };
    const full = `${k.vars}|${k.key}`;
    expectedCounts.set(full, (expectedCounts.get(full) ?? 0) + 1);
  }
  const missing = [];
  for (const [key, count] of expectedCounts) {
    const have = counts.get(key) ?? 0;
    if (have < count) missing.push(key);
  }
  const extra = [];
  for (const [key, count] of counts) {
    const want = expectedCounts.get(key) ?? 0;
    if (count > want) extra.push(key);
  }
  if (missing.length || extra.length) {
    const bits = [];
    if (missing.length) bits.push(`missing ${missing.join(' and ')}`);
    if (extra.length) bits.push(`unexpected ${extra.join(' and ')}`);
    return { pass: false, reason: `solution set mismatch (${bits.join('; ')})` };
  }
  return { pass: true };
}

function approxAssignment(assignment) {
  const keys = Object.keys(assignment).sort();
  const values = {};
  for (const key of keys) {
    const approx = approxFromText(assignment[key]);
    if (!approx.ok) return { ok: false, reason: `solution ${key}: ${approx.reason}` };
    values[key] = approx;
  }
  return { ok: true, keys, values };
}

function matchSolutionsApprox(actual, expected, tolerance) {
  const a = normalizeSolutions(actual);
  if (!a.ok) return { pass: false, reason: `actual solutions: ${a.reason}` };
  const e = normalizeSolutions(expected);
  if (!e.ok) return { pass: false, reason: `expected solutions: ${e.reason}` };
  const actuals = [];
  for (const assignment of a.assignments) {
    const parsed = approxAssignment(assignment);
    if (!parsed.ok) return { pass: false, reason: `actual ${parsed.reason}` };
    actuals.push(parsed);
  }
  const expecteds = [];
  for (const assignment of e.assignments) {
    const parsed = approxAssignment(assignment);
    if (!parsed.ok) return { pass: false, reason: `expected ${parsed.reason}` };
    expecteds.push(parsed);
  }
  if (actuals.length !== expecteds.length) {
    return { pass: false, reason: `expected ${expecteds.length} solution(s), got ${actuals.length}` };
  }
  const used = new Array(actuals.length).fill(false);
  for (const want of expecteds) {
    let found = false;
    for (let i = 0; i < actuals.length; i += 1) {
      if (used[i]) continue;
      const got = actuals[i];
      if (want.keys.join(',') !== got.keys.join(',')) continue;
      let close = true;
      for (const key of want.keys) {
        if (!closeComplex(got.values[key], want.values[key], tolerance)) { close = false; break; }
      }
      if (close) { used[i] = true; found = true; break; }
    }
    if (!found) {
      const wantText = want.keys.map((k) => `${k}=${want.values[k].re}${want.values[k].im ? `+${want.values[k].im}i` : ''}`).join(', ');
      return { pass: false, reason: `no actual solution matches ${wantText} within ${tolerance}` };
    }
  }
  return { pass: true };
}

function extractMatrix(actual) {
  if (Array.isArray(actual)) return actual;
  if (isPlainObject(actual)) {
    for (const key of ['matrix', 'value', 'entries', 'rows']) {
      if (Array.isArray(actual[key])) return actual[key];
    }
  }
  return null;
}

function matchMatrix(actual, matcher) {
  const matrix = extractMatrix(actual);
  if (!matrix) return { pass: false, reason: 'result does not contain a matrix' };
  const expected = matcher.matrix;
  if (matrix.length !== expected.length) {
    return { pass: false, reason: `matrix has ${matrix.length} row(s); expected ${expected.length}` };
  }
  const tolerance = matcher.tolerance;
  const approximate = tolerance !== undefined;
  for (let r = 0; r < expected.length; r += 1) {
    if (!Array.isArray(matrix[r]) || matrix[r].length !== expected[r].length) {
      return { pass: false, reason: `matrix row ${r} has wrong length` };
    }
    for (let c = 0; c < expected[r].length; c += 1) {
      const got = matrix[r][c];
      const want = expected[r][c];
      if (approximate) {
        const ga = approxFromText(got);
        const wa = approxFromText(want);
        if (!ga.ok || !wa.ok || !closeComplex(ga, wa, tolerance)) {
          return { pass: false, reason: `matrix[${r}][${c}]: expected ${want}, got ${got}` };
        }
      } else {
        let gk;
        let wk;
        try {
          gk = literalKey(got);
          wk = literalKey(want);
        } catch (err) {
          return { pass: false, reason: `matrix[${r}][${c}]: ${err.message}` };
        }
        if (gk !== wk) return { pass: false, reason: `matrix[${r}][${c}]: expected ${want}, got ${got}` };
      }
    }
  }
  return { pass: true };
}

function matchLiteralList(actual, expected, ordered, label, options = {}) {
  let list = actual;
  if (isPlainObject(actual)) {
    for (const key of ['value', 'list', 'set', 'items']) {
      if (Array.isArray(actual[key])) { list = actual[key]; break; }
    }
  }
  if (!Array.isArray(list)) return { pass: false, reason: `result is not a ${label}` };
  if (list.length !== expected.length) {
    return { pass: false, reason: `${label} has ${list.length} item(s); expected ${expected.length}` };
  }
  const keyOf = (item) => {
    try { return literalKey(item); } catch (err) { return { error: err.message }; }
  };
  if (ordered) {
    for (let i = 0; i < expected.length; i += 1) {
      if (isPlainObject(expected[i])) {
        const res = matchResult(list[i], expected[i], options);
        if (!res.pass) return { pass: false, reason: `${label}[${i}]: ${res.reason ?? res.failures[0]}` };
        continue;
      }
      const g = keyOf(list[i]);
      const w = keyOf(expected[i]);
      if (g.error || w.error) return { pass: false, reason: `${label}[${i}]: ${g.error ?? w.error}` };
      if (g !== w) return { pass: false, reason: `${label}[${i}]: expected ${expected[i]}, got ${list[i]}` };
    }
    return { pass: true };
  }
  const counts = new Map();
  for (const item of list) {
    const k = keyOf(item);
    if (k.error) return { pass: false, reason: `${label}: ${k.error}` };
    counts.set(k, (counts.get(k) ?? 0) + 1);
  }
  for (const item of expected) {
    const k = keyOf(item);
    if (k.error) return { pass: false, reason: `${label}: ${k.error}` };
    const have = counts.get(k) ?? 0;
    if (have === 0) return { pass: false, reason: `${label} is missing ${item}` };
    counts.set(k, have - 1);
  }
  for (const [k, count] of counts) if (count > 0) return { pass: false, reason: `${label} has unexpected item (${k})` };
  return { pass: true };
}

function integerTextOf(actual) {
  const text = resultText(actual, 'exact') ?? resultText(actual, 'value') ?? resultText(actual, 'decimal');
  if (text === undefined) throw new SyntaxError('result has no integer value');
  const r = parseNumberLiteral(text);
  if (r.d !== 1n) throw new SyntaxError(`value '${text}' is not an integer`);
  return r.n.toString();
}

function isEmptyActual(actual) {
  if (actual === null || actual === undefined) return true;
  if (typeof actual === 'string') return actual.trim() === '';
  if (Array.isArray(actual)) return actual.length === 0;
  if (isPlainObject(actual)) {
    for (const key of ['value', 'display', 'exact', 'decimal']) {
      if (actual[key] !== undefined) return isEmptyActual(actual[key]);
    }
    return Object.keys(actual).length === 0;
  }
  return false;
}

export function matchResult(actual, matcher, options = {}) {
  const failures = [];
  const fail = (message) => failures.push(message);
  const finish = () => ({ pass: failures.length === 0, failures, ...(failures.length ? { reason: failures[0] } : {}) });

  if (!isPlainObject(matcher)) {
    if (typeof matcher === 'number') {
      const ga = approxComplexOf(actual);
      if (!ga.ok || !closeScaled(ga.re, matcher, 1e-12)) fail(`expected ${matcher}, got ${JSON.stringify(actual)}`);
      return finish();
    }
    if (typeof matcher === 'boolean') {
      const got = isPlainObject(actual) && actual.value !== undefined ? actual.value : actual;
      if (got !== matcher) fail(`expected ${matcher}, got ${JSON.stringify(actual)}`);
      return finish();
    }
    if (typeof matcher === 'string') {
      const text = resultText(actual, 'value') ?? (typeof actual === 'string' ? actual : undefined);
      if (text === undefined) { fail(`expected '${matcher}', result has no text value`); return finish(); }
      try {
        if (literalKey(text) !== literalKey(matcher)) fail(`expected ${matcher}, got ${text}`);
      } catch {
        if (canonicalText(text) !== canonicalText(matcher)) fail(`expected ${matcher}, got ${text}`);
      }
      return finish();
    }
    fail('matcher must be an object or literal');
    return finish();
  }

  const tolerance = matcher.tolerance !== undefined ? matcher.tolerance : (options.tolerance ?? 1e-9);
  let matchedSomething = false;

  for (const key of Object.keys(matcher)) {
    if (MODIFIER_KEYS.has(key)) continue;
    matchedSomething = true;
    const spec = matcher[key];
    switch (key) {
      case 'exact': {
        const text = resultText(actual, 'exact');
        if (text === undefined) { fail(`expected exact value ${spec}, result has none`); break; }
        try {
          if (literalKey(text) !== literalKey(spec)) fail(`exact value: expected ${spec}, got ${text}`);
        } catch (err) {
          fail(`exact value '${text}' is not a numeric literal (${err.message})`);
        }
        break;
      }
      case 'decimal': {
        const text = resultText(actual, 'decimal');
        if (text === undefined) { fail(`expected decimal value ${spec}, result has none`); break; }
        try {
          if (literalKey(text) !== literalKey(spec)) fail(`decimal value: expected ${spec}, got ${text}`);
        } catch (err) {
          fail(`decimal value '${text}' is not a numeric literal (${err.message})`);
        }
        break;
      }
      case 'value': {
        const text = resultText(actual, 'value');
        if (text === undefined) { fail(`expected value '${spec}', result has none`); break; }
        if (canonicalText(text) !== canonicalText(spec)) fail(`value: expected '${spec}', got '${text}'`);
        break;
      }
      case 'string': {
        const text = resultText(actual, 'value') ?? (typeof actual === 'string' ? actual : undefined);
        if (text !== spec) fail(`string: expected '${spec}', got '${text}'`);
        break;
      }
      case 'approx': {
        if (typeof spec !== 'number' || !Number.isFinite(spec)) { fail('approx matcher needs a finite number'); break; }
        const got = approxComplexOf(actual);
        if (!got.ok) { fail(`approx: ${got.reason}`); break; }
        if (Math.abs(got.im) > tolerance * Math.max(1, Math.abs(spec))) {
          fail(`approx: expected real ${spec}, got ${got.re}+${got.im}i`);
        } else if (!closeScaled(got.re, spec, tolerance)) {
          fail(`approx: expected ${spec} ± ${tolerance}, got ${got.re}`);
        }
        break;
      }
      case 'approxComplex': {
        const want = approxFromText(spec);
        const got = approxComplexOf(actual);
        if (!want.ok) { fail(`approxComplex matcher is invalid: ${want.reason}`); break; }
        if (!got.ok) { fail(`approxComplex: ${got.reason}`); break; }
        if (!closeComplex(got, want, tolerance)) {
          fail(`approxComplex: expected ${want.re}+${want.im}i ± ${tolerance}, got ${got.re}+${got.im}i`);
        }
        break;
      }
      case 'solutions': {
        const res = matchSolutionsExact(actual, spec);
        if (!res.pass) fail(res.reason);
        break;
      }
      case 'solutionsApprox': {
        const res = matchSolutionsApprox(actual, spec, tolerance);
        if (!res.pass) fail(res.reason);
        break;
      }
      case 'expression':
      case 'expressionUpToConstant': {
        const text = resultText(actual, 'value') ?? resultText(actual, 'display') ?? (typeof actual === 'string' ? actual : undefined);
        if (text === undefined || !String(text).trim()) { fail(`${key}: result has no expression text`); break; }
        if (/\[object |\bundefined\b|\bNaN\b|\bnull\b/.test(String(text))) {
          fail(`${key}: result contains a placeholder (${text})`);
          break;
        }
        const res = equivalentExpressions(spec, text, {
          variable: matcher.variable,
          upToConstant: key === 'expressionUpToConstant',
          tolerance: Math.max(1e-9, matcher.tolerance ?? options.expressionTolerance ?? 1e-7),
        });
        if (!res.ok) fail(`${key}: ${res.reason}`);
        break;
      }
      case 'matrix': {
        const res = matchMatrix(actual, matcher);
        if (!res.pass) fail(res.reason);
        break;
      }
      case 'set':
      case 'list': {
        const res = matchLiteralList(actual, spec, key === 'list', key, { ...options, tolerance });
        if (!res.pass) fail(res.reason);
        break;
      }
      case 'fields': {
        if (!isPlainObject(actual)) { fail('fields: result is not an object'); break; }
        for (const [field, sub] of Object.entries(spec)) {
          if (!(field in actual)) { fail(`field '${field}' is missing`); continue; }
          const res = matchResult(actual[field], sub, { ...options, tolerance });
          if (!res.pass) for (const msg of res.failures) fail(`field '${field}': ${msg}`);
        }
        break;
      }
      case 'anyOf': {
        const reasons = [];
        let ok = false;
        for (const sub of spec) {
          const res = matchResult(actual, sub, { ...options, tolerance });
          if (res.pass) { ok = true; break; }
          reasons.push(res.failures[0] ?? 'no match');
        }
        if (!ok) fail(`no alternative matched (${reasons.join(' | ')})`);
        break;
      }
      case 'allOf': {
        for (const sub of spec) {
          const res = matchResult(actual, sub, { ...options, tolerance });
          if (!res.pass) for (const msg of res.failures) fail(msg);
        }
        break;
      }
      case 'not': {
        const res = matchResult(actual, spec, { ...options, tolerance });
        if (res.pass) fail(`negated matcher unexpectedly matched: ${JSON.stringify(spec)}`);
        break;
      }
      case 'equals': {
        if (!deepEqual(actual, spec)) fail(`expected ${JSON.stringify(spec)}, got ${JSON.stringify(actual)}`);
        break;
      }
      case 'empty': {
        if (isEmptyActual(actual) !== spec) fail(`expected empty=${spec}, got ${JSON.stringify(actual)}`);
        break;
      }
      case 'intDigits': {
        try {
          const digits = integerTextOf(actual).replace(/^-/, '').length;
          if (digits !== spec) fail(`intDigits: expected ${spec} digits, got ${digits}`);
        } catch (err) { fail(`intDigits: ${err.message}`); }
        break;
      }
      case 'intPrefix': {
        try {
          const text = integerTextOf(actual);
          if (!text.startsWith(String(spec))) fail(`intPrefix: expected prefix ${spec}, got ${text.slice(0, String(spec).length)}`);
        } catch (err) { fail(`intPrefix: ${err.message}`); }
        break;
      }
      case 'intSuffix': {
        try {
          const text = integerTextOf(actual);
          if (!text.endsWith(String(spec))) fail(`intSuffix: expected suffix ${spec}, got ${text.slice(-String(spec).length)}`);
        } catch (err) { fail(`intSuffix: ${err.message}`); }
        break;
      }
      case 'scientific': {
        const text = resultText(actual, matcher.aspect ?? 'value') ?? displayTextOf(actual) ?? '';
        if (isScientificText(text) !== spec) fail(`scientific: expected ${spec} for '${text}'`);
        break;
      }
      case 'engineering': {
        const text = resultText(actual, matcher.aspect ?? 'value') ?? displayTextOf(actual) ?? '';
        if (isEngineeringText(text) !== spec) fail(`engineering: expected ${spec} for '${text}'`);
        break;
      }
      case 'sigFigs': {
        const text = resultText(actual, matcher.aspect ?? 'value') ?? displayTextOf(actual) ?? '';
        const count = countSignificantDigits(text);
        if (count !== spec) fail(`sigFigs: expected ${spec} significant digits, got ${count} in '${text}'`);
        break;
      }
      case 'prefix': {
        const raw = resultText(actual, matcher.aspect ?? 'value') ?? displayTextOf(actual) ?? '';
        if (!canonicalText(raw).startsWith(canonicalText(spec))) fail(`prefix: '${raw}' does not start with '${spec}'`);
        break;
      }
      case 'suffix': {
        const raw = resultText(actual, matcher.aspect ?? 'value') ?? displayTextOf(actual) ?? '';
        if (!canonicalText(raw).endsWith(canonicalText(spec))) fail(`suffix: '${raw}' does not end with '${spec}'`);
        break;
      }
      case 'minLength': {
        const raw = resultText(actual, matcher.aspect ?? 'value') ?? displayTextOf(actual) ?? '';
        if (raw.length < spec) fail(`minLength: '${raw.slice(0, 24)}...' has ${raw.length} characters, expected at least ${spec}`);
        break;
      }
      case 'regex': {
        const raw = resultText(actual, matcher.aspect ?? 'value') ?? displayTextOf(actual) ?? '';
        if (!(new RegExp(spec)).test(raw)) fail(`regex: '${raw}' does not match /${spec}/`);
        break;
      }
      default:
        fail(`unknown matcher key '${key}'`);
    }
  }
  if (!matchedSomething) fail('matcher has no conditions');
  return finish();
}

export function collectText(value) {
  if (value === null || value === undefined) return '';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'bigint') return String(value);
  if (typeof value === 'boolean') return '';
  if (Array.isArray(value)) return value.map(collectText).filter(Boolean).join('\n');
  if (isPlainObject(value)) return Object.values(value).map(collectText).filter(Boolean).join('\n');
  return '';
}

function stepPlainText(step) {
  if (typeof step === 'string') return step;
  if (typeof step === 'number' || typeof step === 'bigint') return String(step);
  if (isPlainObject(step)) {
    const parts = [];
    for (const [key, value] of Object.entries(step)) {
      if (/^(?:latex|tex|mathml|katex)$/i.test(key)) continue;
      const text = collectText(value);
      if (text) parts.push(text);
    }
    return parts.join(' ');
  }
  return '';
}

export function matchSteps(response, spec = {}) {
  const failures = [];
  const fail = (msg) => failures.push(msg);
  const steps = response?.steps ?? response?.result?.steps;
  const required = spec.required !== false;
  if (steps === undefined || steps === null) {
    if (required) fail('steps are missing');
    return { pass: failures.length === 0, failures };
  }
  if (!Array.isArray(steps)) {
    fail('steps must be an array');
    return { pass: false, failures };
  }
  const minCount = spec.minCount ?? (required ? 1 : 0);
  if (steps.length < minCount) fail(`expected at least ${minCount} step(s), got ${steps.length}`);
  for (let i = 0; i < steps.length; i += 1) {
    const text = stepPlainText(steps[i]);
    if (!text.trim()) fail(`step ${i + 1} has no readable text`);
    if (spec.noRawLatex && /\\[A-Za-z]+/.test(text)) {
      fail(`step ${i + 1} contains raw LaTeX in plain text: ${text.slice(0, 80)}`);
    }
  }
  if (spec.contains) {
    const joined = steps.map(stepPlainText).join('\n');
    for (const needle of spec.contains) {
      if (!joined.includes(needle)) fail(`steps do not mention '${needle}'`);
    }
  }
  return { pass: failures.length === 0, failures };
}

export function matchError(response, spec = {}) {
  const failures = [];
  const fail = (msg) => failures.push(msg);
  if (!isPlainObject(response) || response.ok !== false) {
    return { pass: false, failures: ['expected an error response with ok:false'] };
  }
  const err = response.error;
  if (!isPlainObject(err)) return { pass: false, failures: ['response.error must be an object'] };
  if (typeof err.code !== 'string' || !err.code.trim()) fail('error.code must be a non-empty string');
  if (spec.allowEmptyMessage !== true && (typeof err.message !== 'string' || !err.message.trim())) {
    fail('error.message must be a non-empty string');
  }
  if (spec.code !== undefined) {
    const codes = Array.isArray(spec.code) ? spec.code : [spec.code];
    if (!codes.includes(err.code)) fail(`error code: expected ${codes.join(' or ')}, got ${err.code}`);
  }
  if (spec.position !== undefined) {
    if (err.position !== spec.position) fail(`error position: expected ${spec.position}, got ${err.position}`);
  }
  if (spec.messageIncludes) {
    const message = typeof err.message === 'string' ? err.message : '';
    for (const needle of spec.messageIncludes) {
      if (!message.includes(needle)) fail(`error message does not include '${needle}'`);
    }
  }
  if (spec.messagePattern) {
    const message = typeof err.message === 'string' ? err.message : '';
    if (!(new RegExp(spec.messagePattern)).test(message)) fail(`error message does not match /${spec.messagePattern}/`);
  }
  return { pass: failures.length === 0, failures };
}

export function matchExpectation(response, expect, options = {}) {
  const failures = [];
  const fail = (msg) => failures.push(msg);
  if (expect.result !== undefined) {
    const res = matchResult(response.result, expect.result, options);
    if (!res.pass) for (const msg of res.failures) fail(msg);
  }
  if (expect.steps !== undefined) {
    const res = matchSteps(response, expect.steps);
    if (!res.pass) for (const msg of res.failures) fail(msg);
  }
  if (expect.notContainsResult !== undefined) {
    const resultTextOnly = collectText(response.result);
    for (const needle of expect.notContainsResult) {
      if (resultTextOnly.includes(needle)) fail(`result must not contain '${needle}'`);
    }
  }
  if (expect.contains !== undefined || expect.notContains !== undefined) {
    const haystack = [
      collectText(response.result),
      collectText(response.steps ?? response.result?.steps),
    ].join('\n');
    if (expect.contains) {
      for (const needle of expect.contains) {
        if (!haystack.includes(needle)) fail(`result does not contain '${needle}'`);
      }
    }
    if (expect.notContains) {
      for (const needle of expect.notContains) {
        if (haystack.includes(needle)) fail(`result must not contain '${needle}'`);
      }
    }
  }
  return { pass: failures.length === 0, failures };
}
