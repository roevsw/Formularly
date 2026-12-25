import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[2]
PY_CLI = PACK / "bin" / "run-acceptance.py"
RUNNER = PACK / "run.py"


def find_node():
    for candidate in (os.environ.get("NODE"), shutil.which("node"), shutil.which("nodejs")):
        if candidate and Path(candidate).exists():
            return candidate
    return None


class CliTests(unittest.TestCase):
    def test_python_cli_validate(self):
        res = subprocess.run([sys.executable, str(PY_CLI), "--validate"], cwd=PACK, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["counts"]["cases"], 407)
        self.assertEqual(data["counts"]["properties"], 17)
        self.assertEqual(data["counts"]["benchmarks"], 9)
        self.assertEqual(data["counts"]["acceptanceChecks"], 14)
        self.assertEqual(data["errors"], [])

    def test_python_cli_requires_adapter(self):
        res = subprocess.run([sys.executable, str(PY_CLI)], cwd=PACK, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(res.returncode, 2)
        self.assertIn("--adapter is required", res.stderr)

    def test_python_cli_runs_smoke_adapter(self):
        res = subprocess.run(
            [sys.executable, str(PY_CLI), "--suite", "examples/smoke", "--adapter", "examples/smoke_adapter.py:adapter", "--json", "-", "--quiet"],
            cwd=PACK, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        report = json.loads(res.stdout)
        self.assertTrue(report["summary"]["ok"])
        self.assertEqual(report["summary"]["cases"]["passed"], 16)
        self.assertEqual(report["summary"]["properties"]["passed"], 1)
        self.assertEqual(report["summary"]["benchmarks"]["passed"], 1)

    def test_python_cli_reports_failure_exit_code(self):
        res = subprocess.run(
            [sys.executable, str(PY_CLI), "--ids", "functions.acceptance.ncr-10-3", "--adapter", "examples/smoke_adapter.py:adapter", "--json", "-", "--quiet"],
            cwd=PACK, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(res.returncode, 1)
        report = json.loads(res.stdout)
        self.assertFalse(report["summary"]["ok"])
        self.assertEqual(report["summary"]["cases"]["failed"], 1)

    def test_runner_validate_both_languages(self):
        node = find_node()
        if not node:
            self.skipTest("node executable not available")
        res = subprocess.run([sys.executable, str(RUNNER), "--node", node, "--validate"], cwd=PACK, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertTrue(data["ok"])
        self.assertTrue(data["validators"]["javascript"]["ok"])
        self.assertTrue(data["validators"]["python"]["ok"])
        self.assertEqual(data["validators"]["javascript"]["counts"]["cases"], 407)

    def test_runner_smoke_adapters_merged_report(self):
        node = find_node()
        if not node:
            self.skipTest("node executable not available")
        res = subprocess.run(
            [sys.executable, str(RUNNER), "--node", node, "--suite", "examples/smoke",
             "--js-adapter", "examples/smoke-adapter.mjs", "--py-adapter", "examples/smoke_adapter.py:adapter",
             "--json", "-"],
            cwd=PACK, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertTrue(data["ok"])
        self.assertTrue(data["adapters"]["javascript"]["ok"])
        self.assertTrue(data["adapters"]["python"]["ok"])
        self.assertEqual(data["summary"]["totals"]["passed"], 36)
        self.assertEqual(data["summary"]["totals"]["total"], 36)


if __name__ == "__main__":
    unittest.main()
