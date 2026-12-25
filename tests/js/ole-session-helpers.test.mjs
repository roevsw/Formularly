import test from 'node:test';
import assert from 'node:assert/strict';
import { isConnectionLost, DISCONNECTED_MESSAGE, isOleSessionId, oleSessionIdFromSearch, cleanOleSessionAddress } from '../../app/js/ui/ole-session.js';

test('a missing local service is reported as a disconnected document', () => {
  assert.equal(isConnectionLost(new TypeError('Failed to fetch')), true);
  assert.equal(isConnectionLost(new Error('fetch failed')), true);
  assert.equal(isConnectionLost(new Error('NetworkError when attempting to fetch resource.')), true);
  assert.equal(isConnectionLost(new Error('HTTP 500')), false);
  assert.equal(isConnectionLost(new Error('not connected'), 404), true);
  assert.equal(isConnectionLost(new Error('gone'), 410), true);
  assert.match(DISCONNECTED_MESSAGE, /no longer connected/);
  assert.match(DISCONNECTED_MESSAGE, /save or copy the equation/);
});

test('session ids and addresses are parsed and cleaned', () => {
  const id = '0123456789abcdef0123456789abcdef';
  assert.equal(isOleSessionId(id), true);
  assert.equal(isOleSessionId('short'), false);
  assert.equal(oleSessionIdFromSearch(`?olesession=${id}`), id);
  assert.equal(oleSessionIdFromSearch('?olesession=bad'), null);
  assert.equal(cleanOleSessionAddress(`http://127.0.0.1:8760/?olesession=${id}#x`), '/#x');
});
