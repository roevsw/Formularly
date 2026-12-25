import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const metrics = JSON.parse(fs.readFileSync(path.join(ROOT, 'app/data/font-metrics.json'), 'utf8'));
import { setFontMetrics } from '../../app/js/core/metrics.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { WysiwygEditor } from '../../app/js/ui/editor.js';
import { installEditorSelection } from '../../app/js/ui/editor-selection.js';
import { installDom } from './dom-shim.mjs';

setFontMetrics(metrics);
if (typeof globalThis.window === 'undefined') globalThis.window = { addEventListener() {}, removeEventListener() {} };
if (typeof globalThis.getComputedStyle !== 'function') globalThis.getComputedStyle = () => ({ getPropertyValue: () => '' });

function makeEditor(latex) {
  installDom();
  const mount = globalThis.document.createElement('div');
  const editor = new WysiwygEditor(mount, { baseFontSize: 32 });
  editor.setLatex(latex, { silent: true });
  const selection = installEditorSelection(editor);
  return { editor, selection };
}

test('Ctrl+click selects a fraction part and nudging moves only that part', () => {
  const { editor, selection } = makeEditor('\\frac{a+b}{c}');
  assert.equal(selection.selectItemAt({ steps: [{ nodeIndex: 0, slot: 0 }], offset: 1 }), true);
  assert.equal(editor.hasSelection(), true);
  assert.equal(editor.nudgeSelection('ArrowRight', false), 3);
  const frac = editor.doc.children[0];
  for (const node of frac.slots[0]) assert.equal(node.nudge.dx, 1 / 32);
  assert.equal(frac.slots[1][0].nudge, undefined);
  assert.equal(toLatex(editor.doc), '\\frac{a+b}{c}');
});

test('Ctrl+click selects an accent as one item and a script or limit by its box', () => {
  const accent = makeEditor('\\hat{x}');
  assert.equal(accent.selection.selectItemAt({ steps: [{ nodeIndex: 0, slot: 0 }], offset: 0 }), true);
  assert.equal(accent.editor.nudgeSelection('ArrowUp', false), 1);
  assert.ok(accent.editor.doc.children[0].nudge.dy < 0);
  assert.equal(accent.editor.doc.children[0].slots[0][0].nudge, undefined);

  const sum = makeEditor('\\sum_{k=1}^{n} x');
  assert.equal(sum.selection.selectItemAt({ steps: [{ nodeIndex: 0, slot: 1 }], offset: 2 }), true);
  assert.equal(sum.editor.nudgeSelection('ArrowLeft', false), 3);
  const nary = sum.editor.doc.children[0];
  for (const node of nary.slots[1]) assert.equal(node.nudge.dx, -1 / 32);
  assert.equal(nary.slots[0][0].nudge, undefined);
});

test('a nudge press is one screen pixel, finer at higher zoom', () => {
  const { editor, selection } = makeEditor('x+y');
  selection.setSelection({ steps: [], offset: 0 }, { steps: [], offset: 1 });
  editor.nudgeSelection('ArrowRight', false);
  assert.equal(editor.doc.children[0].nudge.dx, 1 / 32);
  editor.setZoom(8);
  editor.nudgeSelection('ArrowRight', false);
  const expected = 1 / 32 + 1 / 256;
  assert.ok(Math.abs(editor.doc.children[0].nudge.dx - expected) < 1e-9, `dx ${editor.doc.children[0].nudge.dx}`);
  // Two Shift presses halve into one ordinary press at the same zoom.
  editor.nudgeSelection('ArrowUp', true);
  editor.nudgeSelection('ArrowUp', true);
  assert.ok(Math.abs(editor.doc.children[0].nudge.dy - (-1 / 256)) < 1e-9);
});

test('a nudge press moves an exponent as far as a full-size letter (one screen pixel)', () => {
  const { editor, selection } = makeEditor('b^{2}+c');
  const glyphY = text => editor.layout.ops.find(op => op.t === 'text' && op.text === text).y;
  const scripts = editor.doc.children.findIndex(n => n.template === 'scripts');
  assert.ok(scripts >= 0);
  const before2 = glyphY('2');
  const beforeC = glyphY('\u{1D450}');
  // The exponent alone.
  selection.setSelection({ steps: [{ nodeIndex: scripts, slot: 2 }], offset: 0 }, { steps: [{ nodeIndex: scripts, slot: 2 }], offset: 1 });
  editor.nudgeSelection('ArrowUp', false);
  // The full-size letter c.
  const c = editor.doc.children.findIndex(n => n.type === 'char' && n.value === 'c');
  selection.setSelection({ steps: [], offset: c }, { steps: [], offset: c + 1 });
  editor.nudgeSelection('ArrowUp', false);
  const moved2 = before2 - glyphY('2');
  const movedC = beforeC - glyphY('\u{1D450}');
  assert.ok(movedC > 0, `c moved ${movedC}`);
  assert.ok(Math.abs(moved2 - movedC) < 1e-9, `exponent moved ${moved2}, letter moved ${movedC}`);
});
