import test from 'node:test';
import assert from 'node:assert/strict';
import { solveNumeric, solve } from '../../app/js/core/solver/index.js';

test('solveNumeric brent and bisection brackets', () => {
  for (const method of ['brent', 'bisection']) {
    const r = solveNumeric('x^3-x-2=0', { method, bracket: [1, 2] });
    assert.equal(r.ok, true, method);
    assert.equal(r.converged, true, method);
    assert.ok(Math.abs(r.root - 1.5213797068045676) < 1e-8, method);
    assert.ok(Math.abs(r.residual) < 1e-8, method);
    assert.equal(r.method, method);
    assert.equal(r.solutions.length, 1);
    assert.equal(r.verified, true);
    assert.ok(r.iterations > 0);
    assert.ok(Array.isArray(r.trace));
    assert.ok(r.steps.length >= 2);
    assert.ok(!r.steps.some((s) => s.detail.includes('\\')));
  }
});

test('solveNumeric newton and secant', () => {
  const n = solveNumeric('x^2-2=0', { method: 'newton', initialGuess: 1.5 });
  assert.equal(n.ok, true);
  assert.equal(n.converged, true);
  assert.ok(Math.abs(n.root - Math.SQRT2) < 1e-12);
  assert.ok(n.iterations <= 10);
  const s = solveNumeric('x^2-2=0', { method: 'secant', x0: 1, x1: 2 });
  assert.equal(s.ok, true);
  assert.equal(s.converged, true);
  assert.ok(Math.abs(s.root - Math.SQRT2) < 1e-11);
  const trig = solveNumeric('sin(x)=0', { method: 'newton', initialGuess: 3 });
  assert.ok(Math.abs(trig.root - Math.PI) < 1e-12);
  const withDeriv = solveNumeric('x^2-2=0', { method: 'newton', initialGuess: 1.5, derivative: (x) => 2 * x });
  assert.ok(Math.abs(withDeriv.root - Math.SQRT2) < 1e-14);
});

test('solveNumeric accepts functions and other variables', () => {
  const f = (x) => Math.cos(x) - x;
  const r = solveNumeric(f, { method: 'newton', initialGuess: 1 });
  assert.equal(r.ok, true);
  assert.ok(Math.abs(r.root - 0.7390851332151607) < 1e-12);
  const t = solveNumeric('t^3=27', { method: 'brent', bracket: [1, 4] });
  assert.equal(t.variable, 't');
  assert.ok(Math.abs(t.root - 3) < 1e-10);
  assert.equal(t.summary, 't = 3'); // 3 is promoted to an exact rational
  assert.equal(t.status, 'solved');
});

test('solveNumeric failure modes are reported clearly', () => {
  const noSign = solveNumeric('x^2+1=0', { bracket: [-2, 2] });
  assert.equal(noSign.ok, false);
  assert.equal(noSign.code, 'no_sign_change');
  assert.match(noSign.error, /same sign/);
  const missing = solveNumeric('x^2-2=0', { method: 'bisection' });
  assert.equal(missing.ok, false);
  assert.equal(missing.code, 'missing_bracket');
  const badBracket = solveNumeric('x^2-2=0', { bracket: [2, 1] });
  assert.equal(badBracket.ok, false);
  assert.equal(badBracket.code, 'invalid_bracket');
  const unknown = solveNumeric('x^2-2=0', { method: 'golden' });
  assert.equal(unknown.ok, false);
  assert.equal(unknown.code, 'unknown_method');
  const parse = solveNumeric('x^2+*2=0', { bracket: [1, 2] });
  assert.equal(parse.ok, false);
  assert.equal(parse.code, 'parse_error');
  const multi = solveNumeric('x+y=1', { bracket: [0, 1] });
  assert.equal(multi.ok, false);
  assert.equal(multi.code, 'multiple_variables');
  const sys = solveNumeric('x=1, y=2', { bracket: [0, 1] });
  assert.equal(sys.ok, false);
  const zeroDeriv = solveNumeric('x^2+1=0', { method: 'newton', initialGuess: 0 });
  assert.equal(zeroDeriv.ok, true);
  assert.equal(zeroDeriv.converged, false);
  assert.equal(zeroDeriv.verified, false);
});

test('solveNumeric postsolve refinement on an expression without equals', () => {
  const r = solveNumeric('x^2-4', { method: 'brent', bracket: [0, 3] });
  assert.equal(r.ok, true);
  assert.ok(Math.abs(r.root - 2) < 1e-10);
  assert.equal(r.status, 'solved');
  assert.equal(r.solutions[0], '2');
});

test('solve routes numeric options through to transcendental equations', () => {
  const r = solve('cos(x)=x', { method: 'brent', bracket: [0, 1] });
  assert.equal(r.ok, true);
  assert.ok(Math.abs(r.solutions_numeric[0].re - 0.7390851332151607) < 1e-10);
  assert.equal(r.verified, true);
  assert.equal(r.status, 'approximate');
});

test('solve options route secant and bisection methods', () => {
  const s = solve('cos(x)=x', { method: 'secant', x0: 0, x1: 1 });
  assert.equal(s.ok, true);
  assert.ok(Math.abs(s.solutions_numeric[0].re - 0.7390851332151607) < 1e-9);
  assert.equal(s.method, 'secant');
  const b = solve('exp(x)=2', { method: 'bisection', bracket: [0, 2] });
  assert.equal(b.ok, true);
  assert.ok(Math.abs(b.solutions_numeric[0].re - Math.log(2)) < 1e-9);
  assert.equal(b.method, 'numeric-bisection');
  // Polynomial equations use their algebraic solver regardless of numeric options.
  const p = solve('x^3-x-2=0', { method: 'secant', x0: 1, x1: 2 });
  assert.equal(p.ok, true);
  assert.equal(p.solutions.length, 3);
});

test('solveNumeric expands user-defined functions', () => {
  const r = solveNumeric('f(x)=0', { functions: { f: 'x^2-2' }, bracket: [0, 2] });
  assert.equal(r.ok, true);
  assert.ok(Math.abs(r.root - Math.SQRT2) < 1e-10);
  const bad = solveNumeric('g(x)=0', { bracket: [0, 1] });
  assert.equal(bad.ok, false);
  assert.equal(bad.code, 'unknown_function');
});
