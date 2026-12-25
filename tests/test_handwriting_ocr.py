"""Offline OCR preprocessing and recognition tests.

The fixtures are generated deterministically from the embedded glyph atlas and
stroke font, so no binary files or third-party imaging libraries are needed.
They cover clean printed equations, soft/blurred renders, uneven lighting,
small skew, impulse noise, photo-like degradation, fractions and multi-line
crops.
"""
import base64
import math
import random
import struct
import unittest

from equation_editor.handwriting_pipeline import convert
from equation_editor.handwriting_pipeline.errors import InvalidInputError
from equation_editor.handwriting_pipeline.glyphs import render_text_bitmap
from equation_editor.handwriting_pipeline.image import (
    Bitmap, decode_image, encode_png)
from equation_editor.handwriting_pipeline.recognizer import recognize_image_bytes
from equation_editor.handwriting_pipeline.strokefont import text_to_strokes
from equation_editor.handwriting_pipeline.preprocess import (
    binarize_adaptive, estimate_skew, group_line_bands, preprocess_bitmap)
from equation_editor import tools


def _norm(latex):
    return "".join((latex or "").split())


def _atlas_ink(text, cell=4, gap=1, margin=2):
    bmp = render_text_bitmap(text, cell=cell, gap_cells=gap, margin_cells=margin)
    return [[1 if v > 0.5 else 0 for v in row] for row in bmp]


def _draw_line(ink, x0, y0, x1, y1, thickness=1):
    h = len(ink)
    w = len(ink[0])
    dx = abs(x1 - x0)
    dy = abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx - dy
    x, y = x0, y0
    r = thickness // 2
    while True:
        for yy in range(y - r, y + r + 1):
            for xx in range(x - r, x + r + 1):
                if 0 <= yy < h and 0 <= xx < w:
                    ink[yy][xx] = 1
        if x == x1 and y == y1:
            break
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x += sx
        if e2 < dx:
            err += dx
            y += sy


def _stroke_ink(text, height=72, thickness=2, margin=12):
    strokes = text_to_strokes(text, size=float(height))
    xs = [x for s in strokes for x, _ in s]
    ys = [y for s in strokes for _, y in s]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    w = int(math.ceil(max_x - min_x)) + 2 * margin
    h = int(math.ceil(max_y - min_y)) + 2 * margin
    ink = [[0] * w for _ in range(h)]
    for stroke in strokes:
        pts = [(int(round(x - min_x)) + margin, int(round(y - min_y)) + margin)
               for x, y in stroke]
        if len(pts) == 1:
            x, y = pts[0]
            for yy in range(y - thickness // 2, y + (thickness + 1) // 2):
                for xx in range(x - thickness // 2, x + (thickness + 1) // 2):
                    if 0 <= yy < h and 0 <= xx < w:
                        ink[yy][xx] = 1
            continue
        for a, b in zip(pts, pts[1:]):
            _draw_line(ink, a[0], a[1], b[0], b[1], thickness)
    return ink


def _noise(ink, fraction, seed=7):
    rnd = random.Random(seed)
    h, w = len(ink), len(ink[0])
    out = [row[:] for row in ink]
    for _ in range(int(h * w * fraction)):
        out[rnd.randrange(h)][rnd.randrange(w)] ^= 1
    return out


def _gradient_gray(ink, low=115, high=245):
    h, w = len(ink), len(ink[0])
    gray = []
    for y in range(h):
        bg = low + (high - low) * y / max(1, h - 1)
        row = []
        for x in range(w):
            base = bg * (0.92 + 0.08 * x / max(1, w - 1))
            row.append(max(0, min(255, int(base - (base - 25) * ink[y][x]))))
        gray.append(row)
    return gray


def _photo_gray(ink, seed=11):
    rnd = random.Random(seed)
    h, w = len(ink), len(ink[0])
    cover = [[0.0] * w for _ in range(h)]
    for y in range(h):
        for x in range(w):
            total = 0.0
            weight_sum = 0.0
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    yy = min(h - 1, max(0, y + dy))
                    xx = min(w - 1, max(0, x + dx))
                    wt = 1.0 if dx == 0 and dy == 0 else 0.35
                    total += ink[yy][xx] * wt
                    weight_sum += wt
            cover[y][x] = total / weight_sum
    gray = []
    for y in range(h):
        bg = 135 + 105 * y / max(1, h - 1)
        row = []
        for x in range(w):
            base = bg * (0.92 + 0.08 * x / max(1, w - 1))
            value = base - (base - 28) * cover[y][x] + rnd.gauss(0, 5)
            row.append(max(0, min(255, int(value))))
        gray.append(row)
    return gray


def _pgm(gray):
    h, w = len(gray), len(gray[0])
    header = f"P5\n{w} {h}\n255\n".encode("ascii")
    return header + bytes(v for row in gray for v in row)


def _rotate_ink(ink, degrees):
    h, w = len(ink), len(ink[0])
    rad = math.radians(degrees)
    c, s = math.cos(rad), math.sin(rad)
    nw = int(abs(w * c) + abs(h * s)) + 2
    nh = int(abs(w * s) + abs(h * c)) + 2
    out = [[0] * nw for _ in range(nh)]
    for y in range(nh):
        for x in range(nw):
            sx = (x - nw / 2) * c + (y - nh / 2) * s + w / 2
            sy = -(x - nw / 2) * s + (y - nh / 2) * c + h / 2
            ix, iy = int(round(sx)), int(round(sy))
            if 0 <= ix < w and 0 <= iy < h:
                out[y][x] = ink[iy][ix]
    return out


def _paste(dst, src, x0, y0):
    for y, row in enumerate(src):
        for x, v in enumerate(row):
            if v:
                dst[y0 + y][x0 + x] = 1


def _fraction_ink():
    top = _atlas_ink("x+1")
    bottom = _atlas_ink("2")
    width = max(len(top[0]), len(bottom[0])) + 24
    height = len(top) + len(bottom) + 16
    out = [[0] * width for _ in range(height)]
    _paste(out, top, (width - len(top[0])) // 2, 0)
    bar_y = len(top) + 6
    for x in range(4, width - 4):
        out[bar_y][x] = 1
    _paste(out, bottom, (width - len(bottom[0])) // 2, bar_y + 7)
    return out


def _lines_ink(lines):
    renders = [_atlas_ink(text) for text in lines]
    width = max(len(r[0]) for r in renders) + 8
    height = sum(len(r) for r in renders) + 14 * (len(renders) - 1)
    out = [[0] * width for _ in range(height)]
    y = 0
    for render in renders:
        _paste(out, render, 4, y)
        y += len(render) + 14
    return out


class OfflineOcrTests(unittest.TestCase):
    def test_clean_printed_equations(self):
        cases = [
            ("x+1=2", "x+1=2"),
            ("2+3=5", "2+3=5"),
            ("a+b=c", "a+b=c"),
            ("3x-4=5", "3x-4=5"),
            ("x=2", "x=2"),
            ("(x+1)(x-1)", "(x+1)(x-1)"),
            ("x^2+2x+1", "x^{2}+2x+1"),
            ("sin(x)", r"\sin(x)"),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                result = recognize_image_bytes(encode_png(_atlas_ink(text)), "image/png")
                self.assertTrue(result.valid, result.warnings)
                self.assertEqual(_norm(result.latex), _norm(expected))
                self.assertGreater(result.confidence, 0.4)

    def test_clean_stroke_rendered_equations(self):
        for thickness in (1, 2, 3):
            with self.subTest(thickness=thickness):
                result = recognize_image_bytes(
                    encode_png(_stroke_ink("x+1=2", thickness=thickness)), "image/png")
                self.assertTrue(result.valid, result.warnings)
                self.assertEqual(_norm(result.latex), "x+1=2")
        result = recognize_image_bytes(
            encode_png(_stroke_ink("2+3=5", thickness=2)), "image/png")
        self.assertEqual(_norm(result.latex), "2+3=5")

    def test_small_images_are_upscaled(self):
        for cell in (1, 2):
            with self.subTest(cell=cell):
                result = recognize_image_bytes(
                    encode_png(_atlas_ink("x+1=2", cell=cell)), "image/png")
                self.assertEqual(_norm(result.latex), "x+1=2")
        tiny = recognize_image_bytes(encode_png(_atlas_ink("x+1=2", cell=1)), "image/png")
        self.assertTrue(any("upscaled" in w for w in tiny.warnings), tiny.warnings)

    def test_uneven_illumination_is_corrected(self):
        base = _stroke_ink("x+1=2", thickness=2)
        png = _pgm(_gradient_gray(base))
        result = recognize_image_bytes(png, "image/pgm")
        self.assertEqual(_norm(result.latex), "x+1=2")
        self.assertTrue(any("lighting" in w for w in result.warnings), result.warnings)

    def test_skew_is_detected_and_rotated_back(self):
        base = _stroke_ink("x+1=2", thickness=2)
        for degrees in (6, -9):
            with self.subTest(degrees=degrees):
                skewed = _rotate_ink(base, degrees)
                result = recognize_image_bytes(encode_png(skewed), "image/png")
                self.assertEqual(_norm(result.latex), "x+1=2")
                self.assertTrue(any("deskewed" in w for w in result.warnings), result.warnings)

    def test_impulse_noise_is_removed(self):
        base = _stroke_ink("x+1=2", thickness=2)
        for fraction in (0.01, 0.02):
            with self.subTest(fraction=fraction):
                noisy = _noise(base, fraction)
                result = recognize_image_bytes(encode_png(noisy), "image/png")
                self.assertEqual(_norm(result.latex), "x+1=2")
                self.assertTrue(any("noise" in w for w in result.warnings), result.warnings)

    def test_photo_like_degradation(self):
        base = _stroke_ink("x+1=2", thickness=2)
        png = _pgm(_photo_gray(base))
        result = recognize_image_bytes(png, "image/pgm")
        self.assertTrue(result.valid, result.warnings)
        self.assertEqual(_norm(result.latex), "x+1=2")

    def test_fraction_layout_preserved(self):
        result = recognize_image_bytes(encode_png(_fraction_ink()), "image/png")
        self.assertTrue(result.valid, result.warnings)
        self.assertEqual(_norm(result.latex), r"\frac{x+1}{2}")

    def test_multi_line_crop_selects_best_line(self):
        result = recognize_image_bytes(encode_png(_lines_ink(["x=2", "y=3"])), "image/png")
        self.assertTrue(result.valid, result.warnings)
        self.assertIn(_norm(result.latex), {"x=2", "y=3"})
        self.assertTrue(any("multiple text lines" in w for w in result.warnings), result.warnings)
        other = "y=3" if _norm(result.latex) == "x=2" else "x=2"
        alt = {_norm(latex) for latex, _conf in result.alternatives}
        self.assertIn(other, alt)

    def test_line_bands_keep_fractions_together(self):
        bitmap = decode_image(encode_png(_fraction_ink()), "image/png")
        from equation_editor.handwriting_pipeline.image import connected_components
        from equation_editor.handwriting_pipeline.preprocess import filter_components
        comps = filter_components(connected_components(bitmap, min_area=2))
        self.assertEqual(len(group_line_bands(comps)), 1)

    def test_preprocess_report_details(self):
        base = _stroke_ink("x+1=2", thickness=2)
        skewed = _rotate_ink(base, 6)
        bitmap = decode_image(encode_png(skewed), "image/png")
        report = preprocess_bitmap(bitmap)[1]
        self.assertAlmostEqual(abs(report.skew_degrees), 6.0, delta=1.5)
        self.assertTrue(any("deskewed" in w for w in report.applied), report.applied)

        gradient = decode_image(_pgm(_gradient_gray(base)), "image/pgm")
        adaptive = binarize_adaptive(gradient.gray)
        self.assertGreater(sum(sum(row) for row in adaptive), 100)
        self.assertLess(sum(sum(row) for row in adaptive),
                        sum(sum(row) for row in gradient.ink))
        self.assertAlmostEqual(estimate_skew(_atlas_ink("x+1=2")), 0.0, delta=1.0)

    def test_binary_pbm_images(self):
        ink = _atlas_ink("x+1=2")
        w, h = len(ink[0]), len(ink)
        p1 = (f"P1\n{w} {h}\n".encode("ascii")
              + b"\n".join(b" ".join(b"1" if v else b"0" for v in row) for row in ink))
        self.assertEqual(_norm(recognize_image_bytes(p1, "image/x-portable-bitmap").latex),
                         "x+1=2")
        row_bytes = (w + 7) // 8
        body = bytearray()
        for row in ink:
            for bx in range(row_bytes):
                byte = 0
                for bit in range(8):
                    x = bx * 8 + bit
                    if x < w and row[x]:
                        byte |= 1 << (7 - bit)
                body.append(byte)
        p4 = f"P4\n{w} {h}\n".encode("ascii") + bytes(body)
        self.assertEqual(_norm(recognize_image_bytes(p4, "image/x-portable-bitmap").latex),
                         "x+1=2")

    def test_bmp_images(self):
        def bmp24(gray):
            h, w = len(gray), len(gray[0])
            row_size = (w * 3 + 3) // 4 * 4
            pixel_bytes = row_size * h
            header = struct.pack("<2sIHHI", b"BM", 54 + pixel_bytes, 0, 0, 54)
            dib = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, pixel_bytes,
                              2835, 2835, 0, 0)
            rows = []
            for y in range(h - 1, -1, -1):
                row = bytearray()
                for x in range(w):
                    v = gray[y][x]
                    row += bytes((v, v, v))
                row += b"\x00" * (row_size - len(row))
                rows.append(bytes(row))
            return header + dib + b"".join(rows)

        ink = _atlas_ink("x+1=2")
        gray = [[0 if v else 255 for v in row] for row in ink]
        result = recognize_image_bytes(bmp24(gray), "image/bmp")
        self.assertEqual(_norm(result.latex), "x+1=2")
        base = _stroke_ink("x+1=2", thickness=2)
        result = recognize_image_bytes(bmp24(_gradient_gray(base)), "image/bmp")
        self.assertEqual(_norm(result.latex), "x+1=2")
        self.assertTrue(any("lighting" in w for w in result.warnings), result.warnings)

    def test_blank_and_invalid_images(self):
        blank = Bitmap(40, 20, [[0] * 40 for _ in range(20)])
        with self.assertRaises(InvalidInputError) as ctx:
            recognize_image_bytes(encode_png(blank.ink), "image/png")
        self.assertIn("no ink", str(ctx.exception).lower())
        with self.assertRaises(InvalidInputError):
            recognize_image_bytes(b"not an image", "image/png")

    def test_ocr_tool_and_pipeline_results(self):
        base = _stroke_ink("x+1=2", thickness=2)
        payload = base64.b64encode(encode_png(base)).decode("ascii")
        res = tools.invoke_tool("ocr_equation", {"image_base64": payload})
        self.assertTrue(res.get("ok"), res)
        self.assertEqual(_norm(res.get("latex")), "x+1=2")
        self.assertGreater(res.get("confidence"), 0.4)
        self.assertEqual(res.get("provider"), "offline")
        self.assertTrue(res.get("candidates"))

        skewed = _rotate_ink(base, 6)
        payload = base64.b64encode(encode_png(skewed)).decode("ascii")
        res = tools.invoke_tool("ocr_equation", {"image_base64": payload})
        self.assertTrue(res.get("ok"), res)
        self.assertEqual(_norm(res.get("latex")), "x+1=2")
        self.assertTrue(any("deskewed" in w for w in res.get("warnings") or []),
                        res.get("warnings"))

        converted = convert({"image_base64": payload})
        self.assertTrue(converted.ok)
        self.assertEqual(_norm(converted.best.latex), "x+1=2")

    def test_mcp_ocr_tool_result(self):
        from equation_editor.handwriting_pipeline.mcp_server import McpDispatcher
        base = _stroke_ink("x+1=2", thickness=2)
        payload = base64.b64encode(encode_png(base)).decode("ascii")
        dispatcher = McpDispatcher()
        response = dispatcher.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "ocr_equation", "arguments": {"image_base64": payload}},
        })
        self.assertIsNotNone(response)
        self.assertNotIn("error", response)
        structured = response["result"]["structuredContent"]
        self.assertTrue(structured.get("ok"), structured)
        self.assertEqual(_norm(structured.get("latex")), "x+1=2")


if __name__ == "__main__":
    unittest.main()
