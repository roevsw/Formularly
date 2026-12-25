import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  PACK, VERSION, parseNodeSummary, collectJsTestFiles, runUnitSuite, distinctCases,
  buildMatrix, formatMatrix, conformanceReport, main,
} from '../../scripts/run_acceptance.mjs';
import { casesForLanguage } from '../../src/adapters.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const RUNNER = path.resolve(HERE, '../../scripts/run_acceptance.mjs');

const TAP = `TAP version 13
# Subtest: oracle
ok 1 - oracle
# tests 211
# suites 0
# pass 211
# fail 0
# cancelled 0
# skipped 0
# todo 0
# duration_ms 450.5
`;

const SPEC_OUTPUT = `\u2139 tests 211
\u2139 suites 0
\u2139 pass 209
\u2139 fail 0
\u2139 cancelled 0
\u2139 skipped 2
\u2139 todo 0
\u2139 duration_ms 1201.5
`;

test('parseNodeSummary reads TAP and spec totals with either line ending', () => {
  assert.deepEqual(parseNodeSummary(TAP), { tests: 211, passed: 211, failed: 0, skipped: 0 });
  assert.deepEqual(parseNodeSummary(TAP.replace(/\n/g, '\r\n')), { tests: 211, passed: 211, failed: 0, skipped: 0 });
  assert.deepEqual(parseNodeSummary(SPEC_OUTPUT), { tests: 211, passed: 209, failed: 0, skipped: 2 });
  const broken = parseNodeSummary('something went wrong\n');
  assert.equal(broken.tests, null);
  assert.match(broken.parseError, /could not read/);
});

test('collectJsTestFiles lists the JavaScript suites in sorted order', () => {
  const files = collectJsTestFiles();
  assert.ok(files.length >= 7, `only ${files.length} files`);
  assert.deepEqual(files, [...files].sort());
  assert.ok(files.some((file) => path.basename(file) === 'conformance.test.mjs'));
  assert.ok(files.some((file) => path.basename(file) === 'parity.test.mjs'));
  assert.ok(files.some((file) => path.basename(file) === 'runner.test.mjs'));
});

test('runUnitSuite reads node --test totals from one module', () => {
  const files = [path.join(PACK, 'tests', 'js', 'harness.test.mjs')];
  const entry = runUnitSuite({ files });
  assert.equal(entry.ok, true, entry.outputTail ?? '');
  assert.ok(entry.tests > 0, 'test count');
  assert.equal(entry.failed, 0);
  assert.equal(entry.skipped, 0);
  assert.equal(entry.exitCode, 0);
});

test('case selections split 175 JavaScript, 165 Python and 177 distinct cases', () => {
  const data = JSON.parse(fs.readFileSync(path.join(PACK, 'acceptance', 'cases.json'), 'utf8'));
  assert.equal(data.cases.length, 177);
  assert.equal(casesForLanguage(data.cases, 'js').length, 175);
  assert.equal(casesForLanguage(data.cases, 'py').length, 165);
  assert.equal(distinctCases(data.cases).length, 177);
});

test('buildMatrix counts every status per capability', () => {
  const results = [
    { id: 'a', capability: 'molarMass', status: 'pass' },
    { id: 'b', capability: 'molarMass', status: 'pass' },
    { id: 'c', capability: 'molarMass', status: 'fail' },
    { id: 'd', capability: 'pH', status: 'pending' },
    { id: 'e', capability: 'pH', status: 'xfail' },
    { id: 'f', capability: 'pH', status: 'xpass' },
  ];
  assert.deepEqual(buildMatrix(results), {
    molarMass: { pass: 2, fail: 1, pending: 0, xfail: 0, xpass: 0 },
    pH: { pass: 0, fail: 0, pending: 1, xfail: 1, xpass: 1 },
  });
});

test('formatMatrix prints capability rows and per-selection totals', () => {
  const selections = {
    javascript: {
      summary: { total: 3, pass: 3, fail: 0, pending: 0, xfail: 0, xpass: 0 },
      matrix: { molarMass: { pass: 3, fail: 0, pending: 0, xfail: 0, xpass: 0 } },
    },
    python: {
      summary: { total: 2, pass: 2, fail: 0, pending: 0, xfail: 0, xpass: 0 },
      matrix: { molarMass: { pass: 2, fail: 0, pending: 0, xfail: 0, xpass: 0 } },
    },
    all: {
      summary: { total: 3, pass: 3, fail: 0, pending: 0, xfail: 0, xpass: 0 },
      matrix: { molarMass: { pass: 3, fail: 0, pending: 0, xfail: 0, xpass: 0 } },
    },
  };
  const text = formatMatrix(selections).join('\n');
  assert.match(text, /javascript:molarMass\s+3\s+0\s+0\s+0\s+0/);
  assert.match(text, /python:molarMass\s+2\s+0\s+0\s+0\s+0/);
  assert.doesNotMatch(text, /all:molarMass/);
  assert.match(text, /javascript total=3 pass=3 fail=0 pending=0 xfail=0 xpass=0/);
  assert.match(text, /python\s+total=2 pass=2 fail=0 pending=0 xfail=0 xpass=0/);
  assert.match(text, /all cases \(distinct ids\)\s+total=3 pass=3 fail=0 pending=0 xfail=0 xpass=0/);
});

test('conformance report passes all 175 JavaScript and 165 Python cases on the JavaScript engine', async () => {
  const report = await conformanceReport();
  assert.equal(report.engine, 'javascript');
  assert.ok(report.repoRoot, 'repository root');
  assert.deepEqual(report.selections.javascript.summary, { pass: 175, fail: 0, pending: 0, xfail: 0, xpass: 0, total: 175 });
  assert.deepEqual(report.selections.python.summary, { pass: 165, fail: 0, pending: 0, xfail: 0, xpass: 0, total: 165 });
  assert.deepEqual(report.selections.all.summary, { pass: 177, fail: 0, pending: 0, xfail: 0, xpass: 0, total: 177 });
  assert.equal(report.selections.javascript.matrix.notation.pass, 12);
  assert.equal(report.selections.python.matrix.notation.pass, 2);
});

test('command line: conformance only prints the matrix, JSON summary and exits 0', () => {
  const proc = spawnSync(process.execPath, [RUNNER, '--skip-tests', '--json'], {
    cwd: PACK,
    encoding: 'utf8',
    maxBuffer: 64 * 1024 * 1024,
  });
  assert.equal(proc.status, 0, proc.stderr);
  assert.match(proc.stdout, /Conformance matrix \(pass \/ fail \/ pending \/ xfail \/ xpass\)/);
  assert.match(proc.stdout, /javascript total=175 pass=175 fail=0 pending=0 xfail=0 xpass=0/);
  assert.match(proc.stdout, /python\s+total=165 pass=165 fail=0 pending=0 xfail=0 xpass=0/);
  assert.match(proc.stdout, /RESULT: PASS/);
  const jsonLine = proc.stdout.split('\n').find((line) => line.startsWith('JSON '));
  assert.ok(jsonLine, 'JSON summary line');
  const summary = JSON.parse(jsonLine.slice(5));
  assert.equal(summary.ok, true);
  assert.equal(summary.conformance.javascript.total, 175);
  assert.equal(summary.conformance.javascript.pass, 175);
  assert.equal(summary.conformance.python.total, 165);
  assert.equal(summary.conformance.python.pass, 165);
  assert.equal(summary.conformance.all.pass, 177);
  assert.equal(summary.pendingTotal, 0);
  assert.equal(summary.unitSuite, null);
});

test('command line: help exits 0 and an unknown option exits 2', () => {
  const help = spawnSync(process.execPath, [RUNNER, '--help'], { cwd: PACK, encoding: 'utf8' });
  assert.equal(help.status, 0, help.stderr);
  assert.match(help.stdout, /Usage: node scripts\/run_acceptance\.mjs/);
  const bad = spawnSync(process.execPath, [RUNNER, '--definitely-not-an-option'], { cwd: PACK, encoding: 'utf8' });
  assert.equal(bad.status, 2);
  assert.match(bad.stderr, /Unknown option --definitely-not-an-option/);
});

test('main() returns 2 for an unknown option', async () => {
  const original = process.stdout.write;
  const originalErr = process.stderr.write;
  process.stdout.write = () => true;
  process.stderr.write = () => true;
  try {
    const bad = await main(['--not-an-option']);
    assert.equal(bad, 2);
  } finally {
    process.stdout.write = original;
    process.stderr.write = originalErr;
  }
  assert.equal(VERSION, '1.0.0');
});
