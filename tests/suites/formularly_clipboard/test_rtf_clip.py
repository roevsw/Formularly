"""RTF clipboard flavour tests."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import unittest

from support import make_png, sample_payload

from equation_editor.formularly_clipboard import pngmeta, rtf_clip
from equation_editor.formularly_clipboard.payload import b64url_encode


class RtfBuildTests(unittest.TestCase):
    def setUp(self):
        self.payload = sample_payload()
        self.payload_bytes = self.payload.to_json_bytes()
        self.png = make_png(4, 2)

    def test_build_and_extract_with_picture(self):
        rtf = rtf_clip.build_rtf(self.payload.to_dict(), self.payload_bytes, png_bytes=self.png)
        self.assertTrue(rtf.startswith(b"{\\rtf1\\ansi"))
        extraction = rtf_clip.extract_rtf(rtf)
        self.assertEqual(extraction.payload_bytes, self.payload_bytes)
        self.assertEqual(extraction.source, "rtf-destination")
        self.assertIsNotNone(extraction.pict_png)
        self.assertEqual(pngmeta.extract_png_payload(extraction.pict_png), self.payload_bytes)
        self.assertEqual(pngmeta.png_dimensions(extraction.pict_png), (4, 2))

    def test_picture_goals_are_twips_from_payload_size(self):
        rtf = rtf_clip.build_rtf(self.payload.to_dict(), self.payload_bytes, png_bytes=self.png).decode("ascii")
        self.assertIn(r"{\pict\pngblip\picw4\pich2\picwgoal850\pichgoal440", rtf)
        display = sample_payload("display")
        rtf_display = rtf_clip.build_rtf(display.to_dict(), display.to_json_bytes(), png_bytes=self.png).decode("ascii")
        self.assertIn(r"\pard\plain\qc {\pict", rtf_display)
        self.assertNotIn(r"\pard\plain\qc", rtf)

    def test_destination_token_is_wrapped_and_parsed(self):
        rtf = rtf_clip.build_rtf(self.payload.to_dict(), self.payload_bytes, png_bytes=self.png).decode("ascii")
        token = b64url_encode(self.payload_bytes)
        self.assertGreater(len(token), 120)
        self.assertIn("{\\*\\formularly " + token[:120] + "\r\n", rtf)
        self.assertEqual(rtf_clip.extract_rtf(rtf).payload_bytes, self.payload_bytes)

    def test_picture_only_extraction(self):
        rtf = rtf_clip.build_rtf(self.payload.to_dict(), self.payload_bytes, png_bytes=self.png).decode("ascii")
        start = rtf.index("{\\*\\formularly ")
        end = rtf.index("}", start) + 1
        stripped = rtf[:start] + rtf[end:]
        extraction = rtf_clip.extract_rtf(stripped)
        self.assertEqual(extraction.source, "rtf-png")
        self.assertEqual(extraction.payload_bytes, self.payload_bytes)

    def test_without_picture_destination_still_carries_payload(self):
        rtf = rtf_clip.build_rtf(self.payload.to_dict(), self.payload_bytes)
        self.assertNotIn(b"\\pict", rtf)
        extraction = rtf_clip.extract_rtf(rtf)
        self.assertEqual(extraction.payload_bytes, self.payload_bytes)
        text = rtf_clip.rtf_to_text(rtf)
        self.assertIn("x equals a over b", text)

    def test_alt_text_unicode_is_escaped(self):
        payload = sample_payload()
        payload.metadata["description"] = "x \u2264 \u222b \U0001d465"
        rtf = rtf_clip.build_rtf(payload.to_dict(), payload.to_json_bytes()).decode("ascii")
        self.assertIn("\\u8804?", rtf)
        self.assertIn("\\u8747?", rtf)
        self.assertTrue(all(ord(ch) < 128 for ch in rtf))
        self.assertIn("x \u2264 \u222b \U0001d465", rtf_clip.rtf_to_text(rtf))

    def test_nested_blip_group_is_ignored(self):
        rtf = rtf_clip.build_rtf(self.payload.to_dict(), self.payload_bytes, png_bytes=self.png).decode("ascii")
        marker = "{\\pict\\pngblip"
        self.assertIn(marker, rtf)
        nested = rtf.replace("{\\pict\\pngblip", "{\\pict\\pngblip{\\*\\blipuid 00112233445566778899AABBCCDDEEFF}", 1)
        self.assertEqual(rtf_clip.extract_rtf(nested).payload_bytes, self.payload_bytes)


class RtfParseTests(unittest.TestCase):
    def test_rtf_to_text_handles_escapes(self):
        rtf = r"{\rtf1\ansi\uc1 {\fonttbl{\f0 Times;}}\pard caf\'e9 \{x\} \par \u8804? \tab end}"
        text = rtf_clip.rtf_to_text(rtf)
        self.assertIn("caf\u00e9 {x}", text)
        self.assertIn("\u2264", text)
        self.assertIn("\tend", text)
        self.assertNotIn("Times", text)

    def test_rtf_to_text_skips_destinations_and_pictures(self):
        rtf = r"{\rtf1 {\*\formularly e30=} {\pict\pngblip 89504e47} visible}"
        self.assertEqual(rtf_clip.rtf_to_text(rtf).strip(), "visible")

    def test_malformed_or_empty_rtf_returns_none(self):
        self.assertIsNone(rtf_clip.extract_rtf_payload(b""))
        self.assertIsNone(rtf_clip.extract_rtf_payload("{\\rtf1 broken"))
        self.assertIsNone(rtf_clip.extract_rtf_payload("not rtf"))
        self.assertIsNone(rtf_clip.extract_rtf_payload(b"{\\rtf1 {\\*\\formularly !!!}}"))

    def test_extract_from_bytes_and_text(self):
        payload = sample_payload()
        pb = payload.to_json_bytes()
        rtf = rtf_clip.build_rtf(payload.to_dict(), pb)
        self.assertEqual(rtf_clip.extract_rtf_payload(rtf), pb)
        self.assertEqual(rtf_clip.extract_rtf_payload(rtf.decode("ascii")), pb)


if __name__ == "__main__":
    unittest.main()
