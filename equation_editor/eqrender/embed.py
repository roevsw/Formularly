"""OOXML packaging for equations: native OMML + SVG/PNG fallback pictures.

Two writers are provided:

* :class:`DocxEquationEmbedder` - edits a real ``.docx`` zip in place (read,
  mutate XML/rels/content-types/media, write).
* :class:`PptxEquationEmbedder` - edits a real ``.pptx`` zip and inserts a
  PowerPoint equation shape (``a14:m`` / ``m:oMathPara``) wrapped in
  ``mc:AlternateContent`` with a picture fallback, matching the structure
  documented in [MS-ODRAWXML] 3.5 and used by PowerPoint itself.

Three persistence modes are supported for each format:

``native``           OMML only (editable in Word/PowerPoint; no fallback)
``native_fallback``  OMML in ``mc:Choice`` + SVG/PNG picture in ``mc:Fallback``
``picture``          SVG/PNG picture only (for consumers with no OMML support)

The native payload is *never* discarded by the fallback modes, which is what
makes the insert -> save -> reopen -> edit-in-place loop lossless.  Equation
identity / customXml persistence is orthogonal (see the container-library
direction); this module only writes the rendering/fallback graphics and the
relationship/content-type wiring they need.
"""
from __future__ import annotations

import hashlib
import io
import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from lxml import etree

from . import mathml as _M
from .render import RenderedEquation, render_omml

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A14 = "http://schemas.microsoft.com/office/drawing/2010/main"
ASVG = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
OFFICE_DOC_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
IMAGE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
SLIDE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
SVG_BLIP_URI = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"


def q(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


def _parse(xml: bytes | str, recover: bool = False):
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True, recover=recover)
    if isinstance(xml, str):
        xml = xml.encode("utf-8")
    return etree.fromstring(xml, parser=parser)


def _sub(parent, ns: str, tag: str, **attrs):
    e = etree.SubElement(parent, q(ns, tag))
    for k, v in attrs.items():
        e.set(k, str(v))
    return e


# ---------------------------------------------------------------------------
# OMML normalisation helpers
# ---------------------------------------------------------------------------
def normalize_omml(omml, display: bool = True, pptx: bool = False, font_size_pt: float = 12.0):
    """Return an lxml element ``m:oMath`` / ``m:oMathPara`` for the payload."""
    el = _parse(omml) if not hasattr(omml, "tag") else omml
    # unwrap AlternateContent / foreign wrappers if handed a full fragment
    from .omml import _extract_math, _ln
    if _ln(el.tag) not in ("oMath", "oMathPara"):
        found = _extract_math(el)
        if found is not None:
            el = found
    el = etree.fromstring(etree.tostring(el))  # copy
    if _ln(el.tag) == "oMathPara":
        inner = el.find(q(M, "oMath"))
        if inner is None:
            inner = etree.Element(q(M, "oMath"))
            for c in list(el):
                if _ln(c.tag) not in ("oMathParaPr",):
                    el.remove(c)
                    inner.append(c)
            el.append(inner)
        if not display:
            el = inner
        else:
            ppr = el.find(q(M, "oMathParaPr"))
            if ppr is None:
                ppr = etree.Element(q(M, "oMathParaPr"))
                el.insert(0, ppr)
            if ppr.find(q(M, "jc")) is None:
                jc = etree.SubElement(ppr, q(M, "jc"))
                jc.set(q(M, "val"), "center")
    else:
        if display:
            para = etree.Element(q(M, "oMathPara"))
            ppr = etree.SubElement(para, q(M, "oMathParaPr"))
            jc = etree.SubElement(ppr, q(M, "jc"))
            jc.set(q(M, "val"), "center")
            para.append(el)
            el = para
    if pptx:
        _pptxify_runs(el, font_size_pt)
    # make sure the math namespace is declared with the conventional prefix
    el = _ensure_ns(el, "m", M)
    return el


def _pptxify_runs(root, font_size_pt: float) -> None:
    """PowerPoint writes a:rPr (not w:rPr) inside m:r; mirror that."""
    for r in root.iter(q(M, "r")):
        # drop Word-only run props if present
        for wr in list(r.findall(q(W, "rPr"))):
            r.remove(wr)
        for old in list(r.findall(q(A, "rPr"))):
            r.remove(old)
        arpr = etree.Element(q(A, "rPr"))
        arpr.set("lang", "en-US")
        arpr.set("sz", str(int(round(font_size_pt * 100))))
        arpr.set("dirty", "0")
        solid = etree.SubElement(arpr, q(A, "solidFill"))
        clr = etree.SubElement(solid, q(A, "srgbClr"))
        clr.set("val", "000000")
        latin = etree.SubElement(arpr, q(A, "latin"))
        latin.set("typeface", "Cambria Math")
        # insert after m:rPr if present, else first
        rpr = r.find(q(M, "rPr"))
        idx = 1 if rpr is not None else 0
        r.insert(idx, arpr)


def _ensure_ns(el, prefix: str, ns: str):
    """Ensure ``el`` has a namespace declaration for prefix -> ns.

    Returns the (possibly newly created) element; lxml cannot add a namespace
    declaration to an existing element in place.
    """
    cur = el
    while cur is not None:
        if cur.nsmap.get(prefix) == ns:
            return el
        cur = cur.getparent()
    clean = {k: v for k, v in (el.nsmap or {}).items() if v != ns}
    clean[prefix] = ns
    new = etree.Element(el.tag, nsmap=clean)
    new.attrib.update(el.attrib)
    new.text = el.text
    new.tail = el.tail
    for c in list(el):
        el.remove(c)
        new.append(c)
    parent = el.getparent()
    if parent is not None:
        parent.replace(el, new)
    return new


# ---------------------------------------------------------------------------
# Generic OPC helpers
# ---------------------------------------------------------------------------
class _OpcPackage:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        with zipfile.ZipFile(self.path) as z:
            self.parts: dict[str, bytes] = {n: z.read(n) for n in z.namelist()}
        self._zip_order = list(self.parts.keys())
        self._rels_cache: dict[str, etree._Element] = {}
        self._ct: Optional[etree._Element] = None
        self._modified: set[str] = set()

    # -- xml parts ---------------------------------------------------------
    def xml(self, name: str, create: bool = False) -> Optional[etree._Element]:
        if name not in self.parts:
            if not create:
                return None
            self.parts[name] = b""
        return _parse(self.parts[name])

    def put_xml(self, name: str, root) -> None:
        self.parts[name] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        self._modified.add(name)

    def put_bytes(self, name: str, data: bytes) -> None:
        self.parts[name] = data
        self._modified.add(name)

    # -- relationships -----------------------------------------------------
    def rels_path_for(self, part: str) -> str:
        d, b = posixpath.split(part)
        return posixpath.join(d, "_rels", b + ".rels")

    def get_rels(self, part: str) -> etree._Element:
        rp = self.rels_path_for(part)
        if rp not in self._rels_cache:
            if rp in self.parts:
                self._rels_cache[rp] = _parse(self.parts[rp])
            else:
                root = etree.Element(q(PKG_REL, "Relationships"), nsmap={None: PKG_REL})
                self._rels_cache[rp] = root
        return self._rels_cache[rp]

    def add_rel(self, part: str, rel_type: str, target: str) -> str:
        root = self.get_rels(part)
        for rel in root:
            if rel.get("Type") == rel_type and rel.get("Target") == target:
                return rel.get("Id")
        used = set()
        for rel in root:
            m = re.fullmatch(r"rId(\d+)", rel.get("Id") or "")
            if m:
                used.add(int(m.group(1)))
        n = 1
        while n in used:
            n += 1
        rid = f"rId{n}"
        rel = etree.SubElement(root, q(PKG_REL, "Relationship"))
        rel.set("Id", rid)
        rel.set("Type", rel_type)
        rel.set("Target", target)
        self._rels_cache[self.rels_path_for(part)] = root
        return rid

    def find_rel_target(self, part: str, rel_type_suffix: str) -> Optional[str]:
        root = self.get_rels(part)
        for rel in root:
            if (rel.get("Type") or "").endswith(rel_type_suffix):
                return rel.get("Target")
        return None

    def flush_rels(self) -> None:
        for rp, root in self._rels_cache.items():
            self.put_xml(rp, root)

    # -- content types -----------------------------------------------------
    def content_types(self) -> etree._Element:
        if self._ct is None:
            self._ct = _parse(self.parts["[Content_Types].xml"])
        return self._ct

    def ensure_default(self, ext: str, content_type: str) -> None:
        ct = self.content_types()
        ext_l = ext.lower()
        for d in ct.findall(q(CT, "Default")):
            if (d.get("Extension") or "").lower() == ext_l:
                return
        d = etree.Element(q(CT, "Default"))
        d.set("Extension", ext_l)
        d.set("ContentType", content_type)
        # Defaults must precede Overrides
        idx = 0
        for i, c in enumerate(ct):
            if c.tag == q(CT, "Default"):
                idx = i + 1
        ct.insert(idx, d)

    # -- media -------------------------------------------------------------
    def add_media(self, part: str, media_dir: str, data: bytes, ext: str,
                  content_type: str) -> tuple[str, str]:
        """Add/dedupe a media part; return (part_name, relationship_id)."""
        self.ensure_default(ext, content_type)
        h = hashlib.sha256(data).hexdigest()[:16]
        name = posixpath.join(media_dir, f"eq_{h}.{ext}")
        self.put_bytes(name, data)
        part_dir = posixpath.dirname(part) or "."
        target = posixpath.relpath(name, part_dir)
        rid = self.add_rel(part, IMAGE_REL, target)
        return name, rid

    # -- save --------------------------------------------------------------
    def save(self, dst: Optional[Path | str] = None) -> Path:
        self.flush_rels()
        self.put_xml("[Content_Types].xml", self.content_types())
        out = Path(dst) if dst else self.path
        # Preserve original order, append new parts at the end.
        names = list(self._zip_order)
        for n in self.parts:
            if n not in names:
                names.append(n)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for n in names:
                if n in self.parts:
                    z.writestr(n, self.parts[n])
        return out


# ---------------------------------------------------------------------------
# DOCX embedding
# ---------------------------------------------------------------------------
@dataclass
class EmbeddedEquation:
    kind: str                    # "docx" | "pptx"
    mode: str
    display: bool
    part: str
    docpr_id: Optional[int] = None
    shape_id: int = 0
    rids: dict = field(default_factory=dict)
    media_parts: list = field(default_factory=list)
    width_emu: int = 0
    height_emu: int = 0
    position_halfpoints: int = 0
    alt: str = ""
    xml: str = ""


class DocxEquationEmbedder(_OpcPackage):
    """Mutate a real .docx package to add equations with fallback pictures."""

    def __init__(self, path: Path | str, part: Optional[str] = None):
        super().__init__(path)
        if part is not None:
            # Any story part (header1.xml, footer1.xml, footnotes.xml, ...)
            self.main_part = part.lstrip("/")
        else:
            target = None
            # _rels/.rels -> officeDocument target
            if "_rels/.rels" in self.parts:
                rels = _parse(self.parts["_rels/.rels"])
                for rel in rels:
                    if (rel.get("Type") or "").endswith("/officeDocument"):
                        target = rel.get("Target")
                        break
            self.main_part = (target or "word/document.xml").lstrip("/")
        if self.main_part not in self.parts:
            raise KeyError(f"part {self.main_part!r} not in package")
        self.doc = _parse(self.parts[self.main_part])
        self._docpr_next = self._max_docpr_id() + 1

    def _max_docpr_id(self) -> int:
        m = 0
        for e in self.doc.iter(q(WP, "docPr")):
            try:
                m = max(m, int(e.get("id", "0")))
            except ValueError:
                pass
        return m

    # -- XML builders ------------------------------------------------------
    def _picture_run(self, rendered: RenderedEquation, r_png: str, r_svg: Optional[str],
                     docpr_id: int, name: str, alt: str, title: str,
                     position_halfpoints: int = 0):
        nsmap = {"w": W, "r": R, "wp": WP, "a": A, "pic": PIC, "asvg": ASVG}
        run = etree.Element(q(W, "r"), nsmap=nsmap)
        rpr = etree.SubElement(run, q(W, "rPr"))
        if position_halfpoints:
            pos = etree.SubElement(rpr, q(W, "position"))
            pos.set(q(W, "val"), str(int(position_halfpoints)))
        drawing = etree.SubElement(run, q(W, "drawing"))
        inline = etree.SubElement(drawing, q(WP, "inline"))
        for k in ("distT", "distB", "distL", "distR"):
            inline.set(k, "0")
        ext = etree.SubElement(inline, q(WP, "extent"))
        ext.set("cx", str(rendered.width_emu))
        ext.set("cy", str(rendered.height_emu))
        ee = etree.SubElement(inline, q(WP, "effectExtent"))
        for k in ("l", "t", "r", "b"):
            ee.set(k, "0")
        docPr = etree.SubElement(inline, q(WP, "docPr"))
        docPr.set("id", str(docpr_id))
        docPr.set("name", name)
        docPr.set("descr", alt)
        if title:
            docPr.set("title", title)
        cnv = etree.SubElement(inline, q(WP, "cNvGraphicFramePr"))
        locks = etree.SubElement(cnv, q(A, "graphicFrameLocks"))
        locks.set("noChangeAspect", "1")
        graphic = etree.SubElement(inline, q(A, "graphic"))
        gd = etree.SubElement(graphic, q(A, "graphicData"))
        gd.set("uri", "http://schemas.openxmlformats.org/drawingml/2006/picture")
        pic = etree.SubElement(gd, q(PIC, "pic"))
        nv = etree.SubElement(pic, q(PIC, "nvPicPr"))
        cnvpr = etree.SubElement(nv, q(PIC, "cNvPr"))
        cnvpr.set("id", "0")
        cnvpr.set("name", name)
        cnvpr.set("descr", alt)
        etree.SubElement(nv, q(PIC, "cNvPicPr"))
        bf = etree.SubElement(pic, q(PIC, "blipFill"))
        blip = etree.SubElement(bf, q(A, "blip"))
        blip.set(q(R, "embed"), r_png)
        if r_svg:
            extlst = etree.SubElement(blip, q(A, "extLst"))
            aext = etree.SubElement(extlst, q(A, "ext"))
            aext.set("uri", SVG_BLIP_URI)
            svgblip = etree.SubElement(aext, q(ASVG, "svgBlip"))
            svgblip.set(q(R, "embed"), r_svg)
        stretch = etree.SubElement(bf, q(A, "stretch"))
        etree.SubElement(stretch, q(A, "fillRect"))
        spPr = etree.SubElement(pic, q(PIC, "spPr"))
        xfrm = etree.SubElement(spPr, q(A, "xfrm"))
        off = etree.SubElement(xfrm, q(A, "off"))
        off.set("x", "0")
        off.set("y", "0")
        aext = etree.SubElement(xfrm, q(A, "ext"))
        aext.set("cx", str(rendered.width_emu))
        aext.set("cy", str(rendered.height_emu))
        geom = etree.SubElement(spPr, q(A, "prstGeom"))
        geom.set("prst", "rect")
        etree.SubElement(geom, q(A, "avLst"))
        return run

    def _build_equation(self, omml, display: bool, mode: str, rendered: Optional[RenderedEquation],
                        name: str, alt: Optional[str], title: Optional[str],
                        position_halfpoints: int):
        if mode not in ("native", "native_fallback", "picture"):
            raise ValueError(f"unknown mode {mode!r}")
        omml_el = normalize_omml(omml, display=display, pptx=False)
        do_render = rendered is not None
        if do_render:
            if alt is None:
                alt = rendered.alt
            if title is None:
                title = rendered.title
        alt = alt or ""
        title = title or ""
        r_png = r_svg = None
        media_parts: list[str] = []
        if mode in ("native_fallback", "picture"):
            if rendered is None:
                rendered = render_omml(omml_el, font_size_pt=12.0, dpi=600,
                                       display=display, alt=alt or None, title=title or None)
            if rendered.png is None:
                raise ValueError("PNG bytes required for fallback embedding")
            png_part, r_png = self.add_media(self.main_part, posixpath.join(posixpath.dirname(self.main_part), "media"), rendered.png, "png", "image/png")
            media_parts.append(png_part)
            # SVG is the preferred Office 2016+ vector payload; keep PNG as
            # the universal fallback for older/other readers.
            svg_part, r_svg = self.add_media(self.main_part, posixpath.join(posixpath.dirname(self.main_part), "media"), rendered.svg, "svg", "image/svg+xml")
            media_parts.append(svg_part)
        docpr_id = self._docpr_next
        self._docpr_next += 1
        if mode == "native":
            return omml_el, docpr_id, {"png": None, "svg": None}, media_parts, rendered
        pic_run = self._picture_run(rendered, r_png, r_svg, docpr_id, name, alt, title,
                                    position_halfpoints=position_halfpoints)
        if mode == "picture":
            return pic_run, docpr_id, {"png": r_png, "svg": r_svg}, media_parts, rendered
        # native_fallback: mc:AlternateContent with Choice Requires="m"
        ac = etree.Element(q(MC, "AlternateContent"),
                           nsmap={"mc": MC, "m": M, "w": W, "r": R, "wp": WP, "a": A,
                                  "pic": PIC, "asvg": ASVG})
        choice = etree.SubElement(ac, q(MC, "Choice"))
        choice.set("Requires", "m")
        choice.append(omml_el)
        fb = etree.SubElement(ac, q(MC, "Fallback"))
        fb.append(pic_run)
        return ac, docpr_id, {"png": r_png, "svg": r_svg}, media_parts, rendered

    # -- public API --------------------------------------------------------
    def add_equation_paragraph(self, omml, display: bool = True, mode: str = "native_fallback",
                               rendered: Optional[RenderedEquation] = None,
                               name: Optional[str] = None, alt: Optional[str] = None,
                               title: Optional[str] = None,
                               font_size_pt: float = 12.0, dpi: int = 600,
                               align: Optional[str] = None,
                               position_halfpoints: Optional[int] = None,
                               before_sectpr: bool = True) -> EmbeddedEquation:
        """Append a paragraph containing the equation and return metadata."""
        if rendered is None and mode in ("native_fallback", "picture"):
            rendered = render_omml(omml, font_size_pt=font_size_pt, dpi=dpi, display=display,
                                   alt=alt, title=title)
        name = name or "Equation"
        if position_halfpoints is None:
            # Display equations sit on their own line; inline equations use
            # the depth compensation that keeps the picture baseline aligned.
            position_halfpoints = 0 if display else (rendered.baseline_shift_halfpoints if rendered else 0)
        node, docpr_id, rids, media_parts, rendered = self._build_equation(
            omml, display, mode, rendered, name, alt, title, position_halfpoints)
        p = etree.Element(q(W, "p"))
        if align or display:
            ppr = etree.SubElement(p, q(W, "pPr"))
            jc = etree.SubElement(ppr, q(W, "jc"))
            jc.set(q(W, "val"), align or "center")
        p.append(node)
        body = self.doc.find(q(W, "body"))
        if body is None:
            body = self.doc
        if before_sectpr and body.find(q(W, "sectPr")) is not None:
            body.insert(list(body).index(body.find(q(W, "sectPr"))), p)
        else:
            body.append(p)
        self.put_xml(self.main_part, self.doc)
        return EmbeddedEquation(
            kind="docx", mode=mode, display=display, part=self.main_part,
            docpr_id=docpr_id, rids=rids, media_parts=media_parts,
            width_emu=rendered.width_emu if rendered else 0,
            height_emu=rendered.height_emu if rendered else 0,
            position_halfpoints=position_halfpoints,
            alt=(rendered.alt if rendered else (alt or "")),
            xml=etree.tostring(node, encoding="unicode"),
        )

    def add_equation_inline(self, paragraph, omml, mode: str = "native_fallback",
                            rendered: Optional[RenderedEquation] = None,
                            name: str = "Equation", alt: Optional[str] = None,
                            title: Optional[str] = None,
                            font_size_pt: float = 12.0, dpi: int = 600,
                            position_halfpoints: Optional[int] = None) -> EmbeddedEquation:
        """Insert an inline equation into an existing ``w:p`` element."""
        if rendered is None and mode in ("native_fallback", "picture"):
            rendered = render_omml(omml, font_size_pt=font_size_pt, dpi=dpi, display=False,
                                   alt=alt, title=title)
        if position_halfpoints is None:
            position_halfpoints = rendered.baseline_shift_halfpoints if rendered else 0
        node, docpr_id, rids, media_parts, rendered = self._build_equation(
            omml, False, mode, rendered, name, alt, title, position_halfpoints)
        paragraph.append(node)
        self.put_xml(self.main_part, self.doc)
        return EmbeddedEquation(
            kind="docx", mode=mode, display=False, part=self.main_part,
            docpr_id=docpr_id, rids=rids, media_parts=media_parts,
            width_emu=rendered.width_emu if rendered else 0,
            height_emu=rendered.height_emu if rendered else 0,
            position_halfpoints=position_halfpoints,
            alt=(rendered.alt if rendered else (alt or "")),
            xml=etree.tostring(node, encoding="unicode"),
        )

    def add_text_paragraph(self, text: str, style: Optional[str] = None):
        p = etree.Element(q(W, "p"))
        if style:
            ppr = etree.SubElement(p, q(W, "pPr"))
            ps = etree.SubElement(ppr, q(W, "pStyle"))
            ps.set(q(W, "val"), style)
        r = etree.SubElement(p, q(W, "r"))
        t = etree.SubElement(r, q(W, "t"))
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        t.text = text
        body = self.doc.find(q(W, "body"))
        if body.find(q(W, "sectPr")) is not None:
            body.insert(list(body).index(body.find(q(W, "sectPr"))), p)
        else:
            body.append(p)
        return p


# ---------------------------------------------------------------------------
# PPTX embedding
# ---------------------------------------------------------------------------
class PptxEquationEmbedder(_OpcPackage):
    """Insert PowerPoint equation shapes (a14:m) with picture fallbacks."""

    def __init__(self, path: Path | str, slide_part: Optional[str] = None):
        super().__init__(path)
        if slide_part is None:
            pres = self.parts.get("ppt/presentation.xml")
            slide_part = None
            if "ppt/_rels/presentation.xml.rels" in self.parts:
                rels = _parse(self.parts["ppt/_rels/presentation.xml.rels"])
                for rel in rels:
                    if (rel.get("Type") or "").endswith("/slide"):
                        t = rel.get("Target")
                        if t:
                            slide_part = posixpath.normpath(posixpath.join("ppt", t)) if not t.startswith("/") else t.lstrip("/")
                            break
            slide_part = slide_part or "ppt/slides/slide1.xml"
        self.slide_part = slide_part
        self.slide = _parse(self.parts[self.slide_part])
        self._shape_next = self._max_shape_id() + 1

    def _max_shape_id(self) -> int:
        mx = 1
        for e in self.slide.iter(q(P, "cNvPr")):
            try:
                mx = max(mx, int(e.get("id", "0")))
            except ValueError:
                pass
        return mx

    def _picture_shape_only(self, r_png: str, r_svg: Optional[str], shape_id: int, name: str,
                            alt: str, x_emu: int, y_emu: int, width_emu: int, height_emu: int):
        """A plain p:sp with a picture fill (no native math) for picture-only mode."""
        nsmap = {"p": P, "a": A, "r": R, "asvg": ASVG}
        sp = etree.Element(q(P, "sp"), nsmap=nsmap)
        nv = etree.SubElement(sp, q(P, "nvSpPr"))
        cnv = etree.SubElement(nv, q(P, "cNvPr"))
        cnv.set("id", str(shape_id)); cnv.set("name", name)
        if alt:
            cnv.set("descr", alt)
        etree.SubElement(nv, q(P, "cNvSpPr"))
        etree.SubElement(nv, q(P, "nvPr"))
        spPr = etree.SubElement(sp, q(P, "spPr"))
        xfrm = etree.SubElement(spPr, q(A, "xfrm"))
        off = etree.SubElement(xfrm, q(A, "off")); off.set("x", str(x_emu)); off.set("y", str(y_emu))
        ext = etree.SubElement(xfrm, q(A, "ext")); ext.set("cx", str(width_emu)); ext.set("cy", str(height_emu))
        geom = etree.SubElement(spPr, q(A, "prstGeom")); geom.set("prst", "rect")
        etree.SubElement(geom, q(A, "avLst"))
        bf = etree.SubElement(spPr, q(A, "blipFill"))
        blip = etree.SubElement(bf, q(A, "blip")); blip.set(q(R, "embed"), r_png)
        if r_svg:
            extlst = etree.SubElement(blip, q(A, "extLst"))
            aext = etree.SubElement(extlst, q(A, "ext")); aext.set("uri", SVG_BLIP_URI)
            svgblip = etree.SubElement(aext, q(ASVG, "svgBlip")); svgblip.set(q(R, "embed"), r_svg)
        stretch = etree.SubElement(bf, q(A, "stretch")); etree.SubElement(stretch, q(A, "fillRect"))
        ln = etree.SubElement(spPr, q(A, "ln")); etree.SubElement(ln, q(A, "noFill"))
        return sp

    def _shape_xml(self, omml_el, rendered: RenderedEquation, r_png: Optional[str], r_svg: Optional[str],
                   shape_id: int, name: str, alt: str, x_emu: int, y_emu: int,
                   width_emu: int, height_emu: int, display: bool, mode: str):
        if mode == "picture":
            return self._picture_shape_only(r_png, r_svg, shape_id, name, alt, x_emu, y_emu,
                                            width_emu, height_emu)
        nsmap = {"mc": MC, "a14": A14, "m": M, "p": P, "a": A, "r": R, "asvg": ASVG}
        ac = etree.Element(q(MC, "AlternateContent"), nsmap=nsmap) if mode != "native" else None
        if mode != "native":
            choice = etree.SubElement(ac, q(MC, "Choice"))
            choice.set("Requires", "a14")
        else:
            holder = None
        sp = etree.Element(q(P, "sp"), nsmap={"a14": A14, "m": M, "p": P, "a": A, "r": R, "asvg": ASVG})
        nv = etree.SubElement(sp, q(P, "nvSpPr"))
        cnv = etree.SubElement(nv, q(P, "cNvPr"))
        cnv.set("id", str(shape_id))
        cnv.set("name", name)
        if alt:
            cnv.set("descr", alt)
        cnvsp = etree.SubElement(nv, q(P, "cNvSpPr"))
        cnvsp.set("txBox", "1")
        etree.SubElement(nv, q(P, "nvPr"))
        spPr = etree.SubElement(sp, q(P, "spPr"))
        xfrm = etree.SubElement(spPr, q(A, "xfrm"))
        off = etree.SubElement(xfrm, q(A, "off"))
        off.set("x", str(x_emu)); off.set("y", str(y_emu))
        ext = etree.SubElement(xfrm, q(A, "ext"))
        ext.set("cx", str(width_emu)); ext.set("cy", str(height_emu))
        geom = etree.SubElement(spPr, q(A, "prstGeom")); geom.set("prst", "rect")
        etree.SubElement(geom, q(A, "avLst"))
        etree.SubElement(spPr, q(A, "noFill"))
        ln = etree.SubElement(spPr, q(A, "ln")); etree.SubElement(ln, q(A, "noFill"))
        txBody = etree.SubElement(sp, q(P, "txBody"))
        bodyPr = etree.SubElement(txBody, q(A, "bodyPr"))
        for k, v in (("wrap", "none"), ("lIns", "0"), ("tIns", "0"), ("rIns", "0"), ("bIns", "0"), ("anchor", "t")):
            bodyPr.set(k, v)
        etree.SubElement(bodyPr, q(A, "spAutoFit"))
        etree.SubElement(txBody, q(A, "lstStyle"))
        ap = etree.SubElement(txBody, q(A, "p"))
        a14m = etree.SubElement(ap, q(A14, "m"))
        if display:
            if omml_el.tag == q(M, "oMathPara"):
                math_wrap = omml_el
                ppr = math_wrap.find(q(M, "oMathParaPr"))
                if ppr is not None:
                    jc = ppr.find(q(M, "jc"))
                    if jc is not None:
                        jc.set(q(M, "val"), "center")
                a14m.append(math_wrap)
            else:
                math_wrap = etree.SubElement(a14m, q(M, "oMathPara"))
                mpr = etree.SubElement(math_wrap, q(M, "oMathParaPr"))
                jc = etree.SubElement(mpr, q(M, "jc")); jc.set(q(M, "val"), "left")
                math_wrap.append(omml_el)
        else:
            # unwrap oMathPara -> oMath for an inline math zone
            if omml_el.tag == q(M, "oMathPara"):
                inner = omml_el.find(q(M, "oMath"))
                a14m.append(inner if inner is not None else omml_el)
            else:
                a14m.append(omml_el)
        endpr = etree.SubElement(ap, q(A, "endParaRPr"))
        endpr.set("lang", "en-US")
        endpr.set("sz", str(int(round(rendered.font_size_pt * 100))))
        endpr.set("dirty", "0")
        if mode == "native":
            return sp
        choice.append(sp)
        fb = etree.SubElement(ac, q(MC, "Fallback"))
        fsp = etree.SubElement(fb, q(P, "sp"))
        fnv = etree.SubElement(fsp, q(P, "nvSpPr"))
        fcnv = etree.SubElement(fnv, q(P, "cNvPr"))
        fcnv.set("id", str(shape_id)); fcnv.set("name", name)
        if alt:
            fcnv.set("descr", alt)
        etree.SubElement(fnv, q(P, "cNvSpPr"))
        etree.SubElement(fnv, q(P, "nvPr"))
        fspPr = etree.SubElement(fsp, q(P, "spPr"))
        fxfrm = etree.SubElement(fspPr, q(A, "xfrm"))
        foff = etree.SubElement(fxfrm, q(A, "off")); foff.set("x", str(x_emu)); foff.set("y", str(y_emu))
        fext = etree.SubElement(fxfrm, q(A, "ext")); fext.set("cx", str(width_emu)); fext.set("cy", str(height_emu))
        fgeom = etree.SubElement(fspPr, q(A, "prstGeom")); fgeom.set("prst", "rect")
        etree.SubElement(fgeom, q(A, "avLst"))
        bf = etree.SubElement(fspPr, q(A, "blipFill"))
        blip = etree.SubElement(bf, q(A, "blip"))
        blip.set(q(R, "embed"), r_png)
        if r_svg:
            extlst = etree.SubElement(blip, q(A, "extLst"))
            aext = etree.SubElement(extlst, q(A, "ext")); aext.set("uri", SVG_BLIP_URI)
            svgblip = etree.SubElement(aext, q(ASVG, "svgBlip")); svgblip.set(q(R, "embed"), r_svg)
        stretch = etree.SubElement(bf, q(A, "stretch")); etree.SubElement(stretch, q(A, "fillRect"))
        fln = etree.SubElement(fspPr, q(A, "ln")); etree.SubElement(fln, q(A, "noFill"))
        ftx = etree.SubElement(fsp, q(P, "txBody"))
        etree.SubElement(ftx, q(A, "bodyPr"))
        etree.SubElement(ftx, q(A, "lstStyle"))
        fap = etree.SubElement(ftx, q(A, "p"))
        fend = etree.SubElement(fap, q(A, "endParaRPr")); fend.set("lang", "en-US")
        return ac

    def add_equation_shape(self, omml, x_emu: int = 914400, y_emu: int = 914400,
                           display: bool = True, mode: str = "native_fallback",
                           rendered: Optional[RenderedEquation] = None,
                           name: Optional[str] = None, alt: Optional[str] = None,
                           title: Optional[str] = None, font_size_pt: float = 12.0,
                           dpi: int = 600, padding_emu: int = 0) -> EmbeddedEquation:
        if mode not in ("native", "native_fallback", "picture"):
            raise ValueError(f"unknown mode {mode!r}")
        if rendered is None and mode in ("native_fallback", "picture"):
            rendered = render_omml(omml, font_size_pt=font_size_pt, dpi=dpi, display=display,
                                   alt=alt, title=title)
        if rendered is None:
            # Still need metrics for layout; render without PNG
            rendered = render_omml(omml, font_size_pt=font_size_pt, dpi=dpi, display=display,
                                   alt=alt, title=title, make_png=False)
        name = name or "Equation"
        alt = rendered.alt if alt is None else alt
        omml_el = normalize_omml(omml, display=display, pptx=True, font_size_pt=font_size_pt)
        r_png = r_svg = None
        media_parts: list[str] = []
        if mode in ("native_fallback", "picture"):
            if rendered.png is None:
                rendered = render_omml(omml_el, font_size_pt=font_size_pt, dpi=dpi, display=display,
                                       alt=alt, title=title)
            png_part, r_png = self.add_media(self.slide_part, "ppt/media", rendered.png, "png", "image/png")
            media_parts.append(png_part)
            svg_part, r_svg = self.add_media(self.slide_part, "ppt/media", rendered.svg, "svg", "image/svg+xml")
            media_parts.append(svg_part)
        shape_id = self._shape_next
        self._shape_next += 1
        w_emu = rendered.width_emu + 2 * padding_emu
        h_emu = rendered.height_emu + 2 * padding_emu
        node = self._shape_xml(omml_el, rendered, r_png, r_svg, shape_id, name, alt,
                               x_emu + padding_emu, y_emu + padding_emu, w_emu, h_emu,
                               display, mode)
        spTree = self.slide.find(f".//{q(P, 'spTree')}")
        if spTree is None:
            raise ValueError("slide has no p:spTree")
        spTree.append(node)
        self.put_xml(self.slide_part, self.slide)
        return EmbeddedEquation(
            kind="pptx", mode=mode, display=display, part=self.slide_part,
            shape_id=shape_id, rids={"png": r_png, "svg": r_svg}, media_parts=media_parts,
            width_emu=w_emu, height_emu=h_emu, alt=alt,
            xml=etree.tostring(node, encoding="unicode"),
        )
