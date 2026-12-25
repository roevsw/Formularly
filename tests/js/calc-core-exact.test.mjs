import test from 'node:test';
import assert from 'node:assert/strict';

import * as C from '../../app/js/core/calculator/exact.js';
import { CalcNumber, normalizePolicy, DEFAULT_POLICY, formatValue, toLatexValue } from '../../app/js/core/calculator/exact.js';
import { CalcError } from '../../app/js/core/calculator/errors.js';
import * as core from '../../app/js/core/calculator/index.js';

const N = (s) => CalcNumber.fromString(s);
const P = (extra = {}) => normalizePolicy({ precision: 20, ...extra });
const p20 = P();
const pDeg = P({ angleUnit: 'deg' });
const fmt = (v, opts = {}) => formatValue(v, opts);

test('acceptance values: exact and decimal arithmetic', () => {
  // 2 + 3 x 4 = 14
  const a = C.add(N('2'), C.mul(N('3'), N('4'), p20), p20);
  assert.equal(fmt(a), '14');
  assert.ok(a.isExact);
  // 0.1 + 0.2 = 0.3, never 0.30000000000000004
  const b = C.add(N('0.1'), N('0.2'), p20);
  assert.equal(fmt(b), '0.3');
  assert.equal(fmt(b, { mode: 'decimal' }), '0.3');
  assert.equal(fmt(b, { mode: 'exact' }), '3/10');
  assert.ok(b.isExact);
  assert.equal(b.fraction.toString(), '3/10');
  // 1/3 + 1/6 = 1/2 (exact) and 0.5 (decimal)
  const third = C.div(N('1'), N('3'), p20);
  const sixth = C.div(N('1'), N('6'), p20);
  const s = C.add(third, sixth, p20);
  assert.ok(s.isExact);
  assert.equal(fmt(s), '1/2');
  assert.equal(fmt(s, { mode: 'decimal' }), '0.5');
  const sDec = C.add(C.div(N('1'), N('3'), P({ mode: 'decimal' })), C.div(N('1'), N('6'), P({ mode: 'decimal' })), P({ mode: 'decimal' }));
  assert.ok(sDec.isApproximate);
  assert.equal(fmt(sDec, { mode: 'decimal' }), '0.5');
  // 10! = 3628800
  assert.equal(fmt(C.factorial(N('10'))), '3628800');
  // nCr(10, 3) = 120
  assert.equal(fmt(C.binomial(N('10'), N('3'))), '120');
  assert.equal(fmt(C.permutation(N('10'), N('3'))), '720');
  // sqrt(4) = 2 exact, sqrt(2) = 1.4142135623730950488...
  assert.equal(fmt(C.sqrt(N('4'), p20)), '2');
  assert.ok(C.sqrt(N('4'), p20).isExact);
  assert.equal(fmt(C.sqrt(N('2'), p20)), '1.4142135623730950488');
  assert.ok(C.sqrt(N('2'), p20).isApproximate);
  // cube root exact and decimal
  assert.equal(fmt(C.cbrt(N('8'), p20)), '2');
  assert.equal(fmt(C.cbrt(N('-27'), p20)), '-3');
  assert.equal(fmt(C.nthRoot(N('32'), 5, p20)), '2');
  assert.ok(C.cbrt(N('2'), p20).isApproximate);
});

test('acceptance values: trigonometry, logarithms and constants', () => {
  // sin(30 degrees) = 1/2 exactly
  const s30 = C.sin(N('30'), pDeg);
  assert.ok(s30.isExact);
  assert.equal(fmt(s30, pDeg), '1/2');
  // ln(e^2) = 2
  const e2 = C.pow(C.eValue(p20), N('2'), p20);
  const lnE2 = C.ln(e2, p20);
  assert.equal(fmt(lnE2, p20), '2');
  // angle modes
  assert.equal(fmt(C.cos(N('60'), pDeg), pDeg), '1/2');
  assert.equal(fmt(C.tan(N('45'), pDeg), pDeg), '1');
  assert.equal(fmt(C.sin(N('100'), P({ angleUnit: 'grad' })), P({ angleUnit: 'grad' })), '1');
  assert.equal(fmt(C.sin(N('0'), p20), p20), '0');
  assert.equal(fmt(C.cos(N('0'), p20), p20), '1');
  assert.equal(fmt(C.sin(N('30'), p20), p20), '-0.98803162409286178999'); // radians
  assert.equal(fmt(C.sin(C.div(C.piValue(p20), N('6'), p20), p20), p20), '0.5');
  // exact special values across quadrants and negatives
  for (const [angle, expected] of [['30', '1/2'], ['150', '1/2'], ['210', '-1/2'], ['330', '-1/2'], ['90', '1'], ['270', '-1'], ['180', '0'], ['-30', '-1/2'], ['390', '1/2'], ['750', '1/2']]) {
    assert.equal(fmt(C.sin(N(angle), pDeg), pDeg), expected, `sin(${angle} deg)`);
  }
  for (const [angle, expected] of [['60', '1/2'], ['90', '0'], ['120', '-1/2'], ['180', '-1'], ['240', '-1/2'], ['270', '0'], ['300', '1/2'], ['-60', '1/2']]) {
    assert.equal(fmt(C.cos(N(angle), pDeg), pDeg), expected, `cos(${angle} deg)`);
  }
  for (const angle of ['90', '270', '-90', '450']) {
    assert.throws(() => C.tan(N(angle), pDeg), (e) => e.code === 'undefined', `tan(${angle})`);
  }
  assert.equal(fmt(C.tan(N('135'), pDeg), pDeg), '-1');
  assert.equal(fmt(C.tan(N('225'), pDeg), pDeg), '1');
  // irrational special angles fall back to decimals
  assert.equal(fmt(C.sin(N('45'), pDeg), pDeg), '0.7071067811865475244');
  assert.equal(fmt(C.sin(N('45'), pDeg), { ...pDeg, precision: 10 }), '0.7071067812');
  // logarithms
  assert.equal(fmt(C.log10(N('1000'), p20), p20), '3');
  assert.equal(fmt(C.log10(N('0.001'), p20), p20), '-3');
  assert.equal(fmt(C.log10(N('100'), p20), p20), '2');
  assert.equal(fmt(C.log(N('8'), N('2'), p20), p20), '3');
  assert.equal(fmt(C.log(N('9'), N('1/3'), p20), p20), '-2');
  assert.equal(fmt(C.log(N('1'), N('7'), p20), p20), '0');
  assert.equal(fmt(C.ln(N('1'), p20), p20), '0');
  assert.equal(fmt(C.exp(N('0'), p20), p20), '1');
  assert.equal(fmt(C.log10(N('2'), p20), p20), '0.30102999566398119521');
  // constants
  assert.equal(fmt(C.piValue(p20), p20), '3.1415926535897932385');
  assert.equal(fmt(C.eValue(p20), p20), '2.7182818284590452354');
  assert.equal(fmt(C.tauValue(p20), p20), '6.2831853071795864769');
  assert.equal(fmt(C.phiValue(p20), p20), '1.6180339887498948482');
});

test('exact vs decimal modes and display hints', () => {
  // Decimal literals display as decimals when the exact result terminates
  assert.equal(fmt(C.add(N('0.1'), N('0.2'), p20)), '0.3');
  assert.equal(fmt(C.mul(N('0.1'), N('3'), p20)), '0.3');
  assert.equal(fmt(N('0.5')), '0.5');
  assert.equal(fmt(N('0.5'), { mode: 'exact' }), '1/2');
  assert.equal(fmt(N('1/2')), '1/2');
  assert.equal(fmt(N('1/2'), { mode: 'decimal' }), '0.5');
  assert.equal(fmt(C.mul(N('0.25'), N('0.2'), p20)), '0.05');
  assert.equal(fmt(C.div(N('0.1'), N('0.2'), p20)), '0.5');
  assert.equal(fmt(C.div(N('1'), N('3'), p20)), '1/3');
  assert.equal(fmt(C.div(N('1'), N('3'), p20), { mode: 'decimal' }), '0.33333333333333333333');
  assert.equal(fmt(C.div(N('0.1'), N('3'), p20)), '1/30'); // non-terminating exact
  assert.equal(fmt(C.add(N('1/2'), N('0.1'), p20)), '0.6');
  assert.equal(fmt(C.add(N('1/2'), N('1/2'), p20)), '1');
  assert.equal(fmt(N('1e-3')), '0.001');
  assert.equal(fmt(N('1.5e3')), '1500');
  // decimal mode produces decimal values
  const dm = P({ mode: 'decimal' });
  const d = C.div(N('1'), N('4'), dm);
  assert.ok(d.isApproximate);
  assert.equal(fmt(d, dm), '0.25');
  const exact = C.div(N('1'), N('4'), p20);
  assert.ok(exact.isExact);
  assert.equal(fmt(exact, p20), '1/4');
  // exact mode still evaluates irrationally when there is no exact answer
  const r = C.sqrt(N('2'), P({ mode: 'exact' }));
  assert.ok(r.isApproximate);
  // mixing an approximate operand switches to decimal arithmetic
  const mixed = C.add(C.sqrt(N('2'), p20), N('1'), p20);
  assert.ok(mixed.isApproximate);
  assert.equal(fmt(mixed, p20), '2.4142135623730950488');
});

test('precision, rounding and guard digits', () => {
  const third = C.div(N('1'), N('3'), p20);
  assert.equal(fmt(third, { precision: 5 }), '1/3');
  assert.equal(fmt(third, { precision: 5, mode: 'decimal' }), '0.33333');
  assert.equal(fmt(third, { precision: 5, mode: 'decimal', rounding: 'up' }), '0.33334');
  const twoThirds = C.div(N('2'), N('3'), p20);
  assert.equal(fmt(twoThirds, { precision: 5, mode: 'decimal' }), '0.66667');
  assert.equal(fmt(twoThirds, { precision: 5, mode: 'decimal', rounding: 'down' }), '0.66666');
  const eighth = C.div(N('1'), N('8'), p20);
  assert.equal(fmt(eighth, { precision: 2, mode: 'decimal', rounding: 'half-even' }), '0.12');
  assert.equal(fmt(eighth, { precision: 2, mode: 'decimal', rounding: 'half-up' }), '0.13');
  // guard digits keep composed functions clean at the display precision
  for (const precision of [10, 20, 30, 50]) {
    const pol = P({ precision });
    assert.equal(fmt(C.exp(C.ln(N('7'), pol), pol), pol), '7', `exp(ln 7) at ${precision}`);
    assert.equal(fmt(C.ln(C.exp(N('3'), pol), pol), pol), '3', `ln(exp 3) at ${precision}`);
    assert.equal(fmt(C.sqrt(C.pow(N('2'), N('2'), pol), pol), pol), '2', `sqrt(2^2) at ${precision}`);
    assert.equal(fmt(C.pow(C.sqrt(N('2'), pol), N('2'), pol), pol), '2', `sqrt(2)^2 at ${precision}`);
  }
  // higher precision gives longer decimals
  const pol50 = P({ precision: 50 });
  assert.equal(fmt(C.piValue(pol50), pol50), '3.1415926535897932384626433832795028841971693993751');
  assert.equal(fmt(C.sqrt(N('2'), pol50), pol50), '1.4142135623730950488016887242096980785696718753769');
  assert.throws(() => normalizePolicy({ precision: 0 }), (e) => e.code === 'invalid_precision');
  assert.throws(() => normalizePolicy({ precision: 2.5 }), (e) => e.code === 'invalid_precision');
  assert.throws(() => normalizePolicy({ rounding: 'nope' }), (e) => e.code === 'invalid_rounding');
  assert.throws(() => normalizePolicy({ mode: 'symbolic' }), (e) => e.code === 'invalid_input');
  assert.throws(() => normalizePolicy({ angleUnit: 'turns' }), (e) => e.code === 'invalid_input');
  assert.throws(() => normalizePolicy({ guardDigits: -1 }), (e) => e.code === 'invalid_input');
  assert.equal(DEFAULT_POLICY.precision, 20);
});

test('powers, roots and exact rational exponents', () => {
  assert.equal(fmt(C.pow(N('2'), N('10'), p20)), '1024');
  assert.ok(C.pow(N('2'), N('10'), p20).isExact);
  assert.equal(fmt(C.pow(N('2'), N('-3'), p20)), '1/8');
  assert.equal(fmt(C.pow(N('2'), N('-3'), p20), { mode: 'decimal' }), '0.125');
  assert.equal(fmt(C.pow(N('8'), C.div(N('1'), N('3'), p20), p20)), '2');
  assert.ok(C.pow(N('8'), C.div(N('1'), N('3'), p20), p20).isExact);
  assert.equal(fmt(C.pow(N('16'), C.div(N('1'), N('4'), p20), p20)), '2');
  assert.equal(fmt(C.pow(N('-8'), C.div(N('1'), N('3'), p20), p20)), '-2');
  assert.equal(fmt(C.pow(N('-8'), C.div(N('2'), N('3'), p20), p20)), '4');
  assert.equal(fmt(C.pow(N('4'), N('0.5'), p20)), '2');
  assert.equal(fmt(C.pow(N('2'), N('0.5'), p20)), '1.4142135623730950488');
  assert.equal(fmt(C.pow(N('-9'), C.div(N('1'), N('3'), p20), p20)), '-2.0800838230519041145');
  assert.equal(fmt(C.pow(N('-9'), C.div(N('2'), N('3'), p20), p20)), '4.326748710922225147');
  assert.equal(fmt(C.pow(N('-27/8'), C.div(N('1'), N('3'), p20), p20)), '-3/2');
  assert.equal(fmt(C.pow(N('2'), N('0'), p20)), '1');
  assert.equal(fmt(C.pow(N('0'), N('0'), p20)), '1');
  assert.equal(fmt(C.pow(N('0'), N('5'), p20)), '0');
  assert.equal(fmt(C.pow(N('10'), N('100'), p20)), '1' + '0'.repeat(100));
  assert.throws(() => C.pow(N('-4'), N('0.5'), p20), (e) => e.code === 'domain_error');
  assert.throws(() => C.pow(N('0'), N('-1'), p20), (e) => e.code === 'division_by_zero');
  assert.throws(() => C.pow(N('2'), N('100000000'), p20), (e) => e.code === 'range_error');
});

test('integer functions', () => {
  assert.equal(fmt(C.gcd(N('48'), N('180'))), '12');
  assert.equal(fmt(C.lcm(N('48'), N('180'))), '720');
  assert.equal(fmt(C.mod(N('7'), N('3'))), '1');
  assert.equal(fmt(C.mod(N('-7'), N('3'))), '2');
  assert.equal(fmt(C.rem(N('-7'), N('3'))), '-1');
  assert.equal(fmt(C.rem(N('7'), N('-3'))), '1');
  assert.equal(fmt(C.mod(N('7.5'), N('2'))), '1.5');
  assert.equal(fmt(C.floor(N('7/2'))), '3');
  assert.equal(fmt(C.floor(N('-7/2'))), '-4');
  assert.equal(fmt(C.ceil(N('-7/2'))), '-3');
  assert.equal(fmt(C.trunc(N('-7/2'))), '-3');
  assert.equal(fmt(C.floor(N('2.9'))), '2');
  assert.equal(fmt(C.floor(N('-2.1'))), '-3');
  assert.equal(fmt(C.ceil(N('2.1'))), '3');
  assert.equal(fmt(C.trunc(N('-2.9'))), '-2');
  assert.equal(fmt(C.round(N('5/2'))), '2');
  assert.equal(fmt(C.round(N('5/2'), 'half-up')), '3');
  assert.equal(fmt(C.round(N('7/2'))), '4');
  assert.equal(fmt(C.round(N('-5/2'), 'half-up')), '-3');
  assert.equal(fmt(C.roundTo(N('2.345'), 2, 'half-even', p20)), '2.34');
  assert.equal(fmt(C.roundTo(N('2.345'), 2, 'half-up', p20)), '2.35');
  assert.equal(fmt(C.roundTo(N('2.355'), 2, 'half-even', p20)), '2.36');
  assert.equal(fmt(C.roundTo(N('2.344'), 2), p20), '2.34');
  assert.equal(fmt(C.roundTo(C.div(N('1'), N('3'), p20), 4, 'half-even', p20), p20), '0.3333');
  assert.equal(fmt(C.roundTo(N('12345'), -2), p20), '12300');
  assert.equal(fmt(C.roundTo(N('-12345'), -2), p20), '-12300');
  assert.equal(fmt(C.sign(N('-5')), p20), '-1');
  assert.equal(fmt(C.sign(N('0')), p20), '0');
  assert.equal(fmt(C.sign(N('5')), p20), '1');
  assert.equal(fmt(C.percent(N('50'), p20), p20), '1/2');
  assert.equal(fmt(C.percent(N('50'), p20), { ...p20, mode: 'decimal' }), '0.5');
  assert.equal(fmt(C.factorial(N('0'))), '1');
  assert.equal(fmt(C.factorial(N('20'))), '2432902008176640000');
  assert.equal(fmt(C.binomial(N('52'), N('5'))), '2598960');
  assert.equal(fmt(C.binomial(N('10'), N('11'))), '0');
  assert.equal(fmt(C.permutation(N('5'), N('2'))), '20');
  assert.throws(() => C.factorial(N('-1')), (e) => e.code === 'domain_error');
  assert.throws(() => C.factorial(N('2.5')), (e) => e.code === 'domain_error');
  assert.throws(() => C.binomial(N('-1'), N('2')), (e) => e.code === 'domain_error');
  assert.throws(() => C.mod(N('1'), N('0')), (e) => e.code === 'division_by_zero');
});

test('comparison across exact and decimal values', () => {
  assert.ok(C.eq(C.div(N('2'), N('4'), p20), N('1/2'), p20));
  assert.ok(C.lt(C.div(N('1'), N('3'), p20), N('0.34'), p20));
  assert.ok(C.gt(C.div(N('1'), N('3'), p20), N('0.33333333333333333333'), p20));
  assert.ok(C.gt(C.sqrt(N('2'), p20), N('1.4142'), p20));
  assert.ok(C.lt(C.sqrt(N('2'), p20), N('1.4143'), p20));
  assert.ok(C.eq(C.sqrt(N('4'), p20), N('2'), p20));
  assert.equal(C.cmp(N('1'), N('2'), p20), -1);
  assert.equal(C.cmp(N('2'), N('2.0'), p20), 0);
  assert.ok(C.lte(N('1'), N('1'), p20));
  assert.ok(C.gte(N('2'), N('1'), p20));
  assert.ok(C.lt(C.piValue(p20), N('3.15'), p20));
  assert.ok(C.gt(C.eValue(p20), N('2.718'), p20));
});

test('error reporting', () => {
  assert.throws(() => C.sqrt(N('-4'), p20), (e) => e instanceof CalcError && e.code === 'domain_error');
  assert.throws(() => C.div(N('1'), N('0'), p20), (e) => e.code === 'division_by_zero');
  assert.throws(() => C.ln(N('0'), p20), (e) => e.code === 'domain_error');
  assert.throws(() => C.ln(N('-1'), p20), (e) => e.code === 'domain_error');
  assert.throws(() => C.log10(N('-1'), p20), (e) => e.code === 'domain_error');
  assert.throws(() => C.log(N('8'), N('1'), p20), (e) => e.code === 'domain_error');
  assert.throws(() => C.asin(N('2'), p20), (e) => e.code === 'domain_error');
  assert.throws(() => C.acos(N('-2'), p20), (e) => e.code === 'domain_error');
  assert.throws(() => C.acosh(N('0'), p20), (e) => e.code === 'domain_error');
  assert.throws(() => C.acosh(N('-1'), p20), (e) => e.code === 'domain_error');
  assert.throws(() => C.atanh(N('1'), p20), (e) => e.code === 'domain_error');
  assert.throws(() => C.atanh(N('-1'), p20), (e) => e.code === 'domain_error');
  assert.throws(() => N('not a number'), (e) => e.code === 'invalid_input');
  assert.equal(CalcNumber.tryFromString('not a number'), null);
  assert.equal(CalcNumber.tryFromString('3/4').fraction.toString(), '3/4');
  assert.throws(() => N(''), (e) => e.code === 'invalid_input');
  assert.throws(() => CalcNumber.fromNumber(NaN), (e) => e.code === 'invalid_input');
  assert.throws(() => C.nthRoot(N('4'), 0, p20), (e) => e.code === 'invalid_input');
  assert.throws(() => C.roundTo(N('1.5'), 1.5), (e) => e.code === 'invalid_input');
  const err = new CalcError('domain_error', 'Test message', { x: 1 });
  assert.deepEqual(err.toJSON(), { code: 'domain_error', message: 'Test message', details: { x: 1 } });
  assert.equal(JSON.parse(JSON.stringify(err)).code, 'domain_error');
});

test('serialization round trip', () => {
  const values = [N('1/3'), N('0.1'), C.sqrt(N('2'), p20), C.piValue(p20), N('-42'), N('0')];
  for (const v of values) {
    const text = C.serializeValue(v);
    const back = C.deserializeValue(text);
    assert.equal(back.kind, v.kind);
    assert.equal(back.decimalHint, v.decimalHint);
    assert.equal(fmt(back, p20), fmt(v, p20));
  }
  const exactJson = N('1/3').toJSON();
  assert.deepEqual(exactJson, { kind: 'exact', rational: { n: '1', d: '3' }, decimalHint: false });
  const decJson = C.sqrt(N('2'), p20).toJSON();
  assert.equal(decJson.kind, 'decimal');
  assert.ok(typeof decJson.decimal.coeff === 'string');
  assert.throws(() => CalcNumber.fromJSON(null), (e) => e.code === 'invalid_input');
  assert.throws(() => CalcNumber.fromJSON({ kind: 'other' }), (e) => e.code === 'invalid_input');
});

test('formatting and LaTeX output for values', () => {
  const half = C.div(N('1'), N('3'), p20);
  const sum = C.add(half, half, p20);
  assert.equal(toLatexValue(sum, p20), '\\frac{2}{3}');
  assert.equal(toLatexValue(C.div(N('1'), N('2'), p20), p20), '\\frac{1}{2}');
  assert.equal(toLatexValue(C.add(N('0.1'), N('0.2'), p20), p20), '0.3');
  assert.equal(toLatexValue(C.sqrt(N('2'), p20), p20), '1.4142135623730950488');
  assert.equal(toLatexValue(N('42'), p20), '42');
  assert.equal(toLatexValue(C.piValue(p20), { ...p20, notation: 'scientific', precision: 5 }), '3.1416');
  assert.equal(fmt(N('1/3'), { mode: 'decimal', precision: 6 }), '0.333333');
  assert.equal(fmt(N('1/3'), { style: 'mixed' }), '1/3');
  assert.equal(fmt(N('5/3'), { style: 'mixed' }), '1 2/3');
  assert.equal(fmt(N('1/7'), { style: 'recurring' }), '0.(142857)');
  assert.equal(fmt(N('1/8'), { style: 'decimal' }), '0.125');
  assert.equal(fmt(N('1234567'), { group: true }), '1,234,567');
  assert.equal(fmt(C.sqrt(N('2'), p20), { precision: 6, notation: 'scientific' }), '1.41421');
  assert.equal(fmt(C.sqrt(N('2'), p20), { precision: 6, notation: 'scientific', omitExponentZero: false }), '1.41421e0');
  assert.equal(N('7/2').toString(), '7/2');
  assert.equal(C.sqrt(N('2'), p20).toString(), '1.4142135623730950488');
});

test('entry point re-exports a complete surface', () => {
  assert.equal(typeof core.CalcNumber, 'function');
  assert.equal(typeof core.Rational, 'function');
  assert.equal(typeof core.Decimal, 'function');
  assert.equal(typeof core.DecimalContext, 'function');
  assert.equal(typeof core.add, 'function');
  assert.equal(typeof core.formatValue, 'function');
  assert.equal(typeof core.formatDecimal, 'function');
  assert.equal(typeof core.normalizePolicy, 'function');
  assert.equal(typeof core.decimal.sin, 'function');
  assert.equal(typeof core.rational.Rational, 'function');
  assert.equal(typeof core.format.formatRational, 'function');
  assert.equal(typeof core.exact.sin, 'function');
  assert.equal(core.ErrorCodes.DOMAIN_ERROR, 'domain_error');
  // a small end-to-end evaluation through the public surface
  const pol = core.normalizePolicy({ precision: 12, angleUnit: 'deg' });
  const expr = core.add(core.mul(core.CalcNumber.fromString('2'), core.sin(core.CalcNumber.fromString('30'), pol), pol), core.CalcNumber.fromString('1/2'), pol);
  assert.equal(core.formatValue(expr, pol), '3/2');
  assert.equal(core.formatValue(expr, { ...pol, mode: 'decimal' }), '1.5');
  const withDecimal = core.add(core.mul(core.CalcNumber.fromString('2'), core.sin(core.CalcNumber.fromString('30'), pol), pol), core.CalcNumber.fromString('0.5'), pol);
  assert.equal(core.formatValue(withDecimal, pol), '1.5');
  assert.equal(core.formatValue(withDecimal, { ...pol, mode: 'exact' }), '3/2');
});
