"""Shared builders for the test suite: sample ASTs, PNGs and small packages."""
from __future__ import annotations

import struct
import sys
import zipfile
import zlib
from pathlib import Path
from typing import Dict, Optional

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor.formularly_object import (  # noqa: E402
    EquationObject, build_item_props_xml, build_store_xml, canonical_json,
    embed_png_payload, embed_svg_payload, vml_style,
)
from equation_editor.formularly_object import constants as C  # noqa: E402
from equation_editor.formularly_object.anchors import bookmark_for, shape_name, tag_for  # noqa: E402


def quadratic_ast(style: str = "display") -> Dict:
    """x = (-b ± sqrt(b^2 - 4ac)) / (2a) in the editor AST."""
    return {
        "version": 1,
        "type": "math",
        "style": style,
        "children": [
            {"type": "char", "value": "x", "role": "variable"},
            {"type": "char", "value": "=", "role": "relation"},
            {
                "type": "template", "template": "frac", "props": {},
                "slots": [
                    [
                        {"type": "char", "value": "-", "role": "operator"},
                        {"type": "char", "value": "b", "role": "variable"},
                        {"type": "char", "value": "\u00b1", "role": "operator"},
                        {
                            "type": "template", "template": "root", "props": {"index": False},
                            "slots": [[
                                {"type": "char", "value": "b", "role": "variable"},
                                {
                                    "type": "template", "template": "scripts",
                                    "props": {"hasSup": True, "hasSub": False},
                                    "slots": [
                                        [{"type": "char", "value": "b", "role": "variable"}],
                                        [],
                                        [{"type": "char", "value": "2", "role": "number"}],
                                    ],
                                },
                                {"type": "char", "value": "-", "role": "operator"},
                                {"type": "char", "value": "4", "role": "number"},
                                {"type": "char", "value": "a", "role": "variable"},
                                {"type": "char", "value": "c", "role": "variable"},
                            ]],
                        },
                    ],
                    [
                        {"type": "char", "value": "2", "role": "number"},
                        {"type": "char", "value": "a", "role": "variable"},
                    ],
                ],
            },
        ],
    }


def partition_matrix_ast(style: str = "display") -> Dict:
    """A matrix with a dashed partition line and a chemical structure node."""
    return {
        "version": 1, "type": "math", "style": style,
        "children": [
            {
                "type": "matrix",
                "props": {
                    "fence": "bracket",
                    "colLines": [{"after": 0, "style": "dash"}],
                    "rowLines": [{"after": 0, "style": "solid"}],
                },
                "rows": [
                    {"cells": [
                        [{"type": "char", "value": "a", "role": "variable"}],
                        [{"type": "char", "value": "b", "role": "variable"}],
                    ]},
                    {"cells": [
                        [{"type": "char", "value": "c", "role": "variable"}],
                        [{"type": "char", "value": "d", "role": "variable"}],
                    ]},
                ],
            },
            {"type": "chem-structure", "props": {"smiles": "CCO"}},
        ],
    }


def small_render(**overrides) -> Dict:
    """48 x 18 pt at 96 dpi: whole numbers in every unit."""
    from equation_editor.formularly_object import derive_render
    render = derive_render(48.0, 18.0, 6.0, font_size_pt=12.0, dpi=96, color="#000000")
    render.update(overrides)
    return render


def make_object(ast: Optional[Dict] = None, *, kind: str = "inline", eq_id: Optional[str] = None,
                rev: int = 1, source: str = "editor", render: Optional[Dict] = None,
                numbering: Optional[Dict] = None, metadata: Optional[Dict] = None,
                media: Optional[Dict[str, str]] = None) -> EquationObject:
    ast = ast if ast is not None else quadratic_ast(style=kind)
    render = dict(render if render is not None else small_render())
    if media:
        render["media"] = dict(media)
    obj = EquationObject.build(
        ast, id=eq_id, rev=rev, kind=kind, source=source, render=render,
        numbering=numbering, metadata=metadata or {"title": "Quadratic formula", "generator": C.GENERATOR},
        latex="x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}",
    )
    return obj


# ---------------------------------------------------------------------------
# Minimal PNG encoder (no pixels are inspected, but the file is a real PNG)
# ---------------------------------------------------------------------------

def _png_chunk(ctype: bytes, payload: bytes) -> bytes:
    return (struct.pack(">I", len(payload)) + ctype + payload
            + struct.pack(">I", zlib.crc32(ctype + payload) & 0xFFFFFFFF))


def make_png(width: int = 64, height: int = 24) -> bytes:
    """A real RGBA PNG of the requested size with a flat transparent fill."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    raw = b"".join(b"\x00" + bytes([220, 220, 220, 0]) * width for _ in range(height))
    idat = zlib.compress(raw, 6)
    return (b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr)
            + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b""))


def make_svg(width_pt: float = 48.0, height_pt: float = 18.0) -> bytes:
    w = f"{width_pt:g}"
    h = f"{height_pt:g}"
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}pt" height="{h}pt" '
        f'viewBox="0 0 {w} {h}" role="img">\n'
        "  <title>Quadratic formula</title>\n"
        "  <desc>x equals negative b plus or minus the square root of b squared minus 4 a c, over 2 a</desc>\n"
        '  <g fill="#000000"><path d="M 0 0 L 10 10"/></g>\n'
        "</svg>\n"
    ).encode("utf-8")


# ---------------------------------------------------------------------------
# Package builders
# ---------------------------------------------------------------------------

_NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:v="urn:schemas-microsoft-com:vml" '
    'xmlns:o="urn:schemas-microsoft-com:office:office" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
    'xmlns:asvg="http://schemas.microsoft.com/office/drawing/2016/SVG/main" '
    'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"'
)

_PNS = (
    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:asvg="http://schemas.microsoft.com/office/drawing/2016/SVG/main" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:v="urn:schemas-microsoft-com:vml"'
)


def zip_bytes(parts: Dict[str, bytes | str]) -> bytes:
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(parts):
            data = parts[name]
            if isinstance(data, str):
                data = data.encode("utf-8")
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data)
    return buf.getvalue()


def content_types_docx(eq_id: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="png" ContentType="image/png"/>'
        '<Default Extension="svg" ContentType="image/svg+xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>'
        f'<Override PartName="/word/embeddings/eqe_{eq_id}.bin" ContentType="application/vnd.openxmlformats-officedocument.oleObject"/>'
        '<Override PartName="/customXml/itemProps1.xml" ContentType="application/vnd.openxmlformats-officedocument.customXmlProperties+xml"/>'
        "</Types>"
    )


def content_types_pptx(eq_id: Optional[str] = None) -> str:
    ole = (f'<Override PartName="/ppt/embeddings/eqe_{eq_id}.bin" '
           'ContentType="application/vnd.openxmlformats-officedocument.oleObject"/>'
           if eq_id else "")
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="png" ContentType="image/png"/>'
        '<Default Extension="svg" ContentType="image/svg+xml"/>'
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
        '<Override PartName="/ppt/slides/slide1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        '<Override PartName="/ppt/slides/slide2.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        '<Override PartName="/ppt/tags/tag1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.tags+xml"/>'
        '<Override PartName="/customXml/itemProps1.xml" ContentType="application/vnd.openxmlformats-officedocument.customXmlProperties+xml"/>'
        + ole +
        "</Types>"
    )


def docx_media_parts(payload: Dict) -> Dict[str, bytes]:
    eq_id = payload["id"]
    png = make_png(payload["render"]["pixel_width"], payload["render"]["pixel_height"])
    png = embed_png_payload(png, payload)
    svg = embed_svg_payload(make_svg(payload["render"]["width_pt"], payload["render"]["height_pt"]), payload)
    return {
        f"word/media/eqe_{eq_id}.png": png,
        f"word/media/eqe_{eq_id}.svg": svg,
    }


def pptx_media_parts(payload: Dict) -> Dict[str, bytes]:
    eq_id = payload["id"]
    png = make_png(payload["render"]["pixel_width"], payload["render"]["pixel_height"])
    png = embed_png_payload(png, payload)
    svg = embed_svg_payload(make_svg(payload["render"]["width_pt"], payload["render"]["height_pt"]), payload)
    return {
        f"ppt/media/eqe_{eq_id}.png": png,
        f"ppt/media/eqe_{eq_id}.svg": svg,
    }


def store_parts(payload: Dict, *, host: str = "docx", legacy: bool = False) -> Dict[str, bytes]:
    parts: Dict[str, bytes] = {
        "customXml/item1.xml": build_store_xml([payload]),
        "customXml/itemProps1.xml": build_item_props_xml("{11111111-2222-3333-4444-555555555555}"),
        "customXml/_rels/item1.xml.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXmlProps" Target="itemProps1.xml"/>'
            "</Relationships>"
        ),
    }
    return parts


def word_ole_inline_run(payload: Dict, *, png_rid: str = "rIdPng", svg_rid: str = "rIdSvg",
                        ole_rid: str = "rIdOle") -> str:
    """An inline run using the VML picture + OLE object anchor profile."""
    n = payload["render"]
    rid = payload["id"]
    shape_id = "eqe_shape_" + rid[3:]
    position = n["baseline_half_points"]
    return (
        '<w:r><w:rPr><w:position w:val="%d"/></w:rPr>'
        '<w:object w:dxaOrig="%d" w:dyaOrig="%d">'
        '<v:shape id="%s" style="%s" o:ole="">'
        '<v:imagedata r:id="%s" o:title=""/>'
        "</v:shape>"
        '<o:OLEObject Type="Embed" ProgID="Formularly.Equation" ShapeID="%s" '
        'DrawAspect="Content" ObjectID="_1859347876" r:id="%s"/>'
        "</w:object></w:r>"
        % (position, n["width_twips"], n["height_twips"], shape_id,
           vml_style(n["width_pt"], n["height_pt"]), png_rid, shape_id, ole_rid)
    )


def word_drawing_inline_run(payload: Dict, *, png_rid: str = "rIdPng", svg_rid: str = "rIdSvg") -> str:
    """An inline run using the DrawingML picture anchor profile with an SVG blip."""
    n = payload["render"]
    rid = payload["id"]
    position = n["baseline_half_points"]
    return (
        '<w:r><w:rPr><w:position w:val="%d"/></w:rPr>'
        "<w:drawing>"
        '<wp:inline distT="0" distB="0" distL="0" distR="0">'
        '<wp:extent cx="%d" cy="%d"/>'
        '<wp:docPr id="1" name="%s" descr="x equals negative b plus or minus the square root of b squared minus 4 a c, over 2 a"/>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        "<pic:pic><pic:nvPicPr><pic:cNvPr id=\"0\" name=\"%s\"/><pic:cNvPicPr/></pic:nvPicPr>"
        '<pic:blipFill><a:blip r:embed="%s"><a:extLst><a:ext uri="{96DAC541-7B7A-43D3-8B79-37D633B846F1}">'
        '<asvg:svgBlip r:embed="%s"/></a:ext></a:extLst></a:blip>'
        "<a:stretch><a:fillRect/></a:stretch></pic:blipFill>"
        '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
        "</pic:pic></a:graphicData></a:graphic>"
        "</wp:inline></w:drawing></w:r>"
        % (position, n["width_emu"], n["height_emu"],
           shape_name(rid), shape_name(rid), png_rid, svg_rid,
           n["width_emu"], n["height_emu"])
    )


def word_display_paragraph(payload: Dict, *, numbered: bool = True, rendered_run: Optional[str] = None,
                           centre: int = 4680, right: int = 9360, sdt: bool = True) -> str:
    n = payload["render"]
    rid = payload["id"]
    run = rendered_run if rendered_run is not None else word_ole_inline_run(payload)
    # display equations carry no baseline lowering
    run_display = run.replace('<w:position w:val="%d"/>' % n["baseline_half_points"], "")
    ppr = "<w:pPr><w:tabs>"
    ppr += f'<w:tab w:val="center" w:pos="{centre}"/>'
    ppr += f'<w:tab w:val="right" w:pos="{right}"/>'
    ppr += "</w:tabs></w:pPr>"
    if not numbered:
        body = f'<w:p>{ppr}<w:r><w:tab/></w:r>{run_display}</w:p>'
    else:
        num_bm = (payload.get("numbering") or {}).get("bookmark") or bookmark_for(rid, numbered=True)
        seq = (payload.get("numbering") or {}).get("seq_name") or "Equation"
        body = (
            f"<w:p>{ppr}"
            '<w:r><w:tab/></w:r>'
            f"{run_display}"
            '<w:r><w:tab/></w:r>'
            '<w:r><w:t xml:space="preserve">(</w:t></w:r>'
            f'<w:bookmarkStart w:id="7" w:name="{num_bm}"/>'
            '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            f'<w:r><w:instrText xml:space="preserve"> SEQ {seq} \\h </w:instrText></w:r>'
            '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
            "<w:r><w:t>1</w:t></w:r>"
            '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
            f'<w:bookmarkEnd w:id="7"/>'
            '<w:r><w:t xml:space="preserve">)</w:t></w:r>'
            "</w:p>"
        )
    if sdt:
        return (
            "<w:sdt><w:sdtPr>"
            f'<w:tag w:val="{tag_for(rid)}"/>'
            '<w:id w:val="11"/>'
            "</w:sdtPr><w:sdtContent>" + body + "</w:sdtContent></w:sdt>"
        )
    return body


def build_docx(payload: Dict, *, profile: str = "drawing", numbered: bool = False,
               include_svg: bool = True, compat: str = "15", include_store: bool = True,
               include_ole: bool = True, body_extra: str = "",
               block_xml: Optional[str] = None) -> bytes:
    """Build a small but structurally real .docx holding one equation object."""
    rid = payload["id"]
    media = docx_media_parts(payload)
    if profile == "drawing":
        run = word_drawing_inline_run(payload)
    else:
        run = word_ole_inline_run(payload)
    if block_xml is not None:
        block = block_xml
    elif numbered:
        block = word_display_paragraph(payload, numbered=True, rendered_run=run)
    else:
        inline_p = (f"<w:p><w:r><w:t xml:space=\"preserve\">The roots are </w:t></w:r>"
                    + run + "</w:p>")
        block = (
            "<w:sdt><w:sdtPr>"
            f'<w:tag w:val="{tag_for(rid)}"/>'
            '<w:id w:val="11"/>'
            "</w:sdtPr><w:sdtContent>" + inline_p + "</w:sdtContent></w:sdt>"
        )
    sect = ('<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
            '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
            'w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>')
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f"<w:document {_NS}><w:body>{block}{body_extra}{sect}</w:body></w:document>"
    )
    rels = [
        '<Relationship Id="rIdPng" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/eqe_%s.png"/>' % rid,
    ]
    if include_svg:
        rels.append(
            '<Relationship Id="rIdSvg" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/eqe_%s.svg"/>' % rid)
    if include_ole and profile == "ole":
        rels.append(
            '<Relationship Id="rIdOle" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject" Target="embeddings/eqe_%s.bin"/>' % rid)
    if include_store:
        rels.append(
            '<Relationship Id="rIdStore" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml" Target="../customXml/item1.xml"/>')
    settings = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        + ('<w:compat><w:compatSetting w:name="compatibilityMode" '
           'w:uri="http://schemas.microsoft.com/office/word" w:val="%s"/></w:compat>' % compat
           if compat is not None else "")
        + "</w:settings>"
    )
    parts: Dict[str, bytes | str] = {
        "[Content_Types].xml": content_types_docx(rid),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            "</Relationships>"
        ),
        "word/document.xml": document,
        "word/_rels/document.xml.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(rels) + "</Relationships>"
        ),
        "word/settings.xml": settings,
        "word/styles.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
            "</w:styles>"
        ),
    }
    parts.update(media)
    if not include_svg:
        parts.pop(f"word/media/eqe_{rid}.svg", None)
    if profile == "ole":
        blob = (b"FAKECFB\x00" + canonical_json(payload).encode("utf-8") + b"\x00"
                + C.PROGID.encode("utf-16-le"))
        parts[f"word/embeddings/eqe_{rid}.bin"] = blob
    if include_store:
        parts.update(store_parts(payload, host="docx"))
    return zip_bytes(parts)


def pptx_pic_shape(payload: Dict, shape_id: int = 2, x: int = 2387600, y: int = 1782763,
                   *, tags_rid: Optional[str] = "rIdTags", png_rid: str = "rIdPng",
                   svg_rid: str = "rIdSvg") -> str:
    n = payload["render"]
    rid = payload["id"]
    nvpr_inner = (f'<p:custDataLst><p:tags r:id="{tags_rid}"/></p:custDataLst>'
                  if tags_rid else "")
    return (
        f'<p:pic>'
        f'<p:nvPicPr><p:cNvPr id="{shape_id}" name="{shape_name(rid)}" '
        f'descr="x equals negative b plus or minus the square root of b squared minus 4 a c, over 2 a"/>'
        f'<p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr>'
        f'<p:nvPr>{nvpr_inner}</p:nvPr></p:nvPicPr>'
        f'<p:blipFill><a:blip r:embed="{png_rid}">'
        f'<a:extLst><a:ext uri="{{96DAC541-7B7A-43D3-8B79-37D633B846F1}}">'
        f'<asvg:svgBlip r:embed="{svg_rid}"/></a:ext></a:extLst></a:blip>'
        f'<a:stretch><a:fillRect/></a:stretch></p:blipFill>'
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/>'
        f'<a:ext cx="{n["width_emu"]}" cy="{n["height_emu"]}"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
        f'</p:pic>'
    )


def build_pptx(payload: Dict, *, include_tags: bool = True, include_store: bool = True,
               shape_xml: Optional[str] = None, extra_slides: int = 0) -> bytes:
    rid = payload["id"]
    media = pptx_media_parts(payload)
    shape = shape_xml if shape_xml is not None else pptx_pic_shape(
        payload, tags_rid="rIdTags" if include_tags else None)
    slide = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f"<p:sld {_PNS}><p:cSld><p:spTree>"
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
        '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        f"{shape}"
        "</p:spTree></p:cSld>"
        "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>"
        "</p:sld>"
    )
    slide_rels = [
        '<Relationship Id="rIdPng" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/eqe_%s.png"/>' % rid,
        '<Relationship Id="rIdSvg" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/eqe_%s.svg"/>' % rid,
    ]
    if include_tags:
        slide_rels.append(
            '<Relationship Id="rIdTags" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/tags" Target="../tags/tag1.xml"/>')
    pres_rels = [
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide1.xml"/>'
    ]
    if include_store:
        pres_rels.append(
            '<Relationship Id="rIdStore" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml" Target="../customXml/item1.xml"/>')
    presentation = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f"<p:presentation {_PNS}>"
        '<p:sldMasterIdLst/><p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst>'
        '<p:sldSz cx="12192000" cy="6858000"/><p:notesSz cx="6858000" cy="9144000"/>'
        "</p:presentation>"
    )
    parts: Dict[str, bytes | str] = {
        "[Content_Types].xml": content_types_pptx(rid),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>'
            "</Relationships>"
        ),
        "ppt/presentation.xml": presentation,
        "ppt/_rels/presentation.xml.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(pres_rels) + "</Relationships>"
        ),
        "ppt/slides/slide1.xml": slide,
        "ppt/slides/_rels/slide1.xml.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(slide_rels) + "</Relationships>"
        ),
    }
    if include_tags:
        parts["ppt/tags/tag1.xml"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<p:tagLst xmlns:p="{C.P}">'
            f'<p:tag name="{C.PPT_TAG_ID}" val="{rid}"/>'
            f'<p:tag name="{C.PPT_TAG_REV}" val="{payload["rev"]}"/>'
            f'<p:tag name="{C.PPT_TAG_HASH}" val="{payload["hashes"]["payload"]}"/>'
            "</p:tagLst>"
        )
    parts.update(media)
    if include_store:
        parts.update(store_parts(payload, host="pptx"))
    return zip_bytes(parts)


def word_table_with_display(payload: Dict, *, cell_width: int = 4000) -> str:
    """A table whose cell holds a numbered display equation sized to the cell."""
    content = cell_width - 216  # default left + right cell margins
    centre, right = content // 2, content
    para = word_display_paragraph(payload, numbered=True, rendered_run=word_ole_inline_run(payload),
                                  centre=centre, right=right)
    return (
        "<w:tbl><w:tblPr><w:tblW w:w=\"%d\" w:type=\"dxa\"/></w:tblPr>"
        "<w:tblGrid><w:gridCol w:w=\"%d\"/></w:tblGrid>"
        "<w:tr><w:tc><w:tcPr><w:tcW w:w=\"%d\" w:type=\"dxa\"/></w:tcPr>%s</w:tc></w:tr>"
        "</w:tbl>" % (cell_width, cell_width, cell_width, para)
    )


def pptx_ole_frame(payload: Dict, *, shape_id: int = 3, x: int = 2387600, y: int = 1782763,
                   ole_rid: str = "rIdOle", png_rid: str = "rIdPng",
                   svg_rid: str = "rIdSvg") -> str:
    """A PowerPoint OLE graphic frame with a picture fallback, as PowerPoint stores it."""
    n = payload["render"]
    rid = payload["id"]
    pic = (
        '<p:pic><p:nvPicPr>'
        f'<p:cNvPr id="{shape_id + 1}" name="{shape_name(rid)}" descr="x equals negative b"/>'
        '<p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>'
        f'<p:blipFill><a:blip r:embed="{png_rid}">'
        f'<a:extLst><a:ext uri="{{96DAC541-7B7A-43D3-8B79-37D633B846F1}}">'
        f'<asvg:svgBlip r:embed="{svg_rid}"/></a:ext></a:extLst></a:blip>'
        "<a:stretch><a:fillRect/></a:stretch></p:blipFill>"
        f'<p:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{n["width_emu"]}" cy="{n["height_emu"]}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>'
    )
    return (
        "<p:graphicFrame><p:nvGraphicFramePr>"
        f'<p:cNvPr id="{shape_id}" name="{shape_name(rid)}" descr="x equals negative b plus or minus the square root"/>'
        "<p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr>"
        f'<p:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{n["width_emu"]}" cy="{n["height_emu"]}"/></p:xfrm>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/presentationml/2006/ole">'
        "<mc:AlternateContent><mc:Choice Requires=\"v\">"
        f'<p:oleObj name="Equation" r:id="{ole_rid}" imgW="{n["width_emu"]}" imgH="{n["height_emu"]}" '
        'progId="Formularly.Equation"><p:embed/></p:oleObj>'
        "</mc:Choice><mc:Fallback>"
        f'<p:oleObj name="Equation" r:id="{ole_rid}" imgW="{n["width_emu"]}" imgH="{n["height_emu"]}" '
        'progId="Formularly.Equation"><p:embed/>' + pic + "</p:oleObj>"
        "</mc:Fallback></mc:AlternateContent>"
        "</a:graphicData></a:graphic></p:graphicFrame>"
    )


def build_pptx_ole(payload: Dict, **kwargs) -> bytes:
    """Build a .pptx whose slide stores the equation as a PowerPoint OLE object."""
    rid = payload["id"]
    data = build_pptx(payload, include_tags=False, shape_xml=pptx_ole_frame(payload), **kwargs)
    # add the embedding part and its relationship/content type
    import io as _io
    import zipfile as _zipfile
    with _zipfile.ZipFile(_io.BytesIO(data)) as zf:
        parts = {name: zf.read(name) for name in zf.namelist()}
    parts[f"ppt/embeddings/eqe_{rid}.bin"] = (
        b"FAKECFB\x00" + canonical_json(payload).encode("utf-8") + b"\x00"
        + C.PROGID.encode("utf-16-le"))
    rels = parts["ppt/slides/_rels/slide1.xml.rels"].decode("utf-8")
    rels = rels.replace("</Relationships>",
                        '<Relationship Id="rIdOle" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject" '
                        f'Target="../embeddings/eqe_{rid}.bin"/></Relationships>')
    parts["ppt/slides/_rels/slide1.xml.rels"] = rels.encode("utf-8")
    return zip_bytes(parts)


def word_alternate_content_block(payload: Dict, *, png_rid: str = "rIdPng",
                                 svg_rid: str = "rIdSvg") -> str:
    """An inline paragraph whose run wraps a Choice drawing and a VML fallback picture."""
    n = payload["render"]
    rid = payload["id"]
    pos = n["baseline_half_points"]
    run = word_drawing_inline_run(payload, png_rid=png_rid, svg_rid=svg_rid)
    start = run.index("<w:drawing>")
    end = run.index("</w:drawing>") + len("</w:drawing>")
    drawing = run[start:end]
    shape_id = "eqe_shape_" + rid[3:]
    pict = (
        f'<w:pict><v:shape id="{shape_id}" style="{vml_style(n["width_pt"], n["height_pt"])}" o:ole="">'
        f'<v:imagedata r:id="{png_rid}" o:title=""/></v:shape></w:pict>'
    )
    alt_run = (
        f'<w:r><w:rPr><w:position w:val="{pos}"/></w:rPr>'
        '<mc:AlternateContent>'
        f'<mc:Choice Requires="wps">{drawing}</mc:Choice>'
        f"<mc:Fallback>{pict}</mc:Fallback>"
        "</mc:AlternateContent></w:r>"
    )
    para = f'<w:p><w:r><w:t xml:space="preserve">The roots are </w:t></w:r>{alt_run}</w:p>'
    return (
        "<w:sdt><w:sdtPr>"
        f'<w:tag w:val="{tag_for(rid)}"/>'
        '<w:id w:val="11"/>'
        "</w:sdtPr><w:sdtContent>" + para + "</w:sdtContent></w:sdt>"
    )
