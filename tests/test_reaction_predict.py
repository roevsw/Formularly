"""Tests for the pure-Python reaction engine.

Run from the project directory:

    python3 -m unittest discover -s tests -v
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
sys.path.insert(0, str(ROOT / "equation_editor"))

import reaction_predict as R  # noqa: E402


def conservation(result):
    totals = {}
    charge = 0
    all_terms = [
        (f, c, -1) for f, c in zip(result["reactants"], result["reactant_coefficients"])
    ] + [
        (f, c, 1) for f, c in zip(result["products"], result["product_coefficients"])
    ]
    for f, c, sign in all_terms:
        p = R.parse_formula(f)
        for el, cnt in p["elements"].items():
            totals[el] = totals.get(el, 0) + sign * c * cnt
        charge += sign * c * p["charge"]
    return totals, charge


def find_node() -> str | None:
    candidates = [os.environ.get("NODE"), shutil.which("node"), shutil.which("nodejs")]
    candidates.append(str(Path.home() / ".local" / "node" / "bin" / "node"))
    for c in candidates:
        if c and Path(c).exists():
            return c
    return None


class NotationTests(unittest.TestCase):
    def test_charges_with_numbers(self):
        for text in ("Fe2+", "Fe^2+", "Fe^{2+}"):
            p = R.parse_formula(text)
            self.assertEqual(p["elements"], {"Fe": 1}, text)
            self.assertEqual(p["charge"], 2, text)
        self.assertEqual(R.parse_formula("Fe3+")["charge"], 3)
        self.assertEqual(R.parse_formula("O2-")["charge"], -2)
        self.assertEqual(R.parse_formula("Al3+")["charge"], 3)

    def test_caret_charges(self):
        p = R.parse_formula("MnO4^-")
        self.assertEqual(p["elements"], {"Mn": 1, "O": 4})
        self.assertEqual(p["charge"], -1)
        p = R.parse_formula("\\ce{SO4^2-}")
        self.assertEqual(p["elements"], {"S": 1, "O": 4})
        self.assertEqual(p["charge"], -2)
        self.assertEqual(R.parse_formula("SO4^{2-}")["charge"], -2)
        self.assertEqual(R.parse_formula("NH4+")["charge"], 1)
        self.assertEqual(R.parse_formula("OH-")["charge"], -1)
        p = R.parse_formula("[Fe(CN)6]^3-")
        self.assertEqual(p["charge"], -3)
        self.assertEqual(p["elements"], {"Fe": 1, "C": 6, "N": 6})
        self.assertEqual(R.parse_formula("e^-")["charge"], -1)

    def test_hydrates_groups_states_isotopes(self):
        h = R.parse_formula("CuSO4·5H2O")
        self.assertEqual(h["elements"], {"Cu": 1, "S": 1, "O": 9, "H": 10})
        self.assertEqual(R.parse_formula("CuSO4.5H2O")["elements"], h["elements"])
        self.assertEqual(R.parse_formula("Al2(SO4)3")["elements"], {"Al": 2, "S": 3, "O": 12})
        self.assertEqual(R.parse_formula("K4[Fe(CN)6]")["elements"], {"K": 4, "Fe": 1, "C": 6, "N": 6})
        c = R.parse_formula("2 H2O")
        self.assertEqual(c["coefficient"], 2)
        self.assertEqual(c["formula"], "H2O")
        self.assertEqual(R.parse_formula("AgCl(s)")["phases"], ["s"])
        self.assertEqual(R.parse_formula("H2O(l)")["phases"][0], "l")
        self.assertEqual(R.parse_formula("NaCl (aq)")["phases"][0], "aq")
        self.assertEqual(R.parse_formula("^{238}U")["elements"], {"U": 1})
        self.assertEqual(R.parse_formula("Fe₂(SO₄)₃")["elements"], {"Fe": 2, "S": 3, "O": 12})
        self.assertEqual(R.parse_formula("SO₄²⁻")["charge"], -2)
        with self.assertRaises(R.ChemError):
            R.parse_formula("Xx2O")
        with self.assertRaises(R.ChemError):
            R.parse_formula("H2(O")

    def test_equation_splitting(self):
        eq = R.parse_equation("MnO4^- + Fe^2+ + H^+ -> Mn^2+ + Fe^3+ + H2O")
        self.assertEqual([r["formula"] for r in eq["reactants"]], ["MnO4^-", "Fe^2+", "H^+"])
        self.assertEqual([r["formula"] for r in eq["products"]], ["Mn^2+", "Fe^3+", "H2O"])
        compact = R.parse_equation("CH4+O2->CO2+H2O")
        self.assertEqual([r["formula"] for r in compact["reactants"]], ["CH4", "O2"])
        latex = R.parse_equation("\\ce{CaCO3 ->[\\Delta] CaO + CO2}")
        self.assertTrue(latex["conditions"]["heat"])
        cond = R.parse_equation("CaCO3 (heat)")
        self.assertTrue(cond["conditions"]["heat"])
        self.assertFalse(cond["hasArrow"])


class AcceptanceTests(unittest.TestCase):
    def test_methane_combustion(self):
        r = R.predict_products("CH4 + O2")
        self.assertEqual(r["outcome"], "reaction")
        self.assertEqual(r["equation"], "CH4 + 2O2 → CO2 + 2H2O")
        self.assertEqual(r["reaction_type"], "combustion")
        self.assertEqual(r["confidence"], "high")
        self.assertTrue(r["verified"])
        self.assertEqual(r["products"], ["CO2", "H2O"])
        self.assertEqual(r["latex"], "\\ce{CH4 + 2O2 ->[ignition] CO2 + 2H2O}")
        self.assertEqual(r["equation_with_states"], "CH4(g) + 2O2(g) → CO2(g) + 2H2O(l)")
        totals, charge = conservation(r)
        self.assertTrue(all(v == 0 for v in totals.values()))
        self.assertEqual(charge, 0)
        self.assertEqual(R.predict_products("CH4 + O2 ->")["equation"], "CH4 + 2O2 → CO2 + 2H2O")

    def test_neutralisation(self):
        r = R.predict_products("HCl + NaOH")
        self.assertEqual(r["equation"], "HCl + NaOH → NaCl + H2O")
        self.assertEqual(r["reaction_type"], "neutralisation")
        self.assertIn("acid_base", r["reaction_types"])
        self.assertEqual(r["net_ionic"]["display"], "H⁺ + OH⁻ → H₂O(l)")

    def test_single_replacement(self):
        r = R.predict_products("Zn + CuSO4")
        self.assertEqual(r["equation"], "Zn + CuSO4 → ZnSO4 + Cu")
        self.assertEqual(r["reaction_type"], "single_replacement")
        self.assertEqual(r["net_ionic"]["display"], "Zn(s) + Cu²⁺ → Zn²⁺ + Cu(s)")

    def test_precipitation_and_net_ionic(self):
        r = R.predict_products("AgNO3 + NaCl")
        self.assertEqual(r["equation"], "AgNO3 + NaCl → AgCl + NaNO3")
        self.assertEqual(r["reaction_type"], "double_replacement")
        self.assertEqual(r["equation_with_states"], "AgNO3(aq) + NaCl(aq) → AgCl(s) + NaNO3(aq)")
        self.assertIn("AgCl(s)", r["products_with_states"])
        self.assertEqual(r["net_ionic"]["display"], "Ag⁺ + Cl⁻ → AgCl(s)")
        self.assertEqual(r["net_ionic"]["equation"], "Ag^+ + Cl^- → AgCl(s)")
        self.assertEqual(r["net_ionic"]["latex"], "\\ce{Ag+ + Cl- -> AgCl(s)}")
        self.assertIn("Na⁺", r["net_ionic"]["spectator_display"])
        self.assertIn("NO₃⁻", r["net_ionic"]["spectator_display"])

    def test_sodium_water(self):
        r = R.predict_products("Na + H2O")
        self.assertEqual(r["equation"], "2Na + 2H2O → 2NaOH + H2")
        self.assertEqual(r["reaction_type"], "single_replacement")
        self.assertEqual(r["confidence"], "high")

    def test_calcium_carbonate_decomposition(self):
        for inp in ("CaCO3", "CaCO3 (heat)", "CaCO3 ->[heat]"):
            r = R.predict_products(inp)
            self.assertEqual(r["outcome"], "reaction", inp)
            self.assertEqual(r["equation"], "CaCO3 → CaO + CO2", inp)
            self.assertEqual(r["reaction_type"], "decomposition", inp)
            self.assertEqual(r["latex"], "\\ce{CaCO3 ->[\\Delta] CaO + CO2}", inp)
        self.assertEqual(R.predict_products("CaCO3", {"heat": True})["equation"], "CaCO3 → CaO + CO2")

    def test_no_reaction_copper_hcl(self):
        r = R.predict_products("Cu + HCl")
        self.assertTrue(r["ok"])
        self.assertEqual(r["outcome"], "no_reaction")
        self.assertFalse(r["predicted"])
        self.assertEqual(r["reason_code"], "metal_below_hydrogen")
        self.assertEqual(r["reaction_type"], "single_replacement")
        self.assertIn("Copper lies below hydrogen", r["explanation"])


class RuleCoverageTests(unittest.TestCase):
    def test_balance_and_rules(self):
        r = R.balance_equation("MnO4^- + Fe^2+ + H^+ -> Mn^2+ + Fe^3+ + H2O")
        self.assertEqual(r["reactant_coefficients"], [1, 5, 8])
        self.assertEqual(r["product_coefficients"], [1, 5, 4])
        self.assertTrue(r["verified"])
        self.assertTrue(r["charged"])
        h = R.balance_equation("CuSO4·5H2O -> CuSO4 + H2O")
        self.assertEqual(h["product_coefficients"], [1, 5])
        big = R.balance_equation("KMnO4 + FeSO4 + H2SO4 -> MnSO4 + Fe2(SO4)3 + K2SO4 + H2O")
        self.assertEqual(big["reactant_coefficients"], [2, 10, 8])
        bad = R.try_balance_equation("H2 + O2 -> H2O + CO2")
        self.assertFalse(bad["ok"])
        self.assertRegex(bad["error"], "no non-trivial balanced solution|positive integer coefficients")

    def test_rule_table(self):
        table = [
            ("C2H5OH + O2", {}, "C2H5OH + 3O2 → 2CO2 + 3H2O", "combustion"),
            ("Fe + O2", {}, "3Fe + 2O2 → Fe3O4", "synthesis"),
            ("2KClO3", {"heat": True}, "2KClO3 → 2KCl + 3O2", "decomposition"),
            ("H2O2", {}, "2H2O2 → 2H2O + O2", "decomposition"),
            ("2NaHCO3", {"heat": True}, "2NaHCO3 → Na2CO3 + CO2 + H2O", "decomposition"),
            ("2HgO", {"heat": True}, "2HgO → 2Hg + O2", "decomposition"),
            ("2H2O", {"electrolysis": True}, "2H2O → 2H2 + O2", "decomposition"),
            ("2KMnO4", {"heat": True}, "2KMnO4 → K2MnO4 + MnO2 + O2", "decomposition"),
            ("Zn + HCl", {}, "Zn + 2HCl → ZnCl2 + H2", "single_replacement"),
            ("Fe + CuSO4", {}, "Fe + CuSO4 → FeSO4 + Cu", "single_replacement"),
            ("Cu + AgNO3", {}, "Cu + 2AgNO3 → Cu(NO3)2 + 2Ag", "single_replacement"),
            ("Cl2 + NaBr", {}, "Cl2 + 2NaBr → 2NaCl + Br2", "single_replacement"),
            ("2HCl + Na2CO3", {}, "2HCl + Na2CO3 → 2NaCl + CO2 + H2O", "double_replacement"),
            ("FeCl3 + NaOH", {}, "FeCl3 + 3NaOH → Fe(OH)3 + 3NaCl", "double_replacement"),
            ("NH4Cl + NaOH", {}, "NH4Cl + NaOH → NaCl + NH3 + H2O", "double_replacement"),
            ("BaCl2 + Na2SO4", {}, "BaCl2 + Na2SO4 → BaSO4 + 2NaCl", "double_replacement"),
            ("MnO4^- + Fe^2+ + H^+", {}, "MnO4^- + 5Fe^2+ + 8H^+ → Mn^2+ + 5Fe^3+ + 4H2O", "redox"),
            ("Cr2O7^2- + Fe^2+ + H^+", {}, "Cr2O7^2- + 6Fe^2+ + 14H^+ → 2Cr^3+ + 6Fe^3+ + 7H2O", "redox"),
            ("MnO4^- + H2O2 + H^+", {}, "2MnO4^- + 5H2O2 + 6H^+ → 2Mn^2+ + 5O2 + 8H2O", "redox"),
            ("MnO4^- + C2O4^2- + H^+", {}, "2MnO4^- + 5C2O4^2- + 16H^+ → 2Mn^2+ + 10CO2 + 8H2O", "redox"),
            ("KMnO4 + FeSO4 + H2SO4", {}, "2KMnO4 + 10FeSO4 + 8H2SO4 → 2MnSO4 + 5Fe2(SO4)3 + K2SO4 + 8H2O", "redox"),
            ("KMnO4 + HCl", {}, "2KMnO4 + 16HCl → 2MnCl2 + 2KCl + 5Cl2 + 8H2O", "redox"),
            ("Cu + HNO3", {"dilute": True}, "3Cu + 8HNO3 → 3Cu(NO3)2 + 2NO + 4H2O", "redox"),
            ("Cu + HNO3", {"concentrated": True}, "Cu + 4HNO3 → Cu(NO3)2 + 2NO2 + 2H2O", "redox"),
            ("Cl2 + NaOH", {}, "Cl2 + 2NaOH → NaCl + NaClO + H2O", "redox"),
            ("CaC2 + H2O", {}, "CaC2 + 2H2O → Ca(OH)2 + C2H2", "hydrolysis"),
            ("CaCO3 + CO2 + H2O", {}, "CaCO3 + CO2 + H2O → Ca(HCO3)2", "synthesis"),
            ("CuSO4 + H2O", {}, "CuSO4 + 5H2O → CuSO4·5H2O", "hydration"),
        ]
        for inp, opts, eq, rtype in table:
            r = R.predict_products(inp, opts)
            self.assertEqual(r["outcome"], "reaction", f"{inp}: {r.get('reason') or r.get('error')}")
            self.assertEqual(r["equation"], eq, inp)
            self.assertEqual(r["reaction_type"], rtype, inp)
            self.assertTrue(r["verified"], inp)
            totals, charge = conservation(r)
            self.assertTrue(all(v == 0 for v in totals.values()), inp)
            self.assertEqual(charge, 0, inp)

    def test_no_reaction_and_cannot_predict(self):
        for inp in ("Cu + ZnSO4", "I2 + KBr", "NaCl + KNO3", "HCl + NaNO3", "NaOH + KCl", "Cu + H2O", "Au + O2", "CuO + H2O", "CO + H2O", "SiO2 + H2O"):
            r = R.predict_products(inp)
            self.assertEqual(r["outcome"], "no_reaction", inp)
            self.assertFalse(r["predicted"], inp)
            self.assertTrue(r["reason_code"], inp)
            self.assertGreater(len(r["explanation"]), 10, inp)
        expected_codes = {
            "CH4": "no_decomposition_rule",
            "NaCl + H2O": "dissolution_only",
            "Xe + F2": "noble_gas_chemistry",
            "C2H5OH + Na": "organic_reaction_unsupported",
            "Fe2O3 + H2O + NaCl": "no_matching_rule",
        }
        for inp, code in expected_codes.items():
            r = R.predict_products(inp)
            self.assertEqual(r["outcome"], "cannot_predict", inp)
            self.assertFalse(r["predicted"], inp)
            self.assertEqual(r["products"], [], inp)
            self.assertEqual(r["reason_code"], code, inp)
            self.assertIn("cannot be predicted", r["reason"].lower(), inp)
        bad = R.predict_products("H2 + Xx")
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["outcome"], "error")
        self.assertEqual(R.predict_products("KMnO4 + FeSO4")["reason_code"], "redox_needs_medium")
        self.assertEqual(R.predict_products("Na2CO3")["reason_code"], "stable_alkali_carbonate")

    def test_array_and_object_inputs(self):
        self.assertEqual(R.predict_products(["CH4", "O2"])["equation"], "CH4 + 2O2 → CO2 + 2H2O")
        b = R.predict_products({"reactants": ["CaCO3"], "conditions": {"heat": True}})
        self.assertEqual(b["equation"], "CaCO3 → CaO + CO2")
        c = R.predict_products({"reactants": ["Cu", "HNO3"], "conditions": {"concentrated": True}})
        self.assertEqual(c["equation"], "Cu + 4HNO3 → Cu(NO3)2 + 2NO2 + 2H2O")

    def test_net_ionic_and_solubility(self):
        r = R.net_ionic_equation("AgNO3 + NaCl -> AgCl(s) + NaNO3")
        self.assertEqual(r["display"], "Ag⁺ + Cl⁻ → AgCl(s)")
        self.assertEqual(r["spectators"], ["NO3^-", "Na^+"])
        self.assertEqual(R.net_ionic_equation("HCl + NaOH -> NaCl + H2O")["display"], "H⁺ + OH⁻ → H₂O(l)")
        self.assertEqual(R.net_ionic_equation("CaCO3 + 2HCl -> CaCl2 + CO2 + H2O")["display"], "CaCO₃(s) + 2H⁺ → Ca²⁺ + CO₂(g) + H₂O(l)")
        self.assertEqual(R.net_ionic_equation("NaCl + KNO3 -> NaNO3 + KCl")["outcome"], "no_reaction")
        self.assertFalse(R.net_ionic_equation("CH4 + 2O2 -> CO2 + 2H2O")["ionic"])
        carbonate = R.net_ionic_equation("CaCO3 -> CaO + CO2")
        self.assertFalse(carbonate["ionic"])
        self.assertEqual(carbonate["display"], "CaCO₃(s) → CaO(s) + CO₂(g)")
        oxide = R.net_ionic_equation("Na2O + CO2 -> Na2CO3")
        self.assertNotIn("O²⁻", oxide["complete_ionic"]["display"])
        self.assertIsNone(R.dissociate_species(R.parse_formula("Na2O")))
        expected = {
            "NaCl": "soluble", "AgNO3": "soluble", "NH4Cl": "soluble", "CaCO3": "insoluble",
            "AgCl": "insoluble", "BaSO4": "insoluble", "PbI2": "insoluble", "CaSO4": "slightly_soluble",
            "Ca(OH)2": "slightly_soluble", "Ag2SO4": "slightly_soluble", "KClO4": "slightly_soluble",
            "CaO": "insoluble", "Na2O": "insoluble", "Na2O2": "insoluble", "Mg3N2": "insoluble",
        }
        for f, cat in expected.items():
            self.assertEqual(R.solubility(f)["category"], cat, f)
        self.assertTrue(R.is_metal_above("Zn", "Cu"))
        self.assertFalse(R.is_metal_above("Cu", "H"))
        self.assertTrue(R.is_halogen_above("Cl2", "Br2"))
        self.assertEqual(R.to_unicode_formula("Fe^2+"), "Fe²⁺")
        self.assertEqual(R.to_unicode_formula("SO4^2-"), "SO₄²⁻")
        self.assertEqual(R.to_mhchem_formula("SO4^2-"), "SO4^2-")
        self.assertEqual(R.format_ionic({"formula": "Al", "charge": 3, "polyatomic": False}, {"formula": "SO4", "charge": -2, "polyatomic": True}), "Al2(SO4)3")
        ast = R.equation_to_ast("CH4 + 2O2 -> CO2 + 2H2O")
        self.assertEqual(ast["version"], 1)
        self.assertEqual(ast["type"], "math")
        self.assertTrue(any(n.get("template") == "arrow" for n in ast["children"] if isinstance(n, dict)))


class FixtureInvariantTests(unittest.TestCase):
    def test_every_fixture(self):
        cases = json.loads((ROOT / "tests" / "fixtures" / "reaction_cases.json").read_text(encoding="utf-8"))
        reactions = 0
        for c in cases:
            if c["op"] != "predict":
                continue
            r = R.predict_products(c["input"], c.get("options") or {})
            if r["outcome"] != "reaction" or r.get("given_products"):
                continue
            reactions += 1
            self.assertTrue(r["verified"], c["input"])
            self.assertEqual(len(r["reactants"]), len(r["reactant_coefficients"]), c["input"])
            self.assertEqual(len(r["products"]), len(r["product_coefficients"]), c["input"])
            self.assertEqual(len(r["products_with_states"]), len(r["products"]), c["input"])
            for k in r["reactant_coefficients"] + r["product_coefficients"]:
                self.assertIsInstance(k, int)
                self.assertGreater(k, 0)
            totals, charge = conservation(r)
            self.assertTrue(all(v == 0 for v in totals.values()), c["input"])
            self.assertEqual(charge, 0, c["input"])
            self.assertTrue(" → " in r["equation"] or " ⇌ " in r["equation"], c["input"])
            self.assertTrue(r["latex"].startswith("\\ce{") and r["latex"].endswith("}"), c["input"])
            self.assertEqual(r["ast"]["type"], "math", c["input"])
        self.assertGreater(reactions, 150)

    def test_generated_js_data_matches_json(self):
        json_data = json.loads((ROOT / "data" / "reaction_rules.json").read_text(encoding="utf-8"))
        self.assertEqual(R.REACTION_DATA, json_data)


class JavaScriptParityTests(unittest.TestCase):
    def test_js_and_python_agree_on_all_fixtures(self):
        node = find_node()
        if not node:
            self.skipTest("Node.js is not installed; JavaScript parity check skipped")
        cases = json.loads((ROOT / "tests" / "fixtures" / "reaction_cases.json").read_text(encoding="utf-8"))
        proc = subprocess.run([node, str(ROOT / "tests" / "fixtures" / "reaction_js_eval.mjs"), str(ROOT / "tests" / "fixtures" / "reaction_cases.json")], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        js_results = json.loads(proc.stdout)
        self.assertEqual(len(js_results), len(cases))
        for c, jsr in zip(cases, js_results):
            if c["op"] == "balance":
                pyr = R.try_balance_equation(c["input"])
            elif c["op"] == "netionic":
                pyr = R.try_net_ionic_equation(c["input"])
            else:
                pyr = R.predict_products(c["input"], c.get("options") or {})
            self.assertEqual(jsr, json.loads(json.dumps(pyr)), f"{c['op']}: {c['input']} {c.get('options') or ''}")


class StateSymbolTests(unittest.TestCase):
    """State symbols follow the physical state of the reaction medium."""

    def test_heated_solid_decompositions_label_salts_as_solids(self):
        cases = [
            (("2KClO3", {"heat": True}), "2KClO3(s) → 2KCl(s) + 3O2(g)"),
            (("KClO3", {"heat": True}), "2KClO3(s) → 2KCl(s) + 3O2(g)"),
            (("RbClO3", {"heat": True}), "2RbClO3(s) → 2RbCl(s) + 3O2(g)"),
            (("2KMnO4", {"heat": True}), "2KMnO4(s) → K2MnO4(s) + MnO2(s) + O2(g)"),
            (("CaCO3", {"heat": True}), "CaCO3(s) → CaO(s) + CO2(g)"),
            (("2NaHCO3", {"heat": True}), "2NaHCO3(s) → Na2CO3(s) + CO2(g) + H2O(l)"),
            (("Cu(OH)2", {"heat": True}), "Cu(OH)2(s) → CuO(s) + H2O(l)"),
            (("2HgO", {"heat": True}), "2HgO(s) → 2Hg(l) + O2(g)"),
            (("CuSO4·5H2O", {"heat": True}), "CuSO4·5H2O(s) → CuSO4(s) + 5H2O(g)"),
        ]
        for (inp, opts), expected in cases:
            with self.subTest(input=inp):
                r = R.predict_products(inp, opts)
                self.assertEqual(r["equation_with_states"], expected)
                self.assertNotIn("(aq)", r["equation_with_states"])

    def test_dry_synthesis_products_are_solids(self):
        cases = [
            (("Fe + Cl2", {}), "2Fe(s) + 3Cl2(g) → 2FeCl3(s)"),
            (("2Na + Cl2", {}), "2Na(s) + Cl2(g) → 2NaCl(s)"),
            (("Fe + S", {}), "Fe(s) + S(s) → FeS(s)"),
        ]
        for (inp, opts), expected in cases:
            with self.subTest(input=inp):
                self.assertEqual(R.predict_products(inp, opts)["equation_with_states"], expected)

    def test_aqueous_reactions_keep_aqueous_salts(self):
        cases = [
            (("AgNO3 + NaCl", {}), "AgNO3(aq) + NaCl(aq) → AgCl(s) + NaNO3(aq)"),
            (("Zn + HCl", {}), "Zn(s) + 2HCl(aq) → ZnCl2(aq) + H2(g)"),
            (("CaCO3 + CO2 + H2O", {}), "CaCO3(s) + CO2(g) + H2O(l) → Ca(HCO3)2(aq)"),
            (("NaH + H2O", {}), "NaH(s) + H2O(l) → NaOH(aq) + H2(g)"),
        ]
        for (inp, opts), expected in cases:
            with self.subTest(input=inp):
                self.assertEqual(R.predict_products(inp, opts)["equation_with_states"], expected)

    def test_state_for_reference_and_ambient_fallback(self):
        self.assertEqual(R.state_for("KCl"), "s")
        self.assertEqual(R.state_for("RbCl"), "s")
        self.assertEqual(R.state_for("KClO4"), "s")
        self.assertEqual(R.state_for("K2MnO4"), "s")
        self.assertEqual(R.state_for("FeCl3"), "s")
        self.assertEqual(R.state_for("CuSO4·5H2O"), "s")
        self.assertEqual(R.state_for("Na2O2"), "s")
        self.assertEqual(R.state_for("Hg"), "l")
        self.assertEqual(R.state_for("Br2"), "l")
        self.assertEqual(R.state_for("O2"), "g")
        self.assertIsNone(R.state_for("Na+"))

    def test_balance_or_predict_predicts_and_balances_reactants(self):
        expected = {
            "CH4 + O2": "CH4 + 2O2 → CO2 + 2H2O",
            "HCl + NaOH": "HCl + NaOH → NaCl + H2O",
            "Zn + CuSO4": "Zn + CuSO4 → ZnSO4 + Cu",
            "AgNO3 + NaCl": "AgNO3 + NaCl → AgCl + NaNO3",
            "Na + H2O": "2Na + 2H2O → 2NaOH + H2",
            "CaCO3": "CaCO3 → CaO + CO2",
        }
        for text, equation in expected.items():
            with self.subTest(input=text):
                result = R.balance_or_predict(text)
                self.assertEqual(result["equation"], equation)
                self.assertTrue(result["predictedProducts"])
                self.assertTrue(result["reactants"])
                self.assertTrue(result["products"])
        complete = R.balance_or_predict("H2 + O2 -> H2O")
        self.assertEqual(complete["equation"], "2H2 + O2 → 2H2O")
        self.assertFalse(complete["predictedProducts"])
        no_reaction = R.balance_or_predict("Cu + HCl")
        self.assertEqual(no_reaction["outcome"], "no_reaction")
        with self.assertRaises(R.ChemError) as caught:
            R.balance_or_predict("Zz + Qq")
        self.assertIn("Could not", str(caught.exception))
        with self.assertRaises(R.ChemError):
            R.balance_or_predict("-> H2O")


if __name__ == "__main__":
    unittest.main()
