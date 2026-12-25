"""Compare the JavaScript ES module and the Python module on the same inputs.

The shared fixture suite already pins both engines to the same expected values.
This test additionally checks that every field of every result dictionary,
including explanations, warnings and formatting, is identical across the two
implementations. It is skipped when a Node executable is not available.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from equation_editor import nomenclature as N  # noqa: E402

FIX = json.loads((ROOT / "tests" / "fixtures" / "nomenclature_cases.json").read_text(encoding="utf-8"))
NODE = os.environ.get("NODE") or shutil.which("node")


class ParityTest(unittest.TestCase):
    @unittest.skipUnless(NODE, "node executable not found on PATH")
    def test_js_and_python_results_are_identical(self):
        payload = {
            "names": [c["input"] for c in FIX["nameToFormula"]] + [c["input"] for c in FIX["invalidNames"]],
            "formulas": [c["input"] for c in FIX["formulaToName"]] + [c["input"] for c in FIX["invalidFormulaNames"]],
            "formats": [[c["input"], c["style"]] for c in FIX["formats"]]
            + [["CuSO4\u00b75H2O", "bogus"], ["not a thing", "unicode"]],
            "parse": [c["input"] for c in FIX["parse"]] + [c["input"] for c in FIX["invalidFormulas"]],
        }
        proc = subprocess.run(
            [NODE, str(ROOT / "tests" / "fixtures" / "nomenclature_parity_dump.mjs")],
            input=json.dumps(payload),
            text=True, encoding="utf-8",
            capture_output=True,
            cwd=str(ROOT),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        js = json.loads(proc.stdout)
        for input_value in payload["names"]:
            self.assertEqual(js["names"][input_value], N.name_to_formula(input_value), input_value)
        for input_value in payload["formulas"]:
            self.assertEqual(js["formulas"][input_value], N.formula_to_name(input_value), input_value)
        for pair in payload["formats"]:
            key = f"{pair[0]}|{pair[1]}"
            self.assertEqual(js["formats"][key], N.format_formula(pair[0], pair[1]), key)
        for input_value in payload["parse"]:
            self.assertEqual(js["parse"][input_value], N.parse_formula(input_value), input_value)


if __name__ == "__main__":
    unittest.main()
