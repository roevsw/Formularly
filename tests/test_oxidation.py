"""Tests for the pure-Python oxidation-state and redox engine.

Mirrors tests/oxidation.test.mjs and adds a cross-language parity test that
runs the JavaScript module through Node when Node is available.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor import oxidation as O  # noqa: E402

HERE = Path(__file__).resolve().parent
PARITY = json.loads((ROOT / "tests" / "fixtures" / "oxidation_parity_cases.json").read_text(encoding="utf-8"))
REFERENCE_JSON = json.loads((ROOT / "data" / "oxidation_reference.json").read_text(encoding="utf-8"))


def ox(formula):
    r = O.assign_oxidation_states(formula)
    assert r.get("ok"), f"assign_oxidation_states({formula}) failed: {r.get('error')}"
    assert r["sum"]["ok"], f"sum check failed for {formula}"
    return r


def has_site(result, element, exact, count):
    return any(s["element"] == element and s["exact"] == exact and s["count"] == count for s in result["sites"])


class OxidationTests(unittest.TestCase):
    def test_reference_data_consistent(self):
        self.assertEqual(O.REFERENCE, REFERENCE_JSON)
        ref = O.REFERENCE
        self.assertEqual(ref["version"], "1.0.0")
        self.assertEqual(len(ref["elements"]), 118)
        self.assertEqual(len(set(ref["elements"])), 118)
        self.assertIn("Og", ref["elements"])
        self.assertGreaterEqual(len(ref["sources"]), 3)
        joined = " ".join(s["source"] for s in ref["sources"])
        for word in ("IUPAC", "CRC", "Pauling"):
            self.assertIn(word, joined)
        self.assertIn("MIT", ref["licence"])
        for el in ("H", "C", "N", "O", "F", "S", "Cl", "Fe", "Mn", "U"):
            self.assertIsInstance(ref["electronegativity"][el], (int, float))
        for entry in ref["ions"] + ref["specialSpecies"] + ref["organicFixed"]:
            total = sum(Fraction(v) * entry["elements"][el] for el, v in entry["states"].items())
            self.assertEqual(total, Fraction(entry.get("charge", 0)), entry["formula"])

    def test_formula_parser(self):
        for f in ("Fe2+", "Fe^2+", "Fe^{2+}", "Fe 2+", "Fe²⁺"):
            p = O.parse_formula(f)
            self.assertTrue(p["ok"], f)
            self.assertEqual(p["elements"], {"Fe": 1}, f)
            self.assertEqual(p["charge"], 2, f)
        for f in ("MnO4^-", "MnO4-", "\\ce{MnO4^-}", "MnO₄⁻"):
            p = O.parse_formula(f)
            self.assertTrue(p["ok"], f)
            self.assertEqual(p["elements"], {"Mn": 1, "O": 4}, f)
            self.assertEqual(p["charge"], -1, f)
        for f in ("SO4^2-", "SO4^{2-}", "SO4 2-", "SO₄²⁻"):
            p = O.parse_formula(f)
            self.assertEqual(p["charge"], -2, f)
            self.assertEqual(p["elements"], {"S": 1, "O": 4}, f)
        self.assertEqual(O.parse_formula("[Fe(CN)6]^3-")["elements"], {"Fe": 1, "C": 6, "N": 6})
        self.assertEqual(O.parse_formula("[Fe(CN)6]^3-")["charge"], -3)
        self.assertEqual(O.parse_formula("[Fe(CN)6]3-")["charge"], -3)
        self.assertEqual(O.parse_formula("K3[Fe(CN)6]")["elements"], {"K": 3, "Fe": 1, "C": 6, "N": 6})
        self.assertEqual(O.parse_formula("Ca3(PO4)2")["elements"], {"Ca": 3, "P": 2, "O": 8})
        self.assertEqual(O.parse_formula("NH4+")["elements"], {"N": 1, "H": 4})
        self.assertEqual(O.parse_formula("NH4+")["charge"], 1)
        self.assertEqual(O.parse_formula("H3O+")["elements"], {"H": 3, "O": 1})
        self.assertEqual(O.parse_formula("H3O+")["charge"], 1)
        for f in ("CuSO4·5H2O", "CuSO4.5H2O"):
            self.assertEqual(O.parse_formula(f)["elements"], {"Cu": 1, "S": 1, "O": 9, "H": 10})
            self.assertEqual(O.parse_formula(f)["charge"], 0)
        hydrated = O.parse_formula("Fe2+(aq)")
        self.assertEqual(hydrated["charge"], 2)
        self.assertEqual(hydrated["state"], "aq")
        self.assertEqual(O.parse_formula("2H2O")["coefficient"], 2)
        self.assertEqual(O.parse_formula("5Fe2+")["coefficient"], 5)
        self.assertEqual(O.parse_formula("e-")["charge"], -1)
        self.assertEqual(O.parse_formula("e^-")["charge"], -1)
        self.assertEqual(O.parse_formula("2e-")["coefficient"], 2)
        self.assertEqual(O.parse_formula("I3-")["elements"], {"I": 3})
        self.assertEqual(O.parse_formula("I3-")["charge"], -1)
        self.assertEqual(O.parse_formula("Br3-")["elements"], {"Br": 3})
        self.assertEqual(O.parse_formula("Br3-")["charge"], -1)
        self.assertEqual(O.parse_formula("^{238}_{92}U")["elements"], {"U": 1})
        self.assertEqual(O.parse_formula("[238U]")["elements"], {"U": 1})
        bad = O.parse_formula("Xx2+")
        self.assertFalse(bad["ok"])
        self.assertIn("Unknown element", bad["error"])
        self.assertFalse(O.parse_formula("")["ok"])

    def test_oxidation_states_core(self):
        r = ox("KMnO4")
        self.assertEqual(r["oxidationStatesExact"], {"K": "1", "Mn": "7", "O": "-2"})
        self.assertEqual(r["oxidationStates"]["Mn"], 7)
        self.assertEqual(r["sum"], {"computed": 0, "exact": "0", "charge": 0, "ok": True})
        self.assertTrue(has_site(r, "Mn", "7", 1))
        self.assertTrue(has_site(r, "O", "-2", 4))
        self.assertEqual(O.format_oxidation_states("KMnO4"), "K: +1, Mn: +7, O: -2")

        expected = {
            "H2O": {"H": "1", "O": "-2"},
            "H2O2": {"H": "1", "O": "-1"},
            "Na2O2": {"Na": "1", "O": "-1"},
            "KO2": {"K": "1", "O": "-1/2"},
            "KO3": {"K": "1", "O": "-1/3"},
            "OF2": {"F": "-1", "O": "2"},
            "O2F2": {"F": "-1", "O": "1"},
            "H2SO4": {"H": "1", "O": "-2", "S": "6"},
            "Fe2(SO4)3": {"Fe": "3", "O": "-2", "S": "6"},
            "ClO4^-": {"Cl": "7", "O": "-2"},
            "ClO3^-": {"Cl": "5", "O": "-2"},
            "ClO2^-": {"Cl": "3", "O": "-2"},
            "ClO^-": {"Cl": "1", "O": "-2"},
            "ClO2": {"Cl": "4", "O": "-2"},
            "Cr2O7^2-": {"Cr": "6", "O": "-2"},
            "MnO4^2-": {"Mn": "6", "O": "-2"},
            "MnO4^-": {"Mn": "7", "O": "-2"},
            "Fe2+": {"Fe": "2"},
            "Fe^2+": {"Fe": "2"},
            "Fe^{2+}": {"Fe": "2"},
            "Fe3+": {"Fe": "3"},
            "FeS2": {"Fe": "2", "S": "-1"},
            "CuSO4·5H2O": {"Cu": "2", "H": "1", "O": "-2", "S": "6"},
            "K3[Fe(CN)6]": {"C": "2", "Fe": "3", "K": "1", "N": "-3"},
            "K4[Fe(CN)6]": {"C": "2", "Fe": "2", "K": "1", "N": "-3"},
            "[Cu(NH3)4]^2+": {"Cu": "2", "H": "1", "N": "-3"},
            "Hg2^2+": {"Hg": "1"},
            "N3^-": {"N": "-1/3"},
            "O2": {"O": "0"},
            "O2^-": {"O": "-1/2"},
            "O2^2-": {"O": "-1"},
            "UO2^2+": {"O": "-2", "U": "6"},
            "UO2": {"O": "-2", "U": "4"},
            "CH3NO2": {"C": "-2", "H": "1", "N": "3", "O": "-2"},
            "HCN": {"C": "2", "H": "1", "N": "-3"},
            "NaBH4": {"B": "3", "H": "-1", "Na": "1"},
            "LiAlH4": {"Al": "3", "H": "-1", "Li": "1"},
            "SiH4": {"H": "-1", "Si": "4"},
            "PH3": {"H": "1", "P": "-3"},
            "CaC2": {"C": "-1", "Ca": "2"},
            "ZnO2": {"O": "-1", "Zn": "2"},
        }
        for formula, states in expected.items():
            self.assertEqual(ox(formula)["oxidationStatesExact"], states, formula)

        nh4no3 = ox("NH4NO3")
        self.assertTrue(has_site(nh4no3, "N", "-3", 1))
        self.assertTrue(has_site(nh4no3, "N", "5", 1))
        self.assertEqual(nh4no3["oxidationStatesExact"]["N"], "1")
        fe3o4 = ox("Fe3O4")
        self.assertEqual(fe3o4["oxidationStatesExact"]["Fe"], "8/3")
        self.assertTrue(has_site(fe3o4, "Fe", "2", 1))
        self.assertTrue(has_site(fe3o4, "Fe", "3", 2))
        pb3o4 = ox("Pb3O4")
        self.assertEqual(pb3o4["oxidationStatesExact"]["Pb"], "8/3")
        self.assertTrue(has_site(pb3o4, "Pb", "2", 2))
        self.assertTrue(has_site(pb3o4, "Pb", "4", 1))
        u3o8 = ox("U3O8")
        self.assertTrue(has_site(u3o8, "U", "4", 1))
        self.assertTrue(has_site(u3o8, "U", "6", 2))
        s2o3 = ox("Na2S2O3")
        self.assertEqual(s2o3["oxidationStatesExact"]["S"], "2")
        self.assertTrue(has_site(s2o3, "S", "5", 1))
        self.assertTrue(has_site(s2o3, "S", "-1", 1))
        s2o8 = ox("S2O8^2-")
        self.assertEqual(s2o8["oxidationStatesExact"]["S"], "6")
        self.assertTrue(has_site(s2o8, "O", "-1", 2))
        self.assertTrue(has_site(s2o8, "O", "-2", 6))
        prussian = ox("Fe4[Fe(CN)6]3")
        self.assertTrue(has_site(prussian, "Fe", "3", 4))
        self.assertTrue(has_site(prussian, "Fe", "2", 3))
        ethanol = ox("CH3CH2OH")
        self.assertTrue(has_site(ethanol, "C", "-3", 1))
        self.assertTrue(has_site(ethanol, "C", "-1", 1))
        self.assertEqual(ethanol["oxidationStatesExact"]["C"], "-2")
        acetic = ox("CH3COOH")
        self.assertTrue(has_site(acetic, "C", "-3", 1))
        self.assertTrue(has_site(acetic, "C", "3", 1))
        self.assertEqual(acetic["oxidationStatesExact"]["C"], "0")
        self.assertEqual(ox("C6H5OH")["oxidationStatesExact"]["C"], "-2/3")

    def test_oxidation_state_invariants_corpus(self):
        count = 0
        for formula in PARITY["assign"]:
            r = O.assign_oxidation_states(formula)
            self.assertTrue(r.get("ok"), formula)
            self.assertTrue(r["sum"]["ok"], formula)
            self.assertEqual(r["sum"]["exact"], str(r["sum"]["charge"]), formula)
            total_atoms = 0
            total_state = Fraction(0)
            for s in r["sites"]:
                total_atoms += s["count"]
                total_state += Fraction(s["exact"]) * s["count"]
            self.assertEqual(total_atoms, sum(r["elements"].values()), formula)
            self.assertEqual(total_state, Fraction(r["charge"]), formula)
            count += 1
        self.assertGreaterEqual(count, 200)
        self.assertFalse(O.assign_oxidation_states("Xx")["ok"])
        self.assertFalse(O.assign_oxidation_states("")["ok"])

    def test_redox_analysis(self):
        cases = [
            ("Zn + CuSO4 -> ZnSO4 + Cu", 2, ["Zn"], ["Cu"], "CuSO4", "Zn"),
            ("MnO4^- + 5Fe^2+ + 8H^+ -> Mn^2+ + 5Fe^3+ + 4H2O", 5, ["Fe"], ["Mn"], "MnO4^-", "Fe^2+"),
            ("Cr2O7^2- + 6Fe^2+ + 14H^+ -> 2Cr^3+ + 6Fe^3+ + 7H2O", 6, ["Fe"], ["Cr"], "Cr2O7^2-", "Fe^2+"),
            ("Fe2O3 + 3CO -> 2Fe + 3CO2", 6, ["C"], ["Fe"], "Fe2O3", "CO"),
            ("Cl2 + 2NaOH -> NaCl + NaClO + H2O", 1, ["Cl"], ["Cl"], "Cl2", "Cl2"),
            ("2H2O2 -> 2H2O + O2", 2, ["O"], ["O"], "H2O2", "H2O2"),
            ("2KClO3 -> 2KCl + 3O2", 12, ["O"], ["Cl"], "KClO3", "KClO3"),
            ("2Na + 2H2O -> 2NaOH + H2", 2, ["Na"], ["H"], "H2O", "Na"),
            ("Zn + 2HCl -> ZnCl2 + H2", 2, ["Zn"], ["H"], "HCl", "Zn"),
            ("2FeCl3 + 2KI -> 2FeCl2 + 2KCl + I2", 2, ["I"], ["Fe"], "FeCl3", "KI"),
            ("SO2 + 2H2S -> 3S + 2H2O", 4, ["S"], ["S"], "SO2", "H2S"),
            ("3Cu + 8HNO3 -> 3Cu(NO3)2 + 2NO + 4H2O", 6, ["Cu"], ["N"], "HNO3", "Cu"),
            ("2MnO4^- + 5H2O2 + 6H^+ -> 2Mn^2+ + 5O2 + 8H2O", 10, ["O"], ["Mn"], "MnO4^-", "H2O2"),
            ("2Al + 2NaOH + 6H2O -> 2Na[Al(OH)4] + 3H2", 6, ["Al"], ["H"], "H2O", "Al"),
            ("Cu + 4HNO3 -> Cu(NO3)2 + 2NO2 + 2H2O", 2, ["Cu"], ["N"], "HNO3", "Cu"),
            ("Fe + S -> FeS", 2, ["Fe"], ["S"], "S", "Fe"),
            ("2Na2O2 + 2H2O -> 4NaOH + O2", 2, ["O"], ["O"], "Na2O2", "Na2O2"),
        ]
        for eq, e, ox_el, red_el, ox_agent, red_agent in cases:
            a = O.analyze_redox(eq)
            self.assertTrue(a.get("ok"), eq)
            self.assertTrue(a["balanced"], eq)
            self.assertTrue(a["isRedox"], eq)
            self.assertEqual(a["electronsTransferredExact"], str(e), eq)
            self.assertEqual(a["oxidisedElements"], ox_el, eq)
            self.assertEqual(a["reducedElements"], red_el, eq)
            self.assertTrue(a["electronBalance"]["balanced"], eq)
            self.assertEqual([x["formula"] for x in a["oxidisingAgents"]], [ox_agent], eq)
            self.assertEqual([x["formula"] for x in a["reducingAgents"]], [red_agent], eq)
            for t in a["transitions"]:
                self.assertGreater(float(t["atomsExact"]), 0, eq)
                self.assertGreater(float(t["electronsExact"]), 0, eq)
        for eq in ("HCl + NaOH -> NaCl + H2O", "AgNO3 + NaCl -> AgCl + NaNO3", "CaCO3 -> CaO + CO2"):
            a = O.analyze_redox(eq)
            self.assertTrue(a["ok"], eq)
            self.assertFalse(a["isRedox"], eq)
            self.assertEqual(a["electronsTransferredExact"], "0", eq)
            self.assertEqual(a["transitions"], [], eq)
        unbalanced = O.analyze_redox("H2 + O2 -> H2O")
        self.assertTrue(unbalanced["ok"])
        self.assertFalse(unbalanced["balanced"])
        self.assertFalse(O.analyze_redox("not an equation")["ok"])

    def test_balance_chemical_equation(self):
        cases = [
            ("CH4 + O2 -> CO2 + H2O", "CH4 + 2O2 -> CO2 + 2H2O", [1, 2, 1, 2]),
            ("C3H8 + O2 -> CO2 + H2O", "C3H8 + 5O2 -> 3CO2 + 4H2O", [1, 5, 3, 4]),
            ("Fe2O3 + CO -> Fe + CO2", "Fe2O3 + 3CO -> 2Fe + 3CO2", [1, 3, 2, 3]),
            ("Cu + HNO3 -> Cu(NO3)2 + NO + H2O", "3Cu + 8HNO3 -> 3Cu(NO3)2 + 2NO + 4H2O", [3, 8, 3, 2, 4]),
            ("KMnO4 + HCl -> KCl + MnCl2 + Cl2 + H2O", "2KMnO4 + 16HCl -> 2KCl + 2MnCl2 + 5Cl2 + 8H2O", [2, 16, 2, 2, 5, 8]),
            ("K2Cr2O7 + HCl -> KCl + CrCl3 + Cl2 + H2O", "K2Cr2O7 + 14HCl -> 2KCl + 2CrCl3 + 3Cl2 + 7H2O", [1, 14, 2, 2, 3, 7]),
            ("Ca(OH)2 + H3PO4 -> Ca3(PO4)2 + H2O", "3Ca(OH)2 + 2H3PO4 -> Ca3(PO4)2 + 6H2O", [3, 2, 1, 6]),
            ("NH4NO3 -> N2O + H2O", "NH4NO3 -> N2O + 2H2O", [1, 1, 2]),
            ("MnO4- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O", "MnO4- + 5Fe2+ + 8H+ -> Mn2+ + 5Fe3+ + 4H2O", [1, 5, 8, 1, 5, 4]),
            ("C2O4^2- + MnO4^- + H+ -> CO2 + Mn^2+ + H2O", "5C2O4^2- + 2MnO4^- + 16H+ -> 10CO2 + 2Mn^2+ + 8H2O", [5, 2, 16, 10, 2, 8]),
            ("S2O3^2- + I2 -> S4O6^2- + I^-", "2S2O3^2- + I2 -> S4O6^2- + 2I^-", [2, 1, 1, 2]),
            ("Na + H2O -> NaOH + H2", "2Na + 2H2O -> 2NaOH + H2", [2, 2, 2, 1]),
            ("CaCO3 -> CaO + CO2", "CaCO3 -> CaO + CO2", [1, 1, 1]),
            ("AgNO3 + NaCl -> AgCl(s) + NaNO3", "AgNO3 + NaCl -> AgCl(s) + NaNO3", [1, 1, 1, 1]),
            ("Fe3O4 + CO -> Fe + CO2", "Fe3O4 + 4CO -> 3Fe + 4CO2", [1, 4, 3, 4]),
            ("KClO3 -> KCl + O2", "2KClO3 -> 2KCl + 3O2", [2, 2, 3]),
            ("H2O2 -> H2O + O2", "2H2O2 -> O2 + 2H2O", [2, 2, 1]),
            ("P4O10 + H2O -> H3PO4", "P4O10 + 6H2O -> 4H3PO4", [1, 6, 4]),
            ("C2H5OH + O2 -> CO2 + H2O", "C2H5OH + 3O2 -> 2CO2 + 3H2O", [1, 3, 2, 3]),
            ("C6H12O6 + O2 -> CO2 + H2O", "C6H12O6 + 6O2 -> 6CO2 + 6H2O", [1, 6, 6, 6]),
            ("FeS2 + O2 -> Fe2O3 + SO2", "4FeS2 + 11O2 -> 2Fe2O3 + 8SO2", [4, 11, 2, 8]),
            ("NH3 + O2 -> NO + H2O", "4NH3 + 5O2 -> 4NO + 6H2O", [4, 5, 4, 6]),
            ("NH3 + O2 -> N2 + H2O", "4NH3 + 3O2 -> 2N2 + 6H2O", [4, 3, 2, 6]),
        ]
        for inp, expected, coeffs in cases:
            r = O.balance_chemical_equation(inp)
            self.assertTrue(r.get("ok"), inp)
            self.assertEqual(r["equation"], expected, inp)
            self.assertEqual(r["coefficients"], coeffs, inp)
            self.assertTrue(r["verified"], inp)
            self.assertEqual(r["latex"], "\\ce{" + expected + "}", inp)
            for el in r["atoms"]:
                self.assertTrue(r["atoms"][el]["ok"], f"{inp} {el}")
            self.assertTrue(r["charge"]["ok"], inp)
        self.assertEqual(O.balance_chemical_equation("CaCO3 ->[heat] CaO + CO2")["equation"], "CaCO3 ->[heat] CaO + CO2")
        self.assertEqual(O.balance_chemical_equation("CH4 + 2O2 ->[ignition][Δ] CO2 + 2H2O")["equation"], "CH4 + 2O2 ->[ignition][Δ] CO2 + 2H2O")
        self.assertFalse(O.balance_chemical_equation("H2 + O2 ->")["ok"])
        self.assertFalse(O.balance_chemical_equation("H2 -> O2")["ok"])

    def test_half_reactions(self):
        cases = [
            ("MnO4^- -> Mn^2+", "acidic", "MnO4^- + 8H^+ + 5e^- -> Mn^2+ + 4H2O", "reduction", 5),
            ("MnO4^- -> Mn^2+", "basic", "MnO4^- + 4H2O + 5e^- -> Mn^2+ + 8OH^-", "reduction", 5),
            ("Cr2O7^2- -> Cr^3+", "acidic", "Cr2O7^2- + 14H^+ + 6e^- -> 2Cr^3+ + 7H2O", "reduction", 6),
            ("Cr2O7^2- -> Cr^3+", "basic", "Cr2O7^2- + 7H2O + 6e^- -> 2Cr^3+ + 14OH^-", "reduction", 6),
            ("MnO4^- -> MnO2", "basic", "MnO4^- + 2H2O + 3e^- -> MnO2 + 4OH^-", "reduction", 3),
            ("O2 -> H2O", "acidic", "O2 + 4H^+ + 4e^- -> 2H2O", "reduction", 4),
            ("NO3^- -> NO", "acidic", "NO3^- + 4H^+ + 3e^- -> NO + 2H2O", "reduction", 3),
            ("H2O2 -> H2O", "acidic", "H2O2 + 2H^+ + 2e^- -> 2H2O", "reduction", 2),
            ("Cl2 -> Cl^-", "acidic", "Cl2 + 2e^- -> 2Cl^-", "reduction", 2),
            ("MnO4^- -> MnO4^2-", "basic", "MnO4^- + e^- -> MnO4^2-", "reduction", 1),
            ("S2O8^2- -> SO4^2-", "acidic", "S2O8^2- + 2e^- -> 2SO4^2-", "reduction", 2),
            ("Fe^2+ -> Fe^3+", "acidic", "Fe^2+ -> Fe^3+ + e^-", "oxidation", 1),
            ("Zn -> Zn^2+", "acidic", "Zn -> Zn^2+ + 2e^-", "oxidation", 2),
            ("H2 -> H^+", "acidic", "H2 -> 2H^+ + 2e^-", "oxidation", 2),
            ("H2O2 -> O2", "acidic", "H2O2 -> O2 + 2H^+ + 2e^-", "oxidation", 2),
            ("SO3^2- -> SO4^2-", "basic", "SO3^2- + 2OH^- -> SO4^2- + H2O + 2e^-", "oxidation", 2),
            ("Cl2 -> ClO^-", "basic", "Cl2 + 4OH^- -> 2ClO^- + 2H2O + 2e^-", "oxidation", 2),
            ("NO2^- -> NO3^-", "acidic", "NO2^- + H2O -> NO3^- + 2H^+ + 2e^-", "oxidation", 2),
            ("NO2^- -> NO3^-", "basic", "NO2^- + 2OH^- -> NO3^- + H2O + 2e^-", "oxidation", 2),
            ("NH4^+ -> NO3^-", "acidic", "NH4^+ + 3H2O -> NO3^- + 10H^+ + 8e^-", "oxidation", 8),
            ("IO3^- -> I2", "acidic", "2IO3^- + 12H^+ + 10e^- -> I2 + 6H2O", "reduction", 10),
        ]
        for inp, medium, expected, htype, electrons in cases:
            r = O.balance_half_reaction(inp, {"medium": medium})
            self.assertTrue(r.get("ok"), f"{inp} {medium}: {r.get('error')}")
            self.assertEqual(r["equation"], expected, f"{inp} {medium}")
            self.assertEqual(r["type"], htype, f"{inp} {medium}")
            self.assertEqual(r["electronsExact"], str(electrons), f"{inp} {medium}")
            self.assertTrue(r["verified"], f"{inp} {medium}")
            self.assertTrue(r["acidic"]["verified"], f"{inp} acidic form")
            self.assertTrue(r["basic"]["verified"], f"{inp} basic form")
            self.assertEqual(r["latex"], "\\ce{" + r["equation"] + "}")
        fes2 = O.balance_half_reaction("FeS2 -> Fe^3+ + SO4^2-", {"medium": "acidic"})
        self.assertTrue(fes2["ok"])
        self.assertEqual(fes2["type"], "oxidation")
        self.assertEqual(fes2["electronsExact"], "15")
        self.assertTrue(fes2["verified"])
        both = O.balance_half_reaction("MnO4^- + Fe^2+ -> Mn^2+ + Fe^3+", {"medium": "acidic"})
        self.assertFalse(both["ok"])
        self.assertFalse(O.balance_half_reaction("no arrow", {"medium": "acidic"})["ok"])
        self.assertFalse(O.balance_half_reaction("Fe^2+ -> Fe^3+", {"medium": "neutral"})["ok"])

    def test_combine_half_reactions(self):
        cases = [
            ("Fe^2+ -> Fe^3+", "MnO4^- -> Mn^2+", "acidic", "5Fe^2+ + MnO4^- + 8H^+ -> 5Fe^3+ + Mn^2+ + 4H2O", 5),
            ("Zn -> Zn^2+", "Cu^2+ -> Cu", "acidic", "Zn + Cu^2+ -> Zn^2+ + Cu", 2),
            ("Cr2O7^2- -> Cr^3+", "Fe^2+ -> Fe^3+", "acidic", "6Fe^2+ + Cr2O7^2- + 14H^+ -> 6Fe^3+ + 2Cr^3+ + 7H2O", 6),
            ("SO3^2- -> SO4^2-", "MnO4^- -> MnO2", "basic", "3SO3^2- + 2MnO4^- + H2O -> 3SO4^2- + 2MnO2 + 2OH^-", 6),
            ("Cl2 -> ClO^-", "Cl2 -> Cl^-", "basic", "Cl2 + 2OH^- -> ClO^- + Cl^- + H2O", 1),
        ]
        for a, b, medium, expected, e in cases:
            r = O.combine_half_reactions(a, b, {"medium": medium})
            self.assertTrue(r.get("ok"), f"{a} + {b}: {r.get('error')}")
            self.assertEqual(r["equation"], expected)
            self.assertTrue(r["verified"])
            self.assertEqual(r["electronsTransferredExact"], str(e))
            self.assertEqual(r["latex"], "\\ce{" + expected + "}")
        swapped = O.combine_half_reactions("MnO4^- -> Mn^2+", "Fe^2+ -> Fe^3+", {"medium": "acidic"})
        self.assertTrue(swapped["ok"])
        self.assertEqual(swapped["equation"], "5Fe^2+ + MnO4^- + 8H^+ -> 5Fe^3+ + Mn^2+ + 4H2O")
        ox_half = O.balance_half_reaction("Fe^2+ -> Fe^3+", {"medium": "acidic"})
        red_half = O.balance_half_reaction("MnO4^- -> Mn^2+", {"medium": "acidic"})
        combined = O.combine_half_reactions(ox_half, red_half, {"medium": "acidic"})
        self.assertEqual(combined["equation"], "5Fe^2+ + MnO4^- + 8H^+ -> 5Fe^3+ + Mn^2+ + 4H2O")
        self.assertFalse(O.combine_half_reactions("Zn -> Zn^2+", "Fe^2+ -> Fe^3+", {"medium": "acidic"})["ok"])

    def test_balance_redox_equation(self):
        cases = [
            ("H2O2 + MnO4^- + H+ -> Mn^2+ + O2 + H2O", "acidic", "5H2O2 + 2MnO4^- + 6H^+ -> 5O2 + 2Mn^2+ + 8H2O", "half-reactions"),
            ("MnO4^- + Fe2+ + H+ -> Mn^2+ + Fe3+ + H2O", "acidic", "5Fe2+ + MnO4^- + 8H^+ -> 5Fe3+ + Mn^2+ + 4H2O", "half-reactions"),
            ("Cr2O7^2- + Fe2+ + H^+ -> Cr^3+ + Fe^3+ + H2O", "acidic", "6Fe2+ + Cr2O7^2- + 14H^+ -> 6Fe^3+ + 2Cr^3+ + 7H2O", "half-reactions"),
            ("CH4 + O2 -> CO2 + H2O", "acidic", "CH4 + 2O2 -> CO2 + 2H2O", "half-reactions"),
            ("C2H4 + O2 -> CO2 + H2O", "acidic", "C2H4 + 3O2 -> 2CO2 + 2H2O", "half-reactions"),
            ("Fe2O3 + CO -> Fe + CO2", "acidic", "3CO + Fe2O3 -> 3CO2 + 2Fe", "half-reactions"),
            ("Zn + Cu^2+ -> Zn^2+ + Cu", "acidic", "Zn + Cu^2+ -> Zn^2+ + Cu", "half-reactions"),
            ("MnO4^- + SO3^2- + H2O -> MnO2 + SO4^2- + OH^-", "basic", "3SO3^2- + 2MnO4^- + H2O -> 3SO4^2- + 2MnO2 + 2OH^-", "half-reactions"),
            ("H2O2 -> H2O + O2", "acidic", "2H2O2 -> O2 + 2H2O", "half-reactions"),
            ("C2O4^2- + MnO4^- + H^+ -> CO2 + Mn^2+ + H2O", "acidic", "5C2O4^2- + 2MnO4^- + 16H^+ -> 10CO2 + 2Mn^2+ + 8H2O", "half-reactions"),
            ("Cu + HNO3 -> Cu(NO3)2 + NO + H2O", "acidic", "3Cu + 8HNO3 -> 3Cu(NO3)2 + 2NO + 4H2O", "linear-system"),
            ("KMnO4 + HCl -> KCl + MnCl2 + Cl2 + H2O", "acidic", "2KMnO4 + 16HCl -> 2KCl + 2MnCl2 + 5Cl2 + 8H2O", "linear-system"),
            ("Cl2 + NaOH -> NaCl + NaClO + H2O", "basic", "Cl2 + 2NaOH -> NaCl + NaClO + H2O", "linear-system"),
        ]
        for inp, medium, expected, method in cases:
            r = O.balance_redox_equation(inp, {"medium": medium})
            self.assertTrue(r.get("ok"), f"{inp}: {r.get('error')}")
            self.assertEqual(r["equation"], expected, inp)
            self.assertEqual(r["method"], method, inp)
            self.assertTrue(r["verified"], inp)
            self.assertTrue(r["analysis"]["isRedox"], inp)
            self.assertTrue(r["analysis"]["electronBalance"]["balanced"], inp)
            self.assertEqual(r["latex"], "\\ce{" + r["equation"] + "}", inp)
            for t in r["analysis"]["transitions"]:
                self.assertGreater(float(t["electronsExact"]), 0, inp)
        r = O.balance_redox_equation("MnO4^- + Fe2+ + H+ -> Mn^2+ + Fe3+ + H2O", {"medium": "acidic"})
        self.assertTrue(r["halfReactions"]["ok"])
        self.assertTrue(r["halfReactions"]["matchesInput"])
        self.assertEqual(r["halfReactions"]["oxidation"]["equation"], "Fe2+ -> Fe3+ + e^-")
        self.assertEqual(r["halfReactions"]["equation"], r["equation"])
        cu = O.balance_redox_equation("Cu + HNO3 -> Cu(NO3)2 + NO + H2O", {"medium": "acidic"})
        self.assertIsNone(cu["halfReactions"])
        self.assertRegex(cu["halfReactionsError"], r"net ionic|half-reaction")
        stateful = O.balance_redox_equation(
            "MnO4^-(aq) + Fe2+(aq) + H+(aq) -> Mn2+(aq) + Fe3+(aq) + H2O(l)", {"medium": "acidic"}
        )
        self.assertTrue(stateful["ok"])
        self.assertIn("(aq)", stateful["equation"])
        self.assertFalse(O.balance_redox_equation("nonsense", {"medium": "acidic"})["ok"])
        self.assertFalse(O.balance_redox_equation("H2 + O2 -> H2O", {"medium": "neutral"})["ok"])

    def test_derive_half_reactions(self):
        for eq, medium in PARITY["derive"]:
            d = O.derive_half_reactions(eq, medium)
            if eq.startswith("Cl2 + 2NaOH"):
                self.assertFalse(d["ok"])
                self.assertRegex(d["error"], r"net ionic|half-reaction")
            else:
                self.assertTrue(d.get("ok"), f"{eq}: {d.get('error')}")
                self.assertTrue(d["matchesInput"], eq)
                self.assertTrue(d["verified"], eq)
                self.assertIn("->", d["oxidation"]["input"])
                self.assertIn("->", d["reduction"]["input"])

    def test_formatting_and_fractions(self):
        self.assertEqual(O.format_oxidation_states("KMnO4"), "K: +1, Mn: +7, O: -2")
        self.assertEqual(O.format_oxidation_states("Fe3O4"), "Fe: +3 (Fe(III)), +2 (Fe(II)), O: -2")
        self.assertEqual(O.format_oxidation_states("KO2"), "K: +1, O: -1/2")
        self.assertEqual(O.oxidation_states_to_latex("KMnO4"), "\\mathrm{K}^{+1}, \\mathrm{Mn}^{+7}, \\mathrm{O}^{-2}")
        self.assertEqual(O.to_latex("H2 + O2 -> H2O"), "\\ce{H2 + O2 -> H2O}")
        self.assertEqual(O.to_latex("\\ce{H2O}"), "\\ce{H2O}")
        text = O.format_redox_analysis("Zn + CuSO4 -> ZnSO4 + Cu")
        self.assertRegex(text, r"Zn: 0 → 2 \(oxidation\)")
        self.assertRegex(text, r"Cu: 2 → 0 \(reduction\)")
        self.assertIn("Electrons transferred: 2", text)
        self.assertIn("Reducing agent(s): Zn", text)
        self.assertIn("Oxidising agent(s): CuSO4", text)
        self.assertIn("Not a redox", O.format_redox_analysis("HCl + NaOH -> NaCl + H2O"))
        self.assertEqual(O.to_frac("1/3") + O.to_frac("1/6"), Fraction(1, 2))
        self.assertEqual(O.to_frac("-1/2"), Fraction(-1, 2))
        self.assertEqual(O.to_frac("0.5"), Fraction(1, 2))


def _find_node():
    env_node = os.environ.get("NODE")
    if env_node and Path(env_node).exists():
        return env_node
    found = shutil.which("node")
    if found:
        return found
    return None


def _diff(a, b, path=""):
    out = []
    if isinstance(a, bool) or isinstance(b, bool):
        if a != b:
            out.append(f"{path}: {a!r} != {b!r}")
        return out
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if abs(float(a) - float(b)) > 1e-9 * max(1.0, abs(float(a))):
            out.append(f"{path}: {a!r} != {b!r}")
        return out
    if type(a) is not type(b):
        return [f"{path}: type {type(a).__name__} != {type(b).__name__}"]
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a:
                out.append(f"{path}.{k}: missing in JS")
            elif k not in b:
                out.append(f"{path}.{k}: missing in Python")
            else:
                out.extend(_diff(a[k], b[k], f"{path}.{k}"))
    elif isinstance(a, list):
        if len(a) != len(b):
            out.append(f"{path}: length {len(a)} != {len(b)}")
        for i, (x, y) in enumerate(zip(a, b)):
            out.extend(_diff(x, y, f"{path}[{i}]"))
    elif a != b:
        out.append(f"{path}: {a!r} != {b!r}")
    return out


class ParityTests(unittest.TestCase):
    def test_python_and_javascript_agree(self):
        node = _find_node()
        if not node:
            self.skipTest("Node.js not available; set NODE or put node on PATH")
        payload = PARITY
        proc = subprocess.run(
            [node, str(ROOT / "tests" / "fixtures" / "oxidation_parity_runner.mjs")],
            input=json.dumps(payload),
            text=True, encoding="utf-8",
            capture_output=True,
            cwd=str(ROOT),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        js = json.loads(proc.stdout)

        def parse_py(f):
            p = O.parse_formula(f)
            if not p.get("ok"):
                return {"ok": False, "error": p.get("error")}
            return {
                "ok": True,
                "formula": p["formula"],
                "elements": p["elements"],
                "charge": p["charge"],
                "coefficient": p["coefficient"],
                "state": p["state"],
                "isElectron": bool(p.get("isElectron")),
            }

        py = {
            "assign": [O.assign_oxidation_states(f) for f in payload["assign"]],
            "analyze": [O.analyze_redox(f) for f in payload["analyze"]],
            "balance": [O.balance_chemical_equation(f) for f in payload["balance"]],
            "half": [O.balance_half_reaction(eq, {"medium": med}) for eq, med in payload["half"]],
            "combine": [O.combine_half_reactions(a, b, {"medium": med}) for a, b, med in payload["combine"]],
            "redox": [O.balance_redox_equation(eq, {"medium": med}) for eq, med in payload["redox"]],
            "derive": [O.derive_half_reactions(eq, med) for eq, med in payload["derive"]],
            "parse": [parse_py(f) for f in payload["parse"]],
            "format": [
                {"text": O.format_oxidation_states(f), "latex": O.oxidation_states_to_latex(f)}
                for f in payload["format"]
            ],
            "formatRedox": [O.format_redox_analysis(f) for f in payload["formatRedox"]],
        }
        total = 0
        for section in py:
            self.assertEqual(len(js[section]), len(py[section]), section)
            for i, (jv, pv) in enumerate(zip(js[section], py[section])):
                total += 1
                differences = _diff(jv, pv, f"{section}[{i}]")
                self.assertEqual(differences, [], f"{section}[{i}]: {differences[:8]}")
        self.assertGreaterEqual(total, 380)


if __name__ == "__main__":
    unittest.main()
