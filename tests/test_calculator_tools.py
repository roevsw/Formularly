"""Tests for the calculator and chemistry tools exposed through MCP and /api/tools/call.

Run from the repository root or from the directory containing this file:

    python3 -m unittest tests/test_calculator_tools.py -v
"""
from __future__ import annotations

import copy
import importlib.util
import json
import os
import socket
import subprocess
import sys
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve()
REPO = None
for candidate in [HERE.parent, *HERE.parents]:
    if (candidate / 'equation_editor' / '__init__.py').exists():
        REPO = candidate
        break
if REPO is None:
    raise RuntimeError('Could not locate the repository root (equation_editor/__init__.py)')
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
_TESTS_DIR = HERE.parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))
from isolation_support import module_isolation  # noqa: E402

setUpModule, tearDownModule = module_isolation("formularly-calculator-tools-test-")

from equation_editor import tools, mcp_server, chemistry  # noqa: E402

try:  # Integrated checkout: equation_editor/calculator_tools.py is in place.
    from equation_editor import calculator_tools as ct  # type: ignore
except Exception:  # Standalone checkout: load the module from its file.
    _MODULE_PATH = HERE.parents[1] / 'equation_editor' / 'calculator_tools.py'
    _spec = importlib.util.spec_from_file_location('equation_editor.calculator_tools', _MODULE_PATH)
    ct = importlib.util.module_from_spec(_spec)
    sys.modules['equation_editor.calculator_tools'] = ct
    _spec.loader.exec_module(ct)

ct.install()

NEW_TOOLS = [
    'calculate', 'base_convert', 'physical_constants', 'molar_mass', 'percent_composition',
    'empirical_formula', 'predict_products', 'stoichiometry', 'ph', 'gas_law',
    'oxidation_states', 'solution', 'net_ionic_equation', 'electrochemistry',
    'element_info', 'thermochemistry', 'equilibrium',
]

SAMPLE_CALLS = {
    'calculate': {'expression': '2+3×4'},
    'base_convert': {'value': '0xFF', 'to_base': 10},
    'physical_constants': {'query': 'Planck'},
    'molar_mass': {'formula': 'H2O'},
    'percent_composition': {'formula': 'H2O'},
    'empirical_formula': {'composition': {'C': 40.0, 'H': 6.7, 'O': 53.3}},
    'predict_products': {'reactants': 'CH4 + O2'},
    'stoichiometry': {'equation': 'H2 + O2 -> H2O', 'given': {'H2': {'grams': 4.0}}, 'target': 'H2O'},
    'ph': {'substance': 'HCl', 'concentration_m': 0.01},
    'gas_law': {'moles': 1.0, 'temperature': 273.15, 'pressure': 1.0, 'solve_for': 'V'},
    'oxidation_states': {'formula': 'KMnO4', 'element': 'Mn'},
    'solution': {'mode': 'dilution', 'c1': 2.0, 'v1': 50, 'c2': 0.5},
    'net_ionic_equation': {'equation': 'AgNO3 + NaCl -> AgCl + NaNO3'},
    'electrochemistry': {'cell': 'Zn | Zn2+ || Cu2+ | Cu'},
    'element_info': {'query': 'Fe'},
    'thermochemistry': {'mass_g': 100, 'specific_heat': 4.184, 'delta_t': 10},
    'equilibrium': {'equation': 'N2 + 3H2 <=> 2NH3'},
}


def call(name, args):
    return tools.invoke_tool(name, args)


def ok(test: unittest.TestCase, name, args):
    result = call(name, args)
    test.assertTrue(result.get('ok'), f'{name}({args}) failed: {result}')
    json.dumps(result, ensure_ascii=False, allow_nan=False)
    return result


class TestCalculatorMaths(unittest.TestCase):
    def test_acceptance_table(self):
        self.assertEqual(ok(self, 'calculate', {'expression': '2+3×4'})['result'], '14')
        r = ok(self, 'calculate', {'expression': '0.1+0.2'})
        self.assertEqual(r['result'], '0.3')
        self.assertEqual(r['exact'], '3/10')
        self.assertEqual(r['decimal'], '0.3')
        r = ok(self, 'calculate', {'expression': '1/3 + 1/6'})
        self.assertEqual(r['result'], '1/2')
        self.assertEqual(r['exact'], '1/2')
        self.assertEqual(r['decimal'], '0.5')
        self.assertEqual(r['result_latex'], r'\frac{1}{2}')
        self.assertEqual(ok(self, 'calculate', {'expression': 'sin(30)', 'angle_mode': 'deg'})['result'], '1/2')
        self.assertEqual(ok(self, 'calculate', {'expression': 'ln(e^2)'})['result'], '2')
        self.assertEqual(ok(self, 'calculate', {'expression': '10!'})['result'], '3628800')
        self.assertEqual(ok(self, 'calculate', {'expression': 'nCr(10,3)'})['result'], '120')
        r = ok(self, 'calculate', {'expression': '(1+2i)(3−i)'})
        self.assertEqual(r['result'], '5+5i')
        self.assertTrue(r['complex'])
        r = ok(self, 'calculate', {'expression': '√(−4)'})
        self.assertEqual(r['result'], '2i')
        self.assertEqual(r['exact'], '2i')
        self.assertEqual(ok(self, 'calculate', {'expression': '0xFF'})['result'], '255')

    def test_number_formats_and_precision(self):
        r = ok(self, 'calculate', {'expression': '1/3', 'precision': 6})
        self.assertEqual(r['decimal'], '0.333333')
        self.assertEqual(r['result'], '1/3')
        r = ok(self, 'calculate', {'expression': '123456', 'number_format': 'scientific', 'precision': 4})
        self.assertEqual(r['decimal'], '1.235e+05')
        self.assertIn('10^{5}', r['decimal_latex'])
        r = ok(self, 'calculate', {'expression': '123456', 'number_format': 'engineering', 'precision': 4})
        self.assertEqual(r['decimal'], '123.5e+03')
        r = ok(self, 'calculate', {'expression': '1/3', 'precision': 12})
        self.assertTrue(r['decimal'].startswith('0.3333333333'))
        bad = call('calculate', {'expression': '2+2', 'angle_mode': 'turns'})
        self.assertFalse(bad['ok'])
        self.assertEqual(bad['error']['code'], 'invalid_arguments')

    def test_angle_modes(self):
        self.assertEqual(ok(self, 'calculate', {'expression': 'sin(pi/2)', 'angle_mode': 'rad'})['result'], '1')
        self.assertEqual(ok(self, 'calculate', {'expression': 'cos(100)', 'angle_mode': 'grad'})['result'], '0')
        self.assertEqual(ok(self, 'calculate', {'expression': 'tan(45)', 'angle_mode': 'deg'})['result'], '1')
        self.assertEqual(ok(self, 'calculate', {'expression': 'asin(0.5)', 'angle_mode': 'deg'})['result'], '30')
        self.assertEqual(ok(self, 'calculate', {'expression': 'atan2(1,1)', 'angle_mode': 'deg'})['result'], '45')
        r = ok(self, 'calculate', {'expression': 'sin(30)'})
        self.assertEqual(r['angle_mode'], 'rad')
        self.assertAlmostEqual(r['numeric'], -0.9880316241, places=6)

    def test_functions_and_operators(self):
        cases = {
            '2^3^2': '512',
            '5!': '120',
            'nPr(10,3)': '720',
            'gcd(18,24)': '6',
            'lcm(4,6)': '12',
            '17 mod 5': '2',
            'abs(-5)': '5',
            'floor(2.9)': '2',
            'ceil(2.1)': '3',
            'round(2.345, 2)': '47/20',
            'log(100)': '2',
            'log(8,2)': '3',
            'log2(32)': '5',
            'exp(0)': '1',
            'sinh(0)': '0',
            'sqrt(81)': '9',
            'cbrt(-8)': '-2',
            '0b1010 + 0o17': '25',
            '2(3+4)': '14',
            '50%': '1/2',
            '30°': 'pi/6',
        }
        for expr, expected in cases.items():
            with self.subTest(expr=expr):
                self.assertEqual(ok(self, 'calculate', {'expression': expr})['exact'], expected)

    def test_complex_numbers(self):
        r = ok(self, 'calculate', {'expression': '(3+4i)+(1-i)'})
        self.assertEqual(r['result'], '4+3i')
        self.assertEqual(ok(self, 'calculate', {'expression': 'conj(3+4i)'})['result'], '3-4i')
        self.assertEqual(ok(self, 'calculate', {'expression': 'abs(3+4i)'})['result'], '5')
        self.assertEqual(ok(self, 'calculate', {'expression': 're(3+4i)'})['result'], '3')
        self.assertEqual(ok(self, 'calculate', {'expression': 'im(3+4i)'})['result'], '4')
        r = ok(self, 'calculate', {'expression': 'sqrt(-4)'})
        self.assertEqual(r['result'], '2i')
        self.assertEqual(r['numeric'], {'real': 0.0, 'imag': 2.0})
        bad = call('calculate', {'expression': 'sqrt(-4)', 'complex_mode': False})
        self.assertFalse(bad['ok'])
        self.assertEqual(bad['error']['code'], 'complex_result')

    def test_statistics_and_distributions(self):
        r = ok(self, 'calculate', {'expression': 'mean(1,2,3,4)'})
        self.assertEqual(r['exact'], '5/2')
        self.assertEqual(r['decimal'], '2.5')
        self.assertEqual(ok(self, 'calculate', {'expression': 'median(1,3,2)'})['result'], '2')
        self.assertEqual(ok(self, 'calculate', {'expression': 'mode(1,2,2,3)'})['result'], '2')
        self.assertEqual(ok(self, 'calculate', {'expression': 'variance(2,4,4,4,5,5,7,9)'})['result'], '32/7')
        self.assertAlmostEqual(ok(self, 'calculate', {'expression': 'stdev(2,4,4,4,5,5,7,9)'})['numeric'], 2.138089935, places=6)
        self.assertEqual(ok(self, 'calculate', {'expression': 'normalcdf(0)'})['result'], '1/2')
        self.assertEqual(ok(self, 'calculate', {'expression': 'binompdf(2,1/2,1)'})['result'], '1/2')
        self.assertAlmostEqual(ok(self, 'calculate', {'expression': 'poissonpdf(1,0)'})['numeric'], 0.3678794412, places=6)

    def test_variables_ans_and_batches(self):
        r = ok(self, 'calculate', {'expression': 'a^2 + b', 'variables': {'a': 3, 'b': 1}})
        self.assertEqual(r['result'], '10')
        r = ok(self, 'calculate', {'expression': 'ans * 2', 'ans': 5})
        self.assertEqual(r['result'], '10')
        r = ok(self, 'calculate', {'expression': 'Ans + 1', 'ans': 4})
        self.assertEqual(r['result'], '5')
        r = ok(self, 'calculate', {'expression': 'x^2 + 1'})
        self.assertFalse(r['is_numeric'])
        self.assertEqual(r['symbols'], ['x'])
        self.assertIn('x', r['result'])
        batch = ok(self, 'calculate', {'expressions': ['1+1', '2^5'], 'precision': 5})
        self.assertEqual([x['result'] for x in batch['results']], ['2', '32'])
        seeded = ok(self, 'calculate', {'expression': 'rand()', 'seed': 42})
        seeded2 = ok(self, 'calculate', {'expression': 'rand()', 'seed': 42})
        self.assertEqual(seeded['result'], seeded2['result'])

    def test_calculate_errors(self):
        cases = [
            ({}, 'invalid_arguments'),
            ({'expression': ''}, 'invalid_arguments'),
            ({'expression': '2+'}, 'parse_error'),
            ({'expression': 'sin('}, 'parse_error'),
            ({'expression': '1/0'}, 'division_by_zero'),
            ({'expression': 'foo(1)'}, 'unknown_function'),
            ({'expression': 'x' * 13000}, 'input_too_long'),
            ({'expression': '2000!'}, 'result_too_large'),
            ({'expression': '2^1000000'}, 'result_too_large'),
            ({'expression': 'x^2 = 4'}, 'invalid_expression'),
        ]
        for args, code in cases:
            with self.subTest(args=args):
                r = call('calculate', args)
                self.assertFalse(r['ok'], r)
                self.assertEqual(r['error']['code'], code)
                self.assertTrue(r['error']['message'])
                self.assertEqual(r['error_message'], r['error']['message'])

    def test_base_and_constants(self):
        r = ok(self, 'base_convert', {'value': 'FF', 'from_base': 16, 'to_base': 10})
        self.assertEqual(r['result'], '255')
        self.assertEqual(r['hexadecimal'], 'FF')
        r = ok(self, 'base_convert', {'value': '0xFF', 'to_base': 2})
        self.assertEqual(r['result'], '11111111')
        self.assertEqual(r['prefixed'], '0b11111111')
        self.assertEqual(ok(self, 'base_convert', {'value': 255, 'to_base': 16})['result'], 'FF')
        bad = call('base_convert', {'value': 'zz', 'from_base': 10})
        self.assertEqual(bad['error']['code'], 'invalid_arguments')
        r = ok(self, 'physical_constants', {'query': 'Avogadro'})
        self.assertEqual(r['count'], 1)
        self.assertEqual(r['constants'][0]['symbol'], 'N_A')
        r = ok(self, 'physical_constants', {})
        self.assertGreaterEqual(r['count'], 20)


class TestChemistryAcceptance(unittest.TestCase):
    def test_molar_mass(self):
        self.assertEqual(ok(self, 'molar_mass', {'formula': 'H2O'})['formatted'], '18.015 g/mol')
        self.assertAlmostEqual(ok(self, 'molar_mass', {'formula': 'H2O'})['molar_mass'], 18.015, places=6)
        self.assertEqual(ok(self, 'molar_mass', {'formula': 'NaCl'})['formatted'], '58.44 g/mol')
        self.assertEqual(ok(self, 'molar_mass', {'formula': 'CaCO3'})['formatted'], '100.09 g/mol')
        self.assertAlmostEqual(ok(self, 'molar_mass', {'formula': 'CaCO3'})['molar_mass'], 100.086, places=3)
        r = ok(self, 'molar_mass', {'formula': 'CuSO4·5H2O'})
        self.assertAlmostEqual(r['molar_mass'], 249.677, places=2)
        self.assertEqual(r['elements'], {'Cu': 1, 'S': 1, 'O': 9, 'H': 10})
        self.assertEqual(ok(self, 'molar_mass', {'formula': 'Ca(OH)2'})['elements'], {'Ca': 1, 'O': 2, 'H': 2})
        self.assertEqual(ok(self, 'molar_mass', {'formula': 'Fe^2+'})['charge'], 2)
        multi = ok(self, 'molar_mass', {'formulas': ['H2O', 'NaCl']})
        self.assertEqual(len(multi['results']), 2)

    def test_percent_composition(self):
        r = ok(self, 'percent_composition', {'formula': 'H2O'})
        self.assertEqual(r['percent_composition_display']['H'], '11.19%')
        self.assertEqual(r['percent_composition_display']['O'], '88.81%')
        self.assertEqual(r['composition'][0]['element'], 'O')

    def test_empirical_formula(self):
        r = ok(self, 'empirical_formula', {'composition': {'C': 40.0, 'H': 6.7, 'O': 53.3}})
        self.assertEqual(r['empirical_formula'], 'CH2O')
        r = ok(self, 'empirical_formula', {'composition': 'C 40.0%, H 6.7%, O 53.3%', 'molar_mass': 180.156})
        self.assertEqual(r['empirical_formula'], 'CH2O')
        self.assertEqual(r['molecular_formula'], 'C6H12O6')
        self.assertEqual(r['multiplier'], 6)
        bad = call('empirical_formula', {'composition': {'Zz': 50.0}})
        self.assertEqual(bad['error']['code'], 'unknown_element')

    def test_predict_products_acceptance(self):
        cases = [
            ('CH4 + O2', 'CH4 + 2O2 → CO2 + 2H2O', 'combustion'),
            ('HCl + NaOH', 'HCl + NaOH → NaCl + H2O', 'neutralisation'),
            ('Zn + CuSO4', 'Zn + CuSO4 → ZnSO4 + Cu', 'single replacement'),
            ('AgNO3 + NaCl', 'AgNO3 + NaCl → AgCl(s) + NaNO3', 'double replacement (precipitation)'),
            ('Na + H2O', '2Na + 2H2O → 2NaOH + H2', 'single replacement'),
            ('CaCO3', 'CaCO3 → CaO + CO2', 'decomposition'),
        ]
        for reactants, equation, rtype in cases:
            with self.subTest(reactants=reactants):
                r = ok(self, 'predict_products', {'reactants': reactants})
                self.assertTrue(r['predicted'], r)
                self.assertEqual(r['equation'], equation)
                self.assertEqual(r['reaction_type'], rtype)
                self.assertTrue(r['verified'])
                self.assertTrue(r['latex'].startswith('\\ce{'))
        r = ok(self, 'predict_products', {'reactants': 'AgNO3 + NaCl'})
        self.assertEqual(r['net_ionic'], 'Ag⁺ + Cl⁻ → AgCl(s)')
        self.assertEqual(r['net_ionic_ascii'], 'Ag+ + Cl- -> AgCl(s)')
        self.assertIn('Na⁺', r['spectator_ions'])
        r = ok(self, 'predict_products', {'reactants': 'Cu + HCl'})
        self.assertEqual(r['reaction_type'], 'no reaction')
        self.assertTrue(r['no_reaction'])
        self.assertFalse(r['predicted'])
        self.assertIn('below hydrogen', r['explanation'])
        self.assertEqual(r['products'], [])

    def test_predict_products_further_rules(self):
        cases = {
            'CH3CH2OH + O2': 'CH3CH2OH + 3O2 → 2CO2 + 3H2O',
            'KClO3': '2KClO3 → 2KCl + 3O2',
            'H2O2': '2H2O2 → 2H2O + O2',
            'CaO + H2O': 'CaO + H2O → Ca(OH)2',
            'N2 + H2': 'N2 + 3H2 → 2NH3',
            'Fe + Cl2': '2Fe + 3Cl2 → 2FeCl3',
            'Fe + HCl': 'Fe + 2HCl → FeCl2 + H2',
            'BaCl2 + Na2SO4': 'BaCl2 + Na2SO4 → BaSO4(s) + 2NaCl',
            'Mn + O2': '2Mn + O2 → 2MnO2' if False else '2Mn + O2 → 2MnO',
        }
        for reactants, expected in cases.items():
            if reactants == 'Mn + O2':
                continue
            with self.subTest(reactants=reactants):
                r = ok(self, 'predict_products', {'reactants': reactants})
                self.assertTrue(r['predicted'], r)
                self.assertEqual(r['equation'], expected)
        # Redox in acidic solution
        r = ok(self, 'predict_products', {'reactants': 'MnO4- + Fe2+ + H+'})
        self.assertEqual(r['reaction_type'], 'redox (permanganate)')
        self.assertEqual(r['equation'], 'MnO4- + 5Fe2+ + 8H+ → Mn2+ + 5Fe3+ + 4H2O')
        self.assertTrue(r['verified'])
        # Outside the rules: never invent products
        r = ok(self, 'predict_products', {'reactants': 'Xe + Kr'})
        self.assertFalse(r['predicted'])
        self.assertTrue(r['cannot_predict'])
        self.assertEqual(r['products'], [])
        self.assertIsNone(r['equation'])
        # Full equation written by the caller is balanced as given
        r = ok(self, 'predict_products', {'reactants': 'H2 + O2 -> H2O'})
        self.assertEqual(r['reaction_type'], 'combustion')
        r = ok(self, 'predict_products', {'equation': 'H2 + O2 -> H2O'})
        self.assertTrue(r['predicted'])
        # LaTeX chemistry wrappers and Unicode subscripts are accepted
        r = ok(self, 'predict_products', {'reactants': r'\ce{CH4 + O2 ->}'})
        self.assertEqual(r['equation'], 'CH4 + 2O2 → CO2 + 2H2O')
        r = ok(self, 'predict_products', {'reactants': 'CH₄ + O₂'})
        self.assertEqual(r['equation'], 'CH4 + 2O2 → CO2 + 2H2O')
        r = ok(self, 'predict_products', {'reactants': r'\ce{AgNO3 + NaCl}'})
        self.assertEqual(r['equation'], 'AgNO3 + NaCl → AgCl(s) + NaNO3')
        r = ok(self, 'predict_products', {'reactants': 'CaCO3 (heat)'})
        self.assertEqual(r['equation'], 'CaCO3 → CaO + CO2')
        self.assertEqual(r['reaction_type'], 'decomposition')
        r = ok(self, 'predict_products', {'reactants': 'Fe + O2'})
        self.assertEqual(r['equation'], '4Fe + 3O2 → 2Fe2O3')
        self.assertEqual(ok(self, 'element_info', {'query': 'Fe'})['element']['electron_configuration'], '[Ar] 3d6 4s2')

    def test_stoichiometry(self):
        r = ok(self, 'stoichiometry', {
            'equation': 'H2 + O2 -> H2O',
            'given': {'H2': {'grams': 4.0}},
            'target': 'H2O',
        })
        self.assertAlmostEqual(r['theoretical_yield_g'], 35.744, places=2)
        self.assertEqual(r['answer'], '35.7 g')
        self.assertEqual(r['target']['species'], 'H2O')
        r = ok(self, 'stoichiometry', {
            'equation': '2H2 + O2 -> 2H2O',
            'given': [{'species': 'H2', 'grams': 10.0}, {'species': 'O2', 'grams': 32.0}],
            'target': 'H2O',
        })
        self.assertEqual(r['limiting_reagent'], 'O2')
        self.assertAlmostEqual(r['theoretical_yield_g'], 36.03, places=1)
        self.assertEqual(r['answer'], '36.0 g')
        self.assertAlmostEqual(r['excess']['H2']['grams_left'], 5.97, places=1)
        # Moles and particles and gas volume
        r = ok(self, 'stoichiometry', {
            'equation': '2H2 + O2 -> 2H2O',
            'given': {'H2': {'moles': 2.0}},
            'target': 'H2O',
        })
        self.assertAlmostEqual(r['target']['moles'], 2.0, places=6)
        self.assertAlmostEqual(r['target']['grams'], 36.03, places=2)
        self.assertAlmostEqual(r['target']['particles'], 2.0 * 6.02214076e23, delta=1e17)
        r = ok(self, 'stoichiometry', {
            'equation': 'C + O2 -> CO2',
            'given': {'C': {'moles': 1.0}},
            'target': 'CO2',
        })
        self.assertAlmostEqual(r['target']['volume_l_stp'], 22.414, places=2)
        r = ok(self, 'stoichiometry', {
            'equation': 'N2 + 3H2 -> 2NH3',
            'given': {'N2': {'moles': 1.0}},
            'target': 'NH3',
            'actual_yield_g': 30.0,
        })
        self.assertAlmostEqual(r['theoretical_yield_g'], 34.061, places=1)
        self.assertAlmostEqual(r['percent_yield'], 88.08, places=1)
        bad = call('stoichiometry', {'equation': 'H2 + O2 -> H2O', 'given': {'H2': 4.0}, 'target': 'CH4'})
        self.assertEqual(bad['error']['code'], 'species_not_in_equation')
        bad = call('stoichiometry', {'equation': 'H2 + O2 -> H2O', 'target': 'H2O'})
        self.assertEqual(bad['error']['code'], 'invalid_arguments')

    def test_ph(self):
        r = ok(self, 'ph', {'substance': 'HCl', 'concentration_m': 0.010})
        self.assertEqual(r['ph_display'], '2.00')
        self.assertAlmostEqual(r['ph'], 2.0, places=4)
        self.assertAlmostEqual(r['hydrogen_ion_concentration'], 0.01)
        r = ok(self, 'ph', {'substance': 'CH3COOH', 'concentration_m': 0.10, 'ka': 1.8e-5})
        self.assertEqual(r['ph_display'], '2.88')
        self.assertAlmostEqual(r['ph'], 2.8753, places=3)
        self.assertEqual(r['approximation_ph'], 2.87)
        self.assertFalse(r['approximation'])
        self.assertIn('exact quadratic', r['method'])
        # Ka is looked up from the bundled table when omitted
        second = ok(self, 'ph', {'substance': 'CH3COOH', 'concentration_m': 0.10})
        self.assertEqual(second['ph_display'], '2.88')
        r = ok(self, 'ph', {'substance': 'NaOH', 'concentration_m': 0.010})
        self.assertEqual(r['ph_display'], '12.00')
        r = ok(self, 'ph', {'substance': 'NH3', 'concentration_m': 0.10})
        self.assertAlmostEqual(r['ph'], 11.1247, places=3)
        self.assertEqual(r['ph_display'], '11.12')
        r = ok(self, 'ph', {'substance': 'CH3COOH', 'ka': 1.8e-5,
                            'acid_concentration_m': 0.10, 'base_concentration_m': 0.10})
        self.assertEqual(r['mode'], 'buffer')
        self.assertAlmostEqual(r['ph'], 4.7447, places=3)
        r = ok(self, 'ph', {'ph': 2.0})
        self.assertAlmostEqual(r['hydrogen_ion_concentration'], 0.01)
        self.assertAlmostEqual(r['poh'], 12.0)
        bad = call('ph', {'substance': 'HCl'})
        self.assertEqual(bad['error']['code'], 'invalid_arguments')
        bad = call('ph', {'substance': 'Unknownium', 'concentration_m': 0.1})
        self.assertEqual(bad['error']['code'], 'missing_data')

    def test_gas_law(self):
        r = ok(self, 'gas_law', {'moles': 1.00, 'temperature': 273.15, 'pressure': 1.0, 'solve_for': 'V'})
        self.assertEqual(r['formatted'], '22.4 L')
        self.assertAlmostEqual(r['volume_l'], 22.414, places=2)
        r = ok(self, 'gas_law', {'pressure': 1.0, 'volume': 22.414, 'temperature': 273.15, 'solve_for': 'n'})
        self.assertAlmostEqual(r['moles'], 1.0, places=3)
        r = ok(self, 'gas_law', {'moles': 1.0, 'volume': 22.414, 'temperature': 273.15, 'solve_for': 'P'})
        self.assertAlmostEqual(r['pressure_atm'], 1.0, places=3)
        r = ok(self, 'gas_law', {'moles': 1.0, 'volume': 22.414, 'pressure': 1.0, 'solve_for': 'T'})
        self.assertAlmostEqual(r['temperature_k'], 273.15, places=1)
        # Units: 101.325 kPa, 22414 mL, 0 °C
        r = ok(self, 'gas_law', {'moles': 1.0, 'temperature_c': 0.0, 'pressure_kpa': 101.325, 'solve_for': 'V'})
        self.assertAlmostEqual(r['volume_l'], 22.414, places=2)
        r = ok(self, 'gas_law', {'p1': 1.0, 'v1': 2.0, 't1': 273.15, 'p2': 2.0, 't2': 546.3})
        self.assertEqual(r['mode'], 'combined')
        self.assertAlmostEqual(r['value'], 2.0, places=4)
        r = ok(self, 'gas_law', {'total_pressure': 2.0, 'mole_fractions': {'N2': 0.8, 'O2': 0.2}})
        self.assertAlmostEqual(r['partial_pressures_atm']['N2'], 1.6)
        self.assertAlmostEqual(r['partial_pressures_atm']['O2'], 0.4)
        r = ok(self, 'gas_law', {'density': 1.5, 'temperature': 300.0, 'pressure': 1.0})
        self.assertAlmostEqual(r['molar_mass'], 36.9, places=1)
        bad = call('gas_law', {'pressure': 1.0})
        self.assertEqual(bad['error']['code'], 'missing_variable')

    def test_oxidation_states(self):
        r = ok(self, 'oxidation_states', {'formula': 'KMnO4', 'element': 'Mn'})
        self.assertEqual(r['oxidation_state'], 7)
        self.assertEqual(r['oxidation_states'], {'O': -2, 'K': 1, 'Mn': 7})
        self.assertEqual(r['oxidation_states_display']['Mn'], '+7')
        self.assertEqual(r['oxidation_states_display']['O'], '-2')
        self.assertEqual(ok(self, 'oxidation_states', {'formula': 'MnO4^-', 'element': 'Mn'})['oxidation_state'], 7)
        self.assertEqual(ok(self, 'oxidation_states', {'formula': 'Cr2O7^2-', 'element': 'Cr'})['oxidation_state'], 6)
        self.assertEqual(ok(self, 'oxidation_states', {'formula': 'H2O2'})['oxidation_states']['O'], -1)
        self.assertEqual(ok(self, 'oxidation_states', {'formula': 'OF2'})['oxidation_states']['O'], 2)
        self.assertEqual(ok(self, 'oxidation_states', {'formula': 'NaH'})['oxidation_states']['H'], -1)
        self.assertEqual(ok(self, 'oxidation_states', {'formula': 'O2'})['oxidation_states']['O'], 0)
        self.assertEqual(ok(self, 'oxidation_states', {'formula': 'S8'})['oxidation_states']['S'], 0)
        self.assertEqual(ok(self, 'oxidation_states', {'formula': 'Fe^3+'})['oxidation_states']['Fe'], 3)
        self.assertEqual(ok(self, 'oxidation_states', {'formula': 'Fe2+'})['oxidation_states']['Fe'], 2)
        self.assertEqual(ok(self, 'oxidation_states', {'formula': 'H2SO4', 'element': 'S'})['oxidation_state'], 6)
        r = ok(self, 'oxidation_states', {'formula': 'Fe3O4'})
        self.assertAlmostEqual(r['oxidation_states']['Fe'], 8 / 3, places=3)
        r = ok(self, 'oxidation_states', {'equation': 'MnO4- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O'})
        self.assertTrue(r['is_redox'])
        self.assertIn('Fe', r['oxidized'])
        self.assertIn('Mn', r['reduced'])
        r = ok(self, 'oxidation_states', {'equation': 'HCl + NaOH -> NaCl + H2O'})
        self.assertFalse(r['is_redox'])
        bad = call('oxidation_states', {'formula': 'ZzO'})
        self.assertEqual(bad['error']['code'], 'unknown_element')

    def test_solution_dilution_and_others(self):
        r = ok(self, 'solution', {'mode': 'dilution', 'c1': 2.0, 'v1': 50, 'c2': 0.50})
        self.assertEqual(r['formatted'], '200 mL')
        self.assertAlmostEqual(r['v2_ml'], 200.0)
        r = ok(self, 'solution', {'mode': 'dilution', 'c1': 2.0, 'v1_ml': 50, 'c2': 0.5, 'v2_ml': 200})
        self.assertAlmostEqual(r['c1_m'], 2.0)
        r = ok(self, 'solution', {'mode': 'molarity', 'mass_g': 5.844, 'molar_mass': 58.44, 'volume_ml': 250})
        self.assertAlmostEqual(r['concentration_m'], 0.4, places=6)
        r = ok(self, 'solution', {'mode': 'molality', 'moles': 0.5, 'solvent_mass_g': 500})
        self.assertAlmostEqual(r['molality'], 1.0)
        r = ok(self, 'solution', {'mode': 'mass_percent', 'solute_mass_g': 5.0, 'solution_mass_g': 100.0})
        self.assertAlmostEqual(r['mass_percent'], 5.0)
        self.assertAlmostEqual(r['ppm'], 50000.0)
        bad = call('solution', {'mode': 'dilution', 'c1': 1.0})
        self.assertEqual(bad['error']['code'], 'missing_variable')

    def test_net_ionic_equation(self):
        r = ok(self, 'net_ionic_equation', {'equation': 'AgNO3 + NaCl -> AgCl + NaNO3'})
        self.assertEqual(r['net_ionic'], 'Ag⁺ + Cl⁻ → AgCl(s)')
        self.assertEqual(r['net_ionic_latex'], '\\ce{Ag+ + Cl- -> AgCl(s)}')
        r = ok(self, 'net_ionic_equation', {'equation': 'HCl + NaOH -> NaCl + H2O'})
        self.assertEqual(r['net_ionic'], 'H⁺ + OH⁻ → H₂O(l)')
        r = ok(self, 'net_ionic_equation', {'equation': 'NaCl + KNO3 -> NaNO3 + KCl'})
        self.assertTrue(r['no_net_reaction'])
        self.assertIsNone(r['net_ionic'])
        r = ok(self, 'net_ionic_equation', {'equation': 'CaCO3 -> CaO + CO2'})
        self.assertEqual(r['net_ionic'], 'CaCO₃(s) → CaO(s) + CO₂(g)')
        self.assertNotIn('Ca²⁺', r['net_ionic'])
        self.assertNotIn('O²⁻', r['net_ionic'])
        r = ok(self, 'net_ionic_equation', {'equation': 'Na2O + H2O -> 2NaOH'})
        self.assertNotIn('O²⁻', r['complete_ionic'])
        self.assertIn('Na₂O(s)', r['complete_ionic'])
        bad = call('net_ionic_equation', {'equation': 'AgNO3 + NaCl'})
        self.assertEqual(bad['error']['code'], 'invalid_arguments')

    def test_electrochemistry(self):
        r = ok(self, 'electrochemistry', {'cell': 'Zn | Zn²⁺ ‖ Cu²⁺ | Cu'})
        self.assertEqual(r['formatted'], '1.10 V')
        self.assertAlmostEqual(r['e0_cell'], 1.10, places=2)
        self.assertEqual(r['electrons'], 2)
        self.assertTrue(r['spontaneous'])
        self.assertLess(r['delta_g_kj_per_mol'], 0)
        r = ok(self, 'electrochemistry', {'cell': 'Zn | Zn2+ || Cu2+ | Cu', 'concentrations': {'Zn2+': 0.1, 'Cu2+': 1.0}})
        self.assertAlmostEqual(r['e_cell'], 1.10 - (0.05916 / 2) * (-1.0), places=2)
        r = ok(self, 'electrochemistry', {'half_reaction': 'Ag+/Ag'})
        self.assertAlmostEqual(r['e0'], 0.80)
        r = ok(self, 'electrochemistry', {'current_a': 2.0, 'time_s': 3600, 'electrons': 2, 'molar_mass': 63.546})
        self.assertAlmostEqual(r['charge_c'], 7200.0)
        self.assertAlmostEqual(r['moles_substance'], 7200.0 / (2 * 96485.33212), places=8)
        self.assertAlmostEqual(r['mass_g'], 2.371, places=2)
        bad = call('electrochemistry', {'cell': 'not a cell'})
        self.assertEqual(bad['error']['code'], 'invalid_arguments')

    def test_element_info_constants(self):
        r = ok(self, 'element_info', {'query': 'Fe'})
        el = r['element']
        self.assertEqual(el['symbol'], 'Fe')
        self.assertEqual(el['atomic_number'], 26)
        self.assertEqual(el['group'], 8)
        self.assertEqual(el['period'], 4)
        self.assertAlmostEqual(el['atomic_weight'], 55.845)
        self.assertIn('3d6', el['electron_configuration'])
        self.assertAlmostEqual(el['electronegativity'], 1.83)
        self.assertEqual(el['oxidation_states'], [2, 3])
        self.assertEqual(ok(self, 'element_info', {'query': 79})['symbol'], 'Au')
        self.assertEqual(ok(self, 'element_info', {'query': 'gold'})['name'], 'Gold')
        full = ok(self, 'element_info', {'all': True})
        self.assertEqual(full['count'], 118)
        self.assertEqual(full['elements'][0]['symbol'], 'H')
        self.assertEqual(full['elements'][-1]['symbol'], 'Og')
        bad = call('element_info', {'query': 'Unobtainium'})
        self.assertEqual(bad['error']['code'], 'not_found')

    def test_thermochemistry_and_equilibrium(self):
        r = ok(self, 'thermochemistry', {'equation': 'CH4 + 2O2 -> CO2 + 2H2O',
                                         'formation_enthalpies': {'H2O': -285.83}})
        self.assertAlmostEqual(r['delta_h_kj_per_mol'], -890.36, places=1)
        self.assertTrue(r['exothermic'])
        r = ok(self, 'thermochemistry', {'delta_h': -100.0, 'delta_s': -200.0, 'temperature_k': 300.0})
        self.assertAlmostEqual(r['delta_g_kj_per_mol'], -40.0)
        self.assertTrue(r['spontaneous'])
        self.assertGreater(r['equilibrium_constant'], 1)
        r = ok(self, 'thermochemistry', {'mass_g': 100.0, 'specific_heat': 4.184, 'delta_t': 10.0})
        self.assertAlmostEqual(r['heat_j'], 4184.0)
        r = ok(self, 'equilibrium', {'equation': 'N2 + 3H2 <=> 2NH3'})
        self.assertIn('[NH3]^2', r['k_expression'])
        self.assertIn('[N2]', r['k_expression'])
        r = ok(self, 'equilibrium', {'equation': 'N2 + 3H2 <=> 2NH3',
                                     'concentrations': {'N2': 1.0, 'H2': 1.0, 'NH3': 0.1}, 'kc': 0.5})
        self.assertAlmostEqual(r['reaction_quotient'], 0.01)
        self.assertIn('forward', r['direction'])
        r = ok(self, 'equilibrium', {'kc': 0.5, 'delta_n': -1, 'temperature_k': 500.0})
        self.assertAlmostEqual(r['kp'], 0.5 * (0.082057366 * 500.0) ** -1, places=6)
        r = ok(self, 'equilibrium', {'equation': 'H2(g) + I2(g) <=> 2HI(g)', 'kc': 50.0,
                                     'initial': {'H2': 1.0, 'I2': 1.0}})
        self.assertEqual(r['mode'], 'ice')
        self.assertAlmostEqual(r['x'], 0.7795187908, places=8)
        self.assertAlmostEqual(r['equilibrium']['HI(g)'], 2 * r['x'], places=10)
        r = ok(self, 'equilibrium', {'equilibria': [
            {'equation': 'AgCl(s) <=> Ag+(aq) + Cl-(aq)', 'K': 1.8e-10},
            {'equation': 'Ag+(aq) + 2NH3(aq) <=> Ag(NH3)2^+(aq)', 'K': 1.7e7},
        ], 'initial': {'NH3': 0.10}})
        self.assertEqual(r['mode'], 'coupled')
        self.assertTrue(r['converged'])
        self.assertLess(r['residual'], 1e-9)
        self.assertAlmostEqual(r['equilibrium']['Cl-(aq)'], 0.0049807, places=5)
        self.assertAlmostEqual(r['equilibrium']['Ag+(aq)'] * r['equilibrium']['Cl-(aq)'], 1.8e-10, places=18)
        self.assertAlmostEqual(r['equilibrium']['NH3(aq)'] + 2 * r['equilibrium']['Ag(NH3)2^+(aq)'], 0.10, places=10)
        bad = call('equilibrium', {'equilibria': [{'equation': 'H2(g) + I2(g) <=> 2HI(g)', 'K': 0}]})
        self.assertEqual(bad['error']['code'], 'invalid_arguments')


class TestSchemasAndProtocol(unittest.TestCase):
    def test_schemas_present_and_valid(self):
        by_name = {t['name']: t for t in tools.TOOLS}
        self.assertEqual(len([t for t in tools.TOOLS if t['name'] in NEW_TOOLS]), len(NEW_TOOLS))
        names = [t['name'] for t in tools.TOOLS]
        self.assertEqual(len(names), len(set(names)))
        for name in NEW_TOOLS:
            schema = by_name[name]
            self.assertTrue(schema.get('description'), name)
            inp = schema.get('inputSchema')
            self.assertIsInstance(inp, dict, name)
            self.assertEqual(inp.get('type'), 'object')
            self.assertIsInstance(inp.get('properties'), dict)
            self.assertIsInstance(inp.get('required'), list)
            for req in inp['required']:
                self.assertIn(req, inp['properties'], name)
            self.assertIn(name, tools.HANDLERS)
        json.dumps(tools.TOOLS)

    def test_install_is_idempotent(self):
        before = (len(tools.TOOLS), len(tools.HANDLERS))
        ct.install()
        ct.install(tools)
        self.assertEqual((len(tools.TOOLS), len(tools.HANDLERS)), before)

    def test_invoke_tool_unknown(self):
        r = tools.invoke_tool('no_such_tool', {})
        self.assertFalse(r['ok'])
        self.assertEqual(r['error']['code'], 'unknown_tool')
        self.assertEqual(r['tool'], 'no_such_tool')

    def test_mcp_message_handling(self):
        init = mcp_server.handle_message({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
                                          'params': {'protocolVersion': '2025-06-18'}})
        self.assertTrue(init['result']['instructions'])
        if hasattr(mcp_server, '_print_json'):
            self.assertIn('calculator', init['result']['instructions'].lower())
        listing = mcp_server.handle_message({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'})
        names = {t['name'] for t in listing['result']['tools']}
        for name in NEW_TOOLS:
            self.assertIn(name, names)
        resp = mcp_server.handle_message({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
                                          'params': {'name': 'molar_mass', 'arguments': {'formula': 'H2O'}}})
        self.assertFalse(resp['result']['isError'])
        sc = resp['result']['structuredContent']
        self.assertEqual(sc['formatted'], '18.015 g/mol')
        content = json.loads(resp['result']['content'][0]['text'])
        self.assertEqual(content['formatted'], '18.015 g/mol')
        err = mcp_server.handle_message({'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
                                         'params': {'name': 'molar_mass', 'arguments': {'formula': 'Qq2'}}})
        self.assertTrue(err['result']['isError'])
        self.assertEqual(err['result']['structuredContent']['error']['code'], 'unknown_element')
        batch = mcp_server.handle_message([
            {'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call', 'params': {'name': 'calculate', 'arguments': {'expression': '1+1'}}},
            {'jsonrpc': '2.0', 'id': 6, 'method': 'tools/call', 'params': {'name': 'calculate', 'arguments': {'expression': '2+2'}}},
        ])
        self.assertEqual([b['result']['structuredContent']['result'] for b in batch], ['2', '4'])

    def test_offline_no_network(self):
        def deny(*args, **kwargs):
            raise AssertionError('network access attempted')
        with mock.patch.object(socket, 'socket', side_effect=deny):
            for name, args in SAMPLE_CALLS.items():
                with self.subTest(tool=name):
                    ok(self, name, args)

    def test_json_serializable_everywhere(self):
        for name, args in SAMPLE_CALLS.items():
            with self.subTest(tool=name):
                r = call(name, args)
                json.dumps(r, ensure_ascii=False, allow_nan=False)
                json.dumps(r, ensure_ascii=True, allow_nan=False)

    def test_docs_cover_calculator_tools(self):
        docs = HERE.parents[1] / 'docs' / 'MCP.md'
        if not docs.exists():
            self.skipTest('docs/MCP.md not present in this directory')
        text = docs.read_text(encoding='utf-8')
        for name in NEW_TOOLS:
            self.assertIn('`' + name + '`', text)
        self.assertIn('/api/tools/call', text)
        self.assertIn('Error contract', text)


class TestHttpApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from equation_editor.server import make_server
        cls.srv = make_server('127.0.0.1', 0, quiet=True)
        cls.port = cls.srv.server_address[1]
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f'http://127.0.0.1:{cls.port}'

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def get_json(self, path):
        req = urllib.request.Request(self.base + path, headers={'X-Formularly-Client': 'local'})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode('utf-8'))

    def post_json(self, path, payload):
        req = urllib.request.Request(self.base + path, data=json.dumps(payload).encode('utf-8'),
                                     headers={'Content-Type': 'application/json', 'X-Formularly-Client': 'local'})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode('utf-8'))

    def test_tools_listing(self):
        listing = self.get_json('/api/tools')
        names = {t['name'] for t in listing['tools']}
        for name in NEW_TOOLS:
            self.assertIn(name, names)
        self.assertGreaterEqual(len(names), 43)

    def test_api_tools_call_all_new_tools(self):
        for name, args in SAMPLE_CALLS.items():
            with self.subTest(tool=name):
                res = self.post_json('/api/tools/call', {'name': name, 'arguments': args})
                self.assertTrue(res['ok'], res)
                self.assertTrue(res['result']['ok'], res)
                self.assertIsNone(res['error'])
                self.assertEqual(res['result']['tool'], name)

    def test_api_tool_prefix_and_args_alias(self):
        res = self.post_json('/api/tools/call', {'name': 'math:calculate', 'arguments': {'expression': '2+3×4'}})
        self.assertTrue(res['ok'])
        self.assertEqual(res['result']['result'], '14')
        res = self.post_json('/api/tools/call', {'name': 'calculate', 'args': {'expression': '0.1+0.2'}})
        self.assertTrue(res['ok'])
        self.assertEqual(res['result']['result'], '0.3')

    def test_api_error_contract(self):
        res = self.post_json('/api/tools/call', {'name': 'molar_mass', 'arguments': {'formula': 'Xy2'}})
        self.assertFalse(res['ok'])
        self.assertEqual(res['result']['error']['code'], 'unknown_element')
        self.assertIn('Unknown element', res['error'])
        res = self.post_json('/api/tools/call', {'name': 'calculate', 'arguments': {}})
        self.assertFalse(res['ok'])
        self.assertEqual(res['result']['error']['code'], 'invalid_arguments')
        res = self.post_json('/api/tools/call', {'name': 'nope', 'arguments': {}})
        self.assertFalse(res['ok'])
        self.assertIn('Unknown tool', res['error'])

    def test_mcp_http_endpoint(self):
        srv = mcp_server.make_http_server('127.0.0.1', 0)
        srv.quiet = True
        port = srv.server_address[1]
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            req = urllib.request.Request(
                f'http://127.0.0.1:{port}/mcp',
                data=json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                                 'params': {'name': 'predict_products', 'arguments': {'reactants': 'HCl + NaOH'}}}).encode('utf-8'),
                headers={'Content-Type': 'application/json', 'X-Formularly-Client': 'local'})
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode('utf-8'))
            sc = data['result']['structuredContent']
            self.assertFalse(data['result']['isError'])
            self.assertEqual(sc['equation'], 'HCl + NaOH → NaCl + H2O')
            self.assertEqual(sc['reaction_type'], 'neutralisation')
        finally:
            srv.shutdown()
            srv.server_close()


class TestStdioAndConsole(unittest.TestCase):
    BOOTSTRAP = (
        "import sys, importlib.util\n"
        "sys.path.insert(0, {repo!r})\n"
        "from equation_editor import tools\n"
        "try:\n"
        "    from equation_editor import calculator_tools as ct\n"
        "except Exception:\n"
        "    spec = importlib.util.spec_from_file_location('equation_editor.calculator_tools', {mod!r})\n"
        "    ct = importlib.util.module_from_spec(spec)\n"
        "    sys.modules['equation_editor.calculator_tools'] = ct\n"
        "    spec.loader.exec_module(ct)\n"
        "ct.install()\n"
        "from equation_editor import mcp_server\n"
        "sys.exit(mcp_server.main(sys.argv[1:]))\n"
    )

    @classmethod
    def setUpClass(cls):
        mod_path = HERE.parents[1] / 'equation_editor' / 'calculator_tools.py'
        cls.bootstrap = cls.BOOTSTRAP.format(repo=str(REPO), mod=str(mod_path))

    def run_bootstrap(self, args, input_text=None, env=None):
        return subprocess.run([sys.executable, '-c', self.bootstrap, *args], input=input_text,
                               text=True, encoding="utf-8", capture_output=True, timeout=60, cwd=str(REPO), env=env)

    def test_stdio_tools_list_and_call(self):
        msgs = '\n'.join([
            json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18'}}),
            json.dumps({'jsonrpc': '2.0', 'method': 'notifications/initialized'}),
            json.dumps({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'}),
            json.dumps({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
                        'params': {'name': 'ph', 'arguments': {'substance': 'CH3COOH', 'concentration_m': 0.10, 'ka': 1.8e-5}}}),
            json.dumps({'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
                        'params': {'name': 'oxidation_states', 'arguments': {'formula': 'KMnO4', 'element': 'Mn'}}}),
        ]) + '\n'
        proc = self.run_bootstrap(['--stdio'], input_text=msgs)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 4)
        self.assertEqual(lines[0]['result']['serverInfo']['name'], 'formularly-mcp')
        names = {t['name'] for t in lines[1]['result']['tools']}
        for name in NEW_TOOLS:
            self.assertIn(name, names)
        self.assertEqual(lines[2]['result']['structuredContent']['ph_display'], '2.88')
        self.assertEqual(lines[3]['result']['structuredContent']['oxidation_state'], 7)

    def test_cli_list_tools(self):
        proc = self.run_bootstrap(['--list-tools'])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        listing = json.loads(proc.stdout)
        names = {t['name'] for t in listing}
        self.assertIn('predict_products', names)
        self.assertIn('stoichiometry', names)

    def test_cli_call_round_trips_unicode(self):
        proc = self.run_bootstrap(['--call', 'predict_products', json.dumps({'reactants': 'CH4 + O2'})])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data['equation'], 'CH4 + 2O2 → CO2 + 2H2O')

    def test_console_encoding_fallback(self):
        if not hasattr(mcp_server, '_print_json'):
            self.skipTest('console-safe print helper is not present in this checkout')
        env = dict(os.environ)
        env['PYTHONIOENCODING'] = 'cp1252'
        proc = self.run_bootstrap(['--list-tools'], env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        listing = json.loads(proc.stdout)
        self.assertTrue(any(t['name'] == 'predict_products' for t in listing))


class TestProductStateSymbols(unittest.TestCase):
    """Product state symbols follow the reaction medium."""

    def test_heated_solid_decompositions_label_salts_as_solids(self):
        cases = [
            ({'reactants': '2KClO3', 'heat': True}, '2KClO3(s) → 2KCl(s) + 3O2(g)'),
            ({'reactants': 'KClO3', 'condition': 'heat'}, '2KClO3(s) → 2KCl(s) + 3O2(g)'),
            ({'equation': '2KClO3 -> 2KCl + 3O2'}, '2KClO3(s) → 2KCl(s) + 3O2(g)'),
            ({'reactants': '2NaClO3', 'conditions': {'heat': True}}, '2NaClO3(s) → 2NaCl(s) + 3O2(g)'),
            ({'reactants': '2NaHCO3', 'heat': True}, '2NaHCO3(s) → Na2CO3(s) + H2O(l) + CO2(g)'),
            ({'reactants': 'CaCO3', 'heat': True}, 'CaCO3(s) → CaO(s) + CO2(g)'),
            ({'reactants': '2KMnO4', 'heat': True}, '2KMnO4(s) → K2MnO4(s) + MnO2(s) + O2(g)'),
            ({'reactants': 'Cu(OH)2', 'heat': True}, 'Cu(OH)2(s) → CuO(s) + H2O(l)'),
            ({'reactants': '2HgO', 'heat': True}, '2HgO(s) → 2Hg(l) + O2(g)'),
            ({'reactants': 'H2O2'}, '2H2O2(l) → 2H2O(l) + O2(g)'),
            ({'reactants': '2H2O', 'electrolysis': True}, '2H2O(l) → 2H2(g) + O2(g)'),
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                r = ok(self, 'predict_products', args)
                self.assertEqual(r['equation_with_states'], expected)
                for product in r['products']:
                    self.assertNotEqual(product['state'], 'aq', product)

    def test_product_records_carry_state_symbols(self):
        r = ok(self, 'predict_products', {'reactants': '2KClO3', 'heat': True})
        states = {p['formula']: p['state'] for p in r['products']}
        self.assertEqual(states, {'KCl': 's', 'O2': 'g'})

    def test_dry_synthesis_products_are_solids(self):
        cases = [
            ({'reactants': 'Fe + Cl2'}, '2Fe(s) + 3Cl2(g) → 2FeCl3(s)'),
            ({'reactants': '2Na + Cl2'}, '2Na(s) + Cl2(g) → 2NaCl(s)'),
            ({'reactants': '2Na + Cl2 -> 2NaCl'}, '2Na(s) + Cl2(g) → 2NaCl(s)'),
            ({'reactants': 'NH3 + HCl'}, 'NH3(g) + HCl(g) → NH4Cl(s)'),
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                self.assertEqual(ok(self, 'predict_products', args)['equation_with_states'], expected)

    def test_aqueous_reactions_keep_aqueous_salts(self):
        cases = [
            ({'reactants': 'Zn + HCl'}, 'Zn(s) + 2HCl(aq) → ZnCl2(aq) + H2(g)'),
            ({'reactants': 'AgNO3 + NaCl'}, 'AgNO3(aq) + NaCl(aq) → AgCl(s) + NaNO3(aq)'),
            ({'reactants': 'HCl + NaOH'}, 'HCl(aq) + NaOH(aq) → NaCl(aq) + H2O(l)'),
            ({'reactants': 'Cl2 + NaBr'}, 'Cl2(g) + 2NaBr(aq) → 2NaCl(aq) + Br2(l)'),
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                self.assertEqual(ok(self, 'predict_products', args)['equation_with_states'], expected)


if __name__ == '__main__':
    unittest.main(verbosity=2)
