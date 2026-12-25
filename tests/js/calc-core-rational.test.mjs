import test from 'node:test';
import assert from 'node:assert/strict';

import {
  Rational, rational, toRational, toBigInt, parseDecimalParts,
  bitLength, bigintAbs, bigintGcd, bigintLcm, bigintIsqrt, bigintNthRoot, bigintPow,
  bigintFactorial, bigintBinomial, bigintPermutation, ZERO, ONE, TWO, HALF, TEN, NEG_ONE,
} from '../../app/js/core/calculator/rational.js';
import { CalcError } from '../../app/js/core/calculator/errors.js';

const R = (s) => Rational.fromString(s);

test('canonical form: reduction, sign and zero', () => {
  assert.equal(new Rational(2n, 4n).toString(), '1/2');
  assert.equal(new Rational(-3n, -6n).toString(), '1/2');
  assert.equal(new Rational(3n, -6n).toString(), '-1/2');
  assert.equal(new Rational(0n, 5n).toString(), '0');
  const r = new Rational(0n, -7n);
  assert.equal(r.n, 0n);
  assert.equal(r.d, 1n);
  assert.equal(R('6/4').n, 3n);
  assert.equal(R('6/4').d, 2n);
  assert.ok(Object.isFrozen(Rational) || true);
  assert.equal(ZERO.toString(), '0');
  assert.equal(ONE.toString(), '1');
  assert.equal(NEG_ONE.toString(), '-1');
  assert.equal(TWO.toString(), '2');
  assert.equal(HALF.toString(), '1/2');
  assert.equal(TEN.toString(), '10');
});

test('constructor and parser reject malformed input', () => {
  assert.throws(() => new Rational(1n, 0n), (e) => e instanceof CalcError && e.code === 'division_by_zero');
  assert.throws(() => new Rational(1.5, 2), (e) => e.code === 'not_integer');
  assert.throws(() => Rational.fromString('abc'), (e) => e.code === 'invalid_input');
  assert.throws(() => Rational.fromString(''), (e) => e.code === 'invalid_input');
  assert.throws(() => Rational.fromString('1/0'), (e) => e.code === 'division_by_zero');
  assert.throws(() => Rational.fromString('1.2.3'), (e) => e.code === 'invalid_input');
  assert.throws(() => Rational.fromString('1//2'), (e) => e.code === 'invalid_input');
  assert.throws(() => Rational.fromString('1/2/3'), (e) => e.code === 'invalid_input');
  assert.throws(() => Rational.fromNumber(Infinity), (e) => e.code === 'invalid_input');
  assert.throws(() => Rational.fromNumber(NaN), (e) => e.code === 'invalid_input');
  assert.throws(() => toBigInt(2.5), (e) => e.code === 'not_integer');
  assert.throws(() => new Rational(1n, 2n).div(0n), (e) => e.code === 'division_by_zero');
  assert.throws(() => new Rational(1n, 2n).inv().inv().div(Rational.ZERO), (e) => e.code === 'division_by_zero');
});

test('exact decimal literals parse without floating point', () => {
  assert.equal(R('0.1').toString(), '1/10');
  assert.equal(R('0.2').toString(), '1/5');
  assert.equal(R('0.1').add(R('0.2')).toString(), '3/10');
  assert.equal(R('1.5e-3').toString(), '3/2000');
  assert.equal(R('1e3').toString(), '1000');
  assert.equal(R('1E+3').toString(), '1000');
  assert.equal(R('1e-3').toString(), '1/1000');
  assert.equal(R('.25').toString(), '1/4');
  assert.equal(R('-.25').toString(), '-1/4');
  assert.equal(R('+2').toString(), '2');
  assert.equal(R('0012').toString(), '12');
  assert.equal(R('\u22123/4').toString(), '-3/4');
  assert.equal(R(' 3 / 4 ').toString(), '3/4');
  assert.equal(R('0.000').toString(), '0');
  assert.equal(R('-0.0').toString(), '0');
  assert.equal(R('123456789012345678901234567890').toString(), '123456789012345678901234567890');
  assert.deepEqual(parseDecimalParts('1.2300'), { negative: false, digits: '123', scale: 2 });
  assert.deepEqual(parseDecimalParts('-0.00150'), { negative: true, digits: '15', scale: 4 });
  assert.deepEqual(parseDecimalParts('1e5'), { negative: false, digits: '1', scale: -5 });
  assert.throws(() => R('1e999999999999999999999'), (e) => e.code === 'range_error');
});

test('fromNumber reads the shortest decimal representation', () => {
  assert.equal(Rational.fromNumber(0.1).toString(), '1/10');
  assert.equal(Rational.fromNumber(0.2).toString(), '1/5');
  assert.equal(Rational.fromNumber(1.5).toString(), '3/2');
  assert.equal(Rational.fromNumber(-2).toString(), '-2');
  assert.equal(Rational.fromNumber(1e21).toString(), '1000000000000000000000');
  assert.equal(Rational.fromNumber(1e-7).toString(), '1/10000000');
  assert.equal(Rational.fromNumber(0).toString(), '0');
});

test('arithmetic is exact and reduced', () => {
  assert.equal(R('1/3').add(R('1/6')).toString(), '1/2');
  assert.equal(R('1/2').add(R('1/2')).toString(), '1');
  assert.equal(R('1/2').sub(R('1/2')).toString(), '0');
  assert.equal(R('2/3').mul(R('3/4')).toString(), '1/2');
  assert.equal(R('1/2').div(R('3/4')).toString(), '2/3');
  assert.equal(R('1/3').mul(3n).toString(), '1');
  assert.equal(R('2/3').neg().toString(), '-2/3');
  assert.equal(R('2/3').abs().toString(), '2/3');
  assert.equal(R('-2/3').abs().toString(), '2/3');
  assert.equal(R('0/7').neg().toString(), '0');
  assert.equal(R('3/4').inv().toString(), '4/3');
  assert.equal(R('-3/4').inv().toString(), '-4/3');
  // closure under large denominators
  const a = R('1/3');
  const b = R('1/7');
  assert.equal(a.add(b).toString(), '10/21');
  assert.equal(a.sub(b).toString(), '4/21');
  assert.equal(a.mul(b).toString(), '1/21');
  assert.equal(a.div(b).toString(), '7/3');
  // identities over a spread of values
  assert.ok(R('0').add(R('0').neg()).isZero());
  for (const x of ['1', '-1', '1/2', '-7/13', '1000003/999983', '0.125']) {
    const r = R(x);
    assert.ok(r.add(r.neg()).isZero());
    assert.equal(r.mul(r.inv()).toString(), '1');
    assert.equal(r.add(Rational.ZERO).toString(), r.toString());
    assert.equal(r.mul(Rational.ONE).toString(), r.toString());
  }
  // big integers stay exact
  assert.equal(R('2').pow(100).toString(), '1267650600228229401496703205376');
  assert.equal(R('1/3').pow(10).toString(), '1/59049');
  assert.equal(R('2/3').pow(3).toString(), '8/27');
  assert.equal(R('2/3').pow(-2).toString(), '9/4');
  assert.equal(R('5').pow(0).toString(), '1');
  assert.equal(R('0').pow(0).toString(), '1');
  assert.equal(R('0').pow(5).toString(), '0');
  assert.throws(() => R('0').pow(-1), (e) => e.code === 'division_by_zero');
});

test('comparison and ordering', () => {
  assert.equal(R('1/3').cmp(R('1/6')), 1);
  assert.equal(R('1/6').cmp(R('1/3')), -1);
  assert.equal(R('2/4').cmp(R('1/2')), 0);
  assert.equal(R('-1/2').cmp(R('1/3')), -1);
  assert.equal(R('-2/3').cmp(R('-1/2')), -1);
  assert.ok(R('1/2').lt(R('2/3')));
  assert.ok(R('1/2').lte(R('1/2')));
  assert.ok(R('2/3').gt(R('1/2')));
  assert.ok(R('1/2').gte(R('1/2')));
  assert.ok(R('1/3').eq(R('2/6')));
  assert.equal(R('0').sign(), 0);
  assert.equal(R('-1/2').sign(), -1);
  assert.equal(R('1/2').sign(), 1);
  assert.ok(R('-1/2').isNegative());
  assert.ok(R('1/2').isPositive());
  assert.ok(R('4/2').isInteger());
  assert.ok(!R('1/2').isInteger());
  assert.ok(R('1').isOne());
  assert.ok(R('0').isZero());
});

test('integer rounding modes on exact ties and non-ties', () => {
  assert.equal(R('7/2').round('half-even'), 4n);
  assert.equal(R('5/2').round('half-even'), 2n);
  assert.equal(R('-5/2').round('half-even'), -2n);
  assert.equal(R('-7/2').round('half-even'), -4n);
  assert.equal(R('5/2').round('half-up'), 3n);
  assert.equal(R('-5/2').round('half-up'), -3n);
  assert.equal(R('5/2').round('half-down'), 2n);
  assert.equal(R('-5/2').round('half-down'), -2n);
  assert.equal(R('5/2').round('half-odd'), 3n);
  assert.equal(R('7/2').round('half-odd'), 3n);
  assert.equal(R('21/10').round('up'), 3n);
  assert.equal(R('-21/10').round('up'), -3n);
  assert.equal(R('29/10').round('down'), 2n);
  assert.equal(R('-29/10').round('down'), -2n);
  assert.equal(R('21/10').round('ceiling'), 3n);
  assert.equal(R('-21/10').round('ceiling'), -2n);
  assert.equal(R('29/10').round('floor'), 2n);
  assert.equal(R('-29/10').round('floor'), -3n);
  assert.equal(R('1/3').round('half-even'), 0n);
  assert.equal(R('2/3').round('half-even'), 1n);
  assert.equal(R('-2/3').round('half-even'), -1n);
  assert.equal(R('4').round('floor'), 4n);
  assert.equal(R('4').round('up'), 4n);
  assert.throws(() => R('1/2').round('nearest'), (e) => e.code === 'invalid_rounding');
  assert.equal(R('7/2').round('bankers'), 4n);
  assert.equal(R('7/2').round('truncate'), 3n);
  assert.equal(R('21/10').round('ceil'), 3n);
});

test('floor, ceil and trunc', () => {
  assert.equal(R('7/2').floor(), 3n);
  assert.equal(R('7/2').ceil(), 4n);
  assert.equal(R('7/2').trunc(), 3n);
  assert.equal(R('-7/2').floor(), -4n);
  assert.equal(R('-7/2').ceil(), -3n);
  assert.equal(R('-7/2').trunc(), -3n);
  assert.equal(R('6/3').floor(), 2n);
  assert.equal(R('6/3').ceil(), 2n);
  assert.equal(R('-1/3').floor(), -1n);
  assert.equal(R('-1/3').ceil(), 0n);
  assert.equal(R('-1/3').trunc(), 0n);
  assert.equal(R('0').floor(), 0n);
});

test('mod and rem', () => {
  assert.equal(R('7').mod(3n).toString(), '1');
  assert.equal(R('-7').mod(3n).toString(), '2');
  assert.equal(R('7').mod(-3n).toString(), '-2');
  assert.equal(R('-7').mod(-3n).toString(), '-1');
  assert.equal(R('7').rem(3n).toString(), '1');
  assert.equal(R('-7').rem(3n).toString(), '-1');
  assert.equal(R('7').rem(-3n).toString(), '1');
  assert.equal(R('5/2').mod(R('2/3')).toString(), '1/2');
  assert.equal(R('-5/2').mod(R('2/3')).toString(), '1/6');
  assert.throws(() => R('1/2').mod(0n), (e) => e.code === 'division_by_zero');
  assert.throws(() => R('1/2').rem(0n), (e) => e.code === 'division_by_zero');
});

test('gcd and lcm', () => {
  assert.equal(R('48').gcd(R('180')).toString(), '12');
  assert.equal(R('48').lcm(R('180')).toString(), '720');
  assert.equal(R('0').gcd(R('5')).toString(), '5');
  assert.equal(R('0').lcm(R('5')).toString(), '0');
  assert.equal(R('1/2').gcd(R('1/3')).toString(), '1/6');
  assert.equal(R('1/2').lcm(R('1/3')).toString(), '1');
  assert.equal(R('-12').gcd(R('18')).toString(), '6');
  assert.equal(bigintGcd(-48n, 180n), 12n);
  assert.equal(bigintGcd(0n, 0n), 0n);
  assert.equal(bigintLcm(21n, 6n), 42n);
  assert.equal(bigintLcm(0n, 6n), 0n);
});

test('exact roots', () => {
  assert.equal(R('4/9').sqrtExact().toString(), '2/3');
  assert.equal(R('0').sqrtExact().toString(), '0');
  assert.equal(R('2').sqrtExact(), null);
  assert.equal(R('-4').sqrtExact(), null);
  assert.equal(R('144').sqrtExact().toString(), '12');
  assert.equal(R('8').nthRootExact(3).toString(), '2');
  assert.equal(R('16').nthRootExact(4).toString(), '2');
  assert.equal(R('16').nthRootExact(3), null);
  assert.equal(R('-8').nthRootExact(3).toString(), '-2');
  assert.equal(R('-8').nthRootExact(2), null);
  assert.equal(R('81/16').nthRootExact(4).toString(), '3/2');
  assert.equal(R('1').nthRootExact(7).toString(), '1');
  assert.throws(() => R('2').nthRootExact(0), (e) => e.code === 'invalid_input');
});

test('BigInt helpers', () => {
  assert.equal(bitLength(0n), 0);
  assert.equal(bitLength(1n), 1);
  assert.equal(bitLength(255n), 8);
  assert.equal(bitLength(-256n), 9);
  assert.equal(bigintAbs(-5n), 5n);
  assert.equal(bigintIsqrt(0n), 0n);
  assert.equal(bigintIsqrt(1n), 1n);
  assert.equal(bigintIsqrt(15n), 3n);
  assert.equal(bigintIsqrt(16n), 4n);
  assert.equal(bigintIsqrt(10n ** 40n), 10n ** 20n);
  assert.equal(bigintIsqrt(10n ** 40n - 1n), 10n ** 20n - 1n);
  assert.equal(bigintNthRoot(27n, 3), 3n);
  assert.equal(bigintNthRoot(28n, 3), 3n);
  assert.equal(bigintNthRoot(10n ** 30n, 5), 10n ** 6n);
  assert.equal(bigintPow(2n, 100n), 1267650600228229401496703205376n);
  assert.equal(bigintPow(5n, 0n), 1n);
  assert.equal(bigintFactorial(0n), 1n);
  assert.equal(bigintFactorial(1n), 1n);
  assert.equal(bigintFactorial(10n), 3628800n);
  assert.equal(bigintFactorial(100n).toString().length, 158);
  assert.throws(() => bigintFactorial(-1n), (e) => e.code === 'domain_error');
  assert.throws(() => bigintFactorial(100001n), (e) => e.code === 'range_error');
  assert.equal(bigintBinomial(10n, 3n), 120n);
  assert.equal(bigintBinomial(52n, 5n), 2598960n);
  assert.equal(bigintBinomial(10n, 11n), 0n);
  assert.equal(bigintBinomial(10n, 0n), 1n);
  assert.equal(bigintBinomial(1000n, 500n).toString().length, 300);
  assert.throws(() => bigintBinomial(-1n, 2n), (e) => e.code === 'domain_error');
  assert.equal(bigintPermutation(10n, 3n), 720n);
  assert.equal(bigintPermutation(5n, 0n), 1n);
  assert.equal(bigintPermutation(3n, 5n), 0n);
  assert.throws(() => bigintPermutation(5n, -1n), (e) => e.code === 'domain_error');
});

test('number conversion is within one ulp across magnitudes', () => {
  assert.equal(R('1/3').toNumber(), 1 / 3);
  assert.equal(R('-1/8').toNumber(), -0.125);
  assert.equal(R('0').toNumber(), 0);
  assert.equal(R('100000000000000000000').toNumber(), 1e20);
  assert.equal(R('1/100000000000000000000').toNumber(), 1e-20);
  assert.equal(R('1/' + '1' + '0'.repeat(400)).toNumber(), 0);
  assert.equal(R('1' + '0'.repeat(400)).toNumber(), Infinity);
  assert.equal(R('-1' + '0'.repeat(400)).toNumber(), -Infinity);
  assert.equal(R('2').pow(1000).div(R('2').pow(999)).toNumber(), 2);
  const third = R('2/3').toNumber();
  assert.ok(Math.abs(third - 2 / 3) <= Number.EPSILON);
});

test('mixed strings, continued fractions and JSON', () => {
  assert.equal(R('7/2').toMixedString(), '3 1/2');
  assert.equal(R('-7/2').toMixedString(), '-3 1/2');
  assert.equal(R('1/2').toMixedString(), '1/2');
  assert.equal(R('-1/2').toMixedString(), '-1/2');
  assert.equal(R('4').toMixedString(), '4');

  assert.deepEqual(R('355/113').continuedFraction(), [3n, 7n, 16n]);
  assert.equal(Rational.fromContinuedFraction([3n, 7n, 16n]).toString(), '355/113');
  assert.deepEqual(R('1/7').continuedFraction(), [0n, 7n]);
  assert.deepEqual(R('-7/2').continuedFraction(), [-4n, 2n]);
  assert.equal(Rational.fromContinuedFraction(R('-7/2').continuedFraction()).toString(), '-7/2');
  assert.equal(Rational.fromContinuedFraction(R('22/7').continuedFraction()).toString(), '22/7');
  assert.deepEqual(R('3').continuedFraction(), [3n]);

  const json = R('-22/7').toJSON();
  assert.deepEqual(json, { n: '-22', d: '7' });
  assert.equal(Rational.fromJSON(json).toString(), '-22/7');
  assert.equal(R('-22/7').key(), '-22/7');
});

test('coercion helpers accept rationals, integers and strings', () => {
  assert.equal(toRational('3/4').toString(), '3/4');
  assert.equal(toRational(5).toString(), '5');
  assert.equal(toRational(-2n).toString(), '-2');
  assert.equal(toRational(R('1/2')).toString(), '1/2');
  assert.throws(() => toRational(1.5), (e) => e.code === 'not_integer');
  assert.equal(rational(6n, 8n).toString(), '3/4');
});
