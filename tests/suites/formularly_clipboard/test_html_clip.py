"""HTML fragment, CF_HTML and HTML carrier extraction tests."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import base64
import unittest

from support import make_png, make_svg, sample_payload

from equation_editor.formularly_clipboard import html_clip, pngmeta, svgmeta
from equation_editor.formularly_clipboard.payload import b64url_encode


def _cf_fields(data: bytes) -> dict:
    header, _, _ = data.partition(b"\r\n\r\n")
    if not header:
        header = data[:600]
    fields = {}
    for line in data[:600].split(b"\r\n"):
        if b":" not in line:
            break
        name, _, value = line.partition(b":")
        if name in (b"Version", b"StartHTML", b"EndHTML", b"StartFragment", b"EndFragment", b"SourceURL"):
            fields[name.decode("ascii")] = value.decode("ascii")
    return fields


class HtmlFragmentTests(unittest.TestCase):
    def setUp(self):
        self.payload = sample_payload()
        self.payload_bytes = self.payload.to_json_bytes()
        self.png = make_png()
        self.svg = make_svg()

    def test_inline_fragment_with_png(self):
        fragment = html_clip.build_html_fragment(self.payload.to_dict(), self.payload_bytes, png_bytes=self.png)
        self.assertIn('<img src="data:image/png;base64,', fragment)
        self.assertIn('style="width:42.5pt;height:22pt;vertical-align:-6.5pt"', fragment)
        self.assertIn('data-formularly-equation="', fragment)
        self.assertIn('data-formularly-id="eq_ABC123456789"', fragment)
        self.assertIn('data-formularly-rev="2"', fragment)
        self.assertIn('data-formularly-kind="inline"', fragment)
        extraction = html_clip.extract_html(fragment)
        self.assertEqual(extraction.payload_bytes, self.payload_bytes)
        self.assertEqual(extraction.source, "html-attr")

    def test_display_fragment_is_centred_block(self):
        payload = sample_payload("display", size=True)
        fragment = html_clip.build_html_fragment(payload.to_dict(), payload.to_json_bytes(), png_bytes=self.png)
        self.assertTrue(fragment.startswith('<div class="formularly-equation formularly-equation-display"'))
        self.assertIn('style="text-align:center"', fragment)
        self.assertNotIn("vertical-align", fragment)
        self.assertIn("width:42.5pt;height:22pt", fragment)
        extraction = html_clip.extract_html(fragment)
        self.assertEqual(extraction.payload_bytes, payload.to_json_bytes())

    def test_fragment_without_picture_uses_escaped_text(self):
        payload = sample_payload()
        payload.metadata["description"] = 'a < b & "c"'
        fragment = html_clip.build_html_fragment(payload.to_dict(), payload.to_json_bytes())
        self.assertIn("<span class=\"formularly-equation\"", fragment)
        self.assertIn("a &lt; b &amp; &quot;c&quot;", fragment)
        self.assertEqual(html_clip.extract_html(fragment).payload_bytes, payload.to_json_bytes())

    def test_svg_data_uri_is_used_when_no_png(self):
        fragment = html_clip.build_html_fragment(
            self.payload.to_dict(), self.payload_bytes, svg_bytes=self.svg)
        self.assertIn("data:image/svg+xml;base64,", fragment)
        self.assertEqual(html_clip.extract_html(fragment).payload_bytes, self.payload_bytes)

    def test_picture_carries_payload_even_without_attribute(self):
        fragment = html_clip.build_html_fragment(
            self.payload.to_dict(), self.payload_bytes, png_bytes=self.png)
        start = fragment.index('src="data:image/png;base64,') + len('src="data:image/png;base64,')
        end = fragment.index('"', start)
        raw = base64.b64decode(fragment[start:end])
        self.assertEqual(pngmeta.extract_png_payload(raw), self.payload_bytes)


class HtmlDocumentTests(unittest.TestCase):
    def setUp(self):
        self.payload = sample_payload()
        self.payload_bytes = self.payload.to_json_bytes()
        self.png = make_png()

    def test_document_structure_and_extraction(self):
        doc = html_clip.build_html_document(
            self.payload.to_dict(), self.payload_bytes, png_bytes=self.png, markers=True)
        self.assertTrue(doc.startswith("<!DOCTYPE html>"))
        self.assertIn('charset=utf-8', doc)
        self.assertIn('name="formularly-equation"', doc)
        self.assertIn(html_clip.START_MARKER, doc)
        self.assertIn(html_clip.END_MARKER, doc)
        extraction = html_clip.extract_html(doc)
        self.assertEqual(extraction.payload_bytes, self.payload_bytes)
        self.assertEqual(extraction.source, "html-meta")

    def test_title_is_escaped(self):
        payload = sample_payload()
        payload.metadata.pop("description", None)
        payload.metadata["title"] = "a < b & c"
        doc = html_clip.build_html_document(payload.to_dict(), payload.to_json_bytes())
        self.assertIn("<title>a &lt; b &amp; c</title>", doc)

    def test_cf_html_offsets_point_at_marked_fragment(self):
        doc = html_clip.build_html_document(
            self.payload.to_dict(), self.payload_bytes, png_bytes=self.png, markers=True)
        data = html_clip.build_cf_html(doc)
        fields = _cf_fields(data)
        self.assertEqual(fields["Version"], "0.9")
        start_html = int(fields["StartHTML"])
        end_html = int(fields["EndHTML"])
        start_frag = int(fields["StartFragment"])
        end_frag = int(fields["EndFragment"])
        self.assertTrue(data[start_html:start_html + 5].lower() == b"<html")
        self.assertTrue(data[end_html - 7:end_html].lower() == b"</html>")
        self.assertLess(start_html, start_frag)
        self.assertLess(start_frag, end_frag)
        self.assertLess(end_frag, end_html)
        fragment = data[start_frag:end_frag].decode("utf-8").strip()
        self.assertTrue(fragment.startswith("<img "))
        self.assertTrue(fragment.endswith("/>"))
        parsed = html_clip.parse_cf_html(data)
        self.assertNotIn(html_clip.START_MARKER, parsed)
        self.assertEqual(html_clip.extract_html(parsed).payload_bytes, self.payload_bytes)

    def test_cf_html_with_source_url_keeps_offsets_valid(self):
        doc = html_clip.build_html_document(
            self.payload.to_dict(), self.payload_bytes, png_bytes=self.png, markers=True)
        data = html_clip.build_cf_html(doc, source_url="https://example.test/equations/1")
        fields = _cf_fields(data)
        self.assertEqual(fields["SourceURL"], "https://example.test/equations/1")
        start_frag = int(fields["StartFragment"])
        end_frag = int(fields["EndFragment"])
        self.assertTrue(data[start_frag:end_frag].strip().startswith(b"<img "))
        self.assertEqual(html_clip.extract_html(data).payload_bytes, self.payload_bytes)

    def test_parse_cf_html_passes_plain_html(self):
        html = "<html><body><p>plain</p></body></html>"
        self.assertEqual(html_clip.parse_cf_html(html), html)
        self.assertEqual(html_clip.parse_cf_html(html.encode("utf-8")), html)

    def test_parse_cf_html_handles_utf16_bytes(self):
        html = "<html><body><p>caf\u00e9</p></body></html>"
        raw = html.encode("utf-16")
        self.assertIn("caf\u00e9", html_clip.parse_cf_html(raw))

    def test_parse_cf_html_falls_back_on_bad_offsets(self):
        body = "<html><body>text</body></html>"
        header = ("Version:0.9\r\nStartHTML:999999\r\nEndHTML:999999\r\n"
                  "StartFragment:999999\r\nEndFragment:999999\r\n").encode("ascii")
        self.assertEqual(html_clip.parse_cf_html(header + body.encode("utf-8")), body)


class HtmlExtractionTests(unittest.TestCase):
    def setUp(self):
        self.payload = sample_payload()
        self.payload_bytes = self.payload.to_json_bytes()
        self.token = b64url_encode(self.payload_bytes)

    def test_script_and_comment_and_annotation_and_meta_carriers(self):
        cases = [
            ('<script type="application/json" data-formularly-equation="%s"></script>' % self.token,
             "html-attr"),
            ('<script type="application/json" id="formularly-equation-data">%s</script>' % self.token,
             "html-script"),
            ("<!--formularly-equation:%s-->" % self.token, "html-comment"),
            ('<math><semantics><annotation encoding="application/x-formularly-equation+json">%s'
             "</annotation></semantics></math>" % self.token, "html-annotation"),
            ('<meta name="formularly-equation" content="%s">' % self.token, "html-meta"),
        ]
        for markup, source in cases:
            extraction = html_clip.extract_html(markup)
            self.assertEqual(extraction.payload_bytes, self.payload_bytes, source)
            self.assertEqual(extraction.source, source)

    def test_data_uri_png_and_svg_carriers(self):
        png = pngmeta.attach_png_payload(make_png(), self.payload_bytes)
        svg = svgmeta.attach_svg_payload(make_svg(), self.payload_bytes)
        html_png = '<img src="data:image/png;base64,%s">' % base64.b64encode(png).decode("ascii")
        html_svg = '<img src="data:image/svg+xml;base64,%s">' % base64.b64encode(svg).decode("ascii")
        self.assertEqual(html_clip.extract_html(html_png).payload_bytes, self.payload_bytes)
        self.assertEqual(html_clip.extract_html(html_png).source, "html-png")
        self.assertEqual(html_clip.extract_html(html_svg).payload_bytes, self.payload_bytes)
        self.assertEqual(html_clip.extract_html(html_svg).source, "html-svg")

    def test_inline_svg_carrier(self):
        svg = svgmeta.attach_svg_payload(make_svg(), self.payload_bytes).decode("utf-8")
        html = "<html><body>%s</body></html>" % svg
        extraction = html_clip.extract_html(html)
        self.assertEqual(extraction.payload_bytes, self.payload_bytes)
        self.assertEqual(extraction.source, "html-inline-svg")

    def test_legacy_detection(self):
        mathml = "<math><mi>x</mi></math>"
        self.assertEqual(html_clip.extract_html(mathml).legacy, "mathml")
        omml = '<!--[if gte msEquation 12]><m:oMath><m:r><m:t>x</m:t></m:r></m:oMath><![endif]-->'
        self.assertEqual(html_clip.extract_html(omml).legacy, "omml")
        self.assertIsNone(html_clip.extract_html("<p>nothing</p>").legacy)

    def test_malformed_carriers_are_ignored(self):
        self.assertIsNone(html_clip.extract_html(
            '<img data-formularly-equation="!!!not-base64!!!" src="x.png">').payload_bytes)
        self.assertIsNone(html_clip.extract_html(
            '<span data-formularly-equation="e30">no</span>').payload_bytes)
        broken = '<img data-formularly-equation="%s">' % self.token
        self.assertEqual(html_clip.extract_html(broken).payload_bytes, self.payload_bytes)

    def test_first_valid_carrier_wins_in_document_order(self):
        other = sample_payload().bump().to_json_bytes()
        html = ('<meta name="formularly-equation" content="%s">'
                '<img data-formularly-equation="%s">' % (self.token, b64url_encode(other)))
        extraction = html_clip.extract_html(html)
        self.assertEqual(extraction.payload_bytes, self.payload_bytes)
        self.assertEqual(extraction.source, "html-meta")

    def test_attacker_controlled_entities_in_alt_do_not_break_payload(self):
        payload = sample_payload()
        payload.metadata["description"] = '"><script>alert(1)</script>'
        fragment = html_clip.build_html_fragment(payload.to_dict(), payload.to_json_bytes())
        self.assertNotIn("<script>alert(1)</script>", fragment)
        self.assertEqual(html_clip.extract_html(fragment).payload_bytes, payload.to_json_bytes())


if __name__ == "__main__":
    unittest.main()
