"""Unit tests for the chemical kinetics engine in equation_editor.kinetics.

The suite runs the shared acceptance cases in tests/data/kinetics_cases.json,
checks independent closed-form values, exercises randomised property tests and,
when Node.js is available, compares every result field by field with the
browser module app/js/core/kinetics.js.
"""
from __future__ import annotations

import ast
import json
import math
import random
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor import kinetics as K  # noqa: E402

CONSTANTS = json.loads((ROOT / "data" / "kinetics_constants.json").read_text(encoding="utf-8"))
FIXTURE = json.loads((ROOT / "tests" / "data" / "kinetics_cases.json").read_text(encoding="utf-8"))
R = 8.31446261815324


def py_name(js_name: str) -> str:
    return "".join("_" + ch.lower() if ch.isupper() else ch for ch in js_name)


def call_case(case):
    fn = case["function"]
    if fn == "kUnitForOrder":
        return K.k_unit_for_order(case["input"]["order"], case["input"])
    return getattr(K, py_name(fn))(case["input"])


def check_subset(actual, expected, tol, where="result"):
    if expected is None:
        assert actual is None, f"{where}: expected None, got {actual!r}"
        return
    if isinstance(expected, bool):
        assert isinstance(actual, bool) and actual == expected, f"{where}: expected {expected!r}, got {actual!r}"
        return
    if isinstance(expected, str):
        assert isinstance(actual, str) and actual == expected, f"{where}: expected {expected!r}, got {actual!r}"
        return
    if isinstance(expected, (int, float)):
        assert isinstance(actual, (int, float)) and not isinstance(actual, bool), f"{where}: expected a number, got {actual!r}"
        diff = abs(actual - expected)
        assert diff <= tol * max(1.0, abs(actual), abs(expected)), f"{where}: {actual!r} differs from {expected!r}"
        return
    if isinstance(expected, list):
        assert isinstance(actual, list), f"{where}: expected a list"
        assert len(actual) == len(expected), f"{where}: list length {len(actual)} != {len(expected)}"
        for index, item in enumerate(expected):
            check_subset(actual[index], item, tol, f"{where}[{index}]")
        return
    assert isinstance(actual, dict), f"{where}: expected an object, got {actual!r}"
    for key, value in expected.items():
        assert key in actual, f"{where}.{key}: missing key"
        check_subset(actual[key], value, tol, f"{where}.{key}")


def assert_close(a, b, tol=1e-9, where=""):
    assert abs(a - b) <= tol * max(1.0, abs(a), abs(b)), f"{where}: {a!r} != {b!r}"


def compare_results(a, b, tol=1e-8, where="results"):
    """Field-by-field comparison of two JSON-like result trees."""
    if a is None or b is None or isinstance(a, (bool, str)) or isinstance(b, (bool, str)):
        assert type(a) is type(b) and a == b, f"{where}: {a!r} != {b!r}"
        return
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        assert abs(a - b) <= tol * max(1.0, abs(a), abs(b)), f"{where}: {a!r} != {b!r}"
        return
    assert type(a) is type(b), f"{where}: type {type(a).__name__} != {type(b).__name__}"
    if isinstance(a, list):
        assert len(a) == len(b), f"{where}: length {len(a)} != {len(b)}"
        for index, (x, y) in enumerate(zip(a, b)):
            compare_results(x, y, tol, f"{where}[{index}]")
        return
    assert isinstance(a, dict)
    assert set(a.keys()) == set(b.keys()), f"{where}: keys {sorted(a.keys())} != {sorted(b.keys())}"
    for key in a:
        compare_results(a[key], b[key], tol, f"{where}.{key}")


def count_atoms(species: str):
    """Minimal atom/charge counter for the simple species used in mechanism tests."""
    charge = 0
    s = species
    m = re.search(r"\^?(\d*)([+-])$", s)
    if m and not (m.group(1) == "" and m.group(2) == "+"):
        sign = 1 if m.group(2) == "+" else -1
        if m.group(1) and re.match(r"^[A-Z][a-z]?$", s[: m.start()]):
            charge += int(m.group(1)) * sign
            s = s[: m.start()]
        else:
            charge += sign
            s = s[: m.start()]
    atoms = {}
    for sym, digits in re.findall(r"([A-Z][a-z]?)(\d*)", s):
        atoms[sym] = atoms.get(sym, 0) + (int(digits) if digits else 1)
    return atoms, charge


class TestKineticsConstants(unittest.TestCase):
    def test_constants_match_shared_json(self):
        self.assertEqual(K.KINETICS_CONSTANTS, CONSTANTS)
        self.assertEqual(K.R_J_PER_MOL_K, 8.31446261815324)
        self.assertAlmostEqual(K.R_J_PER_MOL_K, CONSTANTS["constants"]["boltzmann_J_per_K"] * CONSTANTS["constants"]["avogadro_per_mol"], places=20)
        self.assertIn("CODATA 2018", CONSTANTS["source"])
        self.assertTrue(CONSTANTS["licence"].startswith("Factual physical constants"))

    def test_version_and_forms(self):
        self.assertEqual(K.KINETICS_VERSION, "0.4.1.0")
        self.assertEqual([f["order"] for f in K.RATE_LAW_FORMS], [0, 1, 2])
        self.assertEqual(K.RATE_LAW_FORMS[1]["halfLife"], "t1/2 = ln 2 / k")
        self.assertEqual(K.RATE_LAW_FORMS[2]["plot"], "1/[A] versus t")
        for form in K.RATE_LAW_FORMS:
            for key in ("name", "rateLaw", "integrated", "linearForm", "plot", "slope", "halfLife", "unitsOfK"):
                self.assertIsInstance(form[key], str)

    def test_public_api(self):
        expected = [
            "KINETICS_VERSION", "KINETICS_CONSTANTS", "R_J_PER_MOL_K", "RATE_LAW_FORMS", "format_number",
            "format_exponent", "species_to_latex", "k_unit_for_order", "convert_k", "convert_rate",
            "parse_equation", "rate_law", "evaluate_rate_law", "rate_change_factor", "average_rate",
            "stoichiometric_rates", "orders_from_initial_rates", "half_life", "integrated_rate_law",
            "time_to_fraction", "fit_integrated_rate_law", "determine_order", "order_from_rate_data",
            "order_from_half_lives", "arrhenius_solve", "arrhenius_two_point", "arrhenius_fit",
            "catalyst_factor", "elementary_rate_law", "analyze_mechanism",
        ]
        self.assertEqual(sorted(K.__all__), sorted(expected))
        for name in expected:
            self.assertTrue(hasattr(K, name), name)


class TestSharedCases(unittest.TestCase):
    def test_shared_cases(self):
        self.assertGreaterEqual(len(FIXTURE["cases"]), 60)
        for case in FIXTURE["cases"]:
            with self.subTest(case=case["name"]):
                result = call_case(case)
                tol = case.get("tolerance", FIXTURE["tolerance"])
                check_subset(result, case["expect"], tol, case["name"])
                self.assertEqual(json.loads(json.dumps(result)), result, f"{case['name']}: JSON round trip")


class TestFormatting(unittest.TestCase):
    def test_number_and_exponent_formatting(self):
        self.assertEqual(K.format_number(0), "0")
        self.assertEqual(K.format_number(2), "2")
        self.assertEqual(K.format_number(0.5), "0.5")
        self.assertEqual(K.format_number(5e-5, 6), "5.00000e-5")
        self.assertEqual(K.format_number(12345.678, 4), "1.235e4")
        self.assertEqual(K.format_number(-0.00012345, 3), "-0.000123")
        self.assertEqual(K.format_exponent(2), "2")
        self.assertEqual(K.format_exponent(-0.5), "-1/2")
        self.assertEqual(K.format_exponent(0.5), "1/2")
        self.assertEqual(K.format_exponent(1.5), "3/2")

    def test_species_to_latex(self):
        self.assertEqual(K.species_to_latex("NO"), "\\mathrm{NO}")
        self.assertEqual(K.species_to_latex("H2O"), "\\mathrm{H_2O}")
        self.assertEqual(K.species_to_latex("C6H12O6"), "\\mathrm{C_6H_{12}O_6}")
        self.assertEqual(K.species_to_latex("SO4^2-"), "\\mathrm{SO_4^{2-}}")
        self.assertEqual(K.species_to_latex("NH4+"), "\\mathrm{NH_4^{+}}")
        self.assertEqual(K.species_to_latex("Fe2+"), "\\mathrm{Fe^{2+}}")
        self.assertEqual(K.species_to_latex("I-"), "\\mathrm{I^{-}}")
        self.assertEqual(K.species_to_latex("[Fe(CN)6]3-"), "\\mathrm{[Fe(CN)_6]^{3-}}")

    def test_k_units_and_conversions(self):
        self.assertEqual(K.k_unit_for_order(0)["symbol"], "M·s^-1")
        self.assertEqual(K.k_unit_for_order(1)["symbol"], "s^-1")
        self.assertEqual(K.k_unit_for_order(2)["symbol"], "M^-1·s^-1")
        self.assertEqual(K.k_unit_for_order(1.5)["symbol"], "M^(-1/2)·s^-1")
        self.assertEqual(K.k_unit_for_order(2, {"timeUnit": "min", "concentrationUnit": "mM"})["symbol"], "mM^-1·min^-1")
        self.assertFalse(K.k_unit_for_order(1, {"timeUnit": "fortnight"})["ok"])
        forward = K.convert_k({"k": 0.5, "order": 2, "from": {"timeUnit": "s", "concentrationUnit": "M"}, "to": {"timeUnit": "min", "concentrationUnit": "mM"}})
        self.assertTrue(forward["ok"])
        assert_close(forward["value"], 0.03, 1e-12)
        back = K.convert_k({"k": forward["value"], "order": 2, "from": {"timeUnit": "min", "concentrationUnit": "mM"}, "to": {"timeUnit": "s", "concentrationUnit": "M"}})
        assert_close(back["value"], 0.5, 1e-12)
        rate = K.convert_rate({"rate": 0.1, "from": {"timeUnit": "s", "concentrationUnit": "M"}, "to": {"timeUnit": "min", "concentrationUnit": "mM"}})
        assert_close(rate["value"], 6000.0, 1e-9)

    def test_latex_balanced_superscripts(self):
        latex_values = []

        def collect(value):
            if isinstance(value, str):
                latex_values.append(value)
            elif isinstance(value, list):
                for item in value:
                    collect(item)
            elif isinstance(value, dict):
                for item in value.values():
                    collect(item)

        for case in FIXTURE["cases"]:
            result = call_case(case)
            if result.get("ok"):
                collect(result.get("latex"))
        self.assertGreaterEqual(len(latex_values), 8)
        for latex in latex_values:
            self.assertEqual(latex.count("{"), latex.count("}"), latex)
            self.assertIsNone(re.search(r"\^(?!\{)", latex), latex)


class TestIndependentCalculations(unittest.TestCase):
    def test_arrhenius_direct_formula(self):
        A, Ea_kj, T = 2.5e12, 87.5, 315.0
        expected_k = A * math.exp(-Ea_kj * 1000 / (R * T))
        solved = K.arrhenius_solve({"A": A, "Ea": Ea_kj, "T": T, "energyUnit": "kJ/mol"})
        assert_close(solved["k"], expected_k, 1e-10)
        assert_close(K.arrhenius_solve({"k": expected_k, "A": A, "T": T, "energyUnit": "kJ/mol"})["Ea"], Ea_kj, 1e-8)
        assert_close(K.arrhenius_solve({"k": expected_k, "A": A, "Ea": Ea_kj, "energyUnit": "kJ/mol"})["T_K"], T, 1e-7)
        k_at = lambda temp: A * math.exp(-Ea_kj * 1000 / (R * temp))
        two = K.arrhenius_two_point({"k1": expected_k, "T1": T, "T2": 340, "Ea": Ea_kj, "energyUnit": "kJ/mol"})
        assert_close(two["k2"], k_at(340), 1e-10)
        self.assertGreater(two["k2"], expected_k)
        back = K.arrhenius_two_point({"k1": expected_k, "T1": T, "k2": two["k2"], "T2": 340})
        assert_close(back["Ea"], Ea_kj, 1e-8)
        fit = K.arrhenius_fit({"data": [[300, k_at(300)], [315, k_at(315)], [330, k_at(330)]]})
        assert_close(fit["Ea"], Ea_kj, 1e-6)
        assert_close(fit["A"], A, 1e-6)

    def test_integrated_rate_law_direct_values(self):
        first = K.integrated_rate_law({"order": 1, "k": 0.1, "c0": 0.5, "t": 10})
        assert_close(first["c"], 0.5 * math.exp(-1), 1e-10)
        assert_close(first["halfLife"], math.log(2) / 0.1, 1e-10)
        zero = K.integrated_rate_law({"order": 0, "k": 0.02, "c0": 0.10, "c": 0.01})
        assert_close(zero["t"], 4.5, 1e-12)
        second = K.integrated_rate_law({"order": 2, "k": 0.5, "c0": 0.1, "c": 0.05})
        assert_close(second["t"], 20.0, 1e-12)
        # 1.5 order: [A]^-0.5 = [A]0^-0.5 + 0.5 k t = 2 + 0.5 = 2.5 -> [A] = 1/2.5^2 = 0.16
        one_half = K.integrated_rate_law({"order": 1.5, "k": 0.2, "c0": 0.25, "t": 5})
        assert_close(one_half["c"], 0.16, 1e-10)
        assert_close(one_half["halfLife"], (2 ** 0.5 - 1) / (0.5 * 0.2 * 0.25 ** 0.5), 1e-10)
        half_order = K.integrated_rate_law({"order": 0.5, "k": 0.1, "c0": 0.25, "t": 5})
        assert_close(half_order["c"], (0.25 ** 0.5 - 0.5 * 0.1 * 5) ** 2, 1e-10)
        depleted = K.integrated_rate_law({"order": 0.5, "k": 0.1, "c0": 0.25, "t": 10})
        self.assertTrue(depleted["depleted"])
        self.assertEqual(depleted["c"], 0)
        assert_close(depleted["depletionTime"], 10.0, 1e-10)

    def test_rate_law_evaluation_direct_product(self):
        orders = {"A": 2, "B": 0.5, "C": -1}
        conc = {"A": 0.15, "B": 0.04, "C": 0.2}
        k = 0.03
        direct = k * conc["A"] ** 2 * conc["B"] ** 0.5 * conc["C"] ** -1
        res = K.evaluate_rate_law({"k": k, "orders": orders, "concentrations": conc})
        self.assertTrue(res["ok"])
        assert_close(res["rate"], direct, 1e-12)
        changed = K.rate_change_factor({"orders": orders, "changes": {"A": 2, "B": 4, "C": 0.5}, "rate": direct})
        assert_close(changed["factor"], 2 ** 2 * 4 ** 0.5 * 0.5 ** -1, 1e-12)
        assert_close(changed["newRate"], changed["factor"] * direct, 1e-12)

    def test_initial_rates_recovery(self):
        k = 0.004
        experiments = [{"A": a, "B": b, "rate": k * a ** 1.5 * b} for a, b in [(0.10, 0.10), (0.20, 0.10), (0.40, 0.10), (0.20, 0.20), (0.20, 0.30)]]
        res = K.orders_from_initial_rates({"experiments": experiments})
        self.assertTrue(res["ok"])
        assert_close(res["orders"]["A"], 1.5, 1e-9)
        assert_close(res["orders"]["B"], 1.0, 1e-9)
        assert_close(res["k"], k, 1e-9)
        self.assertEqual(res["method"], "ratios")
        assert_close(res["overallOrder"], 2.5, 1e-12)

    def test_determine_order_from_clean_data(self):
        times = [0, 5, 10, 15, 20]
        data0 = [[t, 0.30 - 0.012 * t] for t in times]
        data1 = [[t, 0.9 * math.exp(-0.08 * t)] for t in times]
        data2 = [[t, 1 / (1 / 0.5 + 0.4 * t)] for t in times]
        self.assertEqual(K.determine_order({"data": data0})["order"], 0)
        first = K.determine_order({"data": data1})
        self.assertEqual(first["order"], 1)
        assert_close(first["k"], 0.08, 1e-9)
        assert_close(first["r2"], 1.0, 1e-9)
        second = K.determine_order({"data": data2})
        self.assertEqual(second["order"], 2)
        assert_close(second["k"], 0.4, 1e-9)
        self.assertEqual([fit["order"] for fit in second["fits"]], [0, 1, 2])

    def test_mechanism_overall_equations_are_atom_and_charge_balanced(self):
        cases = [
            {"steps": ["2NO ⇌ N2O2", "N2O2 + H2 → N2O + H2O", "N2O + H2 → N2 + H2O"], "slowStep": 2},
            {"steps": ["NO2 + F2 → NO2F + F", "F + NO2 → NO2F"], "slowStep": 1},
            {"steps": ["O3 ⇌ O2 + O", "O + O3 → 2O2"], "slowStep": 2},
            {"steps": ["H2O2 + I- → H2O + IO-", "H2O2 + IO- → H2O + O2 + I-"], "slowStep": 1},
        ]
        for mechanism in cases:
            with self.subTest(steps=mechanism["steps"]):
                res = K.analyze_mechanism(mechanism)
                self.assertTrue(res["ok"], res)
                parsed = K.parse_equation(res["overall"]["equation"])
                self.assertTrue(parsed["ok"])
                lhs_atoms, lhs_charge = {}, 0
                for part in parsed["reactants"]:
                    atoms, charge = count_atoms(part["species"])
                    for sym, count in atoms.items():
                        lhs_atoms[sym] = lhs_atoms.get(sym, 0) + count * part["coefficient"]
                    lhs_charge += charge * part["coefficient"]
                rhs_atoms, rhs_charge = {}, 0
                for part in parsed["products"]:
                    atoms, charge = count_atoms(part["species"])
                    for sym, count in atoms.items():
                        rhs_atoms[sym] = rhs_atoms.get(sym, 0) + count * part["coefficient"]
                    rhs_charge += charge * part["coefficient"]
                self.assertEqual(lhs_atoms, rhs_atoms)
                self.assertEqual(lhs_charge, rhs_charge)
                for step in res["steps"]:
                    self.assertIsInstance(step["title"], str)
                    self.assertIsInstance(step["detail"], str)

    def test_mechanism_pre_equilibrium_derivations(self):
        r = K.analyze_mechanism({"steps": ["2NO ⇌ N2O2", "N2O2 + H2 → N2O + H2O", "N2O + H2 → N2 + H2O"], "slowStep": 2})
        self.assertEqual(r["overall"]["equation"], "2NO + 2H2 → 2H2O + N2")
        self.assertEqual(r["intermediates"], ["N2O2", "N2O"])
        self.assertEqual(r["catalysts"], [])
        self.assertEqual(r["rateLaw"]["expression"], "rate = k_obs[NO]^2[H2]")
        self.assertEqual(r["rateLaw"]["constantFactor"]["text"], "k_obs = k2·K1")
        self.assertEqual(r["rateLaw"]["orders"], {"NO": 2, "H2": 1})
        self.assertEqual(r["rateLaw"]["overallOrder"], 3)

        catalytic = K.analyze_mechanism({"steps": ["H2O2 + I- → H2O + IO-", "H2O2 + IO- → H2O + O2 + I-"], "slowStep": 1})
        self.assertEqual(catalytic["catalysts"], ["I-"])
        self.assertEqual(catalytic["intermediates"], ["IO-"])
        self.assertEqual(catalytic["overall"]["equation"], "2H2O2 → 2H2O + O2")
        self.assertEqual(catalytic["rateLaw"]["expression"], "rate = k_obs[H2O2][I-]")

        inverse = K.analyze_mechanism({"steps": ["O3 ⇌ O2 + O", "O + O3 → 2O2"], "slowStep": 2})
        self.assertEqual(inverse["rateLaw"]["orders"], {"O3": 2, "O2": -1})
        self.assertEqual(inverse["rateLaw"]["expression"], "rate = k_obs[O3]^2/[O2]")

        fractional = K.analyze_mechanism({"steps": ["A ⇌ 2B", "B + C → D"], "slowStep": 2})
        self.assertEqual(fractional["overall"]["multipliers"], [1, 2])
        assert_close(fractional["rateLaw"]["orders"]["A"], 0.5, 1e-12)
        self.assertEqual(fractional["rateLaw"]["constantFactor"]["text"], "k_obs = k2·K1^(1/2)")

        flagged = K.analyze_mechanism({"steps": [{"equation": "NO2 + F2 → NO2F + F", "slow": True}, "F + NO2 → NO2F"]})
        self.assertEqual(flagged["slowStep"], 1)
        self.assertEqual(flagged["overall"]["equation"], "2NO2 + F2 → 2NO2F")

        not_derivable = K.analyze_mechanism({"steps": ["A → B", "B + C → D"], "slowStep": 2})
        self.assertTrue(not_derivable["ok"])
        self.assertFalse(not_derivable["rateLawDerived"])
        self.assertIsNone(not_derivable["rateLaw"])
        self.assertIn("steady-state", not_derivable["note"])

        conflicting = K.analyze_mechanism({"steps": [{"equation": "A → B", "slow": True}, {"equation": "B → C", "slow": True}]})
        self.assertFalse(conflicting["ok"])
        self.assertEqual(conflicting["code"], "INVALID_INPUT")

    def test_fractional_elementary_coefficients_rejected(self):
        res = K.elementary_rate_law({"equation": "0.5 O2 + CO -> CO2"})
        self.assertFalse(res["ok"])
        self.assertEqual(res["code"], "PARSE_ERROR")


class TestProperties(unittest.TestCase):
    def test_integrated_rate_law_round_trips(self):
        rng = random.Random(123456789)
        for i in range(60):
            order = 0.0 if i % 3 == 0 else (1.0 if i % 3 == 1 else 0.5 + 2 * rng.random())
            k = 0.02 + 0.5 * rng.random()
            c0 = 0.05 + rng.random()
            t = 0.1 + 4 * rng.random()
            forward = K.integrated_rate_law({"order": order, "k": k, "c0": c0, "t": t})
            self.assertTrue(forward["ok"])
            if forward["depleted"]:
                continue
            solved_t = K.integrated_rate_law({"order": order, "k": k, "c0": c0, "c": forward["c"]})
            self.assertTrue(solved_t["ok"])
            assert_close(solved_t["t"], t, 1e-6, f"order {order}")
            solved_k = K.integrated_rate_law({"order": order, "c0": c0, "c": forward["c"], "t": t})
            self.assertTrue(solved_k["ok"])
            assert_close(solved_k["k"], k, 1e-6, f"order {order}")
            solved_c0 = K.integrated_rate_law({"order": order, "k": k, "c": forward["c"], "t": t})
            self.assertTrue(solved_c0["ok"])
            assert_close(solved_c0["c0"], c0, 1e-6, f"order {order}")
            if forward["halfLife"] > 0:
                at_half = K.integrated_rate_law({"order": order, "k": k, "c0": c0, "t": forward["halfLife"]})
                assert_close(at_half["c"], c0 / 2, 1e-6, f"order {order}: half-life")

    def test_arrhenius_round_trips(self):
        rng = random.Random(24681357)
        for _ in range(40):
            A = 10 ** (8 + 6 * rng.random())
            Ea = 10 + 140 * rng.random()
            T = 250 + 350 * rng.random()
            k = K.arrhenius_solve({"A": A, "Ea": Ea, "T": T, "energyUnit": "kJ/mol"})
            self.assertTrue(k["ok"])
            ea = K.arrhenius_solve({"k": k["k"], "A": A, "T": T, "energyUnit": "kJ/mol"})
            assert_close(ea["Ea"], Ea, 1e-7)
            temp = K.arrhenius_solve({"k": k["k"], "A": A, "Ea": Ea, "energyUnit": "kJ/mol"})
            assert_close(temp["T_K"], T, 1e-6)
            k2 = K.arrhenius_two_point({"k1": k["k"], "T1": T, "T2": T + 17, "Ea": Ea, "energyUnit": "kJ/mol"})
            self.assertTrue(k2["ok"])
            ea2 = K.arrhenius_two_point({"k1": k["k"], "T1": T, "k2": k2["k2"], "T2": T + 17})
            assert_close(ea2["Ea"], Ea, 1e-6)

    def test_unit_conversion_round_trips(self):
        rng = random.Random(97531)
        times = ["s", "ms", "min", "h", "d"]
        concs = ["M", "mM", "uM", "nM"]
        for _ in range(50):
            order = rng.choice([0, 0.5, 1, 1.5, 2, 2.5])
            k = 10 ** (-6 + 6 * rng.random())
            frm = {"timeUnit": rng.choice(times), "concentrationUnit": rng.choice(concs)}
            to = {"timeUnit": rng.choice(times), "concentrationUnit": rng.choice(concs)}
            forward = K.convert_k({"k": k, "order": order, "from": frm, "to": to})
            self.assertTrue(forward["ok"], forward)
            back = K.convert_k({"k": forward["value"], "order": order, "from": to, "to": frm})
            self.assertTrue(back["ok"], back)
            assert_close(back["value"], k, 1e-9)


class TestErrors(unittest.TestCase):
    def test_invalid_inputs_return_structured_failures(self):
        bad_calls = [
            lambda: K.parse_equation(""),
            lambda: K.parse_equation(42),
            lambda: K.rate_law(None),
            lambda: K.rate_law({}),
            lambda: K.rate_law({"orders": {"A": float("nan")}}),
            lambda: K.evaluate_rate_law(None),
            lambda: K.evaluate_rate_law({"k": -1, "orders": {"A": 1}, "concentrations": {"A": 1}}),
            lambda: K.rate_change_factor({"orders": {"A": 1}, "changes": None}),
            lambda: K.average_rate({"from": {"t": 1, "c": 1}, "to": {"t": 0, "c": 0}}),
            lambda: K.stoichiometric_rates({"reaction": "A -> B", "given": {"species": "C", "rate": 1}}),
            lambda: K.orders_from_initial_rates({"experiments": []}),
            lambda: K.orders_from_initial_rates({"experiments": [{"A": 0.1, "rate": -1}, {"A": 0.2, "rate": 2}]}),
            lambda: K.half_life({"order": 2, "k": 0.1}),
            lambda: K.integrated_rate_law({"order": 1}),
            lambda: K.integrated_rate_law({"order": -1, "k": 1, "c0": 1, "t": 1}),
            lambda: K.time_to_fraction({"order": 1, "k": 1, "c0": 1, "fraction": 2}),
            lambda: K.determine_order({"data": [[0, 1]]}),
            lambda: K.fit_integrated_rate_law({"data": [[0, 1], [1, 2]]}),
            lambda: K.order_from_rate_data({"data": [[0, 0.1], [1, 0.2]]}),
            lambda: K.order_from_half_lives({"data": [[0.1, 20]]}),
            lambda: K.arrhenius_solve({}),
            lambda: K.arrhenius_solve({"A": 1e13, "Ea": 100, "T": -5}),
            lambda: K.arrhenius_two_point({"k1": 1, "T1": 300}),
            lambda: K.arrhenius_fit({"data": [[300, -1], [310, 2]]}),
            lambda: K.catalyst_factor({"EaUncatalyzed": 80, "EaCatalyzed": 100, "T": 300}),
            lambda: K.elementary_rate_law({"equation": "A ->"}),
            lambda: K.analyze_mechanism({"steps": []}),
            lambda: K.analyze_mechanism({"steps": ["A -> B"], "slowStep": 0}),
            lambda: K.convert_k({"k": 1, "order": 1}),
            lambda: K.convert_rate({"rate": -1, "from": {"timeUnit": "s"}, "to": {"timeUnit": "s"}}),
        ]
        for index, call in enumerate(bad_calls):
            with self.subTest(index=index):
                result = call()
                self.assertIsInstance(result, dict)
                self.assertIs(result.get("ok"), False)
                self.assertIsInstance(result.get("code"), str)
                self.assertIsInstance(result.get("error"), str)
                self.assertGreater(len(result["error"]), 0)


class TestParityWithNode(unittest.TestCase):
    def test_js_and_python_results_match(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is not available on PATH")
        driver = ROOT / "tests" / "js" / "kinetics_parity_dump.mjs"
        self.assertTrue(driver.exists(), driver)
        proc = subprocess.run(
            [node, str(driver)],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        js_results = json.loads(proc.stdout)
        py_results = [call_case(case) for case in FIXTURE["cases"]]
        self.assertEqual(len(js_results), len(py_results))
        for case, js_result, py_result in zip(FIXTURE["cases"], js_results, py_results):
            with self.subTest(case=case["name"]):
                compare_results(js_result, py_result, 1e-8, case["name"])


class TestSourceHygiene(unittest.TestCase):
    def test_python_module_uses_only_stdlib_and_parses_as_python_310(self):
        source = (ROOT / "equation_editor" / "kinetics.py").read_text(encoding="utf-8")
        tree = ast.parse(source, feature_version=(3, 10))
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module.split(".")[0])
        self.assertTrue(imports <= {"__future__", "math", "re", "typing"}, imports)
        self.assertNotIn("eval(", source)
        self.assertNotIn("exec(", source)

    def test_js_module_is_plain_es_module(self):
        source = (ROOT / "app" / "js" / "core" / "kinetics.js").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"^\s*import\s", source, re.M))
        self.assertIsNone(re.search(r"\beval\s*\(", source))
        self.assertIsNone(re.search(r"new\s+Function\s*\(", source))
        self.assertIsNone(re.search(r"\brequire\s*\(", source))


if __name__ == "__main__":
    unittest.main()
