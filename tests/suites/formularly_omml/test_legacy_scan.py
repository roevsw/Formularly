"""Legacy OMML scanner tests across document parts and anchors."""
from __future__ import annotations

import unittest
import xml.etree.ElementTree as ET

from support import (
    A14_NS, M_NS, OMML_SIMPLE_DISPLAY, OMML_SIMPLE_INLINE, P_NS, R_NS, W_NS,
    clark, legacy_pptx_shape, make_docx, make_pptx, mtef_sample, mq, pq,
    legacy_example, wq,
)

from equation_editor.formularly_omml.legacy import document_parts, scan_legacy, scan_report
from equation_editor.formularly_omml.opc import Package


class TestExampleScan(unittest.TestCase):
    def test_quadratic_example(self):
        p = legacy_example("quadratic-formula.docx")
        if p is None:
            self.skipTest("example unavailable")
        rep = scan_report(str(p))
        self.assertEqual(rep["format"], "docx")
        self.assertEqual(rep["count"], 1)
        eq = rep["equations"][0]
        self.assertEqual(eq["eq_id"], "eq_58TZT64EJSJ5")
        self.assertEqual(eq["anchor"]["type"], "sdt")
        self.assertEqual(eq["anchor"]["tag"], "meq:eq_58TZT64EJSJ5")
        self.assertEqual(eq["kind"], "inline")
        self.assertTrue(eq["has_record"])
        self.assertTrue(eq["record_ast_empty"])
        self.assertEqual(eq["latex"], r"x=\frac{-b\pm\sqrt{b^{2}-4ac}}{2a}")
        self.assertEqual(rep["store_records"], 1)

    def test_equation_samples_docx(self):
        p = legacy_example("equation-samples.docx")
        if p is None:
            self.skipTest("example unavailable")
        eqs = scan_legacy(str(p))
        self.assertEqual(len(eqs), 5)
        self.assertEqual([e.kind for e in eqs], ["inline", "display", "display", "display", "display"])
        self.assertEqual([e.eq_id for e in eqs],
                         ["eq_S9YAXP4K3B23", "eq_NFVEZ9KG1D22", "eq_REJY7PG2YEYB",
                          "eq_MPAVWF2SZ3CW", "eq_231E2P3MQE12"])
        self.assertTrue(all(e.anchor["type"] == "sdt" for e in eqs))
        self.assertTrue(all(e.record is not None for e in eqs))
        self.assertIn("matrix", [n.get("type") for n in eqs[3].ast["children"]
                                 for n in (n.get("slots", [[None]])[0] if n.get("template") == "fence" else [n])])

    def test_equation_samples_pptx(self):
        p = legacy_example("equation-samples.pptx")
        if p is None:
            self.skipTest("example unavailable")
        rep = scan_report(str(p))
        self.assertEqual(rep["format"], "pptx")
        self.assertEqual(rep["count"], 3)
        self.assertEqual([e["eq_id"] for e in rep["equations"]],
                         ["eq_5Q207Y2DRGHS", "eq_038ZCY3HQCCV", "eq_CNC1BG9255WW"])
        for e in rep["equations"]:
            self.assertEqual(e["anchor"]["type"], "shape")
            self.assertEqual(e["anchor"]["shape"]["shape_name"], f"Equation {e['eq_id']}")
            self.assertIn("MEQ_EQUATION", e["anchor"]["shape"]["tags"])

    def test_mtef_samples_have_no_omml(self):
        for name in ("blank-equation.docx", "quadratic-inline.docx", "quadratic-slide.pptx"):
            p = mtef_sample(name)
            if p is None:
                self.skipTest("sample unavailable")
            eqs = scan_legacy(str(p))
            self.assertEqual(eqs, [], name)


class TestSyntheticWordScan(unittest.TestCase):
    def test_parts_textboxes_tracked_changes_and_anchors(self):
        header = (
            f'<w:hdr xmlns:w="{W_NS}" xmlns:m="{M_NS}"><w:p>{OMML_SIMPLE_INLINE}</w:p></w:hdr>'
        )
        footnotes = (
            f'<w:footnotes xmlns:w="{W_NS}" xmlns:m="{M_NS}"><w:footnote w:id="1"><w:p>'
            f'{OMML_SIMPLE_DISPLAY}</w:p></w:footnote></w:footnotes>'
        )
        textbox_para = (
            f'<w:p xmlns:w="{W_NS}" xmlns:m="{M_NS}" xmlns:v="urn:schemas-microsoft-com:vml">'
            '<w:r><w:pict><v:shape style="width:100pt;height:20pt"><v:textbox><w:txbxContent>'
            f'<w:p>{OMML_SIMPLE_INLINE}</w:p>'
            '</w:txbxContent></v:textbox></v:shape></w:pict></w:r></w:p>'
        )
        tracked_para = (
            f'<w:p xmlns:w="{W_NS}" xmlns:m="{M_NS}">'
            '<w:ins w:id="1" w:author="A"><w:r><w:t>new </w:t></w:r>'
            f'{OMML_SIMPLE_INLINE}</w:ins>'
            '<w:del w:id="2" w:author="A"><w:r><w:delText>old</w:delText></w:r>'
            f'{OMML_SIMPLE_INLINE}</w:del>'
            '</w:p>'
        )
        sdt_para = (
            f'<w:sdt xmlns:w="{W_NS}" xmlns:m="{M_NS}"><w:sdtPr>'
            '<w:alias w:val="Equation"/><w:tag w:val="eqe:v1:eq_BBBBBBBBBBBB"/>'
            '<w:id w:val="7"/><w:lock w:val="sdtLocked"/></w:sdtPr>'
            f'<w:sdtContent><w:p>{OMML_SIMPLE_INLINE}</w:p></w:sdtContent></w:sdt>'
        )
        bookmark_para = (
            f'<w:p xmlns:w="{W_NS}" xmlns:m="{M_NS}">'
            '<w:bookmarkStart w:id="3" w:name="meq_eq_eq_CCCCCCCCCCCC"/>'
            f'{OMML_SIMPLE_INLINE}'
            '<w:bookmarkEnd w:id="3"/></w:p>'
        )
        data = make_docx([
            ("text", "Intro"),
            ("raw", textbox_para),
            ("raw", tracked_para),
            ("raw", sdt_para),
            ("raw", bookmark_para),
        ], header_xml=header, footnotes_xml=footnotes)
        pkg = Package(data)
        parts = document_parts(pkg)
        self.assertIn("word/document.xml", parts)
        self.assertIn("word/header1.xml", parts)
        self.assertIn("word/footnotes.xml", parts)
        eqs = scan_legacy(pkg)
        by_part = {}
        for e in eqs:
            by_part.setdefault(e.part, []).append(e)
        self.assertEqual(len(by_part["word/header1.xml"]), 1)
        self.assertEqual(len(by_part["word/footnotes.xml"]), 1)
        self.assertEqual(by_part["word/footnotes.xml"][0].kind, "display")
        main = by_part["word/document.xml"]
        self.assertEqual(len(main), 4)  # textbox, ins, sdt and bookmark; del excluded
        self.assertTrue(main[0].context["in_txbx"])
        self.assertTrue(main[1].context["in_ins"])
        sdt_eq = next(e for e in main if e.anchor.get("type") == "sdt")
        self.assertEqual(sdt_eq.eq_id, "eq_BBBBBBBBBBBB")
        self.assertEqual(sdt_eq.anchor["alias"], "Equation")
        self.assertEqual(sdt_eq.anchor["lock"], "sdtLocked")
        bm_eq = next(e for e in main if e.anchor.get("bookmark") == "meq_eq_eq_CCCCCCCCCCCC")
        self.assertEqual(bm_eq.eq_id, "eq_CCCCCCCCCCCC")
        self.assertEqual(bm_eq.anchor["type"], "bookmark")
        # Deleted content is only scanned on request.
        all_eqs = scan_legacy(pkg, include_deleted=True)
        self.assertEqual(len(all_eqs), 7)
        deleted = [e for e in all_eqs if e.context["in_del"]]
        self.assertEqual(len(deleted), 1)

    def test_numbered_bookmark_id_fallback(self):
        para = (
            f'<w:p xmlns:w="{W_NS}" xmlns:m="{M_NS}">'
            '<w:bookmarkStart w:id="4" w:name="meqnum_eq_DDDDDDDDDDDD"/>'
            f'{OMML_SIMPLE_DISPLAY}'
            '<w:bookmarkEnd w:id="4"/></w:p>'
        )
        data = make_docx([("raw", para)])
        eqs = scan_legacy(data)
        self.assertEqual(len(eqs), 1)
        self.assertEqual(eqs[0].eq_id, "eq_DDDDDDDDDDDD")
        self.assertEqual(eqs[0].anchor["numbered_bookmark"], "meqnum_eq_DDDDDDDDDDDD")


class TestSyntheticPptxScan(unittest.TestCase):
    def test_shape_name_and_tags(self):
        # Shape 1: anchor id in the shape name.
        shape1 = legacy_pptx_shape(OMML_SIMPLE_DISPLAY, name="Equation eq_EEEEEEEEEEEE",
                                   trailing_text="  (1)")
        # Shape 2: no id in name, id in description.
        shape2 = legacy_pptx_shape(OMML_SIMPLE_DISPLAY, name="Equation",
                                   descr="Equation eq_FFFFFFFFFFFF")
        # Shape 3: two equations in one text box.
        double_omml = OMML_SIMPLE_DISPLAY + OMML_SIMPLE_DISPLAY
        shape3 = legacy_pptx_shape(double_omml, name="Two equations")
        data = make_pptx([shape1, shape2, shape3])
        eqs = scan_legacy(data)
        self.assertEqual(len(eqs), 4)
        self.assertEqual(eqs[0].eq_id, "eq_EEEEEEEEEEEE")
        self.assertEqual(eqs[1].eq_id, "eq_FFFFFFFFFFFF")
        self.assertEqual(eqs[2].anchor["shape"]["shape_name"], "Two equations")
        self.assertEqual(eqs[3].anchor["shape"]["shape_name"], "Two equations")
        self.assertTrue(all(e.kind == "display" for e in eqs))
        # Fallback text is not parsed as an equation.
        self.assertTrue(all("legacy" not in e.linear for e in eqs))

    def test_tags_relationship_id(self):
        tpl = Package(make_pptx([]))
        slide = tpl.xml("ppt/slides/slide1.xml")
        sptree = next(e for e in slide.iter() if e.tag == pq("spTree"))
        nsmesh = (f'xmlns:p="{P_NS}" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                  f'xmlns:r="{R_NS}" xmlns:m="{M_NS}" xmlns:a14="{A14_NS}" '
                  'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"')
        tag_root = ET.Element(pq("tagLst"))
        tag = ET.SubElement(tag_root, pq("tag"))
        tag.set("name", "MEQ_EQUATION")
        tag.set("val", "eq_GGGGGGGGGGGG")
        tpl.create_xml("ppt/tags/tag1.xml", tag_root)
        ct = tpl.content_types()
        ct.ensure_override("ppt/tags/tag1.xml",
                           "application/vnd.openxmlformats-officedocument.presentationml.tags+xml")
        ct.flush()
        rels = tpl.rels("ppt/slides/slide1.xml")
        rid = rels.ensure("http://schemas.openxmlformats.org/officeDocument/2006/relationships/tags",
                          "ppt/tags/tag1.xml")
        rels.flush()
        shape_xml = legacy_pptx_shape(OMML_SIMPLE_DISPLAY, name="Equation")
        shape_xml = shape_xml.replace(
            "<p:nvPr/>", f'<p:nvPr><p:custDataLst><p:tags r:id="{rid}"/></p:custDataLst></p:nvPr>')
        shape = ET.fromstring(f"<root {nsmesh}>{shape_xml}</root>".encode())[0]
        for el in shape.iter():
            if el.tag == pq("cNvPr"):
                el.set("id", "2")
        sptree.append(shape)
        tpl.set_xml("ppt/slides/slide1.xml", slide)
        data = tpl.save()
        eqs = scan_legacy(data)
        self.assertEqual(len(eqs), 1)
        self.assertEqual(eqs[0].eq_id, "eq_GGGGGGGGGGGG")
        self.assertEqual(eqs[0].anchor["shape"]["tags"]["MEQ_EQUATION"], "eq_GGGGGGGGGGGG")


if __name__ == "__main__":
    unittest.main()
