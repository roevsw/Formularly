import test from 'node:test';
import assert from 'node:assert/strict';

import {
  Complex,
  Rational,
  ComplexParseError,
  ComplexEvalError,
  tokenize,
  parse,
  evaluate,
  tryEvaluate,
  parseComplex,
  builtinFunctionNames,
} from '../../app/js/core/calculator/complex/index.js';

function assertExactValue(value, reText, imText = '0') {
  assert.equal(value.exact, true, `expected exact value, got ${value.toString()}`);
  assert.equal(value.reRat.toString(), reText, 'real part');
  assert.equal(value.imRat.toString(), imText, 'imaginary part');
}

function assertApprox(value, re, im = 0, tol = 1e-11) {
  assert.ok(value instanceof Complex);
  const scale = Math.max(1, Math.abs(re), Math.abs(im));
  assert.ok(
    Math.abs(value.re - re) <= tol * scale && Math.abs(value.im - im) <= tol * scale,
    `expected (${re}, ${im}), got (${value.re}, ${value.im})`,
  );
}

test('acceptance calculations', () => {
  assertExactValue(evaluate('2+3×4'), '14');
  assertExactValue(evaluate('0.1+0.2'), '3/10');
  assert.equal(evaluate('0.1+0.2').re, 0.3);
  assertExactValue(evaluate('1/3 + 1/6'), '1/2');
  assertExactValue(evaluate('sin(30)', { angleMode: 'deg' }), '1/2');
  assertApprox(evaluate('ln(e^2)'), 2);
  assertExactValue(evaluate('10!'), '3628800');
  assertExactValue(evaluate('nCr(10,3)'), '120');
  assertExactValue(evaluate('(1+2i)(3−i)'), '5', '5');
  assertExactValue(evaluate('√(−4)'), '0', '2');
  assertExactValue(evaluate('2+3*4'), '14');
});

test('precedence, powers and unary signs', () => {
  assertExactValue(evaluate('-2^2'), '-4');
  assertExactValue(evaluate('(-2)^2'), '4');
  assertExactValue(evaluate('2^3^2'), '512');
  assertExactValue(evaluate('2^-3'), '1/8');
  assertExactValue(evaluate('2**3'), '8');
  assertExactValue(evaluate('2i^2'), '-2');
  assertExactValue(evaluate('-i^2'), '1');
  assertExactValue(evaluate('1/2i'), '0', '1/2');
  assertExactValue(evaluate('(1/2)i'), '0', '1/2');
  assertExactValue(evaluate('i(1+i)'), '-1', '1');
  assertExactValue(evaluate('2(3+4i)'), '6', '8');
  assertExactValue(evaluate('(1+i)(1-i)'), '2');
  assertExactValue(evaluate('[1+2i](3-i)'), '5', '5');
  assertExactValue(evaluate('{1+i}^2'), '0', '2');
  assertExactValue(evaluate('2^10'), '1024');
  assertExactValue(evaluate('2^100'), '1267650600228229401496703205376');
  assertExactValue(evaluate('(-1)^3'), '-1');
  assertExactValue(evaluate('1+2*3'), '7');
  assertExactValue(evaluate('(1+2)*3'), '9');
});

test('unicode operators, constants and superscripts', () => {
  assertExactValue(evaluate('2×3÷4−1'), '1/2');
  assertExactValue(evaluate('10⁻²'), '1/100');
  assertExactValue(evaluate('2³'), '8');
  assertExactValue(evaluate('2⁰'), '1');
  assertExactValue(evaluate('i²'), '-1');
  assertExactValue(evaluate('2j'), '0', '2');
  assertApprox(evaluate('π'), Math.PI);
  assertApprox(evaluate('2π'), 2 * Math.PI);
  assertApprox(evaluate('τ'), 2 * Math.PI);
  assertApprox(evaluate('φ'), (1 + Math.sqrt(5)) / 2);
  assertApprox(evaluate('2e'), 2 * Math.E);
  assertExactValue(evaluate('2e3'), '2000');
  assertExactValue(evaluate('2e-3'), '1/500');
  assertApprox(evaluate('π/2'), Math.PI / 2);
});

test('implicit multiplication and absolute value bars', () => {
  assertExactValue(evaluate('2 sin(30)', { angleMode: 'deg' }), '1');
  assertExactValue(evaluate('sin(30)cos(60)', { angleMode: 'deg' }), '1/4');
  assertExactValue(evaluate('2√9'), '6');
  assertExactValue(evaluate('√4+1'), '3');
  assertExactValue(evaluate('|3+4i|'), '5');
  assertExactValue(evaluate('|-3|'), '3');
  assertExactValue(evaluate('|i|'), '1');
  assertExactValue(evaluate('||3+4i||'), '5');
  assertExactValue(evaluate('2|3+4i|'), '10');
  assertApprox(evaluate('|1+i|'), Math.SQRT2);
  assertApprox(evaluate('|3+4i|+|1+i|'), 5 + Math.SQRT2);
  assertApprox(evaluate('|(1+i)(3-4i)|'), 5 * Math.SQRT2);
  assertApprox(evaluate('|(3+4i)(1-i)|'), Math.sqrt(50));
});

test('percent and factorial postfix operators', () => {
  assertExactValue(evaluate('50%'), '1/2');
  assertExactValue(evaluate('200*10%'), '20');
  assertExactValue(evaluate('0!'), '1');
  assertExactValue(evaluate('5!'), '120');
  assertExactValue(evaluate('(2+3)!'), '120');
  assertExactValue(evaluate('-1!'), '-1');
});

test('exact and numeric special angles in degree, radian and grad mode', () => {
  const deg = (expr) => evaluate(expr, { angleMode: 'deg' });
  assertExactValue(deg('sin(0)'), '0');
  assertExactValue(deg('sin(30)'), '1/2');
  assertExactValue(deg('sin(90)'), '1');
  assertExactValue(deg('sin(150)'), '1/2');
  assertExactValue(deg('sin(180)'), '0');
  assertExactValue(deg('sin(210)'), '-1/2');
  assertExactValue(deg('sin(270)'), '-1');
  assertExactValue(deg('sin(330)'), '-1/2');
  assertExactValue(deg('sin(-30)'), '-1/2');
  assertExactValue(deg('sin(390)'), '1/2');
  assertExactValue(deg('cos(0)'), '1');
  assertExactValue(deg('cos(60)'), '1/2');
  assertExactValue(deg('cos(90)'), '0');
  assertExactValue(deg('cos(120)'), '-1/2');
  assertExactValue(deg('cos(180)'), '-1');
  assertExactValue(deg('cos(240)'), '-1/2');
  assertExactValue(deg('cos(300)'), '1/2');
  assertExactValue(deg('tan(45)'), '1');
  assertExactValue(deg('tan(135)'), '-1');
  assertExactValue(deg('tan(225)'), '1');
  assertExactValue(deg('tan(315)'), '-1');
  assertExactValue(deg('tan(0)'), '0');
  assertApprox(deg('sin(60)'), Math.sqrt(3) / 2);
  assertApprox(deg('cos(30)'), Math.sqrt(3) / 2);
  assertApprox(deg('sin(45)'), Math.SQRT1_2);
  assertApprox(deg('cos(45)'), Math.SQRT1_2);
  assertApprox(deg('tan(60)'), Math.sqrt(3));
  assert.throws(() => deg('tan(90)'), (error) => error instanceof ComplexEvalError && error.code === 'ERR_DOMAIN');
  assert.throws(() => deg('tan(270)'), ComplexEvalError);

  assertExactValue(evaluate('sin(30°)'), '1/2');
  assertExactValue(evaluate('cos(60°)'), '1/2');
  assertExactValue(evaluate('sin(90°)'), '1');
  assertExactValue(evaluate('sin(-30°)'), '-1/2');
  assertExactValue(evaluate('cos(-60°)'), '1/2');
  assertExactValue(evaluate('tan(-45°)'), '-1');
  assertExactValue(evaluate('tan(45°)'), '1');
  assertExactValue(evaluate('sin(30°+60°)'), '1');
  assertExactValue(evaluate('cos(30°+60°)'), '0');
  assertExactValue(evaluate('sin(45°+45°)'), '1');
  assertApprox(evaluate('sin(30°+15°)'), Math.SQRT1_2);
  assertApprox(evaluate('sin(30°+15°)', { angleMode: 'deg' }), Math.SQRT1_2);
  assertApprox(evaluate('sin(30°+15)'), Math.SQRT1_2);
  assert.throws(() => evaluate('tan(45°+45°)'), (error) => error.code === 'ERR_DOMAIN');
  assertExactValue(evaluate('cis(90°+90°)'), '-1');
  assertExactValue(evaluate('polar(2,90°+90°)'), '-2');
  assertExactValue(evaluate('sin(pi)'), '0');
  assertExactValue(evaluate('cos(pi)'), '-1');
  assertExactValue(evaluate('sin(pi/6)'), '1/2');
  assertExactValue(evaluate('cos(pi/3)'), '1/2');
  assertExactValue(evaluate('sin(5*pi/6)'), '1/2');
  assertExactValue(evaluate('cos(2*pi)'), '1');
  assertExactValue(evaluate('sin(3*pi/2)'), '-1');
  assertExactValue(evaluate('tan(pi/4)'), '1');
  assertApprox(evaluate('sin(pi/4)'), Math.SQRT1_2);
  assertApprox(evaluate('sin(2*pi/3)'), Math.sqrt(3) / 2);
  assertApprox(evaluate('sin(30)'), Math.sin(30));
  assert.throws(() => evaluate('tan(pi/2)'), (error) => error.code === 'ERR_DOMAIN');

  const grad = (expr) => evaluate(expr, { angleMode: 'grad' });
  assertExactValue(grad('sin(100)'), '1');
  assertExactValue(grad('cos(100)'), '0');
  assertExactValue(grad('sin(300)'), '-1');
  assertExactValue(grad('tan(50)'), '1');
  assertApprox(grad('sin(50)'), Math.SQRT1_2);
});

test('trig reciprocal and inverse functions with exact angles', () => {
  const deg = (expr) => evaluate(expr, { angleMode: 'deg' });
  assertExactValue(deg('sec(0)'), '1');
  assertExactValue(deg('sec(60)'), '2');
  assertExactValue(deg('csc(30)'), '2');
  assertExactValue(deg('csc(90)'), '1');
  assertExactValue(deg('cot(45)'), '1');
  assert.throws(() => deg('sec(90)'), (error) => error.code === 'ERR_DOMAIN');
  assert.throws(() => deg('csc(180)'), ComplexEvalError);
  assert.throws(() => deg('cot(0)'), ComplexEvalError);

  assertExactValue(deg('asin(0)'), '0');
  assertExactValue(deg('asin(1/2)'), '30');
  assertExactValue(deg('asin(1)'), '90');
  assertExactValue(deg('asin(-1/2)'), '-30');
  assertExactValue(deg('asin(-1)'), '-90');
  assertExactValue(deg('acos(1)'), '0');
  assertExactValue(deg('acos(1/2)'), '60');
  assertExactValue(deg('acos(0)'), '90');
  assertExactValue(deg('acos(-1/2)'), '120');
  assertExactValue(deg('acos(-1)'), '180');
  assertExactValue(deg('atan(0)'), '0');
  assertExactValue(deg('atan(1)'), '45');
  assertExactValue(deg('atan(-1)'), '-45');
  assertExactValue(deg('asec(2)'), '60');
  assertExactValue(deg('acsc(2)'), '30');
  assertExactValue(deg('acot(1)'), '45');
  assertExactValue(deg('acot(0)'), '90');
  assertExactValue(deg('atan2(1,1)'), '45');
  assertExactValue(deg('atan2(0,-1)'), '180');
  assertExactValue(deg('atan2(-1,0)'), '-90');
  assertExactValue(deg('atan2(0,1)'), '0');

  assertExactValue(evaluate('asin(1/2)', { angleMode: 'grad' }), '100/3');
  assertExactValue(evaluate('asin(1)', { angleMode: 'grad' }), '100');
  assertApprox(evaluate('asin(1)'), Math.PI / 2);
  assertApprox(evaluate('asin(1/2)'), Math.PI / 6);
  assertApprox(evaluate('acos(-1)'), Math.PI);
  assertApprox(evaluate('atan(1)'), Math.PI / 4);
  assertApprox(evaluate('atan2(1,1)'), Math.PI / 4);
  assertExactValue(evaluate('asin(0)'), '0');
});

test('argument, cis, polar syntax and degree literals', () => {
  const deg = (expr) => evaluate(expr, { angleMode: 'deg' });
  assertExactValue(deg('arg(1)'), '0');
  assertExactValue(deg('arg(-1)'), '180');
  assertExactValue(deg('arg(i)'), '90');
  assertExactValue(deg('arg(-i)'), '-90');
  assertExactValue(evaluate('arg(-1)', { angleMode: 'grad' }), '200');
  assertApprox(evaluate('arg(-1)'), Math.PI);
  assertApprox(deg('arg(1+i)'), 45);

  assertExactValue(deg('cis(0)'), '1');
  assertExactValue(deg('cis(90)'), '0', '1');
  assertExactValue(deg('cis(180)'), '-1');
  assertExactValue(deg('cis(270)'), '0', '-1');
  assertApprox(deg('cis(60)'), 0.5, Math.sqrt(3) / 2);
  assertExactValue(evaluate('cis(pi/2)'), '0', '1');
  assertExactValue(evaluate('cis(pi)'), '-1');
  assertApprox(evaluate('cis(pi/3)'), 0.5, Math.sqrt(3) / 2);

  assertExactValue(deg('polar(2,90)'), '0', '2');
  assertExactValue(deg('rect(3,180)'), '-3');
  assertApprox(deg('polar(2,30)'), Math.sqrt(3), 1);
  assertExactValue(deg('2∠90'), '0', '2');
  assertExactValue(evaluate('2∠90°'), '0', '2');
  assertExactValue(evaluate('2∠(pi/2)'), '0', '2');
  assertExactValue(deg('(3+4i)'), '3', '4');
  assertApprox(deg('5∠53.13010235415598'), 3, 4, 1e-9);
});

test('complex roots, powers and elementary functions through evaluation', () => {
  assertExactValue(evaluate('sqrt(-4)'), '0', '2');
  assertExactValue(evaluate('sqrt(-1)'), '0', '1');
  assertExactValue(evaluate('sqrt(2i)'), '1', '1');
  assertExactValue(evaluate('sqrt(3+4i)'), '2', '1');
  assertExactValue(evaluate('root(-4,2)'), '0', '2');
  assertExactValue(evaluate('root(16,4)'), '2');
  assertExactValue(evaluate('root(16/81,4)'), '2/3');
  assertExactValue(evaluate('∛8'), '2');
  assertExactValue(evaluate('∜16'), '2');
  assertApprox(evaluate('root(-8,3)'), 1, Math.sqrt(3));
  assertApprox(evaluate('cbrt(-8)'), 1, Math.sqrt(3));
  assertExactValue(evaluate('8^(2/3)'), '4');
  assertExactValue(evaluate('16^(3/4)'), '8');
  assertExactValue(evaluate('(3+4i)^(1/2)'), '2', '1');
  assertExactValue(evaluate('(2+11i)^(1/3)'), '2', '1');
  assertApprox(evaluate('i^i'), Math.exp(-Math.PI / 2));
  assertApprox(evaluate('(1+i)^(1+i)'), 0.2739572538301211, 0.5837007587586147);
  assertExactValue(evaluate('exp(0)'), '1');
  assertApprox(evaluate('exp(i*pi)'), -1, 0);
  assertExactValue(evaluate('ln(1)'), '0');
  assertApprox(evaluate('ln(-1)'), 0, Math.PI);
  assertApprox(evaluate('ln(i)'), 0, Math.PI / 2);
  assertExactValue(evaluate('log(100)'), '2');
  assertExactValue(evaluate('log(1000,10)'), '3');
  assertExactValue(evaluate('log(0.01,10)'), '-2');
  assertExactValue(evaluate('log2(8)'), '3');
  assertExactValue(evaluate('log(9,3)'), '2');
  assertExactValue(evaluate('log(0.5,2)'), '-1');
  assert.throws(() => evaluate('log(2,1)'), ComplexEvalError);
  assertApprox(evaluate('sin(1+i)'), Math.sin(1) * Math.cosh(1), Math.cos(1) * Math.sinh(1));
  assertExactValue(evaluate('sinh(0)'), '0');
  assertExactValue(evaluate('cosh(0)'), '1');
  assertExactValue(evaluate('tanh(0)'), '0');
  assertExactValue(evaluate('asinh(0)'), '0');
  assertExactValue(evaluate('acosh(1)'), '0');
  assertExactValue(evaluate('atanh(0)'), '0');
  assert.throws(() => evaluate('atanh(1)'), (error) => error.code === 'ERR_DOMAIN');
  assertApprox(evaluate('asinh(sinh(1))'), 1);
  assertApprox(evaluate('atanh(tanh(0.5))'), 0.5);
  assertApprox(evaluate('acosh(2)'), Math.acosh(2));
});

test('real-part helpers, rounding and integer functions', () => {
  assertExactValue(evaluate('re(3+4i)'), '3');
  assertExactValue(evaluate('im(3+4i)'), '4');
  assertExactValue(evaluate('real(3+4i)'), '3');
  assertExactValue(evaluate('imag(3+4i)'), '4');
  assertExactValue(evaluate('conj(3+4i)'), '3', '-4');
  assertExactValue(evaluate('sign(3+4i)'), '3/5', '4/5');
  assertExactValue(evaluate('sign(-2)'), '-1');
  assertExactValue(evaluate('sign(0)'), '0');
  assertExactValue(evaluate('floor(7/2)'), '3');
  assertExactValue(evaluate('ceil(7/2)'), '4');
  assertExactValue(evaluate('floor(-7/2)'), '-4');
  assertExactValue(evaluate('ceil(-7/2)'), '-3');
  assertExactValue(evaluate('round(5/2)'), '3');
  assertExactValue(evaluate('round(-5/2)'), '-3');
  assertExactValue(evaluate('round(2.5)'), '3');
  assertExactValue(evaluate('trunc(-7/3)'), '-2');
  assertExactValue(evaluate('floor(2.9)'), '2');
  assertExactValue(evaluate('ceil(2.1)'), '3');
  assertExactValue(evaluate('mod(7,3)'), '1');
  assertExactValue(evaluate('mod(-1,3)'), '2');
  assertExactValue(evaluate('mod(7,-3)'), '-2');
  assertExactValue(evaluate('gcd(48,18)'), '6');
  assertExactValue(evaluate('gcd(12,18,24)'), '6');
  assertExactValue(evaluate('lcm(4,6)'), '12');
  assertExactValue(evaluate('lcm(2,3,4)'), '12');
  assertExactValue(evaluate('npr(5,3)'), '60');
  assertExactValue(evaluate('fact(6)'), '720');
  assertExactValue(evaluate('factorial(0)'), '1');
  assertExactValue(evaluate('binom(10,3)'), '120');
  assert.throws(() => evaluate('floor(1+i)'), (error) => error.code === 'ERR_DOMAIN');
  assert.throws(() => evaluate('mod(1,0)'), (error) => error.code === 'ERR_DIVISION_BY_ZERO');
  assert.throws(() => evaluate('(-1)!'), (error) => error.code === 'ERR_DOMAIN');
  assert.throws(() => evaluate('2.5!'), (error) => error.code === 'ERR_DOMAIN');
  assert.throws(() => evaluate('(1+i)!'), (error) => error.code === 'ERR_DOMAIN');
  assert.throws(() => evaluate('ncr(3,5)'), (error) => error.code === 'ERR_DOMAIN');
  assert.throws(() => evaluate('ncr(-1,2)'), ComplexEvalError);
  assert.throws(() => evaluate('ncr(5.5,2)'), ComplexEvalError);
  assert.throws(() => evaluate('gcd(1.5,2)'), ComplexEvalError);
});

test('variables, constants and user functions', () => {
  assertExactValue(evaluate('a^2+3a', { variables: { a: 2 } }), '10');
  const map = new Map([['z', new Complex(3, 4)]]);
  assertExactValue(evaluate('conj(z)*z', { variables: map }), '25');
  assertExactValue(evaluate('t+t', { variables: { t: new Rational(1n, 2n) } }), '1');
  assertExactValue(evaluate('x(2+1)', { variables: { x: 3 } }), '9');
  assertApprox(evaluate('2g', { constants: { g: 9.81 } }), 19.62);
  assertExactValue(evaluate('f(3)', { functions: { f: (z) => z.mul(z).add(1) } }), '10');
  assertExactValue(evaluate('f(i)', { functions: { f: (z) => z.mul(z).add(1) } }), '0');
  assertExactValue(
    evaluate('add(1,2)', { functions: { add: { fn: (a, b) => a.add(b), arity: 2 } } }),
    '3',
  );
  assert.throws(
    () => evaluate('add(1)', { functions: { add: { fn: (a, b) => a.add(b), arity: 2 } } }),
    (error) => error.code === 'ERR_ARITY',
  );
  assertExactValue(evaluate('double(3)', { functions: { double: (z) => z.re * 2 } }), '6');
  assert.throws(() => evaluate('missing(1)'), (error) => error.code === 'ERR_UNKNOWN_FUNCTION');
  assert.throws(() => evaluate('missing+1'), (error) => error.code === 'ERR_UNKNOWN_NAME');
  assert.throws(() => evaluate('a(1,2)', { variables: { a: 2 } }), (error) => error.code === 'ERR_UNKNOWN_FUNCTION');
});

test('decimal mode disables exact literals while retaining complex support', () => {
  const third = evaluate('1/3', { exact: false });
  assert.equal(third.exact, false);
  assert.ok(Math.abs(third.re - 1 / 3) < 1e-16);
  const sum = evaluate('0.1+0.2', { exact: false });
  assert.equal(sum.exact, false);
  assert.ok(Math.abs(sum.re - 0.3) < 1e-15);
  const s = evaluate('sin(30)', { angleMode: 'deg', exact: false });
  assert.equal(s.exact, false);
  assert.ok(Math.abs(s.re - 0.5) < 1e-15);
  const p = evaluate('i^2', { exact: false });
  assert.equal(p.exact, false);
  assertApprox(p, -1);
});

test('parse and tokenize expose positioned syntax trees', () => {
  const tokens = tokenize('2+3i');
  assert.deepEqual(tokens.map((t) => t.type), ['number', 'op', 'number', 'ident', 'eof']);
  assert.equal(tokens[0].pos, 1);
  assert.equal(tokens[2].pos, 3);
  assert.equal(tokens[3].value, 'i');
  const ast = parse('(1+2i)(3-i)');
  assert.equal(ast.type, 'binary');
  assert.equal(ast.op, '*');
  const value = evaluate(ast);
  assertExactValue(value, '5', '5');
  assertExactValue(parseComplex('(1+2i)(3−i)'), '5', '5');
  assert.ok(builtinFunctionNames().includes('sqrt'));
  assert.ok(builtinFunctionNames().includes('ncr'));
});

test('syntax and evaluation errors carry clear positions and codes', () => {
  const cases = [
    ['', 'ComplexParseError', 1, 'ERR_PARSE'],
    ['   ', 'ComplexParseError', 1, 'ERR_PARSE'],
    ['x+1', 'ComplexEvalError', 1, 'ERR_UNKNOWN_NAME'],
    ['  foo(2)', 'ComplexEvalError', 3, 'ERR_UNKNOWN_FUNCTION'],
    ['sin()', 'ComplexEvalError', 1, 'ERR_ARITY'],
    ['sin(1,2)', 'ComplexEvalError', 1, 'ERR_ARITY'],
    ['(1+2', 'ComplexParseError', 5, 'ERR_PARSE'],
    ['1+2)', 'ComplexParseError', 4, 'ERR_PARSE'],
    ['1/0', 'ComplexEvalError', 2, 'ERR_DIVISION_BY_ZERO'],
    ['1/(2-2)', 'ComplexEvalError', 2, 'ERR_DIVISION_BY_ZERO'],
    ['1..2', 'ComplexParseError', 3, 'ERR_PARSE'],
    ['1.2.3', 'ComplexParseError', 4, 'ERR_PARSE'],
    ['2+*3', 'ComplexParseError', 3, 'ERR_PARSE'],
    ['|1+2', 'ComplexParseError', 5, 'ERR_PARSE'],
    ['2+', 'ComplexParseError', 3, 'ERR_PARSE'],
    ['tan(90)', 'ComplexEvalError', 1, 'ERR_DOMAIN'],
    ['sqrt(1,2)', 'ComplexEvalError', 1, 'ERR_ARITY'],
  ];
  for (const [source, name, position, code] of cases) {
    const result = tryEvaluate(source, { angleMode: 'deg' });
    assert.equal(result.ok, false, `${source} should fail`);
    assert.equal(result.error.name, name, `${source} error name`);
    assert.equal(result.error.position, position, `${source} position`);
    assert.equal(result.error.code, code, `${source} code`);
    assert.ok(result.error.message.length > 0);
  }
  const ok = tryEvaluate('2+3*4');
  assert.equal(ok.ok, true);
  assertExactValue(ok.value, '14');
  assert.throws(() => evaluate('1+1', { angleMode: 'turns' }), (error) => error.code === 'ERR_ANGLE_MODE');
  assert.throws(() => tokenize('1@2'), ComplexParseError);
  assert.throws(() => evaluate('2+'), ComplexParseError);
  assert.throws(() => evaluate('sin(1,2)'), ComplexEvalError);
});
