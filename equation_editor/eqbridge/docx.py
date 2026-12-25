"""WordprocessingML (.docx) equation integration.

Public surface (see DESIGN.md for the XML layouts):

* :meth:`DocxEditor.find_equations` / :meth:`DocxEditor.list_equations`
* :meth:`DocxEditor.insert_display_equation` / :meth:`insert_inline_equation`
* :meth:`DocxEditor.replace_equation` / :meth:`delete_equation`
* :meth:`DocxEditor.renumber` / :meth:`add_cross_reference`
* :meth:`DocxEditor.format_all`
* :meth:`DocxEditor.reconcile`  (external-edit detection + anchor repair)
* :meth:`DocxEditor.attach_fallback` / :meth:`wrap_alternate_content`
* :meth:`DocxEditor.save` / :meth:`validate`
"""
from __future__ import annotations

import copy
import datetime as _dt
import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, Iterator, List, Optional, Sequence, Tuple
from urllib.parse import quote

from lxml import etree

from . import namespaces as ns
from . import numbering as num
from . import omml as O
from .customxml import EquationStore
from .latex_simple import latex_to_omml
from .model import EquationRecord, jdumps, new_bookmark_name, new_equation_id
from .opc import Package, source_from_rels
from .render import render_png, render_svg
from .xmlutil import (W_PPR_ORDER, W_RPR_ORDER, W_SDTPr_ORDER, add_ignorable,
                      canonical_hash, clark, ensure_child_in_order, ensure_ns,
                      iter_mce_children, iter_mce_descendants, localname,
                      remove_children, xml_space_preserve)

W = ns.W
M = ns.M
WP = ns.WP
A = ns.A
PIC = ns.PIC
MC = ns.MC
R = ns.R
MEQ = ns.MEQ


def w(name: str) -> str:
    return clark(W, name)


def m(name: str) -> str:
    return clark(M, name)


def wp(name: str) -> str:
    return clark(WP, name)


def a(name: str) -> str:
    return clark(A, name)


def pic(name: str) -> str:
    return clark(PIC, name)


def rq(name: str) -> str:
    return clark(R, name)


def mc(name: str) -> str:
    return clark(MC, name)


TAG_PREFIX = "meq:"
BOOKMARK_PREFIX = "meq_eq_"


def tag_for(eq_id: str) -> str:
    return TAG_PREFIX + eq_id


def eq_id_from_tag(tag: Optional[str]) -> Optional[str]:
    if tag and tag.startswith(TAG_PREFIX):
        rest = tag[len(TAG_PREFIX):]
        if rest.startswith("eq_"):
            return rest
    return None


def eq_id_from_bookmark(name: Optional[str], *, numbered: bool = False) -> Optional[str]:
    if not name:
        return None
    pref = "meqnum_" if numbered else BOOKMARK_PREFIX
    if name.startswith(pref):
        return "eq_" + name[len(pref):]
    return None


def xpath_of(el: etree._Element) -> str:
    """Readable structural XPath, e.g. /w:document/w:body/w:sdt[2]/..."""
    from .namespaces import PREFIX
    parts: List[str] = []
    cur: Optional[etree._Element] = el
    while cur is not None and isinstance(cur.tag, str):
        uri = cur.tag[1:].split("}", 1)[0] if cur.tag.startswith("{") else ""
        local = localname(cur.tag)
        pref = PREFIX.get(uri, "ns")
        parent = cur.getparent()
        idx = 1
        if parent is not None:
            same = [c for c in parent if isinstance(c.tag, str) and c.tag == cur.tag]
            if len(same) > 1:
                idx = same.index(cur) + 1
                parts.append(f"{pref}:{local}[{idx}]")
            else:
                parts.append(f"{pref}:{local}")
        else:
            parts.append(f"{pref}:{local}")
        cur = parent
    return "/" + "/".join(reversed(parts))


WORD_PART_ROOTS = {"document", "hdr", "ftr", "footnotes", "endnotes", "comments",
                   "glossaryDocument"}


@dataclass
class FoundEquation:
    part: str
    unit: etree._Element
    kind: str                      # "display" (m:oMathPara) | "inline" (m:oMath)
    eq_id: Optional[str] = None
    anchor_kind: str = "none"      # "sdt" | "bookmark" | "none"
    anchor_el: Optional[etree._Element] = None
    para: Optional[etree._Element] = None
    xpath: str = ""
    in_ins: bool = False
    in_del: bool = False
    in_txbx: bool = False
    in_hyperlink: bool = False
    in_fld: bool = False
    part_kind: str = "document"
    semantic_hash: str = ""
    format_hash: str = ""
    seq_numbered: bool = False

    @property
    def latex(self) -> str:
        return O.omml_to_latex(self.unit)

    @property
    def linear(self) -> str:
        return O.linear_text(self.unit)


# ---------------------------------------------------------------------------
# Scanning
# ---------------------------------------------------------------------------

def _ancestor_flags(el: etree._Element) -> dict:
    flags = dict(in_ins=False, in_del=False, in_txbx=False,
                 in_hyperlink=False, in_fld=False)
    cur = el.getparent()
    while cur is not None and isinstance(cur.tag, str):
        tag = cur.tag
        if tag == w("ins") or tag == w("moveTo"):
            flags["in_ins"] = True
        elif tag in (w("del"), w("moveFrom")):
            flags["in_del"] = True
        elif tag == w("txbxContent"):
            flags["in_txbx"] = True
        elif tag == w("hyperlink"):
            flags["in_hyperlink"] = True
        elif tag == w("fldSimple"):
            flags["in_fld"] = True
        cur = cur.getparent()
    return flags


def _bookmark_ranges(root: etree._Element) -> List[Tuple[str, int, int]]:
    """(name, start_index, end_index) over MCE-effective document order."""
    order = list(iter_mce_descendants(root))
    index = {el: i for i, el in enumerate(order)}
    open_by_id: Dict[str, Tuple[str, int]] = {}
    out: List[Tuple[str, int, int]] = []
    for el in order:
        if el.tag == w("bookmarkStart"):
            name = el.get(w("name"), "")
            if name.startswith(BOOKMARK_PREFIX) or name.startswith("meqnum_"):
                open_by_id[el.get(w("id"), "")] = (name, index[el])
        elif el.tag == w("bookmarkEnd"):
            key = el.get(w("id"), "")
            if key in open_by_id:
                name, start = open_by_id.pop(key)
                out.append((name, start, index[el]))
    return out


class DocxEditor:
    def __init__(self, source):
        if isinstance(source, Package):
            self.pkg = source
        else:
            self.pkg = Package(source)
        self.store = EquationStore.open(self.pkg, "docx")

    # -- basics ------------------------------------------------------------
    @property
    def document_part(self) -> str:
        return "word/document.xml"

    def body(self) -> etree._Element:
        root = self.pkg.root(self.document_part)
        return root.find(w("body"))

    def word_parts(self) -> List[str]:
        out = []
        for name in self.pkg.names():
            if not name.startswith("word/") or not name.endswith(".xml"):
                continue
            if "/_rels/" in name:
                continue
            try:
                root = self.pkg.root(name)
            except Exception:  # noqa: BLE001
                continue
            if localname(root.tag) in WORD_PART_ROOTS:
                out.append(name)
        # main document first, then headers/footers/etc. in name order
        out.sort(key=lambda n: (n != self.document_part, n))
        return out

    def _part_kind(self, part: str) -> str:
        base = part.rsplit("/", 1)[-1]
        return {
            "document.xml": "document", "footnotes.xml": "footnotes",
            "endnotes.xml": "endnotes", "comments.xml": "comments",
            "glossaryDocument.xml": "glossary",
        }.get(base, "header" if base.startswith("header") else
              "footer" if base.startswith("footer") else "other")

    def _ensure_docx_ns(self, part_name: str, need_pic: bool = False) -> None:
        part = self.pkg.xml(part_name)
        ensure_ns(part, "w", W)
        ensure_ns(part, "m", M)
        ensure_ns(part, "r", R)
        if need_pic:
            ensure_ns(part, "wp", WP)
            ensure_ns(part, "a", A)
            ensure_ns(part, "pic", PIC)
            ensure_ns(part, "asvg", ns.ASVG)
            ensure_ns(part, "mc", MC)

    # -- scanning ----------------------------------------------------------
    def _scan_part(self, part_name: str) -> List[FoundEquation]:
        root = self.pkg.root(part_name)
        units: List[Tuple[etree._Element, str]] = []

        def walk(el: etree._Element) -> None:
            for ch in iter_mce_children(el):
                if ch.tag == m("oMathPara"):
                    units.append((ch, "display"))
                    continue
                if ch.tag == m("oMath"):
                    units.append((ch, "inline"))
                    continue
                walk(ch)

        walk(root)
        if not units:
            return []
        order = list(iter_mce_descendants(root))
        index = {el: i for i, el in enumerate(order)}
        bm = _bookmark_ranges(root)
        out: List[FoundEquation] = []
        kind_hint = self._part_kind(part_name)
        for unit, kind in units:
            flags = _ancestor_flags(unit)
            para = None
            cur = unit.getparent()
            while cur is not None and isinstance(cur.tag, str):
                if cur.tag == w("p"):
                    para = cur
                    break
                cur = cur.getparent()
            anchor_kind, anchor_el, eq_id = "none", None, None
            # 1) content control
            cur = unit.getparent()
            while cur is not None and isinstance(cur.tag, str):
                if cur.tag == w("sdt"):
                    tag_el = cur.find(w("sdtPr") + "/" + w("tag"))
                    cand = eq_id_from_tag(tag_el.get(w("val")) if tag_el is not None else None)
                    if cand:
                        anchor_kind, anchor_el, eq_id = "sdt", cur, cand
                        break
                cur = cur.getparent()
            # 2) bookmark range
            if eq_id is None:
                k = index.get(unit)
                for name, start, end in bm:
                    if k is not None and start <= k <= end:
                        cand = eq_id_from_bookmark(name)
                        if cand:
                            anchor_kind, eq_id = "bookmark", cand
                            break
            seq_numbered = False
            if para is not None:
                seq_numbered = any(re.search(r"\bSEQ\b", sp.instr or "", re.I)
                                   for sp in num.iter_fields(para))
            fe = FoundEquation(
                part=part_name, unit=unit, kind=kind, eq_id=eq_id,
                anchor_kind=anchor_kind, anchor_el=anchor_el, para=para,
                xpath=xpath_of(unit), part_kind=kind_hint,
                semantic_hash=O.semantic_hash(unit), format_hash=O.format_hash(unit),
                seq_numbered=seq_numbered, **flags,
            )
            out.append(fe)
        return out

    def find_equations(self, *, include_deleted: bool = False,
                       include_fallback: bool = False) -> List[FoundEquation]:
        out: List[FoundEquation] = []
        for part in self.word_parts():
            for fe in self._scan_part(part):
                if fe.in_del and not include_deleted:
                    continue
                out.append(fe)
        return out

    def list_equations(self) -> List[FoundEquation]:
        return self.find_equations()

    def get_equation(self, eq_id: str) -> FoundEquation:
        for fe in self.find_equations():
            if fe.eq_id == eq_id:
                return fe
        raise KeyError(f"equation {eq_id!r} not found in package")

    def summary(self) -> List[dict]:
        res = []
        for fe in self.find_equations():
            rec = self.store.get(fe.eq_id) if fe.eq_id else None
            res.append({
                "id": fe.eq_id, "part": fe.part,
                "kind": (rec.kind if rec else fe.kind),
                "anchor": fe.anchor_kind, "xpath": fe.xpath,
                "latex": fe.latex, "linear": fe.linear,
                "in_ins": fe.in_ins, "in_del": fe.in_del, "in_txbx": fe.in_txbx,
                "source": rec.source if rec else None,
                "rev": rec.rev if rec else None,
                "semantic_hash": fe.semantic_hash[:12],
            })
        return res

    # -- id / bookmark allocation -----------------------------------------
    def _max_int_attr(self, root: etree._Element, tag: str, attr: str) -> int:
        best = 0
        for el in root.iter(tag):
            v = el.get(attr)
            if v is not None:
                try:
                    best = max(best, int(v))
                except ValueError:
                    pass
        return best

    def _next_sdt_id(self, part_name: str) -> int:
        root = self.pkg.root(part_name)
        return self._max_int_attr(root, w("id"), w("val")) + 1 or 1

    def _next_bookmark_id(self, part_name: str) -> int:
        root = self.pkg.root(part_name)
        return self._max_int_attr(root, w("bookmarkStart"), w("id")) + 1 or 1

    def _next_docpr_id(self, part_name: str) -> int:
        root = self.pkg.root(part_name)
        return self._max_int_attr(root, wp("docPr"), "id") + 1 or 1

    # -- element builders --------------------------------------------------
    def _build_sdt(self, eq_id: str, content: Sequence[etree._Element],
                   part_name: str, *, block: bool, lock: bool = True,
                   alias: str = "Equation") -> etree._Element:
        sdt = etree.Element(w("sdt"))
        pr = etree.SubElement(sdt, w("sdtPr"))
        a_el = etree.SubElement(pr, w("alias"))
        a_el.set(w("val"), alias)
        t_el = etree.SubElement(pr, w("tag"))
        t_el.set(w("val"), tag_for(eq_id))
        id_el = etree.SubElement(pr, w("id"))
        id_el.set(w("val"), str(self._next_sdt_id(part_name)))
        if lock:
            l_el = etree.SubElement(pr, w("lock"))
            l_el.set(w("val"), "sdtLocked")
        content_el = etree.SubElement(sdt, w("sdtContent"))
        for ch in content:
            content_el.append(ch)
        return sdt

    @staticmethod
    def _new_paragraph() -> etree._Element:
        return etree.Element(w("p"))

    def _make_math_unit(self, *, latex: Optional[str], omml: Optional[etree._Element],
                        display: bool) -> etree._Element:
        if omml is None:
            if latex is None:
                raise ValueError("either latex or omml is required")
            return latex_to_omml(latex, display=display)
        el = copy.deepcopy(omml)
        if display:
            if el.tag == m("oMathPara"):
                return el
            if el.tag == m("oMath"):
                return O.o_math_para(el, jc="center")
            raise ValueError(f"unexpected element {el.tag} for display equation")
        else:
            if el.tag == m("oMathPara"):
                inner = el.find(m("oMath"))
                if inner is None:
                    raise ValueError("empty m:oMathPara")
                return copy.deepcopy(inner)
            if el.tag == m("oMath"):
                return el
            raise ValueError(f"unexpected element {el.tag} for inline equation")

    def _compute_tabs(self) -> Tuple[int, int]:
        """Center and right tab positions (twips) for the last section."""
        root = self.pkg.root(self.document_part)
        pg_sz = root.find(".//" + w("sectPr") + "/" + w("pgSz"))
        pg_mar = root.find(".//" + w("sectPr") + "/" + w("pgMar"))
        width = 12240
        left = right = 1440
        if pg_sz is not None and pg_sz.get(w("w")):
            width = int(pg_sz.get(w("w")))
        if pg_mar is not None:
            if pg_mar.get(w("left")):
                left = int(pg_mar.get(w("left")))
            if pg_mar.get(w("right")):
                right = int(pg_mar.get(w("right")))
        content = max(2000, width - left - right)
        return content // 2, content

    # -- insertion ---------------------------------------------------------
    def insert_display_equation(self, *, latex: Optional[str] = None,
                                omml: Optional[etree._Element] = None,
                                record: Optional[EquationRecord] = None,
                                numbered: bool = False,
                                config: Optional[num.NumberingConfig] = None,
                                anchor: str = "sdt", lock: bool = True,
                                bookmark: bool = False,
                                part: Optional[str] = None,
                                after_paragraph: Optional[etree._Element] = None,
                                after_equation: Optional[str] = None,
                                fallback_png: Optional[bytes] = None,
                                fallback_svg: Optional[bytes] = None,
                                render_fallback: bool = False,
                                fontsize: float = 12.0,
                                color: str = "black") -> EquationRecord:
        part_name = part or self.document_part
        self._ensure_docx_ns(part_name)
        if config is None:
            config = self._load_numbering_config()
        unit = self._make_math_unit(latex=latex, omml=omml, display=True)
        eq_id = record.id if record is not None else new_equation_id()
        rec = record or EquationRecord(id=eq_id, kind="display", latex=latex)
        rec.id = eq_id
        rec.kind = "display"
        rec.latex = latex if latex is not None else O.omml_to_latex(unit)

        p = self._new_paragraph()
        bm_name = new_bookmark_name(eq_id)
        bm_num_name = new_bookmark_name(eq_id, number=True)
        if numbered:
            center, right = (config.tab_positions or self._compute_tabs())
            ppr = etree.SubElement(p, w("pPr"))
            tabs = etree.SubElement(ppr, w("tabs"))
            t1 = etree.SubElement(tabs, w("tab"))
            t1.set(w("val"), "center")
            t1.set(w("pos"), str(center))
            t2 = etree.SubElement(tabs, w("tab"))
            t2.set(w("val"), "right")
            t2.set(w("pos"), str(right))
            # tab + inline math + tab + prefix + bookmark(number) + fields + suffix
            tab_run1 = etree.SubElement(p, w("r"))
            etree.SubElement(tab_run1, w("tab"))
            for om in unit.findall(m("oMath")):
                p.append(om)
            tab_run2 = etree.SubElement(p, w("r"))
            etree.SubElement(tab_run2, w("tab"))
            pre, post = _split_template(config.template)
            if pre:
                p.append(_text_run(pre))
            bm_id_num = str(self._next_bookmark_id(part_name))
            bs = etree.SubElement(p, w("bookmarkStart"))
            bs.set(w("id"), bm_id_num)
            bs.set(w("name"), bm_num_name)
            if config.chapter_style:
                for r in num.build_styleref_field(config.chapter_style, "1"):
                    p.append(r)
                p.append(_text_run(config.chapter_sep))
            for r in num.build_seq_field(config.seq_name, "1"):
                p.append(r)
            be = etree.SubElement(p, w("bookmarkEnd"))
            be.set(w("id"), bm_id_num)
            if post:
                p.append(_text_run(post))
            rec.numbering = {"enabled": True, "seq": config.seq_name, "value": 1,
                             "number": "1", "display": config.template.format(n="1", counter=1, chapter=""),
                             "bookmark": bm_num_name}
        else:
            p.append(unit)

        hash_el = p.find(m("oMath")) if numbered else unit
        rec.semantic_hash = O.semantic_hash(hash_el)
        rec.format_hash = O.format_hash(hash_el)
        rec.latex = latex if latex is not None else O.omml_to_latex(hash_el)
        node: etree._Element = p
        if anchor == "sdt":
            node = self._build_sdt(eq_id, [p], part_name, block=True, lock=lock)
        # insert location
        root = self.pkg.root(part_name)
        if part_name == self.document_part:
            container = root.find(w("body"))
        else:
            container = root
        after_node = after_paragraph
        if after_equation is not None:
            fe = self.get_equation(after_equation)
            after_node = fe.anchor_el if fe.anchor_kind == "sdt" and fe.anchor_el is not None else fe.para
        if after_node is not None and after_node.getparent() is not None:
            parent = after_node.getparent()
            parent.insert(list(parent).index(after_node) + 1, node)
        else:
            if part_name == self.document_part:
                sect = container.find(w("sectPr"))
                if sect is not None:
                    container.insert(list(container).index(sect), node)
                else:
                    container.append(node)
            else:
                container.append(node)
        rec.anchor = {"part": part_name, "type": anchor, "tag": tag_for(eq_id),
                      "bookmark": bm_name if bookmark else None,
                      "numbered_bookmark": bm_num_name if numbered else None,
                      "xpath": xpath_of(node if anchor == "sdt" else unit)}
        if anchor == "sdt":
            tag_el = node.find(w("sdtPr") + "/" + w("tag"))
            id_el = node.find(w("sdtPr") + "/" + w("id"))
            rec.anchor["sdt_id"] = id_el.get(w("val")) if id_el is not None else None
            rec.anchor["tag"] = tag_el.get(w("val")) if tag_el is not None else tag_for(eq_id)
        self.store.upsert(rec)
        if numbered:
            self.renumber(config)
            rec = self.store.get(eq_id) or rec
        # fallback assets
        if fallback_png is not None or fallback_svg is not None or render_fallback:
            src_latex = rec.latex or ""
            png = fallback_png
            svg = fallback_svg
            w_emu = h_emu = None
            if render_fallback or (png is None and svg is None):
                if src_latex:
                    rp = render_png(src_latex, fontsize=fontsize, color=color)
                    png = png or rp.data
                    w_emu, h_emu = rp.width_emu, rp.height_emu
            if svg is None and src_latex and render_fallback:
                svg = render_svg(src_latex, fontsize=fontsize, color=color).data
            self.attach_fallback(eq_id, png=png, svg=svg, width_emu=w_emu,
                                 height_emu=h_emu, mode="alternate_content")
        self.store.save()
        # record.style
        if color != "black" or fontsize != 12.0:
            pass
        return self.store.get(eq_id) or rec

    def append_inline_equation(self, paragraph: etree._Element, *,
                               latex: Optional[str] = None,
                               omml: Optional[etree._Element] = None,
                               record: Optional[EquationRecord] = None,
                               anchor: str = "sdt", lock: bool = True,
                               bookmark: bool = False,
                               part: Optional[str] = None,
                               before: Optional[etree._Element] = None) -> EquationRecord:
        part_name = part or self.document_part
        self._ensure_docx_ns(part_name)
        unit = self._make_math_unit(latex=latex, omml=omml, display=False)
        eq_id = record.id if record is not None else new_equation_id()
        rec = record or EquationRecord(id=eq_id, kind="inline", latex=latex)
        rec.id = eq_id
        rec.kind = "inline"
        rec.latex = latex if latex is not None else O.omml_to_latex(unit)
        rec.semantic_hash = O.semantic_hash(unit)
        rec.format_hash = O.format_hash(unit)
        content: List[etree._Element] = []
        bm_name = new_bookmark_name(eq_id)
        if bookmark:
            bid = str(self._next_bookmark_id(part_name))
            bs = etree.Element(w("bookmarkStart"))
            bs.set(w("id"), bid)
            bs.set(w("name"), bm_name)
            content.append(bs)
            content.append(unit)
            be = etree.Element(w("bookmarkEnd"))
            be.set(w("id"), bid)
            content.append(be)
        else:
            content.append(unit)
        node: etree._Element
        if anchor == "sdt":
            node = self._build_sdt(eq_id, content, part_name, block=False, lock=lock)
        else:
            node = content[0]
        if before is not None and before.getparent() is paragraph:
            paragraph.insert(list(paragraph).index(before), node if anchor == "sdt" else content)
            if anchor != "sdt":
                # insert remaining content after first
                idx = list(paragraph).index(content[0])
                for extra in content[1:]:
                    paragraph.insert(idx + 1, extra)
                    idx += 1
                node = content[0]
        else:
            if anchor == "sdt":
                paragraph.append(node)
            else:
                for c in content:
                    paragraph.append(c)
                node = content[0]
        rec.anchor = {"part": part_name, "type": anchor, "tag": tag_for(eq_id),
                      "bookmark": bm_name if bookmark else None, "xpath": xpath_of(unit)}
        self.store.upsert(rec)
        self.store.save()
        return rec

    # -- replacement / deletion -------------------------------------------
    def replace_equation(self, eq_id: str, *, latex: Optional[str] = None,
                         omml: Optional[etree._Element] = None,
                         ast: Optional[dict] = None) -> EquationRecord:
        fe = self.get_equation(eq_id)
        rec = self.store.get(eq_id) or EquationRecord(id=eq_id, kind="display")
        is_numbered_display = bool(rec.numbering and rec.numbering.get("enabled"))
        display = fe.kind == "display" or is_numbered_display
        new_unit = self._make_math_unit(latex=latex, omml=omml, display=display)
        parent = fe.unit.getparent()
        if fe.unit.tag == m("oMathPara"):
            parent.replace(fe.unit, new_unit)
            new_math = new_unit
        elif is_numbered_display:
            # paragraph contains one or more inline m:oMath + fields; swap math only
            new_maths = new_unit.findall(m("oMath")) if new_unit.tag == m("oMathPara") else [new_unit]
            idx = list(parent).index(fe.unit)
            parent.remove(fe.unit)
            for j, nm in enumerate(new_maths):
                nm = copy.deepcopy(nm)
                parent.insert(idx + j, nm)
            new_math = new_maths[0]
        else:
            parent.replace(fe.unit, new_unit)
            new_math = new_unit
        rec.latex = latex if latex is not None else O.omml_to_latex(new_math)
        if ast is not None:
            rec.ast = ast
        rec.semantic_hash = O.semantic_hash(new_math)
        rec.format_hash = O.format_hash(new_math)
        rec.touch(source="editor")
        rec.anchor["xpath"] = xpath_of(new_math)
        self.store.upsert(rec)
        self.store.save()
        return rec

    def delete_equation(self, eq_id: str) -> bool:
        fe = self.get_equation(eq_id)
        if fe.anchor_kind == "sdt" and fe.anchor_el is not None:
            sdt = fe.anchor_el
            parent = sdt.getparent()
            if parent is not None:
                parent.remove(sdt)
        elif fe.anchor_kind == "bookmark":
            parent = fe.unit.getparent()
            if parent is not None:
                parent.remove(fe.unit)
        else:
            parent = fe.unit.getparent()
            if parent is not None:
                parent.remove(fe.unit)
        self.store.remove(eq_id)
        self.store.save()
        return True

    # -- numbering ---------------------------------------------------------
    def _load_numbering_config(self) -> num.NumberingConfig:
        cfg = self.store.config.get("numbering") or {}
        return num.NumberingConfig(
            seq_name=cfg.get("seq_name", "Equation"),
            template=cfg.get("template", "({n})"),
            chapter_style=cfg.get("chapter_style"),
            chapter_sep=cfg.get("chapter_sep", "-"),
            restart_per_chapter=cfg.get("restart_per_chapter", True),
            bookmark_prefix=cfg.get("bookmark_prefix", "meqnum_"),
            tab_positions=tuple(cfg["tab_positions"]) if cfg.get("tab_positions") else None,
        )

    def set_numbering_config(self, config: num.NumberingConfig) -> None:
        self.store.config["numbering"] = {
            "seq_name": config.seq_name, "template": config.template,
            "chapter_style": config.chapter_style, "chapter_sep": config.chapter_sep,
            "restart_per_chapter": config.restart_per_chapter,
            "bookmark_prefix": config.bookmark_prefix,
            "tab_positions": list(config.tab_positions) if config.tab_positions else None,
        }
        self.store.save()

    @staticmethod
    def _in_deleted(el: etree._Element) -> bool:
        cur = el.getparent()
        while cur is not None and isinstance(cur.tag, str):
            if cur.tag in (w("del"), w("moveFrom")):
                return True
            cur = cur.getparent()
        return False

    def _eq_id_for_paragraph(self, p: etree._Element) -> Optional[str]:
        """Find the equation id of the math inside ``p`` (sdt tag or bookmark)."""
        for el in iter_mce_descendants(p):
            if el.tag == w("sdt"):
                tag_el = el.find(w("sdtPr") + "/" + w("tag"))
                cand = eq_id_from_tag(tag_el.get(w("val")) if tag_el is not None else None)
                if cand:
                    return cand
        cur = p.getparent()
        while cur is not None and isinstance(cur.tag, str):
            if cur.tag == w("sdt"):
                tag_el = cur.find(w("sdtPr") + "/" + w("tag"))
                cand = eq_id_from_tag(tag_el.get(w("val")) if tag_el is not None else None)
                if cand:
                    return cand
            cur = cur.getparent()
        for b in p.findall(w("bookmarkStart")):
            cand = eq_id_from_bookmark(b.get(w("name")), numbered=True)
            if cand:
                return cand
        return None

    def renumber(self, config: Optional[num.NumberingConfig] = None) -> dict:
        """Update SEQ/STYLEREF cached values, bookmarks and REF cross-refs."""
        if config is None:
            config = self._load_numbering_config()
        root = self.pkg.root(self.document_part)
        seq_pat = re.compile(r"\bSEQ\s+" + re.escape(config.seq_name) + r"\b", re.IGNORECASE)
        chapter_counter: Optional[str] = None
        counter = 0
        numbers: List[dict] = []
        bookmark_values: Dict[str, str] = {}
        paragraphs = [el for el in iter_mce_descendants(root) if el.tag == w("p")]
        chapter_rx = re.compile(r"^\s*(\d+(?:\.\d+)*)")
        for p in paragraphs:
            if self._in_deleted(p):
                continue
            if config.chapter_style:
                style_el = p.find(w("pPr") + "/" + w("pStyle"))
                style_val = style_el.get(w("val")) if style_el is not None else None
                is_chapter = False
                if style_val:
                    if style_val == config.chapter_style:
                        is_chapter = True
                    elif re.fullmatch(r"Heading\s*\d+", config.chapter_style):
                        lvl = re.search(r"\d+", config.chapter_style).group(0)
                        if re.sub(r"\s+", "", style_val).lower() in (f"heading{lvl}", f"heading{lvl}char"):
                            is_chapter = True
                if is_chapter:
                    mch = chapter_rx.match(num.paragraph_text(p))
                    chapter_counter = mch.group(1) if mch else (chapter_counter or "1")
                    if config.restart_per_chapter:
                        counter = 0
            has_math = False
            for el in iter_mce_descendants(p):
                if el.tag in (m("oMath"), m("oMathPara")):
                    has_math = True
                    break
            if not has_math:
                continue
            seq_fields = [sp for sp in num.iter_fields(p) if seq_pat.search(sp.instr or "")]
            if not seq_fields:
                continue
            counter += 1
            if chapter_counter:
                number_str = f"{chapter_counter}{config.chapter_sep}{counter}"
            else:
                number_str = str(counter)
            display = config.template.format(n=number_str, counter=counter,
                                              chapter=chapter_counter or "")
            # update SEQ results (counter only; STYLEREF holds chapter)
            for sp in seq_fields:
                num.set_field_result(p, sp, str(counter))
            if config.chapter_style:
                if not num.find_fields(p, r"\bSTYLEREF\b"):
                    self._insert_styleref(p, config, chapter_counter or "1",
                                          seq_fields[0])
                for sp in num.find_fields(p, r"\bSTYLEREF\b"):
                    num.set_field_result(p, sp, chapter_counter or "1")
            eq_id = self._eq_id_for_paragraph(p)
            bm_name = new_bookmark_name(eq_id, number=True) if eq_id else None
            if bm_name:
                bookmark_values[bm_name] = number_str
            # ensure number bookmark exists & wraps the fields
            if eq_id and bm_name and not any(b.get(w("name")) == bm_name for b in p.findall(w("bookmarkStart"))):
                self._wrap_number_bookmark(p, bm_name, config, chapter_counter)
            rec = self.store.get(eq_id) if eq_id else None
            if rec is not None:
                rec.numbering = {"enabled": True, "seq": config.seq_name,
                                 "value": counter, "chapter": chapter_counter,
                                 "number": number_str, "display": display,
                                 "bookmark": bm_name}
                rec.touch(source="editor")
            numbers.append({"eq_id": eq_id, "part": self.document_part, "counter": counter,
                            "chapter": chapter_counter, "number": number_str,
                            "display": display, "bookmark": bm_name})
        # update REF fields in every Word part
        refs_updated = 0
        stale: List[dict] = []
        for part in self.word_parts():
            proot = self.pkg.root(part)
            for p in proot.iter(w("p")):
                for span, bm in num.ref_targets(p):
                    if bm in bookmark_values:
                        num.set_field_result(p, span, bookmark_values[bm])
                        refs_updated += 1
                    else:
                        stale.append({"part": part, "bookmark": bm,
                                      "xpath": xpath_of(p)})
        self.store.save()
        return {"numbers": numbers, "refs_updated": refs_updated, "stale_refs": stale}

    def _insert_styleref(self, p: etree._Element, config: num.NumberingConfig,
                         chapter: str, seq_span: num.FieldSpan) -> None:
        """Insert a ``STYLEREF <style> \\s`` field + separator before the SEQ field."""
        anchor = seq_span.begin
        if anchor is None or anchor.getparent() is not p:
            return
        idx = list(p).index(anchor)
        runs = num.build_styleref_field(config.chapter_style or "Heading1", chapter)
        runs.append(_text_run(config.chapter_sep))
        for r in runs:
            p.insert(idx, r)
            idx += 1

    def _wrap_number_bookmark(self, p: etree._Element, bm_name: str,
                              config: num.NumberingConfig,
                              chapter: Optional[str]) -> None:
        """Wrap SEQ/STYLEREF field runs (and the separator between them) in a
        bookmark so ``REF`` fields can point at the formatted equation number."""
        children = list(p)
        fields = [sp for sp in num.iter_fields(p)
                  if sp.kind == "complex" and re.search(r"\b(SEQ|STYLEREF)\b", sp.instr or "", re.I)]
        if not fields:
            return
        idxs = []
        for sp in fields:
            if sp.begin is not None and sp.begin in children:
                idxs.append(children.index(sp.begin))
            if sp.end is not None and sp.end in children:
                idxs.append(children.index(sp.end))
        if not idxs:
            return
        start, end = min(idxs), max(idxs)
        bid = str(self._next_bookmark_id(self.document_part))
        bs = etree.Element(w("bookmarkStart")); bs.set(w("id"), bid); bs.set(w("name"), bm_name)
        be = etree.Element(w("bookmarkEnd")); be.set(w("id"), bid)
        p.insert(start, bs)
        p.insert(end + 2, be)

    def add_cross_reference(self, paragraph: etree._Element, eq_id: str, *,
                            prefix: str = "Eq. (", suffix: str = ")",
                            hyperlink: bool = True) -> dict:
        bm_name = new_bookmark_name(eq_id, number=True)
        rec = self.store.get(eq_id)
        cached = "?"
        if rec and rec.numbering:
            cached = str(rec.numbering.get("number", "?"))
        else:
            # try to discover current value from the bookmark run text
            cached = self._current_number_of(eq_id) or "?"
        runs: List[etree._Element] = []
        if prefix:
            runs.append(_text_run(prefix))
        runs.extend(num.build_ref_field(bm_name, cached, hyperlink=hyperlink))
        if suffix:
            runs.append(_text_run(suffix))
        for r in runs:
            paragraph.append(r)
        return {"bookmark": bm_name, "cached": cached, "runs_added": len(runs)}

    def _current_number_of(self, eq_id: str) -> Optional[str]:
        bm_name = new_bookmark_name(eq_id, number=True)
        for fe in self.find_equations():
            if fe.eq_id == eq_id and fe.para is not None:
                p = fe.para
                texts = []
                inside = False
                for el in p:
                    if el.tag == w("bookmarkStart") and el.get(w("name")) == bm_name:
                        inside = True
                        continue
                    if el.tag == w("bookmarkEnd") and inside:
                        break
                    if inside:
                        texts.append("".join(t.text or "" for t in el.iter(w("t"))))
                if texts:
                    return "".join(texts)
        return None

    # -- batch formatting --------------------------------------------------
    def format_all(self, *, size_pt: Optional[float] = None,
                   color: Optional[str] = None, font: Optional[str] = None,
                   bold: Optional[bool] = None, italic: Optional[bool] = None,
                   regenerate_fallback: bool = False) -> dict:
        touched = 0
        equations = 0
        for fe in self.find_equations(include_deleted=False):
            O.apply_format(fe.unit, size_pt=size_pt, color=color, font=font,
                           bold=bold, italic=italic)
            equations += 1
            touched += len(list(fe.unit.iter(m("r"))))
            rec = self.store.get(fe.eq_id) if fe.eq_id else None
            if rec is not None:
                if size_pt is not None:
                    rec.style["size_pt"] = size_pt
                if color is not None:
                    rec.style["color"] = color
                if font is not None:
                    rec.style["font"] = font
                if bold is not None:
                    rec.style["bold"] = bold
                if italic is not None:
                    rec.style["italic"] = italic
                rec.format_hash = O.format_hash(fe.unit)
                rec.touch(source="editor")
                if regenerate_fallback and rec.latex and rec.assets:
                    self._regenerate_assets(rec, size_pt or rec.style.get("size_pt", 12.0),
                                            color or rec.style.get("color", "black"))
        self.store.save()
        return {"equations": equations, "runs": touched}

    # -- fallback assets ---------------------------------------------------
    def _media_part_name(self, eq_id: str, ext: str) -> str:
        core = eq_id.replace("eq_", "")
        return f"word/media/myeq_{core}.{ext}"

    def attach_fallback(self, eq_id: str, *, png: Optional[bytes] = None,
                        svg: Optional[bytes] = None,
                        width_emu: Optional[int] = None,
                        height_emu: Optional[int] = None,
                        mode: str = "asset") -> dict:
        fe = self.get_equation(eq_id)
        rec = self.store.get(eq_id) or EquationRecord(id=eq_id, kind=fe.kind)
        part_name = fe.part
        ct = self.pkg.content_types()
        assets = dict(rec.assets or {})
        rels = self.pkg.rels(part_name)
        if width_emu is None:
            width_emu = assets.get("width_emu") or 1000000
        if height_emu is None:
            height_emu = assets.get("height_emu") or 300000
        if png is not None:
            pname = self._media_part_name(eq_id, "png")
            self.pkg.write_bytes(pname, png)
            ct.ensure_default("png", ns.CT_PNG)
            rid = rels.ensure_part_rel(ns.RT_IMAGE, pname)
            assets.update({"png": pname, "rel_png": rid})
        if svg is not None:
            sname = self._media_part_name(eq_id, "svg")
            self.pkg.write_bytes(sname, svg)
            ct.ensure_default("svg", ns.CT_SVG)
            rid = rels.ensure_part_rel(ns.RT_IMAGE, sname)
            assets.update({"svg": sname, "rel_svg": rid})
        assets.update({"width_emu": int(width_emu), "height_emu": int(height_emu),
                       "part": part_name})
        rec.assets = assets
        rec.anchor["part"] = part_name
        self.store.upsert(rec)
        if mode == "alternate_content":
            self.wrap_alternate_content(eq_id)
        self.store.save()
        return assets

    def _regenerate_assets(self, rec: EquationRecord, fontsize: float, color: str) -> None:
        if not rec.latex:
            return
        rp = render_png(rec.latex, fontsize=fontsize, color=color)
        rs = render_svg(rec.latex, fontsize=fontsize, color=color)
        self.attach_fallback(rec.id, png=rp.data, svg=rs.data,
                             width_emu=rp.width_emu, height_emu=rp.height_emu,
                             mode="asset")

    def _build_picture_run(self, part_name: str, eq_id: str, alt: str) -> etree._Element:
        self._ensure_docx_ns(part_name, need_pic=True)
        rec = self.store.get(eq_id)
        assets = rec.assets if rec else {}
        rid_png = assets.get("rel_png")
        rid_svg = assets.get("rel_svg")
        cx = int(assets.get("width_emu") or 1000000)
        cy = int(assets.get("height_emu") or 300000)
        if not rid_png:
            raise ValueError(f"equation {eq_id} has no PNG fallback asset")
        r = etree.Element(w("r"))
        drawing = etree.SubElement(r, w("drawing"))
        inline = etree.SubElement(drawing, wp("inline"))
        for k in ("distT", "distB", "distL", "distR"):
            inline.set(k, "0")
        ext = etree.SubElement(inline, wp("extent"))
        ext.set("cx", str(cx)); ext.set("cy", str(cy))
        ee = etree.SubElement(inline, wp("effectExtent"))
        for k in ("l", "t", "r", "b"):
            ee.set(k, "0")
        docpr = etree.SubElement(inline, wp("docPr"))
        docpr.set("id", str(self._next_docpr_id(part_name)))
        docpr.set("name", f"Equation {eq_id}")
        if alt:
            docpr.set("descr", alt[:255])
        cnv = etree.SubElement(inline, wp("cNvGraphicFramePr"))
        locks = etree.SubElement(cnv, a("graphicFrameLocks"))
        locks.set("noChangeAspect", "1")
        graphic = etree.SubElement(inline, a("graphic"))
        gd = etree.SubElement(graphic, a("graphicData"))
        gd.set("uri", "http://schemas.openxmlformats.org/drawingml/2006/picture")
        pic_el = etree.SubElement(gd, pic("pic"))
        nv = etree.SubElement(pic_el, pic("nvPicPr"))
        cnvpr = etree.SubElement(nv, pic("cNvPr"))
        cnvpr.set("id", "0")
        cnvpr.set("name", f"myeq_{eq_id}.png")
        etree.SubElement(nv, pic("cNvPicPr"))
        bf = etree.SubElement(pic_el, pic("blipFill"))
        blip = etree.SubElement(bf, a("blip"))
        blip.set(rq("embed"), rid_png)
        if rid_svg:
            extlst = etree.SubElement(blip, a("extLst"))
            ext_el = etree.SubElement(extlst, a("ext"))
            ext_el.set("uri", "{96DAC541-7B7A-43D3-8B79-37D633B846F1}")
            svg_blip = etree.SubElement(ext_el, clark(ns.ASVG, "svgBlip"))
            svg_blip.set(rq("embed"), rid_svg)
        stretch = etree.SubElement(bf, a("stretch"))
        etree.SubElement(stretch, a("fillRect"))
        sppr = etree.SubElement(pic_el, pic("spPr"))
        xfrm = etree.SubElement(sppr, a("xfrm"))
        off = etree.SubElement(xfrm, a("off")); off.set("x", "0"); off.set("y", "0")
        ext2 = etree.SubElement(xfrm, a("ext")); ext2.set("cx", str(cx)); ext2.set("cy", str(cy))
        geom = etree.SubElement(sppr, a("prstGeom")); geom.set("prst", "rect")
        etree.SubElement(geom, a("avLst"))
        return r

    def wrap_alternate_content(self, eq_id: str) -> None:
        """Wrap an anchored math unit in ``mc:AlternateContent`` with a picture
        fallback.  OMML-aware consumers (Word/PowerPoint 2007+) take the Choice
        branch; consumers that do not understand the math namespace take the
        Fallback picture."""
        fe = self.get_equation(eq_id)
        rec = self.store.get(eq_id)
        if rec is None or not rec.assets.get("rel_png"):
            raise ValueError("attach png fallback first")
        part_name = fe.part
        self._ensure_docx_ns(part_name, need_pic=True)
        part = self.pkg.xml(part_name)
        unit = fe.unit
        parent = unit.getparent()
        assert parent is not None
        if unit.tag == m("oMath"):
            idx = list(parent).index(unit)
            parent.remove(unit)
            ac = etree.Element(mc("AlternateContent"), nsmap={"mc": MC, "m": M})
            choice = etree.SubElement(ac, mc("Choice"))
            choice.set("Requires", "m")
            choice.append(unit)
            fallback = etree.SubElement(ac, mc("Fallback"))
            fallback.append(self._build_picture_run(part_name, eq_id, fe.linear))
            parent.insert(idx, ac)
        elif unit.tag == m("oMathPara"):
            p = parent
            p_parent = p.getparent()
            assert p_parent is not None
            p_idx = list(p_parent).index(p)
            p.remove(unit)
            ac = etree.Element(mc("AlternateContent"), nsmap={"mc": MC, "m": M})
            choice = etree.SubElement(ac, mc("Choice"))
            choice.set("Requires", "m")
            p_choice = etree.Element(w("p"))
            ppr_orig = p.find(w("pPr"))
            if ppr_orig is not None:
                p_choice.append(copy.deepcopy(ppr_orig))
            p_choice.append(unit)
            choice.append(p_choice)
            fallback = etree.SubElement(ac, mc("Fallback"))
            p_fb = etree.Element(w("p"))
            ppr_fb = etree.SubElement(p_fb, w("pPr"))
            jc = etree.SubElement(ppr_fb, w("jc"))
            jc.set(w("val"), "center")
            p_fb.append(self._build_picture_run(part_name, eq_id, fe.linear))
            fallback.append(p_fb)
            p_parent.remove(p)
            p_parent.insert(p_idx, ac)
        else:
            raise ValueError(f"cannot wrap {unit.tag}")
        self.store.save()

    # -- reconcile: external edits & anchor repair -------------------------
    def reconcile(self, *, adopt: bool = True) -> dict:
        """Synchronise the JSON sidecar with the OMML actually in the package.

        * anchor + unchanged semantic hash  -> ``clean``
        * anchor + changed semantic hash    -> ``external_edit`` (Word/PPT edit)
        * no anchor + known hash            -> ``adopted`` (re-anchored)
        * no anchor + unknown               -> ``new`` (foreign equation)
        * duplicate anchors (copy/paste)    -> ``duplicate_reanchored``
        * record without equation           -> ``missing``
        """
        found = self.find_equations(include_deleted=False)
        report = {"clean": [], "external_edit": [], "adopted": [], "new": [],
                  "duplicate_reanchored": [], "missing": [], "recovered": []}
        seen_ids = set()
        unmatched_records = {r.id: r for r in self.store.all()}
        # pass 1: anchored equations
        for fe in found:
            eq_id = fe.eq_id
            if eq_id and eq_id in seen_ids:
                # duplicate tag/bookmark: copy/paste in Word duplicated the tag
                new_id = new_equation_id()
                self._reanchor(fe, new_id)
                rec = self.store.get(eq_id)
                new_rec = EquationRecord.from_dict(rec.to_dict()) if rec else EquationRecord(id=new_id)
                new_rec.id = new_id
                new_rec.anchor = dict(new_rec.anchor or {})
                new_rec.anchor.update({"part": fe.part, "tag": tag_for(new_id)})
                new_rec.semantic_hash = fe.semantic_hash
                new_rec.format_hash = fe.format_hash
                new_rec.rev = 1
                new_rec.source = "editor"
                self.store.upsert(new_rec)
                report["duplicate_reanchored"].append({"old_id": eq_id, "new_id": new_id,
                                                        "part": fe.part, "xpath": fe.xpath})
                fe.eq_id = new_id
                seen_ids.add(new_id)
                unmatched_records.pop(new_id, None)
                continue
            rec = self.store.get(eq_id) if eq_id else None
            if rec is not None:
                seen_ids.add(eq_id)
                unmatched_records.pop(eq_id, None)
                if rec.semantic_hash and rec.semantic_hash != fe.semantic_hash:
                    # edited in Word / PowerPoint
                    xml = etree.tostring(fe.unit, encoding="unicode")
                    rec.ast = {"type": "omml-import", "omml": xml,
                               "latex": fe.latex, "linear": fe.linear}
                    rec.latex = fe.latex
                    rec.semantic_hash = fe.semantic_hash
                    rec.format_hash = fe.format_hash
                    rec.source = "word"
                    rec.touch(source="word")
                    rec.anchor.update({"part": fe.part, "xpath": fe.xpath})
                    report["external_edit"].append({"id": eq_id, "part": fe.part,
                                                    "latex": fe.latex})
                else:
                    if not rec.semantic_hash:
                        rec.semantic_hash = fe.semantic_hash
                        rec.format_hash = fe.format_hash
                    rec.anchor.update({"part": fe.part, "xpath": fe.xpath})
                    report["clean"].append(eq_id)
            elif eq_id:
                # anchor present but sidecar lost (e.g. customXml stripped and re-added)
                rec = EquationRecord(
                    id=eq_id, kind="display" if fe.kind == "display" else "inline",
                    latex=fe.latex,
                    ast={"type": "omml-import", "omml": etree.tostring(fe.unit, encoding="unicode"),
                         "latex": fe.latex, "linear": fe.linear},
                    semantic_hash=fe.semantic_hash, format_hash=fe.format_hash,
                    source="import",
                    anchor={"part": fe.part, "type": fe.anchor_kind,
                            "tag": tag_for(eq_id), "xpath": fe.xpath},
                )
                self.store.upsert(rec)
                seen_ids.add(eq_id)
                report["recovered"].append(eq_id)
            else:
                # equation without any anchor: match by semantic hash first
                match = None
                for rid, r in list(unmatched_records.items()):
                    if r.semantic_hash == fe.semantic_hash:
                        match = r
                        break
                if match is not None:
                    unmatched_records.pop(match.id, None)
                    seen_ids.add(match.id)
                    if adopt:
                        self._wrap_unit(fe, match.id)
                    match.anchor.update({"part": fe.part, "type": "sdt",
                                         "tag": tag_for(match.id), "xpath": fe.xpath})
                    match.semantic_hash = fe.semantic_hash
                    report["adopted"].append(match.id)
                else:
                    new_id = new_equation_id()
                    if adopt:
                        self._wrap_unit(fe, new_id)
                    rec = EquationRecord(
                        id=new_id, kind="display" if fe.kind == "display" else "inline",
                        latex=fe.latex,
                        ast={"type": "omml-import",
                             "omml": etree.tostring(fe.unit, encoding="unicode"),
                             "latex": fe.latex, "linear": fe.linear},
                        semantic_hash=fe.semantic_hash, format_hash=fe.format_hash,
                        source="orphan",
                        anchor={"part": fe.part, "type": "sdt" if adopt else "none",
                                "tag": tag_for(new_id), "xpath": fe.xpath},
                    )
                    self.store.upsert(rec)
                    report["new"].append(new_id)
        for rid, rec in unmatched_records.items():
            report["missing"].append(rid)
        self.store.save()
        return report

    def _wrap_unit(self, fe: FoundEquation, eq_id: str) -> None:
        """Wrap an unanchored math unit in an inline or block content control."""
        self._ensure_docx_ns(fe.part)
        unit = fe.unit
        parent = unit.getparent()
        assert parent is not None
        if unit.tag == m("oMath"):
            idx = list(parent).index(unit)
            sdt = self._build_sdt(eq_id, [unit], fe.part, block=False)
            # unit was moved into sdtContent by _build_sdt
            parent.insert(idx, sdt)
        else:
            p = parent
            p_parent = p.getparent()
            assert p_parent is not None
            p_idx = list(p_parent).index(p)
            # wrap only when paragraph holds nothing but this equation
            meaningful = [c for c in p if isinstance(c.tag, str) and c.tag not in (w("pPr"),)]
            if len(meaningful) == 1:
                sdt = self._build_sdt(eq_id, [p], fe.part, block=True)
                p_parent.insert(p_idx, sdt)
            else:
                idx = list(p).index(unit)
                sdt = self._build_sdt(eq_id, [unit], fe.part, block=False)
                p.insert(idx, sdt)

    def _reanchor(self, fe: FoundEquation, new_id: str) -> None:
        """Point an existing sdt/bookmark anchor at ``new_id`` and make ids unique."""
        old_id = fe.eq_id
        if fe.anchor_kind == "sdt" and fe.anchor_el is not None:
            pr = fe.anchor_el.find(w("sdtPr"))
            if pr is not None:
                tag = pr.find(w("tag"))
                if tag is None:
                    tag = etree.SubElement(pr, w("tag"))
                tag.set(w("val"), tag_for(new_id))
                id_el = pr.find(w("id"))
                if id_el is not None:
                    id_el.set(w("val"), str(self._next_sdt_id(fe.part)))
        # rename duplicate numbered bookmarks so bookmark names stay unique
        if old_id and fe.para is not None:
            old_bm = new_bookmark_name(old_id, number=True)
            new_bm = new_bookmark_name(new_id, number=True)
            for b in fe.para.findall(w("bookmarkStart")):
                if b.get(w("name")) == old_bm:
                    b.set(w("name"), new_bm)
        fe.eq_id = new_id

    # -- misc --------------------------------------------------------------
    def extract_omml(self, eq_id: str) -> str:
        fe = self.get_equation(eq_id)
        return etree.tostring(fe.unit, encoding="unicode")

    def validate(self) -> dict:
        res = self.pkg.validate()
        # every sidecar record should resolve
        try:
            found_ids = {fe.eq_id for fe in self.find_equations() if fe.eq_id}
        except Exception as exc:  # noqa: BLE001
            res["errors"].append(f"equation scan failed: {exc}")
            found_ids = set()
        for rec in self.store.all():
            if rec.id not in found_ids:
                res["warnings"].append(f"sidecar record {rec.id} has no equation in package")
        return res

    def save(self, path: Optional[str] = None) -> bytes:
        self.store.save()
        return self.pkg.save(path)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _text_run(text: str) -> etree._Element:
    r = etree.Element(w("r"))
    t = etree.SubElement(r, w("t"))
    t.text = text
    if text[:1].isspace() or text[-1:].isspace():
        t.set(clark(ns.XML, "space"), "preserve")
    return r


def _split_template(template: str) -> Tuple[str, str]:
    if "{n}" in template:
        pre, post = template.split("{n}", 1)
        return pre, post
    return "", template
