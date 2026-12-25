import test from 'node:test';
import assert from 'node:assert/strict';

import {
  Complex,
  Rational,
  evaluate,
  formatComplex,
  formatPolar,
  toLatex,
} from '../../app/js/core/calculator/complex/index.js';

test('rectangular formatting of integers, signs and pure parts', () => {
  assert.equal(formatComplex(new Complex(5, 5)), '5+5i');
  assert.equal(formatComplex(new Complex(1, 1)), '1+i');
  assert.equal(formatComplex(new Complex(1, -1)), '1-i');
  assert.equal(formatComplex(new Complex(0, 1)), 'i');
  assert.equal(formatComplex(new Complex(0, -1)), '-i');
  assert.equal(formatComplex(new Complex(0, 2)), '2i');
  assert.equal(formatComplex(new Complex(0, -2)), '-2i');
  assert.equal(formatComplex(new Complex(0, 0)), '0');
  assert.equal(formatComplex(new Complex(-2, 3)), '-2+3i');
  assert.equal(formatComplex(new Complex(-2, -3)), '-2-3i');
  assert.equal(formatComplex(new Complex(7, 0)), '7');
  assert.equal(formatComplex(5), '5');
  assert.equal(formatComplex(-2), '-2');
  assert.equal(formatComplex(Rational.from(1, 2)), '0.5');
});

test('exact and decimal display policies', () => {
  assert.equal(formatComplex(evaluate('(1+2i)(3-i)')), '5+5i');
  assert.equal(formatComplex(evaluate('0.1+0.2')), '0.3');
  assert.equal(formatComplex(evaluate('0.1+0.2'), { exact: 'fraction' }), '3/10');
  assert.equal(formatComplex(evaluate('1/3+1/6')), '0.5');
  assert.equal(formatComplex(evaluate('1/3+1/6'), { exact: 'fraction' }), '1/2');
  assert.equal(formatComplex(evaluate('1/3+1/6'), { exact: 'decimal' }), '0.5');
  const mixed = Complex.fromRat(new Rational(1n, 2n), new Rational(1n, 3n));
  assert.equal(formatComplex(mixed, { exact: 'fraction' }), '1/2+(1/3)i');
  assert.equal(formatComplex(mixed, { exact: true }), '1/2+(1/3)i');
  assert.equal(formatComplex(mixed, { exact: 'auto' }), '0.5+(1/3)i');
  assert.equal(formatComplex(mixed, { exact: 'decimal', precision: 6 }), '0.5+0.333333i');
  assert.equal(formatComplex(mixed), '0.5+(1/3)i');
});

test('exact fraction formatting details', () => {
  const opts = { exact: 'fraction' };
  assert.equal(formatComplex(Complex.fromRat(new Rational(-1n, 2n), new Rational(-1n, 3n)), opts), '-1/2-(1/3)i');
  assert.equal(formatComplex(Complex.fromRat(new Rational(3n, 2n), new Rational(-1n, 2n)), opts), '3/2-(1/2)i');
  assert.equal(formatComplex(Complex.fromRat(new Rational(2n, 3n), Rational.ZERO), opts), '2/3');
  assert.equal(formatComplex(Complex.fromRat(Rational.ZERO, new Rational(-1n, 2n)), opts), '-(1/2)i');
  assert.equal(formatComplex(Complex.fromRat(Rational.ZERO, new Rational(1n, 2n))), '0.5i');
  assert.equal(formatComplex(Complex.fromRat(Rational.ZERO, new Rational(1n, 3n))), '(1/3)i');
  assert.equal(formatComplex(Complex.fromRat(new Rational(7n, 3n), Rational.ZERO), { exact: 'fraction', mixed: true }), '2 1/3');
});

test('decimal precision, rounding and notation options', () => {
  const z = Complex.fromFloat(1 / 3, 2 / 3);
  assert.equal(formatComplex(z, { precision: 5 }), '0.33333+0.66667i');
  assert.equal(formatComplex(z, { precision: 3 }), '0.333+0.667i');
  assert.equal(formatComplex(z, { precision: 3, rounding: 'truncate' }), '0.333+0.666i');
  const sci = Complex.fromFloat(12345, -0.000123);
  assert.equal(formatComplex(sci, { precision: 4, notation: 'scientific' }), '1.235e+4-(1.23e-4)i');
  assert.equal(
    formatComplex(sci, { precision: 4, notation: 'scientific', stripTrailingZeros: false }),
    '1.235e+4-(1.230e-4)i',
  );
  assert.equal(formatComplex(Complex.fromFloat(12345, 0), { precision: 4, notation: 'engineering' }), '12.35e+3');
  assert.equal(formatComplex(Complex.fromFloat(0.000123, 0), { precision: 4, notation: 'engineering' }), '123e-6');
  assert.equal(formatComplex(Complex.fromFloat(12345, 0), { precision: 4, notation: 'normal' }), '12350');
});

test('special and non-finite values format clearly', () => {
  assert.equal(formatComplex(Complex.fromFloat(NaN, 0)), 'NaN');
  assert.equal(formatComplex(Complex.fromFloat(Infinity, 0)), '∞');
  assert.equal(formatComplex(Complex.fromFloat(-Infinity, 0)), '-∞');
  assert.equal(formatComplex(Complex.fromFloat(Infinity, 2)), '∞+2i');
});

test('polar formatting syntaxes and units', () => {
  const z = new Complex(3, 4);
  assert.equal(formatComplex(z, { form: 'polar', angleUnit: 'deg' }), '5∠53.1301023542°');
  assert.equal(formatComplex(z, { form: 'polar', angleUnit: 'rad' }), '5∠0.927295218002');
  assert.equal(formatComplex(z, { form: 'polar', angleUnit: 'grad' }), '5∠59.0334470602 grad');
  assert.equal(
    formatComplex(z, { form: 'polar', angleUnit: 'deg', polarSyntax: 'trig' }),
    '5(cos(53.1301023542°) + i sin(53.1301023542°))',
  );
  assert.equal(
    formatComplex(z, { form: 'polar', angleUnit: 'deg', polarSyntax: 'exp' }),
    '5e^(i·53.1301023542°)',
  );
  assert.equal(formatPolar(Complex.I, { angleUnit: 'deg' }), '1∠90°');
  assert.equal(formatPolar(Complex.I, { angleUnit: 'deg', polarSyntax: 'trig' }), '1(cos(90°) + i sin(90°))');
  assert.equal(formatPolar(Complex.I, { angleUnit: 'deg', polarSyntax: 'exp' }), '1e^(i·90°)');
  assert.equal(formatPolar(Complex.I, { angleUnit: 'deg', polarSyntax: 'cis' }), '1 cis(90°)');
  assert.equal(formatPolar(Complex.ZERO), '0');
  assert.equal(formatPolar(new Complex(-2, 0), { angleUnit: 'deg' }), '2∠180°');
  assert.equal(formatPolar(z, { angleUnit: 'deg', precision: 3 }), '5∠53.1°');
  assert.equal(formatPolar(new Complex(0, -2), { angleUnit: 'deg' }), '2∠-90°');
});

test('LaTeX rectangular output', () => {
  assert.equal(toLatex(new Complex(5, 5)), '5+5i');
  assert.equal(toLatex(Complex.I), 'i');
  assert.equal(toLatex(Complex.I.neg()), '-i');
  assert.equal(toLatex(new Complex(1, -1)), '1-i');
  assert.equal(toLatex(Complex.ZERO), '0');
  assert.equal(toLatex(new Complex(2, 3)), '2+3i');
  const frac = Complex.fromRat(new Rational(1n, 2n), new Rational(1n, 3n));
  assert.equal(toLatex(frac, { exact: 'fraction' }), '\\frac{1}{2}+\\frac{1}{3}i');
  assert.equal(toLatex(frac, { exact: true }), '\\frac{1}{2}+\\frac{1}{3}i');
  assert.equal(toLatex(frac, { exact: 'decimal', precision: 4 }), '0.5+0.3333i');
  const negFrac = Complex.fromRat(new Rational(-1n, 2n), new Rational(-1n, 3n));
  assert.equal(toLatex(negFrac, { exact: 'fraction' }), '-\\frac{1}{2}-\\frac{1}{3}i');
  assert.equal(toLatex(Complex.fromRat(Rational.ZERO, new Rational(2n, 3n)), { exact: 'fraction' }), '\\frac{2}{3}i');
  assert.equal(toLatex(Complex.fromRat(Rational.ZERO, new Rational(-1n, 3n)), { exact: 'fraction' }), '-\\frac{1}{3}i');
  assert.equal(toLatex(Complex.fromRat(new Rational(7n, 3n), Rational.ZERO), { exact: 'fraction', mixed: true }), '2\\frac{1}{3}');
  assert.equal(toLatex(Complex.fromRat(new Rational(1n, 3n), Rational.ZERO), { exact: 'decimal', precision: 4 }), '0.3333');
  assert.equal(toLatex(evaluate('0.1+0.2')), '0.3');
  assert.equal(toLatex(evaluate('0.1+0.2'), { exact: 'fraction' }), '\\frac{3}{10}');
});

test('LaTeX scientific, special and polar output', () => {
  assert.equal(toLatex(Complex.fromFloat(12345, 0), { precision: 4, notation: 'scientific' }), '1.235\\times 10^{4}');
  assert.equal(toLatex(Complex.fromFloat(0.000123, 0), { precision: 4, notation: 'scientific' }), '1.23\\times 10^{-4}');
  assert.equal(toLatex(Complex.fromFloat(12345, -0.000123), { precision: 4, notation: 'scientific' }), '1.235\\times 10^{4}-1.23\\times 10^{-4}i');
  assert.equal(toLatex(Complex.fromFloat(Infinity, 0)), '\\infty');
  assert.equal(toLatex(Complex.fromFloat(-Infinity, 0)), '-\\infty');
  assert.equal(toLatex(Complex.fromFloat(NaN, 0)), '\\mathrm{NaN}');
  const z = new Complex(3, 4);
  assert.equal(
    toLatex(z, { form: 'polar', angleUnit: 'deg' }),
    '5\\left(\\cos 53.1301023542^\\circ+i\\sin 53.1301023542^\\circ\\right)',
  );
  assert.equal(toLatex(z, { form: 'polar', angleUnit: 'rad', polarSyntax: 'exp' }), '5e^{i0.927295218002}');
  assert.equal(toLatex(z, { form: 'polar', angleUnit: 'deg', polarSyntax: 'angle' }), '5\\angle 53.1301023542^\\circ');
  assert.equal(
    toLatex(z, { form: 'polar', angleUnit: 'deg', polarSyntax: 'cis' }),
    '5\\operatorname{cis}\\left(53.1301023542^\\circ\\right)',
  );
});

test('formatting option validation', () => {
  assert.throws(() => formatComplex(Complex.ONE, { precision: 0 }), RangeError);
  assert.throws(() => formatComplex(Complex.ONE, { notation: 'bad' }), RangeError);
  assert.throws(() => formatComplex(Complex.ONE, { rounding: 'bad' }), RangeError);
  assert.throws(() => formatComplex(Complex.ONE, { exact: 'bad' }), RangeError);
  assert.throws(() => formatComplex(Complex.ONE, { form: 'bad' }), RangeError);
  assert.throws(() => formatComplex(Complex.ONE, { form: 'polar', angleUnit: 'turns' }), RangeError);
  assert.throws(() => formatComplex(Complex.ONE, { form: 'polar', polarSyntax: 'bad' }), RangeError);
  assert.throws(() => toLatex(Complex.ONE, { form: 'bad' }), RangeError);
});
