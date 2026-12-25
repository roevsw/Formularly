"""Word field helpers: SEQ numbering, REF cross-references, bookmarks.

Handles both complex fields (``w:fldChar`` begin / ``w:instrText`` /
separate / result / end) and ``w:fldSimple``.  Cached results are kept in
sync so viewers that do not recalculate fields (Google Docs, LibreOffice,
pandoc, previews) still show the right number.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

from lxml import etree

from .namespaces import W, XML
from .xmlutil import clark, localname

W_NS = W


def w(name: str) -> str:
    return clark(W, name)


@dataclass
class NumberingConfig:
    seq_name: str = "Equation"
    template: str = "({n})"          # {n} full number, {counter} raw counter,
                                     # {chapter} current chapter (if any)
    chapter_style: Optional[str] = None   # e.g. "Heading1"; enables chapter numbers
    chapter_sep: str = "-"
    restart_per_chapter: bool = True
    bookmark_prefix: str = "meqnum_"
    tab_positions: Optional[Tuple[int, int]] = None  # (center, right) twips


@dataclass
class FieldSpan:
    kind: str                 # "complex" | "simple"
    element: etree._Element   # end-run's parent context / fldSimple element
    instr: str
    begin: Optional[etree._Element] = None
    separate: Optional[etree._Element] = None
    end: Optional[etree._Element] = None
    runs: List[etree._Element] = field(default_factory=list)


_RUN_TAGS = {w("r")}


def _direct_run_children(p: etree._Element) -> List[etree._Element]:
    """Children of a paragraph that are runs (also through inline sdt/hyperlink?)."""
    out = []
    for ch in p:
        if not isinstance(ch.tag, str):
            continue
        if ch.tag == w("r"):
            out.append(ch)
    return out


def iter_fields(paragraph: etree._Element) -> List[FieldSpan]:
    """Parse complex and simple fields inside a paragraph (direct children)."""
    spans: List[FieldSpan] = []
    stack: List[FieldSpan] = []
    for ch in paragraph:
        if not isinstance(ch.tag, str):
            continue
        if ch.tag == w("fldSimple"):
            instr = ch.get(w("instr"), "")
            spans.append(FieldSpan(kind="simple", element=ch, instr=instr))
            continue
        if ch.tag != w("r"):
            continue
        fld = ch.find(w("fldChar"))
        if fld is not None:
            typ = fld.get(w("fldCharType"))
            if typ == "begin":
                sp = FieldSpan(kind="complex", element=ch, instr="", begin=ch)
                stack.append(sp)
                spans.append(sp)
            elif typ == "separate" and stack:
                stack[-1].separate = ch
            elif typ == "end" and stack:
                sp = stack.pop()
                sp.end = ch
            continue
        if stack:
            instr_text = "".join(t.text or "" for t in ch.findall(w("instrText")))
            if instr_text:
                stack[-1].instr += instr_text
            else:
                # result run (between separate and end, or before separate)
                if stack[-1].separate is not None:
                    stack[-1].runs.append(ch)
    return spans


def _run(text: str) -> etree._Element:
    r = etree.Element(w("r"))
    t = etree.SubElement(r, w("t"))
    t.text = text
    if text[:1].isspace() or text[-1:].isspace():
        t.set(clark(XML, "space"), "preserve")
    return r


def _fld_char(typ: str) -> etree._Element:
    r = etree.Element(w("r"))
    fc = etree.SubElement(r, w("fldChar"))
    fc.set(w("fldCharType"), typ)
    return r


def _instr(text: str) -> etree._Element:
    r = etree.Element(w("r"))
    it = etree.SubElement(r, w("instrText"))
    it.set(clark(XML, "space"), "preserve")
    it.text = text
    return r


def build_complex_field(instr: str, cached: str) -> List[etree._Element]:
    """begin / instrText / separate / result / end as separate w:r elements."""
    return [_fld_char("begin"), _instr(instr), _fld_char("separate"),
            _run(cached), _fld_char("end")]


def build_seq_field(seq_name: str, cached: str, switches: str = "\\* ARABIC") -> List[etree._Element]:
    return build_complex_field(f" SEQ {seq_name} {switches} ", cached)


def build_styleref_field(style_name: str, cached: str) -> List[etree._Element]:
    return build_complex_field(f" STYLEREF {style_name} \\s ", cached)


def build_ref_field(bookmark: str, cached: str, hyperlink: bool = True) -> List[etree._Element]:
    sw = "\\h " if hyperlink else ""
    return build_complex_field(f" REF {bookmark} {sw}", cached)


def set_field_result(paragraph: etree._Element, span: FieldSpan, value: str) -> None:
    """Replace the cached result of ``span`` with ``value``."""
    if span.kind == "simple":
        el = span.element
        for r in list(el.findall(w("r"))):
            el.remove(r)
        el.append(_run(value))
        return
    if span.end is None:
        return
    sep = span.separate
    end = span.end
    parent = end.getparent()
    if parent is None:
        return
    children = list(parent)
    try:
        i_sep = children.index(sep if sep is not None else end)
        i_end = children.index(end)
    except ValueError:
        return
    if sep is None:
        # insert separate + result before end
        idx = i_end
        sep_el = _fld_char("separate")
        res_el = _run(value)
        parent.insert(idx, res_el)
        parent.insert(idx, sep_el)
        span.separate = sep_el
        span.runs = [res_el]
        return
    # remove old result runs strictly between sep and end
    for el in children[i_sep + 1:i_end]:
        if el.tag == w("r"):
            fld = el.find(w("fldChar"))
            if fld is None and el.find(w("instrText")) is None:
                parent.remove(el)
    new_run = _run(value)
    parent.insert(list(parent).index(end), new_run)
    span.runs = [new_run]


def field_result_text(span: FieldSpan) -> str:
    if span.kind == "simple":
        return "".join(t.text or "" for t in span.element.iter(w("t")))
    return "".join("".join(t.text or "" for t in r.findall(w("t"))) for r in span.runs)


def paragraph_text(p: etree._Element) -> str:
    return "".join(t.text or "" for t in p.iter(w("t")))


def has_seq(paragraph: etree._Element, seq_name: str) -> bool:
    pat = re.compile(r"\bSEQ\s+" + re.escape(seq_name) + r"\b", re.IGNORECASE)
    for sp in iter_fields(paragraph):
        if pat.search(sp.instr or ""):
            return True
    return False


def find_fields(paragraph: etree._Element, pattern: str) -> List[FieldSpan]:
    rx = re.compile(pattern, re.IGNORECASE)
    return [sp for sp in iter_fields(paragraph) if rx.search(sp.instr or "")]


def ref_targets(paragraph: etree._Element) -> List[Tuple[FieldSpan, str]]:
    """Return (span, bookmark) for every REF field in a paragraph."""
    out = []
    rx = re.compile(r"\bREF\s+([A-Za-z_][A-Za-z0-9_]*)", re.IGNORECASE)
    for sp in iter_fields(paragraph):
        m = rx.search(sp.instr or "")
        if m:
            out.append((sp, m.group(1)))
    return out
