import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import * as K from '../../app/js/ui/calculator-keypad.js';
import { createEditorHost, createInputHost } from '../../app/js/ui/calculator-keypad-hosts.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '../..');

function memoryStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem(key) { return map.has(key) ? map.get(key) : null; },
    setItem(key, value) { map.set(key, String(value)); },
    removeItem(key) { map.delete(key); },
    dump() { return Object.fromEntries(map); },
  };
}

function fakeInput(value = '') {
  return {
    value,
    selectionStart: value.length,
    selectionEnd: value.length,
    events: [],
    setSelectionRange(start, end) { this.selectionStart = start; this.selectionEnd = end; },
    dispatchEvent(event) { this.events.push(event); return true; },
  };
}

function spyHost(overrides = {}) {
  const calls = { inserts: [], commands: [], value: overrides.value ?? null };
  const host = {
    insertText(text, opts) { calls.inserts.push({ text, ...opts }); return true; },
    command(name, payload, key) { calls.commands.push({ name, payload, keyId: key?.id ?? null }); return overrides.commandResult?.[name] ?? true; },
    getValue() { return calls.value; },
    ...(overrides.host || {}),
  };
  return { host, calls };
}

function keyEvent(key, mods = {}) {
  const letters = /^[a-z]$/i.test(key);
  const code = mods.code ?? (letters ? `Key${key.toUpperCase()}` : /^[0-9]$/.test(key) ? `Digit${key}` : '');
  return {
    key,
    code,
    altKey: false,
    ctrlKey: false,
    shiftKey: false,
    metaKey: false,
    defaultPrevented: false,
    isComposing: false,
    repeat: false,
    ...mods,
  };
}

// ---------------------------------------------------------------------------
// Catalog
// ---------------------------------------------------------------------------

test('keypad catalog covers the scientific keyboard with complete labels', () => {
  assert.equal(K.KEYPAD_TABS.length, 6);
  assert.deepEqual(K.KEYPAD_TABS.map(tab => tab.id), ['basic', 'functions', 'calculus', 'constants', 'memory', 'modes']);
  assert.equal(K.KEYPAD_TABS.map(tab => tab.shortcut).join(','), 'Alt+1,Alt+2,Alt+3,Alt+4,Alt+5,Alt+6');
  for (const tab of K.KEYPAD_TABS) {
    assert.ok(tab.label && tab.description);
    assert.ok(tab.columns >= 1 && tab.columns <= 8);
  }

  const ids = new Set();
  const shortcutsByTab = new Map();
  for (const key of K.KEY_DEFINITIONS) {
    assert.ok(key.id && !ids.has(key.id), `duplicate key id ${key.id}`);
    ids.add(key.id);
    assert.ok(K.KEYPAD_TABS.some(tab => tab.id === key.tab), `unknown tab on ${key.id}`);
    assert.ok(typeof key.label === 'string' && key.label.trim().length > 0, `empty label on ${key.id}`);
    assert.ok(typeof key.ariaLabel === 'string' && key.ariaLabel.trim().length > 0, `empty aria label on ${key.id}`);
    assert.ok(key.title.includes(key.shortcut), `title must show shortcut on ${key.id}`);
    assert.equal(key.shortcut, K.normalizeShortcut(key.shortcut), `shortcut not canonical on ${key.id}`);
    assert.equal(typeof key.math, 'boolean');
    assert.ok(key.action && (key.action.type === 'insert' || key.action.type === 'command'));
    if (key.action.type === 'insert') {
      assert.ok(key.action.plain && key.action.latex, `insert template missing on ${key.id}`);
    } else {
      assert.ok(key.action.name, `command missing on ${key.id}`);
      if (key.action.fallback) {
        assert.ok(key.action.fallback.plain && key.action.fallback.latex);
      }
    }
    if (!shortcutsByTab.has(key.tab)) shortcutsByTab.set(key.tab, new Map());
    const map = shortcutsByTab.get(key.tab);
    assert.ok(!map.has(key.shortcut), `duplicate shortcut ${key.shortcut} in ${key.tab}: ${map.get(key.shortcut)} and ${key.id}`);
    map.set(key.shortcut, key.id);
  }

  for (const tab of K.KEYPAD_TABS) {
    assert.ok(K.keysForTab(tab.id).length >= 6, `${tab.id} should have keys`);
    const groups = K.groupKeysForTab(tab.id);
    assert.ok(groups.length >= 1);
    assert.equal(groups.reduce((sum, group) => sum + group.keys.length, 0), K.keysForTab(tab.id).length);
    for (const group of groups) assert.ok(group.group && group.keys.length > 0);
  }

  const required = [
    'digit0', 'digit1', 'digit2', 'digit3', 'digit4', 'digit5', 'digit6', 'digit7', 'digit8', 'digit9',
    'add', 'subtract', 'multiply', 'divide', 'decimal', 'lparen', 'rparen', 'power', 'percent',
    'sqrt', 'cbrt', 'nthroot', 'abs', 'floor', 'ceil', 'round', 'mod', 'gcd', 'lcm', 'factorial',
    'ncr', 'npr', 'rand', 'sin', 'cos', 'tan', 'asin', 'acos', 'atan', 'sinh', 'cosh', 'tanh',
    'ln', 'log10', 'logbase', 'exp', 'diff', 'int', 'intdef', 'limit', 'sum', 'prod', 'solve',
    'simplify', 'expand', 'factor', 'partfrac', 'matrix2', 'det', 'inv', 'transpose', 'mean', 'median', 'stdev',
    'conj', 'arg', 'frac', 'reciprocal', 'evaluate', 'ans', 'backspace', 'clear',
    'memory-clear', 'memory-recall', 'memory-add', 'memory-subtract', 'memory-store',
    'mode-deg', 'mode-rad', 'mode-grad', 'mode-exact', 'mode-decimal', 'mode-normal', 'mode-scientific',
    'mode-engineering', 'mode-precision-dec', 'mode-precision-inc', 'mode-base-dec', 'mode-base-hex',
    'mode-base-oct', 'mode-base-bin', 'mode-complex', 'const-pi', 'const-e', 'const-i',
    'const-c', 'const-G', 'const-h', 'const-hbar', 'const-kB', 'const-NA', 'const-R',
    'const-ec', 'const-me', 'const-mp', 'const-eps0', 'const-mu0', 'const-g', 'const-F',
  ];
  for (const id of required) assert.ok(K.getKey(id), `missing key ${id}`);

  // Mode bar entries are always available and never shadowed by tab keys.
  assert.equal(K.MODE_BAR_ITEMS.length, 6);
  assert.equal(new Set(K.MODE_BAR_ITEMS.map(item => item.id)).size, 6);
  assert.equal(new Set(K.MODE_BAR_ITEMS.map(item => item.shortcut)).size, 6);
  const reserved = new Set(K.MODE_BAR_ITEMS.map(item => item.shortcut));
  const tabShortcuts = new Set(K.KEYPAD_TABS.map(tab => tab.shortcut));
  for (const key of K.KEY_DEFINITIONS) {
    assert.ok(!reserved.has(key.shortcut), `key ${key.id} collides with mode bar shortcut ${key.shortcut}`);
    assert.ok(!tabShortcuts.has(key.shortcut), `key ${key.id} collides with tab shortcut ${key.shortcut}`);
  }
  for (const item of K.MODE_BAR_ITEMS) {
    assert.ok(item.label && item.ariaLabel && item.command && item.action.name === item.command);
  }
  const shortcuts = K.shortcutEntries();
  assert.equal(shortcuts.length, K.KEYPAD_TABS.length + K.MODE_BAR_ITEMS.length + K.KEY_DEFINITIONS.length);
  for (const entry of shortcuts) {
    assert.ok(entry.id && entry.label && entry.shortcut && entry.kind);
  }
  assert.equal(K.getKey('square').math, true);
  assert.equal(K.getKey('frac').math, true);
  assert.equal(K.getKey('euler').math, true);
  assert.equal(K.getKey('lparen').math, false);
});

test('physical constants carry CODATA 2018 values and units', () => {
  const byId = Object.fromEntries(K.PHYSICAL_CONSTANTS.map(item => [item.id, item]));
  assert.equal(K.PHYSICAL_CONSTANTS.length, 15);
  for (const item of K.PHYSICAL_CONSTANTS) {
    assert.ok(item.name && item.symbol && item.unit);
    assert.ok(Number.isFinite(item.value));
    assert.equal(item.source, 'CODATA 2018');
    assert.ok(item.display.includes(item.unit));
  }
  assert.equal(byId.c.value, 299792458);
  assert.equal(byId.c.exact, true);
  assert.equal(byId.h.value, 6.62607015e-34);
  assert.equal(byId.k_B.value, 1.380649e-23);
  assert.equal(byId.N_A.value, 6.02214076e23);
  assert.equal(byId.e_c.value, 1.602176634e-19);
  assert.equal(byId.R.value, 8.314462618);
  assert.equal(byId.g.value, 9.80665);
});

// ---------------------------------------------------------------------------
// Shortcuts
// ---------------------------------------------------------------------------

test('shortcut parser normalises modifiers and named keys', () => {
  assert.deepEqual(
    (({ ctrl, alt, shift, meta, key }) => ({ ctrl, alt, shift, meta, key }))(K.parseShortcut('alt+shift+s')),
    { ctrl: false, alt: true, shift: true, meta: false, key: 'S' },
  );
  assert.equal(K.normalizeShortcut('shift+option+s'), 'Alt+Shift+S');
  assert.equal(K.normalizeShortcut('control+alt+delete'), 'Ctrl+Alt+Delete');
  assert.equal(K.normalizeShortcut('cmd+k'), 'Meta+K');
  assert.equal(K.normalizeShortcut('+'), '+');
  assert.equal(K.normalizeShortcut('Enter'), 'Enter');
  assert.equal(K.normalizeShortcut('return'), 'Enter');
  assert.equal(K.normalizeShortcut('space'), 'Space');
  assert.equal(K.normalizeShortcut(''), null);
  assert.equal(K.normalizeShortcut('nonsense+key'), null);
  assert.equal(K.normalizeShortcut(42), null);
  assert.equal(K.shortcutHasModifier('Alt+S'), true);
  assert.equal(K.shortcutHasModifier('7'), false);
  assert.equal(K.shortcutHasModifier('Shift+7'), false);
});

test('shortcut matcher handles letters, digits, symbols, numpad and named keys', () => {
  assert.equal(K.matchShortcut(keyEvent('S', { altKey: true, shiftKey: true }), 'Alt+Shift+S'), true);
  assert.equal(K.matchShortcut(keyEvent('S', { altKey: true }), 'Alt+Shift+S'), false);
  assert.equal(K.matchShortcut(keyEvent('s', { altKey: true, code: 'KeyS' }), 'Alt+S'), true);
  // Option+letter on macOS can deliver a composed character; the physical key still matches.
  assert.equal(K.matchShortcut({ key: 'ß', code: 'KeyS', altKey: true, shiftKey: false }, 'Alt+S'), true);
  assert.equal(K.matchShortcut(keyEvent('s', { ctrlKey: true, altKey: true }), 'Alt+S'), false);
  assert.equal(K.matchShortcut(keyEvent('7'), '7'), true);
  assert.equal(K.matchShortcut({ key: '7', code: 'Numpad7' }, '7'), true);
  assert.equal(K.matchShortcut({ key: '+', code: 'NumpadAdd', shiftKey: false }, '+'), true);
  assert.equal(K.matchShortcut({ key: '+', code: 'Equal', shiftKey: true }, '+'), true);
  assert.equal(K.matchShortcut({ key: '/', code: 'NumpadDivide', shiftKey: false }, '/'), true);
  assert.equal(K.matchShortcut(keyEvent('Enter'), 'Enter'), true);
  assert.equal(K.matchShortcut(keyEvent('Backspace'), 'Backspace'), true);
  assert.equal(K.matchShortcut(keyEvent('Delete'), 'Delete'), true);
  assert.equal(K.matchShortcut(keyEvent('Enter', { shiftKey: true }), 'Enter'), false);
  assert.equal(K.matchShortcut(keyEvent('s'), 'Alt+S'), false);
  assert.equal(K.shortcutFromEvent(keyEvent('S', { altKey: true, shiftKey: true })), 'Alt+Shift+S');
  assert.equal(K.shortcutFromEvent(keyEvent('s', { altKey: true })), 'Alt+S');
  assert.equal(K.shortcutFromEvent(keyEvent('7')), '7');
  assert.equal(K.shortcutFromEvent(keyEvent('Enter')), 'Enter');
  assert.equal(K.shortcutFromEvent({ key: '+', code: 'Equal', shiftKey: true }), '+');
  assert.equal(K.shortcutFromEvent({ key: '&', code: 'Digit7', shiftKey: true }), '&');
});

test('shortcut resolution follows the active tab, mode bar and unique global fallback', () => {
  assert.equal(K.resolveTabShortcut('alt+2').id, 'functions');
  assert.equal(K.resolveTabShortcut('Alt+9'), null);
  assert.equal(K.resolveKeyShortcut('Alt+2', 'basic'), null);
  assert.equal(K.resolveKeyShortcut('Alt+Shift+G', 'basic').id, 'bar-angle');
  assert.equal(K.resolveKeyShortcut('Alt+R', 'basic').id, 'sqrt');
  assert.equal(K.resolveKeyShortcut('Alt+R', 'memory').id, 'memory-recall');
  assert.equal(K.resolveKeyShortcut('Alt+R', 'modes').id, 'mode-rad');
  assert.equal(K.resolveKeyShortcut('Alt+R', 'functions'), null);
  // Shortcuts shared by several tabs only resolve inside a tab that owns them.
  assert.equal(K.resolveKeyShortcut('Alt+S', 'basic'), null);
  assert.equal(K.resolveKeyShortcut('Alt+S', 'functions').id, 'sin');
  assert.equal(K.resolveKeyShortcut('Alt+S', 'calculus').id, 'sum');
  assert.equal(K.resolveKeyShortcut('Alt+S', 'memory').id, 'memory-store');
  // A shortcut defined in exactly one tab resolves from anywhere.
  assert.equal(K.resolveKeyShortcut('Alt+V', 'basic').id, 'solve');
  assert.equal(K.resolveKeyShortcut('Alt+Shift+Q', 'modes').id, 'mode-precision-dec');
  assert.equal(K.resolveKeyShortcut('Alt+Shift+Q', 'functions').id, 'nthroot');
  assert.equal(K.resolveKeyShortcut('Alt+Shift+Q', 'basic'), null);
  assert.equal(K.resolveKeyShortcut('Bogus+1', 'basic'), null);
});

// ---------------------------------------------------------------------------
// Insert templates and number formatting
// ---------------------------------------------------------------------------

test('insert templates materialise with caret markers removed', () => {
  assert.deepEqual(K.materializeInsert(K.getKey('digit7'), 'latex'), { text: '7', caret: 1 });
  assert.deepEqual(K.materializeInsert(K.getKey('digit7'), 'plain'), { text: '7', caret: 1 });
  assert.deepEqual(K.materializeInsert(K.getKey('frac'), 'latex'), { text: '\\frac{}{}', caret: 6 });
  assert.deepEqual(K.materializeInsert(K.getKey('frac'), 'plain'), { text: '()/()', caret: 1 });
  assert.deepEqual(K.materializeInsert(K.getKey('sqrt'), 'latex'), { text: '\\sqrt{}', caret: 6 });
  assert.deepEqual(K.materializeInsert(K.getKey('sqrt'), 'plain'), { text: 'sqrt()', caret: 5 });
  assert.deepEqual(K.materializeInsert(K.getKey('sin'), 'latex'), { text: '\\sin()', caret: 5 });
  assert.deepEqual(K.materializeInsert(K.getKey('sin'), 'plain'), { text: 'sin()', caret: 4 });
  assert.deepEqual(K.materializeInsert(K.getKey('percent'), 'latex'), { text: '\\%', caret: 2 });
  const matrix = K.materializeInsert(K.getKey('matrix2'), 'latex');
  assert.ok(matrix.text.startsWith('\\begin{pmatrix}'));
  assert.ok(matrix.text.includes('\\end{pmatrix}'));
  assert.ok(matrix.caret > 0 && matrix.caret < matrix.text.length);
  assert.equal(typeof K.materializeInsert(K.getKey('evaluate'), 'latex'), 'object');

  // Constant keys insert their value by default and their symbol on request.
  const hbar = K.getKey('const-hbar');
  assert.deepEqual(K.materializeInsert(hbar, 'latex'), { text: '1.054571817 \\times 10^{-34}', caret: 27 });
  assert.deepEqual(K.materializeInsert(hbar, 'plain'), { text: '1.054571817e-34', caret: 15 });
  assert.deepEqual(K.materializeInsert(hbar, 'latex', { constantStyle: 'symbol' }), { text: '\\hbar', caret: 5 });
  assert.deepEqual(K.materializeInsert(hbar, 'plain', { constantStyle: 'symbol' }), { text: 'hbar', caret: 4 });
  assert.deepEqual(K.materializeInsert(K.getKey('const-c'), 'latex', { constantStyle: 'symbol' }), { text: 'c', caret: 1 });
});

test('every insert template materialises cleanly in both notations', () => {
  let insertKeys = 0;
  for (const key of K.KEY_DEFINITIONS) {
    if (key.action.type !== 'insert') continue;
    insertKeys += 1;
    for (const notation of ['plain', 'latex']) {
      const result = K.materializeInsert(key, notation);
      assert.ok(result && typeof result.text === 'string');
      assert.ok(result.text.length > 0, `${key.id} ${notation} produced empty text`);
      assert.ok(!result.text.includes(K.CARET_MARKER), `${key.id} ${notation} kept the caret marker`);
      assert.ok(result.caret >= 0 && result.caret <= result.text.length, `${key.id} ${notation} caret out of range`);
    }
    assert.deepEqual(
      K.materializeInsert({ type: 'insert', plain: key.action.plain, latex: key.action.latex }, 'latex'),
      K.materializeInsert(key, 'latex'),
    );
  }
  assert.ok(insertKeys > 100);
});

test('number formatting handles precision, scientific, engineering and bases', () => {
  assert.equal(K.formatNumber(0.1 + 0.2, { precision: 10 }), '0.3');
  assert.equal(K.formatNumber(0.1 + 0.2, { precision: 15 }), '0.3');
  assert.equal(K.formatNumber(0.1 + 0.2, { precision: 40 }), '0.3');
  assert.equal(K.formatNumber(1 / 3, { precision: 6 }), '0.333333');
  assert.equal(K.formatNumber(1 / 3, { precision: 10 }), '0.3333333333');
  assert.equal(K.formatNumber(2), '2');
  assert.equal(K.formatNumber(-0), '0');
  assert.equal(K.formatNumber(1e-7, { precision: 10 }), '0.0000001');
  assert.equal(K.formatNumber(1e20, { precision: 10 }), '100000000000000000000');
  assert.equal(K.formatNumber(12345, { format: 'scientific', precision: 3 }), '1.23e4');
  assert.equal(K.formatNumber(12345, { format: 'scientific', precision: 5 }), '1.2345e4');
  assert.equal(K.formatNumber(-0.001234, { format: 'scientific', precision: 2 }), '-1.2e-3');
  assert.equal(K.formatNumber(999999, { format: 'scientific', precision: 3 }), '1e6');
  assert.equal(K.formatNumber(12345, { format: 'engineering', precision: 3 }), '12.3e3');
  assert.equal(K.formatNumber(12345, { format: 'engineering', precision: 4 }), '12.35e3');
  assert.equal(K.formatNumber(0.01234, { format: 'engineering', precision: 3 }), '12.3e-3');
  assert.equal(K.formatNumber(1234567, { format: 'engineering', precision: 4 }), '1.235e6');
  assert.equal(K.formatNumber(0, { format: 'scientific', precision: 3 }), '0');
  assert.equal(K.formatNumber(255, { base: 'hex' }), '0xFF');
  assert.equal(K.formatNumber(8, { base: 'oct' }), '0o10');
  assert.equal(K.formatNumber(5, { base: 'bin' }), '0b101');
  assert.equal(K.formatNumber(-10, { base: 'hex' }), '-0xA');
  assert.equal(K.formatNumber(2.5, { base: 'hex' }), '2.5');
  assert.equal(K.formatNumber(255, { base: 'base-99' }), '255');
  assert.equal(K.formatNumber(0.1 + 0.2, { precision: 10 }), '0.3');
  assert.equal(K.formatNumber('12.50', { precision: 6 }), '12.5');
  assert.equal(K.formatNumber('not a number'), 'not a number');
  assert.equal(K.formatPrecision(1), '1 digit');
  assert.equal(K.formatPrecision(10), '10 digits');
  assert.equal(K.formatMemoryValue({ memory: 255, format: 'normal', precision: 10, base: 'hex' }), '0xFF');
  assert.equal(K.formatMemoryValue({ memory: 1 / 3, format: 'normal', precision: 6, base: 'dec' }), '0.333333');
});

test('numeric parser accepts calculator numbers and rejects expressions', () => {
  assert.equal(K.parseNumericValue('12.5'), 12.5);
  assert.equal(K.parseNumericValue(' 1e3 '), 1000);
  assert.equal(K.parseNumericValue('−4.5'), -4.5);
  assert.equal(K.parseNumericValue(-2.5), -2.5);
  assert.equal(K.parseNumericValue('1/2'), null);
  assert.equal(K.parseNumericValue('2+3'), null);
  assert.equal(K.parseNumericValue(''), null);
  assert.equal(K.parseNumericValue('abc'), null);
  assert.equal(K.parseNumericValue(NaN), null);
  assert.equal(K.parseNumericValue(Infinity), null);
  assert.equal(K.parseNumericValue(null), null);
});

// ---------------------------------------------------------------------------
// Persistent state
// ---------------------------------------------------------------------------

test('KeypadState cycles modes, clamps precision and persists every field', () => {
  const storage = memoryStorage();
  const state = new K.KeypadState({ storage });
  assert.deepEqual(state.snapshot(), K.DEFAULT_KEYPAD_STATE);
  assert.equal(state.cycleAngle().angle, 'rad');
  assert.equal(state.cycleAngle().angle, 'grad');
  assert.equal(state.cycleAngle().angle, 'deg');
  state.setAngle('rad');
  state.setAngle('kelvin');
  assert.equal(state.get('angle'), 'rad');
  state.toggleExact();
  assert.equal(state.get('exact'), false);
  state.setExact(true);
  assert.equal(state.get('exact'), true);
  assert.equal(state.cycleFormat().format, 'scientific');
  assert.equal(state.cycleFormat().format, 'engineering');
  assert.equal(state.cycleFormat().format, 'normal');
  state.setFormat('scientific');
  state.setFormat('bogus');
  assert.equal(state.get('format'), 'scientific');
  state.setPrecision(12);
  assert.equal(state.get('precision'), 12);
  state.setPrecision(100);
  assert.equal(state.get('precision'), 15);
  state.setPrecision(0);
  assert.equal(state.get('precision'), 1);
  state.setPrecision(10);
  assert.equal(state.incPrecision().precision, 11);
  assert.equal(state.decPrecision().precision, 10);
  assert.equal(state.cyclePrecision().precision, 12);
  assert.equal(state.cyclePrecision().precision, 15);
  assert.equal(state.cyclePrecision().precision, 4);
  state.setPrecision(10);
  assert.equal(state.cycleBase().base, 'hex');
  assert.equal(state.cycleBase().base, 'oct');
  assert.equal(state.cycleBase().base, 'bin');
  assert.equal(state.cycleBase().base, 'dec');
  state.setBase('hex');
  assert.equal(state.toggleComplex().complex, false);
  state.setComplex(true);
  assert.equal(state.get('complex'), true);
  assert.equal(state.setTab('calculus').tab, 'calculus');
  state.setTab('does-not-exist');
  assert.equal(state.get('tab'), 'calculus');

  state.memoryStore(5);
  assert.equal(state.memoryRecall(), 5);
  state.memoryAdd(3);
  assert.equal(state.memoryRecall(), 8);
  state.memorySubtract(1.5);
  assert.equal(state.memoryRecall(), 6.5);
  state.memoryStore(0.1);
  state.memoryAdd(0.2);
  assert.equal(state.memoryRecall(), 0.3);
  state.memoryStore(-0);
  assert.ok(Object.is(state.memoryRecall(), 0));
  state.memoryStore('not a number');
  assert.equal(state.memoryRecall(), 0);
  state.memoryAdd(Infinity);
  assert.equal(state.memoryRecall(), 0);
  state.memoryStore(42);
  state.memoryClear();
  assert.equal(state.memoryRecall(), 0);

  state.setAngle('rad');
  state.setFormat('scientific');
  state.setPrecision(12);
  state.setBase('hex');
  state.setComplex(false);
  state.setTab('constants');
  state.memoryStore(255);

  const reloaded = new K.KeypadState({ storage });
  assert.deepEqual(reloaded.snapshot(), {
    tab: 'constants',
    angle: 'rad',
    exact: true,
    format: 'scientific',
    precision: 12,
    base: 'hex',
    complex: false,
    memory: 255,
  });
});

test('KeypadState tolerates corrupt storage and storage failures', () => {
  const corrupt = memoryStorage({ [K.DEFAULT_STORAGE_KEY]: '{not json' });
  assert.deepEqual(new K.KeypadState({ storage: corrupt }).snapshot(), K.DEFAULT_KEYPAD_STATE);

  const invalid = memoryStorage({
    [K.DEFAULT_STORAGE_KEY]: JSON.stringify({
      tab: 'nope', angle: 'kelvin', exact: 'yes', format: 'roman',
      precision: 999, base: 'base-13', complex: 1, memory: 'many',
    }),
  });
  assert.deepEqual(new K.KeypadState({ storage: invalid }).snapshot(), { ...K.DEFAULT_KEYPAD_STATE, precision: 15 });

  const clamped = memoryStorage({
    [K.DEFAULT_STORAGE_KEY]: JSON.stringify({ precision: -4, angle: 'rad' }),
  });
  const state = new K.KeypadState({ storage: clamped });
  assert.equal(state.get('precision'), 1);
  assert.equal(state.get('angle'), 'rad');

  const initial = new K.KeypadState({ storage: memoryStorage({ [K.DEFAULT_STORAGE_KEY]: JSON.stringify({ angle: 'rad' }) }), initial: { angle: 'grad', precision: 6 } });
  assert.equal(initial.get('angle'), 'grad');
  assert.equal(initial.get('precision'), 6);

  const failing = {
    getItem() { throw new Error('denied'); },
    setItem() { throw new Error('quota'); },
  };
  const resilient = new K.KeypadState({ storage: failing });
  assert.doesNotThrow(() => resilient.setAngle('rad'));
  assert.equal(resilient.get('angle'), 'rad');
  assert.doesNotThrow(() => new K.KeypadState({ storage: null }).setAngle('rad'));
});

test('KeypadState notifies listeners with changed keys and supports unsubscribe', () => {
  const state = new K.KeypadState({ storage: memoryStorage() });
  const events = [];
  const off = state.onChange(event => events.push(event));
  state.setAngle('rad');
  assert.equal(events.length, 1);
  assert.deepEqual(events[0].changed, ['angle']);
  assert.equal(events[0].previous.angle, 'deg');
  assert.equal(events[0].state.angle, 'rad');
  // Setting the same value emits nothing.
  state.setAngle('rad');
  assert.equal(events.length, 1);
  state.memoryStore(9);
  assert.deepEqual(events[1].changed, ['memory']);
  assert.equal(events[1].state.memory, 9);
  off();
  state.setAngle('grad');
  assert.equal(events.length, 2);

  const other = new K.KeypadState({ storage: memoryStorage() });
  const seen = [];
  other.onChange(() => { throw new Error('listener failure'); });
  other.onChange(event => seen.push(event.changed));
  assert.doesNotThrow(() => other.setAngle('rad'));
  assert.deepEqual(seen, [['angle']]);
});

// ---------------------------------------------------------------------------
// Input adapter
// ---------------------------------------------------------------------------

test('InputHostAdapter inserts at the caret, honours caret offsets and edits text', () => {
  const input = fakeInput('12+');
  input.setSelectionRange(2, 2);
  const adapter = new K.InputHostAdapter(input);
  adapter.insertText('34', { caret: 1 });
  assert.equal(input.value, '1234+');
  assert.deepEqual([input.selectionStart, input.selectionEnd], [3, 3]);
  assert.equal(input.events.length, 1);

  input.value = 'x';
  input.setSelectionRange(0, 1);
  adapter.insertText('\\frac{}{}', { caret: 6 });
  assert.equal(input.value, '\\frac{}{}');
  assert.equal(input.selectionStart, 6);

  input.value = 'abcd';
  input.setSelectionRange(4, 4);
  adapter.backspace();
  assert.equal(input.value, 'abc');
  input.setSelectionRange(1, 3);
  adapter.backspace();
  assert.equal(input.value, 'a');
  input.setSelectionRange(0, 0);
  adapter.backspace();
  assert.equal(input.value, 'a');

  adapter.clear();
  assert.equal(input.value, '');
  assert.equal(input.selectionStart, 0);

  input.value = '12345';
  input.setSelectionRange(5, 5);
  adapter.moveCaret(-2);
  assert.equal(input.selectionStart, 3);
  adapter.moveCaret(10);
  assert.equal(input.selectionStart, 5);

  input.value = '42';
  input.setSelectionRange(2, 2);
  adapter.negate();
  assert.equal(input.value, '-42');
  assert.equal(input.selectionStart, 3);
  input.setSelectionRange(3, 3);
  adapter.negate();
  assert.equal(input.value, '42');
  assert.equal(input.selectionStart, 2);
  input.value = '';
  input.setSelectionRange(0, 0);
  adapter.negate();
  assert.equal(input.value, '-');

  input.value = '99';
  input.setSelectionRange(0, 2);
  adapter.negate();
  assert.equal(input.value, '-99');
  assert.equal(input.selectionStart, 3);
  assert.equal(adapter.getValue(), '-99');
  assert.equal(adapter.command('entry.clear'), true);
  assert.equal(input.value, '');
  assert.equal(adapter.command('entry.moveRight'), true);
  assert.equal(adapter.command('calc.evaluate'), false);
  assert.equal(adapter.command('nope'), false);
});

// ---------------------------------------------------------------------------
// Controller
// ---------------------------------------------------------------------------

test('controller inserts templates through the host with notation and caret', () => {
  const storage = memoryStorage();
  const state = new K.KeypadState({ storage });
  const { host, calls } = spyHost();
  const announcements = [];
  const controller = new K.KeypadController({
    state,
    host,
    notation: 'latex',
    onAnnounce: message => announcements.push(message),
  });

  let result = controller.press('digit7');
  assert.equal(result.ok, true);
  assert.equal(result.kind, 'insert');
  assert.equal(result.handledBy, 'host');
  assert.equal(calls.inserts.at(-1).text, '7');
  assert.equal(calls.inserts.at(-1).caret, 1);
  assert.equal(calls.inserts.at(-1).notation, 'latex');

  result = controller.press('frac');
  assert.deepEqual({ text: result.text, caret: result.caret }, { text: '\\frac{}{}', caret: 6 });
  assert.equal(calls.inserts.at(-1).text, '\\frac{}{}');
  assert.equal(calls.inserts.at(-1).caret, 6);

  result = controller.press('sin');
  assert.equal(result.text, '\\sin()');
  assert.equal(result.caret, 5);

  result = controller.press('evaluate');
  assert.equal(result.ok, true);
  assert.equal(result.command, 'calc.evaluate');
  assert.equal(calls.commands.at(-1).name, 'calc.evaluate');

  result = controller.press('backspace');
  assert.equal(calls.commands.at(-1).name, 'entry.backspace');

  result = controller.press('math-does-not-exist');
  assert.equal(result.ok, false);
  assert.equal(result.reason, 'unknown-key');

  assert.ok(announcements.some(message => message.includes('Inserted')));
  assert.ok(announcements.some(message => message.includes('Fraction')));

  const plainController = new K.KeypadController({ state: new K.KeypadState({ storage }), host, notation: 'plain' });
  assert.deepEqual(
    (({ text, caret }) => ({ text, caret }))(plainController.press('frac')),
    { text: '()/()', caret: 1 },
  );
  assert.equal(plainController.press('sqrt').text, 'sqrt()');
  controller.destroy();
  plainController.destroy();
});

test('controller honours callback, host, target and event precedence', () => {
  const state = () => new K.KeypadState({ storage: memoryStorage() });
  const seen = [];
  const controller = new K.KeypadController({
    state: state(),
    onInsert(text, detail) {
      seen.push(['callback', text, detail.caret]);
      return text === '7' ? false : true;
    },
    host: { insertText(text) { seen.push(['host', text]); return true; } },
  });
  assert.equal(controller.press('digit8').handledBy, 'callback');
  assert.deepEqual(seen.at(-1), ['callback', '8', 1]);
  assert.equal(controller.press('digit7').handledBy, 'host');
  assert.deepEqual(seen.at(-1), ['host', '7']);

  const events = [];
  const eventController = new K.KeypadController({
    state: state(),
    dispatch(name, detail) {
      events.push([name, detail.text ?? detail.command]);
      return name === 'calculator-keypad:insert' && detail.text === '7';
    },
  });
  assert.equal(eventController.press('digit7').handledBy, 'event');
  const declined = eventController.press('digit8');
  assert.equal(declined.ok, false);
  assert.equal(declined.reason, 'no-target');
  const unhandled = eventController.press('evaluate');
  assert.equal(unhandled.ok, false);
  assert.equal(unhandled.reason, 'unhandled-command');
  assert.deepEqual(events.map(item => item[0]), [
    'calculator-keypad:insert',
    'calculator-keypad:insert',
    'calculator-keypad:command',
  ]);

  const targetInput = fakeInput('');
  const targetController = new K.KeypadController({ state: state(), target: targetInput });
  const res = targetController.press('digit5');
  assert.equal(res.ok, true);
  assert.equal(res.handledBy, 'target');
  assert.equal(targetInput.value, '5');
  targetController.press('evaluate');
  assert.equal(targetInput.value, '5');

  const fallbackHost = spyHost({ commandResult: { 'entry.negate': false } });
  const fallbackController = new K.KeypadController({ state: state(), host: fallbackHost.host });
  const fallback = fallbackController.press('negate');
  assert.equal(fallback.ok, true);
  assert.equal(fallback.kind, 'insert');
  assert.equal(fallbackHost.calls.commands.at(-1).name, 'entry.negate');
  assert.equal(fallbackHost.calls.inserts.at(-1).text, '-');
});

test('host failures become structured errors and announcements', () => {
  const failing = new K.KeypadController({
    state: new K.KeypadState({ storage: memoryStorage() }),
    onAnnounce: () => {},
    host: {
      insertText() { throw new Error('entry is read-only'); },
      command() { throw new Error('evaluation unavailable'); },
    },
  });
  const insertResult = failing.press('digit7');
  assert.equal(insertResult.ok, false);
  assert.equal(insertResult.reason, 'host-error');
  assert.equal(insertResult.error, 'entry is read-only');
  const commandResult = failing.press('evaluate');
  assert.equal(commandResult.ok, false);
  assert.equal(commandResult.reason, 'host-error');
  assert.equal(commandResult.error, 'evaluation unavailable');
  failing.destroy();
});

test('controller switches modes through mode bar and mode keys', () => {
  const storage = memoryStorage();
  const state = new K.KeypadState({ storage });
  const events = [];
  const announcements = [];
  const controller = new K.KeypadController({
    state,
    onModeChange: (snapshot, changed) => events.push({ snapshot, changed }),
    onAnnounce: message => announcements.push(message),
  });

  controller.press('bar-angle');
  assert.equal(state.get('angle'), 'rad');
  assert.deepEqual(events.at(-1).changed, ['angle']);
  assert.ok(announcements.at(-1).includes('radians'));

  controller.press('bar-angle');
  assert.equal(state.get('angle'), 'grad');
  controller.press('bar-angle');
  assert.equal(state.get('angle'), 'deg');

  controller.press('mode-rad');
  assert.equal(state.get('angle'), 'rad');
  controller.press('mode-deg');
  assert.equal(state.get('angle'), 'deg');

  controller.press('bar-exact');
  assert.equal(state.get('exact'), false);
  assert.ok(announcements.at(-1).includes('decimal'));
  controller.press('mode-exact');
  assert.equal(state.get('exact'), true);
  controller.press('mode-decimal');
  assert.equal(state.get('exact'), false);
  controller.press('bar-exact');
  assert.equal(state.get('exact'), true);

  controller.press('bar-format');
  assert.equal(state.get('format'), 'scientific');
  controller.press('bar-format');
  assert.equal(state.get('format'), 'engineering');
  controller.press('mode-scientific');
  assert.equal(state.get('format'), 'scientific');
  controller.press('mode-normal');
  assert.equal(state.get('format'), 'normal');

  controller.press('bar-precision');
  assert.equal(state.get('precision'), 12);
  controller.press('mode-precision-dec');
  assert.equal(state.get('precision'), 11);
  controller.press('mode-precision-inc');
  assert.equal(state.get('precision'), 12);
  controller.press('mode-precision-inc');
  controller.press('mode-precision-inc');
  controller.press('mode-precision-inc');
  assert.equal(state.get('precision'), 15);
  controller.press('mode-precision-inc');
  assert.equal(state.get('precision'), 15);

  controller.press('bar-base');
  assert.equal(state.get('base'), 'hex');
  controller.press('mode-base-dec');
  assert.equal(state.get('base'), 'dec');
  controller.press('mode-base-bin');
  assert.equal(state.get('base'), 'bin');

  controller.press('mode-complex');
  assert.equal(state.get('complex'), false);
  controller.press('mode-complex');
  assert.equal(state.get('complex'), true);

  assert.ok(announcements.some(message => message.includes('Precision: 12 digits')));
  assert.ok(announcements.some(message => message.includes('Number base: binary')));
  controller.destroy();
});

test('controller memory register persists and requires a numeric value', async () => {
  const storage = memoryStorage();
  const state = new K.KeypadState({ storage });
  const { host, calls } = spyHost({ value: '12.5' });
  const memoryEvents = [];
  const announcements = [];
  const controller = new K.KeypadController({
    state,
    host,
    onMemoryChange: (value, snapshot, text) => memoryEvents.push({ value, text }),
    onAnnounce: message => announcements.push(message),
  });

  let res = controller.press('memory-store');
  assert.equal(res.ok, true);
  assert.equal(state.memoryRecall(), 12.5);
  assert.equal(memoryEvents.at(-1).value, 12.5);
  assert.equal(memoryEvents.at(-1).text, '12.5');

  calls.value = '2.5';
  res = controller.press('memory-add');
  assert.equal(res.ok, true);
  assert.equal(state.memoryRecall(), 15);

  calls.value = '5';
  res = controller.press('memory-subtract');
  assert.equal(res.ok, true);
  assert.equal(state.memoryRecall(), 10);

  res = controller.press('memory-recall');
  assert.equal(res.ok, true);
  assert.equal(res.text, '10');
  assert.equal(res.caret, 2);
  assert.equal(calls.inserts.at(-1).text, '10');

  calls.value = 'not-a-number';
  res = controller.press('memory-store');
  assert.equal(res.ok, false);
  assert.equal(res.reason, 'no-value');
  assert.equal(state.memoryRecall(), 10);
  assert.ok(announcements.some(message => message.includes('No numeric value')));

  calls.value = null;
  res = controller.press('memory-add');
  assert.equal(res.ok, false);
  assert.equal(res.reason, 'no-value');

  controller.press('memory-clear');
  assert.equal(state.memoryRecall(), 0);
  assert.equal(memoryEvents.at(-1).value, 0);

  // Persisted value is visible after a reload.
  calls.value = '7';
  controller.press('memory-store');
  assert.equal(new K.KeypadState({ storage }).memoryRecall(), 7);

  // Async value providers are supported.
  const asyncController = new K.KeypadController({
    state: new K.KeypadState({ storage: memoryStorage() }),
    getValue: async () => '3.25',
  });
  res = await asyncController.press('memory-store');
  assert.equal(res.ok, true);
  assert.equal(asyncController.state.memoryRecall(), 3.25);
  asyncController.destroy();
  controller.destroy();
});

test('controller switches tabs and reports tab changes', () => {
  const state = new K.KeypadState({ storage: memoryStorage() });
  const tabs = [];
  const announcements = [];
  const controller = new K.KeypadController({
    state,
    onTabChange: tab => tabs.push(tab),
    onAnnounce: message => announcements.push(message),
  });
  assert.equal(controller.switchTab('functions').ok, true);
  assert.equal(state.get('tab'), 'functions');
  assert.deepEqual(tabs, ['functions']);
  assert.equal(announcements.at(-1), 'Functions keys');
  assert.equal(controller.switchTab('nope').ok, false);
  assert.equal(controller.switchTab('nope').reason, 'unknown-tab');
  assert.equal(state.get('tab'), 'functions');
  controller.destroy();
});

test('constant symbol style is configurable', () => {
  const { host, calls } = spyHost();
  const controller = new K.KeypadController({
    state: new K.KeypadState({ storage: memoryStorage() }),
    host,
    notation: 'latex',
    constantStyle: 'symbol',
  });
  controller.press('const-hbar');
  assert.equal(calls.inserts.at(-1).text, '\\hbar');
  assert.equal(calls.inserts.at(-1).caret, 5);
  controller.press('const-eps0');
  assert.equal(calls.inserts.at(-1).text, '\\varepsilon_0');
  controller.destroy();
});

test('shortcut events respect tabs, editable fields and interactive controls', () => {
  const storage = memoryStorage();
  const state = new K.KeypadState({ storage });
  const { host, calls } = spyHost();
  const controller = new K.KeypadController({ state, host, notation: 'latex' });

  // Tab shortcut works from a text field because it is a modifier chord.
  let res = controller.handleShortcut(keyEvent('2', { altKey: true }), { editable: true });
  assert.equal(res.kind, 'tab');
  assert.equal(state.get('tab'), 'functions');

  // Function shortcut inserts through the active tab.
  res = controller.handleShortcut(keyEvent('S', { altKey: true }), { editable: true });
  assert.equal(res.ok, true);
  assert.equal(calls.inserts.at(-1).text, '\\sin()');

  // Plain characters are left to a text field.
  assert.equal(controller.handleShortcut(keyEvent('7'), { editable: true }), null);
  // Enter evaluates from a text field.
  res = controller.handleShortcut(keyEvent('Enter'), { editable: true });
  assert.equal(res.command, 'calc.evaluate');
  // Plain keys work when focus is not in a field.
  res = controller.handleShortcut(keyEvent('7'), {});
  assert.equal(res.ok, true);
  assert.equal(calls.inserts.at(-1).text, '7');

  // Buttons keep their native Enter/Space activation; chords still work.
  assert.equal(controller.handleShortcut(keyEvent('Enter'), { interactive: true }), null);
  assert.equal(controller.handleShortcut(keyEvent(' '), { interactive: true }), null);
  res = controller.handleShortcut(keyEvent('C', { altKey: true }), { interactive: true });
  assert.equal(res.ok, true);
  assert.equal(calls.inserts.at(-1).text, '\\cos()');

  // Tab-scoped duplicate shortcuts resolve against the active tab.
  controller.switchTab('basic');
  controller.handleShortcut(keyEvent('R', { altKey: true }), {});
  assert.equal(calls.inserts.at(-1).text, '\\sqrt{}');
  controller.switchTab('memory');
  controller.handleShortcut(keyEvent('R', { altKey: true }), {});
  assert.equal(calls.inserts.at(-1).command ?? null, null);
  assert.equal(controller.state.memoryRecall(), 0);
  assert.equal(calls.inserts.at(-1).text, '0');
  res = controller.handleShortcut(keyEvent('G', { altKey: true, shiftKey: true }), {});
  assert.equal(res.command, 'mode.angle.cycle');
  assert.equal(state.get('angle'), 'rad');

  // Guarded events are ignored.
  assert.equal(controller.handleShortcut(keyEvent('7', { defaultPrevented: true }), {}), null);
  assert.equal(controller.handleShortcut(keyEvent('7', { isComposing: true }), {}), null);
  assert.equal(controller.handleShortcut(keyEvent('7', { repeat: true }), {}), null);
  assert.equal(controller.handleShortcut(keyEvent('S', { ctrlKey: true, altKey: true }), {}), null);
  controller.destroy();
});

// ---------------------------------------------------------------------------
// Host adapters
// ---------------------------------------------------------------------------

test('host adapters integrate inputs and the WYSIWYG editor', () => {
  const input = fakeInput('ab');
  const adapted = createInputHost(input);
  assert.ok(adapted instanceof K.InputHostAdapter);
  adapted.insertText('X', { caret: 1 });
  assert.equal(input.value, 'abX');

  const calls = { paste: [], history: 0, setDoc: [], focus: 0, backspaces: 0, eval: 0 };
  const editor = {
    smartPaste(payload) { calls.paste.push(payload); return { format: 'latex' }; },
    insertText() { return true; },
    deleteBackward() { calls.backspaces += 1; },
    pushHistory() { calls.history += 1; },
    setDoc(doc, opts) { calls.setDoc.push({ doc, opts }); },
    focus() { calls.focus += 1; },
  };
  const host = createEditorHost(editor, { onEvaluate: () => { calls.eval += 1; return true; }, getValue: () => 12 });
  assert.equal(host.insertText('\\frac{1}{2}'), true);
  assert.deepEqual(calls.paste.at(-1), { text: '\\frac{1}{2}' });
  assert.equal(host.command('entry.backspace'), true);
  assert.equal(calls.backspaces, 1);
  assert.equal(host.command('entry.clear'), true);
  assert.equal(calls.history, 1);
  assert.equal(calls.setDoc.at(-1).doc.type, 'math');
  assert.deepEqual(calls.setDoc.at(-1).doc.children, []);
  assert.equal(host.command('calc.evaluate'), true);
  assert.equal(calls.eval, 1);
  assert.equal(host.command('unknown.command'), false);
  assert.equal(host.getValue(), 12);
  host.focus();
  assert.equal(calls.focus, 1);

  const failingEditor = { smartPaste: () => ({ format: 'error', error: 'bad' }) };
  const failingHost = createEditorHost(failingEditor);
  assert.equal(failingHost.insertText('\\frac{'), false);
  assert.equal(failingHost.getValue(), null);
  assert.throws(() => createEditorHost(null));
});

// ---------------------------------------------------------------------------
// Rendering
// ---------------------------------------------------------------------------

test('renderKeypadHTML emits accessible labels, shortcuts and panels', () => {
  const html = K.renderKeypadHTML();
  assert.ok(html.includes('class="ckp-modebar"'));
  assert.ok(html.includes('role="tablist"'));
  assert.ok(html.includes('class="ckp-announcer"'));
  assert.ok(html.includes('aria-live="polite"'));
  assert.ok(!html.includes('@@'));

  // Every key is present with a text label, aria label, shortcut attribute and tooltip.
  for (const key of K.KEY_DEFINITIONS) {
    const pattern = new RegExp(`<button[^>]*data-key="${key.id.replace(/[-/\\^$*+?.()|[\\]{}]/g, '\\\\$&')}"[^>]*>`);
    const match = html.match(pattern);
    assert.ok(match, `button for ${key.id}`);
    const tag = match[0];
    assert.ok(tag.includes(`data-shortcut="${key.shortcut}"`), `${key.id} shortcut attr`);
    assert.ok(tag.includes(`aria-keyshortcuts="${key.shortcut}"`), `${key.id} aria-keyshortcuts`);
    assert.ok(tag.includes(`aria-label="${K.escapeHtml(key.ariaLabel)}"`), `${key.id} aria-label`);
    assert.ok(tag.includes(`title="${K.escapeHtml(key.title)}"`), `${key.id} title`);
    const labelIndex = html.indexOf(`data-key="${key.id}"`);
    const labelChunk = html.slice(labelIndex, labelIndex + 500);
    assert.ok(labelChunk.includes(`<span class="ckp-key-label">${K.escapeHtml(key.label)}</span>`), `${key.id} visible label`);
  }

  // Mode bar buttons expose label, value and shortcut.
  for (const item of K.MODE_BAR_ITEMS) {
    assert.ok(html.includes(`data-mode-key="${item.id}"`));
    assert.ok(html.includes(`data-command="${item.command}"`));
    assert.ok(html.includes(`aria-keyshortcuts="${item.shortcut}"`));
  }
  // Basic panel is active; the others are hidden.
  assert.ok(html.includes('data-tab-panel="basic">'));
  for (const tab of K.KEYPAD_TABS.slice(1)) {
    assert.ok(html.includes(`data-tab-panel="${tab.id}" hidden>`), `${tab.id} hidden`);
  }
  assert.ok(html.includes('role="tab"'));
  assert.ok(html.includes('aria-selected="true"'));
  assert.ok(html.includes('aria-controls="ckp-panel-basic"'));
  assert.ok(html.includes('id="ckp-panel-basic"'));
  assert.ok(html.includes('data-readout="memory"'));
  assert.ok(html.includes('data-readout="precision"'));
  assert.ok(html.includes('>d/dx<'));
  assert.ok(html.includes('>sin<'));
  assert.ok(html.includes('>2×2<'));
});

test('renderKeypadHTML reflects modes, pressed states and readouts', () => {
  const snapshot = {
    tab: 'modes', angle: 'rad', exact: false, format: 'scientific',
    precision: 12, base: 'hex', complex: false, memory: 255,
  };
  const html = K.renderKeypadHTML(snapshot, { idPrefix: 'calc' });
  assert.ok(html.includes('data-tab-panel="modes">'));
  assert.ok(html.includes('data-tab-panel="basic" hidden>'));
  assert.ok(html.includes('id="calc-panel-modes"'));
  assert.ok(html.includes('aria-controls="calc-panel-modes"'));
  assert.ok(html.includes('data-mode-key="bar-angle"'));
  assert.ok(html.includes('>RAD<'));
  assert.ok(html.includes('>Decimal<'));
  assert.ok(html.includes('>Scientific<'));
  assert.ok(html.includes('>12<'));
  assert.ok(html.includes('>HEX<'));
  assert.ok(html.includes('>0xFF<'));
  assert.ok(html.includes('Precision: <strong>12 digits</strong>'));
  assert.ok(html.includes('Memory: <strong>0xFF</strong>'));

  const pressed = (id) => {
    const index = html.indexOf(`data-key="${id}"`);
    const chunk = html.slice(index, index + 400);
    return /aria-pressed="true"/.test(chunk);
  };
  assert.equal(pressed('mode-rad'), true);
  assert.equal(pressed('mode-deg'), false);
  assert.equal(pressed('mode-decimal'), true);
  assert.equal(pressed('mode-exact'), false);
  assert.equal(pressed('mode-scientific'), true);
  assert.equal(pressed('mode-normal'), false);
  assert.equal(pressed('mode-base-hex'), true);
  assert.equal(pressed('mode-base-dec'), false);
  assert.equal(pressed('mode-complex'), false);

  assert.equal(K.modeBarValueText('bar-angle', snapshot), 'RAD');
  assert.equal(K.modeBarValueText('bar-exact', snapshot), 'Decimal');
  assert.equal(K.modeBarValueText('bar-format', snapshot), 'Scientific');
  assert.equal(K.modeBarValueText('bar-precision', snapshot), '12');
  assert.equal(K.modeBarValueText('bar-base', snapshot), 'HEX');
  assert.equal(K.modeBarValueText('bar-memory', snapshot), '0xFF');
  assert.ok(K.modeBarAriaLabel('bar-angle', snapshot).includes('radians'));
  assert.ok(K.modeBarAriaLabel('bar-angle', snapshot).includes('gradians'));
  assert.ok(K.modeBarAriaLabel('bar-memory', snapshot).includes('0xFF'));
  assert.equal(K.getPressedState('mode-rad', snapshot), true);
  assert.equal(K.getPressedState('mode-deg', snapshot), false);
  assert.equal(K.getPressedState('digit7', snapshot), undefined);
  assert.equal(K.escapeHtml('<a href="x">&</a>'), '&lt;a href=&quot;x&quot;&gt;&amp;&lt;/a&gt;');
});

test('CSS and HTML integration assets exist and cover every theme', () => {
  const cssPath = path.resolve(ROOT, 'app/styles/calculator-keypad.css');
  assert.ok(fs.existsSync(cssPath), 'keypad stylesheet');
  const css = fs.readFileSync(cssPath, 'utf8');
  for (const token of [
    '.ckp-key', '.ckp-modebar', '.ckp-tabs', '.ckp-key:focus-visible',
    'html[data-contrast="high"]', '@container ckp', 'prefers-reduced-motion',
    'pointer: coarse', '--surface', '--primary', 'STIX Two Math',
  ]) assert.ok(css.includes(token), `stylesheet should include ${token}`);
  const fragmentPath = path.resolve(ROOT, 'app/index.fragment.html');
  if (fs.existsSync(fragmentPath)) {
    const fragment = fs.readFileSync(fragmentPath, 'utf8');
    for (const needle of [
      'calculator-keypad.css', 'calculator-keypad.js', 'id="calculator-keypad"',
      'data-keypad-target="#calculator-entry"', 'new CalculatorKeypad', 'createEditorHost',
    ]) assert.ok(fragment.includes(needle), `fragment should include ${needle}`);
  }
  const readmePath = path.resolve(ROOT, 'README.md');
  if (fs.existsSync(readmePath)) {
    const readme = fs.readFileSync(readmePath, 'utf8');
    if (readme.includes('# Formularly scientific keypad')) {
      for (const needle of [
        'app/js/ui/calculator-keypad.js', 'app/styles/calculator-keypad.css', 'calculator-keypad.test.mjs',
        'calculator-keypad:insert', 'calculator-keypad:command', 'node --test', 'Shortcuts', 'Accessibility',
      ]) assert.ok(readme.includes(needle), `README should mention ${needle}`);
    }
  }
});

// ---------------------------------------------------------------------------
// Optional cross-check with Formularly's LaTeX parser (present in the repo)
// ---------------------------------------------------------------------------

test('LaTeX templates parse with Formularly core when available', async () => {
  const candidates = [
    path.resolve(ROOT, 'app/js/core/latex.js'),
    process.env.FORMULARLY_REPO ? path.resolve(process.env.FORMULARLY_REPO, 'app/js/core/latex.js') : null,
    path.resolve(ROOT, '../../..', 'app/js/core/latex.js'),
  ].filter(Boolean);
  const corePath = candidates.find(candidate => fs.existsSync(candidate));
  assert.ok(corePath, 'Formularly core latex.js should be reachable');
  const core = await import(pathToFileURL(corePath).href);
  for (const key of K.KEY_DEFINITIONS) {
    if (key.action.type !== 'insert') continue;
    const template = K.materializeInsert(key, 'latex');
    const parsed = core.parseLatex(template.text);
    assert.ok(parsed.doc, `${key.id} parsed`);
    assert.equal(parsed.warnings?.length || 0, 0, `${key.id} warnings: ${(parsed.warnings || []).join('; ')}`);
    const roundTrip = core.toLatex(parsed.doc);
    assert.ok(typeof roundTrip === 'string');
  }
  for (const key of K.KEY_DEFINITIONS) {
    if (!key.constant) continue;
    const template = K.materializeInsert(key, 'latex', { constantStyle: 'symbol' });
    const parsed = core.parseLatex(template.text);
    assert.equal(parsed.warnings?.length || 0, 0, `${key.id} symbol warnings`);
  }
});

test('partial fraction key lives in the calculus tab and reaches the help overlay', () => {
  const key = K.getKey('partfrac');
  assert.ok(key);
  assert.equal(key.tab, 'calculus');
  assert.equal(key.label, 'Partial fractions');
  assert.equal(key.shortcut, 'Alt+Shift+9');
  assert.equal(K.resolveKeyShortcut('Alt+Shift+9', 'calculus').id, 'partfrac');
  assert.ok(K.shortcutEntries().some(entry => entry.id === 'partfrac' && entry.label === 'Partial fraction decomposition'));
  assert.deepEqual(K.materializeInsert(key, 'plain'), { text: 'partfrac(, x)', caret: 9 });
  assert.deepEqual(K.materializeInsert(key, 'latex'), { text: '\\operatorname{partfrac}(, x)', caret: 24 });
});
