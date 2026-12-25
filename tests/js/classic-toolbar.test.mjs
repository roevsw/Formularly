import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { installDom, ShimEvent } from './dom-shim.mjs';
import { setFontMetrics } from '../../app/js/core/metrics.js';
import {
  ClassicToolbar, mountClassicToolbar, normalizeToolbarData, previewAstFor,
  renderPreviewSvg, clampMenuPosition, chooseGridTarget, nextIndex,
} from '../../app/js/ui/classic-toolbar.js';
import {
  mountClassicToolbarForEditor, createFallbackUserTabStore, insertExpression,
  USER_TABS_STORAGE_KEY,
} from '../../app/js/ui/classic-toolbar-wiring.js';
import { TEMPLATE_MENUS } from '../../app/js/ui/classic-toolbar-templates.js';
import { SYMBOL_MENUS, SMALL_BAR } from '../../app/js/ui/classic-toolbar-symbols.js';
import { TABBED_BARS } from '../../app/js/ui/classic-toolbar-tabs.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const metrics = JSON.parse(fs.readFileSync(path.join(ROOT, 'app/data/font-metrics.json'), 'utf8'));
setFontMetrics(metrics);

const doc = installDom();
if (typeof globalThis.window === 'undefined') {
  globalThis.window = { innerWidth: 1280, innerHeight: 900, addEventListener() {}, removeEventListener() {} };
}

test.afterEach(() => {
  for (const child of [...doc.body.childNodes]) child.remove?.();
  doc.activeElement = doc.body;
});

const SAMPLE_DATA = {
  templateMenus: [
    {
      id: 'fractions',
      label: 'Fractions and roots',
      sections: [
        { label: 'Fractions', items: [
          { id: 'frac', name: 'Fraction', spec: { template: 'frac', props: {}, slots: 2 } },
          { id: 'slash', name: 'Slash fraction', spec: { template: 'frac', props: { variant: 'slash' }, slots: 2 } },
        ] },
        { label: 'Roots', items: [
          { id: 'sqrt', name: 'Square root', spec: { template: 'root', props: {}, slots: 1 } },
        ] },
      ],
    },
    {
      id: 'matrix',
      label: 'Matrices',
      items: [
        { id: 'm2', name: '2 by 2 matrix', template: 'matrix', props: { rows: 2, cols: 2 }, slots: 4 },
      ],
    },
  ],
  symbolMenus: [
    { id: 'relations', label: 'Relations', symbols: ['≤', { char: '≠', name: 'Not equal to' }, { char: '≈', name: 'Almost equal to' }] },
    { id: 'arrows', label: 'Arrows', symbols: [{ char: '→', name: 'Rightwards arrow' }] },
  ],
  smallBar: ['π', { id: 'small-frac', name: 'Fraction', spec: { template: 'frac', props: {}, slots: 2 } }],
  tabs: [
    { id: 'trig', name: 'Trig', expressions: [{ name: 'cos inverse theta', latex: '\\cos^{-1}\\theta' }, { name: 'e to the i theta', latex: 'e^{i\\theta}' }], smallBar: ['θ', 'φ'] },
    { id: 'fill-1', name: 'Fill 1', user: true, expressions: [] },
  ],
};

function freshHost() {
  const host = doc.createElement('div');
  doc.body.appendChild(host);
  return host;
}

function mountSample(extra = {}) {
  const calls = { templates: [], symbols: [], expressions: [], added: [], removed: [], tabs: [] };
  const host = freshHost();
  const toolbar = mountClassicToolbar(host, {
    data: SAMPLE_DATA,
    onInsertTemplate: (spec, item) => calls.templates.push({ spec, item }),
    onInsertSymbol: (char, item) => calls.symbols.push({ char, item }),
    onInsertExpression: (expr, meta) => calls.expressions.push({ expr, meta }),
    onAddUserExpression: tabId => calls.added.push(tabId),
    onRemoveUserExpression: (tabId, index) => calls.removed.push([tabId, index]),
    ...extra,
  });
  return { host, toolbar, calls };
}

test('normaliseToolbarData accepts sections, groups, flat items, strings and small entries', () => {
  const data = normalizeToolbarData(SAMPLE_DATA);
  assert.equal(data.templateMenus.length, 2);
  assert.deepEqual(data.templateMenus[0].groups.map(group => group.name), ['Fractions', 'Roots']);
  assert.deepEqual(data.templateMenus[0].items.map(item => item.id), ['frac', 'slash', 'sqrt']);
  assert.equal(data.templateMenus[1].groups.length, 1);
  assert.equal(data.templateMenus[1].items[0].spec.template, 'matrix');
  assert.equal(data.symbolMenus.length, 2);
  assert.equal(data.symbolMenus[0].items[0].char, '≤');
  assert.equal(data.symbolMenus[0].items[1].name, 'Not equal to');
  assert.equal(data.smallBar[0].kind, 'symbol');
  assert.equal(data.smallBar[1].kind, 'template');
  assert.equal(data.smallBar[1].spec.template, 'frac');
  assert.equal(data.tabs[0].smallBar.length, 2);
  assert.equal(data.tabs[1].user, true);
  assert.equal(normalizeToolbarData({}).templateMenus.length, 0);
  assert.equal(normalizeToolbarData({ templateMenus: [{ id: 'empty', label: 'Empty', items: [] }] }).templateMenus.length, 0);
});

test('previewAstFor and renderPreviewSvg draw templates, LaTeX and ASTs', () => {
  const frac = previewAstFor({ spec: { template: 'frac', props: {}, slots: 2 } }, 'template');
  assert.equal(frac.type, 'template');
  const latex = previewAstFor({ latex: '\\frac{1}{2}' }, 'expression');
  assert.equal(latex.type, 'math');
  const svg = renderPreviewSvg({ spec: { template: 'root', props: {}, slots: 1 } }, 'template');
  assert.match(svg, /<svg/);
  assert.match(svg, /data-latex=/);
  const exprSvg = renderPreviewSvg({ latex: 'e^{i\\theta}' }, 'expression');
  assert.match(exprSvg, /<svg/);
  assert.equal(previewAstFor({}, 'template'), null);
  const fallback = renderPreviewSvg({ name: 'Broken', spec: { template: 'nope', props: {}, slots: 1 } }, 'template');
  assert.match(fallback, /<svg|mt-preview-fallback/);
  assert.match(renderPreviewSvg({ name: 'Plain' }, 'template'), /mt-preview-fallback/);
});

test('clampMenuPosition opens below, flips above and clamps horizontally', () => {
  const below = clampMenuPosition({ left: 200, top: 100, bottom: 132, width: 36, height: 32 }, { width: 300, height: 180 }, { width: 1000, height: 800 });
  assert.deepEqual(below, { left: 200, top: 136, placement: 'below' });
  const above = clampMenuPosition({ left: 200, top: 700, bottom: 732, width: 36, height: 32 }, { width: 300, height: 180 }, { width: 1000, height: 800 });
  assert.equal(above.placement, 'above');
  assert.equal(above.top, 700 - 4 - 180);
  const right = clampMenuPosition({ left: 900, top: 100, bottom: 132, width: 36, height: 32 }, { width: 300, height: 180 }, { width: 1000, height: 800 });
  assert.equal(right.left, 1000 - 6 - 300);
  const left = clampMenuPosition({ left: -40, top: 100, bottom: 132, width: 36, height: 32 }, { width: 300, height: 180 }, { width: 1000, height: 800 });
  assert.equal(left.left, 6);
  const tiny = clampMenuPosition({ left: 10, top: 10, bottom: 42, width: 30, height: 30 }, { width: 320, height: 500 }, { width: 360, height: 640 });
  assert.ok(tiny.left >= 6);
  assert.ok(tiny.top >= 6);
  const noViewport = clampMenuPosition({ left: 0, top: 0, bottom: 0 }, { width: 0, height: 0 }, {});
  assert.equal(noViewport.placement, 'below');
});

test('nextIndex wraps and chooseGridTarget moves through a grid by geometry', () => {
  assert.equal(nextIndex(0, -1, 3), 2);
  assert.equal(nextIndex(2, 1, 3), 0);
  assert.equal(nextIndex(5, 0, 0), -1);
  const rects = [
    { left: 0, top: 0, width: 30, height: 30 }, { left: 34, top: 0, width: 30, height: 30 }, { left: 68, top: 0, width: 30, height: 30 },
    { left: 0, top: 34, width: 30, height: 30 }, { left: 34, top: 34, width: 30, height: 30 }, { left: 68, top: 34, width: 30, height: 30 },
  ];
  assert.equal(chooseGridTarget(0, rects, 'right'), 1);
  assert.equal(chooseGridTarget(1, rects, 'right'), 2);
  assert.equal(chooseGridTarget(2, rects, 'left'), 1);
  assert.equal(chooseGridTarget(0, rects, 'down'), 3);
  assert.equal(chooseGridTarget(4, rects, 'down'), -1);
  assert.equal(chooseGridTarget(4, rects, 'up'), 1);
  assert.equal(chooseGridTarget(0, rects, 'up'), -1);
  assert.equal(chooseGridTarget(2, rects, 'right'), -1);
  assert.equal(chooseGridTarget(3, rects, 'left'), -1);
});

test('toolbar renders rows, small bar and tabs with accessible attributes', () => {
  const { toolbar, calls } = mountSample();
  assert.equal(toolbar.root.getAttribute('role'), 'toolbar');
  assert.equal(toolbar.root.getAttribute('aria-label'), 'Equation toolbar');
  assert.equal(toolbar.root.hidden, false);
  const triggers = toolbar.root.querySelectorAll('[data-mt-role="trigger"]');
  assert.equal(triggers.length, 4);
  for (const trigger of triggers) {
    assert.equal(trigger.getAttribute('aria-haspopup'), 'menu');
    assert.equal(trigger.getAttribute('aria-expanded'), 'false');
    assert.ok(trigger.getAttribute('aria-controls'));
    assert.ok(trigger.getAttribute('aria-label'));
    assert.ok(trigger.getAttribute('title'));
  }
  assert.equal(toolbar.root.querySelectorAll('.mt-template-trigger').length, 2);
  assert.equal(toolbar.root.querySelectorAll('.mt-symbol-trigger').length, 2);
  assert.equal(toolbar.root.querySelectorAll('[data-mt-role="small"][data-mt-scope="global"]').length, 2);
  assert.equal(toolbar.root.querySelectorAll('[data-mt-role="small"][data-mt-scope="tab"]').length, 2);
  const tabs = toolbar.root.querySelectorAll('[role="tab"]');
  assert.equal(tabs.length, 2);
  assert.equal(tabs[0].getAttribute('aria-selected'), 'true');
  assert.equal(tabs[1].getAttribute('tabindex'), '-1');
  const panel = toolbar.root.querySelector('[role="tabpanel"]');
  assert.ok(panel);
  assert.equal(panel.getAttribute('aria-labelledby'), tabs[0].getAttribute('id'));
  assert.equal(toolbar.root.querySelectorAll('[data-mt-role="expression"]').length, 2);
  assert.equal(toolbar.root.querySelectorAll('.mt-preview svg').length >= 2, true);
  assert.equal(toolbar.root.querySelectorAll('[data-mt-role="small"]')[1].querySelector('svg') !== null, true);
  assert.equal(calls.templates.length + calls.symbols.length + calls.expressions.length, 0);
  toolbar.destroy();
});

test('template menu opens on click with pictures and inserts only after a pick', () => {
  const { toolbar, calls } = mountSample();
  const trigger = toolbar.root.querySelectorAll('.mt-template-trigger')[0];
  trigger.click();
  assert.deepEqual(toolbar.getOpenMenu(), { kind: 'templates', id: 'fractions' });
  assert.equal(trigger.getAttribute('aria-expanded'), 'true');
  const menu = doc.body.querySelector('.mt-menu');
  assert.ok(menu);
  assert.equal(menu.getAttribute('role'), 'menu');
  assert.equal(menu.getAttribute('aria-label'), 'Fractions and roots');
  assert.equal(menu.querySelectorAll('.mt-menu-heading').length, 2);
  const items = menu.querySelectorAll('[role="menuitem"]');
  assert.equal(items.length, 3);
  assert.equal(items[0].getAttribute('tabindex'), '0');
  assert.equal(items[1].getAttribute('tabindex'), '-1');
  assert.equal(menu.querySelectorAll('.mt-picture-item').length, 3);
  assert.equal(menu.querySelectorAll('.mt-preview svg').length, 3);
  assert.equal(doc.activeElement, items[0]);
  assert.equal(calls.templates.length, 0);
  items[1].click();
  assert.equal(calls.templates.length, 1);
  assert.equal(calls.templates[0].spec.spec?.variant ?? calls.templates[0].spec.props.variant, 'slash');
  assert.equal(calls.templates[0].item.id, 'slash');
  assert.equal(toolbar.getOpenMenu(), null);
  assert.equal(trigger.getAttribute('aria-expanded'), 'false');
  assert.equal(doc.body.querySelector('.mt-menu'), null);
  assert.equal(toolbar.statusEl.textContent, 'Inserted Slash fraction');
  assert.equal(doc.activeElement, trigger);
  toolbar.destroy();
});

test('symbol menu inserts the clicked symbol and flat spec menu items work', () => {
  const { toolbar, calls } = mountSample();
  const trigger = toolbar.root.querySelectorAll('.mt-symbol-trigger')[0];
  trigger.click();
  const items = doc.body.querySelectorAll('[role="menuitem"]');
  assert.equal(items.length, 3);
  assert.equal(items[1].querySelector('.mt-glyph').textContent, '≠');
  assert.equal(items[1].getAttribute('aria-label'), 'Not equal to');
  items[1].click();
  assert.deepEqual(calls.symbols.map(entry => entry.char), ['≠']);
  assert.equal(toolbar.statusEl.textContent, 'Inserted Not equal to');
  const matrixTrigger = toolbar.root.querySelectorAll('.mt-template-trigger')[1];
  matrixTrigger.click();
  assert.equal(doc.body.querySelectorAll('[role="menuitem"]').length, 1);
  doc.body.querySelector('[role="menuitem"]').click();
  assert.equal(calls.templates.length, 1);
  assert.equal(calls.templates[0].spec.template, 'matrix');
  toolbar.destroy();
});

test('symbol menus can mix symbol glyphs and template picks', () => {
  const host = freshHost();
  const picks = { templates: [], symbols: [] };
  const toolbar = mountClassicToolbar(host, {
    data: { symbolMenus: [{ id: 'accents', label: 'Embellishments', symbols: [{ char: '´', name: 'Acute accent' }, { id: 'hat', name: 'Hat', spec: { template: 'accent', props: { kind: 'hat' }, slots: 1 } }] }] },
    onInsertTemplate: spec => picks.templates.push(spec),
    onInsertSymbol: char => picks.symbols.push(char),
  });
  toolbar.root.querySelector('.mt-symbol-trigger').click();
  const items = doc.body.querySelectorAll('[role="menuitem"]');
  assert.equal(items.length, 2);
  assert.ok(items[0].querySelector('.mt-glyph'));
  assert.ok(items[1].querySelector('.mt-preview svg'));
  items[1].click();
  assert.equal(picks.templates.length, 1);
  assert.equal(picks.templates[0].template, 'accent');
  toolbar.root.querySelector('.mt-symbol-trigger').click();
  doc.body.querySelectorAll('[role="menuitem"]')[0].click();
  assert.deepEqual(picks.symbols, ['´']);
  toolbar.destroy();
});

test('one-click small bar inserts symbols and templates without opening a menu', () => {
  const { toolbar, calls } = mountSample();
  const buttons = toolbar.root.querySelectorAll('[data-mt-role="small"]');
  buttons[0].click();
  buttons[1].click();
  assert.deepEqual(calls.symbols.map(entry => entry.char), ['π']);
  assert.equal(calls.templates.length, 1);
  assert.equal(calls.templates[0].spec.template, 'frac');
  assert.equal(toolbar.getOpenMenu(), null);
  assert.equal(doc.body.querySelector('.mt-menu'), null);
  toolbar.destroy();
});

test('tabs switch panels, expressions insert and tab small bar works', () => {
  const { toolbar, calls } = mountSample();
  const tabs = toolbar.root.querySelectorAll('[role="tab"]');
  toolbar.root.querySelector('[data-mt-role="expression"]').click();
  assert.equal(calls.expressions.length, 1);
  assert.equal(calls.expressions[0].expr.name, 'cos inverse theta');
  assert.equal(calls.expressions[0].meta.tab.id, 'trig');
  const tabSmall = toolbar.root.querySelectorAll('[data-mt-role="small"][data-mt-scope="tab"]');
  tabSmall[0].click();
  assert.deepEqual(calls.symbols.map(entry => entry.char), ['θ']);
  tabs[1].click();
  assert.equal(toolbar.getOpenMenu(), null);
  assert.equal(toolbar.root.querySelectorAll('[role="tab"]')[1].getAttribute('aria-selected'), 'true');
  assert.equal(toolbar.root.querySelectorAll('[data-mt-role="expression"]').length, 0);
  const add = toolbar.root.querySelector('[data-mt-role="add-expression"]');
  assert.ok(add);
  add.click();
  assert.deepEqual(calls.added, ['fill-1']);
  assert.equal(toolbar.statusEl.textContent, 'Saved expression');
  assert.equal(toolbar.root.querySelectorAll('[data-mt-role="small"][data-mt-scope="tab"]').length, 0);
  toolbar.destroy();
});

test('keyboard: trigger arrows open menus, arrows move, Escape closes and restores focus', () => {
  const { toolbar } = mountSample();
  const trigger = toolbar.root.querySelectorAll('.mt-template-trigger')[0];
  trigger.focus();
  trigger.dispatchEvent(new ShimEvent('keydown', { bubbles: true, key: 'ArrowDown' }));
  assert.deepEqual(toolbar.getOpenMenu(), { kind: 'templates', id: 'fractions' });
  let items = doc.body.querySelectorAll('[role="menuitem"]');
  assert.equal(doc.activeElement, items[0]);
  doc.activeElement.dispatchEvent(new ShimEvent('keydown', { bubbles: true, key: 'ArrowRight' }));
  assert.equal(doc.activeElement, items[1]);
  doc.activeElement.dispatchEvent(new ShimEvent('keydown', { bubbles: true, key: 'End' }));
  assert.equal(doc.activeElement, items[2]);
  doc.activeElement.dispatchEvent(new ShimEvent('keydown', { bubbles: true, key: 'Home' }));
  assert.equal(doc.activeElement, items[0]);
  doc.activeElement.dispatchEvent(new ShimEvent('keydown', { bubbles: true, key: 'ArrowLeft' }));
  assert.equal(doc.activeElement, items[2]);
  doc.activeElement.dispatchEvent(new ShimEvent('keydown', { bubbles: true, key: 'Escape' }));
  assert.equal(toolbar.getOpenMenu(), null);
  assert.equal(doc.activeElement, trigger);
  trigger.dispatchEvent(new ShimEvent('keydown', { bubbles: true, key: 'ArrowUp' }));
  items = doc.body.querySelectorAll('[role="menuitem"]');
  assert.equal(doc.activeElement, items[items.length - 1]);
  doc.activeElement.dispatchEvent(new ShimEvent('keydown', { bubbles: true, key: 'Tab' }));
  assert.equal(toolbar.getOpenMenu(), null);
  assert.equal(doc.activeElement, trigger);
  toolbar.destroy();
});

test('outside pointer maintains single open menu and closes it', () => {
  const { toolbar } = mountSample();
  const [first, second] = toolbar.root.querySelectorAll('.mt-template-trigger');
  first.click();
  assert.equal(doc.body.querySelectorAll('.mt-menu').length, 1);
  second.click();
  assert.deepEqual(toolbar.getOpenMenu(), { kind: 'templates', id: 'matrix' });
  assert.equal(doc.body.querySelectorAll('.mt-menu').length, 1);
  const outside = doc.createElement('div');
  doc.body.appendChild(outside);
  outside.dispatchEvent(new ShimEvent('pointerdown', { bubbles: true }));
  assert.equal(toolbar.getOpenMenu(), null);
  assert.equal(doc.body.querySelectorAll('.mt-menu').length, 0);
  first.click();
  first.dispatchEvent(new ShimEvent('pointerdown', { bubbles: true }));
  assert.ok(toolbar.getOpenMenu());
  first.click();
  assert.equal(toolbar.getOpenMenu(), null);
  toolbar.destroy();
  assert.equal(doc.body.querySelectorAll('.mt-menu-layer').length >= 0, true);
});

test('two toolbar instances keep separate menus and unique element ids', () => {
  const a = mountSample();
  const b = mountSample();
  assert.notEqual(a.toolbar.root.querySelector('.mt-tab').id, b.toolbar.root.querySelector('.mt-tab').id);
  a.toolbar.root.querySelector('.mt-template-trigger').click();
  const menuA = doc.body.querySelector('.mt-menu');
  b.toolbar.root.querySelector('.mt-template-trigger').click();
  const menus = doc.body.querySelectorAll('.mt-menu');
  assert.equal(menus.length, 1);
  assert.notEqual(menuA.id, menus[0].id);
  assert.ok(menus[0].id.startsWith(b.toolbar.prefix));
  a.toolbar.destroy();
  b.toolbar.destroy();
});

test('empty data hides the toolbar and refresh keeps the active tab', () => {
  const host = freshHost();
  const empty = mountClassicToolbar(host, { data: {} });
  assert.equal(empty.root.hidden, true);
  empty.destroy();
  const { toolbar } = mountSample();
  toolbar.setActiveTab('fill-1');
  assert.equal(toolbar.root.querySelectorAll('[role="tab"]')[1].getAttribute('aria-selected'), 'true');
  toolbar.refresh();
  assert.equal(toolbar.activeTabId, 'fill-1');
  assert.equal(toolbar.root.querySelectorAll('[role="tab"]')[1].getAttribute('aria-selected'), 'true');
  toolbar.setActiveTab('missing');
  assert.equal(toolbar.activeTabId, 'fill-1');
  toolbar.destroy();
});

test('fallback user tab store persists expressions and removes them', () => {
  const memory = new Map();
  const storage = { getItem: key => (memory.has(key) ? memory.get(key) : null), setItem: (key, value) => memory.set(key, String(value)) };
  const store = createFallbackUserTabStore(storage);
  assert.deepEqual(store.getTabs().map(tab => tab.name), ['Fill 1', 'Fill 2']);
  assert.equal(store.addExpression('fill-2', { name: 'x squared', latex: 'x^2' }), true);
  assert.equal(store.addExpression('fill-2', { name: 'y squared', latex: 'y^2' }), true);
  assert.equal(store.addExpression('missing', { name: 'no', latex: 'z' }), false);
  assert.ok(memory.has(USER_TABS_STORAGE_KEY));
  assert.equal(store.getTabs()[1].expressions.length, 2);
  assert.equal(store.getTabs()[1].expressions[0].name, 'y squared');
  assert.equal(store.removeExpression('fill-2', 0), true);
  assert.equal(store.getTabs()[1].expressions.length, 1);
  assert.equal(store.removeExpression('fill-2', 9), false);
  assert.equal(store.getTabs()[0].expressions.length, 0);
});

test('wiring inserts picks into an editor and persists fill-tab expressions', () => {
  const memory = new Map();
  const storage = { getItem: key => (memory.has(key) ? memory.get(key) : null), setItem: (key, value) => memory.set(key, String(value)) };
  const inserted = { templates: [], symbols: [], nodes: [] };
  const editor = {
    doc: { children: [{ type: 'char', value: 'x' }] },
    insertTemplate(spec) { inserted.templates.push(spec); },
    insertSymbol(char) { inserted.symbols.push(char); },
    insertNodes(nodes) { inserted.nodes.push(nodes); },
    getLatex() { return 'x^2'; },
    focus() {},
  };
  const host = freshHost();
  const wired = mountClassicToolbarForEditor(host, { editor, storage, getExpressionName: () => 'My formula' });
  const { toolbar } = wired;
  assert.equal(toolbar.root.querySelectorAll('.mt-template-trigger').length, TEMPLATE_MENUS.length);
  assert.equal(toolbar.root.querySelectorAll('.mt-symbol-trigger').length, SYMBOL_MENUS.length);
  assert.equal(toolbar.root.querySelectorAll('.mt-small-btn').length >= SMALL_BAR.length, true);
  const tabNames = toolbar.root.querySelectorAll('.mt-tab').map(tab => tab.textContent);
  for (const name of TABBED_BARS.map(tab => tab.name)) assert.ok(tabNames.includes(name), name);
  assert.ok(tabNames.includes('Fill 1'));
  assert.ok(tabNames.includes('Fill 2'));
  assert.ok(tabNames.length >= TABBED_BARS.length + 2);

  const insertCount = () => inserted.templates.length + inserted.symbols.length + inserted.nodes.length;
  toolbar.root.querySelector('.mt-template-trigger').click();
  doc.body.querySelector('[role="menuitem"]').click();
  assert.equal(inserted.templates.length, 1);
  let before = insertCount();
  toolbar.root.querySelector('.mt-symbol-trigger').click();
  doc.body.querySelector('[role="menuitem"]').click();
  assert.ok(insertCount() > before, 'symbol menu item inserted a character or template');
  before = insertCount();
  toolbar.root.querySelector('.mt-small-btn').click();
  assert.ok(insertCount() > before, 'small bar button inserted a character or template');

  const trigTab = [...toolbar.root.querySelectorAll('[role="tab"]')].find(tab => tab.dataset.mtTab === 'trig');
  trigTab.click();
  before = inserted.nodes.length;
  toolbar.root.querySelector('[data-mt-role="expression"]').click();
  assert.ok(inserted.nodes.length > before, 'tab expression inserted nodes');
  assert.ok(inserted.nodes[inserted.nodes.length - 1].length > 0);

  toolbar.setActiveTab('fill-1');
  toolbar.root.querySelector('[data-mt-role="add-expression"]').click();
  let fill = wired.toolbar.data.tabs.find(tab => tab.id === 'fill-1');
  assert.equal(fill.expressions.length, 1);
  assert.equal(fill.expressions[0].name, 'My formula');
  assert.ok(fill.expressions[0].ast.length > 0);
  assert.ok(memory.size > 0, 'saving an expression writes to browser storage');
  assert.equal(toolbar.root.querySelectorAll('[data-mt-role="expression"]').length, 1);

  const secondHost = freshHost();
  const second = mountClassicToolbarForEditor(secondHost, { editor, storage });
  const restored = second.toolbar.data.tabs.find(tab => tab.id === 'fill-1');
  assert.equal(restored.expressions.length, 1);
  assert.equal(restored.expressions[0].name, 'My formula');

  second.toolbar.setActiveTab('fill-1');
  second.toolbar.root.querySelector('[data-mt-role="remove-expression"]').click();
  assert.equal(second.toolbar.data.tabs.find(tab => tab.id === 'fill-1').expressions.length, 0);
  second.toolbar.destroy();
  toolbar.destroy();
});

test('insertExpression handles LaTeX, AST nodes and template specs', () => {
  const inserted = { templates: [], symbols: [], nodes: [] };
  const editor = {
    insertTemplate(spec) { inserted.templates.push(spec); },
    insertSymbol(char) { inserted.symbols.push(char); },
    insertNodes(nodes) { inserted.nodes.push(nodes); },
  };
  assert.equal(insertExpression(editor, { latex: '\\frac{1}{2}' }), true);
  assert.equal(inserted.nodes.length, 1);
  assert.equal(insertExpression(editor, { ast: { type: 'char', value: 'x' } }), true);
  assert.equal(insertExpression(editor, { ast: { type: 'math', children: [{ type: 'char', value: 'y' }] } }), true);
  assert.equal(insertExpression(editor, { spec: { template: 'root', props: {}, slots: 1 } }), true);
  assert.equal(inserted.templates.length, 1);
  assert.equal(insertExpression(editor, {}), false);
  assert.equal(insertExpression(null, { latex: 'x' }), false);
});

test('toolbar styles cover themes, focus rings and small screens', () => {
  const css = fs.readFileSync(path.join(ROOT, 'app/styles/classic-toolbar.css'), 'utf8');
  assert.match(css, /\.classic-toolbar\s*\{/);
  assert.match(css, /\.mt-menu\s*\{[^}]*position:\s*fixed/s);
  assert.match(css, /html\[data-contrast="high"\]/);
  assert.match(css, /@media \(max-width: 480px\)/);
  assert.match(css, /:focus-visible/);
  assert.ok(css.includes('var(--surface'));
  assert.ok(css.includes('var(--primary'));
  const html = fs.readFileSync(path.join(ROOT, 'app/index.html'), 'utf8');
  assert.ok(html.includes('rel="stylesheet" href="./styles/classic-toolbar.css"'));
  assert.ok(html.includes('id="classic-toolbar"'));
  const hostIndex = html.indexOf('id="classic-toolbar"');
  const toolbarIndex = html.indexOf('class="editor-toolbar"');
  assert.ok(hostIndex > 0 && toolbarIndex > hostIndex, 'toolbar mounts above the existing editor toolbar');
  const app = fs.readFileSync(path.join(ROOT, 'app/js/app.js'), 'utf8');
  assert.ok(app.includes('mountClassicToolbarForEditor'));
  assert.ok(app.includes('initClassicToolbar()'));
});
