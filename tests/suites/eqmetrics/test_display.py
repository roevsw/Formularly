"""Display centring, tab-stop and table-cell geometry tests."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from equation_editor.eqmetrics import (  # noqa: E402
    SectionGeometry,
    centre_offset_emu,
    centre_offset_twips,
    display_geometry,
    display_plan,
    fit_preserve_aspect,
    table_cell_geometry,
)


class SectionGeometryTests(unittest.TestCase):
    def test_letter_defaults(self):
        section = SectionGeometry()
        self.assertEqual(section.usable_width_twips, 9360)
        self.assertEqual(section.column_width_twips, 9360)

    def test_gutter_and_columns(self):
        section = SectionGeometry(gutter_twips=720, columns=2, column_space_twips=720)
        self.assertEqual(section.usable_width_twips, 8640)
        self.assertEqual(section.column_width_twips, 3960)

    def test_single_column_ignores_column_space(self):
        section = SectionGeometry(columns=1, column_space_twips=720)
        self.assertEqual(section.column_width_twips, 9360)

    def test_remainder_goes_to_early_columns(self):
        section = SectionGeometry(page_width_twips=12243, columns=2, column_space_twips=720)
        # usable 9363, minus 720 gutter space = 8643 -> floor 4321
        self.assertEqual(section.column_width_twips, 4321)


class DisplayGeometryTests(unittest.TestCase):
    def test_default_centre_and_right_tabs(self):
        geometry = display_geometry(SectionGeometry())
        self.assertEqual(geometry.content_width_twips, 9360)
        self.assertEqual(geometry.centre_twips, 4680)
        self.assertEqual(geometry.right_twips, 9360)
        self.assertEqual(geometry.tab_stops(), (("center", 4680), ("right", 9360)))
        self.assertTrue(geometry.has_room_for_tabs)

    def test_paragraph_indents(self):
        geometry = display_geometry(SectionGeometry(), indent_left_twips=360, indent_right_twips=180)
        self.assertEqual(geometry.content_width_twips, 8820)
        self.assertEqual(geometry.centre_twips, 360 + 4410)
        self.assertEqual(geometry.right_twips, 360 + 8820)

    def test_odd_content_width_rounds_half_up(self):
        section = SectionGeometry(page_width_twips=12241)
        geometry = display_geometry(section)
        self.assertEqual(geometry.content_width_twips, 9361)
        self.assertEqual(geometry.centre_twips, 4681)
        self.assertEqual(geometry.right_twips, 9361)

    def test_columns_with_indents(self):
        section = SectionGeometry(gutter_twips=720, columns=2, column_space_twips=720)
        geometry = display_geometry(section, indent_left_twips=360, indent_right_twips=180)
        self.assertEqual(geometry.content_width_twips, 3420)
        self.assertEqual(geometry.centre_twips, 360 + 1710)
        self.assertEqual(geometry.right_twips, 360 + 3420)

    def test_centre_offsets(self):
        geometry = display_geometry(SectionGeometry())
        self.assertEqual(geometry.centre_offset_twips(3072), 3144)
        self.assertEqual(geometry.centre_x_twips(3072), 3144)
        self.assertEqual(centre_offset_twips(9360, 3072), 3144)
        self.assertEqual(centre_offset_twips(1000, 1200), -100)
        self.assertEqual(centre_offset_emu(12192000, 1219200), 5486400)
        self.assertEqual(centre_offset_emu(1000, 1201), -101)

    def test_fit_scale(self):
        geometry = display_geometry(SectionGeometry())
        self.assertAlmostEqual(geometry.fit_scale(18720), 0.5)
        self.assertAlmostEqual(geometry.fit_scale(4680), 1.0)
        self.assertAlmostEqual(geometry.fit_scale(0), 1.0)


class DisplayPlanTests(unittest.TestCase):
    def setUp(self):
        self.geometry = display_geometry(SectionGeometry())

    def test_unnumbered_tab_plan(self):
        plan = display_plan(self.geometry)
        self.assertEqual(plan.kind, "centre")
        self.assertEqual(plan.runs, ("tab", "equation"))
        self.assertEqual(plan.tabs, (("center", 4680),))
        self.assertIsNone(plan.jc)
        self.assertFalse(plan.narrow)

    def test_right_numbered_plan(self):
        plan = display_plan(self.geometry, numbered=True, side="right")
        self.assertEqual(plan.kind, "right_number")
        self.assertEqual(plan.runs, ("tab", "equation", "tab", "number"))
        self.assertEqual(plan.tabs, (("center", 4680), ("right", 9360)))

    def test_left_numbered_plan(self):
        plan = display_plan(self.geometry, numbered=True, side="left")
        self.assertEqual(plan.kind, "left_number")
        self.assertEqual(plan.runs, ("number", "tab", "equation"))
        self.assertEqual(plan.tabs, (("center", 4680), ("right", 9360)))

    def test_center_method_for_unnumbered(self):
        plan = display_plan(self.geometry, method="center")
        self.assertEqual(plan.runs, ("equation",))
        self.assertEqual(plan.tabs, ())
        self.assertEqual(plan.jc, "center")

    def test_center_method_with_number_uses_tabs(self):
        plan = display_plan(self.geometry, numbered=True, side="right", method="center")
        self.assertEqual(plan.kind, "right_number")
        self.assertEqual(plan.runs, ("tab", "equation", "tab", "number"))

    def test_invalid_arguments(self):
        with self.assertRaises(ValueError):
            display_plan(self.geometry, side="middle")
        with self.assertRaises(ValueError):
            display_plan(self.geometry, method="float")


class TableCellGeometryTests(unittest.TestCase):
    def test_normal_cell(self):
        geometry = table_cell_geometry(4320)
        self.assertEqual(geometry.column_width_twips, 4320 - 216)
        self.assertEqual(geometry.content_width_twips, 4104)
        self.assertEqual(geometry.centre_twips, 2052)
        self.assertEqual(geometry.right_twips, 4104)
        self.assertTrue(geometry.has_room_for_tabs)

    def test_cell_margins_and_indents(self):
        geometry = table_cell_geometry(5000, cell_margin_left_twips=115,
                                       cell_margin_right_twips=115,
                                       indent_left_twips=100, indent_right_twips=50)
        self.assertEqual(geometry.column_width_twips, 4770)
        self.assertEqual(geometry.content_width_twips, 4620)
        self.assertEqual(geometry.centre_twips, 100 + 2310)
        self.assertEqual(geometry.right_twips, 100 + 4620)

    def test_narrow_cell_drops_tabs(self):
        geometry = table_cell_geometry(600)
        self.assertEqual(geometry.content_width_twips, 384)
        self.assertFalse(geometry.has_room_for_tabs)
        self.assertEqual(geometry.tab_stops(), ())
        plan = display_plan(geometry, numbered=True, side="right")
        self.assertTrue(plan.narrow)
        self.assertEqual(plan.runs, ("equation", "space", "number"))
        self.assertEqual(plan.tabs, ())
        plan_left = display_plan(geometry, numbered=True, side="left")
        self.assertEqual(plan_left.runs, ("number", "space", "equation"))
        plan_plain = display_plan(geometry)
        self.assertEqual(plan_plain.jc, "center")
        self.assertEqual(plan_plain.runs, ("equation",))

    def test_half_inch_boundary(self):
        # 720 twips content needs 720 + 216 = 936 twips cell width.
        roomy = table_cell_geometry(936)
        just_narrow = table_cell_geometry(935)
        self.assertTrue(roomy.has_room_for_tabs)
        self.assertFalse(just_narrow.has_room_for_tabs)


class FitPreserveAspectTests(unittest.TestCase):
    def test_scale_down(self):
        self.assertEqual(fit_preserve_aspect(1920, 700, 1000, 1000), (1000, 365))
        self.assertEqual(fit_preserve_aspect(3000, 1000, 1000, 1000), (1000, 333))

    def test_upscale_toggle(self):
        self.assertEqual(fit_preserve_aspect(100, 50, 1000, 1000), (1000, 500))
        self.assertEqual(fit_preserve_aspect(100, 50, 1000, 1000, allow_upscale=False), (100, 50))

    def test_invalid(self):
        with self.assertRaises(ValueError):
            fit_preserve_aspect(0, 10, 100, 100)


if __name__ == "__main__":
    unittest.main()
