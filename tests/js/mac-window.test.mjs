import test from 'node:test';
import assert from 'node:assert/strict';

import * as A from '../../app/js/core/ast.js';
import { ShortcutRegistry } from '../../app/js/core/keyboard.js';
import { installAppShortcuts, windowShortcutCombos } from '../../app/js/core/shortcut-map.js';
import { installAppMenus } from '../../app/js/ui/app-menus.js';
import { installDom, ShimEvent } from './dom-shim.mjs';

function mountApp({ desktop, ctx: extra = {} } = {}) {
  const doc = installDom();
  doc.body.innerHTML = `
    <input id="doc-title" value="Untitled equation"><span id="save-state"></span>
    <textarea id="alt-text"></textarea><div id="menubar"></div>
    <div class="palette-panel"></div><div class="workspace"></div>
    <button id="style-display"></button><button id="style-inline"></button>`;
  const win = {
    Event: ShimEvent,
    addEventListener() {},
    removeEventListener() {},
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    setTimeout() { return 0; },
    clearTimeout() {},
    requestAnimationFrame(fn) { fn(); return 0; },
    navigator: {},
    formularlyDesktop: desktop,
  };
  globalThis.window = win;
  const pasted = [];
  const editor = {
    doc: A.createMath([]),
    history: [],
    future: [],
    getLatex() { return ''; },
    setDoc(next) { this.doc = next; },
    clearSelection() {},
    render() {},
    focus() {},
    pushHistory() {},
    insertNodes(nodes) { pasted.push({ nodes }); },
    smartPaste(data) { pasted.push(data); return { format: 'text' }; },
  };
  const state = { editor, symbols: null, zoom: 1, draftSavedAt: 0 };
  const api = installAppMenus({ state, window: win, document: doc, toast: () => {}, esc: String, ...extra });
  return { api, state, pasted };
}

const macDesktop = calls => ({ isNative: true, platform: 'macos', closeWindow() { calls.push('closeWindow'); } });

test('closing the last document closes the window on macOS only', async () => {
  const calls = [];
  const mac = mountApp({ desktop: macDesktop(calls) });
  assert.equal(await mac.api.closeDocument(), true);
  assert.deepEqual(calls, ['closeWindow']);

  const others = mountApp({ desktop: { ...macDesktop(calls), platform: 'windows' } });
  assert.equal(await others.api.closeDocument(), true);
  assert.deepEqual(calls, ['closeWindow']);
  assert.equal(others.api.store.list().length, 1);
});

test('Paste in the macOS window takes the equation first and then the text from the service', async () => {
  const nodes = [A.char('x')];
  let equation = nodes;
  const { api, pasted } = mountApp({
    desktop: macDesktop([]),
    ctx: { readClipboardEquation: async () => equation, readClipboardText: async () => 'a+b' },
  });
  assert.equal(await api.paste(), 'formularly');
  assert.deepEqual(pasted.pop(), { nodes });
  equation = null;
  assert.equal(await api.paste(), 'text');
  assert.equal(pasted.pop().text, 'a+b');
});

test('Paste elsewhere does not ask the service for text', async () => {
  let asked = 0;
  const { api } = mountApp({ ctx: { readClipboardText: async () => { asked += 1; return 'a'; } } });
  assert.equal(await api.paste(), false);
  assert.equal(asked, 0);
});

test('menus write Mac keys as symbols and keep the Windows text', () => {
  const { api, state } = mountApp({ desktop: macDesktop([]) });
  const register = (platform, desktop) => {
    state.shortcutRegistry = new ShortcutRegistry({ platform });
    const noop = () => true;
    installAppShortcuts(state.shortcutRegistry, { closeDocument: noop, exitApplication: noop, redo: noop }, { combos: windowShortcutCombos(desktop) });
    return command => api.menuApi.resolveShortcut(command);
  };
  const mac = register('mac', macDesktop([]));
  assert.equal(mac({ command: 'app.close' }), '⌘W');
  assert.equal(mac({ command: 'app.exit' }), '⌘Q');
  assert.equal(mac({ command: 'editor.redo', preferredCombo: 'Mod+Shift+Z' }), '⇧⌘Z');
  assert.equal(mac({ shortcut: 'Ctrl+Shift+L' }), '⇧⌘L');
  const win = register('win', undefined);
  assert.equal(win({ command: 'app.close' }), 'Ctrl+F4');
  assert.equal(win({ command: 'editor.redo', preferredCombo: 'Mod+Y' }), 'Ctrl+Y');
  assert.equal(win({ shortcut: 'Ctrl+M, A' }), 'Ctrl+M, A');
});

test('the close button asks about unsaved changes before the window closes', async () => {
  const calls = [];
  const questions = [];
  let answer = '#unsaved-cancel';
  const ctx = {
    openModal(title, body, footer) {
      questions.push(title);
      document.getElementById('modal').innerHTML = footer;
      queueMicrotask(() => document.querySelector(answer).onclick());
    },
    closeModal() {},
  };
  const { api, state } = mountApp({ desktop: macDesktop(calls), ctx });
  document.body.insertAdjacentHTML?.('beforeend', '<div id="modal"></div>');
  if (!document.getElementById('modal')) {
    const modal = document.createElement('div');
    modal.id = 'modal';
    document.body.appendChild(modal);
  }
  state.editor.doc = A.createMath([A.char('x')]);
  state.editor.getLatex = () => 'x';

  assert.equal(await api.closeWindow(), false);
  assert.deepEqual([questions.length, calls], [1, []]);
  answer = '#unsaved-discard';
  const first = api.closeWindow();
  assert.equal(await api.closeWindow(), false, 'a second click while the question is open does nothing');
  assert.equal(await first, true);
  assert.deepEqual([questions.length, calls], [2, ['closeWindow']]);
});

test('the close button closes a window without unsaved changes at once', async () => {
  const calls = [];
  const { api } = mountApp({ desktop: macDesktop(calls) });
  assert.equal(await api.closeWindow(), true);
  assert.deepEqual(calls, ['closeWindow']);
});

test('a file opened from Finder becomes a document of its own', async () => {
  const { api, state } = mountApp({ desktop: macDesktop([]) });
  state.editor.doc = A.createMath([A.char('x')]);
  state.editor.getLatex = () => 'x';
  for (const name of ['second.eqe', 'older.fqeq']) {
    const text = JSON.stringify({ format: 'equation-editor', version: 1, title: 'Second', latex: 'y', ast: A.createMath([A.char('y')]) });
    const opened = await api.openFileObject({ name, path: `/tmp/${name}`, text: async () => text });
    assert.equal(opened.ok, true, opened.error);
    assert.equal(api.store.active.path, `/tmp/${name}`);
    assert.equal(api.store.active.dirty, false);
  }
  assert.equal(api.store.list().length, 3);
  assert.equal(api.store.dirtyDocuments().length, 1);
});
