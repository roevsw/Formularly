import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  escapeHtml, renderKeypadHTML, renderKeyButton, renderModeBar, renderTabs, renderGrid,
  renderPanel, navigationTarget, nextTabId, keyTitle, keyClasses, createKeypad,
} from '../../app/js/core/calculator/keypad-component.js';
import { KEYPAD, getKey, pageCells } from '../../app/js/core/calculator/keypad.js';
import { createModeState, setMode, toggleMode, cycleMode, createModeStore } from '../../app/js/core/calculator/modes.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const CSS_PATH = path.resolve(HERE, '../../app/styles/keypad.css');
const MAIN_CSS_PATH = path.resolve(HERE, '../../app/styles/main.css');

test('HTML renderer emits the accessible keypad shell', () => {
  const html = renderKeypadHTML();
  assert.ok(html.startsWith('<div class="calc-keypad" role="region"'));
  assert.ok(html.includes('aria-label="Scientific calculator keypad"'));
  assert.ok(html.includes('data-active-page="main"'));
  assert.ok(html.includes('class="calc-modebar" role="group" aria-label="Calculator modes"'));
  assert.ok(html.includes('role="tablist" aria-label="Keypad pages"'));
  assert.ok(html.includes('role="tabpanel"'));
  assert.ok(html.includes('role="status" aria-live="polite" aria-atomic="true"'));
  assert.equal((html.match(/class="calc-mode-key"/g) || []).length, KEYPAD.modeBar.length);
  assert.equal((html.match(/role="tab"/g) || []).length, KEYPAD.pages.length);
  assert.ok(html.includes('id="fcalc-tab-main"'));
  assert.ok(html.includes('aria-controls="fcalc-panel-main"'));
  assert.ok(html.includes('id="fcalc-panel-main"'));
  assert.ok(html.includes('aria-labelledby="fcalc-tab-main"'));
  assert.ok(html.includes('aria-selected="true"'));
  assert.ok(html.includes('data-mode-key="angleUnit"'));
  assert.ok(html.includes('aria-label="Angle unit: degrees. Activate for radians."'));
  assert.ok(html.includes('title="Angle unit: degrees. Activate for radians. (Alt+A)"'));
  assert.ok(html.includes('style="--calc-cols:6"'));
  assert.ok(html.includes('data-key-id="digit-7"'));
  assert.ok(html.includes('data-row="4"'));
  assert.ok(html.includes('data-col="0"'));
  assert.ok(html.includes('aria-label="7"'));
  assert.ok(html.includes('style="grid-column: span 2"'));
  assert.ok(html.includes('>DEG<'));
  assert.ok(html.includes('>12 DIG<'));
  assert.ok(html.includes('>32-BIT<'));
});

test('rendered labels follow live mode state and pages', () => {
  let modes = createModeState();
  modes = setMode(modes, 'angleUnit', 'rad');
  modes = setMode(modes, 'resultMode', 'decimal');
  modes = setMode(modes, 'numberFormat', 'scientific');
  modes = setMode(modes, 'precision', 8);
  modes = toggleMode(modes, 'complexMode');
  modes = setMode(modes, 'complexFormat', 'polar');
  modes = setMode(modes, 'baseMode', 'hex');
  modes = setMode(modes, 'wordSize', 64);
  const html = renderKeypadHTML({ modes });
  for (const label of ['>RAD<', '>DECIMAL<', '>SCI<', '>8 DIG<', '>COMPLEX<', '>POLAR<', '>HEX<', '>64-BIT<']) {
    assert.ok(html.includes(label), `mode bar shows ${label}`);
  }
  assert.ok(html.includes('aria-label="Angle unit: radians. Activate for gradians."'));

  const calculus = renderKeypadHTML({ page: 'calculus' });
  assert.ok(calculus.includes('data-active-page="calculus"'));
  assert.ok(calculus.includes('style="--calc-cols:5"'));
  assert.ok(calculus.includes('data-key-id="calc-diff"'));
  assert.ok(calculus.includes('aria-selected="true" id="fcalc-tab-calculus"') || calculus.includes('id="fcalc-tab-calculus"'));
  assert.ok(!calculus.includes('data-key-id="digit-7"'));

  const bases = renderKeypadHTML({ page: 'bases', modes: createModeState() });
  assert.ok(/data-key-id="base-dec"[^>]*aria-pressed="true"/.test(bases));
  assert.ok(/data-key-id="base-hex"[^>]*aria-pressed="false"/.test(bases));
  const hexBases = renderKeypadHTML({ page: 'bases', modes: setMode(createModeState(), 'baseMode', 'hex') });
  assert.ok(/data-key-id="base-hex"[^>]*aria-pressed="true"/.test(hexBases));

  const bare = renderKeypadHTML({ showModeBar: false, showTabs: false, liveRegion: false, ariaLabel: 'Compact keys' });
  assert.ok(!bare.includes('calc-modebar'));
  assert.ok(!bare.includes('role="tablist"'));
  assert.ok(!bare.includes('aria-live'));
  assert.ok(bare.includes('aria-label="Compact keys"'));

  // Partial mode objects are normalised rather than breaking dynamic labels.
  assert.ok(renderKeypadHTML({ modes: { angleUnit: 'grad' } }).includes('>GRAD<'));
  assert.throws(() => renderKeypadHTML({ page: 'nope' }), /Unknown keypad page/);
});

test('key button rendering handles spans, focus and preset state', () => {
  const modes = setMode(createModeState(), 'baseMode', 'bin');
  const key = getKey('base-bin');
  const html = renderKeyButton(key, { modes, tabIndex: 0, row: 2, col: 3, span: 2 });
  assert.ok(html.includes('class="calc-key calc-key--mode calc-key--preset"'));
  assert.ok(html.includes('data-row="2"'));
  assert.ok(html.includes('data-col="3"'));
  assert.ok(html.includes('style="grid-column: span 2"'));
  assert.ok(html.includes('aria-pressed="true"'));
  assert.ok(html.includes('tabindex="0"'));
  const off = renderKeyButton(getKey('digit-1'), { modes, tabIndex: -1 });
  assert.ok(off.includes('tabindex="-1"'));
  assert.ok(off.includes('calc-key--digit'));

  const dynamic = renderKeyButton(getKey('mode-angle'), { modes: setMode(modes, 'angleUnit', 'grad'), tabIndex: 0 });
  assert.ok(dynamic.includes('calc-key--dynamic-mode'));
  assert.ok(dynamic.includes('>GRAD<'));
  assert.ok(keyTitle(getKey('fn-sin'), modes).includes('Sine (S)'));
  assert.ok(keyClasses(getKey('action-equals')).includes('calc-key--primary'));

  assert.ok(renderModeBar({ keypad: KEYPAD, modes }).includes('data-key-id="mode-angle"'));
  assert.ok(renderTabs({ keypad: KEYPAD, page: 'matrix' }).includes('data-page="matrix"'));
  assert.ok(renderGrid({ keypad: KEYPAD, page: 'main', modes }).includes('data-key-id="digit-0"'));
  assert.ok(renderPanel({ keypad: KEYPAD, page: 'main', modes }).includes('role="tabpanel"'));
});

test('HTML escaping protects custom keypad definitions', () => {
  assert.equal(escapeHtml('<b>"&\'</b>'), '&lt;b&gt;&quot;&amp;&#39;&lt;/b&gt;');
  const custom = {
    title: 'Keypad <demo>',
    modeBar: [],
    pages: [{
      id: 'p', title: 'Page <1>', columns: 2, rows: [['evil']],
    }],
    keys: {
      evil: {
        id: 'evil', kind: 'function', group: 'test', label: '<script>alert("&")</script>',
        ariaLabel: 'Quote " and <tag>', insert: 'x', latex: 'x', shortcuts: ['s'],
      },
    },
  };
  const html = renderKeypadHTML({ keypad: custom, page: 'p', showTabs: false });
  assert.ok(!html.includes('<script>'));
  assert.ok(html.includes('&lt;script&gt;alert(&quot;&amp;&quot;)&lt;/script&gt;'));
  assert.ok(html.includes('aria-label="Quote &quot; and &lt;tag&gt;"'));
  assert.ok(html.includes('aria-label="Keypad &lt;demo&gt;"'));
});

test('grid navigation follows rows, columns and spans', () => {
  assert.equal(navigationTarget('main', 'digit-7', 'ArrowRight'), 'digit-8');
  assert.equal(navigationTarget('main', 'digit-9', 'ArrowRight'), 'op-divide');
  assert.equal(navigationTarget('main', 'digit-7', 'ArrowLeft'), 'fn-npr');
  assert.equal(navigationTarget('main', 'digit-7', 'ArrowDown'), 'digit-4');
  assert.equal(navigationTarget('main', 'digit-7', 'ArrowUp'), 'op-lparen');
  assert.equal(navigationTarget('main', 'action-equals', 'ArrowLeft'), 'op-plus');
  assert.equal(navigationTarget('main', 'action-equals', 'ArrowRight'), 'mem-mc');
  assert.equal(navigationTarget('main', 'var-x', 'ArrowDown'), 'action-equals');
  assert.equal(navigationTarget('main', 'const-i', 'ArrowDown'), 'action-equals');
  assert.equal(navigationTarget('main', 'action-sign', 'ArrowUp'), 'digit-3');
  assert.equal(navigationTarget('main', 'action-sign', 'ArrowDown'), null);
  assert.equal(navigationTarget('main', 'action-sign', 'Home'), 'digit-0');
  assert.equal(navigationTarget('main', 'action-sign', 'End'), 'action-equals');
  assert.equal(navigationTarget('main', 'digit-0', 'Home'), 'digit-0');
  assert.equal(navigationTarget('calculus', 'calc-diff', 'ArrowDown'), 'calc-sum');
  assert.equal(navigationTarget('calculus', 'calc-sum', 'ArrowUp'), 'calc-diff');
  assert.equal(navigationTarget('calculus', 'calc-sum', 'ArrowDown'), 'op-rel-equals');
  assert.equal(navigationTarget('calculus', 'op-rel-equals', 'ArrowUp'), 'calc-sum');
  assert.equal(navigationTarget('calculus', 'op-rel-equals', 'ArrowDown'), null);
  assert.equal(navigationTarget('main', 'nope', 'ArrowRight'), null);
  assert.equal(navigationTarget('main', 'digit-7', 'Tab'), null);
  assert.equal(nextTabId(KEYPAD, 'main', 1), 'functions');
  assert.equal(nextTabId(KEYPAD, 'main', -1), 'constants');
  assert.equal(nextTabId(KEYPAD, 'functions', -1), 'main');
  assert.equal(nextTabId(KEYPAD, 'nope', 1), null);
  // Every page key has a valid in-page position.
  for (const page of KEYPAD.pages) {
    for (const cell of pageCells(page)) {
      assert.ok(navigationTarget(page, cell.keyId, 'Home'));
    }
  }
});

test('stylesheet uses only Formularly theme variables and covers rendered classes', () => {
  const css = fs.readFileSync(CSS_PATH, 'utf8');
  // The theme variables live in app/styles/main.css in the application tree.
  // When these tests run beside the module alone, fall back to the same list.
  const fallbackThemeVars = [
    'bg', 'bg-soft', 'surface', 'surface-2', 'surface-3', 'border', 'border-strong',
    'text', 'text-2', 'muted', 'faint', 'primary', 'primary-strong', 'primary-soft',
    'accent', 'teal', 'green', 'amber', 'red', 'pink', 'shadow-sm', 'shadow-md', 'shadow-lg',
    'radius-sm', 'radius', 'radius-lg', 'topbar-h', 'font-ui', 'font-mono',
    'eq-font-size', 'math-color', 'selection', 'focus-ring',
  ];
  let mainCss = '';
  try {
    mainCss = fs.readFileSync(MAIN_CSS_PATH, 'utf8');
  } catch {
    mainCss = '';
  }
  assert.ok(css.length > 2000);
  assert.equal((css.match(/{/g) || []).length, (css.match(/}/g) || []).length, 'balanced braces');
  assert.ok(css.includes(':focus-visible'));
  assert.ok(css.includes('@media (prefers-reduced-motion: reduce)'));
  assert.ok(css.includes('@media (forced-colors: active)'));
  assert.ok(css.includes('@media (max-width: 440px)'));
  assert.equal(/#[0-9a-f]{3,8}\b/i.test(css), false, 'no hard-coded hex colours');

  const themeVars = new Set(mainCss
    ? [...mainCss.matchAll(/--([a-z0-9-]+)\s*:/gi)].map(match => match[1])
    : fallbackThemeVars);
  const localVars = new Set([...css.matchAll(/--([a-z0-9-]+)\s*:/gi)].map(match => match[1]));
  const componentVars = new Set(['calc-cols']);
  for (const match of css.matchAll(/var\(--([a-z0-9-]+)/gi)) {
    const name = match[1];
    assert.ok(themeVars.has(name) || localVars.has(name) || componentVars.has(name), `undefined CSS variable --${name}`);
  }
  assert.ok(themeVars.has('surface') && themeVars.has('focus-ring') && themeVars.has('primary'));

  const classes = new Set();
  for (const page of KEYPAD.pages) {
    const html = renderKeypadHTML({
      page: page.id,
      modes: { angleUnit: 'rad', resultMode: 'decimal', precision: 10, numberFormat: 'scientific', complexMode: true, complexFormat: 'polar', baseMode: 'hex', wordSize: 16 },
    });
    for (const match of html.matchAll(/class="([^"]+)"/g)) {
      for (const token of match[1].split(/\s+/)) classes.add(token);
    }
  }
  classes.add('calc-keypad-host');
  for (const cls of classes) {
    assert.ok(css.includes(`.${cls}`), `stylesheet defines .${cls}`);
  }
});

function fakeElement() {
  const listeners = new Map();
  const element = {
    children: [],
    innerHTML: '',
    textContent: '',
    className: '',
    dataset: {},
    attributes: {},
    listeners,
    setAttribute(name, value) { element.attributes[name] = String(value); },
    getAttribute(name) { return element.attributes[name] ?? null; },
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
    dispatch(type, event) {
      for (const fn of [...(listeners.get(type) || [])]) fn(event);
    },
  };
  return element;
}

function fakeDocument() {
  const docListeners = new Map();
  return {
    activeElement: null,
    listeners: docListeners,
    createElement: () => fakeElement(),
    querySelector: () => null,
    addEventListener(type, fn) {
      if (!docListeners.has(type)) docListeners.set(type, []);
      docListeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const list = docListeners.get(type) || [];
      const index = list.indexOf(fn);
      if (index >= 0) list.splice(index, 1);
    },
  };
}

test('component controller drives mode store, callbacks and announcements', () => {
  const doc = fakeDocument();
  const container = fakeElement();
  const store = createModeStore(null, { persist: false });
  const events = [];
  const controller = createKeypad({
    container,
    document: doc,
    store,
    keyboard: false,
    onKey: (key, detail) => events.push({ type: 'key', id: key.id, detail }),
    onAction: (action, key) => events.push({ type: 'action', action, id: key.id }),
    onModeChange: (change, key) => events.push({ type: 'mode', change, id: key.id }),
  });
  const host = controller.host;
  const live = container.children[1];
  assert.ok(host.innerHTML.includes('class="calc-keypad"'));
  assert.ok(host.innerHTML.includes('>DEG<'));
  assert.equal(controller.page, 'main');

  // Mode keys update the store and re-render labels.
  controller.pressKey('mode-angle');
  assert.equal(store.getMode('angleUnit'), 'rad');
  assert.ok(host.innerHTML.includes('>RAD<'));
  assert.equal(live.textContent, 'Angle unit: Radians');
  assert.equal(events.filter(e => e.type === 'mode').length, 1);
  assert.equal(events.filter(e => e.type === 'mode')[0].change.previous, 'deg');
  assert.equal(events.find(e => e.type === 'key' && e.id === 'mode-angle').detail.source, 'pointer');

  controller.pressKey('base-hex');
  assert.equal(store.getMode('baseMode'), 'hex');
  assert.ok(host.innerHTML.includes('>HEX<'));
  assert.equal(events.filter(e => e.type === 'mode').length, 2);

  // Insert and action keys are reported to the host without touching modes.
  controller.pressKey('fn-sin');
  const sinEvent = events.find(e => e.type === 'key' && e.id === 'fn-sin');
  assert.equal(sinEvent.detail.resolved.type, 'insert');
  assert.equal(sinEvent.detail.resolved.text, 'sin(');
  assert.equal(events.filter(e => e.type === 'action').length, 0);
  controller.pressKey('action-equals');
  assert.equal(events.find(e => e.type === 'action').action, 'evaluate');

  // Page switching re-renders the panel.
  controller.setPage('calculus');
  assert.equal(controller.page, 'calculus');
  assert.ok(host.innerHTML.includes('data-key-id="calc-diff"'));
  assert.ok(host.innerHTML.includes('data-active-page="calculus"'));
  controller.setPage('calculus');

  // Click delegation maps buttons to keys.
  const buttonTarget = {
    closest(selector) {
      if (selector === '[data-key-id]') return { dataset: { keyId: 'digit-7' } };
      return null;
    },
  };
  container.dispatch('click', { target: buttonTarget });
  assert.ok(events.some(e => e.type === 'key' && e.id === 'digit-7'));

  controller.destroy();
  assert.equal(container.innerHTML, '');
  assert.equal((container.listeners.get('click') || []).length, 0);
  assert.equal((container.listeners.get('keydown') || []).length, 0);
  assert.equal((container.listeners.get('focusin') || []).length, 0);
});

test('component controller accepts physical keyboard shortcuts and respects hidden state', () => {
  const doc = fakeDocument();
  const container = fakeElement();
  const keyboardTarget = fakeElement();
  const seen = [];
  const controller = createKeypad({
    container,
    document: doc,
    keyboardTarget,
    persist: false,
    onKey: (key, detail) => seen.push({ id: key.id, source: detail.source, combo: detail.combo }),
  });
  const keydowns = keyboardTarget.listeners.get('keydown');
  assert.equal(keydowns.length, 1);
  let prevented = 0;
  keydowns[0]({ key: 's', target: { tagName: 'BODY' }, preventDefault() { prevented += 1; } });
  assert.deepEqual(seen[0], { id: 'fn-sin', source: 'keyboard', combo: 's' });
  assert.equal(prevented, 1);
  // Typing in an editable target is not hijacked.
  keydowns[0]({ key: 'c', target: { tagName: 'INPUT', type: 'text' }, preventDefault() { prevented += 1; } });
  assert.equal(seen.length, 1);
  // Hidden containers ignore shortcuts.
  container.getClientRects = () => [];
  keydowns[0]({ key: 'c', target: { tagName: 'BODY' }, preventDefault() {} });
  assert.equal(seen.length, 1);
  controller.destroy();
  assert.equal((keyboardTarget.listeners.get('keydown') || []).length, 0);
});
