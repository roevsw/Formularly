"""Canonical form, validation and hashing for Formularly equation ASTs.

The editor stores equations as the JSON AST defined in ``app/js/core/ast.js``.
Documents that go through different writers can hand back an equivalent tree
with different key order, omitted defaults, merged or split character runs, or
extra ``row`` wrappers.  This module defines one canonical tree and the hashes
derived from it, so the same equation always produces the same fingerprint.

Public API
----------
``normalize_ast(doc)``      canonical Formularly AST (mirrors ``normalizeMath``)
``validate_ast(doc)``       structural report with JSON-pointer paths
``canonical_json(value)``   deterministic JSON (sorted keys, compact separators)
``canonical_hash(doc)``     SHA-256 of the canonical JSON of the normalised AST
``classify_role(value)``    math role for a character, as the editor classifies it
``json_pointer(parts)``     JSON pointer string from a list of path tokens
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

AST_VERSION = 1

ROLES = (
    'variable', 'function', 'number', 'text', 'vector', 'matrix', 'tensor',
    'symbol', 'operator', 'relation', 'open', 'close', 'punctuation', 'space',
    'chem', 'chem-state', 'mono', 'sans', 'blackboard', 'fraktur', 'script',
)
ROLE_SET = frozenset(ROLES)

BINARY = frozenset('+\u2212-\u00b1\u2213\u00d7\u00f7\u00b7\u22c5\u2217*\u2218\u2219\u2295\u2296\u2297\u2298\u2299\u222a\u2229\u2228\u2227\u2216\u228e\u2282\u2283\u2286\u2287')
RELATION = frozenset('=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺')
OPEN = frozenset('([{⟨⌊⌈⟦‖|')
CLOSE = frozenset(')]}⟩⌋⌉⟧')
PUNCT = frozenset(',;:')
BIGOPS = frozenset('∑∏∐∫∬∭∮∯∰⋃⋂⋁⋀⨁⨂⨀⨄⨆')

UNARY_TYPES = ('accent', 'overunder', 'fence', 'arrow', 'box', 'strike')
OPAQUE_TYPES = ('chem-structure', 'orbital', 'lewis')
KNOWN_TYPES = frozenset(
    ('char', 'text', 'space', 'template', 'matrix', 'pile', 'row')
    + UNARY_TYPES
    + OPAQUE_TYPES
)


def _js_truthy(value: Any) -> bool:
    """JavaScript truthiness for JSON values (``{}`` and ``[]`` are truthy)."""
    if value is None or value is False:
        return False
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value != 0 and not (isinstance(value, float) and math.isnan(value))
    if isinstance(value, str):
        return value != ''
    return True


def _js_string(value: Any) -> str:
    if value is None:
        return ''
    if value is True:
        return 'true'
    if value is False:
        return 'false'
    if isinstance(value, str):
        return value
    if isinstance(value, float):
        return _js_number(value)
    if isinstance(value, int):
        return str(value)
    return str(value)


def _js_number(value: Any) -> str:
    """Format a number the way ``JSON.stringify`` does in JavaScript."""
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, int):
        return str(value)
    if not isinstance(value, float):
        return json.dumps(str(value), ensure_ascii=False)
    if math.isnan(value) or math.isinf(value):
        return 'null'
    if value.is_integer() and abs(value) < 1e21:
        return str(int(value))
    text = repr(value)
    if 'e' in text or 'E' in text:
        mantissa, exponent = text.lower().split('e')
        sign = ''
        if exponent.startswith(('+', '-')):
            sign, exponent = exponent[0], exponent[1:]
        digits = exponent.lstrip('0') or '0'
        if sign == '+' and abs(value) < 1e21:
            sign = ''
        text = f'{mantissa}e{sign}{digits}'
    return text


def _to_number(value: Any) -> float:
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return float('nan')
    return float('nan')


def clone(value: Any) -> Any:
    """Deep copy of a JSON-like value."""
    if isinstance(value, dict):
        return {k: clone(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clone(v) for v in value]
    return value


def classify_role(value: Any) -> str:
    """Return the math role the editor assigns to a character value."""
    ch = _js_string(value)
    if not ch:
        return 'symbol'
    if ch == ' ':
        return 'space'
    if any('0' <= c <= '9' for c in ch):
        return 'number'
    if ch in BIGOPS or ch in BINARY:
        return 'operator'
    if ch in RELATION:
        return 'relation'
    if ch in OPEN:
        return 'open'
    if ch in CLOSE:
        return 'close'
    if ch in PUNCT:
        return 'punctuation'
    if any(('\u03b1' <= c <= '\u03c9') or c in '\u03d1\u03d5\u03d6\u03f0\u03f1\u03f5' for c in ch):
        return 'variable'
    if any('\u0391' <= c <= '\u03a9' for c in ch):
        return 'variable'
    if any(c.isalpha() for c in ch):
        return 'variable'
    return 'symbol'


def char(value: Any = '', role: Optional[str] = None, *, style: Optional[str] = None,
         color: Optional[str] = None, props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Construct a canonical ``char`` node."""
    text = _js_string(value)
    out: Dict[str, Any] = {
        'type': 'char',
        'value': text,
        'role': role if role in ROLE_SET else classify_role(text),
    }
    if style:
        out['style'] = style
    if color:
        out['color'] = color
    if props:
        out['props'] = clone(props)
    return out


def text(value: Any = '', role: str = 'text', *, color: Optional[str] = None) -> Dict[str, Any]:
    """Construct a canonical ``text`` node."""
    out: Dict[str, Any] = {
        'type': 'text',
        'text': _js_string(value),
        'role': role if role in ROLE_SET else 'text',
    }
    if color:
        out['color'] = color
    return out


def space(width: str = 'thin', em: Optional[float] = None) -> Dict[str, Any]:
    """Construct a canonical ``space`` node."""
    out: Dict[str, Any] = {'type': 'space', 'width': width}
    if em is not None:
        out['em'] = em
    return out


def normalize_node(node: Any) -> Dict[str, Any]:
    """Normalise one AST node, mirroring ``normalizeNode`` in ``ast.js``."""
    if isinstance(node, str):
        return char(node)
    if isinstance(node, list):
        return {'type': 'row', 'children': [normalize_node(x) for x in node]}
    if not isinstance(node, dict):
        return char('?')
    ntype = node.get('type')

    if ntype == 'row':
        raw_children = node.get('children')
        children = [normalize_node(x) for x in raw_children] if isinstance(raw_children, list) else []
        return {'type': 'row', 'children': children}

    if ntype == 'char':
        raw = node.get('value')
        if raw is None:
            raw = node.get('char')
        ch = _js_string(raw) if raw is not None else ''
        role = node.get('role') if node.get('role') in ROLE_SET else classify_role(ch)
        out: Dict[str, Any] = {'type': 'char', 'value': ch, 'role': role}
        if _js_truthy(node.get('style')):
            out['style'] = node['style']
        if _js_truthy(node.get('color')):
            out['color'] = clone(node['color'])
        props = node.get('props')
        if isinstance(props, dict) and props:
            out['props'] = clone(props)
        return out

    if ntype == 'text':
        raw = node.get('text')
        role = node.get('role') if node.get('role') in ROLE_SET else 'text'
        out = {'type': 'text', 'text': _js_string(raw) if raw is not None else '', 'role': role}
        if _js_truthy(node.get('color')):
            out['color'] = clone(node['color'])
        return out

    if ntype == 'space':
        out = {'type': 'space'}
        if _js_truthy(node.get('width')):
            out['width'] = node['width']
        if node.get('em') is not None:
            out['em'] = _to_number(node['em'])
        props = node.get('props')
        if _js_truthy(props):
            out['props'] = clone(props)
        return out

    if ntype == 'template':
        raw_slots = node.get('slots')
        slots: List[List[Dict[str, Any]]] = []
        if isinstance(raw_slots, list):
            for slot in raw_slots:
                slots.append([normalize_node(x) for x in slot] if isinstance(slot, list) else [])
        out = {
            'type': 'template',
            'template': node.get('template') or 'frac',
            'slots': slots,
            'props': clone(node.get('props') or {}),
        }
        if _js_truthy(node.get('color')):
            out['color'] = clone(node['color'])
        return out

    if ntype in ('matrix', 'pile'):
        raw_rows = node.get('rows')
        rows: List[Any] = []
        if isinstance(raw_rows, list):
            if ntype == 'matrix':
                for row in raw_rows:
                    if isinstance(row, list):
                        cells = row
                    elif isinstance(row, dict):
                        cells = row.get('cells') or []
                    else:
                        cells = []
                    if not isinstance(cells, list):
                        cells = []
                    norm_cells = []
                    for cell in cells:
                        norm_cells.append([normalize_node(x) for x in cell] if isinstance(cell, list) else [])
                    rows.append({'cells': norm_cells})
            else:
                for row in raw_rows:
                    rows.append([normalize_node(x) for x in row] if isinstance(row, list) else [])
        out = {'type': ntype, 'rows': rows, 'props': clone(node.get('props') or {})}
        if _js_truthy(node.get('align')):
            out['align'] = clone(node['align'])
        if _js_truthy(node.get('colAligns')):
            out['colAligns'] = clone(node['colAligns'])
        if _js_truthy(node.get('color')):
            out['color'] = clone(node['color'])
        return out

    if ntype in UNARY_TYPES:
        raw_slots = node.get('slots')
        slots = []
        if isinstance(raw_slots, list):
            for slot in raw_slots:
                slots.append([normalize_node(x) for x in slot] if isinstance(slot, list) else [])
        out = {'type': ntype, 'slots': slots, 'props': clone(node.get('props') or {})}
        if _js_truthy(node.get('kind')):
            out['kind'] = clone(node['kind'])
        if _js_truthy(node.get('color')):
            out['color'] = clone(node['color'])
        return out

    if ntype in OPAQUE_TYPES:
        out = {'type': ntype}
        if _js_truthy(node.get('props')):
            out['props'] = clone(node['props'])
        if _js_truthy(node.get('color')):
            out['color'] = clone(node['color'])
        return out

    # Unknown node types are preserved as opaque text so files never crash the
    # editor, matching normalizeNode.
    return {
        'type': 'char',
        'value': '?',
        'role': 'symbol',
        'props': {'unknownNode': clone(node)},
    }


def normalize_ast(doc: Any) -> Dict[str, Any]:
    """Return the canonical ``math`` root for any accepted AST input.

    Accepts a ``math`` root, a bare ``row``, a node, a list of nodes or a
    string; anything else becomes an empty equation.  Mirrors
    ``normalizeMath`` in ``app/js/core/ast.js``.
    """
    if not isinstance(doc, dict):
        if isinstance(doc, list):
            return create_math(doc)
        if doc is None:
            return create_math([])
        return create_math([doc])
    if doc.get('type') != 'math':
        if doc.get('type') == 'row' and isinstance(doc.get('children'), list):
            return create_math(doc['children'])
        return create_math([doc])
    raw_children = doc.get('children')
    children: List[Dict[str, Any]] = []
    if isinstance(raw_children, list):
        for child in raw_children:
            if _js_truthy(child):
                children.append(normalize_node(child))
    out: Dict[str, Any] = {
        'version': AST_VERSION,
        'type': 'math',
        'style': 'inline' if doc.get('style') == 'inline' else 'display',
        'children': children,
    }
    metadata = doc.get('metadata')
    if isinstance(metadata, (dict, list)):
        out['metadata'] = clone(metadata)
    return out


def create_math(children: Optional[Sequence[Any]] = None, style: str = 'display',
                metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Construct a canonical ``math`` root."""
    doc: Dict[str, Any] = {
        'version': AST_VERSION,
        'type': 'math',
        'style': 'inline' if style == 'inline' else 'display',
        'children': clone(list(children or [])),
    }
    if metadata:
        doc['metadata'] = clone(metadata)
    return normalize_ast(doc)


def canonical_json(value: Any) -> str:
    """Deterministic JSON with sorted object keys and no whitespace.

    Matches ``canonicalJson`` in ``app/js/core/ast.js`` for JSON values.
    """
    if value is None:
        return 'null'
    if value is True:
        return 'true'
    if value is False:
        return 'false'
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return _js_number(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return '[' + ','.join(canonical_json(item) for item in value) + ']'
    if isinstance(value, dict):
        items = []
        for key in sorted(value.keys(), key=lambda k: str(k)):
            items.append(json.dumps(str(key), ensure_ascii=False) + ':' + canonical_json(value[key]))
        return '{' + ','.join(items) + '}'
    return json.dumps(str(value), ensure_ascii=False)


def canonical_hash(doc: Any) -> str:
    """SHA-256 of the canonical JSON of the normalised AST."""
    payload = canonical_json(normalize_ast(doc))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def json_pointer(parts: Sequence[Any]) -> str:
    """Build an RFC 6901 JSON pointer from path tokens."""
    if not parts:
        return ''
    escaped = [str(p).replace('~', '~0').replace('/', '~1') for p in parts]
    return '/' + '/'.join(escaped)


def pointer_parts(pointer: str) -> List[str]:
    """Split a JSON pointer back into unescaped tokens."""
    if not pointer:
        return []
    if pointer.startswith('/'):
        pointer = pointer[1:]
    return [part.replace('~1', '/').replace('~0', '~') for part in pointer.split('/')]


def _iter_container(node: Dict[str, Any], path: List[Any]) -> Iterator[Tuple[List[Any], Dict[str, Any]]]:
    ntype = node.get('type')
    if ntype in ('math', 'row'):
        children = node.get('children')
        if isinstance(children, list):
            for index, child in enumerate(children):
                if isinstance(child, dict):
                    yield from _walk_node(child, path + ['children', index])
    elif ntype == 'template' or ntype in UNARY_TYPES:
        slots = node.get('slots')
        if isinstance(slots, list):
            for s_index, slot in enumerate(slots):
                if isinstance(slot, list):
                    for index, child in enumerate(slot):
                        if isinstance(child, dict):
                            yield from _walk_node(child, path + ['slots', s_index, index])
    elif ntype == 'matrix':
        rows = node.get('rows')
        if isinstance(rows, list):
            for r_index, row in enumerate(rows):
                cells = row.get('cells') if isinstance(row, dict) else row
                if isinstance(cells, list):
                    for c_index, cell in enumerate(cells):
                        if isinstance(cell, list):
                            for index, child in enumerate(cell):
                                if isinstance(child, dict):
                                    yield from _walk_node(
                                        child, path + ['rows', r_index, 'cells', c_index, index])
    elif ntype == 'pile':
        rows = node.get('rows')
        if isinstance(rows, list):
            for r_index, row in enumerate(rows):
                if isinstance(row, list):
                    for index, child in enumerate(row):
                        if isinstance(child, dict):
                            yield from _walk_node(child, path + ['rows', r_index, index])


def _walk_node(node: Dict[str, Any], path: List[Any]) -> Iterator[Tuple[List[Any], Dict[str, Any]]]:
    yield path, node
    yield from _iter_container(node, path)


def iter_nodes(doc: Any) -> Iterator[Tuple[List[Any], Dict[str, Any]]]:
    """Yield ``(path, node)`` pairs in document order for a normalised or raw AST."""
    root = normalize_ast(doc) if not (isinstance(doc, dict) and doc.get('type') == 'math') else doc
    yield from _walk_node(root, [])


def _check_slots(slots: Any, path: List[Any], errors: List[str], warnings: List[str]) -> None:
    if not isinstance(slots, list):
        errors.append(f'{json_pointer(path)}: slots must be an array')
        return
    for s_index, slot in enumerate(slots):
        if not isinstance(slot, list):
            errors.append(f'{json_pointer(path + ["slots", s_index])}: slot must be an array')
            continue
        for index, item in enumerate(slot):
            if not isinstance(item, (dict, str, list)):
                errors.append(f'{json_pointer(path + ["slots", s_index, index])}: node must be an object, string or array')


def _validate_node(node: Any, path: List[Any], errors: List[str], warnings: List[str]) -> None:
    if isinstance(node, str):
        return
    if isinstance(node, list):
        for index, item in enumerate(node):
            _validate_node(item, path + [index], errors, warnings)
        return
    if not isinstance(node, dict):
        errors.append(f'{json_pointer(path)}: node must be an object')
        return
    ntype = node.get('type')
    if ntype not in KNOWN_TYPES:
        errors.append(f'{json_pointer(path)}: unknown node type {ntype!r}')
        return
    if ntype == 'row':
        children = node.get('children')
        if not isinstance(children, list):
            errors.append(f'{json_pointer(path)}: row.children must be an array')
        else:
            for index, child in enumerate(children):
                _validate_node(child, path + ['children', index], errors, warnings)
        return
    if ntype == 'char':
        value = node.get('value')
        if not isinstance(value, str):
            errors.append(f'{json_pointer(path)}: char.value must be a string')
        role = node.get('role')
        if role is not None and role not in ROLE_SET:
            errors.append(f'{json_pointer(path)}: unknown role {role!r}')
        props = node.get('props')
        if props is not None and not isinstance(props, dict):
            errors.append(f'{json_pointer(path)}: char.props must be an object')
        if value == '':
            warnings.append(f'{json_pointer(path)}: empty char node')
        return
    if ntype == 'text':
        if not isinstance(node.get('text'), str):
            errors.append(f'{json_pointer(path)}: text.text must be a string')
        role = node.get('role')
        if role is not None and role not in ROLE_SET:
            errors.append(f'{json_pointer(path)}: unknown role {role!r}')
        return
    if ntype == 'space':
        width = node.get('width')
        if width is not None and width not in ('thin', 'medium', 'thick', 'quad', 'negthin', 'custom'):
            errors.append(f'{json_pointer(path)}: unknown space width {width!r}')
        return
    if ntype == 'template':
        if not isinstance(node.get('template'), str) or not node.get('template'):
            errors.append(f'{json_pointer(path)}: template.name must be a non-empty string')
        _check_slots(node.get('slots'), path, errors, warnings)
        if not isinstance(node.get('props', {}), dict):
            errors.append(f'{json_pointer(path)}: template.props must be an object')
        slots = node.get('slots')
        if isinstance(slots, list):
            for s_index, slot in enumerate(slots):
                if isinstance(slot, list):
                    for index, item in enumerate(slot):
                        _validate_node(item, path + ['slots', s_index, index], errors, warnings)
        return
    if ntype in UNARY_TYPES:
        _check_slots(node.get('slots'), path, errors, warnings)
        slots = node.get('slots')
        if isinstance(slots, list):
            for s_index, slot in enumerate(slots):
                if isinstance(slot, list):
                    for index, item in enumerate(slot):
                        _validate_node(item, path + ['slots', s_index, index], errors, warnings)
        return
    if ntype == 'matrix':
        rows = node.get('rows')
        if not isinstance(rows, list):
            errors.append(f'{json_pointer(path)}: matrix.rows must be an array')
            return
        for r_index, row in enumerate(rows):
            if isinstance(row, dict):
                cells = row.get('cells')
            elif isinstance(row, list):
                cells = row
            else:
                cells = None
            if not isinstance(cells, list):
                errors.append(f'{json_pointer(path + ["rows", r_index])}: matrix row needs a cells array')
                continue
            for c_index, cell in enumerate(cells):
                if not isinstance(cell, list):
                    errors.append(f'{json_pointer(path + ["rows", r_index, "cells", c_index])}: cell must be an array')
                    continue
                for index, item in enumerate(cell):
                    _validate_node(item, path + ['rows', r_index, 'cells', c_index, index], errors, warnings)
        return
    if ntype == 'pile':
        rows = node.get('rows')
        if not isinstance(rows, list):
            errors.append(f'{json_pointer(path)}: pile.rows must be an array')
            return
        for r_index, row in enumerate(rows):
            if not isinstance(row, list):
                errors.append(f'{json_pointer(path + ["rows", r_index])}: pile row must be an array')
                continue
            for index, item in enumerate(row):
                _validate_node(item, path + ['rows', r_index, index], errors, warnings)
        return
    # Opaque nodes (chem-structure, orbital, lewis) carry their data in props.
    props = node.get('props')
    if props is not None and not isinstance(props, dict):
        errors.append(f'{json_pointer(path)}: props must be an object')


def validate_ast(doc: Any) -> Dict[str, Any]:
    """Validate raw AST structure and report errors with JSON pointers."""
    errors: List[str] = []
    warnings: List[str] = []
    if not isinstance(doc, dict):
        errors.append('/: root must be an object')
        return {'ok': False, 'errors': errors, 'warnings': warnings, 'node_count': 0}
    if doc.get('type') != 'math':
        errors.append('/: root must be type "math"')
    if not isinstance(doc.get('children'), list):
        errors.append('/children: must be an array')
    else:
        for index, child in enumerate(doc['children']):
            _validate_node(child, ['children', index], errors, warnings)
    style = doc.get('style')
    if style is not None and style not in ('display', 'inline'):
        errors.append('/style: must be "display" or "inline"')
    node_count = sum(1 for _ in iter_nodes(normalize_ast(doc)))
    return {'ok': not errors, 'errors': errors, 'warnings': warnings, 'node_count': node_count}


__all__ = [
    'AST_VERSION', 'ROLES', 'ROLE_SET', 'BINARY', 'RELATION', 'OPEN', 'CLOSE',
    'PUNCT', 'BIGOPS', 'UNARY_TYPES', 'OPAQUE_TYPES', 'KNOWN_TYPES',
    'clone', 'classify_role', 'char', 'text', 'space', 'normalize_node',
    'normalize_ast', 'create_math', 'canonical_json', 'canonical_hash',
    'json_pointer', 'pointer_parts', 'iter_nodes', 'validate_ast',
]
