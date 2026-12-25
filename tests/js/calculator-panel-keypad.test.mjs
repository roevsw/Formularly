/**
 * Calculator panel + scientific keypad wiring.
 *
 * Mounts the real calculator panel against the small DOM shim and drives the
 * 128-key scientific keypad through its rendered buttons, mode bar, tabs and
 * shortcuts, checking that panel state, entry editing, memory, history,
 * persistence and accessibility all stay in step.
 */
import test from 'node:test';
import assert from 'node:assert/strict';

import { installDom, ShimEvent } from './dom-shim.mjs';
import { mountCalculatorPanel, LEGACY_KEY_ALIASES, balanceParens } from '../../app/js/ui/calculator-panel.js';
import { wireCalculatorShortcut } from '../../app/js/ui/calculator-integration.js';
import * as K from '../../app/js/ui/calculator-keypad.js';

function memoryStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem(key) { return map.has(key) ? map.get(key) : null; },
    setItem(key, value) { map.set(key, String(value)); },
    removeItem(key) { map.delete(key); },
    dump() { return Object.fromEntries(map); },
  };
}

function mountPanel(options = {}) {
  const doc = installDom();
  const host = doc.createElement('div');
  doc.body.appendChild(host);
  const controller = mountCalculatorPanel(host, {
    document: doc,
    storage: options.storage ?? memoryStorage(),
    renderLatex: () => '<svg data-preview="1"></svg>',
    copyText: async () => true,
    ...options,
  });
  const scope = controller.root;
  const q = selector => scope.querySelector(selector);
  const qa = selector => scope.querySelectorAll(selector);
  const entry = q('[data-calc-entry]');
  const key = id => q(`.ckp-key[data-key="${id}"]`);
  const modeBar = id => q(`.ckp-mode-btn[data-mode-key="${id}"]`);
  const tab = id => q(`.ckp-tab[data-tab="${id}"]`);
  const click = node => { assert.ok(node, 'element exists'); node.click(); };
  const typeKey = (target, keyName, init = {}) => {
    const event = new ShimEvent('keydown', { key: keyName, bubbles: true, cancelable: true, ...init });
    target.dispatchEvent(event);
    return event;
  };
  return { doc, host, controller, scope, q, qa, entry, key, modeBar, tab, click, typeKey };
}

test('panel mounts the full 128-key scientific keypad instead of the compact groups', () => {
  const { controller, q, qa } = mountPanel();
  const catalogSize = K.KEY_DEFINITIONS.length;
  assert.equal(catalogSize, 128);
  assert.equal(qa('.ckp-key').length, catalogSize);
  assert.equal(qa('.calc-key-group').length, 0);
  assert.equal(qa('.calc-key').length, 0);
  const mount = q('[data-calc-keypad]');
  assert.ok(mount.classList.contains('ckp'));
  assert.equal(mount.getAttribute('role'), 'group');
  assert.equal(mount.getAttribute('aria-label'), 'Calculator keypad');
  assert.equal(qa('.ckp-mode-btn').length, K.MODE_BAR_ITEMS.length);
  assert.equal(qa('.ckp-tab').length, K.KEYPAD_TABS.length);
  assert.equal(qa('[role="tabpanel"]').length, K.KEYPAD_TABS.length);
  assert.ok(q('.ckp-announcer[role="status"]'));
  for (const key of K.KEY_DEFINITIONS) {
    const button = q(`.ckp-key[data-key="${key.id}"]`);
    assert.ok(button, `rendered key ${key.id}`);
    assert.equal(button.getAttribute('aria-label'), key.ariaLabel);
    assert.ok(button.getAttribute('title').includes(key.shortcut));
    assert.equal(button.getAttribute('aria-keyshortcuts'), key.shortcut);
  }
  assert.equal(controller.getState().base, 'dec');
  controller.destroy();
});

test('keypad inserts templates at the caret and evaluates through the panel engine', () => {
  const { controller, q, key, click, entry } = mountPanel();
  for (const id of ['digit2', 'add', 'digit3', 'multiply', 'digit4']) click(key(id));
  assert.equal(entry.value, '2+3×4');
  click(key('evaluate'));
  assert.equal(q('[data-calc-result-main]').textContent, '14');
  assert.equal(controller.getState().result.display, '14');
  assert.equal(controller.getHistory()[0].input, '2+3×4');

  // Fraction template: caret lands between the parentheses, not at the end.
  click(key('clear'));
  click(key('frac'));
  assert.equal(entry.value, '()/()');
  assert.equal(entry.selectionStart, 1);
  controller.insertText('1');
  assert.equal(entry.value, '(1)/()');
  controller.setExpression('1/3+1/6');
  controller.submit();
  assert.equal(q('[data-calc-result-main]').textContent, '1/2');

  // Function template from the Functions tab keeps the caret inside the call.
  click(key('clear'));
  click(q('.ckp-tab[data-tab="functions"]'));
  click(key('sin'));
  assert.equal(entry.value, 'sin()');
  assert.equal(entry.selectionStart, 4);
  controller.insertText('30');
  controller.submit();
  assert.equal(q('[data-calc-result-main]').textContent, '1/2');
  controller.destroy();
});

test('every catalog key is wired: inserts land verbatim and commands are handled', () => {
  const { controller, q } = mountPanel();
  const mount = q('[data-calc-keypad]');
  assert.ok(mount.classList.contains('ckp'));
  for (const definition of K.KEY_DEFINITIONS) {
    if (definition.action.type !== 'insert') continue;
    controller.clearEntry();
    const button = q(`.ckp-key[data-key="${definition.id}"]`);
    assert.ok(button, `button for ${definition.id}`);
    button.click();
    const expected = K.materializeInsert(definition, 'plain');
    assert.equal(controller.getExpression(), expected.text, `${definition.id} inserts ${expected.text}`);
  }
  // Every command identifier clicks through the rendered keypad.
  const insertsText = new Set(['negate', 'memory-recall']);
  for (const definition of K.KEY_DEFINITIONS) {
    if (definition.action.type !== 'command') continue;
    controller.clearEntry();
    const button = q(`.ckp-key[data-key="${definition.id}"]`);
    assert.ok(button, `button for ${definition.id}`);
    button.click();
    if (!insertsText.has(definition.id)) {
      assert.equal(controller.getState().expression, '', `${definition.id} leaves the entry clean`);
    }
  }
  controller.destroy();
});

test('mode bar, header controls and keypad tabs stay synchronised', () => {
  const { controller, q, modeBar, key, click } = mountPanel();
  assert.equal(modeBar('bar-angle').querySelector('[data-mode-value]').textContent, 'DEG');

  click(q('[data-calc-angle="rad"]'));
  assert.equal(controller.getState().angleMode, 'rad');
  assert.equal(modeBar('bar-angle').querySelector('[data-mode-value]').textContent, 'RAD');
  assert.equal(q('.ckp-key[data-key="mode-rad"]').getAttribute('aria-pressed'), 'true');

  click(modeBar('bar-angle'));
  assert.equal(controller.getState().angleMode, 'grad');
  assert.equal(q('[data-calc-angle="grad"]').getAttribute('aria-pressed'), 'true');

  click(modeBar('bar-exact'));
  assert.equal(controller.getState().exact, false);
  assert.equal(q('[data-calc-exact="false"]').getAttribute('aria-pressed'), 'true');
  assert.equal(modeBar('bar-exact').querySelector('[data-mode-value]').textContent, 'Decimal');

  click(modeBar('bar-format'));
  assert.equal(controller.getState().format, 'scientific');
  assert.equal(q('[data-calc-format]').value, 'scientific');

  click(modeBar('bar-precision'));
  assert.equal(controller.getState().precision, 15);
  assert.equal(q('[data-calc-precision]').value, '15');
  click(q('.ckp-tab[data-tab="modes"]'));
  click(key('mode-precision-dec'));
  assert.equal(controller.getState().precision, 14);
  assert.equal(modeBar('bar-precision').querySelector('[data-mode-value]').textContent, '14');

  click(key('mode-complex'));
  assert.equal(controller.getState().complex, false);
  assert.equal(q('[data-calc-complex]').getAttribute('aria-pressed'), 'false');

  // Tab selection follows the tabs and hides the inactive panels.
  click(q('.ckp-tab[data-tab="calculus"]'));
  assert.equal(controller.root.querySelector('.ckp-tab[data-tab="calculus"]').getAttribute('aria-selected'), 'true');
  assert.equal(q('[data-tab-panel="calculus"]').hasAttribute('hidden'), false);
  assert.equal(q('[data-tab-panel="basic"]').hasAttribute('hidden'), true);
  controller.destroy();
});

test('base modes format integer results and restore decimal display', () => {
  const { controller, q, key, click } = mountPanel();
  click(q('.ckp-tab[data-tab="modes"]'));
  click(key('mode-base-hex'));
  assert.equal(controller.getState().base, 'hex');
  controller.setExpression('255+1');
  controller.submit();
  assert.equal(q('[data-calc-result-main]').textContent, '0x100');
  assert.equal(controller.getState().result.display, '0x100');

  click(key('mode-base-bin'));
  controller.setExpression('10');
  controller.submit();
  assert.equal(q('[data-calc-result-main]').textContent, '0b1010');

  click(key('mode-base-oct'));
  controller.setExpression('-8');
  controller.submit();
  assert.equal(q('[data-calc-result-main]').textContent, '-0o10');

  click(key('mode-base-dec'));
  controller.setExpression('255+1');
  controller.submit();
  assert.equal(q('[data-calc-result-main]').textContent, '256');
  controller.destroy();
});

test('memory keys use the panel register and recall inserts the exact value', () => {
  const { controller, q, key, click, entry } = mountPanel();
  controller.setExpression('12.5');
  controller.submit();
  click(q('.ckp-tab[data-tab="memory"]'));
  click(key('memory-store'));
  assert.equal(controller.getState().memory, '25/2');
  assert.equal(q('[data-calc-memory]').textContent, '25/2');
  assert.equal(q('.ckp-mode-btn[data-mode-key="bar-memory"] [data-mode-value]').textContent, '12.5');

  click(key('memory-add'));
  assert.equal(controller.getState().memory, '25');
  click(key('memory-subtract'));
  assert.equal(controller.getState().memory, '25/2');

  controller.clearEntry();
  click(key('memory-recall'));
  assert.equal(entry.value, '25/2');
  controller.submit();
  assert.equal(q('[data-calc-result-main]').textContent, '25/2');

  click(key('memory-clear'));
  assert.equal(controller.getState().memory, '0');
  assert.equal(q('[data-calc-memory]').textContent, '0');
  controller.destroy();
});

test('shortcuts switch tabs, insert functions and respect the visible panel scope', () => {
  const { controller, doc, q, entry, typeKey } = mountPanel();
  const panel = doc.createElement('div');
  panel.className = 'panel-content';
  panel.appendChild(controller.root);
  doc.body.appendChild(panel);

  // Hidden workspace panels ignore keypad shortcuts.
  doc.activeElement = doc.body;
  doc.dispatchEvent(new ShimEvent('keydown', { key: '2', code: 'Digit2', altKey: true, cancelable: true }));
  assert.equal(q('.ckp-tab[aria-selected="true"]').dataset.tab, 'basic');

  panel.classList.add('active');
  doc.activeElement = doc.body;
  const tabEvent = new ShimEvent('keydown', { key: '2', code: 'Digit2', altKey: true, cancelable: true });
  doc.dispatchEvent(tabEvent);
  assert.equal(tabEvent.defaultPrevented, true);
  assert.equal(q('.ckp-tab[aria-selected="true"]').dataset.tab, 'functions');

  // Editing shortcuts with a modifier reach the keypad from the entry field.
  entry.focus();
  const insertEvent = typeKey(entry, 's', { code: 'KeyS', altKey: true });
  assert.equal(insertEvent.defaultPrevented, true);
  assert.equal(entry.value, 'sin()');
  assert.equal(entry.selectionStart, 4);
  controller.insertText('30');
  const enterEvent = typeKey(entry, 'Enter', { code: 'Enter' });
  assert.equal(enterEvent.defaultPrevented, true);
  assert.equal(q('[data-calc-result-main]').textContent, '1/2');

  // Plain typing is left to the entry field.
  controller.clearEntry();
  const plain = typeKey(entry, '7', { code: 'Digit7' });
  assert.equal(plain.defaultPrevented, false);
  controller.destroy();
});

test('history recall, legacy key aliases and controller helpers keep working', () => {
  const { controller, q, key, click, entry } = mountPanel();
  controller.evaluate('10+5');
  controller.evaluate('2*3');
  controller.clearEntry();
  controller.handleKey('mc');
  controller.handleKey('7');
  controller.handleKey('add');
  controller.handleKey('8');
  controller.handleKey('eq');
  assert.equal(entry.value, '7+8');
  assert.equal(q('[data-calc-result-main]').textContent, '15');

  click(q('.ckp-tab[data-tab="memory"]'));
  click(key('previous'));
  assert.equal(entry.value, '7+8');
  click(key('previous'));
  assert.equal(entry.value, '2*3');
  click(key('previous'));
  assert.equal(entry.value, '10+5');

  for (const [legacy, target] of Object.entries(LEGACY_KEY_ALIASES)) {
    assert.ok(K.getAnyKey(target), `${legacy} -> ${target}`);
  }
  controller.handleKey('does-not-exist');
  assert.equal(balanceParens('sin(30'), 'sin(30)');
  controller.destroy();
});

test('preferences, history and modes persist across remounts', () => {
  const storage = memoryStorage();
  const first = mountPanel({ storage });
  first.controller.setMode({ angleMode: 'rad', exact: false, precision: 9, format: 'engineering', base: 'hex', complex: false });
  first.controller.setExpression('255');
  first.controller.submit();
  first.controller.handleKey('memory-store');
  first.click(first.tab('functions'));
  assert.equal(first.controller.getState().keypadTab, 'functions');
  first.controller.destroy();

  const second = mountPanel({ storage });
  const state = second.controller.getState();
  assert.equal(state.angleMode, 'rad');
  assert.equal(state.exact, false);
  assert.equal(state.precision, 9);
  assert.equal(state.format, 'engineering');
  assert.equal(state.base, 'hex');
  assert.equal(state.complex, false);
  assert.equal(second.modeBar('bar-angle').querySelector('[data-mode-value]').textContent, 'RAD');
  assert.equal(second.modeBar('bar-precision').querySelector('[data-mode-value]').textContent, '9');
  assert.equal(second.modeBar('bar-base').querySelector('[data-mode-value]').textContent, 'HEX');
  assert.equal(second.controller.getHistory().length, 1);
  assert.equal(second.controller.getState().memory, '0xFF');
  assert.equal(state.keypadTab, 'functions');
  assert.equal(second.q('.ckp-tab[aria-selected="true"]').dataset.tab, 'functions');
  assert.equal(second.q('[data-tab-panel="functions"]').hasAttribute('hidden'), false);
  second.controller.destroy();
});

test('keypad controller can delegate state commands to a host', () => {
  const state = new K.KeypadState({ storage: null });
  const commands = [];
  const controller = new K.KeypadController({
    state,
    externalCommands: true,
    onCommand(name, payload) {
      commands.push([name, payload?.value ?? null]);
      return true;
    },
  });
  const result = controller.press('mode-rad');
  assert.equal(result.ok, true);
  assert.equal(result.handledBy, 'callback');
  assert.deepEqual(commands.at(-1), ['mode.angle.set', 'rad']);
  // The host owns the state, so the keypad snapshot is unchanged until synced.
  assert.equal(state.get('angle'), 'deg');
  controller.press('memory-store');
  assert.equal(commands.at(-1)[0], 'memory.store');
  state.set({ angle: 'rad', memory: 4 });
  assert.equal(state.get('angle'), 'rad');
  assert.equal(state.memoryRecall(), 4);
  controller.destroy();
});

test('destroy removes keypad listeners and markup', () => {
  const { controller, doc, q, entry } = mountPanel();
  const mount = q('[data-calc-keypad]');
  controller.setExpression('2+2');
  controller.destroy();
  assert.equal(mount.innerHTML, '');
  assert.equal(mount.classList.contains('ckp'), false);
  assert.equal(mount.hasAttribute('data-calculator-keypad'), false);
  // Document shortcut listener is gone: Alt+2 no longer changes anything.
  doc.activeElement = doc.body;
  const event = new ShimEvent('keydown', { key: '2', code: 'Digit2', altKey: true, cancelable: true });
  doc.dispatchEvent(event);
  assert.equal(event.defaultPrevented, false);
  assert.ok(entry);
});

test('the global open-calculator shortcut yields to a keypad shortcut that already handled the key', () => {
  const doc = installDom();
  let focused = 0;
  const panels = [];
  const controller = { focus() { focused += 1; } };
  assert.equal(wireCalculatorShortcut(doc, controller, name => panels.push(name)), true);
  const open = new ShimEvent('keydown', { key: 'C', code: 'KeyC', altKey: true, shiftKey: true, bubbles: true, cancelable: true });
  doc.dispatchEvent(open);
  assert.deepEqual(panels, ['calculator']);
  assert.equal(focused, 1);
  const handled = new ShimEvent('keydown', { key: 'C', code: 'KeyC', altKey: true, shiftKey: true, bubbles: true, cancelable: true });
  handled.preventDefault();
  doc.dispatchEvent(handled);
  assert.deepEqual(panels, ['calculator']);
  assert.equal(focused, 1);
});

test('partial fractions evaluate from the entry under the names users try', () => {
  const { controller, q, key, click } = mountPanel();
  const expected = '1/2*(x - 1)^(-1) - 1/2*(x + 1)^(-1)';
  for (const input of [
    'partfrac(1/(x^2-1), x)',
    'partfrac(1/(x^2-1))',
    'partial_fraction(1/(x^2-1), x)',
    'partial_fractions(1/(x^2-1), x)',
    'partialFractions(1/(x^2-1))',
    'apart(1/(x^2-1), x)',
  ]) {
    const result = controller.evaluate(input);
    assert.equal(result.ok, true, `${input}: ${JSON.stringify(result.error)}`);
    assert.equal(result.exact, expected, input);
    assert.equal(result.type, 'symbolic', input);
  }
  const improper = controller.evaluate('partfrac((3x+2)/(x^2-1), x)');
  assert.equal(improper.ok, true);
  assert.equal(improper.exact, '5/2*(x - 1)^(-1) + 1/2*(x + 1)^(-1)');
  const bad = controller.evaluate('partfrac(1/(x+y), x)');
  assert.equal(bad.ok, false);
  assert.match(bad.error.message, /single variable/);

  // The Calculus keypad key inserts the command with the caret in its expression slot.
  click(q('.ckp-tab[data-tab="calculus"]'));
  click(key('clear'));
  click(key('partfrac'));
  assert.equal(controller.getExpression(), 'partfrac(, x)');
  controller.insertText('1/(x^2-1)');
  assert.equal(controller.getExpression(), 'partfrac(1/(x^2-1), x)');
  const submitted = controller.submit();
  assert.equal(submitted.ok, true);
  assert.equal(submitted.exact, expected);
  controller.destroy();
});
