"""End-to-end checks through the project's own equation renderer when present."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from support import ROOT, sample_payload

from equation_editor.formularly_word import flatopc as F
from equation_editor.formularly_word import payload as P
from equation_editor.formularly_word import protocol as PR
from equation_editor.formularly_word import rendering as RND
from equation_editor.formularly_word import service as SVC

REPO_ROOT = ROOT

EQUATION_LATEX = r"x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}"


def _load_engine():
    if not (REPO_ROOT / "equation_editor" / "eqrender" / "render.py").exists():
        return False
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    try:
        import equation_editor.eqbridge.latex_simple  # noqa: F401
        import equation_editor.eqrender.render  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return True


class TestRenderIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not _load_engine():
            raise unittest.SkipTest("equation_editor.eqrender is not importable here")

    def test_renderer_metrics_and_baseline(self):
        payload = P.EquationPayload.new(
            {"version": 1, "type": "math", "style": "inline",
             "children": [{"type": "char", "value": "x", "role": "variable"}]},
            latex="x",
        )
        asset = RND.render_with_eqrender(payload, display=False, font_size_pt=12.0, dpi=150)
        self.assertTrue(asset.svg.startswith(b"<?xml") or b"<svg" in asset.svg[:200])
        self.assertIsNotNone(asset.png)
        self.assertTrue(asset.png.startswith(b"\x89PNG"))
        self.assertGreater(asset.width_pt, 2)
        self.assertGreater(asset.height_pt, 2)
        self.assertGreaterEqual(asset.baseline_pt, 0)
        self.assertLessEqual(asset.baseline_pt, asset.height_pt)
        # The rendered picture carries the record in the format the renderer uses.
        rendered = P.extract_png_payload(asset.png)
        self.assertIsNotNone(rendered)
        self.assertEqual(rendered.ast, payload.ast)

    def test_service_prepare_with_project_renderer(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = SVC.AutomationService(Path(tmp) / "sessions")
            payload = P.EquationPayload.new(
                {"version": 1, "type": "math", "style": "inline",
                 "children": [{"type": "char", "value": "x", "role": "variable"}]},
                latex="x",
            )
            # 150 dpi keeps the raster small while still exercising the real renderer.
            body = PR.prepare_request("insert-inline", payload, dpi=150)
            result = service.dispatch("prepare", body)
            self.assertTrue(result["ok"], result.get("error"))
            self.assertEqual(result["position_half_points"],
                             -round(result["baseline_pt"] * 2))
            png = Path(result["png"]).read_bytes()
            svg = Path(result["svg"]).read_bytes()
            self.assertEqual(P.extract_png_payload(png).id, payload.id)
            self.assertEqual(P.extract_svg_payload(svg).id, payload.id)
            flat = F.parse_flat_opc(Path(result["flatopc"]).read_text(encoding="utf-8"))
            self.assertEqual(F.validate_flat_opc(flat), [])
            recovered = F.extract_pictures(flat)[0].recovered_payload()
            self.assertEqual(recovered.ast, payload.ast)
            resolved = service.dispatch("resolve", PR.resolve_request(
                alt_text=result["alt_text"], word_openxml=Path(result["flatopc"]).read_text(encoding="utf-8")))
            self.assertTrue(resolved["ok"], resolved.get("error"))
            self.assertEqual(resolved["id"], payload.id)

    def test_convert_uses_project_omml_emitter(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = SVC.AutomationService(Path(tmp) / "sessions")
            payload = P.EquationPayload.new(
                {"version": 1, "type": "math", "children": []},
                latex=EQUATION_LATEX,
                display=False,
            )
            result = service.dispatch("to-omml", PR.to_omml_request(payload))
            self.assertTrue(result["ok"], result.get("error"))
            xml = Path(result["omml"]).read_text(encoding="utf-8")
            self.assertIn("m:oMath", xml)
            self.assertIn("<m:num>", xml)
            self.assertIn("<m:den>", xml)


if __name__ == "__main__":
    unittest.main()
