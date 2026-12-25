r"""OpenMath-style expression AST for the equation editor codec.

The AST is a JSON-native tree of plain dicts.  Every node has a ``type`` key.
The model intentionally separates *presentation* details (fraction bar kind,
delimiter sizing, multiplication sign) from the *semantic* OpenMath mapping
(``openmath.py``) so that LaTeX can be rendered faithfully while the same tree
can be lowered to SymPy/MathML/OpenMath.

Node catalogue (all optional keys are omitted or documented):

    num       value: str (canonical digits, e.g. "2", "3.14")
    sym       name: str, kind: "ident"|"greek"|"const", font: str?
    op        name: str            (\\sin, \\log, \\operatorname{foo}, ...)
    text      text: str            (\\text{...})
    add       args: [node, ...]    (binary or n-ary; left associative)
    minus     args: [node, ...]    (a - b - ...)
    neg       arg: node            (unary minus)
    mul       args: [node, ...], op: "implicit"|"cdot"|"times"
    binop     op: str, left: node, right: node  (\pm, \cup, \circ, \div, ...)
    frac      num: node, den: node, kind: "frac"|"dfrac"|"tfrac"|"slash"|
              "piece"|"bevel"|"over"|"binom"|"dbinom"|"tbinom", bar: bool?
    power     base: node, exp: node
    subscript base: node, sub: node
    subsup    base: node, sub: node, sup: node
    prescript pre_sub: node?, pre_sup: node?, base: node
    prime     base: node, marks: int
    factorial base: node, double: bool?
    sqrt      arg: node, index: node?
    delim     open: str, close: str, body: node, sized: bool, middle: [node]?
    matrix    env: str, rows: [[node, ...], ...], align: str?
    bigop     name: str, lower: node?, upper: node?, body: node?,
              limits: "auto"|"abovebelow"|"scripts"
    accent    name: str, base: node, label: node?
    over      name: str, base: node, label: node   (\\overset/\\underset/\\stackrel)
    style     style: str, body: node, value: str?  (boxed, color, cancel, ...)
    space     width: str, em: str?                 (thin, med, thick, quad, ...)
    rel       ops: [str, ...], args: [node, ...]   (a = b, a < b < c)
    list      args: [node, ...]                    (comma separated)
    chem      raw: str, parsed: object?            (\\ce{...})
    empty     (empty group / null)
    unknown   command: str, args: [raw strings]    (error recovery)
    error     raw: str, message: str

The module provides constructor helpers, validation, JSON (de)serialisation,
canonical normalisation, structural hashing/equality and rewriting utilities.
It has no third-party dependencies.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

AST_VERSION = "1.0"

# ---------------------------------------------------------------------------
# Node type registry
# ---------------------------------------------------------------------------

NODE_TYPES = {
    "num", "sym", "op", "text",
    "add", "minus", "neg", "mul", "binop", "frac", "power", "subscript", "subsup",
    "prescript", "prime", "factorial", "sqrt", "delim", "matrix", "bigop",
    "accent", "over", "style", "space", "rel", "list", "chem", "empty",
    "unknown", "error",
}

GREEK_LOWER = [
    "alpha", "beta", "gamma", "delta", "epsilon", "varepsilon", "zeta", "eta",
    "theta", "vartheta", "iota", "kappa", "lambda", "mu", "nu", "xi", "omicron",
    "pi", "varpi", "rho", "varrho", "sigma", "varsigma", "tau", "upsilon",
    "phi", "varphi", "chi", "psi", "omega",
]
GREEK_UPPER = [
    "Gamma", "Delta", "Theta", "Lambda", "Xi", "Pi", "Sigma", "Upsilon", "Phi",
    "Psi", "Omega",
]
GREEK_NAMES = set(GREEK_LOWER) | set(GREEK_UPPER)

CONSTANTS = {
    "pi": "pi", "infty": "oo", "infinity": "oo", "e": "E", "imath": "I",
    "i": "I", "hbar": "hbar", "ell": "ell", "emptyset": "emptyset",
    "varnothing": "emptyset", "partial": "partial", "nabla": "nabla",
    "aleph": "aleph", "Re": "re", "Im": "im", "wp": "wp",
}

RELATION_OPS = {
    "=": "=", "<": "<", ">": ">", "\\le": "<=", "\\leq": "<=",
    "\\ge": ">=", "\\geq": ">=", "\\ne": "!=", "\\neq": "!=",
    "\\approx": "approx", "\\equiv": "equiv", "\\sim": "sim",
    "\\simeq": "simeq", "\\cong": "cong", "\\propto": "propto",
    "\\to": "to", "\\rightarrow": "to", "\\longrightarrow": "to",
    "\\leftarrow": "from", "\\longleftarrow": "from",
    "\\leftrightarrow": "leftrightarrow", "\\Rightarrow": "implies",
    "\\Leftarrow": "impliedby", "\\Leftrightarrow": "iff",
    "\\iff": "iff", "\\implies": "implies", "\\mapsto": "mapsto",
    "\\in": "in", "\\notin": "notin", "\\ni": "contains",
    "\\subset": "subset", "\\subseteq": "subseteq", "\\supset": "supset",
    "\\supseteq": "supseteq", "\\perp": "perp", "\\parallel": "parallel",
    "\\mid": "mid", "\\models": "models", "\\vdash": "vdash",
    "\\doteq": "doteq", "\\asymp": "asymp",
}

# LaTeX symbol commands -> canonical name (rendered back with the same command)
SYMBOL_COMMANDS = {
    # binary operators
    "\\pm": "plusminus", "\\mp": "minusplus", "\\times": "times",
    "\\div": "div", "\\cdot": "cdot", "\\ast": "ast", "\\star": "star",
    "\\circ": "circ", "\\bullet": "bullet", "\\oplus": "oplus",
    "\\ominus": "ominus", "\\otimes": "otimes", "\\oslash": "oslash",
    "\\odot": "odot", "\\cup": "cup", "\\cap": "cap", "\\sqcup": "sqcup",
    "\\sqcap": "sqcap", "\\vee": "vee", "\\wedge": "wedge",
    "\\setminus": "setminus", "\\wr": "wr", "\\diamond": "diamond",
    "\\triangleleft": "triangleleft", "\\triangleright": "triangleright",
    "\\bigtriangleup": "bigtriangleup", "\\bigtriangledown": "bigtriangledown",
    # relations / arrows handled in RELATION_OPS too
    "\\ll": "ll", "\\gg": "gg", "\\prec": "prec", "\\succ": "succ",
    "\\preceq": "preceq", "\\succeq": "succeq", "\\bowtie": "bowtie",
    "\\Join": "Join", "\\smile": "smile", "\\frown": "frown",
    "\\longrightarrow": "longrightarrow", "\\longleftarrow": "longleftarrow",
    "\\longleftrightarrow": "longleftrightarrow", "\\Longrightarrow": "Longrightarrow",
    "\\Longleftarrow": "Longleftarrow", "\\Longleftrightarrow": "Longleftrightarrow",
    "\\rightleftharpoons": "rightleftharpoons", "\\leftrightharpoons": "leftrightharpoons",
    "\\rightrightarrows": "rightrightarrows", "\\upharpoonright": "upharpoonright",
    "\\downharpoonright": "downharpoonright", "\\rightharpoonup": "rightharpoonup",
    "\\rightharpoondown": "rightharpoondown", "\\leftharpoonup": "leftharpoonup",
    "\\leftharpoondown": "leftharpoondown", "\\hookrightarrow": "hookrightarrow",
    "\\hookleftarrow": "hookleftarrow", "\\nearrow": "nearrow",
    "\\searrow": "searrow", "\\swarrow": "swarrow", "\\nwarrow": "nwarrow",
    # miscellaneous symbols
    "\\ldots": "ldots", "\\cdots": "cdots", "\\vdots": "vdots",
    "\\ddots": "ddots", "\\dots": "dots", "\\dotsc": "dotsc",
    "\\dotsb": "dotsb", "\\angle": "angle", "\\measuredangle": "measuredangle",
    "\\triangle": "triangle", "\\square": "square", "\\blacksquare": "blacksquare",
    "\\lozenge": "lozenge", "\\clubsuit": "clubsuit", "\\diamondsuit": "diamondsuit",
    "\\heartsuit": "heartsuit", "\\spadesuit": "spadesuit",
    "\\flat": "flat", "\\natural": "natural", "\\sharp": "sharp",
    "\\prime": "prime", "\\backprime": "backprime", "\\degree": "degree",
    "\\forall": "forall", "\\exists": "exists", "\\nexists": "nexists",
    "\\neg": "neg", "\\lnot": "neg", "\\land": "land", "\\lor": "lor",
    "\\top": "top", "\\bot": "bot", "\\emptyset": "emptyset",
    "\\partial": "partial", "\\nabla": "nabla", "\\infty": "infty",
    "\\hbar": "hbar", "\\ell": "ell", "\\wp": "wp", "\\Re": "Re", "\\Im": "Im",
    "\\aleph": "aleph", "\\beth": "beth", "\\gimel": "gimel",
    "\\imath": "imath", "\\jmath": "jmath", "\\surd": "surd",
    "\\checkmark": "checkmark", "\\maltese": "maltese",
    "\\langle": "langle", "\\rangle": "rangle",
    "\\lfloor": "lfloor", "\\rfloor": "rfloor",
    "\\lceil": "lceil", "\\rceil": "rceil",
    "\\lvert": "lvert", "\\rvert": "rvert",
    "\\lVert": "lVert", "\\rVert": "rVert",
    "\\vert": "vert", "\\Vert": "Vert",
    "\\backslash": "backslash",
    "\\smallint": "smallint", "\\triangleq": "triangleq",
    "\\therefore": "therefore", "\\because": "because",
    "\\eth": "eth", "\\mho": "mho", "\\Finv": "Finv", "\\Game": "Game",
    "\\Bbbk": "Bbbk", "\\complement": "complement",
    "\\varnothing": "varnothing",
    "\\nmid": "nmid", "\\nparallel": "nparallel", "\\nsubseteq": "nsubseteq",
    "\\nsupseteq": "nsupseteq", "\\subsetneq": "subsetneq",
    "\\supsetneq": "supsetneq", "\\trianglelefteq": "trianglelefteq",
    "\\trianglerighteq": "trianglerighteq",
}

# Known function/operator names that render as \sin, \log, ...
KNOWN_OPERATORS = {
    "arccos", "arcsin", "arctan", "arccot", "arcsec", "arccsc",
    "arsinh", "arcosh", "artanh", "arcoth",
    "arg", "cos", "cosh", "cot", "coth", "csc", "deg", "det", "dim",
    "exp", "gcd", "hom", "inf", "ker", "lg", "lim", "liminf", "limsup",
    "ln", "log", "max", "min", "Pr", "sec", "sin", "sinh", "sup", "tan",
    "tanh", "sgn", "tr", "diag", "rank", "Res", "mod", "bmod", "pmod",
}

BIG_OPERATORS = {
    "sum", "prod", "coprod", "int", "oint", "iint", "iiint", "iiiint",
    "idotsint", "bigcup", "bigcap", "bigvee", "bigwedge", "bigoplus",
    "bigotimes", "bigodot", "biguplus", "bigsqcup", "lim", "limsup",
    "liminf", "max", "min", "sup", "inf", "det", "gcd", "Pr", "arg",
    "ker", "dim", "hom",
}

BIGOP_SYMBOLS = {
    "sum": "∑", "prod": "∏", "coprod": "∐", "int": "∫", "oint": "∮",
    "iint": "∬", "iiint": "∭", "iiiint": "⨌", "idotsint": "∫⋯∫",
    "bigcup": "⋃", "bigcap": "⋂", "bigvee": "⋁", "bigwedge": "⋀",
    "bigoplus": "⨁", "bigotimes": "⨂", "bigodot": "⨀", "biguplus": "⨄",
    "bigsqcup": "⨆", "lim": "lim", "limsup": "lim sup", "liminf": "lim inf",
    "max": "max", "min": "min", "sup": "sup", "inf": "inf", "det": "det",
    "gcd": "gcd", "Pr": "Pr", "arg": "arg", "ker": "ker", "dim": "dim",
    "hom": "hom",
}

ACCENTS = {
    "hat": "^", "widehat": "^", "check": "ˇ", "breve": "˘", "acute": "´",
    "grave": "`", "tilde": "~", "widetilde": "~", "bar": "¯", "overline": "‾",
    "underline": "_", "vec": "→", "dot": "˙", "ddot": "¨", "dddot": "⃛",
    "ddddot": "⃜", "mathring": "˚", "overrightarrow": "→", "overleftarrow": "←",
    "overleftrightarrow": "↔", "underrightarrow": "→", "underleftarrow": "←",
    "overbrace": "⏞", "underbrace": "⏟", "widecheck": "ˇ",
}

FONTS = {
    "mathbb": "bb", "mathcal": "cal", "mathscr": "cal", "mathbf": "bf",
    "mathrm": "rm", "mathit": "it", "mathsf": "sf", "mathtt": "tt",
    "mathfrak": "frak", "boldsymbol": "bf", "bm": "bf", "mathnormal": None,
}

STYLE_COMMANDS = {
    "boxed": "boxed", "cancel": "cancel", "bcancel": "bcancel",
    "xcancel": "xcancel", "sout": "strike", "phantom": "phantom",
    "hphantom": "phantom", "vphantom": "phantom", "colorbox": "colorbox",
    "fbox": "boxed",
}

SPACE_COMMANDS = {
    "\\,": "thin", "\\:": "med", "\\>": "med", "\\;": "thick",
    "\\!": "negthin", "\\ ": "space", "\\quad": "quad", "\\qquad": "qquad",
    "\\enspace": "enspace", "\\enskip": "enskip", "\\thinspace": "thin",
    "\\medspace": "med", "\\thickspace": "thick", "\\negthinspace": "negthin",
    "\\hspace": "custom", "\\kern": "custom", "\\mkern": "custom",
}

RAISE_COMMAND = {
    "\\raise": "raise", "\\lower": "lower", "\\rule": "rule",
}

# ---------------------------------------------------------------------------
# Constructors
# ---------------------------------------------------------------------------


def num(value: Any) -> Dict[str, Any]:
    if isinstance(value, int) and not isinstance(value, bool):
        return {"type": "num", "value": str(value)}
    if isinstance(value, float):
        return {"type": "num", "value": repr(value)}
    return {"type": "num", "value": str(value)}


def sym(name: str, kind: Optional[str] = None, font: Optional[str] = None) -> Dict[str, Any]:
    node: Dict[str, Any] = {"type": "sym", "name": name}
    if kind is None:
        if name in GREEK_NAMES:
            kind = "greek"
        elif name in ("pi", "infty", "infinity"):
            kind = "const"
        else:
            kind = "ident"
    if kind != "ident":
        node["kind"] = kind
    if font:
        node["font"] = font
    return node


def op(name: str, font: Optional[str] = None) -> Dict[str, Any]:
    node: Dict[str, Any] = {"type": "op", "name": name}
    if font:
        node["font"] = font
    return node


def text(value: str) -> Dict[str, Any]:
    return {"type": "text", "text": value}


def add(*args: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "add", "args": list(args)}


def minus(*args: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "minus", "args": list(args)}


def neg(arg: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "neg", "arg": arg}


def mul(*args: Dict[str, Any], op: str = "implicit") -> Dict[str, Any]:
    node: Dict[str, Any] = {"type": "mul", "args": list(args)}
    if op != "implicit":
        node["op"] = op
    return node


def binop(op_name: str, left: Dict[str, Any], right: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "binop", "op": op_name, "left": left, "right": right}


def frac(num_: Dict[str, Any], den_: Dict[str, Any], kind: str = "frac") -> Dict[str, Any]:
    node: Dict[str, Any] = {"type": "frac", "num": num_, "den": den_}
    if kind != "frac":
        node["kind"] = kind
    return node


def power(base: Dict[str, Any], exp: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "power", "base": base, "exp": exp}


def subscript(base: Dict[str, Any], sub: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "subscript", "base": base, "sub": sub}


def subsup(base: Dict[str, Any], sub: Dict[str, Any], sup: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "subsup", "base": base, "sub": sub, "sup": sup}


def sqrt(arg: Dict[str, Any], index: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    node: Dict[str, Any] = {"type": "sqrt", "arg": arg}
    if index is not None:
        node["index"] = index
    return node


def delim(open_: str, close_: str, body: Dict[str, Any], sized: bool = False) -> Dict[str, Any]:
    return {"type": "delim", "open": open_, "close": close_, "body": body, "sized": sized}


def matrix(env: str, rows: List[List[Dict[str, Any]]], align: Optional[str] = None) -> Dict[str, Any]:
    node: Dict[str, Any] = {"type": "matrix", "env": env, "rows": rows}
    if align:
        node["align"] = align
    return node


def bigop(name: str, lower: Optional[Dict[str, Any]] = None,
          upper: Optional[Dict[str, Any]] = None, body: Optional[Dict[str, Any]] = None,
          limits: str = "auto") -> Dict[str, Any]:
    node: Dict[str, Any] = {"type": "bigop", "name": name}
    if lower is not None:
        node["lower"] = lower
    if upper is not None:
        node["upper"] = upper
    if body is not None:
        node["body"] = body
    if limits != "auto":
        node["limits"] = limits
    return node


def accent(name: str, base: Dict[str, Any], label: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    node: Dict[str, Any] = {"type": "accent", "name": name, "base": base}
    if label is not None:
        node["label"] = label
    return node


def over(name: str, base: Dict[str, Any], label: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "over", "name": name, "base": base, "label": label}


def style(style_: str, body: Dict[str, Any], value: Optional[str] = None) -> Dict[str, Any]:
    node: Dict[str, Any] = {"type": "style", "style": style_, "body": body}
    if value is not None:
        node["value"] = value
    return node


def space(width: str, em: Optional[str] = None) -> Dict[str, Any]:
    node: Dict[str, Any] = {"type": "space", "width": width}
    if em is not None:
        node["em"] = em
    return node


def rel(ops: List[str], args: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"type": "rel", "ops": list(ops), "args": list(args)}


def equation(lhs: Dict[str, Any], rhs: Dict[str, Any], op: str = "=") -> Dict[str, Any]:
    return {"type": "rel", "ops": [op], "args": [lhs, rhs]}


def eq(lhs: Dict[str, Any], rhs: Dict[str, Any], op: str = "=") -> Dict[str, Any]:
    """Alias for :func:`equation` (a two-sided relation)."""
    return {"type": "rel", "ops": [op], "args": [lhs, rhs]}


def lst(*args: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "list", "args": list(args)}


def chem(raw: str, parsed: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    node: Dict[str, Any] = {"type": "chem", "raw": raw}
    if parsed is not None:
        node["parsed"] = parsed
    return node


def empty() -> Dict[str, Any]:
    return {"type": "empty"}


def unknown(command: str, args: Optional[List[str]] = None) -> Dict[str, Any]:
    node: Dict[str, Any] = {"type": "unknown", "command": command}
    if args:
        node["args"] = list(args)
    return node


def error(raw: str, message: str) -> Dict[str, Any]:
    return {"type": "error", "raw": raw, "message": message}


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

_NUM_RE = re.compile(r"^(?:\d+(?:\.\d*)?|\.\d+)$")


class ASTValidationError(ValueError):
    def __init__(self, path: str, message: str):
        super().__init__(f"{path}: {message}")
        self.path = path
        self.message = message


def validate(node: Any, *, strict: bool = False, _path: str = "$", _depth: int = 0) -> List[str]:
    """Validate an AST dict.  Returns a list of problem strings.

    With ``strict=True`` unknown keys and unknown node types raise
    ``ASTValidationError``; otherwise the function collects a report and only
    raises for structurally unusable input (non-dict, missing type, ...).
    """
    problems: List[str] = []

    def bad(msg: str) -> None:
        if strict:
            raise ASTValidationError(_path, msg)
        problems.append(f"{_path}: {msg}")

    if _depth > 500:
        bad("AST nesting too deep")
        return problems
    if not isinstance(node, dict):
        raise ASTValidationError(_path, f"node must be an object, got {type(node).__name__}")
    t = node.get("type")
    if not isinstance(t, str):
        raise ASTValidationError(_path, "missing string 'type'")
    if t not in NODE_TYPES:
        bad(f"unknown node type {t!r}")
        return problems

    def need(key: str) -> Any:
        if key not in node:
            bad(f"missing required key {key!r}")
            return None
        return node[key]

    def child(key: str) -> None:
        v = node.get(key)
        if v is None:
            return
        problems.extend(validate(v, strict=strict, _path=f"{_path}.{key}", _depth=_depth + 1))

    def children(key: str) -> None:
        v = node.get(key)
        if v is None:
            return
        if not isinstance(v, list):
            bad(f"{key!r} must be a list")
            return
        for i, item in enumerate(v):
            problems.extend(validate(item, strict=strict, _path=f"{_path}.{key}[{i}]", _depth=_depth + 1))

    if t == "num":
        v = need("value")
        if not isinstance(v, str) or not _NUM_RE.match(v):
            bad(f"num.value must be a decimal number string, got {v!r}")
    elif t == "sym":
        v = need("name")
        if not isinstance(v, str) or not v:
            bad("sym.name must be a non-empty string")
        if "kind" in node and node["kind"] not in ("ident", "greek", "const"):
            bad(f"invalid sym.kind {node['kind']!r}")
    elif t == "op":
        v = need("name")
        if not isinstance(v, str) or not v:
            bad("op.name must be a non-empty string")
    elif t == "text":
        if not isinstance(need("text"), str):
            bad("text.text must be a string")
    elif t in ("add", "minus", "mul"):
        children("args")
        if not isinstance(node.get("args"), list) or len(node.get("args", [])) < 2:
            bad(f"{t}.args must contain at least two nodes")
        if t == "mul" and node.get("op", "implicit") not in ("implicit", "cdot", "times"):
            bad(f"invalid mul.op {node.get('op')!r}")
    elif t == "neg":
        need("arg")
        child("arg")
    elif t == "binop":
        need("op")
        need("left")
        need("right")
        child("left")
        child("right")
    elif t == "frac":
        need("num")
        need("den")
        child("num")
        child("den")
        if node.get("kind", "frac") not in ("frac", "dfrac", "tfrac", "slash", "piece",
                                            "bevel", "over", "binom", "dbinom", "tbinom"):
            bad(f"invalid frac.kind {node.get('kind')!r}")
    elif t == "power":
        need("base")
        need("exp")
        child("base")
        child("exp")
    elif t == "subscript":
        need("base")
        need("sub")
        child("base")
        child("sub")
    elif t == "subsup":
        need("base")
        need("sub")
        need("sup")
        child("base")
        child("sub")
        child("sup")
    elif t == "prescript":
        need("base")
        child("base")
        child("pre_sub")
        child("pre_sup")
        if "pre_sub" not in node and "pre_sup" not in node:
            bad("prescript needs pre_sub or pre_sup")
    elif t == "prime":
        need("base")
        child("base")
        if not isinstance(node.get("marks", 1), int) or node.get("marks", 1) < 1:
            bad("prime.marks must be a positive integer")
    elif t == "factorial":
        need("base")
        child("base")
    elif t == "sqrt":
        need("arg")
        child("arg")
        child("index")
    elif t == "delim":
        for k in ("open", "close"):
            if not isinstance(need(k), str):
                bad(f"delim.{k} must be a string")
        need("body")
        child("body")
        children("middle")
    elif t == "matrix":
        need("env")
        rows = node.get("rows")
        if not isinstance(rows, list) or not rows:
            bad("matrix.rows must be a non-empty list of rows")
        else:
            for i, row in enumerate(rows):
                if not isinstance(row, list):
                    bad(f"matrix.rows[{i}] must be a list")
                    continue
                for j, cell in enumerate(row):
                    problems.extend(validate(cell, strict=strict,
                                             _path=f"{_path}.rows[{i}][{j}]", _depth=_depth + 1))
    elif t == "bigop":
        v = need("name")
        if not isinstance(v, str) or not v:
            bad("bigop.name must be a non-empty string")
        for k in ("lower", "upper", "body"):
            child(k)
    elif t == "accent":
        need("base")
        child("base")
        child("label")
    elif t == "over":
        need("base")
        need("label")
        child("base")
        child("label")
    elif t == "style":
        need("body")
        child("body")
    elif t == "space":
        if not isinstance(need("width"), str):
            bad("space.width must be a string")
    elif t == "rel":
        ops = need("ops")
        args = need("args")
        if not isinstance(ops, list) or not all(isinstance(o, str) for o in ops):
            bad("rel.ops must be a list of strings")
        if not isinstance(args, list) or len(args) < 2:
            bad("rel.args must contain at least two nodes")
        children("args")
    elif t == "list":
        children("args")
    elif t == "chem":
        if not isinstance(need("raw"), str):
            bad("chem.raw must be a string")
    elif t == "unknown":
        if not isinstance(need("command"), str):
            bad("unknown.command must be a string")
    elif t == "error":
        need("raw")
        need("message")
    return problems


def is_valid(node: Any) -> bool:
    try:
        return not validate(node)
    except ASTValidationError:
        return False


# ---------------------------------------------------------------------------
# JSON helpers
# ---------------------------------------------------------------------------


def to_json(node: Dict[str, Any], *, indent: Optional[int] = None, canonical: bool = False) -> str:
    return json.dumps(node, ensure_ascii=False, sort_keys=canonical,
                      separators=(",", ":") if canonical else None, indent=indent)


def from_json(data: Any) -> Dict[str, Any]:
    if isinstance(data, (str, bytes, bytearray)):
        data = json.loads(data)
    if not isinstance(data, dict):
        raise ASTValidationError("$", "AST JSON must decode to an object")
    validate(data, strict=False)
    return data


def clone(node: Dict[str, Any]) -> Dict[str, Any]:
    return json.loads(json.dumps(node, ensure_ascii=False))


# ---------------------------------------------------------------------------
# Traversal helpers
# ---------------------------------------------------------------------------

_CHILD_KEYS = (
    "arg", "base", "exp", "num", "den", "sub", "sup", "index", "body",
    "lower", "upper", "label", "pre_sub", "pre_sup", "left", "right",
)


def iter_children(node: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
    t = node.get("type")
    if t == "matrix":
        for row in node.get("rows", []):
            for cell in row:
                yield cell
        return
    for key in _CHILD_KEYS:
        if key in node and isinstance(node[key], dict):
            yield node[key]
    for key in ("args", "middle"):
        if key in node and isinstance(node[key], list):
            for item in node[key]:
                if isinstance(item, dict):
                    yield item


def map_ast(node: Dict[str, Any], fn) -> Dict[str, Any]:
    """Return a copy of ``node`` with ``fn`` applied bottom-up to every node.

    ``fn`` receives a node whose children are already mapped and returns the
    replacement node (or the same object).
    """
    if not isinstance(node, dict):
        return node
    new = dict(node)
    t = new.get("type")
    if t == "matrix":
        new["rows"] = [[map_ast(c, fn) for c in row] for row in new.get("rows", [])]
    else:
        for key in _CHILD_KEYS:
            if key in new and isinstance(new[key], dict):
                new[key] = map_ast(new[key], fn)
        for key in ("args", "middle"):
            if key in new and isinstance(new[key], list):
                new[key] = [map_ast(c, fn) if isinstance(c, dict) else c for c in new[key]]
    return fn(new)


def count_nodes(node: Dict[str, Any]) -> int:
    total = 0
    stack = [node]
    while stack:
        cur = stack.pop()
        if not isinstance(cur, dict):
            continue
        total += 1
        stack.extend(iter_children(cur))
    return total


def collect_types(node: Dict[str, Any]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    stack = [node]
    while stack:
        cur = stack.pop()
        if not isinstance(cur, dict):
            continue
        t = cur.get("type", "?")
        out[t] = out.get(t, 0) + 1
        stack.extend(iter_children(cur))
    return out


# ---------------------------------------------------------------------------
# Canonical semantic normal form
# ---------------------------------------------------------------------------

_IGNORED_KEYS = {"op", "sized", "limits", "font", "align", "bar"}


def normalise_delim(d: str) -> str:
    mapping = {
        "\\lvert": "|", "\\rvert": "|", "\\vert": "|",
        "\\lVert": "\\|", "\\rVert": "\\|", "\\Vert": "\\|",
    }
    return mapping.get(d, d)


def canonicalize(node: Dict[str, Any], *, flatten: bool = True, sort: bool = False) -> Dict[str, Any]:
    """Return a semantic normal form of ``node`` as a new AST dict."""
    def _canon(n: Dict[str, Any]) -> Dict[str, Any]:
        t = n.get("type")
        if t == "space":
            return {"type": "empty"}
        if t == "style":
            return _canon(n["body"])
        if t == "minus":
            args = [_canon(x) for x in n["args"]]
            out = [args[0]] + [{"type": "neg", "arg": a} for a in args[1:]]
            return _canon({"type": "add", "args": out})
        if t == "neg":
            inner = _canon(n["arg"])
            if inner.get("type") == "num":
                v = inner["value"]
                if v.startswith("-"):
                    return {"type": "num", "value": v[1:]}
                return {"type": "num", "value": "-" + v}
            if inner.get("type") == "neg":
                return inner["arg"]
            return {"type": "neg", "arg": inner}
        if t in ("add", "mul"):
            items: List[Dict[str, Any]] = []
            for a in n["args"]:
                c = _canon(a)
                if c.get("type") == "empty":
                    continue
                if flatten and c.get("type") == t:
                    items.extend(c["args"])
                else:
                    items.append(c)
            if not items:
                return {"type": "num", "value": "0" if t == "add" else "1"}
            if len(items) == 1:
                return items[0]
            if sort:
                items.sort(key=canonical_key_json)
            return {"type": t, "args": items}
        if t == "rel":
            return {"type": "rel", "ops": list(n["ops"]), "args": [_canon(a) for a in n["args"]]}
        if t == "list":
            return {"type": "list", "args": [_canon(a) for a in n.get("args", [])]}
        if t == "delim":
            body = _canon(n["body"])
            if n.get("open") in ("(", "") and n.get("close") in (")", ""):
                if body.get("type") != "list":
                    return body
            if body.get("type") == "matrix":
                return body
            out = {"type": "delim", "open": normalise_delim(n["open"]),
                   "close": normalise_delim(n["close"]), "body": body}
            if n.get("middle"):
                out["middle"] = [_canon(m) for m in n["middle"]]
            return out
        if t == "frac":
            kind = n.get("kind", "frac")
            return {"type": "frac", "kind": "slash" if kind in ("slash", "bevel") else "frac",
                    "num": _canon(n["num"]), "den": _canon(n["den"])}
        if t == "sqrt":
            out = {"type": "sqrt", "arg": _canon(n["arg"])}
            if "index" in n:
                out["index"] = _canon(n["index"])
            return out
        if t == "bigop":
            out = {"type": "bigop", "name": n["name"]}
            for k in ("lower", "upper", "body"):
                if k in n:
                    out[k] = _canon(n[k])
            return out
        if t == "matrix":
            return {"type": "matrix", "env": n.get("env", "matrix"),
                    "rows": [[_canon(c) for c in row] for row in n.get("rows", [])]}
        if t == "chem":
            parsed = n.get("parsed")
            if isinstance(parsed, dict) and parsed.get("type"):
                try:
                    from .chem import format_chem
                    out = {"type": "chem", "raw": format_chem(parsed)}
                    if n.get("mode"):
                        out["mode"] = n["mode"]
                    return out
                except Exception:
                    pass
            return {"type": "chem", "raw": re.sub(r"\s+", " ", n["raw"]).strip()}
        if t in ("sym", "op"):
            out = {"type": t, "name": n["name"]}
            if t == "sym" and n.get("kind") in ("greek", "const"):
                out["kind"] = n["kind"]
            return out
        if t == "unknown":
            out = {"type": "unknown", "command": n["command"]}
            if n.get("args"):
                out["args"] = list(n["args"])
            return out
        out: Dict[str, Any] = {}
        for k, v in n.items():
            if k in _IGNORED_KEYS:
                continue
            if isinstance(v, dict):
                out[k] = _canon(v)
            elif isinstance(v, list):
                out[k] = [_canon(x) if isinstance(x, dict) else x for x in v]
            else:
                out[k] = v
        return out

    return _canon(clone(node))


def canonical_key_json(node: Dict[str, Any]) -> str:
    return json.dumps(canonical_semantic(node), ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def canonical_semantic(node: Dict[str, Any], _depth: int = 0) -> Any:
    """A JSON-serialisable semantic normal form used for equality."""
    if not isinstance(node, dict):
        return node
    if _depth > 500:
        return ["depth"]
    t = node.get("type")
    if t == "num":
        v = node["value"]
        if "." in v:
            v = v.rstrip("0").rstrip(".")
            if v in ("", "-"):
                v += "0"
        if v.startswith("+"):
            v = v[1:]
        return ["num", v]
    if t == "sym":
        return ["sym", node["name"]]
    if t == "op":
        return ["op", node["name"]]
    if t == "text":
        return ["text", node["text"]]
    if t == "empty":
        return ["empty"]
    if t == "space":
        return ["space", node.get("width", "")]
    if t == "style":
        return canonical_semantic(node["body"], _depth + 1)
    if t == "neg":
        inner = canonical_semantic(node["arg"], _depth + 1)
        if isinstance(inner, list) and inner and inner[0] == "num":
            v = inner[1]
            if v.startswith("-"):
                return ["num", v[1:]]
            return ["num", "-" + v]
        if isinstance(inner, list) and inner and inner[0] == "neg":
            return inner[1]
        if isinstance(inner, list) and inner and inner[0] == "mul":
            return _canon_nary("mul", [["num", "-1"]] + inner[1:])
        if isinstance(inner, list) and inner and inner[0] == "add":
            return _canon_nary("add", [["neg", x] for x in inner[1:]])
        return ["neg", inner]
    if t == "minus":
        items = [canonical_semantic(node["args"][0], _depth + 1)]
        for a in node["args"][1:]:
            items.append(["neg", canonical_semantic(a, _depth + 1)])
        return _canon_nary("add", items)
    if t in ("add", "mul"):
        items = []
        for a in node["args"]:
            c = canonical_semantic(a, _depth + 1)
            if c == ["empty"] or (isinstance(c, list) and c and c[0] == "space"):
                continue
            if isinstance(c, list) and c and c[0] == t:
                items.extend(c[1:])
            else:
                items.append(c)
        return _canon_nary(t, items)
    if t == "frac":
        kind = node.get("kind", "frac")
        n = canonical_semantic(node["num"], _depth + 1)
        d = canonical_semantic(node["den"], _depth + 1)
        if kind in ("binom", "dbinom", "tbinom"):
            return ["binom", n, d]
        return ["div", n, d]
    if t == "binop":
        opn = node["op"]
        l = canonical_semantic(node["left"], _depth + 1)
        r = canonical_semantic(node["right"], _depth + 1)
        if opn in ("div", "\\div"):
            return ["div", l, r]
        if opn in ("cdot", "times"):
            return _canon_nary("mul", [l, r])
        return ["binop", opn, l, r]
    if t == "power":
        return ["power", canonical_semantic(node["base"], _depth + 1),
                canonical_semantic(node["exp"], _depth + 1)]
    if t == "subscript":
        return ["subscript", canonical_semantic(node["base"], _depth + 1),
                canonical_semantic(node["sub"], _depth + 1)]
    if t == "subsup":
        return ["subsup", canonical_semantic(node["base"], _depth + 1),
                canonical_semantic(node["sub"], _depth + 1),
                canonical_semantic(node["sup"], _depth + 1)]
    if t == "prescript":
        return ["prescript",
                canonical_semantic(node["pre_sub"], _depth + 1) if "pre_sub" in node else None,
                canonical_semantic(node["pre_sup"], _depth + 1) if "pre_sup" in node else None,
                canonical_semantic(node["base"], _depth + 1)]
    if t == "prime":
        return ["prime", canonical_semantic(node["base"], _depth + 1), node.get("marks", 1)]
    if t == "factorial":
        return ["factorial", canonical_semantic(node["base"], _depth + 1)]
    if t == "sqrt":
        return ["root", canonical_semantic(node["index"], _depth + 1) if "index" in node else ["num", "2"],
                canonical_semantic(node["arg"], _depth + 1)]
    if t == "delim":
        body = canonical_semantic(node["body"], _depth + 1)
        if node.get("open") in ("(", "") and node.get("close") in (")", "") \
                and not (isinstance(body, list) and body and body[0] == "list"):
            return body
        # matrices wrapped in fences (pmatrix, bmatrix, cases, \left[...\right])
        # are layout variants of the same matrix content
        if isinstance(body, list) and body and body[0] == "matrix":
            return body
        middle = [canonical_semantic(m, _depth + 1) for m in node.get("middle", [])]
        return ["delim", normalise_delim(node.get("open", "")), normalise_delim(node.get("close", "")),
                body] + ([["middle", middle]] if middle else [])
    if t == "matrix":
        return ["matrix",
                [[canonical_semantic(c, _depth + 1) for c in row] for row in node.get("rows", [])]]
    if t == "bigop":
        out = ["bigop", node["name"]]
        for k in ("lower", "upper", "body"):
            out.append(canonical_semantic(node[k], _depth + 1) if k in node else None)
        return out
    if t == "accent":
        out = ["accent", node["name"], canonical_semantic(node["base"], _depth + 1)]
        if "label" in node:
            out.append(canonical_semantic(node["label"], _depth + 1))
        return out
    if t == "over":
        return ["over", node["name"], canonical_semantic(node["base"], _depth + 1),
                canonical_semantic(node["label"], _depth + 1)]
    if t == "rel":
        return ["rel", list(node["ops"])] + [canonical_semantic(a, _depth + 1) for a in node["args"]]
    if t == "list":
        return ["list"] + [canonical_semantic(a, _depth + 1) for a in node.get("args", [])]
    if t == "chem":
        parsed = node.get("parsed")
        if isinstance(parsed, dict) and parsed.get("type"):
            try:
                from .chem import format_chem
                return ["chem", format_chem(parsed)]
            except Exception:
                pass
        return ["chem", re.sub(r"\s+", " ", node["raw"]).strip()]
    if t == "unknown":
        return ["unknown", node["command"]] + [str(a) for a in node.get("args", [])]
    if t == "error":
        return ["error", node.get("raw", "")]
    return ["?", str(t)]


def _canon_nary(tag: str, items: List[Any]) -> Any:
    flat: List[Any] = []
    for it in items:
        if isinstance(it, list) and it and it[0] == tag:
            flat.extend(it[1:])
        elif it == ["empty"]:
            continue
        else:
            flat.append(it)
    if tag == "add":
        total = 0.0
        keep: List[Any] = []
        all_int = True
        for it in flat:
            if isinstance(it, list) and it and it[0] == "num":
                try:
                    if "." in it[1]:
                        all_int = False
                    total += float(it[1])
                    continue
                except ValueError:
                    pass
            keep.append(it)
        if total != 0.0:
            numval = str(int(total)) if all_int and abs(total - round(total)) < 1e-12 else _fmt_num(total)
            keep.append(["num", numval])
        if not keep:
            return ["num", "0"]
        keep.sort(key=lambda x: json.dumps(x, sort_keys=True))
        if len(keep) == 1:
            return keep[0]
        return ["add"] + keep
    else:
        coeff = 1.0
        has_coeff = False
        all_int = True
        keep = []
        for it in flat:
            if isinstance(it, list) and it and it[0] == "neg":
                coeff *= -1.0
                has_coeff = True
                if len(it) == 2:
                    it = it[1]
                    if isinstance(it, list) and it and it[0] == "mul":
                        for subit in it[1:]:
                            if isinstance(subit, list) and subit and subit[0] == "num":
                                try:
                                    if "." in subit[1]:
                                        all_int = False
                                    coeff *= float(subit[1])
                                    continue
                                except ValueError:
                                    pass
                            keep.append(subit)
                        continue
            if isinstance(it, list) and it and it[0] == "num":
                try:
                    if "." in it[1]:
                        all_int = False
                    coeff *= float(it[1])
                    has_coeff = True
                    continue
                except ValueError:
                    pass
            keep.append(it)
        if has_coeff:
            if coeff == 0.0:
                return ["num", "0"]
            if coeff != 1.0:
                numval = str(int(coeff)) if all_int and abs(coeff - round(coeff)) < 1e-12 else _fmt_num(coeff)
                keep.append(["num", numval])
        if not keep:
            return ["num", "1"]
        keep.sort(key=lambda x: json.dumps(x, sort_keys=True))
        if len(keep) == 1:
            return keep[0]
        return ["mul"] + keep


def _fmt_num(x: float) -> str:
    return f"{x:.12g}"


def semantic_equal(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    return canonical_semantic(a) == canonical_semantic(b)


def semantic_key(node: Dict[str, Any]) -> str:
    return json.dumps(canonical_semantic(node), ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def ast_hash(node: Dict[str, Any], *, semantic: bool = True) -> str:
    payload = semantic_key(node) if semantic else to_json(node, canonical=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def ast_equal(a: Dict[str, Any], b: Dict[str, Any], *, strict: bool = False) -> bool:
    if strict:
        return to_json(a, canonical=True) == to_json(b, canonical=True)
    return semantic_equal(a, b)
