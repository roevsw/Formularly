"""Shared builders for synthetic OOXML and picture fixtures."""
from __future__ import annotations

import io
import json
import struct
import sys
import zipfile
import zlib
from pathlib import Path

MODULE_DIR = Path(__file__).resolve().parents[3]
if str(MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(MODULE_DIR))


def find_repo_root():
    for candidate in [MODULE_DIR, *MODULE_DIR.parents]:
        if (candidate / "equation_editor" / "eqbridge" / "__init__.py").is_file():
            return candidate
    return None


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
MEQ_NS = "urn:openmath:eq:1"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
PR_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

CT_RELS = "application/vnd.openxmlformats-package.relationships+xml"
CT_DOCX_MAIN = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
CT_PPTX_MAIN = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
CT_SLIDE = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
CT_OLE = "application/vnd.openxmlformats-officedocument.oleObject"


def sample_ast(text="x"):
    return {"version": 1, "type": "math", "style": "inline",
            "children": [{"type": "char", "value": text, "role": "variable"}]}


def sample_record(**overrides):
    record = {
        "id": "eq_0123456789AB",
        "rev": 2,
        "kind": "inline",
        "source": "editor",
        "ast": sample_ast(),
        "meta": {"width": 20.0, "height": 10.0, "baseline": 3.0},
    }
    record.update(overrides)
    return record


# ---------------------------------------------------------------------------
# PNG fixtures
# ---------------------------------------------------------------------------

def png_chunk(ctype: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)


def build_png(*, width: int = 1, height: int = 1, extra_chunks=(),
              text_chunks=(), idat: bytes = b"\x00\x00\x00\x00\x00") -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    parts = [b"\x89PNG\r\n\x1a\n", png_chunk(b"IHDR", ihdr)]
    for keyword, text, kind in text_chunks:
        raw_keyword = keyword.encode("latin-1")
        if kind == "tEXt":
            parts.append(png_chunk(b"tEXt", raw_keyword + b"\x00" + text.encode("latin-1")))
        elif kind == "zTXt":
            parts.append(png_chunk(b"zTXt", raw_keyword + b"\x00\x00" + zlib.compress(text.encode("latin-1"))))
        elif kind == "iTXt":
            parts.append(png_chunk(b"iTXt", raw_keyword + b"\x00\x00\x00\x00\x00" + text.encode("utf-8")))
        elif kind == "iTXt+":
            parts.append(png_chunk(b"iTXt", raw_keyword + b"\x00\x01\x00\x00\x00" + zlib.compress(text.encode("utf-8"))))
        else:
            raise ValueError(kind)
    for ctype, data in extra_chunks:
        parts.append(png_chunk(ctype, data))
    parts.append(png_chunk(b"IDAT", zlib.compress(idat)))
    parts.append(png_chunk(b"IEND", b""))
    return b"".join(parts)


# ---------------------------------------------------------------------------
# Package fixtures
# ---------------------------------------------------------------------------

def content_types_xml(*, defaults=None, overrides=None) -> str:
    defs = {"rels": CT_RELS, "xml": "application/xml", "png": "image/png",
            "svg": "image/svg+xml"}
    if defaults:
        defs.update(defaults)
    items = "".join(
        f'<Default Extension="{ext}" ContentType="{ctype}"/>' for ext, ctype in defs.items()
    )
    ov = overrides or {}
    ov_items = "".join(
        f'<Override PartName="{name}" ContentType="{ctype}"/>' for name, ctype in ov.items()
    )
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Types xmlns="{CT_NS}">{items}{ov_items}</Types>')


def rels_xml(entries=()) -> str:
    items = []
    for rid, rel_type, target, mode in entries:
        extra = f' TargetMode="{mode}"' if mode else ""
        items.append(f'<Relationship Id="{rid}" Type="{rel_type}" Target="{target}"{extra}/>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{PR_NS}">{"".join(items)}</Relationships>')


def docx_document_xml(body_inner: str = "") -> str:
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:document xmlns:w="{W_NS}" xmlns:m="{M_NS}" xmlns:r="{R_NS}" '
            'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
            'xmlns:v="urn:schemas-microsoft-com:vml" '
            'xmlns:o="urn:schemas-microsoft-com:office:office">'
            f'<w:body>{body_inner}<w:sectPr/></w:body></w:document>')


def pptx_slide_xml(inner: str = "") -> str:
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<p:sld xmlns:p="{P_NS}" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            f'xmlns:r="{R_NS}">'
            f'<p:cSld><p:spTree>{inner}</p:spTree></p:cSld></p:sld>')


def customxml_equations_xml(records, *, sha256_for=None, include_sha=False) -> str:
    """Build a ``meq:equations`` part from record dicts.

    ``sha256_for`` maps an id to a digest written as ``<meq:sha256>``.
    """
    items = []
    for rec in records:
        attrs = [f'id="{rec.get("id", "")}"', f'kind="{rec.get("kind", "display")}"',
                 f'rev="{rec.get("rev", 1)}"']
        for key in ("source", "created", "updated"):
            if key in rec:
                attrs.append(f'{key}="{rec[key]}"')
        children = [f'<meq:ast><![CDATA[{json.dumps(rec.get("ast", {}), ensure_ascii=False)}]]></meq:ast>']
        for key in ("meta", "style", "numbering", "anchor", "assets", "extra"):
            if key in rec and rec[key] is not None:
                children.append(
                    f'<meq:{key}><![CDATA[{json.dumps(rec[key], ensure_ascii=False)}]]></meq:{key}>')
        if rec.get("latex"):
            children.append(f'<meq:latex>{rec["latex"]}</meq:latex>')
        if rec.get("semantic_hash") or rec.get("format_hash"):
            children.append(
                f'<meq:hashes semantic="{rec.get("semantic_hash", "")}" '
                f'format="{rec.get("format_hash", "")}"/>')
        if include_sha and sha256_for is not None:
            digest = sha256_for.get(rec.get("id"))
            if digest:
                children.append(f'<meq:sha256>{digest}</meq:sha256>')
        items.append(f'<meq:equation {" ".join(attrs)}>{"".join(children)}</meq:equation>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<meq:equations xmlns:meq="{MEQ_NS}" version="1">{"".join(items)}</meq:equations>')


def make_package(parts, *, name_map=None) -> bytes:
    """Write a deterministic ZIP package from ``{part_name: bytes|str}``."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for part_name, data in parts.items():
            if isinstance(data, str):
                data = data.encode("utf-8")
            info = zipfile.ZipInfo(part_name, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data)
    return buf.getvalue()


def make_docx(*, body: str = "", extra_parts=None, rels=(), overrides=None) -> bytes:
    parts = {}
    ov = {"/word/document.xml": CT_DOCX_MAIN}
    if overrides:
        ov.update(overrides)
    parts["[Content_Types].xml"] = content_types_xml(overrides=ov)
    parts["_rels/.rels"] = rels_xml([("rId1",
                                      "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
                                      "word/document.xml", None)])
    parts["word/document.xml"] = docx_document_xml(body)
    if rels:
        parts["word/_rels/document.xml.rels"] = rels_xml(rels)
    for part_name, data in (extra_parts or {}).items():
        parts[part_name] = data
    return make_package(parts)


def make_pptx(*, slide_inner: str = "", extra_parts=None, rels=()) -> bytes:
    parts = {
        "[Content_Types].xml": content_types_xml(overrides={
            "/ppt/slides/slide1.xml": CT_SLIDE,
            "/ppt/presentation.xml": CT_PPTX_MAIN,
        }),
        "_rels/.rels": rels_xml([("rId1",
                                  "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
                                  "ppt/presentation.xml", None)]),
        "ppt/presentation.xml": ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                                 f'<p:presentation xmlns:p="{P_NS}" '
                                 f'xmlns:r="{R_NS}"><p:sldIdLst/></p:presentation>'),
        "ppt/slides/slide1.xml": pptx_slide_xml(slide_inner),
    }
    if rels:
        parts["ppt/slides/_rels/slide1.xml.rels"] = rels_xml(rels)
    for part_name, data in (extra_parts or {}).items():
        parts[part_name] = data
    return make_package(parts)
