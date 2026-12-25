"""Identity grammar, unit conversions and anchor geometry."""
from __future__ import annotations

import unittest

import _support as S

from equation_editor.formularly_object import (anchor_numbers, baseline_half_points,
                               bookmark_for, cell_text_width_twips,
                               expected_anchor, format_pt, parse_bookmark,
                               parse_shape_name, parse_tag, pt_to_emu,
                               pt_to_twips, shape_name, tab_positions, tag_for,
                               text_width_twips, twips_to_emu, vml_style)
from equation_editor.formularly_object import anchors as A
from equation_editor.formularly_object import constants as C


class IdentityTests(unittest.TestCase):
    def test_tag_round_trip(self):
        eq_id = "eq_0123456789AB"
        tag = tag_for(eq_id)
        self.assertEqual(tag, "eqe:v1:eq_0123456789AB")
        self.assertEqual(parse_tag(tag), (eq_id, False))

    def test_legacy_tags_are_accepted(self):
        eq_id = "eq_0123456789AB"
        self.assertEqual(parse_tag("meq:" + eq_id), (eq_id, True))
        self.assertEqual(parse_tag("eqe:" + eq_id), (eq_id, True))
        self.assertIsNone(parse_tag("eqe:v1:eq_bad"))
        self.assertIsNone(parse_tag("eqe:v2:" + eq_id))
        self.assertIsNone(parse_tag(None))

    def test_invalid_ids_are_refused(self):
        for bad in ("eq_short", "xx_0123456789AB", "eq_0123456789AI", "eq_0123456789AO"):
            with self.assertRaises(ValueError):
                tag_for(bad)

    def test_bookmarks(self):
        eq_id = "eq_0123456789AB"
        bm = bookmark_for(eq_id)
        self.assertEqual(bm, "meq_eq_0123456789AB")
        self.assertEqual(parse_bookmark(bm), (eq_id, False))
        num = bookmark_for(eq_id, numbered=True)
        self.assertEqual(num, "meqnum_0123456789AB")
        self.assertEqual(parse_bookmark(num), (eq_id, True))
        self.assertLessEqual(len(num), C.MAX_BOOKMARK_LENGTH)
        self.assertIsNone(parse_bookmark("other"))
        self.assertIsNone(parse_bookmark("meq_eq_bad"))

    def test_ole_identity_vocabulary(self):
        self.assertEqual(C.PROGID, "Formularly.Equation")
        self.assertIn("Formularly.Equation.1", C.PROGID_ALIASES)
        self.assertEqual(C.REGISTERED_CLSID, "{14209B92-0A1B-571E-AF61-84383679BB38}")
        self.assertEqual(C.OLE_STREAM_NAME, "Formularly Equation")
        self.assertEqual(C.OLE_USER_TYPE, "Formularly Equation")
        self.assertEqual(C.OLE_CLIPBOARD_FORMAT, "Formularly Equation Data")

    def test_shape_names(self):
        eq_id = "eq_0123456789AB"
        name = shape_name(eq_id)
        self.assertEqual(name, "Formularly Equation eq_0123456789AB")
        self.assertEqual(parse_shape_name(name), eq_id)
        self.assertIsNone(parse_shape_name("Picture 1"))
        self.assertIsNone(parse_shape_name("Formularly Equation eq_bad"))


class UnitTests(unittest.TestCase):
    def test_conversions(self):
        self.assertEqual(pt_to_twips(96.3), 1926)
        self.assertEqual(pt_to_emu(96.3), 1223010)
        self.assertEqual(twips_to_emu(1926), 1223010)
        self.assertEqual(baseline_half_points(12.0), -24)
        self.assertEqual(baseline_half_points(0.0), 0)
        self.assertEqual(baseline_half_points(2.25), -5)  # 4.5 half-points rounds up
        self.assertEqual(format_pt(96.3), "96.3")
        self.assertEqual(format_pt(96.0), "96")
        self.assertEqual(format_pt(12.345), "12.35")
        self.assertEqual(vml_style(96.3, 34.6), "width:96.3pt;height:34.6pt")

    def test_text_width_and_tabs(self):
        self.assertEqual(text_width_twips(), 9360)
        self.assertEqual(text_width_twips(12240, 1440, 1440), 9360)
        self.assertEqual(text_width_twips(12240, None, None), 9360)
        self.assertEqual(text_width_twips(3000, 1000, 1000), C.MIN_TEXT_WIDTH_TWIPS)
        self.assertEqual(tab_positions(9360), (4680, 9360))
        self.assertEqual(tab_positions(8001), (4000, 8001))

    def test_table_cell_width(self):
        self.assertEqual(cell_text_width_twips(4000), 4000 - 216)
        self.assertIsNone(cell_text_width_twips(800))
        self.assertEqual(cell_text_width_twips(4000, 100, 100), 3800)


class AnchorExpectationTests(unittest.TestCase):
    def test_inline_numbers_match_small_render(self):
        obj = S.make_object()
        payload = obj.to_payload()
        numbers = anchor_numbers(payload)
        self.assertEqual(numbers["position_half_points"], -12)
        self.assertEqual(numbers["dxa_orig"], 960)
        self.assertEqual(numbers["dya_orig"], 360)
        self.assertEqual(numbers["extent_cx"], 609600)
        self.assertEqual(numbers["extent_cy"], 228600)
        self.assertEqual(numbers["vml_style"], "width:48pt;height:18pt")

    def test_expected_inline_anchor(self):
        payload = S.make_object(kind="inline").to_payload()
        out = expected_anchor(payload, A.WORD_INLINE_OLE)
        self.assertEqual(out["position_half_points"], -12)
        self.assertEqual(out["tag"], "eqe:v1:" + payload["id"])
        self.assertEqual(out["bookmark"], bookmark_for(payload["id"]))
        # the inline profile refuses display equations
        display = S.make_object(kind="display").to_payload()
        with self.assertRaises(ValueError):
            expected_anchor(display, A.WORD_INLINE_DRAWING)

    def test_expected_display_anchor_has_tabs_and_seq(self):
        numbering = {"enabled": True, "seq_name": "Equation", "template": "({n})",
                     "bookmark": bookmark_for("eq_0123456789AB", numbered=True), "value": 1}
        payload = S.make_object(eq_id="eq_0123456789AB", kind="display",
                                numbering=numbering).to_payload()
        out = expected_anchor(payload, A.WORD_DISPLAY)
        self.assertEqual(out["position_half_points"], 0)
        self.assertEqual(out["tab_center_twips"], 4680)
        self.assertEqual(out["tab_right_twips"], 9360)
        self.assertEqual(out["seq_name"], "Equation")
        self.assertEqual(out["number_bookmark"], "meqnum_0123456789AB")
        # explicit cell width overrides the page width
        out = expected_anchor(payload, A.WORD_DISPLAY, content_width_twips=4000)
        self.assertEqual((out["tab_center_twips"], out["tab_right_twips"]), (2000, 4000))

    def test_expected_pptx_anchor(self):
        payload = S.make_object(eq_id="eq_0123456789AB").to_payload()
        out = expected_anchor(payload, A.PPT_PICTURE)
        self.assertEqual(out["extent_cx"], 609600)
        self.assertEqual(out["extent_cy"], 228600)
        self.assertEqual(out["shape_name"], "Formularly Equation eq_0123456789AB")

    def test_unknown_anchor_kind(self):
        payload = S.make_object().to_payload()
        with self.assertRaises(ValueError):
            expected_anchor(payload, "word.magic")

    def test_anchor_numbers_needs_render(self):
        payload = S.make_object().to_payload()
        del payload["render"]
        with self.assertRaises(ValueError):
            anchor_numbers(payload)


if __name__ == "__main__":
    unittest.main()
