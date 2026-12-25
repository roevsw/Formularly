"""The data build reproduces the published data files byte for byte.

A full run of ``scripts/build_data.py`` in a temporary tree compares every
output it writes (data JSON, generated JavaScript tables and ``.eqp`` presets)
with the committed files. The same bytes must come out with an ASCII locale
and without CRLF line endings, so the result is identical on Windows and
Linux.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DATA_OUTPUTS = [
    "app/data/symbols.json",
    "app/data/font-metrics.json",
    "app/data/templates.json",
    "app/data/equations.json",
    "app/js/core/latex-symbols.js",
    "app/js/ui/classic-toolbar-template-data.js",
]

INPUTS = [
    "scripts/build_data.py",
    "app/assets/fonts/STIXTwoMath-Regular.ttf",
    "equation_editor/__init__.py",
    "equation_editor/units.py",
]


class BuildDataReproTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("fontTools"), "fontTools is needed for the full data build")
    def test_full_build_matches_published_files_byte_for_byte(self):
        with tempfile.TemporaryDirectory(prefix="formularly-build-data-") as folder:
            tree = Path(folder)
            for relative in INPUTS:
                target = tree / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / relative, target)
            for folder_name in ("app/js/core", "app/js/ui", "app/data", "data/presets"):
                (tree / folder_name).mkdir(parents=True, exist_ok=True)

            env = dict(os.environ)
            # Exercise the code path where a non-UTF-8 locale is active; the
            # script must still write UTF-8 and LF bytes on every system.
            env.update({"PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0", "LC_ALL": "C", "LANG": "C"})
            result = subprocess.run(
                [sys.executable, str(tree / "scripts" / "build_data.py")],
                cwd=str(tree),
                env=env,
                capture_output=True,
                text=True,
                timeout=180,
            )
            self.assertEqual(result.returncode, 0, f"build_data.py failed:\n{result.stdout}\n{result.stderr}")
            self.assertIn("equations: 813 in 10 categories", result.stdout)

            outputs = list(DATA_OUTPUTS)
            published_presets = sorted(p.name for p in (ROOT / "data" / "presets").glob("*.eqp"))
            self.assertEqual(len(published_presets), 12)
            outputs.extend(f"data/presets/{name}" for name in published_presets)
            self.assertEqual(
                sorted(p.name for p in (tree / "data" / "presets").glob("*.eqp")),
                published_presets,
            )
            for relative in outputs:
                expected = (ROOT / relative).read_bytes()
                actual = (tree / relative).read_bytes()
                self.assertNotIn(b"\r\n", actual, f"{relative} contains CRLF line endings")
                self.assertEqual(actual, expected, f"{relative} differs from the published file")

            equations = json.loads((tree / "app/data/equations.json").read_text(encoding="utf-8"))
            self.assertEqual(equations["count"], 813)
            self.assertEqual(len(equations["equations"]), 813)


if __name__ == "__main__":
    unittest.main()
