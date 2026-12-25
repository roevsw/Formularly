"""Formularly equation AST representation and own-object payload.

The AST matches the editor JSON schema (``app/js/core/ast.js``): a root
``{version, type: "math", style, children}`` document whose nodes are plain
JSON dictionaries.  This module normalises arbitrary input into that schema,
produces canonical JSON and hashes, and defines :class:`OwnEquationObject`,
the lossless payload stored for a Formularly equation in a document package
or inside a rendered picture.
"""
from __future__ import annotations

import copy
import datetime as _dt
import hashlib
import json
import re
import secrets
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

AST_VERSION = 1
PAYLOAD_FORMAT = "formularly.equation"
PAYLOAD_VERSION = 1

ROLES = [
    "variable", "function", "number", "text", "vector", "matrix", "tensor",
    "symbol", "operator", "relation", "open", "close", "punctuation", "space",
    "chem", "chem-state", "mono", "sans", "blackboard", "fraktur", "script",
]
_ROLE_SET = set(ROLES)

_BINARY = set("+−-±∓×÷·⋅∗*∘∙⊕⊖⊗⊘⊙∪∩∨∧∖⊎⊂⊃⊆⊇")
_RELATION = set("=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺")
_OPEN = set("([{⟨⌊⌈⟦‖|")
_CLOSE = set(")]}⟩⌋⌉⟧")
_PUNCT = set(",;:")
_BIGOPS = set("∑∏∐∫∬∭∮∯∰⋃⋂⋁⋀⨁⨂⨀⨄⨆")
_GREEK = re.compile(r"[\u0391-\u03a9\u03b1-\u03c9\u03d1\u03d5\u03d6\u03f0\u03f1\u03f5]")

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32


def new_equation_id() -> str:
    """Stable, URL-safe id: ``eq_`` plus 12 base32 characters."""
    return "eq_" + "".join(secrets.choice(_ALPHABET) for _ in range(12))


def is_equation_id(value: Any) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"eq_[0-9A-HJKMNP-TV-Z]{12}", value))


def utcnow() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def clone(value: Any) -> Any:
    return copy.deepcopy(value)


def _is_letter(ch: str) -> bool:
    return bool(ch) and unicodedata.category(ch).startswith("L")


def classify_role(value: Any) -> str:
    """Classify a character into an editor role (glyph + spacing class)."""
    ch = "" if value is None else str(value)
    if not ch:
        return "symbol"
    if ch == " ":
        return "space"
    if any("0" <= c <= "9" for c in ch):
        return "number"
    if ch in _BIGOPS:
        return "operator"
    if ch in _BINARY:
        return "operator"
    if ch in _RELATION:
        return "relation"
    if ch in _OPEN:
        return "open"
    if ch in _CLOSE:
        return "close"
    if ch in _PUNCT:
        return "punctuation"
    if _GREEK.search(ch):
        return "variable"
    if any(_is_letter(c) for c in ch):
        return "variable"
    return "symbol"


# ---------------------------------------------------------------------------
# Normalisation (mirrors the editor's normalizeMath / normalizeNode)
# ---------------------------------------------------------------------------

def char_node(value: Any, role: Optional[str] = None, **opts: Any) -> Dict[str, Any]:
    v = "" if value is None else str(value)
    r = role if role in _ROLE_SET else classify_role(v)
    out: Dict[str, Any] = {"type": "char", "value": v, "role": r}
    if opts.get("style"):
        out["style"] = opts["style"]
    if opts.get("color"):
        out["color"] = opts["color"]
    if opts.get("props"):
        out["props"] = clone(opts["props"])
    return out


def text_node(value: Any, role: str = "text", **opts: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "type": "text",
        "text": "" if value is None else str(value),
        "role": role if role in _ROLE_SET else "text",
    }
    if opts.get("color"):
        out["color"] = opts["color"]
    if opts.get("props"):
        out["props"] = clone(opts["props"])
    return out


def space_node(width: str = "thin", em: Optional[float] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {"type": "space", "width": width}
    if em is not None:
        out["em"] = float(em)
    return out


def template_node(name: str, slots: Optional[Iterable[Iterable[Any]]] = None,
                  props: Optional[Dict[str, Any]] = None, **opts: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "type": "template",
        "template": name,
        "slots": [[normalize_node(n) for n in (s or [])] for s in (slots or [])],
        "props": clone(props or {}),
    }
    if opts.get("color"):
        out["color"] = opts["color"]
    return out


def normalize_node(node: Any) -> Dict[str, Any]:
    if isinstance(node, str):
        return char_node(node)
    if isinstance(node, list):
        return {"type": "row", "children": [normalize_node(n) for n in node]}
    if node is None or not isinstance(node, dict):
        return char_node("?")
    t = node.get("type")
    if t == "row":
        return {"type": "row", "children": [normalize_node(n) for n in (node.get("children") or [])]}
    if t == "char":
        ch = node.get("value", node.get("char", ""))
        role = node.get("role") if node.get("role") in _ROLE_SET else classify_role(ch)
        out: Dict[str, Any] = {"type": "char", "value": "" if ch is None else str(ch), "role": role}
        if node.get("style"):
            out["style"] = node["style"]
        if node.get("color"):
            out["color"] = node["color"]
        if node.get("props") and isinstance(node["props"], dict) and node["props"]:
            out["props"] = clone(node["props"])
        return out
    if t == "text":
        out = {"type": "text", "text": "" if node.get("text") is None else str(node.get("text")),
               "role": node.get("role") if node.get("role") in _ROLE_SET else "text"}
        if node.get("color"):
            out["color"] = node["color"]
        if node.get("props") and isinstance(node["props"], dict) and node["props"]:
            out["props"] = clone(node["props"])
        return out
    if t == "space":
        out = {"type": "space"}
        if node.get("width"):
            out["width"] = node["width"]
        if node.get("em") is not None:
            out["em"] = node["em"]
        if node.get("props") and isinstance(node["props"], dict) and node["props"]:
            out["props"] = clone(node["props"])
        return out
    if t == "template":
        slots = node.get("slots")
        norm_slots = []
        if isinstance(slots, list):
            for s in slots:
                norm_slots.append([normalize_node(n) for n in s] if isinstance(s, list) else [])
        out = {
            "type": "template",
            "template": node.get("template") or "frac",
            "slots": norm_slots,
            "props": clone(node.get("props") or {}),
        }
        if node.get("color"):
            out["color"] = node["color"]
        return out
    if t in ("matrix", "pile"):
        rows_in = node.get("rows") or []
        rows_out: List[Any] = []
        if t == "matrix":
            for r in rows_in:
                cells_in = r if isinstance(r, list) else (r.get("cells") if isinstance(r, dict) else []) or []
                cells = []
                for c in cells_in:
                    cells.append([normalize_node(n) for n in c] if isinstance(c, list) else [])
                rows_out.append({"cells": cells})
        else:
            for r in rows_in:
                rows_out.append([normalize_node(n) for n in r] if isinstance(r, list) else [])
        out = {"type": t, "rows": rows_out, "props": clone(node.get("props") or {})}
        if node.get("align"):
            out["align"] = node["align"]
        if node.get("colAligns"):
            out["colAligns"] = clone(node["colAligns"])
        if node.get("color"):
            out["color"] = node["color"]
        return out
    if t in ("accent", "overunder", "fence", "arrow", "box", "strike"):
        slots = node.get("slots")
        norm_slots = []
        if isinstance(slots, list):
            for s in slots:
                norm_slots.append([normalize_node(n) for n in s] if isinstance(s, list) else [])
        out = {"type": t, "slots": norm_slots, "props": clone(node.get("props") or {})}
        if node.get("kind"):
            out["kind"] = node["kind"]
        if node.get("color"):
            out["color"] = node["color"]
        return out
    if t in ("chem-structure", "orbital", "lewis"):
        out = {"type": t, "props": clone(node.get("props") or {})}
        if node.get("color"):
            out["color"] = node["color"]
        return out
    return char_node("?", props={"unknownNode": clone(node)})


def create_math(children: Optional[Iterable[Any]] = None, *, style: str = "display",
                metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "version": AST_VERSION,
        "type": "math",
        "style": "inline" if style == "inline" else "display",
        "children": [normalize_node(n) for n in (children or [])],
    }
    if metadata:
        out["metadata"] = clone(metadata)
    return out


def normalize_math(doc: Any) -> Dict[str, Any]:
    if isinstance(doc, list):
        return create_math(doc)
    if not isinstance(doc, dict):
        return create_math([])
    if doc.get("type") != "math":
        if doc.get("type") == "row" and isinstance(doc.get("children"), list):
            return create_math(doc["children"])
        return create_math([doc])
    out: Dict[str, Any] = {
        "version": AST_VERSION,
        "type": "math",
        "style": "inline" if doc.get("style") == "inline" else "display",
        "children": [normalize_node(n) for n in (doc.get("children") or []) if n is not None],
    }
    if isinstance(doc.get("metadata"), dict):
        out["metadata"] = clone(doc["metadata"])
    return out


# ---------------------------------------------------------------------------
# Canonical JSON, hashing, validation
# ---------------------------------------------------------------------------

def canonical_json(value: Any) -> str:
    """Canonical compact JSON: sorted object keys, no whitespace, UTF-8 text."""
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return "null"
        if value.is_integer():
            return str(int(value))
        return repr(value)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(canonical_json(v) for v in value) + "]"
    if isinstance(value, dict):
        items = []
        for k in sorted(value.keys(), key=lambda x: str(x)):
            items.append(json.dumps(str(k), ensure_ascii=False) + ":" + canonical_json(value[k]))
        return "{" + ",".join(items) + "}"
    return json.dumps(str(value), ensure_ascii=False)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def semantic_ast_hash(ast: Any) -> str:
    """SHA-256 over the normalised AST in canonical JSON form."""
    return sha256_text(canonical_json(normalize_math(ast)))


def _walk(node: Any, path: Tuple[Any, ...], out: List[Tuple[Any, Tuple[Any, ...]]]) -> None:
    if isinstance(node, list):
        for i, n in enumerate(node):
            _walk(n, path + (i,), out)
        return
    if not isinstance(node, dict):
        return
    out.append((node, path))
    t = node.get("type")
    if t in ("math", "row"):
        for i, n in enumerate(node.get("children") or []):
            _walk(n, path + ("children", i), out)
    elif t == "template" or t in ("accent", "overunder", "fence", "arrow", "box", "strike"):
        for si, slot in enumerate(node.get("slots") or []):
            for ni, n in enumerate(slot or []):
                _walk(n, path + ("slots", si, ni), out)
    elif t == "matrix":
        for ri, row in enumerate(node.get("rows") or []):
            cells = row.get("cells") if isinstance(row, dict) else row
            for ci, cell in enumerate(cells or []):
                for ni, n in enumerate(cell or []):
                    _walk(n, path + ("rows", ri, ci, ni), out)
    elif t == "pile":
        for ri, row in enumerate(node.get("rows") or []):
            for ni, n in enumerate(row or []):
                _walk(n, path + ("rows", ri, ni), out)


_KNOWN_TYPES = {"math", "row", "char", "text", "space", "template", "matrix", "pile",
                "accent", "overunder", "fence", "arrow", "box", "strike",
                "chem-structure", "orbital", "lewis"}


def validate_ast(doc: Any) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    if not isinstance(doc, dict):
        return {"ok": False, "errors": ["root must be an object"], "warnings": []}
    if doc.get("type") != "math":
        errors.append('root must be type "math"')
    if not isinstance(doc.get("children"), list):
        errors.append("root.children must be an array")
    if doc.get("style") not in (None, "display", "inline"):
        warnings.append(f"unusual root style {doc.get('style')!r}")
    nodes: List[Tuple[Any, Tuple[Any, ...]]] = []
    _walk(doc if isinstance(doc, dict) else {}, (), nodes)
    for n, path in nodes:
        where = ".".join(str(p) for p in path) or "root"
        t = n.get("type")
        if not t:
            errors.append(f"node at {where} missing type")
            continue
        if t not in _KNOWN_TYPES:
            errors.append(f"node at {where} has unknown type {t!r}")
            continue
        if t == "char":
            if not isinstance(n.get("value"), str):
                errors.append(f"char at {where} has non-string value")
            role = n.get("role")
            if role is not None and role not in _ROLE_SET:
                warnings.append(f"char at {where} has unknown role {role!r}")
        elif t == "text":
            if not isinstance(n.get("text"), str):
                errors.append(f"text at {where} has non-string text")
        elif t == "template":
            slots = n.get("slots")
            if not isinstance(slots, list):
                errors.append(f"template at {where} missing slots")
            elif any(not isinstance(s, list) for s in slots):
                errors.append(f"template at {where} has a non-array slot")
            if not n.get("template"):
                errors.append(f"template at {where} missing template name")
        elif t == "matrix":
            for ri, row in enumerate(n.get("rows") or []):
                if not isinstance(row, dict) or not isinstance(row.get("cells"), list):
                    errors.append(f"matrix row {ri} at {where} must have a cells array")
        elif t == "pile":
            if not isinstance(n.get("rows"), list):
                errors.append(f"pile at {where} missing rows array")
        elif t in ("accent", "overunder", "fence", "arrow", "box", "strike"):
            if not isinstance(n.get("slots"), list):
                errors.append(f"{t} at {where} missing slots")
    return {"ok": not errors, "errors": errors, "warnings": warnings}


def ast_stats(doc: Any) -> Dict[str, Any]:
    counts: Dict[str, int] = {}
    nodes: List[Tuple[Any, Tuple[Any, ...]]] = []
    _walk(normalize_math(doc), (), nodes)
    for n, _path in nodes:
        t = n.get("type", "?")
        counts[t] = counts.get(t, 0) + 1
    return {"nodes": sum(counts.values()), "counts": counts}


# ---------------------------------------------------------------------------
# Plain text and semantic projection
# ---------------------------------------------------------------------------

def to_plain_text(node_or_doc: Any) -> str:
    if not node_or_doc:
        return ""
    if isinstance(node_or_doc, str):
        return node_or_doc
    if isinstance(node_or_doc, list):
        return "".join(to_plain_text(n) for n in node_or_doc)
    if not isinstance(node_or_doc, dict):
        return ""
    t = node_or_doc.get("type")
    if t in ("math", "row"):
        return "".join(to_plain_text(n) for n in (node_or_doc.get("children") or []))
    if t == "char":
        return node_or_doc.get("value") or ""
    if t == "text":
        return node_or_doc.get("text") or ""
    if t == "space":
        return " "
    if t == "matrix":
        rows = []
        for r in node_or_doc.get("rows") or []:
            if isinstance(r, dict):
                rows.append(", ".join(to_plain_text(c) for c in (r.get("cells") or [])))
        return "; ".join(rows)
    if t == "pile":
        return "\n".join(to_plain_text(r) for r in (node_or_doc.get("rows") or []))
    if t == "template":
        name = node_or_doc.get("template")
        slots = node_or_doc.get("slots") or []
        s = lambda i: to_plain_text(slots[i]) if i < len(slots) else ""
        if name == "frac":
            return f"({s(0)})/({s(1)})"
        if name == "root":
            return f"√({s(0)})"
        if name == "scripts":
            base, sub, sup = s(0), s(1), s(2)
            return f"{base}" + (f"_{sub}" if sub else "") + (f"^{sup}" if sup else "")
        if name == "nary":
            return f"{(node_or_doc.get('props') or {}).get('op', '∑')}({s(0)})"
        if name == "fence":
            p = node_or_doc.get("props") or {}
            return f"{p.get('left', '')}{s(0)}{p.get('right', '')}"
        return "".join(to_plain_text(slot) for slot in slots)
    if t in ("accent", "overunder", "fence", "arrow", "box", "strike"):
        return "".join(to_plain_text(slot) for slot in (node_or_doc.get("slots") or []))
    if t == "chem-structure":
        return str((node_or_doc.get("props") or {}).get("smiles") or "")
    if t == "orbital":
        return str((node_or_doc.get("props") or {}).get("config") or "")
    if t == "lewis":
        return str((node_or_doc.get("props") or {}).get("element") or "O")
    return ""


_ARROW_CHAR_TO_KIND = {
    "→": "rightarrow", "←": "leftarrow", "↔": "leftrightarrow",
    "⇒": "Rightarrow", "⇐": "Leftarrow", "⇔": "Leftrightarrow",
    "↦": "mapsto", "⇀": "rightharpoonup", "↼": "leftharpoonup",
    "⇌": "equilibrium", "⟶": "longrightarrow", "⟵": "longleftarrow",
    "⟷": "longleftrightarrow",
}


def normalise_prime(node: Any) -> bool:
    n = normalize_node(node)
    return n.get("type") == "char" and (n.get("value") or "") in ("\u2032", "\u02b9", "'")


_SPACE_EM = {"thin": 3 / 18, "medium": 4 / 18, "thick": 5 / 18, "quad": 1.0,
             "negthin": -3 / 18}


def _space_em(node: Dict[str, Any]) -> float:
    width = node.get("width")
    if width == "custom":
        try:
            return float(node.get("em", 0.25))
        except (TypeError, ValueError):
            return 0.25
    return float(_SPACE_EM.get(width or "thin", 1 / 6))


def _is_empty_prop(key: str, value: Any) -> bool:
    if key.startswith("omml"):
        return True
    if value in (None, False, "", [], {}):
        return True
    return False


def _project_props(props: Optional[Dict[str, Any]], *, ignore_formatting: bool) -> Tuple[Tuple[str, Any], ...]:
    if not isinstance(props, dict):
        return ()
    items = []
    for k in sorted(props.keys()):
        v = props[k]
        if k.startswith("omml"):
            continue
        if k in ("variant", "index", "hasSub", "hasSup", "pre", "tensor", "limits",
                 "integral", "operatorText", "left", "right", "middle", "kind", "shape",
                 "fill", "stroke", "align", "env", "source", "smiles", "config", "element"):
            if k == "variant" and v == "bar":
                continue
            if k == "variant" and v in ("slash", "beveled"):
                v = "slash"
            if k in ("index", "hasSub", "hasSup", "pre", "tensor", "integral", "operatorText") and v is False:
                continue
            if k == "limits" and v == "auto":
                continue
            if k == "left" and v == "(":
                continue
            if k == "right" and v == ")":
                continue
            if k == "middle" and v == "|":
                continue
            if k == "align" and v == "c":
                continue
            if k == "shape" and v == "rect":
                continue
        if _is_empty_prop(k, v):
            continue
        items.append((k, _project_value(v, ignore_formatting=ignore_formatting)))
    return tuple(items)


def _project_value(v: Any, *, ignore_formatting: bool) -> Any:
    if isinstance(v, dict):
        return tuple((k, _project_value(v[k], ignore_formatting=ignore_formatting))
                     for k in sorted(v.keys())
                     if not (k.startswith("omml") or _is_empty_prop(k, v[k])))
    if isinstance(v, list):
        return tuple(_project_value(x, ignore_formatting=ignore_formatting) for x in v)
    return v


def _project_seq(nodes: Optional[Iterable[Any]], *, ignore_formatting: bool) -> Tuple[Any, ...]:
    out: List[Any] = []
    for raw in nodes or []:
        n = normalize_node(raw)
        t = n.get("type")
        if t == "row":
            out.extend(_project_seq(n.get("children") or [], ignore_formatting=ignore_formatting))
            continue
        if t == "char":
            val = n.get("value") or ""
            if val == " ":
                out.append(("space", 0.25))
                continue
            if len(val) > 1:
                for ch in val:
                    c = dict(n)
                    c["value"] = ch
                    out.extend(_project_seq([c], ignore_formatting=ignore_formatting))
                continue
        if t == "text":
            txt = n.get("text") or ""
            if not txt:
                continue
            out.append(("text", n.get("role") or "text", txt))
            continue
        if t == "space":
            out.append(("space", round(_space_em(n), 6)))
            continue
        if t == "template":
            name = n.get("template")
            slots = n.get("slots") or []
            props = dict(n.get("props") or {})
            kind = props.get("kind") or n.get("kind")
            if name == "accent" and kind in ("overarrow", "overleftarrow", "overleftrightarrow",
                                             "underarrow", "underleftarrow"):
                name = "overunder"
                props["kind"] = kind
            if name == "scripts" and not props.get("pre") and not props.get("tensor"):
                sub = slots[1] if len(slots) > 1 else []
                sup = slots[2] if len(slots) > 2 else []
                if not sub and len(sup) == 1 and normalise_prime(sup[0]):
                    name = "accent"
                    slots = [slots[0] if slots else []]
                    props = {"kind": "prime"}
            if name == "overunder" and kind in ("overset", "underset", "stackrel"):
                base = slots[0] if slots else []
                label = slots[1] if len(slots) > 1 else []
                if len(base) == 1:
                    bn = normalize_node(base[0])
                    if bn.get("type") == "char" and (bn.get("value") or "") in _ARROW_CHAR_TO_KIND:
                        akind = _ARROW_CHAR_TO_KIND[bn.get("value")]
                        above = label if kind == "overset" else []
                        below = [] if kind == "overset" else label
                        out.append(("arrow", _project_props({"kind": akind}, ignore_formatting=ignore_formatting),
                                    akind,
                                    _project_seq(above, ignore_formatting=ignore_formatting),
                                    _project_seq(below, ignore_formatting=ignore_formatting)))
                        continue
            proj_slots = tuple(_project_seq(sl, ignore_formatting=ignore_formatting) for sl in slots)
            while proj_slots and not proj_slots[-1]:
                proj_slots = proj_slots[:-1]
            if name == "arrow":
                akind = props.get("kind") or "rightarrow"
                above = proj_slots[0] if len(proj_slots) > 0 else ()
                below = proj_slots[1] if len(proj_slots) > 1 else ()
                out.append(("arrow", _project_props({"kind": akind}, ignore_formatting=ignore_formatting),
                            akind, above, below))
                continue
            out.append(("template", name, _project_props(props, ignore_formatting=ignore_formatting),
                        proj_slots))
            continue
        if t == "matrix":
            rows = tuple(tuple(_project_seq(c, ignore_formatting=ignore_formatting) for c in (r.get("cells") or []))
                         for r in (n.get("rows") or []))
            mprops = dict(n.get("props") or {})
            aligns = mprops.get("colAligns")
            if isinstance(aligns, list) and aligns:
                if all(a == aligns[0] for a in aligns):
                    if mprops.get("align") in (None, aligns[0]):
                        mprops.pop("colAligns", None)
                if "colAligns" in mprops:
                    mprops.pop("align", None)
            out.append(("matrix", _project_props(mprops, ignore_formatting=ignore_formatting), rows))
            continue
        if t == "pile":
            rows = tuple(_project_seq(r, ignore_formatting=ignore_formatting) for r in (n.get("rows") or []))
            out.append(("pile", _project_props(n.get("props"), ignore_formatting=ignore_formatting), rows))
            continue
        if t in ("accent", "overunder", "fence", "arrow", "box", "strike"):
            slots = tuple(_project_seq(s, ignore_formatting=ignore_formatting) for s in (n.get("slots") or []))
            out.append((t, _project_props(n.get("props"), ignore_formatting=ignore_formatting),
                        n.get("kind"), slots))
            continue
        out.append((t, _project_props(n.get("props"), ignore_formatting=ignore_formatting)))
    return tuple(out)


def _first_diff(a: Any, b: Any, path: str = "") -> Optional[str]:
    if type(a) is not type(b):
        return path or "/"
    if isinstance(a, tuple):
        for i, (x, y) in enumerate(zip(a, b)):
            if x != y:
                return _first_diff(x, y, f"{path}[{i}]")
        if len(a) != len(b):
            return f"{path}[len {len(a)}!={len(b)}]"
        return None
    if a != b:
        return path or "/"
    return None


def ast_equivalent(a: Any, b: Any, *, ignore_formatting: bool = True) -> Tuple[bool, Optional[str]]:
    """Compare two ASTs semantically, ignoring colour and empty/default props."""
    pa = _project_seq(normalize_math(a).get("children"), ignore_formatting=ignore_formatting)
    pb = _project_seq(normalize_math(b).get("children"), ignore_formatting=ignore_formatting)
    diff = _first_diff(pa, pb)
    return diff is None, diff


# ---------------------------------------------------------------------------
# Own equation object payload
# ---------------------------------------------------------------------------

def _clean_metadata(meta: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(meta, dict):
        return {}
    return {k: clone(v) for k, v in meta.items() if v not in (None, {}, [])}


@dataclass
class OwnEquationObject:
    """Lossless Formularly equation object stored in a document or picture."""

    id: str = field(default_factory=new_equation_id)
    kind: str = "display"
    ast: Dict[str, Any] = field(default_factory=lambda: create_math([]))
    latex: Optional[str] = None
    revision: int = 1
    source: str = "editor"
    created: str = field(default_factory=utcnow)
    updated: str = field(default_factory=utcnow)
    metadata: Dict[str, Any] = field(default_factory=dict)
    rendered: Dict[str, Any] = field(default_factory=dict)
    hashes: Dict[str, str] = field(default_factory=dict)
    origin: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.ast = normalize_math(self.ast)
        if self.kind not in ("display", "inline"):
            self.kind = "inline" if self.ast.get("style") == "inline" else "display"
        self.ast["style"] = "inline" if self.kind == "inline" else "display"
        if not self.id:
            self.id = new_equation_id()
        self.revision = int(self.revision or 1)
        self.metadata = _clean_metadata(self.metadata)
        self.rendered = {k: v for k, v in (self.rendered or {}).items() if v is not None}
        self.origin = {k: v for k, v in (self.origin or {}).items() if v not in (None, "")}

    @classmethod
    def from_ast(cls, ast: Any, *, kind: Optional[str] = None, eq_id: Optional[str] = None,
                 source: str = "editor", revision: int = 1, latex: Optional[str] = None,
                 metadata: Optional[Dict[str, Any]] = None, rendered: Optional[Dict[str, Any]] = None,
                 created: Optional[str] = None, updated: Optional[str] = None,
                 origin: Optional[Dict[str, Any]] = None) -> "OwnEquationObject":
        norm = normalize_math(ast)
        k = kind or ("inline" if norm.get("style") == "inline" else "display")
        now = utcnow()
        return cls(
            id=eq_id or new_equation_id(), kind=k, ast=norm, latex=latex,
            revision=revision, source=source, created=created or now, updated=updated or now,
            metadata=metadata or {}, rendered=rendered or {}, origin=origin or {},
        )

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "OwnEquationObject":
        """Build an object from any supported JSON shape.

        Accepts the canonical payload, eqbridge record dictionaries, legacy
        customXml records and picture payloads produced by the picture
        containers (``rev``/``render``/``metadata``/``hashes`` keys).
        """
        if not isinstance(data, dict):
            raise ValueError("equation payload must be a JSON object")
        extra = data.get("extra") if isinstance(data.get("extra"), dict) else {}
        meta: Dict[str, Any] = dict(data.get("metadata") or {}) if isinstance(data.get("metadata"), dict) else {}
        for key in ("title", "description", "numbering", "style", "anchor", "assets"):
            if key in data and data[key] not in (None, {}, "", []):
                meta.setdefault(key, clone(data[key]))
        for key, value in extra.items():
            if key in ("editor", "version"):
                continue
            meta.setdefault(key, clone(value))
        rendered: Dict[str, Any] = {}
        if isinstance(extra.get("rendered"), dict):
            rendered.update(extra["rendered"])
        if isinstance(data.get("render"), dict):
            rendered.update(data["render"])
        if isinstance(data.get("rendered"), dict):
            rendered.update(data["rendered"])
        origin = data.get("origin") or extra.get("origin") or meta.get("origin") or {}
        hashes = dict(data.get("hashes") or {}) if isinstance(data.get("hashes"), dict) else {}
        if data.get("semantic_hash"):
            hashes.setdefault("ast", str(data["semantic_hash"]))
        if data.get("format_hash"):
            hashes.setdefault("format", str(data["format_hash"]))
        if data.get("ast_sha256"):
            hashes.setdefault("ast", str(data["ast_sha256"]))
        if data.get("sha256"):
            hashes.setdefault("payload", str(data["sha256"]))
        norm = normalize_math(data.get("ast") or create_math([]))
        revision = data.get("revision", data.get("rev", 1))
        try:
            revision = int(revision or 1)
        except (TypeError, ValueError):
            revision = 1
        return cls(
            id=str(data.get("id") or new_equation_id()),
            kind=data.get("kind") or ("inline" if norm.get("style") == "inline" else "display"),
            ast=norm,
            latex=data.get("latex"),
            revision=revision,
            source=str(data.get("source") or "editor"),
            created=str(data.get("created") or utcnow()),
            updated=str(data.get("updated") or utcnow()),
            metadata=meta,
            rendered=rendered,
            hashes=hashes,
            origin=dict(origin) if isinstance(origin, dict) else {},
        )

    @classmethod
    def from_json(cls, text: str) -> "OwnEquationObject":
        return cls.from_dict(json.loads(text))

    def _payload_body(self) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "format": PAYLOAD_FORMAT,
            "version": PAYLOAD_VERSION,
            "id": self.id,
            "kind": self.kind,
            "ast": normalize_math(self.ast),
            "revision": self.revision,
            "source": self.source,
            "created": self.created,
            "updated": self.updated,
        }
        if self.latex is not None:
            body["latex"] = self.latex
        if self.metadata:
            body["metadata"] = _clean_metadata(self.metadata)
        if self.rendered:
            body["rendered"] = clone(self.rendered)
        if self.origin:
            body["origin"] = clone(self.origin)
        return body

    def hashes_computed(self) -> Dict[str, str]:
        out = dict(self.hashes)
        out["ast"] = semantic_ast_hash(self.ast)
        body = self._payload_body()
        body.pop("hashes", None)
        out["payload"] = sha256_text(canonical_json(body))
        return out

    def to_dict(self) -> Dict[str, Any]:
        body = self._payload_body()
        body["hashes"] = self.hashes_computed()
        return body

    def to_json(self) -> str:
        return canonical_json(self.to_dict())

    def to_record_dict(self) -> Dict[str, Any]:
        """Return an eqbridge ``EquationRecord``-shaped dictionary."""
        meta = self.metadata or {}
        extra: Dict[str, Any] = {"editor": "Formularly", "version": PAYLOAD_VERSION}
        for key in ("title", "description"):
            if meta.get(key):
                extra[key] = meta[key]
        if self.origin:
            extra["origin"] = clone(self.origin)
        if self.rendered:
            extra["rendered"] = clone(self.rendered)
        if meta.get("omml"):
            extra["omml"] = clone(meta["omml"])
        known = {"title", "description", "style", "numbering", "anchor", "assets",
                 "omml", "rendered", "origin"}
        for key, value in meta.items():
            if key not in known and value not in (None, {}, [], ""):
                extra.setdefault(key, clone(value))
        hashes = self.hashes_computed()
        return {
            "id": self.id,
            "kind": self.kind,
            "ast": normalize_math(self.ast),
            "latex": self.latex or "",
            "style": clone(meta.get("style") or {}),
            "numbering": clone(meta.get("numbering")),
            "rev": self.revision,
            "source": self.source,
            "semantic_hash": hashes["ast"],
            "format_hash": hashes.get("format", hashes["payload"]),
            "created": self.created,
            "updated": self.updated,
            "anchor": clone(meta.get("anchor") or {}),
            "assets": clone(meta.get("assets") or {}),
            "extra": extra,
        }

    def touch(self, *, source: Optional[str] = None) -> "OwnEquationObject":
        self.revision += 1
        self.updated = utcnow()
        if source:
            self.source = source
        return self

    def with_revision(self, revision: int, *, source: Optional[str] = None) -> "OwnEquationObject":
        obj = OwnEquationObject.from_dict(self.to_dict())
        obj.revision = int(revision)
        obj.updated = utcnow()
        if source:
            obj.source = source
        return obj

    def linear_text(self) -> str:
        return to_plain_text(self.ast)

    def latex_text(self) -> str:
        if self.latex:
            return self.latex
        from .latex import ast_to_latex
        return ast_to_latex(self.ast)

    def validate(self) -> Dict[str, Any]:
        res = validate_ast(self.ast)
        if not is_equation_id(self.id):
            res["warnings"].append(f"unusual equation id {self.id!r}")
        if res["ok"] and self.hashes.get("payload"):
            expected = self.hashes_computed()
            if self.hashes.get("payload") != expected["payload"]:
                res["warnings"].append("stored payload hash does not match content")
            if self.hashes.get("ast") and self.hashes.get("ast") != expected["ast"]:
                res["warnings"].append("stored AST hash does not match content")
        return res
