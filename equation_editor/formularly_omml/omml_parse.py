"""Convert Office Math Markup Language (OMML) into the Formularly AST.

The parser is namespace-aware, works on both :mod:`xml.etree.ElementTree`
and ``lxml`` elements (anything exposing ``tag``, ``attrib``, iteration and
``text``), and covers the OMML structures produced by Word, PowerPoint and
other equation programs: fractions, radicals, scripts, n-ary operators,
delimiters, matrices, equation arrays, accents, bars, boxes, phantoms,
functions, limits, group characters and math runs with styling.

Unknown container elements keep their children rather than dropping visible
content; unrecognised tags are listed in the optional report.
"""
from __future__ import annotations

import re
import string
import xml.etree.ElementTree as ET
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from .astmodel import (
    char_node, clone, create_math, normalize_math, space_node, template_node,
    text_node, to_plain_text,
)

M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
M_STRICT = "http://purl.oclc.org/ooxml/officeDocument/math"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W_STRICT = "http://purl.oclc.org/ooxml/wordprocessingml/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
A14 = "http://schemas.microsoft.com/office/drawing/2010/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"

M_URIS = {M, M_STRICT}
W_URIS = {W, W_STRICT}

BIG_OPS = set("∑∏∐∫∬∭⨌∮∯∰⋃⋂⋁⋀⨁⨂⨀⨄⨆")
LIMIT_NAMES = {"lim", "max", "min", "sup", "inf", "det", "gcd", "lcm", "arg", "argmax",
               "argmin", "Pr", "exp", "log", "ln"}

ARROW_CHARS_TO_KIND = {
    "→": "rightarrow", "←": "leftarrow", "↔": "leftrightarrow",
    "⇒": "Rightarrow", "⇐": "Leftarrow", "⇔": "Leftrightarrow",
    "↦": "mapsto", "⇀": "rightharpoonup", "↼": "leftharpoonup",
    "⇌": "equilibrium", "⟶": "longrightarrow", "⟵": "longleftarrow",
    "⟷": "longleftrightarrow",
}

ACCENT_CHAR_TO_KIND = {
    "\u0302": "hat", "^": "hat", "\u02c6": "hat", "ˆ": "hat",
    "\u0303": "tilde", "~": "tilde", "\u02dc": "tilde", "˜": "tilde",
    "\u0305": "bar", "\u00af": "bar", "¯": "bar", "\u203e": "bar",
    "\u20d7": "vec", "→": "vec",
    "\u0307": "dot", "˙": "dot",
    "\u0308": "ddot", "¨": "ddot",
    "\u20db": "dddot", "⃛": "dddot",
    "\u030c": "check", "ˇ": "check",
    "\u0306": "breve", "˘": "breve",
    "\u030a": "ring", "˚": "ring",
    "\u20d6": "overleftarrow", "←": "overleftarrow",
    "\u20e1": "overleftrightarrow", "↔": "overleftrightarrow",
    "/": "not", "∕": "not",
    "\u0301": "acute", "\u0300": "grave",
}

ACCENT_KIND_TO_CHAR = {
    "hat": "^", "widehat": "^", "tilde": "~", "widetilde": "~",
    "bar": "¯", "vec": "→", "dot": "˙", "ddot": "¨", "dddot": "⃛",
    "check": "ˇ", "breve": "˘", "ring": "˚", "overrightarrow": "→",
    "overleftarrow": "←", "overleftrightarrow": "↔", "not": "/",
    "acute": "ˊ", "grave": "ˋ",
}

PROPERTY_LOCALS = {
    "accPr", "barPr", "borderBoxPr", "boxPr", "ctrlPr", "dPr", "eqArrPr",
    "fPr", "funcPr", "groupChrPr", "limLowPr", "limUppPr", "mPr", "naryPr",
    "oMathParaPr", "phantPr", "radPr", "rPr", "sPrePr", "sSubPr", "sSubSupPr",
    "sSupPr", "argPr", "sSupSupPr", "sSupSubPr", "sSubSupPr",
}

ON_OFF_TRUE = {"1", "true", "on"}
ON_OFF_FALSE = {"0", "false", "off"}


# ---------------------------------------------------------------------------
# Namespace helpers
# ---------------------------------------------------------------------------

def local_name(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    if tag.startswith("{"):
        return tag.split("}", 1)[1]
    return tag


def ns_uri(tag: Any) -> str:
    if isinstance(tag, str) and tag.startswith("{"):
        return tag[1:].split("}", 1)[0]
    return ""


def _is_math(el: Any, name: Optional[str] = None) -> bool:
    tag = getattr(el, "tag", None)
    if not isinstance(tag, str):
        return False
    if ns_uri(tag) not in M_URIS:
        return False
    return name is None or local_name(tag) == name


def _is_w(el: Any, name: Optional[str] = None) -> bool:
    tag = getattr(el, "tag", None)
    if not isinstance(tag, str):
        return False
    if ns_uri(tag) not in W_URIS:
        return False
    return name is None or local_name(tag) == name


def _is_mc(el: Any, name: str) -> bool:
    return getattr(el, "tag", None) == f"{{{MC}}}{name}"


def _attr_val(el: Any) -> Optional[str]:
    if el is None:
        return None
    for k, v in getattr(el, "attrib", {}).items():
        if local_name(k) == "val":
            return v
    return None


def _bool_attr(el: Any, default: bool = False) -> bool:
    v = _attr_val(el)
    if v is None:
        return default
    return str(v).strip().lower() in ON_OFF_TRUE


def _effective_children(el: Any, understood: Optional[set] = None) -> Iterator[Any]:
    """Yield children after resolving ``mc:AlternateContent`` branches."""
    understood = understood or UNDERSTOOD_PREFIXES
    for child in el:
        tag = getattr(child, "tag", None)
        if not isinstance(tag, str):
            continue
        if _is_mc(child, "AlternateContent"):
            chosen = None
            fallback = None
            for branch in child:
                btag = getattr(branch, "tag", None)
                if _is_mc(branch, "Choice"):
                    req = (branch.get("Requires") or "").split()
                    if chosen is None and all(r in understood for r in req):
                        chosen = branch
                elif _is_mc(branch, "Fallback"):
                    fallback = branch
            branch = chosen if chosen is not None else fallback
            if branch is not None:
                yield from _effective_children(branch, understood)
            continue
        yield child


UNDERSTOOD_PREFIXES = {
    "a14", "w14", "wp14", "w15", "w16", "w16se", "w16cid", "w16cex",
    "w16sdtdh", "w16du", "p14", "p15", "p16", "asvg", "wps", "wpg",
    "m", "w", "a", "p", "r", "wp", "pic", "mc", "v", "o", "w10", "wne", "mo",
}


# ---------------------------------------------------------------------------
# Mathematical alphanumeric symbols
# ---------------------------------------------------------------------------

def _build_alnum_table() -> Dict[str, Tuple[str, Optional[str], Optional[str]]]:
    table: Dict[str, Tuple[str, Optional[str], Optional[str]]] = {}
    upper = string.ascii_uppercase
    lower = string.ascii_lowercase
    digits = string.digits

    def add(base: int, chars: str, role: Optional[str] = None, style: Optional[str] = None) -> None:
        for i, ch in enumerate(chars):
            table[chr(base + i)] = (ch, role, style)

    add(0x1D400, upper, "vector")
    add(0x1D41A, lower, "vector")
    add(0x1D434, upper, "variable")
    add(0x1D44E, lower, "variable")
    add(0x1D468, upper, "tensor")
    add(0x1D482, lower, "tensor")
    add(0x1D49C, upper, "script")
    add(0x1D4B6, lower, "script")
    add(0x1D4D0, upper, "script")
    add(0x1D4EA, lower, "script")
    add(0x1D504, upper, "fraktur")
    add(0x1D51E, lower, "fraktur")
    add(0x1D538, upper, "blackboard")
    add(0x1D552, lower, "blackboard")
    add(0x1D56C, upper, "fraktur")
    add(0x1D586, lower, "fraktur")
    add(0x1D5A0, upper, "sans")
    add(0x1D5BA, lower, "sans")
    add(0x1D5D4, upper, "sans", "bold")
    add(0x1D5EE, lower, "sans", "bold")
    add(0x1D608, upper, "sans", "italic")
    add(0x1D622, lower, "sans", "italic")
    add(0x1D63C, upper, "sans", "bolditalic")
    add(0x1D656, lower, "sans", "bolditalic")
    add(0x1D670, upper, "mono")
    add(0x1D68A, lower, "mono")
    add(0x1D7CE, digits, "number", "bold")
    add(0x1D7D8, digits, "blackboard")
    add(0x1D7E2, digits, "sans")
    add(0x1D7EC, digits, "sans", "bold")
    add(0x1D7F6, digits, "mono")
    # Greek blocks: bold, italic, bold italic, sans bold, sans bold italic.
    greek_upper = "ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡϴΣΤΥΦΧΨΩ"
    greek_lower = "αβγδεζηθικλμνξοπρςστυφχψω"
    add(0x1D6A8, greek_upper, "vector")
    add(0x1D6C2, greek_lower, "vector")
    add(0x1D6E2, greek_upper, "variable", "italic")
    add(0x1D6FC, greek_lower, "variable")
    add(0x1D71C, greek_upper, "tensor")
    add(0x1D736, greek_lower, "tensor")
    add(0x1D756, greek_upper, "sans", "bold")
    add(0x1D770, greek_lower, "sans", "bold")
    add(0x1D790, greek_upper, "sans", "bolditalic")
    add(0x1D7AA, greek_lower, "sans", "bolditalic")
    # Letterlike symbols that stand in for script/fraktur/double-struck letters.
    letterlike = {
        "ℬ": ("B", "script"), "ℰ": ("E", "script"), "ℱ": ("F", "script"),
        "ℋ": ("H", "script"), "ℐ": ("I", "script"), "ℒ": ("L", "script"),
        "ℳ": ("M", "script"), "ℛ": ("R", "script"), "ℯ": ("e", "script"),
        "ℊ": ("g", "script"), "ℴ": ("o", "script"),
        "ℭ": ("C", "fraktur"), "ℌ": ("H", "fraktur"), "ℑ": ("I", "fraktur"),
        "ℜ": ("R", "fraktur"), "ℨ": ("Z", "fraktur"),
        "ℂ": ("C", "blackboard"), "ℍ": ("H", "blackboard"), "ℕ": ("N", "blackboard"),
        "ℙ": ("P", "blackboard"), "ℚ": ("Q", "blackboard"), "ℝ": ("R", "blackboard"),
        "ℤ": ("Z", "blackboard"),
    }
    for ch, (base, role) in letterlike.items():
        table[ch] = (base, role, None)
    table["ℎ"] = ("h", "variable", None)
    table["ℓ"] = ("l", "variable", None)
    return table


_MATH_ALNUM = _build_alnum_table()


def decode_math_alphanumeric(ch: str) -> Optional[Tuple[str, Optional[str], Optional[str]]]:
    return _MATH_ALNUM.get(ch)


# ---------------------------------------------------------------------------
# Parsing state
# ---------------------------------------------------------------------------

class _Ctx:
    def __init__(self) -> None:
        self.unknown: List[str] = []
        self.warnings: List[str] = []


def _ctx_unknown(ctx: Optional[_Ctx], name: str) -> None:
    if ctx is not None and name not in ctx.unknown:
        ctx.unknown.append(name)


def _first_child(el: Any, name: str, ctx: Optional[_Ctx] = None) -> Any:
    for c in _effective_children(el):
        if _is_math(c, name):
            return c
    return None


def _children_named(el: Any, name: str) -> List[Any]:
    return [c for c in _effective_children(el) if _is_math(c, name)]


def _arg(el: Any, name: str, ctx: Optional[_Ctx] = None) -> List[Dict[str, Any]]:
    c = _first_child(el, name, ctx)
    if c is None:
        return []
    return _parse_seq(c, ctx)


def _val(el: Any, name: str, default: Optional[str] = None) -> Optional[str]:
    c = _first_child(el, name)
    if c is None:
        return default
    v = _attr_val(c)
    return default if v is None else v


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------

def _run_text(el: Any) -> str:
    parts: List[str] = []
    for c in _effective_children(el):
        if _is_math(c, "t"):
            parts.append(c.text or "")
    return "".join(parts)


def _run_has_aln(el: Any) -> bool:
    for c in _effective_children(el):
        if _is_math(c, "aln"):
            return True
    return False


_SPACE_CHARS = {" ", "\u00a0", "\u2002", "\u2003", "\u2004", "\u2005", "\u2006",
                "\u2007", "\u2008", "\u2009", "\u200a", "\u202f", "\u205f"}


def _space_from_char(ch: str) -> Dict[str, Any]:
    if ch == "\u2003":
        return space_node("quad")
    if ch == "\u2004":
        return space_node("thick")
    if ch == "\u205f":
        return space_node("medium")
    if ch == "\u2009":
        return space_node("thin")
    if ch == "\u2005":
        return space_node("custom", 0.25)
    return space_node("custom", 0.25)


def _parse_run(el: Any, ctx: Optional[_Ctx] = None) -> List[Dict[str, Any]]:
    if _run_has_aln(el):
        return [char_node("&", "symbol", props={"alignMark": True})]
    text = _run_text(el)
    if not text:
        return []
    rpr = _first_child(el, "rPr")
    nor = False
    lit = False
    sty: Optional[str] = None
    scr: Optional[str] = None
    if rpr is not None:
        nor = _first_child(rpr, "nor") is not None
        lit = _first_child(rpr, "lit") is not None
        sty = _val(rpr, "sty")
        scr = _val(rpr, "scr")
    color: Optional[str] = None
    word_bold = False
    word_italic = False
    for c in _effective_children(el):
        if _is_w(c, "rPr"):
            for rc in _effective_children(c):
                if _is_w(rc, "color"):
                    color = _attr_val(rc) or rc.get(f"{{{W}}}val") or rc.get("val")
                elif _is_w(rc, "b"):
                    v = _attr_val(rc)
                    word_bold = v is None or str(v).lower() in ON_OFF_TRUE
                elif _is_w(rc, "i"):
                    v = _attr_val(rc)
                    word_italic = v is None or str(v).lower() in ON_OFF_TRUE

    if nor or lit:
        return [text_node(text, "text", color=color)]

    out: List[Dict[str, Any]] = []
    for ch in text:
        if ch in _SPACE_CHARS:
            out.append(_space_from_char(ch))
            continue
        role: Optional[str] = None
        style: Optional[str] = None
        decoded = decode_math_alphanumeric(ch)
        if decoded is not None:
            base, role, style = decoded
            ch = base
        elif scr:
            if scr == "double-struck":
                role = "blackboard"
            elif scr == "fraktur":
                role = "fraktur"
            elif scr == "script":
                role = "script"
            elif scr == "monospace":
                role = "mono"
            elif scr == "sans-serif":
                role = "sans"
        if role is None:
            if sty == "p":
                if "0" <= ch <= "9":
                    role = "number"
                elif ch.isalpha():
                    role = "function"
                else:
                    from .astmodel import classify_role
                    role = classify_role(ch)
            elif sty == "b":
                role = "vector"
            elif sty == "bi":
                role = "tensor"
            elif sty in ("i", None, ""):
                from .astmodel import classify_role
                role = classify_role(ch)
            else:
                from .astmodel import classify_role
                role = classify_role(ch)
        if style is None and role not in ("vector", "tensor", "blackboard", "fraktur",
                                          "script", "mono", "sans"):
            if word_bold and word_italic:
                style = "bolditalic"
            elif word_bold:
                style = "bold"
            elif word_italic:
                style = "italic"
        out.append(char_node(ch, role, style=style, color=color))
    return out


# ---------------------------------------------------------------------------
# Structures
# ---------------------------------------------------------------------------

def _parse_frac(el: Any, ctx: Optional[_Ctx]) -> List[Dict[str, Any]]:
    fpr = _first_child(el, "fPr")
    typ = _val(fpr, "type", "bar") if fpr is not None else "bar"
    num = _arg(el, "num", ctx)
    den = _arg(el, "den", ctx)
    if typ == "noBar":
        return [template_node("frac", [num, den], {"variant": "noBar", "ommlType": "noBar"})]
    if typ == "skw":
        return [template_node("frac", [num, den], {"variant": "beveled", "ommlType": "skw"})]
    if typ == "lin":
        return [template_node("frac", [num, den], {"variant": "slash", "ommlType": "lin"})]
    return [template_node("frac", [num, den], {"variant": "bar"})]


def _parse_rad(el: Any, ctx: Optional[_Ctx]) -> List[Dict[str, Any]]:
    rpr = _first_child(el, "radPr")
    deg_el = _first_child(el, "deg")
    body = _arg(el, "e", ctx)
    deg = _parse_seq(deg_el, ctx) if deg_el is not None else []
    hidden = False
    if rpr is not None:
        dh = _first_child(rpr, "degHide")
        if dh is not None:
            hidden = _bool_attr(dh, True)
    if hidden or not deg:
        return [template_node("root", [body], {"index": False})]
    return [template_node("root", [body, deg], {"index": True})]


def _parse_scripts(el: Any, tag: str, ctx: Optional[_Ctx]) -> List[Dict[str, Any]]:
    base = _arg(el, "e", ctx)
    if tag == "sSup":
        sub: List[Dict[str, Any]] = []
        sup = _arg(el, "sup", ctx)
        if len(sup) == 1 and sup[0].get("type") == "char" and (sup[0].get("value") or "") in ("\u2032", "\u02b9", "'"):
            return [template_node("accent", [base], {"kind": "prime"})]
        props = {"hasSub": False, "hasSup": bool(sup)}
    elif tag == "sSub":
        sub = _arg(el, "sub", ctx)
        sup = []
        props = {"hasSub": bool(sub), "hasSup": False}
    elif tag == "sSubSup":
        sub = _arg(el, "sub", ctx)
        sup = _arg(el, "sup", ctx)
        props = {"hasSub": bool(sub), "hasSup": bool(sup)}
    else:  # sPre
        sub = _arg(el, "sub", ctx)
        sup = _arg(el, "sup", ctx)
        if len(base) == 1 and base[0].get("type") == "template" \
                and base[0].get("template") == "scripts" \
                and not (base[0].get("props") or {}).get("pre"):
            inner = base[0]
            inner_slots = list(inner.get("slots") or [])
            post_base = inner_slots[0] if inner_slots else []
            post_sub = inner_slots[1] if len(inner_slots) > 1 else []
            post_sup = inner_slots[2] if len(inner_slots) > 2 else []
            return [template_node("scripts", [post_base, sub, sup, post_sub, post_sup], {
                "pre": True, "tensor": True, "hasSub": bool(sub) or bool(post_sub),
                "hasSup": bool(sup) or bool(post_sup),
            })]
        props = {"pre": True, "hasSub": bool(sub), "hasSup": bool(sup)}
    return [template_node("scripts", [base, sub, sup], props)]


def _parse_nary(el: Any, ctx: Optional[_Ctx]) -> List[Dict[str, Any]]:
    npr = _first_child(el, "naryPr")
    op = "∫"
    lim_loc = "subSup"
    if npr is not None:
        op = _val(npr, "chr", "∫") or "∫"
        lim_loc = _val(npr, "limLoc", "subSup") or "subSup"
    sub = _arg(el, "sub", ctx)
    sup = _arg(el, "sup", ctx)
    body = _arg(el, "e", ctx)
    integral = any(c in "∫∬∭∮∯∰" for c in op)
    props: Dict[str, Any] = {
        "op": op,
        "limits": "abovebelow" if lim_loc == "undOvr" else "scripts",
        "integral": integral,
    }
    if len(op) > 1 and op not in BIG_OPS:
        props["operatorText"] = True
    return [template_node("nary", [body, sub, sup, [], []], props)]


def _parse_delimited(el: Any, ctx: Optional[_Ctx]) -> List[Dict[str, Any]]:
    dpr = _first_child(el, "dPr")
    beg = "("
    end = ")"
    sep = "|"
    grow = False
    if dpr is not None:
        b = _first_child(dpr, "begChr")
        e = _first_child(dpr, "endChr")
        s = _first_child(dpr, "sepChr")
        g = _first_child(dpr, "grow")
        if b is not None:
            beg = _attr_val(b) if _attr_val(b) is not None else ""
        if e is not None:
            end = _attr_val(e) if _attr_val(e) is not None else ""
        if s is not None:
            sep = _attr_val(s) if _attr_val(s) is not None else "|"
        if g is not None:
            grow = _bool_attr(g, True)
    segs = [_parse_seq(c, ctx) for c in _children_named(el, "e")]
    if not segs:
        segs = [[]]
    if len(segs) == 1:
        seg = segs[0]
        if len(seg) == 1 and seg[0].get("type") == "template":
            node = seg[0]
            if node.get("template") == "frac" and (node.get("props") or {}).get("variant") == "noBar" \
                    and beg == "(" and end == ")":
                slots = node.get("slots") or [[], []]
                return [template_node("binom", [slots[0] if len(slots) > 0 else [],
                                                slots[1] if len(slots) > 1 else []], {})]
        if len(seg) == 1 and seg[0].get("type") == "pile":
            rows = seg[0].get("rows") or [[]]
            cprops: Dict[str, Any] = {}
            if beg != "{" or end != "":
                cprops = {"left": beg, "right": end}
            return [template_node("cases", rows, cprops)]
        if len(seg) == 1 and seg[0].get("type") == "matrix":
            fence = {("(", ")"): "paren", ("[", "]"): "bracket", ("{", "}"): "brace",
                     ("{", ""): "braceLeft", ("", "}"): "braceRight",
                     ("|", "|"): "bar", ("‖", "‖"): "norm"}.get((beg, end))
            if fence is not None:
                node = clone(seg[0])
                nprops = dict(node.get("props") or {})
                nprops["fence"] = fence
                node["props"] = nprops
                return [node]
        props = {"left": beg, "right": end}
        return [template_node("fence", [seg], props)]
    props = {"left": beg, "right": end, "middle": sep}
    return [template_node("fence", segs, props)]


def _parse_matrix(el: Any, ctx: Optional[_Ctx]) -> List[Dict[str, Any]]:
    mpr = _first_child(el, "mPr")
    col_aligns: List[str] = []
    extra_props: Dict[str, Any] = {}
    if mpr is not None:
        base_jc = _val(mpr, "baseJc")
        if base_jc:
            extra_props["ommlBaseJc"] = base_jc
        mcs = _first_child(mpr, "mcs")
        if mcs is not None:
            for mc in _children_named(mcs, "mc"):
                mcpr = _first_child(mc, "mcPr")
                count = 1
                jc = "center"
                if mcpr is not None:
                    cnt = _val(mcpr, "count", "1")
                    try:
                        count = max(1, int(cnt or "1"))
                    except ValueError:
                        count = 1
                    jc = _val(mcpr, "mcJc", "center") or "center"
                a = {"left": "l", "right": "r", "center": "c", "inside": "c", "outside": "c"}.get(jc, "c")
                col_aligns.extend([a] * count)
    rows: List[List[List[Dict[str, Any]]]] = []
    for mr in _children_named(el, "mr"):
        cells = [_parse_seq(c, ctx) for c in _children_named(mr, "e")]
        rows.append(cells)
    if not rows:
        rows = [[[]]]
    ncols = max(len(r) for r in rows + [[[]]])
    grid = [r + [[] for _ in range(ncols - len(r))] for r in rows]
    props: Dict[str, Any] = {"align": (col_aligns[0] if col_aligns else "c")}
    if col_aligns:
        props["colAligns"] = col_aligns[:ncols] if len(col_aligns) >= ncols else col_aligns + ["c"] * (ncols - len(col_aligns))
    props.update(extra_props)
    node = {
        "type": "matrix",
        "rows": [{"cells": cells} for cells in grid],
        "props": props,
    }
    return [node]


def _parse_eqarr(el: Any, ctx: Optional[_Ctx]) -> List[Dict[str, Any]]:
    rows: List[List[Dict[str, Any]]] = []
    has_amp = False
    for e in _children_named(el, "e"):
        row = _parse_seq(e, ctx)
        for i, n in enumerate(row):
            if n.get("type") == "char" and n.get("value") == "&":
                n = dict(n)
                n["props"] = dict(n.get("props") or {})
                n["props"]["alignMark"] = True
                row[i] = n
                has_amp = True
        rows.append(row)
    if not rows:
        rows = [[]]
    return [{"type": "pile", "rows": rows, "props": {"align": "al" if has_amp else "c"}}]


def _parse_accent(el: Any, ctx: Optional[_Ctx]) -> List[Dict[str, Any]]:
    apr = _first_child(el, "accPr")
    chr_ = "^"
    if apr is not None:
        c = _first_child(apr, "chr")
        if c is not None and _attr_val(c) is not None:
            chr_ = _attr_val(c) or ""
    body = _arg(el, "e", ctx)
    kind = ACCENT_CHAR_TO_KIND.get(chr_)
    props: Dict[str, Any] = {}
    if kind is None:
        kind = "hat"
        props["ommlChr"] = chr_
    props["kind"] = kind
    return [template_node("accent", [body], props)]


def _parse_bar(el: Any, ctx: Optional[_Ctx]) -> List[Dict[str, Any]]:
    bpr = _first_child(el, "barPr")
    pos = _val(bpr, "pos", "top") if bpr is not None else "top"
    body = _arg(el, "e", ctx)
    return [template_node("overunder", [body], {"kind": "underline" if pos == "bot" else "overline"})]


def _parse_group_chr(el: Any, ctx: Optional[_Ctx]) -> List[Dict[str, Any]]:
    gpr = _first_child(el, "groupChrPr")
    chr_ = "⏞"
    pos = "top"
    if gpr is not None:
        chr_ = _val(gpr, "chr", "⏞") or "⏞"
        pos = _val(gpr, "pos", "top") or "top"
    body = _arg(el, "e", ctx)
    if chr_ == "→":
        kind = "underarrow" if pos == "bot" else "overarrow"
    elif chr_ == "←":
        kind = "underleftarrow" if pos == "bot" else "overleftarrow"
    elif chr_ == "↔":
        kind = "overleftrightarrow"
    elif chr_ in ("⏟", "}"):
        kind = "underbrace"
    elif chr_ in ("⏞", "{"):
        kind = "overbrace"
    else:
        kind = "underbrace" if pos == "bot" else "overbrace"
    return [template_node("overunder", [body], {"kind": kind})]


def _parse_limit(el: Any, tag: str, ctx: Optional[_Ctx]) -> List[Dict[str, Any]]:
    is_over = tag == "limUpp"
    base = _arg(el, "e", ctx)
    lim = _arg(el, "lim", ctx)
    base_text = to_plain_text(base).strip()
    if base_text in BIG_OPS or base_text in LIMIT_NAMES:
        op = base_text
        integral = any(c in "∫∬∭∮∯∰" for c in op)
        props: Dict[str, Any] = {
            "op": op,
            "limits": "abovebelow",
            "integral": integral,
        }
        if op not in BIG_OPS:
            props["operatorText"] = True
        sub = [] if is_over else lim
        sup = lim if is_over else []
        return [template_node("nary", [[], sub, sup, [], []], props)]
    arrow_kind = None
    if len(base) == 1 and base[0].get("type") == "char":
        arrow_kind = ARROW_CHARS_TO_KIND.get(base[0].get("value") or "")
    if arrow_kind is not None:
        above = lim if is_over else []
        below = [] if is_over else lim
        return [template_node("arrow", [above, below], {"kind": arrow_kind})]
    if len(base) == 1 and base[0].get("type") == "template":
        base_node = base[0]
        if base_node.get("template") == "overunder":
            node = clone(base_node)
            slots = list(node.get("slots") or [])
            while len(slots) < 2:
                slots.append([])
            slots[1] = lim
            node["slots"] = slots
            return [node]
        if base_node.get("template") == "arrow":
            node = clone(base_node)
            slots = list(node.get("slots") or [])
            while len(slots) < 2:
                slots.append([])
            if is_over:
                slots[0] = lim
            else:
                slots[1] = lim
            node["slots"] = slots
            return [node]
        if base_node.get("template") == "nary":
            node = clone(base_node)
            slots = list(node.get("slots") or [])
            while len(slots) < 5:
                slots.append([])
            if is_over:
                slots[2] = lim
            else:
                slots[1] = lim
            node["slots"] = slots
            return [node]
    return [template_node("overunder", [base, lim], {"kind": "overset" if is_over else "underset"})]


def _parse_func(el: Any, ctx: Optional[_Ctx]) -> List[Dict[str, Any]]:
    fname = _first_child(el, "fName")
    name_nodes = _parse_seq(fname, ctx) if fname is not None else []
    body = _arg(el, "e", ctx)
    if len(name_nodes) == 1 and name_nodes[0].get("type") == "template" \
            and name_nodes[0].get("template") == "nary":
        node = clone(name_nodes[0])
        slots = list(node.get("slots") or [])
        while len(slots) < 5:
            slots.append([])
        slots[0] = body
        node["slots"] = slots
        return [node]
    return name_nodes + body


def _parse_box(el: Any, tag: str, ctx: Optional[_Ctx]) -> List[Dict[str, Any]]:
    pr = _first_child(el, "borderBoxPr" if tag == "borderBox" else "boxPr")
    body = _arg(el, "e", ctx)
    flags: List[str] = []
    strike_flags: List[str] = []
    if pr is not None:
        for c in _effective_children(pr):
            name = local_name(getattr(c, "tag", ""))
            if name in ("ctrlPr",):
                continue
            if name in ("strikeH", "strikeV", "strikeBLTR", "strikeTLBR"):
                if _bool_attr(c, True):
                    strike_flags.append(name)
                continue
            if name in ("opEmu", "noBreak", "dAln", "alnScr", "hideTop", "hideBot",
                        "hideLeft", "hideRight"):
                if _bool_attr(c, True):
                    flags.append(name)
    if strike_flags:
        if any(f in ("strikeBLTR", "strikeTLBR") for f in strike_flags):
            kind = "cross"
        else:
            kind = "single"
        props: Dict[str, Any] = {"kind": kind, "ommlStrike": strike_flags}
        if tag == "box":
            props["ommlTag"] = "box"
        return [{"type": "strike", "slots": [body], "props": props}]
    props = {"shape": "rect"}
    if tag == "box":
        props["ommlTag"] = "box"
    if flags:
        props["ommlBoxFlags"] = flags
    return [{"type": "box", "slots": [body], "props": props}]


def _parse_phant(el: Any, ctx: Optional[_Ctx]) -> List[Dict[str, Any]]:
    ppr = _first_child(el, "phantPr")
    body = _arg(el, "e", ctx)
    show = True
    flags: List[str] = []
    if ppr is not None:
        sh = _first_child(ppr, "show")
        if sh is not None:
            show = _bool_attr(sh, True)
        for name in ("zeroWid", "zeroAsc", "zeroDesc", "transp"):
            c = _first_child(ppr, name)
            if c is not None and _bool_attr(c, True):
                flags.append(name)
    if not show:
        props: Dict[str, Any] = {}
        if flags:
            props["ommlPhantFlags"] = flags
        return [template_node("phantom", [body], props)]
    return body


# ---------------------------------------------------------------------------
# Sequence dispatch
# ---------------------------------------------------------------------------

def _parse_seq(el: Any, ctx: Optional[_Ctx] = None) -> List[Dict[str, Any]]:
    if el is None:
        return []
    out: List[Dict[str, Any]] = []
    for child in _effective_children(el):
        tag = getattr(child, "tag", None)
        if not isinstance(tag, str):
            continue
        uri = ns_uri(tag)
        name = local_name(tag)
        if uri in M_URIS:
            out.extend(_parse_math_element(child, name, ctx))
        elif uri == A14 and name == "m":
            for sub in _effective_children(child):
                out.extend(_parse_seq(sub, ctx))
        elif uri in W_URIS:
            # Document-level markers occasionally appear inside math content.
            continue
        elif uri == MC:
            continue
        else:
            # Foreign namespace inside math: keep visible math content, if any.
            out.extend(_parse_seq(child, ctx))
    return out


def _parse_math_element(el: Any, name: str, ctx: Optional[_Ctx] = None) -> List[Dict[str, Any]]:
    if name in PROPERTY_LOCALS:
        return []
    if name == "oMath":
        return _parse_seq(el, ctx)
    if name == "oMathPara":
        out: List[Dict[str, Any]] = []
        for c in _effective_children(el):
            if _is_math(c, "oMath"):
                out.extend(_parse_seq(c, ctx))
            elif _is_math(c) and local_name(c.tag) not in PROPERTY_LOCALS:
                out.extend(_parse_math_element(c, local_name(c.tag), ctx))
        return out
    if name in ("r",):
        return _parse_run(el, ctx)
    if name == "f":
        return _parse_frac(el, ctx)
    if name == "rad":
        return _parse_rad(el, ctx)
    if name in ("sSup", "sSub", "sSubSup", "sPre"):
        return _parse_scripts(el, name, ctx)
    if name == "nary":
        return _parse_nary(el, ctx)
    if name == "d":
        return _parse_delimited(el, ctx)
    if name == "m":
        return _parse_matrix(el, ctx)
    if name == "eqArr":
        return _parse_eqarr(el, ctx)
    if name == "acc":
        return _parse_accent(el, ctx)
    if name == "bar":
        return _parse_bar(el, ctx)
    if name == "groupChr":
        return _parse_group_chr(el, ctx)
    if name in ("limLow", "limUpp"):
        return _parse_limit(el, name, ctx)
    if name == "func":
        return _parse_func(el, ctx)
    if name in ("box", "borderBox"):
        return _parse_box(el, name, ctx)
    if name == "phant":
        return _parse_phant(el, ctx)
    if name in ("e", "num", "den", "sub", "sup", "deg", "lim", "fName"):
        return _parse_seq(el, ctx)
    # Unknown math element: preserve visible children.
    _ctx_unknown(ctx, name)
    return _parse_seq(el, ctx)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def _iter_math_candidates(el: Any) -> Iterator[Any]:
    for c in _effective_children(el):
        tag = getattr(c, "tag", None)
        if not isinstance(tag, str):
            continue
        if _is_math(c, "oMathPara") or _is_math(c, "oMath"):
            yield c
            continue
        if tag == f"{{{A14}}}m" or not _is_math(c):
            yield from _iter_math_candidates(c)


def _find_math_root(el: Any) -> Tuple[Any, str]:
    """Return (math element, kind hint) for an element or container."""
    if _is_math(el, "oMathPara"):
        return el, "display"
    if _is_math(el, "oMath"):
        return el, "inline"
    if getattr(el, "tag", None) == f"{{{A14}}}m":
        for c in _effective_children(el):
            if _is_math(c):
                return _find_math_root(c)
    for c in _iter_math_candidates(el):
        return _find_math_root(c)
    return el, "display"


def omml_element_to_ast(el: Any, *, style: Optional[str] = None,
                        report: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Convert an OMML element (``m:oMath``, ``m:oMathPara`` or wrapper)."""
    ctx = _Ctx()
    root, hint = _find_math_root(el)
    metadata: Dict[str, Any] = {}
    if _is_math(root, "oMathPara"):
        kind = "inline" if style == "inline" else "display"
        jc = None
        pr = _first_child(root, "oMathParaPr")
        if pr is not None:
            jc = _val(pr, "jc")
        children: List[Dict[str, Any]] = []
        for c in _effective_children(root):
            if _is_math(c, "oMath"):
                children.extend(_parse_seq(c, ctx))
            elif _is_math(c) and local_name(c.tag) not in PROPERTY_LOCALS:
                children.extend(_parse_math_element(c, local_name(c.tag), ctx))
        if jc:
            metadata["omml"] = {"jc": jc}
    elif _is_math(root, "oMath"):
        kind = style or "inline"
        children = _parse_seq(root, ctx)
    elif ns_uri(root.tag) in M_URIS and local_name(root.tag):
        kind = style or ("display" if hint == "display" else "inline")
        children = _parse_math_element(root, local_name(root.tag), ctx)
    else:
        kind = style or ("display" if hint == "display" else "inline")
        # Wrapper such as w:p or a14:m: search the effective tree for math.
        found = next(iter(_iter_math_candidates(root)), None)
        if found is not None:
            return omml_element_to_ast(found, style=style, report=report)
        children = _parse_seq(root, ctx)
    ast = create_math(children, style=kind, metadata=metadata or None)
    if report is not None:
        report.setdefault("unknown", [])
        for u in ctx.unknown:
            if u not in report["unknown"]:
                report["unknown"].append(u)
        report.setdefault("warnings", []).extend(ctx.warnings)
    return ast


def omml_to_ast(omml: Any, *, style: Optional[str] = None,
                report: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Convert an OMML XML string/bytes or element to a normalised AST."""
    if isinstance(omml, (bytes, bytearray)):
        el = ET.fromstring(bytes(omml))
    elif isinstance(omml, str):
        el = ET.fromstring(omml)
    else:
        el = omml
    return normalize_math(omml_element_to_ast(el, style=style, report=report))


__all__ = ["omml_to_ast", "omml_element_to_ast", "decode_math_alphanumeric",
           "M", "M_STRICT", "W", "A14", "MC", "local_name", "ns_uri"]
