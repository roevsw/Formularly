"""Payload containers (PNG/SVG), picture rendering and customXml store tests."""
from __future__ import annotations

import io
import json
import unittest
import zipfile

from support import M_NS, REPO, legacy_example, template_path

from equation_editor.formularly_omml.astmodel import (
    OwnEquationObject, canonical_json, char_node, create_math, template_node,
)
from equation_editor.formularly_omml.png_meta import (
    PAYLOAD_KEY, build_png, embed_png_payload, embed_svg_payload, extract_png_payload,
    extract_svg_payload, make_solid_png, png_chunks,
)
from equation_editor.formularly_omml.picture import PictureAsset, normalise_rendered, render_equation_picture
from equation_editor.formularly_omml.opc import Package
from equation_editor.formularly_omml.store import collect_own_objects, parse_store, write_store


def sample_object(eq_id="eq_ABCDEFGHJKLM", revision=2):
    ast = create_math([char_node("x"), char_node("="),
                       template_node("frac", [[char_node("1")], [char_node("2")]])])
    return OwnEquationObject.from_ast(ast, kind="display", eq_id=eq_id, revision=revision,
                                      source="editor", latex=r"x=\frac{1}{2}",
                                      metadata={"title": "Half"})


class TestPngPayload(unittest.TestCase):
    def test_itxt_roundtrip_unicode(self):
        obj = sample_object()
        base = make_solid_png(24, 12)
        self.assertEqual(png_chunks(base)[0][0], b"IHDR")
        embedded = embed_png_payload(base, obj.to_json())
        chunks = png_chunks(embedded)
        self.assertEqual(chunks[1][0], b"iTXt")
        payload = extract_png_payload(embedded)
        self.assertEqual(payload["id"], obj.id)
        self.assertEqual(canonical_json(payload["ast"]), canonical_json(obj.ast))
        self.assertEqual(payload["hashes"]["payload"], obj.hashes_computed()["payload"])

    def test_text_chunk_fallback_and_replace(self):
        obj = sample_object()
        base = make_solid_png(4, 4)
        first = embed_png_payload(base, obj.to_json(), itxt=False)
        self.assertEqual(png_chunks(first)[1][0], b"tEXt")
        self.assertEqual(extract_png_payload(first)["id"], obj.id)
        obj2 = sample_object("eq_ZZZZZZZZZZZZ", revision=5)
        second = embed_png_payload(first, obj2.to_json())
        texts = [c for c in png_chunks(second) if c[0] in (b"iTXt", b"tEXt")]
        self.assertEqual(len(texts), 1)
        self.assertEqual(extract_png_payload(second)["id"], obj2.id)

    def test_formularly_keyword_chunk_is_recognised(self):
        obj = sample_object()
        base = make_solid_png(6, 6)
        # A picture container that writes the keyword "Formularly".
        from equation_editor.formularly_omml.png_meta import _chunk
        chunks = png_chunks(base)
        chunks.insert(1, (b"iTXt", b"Formularly\x00\x00\x00\x00\x00" + obj.to_json().encode("utf-8")))
        from equation_editor.formularly_omml.png_meta import build_png
        embedded = build_png(chunks)
        self.assertEqual(extract_png_payload(embedded)["id"], obj.id)

    def test_plain_png_and_bad_data(self):
        base = make_solid_png(2, 2)
        self.assertIsNone(extract_png_payload(base))
        with self.assertRaises(ValueError):
            png_chunks(b"not a png")
        with self.assertRaises(ValueError):
            extract_png_payload(b"\x89PNG\r\n\x1a\n\x00\x00")

    def test_solid_png_is_decodable(self):
        data = make_solid_png(8, 5, (10, 20, 30, 255))
        try:
            from PIL import Image
        except Exception:
            self.skipTest("Pillow not installed")
        img = Image.open(io.BytesIO(data))
        self.assertEqual(img.size, (8, 5))


class TestSvgPayload(unittest.TestCase):
    def test_metadata_roundtrip_and_escaping(self):
        obj = sample_object()
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="10pt" height="10pt">'
               '<text>hi</text></svg>')
        embedded = embed_svg_payload(svg, obj.to_json())
        self.assertIn("<metadata", embedded.decode("utf-8"))
        self.assertNotIn("<text>&lt;", embedded.decode("utf-8"))
        back = extract_svg_payload(embedded)
        self.assertEqual(back["id"], obj.id)
        self.assertEqual(back["ast"], obj.ast)

    def test_replaces_existing_metadata_and_handles_cdata(self):
        obj = sample_object()
        svg = ('<svg xmlns="http://www.w3.org/2000/svg"><metadata id="x">old</metadata>'
               '<rect/></svg>')
        once = embed_svg_payload(svg, obj.to_json())
        twice = embed_svg_payload(once, obj.to_json())
        text = twice.decode("utf-8")
        self.assertEqual(text.count("<metadata"), 1)
        cdata = f'<svg xmlns="http://www.w3.org/2000/svg"><metadata><![CDATA[{obj.to_json()}]]></metadata></svg>'
        self.assertEqual(extract_svg_payload(cdata)["id"], obj.id)
        self.assertIsNone(extract_svg_payload("<svg><metadata>not json</metadata></svg>"))
        with self.assertRaises(ValueError):
            embed_svg_payload("<html></html>", "{}")


class TestPicture(unittest.TestCase):
    def test_render_metrics_and_payload(self):
        obj = sample_object()
        asset = render_equation_picture(obj, font_size_pt=14.0)
        self.assertGreater(asset.width_pt, 0)
        self.assertGreater(asset.height_pt, 0)
        self.assertGreater(asset.baseline_pt, 0)
        self.assertLess(asset.baseline_pt, asset.height_pt)
        self.assertEqual(extract_svg_payload(asset.svg)["id"], obj.id)
        self.assertEqual(extract_png_payload(asset.png)["id"], obj.id)
        self.assertEqual(obj.rendered["width_pt"], round(asset.width_pt, 3))
        self.assertEqual(obj.rendered["renderer"], asset.renderer)
        again = render_equation_picture(sample_object(), font_size_pt=14.0)
        self.assertEqual(asset.svg, again.svg)
        self.assertEqual(asset.png, again.png)

    def test_normalise_renderer_result(self):
        asset = PictureAsset(svg=b"<svg/>", png=b"png", width_pt=10, height_pt=20,
                             baseline_pt=4)
        self.assertIs(normalise_rendered(asset), asset)
        from_dict = normalise_rendered({"svg": "<svg/>", "png": b"x", "width_pt": "5",
                                        "height_pt": "8", "baseline_pt": "2"})
        self.assertEqual(from_dict.width_pt, 5.0)
        self.assertEqual(from_dict.svg, b"<svg/>")
        with self.assertRaises(TypeError):
            normalise_rendered(42)


class TestStore(unittest.TestCase):
    def test_parse_repo_example_store(self):
        p = legacy_example("quadratic-formula.docx")
        if p is None:
            self.skipTest("repository examples unavailable")
        pkg = Package(str(p))
        info = parse_store(pkg)
        self.assertEqual(info["part"], "customXml/item2.xml")
        self.assertIn("eq_58TZT64EJSJ5", info["records"])
        rec = info["records"]["eq_58TZT64EJSJ5"]
        self.assertEqual(rec["rev"], 3)
        self.assertEqual(rec["latex"].strip(), r"x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}")
        self.assertEqual(rec["ast"], {})
        self.assertIn("template", info["config"]["numbering"])

    def test_write_store_updates_and_preserves_other_records(self):
        p = legacy_example("quadratic-formula.docx")
        if p is None:
            self.skipTest("repository examples unavailable")
        pkg = Package(str(p))
        before = parse_store(pkg)
        obj = sample_object("eq_NEWNEWNEWNE", revision=1)
        res = write_store(pkg, "docx", [obj], config=before["config"])
        self.assertFalse(res["created"])
        data = pkg.save()
        pkg2 = Package(data)
        after = parse_store(pkg2)
        self.assertIn("eq_58TZT64EJSJ5", after["records"])
        self.assertIn("eq_NEWNEWNEWNE", after["records"])
        self.assertEqual(after["config"], before["config"])
        rec = after["records"]["eq_NEWNEWNEWNE"]
        self.assertEqual(rec["rev"], 1)
        self.assertEqual(rec["ast"]["type"], "math")
        self.assertEqual(len(rec["ast"]["children"]), 3)
        # Existing record content is untouched when not in the update list.
        self.assertEqual(after["records"]["eq_58TZT64EJSJ5"]["rev"], 3)

    def test_write_store_creates_parts_and_pptx_custdata(self):
        tpl = template_path("pptx")
        if tpl is None:
            self.skipTest("template unavailable")
        pkg = Package(str(tpl))
        obj = sample_object("eq_CREATECREATE", revision=2)
        res = write_store(pkg, "pptx", [obj])
        self.assertTrue(res["created"])
        self.assertEqual(res["part"], "customXml/item1.xml")
        data = pkg.save()
        pkg2 = Package(data)
        self.assertTrue(pkg2.has("customXml/item1.xml"))
        self.assertTrue(pkg2.has("customXml/itemProps1.xml"))
        self.assertTrue(pkg2.has("customXml/_rels/item1.xml.rels"))
        ct = pkg2.read("[Content_Types].xml").decode("utf-8")
        self.assertIn("/customXml/item1.xml", ct)
        self.assertIn("/customXml/itemProps1.xml", ct)
        pres = pkg2.read("ppt/presentation.xml").decode("utf-8")
        self.assertIn("<p:custDataLst>", pres)
        rels = pkg2.read("ppt/_rels/presentation.xml.rels").decode("utf-8")
        self.assertIn("customXml/item1.xml", rels)
        rels_part = pkg2.read("customXml/_rels/item1.xml.rels").decode("utf-8")
        self.assertIn("<Relationships xmlns=", rels_part)
        info = parse_store(pkg2)
        self.assertEqual(info["records"]["eq_CREATECREATE"]["rev"], 2)
        self.assertTrue(OwnEquationObject.from_dict(info["records"]["eq_CREATECREATE"]).validate()["ok"])

    def test_canonical_feq_store_read_and_write(self):
        tpl = template_path("docx")
        if tpl is None:
            self.skipTest("template unavailable")
        import xml.etree.ElementTree as ET
        from equation_editor.formularly_omml.astmodel import canonical_json, normalize_math
        obj = sample_object("eq_FEQSTORE0001", revision=6)
        pkg = Package(str(tpl))
        feq_ns = "urn:formularly:equation:1"
        root = ET.Element(f"{{{feq_ns}}}equations")
        root.set("version", "1")
        eq = ET.SubElement(root, f"{{{feq_ns}}}equation")
        eq.set("id", obj.id)
        eq.set("rev", "6")
        eq.set("kind", "display")
        eq.set("source", "editor")
        payload = obj.to_dict()
        payload["format"] = "formularly-equation"
        payload["rev"] = payload.pop("revision")
        payload["render"] = payload.pop("rendered", {})
        ET.SubElement(eq, f"{{{feq_ns}}}payload").text = canonical_json(payload)
        pkg.create_xml("customXml/item1.xml", root)
        data = pkg.save()
        pkg2 = Package(data)
        info = parse_store(pkg2)
        self.assertEqual(info["namespace"], "feq")
        self.assertIn("eq_FEQSTORE0001", info["records"])
        found = collect_own_objects(pkg2)
        self.assertTrue(any(o.id == "eq_FEQSTORE0001" for o in found))
        # Updating writes a canonical feq record into the same part.
        extra = sample_object("eq_FEQSTORE0002", revision=1)
        res = write_store(pkg2, "docx", [extra])
        self.assertEqual(res["namespace"], "feq")
        pkg3 = Package(pkg2.save())
        info3 = parse_store(pkg3)
        self.assertIn("eq_FEQSTORE0001", info3["records"])
        self.assertIn("eq_FEQSTORE0002", info3["records"])
        xml = pkg3.read("customXml/item1.xml").decode("utf-8")
        self.assertIn("formularly:equation:1", xml)
        self.assertIn("<feq:payload>", xml)

    def test_collect_own_objects_from_media_without_store(self):
        tpl = template_path("docx")
        if tpl is None:
            self.skipTest("template unavailable")
        pkg = Package(str(tpl))
        obj = sample_object()
        asset = render_equation_picture(obj)
        pkg.set_bytes("word/media/picture.png", asset.png)
        pkg.set_bytes("word/media/picture.svg", asset.svg)
        found = collect_own_objects(pkg)
        ids = {o.id for o in found}
        self.assertIn(obj.id, ids)
        self.assertEqual([o.revision for o in found if o.id == obj.id], [2])


if __name__ == "__main__":
    unittest.main()
