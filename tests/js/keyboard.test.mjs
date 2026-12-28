import test from 'node:test';
import assert from 'node:assert/strict';
import {
  ShortcutRegistry,
  DEFAULT_CALCULATOR_SHORTCUTS,
  detectPlatform,
  normalizeKey,
  comboId,
  parseCombo,
  comboParts,
  formatCombo,
  formatMenuCombo,
  toAriaKeyShortcut,
  keyFromCode,
  comboCandidates,
  isEditableTarget,
  isActivationControl,
  installCalculatorShortcuts,
  createTypingKeyRouter,
} from '../../app/js/core/keyboard.js';

function keyEvent(init = {}) {
  return {
    key: '',
    code: '',
    ctrlKey: false,
    metaKey: false,
    altKey: false,
    shiftKey: false,
    defaultPrevented: false,
    cancelable: true,
    preventDefaultCalls: 0,
    stopPropagationCalls: 0,
    preventDefault() { this.defaultPrevented = true; this.preventDefaultCalls += 1; },
    stopPropagation() { this.stopPropagationCalls += 1; },
    ...init,
  };
}

function fakeTarget() {
  const listeners = new Map();
  return {
    addEventListener(type, fn, capture) {
      const key = `${type}:${capture ? 'c' : 'b'}`;
      if (!listeners.has(key)) listeners.set(key, []);
      listeners.get(key).push(fn);
    },
    removeEventListener(type, fn, capture) {
      const key = `${type}:${capture ? 'c' : 'b'}`;
      const list = listeners.get(key) || [];
      const idx = list.indexOf(fn);
      if (idx >= 0) list.splice(idx, 1);
    },
    dispatch(type, event) {
      for (const capture of [true, false]) {
        for (const fn of [...(listeners.get(`${type}:${capture ? 'c' : 'b'}`) || [])]) fn(event);
      }
    },
    listenerCount(type = 'keydown') {
      return (listeners.get(`${type}:c`)?.length || 0) + (listeners.get(`${type}:b`)?.length || 0);
    },
  };
}

test('detectPlatform reads navigator-like objects', () => {
  assert.equal(detectPlatform({ platform: 'MacIntel' }), 'mac');
  assert.equal(detectPlatform({ userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)' }), 'win');
  assert.equal(detectPlatform({ platform: 'Linux x86_64' }), 'linux');
  assert.equal(detectPlatform({ userAgentData: { platform: 'macOS' } }), 'mac');
  assert.equal(detectPlatform(null), 'other');
});

test('normalizeKey canonicalises names and letters', () => {
  assert.equal(normalizeKey('Esc'), 'Escape');
  assert.equal(normalizeKey('Return'), 'Enter');
  assert.equal(normalizeKey(' '), 'Space');
  assert.equal(normalizeKey('space'), 'Space');
  assert.equal(normalizeKey('up'), 'ArrowUp');
  assert.equal(normalizeKey('A'), 'a');
  assert.equal(normalizeKey('f12'), 'F12');
  assert.equal(normalizeKey('+'), '+');
});

test('parseCombo resolves Mod per platform and canonicalises order', () => {
  assert.deepEqual(parseCombo('Mod+K', 'win'), { key: 'k', ctrl: true, meta: false, alt: false, shift: false });
  assert.deepEqual(parseCombo('Mod+K', 'linux'), { key: 'k', ctrl: true, meta: false, alt: false, shift: false });
  assert.deepEqual(parseCombo('Mod+K', 'mac'), { key: 'k', ctrl: false, meta: true, alt: false, shift: false });
  const a = parseCombo('shift+ctrl+p', 'win');
  const b = parseCombo('Ctrl+Shift+P', 'win');
  assert.equal(comboId(a), comboId(b));
  assert.equal(comboId(a), 'Ctrl+Shift+P');
  assert.deepEqual(parseCombo('Ctrl++', 'win'), { key: '+', ctrl: true, meta: false, alt: false, shift: false });
  assert.equal(comboId(parseCombo('Ctrl++', 'win')), 'Ctrl++');
  assert.equal(parseCombo('Shift+?', 'win').key, '?');
  assert.equal(parseCombo('Alt+Enter', 'win').key, 'Enter');
});

test('parseCombo rejects malformed shortcuts', () => {
  assert.throws(() => parseCombo('', 'win'), /empty/i);
  assert.throws(() => parseCombo('   ', 'win'), /empty/i);
  assert.throws(() => parseCombo('Ctrl+', 'win'), /non-modifier|needs/i);
  assert.throws(() => parseCombo('Ctrl+Shift', 'win'), /non-modifier|needs/i);
  assert.throws(() => parseCombo('Ctrl+A+B', 'win'), /more than one key/i);
  assert.throws(() => parseCombo(42, 'win'), TypeError);
});

test('formatCombo and comboParts adapt to platform', () => {
  assert.equal(formatCombo('Mod+Shift+D', 'win'), 'Ctrl+Shift+D');
  assert.equal(formatCombo('Mod+Shift+D', 'mac'), 'Cmd+Shift+D');
  assert.deepEqual(comboParts('Mod+Shift+D', 'linux'), ['Ctrl', 'Shift', 'D']);
  assert.deepEqual(comboParts('Mod+ArrowUp', 'mac'), ['Cmd', '↑']);
  assert.equal(formatCombo('Alt+Enter', 'mac'), 'Option+Enter');
  assert.equal(formatMenuCombo('Mod+Shift+Z', 'mac'), '⇧⌘Z');
  assert.equal(formatMenuCombo('Ctrl+Alt+Mod+K', 'mac'), '⌃⌥⌘K');
  assert.equal(formatMenuCombo('Alt+Enter', 'mac'), '⌥↩');
  assert.equal(formatMenuCombo('Mod+Shift+Z', 'win'), 'Ctrl+Shift+Z');
  assert.equal(formatCombo('Alt+Enter', 'win'), 'Alt+Enter');
  assert.equal(formatCombo('Escape', 'win'), 'Esc');
});

test('toAriaKeyShortcut emits WAI-ARIA key names', () => {
  assert.equal(toAriaKeyShortcut('Mod+Shift+D', 'win'), 'Control+Shift+D');
  assert.equal(toAriaKeyShortcut('Mod+Shift+D', 'mac'), 'Meta+Shift+D');
  assert.equal(toAriaKeyShortcut('Alt+Enter', 'win'), 'Alt+Enter');
  assert.equal(toAriaKeyShortcut('ArrowUp', 'win'), 'ArrowUp');
  assert.equal(toAriaKeyShortcut('?', 'win'), '?');
});

test('keyFromCode maps layout-independent key codes', () => {
  assert.equal(keyFromCode('KeyA'), 'a');
  assert.equal(keyFromCode('Digit1'), '1');
  assert.equal(keyFromCode('Numpad7'), '7');
  assert.equal(keyFromCode('Slash'), '/');
  assert.equal(keyFromCode('NumpadAdd'), '+');
  assert.equal(keyFromCode('Space'), 'Space');
  assert.equal(keyFromCode('F5'), 'F5');
  assert.equal(keyFromCode('Unknown'), '');
  assert.equal(keyFromCode(''), '');
});

test('comboCandidates handles shifted symbols, Option and layout fallbacks', () => {
  const ctrlShiftD = comboCandidates(keyEvent({ key: 'D', code: 'KeyD', ctrlKey: true, shiftKey: true }));
  assert.deepEqual(ctrlShiftD, ['Ctrl+Shift+D']);

  const shift1 = comboCandidates(keyEvent({ key: '!', code: 'Digit1', shiftKey: true }));
  assert.ok(shift1.includes('Shift+!'));
  assert.ok(shift1.includes('Shift+1'));
  assert.ok(shift1.includes('!'));

  const question = comboCandidates(keyEvent({ key: '?', code: 'Slash', shiftKey: true }));
  assert.ok(question.includes('Shift+?'));
  assert.ok(question.includes('Shift+/'));
  assert.ok(question.includes('?'));

  const optionE = comboCandidates(keyEvent({ key: '´', code: 'KeyE', altKey: true }));
  assert.ok(optionE.includes('Alt+´'));
  assert.ok(optionE.includes('Alt+E'));

  assert.deepEqual(comboCandidates(keyEvent({ key: ' ', code: 'Space' })), ['Space']);
  assert.deepEqual(comboCandidates(keyEvent({ key: 'Dead', code: 'Digit2' })), ['2']);
  assert.deepEqual(comboCandidates(keyEvent({ key: 'Unidentified', code: '' })), []);
  assert.deepEqual(comboCandidates(null), []);
});

test('isEditableTarget distinguishes text entry from other controls', () => {
  const el = (tagName, attrs = {}) => ({
    tagName,
    getAttribute: name => (name in attrs ? attrs[name] : null),
    isContentEditable: !!attrs.contenteditable,
  });
  assert.equal(isEditableTarget(el('INPUT', { type: 'text' })), true);
  assert.equal(isEditableTarget(el('INPUT')), true);
  assert.equal(isEditableTarget(el('INPUT', { type: 'checkbox' })), false);
  assert.equal(isEditableTarget(el('INPUT', { type: 'range' })), false);
  assert.equal(isEditableTarget(el('TEXTAREA')), true);
  assert.equal(isEditableTarget(el('SELECT')), true);
  assert.equal(isEditableTarget(el('BUTTON')), false);
  assert.equal(isEditableTarget(el('DIV', { contenteditable: 'true' })), true);
  assert.equal(isEditableTarget(el('DIV', { role: 'textbox' })), true);
  assert.equal(isEditableTarget(null), false);
});

test('registry registers, dispatches, describes and disposes', () => {
  const reg = new ShortcutRegistry({ platform: 'linux' });
  const seen = [];
  const off = reg.register('Mod+K', (event, ctx, entry) => { seen.push(entry.id); }, {
    id: 'palette', label: 'Open palette', description: 'Search every command', group: 'Accessibility',
  });
  assert.equal(reg.has('palette'), true);
  const event = keyEvent({ key: 'k', code: 'KeyK', ctrlKey: true });
  assert.equal(reg.handleKeydown(event), true);
  assert.deepEqual(seen, ['palette']);
  assert.equal(event.preventDefaultCalls, 1);

  const desc = reg.describe(reg.get('palette'));
  assert.equal(desc.combo, 'Ctrl+K');
  assert.deepEqual(desc.keys, ['Ctrl', 'K']);
  assert.deepEqual(desc.keysList, [['Ctrl', 'K']]);
  assert.equal(desc.ariaKeyshortcuts, 'Control+K');
  assert.equal(desc.label, 'Open palette');
  assert.equal(desc.group, 'Accessibility');

  off();
  assert.equal(reg.has('palette'), false);
  assert.equal(reg.handleKeydown(keyEvent({ key: 'k', code: 'KeyK', ctrlKey: true })), false);
});

test('plain keys are blocked in text fields unless allowInInput; shortcuts with modifiers still work', () => {
  const reg = new ShortcutRegistry({ platform: 'win' });
  let hits = 0;
  reg.register('?', () => { hits++; }, { id: 'help.plain', label: 'Help' });
  reg.register('Enter', () => { hits++; }, { id: 'calc.enter', label: 'Evaluate', allowInInput: true });
  reg.register('ArrowUp', () => { hits++; }, { id: 'calc.up', label: 'Previous' });
  reg.register('Mod+S', () => { hits++; }, { id: 'save', label: 'Save' });
  reg.register('F1', () => { hits++; }, { id: 'help.f1', label: 'Help F1' });

  const input = { tagName: 'INPUT', getAttribute: () => 'text' };
  assert.equal(reg.handleKeydown(keyEvent({ key: '?', code: 'Slash', shiftKey: true, target: input }), { target: input }), false);
  assert.equal(reg.handleKeydown(keyEvent({ key: 'ArrowUp', code: 'ArrowUp', target: input }), { target: input }), false);
  assert.equal(reg.handleKeydown(keyEvent({ key: 'Enter', code: 'Enter', target: input }), { target: input }), true);
  assert.equal(reg.handleKeydown(keyEvent({ key: 's', code: 'KeyS', ctrlKey: true, target: input }), { target: input }), true);
  assert.equal(reg.handleKeydown(keyEvent({ key: 'F1', code: 'F1', target: input }), { target: input }), true);
  assert.equal(hits, 3);
  // Outside a text field the plain shortcut fires.
  assert.equal(reg.handleKeydown(keyEvent({ key: '?', code: 'Slash', shiftKey: true, target: { tagName: 'DIV' } }), { target: { tagName: 'DIV' } }), true);
  assert.equal(hits, 4);
});

test('scopes, priority and most-recent binding resolve deterministically', () => {
  const reg = new ShortcutRegistry({ platform: 'win' });
  const order = [];
  reg.register('Enter', () => { order.push('global'); }, { id: 'g', label: 'Global', scope: 'global' });
  reg.register('Enter', () => { order.push('calc'); }, { id: 'c', label: 'Calc', scope: 'calculator' });
  reg.register('Enter', () => { order.push('star'); }, { id: 's', label: 'Star', scope: '*' });

  const ev = keyEvent({ key: 'Enter', code: 'Enter' });
  assert.equal(reg.handleKeydown(ev, { scopes: ['calculator', 'global'] }), true);
  assert.deepEqual(order, ['calc']);
  assert.equal(reg.match(ev, { scopes: ['calculator', 'global'] })[0].id, 'c');
  assert.equal(reg.match(ev, { scopes: [] })[0].id, 'g');
  assert.equal(reg.match(ev, { scopes: ['other'] })[0].id, 'g'); // global is always appended

  order.length = 0;
  reg.register('Enter', () => { order.push('priority'); }, { id: 'p', label: 'Priority', scope: 'global', priority: 10 });
  assert.equal(reg.handleKeydown(keyEvent({ key: 'Enter', code: 'Enter' }), { scopes: ['calculator', 'global'] }), true);
  assert.deepEqual(order, ['priority']);
});

test('a handler returning false lets the next matching binding run', () => {
  const reg = new ShortcutRegistry({ platform: 'win' });
  const calls = [];
  reg.register('Enter', () => { calls.push('first'); return false; }, { id: 'first', label: 'First', scope: 'global' });
  reg.register('Enter', () => { calls.push('second'); }, { id: 'second', label: 'Second', scope: 'global' });
  // Most recent registration is tried first, returns false, then the older one runs.
  const ev = keyEvent({ key: 'Enter', code: 'Enter' });
  assert.equal(reg.handleKeydown(ev), true);
  assert.deepEqual(calls, ['second']);
  assert.equal(ev.preventDefaultCalls, 1);

  const reg2 = new ShortcutRegistry({ platform: 'win' });
  reg2.register('Enter', () => false, { id: 'no', label: 'No' });
  const ev2 = keyEvent({ key: 'Enter', code: 'Enter' });
  assert.equal(reg2.handleKeydown(ev2), false);
  assert.equal(ev2.preventDefaultCalls, 0);
});

test('when predicates, enabled flags and suspension gate dispatch', () => {
  const reg = new ShortcutRegistry({ platform: 'win' });
  let hits = 0;
  let allowed = false;
  reg.register('Mod+E', () => { hits++; }, { id: 'e', label: 'E', when: ctx => ctx.allowed === true });
  const ev = () => keyEvent({ key: 'e', code: 'KeyE', ctrlKey: true });
  assert.equal(reg.handleKeydown(ev(), { allowed }), false);
  allowed = true;
  assert.equal(reg.handleKeydown(ev(), { allowed }), true);
  assert.equal(hits, 1);

  reg.setEnabled('e', false);
  assert.equal(reg.handleKeydown(ev(), { allowed }), false);
  reg.setEnabled('e', true);
  reg.suspend();
  assert.equal(reg.isSuspended(), true);
  assert.equal(reg.handleKeydown(ev(), { allowed }), false);
  reg.resume();
  assert.equal(reg.handleKeydown(ev(), { allowed }), true);
  assert.equal(hits, 2);

  // A throwing predicate is treated as false, not as a crash.
  reg.register('Mod+T', () => { hits++; }, { id: 't', label: 'T', when: () => { throw new Error('boom'); } });
  assert.equal(reg.handleKeydown(keyEvent({ key: 't', code: 'KeyT', ctrlKey: true })), false);
});

test('already-prevented events are left alone', () => {
  const reg = new ShortcutRegistry({ platform: 'win' });
  let hits = 0;
  reg.register('Mod+K', () => { hits++; }, { id: 'k', label: 'K' });
  const ev = keyEvent({ key: 'k', code: 'KeyK', ctrlKey: true });
  ev.defaultPrevented = true;
  assert.equal(reg.handleKeydown(ev), false);
  assert.equal(hits, 0);
});

test('multiple combinations and replacement by id', () => {
  const reg = new ShortcutRegistry({ platform: 'win' });
  let hits = 0;
  const disposeOld = reg.register(['F1', '?'], () => { hits++; }, { id: 'help', label: 'Help' });
  assert.equal(reg.handleKeydown(keyEvent({ key: 'F1', code: 'F1' })), true);
  assert.equal(reg.handleKeydown(keyEvent({ key: '?', code: 'Slash', shiftKey: true })), true);
  assert.equal(hits, 2);
  const desc = reg.describe(reg.get('help'));
  assert.deepEqual(desc.combos, ['F1', '?']);
  assert.equal(desc.combo, 'F1');

  const disposeNew = reg.register('Mod+H', () => { hits += 10; }, { id: 'help', label: 'Help' });
  // The stale disposer must not remove the replacement.
  disposeOld();
  assert.equal(reg.has('help'), true);
  assert.equal(reg.handleKeydown(keyEvent({ key: 'h', code: 'KeyH', ctrlKey: true })), true);
  assert.equal(hits, 12);
  assert.equal(reg.unregister('Mod+H'), true);
  assert.equal(reg.has('help'), false);
  disposeNew();
});

test('list orders by group and search matches label, description and combo', () => {
  const reg = new ShortcutRegistry({ platform: 'win' });
  reg.register('Enter', () => {}, { id: 'calculator.evaluate', label: 'Evaluate expression', description: 'Calculate the current entry', group: 'Calculator' });
  reg.register('Mod+Shift+D', () => {}, { id: 'calculator.toggleExact', label: 'Toggle exact / decimal', description: 'Switch result format', group: 'Calculator' });
  reg.register('F1', () => {}, { id: 'a11y.help', label: 'Show keyboard shortcuts', description: 'Open the shortcut list', group: 'Accessibility' });
  reg.register('Mod+S', () => {}, { id: 'app.save', label: 'Save equation', description: 'Write the file', group: 'General' });

  const list = reg.list();
  assert.deepEqual(list.map(x => x.id), ['a11y.help', 'calculator.evaluate', 'calculator.toggleExact', 'app.save']);

  const exact = reg.search('exact');
  assert.equal(exact.length, 1);
  assert.equal(exact[0].id, 'calculator.toggleExact');
  assert.equal(reg.search('copy')[0], undefined);
  assert.equal(reg.search('current entry')[0].id, 'calculator.evaluate');
  assert.equal(reg.search('Ctrl+Shift+D')[0].id, 'calculator.toggleExact');
  assert.equal(reg.search('save file')[0].id, 'app.save');
  assert.equal(reg.search('').length, 4);
  assert.equal(reg.search('', { limit: 2 }).length, 2);
  assert.equal(reg.search('zzz').length, 0);
});

test('run invokes commands by id and respects state', () => {
  const reg = new ShortcutRegistry({ platform: 'win' });
  const calls = [];
  reg.register('Mod+K', (event, ctx, entry) => { calls.push([ctx.source, entry.id]); }, { id: 'palette', label: 'Palette' });
  assert.equal(reg.run('palette', { source: 'palette' }), true);
  assert.deepEqual(calls, [['palette', 'palette']]);
  reg.setEnabled('palette', false);
  assert.equal(reg.run('palette', {}), false);
  assert.equal(reg.run('missing'), false);
  reg.setEnabled('palette', true);
  reg.register('Mod+Z', () => false, { id: 'no', label: 'No' });
  assert.equal(reg.run('no'), false);
});

test('attach listens on a target and supplies context', () => {
  const reg = new ShortcutRegistry({ platform: 'win' });
  let hit = 0;
  reg.register('Enter', (event, ctx) => { if (ctx.scopes.includes('calculator')) hit++; }, { id: 'e', label: 'E', scope: 'calculator', allowInInput: true });
  const target = fakeTarget();
  const detach = reg.attach(target, { capture: true, context: () => ({ scopes: ['calculator'] }) });
  assert.equal(target.listenerCount(), 1);
  target.dispatch('keydown', keyEvent({ key: 'Enter', code: 'Enter' }));
  assert.equal(hit, 1);
  detach();
  assert.equal(target.listenerCount(), 0);
  target.dispatch('keydown', keyEvent({ key: 'Enter', code: 'Enter' }));
  assert.equal(hit, 1);
  assert.throws(() => reg.attach(null), TypeError);
});

test('default calculator shortcuts install only for provided handlers and can be overridden', () => {
  const reg = new ShortcutRegistry({ platform: 'win' });
  const calls = [];
  const dispose = installCalculatorShortcuts(reg, {
    evaluate: () => calls.push('evaluate'),
    clearEntry: () => calls.push('clear'),
    toggleExact: () => calls.push('exact'),
  }, { combos: { 'calculator.toggleExact': 'Mod+E' } });
  assert.deepEqual(dispose.ids, ['calculator.evaluate', 'calculator.clearEntry', 'calculator.toggleExact']);
  assert.equal(reg.has('calculator.historyPrev'), false);

  const input = { tagName: 'INPUT', getAttribute: () => 'text' };
  assert.equal(reg.handleKeydown(keyEvent({ key: 'Enter', code: 'Enter', target: input }), { scopes: ['calculator'], target: input }), true);
  assert.equal(reg.handleKeydown(keyEvent({ key: 'Escape', code: 'Escape', target: input }), { scopes: ['calculator'], target: input }), true);
  assert.equal(reg.handleKeydown(keyEvent({ key: 'e', code: 'KeyE', ctrlKey: true }), { scopes: ['calculator'] }), true);
  // Default Mod+Shift+D is no longer bound for toggleExact.
  assert.equal(reg.handleKeydown(keyEvent({ key: 'd', code: 'KeyD', ctrlKey: true, shiftKey: true }), { scopes: ['calculator'] }), false);
  assert.deepEqual(calls, ['evaluate', 'clear', 'exact']);

  dispose();
  assert.equal(reg.has('calculator.evaluate'), false);
  assert.equal(reg.list().length, 0);
});

test('default calculator shortcut table is well formed', () => {
  const ids = new Set();
  const combos = new Set();
  for (const def of DEFAULT_CALCULATOR_SHORTCUTS) {
    assert.ok(def.id.startsWith('calculator.'));
    assert.ok(def.command);
    assert.ok(def.label);
    assert.equal(ids.has(def.id), false);
    assert.equal(combos.has(def.combo), false, `duplicate combo ${def.combo}`);
    ids.add(def.id);
    combos.add(def.combo);
    assert.ok(parseCombo(def.combo, 'win'));
  }
});

test('typing key router routes printable characters outside text fields', () => {
  const seen = [];
  const router = createTypingKeyRouter({ onChar: ch => { seen.push(ch); } });
  const body = { tagName: 'BODY' };
  const input = { tagName: 'INPUT', getAttribute: () => 'text' };

  assert.equal(router.handleKeydown(keyEvent({ key: '2', code: 'Digit2', target: body }), { target: body }), true);
  assert.equal(router.handleKeydown(keyEvent({ key: '+', code: 'Equal', shiftKey: true, target: body }), { target: body }), true);
  assert.equal(router.handleKeydown(keyEvent({ key: '3', code: 'Digit3', target: input }), { target: input }), false);
  assert.equal(router.handleKeydown(keyEvent({ key: 'k', code: 'KeyK', ctrlKey: true, target: body }), { target: body }), false);
  assert.equal(router.handleKeydown(keyEvent({ key: 'Enter', code: 'Enter', target: body }), { target: body }), false);
  assert.equal(router.handleKeydown(keyEvent({ key: 'Backspace', code: 'Backspace', target: body }), { target: body }), false);
  assert.equal(router.handleKeydown(keyEvent({ key: 'Process', code: '', isComposing: true, target: body }), { target: body }), false);
  assert.deepEqual(seen, ['2', '+']);

  const ev = keyEvent({ key: '7', code: 'Digit7', target: body });
  assert.equal(router.handleKeydown(ev, { target: body }), true);
  assert.equal(ev.preventDefaultCalls, 1);
});

test('typing key router honours when, allowInInput, return false and attach/detach', () => {
  const input = { tagName: 'INPUT', getAttribute: () => 'text' };
  let active = false;
  const seen = [];
  const router = createTypingKeyRouter({
    onChar: ch => { seen.push(ch); return ch === 'x' ? false : undefined; },
    when: () => active,
    allowInInput: true,
  });
  assert.equal(router.handleKeydown(keyEvent({ key: '1', code: 'Digit1', target: input }), { target: input }), false);
  active = true;
  assert.equal(router.handleKeydown(keyEvent({ key: '1', code: 'Digit1', target: input }), { target: input }), true);
  const ev = keyEvent({ key: 'x', code: 'KeyX', target: input });
  assert.equal(router.handleKeydown(ev, { target: input }), false);
  assert.equal(ev.preventDefaultCalls, 0);
  assert.deepEqual(seen, ['1', 'x']);

  const target = fakeTarget();
  const detach = router.attach(target, { context: () => ({ target: input, inEditable: true }) });
  target.dispatch('keydown', keyEvent({ key: '5', code: 'Digit5', target: input }));
  assert.equal(seen.at(-1), '5');
  detach();
  target.dispatch('keydown', keyEvent({ key: '6', code: 'Digit6', target: input }));
  assert.equal(seen.at(-1), '5');

  const target2 = fakeTarget();
  router.attach(target2);
  router.destroy();
  assert.equal(target2.listenerCount(), 0);
  assert.throws(() => createTypingKeyRouter({}), TypeError);
});

test('activation controls keep Enter, Space and arrow keys for themselves', () => {
  const reg = new ShortcutRegistry({ platform: 'win' });
  const calls = [];
  reg.register('Enter', () => { calls.push('evaluate'); }, { id: 'calc.evaluate', label: 'Evaluate', allowInInput: true });
  reg.register('ArrowDown', () => { calls.push('next'); }, { id: 'calc.next', label: 'Next', allowInInput: true });
  reg.register('Escape', () => { calls.push('clear'); }, { id: 'calc.clear', label: 'Clear', allowInInput: true });
  reg.register('?', () => { calls.push('help'); }, { id: 'help', label: 'Help' });
  reg.register('F1', () => { calls.push('f1'); }, { id: 'help.f1', label: 'Help F1' });

  const button = { tagName: 'BUTTON', getAttribute: () => null };
  const option = { tagName: 'LI', getAttribute: name => (name === 'role' ? 'option' : null) };
  const checkbox = { tagName: 'INPUT', getAttribute: () => 'checkbox' };
  const textInput = { tagName: 'INPUT', getAttribute: () => 'text' };

  assert.equal(isActivationControl(button), true);
  assert.equal(isActivationControl(option), true);
  assert.equal(isActivationControl(checkbox), true);
  assert.equal(isActivationControl(textInput), false);
  assert.equal(isActivationControl({ tagName: 'DIV', getAttribute: () => null }), false);

  // Enter/Space/arrow keys do not trigger shortcuts while a button is focused.
  assert.equal(reg.handleKeydown(keyEvent({ key: 'Enter', code: 'Enter', target: button }), { target: button }), false);
  assert.equal(reg.handleKeydown(keyEvent({ key: 'ArrowDown', code: 'ArrowDown', target: button }), { target: button }), false);
  assert.equal(reg.handleKeydown(keyEvent({ key: ' ', code: 'Space', target: button }), { target: button }), false);
  assert.equal(reg.handleKeydown(keyEvent({ key: 'Enter', code: 'Enter', target: option }), { target: option }), false);
  assert.equal(reg.handleKeydown(keyEvent({ key: ' ', code: 'Space', target: checkbox }), { target: checkbox }), false);
  // Other keys still work on controls, and text inputs keep their allowInInput behaviour.
  assert.equal(reg.handleKeydown(keyEvent({ key: 'Escape', code: 'Escape', target: button }), { target: button }), true);
  assert.equal(reg.handleKeydown(keyEvent({ key: '?', code: 'Slash', shiftKey: true, target: button }), { target: button }), true);
  assert.equal(reg.handleKeydown(keyEvent({ key: 'F1', code: 'F1', target: button }), { target: button }), true);
  assert.equal(reg.handleKeydown(keyEvent({ key: 'Enter', code: 'Enter', target: textInput }), { target: textInput }), true);
  assert.equal(reg.handleKeydown(keyEvent({ key: 'ArrowDown', code: 'ArrowDown', target: textInput }), { target: textInput }), true);
  // With a modifier, activation keys remain available as shortcuts.
  assert.equal(reg.handleKeydown(keyEvent({ key: 'Enter', code: 'Enter', altKey: true, target: button }), { target: button }), false);
  assert.deepEqual(calls, ['clear', 'help', 'f1', 'evaluate', 'next']);
});
