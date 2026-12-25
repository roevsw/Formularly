#!/usr/bin/env node
// Run the calculator and chemistry acceptance packs against the JavaScript engine.
//
// Calculator pack: 407 cases, 17 properties and 9 benchmarks through
// tests/acceptance. Chemistry pack: the conformance cases (165 Python and
// 175 JavaScript case definitions) through the Node adapter. Each pack's
// harness self-tests run first. A pack is picked from its Node entry point;
// the script fails when any pack fails, reports a failing or pending case,
// or has no entry point at all.
import { existsSync, readdirSync } from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { parseArgs } from 'node:util';
import { fileURLToPath } from 'node:url';
import { ROOT } from './common.mjs';

function globTestFiles(folder) {
  if (!existsSync(folder)) return [];
  return readdirSync(folder)
    .filter((name) => name.endsWith('.test.mjs'))
    .sort()
    .map((name) => path.join(folder, name));
}

function runNode(args, cwd) {
  const result = spawnSync(process.execPath, args, { cwd, stdio: 'inherit' });
  return result.status === null ? 1 : result.status;
}

function runNodeCapture(args, cwd) {
  const result = spawnSync(process.execPath, args, { cwd, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 });
  return { status: result.status === null ? 1 : result.status, stdout: result.stdout || '', stderr: result.stderr || '' };
}

export function calculatorRunner(root) {
  const pack = path.join(root, 'tests', 'acceptance');
  const candidates = ['run.mjs', path.join('bin', 'run-acceptance.mjs')];
  for (const candidate of candidates) {
    const file = path.join(pack, candidate);
    if (!existsSync(file)) continue;
    const args = [path.relative(root, file).split(path.sep).join('/')];
    if (candidate === 'run.mjs') {
      args.push('--strict');
    } else {
      const adapter = path.join(pack, 'js', 'formularly-adapter.mjs');
      if (existsSync(adapter)) {
        args.push('--adapter', 'tests/acceptance/js/formularly-adapter.mjs', '--strict');
      } else {
        args.push('--validate');
      }
    }
    return { file, args };
  }
  return null;
}

export function chemistryRunner(root) {
  const pack = path.join(root, 'tests', 'chemistry_acceptance');
  const candidates = [
    path.join('scripts', 'run_acceptance.mjs'),
    'run.mjs',
    path.join('bin', 'run-acceptance.mjs'),
    path.join('scripts', 'report.mjs'),
  ];
  for (const candidate of candidates) {
    const file = path.join(pack, candidate);
    if (existsSync(file)) {
      const args = [path.relative(root, file).split(path.sep).join('/')];
      if (candidate.endsWith('report.mjs')) args.push('--json');
      else args.push('--strict');
      return { file, args, report: candidate.endsWith('report.mjs') };
    }
  }
  return null;
}

export function runCalculatorPack(root) {
  console.log('== Calculator acceptance pack');
  const runner = calculatorRunner(root);
  if (!runner) return { ok: false, message: 'no calculator acceptance entry point found (tests/acceptance/run.mjs or tests/acceptance/bin/run-acceptance.mjs)' };
  const runsSelfTests = runner.args[0] === 'tests/acceptance/run.mjs';
  const tests = globTestFiles(path.join(root, 'tests', 'acceptance', 'js', 'test'));
  if (!runsSelfTests && tests.length) {
    console.log(`-- harness self-tests (${tests.length} files)`);
    const status = runNode(['--test', ...tests.map((file) => path.relative(root, file).split(path.sep).join('/'))], root);
    if (status !== 0) return { ok: false, message: 'calculator harness self-tests failed' };
  }
  console.log(`-- ${runner.args.join(' ')}`);
  const status = runNode(runner.args, root);
  if (status !== 0) return { ok: false, message: `calculator acceptance exited with ${status}` };
  return { ok: true, message: 'calculator acceptance passed' };
}

export function runChemistryPack(root) {
  console.log('== Chemistry acceptance pack');
  const runner = chemistryRunner(root);
  if (!runner) return { ok: false, message: 'no chemistry acceptance entry point found under tests/chemistry_acceptance' };
  const tests = globTestFiles(path.join(root, 'tests', 'chemistry_acceptance', 'tests', 'js'));
  if (runner.report && tests.length) {
    console.log(`-- harness self-tests (${tests.length} files)`);
    const status = runNode(['--test', ...tests.map((file) => path.relative(root, file).split(path.sep).join('/'))], root);
    if (status !== 0) return { ok: false, message: 'chemistry harness self-tests failed' };
  }
  console.log(`-- ${runner.args.join(' ')}`);
  if (!runner.report) {
    const status = runNode(runner.args, root);
    if (status !== 0) return { ok: false, message: `chemistry acceptance exited with ${status}` };
    return { ok: true, message: 'chemistry acceptance passed' };
  }
  const result = runNodeCapture(runner.args, root);
  const lines = result.stdout.trim().split('\n');
  let summary = null;
  for (let index = lines.length - 1; index >= 0; index -= 1) {
    try {
      const parsed = JSON.parse(lines[index]);
      if (parsed && parsed.summary) {
        summary = parsed;
        break;
      }
    } catch {
      /* not the JSON report line */
    }
  }
  if (!summary) {
    return { ok: false, message: `chemistry report produced no JSON summary (exit ${result.status})` };
  }
  const counts = summary.summary;
  console.log(
    `chemistry conformance: ${counts.pass}/${counts.total} passed, ${counts.fail} failed, ${counts.pending} pending, ${counts.xfail} xfail`
  );
  if (result.status !== 0 || counts.fail > 0 || counts.pending > 0 || counts.xpass > 0) {
    return { ok: false, message: 'chemistry conformance has failures or pending cases' };
  }
  return { ok: true, message: 'chemistry acceptance passed' };
}

export function main(argv = process.argv.slice(2)) {
  const { values } = parseArgs({
    args: argv,
    options: {
      root: { type: 'string', default: ROOT },
      pack: { type: 'string', default: 'all' },
      help: { type: 'boolean', default: false },
    },
  });
  if (values.help) {
    console.log('Usage: node scripts/ci/run_acceptance.mjs [--root DIR] [--pack all|calculator|chemistry]');
    return 0;
  }
  const root = path.resolve(values.root);
  const results = [];
  if (values.pack === 'all' || values.pack === 'calculator') results.push(runCalculatorPack(root));
  if (values.pack === 'all' || values.pack === 'chemistry') results.push(runChemistryPack(root));
  let failed = false;
  for (const result of results) {
    if (result.ok) console.log(`OK: ${result.message}`);
    else {
      console.log(`FAIL: ${result.message}`);
      failed = true;
    }
  }
  return failed ? 1 : 0;
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  process.exitCode = main();
}
