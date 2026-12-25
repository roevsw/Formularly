import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  VERSION, parseArgs, parseTapSummary, collectTestFiles, validationReport,
  runSelfTests, runAdapter, summarizeReports, loadAdapter,
} from '../../run.mjs';
import { loadSuite, DEFAULT_SUITE_DIR, PACKAGE_ROOT } from '../index.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const RUNNER = path.resolve(HERE, '../../run.mjs');

function runCli(args) {
  return spawnSync(process.execPath, [RUNNER, ...args], {
    cwd: PACKAGE_ROOT,
    encoding: 'utf8',
    maxBuffer: 64 * 1024 * 1024,
  });
}

test('parseArgs reads the runner options', () => {
  const opts = parseArgs([
    '--suite', 'examples/smoke', '--adapter', 'a.mjs', '--strict', '--strict-ops',
    '--groups', 'arithmetic, calculus', '--ids', 'arith.,fn.', '--no-benchmarks',
    '--no-properties', '--budget-scale', '2', '--json', 'out.json', '--quiet', '--no-self-tests',
  ]);
  assert.equal(opts.suite, 'examples/smoke');
  assert.equal(opts.adapter, 'a.mjs');
  assert.equal(opts.strict, true);
  assert.equal(opts.strictOps, true);
  assert.deepEqual(opts.groups, ['arithmetic', 'calculus']);
  assert.deepEqual(opts.ids, ['arith.', 'fn.']);
  assert.equal(opts.runBenchmarks, false);
  assert.equal(opts.runProperties, false);
  assert.equal(opts.budgetScale, 2);
  assert.equal(opts.json, 'out.json');
  assert.equal(opts.quiet, true);
  assert.equal(opts.selfTests, false);
  assert.equal(opts.validate, false);
});

test('parseArgs rejects unknown options and bad budgets', () => {
  assert.throws(() => parseArgs(['--nope']), /Unknown option --nope/);
  assert.throws(() => parseArgs(['--suite']), /Missing value for --suite/);
  assert.throws(() => parseArgs(['--budget-scale', '0']), /positive number/);
  assert.throws(() => parseArgs(['--budget-scale', 'x']), /positive number/);
});

test('parseTapSummary reads TAP and spec totals with either line ending', () => {
  const tap = 'TAP version 13\n# Subtest: x\nok 1 - x\n# tests 60\n# pass 58\n# fail 1\n# skipped 1\n';
  assert.deepEqual(parseTapSummary(tap), { tests: 60, passed: 58, failed: 1, skipped: 1 });
  assert.deepEqual(parseTapSummary(tap.replace(/\n/g, '\r\n')), { tests: 60, passed: 58, failed: 1, skipped: 1 });
  const spec = '\u2139 tests 60\n\u2139 pass 60\n\u2139 fail 0\n\u2139 skipped 0\n';
  assert.deepEqual(parseTapSummary(spec), { tests: 60, passed: 60, failed: 0, skipped: 0 });
  const broken = parseTapSummary('no totals here\n');
  assert.equal(broken.tests, null);
  assert.match(broken.parseError, /could not read/);
});

test('the default fixture suite validates to 407 cases, 17 properties and 9 benchmarks', () => {
  const report = validationReport(loadSuite(DEFAULT_SUITE_DIR));
  assert.equal(report.ok, true);
  assert.deepEqual(report.errors, []);
  assert.equal(report.counts.cases, 407);
  assert.equal(report.counts.properties, 17);
  assert.equal(report.counts.benchmarks, 9);
  assert.equal(report.counts.acceptanceChecks, 14);
  assert.equal(Object.values(report.counts.groups).reduce((a, b) => a + b, 0), 407);
});

test('collectTestFiles lists the harness self-test modules', () => {
  const files = collectTestFiles();
  assert.ok(files.length >= 7, `only ${files.length} test files`);
  assert.ok(files.every((file) => file.endsWith('.test.mjs')));
  assert.ok(files.some((file) => path.basename(file) === 'run.test.mjs'));
});

test('runSelfTests reads node --test totals from a single module', () => {
  const entry = runSelfTests({ files: [path.join(PACKAGE_ROOT, 'js', 'test', 'rat.test.mjs')] });
  assert.equal(entry.ok, true, entry.outputTail ?? '');
  assert.ok(entry.tests > 0, 'test count');
  assert.equal(entry.failed, 0);
  assert.equal(entry.skipped, 0);
  assert.equal(entry.exitCode, 0);
});

test('the Formularly engine adapter passes every acceptance case, property and benchmark', async () => {
  const suite = loadSuite(DEFAULT_SUITE_DIR);
  const adapter = await loadAdapter(path.join(PACKAGE_ROOT, 'js', 'formularly-adapter.mjs'));
  const report = await runAdapter(adapter, suite, {}, 'js/formularly-adapter.mjs');
  assert.equal(report.summary.ok, true);
  assert.deepEqual(report.summary.cases, { total: 407, passed: 407, failed: 0, skipped: 0, errors: 0 });
  assert.deepEqual(report.summary.properties, { total: 17, passed: 17, failed: 0, skipped: 0, errors: 0 });
  assert.deepEqual(report.summary.benchmarks, { total: 9, passed: 9, failed: 0, skipped: 0, errors: 0 });
  assert.deepEqual(report.summary.totals, { total: 433, passed: 433, failed: 0, skipped: 0, errors: 0 });
});

test('a wrong adapter is reported as a failure', async () => {
  const suite = loadSuite(path.join(PACKAGE_ROOT, 'examples', 'smoke'));
  const broken = () => ({ ok: false, error: { code: 'invalid_argument', message: 'not implemented' } });
  const report = await runAdapter(broken, suite, {}, 'broken-adapter');
  assert.equal(report.summary.ok, false);
  assert.ok(report.summary.totals.failed > 0);
  const combined = summarizeReports([report]);
  assert.equal(combined.ok, false);
  assert.equal(combined.totals.failed, report.summary.totals.failed);
});

test('command line: validation mode prints JSON and exits 0', () => {
  const proc = runCli(['--validate', '--json', '-']);
  assert.equal(proc.status, 0, proc.stderr);
  const report = JSON.parse(proc.stdout);
  assert.equal(report.ok, true);
  assert.equal(report.validation.counts.cases, 407);
  assert.equal(report.validation.counts.properties, 17);
  assert.equal(report.validation.counts.benchmarks, 9);
});

test('command line: smoke suite runs end to end through the example adapter', () => {
  const proc = runCli([
    '--suite', 'examples/smoke', '--adapter', 'examples/smoke-adapter.mjs',
    '--no-self-tests', '--json', '-',
  ]);
  assert.equal(proc.status, 0, proc.stderr);
  const report = JSON.parse(proc.stdout);
  assert.equal(report.ok, true);
  assert.equal(report.version, VERSION);
  assert.equal(report.selfTests, null);
  assert.equal(report.adapters.javascript.report.summary.cases.total, 16);
  assert.equal(report.adapters.javascript.report.summary.cases.passed, 16);
  assert.equal(report.adapters.javascript.report.summary.properties.total, 1);
  assert.equal(report.adapters.javascript.report.summary.benchmarks.total, 1);
  assert.equal(report.smoke, null);
});

test('command line: default suite runs the engine adapter and the smoke example', () => {
  const proc = runCli(['--no-self-tests', '--json', '-']);
  assert.equal(proc.status, 0, proc.stderr);
  const report = JSON.parse(proc.stdout);
  assert.equal(report.ok, true);
  assert.equal(report.validation.counts.cases, 407);
  const engine = report.adapters.javascript.report;
  assert.equal(engine.summary.cases.passed, 407);
  assert.equal(engine.summary.properties.passed, 17);
  assert.equal(engine.summary.benchmarks.passed, 9);
  assert.equal(engine.summary.totals.passed, 433);
  assert.equal(report.summary.totals.passed, 433 + 18);
  assert.equal(report.smoke.report.summary.cases.passed, 16);
});

test('command line: text summary shows the exact counts', () => {
  const proc = runCli(['--no-self-tests', '--no-benchmarks', '--no-properties', '--no-smoke', '--quiet', '--json', '-', '--groups', 'arithmetic']);
  assert.notEqual(proc.status, 2, proc.stderr);
  const report = JSON.parse(proc.stdout);
  assert.equal(report.ok, true);
  assert.equal(report.adapters.javascript.report.summary.cases.passed, 58);
  assert.equal(report.adapters.javascript.report.summary.cases.total, 58);
  assert.equal(report.adapters.javascript.report.summary.benchmarks.total, 0);
  assert.equal(report.adapters.javascript.report.summary.properties.total, 0);
  assert.equal(report.smoke, null);

  const text = runCli(['--suite', 'examples/smoke', '--adapter', 'examples/smoke-adapter.mjs', '--no-self-tests']);
  assert.equal(text.status, 0, text.stderr);
  assert.match(text.stdout, /javascript adapter "examples\/smoke-adapter\.mjs": PASS — cases 16\/16, properties 1\/1, benchmarks 1\/1, total 18\/18/);
  assert.match(text.stdout, /RESULT: PASS/);

  const full = runCli(['--no-self-tests']);
  assert.equal(full.status, 0, full.stderr);
  assert.match(full.stdout, /javascript adapter "js\/formularly-adapter\.mjs": PASS — cases 407\/407, properties 17\/17, benchmarks 9\/9, total 433\/433/);
  assert.match(full.stdout, /smoke suite "examples\/smoke-adapter\.mjs": PASS — cases 16\/16, properties 1\/1, benchmarks 1\/1, total 18\/18/);
});

test('command line: help prints usage and exits 0', () => {
  const proc = runCli(['--help']);
  assert.equal(proc.status, 0, proc.stderr);
  assert.match(proc.stdout, /Usage: node run\.mjs \[options\]/);
  assert.match(proc.stdout, /--no-self-tests/);
});

test('command line: an unknown option exits 2', () => {
  const proc = runCli(['--definitely-not-an-option']);
  assert.equal(proc.status, 2);
  assert.match(proc.stderr, /Unknown option --definitely-not-an-option/);
});
