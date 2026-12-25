import test from 'node:test';
import assert from 'node:assert/strict';
import {
  parse,
  parseEquation,
  tokenize,
  exprKey,
  simplify,
  toText,
  ParseError,
  evaluate,
} from '../../app/js/core/cas/index.js';

const same = (a, b, msg = '') => {
  const ea = typeof a === 'string' ? parse(a) : a;
  const eb = typeof b === 'string' ? parse(b) : b;
  assert.equal(exprKey(ea), exprKey(eb), msg || `${a} vs ${b}`);
};

test('precedence, associativity and unary signs', () => {
  same('2+3*4', '14');
  same('2+3×4', '14');
  same('2 + 3 · 4', '14');
  same('2−3−4', '-5');
  same('2^3^2', '512');
  same('2^-3', '1/8');
  same('-2^2', '-4');
  same('(-2)^2', '4');
  same('2*3/4', '3/2');
  same('12/3/2', '2');
  same('3/2x', '(3/2)*x');
  same('1/2x', 'x/2');
  same('x/2/3', 'x/6');
  same('--x', 'x');
  same('+x', 'x');
  same('10%', '1/10');
  same('50%', '1/2');
  same('3!', 'factorial(3)');
  same('-3!', '-factorial(3)');
  same('(3+1)!', 'factorial(3+1)');
  assert.equal(evaluate('3!').toString(), '6');
  assert.equal(evaluate('-3!').toString(), '-6');
  assert.equal(evaluate('(3+1)!').toString(), '24');
});

test('implicit multiplication, brackets, absolute value and subscripts', () => {
  same('2x', '2*x');
  same('2(x+1)', '2*(x+1)');
  same('(x+1)(x-1)', '(x+1)*(x-1)');
  same('2x^2', '2*(x^2)');
  same('x sin(x)', 'x*sin(x)');
  same('2|x-1|', '2*abs(x-1)');
  same('|x-1|', 'abs(x-1)');
  same('x_1 + y_{2}', 'x_1 + y_2');
  same('ab', 'a*b');
  same('xy(x+1)', 'x*y*(x+1)');
  same('[x+1]', 'x+1');
  same('{x+1}', 'x+1');
  same('0.1+0.2', '3/10');
  same('1.5e-3', '3/2000');
  same('2e', '2*e');
});

test('unicode input and Greek letters', () => {
  same('x² + 2x + 1', 'x^2 + 2*x + 1');
  same('x³', 'x^3');
  same('10⁻³', '1/1000');
  same('√4', '2');
  same('√(x+1)', 'sqrt(x+1)');
  same('∛8', '2');
  same('π/2', 'pi/2');
  same('θ + α', 'theta + alpha');
  same('2×3÷4−1', '1/2');
  same('φ', 'phi');
});

test('LaTeX input: fractions, roots, functions, logs and operator names', () => {
  same('\\frac{1}{2}x', 'x/2');
  same('\\dfrac{x+1}{x-1}', '(x+1)/(x-1)');
  same('\\sqrt{2}', 'sqrt(2)');
  same('\\sqrt[3]{8}', '2');
  same('\\left(x+1\\right)^2', '(x+1)^2');
  same('\\sin(x)', 'sin(x)');
  same('\\sin x', 'sin(x)');
  same('\\sin 2x', 'sin(2x)');
  same('\\sin x^2', 'sin(x^2)');
  same('\\sin^2 x + \\cos^2 x', 'sin(x)^2 + cos(x)^2');
  same('\\sin x \\cos x', 'sin(x)*cos(x)');
  same('\\ln(e^2)', 'ln(e^2)');
  same('\\log_{10}(100)', 'log(100, 10)');
  same('\\log_2 8', 'log(8, 2)');
  same('\\exp(2x)', 'exp(2*x)');
  same('\\pi + \\theta', 'pi + theta');
  same('\\left|x - 1\\right|', 'abs(x-1)');
  same('\\operatorname{floor}(3/2)', 'floor(3/2)');
  same('\\binom{10}{3}', 'nCr(10, 3)');
  same('2 \\cdot 3 \\times 4', '24');
  same('\\frac{1}{2} + \\frac{1}{6}', '2/3');
  assert.equal(simplify('\\sin^2 x + \\cos^2 x').value.toString(), '1');
  assert.equal(simplify('\\sqrt[3]{8}').value.toString(), '2');
  assert.equal(simplify('\\log_{10}(100)').value.toString(), '2');
  assert.equal(simplify('\\binom{10}{3}').value.toString(), '120');
});

test('function calls, arity and user-configured function names', () => {
  same('sin(x)', 'sin(x)');
  same('nCr(10,3)', 'nCr(10, 3)');
  assert.equal(evaluate('nCr(10,3)').toString(), '120');
  assert.equal(evaluate('nPr(5,2)').toString(), '20');
  const fx = parse('f(x) + 1', { functionNames: ['f'] });
  assert.equal(toText(fx), 'f(x) + 1');
  assert.match(exprKey(fx), /Ff\(Sx\)/);
  // Without functionNames a single letter followed by '(' is multiplication.
  same('g(x+1)', 'g*(x+1)');
  assert.throws(() => parse('sin()'), /needs an argument|takes one argument/);
  assert.throws(() => parse('sin(1, 2)'), /takes one argument/);
});

test('parse errors carry a position and a readable message', () => {
  const cases = [
    ['', 0],
    ['   ', 0],
    ['2+', 2],
    ['(x+1', 4],
    [')', 0],
    ['x^', 2],
    ['2 @ 3', 2],
    ['\\unknowncmd{x}', 0],
    ['\\frac{1}', 8],
    ['x + * 2', 4],
  ];
  for (const [input, pos] of cases) {
    assert.throws(
      () => parse(input),
      (err) => {
        assert.ok(err instanceof ParseError, `${JSON.stringify(input)} should throw ParseError`);
        assert.equal(err.code, 'parse_error');
        assert.equal(err.position, pos, `${JSON.stringify(input)} position`);
        assert.match(err.message, /position/);
        return true;
      },
    );
  }
});

test('equations split at the top-level equals sign', () => {
  const eq = parseEquation('x^2 - 5x + 6 = 0');
  assert.equal(toText(eq.lhs), 'x^2 - 5*x + 6');
  assert.equal(toText(eq.rhs), '0');
  assert.throws(() => parseEquation('x = 1 = 2'), /Multiple = signs/);
  assert.throws(() => parseEquation('x + 1'), /Expected '='/);
  assert.throws(() => parseEquation('= 2'), /Both sides/);
  assert.throws(() => parseEquation('x ='), /Both sides/);
  const tokens = tokenize('2x + 1');
  assert.equal(tokens[tokens.length - 1].type, 'eof');
});
