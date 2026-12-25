import test from 'node:test';
import assert from 'node:assert/strict';
import {
  Rational,
  Q,
  gcdBig,
  lcmBig,
  isqrtBig,
  irootExact,
  factorBigInt,
  divisorsBigInt,
  radicalDecompose,
  rootParts,
} from '../../app/js/core/cas/index.js';

test('rational parsing of decimals, fractions and scientific notation', () => {
  assert.equal(Rational.parse('0.1').toString(), '1/10');
  assert.equal(Rational.parse('-0.25').toString(), '-1/4');
  assert.equal(Rational.parse('.5').toString(), '1/2');
  assert.equal(Rational.parse('1.2e3').toString(), '1200');
  assert.equal(Rational.parse('2.5E-2').toString(), '1/40');
  assert.equal(Rational.parse('-3/4').toString(), '-3/4');
  assert.equal(Rational.parse(' 6 / -8 ').toString(), '-3/4');
  assert.equal(Rational.parse('0.0').toString(), '0');
  assert.equal(Rational.of(0.1).toString(), '1/10');
  assert.equal(Rational.of(3n).toString(), '3');
  assert.throws(() => Rational.parse('abc'), /Invalid number/);
  assert.throws(() => Rational.parse('1/0'), /Division by zero/);
  assert.throws(() => new Rational(1n, 0n), /Division by zero/);
});

test('exact arithmetic: 0.1 + 0.2 = 3/10 and 1/3 + 1/6 = 1/2', () => {
  assert.equal(Rational.parse('0.1').add(Rational.parse('0.2')).toString(), '3/10');
  assert.equal(Rational.parse('1/3').add(Rational.parse('1/6')).toString(), '1/2');
  const a = Q(3, 4);
  const b = Q(-2, 5);
  assert.equal(a.add(b).toString(), '7/20');
  assert.equal(a.sub(b).toString(), '23/20');
  assert.equal(a.mul(b).toString(), '-3/10');
  assert.equal(a.div(b).toString(), '-15/8');
  assert.equal(a.neg().toString(), '-3/4');
  assert.equal(a.abs().toString(), '3/4');
  assert.equal(a.inv().toString(), '4/3');
  assert.equal(Q(2, 3).pow(3).toString(), '8/27');
  assert.equal(Q(2, 3).pow(-2).toString(), '9/4');
  assert.equal(Q(0).pow(0).toString(), '1');
  assert.throws(() => Q(0).pow(-1), /Zero cannot be raised/);
  assert.throws(() => a.div(0), /Division by zero/);
  assert.equal(Q(1, 2).add(Q(1, 3)).add(Q(1, 6)).isOne(), true);
  assert.equal(Q(-1, 2).compare(Q(-2, 3)), 1);
  assert.equal(Q(1, 2).equals(Q(2, 4)), true);
  assert.equal(Q(1, 2).isInteger(), false);
  assert.equal(Q(8, 4).isInteger(), true);
  assert.equal(Q(8, 4).toBigIntExact(), 2n);
});

test('exact rational powers and roots', () => {
  assert.equal(Q(4).powRational(Q(1, 2)).toString(), '2');
  assert.equal(Q(8).powRational(Q(1, 3)).toString(), '2');
  assert.equal(Q(16).powRational(Q(3, 2)).toString(), '64');
  assert.equal(Q(81, 16).powRational(Q(1, 4)).toString(), '3/2');
  assert.equal(Q(-8).powRational(Q(1, 3)).toString(), '-2');
  assert.equal(Q(-8).powRational(Q(2, 3)).toString(), '4');
  assert.equal(Q(-4).powRational(Q(1, 2)), null);
  assert.equal(Q(12).powRational(Q(1, 2)), null);
  assert.equal(Q(12).powRational(Q(5, 2)), null);
  assert.equal(Q(0).powRational(Q(1, 2)).toString(), '0');
});

test('radical extraction produces square-free radicands', () => {
  const check = (base, exp, coeff, radicand, rootIndex) => {
    const d = radicalDecompose(Rational.parse(base), Rational.parse(exp));
    assert.ok(d, `${base}^${exp}`);
    assert.equal(d.coeff.toString(), coeff, `${base}^${exp} coeff`);
    assert.equal(d.radicand.toString(), radicand, `${base}^${exp} radicand`);
    assert.equal(d.rootIndex, rootIndex, `${base}^${exp} index`);
  };
  check('8', '1/2', '2', '2', 2);
  check('12', '1/2', '2', '3', 2);
  check('8', '-1/2', '1/4', '2', 2);
  check('2', '3/2', '2', '2', 2);
  check('12', '2/3', '2', '18', 3);
  check('12', '5/2', '288', '3', 2);
  check('1/2', '1/2', '1/2', '2', 2);
  check('2/9', '1/2', '1/3', '2', 2);
  check('16', '1/2', '4', '1', 2);
  assert.equal(radicalDecompose(Q(-4), Q(1, 2)), null);
  const parts = rootParts(Q(72), 2);
  assert.equal(parts.coeff.toString(), '6');
  assert.equal(parts.radicand, 2n);
});

test('BigInt utilities: gcd, lcm, roots, factorisation, divisors', () => {
  assert.equal(gcdBig(48n, 18n), 6n);
  assert.equal(gcdBig(-48n, 18n), 6n);
  assert.equal(lcmBig(4n, 6n), 12n);
  assert.equal(isqrtBig(0n), 0n);
  assert.equal(isqrtBig(1n), 1n);
  assert.equal(isqrtBig(99n), 9n);
  assert.equal(isqrtBig(1000000000000000000000000n), 1000000000000n);
  assert.equal(irootExact(27n, 3n), 3n);
  assert.equal(irootExact(-27n, 3n), -3n);
  assert.equal(irootExact(16n, 3n), null);
  assert.equal(irootExact(16n, 2n), 4n);
  const f = factorBigInt(360n);
  assert.equal(f.get(2n), 3);
  assert.equal(f.get(3n), 2);
  assert.equal(f.get(5n), 1);
  assert.deepEqual(divisorsBigInt(36n).map(String), ['1', '2', '3', '4', '6', '9', '12', '18', '36']);
  assert.deepEqual(divisorsBigInt(1n), [1n]);
  assert.equal(factorBigInt(97n).get(97n), 1);
  assert.equal(factorBigInt(1000003n * 1000033n).size, 2);
});

test('decimal formatting is exact for terminating decimals and rounds cleanly', () => {
  assert.equal(Q(3, 10).toDecimalString(), '0.3');
  assert.equal(Q(1, 8).toDecimalString(), '0.125');
  assert.equal(Q(-1, 8).toDecimalString(), '-0.125');
  assert.equal(Q(1, 2).toDecimalString(), '0.5');
  assert.equal(Q(1, 3).toDecimalString(12), '0.333333333333');
  assert.equal(Q(2, 3).toDecimalString(4), '0.6667');
  assert.equal(Q(1, 6).toDecimalString(3), '0.167');
  assert.equal(Q(999, 1000).toDecimalString(2), '1');
  assert.equal(Q(1, 100000000000000000000n).toDecimalString(12), '0.00000000000000000001');
  assert.equal(Q(3628800).toDecimalString(), '3628800');
  assert.equal(Q(0).toDecimalString(), '0');
  assert.equal(Q(-1, 300).toDecimalString(2), '-0.0033');
  assert.equal(Q(22, 7).toDecimalString(6), '3.14286');
});
