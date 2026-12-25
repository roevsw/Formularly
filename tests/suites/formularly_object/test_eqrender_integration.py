"""Integration with the repository's layout-based renderer (skipped if absent).

The renderer in ``equation_editor/eqrender`` measures the real layout of an
equation.  This test feeds those measurements through the payload model and
checks that the derived anchor numbers, the embedded SVG/PNG payloads and the
package validator agree with the renderer's own numbers.
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import _support as S

from equation_editor.formularly_object import (EquationObject, derive_render,
                               embed_png_payload, embed_svg_payload,
                               extract_png_payload, extract_svg_payload,
                               round_half_up, scan_package)
from equation_editor.formularly_object import constants as C

def _find_repo_root() -> Path:
    here = Path(__file__).resolve()
    for candidate in here.parents:
        if (candidate / "equation_editor").is_dir() and (candidate / "pyproject.toml").is_file():
            return candidate
    return here.parents[-1]


REPO_ROOT = _find_repo_root()

QUADRATIC_OMML = (
    '<m:oMathPara xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
    "<m:oMath>"
    "<m:r><m:t>x</m:t></m:r><m:r><m:t>=</m:t></m:r>"
    "<m:f><m:num>"
    "<m:r><m:t>-b</m:t></m:r><m:r><m:t>&#x00B1;</m:t></m:r>"
    "<m:rad><m:radPr><m:degHide m:val=\"1\"/></m:radPr><m:deg/><m:e>"
    "<m:sSup><m:e><m:r><m:t>b</m:t></m:r></m:e><m:sup><m:r><m:t>2</m:t></m:r></m:sup></m:sSup>"
    "<m:r><m:t>-4ac</m:t></m:r>"
    "</m:e></m:rad>"
    "</m:num><m:den><m:r><m:t>2a</m:t></m:r></m:den></m:f>"
    "</m:oMath></m:oMathPara>"
)


def _load_renderer():
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    try:
        from equation_editor.eqrender.render import render_omml
    except Exception:  # noqa: BLE001 - optional integration target
        return None
    return render_omml


class RendererIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.render_omml = _load_renderer()
        if self.render_omml is None:
            self.skipTest("layout renderer is not importable from this checkout")

    def _rendered(self):
        return self.render_omml(QUADRATIC_OMML, font_size_pt=12.0, dpi=150, make_png=True)

    def test_metrics_flow_into_payload_and_anchors(self):
        r = self._rendered()
        self.assertGreater(r.width_pt, 10.0)
        self.assertGreater(r.depth_pt, 0.0)
        self.assertLessEqual(r.depth_pt, r.height_pt)
        render = derive_render(r.width_pt, r.height_pt, r.depth_pt,
                               font_size_pt=r.font_size_pt, dpi=r.dpi)
        self.assertEqual(render["baseline_half_points"], r.baseline_shift_halfpoints)
        # derive_render keeps the point values to 4 decimals and derives every
        # other unit from those, so compare against the same 4-decimal values.
        width_pt, height_pt, depth_pt = (round(v, 4) for v in (r.width_pt, r.height_pt, r.depth_pt))
        self.assertEqual(render["width_twips"], round_half_up(width_pt * 20))
        self.assertEqual(render["height_emu"], round_half_up(height_pt * 12700))
        self.assertEqual(render["depth_twips"], round_half_up(depth_pt * 20))

        obj = EquationObject.build(S.quadratic_ast(style="inline"), kind="inline", render=render)
        payload = obj.to_payload()
        self.assertTrue(obj.validate().ok, obj.validate().to_dict())

        svg = embed_svg_payload(r.svg, payload)
        self.assertEqual(extract_svg_payload(svg), payload)

        png = embed_png_payload(r.png, payload)
        self.assertEqual(extract_png_payload(png), payload)
        from equation_editor.formularly_object import png_size
        px = png_size(png)
        self.assertLessEqual(abs(px[0] - render["pixel_width"]), 1)
        self.assertLessEqual(abs(px[1] - render["pixel_height"]), 1)

    def test_real_renderer_output_passes_package_validation(self):
        r = self._rendered()
        render = derive_render(r.width_pt, r.height_pt, r.depth_pt,
                               font_size_pt=r.font_size_pt, dpi=r.dpi)
        obj = EquationObject.build(S.quadratic_ast(style="inline"), kind="inline", render=render)
        payload = obj.to_payload()
        media = {
            f"word/media/eqe_{payload['id']}.png": embed_png_payload(r.png, payload),
            f"word/media/eqe_{payload['id']}.svg": embed_svg_payload(r.svg, payload),
        }
        # Build the package with the renderer's own pictures rather than the synthetic ones.
        raw = S.build_docx(payload, profile="drawing")
        import io
        import zipfile
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            parts = {name: zf.read(name) for name in zf.namelist()}
        for name, data in media.items():
            parts[name] = data
        report = scan_package(S.zip_bytes(parts))
        self.assertTrue(report.ok, json.dumps(report.to_dict(), ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
