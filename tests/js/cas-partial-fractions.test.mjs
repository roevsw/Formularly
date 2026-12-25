import test from 'node:test';
import assert from 'node:assert/strict';
import {
  parse,
  simplify,
  partialFractions,
  partialFractionTerms,
  substitute,
  evaluate,
  sub,
  toText,
  toLatex,
  exprKey,
  ZERO,
  CasError,
} from '../../app/js/core/cas/index.js';

const assertZero = (expr) => {
  const s = simplify(expr);
  assert.ok(s.type === 'num' && s.value.isZero(), `expected zero, got ${toText(s)}`);
};

const assertDecomposes = (input, variable = 'x', samples = ['2', '3', '5']) => {
  const orig = parse(input);
  const pf = partialFractions(input);
  assertZero(sub(orig, pf), `${input} != ${toText(pf)}`);
  for (const sample of samples) {
    const env = { [variable]: sample };
    const lhs = evaluate(orig, env);
    const rhs = evaluate(pf, env);
    assert.equal(rhs.toString(), lhs.toString(), `${input} at ${variable}=${sample}`);
  }
  return pf;
};

test('partial fractions: distinct linear factors', () => {
  const pf = assertDecomposes('1/(x^2-1)');
  assert.equal(
    toText(pf),
    '1/2*(x - 1)^(-1) - 1/2*(x + 1)^(-1)',
  );
  assert.match(toLatex(pf), /\\frac\{1\}\{2 \\left\(x - 1\\right\)\}/);
  assert.match(toLatex(pf), /- \\frac\{1\}\{2 \\left\(x \+ 1\\right\)\}/);
  const data = partialFractionTerms('1/(x^2-1)');
  assert.equal(toText(data.variable), 'x');
  assert.equal(exprKey(data.polynomial), exprKey(ZERO));
  assert.equal(data.terms.length, 2);
  assert.equal(data.terms[0].power, 1);
  assert.equal(toText(data.terms[0].denominator), 'x - 1');
  assert.equal(toText(data.terms[0].numerator), '1/2');
  assert.equal(toText(data.terms[1].denominator), 'x + 1');
  assert.equal(toText(data.terms[1].numerator), '-1/2');
});

test('partial fractions: improper fractions include the polynomial part', () => {
  const data = partialFractionTerms('x^2/(x^2+1)');
  assert.equal(toText(data.polynomial), '1');
  assert.equal(data.terms.length, 1);
  assert.equal(toText(data.terms[0].numerator), '-1');
  assert.equal(toText(data.terms[0].denominator), 'x^2 + 1');
  assertDecomposes('x^2/(x^2+1)');
  assertDecomposes('x^5/(x^2+1)');
  assertDecomposes('(x^4+1)/(x^2-1)');
  assertDecomposes('(x^3+1)/(x^2-1)');
  assertDecomposes('(x^2-1)/(x-1)');
  assert.equal(toText(partialFractions('(x^2-1)/(x-1)')), 'x + 1');
  const exact = partialFractionTerms('(x^2-1)/(x-1)');
  assert.equal(exact.terms.length, 0);
  assert.equal(toText(exact.polynomial), 'x + 1');
});

test('partial fractions: repeated linear factors', () => {
  const data = partialFractionTerms('x/(x-1)^2');
  assert.equal(data.terms.length, 2);
  assert.deepEqual(data.terms.map((t) => t.power), [2, 1]);
  assert.equal(toText(data.terms[0].numerator), '1');
  assert.equal(toText(data.terms[1].numerator), '1');
  assertDecomposes('x/(x-1)^2');
  assertDecomposes('1/(x-1)^2');
  assertDecomposes('1/(x^2+2x+1)');
  assertDecomposes('(x+5)/(x-2)^3', 'x', ['3', '0', '-1']);
  assertDecomposes('1/(x^2*(x+1))', 'x', ['2', '3', '-2']);
});

test('partial fractions: irreducible quadratic factors', () => {
  assertDecomposes('1/(x^2+1)');
  assertDecomposes('1/(x^2+1)^2');
  assertDecomposes('1/(x*(x^2+1))');
  assertDecomposes('(3x+2)/(x^2-1)');
  assertDecomposes('1/(x^2-2)');
  assertDecomposes('1/(x^2+x+1)');
  const data = partialFractionTerms('1/(x^2+1)^2');
  assert.equal(data.terms.length, 1);
  assert.equal(data.terms[0].power, 2);
  assert.equal(toText(data.terms[0].denominator), 'x^2 + 1');
});

test('partial fractions: non-monic factors and cubic denominators', () => {
  assertDecomposes('1/((2x+1)(x-1))');
  assertDecomposes('1/(2x+1)');
  assertDecomposes('x/(4x^2-1)');
  assertDecomposes('1/(x^3-1)');
  assertDecomposes('1/(x^3+x)');
  const data = partialFractionTerms('1/((2x+1)(x-1))');
  assert.equal(data.terms.length, 2);
  assert.equal(data.terms.some((t) => toText(t.denominator) === '2*x + 1'), true);
  assert.equal(data.terms.some((t) => toText(t.denominator) === 'x - 1'), true);
});

test('partial fractions: other variables, constants and errors', () => {
  assertDecomposes('1/(y^2-1)', 'y');
  assert.equal(toText(partialFractions('1/(y^2-1)')), '1/2*(y - 1)^(-1) - 1/2*(y + 1)^(-1)');
  assert.equal(toText(partialFractions('5')), '5');
  assert.equal(partialFractionTerms('5').terms.length, 0);
  assert.throws(() => partialFractions('1/(x+y)'), (err) => err instanceof CasError && err.code === 'multivariate');
  assert.throws(() => partialFractions('x/(x^2-1)', { variable: 'y' }), (err) => err instanceof CasError && err.code === 'multivariate');
  assert.throws(() => partialFractions('sin(x)/(x^2-1)'), () => true);
});

test('partial fractions: evaluation matches at several points', () => {
  const cases = ['1/(x^2-1)', 'x/(x-1)^2', '(3x+2)/(x^2-1)', '1/(x^2+1)', '1/(x^3-1)', 'x^5/(x^2+1)'];
  for (const s of cases) {
    const pf = partialFractions(s);
    for (const x of ['2', '3', '-2', '1/2']) {
      assert.equal(evaluate(pf, { x }).toString(), evaluate(s, { x }).toString(), `${s} at x=${x}`);
    }
  }
});
