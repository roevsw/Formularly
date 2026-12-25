import math
import unittest

from formularly_acceptance.expr import (
    ExprError, tokenize_expression, parse_expression, evaluate_expression,
    collect_variables, equivalent_expressions,
)


class ExpressionTests(unittest.TestCase):
    def test_precedence_and_associativity(self):
        cases = [
            ("2+3*4", 14), ("2+3*4^2", 50), ("2^3^2", 512), ("-3^2", -9), ("(-3)^2", 9),
            ("8/4/2", 1), ("1-2-3", -4), ("2(3+4)", 14), ("(1+2)(3+4)", 21),
            ("3(4+5)-6/3", 25), ("2^3*4", 32), ("2*3^2", 18), ("(1+2)^2", 9), ("10-2*3+1", 5),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(evaluate_expression(text), expected)

    def test_postfix_and_radicals(self):
        self.assertEqual(evaluate_expression("10!"), 3628800)
        self.assertEqual(evaluate_expression("0!"), 1)
        self.assertEqual(evaluate_expression("50%"), 0.5)
        self.assertEqual(evaluate_expression("200*15%"), 30)
        self.assertEqual(evaluate_expression("|1-4|"), 3)
        self.assertEqual(evaluate_expression("|3-4|+|5-8|"), 4)
        self.assertEqual(evaluate_expression("√9"), 3)
        self.assertEqual(evaluate_expression("√9+2√4"), 7)
        self.assertEqual(evaluate_expression("√(16)+1"), 5)
        self.assertEqual(evaluate_expression("2^3!"), 64)

    def test_constants_and_functions(self):
        self.assertAlmostEqual(evaluate_expression("pi"), math.pi, places=14)
        self.assertAlmostEqual(evaluate_expression("π"), math.pi, places=14)
        self.assertAlmostEqual(evaluate_expression("e"), math.e, places=14)
        self.assertAlmostEqual(evaluate_expression("sin(pi/6)"), 0.5, places=14)
        self.assertAlmostEqual(evaluate_expression("cos(0)"), 1, places=14)
        self.assertAlmostEqual(evaluate_expression("exp(ln(5))"), 5, places=12)
        self.assertAlmostEqual(evaluate_expression("log(8,2)"), 3, places=12)
        self.assertAlmostEqual(evaluate_expression("log10(1000)"), 3, places=12)
        self.assertAlmostEqual(evaluate_expression("ln(e^2)"), 2, places=12)
        self.assertAlmostEqual(evaluate_expression("cosh(0)"), 1, places=14)
        self.assertAlmostEqual(evaluate_expression("sinh(ln(2))"), 0.75, places=12)
        self.assertEqual(evaluate_expression("nCr(10,3)"), 120)
        self.assertEqual(evaluate_expression("nPr(10,3)"), 720)
        self.assertEqual(evaluate_expression("gcd(12,18)"), 6)
        self.assertEqual(evaluate_expression("lcm(4,6)"), 12)
        self.assertEqual(evaluate_expression("round(2.5)"), 3)
        self.assertEqual(evaluate_expression("round(-2.5)"), -3)
        self.assertEqual(evaluate_expression("floor(-1.5)"), -2)
        self.assertEqual(evaluate_expression("ceil(-1.5)"), -1)
        self.assertEqual(evaluate_expression("mod(7,3)"), 1)
        self.assertAlmostEqual(evaluate_expression("6÷2×3−1"), 8, places=14)
        self.assertAlmostEqual(evaluate_expression("2·π"), 2 * math.pi, places=14)
        self.assertEqual(evaluate_expression("root(32,5)"), 2)
        self.assertEqual(evaluate_expression("cbrt(-8)"), -2)

    def test_variables(self):
        self.assertEqual(evaluate_expression("x^2+2x+1", {"x": 3}), 16)
        self.assertAlmostEqual(evaluate_expression("a*b+1", {"a": 2.5, "b": 4}), 11)
        with self.assertRaises(ExprError):
            evaluate_expression("y+1", {})
        self.assertEqual(sorted(collect_variables(parse_expression("a*x^2 + sin(t) + pi + e"))), ["a", "t", "x"])

    def test_syntax_errors_with_positions(self):
        with self.assertRaises(ExprError) as ctx:
            evaluate_expression("")
        self.assertEqual(ctx.exception.position, 0)
        with self.assertRaises(ExprError) as ctx:
            evaluate_expression("2+*3")
        self.assertEqual(ctx.exception.position, 2)
        with self.assertRaises(ExprError) as ctx:
            evaluate_expression("(1+2")
        self.assertEqual(ctx.exception.position, 4)
        with self.assertRaises(ExprError) as ctx:
            evaluate_expression("2 +")
        self.assertEqual(ctx.exception.position, 3)
        with self.assertRaises(ExprError) as ctx:
            evaluate_expression("foo(1)")
        self.assertEqual(ctx.exception.position, 0)
        with self.assertRaises(ExprError):
            evaluate_expression("sin(1,2)")
        with self.assertRaises(ExprError):
            evaluate_expression("1 @ 2")
        self.assertEqual(len(tokenize_expression("2+3")), 4)

    def test_equivalence(self):
        self.assertTrue(equivalent_expressions("sin(x)^2+cos(x)^2", "1")["ok"])
        self.assertTrue(equivalent_expressions("sin(x) + x*cos(x)", "x*cos(x) + sin(x)")["ok"])
        self.assertTrue(equivalent_expressions("3x^2", "3*x^2")["ok"])
        self.assertFalse(equivalent_expressions("x^2", "x^3")["ok"])
        self.assertTrue(equivalent_expressions("(x+1)^2", "x^2+2x+1")["ok"])
        self.assertTrue(equivalent_expressions("sqrt(x^2)", "x")["ok"])
        self.assertTrue(equivalent_expressions("x^3/3", "x^3/3 + C", {"upToConstant": True})["ok"])
        self.assertTrue(equivalent_expressions("x^3/3", "x^3/3 + 5", {"upToConstant": True})["ok"])
        self.assertFalse(equivalent_expressions("x^2", "x^2 + x", {"upToConstant": True})["ok"])
        self.assertTrue(equivalent_expressions("2*t+1", "1+2t", {"variable": "t"})["ok"])
        self.assertFalse(equivalent_expressions("x^2", "not valid (((")["ok"])
        self.assertTrue(equivalent_expressions("1/(x-1)", "1/(x-1)")["ok"])

    def test_domain_invalid_samples_are_skipped(self):
        self.assertTrue(equivalent_expressions("ln(x)", "ln(x)")["ok"])
        self.assertFalse(equivalent_expressions("ln(x)", "ln(x)+1")["ok"])
        self.assertTrue(equivalent_expressions("sqrt(x)", "x^(1/2)")["ok"])


if __name__ == "__main__":
    unittest.main()
