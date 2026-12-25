"""PNG text-chunk metadata carrier tests."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import struct
import unittest
import zlib

from support import sample_payload

from equation_editor.formularly_clipboard import pngmeta
from equation_editor.formularly_clipboard.payload import b64url_encode
from support import make_png


def _chunk(ctype: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)


def _raw_png_with_text(chunk_type: bytes, keyword: str, text: bytes) -> bytes:
    base = make_png()
    chunks = pngmeta.parse_chunks(base)
    if chunk_type == b"tEXt":
        data = keyword.encode("latin-1") + b"\x00" + text
    elif chunk_type == b"zTXt":
        data = keyword.encode("latin-1") + b"\x00" + b"\x00" + zlib.compress(text, 9)
    else:  # iTXt compressed
        data = keyword.encode("latin-1") + b"\x00" + b"\x01\x00" + b"\x00" + b"\x00" + zlib.compress(text, 9)
    out = [pngmeta.PNG_SIGNATURE, chunks[0].raw, _chunk(chunk_type, data)]
    out.extend(c.raw for c in chunks[1:])
    return b"".join(out)


class PngMetaTests(unittest.TestCase):
    def setUp(self):
        self.payload_bytes = sample_payload().to_json_bytes()
        self.png = make_png(3, 2)

    def test_attach_extract_roundtrip(self):
        attached = pngmeta.attach_png_payload(self.png, self.payload_bytes)
        self.assertTrue(attached.startswith(pngmeta.PNG_SIGNATURE))
        self.assertEqual(pngmeta.extract_png_payload(attached), self.payload_bytes)
        self.assertEqual(pngmeta.png_dimensions(attached), (3, 2))
        info = pngmeta.png_info(attached)
        self.assertEqual(info["chunks"], ["IHDR", "iTXt", "IDAT", "IEND"])
        self.assertEqual(info["text_keywords"], ["Formularly"])

    def test_attach_keeps_picture_bytes_identical(self):
        original = pngmeta.parse_chunks(self.png)
        attached = pngmeta.parse_chunks(pngmeta.attach_png_payload(self.png, self.payload_bytes))
        untouched = [c for c in attached if c.type != b"iTXt"]
        self.assertEqual([c.type for c in untouched], [c.type for c in original])
        for before, after in zip(original, untouched):
            self.assertEqual(after.raw, before.raw)
        self.assertEqual([c.raw for c in original if c.type == b"IDAT"],
                         [c.raw for c in attached if c.type == b"IDAT"])

    def test_attach_is_idempotent_and_replaces_previous_payload(self):
        first = pngmeta.attach_png_payload(self.png, self.payload_bytes)
        second = pngmeta.attach_png_payload(first, self.payload_bytes)
        self.assertEqual(first, second)
        other = b'{"format":"formularly-equation","other":true}'
        replaced = pngmeta.attach_png_payload(first, other)
        self.assertEqual(pngmeta.extract_png_payload(replaced), other)
        self.assertEqual(len([c for c in pngmeta.parse_chunks(replaced) if c.type == b"iTXt"]), 1)

    def test_strip_returns_original_bytes(self):
        attached = pngmeta.attach_png_payload(self.png, self.payload_bytes)
        self.assertEqual(pngmeta.strip_png_payload(attached), self.png)

    def test_extract_absent_returns_none(self):
        self.assertIsNone(pngmeta.extract_png_payload(self.png))
        self.assertFalse(pngmeta.has_png_payload(self.png))

    def test_bad_inputs_raise_or_return_none(self):
        with self.assertRaises(pngmeta.PngFormatError):
            pngmeta.parse_chunks(b"not a png")
        with self.assertRaises(pngmeta.PngFormatError):
            pngmeta.parse_chunks(pngmeta.PNG_SIGNATURE + b"\x00\x00")
        attached = pngmeta.attach_png_payload(self.png, self.payload_bytes)
        corrupt = bytearray(attached)
        idat_index = attached.find(b"IDAT")
        corrupt[idat_index + 4] ^= 0xFF
        with self.assertRaises(pngmeta.PngFormatError):
            pngmeta.parse_chunks(bytes(corrupt))
        self.assertIsNone(pngmeta.extract_png_payload(bytes(corrupt)))

    def test_reads_text_chunk_variants(self):
        token = b64url_encode(self.payload_bytes).encode("ascii")
        for chunk_type in (b"tEXt", b"zTXt", b"iTXt"):
            raw = _raw_png_with_text(chunk_type, "Formularly", token)
            self.assertEqual(pngmeta.extract_png_payload(raw), self.payload_bytes, chunk_type)

    def test_keyword_variants(self):
        token = b64url_encode(self.payload_bytes).encode("ascii")
        for keyword in ("Formularly", "formularly equation", "Formularly/1"):
            raw = _raw_png_with_text(b"tEXt", keyword, token)
            self.assertEqual(pngmeta.extract_png_payload(raw), self.payload_bytes, keyword)
        other = _raw_png_with_text(b"tEXt", "Comment", token)
        self.assertIsNone(pngmeta.extract_png_payload(other))

    def test_raw_json_text_chunk_is_accepted(self):
        raw = _raw_png_with_text(b"tEXt", "Formularly", self.payload_bytes)
        self.assertEqual(pngmeta.extract_png_payload(raw), self.payload_bytes)

    def test_png_info_fields(self):
        info = pngmeta.png_info(self.png)
        self.assertEqual((info["width"], info["height"]), (3, 2))
        self.assertEqual(info["bit_depth"], 8)
        self.assertEqual(info["colour_type"], 2)
        self.assertIn("IDAT", info["chunks"])

    def test_pillow_opens_attached_picture(self):
        try:
            from PIL import Image  # type: ignore
        except Exception:  # pragma: no cover - optional dependency
            self.skipTest("Pillow is not installed")
        import io
        attached = pngmeta.attach_png_payload(self.png, self.payload_bytes)
        image = Image.open(io.BytesIO(attached))
        image.load()
        self.assertEqual(image.size, (3, 2))
        self.assertEqual(image.getpixel((0, 0)), (200, 100, 50))


if __name__ == "__main__":
    unittest.main()
