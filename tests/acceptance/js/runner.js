// Suite, property and benchmark runner plus the machine-readable report format.

import { invokeAdapter, PROTOCOL_VERSION } from './adapter.js';
import { matchExpectation, matchError } from './compare.js';
import { runProperty } from './properties.js';

function clock() {
  if (typeof performance !== 'undefined' && typeof performance.now === 'function') return performance.now();
  return Date.now();
}

function roundMs(value) {
  return Math.round(value * 1000) / 1000;
}

function mergeOptions(defaults, own) {
  return { ...(defaults?.options ?? {}), ...(own ?? {}) };
}

function matchesFilter(testCase, options) {
  const groups = options.groups && options.groups.length ? options.groups : null;
  if (groups && !groups.includes(testCase.group) && !groups.includes(testCase.file)) return false;
  const ids = options.ids && options.ids.length ? options.ids : null;
  if (ids && !ids.some((prefix) => testCase.id === prefix || testCase.id.startsWith(prefix))) return false;
  return true;
}

export async function runCase(adapter, testCase, defaults = {}, options = {}) {
  const started = clock();
  const request = {
    id: testCase.id,
    op: testCase.op,
    input: testCase.input ?? null,
    options: mergeOptions(defaults, testCase.options),
  };
  const base = { id: testCase.id, group: testCase.group ?? '', op: testCase.op };
  let outcome;
  try {
    outcome = await invokeAdapter(adapter, request);
  } catch (err) {
    return { ...base, status: 'error', durationMs: roundMs(clock() - started), failures: [`runner error: ${err && err.message ? err.message : String(err)}`] };
  }
  const durationMs = roundMs(clock() - started);
  if (outcome.protocolError) {
    return { ...base, status: 'error', durationMs, failures: [`protocol error: ${outcome.protocolError}`] };
  }
  if (outcome.threw) {
    return { ...base, status: 'error', durationMs, failures: [`adapter threw: ${outcome.message}`] };
  }
  if (testCase.expectError) {
    const matched = matchError(outcome.response, testCase.expectError);
    if (matched.pass) return { ...base, status: 'pass', durationMs };
    return { ...base, status: 'fail', durationMs, failures: matched.failures };
  }
  const matched = matchExpectation(outcome.response, testCase.expect, options);
  if (matched.pass) return { ...base, status: 'pass', durationMs };
  return { ...base, status: 'fail', durationMs, failures: matched.failures };
}

function summarizeEntries(entries) {
  const summary = { total: entries.length, passed: 0, failed: 0, skipped: 0, errors: 0 };
  for (const entry of entries) {
    if (entry.status === 'pass') summary.passed += 1;
    else if (entry.status === 'fail') summary.failed += 1;
    else if (entry.status === 'skip') summary.skipped += 1;
    else summary.errors += 1;
  }
  return summary;
}

function median(values) {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 === 1 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

export async function runBenchmark(adapter, spec, defaults = {}, options = {}) {
  const started = clock();
  const budgetScale = options.budgetScale ?? 1;
  const scaledBudgetMs = spec.budgetMs * budgetScale;
  const runs = spec.runs ?? 3;
  const warmup = spec.warmup ?? 1;
  const base = { id: spec.id, op: spec.op, runs, budgetMs: spec.budgetMs, scaledBudgetMs: roundMs(scaledBudgetMs) };
  const request = { id: spec.id, op: spec.op, input: spec.input ?? null, options: mergeOptions(defaults, spec.options) };
  const unsupported = (response) => response && response.ok === false && response.error && response.error.code === 'unsupported_operation';

  for (let i = 0; i < warmup; i += 1) {
    const outcome = await invokeAdapter(adapter, request);
    if (outcome.protocolError) return { ...base, status: 'error', verified: false, failures: [`protocol error during warmup: ${outcome.protocolError}`], durationMs: roundMs(clock() - started) };
    if (outcome.threw) return { ...base, status: 'error', verified: false, failures: [`adapter threw during warmup: ${outcome.message}`], durationMs: roundMs(clock() - started) };
    if (outcome.response.ok === false) {
      if (unsupported(outcome.response)) {
        return { ...base, status: 'skip', verified: false, reason: `adapter does not support ${spec.op}`, durationMs: roundMs(clock() - started) };
      }
      return { ...base, status: 'fail', verified: false, failures: [`warmup error ${outcome.response.error?.code}: ${outcome.response.error?.message}`], durationMs: roundMs(clock() - started) };
    }
  }

  const durations = [];
  for (let i = 0; i < runs; i += 1) {
    const t0 = clock();
    const outcome = await invokeAdapter(adapter, request);
    const elapsed = clock() - t0;
    if (outcome.protocolError) return { ...base, status: 'error', verified: false, failures: [`protocol error on run ${i + 1}: ${outcome.protocolError}`], durationMs: roundMs(clock() - started) };
    if (outcome.threw) return { ...base, status: 'error', verified: false, failures: [`adapter threw on run ${i + 1}: ${outcome.message}`], durationMs: roundMs(clock() - started) };
    if (outcome.response.ok === false) {
      if (unsupported(outcome.response)) return { ...base, status: 'skip', verified: false, reason: `adapter does not support ${spec.op}`, durationMs: roundMs(clock() - started) };
      return { ...base, status: 'fail', verified: false, failures: [`run ${i + 1} returned error ${outcome.response.error?.code}: ${outcome.response.error?.message}`], durationMs: roundMs(clock() - started) };
    }
    const verified = matchExpectation(outcome.response, spec.verify, options);
    if (!verified.pass) {
      return {
        ...base, status: 'fail', verified: false,
        failures: verified.failures,
        durationsMs: durations.map(roundMs),
        durationMs: roundMs(clock() - started),
      };
    }
    durations.push(elapsed);
  }
  const med = median(durations);
  const entry = {
    ...base,
    status: 'pass',
    verified: true,
    durationsMs: durations.map(roundMs),
    medianMs: roundMs(med),
    minMs: roundMs(Math.min(...durations)),
    maxMs: roundMs(Math.max(...durations)),
    durationMs: roundMs(clock() - started),
  };
  if (med > scaledBudgetMs) {
    entry.status = 'fail';
    entry.failures = [`median ${roundMs(med)} ms exceeds budget ${roundMs(scaledBudgetMs)} ms (scale ${budgetScale})`];
  }
  return entry;
}

export async function runSuite(adapter, suite, options = {}) {
  if (!suite || !suite.manifest) throw new Error('runSuite requires a loaded suite');
  const validationErrors = suite.validationErrors ?? [];
  if (validationErrors.length) throw new Error(`Suite validation failed:\n${validationErrors.slice(0, 20).join('\n')}`);
  const startedAt = new Date().toISOString();
  const started = clock();
  const defaults = suite.manifest.defaults ?? {};
  const strict = options.strict === true;
  const strictOps = options.strictOps === true;
  const budgetScale = options.budgetScale ?? 1;
  const cases = (suite.cases ?? []).filter((testCase) => matchesFilter(testCase, options));
  const results = [];
  for (const testCase of cases) {
    results.push(await runCase(adapter, testCase, defaults, options));
  }

  const properties = [];
  if (options.runProperties !== false) {
    for (const spec of suite.properties ?? []) {
      if (options.ids && options.ids.length && !options.ids.some((prefix) => spec.id === prefix || spec.id.startsWith(prefix))) continue;
      if (!matchesFilter({ ...spec, group: 'properties', file: 'properties' }, { ...options, groups: options.groups && options.groups.length ? options.groups : null })) continue;
      const entry = await runProperty(adapter, spec);
      if (entry.status === 'skip' && (strict || strictOps)) {
        entry.status = 'fail';
        entry.failures = [`unsupported operation in property: ${entry.reason ?? 'skipped'}`];
      }
      properties.push(entry);
    }
  }

  const benchmarks = [];
  if (options.runBenchmarks !== false) {
    const groupFilter = options.groups && options.groups.length ? options.groups : null;
    for (const spec of suite.benchmarks ?? []) {
      if (groupFilter && !groupFilter.includes('benchmarks') && !groupFilter.includes('benchmarks.json')) continue;
      if (options.ids && options.ids.length && !options.ids.some((prefix) => spec.id === prefix || spec.id.startsWith(prefix))) continue;
      const entry = await runBenchmark(adapter, spec, defaults, options);
      if (entry.status === 'skip' && (strict || strictOps)) {
        entry.status = 'fail';
        entry.failures = [`unsupported operation in benchmark: ${entry.reason ?? 'skipped'}`];
      }
      benchmarks.push(entry);
    }
  }

  const caseSummary = summarizeEntries(results);
  const propertySummary = summarizeEntries(properties);
  const benchmarkSummary = summarizeEntries(benchmarks);
  const totals = {
    total: caseSummary.total + propertySummary.total + benchmarkSummary.total,
    passed: caseSummary.passed + propertySummary.passed + benchmarkSummary.passed,
    failed: caseSummary.failed + propertySummary.failed + benchmarkSummary.failed,
    skipped: caseSummary.skipped + propertySummary.skipped + benchmarkSummary.skipped,
    errors: caseSummary.errors + propertySummary.errors + benchmarkSummary.errors,
  };
  const ok = totals.failed === 0 && totals.errors === 0 && (!strict || totals.skipped === 0);
  return {
    suite: suite.manifest.name,
    version: suite.manifest.version,
    language: options.language ?? 'javascript',
    adapter: options.adapterName ?? 'anonymous',
    protocolVersion: PROTOCOL_VERSION,
    startedAt,
    durationMs: roundMs(clock() - started),
    options: {
      strict, strictOps, budgetScale,
      runBenchmarks: options.runBenchmarks !== false,
      runProperties: options.runProperties !== false,
      groups: options.groups ?? [],
      ids: options.ids ?? [],
    },
    summary: {
      ok,
      cases: caseSummary,
      properties: propertySummary,
      benchmarks: benchmarkSummary,
      totals,
    },
    results,
    properties,
    benchmarks,
  };
}

export function formatSummary(report) {
  const lines = [];
  lines.push(`Acceptance report — ${report.language} adapter "${report.adapter}"`);
  lines.push(`Suite: ${report.suite} ${report.version} (${report.durationMs} ms)`);
  const { cases, properties, benchmarks, totals } = report.summary;
  lines.push(`Cases: ${cases.passed}/${cases.total} passed, ${cases.failed} failed, ${cases.errors} errors, ${cases.skipped} skipped`);
  lines.push(`Properties: ${properties.passed}/${properties.total} passed, ${properties.failed} failed, ${properties.errors} errors, ${properties.skipped} skipped`);
  lines.push(`Benchmarks: ${benchmarks.passed}/${benchmarks.total} passed, ${benchmarks.failed} failed, ${benchmarks.errors} errors, ${benchmarks.skipped} skipped`);
  lines.push(`Total: ${totals.passed}/${totals.total} passed, ${totals.failed} failed, ${totals.errors} errors, ${totals.skipped} skipped`);
  const failures = [
    ...report.results.filter((r) => r.status !== 'pass').map((r) => `  [${r.status}] ${r.id}: ${(r.failures ?? []).join('; ')}`),
    ...report.properties.filter((r) => r.status !== 'pass').map((r) => `  [${r.status}] ${r.id}: ${(r.failures ?? [r.reason ?? '']).join('; ')}`),
    ...report.benchmarks.filter((r) => r.status !== 'pass').map((r) => `  [${r.status}] ${r.id}: ${(r.failures ?? [r.reason ?? '']).join('; ')}`),
  ];
  if (failures.length) {
    lines.push('Non-passing entries:');
    lines.push(...failures.slice(0, 80));
    if (failures.length > 80) lines.push(`  ... and ${failures.length - 80} more`);
  }
  lines.push(report.summary.ok ? 'RESULT: PASS' : 'RESULT: FAIL');
  return lines.join('\n');
}
