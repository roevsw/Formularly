"""Tests for natural-language phrasing and dimensional equation checks."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from equation_editor import nlp, tools, units

FIXTURE = Path(__file__).resolve().parent / 'fixtures' / 'unit-check-cases.json'


class TestNaturalLanguagePhrasing(unittest.TestCase):
    CASES = [
        ('what is the value of 2 x plus 3', 'generic', '2x + 3'),
        ('the sum from i equals 1 to n of i squared', 'sum', r'\sum_{i=1}^{n} i^2'),
        ('sum of k squared from k equals 1 to n', 'sum', r'\sum_{k=1}^{n} k^2'),
        ('the product of x plus 1 and x minus 1', 'product', r'(x + 1) \cdot (x - 1)'),
        ('the product from k equals 1 to n of k plus 1', 'product', r'\prod_{k=1}^{n} k + 1'),
        ('the difference between x squared and 4', 'difference', 'x^2 - 4'),
        ('the quotient of x cubed and 3', 'quotient', r'\frac{x^3}{3}'),
        ('the ratio of 3 to 4', 'ratio', r'\frac{3}{4}'),
        ('sin squared of x plus cos squared of x equals one', 'generic', r'\sin^2(x) + \cos^2(x) = 1'),
        ('e to the power of x', 'generic', 'e^x'),
        ('x to the power of negative two', 'generic', 'x^{-2}'),
        ('x to the fourth power', 'generic', 'x^4'),
        ('two thirds plus one half', 'generic', r'\frac{2}{3} + \frac{1}{2}'),
        ('one and a half plus a quarter', 'generic', r'\frac{3}{2} + \frac{1}{4}'),
        ('a half plus a third', 'generic', r'\frac{1}{2} + \frac{1}{3}'),
        ('one half times x', 'generic', r'\frac{1}{2} \times x'),
        ('three quarters of x', 'generic', r'\frac{3}{4} x'),
        ('half of x', 'generic', r'\frac{1}{2} x'),
        ('one hundred twenty five plus two thousand twenty four', 'generic', '125 + 2024'),
        ('the log base 2 of 8', 'logarithm', r'\log_{2}\left(8\right)'),
        ('log base 10 of x', 'logarithm', r'\log_{10}\left(x\right)'),
        ('x choose 2', 'binomial', r'\binom{x}{2}'),
        ('the square of x plus 1', 'power', r'\left(x + 1\right)^2'),
        ('the cube of x minus 1', 'power', r'\left(x - 1\right)^3'),
        ('the fourth root of sixteen', 'root', r'\sqrt[4]{16}'),
        ('square root of x squared plus 1', 'root', r'\sqrt{x^2 + 1}'),
        ('the reciprocal of x', 'reciprocal', r'\frac{1}{x}'),
        ('x plus y all over 2', 'fraction', r'\frac{x + y}{2}'),
        ('fraction x squared plus one over two x minus three', 'fraction', r'\frac{x^2 + 1}{2 x - 3}'),
        ('the absolute value of x minus 1', 'absolute', r'\left|x - 1\right|'),
        ('what is 20 percent of 50', 'percent', r'\frac{20}{100} \cdot 50'),
        ('integral of sin x dx from 0 to pi', 'integral', r'\int_{0}^{\pi} \sin(x)\, dx'),
        ('the integral from 0 to 1 of x squared d x', 'integral', r'\int_{0}^{1} x^2\, dx'),
        ('the integral of x squared from zero to one', 'integral', r'\int_{0}^{1} x^2\, dx'),
        ('find the integral of x squared with respect to x', 'indefinite_integral', r'\int x^2\, dx'),
        ('derivative of sin x with respect to x', 'derivative', r'\frac{d}{dx}\left(\sin(x)\right)'),
        ('the partial derivative of x squared y with respect to x', 'derivative', r'\frac{\partial}{\partial x}\left(x^2 y\right)'),
        ('please calculate the derivative of sin of two x with respect to x', 'derivative', r'\frac{d}{dx}\left(\sin(2 x)\right)'),
        ('limit of sin x over x as x approaches 0', 'limit', r'\lim_{x \to 0} \sin(x) / x'),
        ('limit as x tends to infinity of 1 over x', 'limit', r'\lim_{x \to \infty} 1 / x'),
        ('the limit as x approaches 0 of sin x over x', 'limit', r'\lim_{x \to 0} \sin(x) / x'),
        ('sine of two x', 'generic', r'\sin(2 x)'),
        ('cos squared theta', 'generic', r'\cos^2 \theta'),
        ('x squared is at least 4', 'generic', r'x^2 \ge 4'),
        ('x is not equal to 0', 'generic', r'x \ne 0'),
        ('x is approximately equal to 3', 'generic', r'x \approx 3'),
        ('twice x plus three', 'generic', '2 x + 3'),
        ('solve two x plus three equals seven for x', 'generic', '2 x + 3 = 7'),
        ('sum of i squared from 1 to n', 'sum', r'\sum_{i=1}^{n} i^2'),
        ('product of k from 1 to n', 'product', r'\prod_{k=1}^{n} k'),
        ('integral from 0 to 1 x squared dx', 'integral', r'\int_{0}^{1} x^2\, dx'),
        ('second derivative of x cubed', 'derivative', r'\frac{d^2}{dx^2}\left(x^3\right)'),
        ('derivative of x squared', 'derivative', r'\frac{d}{dx}\left(x^2\right)'),
        ('derivative with respect to x of sin x', 'derivative', r'\frac{d}{dx}\left(\sin(x)\right)'),
        ('d/dx of x squared', 'derivative', r'\frac{d}{dx}\left(x^2\right)'),
        ('d^2/dx^2 of x cubed', 'derivative', r'\frac{d^2}{dx^2}\left(x^3\right)'),
        ('nth root of x', 'root', r'\sqrt[n]{x}'),
        ('factorial of n', 'factorial', r'\left(n\right)!'),
        ('n factorial', 'factorial', r'\left(n\right)!'),
        ('inverse sine of x', 'generic', r'\arcsin(x)'),
        ('natural log of x', 'generic', r'\ln(x)'),
        ('log of x', 'generic', r'\log(x)'),
        ('limit x approaches 0 of sin x over x', 'limit', r'\lim_{x \to 0} \sin(x) / x'),
]

    def test_phrasings(self):
        for text, pattern, expected in self.CASES:
            with self.subTest(text=text):
                result = nlp.natural_language_to_latex(text)
                self.assertTrue(result['ok'], text)
                self.assertEqual(result['pattern'], pattern, text)
                self.assertEqual(result['latex'], expected, text)

    def test_power_after_exponent_belongs_to_exponent(self):
        cases = {
            'e to the minus x squared': 'e^{-x^2}',
            'e to the x squared': 'e^{x^2}',
            'e to the minus x cubed': 'e^{-x^3}',
            'e to the minus x': 'e^{-x}',
            'x squared plus y squared': 'x^2 + y^2',
            'integral of e to the minus x squared from minus infinity to infinity':
                r'\int_{- \infty}^{\infty} e^{-x^2}\, dx',
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(nlp.natural_language_to_latex(text)['latex'], expected)

    def test_empty_and_description(self):
        empty = nlp.natural_language_to_latex('   ')
        self.assertFalse(empty['ok'])
        self.assertTrue(empty['error'])
        described = nlp.latex_to_natural_language(r'\int_0^1 x^2 \, dx')
        self.assertTrue(described['ok'])
        self.assertIn('integral', described['natural_language'].lower())

    def test_tool_wrapper(self):
        result = tools.invoke_tool('natural_language_to_equation', {'text': 'the log base 2 of 8'})
        self.assertTrue(result['ok'])
        self.assertEqual(result['pattern'], 'logarithm')
        self.assertIn(r'\log_{2}', result['result_latex'])


class TestUnitChecking(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(FIXTURE, encoding='utf-8') as handle:
            cls.cases = json.load(handle)

    def test_shared_cases(self):
        for case in self.cases:
            with self.subTest(equation=case['equation']):
                result = units.check_units(case['equation'])
                self.assertTrue(result['ok'])
                for key in ('has_units', 'consistent', 'verdict', 'verified'):
                    self.assertEqual(result[key], case[key], key)
                self.assertEqual(result['units'], case['units'])
                if case.get('diagnostic_code'):
                    codes = [diag['code'] for diag in result['diagnostics']]
                    self.assertIn(case['diagnostic_code'], codes)
                self.assertTrue(result['summary'])
                self.assertIsInstance(result['steps'], list)

    def test_relation_details(self):
        result = units.check_units('10 m / 2 s = 5 m/s')
        self.assertEqual(len(result['relations']), 1)
        relation = result['relations'][0]
        self.assertTrue(relation['consistent'])
        self.assertTrue(relation['value_ok'])
        self.assertEqual(relation['left_label'], 'length · time^-1')
        self.assertEqual(relation['right_label'], 'length · time^-1')
        self.assertEqual(relation['left'], '10 m / 2 s')
        self.assertEqual(relation['right'], '5 m/s')

    def test_errors(self):
        with self.assertRaises(units.UnitError) as ctx:
            units.check_units('5 m + = 2 m')
        self.assertEqual(ctx.exception.code, 'CHECK_SYNTAX')
        with self.assertRaises(units.UnitError) as ctx:
            units.check_units('')
        self.assertEqual(ctx.exception.code, 'QUANTITY_SYNTAX')
        with self.assertRaises(units.UnitError):
            units.check_units_tool({})
        result = units.check_units_tool({'latex': '1 m = 100 cm'})
        self.assertEqual(result['tool'], 'check_units')
        self.assertEqual(result['verdict'], 'true')


class TestCheckEquationUnits(unittest.TestCase):
    def test_check_equation_uses_units(self):
        good = tools.invoke_tool('check_equation', {'equation': '1 m = 100 cm'})
        self.assertTrue(good['ok'])
        self.assertTrue(good['is_true'])
        self.assertEqual(good['verdict'], 'true')
        self.assertTrue(good['unit_check']['has_units'])
        self.assertTrue(good['steps'])
        self.assertIn('consistent', good['summary'])

        bad = tools.invoke_tool('check_equation', {'equation': '5 m + 3 s = 8 m'})
        self.assertTrue(bad['ok'])
        self.assertFalse(bad['is_true'])
        self.assertEqual(bad['verdict'], 'false')
        self.assertFalse(bad['unit_check']['consistent'])
        self.assertTrue(bad['warnings'])

        mismatch = tools.invoke_tool('check_equation', {'equation': '1 m = 2 m'})
        self.assertFalse(mismatch['is_true'])
        self.assertEqual(mismatch['unit_check']['verdict'], 'value_mismatch')

        symbolic = tools.invoke_tool('check_equation', {'equation': '2 + 2 = 4'})
        self.assertTrue(symbolic['ok'])
        self.assertTrue(symbolic['is_true'])
        self.assertNotIn('unit_check', symbolic)


if __name__ == '__main__':
    unittest.main()
