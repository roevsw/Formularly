"""LaTeX serialiser for the Formularly AST.

Pure-Python port of the editor's AST-to-LaTeX conversion, used for record
metadata, search text and fixture comparisons.  The output matches the
conventions of ``equation_editor/ast_bridge.py``.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

from .astmodel import normalize_math

_GREEK_NAMES = {
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon",
    "ζ": "zeta", "η": "eta", "θ": "theta", "ι": "iota", "κ": "kappa",
    "λ": "lambda", "μ": "mu", "ν": "nu", "ξ": "xi", "π": "pi", "ρ": "rho",
    "σ": "sigma", "τ": "tau", "υ": "upsilon", "φ": "phi", "χ": "chi",
    "ψ": "psi", "ω": "omega", "Γ": "Gamma", "Δ": "Delta", "Θ": "Theta",
    "Λ": "Lambda", "Ξ": "Xi", "Π": "Pi", "Σ": "Sigma", "Φ": "Phi",
    "Ψ": "Psi", "Ω": "Omega",
}
_SYMBOL_NAMES = {
    "∞": r"\infty", "∂": r"\partial", "∇": r"\nabla", "±": r"\pm",
    "∓": r"\mp", "×": r"\times", "÷": r"\div", "≤": r"\le", "≥": r"\ge",
    "≠": r"\ne", "≈": r"\approx", "≡": r"\equiv", "∈": r"\in",
    "∉": r"\notin", "⊂": r"\subset", "⊆": r"\subseteq", "∪": r"\cup",
    "∩": r"\cap", "→": r"\to", "←": r"\leftarrow", "↔": r"\leftrightarrow",
    "⇒": r"\Rightarrow", "⇐": r"\Leftarrow", "⇔": r"\Leftrightarrow",
    "∑": r"\sum", "∏": r"\prod", "∫": r"\int", "∮": r"\oint", "∬": r"\iint",
    "∭": r"\iiint", "√": r"\sqrt", "·": r"\cdot", "−": "-", "′": r"\prime",
    "…": r"\ldots", "⋯": r"\cdots", "ℝ": r"\mathbb{R}", "ℂ": r"\mathbb{C}",
    "ℤ": r"\mathbb{Z}", "ℕ": r"\mathbb{N}", "ℚ": r"\mathbb{Q}", "ℏ": r"\hbar",
    "ℓ": r"\ell", "⟨": r"\langle", "⟩": r"\rangle", "⌊": r"\lfloor",
    "⌋": r"\rfloor", "⌈": r"\lceil", "⌉": r"\rceil",
}

_NARY_NAMES = {
    "∑": "sum", "∏": "prod", "∐": "coprod", "∫": "int", "∬": "iint",
    "∭": "iiint", "∮": "oint", "⋃": "bigcup", "⋂": "bigcap",
    "⨁": "bigoplus", "⨂": "bigotimes",
}

_FENCE_NAMES = {"{": r"\{", "}": r"\}", "⟨": r"\langle", "⟩": r"\rangle",
                "⌊": r"\lfloor", "⌋": r"\rfloor", "⌈": r"\lceil",
                "⌉": r"\rceil", "‖": r"\|", "": "."}

_CHEM_ARROWS = {"rightarrow": "->", "leftarrow": "<-", "leftrightarrow": "<->",
                "equilibrium": "<=>", "Rightarrow": "=>", "Leftarrow": "<=",
                "Leftrightarrow": "<->", "longrightarrow": "-->",
                "Longrightarrow": "=>"}


def _char(n: Dict[str, Any]) -> str:
    ch = n.get("value") or ""
    role = n.get("role") or ""
    if ch in _GREEK_NAMES:
        return "\\" + _GREEK_NAMES[ch]
    if ch in _SYMBOL_NAMES:
        return _SYMBOL_NAMES[ch]
    if ch in "{}^_&%#$":
        return "\\" + ch
    if n.get("style") == "bold" or role in ("vector", "matrix"):
        return r"\mathbf{" + ch + "}"
    if n.get("style") == "italic":
        return r"\mathit{" + ch + "}"
    if role == "blackboard":
        return r"\mathbb{" + ch + "}"
    if role == "fraktur":
        return r"\mathfrak{" + ch + "}"
    if role == "script":
        return r"\mathcal{" + ch + "}"
    if role == "mono":
        return r"\mathtt{" + ch + "}"
    if role == "sans":
        return r"\mathsf{" + ch + "}"
    return ch


def _seq(nodes: Optional[Iterable[Any]]) -> str:
    return "".join(_node(n) for n in (nodes or []))


def _slots(n: Dict[str, Any]) -> List[List[Any]]:
    return [list(s or []) for s in (n.get("slots") or [])]


def _fence(n: Dict[str, Any]) -> str:
    p = n.get("props") or {}
    slots = _slots(n)
    left = p.get("left", "(")
    right = p.get("right", ")")
    ml = lambda d: _FENCE_NAMES.get(d, d)
    if len(slots) > 1:
        body = (" \\middle" + ml(p.get("middle", "|")) + " ").join(_seq(s) for s in slots)
    else:
        body = _seq(slots[0] if slots else [])
    return r"\left" + ml(left) + " " + body + r" \right" + ml(right)


def _node(n: Optional[Dict[str, Any]]) -> str:
    if not n or not isinstance(n, dict):
        return ""
    t = n.get("type")
    if t in ("math", "row"):
        return _seq(n.get("children"))
    if t == "char":
        return _char(n)
    if t == "text":
        return r"\text{" + (n.get("text") or "") + "}"
    if t == "space":
        return {"thin": r"\,", "medium": r"\:", "thick": r"\;",
                "quad": r"\quad ", "negthin": r"\!"}.get(n.get("width"), " ")
    if t == "template":
        name = n.get("template")
        p = n.get("props") or {}
        slots = _slots(n)
        S = lambda i: _seq(slots[i] if i < len(slots) else [])
        if name == "frac":
            v = p.get("variant") or "bar"
            if v == "slash":
                return rf"\slashfrac{{{S(0)}}}{{{S(1)}}}"
            if v == "beveled":
                return rf"\bevelfrac{{{S(0)}}}{{{S(1)}}}"
            if v == "piece":
                return rf"\tfrac{{{S(0)}}}{{{S(1)}}}"
            return rf"\frac{{{S(0)}}}{{{S(1)}}}"
        if name == "mixed":
            return S(0) + rf"\frac{{{S(1)}}}{{{S(2)}}}"
        if name == "binom":
            return rf"\binom{{{S(0)}}}{{{S(1)}}}"
        if name == "root":
            if p.get("index") or len(slots) > 1:
                return rf"\sqrt[{S(1)}]{{{S(0)}}}"
            return rf"\sqrt{{{S(0)}}}"
        if name == "longdiv":
            return rf"\longdiv{{{S(0)}}}{{{S(1)}}}"
        if name == "scripts":
            base = S(0)
            if p.get("tensor") or (p.get("pre") and len(slots) >= 5):
                return rf"\tensor{{{base}}}{{{S(1)}}}{{{S(2)}}}{{{S(3)}}}{{{S(4)}}}"
            if p.get("pre"):
                return rf"\prescript{{{S(2)}}}{{{S(1)}}}{{{base}}}"
            out = base
            if S(1):
                out += "_{" + S(1) + "}"
            if S(2):
                out += "^{" + S(2) + "}"
            return out
        if name == "nary":
            op = p.get("op") or "∑"
            if op in _NARY_NAMES:
                cmd = "\\" + _NARY_NAMES[op]
            else:
                cmd = r"\mathop{" + op + "}"
            out = cmd
            if S(1):
                out += "_{" + S(1) + "}"
            if S(2):
                out += "^{" + S(2) + "}"
            if S(0):
                out += " " + S(0)
            return out
        if name == "fence":
            return _fence(n)
        if name == "cases":
            return r"\begin{cases} " + r" \\ ".join(S(i) for i in range(len(slots))) + r" \end{cases}"
        if name in ("accent", "overunder", "arrow", "box", "strike"):
            return _node({**n, "type": name})
        if name in ("chem-formula", "chem-equation"):
            return r"\ce{" + _chem_latex_payload(slots[0] if slots else []) + "}"
        if name == "phantom":
            return r"\phantom{" + S(0) + "}"
        return "".join(S(i) for i in range(len(slots)))
    if t == "accent":
        p = n.get("props") or {}
        kind = p.get("kind") or n.get("kind") or "hat"
        slots = _slots(n)
        base = _seq(slots[0] if slots else [])
        cmd = {
            "ddot": "ddot", "dddot": "dddot", "hat": "hat", "widehat": "widehat",
            "tilde": "tilde", "widetilde": "widetilde", "bar": "bar", "vec": "vec",
            "check": "check", "breve": "breve", "ring": "mathring",
            "overrightarrow": "overrightarrow", "overleftarrow": "overleftarrow",
            "overleftrightarrow": "overleftrightarrow", "underdot": "dotunder",
            "undertilde": "undertilde",
        }.get(kind, "hat")
        if kind == "not":
            return r"\not{" + base + "}"
        return "\\" + cmd + "{" + base + "}"
    if t == "overunder":
        p = n.get("props") or {}
        kind = p.get("kind") or n.get("kind") or "overline"
        slots = _slots(n)
        base = _seq(slots[0] if slots else [])
        label = _seq(slots[1] if len(slots) > 1 else [])
        if kind == "overbrace":
            return r"\overbrace{" + base + "}" + ("^{" + label + "}" if label else "")
        if kind == "underbrace":
            return r"\underbrace{" + base + "}" + ("_{" + label + "}" if label else "")
        if kind in ("overset", "underset", "stackrel"):
            return "\\" + kind + "{" + label + "}{" + base + "}"
        cmd = {"overarrow": "overrightarrow", "underarrow": "underrightarrow",
               "overline": "overline", "underline": "underline"}.get(kind, "overline")
        return "\\" + cmd + "{" + base + "}"
    if t == "fence":
        return _fence(n)
    if t == "arrow":
        p = n.get("props") or {}
        kind = p.get("kind") or "rightarrow"
        slots = _slots(n)
        above = _seq(slots[0] if slots else [])
        below = _seq(slots[1] if len(slots) > 1 else [])
        cmd = {"rightarrow": "xrightarrow", "leftarrow": "xleftarrow",
               "leftrightarrow": "xleftrightarrow", "Rightarrow": "xRightarrow",
               "Leftarrow": "xLeftarrow", "Leftrightarrow": "xLeftrightarrow",
               "mapsto": "xmapsto", "equilibrium": "xrightleftharpoons"}.get(kind, "xrightarrow")
        return "\\" + cmd + (f"[{below}]" if below else "") + "{" + above + "}"
    if t == "box":
        slots = _slots(n)
        return r"\boxed{" + _seq(slots[0] if slots else []) + "}"
    if t == "strike":
        slots = _slots(n)
        return r"\cancel{" + _seq(slots[0] if slots else []) + "}"
    if t == "matrix":
        rows = n.get("rows") or []
        p = n.get("props") or {}
        body = r" \\ ".join(
            " & ".join(_seq(c) for c in ((r.get("cells") if isinstance(r, dict) else r) or []))
            for r in rows)
        if p.get("env") == "cases":
            return r"\begin{cases} " + body + r" \end{cases}"
        if p.get("env") == "aligned":
            return r"\begin{aligned} " + body + r" \end{aligned}"
        env = {"paren": "pmatrix", "bracket": "bmatrix", "brace": "Bmatrix",
               "braceLeft": "matrix", "bar": "vmatrix", "norm": "Vmatrix"}.get(p.get("fence"), "matrix")
        if p.get("fence") == "braceLeft":
            return r"\left\{ \begin{matrix} " + body + r" \end{matrix} \right."
        return "\\begin{" + env + "} " + body + " \\end{" + env + "}"
    if t == "pile":
        body = r" \\ ".join(_seq(r) for r in (n.get("rows") or []))
        align = (n.get("props") or {}).get("align") or n.get("align") or "c"
        if align == "al":
            return r"\begin{aligned} " + body + r" \end{aligned}"
        if align in ("l", "r"):
            return "\\begin{array}{" + align + "} " + body + " \\end{array}"
        return r"\begin{gathered} " + body + r" \end{gathered}"
    if t == "chem-structure":
        return r"\chemfig{" + ((n.get("props") or {}).get("smiles") or "") + "}"
    if t == "orbital":
        return r"\orbital{" + ((n.get("props") or {}).get("config") or "") + "}"
    if t == "lewis":
        return r"\ce{[" + ((n.get("props") or {}).get("element") or "O") + "]}"
    return ""


def _chem_arrow_raw(n: Dict[str, Any]) -> str:
    slots = [list(x or []) for x in (n.get("slots") or [])]
    above = _chem_raw(slots[0] if len(slots) > 0 else [])
    below = _chem_raw(slots[1] if len(slots) > 1 else [])
    out = _CHEM_ARROWS.get((n.get("props") or {}).get("kind"), "->")
    if above:
        out += "[" + above + "]"
    if below:
        out += "[" + below + "]"
    return out


def _chem_raw(nodes: Optional[Iterable[Dict[str, Any]]]) -> str:
    out = ""
    for n in nodes or []:
        if not isinstance(n, dict):
            continue
        t = n.get("type")
        if t == "char":
            out += "-" if n.get("value") == "−" else (n.get("value") or "")
        elif t == "text":
            out += n.get("text") or ""
        elif t == "space":
            out += " "
        elif t == "arrow" or (t == "template" and n.get("template") == "arrow"):
            out += _chem_arrow_raw(n)
        elif t == "template":
            s = [list(x or []) for x in (n.get("slots") or [])]
            if n.get("template") == "scripts":
                p = n.get("props") or {}
                base = _chem_raw(s[0] if s else [])
                sub = _chem_raw(s[1] if len(s) > 1 else [])
                sup = _chem_raw(s[2] if len(s) > 2 else [])
                if p.get("pre"):
                    out += f"^{{{sup}}}" + (f"_{{{sub}}}" if sub else "") + base
                else:
                    out += base + (f"_{{{sub}}}" if sub else "") + (f"^{{{sup}}}" if sup else "")
            elif n.get("template") in ("chem-formula", "chem-equation"):
                out += _chem_raw(s[0] if s else [])
            else:
                out += _chem_raw([x for sl in s for x in sl])
        elif t == "row":
            out += _chem_raw(n.get("children"))
    return out


def _chem_latex_payload(nodes: Optional[Iterable[Dict[str, Any]]]) -> str:
    raw = _chem_raw(nodes)
    out: List[str] = []
    depth = 0
    for ch in raw:
        if ch == "{":
            depth += 1
            out.append(ch)
        elif ch == "}":
            depth = max(0, depth - 1)
            out.append(ch)
        elif ch == "+" and depth == 0:
            out.append(" + ")
        else:
            out.append(ch)
    return re.sub(r"\s+", " ", "".join(out)).strip()


def ast_to_latex(ast: Any) -> str:
    return _node(normalize_math(ast)).strip()


__all__ = ["ast_to_latex"]
