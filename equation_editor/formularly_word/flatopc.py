"""Word Flat OPC (WordOpenXML) packaging for Formularly equation pictures.

Word exposes a selected picture through ``Range.WordOpenXML`` as a Flat OPC
package, and ``Range.InsertXML`` accepts the same format.  This module builds
and reads those packages with the standard library:

* :func:`build_flat_opc` creates a complete single-equation package whose main
  document part holds one inline or display picture run (PNG fallback plus an
  optional ``asvg:svgBlip`` for the sharp vector original), with relationships
  and base64 media parts.
* :func:`parse_flat_opc` turns package XML into parts, relationships and XML
  trees; :func:`extract_pictures` recovers picture bytes, geometry, baseline
  shift and the embedded Formularly payload.
* :func:`validate_flat_opc` reports structural problems in plain words.

The picture media written here already carry the lossless payload (PNG iTXt /
SVG metadata), so a copied picture stays editable even without the customXml
part.
"""
from __future__ import annotations

import base64
import binascii
import posixpath
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

from . import payload as P

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
ASVG = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
PKG = "http://schemas.microsoft.com/office/2006/xmlPackage"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"

SVG_BLIP_URI = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"
RT_OFFICE_DOCUMENT = R + "/officeDocument"
RT_IMAGE = R + "/image"
CT_DOCUMENT = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
CT_RELS = "application/vnd.openxmlformats-package.relationships+xml"
CT_PNG = "image/png"
CT_SVG = "image/svg+xml"

_DEFAULT_TWIPS = 9360  # 6.5 inches of text width
_XML_PREFIX = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'

for _prefix, _uri in (
    ("w", W), ("wp", WP), ("a", A), ("pic", PIC), ("r", R), ("mc", MC),
    ("asvg", ASVG), ("pkg", PKG), ("rel", REL),
):
    ET.register_namespace(_prefix, _uri)


def q(ns: str, local: str) -> str:
    return f"{{{ns}}}{local}"


_W_ATTRS = {"val", "pos", "id", "name", "fldCharType"}
_XML_NS = "http://www.w3.org/XML/1998/namespace"


def _sub(parent: ET.Element, ns: str, local: str, **attrs: Any) -> ET.Element:
    el = ET.SubElement(parent, q(ns, local))
    for key, value in attrs.items():
        if ":" in key:
            name = _expand_attr(key)
        elif key in _W_ATTRS:
            name = q(W, key)
        elif key == "space":
            name = q(_XML_NS, "space")
        else:
            name = key
        el.set(name, str(value))
    return el


def _expand_attr(name: str) -> str:
    if ":" not in name:
        return name
    prefix, local = name.split(":", 1)
    ns = {"w": W, "wp": WP, "a": A, "pic": PIC, "r": R, "mc": MC, "asvg": ASVG, "pkg": PKG, "xml": "http://www.w3.org/XML/1998/namespace"}.get(prefix)
    return q(ns, local) if ns else name


def _media_names(eq_id: str) -> Tuple[str, str]:
    safe = re.sub(r"[^A-Za-z0-9]+", "", eq_id)[:24] or "equation"
    return f"formularly_{safe}.png", f"formularly_{safe}.svg"


def _picture_run(
    *,
    docpr_id: int,
    name: str,
    descr: str,
    width_emu: int,
    height_emu: int,
    rid_png: Optional[str],
    rid_svg: Optional[str],
    position_half_points: Optional[int],
) -> ET.Element:
    run = ET.Element(q(W, "r"))
    if position_half_points:
        rpr = _sub(run, W, "rPr")
        _sub(rpr, W, "position", val=str(int(position_half_points)))
    drawing = _sub(run, W, "drawing")
    inline = _sub(drawing, WP, "inline")
    for key in ("distT", "distB", "distL", "distR"):
        inline.set(key, "0")
    _sub(inline, WP, "extent", cx=str(int(width_emu)), cy=str(int(height_emu)))
    ee = _sub(inline, WP, "effectExtent")
    for key in ("l", "t", "r", "b"):
        ee.set(key, "0")
    docpr = _sub(inline, WP, "docPr")
    docpr.set("id", str(int(docpr_id)))
    docpr.set("name", name)
    if descr:
        docpr.set("descr", descr)
    cnv = _sub(inline, WP, "cNvGraphicFramePr")
    locks = _sub(cnv, A, "graphicFrameLocks")
    locks.set("noChangeAspect", "1")
    graphic = _sub(inline, A, "graphic")
    gdata = _sub(graphic, A, "graphicData")
    gdata.set("uri", PIC)
    pic = _sub(gdata, PIC, "pic")
    nv = _sub(pic, PIC, "nvPicPr")
    cnvpr = _sub(nv, PIC, "cNvPr")
    cnvpr.set("id", "0")
    cnvpr.set("name", name)
    _sub(nv, PIC, "cNvPicPr")
    blipfill = _sub(pic, PIC, "blipFill")
    blip = _sub(blipfill, A, "blip")
    if rid_png:
        blip.set(q(R, "embed"), rid_png)
    if rid_svg:
        extlst = _sub(blip, A, "extLst")
        ext = _sub(extlst, A, "ext")
        ext.set("uri", SVG_BLIP_URI)
        svg_blip = _sub(ext, ASVG, "svgBlip")
        svg_blip.set(q(R, "embed"), rid_svg)
    stretch = _sub(blipfill, A, "stretch")
    _sub(stretch, A, "fillRect")
    sppr = _sub(pic, PIC, "spPr")
    xfrm = _sub(sppr, A, "xfrm")
    _sub(xfrm, A, "off", x="0", y="0")
    _sub(xfrm, A, "ext", cx=str(int(width_emu)), cy=str(int(height_emu)))
    geom = _sub(sppr, A, "prstGeom", prst="rect")
    _sub(geom, A, "avLst")
    return run


def _text_run(text: str) -> ET.Element:
    run = ET.Element(q(W, "r"))
    t = _sub(run, W, "t")
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t.text = text
    return run


def _tab_run() -> ET.Element:
    run = ET.Element(q(W, "r"))
    _sub(run, W, "tab")
    return run


def _field_runs(instr: str, cached: str) -> List[ET.Element]:
    begin = ET.Element(q(W, "r"))
    _sub(begin, W, "fldChar", fldCharType="begin")
    instr_run = ET.Element(q(W, "r"))
    it = _sub(instr_run, W, "instrText")
    it.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    it.text = instr
    sep = ET.Element(q(W, "r"))
    _sub(sep, W, "fldChar", fldCharType="separate")
    result = _text_run(cached)
    end = ET.Element(q(W, "r"))
    _sub(end, W, "fldChar", fldCharType="end")
    return [begin, instr_run, sep, result, end]


def _template_parts(template: str, number: str) -> Tuple[str, str]:
    if "{n}" in template:
        pre, _, post = template.partition("{n}")
        return pre, post
    if "{counter}" in template:
        pre, _, post = template.partition("{counter}")
        return pre, post
    return "", template


def build_document_xml(
    payload: P.EquationPayload,
    *,
    inline: bool = True,
    numbered: bool = False,
    descr: Optional[str] = None,
    docpr_id: int = 1,
    bookmark_id: int = 1,
    center_twips: int = _DEFAULT_TWIPS // 2,
    right_twips: int = _DEFAULT_TWIPS,
    seq_name: str = "Equation",
    seq_value: int = 1,
    template: str = "({n})",
    rid_png: Optional[str] = "rIdImgPng",
    rid_svg: Optional[str] = "rIdImgSvg",
) -> ET.Element:
    """Build the ``word/document.xml`` tree holding one equation picture."""
    metrics = payload.metrics or P.Metrics(width_pt=96.0, height_pt=28.0, baseline_pt=6.0)
    alt = descr if descr is not None else P.build_alt_text(payload)
    doc = ET.Element(q(W, "document"))
    body = _sub(doc, W, "body")
    run = _picture_run(
        docpr_id=docpr_id,
        name=f"Formularly Equation {payload.id}",
        descr=alt,
        width_emu=metrics.width_emu,
        height_emu=metrics.height_emu,
        rid_png=rid_png,
        rid_svg=rid_svg,
        position_half_points=metrics.position_half_points if inline else 0,
    )
    para = _sub(body, W, "p")
    if inline:
        para.append(run)
        return doc
    if not numbered:
        ppr = _sub(para, W, "pPr")
        _sub(ppr, W, "jc", val="center")
        para.append(run)
        return doc
    ppr = _sub(para, W, "pPr")
    tabs = _sub(ppr, W, "tabs")
    _sub(tabs, W, "tab", val="center", pos=str(int(center_twips)))
    _sub(tabs, W, "tab", val="right", pos=str(int(right_twips)))
    para.append(_tab_run())
    para.append(run)
    para.append(_tab_run())
    pre, post = _template_parts(template, str(seq_value))
    if pre:
        para.append(_text_run(pre))
    bs = _sub(para, W, "bookmarkStart")
    bs.set(q(W, "id"), str(int(bookmark_id)))
    bs.set(q(W, "name"), P.bookmark_name(payload.id, number=True))
    for fld in _field_runs(f" SEQ {seq_name} \\* ARABIC ", str(seq_value)):
        para.append(fld)
    be = _sub(para, W, "bookmarkEnd")
    be.set(q(W, "id"), str(int(bookmark_id)))
    if post:
        para.append(_text_run(post))
    return doc


def _rels_xml(relationships: List[Tuple[str, str, str]]) -> ET.Element:
    root = ET.Element(q(REL, "Relationships"))
    for rid, rtype, target in relationships:
        rel = ET.SubElement(root, q(REL, "Relationship"))
        rel.set("Id", rid)
        rel.set("Type", rtype)
        rel.set("Target", target)
    return root


def build_flat_opc(
    payload: P.EquationPayload,
    png: Optional[bytes] = None,
    svg: Optional[bytes] = None,
    *,
    inline: bool = True,
    numbered: bool = False,
    seq_name: str = "Equation",
    seq_value: int = 1,
    template: str = "({n})",
    docpr_id: int = 1,
    bookmark_id: int = 1,
    center_twips: int = _DEFAULT_TWIPS // 2,
    right_twips: int = _DEFAULT_TWIPS,
    descr: Optional[str] = None,
    embed_payload: bool = True,
) -> str:
    """Return a complete Word Flat OPC package holding one equation picture."""
    if png is None:
        raise ValueError("a PNG fallback picture is required for a Word drawing")
    if embed_payload:
        if png is not None:
            png = P.embed_png_payload(png, payload)
        if svg is not None:
            svg = P.embed_svg_payload(svg, payload)
    png_name, svg_name = _media_names(payload.id)
    rels: List[Tuple[str, str, str]] = []
    rid_png = None
    rid_svg = None
    if png is not None:
        rid_png = "rIdImgPng"
        rels.append((rid_png, RT_IMAGE, f"media/{png_name}"))
    if svg is not None:
        rid_svg = "rIdImgSvg"
        rels.append((rid_svg, RT_IMAGE, f"media/{svg_name}"))
    doc = build_document_xml(
        payload,
        inline=inline,
        numbered=numbered,
        descr=descr,
        docpr_id=docpr_id,
        bookmark_id=bookmark_id,
        center_twips=center_twips,
        right_twips=right_twips,
        seq_name=seq_name,
        seq_value=seq_value,
        template=template,
        rid_png=rid_png,
        rid_svg=rid_svg,
    )
    package = ET.Element(q(PKG, "package"))
    root_rels = _rels_xml([("rId1", RT_OFFICE_DOCUMENT, "word/document.xml")])
    _append_part(package, "/_rels/.rels", CT_RELS, xml=root_rels)
    _append_part(package, "/word/document.xml", CT_DOCUMENT, xml=doc)
    doc_rels = _rels_xml(rels)
    _append_part(package, "/word/_rels/document.xml.rels", CT_RELS, xml=doc_rels)
    if png is not None:
        _append_part(package, f"/word/media/{png_name}", CT_PNG, binary=png)
    if svg is not None:
        _append_part(package, f"/word/media/{svg_name}", CT_SVG, binary=svg)
    body = ET.tostring(package, encoding="unicode")
    return _XML_PREFIX + '<?mso-application progid="Word.Document"?>\n' + body


def _append_part(package: ET.Element, name: str, content_type: str, *,
                 xml: Optional[ET.Element] = None, binary: Optional[bytes] = None) -> None:
    part = ET.SubElement(package, q(PKG, "part"))
    part.set(q(PKG, "name"), name)
    part.set(q(PKG, "contentType"), content_type)
    if xml is not None:
        data = ET.SubElement(part, q(PKG, "xmlData"))
        data.append(xml)
    elif binary is not None:
        blob = ET.SubElement(part, q(PKG, "binaryData"))
        blob.text = base64.b64encode(binary).decode("ascii")


# ---------------------------------------------------------------------------
# Reading WordOpenXML
# ---------------------------------------------------------------------------

@dataclass
class Relationship:
    id: str
    type: str
    target: str
    external: bool = False


@dataclass
class FlatPart:
    name: str
    content_type: str
    xml: Optional[ET.Element] = None
    binary: Optional[bytes] = None


@dataclass
class FlatPackage:
    parts: Dict[str, FlatPart] = field(default_factory=dict)
    rels: Dict[str, List[Relationship]] = field(default_factory=dict)

    def rels_for(self, part_name: str) -> List[Relationship]:
        return self.rels.get(part_name.lstrip("/"), [])

    def resolve(self, source_part: str, rid: str) -> Optional[FlatPart]:
        for rel in self.rels_for(source_part):
            if rel.id == rid:
                if rel.external:
                    return None
                target = rel.target
                if target.startswith("/"):
                    name = target.lstrip("/")
                else:
                    base = posixpath.dirname(source_part.lstrip("/"))
                    name = posixpath.normpath(posixpath.join(base, target))
                return self.parts.get(name)
        return None

    def document_root(self) -> Optional[ET.Element]:
        part = self.parts.get("word/document.xml")
        return part.xml if part is not None else None


def _local(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _attr(el: ET.Element, local: str) -> Optional[str]:
    for key, value in el.attrib.items():
        if _local(key) == local:
            return value
    return None


def _rels_source_name(rels_name: str) -> str:
    if rels_name == "_rels/.rels":
        return ""
    directory, _, base = rels_name.rpartition("/_rels/")
    if not base.endswith(".rels"):
        return rels_name
    return (directory + "/" if directory else "") + base[: -len(".rels")]


def parse_flat_opc(xml: Any) -> FlatPackage:
    """Parse Flat OPC package XML into parts and relationships."""
    if isinstance(xml, (bytes, bytearray)):
        text = bytes(xml).decode("utf-8", "replace")
    else:
        text = str(xml)
    text = text.lstrip("\ufeff")
    # Strip processing instructions such as <?mso-application ...?>.
    text = re.sub(r"<\?mso-application[^>]*\?>", "", text, count=1)
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as exc:
        raise P.PayloadError(f"not well-formed Flat OPC XML: {exc}") from exc
    if _local(root.tag) != "package":
        raise P.PayloadError("Flat OPC root is not <pkg:package>")
    package = FlatPackage()
    for part_el in list(root):
        if _local(part_el.tag) != "part":
            continue
        name = _attr(part_el, "name") or ""
        if not name:
            continue
        content_type = _attr(part_el, "contentType") or ""
        xml_el: Optional[ET.Element] = None
        binary: Optional[bytes] = None
        for child in list(part_el):
            lname = _local(child.tag)
            if lname == "xmlData":
                for inner in list(child):
                    xml_el = inner
                    break
            elif lname == "binaryData":
                raw = "".join((child.text or "").split())
                if raw:
                    try:
                        binary = base64.b64decode(raw, validate=False)
                    except (binascii.Error, ValueError) as exc:
                        raise P.PayloadError(f"invalid base64 in part {name}: {exc}") from exc
        key = name.lstrip("/")
        package.parts[key] = FlatPart(name="/" + key, content_type=content_type, xml=xml_el, binary=binary)
    for key, part in package.parts.items():
        if not key.endswith(".rels") or part.xml is None:
            continue
        source = _rels_source_name(key)
        rel_list: List[Relationship] = []
        for rel_el in list(part.xml):
            if _local(rel_el.tag) != "Relationship":
                continue
            rid = _attr(rel_el, "Id") or ""
            rtype = _attr(rel_el, "Type") or ""
            target = _attr(rel_el, "Target") or ""
            external = (_attr(rel_el, "TargetMode") or "").lower() == "external"
            rel_list.append(Relationship(rid, rtype, target, external))
        package.rels[source] = rel_list
    return package


@dataclass
class ExtractedPicture:
    descr: str = ""
    name: str = ""
    inline: bool = True
    width_emu: int = 0
    height_emu: int = 0
    position_half_points: int = 0
    png: Optional[bytes] = None
    svg: Optional[bytes] = None
    payload: Optional[P.EquationPayload] = None
    docpr_id: Optional[str] = None

    @property
    def width_pt(self) -> float:
        return self.width_emu / P.EMU_PER_PT

    @property
    def height_pt(self) -> float:
        return self.height_emu / P.EMU_PER_PT

    def recovered_payload(self) -> Optional[P.EquationPayload]:
        if self.payload is not None:
            return self.payload
        ref = P.parse_alt_text(self.descr)
        eq_id = ref.id if ref else None
        for blob in (self.png, self.svg):
            if blob:
                found = P.extract_picture_payload(blob, eq_id=eq_id)
                if found is not None:
                    self.payload = found
                    return found
        return None

    def recovered_metrics(self) -> P.Metrics:
        if self.payload is not None and self.payload.metrics is not None:
            return self.payload.metrics
        height_pt = self.height_pt if self.height_pt > 0 else 28.0
        baseline_pt = min(height_pt, max(0.0, -self.position_half_points / 2.0))
        return P.Metrics(
            width_pt=self.width_pt if self.width_pt > 0 else 96.0,
            height_pt=height_pt,
            baseline_pt=baseline_pt,
        )


def _runs_with_drawings(root: ET.Element) -> List[Tuple[ET.Element, ET.Element]]:
    """Return ``(drawing_element, enclosing_run_element)`` pairs in document order."""
    out: List[Tuple[ET.Element, ET.Element]] = []

    def walk(el: ET.Element, run: Optional[ET.Element]) -> None:
        for child in list(el):
            lname = _local(child.tag)
            next_run = child if lname == "r" else run
            if lname == "drawing":
                out.append((child, run if run is not None else el))
            walk(child, next_run)

    walk(root, None)
    return out


def extract_pictures(flat: FlatPackage) -> List[ExtractedPicture]:
    """Recover every picture in the main document part."""
    root = flat.document_root()
    if root is None:
        return []
    found: List[ExtractedPicture] = []
    for drawing, run in _runs_with_drawings(root):
        container = None
        inline = True
        for child in list(drawing):
            lname = _local(child.tag)
            if lname == "inline":
                container = child
                inline = True
                break
            if lname == "anchor":
                container = child
                inline = False
                break
        if container is None:
            continue
        pic = ExtractedPicture(inline=inline)
        ext = next((c for c in container if _local(c.tag) == "extent"), None)
        if ext is not None:
            try:
                pic.width_emu = int(ext.get("cx") or 0)
                pic.height_emu = int(ext.get("cy") or 0)
            except ValueError:
                pass
        docpr = next((c for c in container if _local(c.tag) == "docPr"), None)
        if docpr is not None:
            pic.descr = docpr.get("descr") or ""
            pic.name = docpr.get("name") or ""
            pic.docpr_id = docpr.get("id")
        rpr = next((c for c in list(run) if _local(c.tag) == "rPr"), None)
        if rpr is not None:
            pos = next((c for c in list(rpr) if _local(c.tag) == "position"), None)
            if pos is not None:
                try:
                    pic.position_half_points = int(pos.get(q(W, "val")) or pos.get("val") or 0)
                except ValueError:
                    pic.position_half_points = 0
        for blip in container.iter(q(A, "blip")):
            rid = blip.get(q(R, "embed"))
            if rid:
                part = flat.resolve("word/document.xml", rid)
                if part is not None and part.binary is not None:
                    pic.png = part.binary
            for svg_blip in blip.iter(q(ASVG, "svgBlip")):
                srid = svg_blip.get(q(R, "embed"))
                if srid:
                    part = flat.resolve("word/document.xml", srid)
                    if part is not None and part.binary is not None:
                        pic.svg = part.binary
        ref = P.parse_alt_text(pic.descr)
        eq_id = ref.id if ref else None
        for blob in (pic.png, pic.svg):
            if blob:
                recovered = P.extract_picture_payload(blob, eq_id=eq_id)
                if recovered is not None:
                    pic.payload = recovered
                    break
        found.append(pic)
    return found


def first_picture_payload(flat_or_xml: Any) -> Optional[P.EquationPayload]:
    """Extract the first Formularly payload from a Flat OPC package or XML text."""
    flat = parse_flat_opc(flat_or_xml) if not isinstance(flat_or_xml, FlatPackage) else flat_or_xml
    for pic in extract_pictures(flat):
        found = pic.recovered_payload()
        if found is not None:
            return found
    return None


def validate_flat_opc(flat_or_xml: Any) -> List[str]:
    """Return a list of structural problems; an empty list means valid."""
    errors: List[str] = []
    try:
        flat = parse_flat_opc(flat_or_xml) if not isinstance(flat_or_xml, FlatPackage) else flat_or_xml
    except P.PayloadError as exc:
        return [str(exc)]
    if "word/document.xml" not in flat.parts:
        errors.append("missing /word/document.xml main part")
        return errors
    for name, part in flat.parts.items():
        if not part.content_type:
            errors.append(f"part /{name} has no content type")
        if part.xml is None and part.binary is None:
            errors.append(f"part /{name} has neither xmlData nor binaryData")
    for source, rels in flat.rels.items():
        seen = set()
        for rel in rels:
            if not rel.id:
                errors.append(f"relationship without Id in {source or 'package'} relationships")
            if rel.id in seen:
                errors.append(f"duplicate relationship Id {rel.id} in {source or 'package'} relationships")
            seen.add(rel.id)
            if rel.external:
                continue
            target = rel.target
            if target.startswith("/"):
                name = target.lstrip("/")
            else:
                base = posixpath.dirname(source)
                name = posixpath.normpath(posixpath.join(base, target))
            if name not in flat.parts:
                errors.append(f"relationship {rel.id} targets missing part /{name}")
    doc = flat.parts["word/document.xml"].xml
    if doc is None:
        errors.append("word/document.xml has no XML content")
        return errors
    if _local(doc.tag) != "document":
        errors.append("main part root is not <w:document>")
    drawings = list(doc.iter(q(W, "drawing")))
    if not drawings:
        errors.append("document has no picture drawing")
    for drawing in drawings:
        inline = next((c for c in list(drawing) if _local(c.tag) in ("inline", "anchor")), None)
        if inline is None:
            errors.append("drawing has neither wp:inline nor wp:anchor")
            continue
        ext = next((c for c in list(inline) if _local(c.tag) == "extent"), None)
        if ext is None or not ext.get("cx") or not ext.get("cy"):
            errors.append("drawing extent is missing or zero")
        docpr = next((c for c in list(inline) if _local(c.tag) == "docPr"), None)
        if docpr is None:
            errors.append("drawing has no wp:docPr")
        blips = list(inline.iter(q(A, "blip")))
        if not blips:
            errors.append("drawing has no a:blip picture reference")
        for blip in blips:
            for attr_name in (q(R, "embed"),):
                rid = blip.get(attr_name)
                if not rid:
                    errors.append("a:blip has no r:embed relationship")
                elif flat.resolve("word/document.xml", rid) is None:
                    errors.append(f"a:blip r:embed={rid} does not resolve to a media part")
            for svg_blip in blip.iter(q(ASVG, "svgBlip")):
                srid = svg_blip.get(q(R, "embed"))
                if not srid:
                    errors.append("asvg:svgBlip has no r:embed relationship")
                elif flat.resolve("word/document.xml", srid) is None:
                    errors.append(f"asvg:svgBlip r:embed={srid} does not resolve to a media part")
    return errors


def require_valid_flat_opc(flat_or_xml: Any) -> FlatPackage:
    flat = parse_flat_opc(flat_or_xml) if not isinstance(flat_or_xml, FlatPackage) else flat_or_xml
    errors = validate_flat_opc(flat)
    if errors:
        raise P.PayloadError("invalid Flat OPC package: " + "; ".join(errors))
    return flat
