import test from 'node:test';
import assert from 'node:assert/strict';

import {
  ShortcutRegistry,
  installCalculatorShortcuts,
  parseCombo,
  formatCombo,
  storageCombo,
  comboFromEvent,
  DEFAULT_CALCULATOR_SHORTCUTS,
} from '../../app/js/core/keyboard.js';
import {
  DEFAULT_APP_SHORTCUTS,
  APP_SHORTCUT_GROUPS,
  SHORTCUT_SCHEMA_VERSION,
  SHORTCUT_STORAGE_KEY,
  ShortcutPreferences,
  installAppShortcuts,
  migrateShortcutData,
  allDefaultShortcuts,
  windowShortcutCombos,
} from '../../app/js/core/shortcut-map.js';
import { mountShortcutSettings } from '../../app/js/ui/shortcut-settings.js';
import { installDom, ShimEvent } from './dom-shim.mjs';

function keyEvent(init = {}) {
  return {
    key: '',
    code: '',
    ctrlKey: false,
    metaKey: false,
    altKey: false,
    shiftKey: false,
    repeat: false,
    defaultPrevented: false,
    cancelable: true,
    preventDefaultCalls: 0,
    stopPropagationCalls: 0,
    preventDefault() { this.defaultPrevented = true; this.preventDefaultCalls += 1; },
    stopPropagation() { this.stopPropagationCalls += 1; },
    ...init,
  };
}

function memoryStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem(key) { return map.has(key) ? map.get(key) : null; },
    setItem(key, value) { map.set(key, String(value)); },
    removeItem(key) { map.delete(key); },
    read(key) { return map.has(key) ? map.get(key) : null; },
  };
}

function handlerMap() {
  const calls = [];
  const handlers = {};
  for (const def of DEFAULT_APP_SHORTCUTS) {
    handlers[def.command] = (event, ctx, entry) => { calls.push(entry.id); };
  }
  return { calls, handlers };
}

function buildAppRegistry(options = {}) {
  const registry = new ShortcutRegistry({ platform: options.platform || 'win', groupOrder: APP_SHORTCUT_GROUPS });
  const { calls, handlers } = handlerMap();
  installAppShortcuts(registry, handlers);
  return { registry, calls, handlers };
}

function fakeKeyTarget() {
  const listeners = [];
  return {
    addEventListener(type, fn) { if (type === 'keydown') listeners.push(fn); },
    removeEventListener(type, fn) {
      const index = listeners.indexOf(fn);
      if (index >= 0) listeners.splice(index, 1);
    },
    dispatch(event) { for (const fn of [...listeners]) fn(event); },
    get size() { return listeners.length; },
  };
}

test('storage combos keep the primary modifier portable across platforms', () => {
  assert.equal(storageCombo('Ctrl+Shift+P', 'win'), 'Mod+Shift+P');
  assert.equal(storageCombo('Ctrl+Shift+P', 'linux'), 'Mod+Shift+P');
  assert.equal(storageCombo('Cmd+Shift+P', 'mac'), 'Mod+Shift+P');
  assert.equal(storageCombo('Ctrl+P', 'mac'), 'Ctrl+P');
  assert.equal(storageCombo('Meta+P', 'win'), 'Meta+P');
  assert.equal(storageCombo('Alt+Shift+s', 'win'), 'Alt+Shift+S');
  assert.equal(storageCombo('Mod++', 'win'), 'Mod++');

  assert.equal(comboFromEvent({ key: 'p', code: 'KeyP', ctrlKey: true, shiftKey: true }, 'win'), 'Mod+Shift+P');
  assert.equal(comboFromEvent({ key: 'P', code: 'KeyP', metaKey: true, shiftKey: true }, 'mac'), 'Mod+Shift+P');
  assert.equal(comboFromEvent({ key: '?', code: 'Slash', shiftKey: true }, 'win'), '?');
  assert.equal(comboFromEvent({ key: 'Control', ctrlKey: true }, 'win'), '');
  assert.equal(comboFromEvent({ key: 'Dead' }, 'win'), '');
  assert.equal(comboFromEvent(null, 'win'), '');
});

test('registry rebinding updates dispatch, metadata and overrides', () => {
  const { registry, calls } = buildAppRegistry();
  assert.equal(registry.handleKeydown(keyEvent({ key: 's', code: 'KeyS', ctrlKey: true }), { scopes: ['global'] }), true);
  assert.deepEqual(calls, ['app.save']);
  assert.equal(registry.isCustomized('app.save'), false);

  const desc = registry.rebind('app.save', 'Mod+Shift+S');
  assert.equal(desc.combo, 'Ctrl+Shift+S');
  assert.equal(registry.isCustomized('app.save'), true);
  assert.deepEqual(registry.bindingOverrides(), { 'app.save': 'Mod+Shift+S' });

  assert.equal(registry.handleKeydown(keyEvent({ key: 's', code: 'KeyS', ctrlKey: true }), { scopes: ['global'] }), false);
  assert.equal(registry.handleKeydown(keyEvent({ key: 's', code: 'KeyS', ctrlKey: true, shiftKey: true }), { scopes: ['global'] }), true);
  assert.deepEqual(calls, ['app.save', 'app.save']);

  registry.rebind('editor.fraction', ['Mod+Shift+K', 'F2']);
  assert.equal(registry.handleKeydown(keyEvent({ key: 'k', code: 'KeyK', ctrlKey: true, shiftKey: true }), { scopes: ['editor', 'global'] }), true);
  assert.equal(registry.handleKeydown(keyEvent({ key: 'F2', code: 'F2' }), { scopes: ['editor', 'global'] }), true);
  assert.equal(registry.handleKeydown(keyEvent({ key: 'f', code: 'KeyF', ctrlKey: true }), { scopes: ['editor', 'global'] }), false);
  assert.deepEqual(registry.bindingOverrides(), {
    'app.save': 'Mod+Shift+S',
    'editor.fraction': ['Mod+Shift+K', 'F2'],
  });

  const reset = registry.resetBinding('app.save');
  assert.equal(reset.combo, 'Ctrl+S');
  assert.equal(registry.isCustomized('app.save'), false);
  assert.equal(registry.handleKeydown(keyEvent({ key: 's', code: 'KeyS', ctrlKey: true }), { scopes: ['global'] }), true);

  registry.resetAllBindings();
  assert.deepEqual(registry.bindingOverrides(), {});
  assert.equal(registry.handleKeydown(keyEvent({ key: 'f', code: 'KeyF', ctrlKey: true }), { scopes: ['editor', 'global'] }), true);

  assert.equal(registry.resetBinding('missing.command'), null);
  assert.equal(registry.has('app.save'), true);
  const defaults = registry.defaults();
  assert.deepEqual(defaults['editor.redo'], ['Mod+Shift+Z', 'Mod+Y']);
  assert.deepEqual(defaults['app.save'], ['Mod+S']);
});

test('registry change listeners fire for binding changes and registration', () => {
  const registry = new ShortcutRegistry({ platform: 'win' });
  const changes = [];
  const off = registry.onChange(change => changes.push(change));
  registry.register('Mod+K', () => {}, { id: 'demo', label: 'Demo' });
  registry.rebind('demo', 'Mod+L');
  registry.resetBinding('demo');
  registry.resetAllBindings();
  registry.unregister('demo');
  assert.deepEqual(changes.map(c => c.type), ['register', 'rebind', 'reset', 'reset-all', 'unregister']);
  off();
  registry.register('Mod+J', () => {}, { id: 'demo2', label: 'Demo 2' });
  assert.equal(changes.length, 5);
  assert.throws(() => registry.onChange('not a function'), TypeError);
});

test('binding validation reports syntax errors and conflicts', () => {
  const { registry } = buildAppRegistry();
  assert.equal(registry.checkBinding('app.save', 'Mod+S').ok, true);
  assert.equal(registry.checkBinding('missing', 'Mod+S').code, 'UNKNOWN_COMMAND');

  const invalid = registry.checkBinding('app.save', 'Ctrl+');
  assert.equal(invalid.ok, false);
  assert.equal(invalid.code, 'INVALID_COMBO');

  const conflict = registry.checkBinding('app.save', 'Mod+O');
  assert.equal(conflict.ok, false);
  assert.equal(conflict.code, 'CONFLICT');
  assert.equal(conflict.conflicts[0].id, 'app.open');
  assert.match(conflict.error, /Open equation/);

  const duplicate = registry.checkBinding('app.save', ['Mod+K', 'Ctrl+K']);
  assert.equal(duplicate.ok, false);
  assert.equal(duplicate.code, 'DUPLICATE_SHORTCUT');

  assert.throws(() => registry.rebind('app.save', 'Mod+O'), err => err.code === 'CONFLICT' && err.conflicts[0].id === 'app.open');
  assert.equal(registry.get('app.save').combos[0].comboId, 'Ctrl+S');
  assert.equal(registry.conflictsFor('app.save', 'Mod+O')[0].id, 'app.open');
  assert.deepEqual(registry.conflictsFor('app.save', 'Ctrl+'), []);

  registry.rebind('app.save', 'Mod+O', { force: true });
  assert.equal(registry.get('app.save').combos[0].comboId, 'Ctrl+O');
  registry.resetAllBindings();
});

test('default app shortcuts are unique, complete and scope-aware', () => {
  const ids = DEFAULT_APP_SHORTCUTS.map(def => def.id);
  assert.equal(new Set(ids).size, ids.length);
  for (const def of DEFAULT_APP_SHORTCUTS) {
    assert.ok(def.label && def.description && def.group, `metadata for ${def.id}`);
    const combos = Array.isArray(def.combos) ? def.combos : [def.combos];
    assert.ok(combos.length >= 1);
    for (const combo of combos) assert.doesNotThrow(() => parseCombo(combo, 'win'));
  }
  assert.equal(allDefaultShortcuts().length, DEFAULT_APP_SHORTCUTS.length + DEFAULT_CALCULATOR_SHORTCUTS.length);

  const { registry, calls } = buildAppRegistry();
  for (const def of DEFAULT_APP_SHORTCUTS) {
    const check = registry.checkBinding(def.id, def.combos);
    assert.equal(check.ok, true, `${def.id} has no conflicts: ${check.error || ''}`);
    assert.ok(registry.get(def.id));
  }
  assert.equal(registry.list().length, DEFAULT_APP_SHORTCUTS.length);
  const groups = [...new Set(registry.list().map(item => item.group))];
  const ranks = groups.map(group => APP_SHORTCUT_GROUPS.indexOf(group));
  assert.deepEqual(ranks, [...ranks].sort((a, b) => a - b));

  // Editor commands only fire while the editor scope is active.
  assert.equal(registry.handleKeydown(keyEvent({ key: 'f', code: 'KeyF', ctrlKey: true }), { scopes: ['global'] }), false);
  assert.equal(registry.handleKeydown(keyEvent({ key: 'f', code: 'KeyF', ctrlKey: true }), { scopes: ['editor', 'global'] }), true);
  assert.deepEqual(calls, ['editor.fraction']);

  // Global file commands respect text-entry guards.
  const input = { tagName: 'INPUT', getAttribute: () => 'text' };
  assert.equal(registry.handleKeydown(keyEvent({ key: 's', code: 'KeyS', ctrlKey: true, target: input }), { scopes: ['global'], target: input }), true);
  assert.equal(registry.handleKeydown(keyEvent({ key: 'o', code: 'KeyO', ctrlKey: true, target: input }), { scopes: ['global'], target: input }), false);
  assert.equal(registry.handleKeydown(keyEvent({ key: 'n', code: 'KeyN', ctrlKey: true, target: input }), { scopes: ['global'], target: input }), false);
  assert.equal(registry.handleKeydown(keyEvent({ key: 'p', code: 'KeyP', ctrlKey: true, shiftKey: true, target: input }), { scopes: ['global'], target: input }), true);

  const dispose = installAppShortcuts(new ShortcutRegistry({ platform: 'win' }), { save() {} }, { filter: def => def.id === 'app.save' });
  assert.deepEqual(dispose.ids, ['app.save']);
  dispose();
});

test('undo and redo bindings cover both redo combinations', () => {
  const { registry, calls } = buildAppRegistry();
  assert.equal(registry.handleKeydown(keyEvent({ key: 'z', code: 'KeyZ', ctrlKey: true }), { scopes: ['editor', 'global'] }), true);
  assert.equal(registry.handleKeydown(keyEvent({ key: 'z', code: 'KeyZ', ctrlKey: true, shiftKey: true }), { scopes: ['editor', 'global'] }), true);
  assert.equal(registry.handleKeydown(keyEvent({ key: 'y', code: 'KeyY', ctrlKey: true }), { scopes: ['editor', 'global'] }), true);
  assert.deepEqual(calls, ['editor.undo', 'editor.redo', 'editor.redo']);
  const redo = registry.get('editor.redo');
  assert.deepEqual(redo.combos.map(c => formatCombo(c.parsed, 'win')), ['Ctrl+Shift+Z', 'Ctrl+Y']);
});

test('ShortcutPreferences persists sparse overrides and restores them', () => {
  const storage = memoryStorage();
  const { registry, calls } = buildAppRegistry();
  const store = new ShortcutPreferences({ registry, storage });
  assert.deepEqual(store.overrides(), {});
  assert.equal(store.warnings.length, 0);

  const events = [];
  store.subscribe(change => events.push(change.type));

  const assigned = store.assign('app.save', 'Mod+Shift+S');
  assert.equal(assigned.ok, true);
  assert.equal(assigned.combo, 'Ctrl+Shift+S');
  assert.deepEqual(store.overrides(), { 'app.save': 'Mod+Shift+S' });
  const payload = JSON.parse(storage.read(SHORTCUT_STORAGE_KEY));
  assert.deepEqual(payload, { version: SHORTCUT_SCHEMA_VERSION, overrides: { 'app.save': 'Mod+Shift+S' } });

  assert.equal(registry.handleKeydown(keyEvent({ key: 's', code: 'KeyS', ctrlKey: true }), { scopes: ['global'] }), false);
  assert.equal(registry.handleKeydown(keyEvent({ key: 's', code: 'KeyS', ctrlKey: true, shiftKey: true }), { scopes: ['global'] }), true);
  assert.deepEqual(calls, ['app.save']);

  const conflict = store.assign('app.open', 'Mod+Shift+S');
  assert.equal(conflict.ok, false);
  assert.equal(conflict.code, 'CONFLICT');
  assert.equal(conflict.conflicts[0].id, 'app.save');
  assert.deepEqual(store.overrides(), { 'app.save': 'Mod+Shift+S' });

  assert.equal(store.assign('app.open', 'Ctrl+').code, 'INVALID_COMBO');
  assert.equal(store.assign('app.open', '').code, 'INVALID_COMBO');
  assert.equal(store.assign('nope', 'Mod+J').code, 'UNKNOWN_COMMAND');
  assert.equal(store.assign('app.open', 'Mod+S').ok, true);

  const listed = store.list();
  const saveRow = listed.find(row => row.id === 'app.save');
  assert.equal(saveRow.isCustom, true);
  assert.equal(saveRow.defaultCombo, 'Ctrl+S');
  assert.deepEqual(saveRow.keysList[0], ['Ctrl', 'Shift', 'S']);
  const openRow = listed.find(row => row.id === 'app.open');
  assert.equal(openRow.isCustom, true);

  // Assigning the default value removes the override instead of storing it.
  assert.equal(store.reset('app.open').ok, true);
  assert.deepEqual(store.overrides(), { 'app.save': 'Mod+Shift+S' });
  assert.equal(store.assign('app.save', 'Mod+S').ok, true);
  assert.deepEqual(store.overrides(), {});
  assert.equal(store.reset('missing').ok, false);

  store.assign('editor.fraction', 'Mod+Shift+K');
  store.assign('editor.root', 'Mod+Shift+W');
  assert.deepEqual(Object.keys(store.overrides()).sort(), ['editor.fraction', 'editor.root']);
  const resetAll = store.resetAll();
  assert.equal(resetAll.ok, true);
  assert.deepEqual(store.overrides(), {});
  assert.deepEqual(events, ['assign', 'assign', 'reset', 'assign', 'assign', 'assign', 'reset-all']);

  // A fresh store reloads the saved override into a new registry.
  store.assign('app.save', 'Mod+Shift+S');
  const second = buildAppRegistry();
  const reloaded = new ShortcutPreferences({ registry: second.registry, storage });
  assert.deepEqual(reloaded.overrides(), { 'app.save': 'Mod+Shift+S' });
  assert.equal(second.registry.handleKeydown(keyEvent({ key: 's', code: 'KeyS', ctrlKey: true, shiftKey: true }), { scopes: ['global'] }), true);
  assert.equal(second.registry.handleKeydown(keyEvent({ key: 's', code: 'KeyS', ctrlKey: true }), { scopes: ['global'] }), false);
});

test('ShortcutPreferences survives unavailable storage', () => {
  const registry = new ShortcutRegistry({ platform: 'win' });
  installAppShortcuts(registry, handlerMap().handlers);

  const throwingRead = new ShortcutPreferences({
    registry,
    storage: { getItem() { throw new Error('blocked'); }, setItem() { throw new Error('blocked'); } },
  });
  assert.equal(throwingRead.warnings.length, 1);
  assert.deepEqual(throwingRead.overrides(), {});
  const result = throwingRead.assign('app.save', 'Mod+Shift+S');
  assert.equal(result.ok, true);
  assert.ok(throwingRead.warnings.some(text => /could not be saved/.test(text)));
  assert.equal(registry.get('app.save').combos[0].comboId, 'Ctrl+Shift+S');

  const memory = new ShortcutPreferences({ registry: new ShortcutRegistry({ platform: 'win' }), storage: null });
  assert.equal(memory.save(), false);
  assert.throws(() => new ShortcutPreferences({}), TypeError);
});

test('stored shortcut maps migrate from legacy layouts', () => {
  const legacy = migrateShortcutData('{"save":"Ctrl+Shift+S"}', {
    platform: 'win', defaults: DEFAULT_APP_SHORTCUTS,
  });
  assert.equal(legacy.version, SHORTCUT_SCHEMA_VERSION);
  assert.equal(legacy.migrated, true);
  assert.deepEqual(legacy.overrides, { 'app.save': 'Mod+Shift+S' });

  const defaultsOnly = migrateShortcutData({ 'app.save': 'Mod+S', fraction: 'Ctrl+F', 'editor.root': 'Mod+R' }, {
    platform: 'win', defaults: DEFAULT_APP_SHORTCUTS,
  });
  assert.deepEqual(defaultsOnly.overrides, {});
  assert.equal(defaultsOnly.migrated, true);

  const bindings = migrateShortcutData({ version: 0, bindings: [{ id: 'editor.root', combo: 'Mod+8' }] }, {
    platform: 'win', defaults: DEFAULT_APP_SHORTCUTS,
  });
  assert.deepEqual(bindings.overrides, { 'editor.root': 'Mod+8' });

  const wrapped = migrateShortcutData({ shortcuts: { fraction: ['Mod+Shift+4', 'Mod+Shift+5'], 'editor.bold': { combo: 'Mod+Shift+B' } } }, {
    platform: 'win', defaults: DEFAULT_APP_SHORTCUTS,
  });
  assert.deepEqual(wrapped.overrides, {
    'editor.fraction': ['Mod+Shift+4', 'Mod+Shift+5'],
    'editor.bold': 'Mod+Shift+B',
  });

  const invalid = migrateShortcutData({
    'app.save': 'Ctrl+',
    'editor.italic': 42,
    'unknown.command': 'Mod+9',
    'editor.subscript': 'Mod+Shift+L',
  }, { platform: 'win', defaults: DEFAULT_APP_SHORTCUTS });
  assert.deepEqual(invalid.overrides, { 'editor.subscript': 'Mod+Shift+L' });
  assert.equal(invalid.warnings.length, 3);
  assert.ok(invalid.warnings.some(text => /not valid/.test(text)));
  assert.ok(invalid.warnings.some(text => /Unknown shortcut command/.test(text)));

  const broken = migrateShortcutData('{not json', { platform: 'win', defaults: DEFAULT_APP_SHORTCUTS });
  assert.deepEqual(broken.overrides, {});
  assert.equal(broken.warnings.length, 1);

  const current = migrateShortcutData({ version: 1, overrides: { 'app.save': 'Mod+Shift+S' } }, {
    platform: 'win', defaults: DEFAULT_APP_SHORTCUTS,
  });
  assert.equal(current.migrated, false);
  assert.deepEqual(current.overrides, { 'app.save': 'Mod+Shift+S' });

  const mac = migrateShortcutData({ save: 'Mod+Shift+S' }, { platform: 'mac', defaults: DEFAULT_APP_SHORTCUTS });
  assert.deepEqual(mac.overrides, { 'app.save': 'Mod+Shift+S' });
});

test('loading legacy storage migrates it and skips conflicting entries', () => {
  const storage = memoryStorage({
    [SHORTCUT_STORAGE_KEY]: JSON.stringify({
      'app.open': 'Mod+S',
      'app.save': 'Ctrl+Shift+S',
      'editor.fraction': 'Ctrl+F',
    }),
  });
  const { registry } = buildAppRegistry();
  const store = new ShortcutPreferences({ registry, storage });
  assert.deepEqual(store.overrides(), { 'app.save': 'Mod+Shift+S' });
  assert.ok(store.warnings.some(text => /already used/.test(text)));
  const saved = JSON.parse(storage.read(SHORTCUT_STORAGE_KEY));
  assert.equal(saved.version, SHORTCUT_SCHEMA_VERSION);
  assert.deepEqual(saved.overrides, { 'app.save': 'Mod+Shift+S' });
  assert.equal(registry.handleKeydown(keyEvent({ key: 's', code: 'KeyS', ctrlKey: true, shiftKey: true }), { scopes: ['global'] }), true);
});

test('stored preferences follow the platform modifier', () => {
  const storage = memoryStorage({
    [SHORTCUT_STORAGE_KEY]: JSON.stringify({ version: 1, overrides: { 'app.save': 'Mod+Shift+S' } }),
  });
  const { registry } = buildAppRegistry({ platform: 'mac' });
  new ShortcutPreferences({ registry, storage, platform: 'mac' });
  assert.equal(registry.handleKeydown(keyEvent({ key: 'S', code: 'KeyS', metaKey: true, shiftKey: true }), { scopes: ['global'] }), true);
  assert.equal(registry.handleKeydown(keyEvent({ key: 's', code: 'KeyS', ctrlKey: true, shiftKey: true }), { scopes: ['global'] }), false);
});

test('Close and Exit use Cmd+W and Cmd+Q only in the macOS window', () => {
  const combosIn = (desktop, platform) => {
    const registry = new ShortcutRegistry({ platform });
    installAppShortcuts(registry, handlerMap().handlers, { combos: windowShortcutCombos(desktop) });
    return ['app.close', 'app.exit', 'app.save'].map(id => registry.get(id).combos.map(c => c.comboId).join(' '));
  };
  assert.deepEqual(combosIn({ isNative: true, platform: 'macos' }, 'mac'), ['Cmd+W', 'Cmd+Q', 'Cmd+S']);
  assert.deepEqual(combosIn({ isNative: true, platform: 'windows' }, 'win'), ['Ctrl+F4', 'Alt+F4', 'Ctrl+S']);
  assert.deepEqual(combosIn(undefined, 'mac'), ['Cmd+F4', 'Alt+F4', 'Cmd+S']);
});

test('calculator commands share the remapping store and scopes', () => {
  const registry = new ShortcutRegistry({ platform: 'win' });
  const calls = [];
  installAppShortcuts(registry, handlerMap().handlers);
  installCalculatorShortcuts(registry, {
    evaluate: () => calls.push('evaluate'),
    toggleExact: () => calls.push('toggleExact'),
  });
  const store = new ShortcutPreferences({ registry, storage: memoryStorage() });

  // Editor and calculator scopes do not block each other; global commands do.
  assert.equal(registry.checkBinding('calculator.toggleExact', 'Mod+F').ok, true);
  assert.equal(registry.checkBinding('calculator.toggleExact', 'Mod+S').ok, false);
  assert.equal(registry.checkBinding('calculator.toggleExact', 'Mod+Enter').ok, true);

  assert.equal(store.assign('calculator.toggleExact', 'Mod+Enter').ok, true);
  assert.equal(registry.checkBinding('calculator.evaluate', 'Mod+Enter').ok, false);
  assert.equal(registry.checkBinding('calculator.evaluate', 'Mod+Shift+D').ok, true);

  const result = store.assign('calculator.toggleExact', 'Mod+Alt+X');
  assert.equal(result.ok, true);
  assert.equal(registry.handleKeydown(keyEvent({ key: 'x', code: 'KeyX', ctrlKey: true, altKey: true }), { scopes: ['calculator', 'global'] }), true);
  assert.deepEqual(calls, ['toggleExact']);
  assert.equal(registry.handleKeydown(keyEvent({ key: 'd', code: 'KeyD', ctrlKey: true, shiftKey: true }), { scopes: ['calculator', 'global'] }), false);
});

test('shortcut settings dialog edits, validates and resets bindings', () => {
  const doc = installDom();
  const container = doc.createElement('div');
  doc.body.appendChild(container);
  const keyTarget = fakeKeyTarget();
  const { registry } = buildAppRegistry();
  const storage = memoryStorage();
  const store = new ShortcutPreferences({ registry, storage });
  const announcements = [];
  const controller = mountShortcutSettings(container, store, {
    document: doc,
    keyTarget,
    onAnnounce: (message, kind) => announcements.push({ message, kind }),
  });

  const rows = container.querySelectorAll('[data-shortcut-id]');
  assert.equal(rows.length, DEFAULT_APP_SHORTCUTS.length);
  assert.equal(container.querySelectorAll('.shortcut-group').length >= 5, true);
  assert.equal(container.querySelectorAll('.shortcut-fixed-row').length, 11);
  assert.match(container.textContent, /Presentation mode/);
  assert.match(container.textContent, /Present solve steps/);
  assert.match(container.querySelector('[data-shortcut-id="app.save"]').textContent, /Save equation/);

  // Start capture, ignore a bare modifier, then record a new combination.
  container.querySelector('[data-shortcut-id="app.save"] [data-shortcut-action="change"]').click();
  assert.equal(controller.isCapturing(), true);
  assert.equal(controller.getCaptureId(), 'app.save');
  assert.equal(registry.isSuspended(), true);
  assert.match(container.querySelector('[data-shortcut-status]').textContent, /Press the new shortcut/);

  keyTarget.dispatch(keyEvent({ key: 'Control', ctrlKey: true }));
  assert.equal(controller.isCapturing(), true);
  assert.match(container.querySelector('[data-shortcut-status]').textContent, /Hold the modifiers/);

  keyTarget.dispatch(keyEvent({ key: 's', code: 'KeyS', ctrlKey: true, shiftKey: true }));
  assert.equal(controller.isCapturing(), false);
  assert.equal(registry.isSuspended(), false);
  assert.deepEqual(store.overrides(), { 'app.save': 'Mod+Shift+S' });
  assert.match(container.querySelector('[data-shortcut-status]').textContent, /Shortcut updated for Save equation/);
  assert.match(container.querySelector('[data-shortcut-id="app.save"]').textContent, /Ctrl.*Shift.*S/);
  assert.equal(container.querySelector('[data-shortcut-id="app.save"]').getAttribute('data-custom'), 'true');
  assert.equal(container.querySelector('[data-shortcut-id="app.save"] [data-shortcut-action="reset"]').hasAttribute('disabled'), false);

  // A conflicting combination keeps capture open and explains the clash.
  container.querySelector('[data-shortcut-id="app.open"] [data-shortcut-action="change"]').click();
  keyTarget.dispatch(keyEvent({ key: 'f', code: 'KeyF', ctrlKey: true }));
  assert.equal(controller.isCapturing(), true);
  assert.match(container.querySelector('[data-shortcut-status]').textContent, /Insert fraction/);
  assert.equal(store.overrides()['app.open'], undefined);

  keyTarget.dispatch(keyEvent({ key: 'Escape', code: 'Escape' }));
  assert.equal(controller.isCapturing(), false);
  assert.equal(registry.isSuspended(), false);
  assert.match(container.querySelector('[data-shortcut-status]').textContent, /cancelled/);

  // Reset restores one command; Restore all defaults clears every override.
  container.querySelector('[data-shortcut-id="app.save"] [data-shortcut-action="reset"]').click();
  assert.deepEqual(store.overrides(), {});
  store.assign('editor.fraction', 'Mod+Shift+F');
  controller.refresh();
  container.querySelector('[data-shortcut-action="reset-all"]').click();
  assert.deepEqual(store.overrides(), {});
  assert.match(container.querySelector('[data-shortcut-status]').textContent, /All shortcuts restored/);

  assert.ok(announcements.some(item => /Shortcut updated/.test(item.message)));
  assert.ok(announcements.some(item => /cancelled/.test(item.message)));

  // Cancel button in capture mode and cleanup on destroy.
  controller.beginCapture('editor.root');
  container.querySelector('[data-shortcut-id="editor.root"] [data-shortcut-action="change"]').click();
  assert.equal(controller.isCapturing(), false);
  controller.beginCapture('editor.root');
  assert.equal(keyTarget.size, 1);
  controller.destroy();
  assert.equal(keyTarget.size, 0);
  assert.equal(container.childNodes.length, 0);

  assert.throws(() => mountShortcutSettings(null, store), TypeError);
  assert.throws(() => mountShortcutSettings(container, null), TypeError);
});

test('settings dialog renders multiple bindings and escape-free capture warnings', () => {
  const doc = installDom();
  const container = doc.createElement('div');
  doc.body.appendChild(container);
  const keyTarget = fakeKeyTarget();
  const { registry } = buildAppRegistry();
  const store = new ShortcutPreferences({ registry, storage: memoryStorage() });
  const controller = mountShortcutSettings(container, store, { document: doc, keyTarget });
  const redoText = container.querySelector('[data-shortcut-id="editor.redo"]').textContent;
  assert.match(redoText, /Ctrl/);
  assert.match(redoText, /Shift/);
  assert.match(redoText, /Z/);
  assert.match(redoText, /Y/);
  controller.beginCapture('editor.bold');
  keyTarget.dispatch({ key: 'Dead', preventDefault() {}, stopPropagation() {} });
  assert.match(container.querySelector('[data-shortcut-status]').textContent, /cannot be used/);
  controller.destroy();
});
