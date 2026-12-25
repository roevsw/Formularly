import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  runCase, runSuite, runBenchmark, runProperty, formatSummary,
  validateSuiteData, validateResponse, invokeAdapter, xorshift32, parseNumberLiteral,
} from '../index.js';

function makeSuite({ cases = [], properties = [], benchmarks = [], defaults = { options: {} } } = {}) {
  const manifest = {
    name: 'test-suite', version: '1.0.0', files: ['cases.json'],
    requireAcceptanceChecks: false, acceptanceChecks: [], defaults,
  };
  const suite = { manifest, files: { 'cases.json': cases }, properties, benchmarks };
  suite.validationErrors = validateSuiteData(suite);
  suite.cases = cases.map((c) => ({ ...c, file: 'cases.json', group: c.group ?? 'cases' }));
  assert.deepEqual(suite.validationErrors, []);
  return suite;
}

const numberCase = (id, expected, extra = {}) => ({
  id,
  description: `Expects ${expected}.`,
  op: 'evaluate',
  input: '1+1',
  expect: { result: { exact: expected } },
  ...extra,
});

const exactAdapter = (value) => (request) => ({
  ok: true,
  result: { kind: 'number', exact: String(value), decimal: String(value), value: String(value) },
});

test('runCase invokes sync, async and object adapters with merged options', async () => {
  const testCase = numberCase('runner.case.one', '14', { options: { exact: true }, group: 'cases' });
  const seen = [];
  const adapter = (request) => {
    seen.push(request);
    return { ok: true, result: { kind: 'number', exact: '14', decimal: '14' } };
  };
  const result = await runCase(adapter, testCase, { options: { angleMode: 'deg', exact: false } }, {});
  assert.equal(result.status, 'pass');
  assert.equal(result.id, 'runner.case.one');
  assert.equal(result.group, 'cases');
  assert.equal(seen.length, 1);
  assert.equal(seen[0].id, 'runner.case.one');
  assert.equal(seen[0].op, 'evaluate');
  assert.deepEqual(seen[0].options, { angleMode: 'deg', exact: true });

  const asyncResult = await runCase(async (request) => exactAdapter(14)(request), testCase);
  assert.equal(asyncResult.status, 'pass');
  const objectResult = await runCase({ invoke: (request) => exactAdapter(14)(request) }, testCase);
  assert.equal(objectResult.status, 'pass');
});

test('runCase reports mismatches, exceptions and protocol violations', async () => {
  const testCase = numberCase('runner.case.two', '14');
  const wrong = await runCase(exactAdapter(15), testCase);
  assert.equal(wrong.status, 'fail');
  assert.ok(wrong.failures[0].includes('expected 14'));

  const threw = await runCase(() => { throw new Error('engine exploded'); }, testCase);
  assert.equal(threw.status, 'error');
  assert.ok(threw.failures[0].includes('engine exploded'));

  const badResponses = [
    null,
    'not an object',
    { ok: 'yes', result: 1 },
    { ok: true },
    { ok: true, result: null },
    { ok: true, result: '' },
    { ok: true, result: 1, steps: 'bad' },
    { ok: false },
    { ok: false, error: { code: '', message: 'x' } },
    { ok: false, error: { code: 'syntax_error', message: '' } },
    { ok: false, error: { code: 'syntax_error', message: 'x', position: -1 } },
  ];
  for (const response of badResponses) {
    const result = await runCase(() => response, testCase);
    assert.equal(result.status, 'error', JSON.stringify(response));
    assert.ok(result.failures[0].startsWith('protocol error:'), result.failures[0]);
  }
  assert.equal(validateResponse({ ok: true, result: { kind: 'number', value: '1' } }).ok, true);
  assert.equal(validateResponse({ ok: false, error: { code: 'domain_error', message: 'bad' } }).ok, true);
  const threwOutcome = await invokeAdapter(() => { throw new Error('boom'); }, {});
  assert.equal(threwOutcome.threw, true);
  assert.equal((await invokeAdapter(null, {})).protocolError !== undefined, true);
});

test('error expectations check code, position and message', async () => {
  const testCase = {
    id: 'runner.error.one', description: 'Syntax error.', op: 'evaluate', input: '2+*3',
    expectError: { code: 'syntax_error', position: 2, messageIncludes: ['*'] },
  };
  const good = await runCase(() => ({ ok: false, error: { code: 'syntax_error', message: "Unexpected '*'", position: 2 } }), testCase);
  assert.equal(good.status, 'pass');
  const wrongCode = await runCase(() => ({ ok: false, error: { code: 'domain_error', message: 'x', position: 2 } }), testCase);
  assert.equal(wrongCode.status, 'fail');
  const wrongPos = await runCase(() => ({ ok: false, error: { code: 'syntax_error', message: "Unexpected '*'", position: 1 } }), testCase);
  assert.equal(wrongPos.status, 'fail');
  const success = await runCase(() => ({ ok: true, result: { value: '1' } }), testCase);
  assert.equal(success.status, 'fail');
});

test('runSuite filters by group and id and summarises the report', async () => {
  const suite = makeSuite({
    cases: [
      numberCase('runner.group.a', '2', { group: 'alpha' }),
      numberCase('runner.group.b', '2', { group: 'beta' }),
      numberCase('runner.group.c', '99', { group: 'beta' }),
    ],
  });
  const adapter = exactAdapter(2);
  const onlyAlpha = await runSuite(adapter, suite, { groups: ['alpha'], runProperties: false, runBenchmarks: false });
  assert.deepEqual(onlyAlpha.results.map((r) => r.id), ['runner.group.a']);
  assert.equal(onlyAlpha.summary.ok, true);
  assert.equal(onlyAlpha.summary.totals.passed, 1);

  const byId = await runSuite(adapter, suite, { ids: ['runner.group.b'], runProperties: false, runBenchmarks: false });
  assert.deepEqual(byId.results.map((r) => r.id), ['runner.group.b']);

  const full = await runSuite(adapter, suite, { runProperties: false, runBenchmarks: false });
  assert.equal(full.summary.cases.total, 3);
  assert.equal(full.summary.cases.failed, 1);
  assert.equal(full.summary.ok, false);
  assert.equal(full.summary.totals.failed, 1);
  assert.equal(full.language, 'javascript');
  assert.equal(full.protocolVersion, 1);
  assert.equal(full.options.runBenchmarks, false);
  assert.doesNotThrow(() => JSON.stringify(full));
  const summary = formatSummary(full);
  assert.ok(summary.includes('RESULT: FAIL'));
  assert.ok(summary.includes('runner.group.c'));
  const passing = formatSummary(onlyAlpha);
  assert.ok(passing.includes('RESULT: PASS'));
});

test('exact fraction property passes with a correct adapter and fails with a broken one', async () => {
  const spec = {
    id: 'properties.test.rational-add', kind: 'rational_add_commutes',
    description: 'Fraction addition.', iterations: 3, seed: 7,
  };
  const fractionAdapter = (request) => {
    const parts = request.input.match(/-?\d+(?:\/\d+)?/g).map((s) => parseNumberLiteral(s));
    if (request.input.includes('+') && parts.length === 2) {
      const value = parts[0].add(parts[1]);
      return { ok: true, result: { kind: 'number', exact: value.toString(), value: value.toString() } };
    }
    return { ok: false, error: { code: 'syntax_error', message: 'not a fraction sum' } };
  };
  const passing = await runProperty(fractionAdapter, spec);
  assert.equal(passing.status, 'pass');
  assert.equal(passing.checked, 3);
  assert.equal(passing.requests, 6);
  assert.deepEqual(passing.failures, []);

  const broken = await runProperty(exactAdapter(0), spec);
  assert.equal(broken.status, 'fail');
  assert.ok(broken.failures[0].includes('fraction sum mismatch'));
  assert.ok(broken.context);
});

test('integral power property passes, fails and skips as expected', async () => {
  const spec = {
    id: 'properties.test.integral', kind: 'integral_power',
    description: 'Power integrals.', iterations: 4, seed: 11,
  };
  const adapter = (request) => {
    const match = /^x\^(\d+)$/.exec(request.input);
    const n = request.input === '1' ? 0 : request.input === 'x' ? 1 : match ? Number(match[1]) : 0;
    return { ok: true, result: { kind: 'number', approx: 1 / (n + 1), value: String(1 / (n + 1)) } };
  };
  const passing = await runProperty(adapter, spec);
  assert.equal(passing.status, 'pass');
  assert.equal(passing.checked, 4);
  assert.equal(passing.requests, 4);

  const wrong = await runProperty(exactAdapter(0), spec);
  assert.equal(wrong.status, 'fail');
  assert.ok(wrong.failures[0].includes('integral'));

  const unsupported = await runProperty(() => ({ ok: false, error: { code: 'unsupported_operation', message: 'no calculus' } }), spec);
  assert.equal(unsupported.status, 'skip');
  assert.ok(unsupported.reason.includes('unsupported_operation'));

  const unknown = await runProperty(adapter, { ...spec, kind: 'no_such_kind' });
  assert.equal(unknown.status, 'fail');
});

test('benchmarks measure runs, verify results and enforce scaled budgets', async () => {
  const spec = {
    id: 'bench.test.answer', description: 'Compute the answer.', op: 'evaluate',
    input: '40+2', runs: 2, warmup: 1, budgetMs: 5000,
    verify: { result: { exact: '42' } },
  };
  let calls = 0;
  const adapter = (request) => { calls += 1; return exactAdapter(42)(request); };
  const passing = await runBenchmark(adapter, spec);
  assert.equal(passing.status, 'pass');
  assert.equal(passing.verified, true);
  assert.equal(calls, 3);
  assert.equal(passing.durationsMs.length, 2);
  assert.ok(passing.medianMs >= 0);
  assert.ok(passing.minMs <= passing.medianMs && passing.medianMs <= passing.maxMs);
  assert.equal(passing.scaledBudgetMs, 5000);

  const slowSpec = { ...spec, budgetMs: 0.01, warmup: 0, runs: 1 };
  const slow = await runBenchmark(() => {
    const end = Date.now() + 5;
    while (Date.now() < end) { /* deliberate delay */ }
    return exactAdapter(42)({});
  }, slowSpec);
  assert.equal(slow.status, 'fail');
  assert.ok(slow.failures[0].includes('exceeds budget'));

  const scaled = await runBenchmark(() => {
    const end = Date.now() + 5;
    while (Date.now() < end) { /* deliberate delay */ }
    return exactAdapter(42)({});
  }, slowSpec, {}, { budgetScale: 100000 });
  assert.equal(scaled.status, 'pass');

  const wrong = await runBenchmark(exactAdapter(41), spec);
  assert.equal(wrong.status, 'fail');
  assert.equal(wrong.verified, false);

  const unsupported = await runBenchmark(() => ({ ok: false, error: { code: 'unsupported_operation', message: 'no' } }), spec);
  assert.equal(unsupported.status, 'skip');

  const malformed = await runBenchmark(() => ({ ok: true }), spec);
  assert.equal(malformed.status, 'error');
});

test('runSuite includes properties and benchmarks and strict modes fail skips', async () => {
  const suite = makeSuite({
    cases: [numberCase('runner.strict.case', '14')],
    properties: [{ id: 'properties.test.skip', kind: 'rational_add_commutes', description: 'Skipped.', iterations: 1, seed: 1 }],
    benchmarks: [{
      id: 'bench.test.skip', description: 'Skipped benchmark.', op: 'evaluate', input: '1+1',
      runs: 1, warmup: 0, budgetMs: 1000, verify: { result: { exact: '2' } },
    }],
  });
  const adapter = (request) => {
    if (request.id === 'runner.strict.case') return exactAdapter(14)(request);
    return { ok: false, error: { code: 'unsupported_operation', message: 'not implemented' } };
  };
  const permissive = await runSuite(adapter, suite, {});
  assert.equal(permissive.summary.ok, true);
  assert.equal(permissive.summary.totals.skipped, 2);
  assert.equal(permissive.summary.totals.passed, 1);

  const strictOps = await runSuite(adapter, suite, { strictOps: true });
  assert.equal(strictOps.summary.ok, false);
  assert.equal(strictOps.summary.properties.failed, 1);
  assert.equal(strictOps.summary.benchmarks.failed, 1);

  const strict = await runSuite(adapter, suite, { strict: true });
  assert.equal(strict.summary.ok, false);

  const noExtras = await runSuite(adapter, suite, { runProperties: false, runBenchmarks: false });
  assert.equal(noExtras.properties.length, 0);
  assert.equal(noExtras.benchmarks.length, 0);
  assert.equal(noExtras.summary.ok, true);
});

test('runSuite rejects an invalid suite', async () => {
  const suite = makeSuite({ cases: [numberCase('runner.invalid.case', '2')] });
  suite.validationErrors = ['broken'];
  await assert.rejects(() => runSuite(exactAdapter(2), suite, {}), /Suite validation failed/);
});
