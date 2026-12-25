// Insert Symbol dialog: details, view by font, description search, insert
// without closing, and assigning or removing symbol shortcuts.
import test from 'node:test';
import assert from 'node:assert/strict';

import {
  symbolUnicodeText, symbolPositionText, symbolKeystroke, symbolFont, symbolFonts,
  symbolStyleFonts, matchesDescription, symbolShortcutId, SymbolShortcutStore,
  mountInsertSymbolDialog, installSymbolShortcuts,
} from '../../app/js/ui/insert-symbol-dialog.js';
import { ShortcutRegistry } from '../../app/js/core/keyboard.js';
import { APP_SHORTCUT_GROUPS } from '../../app/js/core/shortcut-map.js';
import { installDom, ShimEvent } from './dom-shim.mjs';

const SYMBOLS = [
  { char: ' ', codePoint: 'U+0020', name: 'SPACE', block: 'Curated', category: 'Zs', latex: [], tags: ['curated'], description: 'Space' },
  { char: '#', codePoint: 'U+0023', name: 'NUMBER SIGN', block: 'Curated', category: 'Po', latex: ['\\#'], tags: ['curated'], description: 'Number sign' },
  { char: 'α', codePoint: 'U+03B1', name: 'GREEK SMALL LETTER ALPHA', block: 'Greek and Coptic', category: 'Ll', latex: ['\\alpha'], tags: ['greek'], description: 'Greek small letter alpha' },
  { char: '→', codePoint: 'U+2192', name: 'RIGHTWARDS ARROW', block: 'Arrows', category: 'Sm', latex: ['\\to'], tags: ['arrows'], description: 'Rightwards arrow' },
  { char: '←', codePoint: 'U+2190', name: 'LEFTWARDS ARROW', block: 'Arrows', category: 'Sm', latex: ['\\leftarrow'], tags: ['arrows'], description: 'Leftwards arrow' },
  { char: '≤', codePoint: 'U+2264', name: 'LESS-THAN OR EQUAL TO', block: 'Mathematical Operators', category: 'Sm', latex: ['\\le'], tags: ['operators'], description: 'Less than or equal to' },
  { char: '★', codePoint: 'U+2605', name: 'BLACK STAR', block: 'Miscellaneous Symbols', category: 'So', latex: [], tags: ['symbols'], description: 'Black star' },
  { char: '☆', codePoint: 'U+2606', name: 'WHITE STAR', block: 'Miscellaneous Symbols', category: 'So', latex: [], tags: ['symbols'], description: 'Black star' },
];

const BLOCKS = [
  { name: 'Curated', start: 'U+0020', end: 'U+007E', tag: 'curated' },
  { name: 'Greek and Coptic', start: 'U+0370', end: 'U+03FF', tag: 'greek' },
  { name: 'Arrows', start: 'U+2190', end: 'U+21FF', tag: 'arrows' },
  { name: 'Mathematical Operators', start: 'U+2200', end: 'U+22FF', tag: 'operators' },
  { name: 'Miscellaneous Symbols', start: 'U+2600', end: 'U+26FF', tag: 'symbols' },
];

function memoryStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem(key) { return map.has(key) ? map.get(key) : null; },
    setItem(key, value) { map.set(key, String(value)); },
    removeItem(key) { map.delete(key); },
    read(key) { return map.has(key) ? map.get(key) : null; },
  };
}

function keyEvent(init = {}) {
  return {
    key: '', code: '', ctrlKey: false, metaKey: false, altKey: false, shiftKey: false,
    repeat: false, defaultPrevented: false, cancelable: true,
    preventDefault() { this.defaultPrevented = true; },
    stopPropagation() {},
    ...init,
  };
}

function gridButtons(controller) {
  return controller.element.querySelectorAll('[data-symbol]');
}

function gridChars(controller) {
  return gridButtons(controller).map(button => button.getAttribute('data-symbol'));
}

function buttonFor(controller, char) {
  return gridButtons(controller).find(button => button.getAttribute('data-symbol') === char);
}

function setup(options = {}) {
  const doc = installDom();
  const host = doc.createElement('div');
  doc.body.appendChild(host);
  const storage = options.storage || memoryStorage();
  const store = options.store || new SymbolShortcutStore({ storage });
  const inserted = [];
  const closed = [];
  const registry = options.registry !== undefined ? options.registry : null;
  const controller = mountInsertSymbolDialog(host, {
    document: doc,
    symbols: SYMBOLS,
    blocks: BLOCKS,
    storage,
    shortcutStore: store,
    registry,
    platform: 'win',
    onInsert: (symbol, flags) => inserted.push({ char: symbol.char, ...flags }),
    onClose: () => closed.push(true),
    ...options.mount,
  });
  return { doc, host, storage, store, inserted, closed, registry, controller };
}

test('Unicode, position, keystroke and font helpers describe the symbol', () => {
  const space = SYMBOLS[0];
  assert.equal(symbolUnicodeText(space), 'U+0020 · 0x0020');
  assert.equal(symbolPositionText(space), '0x20');
  assert.equal(symbolKeystroke(space), 'Space');
  assert.equal(symbolUnicodeText(SYMBOLS[1]), 'U+0023 · 0x0023');
  assert.equal(symbolKeystroke(SYMBOLS[1]), '#');
  assert.equal(symbolKeystroke(SYMBOLS[2]), '');
  assert.equal(symbolFont(SYMBOLS[1]), 'STIX Two Text');
  assert.equal(symbolFont(SYMBOLS[2]), 'STIX Two Math');
  assert.equal(symbolFont(SYMBOLS[6]), 'DejaVu Sans');
  assert.deepEqual(symbolFonts(SYMBOLS), ['STIX Two Math', 'STIX Two Text', 'DejaVu Sans']);
  assert.equal(symbolShortcutId(SYMBOLS[2]), 'symbol.u03B1');
  assert.ok(symbolStyleFonts().some(entry => entry.name === 'Variable' && entry.font === 'STIX Two Math'));
});

test('description search follows the word, phrase and minus rules', () => {
  assert.equal(matchesDescription('Rightwards arrow', 'right'), true, 'matches inside a word');
  assert.equal(matchesDescription('Rightwards arrow', 'RIGHT'), true, 'case-insensitive');
  assert.equal(matchesDescription('Rightwards arrow', '"rightwards arrow"'), true, 'quoted phrase in order');
  assert.equal(matchesDescription('Rightwards arrow', '"arrow rightwards"'), false, 'phrase order');
  assert.equal(matchesDescription('Rightwards arrow', 'right -wards'), false, 'minus word must be absent');
  assert.equal(matchesDescription('Rightwards arrow', 'right -left'), true);
  assert.equal(matchesDescription('Rightwards arrow', 'right arrow extra'), false);
});

test('the dialog shows the selected character details and shortcut', () => {
  const { controller } = setup();
  assert.equal(controller.getState().view, 'font');
  assert.equal(controller.getState().font, 'STIX Two Math');
  // The curated space belongs to STIX Two Text: switch the Font list to it.
  const fontSelect = controller.element.querySelector('[data-symbol-font]');
  fontSelect.value = 'STIX Two Text';
  fontSelect.dispatchEvent(new ShimEvent('change'));
  buttonFor(controller, ' ').click();
  assert.equal(controller.getState().selected.char, ' ');
  const text = controller.element.textContent;
  assert.match(text, /Font: STIX Two Text/);
  assert.match(text, /Encoding: Unicode/);
  assert.match(text, /Description: Space/);
  assert.match(text, /Unicode: U\+0020 · 0x0020/);
  assert.match(text, /Font position: 0x20/);
  assert.match(text, /Keystroke: Space/);
  buttonFor(controller, '#').click();
  assert.equal(controller.getState().selected.char, '#');
  assert.match(controller.element.querySelector('[data-symbol-unicode]').textContent, /U\+0023 · 0x0023/);
  assert.equal(controller.element.querySelector('[data-symbol-keystroke]').textContent, '#');
});

test('View by font lists fonts and switches the grid to that font', () => {
  const { controller } = setup();
  const fontSelect = controller.element.querySelector('[data-symbol-font]');
  const options = fontSelect.querySelectorAll('option').map(option => option.getAttribute('value'));
  assert.deepEqual(options, ['STIX Two Math', 'STIX Two Text', 'DejaVu Sans']);
  const mathChars = gridChars(controller);
  assert.ok(mathChars.includes('α') && mathChars.includes('≤'));
  assert.ok(!mathChars.includes('#'));
  fontSelect.value = 'STIX Two Text';
  fontSelect.dispatchEvent(new ShimEvent('change'));
  assert.deepEqual(gridChars(controller).sort(), ['#', ' '].sort());
  fontSelect.value = 'DejaVu Sans';
  fontSelect.dispatchEvent(new ShimEvent('change'));
  assert.deepEqual(gridChars(controller).sort(), ['☆', '★'].sort());
  assert.equal(controller.getState().font, 'DejaVu Sans');
});

test('View by style uses the style font and Description view searches all fonts', () => {
  const { controller } = setup();
  const viewSelect = controller.element.querySelector('[data-symbol-view]');
  const styleSelect = controller.element.querySelector('[data-symbol-style]');
  viewSelect.value = 'style';
  viewSelect.dispatchEvent(new ShimEvent('change'));
  assert.equal(controller.element.querySelector('[data-symbol-style-field]').hidden, false);
  assert.equal(controller.element.querySelector('[data-symbol-font-field]').hidden, true);
  styleSelect.value = 'Text';
  styleSelect.dispatchEvent(new ShimEvent('change'));
  assert.deepEqual(gridChars(controller).sort(), ['#', ' '].sort());

  viewSelect.value = 'description';
  viewSelect.dispatchEvent(new ShimEvent('change'));
  assert.equal(controller.element.querySelector('[data-symbol-range-field]').hidden, true);
  assert.equal(controller.element.querySelector('[data-symbol-description-field]').hidden, false);
  const descInput = controller.element.querySelector('[data-symbol-description]');
  descInput.value = 'arrow';
  descInput.dispatchEvent(new ShimEvent('input'));
  assert.deepEqual(gridChars(controller).sort(), ['←', '→'].sort());
  descInput.value = 'arrow -right';
  descInput.dispatchEvent(new ShimEvent('input'));
  assert.deepEqual(gridChars(controller), ['←']);
  descInput.value = '"rightwards arrow"';
  descInput.dispatchEvent(new ShimEvent('input'));
  assert.deepEqual(gridChars(controller), ['→']);

  descInput.value = 'star';
  descInput.dispatchEvent(new ShimEvent('input'));
  assert.deepEqual(gridChars(controller).sort(), ['☆', '★'].sort());
  const showOne = controller.element.querySelector('[data-symbol-show-one]');
  showOne.checked = true;
  showOne.dispatchEvent(new ShimEvent('change'));
  assert.equal(gridChars(controller).length, 1, 'one character per matched description');
});

test('Range controls filter by block and Show all ranges lists every block', () => {
  const { controller } = setup();
  const rangeSelect = controller.element.querySelector('[data-symbol-range]');
  const blockSelect = controller.element.querySelector('[data-symbol-range-block]');
  assert.equal(blockSelect.hidden, true);
  rangeSelect.value = 'unicode';
  rangeSelect.dispatchEvent(new ShimEvent('change'));
  assert.equal(blockSelect.hidden, false);
  const mathBlocks = blockSelect.querySelectorAll('option').map(option => option.getAttribute('value'));
  assert.ok(mathBlocks.includes('Arrows'));
  assert.ok(!mathBlocks.includes('Curated'), 'unrelated blocks are hidden until Show all ranges');
  blockSelect.value = 'Arrows';
  blockSelect.dispatchEvent(new ShimEvent('change'));
  assert.deepEqual(gridChars(controller).sort(), ['←', '→'].sort());
  const showAll = controller.element.querySelector('[data-symbol-show-all-ranges]');
  showAll.checked = true;
  showAll.dispatchEvent(new ShimEvent('change'));
  const allBlocks = blockSelect.querySelectorAll('option').map(option => option.getAttribute('value'));
  assert.ok(allBlocks.includes('Curated') && allBlocks.includes('Miscellaneous Symbols'));
  rangeSelect.value = 'font';
  rangeSelect.dispatchEvent(new ShimEvent('change'));
  assert.match(controller.element.querySelector('[data-symbol-count]').textContent, /^\d{3} symbols?/);
  assert.ok(Number(controller.element.querySelector('[data-symbol-count]').textContent.split(' ')[0]) > 300,
    'Entire font lists every position in the font blocks');
  const synthetic = gridButtons(controller).find(button => button.classList.contains('is-synthetic'));
  assert.ok(synthetic, 'positions with no known character are still listed');
});

test('Insert inserts and keeps the dialog open; Close closes it', () => {
  const { controller, inserted, closed } = setup();
  controller.selectSymbol('α');
  const insertButton = controller.element.querySelector('[data-symbol-action="insert"]');
  insertButton.click();
  assert.deepEqual(inserted, [{ char: 'α', bold: false, italic: false }]);
  assert.equal(closed.length, 0, 'Insert leaves the dialog open');
  assert.match(controller.element.querySelector('[data-symbol-status]').textContent, /Inserted U\+03B1/);
  insertButton.click();
  assert.equal(inserted.length, 2, 'a second Insert sends another symbol');
  const bold = controller.element.querySelector('[data-symbol-bold]');
  bold.checked = true;
  bold.dispatchEvent(new ShimEvent('change'));
  controller.selectSymbol('≤');
  insertButton.click();
  assert.deepEqual(inserted[2], { char: '≤', bold: true, italic: false });
  buttonFor(controller, '→').dispatchEvent(new ShimEvent('dblclick', { bubbles: true }));
  assert.equal(inserted[3].char, '→', 'double-click inserts');
  controller.element.querySelector('[data-symbol-action="close"]').click();
  assert.equal(closed.length, 1);
});

test('Assign captures a key combination, stores it and registers it in the shortcut registry', () => {
  const storage = memoryStorage();
  const registry = new ShortcutRegistry({ platform: 'win', groupOrder: APP_SHORTCUT_GROUPS });
  const { controller, inserted } = setup({ storage, registry });
  controller.selectSymbol('α');
  const input = controller.element.querySelector('[data-symbol-new-shortcut]');
  input.dispatchEvent(new ShimEvent('keydown', { key: 'k', code: 'KeyK', ctrlKey: true, shiftKey: true }));
  assert.equal(input.value, 'Ctrl+Shift+K');
  controller.element.querySelector('[data-symbol-action="assign"]').click();
  const keys = controller.element.querySelectorAll('[data-symbol-current-key]').map(item => item.textContent);
  assert.deepEqual(keys, ['Ctrl+Shift+K']);
  assert.deepEqual(controller.getState().currentKeys, ['Ctrl+Shift+K']);
  assert.equal(registry.has('symbol.u03B1'), true);
  assert.deepEqual(controller.getState().pending, []);
  // The stored shortcut survives a fresh store over the same storage.
  const reloaded = new SymbolShortcutStore({ storage });
  assert.deepEqual(reloaded.get('symbol.u03B1'), ['Mod+Shift+K']);
  // The registered shortcut inserts the symbol when the editor has focus.
  const handled = registry.handleKeydown(keyEvent({ key: 'k', code: 'KeyK', ctrlKey: true, shiftKey: true }),
    { scopes: ['editor', 'global'], inEditable: false });
  assert.equal(handled, true);
  assert.equal(inserted[0].char, 'α');
  assert.equal(inserted[0].source, 'shortcut');
  // Remove clears the shortcut from the dialog, the store and the registry.
  controller.element.querySelector('[data-symbol-action="remove"]').click();
  assert.deepEqual(controller.getState().currentKeys, []);
  assert.equal(registry.has('symbol.u03B1'), false);
  const afterRemove = new SymbolShortcutStore({ storage });
  assert.deepEqual(afterRemove.get('symbol.u03B1'), []);
  assert.deepEqual(afterRemove.entries(), []);
});

test('two key combinations can be assigned and a conflict names the old owner', () => {
  const registry = new ShortcutRegistry({ platform: 'win', groupOrder: APP_SHORTCUT_GROUPS });
  const used = [];
  registry.register('Mod+K', () => used.push('save'), { id: 'app.save', label: 'Save equation', group: 'File' });
  const { controller } = setup({ registry });
  controller.selectSymbol('≤');
  const input = controller.element.querySelector('[data-symbol-new-shortcut]');
  input.dispatchEvent(new ShimEvent('keydown', { key: 'k', code: 'KeyK', ctrlKey: true }));
  assert.equal(input.value, 'Ctrl+K');
  controller.element.querySelector('[data-symbol-action="assign"]').click();
  const assignedTo = controller.element.querySelector('[data-symbol-assigned-to]').textContent;
  assert.match(assignedTo, /Assigned to: Save equation/);
  assert.deepEqual(controller.getState().currentKeys, ['Ctrl+K']);

  controller.selectSymbol('→');
  input.dispatchEvent(new ShimEvent('keydown', { key: 'm', code: 'KeyM', ctrlKey: true }));
  assert.equal(input.value, 'Ctrl+M');
  input.dispatchEvent(new ShimEvent('keydown', { key: ',', code: 'Comma' }));
  assert.equal(input.value, 'Ctrl+M, ');
  input.dispatchEvent(new ShimEvent('keydown', { key: 'a', code: 'KeyA' }));
  assert.equal(input.value, 'Ctrl+M, A');
  controller.element.querySelector('[data-symbol-action="assign"]').click();
  assert.deepEqual(controller.getState().currentKeys, ['Ctrl+M', 'A']);
});

test('stored symbol shortcuts are restored into the registry on start-up', () => {
  const storage = memoryStorage();
  const store = new SymbolShortcutStore({ storage });
  store.set('symbol.u03B1', ['Mod+Alt+G']);
  const registry = new ShortcutRegistry({ platform: 'win', groupOrder: APP_SHORTCUT_GROUPS });
  const inserted = [];
  const count = installSymbolShortcuts({ registry, store, symbols: SYMBOLS, onInsert: symbol => inserted.push(symbol.char) });
  assert.equal(count, 1);
  assert.equal(registry.has('symbol.u03B1'), true);
  const entry = registry.get('symbol.u03B1');
  assert.equal(entry.group, 'Symbols');
  registry.handleKeydown(keyEvent({ key: 'g', code: 'KeyG', ctrlKey: true, altKey: true }),
    { scopes: ['editor', 'global'], inEditable: false });
  assert.deepEqual(inserted, ['α']);
  // A fresh dialog over the same store shows the current shortcut.
  const doc = installDom();
  const host = doc.createElement('div');
  const controller = mountInsertSymbolDialog(host, {
    document: doc, symbols: SYMBOLS, blocks: BLOCKS, storage, store, registry, platform: 'win',
  });
  controller.selectSymbol('α');
  assert.deepEqual(controller.getState().currentKeys, ['Ctrl+Alt+G']);
});
