import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const metrics = JSON.parse(fs.readFileSync(path.join(ROOT, 'app/data/font-metrics.json'), 'utf8'));
const templates = JSON.parse(fs.readFileSync(path.join(ROOT, 'app/data/templates.json'), 'utf8'));

import { setFontMetrics } from '../../app/js/core/metrics.js';
import * as A from '../../app/js/core/ast.js';
import { toLatex } from '../../app/js/core/latex.js';
import { WysiwygEditor } from '../../app/js/ui/editor.js';
import { installDom } from './dom-shim.mjs';

setFontMetrics(metrics);
if (typeof globalThis.window === 'undefined') {
  globalThis.window = { addEventListener() {}, removeEventListener() {} };
}
if (typeof globalThis.getComputedStyle !== 'function') {
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => '' });
}

const spec = id => templates.categories.find(c => c.id === 'nary').templates.find(t => t.id === id);
const fresh = () => {
  installDom();
  return new WysiwygEditor(globalThis.document.createElement('div'), { baseFontSize: 32 });
};
const slotPath = (nodeIndex, slot) => [{ nodeIndex, slot }];
const step = (nodeIndex, extra) => ({ nodeIndex, ...extra });

// The classic editor's Tab order, measured in the classic editor itself: a new integral puts the
// cursor in its body; Tab goes to the lower limit, the upper limit and then out
// of the template. A new n-th root puts the cursor in the radicand; Tab goes to
// the index and then out.

test('tab slot order follows the classic editor: a large operator visits its body, then its limits', () => {
  const both = A.createTemplateFromSpec(spec('int-def'));
  assert.deepEqual(A.tabSlotIndices(both), [0, 1, 2]);
  const lower = A.createTemplateFromSpec(spec('int-lower'));
  assert.deepEqual(A.tabSlotIndices(lower), [0, 1]);
  const none = A.createTemplateFromSpec(spec('int'));
  assert.deepEqual(A.tabSlotIndices(none), [0]);
  const sum = A.createTemplateFromSpec({ template: 'nary', props: { op: '∑', limits: 'auto', hasSub: true, hasSup: true }, slots: 4 });
  assert.deepEqual(A.tabSlotIndices(sum), [0, 1, 2]);
});

test('tab slot order follows the classic editor: a root visits its radicand, then its index; other templates read in order', () => {
  const nth = A.createTemplateFromSpec({ template: 'root', props: { index: true }, slots: 2 });
  assert.deepEqual(A.tabSlotIndices(nth), [0, 1]);
  const sqrt = A.createTemplateFromSpec({ template: 'root', props: {}, slots: 1 });
  assert.deepEqual(A.tabSlotIndices(sqrt), [0]);
  const frac = A.frac([], []);
  assert.deepEqual(A.tabSlotIndices(frac), [0, 1]);
  const fence = A.fence('(', ')', [], {});
  fence.slots = [[], []];
  assert.deepEqual(A.tabSlotIndices(fence), [0, 1]);
  const noBase = A.template('scripts', [[], [], []], { hasSub: true, hasSup: false, noBase: true });
  assert.deepEqual(A.tabSlotIndices(noBase), [1]);
  const arrowBelow = A.arrow('rightarrow', [], [], { hasAbove: false, hasBelow: true });
  assert.deepEqual(A.tabSlotIndices(arrowBelow), [1]);
});

test('an integral with limits: typed body, Tab to the lower limit, Tab to the upper limit, then out', () => {
  const editor = fresh();
  // Where inserting the template leaves the cursor: in the body.
  editor.setDoc(A.createMath([A.createTemplateFromSpec(spec('int-def'))]), { cursor: { steps: slotPath(0, 0), offset: 0 } });
  editor.insertText('x');
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 1), offset: 0 });
  editor.insertText('0');
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 2), offset: 0 });
  editor.insertText('1');
  assert.equal(editor.moveTab(1), false);
  assert.equal(toLatex(editor.doc).replace(/\s+/g, ''), '\\int_{0}^{1}x');
});

test('Tab from an upper limit leaves the template, and Shift+Tab goes back the same way', () => {
  const editor = fresh();
  const doc = A.createMath([A.createTemplateFromSpec(spec('int-def')), A.frac([A.char('a')], [A.char('b')])]);
  doc.children[0].slots[1] = [A.char('0')];
  doc.children[0].slots[2] = [A.char('1')];
  doc.children[0].slots[0] = [A.char('x')];
  editor.setDoc(doc, { cursor: { steps: slotPath(0, 2), offset: 1 } });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(1, 0), offset: 0 });
  assert.equal(editor.moveTab(-1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 2), offset: 1 });
  assert.equal(editor.moveTab(-1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 1), offset: 1 });
  assert.equal(editor.moveTab(-1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 0), offset: 1 });
  assert.equal(editor.moveTab(-1), false);
});

test('Tab at the end of an integral body with a power goes to the lower limit instead of entering the power base', () => {
  const editor = fresh();
  const nary = A.createTemplateFromSpec(spec('int-def'));
  const power = A.template('scripts', [[A.char('x')], [], [A.char('2')]], { hasSub: false, hasSup: true });
  nary.slots[0] = [A.char('x'), power];
  editor.setDoc(A.createMath([nary]), { cursor: { steps: slotPath(0, 0), offset: 2 } });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 1), offset: 0 });
  // From the start of the body the power's base is ahead and is entered.
  editor.cursor = { steps: slotPath(0, 0), offset: 0 };
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: [step(0, { slot: 0 }), step(1, { slot: 0 })], offset: 0 });
});

test('Tab after an integral\'s limits continues with the next structure in the equation', () => {
  const editor = fresh();
  const nary = A.createTemplateFromSpec(spec('int-def'));
  nary.slots[0] = [A.char('x')];
  const frac = A.frac([A.char('a')], [A.char('b')]);
  editor.setDoc(A.createMath([nary, frac]), { cursor: { steps: slotPath(0, 0), offset: 1 } });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 1), offset: 0 });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 2), offset: 0 });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(1, 0), offset: 0 });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(1, 1), offset: 0 });
  assert.equal(editor.moveTab(1), false);
  // Shift+Tab from the numerator goes back to the integral's upper limit.
  editor.cursor = { steps: slotPath(1, 0), offset: 0 };
  assert.equal(editor.moveTab(-1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 2), offset: 0 });
});

test('Tab enters a nested structure at its position inside the body before going on to the limits', () => {
  const editor = fresh();
  const nary = A.createTemplateFromSpec(spec('int-def'));
  nary.slots[0] = [A.frac([A.char('a')], [A.char('b')])];
  editor.setDoc(A.createMath([nary]), { cursor: { steps: slotPath(0, 0), offset: 0 } });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: [step(0, { slot: 0 }), step(0, { slot: 0 })], offset: 0 });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: [step(0, { slot: 0 }), step(0, { slot: 1 })], offset: 0 });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 1), offset: 0 });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 2), offset: 0 });
  assert.equal(editor.moveTab(1), false);
});

test('a root\'s radicand is visited before its index', () => {
  const editor = fresh();
  const nth = A.createTemplateFromSpec({ template: 'root', props: { index: true }, slots: 2 });
  editor.setDoc(A.createMath([nth]), { cursor: { steps: [], offset: 0 } });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 0), offset: 0 });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 1), offset: 0 });
  assert.equal(editor.moveTab(1), false);
});

test('matrix cells, piles, fences, scripts and braces are each visited once in order', () => {
  const editor = fresh();
  const matrix = A.matrix([[['a']], [['b']]], { fence: null });
  editor.setDoc(A.createMath([matrix]), { cursor: { steps: [], offset: 0 } });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 0, col: 0 }], offset: 0 });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 1, col: 0 }], offset: 0 });
  assert.equal(editor.moveTab(1), false);

  const pileNode = A.pile([['x'], ['y']]);
  editor.setDoc(A.createMath([pileNode]), { cursor: { steps: [], offset: 0 } });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 0 }], offset: 0 });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 1 }], offset: 0 });

  const fenceNode = A.fence('(', ')', []);
  fenceNode.slots = [[], []];
  editor.setDoc(A.createMath([fenceNode]), { cursor: { steps: [], offset: 0 } });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 0), offset: 0 });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 1), offset: 0 });

  const scriptsNode = A.template('scripts', [[A.char('x')], [], []], { hasSub: true, hasSup: true });
  editor.setDoc(A.createMath([scriptsNode]), { cursor: { steps: [], offset: 0 } });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 0), offset: 0 });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 1), offset: 0 });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 2), offset: 0 });
  assert.equal(editor.moveTab(1), false);

  const brace = A.overunder('overbrace', [A.char('a')], [A.char('n')]);
  editor.setDoc(A.createMath([brace]), { cursor: { steps: [], offset: 0 } });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 0), offset: 0 });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 1), offset: 0 });
  assert.equal(editor.moveTab(1), false);
});

test('a script without a base has only its offered script box as a stop', () => {
  const editor = fresh();
  const scriptsNode = A.template('scripts', [[], [A.char('i')], []], { hasSub: true, hasSup: false, noBase: true });
  editor.setDoc(A.createMath([scriptsNode]), { cursor: { steps: [], offset: 0 } });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: slotPath(0, 1), offset: 0 });
  assert.equal(editor.moveTab(1), false);
});
