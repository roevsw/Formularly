"""PresentationML (.pptx) equation integration.

PowerPoint stores native equations as OMML inside an ``a14:m`` wrapper in an
``a:p`` paragraph (usually wrapped in ``mc:AlternateContent``).  There are no
content controls or fields in DrawingML, so equation identity is anchored by
a compact locator (slide part + shape id + paragraph index + math index) kept
in the presentation-level customXml sidecar, plus native PowerPoint *tags*
(``p:tags`` part referenced from ``p:nvPr/p:custDataLst``) on shapes we own.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from lxml import etree

from . import namespaces as ns
from . import numbering as num
from . import omml as O
from .customxml import EquationStore
from .latex_simple import latex_to_omml
from .model import EquationRecord, jdumps, new_equation_id, utcnow
from .opc import Package
from .render import render_png, render_svg
from .xmlutil import (add_ignorable, clark, ensure_ns, iter_mce_children,
                      iter_mce_descendants, localname, rebuild_root_with_nsmap)

P = ns.P
A = ns.A
R = ns.R
M = ns.M
A14 = ns.A14
MC = ns.MC

A14_M = clark(A14, "m")
TAG_EQ = "MEQ_EQUATION"
TAG_MAP = "MEQ_EQMAP"

SLIDE_PART_ROOTS = {"sld", "sldLayout", "sldMaster", "notes", "notesMaster",
                    "handoutMaster"}

EMU_PER_INCH = 914400


def p_(name: str) -> str:
    return clark(P, name)


def a_(name: str) -> str:
    return clark(A, name)


def m_(name: str) -> str:
    return clark(M, name)


def r_(name: str) -> str:
    return clark(R, name)


def xpath_of(el: etree._Element) -> str:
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


@dataclass
class FoundEquation:
    part: str
    unit: etree._Element              # m:oMathPara or m:oMath
    wrapper: Optional[etree._Element]  # a14:m or mc:AlternateContent
    kind: str                         # display | inline
    para: Optional[etree._Element] = None
    shape: Optional[etree._Element] = None
    shape_id: Optional[str] = None
    shape_name: Optional[str] = None
    locator: str = ""
    eq_id: Optional[str] = None
    anchor_kind: str = "none"         # "tag" | "locator" | "none"
    xpath: str = ""
    semantic_hash: str = ""
    format_hash: str = ""
    in_notes: bool = False

    @property
    def latex(self) -> str:
        return O.omml_to_latex(self.unit)

    @property
    def linear(self) -> str:
        return O.linear_text(self.unit)


def slide_parts_in_order(pkg: Package) -> List[str]:
    """Slides in presentation order (``p:sldIdLst`` -> rels)."""
    out: List[str] = []
    if not pkg.has("ppt/presentation.xml"):
        return out
    root = pkg.root("ppt/presentation.xml")
    rels = pkg.rels("ppt/presentation.xml")
    for sld in root.findall(".//" + p_("sldIdLst") + "/" + p_("sldId")):
        rid = sld.get(r_("id"))
        target = rels.resolve_part(rid) if rid else None
        if target and pkg.has(target) and target not in out:
            out.append(target)
    return out


class PptxEditor:
    def __init__(self, source):
        if isinstance(source, Package):
            self.pkg = source
        else:
            self.pkg = Package(source)
        self.store = EquationStore.open(self.pkg, "pptx")

    # -- parts -------------------------------------------------------------
    def pptx_parts(self, include_layouts: bool = True) -> List[str]:
        out: List[str] = []
        ordered = slide_parts_in_order(self.pkg)
        for name in ordered:
            out.append(name)
        for name in self.pkg.names():
            if not name.startswith("ppt/") or not name.endswith(".xml"):
                continue
            if "/_rels/" in name:
                continue
            if name in out:
                continue
            try:
                root = self.pkg.root(name)
            except Exception:  # noqa: BLE001
                continue
            ln = localname(root.tag)
            if ln == "notes":
                out.append(name)
            elif include_layouts and ln in ("sldLayout", "sldMaster", "notesMaster", "handoutMaster"):
                out.append(name)
        return out

    def ensure_ns(self, part_name: str) -> None:
        part = self.pkg.xml(part_name)
        ensure_ns(part, "a", A)
        ensure_ns(part, "p", P)
        ensure_ns(part, "r", R)
        ensure_ns(part, "m", M)
        ensure_ns(part, "asvg", ns.ASVG)
        ensure_ns(part, "mc", MC)
        add_ignorable(part, "a14", A14)

    # -- shape tags (native PowerPoint key/value store) ---------------------
    def _nvpr(self, shape: etree._Element) -> Optional[etree._Element]:
        for path in (
            p_("nvSpPr") + "/" + p_("nvPr"),
            p_("nvPicPr") + "/" + p_("nvPr"),
            p_("nvGraphicFramePr") + "/" + p_("nvPr"),
            p_("nvGrpSpPr") + "/" + p_("nvPr"),
            p_("nvCxnSpPr") + "/" + p_("nvPr"),
        ):
            el = shape.find(path)
            if el is not None:
                return el
        return None

    def _c_nvpr(self, shape: etree._Element) -> Optional[etree._Element]:
        for path in (p_("nvSpPr") + "/" + p_("cNvPr"),
                     p_("nvPicPr") + "/" + p_("cNvPr"),
                     p_("nvGraphicFramePr") + "/" + p_("cNvPr"),
                     p_("nvGrpSpPr") + "/" + p_("cNvPr"),
                     p_("nvCxnSpPr") + "/" + p_("cNvPr")):
            el = shape.find(path)
            if el is not None:
                return el
        return None

    def _tags_ref(self, slide_part: str, shape: etree._Element) -> Optional[Tuple[str, etree._Element]]:
        """Return (tags_part_name, tags_element) for a shape, or None."""
        nvpr = self._nvpr(shape)
        if nvpr is None:
            return None
        cd = nvpr.find(p_("custDataLst"))
        if cd is None:
            return None
        tags_ref = cd.find(p_("tags"))
        if tags_ref is None:
            return None
        rid = tags_ref.get(r_("id"))
        if not rid:
            return None
        target = self.pkg.rels(slide_part).resolve_part(rid)
        if not target or not self.pkg.has(target):
            return None
        return target, self.pkg.root(target)

    def shape_tags(self, slide_part: str, shape: etree._Element) -> Dict[str, str]:
        tr = self._tags_ref(slide_part, shape)
        if tr is None:
            return {}
        _, root = tr
        out: Dict[str, str] = {}
        for t in root.findall(p_("tag")):
            name = t.get("name")
            if name:
                out[name.upper()] = t.get("val", "")
        return out

    def _tags_refs_in_slide(self, slide_part: str) -> Dict[str, str]:
        """Map tags-part name -> first r:id referenced by any shape in slide."""
        out: Dict[str, str] = {}
        root = self.pkg.root(slide_part)
        for shape in root.iter():
            if not isinstance(shape.tag, str):
                continue
            tr = self._tags_ref(slide_part, shape)
            if tr is not None:
                out.setdefault(tr[0], shape)
        return out

    def _detach_shared_tags(self, slide_part: str, shape: etree._Element) -> None:
        """Give ``shape`` its own copy of a tags part shared with another shape.

        Desktop PowerPoint refuses to open a deck where two shapes reference
        the same p:tags part, which can happen when a shape is duplicated by a
        non-PowerPoint tool.
        """
        tr = self._tags_ref(slide_part, shape)
        if tr is None:
            return
        tags_part, tags_root = tr
        users = 0
        root = self.pkg.root(slide_part)
        for other in root.iter():
            if not isinstance(other.tag, str):
                continue
            otr = self._tags_ref(slide_part, other)
            if otr is not None and otr[0] == tags_part:
                users += 1
        if users <= 1:
            return
        # create a private copy of the tags part for this shape
        new_name = self.pkg.next_free_name("ppt/tags/tag{n}.xml")
        new_root = etree.Element(p_("tagLst"), nsmap={"p": P})
        for t in tags_root.findall(p_("tag")):
            nt = etree.SubElement(new_root, p_("tag"))
            nt.set("name", t.get("name", ""))
            nt.set("val", t.get("val", ""))
        self.pkg.create_xml(new_name, new_root)
        self.pkg.content_types().ensure_override("/" + new_name, ns.CT_TAGS)
        rid = self.pkg.rels(slide_part).ensure_part_rel(ns.RT_TAGS, new_name)
        nvpr = self._nvpr(shape)
        cd = nvpr.find(p_("custDataLst")) if nvpr is not None else None
        ref = cd.find(p_("tags")) if cd is not None else None
        if ref is not None:
            ref.set(r_("id"), rid)

    def _ensure_tags_part(self, slide_part: str, shape: etree._Element) -> Tuple[str, etree._Element]:
        tr = self._tags_ref(slide_part, shape)
        if tr is not None:
            return tr
        # one tags part per shape (desktop PowerPoint rejects a shared part)
        name = self.pkg.next_free_name("ppt/tags/tag{n}.xml")
        root = etree.Element(p_("tagLst"), nsmap={"p": P})
        self.pkg.create_xml(name, root)
        ct = self.pkg.content_types()
        ct.ensure_override("/" + name, ns.CT_TAGS)
        rid = self.pkg.rels(slide_part).ensure_part_rel(ns.RT_TAGS, name)
        nvpr = self._nvpr(shape)
        if nvpr is None:
            raise ValueError("shape has no non-visual properties element")
        cd = nvpr.find(p_("custDataLst"))
        if cd is None:
            cd = etree.Element(p_("custDataLst"))
            ext = nvpr.find(p_("extLst"))
            if ext is not None:
                nvpr.insert(list(nvpr).index(ext), cd)
            else:
                nvpr.append(cd)
        ref = etree.SubElement(cd, p_("tags"))
        ref.set(r_("id"), rid)
        return name, root

    def set_shape_tags(self, slide_part: str, shape: etree._Element,
                       updates: Dict[str, Optional[str]]) -> None:
        """Set (or delete when value is None) PowerPoint tags on a shape."""
        name, root = self._ensure_tags_part(slide_part, shape)
        for key, val in updates.items():
            key = key.upper()
            existing = None
            for t in root.findall(p_("tag")):
                if (t.get("name") or "").upper() == key:
                    existing = t
                    break
            if val is None:
                if existing is not None:
                    root.remove(existing)
                continue
            if existing is None:
                existing = etree.SubElement(root, p_("tag"))
                existing.set("name", key)
            existing.set("val", val)

    # -- scanning ----------------------------------------------------------
    def _scan_part(self, part_name: str) -> List[FoundEquation]:
        root = self.pkg.root(part_name)
        units: List[Tuple[etree._Element, Optional[etree._Element]]] = []

        def walk(el: etree._Element) -> None:
            for ch in iter_mce_children(el):
                if ch.tag == A14_M:
                    for sub in ch:
                        if isinstance(sub.tag, str) and sub.tag in (m_("oMathPara"), m_("oMath")):
                            units.append((sub, ch))
                    continue
                if ch.tag in (m_("oMathPara"), m_("oMath")):
                    units.append((ch, None))
                    continue
                walk(ch)

        walk(root)
        if not units:
            return []
        # group units by paragraph to compute math index
        para_units: Dict[etree._Element, List[etree._Element]] = {}
        for unit, _wrap in units:
            p = unit.getparent()
            while p is not None and p.tag != a_("p"):
                p = p.getparent()
            if p is not None:
                para_units.setdefault(p, []).append(unit)
        out: List[FoundEquation] = []
        tags_by_shape: Dict[etree._Element, Dict[str, str]] = {}
        for unit, wrap in units:
            para = unit.getparent()
            while para is not None and para.tag != a_("p"):
                para = para.getparent()
            shape = para
            while shape is not None and not (isinstance(shape.tag, str) and localname(shape.tag) in
                                             ("sp", "graphicFrame", "pic", "grpSp", "cxnSp")):
                shape = shape.getparent()
            shape_id = shape_name = None
            if shape is not None:
                cnv = self._c_nvpr(shape)
                if cnv is not None:
                    shape_id = cnv.get("id")
                    shape_name = cnv.get("name")
            locator = ""
            if para is not None:
                parent = para.getparent()
                paras = [c for c in parent if c.tag == a_("p")] if parent is not None else []
                p_idx = paras.index(para) if para in paras else 0
                plist = para_units.get(para, [])
                mi = plist.index(unit) if unit in plist else 0
                cell = ""
                if shape is not None and localname(shape.tag) == "graphicFrame":
                    tc = unit.getparent()
                    while tc is not None and tc.tag != a_("tc"):
                        tc = tc.getparent()
                    tbl = tc.getparent() if tc is not None else None
                    while tbl is not None and tbl.tag != a_("tbl"):
                        tbl = tbl.getparent()
                    if tc is not None and tbl is not None:
                        tr = tc.getparent()
                        r_idx = list(tbl).index(tr) if tr is not None else 0
                        c_idx = list(tr).index(tc) if tr is not None else 0
                        cell = f":r{r_idx}c{c_idx}"
                locator = f"s{shape_id}{cell}:p{p_idx}:m{mi}"
            eq_id = None
            anchor_kind = "none"
            if shape is not None:
                if shape not in tags_by_shape:
                    tags_by_shape[shape] = self.shape_tags(part_name, shape)
                tags = tags_by_shape[shape]
                single = tags.get(TAG_EQ)
                if single and single.startswith("eq_"):
                    eq_id, anchor_kind = single, "tag"
                map_val = tags.get(TAG_MAP, "")
                if eq_id is None and map_val:
                    for item in map_val.split(";"):
                        if "=" in item:
                            k, v = item.split("=", 1)
                            if k == locator and v.startswith("eq_"):
                                eq_id, anchor_kind = v, "tag"
                                break
            fe = FoundEquation(
                part=part_name, unit=unit, wrapper=wrap,
                kind="display" if unit.tag == m_("oMathPara") else "inline",
                para=para, shape=shape, shape_id=shape_id, shape_name=shape_name,
                locator=locator, eq_id=eq_id, anchor_kind=anchor_kind,
                xpath=xpath_of(unit), semantic_hash=O.semantic_hash(unit),
                format_hash=O.format_hash(unit), in_notes=("notesSlide" in part_name),
            )
            out.append(fe)
        return out

    def find_equations(self, *, include_layouts: bool = False) -> List[FoundEquation]:
        out: List[FoundEquation] = []
        for part in self.pptx_parts(include_layouts=include_layouts):
            out.extend(self._scan_part(part))
        return out

    def list_equations(self) -> List[FoundEquation]:
        return self.find_equations()

    def get_equation(self, eq_id: str) -> FoundEquation:
        for fe in self.find_equations(include_layouts=True):
            if fe.eq_id == eq_id:
                return fe
        raise KeyError(eq_id)

    def summary(self) -> List[dict]:
        res = []
        for fe in self.find_equations(include_layouts=True):
            rec = self.store.get(fe.eq_id) if fe.eq_id else None
            res.append({"id": fe.eq_id, "part": fe.part, "kind": fe.kind,
                        "shape_id": fe.shape_id, "locator": fe.locator,
                        "anchor": fe.anchor_kind, "latex": fe.latex,
                        "source": rec.source if rec else None,
                        "rev": rec.rev if rec else None})
        return res

    # -- building math XML for slides -------------------------------------
    def _math_wrapper(self, unit: etree._Element, alt_text: str,
                      *, bare: bool = False) -> etree._Element:
        """Wrap ``m:oMathPara``/``m:oMath`` in a14:m (optionally via MCE)."""
        a14m = etree.Element(A14_M, nsmap={"a14": A14, "m": M})
        a14m.append(unit)
        if bare:
            return a14m
        ac = etree.Element(clark(MC, "AlternateContent"), nsmap={"mc": MC, "a14": A14, "m": M})
        choice = etree.SubElement(ac, clark(MC, "Choice"))
        choice.set("Requires", "a14")
        choice.append(a14m)
        fb = etree.SubElement(ac, clark(MC, "Fallback"))
        r = etree.SubElement(fb, a_("r"))
        rpr = etree.SubElement(r, a_("rPr"))
        rpr.set("lang", "en-US")
        t = etree.SubElement(r, a_("t"))
        t.text = alt_text or "equation"
        return ac

    def _make_unit(self, *, latex: Optional[str], omml: Optional[etree._Element],
                   display: bool) -> etree._Element:
        if omml is None:
            if latex is None:
                raise ValueError("latex or omml required")
            return latex_to_omml(latex, display=display)
        el = copy.deepcopy(omml)
        if display:
            if el.tag == m_("oMathPara"):
                return el
            if el.tag == m_("oMath"):
                return O.o_math_para(el, jc="center")
            raise ValueError(el.tag)
        if el.tag == m_("oMathPara"):
            inner = el.find(m_("oMath"))
            if inner is None:
                raise ValueError("empty oMathPara")
            return copy.deepcopy(inner)
        if el.tag == m_("oMath"):
            return el
        raise ValueError(el.tag)

    def _next_shape_id(self, slide_part: str) -> int:
        root = self.pkg.root(slide_part)
        best = 1
        for el in root.iter():
            if isinstance(el.tag, str) and localname(el.tag) in ("cNvPr", "docPr"):
                try:
                    best = max(best, int(el.get("id", "0")))
                except ValueError:
                    pass
        return best + 1

    def _sp_tree(self, slide_part: str) -> etree._Element:
        root = self.pkg.root(slide_part)
        tree = root.find(".//" + p_("cSld") + "/" + p_("spTree"))
        if tree is None:
            tree = root.find(".//" + p_("spTree"))
        if tree is None:
            raise ValueError(f"no spTree in {slide_part}")
        return tree

    def _default_box(self, slide_part: str) -> Tuple[int, int, int, int]:
        """Place below existing shapes: (x, y, w, h) in EMU."""
        tree = self._sp_tree(slide_part)
        max_y = 0
        for off in tree.iter(a_("off")):
            try:
                max_y = max(max_y, int(off.get("y", "0")) + 400000)
            except ValueError:
                pass
        x = 914400  # 1 inch
        y = min(max_y + 200000, 6000000)
        w = 6 * 914400
        h = 914400
        return x, y, w, h

    def _ensure_body_ns(self, slide_part: str) -> None:
        self.ensure_ns(slide_part)

    def _add_picture_shape(self, slide_part: str, eq_id: str, x: int, y: int,
                           w: int, h: int, before_shape_id: Optional[str] = None) -> etree._Element:
        """Add a picture shape (PNG/SVG fallback) below the equation text box."""
        self.ensure_ns(slide_part)
        rec = self.store.get(eq_id)
        assets = rec.assets if rec else {}
        if not assets.get("rel_png"):
            raise ValueError("no png asset")
        tree = self._sp_tree(slide_part)
        pic_shape = etree.Element(p_("pic"))
        nv = etree.SubElement(pic_shape, p_("nvPicPr"))
        cnv = etree.SubElement(nv, p_("cNvPr"))
        cnv.set("id", str(self._next_shape_id(slide_part)))
        cnv.set("name", f"Equation image {eq_id}")
        cnv.set("descr", O.linear_text(self.get_equation(eq_id).unit))
        cnp = etree.SubElement(nv, p_("cNvPicPr"))
        etree.SubElement(cnp, a_("picLocks")).set("noChangeAspect", "1")
        etree.SubElement(nv, p_("nvPr"))
        sppr = etree.SubElement(pic_shape, p_("spPr"))
        xfrm = etree.SubElement(sppr, a_("xfrm"))
        off = etree.SubElement(xfrm, a_("off")); off.set("x", str(x)); off.set("y", str(y))
        ext = etree.SubElement(xfrm, a_("ext")); ext.set("cx", str(w)); ext.set("cy", str(h))
        geom = etree.SubElement(sppr, a_("prstGeom")); geom.set("prst", "rect")
        etree.SubElement(geom, a_("avLst"))
        bf = etree.SubElement(pic_shape, p_("blipFill"))
        blip = etree.SubElement(bf, a_("blip"))
        blip.set(r_("embed"), assets["rel_png"])
        if assets.get("rel_svg"):
            extlst = etree.SubElement(blip, a_("extLst"))
            ext_el = etree.SubElement(extlst, a_("ext"))
            ext_el.set("uri", "{96DAC541-7B7A-43D3-8B79-37D633B846F1}")
            svg_blip = etree.SubElement(ext_el, clark(ns.ASVG, "svgBlip"))
            svg_blip.set(r_("embed"), assets["rel_svg"])
        stretch = etree.SubElement(bf, a_("stretch"))
        etree.SubElement(stretch, a_("fillRect"))
        # place picture below (before) the equation text box in z-order
        insert_at = None
        if before_shape_id is not None:
            for sp in tree.findall(p_("sp")):
                cnv = self._c_nvpr(sp)
                if cnv is not None and cnv.get("id") == before_shape_id:
                    insert_at = list(tree).index(sp)
                    break
        if insert_at is not None:
            tree.insert(insert_at, pic_shape)
        else:
            ext_el2 = tree.find(p_("extLst"))
            if ext_el2 is not None:
                tree.insert(list(tree).index(ext_el2), pic_shape)
            else:
                tree.append(pic_shape)
        return pic_shape

    # -- insertion ---------------------------------------------------------
    def insert_display_equation(self, slide_part: str, *,
                                latex: Optional[str] = None,
                                omml: Optional[etree._Element] = None,
                                record: Optional[EquationRecord] = None,
                                x: Optional[int] = None, y: Optional[int] = None,
                                w: Optional[int] = None, h: Optional[int] = None,
                                bare_a14: bool = False,
                                numbered: bool = False,
                                number_template: str = "({n})",
                                fallback_png: Optional[bytes] = None,
                                fallback_svg: Optional[bytes] = None,
                                render_fallback: bool = False,
                                picture_shape: bool = False,
                                fontsize: float = 24.0,
                                color: str = "black") -> EquationRecord:
        if not self.pkg.has(slide_part):
            raise KeyError(slide_part)
        self.ensure_ns(slide_part)
        unit = self._make_unit(latex=latex, omml=omml, display=True)
        O.ensure_pptx_runs(unit, font_size_pt=fontsize)
        eq_id = record.id if record is not None else new_equation_id()
        rec = record or EquationRecord(id=eq_id, kind="display", latex=latex)
        rec.id = eq_id
        rec.kind = "display"
        rec.latex = latex if latex is not None else O.omml_to_latex(unit)
        rec.semantic_hash = O.semantic_hash(unit)
        rec.format_hash = O.format_hash(unit)
        want_fallback = (fallback_png is not None or fallback_svg is not None or render_fallback)
        size_given = w is not None and h is not None
        if x is None or y is None or w is None or h is None:
            dx, dy, dw, dh = self._default_box(slide_part)
            x = dx if x is None else x
            y = dy if y is None else y
            w = dw if w is None else w
            h = dh if h is None else h
        png = fallback_png
        svg = fallback_svg
        rendered = None
        if want_fallback:
            if render_fallback or (png is None and svg is None):
                rendered = render_png(rec.latex or "", fontsize=fontsize, color=color)
                png = png or rendered.data
                if render_fallback and svg is None:
                    svg = render_svg(rec.latex or "", fontsize=fontsize, color=color).data
            if not size_given and rendered is not None and rendered.width_emu > 0 and rendered.height_emu > 0:
                w, h = rendered.width_emu, rendered.height_emu
        shape_id = self._next_shape_id(slide_part)
        sp = etree.Element(p_("sp"))
        nv = etree.SubElement(sp, p_("nvSpPr"))
        cnv = etree.SubElement(nv, p_("cNvPr"))
        cnv.set("id", str(shape_id))
        cnv.set("name", f"Equation {eq_id}")
        cnv.set("descr", f"Equation {O.linear_text(unit)}"[:255])
        cnp = etree.SubElement(nv, p_("cNvSpPr"))
        cnp.set("txBox", "1")
        etree.SubElement(nv, p_("nvPr"))
        sppr = etree.SubElement(sp, p_("spPr"))
        xfrm = etree.SubElement(sppr, a_("xfrm"))
        off = etree.SubElement(xfrm, a_("off")); off.set("x", str(int(x))); off.set("y", str(int(y)))
        ext = etree.SubElement(xfrm, a_("ext")); ext.set("cx", str(int(w))); ext.set("cy", str(int(h)))
        geom = etree.SubElement(sppr, a_("prstGeom")); geom.set("prst", "rect")
        etree.SubElement(geom, a_("avLst"))
        etree.SubElement(sppr, a_("noFill"))
        tx = etree.SubElement(sp, p_("txBody"))
        bodypr = etree.SubElement(tx, a_("bodyPr"))
        for k, v in (("wrap", "square"), ("lIns", "0"), ("tIns", "0"), ("rIns", "0"), ("bIns", "0"), ("anchor", "ctr")):
            bodypr.set(k, v)
        etree.SubElement(bodypr, a_("spAutoFit"))
        etree.SubElement(tx, a_("lstStyle"))
        para = etree.SubElement(tx, a_("p"))
        ppr = etree.SubElement(para, a_("pPr"))
        ppr.set("algn", "ctr")
        wrapper = self._math_wrapper(unit, f"Equation: {O.linear_text(unit)}", bare=True)
        para.append(wrapper)
        if numbered:
            r = etree.SubElement(para, a_("r"))
            t = etree.SubElement(r, a_("t"))
            t.text = "  " + number_template.format(n="1")
            rec.numbering = {"enabled": True, "value": 1, "number": "1",
                             "display": number_template.format(n="1"),
                             "run_index": 1}
        tree = self._sp_tree(slide_part)
        ext_lst = tree.find(p_("extLst"))
        if ext_lst is not None:
            tree.insert(list(tree).index(ext_lst), sp)
        else:
            tree.append(sp)
        locator = self._locator_for_unit(slide_part, unit)
        rec.anchor = {"part": slide_part, "type": "mce" if want_fallback else "a14",
                      "shape_id": str(shape_id), "locator": locator,
                      "tag": TAG_EQ}
        self.store.upsert(rec)
        # native tags on the shape: single id + compact map
        self.set_shape_tags(slide_part, sp, {TAG_EQ: eq_id,
                                             TAG_MAP: f"{locator}={eq_id}"})
        if want_fallback:
            self.attach_fallback(eq_id, png=png, svg=svg, width_emu=int(w),
                                 height_emu=int(h))
            fb = self._fallback_picture_shape(slide_part, eq_id, shape_id,
                                              int(x), int(y), int(w), int(h))
            ac = etree.Element(clark(MC, "AlternateContent"),
                               nsmap={"mc": MC, "a14": A14, "m": M})
            choice = etree.SubElement(ac, clark(MC, "Choice"))
            choice.set("Requires", "a14")
            parent = sp.getparent()
            idx = list(parent).index(sp)
            parent.remove(sp)
            choice.append(sp)
            fallback = etree.SubElement(ac, clark(MC, "Fallback"))
            fallback.append(fb)
            parent.insert(idx, ac)
            locator = self._locator_for_unit(slide_part, unit)
            rec.anchor["locator"] = locator
            self.set_shape_tags(slide_part, sp, {TAG_EQ: eq_id,
                                                 TAG_MAP: f"{locator}={eq_id}"})
        if numbered:
            self.renumber_slides(number_template=number_template)
        self.store.save()
        return self.store.get(eq_id) or rec

    def _fallback_picture_shape(self, slide_part: str, eq_id: str, shape_id: int,
                                x: int, y: int, w: int, h: int) -> etree._Element:
        """Picture shape used in mc:Fallback for readers without a14:m math."""
        rec = self.store.get(eq_id)
        assets = rec.assets if rec else {}
        if not assets.get("rel_png"):
            raise ValueError("no png asset")
        fe = self.get_equation(eq_id)
        alt = O.linear_text(fe.unit) or f"Equation {eq_id}"
        pic_shape = etree.Element(p_("pic"))
        nv = etree.SubElement(pic_shape, p_("nvPicPr"))
        cnv = etree.SubElement(nv, p_("cNvPr"))
        cnv.set("id", str(shape_id))
        cnv.set("name", f"Equation image {eq_id}")
        cnv.set("descr", alt[:255])
        cnp = etree.SubElement(nv, p_("cNvPicPr"))
        etree.SubElement(cnp, a_("picLocks")).set("noChangeAspect", "1")
        etree.SubElement(nv, p_("nvPr"))
        sppr = etree.SubElement(pic_shape, p_("spPr"))
        xfrm = etree.SubElement(sppr, a_("xfrm"))
        off = etree.SubElement(xfrm, a_("off")); off.set("x", str(int(x))); off.set("y", str(int(y)))
        ext = etree.SubElement(xfrm, a_("ext")); ext.set("cx", str(int(w))); ext.set("cy", str(int(h)))
        geom = etree.SubElement(sppr, a_("prstGeom")); geom.set("prst", "rect")
        etree.SubElement(geom, a_("avLst"))
        bf = etree.SubElement(pic_shape, p_("blipFill"))
        blip = etree.SubElement(bf, a_("blip"))
        blip.set(r_("embed"), assets["rel_png"])
        if assets.get("rel_svg"):
            extlst = etree.SubElement(blip, a_("extLst"))
            ext_el = etree.SubElement(extlst, a_("ext"))
            ext_el.set("uri", "{96DAC541-7B7A-43D3-8B79-37D633B846F1}")
            svg_blip = etree.SubElement(ext_el, clark(ns.ASVG, "svgBlip"))
            svg_blip.set(r_("embed"), assets["rel_svg"])
        stretch = etree.SubElement(bf, a_("stretch"))
        etree.SubElement(stretch, a_("fillRect"))
        return pic_shape

    def _locator_for_unit(self, slide_part: str, unit: etree._Element) -> str:
        root = self.pkg.root(slide_part)
        # find the para containing unit
        para = unit.getparent()
        while para is not None and para.tag != a_("p"):
            para = para.getparent()
        if para is None:
            return ""
        parent = para.getparent()
        paras = [c for c in parent if c.tag == a_("p")] if parent is not None else []
        p_idx = paras.index(para) if para in paras else 0
        # math index by scanning this paragraph MCE-aware
        mi = 0
        found = False

        def walk(el):
            nonlocal mi, found
            for ch in iter_mce_children(el):
                if found:
                    return
                if ch.tag == A14_M:
                    for sub in ch:
                        if isinstance(sub.tag, str) and sub.tag in (m_("oMathPara"), m_("oMath")):
                            if sub is unit:
                                found = True
                                return
                            mi += 1
                    continue
                if ch.tag in (m_("oMathPara"), m_("oMath")):
                    if ch is unit:
                        found = True
                        return
                    mi += 1
                    continue
                walk(ch)

        walk(para)
        shape = para
        while shape is not None and not (isinstance(shape.tag, str) and localname(shape.tag) in
                                         ("sp", "graphicFrame", "pic", "grpSp", "cxnSp")):
            shape = shape.getparent()
        shape_id = None
        if shape is not None:
            cnv = self._c_nvpr(shape)
            shape_id = cnv.get("id") if cnv is not None else None
        cell = ""
        if shape is not None and localname(shape.tag) == "graphicFrame":
            tc = unit.getparent()
            while tc is not None and tc.tag != a_("tc"):
                tc = tc.getparent()
            tbl = tc.getparent() if tc is not None else None
            while tbl is not None and tbl.tag != a_("tbl"):
                tbl = tbl.getparent()
            if tc is not None and tbl is not None:
                tr = tc.getparent()
                cell = f":r{list(tbl).index(tr)}c{list(tr).index(tc)}"
        return f"s{shape_id}{cell}:p{p_idx}:m{mi}"

    def append_inline_equation(self, slide_part: str, para: etree._Element,
                               *, latex: Optional[str] = None,
                               omml: Optional[etree._Element] = None,
                               record: Optional[EquationRecord] = None,
                               bare_a14: bool = False) -> EquationRecord:
        self.ensure_ns(slide_part)
        unit = self._make_unit(latex=latex, omml=omml, display=False)
        O.ensure_pptx_runs(unit)
        eq_id = record.id if record is not None else new_equation_id()
        rec = record or EquationRecord(id=eq_id, kind="inline", latex=latex)
        rec.id = eq_id
        rec.kind = "inline"
        rec.latex = latex if latex is not None else O.omml_to_latex(unit)
        rec.semantic_hash = O.semantic_hash(unit)
        rec.format_hash = O.format_hash(unit)
        wrapper = self._math_wrapper(unit, f"Equation: {O.linear_text(unit)}", bare=bare_a14)
        para.append(wrapper)
        locator = self._locator_for_unit(slide_part, unit)
        # find shape and update tags
        shape = para
        while shape is not None and not (isinstance(shape.tag, str) and localname(shape.tag) in
                                         ("sp", "graphicFrame", "pic", "grpSp", "cxnSp")):
            shape = shape.getparent()
        shape_id = None
        if shape is not None:
            cnv = self._c_nvpr(shape)
            shape_id = cnv.get("id") if cnv is not None else None
            tags = self.shape_tags(slide_part, shape)
            updates: Dict[str, Optional[str]] = {}
            mp = tags.get(TAG_MAP, "")
            items = [it for it in mp.split(";") if it]
            items = [it for it in items if it.split("=", 1)[0] != locator]
            items.append(f"{locator}={eq_id}")
            updates[TAG_MAP] = ";".join(items)
            if not tags.get(TAG_EQ):
                updates[TAG_EQ] = eq_id
            self.set_shape_tags(slide_part, shape, updates)
        rec.anchor = {"part": slide_part, "type": "a14" if bare_a14 else "mce",
                      "shape_id": str(shape_id), "locator": locator, "tag": TAG_MAP}
        self.store.upsert(rec)
        self.store.save()
        return rec

    # -- replacement / deletion -------------------------------------------
    def replace_equation(self, eq_id: str, *, latex: Optional[str] = None,
                         omml: Optional[etree._Element] = None) -> EquationRecord:
        fe = self.get_equation(eq_id)
        rec = self.store.get(eq_id) or EquationRecord(id=eq_id, kind=fe.kind)
        display = fe.kind == "display"
        new_unit = self._make_unit(latex=latex, omml=omml, display=display)
        old = fe.unit
        parent = old.getparent()
        assert parent is not None
        if parent.tag == A14_M:
            parent.remove(old)
            parent.insert(0, new_unit)
        elif old.tag == m_("oMathPara"):
            parent.replace(old, new_unit)
        else:
            parent.replace(old, new_unit)
        rec.latex = latex if latex is not None else O.omml_to_latex(new_unit)
        rec.semantic_hash = O.semantic_hash(new_unit)
        rec.format_hash = O.format_hash(new_unit)
        rec.touch(source="editor")
        rec.anchor["xpath"] = xpath_of(new_unit)
        self.store.upsert(rec)
        self.store.save()
        return rec

    def delete_equation(self, eq_id: str, *, remove_empty_shape: bool = True) -> bool:
        fe = self.get_equation(eq_id)
        unit = fe.unit
        # topmost removable wrapper inside a:p
        node: etree._Element = unit
        cur = unit.getparent()
        while cur is not None and cur.tag != a_("p"):
            node = cur
            cur = cur.getparent()
        parent = node.getparent()
        if parent is not None:
            parent.remove(node)
        # clean tags
        if fe.shape is not None:
            tags = self.shape_tags(fe.part, fe.shape)
            mp = tags.get(TAG_MAP, "")
            items = [it for it in mp.split(";") if it and it.split("=", 1)[0] != fe.locator]
            updates: Dict[str, Optional[str]] = {TAG_MAP: ";".join(items) or None}
            dedicated = tags.get(TAG_EQ) == eq_id and not items
            if tags.get(TAG_EQ) == eq_id:
                updates[TAG_EQ] = None
            self.set_shape_tags(fe.part, fe.shape, updates)
            if dedicated and remove_empty_shape and fe.shape.getparent() is not None:
                fe.shape.getparent().remove(fe.shape)
            elif remove_empty_shape and fe.shape is not None and localname(fe.shape.tag) == "sp":
                # remove shape if its text body has no runs/math left
                tx = fe.shape.find(p_("txBody"))
                has_content = False
                if tx is not None:
                    for p in tx.findall(a_("p")):
                        if p.findall(a_("r")) or p.findall(a_("br")) or p.findall(a_("fld")):
                            has_content = True
                        for ch in p:
                            if isinstance(ch.tag, str) and localname(ch.tag) in ("m", "oMath", "oMathPara"):
                                has_content = True
                if not has_content and fe.shape.getparent() is not None:
                    fe.shape.getparent().remove(fe.shape)
        self.store.remove(eq_id)
        self.store.save()
        return True

    # -- numbering / cross references (slide-local, static text) ------------
    def renumber_slides(self, *, number_template: str = "({n})",
                        config: Optional[num.NumberingConfig] = None) -> dict:
        template = config.template if config else number_template
        counter = 0
        numbers = []
        slide_order = {p: i for i, p in enumerate(slide_parts_in_order(self.pkg))}
        eqs = [fe for fe in self.find_equations(include_layouts=False)]
        eqs.sort(key=lambda fe: (slide_order.get(fe.part, 9999), fe.locator))
        for fe in eqs:
            rec = self.store.get(fe.eq_id) if fe.eq_id else None
            if rec is None or not (rec.numbering and rec.numbering.get("enabled")):
                continue
            counter += 1
            display = template.format(n=str(counter), counter=counter, chapter="")
            rec.numbering.update({"value": counter, "number": str(counter), "display": display})
            # update the trailing number run in the paragraph
            p = fe.para
            if p is not None:
                runs = p.findall(a_("r"))
                txt = "  " + display
                target = None
                for r in reversed(runs):
                    t = r.find(a_("t"))
                    if t is not None and t.text and re.fullmatch(r"\s*\(?[\d.\-]+\)?\s*", t.text):
                        target = r
                        break
                if target is not None:
                    tt = target.find(a_("t"))
                    tt.text = txt
                else:
                    r = etree.SubElement(p, a_("r"))
                    t = etree.SubElement(r, a_("t"))
                    t.text = txt
            rec.touch(source="editor")
            numbers.append({"eq_id": fe.eq_id, "part": fe.part, "value": counter,
                            "display": display})
        # static cross-references recorded in sidecar
        refs = self.store.config.get("pptx_refs", [])
        updated_refs = 0
        by_id = {n["eq_id"]: n for n in numbers}
        for ref in refs:
            target = by_id.get(ref.get("eq_id"))
            if not target:
                continue
            part = ref.get("part")
            if not part or not self.pkg.has(part):
                continue
            root = self.pkg.root(part)
            shape_id = ref.get("shape_id")
            for sp in root.iter(p_("sp")):
                cnv = self._c_nvpr(sp)
                if cnv is not None and cnv.get("id") == shape_id:
                    tx = sp.find(p_("txBody"))
                    if tx is None:
                        break
                    paras = tx.findall(a_("p"))
                    pi = ref.get("p_index", 0)
                    if 0 <= pi < len(paras):
                        runs = paras[pi].findall(a_("r"))
                        ri = ref.get("run_index", 0)
                        if 0 <= ri < len(runs):
                            t = runs[ri].find(a_("t"))
                            if t is not None:
                                t.text = f"{ref.get('prefix', '')}{target['display']}{ref.get('suffix', '')}"
                                updated_refs += 1
                    break
        self.store.save()
        return {"numbers": numbers, "refs_updated": updated_refs}

    def add_cross_reference(self, slide_part: str, para: etree._Element,
                            eq_id: str, *, prefix: str = "Eq. (",
                            suffix: str = ")") -> dict:
        rec = self.store.get(eq_id)
        display = "?"
        if rec and rec.numbering:
            display = rec.numbering.get("display", "?")
        r = etree.SubElement(para, a_("r"))
        t = etree.SubElement(r, a_("t"))
        t.text = f"{prefix}{display}{suffix}"
        # record locator for batch updates
        shape = para
        while shape is not None and not (isinstance(shape.tag, str) and localname(shape.tag) in ("sp", "graphicFrame")):
            shape = shape.getparent()
        shape_id = None
        p_index = 0
        run_index = 0
        if shape is not None:
            cnv = self._c_nvpr(shape)
            shape_id = cnv.get("id") if cnv is not None else None
            tx = shape.find(p_("txBody"))
            if tx is not None:
                paras = tx.findall(a_("p"))
                p_index = paras.index(para) if para in paras else 0
                run_index = len(para.findall(a_("r"))) - 1
        refs = self.store.config.setdefault("pptx_refs", [])
        refs.append({"part": slide_part, "shape_id": shape_id, "p_index": p_index,
                     "run_index": run_index, "eq_id": eq_id, "prefix": prefix,
                     "suffix": suffix})
        self.store.save()
        return {"display": display, "shape_id": shape_id, "p_index": p_index,
                "run_index": run_index}

    # -- fallback assets ---------------------------------------------------
    def attach_fallback(self, eq_id: str, *, png: Optional[bytes] = None,
                        svg: Optional[bytes] = None,
                        width_emu: Optional[int] = None,
                        height_emu: Optional[int] = None) -> dict:
        fe = self.get_equation(eq_id)
        rec = self.store.get(eq_id) or EquationRecord(id=eq_id, kind=fe.kind)
        part = fe.part
        ct = self.pkg.content_types()
        rels = self.pkg.rels(part)
        assets = dict(rec.assets or {})
        core = eq_id.replace("eq_", "")
        if width_emu is None:
            width_emu = assets.get("width_emu") or 1000000
        if height_emu is None:
            height_emu = assets.get("height_emu") or 300000
        if png is not None:
            pname = f"ppt/media/myeq_{core}.png"
            self.pkg.write_bytes(pname, png)
            ct.ensure_default("png", ns.CT_PNG)
            assets.update({"png": pname, "rel_png": rels.ensure_part_rel(ns.RT_IMAGE, pname)})
        if svg is not None:
            sname = f"ppt/media/myeq_{core}.svg"
            self.pkg.write_bytes(sname, svg)
            ct.ensure_default("svg", ns.CT_SVG)
            assets.update({"svg": sname, "rel_svg": rels.ensure_part_rel(ns.RT_IMAGE, sname)})
        assets.update({"width_emu": int(width_emu), "height_emu": int(height_emu), "part": part})
        rec.assets = assets
        self.store.upsert(rec)
        self.store.save()
        return assets

    # -- batch formatting --------------------------------------------------
    def format_all(self, *, size_pt: Optional[float] = None,
                   color: Optional[str] = None, font: Optional[str] = None,
                   bold: Optional[bool] = None, italic: Optional[bool] = None) -> dict:
        equations = 0
        runs = 0
        for fe in self.find_equations(include_layouts=True):
            O.apply_format_pptx(fe.unit, size_pt=size_pt, color=color, font=font,
                                bold=bold, italic=italic)
            equations += 1
            runs += len(list(fe.unit.iter(m_("r"))))
            rec = self.store.get(fe.eq_id) if fe.eq_id else None
            if rec is not None:
                if size_pt is not None:
                    rec.style["size_pt"] = size_pt
                if color is not None:
                    rec.style["color"] = color
                if font is not None:
                    rec.style["font"] = font
                rec.format_hash = O.format_hash(fe.unit)
                rec.touch(source="editor")
        self.store.save()
        return {"equations": equations, "runs": runs}

    # -- reconcile ---------------------------------------------------------
    def reconcile(self) -> dict:
        found = self.find_equations(include_layouts=True)
        report = {"clean": [], "external_edit": [], "adopted": [], "new": [],
                  "duplicate_reanchored": [], "missing": []}
        seen = set()
        by_locator: Dict[Tuple[str, str], EquationRecord] = {}
        for rec in self.store.all():
            a = rec.anchor or {}
            if a.get("part") and a.get("locator"):
                by_locator[(a["part"], a["locator"])] = rec
        unmatched = {r.id: r for r in self.store.all()}
        for fe in found:
            eq_id = fe.eq_id
            rec = self.store.get(eq_id) if eq_id else None
            if rec is None and (fe.part, fe.locator) in by_locator:
                cand = by_locator[(fe.part, fe.locator)]
                if cand.id not in seen:
                    rec = cand
                    eq_id = cand.id
            if rec is not None:
                if rec.id in seen:
                    new_id = new_equation_id()
                    self._retag(fe, new_id)
                    nr = EquationRecord.from_dict(rec.to_dict())
                    nr.id = new_id
                    nr.anchor = dict(nr.anchor or {})
                    nr.anchor.update({"part": fe.part, "shape_id": fe.shape_id,
                                      "locator": fe.locator})
                    nr.semantic_hash = fe.semantic_hash
                    nr.format_hash = fe.format_hash
                    nr.rev = 1
                    self.store.upsert(nr)
                    report["duplicate_reanchored"].append({"old_id": rec.id, "new_id": new_id})
                    seen.add(new_id)
                    continue
                seen.add(rec.id)
                unmatched.pop(rec.id, None)
                if rec.semantic_hash and rec.semantic_hash != fe.semantic_hash:
                    rec.ast = {"type": "omml-import",
                               "omml": etree.tostring(fe.unit, encoding="unicode"),
                               "latex": fe.latex, "linear": fe.linear}
                    rec.latex = fe.latex
                    rec.semantic_hash = fe.semantic_hash
                    rec.format_hash = fe.format_hash
                    rec.source = "pptx"
                    rec.touch(source="pptx")
                    report["external_edit"].append({"id": rec.id, "part": fe.part,
                                                    "latex": fe.latex})
                else:
                    report["clean"].append(rec.id)
                rec.anchor.update({"part": fe.part, "shape_id": fe.shape_id,
                                   "locator": fe.locator})
                self._sync_tag(fe, rec.id)
            else:
                # match by semantic hash
                match = None
                for rid, r in list(unmatched.items()):
                    if r.semantic_hash == fe.semantic_hash:
                        match = r
                        break
                if match is not None:
                    unmatched.pop(match.id, None)
                    seen.add(match.id)
                    match.anchor.update({"part": fe.part, "shape_id": fe.shape_id,
                                         "locator": fe.locator})
                    self._sync_tag(fe, match.id)
                    report["adopted"].append(match.id)
                else:
                    new_id = eq_id if eq_id else new_equation_id()
                    self._sync_tag(fe, new_id)
                    rec = EquationRecord(
                        id=new_id, kind=fe.kind, latex=fe.latex,
                        ast={"type": "omml-import",
                             "omml": etree.tostring(fe.unit, encoding="unicode"),
                             "latex": fe.latex, "linear": fe.linear},
                        semantic_hash=fe.semantic_hash, format_hash=fe.format_hash,
                        source="orphan",
                        anchor={"part": fe.part, "shape_id": fe.shape_id,
                                "locator": fe.locator, "tag": TAG_EQ},
                    )
                    self.store.upsert(rec)
                    report["new"].append(new_id)
        report["missing"] = list(unmatched.keys())
        self.store.save()
        return report

    def _retag(self, fe: FoundEquation, new_id: str) -> None:
        if fe.shape is not None:
            self._detach_shared_tags(fe.part, fe.shape)
            tags = self.shape_tags(fe.part, fe.shape)
            updates: Dict[str, Optional[str]] = {}
            if tags.get(TAG_EQ) == fe.eq_id:
                updates[TAG_EQ] = new_id
            mp = tags.get(TAG_MAP, "")
            items = []
            for it in mp.split(";"):
                if not it:
                    continue
                k, _, v = it.partition("=")
                items.append(f"{k}={new_id}" if k == fe.locator else it)
            if fe.locator and not any(it.startswith(fe.locator + "=") for it in items):
                items.append(f"{fe.locator}={new_id}")
            updates[TAG_MAP] = ";".join(items) or None
            self.set_shape_tags(fe.part, fe.shape, updates)
        fe.eq_id = new_id

    def _sync_tag(self, fe: FoundEquation, eq_id: str) -> None:
        """Make the shape's tags point at ``eq_id`` for this locator."""
        if fe.shape is None:
            return
        tags = self.shape_tags(fe.part, fe.shape)
        updates: Dict[str, Optional[str]] = {}
        mp = tags.get(TAG_MAP, "")
        items = [it for it in mp.split(";") if it]
        items = [it for it in items if it.split("=", 1)[0] != fe.locator]
        items.append(f"{fe.locator}={eq_id}")
        updates[TAG_MAP] = ";".join(items)
        if not tags.get(TAG_EQ):
            updates[TAG_EQ] = eq_id
        self.set_shape_tags(fe.part, fe.shape, updates)

    # -- misc --------------------------------------------------------------
    def validate(self) -> dict:
        res = self.pkg.validate()
        try:
            ids = {fe.eq_id for fe in self.find_equations(include_layouts=True) if fe.eq_id}
        except Exception as exc:  # noqa: BLE001
            res["errors"].append(f"equation scan failed: {exc}")
            ids = set()
        for rec in self.store.all():
            if rec.id not in ids:
                res["warnings"].append(f"sidecar record {rec.id} has no equation in package")
        return res

    def save(self, path: Optional[str] = None) -> bytes:
        self.store.save()
        return self.pkg.save(path)
