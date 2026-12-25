"""Reading picture-container payloads (schema + render) through the clipboard layer."""
from __future__ import annotations

import json
import struct
import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from support import make_png, picture_payload, sample_payload

from equation_editor.formularly_clipboard import (
    EquationPayload,
    build_flavours,
    content_hash,
    formats,
    html_clip,
    parse_flavours,
    pngmeta,
    svgmeta,
)


def _png_with_text(keyword: str, text: bytes) -> bytes:
    base = make_png()
    chunks = pngmeta.parse_chunks(base)
    data = keyword.encode("latin-1") + b"\x00" + text
    crc = zlib.crc32(b"tEXt" + data) & 0xFFFFFFFF
    chunk = struct.pack(">I", len(data)) + b"tEXt" + data + struct.pack(">I", crc)
    return pngmeta.PNG_SIGNATURE + chunks[0].raw + chunk + b"".join(c.raw for c in chunks[1:])


class PicturePayloadTests(unittest.TestCase):
    def setUp(self):
        self.raw = picture_payload()
        self.payload = EquationPayload.from_dict(self.raw)
        self.json_bytes = json.dumps(self.raw).encode("utf-8")

    def test_fields_and_derived_size(self):
        self.assertEqual(self.payload.id, "eq_PICTURE00001")
        self.assertEqual(self.payload.rev, 4)
        self.assertEqual(self.payload.kind, "inline")
        self.assertEqual(self.payload.size,
                         {"width": 96.3, "height": 34.6, "baseline": 12.0, "unit": "pt"})
        self.assertEqual(self.payload.latex, "x=\\frac{a}{b}")
        self.assertEqual(self.payload.metadata["alt"], "x over b")
        self.assertEqual(self.payload.sha256, content_hash(self.payload.ast, self.payload.kind))
        self.assertEqual(self.payload.extra["schema"], "formularly.equation.picture/1")
        self.assertEqual(self.payload.extra["render"]["dpi"], 300)
        self.assertEqual(self.payload.extra["pictureSeal"], "c" * 64)
        self.assertEqual(self.payload.extra["ast_sha256"], "b" * 64)

    def test_roundtrip_keeps_picture_fields(self):
        again = EquationPayload.from_json(self.payload.to_json())
        self.assertEqual(again.extra["render"], self.raw["render"])
        self.assertEqual(again.extra["pictureSeal"], "c" * 64)
        self.assertEqual(again.to_dict()["ast"], self.raw["ast"])
        self.assertEqual(again.size, self.payload.size)

    def test_png_keyword_from_picture_containers(self):
        attached = pngmeta.attach_png_payload(make_png(), self.json_bytes, keyword="formularly.equation")
        parsed = parse_flavours({formats.MIME_PNG: attached})
        self.assertEqual(parsed.payload.id, "eq_PICTURE00001")
        self.assertEqual(parsed.payload.size, self.payload.size)
        self.assertEqual(parsed.source, "png-itxt")

    def test_metrics_chunk_is_not_a_payload(self):
        metrics = _png_with_text("formularly.metrics", b'{"width_pt":96.3,"dpi":300}')
        self.assertIsNone(pngmeta.extract_png_payload(metrics))
        self.assertIsNone(parse_flavours({formats.MIME_PNG: metrics}).payload)

    def test_svg_metadata_raw_json(self):
        token = json.dumps(self.raw)
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="96.3pt" height="34.6pt">'
               '<metadata id="formularly-equation">%s</metadata><path d="M0 0"/></svg>' % token)
        self.assertEqual(svgmeta.extract_svg_payload(svg), self.json_bytes)
        parsed = parse_flavours({formats.MIME_SVG: svg.encode("utf-8")})
        self.assertEqual(parsed.payload.id, "eq_PICTURE00001")
        self.assertEqual(parsed.source, "svg-metadata")

    def test_alt_text_prefers_alt_when_no_description_or_title(self):
        payload = self.payload.copy()
        payload.metadata.pop("title", None)
        fragment = html_clip.build_html_fragment(
            payload.to_dict(), payload.to_json_bytes(), png_bytes=make_png())
        self.assertIn('alt="x over b"', fragment)
        self.assertEqual(html_clip.extract_html(fragment).payload_bytes, payload.to_json_bytes())

    def test_clipboard_roundtrip_after_picture_adoption(self):
        flavours = build_flavours(self.payload)
        parsed = parse_flavours(flavours)
        self.assertEqual(parsed.payload, self.payload)
        self.assertEqual(parsed.source, "json")


if __name__ == "__main__":
    unittest.main()
