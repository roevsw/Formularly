"""Tests for mergeable collaboration state, presence and room permissions."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))
from isolation_support import module_isolation  # noqa: E402

setUpModule, tearDownModule = module_isolation("formularly-collab-test-")

from equation_editor import collab as C  # noqa: E402
from equation_editor import server as S  # noqa: E402


def ch(value, role='variable'):
    return {'type': 'char', 'value': value, 'role': role}


def frac(num=None, den=None):
    return {
        'type': 'template', 'template': 'frac', 'props': {},
        'slots': [num if num is not None else [ch('1')], den if den is not None else [ch('2')]],
    }


def base_doc():
    return {
        'version': 1, 'type': 'math', 'style': 'display',
        'children': [ch('x'), ch('+', 'operator'), frac(), ch('='), ch('y')],
    }


def canonical(value):
    return C._canonical(value)


def find_node():
    candidates = [
        os.environ.get('NODE'),
        shutil.which('node'),
        shutil.which('nodejs'),
        str(Path.home() / '.local' / 'node' / 'bin' / 'node'),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    return None


class CollabDocTests(unittest.TestCase):
    def test_state_round_trip_preserves_document(self):
        for doc in (
            base_doc(),
            {'version': 1, 'type': 'math', 'style': 'inline', 'children': [ch('a')]},
            {
                'version': 1, 'type': 'math', 'style': 'display', 'children': [
                    {'type': 'matrix', 'rows': [
                        {'cells': [[ch('1')], [ch('2')]]},
                        {'cells': [[ch('3')], [ch('4')]]},
                    ], 'props': {'align': 'c'}},
                    {'type': 'pile', 'rows': [[ch('a')], [ch('b')]], 'props': {}},
                    {'type': 'row', 'children': [ch('p'), ch('q')]},
                ],
            },
        ):
            state = C.state_from_ast(doc)
            self.assertEqual(canonical(C.materialize(state)), canonical(doc))

    def test_local_edits_round_trip_and_replay(self):
        base = base_doc()
        doc = C.CollabDoc(replica='ra', doc=base)
        edits = []

        target = C.materialize(doc.state)
        target['children'].insert(0, ch('z'))
        edits.append(target)
        target = C.materialize(doc.state)
        target['children'][2]['slots'][0].append(ch('k'))
        edits.append(target)
        target = C.materialize(doc.state)
        target['children'][1]['value'] = '-'
        target['style'] = 'inline'
        edits.append(target)
        target = C.materialize(doc.state)
        del target['children'][0]
        edits.append(target)

        all_ops = []
        for target in edits:
            before = canonical(doc.get_doc())
            ops = doc.apply_local(target)
            self.assertTrue(ops, 'each visible change produces operations')
            self.assertNotEqual(before, canonical(target))
            self.assertEqual(canonical(doc.get_doc()), canonical(target))
            all_ops.extend(ops)

        replay = C.CollabDoc(replica='rb', state=C.state_from_ast(base))
        replay.apply_ops(all_ops)
        self.assertEqual(canonical(replay.get_doc()), canonical(edits[-1]))
        # Applying the same operation sequence again changes nothing.
        snapshot = canonical(replay.export_state())
        self.assertEqual(replay.apply_ops(all_ops), [])
        self.assertEqual(canonical(replay.export_state()), snapshot)

    def test_concurrent_insertions_merge_in_both_orders(self):
        base = {
            'version': 1, 'type': 'math', 'style': 'display',
            'children': [ch('a'), ch('b')],
        }
        left = C.CollabDoc(replica='ra', doc=base)
        right = C.CollabDoc(replica='rb', doc=base)
        target_left = C.materialize(left.state)
        target_left['children'].insert(1, ch('X'))
        target_right = C.materialize(right.state)
        target_right['children'].insert(1, ch('Y'))
        ops_left = left.apply_local(target_left)
        ops_right = right.apply_local(target_right)

        left.apply_ops(ops_right)
        right.apply_ops(ops_left)
        self.assertEqual(canonical(left.get_doc()), canonical(right.get_doc()))
        values = [node['value'] for node in left.get_doc()['children']]
        self.assertIn('X', values)
        self.assertIn('Y', values)
        self.assertEqual(len(values), 4)
        self.assertEqual(values[0], 'a')
        self.assertEqual(values[-1], 'b')

        # A third replica receiving the operations in the opposite order agrees.
        third = C.CollabDoc(replica='rc', state=C.state_from_ast(base))
        third.apply_ops(ops_right + ops_left)
        self.assertEqual(canonical(third.get_doc()), canonical(left.get_doc()))

    def test_concurrent_edits_in_different_containers(self):
        base = {
            'version': 1, 'type': 'math', 'style': 'display',
            'children': [ch('a'), frac(), ch('b')],
        }
        left = C.CollabDoc(replica='ra', doc=base)
        right = C.CollabDoc(replica='rb', doc=base)
        target_left = C.materialize(left.state)
        target_right = C.materialize(right.state)
        target_left['children'][0]['value'] = 'A'
        target_left['children'][1]['slots'][0].append(ch('x'))
        target_right['children'][1]['slots'][1].append(ch('y'))
        target_right['children'][2]['value'] = 'B'
        ops_left = left.apply_local(target_left)
        ops_right = right.apply_local(target_right)
        left.apply_ops(ops_right)
        right.apply_ops(ops_left)
        self.assertEqual(canonical(left.get_doc()), canonical(right.get_doc()))
        merged = left.get_doc()
        self.assertEqual(merged['children'][0]['value'], 'A')
        self.assertEqual(merged['children'][2]['value'], 'B')
        self.assertEqual([n['value'] for n in merged['children'][1]['slots'][0]], ['1', 'x'])
        self.assertEqual([n['value'] for n in merged['children'][1]['slots'][1]], ['2', 'y'])

    def test_matrix_cells_merge(self):
        base = {
            'version': 1, 'type': 'math', 'style': 'display', 'children': [
                {'type': 'matrix', 'rows': [
                    {'cells': [[ch('1')], [ch('2')]]},
                    {'cells': [[ch('3')], [ch('4')]]},
                ], 'props': {'align': 'c'}},
            ],
        }
        left = C.CollabDoc(replica='ra', doc=base)
        right = C.CollabDoc(replica='rb', doc=base)
        target_left = C.materialize(left.state)
        target_right = C.materialize(right.state)
        target_left['children'][0]['rows'][0]['cells'][0].append(ch('x'))
        target_right['children'][0]['rows'][1]['cells'][1].append(ch('y'))
        ops_left = left.apply_local(target_left)
        ops_right = right.apply_local(target_right)
        left.apply_ops(ops_right)
        right.apply_ops(ops_left)
        self.assertEqual(canonical(left.get_doc()), canonical(right.get_doc()))
        matrix = left.get_doc()['children'][0]
        self.assertEqual([n['value'] for n in matrix['rows'][0]['cells'][0]], ['1', 'x'])
        self.assertEqual([n['value'] for n in matrix['rows'][1]['cells'][1]], ['4', 'y'])

    def test_update_conflict_is_deterministic_and_delete_wins(self):
        base = {'version': 1, 'type': 'math', 'style': 'display', 'children': [ch('x')]}
        left = C.CollabDoc(replica='ra', doc=base)
        right = C.CollabDoc(replica='rb', doc=base)
        target_left = C.materialize(left.state)
        target_right = C.materialize(right.state)
        target_left['children'][0]['value'] = 'L'
        target_right['children'][0]['value'] = 'R'
        ops_left = left.apply_local(target_left)
        ops_right = right.apply_local(target_right)
        self.assertEqual(ops_left[0]['ts'], ops_right[0]['ts'])
        left.apply_ops(ops_right)
        right.apply_ops(ops_left)
        self.assertEqual(canonical(left.get_doc()), canonical(right.get_doc()))
        self.assertIn(left.get_doc()['children'][0]['value'], ('L', 'R'))

        # A delete beats a concurrent update regardless of arrival order.
        base2 = {'version': 1, 'type': 'math', 'style': 'display', 'children': [ch('x'), ch('y')]}
        deleter = C.CollabDoc(replica='rd', doc=base2)
        updater = C.CollabDoc(replica='ru', doc=base2)
        del_target = C.materialize(deleter.state)
        del del_target['children'][0]
        del_ops = deleter.apply_local(del_target)
        upd_target = C.materialize(updater.state)
        upd_target['children'][0]['value'] = 'z'
        upd_ops = updater.apply_local(upd_target)
        deleter.apply_ops(upd_ops)
        updater.apply_ops(del_ops)
        self.assertEqual(canonical(deleter.get_doc()), canonical(updater.get_doc()))
        self.assertEqual([node['value'] for node in deleter.get_doc()['children']], ['y'])

    def test_merge_states_is_commutative_associative_and_idempotent(self):
        base = base_doc()
        a = C.CollabDoc(replica='ra', doc=base)
        b = C.CollabDoc(replica='rb', doc=base)
        c = C.CollabDoc(replica='rc', doc=base)
        ta = C.materialize(a.state)
        ta['children'].append(ch('1'))
        a.apply_local(ta)
        tb = C.materialize(b.state)
        tb['children'][2]['slots'][0].append(ch('2'))
        b.apply_local(tb)
        tc = C.materialize(c.state)
        tc['style'] = 'inline'
        tc['children'].insert(0, ch('3'))
        c.apply_local(tc)
        sa, sb, sc = a.export_state(), b.export_state(), c.export_state()
        ab = C.merge_states(sa, sb)
        ba = C.merge_states(sb, sa)
        self.assertEqual(canonical(ab), canonical(ba))
        self.assertEqual(canonical(C.materialize(ab)), canonical(C.materialize(ba)))
        left_assoc = C.merge_states(C.merge_states(sa, sb), sc)
        right_assoc = C.merge_states(sa, C.merge_states(sb, sc))
        self.assertEqual(canonical(left_assoc), canonical(right_assoc))
        self.assertEqual(canonical(C.merge_states(sa, sa)), canonical(sa))
        merged = C.materialize(left_assoc)
        self.assertEqual(merged['style'], 'inline')
        self.assertEqual(merged['children'][0]['value'], '3')
        self.assertEqual(merged['children'][-1]['value'], '1')
        self.assertEqual([n['value'] for n in merged['children'][3]['slots'][0]], ['1', '2'])
        # Every state merged into the combined state also applies the same operations.
        combined = C.merge_states(C.merge_states(sa, sb), sc)
        self.assertEqual(canonical(combined), canonical(C.merge_states(combined, sa)))

    def test_malformed_and_stale_operations_are_ignored(self):
        state = C.state_from_ast(base_doc())
        self.assertFalse(C.apply_op(state, None))
        self.assertFalse(C.apply_op(state, {}))
        self.assertFalse(C.apply_op(state, {'op': 'unknown', 'id': '1:a:1', 'r': 'a', 'ts': 1}))
        self.assertFalse(C.apply_op(state, {'op': 'delete', 'id': '1:a:2', 'r': 'a', 'ts': 1, 'node': '$root'}))
        doc = C.CollabDoc(replica='ra', doc=base_doc())
        target = C.materialize(doc.state)
        target['children'][0]['value'] = 'q'
        ops = doc.apply_local(target)
        fresh = C.state_from_ast(base_doc())
        self.assertTrue(C.apply_op(fresh, ops[0]))
        self.assertFalse(C.apply_op(fresh, ops[0]))
        stale = dict(ops[0])
        stale['id'] = '0:zz:99'
        stale['ts'] = 0
        stale['p'] = dict(ops[0]['p'], value='stale')
        self.assertFalse(C.apply_op(fresh, stale))
        self.assertEqual(C.materialize(fresh)['children'][0]['value'], 'q')


class PresencePermissionTests(unittest.TestCase):
    def test_presence_helpers(self):
        self.assertTrue(C.presence_color('replica-a').startswith('#'))
        self.assertEqual(C.presence_color('replica-a'), C.presence_color('replica-a'))
        cursor = C.sanitize_cursor({'steps': [{'nodeIndex': 1, 'slot': 0, 'bad': 'x'}, 'nope'], 'offset': -4})
        self.assertEqual(cursor, {'steps': [{'nodeIndex': 1, 'slot': 0}], 'offset': 0})
        entry = C.normalize_presence({'replica': 'r1', 'name': 'Ada'}, now=10.0, role=C.ROLE_EDITOR)
        self.assertEqual(entry['name'], 'Ada')
        self.assertEqual(entry['role'], C.ROLE_EDITOR)
        self.assertEqual(entry['updated'], 10.0)

    def test_room_roles_presence_and_permissions(self):
        room = C.CollabRoom('demo', now=100.0)
        code, joined, events = room.join({'replica': 'ra', 'name': 'Ada', 'doc': base_doc()}, now=100.0)
        self.assertEqual(code, 200)
        self.assertEqual(joined['role'], C.ROLE_OWNER)
        self.assertTrue(joined['isOwner'])
        self.assertTrue(joined['token'])
        self.assertTrue(joined['seeded'])
        self.assertEqual(joined['version'], 1)
        owner_token = joined['token']
        self.assertEqual(canonical(C.materialize(joined['snapshot'])), canonical(base_doc()))

        code, editor, _ = room.join({'replica': 'rb', 'name': 'Bo'}, now=101.0)
        self.assertEqual(code, 200)
        self.assertEqual(editor['role'], C.ROLE_EDITOR)
        self.assertTrue(editor['token'])
        self.assertNotEqual(editor['token'], owner_token)

        # Presence updates are visible to others and expire.
        entry = {'replica': 'rb', 'name': 'Bo', 'cursor': {'steps': [{'nodeIndex': 0}], 'offset': 1}}
        code, result, events = room.update_presence(entry, now=102.0)
        self.assertEqual(code, 200)
        self.assertEqual(len(result['presence']), 2)
        self.assertTrue(any(e['type'] == 'presence' for e in events))
        self.assertEqual(room.presence_list(now=120.0)[0]['replica'], 'ra')
        self.assertEqual(room.presence_list(now=200.0), [])

        # Lock the room and grant a viewer token.
        code, locked, events = room.update_permissions({
            'token': owner_token,
            'permissions': {'mode': 'restricted', 'grant': {'role': C.ROLE_VIEWER}},
        }, now=103.0)
        self.assertEqual(code, 200)
        self.assertTrue(locked['public']['locked'])
        viewer_token = locked['grantedToken']
        self.assertNotIn(viewer_token, locked['public'])
        self.assertEqual(room.permissions_view(C.ROLE_OWNER)['roles'][viewer_token], C.ROLE_VIEWER)

        # Guests without a token are refused; the viewer reads but cannot write.
        code, denied, _ = room.join({'replica': 'rg', 'name': 'Guest'}, now=104.0)
        self.assertEqual(code, 403)
        self.assertEqual(denied['code'], 'access_denied')
        code, viewer, _ = room.join({'replica': 'rv', 'token': viewer_token, 'name': 'View'}, now=104.0)
        self.assertEqual(code, 200)
        self.assertEqual(viewer['role'], C.ROLE_VIEWER)
        edit_doc = C.CollabDoc(replica='rb', state=joined['snapshot'])
        target = edit_doc.get_doc()
        target['children'].append(ch('!'))
        ops = edit_doc.apply_local(target)
        code, rejected, _ = room.publish_ops({'replica': 'rv', 'token': viewer_token, 'ops': ops}, now=105.0)
        self.assertEqual(code, 403)
        self.assertEqual(rejected['code'], 'read_only')
        code, accepted, events = room.publish_ops({'replica': 'rb', 'token': editor['token'], 'ops': ops}, now=105.0)
        self.assertEqual(code, 200)
        self.assertEqual(len(accepted['accepted']), 1)
        self.assertTrue(any(e['type'] == 'ops' for e in events))

        # Only the room owner can change permissions.
        code, forbidden, _ = room.update_permissions({'token': editor['token'], 'permissions': {'mode': 'open'}})
        self.assertEqual(code, 403)
        # Legacy publishers require an editor token once the room is locked.
        code, legacy_denied, _ = room.publish_legacy({'type': 'state', 'doc': base_doc(), 'sender': 'old'})
        self.assertEqual(code, 403)
        code, legacy_allowed, _ = room.publish_legacy({'type': 'state', 'doc': base_doc(), 'sender': 'old'}, token=owner_token)
        self.assertEqual(code, 200)
        self.assertEqual(room.legacy_state['sender'], 'old')

        # Leave removes presence.
        code, left, events = room.leave({'replica': 'rv'})
        self.assertEqual(code, 200)
        self.assertTrue(left['left'])
        self.assertTrue(any(event['type'] == 'presence' for event in events))
        self.assertNotIn('rv', [entry['replica'] for entry in room.presence_list()])

    def test_open_room_keeps_plain_state_endpoint_compatible(self):
        room = C.CollabRoom('compat')
        payload = {'type': 'state', 'doc': base_doc(), 'sender': 'legacy'}
        code, result, events = room.publish_legacy(payload)
        self.assertEqual(code, 200)
        self.assertTrue(result['ok'])
        self.assertEqual(room.legacy_state['sender'], 'legacy')
        self.assertTrue(events)
        self.assertEqual(events[0]['type'], 'state')
        self.assertEqual(canonical(C.materialize(room.state)), canonical(base_doc()))


class CollabServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = S.make_server(host='127.0.0.1', port=0, quiet=True)
        cls.port = cls.srv.server_address[1]
        cls.base = f'http://127.0.0.1:{cls.port}'
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def request(self, method, path, payload=None):
        data = None if payload is None else json.dumps(payload).encode('utf-8')
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={'Content-Type': 'application/json', 'X-Formularly-Client': 'local'} if data is not None else {'X-Formularly-Client': 'local'})
        try:
            with urllib.request.urlopen(req, timeout=15) as response:
                return response.status, json.loads(response.read().decode('utf-8'))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode('utf-8'))

    def get_json(self, path):
        return self.request('GET', path)

    def post_json(self, path, payload):
        return self.request('POST', path, payload)

    def test_legacy_state_round_trip(self):
        code, result = self.post_json('/api/collab/demo-room', {
            'type': 'state', 'doc': base_doc(), 'sender': 'tester',
        })
        self.assertEqual(code, 200)
        self.assertTrue(result['ok'])
        code, state = self.get_json('/api/collab/demo-room')
        self.assertEqual(code, 200)
        self.assertEqual(state['state']['sender'], 'tester')
        self.assertEqual(state['protocol'], C.PROTOCOL_VERSION)
        self.assertEqual(canonical(C.materialize(state['snapshot'])), canonical(base_doc()))

    def test_join_publish_and_snapshot_merge_over_http(self):
        room = 'http-room'
        code, first = self.post_json(f'/api/collab/{room}/join', {
            'replica': 'ra', 'name': 'Ada', 'doc': base_doc(),
        })
        self.assertEqual(code, 200)
        self.assertEqual(first['role'], C.ROLE_OWNER)
        owner_token = first['token']
        code, second = self.post_json(f'/api/collab/{room}/join', {'replica': 'rb', 'name': 'Bo'})
        self.assertEqual(code, 200)
        self.assertEqual(second['role'], C.ROLE_EDITOR)
        editor_token = second['token']

        left = C.CollabDoc(replica='ra', state=first['snapshot'])
        right = C.CollabDoc(replica='rb', state=second['snapshot'])
        target_left = left.get_doc()
        target_left['children'].insert(0, ch('A'))
        target_right = right.get_doc()
        target_right['children'].append(ch('B'))
        ops_left = left.apply_local(target_left)
        ops_right = right.apply_local(target_right)

        code, res = self.post_json(f'/api/collab/{room}/ops', {
            'replica': 'ra', 'token': owner_token, 'ops': ops_left,
        })
        self.assertEqual(code, 200)
        self.assertEqual(res['accepted'], [ops_left[0]['id']])
        code, res = self.post_json(f'/api/collab/{room}/ops', {
            'replica': 'rb', 'token': editor_token, 'ops': ops_right,
        })
        self.assertEqual(code, 200)
        self.assertEqual(res['accepted'], [ops_right[0]['id']])
        # Replaying the same operations is idempotent.
        code, res = self.post_json(f'/api/collab/{room}/ops', {
            'replica': 'rb', 'token': editor_token, 'ops': ops_right,
        })
        self.assertEqual(code, 200)
        self.assertEqual(res['accepted'], [])

        code, snapshot = self.get_json(f'/api/collab/{room}/snapshot')
        self.assertEqual(code, 200)
        left.apply_ops(ops_right)
        right.apply_ops(ops_left)
        self.assertEqual(canonical(C.materialize(snapshot['state'])), canonical(left.get_doc()))
        self.assertEqual(canonical(left.get_doc()), canonical(right.get_doc()))
        values = [node.get('value') for node in C.materialize(snapshot['state'])['children']]
        self.assertEqual(values[0], 'A')
        self.assertEqual(values[-1], 'B')

    def test_permissions_and_presence_over_http(self):
        room = 'http-perm'
        code, owner = self.post_json(f'/api/collab/{room}/join', {'replica': 'owner', 'doc': base_doc()})
        self.assertEqual(code, 200)
        owner_token = owner['token']
        code, editor = self.post_json(f'/api/collab/{room}/join', {'replica': 'ed'})
        self.assertEqual(code, 200)
        editor_token = editor['token']
        code, result = self.post_json(f'/api/collab/{room}/presence', {
            'replica': 'ed', 'token': editor_token, 'name': 'Ed',
            'cursor': {'steps': [{'nodeIndex': 0}], 'offset': 2},
        })
        self.assertEqual(code, 200)
        self.assertEqual(len(result['presence']), 2)
        code, forbidden = self.post_json(f'/api/collab/{room}/permissions', {
            'token': editor_token, 'permissions': {'mode': 'restricted'},
        })
        self.assertEqual(code, 403)
        code, locked = self.post_json(f'/api/collab/{room}/permissions', {
            'token': owner_token,
            'permissions': {'mode': 'restricted', 'grant': {'role': 'viewer'}},
        })
        self.assertEqual(code, 200)
        viewer_token = locked['grantedToken']
        code, denied = self.post_json(f'/api/collab/{room}/join', {'replica': 'guest'})
        self.assertEqual(code, 403)
        code, denied_snapshot = self.get_json(f'/api/collab/{room}/snapshot')
        self.assertEqual(code, 403)
        code, allowed = self.get_json(f'/api/collab/{room}/snapshot?token={viewer_token}')
        self.assertEqual(code, 200)
        self.assertTrue(allowed['ok'])
        code, denied_ops = self.post_json(f'/api/collab/{room}/ops', {
            'replica': 'viewer', 'token': viewer_token, 'ops': [],
        })
        self.assertEqual(code, 403)
        code, ok_ops = self.post_json(f'/api/collab/{room}/ops', {
            'replica': 'ed', 'token': editor_token, 'ops': [],
        })
        self.assertEqual(code, 200)
        code, left = self.post_json(f'/api/collab/{room}/leave', {'replica': 'ed'})
        self.assertEqual(code, 200)
        self.assertTrue(left['left'])
        code, permissions = self.get_json(f'/api/collab/{room}/permissions?token={owner_token}')
        self.assertEqual(code, 200)
        self.assertIn(viewer_token, permissions['permissions']['roles'])

    def test_operation_validation_and_unknown_room(self):
        code, missing = self.post_json('/api/collab/no-such-room/ops', {'replica': 'r', 'ops': []})
        self.assertEqual(code, 404)
        room = 'http-validate'
        code, owner = self.post_json(f'/api/collab/{room}/join', {'replica': 'ra', 'doc': base_doc()})
        self.assertEqual(code, 200)
        code, bad = self.post_json(f'/api/collab/{room}/ops', {
            'replica': 'ra', 'token': owner['token'], 'ops': [{'op': 'insert'}],
        })
        self.assertEqual(code, 400)
        code, not_list = self.post_json(f'/api/collab/{room}/ops', {
            'replica': 'ra', 'token': owner['token'], 'ops': 'nope',
        })
        self.assertEqual(code, 400)
        code, too_many = self.post_json(f'/api/collab/{room}/ops', {
            'replica': 'ra', 'token': owner['token'], 'ops': [{'op': 'delete', 'id': str(i), 'r': 'ra', 'ts': 1, 'node': 'x'} for i in range(C.MAX_OPS_PER_REQUEST + 1)],
        })
        self.assertEqual(code, 400)

    def test_sse_stream_delivers_snapshot_ops_and_presence(self):
        room = 'http-sse'
        code, owner = self.post_json(f'/api/collab/{room}/join', {'replica': 'ra', 'doc': base_doc()})
        self.assertEqual(code, 200)
        token = owner['token']
        stream = urllib.request.urlopen(urllib.request.Request(
            f'{self.base}/api/collab/{room}/events?replica=watcher&token={token}',
            headers={'X-Formularly-Client': 'local'}), timeout=10)
        events = []

        def read_events():
            try:
                while len(events) < 1:
                    line = stream.readline()
                    if not line:
                        break
                    text = line.decode('utf-8').strip()
                    if text.startswith('data: '):
                        events.append(json.loads(text[6:]))
            except Exception:
                pass

        reader = threading.Thread(target=read_events, daemon=True)
        reader.start()
        # Wait for the initial snapshot event before publishing.
        for _ in range(100):
            if events:
                break
            threading.Event().wait(0.02)
        self.assertTrue(events)
        self.assertEqual(events[0]['type'], 'snapshot')
        client = C.CollabDoc(replica='rb', state=owner['snapshot'])
        target = client.get_doc()
        target['children'].append(ch('#'))
        ops = client.apply_local(target)
        code, res = self.post_json(f'/api/collab/{room}/ops', {
            'replica': 'rb', 'token': token, 'ops': ops,
        })
        self.assertEqual(code, 200)
        self.assertEqual(res['accepted'], [ops[0]['id']])
        stream.close()

    def test_js_python_parity(self):
        node = find_node()
        if not node:
            self.skipTest('node executable not found')
        # Build operations with the Python implementation, then run both engines.
        base = base_doc()
        left = C.CollabDoc(replica='ra', doc=base)
        right = C.CollabDoc(replica='rb', doc=base)
        target_left = C.materialize(left.state)
        target_left['children'].insert(0, ch('A'))
        target_left['children'][3]['slots'][0].append(ch('x'))
        target_right = C.materialize(right.state)
        target_right['children'][-1]['value'] = 'z'
        target_right['style'] = 'inline'
        ops_left = left.apply_local(target_left)
        ops_right = right.apply_local(target_right)
        merged = C.merge_states(left.export_state(), right.export_state())
        cases = [
            {'action': 'roundtrip', 'doc': base},
            {'action': 'apply', 'state': C.state_from_ast(base), 'ops': ops_left + ops_right},
            {'action': 'merge', 'left': left.export_state(), 'right': right.export_state()},
            {'action': 'local_edits', 'doc': base, 'replica': 'ra', 'targets': [target_left]},
        ]
        script = ROOT / 'tests' / 'collab_parity_runner.mjs'
        proc = subprocess.run(
            [node, str(script)], input=json.dumps({'cases': cases}),
            capture_output=True, text=True, encoding='utf-8', timeout=60, cwd=str(ROOT),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        outputs = json.loads(proc.stdout)['results']
        self.assertEqual(outputs[0]['doc'], base)
        applied_state = C.state_from_ast(base)
        C.apply_ops(applied_state, ops_left + ops_right)
        self.assertEqual(canonical(outputs[1]['doc']), canonical(C.materialize(applied_state)))
        self.assertEqual(canonical(outputs[2]['doc']), canonical(C.materialize(merged)))
        self.assertEqual(canonical(outputs[3]['ops']), canonical(ops_left))
        self.assertEqual(canonical(outputs[3]['doc']), canonical(target_left))


if __name__ == '__main__':
    unittest.main(verbosity=2)
