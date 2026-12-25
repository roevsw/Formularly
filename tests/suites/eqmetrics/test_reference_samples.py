"""Checks against the measured Word/PowerPoint sample documents."""
from __future__ import annotations

import json
import os
import struct
import sys
import unittest
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(CHECKOUT))

from equation_editor.eqmetrics import anchor_from_points  # noqa: E402
from equation_editor.eqmetrics.probe_reference import parse_wmf, probe_directory  # noqa: E402

FIXTURE = CHECKOUT / "tests" / "suites" / "eqmetrics" / "fixtures" / "reference-measured.json"


def _find_samples_dir():
    env = os.environ.get("FORMULARLY_MTEF_SAMPLES")
    if env and Path(env).is_dir():
        return Path(env)
    return None


def _escape_record(escape: int, payload: bytes) -> bytes:
    if len(payload) % 2:
        payload += b"\x00"
    size_words = (10 + len(payload)) // 2
    return struct.pack("<IHHH", size_words, 0x0626, escape, len(payload)) + payload


def build_wmf(baseline_16ths: int = 192, width_units: int = 3072,
              height_units: int = 1120, placeable: bool = True) -> bytes:
    """A minimal WMF carrying the two MTEF comment records."""
    mt = b"\x4d\x61\x74\x68\x54\x79\x70\x65" + struct.pack("<HH", 0, baseline_16ths)
    rect = struct.pack("<Ihhhiiii", 0xFFFFFFFF, 0, 16, 0, -64, -67,
                       -64 + width_units, -67 + height_units)
    records = (_escape_record(15, mt) + _escape_record(15, rect)
               + struct.pack("<IHH", 3, 0, 0))
    total_words = (18 + len(records)) // 2
    header = struct.pack("<HHHIHIH", 1, 9, 0x0300, total_words, 0, 0, 0)
    body = header + records
    if placeable:
        placeable_header = struct.pack(
            "<IHhhhhHIH", 0x9AC6CDD7, 0, 0, 0, width_units, height_units, 2304, 0, 0)
        body = placeable_header + body
    return body


class WmfParserTests(unittest.TestCase):
    def test_parse_placeable_metafile(self):
        data = parse_wmf(build_wmf())
        self.assertTrue(data["has_placeable_header"])
        self.assertEqual(data["width_pt"], 96.0)
        self.assertEqual(data["height_pt"], 35.0)
        self.assertEqual(data["baseline_16ths"], 192)
        self.assertEqual(data["baseline_pt"], 12.0)
        self.assertEqual(data["frame_rect"]["width_units"], 3072)
        self.assertEqual(data["frame_rect"]["height_units"], 1120)
        self.assertTrue(data["frame_rect_matches_bounds"])
        self.assertEqual(data["record_count"], 3)

    def test_headerless_metafile_uses_frame_rect(self):
        data = parse_wmf(build_wmf(placeable=False))
        self.assertFalse(data["has_placeable_header"])
        self.assertEqual(data["width_pt"], 96.0)
        self.assertEqual(data["height_pt"], 35.0)
        self.assertEqual(data["size_source"], "frame_rect")
        self.assertEqual(data["baseline_16ths"], 192)


class MeasuredFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def test_fixture_has_all_three_samples(self):
        self.assertEqual(sorted(self.report["files"]),
                         ["blank-equation.docx", "quadratic-inline.docx", "quadratic-slide.pptx"])

    def test_blank_equation_docx(self):
        entry = self.report["files"]["blank-equation.docx"]["objects"][0]
        self.assertEqual(entry["position_halfpoints"], -4)
        self.assertEqual(entry["position_pt"], -2.0)
        self.assertEqual(entry["wmf"]["baseline_16ths"], 32)
        self.assertEqual(entry["wmf"]["baseline_pt"], 2.0)
        self.assertTrue(entry["identities"]["position_matches_baseline"])
        self.assertEqual(entry["dxa_orig"], 180)
        self.assertEqual(entry["dya_orig"], 279)
        self.assertEqual(entry["wmf"]["width_pt"], 9.0)
        self.assertEqual(entry["wmf"]["height_pt"], 14.0)
        self.assertAlmostEqual(entry["vml_style"]["width_pt"], 9.35)
        self.assertAlmostEqual(entry["vml_style"]["height_pt"], 14.05)
        self.assertTrue(entry["wmf"]["frame_rect_matches_bounds"])
        self.assertTrue(entry["wmf"]["has_mtef_copy"])
        section = self.report["files"]["blank-equation.docx"]["section"]
        self.assertEqual(section["text_width_twips"], 8640)
        self.assertEqual(section["centre_tab_twips"], 4320)
        self.assertEqual(section["right_tab_twips"], 8640)

    def test_quadratic_inline_docx(self):
        entry = self.report["files"]["quadratic-inline.docx"]["objects"][0]
        self.assertEqual(entry["position_halfpoints"], -24)
        self.assertEqual(entry["position_pt"], -12.0)
        self.assertEqual(entry["wmf"]["baseline_16ths"], 192)
        self.assertEqual(entry["wmf"]["baseline_pt"], 12.0)
        self.assertTrue(entry["identities"]["position_matches_baseline"])
        self.assertEqual(entry["dxa_orig"], 1920)
        self.assertEqual(entry["dya_orig"], 700)
        self.assertEqual(entry["wmf"]["width_pt"], 96.0)
        self.assertEqual(entry["wmf"]["height_pt"], 35.0)
        self.assertEqual(entry["identities"]["dxa_minus_wmf_pt"], 0.0)
        self.assertEqual(entry["identities"]["dya_minus_wmf_pt"], 0.0)
        self.assertAlmostEqual(entry["vml_style"]["width_pt"], 96.3)
        self.assertAlmostEqual(entry["vml_style"]["height_pt"], 34.6)
        section = self.report["files"]["quadratic-inline.docx"]["section"]
        self.assertEqual(section["text_width_twips"], 9360)
        self.assertEqual(section["centre_tab_twips"], 4680)
        self.assertEqual(section["right_tab_twips"], 9360)

    def test_quadratic_slide_pptx(self):
        frame = self.report["files"]["quadratic-slide.pptx"]["frames"][0]
        self.assertEqual(frame["ext_emu"], {"cx": 1219200, "cy": 444500})
        self.assertEqual(frame["ext_pt"], {"cx": 96.0, "cy": 35.0})
        self.assertEqual(frame["ole_img_w"], 1218960)
        self.assertEqual(frame["ole_img_h"], 444240)
        self.assertTrue(frame["identities"]["ext_matches_wmf"])
        self.assertTrue(frame["identities"]["img_matches_himetric_floor"])
        self.assertEqual(frame["wmf"]["baseline_16ths"], 192)
        self.assertEqual(frame["wmf"]["baseline_pt"], 12.0)
        self.assertFalse(frame["wmf"]["has_placeable_header"])
        self.assertEqual(frame["wmf"]["size_source"], "frame_rect")
        self.assertEqual(frame["wmf"]["width_pt"], 96.0)
        self.assertEqual(frame["wmf"]["height_pt"], 35.0)

    def test_anchor_reproduces_measured_positions(self):
        for name in ("blank-equation.docx", "quadratic-inline.docx"):
            entry = self.report["files"][name]["objects"][0]
            wmf = entry["wmf"]
            anchor = anchor_from_points(
                wmf["width_pt"], wmf["height_pt"] - wmf["baseline_pt"], wmf["baseline_pt"])
            self.assertEqual(anchor.position_halfpoints, entry["position_halfpoints"])
            self.assertEqual(anchor.baseline_16ths, entry["wmf"]["baseline_16ths"])
            self.assertEqual(anchor.dxa_orig, entry["dxa_orig"])
            self.assertAlmostEqual(anchor.width_emu,
                                   round(wmf["width_pt"] * 12700))
        slide = self.report["files"]["quadratic-slide.pptx"]["frames"][0]
        wmf = slide["wmf"]
        anchor = anchor_from_points(
            wmf["width_pt"], wmf["height_pt"] - wmf["baseline_pt"], wmf["baseline_pt"])
        self.assertEqual(anchor.width_emu, slide["ext_emu"]["cx"])
        self.assertEqual(anchor.height_emu, slide["ext_emu"]["cy"])

    def test_blank_original_size_differs_by_one_twip(self):
        entry = self.report["files"]["blank-equation.docx"]["objects"][0]
        anchor = anchor_from_points(
            entry["wmf"]["width_pt"],
            entry["wmf"]["height_pt"] - entry["wmf"]["baseline_pt"],
            entry["wmf"]["baseline_pt"])
        # The classic editor reports 279 twips for the blank equation while its metafile
        # frame is 14.0 pt = 280 twips; the 1 twip difference is recorded in the
        # reference fixture rather than hidden.
        self.assertEqual(entry["dya_orig"], 279)
        self.assertEqual(anchor.dya_orig, 280)
        self.assertEqual(entry["identities"]["dya_minus_wmf_pt"], -0.05)

    def test_probe_matches_fixture_when_samples_exist(self):
        samples = _find_samples_dir()
        if samples is None:
            self.skipTest("reference sample packages are not present in this checkout")
        report = probe_directory(samples)
        self.assertEqual(report["files"].keys(), self.report["files"].keys())
        for name in self.report["files"]:
            self.assertEqual(report["files"][name], self.report["files"][name])


if __name__ == "__main__":
    unittest.main()
