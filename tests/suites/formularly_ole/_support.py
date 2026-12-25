"""Shared helpers for the formularly_ole tests."""
from __future__ import annotations

import io
import os
import struct
import sys
import zipfile
import zlib
from pathlib import Path
from typing import Optional

HERE = Path(__file__).resolve()

def _find_repo_root() -> Optional[Path]:
    for parent in HERE.parents:
        if (parent / "equation_editor" / "eqbridge" / "opc.py").is_file():
            return parent
    return None


REPO_ROOT = _find_repo_root()

# Make both the local package directory and the repository importable.
for candidate in [HERE.parent.parent, REPO_ROOT]:
    if candidate is not None and str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


def sample_dir() -> Optional[Path]:
    """Directory holding the measured Word/PowerPoint example files, if present."""
    candidates = []
    env = os.environ.get("FORMULARLY_SAMPLE_DIR")
    if env:
        candidates.append(Path(env))
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return None


def tiny_png(width: int = 8, height: int = 4, rgb=(20, 60, 120)) -> bytes:
    """Build a small valid RGBA PNG without third-party modules."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    row = b"\x00" + bytes(rgb) + b"\xff" * 0
    raw = bytearray()
    for _ in range(height):
        raw.append(0)
        for _ in range(width):
            raw += bytes(rgb) + b"\xff"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b""))


def sample_record(eq_id: str = "eq_01J9Z8K3M4N5P6Q7R8S9T0V1W2",
                  rev: int = 3, kind: str = "inline") -> dict:
    return {
        "id": eq_id,
        "kind": kind,
        "rev": rev,
        "ast": {
            "version": 1,
            "type": "math",
            "style": "inline" if kind == "inline" else "display",
            "children": [
                {"type": "char", "value": "x", "role": "variable"},
                {"type": "char", "value": "=", "role": "relation"},
                {"type": "template", "template": "frac",
                 "slots": [[{"type": "char", "value": "\u2212b", "role": "operator"}],
                           [{"type": "char", "value": "2a", "role": "variable"}]]},
            ],
        },
        "latex": "x = \\frac{-b}{2a}",
        "style": {"size_pt": 12},
        "numbering": None,
        "source": "editor",
        "semantic_hash": "a" * 64,
        "format_hash": "b" * 64,
        "created": "2026-01-01T00:00:00Z",
        "updated": "2026-01-02T00:00:00Z",
        "anchor": {"paragraph": 0},
        "assets": {},
        "extra": {},
    }


def _zip(parts: dict) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in parts.items():
            if isinstance(data, str):
                data = data.encode("utf-8")
            archive.writestr(name, data)
    return buffer.getvalue()


DOCX_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>
</Types>"""

ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="{target}"/>
</Relationships>"""

DOCX_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>
</Relationships>"""

DOCX_SETTINGS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:compat><w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat>
</w:settings>"""


def make_minimal_docx(anchor_xml: str = "") -> bytes:
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:v="urn:schemas-microsoft-com:vml" '
        'xmlns:o="urn:schemas-microsoft-com:office:office">'
        '<w:body><w:p>'
        '<w:r><w:t xml:space="preserve">The root is </w:t></w:r>'
        + anchor_xml +
        '<w:r><w:t xml:space="preserve">.</w:t></w:r>'
        '</w:p>'
        '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
        'w:header="708" w:footer="708" w:gutter="0"/></w:sectPr>'
        '</w:body></w:document>'
    )
    return _zip({
        "[Content_Types].xml": DOCX_CONTENT_TYPES,
        "_rels/.rels": ROOT_RELS.format(target="word/document.xml"),
        "word/document.xml": document,
        "word/_rels/document.xml.rels": DOCX_RELS,
        "word/settings.xml": DOCX_SETTINGS,
    })


PPTX_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>
<Override PartName="/ppt/slides/slide1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>
</Types>"""

PPTX_PRESENTATION = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst>
<p:sldSz cx="9144000" cy="6858000"/>
<p:notesSz cx="6858000" cy="9144000"/>
</p:presentation>"""

PPTX_PRES_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide1.xml"/>
</Relationships>"""

PPTX_SLIDE_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>"""


def make_minimal_pptx(frame_xml: str = "") -> bytes:
    slide = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
        'xmlns:v="urn:schemas-microsoft-com:vml">'
        '<p:cSld><p:spTree>'
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
        '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        + frame_xml +
        '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>'
    )
    return _zip({
        "[Content_Types].xml": PPTX_CONTENT_TYPES,
        "_rels/.rels": ROOT_RELS.format(target="ppt/presentation.xml"),
        "ppt/presentation.xml": PPTX_PRESENTATION,
        "ppt/_rels/presentation.xml.rels": PPTX_PRES_RELS,
        "ppt/slides/slide1.xml": slide,
        "ppt/slides/_rels/slide1.xml.rels": PPTX_SLIDE_RELS,
    })


# ---------------------------------------------------------------------------
# A hand-built compound file that does not use formularly_ole.cfb
# ---------------------------------------------------------------------------

def handcrafted_cfb() -> bytes:
    """Small version 3 compound file with one mini stream and one big stream.

    Layout: root entry, stream "Beta" (5000 bytes, regular sectors) and
    stream "Alpha" (5 bytes, mini stream).  The directory tree is
    Beta (black) -> right Alpha (red), which is ordered by name length.
    """
    sector = 512
    alpha = b"Hello"
    beta = bytes((i * 7 + 3) & 0xFF for i in range(5000))

    def dirent(name, obj_type, color, left, right, child, start, size, clsid=b"\x00" * 16):
        raw = name.encode("utf-16-le") + b"\x00\x00"
        buf = bytearray(128)
        buf[:len(raw)] = raw
        struct.pack_into("<H", buf, 64, len(raw))
        buf[66] = obj_type
        buf[67] = color
        struct.pack_into("<III", buf, 68, left, right, child)
        buf[80:96] = clsid
        struct.pack_into("<I", buf, 116, start)
        struct.pack_into("<Q", buf, 120, size)
        return bytes(buf)

    nostream = 0xFFFFFFFF
    root = dirent("Root Entry", 5, 0, nostream, nostream, 2, 2, 64,
                  clsid=bytes.fromhex("112233445566778899aabbccddeeff00"))
    alpha_entry = dirent("Alpha", 2, 0, nostream, nostream, nostream, 0, len(alpha))
    beta_entry = dirent("Beta", 2, 1, nostream, 1, nostream, 4, len(beta))
    directory = (root + alpha_entry + beta_entry).ljust(sector, b"\x00")

    beta_sectors = (len(beta) + sector - 1) // sector
    fat = [0xFFFFFFFD, 0xFFFFFFFE, 0xFFFFFFFE, 0xFFFFFFFE]
    fat += [4 + i + 1 for i in range(beta_sectors - 1)] + [0xFFFFFFFE]
    fat += [0xFFFFFFFF] * (sector // 4 - len(fat))
    minifat = [0xFFFFFFFE] + [0xFFFFFFFF] * (sector // 4 - 1)
    mini_stream = alpha.ljust(64, b"\x00").ljust(sector, b"\x00")
    beta_data = beta.ljust(beta_sectors * sector, b"\x00")

    header = bytearray(512)
    header[0:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    struct.pack_into("<HHHHH", header, 0x18, 0x003E, 3, 0xFFFE, 9, 6)
    struct.pack_into("<IIIIIIIII", header, 0x28, 0, 1, 1, 0, 4096, 3, 1,
                     0xFFFFFFFE, 0)
    difat = [0] + [0xFFFFFFFF] * 108
    struct.pack_into("<109I", header, 0x4C, *difat)

    return (bytes(header) + struct.pack("<128I", *fat) + directory
            + mini_stream + struct.pack("<128I", *minifat) + beta_data)
