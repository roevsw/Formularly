"""Tests for Word Flat OPC package building, reading and validation."""
from __future__ import annotations

import base64
import re
import unittest
from xml.etree import ElementTree as ET

from support import make_png, make_svg, sample_payload

from equation_editor.formularly_word import flatopc as F
from equation_editor.formularly_word import payload as P


class TestBuildInline(unittest.TestCase):
    def setUp(self):
        self.payload = sample_payload()
        self.png = make_png()
        self.svg = make_svg()
        self.xml = F.build_flat_opc(self.payload, self.png, self.svg, inline=True)
        self.flat = F.parse_flat_opc(self.xml)

    def test_structure_and_validation(self):
        self.assertEqual(F.validate_flat_opc(self.flat), [])
        self.assertIn("word/document.xml", self.flat.parts)
        self.assertIn("word/_rels/document.xml.rels", self.flat.parts)
        self.assertIn("_rels/.rels", self.flat.parts)
        doc = self.flat.document_root()
        self.assertEqual(doc.tag, F.q(F.W, "document"))
        self.assertIsNotNone(doc.find(".//" + F.q(F.W, "drawing")))

    def test_baseline_position_and_extent(self):
        doc = self.flat.document_root()
        pos = doc.find(".//" + F.q(F.W, "position"))
        self.assertIsNotNone(pos)
        self.assertEqual(pos.get(F.q(F.W, "val")), "-24")
        extent = doc.find(".//" + F.q(F.WP, "extent"))
        self.assertEqual(extent.get("cx"), str(round(96.0 * 12700)))
        self.assertEqual(extent.get("cy"), str(round(35.0 * 12700)))
        docpr = doc.find(".//" + F.q(F.WP, "docPr"))
        self.assertIn(f"[eqe:v1:{self.payload.id}#r1]", docpr.get("descr"))
        self.assertEqual(docpr.get("name"), f"Formularly Equation {self.payload.id}")

    def test_relationships_and_media(self):
        rels = self.flat.rels_for("word/document.xml")
        self.assertEqual(len(rels), 2)
        targets = {rel.target for rel in rels}
        self.assertEqual(len(targets), 2)
        for rel in rels:
            self.assertEqual(rel.type, F.RT_IMAGE)
            self.assertIsNotNone(self.flat.resolve("word/document.xml", rel.id))
        blip = self.flat.document_root().find(".//" + F.q(F.A, "blip"))
        png_part = self.flat.resolve("word/document.xml", blip.get(F.q(F.R, "embed")))
        self.assertTrue(png_part.binary.startswith(b"\x89PNG"))
        svg_blip = blip.find(".//" + F.q(F.ASVG, "svgBlip"))
        self.assertIsNotNone(svg_blip)
        svg_part = self.flat.resolve("word/document.xml", svg_blip.get(F.q(F.R, "embed")))
        self.assertIn(b"<svg", svg_part.binary)
        self.assertEqual(png_part.content_type, F.CT_PNG)
        self.assertEqual(svg_part.content_type, F.CT_SVG)

    def test_media_carries_payload(self):
        doc = self.flat.document_root()
        blip = doc.find(".//" + F.q(F.A, "blip"))
        png_part = self.flat.resolve("word/document.xml", blip.get(F.q(F.R, "embed")))
        svg_blip = blip.find(".//" + F.q(F.ASVG, "svgBlip"))
        svg_part = self.flat.resolve("word/document.xml", svg_blip.get(F.q(F.R, "embed")))
        self.assertEqual(P.extract_png_payload(png_part.binary).id, self.payload.id)
        self.assertEqual(P.extract_svg_payload(svg_part.binary).ast, self.payload.ast)

    def test_extract_pictures(self):
        pictures = F.extract_pictures(self.flat)
        self.assertEqual(len(pictures), 1)
        pic = pictures[0]
        self.assertTrue(pic.inline)
        self.assertEqual(pic.position_half_points, -24)
        self.assertEqual(pic.width_emu, round(96.0 * 12700))
        self.assertEqual(pic.height_emu, round(35.0 * 12700))
        self.assertTrue(pic.png.startswith(b"\x89PNG"))
        self.assertIn(b"<svg", pic.svg)
        recovered = pic.recovered_payload()
        self.assertEqual(recovered.to_dict(), self.payload.to_dict())
        self.assertEqual(pic.recovered_metrics().baseline_pt, 12.0)
        self.assertEqual(F.first_picture_payload(self.xml).id, self.payload.id)

    def test_default_alt_text_and_custom_descr(self):
        self.assertEqual(F.build_flat_opc(self.payload, self.png, None, descr="custom"),
                         F.build_flat_opc(self.payload, self.png, None, descr="custom"))
        xml = F.build_flat_opc(self.payload, self.png, None, descr="custom descr")
        flat = F.parse_flat_opc(xml)
        self.assertEqual(F.extract_pictures(flat)[0].descr, "custom descr")


class TestBuildDisplay(unittest.TestCase):
    def setUp(self):
        self.payload = sample_payload(display=True)
        self.png = make_png()
        self.svg = make_svg()

    def test_display_unnumbered(self):
        xml = F.build_flat_opc(self.payload, self.png, self.svg, inline=False)
        flat = F.parse_flat_opc(xml)
        self.assertEqual(F.validate_flat_opc(flat), [])
        doc = flat.document_root()
        self.assertIsNone(doc.find(".//" + F.q(F.W, "position")))
        jc = doc.find(".//" + F.q(F.W, "jc"))
        self.assertEqual(jc.get(F.q(F.W, "val")), "center")
        self.assertNotIn("SEQ Equation", xml)
        self.assertIsNone(doc.find(".//" + F.q(F.W, "tabs")))

    def test_display_numbered(self):
        xml = F.build_flat_opc(self.payload, self.png, self.svg, inline=False, numbered=True,
                               seq_value=5, template="({n})")
        flat = F.parse_flat_opc(xml)
        self.assertEqual(F.validate_flat_opc(flat), [])
        doc = flat.document_root()
        tabs = doc.findall(".//" + F.q(F.W, "tab"))
        self.assertEqual(tabs[0].get(F.q(F.W, "val")), "center")
        self.assertEqual(tabs[0].get(F.q(F.W, "pos")), "4680")
        self.assertEqual(tabs[1].get(F.q(F.W, "val")), "right")
        self.assertEqual(tabs[1].get(F.q(F.W, "pos")), "9360")
        instr = "".join(el.text or "" for el in doc.iter(F.q(F.W, "instrText")))
        self.assertIn("SEQ Equation", instr)
        body_text = "".join(el.text or "" for el in doc.iter(F.q(F.W, "t")))
        self.assertIn("5", body_text)
        self.assertTrue(body_text.startswith("("))
        bookmark = doc.find(".//" + F.q(F.W, "bookmarkStart"))
        self.assertEqual(bookmark.get(F.q(F.W, "name")), P.bookmark_name(self.payload.id, number=True))
        self.assertIsNotNone(doc.find(".//" + F.q(F.W, "bookmarkEnd")))
        pictures = F.extract_pictures(flat)
        self.assertEqual(len(pictures), 1)
        self.assertTrue(pictures[0].inline)
        self.assertEqual(pictures[0].position_half_points, 0)

    def test_png_only_and_embedded_control(self):
        raw_png = make_png()
        xml = F.build_flat_opc(self.payload, raw_png, None, inline=True, embed_payload=False)
        flat = F.parse_flat_opc(xml)
        self.assertEqual(F.validate_flat_opc(flat), [])
        pic = F.extract_pictures(flat)[0]
        self.assertIsNone(P.extract_png_payload(pic.png))
        # With embedding enabled the same bytes carry the record.
        embedded = F.build_flat_opc(self.payload, raw_png, None, inline=True)
        pic2 = F.extract_pictures(F.parse_flat_opc(embedded))[0]
        self.assertEqual(P.extract_png_payload(pic2.png).id, self.payload.id)


class TestValidation(unittest.TestCase):
    def setUp(self):
        self.payload = sample_payload()
        self.xml = F.build_flat_opc(self.payload, make_png(), make_svg())

    def test_roundtrip_matches_inputs(self):
        flat = F.require_valid_flat_opc(self.xml)
        pic = F.extract_pictures(flat)[0]
        self.assertEqual(pic.payload.to_dict(), self.payload.to_dict())

    def test_reports_missing_main_part(self):
        errors = F.validate_flat_opc("<pkg:package xmlns:pkg='http://schemas.microsoft.com/office/2006/xmlPackage'/>")
        self.assertTrue(any("word/document.xml" in e for e in errors))

    def test_reports_dangling_relationship(self):
        flat = F.parse_flat_opc(self.xml)
        flat.rels["word/document.xml"].append(F.Relationship("rId999", F.RT_IMAGE, "media/missing.png"))
        errors = F.validate_flat_opc(flat)
        self.assertTrue(any("missing part" in e for e in errors))

    def test_reports_duplicate_relationship(self):
        flat = F.parse_flat_opc(self.xml)
        flat.rels["word/document.xml"].append(F.Relationship("rIdImgPng", F.RT_IMAGE, "media/other.png"))
        errors = F.validate_flat_opc(flat)
        self.assertTrue(any("duplicate relationship" in e for e in errors))

    def test_reports_bad_base64_and_malformed_xml(self):
        with self.assertRaises(P.PayloadError):
            F.parse_flat_opc("<pkg:package")
        bad = self.xml.replace("<pkg:binaryData>iVBOR", "<pkg:binaryData>@@@")
        with self.assertRaises(P.PayloadError):
            F.parse_flat_opc(bad)
        broken = self.xml.replace("</pkg:package>", "</pkg:other>")
        errors = F.validate_flat_opc(broken)
        self.assertTrue(errors)

    def test_reports_missing_picture_refs(self):
        flat = F.parse_flat_opc(self.xml)
        doc = flat.parts["word/document.xml"].xml
        for blip in list(doc.iter(F.q(F.A, "blip"))):
            blip.attrib.pop(F.q(F.R, "embed"), None)
        errors = F.validate_flat_opc(flat)
        self.assertTrue(any("r:embed" in e for e in errors))

    def test_parse_rejects_non_package(self):
        with self.assertRaises(P.PayloadError):
            F.parse_flat_opc("<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'/>")


class TestFlatOpcHelpers(unittest.TestCase):
    def test_document_xml_direct(self):
        payload = sample_payload()
        doc = F.build_document_xml(payload, inline=True, docpr_id=7, bookmark_id=9)
        xml = ET.tostring(doc, encoding="unicode")
        self.assertIn(f'id="7"', xml)
        self.assertIn(f"[eqe:v1:{payload.id}#r1]", xml)
        self.assertIn("w:position", xml)

    def test_media_names_sanitized(self):
        png_name, svg_name = F._media_names("eq_ABCDEFGHJKMN")
        self.assertTrue(png_name.endswith(".png"))
        self.assertTrue(svg_name.endswith(".svg"))
        self.assertNotIn("/", png_name)


if __name__ == "__main__":
    unittest.main()
