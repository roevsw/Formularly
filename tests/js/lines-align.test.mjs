import test from 'node:test';
import assert from 'node:assert/strict';
import * as A from '../../app/js/core/ast.js';
import {
  LINES_ALIGN, LINES_VALIGN, ALIGN_VALUES, VALIGN_VALUES, FORMAT_ALIGN_COMMANDS,
  isAlignValue, isVAlignValue, normalizeAlign, normalizeVAlign,
  alignmentCommand, linesNode, nodeAlignment,
  setLinesAlign, setLinesVAlign, setLinesAlignment,
  collectLinesNodes, setAlignment, alignLines, valignLines, applyFormatAlignment,
  findLineAnchor, horizontalOffsets, verticalExtent, validateLinesNode,
} from '../../app/js/core/lines-align.js';

const ch = (v, role) => A.char(v, role);
const line = text => A.textToNodes(text, 'variable');
const rel = v => A.char(v, 'relation');
const close = (a, b, msg = '') => assert.ok(Math.abs(a - b) < 1e-9, `${msg} ${a} != ${b}`);
const closeAll = (a, b, msg = '') => a.forEach((v, i) => close(v, b[i], `${msg}[${i}]`));

function rawDoc(children) {
  return { version: 1, type: 'math', style: 'display', children };
}

function sampleDoc() {
  return rawDoc([
    linesNode([
      [ch('x'), rel('='), ch('1')],
      [ch('y'), rel('='), ch('2')],
    ]),
  ]);
}

test('alignment values cover the Format menu commands with classic labels and shortcuts', () => {
  assert.deepEqual([...ALIGN_VALUES], ['left', 'center', 'right', 'at=', 'at.']);
  assert.deepEqual([...VALIGN_VALUES], ['top', 'center', 'bottom']);
  const labels = FORMAT_ALIGN_COMMANDS.map(c => c.label);
  assert.deepEqual(labels, [
    'Align Left', 'Align Center', 'Align Right', 'Align at =', 'Align at .',
    'Align at Top', 'Align at Center', 'Align at Bottom',
  ]);
  assert.equal(FORMAT_ALIGN_COMMANDS[0].shortcut, 'Ctrl+Shift+L');
  assert.equal(FORMAT_ALIGN_COMMANDS[1].shortcut, 'Ctrl+Shift+J');
  assert.equal(FORMAT_ALIGN_COMMANDS[2].shortcut, 'Ctrl+Shift+R');
  assert.equal(alignmentCommand('align-at-equals').value, 'at=');
  assert.equal(alignmentCommand('at.').property, 'align');
  assert.equal(alignmentCommand('align-at-bottom').property, 'valign');
  assert.equal(alignmentCommand('nope'), null);
});

test('validators accept exactly the documented values', () => {
  for (const v of ALIGN_VALUES) assert.equal(isAlignValue(v), true);
  for (const v of VALIGN_VALUES) assert.equal(isVAlignValue(v), true);
  assert.equal(isAlignValue('at ='), false);
  assert.equal(isVAlignValue('middle'), false);
  assert.equal(normalizeAlign('bogus'), 'left');
  assert.equal(normalizeAlign('l'), 'left');
  assert.equal(normalizeAlign('al'), 'at=');
  assert.equal(normalizeVAlign('b'), 'bottom');
  assert.equal(normalizeVAlign(undefined), 'center');
  assert.equal(normalizeVAlign('bottom'), 'bottom');
});

test('a lines node keeps one node array per line and defaults to left and center', () => {
  const node = linesNode([line('a')]);
  assert.equal(node.type, 'lines');
  assert.equal(node.lines.length, 1);
  assert.equal(node.align, 'left');
  assert.equal(node.valign, 'center');
  assert.equal(A.toPlainText(node.lines[0]), 'a');
  const empty = linesNode([]);
  assert.deepEqual(empty.lines, [[]]);
  assert.deepEqual(nodeAlignment(node), { align: 'left', valign: 'center' });
  assert.deepEqual(nodeAlignment(null), { align: 'left', valign: 'center' });
  assert.deepEqual(validateLinesNode(node), []);
  assert.deepEqual(validateLinesNode(linesNode([[ch('x')], []])), []);
  assert.ok(validateLinesNode({ type: 'lines', lines: [], align: 'left' }).length > 0);
  assert.ok(validateLinesNode({ type: 'lines', lines: [[]], align: 'sideways' }).length > 0);
  assert.ok(validateLinesNode({ type: 'lines', lines: [[]], valign: 'middle' }).length > 0);
  assert.ok(validateLinesNode({ type: 'lines', lines: ['x'] }).length > 0);
});

test('setLinesAlign and setLinesVAlign return new nodes and leave line contents untouched', () => {
  const original = linesNode([[ch('x'), rel('='), ch('1')], [ch('y'), rel('='), ch('2')]], { align: 'left', valign: 'center' });
  const before = JSON.stringify(original);
  const aligned = setLinesAlign(original, 'at=');
  assert.equal(aligned.align, 'at=');
  assert.equal(aligned.valign, 'center');
  assert.equal(original.align, 'left');
  assert.equal(JSON.stringify(original), before);
  assert.equal(JSON.stringify(aligned.lines), JSON.stringify(original.lines));
  assert.notEqual(aligned, original);
  assert.notEqual(aligned.lines, original.lines);

  const both = setLinesVAlign(aligned, 'bottom');
  assert.equal(both.align, 'at=');
  assert.equal(both.valign, 'bottom');
  assert.equal(aligned.valign, 'center');

  const changed = setLinesAlignment(original, { align: 'right', valign: 'top' });
  assert.equal(changed.align, 'right');
  assert.equal(changed.valign, 'top');
  const ignored = setLinesAlignment(original, { align: 'nonsense', valign: 'nope' });
  assert.equal(ignored.align, 'left');
  assert.equal(ignored.valign, 'center');
  assert.equal(setLinesAlign(null, 'right'), null);
  assert.equal(setLinesVAlign(42, 'top'), 42);
});

test('setAlignment updates a lines node, a document, or every lines node on request', () => {
  const doc = sampleDoc();
  const originalText = A.canonicalJson(doc);
  const left = setAlignment(doc, { align: 'right' });
  assert.equal(left.children[0].align, 'right');
  assert.equal(doc.children[0].align, 'left');
  assert.equal(A.canonicalJson(doc), originalText);

  const viaHelper = alignLines(doc, 'center');
  assert.equal(viaHelper.children[0].align, 'center');
  const viaV = valignLines(doc, 'bottom');
  assert.equal(viaV.children[0].valign, 'bottom');

  const nested = rawDoc([
    { type: 'template', template: 'frac', slots: [[], [
      linesNode([[ch('a')]], { align: 'right', valign: 'top' }),
      linesNode([[ch('b')]], { align: 'left', valign: 'bottom' }),
    ]], props: {} },
  ]);
  assert.equal(collectLinesNodes(nested).length, 2);
  const first = applyFormatAlignment(nested, 'align-at-equals');
  assert.equal(collectLinesNodes(first)[0].align, 'at=');
  assert.equal(collectLinesNodes(first)[1].align, 'left');
  const second = applyFormatAlignment(nested, 'align-at-top', { index: 1 });
  assert.equal(collectLinesNodes(second)[1].valign, 'top');
  assert.equal(collectLinesNodes(second)[0].valign, 'top');
  const all = setAlignment(nested, { align: 'at.' }, { all: true });
  assert.ok(collectLinesNodes(all).every(n => n.align === 'at.'));
  assert.equal(collectLinesNodes(nested)[0].align, 'right');

  const single = linesNode([[ch('x')]]);
  const applied = applyFormatAlignment(single, 'align-at-dot');
  assert.equal(applied.align, 'at.');
  assert.equal(single.align, 'left');
  const noLines = rawDoc([ch('x')]);
  const unchanged = applyFormatAlignment(noLines, 'align-left');
  assert.equal(unchanged.children[0].value, 'x');
  assert.notEqual(unchanged, noLines);
});

test('findLineAnchor finds the first top-level relation or decimal point', () => {
  const eq = [ch('x'), A.space('thick'), rel('='), ch('1')];
  assert.deepEqual(findLineAnchor(eq, 'at='), { index: 2, kind: 'relation', value: '=' });
  assert.equal(findLineAnchor(eq, 'at.'), null);
  const ineq = [ch('a'), rel('≤'), ch('b'), rel('='), ch('c')];
  assert.equal(findLineAnchor(ineq, 'at=').index, 1);
  assert.equal(findLineAnchor(ineq, 'at=').value, '≤');

  const decimal = [ch('3'), ch('.'), ch('1'), ch('4')];
  assert.deepEqual(findLineAnchor(decimal, 'at.'), { index: 1, kind: 'decimal', value: '.' });
  assert.equal(findLineAnchor(decimal, 'at='), null);
  assert.equal(findLineAnchor([ch('x')], 'at.'), null);

  // A relation or dot inside a template slot is not a top-level anchor.
  const frac = [A.frac(line('1'), line('2')), ch('+'), ch('x'), rel('='), ch('3')];
  assert.equal(findLineAnchor(frac, 'at=').index, 3);
  const nestedOnly = [A.frac([ch('a')], [rel('=')]), ch('y')];
  assert.equal(findLineAnchor(nestedOnly, 'at='), null);
  // Alignment marks are not anchors.
  const marked = [ch('x'), { type: 'char', value: '&', role: 'space', props: { alignMark: true } }, rel('='), ch('1')];
  assert.equal(findLineAnchor(marked, 'at=').index, 2);
  assert.equal(findLineAnchor(null, 'at='), null);
  assert.equal(findLineAnchor(eq, 'left'), null);
});

test('horizontalOffsets aligns left, center and right lines within the block', () => {
  assert.deepEqual(horizontalOffsets([2, 5], 'left'), { offsets: [0, 0], width: 5 });
  const centered = horizontalOffsets([2, 5], 'center');
  assert.deepEqual(centered, { offsets: [1.5, 0], width: 5 });
  assert.deepEqual(horizontalOffsets([2, 5], 'right'), { offsets: [3, 0], width: 5 });
  assert.deepEqual(horizontalOffsets([], 'center'), { offsets: [], width: 0 });
  assert.deepEqual(horizontalOffsets([3], 'right'), { offsets: [0], width: 3 });
  assert.deepEqual(horizontalOffsets([-1, 2, NaN], 'left'), { offsets: [0, 0, 0], width: 2 });
});

test('horizontalOffsets aligns at relational symbols and decimal points', () => {
  // Lines "x = 1" (anchor at 1.0, width 3) and "12 = 10" (anchor at 1.5, width 4):
  // both relation signs start at the same block column.
  const widths = [3, 4];
  const anchors = [1, 1.5];
  const eq = horizontalOffsets(widths, 'at=', anchors);
  closeAll(eq.offsets, [0.5, 0]);
  close(eq.width, 4);
  // The anchor of every anchored line lands on the same column.
  assert.ok(Math.abs((eq.offsets[0] + anchors[0]) - (eq.offsets[1] + anchors[1])) < 1e-12);

  const dec = horizontalOffsets([2, 3.5], 'at.', [1.2, 0.8]);
  closeAll(dec.offsets, [0, 0.4]);
  close(dec.width, 3.9);
  assert.ok(Math.abs((dec.offsets[0] + 1.2) - (dec.offsets[1] + 0.8)) < 1e-12);

  // Lines without an anchor stay at the left edge; anchored lines still meet.
  const mixed = horizontalOffsets([4, 3, 2], 'at=', [null, 1, 0.5]);
  closeAll(mixed.offsets, [0, 0, 0.5]);
  close(mixed.width, 4);
  const none = horizontalOffsets([2, 3], 'at=', [null, null]);
  assert.deepEqual(none, { offsets: [0, 0], width: 3 });
});

test('verticalExtent places top, middle or bottom line on the containing baseline', () => {
  const baselines = [0, 1.5, 3];
  const heights = [0.8, 0.9, 0.7];
  const depths = [0.2, 0.2, 0.3];

  const top = verticalExtent(baselines, heights, depths, 'top');
  assert.deepEqual(top.offsets, [0, 1.5, 3]);
  close(top.h, 0.8);
  close(top.d, 3.3);

  const bottom = verticalExtent(baselines, heights, depths, 'bottom');
  assert.deepEqual(bottom.offsets, [-3, -1.5, 0]);
  close(bottom.h, 3.8);
  close(bottom.d, 0.3);

  const center = verticalExtent(baselines, heights, depths, 'center');
  closeAll(center.offsets, [-1.5, 0, 1.5]);
  close(center.h, 1.5 + 0.8);
  close(center.d, 1.5 + 0.3);

  // Even count: vertical centre of the block sits on the containing baseline.
  const even = verticalExtent([0, 1, 2, 3], [0.8, 0.8, 0.8, 0.8], [0.2, 0.2, 0.2, 0.2], 'center');
  // Block runs from -0.8 to 3.2, so its centre is 1.2.
  closeAll(even.offsets, [-1.2, -0.2, 0.8, 1.8]);
  assert.ok(Math.abs(even.h - (0.8 + 1.2)) < 1e-12);
  assert.ok(Math.abs(even.d - (0.2 + 1.8)) < 1e-12);

  // One line: every vertical alignment is the same.
  for (const v of VALIGN_VALUES) {
    const one = verticalExtent([0], [2], [0.5], v);
    assert.deepEqual(one, { offsets: [0], h: 2, d: 0.5 });
  }
  assert.deepEqual(verticalExtent([], [], [], 'center'), { offsets: [], h: 0, d: 0 });
});

test('alignment changes survive JSON serialization of the surrounding document', () => {
  const doc = sampleDoc();
  const aligned = applyFormatAlignment(applyFormatAlignment(doc, 'align-at-equals'), 'align-at-bottom');
  const text = JSON.stringify(aligned);
  const parsed = JSON.parse(text);
  assert.equal(parsed.children[0].type, 'lines');
  assert.equal(parsed.children[0].align, 'at=');
  assert.equal(parsed.children[0].valign, 'bottom');
  assert.equal(parsed.children[0].lines.length, 2);
  assert.deepEqual(parsed.children[0].lines.map(l => A.toPlainText(l)), ['x=1', 'y=2']);
});
