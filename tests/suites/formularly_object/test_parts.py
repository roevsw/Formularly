"""The part/content-type/relationship plan writers follow."""
from __future__ import annotations

import io
import unittest
import zipfile

import _support as S

from equation_editor.formularly_object import (plan_package_parts, scan_package)
from equation_editor.formularly_object import constants as C


def zip_names(data: bytes):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return set(zf.namelist())


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.payload = S.make_object(eq_id="eq_0123456789AB", kind="inline").to_payload()

    def test_word_plan_parts_and_relationships(self):
        plan = plan_package_parts(self.payload, "word", tags_index=None)
        parts = {p.part: p for p in plan.parts}
        self.assertEqual(parts["word/media/eqe_eq_0123456789AB.png"].content_type, C.CT_PNG)
        self.assertEqual(parts["word/media/eqe_eq_0123456789AB.svg"].content_type, C.CT_SVG)
        self.assertEqual(parts["word/embeddings/eqe_eq_0123456789AB.bin"].content_type, C.CT_OLE)
        self.assertTrue(parts["word/embeddings/eqe_eq_0123456789AB.bin"].override)
        self.assertEqual(parts["customXml/item1.xml"].content_type, C.CT_XML)
        self.assertEqual(parts["customXml/itemProps1.xml"].content_type, C.CT_CUSTOM_XML_PROPS)
        rels = {(r.source, r.type, r.target) for r in plan.relationships}
        self.assertIn(("word/document.xml", C.RT_IMAGE, "media/eqe_eq_0123456789AB.png"), rels)
        self.assertIn(("word/document.xml", C.RT_IMAGE, "media/eqe_eq_0123456789AB.svg"), rels)
        self.assertIn(("word/document.xml", C.RT_OLE_OBJECT, "embeddings/eqe_eq_0123456789AB.bin"), rels)
        self.assertIn(("word/document.xml", C.RT_CUSTOM_XML, "../customXml/item1.xml"), rels)
        self.assertIn(("customXml/item1.xml", C.RT_CUSTOM_XML_PROPS, "itemProps1.xml"), rels)
        self.assertEqual(plan.defaults["png"], C.CT_PNG)

    def test_powerpoint_plan_uses_slide_relative_targets(self):
        plan = plan_package_parts(self.payload, "powerpoint", include_ole=False,
                                  store_index=2, tags_index=1)
        rels = {(r.source, r.type, r.target) for r in plan.relationships}
        self.assertIn(("ppt/slides/slide1.xml", C.RT_IMAGE, "../media/eqe_eq_0123456789AB.png"), rels)
        self.assertIn(("ppt/slides/slide1.xml", C.RT_IMAGE, "../media/eqe_eq_0123456789AB.svg"), rels)
        self.assertIn(("ppt/slides/slide1.xml", C.RT_TAGS, "../tags/tag1.xml"), rels)
        self.assertIn(("ppt/presentation.xml", C.RT_CUSTOM_XML, "../customXml/item2.xml"), rels)
        part_names = {p.part for p in plan.parts}
        self.assertIn("ppt/tags/tag1.xml", part_names)
        self.assertIn("customXml/item2.xml", part_names)
        self.assertNotIn("ppt/embeddings/eqe_eq_0123456789AB.bin", part_names)

    def test_plan_matches_built_packages(self):
        drawing_plan = plan_package_parts(self.payload, "word", include_ole=False)
        docx = S.build_docx(self.payload, profile="drawing")
        self.assertLessEqual({p.part for p in drawing_plan.parts}, zip_names(docx))
        ole_plan = plan_package_parts(self.payload, "word")
        docx_ole = S.build_docx(self.payload, profile="ole")
        self.assertLessEqual({p.part for p in ole_plan.parts}, zip_names(docx_ole))
        ppt_plan = plan_package_parts(self.payload, "powerpoint", include_ole=False, tags_index=1)
        pptx = S.build_pptx(self.payload)
        self.assertLessEqual({p.part for p in ppt_plan.parts}, zip_names(pptx))

    def test_bad_arguments(self):
        with self.assertRaises(ValueError):
            plan_package_parts(self.payload, "excel")
        with self.assertRaises(ValueError):
            plan_package_parts({"id": "nope"}, "word")

    def test_report_get_payload_prefers_picture(self):
        report = scan_package(S.build_docx(self.payload))
        found = report.get_payload(self.payload["id"])
        self.assertEqual(found, self.payload)
        self.assertIsNone(report.get_payload("eq_9ZZZZZZZZZZZ"))


if __name__ == "__main__":
    unittest.main()
