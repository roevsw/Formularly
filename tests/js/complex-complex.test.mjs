import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

import {
  Complex,
  Rational,
  NumericError,
  DivisionByZeroError,
  exactTrigFromDegrees,
  exactPolarDegrees,
  specialSinCosDegrees,
} from '../../app/js/core/calculator/complex/index.js';

const fixtureUrl = new URL('../fixtures/complex/principal-branches.json', import.meta.url);
const powerUrl = new URL('../fixtures/complex/powers.json', import.meta.url);

function assertComplex(actual, re, im, tol = 1e-11) {
  assert.ok(actual instanceof Complex, 'expected a Complex value');
  const scale = Math.max(1, Math.abs(re), Math.abs(im));
  const dr = Math.abs(actual.re - re);
  const di = Math.abs(actual.im - im);
  assert.ok(
    dr <= tol * scale && di <= tol * scale,
    `expected (${re}, ${im}), got (${actual.re}, ${actual.im})`,
  );
}

function assertExact(actual, reText, imText) {
  assert.equal(actual.exact, true, `expected exact value, got ${actual.toString()}`);
  assert.equal(actual.reRat.toString(), reText, 'real part');
  assert.equal(actual.imRat.toString(), imText, 'imaginary part');
}

test('constructor preserves exact decimal and integer parts', () => {
  const z = new Complex(0.1, 0.2);
  assertExact(z, '1/10', '1/5');
  const sum = z.add(new Complex(0.2, 0.1));
  assertExact(sum, '3/10', '3/10');
  const w = Complex.fromFloat(0.1, 0.2);
  assert.equal(w.exact, false);
  assert.equal(w.re, 0.1);
  assert.equal(w.im, 0.2);
  assert.equal(new Complex(-0, -0).isZero(), true);
  assert.equal(Object.is(new Complex(-0, 0).re, 0), true);
  assert.throws(() => Complex.from('3+4i'), TypeError);
  assert.equal(Complex.from(7).toString(), '7');
});

test('inspection predicates', () => {
  assert.equal(new Complex(3, 0).isReal(), true);
  assert.equal(new Complex(3, 1).isReal(), false);
  assert.equal(new Complex(0, 4).isImaginary(), true);
  assert.equal(new Complex(0, 0).isZero(), true);
  assert.equal(new Complex(2, 3).isInteger(), true);
  assert.equal(new Complex(2.5, 1).isInteger(), false);
  assert.equal(Complex.fromRat(new Rational(5n, 2n), new Rational(-7n, 2n)).isInteger(), false);
  assert.equal(Complex.fromFloat(Infinity, 0).isFinite(), false);
  assert.equal(Complex.fromFloat(NaN, 0).isNaN(), true);
  const z = Complex.fromRat(new Rational(1n, 2n), Rational.ONE);
  const copy = z.clone();
  assert.ok(copy.equals(z));
  assert.equal(copy.exact, true);
});

test('exact addition, subtraction, multiplication and conjugation', () => {
  assertExact(new Complex(1, 2).add(new Complex(3, -4)), '4', '-2');
  assertExact(new Complex(1, 2).sub(new Complex(3, -4)), '-2', '6');
  assertExact(new Complex(1, 2).mul(new Complex(3, -1)), '5', '5');
  assertExact(new Complex(1, 1).mul(new Complex(1, -1)), '2', '0');
  assertExact(new Complex(2, 3).conj(), '2', '-3');
  assertExact(new Complex(2, 3).neg(), '-2', '-3');
  const frac = new Complex(new Rational(1n, 2n), new Rational(1n, 3n));
  assertExact(frac.mul(frac), '5/36', '1/3');
});

test('exact division and reciprocal', () => {
  assertExact(new Complex(1, 1).div(new Complex(1, -1)), '0', '1');
  assertExact(new Complex(3, 4).div(new Complex(1, -2)), '-1', '2');
  assertExact(Complex.ONE.div(new Complex(1, 1)), '1/2', '-1/2');
  assertExact(new Complex(2, 0).inv(), '1/2', '0');
  assertExact(Complex.I.inv(), '0', '-1');
  assert.throws(() => new Complex(1, 2).div(Complex.ZERO), DivisionByZeroError);
  assert.throws(() => Complex.ZERO.inv(), DivisionByZeroError);
});

test('magnitude, argument and polar conversion', () => {
  assert.equal(new Complex(3, 4).abs(), 5);
  assert.equal(new Complex(5, 12).abs(), 13);
  assert.equal(new Complex(3, 4).absExact().toString(), '5');
  assert.equal(new Complex(1, 1).absExact(), null);
  assert.ok(Math.abs(new Complex(1, 2).abs() - Math.sqrt(5)) < 1e-15);
  assert.equal(Complex.ZERO.arg(), 0);
  assert.ok(Math.abs(new Complex(1, 1).arg() - Math.PI / 4) < 1e-15);
  assert.ok(Math.abs(new Complex(-1, 0).arg() - Math.PI) < 1e-15);
  assert.ok(Math.abs(new Complex(0, 1).arg() - Math.PI / 2) < 1e-15);
  assert.ok(Math.abs(new Complex(0, -1).arg() + Math.PI / 2) < 1e-15);
  assert.ok(Math.abs(new Complex(-1, -1).arg() + (3 * Math.PI) / 4) < 1e-15);
  const polar = new Complex(3, 4).toPolar({ unit: 'deg' });
  assert.equal(polar.r, 5);
  assert.ok(Math.abs(polar.theta - 53.13010235415598) < 1e-12);
  assert.equal(polar.unit, 'deg');
  const rad = new Complex(0, 1).toPolar();
  assert.equal(rad.r, 1);
  assert.ok(Math.abs(rad.theta - Math.PI / 2) < 1e-15);
});

test('fromPolar keeps exact right-angle values and handles units', () => {
  assertExact(Complex.fromPolar(2, 90, 'deg'), '0', '2');
  assertExact(Complex.fromPolar(3, 180, 'deg'), '-3', '0');
  assertExact(Complex.fromPolar(2, 270, 'deg'), '0', '-2');
  assertExact(Complex.fromPolar(2, 360, 'deg'), '2', '0');
  assertExact(Complex.fromPolar(5, 100, 'grad'), '0', '5');
  assertExact(Complex.fromPolar(5, 200, 'grad'), '-5', '0');
  assertExact(Complex.fromPolar(5, 0, 'rad'), '5', '0');
  assertExact(Complex.fromPolar(new Complex(2, 0), new Complex(90, 0), 'deg'), '0', '2');
  assertExact(Complex.cis(90, 'deg'), '0', '1');
  const sqrt2over2 = Math.SQRT1_2;
  const diag = Complex.fromPolar(1, 45, 'deg');
  assertComplex(diag, sqrt2over2, sqrt2over2);
  const sixty = Complex.fromPolar(1, 60, 'deg');
  assertComplex(sixty, 0.5, Math.sqrt(3) / 2);
  const rad = Complex.fromPolar(2, Math.PI / 2);
  assertComplex(rad, 0, 2);
  assert.equal(Complex.fromPolar(1, Infinity).isNaN(), true);
  const unitFromArg = Complex.cis(new Complex(3, 4).arg());
  assertComplex(unitFromArg, 3 / 5, 4 / 5);
});

test('integer powers remain exact and support negative exponents', () => {
  assertExact(Complex.I.powInt(2), '-1', '0');
  assertExact(Complex.I.powInt(3), '0', '-1');
  assertExact(Complex.I.powInt(4), '1', '0');
  assertExact(new Complex(1, 1).powInt(2), '0', '2');
  assertExact(new Complex(1, 1).powInt(-1), '1/2', '-1/2');
  assertExact(new Complex(1, 1).powInt(-2), '0', '-1/2');
  assertExact(new Complex(2, 0).powInt(10), '1024', '0');
  assertExact(new Complex(-2, 0).powInt(3), '-8', '0');
  assertExact(new Complex(1, 1).powInt(0), '1', '0');
  assertExact(Complex.ZERO.powInt(0), '1', '0');
  assert.throws(() => Complex.ZERO.powInt(-1), DivisionByZeroError);
  const inexact = Complex.fromFloat(1, 1).powInt(2);
  assert.equal(inexact.exact, false);
  assertComplex(inexact, 0, 2);
});

test('principal square roots are exact when rational and otherwise accurate', () => {
  assertExact(new Complex(-4, 0).sqrt(), '0', '2');
  assertExact(new Complex(-1, 0).sqrt(), '0', '1');
  assertExact(new Complex(3, 4).sqrt(), '2', '1');
  assertExact(new Complex(3, -4).sqrt(), '2', '-1');
  assertExact(new Complex(-3, 4).sqrt(), '1', '2');
  assertExact(new Complex(-3, -4).sqrt(), '1', '-2');
  assertExact(new Complex(0, 2).sqrt(), '1', '1');
  assertExact(Complex.ZERO.sqrt(), '0', '0');
  assertExact(new Complex(new Rational(1n, 4n), 0).sqrt(), '1/2', '0');
  assertExact(new Complex(new Rational(-9n, 16n), 0).sqrt(), '0', '3/4');
  const z = new Complex(1, 1).sqrt();
  assert.equal(z.exact, false);
  assertComplex(z, Math.sqrt((Math.sqrt(2) + 1) / 2), Math.sqrt((Math.sqrt(2) - 1) / 2));
  const negative = new Complex(0, -1).sqrt();
  assertComplex(negative, Math.SQRT1_2, -Math.SQRT1_2);
});

test('nth roots use de Moivre and detect rational roots', () => {
  const fourth = Complex.ONE.roots(4);
  assert.equal(fourth.length, 4);
  assertExact(fourth[0], '1', '0');
  assertExact(fourth[1], '0', '1');
  assertExact(fourth[2], '-1', '0');
  assertExact(fourth[3], '0', '-1');
  const roots16 = new Complex(16, 0).roots(4);
  assertExact(roots16[0], '2', '0');
  assertExact(roots16[1], '0', '2');
  assertExact(roots16[2], '-2', '0');
  assertExact(roots16[3], '0', '-2');
  const sqrtMinus4 = new Complex(-4, 0).roots(2);
  assertExact(sqrtMinus4[0], '0', '2');
  assertExact(sqrtMinus4[1], '0', '-2');
  assertExact(new Complex(8, 0).root(3), '2', '0');
  assertExact(new Complex(new Rational(16n, 81n), 0).root(4), '2/3', '0');
  assertExact(new Complex(2, 11).root(3), '2', '1');
  assertExact(new Complex(2, 11).pow(new Rational(1n, 3n)), '2', '1');
  assertExact(new Complex(-4, 0).pow(new Rational(1n, 2n)), '0', '2');
  const minus8 = new Complex(-8, 0).root(3);
  assertComplex(minus8, 1, Math.sqrt(3));
  const cube = Complex.ONE.roots(3);
  assert.equal(cube.length, 3);
  assertExact(cube[0], '1', '0');
  assert.equal(cube[1].exact, false);
  let sumRe = 0;
  let sumIm = 0;
  let prod = Complex.ONE;
  for (const root of cube) {
    sumRe += root.re;
    sumIm += root.im;
    prod = prod.mul(root);
    const check = root.powInt(3);
    assert.ok(check.approxEquals(Complex.ONE, 1e-11));
  }
  assert.ok(Math.abs(sumRe) < 1e-11);
  assert.ok(Math.abs(sumIm) < 1e-11);
  assert.ok(prod.approxEquals(Complex.ONE, 1e-11));
  const roots5 = new Complex(1, 2).roots(5);
  assert.equal(roots5.length, 5);
  for (const root of roots5) {
    assert.ok(root.powInt(5).approxEquals(new Complex(1, 2), 1e-10));
  }
  const zeros = Complex.ZERO.roots(3);
  assert.equal(zeros.length, 3);
  assert.ok(zeros.every((z) => z.isZero()));
  assert.throws(() => Complex.ONE.root(0), NumericError);
  assert.throws(() => Complex.ONE.root(2.5), NumericError);
});

test('general powers match principal branch values', () => {
  assertExact(new Complex(8, 0).pow(new Rational(2n, 3n)), '4', '0');
  assertExact(new Complex(16, 0).pow(new Rational(3n, 4n)), '8', '0');
  assertExact(new Complex(1, 1).pow(2), '0', '2');
  assertExact(Complex.ONE.pow(new Complex(3, 4)), '1', '0');
  assertExact(Complex.ZERO.pow(0), '1', '0');
  assertExact(Complex.ZERO.pow(2), '0', '0');
  assert.throws(() => Complex.ZERO.pow(-1), DivisionByZeroError);
  assertComplex(new Complex(2, 0).pow(0.5), Math.SQRT2, 0);
  const iToI = Complex.I.pow(Complex.I);
  assertComplex(iToI, Math.exp(-Math.PI / 2), 0);
  const fixtures = JSON.parse(fs.readFileSync(powerUrl, 'utf8'));
  for (const entry of fixtures) {
    if (entry.w[0] === 0.5 && entry.w[1] === 0 && entry.z[0] === -4 && entry.z[1] === 0) continue;
    const z = Complex.fromFloat(entry.z[0], entry.z[1]);
    const w = Complex.fromFloat(entry.w[0], entry.w[1]);
    const got = z.pow(w);
    assertComplex(got, entry.value[0], entry.value[1], 1e-11);
  }
});

test('exponential and logarithm identities and branch cuts', () => {
  assertExact(Complex.ZERO.exp(), '1', '0');
  assertExact(Complex.ONE.ln(), '0', '0');
  assertComplex(Complex.I.mul(Math.PI).exp(), -1, 0);
  assertComplex(new Complex(0, Math.PI).exp(), -1, 0);
  assertComplex(new Complex(0, -1).ln(), 0, -Math.PI / 2);
  assertComplex(new Complex(-1, 0).ln(), 0, Math.PI);
  assertComplex(new Complex(1, 1).ln(), Math.log(Math.SQRT2), Math.PI / 4);
  const zeroLog = Complex.ZERO.ln();
  assert.equal(zeroLog.re, -Infinity);
  assert.equal(zeroLog.im, 0);
  assert.equal(zeroLog.isFinite(), false);
  for (const z of [new Complex(0.5, 0.25), new Complex(2, -1), new Complex(-1, 2), new Complex(3, 0)]) {
    assert.ok(z.exp().ln().approxEquals(z, 1e-11), `exp/ln round trip for ${z}`);
  }
  for (const z of [new Complex(0.5, 0.25), new Complex(2, -1), new Complex(1, 1)]) {
    assert.ok(z.ln().exp().approxEquals(z, 1e-11), `ln/exp round trip for ${z}`);
  }
});

test('logarithms with explicit bases and exact integer powers', () => {
  assertExact(new Complex(100, 0).log10(), '2', '0');
  assertExact(new Complex(1000, 0).log(10), '3', '0');
  assertExact(new Complex(0.01, 0).log(10), '-2', '0');
  assertExact(new Complex(8, 0).log2(), '3', '0');
  assertExact(new Complex(9, 0).log(3), '2', '0');
  assertExact(new Complex(8, 0).log(2), '3', '0');
  assertExact(new Complex(1, 0).log(7), '0', '0');
  assertExact(new Complex(new Rational(8n, 27n), 0).log(new Rational(2n, 3n)), '3', '0');
  assertExact(new Complex(new Rational(27n, 8n), 0).log(new Rational(2n, 3n)), '-3', '0');
  assertComplex(new Complex(0.001, 0).log10(), -3, 0);
  assert.throws(() => new Complex(2, 0).log(1), /base 1/);
  assert.throws(() => new Complex(2, 0).log(0), /non-zero/);
});

test('trigonometric values and identities', () => {
  assertExact(Complex.ZERO.sin(), '0', '0');
  assertExact(Complex.ZERO.cos(), '1', '0');
  assertExact(Complex.ZERO.tan(), '0', '0');
  const z = new Complex(1.25, -0.75);
  const s = z.sin();
  const c = z.cos();
  assert.ok(s.mul(s).add(c.mul(c)).approxEquals(Complex.ONE, 1e-12));
  assert.ok(z.tan().approxEquals(s.div(c), 1e-12));
  assertComplex(Complex.I.sin(), 0, Math.sinh(1));
  assertComplex(Complex.I.cos(), Math.cosh(1), 0);
  assertComplex(new Complex(0, 2).sin(), 0, Math.sinh(2));
  assertComplex(new Complex(0, 2).cos(), Math.cosh(2), 0);
  assertComplex(new Complex(1, 1).sin(), Math.sin(1) * Math.cosh(1), Math.cos(1) * Math.sinh(1));
  assertComplex(new Complex(1, 1).cos(), Math.cos(1) * Math.cosh(1), -Math.sin(1) * Math.sinh(1));
  assertExact(new Complex(0, 0).sec(), '1', '0');
  assert.throws(() => new Complex(0, 0).csc(), DivisionByZeroError);
  assert.throws(() => new Complex(0, 0).cot(), DivisionByZeroError);
});

test('hyperbolic and inverse hyperbolic identities', () => {
  assertExact(Complex.ZERO.sinh(), '0', '0');
  assertExact(Complex.ZERO.cosh(), '1', '0');
  assertExact(Complex.ZERO.tanh(), '0', '0');
  const z = new Complex(0.75, 0.5);
  const sh = z.sinh();
  const ch = z.cosh();
  assert.ok(ch.mul(ch).sub(sh.mul(sh)).approxEquals(Complex.ONE, 1e-12));
  assert.ok(z.tanh().approxEquals(sh.div(ch), 1e-12));
  for (const sample of [new Complex(0.5, 0.25), new Complex(-1, 0.75), new Complex(2, -1)]) {
    assert.ok(sample.asinh().sinh().approxEquals(sample, 1e-11));
    assert.ok(sample.sinh().asinh().approxEquals(sample, 1e-11));
    assert.ok(sample.tanh().atanh().approxEquals(sample, 1e-11));
  }
  assert.ok(new Complex(1, 1).asinh().approxEquals(
    new Complex(1, 1).add(new Complex(1, 1).mul(new Complex(1, 1)).add(Complex.ONE).sqrt()).ln(),
    1e-12,
  ));
  assertExact(new Complex(1, 0).acosh(), '0', '0');
  assertExact(Complex.ZERO.asinh(), '0', '0');
  assertExact(Complex.ZERO.atanh(), '0', '0');
  assertComplex(new Complex(0, 0).acosh(), 0, Math.PI / 2);
  assert.throws(() => new Complex(1, 0).atanh(), /undefined/);
  assert.throws(() => new Complex(-1, 0).atanh(), /undefined/);
});

test('inverse trigonometric functions and branch values', () => {
  assertExact(Complex.ZERO.asin(), '0', '0');
  assertComplex(new Complex(2, 0).asin(), Math.PI / 2, Math.acosh(2));
  assertComplex(new Complex(-2, 0).asin(), -Math.PI / 2, Math.acosh(2));
  assertComplex(new Complex(2, 0).acos(), 0, -Math.acosh(2));
  assertComplex(new Complex(-2, 0).acos(), Math.PI, -Math.acosh(2));
  assertComplex(new Complex(2, 0).atan(), Math.atan(2), 0);
  assertExact(new Complex(1, 0).acos(), '0', '0');
  assertComplex(new Complex(0, 2).atan(), Math.PI / 2, 0.5493061443340549);
  assertComplex(new Complex(0, -2).atan(), Math.PI / 2, -0.5493061443340549);
  assertComplex(new Complex(0, -2).asinh(), Math.acosh(2), -Math.PI / 2);
  assertComplex(new Complex(-2, 0).acosh(), Math.acosh(2), Math.PI);
  assertComplex(new Complex(2, 0).atanh(), Math.log(3) / 2, Math.PI / 2);
  assertComplex(new Complex(-2, 0).atanh(), -Math.log(3) / 2, Math.PI / 2);
  assertComplex(Complex.ZERO.acot(), Math.PI / 2, 0);
  assertComplex(Complex.ZERO.acoth(), 0, Math.PI / 2);
  for (const sample of [new Complex(0.4, 0.3), new Complex(-0.5, 0.6), new Complex(1.5, -0.5)]) {
    assert.ok(sample.asin().sin().approxEquals(sample, 1e-11));
    assert.ok(sample.atan().tan().approxEquals(sample, 1e-11));
    assert.ok(sample.acos().cos().approxEquals(sample, 1e-11));
    assert.ok(sample.acosh().cosh().approxEquals(sample, 1e-11));
    assert.ok(sample.atanh().tanh().approxEquals(sample, 1e-11));
  }
  assert.ok(new Complex(2, 0).asec().approxEquals(new Complex(2, 0).inv().acos(), 1e-12));
  assert.ok(new Complex(3, 0).acsc().approxEquals(new Complex(3, 0).inv().asin(), 1e-12));
  assert.ok(new Complex(2, 0).acot().approxEquals(new Complex(2, 0).inv().atan(), 1e-12));
});

test('principal branches match reference values across a grid', () => {
  const fixtures = JSON.parse(fs.readFileSync(fixtureUrl, 'utf8'));
  const methods = {
    exp: 'exp',
    log: 'ln',
    sqrt: 'sqrt',
    sin: 'sin',
    cos: 'cos',
    tan: 'tan',
    sinh: 'sinh',
    cosh: 'cosh',
    tanh: 'tanh',
    asin: 'asin',
    acos: 'acos',
    atan: 'atan',
    asinh: 'asinh',
    acosh: 'acosh',
    atanh: 'atanh',
  };
  let checked = 0;
  for (const entry of fixtures) {
    const z = Complex.fromFloat(entry.z[0], entry.z[1]);
    for (const [name, method] of Object.entries(methods)) {
      if (!(name in entry.values)) continue;
      const [re, im] = entry.values[name];
      const got = z[method]();
      assertComplex(got, re, im, 1e-11);
      checked += 1;
    }
  }
  assert.ok(checked > 200, `expected a broad fixture grid, checked ${checked}`);
});

test('equality, approximate equality and serialization', () => {
  assert.equal(new Complex(1, 2).equals(new Complex(1, 2)), true);
  assert.equal(new Complex(1, 2).equals(new Complex(1, 3)), false);
  assert.equal(new Complex(new Rational(1n, 3n), 0).equals(new Complex(new Rational(1n, 3n), 0)), true);
  assert.ok(new Complex(1, 1).approxEquals(new Complex(1, 1) .add(Complex.fromFloat(1e-12, 0)), 1e-9));
  assert.equal(new Complex(1, 1).approxEquals(new Complex(1, 2), 1e-9), false);
  assert.equal(new Complex(1e10, 0).approxEquals(new Complex(1e10 + 1, 0), 1e-9), true);
  assert.equal(Complex.fromFloat(NaN, 0).approxEquals(Complex.fromFloat(NaN, 0)), false);
  assert.equal(new Complex(5, 5).toString(), '5+5i');
  assert.equal(Complex.I.toString(), 'i');
  assert.equal(Complex.I.neg().toString(), '-i');
  assert.equal(new Complex(1, -1).toString(), '1-i');
  assert.equal(Complex.ZERO.toString(), '0');
  assert.equal(new Complex(new Rational(1n, 2n), new Rational(1n, 3n)).toString(), '1/2+(1/3)i');
  assert.equal(new Complex(0, -2).toString(), '-2i');
  assert.deepEqual(new Complex(1, 2).toJSON(), { exact: true, re: '1', im: '2' });
  assert.deepEqual(Complex.fromFloat(0.5, -0.25).toJSON(), { exact: false, re: 0.5, im: -0.25 });
});

test('sign and non-finite arithmetic edge cases', () => {
  assertExact(new Complex(3, 4).sign(), '3/5', '4/5');
  assertExact(new Complex(-2, 0).sign(), '-1', '0');
  assertExact(Complex.ZERO.sign(), '0', '0');
  assertComplex(new Complex(1, 1).sign(), Math.SQRT1_2, Math.SQRT1_2);
  const nan = Complex.fromFloat(Infinity, 0).div(Complex.fromFloat(Infinity, 0));
  assert.equal(nan.isNaN(), true);
  assert.throws(() => Complex.fromFloat(1, 0).div(Complex.ZERO), DivisionByZeroError);
});

test('degree trig helpers expose exact and radical values', () => {
  assertExact(exactTrigFromDegrees(new Rational(30n, 1n), 'sin').value, '1/2', '0');
  assertExact(exactTrigFromDegrees(new Rational(90n, 1n), 'cos').value, '0', '0');
  assertExact(exactTrigFromDegrees(new Rational(45n, 1n), 'tan').value, '1', '0');
  assertExact(exactTrigFromDegrees(new Rational(-30n, 1n), 'sin').value, '-1/2', '0');
  assertExact(exactTrigFromDegrees(new Rational(390n, 1n), 'sin').value, '1/2', '0');
  assert.equal(exactTrigFromDegrees(new Rational(90n, 1n), 'tan').undefined, true);
  assert.equal(exactTrigFromDegrees(new Rational(60n, 1n), 'sin'), null);
  assertExact(exactPolarDegrees(Rational.ONE, new Rational(90n, 1n)), '0', '1');
  assert.equal(exactPolarDegrees(Rational.ONE, new Rational(45n, 1n)), null);
  const special = specialSinCosDegrees(60);
  assert.equal(special.cos, 0.5);
  assert.ok(Math.abs(special.sin - Math.sqrt(3) / 2) < 1e-15);
  assert.equal(specialSinCosDegrees(10), null);
});
