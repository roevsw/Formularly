import test from 'node:test';
import assert from 'node:assert/strict';

import {
  KeyboardError, normalizeKeyName, parseCombo, resolveModifiers, normalizeCombo,
  eventToCombo, formatCombo, formatShortcuts, collectBindings, buildKeyboardMap,
  resolveKeyEvent, isEditableTarget, matchKeyboardEvent, detectPlatform,
  primaryModifierFor, createKeyboardController,
} from '../../app/js/core/calculator/keyboard.js';
import { KEYPAD } from '../../app/js/core/calculator/keypad.js';

test('key names and combos normalize canonically', () => {
  assert.equal(normalizeKeyName('S'), 's');
  assert.equal(normalizeKeyName('Enter'), 'Enter');
  assert.equal(normalizeKeyName('esc'), 'Escape');
  assert.equal(normalizeKeyName('RETURN'), 'Enter');
  assert.equal(normalizeKeyName(' '), 'Space');
  assert.equal(normalizeKeyName('f9'), 'F9');
  assert.equal(normalizeKeyName('+'), '+');
  assert.throws(() => normalizeKeyName('NotAKey'), err => err instanceof KeyboardError && err.code === 'INVALID_COMBO');
  assert.throws(() => normalizeKeyName(''), err => err.code === 'INVALID_COMBO');

  assert.deepEqual(parseCombo('Mod+Shift+d'), { modifiers: ['Shift', 'Mod'], key: 'd' });
  assert.deepEqual(parseCombo('!'), { modifiers: [], key: '!' });
  assert.deepEqual(parseCombo('Ctrl++'), { modifiers: ['Ctrl'], key: '+' });
  assert.deepEqual(parseCombo('Shift+Alt+Enter'), { modifiers: ['Alt', 'Shift'], key: 'Enter' });
  assert.equal(normalizeCombo('Mod+Shift+d'), 'Ctrl+Shift+d');
  assert.equal(normalizeCombo('Mod+Shift+d', { primaryModifier: 'Meta' }), 'Shift+Meta+d');
  assert.equal(normalizeCombo('Mod+Alt+c'), 'Ctrl+Alt+c');
  assert.equal(normalizeCombo('shift++'), 'Shift++');
  assert.equal(normalizeCombo('+'), '+');
  assert.equal(resolveModifiers('cmd+k', { primaryModifier: 'Meta' }), 'Meta+k');
  assert.throws(() => parseCombo(''), err => err.code === 'INVALID_COMBO');
  assert.throws(() => parseCombo('Ctrl+'), err => err.code === 'INVALID_COMBO');
  assert.throws(() => normalizeCombo('Mod+a', { primaryModifier: 'Shift' }), err => err.code === 'INVALID_COMBO');
});

test('keyboard events become canonical combos across layouts and numpads', () => {
  assert.equal(eventToCombo({ key: '7' }), '7');
  assert.equal(eventToCombo({ key: 's' }), 's');
  assert.equal(eventToCombo({ key: 'S', shiftKey: true }), 'Shift+s');
  assert.equal(eventToCombo({ key: 'S' }), 's');
  assert.equal(eventToCombo({ key: '!', shiftKey: true }), '!');
  assert.equal(eventToCombo({ key: '%', shiftKey: true }), '%');
  assert.equal(eventToCombo({ key: '^', shiftKey: true }), '^');
  assert.equal(eventToCombo({ key: '(', shiftKey: true }), '(');
  assert.equal(eventToCombo({ key: 'Enter' }), 'Enter');
  assert.equal(eventToCombo({ key: 'Enter', shiftKey: true }), 'Shift+Enter');
  assert.equal(eventToCombo({ key: 'Backspace' }), 'Backspace');
  assert.equal(eventToCombo({ key: 'Escape' }), 'Escape');
  assert.equal(eventToCombo({ key: 'ArrowUp' }), 'ArrowUp');
  assert.equal(eventToCombo({ key: 'Dead' }), null);
  assert.equal(eventToCombo({ key: 'Unidentified' }), null);
  assert.equal(eventToCombo({}), null);
  assert.equal(eventToCombo(null), null);
  // Numpad positions are recognised even when Num Lock is off and key is 'Home'.
  assert.equal(eventToCombo({ key: 'Home', code: 'Numpad7' }), '7');
  assert.equal(eventToCombo({ key: '+', code: 'NumpadAdd' }), '+');
  assert.equal(eventToCombo({ key: 'Enter', code: 'NumpadEnter' }), 'Enter');
  assert.equal(eventToCombo({ key: '.', code: 'NumpadDecimal' }), '.');
  // Fall back to physical codes when key is absent.
  assert.equal(eventToCombo({ code: 'KeyS' }), 's');
  assert.equal(eventToCombo({ code: 'Digit5' }), '5');
  assert.equal(eventToCombo({ code: 'Numpad3' }), '3');
  // Modifier ordering and repeated flags.
  assert.equal(eventToCombo({ key: 'Z', ctrlKey: true, altKey: true, shiftKey: true, metaKey: true }), 'Ctrl+Alt+Shift+Meta+z');
  assert.equal(eventToCombo({ key: 'Delete', ctrlKey: true, shiftKey: true }), 'Ctrl+Shift+Delete');
  assert.equal(eventToCombo({ key: '!', ctrlKey: true, shiftKey: true }), 'Ctrl+!');
});

test('shortcut formatting matches platform conventions', () => {
  assert.equal(formatCombo('Mod+Shift+d'), 'Ctrl+Shift+D');
  assert.equal(formatCombo('Mod+Shift+d', { platform: 'linux' }), 'Ctrl+Shift+D');
  assert.equal(formatCombo('Mod+Shift+d', { platform: 'mac' }), '⇧⌘D');
  assert.equal(formatCombo('Mod+Backspace', { platform: 'mac' }), '⌘⌫');
  assert.equal(formatCombo('Alt+Shift+s', { platform: 'mac' }), '⌥⇧S');
  assert.equal(formatCombo('Ctrl+Alt+Delete'), 'Ctrl+Alt+Del');
  assert.equal(formatCombo('!'), '!');
  assert.equal(formatCombo('+'), '+');
  assert.equal(formatCombo('Ctrl++'), 'Ctrl++');
  assert.equal(formatCombo('Enter'), 'Enter');
  assert.equal(formatCombo('Enter', { platform: 'mac' }), '↩');
  assert.equal(formatShortcuts(['Enter', '=']), 'Enter / =');
  assert.equal(formatShortcuts([], { platform: 'mac' }), '');
});

test('duplicate bindings are rejected, including Mod aliases', () => {
  const duplicate = {
    keys: {
      one: { id: 'one', shortcuts: ['s'] },
      two: { id: 'two', shortcuts: ['s'] },
    },
  };
  assert.throws(() => collectBindings(duplicate), err =>
    err instanceof KeyboardError && err.code === 'DUPLICATE_SHORTCUT' && err.keyIds[0] === 'one' && err.keyIds[1] === 'two');
  const alias = {
    keys: {
      one: { id: 'one', shortcuts: ['Mod+k'] },
      two: { id: 'two', shortcuts: ['Ctrl+k'] },
    },
  };
  assert.throws(() => collectBindings(alias, { primaryModifier: 'Ctrl' }), err => err.code === 'DUPLICATE_SHORTCUT');
  assert.equal(collectBindings(alias, { primaryModifier: 'Meta' }).length, 2);
  assert.throws(() => collectBindings(null), TypeError);
  assert.equal(buildKeyboardMap(KEYPAD).size, collectBindings(KEYPAD).length);
});

test('physical shortcuts resolve to keypad keys', () => {
  const lookup = event => resolveKeyEvent(event, KEYPAD);
  assert.equal(lookup({ key: 's' }).id, 'fn-sin');
  assert.equal(lookup({ key: 'S', shiftKey: true }).id, 'fn-asin');
  assert.equal(lookup({ key: 's', altKey: true }).id, 'fn-sinh');
  assert.equal(lookup({ key: 'S', altKey: true, shiftKey: true }).id, 'fn-asinh');
  assert.equal(lookup({ key: '!', shiftKey: true }).id, 'fn-factorial');
  assert.equal(lookup({ key: '%', shiftKey: true }).id, 'fn-percent');
  assert.equal(lookup({ key: '^', shiftKey: true }).id, 'fn-power');
  assert.equal(lookup({ key: '(', shiftKey: true }).id, 'op-lparen');
  assert.equal(lookup({ key: ')', shiftKey: true }).id, 'op-rparen');
  assert.equal(lookup({ key: '*', shiftKey: true }).id, 'op-multiply');
  assert.equal(lookup({ key: '.', code: 'NumpadDecimal' }).id, 'decimal-point');
  assert.equal(lookup({ key: 'Home', code: 'Numpad7' }).id, 'digit-7');
  assert.equal(lookup({ key: 'Enter' }).id, 'action-equals');
  assert.equal(lookup({ key: '=' }).id, 'action-equals');
  assert.equal(lookup({ key: 'Backspace' }).id, 'action-delete');
  assert.equal(lookup({ key: 'Escape' }).id, 'action-clear');
  assert.equal(lookup({ key: 'Delete' }).id, 'action-clear');
  assert.equal(lookup({ key: 'F9' }).id, 'action-sign');
  assert.equal(lookup({ key: 'd', ctrlKey: true, shiftKey: true }).id, 'calc-diff');
  assert.equal(lookup({ key: 'd', metaKey: true, shiftKey: true }), null);
  const macMap = buildKeyboardMap(KEYPAD, { primaryModifier: 'Meta' });
  assert.equal(resolveKeyEvent({ key: 'd', metaKey: true, shiftKey: true }, macMap).id, 'calc-diff');
  assert.equal(lookup({ key: 'c', ctrlKey: true, altKey: true }).id, 'mem-mc');
  assert.equal(lookup({ key: 'p' }).id, 'const-pi');
  assert.equal(lookup({ key: 'P', shiftKey: true }).id, 'const-phi');
  assert.equal(lookup({ key: 'x' }).id, 'var-x');
  assert.equal(lookup({ key: 'a' }).id, 'var-ans');
  assert.equal(lookup({ key: 'q' }).id, 'fn-square');
  assert.equal(lookup({ key: 'Q', shiftKey: true }).id, 'fn-cube');
  assert.equal(lookup({ key: 'n' }).id, 'fn-ncr');
  assert.equal(lookup({ key: 'N', shiftKey: true }).id, 'fn-npr');
  assert.equal(lookup({ key: 'k' }), null);
  assert.equal(lookup({ key: 'Dead' }), null);
  assert.equal(lookup({ key: ',' }).id, 'op-comma');
  assert.equal(lookup({ key: ';' }).id, 'op-semicolon');
  assert.equal(lookup({ key: '=', altKey: true }).id, 'op-rel-equals');
  assert.equal(lookup({ key: 's', ctrlKey: true }), null);
});

test('editable targets keep typed text while still allowing command shortcuts', () => {
  const input = { tagName: 'INPUT', type: 'text' };
  const checkbox = { tagName: 'INPUT', type: 'checkbox' };
  const textarea = { tagName: 'TEXTAREA' };
  const select = { tagName: 'SELECT' };
  const editor = { tagName: 'DIV', isContentEditable: true };
  const button = { tagName: 'BUTTON' };
  const contenteditableAttr = { tagName: 'DIV', getAttribute: name => (name === 'contenteditable' ? 'true' : null) };
  const notEditableAttr = { tagName: 'DIV', getAttribute: name => (name === 'contenteditable' ? 'false' : null) };

  assert.equal(isEditableTarget(input), true);
  assert.equal(isEditableTarget(textarea), true);
  assert.equal(isEditableTarget(select), true);
  assert.equal(isEditableTarget(editor), true);
  assert.equal(isEditableTarget(contenteditableAttr), true);
  assert.equal(isEditableTarget(notEditableAttr), false);
  assert.equal(isEditableTarget(checkbox), false);
  assert.equal(isEditableTarget(button), false);
  assert.equal(isEditableTarget(null), false);

  assert.equal(matchKeyboardEvent({ key: 's', target: input }, KEYPAD), null);
  assert.equal(matchKeyboardEvent({ key: 's', target: editor }, KEYPAD), null);
  assert.equal(matchKeyboardEvent({ key: 'Enter', target: input }, KEYPAD), null);
  assert.equal(matchKeyboardEvent({ key: 'Backspace', target: textarea }, KEYPAD), null);
  const alt = matchKeyboardEvent({ key: 's', altKey: true, target: input }, KEYPAD);
  assert.equal(alt.key.id, 'fn-sinh');
  assert.equal(alt.preventDefault, true);
  const command = matchKeyboardEvent({ key: 'd', ctrlKey: true, shiftKey: true, target: editor }, KEYPAD);
  assert.equal(command.key.id, 'calc-diff');
  const macCommand = matchKeyboardEvent(
    { key: 'd', metaKey: true, shiftKey: true, target: editor },
    KEYPAD,
    { primaryModifier: 'Meta' },
  );
  assert.equal(macCommand.key.id, 'calc-diff');
  const symbolCommand = matchKeyboardEvent({ key: '=', altKey: true, target: input }, KEYPAD);
  assert.equal(symbolCommand.key.id, 'op-rel-equals');
  const allowed = matchKeyboardEvent({ key: 's', target: input }, KEYPAD, { allowInEditable: true });
  assert.equal(allowed.key.id, 'fn-sin');
  const free = matchKeyboardEvent({ key: 's', target: button }, KEYPAD);
  assert.equal(free.key.id, 'fn-sin');
  assert.equal(matchKeyboardEvent({ key: 'k', target: button }, KEYPAD), null);
  const customEditable = matchKeyboardEvent({ key: 's', target: button }, KEYPAD, { isEditable: () => true });
  assert.equal(customEditable, null);
  const overridden = matchKeyboardEvent({ key: 's', target: input }, KEYPAD, { editableTarget: button });
  assert.equal(overridden.key.id, 'fn-sin');
});

test('keyboard controller attaches, dispatches and detaches', () => {
  const handlers = new Map();
  const target = {
    addEventListener(type, fn) { handlers.set(type, fn); },
    removeEventListener(type, fn) { if (handlers.get(type) === fn) handlers.delete(type); },
    dispatch(event) { const fn = handlers.get('keydown'); if (fn) fn(event); },
  };
  const seen = [];
  const controller = createKeyboardController({
    keypad: KEYPAD,
    target,
    capture: true,
    onKey: (key, detail) => seen.push({ id: key.id, detail }),
  });
  let prevented = 0;
  const event = { key: 's', target: { tagName: 'BODY' }, preventDefault() { prevented += 1; } };
  target.dispatch(event);
  assert.equal(seen.length, 1);
  assert.equal(seen[0].id, 'fn-sin');
  assert.equal(seen[0].detail.source, 'keyboard');
  assert.equal(seen[0].detail.combo, 's');
  assert.equal(prevented, 1);

  const already = { key: 'c', defaultPrevented: true, target: { tagName: 'BODY' } };
  target.dispatch(already);
  assert.equal(seen.length, 1);

  const typed = { key: 'c', target: { tagName: 'INPUT', type: 'text' } };
  target.dispatch(typed);
  assert.equal(seen.length, 1);

  const memory = { key: 'c', ctrlKey: true, altKey: true, target: { tagName: 'INPUT', type: 'text' }, preventDefault() {} };
  target.dispatch(memory);
  assert.equal(seen.length, 2);
  assert.equal(seen[1].id, 'mem-mc');

  controller.detach();
  target.dispatch({ key: 's', target: { tagName: 'BODY' } });
  assert.equal(seen.length, 2);

  const manual = createKeyboardController({ keypad: KEYPAD, target, attach: false, onKey: () => {} });
  assert.equal(handlers.has('keydown'), false);
  manual.attach();
  assert.equal(handlers.has('keydown'), true);
  manual.detach();
  assert.throws(() => createKeyboardController({ keypad: KEYPAD, target: null }), TypeError);
  assert.throws(() => createKeyboardController({ target }), TypeError);
});

test('platform detection chooses Command on macOS and Control elsewhere', () => {
  assert.equal(detectPlatform({ platform: 'MacIntel', userAgent: 'Mozilla/5.0 (Macintosh)' }), 'mac');
  assert.equal(detectPlatform({ userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)' }), 'win');
  assert.equal(detectPlatform({ platform: 'Linux x86_64' }), 'linux');
  assert.equal(detectPlatform(null), 'linux');
  assert.equal(primaryModifierFor('mac'), 'Meta');
  assert.equal(primaryModifierFor('Mac'), 'Meta');
  assert.equal(primaryModifierFor('darwin'), 'Meta');
  assert.equal(primaryModifierFor('win'), 'Ctrl');
  assert.equal(primaryModifierFor('linux'), 'Ctrl');
  assert.equal(primaryModifierFor(undefined), 'Ctrl');
});
