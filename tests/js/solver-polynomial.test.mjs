import test from 'node:test';
import assert from 'node:assert/strict';
import * as R from '../../app/js/core/solver/rational.js';
import * as Poly from '../../app/js/core/solver/polynomial.js';
import * as P from '../../app/js/core/solver/parser.js';

const s = (p) => p.map(R.toString).join(', ');

test('polynomial arithmetic', () => {
  const a = Poly.poly([1, 2, 3]);
  const b = Poly.poly([2, -1]);
  assert.equal(s(a), '1, 2, 3');
  assert.equal(s(Poly.add(a, b)), '3, 1, 3');
  assert.equal(s(Poly.sub(a, b)), '-1, 3, 3');
  assert.equal(s(Poly.mul(a, b)), '2, 3, 4, -3');
  assert.equal(Poly.degree(a), 2);
  assert.equal(Poly.degree([]), -1);
  assert.equal(R.toString(Poly.leading(a)), '3');
  assert.equal(s(Poly.derivative(a)), '2, 6');
  assert.equal(s(Poly.pow(b, 3)), '8, -12, 6, -1');
  assert.equal(s(Poly.scale(a, '1/2')), '1/2, 1, 3/2');
  assert.equal(s(Poly.monic(a)), '1/3, 2/3, 1');
});

test('polynomial division and gcd', () => {
  const num = Poly.poly([-1, 0, 1]); // x^2 - 1
  const den = Poly.poly([-1, 1]); // x - 1
  const { quotient, remainder } = Poly.divMod(num, den);
  assert.equal(s(quotient), '1, 1');
  assert.equal(remainder.length, 0);
  assert.equal(s(Poly.divideExact(num, den)), '1, 1');
  const bad = Poly.divMod(Poly.poly([0, 1]), Poly.poly([-1, 1]));
  assert.equal(s(bad.quotient), '1');
  assert.equal(s(bad.remainder), '1');
  assert.equal(Poly.divideExact(Poly.poly([0, 1]), Poly.poly([-1, 1])), null);
  const g = Poly.gcd(Poly.poly([-1, 0, 1]), Poly.poly([-2, 1, 1])); // gcd(x^2-1, x^2+x-2) = x-1
  assert.equal(s(g), '-1, 1');
  assert.throws(() => Poly.divMod(num, []), RangeError);
});

test('evaluation over rationals and complex numbers', () => {
  const p = Poly.poly([6, -5, 1]); // x^2 - 5x + 6
  assert.equal(R.toString(Poly.evaluate(p, R.rational(2))), '0');
  assert.equal(R.toString(Poly.evaluate(p, R.rational(3))), '0');
  assert.equal(R.toString(Poly.evaluate(p, R.rational(1))), '2');
  assert.ok(Poly.isRootOf(p, R.rational(2)));
  assert.ok(!Poly.isRootOf(p, R.rational(4)));
  const z = Poly.evaluateComplex(Poly.poly([1, 0, 1]), { re: 0, im: 1 });
  assert.ok(Math.abs(z.re) < 1e-12 && Math.abs(z.im) < 1e-12);
  const w = Poly.evaluateComplex(p, { re: 1, im: 2 });
  assert.ok(Math.abs(w.re + 2) < 1e-12 && Math.abs(w.im + 6) < 1e-12);
});

test('fromNode converts polynomials and reports non-polynomial input', () => {
  const ok = Poly.fromNode(P.parseExpression('x^2 - 5x + 6'), 'x');
  assert.ok(ok.ok);
  assert.equal(s(ok.poly), '6, -5, 1');
  const folded = Poly.fromNode(P.parseExpression('sqrt(4)x + 3!'), 'x');
  assert.ok(folded.ok);
  assert.equal(s(folded.poly), '6, 2');
  const cases = [
    ['y + 1', /another variable 'y'/],
    ['pi*x', /constant 'pi'/],
    ['sqrt(x)', /non-polynomial/],
    ['x^-1', /negative exponent/],
    ['1/(x+1)', /division by a polynomial/],
    ['abs(x)', /absolute value/],
    ['2^x', /variable exponent/],
  ];
  for (const [src, re] of cases) {
    const res = Poly.fromNode(P.parseExpression(src), 'x');
    assert.equal(res.ok, false, src);
    assert.match(res.reason, re);
  }
});

test('rationalFunctionFromNode cancels factors and tracks the domain', () => {
  const r1 = Poly.rationalFunctionFromNode(P.parseExpression('(x^2-1)/(x-1)'), 'x');
  assert.ok(r1.ok);
  assert.equal(s(r1.num), '1, 1');
  assert.equal(s(r1.den), '1');
  assert.equal(s(r1.domainDen), '-1, 1');

  const r2 = Poly.rationalFunctionFromNode(P.parseExpression('1/x + 1/(x+1)'), 'x');
  assert.ok(r2.ok);
  assert.equal(s(r2.num), '1, 2');
  assert.equal(s(r2.den), '0, 1, 1');
  assert.equal(s(r2.domainDen), '0, 1, 1');

  const r3 = Poly.rationalFunctionFromNode(P.parseExpression('(x^2-1)/(x-1) - (x+1)'), 'x');
  assert.ok(r3.ok);
  assert.equal(Poly.degree(r3.num), -1);

  const r4 = Poly.rationalFunctionFromNode(P.parseExpression('1/(x-1)^2'), 'x');
  assert.ok(r4.ok);
  assert.equal(s(r4.domainDen), '1, -2, 1');

  const r5 = Poly.rationalFunctionFromNode(P.parseExpression('x^-2'), 'x');
  assert.ok(r5.ok);
  assert.equal(s(r5.num), '1');
  assert.equal(s(r5.den), '0, 0, 1');
  assert.equal(s(r5.domainDen), '0, 0, 1');

  const bad = Poly.rationalFunctionFromNode(P.parseExpression('sqrt(x) + 1'), 'x');
  assert.equal(bad.ok, false);
  assert.match(bad.reason, /non-polynomial/);
});

test('rational root theorem and deflation', () => {
  const p = Poly.poly([6, -5, 1]);
  const candidates = Poly.rationalRootCandidates(p).map(R.toString);
  assert.ok(candidates.includes('2'));
  assert.ok(candidates.includes('3'));
  assert.ok(candidates.includes('-2'));
  assert.ok(candidates.includes('-3'));

  const cubic = Poly.poly([2, -3, 0, 1]); // x^3 - 3x + 2 = (x-1)^2 (x+2)
  const ex = Poly.extractRationalRoots(cubic);
  assert.equal(ex.candidatesComplete, true);
  assert.deepEqual(ex.roots.map((r) => [R.toString(r.root), r.multiplicity]), [['-2', 1], ['1', 2]]);
  assert.equal(Poly.degree(ex.remaining), 0);

  const irreducible = Poly.poly([1, 0, 1]);
  const ex2 = Poly.extractRationalRoots(irreducible);
  assert.equal(ex2.roots.length, 0);
  assert.equal(s(ex2.remaining), '1, 0, 1');
  assert.equal(ex2.candidatesComplete, true);

  // Zero root multiplicity.
  const z = Poly.extractRationalRoots(Poly.poly([0, 0, 1, -1]));
  assert.deepEqual(z.roots.map((r) => [R.toString(r.root), r.multiplicity]), [['0', 2], ['1', 1]]);
});

test('integer coefficients, Gaussian evaluation, square-free part, quartic factors', () => {
  const ints = Poly.toIntegerPoly(Poly.poly(['1/2', '1/3', '1/6']));
  assert.deepEqual(ints.coeffs, [3n, 2n, 1n]);
  assert.equal(R.toString(ints.content), '1/6');

  const p = Poly.poly([1, 0, 1]); // x^2 + 1
  const z0 = Poly.evaluateGaussian(p, R.ZERO, R.ONE);
  assert.ok(R.isZero(z0.re) && R.isZero(z0.im));
  const z1 = Poly.evaluateGaussian(p, R.ONE, R.ONE);
  assert.equal(R.toString(z1.re), '1');
  assert.equal(R.toString(z1.im), '2');

  const sq = Poly.squareFreePartPolynomial(Poly.poly([1, 0, 2, 0, 1])); // (x^2+1)^2
  assert.equal(sq.hasRepeated, true);
  assert.equal(s(sq.squareFree), '1, 0, 1');
  const simple = Poly.squareFreePartPolynomial(Poly.poly([1, 0, 1]));
  assert.equal(simple.hasRepeated, false);

  const f1 = Poly.factorQuartic(Poly.poly([4, 0, 0, 0, 1])); // x^4 + 4
  assert.ok(f1);
  assert.ok(R.isZero(Poly.evaluate(Poly.sub(Poly.mul(f1[0], f1[1]), Poly.poly([4, 0, 0, 0, 1])), R.ZERO)));
  const f2 = Poly.factorQuartic(Poly.poly([1, 0, 1, 0, 1])); // x^4 + x^2 + 1
  assert.ok(f2);
  assert.equal(s(Poly.mul(f2[0], f2[1])), '1, 0, 1, 0, 1');
  const f3 = Poly.factorQuartic(Poly.poly([1, 1, 1, 1, 1]));
  assert.equal(f3, null);
});

test('polynomial display helpers', () => {
  assert.equal(Poly.polyToString(Poly.poly([6, -5, 1]), 'x'), 'x^2 - 5x + 6');
  assert.equal(Poly.polyToString(Poly.poly([2, 1]), 't'), 't + 2');
  assert.equal(Poly.polyToString(Poly.poly([0, -1, 1]), 'x'), 'x^2 - x');
  assert.equal(Poly.polyToString([], 'x'), '0');
  assert.equal(Poly.polyToString(Poly.poly(['1/2', 0, 1]), 'x'), 'x^2 + 1/2');
  const node = Poly.polyToNode(Poly.poly([6, -5, 1]), 'x');
  assert.equal(Poly.fromNode(node, 'x').ok, true);
  assert.equal(s(Poly.fromNode(node, 'x').poly), '6, -5, 1');
});
