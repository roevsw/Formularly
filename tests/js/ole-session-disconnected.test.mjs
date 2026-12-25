import test from 'node:test';
import assert from 'node:assert/strict';
import { createDocument } from './dom-shim.mjs';
import {
  createOleSessionClient, DISCONNECTED_MESSAGE,
} from '../../app/js/ui/ole-session.js';

const ID = '0123456789abcdef0123456789abcdef';

function jsonResponse(payload, { ok = true, status = 200 } = {}) {
  return {
    ok, status,
    async json() { return payload; },
  };
}

function makeClient(fetchImpl, extra = {}) {
  const doc = createDocument();
  const win = {
    location: { search: `?olesession=${ID}`, href: `http://127.0.0.1:8760/?olesession=${ID}` },
    history: { replaceState() {} },
    addEventListener() {},
  };
  return createOleSessionClient({
    win, doc, fetch: fetchImpl, poll: false,
    loadEquation() {},
    snapshotEquation: () => ({ ast: { type: 'math', version: 1, children: [] }, latex: 'x=1' }),
    ...extra,
  });
}

function sessionFetch(handleResult) {
  return async (url, init = {}) => {
    if (url === `/api/ole/sessions/${ID}/claim`) return jsonResponse({ ok: true });
    if (url === `/api/ole/sessions/${ID}`) {
      return jsonResponse({
        ok: true, mode: 'panel',
        request: { payload: { ast: { type: 'math', version: 1, children: [] }, latex: 'x=1' } },
      });
    }
    if (url === `/api/ole/sessions/${ID}/result`) return handleResult(init);
    return jsonResponse({ ok: true, sessions: [] });
  };
}

test('a lost connection during Update shows the plain disconnected state and keeps Save and Copy working', async () => {
  let saved = 0;
  let copied = 0;
  const fetchImpl = sessionFetch(async () => { throw new TypeError('Failed to fetch'); });
  const client = makeClient(fetchImpl, {
    saveEquation: () => { saved += 1; },
    copyEquation: () => { copied += 1; },
  });
  const opened = await client.openSession(ID);
  assert.equal(opened.id, ID);
  const before = client.elements();
  assert.equal(before.update.disabled, false);
  assert.equal(before.save.style.display, 'none');
  assert.equal(before.copy.style.display, 'none');

  const result = await client.update();
  assert.equal(result.ok, false);
  assert.equal(result.disconnected, true);
  const ui = client.elements();
  assert.equal(ui.status.textContent, DISCONNECTED_MESSAGE);
  assert.match(ui.status.textContent, /The document is no longer connected\./);
  assert.match(ui.status.textContent, /save or copy the equation to keep it/);
  assert.doesNotMatch(ui.status.textContent, /Failed to fetch/);
  assert.equal(ui.update.disabled, true);
  assert.equal(ui.save.style.display, '');
  assert.equal(ui.copy.style.display, '');
  ui.save.click();
  ui.copy.click();
  assert.equal(saved, 1, 'Save equation stays available');
  assert.equal(copied, 1, 'Copy equation stays available');

  // Another Update attempt while disconnected does not send a request or
  // replace the message with a raw fetch error.
  const again = await client.update();
  assert.equal(again.disconnected, true);
  assert.equal(client.elements().status.textContent, DISCONNECTED_MESSAGE);
});

test('a 404 or 410 session response is reported as disconnected', async () => {
  for (const status of [404, 410]) {
    const fetchImpl = sessionFetch(async () => jsonResponse({ ok: false, error: 'gone' }, { ok: false, status }));
    const client = makeClient(fetchImpl, { saveEquation: () => {}, copyEquation: () => {} });
    await client.openSession(ID);
    const result = await client.update();
    assert.equal(result.disconnected, true, String(status));
    assert.equal(client.elements().status.textContent, DISCONNECTED_MESSAGE, String(status));
    assert.equal(client.elements().update.disabled, true, String(status));
    assert.equal(client.elements().save.style.display, '', String(status));
    assert.equal(client.elements().copy.style.display, '', String(status));
  }
});

test('a server error keeps the editor connected and names the failure', async () => {
  const fetchImpl = sessionFetch(async () => jsonResponse({ ok: false, error: 'disk full' }, { ok: false, status: 500 }));
  const client = makeClient(fetchImpl, { saveEquation: () => {}, copyEquation: () => {} });
  await client.openSession(ID);
  const result = await client.update();
  assert.equal(result.ok, false);
  assert.equal(result.disconnected, false);
  const ui = client.elements();
  assert.match(ui.status.textContent, /Could not update the equation: disk full/);
  assert.equal(ui.update.disabled, false);
  assert.equal(ui.save.style.display, 'none');
  assert.equal(ui.copy.style.display, 'none');
});

test('a successful Update clears the editing session', async () => {
  let sent = null;
  const fetchImpl = sessionFetch(async (init) => {
    sent = JSON.parse(init.body);
    return jsonResponse({ ok: true });
  });
  const client = makeClient(fetchImpl);
  await client.openSession(ID);
  const result = await client.update();
  assert.equal(result.ok, true);
  assert.equal(result.status, 'saved');
  assert.equal(sent.status, 'saved');
  assert.equal(sent.equation.latex, 'x=1');
  assert.equal(client.status().active, false);
});
