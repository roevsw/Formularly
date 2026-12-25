"""OOXML package plumbing and anchor markup for Formularly equation objects.

The helpers work with any package object that exposes the small surface of
``equation_editor.eqbridge.opc.Package``:

    names(), has(name), read_bytes(name), write_bytes(name, data)
    content_types() -> ensure_default(), ensure_override(), defaults()
    rels(source_part) -> add(), items(), next_rid()

Content types, relationships and the Word/PowerPoint anchor markup follow
the layout Word and PowerPoint write for embedded OLE objects.
"""
from __future__ import annotations

import hashlib
import posixpath
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, Iterator, List, Optional, Tuple
from xml.sax.saxutils import escape as _xml_escape

from . import oleobject

CT_OLE_OBJECT = "application/vnd.openxmlformats-officedocument.oleObject"
RT_OLE_OBJECT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject"
RT_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"

IMAGE_CONTENT_TYPES: Dict[str, str] = {
    "png": "image/png",
    "svg": "image/svg+xml",
    "wmf": "image/x-wmf",
    "emf": "image/x-emf",
    "jpeg": "image/jpeg",
    "jpg": "image/jpeg",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "tif": "image/tiff",
    "tiff": "image/tiff",
}

HOSTS = ("docx", "pptx")
EMBEDDING_DIR = {"docx": "word/embeddings", "pptx": "ppt/embeddings"}
MEDIA_DIR = {"docx": "word/media", "pptx": "ppt/media"}
DEFAULT_SOURCE_PART = {"docx": "word/document.xml"}

EMU_PER_POINT = 12700
TWIPS_PER_POINT = 20

OBJ_INFO_URI = "http://schemas.openxmlformats.org/presentationml/2006/ole"

_NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_NS_V = "urn:schemas-microsoft-com:vml"
_NS_O = "urn:schemas-microsoft-com:office:office"
_NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
_NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_NS_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_NS_PR = "http://schemas.openxmlformats.org/package/2006/relationships"


# ---------------------------------------------------------------------------
# Measurements
# ---------------------------------------------------------------------------

def pt_to_emu(points: float) -> int:
    return int(round(points * EMU_PER_POINT))


def pt_to_twips(points: float) -> int:
    return int(round(points * TWIPS_PER_POINT))


def baseline_position_half_points(baseline_pt: float) -> int:
    """``w:position`` value that lowers an inline picture onto the text baseline.

    The value is in half-points and negative for lowering, so a baseline
    12 pt above the bottom of the picture gives ``-24``.
    """
    half = (Decimal(str(baseline_pt)) * 2).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return -int(half)


def _format_pt(value: float) -> str:
    text = ("%.3f" % float(value)).rstrip("0").rstrip(".")
    return text if text not in ("", "-0") else "0"


# ---------------------------------------------------------------------------
# Package helpers
# ---------------------------------------------------------------------------

def relative_target(source_part: str, target_part: str) -> str:
    base = posixpath.dirname(source_part) if source_part else ""
    if not base:
        return target_part
    return posixpath.relpath(target_part, base)


def resolve_target(source_part: str, target: str) -> str:
    if target.startswith("/"):
        return target[1:]
    base = posixpath.dirname(source_part) if source_part else ""
    return posixpath.normpath(posixpath.join(base, target))


def rels_source_part(rels_name: str) -> Optional[str]:
    if rels_name == "_rels/.rels":
        return ""
    directory, base = posixpath.split(rels_name)
    if posixpath.basename(directory) != "_rels" or not base.endswith(".rels"):
        return None
    parent = posixpath.dirname(directory)
    stem = base[:-len(".rels")]
    return posixpath.join(parent, stem) if parent else stem


def _ensure_content_type(package: Any, ext: str, content_type: str, part_name: str) -> None:
    ext = ext.lower().lstrip(".")
    types = package.content_types()
    defaults = types.defaults() if hasattr(types, "defaults") else {}
    current = defaults.get(ext)
    if current is None:
        types.ensure_default(ext, content_type)
    elif current != content_type:
        types.ensure_override(part_name, content_type)


def _ensure_override(package: Any, part_name: str, content_type: str) -> None:
    package.content_types().ensure_override(part_name, content_type)


@dataclass
class EmbeddedEquation:
    """Result of registering one equation object in a package."""

    host: str
    index: int
    object_part: str
    object_rid: str
    preview_part: Optional[str]
    preview_rid: Optional[str]
    preview_ext: Optional[str]
    source_part: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "host": self.host,
            "index": self.index,
            "object_part": self.object_part,
            "object_rid": self.object_rid,
            "preview_part": self.preview_part,
            "preview_rid": self.preview_rid,
            "preview_ext": self.preview_ext,
            "source_part": self.source_part,
        }


def default_source_part(host: str) -> str:
    if host not in HOSTS:
        raise ValueError("host must be 'docx' or 'pptx'")
    if host not in DEFAULT_SOURCE_PART:
        raise ValueError("a source part (for example ppt/slides/slide1.xml) is required for %s" % host)
    return DEFAULT_SOURCE_PART[host]


def _next_free_index(package: Any, host: str, preview_ext: Optional[str]) -> int:
    n = 1
    while True:
        object_part = "%s/formularlyObject%d.bin" % (EMBEDDING_DIR[host], n)
        preview_part = None
        if preview_ext:
            preview_part = "%s/formularlyEq%d.%s" % (MEDIA_DIR[host], n, preview_ext)
        if not package.has(object_part) and (preview_part is None or not package.has(preview_part)):
            return n
        n += 1


def add_embedded_equation(package: Any, host: str, object_bytes: bytes, *,
                          preview_bytes: Optional[bytes] = None,
                          preview_ext: Optional[str] = None,
                          source_part: Optional[str] = None,
                          index: Optional[int] = None) -> EmbeddedEquation:
    """Register a Formularly equation object and its preview picture.

    ``object_bytes`` must be a compound file built by
    :func:`formularly_ole.oleobject.build_equation_object`.  When
    ``preview_bytes`` is omitted, the object's own ``Formularly Preview``
    stream is used.  Returns the part names and relationship ids needed to
    write the anchor markup.
    """
    if host not in HOSTS:
        raise ValueError("host must be 'docx' or 'pptx'")
    object_bytes = bytes(object_bytes)
    parsed = oleobject.parse_equation_object(object_bytes)
    source = source_part if source_part is not None else (
        DEFAULT_SOURCE_PART[host] if host in DEFAULT_SOURCE_PART else None)
    if not source:
        raise ValueError("source_part is required for %s" % host)
    if preview_bytes is not None:
        preview_bytes = bytes(preview_bytes)
        if parsed.preview is not None and preview_bytes != parsed.preview:
            raise ValueError("preview_bytes differs from the object's preview stream")
        if parsed.preview is None:
            # Keep the object self-consistent: store the supplied picture in
            # the object as well so its digest is recorded.
            render = parsed.payload.get("render")
            object_bytes = oleobject.build_equation_object(
                parsed.record_dict(), preview=preview_bytes,
                render=render if isinstance(render, dict) else None,
                preview_kind=preview_ext)
            parsed = oleobject.parse_equation_object(object_bytes)
    elif parsed.preview is not None:
        preview_bytes = parsed.preview
    if preview_bytes is not None:
        if not preview_ext:
            preview_ext = parsed.preview_kind or "png"
        preview_ext = preview_ext.lower().lstrip(".")
        if preview_ext not in IMAGE_CONTENT_TYPES:
            raise ValueError("unsupported preview picture extension %r" % preview_ext)
    else:
        preview_ext = None
        preview_part = None

    if index is None:
        index = _next_free_index(package, host, preview_ext)
    if index < 1:
        raise ValueError("index must be positive")
    object_part = "%s/formularlyObject%d.bin" % (EMBEDDING_DIR[host], index)
    preview_part = ("%s/formularlyEq%d.%s" % (MEDIA_DIR[host], index, preview_ext)
                    if preview_ext else None)
    if package.has(object_part):
        raise ValueError("package already contains %s" % object_part)
    if preview_part is not None and package.has(preview_part):
        raise ValueError("package already contains %s" % preview_part)

    package.write_bytes(object_part, bytes(object_bytes))
    _ensure_content_type(package, "bin", CT_OLE_OBJECT, object_part)

    rels = package.rels(source)
    object_rid = rels.add(RT_OLE_OBJECT, relative_target(source, object_part))
    preview_rid = None
    if preview_part is not None:
        package.write_bytes(preview_part, preview_bytes)
        _ensure_content_type(package, preview_ext, IMAGE_CONTENT_TYPES[preview_ext],
                             preview_part)
        preview_rid = rels.add(RT_IMAGE, relative_target(source, preview_part))
    return EmbeddedEquation(host=host, index=index, object_part=object_part,
                            object_rid=object_rid, preview_part=preview_part,
                            preview_rid=preview_rid, preview_ext=preview_ext,
                            source_part=source)


def update_embedded_equation(package: Any, embedding: EmbeddedEquation,
                             record: Any, *, preview: Optional[bytes] = None,
                             render: Optional[Dict[str, float]] = None,
                             preview_kind: Optional[str] = None
                             ) -> oleobject.FormularlyObject:
    """Replace an equation's object part in place, keeping its parts and rIds.

    When ``preview`` is omitted the current preview part is reused, so a
    record-only edit (revision, metadata, AST) keeps the existing picture.
    """
    object_part = embedding.object_part
    if not package.has(object_part):
        raise KeyError("package has no part %s" % object_part)
    if isinstance(record, oleobject.FormularlyObject):
        record = record.record_dict()
    old = oleobject.parse_equation_object(package.read_bytes(object_part),
                                          verify_preview=False)
    if preview is None and embedding.preview_part and package.has(embedding.preview_part):
        preview = package.read_bytes(embedding.preview_part)
    if render is None:
        old_render = old.payload.get("render") or {}
        kept = {key: old_render[key] for key in
                ("width_pt", "height_pt", "baseline_pt", "dpi", "width_px", "height_px")
                if key in old_render}
        render = kept or None
    kind = preview_kind or embedding.preview_ext
    blob = oleobject.build_equation_object(record, preview=preview, render=render,
                                           preview_kind=kind)
    parsed = oleobject.parse_equation_object(blob)
    package.write_bytes(object_part, blob)
    if embedding.preview_part and preview is not None:
        package.write_bytes(embedding.preview_part, bytes(preview))
    return parsed


def remove_embedded_equation(package: Any, embedding: EmbeddedEquation) -> None:
    """Remove the parts and relationships registered for one equation."""
    rels = package.rels(embedding.source_part)
    for rid in (embedding.object_rid, embedding.preview_rid):
        if rid:
            rels.remove(rid)
    package.remove(embedding.object_part)
    package.content_types().remove_override(embedding.object_part)
    if embedding.preview_part:
        package.remove(embedding.preview_part)
        package.content_types().remove_override(embedding.preview_part)


@dataclass
class FoundObject:
    """One Formularly equation object discovered in a package."""

    source_part: str
    rel_id: str
    part_name: str
    obj: oleobject.FormularlyObject
    rels_part: str


def iter_formularly_objects(package: Any) -> Iterator[FoundObject]:
    """Yield every Formularly equation object referenced from the package."""
    for name in sorted(package.names()):
        if not name.endswith(".rels"):
            continue
        source = rels_source_part(name)
        if source is None:
            continue
        try:
            root = ET.fromstring(package.read_bytes(name))
        except ET.ParseError:
            continue
        for rel in root.findall("{%s}Relationship" % _NS_PR):
            if rel.get("Type") != RT_OLE_OBJECT:
                continue
            if rel.get("TargetMode") == "External":
                continue
            target = resolve_target(source, rel.get("Target", ""))
            if not package.has(target):
                continue
            data = package.read_bytes(target)
            try:
                obj = oleobject.parse_equation_object(data)
            except (oleobject.EquationObjectError, ValueError, KeyError):
                continue
            yield FoundObject(source_part=source, rel_id=rel.get("Id", ""),
                              part_name=target, obj=obj, rels_part=name)


# ---------------------------------------------------------------------------
# Word anchor markup
# ---------------------------------------------------------------------------

_VML_SHAPETYPE = (
    '<v:shapetype id="_x0000_t75" coordsize="21600,21600" o:spt="75" '
    'o:preferrelative="t" path="m@4@5l@4@11@9@11@9@5xe" filled="f" stroked="f">'
    '<v:stroke joinstyle="miter"/>'
    '<v:formulas>'
    '<v:f eqn="if lineDrawn pixelLineWidth 0"/>'
    '<v:f eqn="sum @0 1 0"/>'
    '<v:f eqn="sum 0 0 @1"/>'
    '<v:f eqn="prod @2 1 2"/>'
    '<v:f eqn="prod @3 21600 pixelWidth"/>'
    '<v:f eqn="prod @3 21600 pixelHeight"/>'
    '<v:f eqn="sum @0 0 1"/>'
    '<v:f eqn="prod @6 1 2"/>'
    '<v:f eqn="prod @7 21600 pixelWidth"/>'
    '<v:f eqn="sum @8 21600 0"/>'
    '<v:f eqn="prod @7 21600 pixelHeight"/>'
    '<v:f eqn="sum @10 21600 0"/>'
    '</v:formulas>'
    '<v:path o:extrusionok="f" gradientshapeok="t" o:connecttype="rect"/>'
    '<o:lock v:ext="edit" aspectratio="t"/>'
    '</v:shapetype>'
)


def object_id_for(eq_id: str) -> str:
    """Stable ``ObjectID`` attribute value (``_`` followed by a number)."""
    digest = hashlib.sha256(eq_id.encode("utf-8")).digest()
    number = int.from_bytes(digest[:4], "big") % 900_000_000 + 100_000_000
    return "_%d" % number


def word_ole_object_xml(embedding: EmbeddedEquation, width_pt: float, height_pt: float, *,
                        shape_id: Optional[str] = None,
                        object_id: Optional[str] = None,
                        title: str = "",
                        include_shapetype: bool = True) -> str:
    """Build the ``w:object`` run content for a Word document.

    Place the returned element inside a ``w:r``; for an inline equation add
    ``<w:rPr><w:position w:val="..."/></w:rPr>`` using
    :func:`baseline_position_half_points`.
    """
    if embedding.preview_rid is None:
        raise ValueError("a Word anchor needs a preview picture relationship")
    if shape_id is None:
        shape_id = "_x0000_i%d" % (1024 + embedding.index)
    if object_id is None:
        object_id = object_id_for(embedding.object_part)
    size_style = "width:%spt;height:%spt" % (_format_pt(width_pt), _format_pt(height_pt))
    shapetype = _VML_SHAPETYPE if include_shapetype else ""
    return (
        '<w:object xmlns:w="%s" xmlns:v="%s" xmlns:o="%s" xmlns:r="%s" '
        'w:dxaOrig="%d" w:dyaOrig="%d">'
        '%s'
        '<v:shape id="%s" type="#_x0000_t75" style="%s" o:ole="">'
        '<v:imagedata r:id="%s" o:title="%s"/>'
        '</v:shape>'
        '<o:OLEObject Type="Embed" ProgID="%s" ShapeID="%s" DrawAspect="Content" '
        'ObjectID="%s" r:id="%s"/>'
        '</w:object>'
    ) % (
        _NS_W, _NS_V, _NS_O, _NS_R,
        pt_to_twips(width_pt), pt_to_twips(height_pt),
        shapetype,
        _xml_escape(shape_id), size_style,
        _xml_escape(embedding.preview_rid), _xml_escape(title),
        oleobject.PROGID, _xml_escape(shape_id),
        _xml_escape(object_id), _xml_escape(embedding.object_rid),
    )


def word_inline_run_xml(embedding: EmbeddedEquation, width_pt: float, height_pt: float,
                        baseline_pt: float, **kwargs: Any) -> str:
    """Build a complete ``w:r`` holding an inline equation lowered onto the baseline."""
    position = baseline_position_half_points(baseline_pt)
    object_xml = word_ole_object_xml(embedding, width_pt, height_pt, **kwargs)
    return (
        '<w:r xmlns:w="%s"><w:rPr><w:position w:val="%d"/></w:rPr>%s</w:r>'
        % (_NS_W, position, object_xml)
    )


# ---------------------------------------------------------------------------
# PowerPoint anchor markup
# ---------------------------------------------------------------------------

def pptx_graphic_frame_xml(embedding: EmbeddedEquation, *,
                           x_emu: int, y_emu: int, cx_emu: int, cy_emu: int,
                           shape_id: int = 2,
                           name: str = "Formularly Equation",
                           img_w_emu: Optional[int] = None,
                           img_h_emu: Optional[int] = None) -> str:
    """Build a ``p:graphicFrame`` holding an embedded Formularly equation."""
    if embedding.preview_rid is None:
        raise ValueError("a PowerPoint anchor needs a preview picture relationship")
    img_w = cx_emu if img_w_emu is None else img_w_emu
    img_h = cy_emu if img_h_emu is None else img_h_emu
    safe_name = _xml_escape(name)
    return (
        '<p:graphicFrame xmlns:p="%s" xmlns:a="%s" xmlns:r="%s" xmlns:mc="%s" xmlns:v="%s">'
        '<p:nvGraphicFramePr>'
        '<p:cNvPr id="%d" name="%s"/>'
        '<p:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></p:cNvGraphicFramePr>'
        '<p:nvPr/>'
        '</p:nvGraphicFramePr>'
        '<p:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></p:xfrm>'
        '<a:graphic><a:graphicData uri="%s">'
        '<mc:AlternateContent>'
        '<mc:Choice Requires="v">'
        '<p:oleObj name="%s" r:id="%s" imgW="%d" imgH="%d" progId="%s"><p:embed/></p:oleObj>'
        '</mc:Choice>'
        '<mc:Fallback>'
        '<p:oleObj name="%s" r:id="%s" imgW="%d" imgH="%d" progId="%s">'
        '<p:embed/>'
        '<p:pic>'
        '<p:nvPicPr><p:cNvPr id="0" name=""/><p:cNvPicPr/><p:nvPr/></p:nvPicPr>'
        '<p:blipFill><a:blip r:embed="%s"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
        '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
        '</p:pic>'
        '</p:oleObj>'
        '</mc:Fallback>'
        '</mc:AlternateContent>'
        '</a:graphicData></a:graphic>'
        '</p:graphicFrame>'
    ) % (
        _NS_P, _NS_A, _NS_R, _NS_MC, _NS_V,
        int(shape_id), safe_name,
        int(x_emu), int(y_emu), int(cx_emu), int(cy_emu),
        OBJ_INFO_URI,
        safe_name, _xml_escape(embedding.object_rid), int(img_w), int(img_h), oleobject.PROGID,
        safe_name, _xml_escape(embedding.object_rid), int(img_w), int(img_h), oleobject.PROGID,
        _xml_escape(embedding.preview_rid),
        int(x_emu), int(y_emu), int(cx_emu), int(cy_emu),
    )
