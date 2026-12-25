"""Structural diff for Formularly equation ASTs.

``diff_ast(before, after)`` reports every meaningful difference between two
equations as JSON-serialisable hunks with JSON-pointer paths:

``add``      a node or attribute present only in ``after`` (path indexes ``after``)
``remove``   a node or attribute present only in ``before`` (path indexes ``before``)
``replace``  two nodes of different kinds at one position
``set``      a scalar or small list attribute changed at one position

Nodes of the same kind are paired in order so a change inside a fraction
numerator is reported as ``/children/2/slots/0/1/value`` rather than replacing
the whole fraction.  Sequence alignment uses :class:`difflib.SequenceMatcher`
on canonical node keys, with a coarse (type/template) pass for blocks where
several siblings changed at once.
"""
from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any, Dict, List, Sequence, Tuple

from .canonical import (
    UNARY_TYPES,
    canonical_hash,
    canonical_json,
    json_pointer,
    normalize_ast,
)
from .semantic import semantic_form, semantic_hash

def _coarse_key(node: Any) -> str:
    """Type-level key used to pair changed siblings that are not identical."""
    if not isinstance(node, dict):
        return type(node).__name__
    ntype = node.get('type')
    if ntype == 'template':
        return f'template:{node.get("template")}'
    if ntype in UNARY_TYPES:
        # A dedicated unary node and its template form are the same kind.
        return f'template:{ntype}'
    if ntype == 'matrix':
        return 'matrix'
    if ntype == 'pile':
        return 'pile'
    return str(ntype)


class _Differ:
    def __init__(self, semantic: bool) -> None:
        self.semantic = semantic
        self.changes: List[Dict[str, Any]] = []

    # -- emitters ---------------------------------------------------------
    def _emit(self, op: str, path: Sequence[Any], **extra: Any) -> None:
        item: Dict[str, Any] = {'op': op, 'path': json_pointer(path)}
        item.update(extra)
        self.changes.append(item)

    # -- public entry -----------------------------------------------------
    def diff(self, before: Any, after: Any) -> List[Dict[str, Any]]:
        self._diff_node(before, after, [])
        return self.changes

    # -- nodes ------------------------------------------------------------
    def _diff_node(self, before: Any, after: Any, path: List[Any]) -> None:
        if canonical_json(before) == canonical_json(after):
            return
        if not isinstance(before, dict) or not isinstance(after, dict):
            self._emit('set', path, before=before, after=after)
            return
        b_type = before.get('type')
        a_type = after.get('type')
        compatible = b_type == a_type
        if compatible and b_type == 'template':
            compatible = before.get('template') == after.get('template')
        if compatible and b_type in UNARY_TYPES:
            compatible = bool(before.get('slots')) == bool(after.get('slots')) or True
        if not compatible:
            self._emit('replace', path, before=before, after=after)
            return

        if b_type in ('math', 'row'):
            self._diff_sequence(before.get('children') or [], after.get('children') or [],
                                path + ['children'])
            self._diff_mapping(before, after, path, skip=('children', 'type'))
            return

        if b_type == 'template':
            self._diff_slots(before.get('slots') or [], after.get('slots') or [], path)
            self._diff_mapping(before, after, path, skip=('slots', 'template', 'type'))
            return

        if b_type in UNARY_TYPES:
            self._diff_slots(before.get('slots') or [], after.get('slots') or [], path)
            self._diff_mapping(before, after, path, skip=('slots', 'type'))
            return

        if b_type == 'matrix':
            self._diff_matrix_rows(before.get('rows') or [], after.get('rows') or [], path)
            self._diff_mapping(before, after, path, skip=('rows', 'type'))
            return

        if b_type == 'pile':
            self._diff_pile_rows(before.get('rows') or [], after.get('rows') or [], path)
            self._diff_mapping(before, after, path, skip=('rows', 'type'))
            return

        # Scalars: char, text, space, chem-structure, orbital, lewis.
        self._diff_mapping(before, after, path, skip=('type',))

    def _diff_mapping(self, before: Dict[str, Any], after: Dict[str, Any], path: List[Any],
                      skip: Sequence[str] = ()) -> None:
        keys = set(before.keys()) | set(after.keys())
        for key in sorted(keys, key=str):
            if key in skip:
                continue
            child_path = path + [key]
            if key not in before:
                self._emit('add', child_path, node=after[key])
            elif key not in after:
                self._emit('remove', child_path, node=before[key])
            else:
                b_val, a_val = before[key], after[key]
                if canonical_json(b_val) == canonical_json(a_val):
                    continue
                if isinstance(b_val, dict) and isinstance(a_val, dict):
                    self._diff_dict(b_val, a_val, child_path)
                else:
                    self._emit('set', child_path, before=b_val, after=a_val)

    def _diff_dict(self, before: Dict[str, Any], after: Dict[str, Any], path: List[Any]) -> None:
        keys = set(before.keys()) | set(after.keys())
        for key in sorted(keys, key=str):
            child_path = path + [key]
            if key not in before:
                self._emit('add', child_path, node=after[key])
            elif key not in after:
                self._emit('remove', child_path, node=before[key])
            else:
                b_val, a_val = before[key], after[key]
                if canonical_json(b_val) == canonical_json(a_val):
                    continue
                if isinstance(b_val, dict) and isinstance(a_val, dict):
                    self._diff_dict(b_val, a_val, child_path)
                else:
                    self._emit('set', child_path, before=b_val, after=a_val)

    # -- containers -------------------------------------------------------
    def _diff_slots(self, before_slots: Sequence[Any], after_slots: Sequence[Any],
                    path: List[Any]) -> None:
        count = max(len(before_slots), len(after_slots))
        for index in range(count):
            b_slot = before_slots[index] if index < len(before_slots) else []
            a_slot = after_slots[index] if index < len(after_slots) else []
            if not isinstance(b_slot, list):
                b_slot = []
            if not isinstance(a_slot, list):
                a_slot = []
            self._diff_sequence(b_slot, a_slot, path + ['slots', index])

    def _diff_sequence(self, before: Sequence[Any], after: Sequence[Any], path: List[Any]) -> None:
        old_keys = [canonical_json(node) for node in before]
        new_keys = [canonical_json(node) for node in after]
        matcher = SequenceMatcher(None, old_keys, new_keys, autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == 'equal':
                continue
            if tag == 'insert':
                for j in range(j1, j2):
                    self._emit('add', path + [j], node=after[j])
            elif tag == 'delete':
                for i in range(i1, i2):
                    self._emit('remove', path + [i], node=before[i])
            else:
                self._diff_block(before[i1:i2], after[j1:j2], path, i1, j1)

    def _diff_block(self, old_slice: Sequence[Any], new_slice: Sequence[Any],
                    path: List[Any], old_start: int, new_start: int) -> None:
        if len(old_slice) == 1 and len(new_slice) == 1:
            self._diff_node(old_slice[0], new_slice[0], path + [old_start])
            return
        if not old_slice:
            for offset, node in enumerate(new_slice):
                self._emit('add', path + [new_start + offset], node=node)
            return
        if not new_slice:
            for offset, node in enumerate(old_slice):
                self._emit('remove', path + [old_start + offset], node=node)
            return
        old_coarse = [_coarse_key(node) for node in old_slice]
        new_coarse = [_coarse_key(node) for node in new_slice]
        matcher = SequenceMatcher(None, old_coarse, new_coarse, autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == 'equal':
                paired = min(i2 - i1, j2 - j1)
                for k in range(paired):
                    self._diff_node(old_slice[i1 + k], new_slice[j1 + k],
                                    path + [old_start + i1 + k])
                for k in range(paired, i2 - i1):
                    self._emit('remove', path + [old_start + i1 + k], node=old_slice[i1 + k])
                for k in range(paired, j2 - j1):
                    self._emit('add', path + [new_start + j1 + k], node=new_slice[j1 + k])
            elif tag == 'insert':
                for k in range(j1, j2):
                    self._emit('add', path + [new_start + k], node=new_slice[k])
            elif tag == 'delete':
                for k in range(i1, i2):
                    self._emit('remove', path + [old_start + k], node=old_slice[k])
            else:
                old_count, new_count = i2 - i1, j2 - j1
                paired = min(old_count, new_count)
                for k in range(paired):
                    self._diff_node(old_slice[i1 + k], new_slice[j1 + k],
                                    path + [old_start + i1 + k])
                for k in range(paired, old_count):
                    self._emit('remove', path + [old_start + i1 + k], node=old_slice[i1 + k])
                for k in range(paired, new_count):
                    self._emit('add', path + [new_start + j1 + k], node=new_slice[j1 + k])

    # -- matrix / pile rows ----------------------------------------------
    def _diff_matrix_rows(self, before_rows: Sequence[Any], after_rows: Sequence[Any],
                          path: List[Any]) -> None:
        def row_cells(row: Any) -> List[Any]:
            if isinstance(row, dict):
                cells = row.get('cells')
            elif isinstance(row, list):
                cells = row
            else:
                cells = []
            return cells if isinstance(cells, list) else []

        old_keys = [canonical_json(row_cells(row)) for row in before_rows]
        new_keys = [canonical_json(row_cells(row)) for row in after_rows]
        matcher = SequenceMatcher(None, old_keys, new_keys, autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == 'equal':
                continue
            if tag == 'insert':
                for j in range(j1, j2):
                    self._emit('add', path + ['rows', j],
                               node={'cells': row_cells(after_rows[j])})
            elif tag == 'delete':
                for i in range(i1, i2):
                    self._emit('remove', path + ['rows', i],
                               node={'cells': row_cells(before_rows[i])})
            else:
                old_count, new_count = i2 - i1, j2 - j1
                paired = min(old_count, new_count)
                for k in range(paired):
                    b_row = row_cells(before_rows[i1 + k])
                    a_row = row_cells(after_rows[j1 + k])
                    count = max(len(b_row), len(a_row))
                    for c_index in range(count):
                        b_cell = b_row[c_index] if c_index < len(b_row) else []
                        a_cell = a_row[c_index] if c_index < len(a_row) else []
                        self._diff_sequence(b_cell if isinstance(b_cell, list) else [],
                                            a_cell if isinstance(a_cell, list) else [],
                                            path + ['rows', i1 + k, 'cells', c_index])
                for k in range(paired, old_count):
                    self._emit('remove', path + ['rows', i1 + k],
                               node={'cells': row_cells(before_rows[i1 + k])})
                for k in range(paired, new_count):
                    self._emit('add', path + ['rows', j1 + k],
                               node={'cells': row_cells(after_rows[j1 + k])})

    def _diff_pile_rows(self, before_rows: Sequence[Any], after_rows: Sequence[Any],
                        path: List[Any]) -> None:
        old_rows = [row if isinstance(row, list) else [] for row in before_rows]
        new_rows = [row if isinstance(row, list) else [] for row in after_rows]
        old_keys = [canonical_json(row) for row in old_rows]
        new_keys = [canonical_json(row) for row in new_rows]
        matcher = SequenceMatcher(None, old_keys, new_keys, autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == 'equal':
                continue
            if tag == 'insert':
                for j in range(j1, j2):
                    self._emit('add', path + ['rows', j], node=new_rows[j])
            elif tag == 'delete':
                for i in range(i1, i2):
                    self._emit('remove', path + ['rows', i], node=old_rows[i])
            else:
                old_count, new_count = i2 - i1, j2 - j1
                paired = min(old_count, new_count)
                for k in range(paired):
                    self._diff_sequence(old_rows[i1 + k], new_rows[j1 + k],
                                        path + ['rows', i1 + k])
                for k in range(paired, old_count):
                    self._emit('remove', path + ['rows', i1 + k], node=old_rows[i1 + k])
                for k in range(paired, new_count):
                    self._emit('add', path + ['rows', j1 + k], node=new_rows[j1 + k])


def _summarise(changes: List[Dict[str, Any]], equal: bool,
               before_hash: str, after_hash: str, semantic: bool) -> Dict[str, Any]:
    counts = {'add': 0, 'remove': 0, 'replace': 0, 'set': 0}
    for change in changes:
        counts[change['op']] = counts.get(change['op'], 0) + 1
    return {
        'equal': equal,
        'semantic': semantic,
        'before_hash': before_hash,
        'after_hash': after_hash,
        'count': len(changes),
        'counts': counts,
        'changes': changes,
    }


def diff_ast(before: Any, after: Any, *, semantic: bool = True,
             include_style: bool = False) -> Dict[str, Any]:
    """Diff two equation ASTs.

    With ``semantic=True`` (the default) both sides are reduced with
    :func:`astmerge.semantic.semantic_form` first, so formatting-only rewrites
    and shorthand differences compare equal.  With ``semantic=False`` the
    canonical trees are compared and presentation attributes are included.
    """
    if semantic:
        left = semantic_form(before, include_style=include_style)
        right = semantic_form(after, include_style=include_style)
        before_hash = semantic_hash(before, include_style=include_style)
        after_hash = semantic_hash(after, include_style=include_style)
    else:
        left = normalize_ast(before)
        right = normalize_ast(after)
        before_hash = canonical_hash(before)
        after_hash = canonical_hash(after)

    changes = _Differ(semantic=semantic).diff(left, right)
    equal = not changes
    return _summarise(changes, equal, before_hash, after_hash, semantic)


def changed_paths(before: Any, after: Any, *, semantic: bool = True,
                  include_style: bool = False) -> List[str]:
    """Return just the JSON-pointer strings that differ between two ASTs."""
    result = diff_ast(before, after, semantic=semantic, include_style=include_style)
    return [change['path'] for change in result['changes']]


__all__ = ['diff_ast', 'changed_paths']
