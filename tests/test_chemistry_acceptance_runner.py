"""Tests for the chemistry acceptance runner's output parsing."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "tests" / "chemistry_acceptance" / "scripts" / "run_acceptance.py"


def load_runner():
    spec = importlib.util.spec_from_file_location("chem_acceptance_runner", RUNNER)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load run_acceptance.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(RUNNER.is_file(), "chemistry acceptance pack is not present")
class RunnerParsingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.runner = load_runner()

    def test_python_summary_without_skips(self) -> None:
        output = "Ran 204 tests in 0.312s\n\nOK\n"
        summary = self.runner.parse_python_unittest_summary(output, 0)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["tests"], 204)
        self.assertEqual(summary["skipped"], 0)
        self.assertEqual(summary["passed"], 204)

    def test_python_summary_with_skips(self) -> None:
        output = "Ran 204 tests in 0.312s\n\nOK (skipped=2)\n"
        summary = self.runner.parse_python_unittest_summary(output, 0)
        self.assertEqual(summary["tests"], 204)
        self.assertEqual(summary["skipped"], 2)
        self.assertEqual(summary["passed"], 202)

    def test_python_summary_failure(self) -> None:
        output = "Ran 10 tests in 0.1s\n\nFAILED (failures=1)\n"
        summary = self.runner.parse_python_unittest_summary(output, 1)
        self.assertFalse(summary["ok"])
        self.assertEqual(summary["tests"], 10)
        self.assertIsNone(summary["passed"])

    def test_node_summary_lf_and_crlf(self) -> None:
        lf = "# tests 211\n# pass 211\n# fail 0\n# skipped 0\n"
        crlf = lf.replace("\n", "\r\n")
        for output in (lf, crlf):
            with self.subTest(output=output[:20]):
                summary = self.runner.parse_node_test_summary(output)
                self.assertEqual(summary, {"tests": 211, "passed": 211, "failed": 0, "skipped": 0})

    def test_node_summary_partial_and_missing(self) -> None:
        partial = self.runner.parse_node_test_summary("not a summary\n# pass 3\n")
        self.assertEqual(partial, {"tests": None, "passed": 3, "failed": None, "skipped": None})
        missing = self.runner.parse_node_test_summary("")
        self.assertEqual(missing, {"tests": None, "passed": None, "failed": None, "skipped": None})


if __name__ == "__main__":
    unittest.main()
