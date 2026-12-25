import test from 'node:test';
import assert from 'node:assert/strict';

import {
  CollabDoc,
  CollabSession,
  PROTOCOL_VERSION,
  ROLE_OWNER,
  ROLE_EDITOR,
  ROLE_VIEWER,
  applyOp,
  applyOps,
  canEditRole,
  canonicalJson,
  createBroadcastTransport,
  emptyState,
  makeReplicaId,
  materialize,
  mergeStates,
  normalizePresence,
  presenceColor,
  publicPermissions,
  sanitizeCursor,
  stateFromAST,
} from '../../app/js/core/collab.js';

const ch = (value, role = 'variable') => ({ type: 'char', value, role });
const frac = (num = null, den = null) => ({
  type: 'template', template: 'frac', props: {},
  slots: [num || [ch('1')], den || [ch('2')]],
});
const baseDoc = () => ({
  version: 1, type: 'math', style: 'display',
  children: [ch('x'), ch('+', 'operator'), frac(), ch('='), ch('y')],
});
const canonical = (value) => canonicalJson(value);

test('collaboration module exposes protocol roles and helpers', () => {
  assert.equal(PROTOCOL_VERSION, 2);
  assert.equal(ROLE_OWNER, 'owner');
  assert.equal(ROLE_EDITOR, 'editor');
  assert.equal(ROLE_VIEWER, 'viewer');
  assert.equal(canEditRole(ROLE_OWNER), true);
  assert.equal(canEditRole(ROLE_EDITOR), true);
  assert.equal(canEditRole(ROLE_VIEWER), false);
  assert.match(makeReplicaId('x'), /^x-/);
  assert.match(presenceColor('abc'), /^#[0-9a-f]{6}$/);
  assert.deepEqual(publicPermissions({ mode: 'restricted', roles: { a: 'owner' }, owner: 'a' }), {
    mode: 'restricted', locked: true, allowGuests: false, roleCount: 1, hasOwner: true,
  });
});

test('state reconstruction preserves chars, templates, matrices, piles and rows', () => {
  const doc = {
    version: 1, type: 'math', style: 'display', children: [
      ch('a'), frac([ch('1'), ch('+')], [ch('2')]),
      { type: 'matrix', rows: [{ cells: [[ch('1')], [ch('2')]] }, { cells: [[ch('3')], [ch('4')]] }], props: { align: 'c' } },
      { type: 'pile', rows: [[ch('p')], [ch('q')]], props: {} },
      { type: 'row', children: [ch('r'), ch('s')] },
    ],
  };
  const state = stateFromAST(doc);
  assert.equal(canonical(materialize(state)), canonical(doc));
  const inline = { version: 1, type: 'math', style: 'inline', metadata: { note: 'x' }, children: [ch('a')] };
  assert.equal(canonical(materialize(stateFromAST(inline))), canonical(inline));
});

test('local edits generate replayable operations', () => {
  const doc = new CollabDoc({ replica: 'ra', doc: baseDoc() });
  const targets = [];
  let target = doc.getDoc();
  target.children.unshift(ch('z'));
  targets.push(target);
  target = doc.getDoc();
  target.children[2].slots[0].push(ch('k'));
  targets.push(target);
  target = doc.getDoc();
  target.children[1].value = '-';
  target.style = 'inline';
  targets.push(target);
  target = doc.getDoc();
  target.children.shift();
  targets.push(target);

  const all = [];
  for (const next of targets) {
    const ops = doc.applyLocal(next);
    assert.ok(ops.length > 0);
    assert.equal(canonical(doc.getDoc()), canonical(next));
    all.push(...ops);
  }
  const replay = new CollabDoc({ replica: 'rb', state: stateFromAST(baseDoc()) });
  replay.applyOps(all);
  assert.equal(canonical(replay.getDoc()), canonical(targets[targets.length - 1]));
  assert.deepEqual(replay.applyOps(all), []);
  assert.equal(canonical(replay.getDoc()), canonical(targets[targets.length - 1]));
});

test('concurrent insertions merge deterministically in every arrival order', () => {
  const base = { version: 1, type: 'math', style: 'display', children: [ch('a'), ch('b')] };
  const left = new CollabDoc({ replica: 'ra', doc: base });
  const right = new CollabDoc({ replica: 'rb', doc: base });
  const targetLeft = left.getDoc();
  targetLeft.children.splice(1, 0, ch('X'));
  const targetRight = right.getDoc();
  targetRight.children.splice(1, 0, ch('Y'));
  const opsLeft = left.applyLocal(targetLeft);
  const opsRight = right.applyLocal(targetRight);

  left.applyOps(opsRight);
  right.applyOps(opsLeft);
  assert.equal(canonical(left.getDoc()), canonical(right.getDoc()));
  const values = left.getDoc().children.map((node) => node.value);
  assert.equal(values.length, 4);
  assert.equal(values[0], 'a');
  assert.equal(values[3], 'b');
  assert.ok(values.includes('X'));
  assert.ok(values.includes('Y'));

  const third = new CollabDoc({ replica: 'rc', state: stateFromAST(base) });
  third.applyOps([...opsRight, ...opsLeft]);
  assert.equal(canonical(third.getDoc()), canonical(left.getDoc()));
});

test('concurrent edits in different slots, matrix cells and fields are kept', () => {
  const base = {
    version: 1, type: 'math', style: 'display', children: [
      ch('a'), frac(), ch('b'),
      { type: 'matrix', rows: [{ cells: [[ch('1')], [ch('2')]] }, { cells: [[ch('3')], [ch('4')]] }], props: { align: 'c' } },
    ],
  };
  const left = new CollabDoc({ replica: 'ra', doc: base });
  const right = new CollabDoc({ replica: 'rb', doc: base });
  const targetLeft = left.getDoc();
  const targetRight = right.getDoc();
  targetLeft.children[0].value = 'A';
  targetLeft.children[1].slots[0].push(ch('x'));
  targetLeft.children[3].rows[0].cells[0].push(ch('p'));
  targetRight.children[1].slots[1].push(ch('y'));
  targetRight.children[2].value = 'B';
  targetRight.children[3].rows[1].cells[1].push(ch('q'));
  const opsLeft = left.applyLocal(targetLeft);
  const opsRight = right.applyLocal(targetRight);
  left.applyOps(opsRight);
  right.applyOps(opsLeft);
  assert.equal(canonical(left.getDoc()), canonical(right.getDoc()));
  const merged = left.getDoc();
  assert.equal(merged.children[0].value, 'A');
  assert.equal(merged.children[2].value, 'B');
  assert.deepEqual(merged.children[1].slots[0].map((n) => n.value), ['1', 'x']);
  assert.deepEqual(merged.children[1].slots[1].map((n) => n.value), ['2', 'y']);
  assert.deepEqual(merged.children[3].rows[0].cells[0].map((n) => n.value), ['1', 'p']);
  assert.deepEqual(merged.children[3].rows[1].cells[1].map((n) => n.value), ['4', 'q']);
});

test('conflicting updates resolve deterministically and delete wins', () => {
  const base = { version: 1, type: 'math', style: 'display', children: [ch('x')] };
  const left = new CollabDoc({ replica: 'ra', doc: base });
  const right = new CollabDoc({ replica: 'rb', doc: base });
  const targetLeft = left.getDoc();
  targetLeft.children[0].value = 'L';
  const targetRight = right.getDoc();
  targetRight.children[0].value = 'R';
  const opsLeft = left.applyLocal(targetLeft);
  const opsRight = right.applyLocal(targetRight);
  assert.equal(opsLeft[0].ts, opsRight[0].ts);
  left.applyOps(opsRight);
  right.applyOps(opsLeft);
  assert.equal(canonical(left.getDoc()), canonical(right.getDoc()));
  assert.ok(['L', 'R'].includes(left.getDoc().children[0].value));

  const base2 = { version: 1, type: 'math', style: 'display', children: [ch('x'), ch('y')] };
  const deleter = new CollabDoc({ replica: 'rd', doc: base2 });
  const updater = new CollabDoc({ replica: 'ru', doc: base2 });
  const delTarget = deleter.getDoc();
  delTarget.children.shift();
  const delOps = deleter.applyLocal(delTarget);
  const updTarget = updater.getDoc();
  updTarget.children[0].value = 'z';
  const updOps = updater.applyLocal(updTarget);
  deleter.applyOps(updOps);
  updater.applyOps(delOps);
  assert.equal(canonical(deleter.getDoc()), canonical(updater.getDoc()));
  assert.deepEqual(deleter.getDoc().children.map((n) => n.value), ['y']);
});

test('state merge is commutative, associative and idempotent', () => {
  const a = new CollabDoc({ replica: 'ra', doc: baseDoc() });
  const b = new CollabDoc({ replica: 'rb', doc: baseDoc() });
  const c = new CollabDoc({ replica: 'rc', doc: baseDoc() });
  const ta = a.getDoc();
  ta.children.push(ch('1'));
  a.applyLocal(ta);
  const tb = b.getDoc();
  tb.children[2].slots[0].push(ch('2'));
  b.applyLocal(tb);
  const tc = c.getDoc();
  tc.style = 'inline';
  tc.children.unshift(ch('3'));
  c.applyLocal(tc);
  const sa = a.exportState();
  const sb = b.exportState();
  const sc = c.exportState();
  assert.equal(canonical(mergeStates(sa, sb)), canonical(mergeStates(sb, sa)));
  assert.equal(canonical(mergeStates(mergeStates(sa, sb), sc)), canonical(mergeStates(sa, mergeStates(sb, sc))));
  assert.equal(canonical(mergeStates(sa, sa)), canonical(sa));
  const merged = materialize(mergeStates(mergeStates(sa, sb), sc));
  assert.equal(merged.style, 'inline');
  assert.equal(merged.children[0].value, '3');
  assert.equal(merged.children[merged.children.length - 1].value, '1');
  assert.deepEqual(merged.children[3].slots[0].map((n) => n.value), ['1', '2']);
});

test('malformed and stale operations are ignored', () => {
  const state = stateFromAST(baseDoc());
  assert.equal(applyOp(state, null), false);
  assert.equal(applyOp(state, {}), false);
  assert.equal(applyOp(state, { op: 'unknown', id: '1:a:1', r: 'a', ts: 1 }), false);
  assert.equal(applyOp(state, { op: 'delete', id: '1:a:2', r: 'a', ts: 1, node: '$root' }), false);
  const doc = new CollabDoc({ replica: 'ra', doc: baseDoc() });
  const target = doc.getDoc();
  target.children[0].value = 'q';
  const ops = doc.applyLocal(target);
  const fresh = stateFromAST(baseDoc());
  assert.equal(applyOp(fresh, ops[0]), true);
  assert.equal(applyOp(fresh, ops[0]), false);
  const stale = { ...ops[0], id: '0:zz:99', ts: 0, p: { ...ops[0].p, value: 'stale' } };
  assert.equal(applyOp(fresh, stale), false);
  assert.equal(materialize(fresh).children[0].value, 'q');
  assert.equal(canonical(emptyState()), canonical(emptyState()));
  assert.deepEqual(applyOps(fresh, []), []);
});

function createMemoryHub() {
  const rooms = new Map();
  const roomFor = (id) => {
    if (!rooms.has(id)) {
      rooms.set(id, { state: null, version: 0, presence: new Map(), subscribers: new Set(), roles: {}, owner: null, mode: 'open', sequence: 0 });
    }
    return rooms.get(id);
  };
  const emit = (room, event) => {
    const payload = JSON.parse(JSON.stringify(event));
    for (const handler of [...room.subscribers]) handler(payload);
  };
  const transportFor = (roomId) => ({
    join(payload) {
      const room = roomFor(roomId);
      let token = payload.token || null;
      let role;
      if (!room.owner) {
        token = token || `owner-${++room.sequence}`;
        room.owner = token;
        room.roles[token] = ROLE_OWNER;
        role = ROLE_OWNER;
      } else if (token && room.roles[token]) {
        role = room.roles[token];
      } else if (room.mode !== 'restricted') {
        token = token || `peer-${++room.sequence}`;
        room.roles[token] = ROLE_EDITOR;
        role = ROLE_EDITOR;
      } else {
        return Promise.resolve({ ok: false, status: 403, error: 'Room access denied' });
      }
      if (room.version === 0 && payload.state) {
        room.state = JSON.parse(JSON.stringify(payload.state));
        room.version = 1;
      }
      room.presence.set(payload.replica, {
        replica: payload.replica, name: payload.name || 'Guest', color: payload.color, cursor: null, updated: 1,
      });
      return Promise.resolve({
        ok: true, role, token, version: room.version,
        snapshot: room.state ? JSON.parse(JSON.stringify(room.state)) : null,
        presence: [...room.presence.values()],
        permissions: { mode: room.mode },
      });
    },
    publishOps(payload) {
      const room = roomFor(roomId);
      const role = room.roles[payload.token] || (room.mode === 'restricted' ? null : ROLE_EDITOR);
      if (!role) return Promise.resolve({ ok: false, status: 403, error: 'Room access denied', code: 'access_denied' });
      if (!canEditRole(role)) return Promise.resolve({ ok: false, status: 403, error: 'View-only access', code: 'read_only' });
      room.state = room.state || emptyState();
      const applied = applyOps(room.state, payload.ops || []);
      if (applied.length) {
        room.version += 1;
        emit(room, { type: 'ops', ops: applied, version: room.version, sender: payload.replica });
      }
      return Promise.resolve({ ok: true, version: room.version, accepted: applied.map((op) => op.id), role });
    },
    sendPresence(payload) {
      const room = roomFor(roomId);
      room.presence.set(payload.replica, {
        replica: payload.replica,
        name: payload.presence?.name || 'Guest',
        color: payload.presence?.color || '#2563eb',
        cursor: payload.presence?.cursor || null,
        updated: 1,
      });
      emit(room, { type: 'presence', presence: [...room.presence.values()], sender: payload.replica });
      return Promise.resolve({ ok: true, presence: [...room.presence.values()] });
    },
    updatePermissions(payload) {
      const room = roomFor(roomId);
      if (room.roles[payload.token] !== ROLE_OWNER) return Promise.resolve({ ok: false, error: 'Only the room owner can change permissions' });
      const updates = payload.permissions || {};
      if (updates.mode) room.mode = updates.mode;
      let grantedToken = null;
      if (updates.grant?.role) {
        grantedToken = `viewer-${++room.sequence}`;
        room.roles[grantedToken] = updates.grant.role;
      }
      emit(room, { type: 'permissions', permissions: { mode: room.mode }, sender: payload.replica });
      return Promise.resolve({ ok: true, permissions: { mode: room.mode }, public: { mode: room.mode }, grantedToken });
    },
    leave(payload) {
      const room = roomFor(roomId);
      room.presence.delete(payload.replica);
      emit(room, { type: 'presence', presence: [...room.presence.values()], sender: payload.replica });
      return Promise.resolve({ ok: true });
    },
    subscribe(_meta, onEvent) {
      const room = roomFor(roomId);
      // Wrap the handler so presence updates and operations are delivered from the room state.
      const handler = (event) => {
        if (event.type === 'ops' || event.type === 'permissions') onEvent(event);
        else if (event.type === 'presence') onEvent({ type: 'presence', presence: [...room.presence.values()] });
      };
      room.subscribers.add(handler);
      return () => room.subscribers.delete(handler);
    },
    subscribeRaw(_meta, onEvent) {
      const room = roomFor(roomId);
      room.subscribers.add(onEvent);
      return () => room.subscribers.delete(onEvent);
    },
  });
  return { transportFor, rooms };
}

test('session merges remote operations, shares cursors and honours roles', async () => {
  const hub = createMemoryHub();
  const docsA = [];
  const presenceB = [];
  const sessionA = new CollabSession({
    room: 'shared',
    replica: 'ra',
    name: 'Ada',
    doc: baseDoc(),
    transport: hub.transportFor('shared'),
    onDoc: (doc) => docsA.push(doc),
  });
  const sessionB = new CollabSession({
    room: 'shared',
    replica: 'rb',
    name: 'Bo',
    transport: hub.transportFor('shared'),
    onPresence: (peers) => presenceB.push(peers),
  });
  const joinedA = await sessionA.connect();
  assert.equal(joinedA.ok, true);
  assert.equal(sessionA.role, ROLE_OWNER);
  const joinedB = await sessionB.connect();
  assert.equal(joinedB.ok, true);
  assert.equal(sessionB.role, ROLE_EDITOR);
  assert.equal(canonical(sessionB.doc.getDoc()), canonical(baseDoc()));

  const targetA = sessionA.doc.getDoc();
  targetA.children.unshift(ch('A'));
  const opsA = sessionA.updateLocalDoc(targetA);
  assert.equal(opsA.length, 1);
  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.equal(canonical(sessionB.doc.getDoc()), canonical(targetA));

  const targetB = sessionB.doc.getDoc();
  targetB.children.push(ch('B'));
  sessionB.updateLocalDoc(targetB);
  await new Promise((resolve) => setTimeout(resolve, 10));
  const merged = sessionA.doc.getDoc();
  assert.equal(merged.children[0].value, 'A');
  assert.equal(merged.children[merged.children.length - 1].value, 'B');

  sessionA.updatePresenceCursor({ steps: [{ nodeIndex: 0 }], offset: 1 });
  await new Promise((resolve) => setTimeout(resolve, 180));
  assert.ok(presenceB.some((peers) => peers.some((peer) => peer.replica === 'ra' && peer.cursor?.offset === 1)));

  const granted = await sessionA.setPermissions({ grant: { role: ROLE_VIEWER } });
  assert.equal(granted.ok, true);
  const viewer = new CollabSession({
    room: 'shared', replica: 'rv', token: granted.grantedToken, transport: hub.transportFor('shared'),
  });
  const joinedViewer = await viewer.connect();
  assert.equal(joinedViewer.ok, true);
  assert.equal(viewer.role, ROLE_VIEWER);
  assert.equal(viewer.canEdit, false);
  const ignored = viewer.updateLocalDoc({ version: 1, type: 'math', style: 'display', children: [ch('!')] });
  assert.deepEqual(ignored, []);
  viewer._presenceCursor = { steps: [], offset: 0 };
  await viewer.sendPresence();
  await sessionA.setPermissions({ mode: 'restricted' });
  const denied = new CollabSession({ room: 'shared', replica: 'rx', transport: hub.transportFor('shared') });
  const failed = await denied.connect();
  assert.equal(failed.ok, false);

  await sessionA.disconnect();
  await sessionB.disconnect();
  await viewer.disconnect();
});

test('pending local edits survive a remote event during the sync window', async () => {
  const hub = createMemoryHub();
  const localA = { current: baseDoc() };
  const sessionA = new CollabSession({
    room: 'window',
    replica: 'ra',
    doc: baseDoc(),
    transport: hub.transportFor('window'),
    getLocalDoc: () => localA.current,
  });
  const sessionB = new CollabSession({
    room: 'window',
    replica: 'rb',
    doc: baseDoc(),
    transport: hub.transportFor('window'),
  });
  await sessionA.connect();
  await sessionB.connect();

  // A has typed locally but its debounce has not fired yet.
  const pending = sessionA.doc.getDoc();
  pending.children.unshift(ch('A'));
  localA.current = pending;

  // B's edit reaches A first; A must commit its pending edit before applying B's.
  const targetB = sessionB.doc.getDoc();
  targetB.children.push(ch('B'));
  sessionB.updateLocalDoc(targetB);
  await new Promise((resolve) => setTimeout(resolve, 30));
  const finalA = sessionA.doc.getDoc();
  assert.equal(finalA.children[0].value, 'A');
  assert.equal(finalA.children[finalA.children.length - 1].value, 'B');
  assert.equal(canonical(sessionB.doc.getDoc()), canonical(finalA));
  await sessionA.disconnect();
  await sessionB.disconnect();
});

test('presence helpers sanitize cursors and default names', () => {
  assert.deepEqual(sanitizeCursor({ steps: [{ nodeIndex: 1, slot: 0, bad: 'x' }, 'nope'], offset: -4 }), {
    steps: [{ nodeIndex: 1, slot: 0 }], offset: 0,
  });
  const entry = normalizePresence({ replica: 'r1', name: '  Ada  ' }, 12.5, ROLE_EDITOR);
  assert.equal(entry.name, 'Ada');
  assert.equal(entry.role, ROLE_EDITOR);
  assert.equal(entry.updated, 12.5);
  assert.equal(normalizePresence({ replica: 'r2' }, 1).name, 'Guest');
});

test('broadcast transport merges state between tabs in the same browser', async () => {
  const channels = new Map();
  const channelFactory = (name) => {
    if (!channels.has(name)) channels.set(name, new Set());
    const peers = channels.get(name);
    const self = {
      onmessage: null,
      postMessage(data) {
        for (const peer of [...peers]) {
          if (peer !== self && typeof peer.onmessage === 'function') {
            peer.onmessage({ data: JSON.parse(JSON.stringify(data)) });
          }
        }
      },
      close() { peers.delete(self); },
    };
    peers.add(self);
    return self;
  };
  const first = createBroadcastTransport('demo', { channelFactory });
  const second = createBroadcastTransport('demo', { channelFactory });
  const eventsFirst = [];
  const eventsSecond = [];
  first.subscribe({ room: 'demo', replica: 'a' }, (event) => eventsFirst.push(event));
  second.subscribe({ room: 'demo', replica: 'b' }, (event) => eventsSecond.push(event));
  const baseState = stateFromAST(baseDoc());
  await first.join({ replica: 'a', state: baseState });
  await second.join({ replica: 'b', state: baseState });
  const doc = new CollabDoc({ replica: 'a', state: baseState });
  const target = doc.getDoc();
  target.children.push(ch('!'));
  const ops = doc.applyLocal(target);
  await first.publishOps({ replica: 'a', ops });
  assert.ok(eventsSecond.some((event) => event.type === 'ops' && event.sender === 'a'));
  first.close();
  second.close();
});
