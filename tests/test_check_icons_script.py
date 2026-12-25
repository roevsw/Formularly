"""Tests for the check_icons.py command-line entry point.

Run with:

    python3 -m unittest tests.test_check_icons_script -v
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_icons.py"


class CheckIconsMissingDependencyTests(unittest.TestCase):
    def run_script(self, args, env=None):
        merged = os.environ.copy()
        if env:
            merged.update(env)
        return subprocess.run(
            [sys.executable, *args],
            cwd=str(ROOT),
            env=merged,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )

    def test_missing_modules_are_named_without_a_traceback(self):
        # -S skips site-packages, so numpy and Pillow are missing even on a
        # machine where they are installed. The script must explain that
        # clearly instead of printing an ImportError traceback.
        result = self.run_script(["-S", str(SCRIPT), "--skip-project"])
        self.assertNotEqual(result.returncode, 0)
        combined = result.stdout + result.stderr
        self.assertNotIn("Traceback", combined)
        self.assertIn("missing Python module", result.stderr)
        self.assertIn("numpy", result.stderr)
        self.assertIn("Pillow", result.stderr)
        self.assertIn("requirements-dev.txt", result.stderr)

    def test_import_error_from_a_broken_numpy_installation_is_clear(self):
        with tempfile.TemporaryDirectory(prefix="formularly-icon-stub-") as tmp:
            folder = Path(tmp)
            (folder / "numpy.py").write_text(
                "raise ModuleNotFoundError(\"No module named 'numpy'\", name='numpy')\n",
                encoding="utf-8",
            )
            env = {"PYTHONPATH": str(folder) + os.pathsep + os.environ.get("PYTHONPATH", "")}
            result = self.run_script([str(SCRIPT), "--skip-project"], env=env)
            self.assertNotEqual(result.returncode, 0)
            combined = result.stdout + result.stderr
            self.assertNotIn("Traceback", combined)
            self.assertIn("numpy", result.stderr.lower())
            self.assertIn("requirements-dev.txt", result.stderr)

    def test_checker_runs_when_dependencies_are_present(self):
        if importlib.util.find_spec("numpy") is None or importlib.util.find_spec("PIL") is None:
            self.skipTest("numpy or Pillow is not installed in this environment")
        result = self.run_script([str(SCRIPT), "--skip-project", "--quiet"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertIn("passed", result.stdout)


if __name__ == "__main__":
    unittest.main()
