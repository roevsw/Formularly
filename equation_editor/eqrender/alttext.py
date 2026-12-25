"""Accessible text generation for equations.

Two linearisations are produced from the same presentation tree:

* ``spoken``  - natural-language form intended for ``wp:docPr/@descr`` /
  ``<desc>`` and screen readers, e.g. "x equals start fraction negative b plus
  or minus start square root ... end square root over 2 a end fraction".
* ``linear``  - compact Unicode linear form used for ``title``/tooltips, e.g.
  "x = (−b ± √(b² − 4ac)) / (2a)".

Fallback images are only as accessible as their alt text; native OMML is read
structurally by Word/Narrator/JAWS, but every picture fallback must carry the
spoken text (and, where possible, the MathML is kept in package metadata by the
embedding layer for round-trip).
"""
from __future__ import annotations

from typing import Optional

from . import mathml as _M

_SPOKEN_OPS = {
    "=": "equals", "+": "plus", "-": "minus", "\u2212": "minus", "\u00d7": "times",
    "\u00f7": "divided by", "\u00b1": "plus or minus", "\u2213": "minus or plus",
    "\u2264": "less than or equal to", "\u2265": "greater than or equal to",
    "\u2260": "not equal to", "\u2248": "approximately equal to", "\u2261": "identically equal to",
    "<": "less than", ">": "greater than", "\u2192": "right arrow", "\u2190": "left arrow",
    "\u2194": "left-right arrow", "\u21cc": "equilibrium arrow", "\u21d2": "implies",
    "\u21d0": "implied by", "\u21d4": "if and only if", "\u2208": "element of",
    "\u2209": "not an element of", "\u2282": "subset of", "\u2286": "subset of or equal to",
    "\u221e": "infinity", "\u2211": "sum", "\u220f": "product", "\u2210": "coproduct",
    "\u222b": "integral", "\u222c": "double integral", "\u222d": "triple integral",
    "\u222e": "contour integral", "\u221a": "square root", "\u2202": "partial",
    "\u2207": "nabla", "\u2206": "delta", "\u0394": "delta", "\u03c0": "pi",
    "\u03b1": "alpha", "\u03b2": "beta", "\u03b3": "gamma", "\u03b8": "theta",
    "\u03bb": "lambda", "\u03bc": "mu", "\u03c3": "sigma", "\u03c6": "phi",
    "\u2192": "right arrow", "\u21cc": "equilibrium arrow", "\u00b7": "dot",
    "\u22c5": "dot", "\u00b0": "degrees", "\u2032": "prime", "\u2033": "double prime",
    "\u2229": "intersection", "\u222a": "union", "\u2295": "direct sum",
    "\u2297": "tensor product", "\u00ac": "not", "\u2227": "and", "\u2228": "or",
    "\u2200": "for all", "\u2203": "there exists", "\u2205": "empty set",
    "\u211d": "R", "\u2102": "C", "\u2124": "Z", "\u2115": "N", "\u211a": "Q",
}
_WORD_UNITS = {
    "°": " degrees", "′": " prime", "″": " double prime", "″": " double prime",
}
_ACCENT_SPOKEN = {
    "\u02c6": "hat", "^": "hat", "\u02dc": "tilde", "~": "tilde", "\u00af": "bar",
    "\u203e": "bar", "_": "bar", "\u2192": "vector", "\u20d7": "vector", "\u2190": "left vector",
    "\u2194": "vector", "\u02d9": "dot", "\u00a8": "double dot", "\u02c7": "check",
    "\u02d8": "breve", "\u02da": "ring", "\u00b4": "acute", "`": "grave",
    "\u2032": "prime", "\u2033": "double prime", "\u2034": "triple prime",
    "\u23de": "overbrace", "\u23df": "underbrace", "\u23e0": "overbracket",
    "\u23e1": "underbracket", "\u23b4": "overbracket", "\u23b5": "underbracket",
}


def _clean(s: str) -> str:
    return " ".join(s.split())


class _Spoken:
    def __init__(self):
        self.parts: list[str] = []

    def emit(self, s: str):
        s = s.strip()
        if s:
            self.parts.append(s)

    def walk(self, n: _M.MNode):
        t = n.tag
        if t in ("annotation", "annotation-xml", "mspace", "maligngroup", "malignmark"):
            return
        if t == "math":
            for c in n.children:
                self.walk(c)
            return
        if t == "semantics":
            for c in n.children:
                if c.tag not in ("annotation", "annotation-xml"):
                    self.walk(c)
                    return
            return
        if t in ("mrow", "mstyle", "mpadded", "maction", "merror", "mphantom"):
            for c in n.children:
                self.walk(c)
            return
        if t == "mi":
            txt = (n.text or "").strip()
            if len(txt) == 1 and txt in _SPOKEN_OPS and not txt.isalnum():
                self.emit(_SPOKEN_OPS[txt])
            else:
                self.emit(txt)
            return
        if t in ("mn", "mtext", "ms"):
            self.emit(_clean(n.text or ""))
            return
        if t == "mo":
            txt = (n.text or "").strip()
            if not txt:
                return
            if txt in _SPOKEN_OPS:
                self.emit(_SPOKEN_OPS[txt])
            elif txt in (",", ";"):
                self.parts.append(txt)
            elif txt.isalnum():
                self.emit(txt)
            else:
                # Spoken names for unknown symbols: keep the character, but
                # separate it so screen readers do not merge tokens.
                self.emit(txt)
            return
        if t == "mfrac":
            self.emit("start fraction")
            self._child(n, 0)
            self.emit("over")
            self._child(n, 1)
            self.emit("end fraction")
            return
        if t == "msqrt":
            self.emit("start square root")
            for c in n.children:
                self.walk(c)
            self.emit("end square root")
            return
        if t == "mroot":
            self.emit("start root")
            self._child(n, 1, label="index")
            self.emit("of")
            self._child(n, 0)
            self.emit("end root")
            return
        if t in ("msup", "msub", "msubsup"):
            self._child(n, 0)
            if t in ("msub", "msubsup"):
                self.emit("subscript")
                self._child(n, 1)
                if t == "msubsup":
                    self.emit("superscript")
                    self._child(n, 2)
            else:
                self.emit("superscript")
                self._child(n, 1)
            return
        if t in ("munder", "mover", "munderover"):
            kids = [c for c in n.children if c.tag not in ("annotation", "annotation-xml")]
            if t in ("mover", "munder") and len(kids) > 1:
                acc = (kids[1].text or "").strip()
                if len(acc) == 1 and acc in _ACCENT_SPOKEN:
                    self.walk(kids[0])
                    self.emit(_ACCENT_SPOKEN[acc])
                    return
            self._child(n, 0)
            if t == "munder":
                self.emit("with lower limit")
                self._child(n, 1)
            elif t == "mover":
                self.emit("with upper limit")
                self._child(n, 1)
            else:
                self.emit("from")
                self._child(n, 1)
                self.emit("to")
                self._child(n, 2)
            return
        if t == "mmultiscripts":
            self.walk(n.children[0]) if n.children else None
            self.emit("with scripts")
            for c in n.children[1:]:
                self.walk(c)
            return
        if t == "mfenced":
            op = n.get("open", "(")
            cl = n.get("close", ")")
            self.emit("open " + ({"(": "parenthesis", "[": "bracket", "{": "brace"}.get(op, op)))
            for c in n.children:
                self.walk(c)
            self.emit("close " + ({"(": "parenthesis", ")": "parenthesis", "]": "bracket", "}": "brace"}.get(cl, cl)))
            return
        if t == "mtable":
            rows = [c for c in n.children if c.tag in ("mtr", "mlabeledtr")]
            self.emit("matrix")
            for i, r in enumerate(rows, 1):
                self.emit(f"row {i}")
                for j, cell in enumerate([c for c in r.children if c.tag == "mtd"]):
                    if j:
                        self.emit("comma")
                    self.walk(cell)
            self.emit("end matrix")
            return
        if t == "menclose":
            notation = n.get("notation") or "box"
            self.emit(f"enclosed {notation}")
            for c in n.children:
                self.walk(c)
            return
        # generic
        for c in n.children:
            self.walk(c)
        if not n.children and n.text:
            self.emit(_clean(n.text))

    def _child(self, n: _M.MNode, idx: int, label: str = ""):
        kids = [c for c in n.children if c.tag not in ("annotation", "annotation-xml")]
        if idx < len(kids):
            self.walk(kids[idx])


def alt_text(source, style: str = "spoken", max_len: Optional[int] = None) -> str:
    """Return an accessible linearisation of an MNode / MathML / OMML string."""
    if isinstance(source, str) and "officeDocument/2006/math" in source:
        from .omml import omml_to_mathml_node
        node = omml_to_mathml_node(source)
    elif isinstance(source, (bytes, bytearray)) and b"officeDocument/2006/math" in source:
        from .omml import omml_to_mathml_node
        node = omml_to_mathml_node(bytes(source))
    else:
        node = _M.parse_mathml(source)
    if style == "linear":
        out = _linear(node)
    else:
        sp = _Spoken()
        sp.walk(node)
        out = " ".join(sp.parts)
        out = _clean(out.replace(" ,", ",").replace(" .", "."))
    # Preserve the case of mathematical identifiers; only add final punctuation.
    if out and out[-1] not in ".?!":
        out += "."
    if max_len and len(out) > max_len:
        out = out[: max_len - 1].rstrip() + "\u2026"
    return out


def _linear(n: _M.MNode) -> str:
    """Compact Unicode linear form (good for title/tooltips)."""
    t = n.tag
    if t in ("annotation", "annotation-xml", "mspace"):
        return ""
    if t in ("math", "mrow", "mstyle", "mpadded", "maction", "merror", "mphantom", "semantics"):
        kids = [c for c in n.children if c.tag not in ("annotation", "annotation-xml")]
        if t == "semantics":
            kids = kids[:1]
        return _join_linear([_linear(c) for c in kids])
    if t in ("mi", "mn", "mtext", "ms"):
        return (n.text or "").strip()
    if t == "mo":
        return (n.text or "").strip()
    if t == "mfrac":
        kids = [c for c in n.children if c.tag not in ("annotation", "annotation-xml")]
        a = _linear(kids[0]) if kids else ""
        b = _linear(kids[1]) if len(kids) > 1 else ""
        return f"({a})/({b})"
    if t == "msqrt":
        inner = _join_linear([_linear(c) for c in n.children])
        return f"\u221a({inner})"
    if t == "mroot":
        kids = [c for c in n.children if c.tag not in ("annotation", "annotation-xml")]
        a = _linear(kids[0]) if kids else ""
        b = _linear(kids[1]) if len(kids) > 1 else ""
        return f"\u221a[{b}]({a})"
    if t in ("msup", "msub", "msubsup"):
        kids = [c for c in n.children if c.tag not in ("annotation", "annotation-xml")]
        base = _linear(kids[0]) if kids else ""
        if t == "msup":
            return f"{base}^{_wrap(_linear(kids[1])) if len(kids) > 1 else ''}"
        if t == "msub":
            return f"{base}_{_wrap(_linear(kids[1])) if len(kids) > 1 else ''}"
        return (f"{base}_{_wrap(_linear(kids[1])) if len(kids) > 1 else ''}"
                f"^{_wrap(_linear(kids[2])) if len(kids) > 2 else ''}")
    if t in ("munder", "mover", "munderover"):
        kids = [c for c in n.children if c.tag not in ("annotation", "annotation-xml")]
        base = _linear(kids[0]) if kids else ""
        if t == "munder" and len(kids) > 1:
            return f"{base}_{{{_linear(kids[1])}}}"
        if t == "mover" and len(kids) > 1:
            return f"{base}^{{{_linear(kids[1])}}}"
        if len(kids) > 2:
            return f"{base}_{{{_linear(kids[1])}}}^{{{_linear(kids[2])}}}"
        return base
    if t == "mfenced":
        op = n.get("open", "(")
        cl = n.get("close", ")")
        sep = (n.get("separators", ",") or ",")[0]
        return op + sep.join(_linear(c) for c in n.children) + cl
    if t == "mtable":
        rows = [c for c in n.children if c.tag in ("mtr", "mlabeledtr")]
        return "[" + "; ".join(", ".join(_linear(c) for c in r.children if c.tag == "mtd") for r in rows) + "]"
    if t == "menclose":
        return _join_linear([_linear(c) for c in n.children])
    if t == "mmultiscripts":
        return _join_linear([_linear(c) for c in n.children])
    return _join_linear([_linear(c) for c in n.children]) if n.children else (n.text or "").strip()


def _wrap(s: str) -> str:
    s = s.strip()
    return s if len(s) <= 1 else "(" + s + ")"


def _join_linear(parts: list[str]) -> str:
    out = ""
    for p in parts:
        if not p:
            continue
        if out and p not in (",", ";", ".", ")", "]", "}") and out[-1] not in ("(", "[", "{"):
            # add spaces around relations/operators; keep simple letters adjacent
            if p in ("=", "+", "\u2212", "-", "\u00b1", "<", ">", "\u2264", "\u2265", "\u2260", "\u2192", "\u21cc", "\u00d7", "\u00f7") or out[-1] in ("=", "+", "\u2212", "-", "\u00b1", "\u00d7", "\u00f7", ",", ";"):
                out += " "
        out += p
    return out
