"""OMML (ISO/IEC 29500-1 §22.1) builders, formatting, hashing, linearisation.

The functions here are deliberately dependency-light: they build lxml
elements in the ``m`` namespace (``http://schemas.openxmlformats.org/
officeDocument/2006/math``) that can be dropped straight into a ``w:p``
(Word) or an ``a14:m`` (PowerPoint).
"""
from __future__ import annotations

import copy
import re
from typing import Iterable, List, Optional, Sequence, Union

from lxml import etree

from .namespaces import M, W, A, XML
from .xmlutil import clark, ensure_child_in_order, localname

Element = etree._Element


def m(name: str) -> str:
    return clark(M, name)


def w(name: str) -> str:
    return clark(W, name)


def a(name: str) -> str:
    return clark(A, name)


def _el(tag: str, *children: Optional[Element], **attrs) -> Element:
    el = etree.Element(tag)
    for c in children:
        if c is not None:
            el.append(c)
    for k, v in attrs.items():
        if v is not None:
            el.set(k if k.startswith("{") else k, str(v))
    return el


def _mval(tag: str, val: str) -> Element:
    el = etree.Element(m(tag))
    el.set(m("val"), val)
    return el


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------

def mr(text: str, *, sty: Optional[str] = None, nor: bool = False,
       scr: Optional[str] = None, literal: bool = False,
       rpr: Optional[Element] = None) -> Element:
    """Math run.  ``sty``: 'p' upright, 'b' bold, 'i' italic, 'bi' bold-italic.

    ``nor`` builds ``<m:nor/>`` (normal text, e.g. chemistry labels / words);
    ``scr`` builds ``<m:scr m:val="..."/>`` (fraktur, script, double-struck,
    sans-serif, monospace).
    """
    r = etree.Element(m("r"))
    if nor or sty or scr or literal:
        mrpr = etree.SubElement(r, m("rPr"))
        if literal:
            etree.SubElement(mrpr, m("lit"))
        if nor:
            etree.SubElement(mrpr, m("nor"))
        if scr:
            e = etree.SubElement(mrpr, m("scr"))
            e.set(m("val"), scr)
        if sty:
            e = etree.SubElement(mrpr, m("sty"))
            e.set(m("val"), sty)
    if rpr is not None:
        r.append(copy.deepcopy(rpr))
    t = etree.SubElement(r, m("t"))
    t.text = text
    if text[:1].isspace() or text[-1:].isspace() or "  " in text:
        t.set(clark(XML, "space"), "preserve")
    return r


def mi(text: str) -> Element:
    """Identifier (math italic by default)."""
    return mr(text)


def mn(text: str) -> Element:
    """Number / operator run (upright)."""
    return mr(text, sty="p")


def mo(text: str) -> Element:
    return mr(text, sty="p")


def mtext(text: str) -> Element:
    return mr(text, nor=True)


def _slot(tag: str, *children: Element) -> Element:
    el = etree.Element(m(tag))
    for c in children:
        el.append(c)
    return el


def _e(*children: Element) -> Element:
    return _slot("e", *children)


def o_math(*children: Element) -> Element:
    return _slot("oMath", *children)


def o_math_para(*children: Element, jc: Optional[str] = None,
                nsmap: Optional[dict] = None) -> Element:
    el = etree.Element(m("oMathPara"), nsmap=nsmap) if nsmap else etree.Element(m("oMathPara"))
    if jc:
        pr = etree.SubElement(el, m("oMathParaPr"))
        j = etree.SubElement(pr, m("jc"))
        j.set(m("val"), jc)
    for c in children:
        el.append(c)
    return el


def frac(num: Sequence[Element], den: Sequence[Element], *,
         ftype: Optional[str] = None, nsmap: Optional[dict] = None) -> Element:
    f = etree.Element(m("f"), nsmap=nsmap) if nsmap else etree.Element(m("f"))
    if ftype:
        pr = etree.SubElement(f, m("fPr"))
        t = etree.SubElement(pr, m("type"))
        t.set(m("val"), ftype)
    f.append(_slot("num", *num))
    f.append(_slot("den", *den))
    return f


def rad(e: Sequence[Element], deg: Optional[Sequence[Element]] = None) -> Element:
    r = etree.Element(m("rad"))
    pr = etree.SubElement(r, m("radPr"))
    if deg is None:
        dh = etree.SubElement(pr, m("degHide"))
        dh.set(m("val"), "1")
        etree.SubElement(r, m("deg"))
    else:
        r.append(_slot("deg", *deg))
    r.append(_e(*e))
    return r


def s_sup(e: Sequence[Element], sup: Sequence[Element]) -> Element:
    el = etree.Element(m("sSup"))
    el.append(_e(*e))
    el.append(_slot("sup", *sup))
    return el


def s_sub(e: Sequence[Element], sub: Sequence[Element]) -> Element:
    el = etree.Element(m("sSub"))
    el.append(_e(*e))
    el.append(_slot("sub", *sub))
    return el


def s_sub_sup(e: Sequence[Element], sub: Sequence[Element], sup: Sequence[Element]) -> Element:
    el = etree.Element(m("sSubSup"))
    el.append(_e(*e))
    el.append(_slot("sub", *sub))
    el.append(_slot("sup", *sup))
    return el


def s_pre(sub: Sequence[Element], sup: Sequence[Element], e: Sequence[Element]) -> Element:
    el = etree.Element(m("sPre"))
    el.append(_slot("sub", *sub))
    el.append(_slot("sup", *sup))
    el.append(_e(*e))
    return el


NARY_CHARS = {
    "sum": "∑", "prod": "∏", "coprod": "∐", "int": "∫", "iint": "∬",
    "iiint": "∭", "oint": "∮", "bigcup": "⋃", "bigcap": "⋂",
    "bigoplus": "⨁", "bigotimes": "⨂", "bigvee": "⋁", "bigwedge": "⋀",
}


def nary(chr_: str = "∫", *, sub: Optional[Sequence[Element]] = None,
         sup: Optional[Sequence[Element]] = None, e: Sequence[Element] = (),
         lim_loc: str = "subSup", grow: Optional[bool] = None,
         sub_hide: Optional[bool] = None, sup_hide: Optional[bool] = None) -> Element:
    el = etree.Element(m("nary"))
    pr = etree.SubElement(el, m("naryPr"))
    c = etree.SubElement(pr, m("chr"))
    c.set(m("val"), chr_)
    ll = etree.SubElement(pr, m("limLoc"))
    ll.set(m("val"), lim_loc)
    if grow is not None:
        etree.SubElement(pr, m("grow")).set(m("val"), "1" if grow else "0")
    if sub_hide is None:
        sub_hide = sub is None or len(sub) == 0
    if sup_hide is None:
        sup_hide = sup is None or len(sup) == 0
    if sub_hide:
        etree.SubElement(pr, m("subHide")).set(m("val"), "1")
    if sup_hide:
        etree.SubElement(pr, m("supHide")).set(m("val"), "1")
    el.append(_slot("sub", *(sub or [])))
    el.append(_slot("sup", *(sup or [])))
    el.append(_e(*e))
    return el


def d(children: Sequence[Sequence[Element]], *, beg: str = "(", end: str = ")",
      sep: Optional[str] = None, grow: Optional[bool] = None) -> Element:
    el = etree.Element(m("d"))
    pr = etree.SubElement(el, m("dPr"))
    b = etree.SubElement(pr, m("begChr"))
    b.set(m("val"), beg)
    if sep is not None:
        s = etree.SubElement(pr, m("sepChr"))
        s.set(m("val"), sep)
    e = etree.SubElement(pr, m("endChr"))
    e.set(m("val"), end)
    if grow is not None:
        etree.SubElement(pr, m("grow")).set(m("val"), "1" if grow else "0")
    for ch in children:
        el.append(_e(*ch))
    return el


def matrix(rows: Sequence[Sequence[Sequence[Element]]], *,
           jc: Optional[str] = None) -> Element:
    el = etree.Element(m("m"))
    if jc:
        pr = etree.SubElement(el, m("mPr"))
        bj = etree.SubElement(pr, m("baseJc"))
        bj.set(m("val"), jc)
        mcs = etree.SubElement(pr, m("mcs"))
        mc = etree.SubElement(mcs, m("mc"))
        mcpr = etree.SubElement(mc, m("mcPr"))
        etree.SubElement(mcpr, m("count")).set(m("val"), str(len(rows[0]) if rows else 1))
        etree.SubElement(mcpr, m("mcJc")).set(m("val"), jc)
    for row in rows:
        mr_el = etree.SubElement(el, m("mr"))
        for cell in row:
            mr_el.append(_e(*cell))
    return el


def eq_arr(lines: Sequence[Sequence[Element]]) -> Element:
    el = etree.Element(m("eqArr"))
    for line in lines:
        el.append(_e(*line))
    return el


ACCENT_CHARS = {
    "hat": "\u0302", "^": "\u0302", "tilde": "\u0303", "~": "\u0303",
    "bar": "\u0305", "vec": "\u20d7", "dot": "\u0307", "ddot": "\u0308",
    "dddot": "\u20db", "check": "\u030c", "breve": "\u0306",
    "acute": "\u0301", "grave": "\u0300", "mathring": "\u030a",
}


def acc(chr_: str, e: Sequence[Element]) -> Element:
    el = etree.Element(m("acc"))
    pr = etree.SubElement(el, m("accPr"))
    c = etree.SubElement(pr, m("chr"))
    c.set(m("val"), chr_)
    el.append(_e(*e))
    return el


def bar(e: Sequence[Element], pos: str = "top") -> Element:
    el = etree.Element(m("bar"))
    pr = etree.SubElement(el, m("barPr"))
    p = etree.SubElement(pr, m("pos"))
    p.set(m("val"), pos)
    el.append(_e(*e))
    return el


def func(name: Sequence[Element], e: Sequence[Element]) -> Element:
    el = etree.Element(m("func"))
    el.append(_slot("fName", *name))
    el.append(_e(*e))
    return el


def lim_low(e: Sequence[Element], lim: Sequence[Element]) -> Element:
    el = etree.Element(m("limLow"))
    el.append(_e(*e))
    el.append(_slot("lim", *lim))
    return el


def lim_upp(e: Sequence[Element], lim: Sequence[Element]) -> Element:
    el = etree.Element(m("limUpp"))
    el.append(_e(*e))
    el.append(_slot("lim", *lim))
    return el


def box(e: Sequence[Element]) -> Element:
    el = etree.Element(m("box"))
    el.append(_e(*e))
    return el


def border_box(e: Sequence[Element]) -> Element:
    el = etree.Element(m("borderBox"))
    el.append(_e(*e))
    return el


def group_chr(chr_: str, e: Sequence[Element], pos: str = "bot") -> Element:
    el = etree.Element(m("groupChr"))
    pr = etree.SubElement(el, m("groupChrPr"))
    etree.SubElement(pr, m("chr")).set(m("val"), chr_)
    etree.SubElement(pr, m("pos")).set(m("val"), pos)
    el.append(_e(*e))
    return el


def phant(e: Sequence[Element]) -> Element:
    el = etree.Element(m("phant"))
    el.append(_e(*e))
    return el


# ---------------------------------------------------------------------------
# Run property formatting (batch format)
# ---------------------------------------------------------------------------

def _get_or_create_w_rpr(r: Element) -> Element:
    """Inside m:r or m:ctrlPr, return/create w:rPr in the right position."""
    existing = r.find(w("rPr"))
    if existing is not None:
        return existing
    rpr = etree.Element(w("rPr"))
    if r.tag == m("r"):
        mrpr = r.find(m("rPr"))
        if mrpr is not None:
            mrpr.addnext(rpr)
        else:
            r.insert(0, rpr)
    else:
        r.insert(0, rpr)
    return rpr


def _set_run_props(rpr: Element, *, size_pt: Optional[float] = None,
                   color: Optional[str] = None, font: Optional[str] = None,
                   bold: Optional[bool] = None, italic: Optional[bool] = None) -> None:
    from .xmlutil import W_RPR_ORDER
    if font:
        rf = ensure_child_in_order(rpr, w("rFonts"), W_RPR_ORDER)
        for a in ("ascii", "hAnsi", "cs", "eastAsia"):
            rf.set(w(a), font)
    if bold is not None:
        for name in ("b", "bCs"):
            el = ensure_child_in_order(rpr, w(name), W_RPR_ORDER)
            if bold:
                el.attrib.pop(w("val"), None)
            else:
                el.set(w("val"), "0")
    if italic is not None:
        for name in ("i", "iCs"):
            el = ensure_child_in_order(rpr, w(name), W_RPR_ORDER)
            if italic:
                el.attrib.pop(w("val"), None)
            else:
                el.set(w("val"), "0")
    if color:
        el = ensure_child_in_order(rpr, w("color"), W_RPR_ORDER)
        el.set(w("val"), color.lstrip("#").upper())
    if size_pt is not None:
        half = str(int(round(size_pt * 2)))
        for name in ("sz", "szCs"):
            el = ensure_child_in_order(rpr, w(name), W_RPR_ORDER)
            el.set(w("val"), half)


def _set_math_style(r: Element, *, bold: Optional[bool], italic: Optional[bool]) -> None:
    if bold is None and italic is None:
        return
    mrpr = r.find(m("rPr"))
    if mrpr is None:
        mrpr = etree.Element(m("rPr"))
        r.insert(0, mrpr)
    existing = mrpr.find(m("sty"))
    cur = existing.get(m("val")) if existing is not None else None
    if cur is None:
        cur = "i" if r.find(m("rPr")) is None else "p"
        # default for a plain math run is italic in Word; but operators/numbers
        # in our own builders set sty='p' explicitly.  Only adjust when asked.
        cur = cur or "i"
    b = bold if bold is not None else ("b" in cur)
    i = italic if italic is not None else ("i" in cur and cur != "bi" or cur == "bi")
    if italic is not None:
        i = italic
    if bold is not None:
        b = bold
    if italic is not None and bold is None:
        b = "b" in cur
    val = ("b" if b else "") + ("i" if i else "")
    if existing is not None:
        mrpr.remove(existing)
    if val in ("", "p"):
        if val == "p":
            etree.SubElement(mrpr, m("sty")).set(m("val"), "p")
        else:
            etree.SubElement(mrpr, m("sty")).set(m("val"), "p")
    else:
        etree.SubElement(mrpr, m("sty")).set(m("val"), val)


_A_RPR_ORDER = [
    "ln", "noFill", "solidFill", "gradFill", "blipFill", "pattFill", "grpFill",
    "effectLst", "effectDag", "highlight", "uLnTx", "uLn", "uFillTx", "uFill",
    "latin", "ea", "cs", "sym", "hlinkClick", "hlinkMouseOver", "rtl", "extLst",
]

_PPTX_NAMED_COLORS = {
    "black": "000000", "white": "FFFFFF", "red": "FF0000", "green": "008000",
    "blue": "0000FF", "yellow": "FFFF00", "gray": "808080", "grey": "808080",
    "orange": "FFA500", "purple": "800080", "navy": "000080", "teal": "008080",
    "maroon": "800000", "silver": "C0C0C0", "aqua": "00FFFF", "fuchsia": "FF00FF",
    "lime": "00FF00", "olive": "808000",
}


def _pptx_rgb(color: Optional[str]) -> Optional[str]:
    """Normalise a CSS-style colour to the six-digit RGB DrawingML expects."""
    if not color:
        return None
    text = str(color).strip()
    if text.startswith("#"):
        text = text[1:]
    if re.fullmatch(r"[0-9A-Fa-f]{3}", text):
        text = "".join(ch * 2 for ch in text)
    if re.fullmatch(r"[0-9A-Fa-f]{6}", text):
        return text.upper()
    return _PPTX_NAMED_COLORS.get(text.lower())


def _ensure_a_child(rpr: Element, tag: str, order: List[str]) -> Element:
    existing = rpr.find(tag)
    if existing is not None:
        return existing
    el = etree.Element(tag)
    rank = order.index(localname(tag)) if localname(tag) in order else len(order)
    pos = len(rpr)
    for i, child in enumerate(rpr):
        if not isinstance(child.tag, str):
            continue
        cr = order.index(localname(child.tag)) if localname(child.tag) in order else len(order)
        if cr > rank:
            pos = i
            break
    rpr.insert(pos, el)
    return el


def _get_or_create_a_rpr(el: Element) -> Element:
    """Inside m:r or m:ctrlPr, return/create DrawingML a:rPr in the right position.

    Older builds wrote WordprocessingML w:rPr into slides; any such element is
    migrated to a:rPr and removed so the package stays valid PresentationML.
    """
    rpr = el.find(a("rPr"))
    legacy = el.find(w("rPr"))
    if rpr is None:
        rpr = etree.Element(a("rPr"))
        rpr.set("lang", "en-US")
        if el.tag == m("r"):
            mrpr = el.find(m("rPr"))
            if mrpr is not None:
                mrpr.addnext(rpr)
            else:
                el.insert(0, rpr)
        else:
            el.insert(0, rpr)
    if legacy is not None:
        for name in ("b", "i"):
            val = legacy.get(w(name))
            if val is not None and rpr.get(name) is None:
                rpr.set(name, "0" if val in ("0", "false") else "1")
        sz = legacy.find(w("sz"))
        if sz is not None and rpr.get("sz") is None:
            try:
                rpr.set("sz", str(int(sz.get(w("val")) or "0") * 50))
            except ValueError:
                pass
        col = legacy.find(w("color"))
        if col is not None and rpr.find(a("solidFill")) is None:
            rgb = _pptx_rgb(col.get(w("val")))
            if rgb:
                fill = _ensure_a_child(rpr, a("solidFill"), _A_RPR_ORDER)
                clr = etree.SubElement(fill, a("srgbClr"))
                clr.set("val", rgb)
        fonts = legacy.find(w("rFonts"))
        if fonts is not None and rpr.find(a("latin")) is None:
            face = fonts.get(w("ascii")) or fonts.get(w("hAnsi")) or ""
            if face:
                latin = _ensure_a_child(rpr, a("latin"), _A_RPR_ORDER)
                latin.set("typeface", face)
        el.remove(legacy)
    return rpr


def _set_a_rpr_props(rpr: Element, *, size_pt: Optional[float] = None,
                     color: Optional[str] = None, font: Optional[str] = None,
                     bold: Optional[bool] = None, italic: Optional[bool] = None) -> None:
    if bold is not None:
        rpr.set("b", "1" if bold else "0")
    if italic is not None:
        rpr.set("i", "1" if italic else "0")
    if size_pt is not None:
        rpr.set("sz", str(int(round(size_pt * 100))))
    if color:
        rgb = _pptx_rgb(color)
        if rgb:
            fill = _ensure_a_child(rpr, a("solidFill"), _A_RPR_ORDER)
            for child in list(fill):
                fill.remove(child)
            clr = etree.SubElement(fill, a("srgbClr"))
            clr.set("val", rgb)
    if font:
        latin = _ensure_a_child(rpr, a("latin"), _A_RPR_ORDER)
        latin.set("typeface", font)


def apply_format(root: Element, *, size_pt: Optional[float] = None,
                 color: Optional[str] = None, font: Optional[str] = None,
                 bold: Optional[bool] = None, italic: Optional[bool] = None) -> int:
    """Apply font size/colour/font to every math run and control property.

    Returns the number of runs touched.
    """
    n = 0
    for r in root.iter(m("r")):
        rpr = _get_or_create_w_rpr(r)
        _set_run_props(rpr, size_pt=size_pt, color=color, font=font,
                       bold=None, italic=None)
        if bold is not None or italic is not None:
            _set_math_style(r, bold=bold, italic=italic)
        n += 1
    for cp in root.iter(m("ctrlPr")):
        rpr = _get_or_create_w_rpr(cp)
        _set_run_props(rpr, size_pt=size_pt, color=color, font=font,
                       bold=bold, italic=italic)
    for para in root.iter(m("oMathParaPr")):
        cp = para.find(m("ctrlPr"))
        if cp is None:
            cp = etree.SubElement(para, m("ctrlPr"))
        rpr = _get_or_create_w_rpr(cp)
        _set_run_props(rpr, size_pt=size_pt, color=color, font=font)
    return n


def ensure_pptx_runs(root: Element, *, font_size_pt: Optional[float] = None) -> int:
    """Give every PowerPoint math run a DrawingML a:rPr (PowerPoint convention)."""
    n = 0
    for r in root.iter(m("r")):
        rpr = _get_or_create_a_rpr(r)
        if rpr.get("lang") is None:
            rpr.set("lang", "en-US")
        if font_size_pt is not None and rpr.get("sz") is None:
            rpr.set("sz", str(int(round(font_size_pt * 100))))
        n += 1
    return n


def apply_format_pptx(root: Element, *, size_pt: Optional[float] = None,
                      color: Optional[str] = None, font: Optional[str] = None,
                      bold: Optional[bool] = None, italic: Optional[bool] = None) -> int:
    """Apply font size/colour/font to math runs in a PowerPoint slide.

    PresentationML math runs carry DrawingML ``a:rPr`` (size in hundredths of
    a point), never WordprocessingML ``w:rPr``.  Returns the number of runs
    touched.
    """
    n = 0
    for r in root.iter(m("r")):
        rpr = _get_or_create_a_rpr(r)
        _set_a_rpr_props(rpr, size_pt=size_pt, color=color, font=font,
                         bold=None, italic=None)
        if bold is not None or italic is not None:
            _set_math_style(r, bold=bold, italic=italic)
        n += 1
    for cp in root.iter(m("ctrlPr")):
        rpr = _get_or_create_a_rpr(cp)
        _set_a_rpr_props(rpr, size_pt=size_pt, color=color, font=font,
                         bold=bold, italic=italic)
    for para in root.iter(m("oMathParaPr")):
        cp = para.find(m("ctrlPr"))
        if cp is None:
            cp = etree.SubElement(para, m("ctrlPr"))
        rpr = _get_or_create_a_rpr(cp)
        _set_a_rpr_props(rpr, size_pt=size_pt, color=color, font=font)
    return n


# ---------------------------------------------------------------------------
# Canonicalisation & hashing
# ---------------------------------------------------------------------------

_RSID = "rsid"


def _strip_rsid_attrs(el: Element) -> None:
    for node in el.iter():
        if not isinstance(node.tag, str):
            continue
        for k in list(node.attrib):
            if k.startswith("{" + W + "}") and _RSID in localname(k).lower():
                del node.attrib[k]
            elif k.startswith("{" + M + "}") and _RSID in localname(k).lower():
                del node.attrib[k]


def _canon_node(el: Element, *, semantic: bool) -> tuple:
    attrs = []
    for k, v in sorted(el.attrib.items()):
        if k.startswith("{" + W + "}") and _RSID in localname(k).lower():
            continue
        attrs.append((k, v))
    children = []
    for c in el:
        if not isinstance(c.tag, str):
            continue
        if c.tag == m("ctrlPr"):
            if semantic:
                continue
            # empty ctrlPr is noise added by Word
            if len(c) == 0 and not (c.text and c.text.strip()):
                continue
        if semantic and el.tag == m("r") and c.tag in (w("rPr"), a("rPr")):
            continue
        children.append(_canon_node(c, semantic=semantic))
    text = el.text if el.tag in (m("t"),) and el.text is not None else ""
    return (el.tag, tuple(attrs), text, tuple(children))


def canonical_tuple(root: Element, *, semantic: bool = True) -> tuple:
    """Prefix- and attribute-order-independent canonical form.

    semantic=True  -> ignore formatting (w:rPr on m:r, all m:ctrlPr, rsids)
                      and merge adjacent identical m:r runs.
    semantic=False -> keep formatting, still ignore rsids and empty ctrlPr.
    """
    tup = _canon_node(root, semantic=semantic)
    if semantic:
        tup = _merge_adjacent_runs(tup)
    return tup


def _merge_adjacent_runs(node: tuple) -> tuple:
    tag, attrs, text, children = node
    merged: List[tuple] = []
    for ch in children:
        ch = _merge_adjacent_runs(ch)
        if (merged and ch[0] == m("r") and merged[-1][0] == m("r")
                and ch[1] == merged[-1][1] and ch[2] == "" and merged[-1][2] == ""):
            prev = merged[-1]
            # children = ((m:t, attrs, text, ()),) for a simple run
            try:
                p_t = prev[3][0]
                c_t = ch[3][0]
                if p_t[0] == m("t") and c_t[0] == m("t"):
                    new_t = (p_t[0], p_t[1], p_t[2] + c_t[2], p_t[3])
                    merged[-1] = (m("r"), prev[1], "", (new_t,))
                    continue
            except (IndexError, TypeError):
                pass
        merged.append(ch)
    return (tag, attrs, text, tuple(merged))


def semantic_hash(root: Element) -> str:
    import hashlib
    import json
    payload = json.dumps(canonical_tuple(root, semantic=True), ensure_ascii=False,
                         separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def format_hash(root: Element) -> str:
    import hashlib
    import json
    payload = json.dumps(canonical_tuple(root, semantic=False), ensure_ascii=False,
                         separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Text / LaTeX linearisation (useful for search, alt text, tests)
# ---------------------------------------------------------------------------

_CHAR_LATEX = {
    "α": r"\alpha", "β": r"\beta", "γ": r"\gamma", "δ": r"\delta",
    "ε": r"\epsilon", "ζ": r"\zeta", "η": r"\eta", "θ": r"\theta",
    "ι": r"\iota", "κ": r"\kappa", "λ": r"\lambda", "μ": r"\mu",
    "ν": r"\nu", "ξ": r"\xi", "π": r"\pi", "ρ": r"\rho", "σ": r"\sigma",
    "τ": r"\tau", "υ": r"\upsilon", "φ": r"\phi", "χ": r"\chi",
    "ψ": r"\psi", "ω": r"\omega", "Γ": r"\Gamma", "Δ": r"\Delta",
    "Θ": r"\Theta", "Λ": r"\Lambda", "Ξ": r"\Xi", "Π": r"\Pi",
    "Σ": r"\Sigma", "Φ": r"\Phi", "Ψ": r"\Psi", "Ω": r"\Omega",
    "±": r"\pm", "∓": r"\mp", "×": r"\times", "÷": r"\div", "·": r"\cdot",
    "≤": r"\le", "≥": r"\ge", "≠": r"\ne", "≈": r"\approx", "≡": r"\equiv",
    "∼": r"\sim", "∈": r"\in", "∉": r"\notin", "⊂": r"\subset",
    "⊆": r"\subseteq", "⊃": r"\supset", "⊇": r"\supseteq", "∪": r"\cup",
    "∩": r"\cap", "∅": r"\emptyset", "∞": r"\infty", "∂": r"\partial",
    "∇": r"\nabla", "→": r"\to", "←": r"\leftarrow", "↔": r"\leftrightarrow",
    "⇒": r"\Rightarrow", "⇔": r"\Leftrightarrow", "…": r"\ldots",
    "⋯": r"\cdots", "°": r"^{\circ}", "′": "'", "″": "''", "√": r"\surd",
    "∑": r"\sum", "∏": r"\prod", "∫": r"\int", "∮": r"\oint",
    "ℏ": r"\hbar", "ℝ": r"\mathbb{R}", "ℂ": r"\mathbb{C}",
    "ℤ": r"\mathbb{Z}", "ℕ": r"\mathbb{N}", "ℚ": r"\mathbb{Q}",
    "−": "-", "∗": "*", "⊗": r"\otimes", "⊕": r"\oplus",
    "{": r"\{", "}": r"\}",
}

_NARY_LATEX = {v: k for k, v in {
    "sum": r"\sum", "prod": r"\prod", "int": r"\int", "oint": r"\oint",
    "bigcup": r"\bigcup", "bigcap": r"\bigcap",
}.items()}
_ACC_LATEX = {
    "\u0302": r"\hat", "\u0303": r"\tilde", "\u0305": r"\bar",
    "\u20d7": r"\vec", "\u0307": r"\dot", "\u0308": r"\ddot",
    "\u20db": r"\dddot", "\u030c": r"\check", "\u0306": r"\breve",
    "\u0301": r"\acute", "\u0300": r"\grave", "\u030a": r"\mathring",
}


def _run_text(r: Element) -> str:
    t = r.find(m("t"))
    return t.text or "" if t is not None else ""


def _esc_latex_text(s: str) -> str:
    return s.replace("\\", r"\textbackslash{}").replace("{", r"\{").replace("}", r"\}")


def _emit_chars(s: str) -> str:
    return "".join(_CHAR_LATEX.get(ch, ch) for ch in s)


def _children_latex(el: Optional[Element]) -> str:
    if el is None:
        return ""
    return "".join(_node_latex(c) for c in el if isinstance(c.tag, str))


def _slot_latex(el: Element, tag: str) -> str:
    s = el.find(m(tag))
    return _children_latex(s)


def _node_latex(el: Element) -> str:
    tag = localname(el.tag)
    if tag in ("e", "num", "den", "sub", "sup", "lim", "deg", "fName", "oMath"):
        return _children_latex(el)
    if tag == "oMathPara":
        return r" \\ ".join(_node_latex(c) for c in el if c.tag == m("oMath"))
    if tag == "r":
        txt = _run_text(el)
        rpr = el.find(m("rPr"))
        if rpr is not None:
            if rpr.find(m("nor")) is not None:
                return r"\text{" + _esc_latex_text(txt) + "}"
            scr = rpr.find(m("scr"))
            sty = rpr.find(m("sty"))
            if scr is not None and scr.get(m("val")) in ("double-struck", "fraktur", "script"):
                cmd = {"double-struck": "mathbb", "fraktur": "mathfrak", "script": "mathcal"}[scr.get(m("val"))]
                if len(txt) == 1:
                    return "\\" + cmd + "{" + txt + "}"
            if sty is not None and sty.get(m("val")) == "p" and txt.isalpha() and len(txt) > 1:
                return r"\mathrm{" + _emit_chars(txt) + "}"
        if len(txt) > 1 and txt.isalpha():
            return _emit_chars(txt)
        if len(txt) > 1 and not txt.isalpha():
            return _emit_chars(txt)
        return _emit_chars(txt)
    if tag == "f":
        num = _slot_latex(el, "num")
        den = _slot_latex(el, "den")
        typ = None
        pr = el.find(m("fPr"))
        if pr is not None:
            t = pr.find(m("type"))
            if t is not None:
                typ = t.get(m("val"))
        if typ == "lin":
            return "{" + num + "}/{" + den + "}"
        if typ == "noBar":
            return r"\genfrac{}{}{0pt}{}{" + num + "}{" + den + "}"
        if typ == "skw":
            return "{}^{" + num + r"}\!/\!_{" + den + "}"
        return r"\frac{" + num + "}{" + den + "}"
    if tag == "rad":
        e = _slot_latex(el, "e")
        deg_el = el.find(m("deg"))
        deg = _children_latex(deg_el)
        pr = el.find(m("radPr"))
        hidden = False
        if pr is not None:
            dh = pr.find(m("degHide"))
            hidden = dh is not None and dh.get(m("val")) in ("1", "on", "true")
        if deg.strip() and not hidden:
            return r"\sqrt[" + deg + "]{" + e + "}"
        return r"\sqrt{" + e + "}"
    if tag == "sSup":
        return "{" + _slot_latex(el, "e") + "}^{" + _slot_latex(el, "sup") + "}"
    if tag == "sSub":
        return "{" + _slot_latex(el, "e") + "}_{" + _slot_latex(el, "sub") + "}"
    if tag == "sSubSup":
        return ("{" + _slot_latex(el, "e") + "}_{" + _slot_latex(el, "sub")
                + "}^{" + _slot_latex(el, "sup") + "}")
    if tag == "sPre":
        return ("{}_{" + _slot_latex(el, "sub") + "}^{" + _slot_latex(el, "sup")
                + "}{" + _slot_latex(el, "e") + "}")
    if tag == "nary":
        pr = el.find(m("naryPr"))
        chr_ = "∫"
        if pr is not None:
            c = pr.find(m("chr"))
            if c is not None:
                chr_ = c.get(m("val"))
        cmd = _NARY_LATEX.get(chr_, _CHAR_LATEX.get(chr_, chr_))
        bits = [cmd]
        sub = _slot_latex(el, "sub")
        sup = _slot_latex(el, "sup")
        if sub.strip():
            bits.append("_{" + sub + "}")
        if sup.strip():
            bits.append("^{" + sup + "}")
        body = _slot_latex(el, "e")
        return "".join(bits) + "{" + body + "}"
    if tag == "d":
        pr = el.find(m("dPr"))
        beg, end, sep = "(", ")", "|"
        if pr is not None:
            b = pr.find(m("begChr")); e = pr.find(m("endChr")); s = pr.find(m("sepChr"))
            if b is not None: beg = b.get(m("val"), "(")
            if e is not None: end = e.get(m("val"), ")")
            if s is not None: sep = s.get(m("val"), "|")
        beg_l = "" if beg == "" else _CHAR_LATEX.get(beg, beg)
        end_l = "" if end == "" else _CHAR_LATEX.get(end, end)
        parts = [_children_latex(ch) for ch in el.findall(m("e"))]
        body = (" " + _CHAR_LATEX.get(sep, sep) + " ").join(parts)
        return r"\left" + (beg_l if beg_l else ".") + " " + body + r" \right" + (end_l if end_l else ".")
    if tag == "m":
        rows = []
        for mr_el in el.findall(m("mr")):
            cells = [_children_latex(c) for c in mr_el.findall(m("e"))]
            rows.append(" & ".join(cells))
        return r"\begin{matrix} " + r" \\ ".join(rows) + r" \end{matrix}"
    if tag == "eqArr":
        lines = [_children_latex(c) for c in el.findall(m("e"))]
        return r"\begin{aligned} " + r" \\ ".join(lines) + r" \end{aligned}"
    if tag == "acc":
        pr = el.find(m("accPr"))
        c = "\u0302"
        if pr is not None:
            ch = pr.find(m("chr"))
            if ch is not None:
                c = ch.get(m("val"), c)
        cmd = _ACC_LATEX.get(c, r"\hat")
        return cmd + "{" + _slot_latex(el, "e") + "}"
    if tag == "bar":
        pr = el.find(m("barPr"))
        pos = "top"
        if pr is not None:
            p = pr.find(m("pos"))
            if p is not None:
                pos = p.get(m("val"), "top")
        cmd = r"\overline" if pos == "top" else r"\underline"
        return cmd + "{" + _slot_latex(el, "e") + "}"
    if tag == "func":
        return _slot_latex(el, "fName") + "{" + _slot_latex(el, "e") + "}"
    if tag == "limLow":
        return r"\underset{" + _slot_latex(el, "lim") + "}{" + _slot_latex(el, "e") + "}"
    if tag == "limUpp":
        return r"\overset{" + _slot_latex(el, "lim") + "}{" + _slot_latex(el, "e") + "}"
    if tag == "box":
        return r"\boxed{" + _slot_latex(el, "e") + "}"
    if tag == "borderBox":
        return r"\boxed{" + _slot_latex(el, "e") + "}"
    # generic fallback: serialise children
    return _children_latex(el)


def omml_to_latex(el: Element) -> str:
    s = _node_latex(el)
    # tidy: outer braces around simple atoms are harmless but noisy
    return s.strip()


def extract_text(el: Element) -> str:
    """Plain text of all m:t runs (document order)."""
    return "".join(t.text or "" for t in el.iter(m("t")))


def linear_text(el: Element) -> str:
    """Unicode-ish linear form: useful for alt text and search indexes."""
    tag = localname(el.tag)
    if tag in ("e", "num", "den", "sub", "sup", "lim", "deg", "fName", "oMath"):
        return "".join(linear_text(c) for c in el if isinstance(c.tag, str))
    if tag == "oMathPara":
        return " ; ".join(linear_text(c) for c in el if c.tag == m("oMath"))
    if tag == "r":
        return _run_text(el)
    if tag == "f":
        num = _slot_linear(el, "num"); den = _slot_linear(el, "den")
        return f"({num})/({den})"
    if tag == "rad":
        deg_el = el.find(m("deg"))
        deg = _children_linear(deg_el)
        e = _slot_linear(el, "e")
        return (f"√[{deg}]({e})" if deg.strip() else f"√({e})")
    if tag == "sSup":
        return f"{_slot_linear(el, 'e')}^{_slot_linear(el, 'sup')}"
    if tag == "sSub":
        return f"{_slot_linear(el, 'e')}_{_slot_linear(el, 'sub')}"
    if tag == "sSubSup":
        return f"{_slot_linear(el, 'e')}_{_slot_linear(el, 'sub')}^{_slot_linear(el, 'sup')}"
    if tag == "sPre":
        return f"_{_slot_linear(el, 'sub')}^{_slot_linear(el, 'sup')}{_slot_linear(el, 'e')}"
    if tag == "limUpp" or tag == "limLow":
        base_el = el.find(m("e"))
        nested = base_el.find(m("limLow")) if (tag == "limUpp" and base_el is not None) else None
        if nested is not None:
            return (f"{_slot_linear(nested, 'e')}[{_slot_linear(el, 'lim')}]"
                    f"[{_slot_linear(nested, 'lim')}]")
        return f"{_slot_linear(el, 'e')}[{_slot_linear(el, 'lim')}]"
    if tag == "nary":
        pr = el.find(m("naryPr")); chr_ = "∫"
        if pr is not None:
            c = pr.find(m("chr"))
            if c is not None: chr_ = c.get(m("val"))
        return f"{chr_}_{_slot_linear(el, 'sub')}^{_slot_linear(el, 'sup')} {_slot_linear(el, 'e')}"
    if tag == "d":
        pr = el.find(m("dPr")); beg, end, sep = "(", ")", "|"
        if pr is not None:
            b = pr.find(m("begChr")); e = pr.find(m("endChr")); s = pr.find(m("sepChr"))
            if b is not None: beg = b.get(m("val"), "(")
            if e is not None: end = e.get(m("val"), ")")
            if s is not None: sep = s.get(m("val"), "|")
        return beg + (" " + sep + " ").join(_children_linear(c) for c in el.findall(m("e"))) + end
    if tag == "m":
        return "[ " + " ; ".join(" , ".join(_children_linear(c) for c in row.findall(m("e")))
                                  for row in el.findall(m("mr"))) + " ]"
    if tag == "acc":
        return _slot_linear(el, "e") + "\u0302"
    if tag == "bar":
        return _slot_linear(el, "e") + "\u0305"
    if tag == "func":
        return _slot_linear(el, "fName") + _slot_linear(el, "e")
    return _children_linear(el)


def _children_linear(el: Optional[Element]) -> str:
    if el is None:
        return ""
    return "".join(linear_text(c) for c in el if isinstance(c.tag, str))


def _slot_linear(el: Element, tag: str) -> str:
    return _children_linear(el.find(m(tag)))
