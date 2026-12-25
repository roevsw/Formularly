import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const metrics = JSON.parse(fs.readFileSync(path.join(ROOT, 'app/data/font-metrics.json'), 'utf8'));
const symbolsData = JSON.parse(fs.readFileSync(path.join(ROOT, 'app/data/symbols.json'), 'utf8'));

import { setFontMetrics } from '../../app/js/core/metrics.js';
import * as A from '../../app/js/core/ast.js';
import { toLatex } from '../../app/js/core/latex.js';
import { layoutMath } from '../../app/js/core/layout.js';
import { renderMathSvg } from '../../app/js/core/render.js';
import { WysiwygEditor } from '../../app/js/ui/editor.js';
import { installEditorSelection } from '../../app/js/ui/editor-selection.js';
import { installDom } from './dom-shim.mjs';
import {
  FALLBACK_SYMBOLS,
  SYMBOL_MENU_DEFS,
  SYMBOL_MENUS,
  SMALL_SYMBOL_CHARS,
  SMALL_TEMPLATE_DEFS,
  SMALL_BAR,
  buildSymbolMenus,
  buildSmallBar,
  symbolMenuItemDoc,
  symbolMenuItemNodes,
  insertSymbolMenuItem,
  insertSmallBarItem,
} from '../../app/js/ui/classic-toolbar-symbols.js';

setFontMetrics(metrics);
if (typeof globalThis.window === 'undefined') {
  globalThis.window = { addEventListener() {}, removeEventListener() {} };
}
if (typeof globalThis.getComputedStyle !== 'function') {
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => '' });
}

const menus = buildSymbolMenus(symbolsData);
const menuById = id => menus.find(menu => menu.id === id);
const itemByChar = (menuId, char) => menuById(menuId).items.find(entry => entry.char === char);
const smallBar = buildSmallBar(symbolsData);

function makeEditor(latex = null) {
  const doc = installDom();
  const mount = doc.createElement('div');
  const editor = new WysiwygEditor(mount, { baseFontSize: 32 });
  if (latex != null) editor.setLatex(latex, { silent: true });
  return { editor, doc };
}

test('the symbol row carries ten named menus with their categories in order', () => {
  assert.deepEqual(menus.map(menu => menu.id), [
    'relations', 'spaces', 'embellishments', 'operators', 'arrows',
    'logic', 'sets', 'miscellaneous', 'greek-lower', 'greek-upper',
  ]);
  assert.deepEqual(menus.map(menu => menu.name), [
    'Relations', 'Spaces and Ellipses', 'Embellishments', 'Operators', 'Arrows',
    'Logic', 'Sets', 'Miscellaneous', 'Lowercase Greek', 'Uppercase Greek',
  ]);
  for (const menu of menus) {
    assert.ok(menu.items.length >= 10, `${menu.id} has ${menu.items.length} entries`);
    assert.equal(menu.label, menu.name);
    assert.equal(menu.symbols, menu.items);
    assert.ok(menu.icon, `${menu.id} has a button picture`);
    assert.ok(menu.buttonLabel, `${menu.id} has a button label`);
  }
  for (const char of ['≤', '≠', '≈']) assert.ok(itemByChar('relations', char), `relations ${char}`);
  for (const char of ['…', '⋯', '⋮', '⋱']) assert.ok(itemByChar('spaces', char), `spaces ${char}`);
  assert.ok(menuById('spaces').items.some(entry => entry.kind === 'space'), 'spaces has space entries');
  assert.ok(menuById('embellishments').items.some(entry => entry.kind === 'template'), 'embellishments has accent templates');
  assert.ok(menuById('embellishments').items.some(entry => entry.char === '′'), 'embellishments has primes');
  for (const char of ['±', '•', '⊗']) assert.ok(itemByChar('operators', char), `operators ${char}`);
  for (const char of ['→', '⇔', '↓']) assert.ok(itemByChar('arrows', char), `arrows ${char}`);
  for (const char of ['∴', '∀', '∃']) assert.ok(itemByChar('logic', char), `logic ${char}`);
  for (const char of ['∉', '∩', '⊂']) assert.ok(itemByChar('sets', char), `sets ${char}`);
  for (const char of ['∂', '∞', 'ℓ']) assert.ok(itemByChar('miscellaneous', char), `miscellaneous ${char}`);
  for (const char of ['λ', 'ω', 'θ']) assert.ok(itemByChar('greek-lower', char), `lowercase Greek ${char}`);
  for (const char of ['Λ', 'Ω']) assert.ok(itemByChar('greek-upper', char), `uppercase Greek ${char}`);
});

test('symbol entries take names, code points and LaTeX commands from the symbol table', () => {
  const byChar = new Map(symbolsData.symbols.map(entry => [entry.char, entry]));
  const ids = new Set();
  let datasetEntries = 0;
  for (const menu of menus) {
    for (const entry of menu.items) {
      assert.ok(entry.id, `${menu.id} entry id`);
      assert.equal(ids.has(entry.id), false, `duplicate ${entry.id}`);
      ids.add(entry.id);
      if (entry.kind !== 'symbol') continue;
      const source = byChar.get(entry.char);
      if (source) {
        datasetEntries += 1;
        assert.equal(entry.codePoint, source.codePoint, entry.char);
        assert.equal(entry.name, source.name, entry.char);
        assert.deepEqual(entry.latex, source.latex, entry.char);
        assert.equal(entry.missingData, undefined, entry.char);
      } else {
        assert.ok(FALLBACK_SYMBOLS[entry.char], `missing metadata for ${entry.char}`);
      }
    }
  }
  assert.ok(datasetEntries > 250, `resolved ${datasetEntries} entries from the symbol table`);
  assert.equal(itemByChar('relations', '≤').codePoint, 'U+2264');
  assert.deepEqual(itemByChar('relations', '≤').latex, ['\\le', '\\leq']);
  assert.equal(itemByChar('relations', '<').codePoint, 'U+003C');
  assert.equal(itemByChar('relations', '>').codePoint, 'U+003E');
  assert.equal(itemByChar('relations', '=').name, 'EQUALS SIGN');
});

test('static menu data and resolved menus share the same structure and readable names', () => {
  assert.equal(SYMBOL_MENU_DEFS.length, SYMBOL_MENUS.length);
  assert.deepEqual(SYMBOL_MENUS.map(menu => menu.id), SYMBOL_MENU_DEFS.map(menu => menu.id));
  for (let i = 0; i < menus.length; i += 1) {
    assert.equal(menus[i].items.length, SYMBOL_MENUS[i].items.length);
  }
  const relation = SYMBOL_MENUS.find(menu => menu.id === 'relations');
  const le = relation.items.find(entry => entry.char === '≤');
  assert.equal(le.name, 'Less than or equal to');
  assert.deepEqual(le.latex, ['\\le']);
  const pi = SMALL_BAR.find(entry => entry.char === 'π');
  assert.equal(pi.name, 'Greek small letter pi');
});

test('the small bar opens with nine one-click symbols and continues with small templates', () => {
  assert.deepEqual(SMALL_SYMBOL_CHARS, ['π', 'θ', '∞', '∈', '→', '∂', '≤', '≠', '±']);
  assert.deepEqual(smallBar.filter(entry => entry.kind === 'symbol').map(entry => entry.char), SMALL_SYMBOL_CHARS);
  assert.deepEqual(
    smallBar.filter(entry => entry.kind !== 'symbol').map(entry => entry.id),
    SMALL_TEMPLATE_DEFS.map(entry => `small-bar-${entry.id}`),
  );
  assert.equal(new Set(smallBar.map(entry => entry.id)).size, smallBar.length);
  for (const char of SMALL_SYMBOL_CHARS) {
    const entry = smallBar.find(item => item.char === char);
    assert.ok(entry.name && entry.codePoint, char);
  }
  const parens = smallBar.find(entry => entry.id === 'small-bar-sm-fence-paren');
  const brackets = smallBar.find(entry => entry.id === 'small-bar-sm-fence-bracket');
  const braces = smallBar.find(entry => entry.id === 'small-bar-sm-fence-brace');
  const frac = smallBar.find(entry => entry.id === 'small-bar-sm-frac');
  const root = smallBar.find(entry => entry.id === 'small-bar-sm-sqrt');
  const sum = smallBar.find(entry => entry.id === 'small-bar-sm-sum');
  assert.deepEqual(parens.spec, { template: 'fence', props: { left: '(', right: ')' }, slots: 1 });
  assert.deepEqual(brackets.spec, { template: 'fence', props: { left: '[', right: ']' }, slots: 1 });
  assert.deepEqual(braces.spec, { template: 'fence', props: { left: '{', right: '}' }, slots: 1 });
  assert.deepEqual(frac.spec, { template: 'frac', props: {}, slots: 2 });
  assert.deepEqual(root.spec, { template: 'root', props: {}, slots: 1 });
  assert.equal(sum.kind, 'template');
  assert.equal(sum.spec.props.op, '∑');
  assert.equal(sum.spec.props.hasSub, undefined);
  assert.equal(sum.spec.props.hasSup, undefined);
  const scripts = smallBar.filter(entry => entry.kind === 'script').map(entry => entry.script);
  assert.deepEqual(scripts, ['sup', 'sub', 'both']);
  for (const entry of smallBar.filter(item => item.kind === 'script')) {
    assert.equal(entry.spec.template, 'scripts');
    assert.equal(entry.spec.props.hasSup || entry.spec.props.hasSub, true);
  }
  for (const entry of smallBar.filter(item => item.kind === 'template')) {
    assert.ok(entry.spec && entry.spec.template, `${entry.id} spec`);
  }
  assert.equal(SMALL_BAR.length, smallBar.length);
});

test('every symbol-menu picture and every small-bar picture lays out and renders', () => {
  let rendered = 0;
  const entries = [
    ...menus.flatMap(menu => menu.items.map(entry => [menu.id, entry])),
    ...smallBar.map(entry => ['small-bar', entry]),
  ];
  for (const [scope, entry] of entries) {
    const doc = symbolMenuItemDoc(entry);
    const layout = layoutMath(doc, { editing: false, fontSize: 14 });
    assert.ok(layout.w > 0, `${scope}/${entry.id} width`);
    const { svg } = renderMathSvg(doc, { fontSize: 14, editing: false, padding: 0.1, color: 'currentColor' });
    assert.match(svg, /^<svg/, `${scope}/${entry.id}`);
    assert.ok(svg.includes('<text') || svg.includes('<path') || svg.includes('<rect') || svg.includes('<line'), `${scope}/${entry.id} has drawing operations`);
    rendered += 1;
  }
  assert.ok(rendered > 300, `rendered ${rendered} pictures`);
});

test('choosing a symbol-menu entry inserts that symbol or space after the caret', () => {
  const { editor } = makeEditor();
  assert.equal(editor.doc.children.length, 0);
  insertSymbolMenuItem(editor, itemByChar('relations', '≤'));
  assert.equal(editor.doc.children.length, 1);
  assert.equal(editor.doc.children[0].type, 'char');
  assert.equal(editor.doc.children[0].value, '≤');
  assert.equal(toLatex(editor.doc), '\\le');

  const thin = menuById('spaces').items.find(entry => entry.id.endsWith('space-thin'));
  insertSymbolMenuItem(editor, thin);
  assert.equal(editor.doc.children.length, 2);
  assert.deepEqual(editor.doc.children[1], { type: 'space', width: 'thin' });
  assert.equal(toLatex(editor.doc), '\\le \\,');

  insertSymbolMenuItem(editor, itemByChar('greek-lower', 'θ'));
  assert.equal(toLatex(editor.doc), '\\le \\,\\theta');
});

test('embellishment entries insert editable accents and wrap a selected base', () => {
  const { editor } = makeEditor();
  const hat = menuById('embellishments').items.find(entry => entry.id.endsWith('acc-hat'));
  insertSymbolMenuItem(editor, hat);
  assert.equal(editor.doc.children.length, 1);
  const accentNode = editor.doc.children[0];
  assert.equal(accentNode.type, 'template');
  assert.equal(accentNode.template, 'accent');
  assert.equal(accentNode.props.kind, 'hat');
  assert.equal(accentNode.slots.length, 1);
  assert.equal(accentNode.slots[0].length, 0);
  const editingLayout = layoutMath(A.createMath([accentNode]), { editing: true, fontSize: 32 });
  assert.equal(editingLayout.ops.filter(op => op.t === 'placeholder').length, 1);

  const doc = installDom();
  const selected = new WysiwygEditor(doc.createElement('div'), { baseFontSize: 32 });
  const selection = installEditorSelection(selected);
  selected.setLatex('x', { silent: true });
  selection.setSelection({ steps: [], offset: 0 }, { steps: [], offset: 1 });
  insertSymbolMenuItem(selected, menuById('embellishments').items.find(entry => entry.id.endsWith('acc-bar')));
  assert.equal(toLatex(selected.doc), '\\bar{x}');
  assert.equal(selected.doc.children[0].template, 'accent');
  assert.equal(selected.doc.children[0].slots[0][0].value, 'x');

  const { editor: primeEditor } = makeEditor();
  insertSymbolMenuItem(primeEditor, itemByChar('embellishments', '′'));
  assert.equal(primeEditor.doc.children[0].value, '′');
  assert.equal(toLatex(primeEditor.doc), '\\prime');
});

test('small-bar templates insert empty structures and leave the sum without limit boxes', () => {
  const { editor: fracEditor } = makeEditor();
  insertSmallBarItem(fracEditor, smallBar.find(entry => entry.id === 'small-bar-sm-frac'));
  const fracNode = fracEditor.doc.children[0];
  assert.equal(fracNode.type, 'template');
  assert.equal(fracNode.template, 'frac');
  assert.equal(fracNode.slots.length, 2);
  assert.deepEqual(fracNode.slots, [[], []]);
  assert.equal(toLatex(fracEditor.doc), '\\frac{}{}');

  const { editor: scriptEditor } = makeEditor('x');
  insertSmallBarItem(scriptEditor, smallBar.find(entry => entry.id === 'small-bar-sm-sup'));
  const scriptNode = scriptEditor.doc.children[0];
  assert.equal(scriptNode.template, 'scripts');
  assert.equal(scriptNode.props.hasSup, true);
  assert.equal(scriptNode.slots.length, 3);
  assert.equal(scriptNode.slots[0][0].value, 'x');

  const { editor: sumEditor } = makeEditor();
  insertSmallBarItem(sumEditor, smallBar.find(entry => entry.id === 'small-bar-sm-sum'));
  const node = sumEditor.doc.children[0];
  assert.equal(node.type, 'template');
  assert.equal(node.template, 'nary');
  assert.equal(node.props.op, '∑');
  assert.equal(node.props.hasSub, undefined);
  assert.equal(node.props.hasSup, undefined);
  assert.equal(node.slots.length, 5);
  for (const slot of node.slots) assert.deepEqual(slot, []);
  const layout = layoutMath(A.createMath([node]), { editing: true, fontSize: 32 });
  assert.equal(layout.ops.filter(item => item.t === 'placeholder').length, 1, 'sum shows only the body box');
  const slots = A.editableContainers(A.createMath([node])).filter(container => container.kind === 'slot').map(container => container.slot);
  assert.deepEqual(slots, [0], 'sum stops at the body box');

  for (const [id, left, right] of [
    ['small-bar-sm-fence-paren', '(', ')'],
    ['small-bar-sm-fence-bracket', '[', ']'],
    ['small-bar-sm-fence-brace', '{', '}'],
  ]) {
    const { editor } = makeEditor();
    insertSmallBarItem(editor, smallBar.find(entry => entry.id === id));
    const fence = editor.doc.children[0];
    assert.equal(fence.template, 'fence');
    assert.equal(fence.props.left, left);
    assert.equal(fence.props.right, right);
    assert.deepEqual(fence.slots, [[]]);
  }
});

test('small-bar symbols and menu nodes convert directly to expected AST nodes', () => {
  const pi = smallBar.find(entry => entry.char === 'π');
  assert.equal(toLatex(A.createMath(symbolMenuItemNodes(pi))), '\\pi');
  const quad = menuById('spaces').items.find(entry => entry.id.endsWith('space-quad'));
  assert.deepEqual(symbolMenuItemNodes(quad), [{ type: 'space', width: 'quad' }]);
  const en = menuById('spaces').items.find(entry => entry.id.endsWith('space-en'));
  assert.deepEqual(symbolMenuItemNodes(en), [{ type: 'space', width: 'custom', em: 0.5 }]);
});

test('every symbol-menu entry and every small-bar entry inserts a non-empty AST', () => {
  let inserted = 0;
  for (const menu of menus) {
    for (const entry of menu.items) {
      const { editor } = makeEditor();
      insertSymbolMenuItem(editor, entry);
      assert.ok(editor.doc.children.length > 0, `${menu.id}/${entry.id} inserted nothing`);
      inserted += 1;
    }
  }
  for (const entry of smallBar) {
    const { editor } = makeEditor();
    insertSmallBarItem(editor, entry);
    assert.ok(editor.doc.children.length > 0, `small-bar/${entry.id} inserted nothing`);
    inserted += 1;
  }
  assert.ok(inserted > 340, `inserted ${inserted} entries`);
});

test('insertion helpers report missing items and unavailable editors plainly', () => {
  const { editor } = makeEditor();
  assert.throws(() => insertSymbolMenuItem(null, itemByChar('relations', '≤')), /editor is not available/i);
  assert.throws(() => insertSymbolMenuItem(editor, null), /No symbol item/i);
  assert.throws(() => insertSymbolMenuItem(editor, { kind: 'symbol', char: '' }), /empty/i);
  assert.throws(() => insertSmallBarItem(editor, null), /No small-bar item/i);
  assert.throws(() => symbolMenuItemNodes({ kind: 'symbol', char: '' }), /empty/i);
  assert.equal(editor.doc.children.length, 0);
});
