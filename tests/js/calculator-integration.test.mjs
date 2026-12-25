import test from 'node:test';
import assert from 'node:assert/strict';

import * as Calculator from '../../app/js/core/calculator/index.js';
import { detectPlatform, primaryModifierFor } from '../../app/js/core/calculator/keyboard.js';

function fakeElement() {
  const listeners = new Map();
  const element = {
    children: [], innerHTML: '', textContent: '', className: '', dataset: {}, attributes: {}, listeners,
    setAttribute(name, value) { element.attributes[name] = String(value); },
    appendChild(child) { element.children.push(child); return child; },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const list = listeners.get(type) || [];
      const index = list.indexOf(fn);
      if (index >= 0) list.splice(index, 1);
    },
    contains() { return true; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    getClientRects() { return [{ width: 100, height: 100 }]; },
    focus() {},
  };
  return element;
}

function fakeDocument() {
  return {
    activeElement: null,
    createElement: () => fakeElement(),
    querySelector: () => null,
    addEventListener() {},
    removeEventListener() {},
  };
}

function pressKeyEvent(target, init) {
  const handlers = target.listeners.get('keydown') || [];
  let prevented = false;
  const event = { target: { tagName: 'BODY' }, preventDefault() { prevented = true; }, ...init };
  for (const handler of [...handlers]) handler(event);
  return prevented;
}

test('public entry point exports the complete calculator keypad surface', () => {
  for (const name of [
    'createModeState', 'createModeStore', 'serializeModes', 'modeSummary', 'angleToRadians',
    'KEYPAD', 'getKey', 'resolveKey', 'searchKeys', 'pageCells',
    'buildKeyboardMap', 'eventToCombo', 'formatCombo', 'matchKeyboardEvent', 'createKeyboardController',
    'applyKey', 'applyKeys', 'insertAtSelection', 'toggleSign',
    'renderKeypadHTML', 'createKeypad', 'navigationTarget',
  ]) {
    assert.ok(Calculator[name] !== undefined, `index exports ${name}`);
  }
});

test('keypad, keyboard, entry and modes work together end to end', () => {
  const doc = fakeDocument();
  const container = fakeElement();
  const keyboardTarget = fakeElement();
  const store = Calculator.createModeStore(null, { persist: false });
  let entry = { value: '', selectionStart: 0, selectionEnd: 0 };
  const actions = [];
  const keyLog = [];

  const controller = Calculator.createKeypad({
    container,
    document: doc,
    keyboardTarget,
    store,
    onKey(key, detail) {
      const result = Calculator.applyKey(key, entry);
      entry = { value: result.value, selectionStart: result.selectionStart, selectionEnd: result.selectionEnd };
      keyLog.push({ id: key.id, type: result.type, action: result.action, source: detail.source });
    },
    onAction(action, key, detail) {
      actions.push({ action, keyId: key.id, source: detail.source });
    },
  });

  const type = (...keys) => {
    for (const key of keys) {
      const prevented = pressKeyEvent(keyboardTarget, typeof key === 'string' ? { key } : key);
      assert.equal(prevented, true, `shortcut ${JSON.stringify(key)} is captured`);
    }
  };

  // 2+3×4 through physical keys.
  type('2', '+', '3', '*', '4');
  assert.equal(entry.value, '2+3×4');
  type('Enter');
  assert.equal(actions.at(-1).action, 'evaluate');
  assert.equal(entry.value, '2+3×4');

  // 1÷3+1÷6.
  pressKeyEvent(keyboardTarget, { key: 'Escape' });
  assert.equal(entry.value, '');
  type('1', '/', '3', '+', '1', '/', '6');
  assert.equal(entry.value, '1÷3+1÷6');

  // nCr(10,3) uses the comma key.
  pressKeyEvent(keyboardTarget, { key: 'Escape' });
  type('n', '1', '0', ',', '3', ')');
  assert.equal(entry.value, 'nCr(10,3)');

  // Trigonometry, inverse trigonometry and factorial shortcuts.
  pressKeyEvent(keyboardTarget, { key: 'Escape' });
  type('s', '3', '0', ')');
  assert.equal(entry.value, 'sin(30)');
  pressKeyEvent(keyboardTarget, { key: 'Escape' });
  type({ key: 'S', shiftKey: true }, { key: '!', shiftKey: true });
  assert.equal(entry.value, 'asin(!');
  pressKeyEvent(keyboardTarget, { key: 'Escape' });
  type({ key: 'S', altKey: true }, '2');
  assert.equal(entry.value, 'sinh(2');

  // Equation entry with x, superscript and the relation equals key.
  pressKeyEvent(keyboardTarget, { key: 'Escape' });
  type('x', '^', '2', '-', '5', 'x', '+', '6', { key: '=', altKey: true }, '0');
  assert.equal(entry.value, 'x^2−5x+6=0');

  // Hexadecimal entry through base keys and hex digits.
  pressKeyEvent(keyboardTarget, { key: 'Escape' });
  controller.pressKey('base-0x');
  controller.pressKey('hex-f');
  controller.pressKey('hex-f');
  assert.equal(entry.value, '0xFF');

  // Mode shortcuts cycle the same store that drives labels.
  pressKeyEvent(keyboardTarget, { key: 'a', altKey: true });
  assert.equal(store.getMode('angleUnit'), 'rad');
  assert.ok(controller.host.innerHTML.includes('>RAD<'));
  pressKeyEvent(keyboardTarget, { key: 'p', altKey: true });
  assert.equal(store.getMode('precision'), 15);
  assert.ok(controller.host.innerHTML.includes('>15 DIG<'));
  pressKeyEvent(keyboardTarget, { key: 'h', altKey: true });
  assert.equal(store.getMode('complexFormat'), 'polar');
  assert.ok(controller.host.innerHTML.includes('>POLAR<'));

  // Memory actions reach the host untouched.
  // Mod+Alt+A: Mod is Cmd on macOS and Ctrl elsewhere, as the keypad detects it.
  const mod = primaryModifierFor(detectPlatform()) === 'Meta' ? { metaKey: true } : { ctrlKey: true };
  type({ key: 'a', altKey: true, ...mod });
  assert.equal(actions.at(-1).action, 'memoryAdd');
  assert.equal(actions.at(-1).source, 'keyboard');

  // Key deletion edits only the buffer.
  const beforeDelete = entry.value;
  pressKeyEvent(keyboardTarget, { key: 'Backspace' });
  assert.equal(entry.value, beforeDelete.slice(0, -1));

  // Serialization captures the current modes for persistence.
  const saved = Calculator.parseModes(Calculator.serializeModes(store.get()));
  assert.deepEqual(saved, store.get());
  controller.destroy();
});
