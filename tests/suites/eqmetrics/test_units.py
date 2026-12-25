"""Unit conversion and rounding tests."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from equation_editor.eqmetrics import units  # noqa: E402


class RoundingTests(unittest.TestCase):
    def test_half_away_from_zero(self):
        self.assertEqual(units.round_half_away(0.5), 1)
        self.assertEqual(units.round_half_away(1.5), 2)
        self.assertEqual(units.round_half_away(2.5), 3)
        self.assertEqual(units.round_half_away(-0.5), -1)
        self.assertEqual(units.round_half_away(-2.5), -3)
        self.assertEqual(units.round_half_away(0.49999999999999994), 0)
        self.assertEqual(units.round_half_away(0), 0)

    def test_conversion_ratios(self):
        self.assertEqual(units.EMU_PER_PT * units.POINTS_PER_INCH, units.EMU_PER_INCH)
        self.assertEqual(units.TWIPS_PER_PT * units.POINTS_PER_INCH, units.TWIPS_PER_INCH)
        self.assertEqual(units.EMU_PER_TWIP, 635)

    def test_point_conversions(self):
        self.assertEqual(units.pt_to_emu(1), 12700)
        self.assertEqual(units.pt_to_emu(96.3), 1223010)
        self.assertEqual(units.pt_to_emu(35), 444500)
        self.assertEqual(units.pt_to_emu(0.1), 1270)
        self.assertEqual(units.pt_to_twips(96.3), 1926)
        self.assertEqual(units.pt_to_twips(13.95), 279)
        self.assertEqual(units.pt_to_twips(35), 700)
        self.assertEqual(units.pt_to_halfpoints(6.804), 14)
        self.assertEqual(units.pt_to_halfpoints(-6.804), -14)
        self.assertEqual(units.pt_to_himetric(96), 3387)

    def test_inverse_conversions(self):
        self.assertAlmostEqual(units.emu_to_pt(12700), 1.0)
        self.assertAlmostEqual(units.emu_to_pt(1219200), 96.0)
        self.assertAlmostEqual(units.twips_to_pt(700), 35.0)
        self.assertAlmostEqual(units.halfpoints_to_pt(-24), -12.0)
        self.assertAlmostEqual(units.himetric_to_pt(3386), 95.9811, places=4)
        self.assertEqual(units.twips_to_emu(700), 444500)
        self.assertEqual(units.emu_to_twips(444500), 700)

    def test_formatting(self):
        self.assertEqual(units.format_pt(96.3), "96.3")
        self.assertEqual(units.format_pt(96.0), "96")
        self.assertEqual(units.format_pt(96.30000001), "96.3")
        self.assertEqual(units.format_pt(0.0), "0")
        self.assertEqual(units.vml_size_style(9, 14), "width:9pt;height:14pt")
        self.assertEqual(units.vml_size_style(96.3, 34.6), "width:96.3pt;height:34.6pt")


if __name__ == "__main__":
    unittest.main()
