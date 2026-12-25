"""Tests for the Word object-model automation flows over the mock host."""
from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path

from support import TestRenderer, make_png, make_svg, omml_stub, sample_payload

from equation_editor.formularly_word import automation as A
from equation_editor.formularly_word import payload as P
from equation_editor.formularly_word import protocol as PR
from equation_editor.formularly_word import service as SVC
from equation_editor.formularly_word.mockhost import MockWordApplication


class AutomationCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.renderer = TestRenderer()
        self.service = SVC.AutomationService(
            Path(self.tmp.name) / "sessions",
            renderer=self.renderer,
            omml_converter=omml_stub,
        )
        self.app = MockWordApplication()
        self.auto = A.WordAutomation(self.service, self.app)
        self.doc = self.app.active_document

    def select(self, shape):
        start = shape.range_start if hasattr(shape, "range_start") else shape.anchor_start
        self.doc.selection.start = start
        self.doc.selection.end = start
        return shape

    def insert_inline(self, **kwargs):
        payload = sample_payload()
        shape = self.auto.insert_inline(payload, **kwargs)
        self.select(shape)
        return shape, payload


class TestInsert(AutomationCase):
    def test_inline_insert_geometry_and_metadata(self):
        shape, payload = self.insert_inline()
        self.assertEqual(shape.payload.id, payload.id)
        self.assertEqual(shape.width_pt, 96.0)
        self.assertEqual(shape.height_pt, 35.0)
        self.assertEqual(shape.baseline_pt, 12.0)
        self.assertEqual(shape.position_half_points, -24)
        self.assertEqual(self.doc.font_position, -24)
        self.assertIn(f"[eqe:v1:{payload.id}#r1]", shape.alternative_text)
        self.assertEqual(shape.title, "Formularly equation")
        self.assertTrue(shape.png.startswith(b"\x89PNG"))
        self.assertIn(b"<svg", shape.svg)
        self.assertEqual(P.extract_png_payload(shape.png).id, payload.id)
        self.assertEqual(P.extract_svg_payload(shape.svg).id, payload.id)
        parts = self.doc.custom_xml_parts.select_by_namespace(P.META_NS_PREFIX + payload.id)
        self.assertEqual(len(parts), 1)
        self.assertEqual(P.parse_meta_xml(parts[0].xml).ast, payload.ast)
        self.assertEqual(self.doc.variables.get(PR.DOC_VARIABLES["last_id"]), payload.id)
        self.assertEqual(shape.range_start, 0)
        fresh_app = MockWordApplication()
        fresh = A.WordAutomation(self.service, fresh_app)
        inserted = fresh.insert_inline(sample_payload())
        self.assertEqual(fresh_app.active_document.selection.start, inserted.range_start + 1)

    def test_inline_custom_font_and_color(self):
        shape, _ = self.insert_inline(font_size_pt=18.0, color="#aa0000")
        self.assertEqual(self.renderer.calls[-1]["font_size_pt"], 18.0)
        self.assertEqual(self.renderer.calls[-1]["color"], "#aa0000")
        self.assertEqual(shape.width_pt, 96.0)

    def test_display_unnumbered(self):
        payload = sample_payload(display=True)
        shape = self.auto.insert_display(payload, numbered=False)
        para = shape.paragraph
        self.assertEqual(para.alignment, "center")
        self.assertFalse(para.numbered)
        self.assertEqual(para.tab_stops, [])
        self.assertEqual(para.fields, [])
        self.assertEqual(shape.position_half_points, 0)
        self.assertEqual(self.renderer.calls[-1]["display"], True)

    def test_display_numbered(self):
        payload = sample_payload(display=True)
        shape = self.auto.insert_display(payload, numbered=True)
        para = shape.paragraph
        self.assertTrue(para.numbered)
        self.assertEqual([t["val"] for t in para.tab_stops], ["center", "right"])
        self.assertEqual([t["pos"] for t in para.tab_stops], [4680, 9360])
        self.assertTrue(any("SEQ Equation" in field for field in para.fields))
        self.assertEqual(para.bookmarks, [P.bookmark_name(payload.id, number=True)])
        self.assertEqual(para.seq_value, 1)
        self.assertEqual(shape.position_half_points, 0)

    def test_display_starts_new_paragraph_when_cursor_in_text(self):
        self.doc.paragraphs[0].text = "Existing text"
        payload = sample_payload(display=True)
        shape = self.auto.insert_display(payload, numbered=False)
        self.assertEqual(len(self.doc.paragraphs), 2)
        self.assertIs(shape.paragraph, self.doc.paragraphs[1])

    def test_floating_insert(self):
        shape, payload = self.insert_inline(floating=True)
        self.assertIn(shape, self.doc.shapes)
        self.assertEqual(shape.width_pt, 96.0)
        parts = self.doc.custom_xml_parts.select_by_namespace(P.META_NS_PREFIX + payload.id)
        self.assertEqual(len(parts), 1)


class TestReadAndOpen(AutomationCase):
    def test_read_selection_from_custom_xml(self):
        shape, payload = self.insert_inline()
        back = self.auto.read_selection_payload()
        self.assertEqual(back.id, payload.id)
        self.assertEqual(back.ast, payload.ast)
        self.assertEqual(back.latex, payload.latex)

    def test_read_selection_from_picture_metadata_only(self):
        shape, payload = self.insert_inline()
        self.doc.custom_xml_parts.delete_for_id(payload.id)
        # Drop the stored payload object too, so only the media metadata remains.
        shape.payload = None
        back = self.auto.read_selection_payload()
        self.assertEqual(back.id, payload.id)
        self.assertEqual(back.ast, payload.ast)

    def test_read_selection_legacy_tag(self):
        shape, payload = self.insert_inline()
        self.doc.custom_xml_parts.delete_for_id(payload.id)
        legacy_id = "eq_ABCDEFGHJKMN"
        legacy_payload = P.EquationPayload.new(dict(payload.ast), latex="legacy", id=legacy_id)
        shape.alternative_text = f"legacy [meq:{legacy_id}#r9]"
        shape.payload = legacy_payload
        self.doc.custom_xml_parts.add(
            f'<meq:equations xmlns:meq="{P.LEGACY_STORE_NS}">'
            f'<meq:equation id="{legacy_id}" kind="inline" rev="9"><meq:ast>'
            f"{P.canonical_json(payload.ast)}</meq:ast><meq:latex>legacy</meq:latex>"
            "</meq:equation></meq:equations>"
        )
        back = self.auto.read_selection_payload()
        self.assertEqual(back.id, legacy_id)
        self.assertEqual(back.latex, "legacy")

    def test_read_selection_requires_picture(self):
        with self.assertRaises(A.AutomationError):
            self.auto.read_selection_payload()

    def test_double_click_opens_editor(self):
        shape, payload = self.insert_inline()
        opened = self.auto.double_click()
        self.assertIsNotNone(opened)
        self.assertEqual(opened.eq_id, payload.id)
        self.assertEqual(opened.rev, payload.rev)
        self.assertEqual(opened.mode, "panel")
        self.assertTrue(opened.url.startswith("formularly://equation/" + payload.id + "?"))
        self.assertIn("mode=panel", opened.url)

    def test_double_click_respects_open_mode(self):
        self.assertEqual(self.auto.open_mode(), "panel")
        self.auto.set_open_mode("window")
        self.assertEqual(self.auto.open_mode(), "window")
        self.doc.variables.add(PR.DOC_VARIABLES["open_mode"], "window")
        shape, payload = self.insert_inline()
        opened = self.auto.double_click()
        self.assertEqual(opened.mode, "window")
        self.assertIn("mode=window", opened.url)
        with self.assertRaises(A.AutomationError):
            self.auto.set_open_mode("sideways")
        self.doc.variables.add(PR.DOC_VARIABLES["open_mode"], "bogus")
        self.assertEqual(self.auto.open_mode(), "panel")

    def test_double_click_ignores_foreign_picture(self):
        shape = self.doc.add_inline_picture(
            None, make_png(), make_svg(), alternative_text="ordinary picture",
            width_pt=10, height_pt=10,
        )
        self.select(shape)
        self.assertIsNone(self.auto.double_click())
        result = self.app.window_before_double_click()
        self.assertFalse(result["cancelled"])

    def test_custom_service_url_variable(self):
        self.doc.variables.add(PR.DOC_VARIABLES["service"], "http://127.0.0.1:9999/")
        self.assertEqual(self.auto.service_url(), "http://127.0.0.1:9999/")


class TestUpdateAndConvert(AutomationCase):
    def test_update_in_place_bumps_revision(self):
        shape, payload = self.insert_inline()
        position = shape.range_start
        paragraph = shape.paragraph
        new_ast = {"version": 1, "type": "math", "children": [{"type": "char", "value": "y"}]}
        replacement = P.EquationPayload.new(new_ast, latex="y^2", id=payload.id, rev=1)
        self.auto.update_selected(replacement)
        self.assertIs(shape.paragraph, paragraph)
        self.assertEqual(shape.range_start, position)
        self.assertEqual(shape.payload.rev, 2)
        self.assertEqual(shape.payload.latex, "y^2")
        self.assertIn(f"[eqe:v1:{payload.id}#r2]", shape.alternative_text)
        parts = self.doc.custom_xml_parts.select_by_namespace(P.META_NS_PREFIX + payload.id)
        self.assertEqual(len(parts), 1)
        self.assertEqual(P.parse_meta_xml(parts[0].xml).rev, 2)
        self.assertEqual(shape.width_pt, 96.0)
        self.assertEqual(shape.position_half_points, -24)

    def test_update_preserves_size_when_requested(self):
        shape, payload = self.insert_inline()
        replacement = P.EquationPayload.new(dict(payload.ast), latex="z", id=payload.id)
        self.auto.update_selected(replacement, keep_size=True)
        self.assertEqual(shape.width_pt, 96.0)
        self.assertEqual(shape.height_pt, 35.0)
        self.assertEqual(shape.baseline_pt, 12.0)

    def test_update_display_keeps_numbered_paragraph(self):
        payload = sample_payload(display=True)
        shape = self.auto.insert_display(payload, numbered=True)
        self.select(shape)
        para = shape.paragraph
        new_payload = P.EquationPayload.new({"version": 1, "type": "math", "children": []},
                                            latex="changed", display=True, id=payload.id)
        self.auto.update_selected(new_payload)
        self.assertIs(shape.paragraph, para)
        self.assertTrue(para.numbered)
        self.assertEqual(shape.payload.rev, 2)

    def test_update_floating_preserves_position(self):
        shape, payload = self.insert_inline(floating=True)
        shape.left = 120.0
        shape.top = 80.0
        self.select(shape)
        replacement = P.EquationPayload.new(dict(payload.ast), latex="moved", id=payload.id)
        self.auto.update_selected(replacement)
        self.assertEqual(shape.left, 120.0)
        self.assertEqual(shape.top, 80.0)
        self.assertEqual(shape.payload.latex, "moved")

    def test_convert_to_word_equation_is_explicit(self):
        shape, payload = self.insert_inline()
        xml = self.auto.convert_selected_to_word()
        self.assertIn("m:oMath", xml)
        self.assertNotIn(shape, self.doc.inline_shapes)
        self.assertEqual(len(self.doc.native_equations), 1)
        self.assertEqual(self.doc.native_equations[0]["xml"], xml)
        self.assertEqual(self.doc.custom_xml_parts.select_by_namespace(P.META_NS_PREFIX + payload.id), [])
        # Inserting a picture never creates a native equation by itself.
        self.auto.insert_inline(sample_payload())
        self.assertEqual(len(self.doc.native_equations), 1)


class TestBatch(AutomationCase):
    def test_format_all_reformats_every_formularly_picture(self):
        s1, _ = self.insert_inline()
        self.doc.selection.start = 0
        self.doc.selection.end = 0
        payload = sample_payload(display=True)
        s2 = self.auto.insert_display(payload, numbered=False)
        # Add a foreign picture that must not be touched.
        foreign = self.doc.add_inline_picture(None, make_png(), make_svg(), alternative_text="plain")
        count = self.auto.format_all(font_size_pt=16.0, color="#0000ff")
        self.assertEqual(count, 2)
        self.assertEqual(len(self.doc.inline_shapes), 3)
        self.assertEqual(self.renderer.calls[-1]["font_size_pt"], 16.0)
        self.assertEqual(self.renderer.calls[-1]["color"], "#0000ff")
        self.assertIsNotNone(s1.alternative_text)
        self.assertIsNotNone(s2.alternative_text)
        self.assertEqual(foreign.alternative_text, "plain")

    def test_renumber_numbered_display_equations(self):
        p1 = sample_payload(display=True)
        p2 = sample_payload(display=True)
        s1 = self.auto.insert_display(p1, numbered=True)
        self.doc.selection.start = len(self.doc.paragraphs) - 1
        self.doc.selection.end = self.doc.selection.start
        s2 = self.auto.insert_display(p2, numbered=True)
        entries = self.auto.renumber()
        self.assertEqual([e["number"] for e in entries], [1, 2])
        self.assertEqual(entries[0]["id"], p1.id)
        self.assertEqual(entries[1]["id"], p2.id)
        self.assertEqual(s1.paragraph.seq_value, 1)
        self.assertEqual(s2.paragraph.seq_value, 2)
        self.assertEqual(entries[0]["bookmark"], P.bookmark_name(p1.id, number=True))

    def test_list_equations(self):
        s1, p1 = self.insert_inline()
        self.doc.selection.start = 0
        self.doc.selection.end = 0
        p2 = sample_payload(display=True)
        self.auto.insert_display(p2, numbered=True)
        listed = self.auto.list_equations()
        self.assertEqual({p.id for p in listed}, {p1.id, p2.id})


class TestStaging(AutomationCase):
    def test_stage_via_http_then_take(self):
        server = SVC.make_automation_server("127.0.0.1", 0, service=self.service)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        payload = sample_payload()
        staged = A.stage_via_http(base, payload)
        self.assertTrue(staged["ok"])
        taken = self.service.dispatch("take", PR.take_request())
        self.assertTrue(taken["ok"])
        self.assertEqual(taken["id"], payload.id)


if __name__ == "__main__":
    unittest.main()
