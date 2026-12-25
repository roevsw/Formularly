"""End-to-end validation of small .docx and .pptx packages with owned objects."""
from __future__ import annotations

import io
import json
import unittest
import zipfile

import _support as S

from equation_editor.formularly_object import (EquationObject, build_store_xml, canonical_json,
                               embed_png_payload, embed_svg_payload)
from equation_editor.formularly_object import constants as C
from equation_editor.formularly_object import payloads_in_package, scan_package, validate_package
from equation_editor.formularly_object.anchors import bookmark_for
from equation_editor.formularly_object.containers import _encode_text, _png_chunk


def unzip(data: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def rebuild(parts: dict) -> bytes:
    return S.zip_bytes(parts)


def replace_in(parts: dict, name: str, old: str, new: str) -> dict:
    out = dict(parts)
    text = out[name].decode("utf-8")
    assert old in text, f"{old!r} not found in {name}"
    out[name] = text.replace(old, new, 1).encode("utf-8")
    return out


def codes(report, *, errors_only: bool = True):
    out = [i.code for i in report.errors]
    if not errors_only:
        out += [i.code for i in report.warnings]
    return out


class DocxCleanTests(unittest.TestCase):
    def test_drawing_inline_document(self):
        payload = S.make_object(kind="inline").to_payload()
        report = scan_package(S.build_docx(payload, profile="drawing"))
        self.assertTrue(report.ok, report.to_dict())
        self.assertEqual(report.warnings, [])
        self.assertEqual(report.kind, "docx")
        self.assertEqual(report.stats["equations"], 1)
        self.assertEqual(report.stats["compatibility_mode"], "15")
        self.assertEqual(report.stats["png_carriers"], 1)
        self.assertEqual(report.stats["svg_carriers"], 1)
        self.assertEqual(report.stats["store_records"], 1)
        anchor = [a for a in report.anchors if a.id == payload["id"]][0]
        self.assertEqual(anchor.anchor_kind, "word.drawing")
        self.assertEqual(anchor.position_half_points, -12)
        self.assertEqual(anchor.extent_cx, 609600)
        self.assertEqual(anchor.extent_cy, 228600)
        self.assertIn("word.sdt", anchor.kinds)
        self.assertTrue(anchor.has_picture)

    def test_ole_inline_document(self):
        payload = S.make_object(kind="inline").to_payload()
        report = scan_package(S.build_docx(payload, profile="ole"))
        self.assertTrue(report.ok, report.to_dict())
        self.assertEqual(report.warnings, [])
        self.assertEqual(report.stats["ole_carriers"], 1)
        anchor = [a for a in report.anchors if a.id == payload["id"]][0]
        self.assertEqual(anchor.anchor_kind, "word.ole")
        self.assertEqual(anchor.dxa_orig, 960)
        self.assertEqual(anchor.dya_orig, 360)
        self.assertEqual(anchor.vml_width_pt, 48.0)
        self.assertEqual(anchor.vml_height_pt, 18.0)
        self.assertEqual(anchor.position_half_points, -12)

    def test_display_numbered_document(self):
        eq_id = "eq_0123456789AB"
        numbering = {"enabled": True, "seq_name": "Equation", "template": "({n})",
                     "bookmark": bookmark_for(eq_id, numbered=True), "value": 1}
        payload = S.make_object(eq_id=eq_id, kind="display", numbering=numbering).to_payload()
        report = scan_package(S.build_docx(payload, profile="ole", numbered=True))
        self.assertTrue(report.ok, report.to_dict())
        self.assertEqual(report.warnings, [])
        anchor = [a for a in report.anchors if a.id == eq_id][0]
        self.assertIn("word.bookmark_number", anchor.kinds)
        self.assertIn("SEQ Equation", anchor.instr_text)
        self.assertIn(("center", 4680), anchor.tabs)
        self.assertIn(("right", 9360), anchor.tabs)

    def test_display_unnumbered_document(self):
        payload = S.make_object(kind="display").to_payload()
        parts = unzip(S.build_docx(payload, profile="ole"))
        # replace the inline paragraph with an unnumbered centred display paragraph
        import re
        block = S.word_display_paragraph(payload, numbered=False)
        text = parts["word/document.xml"].decode("utf-8")
        text = re.sub(r"<w:p>.*?</w:p>", block, text, count=1, flags=re.DOTALL)
        parts["word/document.xml"] = text.encode("utf-8")
        report = scan_package(rebuild(parts))
        self.assertTrue(report.ok, report.to_dict())
        self.assertEqual(report.warnings, [])
        anchor = [a for a in report.anchors if a.id == payload["id"]][0]
        self.assertIn(("center", 4680), anchor.tabs)

    def test_table_cell_display_document(self):
        eq_id = "eq_0123456789AB"
        numbering = {"enabled": True, "seq_name": "Equation", "template": "({n})",
                     "bookmark": bookmark_for(eq_id, numbered=True), "value": 1}
        payload = S.make_object(eq_id=eq_id, kind="display", numbering=numbering).to_payload()
        table = S.word_table_with_display(payload, cell_width=4000)
        report = scan_package(S.build_docx(payload, profile="ole", block_xml=table))
        self.assertTrue(report.ok, report.to_dict())
        anchor = [a for a in report.anchors if a.id == eq_id][0]
        self.assertEqual(anchor.cell_width, 4000)
        self.assertIn(("center", 1892), anchor.tabs)
        self.assertIn(("right", 3784), anchor.tabs)

    def test_alternate_content_choice_and_fallback_merge(self):
        payload = S.make_object(kind="inline").to_payload()
        block = S.word_alternate_content_block(payload)
        report = scan_package(S.build_docx(payload, profile="drawing", block_xml=block))
        self.assertTrue(report.ok, report.to_dict())
        self.assertEqual(report.warnings, [])
        anchors = [a for a in report.anchors if a.id == payload["id"]]
        self.assertEqual(len(anchors), 1)
        self.assertEqual(anchors[0].anchor_kind, "word.drawing")
        self.assertIn("word.vml_picture", anchors[0].kinds)
        self.assertEqual(anchors[0].position_half_points, -12)

    def test_legacy_content_control_tag_is_a_warning(self):
        payload = S.make_object(kind="inline").to_payload()
        parts = unzip(S.build_docx(payload))
        parts = replace_in(parts, "word/document.xml", f"eqe:v1:{payload['id']}", f"meq:{payload['id']}")
        report = scan_package(rebuild(parts))
        self.assertTrue(report.ok, report.to_dict())
        self.assertIn("anchor.legacy_tag", [i.code for i in report.warnings])
        self.assertEqual(report.stats["legacy_tags"], 1)

    def test_report_serialises_to_json(self):
        payload = S.make_object(kind="inline").to_payload()
        report = scan_package(S.build_docx(payload))
        blob = json.dumps(report.to_dict())
        self.assertIn(payload["id"], blob)
        self.assertEqual(payloads_in_package(S.build_docx(payload)),
                         [payload])


class PptxCleanTests(unittest.TestCase):
    def test_picture_slide_validates_clean(self):
        payload = S.make_object(kind="display").to_payload()
        report = scan_package(S.build_pptx(payload))
        self.assertTrue(report.ok, report.to_dict())
        self.assertEqual(report.warnings, [])
        self.assertEqual(report.kind, "pptx")
        self.assertEqual(report.stats["equations"], 1)
        anchor = [a for a in report.anchors if a.id == payload["id"]][0]
        self.assertEqual(anchor.anchor_kind, "ppt.picture")
        self.assertEqual(anchor.extent_cx, 609600)
        self.assertEqual(anchor.extent_cy, 228600)
        self.assertEqual(anchor.tags[C.PPT_TAG_ID], payload["id"])
        self.assertTrue(anchor.descr)

    def test_slide_without_tags_still_validates(self):
        payload = S.make_object(kind="display").to_payload()
        report = scan_package(S.build_pptx(payload, include_tags=False))
        self.assertTrue(report.ok, report.to_dict())
        anchor = [a for a in report.anchors if a.id == payload["id"]][0]
        self.assertEqual(anchor.tags, {})
        self.assertTrue(anchor.shape_name.startswith(C.SHAPE_NAME_PREFIX))


class DocxMutationTests(unittest.TestCase):
    def setUp(self):
        self.payload = S.make_object(kind="inline").to_payload()
        self.parts = unzip(S.build_docx(self.payload, profile="drawing"))

    def scan(self, parts):
        return scan_package(rebuild(parts))

    def test_baseline_mismatch(self):
        parts = replace_in(self.parts, "word/document.xml", 'w:val="-12"', 'w:val="-10"')
        self.assertIn("anchor.baseline_mismatch", codes(self.scan(parts)))

    def test_baseline_missing(self):
        parts = replace_in(self.parts, "word/document.xml",
                           '<w:rPr><w:position w:val="-12"/></w:rPr>', "")
        self.assertIn("anchor.baseline_missing", codes(self.scan(parts)))

    def test_extent_mismatch(self):
        parts = replace_in(self.parts, "word/document.xml",
                           '<wp:extent cx="609600" cy="228600"/>', '<wp:extent cx="609601" cy="228600"/>')
        self.assertIn("anchor.extent_mismatch", codes(self.scan(parts)))

    def test_locked_content_control(self):
        parts = replace_in(self.parts, "word/document.xml", '<w:id w:val="11"/>',
                           '<w:lock w:val="sdtLocked"/><w:id w:val="11"/>')
        self.assertIn("anchor.locked_control", codes(self.scan(parts)))

    def test_omml_inside_owned_anchor(self):
        parts = replace_in(self.parts, "word/document.xml", "</w:sdtContent>",
                           "<m:oMath/></w:sdtContent>")
        self.assertIn("anchor.contains_omml", codes(self.scan(parts)))

    def test_compatibility_mode_warning(self):
        payload = self.payload
        report = scan_package(S.build_docx(payload, compat=None))
        self.assertTrue(report.ok, report.to_dict())
        self.assertIn("word.compatibility_mode", [i.code for i in report.warnings])

    def test_wrong_png_content_type(self):
        parts = replace_in(self.parts, "[Content_Types].xml",
                           '<Default Extension="png" ContentType="image/png"/>',
                           '<Default Extension="png" ContentType="image/jpeg"/>')
        self.assertIn("opc.content_type_wrong", codes(self.scan(parts)))

    def test_dangling_relationship_id(self):
        parts = replace_in(self.parts, "word/document.xml", 'r:embed="rIdPng"', 'r:embed="rIdNope"')
        self.assertIn("opc.rel_id_dangling", codes(self.scan(parts)))

    def test_missing_relationship_target(self):
        parts = dict(self.parts)
        del parts[f"word/media/eqe_{self.payload['id']}.png"]
        self.assertIn("opc.rel_target_missing", codes(self.scan(parts)))

    def test_carrier_mismatch(self):
        other = EquationObject.from_payload(self.payload)
        other.metadata = dict(other.metadata, title="Changed title")
        other.stamp()
        parts = dict(self.parts)
        svg = embed_svg_payload(S.make_svg(), other.to_payload())
        parts[f"word/media/eqe_{self.payload['id']}.svg"] = svg
        self.assertIn("payload.carrier_mismatch", codes(self.scan(parts)))

    def test_png_rev_mirror_mismatch(self):
        parts = dict(self.parts)
        name = f"word/media/eqe_{self.payload['id']}.png"
        png = parts[name]
        end = png.rfind(b"\x00\x00\x00\x00IEND")
        extra = _png_chunk(b"tEXt", _encode_text("Formularly-Rev", "99"))
        parts[name] = png[:end] + extra + png[end:]
        self.assertIn("png.rev_mirror_mismatch", codes(self.scan(parts)))

    def test_png_size_mismatch(self):
        parts = dict(self.parts)
        name = f"word/media/eqe_{self.payload['id']}.png"
        parts[name] = embed_png_payload(S.make_png(40, 24), self.payload)
        self.assertIn("png.size_mismatch", codes(self.scan(parts)))

    def test_svg_size_mismatch(self):
        parts = replace_in(self.parts, f"word/media/eqe_{self.payload['id']}.svg",
                           'width="48pt"', 'width="50pt"')
        self.assertIn("svg.size_mismatch", codes(self.scan(parts)))

    def test_tampered_png_payload_breaks_hashes(self):
        parts = dict(self.parts)
        name = f"word/media/eqe_{self.payload['id']}.png"
        tampered = json.loads(canonical_json(self.payload))
        tampered["ast"]["children"][0]["value"] = "y"
        parts[name] = embed_png_payload(S.make_png(64, 24), tampered)
        found = codes(self.scan(parts))
        self.assertIn("hash.ast_mismatch", found)
        self.assertIn("hash.payload_mismatch", found)

    def test_orphan_media_is_reported(self):
        parts = dict(self.parts)
        orphan = S.make_object(eq_id="eq_9ZZZZZZZZZZZ", kind="inline").to_payload()
        parts["word/media/eqe_eq_9ZZZZZZZZZZZ.png"] = embed_png_payload(S.make_png(64, 24), orphan)
        report = self.scan(parts)
        self.assertIn("identity.orphan_payload", [i.code for i in report.warnings])

    def test_duplicate_anchor_is_reported(self):
        parts = dict(self.parts)
        text = parts["word/document.xml"].decode("utf-8")
        start = text.index("<w:sdt>")
        end = text.index("</w:sdt>") + len("</w:sdt>")
        block = text[start:end]
        text = text[:start] + block + block + text[end:]
        parts["word/document.xml"] = text.encode("utf-8")
        self.assertIn("identity.duplicate_anchor", codes(self.scan(parts)))

    def test_missing_payload_for_tag(self):
        parts = replace_in(self.parts, "word/document.xml",
                           f"eqe:v1:{self.payload['id']}", "eqe:v1:eq_9ZZZZZZZZZZZ")
        report = self.scan(parts)
        self.assertIn("anchor.missing_payload", codes(report))

    def test_store_record_disagreement(self):
        other = EquationObject.from_payload(self.payload)
        other.metadata = dict(other.metadata, title="Another title")
        other.stamp()
        parts = dict(self.parts)
        parts["customXml/item1.xml"] = build_store_xml([other.to_payload()])
        self.assertIn("payload.carrier_mismatch", codes(self.scan(parts)))

    def test_store_record_hash_attribute_mismatch(self):
        parts = dict(self.parts)
        text = parts["customXml/item1.xml"].decode("utf-8")
        parts["customXml/item1.xml"] = text.replace(
            f'hash="{self.payload["hashes"]["payload"]}"', 'hash="' + "0" * 64 + '"').encode("utf-8")
        self.assertIn("store.hash_mismatch", codes(self.scan(parts)))

    def test_orphan_store_record_warns(self):
        parts = dict(self.parts)
        orphan = S.make_object(eq_id="eq_9ZZZZZZZZZZZ", kind="display").to_payload()
        parts["customXml/item2.xml"] = build_store_xml([self.payload, orphan])
        parts["customXml/itemProps2.xml"] = S.build_item_props_xml("{22222222-2222-3333-4444-555555555555}")
        parts["customXml/_rels/item2.xml.rels"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXmlProps" Target="itemProps2.xml"/>'
            "</Relationships>"
        )
        report = self.scan(parts)
        self.assertIn("store.orphan_record", [i.code for i in report.warnings])

    def test_unlinked_store_warns(self):
        parts = dict(self.parts)
        rels = parts["word/_rels/document.xml.rels"].decode("utf-8")
        rels = rels.replace(
            '<Relationship Id="rIdStore" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml" Target="../customXml/item1.xml"/>',
            "")
        parts["word/_rels/document.xml.rels"] = rels.encode("utf-8")
        report = self.scan(parts)
        self.assertIn("store.unlinked", [i.code for i in report.warnings])

    def test_not_a_zip(self):
        report = scan_package(b"plain text")
        self.assertFalse(report.ok)
        self.assertIn("package.not_zip", codes(report))

    def test_unknown_package_kind(self):
        report = scan_package(S.zip_bytes({"[Content_Types].xml": "<Types/>"}))
        self.assertIn("package.kind", codes(report))

    def test_identity_wrapper_without_picture_warns(self):
        parts = dict(self.parts)
        text = parts["word/document.xml"].decode("utf-8")
        start = text.index("<w:sdtContent>") + len("<w:sdtContent>")
        end = text.index("</w:sdtContent>")
        parts["word/document.xml"] = (text[:start] + "<w:p><w:r><w:t>text only</w:t></w:r></w:p>"
                                      + text[end:]).encode("utf-8")
        report = self.scan(parts)
        self.assertIn("anchor.no_picture", [i.code for i in report.warnings])

    def test_ole_object_without_payload(self):
        parts = unzip(S.build_docx(self.payload, profile="ole"))
        name = f"word/embeddings/eqe_{self.payload['id']}.bin"
        parts[name] = b"FAKECFB\x00garbage\x00" + C.PROGID.encode("utf-16-le")
        report = self.scan(parts)
        found = codes(report)
        self.assertIn("ole.payload_missing", found)
        self.assertIn("anchor.payload_missing", found)

    def test_legacy_omml_is_counted(self):
        parts = dict(self.parts)
        text = parts["word/document.xml"].decode("utf-8")
        text = text.replace("</w:body>", "<w:p><m:oMathPara><m:oMath/></m:oMathPara></w:p></w:body>")
        parts["word/document.xml"] = text.encode("utf-8")
        report = self.scan(parts)
        self.assertTrue(report.ok, report.to_dict())
        self.assertEqual(report.stats["legacy_omml"], 1)


class DocxDisplayMutationTests(unittest.TestCase):
    def setUp(self):
        self.eq_id = "eq_0123456789AB"
        numbering = {"enabled": True, "seq_name": "Equation", "template": "({n})",
                     "bookmark": bookmark_for(self.eq_id, numbered=True), "value": 1}
        self.payload = S.make_object(eq_id=self.eq_id, kind="display", numbering=numbering).to_payload()
        self.parts = unzip(S.build_docx(self.payload, profile="ole", numbered=True))

    def test_tabs_missing(self):
        parts = replace_in(self.parts, "word/document.xml", 'w:pos="4680"', 'w:pos="4600"')
        self.assertIn("anchor.display_tabs_missing", codes(scan_package(rebuild(parts))))

    def test_seq_field_missing(self):
        parts = replace_in(self.parts, "word/document.xml", "SEQ Equation", "SEQ Wrong")
        self.assertIn("anchor.seq_field_missing", codes(scan_package(rebuild(parts))))

    def test_number_bookmark_missing(self):
        parts = replace_in(self.parts, "word/document.xml",
                           f'w:name="{bookmark_for(self.eq_id, numbered=True)}"', 'w:name="other"')
        self.assertIn("anchor.number_bookmark_missing", codes(scan_package(rebuild(parts))))

    def test_display_lowered_warning(self):
        parts = replace_in(self.parts, "word/document.xml", "<w:rPr></w:rPr><w:object",
                           '<w:rPr><w:position w:val="-12"/></w:rPr><w:object')
        report = scan_package(rebuild(parts))
        self.assertIn("anchor.display_lowered", [i.code for i in report.warnings])


class PptxMutationTests(unittest.TestCase):
    def setUp(self):
        self.payload = S.make_object(kind="display").to_payload()
        self.parts = unzip(S.build_pptx(self.payload))

    def scan(self, parts):
        return scan_package(rebuild(parts))

    def slide(self):
        return self.parts["ppt/slides/slide1.xml"].decode("utf-8")

    def set_slide(self, text):
        parts = dict(self.parts)
        parts["ppt/slides/slide1.xml"] = text.encode("utf-8")
        return parts

    def test_extent_mismatch(self):
        text = self.slide().replace('<a:ext cx="609600" cy="228600"/>', '<a:ext cx="609601" cy="228600"/>')
        self.assertIn("anchor.extent_mismatch", codes(self.scan(self.set_slide(text))))

    def test_alt_text_missing_warning(self):
        text = self.slide().replace(
            ' descr="x equals negative b plus or minus the square root of b squared minus 4 a c, over 2 a"', "")
        report = self.scan(self.set_slide(text))
        self.assertIn("ppt.alt_text_missing", [i.code for i in report.warnings])

    def test_tag_hash_mismatch(self):
        parts = replace_in(self.parts, "ppt/tags/tag1.xml",
                           self.payload["hashes"]["payload"], "0" * 64)
        self.assertIn("ppt.tag_hash_mismatch", codes(self.scan(parts)))

    def test_tag_rev_mismatch(self):
        parts = replace_in(self.parts, "ppt/tags/tag1.xml",
                           f'name="{C.PPT_TAG_REV}" val="1"', f'name="{C.PPT_TAG_REV}" val="7"')
        self.assertIn("ppt.tag_rev_mismatch", codes(self.scan(parts)))

    def test_identity_conflict(self):
        text = self.slide().replace(f'name="{C.SHAPE_NAME_PREFIX}{self.payload["id"]}"',
                                    f'name="{C.SHAPE_NAME_PREFIX}eq_9ZZZZZZZZZZZ"')
        report = self.scan(self.set_slide(text))
        self.assertIn("ppt.identity_conflict", codes(report))

    def test_missing_payload(self):
        parts = dict(self.parts)
        for name in list(parts):
            if name.startswith("ppt/media/") or name.startswith("customXml/"):
                del parts[name]
        report = self.scan(parts)
        self.assertIn("anchor.missing_payload", codes(report))

    def test_omml_inside_shape(self):
        text = self.slide().replace("<p:sld ", '<p:sld xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main" ', 1)
        text = text.replace("<p:spPr>", "<p:spPr><a14:m><m:oMath/></a14:m>", 1)
        text = text.replace("<p:sld ", '<p:sld xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" ', 1)
        report = self.scan(self.set_slide(text))
        self.assertIn("anchor.contains_omml", codes(report))

    def test_wrong_tags_content_type(self):
        parts = replace_in(self.parts, "[Content_Types].xml",
                           C.CT_TAGS, "application/xml")
        self.assertIn("opc.content_type_wrong", codes(self.scan(parts)))

    def test_legacy_ppt_tag_name_is_accepted(self):
        parts = replace_in(self.parts, "ppt/tags/tag1.xml",
                           f'name="{C.PPT_TAG_ID}"', 'name="MEQ_EQUATION"')
        report = self.scan(parts)
        self.assertTrue(report.ok, report.to_dict())


    def test_ole_graphic_frame_validates_clean(self):
        payload = S.make_object(kind="display").to_payload()
        report = scan_package(S.build_pptx_ole(payload))
        self.assertTrue(report.ok, report.to_dict())
        self.assertEqual(report.stats["ole_carriers"], 1)
        anchors = [a for a in report.anchors if a.id == payload["id"]]
        self.assertEqual(len(anchors), 1)
        self.assertEqual(anchors[0].anchor_kind, "ppt.ole")
        self.assertEqual(anchors[0].extent_cx, 609600)
        self.assertEqual(anchors[0].extent_cy, 228600)

    def test_grouped_shape_skips_extent_check(self):
        payload = S.make_object(kind="display").to_payload()
        shape = S.pptx_pic_shape(payload)
        grouped = (
            '<p:grpSp><p:nvGrpSpPr><p:cNvPr id="9" name="Group 1"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr><a:xfrm><a:off x="100" y="100"/><a:ext cx="1000" cy="1000"/>'
            '<a:chOff x="0" y="0"/><a:chExt cx="1000" cy="1000"/></a:xfrm></p:grpSpPr>'
            + shape.replace('cx="609600" cy="228600"', 'cx="123456" cy="228600"')
            + "</p:grpSp>"
        )
        report = scan_package(S.build_pptx(payload, shape_xml=grouped))
        self.assertNotIn("anchor.extent_mismatch", codes(report))
        anchor = [a for a in report.anchors if a.id == payload["id"]][0]
        self.assertTrue(anchor.grouped)


if __name__ == "__main__":
    unittest.main()
