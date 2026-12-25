import test from 'node:test';
import assert from 'node:assert/strict';
import {
  parse,
  simplify,
  factor,
  expand,
  sub,
  exprKey,
  toText,
  toLatex,
  evaluate,
  ZERO,
  CasError,
} from '../../app/js/core/cas/index.js';

const assertZero = (expr, msg = '') => {
  const s = simplify(expr);
  assert.ok(s.type === 'num' && s.value.isZero(), msg || `expected zero, got ${toText(s)}`);
};

const assertFactsEqual = (input, factored) => {
  const orig = parse(input);
  const check = simplify(sub(orig, factored));
  assertZero(check, `${input} vs ${toText(factored)}`);
};

test('factor: basic polynomials and multiplicity', () => {
  assert.equal(toText(factor('x^2-5x+6')), '(x - 2)*(x - 3)');
  assert.equal(toText(factor('x^2-1')), '(x - 1)*(x + 1)');
  assert.equal(toText(factor('x^2-4x+4')), '(x - 2)^2');
  assert.equal(toText(factor('x^2+2x+1')), '(x + 1)^2');
  assert.equal(toText(factor('x^3-3x^2+3x-1')), '(x - 1)^3');
  assert.equal(toText(factor('x^4-2x^2+1')), '(x - 1)^2*(x + 1)^2');
  assert.equal(toText(factor('x^6-3x^4+3x^2-1')), '(x - 1)^3*(x + 1)^3');
  assert.equal(toText(factor('x^4+2x^3+x^2')), '(x + 1)^2*x^2');
  assert.equal(toText(factor('x^2+1')), 'x^2 + 1');
  assert.equal(toText(factor('x^4+1')), 'x^4 + 1');
  assert.equal(toText(factor('x^6+x^3+1')), 'x^6 + x^3 + 1');
  assert.equal(toText(factor('x^4+2x^2+2')), 'x^4 + 2*x^2 + 2');
});

test('factor: non-monic, rational and repeated factors', () => {
  assert.equal(toText(factor('6x^2+5x+1')), '(2*x + 1)*(3*x + 1)');
  assert.equal(toText(factor('2x^2+5x+2')), '(2*x + 1)*(x + 2)');
  assert.equal(toText(factor('2x^3-3x^2-11x+6')), '(2*x - 1)*(x - 3)*(x + 2)');
  assert.equal(toText(factor('12x^2-12')), '12*(x - 1)*(x + 1)');
  assert.equal(toText(factor('x^2-1/2')), '1/2*(2*x^2 - 1)');
  assert.equal(toText(factor('(1/2)x^2 - 1/2')), '1/2*(x - 1)*(x + 1)');
  assert.equal(toText(factor('-2x^2+2')), '-2*(x - 1)*(x + 1)');
});

test('factor: cubic and quartic irreducibles and splits', () => {
  assert.equal(toText(factor('x^3-1')), '(x - 1)*(x^2 + x + 1)');
  assert.equal(toText(factor('x^3+1')), '(x + 1)*(x^2 - x + 1)');
  assert.equal(toText(factor('x^4-4')), '(x^2 - 2)*(x^2 + 2)');
  assert.equal(toText(factor('x^4+4')), '(x^2 - 2*x + 2)*(x^2 + 2*x + 2)');
  assert.equal(toText(factor('x^4-5x^2+6')), '(x^2 - 2)*(x^2 - 3)');
  assert.equal(toText(factor('x^4+2x^2+1')), '(x^2 + 1)^2');
  assert.equal(toText(factor('x^4+3x^3+3x^2+3x+2')), '(x + 1)*(x + 2)*(x^2 + 1)');
});

test('factor: higher degrees via roots, decomposition and search', () => {
  assert.equal(toText(factor('x^6-1')), '(x - 1)*(x + 1)*(x^2 - x + 1)*(x^2 + x + 1)');
  assert.equal(toText(factor('x^6+1')), '(x^2 + 1)*(x^4 - x^2 + 1)');
  assert.equal(toText(factor('x^5-1')), '(x - 1)*(x^4 + x^3 + x^2 + x + 1)');
  assert.equal(toText(factor('x^5+x+1')), '(x^2 + x + 1)*(x^3 - x^2 + 1)');
  assert.equal(toText(factor('x^7-1')), '(x - 1)*(x^6 + x^5 + x^4 + x^3 + x^2 + x + 1)');
  assert.equal(toText(factor('x^8-1')), '(x - 1)*(x + 1)*(x^2 + 1)*(x^4 + 1)');
});

test('factor: every univariate result expands back to the input', () => {
  const inputs = [
    '6x^2+5x+1',
    '2x^2+5x+2',
    'x^3-1',
    'x^3+1',
    'x^4-4',
    'x^4+4',
    'x^4+1',
    'x^4-5x^2+6',
    'x^4+2x^2+1',
    'x^6-1',
    'x^6+1',
    'x^5+x+1',
    'x^5-1',
    'x^6+x^3+1',
    'x^7-1',
    'x^8-1',
    'x^4+2x^3+x^2',
    'x^3-3x^2+3x-1',
    '2x^3-3x^2-11x+6',
    '12x^2-12',
    'x^2-1/2',
    'x^2+1',
    'x^4+3x^3+3x^2+3x+2',
    'x^4+2x^2+2',
    'x^4-2x^2+1',
    'x^6-3x^4+3x^2-1',
  ];
  for (const input of inputs) {
    assertFactsEqual(input, factor(input));
    const expanded = expand(factor(input));
    assertFactsEqual(input, expanded);
  }
});

test('factor: multivariate identities and monomial factors', () => {
  assert.equal(toText(factor('x^2-y^2')), '(x - y)*(x + y)');
  assert.equal(toText(factor('x^2+2xy+y^2')), '(x + y)^2');
  assert.equal(toText(factor('x^2-2xy+y^2')), '(x - y)^2');
  assert.equal(toText(factor('4x^2-9y^2')), '(2*x - 3*y)*(2*x + 3*y)');
  assert.equal(toText(factor('x^2*y+x*y^2')), 'x*y*(x + y)');
  assert.equal(toText(factor('x^3+y^3')), '(x + y)*(x^2 - x*y + y^2)');
  assert.equal(toText(factor('x^3-y^3')), '(x - y)*(x^2 + x*y + y^2)');
  assert.equal(toText(factor('8x^3-27y^3')), '(2*x - 3*y)*(4*x^2 + 6*x*y + 9*y^2)');
  assert.equal(
    toText(factor('x^4-y^4')),
    '(x - y)*(x + y)*(x^2 + y^2)',
  );
  assert.equal(toText(factor('x^2+5xy+6y^2')), '(x + 2*y)*(x + 3*y)');
  assert.equal(toText(factor('2x^2+7xy+3y^2')), '(2*x + y)*(x + 3*y)');
  assert.equal(toText(factor('x^2+xy-6y^2')), '(x - 2*y)*(x + 3*y)');
  assert.equal(toText(factor('x^2-5xy+6y^2')), '(x - 2*y)*(x - 3*y)');
  assert.equal(toText(factor('xy+x+y+1')), '(x + 1)*(y + 1)');
  assert.equal(toText(factor('2xy+2x+3y+3')), '(2*x + 3)*(y + 1)');
  assert.equal(toText(factor('ax+ay+bx+by')), '(a + b)*(x + y)');
  assert.equal(toText(factor('x^2*y+x^2+xy+x')), 'x*(x + 1)*(y + 1)');
  assert.equal(toText(factor('x^2+2x+xy+2y')), '(x + 2)*(x + y)');
  for (const input of [
    'x^2-y^2',
    'x^2+2xy+y^2',
    'x^2-2xy+y^2',
    'x^3+y^3',
    'x^3-y^3',
    '8x^3-27y^3',
    '4x^2-9y^2',
    'x^4-y^4',
    'x^2*y+x*y^2',
    '12x^2*y-12y^2',
    'x^2+5xy+6y^2',
    '2x^2+7xy+3y^2',
    'x^2+xy-6y^2',
    'xy+x+y+1',
    '2xy+2x+3y+3',
    'ax+ay+bx+by',
    'x^2+2x+xy+2y',
  ]) {
    assertFactsEqual(input, factor(input));
  }
});

test('factor: expressions with function atoms', () => {
  assert.equal(toText(factor('sin(x)^2-1')), '(sin(x) - 1)*(sin(x) + 1)');
  assertFactsEqual('sin(x)^2-1', factor('sin(x)^2-1'));
  const f = factor('x^2*sin(x)^2 - x^2');
  assertFactsEqual('x^2*sin(x)^2 - x^2', f);
  assert.equal(toText(f), 'x^2*(sin(x) - 1)*(sin(x) + 1)');
});

test('factor: rational expressions cancel and keep factored form', () => {
  assert.equal(toText(factor('(x^2-1)/(x^2-2x+1)')), '(x - 1)^(-1)*(x + 1)');
  assertFactsEqual('(x^2-1)/(x^2-2x+1)', factor('(x^2-1)/(x^2-2x+1)'));
  assert.equal(toText(factor('(x^2-1)/(x-1)')), 'x + 1');
  assert.equal(toText(factor('(x^3-y^3)/(x-y)')), 'x^2 + x*y + y^2');
  assert.equal(toText(factor('(x+1)/(x+1)')), '1');
  assert.equal(toText(factor('0')), '0');
  assert.equal(toText(factor('5')), '5');
  assert.equal(toText(factor('x')), 'x');
});

test('factor: LaTeX output uses parentheses and is parseable', () => {
  assert.equal(toLatex(factor('x^2-5x+6')), '\\left(x - 2\\right) \\left(x - 3\\right)');
  assert.equal(toLatex(factor('x^4+2x^2+1')), '\\left(x^{2} + 1\\right)^{2}');
  // Evaluating the factored form at sample points agrees with the original.
  for (const x of ['-3', '-1', '0', '2', '5']) {
    assert.equal(
      evaluate(factor('x^4-5x^2+4'), { x }).toString(),
      evaluate('x^4-5x^2+4', { x }).toString(),
    );
  }
});
