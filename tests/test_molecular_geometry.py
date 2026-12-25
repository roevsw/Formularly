#!/usr/bin/env python3
"""Unit tests for molecular_geometry.py (run with python3 -m unittest)."""
import json
import math
import os
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from equation_editor import molecular_geometry as mg  # noqa: E402


VALID_SPECIES = [
    'H2O', 'CH4', 'NH3', 'CO2', 'BF3', 'SO2', 'SO3', 'O3', 'NO3-', 'CO3^2-',
    'SO4^2-', 'PO4^3-', 'NH4+', 'H3O+', 'PCl5', 'SF6', 'SF4', 'ClF3', 'XeF2',
    'XeF4', 'BrF5', 'IF7', 'XeF6', 'NO2-', 'NO2', 'NO', 'ClO2', 'CO', 'N2',
    'O2', 'F2', 'HF', 'H2S', 'OF2', 'NF3', 'PCl3', 'PH3', 'H2', 'BeCl2',
    'BCl3', 'AlCl3', 'SiCl4', 'CH3Cl', 'CCl4', 'SO2Cl2', 'COCl2', 'CH2O',
    'HOF', 'HOCl', 'Cl2O', 'SOCl2', 'SO2F2', 'XeO3', 'XeO4', 'IF5', 'ClO3-',
    'ClO4-', 'I3-', 'ICl4-', 'ICl2-', 'IBr2-', 'ClF2+', 'BrF2+', 'XeF5-',
    'N3^-', 'N3-', 'O2^-', 'O2^2-', 'H2O2', 'N2H4', 'C2H6', 'C2H4', 'C2H2', 'HCN',
    'CH3OH', 'C2H5OH', 'CH3OCH3', 'HCOOH', 'CH3COOH', 'CH3COO-', 'C6H6',
    'H2CO3', 'HNO3', 'H2SO3', 'H2SO4', 'H3PO4', 'HClO4', 'CH3NH2', 'CH3CHO',
    'CH3COCH3', 'S2O3^2-', 'H2C2O4', 'CO(NH2)2', 'Cl-', 'Na+', 'H2O(g)',
    'SO4^{2-}', 'CH2Cl2', 'CHCl3', 'BF4-', 'AlF6^3-', 'HClO2', 'HClO3',
    'HBrO2', 'HBrO3', 'HBrO4', 'HIO3', 'HIO4', 'HNO2', 'H3PO3', 'H3PO2',
    'H2SeO4', 'H2SeO3', 'NH2OH', 'HCO3-', 'HSO4-', 'HSO3-', 'H2PO4-',
    'HPO4^2-', 'OH-', 'HBr', 'HI',
    'HIO2', 'H3BO3', 'H4SiO4', 'H3AsO4',
]


class TestData(unittest.TestCase):
    def test_elements_complete(self):
        self.assertEqual(len(mg.ELEMENTS), 118)
        zs = [mg.ELEMENTS[s]['z'] for s in mg.ELEMENTS]
        self.assertEqual(zs, list(range(1, 119)))
        self.assertEqual(mg.ELEMENTS['H']['name'], 'Hydrogen')
        self.assertEqual(mg.ELEMENTS['O']['z'], 8)
        self.assertEqual(mg.ELEMENTS['Og']['z'], 118)
        self.assertEqual(mg.ELEMENTS['H']['valenceElectrons'], 1)
        self.assertEqual(mg.ELEMENTS['C']['valenceElectrons'], 4)
        self.assertEqual(mg.ELEMENTS['Xe']['valenceElectrons'], 8)
        self.assertEqual(mg.ELEMENTS['Fe']['mainGroup'], False)
        self.assertEqual(mg.ELEMENTS['O']['electronegativity'], 3.44)
        self.assertTrue(mg.ELEMENTS['Cl']['mainGroup'])
        self.assertIsNone(mg.ELEMENTS['He']['electronegativity'])

    def test_geometry_tables(self):
        for d in range(1, 8):
            self.assertIn(str(d), mg.ELECTRON_GEOMETRIES)
            rec = mg.ELECTRON_GEOMETRIES[str(d)]
            self.assertEqual(len(rec['directions']), d)
            for vec in rec['directions']:
                self.assertAlmostEqual(math.sqrt(sum(x * x for x in vec)), 1.0, places=6)
        self.assertEqual(mg.SHAPES['4-2']['notation'], 'AX2E2')
        self.assertEqual(mg.SHAPES['4-2']['name'], 'bent')
        self.assertEqual(mg.SHAPES['5-1']['name'], 'seesaw')
        self.assertEqual(mg.SHAPES['6-2']['name'], 'square planar')
        for key, shape in mg.SHAPES.items():
            d, lp = [int(x) for x in key.split('-')]
            self.assertEqual(len(shape['bondSlots']) + len(shape['loneSlots']), d)
            self.assertEqual(len(shape['loneSlots']), lp)

    def test_shared_json_matches_js_module(self):
        with open(os.path.join(ROOT, 'equation_editor', 'geometry_data.json'), encoding='utf-8') as fh:
            json_data = json.load(fh)
        self.assertEqual(json_data, mg.GEOMETRY_DATA)
        with open(os.path.join(ROOT, 'app', 'js', 'core', 'geometry_data.js'), encoding='utf-8') as fh:
            js_text = fh.read()
        start = js_text.index('{')
        end = js_text.rindex('}') + 1
        js_data = json.loads(js_text[start:end])
        self.assertEqual(js_data, json_data)

    def test_templates_are_valid(self):
        for tmpl in mg.TEMPLATES:
            charge = int(tmpl['charge'])
            suffix = '' if charge == 0 else (('+' if charge > 0 else '-') if abs(charge) == 1 else '^' + str(abs(charge)) + ('+' if charge > 0 else '-'))
            res = mg.analyze_molecule(tmpl['formula'] + suffix)
            self.assertTrue(res['ok'], (tmpl['name'], res.get('error')))
            self.assertTrue(res['multiCenter'])
            self.assertEqual(res['formalChargeSum'], tmpl['charge'])
            counts = {}
            for atom in res['atoms']:
                counts[atom['element']] = counts.get(atom['element'], 0) + 1
            parsed = mg.parse_formula(tmpl['formula'])
            self.assertEqual(counts, parsed['composition'])

    def test_template_lookup_ambiguous_is_explicit(self):
        res = mg.analyze_molecule('C2H6O')
        self.assertFalse(res['ok'])
        self.assertIn('ambiguous', res['error'])
        self.assertIn('C2H5OH', res['error'])
        self.assertIn('CH3OCH3', res['error'])
        self.assertTrue(mg.analyze_molecule('C2H5OH')['ok'])
        self.assertTrue(mg.analyze_molecule('CH3OCH3')['ok'])
        for ambiguous_formula in ['C2H4O', 'C2H4O2', 'C3H6O', 'CH4N2O']:
            res = mg.analyze_molecule(ambiguous_formula)
            self.assertFalse(res['ok'], ambiguous_formula)
            self.assertIn('ambiguous', res['error'], ambiguous_formula)
        self.assertEqual(mg.analyze_molecule('CH3CHO')['templateName'], 'acetaldehyde')
        self.assertEqual(mg.analyze_molecule('CH3COOH')['templateName'], 'acetic acid')
        self.assertEqual(mg.analyze_molecule('CH3COCH3')['templateName'], 'acetone')
        self.assertEqual(mg.analyze_molecule('CO(NH2)2')['templateName'], 'urea')


class TestParsing(unittest.TestCase):
    def test_charge_notations(self):
        cases = {
            'SO4^2-': ('SO4', -2, {'S': 1, 'O': 4}),
            'SO4^{2-}': ('SO4', -2, {'S': 1, 'O': 4}),
            'SO4 2-': ('SO4', -2, {'S': 1, 'O': 4}),
            'SO4-2': ('SO4', -2, {'S': 1, 'O': 4}),
            'SO42-': ('SO4', -2, {'S': 1, 'O': 4}),
            'NH4+': ('NH4', 1, {'N': 1, 'H': 4}),
            'H3O+': ('H3O', 1, {'H': 3, 'O': 1}),
            'MnO4^-': ('MnO4', -1, {'Mn': 1, 'O': 4}),
            'Fe2+': ('Fe', 2, {'Fe': 1}),
            'Fe^2+': ('Fe', 2, {'Fe': 1}),
            'Fe^{2+}': ('Fe', 2, {'Fe': 1}),
            'O2^-': ('O2', -1, {'O': 2}),
            'O2-': ('O', -2, {'O': 1}),
            'I3-': ('I3', -1, {'I': 3}),
            'Cr2O72-': ('Cr2O7', -2, {'Cr': 2, 'O': 7}),
            'PO43-': ('PO4', -3, {'P': 1, 'O': 4}),
            'Hg22+': ('Hg2', 2, {'Hg': 2}),
            'O22-': ('O2', -2, {'O': 2}),
            'CH3COO-': ('CH3COO', -1, {'C': 2, 'H': 3, 'O': 2}),
            'Ca(OH)2': ('Ca(OH)2', 0, {'Ca': 1, 'O': 2, 'H': 2}),
            '[Cu(NH3)4]^2+': ('[Cu(NH3)4]', 2, {'Cu': 1, 'N': 4, 'H': 12}),
            'NaCl(aq)': ('NaCl', 0, {'Na': 1, 'Cl': 1}),
        }
        for text, (formula, charge, comp) in cases.items():
            res = mg.parse_formula(text)
            self.assertTrue(res['ok'], (text, res))
            self.assertEqual(res['formula'], formula, text)
            self.assertEqual(res['charge'], charge, text)
            self.assertEqual(res['composition'], comp, text)

    def test_invalid_inputs_are_reported(self):
        for text in ['', '   ', 'CuSO4·5H2O', 'Xx2', '2H2O', 'H2O)', 'C6H6(', 'A', 'NaCl(s']:
            res = mg.parse_formula(text)
            self.assertFalse(res['ok'], text)
            self.assertTrue(res['error'], text)

    def test_valence_electron_counts(self):
        expected = {
            'H2O': 8, 'CH4': 8, 'CO2': 16, 'NH3': 8, 'NH4+': 8, 'OH-': 8,
            'SO4^2-': 32, 'PO4^3-': 32, 'NO3-': 24, 'CO3^2-': 24, 'O3': 18,
            'SF6': 48, 'PCl5': 40, 'XeF4': 36, 'BF3': 24, 'ClO4-': 32,
            'H3O+': 8, 'N2': 10, 'O2': 12, 'CO': 10, 'NO': 11, 'NO2': 17,
            'I3-': 22, 'S2O3^2-': 32, 'C6H6': 30, 'N3^-': 16, 'N3-': 8,
        }
        for formula, value in expected.items():
            res = mg.count_valence_electrons(formula)
            self.assertTrue(res['ok'], formula)
            self.assertEqual(res['totalValenceElectrons'], value, formula)
            self.assertEqual(sum(b['subtotal'] for b in res['breakdown']) - res['charge'], value)

    def test_non_main_group_errors(self):
        for formula in ['Fe^2+', 'MnO4^-', 'Cr2O72-', 'CuSO4']:
            res = mg.analyze_molecule(formula)
            self.assertFalse(res['ok'], formula)
            self.assertTrue(res['error'])


class TestSingleCenterGeometry(unittest.TestCase):
    TABLE = [
        ('H2O', 'AX2E2', 'bent', 'tetrahedral', 'sp3', 2, True),
        ('CH4', 'AX4', 'tetrahedral', 'tetrahedral', 'sp3', 0, False),
        ('NH3', 'AX3E1', 'trigonal pyramidal', 'tetrahedral', 'sp3', 1, True),
        ('CO2', 'AX2', 'linear', 'linear', 'sp', 0, False),
        ('BF3', 'AX3', 'trigonal planar', 'trigonal planar', 'sp2', 0, False),
        ('SO2', 'AX2E1', 'bent', 'trigonal planar', 'sp2', 1, True),
        ('SO3', 'AX3', 'trigonal planar', 'trigonal planar', 'sp2', 0, False),
        ('O3', 'AX2E1', 'bent', 'trigonal planar', 'sp2', 1, True),
        ('NO3-', 'AX3', 'trigonal planar', 'trigonal planar', 'sp2', 0, False),
        ('CO3^2-', 'AX3', 'trigonal planar', 'trigonal planar', 'sp2', 0, False),
        ('SO4^2-', 'AX4', 'tetrahedral', 'tetrahedral', 'sp3', 0, False),
        ('PO4^3-', 'AX4', 'tetrahedral', 'tetrahedral', 'sp3', 0, False),
        ('ClO4-', 'AX4', 'tetrahedral', 'tetrahedral', 'sp3', 0, False),
        ('ClO3-', 'AX3E1', 'trigonal pyramidal', 'tetrahedral', 'sp3', 1, True),
        ('NH4+', 'AX4', 'tetrahedral', 'tetrahedral', 'sp3', 0, False),
        ('H3O+', 'AX3E1', 'trigonal pyramidal', 'tetrahedral', 'sp3', 1, True),
        ('PCl5', 'AX5', 'trigonal bipyramidal', 'trigonal bipyramidal', 'sp3d', 0, False),
        ('SF6', 'AX6', 'octahedral', 'octahedral', 'sp3d2', 0, False),
        ('SF4', 'AX4E1', 'seesaw', 'trigonal bipyramidal', 'sp3d', 1, True),
        ('ClF3', 'AX3E2', 'T-shaped', 'trigonal bipyramidal', 'sp3d', 2, True),
        ('XeF2', 'AX2E3', 'linear', 'trigonal bipyramidal', 'sp3d', 3, False),
        ('XeF4', 'AX4E2', 'square planar', 'octahedral', 'sp3d2', 2, False),
        ('BrF5', 'AX5E1', 'square pyramidal', 'octahedral', 'sp3d2', 1, True),
        ('IF7', 'AX7', 'pentagonal bipyramidal', 'pentagonal bipyramidal', 'sp3d3', 0, False),
        ('XeF6', 'AX6E1', 'pentagonal pyramidal', 'pentagonal bipyramidal', 'sp3d3', 1, True),
        ('NO2-', 'AX2E1', 'bent', 'trigonal planar', 'sp2', 1, True),
        ('NO2', 'AX2E1', 'bent', 'trigonal planar', 'sp2', 0, True),
        ('NO', 'AX1E1', 'linear', 'linear', 'sp', 1, True),
        ('ClO2', 'AX2E1', 'bent', 'trigonal planar', 'sp2', 1, True),
        ('CO', 'AX1E1', 'linear', 'linear', 'sp', 1, True),
        ('N2', 'AX1E1', 'linear', 'linear', 'sp', 1, False),
        ('O2', 'AX1E2', 'linear', 'trigonal planar', 'sp2', 2, False),
        ('F2', 'AX1E3', 'linear', 'tetrahedral', 'sp3', 3, False),
        ('HF', 'AX1E3', 'linear', 'tetrahedral', 'sp3', 3, True),
        ('H2S', 'AX2E2', 'bent', 'tetrahedral', 'sp3', 2, True),
        ('OF2', 'AX2E2', 'bent', 'tetrahedral', 'sp3', 2, True),
        ('NF3', 'AX3E1', 'trigonal pyramidal', 'tetrahedral', 'sp3', 1, True),
        ('PCl3', 'AX3E1', 'trigonal pyramidal', 'tetrahedral', 'sp3', 1, True),
        ('PH3', 'AX3E1', 'trigonal pyramidal', 'tetrahedral', 'sp3', 1, True),
        ('BeCl2', 'AX2', 'linear', 'linear', 'sp', 0, False),
        ('BCl3', 'AX3', 'trigonal planar', 'trigonal planar', 'sp2', 0, False),
        ('AlCl3', 'AX3', 'trigonal planar', 'trigonal planar', 'sp2', 0, False),
        ('SiCl4', 'AX4', 'tetrahedral', 'tetrahedral', 'sp3', 0, False),
        ('CH3Cl', 'AX4', 'tetrahedral', 'tetrahedral', 'sp3', 0, True),
        ('CH2Cl2', 'AX4', 'tetrahedral', 'tetrahedral', 'sp3', 0, True),
        ('CHCl3', 'AX4', 'tetrahedral', 'tetrahedral', 'sp3', 0, True),
        ('CCl4', 'AX4', 'tetrahedral', 'tetrahedral', 'sp3', 0, False),
        ('SO2Cl2', 'AX4', 'tetrahedral', 'tetrahedral', 'sp3', 0, True),
        ('COCl2', 'AX3', 'trigonal planar', 'trigonal planar', 'sp2', 0, True),
        ('CH2O', 'AX3', 'trigonal planar', 'trigonal planar', 'sp2', 0, True),
        ('HOF', 'AX2E2', 'bent', 'tetrahedral', 'sp3', 2, True),
        ('HOCl', 'AX2E2', 'bent', 'tetrahedral', 'sp3', 2, True),
        ('Cl2O', 'AX2E2', 'bent', 'tetrahedral', 'sp3', 2, True),
        ('SOCl2', 'AX3E1', 'trigonal pyramidal', 'tetrahedral', 'sp3', 1, True),
        ('SO2F2', 'AX4', 'tetrahedral', 'tetrahedral', 'sp3', 0, True),
        ('XeO3', 'AX3E1', 'trigonal pyramidal', 'tetrahedral', 'sp3', 1, True),
        ('XeO4', 'AX4', 'tetrahedral', 'tetrahedral', 'sp3', 0, False),
        ('IF5', 'AX5E1', 'square pyramidal', 'octahedral', 'sp3d2', 1, True),
        ('XeF5-', 'AX5E2', 'pentagonal planar', 'pentagonal bipyramidal', 'sp3d3', 2, False),
        ('I3-', 'AX2E3', 'linear', 'trigonal bipyramidal', 'sp3d', 3, False),
        ('ICl4-', 'AX4E2', 'square planar', 'octahedral', 'sp3d2', 2, False),
        ('ICl2-', 'AX2E3', 'linear', 'trigonal bipyramidal', 'sp3d', 3, False),
        ('IBr2-', 'AX2E3', 'linear', 'trigonal bipyramidal', 'sp3d', 3, False),
        ('ClF2+', 'AX2E2', 'bent', 'tetrahedral', 'sp3', 2, True),
        ('BrF2+', 'AX2E2', 'bent', 'tetrahedral', 'sp3', 2, True),
        ('N3^-', 'AX2', 'linear', 'linear', 'sp', 0, False),
        ('N3-', 'monatomic', 'monatomic', 'monatomic', None, 4, False),
        ('O2^-', 'AX1E2', 'linear', 'trigonal planar', 'sp2', 2, False),
        ('O2^2-', 'AX1E3', 'linear', 'tetrahedral', 'sp3', 3, False),
        ('H2', 'AX1', 'linear', 'linear', 's', 0, False),
        ('BF4-', 'AX4', 'tetrahedral', 'tetrahedral', 'sp3', 0, False),
        ('AlF6^3-', 'AX6', 'octahedral', 'octahedral', 'sp3d2', 0, False),
    ]

    def test_table(self):
        for formula, notation, geom, eg, hyb, lp, polar in self.TABLE:
            res = mg.analyze_molecule(formula)
            self.assertTrue(res['ok'], (formula, res.get('error')))
            self.assertFalse(res['multiCenter'], formula)
            self.assertEqual(res['vseprNotation'], notation, formula)
            self.assertEqual(res['molecularGeometry'], geom, formula)
            self.assertEqual(res['electronGeometry'], eg, formula)
            self.assertEqual(res['hybridization'], hyb, formula)
            self.assertEqual(res['lonePairs'], lp, formula)
            self.assertEqual(res['polarity']['polar'], polar, formula)
            self.assertEqual(res['formalChargeSum'], res['charge'], formula)

    def test_reference_bond_angles(self):
        expected = {
            'H2O': [104.5], 'NH3': [107.0], 'CH4': [109.5], 'CO2': [180],
            'BF3': [120], 'SO2': [119.0], 'O3': [116.8], 'H2S': [92.1],
            'H3O+': [113.0], 'NH4+': [109.5], 'PCl5': [90, 120, 180],
            'SF6': [90, 180], 'SF4': [173.1, 101.6], 'ClF3': [87.5],
            'XeF2': [180], 'XeF4': [90], 'BrF5': [84.8], 'IF7': [72, 90, 180],
            'NO2': [134.1], 'NO2-': [115.4], 'ClO2': [117.5],
            'PH3': [93.5], 'NF3': [102.5], 'PCl3': [100.3], 'OF2': [],
            'SO4^2-': [109.5], 'PO4^3-': [109.5], 'CO3^2-': [120],
            'NO3-': [120], 'ClO4-': [109.5],
        }
        for formula, angles in expected.items():
            res = mg.analyze_molecule(formula)
            self.assertTrue(res['ok'], formula)
            self.assertEqual(res['bondAngles']['reference'], angles, formula)


class TestLewisAndResonance(unittest.TestCase):
    def test_water_lewis(self):
        res = mg.analyze_molecule('H2O')
        o = res['atoms'][0]
        self.assertEqual(o['element'], 'O')
        self.assertEqual(o['lonePairs'], 2)
        self.assertEqual(o['formalCharge'], 0)
        self.assertEqual(o['electronCount'], 8)
        self.assertTrue(o['octetSatisfied'])
        self.assertEqual([b['order'] for b in res['bonds']], [1, 1])
        self.assertEqual(res['totalValenceElectrons'], 8)
        self.assertEqual(res['steps'][0], 'Count valence electrons: H 1 x 2 + O 6 x 1 = 8.')

    def test_co_triple_bond_and_formal_charges(self):
        res = mg.analyze_molecule('CO')
        self.assertEqual(res['bonds'][0]['order'], 3)
        self.assertEqual(res['atoms'][0]['formalCharge'], -1)
        self.assertEqual(res['atoms'][1]['formalCharge'], 1)
        self.assertEqual(res['atoms'][0]['lonePairs'], 1)
        self.assertEqual(res['atoms'][1]['lonePairs'], 1)
        self.assertEqual(res['polarity']['negativeEnd'], 'C')
        self.assertTrue(res['polarity']['polar'])

    def test_co2_double_bonds(self):
        res = mg.analyze_molecule('CO2')
        self.assertEqual([b['order'] for b in res['bonds']], [2, 2])
        self.assertEqual([a['formalCharge'] for a in res['atoms']], [0, 0, 0])
        self.assertFalse(res['polarity']['polar'])

    def test_bf3_incomplete_octet(self):
        res = mg.analyze_molecule('BF3')
        b = res['atoms'][0]
        self.assertEqual(b['element'], 'B')
        self.assertEqual(b['electronCount'], 6)
        self.assertFalse(b['octetSatisfied'])
        self.assertEqual([a['formalCharge'] for a in res['atoms']], [0, 0, 0, 0])
        self.assertTrue(any('incomplete octet' in w for w in res['warnings']))
        self.assertFalse(res['polarity']['polar'])

    def test_resonance_structures(self):
        cases = {
            'O3': (2, 1.5, 0),
            'NO2-': (2, 1.5, -1),
            'NO3-': (3, 4 / 3, -1),
            'CO3^2-': (3, 4 / 3, -2),
            'SO4^2-': (6, 1.5, -2),
            'PO4^3-': (4, 1.25, -3),
            'ClO3-': (3, 5 / 3, -1),
            'ClO4-': (4, 1.75, -1),
            'NO2': (2, 1.5, 0),
        }
        for formula, (count, avg, charge) in cases.items():
            res = mg.analyze_molecule(formula)
            self.assertTrue(res['ok'], formula)
            self.assertEqual(res['resonance']['count'], count, formula)
            self.assertEqual(res['resonance']['equivalent'], count > 1, formula)
            avg_orders = [b['order'] for b in res['resonance']['averageBondOrders']]
            for order in avg_orders:
                self.assertAlmostEqual(order, avg, places=3, msg=formula)
            if count > 1:
                self.assertEqual(len(res['resonance']['structures']), count, formula)
                for struct in res['resonance']['structures']:
                    self.assertEqual(sum(struct['formalCharges']), charge, formula)
                    self.assertEqual(len(struct['bondOrders']), len(res['bonds']), formula)

    def test_single_structure_has_no_resonance_entries(self):
        res = mg.analyze_molecule('CH4')
        self.assertEqual(res['resonance']['count'], 1)
        self.assertFalse(res['resonance']['equivalent'])
        self.assertEqual(res['resonance']['structures'], [])

    def test_hypervalent_and_radicals(self):
        sf6 = mg.analyze_molecule('SF6')
        self.assertEqual(len(sf6['bonds']), 6)
        self.assertEqual(sf6['atoms'][0]['electronCount'], 12)
        self.assertTrue(sf6['atoms'][0]['octetSatisfied'])
        pcl5 = mg.analyze_molecule('PCl5')
        self.assertEqual(len(pcl5['bonds']), 5)
        self.assertEqual(pcl5['atoms'][0]['electronCount'], 10)
        no2 = mg.analyze_molecule('NO2')
        self.assertEqual(no2['unpairedElectrons'], 1)
        self.assertEqual(no2['atoms'][0]['unpairedElectrons'], 1)
        self.assertEqual(no2['vseprNotation'], 'AX2E1')
        self.assertEqual(no2['molecularGeometry'], 'bent')
        self.assertTrue(any('unpaired electron' in w for w in no2['warnings']))
        clo2 = mg.analyze_molecule('ClO2')
        self.assertEqual(clo2['unpairedElectrons'], 1)
        self.assertTrue(clo2['polarity']['polar'])
        self.assertEqual(clo2['molecularGeometry'], 'bent')

    def test_ions_and_hypervalent_anions(self):
        i3 = mg.analyze_molecule('I3-')
        self.assertEqual(i3['centralAtom'], 'I')
        self.assertEqual(i3['vseprNotation'], 'AX2E3')
        self.assertEqual(i3['lonePairs'], 3)
        self.assertEqual(i3['atoms'][0]['formalCharge'], -1)
        icl4 = mg.analyze_molecule('ICl4-')
        self.assertEqual(icl4['centralAtom'], 'I')
        self.assertEqual(icl4['molecularGeometry'], 'square planar')
        self.assertEqual(icl4['lonePairs'], 2)
        self.assertEqual(icl4['formalChargeSum'], -1)
        bf4 = mg.analyze_molecule('BF4-')
        self.assertEqual(bf4['molecularGeometry'], 'tetrahedral')
        self.assertEqual(bf4['atoms'][0]['formalCharge'], -1)
        self.assertEqual(bf4['formalChargeSum'], -1)
        alf6 = mg.analyze_molecule('AlF6^3-')
        self.assertEqual(alf6['molecularGeometry'], 'octahedral')
        self.assertEqual(alf6['atoms'][0]['formalCharge'], -3)
        self.assertEqual(alf6['formalChargeSum'], -3)


class TestPolarity(unittest.TestCase):
    def test_symmetric_species_nonpolar(self):
        for formula in ['H2', 'N2', 'O2', 'F2', 'CO2', 'CS2', 'CH4', 'CCl4', 'CF4',
                        'BF3', 'BCl3', 'SO3', 'CO3^2-', 'NO3-', 'SO4^2-', 'PO4^3-',
                        'ClO4-', 'NH4+', 'PCl5', 'SF6', 'XeF2', 'XeF4', 'IF7', 'I3-',
                        'ICl4-', 'C2H2', 'C2H4', 'C2H6', 'C6H6', 'O2^-', 'O2^2-']:
            res = mg.analyze_molecule(formula)
            self.assertTrue(res['ok'], formula)
            self.assertFalse(res['polarity']['polar'], (formula, res['polarity']))

    def test_polar_species_and_direction(self):
        cases = {
            'H2O': 'central O',
            'NH3': 'central N',
            'HF': 'central F',
            'HCl': 'central Cl',
            'SO2': 'terminal O',
            'O3': 'terminal O',
            'H2S': 'central S',
            'CH3Cl': 'terminal Cl',
            'CH2Cl2': 'terminal Cl',
            'CHCl3': 'terminal Cl',
            'CO': 'central C',
            'NO': 'terminal O',
            'NO2': 'terminal O',
            'NO2-': 'terminal O',
            'ClO2': 'central Cl',
            'OF2': 'terminal F',
            'NF3': 'terminal F',
            'PCl3': 'terminal Cl',
            'PH3': 'central P',
            'SF4': 'terminal F',
            'ClF3': 'terminal F',
            'BrF5': 'terminal F',
            'H3O+': 'central O',
            'ClO3-': 'terminal O',
            'SO2Cl2': 'terminal O',
            'COCl2': 'terminal O',
            'CH2O': 'terminal O',
            'SOCl2': 'terminal O',
            'XeF6': 'terminal F',
        }
        for formula, direction in cases.items():
            res = mg.analyze_molecule(formula)
            self.assertTrue(res['ok'], formula)
            self.assertTrue(res['polarity']['polar'], (formula, res['polarity']))
            self.assertIn(direction, res['polarity']['direction'], formula)
            self.assertIsNotNone(res['polarity']['negativeEnd'], formula)

    def test_bond_dipole_character(self):
        res = mg.analyze_molecule('H2O')
        for bd in res['polarity']['bondDipoles']:
            self.assertEqual(bd['character'], 'polar covalent')
            self.assertAlmostEqual(bd['deltaEN'], 1.24, places=2)
        res = mg.analyze_molecule('CH4')
        for bd in res['polarity']['bondDipoles']:
            self.assertEqual(bd['character'], 'nonpolar covalent')
        res = mg.analyze_molecule('NaCl')
        self.assertEqual(res['polarity']['bondDipoles'][0]['character'], 'ionic')


class TestTemplates(unittest.TestCase):
    def check_sites(self, res, expected):
        self.assertTrue(res['ok'], res.get('error'))
        self.assertTrue(res['multiCenter'], res['formula'])
        got = [(s['element'], s['molecularGeometry'], s['hybridization']) for s in res['sites']]
        self.assertEqual(got, expected, res['formula'])

    def test_multi_centre_sites_and_polarity(self):
        self.check_sites(mg.analyze_molecule('C2H4'), [('C', 'trigonal planar', 'sp2')] * 2)
        self.assertFalse(mg.analyze_molecule('C2H4')['polarity']['polar'])
        self.assertEqual(mg.analyze_molecule('C2H4')['bondAngles']['reference'], [117.4, 121.3])
        self.check_sites(mg.analyze_molecule('C2H2'), [('C', 'linear', 'sp')] * 2)
        self.assertFalse(mg.analyze_molecule('C2H2')['polarity']['polar'])
        self.check_sites(mg.analyze_molecule('C2H6'), [('C', 'tetrahedral', 'sp3')] * 2)
        self.assertFalse(mg.analyze_molecule('C2H6')['polarity']['polar'])
        self.check_sites(mg.analyze_molecule('HCN'), [('C', 'linear', 'sp')])
        self.assertTrue(mg.analyze_molecule('HCN')['polarity']['polar'])
        self.assertEqual(mg.analyze_molecule('HCN')['bondAngles']['reference'], [180])
        self.check_sites(mg.analyze_molecule('H2O2'), [('O', 'bent', 'sp3')] * 2)
        self.assertTrue(mg.analyze_molecule('H2O2')['polarity']['polar'])
        self.assertEqual(mg.analyze_molecule('H2O2')['bondAngles']['reference'], [94.8])
        self.check_sites(mg.analyze_molecule('N2H4'), [('N', 'trigonal pyramidal', 'sp3')] * 2)
        self.check_sites(mg.analyze_molecule('CH3OH'), [('C', 'tetrahedral', 'sp3'), ('O', 'bent', 'sp3')])
        self.check_sites(mg.analyze_molecule('C2H5OH'),
                         [('C', 'tetrahedral', 'sp3'), ('C', 'tetrahedral', 'sp3'), ('O', 'bent', 'sp3')])
        self.check_sites(mg.analyze_molecule('CH3OCH3'),
                         [('C', 'tetrahedral', 'sp3'), ('O', 'bent', 'sp3'), ('C', 'tetrahedral', 'sp3')])
        self.check_sites(mg.analyze_molecule('HCOOH'), [('C', 'trigonal planar', 'sp2'), ('O', 'bent', 'sp3')])
        self.check_sites(mg.analyze_molecule('CH3COOH'),
                         [('C', 'tetrahedral', 'sp3'), ('C', 'trigonal planar', 'sp2'), ('O', 'bent', 'sp3')])
        self.check_sites(mg.analyze_molecule('CH3NH2'), [('C', 'tetrahedral', 'sp3'), ('N', 'trigonal pyramidal', 'sp3')])
        self.check_sites(mg.analyze_molecule('CH3CHO'), [('C', 'tetrahedral', 'sp3'), ('C', 'trigonal planar', 'sp2')])
        self.check_sites(mg.analyze_molecule('CH3COCH3'),
                         [('C', 'tetrahedral', 'sp3'), ('C', 'trigonal planar', 'sp2'), ('C', 'tetrahedral', 'sp3')])
        self.check_sites(mg.analyze_molecule('H2CO3'),
                         [('C', 'trigonal planar', 'sp2'), ('O', 'bent', 'sp3'), ('O', 'bent', 'sp3')])
        self.check_sites(mg.analyze_molecule('HNO3'), [('N', 'trigonal planar', 'sp2'), ('O', 'bent', 'sp3')])
        self.check_sites(mg.analyze_molecule('H2SO3'),
                         [('S', 'trigonal pyramidal', 'sp3'), ('O', 'bent', 'sp3'), ('O', 'bent', 'sp3')])
        self.check_sites(mg.analyze_molecule('H2SO4'),
                         [('S', 'tetrahedral', 'sp3'), ('O', 'bent', 'sp3'), ('O', 'bent', 'sp3')])
        self.check_sites(mg.analyze_molecule('H3PO4'),
                         [('P', 'tetrahedral', 'sp3'), ('O', 'bent', 'sp3'), ('O', 'bent', 'sp3'), ('O', 'bent', 'sp3')])
        self.check_sites(mg.analyze_molecule('HClO4'), [('Cl', 'tetrahedral', 'sp3'), ('O', 'bent', 'sp3')])
        self.check_sites(mg.analyze_molecule('H2C2O4'),
                         [('C', 'trigonal planar', 'sp2'), ('C', 'trigonal planar', 'sp2'),
                          ('O', 'bent', 'sp3'), ('O', 'bent', 'sp3')])
        self.check_sites(mg.analyze_molecule('CO(NH2)2'),
                         [('C', 'trigonal planar', 'sp2'), ('N', 'trigonal pyramidal', 'sp3'),
                          ('N', 'trigonal pyramidal', 'sp3')])
        self.check_sites(mg.analyze_molecule('S2O3^2-'), [('S', 'tetrahedral', 'sp3')])

    def test_oxoacid_connectivity(self):
        # The acidic hydrogen must be attached to oxygen, not to the central atom.
        cases = {
            'HClO2': [('Cl', 'bent', 'sp3'), ('O', 'bent', 'sp3')],
            'HClO3': [('Cl', 'trigonal pyramidal', 'sp3'), ('O', 'bent', 'sp3')],
            'HBrO3': [('Br', 'trigonal pyramidal', 'sp3'), ('O', 'bent', 'sp3')],
            'HIO3': [('I', 'trigonal pyramidal', 'sp3'), ('O', 'bent', 'sp3')],
            'HBrO4': [('Br', 'tetrahedral', 'sp3'), ('O', 'bent', 'sp3')],
            'HIO4': [('I', 'tetrahedral', 'sp3'), ('O', 'bent', 'sp3')],
            'HNO2': [('N', 'bent', 'sp2'), ('O', 'bent', 'sp3')],
            'H3PO3': [('P', 'tetrahedral', 'sp3'), ('O', 'bent', 'sp3'), ('O', 'bent', 'sp3')],
            'H3PO2': [('P', 'tetrahedral', 'sp3'), ('O', 'bent', 'sp3')],
            'H2SeO4': [('Se', 'tetrahedral', 'sp3'), ('O', 'bent', 'sp3'), ('O', 'bent', 'sp3')],
            'H2SeO3': [('Se', 'trigonal pyramidal', 'sp3'), ('O', 'bent', 'sp3'), ('O', 'bent', 'sp3')],
            'NH2OH': [('N', 'trigonal pyramidal', 'sp3'), ('O', 'bent', 'sp3')],
            'HCO3-': [('C', 'trigonal planar', 'sp2'), ('O', 'bent', 'sp3')],
            'HSO4-': [('S', 'tetrahedral', 'sp3'), ('O', 'bent', 'sp3')],
            'HSO3-': [('S', 'trigonal pyramidal', 'sp3'), ('O', 'bent', 'sp3')],
            'H2PO4-': [('P', 'tetrahedral', 'sp3'), ('O', 'bent', 'sp3'), ('O', 'bent', 'sp3')],
            'HPO4^2-': [('P', 'tetrahedral', 'sp3'), ('O', 'bent', 'sp3')],
        }
        for formula, expected in cases.items():
            res = mg.analyze_molecule(formula)
            self.check_sites(res, expected)
            self.assertTrue(res['polarity']['polar'], formula)
            # Every H has one neighbour; P-H bonds are expected only in H3PO3 and H3PO2.
            non_oxygen_expected = {'H3PO3': ('P', 1), 'H3PO2': ('P', 2), 'NH2OH': ('N', 2)}.get(formula, ('', 0))
            non_oxygen_count = 0
            for atom in res['atoms']:
                if atom['element'] == 'H':
                    neighbours = [b['a'] if b['b'] == atom['index'] else b['b']
                                  for b in res['bonds'] if atom['index'] in (b['a'], b['b'])]
                    self.assertEqual(len(neighbours), 1, formula)
                    partner = res['atoms'][neighbours[0]]['element']
                    if partner != 'O':
                        self.assertEqual(partner, non_oxygen_expected[0], formula)
                        non_oxygen_count += 1
            self.assertEqual(non_oxygen_count, non_oxygen_expected[1], formula)

    def test_template_resonance(self):
        bz = mg.analyze_molecule('C6H6')
        self.assertEqual(bz['resonance']['count'], 2)
        self.assertEqual(len(bz['sites']), 6)
        ring_orders = [b['averageOrder'] for b in bz['bonds'] if b['a'] < 6 and b['b'] < 6]
        self.assertEqual(ring_orders, [1.5] * 6)
        self.assertEqual(bz['bondAngles']['reference'], [120])
        ac = mg.analyze_molecule('CH3COO-')
        self.assertEqual(ac['resonance']['count'], 2)
        self.assertEqual(ac['formalChargeSum'], -1)
        self.assertEqual(sorted([b['averageOrder'] for b in ac['bonds'] if b['b'] in (2, 3)]), [1.5, 1.5])
        hno3 = mg.analyze_molecule('HNO3')
        self.assertEqual(hno3['resonance']['count'], 2)
        self.assertEqual(hno3['bondAngles']['reference'], [120])
        thio = mg.analyze_molecule('S2O3^2-')
        self.assertEqual(thio['resonance']['count'], 3)
        self.assertAlmostEqual([b['averageOrder'] for b in thio['bonds'] if b['b'] in (2, 3, 4)][0], 4 / 3, places=3)
        self.assertEqual(thio['bondAngles']['reference'], [])

    def test_ambiguous_isomer_formula(self):
        res = mg.analyze_molecule('C2H6O')
        self.assertFalse(res['ok'])
        self.assertIn('ambiguous', res['error'])
        self.assertEqual(mg.analyze_molecule('C2H5OH')['templateName'], 'ethanol')
        self.assertEqual(mg.analyze_molecule('CH3OCH3')['templateName'], 'dimethyl ether')


class TestTemplateChargeKeys(unittest.TestCase):
    def test_charge_is_part_of_the_template_key(self):
        self.assertEqual(mg.analyze_molecule('HCO3-')['templateName'], 'bicarbonate')
        self.assertEqual(mg.analyze_molecule('HSO4-')['templateName'], 'bisulfate')
        self.assertEqual(mg.analyze_molecule('H2PO4-')['templateName'], 'dihydrogen phosphate')
        self.assertEqual(mg.analyze_molecule('HPO4^2-')['templateName'], 'hydrogen phosphate')
        self.assertEqual(mg.analyze_molecule('S2O3^2-')['templateName'], 'thiosulfate')
        for neutral in ['HCO3', 'HSO4', 'H2PO4', 'HPO4', 'CH3COO', 'S2O3']:
            res = mg.analyze_molecule(neutral)
            self.assertFalse(res['ok'], neutral)
            self.assertIn('error', res, neutral)


class TestInvariants(unittest.TestCase):
    def test_all_valid_species_invariants(self):
        for formula in VALID_SPECIES:
            res = mg.analyze_molecule(formula)
            self.assertTrue(res['ok'], (formula, res.get('error')))
            text = json.dumps(res, ensure_ascii=True)
            self.assertEqual(json.loads(text), res)
            self.assertNotIn('NaN', text)
            self.assertNotIn('Infinity', text)
            self.assertEqual(res['formalChargeSum'], res['charge'], formula)
            self.assertEqual(sum(a['formalCharge'] for a in res['atoms']), res['charge'], formula)
            n = len(res['atoms'])
            bos = [0] * n
            nbr = [0] * n
            for bond in res['bonds']:
                self.assertGreaterEqual(bond['a'], 0)
                self.assertLess(bond['a'], n)
                self.assertGreaterEqual(bond['b'], 0)
                self.assertLess(bond['b'], n)
                self.assertIn(bond['order'], (1, 2, 3, 4))
                bos[bond['a']] += bond['order']
                bos[bond['b']] += bond['order']
                nbr[bond['a']] += 1
                nbr[bond['b']] += 1
            for i, atom in enumerate(res['atoms']):
                el = atom['element']
                val = mg.ELEMENTS[el]['valenceElectrons']
                self.assertIsNotNone(val, (formula, el))
                self.assertEqual(atom['bondOrderSum'], bos[i], (formula, i))
                self.assertEqual(atom['bondingDomains'], nbr[i], (formula, i))
                self.assertEqual(atom['electronCount'], 2 * bos[i] + 2 * atom['lonePairs'] + atom['unpairedElectrons'], (formula, i))
                self.assertEqual(atom['formalCharge'], val - (2 * atom['lonePairs'] + atom['unpairedElectrons']) - bos[i], (formula, i))
                expected_domains = nbr[i] + atom['lonePairs'] + (1 if atom['lonePairs'] == 0 and atom['unpairedElectrons'] > 0 else 0)
                self.assertEqual(atom['electronDomains'], expected_domains, (formula, i))
                self.assertEqual(atom['octetSatisfied'], mg._octet_satisfied(el, atom['electronCount']), (formula, i))
            self.assertTrue(res['steps'], formula)
            self.assertIsInstance(res['warnings'], list, formula)
            self.assertIn('\\mathrm{', res['latex'], formula)
            self.assertTrue(res['ce'].startswith('\\ce{'), formula)
            self.assertIsNotNone(res['polarity']['polar'], formula)

    def test_error_results_are_well_formed(self):
        for formula in ['Fe^2+', 'MnO4^-', 'CuSO4·5H2O', 'Xx2', 'C2H6O', 'NH4Cl', 'P4', 'S8', 'C60', '']:
            res = mg.analyze_molecule(formula)
            self.assertFalse(res['ok'], formula)
            self.assertIsInstance(res['error'], str, formula)
            self.assertTrue(res['error'], formula)

    def test_charge_conservation_in_resonance_forms(self):
        for formula in ['O3', 'NO2-', 'NO3-', 'CO3^2-', 'SO4^2-', 'PO4^3-', 'ClO3-', 'ClO4-', 'NO2', 'CH3COO-', 'HNO3', 'C6H6', 'S2O3^2-']:
            res = mg.analyze_molecule(formula)
            self.assertTrue(res['ok'], formula)
            for struct in res['resonance']['structures']:
                self.assertEqual(sum(struct['formalCharges']), res['charge'], formula)


class TestFormatting(unittest.TestCase):
    def test_latex_and_ce(self):
        cases = {
            'H2O': ('\\mathrm{H_2O}', '\\ce{H2O}'),
            'CO2': ('\\mathrm{CO_2}', '\\ce{CO2}'),
            'SO4^2-': ('\\mathrm{SO_4^{2-}}', '\\ce{SO4^2-}'),
            'NH4+': ('\\mathrm{NH_4^{+}}', '\\ce{NH4+}'),
            'MnO4^-': ('\\mathrm{MnO_4^{-}}', '\\ce{MnO4-}'),
            'I3-': ('\\mathrm{I_3^{-}}', '\\ce{I3-}'),
            'Fe^{2+}': ('\\mathrm{Fe^{2+}}', '\\ce{Fe^2+}'),
        }
        for formula, (latex, ce) in cases.items():
            self.assertEqual(mg.to_latex(formula), latex, formula)
            self.assertEqual(mg.to_ce(formula), ce, formula)
            res = mg.analyze_molecule(formula)
            if res['ok']:
                self.assertEqual(res['latex'], latex, formula)
                self.assertEqual(res['ce'], ce, formula)
        self.assertIsNone(mg.to_latex('Xx'))

    def test_report_text(self):
        report = mg.format_report('H2O')
        self.assertIn('H2O: 8 valence electrons', report)
        self.assertIn('bent', report)
        self.assertIn('104.5 deg', report)
        self.assertIn('polar', report)
        self.assertNotIn('None', report)
        self.assertNotIn('null', report)
        lewis = mg.format_lewis_text(mg.analyze_molecule('H2O'))
        self.assertIn('O1: 2 lone pair(s)', lewis)
        self.assertIn('O1-H2 (single)', lewis)
        self.assertEqual(mg.format_summary('CH4'), 'CH4: tetrahedral (AX4), sp3, 109.5 deg, nonpolar')
        self.assertEqual(mg.format_summary('SO4^2-'), 'SO4^2-: tetrahedral (AX4), sp3, 109.5 deg, nonpolar')
        self.assertIn('multi-centre', mg.format_summary('C2H4'))
        self.assertIn('Error:', mg.format_report('Fe^2+'))
        self.assertIn('bent', mg.format_report('H2O'))


class TestCrossLanguageParity(unittest.TestCase):
    SPECIES = VALID_SPECIES + ['Fe^2+', 'MnO4^-', 'C2H6O', 'NH4Cl', 'CuSO4·5H2O', '']

    @classmethod
    def _node(cls):
        return os.environ.get('NODE_BIN') or shutil.which('node') or shutil.which('nodejs')

    def test_python_and_js_agree(self):
        node = self._node()
        if not node:
            self.skipTest('node executable not on PATH')
        script = (
            "import * as m from './app/js/core/molecular_geometry.js';"
            "const sp = JSON.parse(process.argv[1]);"
            "process.stdout.write(JSON.stringify(sp.map(s => ({res: m.analyzeMolecule(s), report: m.formatReport(s), lewis: m.formatLewisText(s), summary: m.formatSummary(s), latex: m.toLatex(s), ce: m.toCe(s)}))));"
        )
        proc = subprocess.run([node, '--input-type=module', '-e', script, json.dumps(self.SPECIES)],
                              cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        js_out = json.loads(proc.stdout)
        self.assertEqual(len(js_out), len(self.SPECIES))

        def compare(a, b, path):
            if isinstance(a, dict) and isinstance(b, dict):
                self.assertEqual(set(a.keys()), set(b.keys()), path)
                for key in a:
                    compare(a[key], b[key], path + '/' + str(key))
            elif isinstance(a, list) and isinstance(b, list):
                self.assertEqual(len(a), len(b), path)
                for i, (x, y) in enumerate(zip(a, b)):
                    compare(x, y, path + f'[{i}]')
            elif isinstance(a, (int, float)) and not isinstance(a, bool) and isinstance(b, (int, float)) and not isinstance(b, bool):
                self.assertAlmostEqual(a, b, places=9, msg=path)
            else:
                self.assertEqual(a, b, path)

        for formula, js in zip(self.SPECIES, js_out):
            py_res = mg.analyze_molecule(formula)
            compare(py_res, js['res'], formula)
            self.assertEqual(mg.format_report(formula), js['report'], formula)
            self.assertEqual(mg.format_lewis_text(formula), js['lewis'], formula)
            self.assertEqual(mg.format_summary(formula), js['summary'], formula)
            self.assertEqual(mg.to_latex(formula), js['latex'], formula)
            self.assertEqual(mg.to_ce(formula), js['ce'], formula)


if __name__ == '__main__':
    unittest.main()
