"""Tests for equation_editor.thermo (thermodynamics, equilibrium, electrochemistry).

Run from the directory that contains equation_editor/ and data/:

    python3 -m unittest discover -s tests -p "test_*.py" -v
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor import thermo as T  # noqa: E402


def find_node() -> str | None:
    env = os.environ.get("NODE_BIN")
    if env and Path(env).exists():
        return env
    found = shutil.which("node")
    if found:
        return found
    candidate = Path.home() / ".local" / "node" / "bin" / "node"
    if candidate.exists():
        return str(candidate)
    return None


class TestDataIntegrity(unittest.TestCase):
    def test_dataset_size(self):
        self.assertGreaterEqual(len(T.THERMO_DATA["species"]), 150)
        self.assertGreaterEqual(len(T.THERMO_DATA["reductionPotentials"]), 30)
        self.assertGreaterEqual(len(T.THERMO_DATA["specificHeats"]), 15)

    def test_required_fields(self):
        for sp in T.THERMO_DATA["species"]:
            for key in ("formula", "state", "name", "dHf", "dGf", "S"):
                self.assertIn(key, sp, f"{sp.get('formula')} missing {key}")
            self.assertIsInstance(sp["dHf"], (int, float))
            self.assertIsInstance(sp["dGf"], (int, float))
            self.assertIsInstance(sp["S"], (int, float))
        for pot in T.THERMO_DATA["reductionPotentials"]:
            for key in ("id", "half_reaction", "E0_V", "n", "oxidized", "reduced"):
                self.assertIn(key, pot)
            self.assertGreater(pot["n"], 0)

    def test_formation_gibbs_consistency(self):
        """Delta_f G° = Delta_f H° - T Delta_f S° at 298.15 K for every entry."""
        # Per-atom entropies of the standard states, derived from the dataset itself
        s_atom = {}
        for sp in T.THERMO_DATA["species"]:
            if sp["dHf"] == 0 and sp["dGf"] == 0:
                p = T.parse_formula(sp["formula"])
                if len(p["elements"]) == 1 and p["charge"] == 0:
                    el, n = next(iter(p["elements"].items()))
                    s_atom[el] = sp["S"] / n
        self.assertIn("H", s_atom)
        self.assertIn("O", s_atom)
        for sp in T.THERMO_DATA["species"]:
            if sp["dHf"] == 0 and sp["dGf"] == 0:
                continue
            p = T.parse_formula(sp["formula"])
            h = p["elements"].get("H", 0)
            z = p["charge"]
            sum_other = sum(n * s_atom[el] for el, n in p["elements"].items() if el != "H")
            dSf = sp["S"] + (z - h) * s_atom["H"] - sum_other
            dG_calc = sp["dHf"] - T.T_STD * dSf / 1000.0
            self.assertAlmostEqual(
                dG_calc, sp["dGf"], delta=2.0,
                msg=f"Delta_f G inconsistency for {sp['formula']}({sp['state']})",
            )

    def test_reduction_potentials_balanced_and_unique(self):
        ids = set()
        for pot in T.THERMO_DATA["reductionPotentials"]:
            self.assertNotIn(pot["id"], ids)
            ids.add(pot["id"])
            parsed = T._parse_half_reaction(pot["half_reaction"])
            self.assertEqual(parsed["n_electrons"], pot["n"], pot["id"])
            # standard hydrogen electrode is the zero of the scale
        self.assertAlmostEqual(T.standard_potential("H+/H2")["E0_V"], 0.0, places=9)

    def test_constants(self):
        self.assertAlmostEqual(T.R_GAS, 8.314462618, places=9)
        self.assertAlmostEqual(T.FARADAY, 96485.33212, places=5)
        # 1.00 mol ideal gas at 273.15 K and 1 atm occupies 22.4 L
        self.assertAlmostEqual(T.CONSTANTS["standard_molar_volume_273K_1atm_L"], 22.41396954, places=6)
        self.assertEqual(f"{T.CONSTANTS['standard_molar_volume_273K_1atm_L']:.1f}", "22.4")

    def test_sources_and_licences(self):
        meta = T.THERMO_DATA["meta"]
        text = " ".join(s["citation"] + " " + s["licence"] for s in meta["sources"])
        self.assertIn("NIST", text)
        self.assertIn("1998", text)
        self.assertIn("CRC", text)
        self.assertIn("2016", text)
        self.assertIn("public domain", text.lower())

    def test_validation_script_passes(self):
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "validate_thermo_data.py")],
                              capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("OK: data/thermo.json is internally consistent", proc.stdout)
        self.assertNotIn("warning:", proc.stdout)

    def test_js_data_in_sync_with_json(self):
        js_path = ROOT / "app" / "js" / "core" / "thermo-data.js"
        self.assertTrue(js_path.is_file(), "thermo-data.js is missing; run scripts/build_data_modules.py")
        text = js_path.read_text(encoding="utf-8")
        start = text.index("const THERMO_DATA = ") + len("const THERMO_DATA = ")
        end = text.index(";\n\nexport default THERMO_DATA;", start)
        js_data = json.loads(text[start:end])
        json_data = json.loads((ROOT / "data" / "thermo.json").read_text(encoding="utf-8"))
        self.assertEqual(js_data, json_data)


class TestFormulaParsing(unittest.TestCase):
    def test_formula_cases(self):
        cases = {
            "H2O": ({"H": 2, "O": 1}, 0),
            "C6H12O6": ({"C": 6, "H": 12, "O": 6}, 0),
            "Ca(OH)2": ({"Ca": 1, "O": 2, "H": 2}, 0),
            "Al2(SO4)3": ({"Al": 2, "S": 3, "O": 12}, 0),
            "K4[Fe(CN)6]": ({"K": 4, "Fe": 1, "C": 6, "N": 6}, 0),
            "SO4^2-": ({"S": 1, "O": 4}, -2),
            "Fe2+": ({"Fe": 1}, 2),
            "Fe^2+": ({"Fe": 1}, 2),
            "Fe^{2+}": ({"Fe": 1}, 2),
            "Fe²⁺": ({"Fe": 1}, 2),
            "SO₄²⁻": ({"S": 1, "O": 4}, -2),
            "NH4+": ({"N": 1, "H": 4}, 1),
            "MnO4-": ({"Mn": 1, "O": 4}, -1),
            "MnO4^-": ({"Mn": 1, "O": 4}, -1),
            "Cr2O7^2-": ({"Cr": 2, "O": 7}, -2),
            "CH3COO-": ({"C": 2, "H": 3, "O": 2}, -1),
            "[Fe(CN)6]3-": ({"Fe": 1, "C": 6, "N": 6}, -3),
            "Fe(CN)6^3-": ({"Fe": 1, "C": 6, "N": 6}, -3),
            "CuSO4·5H2O": ({"Cu": 1, "S": 1, "O": 9, "H": 10}, 0),
            "CuSO4.5H2O": ({"Cu": 1, "S": 1, "O": 9, "H": 10}, 0),
            "CaSO4·2H2O": ({"Ca": 1, "S": 1, "O": 6, "H": 4}, 0),
            "^{238}_{92}U": ({"U": 1}, 0),
            "e-": ({}, -1),
            "S2-": ({"S": 1}, -2),
            "O2-": ({"O": 1}, -2),
        }
        for formula, (elements, charge) in cases.items():
            r = T.parse_formula(formula)
            self.assertEqual(r["elements"], elements, formula)
            self.assertEqual(r["charge"], charge, formula)
        self.assertTrue(T.parse_formula("e-")["is_electron"])

    def test_state_symbols(self):
        r = T.parse_formula("H2O(l)")
        self.assertEqual(r["state"], "l")
        self.assertEqual(r["elements"], {"H": 2, "O": 1})
        self.assertEqual(T.parse_formula("Fe3+(aq)")["state"], "aq")
        self.assertEqual(T.parse_formula("AgCl(s)")["state"], "s")
        self.assertEqual(T.parse_formula("CO2(g)")["state"], "g")
        self.assertEqual(T.parse_formula("Na+(aq, 1 M)")["charge"], 1)

    def test_parse_errors(self):
        with self.assertRaises(T.ThermoError):
            T.parse_formula("")
        with self.assertRaises(T.ThermoError):
            T.parse_formula("Xx2O")
        with self.assertRaises(T.ThermoError):
            T.parse_formula("Ca(OH2")

    def test_species_lookup(self):
        self.assertEqual(T.species_data("water")["formula"], "H2O")
        self.assertEqual(T.species_data("H2O")["state"], "l")  # standard state preferred
        self.assertEqual(T.species_data("H2O(g)")["dHf"], -241.82)
        self.assertEqual(T.species_data("water(l)")["dHf"], -285.83)
        self.assertAlmostEqual(T.species_data("CH4")["dGf"], -50.72, places=2)
        self.assertEqual(T.species_data("CaSO4·2H2O")["state"], "s")
        self.assertEqual(T.species_data("OH-")["dGf"], -157.244)
        with self.assertRaises(T.ThermoError):
            T.species_data("H2O(s)")
        with self.assertRaises(T.ThermoError):
            T.species_data("Unobtainium")


class TestBalancing(unittest.TestCase):
    def test_common_reactions(self):
        cases = {
            "CH4 + O2 -> CO2 + H2O": [1, 2, 1, 2],
            "CH4 + 2O2 -> CO2 + 2H2O": [1, 2, 1, 2],
            "Fe2O3 + CO -> Fe + CO2": [1, 3, 2, 3],
            "C3H8 + O2 -> CO2 + H2O": [1, 5, 3, 4],
            "N2 + H2 <=> NH3": [1, 3, 2],
            "MnO4- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O": [1, 5, 8, 1, 5, 4],
            "Cr2O7^2- + Fe2+ + H+ -> Cr3+ + Fe3+ + H2O": [1, 6, 14, 2, 6, 7],
            "CuSO4·5H2O -> CuSO4 + H2O": [1, 1, 5],
            "CaCO3 -> CaO + CO2": [1, 1, 1],
            "Fe2+ + Cl2 -> Fe3+ + Cl-": [2, 1, 2, 2],
        }
        for eq, expected in cases.items():
            r = T.balance_reaction(eq)
            self.assertTrue(r["verified"], eq)
            self.assertEqual(r["coefficients"], expected, eq)
            self.assertTrue(r["latex"].startswith("\\ce{"))

    def test_charged_species_before_parenthesised_phase(self):
        r = T.parse_reaction("NH4+(aq) <=> H+(aq) + NH3(aq)")
        self.assertEqual(r["integer_coefficients"], [1, 1, 1])
        self.assertEqual(r["reactants"][0]["parsed"]["state"], "aq")
        r2 = T.parse_reaction("Ag+(aq) + 2NH3(aq) <=> Ag(NH3)2^+(aq)")
        self.assertEqual(r2["integer_coefficients"], [1, 2, 1])
        product = r2["products"][0]["parsed"]
        self.assertEqual(product["charge"], 1)
        self.assertEqual(product["elements"]["N"], 2)
        self.assertEqual(product["state"], "aq")

    def test_fractional_coefficients_as_written(self):
        r = T.parse_reaction("H2 + 1/2 O2 -> H2O")
        self.assertTrue(r["as_written_balanced"])
        self.assertEqual(r["coefficients"], [1.0, 0.5, 1.0])
        self.assertEqual(r["integer_coefficients"], [2, 1, 2])
        self.assertEqual(r["equation"], "H2 + 1/2 O2 -> H2O")
        self.assertEqual(r["balanced_equation"], "2H2 + O2 -> 2H2O")

    def test_conditions_and_unicode_arrows(self):
        r = T.balance_reaction("N2 + H2 ->[catalyst][heat] NH3")
        self.assertIn("[catalyst][heat]", r["equation"])
        r2 = T.balance_reaction("CH4 + O2 → CO2 + H2O")
        self.assertEqual(r2["coefficients"], [1, 2, 1, 2])
        r3 = T.balance_reaction("N2 + 3H2 ⇌ 2NH3")
        self.assertEqual(r3["coefficients"], [1, 3, 2])

    def test_unbalanceable_raises(self):
        with self.assertRaises(T.ThermoError):
            T.balance_reaction("NaCl + H2O -> NaOH + Cl2")
        with self.assertRaises(T.ThermoError):
            T.balance_reaction("H2O")
        mixed = T.balance_reaction("H2 + O2 -> H2O + H2O2 + O2")
        self.assertTrue(mixed["verified"])
        self.assertEqual(mixed["coefficients"], [3, 3, 2, 1, 1])
        self.assertTrue(mixed["underdetermined"])
        self.assertEqual(mixed["degrees_of_freedom"], 3)
        self.assertTrue(mixed["alternatives"])
        underdetermined = T.balance_reaction("Cu + HNO3 -> Cu(NO3)2 + NO + NO2 + H2O")
        self.assertEqual(underdetermined["coefficients"], [2, 6, 2, 1, 1, 3])
        self.assertTrue(underdetermined["underdetermined"])
        self.assertEqual(underdetermined["selection_rule"], "smallest-total-coefficients")
        self.assertTrue(underdetermined["alternatives"])


class TestThermochemistry(unittest.TestCase):
    def test_methane_combustion(self):
        eq = "CH4(g) + 2O2(g) -> CO2(g) + 2H2O(l)"
        h = T.reaction_enthalpy(eq)
        self.assertAlmostEqual(h["dH_kJ"], -890.36, delta=0.05)
        self.assertTrue(h["exothermic"])
        s = T.reaction_entropy(eq)
        self.assertAlmostEqual(s["dS_J_per_mol_K"], -243.00, delta=0.1)
        g = T.reaction_gibbs(eq)
        self.assertAlmostEqual(g["dG_kJ"], -817.91, delta=0.1)
        self.assertAlmostEqual(g["dG_from_formation_kJ"], -817.90, delta=0.1)
        self.assertTrue(g["spontaneous"])
        self.assertEqual(g["classification"], "spontaneous")
        self.assertIn("steps", g)
        self.assertGreaterEqual(len(g["steps"]), 5)

    def test_water_phase_matters(self):
        liq = T.reaction_enthalpy("CH4(g) + 2O2(g) -> CO2(g) + 2H2O(l)")["dH_kJ"]
        gas = T.reaction_enthalpy("CH4(g) + 2O2(g) -> CO2(g) + 2H2O(g)")["dH_kJ"]
        self.assertAlmostEqual(gas - liq, 2 * 44.01, delta=0.1)

    def test_calcium_carbonate_decomposition(self):
        eq = "CaCO3(s) -> CaO(s) + CO2(g)"
        h = T.reaction_enthalpy(eq)
        self.assertAlmostEqual(h["dH_kJ"], 178.32, delta=0.05)
        s = T.reaction_entropy(eq)
        self.assertAlmostEqual(s["dS_J_per_mol_K"], 160.59, delta=0.1)
        g = T.reaction_gibbs(eq)
        self.assertAlmostEqual(g["dG_kJ"], 130.44, delta=0.1)
        self.assertAlmostEqual(g["T_crossover_K"], 1110.4, delta=1.0)
        self.assertFalse(g["spontaneous"])
        self.assertEqual(g["classification"], "nonspontaneous")
        hot = T.reaction_gibbs(eq, 1200.0)
        self.assertLess(hot["dG_kJ"], 0)
        self.assertTrue(hot["spontaneous"])

    def test_ammonia_synthesis(self):
        eq = "N2(g) + 3H2(g) -> 2NH3(g)"
        self.assertAlmostEqual(T.reaction_enthalpy(eq)["dH_kJ"], -91.88, delta=0.05)
        self.assertAlmostEqual(T.reaction_entropy(eq)["dS_J_per_mol_K"], -198.75, delta=0.1)
        g = T.reaction_gibbs(eq)
        self.assertAlmostEqual(g["dG_kJ"], -32.62, delta=0.2)
        self.assertTrue(g["spontaneous"])
        # entropy-opposed exothermic reaction: spontaneous below the crossover temperature
        self.assertIn("T_crossover_K", g)
        self.assertAlmostEqual(g["T_crossover_K"], 91.88 * 1000 / 198.75, delta=2.0)

    def test_neutralisation_and_ethanol(self):
        n = T.reaction_enthalpy("HCl(aq) + NaOH(aq) -> NaCl(aq) + H2O(l)")
        self.assertAlmostEqual(n["dH_kJ"], -55.82, delta=0.2)
        e = T.reaction_enthalpy("C2H5OH(l) + 3O2(g) -> 2CO2(g) + 3H2O(l)")
        self.assertAlmostEqual(e["dH_kJ"], -1366.8, delta=0.5)
        eg = T.reaction_gibbs("C2H5OH(l) + 3O2(g) -> 2CO2(g) + 3H2O(l)")
        self.assertAlmostEqual(eg["dG_kJ"], -1325.3, delta=1.0)

    def test_gibbs_from_delta_h_delta_s_quadrants(self):
        # always spontaneous
        r = T.gibbs_from_delta_h_delta_s(-100, 50, 298.15)
        self.assertTrue(r["spontaneous"])
        self.assertNotIn("T_crossover_K", r)
        # never spontaneous
        r = T.gibbs_from_delta_h_delta_s(100, -50, 298.15)
        self.assertFalse(r["spontaneous"])
        self.assertNotIn("T_crossover_K", r)
        # entropy driven (high T)
        r = T.gibbs_from_delta_h_delta_s(100, 200, 298.15)
        self.assertAlmostEqual(r["dG_kJ"], 100 - 298.15 * 0.2, places=4)
        self.assertAlmostEqual(r["T_crossover_K"], 500.0, places=6)
        self.assertFalse(r["spontaneous"])
        self.assertTrue(T.gibbs_from_delta_h_delta_s(100, 200, 600.0)["spontaneous"])
        # enthalpy driven (low T)
        r = T.gibbs_from_delta_h_delta_s(-100, -200, 298.15)
        self.assertTrue(r["spontaneous"])
        self.assertAlmostEqual(r["T_crossover_K"], 500.0, places=6)
        self.assertFalse(T.gibbs_from_delta_h_delta_s(-100, -200, 600.0)["spontaneous"])
        # at the crossover temperature Delta G is zero
        r = T.gibbs_from_delta_h_delta_s(100, 200, 500.0)
        self.assertAlmostEqual(r["dG_kJ"], 0.0, places=9)
        self.assertEqual(r["classification"], "equilibrium")

    def test_equilibrium_constant_from_thermo(self):
        eq = "N2(g) + 3H2(g) -> 2NH3(g)"
        r = T.equilibrium_constant_from_thermo(eq)
        self.assertAlmostEqual(r["dG_kJ"], -32.6227, delta=0.2)
        self.assertAlmostEqual(math.log(r["K"]), -r["dG_kJ"] * 1000 / (T.R_GAS * T.T_STD), places=9)
        # K = 1 corresponds to zero Gibbs energy
        self.assertAlmostEqual(T.delta_g_from_k(1.0)["dG_kJ"], 0.0, places=9)
        # water formation at 298.15 K has a huge equilibrium constant
        rw = T.equilibrium_constant_from_thermo("H2(g) + 1/2 O2(g) -> H2O(l)")
        self.assertAlmostEqual(rw["dG_kJ"], -237.13, delta=0.1)
        self.assertGreater(rw["K"], 1e40)
        # round trip Delta G -> K -> Delta G
        back = T.delta_g_from_k(rw["K"])
        self.assertAlmostEqual(back["dG_kJ"], rw["dG_kJ"], places=5)

    def test_hess_law(self):
        terms = [
            {"equation": "C(s) + O2(g) -> CO2(g)", "dH_kJ": -393.51, "factor": 2},
            {"equation": "CO(g) + 1/2 O2(g) -> CO2(g)", "dH_kJ": -283.0, "factor": -2},
        ]
        r = T.hess_law(terms, target="2C(s) + O2(g) -> 2CO(g)")
        self.assertEqual(r["equation"], "2C(s) + O2(g) -> 2CO(g)")
        self.assertAlmostEqual(r["dH_kJ"], -221.02, places=4)
        self.assertAlmostEqual(r["dH_target_kJ"], -221.02, places=4)
        self.assertTrue(r["matches_target"])
        # scaling to a doubled target
        r2 = T.hess_law(terms, target="4C(s) + 2O2(g) -> 4CO(g)")
        self.assertAlmostEqual(r2["dH_target_kJ"], -442.04, places=3)
        # mismatch is rejected rather than silently accepted
        with self.assertRaises(T.ThermoError):
            T.hess_law(terms, target="C(s) + O2(g) -> CO2(g)")
        # direct route without a target
        r3 = T.hess_law([{"equation": "CaCO3(s) -> CaO(s) + CO2(g)", "dH_kJ": 178.32}])
        self.assertAlmostEqual(r3["dH_kJ"], 178.32, places=6)

    def test_missing_species_reports_name(self):
        with self.assertRaises(T.ThermoError) as ctx:
            T.reaction_enthalpy("S(s) + 3F2(g) -> SF6(g)")
        self.assertIn("SF6", str(ctx.exception))


class TestCalorimetry(unittest.TestCase):
    def test_q_mc_delta_t(self):
        r = T.calorimetry({"mass_g": 100.0, "cp_J_per_g_K": 4.184, "delta_T_K": 25.0})
        self.assertAlmostEqual(r["q_J"], 10460.0, places=6)
        self.assertAlmostEqual(r["q_kJ"], 10.46, places=6)
        self.assertEqual(r["solved_for"], "q_J")
        self.assertTrue(r["steps"])

    def test_solve_each_missing_quantity(self):
        self.assertAlmostEqual(T.calorimetry({"q_J": 10460.0, "cp_J_per_g_K": 4.184, "delta_T_K": 25.0})["mass_g"], 100.0, places=8)
        self.assertAlmostEqual(T.calorimetry({"q_J": 10460.0, "mass_g": 100.0, "delta_T_K": 25.0})["cp_J_per_g_K"], 4.184, places=8)
        self.assertAlmostEqual(T.calorimetry({"q_J": 10460.0, "mass_g": 100.0, "cp_J_per_g_K": 4.184})["delta_T_K"], 25.0, places=8)
        self.assertAlmostEqual(T.calorimetry({"q_J": 10460.0, "heat_capacity_J_per_K": 418.4})["delta_T_K"], 25.0, places=8)
        self.assertAlmostEqual(T.calorimetry({"heat_capacity_J_per_K": 418.4, "delta_T_K": 25.0})["q_J"], 10460.0, places=6)

    def test_reaction_calorimetry(self):
        r = T.reaction_calorimetry({"mass_g": 100.0, "cp_J_per_g_K": 4.184, "delta_T_K": 5.0, "moles": 0.05})
        self.assertAlmostEqual(r["q_surroundings_J"], 2092.0, places=6)
        self.assertAlmostEqual(r["q_reaction_J"], -2092.0, places=6)
        self.assertAlmostEqual(r["dH_kJ_per_mol"], -41.84, places=6)
        # endothermic direction (temperature falls)
        r2 = T.reaction_calorimetry({"mass_g": 100.0, "delta_T_K": -5.0, "moles": 0.05})
        self.assertGreater(r2["dH_kJ_per_mol"], 0)

    def test_calorimetry_errors(self):
        with self.assertRaises(T.ThermoError):
            T.calorimetry({"mass_g": 100.0})
        with self.assertRaises(T.ThermoError):
            T.calorimetry({"mass_g": 100.0, "cp_J_per_g_K": 4.184, "delta_T_K": 0.0, "q_J": 10.0})  # still solvable? dT given -> q/product ok
        with self.assertRaises(T.ThermoError):
            T.reaction_calorimetry({"mass_g": 100.0, "delta_T_K": 5.0, "moles": 0.0})


class TestEquilibrium(unittest.TestCase):
    def test_equilibrium_expressions(self):
        r = T.equilibrium_expression("N2(g) + 3H2(g) <=> 2NH3(g)")
        self.assertEqual(r["kc_expression"], "[NH3]^2 / ([N2][H2]^3)")
        self.assertEqual(r["kp_expression"], "P(NH3)^2 / (P(N2)P(H2)^3)")
        self.assertEqual(r["delta_n_gas"], -2)
        r2 = T.equilibrium_expression("CaCO3(s) <=> CaO(s) + CO2(g)")
        self.assertEqual(r2["kc_expression"], "[CO2]")
        self.assertEqual(r2["kp_expression"], "P(CO2)")
        self.assertEqual(r2["delta_n_gas"], 1)
        self.assertEqual(len(r2["omitted"]), 2)
        r3 = T.equilibrium_expression("CH3COOH(aq) <=> H+(aq) + CH3COO-(aq)")
        self.assertEqual(r3["kc_expression"], "[H+][CH3COO-] / [CH3COOH]")
        self.assertEqual(r3["delta_n_gas"], 0)
        r4 = T.equilibrium_expression("2H2(g) + O2(g) <=> 2H2O(g)")
        self.assertEqual(r4["kc_expression"], "[H2O]^2 / ([H2]^2[O2])")
        self.assertEqual(r4["delta_n_gas"], -1)
        self.assertIn("\\frac", r4["kc_latex"])

    def test_kp_kc_conversion(self):
        r = T.kp_from_kc(1.0, -2, 298.15)
        expected = 1.0 / (0.082057366080960 * 298.15) ** 2
        self.assertAlmostEqual(r["Kp"], expected, places=12)
        back = T.kc_from_kp(r["Kp"], -2, 298.15)
        self.assertAlmostEqual(back["Kc"], 1.0, places=10)
        # bar vs atm differ by (1.01325)^delta_n
        rb = T.kp_from_kc(1.0, -1, 298.15, "bar")
        ra = T.kp_from_kc(1.0, -1, 298.15, "atm")
        self.assertAlmostEqual(rb["Kp"] / ra["Kp"], 1.0 / 1.01325, places=6)
        with self.assertRaises(T.ThermoError):
            T.kp_from_kc(1.0, 0, 298.15, "torr")
        with self.assertRaises(T.ThermoError):
            T.kp_from_kc(-1.0, 0)

    def test_reaction_quotient_and_direction(self):
        r = T.reaction_quotient("N2(g) + 3H2(g) <=> 2NH3(g)", {"N2": 1.0, "H2": 3.0, "NH3": 0.5})
        self.assertAlmostEqual(r["Q"], 0.25 / 27.0, places=12)
        d = T.equilibrium_direction(r["Q"], 0.5)
        self.assertEqual(d["direction"], "forward")
        self.assertEqual(T.equilibrium_direction(2.0, 0.5)["direction"], "reverse")
        self.assertEqual(T.equilibrium_direction(0.5, 0.5)["direction"], "equilibrium")
        # zero reactant -> Q unbounded -> forward
        r0 = T.reaction_quotient("N2(g) + 3H2(g) <=> 2NH3(g)", {"N2": 1.0, "H2": 0.0, "NH3": 0.5})
        self.assertIsNone(r0["Q"])
        self.assertTrue(r0["infinite"])
        self.assertEqual(T.equilibrium_direction(r0["Q"], 0.5)["direction"], "forward")
        with self.assertRaises(T.ThermoError):
            T.reaction_quotient("N2(g) + 3H2(g) <=> 2NH3(g)", {"N2": 1.0})
        with self.assertRaises(T.ThermoError):
            T.equilibrium_direction(1.0, 0.0)

    def test_ice_quadratic_hi(self):
        r = T.solve_ice("H2(g) + I2(g) <=> 2HI(g)", 50.0, {"H2": 1.0, "I2": 1.0})
        self.assertEqual(r["method"], "quadratic")
        self.assertEqual(r["direction"], "forward")
        x = r["x"]
        self.assertAlmostEqual(x, 0.7795187908, places=8)
        self.assertAlmostEqual(r["equilibrium"]["H2(g)"], 1.0 - x, places=10)
        self.assertAlmostEqual(r["equilibrium"]["HI(g)"], 2 * x, places=10)
        self.assertAlmostEqual(r["Q_equilibrium"], 50.0, places=7)
        self.assertLess(r["residual"], 1e-10)
        self.assertIsNotNone(r["quadratic"])
        self.assertEqual(r["quadratic"]["a"], -46.0)
        self.assertEqual(len(r["ice"]), 3)
        self.assertEqual(r["ice"][2]["change"], "+2x")

    def test_ice_quadratic_pcl5(self):
        r = T.solve_ice("PCl5(g) <=> PCl3(g) + Cl2(g)", 0.042, {"PCl5": 1.0})
        self.assertEqual(r["method"], "quadratic")
        x = r["x"]
        self.assertAlmostEqual(x, (-0.042 + math.sqrt(0.042 ** 2 + 4 * 0.042)) / 2, places=10)
        self.assertAlmostEqual(r["equilibrium"]["PCl5(g)"] * r["equilibrium"]["PCl3(g)"] ** 2 / r["equilibrium"]["PCl5(g)"] ** 2 * 1, r["equilibrium"]["PCl3(g)"] ** 2 / r["equilibrium"]["PCl5(g)"], places=9)
        self.assertAlmostEqual(r["equilibrium"]["PCl3(g)"] ** 2 / r["equilibrium"]["PCl5(g)"], 0.042, places=9)

    def test_ice_acetic_acid_ph_288(self):
        """0.10 M acetic acid, Ka = 1.8e-5: exact quadratic gives pH 2.88 (not 2.87)."""
        r = T.solve_ice("CH3COOH(aq) <=> H+(aq) + CH3COO-(aq)", 1.8e-5, {"CH3COOH": 0.10})
        self.assertEqual(r["method"], "quadratic")
        h = r["equilibrium"]["H+(aq)"]
        self.assertAlmostEqual(h, 0.00133267, places=7)
        ph = -math.log10(h)
        self.assertAlmostEqual(ph, 2.8753, places=3)
        self.assertEqual(f"{ph:.2f}", "2.88")
        # quadratic approximation would give 2.87; the exact root is 2.88
        approx = -math.log10(math.sqrt(1.8e-5 * 0.10))
        self.assertEqual(f"{approx:.2f}", "2.87")

    def test_ice_cubic_bisection(self):
        r = T.solve_ice("N2(g) + 3H2(g) <=> 2NH3(g)", 0.10, {"N2": 1.0, "H2": 3.0})
        self.assertEqual(r["method"], "bisection")
        self.assertEqual(r["polynomial_degree"], 4)
        x = r["x"]
        self.assertAlmostEqual((2 * x) ** 2 / ((1 - x) * (3 - 3 * x) ** 3), 0.10, places=8)
        self.assertLess(r["residual"], 1e-8)
        self.assertAlmostEqual(r["equilibrium"]["N2(g)"], 1 - x, places=10)
        self.assertAlmostEqual(r["equilibrium"]["H2(g)"], 3 - 3 * x, places=10)
        self.assertAlmostEqual(r["equilibrium"]["NH3(g)"], 2 * x, places=10)

    def test_ice_reverse_direction(self):
        fwd = T.solve_ice("H2(g) + I2(g) <=> 2HI(g)", 50.0, {"H2": 1.0, "I2": 1.0})
        rev = T.solve_ice("H2(g) + I2(g) <=> 2HI(g)", 50.0, {"HI": 2.0})
        self.assertEqual(rev["direction"], "reverse")
        self.assertLess(rev["x"], 0)
        self.assertTrue(rev["Q0_infinite"])
        for key in fwd["equilibrium"]:
            self.assertAlmostEqual(fwd["equilibrium"][key], rev["equilibrium"][key], places=8)

    def test_ice_with_solid(self):
        # CaCO3(s) <=> CaO(s) + CO2(g): K = [CO2] = 0.005; start with 0.020 M CO2 -> reverse
        r = T.solve_ice("CaCO3(s) <=> CaO(s) + CO2(g)", 0.005, {"CO2": 0.02})
        self.assertEqual(r["direction"], "reverse")
        self.assertAlmostEqual(r["x"], -0.015, places=10)
        self.assertEqual(list(r["equilibrium"].keys()), ["CO2(g)"])
        self.assertAlmostEqual(r["equilibrium"]["CO2(g)"], 0.005, places=10)

    def test_ice_errors(self):
        with self.assertRaises(T.ThermoError):
            T.solve_ice("H2(g) + I2(g) <=> 2HI(g)", 0.0, {"H2": 1.0})
        with self.assertRaises(T.ThermoError):
            T.solve_ice("H2O(s) <=> H2O(l)", 1.0)  # no dissolved or gaseous species
        with self.assertRaises(T.ThermoError):
            T.solve_ice("H2(g) + I2(g) <=> 2HI(g)", 50.0, {"H2": -1.0, "I2": 1.0})
        with self.assertRaises(T.ThermoError):
            T.solve_ice("H2(g) + I2(g) <=> 2HI(g)", 50.0, {"H2": 1.0, "I2": 1.0, "N2": 0.5})
        # starting from no CO2, the decomposition produces CO2 up to K = [CO2]
        r = T.solve_ice("CaCO3(s) <=> CaO(s) + CO2(g)", 0.005)
        self.assertEqual(r["direction"], "forward")
        self.assertAlmostEqual(r["x"], 0.005, places=10)
        self.assertAlmostEqual(r["equilibrium"]["CO2(g)"], 0.005, places=10)

    def test_vant_hoff(self):
        r = T.van_t_hoff(K1=5.8e5, T1=298.15, T2=500.0, dH_kJ=-91.88)
        self.assertEqual(r["solved_for"], "K2")
        self.assertAlmostEqual(r["K2"], 5.8e5 * math.exp((-(-91880.0) / T.R_GAS) * (1 / 500.0 - 1 / 298.15)), places=12)
        self.assertAlmostEqual(r["K2"], 0.1841613, places=5)
        back = T.van_t_hoff(K1=r["K1"], K2=r["K2"], T1=r["T1_K"], dH_kJ=-91.88)
        self.assertEqual(back["solved_for"], "T2")
        self.assertAlmostEqual(back["T2_K"], 500.0, places=6)
        back1 = T.van_t_hoff(K2=r["K2"], T1=298.15, T2=500.0, dH_kJ=-91.88)
        self.assertAlmostEqual(back1["K1"], 5.8e5, places=4)
        # endothermic reaction: K increases with temperature
        r2 = T.van_t_hoff(K1=1.0, T1=300.0, T2=400.0, dH_kJ=50.0)
        self.assertGreater(r2["K2"], 1.0)
        # zero enthalpy -> K unchanged
        r0 = T.van_t_hoff(K1=2.0, T1=300.0, T2=400.0, dH_kJ=0.0)
        self.assertAlmostEqual(r0["K2"], 2.0, places=12)
        with self.assertRaises(T.ThermoError):
            T.van_t_hoff(K1=1.0, T1=300.0, dH_kJ=10.0)


class TestElectrochemistry(unittest.TestCase):
    def test_daniell_cell_acceptance_value(self):
        r = T.cell_from_notation("Zn | Zn2+ || Cu2+ | Cu")
        self.assertEqual(r["anode"], "Zn2+/Zn")
        self.assertEqual(r["cathode"], "Cu2+/Cu")
        self.assertAlmostEqual(r["E0_cell_V"], 1.1037, places=4)
        self.assertEqual(r["E0_cell_display"], "1.10 V")
        self.assertEqual(r["n_electrons"], 2)
        self.assertTrue(r["verified"])
        self.assertTrue(r["spontaneous"])
        self.assertAlmostEqual(r["dG_kJ_per_mol"], -212.982, delta=0.05)
        self.assertGreater(r["K"], 1e37)
        # equation is balanced and matches Zn + Cu2+ -> Zn2+ + Cu
        self.assertEqual(sorted(r["equation"].split(" -> ")[0].split(" + ")), sorted(["Zn(s)", "Cu2+"]))
        self.assertEqual(sorted(r["equation"].split(" -> ")[1].split(" + ")), sorted(["Zn2+", "Cu(s)"]))
        self.assertIn("\\ce{", r["latex"])

    def test_cell_variants(self):
        r = T.cell_from_notation("Zn(s) | Zn2+(aq) || Cu2+(aq) | Cu(s)")
        self.assertAlmostEqual(r["E0_cell_V"], 1.1037, places=4)
        r_label = T.cell_from_notation("Zn | Zn2+(1 M) || Cu2+(1 M) | Cu")
        self.assertAlmostEqual(r_label["E0_cell_V"], 1.1037, places=4)
        cuag = T.cell_potential("Ag+/Ag", "Cu2+/Cu")
        self.assertAlmostEqual(cuag["E0_cell_V"], 0.4577, places=4)
        self.assertEqual(cuag["n_electrons"], 2)
        self.assertEqual(cuag["equation"], "2Ag+ + Cu(s) -> 2Ag(s) + Cu2+")
        alcu = T.cell_potential("Cu2+/Cu", "Al3+/Al")
        self.assertAlmostEqual(alcu["E0_cell_V"], 0.3419 + 1.662, places=4)
        self.assertEqual(alcu["n_electrons"], 6)
        self.assertEqual(alcu["equation"], "3Cu2+ + 2Al(s) -> 3Cu(s) + 2Al3+")
        feag = T.cell_from_notation("Pt | Fe2+, Fe3+ || Ag+ | Ag")
        self.assertAlmostEqual(feag["E0_cell_V"], 0.7996 - 0.771, places=4)
        self.assertEqual(feag["n_electrons"], 1)
        # redox half-reactions with H+ and H2O
        mno4 = T.cell_potential("MnO4-/Mn2+", "Fe3+/Fe2+")
        self.assertAlmostEqual(mno4["E0_cell_V"], 1.507 - 0.771, places=4)
        self.assertEqual(mno4["n_electrons"], 5)
        self.assertEqual(mno4["equation"], "MnO4- + 8H+ + 5Fe2+ -> Mn2+ + 4H2O(l) + 5Fe3+")
        self.assertTrue(mno4["verified"])
        cr2o7 = T.cell_potential("Cr2O7^2-/Cr3+", "Fe3+/Fe2+")
        self.assertAlmostEqual(cr2o7["E0_cell_V"], 1.33 - 0.771, places=4)
        self.assertEqual(cr2o7["n_electrons"], 6)
        self.assertEqual(cr2o7["equation"], "Cr2O7^2- + 14H+ + 6Fe2+ -> 2Cr3+ + 7H2O(l) + 6Fe3+")
        self.assertTrue(cr2o7["verified"])
        # reversed cell is non-spontaneous as written
        rev = T.cell_from_notation("Cu | Cu2+ || Zn2+ | Zn")
        self.assertAlmostEqual(rev["E0_cell_V"], -1.1037, places=4)
        self.assertFalse(rev["spontaneous"])

    def test_potential_lookup(self):
        self.assertEqual(T.standard_potential("Cu2+/Cu")["E0_V"], 0.3419)
        self.assertEqual(T.standard_potential("Zn2+/Zn")["E0_V"], -0.7618)
        self.assertEqual(T.standard_potential("Cu2+ + 2e- -> Cu(s)")["id"], "Cu2+/Cu")
        self.assertEqual(T.standard_potential("Zn2+ / Zn")["id"], "Zn2+/Zn")
        with self.assertRaises(T.ThermoError):
            T.standard_potential("Unobtainium+/Unobtainium")

    def test_delta_g_from_cell_consistency(self):
        cell = T.cell_potential("Cu2+/Cu", "Zn2+/Zn")
        dg = T.delta_g_from_e({"n": cell["n_electrons"], "E": cell["E0_cell_V"]})
        self.assertAlmostEqual(dg["dG_kJ_per_mol"], cell["dG_kJ_per_mol"], delta=0.01)
        self.assertAlmostEqual(math.log(dg["K"]), math.log(cell["K"]), places=4)
        self.assertAlmostEqual(dg["dG_J_per_mol"], -2 * T.FARADAY * 1.1037, places=3)

    def test_nernst(self):
        r = T.nernst({"E0": 1.1037, "n": 2, "Q": 1e-4, "T": 298.15})
        expected = 1.1037 - (T.R_GAS * 298.15 / (2 * T.FARADAY)) * math.log(1e-4)
        self.assertAlmostEqual(r["E_V"], expected, places=12)
        self.assertAlmostEqual(r["E_V"], 1.1037 + 4 * 0.0295797, places=5)
        self.assertAlmostEqual(r["slope_V_per_decade"], 0.05916 / 2, places=4)
        # Q = 1 leaves E unchanged
        self.assertAlmostEqual(T.nernst({"E0": 0.4577, "n": 2, "Q": 1.0})["E_V"], 0.4577, places=12)
        # 10-fold change in Q changes E by 0.05916/n volts at 298.15 K
        e1 = T.nernst({"E0": 0.5, "n": 2, "Q": 1.0})["E_V"]
        e2 = T.nernst({"E0": 0.5, "n": 2, "Q": 10.0})["E_V"]
        self.assertAlmostEqual(e1 - e2, 0.05916 / 2, places=4)
        # Q from an equation and concentrations
        r2 = T.nernst({"E0": 1.1037, "n": 2, "equation": "Zn(s) + Cu2+(aq) -> Zn2+(aq) + Cu(s)", "concentrations": {"Zn2+": 0.1, "Cu2+": 1.0}})
        self.assertAlmostEqual(r2["Q"], 0.1, places=12)
        self.assertAlmostEqual(r2["E_V"], 1.1037 - (0.0591593 / 2) * math.log10(0.1), places=4)
        # temperature dependence
        r310 = T.nernst({"E0": 0.4577, "n": 2, "Q": 0.01, "T": 310.0})
        self.assertAlmostEqual(r310["E_V"], 0.4577 - (T.R_GAS * 310 / (2 * T.FARADAY)) * math.log(0.01), places=10)
        with self.assertRaises(T.ThermoError):
            T.nernst({"E0": 1.0, "n": 2, "Q": -1.0})
        with self.assertRaises(T.ThermoError):
            T.nernst({"E0": 1.0, "n": 0, "Q": 1.0})

    def test_faraday(self):
        r = T.faraday({"current_A": 2.0, "time_s": 3600.0, "n": 2, "molarMass_g_per_mol": 63.546})
        self.assertAlmostEqual(r["charge_C"], 7200.0, places=9)
        self.assertAlmostEqual(r["moles_electrons"], 7200.0 / T.FARADAY, places=12)
        self.assertAlmostEqual(r["moles_substance"], 3600.0 / T.FARADAY, places=12)
        self.assertAlmostEqual(r["mass_g"], (3600.0 / T.FARADAY) * 63.546, places=9)
        self.assertAlmostEqual(r["mass_g"], 2.370988, places=4)
        self.assertAlmostEqual(r["time_h"], 1.0, places=12)
        # solve for time from a target mass
        r2 = T.faraday({"mass_g": 1.0, "molarMass_g_per_mol": 63.546, "n": 2, "current_A": 1.0})
        expected_q = (1.0 / 63.546) * 2 * T.FARADAY
        self.assertAlmostEqual(r2["charge_C"], expected_q, places=6)
        self.assertAlmostEqual(r2["time_s"], expected_q, places=6)
        # charge only
        r3 = T.faraday({"charge_C": T.FARADAY, "n": 2, "molarMass_g_per_mol": 63.546})
        self.assertAlmostEqual(r3["moles_electrons"], 1.0, places=12)
        self.assertAlmostEqual(r3["moles_substance"], 0.5, places=12)
        self.assertAlmostEqual(r3["mass_g"], 63.546 / 2, places=6)
        # time unit minutes
        r4 = T.electrolysis({"current_A": 0.5, "time_min": 10.0, "n": 1, "molarMass_g_per_mol": 107.8682})
        self.assertEqual(r4["tool"], "electrolysis")
        self.assertAlmostEqual(r4["charge_C"], 300.0, places=9)
        self.assertAlmostEqual(r4["time_s"], 600.0, places=9)
        self.assertAlmostEqual(r4["mass_g"], (300.0 / T.FARADAY) * 107.8682, places=6)
        # inconsistent inputs are rejected
        with self.assertRaises(T.ThermoError):
            T.faraday({"current_A": 2.0, "time_s": 3600.0, "charge_C": 1000.0, "n": 2})
        with self.assertRaises(T.ThermoError):
            T.faraday({"current_A": 2.0, "time_s": 3600.0})


class TestCoupledEquilibria(unittest.TestCase):
    def test_solubility_with_complexation(self):
        r = T.solve_coupled_equilibria([
            {"label": "dissolution", "equation": "AgCl(s) <=> Ag+(aq) + Cl-(aq)", "K": 1.8e-10},
            {"label": "complex", "equation": "Ag+(aq) + 2NH3(aq) <=> Ag(NH3)2^+(aq)", "K": 1.7e7},
        ], {"NH3": 0.10})
        self.assertTrue(r["ok"])
        self.assertEqual(r["tool"], "solve_coupled_equilibria")
        self.assertTrue(r["converged"])
        self.assertLess(r["residual"], 1e-9)
        self.assertLess(r["max_log_residual"], 1e-9)
        eq = r["equilibrium"]
        self.assertAlmostEqual(eq["Ag+(aq)"] * eq["Cl-(aq)"] / 1.8e-10, 1.0, places=8)
        self.assertAlmostEqual(eq["Ag(NH3)2^+(aq)"] / (eq["Ag+(aq)"] * eq["NH3(aq)"] ** 2) / 1.7e7, 1.0, places=8)
        # ligand balance and silver/chloride balance (AgCl supplies both)
        self.assertAlmostEqual(eq["NH3(aq)"] + 2.0 * eq["Ag(NH3)2^+(aq)"], 0.10, places=12)
        self.assertAlmostEqual(eq["Cl-(aq)"], eq["Ag(NH3)2^+(aq)"] + eq["Ag+(aq)"], places=12)
        # complexation dissolves far more AgCl than water alone would
        self.assertGreater(eq["Cl-(aq)"], 0.004)
        self.assertAlmostEqual(r["extents"]["dissolution"], eq["Cl-(aq)"], places=12)
        self.assertEqual([rx["status"] for rx in r["reactions"]], ["active", "active"])
        self.assertEqual(r["reactions"][0]["direction"], "forward")
        self.assertEqual(r["equations"], [
            "AgCl(s) <=> Ag+(aq) + Cl-(aq)",
            "Ag+(aq) + 2NH3(aq) <=> Ag(NH3)2^+(aq)",
        ])
        self.assertIn("Conservation laws", [s["rule"] for s in r["steps"]])
        self.assertIn("Ag(NH3)2^+(aq)", r["summary"])

    def test_complexation_coupled_with_weak_base(self):
        r = T.solve_coupled_equilibria([
            {"label": "complex", "equation": "Ag+(aq) + 2NH3(aq) <=> Ag(NH3)2^+(aq)", "K": 1.7e7},
            {"label": "base", "equation": "NH3(aq) + H2O(l) <=> NH4+(aq) + OH-(aq)", "K": 1.8e-5},
        ], {"Ag+": 0.01, "NH3": 0.10})
        eq = r["equilibrium"]
        self.assertLess(r["residual"], 1e-9)
        self.assertAlmostEqual(eq["Ag(NH3)2^+(aq)"] / (eq["Ag+(aq)"] * eq["NH3(aq)"] ** 2) / 1.7e7, 1.0, places=8)
        self.assertAlmostEqual(eq["NH4+(aq)"] * eq["OH-(aq)"] / eq["NH3(aq)"] / 1.8e-5, 1.0, places=8)
        self.assertAlmostEqual(eq["Ag+(aq)"] + eq["Ag(NH3)2^+(aq)"], 0.01, places=10)
        self.assertAlmostEqual(eq["NH3(aq)"] + eq["NH4+(aq)"] + 2.0 * eq["Ag(NH3)2^+(aq)"], 0.10, places=10)
        # total positive charge equals the initial Ag+ charge (0.01)
        self.assertAlmostEqual(eq["Ag+(aq)"] + eq["Ag(NH3)2^+(aq)"] + eq["NH4+(aq)"] - eq["OH-(aq)"], 0.01, places=10)

    def test_diprotic_acid_two_steps(self):
        r = T.solve_coupled_equilibria([
            {"equation": "H2CO3(aq) <=> H+(aq) + HCO3-(aq)", "K": 4.3e-7},
            {"equation": "HCO3-(aq) <=> H+(aq) + CO3^2-(aq)", "K": 4.7e-11},
        ], {"H2CO3": 0.1})
        eq = r["equilibrium"]
        h = eq["H+(aq)"]
        self.assertAlmostEqual(eq["H2CO3(aq)"] + eq["HCO3-(aq)"] + eq["CO3^2-(aq)"], 0.1, places=12)
        self.assertAlmostEqual(eq["HCO3-(aq)"] * h / eq["H2CO3(aq)"] / 4.3e-7, 1.0, places=8)
        self.assertAlmostEqual(eq["CO3^2-(aq)"] * h / eq["HCO3-(aq)"] / 4.7e-11, 1.0, places=8)
        self.assertAlmostEqual(eq["HCO3-(aq)"] + 2.0 * eq["CO3^2-(aq)"], h, places=12)
        self.assertLess(eq["CO3^2-(aq)"], 1e-9)
        self.assertEqual([rx["extent"] > 0 for rx in r["reactions"]], [True, True])
        self.assertEqual(r["method"], "Newton-Raphson in log-concentrations with conservation laws")
        self.assertGreaterEqual(r["iterations"], 1)

    def test_triprotic_acid_three_coupled_steps(self):
        r = T.solve_coupled_equilibria([
            {"equation": "H3PO4(aq) <=> H+(aq) + H2PO4-(aq)", "K": 7.1e-3},
            {"equation": "H2PO4-(aq) <=> H+(aq) + HPO4^2-(aq)", "K": 6.3e-8},
            {"equation": "HPO4^2-(aq) <=> H+(aq) + PO4^3-(aq)", "K": 4.5e-13},
        ], {"H3PO4": 0.1})
        eq = r["equilibrium"]
        h = eq["H+(aq)"]
        total = eq["H3PO4(aq)"] + eq["H2PO4-(aq)"] + eq["HPO4^2-(aq)"] + eq["PO4^3-(aq)"]
        self.assertAlmostEqual(total, 0.1, places=12)
        self.assertAlmostEqual(eq["H+(aq)"] * eq["H2PO4-(aq)"] / eq["H3PO4(aq)"] / 7.1e-3, 1.0, places=7)
        self.assertAlmostEqual(eq["H+(aq)"] * eq["HPO4^2-(aq)"] / eq["H2PO4-(aq)"] / 6.3e-8, 1.0, places=7)
        self.assertAlmostEqual(eq["H+(aq)"] * eq["PO4^3-(aq)"] / eq["HPO4^2-(aq)"] / 4.5e-13, 1.0, places=7)
        self.assertAlmostEqual(h, eq["H2PO4-(aq)"], places=3)
        self.assertLess(r["residual"], 1e-9)

    def test_inactive_equilibrium_is_reported(self):
        r = T.solve_coupled_equilibria([
            {"label": "iodine", "equation": "H2(g) + I2(g) <=> 2HI(g)", "K": 50.0},
            {"label": "bromine", "equation": "H2(g) + Br2(g) <=> 2HBr(g)", "K": 1e6},
        ], {"H2": 1.0, "I2": 1.0})
        eq = r["equilibrium"]
        self.assertEqual(r["inactive_reactions"], ["bromine"])
        self.assertEqual(r["reactions"][1]["status"], "inactive")
        self.assertEqual(r["reactions"][1]["direction"], "inactive")
        self.assertEqual(r["reactions"][1]["extent"], 0.0)
        self.assertIsNone(r["reactions"][1]["Q"])
        self.assertIsNone(r["reactions"][1]["residual"])
        self.assertEqual(eq["Br2(g)"], 0.0)
        self.assertEqual(eq["HBr(g)"], 0.0)
        self.assertAlmostEqual(eq["HI(g)"] ** 2 / (eq["H2(g)"] * eq["I2(g)"]), 50.0, places=8)
        ice = T.solve_ice("H2(g) + I2(g) <=> 2HI(g)", 50.0, {"H2": 1.0, "I2": 1.0})
        for sp, val in ice["equilibrium"].items():
            self.assertAlmostEqual(eq[sp], val, places=8)
        self.assertEqual(r["extents"]["bromine"], 0.0)

    def test_single_equilibrium_matches_solve_ice(self):
        ice = T.solve_ice("H2(g) + I2(g) <=> 2HI(g)", 50.0, {"H2": 1.0, "I2": 1.0})
        cpl = T.solve_coupled_equilibria([{"equation": "H2(g) + I2(g) <=> 2HI(g)", "K": 50.0}],
                                         {"H2": 1.0, "I2": 1.0})
        self.assertAlmostEqual(cpl["extents"]["R1"], ice["x"], places=8)
        for sp, val in ice["equilibrium"].items():
            self.assertAlmostEqual(cpl["equilibrium"][sp], val, places=8)
        self.assertEqual(cpl["reactions"][0]["direction"], ice["direction"])
        self.assertAlmostEqual(cpl["reactions"][0]["Q"], 50.0, places=7)

    def test_water_autoionization_without_initial_solutes(self):
        r = T.solve_coupled_equilibria([{"equation": "H2O(l) <=> H+(aq) + OH-(aq)", "K": 1e-14}])
        eq = r["equilibrium"]
        self.assertAlmostEqual(eq["H+(aq)"], 1e-7, places=14)
        self.assertAlmostEqual(eq["OH-(aq)"], 1e-7, places=14)
        self.assertAlmostEqual(r["reactions"][0]["Q"] / 1e-14, 1.0, places=10)

    def test_dead_system_returns_initial_state(self):
        r = T.solve_coupled_equilibria([{"equation": "H2(g) + I2(g) <=> 2HI(g)", "K": 50.0}], {})
        self.assertEqual(r["equilibrium"], {"H2(g)": 0.0, "I2(g)": 0.0, "HI(g)": 0.0})
        self.assertEqual(r["iterations"], 0)
        self.assertEqual(r["residual"], 0.0)
        self.assertEqual(r["inactive_reactions"], ["R1"])
        self.assertEqual(r["reactions"][0]["direction"], "inactive")

    def test_mixed_phase_notation_merges_same_species(self):
        merged = T.solve_coupled_equilibria([
            {"equation": "Ag+ + 2NH3 <=> Ag(NH3)2^+", "K": 1.7e7},
            {"equation": "AgCl(s) <=> Ag+(aq) + Cl-(aq)", "K": 1.8e-10},
        ], {"NH3": 0.10})
        explicit = T.solve_coupled_equilibria([
            {"equation": "Ag+(aq) + 2NH3(aq) <=> Ag(NH3)2^+(aq)", "K": 1.7e7},
            {"equation": "AgCl(s) <=> Ag+(aq) + Cl-(aq)", "K": 1.8e-10},
        ], {"NH3": 0.10})
        self.assertIn("Ag+(aq)", merged["equilibrium"])
        self.assertAlmostEqual(merged["equilibrium"]["Cl-(aq)"], explicit["equilibrium"]["Cl-(aq)"], places=12)

    def test_input_forms(self):
        reactions = [("H2(g) + I2(g) <=> 2HI(g)", 50.0)]
        r1 = T.solve_coupled_equilibria(reactions, {"H2": 1.0, "I2": 1.0})
        r2 = T.solve_coupled_equilibria({"formation": {"equation": reactions[0][0], "K": 50.0}},
                                        {"H2": 1.0, "I2": 1.0})
        r3 = T.solve_coupled_equilibria({"equilibria": [{"equation": reactions[0][0], "K": 50.0}],
                                         "initial": {"H2": 1.0, "I2": 1.0}})
        for r in (r1, r2, r3):
            self.assertAlmostEqual(r["equilibrium"]["HI(g)"], 1.55903758, places=6)
            self.assertEqual(list(r["extents"].keys()), ["R1" if r is not r2 else "formation"])

    def test_validation_errors(self):
        with self.assertRaises(T.ThermoError):
            T.solve_coupled_equilibria([])
        with self.assertRaises(T.ThermoError):
            T.solve_coupled_equilibria([{"equation": "H2(g) + I2(g) <=> 2HI(g)", "K": 0.0}])
        with self.assertRaises(T.ThermoError):
            T.solve_coupled_equilibria([{"equation": "H2(g) + I2(g) <=> 2HI(g)", "K": -1.0}])
        with self.assertRaises(T.ThermoError):
            T.solve_coupled_equilibria([{"equation": "H2O(s) <=> H2O(l)", "K": 1.0}])
        with self.assertRaises(T.ThermoError):
            T.solve_coupled_equilibria([{"equation": "H2(g) + I2(g) <=> 2HI(g)", "K": 50.0}], {"N2": 1.0})
        with self.assertRaises(T.ThermoError):
            T.solve_coupled_equilibria([{"equation": "H2(g) + I2(g) <=> 2HI(g)", "K": 50.0}], {"H2": -1.0})
        with self.assertRaises(T.ThermoError):
            T.solve_coupled_equilibria([
                {"equation": "H2(g) + I2(g) <=> 2HI(g)", "K": 50.0},
                {"equation": "2H2(g) + 2I2(g) <=> 4HI(g)", "K": 2500.0},
            ], {"H2": 1.0, "I2": 1.0})
        with self.assertRaises(T.ThermoError):
            T.solve_coupled_equilibria([
                {"label": "same", "equation": "H2(g) + I2(g) <=> 2HI(g)", "K": 50.0},
                {"label": "same", "equation": "H2(g) + Br2(g) <=> 2HBr(g)", "K": 1e6},
            ])
        with self.assertRaises(T.ThermoError):
            T.solve_coupled_equilibria(["H2(g) + I2(g) <=> 2HI(g)"])


def _compare(a, b, path, errs, ignore=("steps", "summary", "polynomial")):
    if isinstance(a, bool) or isinstance(b, bool):
        if a is not b:
            errs.append(f"{path}: {a!r} != {b!r}")
        return
    if a is None or b is None:
        if a is not b:
            errs.append(f"{path}: {a!r} != {b!r}")
        return
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if abs(a - b) > 1e-6 * max(1.0, abs(a), abs(b)):
            errs.append(f"{path}: {a!r} != {b!r}")
        return
    if isinstance(a, str) and isinstance(b, str):
        if a != b:
            errs.append(f"{path}: {a!r} != {b!r}")
        return
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            errs.append(f"{path}: list length {len(a)} != {len(b)}")
            return
        for i, (x, y) in enumerate(zip(a, b)):
            _compare(x, y, f"{path}[{i}]", errs, ignore)
        return
    if isinstance(a, dict) and isinstance(b, dict):
        ka = set(a) - set(ignore)
        kb = set(b) - set(ignore)
        if ka != kb:
            errs.append(f"{path}: keys differ {sorted(ka ^ kb)}")
        for k in sorted(ka & kb):
            _compare(a[k], b[k], f"{path}.{k}", errs, ignore)
        return
    errs.append(f"{path}: type {type(a).__name__} != {type(b).__name__}")


class TestParityWithJavaScript(unittest.TestCase):
    def test_js_python_parity(self):
        node = find_node()
        if not node:
            self.skipTest("Node.js is not available in this environment")
        cases = json.loads((ROOT / "tests" / "parity_cases.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(cases), 60)
        py_proc = subprocess.run([sys.executable, str(ROOT / "tests" / "parity_runner.py")],
                                 capture_output=True, text=True, encoding="utf-8", check=True, cwd=str(ROOT),
                                 env={**os.environ, "PYTHONUTF8": "1"})
        js_proc = subprocess.run([node, str(ROOT / "tests" / "js" / "parity_runner.mjs")],
                                 capture_output=True, text=True, encoding="utf-8", check=True, cwd=str(ROOT))
        py = json.loads(py_proc.stdout)
        js = json.loads(js_proc.stdout)
        errs: list[str] = []
        for case in cases:
            cid = case["id"]
            pa, pb = py.get(cid), js.get(cid)
            self.assertIsNotNone(pa, cid)
            self.assertIsNotNone(pb, cid)
            if not pa.get("ok") or not pb.get("ok"):
                self.assertEqual(pa.get("ok"), pb.get("ok"), f"{cid}: {pa} vs {pb}")
                continue
            _compare(pa["result"], pb["result"], cid, errs)
        self.assertEqual(errs, [], "JS/Python mismatches:\n" + "\n".join(errs[:30]))


if __name__ == "__main__":
    unittest.main()
