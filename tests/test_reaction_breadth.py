"""Reaction prediction breadth: redox, coordination and explicit cannot-predict cases.

Shared case tables live in tests/fixtures/reaction_breadth_cases.json and are
used by both the JavaScript and Python test suites.
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "equation_editor"))

import reaction_predict as R  # noqa: E402

DATA = json.loads((ROOT / "tests" / "fixtures" / "reaction_breadth_cases.json").read_text(encoding="utf-8"))


def conservation(result):
    totals = {}
    charge = 0
    terms = [(f, c, -1) for f, c in zip(result["reactants"], result["reactant_coefficients"])]
    terms += [(f, c, 1) for f, c in zip(result["products"], result["product_coefficients"])]
    for f, c, sign in terms:
        p = R.parse_formula(f)
        for el, cnt in p["elements"].items():
            totals[el] = totals.get(el, 0) + sign * c * cnt
        charge += sign * c * p["charge"]
    return totals, charge


class ReactionBreadthTests(unittest.TestCase):
    def _check_reaction(self, entry):
        r = R.predict_products(entry["input"], entry.get("options") or {})
        self.assertEqual(r["outcome"], "reaction", f"{entry['input']}: {r.get('reason')}")
        self.assertEqual(r["equation"], entry["equation"], entry["input"])
        self.assertEqual(r["reaction_type"], entry["reaction_type"], entry["input"])
        self.assertTrue(r["verified"], entry["input"])
        self.assertTrue(r["products"], entry["input"])
        self.assertIn(entry["reaction_type"], r["reaction_types"], entry["input"])
        self.assertTrue(r["latex"].startswith("\\ce{") and r["latex"].endswith("}"), entry["input"])
        totals, charge = conservation(r)
        self.assertTrue(all(v == 0 for v in totals.values()), f"{entry['input']} atom balance")
        self.assertEqual(charge, 0, f"{entry['input']} charge balance")

    def test_redox_breadth(self):
        for entry in DATA["redox"]:
            with self.subTest(input=entry["input"]):
                self._check_reaction(entry)

    def test_coordination_breadth(self):
        for entry in DATA["coordination"]:
            with self.subTest(input=entry["input"]):
                self._check_reaction(entry)

    def test_no_reaction_breadth(self):
        for entry in DATA["no_reaction"]:
            with self.subTest(input=entry["input"]):
                r = R.predict_products(entry["input"], entry.get("options") or {})
                self.assertEqual(r["outcome"], "no_reaction", entry["input"])
                self.assertFalse(r["predicted"], entry["input"])
                self.assertEqual(r["reason_code"], entry["reason_code"], entry["input"])
                self.assertGreater(len(r["explanation"]), 10, entry["input"])

    def test_cannot_predict_reason_codes(self):
        for entry in DATA["cannot_predict"]:
            with self.subTest(input=entry["input"]):
                r = R.predict_products(entry["input"], entry.get("options") or {})
                self.assertEqual(r["outcome"], "cannot_predict", entry["input"])
                self.assertFalse(r["predicted"], entry["input"])
                self.assertEqual(r["products"], [], entry["input"])
                self.assertEqual(r["reason_code"], entry["reason_code"], entry["input"])
                self.assertGreater(len(r["reason"] or ""), 10, entry["input"])
                if entry["reason_code"] not in ("redox_needs_medium", "stable_alkali_carbonate"):
                    self.assertIn("cannot be predicted", r["reason"].lower(), entry["input"])
                self.assertIsNone(r["equation"], entry["input"])

    def test_engine_version_is_product_version(self):
        self.assertEqual(R.__version__, "0.4.1.0")


if __name__ == "__main__":
    unittest.main()
