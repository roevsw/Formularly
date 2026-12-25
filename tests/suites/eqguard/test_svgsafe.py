from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

from equation_editor.eqguard.canonical import canonical_json, seal_payload
from equation_editor.eqguard.errors import SvgError
from equation_editor.eqguard.limits import SvgLimits
from equation_editor.eqguard.svgsafe import assert_svg_safe, check_svg, extract_svg_payloads

SVG_OPEN = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 10 10">'


def svg(inner: str) -> bytes:
    return (SVG_OPEN + inner + "</svg>").encode("utf-8")


class SvgSafetyTests(unittest.TestCase):
    def test_benign_formularly_style_svg(self):
        data = svg(
            '<defs><linearGradient id="g"><stop offset="0"/></linearGradient>'
            '<clipPath id="c"><rect width="10" height="10"/></clipPath></defs>'
            '<style>.a{fill:url(#g);stroke:#111}</style>'
            '<g clip-path="url(#c)"><use href="#g" xlink:href="#g"/>'
            '<path d="M0 0 L10 10" fill="url(#g)"/>'
            '<text x="1" y="5" xml:space="preserve">a &lt; b &amp; c</text></g>'
        )
        verdict = check_svg(data)
        self.assertTrue(verdict.ok, verdict.reasons)
        self.assertEqual(verdict.reasons, ())
        self.assertGreater(verdict.elements, 5)
        assert_svg_safe(data)

    def test_forbidden_elements(self):
        for inner in ('<script>alert(1)</script>', '<foreignObject><div/></foreignObject>',
                      '<iframe src="x"/>', '<object/>', '<embed/>', '<audio/>',
                      '<video/>', '<canvas/>', '<animate attributeName="x"/>',
                      '<set attributeName="x"/>', '<link rel="stylesheet" href="x"/>'):
            verdict = check_svg(svg(inner))
            self.assertFalse(verdict.ok, inner)
            self.assertIn("svg.forbidden_element", verdict.reasons, inner)

    def test_event_handlers(self):
        for attr in ('onclick="x()"', 'onMouseOver="x()"', 'ONLOAD="x()"'):
            verdict = check_svg(svg(f'<path {attr}/>'))
            self.assertFalse(verdict.ok, attr)
            self.assertIn("svg.event_handler", verdict.reasons, attr)

    def test_external_and_active_references(self):
        cases = [
            '<use href="http://evil.example/x.svg#a"/>',
            '<use xlink:href="https://evil.example/x.svg#a"/>',
            '<image href="file:///etc/passwd"/>',
            '<image href="data:image/png;base64,AAAA"/>',
            '<a href="javascript:alert(1)"><text>x</text></a>',
            '<use href="#ok"/>',
        ]
        for inner in cases:
            verdict = check_svg(svg(inner))
            if inner.endswith('#ok"/>'):
                self.assertTrue(verdict.ok, verdict.reasons)
            else:
                self.assertFalse(verdict.ok, inner)
                self.assertIn("svg.unsafe_href", verdict.reasons, inner)

    def test_active_attributes(self):
        for inner in ('<image src="http://x/y.png"/>', '<rect background="http://x"/>',
                      '<form action="http://x"/>', '<video poster="http://x"/>'):
            verdict = check_svg(svg(inner))
            self.assertFalse(verdict.ok, inner)
            self.assertTrue({"svg.unsafe_attribute", "svg.forbidden_element"} & set(verdict.reasons), inner)

    def test_stylesheet_and_url_policy(self):
        cases = [
            ('<style>@import url(http://evil.example/a.css);</style>', "svg.unsafe_style"),
            ('<style>.a{fill:url(http://evil.example/x)}</style>', "svg.unsafe_url"),
            ('<style>.a{width:expression(alert(1))}</style>', "svg.unsafe_style"),
            ('<style>.a{background:url(data:image/png;base64,AA)}</style>', "svg.unsafe_style"),
            ('<path style="fill:url(#ok)"/>', None),
            ('<path style="fill:url(http://evil.example/x)"/>', "svg.unsafe_url"),
            ('<path style="behavior:url(x.htc)"/>', "svg.unsafe_style"),
        ]
        for inner, code in cases:
            verdict = check_svg(svg(inner))
            if code is None:
                self.assertTrue(verdict.ok, verdict.reasons)
            else:
                self.assertFalse(verdict.ok, inner)
                self.assertIn(code, verdict.reasons, inner)

    def test_xml_level_attacks_are_reported(self):
        cases = [
            (b'<!DOCTYPE svg [<!ENTITY a "b">]><svg xmlns="http://www.w3.org/2000/svg">&a;</svg>', "xml.doctype"),
            (b'<?xml-stylesheet href="http://x/y.css"?><svg xmlns="http://www.w3.org/2000/svg"/>', "xml.processing_instruction"),
            (b'<svg xmlns="http://www.w3.org/2000/svg"><g></svg>', "xml.malformed"),
        ]
        for data, code in cases:
            verdict = check_svg(data)
            self.assertFalse(verdict.ok)
            self.assertIn(code, verdict.reasons)

    def test_namespace_and_root_checks(self):
        self.assertIn("svg.root_invalid", check_svg(b"<html/>").reasons)
        self.assertIn("svg.missing_namespace", check_svg(b"<svg><path/></svg>").reasons)
        foreign = b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:x="urn:x"><x:thing/></svg>'
        self.assertIn("svg.foreign_namespace", check_svg(foreign).reasons)

    def test_limits(self):
        deep = svg("<g>" * 40 + "</g>" * 40)
        verdict = check_svg(deep, SvgLimits(max_depth=10))
        self.assertFalse(verdict.ok)
        self.assertIn("xml.too_deep", verdict.reasons)
        many = svg("<path/>" * 50)
        verdict = check_svg(many, SvgLimits(max_elements=10))
        self.assertIn("xml.too_many_elements", verdict.reasons)
        verdict = check_svg(svg("<path/>"), SvgLimits(max_bytes=20))
        self.assertIn("xml.too_large", verdict.reasons)

    def test_assert_svg_safe_raises(self):
        with self.assertRaises(SvgError) as ctx:
            assert_svg_safe(svg("<script/>"))
        self.assertEqual(ctx.exception.code, "svg.forbidden_element")


class SvgPayloadTests(unittest.TestCase):
    def test_payload_from_metadata_desc_title_and_attribute(self):
        sealed = canonical_json(seal_payload(helpers.sample_record())).decode("utf-8")
        data = svg(f'<metadata>{sealed}</metadata><desc>plain words</desc><path d="M0 0"/>')
        verdict, payloads = extract_svg_payloads(data)
        self.assertTrue(verdict.ok)
        self.assertEqual([p.status for p in payloads], ["own"])
        self.assertEqual(payloads[0].id, "eq_0123456789AB")
        data = svg(f'<title>{sealed}</title>')
        _, payloads = extract_svg_payloads(data)
        self.assertEqual(len(payloads), 1)
        data = svg(f'<g data-eq="{sealed.replace("&", "&amp;").replace(chr(34), "&quot;")}"/>')
        _, payloads = extract_svg_payloads(data)
        self.assertEqual([p.status for p in payloads], ["own"])

    def test_tampered_payload_inside_svg(self):
        sealed = seal_payload(helpers.sample_record())
        sealed["rev"] = 99
        data = svg(f'<metadata>{canonical_json(sealed).decode("utf-8")}</metadata>')
        verdict, payloads = extract_svg_payloads(data)
        self.assertTrue(verdict.ok)
        self.assertEqual([p.status for p in payloads], ["tampered"])

    def test_unsafe_svg_still_reports_and_payloads(self):
        sealed = canonical_json(seal_payload(helpers.sample_record())).decode("utf-8")
        data = svg(f'<metadata>{sealed}</metadata><script>x()</script>')
        verdict, payloads = extract_svg_payloads(data)
        self.assertFalse(verdict.ok)
        self.assertIn("svg.forbidden_element", verdict.reasons)
        self.assertEqual([p.status for p in payloads], ["own"])


if __name__ == "__main__":
    unittest.main()
