import test from 'node:test';
import assert from 'node:assert/strict';

import {
  formatDecimal, formatRational, formatInteger, formatNumber,
  terminatingDecimal, repeatingDecimal, toLatexDecimal, toLatexRational,
} from '../../app/js/core/calculator/format.js';
import { Decimal } from '../../app/js/core/calculator/decimal.js';
import { Rational } from '../../app/js/core/calculator/rational.js';

const D = (s) => Decimal.fromString(s);
const R = (s) => Rational.fromString(s);

test('formatRational: fractions and mixed numbers', () => {
  assert.equal(formatRational(R('1/2')), '1/2');
  assert.equal(formatRational(R('-3/4')), '-3/4');
  assert.equal(formatRational(R('5')), '5');
  assert.equal(formatRational(R('-5')), '-5');
  assert.equal(formatRational(R('0')), '0');
  assert.equal(formatRational(R('5/3'), { style: 'mixed' }), '1 2/3');
  assert.equal(formatRational(R('-5/3'), { style: 'mixed' }), '-1 2/3');
  assert.equal(formatRational(R('1/3'), { style: 'mixed' }), '1/3');
  assert.equal(formatRational(R('-1/3'), { style: 'mixed' }), '-1/3');
  assert.equal(formatRational(R('4/2'), { style: 'mixed' }), '2');
  assert.equal(formatRational(R('-3/4'), { minus: 'unicode' }), '\u22123/4');
  assert.equal(formatRational('22/7'), '22/7');
});

test('terminatingDecimal and repeatingDecimal', () => {
  assert.deepEqual(terminatingDecimal(R('1/2')), { negative: false, digits: '5', scale: 1 });
  assert.deepEqual(terminatingDecimal(R('3/10')), { negative: false, digits: '3', scale: 1 });
  assert.deepEqual(terminatingDecimal(R('1/8')), { negative: false, digits: '125', scale: 3 });
  assert.deepEqual(terminatingDecimal(R('7/20')), { negative: false, digits: '35', scale: 2 });
  assert.deepEqual(terminatingDecimal(R('-1/4')), { negative: true, digits: '25', scale: 2 });
  assert.deepEqual(terminatingDecimal(R('0')), { negative: false, digits: '0', scale: 0 });
  assert.equal(terminatingDecimal(R('1/3')), null);
  assert.equal(terminatingDecimal(R('22/7')), null);

  assert.deepEqual(repeatingDecimal(R('1/7')), { negative: false, integerPart: '0', nonRepeating: '', repeating: '142857', terminates: false });
  assert.deepEqual(repeatingDecimal(R('1/6')), { negative: false, integerPart: '0', nonRepeating: '1', repeating: '6', terminates: false });
  assert.deepEqual(repeatingDecimal(R('5/3')), { negative: false, integerPart: '1', nonRepeating: '', repeating: '6', terminates: false });
  assert.deepEqual(repeatingDecimal(R('-5/3')), { negative: true, integerPart: '1', nonRepeating: '', repeating: '6', terminates: false });
  assert.deepEqual(repeatingDecimal(R('1/8')), { negative: false, integerPart: '0', nonRepeating: '125', repeating: '', terminates: true });
  assert.deepEqual(repeatingDecimal(R('22/7')), { negative: false, integerPart: '3', nonRepeating: '', repeating: '142857', terminates: false });
  assert.equal(repeatingDecimal(R('1/97'), { maxCycle: 10 }), null);
  assert.equal(repeatingDecimal(R('1/7')).repeating.length, 6);
});

test('formatRational: decimal, recurring and notation styles', () => {
  assert.equal(formatRational(R('1/2'), { style: 'decimal' }), '0.5');
  assert.equal(formatRational(R('3/4'), { style: 'decimal' }), '0.75');
  assert.equal(formatRational(R('7/20'), { style: 'decimal' }), '0.35');
  assert.equal(formatRational(R('0'), { style: 'decimal' }), '0');
  assert.equal(formatRational(R('-1/8'), { style: 'decimal' }), '-0.125');
  assert.equal(formatRational(R('1/3'), { style: 'decimal', precision: 10 }), '0.3333333333');
  assert.equal(formatRational(R('2/3'), { style: 'decimal', precision: 10 }), '0.6666666667');
  assert.equal(formatRational(R('2/3'), { style: 'decimal', precision: 5, rounding: 'down' }), '0.66666');
  assert.equal(formatRational(R('2/3'), { style: 'decimal', precision: 5, rounding: 'up' }), '0.66667');
  assert.equal(formatRational(R('1/8'), { style: 'decimal', precision: 2, rounding: 'half-even' }), '0.12');
  assert.equal(formatRational(R('1/8'), { style: 'decimal', precision: 2, rounding: 'half-up' }), '0.13');
  assert.equal(formatRational(R('1/7'), { style: 'recurring' }), '0.(142857)');
  assert.equal(formatRational(R('1/6'), { style: 'recurring' }), '0.1(6)');
  assert.equal(formatRational(R('5/3'), { style: 'recurring' }), '1.(6)');
  assert.equal(formatRational(R('-1/7'), { style: 'recurring' }), '-0.(142857)');
  assert.equal(formatRational(R('1/8'), { style: 'recurring' }), '0.125');
  assert.equal(formatRational(R('1/7'), { style: 'recurring', maxCycle: 3, precision: 10 }), '0.1428571429');
  assert.equal(formatRational(R('1/7'), { style: 'scientific', precision: 6 }), '1.42857e-1');
  assert.equal(formatRational(R('1/7'), { style: 'engineering', precision: 6 }), '142.857e-3');
  assert.equal(formatRational(R('123456'), { style: 'scientific', precision: 3 }), '1.23e5');
  assert.equal(formatRational(R('1/7'), { style: 'decimal', precision: 6, notation: 'scientific' }), '1.42857e-1');
});

test('formatDecimal: normal notation and significant figures', () => {
  assert.equal(formatDecimal(D('123.456')), '123.456');
  assert.equal(formatDecimal(D('-0.5')), '-0.5');
  assert.equal(formatDecimal(D('0')), '0');
  assert.equal(formatDecimal(D('-0.0')), '0');
  assert.equal(formatDecimal(D('2.5'), { precision: 1 }), '2');
  assert.equal(formatDecimal(D('2.5'), { precision: 1, rounding: 'half-up' }), '3');
  assert.equal(formatDecimal(D('0.1'), { precision: 3, trim: false }), '0.100');
  assert.equal(formatDecimal(D('1.5'), { precision: 4, trim: false }), '1.500');
  assert.equal(formatDecimal(D('1234'), { precision: 3, trim: false }), '1230');
  assert.equal(formatDecimal(D('1234'), { precision: 3 }), '1230');
  assert.equal(formatDecimal(D('1234.567'), { precision: 5 }), '1234.6');
  assert.equal(formatDecimal(D('0.000123456'), { precision: 3 }), '0.000123');
  assert.equal(formatDecimal(D('0.0001')), '0.0001');
  assert.equal(formatDecimal(D('0.00001')), '1e-5');
  assert.equal(formatDecimal(D('1e12')), '1e12');
  assert.equal(formatDecimal(D('999999999999')), '999999999999');
  assert.equal(formatDecimal(D('999999999999'), { scientificAbove: 15 }), '999999999999');
  assert.equal(formatDecimal(D('1.25e-7'), { precision: 2 }), '1.2e-7');
  assert.equal(formatDecimal(D('1.25e-7'), { precision: 2, rounding: 'half-up' }), '1.3e-7');
  assert.equal(formatDecimal(D('-1e-5'), { minus: 'unicode' }), '\u22121e-5');
  assert.equal(formatDecimal(D('12.5'), { decimalSeparator: ',' }), '12,5');
  assert.throws(() => formatDecimal(D('1'), { precision: 0 }), (e) => e.code === 'invalid_precision');
  assert.throws(() => formatDecimal(D('1'), { rounding: 'weird' }), (e) => e.code === 'invalid_rounding');
});

test('formatDecimal: grouping and separators', () => {
  assert.equal(formatDecimal(D('1234567.891'), { group: true }), '1,234,567.891');
  assert.equal(formatDecimal(D('1234567.891'), { group: ' ' }), '1 234 567.891');
  assert.equal(formatDecimal(D('1234567'), { group: true, groupSeparator: '_' }), '1_234_567');
  assert.equal(formatDecimal(D('1234567.891'), { group: true, decimalSeparator: ',' }), '1,234,567,891'.replace(/,891$/, ',891'));
  assert.equal(formatDecimal(D('-1234.5'), { group: true }), '-1,234.5');
  assert.equal(formatDecimal(D('1.25e7'), { notation: 'scientific', group: true }), '1.25e7');
  assert.equal(formatDecimal(D('1.25e7'), { notation: 'engineering', precision: 5, trim: false }), '12.500e6');
  assert.equal(formatInteger(1234567n, { group: true }), '1,234,567');
  assert.equal(formatInteger(-1234567n, { group: ' ' }), '-1 234 567');
  assert.equal(formatInteger(0n), '0');
});

test('formatDecimal: scientific and engineering notation', () => {
  assert.equal(formatDecimal(D('1.5e7'), { notation: 'scientific' }), '1.5e7');
  assert.equal(formatDecimal(D('1.5e7'), { notation: 'scientific', precision: 4, trim: false }), '1.500e7');
  assert.equal(formatDecimal(D('1.5e7'), { notation: 'scientific', exponentStyle: 'times' }), '1.5\u00d710^7');
  assert.equal(formatDecimal(D('1.5e7'), { notation: 'scientific', exponentStyle: 'unicode' }), '1.5\u00d710\u2077');
  assert.equal(formatDecimal(D('1.5e-7'), { notation: 'scientific', exponentStyle: 'unicode' }), '1.5\u00d710\u207b\u2077');
  assert.equal(formatDecimal(D('1.5e-7'), { notation: 'scientific', exponentStyle: 'times' }), '1.5\u00d710^-7');
  assert.equal(formatDecimal(D('-2.5e3'), { notation: 'scientific', exponentStyle: 'unicode' }), '-2.5\u00d710\u00b3');
  assert.equal(formatDecimal(D('0'), { notation: 'scientific' }), '0');
  assert.equal(formatDecimal(D('12345'), { notation: 'scientific', precision: 3 }), '1.23e4');
  assert.equal(formatDecimal(D('12345'), { notation: 'engineering', precision: 3 }), '12.3e3');
  assert.equal(formatDecimal(D('12345'), { notation: 'engineering', precision: 5 }), '12.345e3');
  assert.equal(formatDecimal(D('1234567'), { notation: 'engineering', precision: 4 }), '1.235e6');
  assert.equal(formatDecimal(D('0.00012345'), { notation: 'engineering', precision: 4 }), '123.4e-6');
  assert.equal(formatDecimal(D('0.0123'), { notation: 'engineering', precision: 3 }), '12.3e-3');
  assert.equal(formatDecimal(D('999.9'), { notation: 'engineering', precision: 3 }), '1e3');
  assert.equal(formatDecimal(D('100'), { notation: 'engineering', precision: 3, trim: false }), '100');
});

test('formatNumber reads JavaScript numbers through decimal text', () => {
  assert.equal(formatNumber(0.3), '0.3');
  assert.equal(formatNumber(0.1 + 0.2, { precision: 15 }), '0.3');
  assert.equal(formatNumber(0.1), '0.1');
  assert.equal(formatNumber(-3.5), '-3.5');
  assert.equal(formatNumber(1e21), '1e21');
  assert.equal(formatNumber(1234.5, { group: true }), '1,234.5');
  assert.equal(formatNumber(2.675, { precision: 3 }), '2.68');
});

test('LaTeX output', () => {
  assert.equal(toLatexRational(R('3/4')), '\\frac{3}{4}');
  assert.equal(toLatexRational(R('-3/4')), '-\\frac{3}{4}');
  assert.equal(toLatexRational(R('5')), '5');
  assert.equal(toLatexRational(R('-5/3'), { style: 'mixed' }), '-1\\frac{2}{3}');
  assert.equal(toLatexRational(R('1/3'), { style: 'mixed' }), '\\frac{1}{3}');
  assert.equal(toLatexRational(R('1/6'), { style: 'recurring' }), '0.1\\overline{6}');
  assert.equal(toLatexRational(R('1/7'), { style: 'recurring' }), '0.\\overline{142857}');
  assert.equal(toLatexRational(R('5/3'), { style: 'recurring' }), '1.\\overline{6}');
  assert.equal(toLatexRational(R('1/8'), { style: 'recurring' }), '0.125');
  assert.equal(toLatexRational(R('3/10'), { style: 'decimal' }), '0.3');
  assert.equal(toLatexRational(R('1/3'), { style: 'decimal', precision: 8 }), '0.33333333');
  assert.equal(toLatexDecimal(D('1234.5')), '1234.5');
  assert.equal(toLatexDecimal(D('-0.25')), '-0.25');
  assert.equal(toLatexDecimal(D('1.5e7'), { notation: 'scientific' }), '1.5\\times 10^{7}');
  assert.equal(toLatexDecimal(D('1.5e-7'), { notation: 'scientific' }), '1.5\\times 10^{-7}');
  assert.equal(toLatexDecimal(D('12345'), { notation: 'engineering', precision: 3 }), '12.3\\times 10^{3}');
  assert.equal(toLatexDecimal(D('1234.5'), { precision: 3, trim: false }), '1230');
  assert.equal(toLatexDecimal(D('0')), '0');
  assert.equal(toLatexDecimal(D('1e20')), '1\\times 10^{20}');
});
