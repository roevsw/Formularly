// Structural validation for fixtures, properties, benchmarks and manifests.
// Validation is strict so a typo in an expectation cannot silently pass.

import { isPlainObject, MATCHER_KEYS, ERROR_CODES } from './compare.js';
import { tryParseComplexLiteral, tryParseNumberLiteral } from './rat.js';
import { parseExpression } from './expr.js';

export const OPS = [
  'evaluate', 'solve', 'differentiate', 'integrate', 'limit', 'sum', 'product',
  'series', 'simplify', 'expand', 'factor', 'partialFractions', 'substitute',
  'matrix', 'stat', 'distribution', 'convertBase', 'bitwise', 'session',
];

export const PROPERTY_KINDS = [
  'rational_add_commutes', 'rational_field_laws', 'decimal_sum_exact',
  'trig_pythagorean', 'log_exp_roundtrip', 'base_roundtrip', 'complex_norm',
  'matrix_inverse_identity', 'statistics_shift', 'regression_line_exact',
  'quadratic_roots', 'integral_power', 'derivative_polynomial',
  'distribution_inverse_roundtrip', 'number_theory_gcd_lcm',
  'combinatorics_symmetry', 'decimal_precision_bound',
];

const STRING_INPUT_OPS = new Set([
  'evaluate', 'differentiate', 'integrate', 'limit', 'sum', 'product', 'series',
  'simplify', 'expand', 'factor', 'partialFractions', 'substitute',
]);

const ID_RE = /^[a-z][a-z0-9-]*(\.[a-z0-9-]+)+$/;
const ERROR_CODE_SET = new Set(ERROR_CODES);
const ASPECTS = new Set(['exact', 'decimal', 'value', 'display', 'latex']);

function isValidRegex(pattern) {
  try {
    new RegExp(pattern);
    return true;
  } catch {
    return false;
  }
}

function checkLiteral(errors, value, path, { allowNumber = true } = {}) {
  if (typeof value === 'string') {
    if (!tryParseComplexLiteral(value).ok) errors.push(`${path}: '${value}' is not a number or complex literal`);
    return;
  }
  if (allowNumber && typeof value === 'number' && Number.isFinite(value)) return;
  errors.push(`${path}: expected a numeric literal string${allowNumber ? ' or finite number' : ''}`);
}

export function validateMatcher(matcher, path = 'matcher') {
  const errors = [];
  if (!isPlainObject(matcher)) {
    errors.push(`${path}: matcher must be an object`);
    return errors;
  }
  const keys = Object.keys(matcher);
  if (keys.length === 0) errors.push(`${path}: matcher is empty`);
  let primary = 0;
  for (const key of keys) {
    const spec = matcher[key];
    const where = `${path}.${key}`;
    if (!MATCHER_KEYS.has(key)) {
      errors.push(`${where}: unknown matcher key`);
      continue;
    }
    if (!['tolerance', 'variable', 'aspect'].includes(key)) primary += 1;
    switch (key) {
      case 'exact':
      case 'decimal':
        checkLiteral(errors, spec, where, { allowNumber: true });
        break;
      case 'value':
      case 'string':
        if (typeof spec !== 'string' && !(key === 'value' && typeof spec === 'number')) {
          errors.push(`${where}: expected a string`);
        }
        break;
      case 'approx':
        if (typeof spec !== 'number' || !Number.isFinite(spec)) errors.push(`${where}: expected a finite number`);
        break;
      case 'approxComplex':
        if (!isPlainObject(spec) || spec.re === undefined || spec.im === undefined) {
          errors.push(`${where}: expected {re, im}`);
        } else {
          checkLiteral(errors, spec.re, `${where}.re`, { allowNumber: true });
          checkLiteral(errors, spec.im, `${where}.im`, { allowNumber: true });
        }
        break;
      case 'solutions':
      case 'solutionsApprox':
        if (Array.isArray(spec)) {
          if (spec.length === 0) errors.push(`${where}: solution list is empty`);
          for (let i = 0; i < spec.length; i += 1) {
            if (!isPlainObject(spec[i])) errors.push(`${where}[${i}]: expected an assignment object`);
          }
        } else if (isPlainObject(spec)) {
          if (Object.keys(spec).length === 0) errors.push(`${where}: solution map is empty`);
          const keys2 = Object.keys(spec);
          for (const k of keys2) {
            const raw = spec[k];
            if (Array.isArray(raw)) {
              if (raw.length === 0) errors.push(`${where}.${k}: empty solution list`);
            } else if (raw === undefined || raw === null) {
              errors.push(`${where}.${k}: missing solution value`);
            }
          }
          if (keys2.length > 1 && keys2.some((k) => Array.isArray(spec[k]) && spec[k].length !== 1)) {
            errors.push(`${where}: systems with multiple variables must use a list of assignment objects`);
          }
        } else {
          errors.push(`${where}: expected a solution map or list of assignments`);
        }
        break;
      case 'expression':
      case 'expressionUpToConstant':
        if (typeof spec !== 'string' || !spec.trim()) errors.push(`${where}: expected a non-empty expression`);
        else {
          try {
            parseExpression(spec);
          } catch (err) {
            errors.push(`${where}: expected expression does not parse: ${err.message}`);
          }
        }
        break;
      case 'matrix': {
        if (!Array.isArray(spec) || spec.length === 0) {
          errors.push(`${where}: expected a non-empty matrix`);
          break;
        }
        const width = Array.isArray(spec[0]) ? spec[0].length : -1;
        if (width <= 0) errors.push(`${where}: first row is empty or not an array`);
        for (let r = 0; r < spec.length; r += 1) {
          if (!Array.isArray(spec[r]) || spec[r].length !== width) {
            errors.push(`${where}[${r}]: rows must all have the same non-zero length`);
            continue;
          }
          for (let c = 0; c < spec[r].length; c += 1) {
            checkLiteral(errors, spec[r][c], `${where}[${r}][${c}]`, { allowNumber: true });
          }
        }
        break;
      }
      case 'set':
      case 'list':
        if (!Array.isArray(spec)) errors.push(`${where}: expected an array`);
        else {
          for (let i = 0; i < spec.length; i += 1) {
            if (key === 'list' && isPlainObject(spec[i])) errors.push(...validateMatcher(spec[i], `${where}[${i}]`));
            else checkLiteral(errors, spec[i], `${where}[${i}]`, { allowNumber: true });
          }
        }
        break;
      case 'fields':
        if (!isPlainObject(spec) || Object.keys(spec).length === 0) {
          errors.push(`${where}: expected a non-empty object of field matchers`);
        } else {
          for (const [field, sub] of Object.entries(spec)) {
            errors.push(...validateMatcher(sub, `${where}.${field}`));
          }
        }
        break;
      case 'anyOf':
      case 'allOf':
        if (!Array.isArray(spec) || spec.length === 0) errors.push(`${where}: expected a non-empty array of matchers`);
        else spec.forEach((sub, i) => errors.push(...validateMatcher(sub, `${where}[${i}]`)));
        break;
      case 'not':
        errors.push(...validateMatcher(spec, `${where}`));
        break;
      case 'equals':
        break;
      case 'empty':
        if (typeof spec !== 'boolean') errors.push(`${where}: expected a boolean`);
        break;
      case 'intDigits':
      case 'sigFigs':
        if (!Number.isInteger(spec) || spec <= 0) errors.push(`${where}: expected a positive integer`);
        break;
      case 'intPrefix':
      case 'intSuffix':
        if (typeof spec !== 'string' || !/^-?\d+$/.test(spec)) errors.push(`${where}: expected a digit string`);
        break;
      case 'scientific':
      case 'engineering':
        if (typeof spec !== 'boolean') errors.push(`${where}: expected a boolean`);
        break;
      case 'prefix':
      case 'suffix':
        if (typeof spec !== 'string') errors.push(`${where}: expected a string`);
        break;
      case 'minLength':
        if (!Number.isInteger(spec) || spec < 0) errors.push(`${where}: expected a non-negative integer`);
        break;
      case 'regex':
        if (typeof spec !== 'string' || !isValidRegex(spec)) errors.push(`${where}: invalid regular expression`);
        break;
      case 'tolerance':
        if (typeof spec !== 'number' || !Number.isFinite(spec) || spec < 0) errors.push(`${where}: expected a non-negative number`);
        break;
      case 'variable':
        if (typeof spec !== 'string' || !/^[A-Za-z_]\w*$/.test(spec)) errors.push(`${where}: expected a variable name`);
        break;
      case 'aspect':
        if (!ASPECTS.has(spec)) errors.push(`${where}: expected one of ${[...ASPECTS].join(', ')}`);
        break;
      default:
        break;
    }
  }
  if (primary === 0 && keys.length > 0) errors.push(`${path}: matcher has only modifiers`);
  return errors;
}

export function validateStepsSpec(spec, path = 'steps') {
  const errors = [];
  if (!isPlainObject(spec)) return [`${path}: expected an object`];
  const allowed = new Set(['required', 'minCount', 'noRawLatex', 'contains']);
  for (const key of Object.keys(spec)) if (!allowed.has(key)) errors.push(`${path}.${key}: unknown key`);
  if (spec.required !== undefined && typeof spec.required !== 'boolean') errors.push(`${path}.required: expected a boolean`);
  if (spec.minCount !== undefined && (!Number.isInteger(spec.minCount) || spec.minCount < 0)) errors.push(`${path}.minCount: expected a non-negative integer`);
  if (spec.noRawLatex !== undefined && typeof spec.noRawLatex !== 'boolean') errors.push(`${path}.noRawLatex: expected a boolean`);
  if (spec.contains !== undefined) {
    if (!Array.isArray(spec.contains) || spec.contains.some((s) => typeof s !== 'string' || !s)) errors.push(`${path}.contains: expected an array of non-empty strings`);
  }
  return errors;
}

export function validateExpect(expect, path = 'expect') {
  const errors = [];
  if (!isPlainObject(expect)) return [`${path}: expected an object`];
  const allowed = new Set(['result', 'steps', 'contains', 'notContains', 'notContainsResult']);
  for (const key of Object.keys(expect)) if (!allowed.has(key)) errors.push(`${path}.${key}: unknown expectation key`);
  if (Object.keys(expect).length === 0) errors.push(`${path}: empty expectation`);
  if (expect.result !== undefined) errors.push(...validateMatcher(expect.result, `${path}.result`));
  if (expect.steps !== undefined) errors.push(...validateStepsSpec(expect.steps, `${path}.steps`));
  for (const key of ['contains', 'notContains', 'notContainsResult']) {
    if (expect[key] !== undefined && (!Array.isArray(expect[key]) || expect[key].some((s) => typeof s !== 'string' || !s))) {
      errors.push(`${path}.${key}: expected an array of non-empty strings`);
    }
  }
  return errors;
}

export function validateErrorExpect(spec, path = 'expectError') {
  const errors = [];
  if (!isPlainObject(spec)) return [`${path}: expected an object`];
  const allowed = new Set(['code', 'position', 'messageIncludes', 'messagePattern', 'allowEmptyMessage']);
  for (const key of Object.keys(spec)) if (!allowed.has(key)) errors.push(`${path}.${key}: unknown key`);
  if (spec.code !== undefined) {
    const codes = Array.isArray(spec.code) ? spec.code : [spec.code];
    if (codes.length === 0) errors.push(`${path}.code: empty code list`);
    for (const code of codes) {
      if (typeof code !== 'string' || !ERROR_CODE_SET.has(code)) errors.push(`${path}.code: unknown error code '${code}'`);
    }
  }
  if (spec.position !== undefined && (!Number.isInteger(spec.position) || spec.position < 0)) errors.push(`${path}.position: expected a non-negative integer`);
  if (spec.messageIncludes !== undefined && (!Array.isArray(spec.messageIncludes) || spec.messageIncludes.some((s) => typeof s !== 'string' || !s))) {
    errors.push(`${path}.messageIncludes: expected an array of non-empty strings`);
  }
  if (spec.messagePattern !== undefined && (typeof spec.messagePattern !== 'string' || !isValidRegex(spec.messagePattern))) {
    errors.push(`${path}.messagePattern: invalid regular expression`);
  }
  if (spec.allowEmptyMessage !== undefined && typeof spec.allowEmptyMessage !== 'boolean') errors.push(`${path}.allowEmptyMessage: expected a boolean`);
  return errors;
}

export function validateCase(testCase, path = 'case') {
  const errors = [];
  if (!isPlainObject(testCase)) return [`${path}: expected an object`];
  const where = testCase.id ? `${path} (${testCase.id})` : path;
  const allowed = new Set(['id', 'description', 'op', 'input', 'options', 'expect', 'expectError', 'tags', 'acceptance', 'group', 'notes', 'slow']);
  for (const key of Object.keys(testCase)) if (!allowed.has(key)) errors.push(`${where}: unknown case key '${key}'`);
  if (typeof testCase.id !== 'string' || !ID_RE.test(testCase.id)) errors.push(`${where}: invalid id '${testCase.id}'`);
  if (typeof testCase.description !== 'string' || !testCase.description.trim()) errors.push(`${where}: description must be a non-empty string`);
  if (typeof testCase.op !== 'string' || !OPS.includes(testCase.op)) errors.push(`${where}: unknown op '${testCase.op}'`);
  if (testCase.options !== undefined && !isPlainObject(testCase.options)) errors.push(`${where}: options must be an object`);
  if (!Object.prototype.hasOwnProperty.call(testCase, 'input')) errors.push(`${where}: input is required (use null when unused)`);
  if (STRING_INPUT_OPS.has(testCase.op)) {
    if (typeof testCase.input !== 'string' || !testCase.input.trim()) errors.push(`${where}: ${testCase.op} requires a non-empty string input`);
  } else if (testCase.op === 'solve') {
    const inputOk = (typeof testCase.input === 'string' && testCase.input.trim()) ||
      (Array.isArray(testCase.input) && testCase.input.length > 0 && testCase.input.every((s) => typeof s === 'string' && s.trim()));
    if (!inputOk) errors.push(`${where}: solve requires a string or non-empty array of strings`);
  } else if (testCase.op === 'session') {
    const stmts = testCase.options && testCase.options.statements;
    if (!Array.isArray(stmts) || stmts.length === 0 || stmts.some((s) => typeof s !== 'string' || !s.trim())) {
      errors.push(`${where}: session requires options.statements as a non-empty array of strings`);
    }
  }
  const hasExpect = testCase.expect !== undefined;
  const hasError = testCase.expectError !== undefined;
  if (hasExpect === hasError) errors.push(`${where}: exactly one of expect or expectError is required`);
  if (hasExpect) errors.push(...validateExpect(testCase.expect, `${where}.expect`));
  if (hasError) errors.push(...validateErrorExpect(testCase.expectError, `${where}.expectError`));
  if (testCase.tags !== undefined && (!Array.isArray(testCase.tags) || testCase.tags.some((t) => typeof t !== 'string' || !t))) {
    errors.push(`${where}: tags must be an array of non-empty strings`);
  }
  if (testCase.acceptance !== undefined && (typeof testCase.acceptance !== 'string' || !/^math-\d{2}$/.test(testCase.acceptance))) {
    errors.push(`${where}: acceptance must look like 'math-01'`);
  }
  return errors;
}

export function validatePropertySpec(spec, path = 'property') {
  const errors = [];
  if (!isPlainObject(spec)) return [`${path}: expected an object`];
  const where = spec.id ? `${path} (${spec.id})` : path;
  const allowed = new Set(['id', 'kind', 'description', 'iterations', 'seed', 'options']);
  for (const key of Object.keys(spec)) if (!allowed.has(key)) errors.push(`${where}: unknown key '${key}'`);
  if (typeof spec.id !== 'string' || !ID_RE.test(spec.id)) errors.push(`${where}: invalid id`);
  if (typeof spec.kind !== 'string' || !PROPERTY_KINDS.includes(spec.kind)) errors.push(`${where}: unknown kind '${spec.kind}'`);
  if (typeof spec.description !== 'string' || !spec.description.trim()) errors.push(`${where}: description must be a non-empty string`);
  if (!Number.isInteger(spec.iterations) || spec.iterations < 1 || spec.iterations > 500) errors.push(`${where}: iterations must be an integer in 1..500`);
  if (!Number.isInteger(spec.seed) || spec.seed < 0) errors.push(`${where}: seed must be a non-negative integer`);
  if (spec.options !== undefined && !isPlainObject(spec.options)) errors.push(`${where}: options must be an object`);
  return errors;
}

export function validateBenchmarkSpec(spec, path = 'benchmark') {
  const errors = [];
  if (!isPlainObject(spec)) return [`${path}: expected an object`];
  const where = spec.id ? `${path} (${spec.id})` : path;
  const allowed = new Set(['id', 'description', 'op', 'input', 'options', 'runs', 'warmup', 'budgetMs', 'verify']);
  for (const key of Object.keys(spec)) if (!allowed.has(key)) errors.push(`${where}: unknown key '${key}'`);
  if (typeof spec.id !== 'string' || !ID_RE.test(spec.id)) errors.push(`${where}: invalid id`);
  if (typeof spec.description !== 'string' || !spec.description.trim()) errors.push(`${where}: description must be a non-empty string`);
  if (typeof spec.op !== 'string' || !OPS.includes(spec.op)) errors.push(`${where}: unknown op '${spec.op}'`);
  if (!Object.prototype.hasOwnProperty.call(spec, 'input')) errors.push(`${where}: input is required (use null when unused)`);
  if (spec.options !== undefined && !isPlainObject(spec.options)) errors.push(`${where}: options must be an object`);
  if (spec.runs !== undefined && (!Number.isInteger(spec.runs) || spec.runs < 1 || spec.runs > 20)) errors.push(`${where}: runs must be an integer in 1..20`);
  if (spec.warmup !== undefined && (!Number.isInteger(spec.warmup) || spec.warmup < 0 || spec.warmup > 5)) errors.push(`${where}: warmup must be an integer in 0..5`);
  if (typeof spec.budgetMs !== 'number' || !Number.isFinite(spec.budgetMs) || spec.budgetMs <= 0) errors.push(`${where}: budgetMs must be a positive number`);
  if (spec.verify === undefined) errors.push(`${where}: verify expectation is required`);
  else errors.push(...validateExpect(spec.verify, `${where}.verify`));
  return errors;
}

export function validateManifest(manifest, path = 'manifest') {
  const errors = [];
  if (!isPlainObject(manifest)) return [`${path}: expected an object`];
  if (typeof manifest.name !== 'string' || !manifest.name.trim()) errors.push(`${path}.name: required string`);
  if (typeof manifest.version !== 'string' || !/^\d+\.\d+\.\d+$/.test(manifest.version)) errors.push(`${path}.version: expected x.y.z`);
  if (!Array.isArray(manifest.files) || manifest.files.length === 0 || manifest.files.some((f) => typeof f !== 'string' || !f.endsWith('.json'))) {
    errors.push(`${path}.files: expected a non-empty array of .json file names`);
  }
  for (const key of ['properties', 'benchmarks', 'parity']) {
    if (manifest[key] !== undefined && typeof manifest[key] !== 'string') errors.push(`${path}.${key}: expected a file name`);
  }
  if (manifest.defaults !== undefined) {
    if (!isPlainObject(manifest.defaults)) errors.push(`${path}.defaults: expected an object`);
    else if (manifest.defaults.options !== undefined && !isPlainObject(manifest.defaults.options)) errors.push(`${path}.defaults.options: expected an object`);
  }
  if (manifest.requireAcceptanceChecks === true) {
    if (!Array.isArray(manifest.acceptanceChecks) || manifest.acceptanceChecks.length !== 14) {
      errors.push(`${path}.acceptanceChecks: expected 14 acceptance entries`);
    } else {
      const ids = new Set();
      for (const entry of manifest.acceptanceChecks) {
        if (!isPlainObject(entry)) { errors.push(`${path}.acceptanceChecks: entries must be objects`); continue; }
        if (typeof entry.id !== 'string' || !/^math-\d{2}$/.test(entry.id)) errors.push(`${path}.acceptanceChecks: invalid id '${entry.id}'`);
        if (ids.has(entry.id)) errors.push(`${path}.acceptanceChecks: duplicate id '${entry.id}'`);
        ids.add(entry.id);
        if (typeof entry.fixture !== 'string') errors.push(`${path}.acceptanceChecks.${entry.id}: fixture id required`);
        if (typeof entry.title !== 'string' || !entry.title.trim()) errors.push(`${path}.acceptanceChecks.${entry.id}: title required`);
      }
      for (let i = 1; i <= 14; i += 1) {
        const id = `math-${String(i).padStart(2, '0')}`;
        if (!ids.has(id)) errors.push(`${path}.acceptanceChecks: missing acceptance id ${id}`);
      }
    }
  } else if (manifest.acceptanceChecks !== undefined && !Array.isArray(manifest.acceptanceChecks)) {
    errors.push(`${path}.acceptanceChecks: expected an array`);
  }
  return errors;
}

export function validateSuiteData(suite) {
  const errors = [];
  const manifest = suite?.manifest;
  errors.push(...validateManifest(manifest, 'manifest'));
  if (!isPlainObject(manifest)) return errors;
  const seenIds = new Map();
  const registerId = (id, where) => {
    if (typeof id !== 'string') return;
    if (seenIds.has(id)) errors.push(`${where}: duplicate id '${id}' (already used by ${seenIds.get(id)})`);
    else seenIds.set(id, where);
  };
  const files = isPlainObject(suite.files) ? suite.files : {};
  for (const file of manifest.files ?? []) {
    const cases = files[file];
    if (!Array.isArray(cases)) {
      errors.push(`fixtures/${file}: missing or not a JSON array`);
      continue;
    }
    cases.forEach((testCase, index) => {
      const where = `fixtures/${file}[${index}]`;
      errors.push(...validateCase(testCase, where));
      if (isPlainObject(testCase)) registerId(testCase.id, where);
    });
  }
  const props = Array.isArray(suite.properties) ? suite.properties : [];
  props.forEach((spec, index) => {
    const where = `properties[${index}]`;
    errors.push(...validatePropertySpec(spec, where));
    if (isPlainObject(spec)) registerId(spec.id, where);
  });
  const benchmarks = Array.isArray(suite.benchmarks) ? suite.benchmarks : [];
  benchmarks.forEach((spec, index) => {
    const where = `benchmarks[${index}]`;
    errors.push(...validateBenchmarkSpec(spec, where));
    if (isPlainObject(spec)) registerId(spec.id, where);
  });
  if (manifest.requireAcceptanceChecks === true && Array.isArray(manifest.acceptanceChecks)) {
    const caseById = new Map();
    for (const file of manifest.files ?? []) {
      for (const testCase of files[file] ?? []) {
        if (isPlainObject(testCase) && typeof testCase.id === 'string') caseById.set(testCase.id, testCase);
      }
    }
    const referenced = new Set();
    for (const entry of manifest.acceptanceChecks) {
      if (!isPlainObject(entry)) continue;
      const fixture = caseById.get(entry.fixture);
      if (!fixture) errors.push(`manifest.acceptanceChecks.${entry.id}: fixture '${entry.fixture}' not found`);
      else if (fixture.acceptance !== entry.id) errors.push(`manifest.acceptanceChecks.${entry.id}: fixture '${entry.fixture}' has acceptance '${fixture.acceptance}'`);
      referenced.add(entry.fixture);
    }
    for (const testCase of caseById.values()) {
      if (testCase.acceptance !== undefined && !referenced.has(testCase.id)) {
        errors.push(`fixture '${testCase.id}' declares acceptance ${testCase.acceptance} but is not listed in manifest.acceptanceChecks`);
      }
    }
  }
  return errors;
}
