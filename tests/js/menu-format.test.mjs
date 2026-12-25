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
import { styledChar, configureStyleFonts } from '../../app/js/core/styled.js';
import { DEFAULT_EQP, parseEqp, serializeEqp, mergeEqp } from '../../app/js/core/preferences.js';
import * as F from '../../app/js/core/format-core.js';
import { WysiwygEditor } from '../../app/js/ui/editor.js';
import { installEditorSelection } from '../../app/js/ui/editor-selection.js';
import { installDom } from './dom-shim.mjs';
import { ShortcutRegistry, parseCombo, comboId } from '../../app/js/core/keyboard.js';
import { DEFAULT_APP_SHORTCUTS, APP_SHORTCUT_GROUPS, installAppShortcuts } from '../../app/js/core/shortcut-map.js';

setFontMetrics(metrics);
if (typeof globalThis.window === 'undefined') {
  globalThis.window = { addEventListener() {}, removeEventListener() {} };
}
if (typeof globalThis.getComputedStyle !== 'function') {
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => '' });
}

function makeEditor(latex) {
  const doc = installDom();
  const mount = doc.createElement('div');
  const editor = new WysiwygEditor(mount, { baseFontSize: 32, functions: [...F.DEFAULT_FUNCTIONS] });
  if (latex != null) editor.setLatex(latex, { silent: true });
  installEditorSelection(editor);
  return { editor, mount };
}

const pileDoc = () => A.createMath([A.pile([[A.char('x'), A.char('=', 'relation'), A.char('1')], [A.char('y'), A.char('=', 'relation'), A.char('2')]], { align: 'c' })]);

test('size levels read the equation preferences and scale layout', () => {
  assert.equal(F.sizePercent('full'), 100);
  assert.equal(F.sizePercent('sub'), 58);
  assert.equal(F.sizePercent('symbol'), 150);
  const custom = { sizes: { ...DEFAULT_EQP.sizes, Script: { value: 60, unit: '%' }, Symbol: { value: 120, unit: '%' } } };
  assert.equal(F.sizePercent('sub', custom), 60);
  assert.equal(F.sizeFactor('sub', custom), 0.6);
  assert.equal(F.sizeFactor({ pct: 50 }), 0.5);
  assert.equal(F.sizeFactor(null), 1);
  assert.equal(F.sizeLabel('subsub'), 'Sub-Subscript (42%)');
  assert.equal(F.baseFontSizeForPrefs(DEFAULT_EQP), 29);
  assert.equal(F.sizeIncrementPx(DEFAULT_EQP), 1);
  assert.ok(Math.abs(F.sizeIncrementPct(DEFAULT_EQP) - 100 / 12) < 1e-9);

  const plain = layoutMath(parseLatex('x').doc, { editing: true, fontSize: 32 });
  const small = layoutMath(parseLatex('x').doc, { editing: true, fontSize: 32, sizes: custom });
  assert.ok(Math.abs(plain.w - small.w) < 1e-9, 'unset sizes do not change layout');
  const node = A.char('x', 'variable');
  node.size = 'sub';
  const doc = A.createMath([node]);
  const full = layoutMath(parseLatex('x').doc, { editing: true, fontSize: 32 });
  const sub = layoutMath(doc, { editing: true, fontSize: 32 });
  assert.ok(sub.w < full.w * 0.8, `sub width ${sub.w} vs full ${full.w}`);
  const op = sub.ops.find(o => o.t === 'text');
  assert.ok(Math.abs(op.size - 0.58) < 1e-6, `font size ${op.size}`);
  const explicit = A.createMath([{ ...A.char('y', 'variable'), size: { pct: 150 } }]);
  const big = layoutMath(explicit, { editing: true, fontSize: 32 });
  assert.ok(big.w > full.w * 1.3, 'explicit percentage enlarges the glyph');
});

test('style commands assign roles, transliterate Greek and round-trip through LaTeX', () => {
  const doc = parseLatex('abc').doc;
  assert.equal(F.applyStyle(doc.children, 'text'), 3);
  assert.deepEqual(doc.children.map(n => n.role), ['text', 'text', 'text']);
  F.applyStyle(doc.children, 'function');
  assert.deepEqual(doc.children.map(n => n.role), ['function', 'function', 'function']);
  assert.equal(toLatex(doc), '\\mathrm{abc}');
  const reparsed = parseLatex(toLatex(doc)).doc;
  assert.ok(reparsed.children.every(n => n.role === 'function'), 'function style survives a LaTeX round trip');
  const sinDoc = parseLatex('sin').doc;
  F.applyStyle(sinDoc.children, 'function');
  const sinBack = parseLatex(toLatex(sinDoc)).doc;
  assert.equal(sinBack.children[0].type, 'text');
  assert.equal(sinBack.children[0].role, 'function');

  const greekDoc = A.createMath([A.char('a'), A.char('b'), A.char('A')]);
  F.applyStyle(greekDoc.children, 'greek');
  assert.deepEqual(greekDoc.children.map(n => n.value), ['α', 'β', 'Α']);
  assert.ok(greekDoc.children.every(n => n.role === 'variable'));

  F.applyStyle(doc.children, 'math');
  assert.deepEqual(doc.children.map(n => n.role), ['variable', 'variable', 'variable']);

  const userDoc = A.createMath([A.char('x')]);
  F.applyStyle(userDoc.children, 'user1');
  assert.equal(userDoc.children[0].role, 'user1');
  configureStyleFonts({ User1: 'DejaVu Sans Mono', User2: 'STIX Two Text' });
  assert.equal(styledChar('x', 'user1'), '𝚡');
  configureStyleFonts({ User1: 'STIX Two Math', User2: 'STIX Two Math' });
  assert.equal(styledChar('x', 'user1'), 'x');
  configureStyleFonts(DEFAULT_EQP.styles);
  assert.equal(F.applyRole(A.createMath([A.char('x')]).children, 'blackboard'), 1);
  assert.equal(F.applyRole(A.createMath([A.char('x')]).children, 'not-a-role'), 0);
});

test('size and colour commands change characters and survive normalisation', () => {
  const doc = parseLatex('x+y').doc;
  assert.equal(F.applySize(doc.children, 'sub'), 3);
  assert.ok(doc.children.every(n => n.size === 'sub'));
  const norm = A.normalizeMath(doc);
  assert.ok(norm.children.every(n => n.size === 'sub'), 'normalisation keeps the size level');
  assert.equal(F.applySize(norm.children, 'full'), 3);
  assert.ok(norm.children.every(n => !('size' in n)));
  assert.equal(F.applyExplicitSize(norm.children, 85), 3);
  assert.deepEqual(norm.children[0].size, { pct: 85 });
  assert.equal(F.applyExplicitSize(norm.children, 100), 3);
  assert.ok(!('size' in norm.children[0]));

  assert.equal(F.normalizeColor('#ABC'), '#aabbcc');
  assert.equal(F.normalizeColor('Red'), '#ff0000');
  assert.equal(F.normalizeColor('nonsense'), null);
  assert.equal(F.applyColor(norm.children, '#dc2626'), 3);
  assert.ok(norm.children.every(n => n.color === '#dc2626'));
  const reparsed = A.normalizeMath(JSON.parse(JSON.stringify(norm)));
  assert.equal(reparsed.children[1].color, '#dc2626');
  F.applyColor(reparsed.children, null);
  assert.ok(reparsed.children.every(n => !('color' in n)));
  assert.equal(F.applyColor(reparsed.children, 'not-a-colour'), 0);
});

test('nudging moves a node on screen and Reset Nudge brings it back', () => {
  const doc = parseLatex('x+y').doc;
  const before = layoutMath(doc, { editing: true, fontSize: 32 });
  assert.equal(F.hasNudge([doc]), false);
  assert.equal(F.addNudge([doc.children[0]], 0.5, -0.25), 1);
  assert.deepEqual(doc.children[0].nudge, { dx: 0.5, dy: -0.25 });
  assert.equal(F.hasNudge([doc]), true);
  const moved = layoutMath(A.normalizeMath(JSON.parse(JSON.stringify(doc))), { editing: true, fontSize: 32 });
  const glyphX = layout => layout.ops.find(o => o.t === 'text' && o.base === 'x');
  const xBefore = glyphX(before).x;
  const xAfter = glyphX(moved).x;
  assert.ok(Math.abs(xAfter - xBefore) > 0.1, 'nudged glyph moved');
  assert.ok(Math.abs(glyphX(moved).y - glyphX(before).y) > 0.1, 'nudged glyph moved vertically');
  assert.equal(F.resetNudge([doc]), 1);
  assert.equal(F.hasNudge([doc]), false);
  const after = layoutMath(doc, { editing: true, fontSize: 32 });
  assert.ok(Math.abs(glyphX(after).x - xBefore) < 1e-9);
});

test('alignment commands align piles at the left, centre, right and at a character', () => {
  const doc = pileDoc();
  const pile = doc.children.find(n => n.type === 'pile');
  assert.ok(pile, 'latex produced a pile');
  assert.equal(F.setPileAlignment(pile, 'l').mode, 'l');
  assert.equal(pile.props.align, 'l');
  assert.equal(F.currentAlignment(pile), 'l');
  assert.equal(F.setPileAlignment(pile, 'r').mode, 'r');
  const at = F.setPileAlignment(pile, 'at', '=');
  assert.equal(at.mode, 'at');
  assert.equal(pile.props.align, 'al');
  assert.equal(pile.props.alignAt, '=');
  assert.equal(at.marked, 2);
  for (const row of pile.rows) {
    const mark = row.findIndex(n => n.props?.alignMark);
    assert.ok(mark >= 0, 'each row has an alignment mark');
    assert.equal(row[mark + 1].value, '=');
  }
  assert.equal(F.currentAlignment(pile), 'at');
  const laid = layoutMath(doc, { editing: true, fontSize: 32 });
  assert.ok(laid.h > 0 && laid.d > 0);
  // Back to centre removes the marks again.
  F.setPileAlignment(pile, 'c');
  assert.ok(pile.rows.every(row => !row.some(n => n.props?.alignMark)));

  // Aligning at a character that is missing marks nothing and reports zero.
  const noEquals = A.createMath([A.pile([[A.char('x')], [A.char('y')]], { align: 'l' })]);
  assert.equal(F.setPileAlignment(noEquals.children[0], 'at', '=').marked, 0);
});

test('vertical alignment moves piles, matrices and fences relative to the baseline', () => {
  const doc = A.createMath([A.pile([[A.char('x')], [A.char('y')]], { align: 'c' })]);
  const pile = doc.children[0];
  const baseline = layoutMath(doc, { editing: true, fontSize: 32 });
  F.setVerticalAlignment(pile, 'bottom');
  const bottom = layoutMath(doc, { editing: true, fontSize: 32 });
  assert.ok(bottom.d < baseline.d && bottom.h > baseline.h, 'bottom alignment lifts the pile above the baseline');
  F.setVerticalAlignment(pile, 'top');
  const top = layoutMath(doc, { editing: true, fontSize: 32 });
  assert.ok(Math.abs(top.h - 0.72) < 1e-6, `top alignment puts the top at cap height (h=${top.h})`);
  F.setVerticalAlignment(pile, 'center');
  const centre = layoutMath(doc, { editing: true, fontSize: 32 });
  assert.notEqual(centre.h, baseline.h);
  assert.equal(F.currentVerticalAlignment(pile), 'center');

  const fenced = parseLatex('\\left(\\frac{a}{b}\\right)').doc;
  const flat = layoutMath(fenced, { editing: true, fontSize: 32 });
  const dbefore = flat.d, hbefore = flat.h;
  assert.equal(F.setFenceVerticalAlignment(fenced, 'bottom'), 1);
  const raised = layoutMath(fenced, { editing: true, fontSize: 32 });
  assert.ok(raised.d < dbefore + 1e-9 && raised.h > hbefore, 'fence moved up to sit on the baseline');
  assert.equal(F.setFenceVerticalAlignment(fenced, 'baseline'), 1);
  const back = layoutMath(fenced, { editing: true, fontSize: 32 });
  assert.ok(Math.abs(back.d - dbefore) < 1e-9 && Math.abs(back.h - hbefore) < 1e-9);
  assert.equal(F.setFenceVerticalAlignment(fenced, 'sideways'), 0);
});

test('matrix commands add, remove and resize rows and columns in place', () => {
  const doc = parseLatex('\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}').doc;
  const matrix = doc.children[0];
  assert.equal(F.matrixDimensions(matrix).rowCount, 2);
  assert.equal(F.matrixDimensions(matrix).colCount, 2);
  assert.deepEqual(F.matrixAddRow(matrix, 0, 'above'), { row: 0, col: null });
  assert.equal(matrix.rows.length, 3);
  assert.equal(matrix.rows[0].cells.length, 2);
  F.matrixAddRow(matrix, 2, 'below');
  assert.equal(matrix.rows.length, 4);
  F.matrixAddColumn(matrix, 0, 'left');
  assert.equal(matrix.rows.every(r => r.cells.length === 3), true);
  assert.deepEqual(F.matrixAddColumn(matrix, 2, 'right'), { row: null, col: 3 });
  assert.equal(matrix.rows[0].cells.length, 4);
  const cell = (r, c) => matrix.rows[r].cells[c].map(n => n.value).join('');
  assert.equal(cell(1, 1), 'a');
  assert.equal(cell(1, 2), 'b');
  assert.equal(F.matrixDeleteRow(matrix, 0).row, 0);
  assert.equal(matrix.rows.length, 3);
  assert.ok(F.matrixDeleteColumn(matrix, 0));
  assert.equal(matrix.rows[0].cells.length, 3);
  assert.equal(F.setMatrixAlignment(matrix, 'r').mode, 'r');
  assert.ok(matrix.colAligns.every(a => a === 'r'));
  assert.equal(F.currentAlignment(matrix), 'r');

  assert.ok(F.resizeMatrix(matrix, 2, 2));
  assert.equal(matrix.rows.length, 2);
  assert.ok(matrix.rows.every(r => r.cells.length === 2));
  assert.equal(cell(0, 0), 'a');
  assert.equal(cell(0, 1), 'b');
  const single = A.matrix([[[]]], { fence: '' });
  assert.equal(F.matrixDeleteRow(single, 0), null, 'a matrix keeps one row');
  assert.equal(F.matrixDeleteColumn(single, 0), null, 'a matrix keeps one column');
});

test('line spacing changes the distance between pile rows', () => {
  const doc = A.createMath([A.pile([[A.char('x')], [A.char('y')]], { align: 'c' })]);
  const pile = doc.children[0];
  const tight = layoutMath(doc, { editing: true, fontSize: 32 });
  assert.equal(F.setLineSpacing(doc, 300), 1);
  assert.equal(pile.props.lineSpacing, 300);
  const wide = layoutMath(doc, { editing: true, fontSize: 32 });
  assert.ok(wide.d > tight.d + 0.15, `wide pile depth ${wide.d} vs ${tight.d}`);
  assert.equal(F.pileLineSpacing(pile, DEFAULT_EQP), 300);
  assert.equal(F.clampLineSpacing(5), 50);
  assert.equal(F.clampLineSpacing(9000), 400);
  // Preferences spacing also drives layout when the pile has no value of its own.
  const plain = A.createMath([A.pile([[A.char('x')], [A.char('y')]], { align: 'c' })]);
  const spaced = layoutMath(plain, { editing: true, fontSize: 32, spacing: { ...DEFAULT_EQP.spacing, LineSpacing: 300 } });
  assert.ok(spaced.d > tight.d + 0.15);
  const matrixDefault = A.createMath([A.matrix([[[]]], {})]);
  const m1 = layoutMath(matrixDefault, { editing: true, fontSize: 32 });
  const m2 = layoutMath(matrixDefault, { editing: true, fontSize: 32, spacing: { ...DEFAULT_EQP.spacing, MatrixColSpacing: 300 } });
  assert.ok(m1.w > 0 && m2.w >= m1.w - 1e-9);
});

test('functions recognised while typing mark the function name', () => {
  const container = [...'sin'].map(ch => A.char(ch));
  assert.equal(F.recogniseFunctionAtCaret(container, 3, F.DEFAULT_FUNCTIONS), 'sin');
  assert.deepEqual(container.map(n => n.role), ['function', 'function', 'function']);
  const other = [...'xco'].map(ch => A.char(ch));
  assert.equal(F.recogniseFunctionAtCaret(other, 2, F.DEFAULT_FUNCTIONS), null);
  const whole = [...'cos'].map(ch => A.char(ch));
  assert.equal(F.recogniseFunctionAtCaret(whole, 3, F.DEFAULT_FUNCTIONS), 'cos');
  assert.deepEqual(F.normalizeFunctions(['sin', 'sin', '2bad', 'myFunc', '']), ['sin', 'myFunc']);
  const word = (text) => [...text].map(ch => A.char(ch === ' ' ? '\u00a0' : ch, ch === ' ' ? 'space' : null));
  const doc = A.createMath([...word('sin x + cos x')]);
  const updated = F.recogniseFunctionsEverywhere(doc, F.DEFAULT_FUNCTIONS);
  assert.equal(updated, 2, `recognised ${updated}`);
  assert.equal(A.atomClass(doc.children[0]), 'op', 'recognised function gets operator spacing');
  assert.equal(doc.children[0].role, 'function');
});

test('clipboard and image preferences normalise and fill the HTML fragment', () => {
  assert.deepEqual(F.normalizeCopyPrefs({ textFormat: 'mathml', includeObject: false }), { textFormat: 'mathml', includeObject: false, includePicture: true });
  assert.equal(F.normalizeCopyPrefs({ textFormat: 'bogus' }).textFormat, 'latex');
  assert.equal(F.normalizeWebPrefs({ pngScale: 9 }).pngScale, 4);
  assert.equal(F.normalizeWebPrefs({ pngScale: 0 }).pngScale, 1);
  assert.equal(F.normalizeWebPrefs({ htmlTemplate: '' }).htmlTemplate, F.DEFAULT_WEB_PREFS.htmlTemplate);
  const html = F.htmlFragment('<img src="{src}" alt="{alt}">', { src: 'a.png', alt: 'x < y' });
  assert.equal(html, '<img src="a.png" alt="x < y">');
  const doc = parseLatex('x^2').doc;
  assert.equal(F.clipboardText(doc, { textFormat: 'latex' }, 'x^2'), 'x^2');
  assert.ok(F.clipboardText(doc, { textFormat: 'mathml' }, 'x^2').includes('<math'));
  assert.ok(F.clipboardText(doc, { textFormat: 'unicodemath' }, 'x^2').length > 0);
  assert.ok(F.clipboardText(doc, { textFormat: 'asciimath' }, 'x^2').length > 0);
});

test('equation preferences merge and round-trip through EQP text', () => {
  const merged = mergeEqp(DEFAULT_EQP, { name: 'My preset', sizes: { Full: { value: 14, unit: 'pt' }, Script: { value: 65, unit: '%' } }, spacing: { LineSpacing: 180 }, styles: { User1: 'Courier New' } });
  const text = serializeEqp(merged);
  const parsed = parseEqp(text);
  assert.equal(parsed.name, 'My preset');
  assert.equal(parsed.sizes.Full.value, 14);
  assert.equal(parsed.sizes.Script.value, 65);
  assert.equal(parsed.spacing.LineSpacing.value, 180);
  const again = mergeEqp(DEFAULT_EQP, parsed);
  assert.equal(F.sizePercent('sub', again), 65);
  assert.equal(again.styles.User1, 'Courier New');
});

test('editor typing styles, sizes and function recognition apply to new characters', () => {
  const { editor } = makeEditor('');
  editor.setTypingStyle('text');
  editor.insertText('hi');
  assert.deepEqual(editor.doc.children.map(n => [n.value, n.role]), [['h', 'text'], ['i', 'text']]);
  editor.setTypingStyle('greek');
  editor.insertText('ab');
  assert.deepEqual(editor.doc.children.slice(2).map(n => n.value), ['α', 'β']);
  editor.setTypingStyle('math');
  editor.setTypingSize('sub');
  editor.insertText('x');
  assert.equal(editor.doc.children.at(-1).size, 'sub');
  editor.setTypingSize('full');
  editor.insertText('sin');
  const tail = editor.doc.children.slice(-3);
  assert.ok(tail.every(n => n.role === 'function'), `roles ${tail.map(n => n.role)}`);
  assert.equal(editor.typingSize, null);
  assert.equal(editor.typingStyle, 'math');
});

test('typing over a selection keeps the typing style and size', () => {
  const { editor } = makeEditor('abc');
  editor.setTypingStyle('blackboard');
  editor.setTypingSize('sub');
  editor.selectAll();
  assert.equal(editor.hasSelection(), true);
  editor.insertText('R');
  assert.equal(editor.doc.children.length, 1);
  assert.equal(editor.doc.children[0].value, 'R');
  assert.equal(editor.doc.children[0].role, 'blackboard');
  assert.equal(editor.doc.children[0].size, 'sub');
  editor.setTypingStyle('math');
  editor.setTypingSize('full');
});

test('selection helpers apply size, colour and nudge to selected characters as one undo step', () => {
  const { editor } = makeEditor('x+y');
  editor.selectAll();
  assert.equal(editor.hasSelection(), true);
  const sized = editor.applyToSelection(nodes => F.applySize(nodes, 'symbol'));
  assert.equal(sized, 3, 'all three selected characters were resized');
  assert.ok(editor.doc.children.every(n => n.size === 'symbol'));
  editor.undo();
  assert.ok(editor.doc.children.every(n => !n.size), 'undo reverses the size change');
  editor.selectAll();
  const coloured = editor.applyToSelection(nodes => F.applyColor(nodes, '#2563eb'));
  assert.ok(coloured > 0);
  assert.equal(editor.doc.children[0].color, '#2563eb');
  editor.clearSelection();
  const nudged = editor.nudgeSelection('ArrowRight', false);
  assert.equal(nudged, 1);
  // One screen pixel at the current zoom (32 CSS px per em at 100 %).
  assert.deepEqual(editor.doc.children.at(-1).nudge, { dx: 1 / 32, dy: 0 });
  editor.nudgeSelection('ArrowUp', true);
  assert.equal(editor.doc.children.at(-1).nudge.dy, -0.5 / 32);
});

test('the Format commands have default shortcuts without conflicts', () => {
  const registry = new ShortcutRegistry({ platform: 'linux', groupOrder: APP_SHORTCUT_GROUPS });
  const ids = new Set(DEFAULT_APP_SHORTCUTS.map(d => d.id));
  for (const id of ['format.alignLeft', 'format.alignCenter', 'format.alignRight', 'style.function', 'style.variable', 'style.greek', 'style.vector', 'style.user1', 'style.user2', 'size.smaller', 'size.larger']) {
    assert.ok(ids.has(id), `${id} has a default binding`);
  }
  const handlers = Object.fromEntries(DEFAULT_APP_SHORTCUTS.map(d => [d.command, () => true]));
  installAppShortcuts(registry, handlers);
  const entry = registry.get('format.alignLeft');
  assert.ok(entry, 'Align Left is registered');
  assert.equal(comboId(parseCombo('Mod+Shift+L', 'linux')), entry.combos[0].comboId);
  assert.equal(registry.get('size.smaller').combos[0].comboId, comboId(parseCombo('Mod+;', 'linux')));
  assert.equal(registry.get('size.larger').combos[0].comboId, comboId(parseCombo('Mod+:', 'linux')));
  assert.deepEqual(registry.conflictsFor('new.command', ['Mod+Shift+L']).map(c => c.id), ['format.alignLeft']);
  assert.ok(APP_SHORTCUT_GROUPS.includes('Format'));
});
