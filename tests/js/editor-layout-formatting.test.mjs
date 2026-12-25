import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const metrics = JSON.parse(fs.readFileSync(path.join(ROOT, 'app/data/font-metrics.json'), 'utf8'));

import { setFontMetrics, charWidth, charInk, charItalicCorrection } from '../../app/js/core/metrics.js';
import { toOmml } from '../../app/js/core/omml.js';
import * as A from '../../app/js/core/ast.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { layoutMath } from '../../app/js/core/layout.js';
import { renderMathSvg } from '../../app/js/core/render.js';
import { WysiwygEditor } from '../../app/js/ui/editor.js';
import { installEditorSelection, isWrappingSpec } from '../../app/js/ui/editor-selection.js';
import { installDom, ShimEvent } from './dom-shim.mjs';

setFontMetrics(metrics);
if (typeof globalThis.window === 'undefined') {
  globalThis.window = { addEventListener() {}, removeEventListener() {} };
}
if (typeof globalThis.getComputedStyle !== 'function') {
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => '' });
}

const LONG_SUM = 'a+b+c+d+e+f+g+h+i+j+k+l+m+n+o+p+q+r+s+t+u+v+w+x+y+z=0';

function makeEditor(latex) {
  const doc = installDom();
  const mount = doc.createElement('div');
  const editor = new WysiwygEditor(mount, { baseFontSize: 32 });
  if (latex != null) editor.setLatex(latex, { silent: true });
  const selection = installEditorSelection(editor);
  return { editor, selection, mount };
}

function rootHits(layout) {
  return (layout.hits || []).filter(h => h.path.length === 0);
}

function lineBands(layout) {
  const lines = new Map();
  for (const h of rootHits(layout)) {
    const key = h.line ?? 0;
    if (!lines.has(key)) lines.set(key, { top: Infinity, bottom: -Infinity, offsets: [] });
    const band = lines.get(key);
    band.top = Math.min(band.top, h.yTop);
    band.bottom = Math.max(band.bottom, h.yBottom);
    band.offsets.push(h.offset);
  }
  return [...lines.entries()].sort((a, b) => a[0] - b[0]).map(([, v]) => v);
}

test('long display equations break at top-level operators and stay inside the width', () => {
  const doc = parseLatex(LONG_SUM).doc;
  const single = layoutMath(doc, { editing: true, fontSize: 32 });
  const wrapped = layoutMath(doc, { editing: true, fontSize: 32, maxWidth: 8 });
  assert.equal(single.lineCount, 1);
  assert.ok(wrapped.lineCount >= 4, `lines ${wrapped.lineCount}`);
  assert.ok(wrapped.w <= 8 + 1e-6, `width ${wrapped.w}`);
  assert.ok(wrapped.d > single.d + 2, 'extra lines grow below the first baseline');
  assert.equal(wrapped.h, single.h);
  const textOps = wrapped.ops.filter(o => o.t === 'text');
  for (const op of textOps) assert.ok(op.x >= -1e-6 && op.x <= wrapped.w + 1e-6);
  const rows = [...new Set(textOps.map(o => o.y.toFixed(3)))].map(y => textOps.filter(o => o.y.toFixed(3) === y));
  assert.ok(rows.length >= 4);
  for (const row of rows.slice(1)) {
    const first = row.slice().sort((a, b) => a.x - b.x)[0];
    assert.ok('+=−-,;:×·⋅'.includes(first.text), `continuation line begins with ${first.text}`);
  }
});

test('short equations, inline style and unbreakable atoms are handled safely', () => {
  assert.equal(layoutMath(parseLatex('a+b=c').doc, { maxWidth: 20 }).lineCount, 1);
  const inline = parseLatex(LONG_SUM, { style: 'inline' }).doc;
  assert.equal(inline.style, 'inline');
  assert.equal(layoutMath(inline, { maxWidth: 4 }).lineCount, 1);
  const word = layoutMath(parseLatex('abcdefghijklmnopqrstuvwxyz').doc, { maxWidth: 4 });
  assert.ok(word.lineCount > 1);
  assert.equal(word.ops.filter(o => o.t === 'text').map(o => o.base || o.text).join(''), 'abcdefghijklmnopqrstuvwxyz');
  const wide = layoutMath(parseLatex(String.raw`x+\frac{aaaaaaaaaaaaaaaaaaaa}{bbbbbbbbbbbbbbbbbbbb}`).doc, { maxWidth: 3 });
  assert.ok(wide.lineCount >= 2);
  assert.ok(Number.isFinite(wide.w) && Number.isFinite(wide.h) && Number.isFinite(wide.d));
});

test('caret boundaries stay addressable across wrapped lines', () => {
  const doc = parseLatex(LONG_SUM).doc;
  const wrapped = layoutMath(doc, { editing: true, fontSize: 32, maxWidth: 8 });
  const hits = rootHits(wrapped);
  const n = doc.children.length;
  assert.equal(hits.length, n + 1);
  assert.deepEqual(hits.map(h => h.offset), Array.from({ length: n + 1 }, (_, i) => i));
  const bands = lineBands(wrapped);
  assert.equal(bands.length, wrapped.lineCount);
  for (let i = 0; i < bands.length; i++) {
    assert.ok(bands[i].top >= -wrapped.h - 1e-6);
    assert.ok(bands[i].bottom <= wrapped.d + 1e-6);
    if (i) assert.ok(bands[i].top >= bands[i - 1].bottom - 1e-6);
  }
  const breaks = hits.filter(h => h.prevLine != null && h.prevLine !== h.line);
  assert.equal(breaks.length, wrapped.lineCount - 1);
  for (const h of breaks) {
    assert.ok(h.x >= 0 && h.x <= wrapped.w + 1e-6);
    assert.ok(h.prevX > 0 && h.prevX <= wrapped.w + 1e-6);
    assert.equal(h.yTop, bands[h.line].top);
  }
  for (let i = 1; i < bands.length; i++) {
    const lineHits = hits.filter(h => h.line === i);
    const startHit = lineHits.reduce((a, b) => (a.offset < b.offset ? a : b));
    assert.ok(Math.abs(startHit.x - Math.min(...lineHits.map(h => h.x))) < 1e-6);
    assert.equal(startHit.prevLine, i - 1);
  }
});

test('the editor measures its mount and wraps long display equations automatically', () => {
  const { editor, mount } = makeEditor();
  editor.setLatex(LONG_SUM, { silent: true });
  assert.equal(editor.layout.lineCount, 1);
  mount.clientWidth = 900;
  editor.render();
  assert.ok(editor.layout.lineCount > 1, `lines ${editor.layout.lineCount}`);
  assert.ok(editor.layout.w <= 900 / 32 - 0.7 + 1e-6);
  mount.clientWidth = 3000;
  editor.render();
  assert.equal(editor.layout.lineCount, 1);
  editor.opts.maxWidth = 7;
  editor.render();
  assert.ok(editor.layout.lineCount > 1);
});

test('renderMathSvg grows the viewBox when an equation wraps', () => {
  const doc = parseLatex(LONG_SUM).doc;
  const single = renderMathSvg(doc, { fontSize: 24 });
  const wrapped = renderMathSvg(doc, { fontSize: 24, maxWidth: 6 });
  assert.equal(single.layout.lineCount, 1);
  assert.ok(wrapped.layout.lineCount > 1);
  const heightOf = svg => Number(/viewBox="0 0 [\d.]+ ([\d.]+)"/.exec(svg)[1]);
  assert.ok(heightOf(wrapped.svg) > heightOf(single.svg));
});

test('accents, boxes, strikes and over/under wrap the whole selected range', () => {
  const { editor, selection } = makeEditor('a+b=c');
  selection.setSelection({ steps: [], offset: 0 }, { steps: [], offset: 3 });
  assert.equal(editor.getSelectionNodes().length, 3);
  editor.insertTemplate({ id: 'acc-hat', template: 'accent', props: { kind: 'hat' }, slots: 1 });
  assert.equal(toLatex(editor.doc), String.raw`\hat{a+b}=c`);
  assert.equal(editor.doc.children[0].template, 'accent');
  assert.deepEqual(editor.doc.children[0].slots[0].map(n => n.value), ['a', '+', 'b']);
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, slot: 0 }], offset: 3 });
  assert.equal(editor.hasSelection(), false);
  assert.equal(editor.history.length, 1);

  selection.setSelection({ steps: [], offset: 0 }, { steps: [], offset: 1 });
  editor.insertTemplate({ id: 'box-rect', template: 'box', props: { shape: 'rect' }, slots: 1 });
  assert.equal(toLatex(editor.doc), String.raw`\boxed{\hat{a+b}}=c`);

  editor.undo();
  selection.setSelection({ steps: [], offset: 0 }, { steps: [], offset: 1 });
  editor.insertTemplate({ id: 'overbrace', template: 'overunder', props: { kind: 'overbrace' }, slots: 2 });
  assert.equal(toLatex(editor.doc), String.raw`\overbrace{\hat{a+b}}=c`);

  editor.undo();
  selection.setSelection({ steps: [], offset: 0 }, { steps: [], offset: 1 });
  editor.insertTemplate({ id: 'strike', template: 'strike', props: { kind: 'single' }, slots: 1 });
  assert.equal(toLatex(editor.doc), String.raw`\cancel{\hat{a+b}}=c`);

  editor.undo();
  selection.setSelection({ steps: [], offset: 0 }, { steps: [], offset: 1 });
  editor.insertTemplate({ id: 'overline', template: 'overunder', props: { kind: 'overline' }, slots: 1 });
  assert.equal(toLatex(editor.doc), String.raw`\overline{\hat{a+b}}=c`);
});

test('wrapping follows the container that holds the selection', () => {
  const { editor, selection } = makeEditor(String.raw`\frac{ab}{cd}`);
  selection.setSelection({ steps: [{ nodeIndex: 0, slot: 0 }], offset: 0 }, { steps: [{ nodeIndex: 0, slot: 0 }], offset: 2 });
  editor.insertTemplate({ id: 'acc-bar', template: 'accent', props: { kind: 'bar' }, slots: 1 });
  assert.equal(toLatex(editor.doc), String.raw`\frac{\bar{ab}}{cd}`);

  // A selection from the numerator into the denominator covers the whole
  // fraction, as a drag does in the classic equation editors, so the accent
  // goes over all of it.
  editor.undo();
  selection.setSelection({ steps: [{ nodeIndex: 0, slot: 0 }], offset: 0 }, { steps: [{ nodeIndex: 0, slot: 1 }], offset: 2 });
  editor.insertTemplate({ id: 'acc-tilde', template: 'accent', props: { kind: 'tilde' }, slots: 1 });
  assert.equal(toLatex(editor.doc), String.raw`\tilde{\frac{ab}{cd}}`);
});

test('a selection that leaves a box takes in the whole structure', () => {
  const { editor, selection } = makeEditor(String.raw`\int_{1}^{3} x^{2}\,dx`);
  const body = [{ nodeIndex: 0, slot: 0 }];
  // From the end of x²dx back past the integral sign.
  selection.setSelection({ steps: body, offset: 4 }, { steps: [], offset: 0 });
  assert.equal(editor.getSelectionLatex(), String.raw`\int_{1}^{3} x^{2}\,dx`);
  // From the lower limit into the body.
  selection.setSelection({ steps: [{ nodeIndex: 0, slot: 1 }], offset: 0 }, { steps: body, offset: 1 });
  assert.equal(editor.getSelectionLatex(), String.raw`\int_{1}^{3} x^{2}\,dx`);
  // Inside one box the selection stays in that box.
  selection.setSelection({ steps: body, offset: 4 }, { steps: body, offset: 2 });
  assert.equal(editor.getSelectionLatex(), 'dx');
  // Copy and delete use the whole integral too.
  selection.setSelection({ steps: body, offset: 4 }, { steps: [], offset: 0 });
  editor.deleteSelection();
  assert.equal(toLatex(editor.doc), '');
});

test('wrapped selections undo in one step and keep surrounding nodes', () => {
  const { editor, selection } = makeEditor('1+ab+2');
  selection.setSelection({ steps: [], offset: 2 }, { steps: [], offset: 4 });
  editor.insertTemplate({ template: 'accent', props: { kind: 'vec' }, slots: 1 });
  assert.equal(toLatex(editor.doc), String.raw`1+\vec{ab}+2`);
  editor.undo();
  assert.equal(toLatex(editor.doc), '1+ab+2');
  assert.equal(isWrappingSpec({ template: 'accent' }), true);
  assert.equal(isWrappingSpec({ type: 'template', template: 'box' }), true);
  assert.equal(isWrappingSpec({ template: 'frac' }), true);
  assert.equal(isWrappingSpec({ template: 'scripts' }), false);
  assert.equal(isWrappingSpec(null), false);
});

test('arrow keys leave nested scripts and visit every box, as in the classic editor', () => {
  const { editor } = makeEditor('r_{r_{2}}');
  // Cursor after the 2 in the inner subscript.
  editor.cursor = { steps: [{ nodeIndex: 0, slot: 1 }, { nodeIndex: 0, slot: 1 }], offset: 1 };
  editor.moveHorizontal(1);
  editor.moveHorizontal(1);
  editor.moveHorizontal(1);
  editor.insertText('+1');
  assert.equal(toLatex(editor.doc), 'r_{r_{2}}+1');
  // Walking back with the left arrow passes through every box and reaches the start.
  const visited = new Set();
  for (let i = 0; i < 20; i++) {
    editor.moveHorizontal(-1);
    visited.add(JSON.stringify(editor.cursor));
  }
  assert.deepEqual(editor.cursor, { steps: [], offset: 0 });
  assert.ok(visited.size >= 7, `left arrow visited ${visited.size} places`);
  // And forward again to the end of the equation without getting stuck.
  for (let i = 0; i < 20; i++) editor.moveHorizontal(1);
  assert.deepEqual(editor.cursor, { steps: [], offset: editor.doc.children.length });
});

test('arrow keys pass through numerator, denominator, root and exponent in reading order', () => {
  const { editor } = makeEditor(String.raw`x=\frac{-b\pm\sqrt{b^{2}-4ac}}{2a}`);
  const walk = dir => {
    const seen = [];
    for (let i = 0; i < 60; i++) {
      editor.moveHorizontal(dir);
      const key = JSON.stringify(editor.cursor);
      if (seen[seen.length - 1] === key) break;
      seen.push(key);
    }
    return seen;
  };
  editor.cursor = { steps: [], offset: 0 };
  const forward = walk(1);
  assert.deepEqual(JSON.parse(forward[forward.length - 1]), { steps: [], offset: editor.doc.children.length });
  const back = walk(-1);
  assert.deepEqual(JSON.parse(back[back.length - 1]), { steps: [], offset: 0 });
  // Every place reached going right is reached going left, and none is skipped.
  const start = JSON.stringify({ steps: [], offset: 0 });
  const end = JSON.stringify({ steps: [], offset: editor.doc.children.length });
  assert.deepEqual(new Set([start, ...forward]), new Set([end, ...back]));
  const places = new Set([...forward, ...back]);
  const inDenominator = [...places].some(k => JSON.parse(k).steps.some(s => s.slot === 1));
  const inRoot = [...places].some(k => JSON.parse(k).steps.length >= 2);
  assert.ok(inDenominator && inRoot, 'denominator and root are visited');
  // Leaving the numerator with → lands in the denominator, as in the classic editor.
  editor.cursor = { steps: [{ nodeIndex: 2, slot: 0 }], offset: editor.doc.children[2].slots[0].length };
  editor.moveHorizontal(1);
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 2, slot: 1 }], offset: 0 });
});

test('a selection goes into the root, the numerator or the base of a script, as in the classic editor', () => {
  {
    const { editor, selection } = makeEditor('1+ab+2');
    selection.setSelection({ steps: [], offset: 2 }, { steps: [], offset: 4 });
    editor.insertTemplate({ template: 'root', props: {}, slots: 1 });
    assert.equal(toLatex(editor.doc), String.raw`1+\sqrt{ab}+2`);
  }
  {
    const { editor, selection } = makeEditor('ab');
    selection.setSelection({ steps: [], offset: 0 }, { steps: [], offset: 2 });
    editor.insertTemplate({ template: 'frac', props: {}, slots: 2 });
    editor.insertText('3');
    // The selection is the numerator; typing continues in the denominator.
    assert.equal(toLatex(editor.doc), String.raw`\frac{ab}{3}`);
  }
  {
    const { editor, selection } = makeEditor('x+1');
    selection.setSelection({ steps: [], offset: 0 }, { steps: [], offset: 3 });
    editor.startScript('sup');
    editor.insertText('2');
    // Several selected nodes become one bracketed base: (x+1)², not x+1².
    assert.equal(toLatex(editor.doc), String.raw`\left( x+1 \right)^{2}`);
    // Typing the 2 is one undo step, the wrapping another.
    editor.undo();
    editor.undo();
    assert.equal(toLatex(editor.doc), 'x+1');
  }
  {
    // Clicking x² again in the still empty exponent box adds nothing (no
    // stacked empty boxes); Subscript there adds the subscript to the same x
    // and moves to it. Once a box holds something, x² nests an exponent on it.
    const { editor } = makeEditor('x');
    editor.startScript('sup');
    editor.startScript('sup');
    editor.startScript('sup');
    assert.equal(editor.doc.children.length, 1);
    assert.equal(editor.doc.children[0].slots[2].length, 0, 'no stacked empty exponent');
    editor.startScript('sub');
    editor.insertText('i');
    assert.equal(toLatex(editor.doc), 'x_{i}');
    editor.cursor = { steps: [{ nodeIndex: 0, slot: 2 }], offset: 0 };
    editor.insertText('2');
    assert.equal(toLatex(editor.doc), 'x_{i}^{2}');
    editor.startScript('sup');
    editor.insertText('3');
    assert.equal(toLatex(editor.doc), 'x_{i}^{2^{3}}');
  }
  {
    // A subscript added to an element that already has a superscript joins it.
    const { editor } = makeEditor('x^{2}');
    editor.startScript('sub');
    editor.insertText('i');
    assert.equal(toLatex(editor.doc), 'x_{i}^{2}');
  }
});

test('role and style buttons apply to every selected character and toggle back', () => {
  const { editor, selection } = makeEditor('ab+cd');
  selection.setSelection({ steps: [], offset: 0 }, { steps: [], offset: 2 });
  assert.equal(editor.applyRoleToSelection('blackboard'), 2);
  assert.equal(toLatex(editor.doc), String.raw`\mathbb{ab}+cd`);
  assert.equal(editor.applyRoleToSelection('blackboard'), 2);
  assert.equal(toLatex(editor.doc), 'ab+cd');
  assert.equal(editor.toggleStyleOnSelection('italic'), 2);
  assert.equal(toLatex(editor.doc), String.raw`\mathit{ab}+cd`);
  assert.equal(editor.toggleStyleOnSelection('italic'), 2);
  assert.equal(toLatex(editor.doc), 'ab+cd');
  editor._handleKeyDown(new ShimEvent('keydown', { key: 'b', ctrlKey: true }));
  assert.equal(toLatex(editor.doc), String.raw`\mathbf{ab}+cd`);
  editor._handleKeyDown(new ShimEvent('keydown', { key: 'b', ctrlKey: true }));
  assert.equal(toLatex(editor.doc), 'ab+cd');
});

test('styles reach characters inside selected structures without touching neighbours', () => {
  const { editor, selection } = makeEditor(String.raw`\frac{ab}{cd}+e`);
  selection.setSelection({ steps: [], offset: 0 }, { steps: [], offset: 1 });
  assert.equal(editor.applyRoleToSelection('vector'), 4);
  assert.equal(toLatex(editor.doc), String.raw`\frac{\mathbf{ab}}{\mathbf{cd}}+e`);
  editor.clearSelection();
  editor.setLatex(String.raw`\begin{pmatrix} a & b \\ c & d \end{pmatrix}+e`, { silent: true });
  selection.setSelection({ steps: [], offset: 0 }, { steps: [], offset: 1 });
  assert.equal(editor.applyRoleToSelection('vector'), 4);
  assert.equal(toLatex(editor.doc), String.raw`\begin{pmatrix} \mathbf{a} & \mathbf{b} \\ \mathbf{c} & \mathbf{d} \end{pmatrix}+e`);
});

test('replacing a selection still works alongside range formatting', () => {
  const { editor, selection } = makeEditor('abc');
  selection.setSelection({ steps: [], offset: 0 }, { steps: [], offset: 2 });
  editor.insertNodes([A.char('x')]);
  assert.equal(toLatex(editor.doc), 'xc');
});

test('selection highlight splits across automatically wrapped lines', () => {
  const { editor, selection } = makeEditor();
  editor.opts.maxWidth = 8;
  editor.setLatex(LONG_SUM, { silent: true });
  assert.ok(editor.layout.lineCount > 1);
  const layer = { innerHTML: '', setAttribute() {} };
  const svg = {
    _layer: null,
    querySelector(sel) { return sel === '.eqe-selection-layer' ? this._layer : null; },
    insertBefore(node) { this._layer = node; },
  };
  const previousDocument = globalThis.document;
  globalThis.document = { createElementNS() { return layer; } };
  try {
    editor._svgEl = svg;
    selection.setSelection({ steps: [], offset: 0 }, { steps: [], offset: editor.doc.children.length });
    const rects = [...layer.innerHTML.matchAll(/<rect /g)];
    assert.equal(rects.length, editor.layout.lineCount);
    const ys = new Set([...layer.innerHTML.matchAll(/ y="([\d.]+)"/g)].map(m => m[1]));
    assert.equal(ys.size, editor.layout.lineCount);
  } finally {
    globalThis.document = previousDocument;
  }
});

// ---------------------------------------------------------------------------
// Limit and script placement (one rule for every renderer)
// ---------------------------------------------------------------------------

const LAYOUT_OPTIONS = { fontSize: 24, padding: 0.2 };
// Layout ops are in em: the root size is 1 and every position and glyph size
// is expressed relative to it.
const EM = 1;

function layoutOf(latex, level = 'display') {
  const doc = parseLatex(latex).doc;
  doc.style = level === 'inline' ? 'inline' : 'display';
  return layoutMath(doc, { ...LAYOUT_OPTIONS, level: level === 'inline' ? 'T' : 'D' });
}

function glyphs(layout) {
  return (layout.ops || []).filter(op => op.t === 'text');
}

function advance(text, size) {
  return [...String(text)].reduce((w, ch) => w + charWidth(ch) * size, 0);
}

function centre(op) {
  return op.x + advance(op.text, op.size) / 2;
}

function groupCentre(ops) {
  const x0 = Math.min(...ops.map(op => op.x));
  const x1 = Math.max(...ops.map(op => op.x + advance(op.text, op.size)));
  return (x0 + x1) / 2;
}

/** Ink box of a text op in layout units using the bundled font's real outlines. */
function inkBox(op) {
  if (!op || op.t !== 'text') return null;
  const size = op.size || 1;
  const sx = op.sx ?? 1, sy = op.sy ?? 1;
  let pen = op.x || 0;
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const ch of [...String(op.text)]) {
    const cp = ch.codePointAt(0);
    const box = metrics.ink?.[String(cp)];
    const adv = charWidth(ch) * size * sx;
    if (box) {
      minX = Math.min(minX, pen + box[0] * size * sx);
      maxX = Math.max(maxX, pen + box[2] * size * sx);
      minY = Math.min(minY, (op.y || 0) - box[3] * size * sy);
      maxY = Math.max(maxY, (op.y || 0) - box[1] * size * sy);
    } else {
      minX = Math.min(minX, pen);
      maxX = Math.max(maxX, pen + adv);
      minY = Math.min(minY, (op.y || 0) - 0.7 * size * sy);
      maxY = Math.max(maxY, (op.y || 0) + 0.2 * size * sy);
    }
    pen += adv;
  }
  return { minX, maxX, minY, maxY };
}

function assertNoInkOverlap(layout, label) {
  const boxes = glyphs(layout).map(op => ({ op, box: inkBox(op) })).filter(e => e.box);
  for (let i = 0; i < boxes.length; i++) {
    for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i], b = boxes[j];
      const ox = Math.min(a.box.maxX, b.box.maxX) - Math.max(a.box.minX, b.box.minX);
      const oy = Math.min(a.box.maxY, b.box.maxY) - Math.max(a.box.minY, b.box.minY);
      assert.ok(!(ox > 0.005 && oy > 0.005),
        `${label}: ink overlap ${JSON.stringify(a.op.text)} / ${JSON.stringify(b.op.text)} (${ox.toFixed(3)} x ${oy.toFixed(3)})`);
    }
  }
}

function limitsFor(latex, level = 'display') {
  const layout = layoutOf(latex, level);
  const texts = glyphs(layout);
  const sign = texts.find(op => ['∫', '∑', '∏', '⋃', 'lim'].includes(op.text));
  assert.ok(sign, `operator sign in ${latex}`);
  return { layout, sign, texts };
}

test('display integrals put limits beside the sign by default, following its slant', () => {
  const size = EM;
  const { sign, texts } = limitsFor('\\int_{-\\infty}^{\\infty} e^{-x^2}\\,dx');
  assert.ok(Math.abs(sign.size - 1.7 * size) < 0.01, `integral size ${sign.size}`);
  const infs = texts.filter(op => op.text === '∞').sort((a, b) => a.y - b.y);
  assert.equal(infs.length, 2, 'upper and lower infinity');
  const [upper, lowerInf] = infs;
  const lowerMinus = texts.find(op => op.text === '−' && op.y > sign.y + 0.4 * size);
  assert.ok(lowerMinus && lowerMinus.x < lowerInf.x, 'lower limit is −∞');
  const signCentre = centre(sign);
  const upperCentre = centre(upper);
  const lowerRight = lowerInf.x + advance(lowerInf.text, lowerInf.size);
  const lowerCentre = (lowerMinus.x + lowerRight) / 2;
  assert.ok(upperCentre > signCentre + 0.2 * size, `upper limit shifted right (${upperCentre} vs ${signCentre})`);
  assert.ok(lowerCentre < signCentre, `lower limit shifted left of the sign centre (${lowerCentre} vs ${signCentre})`);
  assert.ok(upper.x > sign.x + advance(sign.text, sign.size) * 0.9, 'upper limit clear of the sign advance');
  assert.ok(upper.y < sign.y - 0.4 * size, 'upper limit raised');
  assert.ok(lowerInf.y > sign.y + 0.4 * size, 'lower limit lowered');
  // Limits sit clear of the sign's ink.
  const signInk = inkBox(sign);
  // The chosen placement: the upper limit hugs the top hook (a sliver of
  // white) and stands above the sign's top.
  assert.ok(inkBox(upper).minX > signInk.maxX, 'upper limit starts after the sign ink');
  assert.ok(inkBox(upper).minX < signInk.maxX + 0.08 * size, 'upper limit hugs the hook');
  assert.ok(inkBox(upper).minY < signInk.minY, 'upper limit stands above the sign');
  assert.ok(inkBox(lowerMinus).minY > signInk.maxY + 0.03 * size, 'lower limit clears the sign ink');
  // The integrand follows the limits column; the exponent is tight on e.
  const body = texts.find(op => op.text === '𝑒');
  assert.ok(body && body.x > Math.max(upper.x, lowerRight) + 0.2 * size, 'integrand follows the limits');
  const exponent = texts.find(op => op.text === '−' && op.y < sign.y && op.x > body.x);
  assert.ok(exponent, 'exponent present');
  assert.ok(exponent.x - (body.x + advance(body.text, body.size)) <= 0.02 * size, 'exponent tight on e');
  assert.ok(exponent.y < body.y, 'exponent raised');
  assertNoInkOverlap(layoutOf('\\int_{-\\infty}^{\\infty} e^{-x^2}\\,dx'), 'display integral');
});

test('integral \\limits puts limits above and below with the same slant', () => {
  const size = EM;
  const { sign, texts } = limitsFor('\\int\\limits_{0}^{1} x\\,dx');
  assert.ok(Math.abs(sign.size - 1.7 * size) < 0.01, `integral size ${sign.size}`);
  const one = texts.find(op => op.text === '1');
  const zero = texts.find(op => op.text === '0');
  const signCentre = centre(sign);
  assert.ok(centre(one) > signCentre + 0.05 * size, 'upper limit shifted right');
  assert.ok(centre(zero) < signCentre - 0.05 * size, 'lower limit shifted left');
  assert.ok(inkBox(one).maxY < inkBox(sign).minY - 0.05 * size, 'upper limit clears the sign ink');
  assert.ok(inkBox(zero).minY > inkBox(sign).maxY + 0.05 * size, 'lower limit clears the sign ink');
  assertNoInkOverlap(layoutOf('\\int\\limits_{0}^{1} x\\,dx'), 'integral limits');
});

test('display sums, products, unions and lim share the same limit rule', () => {
  const cases = [
    ['\\sum_{i=1}^{n}', '∑'],
    ['\\prod_{k=1}^{n}', '∏'],
    ['\\bigcup_{i=1}^{n}', '⋃'],
    ['\\lim_{x \\to 0}', 'lim'],
  ];
  for (const [latex, signText] of cases) {
    const { sign, texts } = limitsFor(latex);
    const size = EM;
    const others = texts.filter(op => op !== sign);
    const above = others.filter(op => op.y < sign.y - 0.4 * size);
    const below = others.filter(op => op.y > sign.y + 0.3 * size);
    if (signText !== 'lim') assert.ok(above.length >= 1, `${latex}: upper limit above the sign`);
    assert.ok(below.length >= 1, `${latex}: lower limit below the sign`);
    const signCentre = centre(sign);
    if (above.length) assert.ok(Math.abs(groupCentre(above) - signCentre) < 0.2 * size, `${latex}: upper limit centred`);
    assert.ok(Math.abs(groupCentre(below) - signCentre) < 0.2 * size, `${latex}: lower limit centred`);
    assert.ok(sign.size >= size, `${latex}: sign is at least text size (${sign.size})`);
    // Limits are script size, not full size.
    for (const op of [...above, ...below]) assert.ok(op.size <= 0.71 * size, `${latex}: limit script size ${op.size}`);
    assertNoInkOverlap(layoutOf(latex), latex);
  }
  // A sum with a body keeps the fraction to the right of the limit column.
  const withBody = limitsFor('\\sum_{i=1}^{n} \\frac{1}{i^2}');
  const sum = withBody.sign;
  const fractionTop = withBody.texts.find(op => op.text === '1' && op.y < sum.y - 0.3);
  assert.ok(fractionTop && fractionTop.x > sum.x + advance(sum.text, sum.size) * 0.9, 'body follows the sign column');
  assertNoInkOverlap(layoutOf('\\sum_{i=1}^{n} \\frac{1}{i^2}'), 'display sum');
});

test('inline integrals keep script-size limits beside the sign, following its slant', () => {
  const { sign, texts } = limitsFor('\\int_{-\\infty}^{\\infty} e^{-x^2}\\,dx', 'inline');
  const size = EM;
  assert.ok(Math.abs(sign.size - 1.25 * size) < 0.01, `inline integral size ${sign.size}`);
  const infs = texts.filter(op => op.text === '∞').sort((a, b) => a.y - b.y);
  assert.equal(infs.length, 2, 'upper and lower infinity');
  const [upper, lowerInf] = infs;
  // Limits are script size: 58 % of the base (the classic editor's factory value).
  assert.ok(Math.abs(upper.size - 0.58 * size) < 0.01, `inline limit size ${upper.size}`);
  assert.ok(Math.abs(lowerInf.size - 0.58 * size) < 0.01, `inline limit size ${lowerInf.size}`);
  const lowerMinus = texts.find(op => op.text === '−' && op.y > sign.y);
  assert.ok(lowerMinus && lowerMinus.x < lowerInf.x, 'lower limit is −∞');
  const signCentre = centre(sign);
  const lowerCentre = (lowerMinus.x + lowerInf.x + advance(lowerInf.text, lowerInf.size)) / 2;
  assert.ok(centre(upper) > signCentre + 0.15 * size, 'upper limit shifted right');
  assert.ok(lowerCentre < signCentre, 'lower limit shifted left of the sign centre');
  assert.ok(upper.y < sign.y, 'upper limit raised');
  assert.ok(lowerInf.y > sign.y, 'lower limit lowered');
  const signInk = inkBox(sign);
  // Same placement as display integrals: the upper
  // limit hugs the top hook and stands above the sign.
  assert.ok(inkBox(upper).minX > signInk.maxX, 'inline upper limit starts after the sign ink');
  assert.ok(inkBox(upper).minX < signInk.maxX + 0.08 * size, 'inline upper limit hugs the hook');
  assert.ok(inkBox(upper).minY < signInk.minY, 'inline upper limit stands above the sign');
  assert.ok(inkBox(lowerMinus).minY > signInk.maxY + 0.02 * size, 'inline lower limit clears the sign ink');
  assertNoInkOverlap(layoutOf('\\int_{-\\infty}^{\\infty} e^{-x^2}\\,dx', 'inline'), 'inline integral');
});

test('inline symbolic operators use script-size limits beside the sign', () => {
  for (const [latex, signText] of [
    ['\\sum_{i=1}^{n}', '∑'],
    ['\\prod_{k=1}^{n}', '∏'],
    ['\\bigcup_{i=1}^{n}', '⋃'],
    ['\\int_{0}^{1}', '∫'],
  ]) {
    const { sign, texts } = limitsFor(latex, 'inline');
    assert.ok(sign.size > 1.0 * EM, `${latex}: inline sign ${sign.size}`);
    const others = texts.filter(op => op !== sign);
    assert.ok(others.length >= 2, `${latex}: both limits`);
    for (const op of others) assert.ok(op.size <= 0.71 * EM, `${latex}: inline limit size ${op.size}`);
    // The upper limit stays to the right of the sign (beside scripts).
    const upper = others.reduce((a, b) => (a.y < b.y ? a : b));
    assert.ok(upper.x > sign.x + advance(sign.text, sign.size) * 0.5, `${latex}: upper limit beside the sign`);
    assertNoInkOverlap(layoutOf(latex, 'inline'), `${latex} inline`);
  }
});

test('explicit limits and nolimits override the style rule', () => {
  const withLimits = parseLatex('\\int\\limits_{0}^{1} x\\,dx').doc;
  assert.equal(withLimits.children[0].props.limits, 'abovebelow');
  const inlineLimits = layoutOf('\\int\\limits_{0}^{1} x\\,dx', 'inline');
  const sign = glyphs(inlineLimits).find(op => op.text === '∫');
  const one = glyphs(inlineLimits).find(op => op.text === '1');
  assert.ok(one.y < sign.y, '\\limits keeps the upper limit above in inline style');
  const noLimits = parseLatex('\\sum\\nolimits_{i=1}^{n} i').doc;
  assert.equal(noLimits.children[0].props.limits, 'scripts');
  const displayNoLimits = layoutOf('\\sum\\nolimits_{i=1}^{n} i');
  const sumSign = glyphs(displayNoLimits).find(op => op.text === '∑');
  const upperN = glyphs(displayNoLimits).find(op => op.text === '𝑛');
  assert.ok(upperN.x > sumSign.x, '\\nolimits puts the limit to the right');
});

test('limits such as i = 1 and k = 1 are tight (script-level relation spacing)', () => {
  const size = EM;
  const layout = layoutOf('\\sum_{i=1}^{n}');
  const texts = glyphs(layout);
  const i = texts.find(op => op.text === '𝑖');
  const eq = texts.find(op => op.text === '=');
  const one = texts.find(op => op.text === '1');
  assert.ok(i && eq && one, 'limit glyphs');
  const gap1 = eq.x - (i.x + advance(i.text, i.size));
  const gap2 = one.x - (eq.x + advance(eq.text, eq.size));
  assert.ok(gap1 <= 0.01 * size, `i to = gap ${gap1}`);
  assert.ok(gap2 <= 0.01 * size, `= to 1 gap ${gap2}`);
  // Body-level relations keep their normal thick spacing.
  const body = glyphs(layoutOf('a=b'));
  const a = body.find(op => op.text === '𝑎');
  const eqBody = body.find(op => op.text === '=');
  const bodyGap = eqBody.x - (a.x + advance(a.text, a.size));
  assert.ok(bodyGap > 0.15 * size, `body relation gap ${bodyGap}`);
});

test('a display fraction after a sum is full size', () => {
  const layout = layoutOf('\\sum_{i=1}^{n} \\frac{1}{i^2}');
  const texts = glyphs(layout);
  const sign = texts.find(op => op.text === '∑');
  const fractionDigits = texts.filter(op => (op.text === '1' || op.text === '𝑖') && op.x > sign.x + advance(sign.text, sign.size));
  assert.ok(fractionDigits.length >= 2, 'fraction digits present');
  for (const op of fractionDigits) assert.ok(Math.abs(op.size - 1.0) < 0.01, `display fraction size ${op.size}`);
  assert.ok(Math.abs(fractionDigits[0].size - fractionDigits[1].size) < 0.01, 'numerator and denominator match');
});

test('\\lim_{x \\to 0} draws a normal short arrow with tight spacing', () => {
  const layout = layoutOf('\\lim_{x \\to 0}');
  const texts = glyphs(layout);
  const x = texts.find(op => op.text === '𝑥' && op.y > 0.3);
  const zero = texts.find(op => op.text === '0' && op.y > 0.3);
  const arrow = (layout.ops || []).find(op => op.t === 'path' && op.arrowKind === 'rightarrow');
  assert.ok(x && zero && arrow, 'x, arrow and 0 present');
  assert.equal(arrow.arrowKind, 'rightarrow');
  // Arrow box and path stay short and the relation gaps vanish in script style.
  const nums = (String(arrow.d).match(/-?\d+(?:\.\d+)?/g) || []).map(Number);
  const xs = nums.filter((_, idx) => idx % 2 === 0);
  const span = Math.max(...xs) - Math.min(...xs);
  assert.ok(span > 0.4 && span < 0.85, `arrow span ${span}`);
  const arrowX = arrow.x || 0;
  const arrowW = 0.95 * x.size;
  assert.ok(Math.abs(arrowX - (x.x + advance(x.text, x.size))) <= 0.03, 'arrow starts right after x');
  assert.ok(Math.abs(zero.x - (arrowX + arrowW)) <= 0.03, 'zero follows the arrow closely');
  assert.ok(x.y === arrow.y && Math.abs(x.y - zero.y) < 1e-9, 'arrow on the limit baseline');
});

test('operator and relation spacing is even in (\\nabla\\times\\mathbf{F})\\cdot d\\mathbf{S}', () => {
  const layout = layoutOf('(\\nabla\\times\\mathbf{F})\\cdot d\\mathbf{S}');
  const texts = glyphs(layout);
  const byText = t => texts.find(op => op.text === t);
  const nabla = byText('∇'), times = byText('×'), F = byText('𝐅'), cdot = byText('·'), d = byText('𝑑');
  assert.ok(nabla && times && F && cdot && d, 'all symbols present');
  assert.ok(Math.abs(charWidth('·') - 0.282) < 0.001, `middle dot advance ${charWidth('·')}`);
  const gapBeforeTimes = times.x - (nabla.x + advance(nabla.text, nabla.size));
  const gapAfterTimes = F.x - (times.x + advance(times.text, times.size));
  assert.ok(Math.abs(gapBeforeTimes - gapAfterTimes) < 0.01, `even × spacing ${gapBeforeTimes} / ${gapAfterTimes}`);
  const gapBeforeDot = cdot.x - (byText(')').x + advance(')', 1));
  const gapAfterDot = d.x - (cdot.x + advance(cdot.text, cdot.size));
  assert.ok(Math.abs(gapBeforeDot - gapAfterDot) < 0.01, `even · spacing ${gapBeforeDot} / ${gapAfterDot}`);
  assert.ok(Math.abs(gapBeforeTimes - gapBeforeDot) < 0.01, 'same operator spacing before × and ·');
  assertNoInkOverlap(layout, 'del operator');
});

test('a big operator body keeps a balanced group and even binary spacing', () => {
  const src = '\\oint_{C} (\\nabla\\times\\mathbf{F})\\cdot d\\mathbf{S}+\\det(A)';
  const doc = parseLatex(src).doc;
  const nary = doc.children[0];
  assert.equal(nary.template, 'nary');
  assert.deepEqual(nary.slots[0].map(n => n.value ?? n.text), ['(', '∇', '×', 'F', ')']);
  assert.equal(toLatex(doc).replace(/\s+/g, ''), src.replace(/\s+/g, ''));
  const layout = layoutOf(src);
  const texts = glyphs(layout);
  const byText = t => texts.find(op => op.text === t);
  const open = byText('('), nabla = byText('∇'), times = byText('×'), F = byText('𝐅');
  const closes = texts.filter(op => op.text === ')');
  const close = closes.find(op => op.x > F.x);
  assert.ok(open && nabla && times && F && close, 'curl glyphs present');
  assert.equal(closes.length, 2, 'one fence pair around the curl and one around det');
  // Both sides of the cross product carry the medium binary gap: times
  // follows the body of the integral, not the sign.
  const gapBeforeTimes = times.x - (nabla.x + advance(nabla.text, nabla.size));
  const gapAfterTimes = F.x - (times.x + advance(times.text, times.size));
  assert.ok(Math.abs(gapBeforeTimes - gapAfterTimes) < 0.01, `even × spacing ${gapBeforeTimes} / ${gapAfterTimes}`);
  assert.ok(Math.abs(gapBeforeTimes - 4 / 18) < 0.01, `medium binary gap ${gapBeforeTimes}`);
  const inkBeforeTimes = inkBox(times).minX - inkBox(nabla).maxX;
  const inkAfterTimes = inkBox(F).minX - inkBox(times).maxX;
  assert.ok(inkBeforeTimes > 0.3 * EM && inkAfterTimes > 0.3 * EM, '× clears nabla and bold F');
  assert.ok(Math.abs(inkBeforeTimes - inkAfterTimes) < 0.05 * EM, `even × ink ${inkBeforeTimes} / ${inkAfterTimes}`);
  // Both parentheses open from the ink by the same distance.
  const gapOpen = inkBox(nabla).minX - inkBox(open).maxX;
  const gapClose = inkBox(close).minX - inkBox(F).maxX;
  assert.ok(gapOpen >= 0.09 * EM && gapClose >= 0.09 * EM, `parentheses clear the ink ${gapOpen} / ${gapClose}`);
  assert.ok(Math.abs(gapOpen - gapClose) < 0.02 * EM, `even parenthesis spacing ${gapOpen} / ${gapClose}`);
  assertNoInkOverlap(layout, 'curl');
});

test('a saved integral whose body was split at × still spaces operators evenly', () => {
  // A previously saved equation can carry the integral body only up to the
  // first binary operator with the rest of the product outside the template.
  const doc = {
    type: 'math', style: 'display', version: 1,
    children: [
      { type: 'template', template: 'nary', props: { op: '∮', limits: 'auto', integral: true }, slots: [
        [{ type: 'char', value: '(', role: 'open' }, { type: 'char', value: '∇', role: 'symbol' }],
        [{ type: 'char', value: 'C', role: 'variable' }], [], [], [],
      ] },
      { type: 'char', value: '×', role: 'operator' },
      { type: 'char', value: 'F', role: 'vector' },
      { type: 'char', value: ')', role: 'close' },
      { type: 'char', value: '·', role: 'operator' },
      { type: 'char', value: 'd', role: 'variable' },
      { type: 'char', value: 'S', role: 'vector' },
      { type: 'char', value: '+', role: 'operator' },
      { type: 'text', text: 'det', role: 'function' },
      { type: 'char', value: '(', role: 'open' },
      { type: 'char', value: 'A', role: 'variable' },
      { type: 'char', value: ')', role: 'close' },
    ],
  };
  const layout = layoutMath(doc, LAYOUT_OPTIONS);
  const texts = glyphs(layout);
  const byText = t => texts.find(op => op.text === t);
  const open = byText('('), nabla = byText('∇'), times = byText('×'), F = byText('𝐅');
  const close = texts.filter(op => op.text === ')').find(op => op.x > F.x);
  const gapBeforeTimes = times.x - (nabla.x + advance(nabla.text, nabla.size));
  const gapAfterTimes = F.x - (times.x + advance(times.text, times.size));
  assert.ok(Math.abs(gapBeforeTimes - gapAfterTimes) < 0.01, `even × spacing ${gapBeforeTimes} / ${gapAfterTimes}`);
  assert.ok(gapBeforeTimes > 0.2 * EM, `× has medium spacing ${gapBeforeTimes}`);
  assert.ok(inkBox(F).minX - inkBox(times).maxX > 0.3 * EM, 'bold F clears ×');
  const gapOpen = inkBox(nabla).minX - inkBox(open).maxX;
  const gapClose = inkBox(close).minX - inkBox(F).maxX;
  assert.ok(gapOpen >= 0.09 * EM && gapClose >= 0.09 * EM, `parentheses clear the ink ${gapOpen} / ${gapClose}`);
  assertNoInkOverlap(layout, 'saved curl');
});

test('limits above and below a big operator clear its ink by one even gap', () => {
  const size = EM;
  const cases = [
    ['\\sum_{n=1}^{\\infty} \\frac{1}{n^{2}}=\\frac{\\pi^{2}}{6}', '∑'],
    ['\\prod_{k=1}^{n} k=n!', '∏'],
    ['\\bigcup_{i=1}^{n} A_{i}', '⋃'],
    ['\\bigcap_{i=1}^{n} A_{i}', '⋂'],
    ['\\int\\limits_{0}^{1} x\\,dx', '∫'],
    ['\\lim^{n}_{x \\to 0} x', 'lim'],
    ['\\max_{i}^{n} a_i', 'max'],
  ];
  for (const [latex, signText] of cases) {
    const layout = layoutOf(latex);
    const texts = glyphs(layout);
    const sign = texts.find(op => op.text === signText);
    const signInk = inkBox(sign);
    assert.ok(sign && signInk, `${latex}: sign`);
    // Only limits in the sign's own column, not superscripts or fractions in the body.
    const column = texts.filter(op => op !== sign && op.y !== sign.y &&
      op.x + advance(op.text, op.size) > signInk.minX - 0.2 * size && op.x < signInk.maxX + 0.2 * size);
    const above = column.filter(op => op.y < sign.y - 0.3 * size);
    const below = column.filter(op => op.y > sign.y + 0.3 * size);
    assert.ok(above.length >= 1, `${latex}: upper limit in the sign column`);
    assert.ok(below.length >= 1, `${latex}: lower limit in the sign column`);
    const gapAbove = Math.min(...above.map(op => signInk.minY - inkBox(op).maxY));
    const gapBelow = Math.min(...below.map(op => inkBox(op).minY - signInk.maxY));
    assert.ok(Math.abs(gapAbove - 0.25 * size) < 0.015 * size, `${latex}: upper limit gap ${gapAbove}`);
    assert.ok(Math.abs(gapBelow - 0.25 * size) < 0.015 * size, `${latex}: lower limit gap ${gapBelow}`);
    assertNoInkOverlap(layout, latex);
  }
  // The sum with an infinite upper limit keeps the infinity clear of the sign.
  const sumInf = layoutOf('\\sum_{n=1}^{\\infty} \\frac{1}{n^{2}}=\\frac{\\pi^{2}}{6}');
  const st = glyphs(sumInf);
  const sigma = st.find(op => op.text === '∑');
  const inf = st.find(op => op.text === '∞' && op.y < sigma.y);
  assert.ok(sigma && inf, 'sum and upper infinity');
  assert.ok(inkBox(sigma).minY - inkBox(inf).maxY >= 0.24 * size, 'infinity clears the sum ink');
});

test('\\det(A) has no space before "(" and no ink overlap', () => {
  const layout = layoutOf('\\det(A)');
  const texts = glyphs(layout);
  const det = texts.find(op => op.text === 'det');
  const open = texts.find(op => op.text === '(');
  const Aop = texts.find(op => op.text === '𝐴');
  assert.ok(det && open && Aop, 'det ( A present');
  assert.ok(Math.abs(open.x - (det.x + advance(det.text, det.size))) < 1e-6, 'function name attaches to its parenthesis');
  assert.ok(inkBox(Aop).minX > inkBox(open).maxX + 0.02, 'italic A clears the opening parenthesis');
  assertNoInkOverlap(layout, 'det(A)');
  const omml = toOmml(parseLatex('\\det(A)').doc, { display: true });
  assert.ok(omml.includes('<m:func>'), 'function emitted as m:func');
  assert.ok(!omml.includes('<m:nor'), 'function name is not a normal-text run');
  assert.ok(omml.indexOf('det') < omml.indexOf('(') && omml.includes('<m:fName>'), 'function argument follows the name');
});

test('matrix parentheses clear the numbers on both sides', () => {
  const layout = layoutOf('\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}');
  const texts = glyphs(layout);
  const open = texts.find(op => op.text === '(');
  const close = texts.find(op => op.text === ')');
  const one = texts.find(op => op.text === '1');
  const four = texts.find(op => op.text === '4');
  assert.ok(open && close && one && four, 'matrix glyphs');
  assert.ok(inkBox(one).minX - inkBox(open).maxX >= 0.18 * EM, 'left parenthesis clears the number');
  assert.ok(inkBox(close).minX - inkBox(four).maxX >= 0.18 * EM, 'right parenthesis clears the number');
  assertNoInkOverlap(layout, 'pmatrix');
});

test('front scripts and all colliding pairs keep clear of their base ink', () => {
  const front = layoutOf('{}^{a}_{b}X');
  const ft = glyphs(front);
  const a = ft.find(op => op.text === '𝑎');
  const b = ft.find(op => op.text === '𝑏');
  const X = ft.find(op => op.text === '𝑋');
  assert.ok(a && b && X, 'front script glyphs');
  const scriptRight = Math.max(inkBox(a).maxX, inkBox(b).maxX);
  assert.ok(inkBox(X).minX - scriptRight >= 0.06 * EM, `front script clearance ${inkBox(X).minX - scriptRight}`);
  assertNoInkOverlap(front, 'front scripts');

  const cases = [
    ['\\prod_{k=1}^{n} k', 'inline', '∏', '𝑘'],
    ['\\bigcup_{i=1}^{n} A_i = A', 'display', '⋃', '𝐴'],
    ['\\iint (f)', 'display', '∬', '('],
    ['f(x)', 'display', '𝑓', '('],
    ['\\int\\nolimits_0^1', 'display', '∫', '1'],
  ];
  for (const [latex, level, signText, otherText] of cases) {
    const layout = layoutOf(latex, level);
    assertNoInkOverlap(layout, latex);
    const texts = glyphs(layout);
    const sign = texts.find(op => op.text === signText);
    assert.ok(sign, `sign ${signText} in ${latex}`);
    const other = texts.find(op => op.text === otherText && (op === sign || Math.abs(op.x - sign.x) > 1e-6 || op.y !== sign.y));
    assert.ok(other, `partner ${otherText} in ${latex}`);
    const signInk = inkBox(sign);
    const otherInk = inkBox(other);
    const clear = otherInk.minX - signInk.maxX;
    if (otherText !== '1' || level !== 'display') {
      assert.ok(clear >= 0.05 * EM || otherInk.minY > signInk.maxY + 0.02 * EM,
        `${latex}: ${otherText} clears ${signText} (clear ${clear})`);
    }
  }
});

test('\\textstyle and \\displaystyle switches are honoured and round-trip', () => {
  const inlineSum = layoutOf('\\textstyle\\sum_{i=1}^{n} i');
  const inlineSign = glyphs(inlineSum).find(op => op.text === '∑');
  assert.ok(Math.abs(inlineSign.size - 1.05) < 0.01, `textstyle sum size ${inlineSign.size}`);
  const upper = glyphs(inlineSum).find(op => op.text === '𝑛');
  assert.ok(upper.x > inlineSign.x, 'textstyle sum puts limits beside the sign');

  const doc = parseLatex('{\\displaystyle\\sum_{i=1}^{n} i}').doc;
  doc.style = 'inline';
  const displaySum = layoutMath(doc, { ...LAYOUT_OPTIONS, level: 'T' });
  const displaySign = glyphs(displaySum).find(op => op.text === '∑');
  assert.ok(Math.abs(displaySign.size - 1.45) < 0.01, `displaystyle sum size ${displaySign.size}`);
  const displayUpper = glyphs(displaySum).find(op => op.text === '𝑛');
  assert.ok(displayUpper.y < displaySign.y, 'displaystyle sum puts the upper limit above the sign');

  const round = toLatex(parseLatex('\\textstyle\\sum_{i=1}^{n} i').doc);
  assert.ok(round.startsWith('\\textstyle'), round);
  assert.equal(toLatex(parseLatex(round).doc), round, 'style declaration round-trips');
});

test('inline equations keep classic sizes: fractions, sums and integrals as in display', () => {
  // Measured in the classic editor: Format > Inline Equation leaves a fraction at full
  // size, so an inline equation in Word keeps its size after Update.
  for (const latex of ['\\frac{-b\\pm\\sqrt{b^2-4ac}}{2a}', '\\sum_{i=1}^{n} \\frac{1}{i^2}', '\\int_{-\\infty}^{\\infty} e^{-x^2}\\,dx']) {
    const doc = parseLatex(latex).doc;
    const display = renderMathSvg(doc, { fontSize: 24, kind: 'display' });
    const inline = renderMathSvg(doc, { fontSize: 24, kind: 'inline' });
    assert.ok(Math.abs(display.height - inline.height) < 1e-6, `${latex}: display ${display.height} vs inline ${inline.height}`);
    assert.ok(Math.abs(display.width - inline.width) < 1e-6, `${latex}: display ${display.width} vs inline ${inline.width}`);
  }
  const frac = layoutMath(parseLatex('\\frac{a}{b}').doc, { kind: 'inline' });
  assert.equal(frac.display, false);
  assert.equal(frac.inline, true);
  const numerator = glyphs(frac).find(op => op.text === '\u{1D44E}');
  assert.equal(numerator.size, 1, 'the numerator of an inline fraction is full size');
});

test('multi-token symbol sequences such as <-> never break across lines', () => {
  const src = 'a+b+c+d+e+f+g+h+i+j+k+l+m+n+o+p+q+r+s+t+u+v+w+x+y+z<->0';
  const layout = layoutMath(parseLatex(src).doc, { editing: true, fontSize: 32, maxWidth: 6 });
  assert.ok(layout.lineCount > 1, `lines ${layout.lineCount}`);
  const texts = glyphs(layout);
  const lt = texts.find(op => op.base === '<' || op.text === '<');
  const minus = texts.find(op => (op.base === '-' || op.text === '−') && op.x > (lt?.x ?? Infinity) && op.x - lt.x < 1.2);
  const gt = texts.find(op => (op.base === '>' || op.text === '>') && op.x > (lt?.x ?? Infinity));
  assert.ok(lt && minus && gt, 'all three symbol parts drawn');
  assert.ok(Math.abs(lt.y - minus.y) < 1e-9 && Math.abs(minus.y - gt.y) < 1e-9,
    `symbol sequence split across rows: ${lt.y}, ${minus.y}, ${gt.y}`);
  // The same for <=>.
  const src2 = 'a+b+c+d+e+f+g+h+i+j+k+l+m+n+o+p+q+r+s+t+u+v+w+x+y+z<=>0';
  const layout2 = layoutMath(parseLatex(src2).doc, { editing: true, fontSize: 32, maxWidth: 6 });
  const t2 = glyphs(layout2);
  const le = t2.find(op => op.base === '<' || op.text === '<');
  const eq = t2.find(op => op.text === '=' && Math.abs(op.y - (le?.y ?? -99)) < 1e-9);
  const gt2 = t2.find(op => op.base === '>' || op.text === '>');
  assert.ok(le && eq && gt2, '<=> parts drawn on one row');
});

test('every limit/script sheet row is free of ink collisions', () => {
  const rows = [
    '\\int_{-\\infty}^{\\infty} e^{-x^2}\\,dx',
    '\\sum_{i=1}^{n} \\frac{1}{i^2}',
    '\\prod_{k=1}^{n} k = n!',
    '\\bigcup_{i=1}^{n} A_i = A',
    '\\lim_{x \\to 0} \\frac{\\sin x}{x} = 1',
    'X^{a}_{b}',
    '{}^{a}_{b}X',
    '\\tensor{X}{a}{b}{c}{d}',
    '\\overset{a}{X}',
    '\\underset{b}{X}',
    '\\int\\limits_{0}^{1} x\\,dx',
    '\\int\\nolimits_0^1 x\\,dx',
    '\\iint (f)',
    'f(x)',
    '\\det(A)',
    '\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}',
    'e^{-x^2}',
    '(\\nabla\\times\\mathbf{F})\\cdot d\\mathbf{S}',
  ];
  for (const row of rows) {
    for (const level of ['display', 'inline']) {
      assertNoInkOverlap(layoutOf(row, level), `${level} ${row}`);
    }
  }
});
