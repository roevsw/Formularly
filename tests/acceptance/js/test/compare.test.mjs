import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  matchResult, matchExpectation, matchError, matchSteps, resultText,
  approxComplexOf, MATCHER_KEYS, ERROR_CODES,
} from '../index.js';

const ok = (actual, matcher, options) => assert.equal(matchResult(actual, matcher, options).pass, true, JSON.stringify(matcher));
const bad = (actual, matcher, options) => assert.equal(matchResult(actual, matcher, options).pass, false, JSON.stringify(matcher));

test('exact and decimal matchers compare rationals, not strings', () => {
  const half = { kind: 'number', exact: '1/2', decimal: '0.5', value: '1/2' };
  ok(half, { exact: '1/2' });
  ok(half, { exact: '2/4' });
  ok(half, { exact: '0.5' });
  ok(half, { decimal: '0.50' });
  ok(half, { value: '1/2' });
  bad(half, { exact: '1/3' });
  bad(half, { decimal: '0.51' });
  ok({ kind: 'number', value: '0.30000000000000004' }, { approx: 0.3, tolerance: 1e-6 });
  bad({ kind: 'number', value: '0.30000000000000004' }, { decimal: '0.3' });
  ok({ kind: 'number', value: '−1/2' }, { value: '-1/2' });
});

test('approximation matchers honour tolerance and complex parts', () => {
  ok({ kind: 'number', value: '3.14159265' }, { approx: Math.PI, tolerance: 1e-7 });
  bad({ kind: 'number', value: '3.14159265' }, { approx: Math.PI, tolerance: 1e-12 });
  ok({ kind: 'number', exact: '1/3' }, { approx: 1 / 3, tolerance: 1e-12 });
  ok({ kind: 'number', value: 'sqrt(2)' }, { approx: Math.SQRT2, tolerance: 1e-12 });
  ok({ kind: 'complex', re: '5', im: '5' }, { approxComplex: { re: 5, im: 5 } });
  ok({ kind: 'complex', value: '5-5i' }, { approxComplex: { re: 5, im: -5 } });
  bad({ kind: 'complex', re: '5', im: '5' }, { approxComplex: { re: 5, im: -5 } });
  bad({ kind: 'number', value: 'NaN' }, { approx: 0 });
  assert.equal(approxComplexOf({ kind: 'complex', re: '-1/2', im: '3/4' }).re, -0.5);
  assert.equal(approxComplexOf({ kind: 'complex', re: '-1/2', im: '3/4' }).im, 0.75);
});

test('matrix matcher checks exact entries or a tolerance', () => {
  const inv = { kind: 'matrix', value: [['-2', '1'], ['3/2', '-1/2']] };
  ok(inv, { matrix: [['-2', '1'], ['3/2', '-1/2']] });
  ok(inv, { matrix: [[-2, 1], [1.5, -0.5]], tolerance: 1e-12 });
  bad(inv, { matrix: [['-2', '1'], ['3/2', '1/2']] });
  bad(inv, { matrix: [[-2, 1]] });
  bad({ kind: 'number', value: '1' }, { matrix: [[1]] });
  ok({ kind: 'matrix', value: [['0.9999999999', '0'], ['0', '1']] }, { matrix: [['1', '0'], ['0', '1']], tolerance: 1e-9 });
  bad({ kind: 'matrix', value: [['0.9999999999', '0'], ['0', '1']] }, { matrix: [['1', '0'], ['0', '1']] });
});

test('solution matchers normalise maps, lists and wrappers', () => {
  const roots = { kind: 'solutions', solutions: [{ x: '3' }, { x: '2' }] };
  ok(roots, { solutions: { x: ['2', '3'] } });
  ok(roots, { solutions: [{ x: '2' }, { x: '3' }] });
  ok({ x: ['2', '3'] }, { solutions: { x: ['2', '3'] } });
  ok({ kind: 'solutions', solutions: { x: ['2', '3'] } }, { solutions: { x: ['2', '3'] } });
  bad(roots, { solutions: { x: ['2', '4'] } });
  bad(roots, { solutions: { x: ['2'] } });
  bad(roots, { solutions: { y: ['2', '3'] } });
  ok({ solutions: [{ x: '2', y: '1' }] }, { solutions: [{ x: '2', y: '1' }] });
  ok({ solutions: [{ x: '2', y: '1' }] }, { solutions: { x: ['2'], y: ['1'] } });
  ok({ solutions: ['x = 2', 'x = 3'] }, { solutions: { x: ['2', '3'] } });
  ok({ solutions: [{ x: '-1/2+3/2i' }, { x: '-1/2-3/2i' }] }, { solutions: { x: ['-1/2+3/2i', '-1/2-3/2i'] } });
  ok({ solutions: [{ x: 'i' }, { x: '-i' }] }, { solutions: { x: ['-i', 'i'] } });
});

test('solutionsApprox matches within tolerance regardless of order', () => {
  const actual = { solutions: { x: ['1.41421356237', '-1.41421356237'] } };
  ok(actual, { solutionsApprox: { x: [Math.SQRT2, -Math.SQRT2] }, tolerance: 1e-9 });
  bad(actual, { solutionsApprox: { x: [Math.SQRT2, 1] }, tolerance: 1e-9 });
  bad(actual, { solutionsApprox: { x: [Math.SQRT2] }, tolerance: 1e-9 });
  ok({ solutions: [{ x: '3.0000001', y: '4.0000001' }, { x: '4', y: '3' }] },
    { solutionsApprox: [{ x: 3, y: 4 }, { x: 4, y: 3 }], tolerance: 1e-5 });
  ok({ solutions: [{ x: '-0.5+0.866025403784i' }] }, { solutionsApprox: { x: [{ re: -0.5, im: 0.866025403784 }] }, tolerance: 1e-9 });
});

test('expression matchers compare by sampling and up to a constant', () => {
  ok({ kind: 'expression', value: 'x*cos(x)+sin(x)' }, { expression: 'sin(x)+x*cos(x)' });
  ok({ kind: 'expression', value: '3x^2' }, { expression: '3*x^2' });
  ok({ kind: 'expression', value: 'x^2/2 + x^2/2' }, { expression: 'x^2' });
  bad({ kind: 'expression', value: 'x^3' }, { expression: 'x^2' });
  ok({ kind: 'expression', value: 'x^3/3 + C' }, { expressionUpToConstant: 'x^3/3' });
  bad({ kind: 'expression', value: 'x^3/3 + x' }, { expressionUpToConstant: 'x^3/3' });
  bad({ kind: 'expression', value: '' }, { expression: 'x' });
  bad({ kind: 'expression', value: 'undefined' }, { expression: 'x' });
  bad({ kind: 'number', value: '5' }, { expression: 'x' });
});

test('set, list, fields, anyOf, allOf, not, equals and empty', () => {
  ok({ kind: 'list', value: ['1', '2', '3'] }, { set: ['3', '1', '2'] });
  ok({ kind: 'list', value: ['1', '2', '3'] }, { list: ['1', '2', '3'] });
  bad({ kind: 'list', value: ['1', '2', '3'] }, { list: ['3', '2', '1'] });
  bad({ kind: 'list', value: ['1', '2'] }, { set: ['1', '2', '3'] });
  bad({ kind: 'list', value: ['1', '1', '2'] }, { set: ['1', '2', '3'] });
  ok({ kind: 'list', value: [5, 'f(x)=x^2+1', 26] }, { list: [{ exact: '5' }, { regex: 'f\\(x\\)=x\\^2\\+1' }, { exact: '26' }] });
  ok({ kind: 'list', value: [{ kind: 'number', exact: '5' }, { kind: 'complex', exact: '2i' }, { kind: 'number', value: '7' }] }, { list: ['5', '2i', '7'] });
  ok({ kind: 'regression', slope: '2', intercept: '1', r: '1' }, { fields: { slope: { exact: '2' }, intercept: { exact: '1' } } });
  bad({ kind: 'regression', slope: '2' }, { fields: { intercept: { exact: '1' } } });
  ok({ kind: 'number', value: '12' }, { anyOf: [{ exact: '11' }, { exact: '12' }] });
  bad({ kind: 'number', value: '12' }, { anyOf: [{ exact: '11' }, { exact: '13' }] });
  ok({ kind: 'number', value: '12' }, { allOf: [{ exact: '12' }, { approx: 12 }] });
  ok({ kind: 'number', value: '12' }, { not: { exact: '13' } });
  bad({ kind: 'number', value: '12' }, { not: { exact: '12' } });
  ok({ kind: 'boolean', value: true }, { equals: { kind: 'boolean', value: true } });
  ok({ kind: 'list', value: [] }, { empty: true, list: [] });
  bad({ kind: 'list', value: [1] }, { empty: true });
  bad({ kind: 'number', value: '1' }, { empty: true });
});

test('formatting matchers inspect scientific, engineering and significant digits', () => {
  ok({ kind: 'number', value: '1.235e4' }, { scientific: true, sigFigs: 4, approx: 12350, tolerance: 1e-12 });
  bad({ kind: 'number', value: '12.35e3' }, { scientific: true });
  ok({ kind: 'number', value: '12.35e3' }, { engineering: true, sigFigs: 4, approx: 12350, tolerance: 1e-12 });
  bad({ kind: 'number', value: '1.235e4' }, { engineering: true });
  ok({ kind: 'number', value: '0.333333' }, { sigFigs: 6, approx: 0.333333, tolerance: 1e-12, scientific: false, engineering: false });
  bad({ kind: 'number', value: '0.333333' }, { sigFigs: 5 });
  ok({ kind: 'number', exact: '3628800' }, { intDigits: 7, intPrefix: '362', intSuffix: '800' });
  bad({ kind: 'number', exact: '3628800' }, { intDigits: 8 });
  ok({ kind: 'number', value: '3.25' }, { prefix: '3.2', suffix: '25', minLength: 4 });
  bad({ kind: 'number', value: '3.25' }, { minLength: 10 });
  ok({ kind: 'number', value: '1/2' }, { regex: '^1/2$' });
  bad({ kind: 'number', exact: '1/2', value: '0.5' }, { regex: '^1/2$' });
});

test('primitive matchers and text fallbacks work', () => {
  assert.equal(matchResult({ kind: 'number', value: '14' }, 14).pass, true);
  assert.equal(matchResult({ kind: 'number', value: '15' }, 14).pass, false);
  assert.equal(matchResult({ kind: 'boolean', value: true }, true).pass, true);
  assert.equal(matchResult({ kind: 'text', value: 'hello' }, 'hello').pass, true);
  assert.equal(matchResult({ kind: 'number', value: '6' }, '6').pass, true);
  assert.equal(resultText({ kind: 'complex', re: '3', im: '-4' }, 'value'), '3-4i');
  assert.equal(resultText({ kind: 'number', exact: '1/2' }, 'exact'), '1/2');
  assert.equal(resultText({ kind: 'number', exact: '1/2' }, 'decimal'), '1/2');
  assert.equal(resultText(7, 'value'), '7');
});

test('unknown or empty matchers fail cleanly', () => {
  assert.equal(matchResult({ kind: 'number', value: '1' }, { bogus: 1 }).pass, false);
  assert.equal(matchResult({ kind: 'number', value: '1' }, {}).pass, false);
  assert.equal(matchResult({ kind: 'number', value: '1' }, { tolerance: 1e-9 }).pass, false);
  assert.ok(MATCHER_KEYS.has('solutionsApprox'));
  assert.ok(ERROR_CODES.includes('no_solution'));
});

test('step matcher enforces presence, count, readable text and LaTeX hygiene', () => {
  assert.equal(matchSteps({}, {}).pass, false);
  assert.equal(matchSteps({}, { required: false }).pass, true);
  assert.equal(matchSteps({ steps: ['isolate x'] }, { minCount: 1 }).pass, true);
  assert.equal(matchSteps({ steps: ['one'] }, { minCount: 2 }).pass, false);
  assert.equal(matchSteps({ result: { steps: [{ title: 'Subtract 5', text: 'x = 2' }] } }, { minCount: 1, contains: ['x = 2'] }).pass, true);
  assert.equal(matchSteps({ steps: ['\\frac{1}{2} + x = 1'] }, { minCount: 1 }).pass, true);
  assert.equal(matchSteps({ steps: ['\\frac{1}{2} + x = 1'] }, { minCount: 1, noRawLatex: true }).pass, false);
  assert.equal(matchSteps({ steps: [{ text: 'x = 1/2', latex: '\\frac{1}{2}' }] }, { minCount: 1, noRawLatex: true }).pass, true);
  assert.equal(matchSteps({ steps: 'not an array' }, {}).pass, false);
  assert.equal(matchSteps({ steps: [''] }, { minCount: 1 }).pass, false);
});

test('error matcher checks code, position and message text', () => {
  const err = { ok: false, error: { code: 'syntax_error', message: "Unexpected '*'", position: 2 } };
  assert.equal(matchError(err, { code: 'syntax_error' }).pass, true);
  assert.equal(matchError(err, { code: ['syntax_error', 'domain_error'], position: 2 }).pass, true);
  assert.equal(matchError(err, { code: 'domain_error' }).pass, false);
  assert.equal(matchError(err, { position: 3 }).pass, false);
  assert.equal(matchError(err, { messageIncludes: ['Unexpected', '*'] }).pass, true);
  assert.equal(matchError(err, { messagePattern: '^Unexpected' }).pass, true);
  assert.equal(matchError(err, { messageIncludes: ['wrong'] }).pass, false);
  assert.equal(matchError({ ok: true, result: { value: '1' } }, {}).pass, false);
  assert.equal(matchError({ ok: false, error: { code: 'syntax_error', message: '' } }, {}).pass, false);
  assert.equal(matchError({ ok: false, error: { code: 'syntax_error', message: '' } }, { allowEmptyMessage: true }).pass, true);
});

test('expectation matcher combines result, steps and text checks', () => {
  const response = { ok: true, result: { kind: 'number', exact: '1/2', decimal: '0.5', value: '1/2' }, steps: ['step one', 'step two'] };
  assert.equal(matchExpectation(response, { result: { exact: '1/2' }, steps: { minCount: 2 }, contains: ['step two'], notContains: ['0.30000000000000004'] }).pass, true);
  assert.equal(matchExpectation(response, { contains: ['missing'] }).pass, false);
  assert.equal(matchExpectation(response, { notContains: ['step one'] }).pass, false);
  assert.equal(matchExpectation(response, { result: { exact: '1/3' } }).pass, false);
});
