import test from 'node:test';
import assert from 'node:assert/strict';
import * as R from '../../app/js/core/solver/rational.js';

test('rational normalization and arithmetic', () => {
  assert.equal(R.toString(R.rational(6, 8)), '3/4');
  assert.equal(R.toString(R.rational(3, -6)), '-1/2');
  assert.equal(R.toString(R.rational(0, -5)), '0');
  assert.equal(R.toString(R.add(R.rational(1, 3), R.rational(1, 6))), '1/2');
  assert.equal(R.toString(R.sub(R.rational(1, 2), R.rational(1, 3))), '1/6');
  assert.equal(R.toString(R.mul(R.rational(2, 3), R.rational(9, 4))), '3/2');
  assert.equal(R.toString(R.div(R.rational(2, 3), R.rational(4, 5))), '5/6');
  assert.equal(R.toString(R.neg(R.rational(2, 3))), '-2/3');
  assert.equal(R.toString(R.abs(R.rational(-2, 3))), '2/3');
  assert.equal(R.toString(R.inv(R.rational(-2, 3))), '-3/2');
  assert.equal(R.toString(R.powInt(R.rational(2, 3), 3)), '8/27');
  assert.equal(R.toString(R.powInt(R.rational(2, 3), -2)), '9/4');
  assert.equal(R.toString(R.powInt(R.rational(5, 7), 0)), '1');
  assert.throws(() => R.div(R.ONE, R.ZERO), RangeError);
  assert.throws(() => R.rational(1, 0), RangeError);
  assert.throws(() => R.inv(R.ZERO), RangeError);
});

test('exact decimals: 0.1 + 0.2 is exactly 3/10', () => {
  const sum = R.add(R.fromNumber(0.1), R.fromNumber(0.2));
  assert.equal(R.toString(sum), '3/10');
  assert.equal(R.toNumber(sum), 0.3);
  assert.equal(R.toString(R.parseRational('0.3')), '3/10');
  assert.equal(R.toString(R.parseRational('1e-3')), '1/1000');
  assert.equal(R.toString(R.parseRational('.25')), '1/4');
  assert.equal(R.toString(R.parseRational('-12.5e2')), '-1250');
  assert.equal(R.toString(R.parseRational('6/8')), '3/4');
  assert.equal(R.toString(R.parseRational(' -1.5 / 0.5 ')), '-3');
  assert.throws(() => R.parseDecimal('abc'), SyntaxError);
});

test('comparison helpers', () => {
  assert.equal(R.cmp(R.rational(1, 2), R.rational(2, 3)), -1);
  assert.equal(R.cmp(R.rational(4, 6), R.rational(2, 3)), 0);
  assert.equal(R.cmp(R.rational(3, 2), R.rational(2, 3)), 1);
  assert.equal(R.sign(R.rational(-3, 4)), -1);
  assert.equal(R.sign(R.ZERO), 0);
  assert.equal(R.sign(R.rational(3, 4)), 1);
  assert.ok(R.eq(R.rational(2, 4), R.rational(1, 2)));
  assert.ok(R.isInteger(R.rational(8, 4)));
  assert.ok(!R.isInteger(R.rational(8, 3)));
  assert.equal(R.toString(R.min(R.rational(1, 2), R.rational(1, 3))), '1/3');
  assert.equal(R.toString(R.max(R.rational(1, 2), R.rational(1, 3))), '1/2');
});

test('integer gcd, lcm, divisors and square-free parts', () => {
  assert.equal(R.gcd(48n, 18n), 6n);
  assert.equal(R.gcd(-48n, 18n), 6n);
  assert.equal(R.lcm(4n, 6n), 12n);
  assert.deepEqual(R.divisors(12n), [1n, 2n, 3n, 4n, 6n, 12n]);
  assert.deepEqual(R.divisors(-6n), [1n, 2n, 3n, 6n]);
  assert.deepEqual(R.squareFreePart(72n), { outside: 6n, inside: 2n });
  assert.deepEqual(R.squareFreePart(12n), { outside: 2n, inside: 3n });
  assert.deepEqual(R.squareFreePart(8n), { outside: 2n, inside: 2n });
  assert.deepEqual(R.squareFreePart(1n), { outside: 1n, inside: 1n });
  const f = R.factorInteger(360n);
  assert.equal(f.get(2n), 3);
  assert.equal(f.get(3n), 2);
  assert.equal(f.get(5n), 1);
});

test('exact roots', () => {
  assert.equal(R.toString(R.sqrtExact(R.rational(9, 16))), '3/4');
  assert.equal(R.sqrtExact(R.rational(2)), null);
  assert.equal(R.sqrtExact(R.rational(-4)), null);
  assert.equal(R.toString(R.nthRootExact(R.rational(-8), 3)), '-2');
  assert.equal(R.nthRootExact(R.rational(-16), 4), null);
  assert.equal(R.isqrt(1000000n), 1000n);
  assert.equal(R.iroot(27n, 3), 3n);
});

test('decimal expansion with rounding modes', () => {
  assert.equal(R.toDecimalString(R.rational(1, 2)), '0.5');
  assert.equal(R.toDecimalString(R.rational(1, 3), { maxDigits: 5 }), '0.33333');
  assert.equal(R.toDecimalString(R.rational(2, 3), { maxDigits: 5 }), '0.66667');
  assert.equal(R.toDecimalString(R.rational(1, 6), { maxDigits: 2 }), '0.17');
  // Exact tie at 0.125: half-even gives 0.12, half-up gives 0.13.
  assert.equal(R.toDecimalString(R.rational(1, 8), { maxDigits: 2, rounding: 'half-even' }), '0.12');
  assert.equal(R.toDecimalString(R.rational(1, 8), { maxDigits: 2, rounding: 'half-up' }), '0.13');
  assert.equal(R.toDecimalString(R.rational(-1, 8), { maxDigits: 2, rounding: 'half-up' }), '-0.13');
  assert.equal(R.toDecimalString(R.rational(7, 1), { maxDigits: 3 }), '7');
  assert.equal(R.toDecimalString(R.rational(999, 1000), { maxDigits: 2, rounding: 'half-up' }), '1');
});

test('isRational guard and immutability', () => {
  const a = R.rational(1, 3);
  const b = R.add(a, a);
  assert.equal(R.toString(a), '1/3');
  assert.equal(R.toString(b), '2/3');
  assert.ok(R.isRational(a));
  assert.ok(!R.isRational({ n: 1, d: 2 }));
});
