"""Tests for canonical balancing of underdetermined reactions."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor import balance_core as B  # noqa: E402
from equation_editor import chemistry as C  # noqa: E402
from equation_editor import oxidation as O  # noqa: E402
from equation_editor import reaction_predict as R  # noqa: E402
from equation_editor import stoichiometry as S  # noqa: E402
from equation_editor import thermo as T  # noqa: E402


UNDERDETERMINED = [
    ("Cu + HNO3 -> Cu(NO3)2 + NO + NO2 + H2O", [2, 6, 2, 1, 1, 3], 2),
    ("Fe + O2 -> FeO + Fe2O3 + Fe3O4", [6, 4, 1, 1, 1], 3),
    ("P + O2 -> P2O3 + P2O5 + P4O10", [8, 9, 1, 1, 1], 3),
    ("N2 + O2 -> NO + NO2 + N2O", [2, 2, 1, 1, 1], 3),
    ("HNO3 + P4 + H2O -> H3PO4 + NO + NO2", [8, 1, 2, 4, 6, 2], 2),
    ("FeS + O2 -> Fe2O3 + SO2 + FeO", [3, 5, 1, 3, 1], 2),
    ("C + O2 -> CO + CO2", [3, 2, 2, 1], 2),
    ("S + O2 -> SO2 + SO3", [3, 4, 1, 2], 2),
    ("P + O2 -> P2O3 + P2O5", [4, 4, 1, 1], 2),
    ("Cl2 + NaOH -> NaCl + NaClO + NaClO3 + H2O", [4, 8, 6, 1, 1, 4], 2),
    ("Cu + HNO3 -> Cu(NO3)2 + NO + NO2 + N2O + H2O", [6, 16, 6, 1, 1, 1, 8], 3),
]

HALF_REACTION_CASE = ("H2O2 + MnO4^- + H+ -> Mn^2+ + O2 + H2O", [5, 2, 6, 2, 5, 8])


def conservation(equation):
    """Return (element totals relative to the left side, charge difference)."""
    parsed = O.parse_equation_strict(equation)
    totals = {}
    charge = Fraction(0)
    for sign, side in ((-1, parsed["left"]), (1, parsed["right"])):
        for species in side:
            coeff = Fraction(species["coeff"])
            for el, count in species["parsed"]["elements"].items():
                totals[el] = totals.get(el, Fraction(0)) + sign * coeff * count
            charge += sign * coeff * species["parsed"]["charge_fraction"]
    return totals, charge


class BalanceCoreTests(unittest.TestCase):
    def test_unique_balance(self):
        result = B.choose_balance([[1, -2]])
        self.assertTrue(result["ok"])
        self.assertEqual(result["coefficients"], [2, 1])
        self.assertFalse(result["underdetermined"])
        self.assertEqual(result["degrees_of_freedom"], 1)
        self.assertEqual(result["alternatives"], [])

    def test_infeasible_and_zero_nullspace(self):
        self.assertEqual(B.choose_balance([[1, 0], [0, 1]])["code"], "no_nullspace")
        infeasible = B.choose_balance([[1, 1, 1]])
        self.assertFalse(infeasible["ok"])
        self.assertEqual(infeasible["code"], "no_positive_solution")

    def test_smallest_total_coefficients(self):
        result = B.choose_balance([[1, 1, -1, -1]])
        self.assertTrue(result["ok"])
        self.assertEqual(result["coefficients"], [1, 1, 1, 1])
        self.assertTrue(result["underdetermined"])
        self.assertEqual(result["degrees_of_freedom"], 3)
        self.assertEqual(result["selection_rule"], B.SELECTION_RULE)
        self.assertTrue(result["alternatives"])
        for alt in result["alternatives"]:
            self.assertTrue(all(v > 0 for v in alt))
            self.assertNotEqual(alt, result["coefficients"])

    def test_preferred_candidate_wins(self):
        minimal = B.choose_balance([[1, 1, -1, -1]])["coefficients"]
        preferred = B.choose_balance([[1, 1, -1, -1]], preferred=[[2, 2, 1, 3]])
        self.assertEqual(preferred["coefficients"], [2, 2, 1, 3])
        self.assertEqual(preferred["selection_rule"], B.HALF_REACTION_RULE)
        self.assertIn(minimal, preferred["alternatives"])
        invalid = B.choose_balance([[1, 1, -1, -1]], preferred=[[1, 1, 2, 3]])
        self.assertEqual(invalid["coefficients"], minimal)
        self.assertEqual(invalid["selection_rule"], B.SELECTION_RULE)

    def test_align_preferred(self):
        signature = B.species_signature
        targets = [("left", signature({"H": 2, "O": 2})), ("right", signature({"H": 2, "O": 1}))]
        aligned = B.align_preferred(
            [("left", signature({"O": 2, "H": 2}), Fraction(2)), ("right", signature({"H": 2, "O": 1}), 1)],
            targets,
        )
        self.assertEqual(aligned, [Fraction(2), Fraction(1)])
        self.assertIsNone(B.align_preferred([("left", "H2|0", 1)], targets))
        self.assertIsNone(B.align_preferred(
            [("left", targets[0][1], 0), ("right", targets[1][1], 1)], targets
        ))

    def test_underdetermined_reactions_choose_canonical_balance(self):
        for equation, expected, degrees in UNDERDETERMINED:
            with self.subTest(equation=equation):
                result = O.balance_chemical_equation(equation)
                self.assertTrue(result["ok"], result.get("error"))
                self.assertEqual(result["coefficients"], expected)
                self.assertTrue(result["verified"])
                self.assertTrue(result["underdetermined"])
                self.assertEqual(result["degreesOfFreedom"], degrees)
                self.assertEqual(result["selectionRule"], "smallest-total-coefficients")
                totals, charge = conservation(result["equation"])
                self.assertTrue(all(v == 0 for v in totals.values()), totals)
                self.assertEqual(charge, 0)
                self.assertGreaterEqual(len(result["alternatives"]), 1)
                self.assertLessEqual(len(result["alternatives"]), 4)
                self.assertEqual(len(result["alternatives"]), len(result["alternativeCoefficients"]))
                for alt_equation, alt_coeffs in zip(result["alternatives"], result["alternativeCoefficients"]):
                    self.assertNotEqual(alt_coeffs, expected)
                    self.assertTrue(all(v > 0 for v in alt_coeffs))
                    totals, charge = conservation(alt_equation)
                    self.assertTrue(all(v == 0 for v in totals.values()), alt_equation)
                    self.assertEqual(charge, 0, alt_equation)

    def test_half_reaction_preference_for_disproportionation_mix(self):
        equation, expected = HALF_REACTION_CASE
        result = O.balance_chemical_equation(equation)
        self.assertTrue(result["ok"])
        self.assertEqual(result["coefficients"], expected)
        self.assertTrue(result["underdetermined"])
        self.assertEqual(result["degreesOfFreedom"], 2)
        self.assertEqual(result["selectionRule"], "half-reaction-preference")
        self.assertIn([1, 2, 6, 2, 3, 4], result["alternativeCoefficients"])
        for alt_equation, alt_coeffs in zip(result["alternatives"], result["alternativeCoefficients"]):
            totals, charge = conservation(alt_equation)
            self.assertTrue(all(v == 0 for v in totals.values()), alt_equation)
            self.assertEqual(charge, 0, alt_equation)
            self.assertTrue(all(v > 0 for v in alt_coeffs))

    def test_balance_redox_equation_reports_underdetermined_results(self):
        cu = O.balance_redox_equation("Cu + HNO3 -> Cu(NO3)2 + NO + NO2 + H2O", {"medium": "acidic"})
        self.assertTrue(cu["ok"])
        self.assertEqual(cu["coefficients"], [2, 6, 2, 1, 1, 3])
        self.assertEqual(cu["method"], "linear-system")
        self.assertTrue(cu["underdetermined"])
        self.assertEqual(cu["degreesOfFreedom"], 2)
        self.assertTrue(cu["alternatives"])
        h2o2 = O.balance_redox_equation(HALF_REACTION_CASE[0], {"medium": "acidic"})
        self.assertTrue(h2o2["ok"])
        self.assertEqual(h2o2["method"], "half-reactions")
        self.assertTrue(h2o2["underdetermined"])
        self.assertEqual(h2o2["degreesOfFreedom"], 2)
        self.assertEqual(h2o2["equation"], "5H2O2 + 2MnO4^- + 6H^+ -> 5O2 + 2Mn^2+ + 8H2O")
        self.assertEqual(h2o2["coefficients"], [5, 2, 6, 5, 2, 8])

    def test_all_balancers_agree_on_underdetermined_reactions(self):
        cases = UNDERDETERMINED + [(HALF_REACTION_CASE[0], HALF_REACTION_CASE[1], 2)]
        for equation, expected, degrees in cases:
            with self.subTest(equation=equation):
                chemistry_result = C.balance_equation(equation)
                self.assertEqual(chemistry_result["coefficients"], expected)
                self.assertTrue(chemistry_result["underdetermined"])
                self.assertEqual(chemistry_result["degrees_of_freedom"], degrees)
                reaction_result = R.balance_equation(equation)
                self.assertEqual(reaction_result["coefficients"], expected)
                self.assertTrue(reaction_result["underdetermined"])
                self.assertEqual(reaction_result["degrees_of_freedom"], degrees)
                self.assertTrue(reaction_result["verified"])
                stoich_result = S.balance_equation(equation)
                self.assertEqual(stoich_result["coefficients"], expected)
                self.assertTrue(stoich_result["underdetermined"])
                self.assertEqual(stoich_result["degrees_of_freedom"], degrees)
                thermo_result = T.balance_reaction(equation)
                self.assertEqual(thermo_result["coefficients"], expected)
                self.assertTrue(thermo_result["underdetermined"])
                self.assertEqual(thermo_result["degrees_of_freedom"], degrees)
                self.assertTrue(thermo_result["verified"])

    def test_impossible_reactions_still_fail(self):
        equation = "H2 + O2 -> H2O + CO2"
        self.assertFalse(O.balance_chemical_equation(equation)["ok"])
        self.assertFalse(R.try_balance_equation(equation)["ok"])
        for balancer in (C.balance_equation, S.balance_equation, T.balance_reaction):
            with self.assertRaises(Exception):
                balancer(equation)

    def test_half_reaction_rejects_two_redox_couples(self):
        self.assertFalse(
            O.balance_half_reaction("MnO4^- + Fe^2+ -> Mn^2+ + Fe^3+", {"medium": "acidic"})["ok"]
        )


def _find_node():
    import os
    import shutil

    node = os.environ.get("NODE") or shutil.which("node") or shutil.which("nodejs")
    if node:
        return node
    for candidate in (
        ROOT.parent / "tools" / "node" / "bin" / "node",
    ):
        if candidate.exists():
            return str(candidate)
    return None


class UnderdeterminedParityTests(unittest.TestCase):
    def test_core_parity_between_python_and_javascript(self):
        node = _find_node()
        if not node:
            self.skipTest("Node.js not available; set NODE or put node on PATH")
        cases = [
            [[1, 1, -1, -1]],
            [[1, -2]],
            [[1, 1, 1]],
            [[2, 0, -1, -3], [0, 1, 1, -1]],
            [[1, -2, 1], [2, -3, 0]],
        ]
        script = (
            "import * as B from './app/js/core/balance-core.js';\n"
            "let buf = ''; for await (const c of process.stdin) buf += c;\n"
            "const cases = JSON.parse(buf);\n"
            "const out = cases.map(m => B.chooseBalance(m));\n"
            "process.stdout.write(JSON.stringify(out, (k, v) => typeof v === 'bigint' ? String(v) : v));\n"
        )
        proc = subprocess.run(
            [node, "--input-type=module", "-e", script],
            input=json.dumps(cases), text=True, encoding="utf-8",
            capture_output=True, cwd=str(ROOT),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        js = json.loads(proc.stdout)
        for matrix, js_result in zip(cases, js):
            py_result = B.choose_balance(matrix)
            self.assertEqual(js_result["ok"], py_result["ok"])
            if py_result["ok"]:
                self.assertEqual([int(v) for v in js_result["coefficients"]], py_result["coefficients"])
                self.assertEqual(js_result["underdetermined"], py_result["underdetermined"])
                self.assertEqual(js_result["degreesOfFreedom"], py_result["degrees_of_freedom"])
                self.assertEqual(js_result["selectionRule"], py_result["selection_rule"])
                self.assertEqual(
                    [[int(v) for v in row] for row in js_result["alternatives"]],
                    py_result["alternatives"],
                )


if __name__ == "__main__":
    unittest.main()
