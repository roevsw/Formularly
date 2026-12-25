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
import { layoutMath } from '../../app/js/core/layout.js';
import { WysiwygEditor } from '../../app/js/ui/editor.js';
import { installDom } from './dom-shim.mjs';
import * as MT from '../../app/js/ui/classic-toolbar-templates.js';

setFontMetrics(metrics);
if (typeof globalThis.window === 'undefined') {
  globalThis.window = { addEventListener() {}, removeEventListener() {} };
}
if (typeof globalThis.getComputedStyle !== 'function') {
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => '' });
}

const catalogue = new Map(templates.categories.flatMap(c => c.templates).map(t => [t.id, t]));
const placeholders = (doc, editing = true) =>
  layoutMath(doc, { editing, fontSize: 32 }).ops.filter(o => o.t === 'placeholder').length;
const slotStops = doc => A.editableContainers(doc).filter(c => c.kind === 'slot').map(c => c.slot);
const norm = s => s.replace(/\s+/g, '');
const freshEditor = () => {
  installDom();
  return new WysiwygEditor(globalThis.document.createElement('div'), { baseFontSize: 32 });
};
const itemsWithOp = (menuId, op) => MT.templateMenu(menuId).items.filter(item => item.props?.op === op);

test('template row menus resolve to specs in the data file', () => {
  const ids = MT.CLASSIC_TEMPLATE_MENUS.map(menu => menu.id);
  for (const id of ['fences', 'fractions', 'scripts', 'sums', 'integrals', 'overunder', 'arrows', 'products', 'matrices', 'boxes', 'chemistry']) {
    assert.ok(ids.includes(id), id);
  }
  for (const menu of MT.CLASSIC_TEMPLATE_MENUS) {
    assert.ok(menu.label && menu.icon, menu.id);
    assert.ok(menu.sections.length > 0, menu.id);
    assert.ok(menu.items.length > 0, menu.id);
    assert.equal(new Set(menu.items.map(item => item.id)).size, menu.items.length, `${menu.id} repeats an item`);
    assert.deepEqual(MT.templateMenu(menu.id), menu);
    for (const item of menu.items) {
      const stored = catalogue.get(item.id);
      assert.ok(stored, `${menu.id} item ${item.id} is missing from templates.json`);
      assert.equal(item.name, stored.name, item.id);
      assert.equal(item.template, stored.template, item.id);
      assert.deepEqual(item.props, stored.props, item.id);
      assert.equal(item.slots, stored.slots, item.id);
      assert.equal(item.latex, stored.latex, item.id);
      assert.equal(MT.templateSpec(item.id), item, item.id);
    }
  }
  assert.deepEqual([...MT.CLASSIC_TEMPLATE_SPECS.keys()].sort(), MT.CLASSIC_TEMPLATE_MENUS.flatMap(m => m.items.map(i => i.id)).filter((id, i, all) => all.indexOf(id) === i).sort());
});

test('every integral sign offers no limits, lower only, upper only, limits beside and limits above/below', () => {
  const signs = ['∫', '∬', '∭', '⨌', '∮', '∯', '∰', '∱', '∲', '∳'];
  for (const sign of signs) {
    const items = itemsWithOp('integrals', sign);
    assert.equal(items.length, 7, `integral ${sign}`);
    // Every combination of which limits and where, once each.
    const combos = new Set(items.map(i => `${i.props.hasSub ? 'L' : ''}${i.props.hasSup ? 'U' : ''}:${i.props.limits === 'abovebelow' ? 'ab' : 'side'}`));
    for (const c of ['L:side', 'U:side', 'LU:side', 'L:ab', 'U:ab', 'LU:ab']) assert.ok(combos.has(c), `integral ${sign} ${c}`);
    for (const item of items) assert.equal(item.props.integral, true, item.id);
    const none = items.find(i => !i.props.hasSub && !i.props.hasSup);
    const lower = items.find(i => i.props.hasSub && !i.props.hasSup);
    const upper = items.find(i => !i.props.hasSub && i.props.hasSup);
    const beside = items.find(i => i.props.hasSub && i.props.hasSup && i.props.limits !== 'abovebelow');
    const above = items.find(i => i.props.hasSub && i.props.hasSup && i.props.limits === 'abovebelow');
    assert.ok(none && lower && upper && beside && above, `integral ${sign} choices`);
    assert.equal(none.props.hasSub, undefined, none.id);
    assert.equal(none.props.hasSup, undefined, none.id);
    assert.equal(lower.props.hasSup, undefined, lower.id);
    assert.equal(upper.props.hasSub, undefined, upper.id);
    assert.equal(beside.props.limits !== 'abovebelow', true, beside.id);
  }
});

test('single integral keeps the published choices and gains beside/above-below names', () => {
  const items = itemsWithOp('integrals', '∫');
  const byId = new Map(items.map(i => [i.id, i]));
  assert.equal(byId.get('int').name, 'Integral (no limits)');
  assert.equal(byId.get('int-def').name, 'Integral with limits');
  assert.equal(byId.get('int-lower').name, 'Integral (lower limit)');
  assert.equal(byId.get('int-def-abovebelow').props.limits, 'abovebelow');
});

test('sum menu carries every limit choice and products and set operators match it', () => {
  const sums = itemsWithOp('sums', '∑');
  const sumKinds = {
    none: sums.find(i => !i.props.hasSub && !i.props.hasSup),
    lower: sums.find(i => i.props.hasSub && !i.props.hasSup),
    upper: sums.find(i => !i.props.hasSub && i.props.hasSup),
    above: sums.find(i => i.props.hasSub && i.props.hasSup && i.props.limits === 'abovebelow'),
    beside: sums.find(i => i.props.hasSub && i.props.hasSup && i.props.limits === 'scripts'),
  };
  for (const [kind, item] of Object.entries(sumKinds)) assert.ok(item, `sum ${kind}`);
  assert.equal(sumKinds.above.props.limits, 'abovebelow');
  assert.equal(sumKinds.beside.props.limits, 'scripts');

  for (const op of ['∏', '∐', '∩', '∪', '⋃', '⋂', '⨁', '⨂']) {
    const items = itemsWithOp('products', op);
    assert.equal(items.length, 7, `operator ${op}`);
    for (const [sub, sup] of [[true, false], [false, true]]) {
      assert.ok(items.some(i => !!i.props.hasSub === sub && !!i.props.hasSup === sup && i.props.limits === 'scripts'), `operator ${op} one limit beside`);
    }
    for (const item of items) assert.equal(item.props.integral, undefined, item.id);
    const none = items.find(i => !i.props.hasSub && !i.props.hasSup);
    const lower = items.find(i => i.props.hasSub && !i.props.hasSup);
    const upper = items.find(i => !i.props.hasSub && i.props.hasSup);
    const above = items.find(i => i.props.hasSub && i.props.hasSup && i.props.limits === 'abovebelow');
    const beside = items.find(i => i.props.hasSub && i.props.hasSup && i.props.limits === 'scripts');
    assert.ok(none && lower && upper && above && beside, `operator ${op} choices`);
  }
});

test('fences cover pairs, half-open intervals and one-sided fences', () => {
  const fences = MT.templateMenu('fences').items;
  const pair = (left, right) => fences.find(i => i.template === 'fence' && i.props.left === left && i.props.right === right);
  for (const [left, right] of [['(', ')'], ['[', ']'], ['{', '}'], ['⟨', '⟩'], ['|', '|'], ['‖', '‖'], ['⌊', '⌋'], ['⌈', '⌉'], ['[', ')'], ['(', ']']]) {
    assert.ok(pair(left, right), `fence ${left}${right}`);
  }
  assert.ok(pair('(', ''));
  assert.ok(pair('', ')'));
  assert.ok(pair('[', ''));
  assert.ok(pair('', ']'));
  assert.ok(pair('{', ''));
  assert.ok(pair('', '}'));
  assert.ok(fences.some(i => i.template === 'cases'), 'cases');
});

test('fraction, root, script, over/under and arrow menus cover the classic variants', () => {
  const fractions = MT.templateMenu('fractions').items;
  for (const variant of ['bar', 'piece', 'slash']) {
    assert.ok(fractions.some(i => i.template === 'frac' && i.props.variant === variant), `fraction ${variant}`);
  }
  assert.ok(fractions.some(i => i.template === 'root' && !i.props.index), 'square root');
  assert.ok(fractions.some(i => i.template === 'root' && i.props.index), 'nth root');
  assert.ok(fractions.some(i => i.template === 'longdiv'), 'long division');

  const scripts = MT.templateMenu('scripts').items;
  assert.ok(scripts.some(i => i.props.hasSup && !i.props.hasSub && !i.props.pre), 'superscript after base');
  assert.ok(scripts.some(i => i.props.hasSub && !i.props.hasSup && !i.props.pre), 'subscript after base');
  assert.ok(scripts.some(i => i.props.hasSub && i.props.hasSup && !i.props.pre), 'sub and superscript after base');
  assert.ok(scripts.some(i => i.props.hasSup && !i.props.hasSub && i.props.pre), 'superscript before base');
  assert.ok(scripts.some(i => i.props.hasSub && !i.props.hasSup && i.props.pre), 'subscript before base');
  assert.ok(scripts.some(i => i.props.hasSub && i.props.hasSup && i.props.pre && i.props.post), 'tensor before and after base');

  const overunder = MT.templateMenu('overunder').items;
  for (const kind of ['overline', 'underline', 'overarrow', 'underarrow', 'overleftarrow', 'underleftarrow', 'overbrace', 'underbrace']) {
    assert.ok(overunder.some(i => i.template === 'overunder' && i.props.kind === kind), kind);
  }
  const arrows = MT.templateMenu('arrows').items;
  for (const kind of ['rightarrow', 'leftarrow', 'leftrightarrow', 'Rightarrow', 'Leftarrow', 'Leftrightarrow', 'mapsto']) {
    assert.ok(arrows.some(i => i.template === 'arrow' && i.props.kind === kind), kind);
  }
});

test('matrix menu carries rows, columns, fixed sizes and a variable size, all without brackets', () => {
  const matrices = MT.templateMenu('matrices').items;
  const matrix = (rows, cols) => matrices.find(i => i.template === 'matrix' && i.props.rows === rows && i.props.cols === cols);
  for (const [rows, cols] of [[1, 2], [1, 3], [2, 1], [3, 1], [1, 1], [2, 2], [3, 3], [4, 4], [2, 3], [3, 2]]) {
    assert.ok(matrix(rows, cols), `${rows}×${cols}`);
  }
  // The fence is chosen first and the matrix goes inside it (the classic editor's
  // order), so no matrix choice carries brackets and there is no separate
  // determinant or norm matrix.
  for (const item of matrices.filter(i => i.template === 'matrix')) {
    assert.equal(item.props.fence, null, item.id);
    const node = A.createTemplateFromSpec(item);
    assert.ok(!node.props.fence, `${item.id} inserts without a fence`);
    assert.ok(!/pmatrix|bmatrix|vmatrix|Vmatrix|Bmatrix|\\left/.test(item.latex), item.id);
  }
  assert.ok(!matrices.some(i => i.id === 'mat-det' || i.id === 'mat-norm'));
  assert.ok(matrices.some(i => i.id === 'mat-aug' && i.props.colLines?.length), 'matrix with a column line');
  const variable = matrices.find(i => i.id === 'mat-custom');
  assert.equal(variable.variable, true);
  assert.equal(variable.template, 'matrix');
});

test('each labelled arrow offers a label above, a label below, or both', () => {
  const arrows = MT.templateMenu('arrows').items;
  for (const kind of ['rightarrow', 'leftarrow', 'leftrightarrow', 'Rightarrow', 'mapsto', 'equilibrium']) {
    const of = arrows.filter(i => i.template === 'arrow' && i.props.kind === kind);
    assert.ok(of.some(i => i.props.hasAbove && !i.props.hasBelow), `${kind} above`);
    assert.ok(of.some(i => !i.props.hasAbove && i.props.hasBelow), `${kind} below`);
    assert.ok(of.some(i => i.props.hasAbove && i.props.hasBelow), `${kind} both`);
  }
});

test('every menu choice renders a picture and inserts the matching template', () => {
  let count = 0;
  for (const menu of MT.CLASSIC_TEMPLATE_MENUS) {
    for (const item of menu.items) {
      count += 1;
      const preview = MT.templatePreviewNode(item);
      assert.ok(MT.templatePreviewLatex(item).length > 0, item.id);
      const svg = MT.templatePreviewSvg(item);
      assert.ok(svg.startsWith('<svg'), item.id);
      assert.ok(svg.includes('viewBox="0 0 '), item.id);
      assert.ok(/width="[1-9]/.test(svg), item.id);
      const inserted = A.createTemplateFromSpec(item);
      const doc = A.createMath([inserted]);
      assert.equal(A.validateAst(doc).ok, true, item.id);
      if (item.template === 'nary') {
        assert.equal(inserted.template, 'nary', item.id);
        assert.equal(inserted.props.op, item.props.op, item.id);
        assert.equal(inserted.props.limits, item.props.limits, item.id);
        assert.equal(!!inserted.props.hasSub, !!item.props.hasSub, item.id);
        assert.equal(!!inserted.props.hasSup, !!item.props.hasSup, item.id);
        assert.equal(!!inserted.props.integral, !!item.props.integral, item.id);
        for (const slot of inserted.slots) assert.deepEqual(slot, [], item.id);
        assert.ok(preview.slots.some(slot => slot.length > 0), item.id);
      } else if (item.template === 'fence') {
        assert.equal(inserted.props.left, item.props.left ?? '(', item.id);
        assert.equal(inserted.props.right, item.props.right ?? ')', item.id);
        const expectedSlots = Math.max(1, item.slots || 1);
        assert.equal(inserted.slots.length, expectedSlots, item.id);
        for (const slot of inserted.slots) assert.deepEqual(slot, [], item.id);
      } else if (item.template === 'scripts') {
        assert.equal(!!inserted.props.hasSub, !!item.props.hasSub, item.id);
        assert.equal(!!inserted.props.hasSup, !!item.props.hasSup, item.id);
        assert.equal(!!inserted.props.pre, !!item.props.pre, item.id);
        assert.equal(!!inserted.props.tensor, !!(item.props.tensor || item.props.post), item.id);
      } else if (item.template === 'matrix') {
        assert.equal(inserted.type, 'matrix', item.id);
        assert.equal(inserted.rows.length, item.props.rows, item.id);
        for (const row of inserted.rows) {
          assert.equal(row.cells.length, item.props.cols, item.id);
          for (const cell of row.cells) assert.deepEqual(cell, [], item.id);
        }
      }
    }
  }
  assert.ok(count > 200, `only ${count} choices`);
});

test('limit boxes appear only for the chosen variant while editing', () => {
  for (const menuId of ['integrals', 'sums', 'products']) {
    for (const item of MT.templateMenu(menuId).items) {
      const doc = A.createMath([A.createTemplateFromSpec(item)]);
      const expected = 1 + (item.props.hasSub ? 1 : 0) + (item.props.hasSup ? 1 : 0);
      assert.equal(placeholders(doc), expected, item.id);
      assert.equal(placeholders(doc, false), 0, item.id);
      const stops = slotStops(doc);
      if (!item.props.hasSub) assert.ok(!stops.includes(1), item.id);
      if (!item.props.hasSup) assert.ok(!stops.includes(2), item.id);
      if (item.props.hasSub) assert.ok(stops.includes(1), item.id);
      if (item.props.hasSup) assert.ok(stops.includes(2), item.id);
    }
  }
});

test('limits above/below stand taller than limits beside for the same content', () => {
  for (const [aboveId, besideId] of [['int-def-abovebelow', 'int-def'], ['iint-abovebelow', 'iint-beside'], ['sum-limits', 'sum-inline'], ['prod-abovebelow', 'prod-beside'], ['cup-abovebelow', 'cup-beside']]) {
    const above = layoutMath(MT.templatePreviewDoc(aboveId), { editing: false, fontSize: 32 });
    const beside = layoutMath(MT.templatePreviewDoc(besideId), { editing: false, fontSize: 32 });
    assert.ok(above.h > beside.h + 0.2, `${aboveId} height ${above.h} vs ${beside.h}`);
    // An integral's upper limit now hugs the sign's hook, so "beside" is no
    // longer wider than "above/below" for integrals; other operators still are.
    if (!/^i+nt/.test(besideId)) assert.ok(above.w < beside.w, `${aboveId} width ${above.w} vs ${beside.w}`);
  }
});

test('picking an integral variant inserts exactly that variant and fills its boxes', () => {
  const cases = [
    ['int', '\\int x'],
    ['int-lower', '\\int_{0} x'],
    ['int-def', '\\int_{0}^{1} x'],
    ['int-def-abovebelow', '\\int\\limits_{0}^{1} x'],
  ];
  for (const [id, expected] of cases) {
    const editor = freshEditor();
    const node = MT.insertTemplateChoice(editor, id);
    assert.equal(node.template, 'nary');
    editor.insertText('x');
    if (node.props.hasSub) { assert.equal(editor.moveTab(1), true, id); editor.insertText('0'); }
    if (node.props.hasSup) { assert.equal(editor.moveTab(1), true, id); editor.insertText('1'); }
    assert.equal(norm(toLatex(editor.doc)), norm(expected), id);
  }
  const editor = freshEditor();
  MT.insertTemplateChoice(editor, 'iint-lower');
  assert.deepEqual(slotStops(editor.doc), [0, 1]);
  assert.equal(placeholders(editor.doc), 2);
  editor.insertText('f');
  assert.equal(editor.moveTab(1), true);
  editor.insertText('D');
  assert.equal(norm(toLatex(editor.doc)), norm('\\iint_{D} f'));
});

test('choosing the no-limits sum adds no limit box, choosing beside keeps its own', () => {
  const editor = freshEditor();
  MT.insertTemplateChoice(editor, 'sum-none');
  assert.equal(placeholders(editor.doc), 1);
  assert.deepEqual(slotStops(editor.doc), [0]);
  assert.equal(Object.prototype.hasOwnProperty.call(editor.doc.children[0].props, 'hasSub'), false);
  assert.equal(Object.prototype.hasOwnProperty.call(editor.doc.children[0].props, 'hasSup'), false);
  editor.insertText('k');
  assert.equal(norm(toLatex(editor.doc)), norm('\\sum k'));
});

test('variable-size matrix choice takes its size from the menu pick', () => {
  const editor = freshEditor();
  const node = MT.insertTemplateChoice(editor, 'mat-custom', { rows: 2, cols: 4 });
  assert.equal(node.type, 'matrix');
  assert.equal(node.rows.length, 2);
  for (const row of node.rows) assert.equal(row.cells.length, 4);
  const latex = toLatex(editor.doc);
  assert.ok(latex.includes('\\begin{matrix}'), latex);
  assert.ok(!node.props.fence, 'a resized matrix has no brackets either');
  const resized = MT.resizeMatrixSpec('mat-custom', 4, 2);
  assert.equal(resized.props.fence, null);
  assert.equal(resized.props.rows, 4);
  assert.equal(resized.props.cols, 2);
  assert.equal(resized.slots, 8);
  assert.equal(MT.templateSlotCount(resized), 8);
  const preview = MT.templatePreviewNode(resized);
  assert.equal(preview.rows.length, 4);
  assert.equal(preview.rows[0].cells.length, 2);
});

test('tensor, bra-ket and script templates keep every box and hide the absent ones', () => {
  const tensorDoc = A.createMath([A.createTemplateFromSpec(MT.templateSpec('tensor'))]);
  assert.deepEqual(slotStops(tensorDoc), [0, 1, 2, 3, 4]);
  assert.equal(tensorDoc.children[0].props.tensor, true);
  assert.equal(tensorDoc.children[0].slots.length, 5);
  assert.equal(MT.templatePreviewNode('tensor').slots.length, 5);

  const braketDoc = A.createMath([A.createTemplateFromSpec(MT.templateSpec('fence-braket'))]);
  assert.deepEqual(slotStops(braketDoc), [0, 1]);
  assert.equal(braketDoc.children[0].props.middle, '|');
  assert.equal(MT.templatePreviewNode('fence-braket').slots.length, 2);

  assert.deepEqual(slotStops(A.createMath([A.createTemplateFromSpec(MT.templateSpec('sup'))])), [0, 2]);
  assert.deepEqual(slotStops(A.createMath([A.createTemplateFromSpec(MT.templateSpec('sub'))])), [0, 1]);
  assert.deepEqual(slotStops(A.createMath([A.createTemplateFromSpec(MT.templateSpec('presup'))])), [0, 2]);
  assert.deepEqual(slotStops(A.createMath([A.createTemplateFromSpec(MT.templateSpec('presub'))])), [0, 1]);
});

test('half-open interval previews show both ends while the inserted fence is empty', () => {
  const doc = MT.templatePreviewDoc('fence-int-closed-open');
  assert.equal(norm(toLatex(doc).split('\\ ').join('')), norm('\\left[ a, b \\right)'));
  const node = A.createTemplateFromSpec(MT.templateSpec('fence-int-closed-open'));
  assert.equal(node.props.left, '[');
  assert.equal(node.props.right, ')');
  assert.deepEqual(node.slots, [[]]);
});

test('clockwise and counterclockwise integral signs lay out as integrals', () => {
  const nary = (op, props = {}) => A.createMath([
    A.template('nary', [[A.char('x')], [A.char('a')], [A.char('b')], [], []], { op, limits: 'auto', ...props }),
  ]);
  const integral = layoutMath(nary('∫'), { editing: false, fontSize: 32 });
  const sum = layoutMath(nary('∑'), { editing: false, fontSize: 32 });
  for (const op of ['∱', '∲', '∳']) {
    const box = layoutMath(nary(op), { editing: false, fontSize: 32 });
    assert.ok(Math.abs(box.h - integral.h) < 0.001, op);
    assert.ok(Math.abs(box.w - integral.w) < 0.001, op);
  }
  // The sum still puts its limits above and below: its upper limit starts
  // inside the width of the sign. The integral's starts at its top hook.
  const upperX = (box, sign) => {
    const s = box.ops.find(o => o.t === 'text' && o.text === sign);
    const u = box.ops.find(o => o.t === 'text' && o !== s && o.y < s.y && o.size < s.size);
    return { sign: s.x, signEnd: s.x + 0.6 * s.size, upper: u.x };
  };
  const s = upperX(sum, '∑');
  assert.ok(s.upper > s.sign && s.upper < s.signEnd, `sum upper limit above the sign (${JSON.stringify(s)})`);
  const i = upperX(integral, '∫');
  assert.ok(i.upper > i.signEnd, `integral upper limit beside the sign (${JSON.stringify(i)})`);
  const above = layoutMath(nary('∱', { limits: 'abovebelow' }), { editing: false, fontSize: 32 });
  const a = upperX(above, '∱');
  assert.ok(a.upper > a.sign && a.upper < a.signEnd, `above/below remains an explicit choice (${JSON.stringify(a)})`);
});
