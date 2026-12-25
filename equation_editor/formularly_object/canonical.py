"""Canonical JSON serialisation and the four content hashes.

The same bytes must come out of the Python editor, the browser editor and any
other tool that rewrites an equation, so the serialisation rules are fixed
here and nowhere else:

* object keys are sorted by Unicode code point;
* no whitespace between tokens (``,`` and ``:`` only);
* UTF-8 text with no unnecessary ``\\u`` escapes;
* integral numbers are written without a decimal point (``12`` not ``12.0``);
* other numbers use the shortest decimal form that round-trips, with a
  lower-case ``e`` exponent and no leading zero in the exponent.

The hashes are SHA-256 over those bytes:

``ast``       the editor AST exactly as stored;
``semantic``  the AST with presentation-only attributes removed, so a host
              that rewrites run formatting does not look like an edit;
``format``    the presentation attributes (colour, box fill/stroke, font size,
              DPI) in document order;
``payload``   the complete payload with ``hashes.payload`` itself left out,
              which makes the payload self-checking.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, Dict, List, Optional

from . import constants as C


class CanonicalJSONError(ValueError):
    """Raised when a value cannot be serialised into canonical JSON."""


_EXPONENT_RE = re.compile(r"e([+-])0*(\d+)")


def _format_float(value: float) -> str:
    if not math.isfinite(value):
        raise CanonicalJSONError("non-finite numbers are not valid in an equation payload")
    if value == 0.0:
        return "0"
    if value.is_integer() and abs(value) < 1e21:
        return str(int(value))
    text = repr(float(value))
    return _EXPONENT_RE.sub(lambda m: "e" + ("-" if m.group(1) == "-" else "+") + m.group(2), text)


def canonical_json(value: Any, *, _depth: int = 0) -> str:
    """Return the canonical JSON text for ``value``."""
    if _depth > 512:
        raise CanonicalJSONError("value is nested too deeply")
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return _format_float(value)
    if isinstance(value, str):
        if "\x00" in value:
            raise CanonicalJSONError("NUL characters are not allowed in payload strings")
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(canonical_json(v, _depth=_depth + 1) for v in value) + "]"
    if isinstance(value, dict):
        parts: List[str] = []
        for key in sorted(value):
            if not isinstance(key, str):
                raise CanonicalJSONError(f"object key {key!r} is not a string")
            if "\x00" in key:
                raise CanonicalJSONError("NUL characters are not allowed in object keys")
            parts.append(json.dumps(key, ensure_ascii=False) + ":" + canonical_json(value[key], _depth=_depth + 1))
        return "{" + ",".join(parts) + "}"
    raise CanonicalJSONError(f"cannot serialise {type(value).__name__} to canonical JSON")


def canonical_bytes(value: Any) -> bytes:
    return canonical_json(value).encode("utf-8")


def sha256_hex(data: Any) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError(f"sha256_hex expects bytes or str, not {type(data).__name__}")
    return hashlib.sha256(bytes(data)).hexdigest()


# ---------------------------------------------------------------------------
# Projections
# ---------------------------------------------------------------------------

def _presentation_attrs(node: Dict[str, Any]) -> Dict[str, Any]:
    attrs: Dict[str, Any] = {}
    for key in C.PRESENTATION_NODE_KEYS:
        if key in node and node[key] is not None:
            attrs[key] = node[key]
    props = node.get("props")
    if isinstance(props, dict):
        for key in C.PRESENTATION_PROP_KEYS:
            if key in props and props[key] is not None:
                attrs["props." + key] = props[key]
    return attrs


def _without_presentation(value: Any) -> Any:
    if isinstance(value, list):
        return [_without_presentation(v) for v in value]
    if not isinstance(value, dict):
        return value
    out: Dict[str, Any] = {}
    for key, item in value.items():
        if key in C.PRESENTATION_NODE_KEYS:
            continue
        if key == "metadata":
            # Annotation (titles, ids, timestamps) is not part of the maths.
            continue
        if key == "props" and isinstance(item, dict):
            kept = {k: _without_presentation(v) for k, v in item.items()
                    if k not in C.PRESENTATION_PROP_KEYS}
            if kept:
                out[key] = kept
            continue
        out[key] = _without_presentation(item)
    return out


def semantic_projection(ast: Dict[str, Any]) -> Dict[str, Any]:
    """AST with presentation-only attributes removed.

    Math-alphabet ``style`` on characters (doubled-struck, fraktur, script,
    bold, ...) stays because it changes the letter that is printed.  Matrix
    partition line styles, fence kinds, templates, roles and text all stay.
    """
    projected = _without_presentation(ast)
    if isinstance(projected, dict):
        projected.pop("metadata", None)
    return projected


def _walk_presentation(node: Any, path: str, out: List[Dict[str, Any]]) -> None:
    if isinstance(node, list):
        for i, child in enumerate(node):
            _walk_presentation(child, f"{path}.{i}" if path else str(i), out)
        return
    if not isinstance(node, dict):
        return
    attrs = _presentation_attrs(node)
    if attrs:
        out.append({"path": path or "root", "attrs": attrs})
    for key in ("children", "slots", "rows"):
        if key in node:
            _walk_presentation(node[key], f"{path}.{key}" if path else key, out)


def format_projection(ast: Dict[str, Any], *, style: Optional[Dict[str, Any]] = None,
                      render: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Presentation attributes in document order plus render-level formatting.

    Sizes and baselines are geometry and live in their own fields; only the
    choices a user can restyle (font size, colour, DPI) participate here.
    """
    nodes: List[Dict[str, Any]] = []
    _walk_presentation(ast, "", nodes)
    render_bits: Dict[str, Any] = {}
    if isinstance(render, dict):
        for key in ("font_size_pt", "color", "dpi"):
            if key in render and render[key] is not None:
                render_bits[key] = render[key]
    return {"nodes": nodes, "style": style or {}, "render": render_bits}


# ---------------------------------------------------------------------------
# Hashes
# ---------------------------------------------------------------------------

def ast_hash(ast: Dict[str, Any]) -> str:
    return sha256_hex(canonical_json(ast))


def semantic_hash(ast: Dict[str, Any]) -> str:
    return sha256_hex(canonical_json(semantic_projection(ast)))


def format_hash(ast: Dict[str, Any], *, style: Optional[Dict[str, Any]] = None,
                render: Optional[Dict[str, Any]] = None) -> str:
    return sha256_hex(canonical_json(format_projection(ast, style=style, render=render)))


def payload_hash(payload: Dict[str, Any]) -> str:
    """SHA-256 of the payload with ``hashes.payload`` removed.

    The ``hashes`` object is always present in the hashed form (an empty
    object when no other digest has been stamped), which keeps the rule easy
    to reproduce in another language.
    """
    body = dict(payload)
    hashes = dict(body.get("hashes") or {})
    hashes.pop("payload", None)
    body["hashes"] = hashes
    return sha256_hex(canonical_json(body))
