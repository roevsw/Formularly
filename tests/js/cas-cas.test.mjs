import test from 'node:test';
import assert from 'node:assert/strict';
import {
  parse,
  simplify,
  expand,
  cancel,
  combine,
  substitute,
  exprKey,
  toText,
  toLatex,
  evaluate,
  evaluateNumeric,
  simplifyEquation,
  ZERO,
  CasError,
  LimitError,
  DivisionByZeroError,
} from '../../app/js/core/cas/index.js';

const isZero = (expr) => {
  const s = simplify(expr);
  return s.type === 'num' && s.value.isZero();
};

const equivalent = (a, b) => {
  const ea = typeof a === 'string' ? parse(a) : a;
  const eb = typeof b === 'string' ? parse(b) : b;
  return isZero(subtractForTest(ea, eb));
};

// Use the public sub-expression path via simplify(a - b) without importing internals.
import { sub } from '../../app/js/core/cas/index.js';
function subtractForTest(a, b) {
  return sub(a, b);
}

const assertEquivalent = (a, b, msg = '') => {
  assert.ok(equivalent(a, b), msg || `expected ${typeof a === 'string' ? a : toText(a)} == ${typeof b === 'string' ? b : toText(b)}`);
};

test('simplify: acceptance-check arithmetic stays exact', () => {
  assert.equal(simplify('2+3×4').value.toString(), '14');
  assert.equal(simplify('0.1+0.2').value.toString(), '3/10');
  assert.equal(simplify('0.1+0.2').value.toDecimalString(), '0.3');
  assert.equal(simplify('1/3 + 1/6').value.toString(), '1/2');
  assert.equal(simplify('1/3 + 1/6').value.toDecimalString(), '0.5');
  assert.equal(simplify('2x + 3x - x').type, 'mul');
  assert.equal(toText(simplify('2x + 3x - x')), '4*x');
  assert.equal(evaluate('10!').toString(), '3628800');
  assert.equal(evaluate('nCr(10,3)').toString(), '120');
  assert.equal(simplify('1/2 + 1/3').value.toString(), '5/6');
  assert.equal(simplify('(3/4)/(9/8)').value.toString(), '2/3');
});

test('simplify: cancellation and rational combination', () => {
  assert.equal(exprKey(simplify('(x^2-1)/(x-1)')), exprKey(parse('x+1')));
  assert.equal(exprKey(simplify('(x^2+2x+1)/(x+1)')), exprKey(parse('x+1')));
  assert.equal(exprKey(simplify('(x^3-y^3)/(x-y)')), exprKey(parse('x^2+x*y+y^2')));
  assert.equal(exprKey(simplify('x/x')), exprKey(parse('1')));
  assert.equal(exprKey(simplify('(x+1)/(x+1)')), exprKey(parse('1')));
  assertEquivalent(simplify('1/x + 1/(x+1)'), '(2*x+1)/(x^2+x)');
  assert.match(toLatex(simplify('1/x + 1/(x+1)')), /\\frac/);
  assertEquivalent(simplify('(x^2-1)/(x^2+2x+1)'), '(x-1)/(x+1)');
  assertEquivalent(simplify('1/(1/x)'), 'x');
  assertEquivalent(simplify('(x^2-1)/(x-1) - (x+1)'), '0');
  assertEquivalent(simplify('(x+1)/(x+1) + (x-1)/(x-1)'), '2');
  assert.equal(exprKey(simplify('x^2 - 1 - (x-1)*(x+1)')), exprKey(ZERO));
});

test('simplify: powers, products and quotients', () => {
  assertEquivalent(simplify('(x^2)^3'), 'x^6');
  assertEquivalent(simplify('(x^(1/2))^2'), 'x');
  assertEquivalent(simplify('x^(1/2)*x^(1/2)'), 'x');
  assertEquivalent(simplify('x^a * x^b / x^c'), 'x^(a+b-c)');
  assertEquivalent(simplify('(x*y)^2'), 'x^2*y^2');
  assertEquivalent(simplify('(x*y)^-1'), '1/(x*y)');
  assertEquivalent(simplify('x*x^-1'), '1');
  assertEquivalent(simplify('x^0'), '1');
  assertEquivalent(simplify('(x+1)^0'), '1');
  assertEquivalent(simplify('0*x'), '0');
  assertEquivalent(simplify('x*(x+1) - x^2'), 'x');
  assertEquivalent(simplify('(x+1)^2 - x^2 - 2x'), '1');
  assertEquivalent(simplify('(x+1)^3 - (x^3 + 3x^2 + 3x + 1)'), '0');
  assert.throws(() => simplify('1/0'), DivisionByZeroError);
  assert.throws(() => simplify('0^(-1)'), DivisionByZeroError);
  assert.throws(() => simplify('0^0'), CasError);
});

test('simplify: square roots and exact radicals', () => {
  assertEquivalent(simplify('sqrt(8)'), '2*sqrt(2)');
  assertEquivalent(simplify('sqrt(12)'), '2*sqrt(3)');
  assertEquivalent(simplify('sqrt(12)/sqrt(3)'), '2');
  assertEquivalent(simplify('sqrt(2)*sqrt(2)'), '2');
  assertEquivalent(simplify('sqrt(8)*sqrt(2)'), '4');
  assertEquivalent(simplify('sqrt(2/9)'), 'sqrt(2)/3');
  assertEquivalent(simplify('sqrt(1/2)'), 'sqrt(2)/2');
  assertEquivalent(simplify('12^(5/2)'), '288*sqrt(3)');
  assertEquivalent(simplify('sqrt(4)'), '2');
  assertEquivalent(simplify('cbrt(16)'), '2*cbrt(2)');
  assertEquivalent(simplify('sqrt(50)'), '5*sqrt(2)');
  assert.equal(exprKey(simplify('(2*sqrt(2))^2')), exprKey(parse('8')));
  assertEquivalent(simplify('1/(sqrt(2)+1)'), 'sqrt(2) - 1');
  assertEquivalent(simplify('1/(sqrt(2)-1)'), 'sqrt(2) + 1');
  assertEquivalent(simplify('(2+sqrt(2))/(1-sqrt(2))'), '-4 - 3*sqrt(2)');
  assertEquivalent(simplify('1/(sqrt(8)+1)'), '(2*sqrt(2) - 1)/7');
  assertEquivalent(simplify('1/(1+sqrt(3))'), '(sqrt(3) - 1)/2');
  assertEquivalent(simplify('(3+2*sqrt(5))/(4-sqrt(5))'), '2 + sqrt(5)');
});

test('simplify: logarithms and exponentials', () => {
  assert.equal(simplify('ln(e^2)').value.toString(), '2');
  assert.equal(simplify('ln(e)').value.toString(), '1');
  assert.equal(simplify('ln(1)').value.toString(), '0');
  assert.equal(simplify('exp(0)').value.toString(), '1');
  assertEquivalent(simplify('exp(ln(x))'), 'x');
  assertEquivalent(simplify('e^(ln(x))'), 'x');
  assertEquivalent(simplify('exp(2*ln(x))'), 'x^2');
  assertEquivalent(simplify('e^(2*ln(x))'), 'x^2');
  assertEquivalent(simplify('exp(a)*exp(b)'), 'exp(a+b)');
  assertEquivalent(simplify('exp(a)*exp(b)*exp(c)'), 'exp(a+b+c)');
  assertEquivalent(simplify('exp(x)*exp(-x)'), '1');
  assertEquivalent(simplify('exp(2*x)/exp(x)'), 'exp(x)');
  assert.equal(simplify('log(1000, 10)').value.toString(), '3');
  assert.equal(simplify('log(8, 2)').value.toString(), '3');
  assert.equal(simplify('log(1, 7)').value.toString(), '0');
  assert.equal(simplify('log(x, x)').value.toString(), '1');
  assert.equal(simplify('log(x^2, x)').value.toString(), '2');
  assert.equal(simplify('log10(100)').value.toString(), '2');
  assert.equal(simplify('ln(exp(3*x))').type, 'mul');
});

test('simplify: trigonometric identities and special values', () => {
  assert.equal(simplify('sin(x)^2 + cos(x)^2').value.toString(), '1');
  assert.equal(simplify('(sin(x)+cos(x))^2 - 1 - 2*sin(x)*cos(x)').value.toString(), '0');
  assertEquivalent(simplify('3*sin(x)^2 + 2*cos(x)^2'), 'sin(x)^2 + 2');
  assertEquivalent(simplify('sin(pi/6)'), '1/2');
  assertEquivalent(simplify('cos(pi/3)'), '1/2');
  assertEquivalent(simplify('sin(pi/4)'), 'sqrt(2)/2');
  assertEquivalent(simplify('cos(pi/4)'), 'sqrt(2)/2');
  assertEquivalent(simplify('sin(pi/3)'), 'sqrt(3)/2');
  assertEquivalent(simplify('tan(pi/4)'), '1');
  assertEquivalent(simplify('tan(pi/3)'), 'sqrt(3)');
  assertEquivalent(simplify('sin(pi/2)'), '1');
  assertEquivalent(simplify('cos(pi)'), '-1');
  assertEquivalent(simplify('sin(0)'), '0');
  assertEquivalent(simplify('cos(0)'), '1');
  assertEquivalent(simplify('tan(0)'), '0');
  assertEquivalent(simplify('sin(pi/4)^2'), '1/2');
  assertEquivalent(simplify('sin(pi/4)^2 + cos(pi/4)^2'), '1');
  assertEquivalent(simplify('sin(-x)'), '-sin(x)');
  assertEquivalent(simplify('cos(-x)'), 'cos(x)');
  assertEquivalent(simplify('tan(-x)'), '-tan(x)');
  assertEquivalent(simplify('sin(2*pi)'), '0');
  assertEquivalent(simplify('cos(2*pi)'), '1');
  assertEquivalent(simplify('sin(asin(x))'), 'x');
  assertEquivalent(simplify('cos(acos(x))'), 'x');
});

test('simplify: inverse trigonometric exact values', () => {
  assertEquivalent(simplify('asin(0)'), '0');
  assertEquivalent(simplify('asin(1/2)'), 'pi/6');
  assertEquivalent(simplify('asin(1)'), 'pi/2');
  assertEquivalent(simplify('asin(-1/2)'), '-pi/6');
  assertEquivalent(simplify('acos(1/2)'), 'pi/3');
  assertEquivalent(simplify('acos(-1/2)'), '2*pi/3');
  assertEquivalent(simplify('acos(0)'), 'pi/2');
  assertEquivalent(simplify('acos(1)'), '0');
  assertEquivalent(simplify('acos(-1)'), 'pi');
  assertEquivalent(simplify('atan(1)'), 'pi/4');
  assertEquivalent(simplify('atan(-1)'), '-pi/4');
  assertEquivalent(simplify('atan(0)'), '0');
  assertEquivalent(simplify('asin(sqrt(2)/2)'), 'pi/4');
  assertEquivalent(simplify('atan(sqrt(3)/3)'), 'pi/6');
});

test('simplify: elementary exact functions', () => {
  assert.equal(simplify('10!').value.toString(), '3628800');
  assert.equal(simplify('0!').value.toString(), '1');
  assert.equal(simplify('factorial(6)').value.toString(), '720');
  assert.equal(simplify('nCr(10,3)').value.toString(), '120');
  assert.equal(simplify('nPr(5,2)').value.toString(), '20');
  assert.equal(simplify('nCr(5,0)').value.toString(), '1');
  assert.equal(simplify('nCr(5,6)').value.toString(), '0');
  assert.equal(simplify('gcd(12,18)').value.toString(), '6');
  assert.equal(simplify('gcd(12,18,30)').value.toString(), '6');
  assert.equal(simplify('lcm(4,6)').value.toString(), '12');
  assert.equal(simplify('min(3, -2, 5)').value.toString(), '-2');
  assert.equal(simplify('max(3, -2, 5)').value.toString(), '5');
  assert.equal(simplify('abs(-3/2)').value.toString(), '3/2');
  assert.equal(simplify('sign(-7)').value.toString(), '-1');
  assert.equal(simplify('floor(3/2)').value.toString(), '1');
  assert.equal(simplify('floor(-3/2)').value.toString(), '-2');
  assert.equal(simplify('ceil(3/2)').value.toString(), '2');
  assert.equal(simplify('ceil(-3/2)').value.toString(), '-1');
  assert.equal(simplify('round(5/2)').value.toString(), '3');
  assert.equal(simplify('round(-5/2)').value.toString(), '-3');
  assert.throws(() => simplify('factorial(-1)'), /Factorial/);
});

test('simplify: complex arithmetic with i', () => {
  assertEquivalent(simplify('(1+2i)*(3-i)'), '5+5i');
  assertEquivalent(simplify('(1+i)^2'), '2i');
  assertEquivalent(simplify('i^2'), '-1');
  assertEquivalent(simplify('i^3'), '-i');
  assertEquivalent(simplify('i^4'), '1');
  assertEquivalent(simplify('i^5'), 'i');
  assertEquivalent(simplify('sqrt(-4)'), '2i');
  assertEquivalent(simplify('sqrt(-8)'), '2i*sqrt(2)');
  assertEquivalent(simplify('(2+i)/(1-i)'), '1/2 + 3/2*i');
  assert.equal(toText(simplify('(2+i)/(1-i)')), '1/2 + 3/2*i');
  assert.equal(toText(simplify('(1+i)/(1-i)')), 'i');
  assert.equal(toText(simplify('1/(1+i)')), '1/2 - 1/2*i');
  assert.equal(toText(simplify('1/(2+3i)')), '2/13 - 3/13*i');
});

test('simplify: large powers stay compact instead of timing out', () => {
  const e = simplify('(x+1)^2000');
  assert.equal(e.type, 'pow');
  assert.equal(toText(e), '(x + 1)^2000');
  assert.throws(() => expand('(x+1)^1000'), LimitError);
});

test('expand distributes products and powers without touching denominators', () => {
  assert.equal(exprKey(expand('(x+1)^2')), exprKey(parse('x^2+2x+1')));
  assert.equal(exprKey(expand('(x+y)^3')), exprKey(parse('x^3+3x^2*y+3x*y^2+y^3')));
  assert.equal(exprKey(expand('(x+1)*(x-1)')), exprKey(parse('x^2-1')));
  assert.equal(exprKey(expand('2*(x+3)')), exprKey(parse('2x+6')));
  assert.equal(exprKey(expand('(2x+3y)^2')), exprKey(parse('4x^2+12xy+9y^2')));
  assert.equal(exprKey(expand('(x+1)*(x+2)*(x+3)')), exprKey(parse('x^3+6x^2+11x+6')));
  assert.equal(exprKey(expand('(x+y+z)^2')), exprKey(parse('x^2+y^2+z^2+2*x*y+2*x*z+2*y*z')));
  assert.equal(exprKey(expand('(x+1)/(x+2)')), exprKey(parse('(x+1)/(x+2)')));
  assertEquivalent(expand('(x+1)*(x+2)/(x+3)'), '(x^2+3x+2)/(x+3)');
  assert.equal(exprKey(expand('(x+1)^-1')), exprKey(parse('1/(x+1)')));
  assert.equal(toText(expand('sin((x+1)^2)')), 'sin(x^2 + 2*x + 1)');
  assert.equal(exprKey(expand('(x+1)^2 - x^2 - 2x')), exprKey(parse('1')));
  assert.throws(() => expand('(x+1)^1000'), LimitError);
  assert.throws(() => expand('(x+y+z)^200'), LimitError);
  assert.throws(() => expand('(x+y+z)^30', { maxTerms: 100 }), LimitError);
});

test('cancel, combine and substitute', () => {
  assert.equal(exprKey(cancel('(x^2-1)/(x-1)')), exprKey(parse('x+1')));
  assertEquivalent(cancel('(x^3-y^3)/(x-y)'), 'x^2+x*y+y^2');
  assertEquivalent(cancel('(x^2+2x+1)/(x^2-1)'), '(x+1)/(x-1)');
  assertEquivalent(combine('1/x + 1/y'), '(x+y)/(x*y)');
  assertEquivalent(combine('1/(x+1) + 1/(x-1)'), '(2*x)/(x^2-1)');
  assertEquivalent(combine('x/(x+1) - x/(x+1)'), '0');
  assert.equal(evaluate(substitute('(x+1)^2', { x: 3 })).toString(), '16');
  assert.equal(evaluate(substitute('x^2+y^2', { x: '1/2', y: '3/2' })).toString(), '5/2');
  assert.equal(evaluate(substitute('a*x+b', { a: 2, x: 'x+1', b: 3 }), { x: 4 }).toString(), '13');
  assertEquivalent(substitute('x^2+y', { x: 'a+1', y: '2' }), 'a^2 + 2*a + 3');
  assert.equal(toText(substitute('x + z', { x: 1, y: 2 })), 'z + 1');
});

test('evaluate exact rational values and errors', () => {
  assert.equal(evaluate('0.1+0.2').toString(), '3/10');
  assert.equal(evaluate('1/3+1/6').toString(), '1/2');
  assert.equal(evaluate('(x+1)^2', { x: 3 }).toString(), '16');
  assert.equal(evaluate('x^2', { x: '1/2' }).toString(), '1/4');
  assert.equal(evaluate('2^(-3)').toString(), '1/8');
  assert.equal(evaluate('sqrt(4)').toString(), '2');
  assert.equal(evaluate('sin(0)').toString(), '0');
  assert.equal(evaluate('sin(pi/6)').toString(), '1/2');
  assert.equal(evaluate('ln(e^2)').toString(), '2');
  assert.equal(evaluate('factorial(10)').toString(), '3628800');
  assert.equal(evaluate('nCr(10,3)').toString(), '120');
  assert.equal(evaluate('abs(-3/2)').toString(), '3/2');
  assert.equal(evaluate('floor(-3/2)').toString(), '-2');
  assert.equal(evaluate('ceil(-3/2)').toString(), '-1');
  assert.equal(evaluate('round(-5/2)').toString(), '-3');
  assert.throws(() => evaluate('x + 1'), (err) => err instanceof CasError && err.code === 'unknown_variable');
  assert.throws(() => evaluate('x + 1', { y: 2 }), /Unknown variable/);
  assert.throws(() => evaluate('sqrt(2)'), (err) => err instanceof CasError && err.code === 'not_exact');
  assert.throws(() => evaluate('1/0'), DivisionByZeroError);
  assert.throws(() => evaluate('0^(-1)'), DivisionByZeroError);
});

test('floating point evaluation for plotting and numeric checks', () => {
  const close = (a, b, eps = 1e-12) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);
  close(evaluateNumeric('sin(pi/2)'), 1);
  close(evaluateNumeric('cos(pi)'), -1);
  close(evaluateNumeric('2x + 1', { x: 3 }), 7);
  close(evaluateNumeric('x^2', { x: '1/2' }), 0.25);
  close(evaluateNumeric('sqrt(2)'), Math.SQRT2);
  close(evaluateNumeric('exp(2)'), Math.exp(2));
  close(evaluateNumeric('ln(e^2)'), 2);
  close(evaluateNumeric('log(100, 10)'), 2);
  close(evaluateNumeric('log10(1000)'), 3);
  close(evaluateNumeric('abs(-3/2)'), 1.5);
  close(evaluateNumeric('factorial(5)'), 120);
  close(evaluateNumeric('nCr(10,3)'), 120);
  close(evaluateNumeric('nPr(5,2)'), 20);
  assert.throws(() => evaluateNumeric('z + 1'), /Unknown variable/);
});

test('simplifyEquation keeps both sides and formats them', () => {
  const res = simplifyEquation('(x^2-1)/(x-1) = 2*x');
  assert.equal(toText(res.lhs), 'x + 1');
  assert.equal(toText(res.rhs), '2*x');
  assert.equal(res.text, 'x + 1 = 2*x');
  assert.equal(res.latex, 'x + 1 = 2 x');
});
