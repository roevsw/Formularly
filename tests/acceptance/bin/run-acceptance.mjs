#!/usr/bin/env node
// Command line runner for the calculator acceptance suite.
//
//   node bin/run-acceptance.mjs --adapter ./my-adapter.mjs
//   node bin/run-acceptance.mjs --validate
//   node bin/run-acceptance.mjs --adapter ./my-adapter.mjs --json report.json

import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import {
  loadSuite, runSuite, formatSummary, pickAdapter, DEFAULT_SUITE_DIR,
} from '../js/index.js';

function usage() {
  return `Usage: node bin/run-acceptance.mjs [options]

Options:
  --adapter <file>        ES module exporting an adapter (default export, adapter,
                          createAdapter, or a module with an invoke function)
  --adapter-config <file> JSON file passed to createAdapter(config)
  --suite <dir>           Fixture directory (default: fixtures)
  --groups <list>         Comma-separated fixture groups to run
  --ids <list>            Comma-separated id prefixes to run
  --strict                Fail when any case, property or benchmark is skipped
  --strict-ops            Fail when an adapter reports unsupported_operation
  --budget-scale <n>      Multiply benchmark budgets by n (default 1)
  --no-benchmarks         Skip benchmarks
  --no-properties         Skip properties
  --validate              Validate fixtures only and print a JSON summary
  --list                  List fixture, property and benchmark ids
  --json <file|->         Write the JSON report to a file, or to stdout with -
  --quiet                 Suppress the human-readable summary
  --help                  Show this help
`;
}

function parseArgs(argv) {
  const opts = {
    adapter: null, adapterConfig: null, suite: null, groups: [], ids: [], strict: false,
    strictOps: false, budgetScale: 1, runBenchmarks: true, runProperties: true,
    validate: false, list: false, json: null, quiet: false, help: false,
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    const next = () => {
      if (i + 1 >= argv.length) throw new Error(`Missing value for ${arg}`);
      i += 1;
      return argv[i];
    };
    switch (arg) {
      case '--adapter': opts.adapter = next(); break;
      case '--adapter-config': opts.adapterConfig = next(); break;
      case '--suite': opts.suite = next(); break;
      case '--groups': opts.groups = next().split(',').map((s) => s.trim()).filter(Boolean); break;
      case '--ids': opts.ids = next().split(',').map((s) => s.trim()).filter(Boolean); break;
      case '--strict': opts.strict = true; break;
      case '--strict-ops': opts.strictOps = true; break;
      case '--budget-scale': opts.budgetScale = Number(next()); break;
      case '--no-benchmarks': opts.runBenchmarks = false; break;
      case '--no-properties': opts.runProperties = false; break;
      case '--validate': opts.validate = true; break;
      case '--list': opts.list = true; break;
      case '--json': opts.json = next(); break;
      case '--quiet': opts.quiet = true; break;
      case '--help': case '-h': opts.help = true; break;
      default: throw new Error(`Unknown option ${arg}`);
    }
  }
  if (!Number.isFinite(opts.budgetScale) || opts.budgetScale <= 0) throw new Error('--budget-scale must be a positive number');
  return opts;
}

function validationReport(suite) {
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
      groups,
      acceptanceChecks: suite.manifest.acceptanceChecks?.length ?? 0,
    },
  };
}

async function loadAdapterFromFile(file, configPath) {
  const resolved = path.resolve(file);
  const mod = await import(pathToFileURL(resolved).href);
  let config;
  if (configPath) config = JSON.parse(fs.readFileSync(path.resolve(configPath), 'utf8'));
  const adapter = pickAdapter(mod, config);
  if (!adapter) throw new Error(`Adapter module ${file} does not export an adapter (default export, adapter, createAdapter or invoke)`);
  return adapter;
}

async function main() {
  let opts;
  try {
    opts = parseArgs(process.argv.slice(2));
  } catch (err) {
    process.stderr.write(`${err.message}\n\n${usage()}`);
    return 2;
  }
  if (opts.help) {
    process.stdout.write(usage());
    return 0;
  }
  let suite;
  try {
    suite = loadSuite(opts.suite ? path.resolve(opts.suite) : DEFAULT_SUITE_DIR);
  } catch (err) {
    process.stderr.write(`${err.message}\n`);
    return 2;
  }
  if (opts.validate) {
    const report = validationReport(suite);
    const text = JSON.stringify(report, null, 2);
    if (opts.json && opts.json !== '-') fs.writeFileSync(path.resolve(opts.json), `${text}\n`);
    else process.stdout.write(`${text}\n`);
    return report.ok ? 0 : 1;
  }
  if (opts.list) {
    const data = {
      cases: suite.cases.map((c) => ({ id: c.id, group: c.group, op: c.op })),
      properties: suite.properties.map((p) => ({ id: p.id, kind: p.kind })),
      benchmarks: suite.benchmarks.map((b) => ({ id: b.id, op: b.op, budgetMs: b.budgetMs })),
    };
    process.stdout.write(`${JSON.stringify(data, null, 2)}\n`);
    return 0;
  }
  if (!opts.adapter) {
    process.stderr.write(`--adapter is required unless --validate, --list or --help is used\n\n${usage()}`);
    return 2;
  }
  if (suite.validationErrors.length) {
    process.stderr.write(`Suite validation failed:\n${suite.validationErrors.slice(0, 20).join('\n')}\n`);
    return 2;
  }
  let adapter;
  try {
    adapter = await loadAdapterFromFile(opts.adapter, opts.adapterConfig);
  } catch (err) {
    process.stderr.write(`Cannot load adapter: ${err.message}\n`);
    return 2;
  }
  const report = await runSuite(adapter, suite, {
    language: 'javascript',
    adapterName: opts.adapter,
    groups: opts.groups,
    ids: opts.ids,
    strict: opts.strict,
    strictOps: opts.strictOps,
    budgetScale: opts.budgetScale,
    runBenchmarks: opts.runBenchmarks,
    runProperties: opts.runProperties,
  });
  if (opts.json === '-') {
    process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
  } else {
    if (opts.json) fs.writeFileSync(path.resolve(opts.json), `${JSON.stringify(report, null, 2)}\n`);
    if (!opts.quiet) process.stdout.write(`${formatSummary(report)}\n`);
  }
  return report.summary.ok ? 0 : 1;
}

main().then((code) => { process.exitCode = code; }).catch((err) => {
  process.stderr.write(`${err && err.stack ? err.stack : err}\n`);
  process.exitCode = 2;
});
