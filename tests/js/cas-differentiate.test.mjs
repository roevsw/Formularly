import test from 'node:test';
import assert from 'node:assert/strict';
import {
  parse,
  simplify,
  differentiate,
  substitute,
  evaluate,
  evaluateNumeric,
  sub,
  exprKey,
  toText,
  toLatex,
  CasError,
  func,
} from '../../app/js/core/cas/index.js';

const assertZero = (expr) => {
  const s = simplify(expr);
  assert.ok(s.type === 'num' && s.value.isZero(), `expected zero, got ${toText(s)}`);
};

const assertDeriv = (input, expected, variable = 'x') => {
  const d = differentiate(input, variable);
  assertZero(sub(d, parse(expected)), `${input}: got ${toText(d)}, want ${expected}`);
};

test('differentiate: product and polynomial rules', () => {
  assert.equal(toText(differentiate('x*sin(x)')), 'x*cos(x) + sin(x)');
  assertDeriv('x*sin(x)', 'sin(x) + x*cos(x)');
  assertDeriv('x^2', '2*x');
  assertDeriv('3x^3 - 2x^2 + 5x - 7', '9*x^2 - 4*x + 5');
  assertDeriv('(x+1)^4', '4*(x+1)^3');
  assertDeriv('(x^2+1)*(x-1)', '2*x*(x-1) + x^2 + 1');
  assertDeriv('x/(x+1)', '1/(x+1)^2');
  assertDeriv('1/x', '-1/x^2');
  assertDeriv('sqrt(x)', '1/(2*sqrt(x))');
  assertDeriv('5', '0');
  assertDeriv('x', '1');
  assertDeriv('y^2', '0');
  assertDeriv('t^2 + 3*t', '2*t + 3', 't');
});

test('differentiate: chain rule for elementary functions', () => {
  assertDeriv('sin(x^2)', '2*x*cos(x^2)');
  assertDeriv('cos(3*x)', '-3*sin(3*x)');
  assertDeriv('tan(x)', '1/cos(x)^2');
  assertDeriv('ln(x^2)', '2/x');
  assertDeriv('ln(x)', '1/x');
  assertDeriv('exp(2*x)', '2*exp(2*x)');
  assertDeriv('e^x', 'e^x');
  assertDeriv('e^(2*x)', '2*e^(2*x)');
  assertDeriv('sin(x)*cos(x)', 'cos(x)^2 - sin(x)^2');
  assertDeriv('x^2*exp(x)', '2*x*exp(x) + x^2*exp(x)');
  assertDeriv('exp(sin(x))', 'cos(x)*exp(sin(x))');
  assertDeriv('log(x, 10)', '1/(x*ln(10))');
  assertDeriv('sinh(x)', 'cosh(x)');
  assertDeriv('cosh(x)', 'sinh(x)');
  assertDeriv('tanh(x)', '1/cosh(x)^2');
  assertDeriv('atan(x)', '1/(1+x^2)');
  assertDeriv('asin(x)', '1/sqrt(1-x^2)');
  assertDeriv('acos(x)', '-1/sqrt(1-x^2)');
  assertDeriv('abs(x)', 'sign(x)');
});

test('differentiate: general power rule and variable powers', () => {
  assertDeriv('x^x', 'x^x*(ln(x) + 1)');
  assertDeriv('x^a', 'a*x^(a-1)');
  assertDeriv('2^x', '2^x*ln(2)');
  assertDeriv('x^(1/2)', '1/(2*sqrt(x))');
});

test('differentiate: results agree numerically with central differences', () => {
  const cases = ['x*sin(x)', 'x^2*exp(x)', 'sin(x^2)', 'ln(x^2+1)', 'tan(x)', 'x^x', 'atan(x)', 'sqrt(x+2)'];
  const h = 1e-6;
  for (const expr of cases) {
    const d = differentiate(expr);
    for (const x of [0.7, 1.3, 2.1]) {
      const numeric = evaluateNumeric(d, { x });
      const f1 = evaluateNumeric(expr, { x: x + h });
      const f2 = evaluateNumeric(expr, { x: x - h });
      const fd = (f1 - f2) / (2 * h);
      assert.ok(Math.abs(numeric - fd) < 1e-4 * Math.max(1, Math.abs(fd)), `${expr} at ${x}: ${numeric} vs ${fd}`);
    }
  }
});

test('differentiate: rejects unsupported functions with a clear error', () => {
  assert.throws(() => differentiate('floor(x)'), (err) => err instanceof CasError && err.code === 'unsupported');
  assert.throws(() => differentiate('factorial(x)'), (err) => err instanceof CasError && err.code === 'unsupported');
  assert.throws(() => differentiate(func('foo', parse('x'))), (err) => err instanceof CasError && err.code === 'unsupported');
  assert.throws(() => differentiate('x', ''), CasError);
});
