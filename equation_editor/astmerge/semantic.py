"""Presentation-independent semantic form and hashing for Formularly ASTs.

Two trees can describe the same equation while differing in ways a document
writer is free to change: object key order, implicit defaults, character runs
split or joined, a ``row`` wrapper around a sequence, or a node written as
``{type: 'accent', ...}`` rather than ``{type: 'template', template: 'accent'}``.
Colour and paint attributes are stripped here so that a colour-only rewrite
compares equal to the original.  Mathematical style (``bold``, ``italic`` ...)
is kept because it selects different glyphs, as the editor's ``styledChar``
mapping and the OMML bridge both treat it as part of the equation.

``semantic_form(doc)`` produces the canonical semantic tree; ``semantic_hash``
and ``semantically_equal`` compare those trees.  The transformations mirror how
``app/js/core/layout.js`` renders nodes:

* ``char`` with a non-text role maps ``-`` to U+2212, and ``char(' ')`` lays
  out as a 0.25 em custom space; both are normalised accordingly.
* Unary templates (``accent``, ``overunder``, ``fence``, ``arrow``, ``box``,
  ``strike``) written as dedicated node types equal their ``template`` form.
* Defaults read from the layout engine (``frac.variant = 'bar'``,
  ``accent.kind = 'hat'``, ``matrix.colGap = 0.42`` and so on) are omitted.
* ``scripts.hasSub``/``hasSup`` are editor hints derived from slot content and
  are not part of the equation.
* Adjacent ``char`` or ``text`` runs with identical attributes and adjacent
  spaces are coalesced; empty runs and empty ``row`` wrappers disappear.
* Text is compared in Unicode NFC form so composed and decomposed accents match.
"""
from __future__ import annotations

import hashlib
import unicodedata
from typing import Any, Dict, List, Optional, Sequence

from .canonical import (
    UNARY_TYPES,
    canonical_json,
    clone,
    normalize_ast,
)

# Properties that only affect appearance, never the mathematical content.
PRESENTATION_PROPS = frozenset({
    'color', 'fill', 'stroke', 'border', 'lineColor', 'background',
    'opacity', 'highlight', 'font', 'fontSize', 'size', 'scale',
    'strokeWidth', 'shadow',
})

# Editor bookkeeping derived from slot content by the layout engine.
EDITOR_HINTS = frozenset({'hasSub', 'hasSup'})

# Templates whose renderer reads slots by fixed index and ignores extra empty
# slots, so trailing empty slots can be dropped without changing the drawing.
_INDEXED_SLOTS = frozenset({
    'frac', 'mixed', 'binom', 'root', 'longdiv', 'scripts', 'nary',
    'accent', 'overunder', 'arrow', 'box', 'strike', 'phantom',
})

# Number of slots the renderer actually addresses for each indexed template.
# Extra slots are not drawn, so they are dropped from the semantic form.
_SLOT_LIMITS = {
    'frac': 2, 'mixed': 3, 'binom': 2, 'root': 2, 'longdiv': 2,
    'nary': 5, 'accent': 1, 'overunder': 2, 'arrow': 2, 'box': 1,
    'strike': 1, 'phantom': 1,
}

# Renderer defaults (see app/js/core/layout.js) that can be omitted from the
# semantic form: an explicit default and an absent key draw identically.
_TEMPLATE_DEFAULTS: Dict[str, Dict[str, Any]] = {
    'frac': {'variant': 'bar'},
    'accent': {'kind': 'hat'},
    'overunder': {'kind': 'overline'},
    'arrow': {'kind': 'rightarrow'},
    'box': {'shape': 'rect', 'fill': 'transparent'},
    'strike': {'kind': 'single'},
    'nary': {'limits': 'auto', 'integral': False, 'operatorText': False, 'op': '\u2211'},
    'fence': {'left': '(', 'right': ')'},
}

_NAMED_SPACE_EM = (
    (3 / 18, 'thin'),
    (4 / 18, 'medium'),
    (5 / 18, 'thick'),
    (1.0, 'quad'),
)


def _clean_props(props: Any) -> Dict[str, Any]:
    """Copy a props mapping without presentation attributes or empty values."""
    if not isinstance(props, dict):
        return {}
    out: Dict[str, Any] = {}
    for key, value in props.items():
        if key in PRESENTATION_PROPS or key in EDITOR_HINTS:
            continue
        if value is None:
            continue
        if isinstance(value, (list, dict)) and len(value) == 0:
            continue
        out[key] = clone(value)
    return out


def _drop_defaults(tname: str, props: Dict[str, Any]) -> Dict[str, Any]:
    defaults = _TEMPLATE_DEFAULTS.get(tname)
    if not defaults:
        return props
    for key, default in defaults.items():
        if key in props and canonical_json(props[key]) == canonical_json(default):
            del props[key]
    return props


def _space_em(node: Dict[str, Any]) -> float:
    width = node.get('width') or 'thin'
    if width == 'custom':
        em = node.get('em')
        try:
            value = 0.25 if em is None else float(em)
        except (TypeError, ValueError):
            value = 0.25
        return value
    return {
        'thin': 3 / 18,
        'medium': 4 / 18,
        'thick': 5 / 18,
        'quad': 1.0,
        'negthin': 0.0,
    }.get(width, 3 / 18)


def _space_from_em(em: float) -> Dict[str, Any]:
    if em <= 1e-12:
        return {'type': 'space', 'width': 'negthin'}
    for value, name in _NAMED_SPACE_EM:
        if abs(em - value) < 1e-9:
            return {'type': 'space', 'width': name}
    return {'type': 'space', 'width': 'custom', 'em': round(em, 9)}


def _sem_space(node: Dict[str, Any]) -> Dict[str, Any]:
    return _space_from_em(_space_em(node))


def _sem_char(node: Dict[str, Any]) -> Dict[str, Any]:
    value = unicodedata.normalize('NFC', str(node.get('value') or ''))
    role = node.get('role') or 'symbol'
    if value == ' ':
        return {'type': 'space', 'width': 'custom', 'em': 0.25}
    if value == '-' and role != 'text':
        value = '\u2212'
    out: Dict[str, Any] = {'type': 'char', 'value': value, 'role': role}
    if node.get('style'):
        out['style'] = node['style']
    props = _clean_props(node.get('props'))
    if props:
        out['props'] = props
    return out


def _sem_text(node: Dict[str, Any]) -> Dict[str, Any]:
    return {
        'type': 'text',
        'text': unicodedata.normalize('NFC', str(node.get('text') or '')),
        'role': node.get('role') or 'text',
    }


def _sem_template(tname: str, raw_slots: Sequence[Any], raw_props: Any) -> Dict[str, Any]:
    props = _clean_props(raw_props)
    slots = []
    for slot in raw_slots or []:
        slots.append(_sem_seq(slot if isinstance(slot, list) else []))

    if tname == 'scripts':
        is_tensor = bool(props.get('tensor')) or (
            bool(props.get('pre')) and len(raw_slots or []) >= 5)
        props.pop('pre', None)
        props.pop('tensor', None)
        if is_tensor:
            props['tensor'] = True
        elif 'pre' in (raw_props or {}) and raw_props.get('pre'):
            props['pre'] = True
    elif tname == 'root':
        # The renderer treats a second slot as the index whether or not the
        # flag is present; the slot itself carries the information.
        props.pop('index', None)
    elif tname == 'fence':
        if len(slots) <= 1:
            props.pop('middle', None)
        if props.get('middle') == '|':
            props.pop('middle', None)

    props = _drop_defaults(tname, props)

    if tname == 'scripts':
        limit = 5 if props.get('tensor') else 3
        slots = slots[:limit]
    elif tname in _SLOT_LIMITS:
        slots = slots[: _SLOT_LIMITS[tname]]

    if tname in _INDEXED_SLOTS:
        while slots and not slots[-1]:
            slots.pop()

    return {
        'type': 'template',
        'template': tname,
        'slots': slots,
        'props': props,
    }


def _sem_matrix(node: Dict[str, Any]) -> Dict[str, Any]:
    raw_rows = node.get('rows')
    sem_rows: List[List[List[Dict[str, Any]]]] = []
    max_cols = 0
    if isinstance(raw_rows, list):
        for row in raw_rows:
            cells = row.get('cells') if isinstance(row, dict) else []
            if not isinstance(cells, list):
                cells = []
            sem_cells = [_sem_seq(cell if isinstance(cell, list) else []) for cell in cells]
            max_cols = max(max_cols, len(sem_cells))
            sem_rows.append(sem_cells)
    for row in sem_rows:
        while len(row) < max_cols:
            row.append([])

    props = _clean_props(node.get('props'))
    align = props.get('align')
    if align in (None, ''):
        align = node.get('align')
    col_aligns = props.get('colAligns')
    if not col_aligns:
        col_aligns = node.get('colAligns')
    props.pop('align', None)
    props.pop('colAligns', None)
    if isinstance(col_aligns, list) and col_aligns:
        first = col_aligns[0]
        if all(item == first for item in col_aligns):
            align = first
        else:
            props['colAligns'] = list(col_aligns)
            align = None
    if align and align != 'c':
        props['align'] = align

    if 'colGap' in props and canonical_json(props['colGap']) == canonical_json(0.42):
        del props['colGap']
    if 'rowGap' in props and canonical_json(props['rowGap']) == canonical_json(0.24):
        del props['rowGap']
    if props.get('fence') in (None, '', False):
        props.pop('fence', None)

    return {
        'type': 'matrix',
        'rows': [{'cells': row} for row in sem_rows],
        'props': props,
    }


def _sem_pile(node: Dict[str, Any]) -> Dict[str, Any]:
    rows = []
    raw_rows = node.get('rows')
    if isinstance(raw_rows, list):
        for row in raw_rows:
            rows.append(_sem_seq(row if isinstance(row, list) else []))
    props = _clean_props(node.get('props'))
    align = props.get('align') or node.get('align')
    props.pop('align', None)
    if align and align != 'c':
        props['align'] = align
    return {'type': 'pile', 'rows': rows, 'props': props}


def _sem_opaque(node: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {'type': node.get('type')}
    props = _clean_props(node.get('props'))
    if props:
        out['props'] = props
    return out


def _coalesce_runs(nodes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for node in nodes:
        if out and node.get('type') in ('char', 'text') and out[-1].get('type') == node.get('type'):
            key = 'value' if node['type'] == 'char' else 'text'
            left = {k: v for k, v in out[-1].items() if k != key}
            right = {k: v for k, v in node.items() if k != key}
            if canonical_json(left) == canonical_json(right):
                out[-1][key] = out[-1][key] + node[key]
                continue
        out.append(node)
    return out


def _coalesce_spaces(nodes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    pending: Optional[float] = None

    def flush() -> None:
        nonlocal pending
        if pending is not None:
            out.append(_space_from_em(pending))
            pending = None

    for node in nodes:
        if node.get('type') == 'space':
            em = _space_em(node)
            pending = em if pending is None else pending + em
            continue
        flush()
        out.append(node)
    flush()
    return out


def _sem_seq(nodes: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if not isinstance(nodes, list):
        return out
    for node in nodes:
        if not isinstance(node, dict):
            continue
        if node.get('type') == 'row':
            out.extend(_sem_seq(node.get('children')))
            continue
        sem = _sem_node(node)
        if sem is None:
            continue
        if sem.get('type') == 'char' and not sem.get('value'):
            continue
        if sem.get('type') == 'text' and not sem.get('text'):
            continue
        out.append(sem)
    return _coalesce_spaces(_coalesce_runs(out))


def _sem_node(node: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    ntype = node.get('type')
    if ntype == 'row':
        return {'type': 'row', 'children': _sem_seq(node.get('children'))}
    if ntype == 'char':
        return _sem_char(node)
    if ntype == 'text':
        return _sem_text(node)
    if ntype == 'space':
        return _sem_space(node)
    if ntype == 'template':
        return _sem_template(str(node.get('template') or 'frac'), node.get('slots') or [], node.get('props'))
    if ntype in UNARY_TYPES:
        raw_props = dict(node.get('props') or {})
        if node.get('kind') and 'kind' not in raw_props:
            raw_props['kind'] = node.get('kind')
        return _sem_template(ntype, node.get('slots') or [], raw_props)
    if ntype == 'matrix':
        return _sem_matrix(node)
    if ntype == 'pile':
        return _sem_pile(node)
    if ntype in ('chem-structure', 'orbital', 'lewis'):
        return _sem_opaque(node)
    return None


def semantic_form(doc: Any, *, include_style: bool = False) -> Dict[str, Any]:
    """Return the canonical semantic tree for an equation AST.

    ``include_style`` keeps the root ``display``/``inline`` flag; it is off by
    default because the flag is stored separately as the object's kind.
    """
    root = normalize_ast(doc)
    out: Dict[str, Any] = {
        'type': 'math',
        'children': _sem_seq(root.get('children')),
    }
    if include_style:
        out['style'] = root.get('style', 'display')
    return out


def semantic_hash(doc: Any, *, include_style: bool = False) -> str:
    """SHA-256 of the canonical JSON of the semantic form."""
    payload = canonical_json(semantic_form(doc, include_style=include_style))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def semantically_equal(left: Any, right: Any, *, include_style: bool = False) -> bool:
    """True when two ASTs carry the same equation content."""
    return semantic_hash(left, include_style=include_style) == semantic_hash(right, include_style=include_style)


__all__ = [
    'PRESENTATION_PROPS', 'EDITOR_HINTS', 'semantic_form', 'semantic_hash',
    'semantically_equal',
]
