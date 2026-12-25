import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  loadSuite, validateCase, validateSuiteData, validateManifest, validateMatcher,
  validatePropertySpec, validateBenchmarkSpec, DEFAULT_SUITE_DIR,
} from '../index.js';

const suite = loadSuite();

const validCase = () => ({
  id: 'sample.case.one',
  description: 'A sample case.',
  op: 'evaluate',
  input: '1+1',
  expect: { result: { exact: '2' } },
});

test('the shipped fixture suite loads and validates', () => {
  assert.deepEqual(suite.validationErrors, []);
  assert.equal(suite.manifest.name, 'formularly-calculator-acceptance');
  assert.equal(suite.manifest.version, '1.0.0');
  assert.equal(suite.cases.length, 407);
  assert.equal(suite.properties.length, 17);
  assert.equal(suite.benchmarks.length, 9);
  assert.equal(suite.manifest.acceptanceChecks.length, 14);
  assert.equal(suite.manifest.requireAcceptanceChecks, true);
});

test('every fixture id is unique, well formed and grouped by file', () => {
  const ids = new Set();
  for (const testCase of suite.cases) {
    assert.match(testCase.id, /^[a-z][a-z0-9-]*(\.[a-z0-9-]+)+$/);
    assert.ok(!ids.has(testCase.id), `duplicate id ${testCase.id}`);
    ids.add(testCase.id);
    assert.ok(testCase.file.endsWith('.json'));
    assert.ok(testCase.description.trim().length > 0);
    assert.ok(testCase.group);
  }
  for (const spec of suite.properties) assert.ok(!ids.has(spec.id), spec.id);
  for (const spec of suite.benchmarks) assert.ok(!ids.has(spec.id), spec.id);
});

test('all fourteen core acceptance checks are mapped to existing fixtures', () => {
  const byId = new Map(suite.cases.map((c) => [c.id, c]));
  const seen = new Set();
  for (const entry of suite.manifest.acceptanceChecks) {
    assert.match(entry.id, /^math-\d{2}$/);
    assert.ok(!seen.has(entry.id), `duplicate acceptance id ${entry.id}`);
    seen.add(entry.id);
    const fixture = byId.get(entry.fixture);
    assert.ok(fixture, `missing fixture ${entry.fixture}`);
    assert.equal(fixture.acceptance, entry.id);
    assert.ok(fixture.tags.includes('acceptance'));
  }
  for (let i = 1; i <= 14; i += 1) assert.ok(seen.has(`math-${String(i).padStart(2, '0')}`));
});

test('fixture groups cover every mathematics area', () => {
  const groups = new Set(suite.cases.map((c) => c.group));
  for (const expected of [
    'arithmetic', 'functions', 'complex', 'bases', 'statistics', 'distributions',
    'matrices', 'calculus', 'solving', 'cas', 'session', 'input-formats', 'roundtrip', 'errors',
  ]) assert.ok(groups.has(expected), expected);
  assert.ok(suite.cases.filter((c) => c.expectError).length >= 20);
  assert.ok(suite.cases.filter((c) => c.group === 'errors').length >= 25);
});

test('the parity fixture contains the shared cross-language tables', () => {
  const parity = suite.parity;
  assert.ok(Array.isArray(parity.literals) && parity.literals.length >= 6);
  assert.ok(Array.isArray(parity.complexLiterals) && parity.complexLiterals.length >= 6);
  assert.ok(Array.isArray(parity.canonicalText) && parity.canonicalText.length >= 3);
  assert.ok(Array.isArray(parity.expressions) && parity.expressions.length >= 10);
  assert.ok(Array.isArray(parity.equivalenceVerdicts) && parity.equivalenceVerdicts.length >= 5);
  assert.ok(Array.isArray(parity.matcherVerdicts) && parity.matcherVerdicts.length >= 15);
  assert.equal(parity.prng.values.length, 8);
  assert.ok(parity.prng.values.every((v) => Number.isInteger(v) && v >= 0 && v <= 0xffffffff));
});

test('valid cases and matchers pass validation', () => {
  assert.deepEqual(validateCase(validCase()), []);
  assert.deepEqual(validateMatcher({ exact: '1/2', decimal: '0.5' }), []);
  assert.deepEqual(validateMatcher({ anyOf: [{ approx: 1, tolerance: 1e-9 }, { expression: 'x+1' }] }), []);
  assert.deepEqual(validateMatcher({ solutions: { x: ['2', '3'] } }), []);
  assert.deepEqual(validateMatcher({ solutionsApprox: [{ x: 2, y: 1 }], tolerance: 1e-6 }), []);
  assert.deepEqual(validateMatcher({ matrix: [['1', '0'], ['0', '1']], tolerance: 1e-9 }), []);
  assert.deepEqual(validateMatcher({ list: ['1', { exact: '2' }] }), []);
  assert.deepEqual(validatePropertySpec(suite.properties[0]), []);
  assert.deepEqual(validateBenchmarkSpec(suite.benchmarks[0]), []);
  assert.deepEqual(validateManifest(suite.manifest), []);
});

test('case validation rejects malformed fixtures', () => {
  const checks = [
    (c) => { c.op = 'teleport'; },
    (c) => { c.id = 'Bad Id'; },
    (c) => { c.description = ''; },
    (c) => { delete c.input; },
    (c) => { c.options = []; },
    (c) => { c.expect = {}; },
    (c) => { c.expect = { result: { unknownKey: 1 } }; },
    (c) => { c.expect = { result: { exact: 'not a number' } }; },
    (c) => { c.expect = { result: { exact: '1/2', tolerance: -1 } }; },
    (c) => { c.expect = { result: { matrix: [[1, 2], [3]] } }; },
    (c) => { c.expect = { result: { expression: 'x+*' } }; },
    (c) => { c.expect = { result: { anyOf: [] } }; },
    (c) => { c.expect = { result: { regex: '[' } }; },
    (c) => { c.expect = { steps: { minCount: -1 } }; },
    (c) => { c.expectError = { code: 'not_a_code' }; },
    (c) => { c.expectError = { position: -1 }; },
    (c) => { c.expectError = { messagePattern: '(' }; },
    (c) => { c.expect = { result: { exact: '2' } }; c.expectError = { code: 'syntax_error' }; },
    (c) => { delete c.expect; },
    (c) => { c.acceptance = 'math-99x'; },
    (c) => { c.tags = 'acceptanceChecks'; },
  ];
  for (const mutate of checks) {
    const c = validCase();
    mutate(c);
    assert.ok(validateCase(c).length > 0, JSON.stringify(c));
  }
});

test('matcher validation catches typos in nested matchers', () => {
  assert.ok(validateMatcher({ fields: { slope: { apx: 1 } } }).length > 0);
  assert.ok(validateMatcher({ not: { exact: '1', bogus: true } }).length > 0);
  assert.ok(validateMatcher({ list: [{ noSuchKey: 1 }] }).length > 0);
  assert.ok(validateMatcher({ approx: '1' }).length > 0);
  assert.ok(validateMatcher({ tolerance: 1e-9 }).length > 0);
  assert.ok(validateMatcher({ sigFigs: 0 }).length > 0);
  assert.ok(validateMatcher({ scientific: 'yes' }).length > 0);
  assert.ok(validateMatcher({ aspect: 'nope' }).length > 0);
});

test('property and benchmark validation reject bad parameters', () => {
  const baseProp = { id: 'properties.sample.one', kind: 'integral_power', description: 'x', iterations: 3, seed: 1 };
  assert.deepEqual(validatePropertySpec(baseProp), []);
  assert.ok(validatePropertySpec({ ...baseProp, kind: 'no_such_kind' }).length > 0);
  assert.ok(validatePropertySpec({ ...baseProp, iterations: 0 }).length > 0);
  assert.ok(validatePropertySpec({ ...baseProp, iterations: 501 }).length > 0);
  assert.ok(validatePropertySpec({ ...baseProp, seed: -1 }).length > 0);
  const baseBench = { id: 'bench.sample.one', description: 'x', op: 'evaluate', input: '1+1', budgetMs: 10, verify: { result: { exact: '2' } } };
  assert.deepEqual(validateBenchmarkSpec(baseBench), []);
  assert.ok(validateBenchmarkSpec({ ...baseBench, budgetMs: 0 }).length > 0);
  assert.ok(validateBenchmarkSpec({ ...baseBench, runs: 0 }).length > 0);
  assert.ok(validateBenchmarkSpec({ ...baseBench, verify: undefined }).length > 0);
  assert.ok(validateBenchmarkSpec({ ...baseBench, op: 'bogus' }).length > 0);
});

test('suite validation detects duplicates and broken acceptance check mappings', () => {
  const manifest = {
    name: 'mini', version: '1.0.0', files: ['cases.json'], requireAcceptanceChecks: false, acceptanceChecks: [],
  };
  const cases = [validCase(), { ...validCase(), id: 'sample.case.two' }];
  const suiteData = { manifest, files: { 'cases.json': cases }, properties: [], benchmarks: [] };
  assert.deepEqual(validateSuiteData(suiteData), []);
  const dup = { manifest, files: { 'cases.json': [validCase(), validCase()] }, properties: [], benchmarks: [] };
  assert.ok(validateSuiteData(dup).some((e) => e.includes('duplicate id')));
  const broken = JSON.parse(JSON.stringify(suite.manifest));
  broken.acceptanceChecks[0].fixture = 'does.not.exist';
  assert.ok(validateSuiteData({ manifest: broken, files: suite.files, properties: suite.properties, benchmarks: suite.benchmarks }).length > 0);
  const missing = JSON.parse(JSON.stringify(suite.manifest));
  missing.acceptanceChecks.pop();
  assert.ok(validateSuiteData({ manifest: missing, files: suite.files, properties: suite.properties, benchmarks: suite.benchmarks }).some((e) => e.includes('14 acceptance')));
});

test('the default suite directory is the package fixtures directory', () => {
  assert.ok(DEFAULT_SUITE_DIR.endsWith('fixtures'));
  assert.throws(() => loadSuite('/definitely/not/a/directory'));
});
