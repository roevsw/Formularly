"""Presentation MathML serialisation and parsing for the Formularly AST.

``to_mathml`` writes MathML Core (the browser-facing subset defined by the
W3C MathML Core Candidate Recommendation) by default, encoding text variants
with Unicode Mathematical Alphanumeric Symbols instead of the legacy
``mathvariant`` attribute.  ``mode="full"`` keeps the MathML 3 attributes for
tools that still expect them.  Both modes can include a lossless
``<annotation encoding="application/x-equation-editor+json">`` carrying the
canonical AST.

``parse_mathml`` reads either that annotated form (lossless) or plain
third-party presentation MathML (structural conversion).  It uses only the
standard library XML parser.
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from . import ast as A

MATHML_NS = "http://www.w3.org/1998/Math/MathML"
ANNOTATION_ENCODING = "application/x-equation-editor+json"
ALT_ANNOTATION_ENCODING = "application/x-formularly-ast+json"

CORE_ELEMENTS = frozenset((
    "annotation", "annotation-xml", "maction", "math", "merror", "mfrac", "mi",
    "mmultiscripts", "mn", "mo", "mover", "mpadded", "mphantom", "mprescripts",
    "mroot", "mrow", "ms", "mspace", "msqrt", "mstyle", "msub", "msubsup", "msup",
    "mtable", "mtd", "mtext", "mtr", "munder", "munderover", "semantics",
))

# ---------------------------------------------------------------------------
# Unicode Mathematical Alphanumeric Symbols
# ---------------------------------------------------------------------------

_ALNUM_BASES = {
    "bold": (0x1D400, 0x1D41A, 0x1D7CE),
    "italic": (0x1D434, 0x1D44E, None),
    "bold-italic": (0x1D468, 0x1D482, 0x1D7CE),
    "script": (0x1D49C, 0x1D4B6, None),
    "bold-script": (0x1D4D0, 0x1D4EA, None),
    "fraktur": (0x1D504, 0x1D51E, None),
    "double-struck": (0x1D538, 0x1D552, 0x1D7D8),
    "bold-fraktur": (0x1D56C, 0x1D586, None),
    "sans-serif": (0x1D5A0, 0x1D5BA, 0x1D7E2),
    "sans-serif-bold": (0x1D5D4, 0x1D5EE, 0x1D7EC),
    "sans-serif-italic": (0x1D608, 0x1D622, None),
    "sans-serif-bold-italic": (0x1D63C, 0x1D656, None),
    "monospace": (0x1D670, 0x1D68A, 0x1D7F6),
}
_ALNUM_EXCEPTIONS = {
    ("italic", "h"): "\u210e",
    ("script", "B"): "\u212c", ("script", "E"): "\u2130", ("script", "F"): "\u2131",
    ("script", "H"): "\u210b", ("script", "I"): "\u2110", ("script", "L"): "\u2112",
    ("script", "M"): "\u2133", ("script", "R"): "\u211b",
    ("script", "e"): "\u212f", ("script", "g"): "\u210a", ("script", "o"): "\u2134",
    ("fraktur", "C"): "\u212d", ("fraktur", "H"): "\u210c", ("fraktur", "I"): "\u2111",
    ("fraktur", "R"): "\u211c", ("fraktur", "Z"): "\u2128",
    ("double-struck", "C"): "\u2102", ("double-struck", "H"): "\u210d",
    ("double-struck", "N"): "\u2115", ("double-struck", "P"): "\u2119",
    ("double-struck", "Q"): "\u211a", ("double-struck", "R"): "\u211d",
    ("double-struck", "Z"): "\u2124",
}
# Greek capitals U+0391..U+03A9 and lowercase U+03B1..U+03C9 in the six
# styles that Unicode provides for Greek.
_GREEK_BASES = {
    "bold": (0x1D6A8, 0x1D6C2),
    "italic": (0x1D6E2, 0x1D6FC),
    "bold-italic": (0x1D71C, 0x1D736),
    "sans-serif-bold": (0x1D756, 0x1D770),
    "sans-serif-bold-italic": (0x1D790, 0x1D7AA),
}


def _build_alnum_tables() -> Tuple[Dict[Tuple[str, str], str], Dict[str, Tuple[str, str]]]:
    forward: Dict[Tuple[str, str], str] = {}
    inverse: Dict[str, Tuple[str, str]] = {}
    for variant, (upper, lower, digit) in _ALNUM_BASES.items():
        for i in range(26):
            for base, code in ((chr(ord("A") + i), upper), (chr(ord("a") + i), lower)):
                mapped = _ALNUM_EXCEPTIONS.get((variant, base), chr(code + i))
                forward[(variant, base)] = mapped
                inverse[mapped] = (base, variant)
        if digit is not None:
            for i in range(10):
                ch = chr(ord("0") + i)
                mapped = chr(digit + i)
                forward[(variant, ch)] = mapped
                inverse[mapped] = (ch, variant)
    for variant, (upper, lower) in _GREEK_BASES.items():
        for i in range(25):
            for base, code in ((chr(0x0391 + i), upper), (chr(0x03B1 + i), lower)):
                mapped = chr(code + i)
                forward[(variant, base)] = mapped
                inverse[mapped] = (base, variant)
    return forward, inverse


_ALNUM_FORWARD, _ALNUM_INVERSE = _build_alnum_tables()


def map_math_alnum(ch: str, variant: str) -> str:
    """Map one character to its mathematical-alphanumeric code point."""
    return _ALNUM_FORWARD.get((variant, ch), ch)


def decode_math_alnum(ch: str) -> Tuple[str, Optional[str]]:
    """Return ``(base_char, variant)`` for a mathematical-alphanumeric char."""
    hit = _ALNUM_INVERSE.get(ch)
    if hit is None:
        return ch, None
    return hit


def _map_text_variant(value: str, variant: Optional[str]) -> str:
    if not variant or variant in ("normal", "italic"):
        return value
    return "".join(map_math_alnum(ch, variant) for ch in value)


# ---------------------------------------------------------------------------
# Serialisation
# ---------------------------------------------------------------------------

_ACCENT_GLYPHS = {
    "dot": "\u02d9", "ddot": "\u00a8", "dddot": "\u20db", "hat": "\u02c6",
    "widehat": "\u02c6", "tilde": "\u02dc", "widetilde": "\u02dc", "bar": "\u00af",
    "vec": "\u2192", "check": "\u02c7", "breve": "\u02d8", "ring": "\u02da",
    "overrightarrow": "\u2192", "overleftarrow": "\u2190", "overleftrightarrow": "\u2194",
}
_UNDER_ACCENT_GLYPHS = {"underarrow": "\u2192", "underleftarrow": "\u2190",
                        "underdot": "\u02d9", "undertilde": "\u02dc"}
_WIDE_ACCENTS = frozenset(("widehat", "widetilde", "overrightarrow", "overleftarrow",
                           "overleftrightarrow", "vec"))
_ARROW_GLYPHS = {
    "rightarrow": "\u2192", "leftarrow": "\u2190", "leftrightarrow": "\u2194",
    "Rightarrow": "\u21d2", "Leftarrow": "\u21d0", "Leftrightarrow": "\u21d4",
    "mapsto": "\u21a6", "rightharpoonup": "\u21c0", "leftharpoonup": "\u21bc",
    "equilibrium": "\u21cc", "longrightarrow": "\u27f6", "longleftarrow": "\u27f5",
    "longleftrightarrow": "\u27f7", "longequal": "=",
}
_DELIMS = {"paren": ("(", ")"), "bracket": ("[", "]"), "brace": ("{", "}"),
           "braceLeft": ("{", ""), "braceRight": ("", "}"), "bar": ("|", "|"),
           "norm": ("\u2016", "\u2016")}
_SPACE_EM = {"thin": 0.1667, "medium": 0.2222, "thick": 0.2778, "quad": 1.0,
             "negthin": -0.1667}


def _esc_text(value: Any) -> str:
    return (str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _esc_attr(value: Any) -> str:
    return (_esc_text(value).replace('"', "&quot;").replace("\r", "&#13;")
            .replace("\n", "&#10;").replace("\t", "&#9;"))


def _fmt_em(value: float) -> str:
    text = f"{float(value):.4f}".rstrip("0").rstrip(".")
    if text in ("", "-0"):
        text = "0"
    return text + "em"


def _color_attr(node: Dict[str, Any]) -> str:
    color = node.get("color")
    return f' mathcolor="{_esc_attr(color)}"' if color else ""


def _variant_for_char(node: Dict[str, Any]) -> str:
    style = node.get("style")
    if style == "bold":
        return "bold"
    if style == "italic":
        return "italic"
    role = node.get("role")
    if role in ("vector", "matrix"):
        return "bold"
    if role == "tensor":
        return "bold-italic"
    if role == "blackboard":
        return "double-struck"
    if role == "fraktur":
        return "fraktur"
    if role == "script":
        return "script"
    if role == "mono":
        return "monospace"
    if role == "sans":
        return "sans-serif"
    if role in ("function", "number", "text", "chem", "chem-state"):
        return "normal"
    if role == "variable":
        value = str(node.get("value") or "")
        if value and value[0] in A.GREEK_UPPER:
            return "normal"
        if any(ch.isalpha() for ch in value):
            return "italic"
        return "normal"
    return "normal"


def _variant_css(variant: str) -> str:
    if variant in ("bold", "sans-serif-bold", "sans-serif-bold-italic"):
        return "font-weight:bold"
    if variant in ("italic", "sans-serif-italic"):
        return "font-style:italic"
    if variant in ("bold-italic", "sans-serif-bold-italic"):
        return "font-weight:bold;font-style:italic"
    if variant == "monospace":
        return "font-family:monospace"
    if variant == "sans-serif":
        return "font-family:sans-serif"
    return ""


def _serialize_char(node: Dict[str, Any], mode: str) -> str:
    value = str(node.get("value") or "")
    role = node.get("role") or A.classify_role(value)
    if any("0" <= c <= "9" for c in value):
        tag = "mn"
    elif role in ("operator", "relation", "open", "close", "punctuation") or not any(c.isalpha() for c in value):
        tag = "mo"
    else:
        tag = "mi"
    variant = _variant_for_char(node)
    attrs = ""
    text = value
    if mode == "core":
        if tag == "mi":
            if len(value) == 1:
                if variant == "italic":
                    pass  # automatic math italic
                elif variant == "normal":
                    if value.isalpha():
                        attrs += ' mathvariant="normal"'
                else:
                    mapped = map_math_alnum(value, variant)
                    if mapped != value:
                        text = mapped
                    else:
                        css = _variant_css(variant)
                        if css:
                            attrs += f' style="{_esc_attr(css)}"'
            elif variant not in ("normal", "italic"):
                text = _map_text_variant(value, variant)
        elif tag == "mn":
            if variant not in ("normal", "italic"):
                text = _map_text_variant(value, variant)
        elif tag == "mo":
            if role == "variable" and variant != "normal":
                mapped = map_math_alnum(value, variant)
                if mapped != value:
                    text = mapped
            attrs += ' form="infix"' if role == "operator" else ""
            if role in ("open", "close"):
                attrs += ' stretchy="true" fence="true"'
    else:
        if tag == "mi" and variant != "italic":
            attrs += f' mathvariant="{variant}"'
        elif tag == "mo" and role == "variable":
            attrs += f' mathvariant="{variant}"'
        if role == "operator":
            attrs += ' form="infix"'
        if role in ("open", "close") and value in "()[]{}|\u2016\u27e8\u27e9\u230a\u230b\u2308\u2309\u27e6\u27e7":
            attrs += ' stretchy="true"'
        if role in ("open", "close"):
            attrs += ' fence="true"'
    return f"<{tag}{attrs}{_color_attr(node)}>{_esc_text(text)}</{tag}>"


def _serialize_text(node: Dict[str, Any], mode: str) -> str:
    role = node.get("role") or "text"
    text = str(node.get("text") or "")
    variant = None
    if role == "mono":
        variant = "monospace"
    elif role == "sans":
        variant = "sans-serif"
    elif role in ("vector", "matrix"):
        variant = "bold"
    elif role == "tensor":
        variant = "bold-italic"
    elif role == "blackboard":
        variant = "double-struck"
    elif role == "fraktur":
        variant = "fraktur"
    elif role == "script":
        variant = "script"
    attrs = ""
    if variant:
        if mode == "core":
            text = _map_text_variant(text, variant)
        else:
            attrs += f' mathvariant="{variant}"'
    if role in ("function", "chem", "chem-state", "variable"):
        attrs += f' data-formularly-role="{role}"'
    return f"<mtext{attrs}{_color_attr(node)}>{_esc_text(text)}</mtext>"


def _serialize_space(node: Dict[str, Any]) -> str:
    em = node.get("em")
    if em is None:
        em = _SPACE_EM.get(node.get("width") or "thin", 0.1667)
    return f'<mspace width="{_fmt_em(em)}"/>'


def _seq(nodes: Sequence[Any], mode: str) -> str:
    items = [n for n in (nodes or []) if n]
    if not items:
        return "<mrow></mrow>"
    if len(items) == 1:
        return _serialize_node(items[0], mode)
    return "<mrow>" + "".join(_serialize_node(n, mode) for n in items) + "</mrow>"


def _row_or_empty(nodes: Sequence[Any], mode: str) -> str:
    return _seq(nodes or [], mode)


def split_align(row: Sequence[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """Split a row on alignment-marker characters (used by cases and piles)."""
    cells: List[List[Dict[str, Any]]] = [[]]
    for node in row or []:
        if node.get("type") == "char" and (node.get("props") or {}).get("alignMark"):
            cells.append([])
        else:
            cells[-1].append(node)
    return cells


def _mtd(cell: Sequence[Any], mode: str, align: Optional[str] = None) -> str:
    inner = _row_or_empty(cell, mode)
    if mode == "core" and align and align != "center":
        return f'<mtd style="text-align:{align}">{inner}</mtd>'
    return f"<mtd>{inner}</mtd>"


def _serialize_matrix(node: Dict[str, Any], mode: str) -> str:
    props = node.get("props") or {}
    rows = node.get("rows") or []
    col_count = max([len((r or {}).get("cells") or []) for r in rows] + [1])
    aligns_prop = props.get("colAligns") or [props.get("align") or "c"] * col_count
    align_names = [{"l": "left", "c": "center", "r": "right"}.get(a, "center") for a in aligns_prop]
    while len(align_names) < col_count:
        align_names.append("center")
    attrs = _color_attr(node)
    if mode == "full":
        attrs += f' columnalign="{" ".join(align_names[:col_count])}"'
        line_after = {int(l.get("after", -1)): str(l.get("style") or "solid")
                      for l in (props.get("colLines") or []) if isinstance(l, dict)}
        if line_after:
            tokens = [("dashed" if line_after.get(i) == "dashed" else "solid")
                      if i in line_after else "none" for i in range(col_count - 1)]
            attrs += f' columnlines="{" ".join(tokens)}"'
        row_after = {int(l.get("after", -1)): str(l.get("style") or "solid")
                     for l in (props.get("rowLines") or []) if isinstance(l, dict)}
        if row_after:
            tokens = [("dashed" if row_after.get(i) == "dashed" else "solid")
                      if i in row_after else "none" for i in range(len(rows) - 1)]
            attrs += f' rowlines="{" ".join(tokens)}"'
        attrs += ' rowspacing="0.4em" columnspacing="0.9em"'
    body = []
    for row in rows:
        cells = (row or {}).get("cells") or []
        cells_html = "".join(
            _mtd(cells[c] if c < len(cells) else [], mode, align_names[c] if c < len(align_names) else "center")
            for c in range(col_count)
        )
        body.append(f"<mtr>{cells_html}</mtr>")
    table = f"<mtable{attrs}>{''.join(body)}</mtable>"
    fence = props.get("fence")
    if not fence:
        return table
    left, right = _DELIMS.get(fence, ("(", ")"))
    open_mo = f'<mo stretchy="true" fence="true" form="prefix">{_esc_text(left)}</mo>' if left else ""
    close_mo = f'<mo stretchy="true" fence="true" form="postfix">{_esc_text(right)}</mo>' if right else ""
    return f"<mrow>{open_mo}{table}{close_mo}</mrow>"


def _serialize_pile(node: Dict[str, Any], mode: str) -> str:
    props = node.get("props") or {}
    align = props.get("align") or node.get("align") or "c"
    if align == "l":
        col_align = ["left"]
    elif align == "r":
        col_align = ["right"]
    elif align == "al":
        col_align = ["right", "left"]
    else:
        col_align = ["center"]
    rows = node.get("rows") or []
    attrs = _color_attr(node)
    if mode == "full":
        attrs += f' columnalign="{" ".join(col_align)}" rowspacing="0.35em" columnspacing="0.8em"'
    out_rows = []
    for row in rows:
        cells = split_align(row or [])
        cells_html = "".join(
            _mtd(cell, mode, col_align[c] if c < len(col_align) else col_align[-1])
            for c, cell in enumerate(cells)
        )
        out_rows.append(f"<mtr>{cells_html}</mtr>")
    return f"<mtable{attrs}>{''.join(out_rows)}</mtable>"


def _serialize_template(node: Dict[str, Any], mode: str) -> str:
    name = node.get("template") if node.get("type") == "template" else node.get("type")
    if name in ("accent", "overunder", "arrow", "fence", "box", "strike") and node.get("type") != "template":
        name = node.get("type")
    slots = node.get("slots") or []
    props = node.get("props") or {}
    kind = node.get("kind") or props.get("kind")
    color = _color_attr(node)

    def slot(i: int) -> str:
        return _row_or_empty(slots[i] if i < len(slots) else [], mode)

    if name == "frac":
        variant = props.get("variant") or "bar"
        if variant == "slash":
            inner = f'<mfrac linethickness="0"{color}>{slot(0)}{slot(1)}</mfrac>'
        elif variant in ("beveled", "bevelled"):
            if mode == "full":
                inner = f'<mfrac bevelled="true"{color}>{slot(0)}{slot(1)}</mfrac>'
            else:
                inner = f'<mfrac data-formularly-variant="beveled"{color}>{slot(0)}{slot(1)}</mfrac>'
                return inner
        else:
            inner = f'<mfrac{color}>{slot(0)}{slot(1)}</mfrac>'
        if variant == "piece":
            inner = f'<mstyle displaystyle="false"{color}>{inner}</mstyle>'
        return inner
    if name == "mixed":
        return f'<mrow{color}>{slot(0)}<mfrac>{slot(1)}{slot(2)}</mfrac></mrow>'
    if name == "binom":
        return (f'<mrow{color}><mo stretchy="true" fence="true">(</mo>'
                f'<mfrac linethickness="0">{slot(0)}{slot(1)}</mfrac>'
                f'<mo stretchy="true" fence="true">)</mo></mrow>')
    if name == "root":
        if props.get("index") or len(slots) > 1:
            return f"<mroot{color}>{slot(0)}{slot(1)}</mroot>"
        return f"<msqrt{color}>{slot(0)}</msqrt>"
    if name == "longdiv":
        if mode == "full":
            return (f'<menclose notation="longdiv" data-formularly="longdiv"{color}>'
                    f'{slot(0)}<mspace width="0.3em"/>{slot(1)}</menclose>')
        return (f'<mrow data-formularly="longdiv"{color}>{slot(1)}<mo>)</mo>'
                f'<mover accent="true">{slot(0)}<mo stretchy="true">\u00af</mo></mover></mrow>')
    if name == "scripts":
        # Canonical slot order: [base, sub, sup] or
        # [base, preSub, preSup, postSub, postSup] for tensor scripts.
        base = slot(0)
        pre = bool(props.get("pre"))
        tensor = bool(props.get("tensor")) or (pre and len(slots) >= 5)
        if tensor:
            pre_sub = slot(1) if len(slots) > 1 else "<mrow></mrow>"
            pre_sup = slot(2) if len(slots) > 2 else "<mrow></mrow>"
            post_sub = slot(3) if len(slots) > 3 else "<mrow></mrow>"
            post_sup = slot(4) if len(slots) > 4 else "<mrow></mrow>"
            return (f"<mmultiscripts{color}>{base}{post_sub}{post_sup}"
                    f"<mprescripts/>{pre_sub}{pre_sup}</mmultiscripts>")
        if pre:
            pre_sub = slot(1) if len(slots) > 1 else "<mrow></mrow>"
            pre_sup = slot(2) if len(slots) > 2 else "<mrow></mrow>"
            return f"<mmultiscripts{color}>{base}<mprescripts/>{pre_sub}{pre_sup}</mmultiscripts>"
        sub = slots[1] if len(slots) > 1 else []
        sup = slots[2] if len(slots) > 2 else []
        if sub and sup:
            return f"<msubsup{color}>{base}{slot(1)}{slot(2)}</msubsup>"
        if sub:
            return f"<msub{color}>{base}{slot(1)}</msub>"
        if sup:
            return f"<msup{color}>{base}{slot(2)}</msup>"
        return base
    if name == "nary":
        op = str(props.get("op") or "\u2211")
        is_big = op in A.BIG_OPS or any(c in "\u2211\u220f\u222b\u222e" for c in op)
        if is_big:
            op_html = (f'<mo largeop="true" movablelimits="true" stretchy="false">'
                       f"{_esc_text(op)}</mo>")
        elif mode == "full":
            op_html = f'<mi mathvariant="normal">{_esc_text(op)}</mi>'
        else:
            op_html = f'<mo movablelimits="true" form="prefix">{_esc_text(op)}</mo>'
        sub = slots[1] if len(slots) > 1 else []
        sup = slots[2] if len(slots) > 2 else []
        abovebelow = props.get("limits") == "abovebelow" or (
            props.get("limits") == "auto" and not props.get("integral"))
        if abovebelow:
            if sub and sup:
                head = f"<munderover>{op_html}{slot(1)}{slot(2)}</munderover>"
            elif sub:
                head = f"<munder>{op_html}{slot(1)}</munder>"
            elif sup:
                head = f"<mover>{op_html}{slot(2)}</mover>"
            else:
                head = op_html
        else:
            if sub and sup:
                head = f"<msubsup>{op_html}{slot(1)}{slot(2)}</msubsup>"
            elif sub:
                head = f"<msub>{op_html}{slot(1)}</msub>"
            elif sup:
                head = f"<msup>{op_html}{slot(2)}</msup>"
            else:
                head = op_html
        body = slots[0] if slots else []
        body_html = f"<mrow>{_row_or_empty(body, mode)}</mrow>" if body else ""
        return (f'<mrow data-formularly="nary" data-op="{_esc_attr(op)}"{color}>'
                f"{head}{body_html}</mrow>")
    if name == "fence":
        left = props.get("left", "(")
        right = props.get("right", ")")
        middle = props.get("middle", "|")
        if len(slots) > 1:
            segment = f'<mo stretchy="true" fence="true">{_esc_text(middle)}</mo>'.join(
                _row_or_empty(s, mode) for s in slots)
        else:
            segment = slot(0)
        open_mo = f'<mo stretchy="true" fence="true" form="prefix">{_esc_text(left)}</mo>' if left else ""
        close_mo = f'<mo stretchy="true" fence="true" form="postfix">{_esc_text(right)}</mo>' if right else ""
        return f"<mrow{color}>{open_mo}{segment}{close_mo}</mrow>"
    if name == "cases":
        rows_html = []
        for row in slots:
            cells = split_align(row)
            rows_html.append("<mtr>" + "".join(_mtd(cell, mode, "left") for cell in cells) + "</mtr>")
        attrs = color
        if mode == "full":
            attrs += ' columnalign="left left" columnspacing="1em" rowspacing="0.3em"'
        return (f'<mrow data-formularly="cases"{attrs}><mo stretchy="true" fence="true">{{</mo>'
                f'<mtable{attrs}>{"".join(rows_html)}</mtable></mrow>')
    if name == "accent":
        base = slot(0)
        if kind == "not":
            if mode == "core":
                return (f'<mstyle data-formularly="accent" data-kind="not" '
                        f'style="text-decoration:line-through"{color}>{base}</mstyle>')
            return (f'<menclose notation="updiagonalstrike" data-formularly="accent" '
                    f'data-kind="not"{color}>{base}</menclose>')
        if kind in ("underdot", "undertilde", "underarrow", "underleftarrow"):
            glyph = _UNDER_ACCENT_GLYPHS.get(kind, "\u02d9")
            stretchy = ' stretchy="true"' if kind in ("underarrow", "underleftarrow") else ""
            return (f'<munder accentunder="true"{color}>{base}'
                    f"<mo{stretchy}>{glyph}</mo></munder>")
        if kind == "prime":
            return f"<msup{color}>{base}<mo>\u2032</mo></msup>"
        glyph = _ACCENT_GLYPHS.get(kind or "hat", "\u02c6")
        stretchy = ' stretchy="true"' if kind in _WIDE_ACCENTS else ' stretchy="false"'
        return f'<mover accent="true"{color}>{base}<mo{stretchy}>{glyph}</mo></mover>'
    if name == "overunder":
        kind = kind or "overline"
        base = slot(0)
        label = slot(1)
        if kind == "overline":
            return f'<mover accent="true"{color}>{base}<mo stretchy="true">\u00af</mo></mover>'
        if kind == "underline":
            return f'<munder accentunder="true"{color}>{base}<mo stretchy="true">_</mo></munder>'
        if kind == "overbrace":
            return (f'<mover{color}>{base}<mover accent="true"><mo stretchy="true">\u23de</mo>'
                    f"{label}</mover></mover>")
        if kind == "underbrace":
            return (f'<munder{color}>{base}<munder accentunder="true"><mo stretchy="true">\u23df</mo>'
                    f"{label}</munder></munder>")
        if kind in ("overarrow", "overleftarrow", "overleftrightarrow"):
            glyph = {"overarrow": "\u2192", "overleftarrow": "\u2190", "overleftrightarrow": "\u2194"}[kind]
            return f'<mover accent="true"{color}>{base}<mo stretchy="true">{glyph}</mo></mover>'
        if kind in ("underarrow", "underleftarrow"):
            glyph = "\u2190" if kind == "underleftarrow" else "\u2192"
            return f'<munder accentunder="true"{color}>{base}<mo stretchy="true">{glyph}</mo></munder>'
        if kind in ("overset", "stackrel"):
            return f"<mover{color}>{base}{label}</mover>"
        if kind == "underset":
            return f"<munder{color}>{base}{label}</munder>"
        return f'<mover accent="true"{color}>{base}<mo stretchy="true">\u00af</mo></mover>'
    if name == "arrow":
        glyph = _ARROW_GLYPHS.get(kind or "rightarrow", "\u2192")
        above = slots[0] if slots else []
        below = slots[1] if len(slots) > 1 else []
        op = f'<mo stretchy="true">{_esc_text(glyph)}</mo>'
        if above and below:
            core = f"<munderover>{op}{_row_or_empty(below, mode)}{_row_or_empty(above, mode)}</munderover>"
        elif above:
            core = f"<mover>{op}{_row_or_empty(above, mode)}</mover>"
        elif below:
            core = f"<munder>{op}{_row_or_empty(below, mode)}</munder>"
        else:
            core = op
        return f"<mrow{color}>{core}</mrow>"
    if name == "box":
        body = slot(0)
        shape = props.get("shape") or "rect"
        style = ""
        if props.get("fill"):
            style += f"background:{_esc_attr(props['fill'])};"
        if props.get("stroke"):
            style += f"border-color:{_esc_attr(props['stroke'])};"
        if mode == "core":
            border = "border:0.08em solid currentColor;padding:0.1em"
            attrs = f' data-formularly="box" data-shape="{_esc_attr(shape)}"'
            if shape == "rounded":
                border += ";border-radius:0.2em"
            elif shape == "circle":
                border += ";border-radius:50%"
            if style:
                border += ";" + style.rstrip(";")
            return f'<mstyle{attrs} style="{_esc_attr(border)}"{color}>{body}</mstyle>'
        notation = {"circle": "circle", "rounded": "roundedbox"}.get(shape, "box")
        inner = body
        if style:
            inner = f'<mstyle style="{_esc_attr(style.rstrip(";"))}">{body}</mstyle>'
        return f'<menclose notation="{notation}" data-formularly="box" data-shape="{_esc_attr(shape)}"{color}>{inner}</menclose>'
    if name == "strike":
        body = slot(0)
        skind = kind or "single"
        if mode == "core":
            deco = "line-through" if skind != "cross" else "line-through"
            return (f'<mstyle data-formularly="strike" data-kind="{_esc_attr(skind)}" '
                    f'style="text-decoration:{deco}"{color}>{body}</mstyle>')
        notation = "updiagonalstrike downdiagonalstrike" if skind == "cross" else "horizontalstrike"
        return (f'<menclose notation="{notation}" data-formularly="strike" '
                f'data-kind="{_esc_attr(skind)}"{color}>{body}</menclose>')
    if name == "phantom":
        return f"<mphantom{color}>{slot(0)}</mphantom>"
    if name in ("chem-formula", "chem-equation"):
        return (f'<mrow data-formularly="{name}"{color}>'
                f"{_row_or_empty(slots[0] if slots else [], mode)}</mrow>")
    if name == "space":
        return _serialize_space(node)
    return f"<mrow{color}>" + "".join(slot(i) for i in range(len(slots))) + "</mrow>"


def _serialize_node(node: Any, mode: str) -> str:
    if not isinstance(node, dict):
        return "<mrow></mrow>"
    ntype = node.get("type")
    if ntype == "char":
        return _serialize_char(node, mode)
    if ntype == "text":
        return _serialize_text(node, mode)
    if ntype == "space":
        return _serialize_space(node)
    if ntype == "template":
        return _serialize_template(node, mode)
    if ntype == "matrix":
        return _serialize_matrix(node, mode)
    if ntype == "pile":
        return _serialize_pile(node, mode)
    if ntype in ("accent", "overunder", "fence", "arrow", "box", "strike"):
        return _serialize_template(node, mode)
    if ntype == "chem-structure":
        props = node.get("props") or {}
        label = str(props.get("smiles") or "")
        return (f'<mtext data-formularly="chem-structure"{_color_attr(node)}>'
                f"{_esc_text(label)}</mtext>")
    if ntype == "orbital":
        props = node.get("props") or {}
        label = str(props.get("config") or "")
        return (f'<mtext data-formularly="orbital"{_color_attr(node)}>'
                f"{_esc_text(label)}</mtext>")
    if ntype == "lewis":
        props = node.get("props") or {}
        label = str(props.get("element") or "O")
        return (f'<mtext data-formularly="lewis"{_color_attr(node)}>'
                f"{_esc_text(label)}</mtext>")
    if ntype == "row":
        return _seq(node.get("children") or [], mode)
    return "<mrow></mrow>"


def to_mathml(doc_or_node: Any, *, mode: str = "core", semantics: bool = True,
              alttext: Optional[str] = None, latex: Optional[str] = None) -> str:
    """Serialise a Formularly AST (or single node) to presentation MathML."""
    if mode not in ("core", "full"):
        raise ValueError("mode must be 'core' or 'full'")
    if isinstance(doc_or_node, dict) and doc_or_node.get("type") == "math":
        doc = A.normalize_math(doc_or_node)
        display = doc.get("style") != "inline"
        body = _seq(doc.get("children") or [], mode)
        annotation_doc: Any = doc
    else:
        node = A.normalize_node(doc_or_node)
        display = True
        body = _serialize_node(node, mode)
        annotation_doc = A.create_math([node])
    inner = body
    if semantics:
        parts = ["<semantics>", body]
        if latex:
            parts.append(f'<annotation encoding="application/x-tex">{_esc_text(latex)}</annotation>')
        payload = A.canonical_json(annotation_doc).replace("]]>", "]]]]><![CDATA[>")
        parts.append(f'<annotation encoding="{ANNOTATION_ENCODING}"><![CDATA[{payload}]]></annotation>')
        parts.append("</semantics>")
        inner = "".join(parts)
    attrs = f' display="{"block" if display else "inline"}"'
    if alttext:
        attrs += f' alttext="{_esc_attr(alttext)}"'
    return f'<math xmlns="{MATHML_NS}"{attrs}>{inner}</math>'


def to_mathml_document(doc_or_node: Any, **kwargs: Any) -> str:
    """Return an XML document string with declaration and trailing newline."""
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + to_mathml(doc_or_node, **kwargs) + "\n"


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def localname(tag: Any) -> str:
    text = str(tag or "")
    if "}" in text:
        return text.rsplit("}", 1)[1]
    if ":" in text:
        return text.rsplit(":", 1)[1]
    return text


def _attr(el: ET.Element, name: str, default: Optional[str] = None) -> Optional[str]:
    for key, value in el.attrib.items():
        if localname(key) == name:
            return value
    return default


def _has_attr(el: ET.Element, name: str) -> bool:
    return any(localname(key) == name for key in el.attrib)


def _children(el: ET.Element) -> List[ET.Element]:
    return [c for c in list(el) if isinstance(c.tag, str)]


def _all_text(el: ET.Element) -> str:
    return "".join(el.itertext())


def _style_from_variant(variant: Optional[str], text: str) -> Optional[str]:
    if not variant:
        return None
    v = variant.strip().lower()
    mapping = {
        "bold": "vector", "bold-italic": "tensor", "double-struck": "blackboard",
        "fraktur": "fraktur", "script": "script", "monospace": "mono",
        "sans-serif": "sans", "normal": None, "italic": "variable",
        "sans-serif-bold": "sans", "sans-serif-italic": "sans",
        "sans-serif-bold-italic": "sans", "bold-script": "script",
        "bold-fraktur": "fraktur",
    }
    if v == "normal":
        if any("0" <= c <= "9" for c in text):
            return "number"
        if any(c.isalpha() for c in text):
            return "function"
        return None
    return mapping.get(v)


def _decode_token(text: str, variant: Optional[str]) -> Tuple[str, Optional[str]]:
    """Decode mathematical alphanumerics; returns (plain_text, variant)."""
    if not text:
        return text, variant
    out: List[str] = []
    found_variant: Optional[str] = None
    for ch in text:
        base, var = decode_math_alnum(ch)
        out.append(base)
        if var and found_variant is None:
            found_variant = var
    return "".join(out), variant or found_variant


def _apply_color_nodes(nodes: Iterable[Dict[str, Any]], color: str) -> None:
    for node in nodes:
        if not isinstance(node, dict):
            continue
        node.setdefault("color", color)
        if isinstance(node.get("slots"), list):
            for slot in node["slots"]:
                _apply_color_nodes(slot or [], color)
        if isinstance(node.get("children"), list):
            _apply_color_nodes(node["children"], color)
        rows = node.get("rows")
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, list):
                    _apply_color_nodes(row, color)
                elif isinstance(row, dict):
                    for cell in row.get("cells") or []:
                        _apply_color_nodes(cell or [], color)


def _group_nodes(el: ET.Element, ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    local_ctx = dict(ctx)
    color = _attr(el, "mathcolor")
    if color:
        local_ctx["color"] = color
    nodes: List[Dict[str, Any]] = []
    for child in _children(el):
        nodes.extend(_parse_element(child, local_ctx))
    return nodes


def _find_mrow_pattern(el: ET.Element) -> Optional[str]:
    """Recognise common row patterns emitted for fences, cases and binoms."""
    kids = _children(el)
    names = [localname(k.tag) for k in kids]
    if len(kids) == 3 and names[0] == "mo" and names[1] == "mtable" and names[2] == "mo":
        left = _all_text(kids[0]).strip()
        right = _all_text(kids[2]).strip()
        if left in ("(", "[", "{", "|", "\u2016", "\u27e8", "\u230a", "\u2308") and \
                right in (")", "]", "}", "|", "\u2016", "\u27e9", "\u230b", "\u2309"):
            return "fenced_table"
    if len(kids) == 2 and names[0] == "mo" and names[1] == "mtable" and _all_text(kids[0]).strip() == "{":
        return "cases_table"
    if len(kids) == 2 and names[0] == "mn" and names[1] == "mfrac":
        return "mixed"
    if len(kids) == 3 and names[0] == "mo" and names[1] == "mfrac" and names[2] == "mo":
        if _all_text(kids[0]).strip() == "(" and _all_text(kids[2]).strip() == ")" and \
                (_attr(kids[1], "linethickness") or "").strip() == "0":
            return "binom"
    if len(kids) >= 3 and names[0] == "mo" and names[-1] == "mo":
        left = _all_text(kids[0]).strip()
        right = _all_text(kids[-1]).strip()
        if left in ("(", "[", "{", "|", "\u2016", "\u27e8", "\u230a", "\u2308", "\u27e6") and \
                right in (")", "]", "}", "|", "\u2016", "\u27e9", "\u230b", "\u2309", "\u27e7"):
            return "fence"
    return None


def _fence_name(left: str, right: str) -> str:
    table = {("(", ")"): "paren", ("[", "]"): "bracket", ("{", "}"): "brace",
             ("{", ""): "braceLeft", ("", "}"): "braceRight", ("|", "|"): "bar",
             ("\u2016", "\u2016"): "norm"}
    return table.get((left, right), "paren")


def _parse_mrow(el: ET.Element, ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    marker = _attr(el, "data-formularly")
    if marker == "cases":
        return [_parse_cases_rows(el, ctx)]
    if marker == "nary":
        return [_parse_nary_row(el, ctx)]
    if marker == "longdiv":
        kids = _children(el)
        dividend: List[Dict[str, Any]] = []
        divisor: List[Dict[str, Any]] = []
        for i, kid in enumerate(kids):
            if localname(kid.tag) == "mover":
                inner = _children(kid)
                if inner:
                    dividend = _parse_element(inner[0], ctx)
            elif localname(kid.tag) == "mo" and _all_text(kid).strip() == ")":
                continue
            elif not divisor:
                divisor = _parse_element(kid, ctx)
        return [A.template("longdiv", [dividend, divisor], {})]
    if marker in ("chem-formula", "chem-equation"):
        nodes = _group_nodes(el, ctx)
        return [A.template(marker, [nodes], {})]
    if marker == "fence":
        left = _attr(el, "data-left", "(") or ""
        right = _attr(el, "data-right", ")") or ""
        middle = _attr(el, "data-middle", "|") or "|"
        segs = _parse_fence_segments(_children(el), ctx, middle)
        return [A.template("fence", segs, {"left": left, "right": right})]
    pattern = _find_mrow_pattern(el)
    if pattern == "mixed":
        kids = _children(el)
        frac_children = _children(kids[1])
        whole = _parse_element(kids[0], ctx)
        num = _parse_element(frac_children[0], ctx) if frac_children else []
        den = _parse_element(frac_children[1], ctx) if len(frac_children) > 1 else []
        return [A.template("mixed", [whole, num, den], {})]
    if pattern == "binom":
        kids = _children(el)
        frac_el = kids[1]
        frac_children = _children(frac_el)
        num = _parse_element(frac_children[0], ctx) if frac_children else []
        den = _parse_element(frac_children[1], ctx) if len(frac_children) > 1 else []
        return [A.template("binom", [num, den], {})]
    if pattern == "cases_table":
        mtable = _children(el)[1]
        rows = _parse_table_rows(mtable, ctx)
        slots = [cell for row in rows for cell in ([row[0]] if len(row) == 1 else [sum(row, [])])]
        return [A.template("cases", slots, {})]
    if pattern in ("fenced_table", "fence"):
        kids = _children(el)
        left = _all_text(kids[0]).strip()
        right = _all_text(kids[-1]).strip()
        if pattern == "fenced_table":
            mtable = kids[1]
            table_nodes = _parse_element(mtable, {**ctx, "fence": _fence_name(left, right)})
        else:
            middle_el = None
            for kid in kids[1:-1]:
                if localname(kid.tag) == "mo" and (_has_attr(kid, "fence") or _attr(kid, "fence") == "true"):
                    middle_el = _all_text(kid).strip()
                    break
            segs = _parse_fence_segments(kids, ctx, middle_el or "")
            if middle_el is not None:
                return [A.template("fence", segs, {"left": left, "right": right,
                                                   "middle": middle_el or "|"})]
            body: List[Dict[str, Any]] = []
            for kid in kids[1:-1]:
                body.extend(_parse_element(kid, ctx))
            return [A.template("fence", [body], {"left": left, "right": right})]
        return table_nodes
    nodes = _group_nodes(el, ctx)
    _absorb_nary(nodes)
    if len(nodes) == 1:
        return nodes
    if not nodes:
        return []
    return [{"type": "row", "children": nodes}]


def _parse_cases_rows(el: ET.Element, ctx: Dict[str, Any]) -> Dict[str, Any]:
    for kid in _children(el):
        if localname(kid.tag) == "mtable":
            rows = _parse_table_rows(kid, ctx)
            return A.template("cases", [sum(row, []) for row in rows], {})
    return A.template("cases", [], {})


def _parse_nary_row(el: ET.Element, ctx: Dict[str, Any]) -> Dict[str, Any]:
    op = _attr(el, "data-op") or "\u2211"
    kids = _children(el)
    sub: List[Dict[str, Any]] = []
    sup: List[Dict[str, Any]] = []
    body: List[Dict[str, Any]] = []
    start = 0
    if kids:
        head = kids[0]
        name = localname(head.tag)
        if name in ("msub", "msup", "msubsup", "munder", "mover", "munderover"):
            head_kids = _children(head)
            base_text = _all_text(head_kids[0]).strip() if head_kids else op
            op = base_text or op
            if name in ("msub", "msubsup"):
                sub = _parse_element(head_kids[1], ctx) if len(head_kids) > 1 else []
                sup = _parse_element(head_kids[2], ctx) if name == "msubsup" and len(head_kids) > 2 else []
            elif name in ("munder", "munderover"):
                sub = _parse_element(head_kids[1], ctx) if len(head_kids) > 1 else []
                sup = _parse_element(head_kids[2], ctx) if name == "munderover" and len(head_kids) > 2 else []
            else:
                sup = _parse_element(head_kids[1], ctx) if len(head_kids) > 1 else []
        else:
            op = _all_text(head).strip() or op
        start = 1
    for kid in kids[start:]:
        body.extend(_parse_element(kid, ctx))
    props: Dict[str, Any] = {"op": op, "limits": "abovebelow"}
    if any(c in "\u222b\u222c\u222d\u222e\u222f\u2230" for c in op):
        props["integral"] = True
    return A.template("nary", [body, sub, sup, [], []], props)


def _parse_fence_segments(kids: Sequence[ET.Element], ctx: Dict[str, Any],
                          middle: str) -> List[List[Dict[str, Any]]]:
    segs: List[List[Dict[str, Any]]] = [[]]
    for kid in kids:
        name = localname(kid.tag)
        if name == "mo" and middle:
            text = _all_text(kid).strip()
            if text == middle and (_has_attr(kid, "fence") or _attr(kid, "stretchy") == "true"):
                segs.append([])
                continue
        segs[-1].extend(_parse_element(kid, ctx))
    return segs


def _parse_table_rows(table: ET.Element, ctx: Dict[str, Any]) -> List[List[List[Dict[str, Any]]]]:
    rows: List[List[List[Dict[str, Any]]]] = []
    for tr in _children(table):
        if localname(tr.tag) not in ("mtr", "mlabeledtr"):
            continue
        cells: List[List[Dict[str, Any]]] = []
        for td in _children(tr):
            if localname(td.tag) == "mtd":
                cells.append([node for kid in _children(td) for node in _parse_element(kid, ctx)])
        rows.append(cells)
    return rows


def _parse_table(el: ET.Element, ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = _parse_table_rows(el, ctx)
    grid = rows if rows else [[]]
    max_cols = max([len(r) for r in grid] + [1])
    fence = ctx.get("fence")
    if max_cols == 1 and not fence:
        return [A.pile([(r[0] if r else []) for r in grid], {"align": "c"})]
    padded = [[r[c] if c < len(r) else [] for c in range(max_cols)] for r in grid]
    props: Dict[str, Any] = {"fence": fence, "align": "c"}
    col_align = _attr(el, "columnalign")
    if col_align:
        props["colAligns"] = [{"left": "l", "center": "c", "right": "r"}.get(a, "c")
                              for a in col_align.split()]
    return [A.matrix(padded, props)]


def _parse_underover(el: ET.Element, ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    tag = localname(el.tag)
    kids = _children(el)
    base_nodes = _parse_element(kids[0], ctx) if kids else []
    base_text = A.to_plain_text(base_nodes)
    under_nodes = _parse_element(kids[1], ctx) if tag in ("munder", "munderover") and len(kids) > 1 else []
    if tag == "munderover":
        over_nodes = _parse_element(kids[2], ctx) if len(kids) > 2 else []
    elif tag == "mover":
        over_nodes = _parse_element(kids[1], ctx) if len(kids) > 1 else []
    else:
        over_nodes = []
    if base_text in A.BIG_OPS or base_text in ("lim", "max", "min", "sup", "inf"):
        sub = under_nodes if tag != "mover" else []
        sup = over_nodes if tag != "munder" else []
        props: Dict[str, Any] = {"op": base_text, "limits": "abovebelow"}
        if any(c in "\u222b\u222c\u222d\u222e\u222f\u2230" for c in base_text):
            props["integral"] = True
        if base_text == "lim":
            props["operatorText"] = True
        return [A.template("nary", [[], sub, sup, [], []], props)]
    # Arrow with labels
    arrow_kind = None
    for name, glyph in _ARROW_GLYPHS.items():
        if glyph == base_text and base_text in "\u2192\u2190\u2194\u21d2\u21d0\u21d4\u21cc\u27f6\u27f5\u27f7":
            arrow_kind = name
            break
    if arrow_kind:
        return [A.template("arrow", [over_nodes, under_nodes], {"kind": arrow_kind})]
    # Nested brace emitted for overbrace/underbrace: mover[base, mover[mo ⏞, label]]
    if tag in ("mover", "munder") and len(kids) > 1:
        second = kids[1]
        if localname(second.tag) in ("mover", "munder"):
            inner = _children(second)
            if inner and localname(inner[0].tag) == "mo" and _all_text(inner[0]).strip() in ("\u23de", "\u23df"):
                label = _parse_element(inner[1], ctx) if len(inner) > 1 else []
                kind = "overbrace" if _all_text(inner[0]).strip() == "\u23de" else "underbrace"
                return [A.template("overunder", [base_nodes, label], {"kind": kind})]
    over_text = A.to_plain_text(over_nodes).strip()
    under_text = A.to_plain_text(under_nodes).strip()
    accent_map = {
        "^": "hat", "\u02c6": "hat", "~": "tilde", "\u02dc": "tilde",
        "\u00af": "overline", "\u02d9": "dot", "\u00a8": "ddot",
        "\u2192": "underarrow" if tag == "munder" else "overrightarrow",
        "\u2190": "underleftarrow" if tag == "munder" else "overleftarrow",
        "\u2194": "overleftrightarrow", "\u02c7": "check", "\u02d8": "breve",
        "\u02da": "ring", "\u23de": "overbrace", "\u23df": "underbrace",
    }
    if tag == "munder":
        if under_text in ("_",):
            return [A.template("overunder", [base_nodes], {"kind": "underline"})]
        under_accent = {"\u02d9": "underdot", "\u02dc": "undertilde",
                        "~": "undertilde", "\u2192": "underarrow", "\u2190": "underleftarrow"}
        if under_text in under_accent:
            return [A.template("accent", [base_nodes], {"kind": under_accent[under_text]})]
        return [A.template("overunder", [base_nodes, under_nodes], {"kind": "underset"})]
    if tag == "mover":
        if over_text == "\u00af":
            return [A.template("overunder", [base_nodes], {"kind": "overline"})]
        if over_text in accent_map and over_text not in ("\u23de", "\u23df", "\u00af"):
            return [A.template("accent", [base_nodes], {"kind": accent_map[over_text]})]
        return [A.template("overunder", [base_nodes, over_nodes], {"kind": "overset"})]
    return [A.template("overunder", [base_nodes, over_nodes or under_nodes], {"kind": "overset"})]


def _parse_mmultiscripts(el: ET.Element, ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    kids = _children(el)
    if not kids:
        return []
    base = _parse_element(kids[0], ctx)
    post: List[List[Dict[str, Any]]] = []
    pre: List[List[Dict[str, Any]]] = []
    in_pre = False
    for kid in kids[1:]:
        if localname(kid.tag) == "mprescripts":
            in_pre = True
            continue
        target = pre if in_pre else post
        target.append(_parse_element(kid, ctx))
    def pairs(items: List[List[Dict[str, Any]]]) -> List[Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]]:
        out = []
        for i in range(0, len(items), 2):
            sub = items[i] if i < len(items) else []
            sup = items[i + 1] if i + 1 < len(items) else []
            out.append((sub, sup))
        return out
    post_pairs = pairs(post)
    pre_pairs = pairs(pre)
    post_sub, post_sup = (post_pairs[0] if post_pairs else ([], []))
    pre_sub, pre_sup = (pre_pairs[0] if pre_pairs else ([], []))
    has_post = any(s or t for s, t in post_pairs)
    has_pre = any(s or t for s, t in pre_pairs)
    if has_pre and has_post:
        return [A.template("scripts", [base, pre_sub, pre_sup, post_sub, post_sup],
                           {"pre": True, "tensor": True, "hasSub": bool(pre_sub), "hasSup": bool(pre_sup)})]
    if has_pre:
        return [A.template("scripts", [base, pre_sub, pre_sup],
                           {"pre": True, "hasSub": bool(pre_sub), "hasSup": bool(pre_sup)})]
    if has_post:
        return [A.template("scripts", [base, post_sub, post_sup],
                           {"hasSub": bool(post_sub), "hasSup": bool(post_sup)})]
    return base


def _absorb_nary(nodes: List[Dict[str, Any]]) -> None:
    """Give a bare n-ary operator the rest of its row as its body."""
    for i, node in enumerate(nodes):
        if node.get("type") == "template" and node.get("template") == "nary":
            slots = node.setdefault("slots", [])
            while len(slots) < 5:
                slots.append([])
            if not slots[0] and i + 1 < len(nodes):
                slots[0] = nodes[i + 1:]
                del nodes[i + 1:]
            break


def _parse_element_raw(el: ET.Element, ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    tag = localname(el.tag)
    color = _attr(el, "mathcolor") or ctx.get("color")
    if tag == "math":
        nodes: List[Dict[str, Any]] = []
        for child in _children(el):
            nodes.extend(_parse_element(child, ctx))
        return nodes
    if tag == "semantics":
        for child in _children(el):
            if localname(child.tag) not in ("annotation", "annotation-xml"):
                return _parse_element(child, ctx)
        return []
    if tag in ("annotation", "annotation-xml"):
        return []
    if tag in ("mrow", "mstyle", "mpadded", "merror", "maction"):
        if tag == "mrow":
            return _parse_mrow(el, ctx)
        nodes = _group_nodes(el, ctx)
        if tag == "mstyle" and (_attr(el, "data-formularly") == "accent"):
            return [A.template("accent", [nodes], {"kind": _attr(el, "data-kind") or "not"})]
        if tag == "mstyle" and (_attr(el, "data-formularly") == "strike"):
            return [A.strike(_attr(el, "data-kind") or "single", nodes)]
        if tag == "mstyle" and (_attr(el, "data-formularly") == "box"):
            shape = _attr(el, "data-shape") or "rect"
            return [A.box(shape, nodes, {})]
        _absorb_nary(nodes)
        if len(nodes) == 1:
            return nodes
        return [{"type": "row", "children": nodes}] if nodes else []
    if tag == "mphantom":
        nodes = _group_nodes(el, ctx)
        return [A.template("phantom", [nodes], {})]
    if tag in ("mi", "mn", "mo", "mtext", "ms"):
        text = _all_text(el)
        variant_attr = _attr(el, "mathvariant")
        if tag in ("mtext", "ms"):
            marker = _attr(el, "data-formularly")
            if marker == "chem-structure":
                return [{"type": "chem-structure", "props": {"smiles": text},
                         **({"color": color} if color else {})}]
            if marker == "orbital":
                return [{"type": "orbital", "props": {"config": text},
                         **({"color": color} if color else {})}]
            if marker == "lewis":
                return [{"type": "lewis", "props": {"element": text},
                         **({"color": color} if color else {})}]
            decoded, detected = _decode_token(text, variant_attr)
            variant = variant_attr or detected
            role = _attr(el, "data-formularly-role") or {
                "monospace": "mono", "sans-serif": "sans", "bold": "vector",
                "bold-italic": "tensor", "double-struck": "blackboard",
                "fraktur": "fraktur", "script": "script"}.get(variant or "", "text")
            return [A.text(decoded, role, color=color)] if decoded or text == "" else []
        if tag == "mi":
            decoded, detected = _decode_token(text, variant_attr)
            if len(decoded) > 1:
                return [A.text(decoded, "function", color=color)]
            if not decoded:
                return []
            role = _style_from_variant(variant_attr or detected, decoded)
            if role is None:
                role = A.classify_role(decoded)
            return [A.char(decoded, role, color=color)]
        if tag == "mn":
            decoded, detected = _decode_token(text, variant_attr)
            if not decoded:
                return []
            variant = variant_attr or detected
            if variant in ("bold", "italic"):
                style = variant
                role = "number"
            else:
                role = _style_from_variant(variant, decoded) or "number"
                style = None
                if role in ("function", None):
                    role = "number"
            return [A.char(decoded, role, style=style, color=color)]
        # mo
        decoded, detected = _decode_token(text, variant_attr)
        if not decoded:
            return []
        variant = variant_attr or detected
        role = _style_from_variant(variant, decoded) if variant else None
        if role is None:
            is_fence = (_attr(el, "fence") or "").lower() == "true"
            if is_fence or decoded in A.OPEN_CHARS or decoded in A.CLOSE_CHARS:
                if decoded in ")]}\u27e9\u230b\u2309\u27e7":
                    role = "close"
                elif decoded in "([{\u27e8\u230a\u2308\u27e6":
                    role = "open"
                elif decoded in ("|", "\u2016"):
                    role = "open"
                else:
                    role = A.classify_role(decoded)
            else:
                role = A.classify_role(decoded)
        return [A.char(decoded, role, color=color)]
    if tag == "mspace":
        width = _attr(el, "width") or "0.1667em"
        match = re.match(r"^(-?[0-9.]+)em$", width.strip())
        em = float(match.group(1)) if match else 0.1667
        name = "custom"
        if abs(em - 0.1667) < 0.02:
            name = "thin"
        elif abs(em - 0.2222) < 0.02:
            name = "medium"
        elif abs(em - 0.2778) < 0.02:
            name = "thick"
        elif abs(em - 1.0) < 0.01:
            name = "quad"
        elif em < 0:
            name = "negthin"
        return [A.space(name, em)]
    if tag == "mfrac":
        kids = _children(el)
        num = _parse_element(kids[0], ctx) if kids else []
        den = _parse_element(kids[1], ctx) if len(kids) > 1 else []
        variant = "bar"
        if (_attr(el, "linethickness") or "").strip() == "0":
            variant = "slash"
        elif (_attr(el, "bevelled") or "").lower() == "true" or (_attr(el, "data-formularly-variant") == "beveled"):
            variant = "beveled"
        return [A.template("frac", [num, den], {"variant": variant})]
    if tag == "msqrt":
        body: List[Dict[str, Any]] = []
        for kid in _children(el):
            body.extend(_parse_element(kid, ctx))
        return [A.template("root", [body], {"index": False})]
    if tag == "mroot":
        kids = _children(el)
        base = _parse_element(kids[0], ctx) if kids else []
        index = _parse_element(kids[1], ctx) if len(kids) > 1 else []
        return [A.template("root", [base, index], {"index": True})]
    if tag in ("msub", "msup", "msubsup"):
        kids = _children(el)
        base = _parse_element(kids[0], ctx) if kids else []
        sub = _parse_element(kids[1], ctx) if tag in ("msub", "msubsup") and len(kids) > 1 else []
        sup_idx = 2 if tag == "msubsup" else 1
        sup = _parse_element(kids[sup_idx], ctx) if tag in ("msup", "msubsup") and len(kids) > sup_idx else []
        if tag == "msup" and A.to_plain_text(sup).strip() == "\u2032":
            return [A.template("accent", [base], {"kind": "prime"})]
        return [A.template("scripts", [base, sub, sup],
                           {"hasSub": bool(sub), "hasSup": bool(sup)})]
    if tag == "mmultiscripts":
        return _parse_mmultiscripts(el, ctx)
    if tag == "mtable":
        return _parse_table(el, ctx)
    if tag in ("munder", "mover", "munderover"):
        return _parse_underover(el, ctx)
    if tag == "menclose":
        notation = _attr(el, "notation") or "box"
        marker = _attr(el, "data-formularly")
        if marker == "longdiv" or "longdiv" in notation:
            dividend: List[Dict[str, Any]] = []
            divisor: List[Dict[str, Any]] = []
            after_space = False
            for kid in _children(el):
                if localname(kid.tag) == "mspace":
                    after_space = True
                    continue
                if after_space:
                    divisor.extend(_parse_element(kid, ctx))
                else:
                    dividend.extend(_parse_element(kid, ctx))
            if not divisor and dividend:
                dividend, divisor = [], dividend
            return [A.template("longdiv", [dividend, divisor], {})]
        body = _group_nodes(el, ctx)
        if marker == "accent":
            return [A.template("accent", [body], {"kind": _attr(el, "data-kind") or "not"})]
        if marker == "strike" or "strike" in notation:
            if "updiagonalstrike" in notation and "downdiagonalstrike" in notation:
                kind = "cross"
            else:
                kind = _attr(el, "data-kind") or "single"
            return [A.strike(kind, body)]
        shape = "circle" if "circle" in notation else "rounded" if "roundedbox" in notation else "rect"
        return [A.box(shape, body, {})]
    if tag == "mfenced":
        open_ch = _attr(el, "open", "(") or ""
        close_ch = _attr(el, "close", ")") or ""
        sep = _attr(el, "separators", ",") or ","
        kids_nodes = [_parse_element(kid, ctx) for kid in _children(el)]
        if len(kids_nodes) <= 1:
            return [A.template("fence", [kids_nodes[0] if kids_nodes else []],
                               {"left": open_ch, "right": close_ch})]
        flat: List[Dict[str, Any]] = []
        for i, nodes in enumerate(kids_nodes):
            if i:
                flat.append(A.char(sep[0] if sep else ",", "punctuation"))
            flat.extend(nodes)
        return [A.template("fence", [flat], {"left": open_ch, "right": close_ch})]
    if tag == "mprescripts":
        return []
    # Unknown element: traverse children
    nodes = _group_nodes(el, ctx)
    if len(nodes) == 1:
        return nodes
    return [{"type": "row", "children": nodes}] if nodes else []


def _parse_element(el: ET.Element, ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    color = _attr(el, "mathcolor") or ctx.get("color")
    local_ctx = dict(ctx)
    if color:
        local_ctx["color"] = color
    nodes = _parse_element_raw(el, local_ctx)
    if color:
        _apply_color_nodes(nodes, color)
    return nodes


_DOCTYPE_RE = re.compile(r"<!\s*(DOCTYPE|ENTITY)\b", re.IGNORECASE)


def _extract_annotation(root: ET.Element, style_override: Optional[str]) -> Optional[Dict[str, Any]]:
    for el in root.iter():
        if localname(el.tag) != "annotation":
            continue
        encoding = (_attr(el, "encoding") or "").lower()
        if "equation-editor+json" in encoding or "formularly" in encoding:
            payload = _all_text(el).strip()
            if not payload:
                continue
            try:
                data = json.loads(payload)
            except ValueError:
                continue
            if isinstance(data, dict) and data.get("type") == "math":
                doc = A.normalize_math(data)
            elif isinstance(data, list):
                doc = A.create_math(data)
            else:
                doc = A.create_math([data])
            if style_override:
                doc["style"] = "inline" if style_override == "inline" else "display"
            return doc
    return None


def parse_mathml(source: Any, *, style: Optional[str] = None) -> Dict[str, Any]:
    """Parse annotated or plain presentation MathML into a Formularly AST root."""
    if isinstance(source, dict) and source.get("type") == "math":
        return A.normalize_math(source)
    if isinstance(source, ET.Element):
        root = source
    else:
        if isinstance(source, (bytes, bytearray)):
            text = bytes(source).decode("utf-8-sig")
        else:
            text = str(source or "")
        text = text.strip()
        if not text:
            return A.create_math([], style=style or "display")
        if _DOCTYPE_RE.search(text):
            raise ValueError("DOCTYPE and ENTITY declarations are not accepted in MathML input")
        try:
            root = ET.fromstring(text)
        except ET.ParseError:
            try:
                root = ET.fromstring(f'<math xmlns="{MATHML_NS}">{text}</math>')
            except ET.ParseError as exc:
                raise ValueError(f"invalid MathML/XML: {exc}") from exc
    if localname(root.tag) != "math":
        # Bare fragment: wrap in a synthetic math element.
        wrapper = ET.Element(f"{{{MATHML_NS}}}math")
        wrapper.append(root)
        root = wrapper
    annotated = _extract_annotation(root, style)
    if annotated is not None:
        return annotated
    display = _attr(root, "display")
    resolved_style = style or ("inline" if (display or "").lower() == "inline" else "display")
    nodes: List[Dict[str, Any]] = []
    for child in _children(root):
        nodes.extend(_parse_element(child, {}))
    _absorb_nary(nodes)
    if len(nodes) == 1 and nodes[0].get("type") == "row":
        row = nodes[0]
        nodes = row.get("children") or []
        if row.get("color"):
            _apply_color_nodes(nodes, row["color"])
    return A.create_math(nodes, style=resolved_style)


__all__ = [
    "MATHML_NS", "ANNOTATION_ENCODING", "ALT_ANNOTATION_ENCODING", "CORE_ELEMENTS",
    "map_math_alnum", "decode_math_alnum", "to_mathml", "to_mathml_document",
    "parse_mathml", "localname", "split_align",
]
