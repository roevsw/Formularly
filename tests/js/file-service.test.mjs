import test from 'node:test';
import assert from 'node:assert/strict';

import {
  saveMechanism,
  saveTextFile,
  writeWithHandle,
  writeWithBridge,
  downloadText,
  openWithBridge,
} from '../../app/js/core/file-service.js';

function fakeDocument() {
  const links = [];
  const body = {
    children: links,
    appendChild(node) { links.push(node); return node; },
  };
  return {
    links,
    body,
    documentElement: {},
    createElement(tag) {
      return { tag, style: {}, attributes: {}, clicked: 0, removed: false, click() { this.clicked += 1; }, remove() { this.removed = true; } };
    },
  };
}

function fakeEnv(overrides = {}) {
  const document = fakeDocument();
  const created = [];
  const revoked = [];
  const env = {
    document,
    Blob: class FakeBlob { constructor(parts, opts) { this.parts = parts; this.type = opts?.type || ''; } },
    URL: {
      createObjectURL(blob) { created.push(blob); return `blob:${created.length}`; },
      revokeObjectURL(url) { revoked.push(url); },
    },
    setTimeout: () => 0,
    ...overrides,
  };
  env.window = env;
  return { env, document, created, revoked };
}

test('saveMechanism reports which dialog the window offers', () => {
  assert.equal(saveMechanism(fakeEnv().env), 'download');
  assert.equal(saveMechanism(fakeEnv({ showSaveFilePicker: async () => ({}) }).env), 'fs-access');
  assert.equal(saveMechanism(fakeEnv({ formularlyDesktop: { saveFileDialog: async () => null } }).env), 'native');
});

test('native save dialog that writes the file itself reports the chosen path', async () => {
  const calls = [];
  const { env } = fakeEnv({
    formularlyDesktop: {
      saveFileDialog: async options => {
        calls.push(options);
        return { path: '/work/report.eqe', name: 'report.eqe', written: true };
      },
      writeFile: async () => { throw new Error('writeFile must not be called for a written result'); },
    },
  });
  const result = await saveTextFile({ suggestedName: 'report.eqe', contents: '{"a":1}' }, env);
  assert.equal(result.ok, true);
  assert.equal(result.method, 'native');
  assert.equal(result.path, '/work/report.eqe');
  assert.equal(result.name, 'report.eqe');
  assert.equal(calls.length, 1);
  assert.equal(calls[0].contents, '{"a":1}');
  assert.equal(calls[0].suggestedName, 'report.eqe');
});

test('native save dialog returning only a path writes through writeFile', async () => {
  const writes = [];
  const { env } = fakeEnv({
    formularlyDesktop: {
      saveFileDialog: async () => ('/work/out.eqe'),
      writeFile: async (filePath, contents) => { writes.push([filePath, contents]); },
    },
  });
  const result = await saveTextFile({ suggestedName: 'out.eqe', contents: 'payload' }, env);
  assert.equal(result.ok, true);
  assert.equal(result.path, '/work/out.eqe');
  assert.equal(result.name, 'out.eqe');
  assert.deepEqual(writes, [['/work/out.eqe', 'payload']]);
});

test('native save dialog cancellation and failures are reported clearly', async () => {
  const canceled = await saveTextFile({}, fakeEnv({ formularlyDesktop: { saveFileDialog: async () => ({ canceled: true }) } }).env);
  assert.equal(canceled.ok, false);
  assert.equal(canceled.canceled, true);
  assert.equal(canceled.method, 'native');

  const failed = await saveTextFile({}, fakeEnv({ formularlyDesktop: { saveFileDialog: async () => { throw new Error('disk full'); } } }).env);
  assert.equal(failed.ok, false);
  assert.equal(failed.error, 'disk full');

  const refused = await saveTextFile({}, fakeEnv({ formularlyDesktop: { saveFileDialog: async () => ({ ok: false, error: 'no permission' }) } }).env);
  assert.equal(refused.ok, false);
  assert.equal(refused.error, 'no permission');

  const writeFailed = await saveTextFile({ contents: 'x' }, fakeEnv({
    formularlyDesktop: {
      saveFileDialog: async () => '/work/out.eqe',
      writeFile: async () => { throw new Error('read-only folder'); },
    },
  }).env);
  assert.equal(writeFailed.ok, false);
  assert.equal(writeFailed.error, 'read-only folder');
});

test('File System Access picker writes contents and reports cancel separately', async () => {
  const writes = [];
  let options = null;
  const env = fakeEnv({
    showSaveFilePicker: async opts => {
      options = opts;
      return { name: 'picked.eqe', createWritable: async () => ({ write: async c => writes.push(c), close: async () => writes.push('closed') }) };
    },
  }).env;
  const result = await saveTextFile({ suggestedName: 'suggested.eqe', contents: '{"x":2}', ext: 'eqe' }, env);
  assert.equal(result.ok, true);
  assert.equal(result.method, 'fs-access');
  assert.equal(result.name, 'picked.eqe');
  assert.ok(result.handle);
  assert.equal(options.suggestedName, 'suggested.eqe');
  assert.deepEqual(options.types[0].accept['application/json'], ['.eqe']);
  assert.deepEqual(writes, ['{"x":2}', 'closed']);

  const aborted = fakeEnv({
    showSaveFilePicker: async () => { const error = new Error('aborted'); error.name = 'AbortError'; throw error; },
  }).env;
  const canceled = await saveTextFile({}, aborted);
  assert.equal(canceled.canceled, true);
  assert.equal(canceled.ok, false);

  const denied = fakeEnv({
    showSaveFilePicker: async () => { const error = new Error('blocked'); error.name = 'SecurityError'; throw error; },
  }).env;
  const failed = await saveTextFile({}, denied);
  assert.equal(failed.ok, false);
  assert.equal(failed.error, 'blocked');

  const handle = { name: 'again.eqe', createWritable: async () => ({ write: async c => writes.push(c), close: async () => writes.push('closed') }) };
  const rewritten = await writeWithHandle(handle, 'second');
  assert.equal(rewritten.ok, true);
  assert.equal(writes.at(-2), 'second');
});

test('writeWithBridge returns null without writeFile and reports failures', async () => {
  assert.equal(await writeWithBridge({}, '/tmp/a.eqe', 'x'), null);
  const ok = await writeWithBridge({ writeFile: async () => {} }, '/tmp/a.eqe', 'x');
  assert.equal(ok.ok, true);
  assert.equal(ok.name, 'a.eqe');
  const failed = await writeWithBridge({ writeFile: async () => { throw new Error('nope'); } }, '/tmp/a.eqe', 'x');
  assert.equal(failed.ok, false);
  assert.equal(failed.error, 'nope');
});

test('without a dialog the file is downloaded and marked as a fallback', async () => {
  const { env, document, created } = fakeEnv();
  const result = await saveTextFile({ suggestedName: 'Equation.eqe', contents: 'body', mime: 'application/json' }, env);
  assert.equal(result.ok, true);
  assert.equal(result.method, 'download');
  assert.equal(result.fallback, true);
  assert.equal(result.name, 'Equation.eqe');
  assert.equal(created.length, 1);
  assert.equal(created[0].type, 'application/json');
  assert.equal(document.links.length, 1);
  assert.equal(document.links[0].clicked, 1);
  assert.equal(document.links[0].removed, true);
  assert.equal(document.links[0].download, 'Equation.eqe');
  assert.equal(downloadText('a.txt', 'hello', 'text/plain', env), 'a.txt');
});

test('openWithBridge handles missing bridge, cancel, contents, path reads and errors', async () => {
  assert.equal(await openWithBridge({}, fakeEnv().env), null);
  const canceled = await openWithBridge({}, fakeEnv({ formularlyDesktop: { openFileDialog: async () => ({ canceled: true }) } }).env);
  assert.equal(canceled.canceled, true);

  const withText = await openWithBridge({}, fakeEnv({ formularlyDesktop: { openFileDialog: async () => ({ name: 'a.eqe', path: '/x/a.eqe', text: '{"a":1}' }) } }).env);
  assert.equal(withText.ok, true);
  assert.equal(withText.name, 'a.eqe');
  assert.equal(withText.path, '/x/a.eqe');
  assert.equal(withText.text, '{"a":1}');

  const reads = [];
  const fromPath = await openWithBridge({}, fakeEnv({
    formularlyDesktop: {
      openFileDialog: async () => '/x/b.eqe',
      readFile: async filePath => { reads.push(filePath); return '{"b":2}'; },
    },
  }).env);
  assert.equal(fromPath.ok, true);
  assert.equal(fromPath.name, 'b.eqe');
  assert.equal(fromPath.text, '{"b":2}');
  assert.deepEqual(reads, ['/x/b.eqe']);

  const failed = await openWithBridge({}, fakeEnv({ formularlyDesktop: { openFileDialog: async () => { throw new Error('denied'); } } }).env);
  assert.equal(failed.ok, false);
  assert.equal(failed.error, 'denied');
});
