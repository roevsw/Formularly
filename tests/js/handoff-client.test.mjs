import test from 'node:test';
import assert from 'node:assert/strict';

import {
  REQUEST_ID_PATTERN,
  isRequestId,
  handoffIdFromSearch,
  formatForName,
  isOpenedFile,
  cleanHandoffAddress,
  randomClientId,
  originLabel,
  createHandoffClient,
} from '../../app/js/handoff-client.js';

const ID = '0123456789abcdef0123456789abcdef';

const tick = (ms = 10) => new Promise(resolve => setTimeout(resolve, ms));

function response(payload, { ok = true, status = 200 } = {}) {
  return { ok, status, json: async () => payload };
}

function makeFetch(overrides = {}) {
  const calls = [];
  const impl = async (url, options = {}) => {
    calls.push({ url, options });
    const key = Object.keys(overrides).find(prefix => url.startsWith(prefix));
    if (key) return overrides[key](url, options);
    if (url === '/api/handoff/ping') return response({ ok: true, handoff: 1 });
    if (url === '/api/handoff/activity') return response({ ok: true, known: true });
    if (url.includes('/document')) {
      return response({ ok: true, request_id: ID, name: 'quadratic.eqe', title: 'Quadratic', format: 'eqe',
        origin: 'word', text: '{"format":"equation-editor","ast":{"type":"math","children":[]}}' });
    }
    if (url.endsWith('/ack')) return response({ ok: true, removed: true });
    return response({ ok: false, error: 'not found' }, { ok: false, status: 404 });
  };
  impl.calls = calls;
  return impl;
}

class FakeEventSource {
  static instances = [];
  constructor(url) {
    this.url = url;
    this.readyState = 1;
    this.closed = false;
    this.onmessage = null;
    this.onerror = null;
    FakeEventSource.instances.push(this);
  }
  close() { this.closed = true; this.readyState = 2; }
  emit(data) { if (this.onmessage) this.onmessage({ data: typeof data === 'string' ? data : JSON.stringify(data) }); }
}

function makeWindow(search = '') {
  const listeners = {};
  const window = {
    location: { search, href: `http://127.0.0.1:8760/${search}` },
    history: { replaced: [], replaceState(state, title, url) { this.replaced.push(url); } },
    focusCalls: 0,
    focus() { window.focusCalls += 1; },
    addEventListener(type, handler) { (listeners[type] ||= []).push(handler); },
    dispatch(type) { for (const handler of listeners[type] || []) handler({}); },
  };
  return window;
}

test('request ids are exactly 32 lower-case hex characters', () => {
  assert.equal(REQUEST_ID_PATTERN.test(ID), true);
  assert.equal(isRequestId(ID), true);
  assert.equal(isRequestId(ID.toUpperCase()), false);
  assert.equal(isRequestId(ID.slice(0, 31)), false);
  assert.equal(isRequestId(`${ID}0`), false);
  assert.equal(isRequestId(null), false);
  assert.equal(isRequestId(42), false);
});

test('handoffIdFromSearch reads and validates the handoff parameter', () => {
  assert.equal(handoffIdFromSearch(`?handoff=${ID}`), ID);
  assert.equal(handoffIdFromSearch(`?room=abc&handoff=${ID}`), ID);
  assert.equal(handoffIdFromSearch('?handoff=bad'), null);
  assert.equal(handoffIdFromSearch('?room=abc'), null);
  assert.equal(handoffIdFromSearch(''), null);
  assert.equal(handoffIdFromSearch(undefined), null);
});

test('formatForName maps document extensions to loader formats', () => {
  assert.equal(formatForName('a.eqe'), 'eqe');
  assert.equal(formatForName('A.JSON'), 'eqe');
  assert.equal(formatForName('a.mml'), 'mathml');
  assert.equal(formatForName('a.xml'), 'mathml');
  assert.equal(formatForName('a.tex'), 'latex');
  assert.equal(formatForName('a.txt'), 'latex');
  assert.equal(formatForName(''), 'latex');
});

test('cleanHandoffAddress drops only the handoff parameter', () => {
  assert.equal(cleanHandoffAddress(`http://127.0.0.1:8760/?room=abc&handoff=${ID}#latex=x`), '/?room=abc#latex=x');
  assert.equal(cleanHandoffAddress(`http://127.0.0.1:8760/?handoff=${ID}`), '/');
  assert.equal(cleanHandoffAddress('not a url'), 'not a url');
});

test('randomClientId produces 32 hex characters', () => {
  const first = randomClientId();
  const second = randomClientId();
  assert.match(first, /^[0-9a-f]{32}$/);
  assert.match(second, /^[0-9a-f]{32}$/);
  assert.notEqual(first, second);
});

test('originLabel names the Office hosts', () => {
  assert.equal(originLabel('word'), 'Word');
  assert.equal(originLabel('powerpoint'), 'PowerPoint');
  assert.equal(originLabel('web'), 'Office for the web');
  assert.equal(originLabel('desktop'), 'the desktop app');
  assert.equal(originLabel(''), '');
  assert.equal(originLabel('other'), '');
});

test('start claims a document named in the address and cleans the URL', async () => {
  FakeEventSource.instances = [];
  const win = makeWindow(`?handoff=${ID}`);
  const fetchImpl = makeFetch();
  const loaded = [];
  const toasts = [];
  const client = createHandoffClient({
    win, fetch: fetchImpl, EventSource: FakeEventSource, clientId: 'c'.repeat(32),
    loadDocument: doc => loaded.push(doc), toast: (message, type) => toasts.push({ message, type }),
  });
  await client.start();
  await tick();

  assert.equal(loaded.length, 1);
  assert.equal(loaded[0].name, 'quadratic.eqe');
  assert.equal(win.focusCalls, 1);
  assert.deepEqual(win.history.replaced, ['/']);
  assert.equal(toasts.some(entry => entry.message.includes('Word') && entry.type === 'success'), true);
  const documentCall = fetchImpl.calls.find(call => call.url.includes('/document'));
  assert.equal(documentCall.url, `/api/handoff/requests/${ID}/document`);
  const ackCall = fetchImpl.calls.find(call => call.url.endsWith('/ack'));
  assert.equal(ackCall.options.method, 'POST');
  assert.equal(FakeEventSource.instances.length, 1);
  assert.equal(FakeEventSource.instances[0].url, `/api/handoff/events?client=${'c'.repeat(32)}`);
  client.stop();
});

test('an open event on the stream loads the document in the existing window', async () => {
  FakeEventSource.instances = [];
  const win = makeWindow('');
  const fetchImpl = makeFetch();
  const loaded = [];
  const client = createHandoffClient({
    win, fetch: fetchImpl, EventSource: FakeEventSource, clientId: 'd'.repeat(32),
    loadDocument: doc => loaded.push(doc), toast: () => {},
  });
  await client.start();
  await tick();
  assert.equal(FakeEventSource.instances.length, 1);
  FakeEventSource.instances[0].emit({ type: 'open', request: { id: ID, name: 'quadratic.eqe' } });
  await tick();
  assert.equal(loaded.length, 1);
  assert.equal(win.focusCalls, 1);
  assert.equal(fetchImpl.calls.some(call => call.url === `/api/handoff/requests/${ID}/document`), true);
  assert.equal(fetchImpl.calls.some(call => call.url.endsWith('/ack')), true);
  client.stop();
});

test('malformed stream messages are ignored without loading anything', async () => {
  FakeEventSource.instances = [];
  const win = makeWindow('');
  const fetchImpl = makeFetch();
  const loaded = [];
  const toasts = [];
  const client = createHandoffClient({
    win, fetch: fetchImpl, EventSource: FakeEventSource, clientId: 'e'.repeat(32),
    loadDocument: doc => loaded.push(doc), toast: (message, type) => toasts.push({ message, type }),
  });
  await client.start();
  await tick();
  const stream = FakeEventSource.instances[0];
  stream.emit('not json');
  stream.emit({ type: 'hello', client_id: 'e'.repeat(32) });
  stream.emit({ type: 'open', request: { id: 'bad' } });
  stream.emit({ type: 'open', request: null });
  await tick();
  assert.equal(loaded.length, 0);
  assert.equal(toasts.length, 0);
  client.stop();
});

test('a failed claim reports an error toast', async () => {
  FakeEventSource.instances = [];
  const win = makeWindow(`?handoff=${ID}`);
  const fetchImpl = makeFetch({
    '/api/handoff/requests/': () => response({ ok: false, error: 'The open request is unknown or has expired' },
      { ok: false, status: 404 }),
  });
  const toasts = [];
  const client = createHandoffClient({
    win, fetch: fetchImpl, EventSource: FakeEventSource, clientId: 'f'.repeat(32),
    loadDocument: () => { throw new Error('should not load'); },
    toast: (message, type) => toasts.push({ message, type }),
  });
  await client.start();
  await tick();
  assert.equal(toasts.length, 1);
  assert.equal(toasts[0].type, 'error');
  assert.match(toasts[0].message, /unknown or has expired/);
  assert.deepEqual(win.history.replaced, []);
  client.stop();
});

test('a server without the handoff API is not polled again', async () => {
  FakeEventSource.instances = [];
  const win = makeWindow('');
  const fetchImpl = makeFetch({
    '/api/handoff/ping': () => response({ ok: false }, { ok: false, status: 404 }),
  });
  const client = createHandoffClient({
    win, fetch: fetchImpl, EventSource: FakeEventSource, clientId: '1'.repeat(32),
    loadDocument: () => {}, toast: () => {},
  });
  await client.start();
  await tick(50);
  assert.equal(FakeEventSource.instances.length, 0);
  client.stop();
});

test('focus and visibility report activity for the connected client', async () => {
  FakeEventSource.instances = [];
  const win = makeWindow('');
  const fetchImpl = makeFetch();
  const client = createHandoffClient({
    win, fetch: fetchImpl, EventSource: FakeEventSource, clientId: '2'.repeat(32),
    loadDocument: () => {}, toast: () => {},
  });
  await client.start();
  await tick();
  const before = fetchImpl.calls.filter(call => call.url === '/api/handoff/activity').length;
  assert.ok(before >= 1);
  win.dispatch('focus');
  await tick();
  const activityCalls = fetchImpl.calls.filter(call => call.url === '/api/handoff/activity');
  assert.ok(activityCalls.length >= before + 1);
  const body = JSON.parse(activityCalls[activityCalls.length - 1].options.body);
  assert.equal(body.client_id, '2'.repeat(32));
  client.stop();
});

test('stop closes the stream and blocks reconnection', async () => {
  FakeEventSource.instances = [];
  const win = makeWindow('');
  const fetchImpl = makeFetch();
  const client = createHandoffClient({
    win, fetch: fetchImpl, EventSource: FakeEventSource, clientId: '3'.repeat(32),
    loadDocument: () => {}, toast: () => {},
  });
  await client.start();
  await tick();
  const stream = FakeEventSource.instances[0];
  client.stop();
  assert.equal(stream.closed, true);
  const callsBefore = fetchImpl.calls.length;
  await client.connect(0);
  await tick(30);
  assert.equal(fetchImpl.calls.length, callsBefore);
  assert.equal(FakeEventSource.instances.length, 1);
});

test('stream errors reconnect with exponential backoff and stop after the retry limit', async () => {
  FakeEventSource.instances = [];
  const win = makeWindow('');
  const statuses = [];
  let pings = 0;
  const fetchImpl = async url => {
    if (url === '/api/handoff/ping') {
      pings += 1;
      return response({ ok: true, handoff: 1 });
    }
    if (url === '/api/handoff/activity') return response({ ok: true, known: true });
    return response({ ok: false, error: 'not found' }, { ok: false, status: 404 });
  };
  const client = createHandoffClient({
    win,
    fetch: fetchImpl,
    EventSource: FakeEventSource,
    clientId: '4'.repeat(32),
    loadDocument: () => {},
    toast: () => {},
    retryBaseMs: 4,
    retryMaxMs: 8,
    maxRetries: 2,
    onStatus: status => statuses.push(status),
  });
  await client.start();
  await tick(10);
  assert.equal(FakeEventSource.instances.length, 1);
  assert.equal(statuses[0].state, 'connecting');
  for (let index = 0; index < 3; index += 1) {
    const stream = FakeEventSource.instances[FakeEventSource.instances.length - 1];
    assert.ok(stream && typeof stream.onerror === 'function');
    stream.onerror();
    await tick(40);
  }
  assert.equal(FakeEventSource.instances.length, 3);
  assert.equal(pings, 3);
  const retries = statuses.filter(status => status.state === 'retrying' && status.nextDelayMs !== undefined);
  assert.deepEqual(retries.map(status => status.nextDelayMs), [4, 8]);
  assert.equal(statuses[statuses.length - 1].state, 'offline');
  const callsAfterOffline = pings;
  await tick(40);
  assert.equal(FakeEventSource.instances.length, 3);
  assert.equal(pings, callsAfterOffline);

  // Regaining focus retries once after the bounded retry gave up.
  win.dispatch('focus');
  await tick(20);
  assert.equal(FakeEventSource.instances.length, 4);
  assert.equal(pings, callsAfterOffline + 1);
  client.stop();
});

test('a hello event marks the channel connected and resets the retry counter', async () => {
  FakeEventSource.instances = [];
  const win = makeWindow('');
  const statuses = [];
  const fetchImpl = makeFetch();
  const client = createHandoffClient({
    win,
    fetch: fetchImpl,
    EventSource: FakeEventSource,
    clientId: '5'.repeat(32),
    loadDocument: () => {},
    toast: () => {},
    retryBaseMs: 4,
    retryMaxMs: 8,
    maxRetries: 1,
    onStatus: status => statuses.push(status),
  });
  await client.start();
  await tick(10);
  FakeEventSource.instances[0].emit({ type: 'hello', client_id: '5'.repeat(32), pending: 2 });
  await tick(5);
  const connected = statuses.filter(status => status.state === 'connected');
  assert.equal(connected.length, 1);
  assert.equal(connected[0].pending, 2);
  FakeEventSource.instances[0].onerror();
  await tick(10);
  assert.equal(FakeEventSource.instances.length, 2);
  assert.equal(statuses[statuses.length - 1].state, 'retrying');
  assert.equal(statuses[statuses.length - 1].attempt, 1);
  FakeEventSource.instances[1].emit({ type: 'hello', client_id: '5'.repeat(32), pending: 0 });
  await tick(5);
  assert.equal(statuses[statuses.length - 1].state, 'connected');
  client.stop();
});

test('an equation file from Finder is told apart from Word links and data links', () => {
  const mac = { isNative: true, platform: 'macos' };
  const file = { path: '/Users/me/My Equation.eqe', origin: '' };
  assert.equal(isOpenedFile(file, mac), true);
  assert.equal(isOpenedFile({ path: '/Users/me/old.FQEQ' }, mac), true);
  assert.equal(isOpenedFile({ ...file, origin: 'word' }, mac), false);
  assert.equal(isOpenedFile({ path: '/Users/me/a.tex' }, mac), false);
  assert.equal(isOpenedFile({ path: `/x/runtime/incoming/${'a'.repeat(32)}-link.eqe` }, mac), false);
  assert.equal(isOpenedFile(file, { isNative: true, platform: 'windows' }), false);
  assert.equal(isOpenedFile(file, undefined), false);
});
