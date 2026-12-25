import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  ExprError, tokenizeExpression, parseExpression, evaluateExpression,
  collectVariables, equivalentExpressions,
} from '../index.js';

test('expression evaluator honours precedence and associativity', () => {
  const cases = [
    ['2+3*4', 14], ['2+3*4^2', 50], ['2^3^2', 512], ['-3^2', -9], ['(-3)^2', 9],
    ['8/4/2', 1], ['1-2-3', -4], ['2(3+4)', 14], ['(1+2)(3+4)', 21], ['3(4+5)-6/3', 25],
    ['2^3*4', 32], ['2*3^2', 18], ['(1+2)^2', 9], ['10-2*3+1', 5],
  ];
  for (const [text, expected] of cases) assert.equal(evaluateExpression(text), expected, text);
});

test('postfix factorial, percent, absolute value and radicals', () => {
  assert.equal(evaluateExpression('10!'), 3628800);
  assert.equal(evaluateExpression('0!'), 1);
  assert.equal(evaluateExpression('50%'), 0.5);
  assert.equal(evaluateExpression('200*15%'), 30);
  assert.equal(evaluateExpression('|1-4|'), 3);
  assert.equal(evaluateExpression('|3-4|+|5-8|'), 4);
  assert.equal(evaluateExpression('√9'), 3);
  assert.equal(evaluateExpression('√9+2√4'), 7);
  assert.equal(evaluateExpression('√(16)+1'), 5);
  assert.equal(evaluateExpression('2^3!'), 64);
});

test('constants, unicode operators and mathematical functions', () => {
  assert.ok(Math.abs(evaluateExpression('pi') - Math.PI) < 1e-15);
  assert.ok(Math.abs(evaluateExpression('π') - Math.PI) < 1e-15);
  assert.ok(Math.abs(evaluateExpression('e') - Math.E) < 1e-15);
  assert.ok(Math.abs(evaluateExpression('sin(pi/6)') - 0.5) < 1e-15);
  assert.ok(Math.abs(evaluateExpression('cos(0)') - 1) < 1e-15);
  assert.ok(Math.abs(evaluateExpression('exp(ln(5))') - 5) < 1e-12);
  assert.ok(Math.abs(evaluateExpression('log(8,2)') - 3) < 1e-12);
  assert.ok(Math.abs(evaluateExpression('log10(1000)') - 3) < 1e-12);
  assert.ok(Math.abs(evaluateExpression('ln(e^2)') - 2) < 1e-12);
  assert.ok(Math.abs(evaluateExpression('cosh(0)') - 1) < 1e-15);
  assert.ok(Math.abs(evaluateExpression('sinh(ln(2))') - 0.75) < 1e-12);
  assert.equal(evaluateExpression('nCr(10,3)'), 120);
  assert.equal(evaluateExpression('nPr(10,3)'), 720);
  assert.equal(evaluateExpression('gcd(12,18)'), 6);
  assert.equal(evaluateExpression('lcm(4,6)'), 12);
  assert.equal(evaluateExpression('round(2.5)'), 3);
  assert.equal(evaluateExpression('round(-2.5)'), -3);
  assert.equal(evaluateExpression('floor(-1.5)'), -2);
  assert.equal(evaluateExpression('ceil(-1.5)'), -1);
  assert.equal(evaluateExpression('mod(7,3)'), 1);
  assert.ok(Math.abs(evaluateExpression('6÷2×3−1') - 8) < 1e-15);
  assert.ok(Math.abs(evaluateExpression('2·π') - 2 * Math.PI) < 1e-15);
  assert.equal(evaluateExpression('root(32,5)'), 2);
  assert.equal(evaluateExpression('cbrt(-8)'), -2);
});

test('variables are looked up in the supplied environment', () => {
  assert.equal(evaluateExpression('x^2+2x+1', { x: 3 }), 16);
  assert.ok(Math.abs(evaluateExpression('a*b+1', { a: 2.5, b: 4 }) - 11) < 1e-15);
  assert.throws(() => evaluateExpression('y+1', {}), ExprError);
  assert.deepEqual([...collectVariables(parseExpression('a*x^2 + sin(t) + pi + e'))].sort(), ['a', 't', 'x']);
});

test('syntax errors carry a useful position', () => {
  assert.throws(() => evaluateExpression(''), (err) => err instanceof ExprError && err.position === 0);
  assert.throws(() => evaluateExpression('2+*3'), (err) => err instanceof ExprError && err.position === 2);
  assert.throws(() => evaluateExpression('(1+2'), (err) => err instanceof ExprError && err.position === 4);
  assert.throws(() => evaluateExpression('2 +'), (err) => err instanceof ExprError && err.position === 3);
  assert.throws(() => evaluateExpression('foo(1)'), (err) => err instanceof ExprError && err.position === 0);
  assert.throws(() => evaluateExpression('sin(1,2)'), ExprError);
  assert.throws(() => evaluateExpression('1 @ 2'), ExprError);
  assert.ok(tokenizeExpression('2+3').length === 4);
});

test('expression equivalence uses sampling and reports mismatches', () => {
  assert.equal(equivalentExpressions('sin(x)^2+cos(x)^2', '1').ok, true);
  assert.equal(equivalentExpressions('sin(x) + x*cos(x)', 'x*cos(x) + sin(x)').ok, true);
  assert.equal(equivalentExpressions('3x^2', '3*x^2').ok, true);
  assert.equal(equivalentExpressions('x^2', 'x^3').ok, false);
  assert.equal(equivalentExpressions('(x+1)^2', 'x^2+2x+1').ok, true);
  assert.equal(equivalentExpressions('sqrt(x^2)', 'x').ok, true);
  assert.equal(equivalentExpressions('x^3/3', 'x^3/3 + C', { upToConstant: true }).ok, true);
  assert.equal(equivalentExpressions('x^3/3', 'x^3/3 + 5', { upToConstant: true }).ok, true);
  assert.equal(equivalentExpressions('x^2', 'x^2 + x', { upToConstant: true }).ok, false);
  assert.equal(equivalentExpressions('2*t+1', '1+2t', { variable: 't' }).ok, true);
  assert.equal(equivalentExpressions('x^2', 'not valid (((').ok, false);
  assert.equal(equivalentExpressions('1/(x-1)', '1/(x-1)').ok, true);
});

test('expression equivalence skips domain-invalid sample points', () => {
  assert.equal(equivalentExpressions('ln(x)', 'ln(x)').ok, true);
  assert.equal(equivalentExpressions('ln(x)', 'ln(x)+1').ok, false);
  assert.equal(equivalentExpressions('sqrt(x)', 'x^(1/2)').ok, true);
});
