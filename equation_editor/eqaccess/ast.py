"""Formularly equation AST helpers.

The equation AST is the JSON structure edited by the Formularly editor:
a root ``{"type": "math", "version": 1, "style": "display"|"inline",
"children": [...]}`` whose nodes are ``char``, ``text``, ``space``,
``row``, ``template``, ``matrix``, ``pile``, ``accent``, ``overunder``,
``fence``, ``arrow``, ``box``, ``strike``, ``chem-structure``, ``orbital``
and ``lewis``.  This module is dependency free so it can be used from the
desktop service, scripts and tests without a browser or lxml.
"""
from __future__ import annotations

import json
from typing import Any, Dict, Iterator, List, Optional, Sequence

AST_VERSION = 1

ROLES = (
    "variable", "function", "number", "text", "vector", "matrix", "tensor",
    "symbol", "operator", "relation", "open", "close", "punctuation", "space",
    "chem", "chem-state", "mono", "sans", "blackboard", "fraktur", "script",
)
_ROLE_SET = frozenset(ROLES)

BINARY = frozenset("+\u2212-\u00b1\u2213\u00d7\u00f7\u00b7\u22c5\u2217*\u2218\u2219\u2295\u2296\u2297\u2298\u2299\u222a\u2229\u2228\u2227\u2216\u228e\u2282\u2283\u2286\u2287")
RELATION = frozenset("=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺")
OPEN_CHARS = frozenset("([{\u27e8\u230a\u2308\u27e6\u2016|")
CLOSE_CHARS = frozenset(")]}\u27e9\u230b\u2309\u27e7")
PUNCT_CHARS = frozenset(",;:")
BIG_OPS = frozenset("∑∏∐∫∬∭∮∯∰⋃⋂⋁⋀⨁⨂⨀⨄⨆")
GREEK_LOWER = frozenset(
    chr(c) for c in list(range(0x03B1, 0x03CA)) + [0x03D1, 0x03D5, 0x03D6, 0x03F0, 0x03F1, 0x03F5]
)
GREEK_UPPER = frozenset(chr(c) for c in range(0x0391, 0x03AA))

_ARRAY_NODE_TYPES = frozenset(
    ("accent", "overunder", "fence", "arrow", "box", "strike")
)
_OPAQUE_NODE_TYPES = frozenset(("chem-structure", "orbital", "lewis"))


def clone(value: Any) -> Any:
    """Deep copy a JSON-like value."""
    if value is None or not isinstance(value, (dict, list, tuple)):
        return value
    if isinstance(value, tuple):
        return [clone(v) for v in value]
    if isinstance(value, list):
        return [clone(v) for v in value]
    return {k: clone(v) for k, v in value.items()}


def _is_digit(ch: str) -> bool:
    return any("0" <= c <= "9" for c in ch)


def _is_letter(ch: str) -> bool:
    return bool(ch) and ch.isalpha()


def classify_role(value: Any) -> str:
    """Classify one character into a Formularly math role."""
    ch = "" if value is None else str(value)
    if not ch:
        return "symbol"
    if ch == " ":
        return "space"
    if _is_digit(ch):
        return "number"
    if ch in BIG_OPS or ch in BINARY:
        return "operator"
    if ch in RELATION:
        return "relation"
    if ch in OPEN_CHARS:
        return "open"
    if ch in CLOSE_CHARS:
        return "close"
    if ch in PUNCT_CHARS:
        return "punctuation"
    if ch in GREEK_LOWER or ch in GREEK_UPPER:
        return "variable"
    if _is_letter(ch):
        return "variable"
    return "symbol"


def char(value: Any, role: Optional[str] = None, *, style: Optional[str] = None,
         color: Optional[str] = None, props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    v = "" if value is None else str(value)
    out: Dict[str, Any] = {
        "type": "char",
        "value": v,
        "role": role if role in _ROLE_SET else classify_role(v),
    }
    if style:
        out["style"] = style
    if color:
        out["color"] = color
    if props:
        out["props"] = clone(props)
    return out


def text(value: Any, role: str = "text", *, color: Optional[str] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "type": "text",
        "text": "" if value is None else str(value),
        "role": role if role in _ROLE_SET else "text",
    }
    if color:
        out["color"] = color
    return out


def text_to_nodes(value: Any, role: str = "variable") -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for ch in str("" if value is None else value):
        if ch == " ":
            out.append(char("\u00a0", "text" if role == "text" else "space"))
        else:
            out.append(char(ch, role))
    return out


def space(width: str = "thin", em: Optional[float] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {"type": "space", "width": width}
    if em is not None:
        out["em"] = em
    return out


def template(name: str, slots: Optional[Sequence[Sequence[Any]]] = None,
             props: Optional[Dict[str, Any]] = None, *,
             color: Optional[str] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "type": "template",
        "template": name or "frac",
        "slots": [
            [normalize_node(n) for n in slot]
            for slot in (slots or [])
            if isinstance(slot, (list, tuple))
        ],
        "props": clone(props or {}),
    }
    if color:
        out["color"] = color
    return out


def frac(num: Sequence[Any], den: Sequence[Any], variant: str = "bar",
         props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    merged = {"variant": variant}
    merged.update(props or {})
    return template("frac", [num, den], merged)


def sqrt(radicand: Sequence[Any], index: Optional[Sequence[Any]] = None) -> Dict[str, Any]:
    if index:
        return template("root", [radicand, index], {"index": True})
    return template("root", [radicand], {"index": False})


def scripts(base: Sequence[Any], sub: Optional[Sequence[Any]] = None,
            sup: Optional[Sequence[Any]] = None,
            props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    merged = dict(props or {})
    if merged.get("pre"):
        if merged.get("tensor"):
            slots = [base, sub or [], sup or [], merged.get("postSub") or [], merged.get("postSup") or []]
        else:
            slots = [base, sub or [], sup or []]
        merged = {k: v for k, v in merged.items() if k not in ("postSub", "postSup", "tensor", "pre")}
        merged.update({"pre": True, "hasSub": bool(sub), "hasSup": bool(sup)})
        return template("scripts", slots, merged)
    slots = [base, sub or [], sup or []]
    merged.update({"hasSub": bool(sub), "hasSup": bool(sup)})
    return template("scripts", slots, merged)


def nary(op: str = "∑", body: Optional[Sequence[Any]] = None,
         sub: Optional[Sequence[Any]] = None, sup: Optional[Sequence[Any]] = None,
         pre_sub: Optional[Sequence[Any]] = None, pre_sup: Optional[Sequence[Any]] = None,
         props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    merged = {"op": op, "limits": "auto"}
    merged.update(props or {})
    return template("nary", [body or [], sub or [], sup or [], pre_sub or [], pre_sup or []], merged)


def fence(left: str = "(", right: str = ")", body: Optional[Sequence[Any]] = None,
          props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    merged = {"left": left, "right": right}
    merged.update(props or {})
    return template("fence", [body or []], merged)


def accent(kind: str = "hat", base: Optional[Sequence[Any]] = None,
           props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    merged = {"kind": kind}
    merged.update(props or {})
    return template("accent", [base or []], merged)


def overunder(kind: str = "overline", base: Optional[Sequence[Any]] = None,
              annotation: Optional[Sequence[Any]] = None,
              props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    merged = {"kind": kind}
    merged.update(props or {})
    slots = [base or []]
    if annotation is not None:
        slots.append(annotation)
    return template("overunder", slots, merged)


def arrow(kind: str = "rightarrow", above: Optional[Sequence[Any]] = None,
          below: Optional[Sequence[Any]] = None,
          props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    merged = {"kind": kind}
    merged.update(props or {})
    return template("arrow", [above or [], below or []], merged)


def matrix(rows: Optional[Sequence[Sequence[Sequence[Any]]]] = None,
           props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    merged = {"align": "c", "fence": "paren"}
    merged.update(props or {})
    return {
        "type": "matrix",
        "rows": [
            {"cells": [[normalize_node(n) for n in cell] for cell in (row or [])]}
            for row in (rows if rows is not None else [["", ""]])
        ],
        "props": clone(merged),
    }


def pile(rows: Optional[Sequence[Sequence[Any]]] = None,
         props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    merged = {"align": "c"}
    merged.update(props or {})
    return {
        "type": "pile",
        "rows": [[normalize_node(n) for n in (row or [])] for row in (rows or [[""], [""]])],
        "props": clone(merged),
    }


def box(shape: str = "rect", body: Optional[Sequence[Any]] = None,
        props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    merged = {"shape": shape}
    merged.update(props or {})
    return {"type": "box", "slots": [list(body or [])], "props": clone(merged)}


def strike(kind: str = "single", body: Optional[Sequence[Any]] = None) -> Dict[str, Any]:
    return {"type": "strike", "slots": [list(body or [])], "props": {"kind": kind}}


def chem_structure(smiles: str = "CCO", props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    merged = {"smiles": smiles}
    merged.update(props or {})
    return {"type": "chem-structure", "props": clone(merged)}


def orbital(config: str = "1s2 2s2 2p3", props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    merged = {"config": config}
    merged.update(props or {})
    return {"type": "orbital", "props": clone(merged)}


def lewis(element: str = "O", props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    merged = {"element": element}
    merged.update(props or {})
    return {"type": "lewis", "props": clone(merged)}


def normalize_node(node: Any) -> Dict[str, Any]:
    """Return a canonical node dictionary, accepting strings and arrays."""
    if isinstance(node, str):
        return char(node)
    if node is None or not isinstance(node, (dict, list)):
        return char("?")
    if isinstance(node, list):
        return {"type": "row", "children": [normalize_node(n) for n in node]}
    ntype = node.get("type")
    if ntype == "row":
        return {"type": "row", "children": [normalize_node(n) for n in (node.get("children") or [])]}
    if ntype == "char":
        ch = str(node.get("value", node.get("char", "")) if node.get("value", node.get("char", "")) is not None else "")
        role = node.get("role")
        out: Dict[str, Any] = {"type": "char", "value": ch,
                               "role": role if role in _ROLE_SET else classify_role(ch)}
        if node.get("style"):
            out["style"] = node["style"]
        if node.get("color"):
            out["color"] = node["color"]
        if node.get("props"):
            out["props"] = clone(node["props"])
        return out
    if ntype == "text":
        out = {"type": "text", "text": str(node.get("text", "") if node.get("text") is not None else ""),
               "role": node.get("role") if node.get("role") in _ROLE_SET else "text"}
        if node.get("color"):
            out["color"] = node["color"]
        return out
    if ntype == "space":
        out = {"type": "space"}
        if node.get("width"):
            out["width"] = node["width"]
        if node.get("em") is not None:
            out["em"] = node["em"]
        if node.get("props"):
            out["props"] = clone(node["props"])
        return out
    if ntype == "template":
        raw_slots = node.get("slots")
        slots: List[List[Dict[str, Any]]] = []
        if isinstance(raw_slots, list):
            for slot in raw_slots:
                slots.append([normalize_node(n) for n in slot] if isinstance(slot, list) else [])
        out = {
            "type": "template",
            "template": node.get("template") or "frac",
            "slots": slots,
            "props": clone(node.get("props") or {}),
        }
        if node.get("color"):
            out["color"] = node["color"]
        return out
    if ntype in ("matrix", "pile"):
        rows_out: List[Any] = []
        raw_rows = node.get("rows") or []
        if ntype == "matrix":
            for row in raw_rows:
                r = row if isinstance(row, dict) else {"cells": row}
                cells = []
                for cell in (r.get("cells") or []):
                    cells.append([normalize_node(n) for n in cell] if isinstance(cell, list) else [])
                rows_out.append({"cells": cells})
        else:
            for row in raw_rows:
                rows_out.append([normalize_node(n) for n in row] if isinstance(row, list) else [])
        out = {"type": ntype, "rows": rows_out, "props": clone(node.get("props") or {})}
        if node.get("align"):
            out["align"] = node["align"]
        if node.get("colAligns"):
            out["colAligns"] = clone(node["colAligns"])
        if node.get("color"):
            out["color"] = node["color"]
        return out
    if ntype in _ARRAY_NODE_TYPES:
        slots = []
        raw_slots = node.get("slots")
        if isinstance(raw_slots, list):
            for slot in raw_slots:
                slots.append([normalize_node(n) for n in slot] if isinstance(slot, list) else [])
        out = {"type": ntype, "slots": slots, "props": clone(node.get("props") or {})}
        if node.get("kind"):
            out["kind"] = node["kind"]
        if node.get("color"):
            out["color"] = node["color"]
        return out
    if ntype in _OPAQUE_NODE_TYPES:
        out = {"type": ntype}
        if node.get("props"):
            out["props"] = clone(node["props"])
        if node.get("color"):
            out["color"] = node["color"]
        return out
    return {"type": "char", "value": "?", "role": "symbol", "props": {"unknownNode": clone(node)}}


def create_math(children: Optional[Sequence[Any]] = None, *,
                style: str = "display",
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
    """Normalize anything that can stand for an equation into a math root."""
    if not isinstance(doc, (dict, list)):
        return create_math([])
    if isinstance(doc, list):
        return create_math(doc)
    if doc.get("type") != "math":
        if doc.get("type") == "row" and isinstance(doc.get("children"), list):
            return create_math(doc["children"])
        return create_math([doc])
    out: Dict[str, Any] = {
        "version": AST_VERSION,
        "type": "math",
        "style": "inline" if doc.get("style") == "inline" else "display",
        "children": [normalize_node(n) for n in (doc.get("children") or [])],
    }
    if isinstance(doc.get("metadata"), dict):
        out["metadata"] = clone(doc["metadata"])
    return out


def canonical_json(value: Any) -> str:
    """Canonical JSON text used for hashing and equality checks."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def nodes_equal(a: Any, b: Any) -> bool:
    return canonical_json(a) == canonical_json(b)


def to_plain_text(node_or_doc: Any) -> str:
    """Compact plain-text rendering (same conventions as the editor)."""
    if node_or_doc is None:
        return ""
    if isinstance(node_or_doc, list):
        return "".join(to_plain_text(n) for n in node_or_doc)
    if not isinstance(node_or_doc, dict):
        return str(node_or_doc)
    ntype = node_or_doc.get("type")
    if ntype == "math":
        return "".join(to_plain_text(n) for n in (node_or_doc.get("children") or []))
    if ntype == "row":
        return "".join(to_plain_text(n) for n in (node_or_doc.get("children") or []))
    if ntype == "char":
        return str(node_or_doc.get("value") or "")
    if ntype == "text":
        return str(node_or_doc.get("text") or "")
    if ntype == "space":
        return " "
    if ntype == "matrix":
        rows = []
        for row in node_or_doc.get("rows") or []:
            cells = row.get("cells") if isinstance(row, dict) else (row or [])
            rows.append(", ".join(to_plain_text(c) for c in (cells or [])))
        return "; ".join(rows)
    if ntype == "pile":
        return "\n".join(to_plain_text(r) for r in (node_or_doc.get("rows") or []))
    if ntype == "template":
        t = node_or_doc.get("template")
        slots = node_or_doc.get("slots") or []
        props = node_or_doc.get("props") or {}
        if t == "frac":
            return f"({to_plain_text(slots[0] if slots else [])})/({to_plain_text(slots[1] if len(slots) > 1 else [])})"
        if t == "root":
            return f"\u221a({to_plain_text(slots[0] if slots else [])})"
        if t == "scripts":
            base = to_plain_text(slots[0] if slots else [])
            sub = to_plain_text(slots[1] if len(slots) > 1 else [])
            sup = to_plain_text(slots[2] if len(slots) > 2 else [])
            return base + (("_" + sub) if sub else "") + (("^" + sup) if sup else "")
        if t == "nary":
            return f"{props.get('op') or '\u2211'}({to_plain_text(slots[0] if slots else [])})"
        if t == "fence":
            return f"{props.get('left') or ''}{to_plain_text(slots[0] if slots else [])}{props.get('right') or ''}"
        return "".join(to_plain_text(s) for s in slots)
    if ntype in _ARRAY_NODE_TYPES:
        return "".join(to_plain_text(s) for s in (node_or_doc.get("slots") or []))
    if ntype == "chem-structure":
        return str((node_or_doc.get("props") or {}).get("smiles") or "")
    if ntype == "orbital":
        return str((node_or_doc.get("props") or {}).get("config") or "")
    if ntype == "lewis":
        return str((node_or_doc.get("props") or {}).get("element") or "")
    return ""


def iter_nodes(node_or_doc: Any) -> Iterator[Dict[str, Any]]:
    """Depth-first traversal yielding every node dictionary."""
    if isinstance(node_or_doc, list):
        for item in node_or_doc:
            yield from iter_nodes(item)
        return
    if not isinstance(node_or_doc, dict):
        return
    yield node_or_doc
    ntype = node_or_doc.get("type")
    if ntype in ("math", "row"):
        for child in node_or_doc.get("children") or []:
            yield from iter_nodes(child)
    elif ntype == "matrix":
        for row in node_or_doc.get("rows") or []:
            cells = row.get("cells") if isinstance(row, dict) else row
            for cell in cells or []:
                for child in cell or []:
                    yield from iter_nodes(child)
    elif ntype == "pile":
        for row in node_or_doc.get("rows") or []:
            for child in row or []:
                yield from iter_nodes(child)
    else:
        slots = node_or_doc.get("slots")
        if isinstance(slots, list):
            for slot in slots:
                for child in slot or []:
                    yield from iter_nodes(child)


def node_stats(doc: Any) -> Dict[str, Any]:
    counts: Dict[str, int] = {}
    total = 0
    for node in iter_nodes(doc):
        total += 1
        t = str(node.get("type") or "?")
        counts[t] = counts.get(t, 0) + 1
    return {"nodes": total, "counts": counts}


def validate_ast(doc: Any) -> Dict[str, Any]:
    """Validate structural invariants; returns ``{"ok": bool, "errors": [...]}``."""
    errors: List[str] = []
    if not isinstance(doc, dict) or doc.get("type") != "math":
        errors.append('root must be type "math"')
    if not isinstance(doc.get("children") if isinstance(doc, dict) else None, list):
        errors.append("root.children must be an array")
    if isinstance(doc, dict):
        for i, node in enumerate(doc.get("children") or []):
            _validate_node(node, f"children.{i}", errors)
    return {"ok": not errors, "errors": errors}


def _validate_node(node: Any, path: str, errors: List[str]) -> None:
    if not isinstance(node, dict):
        errors.append(f"node at {path} is not an object")
        return
    ntype = node.get("type")
    if not ntype:
        errors.append(f"node at {path} missing type")
        return
    if ntype == "char" and not isinstance(node.get("value"), str):
        errors.append(f"char at {path} has non-string value")
    if ntype == "text" and not isinstance(node.get("text"), str):
        errors.append(f"text at {path} has non-string text")
    if ntype == "template" and not isinstance(node.get("slots"), list):
        errors.append(f"template at {path} missing slots")
    if ntype in ("math", "row"):
        for i, child in enumerate(node.get("children") or []):
            _validate_node(child, f"{path}.children.{i}", errors)
    elif ntype == "matrix":
        for r, row in enumerate(node.get("rows") or []):
            cells = row.get("cells") if isinstance(row, dict) else None
            if not isinstance(cells, list):
                errors.append(f"matrix row {r} at {path} missing cells")
                continue
            for c, cell in enumerate(cells):
                if not isinstance(cell, list):
                    errors.append(f"matrix cell {r},{c} at {path} is not an array")
                    continue
                for i, child in enumerate(cell):
                    _validate_node(child, f"{path}.rows.{r}.cells.{c}.{i}", errors)
    elif ntype == "pile":
        for r, row in enumerate(node.get("rows") or []):
            if not isinstance(row, list):
                errors.append(f"pile row {r} at {path} is not an array")
                continue
            for i, child in enumerate(row):
                _validate_node(child, f"{path}.rows.{r}.{i}", errors)
    else:
        slots = node.get("slots")
        if isinstance(slots, list):
            for s, slot in enumerate(slots):
                if not isinstance(slot, list):
                    errors.append(f"slot {s} at {path} is not an array")
                    continue
                for i, child in enumerate(slot):
                    _validate_node(child, f"{path}.slots.{s}.{i}", errors)


__all__ = [
    "AST_VERSION", "ROLES", "BIG_OPS", "classify_role", "char", "text", "text_to_nodes",
    "space", "template", "frac", "sqrt", "scripts", "nary", "fence", "accent",
    "overunder", "arrow", "matrix", "pile", "box", "strike", "chem_structure",
    "orbital", "lewis", "normalize_node", "normalize_math", "create_math", "clone",
    "canonical_json", "nodes_equal", "to_plain_text", "iter_nodes", "node_stats",
    "validate_ast",
]
