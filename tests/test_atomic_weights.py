"""Consistency tests for the canonical atomic-weight table and its views.

``data/atomic_weights.json`` is the single source of truth. Every JSON view,
element database and Python chemistry module must agree with it, and the
generator script must report all generated files as up to date.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor import (  # noqa: E402
    atomic_weights as shared,
    calculator_tools,
    chem_molar_mass,
    chem_solutions,
    elements,
    empirical,
    stoichiometry,
)

CANONICAL_PATH = ROOT / "data" / "atomic_weights.json"


def load_json(relative: str):
    return json.loads((ROOT / relative).read_text(encoding="utf-8"))


def canonical_weights():
    data = load_json("data/atomic_weights.json")
    return {entry["symbol"]: entry for entry in data["elements"]}


class CanonicalTableTests(unittest.TestCase):
    def test_canonical_table_shape_and_values(self):
        data = load_json("data/atomic_weights.json")
        rows = data["elements"]
        self.assertEqual(len(rows), 118)
        self.assertEqual([row["Z"] for row in rows], list(range(1, 119)))
        self.assertEqual(len({row["symbol"] for row in rows}), 118)
        self.assertEqual(sum(1 for row in rows if not row["radioactive"]), 84)
        self.assertEqual(len([row for row in rows if row["interval"] is not None]), 14)
        by_symbol = {row["symbol"]: row for row in rows}
        self.assertEqual(by_symbol["H"]["weight"], "1.008")
        self.assertEqual(by_symbol["C"]["weight"], "12.011")
        self.assertEqual(by_symbol["O"]["weight"], "15.999")
        self.assertEqual(by_symbol["Na"]["weight"], "22.990")
        self.assertEqual(by_symbol["Zr"]["weight"], "91.222")
        self.assertEqual(by_symbol["Tc"]["weight"], "98")
        self.assertEqual(by_symbol["Mc"]["weight"], "286")
        self.assertEqual(by_symbol["Og"]["weight"], "295")
        self.assertTrue(by_symbol["Tc"]["radioactive"])
        for row in rows:
            self.assertGreater(float(row["weight"]), 0, row["symbol"])
            if row["radioactive"]:
                self.assertIsNone(row["standardWeight"])
                self.assertIsNone(row["interval"])
                self.assertIsNone(row["abridged"])
            else:
                self.assertIsNotNone(row["standardWeight"], row["symbol"])
                self.assertEqual(float(row["abridged"]), float(row["weight"]), row["symbol"])

    def test_json_views_match_canonical_weights(self):
        canonical = canonical_weights()
        # Compact views carry exact decimal strings and the standard flag.
        for relative in ("data/atomic-weights.json", "data/stoichiometry-atomic-weights.json"):
            view = load_json(relative)
            self.assertEqual([row["z"] for row in view["elements"]], list(range(1, 119)), relative)
            for row in view["elements"]:
                entry = canonical[row["symbol"]]
                self.assertEqual(row["weight"], entry["weight"], f"{relative}:{row['symbol']}")
                self.assertEqual(row["name"], entry["name"], f"{relative}:{row['symbol']}")
                self.assertEqual(row["standard"], not entry["radioactive"], f"{relative}:{row['symbol']}")
        # Numeric views.
        empirical_view = load_json("data/empirical-atomic-weights.json")
        for row in empirical_view["elements"]:
            entry = canonical[row["symbol"]]
            self.assertEqual(row["weight"], float(entry["weight"]), row["symbol"])
            self.assertEqual(bool(row.get("radioactive")), entry["radioactive"], row["symbol"])
        element_doc = load_json("app/data/elements.json")
        for element in element_doc["elements"]:
            entry = canonical[element["symbol"]]
            self.assertEqual(element["atomicWeight"], float(entry["weight"]), element["symbol"])
            self.assertEqual(element["atomicWeightKind"], "bracketed" if entry["radioactive"] else "standard")
            if entry["radioactive"]:
                self.assertEqual(element["standardAtomicWeight"]["kind"], "radioactive")
                self.assertEqual(element["standardAtomicWeight"]["massNumber"], int(entry["weight"]))
            elif entry["interval"] is not None:
                self.assertEqual(element["standardAtomicWeight"]["interval"], entry["interval"])
            else:
                self.assertEqual(element["standardAtomicWeight"]["value"], float(entry["standardWeight"].split("(")[0]))
        periodic = load_json("app/data/periodic-table-elements.json")
        for element in periodic["elements"]:
            entry = canonical[element["symbol"]]
            self.assertEqual(element["atomicWeightText"], entry["weight"], element["symbol"])
            self.assertEqual(element["atomicWeight"], float(entry["weight"]), element["symbol"])
            expected_kind = "mass-number" if entry["radioactive"] else (
                "interval" if entry["interval"] is not None else "standard"
            )
            self.assertEqual(element["atomicWeightKind"], expected_kind, element["symbol"])
            if entry["interval"] is not None:
                self.assertEqual(element["atomicWeightInterval"], entry["interval"], element["symbol"])

    def test_browser_json_views_match_canonical_weights(self):
        canonical = canonical_weights()
        picker_source = (ROOT / "app" / "js" / "core" / "periodic-table-records.js").read_text(encoding="utf-8")
        block = re.search(r"export const ELEMENTS = \[(.*?)\n\];", picker_source, re.S)
        self.assertIsNotNone(block)
        rows = [json.loads(line.strip().rstrip(",")) for line in block.group(1).splitlines() if line.strip()]
        self.assertEqual(len(rows), 118)
        for row in rows:
            entry = canonical[row["symbol"]]
            self.assertEqual(row["weight"], float(entry["weight"]), row["symbol"])
            expected_text = f"[{entry['weight']}]" if entry["radioactive"] else entry["abridged"]
            self.assertEqual(row["weightText"], expected_text, row["symbol"])
            self.assertEqual(row["massNumberOnly"], entry["radioactive"], row["symbol"])
            self.assertEqual(row["name"], entry["name"], row["symbol"])
        elements_data = (ROOT / "app" / "js" / "core" / "elements-data.js").read_text(encoding="utf-8")
        payload = re.search(r"export const ELEMENTS_DATA = (\{.*?\});\n", elements_data, re.S)
        self.assertEqual(json.loads(payload.group(1)), load_json("app/data/elements.json"))
        periodic_js = (ROOT / "app" / "js" / "core" / "periodic-table-records.js").read_text(encoding="utf-8")
        elements_json = re.search(r"export const PERIODIC_TABLE_ELEMENTS = (\[.*?\]);\n", periodic_js, re.S)
        meta_json = re.search(r"export const PERIODIC_TABLE_META = (\{.*?\});\n", periodic_js, re.S)
        periodic = load_json("app/data/periodic-table-elements.json")
        self.assertEqual(json.loads(elements_json.group(1)), periodic["elements"])
        self.assertEqual(json.loads(meta_json.group(1)), periodic["meta"])
        chem_atomic = (ROOT / "app" / "js" / "core" / "chem_atomic_weights.js").read_text(encoding="utf-8")
        bundled = re.search(r"export const ATOMIC_WEIGHTS = (\{.*?\});\n", chem_atomic, re.S)
        self.assertEqual(json.loads(bundled.group(1)), load_json("data/atomic_weights.json"))


class PythonModulesTests(unittest.TestCase):
    def test_python_modules_use_canonical_weights(self):
        data = load_json("data/atomic_weights.json")
        rows = data["elements"]
        self.assertEqual(len(shared.ELEMENTS), 118)
        self.assertEqual(len(shared.ATOMIC_WEIGHTS), 118)
        self.assertEqual(len(shared.ELEMENT_ROWS), 118)
        for row in rows:
            symbol = row["symbol"]
            expected = float(row["weight"])
            self.assertEqual(shared.ATOMIC_WEIGHTS[symbol], expected, symbol)
            self.assertEqual(shared.ATOMIC_WEIGHT_STRINGS[symbol], row["weight"], symbol)
            self.assertEqual(calculator_tools.ATOMIC_WEIGHTS[symbol], Decimal(row["weight"]), symbol)
            self.assertEqual(empirical.ATOMIC_WEIGHTS[symbol], expected, symbol)
            self.assertEqual(stoichiometry.ATOMIC_WEIGHTS[symbol], expected, symbol)
            self.assertEqual(chem_solutions.ATOMIC_WEIGHTS[symbol], expected, symbol)
            self.assertEqual(elements.ATOMIC_WEIGHTS[symbol], expected, symbol)
            self.assertEqual(chem_molar_mass.atomic_weight(symbol), expected, symbol)
            self.assertEqual(shared.ELEMENT_NAMES[symbol], row["name"], symbol)
            self.assertEqual(calculator_tools.ELEMENT_NAMES_ALL[symbol], row["name"], symbol)
        self.assertEqual(sorted(empirical.RADIOACTIVE_ELEMENTS), sorted(shared.RADIOACTIVE_ELEMENTS))
        self.assertEqual(sorted(elements.ELEMENT_SYMBOLS), sorted(shared.ELEMENT_NAMES))
        self.assertEqual(stoichiometry.ATOMIC_WEIGHT_SOURCE["year"], 2024)
        self.assertEqual(empirical.DATA_SOURCE["url"], data["source"]["abridgedUrl"])

    def test_generated_views_are_current(self):
        scripts = (
            "scripts/build_atomic_weight_views.py",
            "scripts/build_elements_data.py",
            "scripts/build_periodic_table_data.py",
            "scripts/build_atomic_weights_js.py",
        )
        for script in scripts:
            with self.subTest(script=script):
                result = subprocess.run(
                    [sys.executable, script, "--check"],
                    cwd=str(ROOT),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                )
                self.assertEqual(
                    result.returncode,
                    0,
                    f"{script} --check failed:\n{result.stdout}\n{result.stderr}",
                )
                self.assertIn("up to date", result.stdout)


if __name__ == "__main__":
    unittest.main()
