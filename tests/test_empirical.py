"""Tests for equation_editor.empirical (empirical and molecular formula engine)."""

from __future__ import annotations

import json
import math
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor import empirical as E  # noqa: E402

FIXTURES = json.loads((ROOT / 'tests' / 'fixtures.json').read_text(encoding='utf-8'))
WEIGHTS_FILE = json.loads((ROOT / 'data' / 'empirical-atomic-weights.json').read_text(encoding='utf-8'))
SOURCE_TEXT = (ROOT / 'equation_editor' / 'empirical.py').read_text(encoding='utf-8')

FN_MAP = {
    'analyzeFormula': E.analyze_formula,
    'molarMass': E.molar_mass,
    'percentComposition': E.percent_composition,
    'empiricalFormula': E.empirical_formula,
    'molecularFormula': E.molecular_formula,
    'combustionAnalysis': E.combustion_analysis,
    'combustionEquation': E.combustion_equation,
    'hydrateFormula': E.hydrate_formula,
    'hydrateWaterPercent': E.hydrate_water_percent,
    'formatFormula': E.format_formula,
    'formatFormulaUnicode': E.format_formula_unicode,
    'toLatex': E.to_latex,
}
SCALAR_FNS = {'molarMass', 'percentComposition', 'formatFormula', 'formatFormulaUnicode', 'toLatex'}


def approx_equal(a, b, tol=1e-5):
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


class BaseCase(unittest.TestCase):
    maxDiff = None

    def assertMatches(self, actual, expected, label='', where=''):
        if expected is None or isinstance(expected, (str, bool)):
            self.assertEqual(actual, expected, f'{label}: {where}')
            return
        if isinstance(expected, (int, float)) and not isinstance(expected, bool):
            self.assertIsInstance(actual, (int, float), f'{label}: {where} is not numeric')
            self.assertNotIsInstance(actual, bool, f'{label}: {where} is boolean')
            self.assertTrue(
                approx_equal(float(actual), float(expected)),
                f'{label}: {where} expected {expected}, got {actual}',
            )
            return
        if isinstance(expected, list):
            self.assertIsInstance(actual, list, f'{label}: {where} should be a list')
            self.assertEqual(len(actual), len(expected), f'{label}: {where} length')
            for index, value in enumerate(expected):
                self.assertMatches(actual[index], value, label, f'{where}[{index}]')
            return
        if isinstance(expected, dict):
            self.assertIsInstance(actual, dict, f'{label}: {where} should be a dict')
            for key, value in expected.items():
                self.assertIn(key, actual, f'{label}: missing {where}.{key}')
                self.assertMatches(actual[key], value, label, f'{where}.{key}')
            return
        self.assertEqual(actual, expected, f'{label}: {where}')

    def assertSteps(self, result, label):
        self.assertIsInstance(result.get('steps'), list, f'{label}: steps missing')
        self.assertGreater(len(result['steps']), 0, f'{label}: steps empty')
        for step in result['steps']:
            self.assertIsInstance(step.get('rule'), str, f'{label}: step rule')
            self.assertIsInstance(step.get('detail'), str, f'{label}: step detail')
            self.assertTrue(step['rule'] and step['detail'], f'{label}: empty step')
        self.assertIsInstance(result.get('summary'), str, f'{label}: summary')
        self.assertIsInstance(result.get('latex'), str, f'{label}: latex')
        self.assertTrue(result['latex'].startswith('\\ce{'), f'{label}: latex wrapper')
        json.dumps(result, ensure_ascii=False)


class AtomicWeightTests(BaseCase):
    def test_table_has_118_elements_matching_json(self):
        symbols = list(E.ATOMIC_WEIGHTS.keys())
        self.assertEqual(len(symbols), 118)
        self.assertEqual(len(WEIGHTS_FILE['elements']), 118)
        self.assertEqual(E.DATA_SOURCE['url'], WEIGHTS_FILE['url'])
        self.assertIn('CIAAW', WEIGHTS_FILE['source'])
        self.assertIn('2024', WEIGHTS_FILE['source'])
        for entry in WEIGHTS_FILE['elements']:
            symbol = entry['symbol']
            self.assertEqual(E.ATOMIC_WEIGHTS[symbol], entry['weight'], symbol)
            self.assertEqual(E.ELEMENT_NAMES[symbol], entry['name'], symbol)
            self.assertGreater(entry['weight'], 0, symbol)
        radioactive = sorted(e['symbol'] for e in WEIGHTS_FILE['elements'] if e.get('radioactive'))
        self.assertEqual(sorted(E.RADIOACTIVE_ELEMENTS), radioactive)
        self.assertEqual(E.ATOMIC_WEIGHTS['H'], 1.008)
        self.assertEqual(E.ATOMIC_WEIGHTS['C'], 12.011)
        self.assertEqual(E.ATOMIC_WEIGHTS['O'], 15.999)
        self.assertEqual(E.ATOMIC_WEIGHTS['Na'], 22.990)
        self.assertEqual(E.ATOMIC_WEIGHTS['Cl'], 35.45)
        self.assertEqual(E.ATOMIC_WEIGHTS['Ca'], 40.078)
        self.assertTrue(all(isinstance(v, float) for v in E.ATOMIC_WEIGHTS.values()))
        self.assertTrue(all(isinstance(v, str) and v for v in E.ELEMENT_NAMES.values()))
        self.assertAlmostEqual(E.WATER_MOLAR_MASS, 18.015)
        self.assertAlmostEqual(E.CARBON_DIOXIDE_MOLAR_MASS, 44.009)


class FixtureTests(BaseCase):
    def test_reference_fixture_cases(self):
        self.assertGreaterEqual(len(FIXTURES['cases']), 190)
        for index, item in enumerate(FIXTURES['cases']):
            label = item.get('name') or f"{item['fn']}#{index}"
            with self.subTest(label=label):
                fn = FN_MAP[item['fn']]
                result = fn(*item.get('args', []))
                actual = {'value': result} if item['fn'] in SCALAR_FNS else result
                self.assertMatches(actual, item['expect'], label)
                if item['fn'] not in SCALAR_FNS:
                    self.assertIsInstance(result.get('ok'), bool, label)
                    if result['ok']:
                        self.assertSteps(result, label)
                    else:
                        self.assertIsInstance(result.get('error'), str, label)
                    json.dumps(result, ensure_ascii=False)


class FormulaParsingTests(BaseCase):
    def test_nested_groups_hydrates_states_isotopes(self):
        self.assertEqual(E.analyze_formula('Ca(OH)2')['counts'], {'Ca': 1, 'O': 2, 'H': 2})
        self.assertEqual(E.analyze_formula('Ca(OH)2')['formula_unicode'], 'Ca(OH)₂')
        self.assertEqual(E.analyze_formula('Al2(SO4)3')['counts'], {'Al': 2, 'S': 3, 'O': 12})
        self.assertEqual(E.analyze_formula('K4[Fe(CN)6]')['counts'], {'K': 4, 'Fe': 1, 'C': 6, 'N': 6})
        self.assertEqual(E.analyze_formula('[Cu(NH3)4]SO4')['counts'], {'Cu': 1, 'N': 4, 'H': 12, 'S': 1, 'O': 4})
        hydrate = E.analyze_formula('CuSO4·5H2O')
        self.assertEqual(hydrate['counts'], {'Cu': 1, 'S': 1, 'O': 9, 'H': 10})
        self.assertEqual(hydrate['hydrate']['water_coefficient'], 5)
        self.assertEqual(hydrate['hydrate']['salt_coefficient'], 1)
        self.assertEqual(hydrate['formula_unicode'], 'CuSO₄·5H₂O')
        self.assertEqual(E.analyze_formula('CuSO4.5H2O')['formula_canonical'], 'CuSO4·5H2O')
        self.assertAlmostEqual(E.analyze_formula('\\ce{CuSO4·5H2O}')['molar_mass'], E.molar_mass('CuSO4·5H2O'))
        hemi = E.analyze_formula('2CaSO4·H2O')
        self.assertEqual(hemi['counts'], {'Ca': 2, 'S': 2, 'O': 9, 'H': 2})
        self.assertEqual(hemi['hydrate']['salt_coefficient'], 2)
        self.assertEqual(hemi['hydrate']['water_coefficient'], 1)
        self.assertEqual(E.analyze_formula('AgCl(s)')['phases'], ['s'])
        self.assertEqual(E.analyze_formula('AgCl(s)')['formula'], 'AgCl')
        self.assertEqual(E.analyze_formula('NaCl(aq)')['phases'], ['aq'])
        self.assertEqual(E.analyze_formula('H2O(l)')['phases'], ['l'])
        isotope = E.analyze_formula('^13C')
        self.assertTrue(isotope['ok'])
        self.assertEqual(isotope['molar_mass'], 12.011)
        self.assertEqual(isotope['isotopes'][0]['mass_number'], 13)
        self.assertEqual(len(isotope['warnings']), 1)
        self.assertEqual(E.analyze_formula('^13C', isotopeMasses={13: 13.003355})['molar_mass'], 13.003355)
        self.assertEqual(E.analyze_formula('^{13}C', isotope_masses={'13': 13.003355})['molar_mass'], 13.003355)

    def test_charge_notation_agrees_across_forms(self):
        for notation in ['Fe2+', 'Fe^2+', 'Fe^{2+}', 'Fe+2', 'Fe^{+2}']:
            with self.subTest(notation=notation):
                res = E.analyze_formula(notation)
                self.assertTrue(res['ok'], notation)
                self.assertEqual(res['charge'], 2, notation)
                self.assertEqual(res['counts'], {'Fe': 1}, notation)
                self.assertEqual(res['formula_canonical'], 'Fe^2+', notation)
                self.assertEqual(res['formula_unicode'], 'Fe²⁺', notation)
        for notation in ['Fe3+', 'Fe^3+', 'Fe^{3+}']:
            res = E.analyze_formula(notation)
            self.assertEqual(res['charge'], 3, notation)
            self.assertEqual(res['counts'], {'Fe': 1}, notation)
            self.assertEqual(res['formula_canonical'], 'Fe^3+', notation)
        self.assertEqual(E.analyze_formula('NH4+')['charge'], 1)
        self.assertEqual(E.analyze_formula('NH4+')['counts'], {'N': 1, 'H': 4})
        self.assertEqual(E.analyze_formula('MnO4^-')['charge'], -1)
        self.assertEqual(E.analyze_formula('MnO4^-')['counts'], {'Mn': 1, 'O': 4})
        self.assertEqual(E.analyze_formula('MnO4-')['charge'], -1)
        self.assertEqual(E.analyze_formula('SO4^2-')['charge'], -2)
        self.assertEqual(E.analyze_formula('SO42-')['charge'], -2)
        self.assertEqual(E.analyze_formula('SO42-')['counts'], {'S': 1, 'O': 4})
        self.assertEqual(E.analyze_formula('[Fe(CN)6]3-')['charge'], -3)
        self.assertEqual(E.analyze_formula('[Fe(CN)6]3-')['counts'], {'Fe': 1, 'C': 6, 'N': 6})
        self.assertEqual(E.analyze_formula('[Cu(NH3)4]2+')['charge'], 2)
        self.assertEqual(E.analyze_formula('Cr2O72-')['charge'], -2)
        self.assertEqual(E.analyze_formula('Cr2O72-')['counts'], {'Cr': 2, 'O': 7})
        self.assertEqual(E.analyze_formula('O2^2-')['charge'], -2)
        self.assertEqual(E.analyze_formula('O2^2-')['counts'], {'O': 2})
        self.assertEqual(E.analyze_formula('Hg22+')['charge'], 2)
        self.assertEqual(E.analyze_formula('Hg22+')['counts'], {'Hg': 2})
        self.assertEqual(E.analyze_formula('P2O74-')['charge'], -4)
        self.assertEqual(E.analyze_formula('PO43-')['charge'], -3)
        self.assertEqual(E.analyze_formula('CO32-')['charge'], -2)
        self.assertEqual(E.analyze_formula('ClO4-')['charge'], -1)
        self.assertEqual(E.analyze_formula('ClO4-')['counts'], {'Cl': 1, 'O': 4})

    def test_invalid_formulas_return_failure_objects(self):
        cases = [
            ('', 'EMPTY_FORMULA'),
            ('Xx', 'UNKNOWN_ELEMENT'),
            ('H2O(', 'BRACKET_MISMATCH'),
            ('Ca(OH]2', 'BRACKET_MISMATCH'),
            ('CuSO4·', 'INVALID_FORMULA'),
            ('C6H12O6)', 'BRACKET_MISMATCH'),
            ('H2O$', 'INVALID_CHARACTER'),
        ]
        for formula, code in cases:
            res = E.analyze_formula(formula)
            self.assertFalse(res['ok'], formula)
            self.assertEqual(res['code'], code, formula)
            self.assertIsInstance(res['error'], str)
        with self.assertRaises(E.FormulaError) as ctx:
            E.molar_mass('Xx')
        self.assertEqual(ctx.exception.code, 'UNKNOWN_ELEMENT')
        with self.assertRaises(E.FormulaError) as ctx:
            E.molar_mass('H2O(')
        self.assertEqual(ctx.exception.code, 'BRACKET_MISMATCH')
        with self.assertRaises(E.FormulaError):
            E.percent_composition('Xx')

    def test_molar_mass_and_percent_composition_reference_values(self):
        self.assertEqual(E.molar_mass('H2O'), 18.015)
        self.assertEqual(E.molar_mass('NaCl'), 58.44)
        self.assertEqual(f'{E.molar_mass("CaCO3"):.2f}', '100.09')
        self.assertEqual(f'{E.molar_mass("C6H12O6"):.2f}', '180.16')
        self.assertAlmostEqual(E.molar_mass('CuSO4·5H2O'), 249.677, places=6)
        h2o = E.percent_composition('H2O')
        self.assertEqual([row['symbol'] for row in h2o], ['H', 'O'])
        self.assertEqual(f'{h2o[0]["percent"]:.2f}', '11.19')
        self.assertEqual(f'{h2o[1]["percent"]:.2f}', '88.81')
        for formula in ['H2O', 'CaCO3', 'CuSO4·5H2O', 'C6H12O6', '(NH4)2SO4', 'Ca(OH)2']:
            total = sum(row['percent'] for row in E.percent_composition(formula))
            self.assertAlmostEqual(total, 100.0, places=6)
            analysis = E.analyze_formula(formula)
            self.assertTrue(analysis['ok'])
            self.assertAlmostEqual(analysis['molar_mass'], E.molar_mass(formula), places=6)

    def test_formatting_helpers(self):
        self.assertEqual(E.format_formula({'C': 1, 'H': 2, 'O': 1}), 'CH2O')
        self.assertEqual(E.format_formula({'P': 2, 'O': 5}), 'P2O5')
        self.assertEqual(E.format_formula({'O': 5, 'P': 2}, order='hill'), 'O5P2')
        self.assertEqual(E.format_formula({'C': 1, 'H': 4}, order='empirical'), 'CH4')
        self.assertEqual(E.format_formula({'C': 6, 'H': 12, 'O': 6}, order='empirical'), 'C6H12O6')
        self.assertEqual(E.format_formula({'Cl': 1, 'Na': 1}, order='preserve'), 'ClNa')
        self.assertEqual(E.format_formula_unicode('CuSO4·5H2O'), 'CuSO₄·5H₂O')
        self.assertEqual(E.format_formula_unicode('2CaSO4·H2O'), '2CaSO₄·H₂O')
        self.assertEqual(E.format_formula_unicode('Fe^2+'), 'Fe²⁺')
        self.assertEqual(E.format_formula_unicode('Ca(OH)2'), 'Ca(OH)₂')
        self.assertEqual(E.to_latex('MnO4^-'), '\\ce{MnO4^-}')
        with self.assertRaises(E.FormulaError) as ctx:
            E.format_formula({'C': 1.5})
        self.assertEqual(ctx.exception.code, 'INVALID_COUNT')
        with self.assertRaises(E.FormulaError) as ctx:
            E.format_formula({'Xx': 1})
        self.assertEqual(ctx.exception.code, 'UNKNOWN_ELEMENT')


class EmpiricalFormulaTests(BaseCase):
    def test_percent_masses_moles_and_text(self):
        reference = E.empirical_formula({'C': 40.0, 'H': 6.7, 'O': 53.3})
        self.assertTrue(reference['ok'])
        self.assertEqual(reference['empirical_formula'], 'CH2O')
        self.assertEqual(reference['formula'], 'CH2O')
        self.assertEqual(reference['formula_unicode'], 'CH₂O')
        self.assertEqual(reference['mode'], 'percent')
        self.assertEqual(reference['counts'], {'C': 1, 'H': 2, 'O': 1})
        self.assertEqual(reference['multiplier'], 1)
        self.assertAlmostEqual(reference['empirical_mass'], 30.026)
        self.assertEqual([d['count'] for d in reference['element_data']], [1, 2, 1])
        self.assertSteps(reference, 'CH2O')

        variants = [
            'C 40.0%, H 6.7%, O 53.3%',
            '40.0% C, 6.7% H, 53.3% O',
            'C: 40.0, H: 6.7, O: 53.3',
            'C 40.0% H 6.7% O 53.3%',
            'Carbon 40.0%, Hydrogen 6.7%, Oxygen 53.3%',
            '{"C":40.0,"H":6.7,"O":53.3}',
        ]
        for text in variants:
            with self.subTest(text=text):
                res = E.empirical_formula(text)
                self.assertTrue(res['ok'], text)
                self.assertEqual(res['empirical_formula'], 'CH2O', text)

        structured = [
            ({'C': 1.20, 'H': 0.20, 'O': 1.60}, {'unit': 'g'}),
            ({'C': 1200, 'H': 200, 'O': 1600}, {'unit': 'mg'}),
            ({'C': 0.0012, 'H': 0.0002, 'O': 0.0016}, {'unit': 'kg'}),
            ({'C': 0.100, 'H': 0.200, 'O': 0.100}, {'unit': 'mol'}),
            ({'C': 100, 'H': 200, 'O': 100}, {'unit': 'mmol'}),
            ({'C': 100000, 'H': 200000, 'O': 100000}, {'unit': 'umol'}),
            ([['C', 40.0, '%'], ['H', 6.7, '%'], ['O', 53.3, '%']], {}),
            ([{'element': 'C', 'percent': 40.0}, {'element': 'H', 'percent': 6.7}, {'element': 'O', 'percent': 53.3}], {}),
            ({'percent': {'C': 40.0, 'H': 6.7, 'O': 53.3}}, {}),
            ({'masses': {'C': 1.2, 'H': 0.2, 'O': 1.6}}, {}),
            ({'composition': {'C': 40.0, 'H': 6.7, 'O': 53.3}, 'unit': '%'}, {}),
        ]
        for data, options in structured:
            with self.subTest(data=data):
                res = E.empirical_formula(data, **options)
                self.assertTrue(res['ok'], data)
                self.assertEqual(res['empirical_formula'], 'CH2O', data)
        self.assertEqual(E.empirical_formula('1.20 g C, 0.20 g H, 1.60 g O')['empirical_formula'], 'CH2O')
        self.assertEqual(E.empirical_formula('0.100 mol C, 0.200 mol H, 0.100 mol O')['empirical_formula'], 'CH2O')

    def test_keyword_arguments(self):
        self.assertEqual(E.empirical_formula(C=40.0, H=6.7, O=53.3, unit='%')['formula'], 'CH2O')
        self.assertEqual(E.empirical_formula(C=1.20, H=0.20, O=1.60, unit='g')['formula'], 'CH2O')
        self.assertEqual(E.empirical_formula(C=100, H=200, O=100, unit='mmol')['formula'], 'CH2O')

    def test_multiplier_search_and_common_compounds(self):
        cases = [
            ({'Fe': 69.94, 'O': 30.06}, 'Fe2O3', 2),
            ({'P': 43.64, 'O': 56.36}, 'P2O5', 2),
            ({'C': 52.14, 'H': 13.13, 'O': 34.73}, 'C2H6O', 1),
            ({'N': 30.45, 'O': 69.55}, 'NO2', 1),
            ({'N': 36.85, 'O': 63.15}, 'N2O3', 2),
            ({'N': 25.94, 'O': 74.06}, 'N2O5', 2),
            ({'S': 40.05, 'O': 59.95}, 'SO3', 1),
            ({'Na': 39.34, 'Cl': 60.66}, 'NaCl', 1),
            ({'Ca': 40.04, 'C': 12.00, 'O': 47.96}, 'CaCO3', 1),
            ({'N': 26.17, 'H': 7.47, 'Cl': 66.36}, 'NH4Cl', 1),
            ({'C': 92.26, 'H': 7.74}, 'CH', 1),
            ({'C': 85.63, 'H': 14.37}, 'CH2', 1),
            ({'C': 1.0, 'H': 0.1259}, 'C2H3', 2),
            ({'C': 1.0, 'H': 0.1049}, 'C4H5', 4),
            ({'C': 1.0, 'H': 0.252}, 'CH3', 1),
            ({'C': 42.11, 'H': 6.48, 'O': 51.41}, 'C12H22O11', 11),
        ]
        for data, formula, multiplier in cases:
            with self.subTest(data=data):
                res = E.empirical_formula(data)
                self.assertTrue(res['ok'], data)
                self.assertEqual(res['empirical_formula'], formula, data)
                self.assertEqual(res['multiplier'], multiplier, data)
                analysis = E.analyze_formula(res['empirical_formula'])
                self.assertAlmostEqual(analysis['molar_mass'], res['empirical_mass'], places=6)
                total = sum(row['percent'] for row in res['percent_composition'])
                self.assertAlmostEqual(total, 100.0, places=6)

    def test_invariants_scaling_units_warnings(self):
        base = E.empirical_formula({'C': 40.0, 'H': 6.7, 'O': 53.3})
        scaled = E.empirical_formula({'C': 4.0, 'H': 0.67, 'O': 5.33}, unit='g')
        self.assertEqual(scaled['empirical_formula'], base['empirical_formula'])
        self.assertEqual(scaled['counts'], base['counts'])
        moles = E.empirical_formula({'C': 0.100, 'H': 0.200, 'O': 0.100}, unit='mol')
        mass = E.empirical_formula({'C': 1.2011, 'H': 0.2016, 'O': 1.5999}, unit='g')
        self.assertEqual(moles['empirical_formula'], mass['empirical_formula'])
        off_sum = E.empirical_formula({'C': 39.9, 'H': 6.7, 'O': 53.3})
        self.assertEqual(off_sum['empirical_formula'], 'CH2O')
        self.assertEqual(len(off_sum['warnings']), 1)
        duplicate = E.empirical_formula([['C', 20, '%'], ['C', 20, '%'], ['H', 6.7, '%'], ['O', 53.3, '%']])
        self.assertEqual(duplicate['empirical_formula'], 'CH2O')
        approximate = E.empirical_formula({'C': 40.0, 'H': 6.7, 'O': 53.3}, tolerance=0.001, allow_approximate=True)
        self.assertTrue(approximate['ok'])
        self.assertTrue(approximate['approximate'])
        self.assertEqual(approximate['empirical_formula'], 'CH2O')
        strict = E.empirical_formula({'C': 40.0, 'H': 6.7, 'O': 53.3}, tolerance=0.001)
        self.assertFalse(strict['ok'])
        self.assertEqual(strict['code'], 'NO_INTEGER_RATIO')
        self.assertEqual(strict['nearest_formula'], 'CH2O')

    def test_failures_are_explicit(self):
        cases = [
            ('', {}, 'EMPTY_INPUT'),
            ({}, {}, 'EMPTY_INPUT'),
            ({'Xx': 50, 'H': 50}, {}, 'UNKNOWN_ELEMENT'),
            ({'C': -5, 'H': 105}, {}, 'INVALID_VALUE'),
            ({'C': 0, 'H': 100}, {}, 'INVALID_VALUE'),
            ('C 40 g, H 6.7%', {}, 'MIXED_UNITS'),
            ('C 40 zz, H 60 zz', {}, 'UNKNOWN_UNIT'),
            ({'C': 40, 'H': 6.7, 'O': 53.3, 'unit': 'zz'}, {}, 'UNKNOWN_UNIT'),
            ({'C': 1.0, 'H': 0.1259}, {'maxMultiplier': 1, 'tolerance': 0.0001}, 'NO_INTEGER_RATIO'),
        ]
        for data, options, code in cases:
            with self.subTest(data=data):
                res = E.empirical_formula(data, **options)
                self.assertFalse(res['ok'], data)
                self.assertEqual(res['code'], code, data)
                self.assertIsInstance(res['error'], str)
                self.assertEqual(res['tool'], 'empirical_formula')


class MolecularFormulaTests(BaseCase):
    def test_molecular_formula_sources(self):
        glucose = E.molecular_formula('CH2O', 180.16)
        self.assertTrue(glucose['ok'])
        self.assertEqual(glucose['empirical_formula'], 'CH2O')
        self.assertEqual(glucose['molecular_formula'], 'C6H12O6')
        self.assertEqual(glucose['multiplier'], 6)
        self.assertEqual(glucose['formula_unicode'], 'C₆H₁₂O₆')
        self.assertSteps(glucose, 'glucose')
        self.assertAlmostEqual(E.molar_mass(glucose['molecular_formula']), glucose['formula_mass'], places=6)
        self.assertEqual(E.molecular_formula('CH', 78.11)['molecular_formula'], 'C6H6')
        self.assertEqual(E.molecular_formula('CH2O', 30.026)['molecular_formula'], 'CH2O')
        self.assertEqual(E.molecular_formula('C6H12O6', 180.156)['molecular_formula'], 'C6H12O6')
        self.assertEqual(E.molecular_formula('C2H6', 30.07)['molecular_formula'], 'C2H6')
        self.assertEqual(E.molecular_formula('S8', 256.52)['molecular_formula'], 'S8')
        self.assertEqual(E.molecular_formula('O2', 31.998)['molecular_formula'], 'O2')
        self.assertEqual(E.molecular_formula('CH2O, 180.16 g/mol')['molecular_formula'], 'C6H12O6')
        self.assertEqual(E.molecular_formula('CH2O', '180.16')['molecular_formula'], 'C6H12O6')
        self.assertEqual(E.molecular_formula({'C': 40, 'H': 6.7, 'O': 53.3, 'molar_mass': 180.16})['molecular_formula'], 'C6H12O6')
        self.assertEqual(E.molecular_formula('CH2O 180.16')['molecular_formula'], 'C6H12O6')
        self.assertEqual(E.molecular_formula({'empirical_formula': 'CH2O', 'molar_mass': 180.16})['molecular_formula'], 'C6H12O6')
        self.assertEqual(E.molecular_formula({'composition': {'C': 40, 'H': 6.7, 'O': 53.3}, 'molar_mass': 180.16})['molecular_formula'], 'C6H12O6')
        self.assertEqual(E.molecular_formula({'C': 40, 'H': 6.7, 'O': 53.3}, 180.16)['molecular_formula'], 'C6H12O6')
        self.assertEqual(E.molecular_formula('CH2O', molar_mass=180.16)['molecular_formula'], 'C6H12O6')
        self.assertEqual(E.molecular_formula(C=40, H=6.7, O=53.3, molar_mass=180.16)['molecular_formula'], 'C6H12O6')
        self.assertEqual(E.molecular_formula('NO3^-', 62.004)['molecular_formula'], 'NO3^-')
        self.assertEqual(E.molecular_formula('NH4^+', 18.039)['molecular_formula'], 'NH4^+')
        self.assertEqual(E.molecular_formula('CuSO4·5H2O', 249.677)['molecular_formula'], 'CuSO4·5H2O')

    def test_tolerances_and_failures(self):
        mismatch = E.molecular_formula('CH2O', 100.0)
        self.assertFalse(mismatch['ok'])
        self.assertEqual(mismatch['code'], 'MOLAR_MASS_MISMATCH')
        self.assertEqual(mismatch['nearest_multiplier'], 3)
        self.assertEqual(mismatch['nearest_formula'], 'C3H6O3')
        self.assertAlmostEqual(mismatch['deviation_percent'], 9.922, places=3)
        approx = E.molecular_formula('CH2O', 100.0, allow_approximate=True)
        self.assertTrue(approx['ok'])
        self.assertEqual(approx['molecular_formula'], 'C3H6O3')
        self.assertGreaterEqual(len(approx['warnings']), 1)
        self.assertEqual(E.molecular_formula('CH2O', 10.0)['code'], 'MOLAR_MASS_TOO_SMALL')
        self.assertEqual(E.molecular_formula('CH2O')['code'], 'MOLAR_MASS_REQUIRED')
        self.assertEqual(E.molecular_formula('NH4^+', 36.078)['code'], 'CHARGE_SCALING_UNSUPPORTED')
        self.assertEqual(E.molecular_formula('CuSO4·5H2O', 499.354)['code'], 'HYDRATE_SCALING_UNSUPPORTED')
        self.assertEqual(E.molecular_formula('CH2O', 180.16, tolerance_percent=0.001)['code'], 'MOLAR_MASS_MISMATCH')
        self.assertTrue(E.molecular_formula('CH2O', 180.16, tolerance_percent=0.01)['ok'])


def parse_equation_side(side):
    totals = {}
    for raw_term in side.split(' + '):
        term = raw_term.strip()
        match = re.match(r'^(\d+)(?=[A-Z])', term)
        coefficient = int(match.group(1)) if match else 1
        formula = term[match.end():] if match else term
        info = E.analyze_formula(formula)
        if not info['ok']:
            raise AssertionError(f'could not parse equation term {term}: {info}')
        for symbol, count in info['counts'].items():
            totals[symbol] = totals.get(symbol, 0) + coefficient * count
    return totals


class CombustionTests(BaseCase):
    def assertBalancedEquation(self, equation):
        self.assertIn(' → ', equation)
        left, right = equation.split(' → ')
        self.assertEqual(parse_equation_side(left), parse_equation_side(right), equation)

    def test_combustion_analysis_cases(self):
        glucose = E.combustion_analysis({'sample': 1.0, 'co2': 1.4657, 'h2o': 0.6, 'molar_mass': 180.16})
        self.assertTrue(glucose['ok'])
        self.assertEqual(glucose['empirical_formula'], 'CH2O')
        self.assertEqual(glucose['molecular_formula'], 'C6H12O6')
        self.assertEqual(glucose['multiplier'], 6)
        self.assertEqual(glucose['combustion_equation'], 'CH2O + O2 → CO2 + H2O')
        self.assertEqual(glucose['molecular_combustion_equation'], 'C6H12O6 + 6O2 → 6CO2 + 6H2O')
        self.assertBalancedEquation(glucose['combustion_equation'])
        self.assertBalancedEquation(glucose['molecular_combustion_equation'])
        self.assertSteps(glucose, 'combustion glucose')
        total = glucose['element_masses']['C'] + glucose['element_masses']['H'] + glucose['element_masses']['O']
        self.assertAlmostEqual(total, glucose['sample_mass'], places=9)
        methane = E.combustion_analysis({'sample': 0.1, 'co2': 0.2743, 'h2o': 0.2246})
        self.assertTrue(methane['ok'])
        self.assertEqual(methane['empirical_formula'], 'CH4')
        self.assertEqual(methane['oxygen_mass'], 0)

    def test_round_trip_from_known_formulas(self):
        for formula in ['CH4', 'C2H6O', 'C6H12O6', 'C8H18', 'C2H2', 'C6H6', 'C12H22O11']:
            with self.subTest(formula=formula):
                info = E.analyze_formula(formula)
                sample = 0.5000
                c = info['counts'].get('C', 0)
                h = info['counts'].get('H', 0)
                m_co2 = c * (E.ATOMIC_WEIGHTS['C'] + 2 * E.ATOMIC_WEIGHTS['O'])
                m_h2o = (h / 2) * (2 * E.ATOMIC_WEIGHTS['H'] + E.ATOMIC_WEIGHTS['O'])
                co2 = round(sample * m_co2 / info['molar_mass'], 6)
                h2o = round(sample * m_h2o / info['molar_mass'], 6)
                res = E.combustion_analysis({'sample': sample, 'co2': co2, 'h2o': h2o, 'molar_mass': info['molar_mass']})
                self.assertTrue(res['ok'], formula)
                self.assertEqual(res['formula'], formula)
                self.assertBalancedEquation(res['combustion_equation'])
                if res.get('molecular_combustion_equation'):
                    self.assertBalancedEquation(res['molecular_combustion_equation'])

    def test_combustion_options_text_and_failures(self):
        self.assertEqual(E.combustion_analysis('sample 0.1000 g, CO2 0.1463 g, H2O 0.0599 g')['empirical_formula'], 'CH2O')
        self.assertEqual(E.combustion_analysis('0.1000 g sample; 0.1463 g CO2; 0.0599 g H2O; molar mass 60.05 g/mol')['molecular_formula'], 'C2H4O2')
        self.assertEqual(E.combustion_analysis(sample=0.1, co2=0.1463, h2o=0.0599)['formula'], 'CH2O')
        mg = E.combustion_analysis({'sample': 1000, 'co2': 1465.7, 'h2o': 600, 'molar_mass': 180.16, 'unit': 'mg'})
        self.assertEqual(mg['molecular_formula'], 'C6H12O6')
        self.assertEqual(mg['sample_mass'], 1.0)
        consistent = E.combustion_analysis({'sample': 1.0, 'co2': 1.4657, 'h2o': 0.6, 'o2': 1.0657})
        self.assertTrue(consistent['o2_check']['consistent'])
        inconsistent = E.combustion_analysis({'sample': 1.0, 'co2': 1.4657, 'h2o': 0.6, 'o2': 1.0})
        self.assertFalse(inconsistent['o2_check']['consistent'])
        self.assertTrue(any('O2' in w for w in inconsistent['warnings']))
        direct_o = E.combustion_analysis({'sample': 0.1, 'co2': 0.1463, 'h2o': 0.0599, 'o_mass': 0.0533})
        self.assertFalse(direct_o['oxygen_by_difference'])
        self.assertEqual(direct_o['empirical_formula'], 'CH2O')
        failures = [
            ({'sample': 1.0, 'co2': 4.0, 'h2o': 0.5}, 'INCONSISTENT_MASSES'),
            ({'co2': 1.0, 'h2o': 0.5}, 'MISSING_SAMPLE_MASS'),
            ({'sample': 1.0}, 'MISSING_PRODUCT_MASS'),
            ({'sample': 1.0, 'co2': 1.4657, 'h2o': 0.6, 'molar_mass': 100.0}, 'MOLAR_MASS_MISMATCH'),
        ]
        for data, code in failures:
            with self.subTest(data=data):
                res = E.combustion_analysis(data)
                self.assertFalse(res['ok'], data)
                self.assertEqual(res['code'], code, data)
                self.assertEqual(res['tool'], 'combustion_analysis')

    def test_combustion_equations(self):
        expected = [
            ('CH4', 'CH4 + 2O2 → CO2 + 2H2O'),
            ('C2H5OH', 'C2H5OH + 3O2 → 2CO2 + 3H2O'),
            ('C6H12O6', 'C6H12O6 + 6O2 → 6CO2 + 6H2O'),
            ('C8H18', '2C8H18 + 25O2 → 16CO2 + 18H2O'),
            ('C2H2', '2C2H2 + 5O2 → 4CO2 + 2H2O'),
            ('CH2O', 'CH2O + O2 → CO2 + H2O'),
            ('C2H4O2', 'C2H4O2 + 2O2 → 2CO2 + 2H2O'),
            ('C', 'C + O2 → CO2'),
            ('H2', '2H2 + O2 → 2H2O'),
            ('C6H6', '2C6H6 + 15O2 → 12CO2 + 6H2O'),
            ('C12H22O11', 'C12H22O11 + 12O2 → 12CO2 + 11H2O'),
        ]
        for formula, equation in expected:
            with self.subTest(formula=formula):
                res = E.combustion_equation(formula)
                self.assertTrue(res['ok'], formula)
                self.assertEqual(res['equation'], equation, formula)
                self.assertBalancedEquation(res['equation'])
        self.assertEqual(E.combustion_equation('H2O')['code'], 'NO_OXYGEN_CONSUMPTION')
        self.assertEqual(E.combustion_equation('H2O2')['code'], 'NO_OXYGEN_CONSUMPTION')
        self.assertEqual(E.combustion_equation('NaCl')['code'], 'UNSUPPORTED_ELEMENT')
        self.assertEqual(E.combustion_equation('CH4+')['code'], 'CHARGED_SPECIES')


class HydrateTests(BaseCase):
    def test_hydrate_formula_and_water_content(self):
        copper = E.hydrate_formula({'anhydrous': 'CuSO4', 'anhydrous_mass': 0.6393, 'water_mass': 0.3607})
        self.assertTrue(copper['ok'])
        self.assertEqual(copper['formula'], 'CuSO4·5H2O')
        self.assertEqual(copper['salt_coefficient'], 1)
        self.assertEqual(copper['water_coefficient'], 5)
        self.assertEqual(copper['water_per_salt'], 5)
        self.assertAlmostEqual(copper['molar_mass'], 249.677, places=6)
        self.assertAlmostEqual(copper['water_percent'], 36.076610981, places=6)
        self.assertEqual(copper['formula_unicode'], 'CuSO₄·5H₂O')
        self.assertSteps(copper, 'hydrate copper')
        self.assertEqual(E.hydrate_formula({'anhydrous': 'CuSO4', 'water_percent': 36.08})['formula'], 'CuSO4·5H2O')
        self.assertEqual(E.hydrate_formula({'anhydrous': 'MgSO4', 'water_percent': 51.17})['formula'], 'MgSO4·7H2O')
        self.assertEqual(E.hydrate_formula({'anhydrous': 'BaCl2', 'anhydrous_mass': 0.85, 'water_mass': 0.15})['formula'], 'BaCl2·2H2O')
        hemi = E.hydrate_formula({'anhydrous': 'CaSO4', 'anhydrous_mass': 0.9, 'water_mass': 0.0596})
        self.assertEqual(hemi['formula'], '2CaSO4·H2O')
        self.assertEqual(hemi['salt_coefficient'], 2)
        self.assertEqual(hemi['water_coefficient'], 1)
        self.assertEqual(hemi['water_per_salt'], 0.5)
        self.assertAlmostEqual(hemi['water_percent'], 6.206012753, places=6)
        self.assertEqual(E.hydrate_formula('CuSO4, 36.08% water')['formula'], 'CuSO4·5H2O')
        self.assertEqual(E.hydrate_formula('CuSO4: 0.6393 g anhydrous, 0.3607 g water')['formula'], 'CuSO4·5H2O')
        self.assertEqual(E.hydrate_formula('1.000 g hydrate, 0.6393 g anhydrous, CuSO4')['formula'], 'CuSO4·5H2O')
        self.assertEqual(E.hydrate_formula({'anhydrous': 'CuSO4', 'hydrate_mass': 1000, 'anhydrous_mass': 639.3, 'unit': 'mg'})['formula'], 'CuSO4·5H2O')
        self.assertEqual(E.hydrate_formula({'anhydrous': 'CuSO4', 'hydrate_mass': 1.0, 'water_mass': 0.3607})['formula'], 'CuSO4·5H2O')
        self.assertEqual(E.hydrate_formula(anhydrous='CuSO4', water_percent=36.08)['formula'], 'CuSO4·5H2O')

        for formula, pct, wc, sc in [
            ('CuSO4·5H2O', 36.076610981, 5, 1),
            ('MgSO4·7H2O', 51.165272289, 7, 1),
            ('BaCl2·2H2O', 14.75067551, 2, 1),
            ('Na2CO3·10H2O', 62.959131608, 10, 1),
            ('2CaSO4·H2O', 6.206012753, 1, 2),
        ]:
            with self.subTest(formula=formula):
                res = E.hydrate_water_percent(formula)
                self.assertTrue(res['ok'], formula)
                self.assertAlmostEqual(res['water_percent'], pct, places=6)
                self.assertEqual(res['water_coefficient'], wc, formula)
                self.assertEqual(res['salt_coefficient'], sc, formula)
                self.assertEqual(res['formula_canonical'], formula, formula)
                self.assertSteps(res, formula)
        self.assertEqual(E.hydrate_water_percent('CuSO4')['code'], 'NOT_A_HYDRATE')

    def test_hydrate_failures(self):
        cases = [
            ({'anhydrous': 'CuSO4'}, 'MISSING_DATA'),
            ({'anhydrous': 'CuSO4', 'water_percent': 36.08, 'anhydrous_mass': 0.6393}, 'AMBIGUOUS_INPUT'),
            ({'anhydrous': 'CuSO4·5H2O', 'water_percent': 36.08}, 'ANHYDROUS_FORMULA_REQUIRED'),
            ({'anhydrous': 'CaSO4', 'anhydrous_mass': 0.9, 'water_mass': 0.1}, 'NON_INTEGER_HYDRATE'),
            ({'anhydrous': 'CuSO4', 'water_percent': 0}, 'INVALID_VALUE'),
            ({'anhydrous': 'CuSO4', 'water_percent': 100}, 'INVALID_VALUE'),
            ({'anhydrous': 'CuSO4', 'hydrate_mass': 0.5, 'anhydrous_mass': 0.6}, 'INVALID_VALUE'),
            ({'water_percent': 36.08}, 'MISSING_FORMULA'),
        ]
        for data, code in cases:
            with self.subTest(data=data):
                res = E.hydrate_formula(data)
                self.assertFalse(res['ok'], data)
                self.assertEqual(res['code'], code, data)
                self.assertEqual(res['tool'], 'hydrate_formula')


class SourceAndProseTests(unittest.TestCase):
    def test_module_uses_only_standard_library_and_no_dynamic_execution(self):
        self.assertNotIn('eval(', SOURCE_TEXT)
        self.assertNotIn('exec(', SOURCE_TEXT)
        self.assertNotIn('subprocess', SOURCE_TEXT)
        self.assertNotIn('requests', SOURCE_TEXT)
        self.assertNotIn('urllib', SOURCE_TEXT)
        self.assertNotIn('socket', SOURCE_TEXT)
        imports = set()
        for line in SOURCE_TEXT.splitlines():
            match = re.match(r'^(?:from|import)\s+([A-Za-z_][A-Za-z0-9_]*)', line)
            if match:
                imports.add(match.group(1))
        self.assertTrue(imports <= {'json', 'math', 're', 'typing', '__future__'}, f'unexpected imports: {imports}')

    def test_js_module_is_dependency_free(self):
        js = (ROOT / 'app' / 'js' / 'core' / 'empirical.js').read_text(encoding='utf-8')
        self.assertNotIn('eval(', js)
        self.assertNotIn('new Function', js)
        self.assertNotIn('require(', js)
        self.assertNotIn("from 'node:", js)
        self.assertNotIn('fetch(', js)
        imports = re.findall(r"^import\s+.*?from\s+['\"]([^'\"]+)['\"];", js, re.M)
        self.assertEqual(imports, ['./atomic-weights-data.js'])
        self.assertIn('CIAAW Abridged Standard Atomic Weights 2024', js)

    def test_documentation_cites_sources_and_years(self):
        for text in (SOURCE_TEXT, json.dumps(WEIGHTS_FILE)):
            self.assertIn('CIAAW', text)
            self.assertIn('2024', text)


if __name__ == '__main__':
    unittest.main()
