import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { recognizeStrokes, recognizeStroke, TEMPLATES } from '../../app/js/core/handwriting.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const loadFixture = name => JSON.parse(fs.readFileSync(path.join(ROOT, 'tests/fixtures/handwriting', name), 'utf8'));

test('handwriting glyph fixtures', () => {
  const { cases } = loadFixture('glyphs.json');
  assert.ok(cases.length >= 30);
  for (const item of cases) {
    const result = recognizeStrokes(item.strokes);
    assert.equal(result.latex, item.latex, `${item.name}: got ${result.latex}`);
    assert.ok(result.confidence >= 0.5, `${item.name}: confidence ${result.confidence}`);
    assert.equal(result.tokens[0].label, item.label, `${item.name}: label`);
    if (item.strokes.length === 1) {
      const single = recognizeStroke(item.strokes[0]);
      assert.equal(single.label, item.label, `${item.name}: single-stroke label ${single.label}`);
    }
  }
});

test('clean two-stroke x is recognised in either stroke order and shape', () => {
  const { cases } = loadFixture('two-stroke-x.json');
  const xOnly = cases.filter(c => c.latex === 'x');
  assert.ok(xOnly.length >= 9);
  for (const item of xOnly) {
    const result = recognizeStrokes(item.strokes);
    assert.equal(result.latex, 'x', `${item.name}: got ${result.latex}`);
    assert.equal(result.tokens[0].label, 'x', item.name);
    assert.ok(result.confidence >= 0.75, `${item.name}: confidence ${result.confidence}`);
  }
  for (const item of cases.filter(c => c.latex !== 'x')) {
    const result = recognizeStrokes(item.strokes);
    assert.equal(result.latex, item.latex, `${item.name}: got ${result.latex}`);
    assert.ok(result.confidence >= 0.5, `${item.name}: confidence ${result.confidence}`);
  }
});

test('handwriting expression fixtures', () => {
  const { cases } = loadFixture('expressions.json');
  assert.ok(cases.length >= 12);
  for (const item of cases) {
    const result = recognizeStrokes(item.strokes);
    assert.equal(result.latex, item.latex, `${item.name}: got ${result.latex}`);
    assert.ok(result.confidence >= 0.5, `${item.name}: confidence ${result.confidence}`);
    assert.ok(result.tokens.length > 0, item.name);
    assert.ok(result.ast, `${item.name}: AST should parse`);
  }
  const fraction = cases.find(c => c.name === 'one-half');
  const recognised = recognizeStrokes(fraction.strokes);
  assert.equal(recognised.tokens[0].label, 'frac');
  assert.equal(recognised.tokens[0].latex, '\\frac{1}{2}');
});

test('single-stroke fixtures and negative controls', () => {
  const { cases, negativeControls } = loadFixture('single-strokes.json');
  for (const item of cases) {
    assert.equal(recognizeStroke(item.strokes[0]).label, item.label, item.name);
    assert.equal(recognizeStrokes(item.strokes).latex, item.latex, item.name);
  }
  const parallel = negativeControls.find(c => c.name === 'parallel-slashes-not-x');
  const parallelResult = recognizeStrokes(parallel.strokes);
  assert.notEqual(parallelResult.latex, 'x');
  assert.ok(parallelResult.tokens.every(t => t.label !== 'x'));
  const equals = negativeControls.find(c => c.name === 'two-horizontal-bars-are-equals');
  assert.equal(recognizeStrokes(equals.strokes).latex, '=');
});

test('recognizer handles empty and malformed input', () => {
  assert.deepEqual(recognizeStrokes([]), { latex: '', tokens: [], confidence: 0, alternatives: [] });
  assert.equal(recognizeStrokes([[{ x: 1, y: 2 }], [{ x: NaN, y: 0 }]]).latex, '.');
  assert.equal(recognizeStroke([]).label, '');
  assert.ok(TEMPLATES.length >= 30);
  for (const tpl of TEMPLATES) {
    assert.ok(tpl.label && tpl.latex, tpl.label);
    assert.ok(Array.isArray(tpl.points) && tpl.points.length > 0, tpl.label);
    assert.ok(Array.isArray(tpl.strokes) && tpl.strokes.length > 0, tpl.label);
  }
});
