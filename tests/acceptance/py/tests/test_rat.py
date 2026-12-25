import math
import unittest
from fractions import Fraction

from formularly_acceptance.rat import (
    LiteralError, normalize_unicode_math, parse_number_literal, parse_complex_literal,
    format_complex, canonical_text, is_scientific_text, is_engineering_text,
    count_significant_digits, parse_scientific_text,
)


class RationalParsingTests(unittest.TestCase):
    def test_number_literals(self):
        cases = [
            ("42", "42"), ("-17", "-17"), ("+9", "9"), ("1/2", "1/2"), ("-6/8", "-3/4"),
            ("0.125", "1/8"), (".5", "1/2"), ("5.", "5"), ("1.25e2", "125"), ("1.2e-3", "3/2500"),
            ("1.235×10^4", "12350"), ("10^3", "1000"), ("10^-3", "1/1000"), ("−3/4", "-3/4"),
            ("  7 / 8  ", "7/8"), ("0.000", "0"), ("000123", "123"), ("1e+2", "100"),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(str(parse_number_literal(text)), expected)

    def test_invalid_number_literals(self):
        for bad in ["", "   ", "abc", "1/0", "1..2", "1e", "e3", "1/2/3", "1,000", "Infinity", "NaN", "2x"]:
            with self.subTest(bad=bad):
                with self.assertRaises(LiteralError):
                    parse_number_literal(bad)
        with self.assertRaises(LiteralError):
            parse_number_literal(float("nan"))
        with self.assertRaises(LiteralError):
            parse_number_literal(float("inf"))
        with self.assertRaises(LiteralError):
            parse_number_literal({})

    def test_exact_arithmetic(self):
        self.assertEqual(parse_number_literal("0.1") + parse_number_literal("0.2"), Fraction(3, 10))
        self.assertEqual(parse_number_literal("1/3") + parse_number_literal("1/6"), Fraction(1, 2))
        self.assertEqual(parse_number_literal("2") ** 10, Fraction(1024))
        self.assertEqual(parse_number_literal("2") ** -3, Fraction(1, 8))
        self.assertEqual(parse_number_literal("1/2"), parse_number_literal("0.5"))
        self.assertLess(parse_number_literal("1/3"), parse_number_literal("0.34"))

    def test_complex_literals(self):
        cases = [
            ("5+5i", "5", "5"), ("5-5i", "5", "-5"), ("2i", "0", "2"), ("-i", "0", "-1"),
            ("i", "0", "1"), ("+i", "0", "1"), ("-1-i", "-1", "-1"), ("1/2-1/2i", "1/2", "-1/2"),
            ("3/4+5/6i", "3/4", "5/6"), ("1e-3-2e-4i", "1/1000", "-1/5000"), ("5+5*i", "5", "5"),
            ("5+5j", "5", "5"), ("−2+i", "-2", "1"), ("3", "3", "0"), ("0.5i", "0", "1/2"),
        ]
        for text, re_part, im_part in cases:
            with self.subTest(text=text):
                re_value, im_value = parse_complex_literal(text)
                self.assertEqual(str(re_value), re_part)
                self.assertEqual(str(im_value), im_part)
        for bad in ["i+i", "2i+1", "1+", "1/0i", ""]:
            with self.subTest(bad=bad):
                with self.assertRaises(LiteralError):
                    parse_complex_literal(bad)

    def test_format_complex(self):
        self.assertEqual(format_complex(Fraction(5), Fraction(5)), "5+5i")
        self.assertEqual(format_complex(Fraction(0), Fraction(2)), "2i")
        self.assertEqual(format_complex(Fraction(0), Fraction(-1)), "-i")
        self.assertEqual(format_complex(Fraction(3), Fraction(-4)), "3-4i")
        self.assertEqual(format_complex(Fraction(1, 2), Fraction(-1, 2)), "1/2-1/2i")
        self.assertEqual(format_complex(Fraction(7), Fraction(0)), "7")

    def test_formatting_helpers(self):
        self.assertEqual(parse_scientific_text("1.235e4"), {"mantissa": "1.235", "exponent": 4})
        self.assertEqual(parse_scientific_text("1.235×10^4"), {"mantissa": "1.235", "exponent": 4})
        self.assertIsNone(parse_scientific_text("12.35"))
        self.assertTrue(is_scientific_text("1.235e4"))
        self.assertFalse(is_scientific_text("12.35e3"))
        self.assertTrue(is_engineering_text("12.35e3"))
        self.assertFalse(is_engineering_text("1.235e4"))
        self.assertTrue(is_engineering_text("123e-6"))
        self.assertFalse(is_engineering_text("1234e-6"))
        self.assertEqual(count_significant_digits("0.333333"), 6)
        self.assertEqual(count_significant_digits("1.235e4"), 4)
        self.assertEqual(count_significant_digits("12.50"), 4)
        self.assertEqual(count_significant_digits("-0.000123"), 3)

    def test_canonical_text(self):
        self.assertEqual(canonical_text(" 5 + 5 i "), "5+5i")
        self.assertEqual(canonical_text("2 × 3 − 1"), "2*3-1")
        self.assertEqual(canonical_text("6 ÷ 2"), "6/2")
        self.assertEqual(canonical_text("a ** b"), "a^b")
        self.assertEqual(canonical_text("2·π"), "2*pi")
        self.assertEqual(normalize_unicode_math("−3 × 4"), "-3 * 4")


if __name__ == "__main__":
    unittest.main()
