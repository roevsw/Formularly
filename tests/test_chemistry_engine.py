"""Unit tests for the unified chemistry engine (Python entry points)."""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor import chemistry_engine as engine  # noqa: E402


class FormulaTests(unittest.TestCase):
    def test_empirical_formula_from_percentages(self) -> None:
        cases = [
            ({"C": 40.0, "H": 6.7, "O": 53.3}, "CH2O"),
            ({"C": 49.48, "H": 5.19, "N": 28.85, "O": 16.48}, "C4H5N2O"),
            ({"C": 74.87, "H": 25.13}, "CH4"),
            ({"H": 11.19, "O": 88.81}, "H2O"),
        ]
        for percent, expected in cases:
            with self.subTest(percent=percent):
                result = engine.empirical_formula({"percent": percent})
                self.assertTrue(result["ok"])
                self.assertEqual(result["formula"], expected)

    def test_empirical_formula_from_masses_and_flat_map(self) -> None:
        result = engine.empirical_formula({"masses": {"C": 72.066, "H": 12.096, "O": 95.994}})
        self.assertEqual(result["formula"], "CH2O")
        flat = engine.empirical_formula({"C": 40.0, "H": 6.7, "O": 53.3})
        self.assertEqual(flat["formula"], "CH2O")

    def test_empirical_formula_from_combustion_data(self) -> None:
        result = engine.empirical_formula(
            {"combustion": {"sampleMass": 0.1, "co2Mass": 0.1466, "h2oMass": 0.06}}
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["formula"], "CH2O")

    def test_molecular_formula(self) -> None:
        cases = [
            ({"empirical": "CH2O", "molarMass": 180.16}, "C6H12O6"),
            ({"empirical": "C4H5N2O", "molarMass": 194.19}, "C8H10N4O2"),
            ({"empirical": "CH", "molarMass": 26.04}, "C2H2"),
        ]
        for payload, expected in cases:
            with self.subTest(payload=payload):
                self.assertEqual(engine.molecular_formula(payload)["formula"], expected)
        self.assertEqual(engine.molecular_formula("CH2O", 180.16)["formula"], "C6H12O6")

    def test_hydrate_formula(self) -> None:
        cases = [
            ({"anhydrousFormula": "MgSO4", "anhydrousMass": 0.48836, "waterMass": 0.51164}, "MgSO4·7H2O"),
            ({"anhydrousFormula": "BaCl2", "anhydrousMass": 2.086, "waterMass": 0.368}, "BaCl2·2H2O"),
        ]
        for payload, expected in cases:
            with self.subTest(payload=payload):
                result = engine.hydrate_formula(payload)
                self.assertTrue(result["ok"])
                self.assertEqual(result["formula"], expected)


class ReactionTests(unittest.TestCase):
    def test_combustion_and_condition_rules(self) -> None:
        methane = engine.predict_products({"reactants": "CH4 + O2"})
        self.assertEqual(methane["equation"], "CH4 + 2O2 → CO2 + 2H2O")
        self.assertEqual(methane["type"], "combustion")
        self.assertFalse(methane["noReaction"])
        ethanol = engine.predict_products({"reactants": "C2H5OH + O2"})
        self.assertEqual(ethanol["equation"], "C2H5OH + 3O2 → 2CO2 + 3H2O")
        carbonate = engine.predict_products({"reactants": "CaCO3", "condition": "heat"})
        self.assertEqual(carbonate["equation"], "CaCO3 → CaO + CO2")
        self.assertEqual(carbonate["type"], "decomposition")
        chlorate = engine.predict_products({"reactants": "KClO3", "condition": "heat"})
        self.assertEqual(chlorate["equation"], "2KClO3 → 2KCl + 3O2")
        peroxide = engine.predict_products({"reactants": "H2O2", "condition": "heat"})
        self.assertEqual(peroxide["equation"], "2H2O2 → 2H2O + O2")

    def test_reaction_types_and_precipitates(self) -> None:
        neutral = engine.predict_products({"reactants": "HCl + NaOH"})
        self.assertEqual(neutral["type"], "neutralisation")
        acid_base = engine.predict_products({"reactants": "H2SO4 + NaOH"})
        self.assertEqual(acid_base["equation"], "H2SO4 + 2NaOH → Na2SO4 + 2H2O")
        replacement = engine.predict_products({"reactants": "Zn + CuSO4"})
        self.assertEqual(replacement["type"], "single replacement")
        precipitate = engine.predict_products({"reactants": "AgNO3 + NaCl"})
        self.assertEqual(precipitate["equation"], "AgNO3 + NaCl → AgCl(s) + NaNO3")
        self.assertEqual(precipitate["type"], "double replacement")
        sulfate = engine.predict_products({"reactants": "BaCl2 + Na2SO4"})
        self.assertEqual(sulfate["equation"], "BaCl2 + Na2SO4 → BaSO4(s) + 2NaCl")

    def test_no_reaction_results(self) -> None:
        copper = engine.predict_products({"reactants": "Cu + HCl"})
        self.assertTrue(copper["noReaction"])
        self.assertIsNone(copper["equation"])
        silver = engine.predict_products({"reactants": "Ag + CuSO4"})
        self.assertTrue(silver["noReaction"])

    def test_net_ionic_equations(self) -> None:
        cases = [
            ("AgNO3 + NaCl -> AgCl + NaNO3", "Ag^+ + Cl^- → AgCl(s)"),
            ("HCl + NaOH -> NaCl + H2O", "H^+ + OH^- → H2O(l)"),
            ("Zn + CuSO4 -> ZnSO4 + Cu", "Zn(s) + Cu^2+ → Zn^2+ + Cu(s)"),
        ]
        for equation, expected in cases:
            with self.subTest(equation=equation):
                result = engine.net_ionic_equation(equation)
                self.assertTrue(result["ok"])
                self.assertEqual(result["equation"], expected)
        wrapped = engine.net_ionic_equation({"equation": "AgNO3 + NaCl -> AgCl + NaNO3"})
        self.assertEqual(wrapped["equation"], "Ag^+ + Cl^- → AgCl(s)")
        carbonate = engine.net_ionic_equation("CaCO3 -> CaO + CO2")
        self.assertFalse(carbonate["ionic"])
        self.assertEqual(carbonate["equation"], "CaCO3(s) → CaO(s) + CO2(g)")


class OxidationTests(unittest.TestCase):
    def test_representative_assignments(self) -> None:
        cases = [
            ("KMnO4", "Mn", 7),
            ("H2SO4", "S", 6),
            ("NH4+", "N", -3),
            ("Cr2O7^2-", "Cr", 6),
            ("H2O2", "O", -1),
            ("NaH", "H", -1),
            ("OF2", "O", 2),
            ("Fe2+", "Fe", 2),
            ("CH4", "C", -4),
            ("CO2", "C", 4),
            ("Na2S2O3", "S", 2),
            ("HClO4", "Cl", 7),
            ("K2CrO4", "Cr", 6),
            ("KClO3", "Cl", 5),
            ("NO3-", "N", 5),
            ("SO4^2-", "S", 6),
            ("H3PO4", "P", 5),
            ("MnO4^-", "Mn", 7),
            ("Cr2O7^{2-}", "Cr", 6),
            ("Na2O2", "O", -1),
        ]
        for formula, element, expected in cases:
            with self.subTest(formula=formula):
                result = engine.oxidation_states(formula)
                self.assertTrue(result["ok"])
                self.assertEqual(result["states"][element], expected)
        wrapped = engine.oxidation_states({"formula": "KMnO4"})
        self.assertEqual(wrapped["states"]["Mn"], 7)


class StoichiometryTests(unittest.TestCase):
    def test_single_amount_product_mass(self) -> None:
        result = engine.stoichiometry({"equation": "2H2 + O2 -> 2H2O", "given": {"H2": 4.0}})
        self.assertAlmostEqual(result["products"]["H2O"], 35.744, places=2)
        self.assertEqual(result["limiting"], "H2")

    def test_single_species_object_and_entries(self) -> None:
        single = engine.stoichiometry(
            {"equation": "2H2 + O2 -> 2H2O", "given": {"species": "H2", "amount": 4.0, "unit": "g"}}
        )
        self.assertAlmostEqual(single["products"]["H2O"], 35.744, places=2)
        listed = engine.stoichiometry(
            {"equation": "2H2 + O2 -> 2H2O", "given": [{"species": "H2", "amount": 4.0, "unit": "g"}]}
        )
        self.assertAlmostEqual(listed["products"]["H2O"], 35.744, places=2)

    def test_limiting_reagent_and_excess(self) -> None:
        result = engine.stoichiometry({"equation": "2H2 + O2 -> 2H2O", "given": {"H2": 10.0, "O2": 32.0}})
        self.assertEqual(result["limiting"], "O2")
        self.assertAlmostEqual(result["products"]["H2O"], 36.032, places=2)
        self.assertAlmostEqual(result["excess"]["H2"], 5.968, places=2)

    def test_mass_mass_conversions(self) -> None:
        lime = engine.stoichiometry({"equation": "CaCO3 -> CaO + CO2", "given": {"CaCO3": 100.0}})
        self.assertAlmostEqual(lime["products"]["CaO"], 56.029, places=2)
        self.assertAlmostEqual(lime["products"]["CO2"], 43.971, places=2)
        aluminium = engine.stoichiometry({"equation": "2Al + 6HCl -> 2AlCl3 + 3H2", "given": {"Al": 5.4, "HCl": 21.9}})
        self.assertEqual(aluminium["limiting"], "Al")
        self.assertAlmostEqual(aluminium["products"]["AlCl3"], 26.684, places=2)
        self.assertAlmostEqual(aluminium["products"]["H2"], 0.605, places=2)
        self.assertAlmostEqual(aluminium["excess"]["HCl"], 0.0106, places=3)

    def test_percent_yield(self) -> None:
        result = engine.percent_yield({"actual": 30.0, "theoretical": 36.0})
        self.assertAlmostEqual(result["percent"], 83.333333, places=4)
        self.assertAlmostEqual(result["value"], 83.333333, places=4)
        positional = engine.percent_yield(12.5, 15.0)
        self.assertAlmostEqual(positional["percent"], 83.333333, places=4)


class AcidBaseTests(unittest.TestCase):
    def test_strong_and_weak_ph(self) -> None:
        cases = [
            (engine.strong_acid_ph, {"C": 0.01}, 2.0),
            (engine.strong_base_ph, {"C": 0.01}, 12.0),
            (engine.weak_acid_ph, {"C": 0.1, "Ka": 1.8e-5}, 2.875277),
            (engine.weak_base_ph, {"C": 0.1, "Kb": 1.8e-5}, 11.124723),
        ]
        for fn, payload, expected in cases:
            with self.subTest(fn=fn.__name__, payload=payload):
                result = fn(payload)
                self.assertTrue(result["ok"], result.get("error"))
                self.assertAlmostEqual(result["pH"], expected, places=4)

    def test_positional_helpers(self) -> None:
        self.assertAlmostEqual(engine.weak_acid_ph(0.1, 1.8e-5)["pH"], 2.875277, places=4)
        self.assertAlmostEqual(engine.weak_base_ph(0.1, 1.8e-5)["pH"], 11.124723, places=4)
        self.assertAlmostEqual(engine.buffer_ph(0.2, 0.1, 4.7447)["pH"], 4.443904, places=4)
        self.assertAlmostEqual(engine.titration_strong_ph(0.1, 25.0, 0.1, 10.0)["pH"], 1.367977, places=4)

    def test_buffers(self) -> None:
        equimolar = engine.buffer_ph({"acid": 0.1, "base": 0.1, "pKa": 4.7447274948966935})
        self.assertAlmostEqual(equimolar["pH"], 4.744884, places=4)
        ratio = engine.buffer_ph({"acid": 0.2, "base": 0.1, "pKa": 4.7447})
        self.assertAlmostEqual(ratio["pH"], 4.443904, places=4)

    def test_strong_titration(self) -> None:
        cases = [
            ({"Ca": 0.1, "Va": 25.0, "Cb": 0.1, "Vb": 10.0}, 1.367977),
            ({"Ca": 0.1, "Va": 25.0, "Cb": 0.1, "Vb": 25.0}, 7.0),
            ({"Ca": 0.1, "Va": 25.0, "Cb": 0.1, "Vb": 40.0}, 12.363178),
        ]
        for payload, expected in cases:
            with self.subTest(payload=payload):
                result = engine.titration_strong_ph(payload)
                self.assertAlmostEqual(result["pH"], expected, places=4)


class ElectrochemistryTests(unittest.TestCase):
    def test_cell_potentials(self) -> None:
        cases = [
            ({"cathode": "Cu2+/Cu", "anode": "Zn2+/Zn"}, 1.1037),
            ({"cathode": "Ag+/Ag", "anode": "Zn2+/Zn"}, 1.5614),
            ({"cathode": "Zn2+/Zn", "anode": "Cu2+/Cu"}, -1.1037),
        ]
        for payload, expected in cases:
            with self.subTest(payload=payload):
                result = engine.e_cell(payload)
                self.assertAlmostEqual(result["value"], expected, places=4)
                self.assertAlmostEqual(result["E0_cell_V"], expected, places=4)

    def test_nernst_and_faraday(self) -> None:
        nernst = engine.nernst({"E0": 1.1, "n": 2, "Q": 10.0})
        self.assertAlmostEqual(nernst["value"], 1.0704203, places=6)
        copper = engine.faraday({"current": 2.0, "time": 1800.0, "electrons": 2, "molarMass": 63.546})
        self.assertAlmostEqual(copper["value"], 1.1854941832789745, places=9)
        self.assertAlmostEqual(copper["mass_g"], 1.1854941832789745, places=9)
        silver = engine.faraday({"current": 1.0, "time": 3600.0, "electrons": 1, "molarMass": 107.87})
        self.assertAlmostEqual(silver["value"], 4.024777564293676, places=9)


class ThermochemistryTests(unittest.TestCase):
    def test_hess_law_from_formation_enthalpies(self) -> None:
        result = engine.hess(
            {
                "equation": "CH4 + 2O2 -> CO2 + 2H2O",
                "formation": {"CH4": -74.81, "O2": 0.0, "CO2": -393.51, "H2O": -285.83},
            }
        )
        self.assertAlmostEqual(result["value"], -890.36, places=6)
        self.assertAlmostEqual(result["dH_kJ"], -890.36, places=6)

    def test_calorimetry_and_gibbs(self) -> None:
        heat = engine.q_calorimetry({"mass": 100.0, "c": 4.184, "deltaT": 10.0})
        self.assertAlmostEqual(heat["value"], 4184.0, places=9)
        gibbs = engine.gibbs({"dH": 100.0, "dS": 200.0, "T": 298.15})
        self.assertAlmostEqual(gibbs["value"], 40.37, places=6)

    def test_equilibrium_and_cell_relations(self) -> None:
        equilibrium = engine.equilibrium_from_gibbs({"dG": -50.0, "T": 298.15})
        self.assertAlmostEqual(equilibrium["value"], 574938003.485542, delta=1.0)
        from_k = engine.gibbs_from_k({"K": 100000.0, "T": 298.15})
        self.assertAlmostEqual(from_k["value"], -28.540047512150284, places=9)
        cell = engine.cell_potential_from_gibbs({"dG": -212.3, "n": 2})
        self.assertAlmostEqual(cell["value"], 1.100167224049972, places=9)


class ApiSurfaceTests(unittest.TestCase):
    def test_contract_aliases_are_callable(self) -> None:
        names = [
            "empiricalFormula", "molecularFormula", "hydrateFormula", "predictProducts",
            "netIonic", "netIonicEquation", "oxidationStates", "stoichiometry", "percentYield",
            "strongAcidPH", "strongBasePH", "weakAcidPH", "weakBasePH", "bufferPH", "titrationStrong",
            "eCell", "nernst", "faraday", "hess", "qCalorimetry", "gibbs",
            "equilibriumFromGibbs", "gibbsFromK", "cellPotentialFromGibbs",
        ]
        for name in names:
            with self.subTest(name=name):
                self.assertTrue(callable(getattr(engine, name, None)), name)

    def test_missing_formation_data_is_reported(self) -> None:
        with self.assertRaises(ValueError):
            engine.hess({"equation": "H2 + O2 -> H2O", "formation": {"H2": 0.0}})
        with self.assertRaises(ValueError):
            engine.stoichiometry({"equation": "H2 + O2 -> H2O"})

    def test_prediction_failure_is_structured(self) -> None:
        result = engine.predict_products({"reactants": "not a formula !!"})
        self.assertFalse(result["ok"])
        self.assertIn("error", result)


if __name__ == "__main__":
    unittest.main()
