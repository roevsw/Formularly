"""Independent checks for the shared solve fixtures and parity with the
Python compute service.

Run with ``python3 -m unittest`` from this directory.  The checks use SymPy
(through the repository's own expression parser) to confirm that every
expected solution in ``fixtures/solve-cases.json`` really satisfies its
equation, and compare a few results with ``equation_editor.tools``.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURES = json.loads((HERE / "fixtures" / "solve-cases.json").read_text(encoding="utf-8"))


def _find_repo() -> Path | None:
    for candidate in (HERE, *HERE.parents):
        if (candidate / "equation_editor" / "calculus_engine.py").exists():
            return candidate
    return None


REPO = _find_repo()
if REPO is not None and str(REPO) not in __import__("sys").path:
    __import__("sys").path.insert(0, str(REPO))

try:
    import sympy as sp
except Exception:  # pragma: no cover
    sp = None

try:
    from equation_editor import calculus_engine as ce
    from equation_editor import tools as service_tools
except Exception:  # pragma: no cover
    ce = None
    service_tools = None


def _parse_side(text: str):
    return ce.parse_expression(text)


def _parse_relation(text: str):
    parts = [p.strip() for p in text.split("=")]
    if len(parts) == 2:
        return _parse_side(parts[0]), _parse_side(parts[1])
    return _parse_side(text), sp.Integer(0)


@unittest.skipUnless(sp is not None and ce is not None, "SymPy or the repository parser is unavailable")
class FixtureMathematicsTests(unittest.TestCase):
    def test_fixture_schema(self):
        self.assertIn("equations", FIXTURES)
        self.assertIn("systems", FIXTURES)
        seen = set()
        for case in FIXTURES["equations"] + FIXTURES["systems"]:
            self.assertIn("input", case)
            self.assertIn(case["status"], {"solved", "no_solution", "identity", "approximate", "inconsistent", "infinite"})
            self.assertNotIn(case["input"], seen)
            seen.add(case["input"])

    def test_expected_solutions_satisfy_equations(self):
        checked = 0
        for case in FIXTURES["equations"]:
            if not case.get("solutions"):
                continue
            lhs, rhs = _parse_relation(case["input"])
            diff = lhs - rhs
            free = sorted(diff.free_symbols, key=lambda s: str(s))
            self.assertTrue(free, case["input"])
            var = free[0]
            for solution in case["solutions"]:
                value = _parse_side(solution)
                residual = sp.simplify(diff.subs(var, value))
                self.assertEqual(residual, 0, f"{case['input']} at {solution}: residual {residual}")
                checked += 1
        self.assertGreater(checked, 40)

    def test_identity_and_contradiction_fixtures(self):
        for case in FIXTURES["equations"]:
            if case["status"] == "identity" and "=" in case["input"]:
                lhs, rhs = _parse_relation(case["input"])
                self.assertEqual(sp.simplify(lhs - rhs), 0, case["input"])
            if case["input"] in ("2+2=5",):
                lhs, rhs = _parse_relation(case["input"])
                self.assertNotEqual(sp.simplify(lhs - rhs), 0)

    def test_expected_solutions_satisfy_systems(self):
        checked = 0
        for case in FIXTURES["systems"]:
            if not case.get("solutions"):
                continue
            equations = []
            for part in case["input"].split(","):
                part = part.strip()
                if not part:
                    continue
                lhs, rhs = _parse_relation(part)
                equations.append(lhs - rhs)
            symbols = sorted({s for eq in equations for s in eq.free_symbols}, key=lambda s: str(s))
            for solution in case["solutions"]:
                subs = {sym: _parse_side(solution[str(sym)]) for sym in symbols}
                for eq in equations:
                    self.assertEqual(sp.simplify(eq.subs(subs)), 0, f"{case['input']} at {solution}")
                checked += 1
        self.assertGreater(checked, 8)

    def test_polynomial_solution_counts_match_sympy(self):
        for case in FIXTURES["equations"]:
            if case["status"] != "solved":
                continue
            if not case["input"].endswith("=0"):
                continue
            if any(ch in case["input"] for ch in "/|"):
                continue
            lhs, rhs = _parse_relation(case["input"])
            diff = sp.expand(lhs - rhs)
            free = sorted(diff.free_symbols, key=lambda s: str(s))
            if len(free) != 1:
                continue
            # The repository parser declares symbols real; use a general complex
            # symbol here so complex roots are counted too.
            complex_var = sp.Symbol(str(free[0]))
            sympy_roots = sp.solve(diff.subs(free[0], complex_var), complex_var)
            self.assertEqual(len(sympy_roots), len(case["solutions"]), case["input"])


@unittest.skipUnless(sp is not None and ce is not None and service_tools is not None, "compute service unavailable")
class ServiceParityTests(unittest.TestCase):
    def test_quadratic_and_cubic_parity(self):
        for equation, expected in [("x^2-5x+6=0", ["2", "3"]), ("x^3-6x^2+11x-6=0", ["1", "2", "3"])]:
            result = service_tools.tool_solve_equation({"equation": equation})
            self.assertTrue(result["ok"])
            self.assertEqual(result["solutions"], expected)
            self.assertEqual(result["latex"], "x = " + ", x = ".join(expected))

    def test_system_parity(self):
        result = service_tools.tool_solve_equation({"equations": ["2x+y=5", "x-y=1"]})
        self.assertTrue(result["ok"])
        self.assertEqual(result["type"], "system")
        self.assertEqual(result["solutions"], [{"x": "2", "y": "1"}])
        self.assertEqual(result["latex"], "x = 2, y = 1")

    def test_radical_solution_equivalent(self):
        result = service_tools.tool_solve_equation({"equation": "sqrt(x+3)=x-1"})
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["solutions"]), 1)
        value = _parse_side(result["solutions"][0].replace(" ", ""))
        ours = (3 + sp.sqrt(17)) / 2
        self.assertEqual(sp.simplify(value - ours), 0)

    def test_rational_equation_parity(self):
        result = service_tools.tool_solve_equation({"equation": "1/(x-1)=2"})
        self.assertTrue(result["ok"])
        self.assertEqual([sp.simplify(_parse_side(s) - sp.Rational(3, 2)) for s in result["solutions"]], [0])


if __name__ == "__main__":
    unittest.main()
