"""Anchor, sizing and baseline precision tests."""
from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from types import SimpleNamespace  # noqa: E402

from equation_editor.eqmetrics import (  # noqa: E402
    EmBox,
    EquationMetrics,
    anchor_from_layout,
    anchor_from_points,
    anchor_from_rendered_equation,
    compute_anchor,
    half_point_quantities,
    picture_box_from_layout,
    position_for_baseline,
    validate_anchor,
)
from equation_editor.eqmetrics import units  # noqa: E402


class MeasuredAnchorTests(unittest.TestCase):
    """Numbers taken from the Word/PowerPoint sample documents."""

    def test_quadratic_formula_anchor(self):
        metrics = EquationMetrics.from_points(96.0, 23.0, 12.0, 12.0)
        anchor = compute_anchor(metrics)
        self.assertEqual(anchor.position_halfpoints, -24)
        self.assertEqual(anchor.pad_bottom_pt, 0.0)
        self.assertEqual(anchor.width_emu, 1219200)
        self.assertEqual(anchor.height_emu, 444500)
        self.assertEqual(anchor.dxa_orig, 1920)
        self.assertEqual(anchor.dya_orig, 700)
        self.assertEqual(anchor.baseline_16ths, 192)
        self.assertAlmostEqual(anchor.residual_pt, 0.0)
        self.assertAlmostEqual(anchor.picture_height_pt, 35.0)
        self.assertEqual(anchor.vml_style(), "width:96pt;height:35pt")
        self.assertEqual(anchor.w_attributes(),
                         {"position": "-24", "dxaOrig": "1920", "dyaOrig": "700"})
        self.assertEqual(validate_anchor(anchor, metrics), [])

    def test_blank_equation_anchor(self):
        anchor = anchor_from_points(9.0, 12.0, 2.0, 12.0)
        self.assertEqual(anchor.position_halfpoints, -4)
        self.assertEqual(anchor.width_emu, 114300)
        self.assertEqual(anchor.height_emu, 177800)
        self.assertEqual(anchor.dxa_orig, 180)
        self.assertEqual(anchor.dya_orig, 280)
        self.assertEqual(anchor.baseline_16ths, 32)
        self.assertEqual(anchor.residual_pt, 0.0)
        self.assertEqual(anchor.ascent_pt, 12.0)
        self.assertEqual(anchor.descent_pt, 2.0)


class QuantisationTests(unittest.TestCase):
    def test_fractional_depth_is_padded_to_half_point(self):
        anchor = anchor_from_points(100.0, 20.0, 6.804)
        self.assertEqual(anchor.position_halfpoints, -14)
        self.assertAlmostEqual(anchor.pad_bottom_pt, 0.196, places=9)
        self.assertAlmostEqual(anchor.baseline_offset_pt, 7.0, places=9)
        self.assertAlmostEqual(anchor.picture_height_pt, 27.0, places=9)
        self.assertAlmostEqual(anchor.residual_pt, 0.0, places=9)
        self.assertEqual(anchor.baseline_16ths, 112)
        self.assertEqual(anchor.descent_pt, 7.0)
        self.assertEqual(anchor.ascent_pt, 20.0)
        self.assertTrue(anchor.exact_baseline)

    def test_depth_already_on_grid_adds_no_padding(self):
        for depth, expected in ((0.0, 0), (0.5, -1), (2.0, -4), (12.0, -24)):
            k, pad = half_point_quantities(depth)
            self.assertEqual(k, -expected)
            self.assertEqual(pad, 0.0)

    def test_float_noise_does_not_add_padding(self):
        k, pad = half_point_quantities(2.0 - 1e-12)
        self.assertEqual(k, 4)
        self.assertLess(pad, 1e-9)

    def test_padding_is_below_half_point(self):
        for depth in (0.01, 0.3, 1.234, 6.804, 11.999):
            k, pad = half_point_quantities(depth)
            self.assertGreaterEqual(pad, 0.0)
            self.assertLess(pad, 0.5)
            self.assertAlmostEqual(depth + pad, k / 2.0, places=12)

    def test_nearest_mode_reports_residual(self):
        anchor = anchor_from_points(100.0, 20.0, 6.804, quantize="nearest")
        self.assertEqual(anchor.position_halfpoints, -14)
        self.assertEqual(anchor.pad_bottom_pt, 0.0)
        self.assertAlmostEqual(anchor.residual_pt, -0.196, places=9)
        self.assertAlmostEqual(anchor.descent_pt, 7.0)
        self.assertAlmostEqual(anchor.ascent_pt, 19.804, places=9)

        anchor2 = anchor_from_points(100.0, 20.0, 6.2, quantize="nearest")
        self.assertEqual(anchor2.position_halfpoints, -12)
        self.assertAlmostEqual(anchor2.residual_pt, 0.2, places=9)
        self.assertAlmostEqual(anchor2.descent_pt, 6.0)
        self.assertAlmostEqual(anchor2.ascent_pt, 20.2, places=9)

    def test_invalid_quantize_mode(self):
        with self.assertRaises(ValueError):
            half_point_quantities(1.0, "floor")


class LayoutAdapterTests(unittest.TestCase):
    def test_layout_mapping_and_object(self):
        layout = {"w": 8.678444444444445, "h": 1.8517000000000001, "d": 0.5670000000000001}
        anchor = anchor_from_layout(layout, 12.0)
        self.assertEqual(anchor.position_halfpoints, -14)
        self.assertEqual(anchor.width_emu, 1322595)
        self.assertEqual(anchor.height_emu, 371099)
        self.assertEqual(anchor.dxa_orig, 2083)
        self.assertEqual(anchor.dya_orig, 584)
        self.assertEqual(anchor.baseline_16ths, 112)
        self.assertAlmostEqual(anchor.residual_pt, 0.0, places=9)

        class Box:
            width = 8.678444444444445
            height = 1.8517000000000001
            depth = 0.5670000000000001

        self.assertEqual(anchor_from_layout(Box(), 12.0), anchor)
        self.assertEqual(anchor_from_layout((8.678444444444445, 1.8517000000000001,
                                             0.5670000000000001), 12.0), anchor)

    def test_picture_padding_changes_baseline_distance(self):
        box = picture_box_from_layout({"w": 2.0, "h": 1.0, "d": 0.5},
                                      left_pad_em=0.2, right_pad_em=0.2,
                                      top_pad_em=0.2, bottom_pad_em=0.2)
        self.assertAlmostEqual(box.width_em, 2.4)
        self.assertAlmostEqual(box.height_em, 1.2)
        self.assertAlmostEqual(box.depth_em, 0.7)
        anchor = anchor_from_layout({"w": 2.0, "h": 1.0, "d": 0.5}, 12.0,
                                    left_pad_em=0.2, right_pad_em=0.2,
                                    top_pad_em=0.2, bottom_pad_em=0.2)
        # depth = 0.7 em * 12 pt = 8.4 pt -> 17 half-points -> 8.5 pt
        self.assertEqual(anchor.position_halfpoints, -17)
        self.assertAlmostEqual(anchor.pad_bottom_pt, 0.1, places=9)
        self.assertAlmostEqual(anchor.width_pt, 28.8)
        self.assertAlmostEqual(anchor.height_pt, 14.4)
        self.assertAlmostEqual(anchor.picture_height_pt, 22.9)
        self.assertAlmostEqual(anchor.residual_pt, 0.0, places=9)

    def test_uniform_padding_and_rendered_equation_adapter(self):
        uniform = anchor_from_layout({"w": 2.0, "h": 1.0, "d": 0.5}, 12.0, pad_em=0.2)
        per_side = anchor_from_layout({"w": 2.0, "h": 1.0, "d": 0.5}, 12.0,
                                      left_pad_em=0.2, right_pad_em=0.2,
                                      top_pad_em=0.2, bottom_pad_em=0.2)
        self.assertEqual(uniform, per_side)
        rendered = SimpleNamespace(width_em=2.4, height_em=1.9, depth_em=0.5,
                                   font_size_pt=12.0)
        from_render = anchor_from_rendered_equation(rendered, padding_em=0.2)
        self.assertEqual(from_render.position_halfpoints, uniform.position_halfpoints)
        self.assertEqual(from_render.width_emu, uniform.width_emu)
        self.assertEqual(from_render.height_emu, uniform.height_emu)
        self.assertEqual(from_render.dxa_orig, uniform.dxa_orig)
        self.assertEqual(from_render.dya_orig, uniform.dya_orig)
        self.assertEqual(from_render.baseline_16ths, uniform.baseline_16ths)
        self.assertAlmostEqual(from_render.width_pt, uniform.width_pt, places=9)
        self.assertAlmostEqual(from_render.height_pt, uniform.height_pt, places=9)
        self.assertAlmostEqual(from_render.depth_pt, uniform.depth_pt, places=9)
        self.assertAlmostEqual(from_render.pad_bottom_pt, uniform.pad_bottom_pt, places=9)
        unpadded = SimpleNamespace(width_em=2.0, height_em=1.5, depth_em=0.5,
                                   font_size_pt=12.0)
        self.assertEqual(anchor_from_rendered_equation(unpadded),
                         anchor_from_layout({"w": 2.0, "h": 1.0, "d": 0.5}, 12.0))

    def test_font_size_scaling_uses_em_box(self):
        metrics = EquationMetrics.from_em(2.0, 1.0, 0.3)
        at12 = compute_anchor(metrics.at_font_size(12.0))
        at11 = compute_anchor(metrics.at_font_size(11.0))
        self.assertAlmostEqual(at12.width_pt, 24.0)
        self.assertAlmostEqual(at11.width_pt, 22.0)
        self.assertAlmostEqual(at12.depth_pt, 3.6)
        self.assertAlmostEqual(at11.depth_pt, 3.3)
        self.assertEqual(at12.position_halfpoints, -8)   # 7.2 -> 8 half-points
        self.assertEqual(at11.position_halfpoints, -7)   # 6.6 -> 7 half-points
        self.assertAlmostEqual(at12.pad_bottom_pt, 0.4, places=9)
        self.assertAlmostEqual(at11.pad_bottom_pt, 0.2, places=9)
        self.assertEqual(at12.width_emu, units.pt_to_emu(24.0))
        self.assertEqual(at11.width_emu, units.pt_to_emu(22.0))
        # A ratio check: extents never drift more than one EMU from the points.
        for anchor in (at12, at11):
            self.assertLessEqual(abs(anchor.width_emu - anchor.width_pt * 12700), 0.5)

    def test_position_for_baseline(self):
        self.assertEqual(position_for_baseline(6.804), -14)
        self.assertEqual(position_for_baseline(6.2), -12)
        self.assertEqual(position_for_baseline(12.0), -24)
        self.assertEqual(position_for_baseline(0.0), 0)

    def test_line_growth_and_png_size(self):
        anchor = anchor_from_points(96.0, 23.0, 12.0)
        self.assertAlmostEqual(anchor.extra_line_growth_pt(8.0, 3.0), 24.0)
        self.assertEqual(anchor.png_size_px(600), (800, 292))
        self.assertEqual(anchor.png_size_px(96), (128, 47))
        self.assertEqual(anchor.descent_pt, 12.0)
        self.assertEqual(anchor.ascent_pt, 23.0)

    def test_writer_attribute_helpers(self):
        anchor = anchor_from_points(96.0, 23.0, 12.0)
        self.assertEqual(anchor.w_attributes(),
                         {"position": "-24", "dxaOrig": "1920", "dyaOrig": "700"})
        self.assertEqual(anchor.cx_emu, anchor.width_emu)
        self.assertEqual(anchor.cy_emu, anchor.height_emu)

    def test_validation_reports_tampering(self):
        metrics = EquationMetrics.from_points(96.0, 23.0, 12.0)
        anchor = compute_anchor(metrics)
        from dataclasses import replace

        bad = replace(anchor, position_halfpoints=-20)
        issues = validate_anchor(bad, metrics)
        self.assertTrue(any("residual" in issue for issue in issues))
        self.assertTrue(any("padded depth" in issue for issue in issues))

        bad2 = replace(anchor, width_emu=anchor.width_emu + 1)
        self.assertIn("width EMU does not match width points", validate_anchor(bad2))

        bad3 = replace(anchor, baseline_16ths=10)
        self.assertIn("baseline record does not match picture geometry", validate_anchor(bad3))

        bad4 = replace(anchor, position_halfpoints=-5000)
        self.assertIn("w:position outside the signed half-point range", validate_anchor(bad4))

    def test_invalid_extents(self):
        with self.assertRaises(ValueError):
            EmBox(-1.0, 1.0, 1.0)
        with self.assertRaises(ValueError):
            EmBox(1.0, 1.0, float("nan"))
        with self.assertRaises(ValueError):
            EquationMetrics.from_em(1.0, 1.0, 1.0, 0.0)
        with self.assertRaises(TypeError):
            anchor_from_layout({"x": 1}, 12.0)

    def test_metrics_dictionary(self):
        metrics = EquationMetrics.from_points(96.0, 23.0, 12.0, 12.0)
        data = metrics.to_dict()
        self.assertAlmostEqual(data["width_em"], 8.0)
        self.assertAlmostEqual(data["height_em"], 23.0 / 12.0)
        self.assertAlmostEqual(data["depth_em"], 1.0)
        self.assertEqual(data["ink_baseline_16ths"], 192)
        self.assertAlmostEqual(data["ink_height_pt"], 35.0)


if __name__ == "__main__":
    unittest.main()
