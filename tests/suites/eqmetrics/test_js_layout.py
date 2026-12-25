"""Anchor checks on the browser layout engine's real output.

Bundles ``app/js/core/layout.js`` and its local imports, runs it on the
example equation with the optional ``quickjs`` module, and checks the layout
box and anchors against ``fixtures/formularly-js-layout.json``.
"""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(CHECKOUT))

from equation_editor.eqmetrics import anchor_from_layout, validate_anchor  # noqa: E402

JS_PATH = CHECKOUT / "equation_editor" / "eqmetrics" / "eqmetrics.js"
FIXTURE = CHECKOUT / "tests" / "suites" / "eqmetrics" / "fixtures" / "formularly-js-layout.json"


def _find_repo_root():
    for parent in [CHECKOUT, *CHECKOUT.parents]:
        if (parent / "app" / "js" / "core" / "layout.js").is_file():
            return parent
    return None


def _quickjs():
    try:
        import quickjs  # type: ignore
        return quickjs
    except ImportError:
        return None


REPO_ROOT = _find_repo_root()
HAVE_TOOLS = _quickjs() is not None and REPO_ROOT is not None


def _bundle_core(core_dir: Path, entry: str) -> str:
    """Concatenate ES modules into one script with a tiny module registry."""
    mods = {}

    def add(name: str) -> None:
        if name in mods:
            return
        source = (core_dir / name).read_text(encoding="utf-8")
        deps = []

        def repl_star(match):
            deps.append(match.group(2))
            return f"const {match.group(1)} = __mods['{match.group(2)}'];"

        def repl_named(match):
            deps.append(match.group(2))
            return f"const {{ {match.group(1)} }} = __mods['{match.group(2)}'];"

        source = re.sub(r"^import \* as (\w+) from '\./([^']+)';$", repl_star, source, flags=re.M)
        source = re.sub(r"^import \{([^}]+)\} from '\./([^']+)';$", repl_named, source, flags=re.M)
        exported = []

        def repl_export(match):
            exported.append(match.group(2))
            return f"{match.group(1)} {match.group(2)}"

        source = re.sub(r"^export (const|function|class) (\w+)", repl_export, source, flags=re.M)
        source = re.sub(r"^export default \{[\s\S]*?\};?\s*$", "", source, flags=re.M)
        source = re.sub(r"^export default [^;\n]+;", "", source, flags=re.M)
        for dep in deps:
            add(dep)
        mods[name] = (
            f"__mods['{name}'] = (function(){{\n{source}\n"
            f"return {{ {', '.join(exported)} }};\n}})();"
        )

    add(entry)
    return "const __mods = {};\n" + "\n".join(mods[k] for k in mods) + "\n"


def _context():
    quickjs = _quickjs()
    metrics_src = JS_PATH.read_text(encoding="utf-8")
    metrics_src = re.sub(r"^export default \{[\s\S]*?\};\s*$", "", metrics_src, flags=re.M)
    metrics_src = metrics_src.replace("export ", "")
    metrics_src += "\nglobalThis.__eq = { computeAnchor };\n"
    core_dir = REPO_ROOT / "app" / "js" / "core"
    source = _bundle_core(core_dir, "layout.js") + metrics_src
    source += "\nglobalThis.layoutMath = __mods['layout.js'].layoutMath;\n"
    ctx = quickjs.Context()
    ctx.eval(source)
    return ctx


@unittest.skipUnless(HAVE_TOOLS, "quickjs or the browser layout sources are not available")
class JavaScriptLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = _context()
        cls.fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        example = REPO_ROOT / "examples" / "quadratic-formula.eqe"
        cls.ast = json.loads(example.read_text(encoding="utf-8"))["ast"]

    def layout(self, style: str):
        doc = json.loads(json.dumps(self.ast))
        doc["style"] = style
        self.ctx.set("__doc", json.dumps(doc))
        raw = self.ctx.eval(
            "JSON.stringify((() => { const b = layoutMath(JSON.parse(__doc));"
            " return {w: b.w, h: b.h, d: b.d, level: b.level, display: b.display}; })())"
        )
        return json.loads(raw)

    def test_layout_box_matches_fixture(self):
        for style in ("display", "inline"):
            with self.subTest(style=style):
                layout = self.layout(style)
                expected = self.fixture["styles"][style]
                for key in ("w", "h", "d"):
                    self.assertAlmostEqual(layout[key], expected["layout_em"][key], places=12)
                self.assertEqual(layout["level"], expected["level"])
                self.assertEqual(layout["display"], expected["display"])

    def test_anchors_match_fixture_and_js_metrics(self):
        for style in ("display", "inline"):
            layout = self.layout(style)
            box = {"w": layout["w"], "h": layout["h"], "d": layout["d"]}
            for size in (12.0, 11.0):
                with self.subTest(style=style, size=size):
                    py_anchor = anchor_from_layout(box, size).to_dict()
                    expected = self.fixture["styles"][style]["anchors"][f"{size:g}pt"]
                    for key in ("position_halfpoints", "width_emu", "height_emu",
                                "dxa_orig", "dya_orig", "baseline_16ths"):
                        self.assertEqual(py_anchor[key], expected[key], key)
                    self.assertEqual(validate_anchor(anchor_from_layout(box, size)), [])
                    js_anchor = json.loads(self.ctx.eval(
                        "JSON.stringify(__eq.computeAnchor(" + json.dumps(box)
                        + ", " + repr(size) + "))"))
                    self.assertEqual(js_anchor["positionHalfpoints"],
                                     py_anchor["position_halfpoints"])
                    self.assertEqual(js_anchor["widthEmu"], py_anchor["width_emu"])
                    self.assertEqual(js_anchor["heightEmu"], py_anchor["height_emu"])
                    self.assertEqual(js_anchor["baseline16ths"], py_anchor["baseline_16ths"])
                    self.assertAlmostEqual(js_anchor["padBottomPt"],
                                           py_anchor["pad_bottom_pt"], places=9)
                    self.assertAlmostEqual(js_anchor["residualPt"], 0.0, places=9)

    def test_display_box_differs_from_inline(self):
        display = self.layout("display")
        inline = self.layout("inline")
        self.assertNotAlmostEqual(display["w"], inline["w"], places=3)
        self.assertEqual(display["display"], True)
        self.assertEqual(inline["display"], False)


if __name__ == "__main__":
    unittest.main()
