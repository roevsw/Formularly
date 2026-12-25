"""SVG metadata carrier tests."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import unittest
import xml.etree.ElementTree as ET

from support import make_svg, sample_payload

from equation_editor.formularly_clipboard import svgmeta
from equation_editor.formularly_clipboard.payload import b64url_encode


class SvgMetaTests(unittest.TestCase):
    def setUp(self):
        self.payload_bytes = sample_payload().to_json_bytes()
        self.svg = make_svg()

    def test_attach_extract_metadata(self):
        attached = svgmeta.attach_svg_payload(self.svg, self.payload_bytes)
        self.assertIsInstance(attached, bytes)
        self.assertEqual(svgmeta.extract_svg_payload(attached), self.payload_bytes)
        root = ET.fromstring(attached)
        metadata = [el for el in root if el.tag.endswith("metadata")]
        self.assertEqual(len(metadata), 1)
        self.assertEqual(metadata[0].attrib["id"], svgmeta.METADATA_ID)

    def test_attach_preserves_original_markup(self):
        attached = svgmeta.attach_svg_payload(self.svg, self.payload_bytes).decode("utf-8")
        self.assertTrue(attached.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<svg '))
        self.assertIn('<g id="formula"><text x="0" y="16">x = a / b</text></g>', attached)
        self.assertTrue(attached.endswith("</svg>\n"))

    def test_attach_twice_replaces_metadata(self):
        once = svgmeta.attach_svg_payload(self.svg, self.payload_bytes)
        twice = svgmeta.attach_svg_payload(once, self.payload_bytes)
        self.assertEqual(once, twice)
        self.assertEqual(twice.decode("utf-8").count("formularly-equation"), 1)
        other = b'{"format":"formularly-equation","rev":9}'
        replaced = svgmeta.attach_svg_payload(once, other)
        self.assertEqual(svgmeta.extract_svg_payload(replaced), other)
        self.assertEqual(replaced.decode("utf-8").count("<metadata"), 1)

    def test_attribute_mode(self):
        attached = svgmeta.attach_svg_payload(self.svg, self.payload_bytes, mode="attr")
        self.assertIn(svgmeta.ATTR.encode("utf-8"), attached)
        self.assertEqual(svgmeta.extract_svg_payload(attached), self.payload_bytes)
        ET.fromstring(attached)
        stripped = svgmeta.strip_svg_payload(attached)
        self.assertEqual(stripped, self.svg)

    def test_strip_metadata_returns_original(self):
        attached = svgmeta.attach_svg_payload(self.svg, self.payload_bytes)
        self.assertEqual(svgmeta.strip_svg_payload(attached), self.svg)

    def test_comment_carrier(self):
        token = b64url_encode(self.payload_bytes)
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><!--formularly-equation:' + token.encode() + b'--></svg>'
        self.assertEqual(svgmeta.extract_svg_payload(svg), self.payload_bytes)

    def test_non_svg_is_rejected(self):
        with self.assertRaises(svgmeta.SvgFormatError):
            svgmeta.attach_svg_payload(b"<html><body></body></html>", self.payload_bytes)
        with self.assertRaises(svgmeta.SvgFormatError):
            svgmeta.attach_svg_payload(b"", self.payload_bytes)

    def test_root_scan_handles_declaration_comments_and_quotes(self):
        svg = (b'<?xml version="1.0"?>\n<!-- note -->\n'
               b"<svg xmlns='http://www.w3.org/2000/svg' data-x='a>b' width='10pt' height='5pt'>"
               b"<rect width='1' height='1'/></svg>")
        attached = svgmeta.attach_svg_payload(svg, self.payload_bytes)
        self.assertEqual(svgmeta.extract_svg_payload(attached), self.payload_bytes)
        self.assertIn(b"data-x='a>b'", attached)

    def test_lenient_fallback_for_fragment(self):
        token = b64url_encode(self.payload_bytes)
        fragment = '<svg><metadata id="formularly-equation">%s</metadata><path d="M0 0"/></svg>' % token
        self.assertEqual(svgmeta.extract_svg_payload(fragment), self.payload_bytes)

    def test_dimensions(self):
        dims = svgmeta.svg_dimensions(self.svg)
        self.assertEqual(dims["width"], 42.5)
        self.assertEqual(dims["height"], 22)
        self.assertEqual(dims["width_unit"], "pt")
        self.assertEqual(dims["viewBox"], [0.0, 0.0, 42.5, 22.0])

    def test_extract_absent_returns_none(self):
        self.assertIsNone(svgmeta.extract_svg_payload(self.svg))

    def test_self_closing_root_becomes_container(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="1pt" height="1pt"/>'
        attached = svgmeta.attach_svg_payload(svg, self.payload_bytes)
        self.assertEqual(svgmeta.extract_svg_payload(attached), self.payload_bytes)
        ET.fromstring(attached)
        self.assertTrue(attached.startswith(b'<svg xmlns="http://www.w3.org/2000/svg" width="1pt" height="1pt">'))
        self.assertTrue(attached.endswith(b"</svg>"))


if __name__ == "__main__":
    unittest.main()
