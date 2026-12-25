/**
 * Cross-platform compatibility checks: web storage access, UTC timestamps,
 * native filesystem paths and bounded local port probing.
 *
 * The engine runs in pages, task panes, workers and Node test runs on Linux,
 * macOS and Windows. These checks keep the Node-facing helpers free of
 * platform assumptions and Node-version warnings.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import net from 'node:net';
import { createRequire } from 'node:module';
import { spawnSync } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import {
  browserStorage,
  browserLocalStorage,
  browserSessionStorage,
} from '../../app/js/core/web-storage.js';
import { createDirectoryLoader } from '../../app/js/core/tdl-node.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '../..');
const require = createRequire(import.meta.url);
const { portIsFree, pickPort, waitForHealth } = require('../../desktop/net-utils.js');

function fakeStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem(key) { return map.has(key) ? map.get(key) : null; },
    setItem(key, value) { map.set(key, String(value)); },
    removeItem(key) { map.delete(key); },
    clear() { map.clear(); },
    key(index) { return [...map.keys()][index] ?? null; },
    get length() { return map.size; },
  };
}

test('browserStorage reads window storage and ignores missing or blocked objects', () => {
  assert.equal(browserLocalStorage({}), null);
  assert.equal(browserLocalStorage({ window: {} }), null);
  assert.equal(browserLocalStorage({ window: { localStorage: { getItem() {} } } }), null);
  assert.equal(browserLocalStorage({ window: { localStorage: { getItem() {}, setItem() {} } } }) !== null, true);
  const local = fakeStorage({ a: '1' });
  const session = fakeStorage({ b: '2' });
  assert.equal(browserLocalStorage({ window: { localStorage: local } }), local);
  assert.equal(browserSessionStorage({ window: { sessionStorage: session } }), session);
  assert.equal(browserLocalStorage({ window: { sessionStorage: session } }), null);
  const blocked = { get window() { throw new Error('blocked'); } };
  assert.equal(browserLocalStorage(blocked), null);
  assert.equal(browserLocalStorage(null), null);
  assert.equal(browserStorage('localStorage', null), null);
});

test('calculator tape store uses window.localStorage when present and falls back otherwise', async () => {
  const { CalculatorTapeStore } = await import('../../app/js/core/calculator-format.js');
  const plain = new CalculatorTapeStore();
  assert.equal(plain.storageAvailable, false);
  const store = fakeStorage();
  const previous = Object.getOwnPropertyDescriptor(globalThis, 'window');
  globalThis.window = { localStorage: store };
  try {
    const tape = new CalculatorTapeStore();
    assert.equal(tape.storageAvailable, true);
    tape.addEntry({ input: '1+1', exact: '2', createdAt: 1000 });
    assert.match(store.getItem('eqe.calculator.history'), /1\+1/);
  } finally {
    if (previous) Object.defineProperty(globalThis, 'window', previous);
    else delete globalThis.window;
  }
});

test('calculator modules load without touching a Node web-storage global', () => {
  const modules = [
    'app/js/core/calculator-format.js',
    'app/js/core/presentation.js',
    'app/js/core/calculator/modes.js',
    'app/js/core/shortcut-map.js',
    'app/js/ui/object-session.js',
    'app/js/ui/calculator-keypad.js',
  ];
  const script = `
    const base = ${JSON.stringify(pathToFileURL(ROOT).href + '/')};
    for (const rel of ${JSON.stringify(modules)}) await import(base + rel);
    const format = await import(base + 'app/js/core/calculator-format.js');
    new format.CalculatorTapeStore();
    process.stdout.write('ok');
  `;
  const run = spawnSync(process.execPath, ['--input-type=module', '-e', script], { encoding: 'utf8' });
  assert.equal(run.status, 0, run.stderr);
  assert.equal(run.stdout, 'ok');
  assert.doesNotMatch(run.stderr, /ExperimentalWarning|localStorage is not available/);
});

test('timestamp helpers serialise UTC in every host time zone', () => {
  const equationUrl = pathToFileURL(path.join(ROOT, 'app/js/core/equation-object.js')).href;
  const clipboardUrl = pathToFileURL(path.join(ROOT, 'app/js/core/formularly-clipboard.js')).href;
  const script = `
    const equation = await import(${JSON.stringify(equationUrl)});
    const clipboard = await import(${JSON.stringify(clipboardUrl)});
    process.stdout.write(JSON.stringify({
      equation: equation.utcNow(),
      clipboard: clipboard.utcNow(),
      iso: new Date().toISOString(),
      offset: new Date().getTimezoneOffset(),
    }));
  `;
  const offsets = new Set();
  for (const TZ of ['UTC', 'America/Los_Angeles', 'Pacific/Kiritimati']) {
    const run = spawnSync(process.execPath, ['--input-type=module', '-e', script], {
      encoding: 'utf8',
      env: { ...process.env, TZ },
    });
    assert.equal(run.status, 0, run.stderr);
    const out = JSON.parse(run.stdout);
    assert.match(out.equation, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/);
    assert.match(out.clipboard, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/);
    const now = Date.parse(out.iso);
    assert.ok(Math.abs(now - Date.parse(out.equation)) <= 2000, `UTC timestamp in ${TZ}`);
    assert.ok(Math.abs(now - Date.parse(out.clipboard)) <= 2000, `UTC clipboard timestamp in ${TZ}`);
    offsets.add(out.offset);
  }
  if (process.platform !== 'win32') assert.ok(offsets.size >= 2, 'host zones include distinct UTC offsets');
});

test('TDL CLI writes output files under nested native paths', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'formularly path '));
  try {
    const fixture = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests/fixtures/tdl-cases.json'), 'utf8'));
    const tdlPath = path.join(dir, 'translator.tdl');
    fs.writeFileSync(tdlPath, fixture.translators['lesson-latex'].tdl, 'utf8');
    const outPath = path.join(dir, 'nested folder', 'deep', 'result.txt');
    const script = path.join(ROOT, 'scripts', 'tdl.mjs');
    const run = spawnSync(process.execPath, [
      script, '--tdl', tdlPath, '--from', 'latex', '--input', 'x + 1', '--output', outPath,
    ], { encoding: 'utf8' });
    assert.equal(run.status, 0, run.stderr);
    assert.equal(run.stdout, '');
    assert.equal(fs.readFileSync(outPath, 'utf8').trim(), '\\[x + 1\\]');
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('TDL directory loader resolves include paths written with either separator', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'formularly-tdl-paths-'));
  try {
    const sub = path.join(dir, 'translators', 'base pack');
    fs.mkdirSync(sub, { recursive: true });
    fs.writeFileSync(path.join(sub, 'base.tdl'), 'var/"Tag" = "B"; eqn = "<Tag>#";', 'utf8');
    const loader = createDirectoryLoader(dir);
    const fromFile = path.join(dir, 'main.tdl');
    const slash = loader('translators/base pack/base.tdl', { fromFile });
    const backslash = loader('translators\\base pack\\base.tdl', { fromFile });
    assert.match(slash.source, /var\/"Tag"/);
    assert.equal(backslash.source, slash.source);
    assert.equal(path.resolve(backslash.filename), path.resolve(slash.filename));
    assert.throws(() => loader('..\\outside.tdl', { fromFile }), error => error.code === 'include_outside_root');
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('portIsFree detects a listening port without hanging', async () => {
  const server = net.createServer();
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  const port = server.address().port;
  try {
    assert.equal(await portIsFree(port, '127.0.0.1', 500), false);
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
  assert.equal(await portIsFree(port, '127.0.0.1', 500), true);
  assert.equal(await portIsFree(0), false);
  assert.equal(await portIsFree(70000), false);
  assert.equal(await portIsFree(1234.5), false);
});

test('pickPort skips a busy port and returns a bindable one', async () => {
  const server = net.createServer();
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  const port = server.address().port;
  try {
    const picked = await pickPort(port, 5, '127.0.0.1', 300);
    assert.notEqual(picked, port);
    if (picked) assert.equal(await portIsFree(picked, '127.0.0.1', 300), true);
    assert.equal(await pickPort(70000, 2), 0);
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
});

test('waitForHealth bounds every probe and retries until the service answers', async () => {
  const started = Date.now();
  const stalled = await waitForHealth('http://127.0.0.1:9', {
    timeoutMs: 300,
    probeTimeoutMs: 80,
    intervalMs: 20,
    fetchImpl: () => new Promise(() => {}),
  });
  assert.equal(stalled, false);
  assert.ok(Date.now() - started < 1500, 'unresponsive probe is bounded');
  let calls = 0;
  const ok = await waitForHealth('http://127.0.0.1:9/', {
    timeoutMs: 1000,
    probeTimeoutMs: 100,
    intervalMs: 10,
    fetchImpl: async () => { calls += 1; return { ok: calls >= 2 }; },
  });
  assert.equal(ok, true);
  assert.equal(calls, 2);
  const direct = await waitForHealth('http://127.0.0.1:9', { timeoutMs: 500, fetchImpl: async () => ({ ok: true }) });
  assert.equal(direct, true);
  const missing = await waitForHealth('http://127.0.0.1:9', { timeoutMs: 100, fetchImpl: null });
  assert.equal(missing, false);
});
