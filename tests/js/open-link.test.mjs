// Shared add-in open-in-Formularly helpers: protocol/web links and the local
// service launch call used by the task pane Open in Formularly action.
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  buildProtocolUrl, buildWebDeepLink, buildEquationLink, buildAltText,
  parseOpenLink, findOpenTarget, equationIdsFromText, openEquationInFormularly,
} from '../../office/shared/open-link.js';

test('link builders and parsers round-trip equation ids, tokens and marker text', () => {
  const token = 'fq1.eyJ2IjoxfQ.c2ln';
  assert.equal(buildProtocolUrl(token), `formularly://open?token=${token}`);
  assert.equal(buildWebDeepLink(token, 'https://localhost:8443/'), `https://localhost:8443/#open=${token}`);
  assert.deepEqual(parseOpenLink(buildProtocolUrl(token)), { kind: 'protocol', action: 'open', token });
  const link = buildEquationLink('eq_ABC123DEF456');
  assert.equal(link, 'formularly://equation/eq_ABC123DEF456');
  assert.deepEqual(parseOpenLink(link), {
    kind: 'id', action: 'equation', equationId: 'eq_ABC123DEF456', document: null, rev: null, mode: null,
  });
  assert.deepEqual(parseOpenLink(buildWebDeepLink(token)), {
    kind: 'web', action: 'open', token, webBase: 'https://localhost:8443/',
  });
  assert.equal(findOpenTarget({ altText: buildAltText('eq_ABC123DEF456') }).equationId, 'eq_ABC123DEF456');
  assert.deepEqual(equationIdsFromText('formularly:eq:eq_ABC123DEF456 and formularly://equation/eq_XYZ987654321'),
    ['eq_ABC123DEF456', 'eq_XYZ987654321']);
  assert.equal(parseOpenLink('javascript:alert(1)'), null);
  assert.equal(parseOpenLink('formularly://open?token=bad'), null);
});

function jsonResponse(payload, { ok = true, status = 200 } = {}) {
  return {
    ok, status,
    async json() { return payload; },
    async text() { return JSON.stringify(payload); },
  };
}

test('openEquationInFormularly posts /api/open/launch and opens webUrl only when queued', async () => {
  const calls = [];
  const opened = [];
  const fetchImpl = async (url, init) => {
    calls.push({ url, body: JSON.parse(init.body), method: init.method });
    return jsonResponse({
      ok: true, via: 'pending', webUrl: 'https://localhost:8443/#open=fq1.a.b', token: 'fq1.a.b',
    });
  };
  const result = await openEquationInFormularly(fetchImpl, {
    baseUrl: 'https://localhost:8443/',
    host: 'word', equationId: 'eq_ABC123DEF456', rev: 3,
    payload: { ast: { type: 'math' }, latex: 'x^2' },
    openWindow: url => opened.push(url),
  });
  assert.equal(result.via, 'pending');
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, 'https://localhost:8443/api/open/launch');
  assert.equal(calls[0].method, 'POST');
  assert.equal(calls[0].body.equationId, 'eq_ABC123DEF456');
  assert.equal(calls[0].body.host, 'word');
  assert.equal(calls[0].body.action, 'edit');
  assert.equal(calls[0].body.rev, 3);
  assert.equal(calls[0].body.source, 'office-pane');
  assert.deepEqual(calls[0].body.payload, { ast: { type: 'math' }, latex: 'x^2' });
  assert.deepEqual(opened, ['https://localhost:8443/#open=fq1.a.b']);
});

test('openEquationInFormularly does not open a browser tab when a running instance was focused', async () => {
  const opened = [];
  const fetchImpl = async () => jsonResponse({ ok: true, via: 'instance', focused: true });
  const result = await openEquationInFormularly(fetchImpl, {
    host: 'powerpoint', equationId: 'eq_ABC123DEF456',
    openWindow: url => opened.push(url),
  });
  assert.equal(result.via, 'instance');
  assert.deepEqual(opened, []);
});

test('openEquationInFormularly reports service errors with the HTTP code', async () => {
  const fetchImpl = async () => jsonResponse({ ok: false, code: 'forbidden', error: 'Origin not allowed' }, { ok: false, status: 403 });
  await assert.rejects(
    () => openEquationInFormularly(fetchImpl, { host: 'word', equationId: 'eq_ABC123DEF456' }),
    error => error.message === 'Origin not allowed' && error.code === 'forbidden' && error.status === 403
  );
});
