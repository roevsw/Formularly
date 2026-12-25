import test from 'node:test';
import assert from 'node:assert/strict';
import * as A from '../../app/js/core/ast.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { createDocument, ShimEvent } from './dom-shim.mjs';
import {
  EquationObjectSession,
  ObjectSettingsStore,
  memoryStorage,
} from '../../app/js/ui/object-session.js';
import { createObjectPanel, mountObjectPanel } from '../../app/js/ui/object-panel.js';
import { buildEquationObject } from '../../app/js/core/equation-object.js';

const FIXED_ID = 'eq_0123456789AB';
const FIXED_NOW = '2026-01-02T03:04:05Z';
const QUADRATIC = String.raw`x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}`;

function astOf(latex, style = 'display') {
  const doc = A.normalizeMath(A.clone(parseLatex(latex).doc));
  doc.style = style;
  return doc;
}

function createEditor() {
  return {
    doc: A.createMath([]),
    onChange: () => {},
    setDoc(doc) {
      this.doc = A.normalizeMath(A.clone(doc));
      this.render();
    },
    render() { this.onChange(this.doc, toLatex(this.doc), {}); },
    getLatex() { return toLatex(this.doc); },
    setDisplayStyle(inline) {
      if ((this.doc.style === 'inline') === inline) return;
      this.doc.style = inline ? 'inline' : 'display';
      this.render();
    },
  };
}

function setup(options = {}) {
  const doc = createDocument();
  const mount = doc.createElement('div');
  doc.body.appendChild(mount);
  const editor = createEditor();
  if (options.initialLatex) editor.setDoc(astOf(options.initialLatex));
  const storage = memoryStorage();
  const settings = new ObjectSettingsStore({ storage });
  const session = new EquationObjectSession(editor, { settings, now: () => FIXED_NOW });
  const confirmCalls = [];
  const panel = createObjectPanel({
    document: doc,
    mount,
    session,
    settings,
    confirm: async (message) => {
      confirmCalls.push(message);
      return options.confirmResult !== false;
    },
    onConvert: options.onConvert,
  });
  return { doc, mount, editor, storage, settings, session, panel, confirmCalls };
}

test('panel renders controls, status and disabled states', () => {
  const { mount, panel } = setup();
  assert.ok(panel.element.parentNode);
  assert.equal(panel.buttons.insert.disabled, true);
  assert.equal(panel.buttons.update.disabled, true);
  assert.equal(panel.buttons.reopen.disabled, true);
  assert.equal(panel.buttons.duplicate.disabled, true);
  assert.equal(panel.buttons.convert.disabled, true);
  const status = mount.querySelector('[data-role="status"]');
  assert.equal(status.textContent, 'Empty editor');
  assert.ok(mount.querySelector('select[data-setting="openMode"]'));
  assert.ok(mount.querySelector('input[data-setting="confirmConvertToWord"]'));
});

test('panel inserts, updates and reopens an equation object', () => {
  const { editor, session, panel, mount } = setup();
  editor.setDoc(astOf(QUADRATIC));
  const status = mount.querySelector('[data-role="status"]');
  assert.equal(status.textContent, 'New equation (not saved)');
  assert.equal(panel.buttons.insert.disabled, false);
  assert.equal(panel.buttons.update.disabled, false);
  assert.equal(panel.buttons.convert.disabled, false);
  assert.equal(panel.buttons.reopen.disabled, true);

  const inserted = panel.actions.insert();
  assert.equal(inserted.ok, true);
  assert.equal(inserted.action, 'inserted');
  assert.equal(session.object.id.startsWith('eq_'), true);
  assert.match(mount.querySelector('[data-role="message"]').textContent, /Inserted eq_/);
  assert.match(status.textContent, /rev 1/);
  assert.equal(panel.buttons.reopen.disabled, false);

  const editedAst = A.clone(editor.doc);
  editedAst.children[0].value = 'y';
  editor.setDoc(editedAst);
  assert.match(status.textContent, /edited/);
  panel.buttons.update.click();
  assert.equal(panel.lastResult.ok, true);
  assert.equal(panel.lastResult.action, 'updated');
  assert.equal(session.object.rev, 2);
  assert.match(mount.querySelector('[data-role="message"]').textContent, /revision 2/);
  assert.doesNotMatch(status.textContent, /edited/);

  editor.setDoc(astOf('z = 3'));
  assert.match(status.textContent, /edited/);
  panel.buttons.reopen.click();
  assert.equal(panel.lastResult.ok, true);
  assert.equal(panel.lastResult.action, 'reopen');
  assert.equal(session.isDirty(), false);
  assert.equal(editor.doc.children[0].value, 'y');
});

test('panel duplicates an object under a fresh id', () => {
  const { editor, session, panel } = setup();
  editor.setDoc(astOf(QUADRATIC));
  panel.actions.insert();
  const firstId = session.object.id;
  const created = [];
  const copy = panel.actions.duplicate();
  assert.equal(copy.ok, true);
  assert.equal(copy.action, 'duplicated');
  assert.notEqual(copy.object.id, firstId);
  assert.equal(copy.object.rev, 1);
  created.push(copy.object.id);
  assert.equal(created.length, 1);
  assert.equal(session.object.id, copy.object.id);
});

test('panel persists settings through its controls', () => {
  const { doc, panel, storage, settings } = setup();
  const modeSelect = panel.element.querySelector('select[data-setting="openMode"]');
  assert.equal(modeSelect.value, process.platform === 'win32' ? 'window' : 'panel');
  modeSelect.value = 'window';
  modeSelect.dispatchEvent(new ShimEvent('change', { bubbles: true }));
  assert.equal(settings.get().openMode, 'window');
  assert.equal(new ObjectSettingsStore({ storage }).get().openMode, 'window');
  assert.equal(panel.element.querySelector('[data-role="message"]').textContent, 'Open mode: separate window');

  const confirmBox = panel.element.querySelector('input[data-setting="confirmConvertToWord"]');
  assert.equal(confirmBox.checked, true);
  confirmBox.checked = false;
  confirmBox.dispatchEvent(new ShimEvent('change', { bubbles: true }));
  assert.equal(settings.get().confirmConvertToWord, false);
  assert.equal(new ObjectSettingsStore({ storage }).get().confirmConvertToWord, false);
  assert.match(panel.element.querySelector('[data-role="message"]').textContent, /confirmation off/);

  const remount = createObjectPanel({ document: doc, session: panel.session, settings });
  assert.equal(remount.element.querySelector('select[data-setting="openMode"]').value, 'window');
  assert.equal(remount.element.querySelector('input[data-setting="confirmConvertToWord"]').checked, false);
});

test('panel convert command asks for confirmation and returns OMML', async () => {
  const converted = [];
  const first = setup({ confirmResult: false, onConvert: result => converted.push(result) });
  first.editor.setDoc(astOf(QUADRATIC));
  const cancelled = await first.panel.actions.convert();
  assert.equal(cancelled.ok, false);
  assert.equal(cancelled.code, 'cancelled');
  assert.equal(first.confirmCalls.length, 1);
  assert.match(first.confirmCalls[0], /Convert this equation to a plain Word equation/);
  assert.equal(converted.length, 0);
  assert.equal(first.panel.element.querySelector('[data-role="message"]').textContent, 'Conversion cancelled');

  const second = setup({ confirmResult: true, onConvert: result => converted.push(result) });
  second.editor.setDoc(astOf(QUADRATIC));
  const result = await second.panel.actions.convert();
  assert.equal(result.ok, true);
  assert.equal(result.action, 'convert-to-word');
  assert.match(result.omml, /<m:oMathPara/);
  assert.equal(second.confirmCalls.length, 1);
  assert.equal(converted.length, 1);
  assert.equal(converted[0].omml, result.omml);
  assert.equal(second.panel.element.querySelector('[data-role="message"]').textContent, 'Converted to a Word equation');

  second.settings.save({ confirmConvertToWord: false });
  const direct = await second.panel.actions.convert();
  assert.equal(direct.ok, true);
  assert.equal(second.confirmCalls.length, 1);
  assert.equal(converted.length, 2);
});

test('panel reports empty conversions and unknown command results', async () => {
  const { panel, editor } = setup();
  const empty = await panel.actions.convert();
  assert.equal(empty.ok, false);
  assert.equal(empty.code, 'empty-equation');
  editor.setDoc(astOf(QUADRATIC));
  panel.session.setKind('inline');
  const result = await panel.actions.convert();
  assert.equal(result.ok, true);
  assert.equal(result.display, false);
  assert.doesNotMatch(result.omml, /oMathPara/);
});

test('panel destroy detaches listeners and removes its element', () => {
  const { mount, session, panel } = setup();
  const before = (session._listeners.get('status') || new Set()).size;
  assert.ok(before >= 1);
  panel.destroy();
  assert.equal(panel.element.parentNode, null);
  assert.equal((session._listeners.get('status') || new Set()).size, before - 1);
  session.refresh();
  assert.equal(panel.element.parentNode, null);
});

test('mountObjectPanel creates a session and element', () => {
  const doc = createDocument();
  const mount = doc.createElement('div');
  doc.body.appendChild(mount);
  const editor = createEditor();
  editor.setDoc(astOf('a^2 + b^2 = c^2'));
  const mounted = mountObjectPanel(mount, {
    document: doc,
    editor,
    storage: memoryStorage(),
    now: () => FIXED_NOW,
  });
  assert.equal(mounted.element.parentNode, mount);
  assert.equal(mounted.session.status().hasContent, true);
  const result = mounted.actions.insert();
  assert.equal(result.ok, true);
  assert.equal(result.object.kind, 'display');
  assert.equal(result.object.hashes.semantic, buildEquationObject(
    editor.doc, { id: result.object.id, now: FIXED_NOW }
  ).hashes.semantic);
});
