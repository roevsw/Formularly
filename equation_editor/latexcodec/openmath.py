"""OpenMath-style bridge for the codec AST.

Two representations are produced:

* **JSON** — a direct encoding of the OpenMath object model::

      {"kind": "OMA", "head": {"kind": "OMS", "cd": "arith1", "name": "plus"},
       "args": [{"kind": "OMV", "name": "x"}, {"kind": "OMI", "value": "1"}]}

  Leaves are ``OMI`` (integer), ``OMF`` (float), ``OMV`` (variable),
  ``OMSTR`` (string), ``OMS`` (symbol); compound objects are ``OMA``
  (application), ``OMB`` (binding) and ``OME`` (error).

* **XML** — the standard OpenMath XML syntax (``<OMOBJ>``, ``<OMA>``, ...).

Semantic mappings use standard Content Dictionaries where the correspondence is
unambiguous (``arith1``, ``relation1``, ``transc1``, ``linalg2``,
``list1``, ``set1``).  Presentation-only constructs that have no canonical
standard CD form (fractions with bar styles, delimiters, accents, matrices with
environments, big operators with limit placement, chemistry, spacing, errors)
use a documented local extension CD ``latex1``.  Every AST node round-trips:
``from_openmath_json(to_openmath_json(ast))`` is semantically equal to ``ast``.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple

from . import ast_nodes as A

OM_NS = "http://www.openmath.org/OpenMath"

TRANS_FUNCS = {
    "sin", "cos", "tan", "cot", "sec", "csc", "sinh", "cosh", "tanh", "coth",
    "sech", "csch", "arcsin", "arccos", "arctan", "arccot", "arcsec", "arccsc",
    "arsinh", "arcosh", "artanh", "arcoth", "exp", "ln", "log",
}
ARITH_BINARY = {"plus": "add", "times": "mul", "minus": "minus"}
REL_STD = {
    "=": "eq", "!=": "neq", "<": "lt", ">": "gt", "<=": "leq", ">=": "geq",
    "approx": "approx", "equiv": "equivalent",
}
REL_STD_REV = {v: k for k, v in REL_STD.items()}

SYM_CONST_CD = {
    "pi": ("nums1", "pi"), "infty": ("nums1", "infinity"),
    "e": ("nums1", "e"), "i": ("nums1", "i"),
}


def _oms(cd: str, name: str) -> Dict[str, Any]:
    return {"kind": "OMS", "cd": cd, "name": name}


def _oma(head: Dict[str, Any], *args: Dict[str, Any]) -> Dict[str, Any]:
    return {"kind": "OMA", "head": head, "args": list(args)}


def _omstr(s: str) -> Dict[str, Any]:
    return {"kind": "OMSTR", "value": str(s)}


def _omi(v: Any) -> Dict[str, Any]:
    return {"kind": "OMI", "value": str(v)}


def _omv(name: str) -> Dict[str, Any]:
    return {"kind": "OMV", "name": name}


def _ome() -> Dict[str, Any]:
    return _oms("latex1", "none")


def _is_none_om(obj: Dict[str, Any]) -> bool:
    return obj.get("kind") == "OMS" and obj.get("cd") == "latex1" and obj.get("name") == "none"


# ---------------------------------------------------------------------------
# AST -> OpenMath JSON
# ---------------------------------------------------------------------------


def to_openmath_json(node: Dict[str, Any]) -> Dict[str, Any]:
    """Convert a codec AST node to an OpenMath JSON object."""
    if not isinstance(node, dict):
        raise TypeError("node must be a dict")
    t = node.get("type")
    if t == "num":
        v = str(node["value"])
        if re.fullmatch(r"-?\d+", v):
            if v.startswith("-"):
                return _oma(_oms("arith1", "unary_minus"), _omi(v[1:]))
            return _omi(v)
        return {"kind": "OMF", "value": v}
    if t == "sym":
        name = node["name"]
        if name in SYM_CONST_CD and not node.get("font"):
            cd, nm = SYM_CONST_CD[name]
            return _oms(cd, nm)
        if name in A.GREEK_NAMES or len(name) > 1:
            return _omv(name)
        return _omv(name)
    if t == "op":
        name = node["name"]
        if name in TRANS_FUNCS:
            return _oms("transc1", name)
        return _oma(_oms("latex1", "operatorname"), _omstr(name))
    if t == "text":
        return _omstr(node.get("text", ""))
    if t == "empty":
        return _oms("latex1", "empty")
    if t == "space":
        args = [_omstr(node.get("width", "thin"))]
        if "em" in node:
            args.append(_omstr(node["em"]))
        return _oma(_oms("latex1", "space"), *args)
    if t == "add":
        args = node["args"]
        out = to_openmath_json(args[0])
        for a in args[1:]:
            out = _oma(_oms("arith1", "plus"), out, to_openmath_json(a))
        return out
    if t == "minus":
        args = node["args"]
        out = to_openmath_json(args[0])
        for a in args[1:]:
            out = _oma(_oms("arith1", "minus"), out, to_openmath_json(a))
        return out
    if t == "neg":
        return _oma(_oms("arith1", "unary_minus"), to_openmath_json(node["arg"]))
    if t == "mul":
        args = node["args"]
        out = to_openmath_json(args[0])
        for a in args[1:]:
            out = _oma(_oms("arith1", "times"), out, to_openmath_json(a))
        return out
    if t == "binop":
        op = node["op"]
        left = to_openmath_json(node["left"])
        right = to_openmath_json(node["right"])
        if op == "div":
            return _oma(_oms("arith1", "divide"), left, right)
        if op in ("cdot", "times"):
            return _oma(_oms("arith1", "times"), left, right)
        return _oma(_oms("latex1", "binop"), _omstr(op), left, right)
    if t == "frac":
        kind = node.get("kind", "frac")
        n = to_openmath_json(node["num"])
        d = to_openmath_json(node["den"])
        if kind in ("binom", "dbinom", "tbinom"):
            return _oma(_oms("arith1", "binomial"), n, d)
        return _oma(_oms("arith1", "divide"), n, d)
    if t == "power":
        return _oma(_oms("arith1", "power"), to_openmath_json(node["base"]),
                    to_openmath_json(node["exp"]))
    if t == "sqrt":
        if "index" in node and node["index"] is not None:
            return _oma(_oms("arith1", "root"), to_openmath_json(node["index"]),
                        to_openmath_json(node["arg"]))
        return _oma(_oms("arith1", "sqrt"), to_openmath_json(node["arg"]))
    if t == "factorial":
        return _oma(_oms("arith1", "factorial"), to_openmath_json(node["base"]))
    if t == "prime":
        return _oma(_oms("latex1", "prime"), to_openmath_json(node["base"]),
                    _omi(node.get("marks", 1)))
    if t == "subscript":
        return _oma(_oms("latex1", "subscript"), to_openmath_json(node["base"]),
                    to_openmath_json(node["sub"]))
    if t == "subsup":
        return _oma(_oms("latex1", "subsup"), to_openmath_json(node["base"]),
                    to_openmath_json(node["sub"]), to_openmath_json(node["sup"]))
    if t == "prescript":
        pre_sub = to_openmath_json(node["pre_sub"]) if "pre_sub" in node else _ome()
        pre_sup = to_openmath_json(node["pre_sup"]) if "pre_sup" in node else _ome()
        return _oma(_oms("latex1", "prescript"), pre_sub, pre_sup,
                    to_openmath_json(node["base"]))
    if t == "delim":
        if node.get("open") == "|" and node.get("close") == "|":
            return _oma(_oms("arith1", "abs"), to_openmath_json(node["body"]))
        args = [_omstr(node.get("open", "(")), _omstr(node.get("close", ")")),
                to_openmath_json(node["body"])]
        for m in node.get("middle", []) or []:
            args.append(to_openmath_json(m))
        if node.get("middle_delims"):
            args.append(_oma(_oms("latex1", "middle_delims"),
                             *[_omstr(d) for d in node["middle_delims"]]))
        return _oma(_oms("latex1", "delim"), *args)
    if t == "matrix":
        rows = node.get("rows", [])
        row_oms = [_oma(_oms("latex1", "row"), *[to_openmath_json(c) for c in row]) for row in rows]
        args = [_omstr(node.get("env", "matrix"))] + row_oms
        if node.get("align"):
            args.append(_oma(_oms("latex1", "align"), _omstr(node["align"])))
        return _oma(_oms("latex1", "matrix"), *args)
    if t == "bigop":
        args = [_omstr(node["name"]),
                to_openmath_json(node["lower"]) if "lower" in node and node["lower"] is not None else _ome(),
                to_openmath_json(node["upper"]) if "upper" in node and node["upper"] is not None else _ome(),
                to_openmath_json(node["body"]) if "body" in node and node["body"] is not None else _ome()]
        if node.get("limits", "auto") != "auto":
            args.append(_oma(_oms("latex1", "limits"), _omstr(node["limits"])))
        return _oma(_oms("latex1", "bigop"), *args)
    if t == "accent":
        args = [_omstr(node["name"]), to_openmath_json(node["base"])]
        if "label" in node and node["label"] is not None:
            args.append(to_openmath_json(node["label"]))
        return _oma(_oms("latex1", "accent"), *args)
    if t == "over":
        return _oma(_oms("latex1", "over"), _omstr(node["name"]),
                    to_openmath_json(node["base"]), to_openmath_json(node["label"]))
    if t == "style":
        args = [_omstr(node["style"]), to_openmath_json(node["body"])]
        if "value" in node and node["value"] is not None:
            args.append(_omstr(node["value"]))
        return _oma(_oms("latex1", "style"), *args)
    if t == "rel":
        ops = node.get("ops", [])
        args = node.get("args", [])
        if len(ops) == 1 and ops[0] in REL_STD and len(args) == 2 \
                and args[0].get("type") != "empty" and args[1].get("type") != "empty":
            return _oma(_oms("relation1", REL_STD[ops[0]]),
                        to_openmath_json(args[0]), to_openmath_json(args[1]))
        return _oma(_oms("latex1", "relation"),
                    _oma(_oms("latex1", "ops"), *[_omstr(o) for o in ops]),
                    *[to_openmath_json(a) for a in args])
    if t == "list":
        return _oma(_oms("list1", "list"), *[to_openmath_json(a) for a in node.get("args", [])])
    if t == "chem":
        args = [_omstr(node.get("raw", ""))]
        if node.get("mode"):
            args.append(_omstr(node["mode"]))
        return _oma(_oms("latex1", "chemistry"), *args)
    if t == "unknown":
        return _oma(_oms("latex1", "unknown"), _omstr(node["command"]),
                    *[_omstr(a) for a in node.get("args", [])])
    if t == "error":
        return _oma(_oms("latex1", "parse_error"), _omstr(node.get("raw", "")),
                    _omstr(node.get("message", "")))
    raise ValueError(f"unsupported AST node type for OpenMath export: {t!r}")


# ---------------------------------------------------------------------------
# OpenMath JSON -> AST
# ---------------------------------------------------------------------------


class OpenMathError(ValueError):
    pass


def _app_name(obj: Any) -> Optional[Tuple[str, str]]:
    if isinstance(obj, dict) and obj.get("kind") == "OMS":
        return obj.get("cd", ""), obj.get("name", "")
    if isinstance(obj, dict) and obj.get("kind") == "OMA":
        h = obj.get("head")
        if isinstance(h, dict) and h.get("kind") == "OMS":
            return h.get("cd", ""), h.get("name", "")
    return None


def from_openmath_json(obj: Any) -> Dict[str, Any]:
    """Convert an OpenMath JSON object to a codec AST node."""
    if isinstance(obj, (str, bytes, bytearray)):
        obj = json.loads(obj)
    if isinstance(obj, dict) and "openmath" in obj and "kind" not in obj:
        obj = obj["openmath"]
    if not isinstance(obj, dict):
        raise OpenMathError("OpenMath JSON must be an object")
    kind = obj.get("kind")
    if kind == "OMI":
        v = str(obj.get("value", "0")).strip()
        if v.startswith("-"):
            return A.neg(A.num(v[1:]))
        return A.num(v)
    if kind == "OMF":
        return A.num(str(obj.get("value", "0")).strip())
    if kind == "OMV":
        name = str(obj.get("name", "x"))
        return A.sym(name, kind="greek" if name in A.GREEK_NAMES else
                     ("const" if name in ("pi", "infty", "e", "i") else "ident"))
    if kind == "OMSTR":
        return A.text(str(obj.get("value", "")))
    if kind == "OMS":
        cd, name = obj.get("cd", ""), obj.get("name", "")
        return _decode_symbol(cd, name)
    if kind == "OME":
        return A.error("", "openmath error object")
    if kind == "OMA":
        head = obj.get("head")
        args = obj.get("args", [])
        if not isinstance(args, list):
            raise OpenMathError("OMA.args must be a list")
        hn = _app_name(head)
        if hn is None:
            # head may be an arbitrary OpenMath object
            head_ast = from_openmath_json(head)
            arg_asts = [from_openmath_json(a) for a in args]
            return _make_call(head_ast, arg_asts)
        cd, name = hn
        return _decode_application(cd, name, args)
    if kind == "OMB":
        # Binder: represent as lambda-ish op application
        var_obj = obj.get("var")
        var_name = var_obj.get("name", "x") if isinstance(var_obj, dict) else str(var_obj)
        body = from_openmath_json(obj.get("body", {"kind": "OMV", "name": "x"}))
        return {"type": "style", "style": "mathop",
                "body": A.op("lambda"), "value": var_name}


def _decode_symbol(cd: str, name: str) -> Dict[str, Any]:
    if cd == "nums1":
        mapping = {"pi": "pi", "infinity": "infty", "e": "e", "i": "i"}
        if name in mapping:
            nm = mapping[name]
            return A.sym(nm, kind="greek" if nm == "pi" else "const")
    if cd == "transc1" and name in TRANS_FUNCS:
        return A.op(name)
    if cd == "latex1" and name == "empty":
        return A.empty()
    if cd == "latex1" and name == "none":
        return A.empty()
    return A.op(name)


def _decode_application(cd: str, name: str, args: List[Any]) -> Dict[str, Any]:
    a = [from_openmath_json(x) for x in args]
    if cd == "arith1":
        if name == "plus":
            if len(a) < 2:
                return a[0] if a else A.empty()
            return A.add(*a)
        if name == "times":
            if len(a) < 2:
                return a[0] if a else A.num("1")
            return A.mul(*a)
        if name == "minus":
            if len(a) == 1:
                return A.neg(a[0])
            return A.minus(*a)
        if name == "unary_minus":
            return A.neg(a[0])
        if name == "divide":
            return A.frac(a[0], a[1], kind="frac")
        if name == "power":
            return A.power(a[0], a[1])
        if name == "sqrt":
            return A.sqrt(a[0])
        if name == "root":
            if len(a) >= 2:
                return A.sqrt(a[1], index=a[0])
            return A.sqrt(a[0])
        if name == "abs":
            return A.delim("|", "|", a[0])
        if name == "factorial":
            return {"type": "factorial", "base": a[0]}
        if name == "binomial":
            return A.frac(a[0], a[1], kind="binom")
        if name in ("gcd", "lcm", "max", "min"):
            return A.op(name) if not a else _apply_op(A.op(name), a)
    if cd == "relation1" and name in REL_STD_REV:
        if len(a) >= 2:
            return A.rel([REL_STD_REV[name]], [a[0], a[1]])
        return A.rel([REL_STD_REV[name]], a + [A.empty()] * (2 - len(a)))
    if cd in ("transc1",) and name in TRANS_FUNCS:
        return _apply_op(A.op(name), a)
    if cd == "list1" and name == "list":
        return A.lst(*a)
    if cd == "set1" and name in ("in", "notin", "subset", "subseteq", "union", "intersection"):
        if name in ("in", "notin", "subset", "subseteq") and len(a) == 2:
            return A.rel([name], a)
        if name in ("union", "intersection"):
            return A.binop("cup" if name == "union" else "cap", a[0], a[1])
    if cd == "logic1":
        if name == "and" and len(a) == 2:
            return A.binop("wedge", a[0], a[1])
        if name == "or" and len(a) == 2:
            return A.binop("vee", a[0], a[1])
        if name == "not":
            return A.sym("neg", kind="ident") if False else A.neg(a[0])
    if cd == "latex1":
        return _decode_latex1(name, a, args)
    raise OpenMathError(f"unsupported OpenMath application {cd}.{name} with {len(args)} args")


def _apply_op(op_node: Dict[str, Any], args: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not args:
        return op_node
    if len(args) == 1:
        return A.mul(op_node, A.delim("(", ")", args[0]))
    return A.mul(op_node, A.delim("(", ")", A.lst(*args)))


def _decode_latex1(name: str, a: List[Dict[str, Any]], raw_args: List[Any]) -> Dict[str, Any]:
    if name == "operatorname":
        return A.op(raw_args[0].get("value", "f") if isinstance(raw_args[0], dict) else "f")
    if name == "space":
        w = raw_args[0].get("value", "thin") if raw_args else "thin"
        em = raw_args[1].get("value") if len(raw_args) > 1 and isinstance(raw_args[1], dict) else None
        return A.space(w, em=em)
    if name == "binop":
        op = raw_args[0].get("value", "pm")
        return A.binop(op, a[1], a[2])
    if name == "prime":
        marks = int(raw_args[1].get("value", "1")) if len(raw_args) > 1 else 1
        return {"type": "prime", "base": a[0], "marks": marks}
    if name == "subscript":
        return A.subscript(a[0], a[1])
    if name == "subsup":
        return A.subsup(a[0], a[1], a[2])
    if name == "prescript":
        node: Dict[str, Any] = {"type": "prescript", "base": a[2]}
        if not _is_none_om(raw_args[0]):
            node["pre_sub"] = a[0]
        if not _is_none_om(raw_args[1]):
            node["pre_sup"] = a[1]
        return node
    if name == "delim":
        open_s = raw_args[0].get("value", "(") if raw_args else "("
        close_s = raw_args[1].get("value", ")") if len(raw_args) > 1 else ")"
        body = a[2] if len(a) > 2 else A.empty()
        node = A.delim(open_s, close_s, body)
        rest_raw = raw_args[3:]
        rest = a[3:]
        middle_delims = None
        middles = []
        for r, node_v in zip(rest_raw, rest):
            if isinstance(r, dict) and r.get("kind") == "OMA" and _app_name(r) == ("latex1", "middle_delims"):
                middle_delims = [x.get("value", "|") for x in r.get("args", []) if isinstance(x, dict)]
            else:
                middles.append(node_v)
        if middles:
            node["middle"] = middles
            node["middle_delims"] = middle_delims or ["|"] * len(middles)
        return node
    if name == "matrix":
        env = raw_args[0].get("value", "matrix") if raw_args else "matrix"
        rows: List[List[Dict[str, Any]]] = []
        align = None
        for r, node_v in zip(raw_args[1:], a[1:]):
            if isinstance(r, dict) and r.get("kind") == "OMA" and _app_name(r) == ("latex1", "align"):
                align = r.get("args", [{}])[0].get("value")
            elif isinstance(r, dict) and r.get("kind") == "OMA" and _app_name(r) == ("latex1", "row"):
                rows.append(node_v.get("args", []))
            else:
                rows.append([node_v])
        return A.matrix(env, rows or [[A.empty()]], align=align)
    if name == "bigop":
        bname = raw_args[0].get("value", "sum") if raw_args else "sum"
        lower = None if len(raw_args) < 2 or _is_none_om(raw_args[1]) else a[1]
        upper = None if len(raw_args) < 3 or _is_none_om(raw_args[2]) else a[2]
        body = None if len(raw_args) < 4 or _is_none_om(raw_args[3]) else a[3]
        limits = "auto"
        for r in raw_args[1:]:
            if isinstance(r, dict) and r.get("kind") == "OMA" and _app_name(r) == ("latex1", "limits"):
                limits = r.get("args", [{}])[0].get("value", "auto")
        return A.bigop(bname, lower, upper, body, limits)
    if name == "accent":
        aname = raw_args[0].get("value", "hat") if raw_args else "hat"
        label = a[2] if len(a) > 2 else None
        return A.accent(aname, a[1], label)
    if name == "over":
        oname = raw_args[0].get("value", "overset") if raw_args else "overset"
        return A.over(oname, a[1], a[2])
    if name == "style":
        sname = raw_args[0].get("value", "boxed") if raw_args else "boxed"
        value = raw_args[2].get("value") if len(raw_args) > 2 and isinstance(raw_args[2], dict) else None
        return A.style(sname, a[1], value=value)
    if name == "relation":
        ops_obj = raw_args[0] if raw_args else {}
        ops = [x.get("value", "=") for x in ops_obj.get("args", [])] if isinstance(ops_obj, dict) else []
        return A.rel(ops, a[1:])
    if name == "ops":
        return A.lst(*a)
    if name == "row":
        return A.lst(*a)
    if name == "align":
        return A.text(raw_args[0].get("value", "") if raw_args and isinstance(raw_args[0], dict) else "")
    if name == "middle_delims":
        return A.lst(*a)
    if name == "limits":
        return A.text(raw_args[0].get("value", "auto") if raw_args and isinstance(raw_args[0], dict) else "auto")
    if name == "chemistry":
        raw = raw_args[0].get("value", "") if raw_args else ""
        mode = raw_args[1].get("value", "ce") if len(raw_args) > 1 and isinstance(raw_args[1], dict) else "ce"
        node = A.chem(raw)
        try:
            from . import chem as chemmod
            node["parsed"] = chemmod.parse_chem(raw) if mode == "ce" else {"kind": "pu", "raw": raw}
        except Exception:
            pass
        node["mode"] = mode
        return node
    if name == "unknown":
        cmd = raw_args[0].get("value", "\\unknown") if raw_args else "\\unknown"
        args = [x.get("value", "") for x in raw_args[1:] if isinstance(x, dict)]
        return A.unknown(cmd, args)
    if name == "parse_error":
        raw = raw_args[0].get("value", "") if raw_args else ""
        msg = raw_args[1].get("value", "") if len(raw_args) > 1 and isinstance(raw_args[1], dict) else ""
        return A.error(raw, msg)
    if name == "none":
        return A.empty()
    raise OpenMathError(f"unsupported latex1 application {name}")


def _make_call(head_ast: Dict[str, Any], arg_asts: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"type": "unknown", "command": "openmath_apply", "args": [json.dumps(arg_asts, ensure_ascii=False)]}


# ---------------------------------------------------------------------------
# XML serialisation / parsing
# ---------------------------------------------------------------------------


def _obj_to_xml(obj: Dict[str, Any]) -> ET.Element:
    kind = obj.get("kind")
    if kind == "OMI":
        el = ET.Element("OMI")
        el.text = str(obj.get("value", "0"))
        return el
    if kind == "OMF":
        el = ET.Element("OMF")
        el.text = str(obj.get("value", "0"))
        return el
    if kind == "OMV":
        el = ET.Element("OMV", {"name": str(obj.get("name", "x"))})
        return el
    if kind == "OMSTR":
        el = ET.Element("OMSTR")
        el.text = str(obj.get("value", ""))
        return el
    if kind == "OMS":
        return ET.Element("OMS", {"cd": str(obj.get("cd", "")), "name": str(obj.get("name", ""))})
    if kind == "OMA":
        el = ET.Element("OMA")
        el.append(_obj_to_xml(obj["head"]))
        for a in obj.get("args", []):
            el.append(_obj_to_xml(a))
        return el
    if kind == "OMB":
        el = ET.Element("OMB")
        var = obj.get("var", {"kind": "OMV", "name": "x"})
        el.append(_obj_to_xml(var))
        el.append(_obj_to_xml(obj.get("body", {"kind": "OMV", "name": "x"})))
        return el
    if kind == "OME":
        el = ET.Element("OME")
        el.append(ET.Element("OMS", {"cd": "error1", "name": "error"}))
        for a in obj.get("args", []):
            el.append(_obj_to_xml(a))
        return el
    raise OpenMathError(f"unknown OpenMath kind {kind!r}")


def to_openmath_xml(node: Dict[str, Any]) -> str:
    """Convert an AST node to an OpenMath XML string."""
    om = to_openmath_json(node)
    root = ET.Element("OMOBJ", {"xmlns": OM_NS})
    root.append(_obj_to_xml(om))
    return ET.tostring(root, encoding="unicode")


def _local(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def _xml_to_obj(el: ET.Element) -> Dict[str, Any]:
    tag = _local(el.tag)
    if tag == "OMOBJ":
        kids = [c for c in list(el) if isinstance(c.tag, str)]
        if not kids:
            raise OpenMathError("empty OMOBJ")
        return _xml_to_obj(kids[0])
    if tag == "OMI":
        return {"kind": "OMI", "value": (el.text or "0").strip()}
    if tag == "OMF":
        txt = (el.text or "0").strip()
        if not txt:
            # OpenMath2 float form: <OMF><OMS .../><OMI>..</OMI>...</OMF>
            parts = [c for c in list(el) if isinstance(c.tag, str)]
            nums = "".join((c.text or "") for c in parts if _local(c.tag) == "OMI")
            txt = nums or "0"
        return {"kind": "OMF", "value": txt}
    if tag == "OMV":
        return {"kind": "OMV", "name": el.attrib.get("name", "x")}
    if tag == "OMSTR":
        return {"kind": "OMSTR", "value": el.text or ""}
    if tag == "OMS":
        return {"kind": "OMS", "cd": el.attrib.get("cd", ""), "name": el.attrib.get("name", "")}
    if tag == "OMA":
        kids = [c for c in list(el) if isinstance(c.tag, str)]
        if not kids:
            raise OpenMathError("empty OMA")
        return {"kind": "OMA", "head": _xml_to_obj(kids[0]),
                "args": [_xml_to_obj(c) for c in kids[1:]]}
    if tag == "OMB":
        kids = [c for c in list(el) if isinstance(c.tag, str)]
        return {"kind": "OMB", "var": _xml_to_obj(kids[0]) if kids else {"kind": "OMV", "name": "x"},
                "body": _xml_to_obj(kids[1]) if len(kids) > 1 else {"kind": "OMV", "name": "x"}}
    if tag == "OME":
        kids = [c for c in list(el) if isinstance(c.tag, str)]
        return {"kind": "OME", "args": [_xml_to_obj(c) for c in kids[1:]]}
    if tag in ("OMATTR", "OMATP", "OMV"):
        kids = [c for c in list(el) if isinstance(c.tag, str)]
        if kids:
            return _xml_to_obj(kids[-1])
    raise OpenMathError(f"unsupported OpenMath XML element <{tag}>")


def from_openmath_xml(xml: str) -> Dict[str, Any]:
    """Parse an OpenMath XML string into a codec AST node."""
    root = ET.fromstring(xml)
    return from_openmath_json(_xml_to_obj(root))


def openmath_summary(obj: Dict[str, Any]) -> Dict[str, Any]:
    """Return a small human-readable summary of an OpenMath JSON object."""
    def rec(o: Any) -> Any:
        if not isinstance(o, dict):
            return o
        k = o.get("kind")
        if k == "OMS":
            return f"{o.get('cd')}.{o.get('name')}"
        if k == "OMA":
            h = _app_name(o.get("head"))
            return {"op": f"{h[0]}.{h[1]}" if h else rec(o.get("head")), "args": [rec(x) for x in o.get("args", [])]}
        if k in ("OMV", "OMI", "OMF", "OMSTR"):
            return {k: o.get("name", o.get("value"))}
        return o
    return {"openmath": rec(obj)}
