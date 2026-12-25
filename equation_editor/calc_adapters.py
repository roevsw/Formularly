"""Formularly calculator adapter layer — Python parity implementation.

This module mirrors the JavaScript modules ``src/calc-ir.js``,
``src/calc-input.js`` and ``src/calc-bridge.js`` so the Python service and the
browser calculator agree byte for byte on the canonical expression IR, the
canonical text form and the editor-AST bridge.

Public API
----------
Errors           CalcError, CalcInputError, CalcAdapterError
IR               canonicalize_decimal, canonicalize, validate_ir, serialize_ir,
                 deserialize_ir, ir_equals, ir_key, to_canonical_text,
                 walk_ir, ir_children, precedence_of, constant_name,
                 canonical_symbol_name, is_function_name, function_info
Constructors     num, sym, neg, op, add, sub, mul, div, pow_, mod, factorial,
                 percent, degree, call, root, subscript, matrix, vector,
                 list_, relation, solution, integral, sum_, product, limit,
                 derivative, accent, overunder, chem
Input            tokenize_calculator_input, parse_tokens, parse_calculator_input,
                 try_parse_calculator_input, normalize_calculator_input,
                 detect_input_format
Editor bridge    from_editor_ast, to_editor_ast, to_editor_nodes,
                 result_to_editor_ast, build_insertion, coerce_to_ir

Camel-case aliases matching the JavaScript exports are provided at the end of
the module for callers that prefer them.
"""

from __future__ import annotations

import json
import math
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

IR_VERSION = 1
MAX_LENGTH = 20000
MAX_DEPTH = 80

BINARY_OPS = ("+", "-", "*", "/", "^", "mod")
RELATION_OPS = ("=", "<", ">", "<=", ">=", "!=", "≈", "->")
MATRIX_FENCES = ("paren", "bracket", "brace", "braceLeft", "bar", "norm")
LIMIT_DIRECTIONS = ("both", "left", "right")

GREEK_TO_NAME = {
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "ϵ": "epsilon",
    "ζ": "zeta", "η": "eta", "θ": "theta", "ϑ": "theta", "ι": "iota", "κ": "kappa",
    "λ": "lambda", "μ": "mu", "ν": "nu", "ξ": "xi", "ο": "omicron", "π": "pi", "ϖ": "pi",
    "ρ": "rho", "ϱ": "rho", "σ": "sigma", "ς": "sigma", "τ": "tau", "υ": "upsilon",
    "φ": "phi", "ϕ": "phi", "χ": "chi", "ψ": "psi", "ω": "omega",
    "Γ": "Gamma", "Δ": "Delta", "Θ": "Theta", "Λ": "Lambda", "Ξ": "Xi", "Π": "Pi",
    "Σ": "Sigma", "Υ": "Upsilon", "Φ": "Phi", "Ψ": "Psi", "Ω": "Omega",
}

_EXCLUDED_GREEK = {"ϵ", "ϑ", "ϖ", "ϱ", "ς", "ϕ"}
NAME_TO_GREEK = {name: ch for ch, name in GREEK_TO_NAME.items() if ch not in _EXCLUDED_GREEK}
GREEK_NAME_SET = set(GREEK_TO_NAME.values())

CONSTANT_NAMES = ("pi", "tau", "phi", "e", "i", "inf", "ans", *sorted(GREEK_NAME_SET))
CONSTANT_LOOKUP = {name.lower(): name for name in CONSTANT_NAMES}
CONSTANT_LOOKUP["infinity"] = "inf"

# name, min args, max args (None = unbounded), implicit single argument allowed
_FUNCTION_DEFS = [
    ("sin", 1, 1, True), ("cos", 1, 1, True), ("tan", 1, 1, True),
    ("csc", 1, 1, True), ("sec", 1, 1, True), ("cot", 1, 1, True),
    ("asin", 1, 1, True), ("acos", 1, 1, True), ("atan", 1, 1, True),
    ("acsc", 1, 1, True), ("asec", 1, 1, True), ("acot", 1, 1, True),
    ("sinh", 1, 1, True), ("cosh", 1, 1, True), ("tanh", 1, 1, True),
    ("csch", 1, 1, True), ("sech", 1, 1, True), ("coth", 1, 1, True),
    ("asinh", 1, 1, True), ("acosh", 1, 1, True), ("atanh", 1, 1, True),
    ("acsch", 1, 1, True), ("asech", 1, 1, True), ("acoth", 1, 1, True),
    ("exp", 1, 1, True), ("ln", 1, 1, True), ("log", 1, 2, True),
    ("log10", 1, 1, True), ("log2", 1, 1, True),
    ("abs", 1, 1, True), ("sign", 1, 1, True), ("floor", 1, 1, True),
    ("ceil", 1, 1, True), ("round", 1, 2, True), ("trunc", 1, 1, True),
    ("frac", 1, 1, True), ("deg", 1, 1, True),
    ("min", 1, None, False), ("max", 1, None, False),
    ("gcd", 2, None, False), ("lcm", 2, None, False),
    ("mod", 2, 2, False), ("nCr", 2, 2, False), ("nPr", 2, 2, False),
    ("fact", 1, 1, True), ("sqrt", 1, 1, True), ("cbrt", 1, 1, True),
    ("root", 1, 2, False), ("sub", 2, 2, False),
    ("atan2", 2, 2, False),
    ("re", 1, 1, True), ("im", 1, 1, True), ("arg", 1, 1, True), ("conj", 1, 1, True),
    ("det", 1, 1, False), ("inv", 1, 1, False), ("transpose", 1, 1, False),
    ("rank", 1, 1, False), ("trace", 1, 1, False), ("adj", 1, 1, False),
    ("norm", 1, 2, False), ("dot", 2, 2, False), ("cross", 2, 2, False),
    ("mean", 1, None, False), ("median", 1, None, False), ("mode", 1, None, False),
    ("stdev", 1, None, False), ("stdevp", 1, None, False),
    ("variance", 1, None, False), ("var", 1, None, False), ("varp", 1, None, False),
    ("count", 1, None, False),
    ("random", 0, 0, False), ("rand", 0, 0, False), ("randint", 2, 2, False),
]

FUNCTION_TABLE = {name: {"name": name, "min": mn, "max": mx, "implicit": imp} for name, mn, mx, imp in _FUNCTION_DEFS}

_FUNCTION_ALIASES = {
    "arcsin": "asin", "arccos": "acos", "arctan": "atan",
    "arccsc": "acsc", "arcsec": "asec", "arccot": "acot",
    "arcsinh": "asinh", "arsinh": "asinh", "arccosh": "acosh", "arcosh": "acosh",
    "arctanh": "atanh", "artanh": "atanh", "arccsch": "acsch", "arcsch": "acsch",
    "arcsech": "asech", "arsech": "asech", "arccoth": "acoth", "arcoth": "acoth",
    "sgn": "sign", "lg": "log10", "ncr": "nCr", "npr": "nPr",
    "binom": "nCr", "choose": "nCr", "factorial": "fact",
}

FUNCTION_LOOKUP: Dict[str, Tuple[str, Dict[str, Any]]] = {}
for _name, _meta in FUNCTION_TABLE.items():
    FUNCTION_LOOKUP[_name.lower()] = (_name, _meta)
for _alias, _name in _FUNCTION_ALIASES.items():
    FUNCTION_LOOKUP[_alias] = (_name, FUNCTION_TABLE[_name])

INVERSE_FUNCTIONS = {
    "sin": "asin", "cos": "acos", "tan": "atan", "csc": "acsc", "sec": "asec", "cot": "acot",
    "sinh": "asinh", "cosh": "acosh", "tanh": "atanh", "csch": "acsch", "sech": "asech", "coth": "acoth",
}

ACCENT_KINDS = (
    "hat", "widehat", "tilde", "widetilde", "bar", "vec", "dot", "ddot", "dddot",
    "check", "breve", "ring", "overrightarrow", "overleftarrow", "overleftrightarrow",
    "underrightarrow", "underleftarrow",
)
OVERUNDER_KINDS = ("overline", "underline", "overbrace", "underbrace", "overset", "underset", "stackrel")

_RELATION_ALIASES = {
    "==": "=", "≤": "<=", "≥": ">=", "≠": "!=", "→": "->", "\\to": "->",
    "~=": "≈", "∼": "≈", "≈": "≈",
}
_MATRIX_FENCE_ALIASES = {
    "pmatrix": "paren", "bmatrix": "bracket", "Bmatrix": "brace", "cases": "braceLeft",
    "vmatrix": "bar", "Vmatrix": "norm", "matrix": "paren", "none": "paren",
    "array": "paren", "paren": "paren", "bracket": "bracket", "brace": "brace",
    "braceLeft": "braceLeft", "bar": "bar", "norm": "norm",
}


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class CalcError(Exception):
    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        for key, value in details.items():
            if value is not None:
                setattr(self, key, value)

    def to_json(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"name": type(self).__name__, "code": self.code, "message": self.message}
        for key in ("position", "line", "column", "length", "path"):
            if hasattr(self, key):
                out[key] = getattr(self, key)
        return out


class CalcInputError(CalcError):
    pass


class CalcAdapterError(CalcError):
    pass


def position_info(source: str, offset: int) -> Dict[str, int]:
    text = "" if source is None else str(source)
    try:
        pos = int(offset)
    except (TypeError, ValueError):
        pos = 0
    pos = max(0, min(pos, len(text)))
    line = 1
    column = 1
    for ch in text[:pos]:
        if ch == "\n":
            line += 1
            column = 1
        else:
            column += 1
    return {"position": pos, "line": line, "column": column}


def input_error(code: str, detail: str, source: Optional[str], offset: int, **extra: Any) -> CalcInputError:
    if source is None:
        pos = offset if isinstance(offset, int) else 0
        return CalcInputError(code, f"{detail} at position {pos}", position=pos, **extra)
    info = position_info(str(source), offset)
    details = dict(info)
    details.update(extra)
    return CalcInputError(code, f"{detail} at line {info['line']}, column {info['column']}", **details)


# ---------------------------------------------------------------------------
# IR canonicalisation
# ---------------------------------------------------------------------------

def is_function_name(name: Any) -> bool:
    return str(name or "").lower() in FUNCTION_LOOKUP


def function_info(name: Any) -> Optional[Dict[str, Any]]:
    hit = FUNCTION_LOOKUP.get(str(name or "").lower())
    if not hit:
        return None
    return dict(hit[1], name=hit[0])


def constant_name(name: Any) -> Optional[str]:
    raw = str(name if name is not None else "").strip()
    if not raw:
        return None
    if raw in GREEK_TO_NAME:
        return GREEK_TO_NAME[raw]
    if raw in GREEK_NAME_SET:
        return raw
    if len(raw) > 1:
        lower = raw.lower()
        if lower == "infinity":
            return "inf"
        if lower in ("pi", "tau", "phi", "ans", "inf") or lower in GREEK_NAME_SET:
            return lower
        return None
    return raw if raw in ("e", "i") else None


def canonical_symbol_name(name: Any) -> str:
    constant = constant_name(name)
    return constant if constant is not None else str(name if name is not None else "").strip()


def canonicalize_decimal(value: Any) -> str:
    if isinstance(value, bool):
        raise CalcError("invalid_number", f"Unsupported numeric literal: {value}")
    if isinstance(value, int):
        s = str(value)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise CalcError("invalid_number", f"Number is not finite: {value}")
        s = repr(value)
        if s.endswith(".0"):
            s = s[:-2]
    elif isinstance(value, str):
        s = value.strip()
    else:
        raise CalcError("invalid_number", f"Unsupported numeric literal: {value}")
    if not s:
        raise CalcError("invalid_number", "Empty numeric literal")
    import re as _re
    m = _re.match(r"^([+-]?)(\d*)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$", s)
    if not m:
        raise CalcError("invalid_number", f"Invalid numeric literal: {s}")
    sign = "-" if m.group(1) == "-" else ""
    int_raw = m.group(2) or ""
    frac_raw = m.group(3) or ""
    exp_raw = m.group(4)
    if not int_raw and not frac_raw:
        raise CalcError("invalid_number", f"Invalid numeric literal: {s}")
    digits = (int_raw + frac_raw).lstrip("0")
    if not digits:
        return "0"
    exp = int(exp_raw) if exp_raw else 0
    if abs(exp) > 10000:
        raise CalcError("number_too_large", f"Exponent is out of range in {s}")
    exp -= len(frac_raw)
    trimmed = digits.rstrip("0")
    exp += len(digits) - len(trimmed)
    digits = trimmed
    if exp >= 0:
        if len(digits) + exp > 100000:
            raise CalcError("number_too_large", f"Numeric literal is too large: {s}")
        out = digits + "0" * exp
    else:
        point = len(digits) + exp
        if point > 100000:
            raise CalcError("number_too_large", f"Numeric literal is too large: {s}")
        if point > 0:
            out = f"{digits[:point]}.{digits[point:]}"
        else:
            if -point + len(digits) > 100000:
                raise CalcError("number_too_large", f"Numeric literal is too large: {s}")
            out = "0." + "0" * (-point) + digits
    return sign + out


def _invalid(message: str, path: Sequence[Any] = ()) -> CalcError:
    suffix = (" at " + ".".join(str(p) for p in path)) if path else ""
    return CalcError("invalid_ir", message + suffix, path=list(path))


def _canonical_function_name(name: Any) -> str:
    raw = str(name if name is not None else "").strip()
    if not raw:
        return raw
    hit = FUNCTION_LOOKUP.get(raw.lower())
    return hit[0] if hit else raw


def _derive_chem_kind(raw: str) -> str:
    import re as _re
    return "equation" if _re.search(r"->|→|⇌|<=>|\+", raw) else "formula"


def _require_child(node: Any, path: Sequence[Any], depth: int) -> Dict[str, Any]:
    return _canonicalize_node(node, path, depth + 1)


def _canonicalize_array(items: Any, path: Sequence[Any], depth: int) -> List[Dict[str, Any]]:
    if not isinstance(items, list):
        raise _invalid("Expected an array of nodes", path)
    return [_canonicalize_node(item, [*path, i], depth + 1) for i, item in enumerate(items)]


def _canonicalize_node(node: Any, path: Sequence[Any], depth: int) -> Dict[str, Any]:
    if depth > 256:
        raise _invalid("Expression is too deeply nested", path)
    if not isinstance(node, dict):
        raise _invalid("Node must be an object", path)
    t = node.get("type")
    if t == "num":
        try:
            value = canonicalize_decimal(node.get("value"))
        except CalcError as err:
            raise _invalid(err.message, path) from None
        return {"type": "num", "value": value}
    if t == "sym":
        name = node.get("name")
        if not isinstance(name, str) or not name.strip():
            raise _invalid("Symbol name must be a non-empty string", path)
        return {"type": "sym", "name": canonical_symbol_name(name)}
    if t == "neg":
        arg = _require_child(node.get("arg"), [*path, "arg"], depth)
        if arg["type"] in ("solution", "list", "relation"):
            raise _invalid("Invalid operand for unary minus", [*path, "arg"])
        if arg["type"] == "num":
            if arg["value"] == "0":
                return {"type": "num", "value": "0"}
            v = arg["value"]
            return {"type": "num", "value": v[1:] if v.startswith("-") else "-" + v}
        if arg["type"] == "neg":
            return arg["arg"]
        return {"type": "neg", "arg": arg}
    if t == "op":
        operator = str(node.get("op", "")).strip()
        op_map = {"−": "-", "×": "*", "·": "*", "⋅": "*", "÷": "/", "∕": "/", "**": "^", "∗": "*", "∙": "*"}
        canon_op = op_map.get(operator, operator)
        if canon_op not in BINARY_OPS:
            raise _invalid(f'Unknown operator "{operator}"', path)
        args = node.get("args")
        if not isinstance(args, list) or len(args) != 2:
            raise _invalid(f'Operator "{canon_op}" expects exactly two operands', path)
        a = _canonicalize_node(args[0], [*path, "args", 0], depth + 1)
        b = _canonicalize_node(args[1], [*path, "args", 1], depth + 1)
        for arg in (a, b):
            if arg["type"] in ("list", "solution"):
                raise _invalid("Lists and solution sets cannot be operands of an operator", path)
        return {"type": "op", "op": canon_op, "args": [a, b]}
    if t in ("factorial", "percent", "degree"):
        arg = _require_child(node.get("arg"), [*path, "arg"], depth)
        if arg["type"] in ("list", "solution", "relation"):
            raise _invalid(f'Postfix "{t}" cannot be applied to this expression', path)
        return {"type": t, "arg": arg}
    if t == "call":
        name_raw = node.get("name")
        if not isinstance(name_raw, str) or not name_raw.strip():
            raise _invalid("Function name must be a non-empty string", path)
        args_raw = node.get("args")
        if not isinstance(args_raw, list):
            raise _invalid("Function args must be an array", path)
        name = _canonical_function_name(name_raw)
        args = [_canonicalize_node(a, [*path, "args", i], depth + 1) for i, a in enumerate(args_raw)]
        for a in args:
            if a["type"] in ("list", "solution"):
                raise _invalid("Lists and solution sets cannot be function arguments", path)
        if name == "sqrt" and len(args) == 1:
            return _canonicalize_node({"type": "root", "index": None, "radicand": args[0]}, path, depth)
        if name == "cbrt" and len(args) == 1:
            return _canonicalize_node({"type": "root", "index": {"type": "num", "value": "3"}, "radicand": args[0]}, path, depth)
        if name == "root":
            if len(args) == 1:
                return _canonicalize_node({"type": "root", "index": None, "radicand": args[0]}, path, depth)
            if len(args) == 2:
                return _canonicalize_node({"type": "root", "index": args[1], "radicand": args[0]}, path, depth)
        if name == "sub" and len(args) == 2:
            return _canonicalize_node({"type": "sub", "base": args[0], "sub": args[1]}, path, depth)
        if name == "mod" and len(args) == 2:
            return _canonicalize_node({"type": "op", "op": "mod", "args": args}, path, depth)
        if name in ("fact", "factorial") and len(args) == 1:
            return _canonicalize_node({"type": "factorial", "arg": args[0]}, path, depth)
        if name == "deg" and len(args) == 1:
            return _canonicalize_node({"type": "degree", "arg": args[0]}, path, depth)
        meta = FUNCTION_TABLE.get(name)
        if meta:
            mx = meta["max"]
            if len(args) < meta["min"] or (mx is not None and len(args) > mx):
                expect = str(meta["min"]) if mx == meta["min"] else f"{meta['min']}..{'many' if mx is None else mx}"
                raise _invalid(f"Function {name} expects {expect} argument{'s' if mx != 1 else ''}, got {len(args)}", path)
        return {"type": "call", "name": name, "args": args}
    if t == "root":
        radicand = _require_child(node.get("radicand"), [*path, "radicand"], depth)
        index = None if node.get("index") is None else _require_child(node.get("index"), [*path, "index"], depth)
        if index and index["type"] == "num" and index["value"] == "2":
            index = None
        if radicand["type"] in ("list", "solution", "relation"):
            raise _invalid("Invalid radicand", path)
        if index and index["type"] in ("list", "solution", "relation"):
            raise _invalid("Invalid root index", path)
        return {"type": "root", "index": index, "radicand": radicand}
    if t == "sub":
        base = _require_child(node.get("base"), [*path, "base"], depth)
        sub_node = _require_child(node.get("sub"), [*path, "sub"], depth)
        if base["type"] in ("list", "solution", "relation") or sub_node["type"] in ("solution", "relation"):
            raise _invalid("Invalid subscript operands", path)
        return {"type": "sub", "base": base, "sub": sub_node}
    if t == "matrix":
        rows_raw = node.get("rows")
        if not isinstance(rows_raw, list) or not rows_raw:
            raise _invalid("Matrix must have at least one row", path)
        fence_raw = "paren" if node.get("fence") is None else str(node.get("fence"))
        fence = _MATRIX_FENCE_ALIASES.get(fence_raw)
        if not fence:
            raise _invalid(f'Unknown matrix fence "{fence_raw}"', path)
        cols = None
        rows = []
        for r, row in enumerate(rows_raw):
            if not isinstance(row, list) or not row:
                raise _invalid("Matrix rows must be non-empty arrays", [*path, "rows", r])
            if cols is None:
                cols = len(row)
            elif len(row) != cols:
                raise _invalid("Matrix rows must all have the same length", [*path, "rows", r])
            out_row = []
            for c, cell in enumerate(row):
                cnode = _canonicalize_node(cell, [*path, "rows", r, c], depth + 1)
                if cnode["type"] in ("list", "solution"):
                    raise _invalid("Invalid matrix cell", [*path, "rows", r, c])
                out_row.append(cnode)
            rows.append(out_row)
        return {"type": "matrix", "fence": fence, "rows": rows}
    if t == "vector":
        items_raw = node.get("items")
        if not isinstance(items_raw, list) or not items_raw:
            raise _invalid("Vector must have at least one item", path)
        items = _canonicalize_array(items_raw, [*path, "items"], depth)
        for item in items:
            if item["type"] in ("list", "solution", "relation"):
                raise _invalid("Invalid vector item", path)
        return {"type": "vector", "items": items}
    if t == "list":
        items_raw = node.get("items")
        if not isinstance(items_raw, list) or not items_raw:
            raise _invalid("List must have at least one item", path)
        flattened: List[Dict[str, Any]] = []
        for i, item in enumerate(items_raw):
            cnode = _canonicalize_node(item, [*path, "items", i], depth + 1)
            if cnode["type"] == "list":
                flattened.extend(cnode["items"])
            else:
                flattened.append(cnode)
        if len(flattened) == 1:
            return flattened[0]
        return _normalize_list(flattened)
    if t == "relation":
        operator = _RELATION_ALIASES.get(str(node.get("op", "")), str(node.get("op", "")))
        if operator not in RELATION_OPS:
            raise _invalid(f'Unknown relation "{node.get("op")}"', path)
        left = _require_child(node.get("left"), [*path, "left"], depth)
        right = _require_child(node.get("right"), [*path, "right"], depth)
        if operator == "=" and left["type"] == "sym" and right["type"] == "list":
            return _canonicalize_node({"type": "solution", "variable": left["name"], "values": right["items"]}, path, depth)
        if left["type"] == "solution" or right["type"] == "solution":
            raise _invalid("Solution sets cannot be relation operands", path)
        if left["type"] == "list" or right["type"] == "list":
            raise _invalid("Lists cannot be relation operands", path)
        return {"type": "relation", "op": operator, "left": left, "right": right}
    if t == "solution":
        variable_raw = node.get("variable")
        if not isinstance(variable_raw, str) or not variable_raw.strip():
            raise _invalid("Solution variable must be a non-empty string", path)
        values_raw = node.get("values")
        if not isinstance(values_raw, list) or not values_raw:
            raise _invalid("Solution must have at least one value", path)
        variable = canonical_symbol_name(variable_raw)
        values = []
        for i, v in enumerate(values_raw):
            cnode = _canonicalize_node(v, [*path, "values", i], depth + 1)
            if cnode["type"] in ("relation", "solution", "list"):
                raise _invalid("Solution values must be plain expressions", [*path, "values", i])
            values.append(cnode)
        if len(values) == 1:
            return {"type": "relation", "op": "=", "left": {"type": "sym", "name": variable}, "right": values[0]}
        return {"type": "solution", "variable": variable, "values": values}
    if t == "integral":
        integrand = _require_child(node.get("integrand"), [*path, "integrand"], depth)
        if integrand["type"] in ("list", "solution", "relation"):
            raise _invalid("Invalid integrand", [*path, "integrand"])
        lower = None if node.get("lower") is None else _require_child(node.get("lower"), [*path, "lower"], depth)
        upper = None if node.get("upper") is None else _require_child(node.get("upper"), [*path, "upper"], depth)
        variable = None if node.get("variable") is None else canonical_symbol_name(str(node.get("variable")))
        return {"type": "integral", "lower": lower, "upper": upper, "variable": variable, "integrand": integrand}
    if t in ("sum", "product"):
        body = _require_child(node.get("body"), [*path, "body"], depth)
        if body["type"] in ("list", "solution", "relation"):
            raise _invalid(f"Invalid {t} body", [*path, "body"])
        lower = None if node.get("lower") is None else _require_child(node.get("lower"), [*path, "lower"], depth)
        upper = None if node.get("upper") is None else _require_child(node.get("upper"), [*path, "upper"], depth)
        variable = None if node.get("variable") is None else canonical_symbol_name(str(node.get("variable")))
        if (variable is None and lower is not None and lower["type"] == "relation"
                and lower["op"] == "=" and lower["left"]["type"] == "sym"):
            variable = lower["left"]["name"]
            lower = lower["right"]
        if lower is None:
            variable = None
        return {"type": t, "lower": lower, "upper": upper, "variable": variable, "body": body}
    if t == "limit":
        variable_raw = node.get("variable")
        if not isinstance(variable_raw, str) or not variable_raw.strip():
            raise _invalid("Limit variable must be a non-empty string", path)
        target = _require_child(node.get("target"), [*path, "target"], depth)
        body = _require_child(node.get("body"), [*path, "body"], depth)
        direction = "both" if node.get("direction") is None else str(node.get("direction"))
        if direction not in LIMIT_DIRECTIONS:
            raise _invalid(f'Unknown limit direction "{direction}"', path)
        if body["type"] in ("list", "solution", "relation"):
            raise _invalid("Invalid limit body", [*path, "body"])
        return {"type": "limit", "variable": canonical_symbol_name(variable_raw), "target": target, "direction": direction, "body": body}
    if t == "derivative":
        variable_raw = node.get("variable")
        if not isinstance(variable_raw, str) or not variable_raw.strip():
            raise _invalid("Derivative variable must be a non-empty string", path)
        body = _require_child(node.get("body"), [*path, "body"], depth)
        order = {"type": "num", "value": "1"} if node.get("order") is None else _require_child(node.get("order"), [*path, "order"], depth)
        if body["type"] in ("list", "solution", "relation"):
            raise _invalid("Invalid derivative body", [*path, "body"])
        return {"type": "derivative", "variable": canonical_symbol_name(variable_raw), "order": order, "body": body}
    if t == "accent":
        kind = node.get("kind")
        if not isinstance(kind, str) or not kind.strip():
            raise _invalid("Accent kind must be a non-empty string", path)
        arg = _require_child(node.get("arg"), [*path, "arg"], depth)
        if arg["type"] in ("list", "solution", "relation"):
            raise _invalid("Invalid accent operand", path)
        return {"type": "accent", "kind": kind, "arg": arg}
    if t == "overunder":
        kind = node.get("kind")
        if not isinstance(kind, str) or not kind.strip():
            raise _invalid("Over/under kind must be a non-empty string", path)
        body = _require_child(node.get("body"), [*path, "body"], depth)
        annotation = None if node.get("annotation") is None else _require_child(node.get("annotation"), [*path, "annotation"], depth)
        if body["type"] in ("list", "solution", "relation"):
            raise _invalid("Invalid over/under body", path)
        if annotation is not None and annotation["type"] in ("list", "solution", "relation"):
            raise _invalid("Invalid over/under annotation", path)
        return {"type": "overunder", "kind": kind, "body": body, "annotation": annotation}
    if t == "chem":
        raw = node.get("raw")
        if not isinstance(raw, str) or not raw.strip():
            raise _invalid("Chemistry expression must be a non-empty string", path)
        raw = raw.strip()
        return {"type": "chem", "raw": raw, "kind": _derive_chem_kind(raw)}
    raise _invalid(f'Unknown node type "{t}"', path)


def _normalize_list(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    def is_plain(n: Dict[str, Any]) -> bool:
        return n["type"] not in ("relation", "solution", "list")

    if len(items) >= 2:
        all_same = all(it["type"] == "relation" and it["op"] == "=" and it["left"]["type"] == "sym" for it in items)
        all_same = all_same and all(it["left"]["name"] == items[0]["left"]["name"] for it in items)
        if all_same:
            return _canonicalize_node(
                {"type": "solution", "variable": items[0]["left"]["name"], "values": [it["right"] for it in items]}, [], 0)
        if (items[0]["type"] == "relation" and items[0]["op"] == "=" and items[0]["left"]["type"] == "sym"
                and all(is_plain(it) for it in items[1:])):
            return _canonicalize_node(
                {"type": "solution", "variable": items[0]["left"]["name"], "values": [items[0]["right"], *items[1:]]}, [], 0)
    return {"type": "list", "items": items}


def canonicalize(node: Any, path: Sequence[Any] = (), depth: int = 0) -> Dict[str, Any]:
    return _canonicalize_node(node, list(path), depth)


def validate_ir(node: Any) -> Dict[str, Any]:
    try:
        canonicalize(node)
        return {"ok": True, "errors": []}
    except CalcError as err:
        return {"ok": False, "errors": [{"code": err.code, "message": err.message, "path": list(getattr(err, "path", []))}]}


# ---------------------------------------------------------------------------
# Node constructors
# ---------------------------------------------------------------------------

def num(value: Any) -> Dict[str, Any]:
    return {"type": "num", "value": canonicalize_decimal(value)}


def sym(name: str) -> Dict[str, Any]:
    return {"type": "sym", "name": canonical_symbol_name(name)}


def neg(arg: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "neg", "arg": arg}


def op(operator: str, a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "op", "op": operator, "args": [a, b]}


def add(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    return op("+", a, b)


def sub(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    return op("-", a, b)


def mul(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    return op("*", a, b)


def div(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    return op("/", a, b)


def pow_(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    return op("^", a, b)


def mod(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    return op("mod", a, b)


def factorial(arg: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "factorial", "arg": arg}


def percent(arg: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "percent", "arg": arg}


def degree(arg: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "degree", "arg": arg}


def call(name: str, args: Optional[Sequence[Dict[str, Any]]] = None) -> Dict[str, Any]:
    return {"type": "call", "name": str(name), "args": list(args or [])}


def root(radicand: Dict[str, Any], index: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {"type": "root", "index": index, "radicand": radicand}


def subscript(base: Dict[str, Any], sub_node: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "sub", "base": base, "sub": sub_node}


def matrix(rows: Sequence[Sequence[Dict[str, Any]]], fence: str = "paren") -> Dict[str, Any]:
    return {"type": "matrix", "fence": fence, "rows": [list(r) for r in rows]}


def vector(items: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    return {"type": "vector", "items": list(items)}


def list_(items: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    return {"type": "list", "items": list(items)}


def relation(operator: str, left: Dict[str, Any], right: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "relation", "op": operator, "left": left, "right": right}


def solution(variable: str, values: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    return {"type": "solution", "variable": str(variable), "values": list(values)}


def integral(integrand: Dict[str, Any], variable: Optional[str] = None, lower: Optional[Dict[str, Any]] = None,
             upper: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {"type": "integral", "lower": lower, "upper": upper, "variable": variable, "integrand": integrand}


def sum_(body: Dict[str, Any], variable: Optional[str] = None, lower: Optional[Dict[str, Any]] = None,
         upper: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {"type": "sum", "lower": lower, "upper": upper, "variable": variable, "body": body}


def product(body: Dict[str, Any], variable: Optional[str] = None, lower: Optional[Dict[str, Any]] = None,
            upper: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {"type": "product", "lower": lower, "upper": upper, "variable": variable, "body": body}


def limit(body: Dict[str, Any], variable: str, target: Dict[str, Any], direction: str = "both") -> Dict[str, Any]:
    return {"type": "limit", "variable": str(variable), "target": target, "direction": direction, "body": body}


def derivative(body: Dict[str, Any], variable: str, order: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {"type": "derivative", "variable": str(variable), "order": order if order is not None else num(1), "body": body}


def accent(kind: str, arg: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "accent", "kind": str(kind), "arg": arg}


def overunder(kind: str, body: Dict[str, Any], annotation: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {"type": "overunder", "kind": str(kind), "body": body, "annotation": annotation}


def chem(raw: str, kind: str = "equation") -> Dict[str, Any]:
    return {"type": "chem", "raw": str(raw), "kind": kind}


# ---------------------------------------------------------------------------
# Serialisation, equality and traversal
# ---------------------------------------------------------------------------

def _sort_deep(value: Any) -> Any:
    if isinstance(value, list):
        return [_sort_deep(v) for v in value]
    if isinstance(value, dict):
        return {k: _sort_deep(value[k]) for k in sorted(value)}
    return value


def serialize_ir(node: Any) -> str:
    return json.dumps(_sort_deep(canonicalize(node)), ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def deserialize_ir(data: Any) -> Dict[str, Any]:
    parsed = json.loads(data) if isinstance(data, str) else data
    return canonicalize(parsed)


def ir_key(node: Any) -> str:
    return serialize_ir(node)


def ir_equals(a: Any, b: Any) -> bool:
    return serialize_ir(a) == serialize_ir(b)


def is_number_node(node: Any) -> bool:
    return isinstance(node, dict) and node.get("type") == "num"


def number_value(node: Any) -> Optional[str]:
    return node.get("value") if is_number_node(node) else None


def ir_children(node: Dict[str, Any]) -> List[Dict[str, Any]]:
    if not isinstance(node, dict):
        return []
    t = node.get("type")
    if t in ("neg", "factorial", "percent", "degree", "accent"):
        return [node["arg"]]
    if t in ("op", "call"):
        return list(node["args"])
    if t == "root":
        return [node["radicand"], node["index"]] if node.get("index") is not None else [node["radicand"]]
    if t == "sub":
        return [node["base"], node["sub"]]
    if t == "matrix":
        return [cell for row in node["rows"] for cell in row]
    if t in ("vector", "list"):
        return list(node["items"])
    if t == "relation":
        return [node["left"], node["right"]]
    if t == "solution":
        return list(node["values"])
    if t == "integral":
        return [x for x in (node.get("lower"), node.get("upper"), node.get("integrand")) if x]
    if t in ("sum", "product"):
        return [x for x in (node.get("lower"), node.get("upper"), node.get("body")) if x]
    if t == "limit":
        return [node["target"], node["body"]]
    if t == "derivative":
        return [node["order"], node["body"]]
    if t == "overunder":
        return [node["body"], node["annotation"]] if node.get("annotation") is not None else [node["body"]]
    return []


def walk_ir(node: Dict[str, Any], fn, parent: Optional[Dict[str, Any]] = None, path: Optional[List[Any]] = None) -> None:
    if not node:
        return
    current_path = path or []
    result = fn(node, parent, current_path)
    if result is False:
        return
    for index, child in enumerate(ir_children(node)):
        walk_ir(child, fn, node, [*current_path, index])


def precedence_of(node: Dict[str, Any]) -> int:
    t = node["type"]
    if t == "num":
        return 4 if node["value"].startswith("-") else 7
    if t in ("sym", "call", "root", "matrix", "vector", "chem", "integral", "sum", "product",
             "limit", "derivative", "accent", "overunder"):
        return 7
    if t in ("sub", "factorial", "percent", "degree"):
        return 6
    if t == "op":
        return 5 if node["op"] == "^" else (2 if node["op"] in ("+", "-") else 3)
    if t == "neg":
        return 4
    if t == "relation":
        return 1
    return 0


# ---------------------------------------------------------------------------
# Canonical text
# ---------------------------------------------------------------------------

_REL_DISPLAY = {"=": "=", "<": "<", ">": ">", "<=": "<=", ">=": ">=", "!=": "!=", "≈": "≈", "->": "->"}


def _matrix_latex_env(fence: str) -> str:
    return {
        "paren": "pmatrix", "bracket": "bmatrix", "brace": "Bmatrix",
        "braceLeft": "cases", "bar": "vmatrix", "norm": "Vmatrix",
    }.get(fence, "pmatrix")


def to_canonical_text(node: Any) -> str:
    return _print_node(canonicalize(node))


def _wrap_text(node: Dict[str, Any], min_prec: int) -> str:
    text = _print_node(node)
    if node["type"] == "integral" and not node.get("variable") and min_prec > 0:
        return f"({text})"
    return f"({text})" if precedence_of(node) < min_prec else text


def _print_calculus_bounds(lower: Optional[Dict[str, Any]], upper: Optional[Dict[str, Any]]) -> str:
    out = ""
    if lower is not None:
        out += "_{" + _print_node(lower) + "}"
    if upper is not None:
        out += "^{" + _print_node(upper) + "}"
    return out


def _print_node(node: Dict[str, Any]) -> str:
    t = node["type"]
    if t == "num":
        return node["value"]
    if t == "sym":
        return node["name"]
    if t == "neg":
        return "-" + _wrap_text(node["arg"], 5)
    if t == "op":
        a, b = node["args"]
        if node["op"] == "^":
            return _wrap_text(a, 6) + "^" + _wrap_text(b, 5)
        if node["op"] == "mod":
            return _wrap_text(a, 3) + " mod " + _wrap_text(b, 4)
        prec = precedence_of(node)
        return f"{_wrap_text(a, prec)} {node['op']} {_wrap_text(b, prec + 1)}"
    if t == "factorial":
        return _wrap_text(node["arg"], 6) + "!"
    if t == "percent":
        return _wrap_text(node["arg"], 6) + "%"
    if t == "degree":
        return _wrap_text(node["arg"], 6) + "°"
    if t == "call":
        return f"{node['name']}(" + ", ".join(_print_node(a) for a in node["args"]) + ")"
    if t == "root":
        if node.get("index") is not None:
            return f"root({_print_node(node['radicand'])}, {_print_node(node['index'])})"
        return f"sqrt({_print_node(node['radicand'])})"
    if t == "sub":
        return f"sub({_print_node(node['base'])}, {_print_node(node['sub'])})"
    if t == "matrix":
        return _print_matrix(node)
    if t == "vector":
        return "[" + ", ".join(_print_node(a) for a in node["items"]) + "]"
    if t == "list":
        return ", ".join(_print_node(a) for a in node["items"])
    if t == "relation":
        return f"{_wrap_text(node['left'], 2)} {_REL_DISPLAY.get(node['op'], node['op'])} {_wrap_text(node['right'], 2)}"
    if t == "solution":
        return f"{node['variable']} = " + ", ".join(_print_node(v) for v in node["values"])
    if t == "integral":
        bounds = _print_calculus_bounds(node.get("lower"), node.get("upper"))
        diff = f" \\, d{node['variable']}" if node.get("variable") else ""
        return f"\\int{bounds} {{{_print_node(node['integrand'])}}}{diff}"
    if t in ("sum", "product"):
        command = "\\sum" if t == "sum" else "\\prod"
        if node.get("variable") and node.get("lower") is not None:
            sub = f"_{{{node['variable']}={_print_node(node['lower'])}}}"
        elif node.get("lower") is not None:
            sub = f"_{{{_print_node(node['lower'])}}}"
        else:
            sub = ""
        sup = f"^{{{_print_node(node['upper'])}}}" if node.get("upper") is not None else ""
        return f"{command}{sub}{sup} {{{_print_node(node['body'])}}}"
    if t == "limit":
        suffix = "^{+}" if node["direction"] == "right" else ("^{-}" if node["direction"] == "left" else "")
        return f"\\lim_{{{node['variable']} \\to {_print_node(node['target'])}{suffix}}} {{{_print_node(node['body'])}}}"
    if t == "derivative":
        order = node["order"]
        if order["type"] == "num" and order["value"] == "1":
            return f"\\frac{{d}}{{d{node['variable']}}} {{{_print_node(node['body'])}}}"
        order_text = _print_node(order)
        return f"\\frac{{d^{{{order_text}}}}}{{d{node['variable']}^{{{order_text}}}}} {{{_print_node(node['body'])}}}"
    if t == "accent":
        return f"\\{node['kind']}{{{_print_node(node['arg'])}}}"
    if t == "overunder":
        return _print_overunder(node)
    if t == "chem":
        return f"\\ce{{{node['raw']}}}"
    raise _invalid(f'Cannot print node type "{t}"')


def _print_matrix(node: Dict[str, Any]) -> str:
    if node["fence"] == "bracket":
        return "[" + ", ".join("[" + ", ".join(_print_node(c) for c in row) + "]" for row in node["rows"]) + "]"
    env = _matrix_latex_env(node["fence"])
    rows = " \\\\ ".join(" & ".join(_print_node(c) for c in row) for row in node["rows"])
    return f"\\begin{{{env}}}{rows}\\end{{{env}}}"


def _print_overunder(node: Dict[str, Any]) -> str:
    body = _print_node(node["body"])
    annotation = _print_node(node["annotation"]) if node.get("annotation") is not None else None
    kind = node["kind"]
    if kind == "overline":
        return f"\\overline{{{body}}}"
    if kind == "underline":
        return f"\\underline{{{body}}}"
    if kind == "overbrace":
        return f"\\overbrace{{{body}}}" + (f"^{{{annotation}}}" if annotation is not None else "")
    if kind == "underbrace":
        return f"\\underbrace{{{body}}}" + (f"_{{{annotation}}}" if annotation is not None else "")
    if kind == "overset":
        return f"\\overset{{{annotation or ''}}}{{{body}}}"
    if kind == "underset":
        return f"\\underset{{{annotation or ''}}}{{{body}}}"
    if kind == "stackrel":
        return f"\\stackrel{{{annotation or ''}}}{{{body}}}"
    return f"\\overline{{{body}}}"


# ---------------------------------------------------------------------------
# Input lexer
# ---------------------------------------------------------------------------

SUP_MAP = {
    "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
    "⁺": "+", "⁻": "-", "⁼": "=", "⁽": "(", "⁾": ")", "ⁿ": "n", "ⁱ": "i",
    "ᵃ": "a", "ᵇ": "b", "ᶜ": "c", "ᵈ": "d", "ᵏ": "k", "ˣ": "x", "ʸ": "y", "ᶻ": "z",
}
SUB_MAP = {
    "₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4", "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9",
    "₊": "+", "₋": "-", "₌": "=", "₍": "(", "₎": ")", "ₐ": "a", "ₑ": "e", "ₒ": "o", "ₓ": "x",
    "ₕ": "h", "ₖ": "k", "ₗ": "l", "ₘ": "m", "ₙ": "n", "ₚ": "p", "ₛ": "s", "ₜ": "t", "ᵢ": "i", "ⱼ": "j",
}
VULGAR_FRACTIONS = {
    "½": (1, 2), "⅓": (1, 3), "⅔": (2, 3), "¼": (1, 4), "¾": (3, 4), "⅕": (1, 5), "⅖": (2, 5),
    "⅗": (3, 5), "⅘": (4, 5), "⅙": (1, 6), "⅚": (5, 6), "⅐": (1, 7), "⅛": (1, 8), "⅜": (3, 8),
    "⅝": (5, 8), "⅞": (7, 8), "⅑": (1, 9), "⅒": (1, 10),
}
GREEK_COMMANDS = {
    "alpha": "alpha", "beta": "beta", "gamma": "gamma", "delta": "delta", "epsilon": "epsilon",
    "varepsilon": "epsilon", "zeta": "zeta", "eta": "eta", "theta": "theta", "vartheta": "theta",
    "iota": "iota", "kappa": "kappa", "lambda": "lambda", "mu": "mu", "nu": "nu", "xi": "xi",
    "omicron": "omicron", "pi": "pi", "varpi": "pi", "rho": "rho", "varrho": "rho", "sigma": "sigma",
    "varsigma": "sigma", "tau": "tau", "upsilon": "upsilon", "phi": "phi", "varphi": "phi", "chi": "chi",
    "psi": "psi", "omega": "omega",
    "Gamma": "Gamma", "Delta": "Delta", "Theta": "Theta", "Lambda": "Lambda", "Xi": "Xi", "Pi": "Pi",
    "Sigma": "Sigma", "Upsilon": "Upsilon", "Phi": "Phi", "Psi": "Psi", "Omega": "Omega",
}
FUNCTION_COMMANDS = {
    "sin", "cos", "tan", "csc", "sec", "cot", "sinh", "cosh", "tanh", "csch", "sech", "coth",
    "arcsin", "arccos", "arctan", "arccsc", "arcsec", "arccot",
    "arcsinh", "arccosh", "arctanh", "arccsch", "arcsech", "arccoth",
    "ln", "log", "lg", "exp", "det", "gcd", "lcm", "max", "min", "abs", "floor", "ceil",
    "round", "sign", "sgn", "arg", "conj", "Re", "Im", "mod",
}
ACCENT_COMMANDS = {
    "hat", "widehat", "tilde", "widetilde", "bar", "vec", "dot", "ddot", "dddot",
    "check", "breve", "ring", "mathring", "overrightarrow", "overleftarrow", "overleftrightarrow",
    "underrightarrow", "underleftarrow",
}
SPACING_COMMANDS = {
    "quad", "qquad", "enspace", "thinspace", "medspace", "thickspace", "negthinspace",
    "displaystyle", "textstyle", "scriptstyle", "scriptscriptstyle", "limits", "nolimits",
}
TEXT_COMMANDS = {
    "text", "textrm", "textbf", "textit", "mbox", "operatorname", "mathrm", "mathit",
    "mathbf", "mathsf", "mathtt", "mathcal", "mathbb", "mathfrak", "boldsymbol", "bm",
}
SIZING_COMMANDS = {
    "big", "Big", "bigg", "Bigg", "bigl", "bigr", "Bigl", "Bigr", "biggl", "biggr",
    "Biggl", "Biggr", "bigm", "Bigm", "biggm", "Biggm",
}
MATRIX_ENV_FENCES = {
    "pmatrix": "paren", "matrix": "paren", "array": "paren", "smallmatrix": "paren", "psmallmatrix": "paren",
    "bmatrix": "bracket", "Bmatrix": "brace", "vmatrix": "bar", "Vmatrix": "norm",
    "cases": "braceLeft", "dcases": "braceLeft", "rcases": "braceLeft",
    "aligned": "paren", "alignedat": "paren", "gathered": "paren", "split": "paren",
}


def _normalise_name_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    try:
        return [str(v) for v in value]
    except TypeError:
        return []


def normalise_options(opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    out = {"format": "auto", "maxLength": MAX_LENGTH, "maxDepth": MAX_DEPTH, "functions": [], "variables": []}
    if opts:
        out.update(opts)
    out["functions"] = _normalise_name_list(opts.get("functions") if opts else None)
    out["variables"] = _normalise_name_list(opts.get("variables") if opts else None)
    return out


def _is_ascii_digit(ch: str) -> bool:
    return "0" <= ch <= "9"


def _ascii_digits_run(s: str, i: int, end: int) -> Tuple[str, int]:
    j = i
    while j < end and _is_ascii_digit(s[j]):
        j += 1
    return s[i:j], j


def _letters_run(s: str, i: int, end: int) -> str:
    j = i
    while j < end and s[j].isalpha():
        j += 1
    return s[i:j]


def _match_derivative_tokens(num_tokens: List[Dict[str, Any]], den_tokens: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not num_tokens or not den_tokens:
        return None
    nt = num_tokens
    if nt[0].get("type") != "ident":
        return None
    raw_num = str(nt[0].get("raw", nt[0].get("value")))
    if raw_num in ("partial", "∂"):
        body_tokens = nt[1:]
        dt = den_tokens
        if not dt or dt[0].get("type") != "ident":
            return None
        raw_den = str(dt[0].get("raw", dt[0].get("value")))
        if raw_den in ("partial", "∂"):
            if len(dt) != 2 or dt[1].get("type") != "ident":
                return None
            v = str(dt[1].get("raw", dt[1].get("value")))
            if len(v) != 1:
                return None
            return {"variable": canonical_symbol_name(v), "orderTokens": None, "bodyTokens": body_tokens or None}
        if len(raw_den) == 2 and raw_den[0] == "∂" and raw_den[1].isalpha() and len(dt) == 1:
            return {"variable": canonical_symbol_name(raw_den[1]), "orderTokens": None, "bodyTokens": body_tokens or None}
        return None
    if raw_num != "d":
        return None
    order_tokens: Optional[List[Dict[str, Any]]] = None
    if len(nt) == 1:
        order_tokens = None
    elif nt[1].get("type") == "op" and nt[1].get("value") == "^":
        order_tokens = nt[2:]
        if not order_tokens:
            return None
    else:
        return None
    dt = den_tokens
    if dt[0].get("type") != "ident":
        return None
    raw0 = str(dt[0].get("raw", dt[0].get("value")))
    variable = None
    idx = 0
    if len(raw0) == 2 and raw0[0] == "d" and raw0[1].isalpha():
        variable = raw0[1]
        idx = 1
    elif (raw0 == "d" and len(dt) > 1 and dt[1].get("type") == "ident"
          and len(str(dt[1].get("raw", dt[1].get("value")))) == 1):
        variable = str(dt[1].get("raw", dt[1].get("value")))
        idx = 2
    else:
        return None
    den_order: Optional[List[Dict[str, Any]]] = None
    if idx < len(dt) and dt[idx].get("type") == "op" and dt[idx].get("value") == "^":
        den_order = dt[idx + 1:]
        if not den_order:
            return None
        idx = len(dt)
    if idx != len(dt):
        return None
    return {"variable": canonical_symbol_name(variable), "orderTokens": order_tokens or den_order or None, "bodyTokens": None}


def _extract_limit_direction(tokens: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], str]:
    out = list(tokens)
    direction = "both"
    n = len(out)
    operand_types = ("num", "ident", "ir", "group", "rparen", "rbracket", "rangle")
    if n >= 2:
        last = out[-1]
        prev = out[-2]
        if (last.get("type") == "group" and len(last.get("tokens", [])) == 1
                and last["tokens"][0].get("type") == "op" and last["tokens"][0].get("value") in ("+", "-")
                and prev.get("type") == "op" and prev.get("value") == "^"):
            direction = "right" if last["tokens"][0]["value"] == "+" else "left"
            del out[-2:]
            return out, direction
        if (last.get("type") == "op" and last.get("value") in ("+", "-")
                and prev.get("type") == "op" and prev.get("value") == "^" and n >= 3):
            before = out[-3]
            if before.get("type") in operand_types:
                direction = "right" if last["value"] == "+" else "left"
                del out[-2:]
                return out, direction
        if last.get("type") == "op" and last.get("value") in ("+", "-") and prev.get("type") in operand_types:
            direction = "right" if last["value"] == "+" else "left"
            out.pop()
    return out, direction


def split_top_level(src: str, start: int, end: int, delimiter: str) -> List[Tuple[int, int]]:
    ranges: List[Tuple[int, int]] = []
    depth = 0
    env_depth = 0
    seg_start = start
    i = start
    is_row_sep = delimiter == "\\\\"
    while i < end:
        ch = src[i]
        if ch == "\\":
            if is_row_sep and i + 1 < end and src[i + 1] == "\\" and depth == 0 and env_depth == 0:
                ranges.append((seg_start, i))
                i += 2
                if i < end and src[i] == "[":
                    j = i + 1
                    while j < end and src[j] != "]":
                        j += 1
                    i = j + 1
                seg_start = i
                continue
            if src.startswith("begin{", i + 1):
                close = src.find("}", i + 7, end)
                if close >= 0:
                    env_depth += 1
                    i = close + 1
                    continue
            if src.startswith("end{", i + 1):
                close = src.find("}", i + 5, end)
                if close >= 0:
                    env_depth = max(0, env_depth - 1)
                    i = close + 1
                    continue
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif ch == delimiter and depth == 0 and env_depth == 0:
            ranges.append((seg_start, i))
            i += 1
            seg_start = i
            continue
        i += 1
    ranges.append((seg_start, end))
    return ranges


class Lexer:
    def __init__(self, source: str, start: int, end: int, opts: Dict[str, Any], depth: int = 0) -> None:
        self.src = source
        self.i = start
        self.start = start
        self.end = end
        self.opts = opts
        self.depth = depth
        self.tokens: List[Dict[str, Any]] = []

    def error(self, code: str, detail: str, pos: Optional[int] = None, **extra: Any):
        raise input_error(code, detail, self.src, self.i if pos is None else pos, **extra)

    def push(self, token: Dict[str, Any]) -> Dict[str, Any]:
        self.tokens.append(token)
        return token

    def run(self) -> List[Dict[str, Any]]:
        src = self.src
        while self.i < self.end:
            ch = src[self.i]
            pos = self.i
            if ch.isspace():
                self.i += 1
                continue
            if ch == "\\":
                self.read_command()
                continue
            if ch == "{":
                self.push(self.read_group_token())
                continue
            if ch == "}":
                self.error("unexpected_token", 'Unexpected "}"', pos)
            if _is_ascii_digit(ch) or (ch == "." and self.i + 1 < self.end and _is_ascii_digit(src[self.i + 1])):
                self.read_number()
                continue
            if ch.isalpha():
                raw = _letters_run(src, self.i, self.end)
                after = self.i + len(raw)
                digits, after_digits = _ascii_digits_run(src, after, self.end)
                if digits and (raw + digits).lower() in FUNCTION_LOOKUP:
                    raw = raw + digits
                self.i += len(raw)
                self.push({"type": "ident", "value": raw, "raw": raw, "pos": pos, "end": self.i})
                continue
            if ch in SUP_MAP or ch in SUB_MAP:
                self.read_script_run(ch)
                continue
            if ch in VULGAR_FRACTIONS:
                a, b = VULGAR_FRACTIONS[ch]
                self.i += 1
                self.push({"type": "ir", "pos": pos, "end": self.i,
                           "node": {"type": "op", "op": "/", "args": [{"type": "num", "value": str(a)}, {"type": "num", "value": str(b)}]}})
                continue
            token = self.read_symbol(ch, pos)
            if token is not None:
                self.push(token)
                continue
            self.error("unsupported_character", f'Unexpected character "{ch}"', pos)
        return self.tokens

    def read_group_token(self) -> Dict[str, Any]:
        open_pos = self.i
        close = self.find_balanced_brace(open_pos, self.end)
        tokens = Lexer(self.src, open_pos + 1, close, self.opts, self.depth + 1).run()
        self.i = close + 1
        return {"type": "group", "tokens": tokens, "pos": open_pos, "end": self.i}

    def find_balanced_brace(self, open_pos: int, limit: int) -> int:
        src = self.src
        depth = 1
        j = open_pos + 1
        while j < limit:
            c = src[j]
            if c == "\\":
                j += 2
                continue
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return j
            j += 1
        self.error("unclosed_bracket", 'Unclosed "{"', open_pos)
        return limit

    def read_number(self) -> None:
        pos = self.i
        slice_ = self.src[self.i:self.end]
        raw = None
        value = None
        import re as _re
        m = _re.match(r"^0[xX][0-9a-fA-F]+", slice_)
        if m:
            raw = m.group(0)
            value = str(int(raw, 16))
        else:
            m = _re.match(r"^0[bB][01]+", slice_)
            if m:
                raw = m.group(0)
                value = str(int(raw, 2))
            else:
                m = _re.match(r"^0[oO][0-7]+", slice_)
                if m:
                    raw = m.group(0)
                    value = str(int(raw, 8))
                elif _re.match(r"^0[xXbBoO]", slice_):
                    self.error("invalid_number", f'Invalid base literal "{slice_[:4]}"', pos)
                else:
                    m = _re.match(r"^(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", slice_)
                    if not m:
                        self.error("invalid_number", "Invalid number", pos)
                    raw = m.group(0)
                    try:
                        value = canonicalize_decimal(raw)
                    except CalcError as err:
                        self.error(err.code or "invalid_number", err.message, pos)
        self.i += len(raw)
        self.push({"type": "num", "value": value, "raw": raw, "pos": pos, "end": self.i})

    def read_script_run(self, first: str) -> None:
        pos = self.i
        is_sup = first in SUP_MAP
        mapping = SUP_MAP if is_sup else SUB_MAP
        translated = ""
        while self.i < self.end and self.src[self.i] in mapping:
            translated += mapping[self.src[self.i]]
            self.i += 1
        synthetic = Lexer(translated, 0, len(translated), self.opts, self.depth + 1).run()
        for t in synthetic:
            t["pos"] = pos
            t["end"] = self.i
        self.push({"type": "op", "value": "^" if is_sup else "_", "pos": pos, "end": pos + 1})
        self.push({"type": "group", "tokens": synthetic, "pos": pos, "end": self.i})

    def read_symbol(self, ch: str, pos: int) -> Optional[Dict[str, Any]]:
        src = self.src
        two = src[self.i:self.i + 2]

        def simple(ttype: str, **extra: Any) -> Dict[str, Any]:
            self.i += 1
            return {"type": ttype, "pos": pos, "end": self.i, **extra}

        if ch == "+":
            return simple("op", value="+")
        if ch in ("-", "−", "–", "—"):
            if ch == "-" and two == "->":
                self.i += 2
                return {"type": "rel", "value": "->", "pos": pos, "end": self.i}
            return simple("op", value="-")
        if ch in ("*", "×", "·", "⋅", "∗", "∙"):
            return simple("op", value="*")
        if ch in ("/", "÷", "∕"):
            return simple("op", value="/")
        if ch == "^":
            return simple("op", value="^")
        if ch == "_":
            return simple("op", value="_")
        if ch == "!":
            if two == "!=":
                self.i += 2
                return {"type": "rel", "value": "!=", "pos": pos, "end": self.i}
            return simple("postfix", value="!")
        if ch == "%":
            return simple("postfix", value="%")
        if ch == "°":
            return simple("postfix", value="°")
        if ch == "(":
            return simple("lparen")
        if ch == ")":
            return simple("rparen")
        if ch == "[":
            return simple("lbracket")
        if ch == "]":
            return simple("rbracket")
        if ch == "⟨":
            return simple("langle")
        if ch == "⟩":
            return simple("rangle")
        if ch == "⌊":
            return simple("lfloor")
        if ch == "⌋":
            return simple("rfloor")
        if ch == "⌈":
            return simple("lceil")
        if ch == "⌉":
            return simple("rceil")
        if ch in ("|", "‖"):
            return simple("bar")
        if ch == ",":
            return simple("comma")
        if ch == ";":
            return simple("semicolon")
        if ch == "√":
            return simple("rootop", index=None)
        if ch == "∛":
            return simple("rootop", index=3)
        if ch == "∜":
            return simple("rootop", index=4)
        if ch == "∑":
            return simple("bigop", op="∑")
        if ch == "∏":
            return simple("bigop", op="∏")
        if ch == "∫":
            return simple("bigop", op="∫")
        if ch == "∂":
            self.i += 1
            return {"type": "ident", "value": "partial", "raw": "partial", "pos": pos, "end": self.i}
        if ch == "∞":
            self.i += 1
            return {"type": "ident", "value": "inf", "raw": "inf", "pos": pos, "end": self.i}
        if ch in ("…", "⋯", "⋮", "⋱"):
            self.error("unsupported_token", f'Ellipsis "{ch}" is not supported in calculator expressions', pos)
        if ch == "~":
            if two == "~=":
                self.i += 2
                return {"type": "rel", "value": "≈", "pos": pos, "end": self.i}
            self.i += 1
            return None
        if ch == "=":
            if two == "==":
                self.i += 2
                return {"type": "rel", "value": "=", "pos": pos, "end": self.i}
            return simple("rel", value="=")
        if ch == "<":
            if two == "<=":
                self.i += 2
                return {"type": "rel", "value": "<=", "pos": pos, "end": self.i}
            return simple("rel", value="<")
        if ch == ">":
            if two == ">=":
                self.i += 2
                return {"type": "rel", "value": ">=", "pos": pos, "end": self.i}
            return simple("rel", value=">")
        if ch == "≠":
            return simple("rel", value="!=")
        if ch == "≤":
            return simple("rel", value="<=")
        if ch == "≥":
            return simple("rel", value=">=")
        if ch == "≈":
            return simple("rel", value="≈")
        if ch == "→":
            return simple("rel", value="->")
        if ch in ("±", "∓"):
            self.error("unsupported_character", f'The "{ch}" operator is not supported', pos)
        if ch in ("'", "′", "″"):
            self.error("unsupported_token", "Prime notation is not supported; use diff(f, x) instead", pos)
        if ch == ":":
            self.error("unsupported_character", 'The ":" operator is not supported; use "/" for division', pos)
        return None

    def skip_spaces(self) -> None:
        while self.i < self.end and self.src[self.i].isspace():
            self.i += 1

    def read_brace_range(self) -> Tuple[int, int]:
        self.skip_spaces()
        if self.i >= self.end or self.src[self.i] != "{":
            self.error("missing_argument", 'Expected a braced argument "{...}"', self.i)
        close = self.find_balanced_brace(self.i, self.end)
        rng = (self.i + 1, close)
        self.i = close + 1
        return rng

    def read_arg_range(self) -> Tuple[int, int]:
        self.skip_spaces()
        if self.i >= self.end:
            self.error("missing_argument", "Missing argument", self.i)
        ch = self.src[self.i]
        if ch == "{":
            return self.read_brace_range()
        if ch == "\\":
            start = self.i
            self.i += 1
            if self.i >= self.end:
                self.error("missing_argument", "Missing argument", start)
            if self.src[self.i].isalpha() and self.src[self.i].isascii():
                while self.i < self.end and self.src[self.i].isalpha() and self.src[self.i].isascii():
                    self.i += 1
            else:
                self.i += 1
            return (start, self.i)
        start = self.i
        self.i += 1
        return (start, self.i)

    def read_optional_bracket_range(self) -> Optional[Tuple[int, int]]:
        save = self.i
        self.skip_spaces()
        if self.i >= self.end or self.src[self.i] != "[":
            self.i = save
            return None
        open_pos = self.i
        depth = 1
        j = open_pos + 1
        while j < self.end:
            c = self.src[j]
            if c == "\\":
                j += 2
                continue
            if c == "[":
                depth += 1
            elif c == "]":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        if j >= self.end:
            self.error("unclosed_bracket", 'Unclosed "["', open_pos)
        rng = (open_pos + 1, j)
        self.i = j + 1
        return rng

    def lex_range(self, rng: Tuple[int, int]) -> List[Dict[str, Any]]:
        return Lexer(self.src, rng[0], rng[1], self.opts, self.depth + 1).run()

    def child_opts(self) -> Dict[str, Any]:
        out = dict(self.opts)
        out["source"] = self.src
        return out

    def parse_range(self, rng: Tuple[int, int]) -> Dict[str, Any]:
        tokens = self.lex_range(rng)
        if not tokens:
            self.error("empty_argument", "Empty argument", rng[0])
        return parse_tokens(tokens, self.child_opts(), self.depth + 1)

    def read_delimiter_token(self) -> Optional[Dict[str, Any]]:
        self.skip_spaces()
        if self.i >= self.end:
            self.error("missing_argument", "Missing delimiter", self.i)
        pos = self.i
        ch = self.src[self.i]

        def simple(ttype: str) -> Dict[str, Any]:
            self.i += 1
            return {"type": ttype, "pos": pos, "end": self.i}

        if ch == "(":
            return simple("lparen")
        if ch == ")":
            return simple("rparen")
        if ch == "[":
            return simple("lbracket")
        if ch == "]":
            return simple("rbracket")
        if ch == "|":
            return simple("bar")
        if ch == ".":
            self.i += 1
            return None
        if ch == "<":
            return simple("langle")
        if ch == ">":
            return simple("rangle")
        if ch == "\\":
            self.i += 1
            if self.i >= self.end:
                self.error("missing_argument", "Missing delimiter", pos)
            if self.src[self.i].isalpha() and self.src[self.i].isascii():
                j = self.i
                while j < self.end and self.src[j].isalpha() and self.src[j].isascii():
                    j += 1
                name = self.src[self.i:j]
                self.i = j
                mapping = {
                    "{": "lbrace", "}": "rbrace", "|": "bar",
                    "lvert": "bar", "rvert": "bar", "vert": "bar", "lVert": "bar", "rVert": "bar", "Vert": "bar",
                    "lbrace": "lbrace", "rbrace": "rbrace",
                    "langle": "langle", "rangle": "rangle",
                    "lfloor": "lfloor", "rfloor": "rfloor", "lceil": "lceil", "rceil": "rceil",
                }
                if name in mapping:
                    return {"type": mapping[name], "pos": pos, "end": self.i}
                self.error("unknown_command", f'Unsupported delimiter "\\{name}"', pos)
            c = self.src[self.i]
            self.i += 1
            if c == "{":
                return {"type": "lbrace", "pos": pos, "end": self.i}
            if c == "}":
                return {"type": "rbrace", "pos": pos, "end": self.i}
            if c == "|":
                return {"type": "bar", "pos": pos, "end": self.i}
            self.error("unknown_command", f'Unsupported delimiter "\\{c}"', pos)
        self.error("unexpected_token", f'Unsupported delimiter "{ch}"', pos)
        return None

    def read_command(self) -> None:
        src = self.src
        pos = self.i
        if self.opts.get("format") == "plain":
            self.error("unexpected_command", 'LaTeX commands are not allowed when the input format is "plain"', pos)
        self.i += 1
        if self.i >= self.end:
            self.error("unexpected_end", "Trailing backslash", pos)
        ch = src[self.i]
        if not (ch.isascii() and ch.isalpha()):
            self.i += 1
            if ch == "{":
                self.push({"type": "lbrace", "pos": pos, "end": self.i})
                return
            if ch == "}":
                self.push({"type": "rbrace", "pos": pos, "end": self.i})
                return
            if ch == "%":
                self.push({"type": "postfix", "value": "%", "pos": pos, "end": self.i})
                return
            if ch == "|":
                self.push({"type": "bar", "pos": pos, "end": self.i})
                return
            if ch in (",", ";", ":", "!", " ", ">"):
                return
            if ch == "_":
                self.push({"type": "op", "value": "_", "pos": pos, "end": self.i})
                return
            if ch == "^":
                self.push({"type": "op", "value": "^", "pos": pos, "end": self.i})
                return
            if ch == "$":
                return
            if ch == "\\":
                self.error("unexpected_row_separator", 'Row separator "\\\\" is only valid inside a matrix', pos)
            if ch == "&":
                self.error("unexpected_token", 'Unexpected "&" outside a matrix', pos)
            self.error("unknown_command", f'Unknown LaTeX command "\\{ch}"', pos)
            return
        j = self.i
        while j < self.end and src[j].isascii() and src[j].isalpha():
            j += 1
        name = src[self.i:j]
        self.i = j
        self.dispatch_command(name, pos)

    def dispatch_command(self, name: str, pos: int) -> None:
        src = self.src
        if name in SPACING_COMMANDS:
            return
        if name in ("frac", "dfrac", "tfrac", "cfrac"):
            a_range = self.read_arg_range()
            b_range = self.read_arg_range()
            a_tokens = self.lex_range(a_range)
            b_tokens = self.lex_range(b_range)
            deriv = _match_derivative_tokens(a_tokens, b_tokens)
            if deriv:
                self.push({"type": "derivop", "variable": deriv["variable"], "orderTokens": deriv["orderTokens"],
                           "bodyTokens": deriv.get("bodyTokens"), "pos": pos, "end": self.i})
                return
            if not a_tokens or not b_tokens:
                self.error("empty_argument", "Empty numerator or denominator", pos)
            num_node = parse_tokens(a_tokens, self.child_opts(), self.depth + 1)
            den_node = parse_tokens(b_tokens, self.child_opts(), self.depth + 1)
            self.push({"type": "ir", "node": {"type": "op", "op": "/", "args": [num_node, den_node]}, "pos": pos, "end": self.i})
            return
        if name == "sqrt":
            idx_range = self.read_optional_bracket_range()
            arg_range = self.read_arg_range()
            index = self.parse_range(idx_range) if idx_range else None
            radicand = self.parse_range(arg_range)
            self.push({"type": "ir", "node": {"type": "root", "index": index, "radicand": radicand}, "pos": pos, "end": self.i})
            return
        if name in ("binom", "dbinom", "tbinom"):
            a = self.parse_range(self.read_arg_range())
            b = self.parse_range(self.read_arg_range())
            self.push({"type": "ir", "node": {"type": "call", "name": "nCr", "args": [a, b]}, "pos": pos, "end": self.i})
            return
        if name in ("left", "right", "middle"):
            t = self.read_delimiter_token()
            if t is not None:
                self.push(t)
            return
        if name in SIZING_COMMANDS:
            t = self.read_delimiter_token()
            if t is not None:
                self.push(t)
            return
        if name == "begin":
            self.read_environment(pos)
            return
        if name == "end":
            self.error("unexpected_token", 'Unexpected "\\end"', pos)
        if name == "ce":
            rng = self.read_brace_range()
            raw = src[rng[0]:rng[1]].strip()
            if not raw:
                self.error("empty_argument", "Empty \\ce{} expression", pos)
            self.push({"type": "ir", "node": {"type": "chem", "raw": raw}, "pos": pos, "end": self.i})
            return
        if name in TEXT_COMMANDS:
            if self.i < self.end and src[self.i] == "*":
                self.i += 1
            rng = self.read_arg_range()
            self.tokens.extend(self.lex_range(rng))
            return
        if name in ("textcolor", "colorbox"):
            self.read_arg_range()
            rng = self.read_arg_range()
            self.tokens.extend(self.lex_range(rng))
            return
        if name == "color":
            self.read_arg_range()
            return
        if name in ("phantom", "hphantom", "vphantom"):
            self.read_arg_range()
            return
        if name in GREEK_COMMANDS:
            canonical = GREEK_COMMANDS[name]
            self.push({"type": "ident", "value": canonical, "raw": canonical, "pos": pos, "end": self.i})
            return
        if name == "partial":
            self.push({"type": "ident", "value": "partial", "raw": "partial", "pos": pos, "end": self.i})
            return
        if name in ("cdots", "ldots", "dots", "vdots", "ddots"):
            self.error("unsupported_token", f"Ellipsis (\\{name}) is not supported in calculator expressions", pos)
        if name == "infty":
            self.push({"type": "ident", "value": "inf", "raw": "inf", "pos": pos, "end": self.i})
            return
        if name in ("circ", "degree"):
            self.push({"type": "postfix", "value": "°", "pos": pos, "end": self.i})
            return
        if name == "lim":
            self.push({"type": "bigop", "op": "lim", "pos": pos, "end": self.i})
            return
        if name == "sum":
            self.push({"type": "bigop", "op": "∑", "pos": pos, "end": self.i})
            return
        if name == "prod":
            self.push({"type": "bigop", "op": "∏", "pos": pos, "end": self.i})
            return
        if name == "int":
            self.push({"type": "bigop", "op": "∫", "pos": pos, "end": self.i})
            return
        if name in ("iint", "iiint", "oint"):
            self.error("unsupported_command", f"Multiple integrals (\\{name}) are not supported", pos)
        if name in FUNCTION_COMMANDS:
            hit = FUNCTION_LOOKUP.get(name.lower())
            canonical = hit[0] if hit else name
            self.push({"type": "ident", "value": canonical, "raw": name, "pos": pos, "end": self.i})
            return
        if name in ("cdot", "times", "ast"):
            self.push({"type": "op", "value": "*", "pos": pos, "end": self.i})
            return
        if name == "div":
            self.push({"type": "op", "value": "/", "pos": pos, "end": self.i})
            return
        if name == "bmod":
            self.push({"type": "ident", "value": "mod", "raw": "mod", "pos": pos, "end": self.i})
            return
        if name in ("pm", "mp"):
            self.error("unsupported_command", f"The \\{name} operator is not supported", pos)
        if name in ("le", "leq", "leqslant"):
            self.push({"type": "rel", "value": "<=", "pos": pos, "end": self.i})
            return
        if name in ("ge", "geq", "geqslant"):
            self.push({"type": "rel", "value": ">=", "pos": pos, "end": self.i})
            return
        if name in ("ne", "neq"):
            self.push({"type": "rel", "value": "!=", "pos": pos, "end": self.i})
            return
        if name == "approx":
            self.push({"type": "rel", "value": "≈", "pos": pos, "end": self.i})
            return
        if name in ("to", "rightarrow", "longrightarrow"):
            self.push({"type": "rel", "value": "->", "pos": pos, "end": self.i})
            return
        if name in ACCENT_COMMANDS:
            arg = self.parse_range(self.read_arg_range())
            kind = "ring" if name == "mathring" else name
            self.push({"type": "ir", "node": {"type": "accent", "kind": kind, "arg": arg}, "pos": pos, "end": self.i})
            return
        if name in ("overline", "underline"):
            body = self.parse_range(self.read_arg_range())
            self.push({"type": "ir", "node": {"type": "overunder", "kind": name, "body": body, "annotation": None}, "pos": pos, "end": self.i})
            return
        if name in ("overbrace", "underbrace"):
            body = self.parse_range(self.read_arg_range())
            annotation = None
            save = self.i
            self.skip_spaces()
            if self.i < self.end and self.src[self.i] in ("^", "_"):
                self.i += 1
                annotation = self.parse_range(self.read_arg_range())
            else:
                self.i = save
            self.push({"type": "ir", "node": {"type": "overunder", "kind": name, "body": body, "annotation": annotation}, "pos": pos, "end": self.i})
            return
        if name in ("overset", "underset", "stackrel"):
            annotation = self.parse_range(self.read_arg_range())
            body = self.parse_range(self.read_arg_range())
            self.push({"type": "ir", "node": {"type": "overunder", "kind": name, "body": body, "annotation": annotation}, "pos": pos, "end": self.i})
            return
        self.error("unknown_command", f'Unknown LaTeX command "\\{name}"', pos)

    def read_environment(self, pos: int) -> None:
        self.skip_spaces()
        if self.i >= self.end or self.src[self.i] != "{":
            self.error("missing_argument", 'Expected "{environment}" after \\begin', self.i)
        env_range = self.read_brace_range()
        env = self.src[env_range[0]:env_range[1]].strip()
        content_start = self.i
        rest = self.src[content_start:self.end]
        import re as _re
        re_env = _re.compile(r"\\begin\s*\{([^}]*)\}|\\end\s*\{([^}]*)\}")
        depth = 1
        content_end = -1
        after = -1
        for m in re_env.finditer(rest):
            if m.group(1) is not None:
                depth += 1
            else:
                depth -= 1
                if depth == 0:
                    content_end = content_start + m.start()
                    after = content_start + m.end()
                    break
        if content_end < 0:
            self.error("unclosed_environment", f'Unclosed environment "{env}"', pos)
        fence = MATRIX_ENV_FENCES.get(env)
        if not fence:
            self.error("unknown_environment", f'Unsupported environment "{env}"', pos)
        start = content_start
        if env in ("array", "alignedat"):
            k = start
            while k < content_end and self.src[k].isspace():
                k += 1
            if k < content_end and self.src[k] == "{":
                close = self.find_balanced_brace(k, content_end)
                start = close + 1
        align_like = env in ("aligned", "alignedat", "split", "gathered")
        row_ranges = split_top_level(self.src, start, content_end, "\\\\")
        rows: List[List[Dict[str, Any]]] = []
        for r_start, r_end in row_ranges:
            if self.src[r_start:r_end].strip() == "":
                continue
            cell_ranges = split_top_level(self.src, r_start, r_end, "&")
            entries: List[Dict[str, Any]] = []
            for c_start, c_end in cell_ranges:
                s, e = c_start, c_end
                while s < e and self.src[s].isspace():
                    s += 1
                while e > s and self.src[e - 1].isspace():
                    e -= 1
                if s >= e:
                    self.error("empty_cell", "Empty matrix cell", c_start)
                text = self.src[s:e]
                tokens = Lexer(self.src, s, e, self.opts, self.depth + 1).run()
                if align_like and entries and text[:1] in "=<>≤≥≠≈":
                    entries[-1]["tokens"].extend(tokens)
                else:
                    entries.append({"tokens": tokens})
            rows.append([parse_tokens(entry["tokens"], self.child_opts(), self.depth + 1) for entry in entries])
        if not rows:
            self.error("empty_matrix", f'Environment "{env}" has no rows', pos)
        width = len(rows[0])
        if any(len(row) != width for row in rows):
            self.error("ragged_matrix", "Matrix rows must all have the same length", pos)
        self.i = after
        self.push({"type": "ir", "node": {"type": "matrix", "fence": fence, "rows": rows}, "pos": pos, "end": self.i})


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def _describe_token(t: Optional[Dict[str, Any]]) -> str:
    if not t:
        return "end of expression"
    ttype = t.get("type")
    if ttype == "num":
        return f'"{t.get("raw", t.get("value"))}"'
    if ttype == "ident":
        return f'"{t.get("raw", t.get("value"))}"'
    if ttype in ("op", "postfix", "rel"):
        return f'"{t.get("value")}"'
    return {
        "lparen": '"("', "rparen": '")"', "lbracket": '"["', "rbracket": '"]"',
        "langle": '"⟨"', "rangle": '"⟩"', "lbrace": '"{"', "rbrace": '"}"',
        "lfloor": '"⌊"', "rfloor": '"⌋"', "lceil": '"⌈"', "rceil": '"⌉"',
        "bar": '"|"', "comma": '","', "semicolon": '";"', "group": '"{…}"',
        "ir": "a sub-expression", "funcpow": "a function power",
        "funcsub": "a function with a subscript", "derivop": "a derivative operator",
        "bigop": f'"{t.get("op")}"', "rootop": '"√"',
    }.get(ttype, f'"{ttype}"')


class Parser:
    def __init__(self, tokens: List[Dict[str, Any]], opts: Dict[str, Any], depth: int = 0) -> None:
        self.tokens = tokens
        self.i = 0
        self.opts = opts
        self.source = opts.get("source")
        self.depth = depth
        self.max_depth = opts.get("maxDepth", MAX_DEPTH)
        self.abs_depth = 0
        self.nesting = 0
        self.functions = set(opts.get("functions") or [])
        self.functions_lower = {str(f).lower() for f in self.functions}
        self.variables = set(opts.get("variables") or [])

    def child_opts(self) -> Dict[str, Any]:
        out = dict(self.opts)
        out["source"] = self.source
        return out

    def peek(self, k: int = 0) -> Optional[Dict[str, Any]]:
        idx = self.i + k
        return self.tokens[idx] if 0 <= idx < len(self.tokens) else None

    def next(self) -> Optional[Dict[str, Any]]:
        tok = self.peek()
        if tok is not None:
            self.i += 1
        return tok

    def error(self, code: str, detail: str, tok_or_pos: Any = None):
        pos = 0
        if isinstance(tok_or_pos, int):
            pos = tok_or_pos
        elif isinstance(tok_or_pos, dict) and isinstance(tok_or_pos.get("pos"), int):
            pos = tok_or_pos["pos"]
        elif self.source is not None:
            pos = len(self.source)
        raise input_error(code, detail, self.source, pos)

    def parse(self) -> Dict[str, Any]:
        if self.depth > self.max_depth:
            self.error("nesting_too_deep", "Expression is nested too deeply", 0)
        if not self.tokens:
            raise input_error("empty_input", "The expression is empty", self.source, 0)
        node = self.parse_relation_list()
        leftover = self.peek()
        if leftover is not None:
            self.error("unexpected_token", f"Unexpected {_describe_token(leftover)}", leftover)
        try:
            return canonicalize(node)
        except CalcInputError:
            raise
        except CalcError as err:
            raise input_error("invalid_expression", err.message or "Invalid expression", self.source, 0) from None

    def parse_relation_list(self):
        items = [self.parse_relation()]
        while True:
            t = self.peek()
            if not t or t.get("type") != "comma":
                break
            self.next()
            if self.peek() is None:
                self.error("unexpected_end", 'Expected an expression after ","', len(self.source) if self.source is not None else 0)
            items.append(self.parse_relation())
        return items[0] if len(items) == 1 else {"type": "list", "items": items}

    def parse_relation(self):
        left = self.parse_add()
        t = self.peek()
        if t and t.get("type") == "rel":
            self.next()
            right = self.parse_add()
            nxt = self.peek()
            if nxt and nxt.get("type") == "rel":
                self.error("unexpected_relation", f'Unexpected relation "{nxt.get("value")}" (use parentheses for chained relations)', nxt)
            return {"type": "relation", "op": t["value"], "left": left, "right": right}
        return left

    def parse_add(self):
        left = self.parse_mul()
        while True:
            t = self.peek()
            if not t or t.get("type") != "op" or t.get("value") not in ("+", "-"):
                break
            self.next()
            right = self.parse_mul()
            left = {"type": "op", "op": t["value"], "args": [left, right]}
        return left

    def parse_mul(self):
        left = self.parse_unary()
        while True:
            t = self.peek()
            if not t:
                break
            if t.get("type") == "op" and t.get("value") in ("*", "/"):
                self.next()
                right = self.parse_unary()
                left = {"type": "op", "op": t["value"], "args": [left, right]}
                continue
            if t.get("type") == "ident" and str(t.get("raw", t.get("value"))).lower() == "mod":
                self.next()
                right = self.parse_unary()
                left = {"type": "op", "op": "mod", "args": [left, right]}
                continue
            if self.starts_primary(t):
                if t.get("type") == "num" and self.i > 0 and self.tokens[self.i - 1].get("type") == "num":
                    self.error("unexpected_token", "Missing operator between numbers", t)
                right = self.parse_unary()
                left = {"type": "op", "op": "*", "args": [left, right]}
                continue
            break
        return left

    def starts_primary(self, t: Optional[Dict[str, Any]]) -> bool:
        if not t:
            return False
        ttype = t.get("type")
        if ttype in ("num", "ident", "lparen", "lbracket", "langle", "lbrace", "lfloor", "lceil",
                     "rootop", "ir", "funcpow", "bigop", "derivop", "group", "funcsub"):
            return True
        if ttype == "bar":
            return self.abs_depth == 0
        return False

    def parse_unary(self):
        t = self.peek()
        if t and t.get("type") == "op" and t.get("value") in ("-", "+"):
            self.next()
            arg = self.parse_unary()
            return {"type": "neg", "arg": arg} if t["value"] == "-" else arg
        return self.parse_power()

    def parse_power(self):
        base = self.parse_postfix()
        t = self.peek()
        if t and t.get("type") == "op" and t.get("value") == "^":
            n1 = self.peek(1)
            if n1 and n1.get("type") == "postfix" and n1.get("value") == "°":
                self.next()
                self.next()
                return {"type": "degree", "arg": base}
            if (n1 and n1.get("type") == "group" and len(n1.get("tokens", [])) == 1
                    and n1["tokens"][0].get("type") == "postfix" and n1["tokens"][0].get("value") == "°"):
                self.next()
                self.next()
                return {"type": "degree", "arg": base}
            self.next()
            exponent = self.parse_unary()
            return {"type": "op", "op": "^", "args": [base, exponent]}
        return base

    def parse_postfix(self):
        node = self.parse_primary()
        while True:
            t = self.peek()
            if not t:
                break
            if t.get("type") == "postfix":
                self.next()
                if t.get("value") == "!":
                    node = {"type": "factorial", "arg": node}
                elif t.get("value") == "%":
                    node = {"type": "percent", "arg": node}
                elif t.get("value") == "°":
                    node = {"type": "degree", "arg": node}
                continue
            if t.get("type") == "op" and t.get("value") == "_":
                self.next()
                sub_arg = self.parse_script_operand()
                node = {"type": "sub", "base": node, "sub": sub_arg}
                continue
            break
        return node

    def parse_script_operand(self):
        t = self.peek()
        if not t:
            self.error("unexpected_end", "Expected a subscript", len(self.source) if self.source is not None else 0)
        if t.get("type") == "op" and t.get("value") in ("-", "+"):
            self.next()
            inner = self.parse_script_operand()
            return {"type": "neg", "arg": inner} if t["value"] == "-" else inner
        if t.get("type") == "group":
            self.next()
            if not t.get("tokens"):
                self.error("empty_group", "Empty subscript", t)
            inner = parse_tokens(t["tokens"], self.child_opts(), self.depth + 1)
            return {"type": "vector", "items": inner["items"]} if inner.get("type") == "list" else inner
        if t.get("type") == "lbrace":
            self.next()
            inner = self.parse_relation()
            self.expect("rbrace", 'Unclosed "{"', t)
            return {"type": "vector", "items": inner["items"]} if inner.get("type") == "list" else inner
        if t.get("type") == "lparen":
            return self.parse_paren()
        return self.parse_primary()

    def expect(self, ttype: str, message: Optional[str] = None, open_tok: Optional[Dict[str, Any]] = None):
        t = self.peek()
        if not t:
            pos = len(self.source) if self.source is not None else 0
            code = "unclosed_bracket" if ttype in ("rparen", "rbracket", "rbrace", "rangle") else "unexpected_end"
            raise input_error(code, message or f'Expected "{ttype}"', self.source, pos)
        if t.get("type") != ttype:
            prefix = f"{message}: " if message else ""
            self.error("unexpected_token", f"{prefix}unexpected {_describe_token(t)}", t)
        return self.next()

    def parse_primary(self):
        self.nesting += 1
        if self.nesting > self.max_depth:
            self.nesting -= 1
            tok = self.peek()
            self.error("nesting_too_deep", "Expression is nested too deeply", tok if tok is not None else 0)
        try:
            return self.parse_primary_inner()
        finally:
            self.nesting -= 1

    def parse_primary_inner(self):
        t = self.peek()
        if not t:
            pos = len(self.source) if self.source is not None else 0
            raise input_error("unexpected_end", "Unexpected end of expression; an operand is missing", self.source, pos)
        ttype = t.get("type")
        if ttype == "num":
            self.next()
            return {"type": "num", "value": t["value"]}
        if ttype == "ident":
            self.next()
            return self.resolve_ident(t)
        if ttype == "lparen":
            return self.parse_paren()
        if ttype == "lbracket":
            return self.parse_bracket()
        if ttype == "langle":
            return self.parse_angle()
        if ttype == "lbrace":
            self.next()
            if self.peek() and self.peek().get("type") == "rbrace":
                self.error("empty_group", "Empty braces are not an expression", t)
            items = [self.parse_relation()]
            while self.peek() and self.peek().get("type") == "comma":
                comma = self.next()
                if self.peek() and self.peek().get("type") == "rbrace":
                    self.error("unexpected_token", 'Expected an expression after ","', comma)
                items.append(self.parse_relation())
            self.expect("rbrace", 'Unclosed "{"', t)
            return items[0] if len(items) == 1 else {"type": "list", "items": items}
        if ttype == "lfloor":
            self.next()
            if self.peek() and self.peek().get("type") == "rfloor":
                self.error("empty_argument", "Empty floor brackets", t)
            inner = self.parse_relation()
            self.expect("rfloor", 'Unclosed "⌊"', t)
            return {"type": "call", "name": "floor", "args": [inner]}
        if ttype == "lceil":
            self.next()
            if self.peek() and self.peek().get("type") == "rceil":
                self.error("empty_argument", "Empty ceiling brackets", t)
            inner = self.parse_relation()
            self.expect("rceil", 'Unclosed "⌈"', t)
            return {"type": "call", "name": "ceil", "args": [inner]}
        if ttype == "bar":
            return self.parse_absolute()
        if ttype == "group":
            self.next()
            if not t.get("tokens"):
                self.error("empty_group", "Empty braces are not an expression", t)
            return parse_tokens(t["tokens"], self.child_opts(), self.depth + 1)
        if ttype == "ir":
            self.next()
            return t["node"]
        if ttype == "rootop":
            self.next()
            return self.parse_root_op(t)
        if ttype == "funcpow":
            self.next()
            return self.parse_func_pow(t)
        if ttype == "derivop":
            self.next()
            return self.parse_deriv_op(t)
        if ttype == "funcsub":
            self.next()
            return self.parse_func_sub(t)
        if ttype == "bigop":
            self.next()
            return self.parse_big_op(t)
        self.error("unexpected_token", f"Unexpected {_describe_token(t)}", t)

    def parse_paren(self):
        open_tok = self.next()
        if self.peek() and self.peek().get("type") == "rparen":
            self.error("empty_parentheses", "Empty parentheses are not an expression", open_tok)
        first = self.parse_relation()
        if self.peek() and self.peek().get("type") == "comma":
            items = [first]
            while self.peek() and self.peek().get("type") == "comma":
                comma = self.next()
                if self.peek() and self.peek().get("type") == "rparen":
                    self.error("unexpected_token", 'Expected an expression after ","', comma)
                items.append(self.parse_relation())
            self.expect("rparen", 'Unclosed "("', open_tok)
            return {"type": "vector", "items": items}
        self.expect("rparen", 'Unclosed "("', open_tok)
        return first

    def parse_bracket(self):
        open_tok = self.next()
        if self.peek() and self.peek().get("type") == "rbracket":
            self.error("empty_brackets", "Empty brackets are not an expression", open_tok)
        rows: List[List[Dict[str, Any]]] = []
        row: List[Dict[str, Any]] = []
        while True:
            t = self.peek()
            if not t:
                self.error("unclosed_bracket", 'Unclosed "["', open_tok)
            row.append(self.parse_relation())
            sep = self.peek()
            if not sep:
                self.error("unclosed_bracket", 'Unclosed "["', open_tok)
            stype = sep.get("type")
            if stype == "comma":
                self.next()
                if self.peek() and self.peek().get("type") == "rbracket":
                    self.error("unexpected_token", 'Expected an expression after ","', sep)
                continue
            if stype == "semicolon":
                self.next()
                rows.append(row)
                row = []
                if self.peek() and self.peek().get("type") == "rbracket":
                    self.error("unexpected_token", 'Expected an expression after ";"', sep)
                continue
            if stype == "rbracket":
                self.next()
                rows.append(row)
                break
            self.error("unexpected_token", f"Unexpected {_describe_token(sep)} in a matrix or vector", sep)
        if len(rows) == 1:
            only = rows[0]
            if all(n.get("type") == "vector" for n in only):
                lengths = {len(v["items"]) for v in only}
                if len(lengths) > 1:
                    self.error("ragged_matrix", "Matrix rows must all have the same length", open_tok)
                return {"type": "matrix", "fence": "bracket", "rows": [v["items"] for v in only]}
            return {"type": "vector", "items": only}
        normalised = [(r[0]["items"] if len(r) == 1 and r[0].get("type") == "vector" else r) for r in rows]
        lengths = {len(r) for r in normalised}
        if len(lengths) > 1:
            self.error("ragged_matrix", "Matrix rows must all have the same length", open_tok)
        return {"type": "matrix", "fence": "bracket", "rows": normalised}

    def parse_angle(self):
        open_tok = self.next()
        if self.peek() and self.peek().get("type") == "rangle":
            self.error("empty_vector", "Empty vector", open_tok)
        items = [self.parse_relation()]
        while self.peek() and self.peek().get("type") == "comma":
            self.next()
            if self.peek() and self.peek().get("type") == "rangle":
                self.error("unexpected_token", 'Expected an expression after ","', self.peek())
            items.append(self.parse_relation())
        self.expect("rangle", 'Unclosed "⟨"', open_tok)
        return {"type": "vector", "items": items}

    def parse_absolute(self):
        open_tok = self.next()
        if self.peek() and self.peek().get("type") == "bar":
            self.error("empty_absolute", "Empty absolute-value bars", open_tok)
        self.abs_depth += 1
        try:
            inner = self.parse_relation()
        finally:
            self.abs_depth -= 1
        self.expect("bar", 'Unclosed "|"', open_tok)
        return {"type": "call", "name": "abs", "args": [inner]}

    def parse_root_op(self, tok):
        index = {"type": "num", "value": str(tok["index"])} if tok.get("index") is not None else None
        if index is None and self.peek() and self.peek().get("type") == "lbracket":
            open_tok = self.next()
            index = self.parse_relation()
            self.expect("rbracket", 'Unclosed "["', open_tok)
        arg = self.parse_unary()
        return {"type": "root", "index": index, "radicand": arg}

    def parse_func_pow(self, tok):
        nxt = self.peek()
        if nxt and nxt.get("type") == "lparen":
            args = self.parse_call_args(tok)
        else:
            unary_ok = nxt and nxt.get("type") == "op" and nxt.get("value") in ("-", "+")
            if not self.starts_primary(nxt) and not unary_ok:
                self.error("missing_argument", f"Function {tok['name']} is missing its argument", tok)
            args = [self.parse_unary()]
        exponent = parse_tokens(tok["expTokens"], self.child_opts(), self.depth + 1)
        info = FUNCTION_LOOKUP.get(tok["name"].lower())
        name = info[0] if info else tok["name"]
        self.check_arity(name, args, tok, info)
        if exponent.get("type") == "num" and exponent.get("value") == "-1":
            inv = INVERSE_FUNCTIONS.get(tok["name"])
            if inv:
                return {"type": "call", "name": inv, "args": args}
        return {"type": "op", "op": "^", "args": [{"type": "call", "name": name, "args": args}, exponent]}

    def parse_deriv_op(self, tok):
        order_tokens = tok.get("orderTokens")
        order = parse_tokens(order_tokens, self.child_opts(), self.depth + 1) if order_tokens else {"type": "num", "value": "1"}
        body_tokens = tok.get("bodyTokens")
        body = parse_tokens(body_tokens, self.child_opts(), self.depth + 1) if body_tokens else self.parse_mul()
        return {"type": "derivative", "variable": tok["variable"], "order": order, "body": body}

    def parse_func_sub(self, tok):
        sub_tokens = tok.get("subTokens") or []
        base = parse_tokens(sub_tokens, self.child_opts(), self.depth + 1) if sub_tokens else None
        info = FUNCTION_LOOKUP.get(tok["name"].lower())
        args = self.parse_function_args(tok["name"], tok, info)
        if tok["name"] != "log":
            self.error("unsupported_notation", f"Function {tok['name']} with a subscript is not supported", tok)
        if len(args) != 1:
            self.error("wrong_arity", "log with a base subscript expects one argument", tok)
        return {"type": "call", "name": "log", "args": [args[0], base]}

    def read_script_tokens(self, op_tok):
        t = self.peek()
        if not t:
            self.error("missing_limit", "Expected a script after the operator", op_tok)
        ttype = t.get("type")
        if ttype == "group":
            self.next()
            if not t.get("tokens"):
                self.error("empty_group", "Empty script", t)
            return t["tokens"]
        if ttype == "lbrace":
            self.next()
            inner = self.collect_until("rbrace", t)
            self.expect("rbrace", 'Unclosed "{"', t)
            return inner
        if ttype == "lparen":
            self.next()
            inner = self.collect_until("rparen", t)
            self.expect("rparen", 'Unclosed "("', t)
            return inner
        if ttype in ("num", "ident", "ir"):
            self.next()
            return [t]
        self.error("unexpected_token", f"Unexpected {_describe_token(t)} after a script", t)
        return []

    def collect_until(self, close_type: str, open_tok):
        out = []
        depth = 0
        while True:
            t = self.peek()
            if not t:
                self.error("unclosed_bracket", "Unclosed group", open_tok)
            if depth == 0 and t.get("type") == close_type:
                break
            if t.get("type") in ("lparen", "lbracket", "lbrace"):
                depth += 1
            elif t.get("type") in ("rparen", "rbracket", "rbrace"):
                depth -= 1
            out.append(self.next())
        return out

    def parse_big_op(self, tok):
        op_char = tok["op"]
        sub_tokens = tok.get("subTokens")
        sup_tokens = tok.get("supTokens")
        for _ in range(4):
            t = self.peek()
            if t and t.get("type") == "op" and t.get("value") == "_" and sub_tokens is None:
                self.next()
                sub_tokens = self.read_script_tokens(tok)
                continue
            if t and t.get("type") == "op" and t.get("value") == "^" and sup_tokens is None:
                self.next()
                sup_tokens = self.read_script_tokens(tok)
                continue
            break
        if op_char in ("lim", "→"):
            if not sub_tokens:
                self.error("missing_limit", "A limit needs a subscript such as x -> 0", tok)
            clean_tokens, direction = _extract_limit_direction(sub_tokens)
            try:
                rel_node = parse_tokens(clean_tokens, self.child_opts(), self.depth + 1)
            except CalcError:
                self.error("invalid_limit", "Limit subscript must have the form x -> a", tok)
                return None
            if not rel_node or rel_node.get("type") != "relation" or rel_node.get("op") != "->" or rel_node["left"].get("type") != "sym":
                self.error("invalid_limit", "Limit subscript must have the form x -> a", tok)
            body = self.parse_mul()
            return {"type": "limit", "variable": rel_node["left"]["name"], "target": rel_node["right"], "direction": direction, "body": body}
        sub_node = parse_tokens(sub_tokens, self.child_opts(), self.depth + 1) if sub_tokens else None
        sup_node = parse_tokens(sup_tokens, self.child_opts(), self.depth + 1) if sup_tokens else None
        if op_char == "∫":
            integrand, variable = self.scan_integral(tok)
            return {"type": "integral", "lower": sub_node, "upper": sup_node, "variable": variable, "integrand": integrand}
        if op_char in ("∑", "∏"):
            body = self.parse_mul()
            return {"type": "sum" if op_char == "∑" else "product", "lower": sub_node, "upper": sup_node, "variable": None, "body": body}
        self.error("unsupported_operator", f'Unsupported operator "{op_char}"', tok)
        return None

    def scan_integral(self, op_tok):
        toks = self.tokens
        depth = 0
        j = self.i
        diff = None
        while j < len(toks):
            t = toks[j]
            ttype = t.get("type")
            if ttype in ("lparen", "lbracket", "lbrace"):
                depth += 1
                j += 1
                continue
            if ttype in ("rparen", "rbracket", "rbrace"):
                if depth == 0:
                    break
                depth -= 1
                j += 1
                continue
            if depth > 0:
                j += 1
                continue
            if ttype in ("comma", "semicolon", "rel"):
                break
            if ttype == "ident":
                raw = str(t.get("raw", t.get("value")))
                if len(raw) == 2 and raw[0] == "d" and raw[1].isalpha():
                    diff = {"variable": canonical_symbol_name(raw[1]), "start": j, "end": j + 1}
                    break
                if raw == "d" and j + 1 < len(toks) and toks[j + 1].get("type") == "ident":
                    raw2 = str(toks[j + 1].get("raw", toks[j + 1].get("value")))
                    if len(raw2) == 1:
                        diff = {"variable": canonical_symbol_name(raw2), "start": j, "end": j + 2}
                        break
            j += 1
        integrand_end = diff["start"] if diff else j
        integrand_tokens = toks[self.i:integrand_end]
        self.i = diff["end"] if diff else j
        if not integrand_tokens:
            if not diff:
                self.error("missing_integrand", "The integral has no integrand", op_tok)
            return {"type": "num", "value": "1"}, diff["variable"]
        integrand = parse_tokens(integrand_tokens, self.child_opts(), self.depth + 1)
        return integrand, (diff["variable"] if diff else None)

    def parse_call_args(self, fn_tok):
        open_tok = self.expect("lparen", 'Expected "("', fn_tok)
        if self.peek() and self.peek().get("type") == "rparen":
            self.next()
            return []
        args = [self.parse_relation()]
        while self.peek() and self.peek().get("type") == "comma":
            comma = self.next()
            if self.peek() and self.peek().get("type") == "rparen":
                self.error("unexpected_token", 'Expected an expression after ","', comma)
            args.append(self.parse_relation())
        self.expect("rparen", 'Unclosed "("', open_tok)
        return args

    def check_arity(self, name: str, args: List[Any], tok: Dict[str, Any], info: Any) -> None:
        meta = info[1] if info else FUNCTION_TABLE.get(name)
        if not meta:
            return
        mx = meta["max"]
        if len(args) < meta["min"] or (mx is not None and len(args) > mx):
            if meta["min"] == mx:
                expected = str(meta["min"])
            else:
                expected = f"{meta['min']} to {'many' if mx is None else mx}"
            self.error("wrong_arity", f"Function {name} expects {expected} argument{'s' if mx != 1 else ''}, got {len(args)}", tok)

    def make_call(self, name: str, args: List[Any], tok: Dict[str, Any], info: Any):
        canonical_name = info[0] if info else name
        self.check_arity(canonical_name, args, tok, info)
        return {"type": "call", "name": canonical_name, "args": args}

    def parse_function_args(self, name: str, tok: Dict[str, Any], info: Any) -> List[Any]:
        if self.peek() and self.peek().get("type") == "lparen":
            return self.parse_call_args(tok)
        if info and info[1].get("implicit"):
            nxt = self.peek()
            unary_ok = nxt and nxt.get("type") == "op" and nxt.get("value") in ("-", "+")
            if not self.starts_primary(nxt) and not unary_ok:
                self.error("missing_argument", f"Function {name} is missing its argument", tok)
            return [self.parse_unary()]
        self.error("missing_parens", f"Function {name} requires parentheses, for example {name}(…)", tok)
        return []

    def resolve_ident(self, tok):
        raw = str(tok.get("raw", tok.get("value")))
        if raw in GREEK_TO_NAME:
            return {"type": "sym", "name": GREEK_TO_NAME[raw]}
        lower = raw.lower()
        fn_info = FUNCTION_LOOKUP.get(lower)
        is_user_function = raw in self.functions or lower in self.functions_lower
        if fn_info or is_user_function:
            name = fn_info[0] if fn_info else raw
            nxt = self.peek()
            if nxt and nxt.get("type") == "op" and nxt.get("value") == "^":
                self.next()
                exp_tokens = self.read_script_tokens(tok)
                exponent = parse_tokens(exp_tokens, self.child_opts(), self.depth + 1)
                args = self.parse_function_args(name, tok, fn_info)
                self.check_arity(name, args, tok, fn_info)
                if exponent.get("type") == "num" and exponent.get("value") == "-1":
                    inv = INVERSE_FUNCTIONS.get(name)
                    if inv:
                        return {"type": "call", "name": inv, "args": args}
                return {"type": "op", "op": "^", "args": [{"type": "call", "name": name, "args": args}, exponent]}
            if nxt and nxt.get("type") == "op" and nxt.get("value") == "_" and name == "log":
                self.next()
                sub_tokens = self.read_script_tokens(tok)
                base = parse_tokens(sub_tokens, self.child_opts(), self.depth + 1)
                args = self.parse_function_args(name, tok, fn_info)
                if len(args) != 1:
                    self.error("wrong_arity", "log with a base subscript expects one argument", tok)
                return {"type": "call", "name": "log", "args": [args[0], base]}
            args = self.parse_function_args(name, tok, fn_info)
            return self.make_call(name, args, tok, fn_info)
        constant = constant_name(raw)
        if constant is not None:
            return {"type": "sym", "name": constant}
        if raw in self.variables or lower in self.variables:
            return {"type": "sym", "name": raw}
        if len(raw) == 1:
            if self.peek() and self.peek().get("type") == "lparen" and raw in "fghFGH":
                args = self.parse_call_args(tok)
                return self.make_call(raw, args, tok, None)
            return {"type": "sym", "name": raw}
        if self.peek() and self.peek().get("type") == "lparen":
            args = self.parse_call_args(tok)
            return self.make_call(raw, args, tok, None)
        letters = list(raw)
        node: Dict[str, Any] = {"type": "sym", "name": GREEK_TO_NAME.get(letters[0], letters[0])}
        for ch in letters[1:]:
            node = {"type": "op", "op": "*", "args": [node, {"type": "sym", "name": GREEK_TO_NAME.get(ch, ch)}]}
        return node


def _take_script_token(tokens: List[Dict[str, Any]], index: int) -> Optional[Tuple[List[Dict[str, Any]], int]]:
    if index >= len(tokens):
        return None
    t = tokens[index]
    ttype = t.get("type")
    if ttype == "group":
        return [t], index + 1
    if ttype in ("num", "ident", "ir"):
        return [t], index + 1
    if ttype == "op" and t.get("value") in ("-", "+") and index + 1 < len(tokens):
        n = tokens[index + 1]
        if n.get("type") in ("num", "ident", "ir", "group"):
            return [t, n], index + 2
    return None


def _rewrite_derivative_tokens(tokens: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    changed = False
    out: List[Dict[str, Any]] = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t and t.get("type") == "ident" and str(t.get("raw", t.get("value"))) == "partial":
            j = i + 1
            depth = 0
            while j < len(tokens):
                tk = tokens[j]
                tk_type = tk.get("type")
                if tk_type in ("lparen", "lbracket", "lbrace"):
                    depth += 1
                elif tk_type in ("rparen", "rbracket", "rbrace"):
                    if depth == 0:
                        break
                    depth -= 1
                elif depth == 0 and tk_type == "op" and tk.get("value") == "/":
                    break
                j += 1
            if j > i + 1 and j < len(tokens) and tokens[j].get("type") == "op" and tokens[j].get("value") == "/":
                body_tokens = tokens[i + 1:j]
                d_tok = tokens[j + 1] if j + 1 < len(tokens) else None
                variable = None
                k = j + 1
                if d_tok and d_tok.get("type") == "ident":
                    raw0 = str(d_tok.get("raw", d_tok.get("value")))
                    if raw0 == "partial" and j + 2 < len(tokens) and tokens[j + 2].get("type") == "ident":
                        raw1 = str(tokens[j + 2].get("raw", tokens[j + 2].get("value")))
                        if len(raw1) == 1:
                            variable = canonical_symbol_name(raw1)
                            k = j + 3
                    elif len(raw0) == 2 and raw0[0] == "∂" and raw0[1].isalpha():
                        variable = canonical_symbol_name(raw0[1])
                        k = j + 2
                if variable:
                    out.append({"type": "derivop", "variable": variable, "orderTokens": None, "bodyTokens": body_tokens,
                                "pos": t.get("pos"), "end": tokens[k - 1].get("end", t.get("end"))})
                    i = k
                    changed = True
                    continue
        if t and t.get("type") == "ident" and str(t.get("raw", t.get("value"))) == "d":
            j = i + 1
            num_order = None
            ok = True
            if j < len(tokens) and tokens[j].get("type") == "op" and tokens[j].get("value") == "^":
                got = _take_script_token(tokens, j + 1)
                if got:
                    num_order, j = got
                else:
                    ok = False
            if ok and j < len(tokens) and tokens[j].get("type") == "op" and tokens[j].get("value") == "/":
                j += 1
                variable = None
                d_tok = tokens[j] if j < len(tokens) else None
                if d_tok and d_tok.get("type") == "ident":
                    raw0 = str(d_tok.get("raw", d_tok.get("value")))
                    if len(raw0) == 2 and raw0[0] == "d" and raw0[1].isalpha():
                        variable = canonical_symbol_name(raw0[1])
                        j += 1
                    elif raw0 == "d" and j + 1 < len(tokens) and tokens[j + 1].get("type") == "ident":
                        raw1 = str(tokens[j + 1].get("raw", tokens[j + 1].get("value")))
                        if len(raw1) == 1:
                            variable = canonical_symbol_name(raw1)
                            j += 2
                if variable:
                    den_order = None
                    if j < len(tokens) and tokens[j].get("type") == "op" and tokens[j].get("value") == "^":
                        got = _take_script_token(tokens, j + 1)
                        if got:
                            den_order, j = got
                    out.append({"type": "derivop", "variable": variable, "orderTokens": num_order or den_order or None,
                                "pos": t.get("pos"), "end": tokens[j - 1].get("end", t.get("end"))})
                    i = j
                    changed = True
                    continue
        out.append(t)
        i += 1
    return out if changed else tokens


def parse_tokens(tokens: List[Dict[str, Any]], opts: Optional[Dict[str, Any]] = None, depth: int = 0) -> Dict[str, Any]:
    normalised = normalise_options(opts)
    rewritten = _rewrite_derivative_tokens(tokens)
    parser = Parser(rewritten, normalised, depth)
    return parser.parse()


def _strip_delimiters(text: str) -> Tuple[int, int]:
    src = text
    trimmed_start = 0
    while trimmed_start < len(src) and src[trimmed_start].isspace():
        trimmed_start += 1
    trimmed_end = len(src)
    while trimmed_end > trimmed_start and src[trimmed_end - 1].isspace():
        trimmed_end -= 1
    inner = src[trimmed_start:trimmed_end]
    for open_d, close_d in (("$$", "$$"), ("$", "$"), ("\\(", "\\)"), ("\\[", "\\]")):
        if inner.startswith(open_d) and inner.endswith(close_d) and len(inner) >= len(open_d) + len(close_d):
            return trimmed_start + len(open_d), trimmed_end - len(close_d)
    return 0, len(src)


def tokenize_calculator_input(text: Any, opts: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    source = "" if text is None else str(text)
    options = normalise_options(opts)
    if len(source) > options["maxLength"]:
        raise input_error("input_too_long", f"Input exceeds {options['maxLength']} characters", source, options["maxLength"])
    start, end = _strip_delimiters(source)
    return Lexer(source, start, end, options, 0).run()


def parse_calculator_input(text: Any, opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    source = "" if text is None else str(text)
    options = normalise_options(opts)
    if len(source) > options["maxLength"]:
        raise input_error("input_too_long", f"Input exceeds {options['maxLength']} characters", source, options["maxLength"])
    start, end = _strip_delimiters(source)
    tokens = Lexer(source, start, end, options, 0).run()
    parse_opts = dict(options)
    parse_opts["source"] = source
    return parse_tokens(tokens, parse_opts, 0)


def try_parse_calculator_input(text: Any, opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    try:
        return {"ok": True, "value": parse_calculator_input(text, opts)}
    except CalcError as err:
        return {"ok": False, "error": err.to_json()}
    except Exception as err:  # pragma: no cover - defensive
        return {"ok": False, "error": {"name": type(err).__name__, "code": "invalid_expression", "message": str(err)}}


def normalize_calculator_input(text: Any, opts: Optional[Dict[str, Any]] = None) -> str:
    return to_canonical_text(parse_calculator_input(text, opts))


def detect_input_format(text: Any) -> str:
    import re as _re
    src = "" if text is None else str(text)
    has_latex = bool(_re.search(r"\\[A-Za-z]+|\\[{}\\]|\$\$?[^$]+\$\$?|\\\(|\\\[", src))
    if not has_latex:
        return "plain"
    without_commands = _re.sub(r"\\[A-Za-z]+", "", src)
    without_commands = _re.sub(r"\$+", "", without_commands)
    return "mixed" if _re.search(r"[0-9A-Za-z]", without_commands) else "latex"


# ---------------------------------------------------------------------------
# Editor AST -> IR
# ---------------------------------------------------------------------------

_BINARY_ROLES = set("+−-±∓×÷·⋅∗*∘∙⊕⊖⊗⊘⊙∪∩∨∧∖⊎⊂⊃⊆⊇")
_RELATION_ROLES = set("=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺")
_OPEN_ROLES = set("([{⟨⌊⌈⟦‖|")
_CLOSE_ROLES = set(")]}⟩⌋⌉⟧")
_PUNCT_ROLES = set(",;:")


def role_for_char(ch: str) -> str:
    if not ch:
        return "symbol"
    if ch in (" ", "\u00a0"):
        return "space"
    if _is_ascii_digit(ch):
        return "number"
    if ch in _BINARY_ROLES:
        return "operator"
    if ch in _RELATION_ROLES:
        return "relation"
    if ch in _OPEN_ROLES:
        return "open"
    if ch in _CLOSE_ROLES:
        return "close"
    if ch in _PUNCT_ROLES:
        return "punctuation"
    if ch.isalpha():
        return "variable"
    return "symbol"


def _adapter_error(code: str, message: str, ctx: Dict[str, Any], **extra: Any) -> CalcAdapterError:
    path = list(ctx.get("path") or [])
    msg = f"{message} (at editor node {'.'.join(str(p) for p in path)})" if path else message
    return CalcAdapterError(code, msg, path=path, **extra)


def _child_ctx(ctx: Dict[str, Any], key: Any, index: Any = None) -> Dict[str, Any]:
    path = list(ctx.get("path") or [])
    path.append(key)
    if index is not None:
        path.append(index)
    return {**ctx, "path": path}


def _is_space_node(n: Any) -> bool:
    return bool(n) and (n.get("type") == "space" or (n.get("type") == "char" and n.get("value") in (" ", "\u00a0")))


def _strip_spaces(nodes: Optional[Iterable[Any]]) -> List[Dict[str, Any]]:
    return [n for n in (nodes or []) if n and not _is_space_node(n)]


def _strip_trailing_spaces(nodes: Optional[Iterable[Any]]) -> List[Dict[str, Any]]:
    out = list(nodes or [])
    while out and _is_space_node(out[-1]):
        out.pop()
    return out


def _is_degree_mark(nodes: Any) -> bool:
    clean = _strip_spaces(nodes)
    if len(clean) != 1:
        return False
    n = clean[0]
    text = n.get("value") if n.get("type") == "char" else (n.get("text") if n.get("type") == "text" else None)
    return text in ("°", "∘")


def _plain_text_of(nodes: Optional[Iterable[Any]]) -> str:
    out = ""
    for n in nodes or []:
        if not n:
            continue
        t = n.get("type")
        if t == "char":
            out += n.get("value") or ""
        elif t == "text":
            out += n.get("text") or ""
        elif t == "space":
            out += " "
        elif t in ("row", "math"):
            out += _plain_text_of(n.get("children") or [])
        elif t == "template" and n.get("template") == "scripts":
            slots = n.get("slots") or []
            for idx in (0, 1, 2):
                if idx < len(slots):
                    out += _plain_text_of(slots[idx])
        elif isinstance(n.get("slots"), list):
            flat: List[Any] = []
            for slot in n["slots"]:
                flat.extend(slot or [])
            out += _plain_text_of(flat)
    return out


def _is_d_node(n: Any) -> bool:
    if not n:
        return False
    if n.get("type") == "char":
        return n.get("value") == "d"
    if n.get("type") == "text":
        return n.get("text") == "d"
    return False


def _single_letter_var_node(n: Any) -> Optional[str]:
    if not n:
        return None
    s = n.get("value") if n.get("type") == "char" else (n.get("text") if n.get("type") == "text" else None)
    if not s or len(s) != 1 or not s.isalpha():
        return None
    return canonical_symbol_name(s)


def _function_name_of_nodes(nodes: Any) -> Optional[str]:
    clean = _strip_spaces(nodes)
    if not clean:
        return None
    text = ""
    for n in clean:
        if n.get("type") == "char":
            text += n.get("value") or ""
        elif n.get("type") == "text":
            text += n.get("text") or ""
        else:
            return None
    lower = text.lower()
    if lower == "lim":
        return "lim"
    hit = FUNCTION_LOOKUP.get(lower)
    return hit[0] if hit else None


def _match_derivative_ast(node: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    slots = node.get("slots") or []
    num_raw = _strip_spaces(slots[0] if len(slots) > 0 else [])
    den_raw = _strip_spaces(slots[1] if len(slots) > 1 else [])
    if not num_raw or not den_raw:
        return None
    first_num = num_raw[0]
    first_num_text = first_num.get("value") if first_num.get("type") == "char" else (
        first_num.get("text") if first_num.get("type") == "text" else None)
    if first_num_text in ("∂", "partial"):
        variable = None
        d0_node = den_raw[0]
        d0 = d0_node.get("value") if d0_node.get("type") == "char" else (
            d0_node.get("text") if d0_node.get("type") == "text" else None)
        if d0 in ("∂", "partial"):
            if len(den_raw) == 2:
                v = _single_letter_var_node(den_raw[1])
                if v:
                    variable = v
        elif d0 and len(d0) == 2 and d0[0] == "∂" and d0[1].isalpha() and len(den_raw) == 1:
            variable = canonical_symbol_name(d0[1])
        if not variable:
            return None
        return {"variable": variable, "orderNodes": None, "bodyNodes": num_raw[1:] if len(num_raw) > 1 else None}
    order_nodes = None
    if len(num_raw) == 1 and _is_d_node(num_raw[0]):
        order_nodes = None
    elif (len(num_raw) == 1 and num_raw[0].get("type") == "template" and num_raw[0].get("template") == "scripts"):
        nslots = num_raw[0].get("slots") or []
        base = _strip_spaces(nslots[0] if len(nslots) > 0 else [])
        sub = nslots[1] if len(nslots) > 1 else []
        sup = nslots[2] if len(nslots) > 2 else []
        if len(base) == 1 and _is_d_node(base[0]) and not _strip_spaces(sub) and _strip_spaces(sup):
            order_nodes = sup
        else:
            return None
    else:
        return None
    variable = None
    den_order = None
    if len(den_raw) == 1:
        s = den_raw[0].get("value") if den_raw[0].get("type") == "char" else (
            den_raw[0].get("text") if den_raw[0].get("type") == "text" else None)
        if not s or len(s) != 2 or s[0] != "d" or not s[1].isalpha():
            return None
        variable = canonical_symbol_name(s[1])
    elif _is_d_node(den_raw[0]):
        second = den_raw[1]
        direct = _single_letter_var_node(second)
        if direct and len(den_raw) == 2:
            variable = direct
        elif second and second.get("type") == "template" and second.get("template") == "scripts":
            nslots = second.get("slots") or []
            base = _strip_spaces(nslots[0] if len(nslots) > 0 else [])
            sub = nslots[1] if len(nslots) > 1 else []
            sup = nslots[2] if len(nslots) > 2 else []
            if len(base) == 1 and _strip_spaces(sup) and not _strip_spaces(sub):
                v = _single_letter_var_node(base[0])
                if v:
                    variable = v
                    den_order = sup
        if not variable:
            return None
    else:
        return None
    return {"variable": variable, "orderNodes": order_nodes or den_order or None, "bodyNodes": None}


def _chem_raw_from_nodes(nodes: Optional[Iterable[Any]]) -> str:
    import re as _re
    out = ""
    for n in nodes or []:
        if not n:
            continue
        t = n.get("type")
        if t == "char":
            out += "-" if n.get("value") == "−" else (n.get("value") or "")
        elif t == "text":
            out += n.get("text") or ""
        elif t == "space":
            out += " "
        elif t == "template":
            if n.get("template") == "scripts":
                slots = n.get("slots") or []
                base = _chem_raw_from_nodes(slots[0] if len(slots) > 0 else [])
                sub = _chem_raw_from_nodes(slots[1] if len(slots) > 1 else [])
                sup = _chem_raw_from_nodes(slots[2] if len(slots) > 2 else [])
                out += base + (f"_{sub}" if sub else "") + (f"^{{{sup}}}" if sup else "")
            elif n.get("template") == "arrow":
                out += " -> "
            else:
                flat: List[Any] = []
                for slot in n.get("slots") or []:
                    flat.extend(slot or [])
                out += _chem_raw_from_nodes(flat)
        elif t == "arrow":
            out += " -> "
        elif t in ("row", "math"):
            out += _chem_raw_from_nodes(n.get("children") or [])
    return _re.sub(r"\s+", " ", out).strip()


_DELIM_TO_TOKEN = {
    "(": "lparen", ")": "rparen", "[": "lbracket", "]": "rbracket",
    "⟨": "langle", "⟩": "rangle", "⌊": "lfloor", "⌋": "rfloor", "⌈": "lceil", "⌉": "rceil",
    "|": "bar", "‖": "bar", "{": "lbrace", "}": "rbrace", "\\{": "lbrace", "\\}": "rbrace",
    "\\|": "bar", "\\vert": "bar", "\\lvert": "bar", "\\rvert": "bar", "\\lVert": "bar", "\\rVert": "bar",
    "": None, ".": None,
}


def _open_close_for_fence(left_raw: Any, right_raw: Any) -> Optional[Dict[str, Dict[str, str]]]:
    left = "(" if left_raw is None else str(left_raw)
    right = ")" if right_raw is None else str(right_raw)
    open_type = _DELIM_TO_TOKEN.get(left) if left in _DELIM_TO_TOKEN else None
    close_type = _DELIM_TO_TOKEN.get(right) if right in _DELIM_TO_TOKEN else None
    if open_type == "bar" and close_type == "bar":
        return {"open": {"type": "bar"}, "close": {"type": "bar"}}
    if open_type and close_type:
        return {"open": {"type": open_type}, "close": {"type": close_type}}
    if open_type and not close_type:
        return {"open": {"type": open_type}, "close": {"type": "rbrace" if open_type == "lbrace" else open_type}}
    if not open_type and close_type:
        return {"open": {"type": "lbrace" if close_type == "rbrace" else close_type}, "close": {"type": close_type}}
    return None


def _char_to_token(ch: str, pos: int) -> Optional[Dict[str, Any]]:
    def simple(ttype: str, **extra: Any) -> Dict[str, Any]:
        return {"type": ttype, "pos": pos, "end": pos + 1, **extra}

    if ch == "+":
        return simple("op", value="+")
    if ch in ("-", "−", "–", "—"):
        return simple("op", value="-")
    if ch in ("*", "×", "·", "⋅", "∗", "∙"):
        return simple("op", value="*")
    if ch in ("/", "÷", "∕"):
        return simple("op", value="/")
    if ch == "^":
        return simple("op", value="^")
    if ch == "_":
        return simple("op", value="_")
    if ch == "!":
        return simple("postfix", value="!")
    if ch == "%":
        return simple("postfix", value="%")
    if ch in ("°", "∘"):
        return simple("postfix", value="°")
    if ch == "(":
        return simple("lparen")
    if ch == ")":
        return simple("rparen")
    if ch == "[":
        return simple("lbracket")
    if ch == "]":
        return simple("rbracket")
    if ch == "⟨":
        return simple("langle")
    if ch == "⟩":
        return simple("rangle")
    if ch == "⌊":
        return simple("lfloor")
    if ch == "⌋":
        return simple("rfloor")
    if ch == "⌈":
        return simple("lceil")
    if ch == "⌉":
        return simple("rceil")
    if ch in ("|", "‖"):
        return simple("bar")
    if ch == ",":
        return simple("comma")
    if ch == ";":
        return simple("semicolon")
    if ch == "=":
        return simple("rel", value="=")
    if ch == "<":
        return simple("rel", value="<")
    if ch == ">":
        return simple("rel", value=">")
    if ch == "≤":
        return simple("rel", value="<=")
    if ch == "≥":
        return simple("rel", value=">=")
    if ch == "≠":
        return simple("rel", value="!=")
    if ch == "≈":
        return simple("rel", value="≈")
    if ch == "→":
        return simple("rel", value="->")
    if ch == "√":
        return simple("rootop", index=None)
    if ch == "∛":
        return simple("rootop", index=3)
    if ch == "∜":
        return simple("rootop", index=4)
    if ch == "∑":
        return simple("bigop", op="∑")
    if ch == "∏":
        return simple("bigop", op="∏")
    if ch == "∫":
        return simple("bigop", op="∫")
    if ch == "∂":
        return {"type": "ident", "value": "partial", "raw": "partial", "pos": pos, "end": pos + 1}
    if ch == "∞":
        return {"type": "ident", "value": "inf", "raw": "inf", "pos": pos, "end": pos + 1}
    if ch == "\u2061":
        return None
    return None


def _flatten_node(node: Any, ctx: Dict[str, Any], out: List[Dict[str, Any]]) -> None:
    if node is None:
        return
    if isinstance(node, str):
        for ch in node:
            out.append({"kind": "space"} if ch == " " else {"kind": "char", "ch": ch})
        return
    if isinstance(node, list):
        for i, n in enumerate(node):
            _flatten_node(n, {**ctx, "path": [*ctx["path"], i]}, out)
        return
    if not isinstance(node, dict):
        return
    t = node.get("type")
    if t in ("math", "row"):
        for i, n in enumerate(node.get("children") or []):
            _flatten_node(n, _child_ctx(ctx, "children", i), out)
        return
    if t == "char":
        value = str(node.get("value", ""))
        if node.get("role") == "space" or value == "\u00a0":
            out.append({"kind": "space"})
            return
        for ch in value:
            out.append({"kind": "space"} if ch == " " else {"kind": "char", "ch": ch})
        return
    if t == "text":
        text = str(node.get("text", ""))
        if node.get("role") == "function":
            if text.strip():
                out.append({"kind": "ident", "text": text.strip()})
            return
        for ch in text:
            out.append({"kind": "space"} if ch == " " else {"kind": "char", "ch": ch})
        return
    if t == "space":
        out.append({"kind": "space"})
        return
    if t == "template":
        _flatten_template(node, ctx, out)
        return
    if t == "matrix":
        _flatten_matrix(node, ctx, out)
        return
    if t == "pile":
        _flatten_pile(node, ctx, out)
        return
    if t == "fence":
        _flatten_fence(node, ctx, out)
        return
    if t == "accent":
        slots = node.get("slots") or []
        arg = _parse_editor_nodes(slots[0] if slots else [], _child_ctx(ctx, "slots", 0))
        kind = (node.get("props") or {}).get("kind") or node.get("kind") or "hat"
        out.append({"kind": "token", "token": {"type": "ir", "node": {"type": "accent", "kind": kind, "arg": arg}}})
        return
    if t == "overunder":
        slots = node.get("slots") or []
        body = _parse_editor_nodes(slots[0] if slots else [], _child_ctx(ctx, "slots", 0))
        annotation = (_parse_editor_nodes(slots[1], _child_ctx(ctx, "slots", 1))
                      if len(slots) > 1 and (slots[1] or []) else None)
        kind = (node.get("props") or {}).get("kind") or node.get("kind") or "overline"
        out.append({"kind": "token", "token": {"type": "ir", "node": {"type": "overunder", "kind": kind, "body": body, "annotation": annotation}}})
        return
    if t == "arrow":
        out.append({"kind": "token", "token": {"type": "rel", "value": "->"}})
        return
    if t in ("box", "strike"):
        slots = node.get("slots") or []
        for n in (slots[0] if slots else []):
            _flatten_node(n, _child_ctx(ctx, "slots", 0), out)
        return
    if t in ("chem-structure", "orbital", "lewis"):
        raise _adapter_error("unsupported_node", f'Node "{t}" cannot be used as a calculator expression', ctx)
    raise _adapter_error("unsupported_node", f'Unknown editor node type "{t}"', ctx)


def _flatten_fence(node: Dict[str, Any], ctx: Dict[str, Any], out: List[Dict[str, Any]]) -> None:
    slots = node.get("slots") or []
    props = node.get("props") or {}
    delims = _open_close_for_fence(props.get("left"), props.get("right"))
    if not delims:
        for i, slot in enumerate(slots):
            if i > 0:
                out.append({"kind": "token", "token": {"type": "bar"}})
            _flatten_nodes_into(slot or [], _child_ctx(ctx, "slots", i), out)
        return
    out.append({"kind": "token", "token": dict(delims["open"])})
    for i, slot in enumerate(slots):
        if i > 0:
            out.append({"kind": "token", "token": {"type": "bar"}})
        _flatten_nodes_into(slot or [], _child_ctx(ctx, "slots", i), out)
    out.append({"kind": "token", "token": dict(delims["close"])})


def _flatten_nodes_into(nodes: Optional[Iterable[Any]], ctx: Dict[str, Any], out: List[Dict[str, Any]]) -> None:
    for i, n in enumerate(nodes or []):
        _flatten_node(n, _child_ctx(ctx, "slots", i), out)


def _flatten_matrix(node: Dict[str, Any], ctx: Dict[str, Any], out: List[Dict[str, Any]]) -> None:
    props = node.get("props") or {}
    env = props.get("env")
    align_like = env in ("aligned", "alignedat", "split", "gathered")
    rows: List[List[Dict[str, Any]]] = []
    for r, row in enumerate(node.get("rows") or []):
        raw_cells = row.get("cells") if isinstance(row, dict) else row
        cell_nodes_list = [cell if isinstance(cell, list) else [] for cell in (raw_cells or [])]
        if align_like and len(cell_nodes_list) > 1:
            merged: List[List[Any]] = []
            for cell in cell_nodes_list:
                clean = _strip_spaces(cell)
                first = clean[0] if clean else None
                first_text = first.get("value") if first and first.get("type") == "char" else (
                    first.get("text") if first and first.get("type") == "text" else None)
                if merged and first_text and first_text in "=<>≤≥≠≈":
                    merged[-1] = [*merged[-1], *cell]
                else:
                    merged.append(cell)
            cell_nodes_list = merged
        rows.append([
            _parse_editor_nodes(cell_nodes, {**ctx, "path": [*ctx["path"], "rows", r, "cells", c]})
            for c, cell_nodes in enumerate(cell_nodes_list)
        ])
    fence = props.get("fence") or "paren"
    out.append({"kind": "token", "token": {"type": "ir", "node": {"type": "matrix", "fence": fence, "rows": rows}}})


def _flatten_pile(node: Dict[str, Any], ctx: Dict[str, Any], out: List[Dict[str, Any]]) -> None:
    rows = [
        _parse_editor_nodes(row if isinstance(row, list) else [], {**ctx, "path": [*ctx["path"], "rows", r]})
        for r, row in enumerate(node.get("rows") or [])
    ]
    if len(rows) == 1:
        out.append({"kind": "token", "token": {"type": "ir", "node": rows[0]}})
    else:
        out.append({"kind": "token", "token": {"type": "ir", "node": {"type": "list", "items": rows}}})


def _flatten_template(node: Dict[str, Any], ctx: Dict[str, Any], out: List[Dict[str, Any]]) -> None:
    t = node.get("template")
    slots = node.get("slots") or []
    props = node.get("props") or {}

    def slot_ctx(i: int) -> Dict[str, Any]:
        return {**ctx, "path": [*ctx["path"], "slots", i]}

    def slot_nodes(i: int) -> List[Dict[str, Any]]:
        return slots[i] if i < len(slots) else []

    def slot_ir(i: int) -> Dict[str, Any]:
        return _parse_editor_nodes(slot_nodes(i), slot_ctx(i))

    def slot_tokens(i: int) -> List[Dict[str, Any]]:
        return _editor_nodes_to_tokens(slot_nodes(i), slot_ctx(i))

    if t == "frac":
        deriv = _match_derivative_ast(node)
        if deriv:
            token: Dict[str, Any] = {"type": "derivop", "variable": deriv["variable"]}
            token["orderTokens"] = _editor_nodes_to_tokens(deriv["orderNodes"], slot_ctx(0)) if deriv["orderNodes"] else None
            token["bodyTokens"] = _editor_nodes_to_tokens(deriv["bodyNodes"], slot_ctx(0)) if deriv["bodyNodes"] else None
            out.append({"kind": "token", "token": token})
            return
        num_node = slot_ir(0)
        den_node = slot_ir(1)
        out.append({"kind": "token", "token": {"type": "ir", "node": {"type": "op", "op": "/", "args": [num_node, den_node]}}})
        return
    if t == "root":
        radicand = slot_ir(0)
        has_index = bool(props.get("index")) and len(slot_nodes(1)) > 0
        index = slot_ir(1) if has_index else None
        out.append({"kind": "token", "token": {"type": "ir", "node": {"type": "root", "index": index, "radicand": radicand}}})
        return
    if t == "scripts":
        base = slot_nodes(0)
        sub = slot_nodes(1)
        sup = slot_nodes(2)
        fn_name = _function_name_of_nodes(base)
        if fn_name == "lim" and _strip_spaces(sub):
            out.append({"kind": "token", "token": {"type": "bigop", "op": "lim", "subTokens": slot_tokens(1),
                                                   "supTokens": slot_tokens(2) if _strip_spaces(sup) else None}})
            return
        if _is_degree_mark(sup) and not _strip_spaces(sub):
            _flatten_nodes_into(base, slot_ctx(0), out)
            out.append({"kind": "token", "token": {"type": "postfix", "value": "°"}})
            return
        if fn_name and _strip_spaces(sup) and not _strip_spaces(sub):
            out.append({"kind": "token", "token": {"type": "funcpow", "name": fn_name, "expTokens": slot_tokens(2)}})
            return
        if fn_name == "log" and _strip_spaces(sub) and not _strip_spaces(sup):
            out.append({"kind": "token", "token": {"type": "funcsub", "name": "log", "subTokens": slot_tokens(1)}})
            return
        if fn_name and _strip_spaces(sub) and not _strip_spaces(sup):
            raise _adapter_error("unsupported_notation", f"Function {fn_name} with a subscript is not supported; write {fn_name}(x, …)", ctx)
        close_base = _strip_spaces(base)
        close_text = None
        if len(close_base) == 1:
            cb = close_base[0]
            close_text = cb.get("value") if cb.get("type") == "char" else (cb.get("text") if cb.get("type") == "text" else None)
        if close_text in (")", "]", "⟩", "⌋", "⌉"):
            close_type = {")": "rparen", "]": "rbracket", "⟩": "rangle", "⌋": "rfloor", "⌉": "rceil"}[close_text]
            out.append({"kind": "token", "token": {"type": close_type}})
            if _strip_spaces(sub):
                out.append({"kind": "token", "token": {"type": "op", "value": "_"}})
                out.append({"kind": "token", "token": {"type": "group", "tokens": _editor_nodes_to_tokens(sub, slot_ctx(1))}})
            if _strip_spaces(sup):
                out.append({"kind": "token", "token": {"type": "op", "value": "^"}})
                out.append({"kind": "token", "token": {"type": "group", "tokens": _editor_nodes_to_tokens(sup, slot_ctx(2))}})
            return
        base_ir = _parse_editor_nodes(base, slot_ctx(0))
        sub_ir = slot_ir(1) if _strip_spaces(sub) else None
        sup_ir = slot_ir(2) if _strip_spaces(sup) else None
        if sub_ir and sub_ir.get("type") == "list":
            sub_ir = {"type": "vector", "items": sub_ir["items"]}
        if sub_ir and sup_ir:
            node2 = {"type": "op", "op": "^", "args": [{"type": "sub", "base": base_ir, "sub": sub_ir}, sup_ir]}
        elif sup_ir:
            node2 = {"type": "op", "op": "^", "args": [base_ir, sup_ir]}
        elif sub_ir:
            node2 = {"type": "sub", "base": base_ir, "sub": sub_ir}
        else:
            node2 = base_ir
        out.append({"kind": "token", "token": {"type": "ir", "node": node2}})
        return
    if t == "nary":
        _flatten_nary(node, ctx, out)
        return
    if t == "fence":
        _flatten_fence(node, ctx, out)
        return
    if t == "accent":
        arg = slot_ir(0)
        kind = props.get("kind") or node.get("kind") or "hat"
        out.append({"kind": "token", "token": {"type": "ir", "node": {"type": "accent", "kind": kind, "arg": arg}}})
        return
    if t == "overunder":
        body = slot_ir(0)
        annotation = slot_ir(1) if _strip_spaces(slot_nodes(1)) else None
        kind = props.get("kind") or node.get("kind") or "overline"
        out.append({"kind": "token", "token": {"type": "ir", "node": {"type": "overunder", "kind": kind, "body": body, "annotation": annotation}}})
        return
    if t == "arrow":
        out.append({"kind": "token", "token": {"type": "rel", "value": "->"}})
        return
    if t in ("box", "strike"):
        _flatten_nodes_into(slot_nodes(0), slot_ctx(0), out)
        return
    if t == "mixed":
        whole = slot_ir(0)
        num_node = slot_ir(1)
        den = slot_ir(2)
        out.append({"kind": "token", "token": {"type": "ir", "node": {"type": "op", "op": "+", "args": [whole, {"type": "op", "op": "/", "args": [num_node, den]}]}}})
        return
    if t == "binom":
        n = slot_ir(0)
        k = slot_ir(1)
        out.append({"kind": "token", "token": {"type": "ir", "node": {"type": "call", "name": "nCr", "args": [n, k]}}})
        return
    if t == "longdiv":
        dividend = slot_ir(0)
        divisor = slot_ir(1)
        out.append({"kind": "token", "token": {"type": "ir", "node": {"type": "op", "op": "/", "args": [dividend, divisor]}}})
        return
    if t in ("chem-equation", "chem-formula"):
        raw = (str(props.get("source")).strip() if props.get("source") else "") or _chem_raw_from_nodes(slot_nodes(0))
        if not raw:
            raise _adapter_error("empty_node", "Chemistry expression is empty", ctx)
        out.append({"kind": "token", "token": {"type": "ir", "node": {"type": "chem", "raw": raw}}})
        return
    if t == "phantom":
        return
    raise _adapter_error("unsupported_node", f'Template "{t}" cannot be converted to a calculator expression', ctx)


def _extract_limit_ast(sub_nodes: Any, ctx: Dict[str, Any]) -> Dict[str, Any]:
    nodes = _strip_spaces(sub_nodes)
    direction = "both"
    if nodes:
        last = nodes[-1]
        if (last.get("type") == "template" and last.get("template") == "scripts"
                and _strip_spaces((last.get("slots") or [None, None, []])[2] if len(last.get("slots") or []) > 2 else [])
                and not _strip_spaces((last.get("slots") or [None, []])[1] if len(last.get("slots") or []) > 1 else [])):
            slots = last.get("slots") or []
            sup_text = _plain_text_of(slots[2] if len(slots) > 2 else []).strip()
            if sup_text in ("+", "−", "-"):
                direction = "right" if sup_text == "+" else "left"
                nodes = [*nodes[:-1], *(slots[0] if slots else [])]
        else:
            s = last.get("value") if last.get("type") == "char" else (last.get("text") if last.get("type") == "text" else "")
            if s in ("+", "−", "-"):
                direction = "right" if s == "+" else "left"
                nodes = nodes[:-1]
    if not nodes:
        raise _adapter_error("invalid_limit", "Limit subscript is empty", ctx)
    try:
        rel = _parse_editor_nodes(nodes, {**ctx, "path": [*ctx["path"], "sub"]})
    except CalcError:
        raise _adapter_error("invalid_limit", "Limit subscript must have the form x → a", ctx) from None
    if not rel or rel.get("type") != "relation" or rel.get("op") != "->" or rel["left"].get("type") != "sym":
        raise _adapter_error("invalid_limit", "Limit subscript must have the form x → a", ctx)
    return {"variable": rel["left"]["name"], "target": rel["right"], "direction": direction}


def _flatten_nary(node: Dict[str, Any], ctx: Dict[str, Any], out: List[Dict[str, Any]]) -> None:
    props = node.get("props") or {}
    op_char = props.get("op") or "∑"
    slots = node.get("slots") or []
    body_nodes = slots[0] if len(slots) > 0 else []
    sub_nodes = slots[1] if len(slots) > 1 else []
    sup_nodes = slots[2] if len(slots) > 2 else []
    sub_ctx = {**ctx, "path": [*ctx["path"], "slots", 1]}
    sup_ctx = {**ctx, "path": [*ctx["path"], "slots", 2]}
    body_ctx = {**ctx, "path": [*ctx["path"], "slots", 0]}
    if op_char == "∫" or props.get("integral"):
        trimmed = _strip_trailing_spaces(body_nodes)
        variable = None
        integrand_nodes = body_nodes
        n = len(trimmed)
        if n >= 1:
            last = trimmed[-1]
            s = last.get("value") if last.get("type") == "char" else (last.get("text") if last.get("type") == "text" else None)
            if s and len(s) == 2 and s[0] == "d" and s[1].isalpha():
                variable = canonical_symbol_name(s[1])
                integrand_nodes = trimmed[:n - 1]
            elif n >= 2:
                prev = trimmed[-2]
                ps = prev.get("value") if prev.get("type") == "char" else (prev.get("text") if prev.get("type") == "text" else None)
                vs = _single_letter_var_node(last)
                if ps == "d" and vs:
                    variable = vs
                    integrand_nodes = trimmed[:n - 2]
        integrand = _parse_editor_nodes(integrand_nodes, body_ctx) if integrand_nodes else {"type": "num", "value": "1"}
        lower = _parse_editor_nodes(sub_nodes, sub_ctx) if _strip_spaces(sub_nodes) else None
        upper = _parse_editor_nodes(sup_nodes, sup_ctx) if _strip_spaces(sup_nodes) else None
        out.append({"kind": "token", "token": {"type": "ir", "node": {
            "type": "integral", "lower": lower, "upper": upper, "variable": variable, "integrand": integrand}}})
        return
    if op_char in ("∑", "∏", "sum", "prod"):
        lower = _parse_editor_nodes(sub_nodes, sub_ctx) if _strip_spaces(sub_nodes) else None
        upper = _parse_editor_nodes(sup_nodes, sup_ctx) if _strip_spaces(sup_nodes) else None
        body = _parse_editor_nodes(body_nodes, body_ctx)
        out.append({"kind": "token", "token": {"type": "ir", "node": {
            "type": "sum" if op_char in ("∑", "sum") else "product",
            "lower": lower, "upper": upper, "variable": None, "body": body}}})
        return
    if op_char == "lim":
        spec = _extract_limit_ast(sub_nodes, sub_ctx)
        body = _parse_editor_nodes(body_nodes, body_ctx)
        out.append({"kind": "token", "token": {"type": "ir", "node": {
            "type": "limit", "variable": spec["variable"], "target": spec["target"],
            "direction": spec["direction"], "body": body}}})
        return
    raise _adapter_error("unsupported_node", f'Operator "{op_char}" is not supported by the calculator input adapter', ctx)


def _scan_items(items: List[Dict[str, Any]], ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    tokens: List[Dict[str, Any]] = []
    ident_buf = ""
    ident_start = 0
    num_buf = ""
    num_start = 0
    offset = 0

    def flush_ident() -> None:
        nonlocal ident_buf
        if ident_buf:
            tokens.append({"type": "ident", "value": ident_buf, "raw": ident_buf, "pos": ident_start, "end": offset})
            ident_buf = ""

    def flush_num() -> None:
        nonlocal num_buf
        if num_buf:
            try:
                value = canonicalize_decimal(num_buf)
            except CalcError:
                raise _adapter_error("invalid_number", f'Invalid number "{num_buf}"', ctx) from None
            tokens.append({"type": "num", "value": value, "raw": num_buf, "pos": num_start, "end": offset})
            num_buf = ""

    def flush_all() -> None:
        flush_ident()
        flush_num()

    idx = 0
    while idx < len(items):
        item = items[idx]
        kind = item.get("kind")
        if kind == "space":
            flush_all()
            offset += 1
            idx += 1
            continue
        if kind == "token":
            flush_all()
            tok = dict(item["token"])
            tok["pos"] = offset
            tok["end"] = offset + 1
            tokens.append(tok)
            offset += 1
            idx += 1
            continue
        if kind == "ident":
            flush_all()
            text = item["text"]
            tokens.append({"type": "ident", "value": text, "raw": text, "pos": offset, "end": offset + len(text)})
            offset += len(text)
            idx += 1
            continue
        ch = item["ch"]
        pos = offset
        offset += 1
        if ch.isalpha():
            if num_buf == "0" and ch in "xXbBoO":
                kind_ch = ch.lower()
                base = 16 if kind_ch == "x" else (2 if kind_ch == "b" else 8)
                valid = (lambda c: c in "0123456789abcdefABCDEF") if base == 16 else (
                    (lambda c: c in "01") if base == 2 else (lambda c: c in "01234567"))
                k = idx + 1
                digits = ""
                while k < len(items) and items[k].get("kind") == "char" and valid(items[k]["ch"]):
                    digits += items[k]["ch"]
                    k += 1
                if digits:
                    raw = num_buf + ch + digits
                    value = str(int(f"0{kind_ch}{digits}", 0))
                    num_buf = ""
                    flush_ident()
                    tokens.append({"type": "num", "value": value, "raw": raw, "pos": num_start, "end": offset + len(digits)})
                    offset += len(digits)
                    idx = k
                    continue
            flush_num()
            if not ident_buf:
                ident_start = pos
            ident_buf += ch
            idx += 1
            continue
        if _is_ascii_digit(ch):
            if ident_buf:
                k = idx + 1
                digits = ch
                while k < len(items) and items[k].get("kind") == "char" and _is_ascii_digit(items[k]["ch"]):
                    digits += items[k]["ch"]
                    k += 1
                if (ident_buf + digits).lower() in FUNCTION_LOOKUP:
                    ident_buf += digits
                    offset += len(digits) - 1
                    idx = k
                    continue
            flush_ident()
            if not num_buf:
                num_start = pos
            num_buf += ch
            idx += 1
            continue
        if ch == ".":
            nxt = items[idx + 1] if idx + 1 < len(items) else None
            next_is_digit = bool(nxt and nxt.get("kind") == "char" and _is_ascii_digit(nxt["ch"]))
            if num_buf:
                num_buf += "."
                idx += 1
                continue
            flush_ident()
            if next_is_digit:
                num_start = pos
                num_buf = "."
                idx += 1
                continue
            raise _adapter_error("unexpected_character", 'Unexpected "."', ctx)
        flush_all()
        if ch in ("…", "⋯", "⋮", "⋱"):
            raise _adapter_error("unsupported_token", f'Ellipsis "{ch}" is not supported in calculator expressions', ctx)
        tok = _char_to_token(ch, pos)
        if tok is None:
            raise _adapter_error("unexpected_character", f'Unexpected character "{ch}"', ctx)
        tokens.append(tok)
        idx += 1
    flush_all()
    return tokens


def _clean_parse_message(message: Any) -> str:
    import re as _re
    return _re.sub(r" at (?:line \d+, column \d+|position \d+)$", "", str(message or "Invalid expression"))


def _editor_nodes_to_tokens(nodes: Optional[Iterable[Any]], ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for i, n in enumerate(nodes or []):
        _flatten_node(n, _child_ctx(ctx, "nodes", i), items)
    return _scan_items(items, ctx)


def _parse_editor_nodes(nodes: Optional[Iterable[Any]], ctx: Dict[str, Any]) -> Dict[str, Any]:
    tokens = _editor_nodes_to_tokens(nodes, ctx)
    if not tokens:
        raise _adapter_error("empty_input", "Expected an expression", ctx)
    opts = dict(ctx.get("opts") or {})
    opts["source"] = None
    try:
        return parse_tokens(tokens, opts)
    except CalcInputError as err:
        raise _adapter_error(err.code or "invalid_expression", _clean_parse_message(err.message), ctx) from None


def from_editor_ast(value: Any, opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    ctx = {"opts": dict(opts or {}), "path": []}
    if isinstance(value, str):
        raise _adapter_error("invalid_editor_ast", "from_editor_ast expects an editor AST object, not a string", ctx)
    if isinstance(value, list):
        nodes = value
    elif isinstance(value, dict) and value.get("type") == "math":
        nodes = value.get("children") or []
    elif isinstance(value, dict) and value.get("type") == "row":
        nodes = value.get("children") or []
    elif isinstance(value, dict) and value.get("type"):
        nodes = [value]
    else:
        raise _adapter_error("invalid_editor_ast", "Expected an editor AST node, array or document", ctx)
    tokens = _editor_nodes_to_tokens(nodes, ctx)
    if not tokens:
        raise _adapter_error("empty_input", "The equation is empty", ctx)
    parse_opts = dict(opts or {})
    parse_opts["source"] = None
    try:
        return parse_tokens(tokens, parse_opts)
    except CalcInputError as err:
        raise _adapter_error(err.code or "invalid_expression", _clean_parse_message(err.message), ctx) from None


# ---------------------------------------------------------------------------
# IR -> editor AST
# ---------------------------------------------------------------------------

def _mk_char(value: str, role: Optional[str] = None) -> Dict[str, Any]:
    return {"type": "char", "value": value, "role": role or role_for_char(value)}


def _mk_chars(text: str) -> List[Dict[str, Any]]:
    return [_mk_char(c) for c in str(text)]


def _mk_text(text: str, role: str = "function") -> Dict[str, Any]:
    return {"type": "text", "text": str(text), "role": role}


def _mk_space() -> Dict[str, Any]:
    return {"type": "space", "width": "thin"}


def _mk_fence(left: str, right: str, body: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"type": "template", "template": "fence", "slots": [body], "props": {"left": left, "right": right}}


def _mk_frac(num_nodes: List[Dict[str, Any]], den_nodes: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"type": "template", "template": "frac", "slots": [num_nodes, den_nodes], "props": {"variant": "bar"}}


def _mk_root(rad: List[Dict[str, Any]], index: Optional[List[Dict[str, Any]]]) -> Dict[str, Any]:
    return {"type": "template", "template": "root",
            "slots": [rad, index] if index else [rad], "props": {"index": bool(index)}}


def _mk_scripts(base: List[Dict[str, Any]], sub: Optional[List[Dict[str, Any]]],
                sup: Optional[List[Dict[str, Any]]]) -> Dict[str, Any]:
    sub = sub or []
    sup = sup or []
    return {"type": "template", "template": "scripts", "slots": [base or [], sub, sup],
            "props": {"hasSub": bool(sub), "hasSup": bool(sup)}}


def _mk_matrix(rows: List[List[List[Dict[str, Any]]]], fence: str) -> Dict[str, Any]:
    f = fence or "paren"
    if f == "braceLeft":
        props = {"align": "l", "fence": f, "env": "cases"}
    else:
        props = {"align": "c", "fence": f}
    return {"type": "matrix", "rows": [{"cells": cells} for cells in rows], "props": props}


def _mk_nary(op_char: str, body: List[Dict[str, Any]], sub: Optional[List[Dict[str, Any]]],
             sup: Optional[List[Dict[str, Any]]], **props: Any) -> Dict[str, Any]:
    merged = {"op": op_char, "limits": "auto", "integral": op_char == "∫"}
    merged.update(props)
    return {"type": "template", "template": "nary",
            "slots": [body or [], sub or [], sup or [], [], []], "props": merged}


def _mk_accent(kind: str, body: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"type": "template", "template": "accent", "slots": [body], "props": {"kind": kind}}


def _mk_overunder(kind: str, body: List[Dict[str, Any]], annotation: Optional[List[Dict[str, Any]]]) -> Dict[str, Any]:
    return {"type": "template", "template": "overunder",
            "slots": [body, annotation] if annotation else [body], "props": {"kind": kind}}


def _mk_chem(raw: str, kind: str) -> Dict[str, Any]:
    return {"type": "template", "template": "chem-formula" if kind == "formula" else "chem-equation",
            "slots": [[{"type": "text", "text": raw, "role": "chem"}]], "props": {"source": raw}}


_RELATION_CHARS = {"=": "=", "<": "<", ">": ">", "<=": "≤", ">=": "≥", "!=": "≠", "≈": "≈", "->": "→"}


def _symbol_display_nodes(name: str) -> List[Dict[str, Any]]:
    if name in NAME_TO_GREEK:
        return [_mk_char(NAME_TO_GREEK[name], "variable")]
    if name == "inf":
        return [_mk_char("∞", "symbol")]
    chars = list(str(name))
    if len(chars) == 1:
        return [_mk_char(chars[0], "variable" if chars[0].isalpha() else role_for_char(chars[0]))]
    return [_mk_char(c, "variable" if c.isalpha() else role_for_char(c)) for c in chars]


def _join_with_comma(arrays: List[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for i, arr in enumerate(arrays):
        if i > 0:
            out.append(_mk_char(",", "punctuation"))
        out.extend(arr)
    return out


def _call_parens(args: List[Dict[str, Any]], opts: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [_mk_fence("(", ")", _join_with_comma([_render_node(a, opts) for a in args]))]


def _is_close_paren_template(node: Any) -> bool:
    return bool(node and node.get("type") == "template" and node.get("template") == "fence"
                and (node.get("props") or {}).get("right") in (")", "]", "⟩"))


def _is_open_paren_template(node: Any) -> bool:
    return bool(node and node.get("type") == "template" and node.get("template") == "fence"
                and (node.get("props") or {}).get("left") == "(")


def _starts_with_negative(parts: List[Dict[str, Any]]) -> bool:
    if not parts:
        return False
    first = parts[0]
    return first.get("type") == "char" and first.get("value") in ("−", "-")


def _can_juxtapose(a: Dict[str, Any], b: Dict[str, Any], left_parts: List[Dict[str, Any]],
                   right_parts: List[Dict[str, Any]], opts: Dict[str, Any]) -> bool:
    if not left_parts or not right_parts:
        return False
    first = right_parts[0]
    if _starts_with_negative(right_parts):
        return False
    right_starts_primary = False
    ftype = first.get("type")
    if ftype == "char":
        right_starts_primary = first.get("value", "").isalpha()
    elif ftype in ("text", "matrix"):
        right_starts_primary = True
    elif ftype == "template":
        right_starts_primary = first.get("template") in ("fence", "root", "frac", "scripts", "accent")
    if not right_starts_primary:
        return False
    if a.get("type") == "num" and not a["value"].startswith("-"):
        return True
    last = left_parts[-1]
    if _is_close_paren_template(last):
        return True
    if last.get("type") == "char" and last.get("value") in (")", "]", "⟩"):
        return True
    if (a.get("type") == "sym" and len(a["name"]) == 1 and a["name"] not in "fghFGH"
            and _is_open_paren_template(first)):
        user_fns = {str(f) for f in (opts.get("functions") or [])}
        if a["name"] not in user_fns:
            return True
    return False


_CALCULUS_TYPES = {"integral", "sum", "product", "limit", "derivative"}


def _render_with_prec(node: Dict[str, Any], min_prec: int, opts: Dict[str, Any]) -> List[Dict[str, Any]]:
    parts = _render_node(node, opts)
    if precedence_of(node) < min_prec or (min_prec > 0 and node["type"] in _CALCULUS_TYPES):
        return [_mk_fence("(", ")", parts)]
    return parts


def _render_call(node: Dict[str, Any], opts: Dict[str, Any]) -> List[Dict[str, Any]]:
    name = node["name"]
    if name == "abs" and len(node["args"]) == 1:
        body = _render_node(node["args"][0], opts)
        first = body[0] if body else None
        starts_with_bar = bool(first and first.get("type") == "template" and first.get("template") == "fence"
                              and (first.get("props") or {}).get("left") == "|")
        if not starts_with_bar:
            return [_mk_fence("|", "|", body)]
        return [_mk_text("abs", "function"), *_call_parens(node["args"], opts)]
    inverse = next(((base, inv) for base, inv in INVERSE_FUNCTIONS.items() if inv == name), None)
    if inverse and len(node["args"]) == 1:
        script = _mk_scripts([_mk_text(inverse[0], "function")], [], [_mk_char("−", "operator"), _mk_char("1", "number")])
        return [script, *_call_parens(node["args"], opts)]
    return [_mk_text(name, "function"), *_call_parens(node["args"], opts)]


def _is_atomic_rendered(parts: List[Dict[str, Any]]) -> bool:
    if not parts or len(parts) != 1:
        return False
    p = parts[0]
    ptype = p.get("type")
    if ptype == "char":
        return True
    if ptype == "template":
        return p.get("template") in ("fence", "root", "frac", "scripts", "accent")
    if ptype in ("matrix", "space"):
        return True
    return False


def _render_script_base(base_node: Dict[str, Any], opts: Dict[str, Any]) -> List[Dict[str, Any]]:
    parts = _render_with_prec(base_node, 6, opts)
    return parts if _is_atomic_rendered(parts) else [_mk_fence("(", ")", parts)]


def _render_node(input_node: Any, opts: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    opts = opts or {}
    node = canonicalize(input_node)
    t = node["type"]
    if t == "num":
        if node["value"].startswith("-"):
            return [_mk_char("−", "operator"), *_mk_chars(node["value"][1:])]
        return _mk_chars(node["value"])
    if t == "sym":
        return _symbol_display_nodes(node["name"])
    if t == "neg":
        return [_mk_char("−", "operator"), *_render_with_prec(node["arg"], 5, opts)]
    if t == "op":
        a, b = node["args"]
        if node["op"] == "/":
            return [_mk_frac(_render_node(a, opts), _render_node(b, opts))]
        if node["op"] == "^":
            if a.get("type") == "sub":
                return [_mk_scripts(_render_script_base(a["base"], opts), _render_node(a["sub"], opts), _render_node(b, opts))]
            if (a.get("type") == "call" and a["name"] != "abs" and len(a["args"]) == 1
                    and a["name"].lower() in FUNCTION_LOOKUP):
                script = _mk_scripts([_mk_text(a["name"], "function")], [], _render_node(b, opts))
                return [script, *_call_parens(a["args"], opts)]
            if a.get("type") == "call":
                return [_mk_scripts([_mk_fence("(", ")", _render_node(a, opts))], [], _render_node(b, opts))]
            return [_mk_scripts(_render_script_base(a, opts), [], _render_with_prec(b, 5, opts))]
        if node["op"] == "mod":
            return [_mk_text("mod", "function"), *_call_parens([a, b], opts)]
        is_add = node["op"] in ("+", "-")
        left = _render_with_prec(a, 2 if is_add else 3, opts)
        right = _render_with_prec(b, 3 if is_add else 4, opts)
        if node["op"] == "+":
            return [*left, _mk_char("+", "operator"), *right]
        if node["op"] == "-":
            return [*left, _mk_char("−", "operator"), *right]
        if _can_juxtapose(a, b, left, right, opts):
            return [*left, *right]
        return [*left, _mk_char("×", "operator"), *right]
    if t == "factorial":
        return [*_render_with_prec(node["arg"], 6, opts), _mk_char("!", "symbol")]
    if t == "percent":
        return [*_render_with_prec(node["arg"], 6, opts), _mk_char("%", "symbol")]
    if t == "degree":
        return [*_render_with_prec(node["arg"], 6, opts), _mk_char("°", "symbol")]
    if t == "call":
        return _render_call(node, opts)
    if t == "root":
        return [_mk_root(_render_node(node["radicand"], opts), _render_node(node["index"], opts) if node.get("index") is not None else None)]
    if t == "sub":
        return [_mk_scripts(_render_script_base(node["base"], opts), _render_node(node["sub"], opts), [])]
    if t == "matrix":
        return [_mk_matrix([[_render_node(cell, opts) for cell in row] for row in node["rows"]], node["fence"])]
    if t == "vector":
        return [_mk_fence("⟨", "⟩", _join_with_comma([_render_node(item, opts) for item in node["items"]]))]
    if t == "list":
        return _join_with_comma([_render_node(item, opts) for item in node["items"]])
    if t == "relation":
        op_char = _RELATION_CHARS.get(node["op"], node["op"])
        return [*_render_with_prec(node["left"], 2, opts), _mk_char(op_char, "relation"), *_render_with_prec(node["right"], 2, opts)]
    if t == "solution":
        var_nodes = _symbol_display_nodes(node["variable"])
        if opts.get("repeatVariable"):
            out: List[Dict[str, Any]] = []
            for i, value in enumerate(node["values"]):
                if i > 0:
                    out.append(_mk_char(",", "punctuation"))
                out.extend(var_nodes)
                out.append(_mk_char("=", "relation"))
                out.extend(_render_with_prec(value, 2, opts))
            return out
        out = [*var_nodes, _mk_char("=", "relation")]
        for i, value in enumerate(node["values"]):
            if i > 0:
                out.append(_mk_char(",", "punctuation"))
            out.extend(_render_with_prec(value, 2, opts))
        return out
    if t == "integral":
        body = _render_node(node["integrand"], opts)
        if node.get("variable"):
            body = [*body, _mk_space(), _mk_char("d", "variable"), *_symbol_display_nodes(node["variable"])]
        return [_mk_nary("∫", body,
                         _render_node(node["lower"], opts) if node.get("lower") is not None else [],
                         _render_node(node["upper"], opts) if node.get("upper") is not None else [],
                         limits="scripts", integral=True)]
    if t in ("sum", "product"):
        if node.get("variable") and node.get("lower") is not None:
            sub = [*_symbol_display_nodes(node["variable"]), _mk_char("=", "relation"), *_render_node(node["lower"], opts)]
        elif node.get("lower") is not None:
            sub = _render_node(node["lower"], opts)
        else:
            sub = []
        sup = _render_node(node["upper"], opts) if node.get("upper") is not None else []
        return [_mk_nary("∑" if t == "sum" else "∏", _render_node(node["body"], opts), sub, sup)]
    if t == "limit":
        target_nodes = _render_node(node["target"], opts)
        if node["direction"] in ("right", "left"):
            sign = "+" if node["direction"] == "right" else "−"
            base = target_nodes if _is_atomic_rendered(target_nodes) else [_mk_fence("(", ")", target_nodes)]
            target_nodes = [_mk_scripts(base, [], [_mk_char(sign, "operator")])]
        sub = [*_symbol_display_nodes(node["variable"]), _mk_char("→", "relation"), *target_nodes]
        return [_mk_nary("lim", _render_node(node["body"], opts), sub, [], limits="abovebelow", operatorText=True)]
    if t == "derivative":
        order_is_one = node["order"].get("type") == "num" and node["order"].get("value") == "1"
        num_nodes = ([_mk_char("d", "variable")] if order_is_one
                     else [_mk_scripts([_mk_char("d", "variable")], [], _render_node(node["order"], opts))])
        var_nodes = _symbol_display_nodes(node["variable"])
        den_nodes = ([_mk_char("d", "variable"), *var_nodes] if order_is_one
                     else [_mk_char("d", "variable"), _mk_scripts(var_nodes, [], _render_node(node["order"], opts))])
        frac = _mk_frac(num_nodes, den_nodes)
        body = _render_with_prec(node["body"], 3, opts)
        return [frac, *body]
    if t == "accent":
        return [_mk_accent(node["kind"], _render_node(node["arg"], opts))]
    if t == "overunder":
        return [_mk_overunder(node["kind"], _render_node(node["body"], opts),
                              _render_node(node["annotation"], opts) if node.get("annotation") is not None else None)]
    if t == "chem":
        renderer = opts.get("chemRenderer") or opts.get("chem_renderer")
        if callable(renderer):
            rendered = renderer(node["raw"], node["kind"])
            if isinstance(rendered, list):
                return [{"type": "template",
                         "template": "chem-formula" if node["kind"] == "formula" else "chem-equation",
                         "slots": [rendered], "props": {"source": node["raw"]}}]
        return [_mk_chem(node["raw"], node["kind"])]
    raise CalcAdapterError("unsupported_node", f'Cannot render IR node type "{t}" to the editor')


def to_editor_nodes(ir: Any, opts: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    return _render_node(ir, opts or {})


def to_editor_ast(ir: Any, opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    options = opts or {}
    nodes = to_editor_nodes(ir, options)
    return {"version": 1, "type": "math", "style": "inline" if options.get("style") == "inline" else "display", "children": nodes}


# ---------------------------------------------------------------------------
# Result coercion and insertion helpers
# ---------------------------------------------------------------------------

def coerce_to_ir(value: Any, opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if value is None:
        raise CalcAdapterError("invalid_result", "No result to convert")
    if isinstance(value, bool):
        raise CalcAdapterError("invalid_result", "Unsupported calculator result shape")
    if isinstance(value, (int, float)):
        return canonicalize({"type": "num", "value": canonicalize_decimal(value)})
    if isinstance(value, str):
        return parse_calculator_input(value, opts)
    if isinstance(value, list):
        items = [coerce_to_ir(v, opts) for v in value]
        return canonicalize({"type": "list", "items": items})
    if isinstance(value, dict):
        if isinstance(value.get("type"), str):
            return canonicalize(value)
        for key in ("ir", "exact", "latex", "text", "value", "decimal"):
            if value.get(key) is not None:
                return coerce_to_ir(value[key], opts)
    raise CalcAdapterError("invalid_result", "Unsupported calculator result shape")


def result_to_editor_ast(result: Any, opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return to_editor_ast(coerce_to_ir(result, opts), opts)


def build_insertion(expression: Any, result: Any, opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    options = dict(opts or {})
    expr_ir = None if expression is None else coerce_to_ir(expression, options)
    res_ir = None if result is None else coerce_to_ir(result, options)

    def is_solution_like(ir: Optional[Dict[str, Any]]) -> bool:
        if not ir:
            return False
        if ir.get("type") in ("solution", "relation"):
            return True
        return (ir.get("type") == "list" and bool(ir.get("items"))
                and all(n.get("type") in ("relation", "solution") for n in ir["items"]))

    mode = options.get("mode") or "auto"
    if mode == "auto":
        if is_solution_like(res_ir):
            mode = "result"
        elif is_solution_like(expr_ir):
            mode = "expression"
        elif expr_ir is not None and res_ir is not None:
            mode = "equation"
        elif expr_ir is not None:
            mode = "expression"
        elif res_ir is not None:
            mode = "result"
        else:
            raise CalcAdapterError("empty_insertion", "Nothing to insert: both expression and result are empty")
    if mode == "expression":
        if expr_ir is None:
            raise CalcAdapterError("empty_insertion", "An expression is required for this insertion mode")
        final_ir = expr_ir
    elif mode == "result":
        if res_ir is None:
            raise CalcAdapterError("empty_insertion", "A result is required for this insertion mode")
        final_ir = res_ir
    elif mode == "equation":
        if expr_ir is None or res_ir is None:
            raise CalcAdapterError("empty_insertion", "Both an expression and a result are required for this insertion mode")
        if is_solution_like(expr_ir):
            final_ir = expr_ir
        elif is_solution_like(res_ir):
            final_ir = res_ir
        elif expr_ir.get("type") == "list" or res_ir.get("type") == "list":
            raise CalcAdapterError("invalid_equation", "A list cannot be combined into an equation; insert the result on its own")
        else:
            final_ir = canonicalize({"type": "relation", "op": "=", "left": expr_ir, "right": res_ir})
    else:
        raise CalcAdapterError("invalid_mode", f'Unknown insertion mode "{mode}"')
    ir = canonicalize(final_ir)
    return {"mode": mode, "ir": ir, "doc": to_editor_ast(ir, options)}


# ---------------------------------------------------------------------------
# Camel-case aliases matching the JavaScript exports
# ---------------------------------------------------------------------------

canonicalizeDecimal = canonicalize_decimal
canonicalSymbolName = canonical_symbol_name
constantName = constant_name
isFunctionName = is_function_name
functionInfo = function_info
validateIR = validate_ir
serializeIR = serialize_ir
deserializeIR = deserialize_ir
irKey = ir_key
irEquals = ir_equals
toCanonicalText = to_canonical_text
isNumberNode = is_number_node
numberValue = number_value
irChildren = ir_children
walkIR = walk_ir
precedenceOf = precedence_of
subscript_ = subscript
listNode = list_
powNode = pow_
sumNode = sum_
tokenizeCalculatorInput = tokenize_calculator_input
parseTokens = parse_tokens
parseCalculatorInput = parse_calculator_input
tryParseCalculatorInput = try_parse_calculator_input
normalizeCalculatorInput = normalize_calculator_input
detectInputFormat = detect_input_format
fromEditorAst = from_editor_ast
toEditorAst = to_editor_ast
toEditorNodes = to_editor_nodes
resultToEditorAst = result_to_editor_ast
coerceToIR = coerce_to_ir
buildInsertion = build_insertion
