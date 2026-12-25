"""Unit tests for the offline calculator engine (equation_editor.calculator)."""
from __future__ import annotations

import importlib.util
import json
import math
import sys
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_PATH = Path(__file__).resolve().parent / 'fixtures' / 'calculator_parity.json'


def _load_calculator():
    source = ROOT / 'equation_editor' / 'calculator.py'
    spec = importlib.util.spec_from_file_location('calculator_under_test', source)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


calc = _load_calculator()


def approx_equal(a, b, tol=1e-9):
    if isinstance(a, dict) and isinstance(b, dict) and 're' in a and 're' in b:
        return abs(float(a['re']) - float(b['re'])) <= tol and abs(float(a['im']) - float(b['im'])) <= tol
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return all(approx_equal(x, y, tol) for x, y in zip(a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) <= tol * max(1.0, abs(float(b)))
    return a == b


class CalculatorTestCase(unittest.TestCase):
    def result(self, expression, **options):
        res = calc.calculate(expression, **options)
        self.assertTrue(res.get('ok'), f'{expression!r} failed: {res.get("error")}')
        return res

    def check(self, expression, expected=None, **options):
        res = self.result(expression, **options)
        if expected is not None:
            self.assertEqual(res['result'], expected, expression)
        return res

    def assert_error(self, expression, code, **options):
        res = calc.calculate(expression, **options)
        self.assertFalse(res.get('ok'), f'{expression!r} unexpectedly succeeded: {res.get("result")}')
        self.assertEqual(res['error']['code'], code, f'{expression!r}: {res["error"]}')
        return res


class TestExactArithmetic(CalculatorTestCase):
    def test_acceptance_arithmetic(self):
        self.check('2+3×4', '14')
        self.check('2+3*4', '14')
        self.check('0.1+0.2', '0.3')
        self.check('1/3 + 1/6', '1/2')
        res = self.check('1/3 + 1/6')
        self.assertEqual(res['exact'], '1/2')
        self.assertEqual(res['decimal'], '0.5')
        self.assertEqual(res['latex'], r'\frac{1}{2}')
        self.assertEqual(res['type'], 'rational')

    def test_decimal_exactness(self):
        self.check('0.1+0.2', '0.3')
        self.check('0.3-0.1', '0.2')
        self.check('1.1*1.1', '1.21')
        self.check('0.1*3', '0.3')
        self.check('0.3/0.1', '3')
        self.assertEqual(self.result('0.1+0.2')['exact'], '3/10')

    def test_operator_precedence(self):
        self.check('2+3*4', '14')
        self.check('(2+3)*4', '20')
        self.check('10-4-3', '3')
        self.check('100/10/2', '5')
        self.check('-2^2', '-4')
        self.check('(-2)^2', '4')
        self.check('2^3^2', '512')
        self.check('2^-3', '1/8')
        self.check('2^3!', '64')
        self.check('3!^2', '36')

    def test_implicit_multiplication(self):
        self.check('2(3+4)', '14')
        self.check('(1+2)(3+4)', '21')
        self.check('(1+2)3', '9')
        self.check('2pi', '2π')
        self.check('2sqrt(9)', '6')
        self.check('2√9', '6')
        self.check('2sin(30)', '1', angle_mode='deg')

    def test_literals(self):
        self.check('1e-3', '0.001')
        self.check('1.5e3', '1500')
        self.check('1_000_000', '1000000')
        self.check('½ + ⅓', '5/6')
        self.check('2² + 3³', '31')
        self.check('10⁻³', '1/1000')

    def test_fractions_and_negative_numbers(self):
        self.check('-1/3 + 1/3', '0')
        self.check('(-3/4)*(-8/9)', '2/3')
        self.check('1/3 + 1/6 + 1/3', '5/6')
        self.check('7/2 - 5/2', '1')

    def test_powers_and_roots_exact(self):
        self.check('8^(1/3)', '2')
        self.check('27^(2/3)', '9')
        self.check('16^(3/4)', '8')
        self.check('(-8)^(1/3)', '-2')
        self.check('sqrt(144)', '12')
        self.check('sqrt(1/4)', '1/2')
        self.check('sqrt(2)^2', '2')
        self.check('sqrt(8)', '2√2')
        self.check('cbrt(27)', '3')
        self.check('root(32,5)', '2')
        self.check('0^0', '1')
        self.check('0^5', '0')

    def test_percent(self):
        self.check('50%', '0.5')
        self.check('25% * 80', '20')
        self.check('200+10%', '200.1')
        self.assertEqual(self.result('50%')['exact'], '1/2')

    def test_factorials_and_combinatorics(self):
        self.check('10!', '3628800')
        self.check('0!', '1')
        self.check('nCr(10,3)', '120')
        self.check('C(10,3)', '120')
        self.check('comb(10,3)', '120')
        self.check('nPr(5,2)', '20')
        self.check('P(5,2)', '20')
        self.check('gcd(12,18,24)', '6')
        self.check('lcm(4,6)', '12')
        self.check('mod(17,5)', '2')
        self.check('17 mod 5', '2')
        self.check('isprime(97)', '1')
        self.check('isprime(100)', '0')
        self.check('fib(10)', '55')

    def test_rounding_and_integer_helpers(self):
        self.check('round(2.5)', '3')
        self.check('round(-2.5)', '-3')
        self.check('round(3.14159, 2)', '3.14')
        self.check('round(1234, -2)', '1200')
        self.check('floor(-2.3)', '-3')
        self.check('ceil(-2.3)', '-2')
        self.check('trunc(-2.7)', '-2')
        self.check('frac(2.75)', '0.75')
        self.check('sign(-5)', '-1')
        self.check('sign(0)', '0')
        self.check('abs(-7)', '7')
        self.check('min(3,1,2)', '1')
        self.check('max([3,1,2])', '3')
        self.check('hypot(3,4)', '5')

    def test_rational_property_loop(self):
        # Deterministic rational arithmetic property check against Fraction.
        state = 123456789
        for _ in range(60):
            state = (1103515245 * state + 12345) % (2 ** 31)
            a = Fraction(state % 97 + 1, state % 13 + 1)
            state = (1103515245 * state + 12345) % (2 ** 31)
            b = Fraction(state % 89 + 1, state % 11 + 1)
            expr = f'({a.numerator}/{a.denominator}) + ({b.numerator}/{b.denominator})'
            res = self.result(expr)
            expected = a + b
            self.assertEqual(res['exact'], f'{expected.numerator}/{expected.denominator}' if expected.denominator != 1 else str(expected.numerator))
            self.assertAlmostEqual(res['value'], float(expected), places=12)


class TestParserAndInput(CalculatorTestCase):
    def test_unicode_operators(self):
        self.check('7·6', '42')
        self.check('10÷4', '5/2')
        self.check('5−9', '-4')
        self.check('π + π', '2π')
        self.check('2×3', '6')

    def test_latex_input(self):
        self.check(r'\frac{1}{3}+\frac{1}{6}', '1/2')
        self.check(r'\sqrt{16}', '4')
        self.check(r'\sqrt[3]{27}', '3')
        self.check(r'\sin(\frac{\pi}{6})', '1/2')
        self.check(r'\left|-7\right|', '7')
        self.check('50\\%', '0.5')
        res = self.result(r'\begin{pmatrix}1&2\\3&4\end{pmatrix}')
        self.assertEqual(res['value'], [[1, 2], [3, 4]])
        res = self.result(r'\begin{array}{cc}1&2\\3&4\end{array}')
        self.assertEqual(res['value'], [[1, 2], [3, 4]])
        self.check(r'x^{2}+1', '10', variables={'x': 3})

    def test_matrix_literals(self):
        self.assertEqual(self.result('[1,2;3,4]')['value'], [[1, 2], [3, 4]])
        self.assertEqual(self.result('[[1,2],[3,4]]')['value'], [[1, 2], [3, 4]])
        self.assertEqual(self.result('[1;2;3]')['value'], [[1], [2], [3]])
        self.assertFalse(calc.calculate('[]')['ok'])
        self.assert_error('[1,2;3]', 'parse_error')

    def test_absolute_value_bars(self):
        self.check('|−7|', '7')
        self.check('2|3|', '6')
        self.check('|3-7|', '4')
        session = calc.Calculator()
        session.calculate('x = -3')
        self.assertEqual(session.calculate('|x|')['result'], '3')
        self.assertEqual(session.calculate('|x+1|')['result'], '2')

    def test_whitespace_and_newlines(self):
        self.check('  2 +\n 3 * 4  ', '14')

    def test_variables_and_functions_via_options(self):
        self.check('2x + 1', '11', variables={'x': 5})
        self.check('f(3) + a', '15', variables={'a': 5}, functions={'f(x)': 'x^2+1'})
        self.check('g(f(2))', '5', functions={'f(x)': 'x^2', 'g(y)': 'y+1'})

    def test_case_insensitive_functions_and_constants(self):
        self.check('SIN(30)', '1/2', angle_mode='deg')
        self.check('PI', 'π')
        self.check('Sqrt(16)', '4')


class TestErrorReporting(CalculatorTestCase):
    def test_division_by_zero(self):
        res = self.assert_error('1/0', 'division_by_zero')
        self.assertEqual(res['position'], 1)
        self.assert_error('1/(2-2)', 'division_by_zero')
        self.assert_error('mod(5,0)', 'division_by_zero')

    def test_parse_errors_have_positions(self):
        res = self.assert_error('2 + × 3', 'parse_error')
        self.assertEqual(res['position'], 4)
        res = self.assert_error('3 + foo(', 'parse_error')
        self.assertIsNotNone(res['position'])
        res = self.assert_error('2++', 'parse_error')
        self.assertEqual(res['position'], 3)
        res = self.assert_error('(1+2', 'parse_error')
        self.assertEqual(res['position'], 0)
        res = self.assert_error('1 +', 'parse_error')
        self.assertEqual(res['position'], 3)

    def test_unknown_symbols(self):
        res = self.assert_error('2 + foo', 'unknown_variable')
        self.assertEqual(res['position'], 4)
        res = self.assert_error('foo(2)', 'unknown_function')
        self.assertEqual(res['position'], 0)
        self.assert_error('x^2', 'unknown_variable')

    def test_domain_errors(self):
        self.assert_error('ln(0)', 'domain_error')
        self.assert_error('(-1)!', 'domain_error')
        self.assert_error('nCr(5,7)', 'domain_error')
        self.assert_error('nCr(-1,0)', 'domain_error')
        self.assert_error('tan(90)', 'domain_error', angle_mode='deg')
        self.assert_error('sqrt(-4)', 'domain_error', complex_mode=False)
        self.assert_error('ln(-1)', 'domain_error', complex_mode=False)
        self.assert_error('asin(2)', 'domain_error', complex_mode=False)
        self.assert_error('atanh(2)', 'domain_error', complex_mode=False)
        self.assert_error('gamma(-1)', 'domain_error')
        self.assert_error('0^(-1)', 'division_by_zero')

    def test_argument_errors(self):
        self.assert_error('sin(1,2)', 'invalid_arguments')
        self.assert_error('round()', 'invalid_arguments')
        self.assert_error('gcd()', 'invalid_arguments')
        self.assert_error('to_base(10, 99)', 'invalid_base')
        self.assert_error('from_base("ZZ", 10)', 'invalid_arguments')
        self.assert_error('hex(1.5)', 'invalid_arguments')
        self.assert_error('1/3 + 1/6', 'invalid_arguments', angle_mode='turns')

    def test_matrix_or_unit_errors(self):
        self.assert_error('inv([[1,2],[2,4]])', 'matrix_error')
        self.assert_error('[1,2] + [1,2,3]', 'matrix_error')
        self.assert_error('det([1,2,3])', 'matrix_error')
        self.assert_error('1 km + 1 s', 'dimension_error')
        self.assert_error('60 mph to kg', 'dimension_error')
        self.assert_error('unit("nonsense_unit")', 'dimension_error')

    def test_assignment_errors(self):
        self.assert_error('x^2 = 4', 'parse_error')
        session = calc.Calculator()
        res = session.calculate('pi = 3')
        self.assertFalse(res['ok'])
        self.assertEqual(res['error']['code'], 'assignment_error')

    def test_input_limits(self):
        res = self.assert_error('1' * (calc.MAX_INPUT_CHARS + 1), 'input_too_long')
        self.assertFalse(res['ok'])
        self.assert_error('', 'invalid_arguments')
        self.assert_error('   ', 'invalid_arguments')

    def test_latex_error_position_mapping(self):
        res = self.assert_error(r'\sqrt{foo}', 'unknown_variable')
        self.assertEqual(res['position'], 6)
        res = self.assert_error(r'\frac{1}{0}', 'division_by_zero')
        self.assertEqual(res['position'], 0)


class TestElementaryFunctions(CalculatorTestCase):
    def test_acceptance_values(self):
        self.check('sin(30)', '1/2', angle_mode='deg')
        self.check('ln(e^2)', '2')
        self.check('sin(pi/6)', '1/2')
        self.check('ln(e^(1/2))', '1/2')

    def test_trig_exact_degree_table(self):
        expected = {
            0: ('0', '1'), 30: ('1/2', '√3/2'), 45: ('√2/2', '√2/2'),
            60: ('√3/2', '1/2'), 90: ('1', '0'), 120: ('√3/2', '-1/2'),
            135: ('√2/2', '-√2/2'), 150: ('1/2', '-√3/2'), 180: ('0', '-1'),
            270: ('-1', '0'), 360: ('0', '1'),
        }
        for deg, (s, c) in expected.items():
            self.check(f'sin({deg})', s, angle_mode='deg')
            self.check(f'cos({deg})', c, angle_mode='deg')
        self.check('tan(45)', '1', angle_mode='deg')
        self.check('tan(135)', '-1', angle_mode='deg')
        self.check('sin(15)', '-√2/4 + √6/4', angle_mode='deg')
        self.check('sin(-30)', '-1/2', angle_mode='deg')

    def test_trig_exact_radian_multiples(self):
        self.check('sin(pi)', '0')
        self.check('cos(pi)', '-1')
        self.check('sin(pi/2)', '1')
        self.check('cos(3*pi/2)', '0')
        self.check('sin(pi/4)', '√2/2')
        self.check('tan(pi/4)', '1')

    def test_trig_gradians(self):
        self.check('sin(100)', '1', angle_mode='grad')
        self.check('cos(200)', '-1', angle_mode='grad')
        self.check('asin(0.5)', '100/3', angle_mode='grad')
        self.check('atan(1)', '50', angle_mode='grad')

    def test_inverse_trig_exact(self):
        self.check('asin(1/2)', '30', angle_mode='deg')
        self.check('asin(1/2)', 'π/6')
        self.check('acos(1/2)', '60', angle_mode='deg')
        self.check('acos(0)', 'π/2')
        self.check('atan(1)', '45', angle_mode='deg')
        self.check('atan(sqrt(3))', '60', angle_mode='deg')
        self.check('atan2(1,1)', '45', angle_mode='deg')
        self.check('atan2(1,-1)', '135', angle_mode='deg')
        self.check('atan2(-1,-1)', '-135', angle_mode='deg')

    def test_reciprocal_trig(self):
        self.check('sec(0)', '1', angle_mode='deg')
        self.check('csc(90)', '1', angle_mode='deg')
        self.check('cot(45)', '1', angle_mode='deg')
        self.assertAlmostEqual(self.result('sec(60)', angle_mode='deg')['value'], 2.0, places=12)

    def test_trig_identity_numeric(self):
        for deg in (-135, -20, 0, 17, 45, 89, 123, 200, 359):
            s = self.result(f'sin({deg})', angle_mode='deg')['value']
            c = self.result(f'cos({deg})', angle_mode='deg')['value']
            self.assertAlmostEqual(s * s + c * c, 1.0, places=12)

    def test_hyperbolic(self):
        self.check('sinh(0)', '0')
        self.check('cosh(0)', '1')
        self.check('tanh(0)', '0')
        self.check('asinh(0)', '0')
        self.check('acosh(1)', '0')
        self.check('atanh(0)', '0')
        self.assertAlmostEqual(self.result('sinh(1)')['value'], math.sinh(1), places=12)
        self.assertAlmostEqual(self.result('tanh(1)')['value'], math.tanh(1), places=12)
        self.assertAlmostEqual(self.result('acosh(2)')['value'], math.acosh(2), places=12)

    def test_logs_and_exponentials(self):
        self.check('log(100)', '2')
        self.check('log(8,2)', '3')
        self.check('log2(16)', '4')
        self.check('log10(1000)', '3')
        self.check('ln(1)', '0')
        self.check('exp(0)', '1')
        self.check('exp(2)', 'e^2')
        self.check('exp(ln(5))', '5')
        self.check('ln(exp(5))', '5')
        self.assertAlmostEqual(self.result('exp(1)')['value'], math.e, places=12)
        self.assertAlmostEqual(self.result('log(50)')['value'], math.log10(50), places=12)

    def test_angle_converters(self):
        self.check('degrees(pi)', '180')
        self.check('radians(180)', 'π')
        self.check('gradians(pi)', '200')
        res = self.result('30°', angle_mode='rad')
        self.assertEqual(res['exact'], 'π/6')
        self.check('30°', '30', angle_mode='deg')
        self.check('30°', '100/3', angle_mode='grad')

    def test_gamma_and_helpers(self):
        self.assertAlmostEqual(self.result('gamma(0.5)')['value'], math.sqrt(math.pi), places=12)
        self.assertAlmostEqual(self.result('lgamma(5)')['value'], math.log(24.0), places=12)


class TestComplexNumbers(CalculatorTestCase):
    def test_acceptance_complex(self):
        res = self.check('(1+2i)(3−i)', '5+5i')
        self.assertEqual(res['type'], 'complex')
        self.assertEqual(res['value'], {'re': 5.0, 'im': 5.0})
        res = self.check('√(−4)', '2i')
        self.assertEqual(res['value'], {'re': 0.0, 'im': 2.0})

    def test_basic_complex_arithmetic(self):
        self.check('i^2', '-1')
        self.check('i^4', '1')
        self.check('1/i', '-i')
        self.check('(1+i)^2', '2i')
        self.check('(1+i)*(1-i)', '2')
        self.check('(3+4i)+(2-5i)', '5-i')
        self.check('(3+4i)/(1+2i)', '11/5-(2/5)i')
        self.check('1/(2+3i)', '2/13-(3/13)i')
        self.check('conj(3+4i)', '3-4i')
        self.check('re(3+4i)', '3')
        self.check('im(3+4i)', '4')

    def test_complex_functions(self):
        self.check('sqrt(3+4i)', '2+i')
        self.check('sqrt(-9)', '3i')
        self.check('abs(3+4i)', '5')
        self.check('abs(1+i)', '√2')
        self.check('abs(i*pi)', 'π')
        self.check('arg(1+i)', '45', angle_mode='deg')
        self.check('ln(-1)', 'πi')
        self.check('ln(i)', '(π/2)i')
        self.check('e^(i*pi)', '-1')
        self.check('exp(i*pi/2)', 'i')
        self.check('cis(60)', '1/2+(√3/2)i', angle_mode='deg')
        self.check('rect(5, 90)', '5i', angle_mode='deg')
        res = self.result('polar(3+4i)', angle_mode='deg')
        self.assertEqual(res['value'][0][0], 5.0)
        self.assertAlmostEqual(res['value'][0][1], 53.13010235415598, places=10)

    def test_complex_numeric_functions(self):
        res = self.result('sqrt(i)')
        self.assertAlmostEqual(res['value']['re'], math.sqrt(0.5), places=12)
        self.assertAlmostEqual(res['value']['im'], math.sqrt(0.5), places=12)
        res = self.result('sin(1+i)')
        self.assertAlmostEqual(res['value']['re'], math.sin(1) * math.cosh(1), places=12)
        self.assertAlmostEqual(res['value']['im'], math.cos(1) * math.sinh(1), places=12)
        res = self.result('exp(1+i)')
        self.assertAlmostEqual(res['value']['re'], math.e * math.cos(1), places=12)
        self.assertAlmostEqual(res['value']['im'], math.e * math.sin(1), places=12)

    def test_complex_mode_disabled(self):
        self.assert_error('sqrt(-4)', 'domain_error', complex_mode=False)
        self.assert_error('i', 'complex_disabled', complex_mode=False)
        self.check('(-8)^(1/3)', '-2', complex_mode=False)

    def test_complex_formats(self):
        res = self.result('3+4i', complex_format='polar', angle_mode='deg')
        self.assertEqual(res['result'], '5∠53.1301023542°')
        self.assertIn(r'\angle', res['latex'])
        res = self.result('1/(1+i)')
        self.assertEqual(res['result'], '1/2-(1/2)i')


class TestBasesAndBitwise(CalculatorTestCase):
    def test_base_literals(self):
        self.check('0xFF', '255')
        self.check('0b1010', '10')
        self.check('0o17', '15')
        self.check('0b1010 + 0o17 + 0x10', '41')
        self.check('0x1.8', '1.5')

    def test_base_conversions(self):
        self.check('0xFF to decimal', '255')
        self.check('255 to hex', '0xFF')
        self.check('255 to binary', '0b11111111')
        self.check('255 to octal', '0o377')
        self.check('hex(255)', '0xFF')
        self.check('bin(10)', '0b1010')
        self.check('oct(8)', '0o10')
        self.check('to_base(255, 16)', 'FF')
        self.check('to_base(10.75, 2, 4)', '1010.11')
        self.check("from_base('FF', 16)", '255')
        self.check("from_base('1010', 2)", '10')
        self.check("dec('FF', 16)", '255')
        self.check("dec('0xFF')", '255')
        self.check('255', 'FF', base=16)
        self.check('255', '0xFF', base=16, base_prefix=True)

    def test_bitwise_operations(self):
        self.check('12 & 10', '8')
        self.check('~5', '-6')
        self.check('1 << 4', '16')
        self.check('32 >> 2', '8')
        self.check('bitand(12,10)', '8')
        self.check('bitor(12,10)', '14')
        self.check('bitxor(12,10)', '6')
        self.check('bitnot(0)', '-1')
        self.check('shl(3,4)', '48')
        self.check('shr(48,4)', '3')

    def test_bitwise_errors(self):
        self.assert_error('bitand(1.5, 2)', 'invalid_arguments')
        self.assert_error('1 << -1', 'invalid_arguments')
        self.assert_error('to_base(10, 99)', 'invalid_base')


class TestUnitsAndQuantities(CalculatorTestCase):
    def test_unit_queries(self):
        cases = [
            ('10 km to miles', 6.213711922373339),
            ('3 ft in m', 0.9144),
            ('1 in to cm', 2.54),
            ('60 mph to m/s', 26.8224),
            ('1 kWh -> J', 3600000.0),
            ('1 GiB to MB', 1073.741824),
            ('1 day to s', 86400.0),
            ('5 kg m/s^2 to N', 5.0),
            ('1 eV to J', 1.602176634e-19),
        ]
        for query, expected in cases:
            res = self.result(query)
            self.assertAlmostEqual(res['value'], expected, places=9, msg=query)

    def test_temperatures(self):
        self.assertAlmostEqual(self.result('convert(100, "°C", "K")')['value'], 373.15, places=9)
        self.assertAlmostEqual(self.result('convert(32, "°F", "°C")')['value'], 0.0, places=9)
        self.assertAlmostEqual(self.result('convert(0, "°C", "°F")')['value'], 32.0, places=9)
        self.assertAlmostEqual(self.result('-40 °C to °F')['value'], -40.0, places=9)
        self.assertAlmostEqual(self.result('100 °C in °F')['value'], 212.0, places=9)

    def test_quantity_arithmetic(self):
        res = self.result("5*unit('km') + 500*unit('m')")
        self.assertEqual(res['result'], '5.5 km')
        self.assertEqual(res['unit'], 'km')
        self.assertEqual(res['type'], 'quantity')
        self.check('1 km + 1 m', '1.001 km')
        self.check('2.5 km - 500 m', '2 km')
        self.check('5 in + 2 in', '7 in')
        self.check('2 min + 30 s', '2.5 min')
        self.assertAlmostEqual(self.result("to_unit(5*unit('km')/unit('h'), 'm/s')")['value'], 1.3888888888888888, places=9)
        self.assertAlmostEqual(self.result("to_unit(100*unit('°C'), '°F')")['value'], 212.0, places=9)

    def test_unit_dimension_errors(self):
        self.assert_error('1 km + 1 s', 'dimension_error')
        self.assert_error('60 mph to kg', 'dimension_error')
        self.assert_error('unit("km") * unit("°C")', 'dimension_error')
        self.assert_error('unit("not_a_unit")', 'dimension_error')

    def test_extended_unit_registry(self):
        self.assertAlmostEqual(self.result('1 ppb to ppm')['value'], 0.001, places=12)
        self.assertAlmostEqual(self.result('1 Gy to J/kg')['value'], 1.0, places=12)
        self.assertAlmostEqual(self.result('1 month to days')['value'], 30.4375, places=9)
        self.assertAlmostEqual(self.result('10 Δ°C to Δ°F')['value'], 18.0, places=9)
        self.assertAlmostEqual(self.result('1 M to mol/L')['value'], 1.0, places=12)
        self.assertAlmostEqual(self.result('1 lux to lm/m^2')['value'], 1.0, places=12)

    def test_unit_roundtrip(self):
        for value, src, dst in [(5.0, 'km', 'miles'), (72.0, '°F', '°C'), (2.5, 'kWh', 'J'), (90.0, 'deg', 'rad')]:
            there = self.result(f'convert({value}, "{src}", "{dst}")')['value']
            back = self.result(f'convert({there}, "{dst}", "{src}")')['value']
            self.assertAlmostEqual(back, value, places=9)


class TestMatricesAndVectors(CalculatorTestCase):
    def test_matrix_arithmetic(self):
        self.assertEqual(self.result('[1,2;3,4] * [5,6;7,8]')['value'], [[19, 22], [43, 50]])
        self.assertEqual(self.result('[1,2;3,4] + [1,1;1,1]')['value'], [[2, 3], [4, 5]])
        self.assertEqual(self.result('[1,2;3,4] - [1,1;1,1]')['value'], [[0, 1], [2, 3]])
        self.assertEqual(self.result('2 * [1,2;3,4]')['value'], [[2, 4], [6, 8]])

    def test_determinant_inverse_adjugate(self):
        self.check('det([1,2;3,4])', '-2')
        self.assertEqual(self.result('det([2,0,1;1,3,2;1,1,3])')['result'], '12')
        res = self.result('inv([1,2;3,4])')
        self.assertEqual(res['result'], '[[-2, 1], [3/2, -1/2]]')
        self.assertEqual(self.result('det(inv([1,2;3,4]))')['result'], '-1/2')
        self.assertEqual(self.result('adj([1,2;3,4])')['value'], [[4, -2], [-3, 1]])

    def test_transpose_trace_rank_rref(self):
        self.assertEqual(self.result('transpose([1,2;3,4])')['result'], '[[1, 3], [2, 4]]')
        self.check('trace([1,2;3,4])', '5')
        self.check('rank([1,2,3;2,4,6])', '1')
        self.assertEqual(self.result('rref([1,2,3;4,5,6;7,8,9])')['result'], '[[1, 0, -1], [0, 1, 2], [0, 0, 0]]')

    def test_linear_systems(self):
        self.assertEqual(self.result('solve([[2,1],[1,-1]],[5,1])')['result'], '[[2], [1]]')
        self.assertEqual(self.result('solve([[1,1],[1,-1]],[3,1])')['result'], '[[2], [1]]')
        self.assertEqual(self.result('solve([[2,1],[1,-1]],[5,1])')['value'], [[2], [1]])
        self.assert_error('solve([[1,2],[2,4]],[1,2])', 'matrix_error')
        self.assert_error('solve([[1,1],[1,1]],[1,2])', 'matrix_error')

    def test_matrix_power_and_constructors(self):
        self.assertEqual(self.result('matpow([1,1;0,1],3)')['result'], '[[1, 3], [0, 1]]')
        self.assertEqual(self.result('[1,1;0,1]^3')['result'], '[[1, 3], [0, 1]]')
        self.assertEqual(self.result('identity(2)')['result'], '[[1, 0], [0, 1]]')
        self.assertEqual(self.result('zeros(2,3)')['value'], [[0, 0, 0], [0, 0, 0]])
        self.assertEqual(self.result('ones(2)')['value'], [[1, 1], [1, 1]])
        self.assertEqual(self.result('diag([1,2,3])')['value'], [[1, 0, 0], [0, 2, 0], [0, 0, 3]])

    def test_vectors(self):
        self.check('dot([1,2,3],[4,5,6])', '32')
        self.assertEqual(self.result('cross([1,0,0],[0,1,0])')['result'], '[[0, 0, 1]]')
        self.check('norm([3,4])', '5')
        self.check('norm([1,1])', '√2')


class TestStatisticsAndRegression(CalculatorTestCase):
    def test_descriptive_statistics(self):
        self.check('mean([1,2,3,4])', '5/2')
        self.check('mean(1,2,3,4)', '5/2')
        self.check('median([3,1,2])', '2')
        self.check('median([1,2,3,4])', '5/2')
        self.check('mode([1,2,2,3])', '2')
        self.assertEqual(self.result('mode([1,1,2,2])')['value'], [[1, 2]])
        self.check('var([1,2,3,4])', '5/3')
        self.check('varp([1,2,3,4])', '5/4')
        self.assertAlmostEqual(self.result('stdev([1,2,3,4])')['value'], math.sqrt(5 / 3), places=12)
        self.assertAlmostEqual(self.result('stdevp([1,2,3,4])')['value'], math.sqrt(5 / 4), places=12)
        self.check('stdevp([2,4,4,4,5,5,7,9])', '2')
        self.check('percentile([1,2,3,4], 25)', '7/4')
        self.check('quantile([1,2,3,4], 0.5)', '2.5')
        self.assertEqual(self.result('quartiles([1,2,3,4])')['value'], [[1.75, 2.5, 3.25]])
        self.check('sum([1,2,3]) + prod([1,2,3,4]) + range([2,9,4]) + count([4,5,6])', '40')
        self.check('sumsq([1,2,3])', '14')

    def test_covariance_and_correlation(self):
        self.check('cov([1,2,3],[2,4,6])', '2')
        self.check('covp([1,2,3],[2,4,6])', '4/3')
        self.check('corr([1,2,3],[2,4,6])', '1')
        self.check('corr([1,2,3],[6,4,2])', '-1')
        res = self.result('corr([1,2,3],[1,2,4])')
        self.assertEqual(res['exact'], '3√21/14')
        self.assertAlmostEqual(res['value'], 0.9819805060619657, places=12)
        self.assert_error('corr([1,1,1],[1,2,3])', 'domain_error')

    def test_linear_regression(self):
        self.check('linreg([1,2,3],[3,5,7])', '[[2, 1]]')
        res = self.check('linreg([1,2,3,4],[2,4,5,4])', '[[7/10, 2]]')
        self.assertEqual(res['exact'], '[[7/10, 2]]')
        self.assert_error('linreg([1,1,1],[1,2,3])', 'domain_error')

    def test_other_regressions(self):
        self.assertEqual(self.result('quadreg([0,1,2,3],[1,3,7,13])')['result'], '[[1, 1, 1]]')
        res = self.result('powreg([1,2,4],[2,8,32])')
        self.assertAlmostEqual(res['value'][0][0], 2.0, places=8)
        self.assertAlmostEqual(res['value'][0][1], 2.0, places=8)
        res = self.result('expreg([0,1,2],[1,2.718281828459045,7.38905609893065])')
        self.assertAlmostEqual(res['value'][0][0], 1.0, places=6)
        self.assertAlmostEqual(res['value'][0][1], 1.0, places=6)
        res = self.result('logreg([1,2.718281828459045],[1,2])')
        self.assertAlmostEqual(res['value'][0][0], 1.0, places=6)
        self.assertAlmostEqual(res['value'][0][1], 1.0, places=6)
        self.assert_error('powreg([-1,2],[1,2])', 'domain_error')

    def test_regression_report(self):
        report = calc.regression_report('linear', [1, 2, 3, 4], [2, 4, 5, 4])
        self.assertTrue(report['ok'])
        self.assertAlmostEqual(report['slope'], 0.7, places=12)
        self.assertAlmostEqual(report['intercept'], 2.0, places=12)
        self.assertAlmostEqual(report['r'], 0.7181848464596078, places=10)
        self.assertAlmostEqual(report['r2'], report['r'] ** 2, places=12)
        self.assertEqual(len(report['residuals']), 4)
        report = calc.regression_report('quadratic', [0, 1, 2, 3], [1, 3, 7, 13])
        self.assertTrue(report['ok'])
        self.assertAlmostEqual(report['coefficients']['a'], 1.0, places=9)
        self.assertAlmostEqual(report['sse'], 0.0, places=9)
        self.assertTrue(calc.regression_report('bogus', [1, 2], [3, 4])['ok'] is False)


class TestDistributions(CalculatorTestCase):
    def test_normal(self):
        self.check('normcdf(0)', '0.5')
        self.assertAlmostEqual(self.result('normcdf(1.96)')['value'], 0.9750021048517795, places=12)
        self.assertAlmostEqual(self.result('normalcdf(-1, 1)')['value'], 0.6826894921370859, places=12)
        self.assertAlmostEqual(self.result('normcdf(1, 0, 2)')['value'], 0.6914624612740131, places=12)
        self.assertAlmostEqual(self.result('normpdf(0)')['value'], 1 / math.sqrt(2 * math.pi), places=12)
        self.assertAlmostEqual(self.result('norminv(0.975)')['value'], 1.9599639845400536, places=9)
        self.assertAlmostEqual(self.result('normsf(1.96)')['value'], 1 - 0.9750021048517795, places=12)
        self.assert_error('norminv(0)', 'domain_error')
        self.assert_error('norminv(1)', 'domain_error')
        self.assert_error('normcdf(1, 0, 0)', 'domain_error')

    def test_binomial(self):
        self.assertAlmostEqual(self.result('binompdf(3,10,0.5)')['value'], 0.1171875, places=12)
        self.assertAlmostEqual(self.result('binomcdf(3,10,0.5)')['value'], 0.171875, places=10)
        self.assertAlmostEqual(self.result('binomialpdf(0,5,0.2)')['value'], 0.8 ** 5, places=12)
        self.assertEqual(self.result('binompdf(11,10,0.5)')['value'], 0.0)
        self.assertEqual(self.result('binomcdf(-1,10,0.5)')['value'], 0.0)
        self.assertEqual(self.result('binomcdf(10,10,0.5)')['value'], 1.0)
        self.assert_error('binompdf(1,10,1.5)', 'domain_error')

    def test_poisson_geometric_hypergeometric(self):
        self.assertAlmostEqual(self.result('poissonpdf(2,3)')['value'], 0.22404180765538775, places=12)
        self.assertAlmostEqual(self.result('poissoncdf(2,3)')['value'], 0.42319008112684364, places=10)
        self.assertAlmostEqual(self.result('geompmf(3,0.5)')['value'], 0.125, places=12)
        self.assertAlmostEqual(self.result('geomcdf(3,0.5)')['value'], 0.875, places=12)
        self.assertAlmostEqual(self.result('hypergeompmf(2,10,3,4)')['value'], 0.3, places=12)
        self.assertAlmostEqual(self.result('hypergeomcdf(2,10,3,4)')['value'], 0.9666666666666667, places=10)
        self.assert_error('geompmf(1,0)', 'domain_error')
        self.assert_error('poissonpdf(1,-1)', 'domain_error')

    def test_chi_square_t_f(self):
        self.assertAlmostEqual(self.result('chi2cdf(3.841458820694124,1)')['value'], 0.95, places=10)
        self.assertAlmostEqual(self.result('chi2inv(0.95,1)')['value'], 3.841458820694124, places=6)
        self.assertAlmostEqual(self.result('tcdf(2.2281388519649385,10)')['value'], 0.975, places=9)
        self.assertAlmostEqual(self.result('tinv(0.975,10)')['value'], 2.2281388519649385, places=6)
        self.assertAlmostEqual(self.result('tcdf(0,5)')['value'], 0.5, places=12)
        self.assertAlmostEqual(self.result('fcdf(4.9646,2,10)')['value'], 0.968190951945982, places=9)
        self.assertGreater(self.result('tpdf(0,5)')['value'], 0.0)
        self.assert_error('chi2cdf(1,0)', 'domain_error')
        self.assert_error('tcdf(1,-2)', 'domain_error')
        self.assert_error('fcdf(1,0,5)', 'domain_error')

    def test_distribution_identities(self):
        # CDFs are non-decreasing and span 0..1
        xs = [-3, -1, 0, 1, 2, 4]
        prev = -1.0
        for x in xs:
            cur = self.result(f'normcdf({x})')['value']
            self.assertGreaterEqual(cur, prev)
            prev = cur
        self.assertAlmostEqual(self.result('tcdf(1.5,8)')['value'] + self.result('tcdf(-1.5,8)')['value'], 1.0, places=12)
        self.assertAlmostEqual(self.result('chi2cdf(2,2)')['value'], 1 - math.exp(-1), places=12)


class TestFormattingAndModes(CalculatorTestCase):
    def test_number_formats(self):
        self.assertEqual(self.result('1/3', number_format='scientific', precision=6)['result'], '3.33333e-01')
        self.assertEqual(self.result('12345.6789', number_format='engineering', precision=12)['result'], '12.3456789e+03')
        self.assertEqual(self.result('0.0001234')['result'], '0.0001234')
        self.assertEqual(self.result('1.23456789e-7')['result'], '1.23456789e-07')
        self.assertEqual(self.result('1/3', precision=5, exact_mode='decimal')['result'], '0.33333')
        self.assertEqual(self.result('2/3', precision=5, exact_mode='decimal')['result'], '0.66667')

    def test_exact_modes(self):
        self.assertEqual(self.result('0.1+0.2', exact_mode='fraction')['result'], '3/10')
        self.assertEqual(self.result('1/3 + 1/6', exact_mode='decimal')['result'], '0.5')
        self.assertEqual(self.result('sqrt(2)', exact_mode='decimal', precision=5)['result'], '1.4142')
        res = self.result('sqrt(2)', exact_mode='decimal')
        self.assertEqual(res['exact'], '√2')
        res = self.result('sin(1)', exact_mode='exact')
        self.assertIsNone(res['exact'])
        self.assertTrue(any('Exact form is not available' in w for w in res['warnings']))

    def test_latex_outputs(self):
        self.assertEqual(self.result('1/2')['latex'], r'\frac{1}{2}')
        self.assertEqual(self.result('-3/4')['latex'], r'-\frac{3}{4}')
        self.assertEqual(self.result('sqrt(2)')['latex'], r'\sqrt{2}')
        self.assertEqual(self.result('2pi')['latex'], r'2\pi')
        self.assertEqual(self.result('1e6')['latex'], '1000000')
        self.assertIn(r'\times 10^{-4}', self.result('0.0001234', number_format='scientific', precision=3)['latex'])
        self.assertEqual(self.result('[1,2;3,4]')['latex'], r'\begin{pmatrix} 1 & 2 \\ 3 & 4 \end{pmatrix}')
        self.assertIn(r'\pi i', self.result('ln(-1)')['latex'])

    def test_complex_formatting(self):
        self.assertEqual(self.result('(1+2i)(3-i)')['result'], '5+5i')
        self.assertEqual(self.result('1/(2+3i)')['result'], '2/13-(3/13)i')
        res = self.result('3+4i', complex_format='polar', angle_mode='deg')
        self.assertEqual(res['result'], '5∠53.1301023542°')
        self.assertAlmostEqual(res['polar']['r'], 5.0, places=12)
        self.assertAlmostEqual(res['polar']['theta'], 53.13010235415598, places=10)

    def test_angle_mode_validation(self):
        res = calc.calculate('sin(30)', angle_mode='deg')
        self.assertEqual(res['result'], '1/2')
        res = calc.calculate('sin(30)', angle='degrees')
        self.assertEqual(res['result'], '1/2')
        res = calc.calculate('2+2', angle_mode='bogus')
        self.assertFalse(res['ok'])
        self.assertEqual(res['error']['code'], 'invalid_arguments')

    def test_precision_bounds(self):
        self.assertEqual(self.result('pi', exact_mode='decimal', precision=5)['result'], '3.1416')
        self.assertEqual(self.result('1/7', exact_mode='decimal', precision=20)['result'], '0.14285714285714285714')
        res = self.result('pi', exact_mode='decimal', precision=20)
        self.assertEqual(res['result'], '3.141592653589793')
        self.assertTrue(any('double precision' in w for w in res['warnings']))
        self.assert_error('pi', 'invalid_arguments', precision=0)
        self.assert_error('pi', 'invalid_arguments', precision=101)

    def test_base_display_mode(self):
        self.assertEqual(self.result('255', base=16)['result'], 'FF')
        self.assertEqual(self.result('255', base=16, base_prefix=True)['result'], '0xFF')
        self.assertEqual(self.result('10', base=2)['result'], '1010')
        self.assertEqual(self.result('255', base=16)['value'], 255)


class TestSessionAndState(unittest.TestCase):
    def test_variables_ans_and_history(self):
        session = calc.Calculator(angle_mode='deg')
        res = session.calculate('a = 5')
        self.assertTrue(res['ok'])
        self.assertEqual(res['assigned'], {'kind': 'variable', 'name': 'a'})
        self.assertEqual(session.calculate('a^2')['result'], '25')
        self.assertEqual(session.calculate('Ans + 1')['result'], '26')
        self.assertEqual(len(session.history), 3)
        session.calculate('b = a + 1')
        self.assertEqual(session.calculate('a + b')['result'], '11')
        self.assertEqual(session.variables['a'], Fraction(5))

    def test_user_functions(self):
        session = calc.Calculator(angle_mode='deg')
        res = session.calculate('f(x) = x^2 + 1')
        self.assertEqual(res['type'], 'function')
        self.assertEqual(res['assigned']['kind'], 'function')
        self.assertEqual(session.calculate('f(3)')['result'], '10')
        session.calculate('a = 5')
        self.assertEqual(session.calculate('f(a)')['result'], '26')
        session.calculate('g(x, y) = f(x) + y')
        self.assertEqual(session.calculate('g(2, 3)')['result'], '8')
        res = session.calculate('f(1, 2)')
        self.assertFalse(res['ok'])
        self.assertEqual(res['error']['code'], 'invalid_arguments')

    def test_recursion_guard(self):
        session = calc.Calculator()
        session.calculate('f(x) = f(x)')
        res = session.calculate('f(1)')
        self.assertFalse(res['ok'])
        self.assertEqual(res['error']['code'], 'recursion_error')

    def test_memory(self):
        session = calc.Calculator()
        self.assertEqual(session.memory_add(5), Fraction(5))
        self.assertEqual(session.memory_sub(2), Fraction(3))
        self.assertEqual(session.memory_recall(), Fraction(3))
        session.memory_clear()
        self.assertEqual(session.memory_recall(), Fraction(0))

    def test_state_serialisation_roundtrip(self):
        session = calc.Calculator(angle_mode='deg', precision=8, number_format='scientific', exact_mode='auto', base=10)
        session.calculate('a = 5')
        session.calculate('b = 1/3')
        session.calculate('f(x) = x^2 + 1')
        session.calculate('f(a)')
        session.memory_add(7)
        state = session.serialize_state()
        raw = json.dumps(state, allow_nan=False)
        restored = calc.Calculator.from_state(json.loads(raw))
        self.assertEqual(restored.angle_mode, 'deg')
        self.assertEqual(restored.precision, 8)
        self.assertEqual(restored.number_format, 'scientific')
        self.assertEqual(restored.variables['a'], Fraction(5))
        self.assertEqual(restored.variables['b'], Fraction(1, 3))
        self.assertEqual(restored.calculate('f(a)')['result'], '26')
        self.assertEqual(restored.memory_recall(), Fraction(7))
        self.assertEqual(restored.ans, Fraction(26))

    def test_clear(self):
        session = calc.Calculator()
        session.calculate('a = 1')
        session.calculate('1+1')
        session.clear()
        self.assertEqual(session.variables, {})
        self.assertEqual(session.history, [])
        self.assertIsNone(session.ans)

    def test_single_letter_variables_shadow_units_and_builtins(self):
        session = calc.Calculator()
        session.calculate('m = 5')
        self.assertEqual(session.calculate('2m + 1')['result'], '11')
        session.calculate('r = 7')
        self.assertEqual(session.calculate('r + 1')['result'], '8')
        self.assertEqual(session.calculate('r([1,2,3],[2,4,6])')['result'], '1')

    def test_errors_do_not_corrupt_ans(self):
        session = calc.Calculator()
        session.calculate('2+3')
        res = session.calculate('1/0')
        self.assertFalse(res['ok'])
        self.assertEqual(session.calculate('Ans')['result'], '5')


class TestResultEnvelopeAndTool(unittest.TestCase):
    def test_success_envelope_fields(self):
        res = calc.calculate('1/3 + 1/6')
        self.assertTrue(res['ok'])
        for key in ('input', 'result', 'display', 'exact', 'decimal', 'latex', 'result_latex', 'summary',
                    'type', 'value', 'is_exact', 'steps', 'warnings'):
            self.assertIn(key, res)
        self.assertEqual(res['input'], '1/3 + 1/6')
        self.assertEqual(res['display'], res['result'])
        self.assertTrue(res['is_exact'])
        json.dumps(res, allow_nan=False)

    def test_error_envelope_fields(self):
        res = calc.calculate('2 + foo')
        self.assertFalse(res['ok'])
        self.assertEqual(res['error']['code'], 'unknown_variable')
        self.assertEqual(res['error']['position'], 4)
        self.assertEqual(res['position'], 4)
        self.assertEqual(res['error_message'], res['error']['message'])
        json.dumps(res, allow_nan=False)

    def test_json_serialisable_values(self):
        samples = [
            ('2+3', {}), ('1/3', {}), ('sqrt(2)', {}), ('(1+2i)(3-i)', {}), ('[1,2;3,4]', {}),
            ('5 km + 500 m', {}), ('60 mph to m/s', {}), ('inf', {}), ('1/0', {}), ('255 to hex', {}),
        ]
        for expr, opts in samples:
            res = calc.calculate(expr, **opts)
            text = json.dumps(res, allow_nan=False, ensure_ascii=False)
            self.assertIsInstance(text, str)

    def test_calculate_never_raises(self):
        self.assertEqual(calc.calculate(123)['result'], '123')
        for value in [None, '', '   ', '(' * 4, chr(0), '1' * 20000]:
            res = calc.calculate(value)
            self.assertIsInstance(res, dict)
            self.assertFalse(res['ok'])

    def test_evaluate_raises(self):
        self.assertEqual(calc.evaluate('1/2 + 1/2'), Fraction(1))
        with self.assertRaises(calc.CalculatorError) as ctx:
            calc.evaluate('1/0')
        self.assertEqual(ctx.exception.code, 'division_by_zero')
        self.assertIsInstance(ctx.exception.position, int)

    def test_tool_calculate_and_spec(self):
        res = calc.tool_calculate({'expression': '2+3*4'})
        self.assertTrue(res['ok'])
        self.assertEqual(res['result'], '14')
        self.assertEqual(res['tool'], 'calculate')
        res = calc.tool_calculate({'input': 'sin(30)', 'angle_mode': 'deg'})
        self.assertEqual(res['result'], '1/2')
        res = calc.tool_calculate({})
        self.assertFalse(res['ok'])
        self.assertEqual(res['error']['code'], 'invalid_arguments')
        spec = calc.TOOL_SPEC
        self.assertEqual(spec['name'], 'calculate')
        self.assertIn('expression', spec['inputSchema']['properties'])
        self.assertEqual(spec['inputSchema']['required'], ['expression'])
        json.dumps(spec)

    def test_self_check_helper(self):
        self.assertEqual(calc._self_check(), [])

    def test_module_is_standard_library_only(self):
        source = (ROOT / 'equation_editor' / 'calculator.py').read_text(encoding='utf-8')
        self.assertNotIn('import sympy', source)
        self.assertNotIn('import numpy', source)
        for name in ('cmath', 'math', 'fractions', 'decimal', 'dataclasses', 'typing', 'random', 're', 'time'):
            self.assertIn(name, source)


class TestParityFixtures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = json.loads(FIXTURE_PATH.read_text(encoding='utf-8'))

    def test_fixture_schema(self):
        self.assertEqual(self.fixture['version'], 1)
        cases = self.fixture['cases']
        self.assertGreater(len(cases), 150)
        ids = [c['id'] for c in cases]
        self.assertEqual(len(ids), len(set(ids)))
        for case in cases:
            self.assertIn('input', case)
            self.assertIn('expect', case)
            self.assertIsInstance(case.get('options', {}), dict)

    def test_all_fixture_cases_pass(self):
        failures = []
        for case in self.fixture['cases']:
            res = calc.calculate(case['input'], **case.get('options', {}))
            exp = case['expect']
            tol = exp.get('tolerance', 1e-9)
            try:
                json.dumps(res, allow_nan=False)
                if exp.get('ok', True):
                    self.assertTrue(res.get('ok'), f'{case["id"]}: {res.get("error")}')
                    if 'result' in exp:
                        self.assertEqual(res['result'], exp['result'], case['id'])
                    if 'exact' in exp:
                        self.assertEqual(res['exact'], exp['exact'], case['id'])
                    if 'decimal' in exp:
                        self.assertEqual(res['decimal'], exp['decimal'], case['id'])
                    if 'type' in exp:
                        self.assertEqual(res['type'], exp['type'], case['id'])
                    if 'unit' in exp:
                        self.assertEqual(res.get('unit'), exp['unit'], case['id'])
                    if 'latex_contains' in exp:
                        self.assertIn(exp['latex_contains'], res['latex'], case['id'])
                    if 'value' in exp:
                        self.assertTrue(approx_equal(res['value'], exp['value'], tol),
                                        f'{case["id"]}: {res["value"]!r} != {exp["value"]!r}')
                else:
                    self.assertFalse(res.get('ok'), case['id'])
                    self.assertEqual(res['error']['code'], exp['error_code'], case['id'])
                    if 'position' in exp:
                        self.assertEqual(res.get('position'), exp['position'], case['id'])
            except AssertionError as exc:
                failures.append(str(exc))
        self.assertEqual(failures, [])


class TestStandaloneAndPerformance(unittest.TestCase):
    def test_standalone_import_from_file(self):
        source = ROOT / 'equation_editor' / 'calculator.py'
        spec = importlib.util.spec_from_file_location('calculator_isolated', source)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        self.assertEqual(module.calculate('2+3*4')['result'], '14')
        self.assertEqual(module.calculate('1/3+1/6')['result'], '1/2')

    def test_bulk_evaluation_speed(self):
        import time
        expressions = ['2+3*4', '1/3+1/6', 'sin(30)', '(1+2i)(3-i)', 'sqrt(2)^2',
                       'nCr(10,3)', 'mean([1,2,3,4])', '60 mph to m/s', 'det([1,2;3,4])']
        session = calc.Calculator(angle_mode='deg')
        start = time.perf_counter()
        count = 0
        for _ in range(40):
            for expr in expressions:
                res = session.calculate(expr)
                self.assertTrue(res['ok'], expr)
                count += 1
        elapsed = time.perf_counter() - start
        self.assertEqual(count, 360)
        self.assertLess(elapsed, 5.0)


if __name__ == '__main__':
    unittest.main()
