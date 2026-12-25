#!/usr/bin/env node
// Regenerates acceptance/parity-reference.json.
//
// The JavaScript acceptance tests run without a Python interpreter. They
// compare the JavaScript oracle and balancer against the recorded output of
// the reference Python oracle (src/oracle.py --batch) and the former Python
// balancer (equation_editor.chemistry.balance_equation). Run this script
// with a Python 3 interpreter available whenever those reference
// implementations change:
//
//   node scripts/build_parity_reference.mjs
//   PYTHON=/usr/bin/python3 node scripts/build_parity_reference.mjs
//   FORMULARLY_ROOT=/path/to/tree node scripts/build_parity_reference.mjs
//
// The generated file stores the results for the requests produced by
// src/parity-requests.js; the request list itself stays in code.

import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';

import { PACK_ROOT, BALANCER_EQUATIONS, buildOracleRequests } from '../src/parity-requests.js';

function findRepoRoot() {
  if (process.env.FORMULARLY_ROOT) return path.resolve(process.env.FORMULARLY_ROOT);
  let dir = PACK_ROOT;
  for (let i = 0; i < 10; i += 1) {
    if (fs.existsSync(path.join(dir, 'app', 'js', 'core', 'chemistry.js'))) return dir;
    const parent = path.dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  return null;
}

function pythonCommand() {
  if (process.env.PYTHON) return process.env.PYTHON;
  return process.platform === 'win32' ? 'python' : 'python3';
}

function runPython(args, input, cwd) {
  const proc = spawnSync(pythonCommand(), args, {
    input,
    cwd,
    encoding: 'utf8',
    maxBuffer: 64 * 1024 * 1024,
  });
  if (proc.error) throw new Error(`cannot start ${pythonCommand()}: ${proc.error.message}`);
  if (proc.status !== 0) throw new Error(proc.stderr || `python exited with ${proc.status}`);
  return JSON.parse(proc.stdout);
}

const BALANCER_SCRIPT = [
  'import json, sys',
  'from equation_editor import chemistry as C',
  'eqs = json.load(sys.stdin)',
  'out = {}',
  'for e in eqs:',
  '    try:',
  '        r = C.balance_equation(e)',
  "        out[e] = {'coefs': r['coefficients'], 'equation': r['equation'], 'verified': r['verified']}",
  '    except Exception as exc:',
  "        out[e] = {'error': str(exc)}",
  'print(json.dumps(out))',
].join('\n');

function main() {
  const repoRoot = findRepoRoot();
  if (!repoRoot) throw new Error('repository root with app/js/core/chemistry.js not found');
  const oracle = path.join(PACK_ROOT, 'src', 'oracle.py');
  if (!fs.existsSync(oracle)) throw new Error(`missing ${oracle}`);

  const requests = buildOracleRequests();
  const results = runPython([oracle, '--batch'], JSON.stringify(requests), PACK_ROOT);
  if (!Array.isArray(results) || results.length !== requests.length) {
    throw new Error(`oracle returned ${Array.isArray(results) ? results.length : 'no'} results for ${requests.length} requests`);
  }
  const balancer = runPython(['-c', BALANCER_SCRIPT], JSON.stringify(BALANCER_EQUATIONS), repoRoot);
  for (const equation of BALANCER_EQUATIONS) {
    if (!balancer[equation] || balancer[equation].error) {
      throw new Error(`balancer failed for ${equation}: ${balancer[equation]?.error ?? 'no result'}`);
    }
  }

  const reference = {
    format: 1,
    description: 'Recorded output of the reference Python oracle and balancer for the requests in src/parity-requests.js; the JavaScript oracle and balancer must reproduce these values without Python.',
    source: {
      oracle: 'src/oracle.py --batch',
      balancer: 'equation_editor.chemistry.balance_equation',
      requests: 'src/parity-requests.js',
    },
    counts: {
      oracleRequests: requests.length,
      balancerEquations: BALANCER_EQUATIONS.length,
    },
    results,
    balancer: {
      equations: BALANCER_EQUATIONS,
      results: balancer,
    },
  };
  const target = path.join(PACK_ROOT, 'acceptance', 'parity-reference.json');
  fs.writeFileSync(target, `${JSON.stringify(reference)}\n`);
  process.stdout.write(`wrote ${path.relative(process.cwd(), target)}: ${requests.length} oracle results, ${BALANCER_EQUATIONS.length} balancer equations\n`);
}

try {
  main();
} catch (err) {
  process.stderr.write(`${err && err.message ? err.message : err}\n`);
  process.exitCode = 1;
}
