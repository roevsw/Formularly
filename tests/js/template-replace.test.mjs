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
import { replaceTemplateNode, canReplaceTemplate } from '../../app/js/core/template-replace.js';
import { WysiwygEditor } from '../../app/js/ui/editor.js';
import { installEditorSelection } from '../../app/js/ui/editor-selection.js';
import { installDom } from './dom-shim.mjs';

setFontMetrics(metrics);
if (typeof globalThis.window === 'undefined') {
  globalThis.window = { addEventListener() {}, removeEventListener() {} };
}
if (typeof globalThis.getComputedStyle !== 'function') {
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => '' });
}

test('replacing an integral keeps its typed limits and body', () => {
  const old = parseLatex('\\int_{0}^{1} x\\,dx').doc.children[0];
  assert.ok(canReplaceTemplate(old));
  const aboveBelow = { id: 'int-def-abovebelow', template: 'nary', props: { op: '∫', limits: 'abovebelow', integral: true, hasSub: true, hasSup: true }, slots: 4 };
  const next = replaceTemplateNode(old, aboveBelow);
  assert.equal(next.props.limits, 'abovebelow');
  assert.equal(A.toPlainText(next.slots[0]), 'x dx');
  assert.equal(A.toPlainText(next.slots[1]), '0');
  assert.equal(A.toPlainText(next.slots[2]), '1');
  // Replacing a sum with an integral choice keeps the sum's limits as well,
  // and a chosen template without a limit box gains one for the typed limit.
  const sum = parseLatex('\\sum\\nolimits_{k=1}^{n} a_k').doc.children[0];
  const bareInt = { template: 'nary', props: { op: '∫', limits: 'scripts', integral: true }, slots: 4 };
  const replaced = replaceTemplateNode(sum, bareInt);
  assert.equal(replaced.props.op, '∫');
  assert.equal(replaced.props.hasSub, true);
  assert.equal(replaced.props.hasSup, true);
  assert.equal(A.toPlainText(replaced.slots[1]), 'k=1');
  assert.equal(A.toPlainText(replaced.slots[2]), 'n');
});

test('fractions, fences, decorations, arrows, roots and scripts remap their boxes', () => {
  const frac = parseLatex('\\frac{a+b}{c-d}').doc.children[0];
  const mixed = A.template('mixed', [[A.char('1')], [], []], {});
  const asMixed = replaceTemplateNode(frac, mixed);
  assert.equal(A.toPlainText(asMixed.slots[1]), 'a+b');
  assert.equal(A.toPlainText(asMixed.slots[2]), 'c-d');

  const fence = parseLatex('\\left(a+b\\right)').doc.children[0];
  const brace = A.template('fence', [[]], { left: '{', right: '}' });
  assert.equal(A.toPlainText(replaceTemplateNode(fence, brace).slots[0]), 'a+b');

  const hat = parseLatex('\\hat{x}').doc.children[0];
  const box = A.template('box', [[]], { shape: 'rect' });
  assert.equal(A.toPlainText(replaceTemplateNode(hat, box).slots[0]), 'x');

  const arrow = parseLatex('\\xrightarrow{a}').doc.children[0];
  const both = A.template('arrow', [[], []], { kind: 'rightarrow', hasAbove: true, hasBelow: true });
  const arrowOut = replaceTemplateNode(arrow, both);
  assert.equal(A.toPlainText(arrowOut.slots[0]), 'a');
  assert.equal(arrowOut.props.hasBelow, true);

  const root = parseLatex('\\sqrt[3]{x+1}').doc.children[0];
  const plainRoot = A.template('root', [[]], {});
  const rootOut = replaceTemplateNode(root, plainRoot);
  assert.equal(A.toPlainText(rootOut.slots[0]), 'x+1');

  const scripts = parseLatex('x_{i}^{2}').doc.children[0];
  const tensor = A.template('scripts', [[], [], [], [], []], { tensor: true });
  const scriptOut = replaceTemplateNode(scripts, tensor);
  assert.equal(A.toPlainText(scriptOut.slots[0]), 'x');
  assert.equal(A.toPlainText(scriptOut.slots[3]), 'i');
  assert.equal(A.toPlainText(scriptOut.slots[4]), '2');
});

test('a matrix keeps its cells and grows when the typed grid is larger', () => {
  const old = parseLatex('\\begin{pmatrix}a&b\\\\c&d\\end{pmatrix}').doc.children[0];
  const small = parseLatex('\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}').doc.children[0];
  const same = replaceTemplateNode(old, small);
  assert.equal(A.toPlainText(same.rows[0].cells[0]), 'a');
  assert.equal(A.toPlainText(same.rows[1].cells[1]), 'd');

  const big = parseLatex('\\begin{pmatrix}1&2&3\\\\4&5&6\\\\7&8&9\\end{pmatrix}').doc.children[0];
  const grown = replaceTemplateNode(big, parseLatex('\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}').doc.children[0]);
  assert.equal(grown.rows.length, 3);
  assert.equal(grown.rows[2].cells[2].length > 0, true);
  assert.equal(A.toPlainText(grown.rows[2].cells[2]), '9');
});

test('Ctrl+click on a toolbar template replaces the selected template and keeps the selection', () => {
  installDom();
  const mount = globalThis.document.createElement('div');
  const editor = new WysiwygEditor(mount, { baseFontSize: 32 });
  editor.setLatex('\\int_{0}^{1} x\\,dx', { silent: true });
  const selection = installEditorSelection(editor);
  selection.setSelection({ steps: [], offset: 0 }, { steps: [], offset: 1 });
  assert.equal(editor.hasSelection(), true);
  editor.insertTemplate({ template: 'nary', props: { op: '∫', limits: 'abovebelow', integral: true, hasSub: true, hasSup: true }, slots: 4 }, { replace: true });
  assert.equal(editor.doc.children.length, 1);
  const next = editor.doc.children[0];
  assert.equal(next.props.limits, 'abovebelow');
  assert.equal(A.toPlainText(next.slots[1]), '0');
  assert.equal(A.toPlainText(next.slots[2]), '1');
  assert.equal(editor.history.length, 1);
  // Without Ctrl (no replace flag) the chosen template does not replace it:
  // the selection is wrapped or the choice is inserted beside it.
  selection.setSelection({ steps: [], offset: 0 }, { steps: [], offset: 1 });
  editor.insertTemplate({ template: 'frac', props: {}, slots: 2 });
  const first = editor.doc.children[0];
  assert.equal(first.template, 'frac');
  assert.equal(first.slots[0][0].props.limits, 'abovebelow');
  assert.equal(toLatex(editor.doc).includes('\\frac'), true);
});
