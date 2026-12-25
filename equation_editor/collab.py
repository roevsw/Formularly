"""Mergeable collaboration state for Formularly.

The room document is stored as a tree CRDT: every node has a stable id, child
containers keep insertion metadata (left neighbour and Lamport timestamp), and
concurrent insertions are ordered deterministically.  Operations are small
JSON objects (insert, update, delete) that can be applied in any order and
merged across peers without losing edits made in different places.

The module also holds the room-level presence and permission bookkeeping used
by the local server.  It depends only on the standard library.
"""
from __future__ import annotations

import copy
import json
import secrets
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple

PROTOCOL_VERSION = 2

ROLE_OWNER = 'owner'
ROLE_EDITOR = 'editor'
ROLE_VIEWER = 'viewer'
ROLES = (ROLE_OWNER, ROLE_EDITOR, ROLE_VIEWER)

PRESENCE_TTL = 45.0
MAX_OPS_PER_REQUEST = 500
MAX_OP_LOG = 2000
MAX_PRESENCE = 64

SLOT_NODE_TYPES = ('template', 'accent', 'overunder', 'fence', 'arrow', 'box', 'strike')

_PEER_COLORS = (
    '#2563eb', '#dc2626', '#059669', '#d97706',
    '#7c3aed', '#0891b2', '#be185d', '#4d7c0f',
)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _canonical(value: Any) -> str:
    """JSON text with sorted object keys and stable number formatting."""
    if value is None:
        return 'null'
    if value is True:
        return 'true'
    if value is False:
        return 'false'
    if isinstance(value, (int, float)):
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return json.dumps(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return '[' + ','.join(_canonical(item) for item in value) + ']'
    if isinstance(value, dict):
        keys = sorted(value.keys(), key=lambda key: str(key))
        return '{' + ','.join(
            json.dumps(str(key), ensure_ascii=False) + ':' + _canonical(value[key])
            for key in keys
        ) + '}'
    return json.dumps(str(value), ensure_ascii=False)


def _doc_hash(doc: Any) -> str:
    """Short deterministic fingerprint used for seed node ids."""
    raw = _canonical(doc).encode('utf-8')
    value = 5381
    for byte in raw:
        value = ((value * 33) + byte) & 0xFFFFFFFF
    return format(value, '08x')


def _extract_node(node: Any) -> Tuple[Dict[str, Any], List[Tuple[str, List[Any]]]]:
    """Split an AST node into scalar payload and ordered child containers."""
    if not isinstance(node, dict):
        node = {'type': 'char', 'value': str(node if node is not None else '')}
    node_type = str(node.get('type') or 'char')
    payload: Dict[str, Any] = {}
    for key, value in node.items():
        if key in ('children', 'slots', 'rows'):
            continue
        if isinstance(key, str) and key.startswith('$'):
            continue
        payload[key] = copy.deepcopy(value)
    payload['type'] = node_type

    entries: List[Tuple[str, List[Any]]] = []
    if node_type in ('math', 'row'):
        children = node.get('children')
        entries.append(('children', list(children) if isinstance(children, list) else []))
    elif node_type in SLOT_NODE_TYPES:
        slots = node.get('slots')
        slots = slots if isinstance(slots, list) else []
        payload['$slots'] = len(slots)
        for index, slot in enumerate(slots):
            entries.append(('slots/%d' % index, list(slot) if isinstance(slot, list) else []))
    elif node_type == 'matrix':
        rows = node.get('rows')
        rows = rows if isinstance(rows, list) else []
        counts: List[int] = []
        for row_index, row in enumerate(rows):
            cells = row.get('cells') if isinstance(row, dict) else row
            cells = cells if isinstance(cells, list) else []
            counts.append(len(cells))
            for col_index, cell in enumerate(cells):
                entries.append(
                    ('rows/%d/cells/%d' % (row_index, col_index),
                     list(cell) if isinstance(cell, list) else [])
                )
        payload['$rows'] = counts
    elif node_type == 'pile':
        rows = node.get('rows')
        rows = rows if isinstance(rows, list) else []
        counts = []
        for row_index, row in enumerate(rows):
            cells = list(row) if isinstance(row, list) else []
            counts.append(len(cells))
            entries.append(('rows/%d' % row_index, cells))
        payload['$rows'] = counts
    return payload, entries


def _schema_keys(payload: Dict[str, Any]) -> List[str]:
    """Container keys for a node payload, in a stable order."""
    node_type = payload.get('type')
    if node_type in ('math', 'row'):
        return ['children']
    if node_type in SLOT_NODE_TYPES:
        try:
            count = int(payload.get('$slots') or 0)
        except (TypeError, ValueError):
            count = 0
        return ['slots/%d' % index for index in range(max(0, count))]
    if node_type == 'matrix':
        keys: List[str] = []
        rows = payload.get('$rows')
        if isinstance(rows, list):
            for row_index, count in enumerate(rows):
                try:
                    total = int(count)
                except (TypeError, ValueError):
                    total = 0
                for col_index in range(max(0, total)):
                    keys.append('rows/%d/cells/%d' % (row_index, col_index))
        return keys
    if node_type == 'pile':
        keys = []
        rows = payload.get('$rows')
        if isinstance(rows, list):
            for row_index in range(len(rows)):
                keys.append('rows/%d' % row_index)
        return keys
    return []


def _children_for_key(node: Any, local_key: str) -> List[Any]:
    if not isinstance(node, dict):
        return []
    if local_key == 'children':
        children = node.get('children')
        return list(children) if isinstance(children, list) else []
    if local_key.startswith('slots/'):
        try:
            index = int(local_key.split('/', 1)[1])
        except (IndexError, ValueError):
            return []
        slots = node.get('slots')
        if isinstance(slots, list) and 0 <= index < len(slots):
            slot = slots[index]
            return list(slot) if isinstance(slot, list) else []
        return []
    if local_key.startswith('rows/'):
        parts = local_key.split('/')
        try:
            row_index = int(parts[1])
        except (IndexError, ValueError):
            return []
        rows = node.get('rows')
        if not isinstance(rows, list) or not (0 <= row_index < len(rows)):
            return []
        row = rows[row_index]
        if len(parts) == 2:
            return list(row) if isinstance(row, list) else []
        if len(parts) == 4 and parts[2] == 'cells':
            try:
                col_index = int(parts[3])
            except ValueError:
                return []
            cells = row.get('cells') if isinstance(row, dict) else None
            if isinstance(cells, list) and 0 <= col_index < len(cells):
                cell = cells[col_index]
                return list(cell) if isinstance(cell, list) else []
    return []


def _normalize_root(doc: Any) -> Dict[str, Any]:
    if isinstance(doc, list):
        return {'version': 1, 'type': 'math', 'style': 'display',
                'children': copy.deepcopy(doc)}
    if isinstance(doc, dict):
        node_type = doc.get('type')
        if node_type == 'math':
            out: Dict[str, Any] = {
                'version': 1,
                'type': 'math',
                'style': 'inline' if doc.get('style') == 'inline' else 'display',
                'children': copy.deepcopy(doc.get('children'))
                if isinstance(doc.get('children'), list) else [],
            }
            if isinstance(doc.get('metadata'), dict):
                out['metadata'] = copy.deepcopy(doc['metadata'])
            return out
        if node_type == 'row' and isinstance(doc.get('children'), list):
            return {'version': 1, 'type': 'math', 'style': 'display',
                    'children': copy.deepcopy(doc['children'])}
        return {'version': 1, 'type': 'math', 'style': 'display',
                'children': [copy.deepcopy(doc)]}
    return {'version': 1, 'type': 'math', 'style': 'display', 'children': []}


# ---------------------------------------------------------------------------
# Tree CRDT state
# ---------------------------------------------------------------------------

def empty_state() -> Dict[str, Any]:
    return {
        'v': 1,
        'clock': 0,
        'nodes': {
            '$root': {
                'p': {'version': 1, 'type': 'math', 'style': 'display'},
                'v': [0, '', '$root'],
            }
        },
        'containers': {'$root#children': {}},
        'deleted': [],
    }


def _version_key(version: Any) -> Tuple[int, str, str]:
    if not isinstance(version, (list, tuple)) or len(version) < 3:
        return (0, '', '')
    try:
        stamp = int(version[0])
    except (TypeError, ValueError):
        stamp = 0
    return (stamp, str(version[1]), str(version[2]))


def state_from_ast(doc: Any, replica: str = 'seed') -> Dict[str, Any]:
    """Build a CRDT state from a complete equation document."""
    root = _normalize_root(doc)
    state = empty_state()
    replica = str(replica or 'seed')
    prefix = 'seed%s' % _doc_hash(root)
    root_payload, _ = _extract_node(root)
    state['nodes']['$root'] = {'p': root_payload, 'v': [0, replica, '$root']}
    state['containers'] = {'$root#children': {}}
    counter = [0]

    def add_node(node: Any, container: str, left: Optional[str]) -> str:
        counter[0] += 1
        node_id = '%s:%d' % (prefix, counter[0])
        payload, entries = _extract_node(node)
        state['nodes'][node_id] = {'p': payload, 'v': [0, replica, node_id]}
        state['containers'].setdefault(container, {})[node_id] = {
            'left': left, 'ts': 0, 'r': replica,
        }
        for local_key, children in entries:
            child_container = '%s#%s' % (node_id, local_key)
            state['containers'].setdefault(child_container, {})
            previous: Optional[str] = None
            for child in children:
                previous = add_node(child, child_container, previous)
        return node_id

    root_children = _children_for_key(root, 'children')
    previous = None
    for child in root_children:
        previous = add_node(child, '$root#children', previous)
    return state


def _ordered_ids(state: Dict[str, Any], container: str) -> List[str]:
    elements = (state.get('containers') or {}).get(container) or {}
    if not isinstance(elements, dict) or not elements:
        return []
    deleted = set(state.get('deleted') or [])
    nodes = state.get('nodes') or {}
    children: Dict[Optional[str], List[str]] = {}
    for element_id, meta in elements.items():
        left = meta.get('left') if isinstance(meta, dict) else None
        if left not in elements:
            left = None
        children.setdefault(left, []).append(element_id)
    for siblings in children.values():
        siblings.sort(
            key=lambda element_id: (
                int((elements.get(element_id) or {}).get('ts') or 0),
                str((elements.get(element_id) or {}).get('r') or ''),
                element_id,
            ),
            reverse=True,
        )
    ordered: List[str] = []
    seen = set()

    def visit(element_id: str) -> None:
        if element_id in seen:
            return
        seen.add(element_id)
        if element_id not in deleted and element_id in nodes:
            ordered.append(element_id)
        for child in children.get(element_id, []):
            visit(child)

    for element_id in children.get(None, []):
        visit(element_id)
    return ordered


def _materialize_node(state: Dict[str, Any], node_id: str) -> Optional[Dict[str, Any]]:
    nodes = state.get('nodes') or {}
    record = nodes.get(node_id)
    if not isinstance(record, dict):
        return None
    payload = record.get('p') or {}
    out: Dict[str, Any] = {
        key: copy.deepcopy(value)
        for key, value in payload.items()
        if not (isinstance(key, str) and key.startswith('$'))
    }
    node_type = out.get('type') or payload.get('type')
    if node_type in ('math', 'row'):
        out['children'] = [
            child for child in (
                _materialize_node(state, child_id)
                for child_id in _ordered_ids(state, '%s#children' % node_id)
            ) if child is not None
        ]
    elif node_type in SLOT_NODE_TYPES:
        try:
            slot_count = int(payload.get('$slots') or 0)
        except (TypeError, ValueError):
            slot_count = 0
        slots: List[List[Any]] = []
        for index in range(max(0, slot_count)):
            slots.append([
                child for child in (
                    _materialize_node(state, child_id)
                    for child_id in _ordered_ids(state, '%s#slots/%d' % (node_id, index))
                ) if child is not None
            ])
        out['slots'] = slots
    elif node_type == 'matrix':
        rows: List[Dict[str, Any]] = []
        counts = payload.get('$rows')
        if isinstance(counts, list):
            for row_index, count in enumerate(counts):
                try:
                    total = int(count)
                except (TypeError, ValueError):
                    total = 0
                cells: List[List[Any]] = []
                for col_index in range(max(0, total)):
                    cells.append([
                        child for child in (
                            _materialize_node(state, child_id)
                            for child_id in _ordered_ids(
                                state, '%s#rows/%d/cells/%d' % (node_id, row_index, col_index)
                            )
                        ) if child is not None
                    ])
                rows.append({'cells': cells})
        out['rows'] = rows
    elif node_type == 'pile':
        rows = []
        counts = payload.get('$rows')
        if isinstance(counts, list):
            for row_index in range(len(counts)):
                rows.append([
                    child for child in (
                        _materialize_node(state, child_id)
                        for child_id in _ordered_ids(state, '%s#rows/%d' % (node_id, row_index))
                    ) if child is not None
                ])
        out['rows'] = rows
    return out


def materialize(state: Dict[str, Any]) -> Dict[str, Any]:
    """Rebuild the visible equation document from a CRDT state."""
    doc = _materialize_node(state, '$root')
    if doc is None:
        return _normalize_root([])
    return doc


def _register_tree(state: Dict[str, Any], tree: Dict[str, Any], container: str,
                   left: Optional[str], stamp: int, replica: str) -> None:
    node_id = tree.get('id')
    if not isinstance(node_id, str) or not node_id:
        return
    nodes = state.setdefault('nodes', {})
    deleted = set(state.get('deleted') or [])
    if node_id in nodes or node_id in deleted:
        return
    payload = tree.get('p')
    nodes[node_id] = {
        'p': copy.deepcopy(payload) if isinstance(payload, dict) else {'type': 'char', 'value': '?'},
        'v': [stamp, replica, node_id],
    }
    containers = state.setdefault('containers', {})
    containers.setdefault(container, {})[node_id] = {
        'left': left, 'ts': stamp, 'r': replica,
    }
    children = tree.get('ch')
    if isinstance(children, dict):
        for local_key in sorted(children.keys()):
            child_list = children.get(local_key)
            if not isinstance(child_list, list):
                continue
            child_container = '%s#%s' % (node_id, local_key)
            containers.setdefault(child_container, {})
            previous: Optional[str] = None
            for child in child_list:
                if not isinstance(child, dict):
                    continue
                _register_tree(state, child, child_container, previous, stamp, replica)
                child_id = child.get('id')
                if isinstance(child_id, str) and child_id in containers[child_container]:
                    previous = child_id
                elif isinstance(child_id, str):
                    previous = child_id


def apply_op(state: Dict[str, Any], op: Any) -> bool:
    """Apply one operation; returns True when the visible state may change."""
    if not isinstance(op, dict):
        return False
    op_type = op.get('op')
    op_id = op.get('id')
    replica = op.get('r')
    if not isinstance(op_id, str) or not isinstance(replica, str):
        return False
    try:
        stamp = int(op.get('ts'))
    except (TypeError, ValueError):
        return False
    if stamp > int(state.get('clock') or 0):
        state['clock'] = stamp

    if op_type == 'insert':
        tree = op.get('tree')
        container = op.get('c')
        if not isinstance(tree, dict) or not isinstance(container, str):
            return False
        node_id = tree.get('id')
        if not isinstance(node_id, str) or not node_id:
            return False
        nodes = state.setdefault('nodes', {})
        deleted = set(state.get('deleted') or [])
        if node_id in nodes or node_id in deleted:
            return False
        _register_tree(state, tree, container, op.get('left'), stamp, replica)
        return node_id in state.get('nodes', {})
    if op_type == 'update':
        node_id = op.get('node')
        payload = op.get('p')
        if not isinstance(node_id, str) or not isinstance(payload, dict):
            return False
        nodes = state.get('nodes') or {}
        record = nodes.get(node_id)
        if not isinstance(record, dict):
            return False
        if node_id != '$root' and node_id in set(state.get('deleted') or []):
            return False
        version = [stamp, replica, op_id]
        if _version_key(version) <= _version_key(record.get('v')):
            return False
        old_payload = record.get('p') or {}
        if _schema_keys(old_payload) != _schema_keys(payload):
            return False
        nodes[node_id] = {'p': copy.deepcopy(payload), 'v': version}
        return True
    if op_type == 'delete':
        node_id = op.get('node')
        if not isinstance(node_id, str) or not node_id or node_id == '$root':
            return False
        deleted = set(state.get('deleted') or [])
        if node_id in deleted:
            return False
        deleted.add(node_id)
        state['deleted'] = sorted(deleted)
        return True
    return False


def apply_ops(state: Dict[str, Any], ops: Iterable[Any]) -> List[Dict[str, Any]]:
    applied: List[Dict[str, Any]] = []
    for op in ops or []:
        if apply_op(state, op):
            applied.append(op)
        elif isinstance(op, dict):
            try:
                stamp = int(op.get('ts'))
            except (TypeError, ValueError):
                stamp = 0
            if stamp > int(state.get('clock') or 0):
                state['clock'] = stamp
    return applied


def merge_states(left: Dict[str, Any], right: Dict[str, Any]) -> Dict[str, Any]:
    """Join two CRDT states; commutative, associative and idempotent."""
    result = copy.deepcopy(left or empty_state())
    other = copy.deepcopy(right or empty_state())
    result.setdefault('v', 1)
    result['clock'] = max(int(result.get('clock') or 0), int(other.get('clock') or 0))
    nodes = result.setdefault('nodes', {})
    for node_id, record in (other.get('nodes') or {}).items():
        if not isinstance(record, dict):
            continue
        current = nodes.get(node_id)
        if not isinstance(current, dict):
            nodes[node_id] = record
            continue
        new_key = _version_key(record.get('v'))
        old_key = _version_key(current.get('v'))
        if new_key > old_key:
            nodes[node_id] = record
        elif new_key == old_key and record != current:
            if _canonical(record) > _canonical(current):
                nodes[node_id] = record
    containers = result.setdefault('containers', {})
    for container_key, elements in (other.get('containers') or {}).items():
        target = containers.setdefault(container_key, {})
        if not isinstance(elements, dict):
            continue
        for element_id, meta in elements.items():
            if element_id not in target:
                target[element_id] = meta
            elif target[element_id] != meta:
                if _canonical(meta) < _canonical(target[element_id]):
                    target[element_id] = meta
    result['deleted'] = sorted(set(result.get('deleted') or []) | set(other.get('deleted') or []))
    return result


# ---------------------------------------------------------------------------
# CollabDoc: local document handle with diffing
# ---------------------------------------------------------------------------

class CollabDoc:
    """A replica's CRDT document with local diffing and remote application."""

    def __init__(self, replica: str = 'local', doc: Any = None,
                 state: Optional[Dict[str, Any]] = None):
        self.replica = str(replica or 'local')
        self.clock = 0
        self.seq = 0
        self._collected: Optional[List[Dict[str, Any]]] = None
        if state is not None:
            self.state = copy.deepcopy(state)
            self.clock = int(self.state.get('clock') or 0)
        elif doc is not None:
            self.state = state_from_ast(doc, replica=self.replica)
        else:
            self.state = empty_state()

    def get_doc(self) -> Dict[str, Any]:
        return materialize(self.state)

    def export_state(self) -> Dict[str, Any]:
        return copy.deepcopy(self.state)

    def replace_state(self, state: Dict[str, Any]) -> None:
        if isinstance(state, dict):
            self.state = copy.deepcopy(state)
            self.clock = max(self.clock, int(self.state.get('clock') or 0))

    def replace_from_doc(self, doc: Any) -> None:
        self.state = state_from_ast(doc, replica=self.replica)
        self.clock = max(self.clock, int(self.state.get('clock') or 0))

    def merge_state(self, state: Dict[str, Any]) -> None:
        self.state = merge_states(self.state, state)
        self.clock = max(self.clock, int(self.state.get('clock') or 0))

    def apply_ops(self, ops: Iterable[Any]) -> List[Dict[str, Any]]:
        applied = apply_ops(self.state, ops)
        self.clock = max(self.clock, int(self.state.get('clock') or 0))
        return applied

    def _next_stamp(self) -> int:
        self.clock = max(self.clock, int(self.state.get('clock') or 0)) + 1
        return self.clock

    def _next_id(self, stamp: int) -> str:
        self.seq += 1
        return '%d:%s:%d' % (stamp, self.replica, self.seq)

    def _emit(self, op: Dict[str, Any]) -> None:
        apply_op(self.state, op)
        self.clock = max(self.clock, int(op.get('ts') or 0))
        if self._collected is not None:
            self._collected.append(op)

    def _build_tree(self, node: Any, op_id: str) -> Dict[str, Any]:
        counter = [0]

        def build(ast_node: Any, node_id: str) -> Dict[str, Any]:
            payload, entries = _extract_node(ast_node)
            children: Dict[str, List[Any]] = {}
            for local_key, child_nodes in entries:
                if not child_nodes:
                    continue
                items: List[Any] = []
                for child in child_nodes:
                    counter[0] += 1
                    child_id = '%s.%d' % (op_id, counter[0])
                    items.append(build(child, child_id))
                children[local_key] = items
            tree: Dict[str, Any] = {'id': node_id, 'p': payload}
            if children:
                tree['ch'] = children
            return tree

        return build(node, op_id)

    def _insert_op(self, container: str, left: Optional[str], node: Any) -> Dict[str, Any]:
        stamp = self._next_stamp()
        op_id = self._next_id(stamp)
        op = {
            'op': 'insert',
            'id': op_id,
            'r': self.replica,
            'ts': stamp,
            'c': container,
            'left': left,
            'tree': self._build_tree(node, op_id),
        }
        self._emit(op)
        return op

    def _update_op(self, node_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        stamp = self._next_stamp()
        op = {
            'op': 'update',
            'id': self._next_id(stamp),
            'r': self.replica,
            'ts': stamp,
            'node': node_id,
            'p': payload,
        }
        self._emit(op)
        return op

    def _delete_op(self, node_id: str) -> Dict[str, Any]:
        stamp = self._next_stamp()
        op = {
            'op': 'delete',
            'id': self._next_id(stamp),
            'r': self.replica,
            'ts': stamp,
            'node': node_id,
        }
        self._emit(op)
        return op

    def _diff_container(self, container: str, old_ids: List[str],
                        old_children: List[Any], new_children: List[Any]) -> None:
        old_len = len(old_children)
        new_len = len(new_children)
        if old_len == new_len:
            # Same number of children: each position is the same node, possibly edited.
            for index in range(old_len):
                if _canonical(old_children[index]) == _canonical(new_children[index]):
                    continue
                parent_left = old_ids[index - 1] if index > 0 and index - 1 < len(old_ids) else None
                if index < len(old_ids):
                    self._diff_node(old_ids[index], old_children[index], new_children[index],
                                    container, parent_left)
                else:
                    self._insert_op(container, parent_left, new_children[index])
            return
        limit = min(old_len, new_len)
        prefix = 0
        while prefix < limit and _canonical(old_children[prefix]) == _canonical(new_children[prefix]):
            prefix += 1
        suffix = 0
        while (suffix < (limit - prefix)
               and _canonical(old_children[old_len - 1 - suffix])
               == _canonical(new_children[new_len - 1 - suffix])):
            suffix += 1
        # Delete the changed portion of the old sequence.
        for index in range(prefix, old_len - suffix):
            if index < len(old_ids) and old_ids[index] != '$root':
                self._delete_op(old_ids[index])
        # Insert the changed portion of the new sequence after the common prefix.
        left = old_ids[prefix - 1] if prefix > 0 and prefix - 1 < len(old_ids) else None
        for index in range(prefix, new_len - suffix):
            op = self._insert_op(container, left, new_children[index])
            left = op['id']
        # Recurse into unchanged children to pick up edits inside their containers.
        for index in range(prefix):
            self._diff_node(old_ids[index], old_children[index], new_children[index],
                            container, old_ids[index - 1] if index > 0 else None)
        for offset in range(suffix):
            old_index = old_len - suffix + offset
            new_index = new_len - suffix + offset
            if old_index < len(old_ids):
                self._diff_node(
                    old_ids[old_index], old_children[old_index], new_children[new_index],
                    container, old_ids[old_index - 1] if old_index > 0 else None,
                )

    def _diff_node(self, node_id: str, old_node: Any, new_node: Any,
                   parent_container: Optional[str] = None,
                   left_id: Optional[str] = None) -> None:
        if _canonical(old_node) == _canonical(new_node):
            return
        old_payload, _ = _extract_node(old_node)
        new_payload, _ = _extract_node(new_node)
        old_schema = _schema_keys(old_payload)
        new_schema = _schema_keys(new_payload)
        if old_schema == new_schema and node_id != '$root':
            if old_payload != new_payload:
                self._update_op(node_id, new_payload)
            for local_key in new_schema:
                child_container = '%s#%s' % (node_id, local_key)
                old_ids = _ordered_ids(self.state, child_container)
                old_children = _children_for_key(old_node, local_key)
                new_children = _children_for_key(new_node, local_key)
                if len(old_ids) != len(old_children):
                    # Defensive fallback: replace the whole container contents.
                    for element_id in old_ids:
                        self._delete_op(element_id)
                    left = None
                    for child in new_children:
                        op = self._insert_op(child_container, left, child)
                        left = op['id']
                    continue
                self._diff_container(child_container, old_ids, old_children, new_children)
            return
        if node_id == '$root':
            # Root schema is always the children container; update payload and diff.
            if old_payload != new_payload:
                self._update_op('$root', new_payload)
            old_ids = _ordered_ids(self.state, '$root#children')
            old_children = _children_for_key(old_node, 'children')
            new_children = _children_for_key(new_node, 'children')
            if len(old_ids) == len(old_children):
                self._diff_container('$root#children', old_ids, old_children, new_children)
            return
        # Node payload schema changed: remove the old node and insert the new subtree.
        if parent_container is None:
            return
        self._delete_op(node_id)
        self._insert_op(parent_container, left_id, new_node)

    def apply_local(self, new_doc: Any) -> List[Dict[str, Any]]:
        """Diff the visible document against new_doc and apply local operations."""
        target = _normalize_root(new_doc)
        self._collected = []
        old_doc = materialize(self.state)
        try:
            self._diff_node('$root', old_doc, target)
        finally:
            collected = self._collected
            self._collected = None
        return collected


# ---------------------------------------------------------------------------
# Presence and permissions
# ---------------------------------------------------------------------------

def presence_color(replica: str) -> str:
    total = sum(ord(ch) for ch in str(replica or ''))
    return _PEER_COLORS[total % len(_PEER_COLORS)]


def sanitize_cursor(cursor: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(cursor, dict):
        return None
    raw_steps = cursor.get('steps')
    steps: List[Dict[str, int]] = []
    if isinstance(raw_steps, list):
        for item in raw_steps[:32]:
            if not isinstance(item, dict):
                continue
            step: Dict[str, int] = {}
            for key in ('nodeIndex', 'slot', 'row', 'col'):
                value = item.get(key)
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    continue
                step[key] = int(value)
            steps.append(step)
    offset = cursor.get('offset', 0)
    if isinstance(offset, bool) or not isinstance(offset, (int, float)):
        offset = 0
    return {'steps': steps, 'offset': max(0, int(offset))}


def normalize_presence(payload: Dict[str, Any], now: Optional[float] = None,
                       role: Optional[str] = None) -> Dict[str, Any]:
    replica = str(payload.get('replica') or '').strip()
    name = str(payload.get('name') or 'Guest').strip()[:40] or 'Guest'
    color = str(payload.get('color') or '').strip()[:20]
    if not color.startswith('#'):
        color = presence_color(replica)
    entry: Dict[str, Any] = {
        'replica': replica,
        'name': name,
        'color': color,
        'cursor': sanitize_cursor(payload.get('cursor')),
        'updated': float(now if now is not None else time.time()),
    }
    if role in ROLES:
        entry['role'] = role
    return entry


def default_permissions() -> Dict[str, Any]:
    return {'mode': 'open', 'roles': {}, 'owner': None, 'allowGuests': False}


def can_edit_role(role: Optional[str]) -> bool:
    return role in (ROLE_OWNER, ROLE_EDITOR)


def can_read_role(role: Optional[str]) -> bool:
    return role in ROLES


def _new_token() -> str:
    return secrets.token_urlsafe(12)


def public_permissions(permissions: Dict[str, Any]) -> Dict[str, Any]:
    roles = permissions.get('roles') or {}
    return {
        'mode': permissions.get('mode') or 'open',
        'locked': permissions.get('mode') == 'restricted',
        'allowGuests': bool(permissions.get('allowGuests')),
        'roleCount': len(roles),
        'hasOwner': bool(permissions.get('owner') or roles),
    }


# ---------------------------------------------------------------------------
# Room state used by the HTTP server
# ---------------------------------------------------------------------------

class CollabRoom:
    """Authoritative room state: CRDT document, presence and permissions."""

    def __init__(self, room_id: str, now: Optional[float] = None):
        self.id = str(room_id)
        self.state = empty_state()
        self.version = 0
        self.ops: List[Dict[str, Any]] = []
        self.seen_ops = set()
        self.presence: Dict[str, Dict[str, Any]] = {}
        self.presence_version = 0
        self.permissions = default_permissions()
        self.legacy_state: Any = None
        self.subscribers: List[Any] = []
        self.created = float(now if now is not None else time.time())
        self.updated = self.created

    # -- permissions ------------------------------------------------------
    @property
    def restricted(self) -> bool:
        return self.permissions.get('mode') == 'restricted'

    def role_for_token(self, token: Any) -> Optional[str]:
        if not token:
            return None
        roles = self.permissions.get('roles') or {}
        if token in roles and roles[token] in ROLES:
            return roles[token]
        if token == self.permissions.get('owner'):
            return ROLE_OWNER
        return None

    def resolve_read_role(self, payload: Optional[Dict[str, Any]] = None) -> Optional[str]:
        payload = payload or {}
        role = self.role_for_token(payload.get('token'))
        if role:
            return role
        if not self.restricted:
            return ROLE_VIEWER
        if self.permissions.get('allowGuests'):
            return ROLE_VIEWER
        return None

    def resolve_write_role(self, payload: Optional[Dict[str, Any]] = None) -> Optional[str]:
        payload = payload or {}
        role = self.role_for_token(payload.get('token'))
        if role:
            return role
        if not self.restricted:
            requested = payload.get('role')
            if requested in (ROLE_VIEWER, ROLE_EDITOR):
                return requested
            return ROLE_EDITOR
        return None

    def permissions_view(self, role: Optional[str] = None) -> Dict[str, Any]:
        view = public_permissions(self.permissions)
        if role == ROLE_OWNER:
            view['roles'] = dict(self.permissions.get('roles') or {})
            view['owner'] = self.permissions.get('owner')
        return view

    # -- presence ---------------------------------------------------------
    def prune_presence(self, now: Optional[float] = None, ttl: float = PRESENCE_TTL) -> bool:
        current = float(now if now is not None else time.time())
        stale = [
            replica for replica, entry in self.presence.items()
            if current - float(entry.get('updated') or 0) > ttl
        ]
        for replica in stale:
            self.presence.pop(replica, None)
        if stale:
            self.presence_version += 1
        return bool(stale)

    def presence_list(self, now: Optional[float] = None) -> List[Dict[str, Any]]:
        self.prune_presence(now)
        return [copy.deepcopy(entry) for entry in self.presence.values()]

    def _presence_event(self, sender: Optional[str] = None,
                        now: Optional[float] = None) -> Dict[str, Any]:
        return {
            'type': 'presence',
            'presence': self.presence_list(now),
            'version': self.presence_version,
            'sender': sender,
        }

    # -- snapshots and events --------------------------------------------
    def snapshot_payload(self, role: Optional[str] = None,
                         now: Optional[float] = None) -> Dict[str, Any]:
        state = copy.deepcopy(self.state)
        return {
            'ok': True,
            'room': self.id,
            'version': self.version,
            'state': state,
            'snapshot': copy.deepcopy(state),
            'presence': self.presence_list(now),
            'permissions': self.permissions_view(role),
            'protocol': PROTOCOL_VERSION,
        }

    def initial_events(self) -> List[Dict[str, Any]]:
        events: List[Dict[str, Any]] = []
        if self.version > 0:
            events.append({
                'type': 'snapshot',
                'state': copy.deepcopy(self.state),
                'version': self.version,
                'presence': self.presence_list(),
                'permissions': self.permissions_view(),
            })
        elif self.presence:
            events.append(self._presence_event())
        if isinstance(self.legacy_state, dict):
            legacy = copy.deepcopy(self.legacy_state)
            if 'type' not in legacy:
                legacy['type'] = 'state'
            events.append(legacy)
        return events

    def _record_op(self, op: Dict[str, Any]) -> None:
        self.ops.append(copy.deepcopy(op))
        if len(self.ops) > MAX_OP_LOG:
            self.ops = self.ops[-MAX_OP_LOG:]

    # -- room operations --------------------------------------------------
    def join(self, payload: Dict[str, Any], now: Optional[float] = None) -> Tuple[int, Dict[str, Any], List[Dict[str, Any]]]:
        now = float(now if now is not None else time.time())
        replica = str(payload.get('replica') or '').strip()
        if not replica:
            return 400, {'ok': False, 'error': 'Missing replica'}, []
        if len(self.presence) >= MAX_PRESENCE and replica not in self.presence:
            self.prune_presence(now)
        self.prune_presence(now)

        roles = self.permissions.setdefault('roles', {})
        owner = self.permissions.get('owner')
        supplied_token = payload.get('token')
        token = supplied_token if isinstance(supplied_token, str) and supplied_token else None

        events: List[Dict[str, Any]] = []
        if not owner and not roles:
            # First visitor owns the room.
            if not token:
                token = _new_token()
            self.permissions['owner'] = token
            roles[token] = ROLE_OWNER
            role = ROLE_OWNER
        else:
            role = self.role_for_token(token)
            if role is None:
                if not self.restricted:
                    requested = payload.get('role')
                    role = requested if requested in (ROLE_VIEWER, ROLE_EDITOR) else ROLE_EDITOR
                    if not token:
                        token = _new_token()
                    roles[token] = role
                elif self.permissions.get('allowGuests'):
                    role = ROLE_VIEWER
                    if not token:
                        token = _new_token()
                    roles[token] = role
                else:
                    return 403, {'ok': False, 'error': 'Room access denied', 'code': 'access_denied'}, []

        doc = payload.get('doc')
        seeded = False
        if self.version == 0 and self.legacy_state is None and doc is not None and can_edit_role(role):
            self.state = state_from_ast(doc, replica=replica)
            self.version = 1
            self.updated = now
            seeded = True
            events.append({
                'type': 'snapshot',
                'state': copy.deepcopy(self.state),
                'version': self.version,
                'presence': [],
                'permissions': self.permissions_view(),
            })

        entry = normalize_presence(payload, now, role)
        entry['replica'] = replica
        self.presence[replica] = entry
        self.presence_version += 1
        events.append(self._presence_event(replica, now))

        response = self.snapshot_payload(role, now)
        response.update({
            'role': role,
            'token': token,
            'isOwner': role == ROLE_OWNER,
            'seeded': seeded,
        })
        return 200, response, events

    def publish_ops(self, payload: Dict[str, Any], now: Optional[float] = None) -> Tuple[int, Dict[str, Any], List[Dict[str, Any]]]:
        now = float(now if now is not None else time.time())
        replica = str(payload.get('replica') or '').strip()
        if not replica:
            return 400, {'ok': False, 'error': 'Missing replica'}, []
        role = self.resolve_write_role(payload)
        if role is None:
            return 403, {'ok': False, 'error': 'Room access denied', 'code': 'access_denied'}, []
        if not can_edit_role(role):
            return 403, {'ok': False, 'error': 'View-only access', 'code': 'read_only'}, []
        ops = payload.get('ops')
        if not isinstance(ops, list):
            return 400, {'ok': False, 'error': "Missing 'ops' list"}, []
        if len(ops) > MAX_OPS_PER_REQUEST:
            return 400, {'ok': False, 'error': 'Too many operations in one request'}, []
        applied: List[Dict[str, Any]] = []
        for op in ops:
            if not isinstance(op, dict):
                return 400, {'ok': False, 'error': 'Invalid operation'}, []
            op_id = op.get('id')
            if not isinstance(op_id, str) or not isinstance(op.get('r'), str) or op.get('op') not in ('insert', 'update', 'delete'):
                return 400, {'ok': False, 'error': 'Invalid operation'}, []
            if op_id in self.seen_ops:
                continue
            self.seen_ops.add(op_id)
            if apply_op(self.state, op):
                applied.append(op)
                self._record_op(op)
        events: List[Dict[str, Any]] = []
        if applied:
            self.version += 1
            self.updated = now
            self.prune_presence(now)
            events.append({
                'type': 'ops',
                'ops': copy.deepcopy(applied),
                'version': self.version,
                'sender': replica,
            })
        response = {
            'ok': True,
            'room': self.id,
            'version': self.version,
            'accepted': [op.get('id') for op in applied],
            'role': role,
        }
        return 200, response, events

    def update_presence(self, payload: Dict[str, Any], now: Optional[float] = None) -> Tuple[int, Dict[str, Any], List[Dict[str, Any]]]:
        now = float(now if now is not None else time.time())
        replica = str(payload.get('replica') or '').strip()
        if not replica:
            return 400, {'ok': False, 'error': 'Missing replica'}, []
        role = self.resolve_read_role(payload)
        if role is None:
            return 403, {'ok': False, 'error': 'Room access denied', 'code': 'access_denied'}, []
        entry = normalize_presence(payload, now, role)
        entry['replica'] = replica
        self.presence[replica] = entry
        self.presence_version += 1
        self.prune_presence(now)
        event = self._presence_event(replica, now)
        return 200, {'ok': True, 'room': self.id, 'presence': self.presence_list(now)}, [event]

    def leave(self, payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any], List[Dict[str, Any]]]:
        replica = str(payload.get('replica') or '').strip()
        if not replica:
            return 400, {'ok': False, 'error': 'Missing replica'}, []
        removed = self.presence.pop(replica, None) is not None
        events: List[Dict[str, Any]] = []
        if removed:
            self.presence_version += 1
            events.append(self._presence_event(replica))
        return 200, {'ok': True, 'room': self.id, 'left': removed}, events

    def update_permissions(self, payload: Dict[str, Any], now: Optional[float] = None) -> Tuple[int, Dict[str, Any], List[Dict[str, Any]]]:
        now = float(now if now is not None else time.time())
        token = payload.get('token')
        role = self.role_for_token(token)
        if role != ROLE_OWNER:
            return 403, {'ok': False, 'error': 'Only the room owner can change permissions', 'code': 'forbidden'}, []
        updates = payload.get('permissions')
        if not isinstance(updates, dict):
            updates = payload
        permissions = self.permissions
        roles = permissions.setdefault('roles', {})
        granted: Optional[str] = None
        grant = updates.get('grant')
        if isinstance(grant, dict):
            granted_role = grant.get('role')
            if granted_role not in (ROLE_VIEWER, ROLE_EDITOR, ROLE_OWNER):
                return 400, {'ok': False, 'error': 'Invalid role'}, []
            granted = grant.get('token') or _new_token()
            roles[str(granted)] = granted_role
        if isinstance(updates.get('roles'), dict):
            for grant_token, grant_role in updates['roles'].items():
                if grant_role in ROLES:
                    roles[str(grant_token)] = grant_role
        revoke = updates.get('revoke')
        if isinstance(revoke, str) and revoke in roles and revoke != permissions.get('owner'):
            roles.pop(revoke, None)
        if 'mode' in updates:
            mode = updates.get('mode')
            if mode not in ('open', 'restricted'):
                return 400, {'ok': False, 'error': 'Invalid room mode'}, []
            permissions['mode'] = mode
            if mode == 'restricted' and permissions.get('owner'):
                roles[permissions['owner']] = ROLE_OWNER
        if 'allowGuests' in updates:
            permissions['allowGuests'] = bool(updates.get('allowGuests'))
        # The owner entry is never lost.
        if permissions.get('owner'):
            roles[permissions['owner']] = ROLE_OWNER
        elif roles:
            permissions['owner'] = next((key for key, value in roles.items() if value == ROLE_OWNER), None)
        self.updated = now
        event = {
            'type': 'permissions',
            'permissions': public_permissions(permissions),
            'version': self.version,
            'sender': str(payload.get('replica') or ''),
        }
        response = {
            'ok': True,
            'room': self.id,
            'permissions': self.permissions_view(ROLE_OWNER),
            'public': public_permissions(permissions),
            'version': self.version,
        }
        if granted:
            response['grantedToken'] = granted
        return 200, response, [event]

    def publish_legacy(self, data: Any, token: Any = None) -> Tuple[int, Dict[str, Any], List[Dict[str, Any]]]:
        """Compatibility path for plain {type:'state', doc} publishers."""
        role = self.role_for_token(token)
        if role is not None and not can_edit_role(role):
            return 403, {'ok': False, 'error': 'View-only access', 'code': 'read_only'}, []
        if self.restricted and not can_edit_role(role):
            if role is None:
                return 403, {'ok': False, 'error': 'Room access denied', 'code': 'access_denied'}, []
            return 403, {'ok': False, 'error': 'View-only access', 'code': 'read_only'}, []
        if not isinstance(data, dict):
            data = {'type': 'state', 'doc': data}
        doc = data.get('doc')
        sender = str(data.get('sender') or data.get('replica') or 'legacy')
        if doc is not None:
            self.state = state_from_ast(doc, replica=sender)
            self.version += 1
        self.legacy_state = copy.deepcopy(data)
        events: List[Dict[str, Any]] = []
        event = copy.deepcopy(data)
        if 'type' not in event:
            event['type'] = 'state'
        event['version'] = self.version
        events.append(event)
        return 200, {'ok': True, 'room': self.id, 'version': self.version}, events
