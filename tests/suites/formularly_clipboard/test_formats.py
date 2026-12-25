"""Platform clipboard name mapping tests."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import unittest

from support import make_png, sample_payload

from equation_editor.formularly_clipboard import build_flavours, build_windows_payload, formats, parse_flavours


class FlavourNameTests(unittest.TestCase):
    def test_aliases(self):
        cases = {
            "HTML Format": formats.MIME_HTML,
            "html format": formats.MIME_HTML,
            "Rich Text Format": formats.MIME_RTF,
            "application/rtf": formats.MIME_RTF,
            "Unicode Text": formats.MIME_PLAIN,
            "Formularly Equation": formats.MIME_JSON,
            "org.formularly.equation": formats.MIME_JSON,
            "public.html": formats.MIME_HTML,
            "public.rtf": formats.MIME_RTF,
            "public.png": formats.MIME_PNG,
            "public.svg-image": formats.MIME_SVG,
            "public.utf8-plain-text": formats.MIME_PLAIN,
            "UTF8_STRING": formats.MIME_PLAIN,
            "text/html; charset=utf-8": formats.MIME_HTML,
            "application/x-formularly-equation": formats.MIME_JSON,
        }
        for name, expected in cases.items():
            self.assertEqual(formats.normalise_flavour_name(name), expected, name)

    def test_sort_order_follows_priority(self):
        shuffled = {
            formats.MIME_PLAIN: b"p",
            formats.MIME_PNG: b"i",
            formats.MIME_JSON: b"j",
            formats.MIME_HTML: b"h",
        }
        ordered = list(formats.sort_flavours(shuffled))
        self.assertEqual(ordered, [formats.MIME_JSON, formats.MIME_HTML, formats.MIME_PNG, formats.MIME_PLAIN])
        self.assertEqual(formats.flavour_rank(formats.MIME_JSON), 0)
        self.assertGreater(formats.flavour_rank("x-custom"), formats.flavour_rank(formats.MIME_PLAIN))


class WindowsMappingTests(unittest.TestCase):
    def setUp(self):
        self.payload = sample_payload()
        self.flavours = build_flavours(self.payload, png=make_png())

    def test_windows_names_and_utf16_text(self):
        win = formats.to_windows_clipboard(self.flavours)
        self.assertIn("Formularly Equation", win)
        self.assertIn("HTML Format", win)
        self.assertIn("Rich Text Format", win)
        self.assertIn("PNG", win)
        self.assertIn("Unicode Text", win)
        self.assertTrue(win["HTML Format"].startswith(b"Version:0.9"))
        text = win["Unicode Text"].decode("utf-16-le").rstrip("\x00")
        self.assertEqual(text, self.payload.latex)

    def test_windows_roundtrip(self):
        win = build_windows_payload(self.payload, png=make_png())
        self.assertEqual(set(win), set(formats.to_windows_clipboard(
            build_flavours(self.payload, png=make_png(), cf_html=False))))
        back = formats.from_windows_clipboard(win)
        self.assertEqual(back[formats.MIME_PLAIN], self.payload.latex.encode("utf-8"))
        parsed = parse_flavours(win, platform="windows")
        self.assertEqual(parsed.payload, self.payload)
        self.assertEqual(parsed.source, "json")

    def test_windows_unicode_text_with_padding(self):
        padded = {"Unicode Text": self.payload.latex.encode("utf-16-le") + b"\x00\x00\x00"}
        back = formats.from_windows_clipboard(padded)
        self.assertEqual(back[formats.MIME_PLAIN], self.payload.latex.encode("utf-8"))
        parsed = parse_flavours({"Unicode Text": self.payload.latex.encode("utf-16-le") + b"\x00\x00"})
        self.assertEqual(parsed.legacy["kind"], "latex")

    def test_windows_unicode_text_without_platform_argument(self):
        payload_bytes = self.payload.to_json_bytes()
        raw = {"Unicode Text": self.payload.latex.encode("utf-16-le") + b"\x00\x00"}
        parsed = parse_flavours(raw)
        self.assertIsNone(parsed.payload)
        self.assertEqual(parsed.legacy["kind"], "latex")
        self.assertEqual(parsed.legacy["data"], self.payload.latex.encode("utf-8"))
        self.assertTrue(payload_bytes)

    def test_windows_format_names_parse_without_platform(self):
        parsed = parse_flavours({"Formularly Equation": self.payload.to_json_bytes()})
        self.assertEqual(parsed.payload, self.payload)
        png = build_flavours(self.payload, png=make_png())[formats.MIME_PNG]
        parsed_png = parse_flavours({"PNG": png})
        self.assertEqual(parsed_png.payload, self.payload)
        self.assertEqual(formats.normalise_flavour_name("PNG"), formats.MIME_PNG)

    def test_windows_html_wrapped_when_raw(self):
        raw = {formats.MIME_HTML: b"<html><body>hi</body></html>"}
        win = formats.to_windows_clipboard(raw)
        self.assertTrue(win["HTML Format"].startswith(b"Version:0.9"))
        again = formats.to_windows_clipboard({"HTML Format": win["HTML Format"]})
        self.assertEqual(again["HTML Format"], win["HTML Format"])


class MacAndLinuxMappingTests(unittest.TestCase):
    def setUp(self):
        self.payload = sample_payload()
        self.flavours = build_flavours(self.payload, png=make_png())

    def test_macos_roundtrip(self):
        mac = formats.to_macos_pasteboard(self.flavours)
        self.assertIn("org.formularly.equation", mac)
        self.assertIn("public.html", mac)
        self.assertIn("public.rtf", mac)
        self.assertIn("public.png", mac)
        self.assertIn("public.utf8-plain-text", mac)
        parsed = parse_flavours(mac, platform="macos")
        self.assertEqual(parsed.payload, self.payload)

    def test_linux_targets_include_utf8_string(self):
        linux = formats.to_linux_targets(self.flavours)
        self.assertIn("UTF8_STRING", linux)
        self.assertEqual(linux["UTF8_STRING"], linux[formats.MIME_PLAIN])
        parsed = parse_flavours(linux, platform="linux")
        self.assertEqual(parsed.payload, self.payload)

    def test_web_target_strips_cf_html_header(self):
        windows = build_flavours(self.payload, png=make_png(), system="windows")
        self.assertTrue(windows[formats.MIME_HTML].startswith(b"Version:"))
        web = formats.to_platform(windows, "web")
        self.assertFalse(web[formats.MIME_HTML].startswith(b"Version:"))
        self.assertIn(b"<html", web[formats.MIME_HTML])
        self.assertEqual(parse_flavours(web, platform="web").payload, self.payload)

    def test_unknown_system_raises(self):
        with self.assertRaises(ValueError):
            formats.to_platform(self.flavours, "plan9")
        with self.assertRaises(ValueError):
            formats.from_platform(self.flavours, "plan9")


if __name__ == "__main__":
    unittest.main()
