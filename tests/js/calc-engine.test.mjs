import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  evaluate, evaluateAst, parseInput, formatValue, expressionToLatex, expressionToText,
  CONSTANTS, FUNCTION_NAMES, ERROR_CODES, VERSION, describeConstants,
} from '../../app/js/core/calc-engine.js';
import { parseLatex } from '../../app/js/core/latex.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const fixture = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests/fixtures/calc-cases.json'), 'utf8'));

test('module surface', () => {
  assert.equal(VERSION, '0.4.1.0');
  assert.equal(typeof evaluate, 'function');
  assert.equal(typeof evaluateAst, 'function');
  assert.equal(typeof parseInput, 'function');
  assert.equal(typeof formatValue, 'function');
  assert.equal(typeof expressionToLatex, 'function');
  assert.equal(typeof expressionToText, 'function');
  assert.ok(CONSTANTS.pi);
  assert.ok(CONSTANTS.c_light);
  assert.ok(FUNCTION_NAMES.includes('sin'));
  assert.ok(FUNCTION_NAMES.includes('integrate'));
  assert.equal(ERROR_CODES.DIVISION_BY_ZERO, 'division_by_zero');
  const constants = describeConstants();
  assert.ok(constants.some(c => c.name === 'N_A' && c.unit === '1/mol'));
  assert.ok(constants.some(c => c.name === 'R_gas'));
});

test('acceptance checks (mathematics)', () => {
  for (const item of fixture.acceptance) {
    const r = evaluate(item.input, item.options || {});
    assert.equal(r.ok, true, `${item.name}: ${item.input} -> ${JSON.stringify(r.error)}`);
    const e = item.expect;
    if ('kind' in e) assert.equal(r.kind, e.kind, `${item.name} kind`);
    if ('exact' in e) assert.equal(r.exact, e.exact, `${item.name} exact`);
    if ('decimal' in e) assert.equal(r.decimal, e.decimal, `${item.name} decimal`);
    if ('latex' in e) assert.equal(r.latex, e.latex, `${item.name} latex`);
    if ('steps_min' in e) assert.ok(r.steps.length >= e.steps_min, `${item.name} steps: ${r.steps.length}`);
    for (const frag of e.steps_contains || []) {
      assert.ok(r.steps.some(s => (s.latex || '').includes(frag)), `${item.name} missing step ${frag}`);
    }
  }
});

test('error contract', () => {
  for (const item of fixture.errors) {
    const r = evaluate(item.input, item.options || {});
    assert.equal(r.ok, false, `${item.input} should fail`);
    assert.equal(r.error.code, item.code, `${item.input}: ${JSON.stringify(r.error)}`);
    assert.equal(typeof r.error.message, 'string');
    assert.ok(r.error.message.length > 0);
  }
});

test('editor AST input and LaTeX input agree', () => {
  for (const item of fixture.asts) {
    const doc = parseLatex(item.label).doc;
    const fromAst = evaluateAst(doc, item.options || {});
    assert.equal(fromAst.ok, true, `${item.label}: ${JSON.stringify(fromAst.error)}`);
    const fromFixtureDoc = evaluateAst(item.doc, item.options || {});
    assert.equal(fromFixtureDoc.ok, true, `${item.label} fixture doc`);
    assert.equal(fromFixtureDoc.exact, fromAst.exact, `${item.label} fixture vs parsed`);
  }
  // Fraction, roots, scripts, integral and matrix structures survive the AST path.
  assert.equal(evaluateAst(parseLatex('\\frac{1}{3}+\\frac{1}{6}').doc).exact, '1/2');
  assert.equal(evaluateAst(parseLatex('\\sqrt{-4}').doc, { complex: true }).exact, '2i');
  assert.equal(evaluateAst(parseLatex('\\int_0^1 x^2\\,dx').doc).exact, '1/3');
  assert.equal(evaluateAst(parseLatex('\\frac{d}{dx}(x\\sin x)').doc).exact, 'sin(x) + x*cos(x)');
  assert.equal(evaluateAst(parseLatex('\\begin{pmatrix}12&34\\\\56&78\\end{pmatrix}').doc).exact, '[[12, 34], [56, 78]]');
});

test('result LaTeX re-parses with the editor parser', () => {
  for (const item of fixture.acceptance) {
    const r = evaluate(item.input, item.options || {});
    if (!r.ok) continue;
    const parsed = parseLatex(r.latex);
    assert.ok(parsed && parsed.doc && parsed.doc.type === 'math', `${item.name} latex`);
    assert.equal(parsed.warnings.length, 0, `${item.name} warnings: ${parsed.warnings.join('; ')}`);
  }
});

test('state persistence between evaluations', () => {
  for (const item of fixture.state) {
    const first = evaluate(item.assign, {});
    assert.equal(first.ok, true, `${item.assign}: ${JSON.stringify(first.error)}`);
    assert.ok(first.variables || first.functions, 'context serialized');
    const options = {};
    if (first.variables) options.variables = first.variables;
    if (first.functions) options.functions = first.functions;
    const next = evaluate(item.next, options);
    assert.equal(next.ok, true, `${item.next}: ${JSON.stringify(next.error)}`);
    assert.equal(next.exact, item.expect.exact);
    assert.equal(next.decimal, item.expect.decimal);
  }
  // Assignment statements are reflected in the report.
  const a = evaluate('a = 5');
  assert.equal(a.kind, 'assignment');
  assert.equal(a.exact, 'a = 5');
  assert.deepEqual(a.variables, { a: '5' });
});

test('precision and number formats', () => {
  assert.equal(evaluate('0.1+0.2').decimal, '0.3');
  assert.equal(evaluate('1/3', { precision: 5 }).decimal, '0.33333');
  assert.equal(evaluate('1/3', { precision: 5, numberFormat: 'scientific' }).decimal, '3.3333e-1');
  assert.equal(evaluate('12345', { precision: 4, numberFormat: 'scientific' }).decimal, '1.235e+4');
  assert.equal(evaluate('12345', { precision: 4, numberFormat: 'engineering' }).decimal, '12.35e+3');
  assert.equal(evaluate('1/3', { precision: 20 }).decimal, '0.33333333333333333333');
  // Angle modes are explicit options, never hidden state.
  assert.equal(evaluate('sin(30)', { angleMode: 'deg' }).exact, '1/2');
  assert.equal(evaluate('sin(100)', { angleMode: 'grad' }).exact, '1');
  assert.notEqual(evaluate('sin(30)', { angleMode: 'rad' }).exact, '1/2');
});

test('no silent fallbacks for symbolic and error states', () => {
  const sym = evaluate('x+1');
  assert.equal(sym.ok, true);
  assert.equal(sym.kind, 'symbolic');
  assert.equal(sym.decimal, null);
  assert.equal(evaluate('x^2-5x+6=0', { complex: false }).ok, true);
  assert.equal(evaluate('solve(x^2+1=0)', { complex: false }).ok, false);
  const bad = evaluate('1+');
  assert.equal(bad.ok, false);
  assert.equal(bad.error.code, 'syntax_error');
  assert.equal(evaluate('foo(2)').error.code, 'unknown_function');
  assert.equal(evaluate('1/0').error.code, 'division_by_zero');
});

test('steps are structured for typesetting', () => {
  const r = evaluate('x^2-5x+6=0');
  assert.equal(r.kind, 'solution');
  assert.ok(r.steps.length >= 5);
  for (const step of r.steps) {
    assert.equal(typeof step.title, 'string');
    assert.equal(typeof step.latex, 'string');
    assert.ok(step.latex.length > 0);
    assert.ok(!step.latex.includes('undefined'));
  }
  assert.ok(r.steps.some(s => s.latex.includes('\\Delta = b^{2} - 4ac = 1')));
  const integral = evaluate('integrate(x^2, x, 0, 1)');
  assert.equal(integral.exact, '1/3');
  assert.ok(integral.steps.some(s => s.latex.includes('\\int')));
  assert.ok(integral.steps.some(s => s.latex.includes('\\left[')));
});

test('deterministic pseudo-random numbers', () => {
  const a = evaluate('random()', { seed: 42 });
  const b = evaluate('random()', { seed: 42 });
  assert.equal(a.ok, true);
  assert.equal(a.exact, b.exact);
  assert.ok(Number(a.decimal) >= 0 && Number(a.decimal) < 1);
  assert.equal(evaluate('randint(1,6)', { seed: 7 }).ok, true);
});

test('parity fixture runs cleanly on the browser engine', () => {
  for (const item of fixture.parity) {
    const r = evaluate(item.input, item.options || {});
    assert.equal(typeof r.ok, 'boolean', item.input);
    if (r.ok) {
      assert.equal(typeof r.exact, 'string', item.input);
      assert.equal(typeof r.latex, 'string', item.input);
      assert.ok(r.decimal === null || typeof r.decimal === 'string', item.input);
      assert.ok(Array.isArray(r.steps), item.input);
      assert.equal(r.error, undefined, item.input);
    } else {
      assert.equal(typeof r.error.code, 'string', item.input);
      assert.notEqual(r.error.code, 'internal_error', `${item.input}: ${r.error.message}`);
    }
  }
});

test('internal helpers expose text and LaTeX renderings', () => {
  const expr = parseInput('sin(x) + x*cos(x)');
  assert.equal(expressionToText(expr), 'sin(x) + x*cos(x)');
  assert.ok(expressionToLatex(expr).includes('\\sin'));
  const formatted = formatValue({ k: 'q', n: 1n, d: 2n }, { precision: 6 });
  assert.equal(formatted.exact, '1/2');
  assert.equal(formatted.decimal, '0.5');
  assert.equal(formatted.latex, '\\frac{1}{2}');
});

test('partial fractions are reachable from the calculator engine', () => {
  for (const name of ['partfrac', 'apart', 'partfractions', 'partialfraction', 'partialfractions', 'partial_fraction', 'partial_fractions']) {
    assert.ok(FUNCTION_NAMES.includes(name), `FUNCTION_NAMES includes ${name}`);
  }
  const cases = [
    ['partfrac(1/(x^2-1), x)', '1/2/(x - 1) - 1/2/(x + 1)'],
    ['partfrac(1/(x^2-1))', '1/2/(x - 1) - 1/2/(x + 1)'],
    ['apart(1/(x^2-1), x)', '1/2/(x - 1) - 1/2/(x + 1)'],
    ['partial_fraction((3x+2)/(x^2-1), x)', '5/2/(x - 1) + 1/2/(x + 1)'],
    ['partial_fractions(x/(x-1)^2, x)', '1/(x - 1)^2 + 1/(x - 1)'],
    ['partialfractions((x^2-1)/(x-1))', 'x + 1'],
    ['partfractions(x^2/(x^2+1), x)', '-1/(x^2 + 1) + 1'],
    ['PARTFRAC(1/(x^2+1)^2, x)', '1/(x^2 + 1)^2'],
    ['partfrac(1/(x^4+5x^2+4), x)', '1/3/(x^2 + 1) - 1/3/(x^2 + 4)'],
    ['partfrac(1/(y^2-1), y)', '1/2/(y - 1) - 1/2/(y + 1)'],
    ['partfrac(5)', '5'],
  ];
  for (const [input, exact] of cases) {
    const r = evaluate(input);
    assert.equal(r.ok, true, `${input}: ${JSON.stringify(r.error)}`);
    if (exact !== '5') assert.equal(r.kind, 'symbolic', input);
    assert.equal(r.exact, exact, input);
  }
  const latex = evaluate('partfrac(1/(x^2-1), x)').latex;
  assert.equal(latex, '\\frac{\\frac{1}{2}}{x - 1} - \\frac{\\frac{1}{2}}{x + 1}');

  // The decomposition agrees with the original expression at sample points.
  for (const expr of ['1/(x^2-1)', 'x/(x-1)^2', '(3x+2)/(x^2-1)', '1/(x^2+1)^2', '1/(x^3-1)', 'x^5/(x^2+1)']) {
    const pf = evaluate(`partfrac(${expr}, x)`);
    assert.equal(pf.ok, true, `${expr} -> ${JSON.stringify(pf.error)}`);
    for (const at of ['2', '3', '-2', '1/2']) {
      const left = evaluate(`substitute(${expr}, x, ${at})`);
      const right = evaluate(`substitute(${pf.exact}, x, ${at})`);
      assert.equal(right.ok, true, `${pf.exact} at ${at}: ${JSON.stringify(right.error)}`);
      const lv = left.decimal ?? left.exact;
      const rv = right.decimal ?? right.exact;
      assert.ok(Math.abs(Number(lv) - Number(rv)) < 1e-9, `${expr} at x=${at}: ${lv} vs ${rv}`);
    }
  }

  const multivariate = evaluate('partfrac(1/(x+y))');
  assert.equal(multivariate.ok, false);
  assert.equal(multivariate.error.code, 'not_supported');
  assert.match(multivariate.error.message, /single variable/);
  const otherVariable = evaluate('partfrac(1/(x+y), x)');
  assert.equal(otherVariable.error.code, 'not_supported');
  const notVariable = evaluate('partfrac(1/(x^2-1), 2)');
  assert.equal(notVariable.error.code, 'syntax_error');
  const tooMany = evaluate('partfrac(1/(x^2-1), x, 2)');
  assert.equal(tooMany.error.code, 'wrong_arity');
});
