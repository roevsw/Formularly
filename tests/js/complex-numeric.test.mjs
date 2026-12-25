import test from 'node:test';
import assert from 'node:assert/strict';

import {
  Rational,
  NumericError,
  DivisionByZeroError,
  bigintAbs,
  bigintGcd,
  bigintSqrt,
  bigintNthRootFloor,
  bigintBitLength,
  isPerfectSquareBigInt,
  isPerfectNthPowerBigInt,
  formatRational,
  formatFloat,
  terminatingDecimalString,
  fractionString,
} from '../../app/js/core/calculator/complex/index.js';

test('Rational normalizes sign, zero and common factors', () => {
  const r = new Rational(6n, -8n);
  assert.equal(r.n, -3n);
  assert.equal(r.d, 4n);
  assert.equal(new Rational(0n, -5n).toString(), '0');
  assert.equal(new Rational(5n, 5n).toString(), '1');
  assert.throws(() => new Rational(1n, 0n), DivisionByZeroError);
  assert.equal(Rational.from(7, 2).toString(), '7/2');
  assert.equal(Rational.from(9n, 3n).toString(), '3');
});

test('Rational exact arithmetic matches fraction identities', () => {
  const third = new Rational(1n, 3n);
  const sixth = new Rational(1n, 6n);
  assert.ok(third.add(sixth).equals(new Rational(1n, 2n)));
  assert.ok(third.mul(sixth).equals(new Rational(1n, 18n)));
  assert.ok(third.sub(sixth).equals(new Rational(1n, 6n)));
  assert.ok(third.div(sixth).equals(new Rational(2n, 1n)));
  assert.ok(new Rational(1n, 5n).add(new Rational(2n, 5n)).equals(new Rational(3n, 5n)));
  assert.throws(() => third.div(Rational.ZERO), DivisionByZeroError);
  assert.ok(third.neg().equals(new Rational(-1n, 3n)));
  assert.ok(third.inv().equals(new Rational(3n, 1n)));
  assert.equal(new Rational(-5n, 2n).sign(), -1);
  assert.equal(Rational.ZERO.sign(), 0);
  assert.ok(new Rational(3n, 2n).compare(new Rational(4n, 3n)) > 0);
  assert.ok(new Rational(1n, 2n).equals(new Rational(2n, 4n)));
  assert.equal(new Rational(4n, 2n).isInteger(), true);
  assert.equal(new Rational(3n, 2n).isInteger(), false);
});

test('Rational integer powers include negative exponents', () => {
  const half = new Rational(1n, 2n);
  assert.ok(half.powInt(3).equals(new Rational(1n, 8n)));
  assert.ok(half.powInt(-2).equals(new Rational(4n, 1n)));
  assert.ok(new Rational(-2n, 3n).powInt(3).equals(new Rational(-8n, 27n)));
  assert.ok(Rational.from(7, 1).powInt(0).equals(Rational.ONE));
  assert.throws(() => Rational.ZERO.powInt(-1), DivisionByZeroError);
});

test('Rational decimal parsing is exact', () => {
  const cases = [
    ['0.1', 1n, 10n],
    ['0.2', 1n, 5n],
    ['-3.75', -15n, 4n],
    ['.5', 1n, 2n],
    ['5.', 5n, 1n],
    ['1.25e-3', 1n, 800n],
    ['2E+3', 2000n, 1n],
    ['123.4500', 2469n, 20n],
    ['0.000', 0n, 1n],
    ['+42', 42n, 1n],
  ];
  for (const [text, n, d] of cases) {
    const r = Rational.parseDecimal(text);
    assert.equal(r.n, n, `${text} numerator`);
    assert.equal(r.d, d, `${text} denominator`);
  }
  assert.throws(() => Rational.parseDecimal('1/2'), NumericError);
  assert.throws(() => Rational.parseDecimal('abc'), NumericError);
  assert.throws(() => Rational.parseDecimal('1e999999'), NumericError);
});

test('Rational fromNumber uses the shortest decimal representation', () => {
  assert.ok(Rational.fromNumber(0.1).equals(new Rational(1n, 10n)));
  assert.ok(Rational.fromNumber(0.1).add(Rational.fromNumber(0.2)).equals(new Rational(3n, 10n)));
  assert.ok(Rational.fromNumber(-0).isZero());
  assert.throws(() => Rational.fromNumber(Infinity), NumericError);
  assert.throws(() => Rational.fromNumber(NaN), NumericError);
  assert.ok(Rational.fromNumber(1e21).equals(new Rational(10n ** 21n, 1n)));
});

test('Rational toNumber stays accurate for large numerators and denominators', () => {
  assert.equal(new Rational(1n, 2n).toNumber(), 0.5);
  assert.equal(new Rational(1n, 3n).toNumber(), 1 / 3);
  assert.equal(new Rational(10n ** 400n, 3n).toNumber(), Infinity);
  assert.equal(new Rational(3n, 10n ** 400n).toNumber(), 0);
  const big = new Rational(2n ** 60n + 1n, 2n ** 60n);
  assert.ok(Math.abs(big.toNumber() - 1) < 1e-15);
  assert.equal(new Rational(-5n, 2n).toNumber(), -2.5);
});

test('exact square and nth roots of rationals', () => {
  assert.equal(new Rational(9n, 16n).sqrtExact().toString(), '3/4');
  assert.equal(new Rational(2n, 3n).sqrtExact(), null);
  assert.equal(new Rational(-4n, 1n).sqrtExact(), null);
  assert.equal(Rational.ZERO.sqrtExact().toString(), '0');
  assert.equal(new Rational(16n, 81n).nthRootExact(4).toString(), '2/3');
  assert.equal(new Rational(-8n, 27n).nthRootExact(3).toString(), '-2/3');
  assert.equal(new Rational(-8n, 27n).nthRootExact(2), null);
  assert.equal(new Rational(7n, 1n).nthRootExact(3), null);
});

test('BigInt helpers', () => {
  assert.equal(bigintAbs(-7n), 7n);
  assert.equal(bigintGcd(48n, 18n), 6n);
  assert.equal(bigintGcd(-48n, 18n), 6n);
  assert.equal(bigintSqrt(0n), 0n);
  assert.equal(bigintSqrt(1n), 1n);
  assert.equal(bigintSqrt(144n), 12n);
  assert.equal(bigintSqrt(145n), 12n);
  assert.equal(bigintNthRootFloor(1000n, 3), 10n);
  assert.equal(bigintNthRootFloor(1001n, 3), 10n);
  assert.equal(bigintNthRootFloor(2n ** 200n, 10), 2n ** 20n);
  assert.equal(isPerfectSquareBigInt(169n), true);
  assert.equal(isPerfectSquareBigInt(170n), false);
  assert.equal(isPerfectNthPowerBigInt(243n, 5), true);
  assert.equal(isPerfectNthPowerBigInt(244n, 5), false);
  assert.equal(bigintBitLength(255n), 8);
});

test('formatRational renders decimals to a chosen precision', () => {
  assert.equal(formatRational(new Rational(1n, 3n)), '0.333333333333');
  assert.equal(formatRational(new Rational(1n, 3n), { precision: 20 }), '0.33333333333333333333');
  assert.equal(formatRational(new Rational(2n, 3n), { precision: 4 }), '0.6667');
  assert.equal(formatRational(new Rational(1n, 3n), { precision: 4, rounding: 'truncate' }), '0.3333');
  assert.equal(formatRational(new Rational(3n, 10n)), '0.3');
  assert.equal(formatRational(new Rational(-3n, 10n)), '-0.3');
  assert.equal(formatRational(new Rational(1n, 2n)), '0.5');
  assert.equal(formatRational(Rational.ZERO), '0');
  assert.equal(formatRational(new Rational(5n, 1n)), '5');
});

test('formatRational rounding modes handle ties and carries', () => {
  const twoAndHalf = new Rational(5n, 2n);
  assert.equal(formatRational(twoAndHalf, { precision: 1, notation: 'normal', rounding: 'half-up' }), '3');
  assert.equal(formatRational(twoAndHalf, { precision: 1, notation: 'normal', rounding: 'half-even' }), '2');
  assert.equal(formatRational(twoAndHalf, { precision: 1, notation: 'normal', rounding: 'half-down' }), '2');
  assert.equal(formatRational(twoAndHalf, { precision: 1, notation: 'normal', rounding: 'truncate' }), '2');
  assert.equal(formatRational(new Rational(7n, 2n), { precision: 1, notation: 'normal', rounding: 'half-even' }), '4');
  assert.equal(formatRational(new Rational(-5n, 2n), { precision: 1, notation: 'normal', rounding: 'half-up' }), '-3');
  assert.equal(formatRational(new Rational(9999n, 1000n), { precision: 3 }), '10');
  assert.equal(formatRational(new Rational(999999n, 1000n), { precision: 3 }), '1000');
  assert.equal(formatRational(new Rational(19999n, 20000n), { precision: 2 }), '1');
});

test('formatRational notation modes', () => {
  const n = new Rational(12345n, 1n);
  assert.equal(formatRational(n, { precision: 4, notation: 'scientific' }), '1.235e+4');
  assert.equal(formatRational(n, { precision: 4, notation: 'engineering' }), '12.35e+3');
  assert.equal(formatRational(n, { precision: 4, notation: 'normal' }), '12350');
  assert.equal(formatRational(n, { precision: 12, notation: 'normal' }), '12345');
  const small = new Rational(1n, 8n);
  assert.equal(formatRational(small, { notation: 'scientific', precision: 4 }), '1.25e-1');
  assert.equal(formatRational(small, { precision: 4, notation: 'engineering' }), '125e-3');
  assert.equal(formatRational(new Rational(1n, 100000n)), '0.00001');
  assert.equal(formatRational(new Rational(1n, 1000000n)), '1e-6');
  assert.equal(formatRational(new Rational(1n, 30000n), { precision: 4 }), '0.00003333');
  assert.equal(formatRational(new Rational(1n, 30000n), { precision: 4, notation: 'scientific' }), '3.333e-5');
  assert.equal(formatRational(new Rational(1n, 30000n), { precision: 4, notation: 'engineering' }), '33.33e-6');
  assert.equal(formatRational(new Rational(1234n, 1000000n), { notation: 'engineering', precision: 3 }), '1.23e-3');
});

test('formatRational trailing zeros option', () => {
  assert.equal(formatRational(new Rational(3n, 2n), { precision: 4, notation: 'normal' }), '1.5');
  assert.equal(
    formatRational(new Rational(3n, 2n), { precision: 4, notation: 'normal', stripTrailingZeros: false }),
    '1.500',
  );
  assert.equal(
    formatRational(new Rational(3n, 2n), { precision: 4, notation: 'scientific', stripTrailingZeros: false }),
    '1.500e+0',
  );
});

test('formatRational validates options', () => {
  assert.throws(() => formatRational(Rational.ONE, { precision: 0 }), RangeError);
  assert.throws(() => formatRational(Rational.ONE, { precision: 1001 }), RangeError);
  assert.throws(() => formatRational(Rational.ONE, { notation: 'weird' }), RangeError);
  assert.throws(() => formatRational(Rational.ONE, { rounding: 'weird' }), RangeError);
});

test('formatFloat cleans double artefacts and special values', () => {
  assert.equal(formatFloat(0.1 + 0.2), '0.3');
  assert.equal(formatFloat(0.1 + 0.2, { precision: 17 }), '0.30000000000000004');
  assert.equal(formatFloat(1 / 3), '0.333333333333');
  assert.equal(formatFloat(NaN), 'NaN');
  assert.equal(formatFloat(Infinity), '∞');
  assert.equal(formatFloat(-Infinity), '-∞');
  assert.equal(formatFloat(-0), '0');
  assert.equal(formatFloat(1.2246467991473532e-16), '1.22464679915e-16');
});

test('terminatingDecimalString identifies short exact decimals', () => {
  assert.equal(terminatingDecimalString(new Rational(1n, 2n)), '0.5');
  assert.equal(terminatingDecimalString(new Rational(3n, 10n)), '0.3');
  assert.equal(terminatingDecimalString(new Rational(1n, 8n)), '0.125');
  assert.equal(terminatingDecimalString(new Rational(-7n, 2n)), '-3.5');
  assert.equal(terminatingDecimalString(new Rational(5n, 1n)), '5');
  assert.equal(terminatingDecimalString(new Rational(1n, 3n)), null);
  assert.equal(terminatingDecimalString(new Rational(1n, 2n ** 13n), 12), null);
  assert.equal(terminatingDecimalString(new Rational(1n, 2n ** 13n), 16), '0.0001220703125');
});

test('fractionString supports improper and mixed output', () => {
  assert.equal(fractionString(new Rational(7n, 3n)), '7/3');
  assert.equal(fractionString(new Rational(-7n, 3n)), '-7/3');
  assert.equal(fractionString(new Rational(7n, 3n), { mixed: true }), '2 1/3');
  assert.equal(fractionString(new Rational(-7n, 3n), { mixed: true }), '-2 1/3');
  assert.equal(fractionString(new Rational(6n, 2n)), '3');
  assert.equal(fractionString(new Rational(4n, 2n), { mixed: true }), '2');
});
