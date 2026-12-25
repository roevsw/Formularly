import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  Rational, gcdBig, parseNumberLiteral, parseComplexLiteral, formatComplex,
  canonicalText, isScientificText, isEngineeringText, countSignificantDigits,
  parseScientificText, normalizeUnicodeMath,
} from '../index.js';

test('Rational keeps a canonical reduced form with positive denominator', () => {
  const r = new Rational(6n, -8n);
  assert.equal(r.toString(), '-3/4');
  assert.equal(r.n, -3n);
  assert.equal(r.d, 4n);
  assert.throws(() => new Rational(1n, 0n));
  assert.equal(gcdBig(-12n, 18n), 6n);
});

test('Rational arithmetic is exact', () => {
  const tenth = parseNumberLiteral('0.1');
  const fifth = parseNumberLiteral('0.2');
  assert.equal(tenth.add(fifth).toString(), '3/10');
  assert.equal(parseNumberLiteral('1/3').add(parseNumberLiteral('1/6')).toString(), '1/2');
  assert.equal(parseNumberLiteral('2').pow(10n).toString(), '1024');
  assert.equal(parseNumberLiteral('2').pow(-3n).toString(), '1/8');
  assert.equal(parseNumberLiteral('3/4').div(parseNumberLiteral('9/8')).toString(), '2/3');
  assert.equal(parseNumberLiteral('1/2').sub(parseNumberLiteral('3/4')).toString(), '-1/4');
  assert.equal(parseNumberLiteral('-2/3').abs().toString(), '2/3');
  assert.ok(parseNumberLiteral('1/2').eq(parseNumberLiteral('0.5')));
  assert.ok(parseNumberLiteral('1/3').cmp(parseNumberLiteral('0.34')) < 0);
  assert.throws(() => parseNumberLiteral('1/2').div(new Rational(0n)));
});

test('number literals accept integers, fractions, decimals and scientific forms', () => {
  const cases = [
    ['42', '42'], ['-17', '-17'], ['+9', '9'], ['1/2', '1/2'], ['-6/8', '-3/4'],
    ['0.125', '1/8'], ['.5', '1/2'], ['5.', '5'], ['1.25e2', '125'], ['1.2e-3', '3/2500'],
    ['1.235×10^4', '12350'], ['10^3', '1000'], ['10^-3', '1/1000'], ['−3/4', '-3/4'],
    ['  7 / 8  ', '7/8'], ['0.000', '0'], ['000123', '123'], ['1e+2', '100'],
  ];
  for (const [text, expected] of cases) assert.equal(parseNumberLiteral(text).toString(), expected, text);
});

test('invalid number literals are rejected with a reason', () => {
  for (const bad of ['', '   ', 'abc', '1/0', '1..2', '1e', 'e3', '1/2/3', '1,000', 'Infinity', 'NaN', '2x']) {
    assert.throws(() => parseNumberLiteral(bad), SyntaxError, bad);
  }
  assert.throws(() => parseNumberLiteral(Number.NaN));
  assert.throws(() => parseNumberLiteral(Number.POSITIVE_INFINITY));
  assert.throws(() => parseNumberLiteral({}));
});

test('complex literals parse rectangular forms exactly', () => {
  const cases = [
    ['5+5i', '5', '5'], ['5-5i', '5', '-5'], ['2i', '0', '2'], ['-i', '0', '-1'],
    ['i', '0', '1'], ['+i', '0', '1'], ['-1-i', '-1', '-1'], ['1/2-1/2i', '1/2', '-1/2'],
    ['3/4+5/6i', '3/4', '5/6'], ['1e-3-2e-4i', '1/1000', '-1/5000'], ['5+5*i', '5', '5'],
    ['5+5j', '5', '5'], ['−2+i', '-2', '1'], ['3', '3', '0'], ['0.5i', '0', '1/2'],
  ];
  for (const [text, re, im] of cases) {
    const value = parseComplexLiteral(text);
    assert.equal(value.re.toString(), re, text);
    assert.equal(value.im.toString(), im, text);
  }
  assert.throws(() => parseComplexLiteral('i+i'));
  assert.throws(() => parseComplexLiteral('2i+1'));
  assert.throws(() => parseComplexLiteral('1+'));
  assert.throws(() => parseComplexLiteral('1/0i'));
  assert.throws(() => parseComplexLiteral(''));
});

test('formatComplex produces canonical rectangular text', () => {
  assert.equal(formatComplex(parseNumberLiteral('5'), parseNumberLiteral('5')), '5+5i');
  assert.equal(formatComplex(parseNumberLiteral('0'), parseNumberLiteral('2')), '2i');
  assert.equal(formatComplex(parseNumberLiteral('0'), parseNumberLiteral('-1')), '-i');
  assert.equal(formatComplex(parseNumberLiteral('3'), parseNumberLiteral('-4')), '3-4i');
  assert.equal(formatComplex(parseNumberLiteral('1/2'), parseNumberLiteral('-1/2')), '1/2-1/2i');
  assert.equal(formatComplex(parseNumberLiteral('7'), parseNumberLiteral('0')), '7');
});

test('scientific, engineering and significant-digit helpers', () => {
  assert.deepEqual(parseScientificText('1.235e4'), { mantissa: '1.235', exponent: 4 });
  assert.deepEqual(parseScientificText('1.235×10^4'), { mantissa: '1.235', exponent: 4 });
  assert.equal(parseScientificText('12.35'), null);
  assert.equal(isScientificText('1.235e4'), true);
  assert.equal(isScientificText('12.35e3'), false);
  assert.equal(isEngineeringText('12.35e3'), true);
  assert.equal(isEngineeringText('1.235e4'), false);
  assert.equal(isEngineeringText('123e-6'), true);
  assert.equal(isEngineeringText('1234e-6'), false);
  assert.equal(countSignificantDigits('0.333333'), 6);
  assert.equal(countSignificantDigits('1.235e4'), 4);
  assert.equal(countSignificantDigits('12.50'), 4);
  assert.equal(countSignificantDigits('-0.000123'), 3);
});

test('canonicalText folds unicode operators and whitespace', () => {
  assert.equal(canonicalText(' 5 + 5 i '), '5+5i');
  assert.equal(canonicalText('2 × 3 − 1'), '2*3-1');
  assert.equal(canonicalText('6 ÷ 2'), '6/2');
  assert.equal(canonicalText('a ** b'), 'a^b');
  assert.equal(canonicalText('2·π'), '2*pi');
  assert.equal(normalizeUnicodeMath('−3 × 4'), '-3 * 4');
});
