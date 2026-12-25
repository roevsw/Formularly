from __future__ import annotations

import struct
import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

from equation_editor.eqguard.canonical import canonical_json, seal_payload
from equation_editor.eqguard.errors import ImageError
from equation_editor.eqguard.limits import PayloadLimits, PngLimits
from equation_editor.eqguard.pngsafe import PngText, extract_png_payloads, inspect_png


class PngInspectTests(unittest.TestCase):
    def test_plain_png_facts(self):
        data = helpers.build_png(width=37, height=19)
        info = inspect_png(data)
        self.assertEqual((info.width, info.height), (37, 19))
        self.assertEqual((info.bit_depth, info.color_type), (8, 6))
        self.assertEqual(info.texts, [])
        self.assertEqual(info.chunks, 3)

    def test_dpi_from_phys_chunk(self):
        phys = struct.pack(">IIB", 11811, 11811, 1)  # 300 dpi
        data = helpers.build_png(extra_chunks=[(b"pHYs", phys)])
        self.assertEqual(inspect_png(data).dpi, 300)

    def test_text_chunk_variants(self):
        data = helpers.build_png(text_chunks=[
            ("Plain", "caf\xe9", "tEXt"),
            ("Zed", "compressed text", "zTXt"),
            ("ITxt", "unicode \u03c0", "iTXt"),
            ("ITxtZ", "zipped \u221a", "iTXt+"),
        ])
        info = inspect_png(data)
        self.assertEqual([t.keyword for t in info.texts], ["Plain", "Zed", "ITxt", "ITxtZ"])
        self.assertEqual([t.chunk for t in info.texts], ["tEXt", "zTXt", "iTXt", "iTXt"])
        self.assertEqual(info.texts[0].text, "caf\xe9")
        self.assertEqual(info.texts[3].text, "zipped \u221a")

    def test_payload_extraction_tEXt_iTXt_zTXt(self):
        sealed = canonical_json(seal_payload(helpers.sample_record()))
        for kind in ("tEXt", "zTXt", "iTXt", "iTXt+"):
            data = helpers.build_png(text_chunks=[("Formularly", sealed.decode("utf-8"), kind)])
            info, payloads = extract_png_payloads(data)
            self.assertEqual(len(payloads), 1, kind)
            text, verdict = payloads[0]
            self.assertIsInstance(text, PngText)
            self.assertEqual(verdict.status, "own", kind)
            self.assertEqual(verdict.integrity, "verified")
            self.assertEqual(verdict.id, "eq_0123456789AB")

    def test_tampered_payload_is_reported(self):
        sealed = seal_payload(helpers.sample_record())
        sealed["ast"]["children"][0]["value"] = "y"
        data = helpers.build_png(text_chunks=[("Formularly", canonical_json(sealed).decode(), "iTXt")])
        _, payloads = extract_png_payloads(data)
        self.assertEqual(payloads[0][1].status, "tampered")

    def test_non_payload_text_is_ignored_by_default(self):
        data = helpers.build_png(text_chunks=[("Software", "Some editor", "tEXt")])
        _, payloads = extract_png_payloads(data)
        self.assertEqual(payloads, [])
        _, payloads = extract_png_payloads(data, keywords=["Formularly"])
        self.assertEqual(payloads, [])

    def test_keyword_filter_marks_non_json_text(self):
        data = helpers.build_png(text_chunks=[("Formularly", "see attached", "tEXt")])
        _, payloads = extract_png_payloads(data, keywords=["formularly"])
        self.assertEqual(len(payloads), 1)
        self.assertEqual(payloads[0][1].status, "unknown")


class PngErrorTests(unittest.TestCase):
    def test_bad_signature(self):
        with self.assertRaises(ImageError) as ctx:
            inspect_png(b"not a png at all")
        self.assertEqual(ctx.exception.code, "png.signature")
        with self.assertRaises(ImageError) as ctx:
            inspect_png("text")
        self.assertEqual(ctx.exception.code, "png.invalid_input")

    def test_crc_mismatch(self):
        data = bytearray(helpers.build_png())
        data[20] ^= 0xFF
        with self.assertRaises(ImageError) as ctx:
            inspect_png(bytes(data))
        self.assertEqual(ctx.exception.code, "png.crc")

    def test_truncated_stream(self):
        data = helpers.build_png()
        with self.assertRaises(ImageError) as ctx:
            inspect_png(data[:-8])
        self.assertEqual(ctx.exception.code, "png.truncated")

    def test_missing_idat_or_iend(self):
        ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
        no_idat = b"\x89PNG\r\n\x1a\n" + helpers.png_chunk(b"IHDR", ihdr) + helpers.png_chunk(b"IEND", b"")
        with self.assertRaises(ImageError) as ctx:
            inspect_png(no_idat)
        self.assertEqual(ctx.exception.code, "png.truncated")

    def test_dimensions_and_header_checks(self):
        big = helpers.build_png(width=40000, height=1)
        with self.assertRaises(ImageError) as ctx:
            inspect_png(big)
        self.assertEqual(ctx.exception.code, "png.dimensions")
        bad_header = b"\x89PNG\r\n\x1a\n" + helpers.png_chunk(
            b"IHDR", struct.pack(">IIBBBBB", 1, 1, 3, 6, 0, 0, 0))
        with self.assertRaises(ImageError) as ctx:
            inspect_png(bad_header)
        self.assertEqual(ctx.exception.code, "png.header_invalid")

    def test_chunk_limits(self):
        data = helpers.build_png(text_chunks=[("A", "x" * 500, "tEXt")])
        with self.assertRaises(ImageError) as ctx:
            inspect_png(data, PngLimits(max_chunk_bytes=100))
        self.assertEqual(ctx.exception.code, "png.chunk_too_large")
        with self.assertRaises(ImageError) as ctx:
            inspect_png(data, PngLimits(max_chunks=2))
        self.assertEqual(ctx.exception.code, "png.too_many_chunks")
        with self.assertRaises(ImageError) as ctx:
            inspect_png(data, PngLimits(max_bytes=50))
        self.assertEqual(ctx.exception.code, "png.too_large")

    def test_ztxt_and_itxt_decompression_bombs_are_bounded(self):
        bomb = zlib.compress(b"A" * 200000)
        ztxt = b"\x89PNG\r\n\x1a\n" + helpers.png_chunk(
            b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)) + helpers.png_chunk(
            b"zTXt", b"K\x00\x00" + bomb) + helpers.png_chunk(b"IDAT", b"") + helpers.png_chunk(b"IEND", b"")
        with self.assertRaises(ImageError) as ctx:
            inspect_png(ztxt, PngLimits(max_text_bytes=100))
        self.assertEqual(ctx.exception.code, "png.text_too_large")
        itxt = b"\x89PNG\r\n\x1a\n" + helpers.png_chunk(
            b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)) + helpers.png_chunk(
            b"iTXt", b"K\x00\x01\x00\x00\x00" + bomb) + helpers.png_chunk(b"IDAT", b"") + helpers.png_chunk(b"IEND", b"")
        with self.assertRaises(ImageError) as ctx:
            inspect_png(itxt, PngLimits(max_text_bytes=100))
        self.assertEqual(ctx.exception.code, "png.text_too_large")

    def test_text_chunk_structure_errors(self):
        base = b"\x89PNG\r\n\x1a\n" + helpers.png_chunk(
            b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
        tail = helpers.png_chunk(b"IDAT", zlib.compress(b"\x00")) + helpers.png_chunk(b"IEND", b"")
        cases = [
            (b"tEXt", b"no-separator", "png.invalid"),
            (b"tEXt", b"\x00empty-keyword", "png.invalid"),
            (b"zTXt", b"K\x00\x01data", "png.invalid"),
            (b"iTXt", b"K\x00\x02\x00\x00\x00data", "png.invalid"),
            (b"iTXt", b"K\x00\x00\x00\x00\x00\xff\xfe", "png.encoding"),
        ]
        for ctype, payload, code in cases:
            data = base + helpers.png_chunk(ctype, payload) + tail
            with self.assertRaises(ImageError) as ctx:
                inspect_png(data)
            self.assertEqual(ctx.exception.code, code, (ctype, payload))

    def test_too_many_text_chunks(self):
        data = helpers.build_png(text_chunks=[("A", "1", "tEXt"), ("B", "2", "tEXt")])
        with self.assertRaises(ImageError) as ctx:
            inspect_png(data, PngLimits(max_text_chunks=1))
        self.assertEqual(ctx.exception.code, "png.too_many_text_chunks")

    def test_trailing_data_and_unknown_critical_chunk(self):
        data = helpers.build_png() + b"junk"
        with self.assertRaises(ImageError) as ctx:
            inspect_png(data)
        self.assertEqual(ctx.exception.code, "png.trailing_data")
        base = b"\x89PNG\r\n\x1a\n" + helpers.png_chunk(
            b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
        data = base + helpers.png_chunk(b"ABCD", b"") + helpers.png_chunk(b"IEND", b"")
        with self.assertRaises(ImageError) as ctx:
            inspect_png(data)
        self.assertEqual(ctx.exception.code, "png.unknown_critical_chunk")


if __name__ == "__main__":
    unittest.main()
