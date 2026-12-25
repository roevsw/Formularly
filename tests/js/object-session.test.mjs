import test from 'node:test';
import assert from 'node:assert/strict';
import * as A from '../../app/js/core/ast.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import {
  EquationObjectSession,
  ObjectSettingsStore,
  DEFAULT_OBJECT_SETTINGS,
  OBJECT_SETTINGS_KEY,
  validateObjectSettings,
  objectStatusText,
  runObjectCommand,
  memoryStorage,
} from '../../app/js/ui/object-session.js';
import {
  buildEquationObject,
  embedEquationInSvg,
  EquationObjectError,
} from '../../app/js/core/equation-object.js';
import { renderMathSvg } from '../../app/js/core/render.js';

const FIXED_ID = 'eq_0123456789AB';
const FIXED_NOW = '2026-01-02T03:04:05Z';
const QUADRATIC = String.raw`x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}`;

function astOf(latex, style = 'display') {
  const doc = A.normalizeMath(A.clone(parseLatex(latex).doc));
  doc.style = style;
  return doc;
}

function createEditor(initialDoc = null) {
  const editor = {
    doc: initialDoc ? A.normalizeMath(A.clone(initialDoc)) : A.createMath([]),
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
  return editor;
}

function fixture(latex = QUADRATIC, opts = {}) {
  return buildEquationObject(astOf(latex), {
    id: FIXED_ID,
    now: FIXED_NOW,
    title: 'Quadratic formula',
    ...opts,
  });
}

test('settings store validates, persists and resets values', () => {
  const storage = memoryStorage();
  const store = new ObjectSettingsStore({ storage });
  assert.deepEqual(store.get(), DEFAULT_OBJECT_SETTINGS);
  assert.equal(store.get().openMode, process.platform === 'win32' ? 'window' : 'panel');
  const saved = store.save({ openMode: 'window', confirmConvertToWord: false, defaultFontSize: 14.25 });
  assert.equal(saved.openMode, 'window');
  assert.equal(saved.confirmConvertToWord, false);
  assert.equal(saved.defaultFontSize, 14.25);
  assert.deepEqual(store.warnings, []);

  const reloaded = new ObjectSettingsStore({ storage });
  assert.equal(reloaded.get().openMode, 'window');
  assert.equal(reloaded.get().confirmConvertToWord, false);

  const invalid = reloaded.save({ openMode: 'floating', defaultKind: 'sideways', defaultFontSize: 9000, showRevisions: 'yes', mystery: 1 });
  assert.equal(invalid.openMode, 'window');
  assert.equal(invalid.defaultKind, 'display');
  assert.equal(invalid.defaultFontSize, 14.25);
  assert.equal(invalid.showRevisions, false);
  assert.equal(reloaded.warnings.length, 5);
  assert.ok(reloaded.warnings.some(w => w.includes('openMode')));
  assert.ok(reloaded.warnings.some(w => w.includes('Unknown setting "mystery"')));

  const direct = validateObjectSettings({ openMode: 'panel', defaultFontSize: 3, defaultColor: '  ' });
  assert.equal(direct.settings.openMode, 'panel');
  assert.equal(direct.settings.defaultFontSize, 12);
  assert.equal(direct.settings.defaultColor, '#111827');
  assert.equal(direct.warnings.length, 2);

  storage.setItem(OBJECT_SETTINGS_KEY, '{broken');
  const broken = new ObjectSettingsStore({ storage });
  assert.deepEqual(broken.get(), DEFAULT_OBJECT_SETTINGS);
  assert.equal(broken.warnings.length, 1);

  assert.deepEqual(store.reset(), DEFAULT_OBJECT_SETTINGS);
  assert.equal(new ObjectSettingsStore({ storage }).get().openMode, process.platform === 'win32' ? 'window' : 'panel');
});

test('session loads a payload into the editor and tracks dirty state', () => {
  const editor = createEditor();
  const settings = new ObjectSettingsStore({ storage: memoryStorage() });
  const session = new EquationObjectSession(editor, { settings, now: () => FIXED_NOW });
  assert.equal(session.status().hasObject, false);
  assert.equal(session.status().hasContent, false);
  assert.equal(session.isDirty(), false);
  assert.equal(objectStatusText(session.status()), 'Empty editor');

  const object = fixture();
  const loaded = session.load(object);
  assert.equal(loaded.id, FIXED_ID);
  assert.equal(session.object.id, FIXED_ID);
  assert.deepEqual(editor.doc, object.ast);
  assert.equal(session.isDirty(), false);
  assert.equal(session.semanticDirty(), false);
  assert.equal(session.formatDirty(), false);
  assert.match(objectStatusText(session.status()), /eq_0123456789AB/);
  assert.match(objectStatusText(session.status()), /rev 1/);

  const editedAst = A.clone(editor.doc);
  editedAst.children[0].value = 'y';
  editor.setDoc(editedAst);
  assert.equal(session.semanticDirty(), true);
  assert.equal(session.isDirty(), true);
  assert.match(objectStatusText(session.status()), /edited/);

  const result = session.save({ now: '2026-02-03T04:05:06Z' });
  assert.equal(result.ok, true);
  assert.equal(result.action, 'updated');
  assert.equal(result.object.rev, 2);
  assert.equal(result.revisionBumped, true);
  assert.equal(result.object.updated, '2026-02-03T04:05:06Z');
  assert.equal(session.object.rev, 2);
  assert.equal(session.isDirty(), false);
  assert.match(result.message, /revision 2/);

  const again = session.save({ now: '2026-02-04T00:00:00Z' });
  assert.equal(again.ok, true);
  assert.equal(again.action, 'unchanged');
  assert.equal(again.object.rev, 2);
  assert.equal(again.revisionBumped, false);
  assert.equal(again.object.updated, '2026-02-03T04:05:06Z');
});

test('session handles format-only edits and reopen', () => {
  const editor = createEditor();
  const session = new EquationObjectSession(editor, { now: () => FIXED_NOW });
  session.load(fixture());
  session.setStyle({ color: '#ff0000', fontSize: 16 });
  assert.equal(session.semanticDirty(), false);
  assert.equal(session.formatDirty(), true);
  const result = session.save({ now: '2026-02-03T04:05:06Z' });
  assert.equal(result.ok, true);
  assert.equal(result.action, 'formatted');
  assert.equal(result.changed, false);
  assert.equal(result.formatChanged, true);
  assert.equal(result.object.rev, 1);
  assert.equal(result.object.style.color, '#ff0000');
  assert.equal(result.object.style.fontSize, 16);

  const modified = A.clone(editor.doc);
  modified.children.push(A.char('+'));
  editor.setDoc(modified);
  assert.equal(session.semanticDirty(), true);
  const reopened = session.reopen();
  assert.equal(reopened.ok, true);
  assert.equal(session.semanticDirty(), false);
  assert.deepEqual(editor.doc, session.object.ast);
});

test('session inserts new objects, duplicates and reports empty editor', () => {
  const editor = createEditor();
  const session = new EquationObjectSession(editor, { now: () => FIXED_NOW });
  const empty = session.save();
  assert.equal(empty.ok, false);
  assert.equal(empty.code, 'empty-equation');
  const emptyInsert = runObjectCommand(session, 'insert');
  assert.equal(emptyInsert.ok, false);
  assert.equal(emptyInsert.code, 'empty-equation');

  editor.setDoc(astOf(QUADRATIC));
  const inserted = session.insert({ id: FIXED_ID });
  assert.equal(inserted.ok, true);
  assert.equal(inserted.action, 'inserted');
  assert.equal(inserted.object.id, FIXED_ID);
  assert.equal(inserted.object.rev, 1);
  assert.equal(inserted.object.hashes.semantic, inserted.object.hashes.semantic);
  assert.deepEqual(inserted.object.style, { fontSize: 12, color: '#111827' });

  const dup = session.duplicate({ id: 'eq_FFFFFFFFFFFF', now: '2026-03-01T00:00:00Z' });
  assert.equal(dup.ok, true);
  assert.equal(dup.action, 'duplicated');
  assert.equal(dup.object.id, 'eq_FFFFFFFFFFFF');
  assert.equal(dup.object.rev, 1);
  assert.equal(dup.object.hashes.semantic, inserted.object.hashes.semantic);
  assert.equal(session.object.id, 'eq_FFFFFFFFFFFF');
  assert.equal(session.isDirty(), false);
});

test('session converts to Word equation only when confirmed', () => {
  const editor = createEditor(astOf(QUADRATIC));
  const settings = new ObjectSettingsStore({ storage: memoryStorage() });
  const session = new EquationObjectSession(editor, { settings });
  const blocked = session.convertToWordEquation();
  assert.equal(blocked.ok, false);
  assert.equal(blocked.code, 'confirm-required');
  assert.equal(blocked.needsConfirmation, true);

  const converted = session.convertToWordEquation({ confirmed: true });
  assert.equal(converted.ok, true);
  assert.equal(converted.display, true);
  assert.match(converted.omml, /<m:oMathPara/);
  assert.match(converted.omml, /<m:oMath/);
  assert.equal(converted.latex, toLatex(editor.doc));

  settings.save({ confirmConvertToWord: false });
  const inline = session.convertToWordEquation({ display: false });
  assert.equal(inline.ok, true);
  assert.equal(inline.display, false);
  assert.doesNotMatch(inline.omml, /oMathPara/);

  editor.setDoc(A.createMath([]));
  const empty = session.convertToWordEquation({ confirmed: true });
  assert.equal(empty.ok, false);
  assert.equal(empty.code, 'empty-equation');
});

test('session accepts pasted JSON and SVG payloads and rejects other text', () => {
  const editor = createEditor();
  const session = new EquationObjectSession(editor, { now: () => FIXED_NOW });
  const payload = fixture();
  const fromJson = session.applyPasted(JSON.stringify(payload));
  assert.equal(fromJson.ok, true);
  assert.equal(fromJson.object.id, FIXED_ID);
  assert.equal(session.semanticDirty(), false);

  const svg = renderMathSvg(payload.ast, { fontSize: 24 }).svg;
  const withPayload = embedEquationInSvg(svg, payload);
  const fromSvg = session.applyPasted(withPayload);
  assert.equal(fromSvg.ok, true);
  assert.equal(fromSvg.object.id, FIXED_ID);

  const none = session.applyPasted('x^2 + 1');
  assert.equal(none.ok, false);
  assert.equal(none.code, 'no-equation-payload');
  const bad = session.applyPasted('{"schema":"formularly.equation/1","id":"eq_0123456789AB","ast":"nope"}');
  assert.equal(bad.ok, false);
  assert.equal(bad.code, 'invalid-ast');
});

test('session emits lifecycle events and command dispatch works', () => {
  const editor = createEditor();
  const session = new EquationObjectSession(editor, { now: () => FIXED_NOW });
  const events = [];
  session.on('load', () => events.push('load'));
  session.on('save', payload => events.push(`save:${payload.action}`));
  session.on('change', status => events.push(`change:${status.semanticDirty}`));
  session.on('status', () => events.push('status'));

  session.load(fixture());
  assert.ok(events.includes('load'));
  editor.setDoc(astOf('y = x^2'));
  assert.ok(events.some(e => e === 'change:true'));
  const saved = runObjectCommand(session, 'save', { now: '2026-02-03T04:05:06Z' });
  assert.equal(saved.ok, true);
  assert.equal(saved.action, 'updated');
  assert.ok(events.includes('save:updated'));

  assert.equal(runObjectCommand(session, 'status').status.hasObject, true);
  assert.equal(runObjectCommand(session, 'preview').render.svg.startsWith('<svg'), true);
  assert.match(runObjectCommand(session, 'latex').latex, /y=x/);
  const unknown = runObjectCommand(session, 'explode');
  assert.equal(unknown.ok, false);
  assert.equal(unknown.code, 'unknown-command');
  assert.equal(runObjectCommand(null, 'save').code, 'no-session');

  const loaded = runObjectCommand(session, 'load', { payload: fixture('z = 1', { id: 'eq_ZZZZZZZZZZZZ' }) });
  assert.equal(loaded.ok, true);
  assert.equal(loaded.object.id, 'eq_ZZZZZZZZZZZZ');
  const kind = runObjectCommand(session, 'set-kind', { kind: 'inline' });
  assert.equal(kind.ok, true);
  assert.equal(kind.kind, 'inline');
  assert.equal(editor.doc.style, 'inline');
  const style = runObjectCommand(session, 'set-style', { style: { fontSize: 20 } });
  assert.equal(style.ok, true);
  assert.equal(style.style.fontSize, 20);
  const badKind = runObjectCommand(session, 'set-kind', { kind: 'floating' });
  assert.equal(badKind.ok, false);
  assert.equal(badKind.code, 'invalid-kind');
});

test('session status reflects unsaved editor content before loading', () => {
  const editor = createEditor(astOf('a + b'));
  const session = new EquationObjectSession(editor, { now: () => FIXED_NOW });
  const status = session.status();
  assert.equal(status.hasObject, false);
  assert.equal(status.hasContent, true);
  assert.equal(status.dirty, true);
  assert.equal(objectStatusText(status), 'New equation (not saved)');
  const snapshot = session.snapshot();
  assert.equal(snapshot.rev, 1);
  assert.equal(snapshot.id.startsWith('eq_'), true);
  assert.equal(snapshot.hashes.semantic, session.snapshot({ id: snapshot.id, now: snapshot.created }).hashes.semantic);
});

test('session works with the live WysiwygEditor controller', async () => {
  const { installDom } = await import('./dom-shim.mjs');
  const doc = installDom();
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => '' });
  const { WysiwygEditor } = await import('../../app/js/ui/editor.js');
  const mount = doc.createElement('div');
  doc.body.appendChild(mount);
  const editor = new WysiwygEditor(mount, { baseFontSize: 24 });
  const session = new EquationObjectSession(editor, { now: () => FIXED_NOW });
  const object = fixture();
  session.load(object);
  assert.equal(session.object.id, FIXED_ID);
  assert.equal(session.isDirty(), false);
  assert.deepEqual(editor.doc, object.ast);

  editor.setLatex('y = \\frac{1}{x}');
  assert.equal(session.semanticDirty(), true);
  const saved = session.save({ now: '2026-02-03T04:05:06Z' });
  assert.equal(saved.ok, true);
  assert.equal(saved.action, 'updated');
  assert.equal(saved.object.rev, 2);
  assert.equal(saved.object.kind, 'display');
  assert.equal(session.isDirty(), false);
});
