"""Canonical Formularly equation object payload (server-side mirror).

The browser builds and edits this payload in ``app/js/core/equation-object.js``.
This module mirrors the same canonical JSON, hashes, revision rules, render
metrics, SVG transport and settings validation so the local server can parse,
update and convert equation objects produced by the editor without changing
their identity or hashes.

Payload layout::

    {
      "format": "formularly-equation", "version": 1,
      "id": "eq_XXXXXXXXXXXX", "rev": 1, "kind": "display" | "inline",
      "source": "editor", "created": "<ISO>", "updated": "<ISO>",
      "ast": {...}, "latex": "...",
      "style": {"fontSize": 12, "color": "#111827"},
      "numbering": null,
      "render": {"width_pt": ..., "height_pt": ..., "depth_pt": ...,
                 "font_size_pt": ..., "dpi": 600, "color": "#111827",
                 "width_twips": ..., ...},
      "metadata": {"title": "...", ...},
      "assets": {}, "extra": {},
      "hashes": {"ast": "...", "semantic": "...", "format": "...", "payload": "..."}
    }

``hashes.semantic`` strips presentation-only attributes and metadata, so a
host that rewrites run formatting is not treated as editing the maths;
``hashes.format`` covers presentation attributes, style and the restyleable
render bits; ``hashes.payload`` covers the complete payload with itself
removed. All hashes are SHA-256 over the canonical JSON encoding.
"""
from __future__ import annotations

import copy
import datetime as _dt
import hashlib
import json
import math
import os
import re
import secrets
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

PAYLOAD_FORMAT = "formularly-equation"
SCHEMA = PAYLOAD_FORMAT
PAYLOAD_VERSION = 1
PICTURE_SCHEMA = "formularly.equation.picture/1"
DEFAULT_STYLE = {"fontSize": 12, "color": "#111827"}
SVG_METADATA_ID = "formularly-equation"
SVG_METADATA_FORMAT = "application/vnd.formularly.equation+json"
EQUATION_MIME = "application/x-formularly-equation+json"

EMU_PER_PT = 12700
TWIPS_PER_PT = 20
HALF_POINTS_PER_PT = 2

SOURCES = ("editor", "word", "powerpoint", "import", "legacy-omml", "clipboard", "orphan")

ID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ID_RE = re.compile(r"^eq_[0-9A-HJKMNP-TV-Z]{12}$")
_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$", re.I
)
_LEGACY_SCHEMAS = {"formularly.equation/1", "formularly.equation", "eqe.equation/1"}
_PRESENTATION_NODE_KEYS = ("color",)
_PRESENTATION_PROP_KEYS = (
    "fill", "stroke", "border", "color", "size", "font", "opacity",
    "lineWidth", "padding", "background", "alignMark",
)
_PRESENTATION_PROP_SET = set(_PRESENTATION_PROP_KEYS)
_HASH_KEYS = ("ast", "semantic", "format", "payload")
_EXPONENT_RE = re.compile(r"e([+-])0*(\d+)")

ROLES = {
    "variable", "function", "number", "text", "vector", "matrix", "tensor",
    "symbol", "operator", "relation", "open", "close", "punctuation", "space",
    "chem", "chem-state", "mono", "sans", "blackboard", "fraktur", "script",
}

_BINARY = set("+−-±∓×÷·⋅∗*∘∙⊕⊖⊗⊘⊙∪∩∨∧∖⊎⊂⊃⊆⊇")
_RELATION = set("=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺")
_OPEN = set("([{⟨⌊⌈⟦‖|")
_CLOSE = set(")]}⟩⌋⌉⟧")
_PUNCT = set(",;:")
_BIGOPS = set("∑∏∐∫∬∭∮∯∰⋃⋂⋁⋀⨁⨂⨀⨄⨆")
_GREEK_LOWER = set("αβγδεζηθικλμνξοπρστυφχψωϑϕϖϰϱϵ")
_GREEK_UPPER = set("ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ")


class EquationObjectError(ValueError):
    """Validation error with a stable short code."""

    def __init__(self, code: str, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


# ---------------------------------------------------------------------------
# Canonical JSON and hashing
# ---------------------------------------------------------------------------

def _format_float(value: float) -> str:
    if not math.isfinite(value):
        raise ValueError("non-finite numbers are not valid in an equation payload")
    if value == 0.0:
        return "0"
    if value.is_integer() and abs(value) < 1e21:
        return str(int(value))
    text = repr(float(value))
    return _EXPONENT_RE.sub(lambda m: "e" + ("-" if m.group(1) == "-" else "+") + m.group(2), text)


def canonical_json(value: Any) -> str:
    """Serialise like the browser's canonicalJson()."""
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
            raise ValueError("NUL characters are not allowed in payload strings")
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(canonical_json(item) for item in value) + "]"
    if isinstance(value, dict):
        parts: List[str] = []
        for key in sorted(value):
            if not isinstance(key, str):
                raise TypeError(f"object key {key!r} is not a string")
            if "\x00" in key:
                raise ValueError("NUL characters are not allowed in object keys")
            parts.append(json.dumps(key, ensure_ascii=False) + ":" + canonical_json(value[key]))
        return "{" + ",".join(parts) + "}"
    raise TypeError(f"cannot serialise {type(value).__name__} to canonical JSON")


def sha256_hex(text: Any) -> str:
    if isinstance(text, (bytes, bytearray)):
        return hashlib.sha256(bytes(text)).hexdigest()
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Identity, time and style
# ---------------------------------------------------------------------------

def new_equation_id() -> str:
    return "eq_" + "".join(secrets.choice(ID_ALPHABET) for _ in range(12))


def is_valid_equation_id(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    return bool(_ID_RE.match(value) or _UUID_RE.match(value))


def utcnow() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def iso_now(now: Any = None) -> str:
    if now is None:
        return utcnow()
    if isinstance(now, _dt.datetime):
        value = now.astimezone(_dt.timezone.utc) if now.tzinfo else now.replace(tzinfo=_dt.timezone.utc)
        return value.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    if isinstance(now, (int, float)) and not isinstance(now, bool):
        return _dt.datetime.fromtimestamp(float(now) / 1000.0, _dt.timezone.utc).replace(
            microsecond=0
        ).isoformat().replace("+00:00", "Z")
    return str(now)


def normalize_style(style: Any) -> Dict[str, Any]:
    source = style if isinstance(style, dict) else {}
    out: Dict[str, Any] = dict(DEFAULT_STYLE)
    size = source.get("fontSize")
    if size is not None and not isinstance(size, bool):
        try:
            size_num = float(size)
        except (TypeError, ValueError):
            size_num = float("nan")
        if math.isfinite(size_num) and 0 < size_num <= 144:
            out["fontSize"] = round(size_num * 100) / 100
    color = source.get("color")
    if isinstance(color, str) and color.strip():
        out["color"] = color.strip()
    for key, value in source.items():
        if key in ("fontSize", "color") or value is None:
            continue
        out[key] = copy.deepcopy(value)
    return out


def _clone(value: Any) -> Any:
    return copy.deepcopy(value)


def _clone_object(value: Any) -> Dict[str, Any]:
    return copy.deepcopy(value) if isinstance(value, dict) else {}


# ---------------------------------------------------------------------------
# AST normalisation (mirrors app/js/core/ast.js)
# ---------------------------------------------------------------------------

def classify_role(value: Any) -> str:
    ch = "" if value is None else str(value)
    if not ch:
        return "symbol"
    if ch == " ":
        return "space"
    if any(c in "0123456789" for c in ch):
        return "number"
    if any(c in _BIGOPS for c in ch):
        return "operator"
    if any(c in _BINARY for c in ch):
        return "operator"
    if any(c in _RELATION for c in ch):
        return "relation"
    if any(c in _OPEN for c in ch):
        return "open"
    if any(c in _CLOSE for c in ch):
        return "close"
    if any(c in _PUNCT for c in ch):
        return "punctuation"
    if any(c in _GREEK_LOWER or c in _GREEK_UPPER for c in ch):
        return "variable"
    if any(unicodedata.category(c).startswith("L") for c in ch):
        return "variable"
    return "symbol"


def _char(value: Any, role: Optional[str] = None, opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    text = "" if value is None else str(value)
    out: Dict[str, Any] = {
        "type": "char",
        "value": text,
        "role": role if role in ROLES else classify_role(text),
    }
    opts = opts or {}
    if opts.get("style"):
        out["style"] = opts["style"]
    if opts.get("color"):
        out["color"] = opts["color"]
    if isinstance(opts.get("props"), dict) and opts["props"]:
        out["props"] = _clone(opts["props"])
    return out


def normalize_node(node: Any) -> Dict[str, Any]:
    if isinstance(node, str):
        return _char(node)
    if node is None or not isinstance(node, (dict, list)):
        return _char("?")
    if isinstance(node, list):
        return {"type": "row", "children": [normalize_node(item) for item in node]}
    node_type = node.get("type")
    if node_type == "row":
        return {"type": "row", "children": [normalize_node(item) for item in (node.get("children") or [])]}
    if node_type == "char":
        ch = node.get("value", node.get("char", ""))
        ch = "" if ch is None else str(ch)
        role = node.get("role")
        out: Dict[str, Any] = {
            "type": "char",
            "value": ch,
            "role": role if role in ROLES else classify_role(ch),
        }
        if node.get("style"):
            out["style"] = node["style"]
        if node.get("color"):
            out["color"] = node["color"]
        if isinstance(node.get("props"), dict) and node["props"]:
            out["props"] = _clone(node["props"])
        return out
    if node_type == "text":
        return {
            "type": "text",
            "text": "" if node.get("text") is None else str(node.get("text")),
            "role": node.get("role") if node.get("role") in ROLES else "text",
            **({"color": node["color"]} if node.get("color") else {}),
        }
    if node_type == "space":
        out = {"type": "space"}
        if node.get("width"):
            out["width"] = node["width"]
        if node.get("em") is not None:
            out["em"] = node["em"]
        if isinstance(node.get("props"), dict):
            out["props"] = _clone(node["props"])
        return out
    if node_type == "template":
        slots = node.get("slots")
        norm_slots = [
            [normalize_node(item) for item in slot] if isinstance(slot, list) else []
            for slot in (slots if isinstance(slots, list) else [])
        ]
        out = {
            "type": "template",
            "template": node.get("template") or "frac",
            "slots": norm_slots,
            "props": _clone(node.get("props") or {}),
        }
        if node.get("color"):
            out["color"] = node["color"]
        return out
    if node_type in ("matrix", "pile"):
        rows: List[Any] = []
        if node_type == "matrix":
            for raw_row in node.get("rows") or []:
                if isinstance(raw_row, list):
                    cells = raw_row
                elif isinstance(raw_row, dict):
                    cells = raw_row.get("cells") or []
                else:
                    cells = []
                rows.append({
                    "cells": [
                        [normalize_node(item) for item in cell] if isinstance(cell, list) else []
                        for cell in cells
                    ]
                })
        else:
            for raw_row in node.get("rows") or []:
                rows.append([normalize_node(item) for item in raw_row] if isinstance(raw_row, list) else [])
        out = {"type": node_type, "rows": rows, "props": _clone(node.get("props") or {})}
        if node.get("align"):
            out["align"] = node["align"]
        if node.get("colAligns") is not None:
            out["colAligns"] = _clone(node["colAligns"])
        if node.get("color"):
            out["color"] = node["color"]
        return out
    if node_type in ("accent", "overunder", "fence", "arrow", "box", "strike"):
        slots = node.get("slots")
        norm_slots = [
            [normalize_node(item) for item in slot] if isinstance(slot, list) else []
            for slot in (slots if isinstance(slots, list) else [])
        ]
        out = {"type": node_type, "slots": norm_slots, "props": _clone(node.get("props") or {})}
        if node.get("kind"):
            out["kind"] = node["kind"]
        if node.get("color"):
            out["color"] = node["color"]
        return out
    if node_type in ("chem-structure", "orbital", "lewis"):
        out = {"type": node_type}
        if isinstance(node.get("props"), dict):
            out["props"] = _clone(node["props"])
        if node.get("color"):
            out["color"] = node["color"]
        return out
    return {"type": "char", "value": "?", "role": "symbol", "props": {"unknownNode": _clone(node)}}


def _make_math(children: Iterable[Any], style: str = "display", metadata: Any = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "version": 1,
        "type": "math",
        "style": "inline" if style == "inline" else "display",
        "children": [normalize_node(item) for item in children if item],
    }
    if isinstance(metadata, dict):
        out["metadata"] = _clone(metadata)
    return out


def normalize_math(doc: Any) -> Dict[str, Any]:
    if not isinstance(doc, dict):
        if isinstance(doc, list):
            return _make_math(doc)
        if doc is None:
            return _make_math([])
        return _make_math([doc])
    if doc.get("type") != "math":
        if doc.get("type") == "row" and isinstance(doc.get("children"), list):
            return _make_math(doc["children"])
        return _make_math([doc])
    children = doc.get("children")
    return _make_math(
        children if isinstance(children, list) else [],
        style="inline" if doc.get("style") == "inline" else "display",
        metadata=doc.get("metadata") if isinstance(doc.get("metadata"), dict) else None,
    )


def validate_ast(doc: Any) -> Dict[str, Any]:
    errors: List[str] = []
    if not isinstance(doc, dict) or doc.get("type") != "math":
        errors.append('root must be type "math"')
    if not isinstance(doc.get("children") if isinstance(doc, dict) else None, list):
        errors.append("root.children must be an array")

    def walk(node: Any, path: List[str]) -> None:
        if not isinstance(node, dict):
            errors.append(f"node at {'.'.join(path)} is not an object")
            return
        if not node.get("type"):
            errors.append(f"node at {'.'.join(path)} missing type")
        node_type = node.get("type")
        if node_type == "char" and not isinstance(node.get("value"), str):
            errors.append(f"char at {'.'.join(path)} has non-string value")
        if node_type == "template" and not isinstance(node.get("slots"), list):
            errors.append(f"template at {'.'.join(path)} missing slots")
        if isinstance(node.get("slots"), list):
            for si, slot in enumerate(node["slots"]):
                if isinstance(slot, list):
                    for ni, child in enumerate(slot):
                        walk(child, path + ["slots", str(si), str(ni)])
        if isinstance(node.get("rows"), list):
            for ri, row in enumerate(node["rows"]):
                cells = row.get("cells") if isinstance(row, dict) else row
                if isinstance(cells, list):
                    for ci, cell in enumerate(cells):
                        if isinstance(cell, list):
                            for ni, child in enumerate(cell):
                                walk(child, path + ["rows", str(ri), "cells", str(ci), str(ni)])
        if isinstance(node.get("children"), list):
            for ni, child in enumerate(node["children"]):
                walk(child, path + ["children", str(ni)])

    if isinstance(doc, dict) and isinstance(doc.get("children"), list):
        for index, child in enumerate(doc["children"]):
            walk(child, ["children", str(index)])
    return {"ok": not errors, "errors": errors}


def validate_canonical_ast(doc: Any) -> Dict[str, Any]:
    errors: List[str] = []
    if not isinstance(doc, dict):
        return {"ok": False, "errors": ["ast.root_not_object"]}
    if doc.get("type") != "math":
        errors.append("ast.root_type")
    if doc.get("version") != 1 or isinstance(doc.get("version"), bool):
        errors.append("ast.root_version")
    if doc.get("style") not in ("display", "inline"):
        errors.append("ast.root_style")
    if not isinstance(doc.get("children"), list):
        errors.append("ast.root_children")
        return {"ok": False, "errors": errors}

    def walk(node: Any, path: str) -> None:
        if not isinstance(node, dict) or isinstance(node, list):
            errors.append(f"{path}.not_object")
            return
        if not isinstance(node.get("type"), str) or not node.get("type"):
            errors.append(f"{path}.missing_type")
        if node.get("type") == "char" and not isinstance(node.get("value"), str):
            errors.append(f"{path}.char_value")
        if node.get("type") == "template" and not isinstance(node.get("slots"), list):
            errors.append(f"{path}.template_slots")
        if isinstance(node.get("slots"), list):
            for si, slot in enumerate(node["slots"]):
                if isinstance(slot, list):
                    for ci, child in enumerate(slot):
                        walk(child, f"{path}.slots.{si}.{ci}")
        if isinstance(node.get("rows"), list):
            for ri, row in enumerate(node["rows"]):
                cells = row if isinstance(row, list) else (row.get("cells") if isinstance(row, dict) else None)
                if isinstance(cells, list):
                    for ci, cell in enumerate(cells):
                        if isinstance(cell, list):
                            for ni, child in enumerate(cell):
                                walk(child, f"{path}.rows.{ri}.{ci}.{ni}")
        if isinstance(node.get("children"), list):
            for ci, child in enumerate(node["children"]):
                walk(child, f"{path}.children.{ci}")

    for index, child in enumerate(doc["children"]):
        walk(child, f"ast.children.{index}")
    return {"ok": not errors, "errors": errors}


def _require_valid_ast(ast: Dict[str, Any]) -> Dict[str, Any]:
    check = validate_ast(ast)
    if not check["ok"]:
        raise EquationObjectError("invalid-ast", "Equation AST is not valid", {"errors": check["errors"]})
    return ast


def _assert_strict_ast(doc: Any, strict: bool) -> None:
    if not strict:
        return
    check = validate_canonical_ast(doc)
    if not check["ok"]:
        raise EquationObjectError("invalid-ast", "Equation AST is not valid", {"errors": check["errors"]})


# ---------------------------------------------------------------------------
# Hashing projections
# ---------------------------------------------------------------------------

def _without_presentation(value: Any) -> Any:
    if isinstance(value, list):
        return [_without_presentation(item) for item in value]
    if not isinstance(value, dict):
        return value
    out: Dict[str, Any] = {}
    for key, item in value.items():
        if key in _PRESENTATION_NODE_KEYS or key == "metadata":
            continue
        if key == "props" and isinstance(item, dict):
            kept = {
                k: _without_presentation(v) for k, v in item.items()
                if k not in _PRESENTATION_PROP_SET
            }
            if kept:
                out[key] = kept
            continue
        out[key] = _without_presentation(item)
    return out


def semantic_projection(ast: Any) -> Any:
    projected = _without_presentation(ast)
    if isinstance(projected, dict):
        projected.pop("metadata", None)
    return projected


def _presentation_attrs(node: Dict[str, Any]) -> Dict[str, Any]:
    attrs: Dict[str, Any] = {}
    for key in _PRESENTATION_NODE_KEYS:
        if node.get(key) is not None:
            attrs[key] = node[key]
    props = node.get("props")
    if isinstance(props, dict):
        for key in _PRESENTATION_PROP_KEYS:
            if props.get(key) is not None:
                attrs["props." + key] = props[key]
    return attrs


def _walk_presentation(node: Any, path: str, out: List[Dict[str, Any]]) -> None:
    if isinstance(node, list):
        for index, child in enumerate(node):
            _walk_presentation(child, f"{path}.{index}" if path else str(index), out)
        return
    if not isinstance(node, dict):
        return
    attrs = _presentation_attrs(node)
    if attrs:
        out.append({"path": path or "root", "attrs": attrs})
    for key in ("children", "slots", "rows"):
        if key in node:
            _walk_presentation(node[key], f"{path}.{key}" if path else key, out)


def format_projection(ast: Any, style: Any = None, render: Any = None) -> Dict[str, Any]:
    nodes: List[Dict[str, Any]] = []
    _walk_presentation(ast, "", nodes)
    render_bits: Dict[str, Any] = {}
    if isinstance(render, dict):
        for key in ("font_size_pt", "color", "dpi"):
            if render.get(key) is not None:
                render_bits[key] = render[key]
    return {"nodes": nodes, "style": style or {}, "render": render_bits}


def ast_hash(ast: Any) -> str:
    return sha256_hex(canonical_json(ast))


def semantic_hash(ast: Any) -> str:
    return sha256_hex(canonical_json(semantic_projection(ast)))


def format_hash(ast: Any, style: Any = None, render: Any = None) -> str:
    return sha256_hex(canonical_json(format_projection(ast, style=style, render=render)))


def payload_hash(payload: Dict[str, Any]) -> str:
    body = dict(payload)
    hashes = dict(body.get("hashes") or {})
    hashes.pop("payload", None)
    body["hashes"] = hashes
    return sha256_hex(canonical_json(body))


def _stamp_object(obj: Dict[str, Any]) -> Dict[str, Any]:
    hashes = {
        "ast": ast_hash(obj["ast"]),
        "semantic": semantic_hash(obj["ast"]),
        "format": format_hash(obj["ast"], obj.get("style"), obj.get("render")),
    }
    payload = {**obj, "hashes": dict(hashes)}
    hashes["payload"] = payload_hash(payload)
    obj["hashes"] = {key: hashes[key] for key in _HASH_KEYS}
    return obj


def _hashes_match_payload(obj: Dict[str, Any], stored: Any) -> bool:
    if not isinstance(stored, dict):
        return False
    if not all(isinstance(stored.get(key), str) and re.match(r"^[0-9a-f]{64}$", stored[key]) for key in _HASH_KEYS):
        return False
    if stored["ast"] != ast_hash(obj["ast"]):
        return False
    if stored["semantic"] != semantic_hash(obj["ast"]):
        return False
    if stored["format"] != format_hash(obj["ast"], obj.get("style"), obj.get("render")):
        return False
    basis = {
        **obj,
        "hashes": {"ast": stored["ast"], "semantic": stored["semantic"], "format": stored["format"]},
    }
    return stored["payload"] == payload_hash(basis)


def _prune_optional(obj: Dict[str, Any]) -> Dict[str, Any]:
    for key in ("metadata", "assets", "extra"):
        value = obj.get(key)
        if value is None or (isinstance(value, dict) and not value):
            obj.pop(key, None)
    if obj.get("numbering") is None:
        obj.pop("numbering", None)
    if obj.get("render") is None or (isinstance(obj.get("render"), dict) and not obj["render"]):
        obj.pop("render", None)
    if obj.get("latex") is None:
        obj.pop("latex", None)
    return obj


# ---------------------------------------------------------------------------
# Render metrics
# ---------------------------------------------------------------------------

def round_half_up(value: Any) -> int:
    v = float(value)
    if v >= 0:
        return int(math.floor(v + 0.5))
    return -int(math.floor(-v + 0.5))


def round_metric(value: Any, digits: int = 4) -> float:
    v = float(value)
    if not math.isfinite(v):
        return 0.0
    factor = 10 ** digits
    rounded = (-1 if v < 0 else 1) * math.floor(abs(v) * factor + 0.5) / factor
    return 0.0 if rounded == 0 else rounded


def render_derivations(render: Any) -> Dict[str, int]:
    if not isinstance(render, dict):
        return {}
    try:
        width = float(render["width_pt"])
        height = float(render["height_pt"])
        depth = float(render["depth_pt"])
    except (KeyError, TypeError, ValueError):
        return {}
    if not (math.isfinite(width) and math.isfinite(height) and math.isfinite(depth)):
        return {}
    dpi = render.get("dpi")
    if not isinstance(dpi, int) or isinstance(dpi, bool) or dpi <= 0:
        dpi = 600
    return {
        "width_twips": round_half_up(width * TWIPS_PER_PT),
        "height_twips": round_half_up(height * TWIPS_PER_PT),
        "depth_twips": round_half_up(depth * TWIPS_PER_PT),
        "width_emu": round_half_up(width * EMU_PER_PT),
        "height_emu": round_half_up(height * EMU_PER_PT),
        "depth_emu": round_half_up(depth * EMU_PER_PT),
        "baseline_half_points": -round_half_up(depth * HALF_POINTS_PER_PT),
        "pixel_width": max(1, round_half_up(width / 72.0 * dpi)),
        "pixel_height": max(1, round_half_up(height / 72.0 * dpi)),
    }


def normalise_render(render: Any) -> Dict[str, Any]:
    out = dict(render) if isinstance(render, dict) else {}
    out.update(render_derivations(out))
    return out


def make_render_record(width_pt: float, height_pt: float, depth_pt: float, *,
                       font_size_pt: float = 12.0, dpi: int = 600,
                       color: str = "#111827",
                       media: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    render: Dict[str, Any] = {
        "font_size_pt": round_metric(font_size_pt),
        "width_pt": round_metric(width_pt),
        "height_pt": round_metric(height_pt),
        "depth_pt": round_metric(depth_pt),
        "dpi": int(dpi),
        "color": color,
    }
    render = normalise_render(render)
    if media:
        render["media"] = dict(media)
    return render


def validate_render_record(render: Any) -> List[str]:
    if not isinstance(render, dict):
        return ["render.missing"]
    errors: List[str] = []
    for key in ("width_pt", "height_pt", "depth_pt", "font_size_pt"):
        value = render.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            errors.append(f"render.{key}")
    if errors:
        return errors
    width = float(render["width_pt"])
    height = float(render["height_pt"])
    depth = float(render["depth_pt"])
    font_size = float(render["font_size_pt"])
    if width <= 0:
        errors.append("render.width_nonpositive")
    if height <= 0:
        errors.append("render.height_nonpositive")
    if depth < 0:
        errors.append("render.depth_negative")
    if depth > height + 1e-6:
        errors.append("render.depth_exceeds_height")
    if font_size <= 0:
        errors.append("render.font_size_nonpositive")
    dpi = render.get("dpi", 600)
    if isinstance(dpi, bool) or not isinstance(dpi, int) or dpi <= 0:
        errors.append("render.dpi_invalid")
    for key, want in render_derivations(render).items():
        if key not in render:
            errors.append(f"render.{key}_missing")
        else:
            have = render[key]
            if isinstance(have, bool) or not isinstance(have, int):
                errors.append(f"render.{key}_type")
            elif have != want:
                errors.append(f"render.{key}_mismatch")
    color = render.get("color")
    if color is not None and (not isinstance(color, str) or not color):
        errors.append("render.color_invalid")
    return errors


# ---------------------------------------------------------------------------
# Latex and OMML bridges
# ---------------------------------------------------------------------------

def latex_of(doc: Any) -> str:
    from .ast_bridge import js_ast_to_latex

    return js_ast_to_latex(normalize_math(doc))


def to_word_omml(value: Any, display: Optional[bool] = None, wrap: bool = True) -> Dict[str, Any]:
    """Convert an equation object or AST to Word OMML (and LaTeX)."""
    from lxml import etree

    from .ast_bridge import js_ast_to_omml, js_ast_to_latex

    obj = None
    if isinstance(value, dict) and value.get("type") not in ("math", "row") and "ast" in value:
        obj = parse_equation_object(value, assign_missing_id=True)
        ast = obj["ast"]
        display_flag = (obj["kind"] != "inline") if display is None else bool(display)
        latex = obj.get("latex") or js_ast_to_latex(ast)
    else:
        ast = normalize_math(value)
        display_flag = (ast.get("style") != "inline") if display is None else bool(display)
        latex = js_ast_to_latex(ast)
    math_el = js_ast_to_omml(ast)
    m_ns = "http://schemas.openxmlformats.org/officeDocument/2006/math"
    w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    math_root = etree.Element("{%s}oMath" % m_ns, nsmap={"m": m_ns, "w": w_ns})
    for child in list(math_el):
        math_root.append(child)
    if not display_flag or not wrap:
        omml = etree.tostring(math_root, encoding="unicode")
    else:
        para = etree.Element("{%s}oMathPara" % m_ns, nsmap={"m": m_ns, "w": w_ns})
        para_pr = etree.SubElement(para, "{%s}oMathParaPr" % m_ns)
        jc = etree.SubElement(para_pr, "{%s}jc" % m_ns)
        jc.set("{%s}val" % m_ns, "centerGroup")
        para.append(math_root)
        omml = etree.tostring(para, encoding="unicode")
    return {"omml": omml, "display": display_flag, "latex": latex}


# ---------------------------------------------------------------------------
# Build / parse / update / duplicate
# ---------------------------------------------------------------------------

def _merged_style(style: Any = None, font_size: Any = None, color: Any = None) -> Dict[str, Any]:
    merged = _clone_object(style)
    if font_size is not None:
        merged["fontSize"] = font_size
    if color is not None:
        merged["color"] = color
    return normalize_style(merged)


def _merged_metadata(metadata: Any = None, title: Any = None, description: Any = None,
                     alt: Any = None) -> Dict[str, Any]:
    out = _clone_object(metadata)
    if title is not None:
        out["title"] = str(title)
    if description is not None:
        out["description"] = str(description)
    if alt is not None:
        out["alt"] = str(alt)
    return out


def build_equation_object(
    doc: Any,
    *,
    id: Optional[str] = None,
    rev: int = 1,
    kind: Optional[str] = None,
    source: str = "editor",
    latex: Any = None,
    style: Optional[Dict[str, Any]] = None,
    numbering: Any = None,
    render: Any = None,
    metadata: Optional[Dict[str, Any]] = None,
    assets: Optional[Dict[str, Any]] = None,
    extra: Optional[Dict[str, Any]] = None,
    created: Optional[str] = None,
    updated: Optional[str] = None,
    now: Any = None,
    title: Optional[str] = None,
    description: Optional[str] = None,
    alt: Optional[str] = None,
    font_size: Any = None,
    color: Any = None,
    strict: bool = False,
) -> Dict[str, Any]:
    """Build and stamp a canonical equation payload.

    The server mirror does not rasterize the equation, so callers that have
    layout metrics (from the editor or a renderer) pass ``render``; otherwise
    the field is omitted and strict render validation reports it as missing.
    """
    _assert_strict_ast(doc, strict)
    ast = _require_valid_ast(normalize_math(doc))
    stamp = iso_now(now)
    resolved_kind = "inline" if (kind == "inline" or (kind is None and ast.get("style") == "inline")) else "display"
    ast["style"] = resolved_kind
    eq_id = id or new_equation_id()
    if not is_valid_equation_id(eq_id):
        raise EquationObjectError("invalid-id", f"Not a valid equation id: {eq_id}")
    merged_style = _merged_style(style, font_size, color)
    merged_metadata = _merged_metadata(metadata, title, description, alt)
    try:
        rev_num = int(rev)
    except (TypeError, ValueError):
        rev_num = 1
    if rev_num < 1:
        rev_num = 1
    render_record: Optional[Dict[str, Any]] = None
    if isinstance(render, dict):
        render_record = normalise_render(render)
    obj: Dict[str, Any] = {
        "format": PAYLOAD_FORMAT,
        "version": PAYLOAD_VERSION,
        "id": eq_id,
        "rev": rev_num,
        "kind": resolved_kind,
        "source": "import" if source == "file" else str(source or "editor"),
        "created": str(created) if created else stamp,
        "updated": str(updated) if updated else stamp,
        "ast": ast,
        "latex": str(latex) if latex is not None else latex_of(ast),
        "style": merged_style,
        "numbering": _clone(numbering) if numbering is not None else None,
        "render": render_record,
        "metadata": merged_metadata,
        "assets": _clone_object(assets),
        "extra": _clone_object(extra),
    }
    return _stamp_object(_prune_optional(obj))


def _read_data_url_text(text: str) -> Optional[str]:
    match = re.match(r"^data:([^,]*?),(.*)$", str(text).strip(), re.S | re.I)
    if not match:
        return None
    meta, body = match.group(1), match.group(2)
    if ";base64" in meta.lower():
        import base64
        try:
            return base64.b64decode(body).decode("utf-8")
        except Exception:  # noqa: BLE001
            return None
    try:
        from urllib.parse import unquote

        return unquote(body)
    except Exception:  # noqa: BLE001
        return body


def _unescape_xml(text: str) -> str:
    return (
        str(text)
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
        .replace("&apos;", "'")
        .replace("&amp;", "&")
    )


def extract_equation_from_svg(svg: Any) -> Optional[Dict[str, Any]]:
    text = "" if svg is None else str(svg)
    specific = re.search(
        r"<metadata[^>]*id=[\"']" + re.escape(SVG_METADATA_ID) + r"[\"'][^>]*>([\s\S]*?)</metadata>",
        text,
        re.I,
    )
    generic = specific or re.search(r"<metadata[^>]*>([\s\S]*?)</metadata>", text, re.I)
    if not generic:
        return None
    body = _unescape_xml(generic.group(1)).strip()
    if not body:
        return None
    try:
        parsed = json.loads(body)
    except Exception:  # noqa: BLE001
        return None
    return parsed if isinstance(parsed, dict) else None


def extract_equation_from_text(text: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(text, str):
        return None
    trimmed = text.strip()
    if not trimmed:
        return None
    if re.match(r"^data:image/svg\+xml", trimmed, re.I):
        svg_text = _read_data_url_text(trimmed)
        return extract_equation_from_svg(svg_text) if svg_text else None
    if trimmed.startswith("{") or trimmed.startswith("["):
        try:
            parsed = json.loads(trimmed)
        except Exception:  # noqa: BLE001
            return None
        return parsed if isinstance(parsed, dict) else None
    if re.search(r"<svg[\s>]", trimmed, re.I):
        return extract_equation_from_svg(trimmed)
    return None


def _escape_xml(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def embed_equation_in_svg(svg: Any, equation: Any) -> str:
    obj = parse_equation_object(equation, assign_missing_id=False, render=False)
    payload = _escape_xml(canonical_json(obj))
    meta = (
        f'<metadata id="{SVG_METADATA_ID}" data-format="{SVG_METADATA_FORMAT}">'
        f"{payload}</metadata>"
    )
    out = "" if svg is None else str(svg)
    existing = re.compile(
        r"<metadata[^>]*id=[\"']" + re.escape(SVG_METADATA_ID) + r"[\"'][^>]*>[\s\S]*?</metadata>",
        re.I,
    )
    if existing.search(out):
        return existing.sub(lambda _match: meta, out, count=1)
    closing = re.compile(r"</svg>\s*$", re.I)
    if not closing.search(out):
        raise EquationObjectError("invalid-svg", "SVG has no closing </svg> element")
    return closing.sub(lambda _match: meta + "</svg>", out, count=1)


def _coerce_raw_payload(payload: Any) -> Dict[str, Any]:
    raw = payload
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            raise EquationObjectError("invalid-json", "Empty equation payload")
        if re.match(r"^data:image/svg\+xml", text, re.I):
            svg_text = _read_data_url_text(text)
            embedded = extract_equation_from_svg(svg_text) if svg_text else None
            if not embedded:
                raise EquationObjectError("no-payload", "SVG data URL contains no Formularly equation payload")
            raw = embedded
        elif text.startswith("{") or text.startswith("["):
            try:
                raw = json.loads(text)
            except Exception as exc:  # noqa: BLE001
                raise EquationObjectError("invalid-json", f"Equation payload is not valid JSON: {exc}") from exc
        elif re.search(r"<svg[\s>]", text, re.I):
            embedded = extract_equation_from_svg(text)
            if not embedded:
                raise EquationObjectError("no-payload", "SVG contains no Formularly equation payload")
            raw = embedded
        else:
            try:
                raw = json.loads(text)
            except Exception as exc:  # noqa: BLE001
                raise EquationObjectError("invalid-json", f"Equation payload is not valid JSON: {exc}") from exc
    if isinstance(raw, str):
        return _coerce_raw_payload(raw)
    if not isinstance(raw, dict):
        raise EquationObjectError("invalid-payload", "Equation payload must be a JSON object")
    if isinstance(raw.get("equation"), dict) and (
        raw.get("format") in (PAYLOAD_FORMAT, SCHEMA, PICTURE_SCHEMA, "formularly.equation/1")
        or raw.get("schema") in (SCHEMA, PICTURE_SCHEMA)
    ):
        raw = raw["equation"]
    return raw


def parse_equation_object(
    payload: Any,
    *,
    assign_missing_id: bool = False,
    now: Any = None,
    render: Any = None,
    strict: bool = False,
) -> Dict[str, Any]:
    raw = _coerce_raw_payload(payload)
    if raw.get("format") == "equation-editor" and raw.get("ast"):
        eq_id = raw.get("id") or new_equation_id()
        saved = raw.get("savedAt")
        return build_equation_object(
            raw["ast"],
            id=eq_id,
            kind=raw.get("kind"),
            style=raw.get("style"),
            source="import",
            latex=raw.get("latex"),
            title=raw.get("title"),
            description=raw.get("description"),
            created=saved,
            updated=saved,
            now=now,
            render=render if isinstance(render, dict) else None,
            strict=strict,
        )
    is_picture = raw.get("schema") == PICTURE_SCHEMA or raw.get("format") == PICTURE_SCHEMA
    schema = raw.get("schema")
    is_legacy = schema is not None and (schema in _LEGACY_SCHEMAS or schema == PAYLOAD_FORMAT)
    fmt = raw.get("format")
    if fmt is not None and fmt not in (PAYLOAD_FORMAT, PICTURE_SCHEMA) and not is_legacy:
        raise EquationObjectError("unsupported-format", f"Unsupported equation payload format: {fmt}")
    if schema is not None and schema != PAYLOAD_FORMAT and schema not in _LEGACY_SCHEMAS and not is_picture:
        raise EquationObjectError("unsupported-schema", f"Unsupported equation schema: {schema}")
    if raw.get("version") is not None:
        try:
            version = int(raw.get("version"))
        except (TypeError, ValueError):
            version = -1
        if version != PAYLOAD_VERSION:
            raise EquationObjectError("unsupported-version", f"Unsupported equation payload version: {raw.get('version')}")
    if not isinstance(raw.get("ast"), dict):
        raise EquationObjectError("invalid-ast", "Equation payload has no AST")
    _assert_strict_ast(raw["ast"], strict)
    ast = _require_valid_ast(normalize_math(raw["ast"]))
    eq_id = raw.get("id")
    if eq_id in (None, ""):
        if not assign_missing_id:
            raise EquationObjectError("invalid-id", "Equation payload has no id")
        eq_id = new_equation_id()
    if not is_valid_equation_id(eq_id):
        raise EquationObjectError("invalid-id", f"Not a valid equation id: {eq_id}")
    kind = raw.get("kind") if raw.get("kind") in ("inline", "display") else (
        "inline" if ast.get("style") == "inline" else "display"
    )
    ast["style"] = kind
    style = normalize_style(raw.get("style"))
    stamp = iso_now(now)
    metadata = _clone_object(raw.get("metadata"))
    legacy_extra = _clone_object(raw.get("extra"))
    if metadata.get("title") is None:
        if raw.get("title") is not None:
            metadata["title"] = str(raw["title"])
        elif legacy_extra.get("title") is not None:
            metadata["title"] = str(legacy_extra["title"])
    if metadata.get("description") is None:
        if raw.get("description") is not None:
            metadata["description"] = str(raw["description"])
        elif legacy_extra.get("description") is not None:
            metadata["description"] = str(legacy_extra["description"])
    legacy_extra.pop("title", None)
    legacy_extra.pop("description", None)
    extra = legacy_extra if (is_legacy or is_picture) else _clone_object(raw.get("extra"))
    try:
        rev = int(raw.get("rev", 1))
    except (TypeError, ValueError):
        rev = 1
    if rev < 1:
        rev = 1
    render_record: Optional[Dict[str, Any]] = None
    raw_render = raw.get("render")
    if render is False:
        if isinstance(raw_render, dict) and raw_render.get("width_pt") is not None:
            render_record = normalise_render(raw_render)
    elif isinstance(render, dict):
        render_record = normalise_render(render)
    elif (not is_legacy and isinstance(raw_render, dict)
          and raw_render.get("width_pt") is not None
          and raw_render.get("height_pt") is not None
          and raw_render.get("depth_pt") is not None):
        render_record = normalise_render(raw_render)
    source = str(raw["source"]) if raw.get("source") else "editor"
    if source == "file":
        source = "import"
    obj: Dict[str, Any] = {
        "format": PAYLOAD_FORMAT,
        "version": PAYLOAD_VERSION,
        "id": eq_id,
        "rev": rev,
        "kind": kind,
        "source": source,
        "created": str(raw["created"]) if raw.get("created") else stamp,
        "updated": str(raw["updated"]) if raw.get("updated") else stamp,
        "ast": ast,
        "latex": str(raw["latex"]) if raw.get("latex") is not None else latex_of(ast),
        "style": style,
        "numbering": _clone(raw.get("numbering")) if raw.get("numbering") is not None else None,
        "render": render_record,
        "metadata": metadata,
        "assets": _clone_object(raw.get("assets")),
        "extra": extra,
    }
    handled = {
        "format", "version", "id", "rev", "kind", "source", "created", "updated", "ast", "latex",
        "style", "numbering", "render", "metadata", "assets", "extra", "hashes",
        "schema", "semantic_hash", "format_hash", "anchor", "title", "description",
        "sha256", "ast_sha256", "equation",
    }
    for key, value in raw.items():
        if key in handled:
            continue
        obj[key] = _clone(value)
    _prune_optional(obj)
    stored_hashes = raw.get("hashes") if raw.get("format") == PAYLOAD_FORMAT else None
    if _hashes_match_payload(obj, stored_hashes):
        obj["hashes"] = {key: stored_hashes[key] for key in _HASH_KEYS}
        return obj
    return _stamp_object(obj)


def try_parse_equation_object(payload: Any, **kwargs: Any) -> Dict[str, Any]:
    try:
        return {"ok": True, "object": parse_equation_object(payload, **kwargs)}
    except EquationObjectError as exc:
        return {"ok": False, "error": {"code": exc.code, "message": exc.message, "details": exc.details}}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": {"code": "invalid-payload", "message": str(exc), "details": {}}}


def verify_equation_object(payload: Any) -> Dict[str, Any]:
    try:
        raw = _coerce_raw_payload(payload)
    except EquationObjectError as exc:
        return {
            "ok": False, "hash_valid": False, "hashes_present": False,
            "ast_match": False, "semantic_match": False, "format_match": False, "payload_match": False,
            "errors": [{"code": exc.code, "message": exc.message}],
        }
    errors: List[Dict[str, Any]] = []
    if raw.get("format") != PAYLOAD_FORMAT:
        errors.append({"code": "payload.format", "message": "format must be formularly-equation"})
    if raw.get("version") != PAYLOAD_VERSION or isinstance(raw.get("version"), bool):
        errors.append({"code": "payload.version", "message": "version must be 1"})
    if not is_valid_equation_id(raw.get("id")):
        errors.append({"code": "payload.id", "message": "id is not valid"})
    rev = raw.get("rev")
    if isinstance(rev, bool) or not isinstance(rev, int) or rev < 1:
        errors.append({"code": "payload.rev", "message": "rev must be a positive integer"})
    if raw.get("kind") not in ("inline", "display"):
        errors.append({"code": "payload.kind", "message": "kind must be inline or display"})
    ast_check = validate_canonical_ast(raw.get("ast"))
    if not ast_check["ok"]:
        errors.append({"code": "payload.ast", "message": "AST is not valid", "details": ast_check["errors"]})
    if "render" not in raw:
        errors.append({"code": "render.missing", "message": "payload has no render record"})
    else:
        for code in validate_render_record(raw.get("render")):
            errors.append({"code": "render.invalid", "message": f"{code} is invalid or inconsistent"})
    stored = raw.get("hashes") if isinstance(raw.get("hashes"), dict) else {}

    def is_hex(value: Any) -> bool:
        return isinstance(value, str) and bool(re.match(r"^[0-9a-f]{64}$", value))

    hashes_present = all(is_hex(stored.get(key)) for key in _HASH_KEYS)
    if not isinstance(raw.get("hashes"), dict):
        errors.append({"code": "payload.hashes_missing", "message": "payload has no hashes object"})
    else:
        for key in _HASH_KEYS:
            if not is_hex(stored.get(key)):
                errors.append({"code": "payload.hash_missing", "message": f"hashes.{key} is missing or invalid"})
    ast_match = semantic_match = format_match = payload_match = False
    try:
        ast = raw.get("ast")
        ast_match = is_hex(stored.get("ast")) and stored["ast"] == ast_hash(ast)
        semantic_match = is_hex(stored.get("semantic")) and stored["semantic"] == semantic_hash(ast)
        format_match = is_hex(stored.get("format")) and stored["format"] == format_hash(
            ast, raw.get("style"), raw.get("render")
        )
        payload_match = is_hex(stored.get("payload")) and stored["payload"] == payload_hash(raw)
        if is_hex(stored.get("ast")) and not ast_match:
            errors.append({"code": "hash.ast_mismatch", "message": "stored ast hash does not match the AST"})
        if is_hex(stored.get("semantic")) and not semantic_match:
            errors.append({"code": "hash.semantic_mismatch", "message": "stored semantic hash does not match the AST"})
        if is_hex(stored.get("format")) and not format_match:
            errors.append({"code": "hash.format_mismatch", "message": "stored format hash does not match the presentation"})
        if is_hex(stored.get("payload")) and not payload_match:
            errors.append({"code": "hash.payload_mismatch", "message": "stored payload hash does not match the payload contents"})
    except Exception as exc:  # noqa: BLE001
        errors.append({"code": "payload.serialisation", "message": str(exc)})
    return {
        "ok": not errors,
        "hash_valid": ast_match and semantic_match and format_match and payload_match,
        "hashes_present": hashes_present,
        "ast_match": ast_match,
        "semantic_match": semantic_match,
        "format_match": format_match,
        "payload_match": payload_match,
        "errors": errors,
    }


_UNSET = object()


def update_equation_object(
    existing: Any,
    ast_input: Any = None,
    *,
    now: Any = None,
    kind: Optional[str] = None,
    style: Optional[Dict[str, Any]] = None,
    metadata: Optional[Dict[str, Any]] = None,
    title: Any = _UNSET,
    description: Any = _UNSET,
    alt: Any = _UNSET,
    source: Any = _UNSET,
    force: bool = False,
    render: Any = None,
    extra: Optional[Dict[str, Any]] = None,
    numbering: Any = _UNSET,
    assets: Any = _UNSET,
    latex: Any = _UNSET,
    strict: bool = False,
) -> Dict[str, Any]:
    """Update an equation object's AST/metadata and apply revision rules.

    Metadata keyword arguments that are omitted keep the stored value; pass
    ``None`` to clear title, description or numbering. ``render=False`` keeps
    the stored render record (the browser recomputes it from the layout; the
    server mirror has no layout engine). Returns ``object``, ``changed``,
    ``format_changed``, ``metadata_changed``, ``revision_bumped`` and
    ``previous_rev``.
    """
    base = parse_equation_object(existing, assign_missing_id=False, render=False)
    next_input = ast_input
    if next_input is None:
        raise EquationObjectError("invalid-ast", "An AST is needed to update an equation object")
    if isinstance(next_input, dict) and next_input.get("type") not in ("math", "row") and "ast" in next_input:
        next_input = next_input["ast"]
    _assert_strict_ast(next_input, strict)
    ast = _require_valid_ast(normalize_math(next_input))
    resolved_kind = kind if kind in ("inline", "display") else base["kind"]
    ast["style"] = resolved_kind
    merged_style = dict(base.get("style") or {})
    if isinstance(style, dict):
        merged_style.update(style)
    merged_style = normalize_style(merged_style)
    new_metadata = _clone_object(base.get("metadata"))
    if isinstance(metadata, dict):
        new_metadata.update(_clone(metadata))
    if title is not _UNSET:
        if title is None:
            new_metadata.pop("title", None)
        else:
            new_metadata["title"] = str(title)
    if description is not _UNSET:
        if description is None:
            new_metadata.pop("description", None)
        else:
            new_metadata["description"] = str(description)
    if alt is not _UNSET:
        if alt is None:
            new_metadata.pop("alt", None)
        else:
            new_metadata["alt"] = str(alt)
    new_extra = _clone_object(base.get("extra"))
    if isinstance(extra, dict):
        new_extra.update(_clone(extra))
    if numbering is not _UNSET:
        new_numbering = None if numbering is None else _clone(numbering)
    else:
        new_numbering = base.get("numbering")
    new_source = base["source"] if source is _UNSET else str(source)
    new_assets = _clone_object(base.get("assets")) if assets is _UNSET else _clone_object(assets)
    if render is False:
        render_record = normalise_render(base["render"]) if isinstance(base.get("render"), dict) else None
    elif isinstance(render, dict):
        render_record = normalise_render(render)
    elif isinstance(base.get("render"), dict):
        render_record = normalise_render(base["render"])
    else:
        render_record = None
    sem = semantic_hash(ast)
    fmt = format_hash(ast, merged_style, render_record or {})
    stored = base.get("hashes") or {}
    changed = sem != stored.get("semantic")
    format_changed = fmt != stored.get("format")
    metadata_changed = (
        canonical_json(new_metadata) != canonical_json(base.get("metadata") or {})
        or canonical_json(new_extra) != canonical_json(base.get("extra") or {})
        or canonical_json(new_numbering) != canonical_json(base.get("numbering"))
        or new_source != base["source"]
        or canonical_json(new_assets) != canonical_json(base.get("assets") or {})
        or canonical_json(render_record or {}) != canonical_json(base.get("render") or {})
    )
    any_change = changed or format_changed or metadata_changed
    revision_bumped = changed or bool(force)
    stamp = iso_now(now)
    rev = base["rev"] + (1 if revision_bumped else 0)
    updated = stamp if (any_change or revision_bumped) else base["updated"]
    if latex is not _UNSET and latex is not None:
        next_latex = str(latex)
    elif changed:
        next_latex = latex_of(ast)
    else:
        next_latex = base.get("latex")
    out: Dict[str, Any] = {
        **base,
        "format": PAYLOAD_FORMAT,
        "version": PAYLOAD_VERSION,
        "id": base["id"],
        "rev": rev,
        "kind": resolved_kind,
        "source": new_source,
        "created": base["created"],
        "updated": updated,
        "ast": ast,
        "latex": next_latex,
        "style": merged_style,
        "numbering": new_numbering,
        "render": render_record,
        "metadata": new_metadata,
        "assets": new_assets,
        "extra": new_extra,
    }
    _stamp_object(_prune_optional(out))
    return {
        "object": out,
        "changed": changed,
        "format_changed": format_changed,
        "metadata_changed": metadata_changed,
        "revision_bumped": revision_bumped,
        "previous_rev": base["rev"],
    }


def duplicate_equation_object(existing: Any, *, id: Optional[str] = None, now: Any = None,
                              host: Optional[str] = None, source: Optional[str] = None) -> Dict[str, Any]:
    base = parse_equation_object(existing, assign_missing_id=False, render=False)
    stamp = iso_now(now)
    new_id = id or new_equation_id()
    if not is_valid_equation_id(new_id):
        raise EquationObjectError("invalid-id", f"Not a valid equation id: {new_id}")
    render_record = normalise_render(base["render"]) if isinstance(base.get("render"), dict) else None
    if render_record and isinstance(render_record.get("media"), dict):
        prefix = "ppt" if host in ("powerpoint", "pptx") else "word"
        media = {}
        for ext, part in render_record["media"].items():
            media[ext] = f"{prefix}/media/eqe_{new_id}.{ext}" if ext in ("png", "svg", "emf") else part
        render_record = {**render_record, "media": media}
    obj: Dict[str, Any] = {
        "format": PAYLOAD_FORMAT,
        "version": PAYLOAD_VERSION,
        "id": new_id,
        "rev": 1,
        "kind": base["kind"],
        "source": str(source) if source else base["source"],
        "created": stamp,
        "updated": stamp,
        "ast": _clone(base["ast"]),
        "latex": base.get("latex"),
        "style": normalize_style(base.get("style")),
        "numbering": _clone(base.get("numbering")),
        "render": render_record,
        "metadata": _clone_object(base.get("metadata")),
        "assets": _clone_object(base.get("assets")),
        "extra": _clone_object(base.get("extra")),
    }
    return _stamp_object(_prune_optional(obj))


def equation_to_office_meta(payload: Any, host: str = "word") -> Dict[str, Any]:
    obj = parse_equation_object(payload, assign_missing_id=False, render=False)
    display = obj["kind"] != "inline"
    converted = to_word_omml(obj, display=display)
    metadata = obj.get("metadata") or {}
    extra = obj.get("extra") or {}
    return {
        "id": obj["id"],
        "rev": obj["rev"],
        "schema": "eqe.equation/1",
        "host": "powerpoint" if host in ("powerpoint", "pptx") else "word",
        "display": display,
        "ast": _clone(obj["ast"]),
        "ommlSha256": sha256_hex(converted["omml"]),
        "sourceFormat": "eqe-json/1",
        "origin": metadata.get("origin") or extra.get("origin") or obj["source"] or "editor",
        "updatedAt": obj["updated"],
    }


def describe_equation_object(payload: Any) -> Dict[str, Any]:
    obj = parse_equation_object(payload, assign_missing_id=False, render=False)
    metadata = obj.get("metadata") or {}
    hashes = obj.get("hashes") or {}
    return {
        "id": obj["id"],
        "rev": obj["rev"],
        "kind": obj["kind"],
        "source": obj["source"],
        "title": metadata.get("title") or "",
        "description": metadata.get("description") or "",
        "latex": obj.get("latex") or "",
        "updated": obj["updated"],
        "semantic_hash": hashes.get("semantic"),
        "format_hash": hashes.get("format"),
        "payload_hash": hashes.get("payload"),
    }


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

OBJECT_SETTINGS_KEY = "formularly.objectSettings.v1"

DEFAULT_OBJECT_SETTINGS: Dict[str, Any] = {
    "openMode": "panel",
    "confirmConvertToWord": True,
    "defaultKind": "display",
    "defaultFontSize": 12,
    "defaultColor": "#111827",
    "showRevisions": False,
    "autoSaveDraft": True,
}


def validate_object_settings(patch: Any = None, base: Any = None) -> Tuple[Dict[str, Any], List[str]]:
    warnings: List[str] = []
    source = patch if isinstance(patch, dict) else {}
    out: Dict[str, Any] = dict(DEFAULT_OBJECT_SETTINGS)
    if isinstance(base, dict):
        for key in DEFAULT_OBJECT_SETTINGS:
            if key in base:
                out[key] = base[key]
    for key, value in source.items():
        if key not in DEFAULT_OBJECT_SETTINGS:
            warnings.append(f'Unknown setting "{key}" ignored')
            continue
        if key == "openMode":
            if value in ("panel", "window"):
                out["openMode"] = value
            else:
                warnings.append(f'openMode must be "panel" or "window"; using "{out["openMode"]}"')
        elif key == "defaultKind":
            if value in ("display", "inline"):
                out["defaultKind"] = value
            else:
                warnings.append(f'defaultKind must be "display" or "inline"; using "{out["defaultKind"]}"')
        elif key == "defaultFontSize":
            valid = False
            if not isinstance(value, bool):
                try:
                    size = float(value)
                    valid = math.isfinite(size) and 4 <= size <= 144
                except (TypeError, ValueError):
                    valid = False
            if valid:
                out[key] = round(size * 100) / 100
            else:
                warnings.append(f"defaultFontSize must be between 4 and 144; using {out['defaultFontSize']}")
        elif key == "defaultColor":
            if isinstance(value, str) and value.strip():
                out["defaultColor"] = value.strip()
            else:
                warnings.append("defaultColor must be a non-empty colour string")
        else:
            if isinstance(value, bool):
                out[key] = value
            else:
                warnings.append(f"{key} must be true or false; using {str(out[key]).lower()}")
    return out, warnings


class ObjectSettingsStore:
    """Persisted object settings, either in memory or in a UTF-8 JSON file."""

    def __init__(self, path: Optional[Any] = None):
        self.path = Path(path) if path else None
        self._settings: Optional[Dict[str, Any]] = None
        self.warnings: List[str] = []

    def load(self) -> Dict[str, Any]:
        raw: Any = {}
        if self.path and self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                raw = {}
                self.warnings = ["Stored object settings were not valid JSON; defaults restored"]
        if not isinstance(raw, dict):
            raw = {}
        settings, warnings = validate_object_settings(raw)
        self._settings = settings
        if warnings:
            self.warnings = warnings
        return dict(self._settings)

    def get(self) -> Dict[str, Any]:
        if self._settings is None:
            self.load()
        return dict(self._settings or DEFAULT_OBJECT_SETTINGS)

    def save(self, patch: Any = None) -> Dict[str, Any]:
        settings, warnings = validate_object_settings(patch, self.get())
        self._settings = settings
        self.warnings = warnings
        if self.path:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
                tmp.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                os.replace(tmp, self.path)
            except Exception:  # noqa: BLE001
                self.warnings = [*self.warnings, "Settings could not be persisted; kept for this session"]
        return dict(self._settings)

    def reset(self) -> Dict[str, Any]:
        self._settings = dict(DEFAULT_OBJECT_SETTINGS)
        self.warnings = []
        if self.path:
            try:
                self.path.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
        return dict(self._settings)


__all__ = [
    "PAYLOAD_FORMAT",
    "SCHEMA",
    "PAYLOAD_VERSION",
    "PICTURE_SCHEMA",
    "DEFAULT_STYLE",
    "SVG_METADATA_ID",
    "SVG_METADATA_FORMAT",
    "EQUATION_MIME",
    "EMU_PER_PT",
    "TWIPS_PER_PT",
    "HALF_POINTS_PER_PT",
    "SOURCES",
    "EquationObjectError",
    "canonical_json",
    "sha256_hex",
    "new_equation_id",
    "is_valid_equation_id",
    "utcnow",
    "iso_now",
    "normalize_style",
    "classify_role",
    "normalize_node",
    "normalize_math",
    "validate_ast",
    "validate_canonical_ast",
    "semantic_projection",
    "format_projection",
    "ast_hash",
    "semantic_hash",
    "format_hash",
    "payload_hash",
    "round_half_up",
    "round_metric",
    "render_derivations",
    "normalise_render",
    "make_render_record",
    "validate_render_record",
    "latex_of",
    "to_word_omml",
    "build_equation_object",
    "parse_equation_object",
    "try_parse_equation_object",
    "verify_equation_object",
    "update_equation_object",
    "duplicate_equation_object",
    "extract_equation_from_svg",
    "embed_equation_in_svg",
    "extract_equation_from_text",
    "equation_to_office_meta",
    "describe_equation_object",
    "OBJECT_SETTINGS_KEY",
    "DEFAULT_OBJECT_SETTINGS",
    "validate_object_settings",
    "ObjectSettingsStore",
]
