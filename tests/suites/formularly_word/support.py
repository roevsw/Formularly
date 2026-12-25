"""Shared fixtures for the Word automation tests."""
from __future__ import annotations

import base64
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor.formularly_word import payload as P  # noqa: E402
from equation_editor.formularly_word import rendering as RND  # noqa: E402


def png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def make_png(width: int = 8, height: int = 4, color: bytes = b"\x40\x80\xc0\xff") -> bytes:
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    row = b"\x00" + color * width
    raw = b"".join(row for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", header)
        + png_chunk(b"IDAT", zlib.compress(raw))
        + png_chunk(b"IEND", b"")
    )


def make_svg(width_pt: float = 96.0, height_pt: float = 35.0, color: str = "#111111") -> bytes:
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_pt}pt" height="{height_pt}pt" '
        f'viewBox="0 0 {width_pt} {height_pt}">'
        f'<rect width="{width_pt}" height="{height_pt}" fill="{color}"/></svg>'
    ).encode("utf-8")


class TestRenderer:
    """Deterministic renderer: returns the supplied picture bytes and metrics."""

    def __init__(self, *, width_pt: float = 96.0, height_pt: float = 35.0,
                 baseline_pt: float = 12.0, png: bytes | None = None,
                 svg: bytes | None = None, alt: str = "x squared"):
        self.width_pt = width_pt
        self.height_pt = height_pt
        self.baseline_pt = baseline_pt
        self.png = make_png() if png is None else png
        self.svg = make_svg(width_pt, height_pt) if svg is None else svg
        self.alt = alt
        self.calls = []

    def __call__(self, payload, *, display=None, font_size_pt=12.0, dpi=300, color="#000000"):
        self.calls.append({
            "id": payload.id, "display": display, "font_size_pt": font_size_pt,
            "dpi": dpi, "color": color,
        })
        return RND.RenderedAsset(
            svg=self.svg,
            png=self.png,
            width_pt=self.width_pt,
            height_pt=self.height_pt,
            baseline_pt=self.baseline_pt,
            font_size_pt=font_size_pt,
            dpi=dpi,
            alt=self.alt,
        )


def sample_payload(*, display: bool = False, eq_id: str | None = None, latex: str = "x^2 + y^2 = z^2") -> P.EquationPayload:
    ast = {
        "version": 1,
        "type": "math",
        "style": "display" if display else "inline",
        "children": [
            {"type": "char", "value": "x", "role": "variable", "props": {"script": "italic"}},
            {"type": "template", "template": "scripts", "props": {"hasSup": True},
             "slots": [[{"type": "char", "value": "x", "role": "variable"}],
                       [],
                       [{"type": "char", "value": "2", "role": "number"}]]},
            {"type": "char", "value": "\u03b1", "role": "variable"},
        ],
        "metadata": {"title": "Pythagoras", "tags": ["geometry", "\u2192"]},
    }
    return P.EquationPayload.new(
        ast,
        latex=latex,
        display=display,
        language="x squared plus y squared equals z squared",
        metrics=P.Metrics(width_pt=96.0, height_pt=35.0, baseline_pt=12.0, font_size_pt=12.0, dpi=600),
        id=eq_id,
    )


def png_b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def omml_stub(payload, display: bool) -> str:
    inner = "<m:oMathPara><m:oMath><m:r><m:t>converted</m:t></m:r></m:oMath></m:oMathPara>" if display else \
        "<m:oMath><m:r><m:t>converted</m:t></m:r></m:oMath>"
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:p xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
        + inner + "</w:p>"
    )
