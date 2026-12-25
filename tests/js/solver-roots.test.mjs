import test from 'node:test';
import assert from 'node:assert/strict';
import * as Roots from '../../app/js/core/solver/roots.js';
import * as R from '../../app/js/core/solver/rational.js';

test('bisection converges on a bracketed root', () => {
  const f = (x) => x * x - 2;
  const res = Roots.bisection(f, 1, 2);
  assert.equal(res.ok, true);
  assert.equal(res.converged, true);
  assert.ok(Math.abs(res.root - Math.SQRT2) < 1e-10);
  assert.ok(Math.abs(res.residual) < 1e-10);
  assert.ok(res.iterations > 10 && res.iterations < 100);
  assert.ok(res.evaluations >= res.iterations);
  assert.ok(Array.isArray(res.trace) && res.trace.length > 0);
  assert.ok(res.bracket[0] <= res.root + 1e-12 && res.bracket[1] >= res.root - 1e-12);
});

test('bisection endpoints, failure and tolerance', () => {
  const f = (x) => x - 3;
  const atA = Roots.bisection(f, 3, 5);
  assert.equal(atA.ok, true);
  assert.equal(atA.root, 3);
  const atB = Roots.bisection(f, 0, 3);
  assert.equal(atB.ok, true);
  assert.equal(atB.root, 3);
  const miss = Roots.bisection((x) => x * x + 1, -1, 1);
  assert.equal(miss.ok, false);
  assert.equal(miss.reason, 'no_sign_change');
  const loose = Roots.bisection((x) => x * x - 2, 1, 2, { tolerance: 1e-4 });
  assert.ok(Math.abs(loose.root - Math.SQRT2) < 1e-3);
  assert.ok(loose.iterations < resIterations());
  function resIterations() { return Roots.bisection((x) => x * x - 2, 1, 2, { tolerance: 1e-12 }).iterations + 1; }
  const bad = Roots.bisection(() => NaN, 0, 1);
  assert.equal(bad.ok, false);
  assert.equal(bad.reason, 'non_finite_endpoint');
});

test('Newton with analytic and numerical derivatives', () => {
  const f = (x) => x * x - 2;
  const df = (x) => 2 * x;
  const a = Roots.newton(f, df, 1.5);
  assert.equal(a.ok, true);
  assert.equal(a.converged, true);
  assert.ok(Math.abs(a.root - Math.SQRT2) < 1e-14);
  assert.ok(a.iterations <= 10);
  const b = Roots.newton(f, null, 1.5);
  assert.equal(b.converged, true);
  assert.ok(Math.abs(b.root - Math.SQRT2) < 1e-12);
  // Both call styles for omitting the derivative.
  const c = Roots.newton(f, 1.5, { tolerance: 1e-10 });
  assert.equal(c.converged, true);
  assert.ok(Math.abs(c.root - Math.SQRT2) < 1e-10);
  const flat = Roots.newton(() => 1, () => 0, 0);
  assert.equal(flat.ok, true);
  assert.equal(flat.converged, false);
  assert.equal(flat.reason, 'zero_derivative');
  const trig = Roots.newton(Math.sin, Math.cos, 3);
  assert.ok(Math.abs(trig.root - Math.PI) < 1e-14);
});

test('secant method', () => {
  const res = Roots.secant((x) => x * x - 2, 1, 2);
  assert.equal(res.ok, true);
  assert.equal(res.converged, true);
  assert.ok(Math.abs(res.root - Math.SQRT2) < 1e-12);
  assert.ok(res.iterations < 20);
  const res2 = Roots.secant((x) => Math.cos(x) - x, 0, 1);
  assert.ok(Math.abs(res2.root - 0.7390851332151607) < 1e-12);
});

test('Brent method is robust across brackets', () => {
  const f = (x) => x * x * x - x - 2;
  const res = Roots.brent(f, 1, 2);
  assert.equal(res.ok, true);
  assert.equal(res.converged, true);
  assert.ok(Math.abs(res.root - 1.5213797068045676) < 1e-11);
  assert.ok(Math.abs(res.residual) < 1e-12);
  assert.ok(res.iterations <= 20);
  assert.ok(Array.isArray(res.trace));
  const sinRes = Roots.brent((x) => Math.sin(x) - 0.5, 0, 1);
  assert.ok(Math.abs(sinRes.root - Math.PI / 6) < 1e-12);
  const endpoint = Roots.brent((x) => x - 2, 2, 5);
  assert.equal(endpoint.ok, true);
  assert.equal(endpoint.root, 2);
  const noBracket = Roots.brent((x) => x * x + 1, -2, 2);
  assert.equal(noBracket.ok, false);
  assert.equal(noBracket.reason, 'no_sign_change');
  const steep = Roots.brent((x) => Math.exp(x) - 3, 0, 2);
  assert.ok(Math.abs(steep.root - Math.log(3)) < 1e-11);
});

test('findRootsInInterval scans and refines sign changes', () => {
  const roots = Roots.findRootsInInterval((x) => x * x - 1, -2, 2, { samples: 100 });
  assert.equal(roots.length, 2);
  assert.ok(Math.abs(roots[0] + 1) < 1e-10);
  assert.ok(Math.abs(roots[1] - 1) < 1e-10);
  const none = Roots.findRootsInInterval((x) => x * x + 1, -2, 2);
  assert.equal(none.length, 0);
  const sinRoots = Roots.findRootsInInterval(Math.sin, 0, 2 * Math.PI, { samples: 200 });
  assert.ok(sinRoots.length >= 2);
  assert.ok(Math.abs(sinRoots[1] - Math.PI) < 1e-8 || Math.abs(sinRoots[0] - Math.PI) < 1e-8);
  assert.ok(sinRoots.every((r) => r >= -1e-9 && r <= 2 * Math.PI + 1e-9));
  assert.throws(() => Roots.findRootsInInterval(Math.sin, 2, 1), RangeError);
});

test('Aberth-Ehrlich complex roots', () => {
  const cubic = Roots.aberth([-1, 0, 0, 1]); // x^3 - 1
  assert.equal(cubic.ok, true);
  assert.equal(cubic.roots.length, 3);
  assert.ok(cubic.maxResidual < 1e-9);
  const hasOne = cubic.roots.some((z) => Math.abs(z.re - 1) < 1e-8 && Math.abs(z.im) < 1e-8);
  assert.ok(hasOne);
  const quartic = Roots.aberth([4, 0, -5, 0, 1], { order: 'ascending' }); // x^4 - 5x^2 + 4
  assert.ok(quartic.roots.some((z) => Math.abs(z.re - 2) < 1e-8 && Math.abs(z.im) < 1e-8));
  const quad = Roots.aberth([5, 2, 1]); // x^2 + 2x + 5
  assert.ok(quad.roots.every((z) => Math.abs(z.re + 1) < 1e-10 && Math.abs(Math.abs(z.im) - 2) < 1e-10));
  const lin = Roots.aberth([-4, 2]); // 2x - 4
  assert.equal(lin.roots.length, 1);
  assert.ok(Math.abs(lin.roots[0].re - 2) < 1e-12);
  const constPoly = Roots.aberth([5]);
  assert.equal(constPoly.roots.length, 0);
  const zero = Roots.aberth([]);
  assert.equal(zero.roots.length, 0);
  const desc = Roots.aberth([1, 0, 0, -1], { order: 'descending' });
  assert.equal(desc.roots.length, 3);
});

test('Durand-Kerner agrees with Aberth', () => {
  const coeffs = [4, 0, -5, 0, 1]; // x^4 - 5x^2 + 4
  const dk = Roots.durandKerner(coeffs);
  const ab = Roots.aberth(coeffs);
  assert.equal(dk.ok, true);
  assert.equal(dk.roots.length, 4);
  assert.ok(dk.maxResidual < 1e-8);
  for (const r of dk.roots) {
    assert.ok(ab.roots.some((z) => Math.hypot(z.re - r.re, z.im - r.im) < 1e-6));
  }
  const repeated = Roots.durandKerner([2, -3, 0, 1], { maxIterations: 2000 });
  assert.equal(repeated.roots.length, 3);
  assert.ok(repeated.maxResidual < 1e-5);
});

test('guessRational finds small rationals and rejects irrationals', () => {
  assert.equal(R.toString(Roots.guessRational(0.5)), '1/2');
  assert.equal(R.toString(Roots.guessRational(0.3333333333333333)), '1/3');
  assert.equal(R.toString(Roots.guessRational(-2.5)), '-5/2');
  assert.equal(R.toString(Roots.guessRational(3.0000000000000004)), '3');
  assert.equal(R.toString(Roots.guessRational(0)), '0');
  assert.equal(Roots.guessRational(Math.SQRT2, { maxDenominator: 100, tolerance: 1e-12 }), null);
  const approx = Roots.guessRational(Math.SQRT2, { maxDenominator: 1000000, tolerance: 1e-10 });
  assert.ok(approx);
  assert.ok(Math.abs(R.toNumber(approx) - Math.SQRT2) < 1e-9);
});
