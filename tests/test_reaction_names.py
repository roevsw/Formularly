"""Tests for common names on predicted reaction products.

The JavaScript and Python reaction engines both delegate naming to the
nomenclature engine. These tests pin the named salts, records, net ionic
names and the cross-language agreement on the shared reaction fixtures.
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

from equation_editor import calculator_tools as T  # noqa: E402
from equation_editor import nomenclature as N  # noqa: E402
from equation_editor import reaction_names as RN  # noqa: E402
from equation_editor import reaction_predict as R  # noqa: E402


def find_node():
    candidates = [os.environ.get("NODE"), shutil.which("node"), shutil.which("nodejs")]
    candidates.append(str(Path.home() / ".local" / "node" / "bin" / "node"))
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    return None


class NomenclatureNameTests(unittest.TestCase):
    def test_formula_name_examples(self):
        self.assertEqual(N.formula_name("Na2SO4"), "sodium sulfate")
        self.assertEqual(N.formula_name("BaSO4"), "barium sulfate")
        self.assertEqual(N.formula_name("MgCl2"), "magnesium chloride")
        self.assertEqual(N.formula_name("KCl"), "potassium chloride")
        self.assertEqual(N.formula_name("Fe^2+"), "iron(II) ion")
        self.assertEqual(N.formula_name("MnO4^-"), "permanganate ion")
        self.assertIsNone(N.formula_name(""))
        self.assertIsNone(N.formula_name("Si(CO3)2"))

    def test_reaction_name_adapter(self):
        self.assertEqual(RN.name_for_formula("Na2SO4"), "sodium sulfate")
        self.assertIsNone(RN.name_for_formula("Si(CO3)2"))
        self.assertEqual(RN.names_for(["Na2SO4", "Si(CO3)2"]), ["sodium sulfate", "Si(CO3)2"])
        self.assertEqual(
            RN.records_for(["BaSO4", "Si(CO3)2"], [2, 1], ["s", None]),
            [
                {"formula": "BaSO4", "name": "barium sulfate", "name_known": True,
                 "coefficient": 2, "state": "s"},
                {"formula": "Si(CO3)2", "name": "Si(CO3)2", "name_known": False,
                 "coefficient": 1, "state": None},
            ],
        )


class ReactionPredictNameTests(unittest.TestCase):
    def test_product_names(self):
        cases = [
            ("H2SO4 + NaOH", ["sodium sulfate", "water"]),
            ("BaCl2 + Na2SO4", ["barium sulfate", "sodium chloride"]),
            ("Mg + HCl", ["magnesium chloride", "hydrogen"]),
            ("AgNO3 + NaCl", ["silver chloride", "sodium nitrate"]),
            ("Fe + CuSO4", ["iron(II) sulfate", "copper"]),
        ]
        for inp, expected in cases:
            with self.subTest(inp=inp):
                result = R.predict_products(inp)
                self.assertEqual(result["outcome"], "reaction")
                self.assertEqual(result["product_names"], expected)
                self.assertEqual([row["name"] for row in result["product_records"]], expected)
                self.assertTrue(all(row["name_known"] for row in result["product_records"]))
        chlorate = R.predict_products("2KClO3", {"heat": True})
        self.assertEqual(chlorate["product_names"], ["potassium chloride", "oxygen"])
        self.assertEqual([row["formula"] for row in chlorate["product_records"]], ["KCl", "O2"])
        self.assertEqual([row["coefficient"] for row in chlorate["product_records"]], [2, 3])

    def test_net_ionic_names(self):
        result = R.predict_products("AgNO3 + NaCl")
        net = result["net_ionic"]
        self.assertEqual(net["net_left"][0]["name"], "silver ion")
        self.assertEqual(net["net_right"][0]["name"], "silver chloride")
        self.assertEqual(net["spectator_names"], ["nitrate ion", "sodium ion"])

    def test_no_reaction_has_empty_product_names(self):
        result = R.predict_products("Cu + HCl")
        self.assertEqual(result["outcome"], "no_reaction")
        self.assertEqual(result["product_names"], [])
        self.assertEqual(result["product_records"], [])
        self.assertEqual(result["reactant_names"], ["copper", "hydrogen chloride"])


class CalculatorToolNameTests(unittest.TestCase):
    def test_predict_products_uses_nomenclature_names(self):
        cases = [
            ("H2SO4 + NaOH", ["sodium sulfate", "water"]),
            ("BaCl2 + Na2SO4", ["barium sulfate", "sodium chloride"]),
            ("Mg + HCl", ["magnesium chloride", "hydrogen"]),
            ("KClO3", ["potassium chloride", "oxygen"]),
            ("AgNO3 + NaCl", ["silver chloride", "sodium nitrate"]),
        ]
        for inp, expected in cases:
            with self.subTest(inp=inp):
                result = T.tool_predict_products({"reactants": inp})
                self.assertTrue(result["predicted"])
                self.assertEqual(result["product_names"], expected)
                self.assertEqual([row["name"] for row in result["products"]], expected)
                self.assertTrue(all(row["name_known"] for row in result["products"]))
                for row in result["products"]:
                    self.assertEqual(row["name"], RN.name_for_formula(row["formula"]) or row["formula"])

    def test_net_ionic_tool_names(self):
        result = T.tool_net_ionic_equation({"equation": "AgNO3 + NaCl -> AgCl + NaNO3"})
        self.assertEqual(result["net_ionic_names"], ["silver ion", "chloride ion", "silver chloride"])
        self.assertEqual(result["spectator_names"], ["nitrate ion", "sodium ion"])
        self.assertEqual(
            [row["formula"] for row in result["net_ionic_records"]],
            ["Ag+", "Cl-", "AgCl"],
        )
        no_net = T.tool_net_ionic_equation({"equation": "NaCl + KNO3 -> NaNO3 + KCl"})
        self.assertTrue(no_net["no_net_reaction"])
        self.assertEqual(
            no_net["spectator_names"],
            ["sodium ion", "chloride ion", "potassium ion", "nitrate ion"],
        )

    def test_given_products_and_cannot_predict(self):
        given = T.tool_predict_products({"equation": "H2 + O2 -> H2O"})
        self.assertEqual(given["product_names"], ["water"])
        self.assertTrue(given["products"][0]["name_known"])
        unknown = T.tool_predict_products({"reactants": "Xe + Kr"})
        self.assertTrue(unknown["cannot_predict"])
        self.assertEqual(unknown["product_names"], [])
        self.assertEqual(unknown["product_records"], [])


class ReactionNameParityTests(unittest.TestCase):
    def test_js_and_python_names_agree_on_fixtures(self):
        node = find_node()
        if not node:
            self.skipTest("Node.js is not installed; JavaScript parity check skipped")
        cases = json.loads((ROOT / "tests" / "fixtures" / "reaction_cases.json").read_text(encoding="utf-8"))
        formulas = set(["Na2SO4", "BaSO4", "MgCl2", "KCl", "Si(CO3)2", "e^-"])
        reactions = []
        for case in cases:
            if case["op"] == "predict":
                reactions.append({"input": case["input"], "options": case.get("options") or {}})
                result = R.predict_products(case["input"], case.get("options") or {})
                for key in ("reactants", "products"):
                    formulas.update(result.get(key) or [])
                net = result.get("net_ionic") or {}
                formulas.update(net.get("spectators") or [])
        payload = {"formulas": sorted(formulas), "reactions": reactions}
        proc = subprocess.run(
            [node, str(ROOT / "tests" / "fixtures" / "reaction_names_dump.mjs")],
            input=json.dumps(payload, ensure_ascii=False),
            text=True,
            encoding="utf-8",
            capture_output=True,
            cwd=str(ROOT),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        js = json.loads(proc.stdout)
        for formula in payload["formulas"]:
            self.assertEqual(js["names"][formula], RN.name_for_formula(formula), formula)
        for case, js_result in zip(reactions, js["reactions"]):
            result = R.predict_products(case["input"], case["options"])
            expected = {
                "product_names": result.get("product_names") or [],
                "reactant_names": result.get("reactant_names") or [],
                "product_records": result.get("product_records") or [],
                "reactant_records": result.get("reactant_records") or [],
                "net_ionic": None,
            }
            net = result.get("net_ionic")
            if net:
                expected["net_ionic"] = {
                    "net_left": [
                        {"formula": item["formula"], "name": item["name"],
                         "name_known": item["name_known"]}
                        for item in net.get("net_left") or []
                    ],
                    "net_right": [
                        {"formula": item["formula"], "name": item["name"],
                         "name_known": item["name_known"]}
                        for item in net.get("net_right") or []
                    ],
                    "spectator_names": net.get("spectator_names") or [],
                }
            self.assertEqual(js_result, expected, f"{case['input']} {case['options']}")


if __name__ == "__main__":
    unittest.main()
