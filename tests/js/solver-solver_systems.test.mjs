import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { solve, solveSystem } from '../../app/js/core/solver/index.js';
import { parseProblem } from '../../app/js/core/solver/parser.js';
import * as A from '../../app/js/core/solver/ast.js';

const fixtures = JSON.parse(fs.readFileSync(new URL('../fixtures/solve-cases.json', import.meta.url), 'utf8'));

function checkShape(r) {
  assert.equal(typeof r.ok, 'boolean');
  if (!r.ok) return;
  assert.equal(r.type, 'system');
  assert.ok(Array.isArray(r.solutions));
  assert.ok(Array.isArray(r.steps));
  for (const s of r.steps) {
    assert.equal(typeof s.rule, 'string');
    assert.equal(typeof s.detail, 'string');
    assert.equal(typeof s.latex, 'string');
    assert.ok(!s.detail.includes('\\'), `raw LaTeX in step detail: ${s.detail}`);
  }
}

test('reference system fixtures', () => {
  for (const c of fixtures.systems) {
    const r = solveSystem(c.input);
    checkShape(r);
    assert.equal(r.ok, true, `${c.input}: ${r.error}`);
    assert.equal(r.status, c.status, c.input);
    assert.deepEqual(r.solutions, c.solutions ?? [], c.input);
    if (c.latex) assert.equal(r.latex, c.latex, c.input);
    if (c.free) assert.deepEqual(r.free_variables, c.free, c.input);
  }
});

test('acceptance: 2x + y = 5, x - y = 1', () => {
  const r = solveSystem('2x+y=5, x-y=1');
  assert.equal(r.ok, true);
  assert.equal(r.status, 'solved');
  assert.deepEqual(r.solutions, [{ x: '2', y: '1' }]);
  assert.equal(r.summary, 'x = 2, y = 1');
  assert.equal(r.latex, 'x = 2, y = 1');
  assert.equal(r.verified, true);
  assert.equal(r.method, 'gaussian-elimination');
  assert.equal(r.variables.join(','), 'x,y');
  assert.ok(r.steps[0].latex.includes('\\begin{pmatrix}'));
  assert.ok(r.steps.some((s) => /R2 ← R2/.test(s.detail)));
  assert.ok(r.steps.some((s) => s.rule === 'Read the reduced row echelon form'));
  assert.deepEqual(r.solutions_exact, [{ x: '2', y: '1' }]);
  assert.equal(r.solution_details[0].x.exact, true);
  const json = JSON.stringify(r);
  assert.deepEqual(JSON.parse(json), r);
});

test('3x3 and fractional systems are solved exactly', () => {
  const r = solveSystem('x+y+z=6, 2x-y+z=3, x+2y-z=2');
  assert.deepEqual(r.solutions, [{ x: '1', y: '2', z: '3' }]);
  assert.equal(r.verified, true);
  const f = solveSystem('x/2 + y/3 = 1, x - y = 1');
  assert.deepEqual(f.solutions, [{ x: '8/5', y: '3/5' }]);
  assert.equal(f.latex, 'x = \\frac{8}{5}, y = \\frac{3}{5}');
  const dec = solveSystem('0.5x+0.2y=1, x-y=0');
  assert.deepEqual(dec.solutions, [{ x: '10/7', y: '10/7' }]);
  const simple = solveSystem('x=2, y=3');
  assert.deepEqual(simple.solutions, [{ x: '2', y: '3' }]);
});

test('inconsistent, infinite and underdetermined systems', () => {
  const inc = solveSystem('x+y=2, x+y=3');
  assert.equal(inc.status, 'inconsistent');
  assert.deepEqual(inc.solutions, []);
  assert.equal(inc.verified, false);
  assert.match(inc.summary, /No solution/);
  assert.ok(inc.steps.some((s) => s.rule === 'Inspect the reduced matrix'));

  const inf = solveSystem('x+y=3');
  assert.equal(inf.status, 'infinite');
  assert.deepEqual(inf.free_variables, ['y']);
  assert.equal(inf.parametrization.x.expression, '3 - y');
  assert.equal(inf.parametrization.y.free, true);
  assert.match(inf.summary, /Infinitely many solutions/);
  assert.match(inf.latex, /x = 3 - y/);

  const dep = solveSystem('x+y=2, 2x+2y=4');
  assert.equal(dep.status, 'infinite');

  const under = solveSystem('x+y+z=6, x-y=1');
  assert.equal(under.status, 'infinite');
  assert.deepEqual(under.free_variables, ['z']);
  assert.match(under.summary, /z free/);

  const singleInSystem = solveSystem('x^2+y^2=25');
  assert.equal(singleInSystem.status, 'underdetermined');
  assert.match(singleInSystem.summary, /underdetermined/);
});

test('overdetermined systems', () => {
  const ok = solveSystem('x+y=3, x-y=1, 2x+y=5');
  assert.equal(ok.status, 'solved');
  assert.deepEqual(ok.solutions, [{ x: '2', y: '1' }]);
  const bad = solveSystem('x+y=3, x-y=1, x+y=4');
  assert.equal(bad.status, 'inconsistent');
});

test('nonlinear systems find all real solutions', () => {
  const circle = solveSystem('x^2+y^2=25, x-y=1');
  assert.equal(circle.status, 'solved');
  assert.deepEqual(circle.solutions, [{ x: '-3', y: '-4' }, { x: '4', y: '3' }]);
  assert.equal(circle.verified, true);
  assert.equal(circle.method, 'newton-system');
  assert.ok(circle.steps.some((s) => !s.detail.includes('= 0 = 0')));

  const product = solveSystem('x*y=6, x+y=5');
  assert.deepEqual(product.solutions, [{ x: '2', y: '3' }, { x: '3', y: '2' }]);

  const four = solveSystem('x^2+y^2=25, x*y=12');
  assert.deepEqual(four.solutions, [
    { x: '-4', y: '-3' }, { x: '-3', y: '-4' }, { x: '3', y: '4' }, { x: '4', y: '3' },
  ]);

  const irrational = solveSystem('x^2+y^2=1, x-y=0');
  assert.equal(irrational.status, 'approximate');
  assert.equal(irrational.solutions.length, 2);
  assert.ok(Math.abs(irrational.solutions_numeric[0].x.re + Math.SQRT1_2) < 1e-6);
  assert.ok(Math.abs(irrational.solutions_numeric[1].x.re - Math.SQRT1_2) < 1e-6);
  assert.equal(irrational.verified, true);

  const none = solveSystem('x^2+y^2=1, x^2+y^2=4');
  assert.equal(none.status, 'no_solution');
  assert.deepEqual(none.solutions, []);
});

test('nonlinear 3-variable system', () => {
  const r = solveSystem('x+y+z=6, x*y=2, z=1');
  assert.equal(r.status, 'approximate');
  assert.equal(r.solutions.length, 2);
  for (const s of r.solutions) {
    assert.equal(s.z, '1');
    const x = Number(s.x);
    const y = Number(s.y);
    assert.ok(Math.abs(x + y - 5) < 1e-6);
    assert.ok(Math.abs(x * y - 2) < 1e-6);
  }
});

test('system input formats and variable ordering', () => {
  assert.deepEqual(solveSystem('\\begin{cases} 2x+y=5 \\\\ x-y=1 \\end{cases}').solutions, [{ x: '2', y: '1' }]);
  assert.deepEqual(solveSystem('2x+y=5; x-y=1').solutions, [{ x: '2', y: '1' }]);
  assert.deepEqual(solveSystem('2x+y=5\nx-y=1').solutions, [{ x: '2', y: '1' }]);
  assert.deepEqual(solveSystem('2x+y=5, x-y=1').solutions, [{ x: '2', y: '1' }]);
  const parsed = parseProblem('2x+y=5, x-y=1');
  assert.deepEqual(solveSystem(parsed.equations).solutions, [{ x: '2', y: '1' }]);
  assert.deepEqual(solveSystem(['2x+y=5', 'x-y=1']).solutions, [{ x: '2', y: '1' }]);
  const ordered = solveSystem('2x+y=5, x-y=1', { variables: ['y', 'x'] });
  assert.equal(ordered.variables.join(','), 'y,x');
  assert.equal(ordered.latex, 'y = 1, x = 2');
  const auto = solve('2x+y=5, x-y=1');
  assert.equal(auto.type, 'system');
  assert.deepEqual(auto.solutions, [{ x: '2', y: '1' }]);
  const implicit = solveSystem('2x+y=5, x-y-1');
  assert.equal(implicit.status, 'solved');
  assert.deepEqual(implicit.solutions, [{ x: '2', y: '1' }]);
});

test('system errors are explicit', () => {
  const empty = solveSystem('');
  assert.equal(empty.ok, false);
  assert.equal(empty.code, 'parse_error');
  const bad = solveSystem('2x+y=5, x-@=1');
  assert.equal(bad.ok, false);
  assert.equal(bad.code, 'parse_error');
  assert.ok(bad.position >= 0);
  const unknown = solveSystem('2x+y=5, x-z=1', { variables: ['x', 'y'] });
  assert.equal(unknown.ok, false);
  assert.equal(unknown.code, 'unknown_variable');
  assert.match(unknown.error, /z/);
  const badInput = solveSystem(42);
  assert.equal(badInput.ok, false);
  assert.equal(badInput.code, 'invalid_input');
});

test('system solutions verify by exact substitution', () => {
  const r = solveSystem('3x - 2y = 4, x + 5y = 7');
  assert.equal(r.status, 'solved');
  const eqs = parseProblem('3x - 2y = 4, x + 5y = 7').equations;
  const sol = r.solution_details[0];
  const x = Number(sol.x.expression);
  const y = Number(sol.y.expression);
  for (const eq of eqs) {
    const lhs = A.evaluateReal(eq.lhs, { x, y });
    const rhs = A.evaluateReal(eq.rhs, { x, y });
    assert.ok(Math.abs(lhs - rhs) < 1e-10);
  }
});

test('nonlinear systems promote rational solutions found numerically', () => {
  const r = solveSystem('x*y=2/9, x+y=1');
  assert.equal(r.status, 'solved');
  assert.deepEqual(r.solutions, [{ x: '1/3', y: '2/3' }, { x: '2/3', y: '1/3' }]);
  assert.equal(r.verified, true);
});

test('user-defined functions work inside systems and numeric solving', () => {
  const r = solveSystem('f(x)+y=5, x-y=1', { functions: { f: 'x^2' } });
  assert.equal(r.status, 'solved');
  assert.deepEqual(r.solutions, [{ x: '-3', y: '-4' }, { x: '2', y: '1' }]);
  const n = solveSystem('h(x,y)=25, x-y=1', { functions: { h: { params: ['x', 'y'], body: 'x^2+y^2' } } });
  assert.equal(n.status, 'solved');
  assert.deepEqual(n.solutions, [{ x: '-3', y: '-4' }, { x: '4', y: '3' }]);
  const bad = solveSystem('f(x)+y=1, x=0', { functions: { f: { params: ['x', 'y'], body: 'x+y' } } });
  assert.equal(bad.ok, false);
  assert.equal(bad.code, 'invalid_function');
});
