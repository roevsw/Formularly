"""Equation AST adapters for the TDL interpreter.

The interpreter works on a small object tree that mirrors the constructs
TDL translator rules address (equation root, characters, runs, functions,
templates, matrices, piles and slots).  This module builds that tree from the
Formularly equation AST and converts the LaTeX codec AST used by the Python
package into the same Formularly AST shape.
"""
from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .parser import TDLError, TDL_DEFAULT_SETTINGS


SPACE_CODES = {
    "thin": 0x2009, "med": 0x205F, "thick": 0x2004, "quad": 0x2003, "qquad": 0x2003,
    "en": 0x2002, "em": 0x2003, "negthin": 0x2009, "negmed": 0x205F, "negthick": 0x2004,
    "space": 0x0020, "normal": 0x0020,
}

GREEK_LOWER = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ϵ", "varepsilon": "ε",
    "zeta": "ζ", "eta": "η", "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ",
    "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "omicron": "ο", "pi": "π",
    "varpi": "ϖ", "rho": "ρ", "varrho": "ϱ", "sigma": "σ", "varsigma": "ς", "tau": "τ",
    "upsilon": "υ", "phi": "ϕ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
}
GREEK_UPPER = {
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π",
    "Sigma": "Σ", "Upsilon": "Υ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
}
CONSTANT_CHARS = {
    "pi": "π", "infty": "∞", "infinity": "∞", "partial": "∂", "nabla": "∇", "hbar": "ℏ",
    "ell": "ℓ", "wp": "℘", "aleph": "ℵ", "emptyset": "∅", "varnothing": "∅", "Re": "ℜ",
    "Im": "ℑ", "imath": "ı", "jmath": "ȷ", "degree": "°", "prime": "′", "backprime": "‵",
    "forall": "∀", "exists": "∃", "nexists": "∄", "neg": "¬", "lnot": "¬", "land": "∧",
    "lor": "∨", "top": "⊤", "bot": "⊥", "angle": "∠", "triangle": "△", "square": "□",
    "blacksquare": "■", "lozenge": "◊", "clubsuit": "♣", "diamondsuit": "♢", "heartsuit": "♡",
    "spadesuit": "♠", "flat": "♭", "natural": "♮", "sharp": "♯", "surd": "√", "checkmark": "✓",
    "maltese": "✠", "therefore": "∴", "because": "∵", "eth": "ð", "mho": "℧", "Finv": "Ⅎ",
    "Game": "⅁", "Bbbk": "𝕜", "complement": "∁", "ldots": "…", "cdots": "⋯", "vdots": "⋮",
    "ddots": "⋱", "dots": "…", "dotsb": "⋯", "dotsc": "…", "langle": "⟨", "rangle": "⟩",
    "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉", "lvert": "|", "rvert": "|",
    "lVert": "‖", "rVert": "‖", "vert": "|", "Vert": "‖", "backslash": "\\",
}

BINOP_CHARS = {
    "plusminus": "±", "minusplus": "∓", "times": "×", "div": "÷", "cdot": "·", "ast": "∗",
    "star": "⋆", "circ": "∘", "bullet": "∙", "oplus": "⊕", "ominus": "⊖", "otimes": "⊗",
    "oslash": "⊘", "odot": "⊙", "cup": "∪", "cap": "∩", "sqcup": "⊔", "sqcap": "⊓",
    "vee": "∨", "wedge": "∧", "setminus": "∖", "wr": "≀", "diamond": "⋄",
    "triangleleft": "◁", "triangleright": "▷", "bigtriangleup": "△", "bigtriangledown": "▽",
    "pm": "±", "mp": "∓", "lt": "<", "gt": ">",
}

RELATION_CHARS = {
    "=": "=", "<": "<", ">": ">", "<=": "≤", ">=": "≥", "!=": "≠", "ne": "≠", "neq": "≠",
    "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥", "approx": "≈", "equiv": "≡", "sim": "∼",
    "simeq": "≃", "cong": "≅", "propto": "∝", "to": "→", "rightarrow": "→", "from": "←",
    "leftarrow": "←", "leftrightarrow": "↔", "implies": "⇒", "Rightarrow": "⇒",
    "impliedby": "⇐", "implied_by": "⇐", "Leftarrow": "⇐", "iff": "⇔", "Leftrightarrow": "⇔",
    "mapsto": "↦", "in": "∈", "notin": "∉", "ni": "∋", "subset": "⊂", "subseteq": "⊆",
    "supset": "⊃", "supseteq": "⊇", "parallel": "∥", "perp": "⊥", "mid": "∣", "models": "⊨",
    "vdash": "⊢", "doteq": "≐", "asymp": "≍", "ll": "≪", "gg": "≫", "prec": "≺", "succ": "≻",
    "preceq": "≼", "succeq": "≽", "bowtie": "⋈", "longrightarrow": "⟶", "longleftarrow": "⟵",
    "longleftrightarrow": "⟷", "Longrightarrow": "⟹", "Longleftarrow": "⟸", "Longleftrightarrow": "⟺",
    "rightleftharpoons": "⇌", "leftrightharpoons": "⇋", "rightrightarrows": "⇉",
    "upharpoonright": "↾", "downharpoonright": "⇂", "rightharpoonup": "⇀",
    "rightharpoondown": "⇁", "leftharpoonup": "↼", "leftharpoondown": "↽",
    "hookrightarrow": "↪", "hookleftarrow": "↩", "nearrow": "↗", "searrow": "↘",
    "swarrow": "↙", "nwarrow": "↖", "nmid": "∤", "nparallel": "∦", "nsubseteq": "⊈",
    "nsupseteq": "⊉", "subsetneq": "⊊", "supsetneq": "⊋", "trianglelefteq": "⊴",
    "trianglerighteq": "⊵", "doteqdot": "≑", "fallingdotseq": "≒", "risingdotseq": "≓",
    "circeq": "≗", "triangleq": "≜", "eqcirc": "≖", "bumpeq": "≏", "Bumpeq": "≎",
}

BIGOP_SYMBOLS = {
    "sum": "∑", "prod": "∏", "coprod": "∐", "int": "∫", "oint": "∮", "iint": "∬",
    "iiint": "∭", "iiiint": "⨌", "bigcup": "⋃", "bigcap": "⋂", "bigvee": "⋁",
    "bigwedge": "⋀", "bigoplus": "⨁", "bigotimes": "⨂", "bigodot": "⨀", "biguplus": "⨄",
    "bigsqcup": "⨆",
}
INTEGRAL_BIGOPS = {"int", "oint", "iint", "iiint", "iiiint"}

ACCENT_KINDS = {
    "hat": "hat", "widehat": "hat", "tilde": "tilde", "widetilde": "tilde", "vec": "vec",
    "dot": "dot", "ddot": "ddot", "dddot": "dddot", "ddddot": "ddddot", "bar": "bar",
    "overline": "overline", "underline": "underline", "overbrace": "overbrace",
    "underbrace": "underbrace", "overrightarrow": "overrightarrow", "overleftarrow": "overleftarrow",
    "overleftrightarrow": "overleftrightarrow", "mathring": "mathring", "not": "not",
    "check": "check", "breve": "breve", "acute": "acute", "grave": "grave",
}


def _char(value: str, role: Optional[str] = None) -> Dict[str, Any]:
    node: Dict[str, Any] = {"type": "char", "value": value}
    if role:
        node["role"] = role
    return node


def _chars(value: str, role: Optional[str] = None) -> List[Dict[str, Any]]:
    return [_char(ch, role) for ch in str(value)]


def _text(value: str, role: str = "text") -> Dict[str, Any]:
    return {"type": "text", "text": str(value), "role": role}


def _template(name: str, slots: List[List[Dict[str, Any]]], props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {"type": "template", "template": name, "slots": slots, "props": dict(props or {})}


def _sym_char(name: str) -> Optional[str]:
    if len(name) == 1:
        return name
    if name in GREEK_LOWER:
        return GREEK_LOWER[name]
    if name in GREEK_UPPER:
        return GREEK_UPPER[name]
    if name in CONSTANT_CHARS:
        return CONSTANT_CHARS[name]
    if name in BINOP_CHARS:
        return BINOP_CHARS[name]
    return None


def codec_to_formularly(node: Any, display: bool = True) -> Dict[str, Any]:
    """Convert an equation node from the LaTeX codec AST to the Formularly AST."""
    if node is None:
        children: List[Dict[str, Any]] = []
    elif isinstance(node, list):
        children = []
        for item in node:
            converted = codec_to_formularly(item, display=display)
            children.extend(converted.get("children", [converted]) if converted.get("type") == "math" else [converted])
        return {"version": 1, "type": "math", "style": "display" if display else "inline", "children": children}
    else:
        children = _codec_children(node)

    def wrap(nodes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        flat: List[Dict[str, Any]] = []
        for n in nodes:
            if n.get("type") == "row":
                flat.extend(n.get("children", []))
            elif n is not None:
                flat.append(n)
        return flat

    return {"version": 1, "type": "math", "style": "display" if display else "inline", "children": wrap(children)}


def _as_nodes(node: Any) -> List[Dict[str, Any]]:
    if node is None:
        return []
    if isinstance(node, list):
        out: List[Dict[str, Any]] = []
        for item in node:
            out.extend(_as_nodes(item))
        return out
    if isinstance(node, dict) and node.get("type") == "row":
        return _as_nodes(node.get("args") or node.get("children") or [])
    if isinstance(node, dict):
        return _codec_children(node)
    return _chars(str(node))


def _join_nodes(parts: Sequence[Any], separator: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for index, part in enumerate(parts):
        if index and separator is not None:
            out.append(separator)
        out.extend(_as_nodes(part))
    return out


def _codec_children(node: Dict[str, Any]) -> List[Dict[str, Any]]:
    kind = node.get("type")
    if kind == "num":
        return _chars(str(node.get("value", "")), "number")
    if kind == "sym":
        name = str(node.get("name", ""))
        font = node.get("font")
        role = "variable"
        if font == "bb":
            role = "blackboard"
        elif font == "cal":
            role = "script"
        elif font == "frak":
            role = "fraktur"
        ch = _sym_char(name)
        if ch is not None:
            return [_char(ch, role)]
        return _chars(name, role)
    if kind == "op":
        name = str(node.get("name", ""))
        return [_text(name, "function")]
    if kind == "text":
        return [_text(str(node.get("text", "")), "text")]
    if kind == "add":
        return _join_nodes(node.get("args") or [], _char("+", "operator"))
    if kind == "minus":
        return _join_nodes(node.get("args") or [], _char("-", "operator"))
    if kind == "neg":
        return [_char("-", "operator")] + _as_nodes(node.get("arg"))
    if kind == "mul":
        op = node.get("op", "implicit")
        sep = None
        if op == "cdot":
            sep = _char("·", "operator")
        elif op == "times":
            sep = _char("×", "operator")
        return _join_nodes(node.get("args") or [], sep)
    if kind == "binop":
        symbol = BINOP_CHARS.get(str(node.get("op", "")), str(node.get("op", "")))
        return _as_nodes(node.get("left")) + [_char(symbol, "operator")] + _as_nodes(node.get("right"))
    if kind == "frac":
        frac_kind = str(node.get("kind", "frac"))
        num = _as_nodes(node.get("num"))
        den = _as_nodes(node.get("den"))
        if frac_kind in ("binom", "dbinom", "tbinom"):
            return [_template("binom", [num, den])]
        variant = "slash" if frac_kind in ("slash", "piece") else "bar"
        return [_template("frac", [num, den], {"variant": variant})]
    if kind == "power":
        return [_template("scripts", [_as_nodes(node.get("base")), [], _as_nodes(node.get("exp"))], {"hasSub": False, "hasSup": True})]
    if kind == "subscript":
        return [_template("scripts", [_as_nodes(node.get("base")), _as_nodes(node.get("sub")), []], {"hasSub": True, "hasSup": False})]
    if kind == "subsup":
        return [_template("scripts", [_as_nodes(node.get("base")), _as_nodes(node.get("sub")), _as_nodes(node.get("sup"))], {"hasSub": True, "hasSup": True})]
    if kind == "prescript":
        return [_template("scripts", [_as_nodes(node.get("base")), _as_nodes(node.get("pre_sub")), _as_nodes(node.get("pre_sup"))], {"pre": True, "hasSub": bool(node.get("pre_sub")), "hasSup": bool(node.get("pre_sup"))})]
    if kind == "prime":
        marks = int(node.get("marks", 1) or 1)
        return _as_nodes(node.get("base")) + [_char("′", "symbol") for _ in range(marks)]
    if kind == "factorial":
        double = bool(node.get("double"))
        return _as_nodes(node.get("base")) + [_char("!", "symbol"), _char("!", "symbol")] if double else _as_nodes(node.get("base")) + [_char("!", "symbol")]
    if kind == "sqrt":
        index = node.get("index")
        if index is not None:
            return [_template("root", [_as_nodes(node.get("arg")), _as_nodes(index)], {"index": True})]
        return [_template("root", [_as_nodes(node.get("arg"))], {"index": False})]
    if kind == "delim":
        open_delim = _normalise_delim(node.get("open", "("))
        close_delim = _normalise_delim(node.get("close", ")"))
        body = _as_nodes(node.get("body"))
        middle = node.get("middle")
        slots = [body]
        if middle:
            middle_nodes = _as_nodes(middle)
            if middle_nodes:
                body = body + [_char("|", "operator")] + middle_nodes
                slots = [body]
        return [_template("fence", slots, {"left": open_delim, "right": close_delim})]
    if kind == "matrix":
        env = str(node.get("env", "matrix"))
        fence = {"pmatrix": "paren", "bmatrix": "bracket", "Bmatrix": "brace", "vmatrix": "bar", "Vmatrix": "norm"}.get(env)
        rows = []
        for row in node.get("rows") or []:
            cells = []
            for cell in row:
                cells.append(_as_nodes(cell))
            rows.append(cells)
        matrix_node: Dict[str, Any] = {"type": "matrix", "rows": [{"cells": cells} for cells in rows], "props": {"align": str(node.get("align", "c"))}}
        if fence:
            matrix_node["props"]["fence"] = fence
        return [matrix_node]
    if kind == "bigop":
        name = str(node.get("name", "sum"))
        symbol = BIGOP_SYMBOLS.get(name, "∑")
        limits = "scripts" if name in INTEGRAL_BIGOPS else ("abovebelow" if node.get("limits") == "abovebelow" else "auto")
        slots = [_as_nodes(node.get("body")), _as_nodes(node.get("lower")), _as_nodes(node.get("upper")), [], []]
        return [_template("nary", slots, {"op": symbol, "limits": limits, "integral": name in INTEGRAL_BIGOPS})]
    if kind == "accent":
        name = str(node.get("name", "hat"))
        mapped = ACCENT_KINDS.get(name, name)
        base = _as_nodes(node.get("base"))
        if mapped in ("overline", "underline", "overbrace", "underbrace"):
            return [{"type": "template", "template": "overunder", "slots": [base], "props": {"kind": mapped}}]
        return [_template("accent", [base], {"kind": mapped})]
    if kind == "over":
        name = str(node.get("name", "overset"))
        base = _as_nodes(node.get("base"))
        label = _as_nodes(node.get("label"))
        return [{"type": "template", "template": "overunder", "slots": [base, label], "props": {"kind": name}}]
    if kind == "style":
        style = str(node.get("style", ""))
        body = _as_nodes(node.get("body"))
        if style in ("boxed", "fbox", "colorbox"):
            return [{"type": "box", "slots": [body], "props": {"shape": "rect"}}]
        if style in ("cancel", "bcancel", "xcancel", "strike", "sout"):
            return [{"type": "strike", "slots": [body], "props": {"kind": "single"}}]
        return body
    if kind == "space":
        return [{"type": "space", "width": str(node.get("width", "thin"))}]
    if kind == "rel":
        ops = node.get("ops") or ["="]
        args = node.get("args") or []
        out: List[Dict[str, Any]] = []
        for index, arg in enumerate(args):
            if index > 0:
                op = str(ops[min(index - 1, len(ops) - 1)])
                out.append(_char(RELATION_CHARS.get(op, op), "relation"))
            out.extend(_as_nodes(arg))
        return out
    if kind == "list":
        return _join_nodes(node.get("args") or [], _char(",", "punctuation"))
    if kind == "chem":
        raw = str(node.get("raw", ""))
        return [_template("chem-formula", [_chars(raw)], {"source": raw, "mode": "formula"})]
    if kind == "empty":
        return []
    if kind in ("unknown", "error"):
        raw = str(node.get("raw") or node.get("command") or "")
        return _chars(raw, "text")
    return _chars(str(node.get("raw", "")), "text")


def _normalise_delim(value: Any) -> str:
    text = str(value if value is not None else "").strip()
    mapping = {"\\{": "{", "\\}": "}", "\\lbrace": "{", "\\rbrace": "}", "\\langle": "⟨", "\\rangle": "⟩",
               "\\lfloor": "⌊", "\\rfloor": "⌋", "\\lceil": "⌈", "\\rceil": "⌉", "\\|": "‖",
               "\\Vert": "‖", "\\vert": "|", "\\lvert": "|", "\\rvert": "|", "\\lVert": "‖",
               "\\rVert": "‖", "\\lbrack": "[", "\\rbrack": "]", ".": ""}
    return mapping.get(text, text)


# ---------------------------------------------------------------------------
# Formularly AST -> TDL object tree
# ---------------------------------------------------------------------------

def _char_object(ch: str, mode: str = "mathmode", style_name: Optional[str] = None, embellished: bool = False) -> Dict[str, Any]:
    text = str(ch if ch is not None else "")
    code = ord(text[0]) if text else 0x3F
    return {"type": "char", "category": "char", "code": code, "charText": chr(code),
            "mode": mode, "styleName": style_name, "selectors": [], "embellished": bool(embellished)}


def _text_objects(value: Any, mode: str = "mathmode", embellished: bool = False) -> List[Dict[str, Any]]:
    return [_char_object(ch, mode=mode, embellished=embellished and index == 0)
            for index, ch in enumerate(str(value if value is not None else ""))]


def _char_objects_for(value: Any, mode: str = "mathmode", embellished: bool = False) -> List[Dict[str, Any]]:
    return _text_objects(value, mode=mode, embellished=embellished)


def _conv(nodes: Any, options: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    return _objects_from_sequence(nodes or [], options or {})


def _run_object(style: str, nodes: List[Dict[str, Any]], options: Dict[str, Any]) -> Dict[str, Any]:
    content: List[Dict[str, Any]] = []
    for node in nodes:
        if not node:
            continue
        if node.get("type") == "char":
            content.extend(_char_objects_for(node.get("value", ""), mode="textmode" if style == "text" else "mathmode",
                                            embellished=bool((node.get("props") or {}).get("embellishment"))))
        elif node.get("type") == "text":
            content.extend(_char_objects_for(node.get("text", ""), mode="textmode" if style == "text" else "mathmode"))
        else:
            content.extend(_objects_from_node(node, options))
    selectors = [style]
    if style == "text":
        selectors.append("single")
    return {"type": "run", "category": "container", "selectors": selectors, "contentNodes": content}


def _script_object(sub: Any, sup: Any, options: Dict[str, Any], pre: bool = False) -> Optional[Dict[str, Any]]:
    sub_nodes = _conv(sub, options)
    sup_nodes = _conv(sup, options)
    selectors = ["pre"] if pre else []
    if sub_nodes and sup_nodes:
        return {"type": "subsup", "category": "template", "sequential": True, "selectors": selectors, "slots": [sub_nodes, sup_nodes]}
    if sub_nodes:
        return {"type": "sub", "category": "template", "sequential": True, "selectors": selectors, "slots": [sub_nodes, []]}
    if sup_nodes:
        return {"type": "sup", "category": "template", "sequential": True, "selectors": selectors, "slots": [[], sup_nodes]}
    return None


def _scripts_objects(slots: List[List[Any]], props: Dict[str, Any], options: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    base = slots[0] if len(slots) > 0 else []
    pre = bool(props.get("pre"))
    if props.get("tensor") and len(slots) >= 5:
        pre_script = _script_object(slots[1], slots[2], options, pre=True)
        if pre_script:
            out.append(pre_script)
        out.extend(_conv(base, options))
        post_script = _script_object(slots[3], slots[4], options, pre=False)
        if post_script:
            out.append(post_script)
        return out
    sub = slots[1] if len(slots) > 1 else []
    sup = slots[2] if len(slots) > 2 else []
    script = _script_object(sub, sup, options, pre=pre)
    if not script:
        return _conv(base, options)
    if pre:
        out.append(script)
        out.extend(_conv(base, options))
    else:
        out.extend(_conv(base, options))
        out.append(script)
    return out


NARY_TYPES = {
    "∑": {"type": "sum"}, "∏": {"type": "prod"}, "∐": {"type": "coprod"},
    "⋂": {"type": "inter"}, "⋃": {"type": "union"},
    "∫": {"type": "int", "selectors": []}, "∮": {"type": "int", "selectors": ["c"]},
    "∬": {"type": "int", "selectors": ["2", "c"]}, "∭": {"type": "int", "selectors": ["3", "c"]},
    "∯": {"type": "int", "selectors": ["2", "c"]}, "∰": {"type": "int", "selectors": ["3", "c"]},
    "⨌": {"type": "intop"}, "⋁": {"type": "sumop"}, "⋀": {"type": "sumop"},
    "⨁": {"type": "sumop"}, "⨂": {"type": "sumop"}, "⨀": {"type": "sumop"},
    "⨄": {"type": "sumop"}, "⨆": {"type": "sumop"},
}


def _limits_selector(has_lower: bool, has_upper: bool) -> str:
    if has_lower and has_upper:
        return ""
    if has_lower:
        return "b"
    if has_upper:
        return "t"
    return "nol"


def _operator_objects(op: str, options: Dict[str, Any]) -> List[Dict[str, Any]]:
    import re

    text = str(op or "")
    if re.fullmatch(r"[A-Za-z]{2,}", text):
        return [{"type": "func", "category": "func", "name": text, "selectors": []}]
    return _text_objects(text)


def _nary_objects(slots: List[List[Any]], props: Dict[str, Any], options: Dict[str, Any]) -> List[Dict[str, Any]]:
    body = slots[0] if len(slots) > 0 else []
    lower = slots[1] if len(slots) > 1 else []
    upper = slots[2] if len(slots) > 2 else []
    op = str(props.get("op") or "∑")
    entry = NARY_TYPES.get(op) or {"type": "intop" if props.get("integral") else "sumop", "selectors": []}
    lower_objects = _conv(lower, options)
    upper_objects = _conv(upper, options)
    has_lower = bool(lower_objects)
    has_upper = bool(upper_objects)
    if entry["type"] in ("sumop", "intop"):
        selectors: List[str] = []
        if has_lower and not has_upper:
            selectors.append("b")
        elif not has_lower and has_upper:
            selectors.append("t")
        if props.get("limits") == "scripts" and entry["type"] == "sumop":
            selectors.insert(0, "int")
        op_obj = {"type": entry["type"], "category": "template", "sequential": True, "selectors": selectors,
                  "slots": [[], lower_objects, upper_objects, _operator_objects(op, options)]}
        return [op_obj] + _conv(body, options)
    selectors = []
    if entry["type"] == "int":
        selectors.extend(entry.get("selectors") or [])
        if props.get("limits") == "abovebelow":
            selectors.append("sum")
    elif props.get("limits") == "scripts":
        selectors.append("int")
    limit_sel = _limits_selector(has_lower, has_upper)
    if limit_sel:
        selectors.append(limit_sel)
    return [{"type": entry["type"], "category": "template", "sequential": True, "selectors": selectors,
             "slots": [_conv(body, options), lower_objects, upper_objects]}]


FENCE_TYPES = {
    "(": "paren", ")": "paren", "[": "brack", "]": "brack", "{": "brace", "}": "brace",
    "⟨": "abrack", "⟩": "abrack", "⌊": "floor", "⌋": "floor", "⌈": "ceil", "⌉": "ceil",
    "|": "bar", "‖": "dbar",
}


def _fence_object(props: Dict[str, Any], slots: List[List[Any]], options: Dict[str, Any]) -> List[Dict[str, Any]]:
    left = _normalise_delim(props.get("left"))
    right = _normalise_delim(props.get("right"))
    body_nodes: List[Dict[str, Any]] = []
    if len(slots) <= 1:
        body_nodes.extend(_conv(slots[0] if slots else [], options))
    else:
        for index, slot in enumerate(slots):
            if index > 0:
                body_nodes.extend(_char_objects_for(props.get("middle") or "|"))
            body_nodes.extend(_conv(slot, options))
    fence_type = None
    if left and right and FENCE_TYPES.get(left) and FENCE_TYPES.get(left) == FENCE_TYPES.get(right):
        fence_type = FENCE_TYPES[left]
    elif left and not right and FENCE_TYPES.get(left):
        fence_type = FENCE_TYPES[left]
    elif not left and right and FENCE_TYPES.get(right):
        fence_type = FENCE_TYPES[right]
    if not fence_type:
        out = []
        if left:
            out.extend(_char_objects_for(left))
        out.extend(body_nodes)
        if right:
            out.extend(_char_objects_for(right))
        return out
    selectors = []
    if left and not right:
        selectors.append("l")
    elif not left and right:
        selectors.append("r")
    return [{"type": fence_type, "category": "template", "sequential": True, "selectors": selectors, "slots": [body_nodes]}]


ACCENT_TYPES = {
    "hat": {"type": "hat"}, "widehat": {"type": "hat"}, "tilde": {"type": "tilde"},
    "widetilde": {"type": "tilde"}, "vec": {"type": "vec"}, "overline": {"type": "obar"},
    "bar": {"type": "obar"}, "underline": {"type": "ubar"}, "dot": {"type": "edot", "emb": True},
    "ddot": {"type": "edot", "selectors": ["2"], "emb": True}, "dddot": {"type": "edot", "selectors": ["3"], "emb": True},
    "ddddot": {"type": "edot", "selectors": ["4"], "emb": True}, "check": {"type": "edot", "emb": True},
    "breve": {"type": "eubar", "emb": True}, "acute": {"type": "eprime", "emb": True},
    "grave": {"type": "eprime", "selectors": ["2"], "emb": True}, "overrightarrow": {"type": "vec"},
    "overleftarrow": {"type": "vec", "selectors": ["l"]}, "overleftrightarrow": {"type": "vec", "selectors": ["lr"]},
    "mathring": {"type": "edot", "emb": True}, "not": {"type": "enot", "emb": True},
}


def _accent_object(props: Dict[str, Any], slots: List[List[Any]], options: Dict[str, Any]) -> Optional[List[Dict[str, Any]]]:
    kind = str(props.get("kind") or props.get("name") or "hat")
    base = _conv(slots[0] if slots else [], options)
    entry = ACCENT_TYPES.get(kind)
    if not entry:
        return None
    if entry.get("emb"):
        return [{"type": entry["type"], "category": "emb", "selectors": list(entry.get("selectors") or []),
                 "contentNodes": base, "slots": [base], "sequential": False}]
    return [{"type": entry["type"], "category": "template", "sequential": True,
             "selectors": list(entry.get("selectors") or []), "slots": [base]}]


def _overunder_object(props: Dict[str, Any], slots: List[List[Any]], options: Dict[str, Any]) -> Optional[List[Dict[str, Any]]]:
    kind = str(props.get("kind") or "overline")
    base = slots[0] if len(slots) > 0 else []
    annotation = slots[1] if len(slots) > 1 else []
    if kind == "overline":
        return [{"type": "obar", "category": "template", "sequential": True, "selectors": [], "slots": [_conv(base, options)]}]
    if kind == "underline":
        return [{"type": "ubar", "category": "template", "sequential": True, "selectors": [], "slots": [_conv(base, options)]}]
    if kind == "overbrace":
        return [{"type": "hbrace", "category": "template", "sequential": True, "selectors": ["t"],
                 "slots": [_conv(base, options), _conv(annotation, options)]}]
    if kind == "underbrace":
        return [{"type": "hbrace", "category": "template", "sequential": True, "selectors": [],
                 "slots": [_conv(base, options), _conv(annotation, options)]}]
    if kind in ("overset", "stackrel"):
        return [{"type": "lim", "category": "template", "sequential": True, "selectors": ["t"],
                 "slots": [_conv(base, options), [], _conv(annotation, options)]}]
    if kind == "underset":
        return [{"type": "lim", "category": "template", "sequential": True, "selectors": [],
                 "slots": [_conv(base, options), _conv(annotation, options), []]}]
    if kind == "overleftarrow":
        return [{"type": "vec", "category": "template", "sequential": True, "selectors": ["l"], "slots": [_conv(base, options)]}]
    if kind == "overrightarrow":
        return [{"type": "vec", "category": "template", "sequential": True, "selectors": [], "slots": [_conv(base, options)]}]
    return None


def _arrow_object(props: Dict[str, Any], slots: List[List[Any]], options: Dict[str, Any]) -> List[Dict[str, Any]]:
    kind = str(props.get("kind") or "rightarrow")
    above = _conv(slots[0] if len(slots) > 0 else [], options)
    below = _conv(slots[1] if len(slots) > 1 else [], options)
    selectors = []
    if kind in ("leftarrow", "longleftarrow"):
        selectors.append("l")
    elif kind in ("leftrightarrow", "longleftrightarrow"):
        selectors.append("lr")
    elif kind in ("leftleftarrows", "rightrightarrows"):
        selectors.append("2")
    if above and below:
        selectors.append("tb")
    elif not above and below:
        selectors.append("b")
    return [{"type": "arrow", "category": "template", "sequential": True, "selectors": selectors, "slots": [above, below]}]


def _matrix_object(node: Dict[str, Any], options: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = node.get("rows") or []
    props = node.get("props") or {}
    align = str(props.get("align") or node.get("align") or "c")
    matrows: List[Dict[str, Any]] = []
    for row_index, row in enumerate(rows):
        cells = row if isinstance(row, list) else (row.get("cells") or [])
        cell_objects: List[Dict[str, Any]] = []
        for cell_index, cell in enumerate(cells):
            selectors = [align]
            if cell_index == len(cells) - 1:
                selectors.insert(0, "last")
            cell_nodes = cell if isinstance(cell, list) else [cell]
            cell_objects.append({"type": "matelem", "category": "container", "selectors": selectors,
                                 "contentNodes": _conv(cell_nodes, options)})
        matrows.append({"type": "matrow", "category": "container",
                        "selectors": ["last"] if row_index == len(rows) - 1 else [],
                        "contentNodes": cell_objects})
    matrix_obj = {"type": "matrix", "category": "container",
                  "selectors": [align] if align in ("l", "c", "r") else [], "contentNodes": matrows}
    fence_type = {"paren": "paren", "bracket": "brack", "brace": "brace", "bar": "bar", "norm": "dbar"}.get(str(props.get("fence") or ""))
    if fence_type:
        return [{"type": fence_type, "category": "template", "sequential": True, "selectors": [], "slots": [[matrix_obj]]}]
    return [matrix_obj]


def _pile_object(node: Dict[str, Any], options: Dict[str, Any]) -> List[Dict[str, Any]]:
    props = node.get("props") or {}
    rows = node.get("rows") or []
    align = str(props.get("align") or node.get("align") or "c")
    selectors: List[str] = []
    if props.get("limit") and len(rows) in (2, 3):
        selectors.extend(["lim", str(len(rows))])
        if align in ("l", "c", "r"):
            selectors.append(align)
    else:
        if options.get("topLevel"):
            selectors.append("t")
        if align in ("l", "c", "r", "al"):
            selectors.append(align)
    return [{"type": "pile", "category": "template", "sequential": True, "selectors": selectors,
             "slots": [_conv(row if isinstance(row, list) else [], options) for row in rows]}]


def _template_object(node: Dict[str, Any], options: Dict[str, Any]) -> List[Dict[str, Any]]:
    name = node.get("template") or node.get("type")
    props = node.get("props") or {}
    slots = node.get("slots") if isinstance(node.get("slots"), list) else []
    if name == "frac":
        selectors: List[str] = []
        if props.get("variant") in ("slash", "sl"):
            selectors.append("sl")
        if props.get("small"):
            selectors.append("sm")
        return [{"type": "frac", "category": "template", "sequential": True, "selectors": selectors,
                 "slots": [_conv(slots[0] if len(slots) > 0 else [], options), _conv(slots[1] if len(slots) > 1 else [], options)]}]
    if name == "binom":
        frac = {"type": "frac", "category": "template", "sequential": True, "selectors": [],
                "slots": [_conv(slots[0] if len(slots) > 0 else [], options), _conv(slots[1] if len(slots) > 1 else [], options)]}
        return [{"type": "paren", "category": "template", "sequential": True, "selectors": [], "slots": [[frac]]}]
    if name == "root":
        has_index = props.get("index") is True or (len(slots) > 1 and bool(slots[1]))
        return [{"type": "root", "category": "template", "sequential": True,
                 "selectors": ["nth"] if has_index else [],
                 "slots": ([_conv(slots[0] if len(slots) > 0 else [], options), _conv(slots[1] if len(slots) > 1 else [], options)]
                           if has_index else [_conv(slots[0] if len(slots) > 0 else [], options)])}]
    if name == "scripts":
        return _scripts_objects(slots, props, options)
    if name == "nary":
        return _nary_objects(slots, props, options)
    if name == "fence":
        return _fence_object(props, slots, options)
    if name == "accent":
        built = _accent_object(props, slots, options)
        if built:
            return built
        raise TDLError(f"Unsupported accent \"{props.get('kind') or ''}\" in TDL translation",
                       code="unsupported_node", object=f"accent {props.get('kind') or ''}")
    if name == "overunder":
        built = _overunder_object(props, slots, options)
        if built:
            return built
        raise TDLError(f"Unsupported over/under template \"{props.get('kind') or ''}\" in TDL translation",
                       code="unsupported_node", object=f"overunder {props.get('kind') or ''}")
    if name == "arrow":
        return _arrow_object(props, slots, options)
    if name == "box":
        return [{"type": "box", "category": "template", "sequential": True, "selectors": [],
                 "slots": [_conv(slots[0] if slots else [], options)]}]
    if name == "strike":
        body = _conv(slots[0] if slots else [], options)
        return [{"type": "estrike", "category": "emb", "selectors": ["m"] if props.get("kind") == "double" else [],
                 "contentNodes": body, "slots": [body], "sequential": False}]
    if name == "longdiv":
        has_lower = len(slots) > 1 and bool(slots[1])
        return [{"type": "ldiv", "category": "template", "sequential": True,
                 "selectors": [] if has_lower else ["nq"],
                 "slots": [_conv(slots[0] if slots else [], options), _conv(slots[1] if len(slots) > 1 else [], options)]}]
    if name == "phantom":
        raise TDLError("Phantom templates cannot be expressed as TDL translation rules", code="unsupported_node", object="phantom")
    if name in ("chem-formula", "chem-equation"):
        raise TDLError("Chemistry structures cannot be expressed as TDL translation rules", code="unsupported_node", object=str(name))
    custom = str(name or node.get("type") or "")
    if not custom:
        raise TDLError("Unknown template node in TDL translation", code="unsupported_node", object="template")
    return [{"type": custom, "category": "template", "sequential": True, "selectors": [],
             "slots": [_conv(slot if isinstance(slot, list) else [], options) for slot in slots]}]


def _objects_from_node(node: Any, options: Dict[str, Any]) -> List[Dict[str, Any]]:
    if node is None:
        return []
    if isinstance(node, str):
        return _char_objects_for(node)
    if isinstance(node, list):
        return _objects_from_sequence(node, options)
    kind = node.get("type")
    if kind == "row":
        return _objects_from_sequence(node.get("children") or [], options)
    if kind == "char":
        role = node.get("role")
        return _char_objects_for(node.get("value", node.get("char", "")),
                                 mode="textmode" if role == "text" else "mathmode",
                                 embellished=bool((node.get("props") or {}).get("embellishment")))
    if kind == "text":
        if node.get("role") == "function":
            return [{"type": "func", "category": "func", "name": str(node.get("text", "")), "selectors": []}]
        return _char_objects_for(node.get("text", ""), mode="textmode" if node.get("role") == "text" else "mathmode")
    if kind == "space":
        code = SPACE_CODES.get(str(node.get("width") or "thin"), SPACE_CODES["thin"])
        return [{"type": "char", "category": "char", "code": code, "charText": chr(code),
                 "mode": "mathmode", "styleName": None, "selectors": []}]
    if kind == "matrix":
        return _matrix_object(node, options)
    if kind == "pile":
        return _pile_object(node, options)
    if kind in ("template", "accent", "overunder", "fence", "arrow", "box", "strike"):
        return _template_object(node, options)
    if kind in ("chem-structure", "orbital", "lewis"):
        raise TDLError(f'Node type "{kind}" cannot be expressed as TDL translation rules', code="unsupported_node", object=str(kind))
    raise TDLError(f'Unsupported AST node "{kind or "unknown"}" in TDL translation', code="unsupported_node", object=str(kind or "unknown"))


def _objects_from_sequence(nodes: Any, options: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    items = nodes if isinstance(nodes, list) else [nodes]
    index = 0
    while index < len(items):
        node = items[index]
        if not node:
            index += 1
            continue
        is_text_run = isinstance(node, dict) and (
            (node.get("type") == "text" and node.get("role") != "function")
            or (node.get("type") == "char" and node.get("role") in ("text", "mono", "sans"))
        )
        is_vector_run = isinstance(node, dict) and node.get("type") == "char" and node.get("role") == "vector"
        if is_text_run or is_vector_run:
            style = "vector" if is_vector_run else "text"
            group: List[Dict[str, Any]] = []
            while index < len(items):
                current = items[index]
                if is_vector_run:
                    same = isinstance(current, dict) and current.get("type") == "char" and current.get("role") == "vector"
                else:
                    same = isinstance(current, dict) and (
                        (current.get("type") == "text" and current.get("role") != "function")
                        or (current.get("type") == "char" and current.get("role") in ("text", "mono", "sans"))
                    )
                if not same:
                    break
                group.append(current)
                index += 1
            out.append(_run_object(style, group, options))
            continue
        out.extend(_objects_from_node(node, options))
        index += 1
    return out


def ast_to_tdl_objects(doc_or_node: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Convert a Formularly AST document or node into the TDL object tree."""
    options = dict(options or {})
    if isinstance(doc_or_node, list):
        doc = {"type": "math", "style": "display", "children": doc_or_node}
    elif isinstance(doc_or_node, dict) and doc_or_node.get("type") == "math":
        doc = doc_or_node
    elif isinstance(doc_or_node, dict) and doc_or_node.get("type") == "row":
        doc = {"type": "math", "style": "display", "children": doc_or_node.get("children") or []}
    elif doc_or_node:
        doc = {"type": "math", "style": "display", "children": [doc_or_node]}
    else:
        doc = {"type": "math", "style": "display", "children": []}
    seq_options = dict(options)
    seq_options["topLevel"] = True
    children = _objects_from_sequence(doc.get("children") or [], seq_options)
    selectors: List[str] = []
    if options.get("eqnData") is not None or options.get("eqn_data") is not None:
        selectors.append("eqndata")
    if doc.get("style") == "inline" or options.get("inline"):
        selectors.append("inline")
    return {"type": "eqn", "category": "container", "selectors": selectors, "contentNodes": children, "contentContext": "t"}


# ---------------------------------------------------------------------------
# Input/output format helpers
# ---------------------------------------------------------------------------

def equation_from_source(source: str, fmt: str = "latex", options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Parse LaTeX, MathML or JSON into the Formularly AST."""
    options = dict(options or {})
    fmt = (fmt or "latex").lower()
    display = not options.get("inline")
    text = str(source if source is not None else "").strip()
    if fmt in ("latex", "tex"):
        from ..latexcodec.parser import parse_latex_ast

        codec_ast = parse_latex_ast(text)
        return codec_to_formularly(codec_ast, display=display)
    if fmt in ("mathml", "mml"):
        from ..latexcodec.mathml import from_mathml

        result = from_mathml(text)
        return codec_to_formularly(result.get("ast"), display=display)
    if fmt in ("ast", "json", "eqe"):
        if not text:
            return {"version": 1, "type": "math", "style": "display" if display else "inline", "children": []}
        parsed = json.loads(text)
        if isinstance(parsed, dict) and parsed.get("type") == "math":
            if options.get("inline"):
                parsed["style"] = "inline"
            return parsed
        if isinstance(parsed, dict) and isinstance(parsed.get("doc"), dict) and parsed["doc"].get("type") == "math":
            return parsed["doc"]
        if isinstance(parsed, list):
            return {"version": 1, "type": "math", "style": "display" if display else "inline", "children": parsed}
        if isinstance(parsed, dict):
            return codec_to_formularly(parsed, display=display)
        raise ValueError("Input JSON does not contain an equation AST")
    if fmt == "text":
        return {"version": 1, "type": "math", "style": "display" if display else "inline",
                "children": [{"type": "text", "text": source, "role": "text"}]}
    raise ValueError(f"Unsupported input format: {fmt}")


def equation_to_source(doc: Dict[str, Any], fmt: str = "latex") -> str:
    """Render a Formularly AST as LaTeX, MathML or JSON."""
    fmt = (fmt or "latex").lower()
    if fmt in ("ast", "json", "eqe"):
        return json.dumps(doc, ensure_ascii=False, indent=2)
    if fmt in ("latex", "tex"):
        from ..ast_bridge import js_ast_to_latex

        return js_ast_to_latex(doc)
    if fmt in ("mathml", "mml"):
        from ..ast_bridge import js_ast_to_latex
        from ..latexcodec.mathml import to_mathml
        from ..latexcodec.parser import parse_latex_ast

        latex = js_ast_to_latex(doc)
        codec_ast = parse_latex_ast(latex)
        return to_mathml(codec_ast, display=doc.get("style", "display") != "inline")
    if fmt == "text":
        def collect(node: Any) -> str:
            if isinstance(node, list):
                return "".join(collect(item) for item in node)
            if not isinstance(node, dict):
                return str(node or "")
            if node.get("type") == "char":
                return str(node.get("value", ""))
            if node.get("type") == "text":
                return str(node.get("text", ""))
            out = ""
            for slot in node.get("slots") or []:
                out += collect(slot)
            for key in ("children", "contentNodes"):
                if isinstance(node.get(key), list):
                    out += collect(node[key])
            return out

        return collect(doc)
    raise ValueError(f"Unsupported output format: {fmt}")
