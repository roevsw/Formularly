"""Anchors for real layout boxes: fractions, operators, limits and multi-line."""
from __future__ import annotations

import json
import math
import sys
import unittest
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(CHECKOUT))

from equation_editor.eqmetrics import (  # noqa: E402
    EquationMetrics,
    anchor_from_layout,
    compute_anchor,
    validate_anchor,
)


def _find_repo_root():
    for parent in [CHECKOUT, *CHECKOUT.parents]:
        if (parent / "equation_editor" / "eqrender" / "layout.py").is_file():
            return parent
    return None


REPO_ROOT = _find_repo_root()
if REPO_ROOT is not None:
    sys.path.insert(0, str(REPO_ROOT))
    try:
        from equation_editor.eqrender.fonts import default_font_manager  # noqa: E402
        from equation_editor.eqrender.layout import Ctx, layout_node  # noqa: E402
        from equation_editor.eqrender.mathml import parse_mathml  # noqa: E402
        HAVE_EQRENDER = True
    except Exception:  # pragma: no cover - optional renderer dependencies
        HAVE_EQRENDER = False
else:  # pragma: no cover
    HAVE_EQRENDER = False


CONSTRUCTS = {
    "fraction": "<math><mfrac><mi>a</mi><mi>b</mi></mfrac></math>",
    "sum_with_limits": (
        '<math display="block"><munderover><mo>∑</mo>'
        "<mrow><mi>i</mi><mo>=</mo><mn>1</mn></mrow><mi>n</mi></munderover>"
        "<msup><mi>i</mi><mn>2</mn></msup></math>"
    ),
    "sum_inline_scripts": (
        "<math><msubsup><mo>∑</mo><mrow><mi>i</mi><mo>=</mo><mn>1</mn></mrow>"
        "<mi>n</mi></msubsup><mi>i</mi></math>"
    ),
    "matrix": (
        '<math display="block"><mrow><mo>(</mo><mtable>'
        "<mtr><mtd><mn>1</mn></mtd><mtd><mn>2</mn></mtd></mtr>"
        "<mtr><mtd><mn>3</mn></mtd><mtd><mn>4</mn></mtd></mtr>"
        "</mtable><mo>)</mo></mrow></math>"
    ),
    "radical": (
        "<math><msqrt><msup><mi>b</mi><mn>2</mn></msup><mo>−</mo>"
        "<mn>4</mn><mi>a</mi><mi>c</mi></msqrt></math>"
    ),
    "multi_line": (
        '<math display="block"><mtable>'
        "<mtr><mtd><mi>x</mi><mo>+</mo><mi>y</mi><mo>=</mo><mn>1</mn></mtd></mtr>"
        "<mtr><mtd><mi>x</mi><mo>−</mo><mi>y</mi><mo>=</mo><mn>0</mn></mtd></mtr>"
        "</mtable></math>"
    ),
}


@unittest.skipUnless(HAVE_EQRENDER, "eqrender layout engine is not available")
class LayoutConstructTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fm = default_font_manager()

    def layout(self, mathml: str):
        root = parse_mathml(mathml)
        display = root.get("display") == "block"
        box = layout_node(root, Ctx(font_size=1.0, display=display, level=0), self.fm)
        return box

    def test_every_construct_gets_an_exact_anchor(self):
        for name, mathml in CONSTRUCTS.items():
            with self.subTest(construct=name):
                box = self.layout(mathml)
                self.assertGreater(box.width, 0)
                self.assertGreater(box.height, 0)
                self.assertGreater(box.depth, 0)
                metrics = EquationMetrics.from_layout(box, 12.0)
                anchor = compute_anchor(metrics)
                self.assertEqual(validate_anchor(anchor, metrics), [])
                self.assertAlmostEqual(anchor.residual_pt, 0.0, places=9)
                self.assertAlmostEqual(anchor.ascent_pt, metrics.height_pt, places=9)
                self.assertAlmostEqual(anchor.descent_pt, anchor.baseline_offset_pt, places=9)
                self.assertEqual(anchor.baseline_16ths, -8 * anchor.position_halfpoints)
                expected_k = math.ceil(metrics.depth_pt * 2 - 1e-9)
                self.assertEqual(-anchor.position_halfpoints, expected_k)
                self.assertGreaterEqual(anchor.pad_bottom_pt, 0.0)
                self.assertLess(anchor.pad_bottom_pt, 0.5)
                self.assertEqual(anchor, anchor_from_layout(
                    (box.width, box.height, box.depth), 12.0))

    def test_multiline_depth_is_measured_from_first_baseline(self):
        single = self.layout(CONSTRUCTS["fraction"])
        matrix = self.layout(CONSTRUCTS["matrix"])
        multi = self.layout(CONSTRUCTS["multi_line"])
        self.assertGreater(matrix.depth, single.depth)
        self.assertGreater(multi.depth, single.depth)
        self.assertGreater(multi.depth, 0.4)
        anchor = compute_anchor(EquationMetrics.from_layout(multi, 12.0))
        self.assertAlmostEqual(anchor.residual_pt, 0.0, places=9)

    def test_large_operator_limits_extend_height_and_depth(self):
        box = self.layout(CONSTRUCTS["sum_with_limits"])
        self.assertGreater(box.height, 1.0)
        self.assertGreater(box.depth, 0.5)
        anchor = compute_anchor(EquationMetrics.from_layout(box, 12.0))
        self.assertLessEqual(anchor.position_halfpoints, -11)
        self.assertEqual(validate_anchor(anchor), [])

    def test_inline_scripts_stay_smaller_than_display_limits(self):
        inline_box = self.layout(CONSTRUCTS["sum_inline_scripts"])
        display_box = self.layout(CONSTRUCTS["sum_with_limits"])
        self.assertLess(inline_box.depth, display_box.depth)


@unittest.skipUnless(HAVE_EQRENDER and REPO_ROOT is not None, "eqrender layout engine is not available")
class QuadraticFormulaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from equation_editor.ast_bridge import js_ast_to_omml
        from equation_editor.eqrender.omml import omml_to_mathml_node

        fixture = CHECKOUT / "tests" / "suites" / "eqmetrics" / "fixtures" / "formularly-quadratic.json"
        cls.expected = json.loads(fixture.read_text(encoding="utf-8"))
        example = REPO_ROOT / "examples" / "quadratic-formula.eqe"
        ast = json.loads(example.read_text(encoding="utf-8"))["ast"]
        node = omml_to_mathml_node(js_ast_to_omml(ast), display=True)
        fm = default_font_manager()
        cls.box = layout_node(node, Ctx(font_size=1.0, display=True, level=0), fm)

    def test_layout_matches_fixture(self):
        layout = self.expected["layout_em"]
        self.assertAlmostEqual(self.box.width, layout["w"], places=12)
        self.assertAlmostEqual(self.box.height, layout["h"], places=12)
        self.assertAlmostEqual(self.box.depth, layout["d"], places=12)

    def test_anchor_at_12pt_matches_fixture(self):
        anchor = compute_anchor(EquationMetrics.from_layout(self.box, 12.0)).to_dict()
        expected = self.expected["anchors"]["12pt"]["anchor"]
        for key in ("position_halfpoints", "width_emu", "height_emu", "dxa_orig",
                    "dya_orig", "baseline_16ths"):
            self.assertEqual(anchor[key], expected[key], key)
        for key in ("width_pt", "height_pt", "depth_pt", "pad_bottom_pt",
                    "picture_height_pt", "residual_pt", "ascent_pt", "descent_pt"):
            self.assertAlmostEqual(anchor[key], expected[key], places=9, msg=key)

    def test_anchor_at_11pt_scales_from_em(self):
        anchor = compute_anchor(EquationMetrics.from_layout(self.box, 11.0)).to_dict()
        expected = self.expected["anchors"]["11pt"]["anchor"]
        self.assertEqual(anchor["position_halfpoints"], expected["position_halfpoints"])
        self.assertEqual(anchor["width_emu"], expected["width_emu"])
        self.assertEqual(anchor["height_emu"], expected["height_emu"])
        self.assertEqual(anchor["baseline_16ths"], expected["baseline_16ths"])
        self.assertAlmostEqual(anchor["residual_pt"], 0.0, places=9)

    def test_padded_picture_box_matches_fixture(self):
        metrics = EquationMetrics.from_layout(
            self.box, 12.0, left_pad_em=0.2, right_pad_em=0.2,
            top_pad_em=0.2, bottom_pad_em=0.2)
        anchor = compute_anchor(metrics).to_dict()
        expected = self.expected["padded_0_2em_12pt"]["anchor"]
        self.assertEqual(anchor["position_halfpoints"], expected["position_halfpoints"])
        self.assertEqual(anchor["width_emu"], expected["width_emu"])
        self.assertEqual(anchor["height_emu"], expected["height_emu"])
        self.assertEqual(anchor["baseline_16ths"], expected["baseline_16ths"])
        self.assertAlmostEqual(anchor["residual_pt"], 0.0, places=9)
        self.assertAlmostEqual(anchor["depth_pt"], 9.204, places=9)


if __name__ == "__main__":
    unittest.main()
