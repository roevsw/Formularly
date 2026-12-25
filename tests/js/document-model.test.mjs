import test from 'node:test';
import assert from 'node:assert/strict';

import {
  EQE_FORMAT,
  EQE_VERSION,
  UNTITLED_TITLE,
  basename,
  withoutExtension,
  suggestedEqeName,
  buildEqeDocument,
  parseEqeText,
  documentSnapshot,
  snapshotsEqual,
  DocumentStore,
} from '../../app/js/core/document-model.js';

const sampleAst = { type: 'math', children: [{ type: 'char', value: 'x' }] };

test('document payload round-trips through the .eqe JSON format', () => {
  const payload = buildEqeDocument({
    title: '  Quadratic formula  ',
    latex: 'x=1',
    ast: sampleAst,
    description: 'root',
    preferences: { name: 'Equa STIX 12' },
    savedAt: '2026-01-02T03:04:05.000Z',
  });
  assert.equal(payload.format, EQE_FORMAT);
  assert.equal(payload.version, EQE_VERSION);
  assert.equal(payload.title, 'Quadratic formula');
  assert.equal(payload.savedAt, '2026-01-02T03:04:05.000Z');

  const parsed = parseEqeText(JSON.stringify(payload));
  assert.deepEqual(parsed.ast, sampleAst);
  assert.equal(parsed.title, 'Quadratic formula');
  assert.equal(parsed.latex, 'x=1');
  assert.equal(parsed.description, 'root');
  assert.equal(parsed.preferences.name, 'Equa STIX 12');
});

test('parseEqeText accepts a bare math AST and rejects other text', () => {
  const parsed = parseEqeText(JSON.stringify({ type: 'math', children: [] }));
  assert.deepEqual(parsed.ast, { type: 'math', children: [] });
  assert.equal(parsed.title, '');
  assert.throws(() => parseEqeText('{not json'), /Not an equation file/);
  assert.throws(() => parseEqeText(JSON.stringify({ hello: 'world' })), /Not an equation file/);
  assert.throws(() => parseEqeText('x^2'), /Not an equation file/);
});

test('file-name helpers keep the base name and add the .eqe extension', () => {
  assert.equal(basename('/home/user/report.eqe'), 'report.eqe');
  assert.equal(basename('C:\\Users\\user\\report.eqe'), 'report.eqe');
  assert.equal(withoutExtension('report.eqe'), 'report');
  assert.equal(withoutExtension('no-extension'), 'no-extension');
  assert.equal(suggestedEqeName({ name: 'report.eqe' }), 'report.eqe');
  assert.equal(suggestedEqeName({ path: '/tmp/report.tex' }), 'report.eqe');
  assert.equal(suggestedEqeName({ title: 'Quadratic formula' }), 'Quadratic formula.eqe');
  assert.equal(suggestedEqeName({ title: '' }), 'Equation.eqe');
});

test('document snapshots detect every kind of change', () => {
  const base = documentSnapshot({ title: 'A', latex: 'x', ast: sampleAst, description: '', style: 'display' });
  assert.equal(snapshotsEqual(base, documentSnapshot({ title: 'A', latex: 'x', ast: sampleAst, description: '', style: 'display' })), true);
  assert.equal(snapshotsEqual(base, documentSnapshot({ title: 'B', latex: 'x', ast: sampleAst, description: '', style: 'display' })), false);
  assert.equal(snapshotsEqual(base, documentSnapshot({ title: 'A', latex: 'y', ast: sampleAst, description: '', style: 'display' })), false);
  assert.equal(snapshotsEqual(base, documentSnapshot({ title: 'A', latex: 'x', ast: { type: 'math', children: [] }, description: '', style: 'display' })), false);
  assert.equal(snapshotsEqual(base, documentSnapshot({ title: 'A', latex: 'x', ast: sampleAst, description: 'alt', style: 'display' })), false);
  assert.equal(snapshotsEqual(base, documentSnapshot({ title: 'A', latex: 'x', ast: sampleAst, description: '', style: 'inline' })), false);
  assert.equal(snapshotsEqual(base, null), false);
});

test('DocumentStore tracks open documents, the active one and unsaved changes', () => {
  const store = new DocumentStore();
  assert.equal(store.active, null);
  assert.equal(store.activeId, null);

  const first = store.add({ title: 'First', ast: sampleAst, latex: 'x' });
  assert.equal(store.size, 1);
  assert.equal(store.active, first);
  assert.equal(first.title, 'First');
  assert.equal(first.dirty, false);

  const second = store.add({ title: UNTITLED_TITLE });
  assert.equal(store.size, 2);
  assert.equal(store.activeId, second.id);
  assert.equal(second.dirty, false);

  store.markDirty(first.id);
  assert.deepEqual(store.dirtyDocuments().map(doc => doc.id), [first.id]);
  store.setActive(first.id);
  assert.equal(store.active.id, first.id);
  store.markClean(first.id, { name: 'first.eqe', path: '/tmp/first.eqe' });
  assert.equal(first.dirty, false);
  assert.equal(first.name, 'first.eqe');
  assert.equal(first.path, '/tmp/first.eqe');
  assert.equal(first.baseline.title, 'First');

  store.update(first.id, { title: 'Renamed' });
  assert.equal(store.get(first.id).title, 'Renamed');
  store.markDirty(first.id, true);
  const removal = store.remove(first.id);
  assert.equal(removal.removed.id, first.id);
  assert.equal(store.size, 1);
  assert.equal(store.activeId, second.id);

  store.remove(second.id);
  assert.equal(store.size, 0);
  assert.equal(store.active, null);
  assert.equal(store.dirtyDocuments().length, 0);
});

test('removing a middle document keeps its neighbour active', () => {
  const store = new DocumentStore();
  const a = store.add({ title: 'A' });
  const b = store.add({ title: 'B' });
  const c = store.add({ title: 'C' });
  store.setActive(b.id);
  store.remove(b.id);
  assert.equal(store.activeId, c.id);
  store.setActive(c.id);
  store.remove(c.id);
  assert.equal(store.activeId, a.id);
  assert.equal(store.remove('missing').removed, null);
});
