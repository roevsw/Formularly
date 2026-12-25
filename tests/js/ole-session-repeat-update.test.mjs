import test from 'node:test';
import assert from 'node:assert/strict';
import { createDocument } from './dom-shim.mjs';
import { createOleSessionClient } from '../../app/js/ui/ole-session.js';

// Update as often as wanted: while Word or PowerPoint keeps the session open,
// every Update goes to the document and the editor stays connected.

const ID = 'fedcba9876543210fedcba9876543210';

function jsonResponse(payload, { ok = true, status = 200 } = {}) {
  return { ok, status, async json() { return payload; } };
}

function makeClient(fetchImpl, latex) {
  const doc = createDocument();
  const win = {
    location: { search: `?olesession=${ID}`, href: `http://127.0.0.1:8760/?olesession=${ID}` },
    history: { replaceState() {} },
    addEventListener() {},
  };
  return createOleSessionClient({
    win, doc, fetch: fetchImpl, poll: false,
    loadEquation() {},
    snapshotEquation: () => ({ ast: { type: 'math', version: 1, children: [] }, latex: latex() }),
  });
}

function sessionFetch(results, { keepOpen = true } = {}) {
  return async (url, init = {}) => {
    if (url === `/api/ole/sessions/${ID}/claim`) return jsonResponse({ ok: true });
    if (url === `/api/ole/sessions/${ID}`) {
      return jsonResponse({
        ok: true, mode: 'window',
        request: { payload: { ast: { type: 'math', version: 1, children: [] }, latex: 'x' } },
      });
    }
    if (url === `/api/ole/sessions/${ID}/result`) {
      const body = JSON.parse(init.body);
      results.push(body);
      const open = keepOpen && body.status === 'saved' && body.keep_open === true;
      return jsonResponse({ ok: true, status: body.status, ...(open ? { keep_open: true } : {}) });
    }
    return jsonResponse({ ok: true, sessions: [] });
  };
}

test('Update can be sent again and again while the document keeps the session open', async () => {
  const results = [];
  let latex = 'x=1';
  const client = makeClient(sessionFetch(results), () => latex);
  await client.openSession(ID);

  for (const next of ['x=1', 'x=2', 'x=3']) {
    latex = next;
    const result = await client.update();
    assert.equal(result.ok, true, next);
    assert.equal(result.keepOpen, true, next);
    assert.equal(client.status().active, true, `${next}: still editing`);
    assert.equal(client.elements().update.disabled, false, `${next}: Update stays available`);
  }
  assert.deepEqual(results.map((r) => [r.status, r.keep_open, r.equation.latex]), [
    ['saved', true, 'x=1'], ['saved', true, 'x=2'], ['saved', true, 'x=3'],
  ]);
  assert.equal(client.elements().cancel.textContent, 'Close');

  // Closing after updates keeps what was sent: it is not a cancel.
  const closed = await client.cancel();
  assert.equal(closed.status, 'closed');
  assert.equal(results.at(-1).status, 'closed');
  assert.equal(client.status().active, false);
});

test('Cancel before any update still cancels', async () => {
  const results = [];
  const client = makeClient(sessionFetch(results), () => 'x');
  await client.openSession(ID);
  assert.equal(client.elements().cancel.textContent, 'Cancel');
  const cancelled = await client.cancel();
  assert.equal(cancelled.status, 'cancelled');
  assert.deepEqual(results.map((r) => r.status), ['cancelled']);
});

test('a host that ends the session on Update still finishes after one update', async () => {
  const results = [];
  const client = makeClient(sessionFetch(results, { keepOpen: false }), () => 'y=1');
  await client.openSession(ID);
  const result = await client.update();
  assert.equal(result.ok, true);
  assert.equal(result.keepOpen, undefined);
  assert.equal(client.status().active, false);
});
