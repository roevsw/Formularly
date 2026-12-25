import test from 'node:test';
import assert from 'node:assert/strict';
import {
  parse,
  simplify,
  toLatex,
  toText,
  exprKey,
  sub,
  ZERO,
  ParseError,
} from '../../app/js/core/cas/index.js';

const isZero = (e) => {
  const s = simplify(e);
  return s.type === 'num' && s.value.isZero();
};

const roundTrip = (input, render) => {
  const e = typeof input === 'string' ? parse(input) : input;
  const text = render(e);
  const back = parse(text);
  const diff = sub(e, back);
  assert.ok(isZero(diff), `${typeof input === 'string' ? input : toText(input)} -> ${text} -> ${toText(back)} (diff ${toText(simplify(diff))})`);
  return text;
};

test('toLatex: fractions, powers, roots and signs', () => {
  assert.equal(toLatex(parse('1/2')), '\\frac{1}{2}');
  assert.equal(toLatex(parse('(x+1)/(x-1)')), '\\frac{\\left(x + 1\\right)}{\\left(x - 1\\right)}');
  assert.equal(toLatex(parse('x^2')), 'x^{2}');
  assert.equal(toLatex(parse('x^(2/3)')), 'x^{\\frac{2}{3}}');
  assert.equal(toLatex(parse('sqrt(8)')), '\\sqrt{8}');
  assert.equal(toLatex(simplify('sqrt(8)')), '2 \\sqrt{2}');
  assert.equal(toLatex(parse('1/sqrt(2)')), '\\frac{1}{\\sqrt{2}}');
  assert.equal(toLatex(simplify('1/sqrt(2)')), '\\frac{\\sqrt{2}}{2}');
  assert.equal(toLatex(parse('x^(-1)')), '\\frac{1}{x}');
  assert.equal(toLatex(parse('x^(-2)')), '\\frac{1}{x^{2}}');
  assert.equal(toLatex(parse('-x^2 + 2x - 1')), '-x^{2} + 2 x - 1');
  assert.equal(toLatex(parse('-1/2*x')), '-\\frac{x}{2}');
  assert.equal(toLatex(parse('(2x+1)/(x^2+x)')), '\\frac{\\left(2 x + 1\\right)}{\\left(x^{2} + x\\right)}');
});

test('toLatex: functions, Greek letters, subscripts and factorial', () => {
  assert.equal(toLatex(parse('sin(x)')), '\\sin(x)');
  assert.equal(toLatex(parse('cos(2x)')), '\\cos(2 x)');
  assert.equal(toLatex(parse('ln(x)')), '\\ln(x)');
  assert.equal(toLatex(parse('exp(x)')), '\\exp(x)');
  assert.equal(toLatex(parse('e^x')), 'e^{x}');
  assert.equal(toLatex(parse('log(x, 10)')), '\\log_{10}(x)');
  assert.equal(toLatex(parse('abs(x-1)')), '\\left|x - 1\\right|');
  assert.equal(toLatex(parse('factorial(x+1)')), '\\left(x + 1\\right)!');
  assert.equal(toLatex(parse('theta + alpha')), '\\alpha + \\theta');
  assert.equal(toLatex(parse('x_1 + y_2')), 'x_{1} + y_{2}');
  assert.equal(toLatex(parse('nCr(10,3)')), '\\operatorname{nCr}(10, 3)');
  assert.equal(toLatex(parse('floor(3/2)')), '\\operatorname{floor}(\\frac{3}{2})');
  assert.equal(toLatex(parse('atan(x)')), '\\arctan(x)');
});

test('toLatex and toText round-trip through the parser', () => {
  const expressions = [
    'x^2 - 5x + 6',
    '(x+1)^2',
    '1/(x^2-1)',
    '(x^2-y^2)/(x-y)',
    '(2x+1)/(x^2+x)',
    'sqrt(8)',
    '2*sqrt(2)',
    'sin(x)^2 + cos(x)^2',
    'sin(pi/6)',
    'cos(pi/6)',
    'pi/6',
    '-pi/4',
    '2*pi/3',
    'e^(2*x)',
    'exp(2*x)',
    'log(100, 10)',
    'x^(2/3)',
    'x^(-2)',
    'x^(-1/2)',
    '1/(2*(x-1))',
    '-1/(2*(x+1))',
    '(3x+2)/(x^2-1)',
    'abs(x-1)',
    'factorial(x+1)',
    'nCr(10,3)',
    'theta + alpha',
    'x_1 + y_2',
    '(1+2i)*(3-i)',
    '(x+1)*(x-1)*(x+2)',
    '1/x + 1/y',
    'x^a * x^b',
    'sin(2x)',
    'cos(x)^2',
    'sqrt(x^2+1)',
    'log(x, 2)',
  ];
  for (const input of expressions) {
    roundTrip(input, toLatex);
    roundTrip(input, toText);
  }
});

test('simplified and factored forms round-trip', () => {
  const cases = [
    simplify('(x^2-1)/(x-1)'),
    simplify('1/x + 1/(x+1)'),
    simplify('sqrt(8)'),
    simplify('sin(x)^2 + cos(x)^2'),
    simplify('sin(pi/6)'),
    simplify('(1+2i)*(3-i)'),
  ];
  for (const e of cases) {
    roundTrip(e, toLatex);
    roundTrip(e, toText);
  }
});

test('toText is readable, canonical and parseable', () => {
  assert.equal(toText(parse('2x+1')), '2*x + 1');
  assert.equal(toText(parse('(x+1)/(x-1)')), '(x - 1)^(-1)*(x + 1)');
  assert.equal(toText(parse('x^2 - 5x + 6')), 'x^2 - 5*x + 6');
  assert.equal(toText(parse('sin(x)^2 + 1')), '(sin(x))^2 + 1');
  assert.equal(toText(parse('pi + 1')), 'pi + 1');
  assert.equal(toText(parse('2^(-3)')), '1/8');
  assert.equal(exprKey(parse(toText(parse('(x+1)^2')))), exprKey(parse('(x+1)^2')));
});

test('parser rejects malformed LaTeX cleanly', () => {
  assert.throws(() => parse('\\frac{1}{2'), ParseError);
  assert.throws(() => parse('\\sqrt[3{8}'), ParseError);
  assert.throws(() => parse('\\left(x+1'), ParseError);
  assert.throws(() => parse('\\right)'), ParseError);
  assert.throws(() => parse('x^2^'), ParseError);
});
