"""Shared fixtures for the clipboard package tests."""
from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor.formularly_clipboard import EquationPayload  # noqa: E402

FIXED_ID = "eq_ABC123456789"
FIXED_CREATED = "2026-01-02T03:04:05Z"
FIXED_UPDATED = "2026-01-03T04:05:06Z"


def sample_ast(kind: str = "inline", *, rich: bool = False) -> dict:
    """A small but representative editor AST."""
    children = [
        {"type": "char", "value": "x", "role": "variable"},
        {"type": "char", "value": "=", "role": "relation"},
        {
            "type": "template",
            "template": "frac",
            "slots": [
                [
                    {"type": "char", "value": "a", "role": "variable"},
                    {"type": "char", "value": "\u2264", "role": "relation"},
                    {"type": "char", "value": "b", "role": "variable"},
                ],
                [
                    {"type": "char", "value": "2", "role": "number"},
                    {"type": "char", "value": "a", "role": "variable"},
                ],
            ],
        },
    ]
    if rich:
        children.extend([
            {"type": "space", "width": "thin"},
            {"type": "char", "value": "\u222b", "role": "operator"},
            {"type": "template", "template": "root", "slots": [
                [{"type": "text", "text": "\\u00b1 \u221e", "role": "text"}],
                [{"type": "char", "value": "3", "role": "number"}],
            ]},
            {"type": "chem-structure", "props": {"smiles": "CCO"}},
            {"type": "char", "value": "\U0001d465", "role": "variable"},
        ])
    return {"version": 1, "type": "math", "style": kind, "children": children}


def sample_payload(kind: str = "inline", *, rich: bool = False, size: bool = True) -> EquationPayload:
    kwargs = dict(
        id=FIXED_ID,
        rev=2,
        kind=kind,
        latex="x=\\frac{a \\le b}{2a}" if not rich else "x=\\frac{a \\le b}{2a} + \\int \\sqrt[3]{\\pm \\infty}",
        metadata={"title": "Quadratic formula", "description": "x equals a over b"},
        source="editor",
        created=FIXED_CREATED,
        updated=FIXED_UPDATED,
        style={"font": "STIX"},
        numbering={"format": "(1)"},
    )
    if size:
        kwargs["size"] = {"width": 42.5, "height": 22.0, "baseline": 6.5}
    return EquationPayload.create(sample_ast(kind, rich=rich), **kwargs)


def make_png(width: int = 2, height: int = 2, rgb=(200, 100, 50)) -> bytes:
    """A valid tiny RGB PNG with no external dependencies."""
    signature = b"\x89PNG\r\n\x1a\n"

    def chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    rows = bytearray()
    for _ in range(height):
        rows.append(0)
        rows.extend(bytes(rgb) * width)
    return (signature + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(rows)))
            + chunk(b"IEND", b""))


def make_svg(width: str = "42.5pt", height: str = "22pt", view_box: str = "0 0 42.5 22") -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<svg xmlns="http://www.w3.org/2000/svg" width="%s" height="%s" viewBox="%s">'
        '<title>Equation</title>'
        '<g id="formula"><text x="0" y="16">x = a / b</text></g>'
        '</svg>\n' % (width, height, view_box)
    ).encode("utf-8")


def picture_payload(kind: str = "inline") -> dict:
    """An equation payload in the picture-container schema (schema + render)."""
    return {
        "schema": "formularly.equation.picture/1",
        "version": 1,
        "format": "formularly-equation",
        "id": "eq_PICTURE00001",
        "rev": 4,
        "kind": kind,
        "source": "editor",
        "created": FIXED_CREATED,
        "updated": FIXED_UPDATED,
        "ast": sample_ast(kind),
        "ast_sha256": "b" * 64,
        "latex": "x=\\frac{a}{b}",
        "style": {"font": "STIX"},
        "numbering": None,
        "semantic_hash": "",
        "format_hash": "",
        "anchor": {},
        "assets": {},
        "extra": {},
        "metadata": {"title": "Picture title", "alt": "x over b"},
        "render": {
            "width_pt": 96.3, "height_pt": 34.6, "depth_pt": 12.0,
            "dpi": 300, "px_width": 401, "px_height": 144,
        },
        "sha256": "c" * 64,
    }
