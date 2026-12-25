/**
 * Cross-runtime parity check: compares the JavaScript engine with the Python
 * module on the shared fixtures. Skipped when no Python interpreter is found.
 *
 * Run with:  node --test tests/parity.test.mjs
 */

import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import * as S from '../../app/js/core/stoichiometry/index.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const fixture = JSON.parse(readFileSync(path.join(ROOT, 'tests', 'fixtures', 'stoichiometry-parity-cases.json'), 'utf8'));

function findPython() {
  const candidates = process.platform === 'win32' ? ['python', 'py', 'python3'] : ['python3', 'python'];
  for (const cmd of candidates) {
    const probe = spawnSync(cmd, ['--version'], { encoding: 'utf8' });
    if (probe.status === 0) return cmd;
  }
  return null;
}

const pythonCmd = findPython();

const pythonSource = `
import json, sys
sys.path.insert(0, ${JSON.stringify(ROOT)})
from equation_editor import stoichiometry as S
cases = json.loads(sys.stdin.read())
out = {}
out['formulas'] = []
for item in cases['formulas']:
    try:
        p = S.parse_formula(item['input'])
        out['formulas'].append({'ok': True, 'elements': p['elements'], 'charge': p['charge'], 'coefficient': p['coefficient'], 'atom_count': p['atom_count'], 'key': p['key'], 'state': p['state']})
    except Exception as e:
        out['formulas'].append({'ok': False, 'error': type(e).__name__})
out['molar'] = [{'value': S.molar_mass(m['formula'])['value'], 'formatted': S.molar_mass(m['formula'])['formatted']} for m in cases['molarMasses']]
out['balance'] = []
for item in cases['balancing']:
    try:
        r = S.balance_equation(item['input'])
        out['balance'].append({'ok': True, 'coefficients': r['coefficients'], 'equation': r['equation'], 'latex': r['latex']})
    except Exception as e:
        out['balance'].append({'ok': False, 'error': type(e).__name__})
out['parse_eq'] = []
for item in cases['parseEquations']:
    r = S.parse_equation(item['input'])
    out['parse_eq'].append({'equation': r['equation'], 'balanced': r['balanced'], 'coefficients': r['coefficients'], 'conditions': r['conditions']})
out['stoich'] = []
for item in cases['stoichiometry']:
    try:
        r = S.stoichiometry(item['input'])
        out['stoich'].append({'ok': True, 'equation': r['equation'], 'was_balanced': r['was_balanced'], 'value': r['target']['value'], 'formatted': r['target']['formatted'], 'moles': r['target']['moles'], 'unit': r['target']['unit'], 'steps': len(r['steps'])})
    except Exception as e:
        out['stoich'].append({'ok': False, 'error': type(e).__name__})
out['limiting'] = []
for item in cases['limiting']:
    try:
        r = S.limiting_reagent(item['input'])
        out['limiting'].append({'ok': True, 'limiting': r['limiting'], 'tied': r['limiting_tied'], 'value': r['product']['quantity']['value'], 'formatted': r['product']['formatted'], 'excess': [(x['species'], x['formatted']) for x in r['excess']], 'yield_percent': None if r['yield'] is None else r['yield']['percent']})
    except Exception as e:
        out['limiting'].append({'ok': False, 'error': type(e).__name__})
out['convert'] = []
for item in cases['conversions']:
    try:
        r = S.convert_quantity(item['input'])
        out['convert'].append({'ok': True, 'value': r['value'], 'unit': r['unit'], 'formatted': r['formatted'], 'moles': r['moles']})
    except Exception as e:
        out['convert'].append({'ok': False, 'error': type(e).__name__})
out['formatting'] = [S.format_significant(item['value'], item['sigFigs'], trim=bool(item.get('trim'))) for item in cases['formatting']]
print(json.dumps(out))
`;

const cases = {
  formulas: fixture.formulas,
  molarMasses: fixture.molarMasses,
  balancing: fixture.balancing,
  parseEquations: fixture.parseEquations,
  stoichiometry: fixture.stoichiometry,
  limiting: fixture.limiting,
  conversions: fixture.conversions,
  formatting: fixture.formatting,
};

test('JavaScript and Python engines agree on the shared fixture', { skip: pythonCmd ? false : 'no Python interpreter on PATH' }, () => {
  const run = spawnSync(pythonCmd, ['-c', pythonSource], {
    input: JSON.stringify(cases),
    encoding: 'utf8',
    cwd: ROOT,
    env: { ...process.env, PYTHONUTF8: '1' },
    maxBuffer: 32 * 1024 * 1024,
  });
  assert.equal(run.status, 0, run.stderr || 'Python parity process failed');
  const py = JSON.parse(run.stdout);
  const rel = 1e-9;
  const close = (a, b, msg) => {
    const tol = rel * Math.max(1, Math.abs(b));
    assert.ok(Math.abs(a - b) <= tol, `${msg}: js=${a} py=${b}`);
  };

  fixture.formulas.forEach((item, i) => {
    const p = S.parseFormula(item.input);
    const q = py.formulas[i];
    assert.equal(q.ok, true, item.input);
    assert.deepEqual(p.elements, q.elements, item.input);
    assert.equal(p.charge, q.charge, item.input);
    assert.equal(p.coefficient, q.coefficient, item.input);
    assert.equal(p.atomCount, q.atom_count, item.input);
    assert.equal(p.key, q.key, item.input);
    assert.equal(p.state, q.state, item.input);
  });
  fixture.molarMasses.forEach((item, i) => {
    const m = S.molarMass(item.formula);
    close(m.value, py.molar[i].value, item.formula);
    assert.equal(m.formatted, py.molar[i].formatted, item.formula);
  });
  fixture.balancing.forEach((item, i) => {
    const r = S.balanceEquation(item.input);
    const q = py.balance[i];
    assert.equal(q.ok, true, item.input);
    assert.deepEqual(r.coefficients, q.coefficients, item.input);
    assert.equal(r.equation, q.equation, item.input);
    assert.equal(r.latex, q.latex, item.input);
  });
  fixture.parseEquations.forEach((item, i) => {
    const r = S.parseEquation(item.input);
    const q = py.parse_eq[i];
    assert.equal(r.equation, q.equation, item.input);
    assert.equal(r.balanced, q.balanced, item.input);
    assert.deepEqual(r.coefficients, q.coefficients, item.input);
    assert.deepEqual(r.conditions, q.conditions, item.input);
  });
  fixture.stoichiometry.forEach((item, i) => {
    const r = S.stoichiometry(item.input);
    const q = py.stoich[i];
    assert.equal(q.ok, true, JSON.stringify(item.input));
    assert.equal(r.equation, q.equation);
    assert.equal(r.wasBalanced, q.was_balanced);
    close(r.target.value, q.value, JSON.stringify(item.input));
    close(r.target.moles, q.moles, JSON.stringify(item.input));
    assert.equal(r.target.formatted, q.formatted);
    assert.equal(r.target.unit, q.unit);
    assert.equal(r.steps.length, q.steps);
  });
  fixture.limiting.forEach((item, i) => {
    const r = S.limitingReagent(item.input);
    const q = py.limiting[i];
    assert.equal(q.ok, true, JSON.stringify(item.input));
    assert.deepEqual(r.limiting, q.limiting);
    assert.equal(r.limitingTied, q.tied);
    close(r.product.quantity.value, q.value, JSON.stringify(item.input));
    assert.equal(r.product.formatted, q.formatted);
    assert.deepEqual(r.excess.map(x => [x.species, x.formatted]), q.excess);
    if (r.yield === null) assert.equal(q.yield_percent, null);
    else close(r.yield.percent, q.yield_percent, JSON.stringify(item.input));
  });
  fixture.conversions.forEach((item, i) => {
    const r = S.convertQuantity(item.input);
    const q = py.convert[i];
    assert.equal(q.ok, true, JSON.stringify(item.input));
    close(r.value, q.value, JSON.stringify(item.input));
    assert.equal(r.unit, q.unit);
    assert.equal(r.formatted, q.formatted);
    close(r.moles, q.moles, JSON.stringify(item.input));
  });
  fixture.formatting.forEach((item, i) => {
    assert.equal(
      S.formatSignificant(item.value, item.sigFigs, { trim: Boolean(item.trim) }),
      py.formatting[i],
      JSON.stringify(item),
    );
  });
});
