import test from 'node:test';
import assert from 'node:assert/strict';

import {
  REQUEST_ID_PATTERN,
  randomRequestId,
  handoffUrlFor,
  openInFormularly,
} from '../../office/shared/handoff-link.js';

function response(payload, { ok = true, status = 200 } = {}) {
  return { ok, status, json: async () => payload };
}

test('handoffUrlFor percent-encodes the path and parameters', () => {
  const url = handoffUrlFor('C:\\Users\\Me\\My Eq+1 #2 é.eqe', { mode: 'window', origin: 'word', title: 'A & B' });
  assert.ok(url.startsWith('formularly://edit?'));
  const query = new URLSearchParams(url.split('?')[1]);
  assert.equal(query.get('file'), 'C:\\Users\\Me\\My Eq+1 #2 é.eqe');
  assert.equal(query.get('mode'), 'window');
  assert.equal(query.get('origin'), 'word');
  assert.equal(query.get('title'), 'A & B');
  assert.equal(handoffUrlFor('/tmp/a.eqe').includes('mode=panel'), true);
  assert.equal(handoffUrlFor('/tmp/a.eqe', { mode: 'bogus' }).includes('mode=panel'), true);
  assert.throws(() => handoffUrlFor(''), /document path/);
});

test('randomRequestId returns 32 lower-case hex characters', () => {
  const value = randomRequestId();
  assert.match(value, REQUEST_ID_PATTERN);
  assert.notEqual(value, randomRequestId());
});

test('openInFormularly negotiates a session and sends a valid open request', async () => {
  const calls = [];
  const fetchImpl = async (url, options = {}) => {
    calls.push({ url, options });
    if (url === '/api/handoff/session') {
      return response({ ok: true, token: 'secret-token', port: 8443 });
    }
    if (url === '/api/handoff/open') {
      return response({ ok: true, request_id: 'r', action: 'delivered', delivered: 1 });
    }
    return response({ ok: false, error: 'not found' }, { ok: false, status: 404 });
  };
  const result = await openInFormularly({
    path: '/home/user/eq.eqe', mode: 'panel', origin: 'word', title: 'From Word',
    fetchImpl, now: () => 1700000000123,
  });
  assert.equal(result.action, 'delivered');
  assert.equal(calls.length, 2);
  const openCall = calls[1];
  assert.equal(openCall.options.method, 'POST');
  assert.equal(openCall.options.headers.Authorization, 'Bearer secret-token');
  const body = JSON.parse(openCall.options.body);
  assert.match(body.request_id, REQUEST_ID_PATTERN);
  assert.equal(body.path, '/home/user/eq.eqe');
  assert.equal(body.mode, 'panel');
  assert.equal(body.origin, 'word');
  assert.equal(body.title, 'From Word');
  assert.equal(body.issued_at, 1700000000);
});

test('openInFormularly opens the returned window address when no window is connected', async () => {
  const opened = [];
  const fetchImpl = async (url) => {
    if (url === '/api/handoff/session') return response({ ok: true, token: 't', port: 8443 });
    return response({ ok: true, action: 'open_url', window_url: 'http://127.0.0.1:8443/?handoff=abc' });
  };
  const result = await openInFormularly({
    path: '/home/user/eq.eqe', mode: 'window', fetchImpl, openWindow: url => opened.push(url),
  });
  assert.equal(result.action, 'open_url');
  assert.deepEqual(opened, ['http://127.0.0.1:8443/?handoff=abc']);
});

test('openInFormularly reports missing sessions and server errors', async () => {
  await assert.rejects(
    openInFormularly({ path: '/x.eqe', fetchImpl: async () => response({ ok: false, error: 'nope' }, { ok: false, status: 404 }) }),
    /nope/,
  );
  const fetchImpl = async (url) => {
    if (url === '/api/handoff/session') return response({ ok: true, token: 't' });
    return response({ ok: false, error: 'The open request is outside the accepted time window' }, { ok: false, status: 400 });
  };
  await assert.rejects(openInFormularly({ path: '/x.eqe', fetchImpl }), /time window/);
  await assert.rejects(openInFormularly({ path: '' }), /document path/);
});
