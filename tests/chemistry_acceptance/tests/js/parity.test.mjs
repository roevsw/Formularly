import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import * as O from '../../src/oracle.js';
import { findRepoRoot } from '../../src/adapters.js';
import { BALANCER_EQUATIONS, buildOracleRequests } from '../../src/parity-requests.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PACK = path.resolve(HERE, '../..');
const ORACLE_PY = path.join(PACK, 'src', 'oracle.py');
const REFERENCE = JSON.parse(
  fs.readFileSync(path.join(PACK, 'acceptance', 'parity-reference.json'), 'utf8'),
);

function pythonCommand() {
  if (process.env.PYTHON) return process.env.PYTHON;
  return process.platform === 'win32' ? 'python' : 'python3';
}

// Optional live cross-check against a Python interpreter. The recorded
// reference in acceptance/parity-reference.json is always verified; setting
// FORMULARLY_LIVE_PYTHON_PARITY=1 additionally runs the Python oracle now.
function livePythonEnabled() {
  return process.env.FORMULARLY_LIVE_PYTHON_PARITY === '1';
}

function runJsRequest(req) {
  try {
    return { ok: true, value: O.runOp(req) };
  } catch (err) {
    return { ok: false, error: err.message };
  }
}

function compareValues(a, b, where) {
  if (typeof a === 'number' && typeof b === 'number') {
    const diff = Math.abs(a - b);
    const scale = Math.max(1, Math.abs(a), Math.abs(b));
    assert.ok(diff <= 1e-9 * scale, `${where}: ${a} vs ${b}`);
    return;
  }
  if (Array.isArray(a) && Array.isArray(b)) {
    assert.equal(a.length, b.length, `${where}: array length`);
    a.forEach((v, i) => compareValues(v, b[i], `${where}[${i}]`));
    return;
  }
  if (a && b && typeof a === 'object' && typeof b === 'object') {
    const ka = Object.keys(a).sort();
    const kb = Object.keys(b).sort();
    assert.deepEqual(ka, kb, `${where}: keys`);
    for (const k of ka) compareValues(a[k], b[k], `${where}.${k}`);
    return;
  }
  assert.deepEqual(a, b, where);
}

test('JavaScript oracle reproduces the recorded Python oracle reference across the corpus and operations', (t) => {
  const requests = buildOracleRequests();
  assert.equal(REFERENCE.format, 1);
  assert.equal(REFERENCE.counts.oracleRequests, requests.length);
  assert.equal(REFERENCE.results.length, requests.length);
  let compared = 0;
  requests.forEach((req, idx) => {
    const jsResult = runJsRequest(req);
    const ref = REFERENCE.results[idx];
    assert.equal(Boolean(ref.ok), jsResult.ok, `${req.op} ${JSON.stringify(req)} ok flag (reference error: ${ref.error || ''})`);
    if (jsResult.ok) {
      compareValues(jsResult.value, ref.value, `${req.op} ${JSON.stringify(req)}`);
      compared++;
    }
  });
  assert.ok(compared > 900, `only ${compared} requests compared`);

  if (!livePythonEnabled()) return;
  const py = spawnSync(pythonCommand(), [ORACLE_PY, '--batch'], {
    input: JSON.stringify(requests),
    encoding: 'utf8',
    maxBuffer: 64 * 1024 * 1024,
  });
  if (py.error && py.error.code === 'ENOENT') {
    t.diagnostic('Python interpreter not found; the recorded reference was verified');
    return;
  }
  assert.equal(py.status, 0, py.stderr);
  const pyResults = JSON.parse(py.stdout);
  assert.equal(pyResults.length, requests.length);
  requests.forEach((req, idx) => {
    const jsResult = runJsRequest(req);
    const pr = pyResults[idx];
    assert.equal(pr.ok, jsResult.ok, `${req.op} ${JSON.stringify(req)} ok flag (py error: ${pr.error || ''})`);
    if (jsResult.ok) compareValues(jsResult.value, pr.value, `${req.op} ${JSON.stringify(req)}`);
  });
});

test('production JS balancer reproduces the recorded Python balancer reference', async (t) => {
  const referenceEquations = REFERENCE.balancer.equations;
  assert.deepEqual(referenceEquations, BALANCER_EQUATIONS);
  assert.equal(referenceEquations.length, 20);

  const root = findRepoRoot();
  if (!root) {
    t.diagnostic('application repository not found');
    return;
  }
  const chemPath = path.join(root, 'app', 'js', 'core', 'chemistry.js');
  if (!fs.existsSync(chemPath)) {
    t.diagnostic('app/js/core/chemistry.js not found');
    return;
  }
  const C = await import(pathToFileURL(chemPath).href);

  for (const eq of referenceEquations) {
    const ref = REFERENCE.balancer.results[eq];
    assert.ok(ref && !ref.error, `reference result for ${eq}: ${ref?.error ?? 'missing'}`);
    const js = C.balanceChemicalEquation(eq);
    assert.equal(js.verified, true, `JS verification failed: ${eq}`);
    assert.deepEqual(js.coefficients, ref.coefs, `coefficients differ from reference: ${eq}`);
    assert.equal(js.equation, ref.equation, `equation text differs from reference: ${eq}`);
    // Independent oracle conservation check.
    assert.equal(O.checkConservation(js.equation).balanced, true, `oracle conservation: ${eq}`);
  }

  if (!livePythonEnabled()) return;
  const script = [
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
  const py = spawnSync(pythonCommand(), ['-c', script], {
    input: JSON.stringify(referenceEquations), encoding: 'utf8', cwd: root,
  });
  if (py.error && py.error.code === 'ENOENT') {
    t.diagnostic('Python interpreter not found; the recorded reference was verified');
    return;
  }
  if (py.status !== 0) {
    t.diagnostic('Python balancer not available; the recorded reference was verified');
    return;
  }
  const pyOut = JSON.parse(py.stdout);
  for (const eq of referenceEquations) {
    const js = C.balanceChemicalEquation(eq);
    assert.equal(pyOut[eq].verified, true, `Python verification failed: ${eq}`);
    assert.deepEqual(js.coefficients, pyOut[eq].coefs, `coefficients differ: ${eq}`);
    assert.equal(js.equation, pyOut[eq].equation, `equation text differs: ${eq}`);
  }
});

test('mhchem caret-charge cases are covered strictly', () => {
  const cases = JSON.parse(fs.readFileSync(path.join(PACK, 'acceptance', 'cases.json'), 'utf8')).cases;
  const carets = cases.filter(c => typeof c.input?.formula === 'string' && c.input.formula.includes('^-'));
  assert.ok(carets.length >= 4, `only ${carets.length} caret-charge cases`);
  assert.ok(carets.every(c => !c.knownFault && !(c.knownFaultLanguages || []).length));
  assert.equal(O.parseFormula('MnO4^-').charge, -1);
  assert.equal(O.parseFormula('O2^-').charge, -1);
  assert.equal(O.parseFormula('SO4^2-').charge, -2);
});
