"""Tests for package registration and Word/PowerPoint anchor markup."""
from __future__ import annotations

import unittest
import xml.etree.ElementTree as ET

import _support
from equation_editor.formularly_ole import cfb
from equation_editor.formularly_ole import embed
from equation_editor.formularly_ole import oleobject as oo

try:
    from equation_editor.eqbridge.opc import Package
except Exception:  # pragma: no cover - the repository package is always present in-tree
    Package = None

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
V = "urn:schemas-microsoft-com:vml"
O = "urn:schemas-microsoft-com:office:office"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def _object_bytes(**kwargs):
    record = _support.sample_record(**kwargs)
    return oo.build_equation_object(
        record, preview=_support.tiny_png(),
        render={"width_pt": 96.3, "height_pt": 34.6, "baseline_pt": 12.0})


class MeasurementTests(unittest.TestCase):
    def test_units(self):
        self.assertEqual(embed.pt_to_emu(96.0), 1219200)
        self.assertEqual(embed.pt_to_twips(96.0), 1920)
        self.assertEqual(embed.pt_to_twips(34.6), 692)
        self.assertEqual(embed.baseline_position_half_points(12.0), -24)
        self.assertEqual(embed.baseline_position_half_points(2.0), -4)
        self.assertEqual(embed.baseline_position_half_points(0.0), 0)
        self.assertEqual(embed.baseline_position_half_points(12.25), -25)
        self.assertEqual(embed.baseline_position_half_points(12.24), -24)

    def test_relative_targets(self):
        self.assertEqual(embed.relative_target("word/document.xml",
                                               "word/embeddings/formularlyObject1.bin"),
                         "embeddings/formularlyObject1.bin")
        self.assertEqual(embed.relative_target("ppt/slides/slide1.xml",
                                               "ppt/embeddings/formularlyObject1.bin"),
                         "../embeddings/formularlyObject1.bin")
        self.assertEqual(embed.relative_target("ppt/slides/slide1.xml",
                                               "ppt/media/formularlyEq1.png"),
                         "../media/formularlyEq1.png")
        self.assertEqual(embed.resolve_target("ppt/slides/slide1.xml",
                                              "../media/formularlyEq1.png"),
                         "ppt/media/formularlyEq1.png")
        self.assertEqual(embed.rels_source_part("word/_rels/document.xml.rels"),
                         "word/document.xml")
        self.assertEqual(embed.rels_source_part("_rels/.rels"), "")

    def test_object_id_is_stable(self):
        first = embed.object_id_for("eq_ABC")
        self.assertEqual(first, embed.object_id_for("eq_ABC"))
        self.assertTrue(first.startswith("_"))
        self.assertTrue(first[1:].isdigit())


@unittest.skipIf(Package is None, "equation_editor.eqbridge is not importable")
class DocxPackageTests(unittest.TestCase):
    def _load(self, data):
        package = Package()
        package.load_bytes(data)
        return package

    def test_embed_and_extract_docx(self):
        package = self._load(_support.make_minimal_docx())
        obj_bytes = _object_bytes()
        ref = embed.add_embedded_equation(package, "docx", obj_bytes)
        self.assertEqual(ref.object_part, "word/embeddings/formularlyObject1.bin")
        self.assertEqual(ref.preview_part, "word/media/formularlyEq1.png")
        self.assertEqual(ref.source_part, "word/document.xml")
        self.assertEqual(ref.preview_ext, "png")
        self.assertNotEqual(ref.object_rid, ref.preview_rid)
        self.assertEqual(package.read_bytes(ref.object_part), obj_bytes)
        self.assertEqual(package.read_bytes(ref.preview_part), _support.tiny_png())
        types = package.content_types()
        self.assertEqual(types.content_type(ref.object_part),
                         "application/vnd.openxmlformats-officedocument.oleObject")
        self.assertEqual(types.content_type(ref.preview_part), "image/png")

        anchor = embed.word_inline_run_xml(ref, 96.3, 34.6, 12.0)
        self._insert_anchor(package, anchor)
        saved = package.save()
        reopened = self._load(saved)
        self.assertEqual(reopened.validate()["errors"], [])
        found = list(embed.iter_formularly_objects(reopened))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].part_name, ref.object_part)
        self.assertEqual(found[0].source_part, "word/document.xml")
        self.assertEqual(found[0].obj.id, _support.sample_record()["id"])
        self.assertEqual(found[0].obj.rev, 3)
        self.assertEqual(found[0].obj.preview, _support.tiny_png())

    def _insert_anchor(self, package, anchor_xml):
        from lxml import etree
        root = package.root("word/document.xml")
        paragraph = root.find(".//{%s}p" % W)
        run = etree.fromstring(anchor_xml)
        paragraph.insert(len(paragraph) - 1, run)
        package.set_root("word/document.xml", root)

    def test_anchor_markup_shape(self):
        package = self._load(_support.make_minimal_docx())
        ref = embed.add_embedded_equation(package, "docx", _object_bytes())
        xml = embed.word_inline_run_xml(ref, 96.3, 34.6, 12.0)
        run = ET.fromstring(xml)
        self.assertEqual(run.tag, "{%s}r" % W)
        position = run.find("{%s}rPr/{%s}position" % (W, W))
        self.assertEqual(position.get("{%s}val" % W), "-24")
        obj = run.find("{%s}object" % W)
        self.assertIsNotNone(obj)
        self.assertEqual(obj.get("{%s}dxaOrig" % W), "1926")
        self.assertEqual(obj.get("{%s}dyaOrig" % W), "692")
        shapetype = obj.find("{%s}shapetype" % V)
        self.assertIsNotNone(shapetype)
        self.assertEqual(shapetype.get("id"), "_x0000_t75")
        shape = obj.find("{%s}shape" % V)
        self.assertEqual(shape.get("style"), "width:96.3pt;height:34.6pt")
        self.assertEqual(shape.get("{%s}ole" % O), "")
        image = shape.find("{%s}imagedata" % V)
        self.assertEqual(image.get("{%s}id" % R), ref.preview_rid)
        ole = obj.find("{%s}OLEObject" % O)
        self.assertEqual(ole.get("ProgID"), oo.PROGID)
        self.assertEqual(ole.get("Type"), "Embed")
        self.assertEqual(ole.get("DrawAspect"), "Content")
        self.assertEqual(ole.get("ShapeID"), shape.get("id"))
        self.assertEqual(ole.get("{%s}id" % R), ref.object_rid)
        self.assertTrue(ole.get("ObjectID").startswith("_"))
        # Without the shape type the object still carries the same links.
        xml2 = embed.word_ole_object_xml(ref, 96.3, 34.6, include_shapetype=False,
                                         shape_id="_x0000_i2000", object_id="_12345")
        obj2 = ET.fromstring(xml2)
        self.assertIsNone(obj2.find("{%s}shapetype" % V))
        self.assertEqual(obj2.find("{%s}shape" % V).get("id"), "_x0000_i2000")
        self.assertEqual(obj2.find("{%s}OLEObject" % O).get("ObjectID"), "_12345")

    def test_multiple_equations_get_distinct_parts(self):
        package = self._load(_support.make_minimal_docx())
        refs = []
        for i in range(3):
            obj = _object_bytes(eq_id="eq_MULTI%08d" % i, rev=i + 1)
            refs.append(embed.add_embedded_equation(package, "docx", obj))
        self.assertEqual([r.object_part for r in refs],
                         ["word/embeddings/formularlyObject%d.bin" % n for n in (1, 2, 3)])
        self.assertEqual([r.preview_part for r in refs],
                         ["word/media/formularlyEq%d.png" % n for n in (1, 2, 3)])
        rids = [r.object_rid for r in refs] + [r.preview_rid for r in refs]
        self.assertEqual(len(set(rids)), 6)
        saved = package.save()
        reopened = self._load(saved)
        self.assertEqual(reopened.validate()["errors"], [])
        found = list(embed.iter_formularly_objects(reopened))
        self.assertEqual(sorted(f.obj.id for f in found),
                         ["eq_MULTI%08d" % i for i in range(3)])

    def test_explicit_index_and_object_preview(self):
        package = self._load(_support.make_minimal_docx())
        obj = _object_bytes()
        ref = embed.add_embedded_equation(package, "docx", obj, index=7)
        self.assertEqual(ref.object_part, "word/embeddings/formularlyObject7.bin")
        self.assertEqual(ref.preview_part, "word/media/formularlyEq7.png")
        self.assertEqual(ref.index, 7)
        with self.assertRaises(ValueError):
            embed.add_embedded_equation(package, "docx", obj, preview_ext="weird",
                                        index=8)
        with self.assertRaises(ValueError):
            embed.add_embedded_equation(package, "docx", obj, index=7)

    def test_rejects_non_formularly_object(self):
        package = self._load(_support.make_minimal_docx())
        with self.assertRaises(oo.EquationObjectError):
            embed.add_embedded_equation(package, "docx", _support.handcrafted_cfb())

    def test_add_with_external_preview_keeps_object_consistent(self):
        package = self._load(_support.make_minimal_docx())
        obj = oo.build_equation_object(_support.sample_record())
        picture = _support.tiny_png()
        ref = embed.add_embedded_equation(package, "docx", obj, preview_bytes=picture)
        stored = package.read_bytes(ref.object_part)
        self.assertNotEqual(stored, obj)
        parsed = oo.parse_equation_object(stored)
        self.assertEqual(parsed.preview, picture)
        self.assertEqual(package.read_bytes(ref.preview_part), picture)
        self.assertEqual(package.validate()["errors"], [])
        # A different picture cannot silently disagree with the object.
        other = _support.tiny_png(rgb=(1, 2, 3))
        with self.assertRaises(ValueError):
            embed.add_embedded_equation(package, "docx", stored, preview_bytes=other,
                                        index=9)

    def test_update_in_place_keeps_parts_and_relationships(self):
        package = self._load(_support.make_minimal_docx())
        obj = _object_bytes()
        ref = embed.add_embedded_equation(package, "docx", obj)
        record = oo.parse_equation_object(obj).record_dict()
        record["rev"] = 2
        record["updated"] = "2026-05-06T07:08:09Z"
        updated = embed.update_embedded_equation(package, ref, record)
        self.assertEqual(updated.rev, 2)
        self.assertEqual(updated.preview, _support.tiny_png())
        self.assertEqual(updated.payload["render"]["width_pt"], 96.3)
        self.assertEqual(updated.payload["render"]["baseline_pt"], 12.0)
        self.assertEqual(package.read_bytes(ref.object_part), updated.to_bytes())
        self.assertEqual(package.read_bytes(ref.preview_part), _support.tiny_png())
        self.assertEqual(package.validate()["errors"], [])
        found = list(embed.iter_formularly_objects(package))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].obj.rev, 2)
        self.assertEqual(found[0].part_name, ref.object_part)

    def test_update_with_new_preview(self):
        package = self._load(_support.make_minimal_docx())
        ref = embed.add_embedded_equation(package, "docx", _object_bytes())
        record = oo.parse_equation_object(_object_bytes()).record_dict()
        record["rev"] = 5
        new_picture = _support.tiny_png(width=12, height=6, rgb=(9, 99, 180))
        updated = embed.update_embedded_equation(package, ref, record, preview=new_picture)
        self.assertEqual(updated.rev, 5)
        self.assertEqual(updated.preview, new_picture)
        self.assertEqual(package.read_bytes(ref.preview_part), new_picture)

    def test_remove_embedding(self):
        package = self._load(_support.make_minimal_docx())
        ref = embed.add_embedded_equation(package, "docx", _object_bytes())
        self.assertEqual(len(list(embed.iter_formularly_objects(package))), 1)
        embed.remove_embedded_equation(package, ref)
        self.assertFalse(package.has(ref.object_part))
        self.assertFalse(package.has(ref.preview_part))
        self.assertEqual(list(embed.iter_formularly_objects(package)), [])
        self.assertEqual(package.validate()["errors"], [])

    def test_external_relationship_is_ignored(self):
        package = self._load(_support.make_minimal_docx())
        rels = package.rels("word/document.xml")
        rels.add(embed.RT_OLE_OBJECT, "https://example.invalid/equation.bin",
                 target_mode="External")
        self.assertEqual(list(embed.iter_formularly_objects(package)), [])

    def test_no_preview_anchor_raises(self):
        package = self._load(_support.make_minimal_docx())
        obj = oo.build_equation_object(_support.sample_record())
        ref = embed.add_embedded_equation(package, "docx", obj)
        self.assertIsNone(ref.preview_part)
        with self.assertRaises(ValueError):
            embed.word_ole_object_xml(ref, 10.0, 5.0)
        with self.assertRaises(ValueError):
            embed.pptx_graphic_frame_xml(ref, x_emu=0, y_emu=0, cx_emu=1, cy_emu=1)


@unittest.skipIf(Package is None, "equation_editor.eqbridge is not importable")
class PptxPackageTests(unittest.TestCase):
    def _load(self, data):
        package = Package()
        package.load_bytes(data)
        return package

    def test_embed_and_extract_pptx(self):
        package = self._load(_support.make_minimal_pptx())
        with self.assertRaises(ValueError):
            embed.add_embedded_equation(package, "pptx", _object_bytes())
        obj_bytes = _object_bytes(kind="display")
        ref = embed.add_embedded_equation(package, "pptx", obj_bytes,
                                          source_part="ppt/slides/slide1.xml")
        self.assertEqual(ref.object_part, "ppt/embeddings/formularlyObject1.bin")
        self.assertEqual(ref.preview_part, "ppt/media/formularlyEq1.png")
        frame = embed.pptx_graphic_frame_xml(
            ref, x_emu=2387600, y_emu=1782763, cx_emu=1219200, cy_emu=444500,
            shape_id=2, name="Formularly Equation")
        from lxml import etree
        slide = package.root("ppt/slides/slide1.xml")
        tree = slide.find(".//{%s}spTree" % P)
        tree.append(etree.fromstring(frame))
        package.set_root("ppt/slides/slide1.xml", slide)
        saved = package.save()
        reopened = self._load(saved)
        self.assertEqual(reopened.validate()["errors"], [])
        found = list(embed.iter_formularly_objects(reopened))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].part_name, ref.object_part)
        self.assertEqual(found[0].obj.kind, "display")
        # Relationship targets resolve from the slide part.
        rels = {item["id"]: item for item in reopened.rels("ppt/slides/slide1.xml").items()}
        self.assertEqual(rels[ref.object_rid]["target"],
                         "../embeddings/formularlyObject1.bin")
        self.assertEqual(rels[ref.preview_rid]["target"], "../media/formularlyEq1.png")

    def test_graphic_frame_markup(self):
        package = self._load(_support.make_minimal_pptx())
        ref = embed.add_embedded_equation(package, "pptx", _object_bytes(),
                                          source_part="ppt/slides/slide1.xml")
        xml = embed.pptx_graphic_frame_xml(ref, x_emu=100, y_emu=200, cx_emu=300,
                                           cy_emu=400, shape_id=5, name="Equation 5")
        frame = ET.fromstring(xml)
        self.assertEqual(frame.tag, "{%s}graphicFrame" % P)
        c_nv = frame.find("{%s}nvGraphicFramePr/{%s}cNvPr" % (P, P))
        self.assertEqual(c_nv.get("id"), "5")
        self.assertEqual(c_nv.get("name"), "Equation 5")
        xfrm = frame.find("{%s}xfrm" % P)
        self.assertEqual(xfrm.find("{%s}off" % A).get("x"), "100")
        self.assertEqual(xfrm.find("{%s}ext" % A).get("cy"), "400")
        data = frame.find("{%s}graphic/{%s}graphicData" % (A, A))
        self.assertEqual(data.get("uri"), embed.OBJ_INFO_URI)
        alt = data.find("{%s}AlternateContent" % MC)
        self.assertIsNotNone(alt)
        choice = alt.find("{%s}Choice" % MC)
        self.assertEqual(choice.get("Requires"), "v")
        ole = choice.find("{%s}oleObj" % P)
        self.assertEqual(ole.get("progId"), oo.PROGID)
        self.assertEqual(ole.get("{%s}id" % R), ref.object_rid)
        self.assertEqual(ole.get("imgW"), "300")
        self.assertEqual(ole.get("imgH"), "400")
        self.assertIsNotNone(ole.find("{%s}embed" % P))
        fallback = alt.find("{%s}Fallback" % MC)
        pic = fallback.find("{%s}oleObj/{%s}pic" % (P, P))
        self.assertIsNotNone(pic)
        blip = pic.find("{%s}blipFill/{%s}blip" % (P, A))
        self.assertEqual(blip.get("{%s}embed" % R), ref.preview_rid)
        pic_xfrm = pic.find("{%s}spPr/{%s}xfrm" % (P, A))
        self.assertEqual(pic_xfrm.find("{%s}off" % A).get("x"), "100")
        self.assertEqual(pic_xfrm.find("{%s}ext" % A).get("cx"), "300")

    def test_remove_pptx_embedding(self):
        package = self._load(_support.make_minimal_pptx())
        ref = embed.add_embedded_equation(package, "pptx", _object_bytes(),
                                          source_part="ppt/slides/slide1.xml")
        embed.remove_embedded_equation(package, ref)
        self.assertEqual(package.validate()["errors"], [])
        self.assertEqual(list(embed.iter_formularly_objects(package)), [])


if __name__ == "__main__":
    unittest.main()
