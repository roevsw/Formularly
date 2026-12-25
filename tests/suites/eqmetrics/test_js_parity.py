"""Parity between the Python metrics module and its JavaScript twin.

Runs when the optional ``quickjs`` module is importable; the JavaScript test
file ``eqmetrics.test.mjs`` covers the same cases with Node's test runner.
"""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(CHECKOUT))

from equation_editor.eqmetrics import (  # noqa: E402
    SectionGeometry,
    anchor_from_layout,
    display_geometry,
    display_plan,
    table_cell_geometry,
)

JS_PATH = CHECKOUT / "equation_editor" / "eqmetrics" / "eqmetrics.js"

ANCHOR_KEYS = {
    "widthPt": "width_pt", "heightPt": "height_pt", "depthPt": "depth_pt",
    "fontSizePt": "font_size_pt", "quantize": "quantize",
    "padBottomPt": "pad_bottom_pt", "padBottomEm": "pad_bottom_em",
    "positionHalfpoints": "position_halfpoints", "positionPt": "position_pt",
    "pictureHeightPt": "picture_height_pt", "widthEmu": "width_emu",
    "heightEmu": "height_emu", "dxaOrig": "dxa_orig", "dyaOrig": "dya_orig",
    "baseline16ths": "baseline_16ths", "baselineOffsetPt": "baseline_offset_pt",
    "residualPt": "residual_pt", "ascentPt": "ascent_pt", "descentPt": "descent_pt",
    "exactBaseline": "exact_baseline", "vmlStyle": "vml_style",
}

GEOMETRY_KEYS = {
    "columnWidthTwips": "column_width_twips",
    "contentWidthTwips": "content_width_twips",
    "indentLeftTwips": "indent_left_twips",
    "indentRightTwips": "indent_right_twips",
    "centreTwips": "centre_twips", "rightTwips": "right_twips",
    "minTabWidthTwips": "min_tab_width_twips",
}


def _quickjs():
    try:
        import quickjs  # type: ignore
        return quickjs
    except ImportError:
        return None


def _context():
    quickjs = _quickjs()
    if quickjs is None:
        raise unittest.SkipTest("quickjs is not available")
    source = JS_PATH.read_text(encoding="utf-8")
    source = re.sub(r"^export default \{[\s\S]*?\};\s*$", "", source, flags=re.M)
    source = source.replace("export ", "")
    source += (
        "\nglobalThis.__eq = {"
        " computeAnchor, anchorFromPoints, pictureBoxFromLayout, halfPointQuantities,"
        " displayGeometry, tableCellGeometry, displayPlan, validateAnchor,"
        " ptToEmu, ptToTwips, ptToHalfpoints, roundHalfAway, resolveFontSizePt,"
        " wAttributes, centreOffsetTwips, centreOffsetEmu, fitPreserveAspect,"
        " vmlSizeStyle, pngSizePx, extraLineGrowthPt, columnWidthTwips"
        " };\n"
    )
    ctx = quickjs.Context()
    ctx.eval(source)
    return ctx


def _js(ctx, expression):
    return json.loads(ctx.eval(f"JSON.stringify({expression})"))


@unittest.skipUnless(_quickjs() is not None, "quickjs is not available")
class JavaScriptParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = _context()

    def assert_anchor_parity(self, layout, font_size, py_opts, js_opts):
        py_anchor = anchor_from_layout(layout, font_size, **py_opts).to_dict()
        js_anchor = _js(self.ctx, " __eq.computeAnchor("
                        + json.dumps(layout) + ", " + repr(font_size) + ", "
                        + json.dumps(js_opts) + ")")
        self.assertEqual(set(js_anchor), set(ANCHOR_KEYS))
        for js_key, py_key in ANCHOR_KEYS.items():
            py_value = py_anchor[py_key]
            js_value = js_anchor[js_key]
            if isinstance(py_value, bool) or isinstance(py_value, str):
                self.assertEqual(js_value, py_value, py_key)
            elif isinstance(py_value, int) and py_key in (
                    "position_halfpoints", "width_emu", "height_emu",
                    "dxa_orig", "dya_orig", "baseline_16ths"):
                self.assertEqual(js_value, py_value, py_key)
            else:
                self.assertAlmostEqual(js_value, py_value, places=9, msg=py_key)

    def test_anchor_parity(self):
        cases = [
            ({"w": 8.678444444444445, "h": 1.8517000000000001, "d": 0.5670000000000001},
             12.0, {}, {}),
            ({"w": 8.678444444444445, "h": 1.8517000000000001, "d": 0.5670000000000001},
             11.0, {}, {}),
            ({"w": 2.0, "h": 1.0, "d": 0.5}, 12.0,
             {"left_pad_em": 0.2, "right_pad_em": 0.2, "top_pad_em": 0.2, "bottom_pad_em": 0.2},
             {"leftPadEm": 0.2, "rightPadEm": 0.2, "topPadEm": 0.2, "bottomPadEm": 0.2}),
            ({"w": 2.0, "h": 1.0, "d": 0.5}, 12.0, {"pad_em": 0.2}, {"paddingEm": 0.2}),
            ({"w": 0.42, "h": 0.64, "d": 0.02}, 12.0, {}, {}),
            ({"w": 1.0, "h": 1.0, "d": 0.0}, 12.0, {}, {}),
            ({"w": 1.0, "h": 1.0, "d": 6.2}, 10.0, {}, {}),
            ({"w": 3.0, "h": 2.0, "d": 1.234}, 12.0,
             {"quantize": "nearest"}, {"quantize": "nearest"}),
            ({"w": 0.5247, "h": 0.6964, "d": 0.3658}, 12.0, {}, {}),
            ({"w": 2.9970, "h": 1.1725, "d": 0.6725}, 10.5, {}, {}),
            ({"w": 0.0, "h": 0.0, "d": 0.0}, 12.0, {}, {}),
        ]
        for layout, size, py_opts, js_opts in cases:
            with self.subTest(layout=layout, size=size, opts=py_opts):
                self.assert_anchor_parity(layout, size, py_opts, js_opts)

    def test_scalar_conversion_parity(self):
        for value in (96.3, 35.0, 13.95, 6.804, 0.1, 1234.567, -6.804, -2.5, 2.5,
                      0.49999999999999994, 0.0):
            self.assertEqual(_js(self.ctx, f"__eq.roundHalfAway({value!r})"),
                             round_half(value))
            self.assertEqual(_js(self.ctx, f"__eq.ptToEmu({value!r})"), pt_to_emu(value))
            self.assertEqual(_js(self.ctx, f"__eq.ptToTwips({value!r})"), pt_to_twips(value))
            self.assertEqual(_js(self.ctx, f"__eq.ptToHalfpoints({value!r})"),
                             pt_to_halfpoints(value))

    def test_display_geometry_parity(self):
        section_js = {
            "pageWidthTwips": 12240, "marginLeftTwips": 1440, "marginRightTwips": 1440,
            "gutterTwips": 720, "columns": 2, "columnSpaceTwips": 720,
        }
        py_geom = display_geometry(
            SectionGeometry(gutter_twips=720, columns=2, column_space_twips=720),
            indent_left_twips=360, indent_right_twips=180).__dict__
        js_geom = _js(self.ctx, "__eq.displayGeometry(" + json.dumps(section_js)
                      + ", {indentLeftTwips: 360, indentRightTwips: 180})")
        for js_key, py_key in GEOMETRY_KEYS.items():
            self.assertEqual(js_geom[js_key], py_geom[py_key], py_key)
        self.assertEqual(_js(self.ctx, "__eq.columnWidthTwips(" + json.dumps(section_js) + ")"),
                         py_geom["column_width_twips"])

        py_cell = table_cell_geometry(4320).__dict__
        js_cell = _js(self.ctx, "__eq.tableCellGeometry(4320)")
        for js_key, py_key in GEOMETRY_KEYS.items():
            self.assertEqual(js_cell[js_key], py_cell[py_key], py_key)

        py_narrow = table_cell_geometry(600).__dict__
        js_narrow = _js(self.ctx, "__eq.tableCellGeometry(600)")

        for numbered, side, method in ((False, "right", "tabs"), (True, "right", "tabs"),
                                       (True, "left", "tabs"), (False, "right", "center"),
                                       (True, "right", "center")):
            py_plan = json.loads(json.dumps(display_plan(
                display_geometry(SectionGeometry()), numbered=numbered, side=side,
                method=method).__dict__))
            js_plan = _js(self.ctx, "__eq.displayPlan(__eq.displayGeometry({}), "
                          + json.dumps({"numbered": numbered, "side": side, "method": method})
                          + ")")
            self.assertEqual(js_plan, py_plan)

        py_narrow_plan = json.loads(json.dumps(
            display_plan(table_cell_geometry(600), numbered=True, side="right").__dict__))
        js_narrow_plan = _js(self.ctx, "__eq.displayPlan("
                             + json.dumps(js_narrow) + ", {numbered: true, side: 'right'})")
        self.assertEqual(js_narrow_plan, py_narrow_plan)
        self.assertEqual(py_narrow["content_width_twips"], 384)

    def test_helpers_parity(self):
        self.assertEqual(_js(self.ctx, "__eq.centreOffsetTwips(9360, 3072)"), 3144)
        self.assertEqual(_js(self.ctx, "__eq.centreOffsetEmu(1000, 1201)"), -101)
        self.assertEqual(_js(self.ctx, "__eq.fitPreserveAspect(1920, 700, 1000, 1000)"),
                         {"width": 1000, "height": 365})
        self.assertEqual(_js(self.ctx, "__eq.resolveFontSizePt(24, 22, 20)"), 12)
        self.assertEqual(_js(self.ctx, "__eq.vmlSizeStyle(96.3, 34.6)"),
                         "width:96.3pt;height:34.6pt")
        self.assertEqual(_js(self.ctx, "__eq.wAttributes(__eq.anchorFromPoints(96, 23, 12))"),
                         {"position": "-24", "dxaOrig": "1920", "dyaOrig": "700"})
        self.assertEqual(_js(self.ctx, "__eq.pngSizePx(__eq.anchorFromPoints(96, 23, 12), 600)"),
                         {"width": 800, "height": 292})
        self.assertEqual(_js(self.ctx, "__eq.validateAnchor(__eq.anchorFromPoints(96, 23, 12))"),
                         [])


from equation_editor.eqmetrics import units as _units  # noqa: E402


def round_half(value):
    return _units.round_half_away(value)


def pt_to_emu(value):
    return _units.pt_to_emu(value)


def pt_to_twips(value):
    return _units.pt_to_twips(value)


def pt_to_halfpoints(value):
    return _units.pt_to_halfpoints(value)


if __name__ == "__main__":
    unittest.main()
