"""Small in-memory .docx/.pptx builders used by the package audit tests."""
from __future__ import annotations

import io
import zipfile

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
PIC_NS = "http://schemas.openxmlformats.org/drawingml/2006/picture"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
O_NS = "urn:schemas-microsoft-com:office:office"
V_NS = "urn:schemas-microsoft-com:vml"

PNG_BYTES = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
             b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
             b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82")


def _rels_xml(rels):
    items = []
    for rid, (rtype, target) in rels.items():
        items.append(f'<Relationship Id="{rid}" Type="{rtype}" Target="{target}"/>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'{"".join(items)}</Relationships>')


def _zip_bytes(parts):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in parts.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _docx_parts(body_xml, rels=None, media_names=("media/formularly-eq-1.png",),
                embedding_names=("embeddings/oleObject1.bin",)):
    rels = rels or {}
    parts = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Default Extension="png" ContentType="image/png"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '</Types>'),
        "_rels/.rels": _rels_xml({
            "rId1": ("http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument", "word/document.xml"),
        }),
        "word/document.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:document xmlns:w="{W_NS}" xmlns:wp="{WP_NS}" xmlns:pic="{PIC_NS}" '
            f'xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:o="{O_NS}" xmlns:v="{V_NS}">'
            f"<w:body>{body_xml}<w:sectPr/></w:body></w:document>"),
        "word/_rels/document.xml.rels": _rels_xml(rels),
    }
    for name in media_names:
        parts["word/" + name] = PNG_BYTES
    for name in embedding_names:
        parts["word/" + name] = b"OLE-PLACEHOLDER"
    return parts


def make_docx(body_xml, rels=None, **kwargs):
    return _zip_bytes(_docx_parts(body_xml, rels=rels, **kwargs))


def drawing_run(docpr_id="1", name="Formularly Equation 1",
                descr="x equals 1 over 2.", rel_id="rId1",
                cnvpr_descr=None):
    cnv_descr = descr if cnvpr_descr is None else cnvpr_descr
    return (
        '<w:p><w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">'
        '<wp:extent cx="914400" cy="457200"/>'
        f'<wp:docPr id="{docpr_id}" name="{name}" descr="{descr}" title="x = 1/2"/>'
        f'<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        f'<pic:pic><pic:nvPicPr><pic:cNvPr id="0" name="{name}" descr="{cnv_descr}"/>'
        f'<pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="{rel_id}"/></pic:blipFill>'
        f'<pic:spPr/></pic:pic></a:graphicData></a:graphic>'
        '</wp:inline></w:drawing></w:r></w:p>'
    )


def vml_run(alt="x equals 1 over 2.", shape_id="s1", image_rel="rId1",
            ole_rel="rId2", prog_id="Formularly.Equation", title=""):
    alt_attr = f' alt="{alt}"' if alt is not None else ""
    return (
        f'<w:p><w:r><w:object w:dxaOrig="1920" w:dyaOrig="700">'
        f'<v:shape id="{shape_id}" type="#_x0000_t75" style="width:96pt;height:35pt"{alt_attr}>'
        f'<v:imagedata r:id="{image_rel}" o:title="{title}"/></v:shape>'
        f'<o:OLEObject Type="Embed" ProgID="{prog_id}" ShapeID="{shape_id}" '
        f'DrawAspect="Content" ObjectID="_1" r:id="{ole_rel}"/>'
        '</w:object></w:r></w:p>'
    )


def docx_rels(image="media/formularly-eq-1.png", embedding="embeddings/oleObject1.bin"):
    return {
        "rId1": ("http://schemas.openxmlformats.org/officeDocument/2006/relationships/image", image),
        "rId2": ("http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject", embedding),
    }


def _pptx_parts(slide_xml, rels=None, media_names=("media/formularly-eq-1.png",)):
    rels = rels or {}
    parts = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Default Extension="png" ContentType="image/png"/>'
            '<Override PartName="/ppt/slides/slide1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
            '</Types>'),
        "_rels/.rels": _rels_xml({
            "rId1": ("http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument", "ppt/presentation.xml"),
        }),
        "ppt/presentation.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<p:presentation xmlns:p="{P_NS}" xmlns:r="{R_NS}"><p:sldIdLst/></p:presentation>'),
        "ppt/slides/slide1.xml": slide_xml,
        "ppt/slides/_rels/slide1.xml.rels": _rels_xml(rels),
    }
    for name in media_names:
        parts["ppt/" + name] = PNG_BYTES
    return parts


def make_pptx(slide_xml, rels=None, **kwargs):
    return _zip_bytes(_pptx_parts(slide_xml, rels=rels, **kwargs))


def slide_with_picture(cnvpr_id="2", name="Formularly Equation 1",
                       descr="x equals 1 over 2.", rel_id="rId1"):
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<p:sld xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}"><p:cSld><p:spTree>'
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr/>'
        '<p:pic><p:nvPicPr>'
        f'<p:cNvPr id="{cnvpr_id}" name="{name}" descr="{descr}"/>'
        '<p:cNvPicPr/><p:nvPr/></p:nvPicPr>'
        f'<p:blipFill><a:blip r:embed="{rel_id}"/></p:blipFill><p:spPr/>'
        '</p:pic></p:spTree></p:cSld></p:sld>')


def pptx_rels(image="../media/formularly-eq-1.png"):
    return {
        "rId1": ("http://schemas.openxmlformats.org/officeDocument/2006/relationships/image", image),
    }
