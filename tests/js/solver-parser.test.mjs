import test from 'node:test';
import assert from 'node:assert/strict';
import { tokenize, parseExpression, parseEquation, parseProblem, ParseError, cleanInput, extractVariableHint, splitSystemEquations, findTopLevelRelations } from '../../app/js/core/solver/parser.js';
import * as A from '../../app/js/core/solver/ast.js';
import * as R from '../../app/js/core/solver/rational.js';

function exact(src, env = {}) {
  const v = A.evaluateExact(parseExpression(src), env);
  return v === null ? null : R.toString(v);
}

function real(src, env = {}) {
  return A.evaluateReal(parseExpression(src), env);
}

test('tokenizer records spans and skips whitespace', () => {
  const tokens = tokenize('12 + 3x');
  assert.deepEqual(tokens.map((t) => [t.type, t.value, t.pos]), [
    ['num', '12', 0],
    ['op', '+', 3],
    ['num', '3', 5],
    ['ident', 'x', 6],
    ['eof', '', 7],
  ]);
});

test('operator precedence and associativity', () => {
  assert.equal(exact('2+3*4'), '14');
  assert.equal(exact('2+3×4'), '14');
  assert.equal(exact('(2+3)*4'), '20');
  assert.equal(exact('2^3^2'), '512');
  assert.equal(exact('2**3'), '8');
  assert.equal(exact('2^-3'), '1/8');
  assert.equal(exact('-x^2', { x: 3 }), '-9');
  assert.equal(exact('(-x)^2', { x: 3 }), '9');
  assert.equal(exact('3!^2'), '36');
  assert.equal(exact('2^3!'), '64');
  assert.equal(exact('10!'), '3628800');
  assert.equal(exact('50%'), '1/2');
  assert.equal(exact('200*10%'), '20');
  assert.equal(exact('2|x|', { x: -3 }), '6');
  assert.equal(exact('1e-3'), '1/1000');
  assert.equal(exact('.5'), '1/2');
  assert.equal(exact('0.1+0.2'), '3/10');
  assert.equal(exact('1/3 + 1/6'), '1/2');
  assert.equal(exact('nCr(10,3)'), '120');
  assert.equal(exact('nPr(5,2)'), '20');
});

test('implicit multiplication', () => {
  assert.equal(exact('2x', { x: 3 }), '6');
  assert.equal(exact('2(x+1)', { x: 3 }), '8');
  assert.equal(exact('(x+1)(x-1)', { x: 3 }), '8');
  assert.equal(exact('x(x+1)', { x: 3 }), '12');
  assert.equal(exact('2\\sqrt{4}'), '4');
  assert.ok(Math.abs(real('2 sin(x)', { x: 0 })) < 1e-15);
  assert.ok(Math.abs(real('sin(30°)') - 0.5) < 1e-12);
});

test('unicode operators, roots, superscripts and subscripts', () => {
  assert.equal(exact('6÷2'), '3');
  assert.equal(exact('5−2'), '3');
  assert.equal(exact('3·4'), '12');
  assert.equal(exact('√16'), '4');
  assert.equal(exact('∛27'), '3');
  assert.equal(exact('∜16'), '2');
  assert.equal(exact('x²−5x+6', { x: 2 }), '0');
  assert.equal(exact('x⁻¹', { x: 4 }), '1/4');
  assert.equal(exact('x_1^2', { x_1: 2 }), '4');
  assert.equal(exact('x₁²', { x_1: 3 }), '9');
  assert.equal(exact('2π', {}), null); // pi is irrational, not rational
  assert.ok(Math.abs(real('2π') - 2 * Math.PI) < 1e-15);
});

test('LaTeX input subset', () => {
  assert.equal(exact('\\frac{1}{2} + \\frac{1}{3}'), '5/6');
  assert.equal(exact('\\dfrac{3}{4}'), '3/4');
  assert.equal(exact('\\sqrt{16}'), '4');
  assert.equal(exact('\\sqrt[3]{27}'), '3');
  assert.equal(exact('2^{3}'), '8');
  assert.equal(exact('\\left(x+1\\right)\\left(x-1\\right)', { x: 3 }), '8');
  assert.equal(exact('3 \\cdot 4'), '12');
  assert.equal(exact('3 \\times 4'), '12');
  assert.equal(exact('8 \\div 2'), '4');
  assert.equal(exact('\\operatorname{nCr}(10,3)'), '120');
  assert.equal(exact('2\\sqrt{4}'), '4');
  const s = parseExpression('\\sin^{2} x + \\cos^2 x');
  assert.equal(A.functionsUsed(s).sort().join(','), 'cos,sin');
  assert.ok(Math.abs(A.evaluateReal(s, { x: 0.7 }) - 1) < 1e-12);
  // In LaTeX mode adjacent letters are separate factors.
  const prod = parseExpression('xy', { latex: true });
  assert.deepEqual(A.freeVariables(prod), ['x', 'y']);
});

test('number bases and constants', () => {
  assert.equal(exact('0xFF'), '255');
  assert.equal(exact('0b101'), '5');
  assert.equal(exact('0o17'), '15');
  assert.ok(Math.abs(real('\\pi') - Math.PI) < 1e-15);
  assert.ok(Math.abs(real('e') - Math.E) < 1e-15);
  const z = A.evaluateComplex(parseExpression('(1+2i)(3-i)'), {});
  assert.deepEqual(z, { re: 5, im: 5 });
  const root = A.evaluateComplex(parseExpression('sqrt(-4)'), {});
  assert.equal(root.re, 0);
  assert.equal(root.im, 2);
});

test('equations and systems', () => {
  const eq = parseEquation('x^2-5x+6=0');
  assert.equal(eq.type, 'equation');
  assert.deepEqual(A.freeVariables(eq.lhs), ['x']);
  assert.equal(A.nodeKey(eq.rhs), '0');

  const p1 = parseProblem('2x+y=5, x-y=1');
  assert.equal(p1.kind, 'system');
  assert.equal(p1.equations.length, 2);
  const p2 = parseProblem('2x+y=5; x-y=1');
  assert.equal(p2.equations.length, 2);
  const p3 = parseProblem('2x+y=5\nx-y=1');
  assert.equal(p3.equations.length, 2);
  const p4 = parseProblem('\\begin{cases} 2x+y=5 \\\\ x-y=1 \\end{cases}');
  assert.equal(p4.kind, 'system');
  assert.equal(p4.equations.length, 2);
  const p5 = parseProblem('\\begin{cases} x+y=3 & x-y=1 \\\\ 2x=y \\end{cases}');
  assert.equal(p5.equations.length, 3);

  // Commas inside function calls do not split.
  const p6 = parseProblem('y = max(x, 2)');
  assert.equal(p6.kind, 'equation');

  const p7 = parseProblem('x^2-5x+6');
  assert.equal(p7.kind, 'expression');
  assert.equal(p7.variable, null);
});

test('prefix and variable hint handling', () => {
  assert.equal(cleanInput('$x^2=1$'), 'x^2=1');
  assert.equal(cleanInput('$$x^2=1$$'), 'x^2=1');
  assert.equal(cleanInput('\\(x=2\\)'), 'x=2');
  assert.equal(cleanInput('solve x^2-5x+6=0'), 'x^2-5x+6=0');
  const hint = extractVariableHint('x^2-5x+6=0 for x');
  assert.equal(hint.text, 'x^2-5x+6=0');
  assert.equal(hint.variable, 'x');
  const parsed = parseProblem('solve x^2-5x+6=0 for x');
  assert.equal(parsed.kind, 'equation');
  assert.equal(parsed.variable, 'x');
  assert.deepEqual(splitSystemEquations('a=1, b=f(2,3); c=4'), ['a=1', 'b=f(2,3)', 'c=4']);
  assert.equal(findTopLevelRelations('x^{2}=1').length, 1);
  assert.equal(findTopLevelRelations('x=1, y=2').length, 2);
  assert.throws(() => parseEquation('x^2-1', { requireEquals: true }), ParseError);
  assert.equal(parseEquation('x^2-1').rhs.type, 'num');
});

test('errors carry position, line, column and snippet', () => {
  const cases = [
    ['', /Empty input/],
    ['2+*3', /Unexpected token/],
    ['(x+1', /Expected '\)' to close/],
    ['x^2=1=2', /Chained equalities/],
    ['x<3', /Inequality '<' is not supported/],
    ['x != 1', /Inequality '!=' is not supported/],
    ['x @ 2', /Unexpected character '@'/],
    ['\\oops x', /Unknown LaTeX command/],
    ['sin', /missing its argument/],
    ['||', /Empty absolute value bars/],
    ['()', /Empty parentheses/],
    ['x^{2', /Expected '\}' to close/],
    ['\\frac{1}', /Unexpected end of expression/],
  ];
  for (const [src, re] of cases) {
    assert.throws(() => parseProblem(src), (err) => {
      assert.ok(err instanceof ParseError, `expected ParseError for ${src}`);
      assert.match(err.message, re);
      assert.equal(typeof err.position, 'number');
      assert.ok(err.position >= 0 && err.position <= src.length + 1);
      assert.ok(err.line >= 1);
      assert.ok(err.column >= 1);
      assert.ok(err.snippet.includes('^'));
      const json = err.toJSON();
      assert.equal(json.message, err.message);
      return true;
    });
  }
  try {
    parseProblem('2+*3');
  } catch (err) {
    assert.equal(err.position, 2);
    assert.equal(err.line, 1);
    assert.equal(err.column, 3);
    assert.equal(err.snippet, '2+*3\n  ^');
  }
  // Line numbers in multi-line input.
  try {
    parseExpression('2 +\n* 3');
  } catch (err) {
    assert.equal(err.line, 2);
    assert.equal(err.column, 1);
  }
});

test('real evaluation of rational powers and infix modulo', () => {
  // Odd roots of negative numbers are real; even numerators keep the sign positive.
  assert.ok(Math.abs(real('x^(1/3)', { x: -8 }) + 2) < 1e-12);
  assert.ok(Math.abs(real('x^(2/3)', { x: -8 }) - 4) < 1e-12);
  assert.ok(Number.isNaN(real('x^(1/2)', { x: -4 })));
  assert.equal(exact('7 mod 3'), '1');
  assert.equal(exact('mod(7,3)'), '1');
  assert.equal(exact('2x mod 5', { x: 4 }), '3');
});

test('LaTeX inequality commands produce clear errors', () => {
  for (const src of ['x \\le 2', 'x \\geq 1', 'x \\neq 3']) {
    assert.throws(() => parseProblem(src), (err) => {
      assert.ok(err instanceof ParseError);
      assert.match(err.message, /Inequality/);
      return true;
    });
  }
});
