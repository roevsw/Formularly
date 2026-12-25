/**
 * Node tests for app/js/core/unicodemath.js.
 * Run from the project root with: node --test tests/js/unicodemath.test.mjs
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  parseUnicodeMath, toUnicodeMath, fromUnicodeMath, splitEquationNumber, UnicodeMathError,
} from '../../app/js/core/unicodemath.js';

test('fractions, radicals and scripts parse and serialise', () => {
  assert.equal(toUnicodeMath(parseUnicodeMath('a/(b+c)')), 'a/(b+c)');
  assert.equal(toUnicodeMath(parseUnicodeMath('x_1^2 + y_i')), 'x_1^2+y_i');
  assert.equal(toUnicodeMath(parseUnicodeMath('√(x+1) + √(3&x)')), '√(x+1)+√(3&x)');
  assert.equal(toUnicodeMath(parseUnicodeMath('∑_(k=1)^n k^2')), '∑_(k=1)^n k^2');
});

test('matrices, cases, arrays and accents', () => {
  assert.equal(toUnicodeMath(parseUnicodeMath('\\pmatrix(a&b@c&d)')), '\\pmatrix(a&b@c&d)');
  assert.equal(toUnicodeMath(parseUnicodeMath('\\bmatrix(1&0@0&1)')), '\\bmatrix(1&0@0&1)');
  assert.equal(toUnicodeMath(parseUnicodeMath('\\cases(x&y@z&w)')), '\\cases(x&y@z&w)');
  assert.equal(toUnicodeMath(parseUnicodeMath('\\eqarray(x&=2@y&=3)')), '\\eqarray(x&=2@y&=3)');
  assert.equal(toUnicodeMath(parseUnicodeMath('\\hat(x)+\\vec(v)')), '\\hat(x)+\\vec(v)');
  assert.equal(toUnicodeMath(parseUnicodeMath('\\overbar(AB)')), '\\overbar(AB)');
  assert.equal(toUnicodeMath(parseUnicodeMath('\\overbrace(a+b)^(n)')), '\\overbrace(a+b)^(n)');
});

test('text, functions, symbols and styled letters', () => {
  assert.equal(toUnicodeMath(parseUnicodeMath('"rate"="distance"/"time"')), '"rate"="distance"/"time"');
  assert.equal(toUnicodeMath(parseUnicodeMath('sin x + cos y')), 'sin x+cos y');
  assert.equal(toUnicodeMath(parseUnicodeMath('α^2+β^2=γ^2')), 'α^2+β^2=γ^2');
  assert.equal(toUnicodeMath(parseUnicodeMath('\\mathbf(v)+\\mathbb(R)')), '𝐯+ℝ');
  assert.equal(toUnicodeMath(parseUnicodeMath('x² + H₂O')), 'x^2+H_2 O');
});

test('round trip of an AST built from plain objects', () => {
  const ast = {
    version: 1, type: 'math', style: 'display', children: [
      { type: 'template', template: 'frac', slots: [
        [{ type: 'char', value: 'a', role: 'variable' }],
        [{ type: 'char', value: 'b', role: 'variable' }],
      ], props: { variant: 'bar' } },
    ],
  };
  assert.equal(toUnicodeMath(ast), 'a/b');
  const back = parseUnicodeMath('a/b');
  assert.equal(back.type, 'math');
  assert.equal(back.children[0].template, 'frac');
});

test('unknown control words are preserved and strict mode throws', () => {
  const doc = fromUnicodeMath('\\foo+x');
  assert.equal(doc.children[0].props.unknownUnicodeMath, '\\foo');
  assert.equal(toUnicodeMath(doc), '\\foo+x');
  assert.throws(() => parseUnicodeMath('\\foo+x', { strict: true }), UnicodeMathError);
});

test('equation numbers split off the trailing text', () => {
  assert.deepEqual(splitEquationNumber('E=mc^2#(30)'), ['E=mc^2', '(30)']);
  assert.deepEqual(splitEquationNumber('a+b'), ['a+b', '']);
});
