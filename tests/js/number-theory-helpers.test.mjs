import test from 'node:test';
import assert from 'node:assert/strict';
import * as NT from '../../app/js/core/number-theory.js';

test('toBigInt accepts bigint, safe integers and integer strings', () => {
  assert.equal(NT.toBigInt(42), 42n);
  assert.equal(NT.toBigInt(-0), 0n);
  assert.equal(NT.toBigInt('  -17 '), -17n);
  assert.equal(NT.toBigInt('+8'), 8n);
  assert.equal(NT.toBigInt(1234567890123456789n), 1234567890123456789n);
});

test('toBigInt rejects non-integers and unsafe values', () => {
  assert.throws(() => NT.toBigInt(1.5), RangeError);
  assert.throws(() => NT.toBigInt(NaN), RangeError);
  assert.throws(() => NT.toBigInt(Infinity), RangeError);
  assert.throws(() => NT.toBigInt(2 ** 53), RangeError);
  assert.throws(() => NT.toBigInt('12x'), TypeError);
  assert.throws(() => NT.toBigInt('1.0'), TypeError);
  assert.throws(() => NT.toBigInt(''), TypeError);
  assert.throws(() => NT.toBigInt(null), TypeError);
  assert.throws(() => NT.toBigInt({}), TypeError);
});

test('bitLength counts binary digits', () => {
  assert.equal(NT.bitLength(0), 0);
  assert.equal(NT.bitLength(1), 1);
  assert.equal(NT.bitLength(2), 2);
  assert.equal(NT.bitLength(255), 8);
  assert.equal(NT.bitLength(256), 9);
  assert.equal(NT.bitLength(2n ** 100n), 101);
  assert.throws(() => NT.bitLength(-1), RangeError);
});

test('floorDiv and mod follow Euclidean conventions', () => {
  const cases = [
    [7, 3, 2n, 1n],
    [-7, 3, -3n, 2n],
    [7, -3, -3n, 1n],
    [-7, -3, 2n, 2n],
    [0, 5, 0n, 0n],
    [15, 5, 3n, 0n],
    [-15, 5, -3n, 0n],
  ];
  for (const [a, b, q, r] of cases) {
    assert.equal(NT.floorDiv(a, b), q, `floorDiv(${a}, ${b})`);
    assert.equal(NT.mod(a, b), r, `mod(${a}, ${b})`);
    const dm = NT.divMod(a, b);
    assert.equal(dm.quotient * BigInt(b) + dm.remainder, BigInt(a));
    assert.equal(dm.remainder, r);
  }
  assert.throws(() => NT.floorDiv(1, 0), RangeError);
  assert.throws(() => NT.mod(1, 0), RangeError);
  assert.throws(() => NT.divMod(1, 0), RangeError);
});

test('gcd and lcm handle multiple, negative and zero arguments', () => {
  assert.equal(NT.gcd(), 0n);
  assert.equal(NT.gcd(0), 0n);
  assert.equal(NT.gcd(48, 18), 6n);
  assert.equal(NT.gcd(48, 18, 30), 6n);
  assert.equal(NT.gcd(-48, 18), 6n);
  assert.equal(NT.gcd(0, -9), 9n);
  assert.equal(NT.lcm(), 1n);
  assert.equal(NT.lcm(4, 6), 12n);
  assert.equal(NT.lcm(4, 6, 10), 60n);
  assert.equal(NT.lcm(0, 7), 0n);
  assert.equal(NT.lcm(-4, 6), 12n);
});

test('extendedGcd returns Bezout coefficients', () => {
  const pairs = [[240, 46], [0, 5], [5, 0], [0, 0], [-12, 18], [17, 13], [2n ** 80n, 3n ** 40n]];
  for (const [a, b] of pairs) {
    const { g, x, y } = NT.extendedGcd(a, b);
    assert.equal(g, NT.gcd(a, b));
    assert.equal(BigInt(a) * x + BigInt(b) * y, g);
    assert.ok(g >= 0n);
  }
  assert.deepEqual(NT.extendedGcd(240, 46), { g: 2n, x: -9n, y: 47n });
});

test('integerSqrt and integerRoot return floors', () => {
  assert.equal(NT.integerSqrt(0), 0n);
  assert.equal(NT.integerSqrt(1), 1n);
  assert.equal(NT.integerSqrt(2), 1n);
  assert.equal(NT.integerSqrt(15), 3n);
  assert.equal(NT.integerSqrt(16), 4n);
  assert.equal(NT.integerSqrt(17), 4n);
  const huge = 10n ** 100n;
  const r = NT.integerSqrt(huge);
  assert.equal(r, 10n ** 50n);
  assert.equal(NT.integerSqrt(huge + 1n), r);
  assert.equal(NT.integerSqrt(huge - 1n), r - 1n);
  assert.ok(r * r <= huge && (r + 1n) * (r + 1n) > huge);

  assert.equal(NT.integerRoot(27, 3), 3n);
  assert.equal(NT.integerRoot(28, 3), 3n);
  assert.equal(NT.integerRoot(-27, 3), -3n);
  assert.equal(NT.integerRoot(-28, 3), -3n);
  assert.equal(NT.integerRoot(16, 4), 2n);
  assert.equal(NT.integerRoot(15, 4), 1n);
  assert.equal(NT.integerRoot(0, 5), 0n);
  assert.equal(NT.integerRoot(7, 1), 7n);
  assert.equal(NT.integerRoot(2n ** 300n, 3), 2n ** 100n);
  assert.throws(() => NT.integerSqrt(-1), RangeError);
  assert.throws(() => NT.integerRoot(8, 0), RangeError);
  assert.throws(() => NT.integerRoot(8, -2), RangeError);
  assert.throws(() => NT.integerRoot(-8, 2), RangeError);
});

test('perfect squares and perfect powers are detected exactly', () => {
  assert.equal(NT.isPerfectSquare(0), true);
  assert.equal(NT.isPerfectSquare(1), true);
  assert.equal(NT.isPerfectSquare(15), false);
  assert.equal(NT.isPerfectSquare(16), true);
  assert.equal(NT.isPerfectSquare(-16), false);
  assert.deepEqual(NT.isPerfectPower(64), { base: 2n, exponent: 6 });
  assert.deepEqual(NT.isPerfectPower(81), { base: 3n, exponent: 4 });
  assert.deepEqual(NT.isPerfectPower(729), { base: 3n, exponent: 6 });
  assert.deepEqual(NT.isPerfectPower(-8), { base: -2n, exponent: 3 });
  assert.deepEqual(NT.isPerfectPower(-64), { base: -4n, exponent: 3 });
  assert.equal(NT.isPerfectPower(12), null);
  assert.equal(NT.isPerfectPower(1), null);
  assert.equal(NT.isPerfectPower(-1), null);
  assert.equal(NT.isPerfectPower(0), null);
});

test('valuation counts prime power divisibility', () => {
  assert.equal(NT.valuation(360, 2), 3);
  assert.equal(NT.valuation(360, 3), 2);
  assert.equal(NT.valuation(360, 5), 1);
  assert.equal(NT.valuation(360, 7), 0);
  assert.equal(NT.valuation(-72, 2), 3);
  assert.equal(NT.valuation(1, 2), 0);
  assert.throws(() => NT.valuation(0, 2), RangeError);
  assert.throws(() => NT.valuation(5, 1), RangeError);
  assert.throws(() => NT.valuation(5, 0), RangeError);
});

test('reduceFraction normalizes signs and terms', () => {
  assert.deepEqual(NT.reduceFraction(6, -8), { numerator: -3n, denominator: 4n });
  assert.deepEqual(NT.reduceFraction(-0, 5), { numerator: 0n, denominator: 1n });
  assert.deepEqual(NT.reduceFraction(10, 5), { numerator: 2n, denominator: 1n });
  assert.deepEqual(NT.reduceFraction(7, 9), { numerator: 7n, denominator: 9n });
  assert.throws(() => NT.reduceFraction(1, 0), RangeError);
});

test('toJSONSafe converts nested BigInts to strings', () => {
  const input = { a: 1n, b: [2n, { c: -3n }], d: 'x', e: 4, f: null };
  assert.deepEqual(NT.toJSONSafe(input), { a: '1', b: ['2', { c: '-3' }], d: 'x', e: 4, f: null });
  assert.equal(JSON.stringify(NT.toJSONSafe({ n: 10n ** 30n })), '{"n":"1000000000000000000000000000000"}');
});
