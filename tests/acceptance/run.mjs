#!/usr/bin/env node
// Single entry point for the calculator acceptance pack.
//
// Runs the JavaScript harness self-tests, validates the fixture suite and
// executes a calculator adapter against every fixture case, property and
// benchmark. The runner uses Node alone; no Python interpreter is involved.
//
//   node run.mjs                       self-tests, validation, engine adapter, smoke example
//   node run.mjs --validate            fixture validation only
//   node run.mjs --no-self-tests       skip the harness self-tests
//   node run.mjs --json report.json    write the merged machine-readable report
//   node run.mjs --suite examples/smoke --adapter examples/smoke-adapter.mjs --no-self-tests

import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import {
  loadSuite, runSuite, pickAdapter, formatSummary, DEFAULT_SUITE_DIR, PACKAGE_ROOT,
} from './js/index.js';

export const VERSION = '1.0.0';
export const TOOL = 'formularly-calculator-acceptance-runner';

const DEFAULT_ADAPTER = path.join(PACKAGE_ROOT, 'js', 'formularly-adapter.mjs');
const SMOKE_SUITE = path.join(PACKAGE_ROOT, 'examples', 'smoke');
const SMOKE_ADAPTER = path.join(PACKAGE_ROOT, 'examples', 'smoke-adapter.mjs');
const TEST_DIR = path.join(PACKAGE_ROOT, 'js', 'test');

export function usage() {
  return `Usage: node run.mjs [options]

Runs the Formularly calculator acceptance pack on Node alone: harness
self-tests, fixture validation, the calculator engine adapter and the small
protocol example suite.

Options:
  --suite <dir>            Fixture directory (default: fixtures)
  --adapter <file>         Calculator adapter module (default: js/formularly-adapter.mjs)
  --adapter-config <file>  JSON file passed to createAdapter(config)
  --self-tests             Run the harness self-tests (default unless --validate)
  --no-self-tests          Skip the harness self-tests
  --validate               Validate the fixture files and print the JSON summary
  --smoke                  Run the examples/smoke demonstration suite
  --no-smoke               Do not run the demonstration suite
  --strict                 Any skipped case, property or benchmark fails the run
  --strict-ops             Unsupported operations fail the run
  --budget-scale <n>       Multiply benchmark budgets by n (default 1)
  --groups <a,b>           Only these fixture groups
  --ids <a,b>              Only matching case, property or benchmark ids
  --no-benchmarks          Skip benchmarks
  --no-properties          Skip properties
  --json <file|->          Write the JSON report to a file, or to stdout with -
  --quiet                  Suppress the text summary
  --verbose                Print the adapter report's detailed summary
  --node <file>            Node executable for the self-test subprocess (default: current node)
  --help                   Show this help
`;
}

function csv(value) {
  return String(value).split(',').map((part) => part.trim()).filter(Boolean);
}

export function parseArgs(argv) {
  const opts = {
    suite: null,
    adapter: null,
    adapterConfig: null,
    selfTests: null,
    validate: false,
    smoke: null,
    strict: false,
    strictOps: false,
    budgetScale: 1,
    runBenchmarks: true,
    runProperties: true,
    groups: [],
    ids: [],
    json: null,
    quiet: false,
    verbose: false,
    node: null,
    help: false,
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    const next = () => {
      if (i + 1 >= argv.length) throw new Error(`Missing value for ${arg}`);
      i += 1;
      return argv[i];
    };
    switch (arg) {
      case '--suite': opts.suite = next(); break;
      case '--adapter': opts.adapter = next(); break;
      case '--adapter-config': opts.adapterConfig = next(); break;
      case '--self-tests': opts.selfTests = true; break;
      case '--no-self-tests': opts.selfTests = false; break;
      case '--validate': opts.validate = true; break;
      case '--smoke': opts.smoke = true; break;
      case '--no-smoke': opts.smoke = false; break;
      case '--strict': opts.strict = true; break;
      case '--strict-ops': opts.strictOps = true; break;
      case '--budget-scale': opts.budgetScale = Number(next()); break;
      case '--groups': opts.groups = csv(next()); break;
      case '--ids': opts.ids = csv(next()); break;
      case '--no-benchmarks': opts.runBenchmarks = false; break;
      case '--no-properties': opts.runProperties = false; break;
      case '--json': opts.json = next(); break;
      case '--quiet': opts.quiet = true; break;
      case '--verbose': opts.verbose = true; break;
      case '--node': opts.node = next(); break;
      case '--help': case '-h': opts.help = true; break;
      default: throw new Error(`Unknown option ${arg}`);
    }
  }
  if (!Number.isFinite(opts.budgetScale) || opts.budgetScale <= 0) {
    throw new Error('--budget-scale must be a positive number');
  }
  return opts;
}

export function parseTapSummary(output) {
  const text = String(output ?? '').replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  const grab = (label) => {
    const match = new RegExp(`^(?:#|\\u2139)\\s*${label}\\s+(\\d+)\\s*$`, 'm').exec(text);
    return match ? Number(match[1]) : null;
  };
  const summary = {
    tests: grab('tests'),
    passed: grab('pass'),
    failed: grab('fail'),
    skipped: grab('skipped'),
  };
  if (summary.tests === null) {
    summary.parseError = 'could not read the node --test totals (expected a "# tests N" or "\\u2139 tests N" line)';
  }
  return summary;
}

export function collectTestFiles(dir = TEST_DIR) {
  return fs.readdirSync(dir)
    .filter((name) => name.endsWith('.test.mjs'))
    .sort()
    .map((name) => path.join(dir, name));
}

function roundMs(ms) {
  return Math.round(ms * 1000) / 1000;
}

export function runSelfTests(options = {}) {
  const node = options.node ?? process.execPath;
  const cwd = options.cwd ?? PACKAGE_ROOT;
  const files = options.files ?? collectTestFiles(options.testDir ?? TEST_DIR);
  const started = performance.now();
  if (!files.length) {
    return {
      ok: false, error: 'no test files found', files: 0, tests: null,
      passed: null, failed: null, skipped: null, durationMs: 0,
      command: [node, '--test'],
    };
  }
  const childEnv = { ...process.env };
  delete childEnv.NODE_TEST_CONTEXT;
  const proc = spawnSync(node, ['--test', '--test-reporter=tap', ...files], {
    cwd,
    env: childEnv,
    encoding: 'utf8',
    maxBuffer: 64 * 1024 * 1024,
  });
  const output = `${proc.stdout ?? ''}${proc.stderr ?? ''}`;
  const parsed = parseTapSummary(output);
  const ok = proc.status === 0 && parsed.tests !== null && (parsed.failed ?? 0) === 0;
  const entry = {
    ok,
    exitCode: proc.status,
    durationMs: roundMs(performance.now() - started),
    command: [node, '--test', '--test-reporter=tap', ...files.map((file) => path.relative(cwd, file))],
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

export function validationReport(suite) {
  const groups = {};
  for (const testCase of suite.cases) groups[testCase.group] = (groups[testCase.group] ?? 0) + 1;
  return {
    ok: suite.validationErrors.length === 0,
    suite: suite.manifest.name,
    version: suite.manifest.version,
    dir: suite.dir,
    errors: suite.validationErrors,
    counts: {
      cases: suite.cases.length,
      properties: suite.properties.length,
      benchmarks: suite.benchmarks.length,
      acceptanceChecks: suite.manifest.acceptanceChecks?.length ?? 0,
      groups,
    },
  };
}

export async function loadAdapter(file, configPath = null) {
  const resolved = path.resolve(file);
  const mod = await import(pathToFileURL(resolved).href);
  let config;
  if (configPath) config = JSON.parse(fs.readFileSync(path.resolve(configPath), 'utf8'));
  const adapter = pickAdapter(mod, config);
  if (!adapter) {
    throw new Error(`Adapter module ${file} does not export an adapter (default export, adapter, createAdapter or invoke)`);
  }
  return adapter;
}

function suiteOptions(options) {
  return {
    strict: options.strict === true,
    strictOps: options.strictOps === true,
    budgetScale: options.budgetScale ?? 1,
    runBenchmarks: options.runBenchmarks !== false,
    runProperties: options.runProperties !== false,
    groups: options.groups ?? [],
    ids: options.ids ?? [],
  };
}

export async function runAdapter(adapter, suite, options = {}, label = 'adapter') {
  return runSuite(adapter, suite, {
    ...suiteOptions(options),
    language: 'javascript',
    adapterName: label,
  });
}

export function summarizeReports(reports) {
  const zero = () => ({ total: 0, passed: 0, failed: 0, skipped: 0, errors: 0 });
  const combined = { cases: zero(), properties: zero(), benchmarks: zero(), totals: zero() };
  for (const report of reports) {
    if (!report || !report.summary) continue;
    for (const key of ['cases', 'properties', 'benchmarks', 'totals']) {
      const source = report.summary[key] ?? {};
      for (const field of ['total', 'passed', 'failed', 'skipped', 'errors']) {
        combined[key][field] += Number(source[field] ?? 0);
      }
    }
  }
  combined.ok = reports.every((report) => report && report.summary && report.summary.ok) &&
    combined.totals.failed === 0 && combined.totals.errors === 0;
  return combined;
}

function reportLine(label, report) {
  const s = report.summary;
  return `  ${label}: ${report.summary.ok ? 'PASS' : 'FAIL'} — ` +
    `cases ${s.cases.passed}/${s.cases.total}, properties ${s.properties.passed}/${s.properties.total}, ` +
    `benchmarks ${s.benchmarks.passed}/${s.benchmarks.total}, total ${s.totals.passed}/${s.totals.total}, ` +
    `${s.totals.failed} failed, ${s.totals.errors} errors, ${s.totals.skipped} skipped`;
}

function failureLines(report, limit = 20) {
  const entries = [
    ...report.results.filter((entry) => entry.status !== 'pass'),
    ...report.properties.filter((entry) => entry.status !== 'pass'),
    ...report.benchmarks.filter((entry) => entry.status !== 'pass'),
  ];
  const lines = entries.slice(0, limit).map((entry) => {
    const detail = (entry.failures ?? [entry.reason ?? '']).join('; ');
    return `    [${entry.status}] ${entry.id}${detail ? `: ${detail}` : ''}`;
  });
  if (entries.length > limit) lines.push(`    ... and ${entries.length - limit} more`);
  return lines;
}

function relativeLabel(file) {
  const rel = path.relative(PACKAGE_ROOT, path.resolve(file));
  return rel && !rel.startsWith('..') ? rel.split(path.sep).join('/') : file;
}

function writeReport(report, jsonTarget) {
  const text = `${JSON.stringify(report, null, 2)}\n`;
  if (jsonTarget && jsonTarget !== '-') fs.writeFileSync(path.resolve(jsonTarget), text);
  return text;
}

export async function main(argv = process.argv.slice(2)) {
  let opts;
  try {
    opts = parseArgs(argv);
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
  const suiteDir = opts.suite ? path.resolve(opts.suite) : DEFAULT_SUITE_DIR;
  const adapterFile = opts.adapter ? path.resolve(opts.adapter) : DEFAULT_ADAPTER;
  const usingDefaultSuite = !opts.suite;
  const usingDefaultAdapter = !opts.adapter;
  const report = {
    tool: TOOL,
    version: VERSION,
    runtime: `node ${process.version}`,
    startedAt,
    suiteDir,
    selfTests: null,
    validation: null,
    adapters: {},
    smoke: null,
  };

  let suite;
  try {
    suite = loadSuite(suiteDir);
  } catch (err) {
    process.stderr.write(`${err.message}\n`);
    return 2;
  }

  if (opts.validate) {
    report.validation = validationReport(suite);
    report.ok = report.validation.ok;
    report.durationMs = roundMs(performance.now() - started);
    const text = `${JSON.stringify(report, null, 2)}\n`;
    if (opts.json && opts.json !== '-') fs.writeFileSync(path.resolve(opts.json), text);
    else process.stdout.write(text);
    return report.ok ? 0 : 1;
  }

  const runSelf = opts.selfTests !== false;
  if (runSelf) report.selfTests = runSelfTests({ node: opts.node ?? process.execPath });

  report.validation = validationReport(suite);
  if (report.validation.ok) {
    const label = relativeLabel(adapterFile);
    try {
      const adapter = await loadAdapter(adapterFile, opts.adapterConfig);
      report.adapters.javascript = {
        ok: true,
        adapter: label,
        report: await runAdapter(adapter, suite, opts, label),
      };
      report.adapters.javascript.ok = report.adapters.javascript.report.summary.ok;
    } catch (err) {
      report.adapters.javascript = { ok: false, adapter: label, error: err && err.message ? err.message : String(err) };
    }
  } else {
    report.adapters.javascript = { ok: false, adapter: relativeLabel(adapterFile), error: 'fixture validation failed' };
  }

  const runSmoke = opts.smoke === true || (opts.smoke === null && usingDefaultSuite && usingDefaultAdapter);
  if (runSmoke) {
    const smokeLabel = relativeLabel(SMOKE_ADAPTER);
    try {
      const smokeSuite = loadSuite(SMOKE_SUITE);
      const smokeAdapter = await loadAdapter(SMOKE_ADAPTER);
      const smokeReport = await runAdapter(smokeAdapter, smokeSuite, opts, smokeLabel);
      report.smoke = { ok: smokeReport.summary.ok, adapter: smokeLabel, report: smokeReport };
    } catch (err) {
      report.smoke = { ok: false, adapter: smokeLabel, error: err && err.message ? err.message : String(err) };
    }
  }

  const reports = [
    report.adapters.javascript?.report,
    report.smoke?.report,
  ].filter(Boolean);
  report.summary = summarizeReports(reports);
  const selfOk = report.selfTests ? report.selfTests.ok : true;
  const validationOk = report.validation.ok;
  const adapterOk = report.adapters.javascript?.ok === true;
  const smokeOk = report.smoke ? report.smoke.ok === true : true;
  report.ok = selfOk && validationOk && adapterOk && smokeOk;
  report.durationMs = roundMs(performance.now() - started);

  if (opts.json === '-') {
    process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
    return report.ok ? 0 : 1;
  }
  writeReport(report, opts.json);

  if (!opts.quiet) {
    const lines = [`Formularly calculator acceptance runner ${VERSION} (node ${process.version})`];
    if (report.selfTests) {
      const st = report.selfTests;
      if (st.ok) {
        lines.push(`  self-tests: PASS — ${st.passed}/${st.tests} tests, ${st.failed ?? 0} failed, ${st.skipped ?? 0} skipped`);
      } else {
        lines.push(`  self-tests: FAIL — ${st.error ?? `${st.passed}/${st.tests} tests, ${st.failed ?? 0} failed`}`);
      }
    }
    const v = report.validation;
    if (v.ok) {
      lines.push(`  fixture validation: PASS — ${v.counts.cases} cases, ${v.counts.properties} properties, ${v.counts.benchmarks} benchmarks, ${v.counts.acceptanceChecks} acceptance checks, 0 errors`);
    } else {
      lines.push(`  fixture validation: FAIL — ${v.errors.length} validation error(s)`);
      for (const error of v.errors.slice(0, 10)) lines.push(`    ${error}`);
    }
    const engine = report.adapters.javascript;
    if (engine?.report) {
      lines.push(reportLine(`javascript adapter "${engine.adapter}"`, engine.report));
      if (!engine.report.summary.ok) lines.push(...failureLines(engine.report));
      if (opts.verbose) lines.push(formatSummary(engine.report));
    } else {
      lines.push(`  javascript adapter "${engine?.adapter ?? ''}": ERROR — ${engine?.error ?? 'did not run'}`);
    }
    if (report.smoke) {
      if (report.smoke.report) {
        lines.push(reportLine(`smoke suite "${report.smoke.adapter}"`, report.smoke.report));
        if (!report.smoke.report.summary.ok) lines.push(...failureLines(report.smoke.report));
      } else {
        lines.push(`  smoke suite "${report.smoke.adapter}": ERROR — ${report.smoke.error ?? 'did not run'}`);
      }
    }
    lines.push(report.ok ? 'RESULT: PASS' : 'RESULT: FAIL');
    process.stdout.write(`${lines.join('\n')}\n`);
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
