"""Three-way merge for Formularly equation ASTs.

``merge3(base, ours, theirs)`` combines two independent edits of the same
equation around their common ancestor.  Changes are merged node by node, so an
edit in a fraction numerator and an edit in an exponent both survive; a change
made identically on both sides is accepted once; genuinely conflicting edits
are reported with their JSON-pointer path, base value and both proposed values.

``policy`` selects what the returned tree keeps at a conflict:

``'ours'``    keep the ``ours`` value (default)
``'theirs'``  keep the ``theirs`` value
``'base'``    keep the ancestor value (or drop an inserted value)

``ok`` is true only when no conflict was recorded.  ``merge_equation_records``
wraps the same engine for sidecar records carrying ``id``, ``rev`` and ``ast``
and returns the next revision with its parent revisions.
"""
from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any, Callable, Dict, List, Sequence, Tuple

from .canonical import (
    UNARY_TYPES,
    canonical_hash,
    canonical_json,
    clone,
    json_pointer,
    normalize_ast,
)

_MISSING = object()
_POLICIES = ('ours', 'theirs', 'base')

MergeItem = Callable[[Any, Any, Any, List[Any]], Any]


def _eq(left: Any, right: Any) -> bool:
    return canonical_json(left) == canonical_json(right)


def _as_list(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def record_field(record: Any, key: str, default: Any = None) -> Any:
    """Read a sidecar field from a mapping or an object with attributes."""
    if isinstance(record, dict):
        return record.get(key, default)
    return getattr(record, key, default)


def _row_cells(row: Any) -> List[Any]:
    if isinstance(row, dict):
        cells = row.get('cells')
    elif isinstance(row, list):
        cells = row
    else:
        cells = []
    cells = cells if isinstance(cells, list) else []
    return [cell if isinstance(cell, list) else [] for cell in cells]


class _Merger:
    def __init__(self, policy: str) -> None:
        self.policy = policy
        self.conflicts: List[Dict[str, Any]] = []
        self.stats = {'ours': 0, 'theirs': 0, 'both': 0, 'conflicts': 0}

    # -- conflict resolution ---------------------------------------------
    def _choose(self, base: Any, ours: Any, theirs: Any) -> Any:
        if self.policy == 'ours':
            return ours
        if self.policy == 'theirs':
            return theirs
        return base

    def _conflict(self, kind: str, path: Sequence[Any], base: Any, ours: Any, theirs: Any,
                  **location: Any) -> Any:
        self.stats['conflicts'] += 1
        entry: Dict[str, Any] = {
            'kind': kind,
            'path': json_pointer(path),
            'base': clone(base),
            'ours': clone(ours),
            'theirs': clone(theirs),
        }
        entry.update(location)
        self.conflicts.append(entry)
        return self._choose(base, ours, theirs)

    # -- generic JSON values ---------------------------------------------
    def merge_value(self, base: Any, ours: Any, theirs: Any, path: List[Any]) -> Any:
        if _eq(ours, theirs):
            if not _eq(ours, base):
                self.stats['both'] += 1
            return clone(ours)
        if _eq(ours, base):
            self.stats['theirs'] += 1
            return clone(theirs)
        if _eq(theirs, base):
            self.stats['ours'] += 1
            return clone(ours)
        if isinstance(base, dict) and isinstance(ours, dict) and isinstance(theirs, dict):
            return self.merge_dict(base, ours, theirs, path)
        if isinstance(base, list) and isinstance(ours, list) and isinstance(theirs, list):
            return self._merge_sequence(base, ours, theirs, path, self._merge_json_item)
        return self._conflict('modify', path, base, ours, theirs)

    def _merge_json_item(self, base: Any, ours: Any, theirs: Any, path: List[Any]) -> Any:
        return self.merge_value(base, ours, theirs, path)

    def _missing_conflict(self, kind: str, path: List[Any], base: Any, ours: Any,
                          theirs: Any) -> Any:
        """Resolve add/delete conflicts; returns ``_MISSING`` to drop the key."""
        self.stats['conflicts'] += 1
        self.conflicts.append({
            'kind': kind,
            'path': json_pointer(path),
            'base': clone(base) if base is not _MISSING else None,
            'ours': clone(ours) if ours is not _MISSING else None,
            'theirs': clone(theirs) if theirs is not _MISSING else None,
        })
        if self.policy == 'ours':
            return _MISSING if ours is _MISSING else clone(ours)
        if self.policy == 'theirs':
            return _MISSING if theirs is _MISSING else clone(theirs)
        return _MISSING if base is _MISSING else clone(base)

    def _merge_entry(self, base: Any, ours: Any, theirs: Any, path: List[Any]) -> Any:
        """Merge one mapping value where ``_MISSING`` marks an absent key."""
        if base is _MISSING:
            if ours is _MISSING and theirs is _MISSING:
                return _MISSING
            if ours is _MISSING:
                self.stats['theirs'] += 1
                return clone(theirs)
            if theirs is _MISSING:
                self.stats['ours'] += 1
                return clone(ours)
            if _eq(ours, theirs):
                self.stats['both'] += 1
                return clone(ours)
            return self._missing_conflict('add', path, base, ours, theirs)
        if ours is _MISSING and theirs is _MISSING:
            return _MISSING
        if ours is _MISSING:
            if _eq(theirs, base):
                return _MISSING
            return self._missing_conflict('delete', path, base, ours, theirs)
        if theirs is _MISSING:
            if _eq(ours, base):
                return _MISSING
            return self._missing_conflict('delete', path, base, ours, theirs)
        return self.merge_value(base, ours, theirs, path)

    def merge_dict(self, base: Dict[str, Any], ours: Dict[str, Any], theirs: Dict[str, Any],
                   path: List[Any]) -> Dict[str, Any]:
        if _eq(ours, theirs):
            if not _eq(ours, base):
                self.stats['both'] += 1
            return clone(ours)
        if _eq(ours, base):
            self.stats['theirs'] += 1
            return clone(theirs)
        if _eq(theirs, base):
            self.stats['ours'] += 1
            return clone(ours)
        keys = list(dict.fromkeys(list(base.keys()) + list(ours.keys()) + list(theirs.keys())))
        out: Dict[str, Any] = {}
        for key in keys:
            merged = self._merge_entry(
                base.get(key, _MISSING), ours.get(key, _MISSING), theirs.get(key, _MISSING),
                path + [key])
            if merged is not _MISSING:
                out[key] = merged
        return out

    # -- AST nodes --------------------------------------------------------
    def merge_node(self, base: Any, ours: Any, theirs: Any, path: List[Any]) -> Any:
        if _eq(ours, theirs):
            if not _eq(ours, base):
                self.stats['both'] += 1
            return clone(ours)
        if _eq(ours, base):
            self.stats['theirs'] += 1
            return clone(theirs)
        if _eq(theirs, base):
            self.stats['ours'] += 1
            return clone(ours)
        if not (isinstance(base, dict) and isinstance(ours, dict) and isinstance(theirs, dict)):
            return self._conflict('modify', path, base, ours, theirs)
        b_type = base.get('type')
        if not (b_type == ours.get('type') == theirs.get('type')) or b_type is None:
            return self._conflict('modify', path, base, ours, theirs)
        if b_type == 'template' and not (
                base.get('template') == ours.get('template') == theirs.get('template')):
            return self._conflict('modify', path, base, ours, theirs)

        if b_type in ('math', 'row'):
            container_key = 'children'
        elif b_type == 'template' or b_type in UNARY_TYPES:
            container_key = 'slots'
        elif b_type in ('matrix', 'pile'):
            container_key = 'rows'
        else:
            container_key = None

        keys = list(dict.fromkeys(list(base.keys()) + list(ours.keys()) + list(theirs.keys())))
        out: Dict[str, Any] = {}
        for key in keys:
            if key == 'type':
                out['type'] = b_type
                continue
            if container_key is not None and key == container_key:
                b_items = _as_list(base.get(key))
                o_items = _as_list(ours.get(key))
                t_items = _as_list(theirs.get(key))
                if b_type in ('math', 'row'):
                    out[key] = self._merge_sequence(b_items, o_items, t_items, path + [key],
                                                     self.merge_node)
                elif b_type == 'template' or b_type in UNARY_TYPES:
                    out[key] = self._merge_sequence(b_items, o_items, t_items, path + [key],
                                                     self._merge_slot)
                elif b_type == 'matrix':
                    out[key] = self._merge_sequence(b_items, o_items, t_items, path + [key],
                                                     self._merge_matrix_row)
                else:
                    out[key] = self._merge_sequence(b_items, o_items, t_items, path + [key],
                                                     self._merge_pile_row)
                continue
            merged = self._merge_entry(
                base.get(key, _MISSING), ours.get(key, _MISSING), theirs.get(key, _MISSING),
                path + [key])
            if merged is not _MISSING:
                out[key] = merged
        return out

    def _merge_slot(self, base: Any, ours: Any, theirs: Any, path: List[Any]) -> Any:
        return self._merge_sequence(_as_list(base), _as_list(ours), _as_list(theirs), path,
                                    self.merge_node)

    def _merge_cell(self, base: Any, ours: Any, theirs: Any, path: List[Any]) -> Any:
        return self._merge_sequence(_as_list(base), _as_list(ours), _as_list(theirs), path,
                                    self.merge_node)

    def _merge_matrix_row(self, base: Any, ours: Any, theirs: Any, path: List[Any]) -> Any:
        if _eq(ours, theirs):
            if not _eq(ours, base):
                self.stats['both'] += 1
            return clone(ours)
        if _eq(ours, base):
            self.stats['theirs'] += 1
            return clone(theirs)
        if _eq(theirs, base):
            self.stats['ours'] += 1
            return clone(ours)
        cells = self._merge_sequence(_row_cells(base), _row_cells(ours), _row_cells(theirs),
                                     path + ['cells'], self._merge_cell)
        return {'cells': cells}

    def _merge_pile_row(self, base: Any, ours: Any, theirs: Any, path: List[Any]) -> Any:
        return self._merge_sequence(_as_list(base), _as_list(ours), _as_list(theirs), path,
                                    self.merge_node)

    # -- sequences --------------------------------------------------------
    def _edits(self, base_keys: Sequence[str], side_items: Sequence[Any],
               side_keys: Sequence[str]) -> List[Tuple[int, int, List[Any]]]:
        matcher = SequenceMatcher(None, list(base_keys), list(side_keys), autojunk=False)
        edits: List[Tuple[int, int, List[Any]]] = []
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == 'equal':
                continue
            if tag == 'replace' and (i2 - i1) == (j2 - j1):
                for k in range(i2 - i1):
                    if base_keys[i1 + k] != side_keys[j1 + k]:
                        edits.append((i1 + k, i1 + k + 1, [side_items[j1 + k]]))
            else:
                edits.append((i1, i2, list(side_items[j1:j2])))
        return edits

    def _apply_region(self, base_items: Sequence[Any],
                      edits: Sequence[Tuple[int, int, List[Any]]],
                      start_index: int, start: int, end: int) -> List[Any]:
        out: List[Any] = []
        pos = start
        index = start_index
        while index < len(edits) and edits[index][0] < end:
            e_start, e_end, items = edits[index]
            if e_end <= start:
                index += 1
                continue
            if e_start > pos:
                out.extend(base_items[pos:min(e_start, end)])
                pos = min(e_start, end)
            if e_start == e_end:
                if start <= e_start < end:
                    out.extend(items)
            else:
                out.extend(items)
                pos = max(pos, min(e_end, end))
            index += 1
        if pos < end:
            out.extend(base_items[pos:end])
        return out

    def _merge_sequence(self, base: Sequence[Any], ours: Sequence[Any], theirs: Sequence[Any],
                        path: List[Any], merge_item: MergeItem) -> List[Any]:
        base_list = list(base) if isinstance(base, list) else []
        ours_list = list(ours) if isinstance(ours, list) else []
        theirs_list = list(theirs) if isinstance(theirs, list) else []
        base_keys = [canonical_json(item) for item in base_list]
        ours_keys = [canonical_json(item) for item in ours_list]
        theirs_keys = [canonical_json(item) for item in theirs_list]

        if ours_keys == base_keys and theirs_keys == base_keys:
            return [clone(item) for item in base_list]
        if ours_keys == theirs_keys:
            if ours_keys != base_keys:
                self.stats['both'] += 1
            return [clone(item) for item in ours_list]
        if ours_keys == base_keys:
            self.stats['theirs'] += 1
            return [clone(item) for item in theirs_list]
        if theirs_keys == base_keys:
            self.stats['ours'] += 1
            return [clone(item) for item in ours_list]

        ours_edits = self._edits(base_keys, ours_list, ours_keys)
        theirs_edits = self._edits(base_keys, theirs_list, theirs_keys)
        out: List[Any] = []
        count = len(base_list)
        oi = 0
        ti = 0
        index = 0
        while index <= count:
            # Insertions anchored at this boundary apply before base[index].
            o_ins: List[Any] = []
            while oi < len(ours_edits) and ours_edits[oi][0] == index and ours_edits[oi][1] == index:
                o_ins.extend(ours_edits[oi][2])
                oi += 1
            t_ins: List[Any] = []
            while ti < len(theirs_edits) and theirs_edits[ti][0] == index and theirs_edits[ti][1] == index:
                t_ins.extend(theirs_edits[ti][2])
                ti += 1
            if o_ins or t_ins:
                if not t_ins:
                    out.extend(clone(item) for item in o_ins)
                    self.stats['ours'] += 1
                elif not o_ins:
                    out.extend(clone(item) for item in t_ins)
                    self.stats['theirs'] += 1
                elif [canonical_json(x) for x in o_ins] == [canonical_json(x) for x in t_ins]:
                    out.extend(clone(item) for item in o_ins)
                    self.stats['both'] += 1
                else:
                    chosen = self._conflict('insert', path, [], o_ins, t_ins, at=index)
                    out.extend(clone(item) for item in chosen)
            if index >= count:
                break

            oe = None
            if oi < len(ours_edits) and ours_edits[oi][0] == index and ours_edits[oi][1] > index:
                oe = ours_edits[oi]
            te = None
            if ti < len(theirs_edits) and theirs_edits[ti][0] == index and theirs_edits[ti][1] > index:
                te = theirs_edits[ti]

            if oe is None and te is None:
                out.append(clone(base_list[index]))
                index += 1
                continue

            if oe is not None and te is not None:
                o_start, o_end, o_items = oe
                t_start, t_end, t_items = te
                if o_end == t_end and [canonical_json(x) for x in o_items] == [canonical_json(x) for x in t_items]:
                    out.extend(clone(item) for item in o_items)
                    self.stats['both'] += 1
                    oi += 1
                    ti += 1
                    index = o_end
                    continue
                if (o_end == t_end and o_end - o_start == 1
                        and len(o_items) == 1 and len(t_items) == 1):
                    merged = merge_item(base_list[o_start], o_items[0], t_items[0],
                                        path + [o_start])
                    out.append(merged)
                    oi += 1
                    ti += 1
                    index = o_end
                    continue
                end = max(o_end, t_end)
                ours_region = self._apply_region(base_list, ours_edits, oi, index, end)
                theirs_region = self._apply_region(base_list, theirs_edits, ti, index, end)
                if [canonical_json(x) for x in ours_region] == [canonical_json(x) for x in theirs_region]:
                    out.extend(clone(item) for item in ours_region)
                    self.stats['both'] += 1
                else:
                    chosen = self._conflict(
                        'region', path, base_list[index:end], ours_region, theirs_region,
                        start=index, end=end)
                    out.extend(clone(item) for item in chosen)
                while oi < len(ours_edits) and ours_edits[oi][0] < end:
                    oi += 1
                while ti < len(theirs_edits) and theirs_edits[ti][0] < end:
                    ti += 1
                index = end
                continue

            if oe is not None:
                e_start, e_end, e_items = oe
                next_start = theirs_edits[ti][0] if ti < len(theirs_edits) else None
                if next_start is not None and next_start < e_end:
                    end = max(e_end, theirs_edits[ti][1])
                    ours_region = self._apply_region(base_list, ours_edits, oi, index, end)
                    theirs_region = self._apply_region(base_list, theirs_edits, ti, index, end)
                    if [canonical_json(x) for x in ours_region] == [canonical_json(x) for x in theirs_region]:
                        out.extend(clone(item) for item in ours_region)
                        self.stats['both'] += 1
                    else:
                        chosen = self._conflict(
                            'region', path, base_list[index:end], ours_region, theirs_region,
                            start=index, end=end)
                        out.extend(clone(item) for item in chosen)
                    while oi < len(ours_edits) and ours_edits[oi][0] < end:
                        oi += 1
                    while ti < len(theirs_edits) and theirs_edits[ti][0] < end:
                        ti += 1
                    index = end
                    continue
                out.extend(clone(item) for item in e_items)
                self.stats['ours'] += 1
                oi += 1
                index = e_end
                continue

            # theirs only
            e_start, e_end, e_items = te
            next_start = ours_edits[oi][0] if oi < len(ours_edits) else None
            if next_start is not None and next_start < e_end:
                end = max(e_end, ours_edits[oi][1])
                ours_region = self._apply_region(base_list, ours_edits, oi, index, end)
                theirs_region = self._apply_region(base_list, theirs_edits, ti, index, end)
                if [canonical_json(x) for x in ours_region] == [canonical_json(x) for x in theirs_region]:
                    out.extend(clone(item) for item in ours_region)
                    self.stats['both'] += 1
                else:
                    chosen = self._conflict(
                        'region', path, base_list[index:end], ours_region, theirs_region,
                        start=index, end=end)
                    out.extend(clone(item) for item in chosen)
                while oi < len(ours_edits) and ours_edits[oi][0] < end:
                    oi += 1
                while ti < len(theirs_edits) and theirs_edits[ti][0] < end:
                    ti += 1
                index = end
                continue
            out.extend(clone(item) for item in e_items)
            self.stats['theirs'] += 1
            ti += 1
            index = e_end

        return out


def merge3(base: Any, ours: Any, theirs: Any, *, policy: str = 'ours') -> Dict[str, Any]:
    """Three-way merge of three equation ASTs.

    Returns a JSON-serialisable report: ``ok``, merged ``ast``, ``conflicts``
    (with ``path``, ``kind``, ``base``, ``ours`` and ``theirs``), the chosen
    ``policy``, content hashes and edit counts.
    """
    if policy not in _POLICIES:
        raise ValueError(f'policy must be one of {_POLICIES}, got {policy!r}')
    base_ast = normalize_ast(base)
    ours_ast = normalize_ast(ours)
    theirs_ast = normalize_ast(theirs)
    merger = _Merger(policy)
    merged = merger.merge_node(base_ast, ours_ast, theirs_ast, [])
    merged_ast = normalize_ast(merged)
    return {
        'ok': not merger.conflicts,
        'ast': merged_ast,
        'conflicts': merger.conflicts,
        'policy': policy,
        'hashes': {
            'base': canonical_hash(base_ast),
            'ours': canonical_hash(ours_ast),
            'theirs': canonical_hash(theirs_ast),
            'merged': canonical_hash(merged_ast),
        },
        'stats': merger.stats,
        'summary': {
            'conflicts': len(merger.conflicts),
            'ours': merger.stats['ours'],
            'theirs': merger.stats['theirs'],
            'both': merger.stats['both'],
        },
    }


def merge_equation_records(base: Dict[str, Any], ours: Dict[str, Any], theirs: Dict[str, Any],
                           *, policy: str = 'ours') -> Dict[str, Any]:
    """Merge the ASTs of three sidecar records and compute the next revision.

    Each record is a mapping with at least ``ast`` and optionally ``id`` and
    ``rev``.  The result contains the ``merge3`` report plus ``id`` and a
    ``lineage`` mapping with the next revision and its parent revisions.
    """
    result = merge3(record_field(base, 'ast', {}), record_field(ours, 'ast', {}),
                    record_field(theirs, 'ast', {}), policy=policy)
    try:
        base_rev = int(record_field(base, 'rev', 0) or 0)
    except (TypeError, ValueError):
        base_rev = 0
    try:
        ours_rev = int(record_field(ours, 'rev', 0) or 0)
    except (TypeError, ValueError):
        ours_rev = 0
    try:
        theirs_rev = int(record_field(theirs, 'rev', 0) or 0)
    except (TypeError, ValueError):
        theirs_rev = 0
    merged_rev = max(ours_rev, theirs_rev) + 1
    parents = sorted({rev for rev in (ours_rev, theirs_rev) if rev > 0})
    result['id'] = (record_field(ours, 'id') or record_field(theirs, 'id')
                    or record_field(base, 'id'))
    result['lineage'] = {
        'base_rev': base_rev,
        'ours_rev': ours_rev,
        'theirs_rev': theirs_rev,
        'rev': merged_rev,
        'parents': parents,
    }
    return result


__all__ = ['merge3', 'merge_equation_records', 'record_field']
