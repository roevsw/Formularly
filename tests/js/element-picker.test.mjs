/**
 * Periodic table data, search, formatting and interactive component tests.
 * Runs with `node --test tests/js/element-picker.test.mjs` (Node 20+, no
 * third-party packages); the component is exercised against the small DOM
 * shim in dom-shim.mjs, and the browser paths are covered by the end-to-end
 * browser suites.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { installDom, ShimEvent } from './dom-shim.mjs';
import * as P from '../../app/js/core/element-picker-data.js';
import { ElementPicker, createElementPicker } from '../../app/js/ui/element-picker.js';
import { insertElementIntoEditor, bindElementPickerToEditor } from '../../app/js/ui/element-picker-wiring.js';
import { initElementPickerPanel, getElementPicker, destroyElementPickerPanel } from '../../app/js/ui/element-picker-panel.js';
import * as A from '../../app/js/core/ast.js';
import { toLatex } from '../../app/js/core/latex.js';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
// The chemistry module ships with the app; when the table is tested in place
// alongside it, the two element lists must agree symbol for symbol.
const CHEM_SYMBOLS = fs.existsSync(path.join(ROOT, 'app/js/core/chemistry.js'))
  ? (await import('../../app/js/core/chemistry.js')).ELEMENT_SYMBOLS
  : null;

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------
function mount(options = {}) {
  const doc = installDom();
  const host = doc.createElement('div');
  doc.body.appendChild(host);
  const inserts = [];
  const selects = [];
  const table = createElementPicker(host, {
    onInsert: (el, meta) => inserts.push({ symbol: el.symbol, z: el.z, source: meta.source }),
    onSelect: (el, meta) => selects.push({ symbol: el.symbol, z: el.z, source: meta.source }),
    ...options,
  });
  return { doc, host, table, inserts, selects };
}

function key(doc, target, k, init = {}) {
  const ev = new ShimEvent('keydown', { key: k, bubbles: true, ...init });
  target.dispatchEvent(ev);
  return ev;
}

function click(node) {
  node.click();
}

// ---------------------------------------------------------------------------
// Data
// ---------------------------------------------------------------------------
test('data: all 118 elements with valid layout, symbols and electron configurations', () => {
  assert.equal(P.ELEMENTS.length, 118);
  const report = P.validateElements();
  assert.deepEqual(report.errors, []);
  assert.equal(report.ok, true);
  // Chemistry module and table agree on the element list and order.
  if (CHEM_SYMBOLS) assert.deepEqual(P.ELEMENT_SYMBOLS, CHEM_SYMBOLS);
  // Every Z appears once, symbols and names are unique.
  assert.equal(new Set(P.ELEMENTS.map(e => e.z)).size, 118);
  assert.equal(new Set(P.ELEMENTS.map(e => e.symbol)).size, 118);
  assert.equal(new Set(P.ELEMENTS.map(e => e.name)).size, 118);
  // Elements without a standard atomic weight use bracketed mass numbers.
  assert.equal(P.elementByZ(43).massNumberOnly, true);
  assert.equal(P.elementByZ(43).weightText, '[98]');
  assert.equal(P.elementByZ(115).weightText, '[286]');
  assert.equal(P.elementByZ(118).weightText, '[295]');
  for (const el of P.ELEMENTS) {
    if (!el.massNumberOnly) assert.ok(el.weightText && !el.weightText.includes('['), el.symbol);
  }
});

test('data: CIAAW 2024 abridged atomic weights for common elements', () => {
  const expected = {
    H: 1.008, C: 12.011, N: 14.007, O: 15.999, Na: 22.99, Mg: 24.305, Al: 26.982,
    Si: 28.085, P: 30.974, S: 32.06, Cl: 35.45, K: 39.098, Ca: 40.078, Fe: 55.845,
    Cu: 63.546, Zn: 65.38, Ag: 107.87, I: 126.9, Au: 196.97, Pb: 207.2, U: 238.03,
  };
  for (const [sym, weight] of Object.entries(expected)) {
    assert.equal(P.elementBySymbol(sym).weight, weight, sym);
  }
  assert.equal(P.elementBySymbol('H').weightText, '1.0080');
  assert.equal(P.elementBySymbol('Na').weightText, '22.990');
  assert.equal(P.elementBySymbol('Cl').weightText, '35.45');
  assert.equal(P.elementBySymbol('Ca').weightText, '40.078');
  assert.equal(P.elementBySymbol('O').weightUncertainty, 0.001);
});

test('data: 18-column layout, lanthanides and actinides in two 15-cell rows', () => {
  const pos = sym => {
    const el = P.elementBySymbol(sym);
    return [el.row, el.col, el.period, el.group, el.block, el.table];
  };
  assert.deepEqual(pos('H'), [1, 1, 1, 1, 's', 'main']);
  assert.deepEqual(pos('He'), [1, 18, 1, 18, 's', 'main']);
  assert.deepEqual(pos('Li'), [2, 1, 2, 1, 's', 'main']);
  assert.deepEqual(pos('B'), [2, 13, 2, 13, 'p', 'main']);
  assert.deepEqual(pos('Ne'), [2, 18, 2, 18, 'p', 'main']);
  assert.deepEqual(pos('Fe'), [4, 8, 4, 8, 'd', 'main']);
  assert.deepEqual(pos('Kr'), [4, 18, 4, 18, 'p', 'main']);
  assert.deepEqual(pos('Cs'), [6, 1, 6, 1, 's', 'main']);
  assert.deepEqual(pos('Ba'), [6, 2, 6, 2, 's', 'main']);
  assert.deepEqual(pos('Hf'), [6, 4, 6, 4, 'd', 'main']);
  assert.deepEqual(pos('Rn'), [6, 18, 6, 18, 'p', 'main']);
  assert.deepEqual(pos('Fr'), [7, 1, 7, 1, 's', 'main']);
  assert.deepEqual(pos('Ra'), [7, 2, 7, 2, 's', 'main']);
  assert.deepEqual(pos('Rf'), [7, 4, 7, 4, 'd', 'main']);
  assert.deepEqual(pos('Og'), [7, 18, 7, 18, 'p', 'main']);
  assert.deepEqual(pos('La'), [8, 3, 6, null, 'f', 'lanthanide']);
  assert.deepEqual(pos('Lu'), [8, 17, 6, null, 'f', 'lanthanide']);
  assert.deepEqual(pos('Ac'), [9, 3, 7, null, 'f', 'actinide']);
  assert.deepEqual(pos('Lr'), [9, 17, 7, null, 'f', 'actinide']);

  const rows = P.buildGridRows();
  assert.equal(rows.length, 9);
  for (let i = 0; i < 7; i++) {
    assert.equal(rows[i].kind, 'period');
    assert.equal(rows[i].row, i + 1);
    assert.equal(rows[i].cells.length, 18);
  }
  assert.equal(rows[7].cells.length, 15);
  assert.equal(rows[8].cells.length, 15);
  const count = type => rows.flatMap(r => r.cells).filter(c => c.type === type).length;
  assert.equal(count('element'), 118);
  assert.equal(count('placeholder'), 2);
  assert.equal(count('empty'), 126 - 88 - 2);
  // Placeholders sit at group 3 of periods 6 and 7 and point at the first element of each series.
  const phs = rows.flatMap(r => r.cells).filter(c => c.type === 'placeholder').map(c => c.placeholder);
  assert.deepEqual(phs.map(p => [p.id, p.row, p.col, p.firstZ, p.label]), [
    ['lanthanides', 6, 3, 57, '57–71'],
    ['actinides', 7, 3, 89, '89–103'],
  ]);
  // No element shares a cell with another element or a placeholder.
  const keys = new Set();
  for (const el of P.ELEMENTS) {
    const k = `${el.row}:${el.col}`;
    assert.equal(keys.has(k), false, `collision ${k}`);
    keys.add(k);
  }
});

test('data: electron configurations are normalised, sorted and predicted where needed', () => {
  const cfg = sym => P.elementBySymbol(sym).electronConfiguration;
  assert.equal(cfg('Fe'), '[Ar] 3d6 4s2');
  assert.equal(cfg('Cu'), '[Ar] 3d10 4s1');
  assert.equal(cfg('Cr'), '[Ar] 3d5 4s1');
  assert.equal(cfg('Au'), '[Xe] 4f14 5d10 6s1');
  assert.equal(cfg('La'), '[Xe] 5d1 6s2');
  assert.equal(cfg('U'), '[Rn] 5f3 6d1 7s2');
  assert.equal(P.elementBySymbol('Og').configPredicted, true);
  assert.equal(P.elementBySymbol('Fe').configPredicted, false);
  // Sum of electrons equals Z for every element.
  const cores = { He: 2, Ne: 10, Ar: 18, Kr: 36, Xe: 54, Rn: 86 };
  for (const el of P.ELEMENTS) {
    const m = /^\[([A-Z][a-z]?)\]\s*(.*)$/.exec(el.electronConfiguration);
    let total = 0;
    let rest = el.electronConfiguration;
    if (m) { total += cores[m[1]]; rest = m[2]; }
    for (const om of rest.matchAll(/(\d)[spdf](\d+)/g)) total += Number(om[2]);
    assert.equal(total, el.z, el.symbol);
  }
});

test('data: categories cover every element and match the filter legend', () => {
  assert.equal(P.CATEGORIES.length, 10);
  const total = Object.values(P.CATEGORY_COUNTS).reduce((a, b) => a + b, 0);
  assert.equal(total, 118);
  assert.deepEqual(P.CATEGORIES.map(c => c.id), [
    'alkali-metal', 'alkaline-earth-metal', 'transition-metal', 'post-transition-metal',
    'metalloid', 'nonmetal', 'halogen', 'noble-gas', 'lanthanide', 'actinide',
  ]);
  assert.equal(P.CATEGORY_COUNTS['alkali-metal'], 6);
  assert.equal(P.CATEGORY_COUNTS['noble-gas'], 7);
  assert.equal(P.CATEGORY_COUNTS['lanthanide'], 15);
  assert.equal(P.CATEGORY_COUNTS['actinide'], 15);
  for (const el of P.ELEMENTS) assert.ok(P.categoryLabel(el.category), el.symbol);
  assert.equal(P.categoryLabel('noble-gas'), 'Noble gas');
  assert.equal(P.categoryLabel('unknown'), 'unknown');
});

test('data: physical properties and oxidation states', () => {
  const o = P.elementBySymbol('O');
  assert.equal(o.electronegativity, 3.44);
  assert.deepEqual(o.oxidationStates, [-2, -1, 1, 2]);
  assert.equal(o.state, 'gas');
  assert.equal(o.meltingPoint, 54.36);
  assert.equal(o.boilingPoint, 90.2);
  assert.equal(o.discovered, '1774');
  assert.equal(P.elementBySymbol('Mn').oxidationStates.includes(7), true);
  assert.equal(P.elementBySymbol('Fe').group, 8);
  assert.equal(P.elementBySymbol('He').electronegativity, null);
  assert.equal(P.elementBySymbol('He').oxidationStates[0], 0);
  assert.equal(P.elementBySymbol('Br').state, 'liquid');
  assert.equal(P.elementBySymbol('Hg').state, 'liquid');
  assert.equal(P.elementBySymbol('Og').statePredicted, true);
  assert.equal(P.elementBySymbol('Fe').name, 'Iron');
});

test('lookup: atomic number, symbol in any case, name, and misses', () => {
  assert.equal(P.elementByZ(8).symbol, 'O');
  assert.equal(P.elementByZ('26').symbol, 'Fe');
  assert.equal(P.elementByZ(0), null);
  assert.equal(P.elementByZ(119), null);
  assert.equal(P.elementByZ(1.5), null);
  assert.equal(P.elementBySymbol('fe').z, 26);
  assert.equal(P.elementBySymbol('FE').z, 26);
  assert.equal(P.elementBySymbol(' Na ').z, 11);
  assert.equal(P.elementBySymbol('Xx'), null);
  assert.equal(P.lookupElement('gold').symbol, 'Au');
  assert.equal(P.lookupElement('GOLD').symbol, 'Au');
  assert.equal(P.lookupElement('79').symbol, 'Au');
  assert.equal(P.lookupElement('hydrogen').z, 1);
  assert.equal(P.lookupElement(''), null);
  assert.equal(P.lookupElement('unobtainium'), null);
});

test('search: relevance ordering and combined filters', () => {
  assert.deepEqual(P.searchElements({ query: 'gold' }).map(e => e.symbol), ['Au']);
  assert.deepEqual(P.searchElements({ query: 'fe' }).map(e => e.symbol).slice(0, 2), ['Fe', 'Fm']);
  assert.deepEqual(P.searchElements({ query: '26' }).map(e => e.symbol), ['Fe']);
  assert.equal(P.searchElements({ query: 'oxygen' })[0].symbol, 'O');
  assert.deepEqual(P.searchElements({ query: 'noble' }).map(e => e.symbol), ['He', 'Ne', 'Ar', 'Kr', 'Xe', 'Rn', 'Og']);
  assert.equal(P.searchElements({ category: 'noble-gas' }).length, 7);
  assert.equal(P.searchElements({ category: 'lanthanide' }).length, 15);
  assert.equal(P.searchElements({ category: 'actinide' }).length, 15);
  assert.equal(P.searchElements({ period: 2 }).length, 8);
  assert.equal(P.searchElements({ period: 1 }).length, 2);
  assert.equal(P.searchElements({ block: 'f' }).length, 30);
  assert.equal(P.searchElements({ block: 's' }).length, 14);
  assert.equal(P.searchElements({ state: 'liquid' }).map(e => e.symbol).join(','), 'Br,Hg');
  assert.equal(P.searchElements({ group: 1 }).map(e => e.symbol).join(','), 'H,Li,Na,K,Rb,Cs,Fr');
  assert.equal(P.searchElements({ group: 18 }).length, 7);
  // Combined filters intersect.
  assert.deepEqual(P.searchElements({ query: 'og', category: 'noble-gas' }).map(e => e.symbol), ['Og']);
  assert.deepEqual(P.searchElements({ query: 'br', category: 'halogen' }).map(e => e.symbol), ['Br']);
  assert.deepEqual(P.searchElements({ category: 'noble-gas', state: 'liquid' }), []);
  assert.equal(P.searchElements({ query: 'zzz' }).length, 0);
  // Empty filters return everything in atomic-number order.
  const all = P.searchElements({});
  assert.equal(all.length, 118);
  assert.equal(all[0].z, 1);
  assert.equal(all[117].z, 118);
  assert.equal(P.matchesQuery(P.elementByZ(26), 'fe'), true);
  assert.equal(P.matchesQuery(P.elementByZ(26), 'gold'), false);
  assert.equal(P.hasActiveFilter({}), false);
  assert.equal(P.hasActiveFilter({ query: '  ' }), false);
  assert.equal(P.hasActiveFilter({ query: 'x' }), true);
  assert.equal(P.hasActiveFilter({ category: 'halogen' }), true);
  assert.equal(P.hasActiveFilter({ period: 2 }), true);
});

test('formatting: weights, configurations, oxidation states, temperatures and labels', () => {
  const o = P.elementByZ(8);
  const tc = P.elementByZ(43);
  const og = P.elementByZ(118);
  assert.equal(P.formatAtomicWeight(o), '15.999 u');
  assert.equal(P.formatAtomicWeight(o, { unit: false }), '15.999');
  assert.equal(P.formatAtomicWeight(tc), '[98] u');
  assert.equal(P.formatWeightValue(tc), '[98]');
  assert.equal(P.formatWeightUncertainty(o), '± 0.001');
  assert.equal(P.formatWeightUncertainty(tc), '');
  assert.equal(P.formatElectronConfiguration(o), '[He] 2s2 2p4');
  assert.equal(P.formatElectronConfiguration(og), '[Rn] 5f14 6d10 7s2 7p6 (predicted)');
  assert.equal(P.electronConfigurationHtml(o), '[He] 2s<sup>2</sup> 2p<sup>4</sup>');
  assert.equal(P.electronConfigurationHtml(og).includes('<span class="ep-note">(predicted)</span>'), true);
  assert.equal(P.formatElectronegativity(o), '3.44');
  assert.equal(P.formatElectronegativity(P.elementByZ(20)), '1.00');
  assert.equal(P.formatElectronegativity(P.elementByZ(2)), '—');
  assert.equal(P.formatOxidationStates(P.elementByZ(25)), '+2, +3, +4, +6, +7');
  assert.equal(P.formatOxidationStates(o), '\u22122, \u22121, +1, +2');
  assert.equal(P.formatOxidationStates(P.elementByZ(2)), '0');
  assert.equal(P.formatOxidationStates(P.elementByZ(113)), '—');
  assert.equal(P.formatState(o), 'Gas');
  assert.equal(P.formatState(P.elementByZ(35)), 'Liquid');
  assert.equal(P.formatState(og), 'Gas (predicted)');
  assert.equal(P.formatTemperature(54.36), '54.36 K (\u2212218.79 °C)');
  assert.equal(P.formatTemperature(273.15), '273.15 K (0 °C)');
  assert.equal(P.formatTemperature(null), '—');
  assert.equal(P.formatTemperature(100, { celsius: false }), '100 K');
  assert.equal(P.formatDensity(o), '0.001429 g/cm³');
  assert.equal(P.formatDensity(P.elementByZ(26)), '7.874 g/cm³');
  assert.equal(P.formatDensity(P.elementByZ(79)), '19.282 g/cm³');
  assert.equal(P.formatDensity(og), '—');
  assert.equal(P.formatDiscovered(o), '1774');
  assert.equal(P.formatDiscovered(P.elementByZ(6)), 'Ancient');
  assert.equal(P.formatGroup(P.elementByZ(26)), '8');
  assert.equal(P.formatGroup(P.elementByZ(57)), '—');
  assert.equal(P.formatPeriod(P.elementByZ(57)), '6');
  assert.equal(P.formatBlock(P.elementByZ(26)), 'd-block');
  assert.equal(P.formatBlock(P.elementByZ(57)), 'f-block');
  assert.equal(P.elementAriaLabel(o), 'Oxygen, O, atomic number 8, atomic weight 15.999 u');
  assert.equal(P.elementTitle(o), 'Oxygen (O) · Nonmetal · 15.999 u');
  assert.equal(P.describeElement(o), 'Oxygen (O), Z = 8, 15.999 u');
});

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------
test('component: mounts the full table, filters, search and detail panel', () => {
  const { doc, host, table, inserts, selects } = mount();
  assert.ok(table instanceof ElementPicker);
  assert.equal(host.querySelectorAll('.ep-el').length, 118);
  assert.equal(host.querySelectorAll('.ep-placeholder').length, 2);
  assert.equal(host.querySelectorAll('.ep-group').length, 18);
  assert.equal(host.querySelectorAll('.ep-row').length, 10); // header + 7 periods + 2 series
  assert.equal(host.querySelectorAll('.ep-chip').length, 11); // All + 10 categories
  const grid = host.querySelector('[role="grid"]');
  assert.equal(grid.getAttribute('aria-rowcount'), '10');
  assert.equal(grid.getAttribute('aria-colcount'), '18');
  assert.equal(host.querySelectorAll('[role="gridcell"]').length, 120); // 118 + 2 placeholders

  // Roving tabindex starts on hydrogen, exactly one tab stop inside the grid.
  const h = host.querySelector('.ep-el[data-z="1"]');
  const he = host.querySelector('.ep-el[data-z="2"]');
  assert.equal(h.getAttribute('tabindex'), '0');
  assert.equal(he.getAttribute('tabindex'), '-1');
  assert.equal(host.querySelectorAll('.ep-el[tabindex="0"]').length, 1);

  // Empty state before a selection.
  assert.equal(host.querySelectorAll('.ep-el.is-selected').length, 0);
  assert.equal(host.querySelector('.ep-detail-empty-title').textContent, 'No element selected');

  // Click oxygen inserts it and fills the detail panel.
  const oBtn = host.querySelector('.ep-el[data-z="8"]');
  click(oBtn);
  assert.deepEqual(inserts, [{ symbol: 'O', z: 8, source: 'click' }]);
  assert.deepEqual(selects.map(s => s.symbol), ['O']);
  assert.ok(oBtn.className.includes('is-selected'));
  assert.equal(oBtn.closest('.ep-cell').getAttribute('aria-selected'), 'true');
  assert.equal(oBtn.getAttribute('tabindex'), '0');
  assert.equal(host.querySelectorAll('.ep-el[tabindex="0"]').length, 1);
  assert.equal(host.querySelector('.ep-detail-name').textContent, 'Oxygen');
  assert.equal(host.querySelector('.ep-detail-symbol').textContent, 'O');
  assert.equal(host.querySelector('.ep-detail-z').textContent, '8');
  const detailText = host.querySelector('.ep-detail').textContent;
  for (const piece of ['Oxygen', 'Nonmetal', 'Period 2', 'Group 16', '15.999 u', '± 0.001', 'p-block',
    '[He] 2s2 2p4', '3.44', 'Pauling', '\u22122', 'Gas', '54.36 K (\u2212218.79 °C)', '0.001429 g/cm³', '1774']) {
    assert.ok(detailText.includes(piece), `detail is missing ${piece}: ${detailText}`);
  }
  assert.equal(host.querySelector('.ep-sr').textContent, 'Inserted O, Oxygen');
  // Detail stacks the configuration with real superscripts.
  assert.equal(host.querySelectorAll('.ep-detail sup').length, 2); // 2s^2 and 2p^4
});

test('component: detail insert and copy actions, and insertOnActivate=false', async () => {
  const { doc, host, table, inserts } = mount();
  // insertOnActivate false: clicking only selects.
  const t2 = mount({ insertOnActivate: false });
  click(t2.host.querySelector('.ep-el[data-z="26"]'));
  assert.equal(t2.inserts.length, 0);
  assert.equal(t2.host.querySelector('.ep-detail-name').textContent, 'Iron');
  click(t2.host.querySelector('[data-ep-action="insert"]'));
  assert.deepEqual(t2.inserts, [{ symbol: 'Fe', z: 26, source: 'detail' }]);

  // Detail insert button on the default table.
  click(host.querySelector('.ep-el[data-z="11"]'));
  click(host.querySelector('[data-ep-action="insert"]'));
  assert.deepEqual(inserts.map(i => i.symbol), ['Na', 'Na']);
  assert.equal(inserts[1].source, 'detail');

  // Copy uses the clipboard API when present; the button confirms with text.
  let copied = null;
  const originalNavigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: { clipboard: { writeText: async text => { copied = text; } } },
  });
  try {
    const copyBtn = host.querySelector('[data-ep-action="copy"]');
    click(copyBtn);
    await new Promise(resolve => setTimeout(resolve, 0));
    assert.equal(copied, 'Na');
    assert.equal(copyBtn.textContent, 'Copied');
  } finally {
    if (originalNavigator) Object.defineProperty(globalThis, 'navigator', originalNavigator);
    else delete globalThis.navigator;
  }
});

test('component: arrow keys, Home/End, placeholders and type-ahead', () => {
  const { doc, host, table, inserts } = mount();
  const active = () => doc.activeElement?.getAttribute('data-symbol') || (doc.activeElement?.getAttribute('data-placeholder') ? `ph:${doc.activeElement.getAttribute('data-placeholder')}` : doc.activeElement?.tagName);
  const h = host.querySelector('.ep-el[data-z="1"]');
  h.focus();
  assert.equal(active(), 'H');
  key(doc, doc.activeElement, 'ArrowDown');
  assert.equal(active(), 'Li');
  key(doc, doc.activeElement, 'ArrowDown');
  assert.equal(active(), 'Na');
  key(doc, doc.activeElement, 'ArrowRight');
  assert.equal(active(), 'Mg');
  key(doc, doc.activeElement, 'ArrowUp');
  assert.equal(active(), 'Be');
  key(doc, doc.activeElement, 'ArrowLeft');
  assert.equal(active(), 'Li');
  key(doc, doc.activeElement, 'End');
  assert.equal(active(), 'Ne'); // end of period 2
  key(doc, doc.activeElement, 'Home');
  assert.equal(active(), 'Li');
  key(doc, doc.activeElement, 'ArrowUp');
  assert.equal(active(), 'H');
  key(doc, doc.activeElement, 'ArrowLeft');
  assert.equal(active(), 'H'); // clamped at group 1

  // Ctrl+Home / Ctrl+End jump to the ends of the table; arrows never leave the grid.
  key(doc, doc.activeElement, 'Home', { ctrlKey: true });
  assert.equal(active(), 'H');
  key(doc, doc.activeElement, 'End', { ctrlKey: true });
  assert.equal(active(), 'Og');
  key(doc, doc.activeElement, 'ArrowRight');
  assert.equal(active(), 'Og');
  key(doc, doc.activeElement, 'ArrowDown');
  assert.equal(active(), 'Og');

  // Directional navigation must not insert.
  assert.equal(inserts.length, 0);

  // Lanthanide placeholder: keyboard activation jumps into the f-block row.
  const ba = host.querySelector('.ep-el[data-z="56"]');
  ba.focus();
  key(doc, doc.activeElement, 'ArrowRight');
  assert.equal(active(), 'ph:lanthanides');
  key(doc, doc.activeElement, 'ArrowDown');
  assert.equal(active(), 'La');
  key(doc, doc.activeElement, 'ArrowRight');
  assert.equal(active(), 'Ce');
  key(doc, doc.activeElement, 'ArrowDown');
  assert.equal(active(), 'Th');
  key(doc, doc.activeElement, 'ArrowUp');
  assert.equal(active(), 'Ce');
  key(doc, doc.activeElement, 'ArrowUp');
  assert.equal(active(), 'Rf'); // period 7 sits above the lanthanide row
  key(doc, doc.activeElement, 'ArrowUp');
  assert.equal(active(), 'Hf');
  key(doc, doc.activeElement, 'ArrowDown');
  assert.equal(active(), 'Rf');
  key(doc, doc.activeElement, 'ArrowDown');
  assert.equal(active(), 'Ce');
  key(doc, doc.activeElement, 'ArrowLeft');
  assert.equal(active(), 'La');
  key(doc, doc.activeElement, 'ArrowUp');
  assert.equal(active(), 'ph:lanthanides');
  key(doc, doc.activeElement, 'ArrowUp');
  assert.equal(active(), 'Y'); // group 3 above the lanthanide door
  key(doc, doc.activeElement, 'ArrowDown');
  assert.equal(active(), 'ph:lanthanides');
  key(doc, doc.activeElement, 'ArrowDown');
  assert.equal(active(), 'La');
  key(doc, doc.activeElement, 'ArrowDown');
  assert.equal(active(), 'Ac');
  key(doc, doc.activeElement, 'ArrowUp');
  assert.equal(active(), 'ph:actinides');
  key(doc, doc.activeElement, 'ArrowUp');
  assert.equal(active(), 'ph:lanthanides');
  key(doc, doc.activeElement, 'ArrowDown');
  assert.equal(active(), 'La');
  key(doc, doc.activeElement, 'ArrowRight');
  assert.equal(active(), 'Ce');
  key(doc, doc.activeElement, 'Home');
  assert.equal(active(), 'La');
  key(doc, doc.activeElement, 'End');
  assert.equal(active(), 'Lu');
  key(doc, doc.activeElement, 'ArrowDown');
  assert.equal(active(), 'Lr');
  key(doc, doc.activeElement, 'ArrowUp');
  assert.equal(active(), 'Lu');
  key(doc, doc.activeElement, 'ArrowUp');
  assert.equal(active(), 'Ts');
  key(doc, doc.activeElement, 'ArrowUp');
  assert.equal(active(), 'At');

  // Enter/Space activation and the actinide placeholder.
  const acPh = host.querySelector('.ep-placeholder[data-placeholder="actinides"]');
  acPh.focus();
  assert.equal(active(), 'ph:actinides');
  key(doc, doc.activeElement, 'Enter');
  assert.equal(active(), 'Ac');
  assert.equal(host.querySelector('.ep-detail-name').textContent, 'Actinium');
  key(doc, doc.activeElement, ' ');
  assert.deepEqual(inserts, [{ symbol: 'Ac', z: 89, source: 'keyboard' }]);
  assert.equal(table.selection.symbol, 'Ac');

  // Type-ahead by symbol and by atomic number.
  const feSearch = mount();
  feSearch.host.querySelector('.ep-el[data-z="1"]').focus();
  key(feSearch.doc, feSearch.doc.activeElement, 'f');
  assert.equal(feSearch.doc.activeElement.getAttribute('data-symbol'), 'F');
  key(feSearch.doc, feSearch.doc.activeElement, 'e');
  assert.equal(feSearch.doc.activeElement.getAttribute('data-symbol'), 'Fe');
  key(feSearch.doc, feSearch.doc.activeElement, '2');
  assert.equal(feSearch.doc.activeElement.getAttribute('data-symbol'), 'Co'); // next Z starting with 2 after Fe (26)
  key(feSearch.doc, feSearch.doc.activeElement, '6');
  assert.equal(feSearch.doc.activeElement.getAttribute('data-symbol'), 'Fe'); // 26
});

test('component: search, category filters, clear controls and announcements', () => {
  const { doc, host, table } = mount();
  const search = host.querySelector('.ep-search-input');
  const status = host.querySelector('.ep-status');
  assert.equal(status.textContent, 'Showing all 118 elements');
  assert.equal(host.querySelector('.ep-search-clear').hidden, true);
  assert.equal(host.querySelector('.ep-clear-filters').hidden, true);

  // Typing filters the grid and updates the status.
  search.value = 'gold';
  search.dispatchEvent(new ShimEvent('input', { bubbles: true }));
  assert.equal(status.textContent, '1 of 118 elements matching “gold”');
  assert.equal(host.querySelectorAll('.ep-el[data-match="true"]').length, 1);
  assert.equal(host.querySelector('.ep-el[data-z="79"]').getAttribute('data-match'), 'true');
  assert.equal(host.querySelector('.ep-el[data-z="8"]').getAttribute('data-match'), 'false');
  assert.equal(host.querySelector('.ep-search-clear').hidden, false);
  assert.equal(host.querySelector('.ep-clear-filters').hidden, false);

  // Enter selects and focuses the first match.
  key(doc, search, 'Enter');
  assert.equal(doc.activeElement.getAttribute('data-symbol'), 'Au');
  assert.equal(host.querySelector('.ep-detail-name').textContent, 'Gold');

  // Escape clears the query; a second Escape returns focus to the grid.
  key(doc, search, 'Escape');
  assert.equal(search.value, '');
  assert.equal(status.textContent, 'Showing all 118 elements');
  assert.equal(host.querySelectorAll('.ep-el[data-match="false"]').length, 0);

  // Category chips filter and toggle.
  const nobleChip = host.querySelector('.ep-chip[data-filter-category="noble-gas"]');
  click(nobleChip);
  assert.equal(status.textContent, '7 of 118 elements in Noble gas');
  assert.equal(nobleChip.getAttribute('aria-pressed'), 'true');
  assert.equal(host.querySelectorAll('.ep-el[data-match="true"]').length, 7);
  assert.equal(host.querySelector('.ep-el[data-z="2"]').getAttribute('data-match'), 'true');
  assert.equal(host.querySelector('.ep-el[data-z="1"]').getAttribute('data-match'), 'false');

  // Combined query + category, including an empty result.
  search.value = 'rn';
  search.dispatchEvent(new ShimEvent('input', { bubbles: true }));
  assert.equal(status.textContent, '1 of 118 elements matching “rn” in Noble gas');
  key(doc, search, 'Enter');
  assert.equal(doc.activeElement.getAttribute('data-symbol'), 'Rn');
  search.value = 'zzz';
  search.dispatchEvent(new ShimEvent('input', { bubbles: true }));
  assert.equal(status.textContent, 'No elements match the current search and filter.');
  assert.ok(status.className.includes('is-empty'));
  key(doc, search, 'Enter');
  assert.equal(host.querySelector('.ep-sr').textContent, 'No elements match your search.');

  // Search clear only clears the query; clear filters resets the category too.
  click(host.querySelector('.ep-search-clear'));
  assert.equal(search.value, '');
  assert.equal(status.textContent, '7 of 118 elements in Noble gas');
  click(host.querySelector('.ep-clear-filters'));
  assert.equal(status.textContent, 'Showing all 118 elements');
  assert.equal(nobleChip.getAttribute('aria-pressed'), 'false');
  assert.equal(host.querySelector('.ep-clear-filters').hidden, true);

  // Clicking the active chip again switches it off.
  click(nobleChip);
  click(nobleChip);
  assert.equal(status.textContent, 'Showing all 118 elements');

  // Escape inside the grid first lets the focused (selected) element go, then
  // clears active filters.
  click(nobleChip);
  const h = host.querySelector('.ep-el[data-z="1"]');
  h.focus();
  assert.equal(table.selection.symbol, 'H');
  key(doc, doc.activeElement, 'Escape');
  assert.equal(table.selection, null);
  assert.equal(status.textContent, '7 of 118 elements in Noble gas');
  key(doc, doc.activeElement, 'Escape');
  assert.equal(status.textContent, 'Showing all 118 elements');

  // "/" moves focus into the search box.
  host.querySelector('.ep-el[data-z="2"]').focus();
  key(doc, doc.activeElement, '/');
  assert.equal(doc.activeElement, search);
});

test('component: a selected element is let go by a group without it, Escape or a click on empty space', () => {
  const { doc, host, table, inserts } = mount();
  const status = host.querySelector('.ep-status');
  const carbon = host.querySelector('.ep-el[data-z="6"]');
  const selectedCount = () => host.querySelectorAll('.ep-el.is-selected').length;
  const detailEmpty = () => host.querySelector('.ep-detail-empty-title')?.textContent;

  // A group that contains the selected element keeps it.
  click(carbon);
  assert.equal(table.selection.symbol, 'C');
  click(host.querySelector('.ep-chip[data-filter-category="nonmetal"]'));
  assert.equal(table.selection.symbol, 'C');
  assert.ok(carbon.className.includes('is-selected'));

  // A group without it lets it go: no blue cell, the details are empty, and
  // the keyboard can still reach the table.
  const alkali = host.querySelector('.ep-chip[data-filter-category="alkali-metal"]');
  click(alkali);
  assert.equal(status.textContent, '6 of 118 elements in Alkali metal');
  assert.equal(table.selection, null);
  assert.equal(selectedCount(), 0);
  assert.equal(carbon.closest('.ep-cell').getAttribute('aria-selected'), 'false');
  assert.equal(detailEmpty(), 'No element selected');
  assert.equal(host.querySelectorAll('.ep-el[tabindex="0"]').length, 1);
  assert.equal(host.querySelector('.ep-sr').textContent, 'No element selected');

  // So does a search that leaves it out; a search that finds it keeps it.
  click(host.querySelector('.ep-clear-filters'));
  click(carbon);
  const search = host.querySelector('.ep-search-input');
  search.value = 'carb';
  search.dispatchEvent(new ShimEvent('input', { bubbles: true }));
  assert.equal(table.selection.symbol, 'C');
  search.value = 'gold';
  search.dispatchEvent(new ShimEvent('input', { bubbles: true }));
  assert.equal(table.selection, null);
  key(doc, search, 'Escape');
  assert.equal(search.value, '');

  // Escape on an element lets it go first, and keeps the group; a second
  // Escape then clears the group.
  click(alkali);
  const sodium = host.querySelector('.ep-el[data-z="11"]');
  click(sodium);
  sodium.focus();
  const first = key(doc, sodium, 'Escape');
  assert.equal(first.defaultPrevented, true);
  assert.equal(table.selection, null);
  assert.equal(status.textContent, '6 of 118 elements in Alkali metal');
  key(doc, sodium, 'Escape');
  assert.equal(status.textContent, 'Showing all 118 elements');

  // Escape works from a group button too (where the focus is after a click on it).
  click(carbon);
  const nonmetal = host.querySelector('.ep-chip[data-filter-category="nonmetal"]');
  click(nonmetal);
  key(doc, nonmetal, 'Escape');
  assert.equal(table.selection, null);
  click(nonmetal);

  // A click on empty space lets it go; clicks on the details or the controls keep it.
  click(carbon);
  click(host.querySelector('.ep-detail-name'));
  assert.equal(table.selection.symbol, 'C');
  click(host.querySelector('.ep-chip[data-filter-category=""]'));
  assert.equal(table.selection.symbol, 'C');
  click(host.querySelector('.ep-empty'));
  assert.equal(table.selection, null);
  assert.equal(selectedCount(), 0);
  click(carbon);
  click(status);
  assert.equal(table.selection, null);

  // Letting go never inserts anything.
  assert.deepEqual(inserts.map(i => i.symbol), ['C', 'C', 'Na', 'C', 'C', 'C']);
});

test('component: API methods, options, events and teardown', () => {
  const { doc, host, table, inserts, selects } = mount({ initialSelection: 'Fe' });
  assert.equal(table.selection.symbol, 'Fe');
  assert.equal(host.querySelector('.ep-detail-name').textContent, 'Iron');
  assert.equal(host.querySelector('.ep-el[data-z="26"]').getAttribute('tabindex'), '0');
  assert.equal(inserts.length, 0);

  // select() is silent for inserts and fires onSelect only on change.
  const before = selects.length;
  table.select(26);
  assert.equal(selects.length, before);
  table.select('O');
  assert.equal(table.selection.symbol, 'O');
  assert.equal(selects[selects.length - 1].symbol, 'O');
  assert.equal(inserts.length, 0);

  // activate() inserts; unknown input is ignored.
  table.activate('Na');
  assert.deepEqual(inserts, [{ symbol: 'Na', z: 11, source: 'api' }]);
  assert.equal(table.activate('not-an-element'), null);
  assert.equal(table.select(999), null);

  // Filters via API.
  assert.equal(table.setFilters({ category: 'halogen' }).length, 6);
  assert.equal(table.getFilters().category, 'halogen');
  assert.equal(table.setFilters({ query: 'cl' }).length, 1);
  table.clearFilters();
  assert.equal(table.getMatches().length, 118);
  assert.equal(table.setFilters({ period: 2 }).length, 8);
  table.clearFilters();
  assert.equal(table.setFilters({ state: 'liquid' }).length, 2);
  table.clearFilters();

  // openSeries focuses the first element of the series.
  table.openSeries('actinides');
  assert.equal(table.selection.symbol, 'Ac');
  assert.equal(doc.activeElement.getAttribute('data-symbol'), 'Ac');
  table.focusGrid();
  assert.equal(doc.activeElement.getAttribute('data-symbol'), 'Ac');
  table.focusSearch();
  assert.equal(doc.activeElement, host.querySelector('.ep-search-input'));

  // DOM events bubble from the root with the element payload.
  const seen = [];
  host.addEventListener('element-picker:insert', e => seen.push(['insert', e.detail.symbol, e.detail.source]));
  host.addEventListener('element-picker:select', e => seen.push(['select', e.detail.symbol]));
  table.activate('Cu', { source: 'test' });
  assert.deepEqual(seen, [['select', 'Cu'], ['insert', 'Cu', 'test']]);

  // Options: hide brand / filters, compact class, custom labels.
  const t2 = mount({ showBrand: false, showFilters: false, compact: true, title: 'Elements', subtitle: 'Pick one', insertLabel: el => `Use ${el.name}` });
  assert.equal(t2.host.querySelector('.ep-brand'), null);
  assert.equal(t2.host.querySelector('.ep-filters'), null);
  assert.ok(t2.host.querySelector('.ep').className.includes('ep-compact'));
  assert.equal(t2.host.querySelector('.ep-title').textContent, 'Elements');
  assert.equal(t2.host.querySelector('.ep-subtitle').textContent, 'Pick one');
  click(t2.host.querySelector('.ep-el[data-z="6"]'));
  assert.equal(t2.host.querySelector('[data-ep-action="insert"]').textContent, 'Use Carbon');

  // Teardown empties the host and stops responding.
  table.destroy();
  assert.equal(host.children.length, 0);
});

test('wiring: editor insertion uses upright roman characters at the caret', () => {
  const inserted = [];
  let focused = 0;
  const editor = {
    insertNodes(nodes) { inserted.push(...nodes); },
    focus() { focused += 1; },
  };
  assert.equal(insertElementIntoEditor(editor, 'Na'), true);
  assert.equal(inserted.length, 2);
  assert.deepEqual(inserted.map(n => [n.type, n.value, n.role]), [['char', 'N', 'function'], ['char', 'a', 'function']]);
  assert.equal(focused, 1);
  assert.equal(insertElementIntoEditor(editor, P.elementBySymbol('Fe')), true);
  assert.equal(inserted[3].role, 'function');
  // The inserted atoms stay upright through LaTeX round-trips.
  assert.equal(toLatex(A.createMath(inserted.slice(0, 2))), '\\mathrm{Na}');
  assert.equal(toLatex(A.createMath(inserted.slice(2, 4))), '\\mathrm{Fe}');
  assert.equal(insertElementIntoEditor(null, 'O'), false);
  assert.equal(insertElementIntoEditor(editor, 'Xx'), false);
  assert.equal(insertElementIntoEditor({}, 'O'), false);

  // bindElementPickerToEditor routes inserts to the editor and forwards callbacks.
  const doc = installDom();
  const host = doc.createElement('div');
  doc.body.appendChild(host);
  const forwarded = [];
  const table = bindElementPickerToEditor(host, editor, { onInsert: (el, meta) => forwarded.push([el.symbol, meta.source]) });
  click(host.querySelector('.ep-el[data-z="8"]'));
  assert.equal(inserted[inserted.length - 1].value, 'O');
  assert.deepEqual(forwarded, [['O', 'click']]);
  table.destroy();
});

test('panel wiring: mounts into the app-shell container and routes inserts', () => {
  const doc = installDom();
  const calls = [];
  globalThis.window = {
    EquationEditor: { api: { insertLatex: src => calls.push(['api', src]), toast: () => {} } },
  };
  try {
    const host = doc.createElement('div');
    host.setAttribute('id', 'element-picker-mount');
    doc.body.appendChild(host);
    const table = initElementPickerPanel();
    assert.ok(table);
    assert.equal(getElementPicker(), table);
    assert.equal(host.querySelectorAll('.ep-el').length, 118);

    // Editor plugin API fallback inserts an upright \mathrm{...} symbol.
    click(host.querySelector('.ep-el[data-z="11"]'));
    assert.deepEqual(calls, [['api', '\\mathrm{Na}']]);

    // Calling again reuses the mounted table instead of duplicating it.
    assert.equal(initElementPickerPanel(), table);
    assert.equal(host.querySelectorAll('.ep').length, 1);

    // The calculator wins when it is present.
    const calcCalls = [];
    globalThis.window.FormularlyCalculator = { insertSymbol: (symbol, meta) => calcCalls.push([symbol, meta.source]) };
    click(host.querySelector('.ep-el[data-z="26"]'));
    assert.deepEqual(calcCalls, [['Fe', 'click']]);
    assert.equal(calls.length, 1);

    // An explicit onInsert callback takes precedence over every built-in target.
    const hostCalls = [];
    initElementPickerPanel({ force: true, onInsert: el => hostCalls.push(el.symbol) });
    click(host.querySelector('.ep-el[data-z="8"]'));
    assert.deepEqual(hostCalls, ['O']);
    assert.equal(calcCalls.length, 1);

    destroyElementPickerPanel();
    assert.equal(getElementPicker(), null);
    assert.equal(host.children.length, 0);

    // Missing mount is a no-op, not an error.
    assert.equal(initElementPickerPanel({ mountId: 'no-such-mount' }), null);
  } finally {
    delete globalThis.window;
  }
});

test('panel wiring: a click on empty space around the table lets the selected element go', () => {
  const doc = installDom();
  globalThis.window = { EquationEditor: { api: { insertLatex: () => {}, toast: () => {} } } };
  try {
    // The app shell: a panel (or detached window) with a heading, a button and the mount.
    const panel = doc.createElement('div');
    panel.setAttribute('class', 'panel-content');
    const heading = doc.createElement('div');
    heading.setAttribute('class', 'card-header');
    const detach = doc.createElement('button');
    const mountEl = doc.createElement('div');
    mountEl.setAttribute('id', 'element-picker-mount');
    panel.appendChild(heading);
    panel.appendChild(detach);
    panel.appendChild(mountEl);
    doc.body.appendChild(panel);
    const table = initElementPickerPanel();

    click(mountEl.querySelector('.ep-el[data-z="6"]'));
    assert.equal(table.selection.symbol, 'C');
    click(detach);
    assert.equal(table.selection.symbol, 'C');
    click(heading);
    assert.equal(table.selection, null);
    assert.equal(mountEl.querySelectorAll('.ep-el.is-selected').length, 0);

    // After the panel is taken down, clicks there no longer reach the table.
    click(mountEl.querySelector('.ep-el[data-z="6"]'));
    destroyElementPickerPanel();
    click(panel);
    assert.equal(table.selection.symbol, 'C');

    // In the main window a click outside the panel (the editor, say) keeps it.
    const editorArea = doc.createElement('div');
    doc.body.appendChild(editorArea);
    const mainTable = initElementPickerPanel();
    click(mountEl.querySelector('.ep-el[data-z="6"]'));
    click(editorArea);
    assert.equal(mainTable.selection.symbol, 'C');
    destroyElementPickerPanel();

    // In the detached periodic table window, empty space anywhere in the window lets it go.
    doc.documentElement.dataset.focusTool = 'periodic';
    const detachedTable = initElementPickerPanel();
    click(mountEl.querySelector('.ep-el[data-z="6"]'));
    click(editorArea);
    assert.equal(detachedTable.selection, null);
    destroyElementPickerPanel();
  } finally {
    delete globalThis.window;
  }
});
