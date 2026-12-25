import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const metrics = JSON.parse(fs.readFileSync(path.join(ROOT, 'app/data/font-metrics.json'), 'utf8'));

import { setFontMetrics } from '../../app/js/core/metrics.js';
import * as A from '../../app/js/core/ast.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { layoutMath } from '../../app/js/core/layout.js';
import { WysiwygEditor } from '../../app/js/ui/editor.js';
import { installEditorSelection, stepsKey } from '../../app/js/ui/editor-selection.js';
import { installDom, ShimEvent } from './dom-shim.mjs';

setFontMetrics(metrics);
if (typeof globalThis.window === 'undefined') {
  globalThis.window = { addEventListener() {}, removeEventListener() {} };
}
if (typeof globalThis.getComputedStyle !== 'function') {
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => '' });
}

function makeEditor(doc = null) {
  installDom();
  const mount = globalThis.document.createElement('div');
  const editor = new WysiwygEditor(mount, { baseFontSize: 32 });
  const selection = installEditorSelection(editor);
  if (doc) editor.setDoc(doc, { silent: true });
  editor.history.length = 0;
  const press = (key, opts = {}) => {
    const event = new ShimEvent('keydown', { key, bubbles: true, cancelable: true, ...opts });
    mount.dispatchEvent(event);
    return event;
  };
  const type = text => { for (const ch of String(text)) press(ch); };
  return { editor, selection, mount, press, type };
}

const lineText = (doc, row) => {
  const node = doc.children[0];
  return A.toPlainText(node.lines[row]);
};
const lineNode = (lines, opts = {}) => {
  const { align, valign, props, ...rest } = opts;
  return A.normalizeNode({ type: 'lines', lines, align, valign, props: { ...rest, ...(props || {}) } });
};
const twoLines = (lines = [['x', '=', '1'], ['y', '=', '2']], opts = { align: 'at=' }) =>
  A.createMath([lineNode(lines.map(line => line.map(ch => A.char(ch))), opts)]);

test('Enter on an empty equation opens a second empty line box with the caret in it', () => {
  const { editor, press } = makeEditor();
  press('Enter');
  assert.equal(editor.doc.children[0].type, 'lines');
  assert.equal(editor.doc.children[0].lines.length, 2);
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 1 }], offset: 0 });
  // Both empty lines draw a placeholder box while editing, none in finished output.
  const editing = layoutMath(editor.doc, { editing: true, fontSize: 32 });
  assert.equal(editing.ops.filter(o => o.t === 'placeholder').length, 2);
  const finished = layoutMath(editor.doc, { editing: false, fontSize: 32 });
  assert.equal(finished.ops.filter(o => o.t === 'placeholder').length, 0);
  const rows = editing.hits.filter(h => h.path.length === 1).map(h => h.path[0].row);
  assert.ok(rows.includes(0) && rows.includes(1));
});

test('typing x=1, Enter, y=2 produces two lines that stay one equation', () => {
  const { editor, press, type } = makeEditor();
  type('x=1');
  press('Enter');
  type('y=2');
  const node = editor.doc.children[0];
  assert.equal(node.type, 'lines');
  assert.deepEqual(node.lines.map((_, i) => lineText(editor.doc, i)), ['x=1', 'y=2']);
  assert.equal(editor.doc.children.length, 1);
  assert.equal(toLatex(editor.doc), '\\begin{array}{l} x=1 \\\\ y=2 \\end{array}');
  assert.equal(A.toPlainText(editor.doc), 'x=1\ny=2');
  // Saving and reopening is lossless.
  const saved = JSON.parse(JSON.stringify(editor.doc));
  assert.equal(A.canonicalJson(A.normalizeMath(saved)), A.canonicalJson(editor.doc));
  assert.deepEqual(editor.doc.children[0].lines.map(l => l.length), [3, 3]);
  // The LaTeX text comes back as two lines.
  const back = parseLatex(toLatex(editor.doc)).doc;
  assert.equal(back.children[0].type, 'lines');
  assert.deepEqual(back.children[0].lines.map(l => l.length), [3, 3]);
  assert.deepEqual(back.children[0].lines.map((_, i) => A.toPlainText(back.children[0].lines[i])), ['x=1', 'y=2']);
});

test('Enter in the middle of a line splits it at the caret', () => {
  const { editor, press } = makeEditor();
  editor.setDoc(A.createMath([A.char('x'), A.char('='), A.char('1')]), { silent: true });
  editor.cursor = { steps: [], offset: 1 };
  press('Enter');
  const node = editor.doc.children[0];
  assert.equal(node.type, 'lines');
  assert.equal(A.toPlainText(node.lines[0]), 'x');
  assert.equal(A.toPlainText(node.lines[1]), '=1');
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 1 }], offset: 0 });
  editor.undo();
  assert.equal(editor.doc.children[0].type, 'char');
  assert.deepEqual(editor.cursor, { steps: [], offset: 1 });
});

test('Enter inside a template on a line starts a line below that keeps the template whole', () => {
  const { editor, press } = makeEditor();
  editor.setDoc(A.createMath([lineNode([[A.frac([A.char('a')], [A.char('b')])], [A.char('y')]], { align: 'left' })]), { silent: true });
  editor.cursor = { steps: [{ nodeIndex: 0, row: 0 }, { nodeIndex: 0, slot: 0 }], offset: 1 };
  press('Enter');
  const node = editor.doc.children[0];
  assert.deepEqual(node.lines.map(l => l.length), [1, 0, 1]);
  assert.equal(node.lines[0][0].template, 'frac');
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 1 }], offset: 0 });
  assert.equal(toLatex(editor.doc), '\\begin{array}{l} \\frac{a}{b} \\\\ {} \\\\ y \\end{array}');
});

test('Enter at the edge of an existing multi-line node adds an empty line at that edge', () => {
  const { editor, press } = makeEditor(twoLines());
  editor.cursor = { steps: [], offset: 0 };
  press('Enter');
  assert.deepEqual(editor.doc.children[0].lines.map(l => l.length), [0, 3, 3]);
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 0 }], offset: 0 });
  editor.setDoc(twoLines(), { silent: true });
  editor.cursor = { steps: [], offset: 1 };
  press('Enter');
  assert.deepEqual(editor.doc.children[0].lines.map(l => l.length), [3, 3, 0]);
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 2 }], offset: 0 });
});

test('ArrowUp and ArrowDown move between lines and keep the column across a short line', () => {
  const { editor, press } = makeEditor();
  typeInto(editor, press, 'abcd');
  press('Enter');
  typeInto(editor, press, 'e');
  press('Enter');
  typeInto(editor, press, 'fghi');
  assert.equal(editor.doc.children[0].lines.length, 3);
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 2 }], offset: 4 });
  press('ArrowUp');
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 1 }], offset: 1 });
  press('ArrowUp');
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 0 }], offset: 4 });
  press('ArrowUp');
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 0 }], offset: 4 });
  press('ArrowDown');
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 1 }], offset: 1 });
  press('ArrowDown');
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 2 }], offset: 4 });
  press('ArrowDown');
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 2 }], offset: 4 });
});

function typeInto(editor, press, text) {
  for (const ch of String(text)) press(ch);
}

test('ArrowDown inside a template moves through the template before the next line', () => {
  const { editor, press } = makeEditor();
  editor.setDoc(A.createMath([lineNode([[A.frac([A.char('a')], [A.char('b')])], [A.char('y')]], { align: 'left' })]), { silent: true });
  editor.cursor = { steps: [{ nodeIndex: 0, row: 0 }, { nodeIndex: 0, slot: 0 }], offset: 1 };
  press('ArrowDown');
  // Same column in the denominator: just after its character.
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 0 }, { nodeIndex: 0, slot: 1 }], offset: 1 });
  press('ArrowDown');
  assert.equal(editor.cursor.steps[0].row, 1);
  assert.equal(editor.cursor.steps.length, 1);
});

test('ArrowLeft and ArrowRight cross line boundaries in reading order', () => {
  const { editor, press } = makeEditor(twoLines());
  editor.cursor = { steps: [{ nodeIndex: 0, row: 0 }], offset: 3 };
  press('ArrowRight');
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 1 }], offset: 0 });
  press('ArrowRight');
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 1 }], offset: 1 });
  press('ArrowLeft');
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 1 }], offset: 0 });
  press('ArrowLeft');
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 0 }], offset: 3 });
  press('ArrowLeft');
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 0 }], offset: 2 });
});

test('Backspace at the start of a line joins it to the line above and unwraps the last pair', () => {
  const { editor, press } = makeEditor(twoLines());
  editor.cursor = { steps: [{ nodeIndex: 0, row: 1 }], offset: 0 };
  press('Backspace');
  // Two lines became one, so the multi-line node is unwrapped back into the equation.
  assert.equal(editor.doc.children[0].type, 'char');
  assert.equal(toLatex(editor.doc), 'x=1y=2');
  assert.deepEqual(editor.cursor, { steps: [], offset: 3 });
  press('z', { ctrlKey: true });
  assert.equal(editor.doc.children[0].type, 'lines');
  assert.equal(editor.doc.children[0].lines.length, 2);
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 1 }], offset: 0 });
});

test('Backspace joins three lines one at a time and keeps the caret between the joined halves', () => {
  const doc = A.createMath([lineNode([[A.char('a')], [A.char('b')], [A.char('c')]], { align: 'left' })]);
  const { editor, press } = makeEditor(doc);
  editor.cursor = { steps: [{ nodeIndex: 0, row: 2 }], offset: 0 };
  press('Backspace');
  assert.deepEqual(editor.doc.children[0].lines.map(l => A.toPlainText(l)), ['a', 'bc']);
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 1 }], offset: 1 });
  // Backspace now deletes the character before the caret; Home then Backspace joins the lines.
  press('Backspace');
  assert.deepEqual(editor.doc.children[0].lines.map(l => A.toPlainText(l)), ['a', 'c']);
  press('z', { ctrlKey: true });
  press('Home');
  press('Backspace');
  assert.equal(editor.doc.children[0].type, 'char');
  assert.equal(A.toPlainText(editor.doc), 'abc');
  assert.deepEqual(editor.cursor, { steps: [], offset: 1 });
});

test('Backspace at the start of the first line steps before the multi-line node without deleting it', () => {
  const { editor, press } = makeEditor(twoLines());
  editor.cursor = { steps: [{ nodeIndex: 0, row: 0 }], offset: 0 };
  press('Backspace');
  assert.deepEqual(editor.cursor, { steps: [], offset: 0 });
  assert.equal(editor.doc.children[0].type, 'lines');
  assert.equal(toLatex(editor.doc), '\\begin{aligned} x & =1 \\\\ y & =2 \\end{aligned}');
});

test('Delete at the end of a line joins the next line into it', () => {
  const doc = A.createMath([lineNode([[A.char('a')], [A.char('b')], [A.char('c')]], { align: 'left' })]);
  const { editor, press } = makeEditor(doc);
  editor.cursor = { steps: [{ nodeIndex: 0, row: 0 }], offset: 1 };
  press('Delete');
  assert.deepEqual(editor.doc.children[0].lines.map(l => A.toPlainText(l)), ['ab', 'c']);
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 0 }], offset: 1 });
  press('End');
  press('Delete');
  assert.equal(editor.doc.children[0].type, 'char');
  assert.equal(A.toPlainText(editor.doc), 'abc');
  press('z', { ctrlKey: true });
  assert.equal(editor.doc.children[0].type, 'lines');
  assert.deepEqual(editor.doc.children[0].lines.map(l => A.toPlainText(l)), ['ab', 'c']);
});

test('Delete at the end of the last line steps after the multi-line node', () => {
  const { editor, press } = makeEditor(twoLines());
  editor.cursor = { steps: [{ nodeIndex: 0, row: 1 }], offset: 3 };
  press('Delete');
  assert.deepEqual(editor.cursor, { steps: [], offset: 1 });
  assert.equal(editor.doc.children[0].type, 'lines');
  assert.deepEqual(editor.cursor, { steps: [], offset: 1 });
});

test('a click lands on the line under the pointer, including blank margin and empty lines', () => {
  const { editor } = makeEditor(twoLines([['x', '=', '1'], ['y', '=', '2']], { align: 'center' }));
  editor.render();
  const layout = editor.layout;
  const rowContainers = layout.containers.filter(c => c.path.length === 1 && c.path[0].row != null);
  assert.equal(rowContainers.length, 2);
  const byRow = new Map(rowContainers.map(c => [c.path[0].row, c]));
  const row0 = byRow.get(0), row1 = byRow.get(1);
  assert.ok(row0.y + row0.h + row0.d < row1.y, 'line bands are stacked');
  // Inside each line, at its right end.
  const p0 = editor._hitAtPoint({ x: row0.x + row0.w - 0.01, y: row0.y + row0.h * 0.5 });
  const p1 = editor._hitAtPoint({ x: row1.x + row1.w - 0.01, y: row1.y + row1.h * 0.5 });
  assert.deepEqual(p0, { steps: [{ nodeIndex: 0, row: 0 }], offset: 3 });
  assert.deepEqual(p1, { steps: [{ nodeIndex: 0, row: 1 }], offset: 3 });
  // In the blank margin left of a centred short line: still that line, caret at its start.
  const left = editor._hitAtPoint({ x: 0.05, y: row1.y + row1.h * 0.5 });
  assert.deepEqual(left, { steps: [{ nodeIndex: 0, row: 1 }], offset: 0 });
  // Empty line: its placeholder box takes the caret into the empty line.
  const emptyDoc = A.createMath([lineNode([[A.char('x')], []], { align: 'left' })]);
  editor.setDoc(emptyDoc, { silent: true });
  const emptyCont = editor.layout.containers.find(c => c.path.length === 1 && c.path[0].row === 1);
  const hit = editor._hitAtPoint({ x: emptyCont.x + 0.05, y: emptyCont.y + emptyCont.h * 0.5 });
  assert.deepEqual(hit, { steps: [{ nodeIndex: 0, row: 1 }], offset: 0 });
  // Clicking an empty line draws the caret in that line's band.
  editor.cursor = { steps: [{ nodeIndex: 0, row: 0 }], offset: 0 };
  editor.updateCaret();
  const y0 = editor._caretEl.getAttribute('y');
  editor.cursor = hit;
  editor.updateCaret();
  const y1 = editor._caretEl.getAttribute('y');
  assert.notEqual(y0, y1);
});

test('selection, delete and undo span lines', () => {
  const { editor, selection, press } = makeEditor(twoLines([['a', '=', '1'], ['b', '=', '2']], { align: 'left' }));
  editor.cursor = { steps: [{ nodeIndex: 0, row: 0 }], offset: 3 };
  press('ArrowDown', { shiftKey: true });
  assert.ok(selection.hasSelection());
  assert.deepEqual(selection.getNodes().map(n => A.toPlainText(n)), ['b', '=', '2']);
  press('Backspace');
  assert.equal(editor.doc.children[0].type, 'lines');
  assert.equal(A.toPlainText(editor.doc.children[0].lines[0]), 'a=1');
  assert.equal(editor.doc.children[0].lines[1].length, 0);
  press('z', { ctrlKey: true });
  assert.equal(A.toPlainText(editor.doc.children[0].lines[1]), 'b=2');
});

test('a selection across lines copies and pastes as lines', () => {
  const { editor, selection } = makeEditor(twoLines([['a', '=', '1'], ['b', '=', '2']], { align: 'at=' }));
  selection.setSelection({ steps: [{ nodeIndex: 0, row: 0 }], offset: 1 }, { steps: [{ nodeIndex: 0, row: 1 }], offset: 3 });
  const nodes = selection.getNodes();
  assert.equal(nodes.length, 1);
  assert.equal(nodes[0].type, 'lines');
  assert.deepEqual(nodes[0].lines.map(l => A.toPlainText(l)), ['=1', 'b=2']);
  assert.equal(nodes[0].align, 'at=');
  const payload = selection.getPayload();
  const target = makeEditor();
  target.editor.setDoc(A.createMath([]), { silent: true });
  target.editor.smartPaste({ json: JSON.stringify(payload.ast), text: payload.latex });
  assert.equal(target.editor.doc.children[0].type, 'lines');
  assert.deepEqual(target.editor.doc.children[0].lines.map(l => A.toPlainText(l)), ['=1', 'b=2']);
  assert.equal(target.editor.doc.children[0].align, 'at=');
});

test('cut and paste of a multi-line equation through the clipboard events keeps its lines', () => {
  const { editor, selection } = makeEditor(twoLines([['a', '=', '1'], ['b', '=', '2']], { align: 'at=' }));
  const store = new Map();
  const clipboard = {
    setData: (type, value) => store.set(type, String(value)),
    getData: type => store.get(type) || '',
    get types() { return [...store.keys()]; },
  };
  const event = () => ({ clipboardData: clipboard, preventDefault() {} });
  selection.selectAll();
  editor._handleCut(event());
  assert.equal(editor.doc.children.length, 0);
  editor._handlePaste(event());
  assert.equal(editor.doc.children[0].type, 'lines');
  assert.equal(editor.doc.children[0].align, 'at=');
  assert.deepEqual(editor.doc.children[0].lines.map(l => A.toPlainText(l)), ['a=1', 'b=2']);
  // The whole equation copies through the plain editor copy event too.
  const target = makeEditor();
  editor._handleCopy(event());
  target.editor._handlePaste(event());
  assert.equal(target.editor.doc.children[0].type, 'lines');
  assert.equal(target.editor.doc.children[0].align, 'at=');
  assert.deepEqual(target.editor.doc.children[0].lines.map(l => A.toPlainText(l)), ['a=1', 'b=2']);
});

test('Select All deletes the whole multi-line equation in one step and undo restores it', () => {
  const { editor, selection, press } = makeEditor(twoLines());
  press('a', { ctrlKey: true });
  assert.ok(selection.hasSelection());
  const nodes = selection.getNodes();
  assert.equal(nodes.length, 1);
  assert.equal(nodes[0].type, 'lines');
  press('Backspace');
  assert.equal(editor.doc.children.length, 0);
  press('z', { ctrlKey: true });
  assert.equal(editor.doc.children[0].type, 'lines');
  assert.equal(editor.doc.children[0].lines.length, 2);
});

test('pasting lines inside a line inserts them below that line', () => {
  const { editor } = makeEditor(twoLines());
  editor.cursor = { steps: [{ nodeIndex: 0, row: 0 }], offset: 3 };
  editor.insertNodes([lineNode([[A.char('p')], [A.char('q')]], { align: 'right' })]);
  const node = editor.doc.children[0];
  assert.deepEqual(node.lines.map(l => A.toPlainText(l)), ['x=1', 'p', 'q', 'y=2']);
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 1 }], offset: 0 });
  editor.undo();
  assert.deepEqual(editor.doc.children[0].lines.map(l => A.toPlainText(l)), ['x=1', 'y=2']);
});

test('Tab moves through the empty containers of each line in order', () => {
  const { editor } = makeEditor(twoLines([['x'], ['y']], { align: 'left' }));
  editor.cursor = { steps: [], offset: 0 };
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 0 }], offset: 0 });
  assert.equal(editor.moveTab(1), true);
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 1 }], offset: 0 });
  assert.equal(editor.moveTab(-1), true);
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, row: 0 }], offset: 1 });
});

test('the alignment command changes the multi-line node and undo restores it', () => {
  const { editor, press } = makeEditor(twoLines());
  assert.equal(editor.applyAlignment('align-center'), true);
  assert.equal(editor.doc.children[0].align, 'center');
  assert.equal(toLatex(editor.doc), '\\begin{gathered} x=1 \\\\ y=2 \\end{gathered}');
  assert.equal(editor.applyAlignment('align-at-bottom'), true);
  assert.equal(editor.doc.children[0].valign, 'bottom');
  press('z', { ctrlKey: true });
  assert.equal(editor.doc.children[0].valign, 'center');
  press('z', { ctrlKey: true });
  assert.equal(editor.doc.children[0].align, 'at=');
  // Line contents are untouched by every alignment change.
  assert.deepEqual(editor.doc.children[0].lines.map(l => l.length), [3, 3]);
});

test('Format alignment shortcuts change the multi-line node with undo history', () => {
  const { editor, press } = makeEditor(twoLines());
  press('l', { ctrlKey: true, shiftKey: true });
  assert.equal(editor.doc.children[0].align, 'left');
  press('j', { ctrlKey: true, shiftKey: true });
  assert.equal(editor.doc.children[0].align, 'center');
  press('r', { ctrlKey: true, shiftKey: true });
  assert.equal(editor.doc.children[0].align, 'right');
  press('z', { ctrlKey: true });
  assert.equal(editor.doc.children[0].align, 'center');
  assert.deepEqual(editor.doc.children[0].lines.map(l => l.length), [3, 3]);
});

test('LaTeX input with aligned and gathered builds editable lines', () => {
  const { editor } = makeEditor();
  editor.setLatex('\\begin{aligned} x + y &= 1 \\\\ x - y &= 2 \\end{aligned}');
  let node = editor.doc.children[0];
  assert.equal(node.type, 'lines');
  assert.equal(node.align, 'at=');
  assert.deepEqual(node.lines.map(l => A.toPlainText(l)), ['x+y=1', 'x-y=2']);
  assert.equal(toLatex(editor.doc), '\\begin{aligned} x+y & =1 \\\\ x-y & =2 \\end{aligned}');
  editor.setLatex('\\begin{aligned} 3&.14 \\\\ 12&.5 \\end{aligned}');
  node = editor.doc.children[0];
  assert.equal(node.type, 'lines');
  assert.equal(node.align, 'at.');
  assert.deepEqual(node.lines.map(l => A.toPlainText(l)), ['3.14', '12.5']);
  editor.setLatex('\\begin{gathered} a \\\\ b \\end{gathered}');
  assert.equal(editor.doc.children[0].align, 'center');
  editor.setLatex('\\begin{array}{r} a \\\\ b \\end{array}');
  assert.equal(editor.doc.children[0].align, 'right');
  // Applying the LaTeX text again keeps the same lines.
  editor.setFromLatex(toLatex(editor.doc));
  assert.equal(editor.doc.children[0].type, 'lines');
  assert.equal(toLatex(editor.doc), '\\begin{array}{r} a \\\\ b \\end{array}');
});

test('pasting aligned LaTeX into the editor inserts a multi-line node', () => {
  const { editor } = makeEditor();
  editor.smartPaste({ text: '\\begin{aligned} x &= 2 \\\\ y &= 3 \\end{aligned}', json: '', html: '' });
  const node = editor.doc.children[0];
  assert.equal(node.type, 'lines');
  assert.deepEqual(node.lines.map(l => A.toPlainText(l)), ['x=2', 'y=3']);
});

test('editing a line after reopening a saved multi-line equation works', () => {
  const saved = JSON.parse(JSON.stringify(twoLines()));
  const reopened = A.normalizeMath(saved);
  const { editor, press } = makeEditor(reopened);
  editor.cursor = { steps: [{ nodeIndex: 0, row: 1 }], offset: 3 };
  press('Enter');
  typeInto(editor, press, 'z=3');
  assert.equal(editor.doc.children[0].lines.length, 3);
  assert.deepEqual(editor.doc.children[0].lines.map(l => A.toPlainText(l)), ['x=1', 'y=2', 'z=3']);
  assert.equal(A.canonicalJson(A.normalizeMath(JSON.parse(JSON.stringify(editor.doc)))), A.canonicalJson(editor.doc));
});

test('lines node validation and container paths are consistent', () => {
  const doc = A.createMath([lineNode([[A.char('a')], [A.char('b')]], { align: 'right', valign: 'top', env: 'array' })]);
  assert.equal(A.validateAst(doc).ok, true);
  const containers = A.editableContainers(doc);
  const lineContainers = containers.filter(c => c.path.length === 1 && c.path[0].row != null && c.path[0].col == null && c.path[0].slot == null);
  assert.deepEqual(lineContainers.map(c => stepsKey(c.path)), ['0r0', '0r1']);
  assert.equal(A.resolveContainer(doc, lineContainers[1].path).length, 1);
  const normalized = A.normalizeNode({ type: 'lines', lines: [[A.char('a')]], align: 'bogus', valign: 'bogus' });
  assert.equal(normalized.align, 'left');
  assert.equal(normalized.valign, 'center');
  assert.equal(A.validateAst(A.createMath([normalized])).ok, true);
});
