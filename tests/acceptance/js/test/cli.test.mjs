import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const CLI = path.join(ROOT, 'bin', 'run-acceptance.mjs');

function run(args) {
  return spawnSync(process.execPath, [CLI, ...args], { cwd: ROOT, encoding: 'utf8' });
}

test('CLI --validate prints a JSON summary and exits 0', () => {
  const res = run(['--validate']);
  assert.equal(res.status, 0, res.stderr);
  const data = JSON.parse(res.stdout);
  assert.equal(data.ok, true);
  assert.equal(data.counts.cases, 407);
  assert.equal(data.counts.properties, 17);
  assert.equal(data.counts.benchmarks, 9);
  assert.equal(data.counts.acceptanceChecks, 14);
  assert.deepEqual(data.errors, []);
});

test('CLI requires an adapter unless validating or listing', () => {
  const res = run([]);
  assert.equal(res.status, 2);
  assert.ok(res.stderr.includes('--adapter is required'));
});

test('CLI --list lists cases, properties and benchmarks', () => {
  const res = run(['--list']);
  assert.equal(res.status, 0, res.stderr);
  const data = JSON.parse(res.stdout);
  assert.equal(data.cases.length, 407);
  assert.ok(data.cases.some((c) => c.id === 'math-01' || c.id === 'arith.acceptance.precedence'));
  assert.equal(data.properties.length, 17);
  assert.equal(data.benchmarks.length, 9);
});

test('CLI runs the smoke adapter and emits a JSON report', () => {
  const res = run(['--suite', 'examples/smoke', '--adapter', 'examples/smoke-adapter.mjs', '--json', '-', '--quiet']);
  assert.equal(res.status, 0, res.stderr);
  const report = JSON.parse(res.stdout);
  assert.equal(report.summary.ok, true);
  assert.equal(report.summary.cases.passed, 16);
  assert.equal(report.summary.properties.passed, 1);
  assert.equal(report.summary.benchmarks.passed, 1);
});

test('CLI exits 1 when a case fails and reports the failure', () => {
  const res = run(['--ids', 'functions.acceptance.ncr-10-3', '--adapter', 'examples/smoke-adapter.mjs', '--json', '-', '--quiet']);
  assert.equal(res.status, 1);
  const report = JSON.parse(res.stdout);
  assert.equal(report.summary.ok, false);
  assert.equal(report.summary.cases.failed, 1);
  assert.ok(report.results[0].failures.length > 0);
});
