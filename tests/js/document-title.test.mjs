import test from 'node:test';
import assert from 'node:assert/strict';

import * as A from '../../app/js/core/ast.js';
import { documentTitleForFile, isNamedTitle } from '../../app/js/core/document-model.js';
import { installAppMenus } from '../../app/js/ui/app-menus.js';
import { installDom, ShimEvent } from './dom-shim.mjs';

function makeAst(value) {
  return A.createMath([...String(value)].map(ch => A.char(ch)));
}

function eqe(name, title, latex = 'x=1') {
  return {
    name,
    text: async () => JSON.stringify({
      format: 'equation-editor',
      version: 1,
      title,
      latex,
      ast: makeAst(latex.replace(/\s+/g, '')),
      description: '',
    }),
  };
}

function mountApp() {
  const doc = installDom();
  doc.title = '';
  doc.body.innerHTML = `
    <input id="doc-title" value="Untitled equation">
    <span id="save-state"></span>
    <textarea id="alt-text"></textarea>
    <div id="menubar"></div>
    <div class="palette-panel"></div>
    <div class="workspace"></div>
    <button id="style-display"></button>
    <button id="style-inline"></button>`;
  const items = new Map();
  const storage = {
    getItem: key => (items.has(key) ? items.get(key) : null),
    setItem: (key, value) => { items.set(key, String(value)); },
    removeItem: key => { items.delete(key); },
  };
  const win = {
    Event: ShimEvent,
    addEventListener() {},
    removeEventListener() {},
    localStorage: storage,
    setTimeout() { return 0; },
    clearTimeout() {},
    requestAnimationFrame(fn) { fn(); return 0; },
    navigator: {},
  };
  globalThis.window = win;
  const editor = {
    doc: makeAst('x'),
    history: [],
    future: [],
    onHistory: null,
    getLatex() { return 'x'; },
    setDoc(next) { this.doc = next; },
    clearSelection() {},
    render() {},
    focus() {},
    pushHistory() {},
  };
  const state = { editor, symbols: null, zoom: 1, draftSavedAt: 0 };
  const ctx = {
    state,
    window: win,
    document: doc,
    toast: () => {},
    esc: value => String(value),
  };
  const api = installAppMenus(ctx);
  return { api, doc, win, state, storage };
}

test('document titles for files use the stored name or the file name', () => {
  assert.equal(isNamedTitle('Opened sample'), true);
  assert.equal(isNamedTitle('Untitled equation'), false);
  assert.equal(isNamedTitle('  '), false);
  assert.equal(documentTitleForFile('three-lines.eqe', 'Untitled equation'), 'three-lines');
  assert.equal(documentTitleForFile('three-lines.eqe', ''), 'three-lines');
  assert.equal(documentTitleForFile('/home/user/math/three-lines.eqe', 'Untitled equation'), 'three-lines');
  assert.equal(documentTitleForFile('three-lines.eqe', 'Opened sample'), 'Opened sample');
  assert.equal(documentTitleForFile('', 'Untitled equation'), 'Untitled equation');
});

test('saving an untitled equation under a file name updates heading, title and draft', async () => {
  const { api, doc, win, storage } = mountApp();
  win.formularlyDesktop = {
    saveFileDialog: async () => ({
      path: '/home/user/math/three-lines.eqe',
      name: 'three-lines.eqe',
      written: true,
    }),
  };
  assert.equal(doc.querySelector('#doc-title').value, 'Untitled equation');

  const result = await api.saveDocumentAs();
  assert.equal(result.ok, true);
  const active = api.documentSummary();
  assert.equal(active.name, 'three-lines.eqe');
  assert.equal(active.title, 'three-lines');
  assert.equal(active.dirty, false);
  assert.equal(doc.querySelector('#doc-title').value, 'three-lines');
  assert.equal(doc.title, 'three-lines.eqe — Formularly');
  assert.equal(JSON.parse(storage.getItem('eqe.draft')).title, 'three-lines');
});

test('opening an equation with the blank default title shows the file name', async () => {
  const { api, doc } = mountApp();
  const opened = await api.openFileObject(eqe('three-lines.eqe', 'Untitled equation'));
  assert.equal(opened.ok, true);
  const active = api.documentSummary();
  assert.equal(active.name, 'three-lines.eqe');
  assert.equal(active.title, 'three-lines');
  assert.equal(active.dirty, false);
  assert.equal(doc.querySelector('#doc-title').value, 'three-lines');
  assert.equal(doc.title, 'three-lines.eqe — Formularly');
});

test('each opened file keeps its own name when switching between documents', async () => {
  const { api, doc } = mountApp();
  await api.openFileObject(eqe('opened.eqe', 'Opened sample'));
  const first = api.documentSummary();
  assert.equal(first.title, 'Opened sample');
  assert.equal(doc.querySelector('#doc-title').value, 'Opened sample');
  assert.equal(doc.title, 'opened.eqe — Formularly');

  await api.openFileObject(eqe('other-file.eqe', 'Untitled equation'));
  const second = api.documentSummary();
  assert.equal(second.title, 'other-file');
  assert.equal(doc.querySelector('#doc-title').value, 'other-file');
  assert.equal(doc.title, 'other-file.eqe — Formularly');

  const titles = api.store.list().map(entry => [entry.name, entry.title]);
  assert.deepEqual(titles.slice(-2), [['opened.eqe', 'Opened sample'], ['other-file.eqe', 'other-file']]);

  api.switchToDocument(first.id);
  assert.equal(doc.querySelector('#doc-title').value, 'Opened sample');
  assert.equal(doc.title, 'opened.eqe — Formularly');
});

test('Save As shows the new file name; Save keeps a named equation title', async () => {
  const { api, doc, win } = mountApp();
  win.formularlyDesktop = {
    openFileDialog: async () => ({
      name: 'opened.eqe',
      path: '/docs/opened.eqe',
      text: JSON.stringify({
        format: 'equation-editor',
        version: 1,
        title: 'Opened sample',
        latex: 'x=1',
        ast: makeAst('x=1'),
        description: '',
      }),
    }),
    saveFileDialog: async () => ({ canceled: true }),
    writeFile: async () => {},
  };
  await api.openDocument();
  assert.equal(doc.querySelector('#doc-title').value, 'Opened sample');

  const saved = await api.saveDocument();
  assert.equal(saved.ok, true);
  assert.equal(doc.querySelector('#doc-title').value, 'Opened sample');
  assert.equal(doc.title, 'opened.eqe — Formularly');

  win.formularlyDesktop.saveFileDialog = async () => ({
    path: '/home/user/math/renamed.eqe',
    name: 'renamed.eqe',
    written: true,
  });
  const renamed = await api.saveDocumentAs();
  assert.equal(renamed.ok, true);
  const active = api.documentSummary();
  assert.equal(active.name, 'renamed.eqe');
  assert.equal(active.title, 'renamed');
  assert.equal(doc.querySelector('#doc-title').value, 'renamed');
  assert.equal(doc.title, 'renamed.eqe — Formularly');
});
