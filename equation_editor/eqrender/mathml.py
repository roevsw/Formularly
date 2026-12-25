"""Presentation MathML subset used by the layout engine.

The renderer deliberately consumes *presentation* MathML (plus a compact OMML
front-end in :mod:`eqrender.omml`), because MathML is the stable boundary
between the editor's content model (the equation AST) and rendering.  This module contains the tiny DOM, attribute helpers, operator
classification and TeX inter-atom spacing table.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional
from lxml import etree as ET

MATHML_NS = "http://www.w3.org/1998/Math/MathML"


@dataclass
class MNode:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list["MNode"] = field(default_factory=list)
    text: str = ""

    def get(self, key: str, default: Optional[str] = None) -> Optional[str]:
        return self.attrs.get(key, default)

    def child(self, tag: str) -> Optional["MNode"]:
        for c in self.children:
            if c.tag == tag:
                return c
        return None

    def kids(self, *tags: str) -> list["MNode"]:
        return [c for c in self.children if c.tag in tags]

    def iter(self):
        yield self
        for c in self.children:
            yield from c.iter()


def localname(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    if ":" in tag:
        return tag.rsplit(":", 1)[1]
    return tag


def _from_etree(el: ET.Element) -> MNode:
    tag = localname(el.tag)
    attrs = {localname(k): (v or "") for k, v in el.attrib.items()}
    children = [_from_etree(c) for c in list(el)]
    text = el.text or ""
    if not children:
        text = "".join(el.itertext())
    return MNode(tag, attrs, children, text)


def parse_mathml(source) -> MNode:
    """Parse a MathML string/bytes/Element into an MNode tree.

    Accepts a full ``<math>`` document or a bare fragment; namespace prefixes
    are irrelevant (matching is by local name).
    """
    if isinstance(source, MNode):
        return source
    if hasattr(source, "tag") and not isinstance(source, (str, bytes)):
        root = _from_etree(source)
    else:
        if isinstance(source, str):
            source = source.encode("utf-8")
        s = source.strip()
        if not s:
            return MNode("math", {}, [MNode("mrow")])
        parser = ET.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)
        try:
            el = ET.fromstring(s, parser=parser)
        except ET.XMLSyntaxError:
            # Bare fragment with multiple roots
            el = ET.fromstring(b"<math>" + s + b"</math>", parser=parser)
        root = _from_etree(el)
    if root.tag != "math":
        root = MNode("math", {}, [root])
    return root


# ---------------------------------------------------------------------------
# Variants / Unicode mathematical alphanumerics
# ---------------------------------------------------------------------------
_FUNCTION_NAMES = {
    "sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan",
    "sinh", "cosh", "tanh", "coth", "sech", "csch", "log", "ln", "lg", "exp",
    "lim", "limsup", "liminf", "max", "min", "sup", "inf", "det", "dim", "ker",
    "deg", "gcd", "lcm", "arg", "hom", "Pr", "mod", "sgn", "rank", "tr", "diag",
}

_DOUBLE_STRUCK_EXC = {"C": "\u2102", "H": "\u210d", "N": "\u2115", "P": "\u2119",
                      "Q": "\u211a", "R": "\u211d", "Z": "\u2124"}
_FRAKTUR_EXC = {"C": "\u212d", "H": "\u210c", "I": "\u2111", "R": "\u211c", "Z": "\u2128"}
_SCRIPT_EXC_UP = {"B": "\u212c", "E": "\u2130", "F": "\u2131", "H": "\u210b", "I": "\u2110",
                  "L": "\u2112", "M": "\u2133", "R": "\u211b"}
_SCRIPT_EXC_LO = {"e": "\u212f", "g": "\u210a", "o": "\u2134"}
_ITALIC_EXC = {"h": "\u210e"}


def map_math_alnum(ch: str, variant: str) -> tuple[str, str]:
    """Map one ASCII letter/digit to its mathematical-alphanumeric codepoint.

    Returns ``(mapped_char, font_style)``.  Unsupported characters are
    returned unchanged with the closest font style.
    """
    v = (variant or "normal").strip().lower()
    style = "regular"
    if v in ("bold",):
        style = "bold"
    elif v in ("italic",):
        style = "italic"
    elif v in ("bold-italic",):
        style = "bolditalic"
    elif v in ("normal", "regular", "double-struck", "fraktur", "script",
              "monospace", "sans-serif"):
        style = "regular"
    elif v in ("bold-sans-serif", "sans-serif-bold"):
        return ch, "bold"
    elif v in ("sans-serif-italic", "sans-serif-oblique"):
        return ch, "italic"
    elif v in ("sans-serif-bold-italic", "bold-sans-serif-italic"):
        return ch, "bolditalic"
    if not (ch.isascii() and (ch.isalpha() or ch.isdigit())):
        return ch, style
    up = ch.isupper()
    if v == "double-struck":
        if up and ch in _DOUBLE_STRUCK_EXC:
            return _DOUBLE_STRUCK_EXC[ch], style
        base = 0x1D538 if up else 0x1D552
        return (chr(base + ord(ch) - (ord("A") if up else ord("a"))), style) if not ch.isdigit() else (chr(0x1D7D8 + ord(ch) - 48), style)
    if v == "fraktur":
        if up and ch in _FRAKTUR_EXC:
            return _FRAKTUR_EXC[ch], style
        base = 0x1D504 if up else 0x1D51E
        return (chr(base + ord(ch) - (ord("A") if up else ord("a"))), style) if not ch.isdigit() else (ch, "bold" if False else style)
    if v == "script":
        if up and ch in _SCRIPT_EXC_UP:
            return _SCRIPT_EXC_UP[ch], style
        if (not up) and ch in _SCRIPT_EXC_LO:
            return _SCRIPT_EXC_LO[ch], style
        base = 0x1D49C if up else 0x1D4B6
        return (chr(base + ord(ch) - (ord("A") if up else ord("a"))), style) if not ch.isdigit() else (ch, style)
    if v == "monospace":
        if ch.isdigit():
            return chr(0x1D7F6 + ord(ch) - 48), style
        base = 0x1D670 if up else 0x1D68A
        return chr(base + ord(ch) - (ord("A") if up else ord("a"))), style
    if v == "sans-serif":
        if ch.isdigit():
            return chr(0x1D7E2 + ord(ch) - 48), style
        base = 0x1D5A0 if up else 0x1D5BA
        return chr(base + ord(ch) - (ord("A") if up else ord("a"))), style
    if v == "bold":
        if ch.isdigit():
            return chr(0x1D7CE + ord(ch) - 48), "bold"
        base = 0x1D400 if up else 0x1D41A
        return chr(base + ord(ch) - (ord("A") if up else ord("a"))), "bold"
    if v == "italic":
        if up:
            return chr(0x1D434 + ord(ch) - 65), "italic"
        if ch in _ITALIC_EXC:
            return _ITALIC_EXC[ch], "italic"
        return chr(0x1D44E + ord(ch) - 97), "italic"
    if v == "bold-italic":
        base = 0x1D468 if up else 0x1D482
        return (chr(base + ord(ch) - (ord("A") if up else ord("a"))), "bolditalic") if not ch.isdigit() else (chr(0x1D7CE + ord(ch) - 48), "bold")
    return ch, style


def token_style(node: MNode) -> str:
    """Default font style for an mi/mn/mo/mtext token."""
    v = node.get("mathvariant")
    if v:
        _, st = map_math_alnum("A", v)
        return st
    if node.tag == "mi":
        t = (node.text or "").strip()
        if len(t) == 1 and t not in _FUNCTION_NAMES:
            return "italic"
        return "regular"
    return "regular"


# ---------------------------------------------------------------------------
# Operator classes and TeX spacing
# ---------------------------------------------------------------------------
LARGE_OPS = set(
    "\u2211\u220f\u2210\u222b\u222c\u222d\u222e\u222f\u2230\u2231\u2232\u2233"
    "\u22c0\u22c1\u22c2\u22c3\u2a00\u2a01\u2a02\u2a03\u2a04\u2a05\u2a06\u2a07"
    "\u2a08\u2a09\u2a0a\u2a0b\u2a0c\u2a0d\u2a0e\u2a0f\u2a10\u2a11\u2a12\u2a13"
    "\u2a14\u2a15\u2a16\u2a17\u2a18\u2a19\u2a1a\u2a1b\u2a1c"
)
FENCES_OPEN = set("([{\u27e8\u2308\u230a\u27e6\u2772\u2980\u2983\u2985\u2987\u2989\u298b\u2e28\u2e42")
FENCES_CLOSE = set(")]}\u27e9\u2309\u230b\u27e7\u2773\u2980\u2984\u2986\u2988\u298a\u298c\u2e29\u2e43")
FENCE_PAIRS = {
    "(": ")", "[": "]", "{": "}", "\u27e8": "\u27e9", "\u2308": "\u2309",
    "\u230a": "\u230b", "\u27e6": "\u27e7", "\u2772": "\u2773", "\u2980": "\u2980",
    "\u2983": "\u2984", "\u2985": "\u2986", "\u2987": "\u2988", "\u2989": "\u298a",
    "\u298b": "\u298c", "\u2e28": "\u2e29", "\u2e42": "\u2e43",
}
BINARY_OPS = set("+\u2212-\u00d7\u00f7\u00b1\u2213\u00b7\u22c5\u2218\u2217\u22c6\u2297\u2295\u2296\u2299\u2229\u222a\u2227\u2228\u2293\u2294\u228e\u22c8\u2240\u2020\u2021")
RELATIONS = set("=<>≤≥≠≈≡≅≃≄≐≑≒≓∼≕≖≗≘≙≚≛≜≝≞≟→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺∈∉∋∌⊂⊃⊆⊇⊄⊅⊈⊉⊊⊋∣∤∥∦⊢⊣⊨⊩⊪⊫⊬⊭⊮⊯≺≻≼≽≾≿⊑⊒⋉⋊⋉⋊⋋⋌≮≯≰≱≲≳≴≵≶≷≸≹")
PUNCT = set(",;:")
ATOM_CLASSES = ("ord", "op", "bin", "rel", "open", "close", "punct", "inner")

# TeXbook Chapter 18 inter-atom spacing table, in 1/18 em units.
# Rows = left atom, columns = right atom: ord op bin rel open close punct inner
_SPACE_TABLE = {
    "ord":   (0, 1, 2, 3, 0, 0, 0, 1),
    "op":    (1, 1, 0, 3, 0, 0, 0, 1),
    "bin":   (2, 2, 2, 2, 2, 2, 2, 2),  # '*' entries; converted bin handled by caller
    "rel":   (3, 3, 0, 0, 0, 0, 0, 3),
    "open":  (0, 0, 2, 0, 0, 0, 0, 0),
    "close": (0, 1, 2, 3, 0, 0, 0, 1),
    "punct": (1, 1, 1, 1, 1, 1, 1, 1),
    "inner": (1, 0, 2, 3, 0, 0, 1, 1),
}


def tex_space_em(left: str, right: str) -> float:
    try:
        mu = _SPACE_TABLE[left][ATOM_CLASSES.index(right)]
    except Exception:
        mu = 0
    return {1: 3.0 / 18.0, 2: 4.0 / 18.0, 3: 5.0 / 18.0}.get(mu, 0.0)


def classify(node: MNode) -> str:
    t = node.tag
    if t == "mo":
        s = (node.text or "").strip()
        if not s:
            return "ord"
        if len(s) == 1:
            if s in LARGE_OPS or node.get("largeop") == "true":
                return "op"
            if s in FENCES_OPEN:
                return "open"
            if s in FENCES_CLOSE:
                return "close"
            if s in PUNCT:
                return "punct"
            if s in RELATIONS:
                return "rel"
            if s in BINARY_OPS:
                return "bin"
        else:
            # multi-character operators (e.g. "mod", "lim", "=>")
            if s in ("lim", "max", "min", "sup", "inf"):
                return "op"
            if s in ("mod",):
                return "bin"
        return "ord"
    if t in ("mfrac", "mtable", "mroot", "msqrt"):
        return "inner"
    if t in ("munder", "mover", "munderover", "mmultiscripts") and node.children:
        base = node.children[0]
        if base.tag == "mo" and ((base.text or "").strip() in LARGE_OPS or base.get("largeop") == "true"):
            return "op"
    return "ord"


def is_fence_open(node: MNode) -> bool:
    return node.tag == "mo" and (node.text or "").strip() in FENCES_OPEN


def is_fence_close(node: MNode) -> bool:
    return node.tag == "mo" and (node.text or "").strip() in FENCES_CLOSE


def parse_length_em(val: Optional[str], default: float = 0.0) -> float:
    """Parse a MathML length (em/ex/px/pt/mu) into em units."""
    if not val:
        return default
    s = str(val).strip().lower()
    try:
        if s.endswith("em"):
            return float(s[:-2])
        if s.endswith("ex"):
            return float(s[:-2]) * 0.45
        if s.endswith("mu"):
            return float(s[:-2]) / 18.0
        if s.endswith("px"):
            return float(s[:-2]) / 16.0
        if s.endswith("pt"):
            return float(s[:-2]) / 12.0
        if s.endswith("%"):
            return float(s[:-1]) / 100.0
        return float(s)
    except ValueError:
        return default


def text_content(node: MNode) -> str:
    out: list[str] = []
    def walk(n: MNode):
        if n.tag in ("annotation", "annotation-xml"):
            return
        if n.text:
            out.append(n.text)
        for c in n.children:
            walk(c)
    walk(node)
    return "".join(out)


# ---------------------------------------------------------------------------
# Serialisation
# ---------------------------------------------------------------------------
def _esc_text(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _esc_attr(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def to_mathml_string(node: MNode, ns: str = MATHML_NS) -> str:
    """Serialise an MNode tree to a MathML string (``m:`` prefix)."""
    def ser(n: MNode, top: bool = False) -> str:
        attrs = ""
        for k, v in n.attrs.items():
            attrs += f' {k}="{_esc_attr(str(v))}"'
        if top:
            attrs += f' xmlns:m="{ns}"'
        open_tag = f"<m:{n.tag}{attrs}"
        if not n.children and not n.text:
            return open_tag + "/>"
        inner = _esc_text(n.text) if not n.children else "".join(ser(c) for c in n.children)
        if n.children and n.text:
            inner = _esc_text(n.text) + inner
        return f"{open_tag}>{inner}</m:{n.tag}>"
    return ser(node, top=True)


def from_mathml_etree(el) -> MNode:
    return _from_etree(el)
