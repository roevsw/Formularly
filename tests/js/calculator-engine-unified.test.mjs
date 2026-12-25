import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import * as Calc from '../../app/js/core/calculator-engine.js';
import * as Core from '../../app/js/core/calc-engine.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SOURCE = fs.readFileSync(path.resolve(HERE, '../../app/js/core/calculator-engine.js'), 'utf8');

const ev = (input, options = {}) => Calc.evaluate(input, { angleMode: 'deg', ...options });

test('module surface keeps the calculator panel contract', () => {
  for (const name of [
    'CalcError', 'DEFAULT_OPTIONS', 'gcdBig', 'makeRat', 'ratToNumber', 'cleanFloat',
    'ratToDecimalString', 'formatValue', 'normalizeInput', 'normalizeOptions', 'looksLikeLatex',
    'evaluate', 'expressionToLatex', 'valueToLatex', 'valueToText', 'decimalTextToLatex',
    'addValues', 'subtractValues', 'zeroValue', 'evaluateAdvanced', 'toCoreValue', 'fromCoreValue',
  ]) {
    assert.ok(name in Calc, `missing export ${name}`);
  }
  assert.equal(Calc.DEFAULT_OPTIONS.angleMode, 'deg');
  assert.equal(Calc.DEFAULT_OPTIONS.precision, 12);
  assert.equal(Calc.looksLikeLatex('\\frac{1}{2}'), true);
  assert.equal(Calc.looksLikeLatex('1/2'), false);
});

test('evaluation is delegated to one computation core', () => {
  assert.match(SOURCE, /from '\.\/calc-engine\.js'/);
  assert.doesNotMatch(SOURCE, /\bclass Parser\b/);
  assert.doesNotMatch(SOURCE, /\bfunction tokenize\b/);
  assert.doesNotMatch(SOURCE, /\bfunction evalNode\b/);
  assert.doesNotMatch(SOURCE, /\bfunction parseExpr\b/);
  assert.equal(Calc.__internals.core, Core);
});

test('exact arithmetic, formatting and modes match the calculator contract', () => {
  const sum = ev('2+3×4');
  assert.equal(sum.display, '14');
  assert.equal(sum.exact, '14');
  assert.equal(sum.type, 'value');

  const decimal = ev('0.1+0.2');
  assert.equal(decimal.display, '0.3');
  assert.equal(decimal.exact, '3/10');
  assert.equal(decimal.decimal, '0.3');
  assert.equal(decimal.latex, '0.3');
  assert.equal(decimal.approximate, false);

  const fraction = ev('1/3 + 1/6');
  assert.equal(fraction.display, '1/2');
  assert.equal(fraction.exact, '1/2');
  assert.equal(fraction.decimal, '0.5');
  assert.equal(fraction.latex, '\\frac{1}{2}');
  assert.equal(fraction.equationLatex, '\\frac{1}{3} + \\frac{1}{6} = \\frac{1}{2}');

  assert.equal(ev('\\frac{1}{3}+\\frac{1}{6}').exact, '1/2');
  assert.equal(ev('sin(30)').exact, '1/2');
  assert.equal(ev('sin(30)', { exact: false }).display, '0.5');
  assert.equal(ev('sin(100)', { angleMode: 'grad' }).exact, '1');
  assert.equal(ev('1/3', { exact: false, precision: 5 }).display, '0.33333');
  assert.equal(ev('12345', { precision: 4, format: 'scientific' }).display, '1.235e+4');
  assert.equal(ev('12345', { precision: 4, format: 'scientific' }).latex, '1.235 \\times 10^{4}');
  assert.equal(ev('12345', { precision: 4, format: 'engineering' }).display, '12.35e+3');
  assert.equal(ev('0.0000001').display, '1e-7');
  assert.equal(ev('0.0000001').latex, '1 \\times 10^{-7}');
  assert.equal(ev('20!').display, '2432902008176640000');
  assert.equal(ev('20!').decimal, '2.43290200818e+18');
  assert.equal(ev('2^100').display, '1267650600228229401496703205376');
});

test('complex, functions, statistics and implicit multiplication keep working', () => {
  const complex = ev('(1+2i)(3−i)');
  assert.equal(complex.display, '5+5i');
  assert.equal(complex.exact, '5+5i');
  assert.equal(complex.latex, '5+5i');
  assert.equal(ev('sqrt(-4)').display, '2i');
  assert.equal(ev('1/i').display, '-i');
  const disabled = ev('sqrt(-4)', { complex: false });
  assert.equal(disabled.ok, false);
  assert.equal(disabled.error.code, 'DOMAIN');
  assert.match(disabled.error.message, /complex/i);

  assert.equal(ev('2pi').display, '6.28318530718');
  assert.equal(ev('2√9').display, '6');
  assert.equal(ev('1/2(4+4)').display, '4');
  assert.equal(ev('2^3(1+1)').display, '16');
  assert.equal(ev('(-8)^(1/3)').display, '-2');
  assert.equal(ev('variancep(1,2,3)').exact, '2/3');
  assert.equal(ev('prod(1,2,3,4)').display, '24');
  assert.equal(ev('round(2.345, 2)').display, '2.35');
  assert.equal(ev('round(-2.5)').display, '-3');
  assert.equal(ev('50%').exact, '1/2');
  assert.equal(ev('root(32,5)').display, '2');
  assert.equal(Core.evaluate('2^100000', { angleMode: 'deg' }).exact.length, 30103);
  assert.equal(ev('2^100000').display, '9.99002093014e+30102');
  assert.equal(ev('2^1000000').error.code, 'OVERFLOW');
  // Complex results with a float component stay combinable in the core.
  assert.equal(Core.evaluate('(-8)^(1/3)+1', { angleMode: 'deg' }).exact, '2+1.73205080757i');
  assert.equal(Core.evaluate('(1+i)^(1/2)+1', { angleMode: 'deg' }).ok, true);
  assert.equal(Core.evaluate('(1+2i)*(3-i)', { angleMode: 'deg' }).exact, '5+5i');
});

test('equality, assignments, functions and saved scope behave as before', () => {
  const yes = ev('1+2=3');
  assert.equal(yes.type, 'boolean');
  assert.equal(yes.display, 'true');
  assert.equal(yes.latex, '\\text{true}');
  assert.equal(ev('1+2=4').display, 'false');

  const vars = {};
  const funcs = {};
  const assigned = ev('a = 5', { vars, funcs });
  assert.equal(assigned.type, 'assignment');
  assert.equal(assigned.display, '5');
  assert.equal(assigned.equationLatex, 'a = 5 = 5');
  assert.deepEqual(assigned.assigned, { name: 'a', kind: 'variable' });
  assert.equal(vars.a.t, 'rat');
  assert.equal(vars.a.n, 5n);
  assert.equal(ev('a^2 + 1', { vars, funcs }).display, '26');

  const defined = ev('f(x) = x^2 + 1', { vars, funcs });
  assert.equal(defined.type, 'function');
  assert.equal(defined.display, 'f(x) defined');
  assert.equal(funcs.f.params[0], 'x');
  assert.equal(ev('f(3)', { vars, funcs }).display, '10');

  const constant = ev('pi = 3');
  assert.equal(constant.ok, false);
  assert.equal(constant.error.code, 'NAME');
});

test('answers and memory resolve through the shared scope', () => {
  const five = Calc.makeRat(5n, 1n);
  assert.equal(ev('Ans*2', { ans: [five] }).display, '10');
  assert.equal(ev('Ans1+1', { ans: [five] }).display, '6');
  const missing = ev('Ans2+1', { ans: [five] });
  assert.equal(missing.ok, false);
  assert.equal(missing.error.code, 'NAME');
  assert.equal(missing.error.message, 'Ans2 is not available yet');
  assert.equal(ev('memory+1').display, '1');
  assert.equal(ev('memory+1', { memory: Calc.makeRat(3n, 1n) }).display, '4');
  assert.equal(ev('mem*2', { memory: Calc.makeRat(3n, 1n) }).display, '6');
});

test('errors use the legacy codes, messages and positions', () => {
  const cases = [
    ['1/0', 'DIV_ZERO'],
    ['2+', 'PARSE'],
    ['foo(2)', 'NAME'],
    ['tan(90)', 'DOMAIN'],
    ['   ', 'EMPTY'],
    ['0b102', 'PARSE'],
    ['(1+2', 'PARSE'],
    ['2^1000000', 'OVERFLOW'],
    ['x^2-5x+6=0', 'NAME'],
  ];
  for (const [input, code] of cases) {
    const r = ev(input);
    assert.equal(r.ok, false, input);
    assert.equal(r.error.code, code, `${input}: ${JSON.stringify(r.error)}`);
    assert.ok(r.error.message.length > 0, input);
  }
  assert.match(ev('1/0').error.message, /Division by zero/);
  assert.match(ev('foo(2)').error.message, /Unknown function/);
  assert.match(ev('x^2-5x+6=0').error.message, /not defined/);
  assert.equal(ev('2+').error.position, 2);
  assert.equal(ev('foo(2)').error.position, 0);
});

test('latex preview helpers keep the expression contract', () => {
  assert.equal(Calc.expressionToLatex('1/3+1/6').latex, '\\frac{1}{3} + \\frac{1}{6}');
  assert.equal(Calc.expressionToLatex('2+3*4').latex, '2 + 3 \\cdot 4');
  assert.equal(Calc.expressionToLatex('sin(30)').latex, '\\sin\\left(30\\right)');
  assert.equal(Calc.expressionToLatex('sqrt(2)').latex, '\\sqrt{2}');
  assert.equal(Calc.expressionToLatex('nCr(10,3)').latex, '\\operatorname{nCr}\\left(10, 3\\right)');
  assert.equal(Calc.expressionToLatex('2+').ok, false);
  assert.equal(Calc.normalizeInput('\\frac{a}{b}'), '((a)/(b))');
  assert.equal(Calc.valueToLatex(Calc.makeRat(1n, 2n)), '\\frac{1}{2}');
  assert.equal(Calc.valueToText(Calc.makeRat(1n, 2n)), '1/2');
  assert.equal(Calc.decimalTextToLatex('1.5e3'), '1.5 \\times 10^{3}');
});

test('value helpers round-trip between the panel and core value shapes', () => {
  const half = Calc.makeRat(1n, 2n);
  const third = Calc.makeRat(1n, 3n);
  assert.equal(Calc.ratToDecimalString(Calc.makeRat(2n, 3n), 6).text, '0.666667');
  const sum = Calc.addValues(half, third);
  assert.deepEqual(sum, { t: 'rat', n: 5n, d: 6n });
  const diff = Calc.subtractValues(half, third);
  assert.deepEqual(diff, { t: 'rat', n: 1n, d: 6n });
  assert.deepEqual(Calc.zeroValue(), { t: 'rat', n: 0n, d: 1n });
  assert.deepEqual(Calc.formatValue(half, { exact: true }), {
    exact: '1/2', decimal: '0.5', display: '1/2', displayAlt: '0.5', latex: '\\frac{1}{2}', approximate: false,
  });
  const complex = Calc.toCoreValue({ t: 'cplx', re: half, im: third });
  assert.equal(complex.k, 'g');
  assert.deepEqual(Calc.fromCoreValue(Core.serializeValueObject(complex)), { t: 'cplx', re: half, im: third });
});

test('advanced evaluation pass-through covers solving and matrices', () => {
  const solved = Calc.evaluateAdvanced('x^2-5x+6=0', { angleMode: 'deg' });
  assert.equal(solved.ok, true);
  assert.equal(solved.kind, 'solution');
  assert.equal(solved.exact, 'x = 2, x = 3');
  const matrix = Calc.evaluateAdvanced('inv([[1,2],[3,4]])');
  assert.equal(matrix.kind, 'matrix');
  assert.equal(matrix.exact, '[[-2, 1], [3/2, -1/2]]');
  assert.equal(Calc.evaluateAdvanced('round(-2.5)').exact, '-3');
});
