// Template choices insert only what they name, as in the classic editor: a superscript
// choice gives an exponent box (on the character before the cursor), a
// matrix comes without brackets and sits centred on the line, an arrow
// shows only the label boxes its choice offers.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { setFontMetrics } from '../../app/js/core/metrics.js';
import * as A from '../../app/js/core/ast.js';
import { toLatex, parseLatex } from '../../app/js/core/latex.js';
import { toMathML } from '../../app/js/core/mathml.js';
import { layoutMath } from '../../app/js/core/layout.js';
import { WysiwygEditor } from '../../app/js/ui/editor.js';
import { installDom } from './dom-shim.mjs';
import * as MT from '../../app/js/ui/classic-toolbar-templates.js';
import { itemStates, shortcutLabel, CONTEXT_ITEMS } from '../../app/js/ui/editor-context-menu.js';
import { installEditorSelection } from '../../app/js/ui/editor-selection.js';

const here = path.dirname(fileURLToPath(import.meta.url));
setFontMetrics(JSON.parse(fs.readFileSync(path.join(here, '../../app/data/font-metrics.json'), 'utf8')));
if (typeof globalThis.window === 'undefined') {
  globalThis.window = { addEventListener() {}, removeEventListener() {} };
}
if (typeof globalThis.getComputedStyle !== 'function') {
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => '' });
}

const norm = s => s.replace(/\s+/g, '');
const freshEditor = () => {
  installDom();
  return new WysiwygEditor(globalThis.document.createElement('div'), { baseFontSize: 32 });
};
const placeholders = layout => layout.ops.filter(op => op.t === 'placeholder');

test('superscript choice puts an exponent box on the number before the cursor', () => {
  const editor = freshEditor();
  editor.insertText('2');
  MT.insertTemplateChoice(editor, 'sup');
  assert.equal(editor.doc.children.length, 1);
  const node = editor.doc.children[0];
  assert.equal(node.template, 'scripts');
  assert.deepEqual(node.slots[0].map(n => n.value), ['2']);
  editor.insertText('3');
  assert.equal(norm(toLatex(editor.doc)), norm('2^{3}'));
});

test('subscript then superscript choices join on the same base', () => {
  const editor = freshEditor();
  editor.insertText('x');
  MT.insertTemplateChoice(editor, 'sub');
  editor.insertText('i');
  editor.cursor = { steps: [], offset: 1 };
  MT.insertTemplateChoice(editor, 'sup');
  editor.insertText('2');
  assert.equal(editor.doc.children.length, 1);
  assert.equal(norm(toLatex(editor.doc)), norm('x_{i}^{2}'));
});

test('a script choice with nothing before it gives only the script box', () => {
  const editor = freshEditor();
  MT.insertTemplateChoice(editor, 'sup');
  const node = editor.doc.children[0];
  assert.equal(node.props.noBase, true);
  assert.deepEqual(editor.cursor.steps, [{ nodeIndex: 0, slot: 2 }]);
  // One box is drawn: the exponent, not an empty base beside it.
  const layout = layoutMath(editor.doc, { fontSize: 32, editing: true });
  assert.equal(placeholders(layout).length, 1);
  // The base cannot be reached with the arrow keys or Tab.
  const reachable = A.editableContainers(editor.doc).map(c => JSON.stringify(c.path));
  assert.ok(!reachable.includes(JSON.stringify([{ nodeIndex: 0, slot: 0 }])), reachable.join(' '));
  editor.insertText('n');
  assert.equal(norm(toLatex(editor.doc)), norm('^{n}'));
});

test('scripts before the base insert only their boxes', () => {
  const editor = freshEditor();
  MT.insertTemplateChoice(editor, 'presubsup');
  const node = editor.doc.children[0];
  assert.equal(node.props.noBase, true);
  const layout = layoutMath(editor.doc, { fontSize: 32, editing: true });
  const boxes = placeholders(layout);
  assert.equal(boxes.length, 2);
  // Both boxes have room: a character typed after them does not overlap.
  assert.ok(layout.w >= Math.max(...boxes.map(b => b.x + b.w)) - 1e-9, `${layout.w}`);
});

test('an empty exponent box takes its width, so what follows does not overlap it', () => {
  const editor = freshEditor();
  editor.insertText('x');
  MT.insertTemplateChoice(editor, 'sup');
  const layout = layoutMath(editor.doc, { fontSize: 32, editing: true });
  const [box] = placeholders(layout);
  assert.ok(layout.w >= box.x + box.w - 1e-9, `${layout.w} < ${box.x + box.w}`);
});

test('a matrix is centred on the maths axis', () => {
  const doc = parseLatex(String.raw`x\begin{matrix} a & b \\ c & d \\ e & f \\ g & h \end{matrix}`).doc;
  const layout = layoutMath(doc, { fontSize: 32 });
  // Centred on the axis: about as much of it above the line as below,
  // shifted up by the axis height (before, the first row sat on the baseline
  // and the rest hung below).
  const middle = (layout.d - layout.h) / 2;
  assert.ok(middle < 0, `the matrix middle is above the baseline (${middle})`);
  // Layout units are em; the axis height is 0.258 em (MATH AxisHeight
  // fallback), and the x before the matrix does not reach its top or bottom.
  assert.ok(Math.abs(middle + 0.258) < 0.05, `middle ${middle}`);
});

test('a matrix with Format > Matrix > Top keeps that placement', () => {
  const doc = parseLatex(String.raw`\begin{matrix} a \\ b \\ c \end{matrix}`).doc;
  doc.children[0].props.vAlign = 'top';
  const top = layoutMath(doc, { fontSize: 32 });
  delete doc.children[0].props.vAlign;
  const centred = layoutMath(doc, { fontSize: 32 });
  assert.notEqual(Math.round(top.h), Math.round(centred.h));
});

test('labelled arrows draw only the label boxes their choice offers', () => {
  const count = id => {
    const editor = freshEditor();
    MT.insertTemplateChoice(editor, id);
    return { editor, boxes: placeholders(layoutMath(editor.doc, { fontSize: 32, editing: true })).length };
  };
  assert.equal(count('arrow-right-above').boxes, 1);
  assert.equal(count('arrow-right-below').boxes, 1);
  assert.equal(count('arrow-right').boxes, 2);
  const below = count('arrow-right-below').editor;
  assert.deepEqual(below.cursor.steps, [{ nodeIndex: 0, slot: 1 }]);
  below.insertText('Δ');
  assert.ok(norm(toLatex(below.doc)).includes('[\\Delta]{}'), toLatex(below.doc));
  const reachable = A.editableContainers(count('arrow-right-above').editor.doc).map(c => JSON.stringify(c.path));
  assert.ok(!reachable.includes(JSON.stringify([{ nodeIndex: 0, slot: 1 }])));
});

// Delete and Backspace as measured in the classic editor: a character next to the
// cursor is deleted; a structure is selected by the first press and deleted
// by the next; Delete before x² removes the x and keeps the exponent;
// Backspace after x² then Backspace again removes the exponent and keeps x;
// Delete at the end of a box does nothing.
const selectingEditor = latex => {
  const editor = freshEditor();
  installEditorSelection(editor);
  editor.setDoc(parseLatex(latex).doc);
  return editor;
};

test('Delete removes the next character', () => {
  const editor = selectingEditor('123+45');
  editor.cursor = { steps: [], offset: 0 };
  editor.deleteForward();
  assert.equal(norm(toLatex(editor.doc)), '23+45');
});

test('Delete before x² removes the x and keeps the exponent, then selects it', () => {
  const editor = selectingEditor('x^{2}+5');
  editor.cursor = { steps: [], offset: 0 };
  editor.deleteForward();
  assert.equal(norm(toLatex(editor.doc)), '^{2}+5');
  assert.equal(editor.hasSelection(), false);
  editor.deleteForward();
  assert.equal(editor.hasSelection(), true, 'the exponent is selected first');
  assert.equal(norm(toLatex(editor.doc)), '^{2}+5');
  editor.deleteSelection();
  assert.equal(norm(toLatex(editor.doc)), '+5');
});

test('Delete before a fraction selects it first instead of deleting it', () => {
  const editor = selectingEditor('\\frac{1}{2}+3');
  editor.cursor = { steps: [], offset: 0 };
  editor.deleteForward();
  assert.equal(editor.hasSelection(), true);
  assert.equal(norm(toLatex(editor.doc)), norm('\\frac{1}{2}+3'));
  editor.deleteSelection();
  assert.equal(norm(toLatex(editor.doc)), '+3');
});

test('Backspace after x² selects it; the next Backspace removes the exponent and keeps x', () => {
  const editor = selectingEditor('5+y^{3}');
  editor.cursor = { steps: [], offset: editor.doc.children.length };
  editor.deleteBackward();
  assert.equal(editor.hasSelection(), true);
  editor.deleteSelection();
  assert.equal(norm(toLatex(editor.doc)), '5+y');
});

test('Backspace at the start of a box selects its structure', () => {
  const editor = selectingEditor('\\frac{1}{2}');
  editor.cursor = { steps: [{ nodeIndex: 0, slot: 1 }], offset: 0 };
  editor.deleteBackward();
  assert.equal(editor.hasSelection(), true);
  assert.equal(norm(toLatex(editor.doc)), norm('\\frac{1}{2}'));
});

test('Delete at the end of a box does nothing', () => {
  const editor = selectingEditor('\\frac{1}{2}+3');
  editor.cursor = { steps: [{ nodeIndex: 0, slot: 0 }], offset: 1 };
  editor.deleteForward();
  assert.equal(norm(toLatex(editor.doc)), norm('\\frac{1}{2}+3'));
  assert.equal(editor.hasSelection(), false);
});

test('Backspace in an empty exponent removes only the exponent box, never the base', () => {
  const editor = selectingEditor('a+x');
  editor.cursor = { steps: [], offset: 3 };
  editor.startScript('sup');
  assert.equal(editor.doc.children[2].template, 'scripts');
  editor.deleteBackward();
  assert.equal(norm(toLatex(editor.doc)), 'a+x');
  assert.equal(editor.hasSelection(), false);
  assert.deepEqual(editor.cursor, { steps: [], offset: 3 });
});

test('Backspace at the start of a filled exponent selects it; the next removes it and keeps the base', () => {
  const editor = selectingEditor('a+x^{23}');
  editor.cursor = { steps: [{ nodeIndex: 2, slot: 2 }], offset: 0 };
  editor.deleteBackward();
  assert.equal(editor.hasSelection(), true);
  assert.equal(norm(toLatex(editor.doc)), norm('a+x^{23}'));
  editor.deleteSelection();
  assert.equal(norm(toLatex(editor.doc)), 'a+x');
});

test('Backspace right after x² acts on the exponent, not the base', () => {
  const editor = selectingEditor('x^{2}');
  editor.cursor = { steps: [], offset: 1 };
  editor.deleteBackward();
  editor.deleteSelection();
  assert.equal(norm(toLatex(editor.doc)), 'x');
});

test('Delete between x and its subscript selects the subscript, then removes it', () => {
  const editor = selectingEditor('x_{i}+1');
  editor.cursor = { steps: [{ nodeIndex: 0, slot: 0 }], offset: 1 };
  editor.deleteForward();
  assert.equal(editor.hasSelection(), true);
  editor.deleteSelection();
  assert.equal(norm(toLatex(editor.doc)), 'x+1');
});

test('Delete inside an exponent deletes its characters one by one', () => {
  const editor = selectingEditor('x^{23}');
  editor.cursor = { steps: [{ nodeIndex: 0, slot: 2 }], offset: 0 };
  editor.deleteForward();
  assert.equal(norm(toLatex(editor.doc)), 'x^{3}');
  editor.deleteForward();
  editor.deleteForward();
  assert.ok(norm(toLatex(editor.doc)).startsWith('x'), toLatex(editor.doc));
});

test('Backspace at the start of the base acts on what comes before x²', () => {
  const editor = selectingEditor('a+x^{2}');
  editor.cursor = { steps: [{ nodeIndex: 2, slot: 0 }], offset: 0 };
  editor.deleteBackward();
  assert.equal(norm(toLatex(editor.doc)), 'ax^{2}');
});

test('a brace chosen without a label has no label box', () => {
  for (const [id, boxes] of [['overbrace-nolabel', 1], ['underbrace-nolabel', 1], ['overbrace', 2]]) {
    const editor = freshEditor();
    MT.insertTemplateChoice(editor, id);
    assert.equal(placeholders(layoutMath(editor.doc, { fontSize: 32, editing: true })).length, boxes, id);
  }
});

test('the cursor is an L sized to its box: a short bar in a superscript, a line under the box', () => {
  const editor = freshEditor();
  editor.setDoc(parseLatex('a+x^{2}').doc);
  const measure = () => ({
    bar: Number(editor._caretEl.getAttribute('height')),
    lineW: Number(editor._caretBaseEl.getAttribute('width')),
    lineY: Number(editor._caretBaseEl.getAttribute('y')),
    barBottom: Number(editor._caretEl.getAttribute('y')) + Number(editor._caretEl.getAttribute('height')),
    shown: editor._caretBaseEl.style.display !== 'none',
  });
  editor.cursor = { steps: [], offset: 0 };
  editor.updateCaret();
  const base = measure();
  editor.cursor = { steps: [{ nodeIndex: 2, slot: 2 }], offset: 0 };
  editor.updateCaret();
  const sup = measure();
  // No line under the whole equation; the L appears in an inner box.
  assert.equal(base.shown, false);
  assert.equal(sup.shown, true);
  assert.ok(sup.bar < base.bar * 0.8, `superscript bar ${sup.bar} vs base ${base.bar}`);
  const supBox = editor.layout.containers.find(c => JSON.stringify(c.path) === JSON.stringify([{ nodeIndex: 2, slot: 2 }]));
  assert.ok(Math.abs(sup.lineW - supBox.w * 32) < 1, `line ${sup.lineW} under a box ${supBox.w * 32} wide`);
  // The line sits at the foot of the bar (the corner of the L).
  assert.ok(Math.abs(sup.lineY + Number(editor._caretBaseEl.getAttribute('height')) - sup.barBottom) < 1e-6);
  // The stroke is thin.
  assert.ok(Number(editor._caretEl.getAttribute('width')) <= 32 * 0.035 + 1e-9);
});

test('in an empty box the cursor fits the dashed box exactly', () => {
  const editor = freshEditor();
  editor.insertText('x');
  editor.startScript('sup');
  editor.updateCaret();
  const L = editor.layout;
  const [ph] = placeholders(L);
  const pad = 0.35, S = 32;
  const barY = Number(editor._caretEl.getAttribute('y'));
  const barH = Number(editor._caretEl.getAttribute('height'));
  const boxY = (ph.y + L.h + pad) * S;
  const boxH = ph.h * S;
  assert.ok(Math.abs(barY - boxY) < 0.5, `bar top ${barY} vs box top ${boxY}`);
  assert.ok(Math.abs(barH - boxH) < 0.5, `bar height ${barH} vs box height ${boxH}`);
  assert.ok(Math.abs(Number(editor._caretBaseEl.getAttribute('width')) - ph.w * S) < 0.5);
});

test('empty matrix boxes are centred between the brackets, with equal gaps on both sides', () => {
  for (const latex of [String.raw`\left( \begin{matrix} & & & \\ & & & \\ & & & \\ & & & \end{matrix} \right)`,
    String.raw`\left( \begin{matrix} & \\ & \end{matrix} \right)`]) {
    const doc = parseLatex(latex).doc;
    const layout = layoutMath(doc, { fontSize: 32, editing: true });
    const boxes = placeholders(layout);
    assert.ok(boxes.length >= 4, latex);
    const left = Math.min(...boxes.map(b => b.x));
    const right = Math.max(...boxes.map(b => b.x + b.w));
    const gapLeft = left;
    const gapRight = layout.w - right;
    assert.ok(Math.abs(gapLeft - gapRight) < 1e-6, `left gap ${gapLeft} vs right gap ${gapRight}`);
    assert.ok(gapRight > 0.25, `right bracket keeps clear of the boxes: ${gapRight}`);
  }
});

test('typed brackets go to MathML as plain characters; fences and matrix brackets stretch', () => {
  const mml = toMathML(parseLatex(String.raw`f(x)\begin{pmatrix} a \\ b \end{pmatrix}\left[ y \right]`).doc);
  const typed = mml.match(/<mo[^>]*>\(<\/mo><mi>x<\/mi><mo[^>]*>\)<\/mo>/);
  assert.ok(typed, mml);
  assert.ok(!/stretchy="true"/.test(typed[0]) && !/fence="true"/.test(typed[0]), typed[0]);
  assert.equal((mml.match(/stretchy="true"/g) || []).length, 4, 'matrix ( ) and fence [ ] stretch');
});

test('the finished picture of an equation with empty boxes draws no placeholder boxes', async () => {
  const { renderEquationMetrics } = await import('../../app/js/core/equation-object.js');
  const doc = parseLatex(String.raw`x\left( \begin{matrix} & \\ & \end{matrix} \right)`).doc;
  const rendered = renderEquationMetrics(doc, { fontSize: 12 });
  const svg = rendered.svg || rendered.render?.svg || JSON.stringify(rendered);
  assert.ok(!/eqe-placeholder-rect/.test(svg), 'no placeholder boxes in the picture');
});

test('the space before an integral\'s body is the same whatever its limits', () => {
  const firstF = latex => {
    const L = layoutMath(parseLatex(latex).doc, { editing: false });
    const texts = L.ops.filter(o => o.t === 'text');
    const f = texts.find(o => o.text === '𝑓' || o.text === 'f');
    // Right edge of everything before the body (sign and limits).
    const before = L.ops.filter(o => o.t === 'text' && o.x < f.x);
    return { f: f.x, texts: before };
  };
  const gaps = [];
  for (const latex of [String.raw`\int_0^1 f(x)`, String.raw`\int_{a}^{b} f(x)`, String.raw`\int_{0}^{2\pi} f(x)`, String.raw`\int_{-\infty}^{\infty} f(x)`]) {
    const L = layoutMath(parseLatex(latex).doc, { editing: false });
    const nary = L.ops.filter(o => o.t === 'text');
    const f = nary.find(o => o.text === '𝑓' || o.text === 'f');
    const sup = layoutMath(parseLatex(latex.match(/\^\{?([^}\s]+)\}?/)[1]).doc, { editing: false, level: 'S' });
    gaps.push({ latex, fx: f.x, nary });
  }
  // The body starts 0.16 em after the furthest-right part of the integral,
  // so f moves only by the difference in limit widths, never by the lower
  // limit's width (which sits under the sign).
  const wide = layoutMath(parseLatex(String.raw`\int_{-\infty}^{1} f(x)`).doc, { editing: false });
  const narrow = layoutMath(parseLatex(String.raw`\int_{0}^{1} f(x)`).doc, { editing: false });
  const fOf = L => L.ops.find(o => o.t === 'text' && (o.text === '𝑓' || o.text === 'f'));
  const oneOf = L => L.ops.find(o => o.t === 'text' && o.text === '1');
  // Same upper limit: the gap from the 1 to the f is identical.
  const gapWide = fOf(wide).x - oneOf(wide).x;
  const gapNarrow = fOf(narrow).x - oneOf(narrow).x;
  assert.ok(Math.abs(gapWide - gapNarrow) < 1e-6, `${gapWide} vs ${gapNarrow}`);
  // The upper limit sits in front of the sign's top hook.
  const signOp = narrow.ops.find(o => o.t === 'text' && /∫/.test(o.text));
  assert.ok(oneOf(narrow).x > signOp.x + 1.0, `upper limit x ${oneOf(narrow).x}`);
});

test('right-click menu has the classic editor\'s commands with the keyboard shortcuts', () => {
  assert.deepEqual(CONTEXT_ITEMS.map(i => i.id), ['cut', 'copy', 'paste', 'clear', 'separator', 'selectAll']);
  assert.equal(shortcutLabel(CONTEXT_ITEMS[1]), 'Ctrl+C');
  assert.equal(shortcutLabel(CONTEXT_ITEMS[1], true), '⌘C');
  assert.deepEqual(itemStates({ hasContent: true }), { cut: true, copy: true, paste: true, clear: true, selectAll: true });
  assert.deepEqual(itemStates({ hasContent: false }), { cut: false, copy: false, paste: true, clear: false, selectAll: false });
  assert.deepEqual(itemStates({ hasContent: true, readOnly: true }), { cut: false, copy: true, paste: false, clear: false, selectAll: true });
});
