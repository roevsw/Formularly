import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

import {
  DEFAULT_BACKGROUND_POLL_MS,
  DEFAULT_POLL_MS,
  effectivePollMs,
  createOleSessionClient,
} from '../../app/js/ui/ole-session.js';
import { createHandoffClient } from '../../app/js/handoff-client.js';

const ID = '0123456789abcdef0123456789abcdef';

const response = (payload, { ok = true, status = 200 } = {}) => ({
  ok, status, json: async () => payload,
});

test('OLE session polling slows down while the page is hidden and resumes at once', async () => {
  assert.equal(effectivePollMs('visible'), DEFAULT_POLL_MS);
  assert.equal(effectivePollMs('hidden'), DEFAULT_BACKGROUND_POLL_MS);
  assert.equal(effectivePollMs('hidden', 1500, 30000), 30000);
  assert.equal(effectivePollMs('visible', 1500, 30000), 1500);
  assert.equal(effectivePollMs('hidden', 90000, 30000), 90000);

  const listeners = {};
  const doc = {
    visibilityState: 'hidden',
    addEventListener(type, handler) { (listeners[type] ||= []).push(handler); },
    dispatch(type) { for (const handler of listeners[type] || []) handler({ type }); },
  };
  const win = { location: { search: '', href: 'http://127.0.0.1:8760/' }, addEventListener() {} };
  const fetchImpl = async () => response({ ok: true, sessions: [] });

  const originalSetTimeout = globalThis.setTimeout;
  const originalClearTimeout = globalThis.clearTimeout;
  const delays = [];
  let pending = null;
  globalThis.setTimeout = (fn, delay) => {
    delays.push(delay);
    pending = fn;
    return delays.length;
  };
  globalThis.clearTimeout = () => {};
  try {
    const client = createOleSessionClient({ win, doc, fetch: fetchImpl, pollMs: 2000, backgroundPollMs: 60000 });
    await client.start();
    assert.deepEqual(delays, [400]);
    await pending();
    assert.deepEqual(delays, [400, 60000]);
    doc.visibilityState = 'visible';
    doc.dispatch('visibilitychange');
    assert.equal(delays.at(-1), 0);
    client.stop();
  } finally {
    globalThis.setTimeout = originalSetTimeout;
    globalThis.clearTimeout = originalClearTimeout;
  }
});

test('handoff activity requests drain their response body', async () => {
  let cancelled = 0;
  let textReads = 0;
  const calls = [];
  const fetchImpl = async (url, options = {}) => {
    calls.push({ url, options });
    if (url === '/api/handoff/ping') return response({ ok: true, handoff: 1 });
    if (url === '/api/handoff/activity') {
      return {
        ok: true,
        status: 200,
        json: async () => ({ ok: true }),
        body: { cancel: async () => { cancelled += 1; } },
        text: async () => { textReads += 1; return '{}'; },
      };
    }
    return response({ ok: false, error: 'not found' }, { ok: false, status: 404 });
  };
  class FakeEventSource {
    constructor() { this.onmessage = null; this.onerror = null; }
    close() {}
  }
  const win = {
    location: { search: '', href: 'http://127.0.0.1:8760/' },
    history: { replaceState() {} },
    addEventListener() {},
  };
  const client = createHandoffClient({
    win, fetch: fetchImpl, EventSource: FakeEventSource,
    clientId: 'a'.repeat(32), loadDocument: () => {}, toast: () => {},
  });
  await client.start();
  await new Promise(resolve => setTimeout(resolve, 10));
  const activityCalls = calls.filter(call => call.url === '/api/handoff/activity');
  assert.ok(activityCalls.length >= 1);
  assert.ok(cancelled + textReads >= 1, 'activity response body is consumed');
  client.stop();
});

test('service worker install caches the shell in bounded batches', async () => {
  const source = fs.readFileSync(new URL('../../app/sw.js', import.meta.url), 'utf8');
  const handlers = {};
  const requests = [];
  let active = 0;
  let maxActive = 0;
  let skipped = false;
  const classes = {
    install: class InstallEvent { waitUntil(promise) { this.promise = promise; } },
  };
  const cache = {
    async add(request) {
      active += 1;
      maxActive = Math.max(maxActive, active);
      requests.push(request.url);
      await new Promise(resolve => setImmediate(resolve));
      active -= 1;
      return true;
    },
  };
  const context = {
    URL,
    Request: class Request {
      constructor(url, options) { this.url = url; this.options = options; }
    },
    caches: {
      open: async () => cache,
      keys: async () => [],
      match: async () => null,
      delete: async () => true,
    },
    self: {
      location: { origin: 'http://127.0.0.1:8760' },
      addEventListener(type, handler) { handlers[type] = handler; },
      skipWaiting: async () => { skipped = true; },
      clients: { claim: async () => {} },
    },
    fetch: async () => ({ ok: true, type: 'basic', clone: () => ({}) }),
    Response: { error: () => ({}) },
    console,
  };
  vm.runInNewContext(source, context);
  assert.equal(typeof handlers.install, 'function');
  const event = new classes.install();
  handlers.install(event);
  await event.promise;
  assert.equal(skipped, true);
  assert.ok(requests.length >= 150, `expected the full shell, cached ${requests.length}`);
  assert.ok(maxActive > 1, 'the batch still overlaps requests');
  assert.ok(maxActive <= 6, `at most six parallel cache fills, saw ${maxActive}`);
  assert.equal(new Set(requests).size, requests.length, 'every shell entry is cached once');
});

test('the task pane and application shell keep the startup DOM small', () => {
  const app = fs.readFileSync(new URL('../../app/js/app.js', import.meta.url), 'utf8');
  assert.match(app, /function ensurePanel\(panel\)/);
  assert.match(app, /if \(panel === 'periodic'\) initElementPickerPanel\(\);/);
  assert.match(app, /let templateTabsBound = false;/);
  assert.match(app, /if \(!templateTabsBound\)/);
});
