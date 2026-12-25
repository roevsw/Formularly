#!/usr/bin/env node
// Node runner for the ChemCheck acceptance pack.
//
// Steps
//   1. JavaScript unit suite  (node --test tests/js/*.test.mjs)
//   2. Conformance report against the application modules under the
//      repository root (src/adapters.js discovers app/js/core/*)
//
// The runner uses Node only. The case file tags each case with the language
// selections it belongs to; both selections (the 175 JavaScript cases and the
// 165 Python cases) and the 177 distinct cases are executed against the
// JavaScript engine through the JavaScript adapters.
//
// Exit status is non-zero when the unit suite fails or a conformance case
// fails. With --strict, pending capabilities also fail the run.
//
//   node scripts/run_acceptance.mjs
//   node scripts/run_acceptance.mjs --strict
//   node scripts/run_acceptance.mjs --skip-tests --json
//   node scripts/run_acceptance.mjs --out acceptance-report.json

import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';

import { runCases, casesForLanguage, findRepoRoot } from '../src/adapters.js';
import { summarize } from '../src/harness.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const PACK = path.resolve(HERE, '..');
export const VERSION = '1.0.0';
export const TOOL = 'chemcheck-acceptance-runner';

export function usage() {
  return `Usage: node scripts/run_acceptance.mjs [options]

Runs the chemistry acceptance pack on Node alone: the JavaScript unit suite
and the conformance matrix against the application modules.

Options:
  --strict        treat pending capabilities as failures
  --skip-tests    only print the conformance report
  --json          print a one-line JSON summary after the report
  --out <file>    write the full JSON report to a file
  --quiet         suppress the human-readable output
  --help          show this help
`;
}

function csvOrFlag(argv) {
  const opts = { strict: false, skipTests: false, json: false, out: null, quiet: false, help: false };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    const next = () => {
      if (i + 1 >= argv.length) throw new Error(`Missing value for ${arg}`);
      i += 1;
      return argv[i];
    };
    switch (arg) {
      case '--strict': opts.strict = true; break;
      case '--skip-tests': opts.skipTests = true; break;
      case '--json': opts.json = true; break;
      case '--out': opts.out = next(); break;
      case '--quiet': opts.quiet = true; break;
      case '--help': case '-h': opts.help = true; break;
      default: throw new Error(`Unknown option ${arg}`);
    }
  }
  return opts;
}

export function parseNodeSummary(output) {
  const text = String(output ?? '').replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  const grab = (label) => {
    const match = new RegExp(`^(?:#|\\u2139)\\s*${label}\\s+(\\d+)\\s*$`, 'm').exec(text);
    return match ? Number(match[1]) : null;
  };
  const summary = { tests: grab('tests'), passed: grab('pass'), failed: grab('fail'), skipped: grab('skipped') };
  if (summary.tests === null) {
    summary.parseError = 'could not read the node --test summary (expected a "# tests N" or "\u2139 tests N" line)';
  }
  return summary;
}

export function collectJsTestFiles(packDir = PACK) {
  const dir = path.join(packDir, 'tests', 'js');
  return fs.readdirSync(dir)
    .filter((name) => name.endsWith('.test.mjs'))
    .sort()
    .map((name) => path.join(dir, name));
}

export function runUnitSuite(options = {}) {
  const node = options.node ?? process.execPath;
  const cwd = options.cwd ?? PACK;
  const files = options.files ?? collectJsTestFiles(cwd);
  const started = performance.now();
  const env = { ...process.env };
  delete env.NODE_TEST_CONTEXT;
  const proc = spawnSync(node, ['--test', '--test-reporter=tap', ...files], {
    cwd,
    env,
    encoding: 'utf8',
    maxBuffer: 64 * 1024 * 1024,
  });
  const output = `${proc.stdout ?? ''}${proc.stderr ?? ''}`;
  const parsed = parseNodeSummary(output);
  const ok = proc.status === 0 && parsed.tests !== null && (parsed.failed ?? 0) === 0;
  const entry = {
    ok,
    exitCode: proc.status,
    durationMs: Math.round((performance.now() - started) * 1000) / 1000,
    command: ['node', '--test', '--test-reporter=tap', ...files.map((file) => path.relative(cwd, file))],
    files: files.length,
    tests: parsed.tests,
    passed: parsed.passed,
    failed: parsed.failed,
    skipped: parsed.skipped,
  };
  if (parsed.parseError) entry.parseError = parsed.parseError;
  if (!ok) entry.outputTail = output.slice(-4000);
  return entry;
}

export function distinctCases(cases) {
  const seen = new Map();
  for (const testCase of cases) if (!seen.has(testCase.id)) seen.set(testCase.id, testCase);
  return [...seen.values()];
}

export function buildMatrix(results) {
  const rows = {};
  for (const result of results) {
    const row = rows[result.capability] ?? { pass: 0, fail: 0, pending: 0, xfail: 0, xpass: 0 };
    row[result.status] = (row[result.status] ?? 0) + 1;
    rows[result.capability] = row;
  }
  return rows;
}

export function formatMatrix(selections) {
  const lines = ['', 'Conformance matrix (pass / fail / pending / xfail / xpass):'];
  lines.push(`  ${'selection:capability'.padEnd(44)} ${'pass'.padStart(5)} ${'fail'.padStart(5)} ${'pend'.padStart(5)} ${'xfail'.padStart(5)} ${'xpass'.padStart(5)}`);
  for (const [name, selection] of Object.entries(selections)) {
    if (name === 'all' || !selection || !selection.matrix) continue;
    for (const capability of Object.keys(selection.matrix).sort()) {
      const row = selection.matrix[capability];
      lines.push(`  ${`${name}:${capability}`.padEnd(44)} ${String(row.pass ?? 0).padStart(5)} ${String(row.fail ?? 0).padStart(5)} ${String(row.pending ?? 0).padStart(5)} ${String(row.xfail ?? 0).padStart(5)} ${String(row.xpass ?? 0).padStart(5)}`);
    }
  }
  const order = ['javascript', 'python'];
  for (const name of order) {
    const selection = selections[name];
    if (!selection) continue;
    const s = selection.summary;
    lines.push(`  ${name.padEnd(8)} total=${s.total} pass=${s.pass} fail=${s.fail} pending=${s.pending} xfail=${s.xfail} xpass=${s.xpass}`);
  }
  if (selections.all) {
    const s = selections.all.summary;
    lines.push(`  ${'all cases (distinct ids)'.padEnd(8)} total=${s.total} pass=${s.pass} fail=${s.fail} pending=${s.pending} xfail=${s.xfail} xpass=${s.xpass}`);
  }
  return lines;
}

export function notableEntries(selections) {
  const lines = [];
  for (const [name, selection] of Object.entries(selections)) {
    if (!selection || !selection.results) continue;
    const failures = selection.results.filter((r) => r.status === 'fail');
    const xfails = selection.results.filter((r) => r.status === 'xfail');
    const xpasses = selection.results.filter((r) => r.status === 'xpass');
    if (failures.length) {
      lines.push('', `${name} failures:`);
      for (const r of failures) lines.push(`  FAIL ${r.id}: ${r.detail}`);
    }
    if (xfails.length) {
      lines.push('', `${name} known faults (xfail, ${xfails.length}):`);
      for (const r of xfails) lines.push(`  XFAIL ${r.id}: ${r.detail}`);
    }
    if (xpasses.length) {
      lines.push('', `${name} previously known faults now passing (${xpasses.length}):`);
      for (const r of xpasses) lines.push(`  XPASS ${r.id}`);
    }
  }
  return lines;
}

export async function runSelection(name, cases) {
  const results = await runCases(cases);
  const summary = summarize(results);
  return { name, total: cases.length, summary, matrix: buildMatrix(results), results };
}

export async function conformanceReport(options = {}) {
  const casesPath = options.casesPath ?? path.join(PACK, 'acceptance', 'cases.json');
  const data = JSON.parse(fs.readFileSync(casesPath, 'utf8'));
  const selections = {
    javascript: await runSelection('javascript', casesForLanguage(data.cases, 'js')),
    python: await runSelection('python', casesForLanguage(data.cases, 'py')),
    all: await runSelection('all', distinctCases(data.cases)),
  };
  return { engine: 'javascript', repoRoot: findRepoRoot(), selections };
}

function cleanSelections(selections) {
  const out = {};
  for (const [name, selection] of Object.entries(selections)) {
    out[name] = {
      total: selection.total,
      summary: selection.summary,
      matrix: selection.matrix,
    };
  }
  return out;
}

function plural(n, one, many) {
  return `${n} ${n === 1 ? one : many}`;
}

export async function main(argv = process.argv.slice(2)) {
  let opts;
  try {
    opts = csvOrFlag(argv);
  } catch (err) {
    process.stderr.write(`${err.message}\n\n${usage()}`);
    return 2;
  }
  if (opts.help) {
    process.stdout.write(usage());
    return 0;
  }
  const started = performance.now();
  const startedAt = new Date().toISOString();
  const report = {
    tool: TOOL,
    version: VERSION,
    runtime: `node ${process.version}`,
    startedAt,
    engine: 'javascript',
  };

  const lines = [];
  if (!opts.skipTests) {
    const unit = runUnitSuite();
    report.unitSuite = unit;
    lines.push('== JavaScript unit suite ==');
    if (unit.ok) {
      lines.push(`  OK: tests=${unit.tests} pass=${unit.passed} fail=${unit.failed} skipped=${unit.skipped}`);
    } else {
      lines.push(`  FAILED: tests=${unit.tests} pass=${unit.passed} fail=${unit.failed} skipped=${unit.skipped}`);
      if (unit.parseError) lines.push(`  report error: ${unit.parseError}`);
      if (unit.outputTail) lines.push(unit.outputTail);
    }
  }

  const conformance = await conformanceReport();
  report.repoRoot = conformance.repoRoot;
  report.selections = cleanSelections(conformance.selections);
  lines.push('== Conformance report ==');
  lines.push(...formatMatrix(conformance.selections));
  lines.push(...notableEntries(conformance.selections));

  const failedUnit = report.unitSuite ? !report.unitSuite.ok : false;
  const failedCases = ['javascript', 'python', 'all']
    .some((name) => conformance.selections[name].summary.fail > 0);
  const pendingTotal = conformance.selections.javascript.summary.pending + conformance.selections.python.summary.pending;
  const failed = failedUnit || failedCases || (opts.strict && pendingTotal > 0);
  report.pendingTotal = pendingTotal;
  report.ok = !failed;
  report.durationMs = Math.round((performance.now() - started) * 1000) / 1000;

  const jsSummary = conformance.selections.javascript.summary;
  const pySummary = conformance.selections.python.summary;
  const allSummary = conformance.selections.all.summary;
  lines.push('');
  lines.push(`Totals: javascript ${jsSummary.pass}/${jsSummary.total} passed, python ${pySummary.pass}/${pySummary.total} passed, all distinct ${allSummary.pass}/${allSummary.total} passed, ${pendingTotal} pending`);
  lines.push(report.ok ? 'RESULT: PASS' : 'RESULT: FAIL');

  if (opts.out) {
    fs.writeFileSync(path.resolve(opts.out), `${JSON.stringify({ ...report, results: conformance.selections }, null, 2)}\n`);
  }
  if (!opts.quiet) process.stdout.write(`${lines.join('\n')}\n`);
  if (opts.json) {
    const summary = {
      ok: report.ok,
      runtime: report.runtime,
      unitSuite: report.unitSuite ? {
        ok: report.unitSuite.ok, tests: report.unitSuite.tests, passed: report.unitSuite.passed,
        failed: report.unitSuite.failed, skipped: report.unitSuite.skipped,
      } : null,
      conformance: {
        javascript: jsSummary,
        python: pySummary,
        all: allSummary,
      },
      pendingTotal,
    };
    process.stdout.write(`JSON ${JSON.stringify(summary)}\n`);
  }
  return report.ok ? 0 : 1;
}

const invokedPath = process.argv[1] ? pathToFileURL(path.resolve(process.argv[1])).href : null;
if (invokedPath && invokedPath === import.meta.url) {
  main().then((code) => { process.exitCode = code; }).catch((err) => {
    process.stderr.write(`${err && err.stack ? err.stack : err}\n`);
    process.exitCode = 2;
  });
}
