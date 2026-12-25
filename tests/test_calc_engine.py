"""Tests for the calculator computation core (equation_editor.calc_engine).

Covers the mathematics acceptance table, the error contract, formatting
controls and state persistence.  When Node.js and the browser engine
(app/js/core/calc-engine.js) are present, every fixture case is also run
through both engines and their reports are compared field by field.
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
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor import calc_engine as ce  # noqa: E402


def load_fixture():
    with open(ROOT / "tests" / "fixtures" / "calc-cases.json", encoding="utf-8") as f:
        return json.load(f)


FIXTURE = load_fixture()


def find_node():
    candidates = [os.environ.get("NODE"), shutil.which("node"), shutil.which("nodejs")]
    home = Path.home()
    candidates.extend([
        str(home / ".local" / "node" / "bin" / "node"),
        str(home / ".local" / "bin" / "node"),
    ])
    for c in candidates:
        if c and Path(c).exists():
            return str(c)
    return None


def report_key(r):
    return (
        r.get("ok"),
        r.get("kind"),
        r.get("exact"),
        r.get("decimal"),
        r.get("latex"),
        (r.get("error") or {}).get("code"),
        [s.get("latex") for s in (r.get("steps") or [])],
    )


class AcceptanceTests(unittest.TestCase):
    def test_acceptance_checks(self):
        for item in FIXTURE["acceptance"]:
            with self.subTest(item=item["name"]):
                r = ce.evaluate(item["input"], item.get("options") or {})
                self.assertTrue(r.get("ok"), "%s -> %r" % (item["input"], r.get("error")))
                e = item["expect"]
                for key in ("kind", "exact", "decimal", "latex"):
                    if key in e:
                        self.assertEqual(r.get(key), e[key], "%s %s" % (item["name"], key))
                if "steps_min" in e:
                    self.assertGreaterEqual(len(r.get("steps") or []), e["steps_min"])
                for frag in e.get("steps_contains") or []:
                    self.assertTrue(any(frag in s.get("latex", "") for s in r.get("steps") or []),
                                    "%s missing step %s" % (item["name"], frag))

    def test_error_contract(self):
        for item in FIXTURE["errors"]:
            with self.subTest(input=item["input"]):
                r = ce.evaluate(item["input"], item.get("options") or {})
                self.assertFalse(r.get("ok"), item["input"])
                self.assertEqual(r["error"]["code"], item["code"], r["error"])
                self.assertTrue(r["error"]["message"])


class FormattingTests(unittest.TestCase):
    def test_precision_and_formats(self):
        self.assertEqual(ce.evaluate("0.1+0.2")["decimal"], "0.3")
        self.assertEqual(ce.evaluate("1/3", precision=5)["decimal"], "0.33333")
        self.assertEqual(ce.evaluate("1/3", precision=5, numberFormat="scientific")["decimal"], "3.3333e-1")
        self.assertEqual(ce.evaluate("12345", precision=4, numberFormat="scientific")["decimal"], "1.235e+4")
        self.assertEqual(ce.evaluate("12345", precision=4, numberFormat="engineering")["decimal"], "12.35e+3")
        self.assertEqual(ce.evaluate("1/3", precision=20)["decimal"], "0.33333333333333333333")
        self.assertEqual(ce.evaluate("sin(30)", angleMode="deg")["exact"], "1/2")
        self.assertEqual(ce.evaluate("sin(100)", angleMode="grad")["exact"], "1")

    def test_symbolic_results_have_no_fabricated_decimal(self):
        r = ce.evaluate("x+1")
        self.assertTrue(r["ok"])
        self.assertEqual(r["kind"], "symbolic")
        self.assertIsNone(r["decimal"])

    def test_format_value_helper(self):
        f = ce.format_value(("q", ce.Fraction(1, 2)), precision=6)
        self.assertEqual(f["exact"], "1/2")
        self.assertEqual(f["decimal"], "0.5")
        self.assertEqual(f["latex"], "\\frac{1}{2}")

    def test_module_surface(self):
        self.assertEqual(ce.VERSION, "0.4.1.0")
        self.assertIn("pi", ce.CONSTANTS)
        self.assertIn("c_light", ce.CONSTANTS)
        self.assertIn("integrate", ce.FUNCTION_NAMES)
        self.assertEqual(ce.ERROR_CODES["DIVISION_BY_ZERO"], "division_by_zero")
        self.assertTrue(any(c["name"] == "N_A" for c in ce.describe_constants()))


class StateTests(unittest.TestCase):
    def test_state_persistence(self):
        for item in FIXTURE["state"]:
            with self.subTest(assign=item["assign"]):
                first = ce.evaluate(item["assign"])
                self.assertTrue(first.get("ok"), first.get("error"))
                opts = {}
                if first.get("variables"):
                    opts["variables"] = first["variables"]
                if first.get("functions"):
                    opts["functions"] = first["functions"]
                nxt = ce.evaluate(item["next"], opts)
                self.assertTrue(nxt.get("ok"), nxt.get("error"))
                self.assertEqual(nxt["exact"], item["expect"]["exact"])
                self.assertEqual(nxt["decimal"], item["expect"]["decimal"])

    def test_assignment_report(self):
        r = ce.evaluate("a = 5")
        self.assertEqual(r["kind"], "assignment")
        self.assertEqual(r["exact"], "a = 5")
        self.assertEqual(r["variables"], {"a": "5"})

    def test_deterministic_random(self):
        a = ce.evaluate("random()", seed=42)
        b = ce.evaluate("random()", seed=42)
        self.assertTrue(a["ok"])
        self.assertEqual(a["exact"], b["exact"])


class AstTests(unittest.TestCase):
    def test_ast_documents(self):
        for item in FIXTURE["asts"]:
            with self.subTest(label=item["label"]):
                r = ce.evaluate_ast(item["doc"], item["options"])
                self.assertTrue(r.get("ok"), "%s -> %r" % (item["label"], r.get("error")))
        # The parsed editor ASTs resolve to the same results as LaTeX input.
        expected = {
            "\\frac{1}{3}+\\frac{1}{6}": "1/2",
            "x^2-5x+6=0": "x = 2, x = 3",
            "\\sqrt{-4}": "2i",
            "\\int_0^1 x^2\\,dx": "1/3",
            "\\frac{d}{dx}(x\\sin x)": "sin(x) + x*cos(x)",
            "\\sin(30)": "1/2",
            "10!": "3628800",
            "\\binom{10}{3}": "120",
        }
        for item in FIXTURE["asts"]:
            if item["label"] in expected:
                r = ce.evaluate_ast(item["doc"], item["options"])
                self.assertEqual(r["exact"], expected[item["label"]])


class ParityTests(unittest.TestCase):
    def _run_js(self, cases):
        node = find_node()
        if not node:
            self.skipTest("Node.js not available — browser/service parity comparison skipped")
        engine = ROOT / "app" / "js" / "core" / "calc-engine.js"
        runner = ROOT / "tests" / "js" / "calc_runner.mjs"
        if not engine.exists() or not runner.exists():
            self.skipTest("browser calculator engine or runner not present in this tree")
        proc = subprocess.run([node, str(runner)], input=json.dumps(cases), capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT))
        if proc.returncode != 0:
            self.fail("browser engine failed: %s" % proc.stderr[-500:])
        return json.loads(proc.stdout)

    def test_service_matches_browser_engine_on_fixture(self):
        cases = [{"input": c["input"], "options": c.get("options") or {}} for c in FIXTURE["parity"]]
        js_reports = self._run_js(cases)
        mismatches = []
        for case, js in zip(cases, js_reports):
            py = ce.evaluate(case["input"], case["options"])
            if report_key(js) != report_key(py):
                mismatches.append((case["input"], report_key(js), report_key(py)))
        self.assertEqual(mismatches, [], "first mismatch: %r" % (mismatches[:1],))

    def test_service_matches_browser_engine_on_ast_documents(self):
        cases = [{"input": a["doc"], "options": a["options"]} for a in FIXTURE["asts"]]
        js_reports = self._run_js(cases)
        for item, js in zip(FIXTURE["asts"], js_reports):
            py = ce.evaluate_ast(item["doc"], item["options"])
            self.assertEqual(report_key(js), report_key(py), item["label"])

    def test_parity_fixture_has_no_internal_errors(self):
        for case in FIXTURE["parity"]:
            r = ce.evaluate(case["input"], case.get("options") or {})
            self.assertIsInstance(r.get("ok"), bool, case["input"])
            if not r["ok"]:
                self.assertNotEqual(r["error"]["code"], "internal_error",
                                    "%s: %s" % (case["input"], r["error"]["message"]))


class PartialFractionsTests(unittest.TestCase):
    def test_outputs_and_aliases(self):
        for name in ("partfrac", "apart", "partfractions", "partialfraction", "partialfractions",
                     "partial_fraction", "partial_fractions"):
            self.assertIn(name, ce.FUNCTION_NAMES)
        expected = {
            "partfrac(1/(x^2-1), x)": "1/2/(x - 1) - 1/2/(x + 1)",
            "partfrac(1/(x^2-1))": "1/2/(x - 1) - 1/2/(x + 1)",
            "apart(1/(x^2-1), x)": "1/2/(x - 1) - 1/2/(x + 1)",
            "partial_fraction((3x+2)/(x^2-1), x)": "5/2/(x - 1) + 1/2/(x + 1)",
            "partial_fractions(x/(x-1)^2, x)": "1/(x - 1)^2 + 1/(x - 1)",
            "partialfractions((x^2-1)/(x-1))": "x + 1",
            "partfractions(x^2/(x^2+1), x)": "-1/(x^2 + 1) + 1",
            "PARTFRAC(1/(x^2+1)^2, x)": "1/(x^2 + 1)^2",
            "partfrac(1/(x^4+5x^2+4), x)": "1/3/(x^2 + 1) - 1/3/(x^2 + 4)",
            "partfrac(1/(y^2-1), y)": "1/2/(y - 1) - 1/2/(y + 1)",
            "partfrac(5)": "5",
        }
        for expr, exact in expected.items():
            with self.subTest(expr=expr):
                r = ce.evaluate(expr)
                self.assertTrue(r.get("ok"), r.get("error"))
                if exact != "5":
                    self.assertEqual(r.get("kind"), "symbolic")
                self.assertEqual(r.get("exact"), exact)
        r = ce.evaluate("partfrac(1/(x^2-1), x)")
        self.assertEqual(r["latex"], "\\frac{\\frac{1}{2}}{x - 1} - \\frac{\\frac{1}{2}}{x + 1}")

    def test_decomposition_matches_original(self):
        cases = ["1/(x^2-1)", "x/(x-1)^2", "(3x+2)/(x^2-1)", "1/(x^2+1)^2", "1/(x^3-1)", "x^5/(x^2+1)"]
        for expr in cases:
            pf = ce.evaluate("partfrac(%s, x)" % expr)
            self.assertTrue(pf.get("ok"), pf.get("error"))
            for at in ("2", "3", "-2", "1/2"):
                left = ce.evaluate("substitute(%s, x, %s)" % (expr, at))
                right = ce.evaluate("substitute(%s, x, %s)" % (pf["exact"], at))
                self.assertTrue(right.get("ok"), right.get("error"))
                lv = left.get("decimal") or left.get("exact")
                rv = right.get("decimal") or right.get("exact")
                self.assertAlmostEqual(float(lv), float(rv), places=9, msg="%s at x=%s" % (expr, at))

    def test_errors(self):
        r = ce.evaluate("partfrac(1/(x+y))")
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"]["code"], "not_supported")
        self.assertIn("single variable", r["error"]["message"])
        self.assertEqual(ce.evaluate("partfrac(1/(x+y), x)")["error"]["code"], "not_supported")
        self.assertEqual(ce.evaluate("partfrac(1/(x^2-1), 2)")["error"]["code"], "syntax_error")
        self.assertEqual(ce.evaluate("partfrac(1/(x^2-1), x, 2)")["error"]["code"], "wrong_arity")
        self.assertEqual(ce.evaluate("partfrac(sin(x)/(x^2-1), x)")["error"]["code"], "not_supported")

if __name__ == "__main__":
    unittest.main()
