import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const metrics = JSON.parse(fs.readFileSync(path.join(ROOT, 'app/data/font-metrics.json'), 'utf8'));

import { setFontMetrics } from '../../app/js/core/metrics.js';
import * as A from '../../app/js/core/ast.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { CalcEntry, createCalcEntry, CALC_TEMPLATES } from '../../app/js/ui/calc-entry.js';
import { parseNaturalExpression, cleanAst, collectStops, astToNaturalText } from '../../app/js/ui/calc-natural.js';

setFontMetrics(metrics);

const parse = src => parseNaturalExpression(src);
const latexOf = src => toLatex(cleanAst(parse(src).doc));

test('module contract: exports and DOM guard', () => {
  assert.equal(typeof CalcEntry, 'function');
  assert.equal(typeof createCalcEntry, 'function');
  assert.equal(typeof CALC_TEMPLATES, 'object');
  assert.throws(() => new CalcEntry(null), /container/i);
  assert.throws(() => new CalcEntry({}), /container/i);
});

test('every keypad template has a text label and a caret inside a real slot', () => {
  const names = Object.keys(CALC_TEMPLATES);
  assert.ok(names.length >= 18, `got ${names.length} templates`);
  for (const name of names) {
    const spec = CALC_TEMPLATES[name];
    assert.equal(typeof spec.label, 'string', name);
    assert.ok(spec.label.trim().length >= 2, `${name}: label too short`);
    if (spec.text != null) {
      const r = parse(spec.text);
      const stops = collectStops(r.doc, spec.text.length);
      assert.ok(stops.some(s => s.raw === spec.caret), `${name}: caret ${spec.caret} not a stop`);
    }
    if (spec.baseAware) {
      assert.ok(spec.withBase && spec.withoutBase, name);
      for (const [text, caret] of [[spec.withBase, spec.caretWithBase], [spec.withoutBase, spec.caretWithoutBase]]) {
        const stops = collectStops(parse(text).doc, text.length);
        assert.ok(stops.some(s => s.raw === caret), `${name}: caret ${caret} not a stop of ${text}`);
      }
    }
  }
});

test('wrap templates preserve the selection as a real structure', () => {
  for (const name of ['frac', 'sqrt', 'abs', 'floor', 'ceil', 'paren', 'bracket', 'brace']) {
    const spec = CALC_TEMPLATES[name];
    const wrapped = spec.wrap('x+1');
    const r = parse(wrapped);
    assert.deepEqual(r.errors, [], `${name}: ${wrapped}`);
    assert.ok(latexOf(wrapped).length > 0, name);
    if (name === 'frac') assert.equal(latexOf(wrapped), '\\frac{x+1}{}');
    if (name === 'sqrt') assert.equal(latexOf(wrapped), '\\sqrt{x+1}');
    if (name === 'abs') assert.equal(latexOf(wrapped), '\\left| x+1 \\right|');
  }
});

test('base-aware templates adapt to the caret context', () => {
  // withBase attaches to the previous atom, leaving an editable empty script slot
  for (const name of ['sup', 'sub', 'subsup']) {
    const spec = CALC_TEMPLATES[name];
    const text = `x${spec.withBase}`;
    const r = parse(text);
    assert.deepEqual(r.errors, [], text);
    const node = cleanAst(r.doc).children[0];
    assert.equal(node.template, 'scripts', name);
    assert.equal(A.toPlainText(node.slots[0]), 'x', name);
    if (name === 'sup') assert.equal(node.slots[2].length, 0);
    if (name === 'sub') assert.equal(node.slots[1].length, 0);
    if (name === 'subsup') { assert.equal(node.slots[1].length, 0); assert.equal(node.slots[2].length, 0); }
  }
  // withoutBase inserts an empty base that unwraps once a single atom is typed
  assert.deepEqual(parse('(y)^()').errors, []);
  assert.equal(latexOf('(y)^()'), 'y');
});

test('editor LaTeX converts to calculator source for the entry', () => {
  const cases = [
    ['\\frac{1}{3}+\\frac{1}{6}', '1/3 + 1/6'],
    ['\\sqrt{2}', 'sqrt(2)'],
    ['x^{2}-5x+6=0', 'x^2 - 5x + 6 = 0'],
    ['\\begin{bmatrix}1&2\\\\3&4\\end{bmatrix}', '\\begin{bmatrix} 1 & 2 \\\\ 3 & 4 \\end{bmatrix}'],
    ['\\ce{CH4 + O2 -> CO2 + 2H2O}', '\\ce{CH4 + O2 -> CO2 + 2H2O}'],
  ];
  for (const [src, expected] of cases) {
    const ast = parseLatex(src).doc;
    const natural = astToNaturalText(ast);
    assert.equal(natural, expected, src);
    // The natural source parses back to the same mathematics.
    const round = toLatex(cleanAst(parseNaturalExpression(natural).doc));
    assert.ok(round.length > 0, src);
    const strip = s => s.replace(/\s+/g, '');
    assert.equal(strip(round), strip(toLatex(ast)), `${src} -> ${natural}`);
  }
});

test('entry source stays safe for expressions with spacing and unicode', () => {
  for (const src of ['2+3*4', '1/3 + 1/6', '0.1+0.2', '10!', '0xFF', '√2 + ∛8', 'x² + 3x − 1']) {
    assert.deepEqual(parse(src).errors, [], src);
  }
});
