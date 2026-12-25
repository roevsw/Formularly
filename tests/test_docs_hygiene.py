"""Checks that keep the documentation assets and test outputs tidy.

The README screenshots under ``docs/screenshots/`` are produced separately and
must not be overwritten by a test run: browser screenshots go to
``.work/screenshots``.  The generated browser data modules must stay in sync
with their JSON sources.
"""
from __future__ import annotations

import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCREENSHOTS = ROOT / "docs" / "screenshots"
README = ROOT / "README.md"
BROWSER_SUITE = ROOT / "tests" / "e2e" / "test_browser.py"

WRITE_CALL = re.compile(
    r"(write_text|write_bytes|open\s*\(|screenshot\s*\(|copytree\s*\(|copy2?\s*\(|\.save\s*\(|ZipFile\s*\()"
)
DOCS_REF = re.compile(r"['\"](?:\.\./)*docs/|/docs/|['\"]docs['\"]")


class ScreenshotAssetTests(unittest.TestCase):
    def test_screenshots_are_valid_pngs(self):
        files = sorted(SCREENSHOTS.glob("*.png"))
        self.assertGreaterEqual(len(files), 10)
        for path in files:
            data = path.read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n", path.name)
            self.assertGreater(len(data), 10_000, path.name)

    def test_readme_images_resolve(self):
        text = README.read_text(encoding="utf-8")
        targets = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", text)
        targets += re.findall(r'<img[^>]+src="([^"]+)"', text)
        self.assertGreaterEqual(len(targets), 2)
        for target in targets:
            if target.startswith(("http://", "https://")):
                continue
            self.assertTrue((ROOT / target).is_file(), target)

    def test_every_documented_screenshot_is_referenced(self):
        corpus = README.read_text(encoding="utf-8")
        for page in sorted((ROOT / "docs").glob("*.md")):
            corpus += page.read_text(encoding="utf-8")
        missing = [path.name for path in sorted(SCREENSHOTS.glob("*.png"))
                   if f"docs/screenshots/{path.name}" not in corpus]
        self.assertEqual(missing, [])

    def test_browser_suite_writes_screenshots_to_work_directory(self):
        text = BROWSER_SUITE.read_text(encoding="utf-8")
        self.assertIn("'.work'", text)
        self.assertIn("'screenshots'", text)
        self.assertNotIn("docs/screenshots", text)


class TestOutputTests(unittest.TestCase):
    def test_tests_and_scripts_do_not_write_into_docs(self):
        offenders = []
        for folder in ("tests", "scripts"):
            for path in sorted((ROOT / folder).rglob("*.py")):
                if path.resolve() == Path(__file__).resolve() or "__pycache__" in path.parts:
                    continue
                lines = path.read_text(encoding="utf-8").splitlines()
                for number, line in enumerate(lines, 1):
                    if DOCS_REF.search(line) and WRITE_CALL.search(line):
                        offenders.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()}")
        self.assertEqual(offenders, [])

    def test_generated_data_modules_are_in_sync(self):
        script = ROOT / "scripts" / "build_data_modules.py"
        self.assertTrue(script.is_file())
        proc = subprocess.run(
            [sys.executable, str(script), "--check"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
