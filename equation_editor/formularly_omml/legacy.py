"""Scan Word/PowerPoint packages for legacy OMML equations.

A legacy equation is any ``m:oMathPara`` (display) or ``m:oMath`` (inline)
in a document story: main body, headers, footers, footnotes, endnotes,
comments, glossary, slides, notes and slide layouts/masters, including
equations inside tables, text boxes, content controls and tracked-change
insertions.  The scanner records how the equation is anchored (content
control tag, bookmark, PowerPoint shape/tag) so conversion can keep its
identity and numbering.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional, Tuple
import xml.etree.ElementTree as ET

from .astmodel import to_plain_text
from .latex import ast_to_latex
from .omml_parse import (
    A14, M, M_STRICT, MC, P, W, W_URIS, local_name, ns_uri,
    omml_element_to_ast, _effective_children,
)
from .opc import Package
from .store import parse_store

EQ_ID_RE = re.compile(r"eq_[0-9A-Za-z]{6,32}")
LEGACY_TAG_PREFIXES = ("meq:", "eqe:v1:", "eqe:v2:", "formularly:", "formularly-eq:")

WORD_PART_RE = re.compile(
    r"^word/(?:document|header\d*|footer\d*|footnotes|endnotes|comments|"
    r"glossary/document|glossary/header\d*|glossary/footer\d*)\.xml$")
PPT_PART_RE = re.compile(
    r"^ppt/(?:slides/slide\d+|notesSlides/notesSlide\d+|slideLayouts/slideLayout\d+|"
    r"slideMasters/slideMaster\d+|notesMasters/notesMaster\d+|"
    r"handoutMasters/handoutMaster\d+)\.xml$")


def _is_math_el(el: Any, name: Optional[str] = None) -> bool:
    tag = getattr(el, "tag", None)
    if not isinstance(tag, str):
        return False
    if ns_uri(tag) not in (M, M_STRICT):
        return False
    return name is None or local_name(tag) == name


def _is_w_el(el: Any, name: str) -> bool:
    tag = getattr(el, "tag", None)
    if not isinstance(tag, str) or ns_uri(tag) not in W_URIS:
        return False
    return local_name(tag) == name


def _is_p_el(el: Any, name: str) -> bool:
    return getattr(el, "tag", None) == f"{{{P}}}{name}"


def _child(el: Any, name: str) -> Any:
    for c in _effective_children(el):
        if local_name(getattr(c, "tag", "")) == name:
            return c
    return None


def _attr(el: Any, name: str, default: Optional[str] = None) -> Optional[str]:
    if el is None:
        return default
    for k, v in getattr(el, "attrib", {}).items():
        if local_name(k) == name:
            return v
    return default


def _id_from_tag(tag: Optional[str]) -> Optional[str]:
    if not tag:
        return None
    value = tag.strip()
    for prefix in LEGACY_TAG_PREFIXES:
        if value.startswith(prefix):
            value = value[len(prefix):]
            break
    m = EQ_ID_RE.search(value)
    if m:
        return m.group(0)
    if _id_like(value):
        return "eq_" + value
    return None


def _id_like(value: str) -> bool:
    return bool(re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{12}", value))


def _find_id_in_text(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    m = EQ_ID_RE.search(text)
    if m:
        return m.group(0)
    m = re.search(r"\b([0-9A-HJKMNP-TV-Z]{12})\b", text)
    if m and "eq" in text.lower():
        return "eq_" + m.group(1)
    return None


def document_parts(pkg: Package) -> List[str]:
    out: List[str] = []
    for name in pkg.names():
        if WORD_PART_RE.match(name) or PPT_PART_RE.match(name):
            out.append(name)
    return out


def _iter_effective(root: Any) -> Iterator[Any]:
    yield root
    for child in _effective_children(root):
        tag = getattr(child, "tag", None)
        if not isinstance(tag, str):
            continue
        yield from _iter_effective(child)


def _bookmark_spans(order: List[Any]) -> List[Tuple[str, int, int]]:
    open_by_id: Dict[str, Tuple[str, int]] = {}
    spans: List[Tuple[str, int, int]] = []
    for i, el in enumerate(order):
        if _is_w_el(el, "bookmarkStart"):
            name = _attr(el, "name") or ""
            if name:
                open_by_id[_attr(el, "id") or str(i)] = (name, i)
        elif _is_w_el(el, "bookmarkEnd"):
            key = _attr(el, "id") or ""
            if key in open_by_id:
                name, start = open_by_id.pop(key)
                spans.append((name, start, i))
    return spans


def _field_result_spans(order: List[Any]) -> List[Tuple[int, int]]:
    """Ranges (separate_index, end_index) of complex field results."""
    stack: List[int] = []
    spans: List[Tuple[int, int]] = []
    for i, el in enumerate(order):
        if not _is_w_el(el, "r"):
            continue
        for c in _effective_children(el):
            if _is_w_el(c, "fldChar"):
                typ = _attr(c, "fldCharType")
                if typ == "begin":
                    stack.append(-1)
                elif typ == "separate" and stack:
                    stack[-1] = i
                elif typ == "end" and stack:
                    start = stack.pop()
                    if start >= 0:
                        spans.append((start, i))
    return spans


def _sdt_anchor(sdt: Any) -> Optional[Dict[str, Any]]:
    pr = _child(sdt, "sdtPr")
    if pr is None:
        return None
    tag_el = _child(pr, "tag")
    alias_el = _child(pr, "alias")
    lock_el = _child(pr, "lock")
    id_el = _child(pr, "id")
    tag = _attr(tag_el, "val") if tag_el is not None else None
    alias = _attr(alias_el, "val") if alias_el is not None else None
    lock = _attr(lock_el, "val") if lock_el is not None else None
    sdt_id = _attr(id_el, "val") if id_el is not None else None
    eq_id = _id_from_tag(tag)
    if eq_id is None and alias and "equation" in alias.lower() and tag:
        eq_id = _id_from_tag(tag)
    if eq_id is None:
        return None
    return {"type": "sdt", "tag": tag, "alias": alias, "sdt_id": sdt_id,
            "lock": lock, "id": eq_id}


def _shape_anchor(pkg: Package, part: str, shape_el: Any) -> Optional[Dict[str, Any]]:
    cnv = None
    nv_container = None
    for child in _effective_children(shape_el):
        lname = local_name(getattr(child, "tag", ""))
        if lname in ("nvSpPr", "nvPicPr", "nvGraphicFramePr", "nvGrpSpPr", "nvCxnSpPr"):
            nv_container = child
            cnv = _child(child, "cNvPr")
            break
    name = _attr(cnv, "name") if cnv is not None else None
    descr = _attr(cnv, "descr") if cnv is not None else None
    shape_id = _attr(cnv, "id") if cnv is not None else None
    tags: Dict[str, str] = {}
    nvpr = None
    if nv_container is not None:
        nvpr = _child(nv_container, "nvPr")
    if nvpr is None:
        for child in _effective_children(shape_el):
            if local_name(getattr(child, "tag", "")) == "nvPr":
                nvpr = child
                break
    if nvpr is not None:
        cust = _child(nvpr, "custDataLst")
        if cust is not None:
            rels = pkg.part_rels(part)
            for tags_el in _effective_children(cust):
                if local_name(getattr(tags_el, "tag", "")) != "tags":
                    continue
                rid = None
                for k, v in tags_el.attrib.items():
                    if local_name(k) == "id":
                        rid = v
                if rid and rels is not None:
                    for item in rels.items():
                        if item["id"] == rid and pkg.has(item["part"]):
                            try:
                                tr = pkg.xml(item["part"])
                            except Exception:
                                continue
                            for tg in tr.iter():
                                if local_name(getattr(tg, "tag", "")) == "tag":
                                    tname = _attr(tg, "name") or ""
                                    tval = _attr(tg, "val") or ""
                                    tags[tname] = tval
    eq_id = _id_from_tag(tags.get("MEQ_EQUATION")) or _id_from_tag(tags.get("eqe.id"))
    if eq_id is None:
        for k, v in tags.items():
            if "equation" in k.lower() or "eqe" in k.lower() or "meq" in k.lower():
                eq_id = _id_from_tag(v) or _find_id_in_text(v)
                if eq_id:
                    break
    if eq_id is None:
        eq_id = _find_id_in_text(name) or _find_id_in_text(descr)
    if eq_id is None and not name and not descr and not tags:
        return None
    return {"type": "shape", "shape_id": shape_id, "shape_name": name,
            "descr": descr, "tags": tags, "id": eq_id}


@dataclass
class LegacyEquation:
    part: str
    index: int
    host: str
    kind: str
    omml_xml: str
    ast: Dict[str, Any]
    latex: str
    linear: str
    eq_id: Optional[str] = None
    anchor: Dict[str, Any] = field(default_factory=dict)
    context: Dict[str, Any] = field(default_factory=dict)
    record: Optional[Dict[str, Any]] = None
    warnings: List[str] = field(default_factory=list)
    unit_el: Any = field(default=None, repr=False, compare=False)
    parent_el: Any = field(default=None, repr=False, compare=False)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "part": self.part, "index": self.index, "host": self.host, "kind": self.kind,
            "eq_id": self.eq_id, "latex": self.latex, "linear": self.linear,
            "anchor": self.anchor, "context": self.context,
            "has_record": self.record is not None,
            "record_ast_empty": bool(self.record is not None and not (self.record.get("ast") or {}).get("children")),
            "omml_bytes": len(self.omml_xml.encode("utf-8")),
            "warnings": list(self.warnings),
        }


def _serialize(el: Any) -> str:
    try:
        return ET.tostring(el, encoding="unicode")
    except Exception:
        return ""


def scan_part(pkg: Package, part: str, store: Dict[str, Dict[str, Any]],
              *, include_deleted: bool = False) -> List[LegacyEquation]:
    root = pkg.xml(part)
    host = "powerpoint" if part.startswith("ppt/") else "word"
    order = list(_iter_effective(root))
    pos = {id(el): i for i, el in enumerate(order)}
    bookmarks = _bookmark_spans(order)
    field_spans = _field_result_spans(order)
    out: List[LegacyEquation] = []
    counter = {"n": 0}

    def in_field(index: int) -> bool:
        return any(a <= index <= b for a, b in field_spans)

    def walk(el: Any, parent: Any, ctx: Dict[str, Any]) -> None:
        tag = getattr(el, "tag", None)
        if not isinstance(tag, str):
            return
        lname = local_name(tag)
        uri = ns_uri(tag)
        # Skip property elements: they never contain equation content.
        if lname.endswith("Pr") and lname not in ("oMathParaPr",):
            return
        if _is_w_el(el, "del") or _is_w_el(el, "moveFrom"):
            if not include_deleted:
                return
            ctx = {**ctx, "in_del": True}
        elif _is_w_el(el, "ins") or _is_w_el(el, "moveTo"):
            ctx = {**ctx, "in_ins": True}
        elif _is_w_el(el, "txbxContent") or (uri in W_URIS and lname == "txbxContent"):
            ctx = {**ctx, "in_txbx": True}
        elif _is_w_el(el, "hyperlink"):
            ctx = {**ctx, "in_hyperlink": True}
        elif uri in W_URIS and lname == "sdt":
            anchor = _sdt_anchor(el)
            if anchor is not None:
                ctx = {**ctx, "sdt": anchor}
        elif uri == P and lname in ("sp", "pic", "graphicFrame", "cxnSp"):
            anchor = _shape_anchor(pkg, part, el)
            if anchor is not None:
                ctx = {**ctx, "shape": anchor}
            ctx = {**ctx, "in_textbox": lname == "sp"}
        # Math units
        if _is_math_el(el, "oMathPara") or _is_math_el(el, "oMath"):
            is_display = _is_math_el(el, "oMathPara")
            index = pos.get(id(el), 0)
            kind = "display" if is_display else "inline"
            rep: Dict[str, Any] = {}
            ast = omml_element_to_ast(el, style=kind, report=rep)
            latex = re.sub(r"\s+", " ", ast_to_latex(ast)).strip()
            linear = to_plain_text(ast)
            anchor: Dict[str, Any] = {"type": "none"}
            eq_id: Optional[str] = None
            sdt = ctx.get("sdt")
            if sdt:
                anchor = {"type": "sdt", "tag": sdt.get("tag"), "alias": sdt.get("alias"),
                          "sdt_id": sdt.get("sdt_id"), "lock": sdt.get("lock")}
                eq_id = sdt.get("id")
            bm_eq = None
            bm_num = None
            for name, start, end in bookmarks:
                if start <= index <= end:
                    if name.startswith("meq_eq_"):
                        bm_eq = name
                    elif name.startswith("meqnum_"):
                        bm_num = name
            if bm_eq:
                anchor["bookmark"] = bm_eq
                if anchor["type"] == "none":
                    anchor["type"] = "bookmark"
                rest = bm_eq[len("meq_eq_"):]
                eq_id = eq_id or (rest if rest.startswith("eq_") else "eq_" + rest)
            if bm_num:
                anchor["numbered_bookmark"] = bm_num
                if anchor["type"] == "none":
                    anchor["type"] = "bookmark"
                rest = bm_num[len("meqnum_"):]
                eq_id = eq_id or (rest if rest.startswith("eq_") else "eq_" + rest)
            shape = ctx.get("shape")
            if shape:
                anchor["shape"] = dict(shape)
                if eq_id is None and shape.get("id"):
                    eq_id = shape["id"]
                    anchor["type"] = "shape"
                elif anchor["type"] == "none":
                    anchor["type"] = "shape"
            if eq_id is None:
                for node in reversed([el] + [p for p in ()]):
                    pass
            context = {
                "in_ins": bool(ctx.get("in_ins")),
                "in_del": bool(ctx.get("in_del")),
                "in_txbx": bool(ctx.get("in_txbx") or ctx.get("in_textbox")),
                "in_hyperlink": bool(ctx.get("in_hyperlink")),
                "in_fld": in_field(index),
                "part_kind": "slide" if host == "powerpoint" else "document",
            }
            rec = store.get(eq_id) if eq_id else None
            eq = LegacyEquation(
                part=part, index=index, host=host, kind=kind,
                omml_xml=_serialize(el), ast=ast, latex=latex, linear=linear,
                eq_id=eq_id, anchor=anchor, context=context, record=rec,
                warnings=list(rep.get("unknown") or []), unit_el=el, parent_el=parent,
            )
            out.append(eq)
            counter["n"] += 1
            return
        for child in _effective_children(el):
            walk(child, el, ctx)

    walk(root, None, {"in_ins": False, "in_del": False, "in_txbx": False,
                      "in_hyperlink": False, "in_fld": False})
    return out


def scan_legacy(source: Any, *, include_deleted: bool = False) -> List[LegacyEquation]:
    """Scan a .docx/.pptx package (path, bytes or :class:`Package`) for OMML."""
    pkg = source if isinstance(source, Package) else Package(source)
    store_info = parse_store(pkg)
    records = store_info["records"]
    found: List[LegacyEquation] = []
    for part in document_parts(pkg):
        found.extend(scan_part(pkg, part, records, include_deleted=include_deleted))
    return found


def scan_report(source: Any, *, include_deleted: bool = False) -> Dict[str, Any]:
    pkg = source if isinstance(source, Package) else Package(source)
    eqs = scan_legacy(pkg, include_deleted=include_deleted)
    store_info = parse_store(pkg)
    return {
        "format": pkg.kind(),
        "store_part": store_info["part"],
        "store_records": len(store_info["records"]),
        "count": len(eqs),
        "display": sum(1 for e in eqs if e.kind == "display"),
        "inline": sum(1 for e in eqs if e.kind == "inline"),
        "equations": [e.to_dict() for e in eqs],
    }


__all__ = ["LegacyEquation", "scan_legacy", "scan_report", "scan_part",
           "document_parts", "EQ_ID_RE"]
