"""Unit tests for equation_editor.chem_molar_mass (mirrors the JS suite)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor import chem_molar_mass as M  # noqa: E402


class ElementTableTests(unittest.TestCase):
    def test_all_118_elements(self):
        els = M.all_elements()
        self.assertEqual(len(els), 118)
        self.assertEqual([e["Z"] for e in els], list(range(1, 119)))
        self.assertEqual(len({e["symbol"] for e in els}), 118)
        for e in els:
            self.assertTrue(e["name"] and len(e["name"]) > 2)
            self.assertGreater(float(e["weight"]), 0)
        self.assertEqual(M.atomic_number("H"), 1)
        self.assertEqual(M.atomic_number("Fe"), 26)
        self.assertEqual(M.atomic_number("Og"), 118)
        self.assertEqual(M.atomic_number("Xx"), 0)
        self.assertEqual(M.element_name("Au"), "Gold")
        self.assertEqual(M.element_name("Xx"), "Xx")
        self.assertEqual(M.element_by_z(26)["symbol"], "Fe")
        self.assertIsNone(M.element_by_z(119))
        self.assertIsNone(M.element_by_symbol("Xx"))
        self.assertTrue(M.is_element_symbol("Cl"))
        self.assertFalse(M.is_element_symbol("cl"))

    def test_reference_atomic_weights(self):
        self.assertEqual(M.atomic_weight("H"), 1.008)
        self.assertEqual(M.atomic_weight("C"), 12.011)
        self.assertEqual(M.atomic_weight("O"), 15.999)
        self.assertEqual(M.atomic_weight("Na"), 22.99)
        self.assertEqual(M.atomic_weight("Cl"), 35.45)
        self.assertEqual(M.atomic_weight("Ca"), 40.078)
        self.assertEqual(M.atomic_weight_string("Na"), "22.990")
        self.assertEqual(M.atomic_weight_string("Ca"), "40.078")
        self.assertIsNone(M.atomic_weight("Xx"))
        self.assertEqual(M.isotope_mass("C", 13), 13.00335483507)
        self.assertEqual(M.isotope_mass("H", 2), 2.01410177812)
        self.assertIsNone(M.isotope_mass("C", 99))
        self.assertEqual(M.atomic_weight_range("Cl"), {"low": 35.446, "high": 35.457, "kind": "interval"})
        self.assertEqual(M.atomic_weight_range("Fe"), {"low": 55.843, "high": 55.847, "kind": "uncertainty"})
        self.assertEqual(M.atomic_weight_range("Tc"), {"low": 98, "high": 98, "kind": "mass-number"})

    def test_shared_json_data_files(self):
        atomic = json.loads((ROOT / "data/atomic_weights.json").read_text(encoding="utf-8"))
        isotopes = json.loads((ROOT / "data/isotope_masses.json").read_text(encoding="utf-8"))
        self.assertEqual(atomic["schema"], "formularly.atomic-weights/1")
        self.assertEqual(isotopes["schema"], "formularly.isotope-masses/1")
        self.assertEqual(atomic["elements"], M.ELEMENT_DATA)
        self.assertEqual(isotopes["isotopes"], M.ISOTOPE_DATA)
        self.assertIn("CIAAW", atomic["source"]["name"])
        self.assertIn("NIST", isotopes["source"]["name"])


class MolarMassTests(unittest.TestCase):
    def test_reference_molar_masses(self):
        self.assertEqual(M.format_molar_mass("H2O"), "18.015 g/mol")
        self.assertEqual(M.format_molar_mass("NaCl"), "58.44 g/mol")
        self.assertEqual(M.format_molar_mass("CaCO3"), "100.09 g/mol")
        self.assertEqual(M.molar_mass("H2O"), 18.015)
        self.assertEqual(M.molar_mass("NaCl"), 58.44)
        self.assertEqual(M.molar_mass("CaCO3"), 100.086)
        self.assertEqual(M.molar_mass_string("CaCO3"), "100.09")
        d = M.molar_mass_details("CaCO3")
        self.assertEqual(d["exact"], "100.086")
        self.assertEqual(d["formatted"], "100.09")
        self.assertEqual(d["display"], "100.09 g/mol")
        self.assertEqual(d["unit"], "g/mol")
        self.assertEqual(d["rounded"], 100.09)
        self.assertEqual(d["molar_mass"], 100.086)
        self.assertEqual(d["value"], 100.086)

    def test_percent_composition(self):
        self.assertEqual(M.format_percent_composition("H2O"), "H 11.19%, O 88.81%")
        water = M.percent_composition("H2O")
        self.assertEqual(len(water), 2)
        self.assertEqual(water[0]["element"], "H")
        self.assertEqual(water[0]["name"], "Hydrogen")
        self.assertEqual(water[0]["count"], 2)
        self.assertEqual(water[0]["percent_text"], "11.19")
        self.assertEqual(water[0]["percent"], 11.19)
        self.assertEqual(water[0]["mass_text"], "2.016")
        self.assertEqual(water[0]["atomic_weight_text"], "1.008")
        self.assertEqual(water[1]["element"], "O")
        self.assertEqual(water[1]["percent_text"], "88.81")
        self.assertEqual(water[1]["mass_text"], "15.999")
        self.assertAlmostEqual(water[0]["mass_fraction"] + water[1]["mass_fraction"], 1.0, places=12)
        self.assertAlmostEqual(water[0]["mass_fraction"], 2.016 / 18.015, places=12)
        report = M.composition_report("H2O")
        self.assertEqual(report["percent_sum_text"], "100.00")
        self.assertEqual(report["percent_sum"], 100.0)
        self.assertEqual(report["percent_residual"], 0.0)
        self.assertEqual(M.percent_composition_map("H2O"), {"H": 11.19, "O": 88.81})
        self.assertAlmostEqual(M.mass_fraction_map("H2O")["H"], 2.016 / 18.015, places=12)
        self.assertEqual(M.format_percent_composition("CaCO3"), "Ca 40.04%, C 12.00%, O 47.96%")
        caco3 = M.percent_composition("CaCO3")
        self.assertEqual([e["percent_text"] for e in caco3], ["40.04", "12.00", "47.96"])
        self.assertEqual(caco3[1]["mass_text"], "12.011")
        self.assertEqual(caco3[2]["mass_text"], "47.997")

    def test_exact_decimal_arithmetic_and_rounding(self):
        self.assertEqual(M.analyze_formula("H2O")["exact"], "18.015")
        self.assertEqual(M.analyze_formula("NaCl")["exact"], "58.44")
        self.assertEqual(M.analyze_formula("CaCO3")["exact"], "100.086")
        self.assertEqual(M.molar_mass_string("CaCO3", sig_figs=4), "100.1")
        self.assertEqual(M.molar_mass_string("H2O", sig_figs=4), "18.02")
        self.assertEqual(M.format_molar_mass("H2O", decimals=2), "18.02 g/mol")
        self.assertEqual(M.format_molar_mass("CaCO3", decimals=3), "100.086 g/mol")
        self.assertEqual(
            M.analyze_formula("H2O", weights={"H": 1.00825, "O": 15.999})["exact"], "18.0155"
        )
        self.assertEqual(
            M.molar_mass_string("H2O", weights={"H": 1.00825, "O": 15.999}), "18.016"
        )
        self.assertEqual(M.analyze_formula("C6H12O6")["exact"], "180.156")
        self.assertEqual(M.analyze_formula("Al2(SO4)3")["exact"], "342.132")
        self.assertEqual(M.analyze_formula("Fe2O3")["exact"], "159.687")

    def test_hydrates(self):
        for text in ["CuSO4·5H2O", "CuSO4.5H2O", "CuSO₄·5H₂O", "CuSO4*5H2O"]:
            parsed = M.parse_formula(text)
            self.assertEqual(parsed["elements"], {"Cu": 1, "S": 1, "O": 9, "H": 10})
            self.assertEqual(parsed["charge"], 0)
            self.assertEqual(parsed["water_of_crystallization"], 5)
            self.assertEqual(M.molar_mass_string(text), "249.68")
            self.assertEqual(M.analyze_formula(text)["exact"], "249.677")
        hyd = M.hydrate_report("CuSO4·5H2O")
        self.assertEqual(hyd["water_of_crystallization"], 5)
        self.assertEqual(hyd["anhydrous_mass_text"], "159.602")
        self.assertEqual(hyd["water_mass_text"], "90.075")
        self.assertEqual(hyd["water_percent_text"], "36.08")
        self.assertEqual(hyd["water_percent"], 36.08)
        self.assertEqual(len(hyd["components"]), 2)
        self.assertEqual(hyd["components"][0]["formula"], "CuSO4")
        self.assertEqual(hyd["components"][0]["percent_text"], "63.92")
        self.assertEqual(hyd["components"][1]["formula"], "H2O")
        self.assertEqual(hyd["components"][1]["coefficient"], 5)
        self.assertEqual(hyd["components"][1]["percent_text"], "36.08")
        self.assertTrue(hyd["components"][1]["water"])
        self.assertEqual(M.format_molar_mass("MgSO4·7H2O"), "246.47 g/mol")
        self.assertEqual(M.format_molar_mass("Na2CO3·10H2O"), "286.14 g/mol")
        self.assertEqual(M.format_molar_mass("KAl(SO4)2·12H2O"), "474.37 g/mol")
        gypsum = M.parse_formula("CaSO4·2H2O")
        self.assertEqual(gypsum["elements"], {"Ca": 1, "S": 1, "O": 6, "H": 4})
        self.assertEqual(gypsum["water_of_crystallization"], 2)
        self.assertEqual(M.format_molar_mass("CaSO4·2H2O"), "172.16 g/mol")
        self.assertEqual(M.hydrate_report("BaCl2·2H2O")["water_of_crystallization"], 2)
        with self.assertRaisesRegex(ValueError, "does not contain water"):
            M.hydrate_report("H2O")

    def test_nested_groups_and_complexes(self):
        self.assertEqual(M.parse_formula("Ca(OH)2")["elements"], {"Ca": 1, "O": 2, "H": 2})
        self.assertEqual(M.parse_formula("Al2(SO4)3")["elements"], {"Al": 2, "S": 3, "O": 12})
        self.assertEqual(M.parse_formula("Ca3(PO4)2")["elements"], {"Ca": 3, "P": 2, "O": 8})
        self.assertEqual(M.parse_formula("(NH4)2SO4")["elements"], {"N": 2, "H": 8, "S": 1, "O": 4})
        ferri = M.parse_formula("K3[Fe(CN)6]")
        self.assertEqual(ferri["elements"], {"K": 3, "Fe": 1, "C": 6, "N": 6})
        self.assertEqual(ferri["charge"], 0)
        self.assertEqual(M.format_molar_mass("K3[Fe(CN)6]"), "329.25 g/mol")
        self.assertEqual(M.parse_formula("K4[Fe(CN)6]")["elements"], {"K": 4, "Fe": 1, "C": 6, "N": 6})
        complex_ = M.parse_formula("[Cu(NH3)4]SO4·H2O")
        self.assertEqual(complex_["elements"], {"Cu": 1, "N": 4, "H": 14, "S": 1, "O": 5})
        self.assertEqual(complex_["water_of_crystallization"], 1)
        self.assertEqual(M.format_molar_mass("[Cu(NH3)4]SO4·H2O"), "245.74 g/mol")

    def test_charges(self):
        for text in ["Fe2+", "Fe^2+", "Fe^{2+}", "Fe²⁺"]:
            p = M.parse_formula(text)
            self.assertEqual(p["elements"], {"Fe": 1}, text)
            self.assertEqual(p["charge"], 2, text)
        self.assertEqual(M.parse_formula("Fe3+")["charge"], 3)
        self.assertEqual(M.parse_formula("Fe^3+")["charge"], 3)
        self.assertEqual(M.parse_formula("Fe^{3+}")["charge"], 3)
        for text in ["MnO4^-", "MnO4-", "MnO₄⁻", "MnO4^{1-}"]:
            p = M.parse_formula(text)
            self.assertEqual(p["elements"], {"Mn": 1, "O": 4}, text)
            self.assertEqual(p["charge"], -1, text)
        for text in ["SO4^2-", "SO4^{2-}", "SO42-", "SO4-2", "SO₄²⁻"]:
            p = M.parse_formula(text)
            self.assertEqual(p["elements"], {"S": 1, "O": 4}, text)
            self.assertEqual(p["charge"], -2, text)
        ammonium = M.parse_formula("NH4+")
        self.assertEqual(ammonium["elements"], {"N": 1, "H": 4})
        self.assertEqual(ammonium["charge"], 1)
        self.assertEqual(M.parse_formula("NH4^+")["charge"], 1)
        ferricyanide = M.parse_formula("[Fe(CN)6]3-")
        self.assertEqual(ferricyanide["elements"], {"Fe": 1, "C": 6, "N": 6})
        self.assertEqual(ferricyanide["charge"], -3)
        self.assertEqual(M.parse_formula("[Fe(CN)6]^3-")["charge"], -3)
        self.assertEqual(M.parse_formula("[Fe(CN)6]^{3-}")["charge"], -3)
        self.assertEqual(M.parse_formula("Cr2O7^2-")["charge"], -2)
        self.assertEqual(M.parse_formula("Cr2O7^2-")["elements"], {"Cr": 2, "O": 7})
        uranyl = M.parse_formula("UO22+")
        self.assertEqual(uranyl["elements"], {"U": 1, "O": 2})
        self.assertEqual(uranyl["charge"], 2)
        self.assertEqual(M.parse_formula("OH-")["charge"], -1)
        self.assertEqual(M.parse_formula("OH-")["elements"], {"O": 1, "H": 1})
        acetate = M.parse_formula("CH3COO-")
        self.assertEqual(acetate["elements"], {"C": 2, "H": 3, "O": 2})
        self.assertEqual(acetate["charge"], -1)
        self.assertEqual(M.parse_formula("Na+Cl-")["charge"], 0)
        self.assertEqual(M.parse_formula("Fe+++")["charge"], 3)
        self.assertEqual(M.parse_formula("SO4--")["charge"], -2)
        self.assertEqual(M.parse_formula("Fe+3")["charge"], 3)
        diiron = M.parse_formula("Fe_2^2+")
        self.assertEqual(diiron["elements"], {"Fe": 2})
        self.assertEqual(diiron["charge"], 2)
        electron = M.parse_formula("e-")
        self.assertEqual(electron["elements"], {})
        self.assertEqual(electron["charge"], -1)
        self.assertEqual(M.molar_mass_string("e-"), "0.00054858")
        self.assertEqual(M.molar_mass("Fe3+"), M.molar_mass("Fe"))
        self.assertEqual(M.molar_mass("SO4^2-"), M.molar_mass("SO4"))

    def test_isotopes(self):
        heavy = M.analyze_formula("D2O")
        self.assertEqual(heavy["elements"], {"H": 2, "O": 1})
        self.assertEqual(heavy["counts"], {"H-2": 2, "O": 1})
        self.assertEqual(heavy["exact"], "20.02720355624")
        self.assertEqual(heavy["formatted"], "20.027")
        self.assertEqual(heavy["display"], "20.027 g/mol")
        self.assertFalse(M.parse_formula("H2O")["has_isotopes"])
        self.assertTrue(heavy["has_isotopes"])
        self.assertEqual(
            heavy["isotopes"], [{"element": "H", "massNumber": 2, "count": 2, "label": "D"}]
        )
        self.assertEqual(M.parse_formula("^2H2O")["counts"], {"H-2": 2, "O": 1})
        self.assertEqual(M.parse_formula("[2H]2O")["counts"], {"H-2": 2, "O": 1})
        self.assertEqual(M.parse_formula("T2O")["counts"], {"H-3": 2, "O": 1})
        co2 = M.analyze_formula("^13CO2")
        self.assertEqual(co2["counts"], {"C-13": 1, "O": 2})
        self.assertEqual(co2["exact"], "45.00135483507")
        self.assertEqual(co2["formatted"], "45.001")
        self.assertEqual(M.parse_formula("^{13}_{6}C")["counts"], {"C-13": 1})
        self.assertEqual(M.parse_formula("[13C]O2")["counts"], {"C-13": 1, "O": 2})
        self.assertEqual(M.parse_formula("^{13}C^{18}O2")["counts"], {"C-13": 1, "O-18": 2})
        self.assertEqual(M.analyze_formula("^{238}_{92}U")["exact"], "238.0507884")
        self.assertEqual(M.parse_formula("U-238")["counts"], {"U-238": 1})
        self.assertEqual(M.parse_formula("[238U]")["counts"], {"U-238": 1})
        self.assertEqual(M.parse_formula("UO2^2+")["elements"], {"U": 1, "O": 2})
        unknown = M.analyze_formula("^99Tc")
        self.assertEqual(unknown["formatted"], "99")
        self.assertTrue(unknown["approximate_isotopes"])
        self.assertEqual(len(unknown["warnings"]), 1)
        self.assertIn("Tc-99", unknown["warnings"][0])

    def test_coefficients_and_state_symbols(self):
        two = M.parse_formula("2H2O")
        self.assertEqual(two["coefficient"], 2)
        self.assertEqual(two["elements"], {"H": 2, "O": 1})
        self.assertEqual(M.molar_mass("2H2O"), 18.015)
        half = M.parse_formula("0.5O2")
        self.assertEqual(half["coefficient"], 0.5)
        self.assertEqual(half["elements"], {"O": 2})
        self.assertEqual(M.parse_formula("NaCl(aq)")["state"], "aq")
        self.assertEqual(M.parse_formula("CuSO4·5H2O(s)")["state"], "s")
        self.assertEqual(M.parse_formula("H2O(g)")["state"], "g")
        self.assertEqual(M.parse_formula("Fe(s)")["state"], "s")
        self.assertEqual(M.parse_formula("Br2(l)")["state"], "l")
        self.assertEqual(M.parse_formula("CuSO4·5H2O(s)")["elements"], {"Cu": 1, "S": 1, "O": 9, "H": 10})
        self.assertEqual(M.parse_formula("H2O(l)")["formula"], "H2O")
        self.assertEqual(M.parse_formula("CaCO3(s)")["states"], ["s"])

    def test_unicode_and_latex_input(self):
        self.assertEqual(M.parse_formula("H₂O")["elements"], {"H": 2, "O": 1})
        self.assertEqual(M.parse_formula("SO₄²⁻")["elements"], {"S": 1, "O": 4})
        self.assertEqual(M.parse_formula("SO₄²⁻")["charge"], -2)
        self.assertEqual(M.parse_formula("Fe²⁺")["charge"], 2)
        self.assertEqual(M.parse_formula("MnO₄⁻")["charge"], -1)
        self.assertEqual(M.parse_formula("CuSO₄·5H₂O")["elements"], {"Cu": 1, "S": 1, "O": 9, "H": 10})
        self.assertEqual(M.parse_formula("\\ce{CH4}")["elements"], {"C": 1, "H": 4})
        self.assertEqual(M.parse_formula("\\ce{Fe^{2+}}")["charge"], 2)
        self.assertEqual(M.parse_formula("\\ce{SO4^2-}")["elements"], {"S": 1, "O": 4})
        self.assertEqual(M.parse_formula("\\ce{SO4^2-}")["charge"], -2)
        self.assertEqual(M.parse_formula("\\ce{MnO4^-}")["charge"], -1)
        self.assertEqual(M.parse_formula("\\mathrm{SO_4^{2-}}")["elements"], {"S": 1, "O": 4})
        self.assertEqual(M.parse_formula("H_2O")["elements"], {"H": 2, "O": 1})
        self.assertEqual(M.parse_formula("^{238}U")["counts"], {"U-238": 1})
        self.assertEqual(M.parse_formula("²³⁸U")["counts"], {"U-238": 1})
        self.assertEqual(M.format_molar_mass("\\ce{H2O}"), "18.015 g/mol")
        self.assertEqual(M.format_molar_mass("  H2O  "), "18.015 g/mol")

    def test_mass_fractions_and_element_mass(self):
        self.assertAlmostEqual(M.mass_fraction("H2O", "H") + M.mass_fraction("H2O", "O"), 1.0, places=12)
        self.assertAlmostEqual(M.mass_fraction("H2O", "H"), 2.016 / 18.015, places=12)
        self.assertAlmostEqual(M.mass_of_element("H2O", "H", 100), 11.19067443796836, places=9)
        self.assertAlmostEqual(M.mass_of_element("CaCO3", "Ca", 50), 50 * 40.078 / 100.086, places=9)
        with self.assertRaisesRegex(ValueError, "not present"):
            M.mass_fraction("H2O", "Na")

    def test_mapping_inputs(self):
        self.assertEqual(M.molar_mass({"H": 2, "O": 1}), 18.015)
        self.assertEqual(M.molar_mass({"elements": {"H": 2, "O": 1}, "charge": 0}), 18.015)
        self.assertEqual(M.molar_mass_from_counts({"Na": 1, "Cl": 1}), 58.44)
        self.assertEqual(M.formula_from_counts({"H": 2, "O": 1}), "H2O")
        self.assertEqual(M.formula_from_counts({"Na": 1, "Cl": 1}), "NaCl")
        self.assertEqual(M.hill_formula({"C": 1, "H": 2, "O": 1}), "CH2O")
        self.assertEqual(M.hill_formula({"O": 1, "H": 2}), "H2O")
        self.assertEqual(M.hill_formula({"C": 2, "H": 6, "O": 1}), "C2H6O")
        self.assertEqual(M.analyze_formula({"H": 2, "O": 1})["elements"], {"H": 2, "O": 1})
        with self.assertRaisesRegex(ValueError, "Unknown element"):
            M.molar_mass({"Xx": 2})
        with self.assertRaisesRegex(ValueError, "whole number"):
            M.molar_mass({"H": 1.5})
        with self.assertRaisesRegex(ValueError, "Invalid count"):
            M.molar_mass({"H": -1})
        with self.assertRaises(TypeError):
            M.molar_mass(42)

    def test_mole_and_mass_conversions(self):
        self.assertAlmostEqual(M.moles_from_mass("H2O", 18.015), 1.0, places=12)
        self.assertAlmostEqual(M.moles_from_mass("CaCO3", 100.086), 1.0, places=12)
        self.assertAlmostEqual(M.mass_from_moles("H2O", 2), 36.03, places=12)
        self.assertAlmostEqual(M.mass_from_moles("NaCl", 0.5), 29.22, places=12)

    def test_formatting_options(self):
        self.assertEqual(M.format_molar_mass("H2O", weights={"H": 1, "O": 16}), "18 g/mol")
        self.assertEqual(M.molar_mass("H2O", weights={"H": 1, "O": 16}), 18.0)
        self.assertEqual(M.format_percent_composition("H2O", percent_decimals=3), "H 11.191%, O 88.809%")
        glucose = M.analyze_formula("C6H12O6")
        self.assertEqual(glucose["percent_sum_text"], "99.99")
        self.assertEqual(glucose["percent_residual"], 0.01)
        adjusted = M.analyze_formula("C6H12O6", adjust_to_100=True)
        self.assertEqual(adjusted["percent_sum_text"], "100.00")
        self.assertEqual([e["percent_text"] for e in adjusted["composition"]], ["40.00", "6.71", "53.29"])
        self.assertEqual(
            M.format_percent_composition("C6H12O6", adjust_to_100=True),
            "C 40.00%, H 6.71%, O 53.29%",
        )

    def test_interval(self):
        water = M.molar_mass_interval("H2O")
        self.assertEqual(water["low"], 18.01471)
        self.assertEqual(water["high"], 18.01599)
        self.assertEqual(water["low_text"], "18.015")
        self.assertEqual(water["high_text"], "18.016")
        self.assertLess(water["low"], 18.015)
        self.assertGreater(water["high"], 18.015)
        self.assertFalse(water["approximate_isotopes"])
        fe = M.molar_mass_interval("Fe")
        self.assertEqual(fe["low"], 55.843)
        self.assertEqual(fe["high"], 55.847)
        self.assertEqual(M.molar_mass_interval("D2O")["low"], 20.02723355624)
        self.assertEqual(M.molar_mass_interval("D2O")["high"], 20.02797355624)

    def test_parse_errors(self):
        with self.assertRaises(M.FormulaParseError):
            M.parse_formula("")
        with self.assertRaisesRegex(ValueError, "Empty formula"):
            M.parse_formula("   ")
        with self.assertRaisesRegex(ValueError, 'Unknown element symbol "Xx"'):
            M.parse_formula("Xx2")
        with self.assertRaisesRegex(ValueError, "Unclosed bracket"):
            M.parse_formula("H2O(")
        with self.assertRaisesRegex(ValueError, "Unexpected character"):
            M.parse_formula("H2O)")
        with self.assertRaisesRegex(ValueError, "Mismatched bracket"):
            M.parse_formula("Ca(OH]2")
        with self.assertRaisesRegex(ValueError, "single species"):
            M.parse_formula("H2O -> H2 + O2")
        with self.assertRaisesRegex(ValueError, "coefficient must be followed"):
            M.parse_formula("2")
        with self.assertRaisesRegex(ValueError, "Unexpected character"):
            M.parse_formula("abc")
        with self.assertRaises(TypeError):
            M.parse_formula(42)

    def test_known_compounds(self):
        cases = [
            ("KMnO4", "158.032", "158.03"),
            ("H2SO4", "98.072", "98.072"),
            ("C6H12O6", "180.156", "180.16"),
            ("NH4NO3", "80.043", "80.043"),
            ("CH4", "16.043", "16.043"),
            ("CO2", "44.009", "44.009"),
            ("H2O2", "34.014", "34.014"),
            ("Fe2O3", "159.687", "159.69"),
            ("Ca(OH)2", "74.092", "74.092"),
            ("Al2(SO4)3", "342.132", "342.13"),
            ("C8H18", "114.232", "114.23"),
            ("SF6", "146.048", "146.05"),
            ("XeF4", "207.282", "207.28"),
            ("UF6", "352.018", "352.02"),
            ("CH4N2O", "60.056", "60.056"),
            ("NaHCO3", "84.006", "84.006"),
            ("H3PO4", "97.994", "97.994"),
            ("BaCl2", "208.23", "208.23"),
            ("C2H5OH", "46.069", "46.069"),
        ]
        for formula, exact, formatted in cases:
            report = M.analyze_formula(formula)
            self.assertEqual(report["exact"], exact, formula)
            self.assertEqual(report["formatted"], formatted, formula)
            self.assertEqual(report["display"], f"{formatted} g/mol", formula)

    def test_composition_invariants(self):
        formulas = [
            "H2O", "NaCl", "CaCO3", "CuSO4·5H2O", "KMnO4", "C6H12O6", "H2SO4", "Ca(OH)2",
            "Al2(SO4)3", "Fe2O3", "NH4NO3", "CH3COOH", "MgSO4·7H2O", "Na2CO3·10H2O",
            "K3[Fe(CN)6]", "[Cu(NH3)4]SO4·H2O", "KAl(SO4)2·12H2O", "Ca3(PO4)2", "C8H18",
            "SF6", "XeF4", "UF6", "C60", "H2O2", "NaHCO3", "BaCl2", "H3PO4", "C2H5OH",
        ]
        for f in formulas:
            r = M.analyze_formula(f)
            self.assertGreater(r["molar_mass"], 0, f)
            total = sum(e["mass_fraction"] for e in r["composition"])
            self.assertAlmostEqual(total, 1.0, places=12, msg=f)
            self.assertLessEqual(abs(r["percent_sum"] - 100.0), 0.02, f)
            adjusted = M.analyze_formula(f, adjust_to_100=True)
            self.assertEqual(adjusted["percent_sum_text"], "100.00", f)
            for e in r["composition"]:
                self.assertGreaterEqual(e["percent"], 0, f)
                self.assertLessEqual(e["percent"], 100, f)
                self.assertGreater(e["mass_fraction"], 0, f)
                self.assertLessEqual(e["mass_fraction"], 1, f)
                self.assertAlmostEqual(float(e["mass_text"]), e["mass"], places=12, msg=f)

    def test_every_element_symbol_round_trips(self):
        for el in M.all_elements():
            p = M.parse_formula(el["symbol"])
            self.assertEqual(p["elements"], {el["symbol"]: 1}, el["symbol"])
            self.assertEqual(p["charge"], 0, el["symbol"])
            self.assertEqual(M.molar_mass(el["symbol"]), float(el["weight"]), el["symbol"])
            doubled = M.parse_formula(el["symbol"] + "2")
            self.assertEqual(doubled["elements"], {el["symbol"]: 2}, el["symbol"])
            self.assertAlmostEqual(M.molar_mass(el["symbol"] + "2"), 2 * float(el["weight"]), places=9)
            single = M.percent_composition(el["symbol"])
            self.assertEqual(len(single), 1, el["symbol"])
            self.assertEqual(single[0]["percent_text"], "100.00", el["symbol"])

    def test_additivity(self):
        self.assertAlmostEqual(
            M.molar_mass("CuSO4·5H2O"), M.molar_mass("CuSO4") + 5 * M.molar_mass("H2O"), places=9
        )
        self.assertAlmostEqual(
            M.molar_mass("KAl(SO4)2·12H2O"), M.molar_mass("KAl(SO4)2") + 12 * M.molar_mass("H2O"), places=9
        )
        self.assertAlmostEqual(
            M.molar_mass("CaSO4·2H2O"), M.molar_mass("CaSO4") + 2 * M.molar_mass("H2O"), places=9
        )
        self.assertAlmostEqual(
            M.molar_mass("(NH4)2SO4"), 2 * M.molar_mass("NH3") + M.molar_mass("H2SO4"), places=9
        )
        self.assertAlmostEqual(
            M.molar_mass("K3[Fe(CN)6]"), 3 * M.molar_mass("KCN") + M.molar_mass("Fe(CN)3"), places=9
        )


PARITY_FORMULAS = [
    "H2O", "NaCl", "CaCO3", "CuSO4·5H2O", "KMnO4", "C6H12O6", "H2SO4", "Ca(OH)2",
    "Al2(SO4)3", "Fe2O3", "NH4NO3", "CH3COOH", "MgSO4·7H2O", "Na2CO3·10H2O",
    "K3[Fe(CN)6]", "[Cu(NH3)4]SO4·H2O", "SO4^2-", "NH4+", "Fe3+", "Fe2+", "MnO4^-",
    "Cr2O7^2-", "D2O", "^13CO2", "^{238}_{92}U", "U-238", "e-", "H2O2", "C60",
    "CaSO4·2H2O", "KAl(SO4)2·12H2O", "H3PO4", "NaHCO3", "BaCl2", "CO2", "CH4",
    "N2O4", "SF6", "XeF4", "UF6", "C8H18", "C2H5OH", "H₂O", "SO₄²⁻", "Fe²⁺",
    "\\ce{Fe^{2+}}", "H_2O", "[Fe(CN)6]3-", "UO22+", "Fe+++", "SO4--",
]

PARITY_JS = r"""
import * as M from %s;
const formulas = %s;
const out = {};
for (const f of formulas) {
  try {
    const r = M.analyzeFormula(f);
    out[f] = {
      elements: r.elements, charge: r.charge, exact: r.exact, formatted: r.formatted,
      display: r.display, percent: r.composition.map((e) => [e.element, e.percentText]),
      percentSum: r.percentSumText, water: r.waterOfCrystallization, counts: r.counts,
    };
  } catch (e) {
    out[f] = { error: true };
  }
}
console.log(JSON.stringify(out));
"""


def _python_summary(formula):
    try:
        r = M.analyze_formula(formula)
        return {
            "elements": r["elements"],
            "charge": r["charge"],
            "exact": r["exact"],
            "formatted": r["formatted"],
            "display": r["display"],
            "percent": [[e["element"], e["percent_text"]] for e in r["composition"]],
            "percentSum": r["percent_sum_text"],
            "water": r["water_of_crystallization"],
            "counts": r["counts"],
        }
    except Exception:
        return {"error": True}


class JavaScriptParityTests(unittest.TestCase):
    def test_js_and_python_agree(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not available on PATH")
        js_path = (ROOT / "app/js/core/chem_molar_mass.js").resolve().as_uri()
        script = PARITY_JS % (json.dumps(js_path), json.dumps(PARITY_FORMULAS))
        proc = subprocess.run(
            [node, "--input-type=module", "-e", script],
            capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT), timeout=120,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        js = json.loads(proc.stdout)
        for f in PARITY_FORMULAS:
            self.assertEqual(js[f], _python_summary(f), f)

    def test_js_and_python_agree_on_errors(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not available on PATH")
        bad = ["", "   ", "Xx2", "H2O(", "H2O)", "Ca(OH]2", "H2O -> H2 + O2", "2", "abc"]
        js_path = (ROOT / "app/js/core/chem_molar_mass.js").resolve().as_uri()
        script = PARITY_JS % (json.dumps(js_path), json.dumps(bad))
        proc = subprocess.run(
            [node, "--input-type=module", "-e", script],
            capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT), timeout=120,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        js = json.loads(proc.stdout)
        for f in bad:
            self.assertTrue(js[f].get("error"), f)
            self.assertEqual(_python_summary(f), {"error": True}, f)


if __name__ == "__main__":
    unittest.main()
