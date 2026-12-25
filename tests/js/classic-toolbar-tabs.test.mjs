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
import { renderMathSvg } from '../../app/js/core/render.js';
import { WysiwygEditor } from '../../app/js/ui/editor.js';
import { installDom } from './dom-shim.mjs';
import {
  CUSTOM_TAB_COUNT,
  CUSTOM_TAB_STORAGE_KEY,
  CUSTOM_TAB_DEFAULT_NAMES,
  BUILTIN_EXPRESSION_TABS,
  EXPRESSION_TABS,
  TABBED_BARS,
  USER_TAB_IDS,
  createUserTabStore,
  defaultCustomTabs,
  parseCustomTabs,
  serializeCustomTabs,
  loadCustomTabs,
  createTabStore,
  createExpressionTabs,
  expressionFromEditor,
  expressionToNodes,
  expressionToLatex,
  expressionToDoc,
  insertExpression,
  insertTabSmallBarItem,
} from '../../app/js/ui/classic-toolbar-tabs.js';

setFontMetrics(metrics);
if (typeof globalThis.window === 'undefined') {
  globalThis.window = { addEventListener() {}, removeEventListener() {} };
}
if (typeof globalThis.getComputedStyle !== 'function') {
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => '' });
}

const tabById = id => BUILTIN_EXPRESSION_TABS.find(tab => tab.id === id);
const squash = latex => String(latex).replace(/\s+/g, '');

function makeEditor(latex = null) {
  const doc = installDom();
  const editor = new WysiwygEditor(doc.createElement('div'), { baseFontSize: 32 });
  if (latex != null) editor.setLatex(latex, { silent: true });
  return { editor, doc };
}

function memoryStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  let failSet = null;
  return {
    getItem(key) { return map.has(key) ? map.get(key) : null; },
    setItem(key, value) {
      if (failSet) throw new Error(failSet);
      map.set(key, String(value));
    },
    removeItem(key) { map.delete(key); },
    keyAt(index) { return [...map.keys()][index] ?? null; },
    get length() { return map.size; },
    failNextSet(message) { failSet = message; },
    clearFailure() { failSet = null; },
  };
}

test('the tabbed bar carries seven ready-made tabs and two user-filled tabs', () => {
  assert.equal(CUSTOM_TAB_COUNT, 2);
  assert.deepEqual(CUSTOM_TAB_DEFAULT_NAMES, ['Fill 1', 'Fill 2']);
  assert.deepEqual(BUILTIN_EXPRESSION_TABS.map(tab => tab.id), [
    'algebra', 'derivs', 'statistics', 'matrices', 'sets', 'trig', 'geometry',
  ]);
  assert.deepEqual(TABBED_BARS.map(tab => tab.id), ['algebra', 'derivs', 'statistics', 'matrices', 'sets', 'trig', 'geometry']);
  assert.deepEqual(USER_TAB_IDS, ['fill-1', 'fill-2']);
  assert.deepEqual(EXPRESSION_TABS.map(tab => tab.name), [
    'Algebra', 'Derivs', 'Statistics', 'Matrices', 'Sets', 'Trig', 'Geometry', 'Fill 1', 'Fill 2',
  ]);
  assert.equal(EXPRESSION_TABS.length, 9);
  for (const tab of EXPRESSION_TABS.slice(7)) {
    assert.equal(tab.custom, true);
    assert.deepEqual(tab.expressions, []);
    assert.deepEqual(tab.smallBar, []);
  }
  for (const tab of BUILTIN_EXPRESSION_TABS) {
    assert.ok(tab.expressions.length >= 6, `${tab.id} expressions`);
    assert.ok(tab.smallBar.length >= 8, `${tab.id} small bar`);
    assert.equal(tab.custom, undefined);
  }
});

test('the Trig tab shows the six inverse, exponential and ratio pictures with its small bar', () => {
  const trig = tabById('trig');
  assert.deepEqual(trig.expressions.map(entry => entry.name), [
    'cos⁻¹θ', 'sin⁻¹θ', 'arcsin θ', 'e^{iθ}', 'Opposite/Hypotenuse', '(π/2 − θ)',
  ]);
  assert.deepEqual(trig.expressions.map(entry => entry.latex), [
    '\\cos^{-1}\\theta',
    '\\sin^{-1}\\theta',
    '\\arcsin\\theta',
    'e^{i\\theta}',
    '\\frac{\\text{Opposite}}{\\text{Hypotenuse}}',
    '\\left(\\frac{\\pi}{2}-\\theta\\right)',
  ]);
  assert.deepEqual(trig.smallBar.map(entry => entry.label), [
    'θ', 'φ', '½', 'e^θ', '√2', 'π', 'π/2', 'π/3', 'π/4', 'π/6', '90°', '60°',
  ]);
  const latexByLabel = Object.fromEntries(trig.smallBar.map(entry => [entry.label, entry.latex]));
  assert.equal(latexByLabel['θ'], '\\theta');
  assert.equal(latexByLabel['φ'], '\\varphi');
  assert.equal(squash(latexByLabel['½']), '\\frac{1}{2}');
  assert.equal(squash(latexByLabel['e^θ']), 'e^{\\theta}');
  assert.equal(squash(latexByLabel['√2']), '\\sqrt{2}');
  assert.equal(squash(latexByLabel['π']), '\\pi');
  for (const [label, numerator] of [['π/2', '2'], ['π/3', '3'], ['π/4', '4'], ['π/6', '6']]) {
    assert.equal(squash(latexByLabel[label]), `\\frac{\\pi}{${numerator}}`);
  }
  assert.equal(squash(latexByLabel['90°']), '90^{\\circ}');
  assert.equal(squash(latexByLabel['60°']), '60^{\\circ}');
  for (const entry of [...trig.expressions, ...trig.smallBar]) {
    assert.equal(entry.kind, 'expression');
    assert.ok(expressionToLatex(entry));
  }
});

test('every ready-made expression and small-bar entry parses, lays out and renders', () => {
  const seenIds = new Set();
  let rendered = 0;
  for (const tab of BUILTIN_EXPRESSION_TABS) {
    for (const entry of [...tab.expressions, ...tab.smallBar]) {
      assert.ok(entry.id, `${tab.id} entry id`);
      assert.equal(seenIds.has(entry.id), false, `duplicate ${entry.id}`);
      seenIds.add(entry.id);
      assert.ok(entry.name && entry.latex, `${entry.id} name and latex`);
      const parsed = parseLatex(entry.latex);
      assert.deepEqual(parsed.warnings, [], `${entry.id} warnings`);
      const nodes = expressionToNodes(entry);
      assert.ok(nodes.length > 0, `${entry.id} nodes`);
      const doc = expressionToDoc(entry);
      const layout = layoutMath(doc, { editing: false, fontSize: 16 });
      assert.ok(layout.w > 0, `${entry.id} width`);
      const { svg } = renderMathSvg(doc, { fontSize: 16, editing: false, padding: 0.1, color: 'currentColor' });
      assert.match(svg, /^<svg/, entry.id);
      assert.ok(svg.includes('<text') || svg.includes('<path') || svg.includes('<rect') || svg.includes('<line'), `${entry.id} picture`);
      rendered += 1;
    }
  }
  assert.ok(rendered > 120, `rendered ${rendered} expression pictures`);
});

test('choosing a ready-made expression inserts its AST at the caret', () => {
  const quadratic = tabById('algebra').expressions.find(entry => entry.id === 'algebra-quadratic');
  const { editor } = makeEditor();
  insertExpression(editor, quadratic);
  assert.ok(editor.doc.children.length > 0);
  assert.equal(squash(toLatex(editor.doc)), squash('x=\\frac{-b\\pm\\sqrt{b^{2}-4ac}}{2a}'));
  assert.equal(editor.doc.children[0].value, 'x');
  assert.equal(editor.doc.children[1].value, '=');
  assert.equal(editor.doc.children[2].template, 'frac');

  const { editor: after } = makeEditor('x+');
  insertExpression(after, tabById('trig').expressions.find(entry => entry.id === 'trig-arcsin'));
  assert.equal(squash(toLatex(after.doc)), squash('x+\\arcsin\\theta'));

  const fromAstOnly = { id: 'ast-only', name: 'q', ast: [A.char('q', 'variable')] };
  assert.equal(expressionToLatex(fromAstOnly), 'q');
  const { editor: astEditor } = makeEditor();
  insertExpression(astEditor, fromAstOnly);
  assert.equal(toLatex(astEditor.doc), 'q');
});

test('chosen expressions with unreadable or empty content fail with a plain message', () => {
  const { editor } = makeEditor();
  assert.throws(() => insertExpression(null, tabById('trig').expressions[0]), /editor is not available/i);
  assert.throws(() => insertExpression(editor, null), /No expression/i);
  assert.throws(() => insertExpression(editor, { name: 'empty', latex: '   ' }), /empty/i);
  assert.throws(() => expressionToNodes({ name: 'bad', latex: '\\unknowncommand' }), /could not be read/i);
  assert.throws(() => expressionToNodes({ name: 'empty ast', ast: [] }), /empty/i);
  assert.equal(editor.doc.children.length, 0);
});

test('the Trig small bar inserts one-click expressions and symbol entries', () => {
  const trig = tabById('trig');
  const { editor } = makeEditor();
  insertTabSmallBarItem(editor, trig.smallBar.find(entry => entry.label === 'π/2'));
  assert.equal(squash(toLatex(editor.doc)), '\\frac{\\pi}{2}');
  insertTabSmallBarItem(editor, trig.smallBar.find(entry => entry.label === '90°'));
  assert.ok(squash(toLatex(editor.doc)).includes('90^{\\circ}'));
  insertTabSmallBarItem(editor, { id: 'sm-omega', kind: 'symbol', char: 'ω' });
  assert.ok(toLatex(editor.doc).includes('\\omega'));
  assert.throws(() => insertTabSmallBarItem(editor, null), /No small-bar item/i);
});

test('every ready-made expression and tab small-bar entry inserts a non-empty AST', () => {
  let inserted = 0;
  for (const tab of BUILTIN_EXPRESSION_TABS) {
    for (const entry of tab.expressions) {
      const { editor } = makeEditor();
      insertExpression(editor, entry);
      assert.ok(editor.doc.children.length > 0, `${tab.id}/${entry.id} inserted nothing`);
      inserted += 1;
    }
    for (const entry of tab.smallBar) {
      const { editor } = makeEditor();
      insertTabSmallBarItem(editor, entry);
      assert.ok(editor.doc.children.length > 0, `${tab.id}/${entry.id} inserted nothing`);
      inserted += 1;
    }
  }
  assert.ok(inserted > 120, `inserted ${inserted} entries`);
});

test('the current equation can be captured as an expression and inserted again', () => {
  const { editor } = makeEditor('\\frac{1}{2}+x');
  const saved = expressionFromEditor(editor, 'Half plus x');
  assert.equal(saved.name, 'Half plus x');
  assert.equal(squash(saved.latex), squash('\\frac{1}{2}+x'));
  assert.ok(Array.isArray(saved.ast) && saved.ast.length > 0);
  const { editor: target } = makeEditor();
  insertExpression(target, saved);
  assert.equal(squash(toLatex(target.doc)), squash('\\frac{1}{2}+x'));

  const { editor: empty } = makeEditor();
  assert.throws(() => expressionFromEditor(empty, 'Empty'), /empty/i);
  const unnamed = expressionFromEditor(editor);
  assert.ok(unnamed.name.includes('frac'));
});

test('the two user-filled tabs persist expressions, names and order in browser storage', () => {
  const storage = memoryStorage();
  const store = createTabStore(storage);
  const first = store.load();
  assert.equal(first.error, null);
  assert.deepEqual(first.tabs.map(tab => tab.name), ['Fill 1', 'Fill 2']);
  assert.deepEqual(first.tabs.map(tab => tab.expressions.length), [0, 0]);

  assert.equal(store.renameTab(0, 'My formulas').ok, true);
  const added = store.addExpression(0, { name: 'Half', latex: '\\frac{1}{2}' });
  assert.equal(added.ok, true);
  assert.ok(added.expression.id);
  assert.equal(added.expression.name, 'Half');
  assert.equal(squash(added.expression.latex), '\\frac{1}{2}');
  assert.equal(added.tabs[0].expressions.length, 1);

  const { editor } = makeEditor('y=mx+b');
  const fromEditor = store.addExpressionFromEditor(1, editor, 'Line');
  assert.equal(fromEditor.ok, true);
  assert.equal(fromEditor.tabs[1].expressions[0].name, 'Line');
  assert.ok(fromEditor.tabs[1].expressions[0].ast.length > 0);

  const raw = JSON.parse(storage.getItem(CUSTOM_TAB_STORAGE_KEY));
  assert.equal(raw.version, 1);
  assert.equal(raw.tabs[0].name, 'My formulas');
  assert.equal(raw.tabs[0].expressions[0].name, 'Half');
  assert.equal(raw.tabs[1].expressions[0].name, 'Line');

  const secondStore = createTabStore(storage);
  const loaded = secondStore.load();
  assert.equal(loaded.error, null);
  assert.equal(loaded.tabs[0].name, 'My formulas');
  assert.equal(loaded.tabs[0].expressions[0].latex, '\\frac{1}{2}');
  assert.equal(loaded.tabs[1].expressions[0].latex, 'y=mx+b');

  const tabsView = createExpressionTabs(secondStore);
  assert.equal(tabsView.error, null);
  assert.equal(tabsView.tabs.length, 9);
  const customOne = tabsView.tabs.find(tab => tab.id === 'fill-1');
  const customTwo = tabsView.tabs.find(tab => tab.id === 'fill-2');
  assert.equal(customOne.name, 'My formulas');
  assert.equal(customOne.customIndex, 0);
  assert.equal(customOne.expressions[0].kind, 'expression');
  assert.equal(customTwo.expressions[0].name, 'Line');

  const { editor: persisted } = makeEditor();
  insertExpression(persisted, customOne.expressions[0]);
  assert.equal(squash(toLatex(persisted.doc)), '\\frac{1}{2}');
});

test('removing, clearing and renaming custom tab content are validated and saved', () => {
  const storage = memoryStorage();
  const store = createTabStore(storage);
  const added = store.addExpression(0, 'x^{2}');
  assert.equal(added.ok, true);
  const id = added.expression.id;
  assert.equal(added.expression.name, 'Expression 1');

  assert.equal(store.removeExpression(0, 'missing-id').ok, false);
  const removed = store.removeExpression(0, id);
  assert.equal(removed.ok, true);
  assert.equal(removed.tabs[0].expressions.length, 0);

  assert.equal(store.addExpression(1, 'a+b').ok, true);
  const cleared = store.clearTab(1);
  assert.equal(cleared.ok, true);
  assert.equal(cleared.tabs[1].expressions.length, 0);

  const renamed = store.renameTab(1, '  Geometry notes  ');
  assert.equal(renamed.ok, true);
  assert.equal(renamed.tabs[1].name, 'Geometry notes');
  assert.equal(store.renameTab(1, '   ').ok, false);
  assert.equal(store.renameTab(-1, 'x').ok, false);
  assert.equal(store.renameTab(2, 'x').ok, false);
  assert.equal(store.addExpression(1.5, 'x').ok, false);
  assert.equal(store.addExpression(9, 'x').ok, false);
  assert.equal(store.addExpression(0, { name: 'bad', latex: '\\unknowncommand' }).ok, false);
  assert.equal(store.addExpression(0, { name: 'empty', latex: '' }).ok, false);
});

test('storage failures and unreadable saved data are reported and do not change tab content', () => {
  const storage = memoryStorage();
  const store = createTabStore(storage);
  assert.equal(store.addExpression(0, 'x').ok, true);

  storage.failNextSet('QuotaExceededError');
  const failed = store.addExpression(0, 'y');
  assert.equal(failed.ok, false);
  assert.match(failed.error, /could not be saved/i);
  assert.match(failed.error, /QuotaExceededError/);
  assert.equal(failed.tabs[0].expressions.length, 1);
  storage.clearFailure();

  const corrupt = memoryStorage({ [CUSTOM_TAB_STORAGE_KEY]: '{not json' });
  const corruptLoad = loadCustomTabs(corrupt);
  assert.match(corruptLoad.error, /could not be read/i);
  assert.deepEqual(corruptLoad.tabs, defaultCustomTabs());
  const corruptView = createExpressionTabs(createTabStore(corrupt));
  assert.match(corruptView.error, /could not be read/i);
  assert.deepEqual(corruptView.tabs.slice(7).map(tab => tab.expressions.length), [0, 0]);

  const partial = memoryStorage({
    [CUSTOM_TAB_STORAGE_KEY]: JSON.stringify({
      version: 1,
      tabs: [{ name: 'Keep me', expressions: [{ latex: 'a+b' }, { name: 'broken' }] }],
    }),
  });
  const partialLoad = loadCustomTabs(partial);
  assert.equal(partialLoad.tabs[0].name, 'Keep me');
  assert.equal(partialLoad.tabs[0].expressions.length, 1);
  assert.equal(partialLoad.tabs[0].expressions[0].latex, 'a+b');
  assert.match(partialLoad.error, /could not be read/i);

  const noStorage = loadCustomTabs(null);
  assert.match(noStorage.error, /storage is not available/i);
  const noStore = createTabStore(null);
  assert.match(noStore.load().error, /storage is not available/i);
  const noSave = noStore.addExpression(0, 'x');
  assert.equal(noSave.ok, false);
  assert.match(noSave.error, /storage is not available/i);
});

test('the shell contract exposes TABBED_BARS and a fill-tab adapter store', () => {
  assert.equal(TABBED_BARS.length, 7);
  assert.equal(TABBED_BARS.every(tab => Array.isArray(tab.expressions) && Array.isArray(tab.smallBar)), true);
  const storage = memoryStorage();
  const store = createUserTabStore(storage);
  const initial = store.getTabs();
  assert.deepEqual(initial.map(tab => tab.id), ['fill-1', 'fill-2']);
  assert.deepEqual(initial.map(tab => tab.name), ['Fill 1', 'Fill 2']);
  assert.equal(initial[0].user, true);
  const { editor } = makeEditor('a^{2}+b^{2}=c^{2}');
  const captured = {
    id: 'user-1',
    name: 'Pythagoras',
    latex: editor.getLatex(),
    ast: A.clone(editor.doc.children),
  };
  assert.equal(store.addExpression('fill-1', captured), true);
  assert.equal(store.addExpression('unknown-tab', captured), false);
  assert.equal(store.addExpression('fill-2', { name: 'bad', latex: '\\unknowncommand' }), false);
  const afterAdd = store.getTabs();
  assert.equal(afterAdd[0].expressions.length, 1);
  assert.equal(afterAdd[0].expressions[0].name, 'Pythagoras');
  assert.equal(afterAdd[0].expressions[0].ast.length > 0, true);
  assert.equal(store.removeExpression('fill-1', -1), false);
  assert.equal(store.removeExpression('fill-1', 9), false);
  assert.equal(store.removeExpression('fill-2', 0), false);
  assert.equal(store.removeExpression('fill-1', 0), true);
  assert.equal(store.getTabs()[0].expressions.length, 0);
  const renamed = createTabStore(storage);
  assert.equal(renamed.renameTab(1, 'Favourites').ok, true);
  assert.equal(createUserTabStore(storage).getTabs()[1].name, 'Favourites');
});

test('custom tab serialization keeps both tab names, labels, LaTeX and captured AST', () => {
  const tabs = [
    {
      name: 'Mine',
      expressions: [
        { id: 'one', name: 'Fraction', label: '½', latex: '\\frac{1}{2}' },
        { id: 'two', name: 'Captured', latex: 'x+1', ast: [A.char('x', 'variable'), A.char('+', 'operator'), A.char('1', 'number')] },
      ],
    },
    { name: 'Other', expressions: [] },
  ];
  const serialized = serializeCustomTabs(tabs);
  assert.equal(serialized.version, 1);
  assert.equal(serialized.tabs.length, 2);
  const parsed = parseCustomTabs(JSON.stringify(serialized));
  assert.equal(parsed.error, null);
  assert.equal(parsed.tabs[0].name, 'Mine');
  assert.equal(parsed.tabs[0].expressions[0].label, '½');
  assert.equal(parsed.tabs[0].expressions[1].ast.length, 3);
  const parsedArray = parseCustomTabs(serialized.tabs);
  assert.equal(parsedArray.tabs[1].name, 'Other');
  assert.equal(parseCustomTabs(null).error, null);
  assert.equal(parseCustomTabs('{"tabs": "wrong"}').error.length > 0, true);
});
