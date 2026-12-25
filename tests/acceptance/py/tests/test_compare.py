import math
import unittest

from formularly_acceptance.compare import (
    match_result, match_expectation, match_error, match_steps, result_text,
    approx_complex_of, MATCHER_KEYS, ERROR_CODES,
)


class CompareTests(unittest.TestCase):
    def ok(self, actual, matcher, options=None):
        result = match_result(actual, matcher, options or {})
        self.assertTrue(result["pass"], f"{matcher} failed: {result['failures']}")

    def bad(self, actual, matcher, options=None):
        result = match_result(actual, matcher, options or {})
        self.assertFalse(result["pass"], f"{matcher} unexpectedly passed")

    def test_exact_and_decimal(self):
        half = {"kind": "number", "exact": "1/2", "decimal": "0.5", "value": "1/2"}
        self.ok(half, {"exact": "1/2"})
        self.ok(half, {"exact": "2/4"})
        self.ok(half, {"exact": "0.5"})
        self.ok(half, {"decimal": "0.50"})
        self.ok(half, {"value": "1/2"})
        self.bad(half, {"exact": "1/3"})
        self.bad(half, {"decimal": "0.51"})
        self.ok({"kind": "number", "value": "0.30000000000000004"}, {"approx": 0.3, "tolerance": 1e-6})
        self.bad({"kind": "number", "value": "0.30000000000000004"}, {"decimal": "0.3"})
        self.ok({"kind": "number", "value": "−1/2"}, {"value": "-1/2"})

    def test_approximation(self):
        self.ok({"kind": "number", "value": "3.14159265"}, {"approx": math.pi, "tolerance": 1e-7})
        self.bad({"kind": "number", "value": "3.14159265"}, {"approx": math.pi, "tolerance": 1e-12})
        self.ok({"kind": "number", "exact": "1/3"}, {"approx": 1 / 3, "tolerance": 1e-12})
        self.ok({"kind": "number", "value": "sqrt(2)"}, {"approx": math.sqrt(2), "tolerance": 1e-12})
        self.ok({"kind": "complex", "re": "5", "im": "5"}, {"approxComplex": {"re": 5, "im": 5}})
        self.ok({"kind": "complex", "value": "5-5i"}, {"approxComplex": {"re": 5, "im": -5}})
        self.bad({"kind": "complex", "re": "5", "im": "5"}, {"approxComplex": {"re": 5, "im": -5}})
        self.bad({"kind": "number", "value": "NaN"}, {"approx": 0})
        approx = approx_complex_of({"kind": "complex", "re": "-1/2", "im": "3/4"})
        self.assertEqual(approx["re"], -0.5)
        self.assertEqual(approx["im"], 0.75)

    def test_matrix(self):
        inv = {"kind": "matrix", "value": [["-2", "1"], ["3/2", "-1/2"]]}
        self.ok(inv, {"matrix": [["-2", "1"], ["3/2", "-1/2"]]})
        self.ok(inv, {"matrix": [[-2, 1], [1.5, -0.5]], "tolerance": 1e-12})
        self.bad(inv, {"matrix": [["-2", "1"], ["3/2", "1/2"]]})
        self.bad(inv, {"matrix": [[-2, 1]]})
        self.bad({"kind": "number", "value": "1"}, {"matrix": [[1]]})
        self.ok({"kind": "matrix", "value": [["0.9999999999", "0"], ["0", "1"]]}, {"matrix": [["1", "0"], ["0", "1"]], "tolerance": 1e-9})
        self.bad({"kind": "matrix", "value": [["0.9999999999", "0"], ["0", "1"]]}, {"matrix": [["1", "0"], ["0", "1"]]})

    def test_solutions(self):
        roots = {"kind": "solutions", "solutions": [{"x": "3"}, {"x": "2"}]}
        self.ok(roots, {"solutions": {"x": ["2", "3"]}})
        self.ok(roots, {"solutions": [{"x": "2"}, {"x": "3"}]})
        self.ok({"x": ["2", "3"]}, {"solutions": {"x": ["2", "3"]}})
        self.ok({"kind": "solutions", "solutions": {"x": ["2", "3"]}}, {"solutions": {"x": ["2", "3"]}})
        self.bad(roots, {"solutions": {"x": ["2", "4"]}})
        self.bad(roots, {"solutions": {"x": ["2"]}})
        self.bad(roots, {"solutions": {"y": ["2", "3"]}})
        self.ok({"solutions": [{"x": "2", "y": "1"}]}, {"solutions": [{"x": "2", "y": "1"}]})
        self.ok({"solutions": [{"x": "2", "y": "1"}]}, {"solutions": {"x": ["2"], "y": ["1"]}})
        self.ok({"solutions": ["x = 2", "x = 3"]}, {"solutions": {"x": ["2", "3"]}})
        self.ok({"solutions": [{"x": "-1/2+3/2i"}, {"x": "-1/2-3/2i"}]}, {"solutions": {"x": ["-1/2+3/2i", "-1/2-3/2i"]}})
        self.ok({"solutions": [{"x": "i"}, {"x": "-i"}]}, {"solutions": {"x": ["-i", "i"]}})

    def test_solutions_approx(self):
        actual = {"solutions": {"x": ["1.41421356237", "-1.41421356237"]}}
        self.ok(actual, {"solutionsApprox": {"x": [math.sqrt(2), -math.sqrt(2)]}, "tolerance": 1e-9})
        self.bad(actual, {"solutionsApprox": {"x": [math.sqrt(2), 1]}, "tolerance": 1e-9})
        self.bad(actual, {"solutionsApprox": {"x": [math.sqrt(2)]}, "tolerance": 1e-9})
        self.ok({"solutions": [{"x": "3.0000001", "y": "4.0000001"}, {"x": "4", "y": "3"}]},
                {"solutionsApprox": [{"x": 3, "y": 4}, {"x": 4, "y": 3}], "tolerance": 1e-5})
        self.ok({"solutions": [{"x": "-0.5+0.866025403784i"}]},
                {"solutionsApprox": {"x": [{"re": -0.5, "im": 0.866025403784}]}, "tolerance": 1e-9})

    def test_expressions(self):
        self.ok({"kind": "expression", "value": "x*cos(x)+sin(x)"}, {"expression": "sin(x)+x*cos(x)"})
        self.ok({"kind": "expression", "value": "3x^2"}, {"expression": "3*x^2"})
        self.ok({"kind": "expression", "value": "x^2/2 + x^2/2"}, {"expression": "x^2"})
        self.bad({"kind": "expression", "value": "x^3"}, {"expression": "x^2"})
        self.ok({"kind": "expression", "value": "x^3/3 + C"}, {"expressionUpToConstant": "x^3/3"})
        self.bad({"kind": "expression", "value": "x^3/3 + x"}, {"expressionUpToConstant": "x^3/3"})
        self.bad({"kind": "expression", "value": ""}, {"expression": "x"})
        self.bad({"kind": "expression", "value": "undefined"}, {"expression": "x"})
        self.bad({"kind": "number", "value": "5"}, {"expression": "x"})

    def test_collections_and_combinators(self):
        self.ok({"kind": "list", "value": ["1", "2", "3"]}, {"set": ["3", "1", "2"]})
        self.ok({"kind": "list", "value": ["1", "2", "3"]}, {"list": ["1", "2", "3"]})
        self.bad({"kind": "list", "value": ["1", "2", "3"]}, {"list": ["3", "2", "1"]})
        self.bad({"kind": "list", "value": ["1", "2"]}, {"set": ["1", "2", "3"]})
        self.bad({"kind": "list", "value": ["1", "1", "2"]}, {"set": ["1", "2", "3"]})
        self.ok({"kind": "list", "value": [5, "f(x)=x^2+1", 26]},
                {"list": [{"exact": "5"}, {"regex": r"f\(x\)=x\^2\+1"}, {"exact": "26"}]})
        self.ok({"kind": "list", "value": [{"kind": "number", "exact": "5"}, {"kind": "complex", "exact": "2i"}, {"kind": "number", "value": "7"}]},
                {"list": ["5", "2i", "7"]})
        self.ok({"kind": "regression", "slope": "2", "intercept": "1", "r": "1"},
                {"fields": {"slope": {"exact": "2"}, "intercept": {"exact": "1"}}})
        self.bad({"kind": "regression", "slope": "2"}, {"fields": {"intercept": {"exact": "1"}}})
        self.ok({"kind": "number", "value": "12"}, {"anyOf": [{"exact": "11"}, {"exact": "12"}]})
        self.bad({"kind": "number", "value": "12"}, {"anyOf": [{"exact": "11"}, {"exact": "13"}]})
        self.ok({"kind": "number", "value": "12"}, {"allOf": [{"exact": "12"}, {"approx": 12}]})
        self.ok({"kind": "number", "value": "12"}, {"not": {"exact": "13"}})
        self.bad({"kind": "number", "value": "12"}, {"not": {"exact": "12"}})
        self.ok({"kind": "boolean", "value": True}, {"equals": {"kind": "boolean", "value": True}})
        self.ok({"kind": "list", "value": []}, {"empty": True, "list": []})
        self.bad({"kind": "list", "value": [1]}, {"empty": True})
        self.bad({"kind": "number", "value": "1"}, {"empty": True})

    def test_formatting_matchers(self):
        self.ok({"kind": "number", "value": "1.235e4"}, {"scientific": True, "sigFigs": 4, "approx": 12350, "tolerance": 1e-12})
        self.bad({"kind": "number", "value": "12.35e3"}, {"scientific": True})
        self.ok({"kind": "number", "value": "12.35e3"}, {"engineering": True, "sigFigs": 4, "approx": 12350, "tolerance": 1e-12})
        self.bad({"kind": "number", "value": "1.235e4"}, {"engineering": True})
        self.ok({"kind": "number", "value": "0.333333"}, {"sigFigs": 6, "approx": 0.333333, "tolerance": 1e-12, "scientific": False, "engineering": False})
        self.bad({"kind": "number", "value": "0.333333"}, {"sigFigs": 5})
        self.ok({"kind": "number", "exact": "3628800"}, {"intDigits": 7, "intPrefix": "362", "intSuffix": "800"})
        self.bad({"kind": "number", "exact": "3628800"}, {"intDigits": 8})
        self.ok({"kind": "number", "value": "3.25"}, {"prefix": "3.2", "suffix": "25", "minLength": 4})
        self.bad({"kind": "number", "value": "3.25"}, {"minLength": 10})
        self.ok({"kind": "number", "value": "1/2"}, {"regex": "^1/2$"})
        self.bad({"kind": "number", "exact": "1/2", "value": "0.5"}, {"regex": "^1/2$"})

    def test_primitives_and_text(self):
        self.assertTrue(match_result({"kind": "number", "value": "14"}, 14)["pass"])
        self.assertFalse(match_result({"kind": "number", "value": "15"}, 14)["pass"])
        self.assertTrue(match_result({"kind": "boolean", "value": True}, True)["pass"])
        self.assertTrue(match_result({"kind": "text", "value": "hello"}, "hello")["pass"])
        self.assertTrue(match_result({"kind": "number", "value": "6"}, "6")["pass"])
        self.assertEqual(result_text({"kind": "complex", "re": "3", "im": "-4"}, "value"), "3-4i")
        self.assertEqual(result_text({"kind": "number", "exact": "1/2"}, "exact"), "1/2")
        self.assertEqual(result_text({"kind": "number", "exact": "1/2"}, "decimal"), "1/2")
        self.assertEqual(result_text(7, "value"), "7")

    def test_unknown_and_empty(self):
        self.assertFalse(match_result({"kind": "number", "value": "1"}, {"bogus": 1})["pass"])
        self.assertFalse(match_result({"kind": "number", "value": "1"}, {})["pass"])
        self.assertFalse(match_result({"kind": "number", "value": "1"}, {"tolerance": 1e-9})["pass"])
        self.assertIn("solutionsApprox", MATCHER_KEYS)
        self.assertIn("no_solution", ERROR_CODES)

    def test_steps(self):
        self.assertFalse(match_steps({}, {})["pass"])
        self.assertTrue(match_steps({}, {"required": False})["pass"])
        self.assertTrue(match_steps({"steps": ["isolate x"]}, {"minCount": 1})["pass"])
        self.assertFalse(match_steps({"steps": ["one"]}, {"minCount": 2})["pass"])
        self.assertTrue(match_steps({"result": {"steps": [{"title": "Subtract 5", "text": "x = 2"}]}}, {"minCount": 1, "contains": ["x = 2"]})["pass"])
        self.assertTrue(match_steps({"steps": [r"\frac{1}{2} + x = 1"]}, {"minCount": 1})["pass"])
        self.assertFalse(match_steps({"steps": [r"\frac{1}{2} + x = 1"]}, {"minCount": 1, "noRawLatex": True})["pass"])
        self.assertTrue(match_steps({"steps": [{"text": "x = 1/2", "latex": r"\frac{1}{2}"}]}, {"minCount": 1, "noRawLatex": True})["pass"])
        self.assertFalse(match_steps({"steps": "not an array"}, {})["pass"])
        self.assertFalse(match_steps({"steps": [""]}, {"minCount": 1})["pass"])

    def test_errors(self):
        err = {"ok": False, "error": {"code": "syntax_error", "message": "Unexpected '*'", "position": 2}}
        self.assertTrue(match_error(err, {"code": "syntax_error"})["pass"])
        self.assertTrue(match_error(err, {"code": ["syntax_error", "domain_error"], "position": 2})["pass"])
        self.assertFalse(match_error(err, {"code": "domain_error"})["pass"])
        self.assertFalse(match_error(err, {"position": 3})["pass"])
        self.assertTrue(match_error(err, {"messageIncludes": ["Unexpected", "*"]})["pass"])
        self.assertTrue(match_error(err, {"messagePattern": "^Unexpected"})["pass"])
        self.assertFalse(match_error(err, {"messageIncludes": ["wrong"]})["pass"])
        self.assertFalse(match_error({"ok": True, "result": {"value": "1"}}, {})["pass"])
        self.assertFalse(match_error({"ok": False, "error": {"code": "syntax_error", "message": ""}}, {})["pass"])
        self.assertTrue(match_error({"ok": False, "error": {"code": "syntax_error", "message": ""}}, {"allowEmptyMessage": True})["pass"])

    def test_expectation(self):
        response = {"ok": True, "result": {"kind": "number", "exact": "1/2", "decimal": "0.5", "value": "1/2"}, "steps": ["step one", "step two"]}
        self.assertTrue(match_expectation(response, {"result": {"exact": "1/2"}, "steps": {"minCount": 2}, "contains": ["step two"], "notContains": ["0.30000000000000004"]})["pass"])
        self.assertFalse(match_expectation(response, {"contains": ["missing"]})["pass"])
        self.assertFalse(match_expectation(response, {"notContains": ["step one"]})["pass"])
        self.assertFalse(match_expectation(response, {"result": {"exact": "1/3"}})["pass"])


if __name__ == "__main__":
    unittest.main()
