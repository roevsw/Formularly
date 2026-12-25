"""Unit tests for the solutions and concentration engine (solutions.py)."""

import json
import math
import os
import shutil
import subprocess
import sys
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS_DIR)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
PARITY_DIR = os.path.join(TESTS_DIR, 'fixtures', 'chem_solutions')

from equation_editor import chem_solutions as S


def approx(actual, expected, tol=1e-9, msg=''):
    if abs(actual - expected) > tol * max(1.0, abs(expected)):
        raise AssertionError(f'{msg} expected {expected}, got {actual}')


class ResultAssertions(unittest.TestCase):
    def assertOk(self, res):
        self.assertIsInstance(res, dict, res)
        self.assertTrue(res.get('ok'), res.get('error', res))
        return res

    def assertErr(self, res, code):
        self.assertIsInstance(res, dict, res)
        self.assertFalse(res.get('ok'), res)
        self.assertEqual(res['error']['code'], code)
        return res['error']


class TestData(ResultAssertions):
    def test_atomic_weights_file_matches_embedded_table(self):
        with open(os.path.join(ROOT, 'data', 'atomic-weights.json'), encoding='utf-8') as fh:
            data = json.load(fh)
        self.assertEqual(len(data['elements']), 118)
        self.assertEqual(len(S.ELEMENTS), 118)
        self.assertIn('IUPAC/CIAAW', data['source'])
        self.assertIn('2024', data['source'])
        self.assertIn('attribution', data['licence'].lower())
        self.assertEqual([e['z'] for e in data['elements']], list(range(1, 119)))
        self.assertEqual(len({e['symbol'] for e in data['elements']}), 118)
        for embedded, entry in zip(S.ELEMENTS, data['elements']):
            self.assertEqual(embedded, entry)
        self.assertEqual(S.ELEMENTS[0]['weight'], '1.008')
        self.assertEqual(S.ATOMIC_WEIGHTS['H'], 1.008)
        self.assertEqual(S.ATOMIC_WEIGHTS['C'], 12.011)
        self.assertEqual(S.ATOMIC_WEIGHTS['O'], 15.999)
        self.assertEqual(S.ATOMIC_WEIGHTS['Na'], 22.99)
        self.assertEqual(S.ATOMIC_WEIGHTS['Cl'], 35.45)
        self.assertEqual(S.ATOMIC_WEIGHTS['Ca'], 40.078)
        self.assertEqual(sum(1 for e in data['elements'] if e['standard']), 84)
        self.assertEqual(S.ATOMIC_WEIGHTS['Tc'], 98)
        self.assertEqual(S.ELEMENT_SYMBOLS[-1], 'Og')

    def test_constants_file_matches_constants(self):
        with open(os.path.join(ROOT, 'data', 'constants.json'), encoding='utf-8') as fh:
            data = json.load(fh)
        self.assertEqual(data['constants']['R_SI']['value'], S.CONSTANTS['R_SI'])
        self.assertEqual(data['constants']['R_L_atm']['value'], S.CONSTANTS['R_L_atm'])
        self.assertEqual(data['constants']['Kb_water']['value'], S.CONSTANTS['Kb_water'])
        self.assertEqual(data['constants']['Kf_water']['value'], S.CONSTANTS['Kf_water'])
        approx(float(S.CONSTANTS['R_SI']) / 101.325, float(S.CONSTANTS['R_L_atm']), 1e-14)


class TestFormatting(ResultAssertions):
    def test_format_number(self):
        self.assertEqual(S.format_number('0.30000000000000004', 5), '0.30000')
        self.assertEqual(S.format_number('0.30000000000000004', 1), '0.3')
        self.assertEqual(S.format_number(12345678, 4), '1.235×10⁷')
        self.assertEqual(S.format_number(0.0001234, 3), '0.000123')
        self.assertEqual(S.format_number(0.00001234, 3), '1.23×10⁻⁵')
        self.assertEqual(S.format_number('2.5000', 5), '2.5')
        self.assertEqual(S.format_number('-0.500', 2), '-0.5')
        self.assertEqual(S.format_number(0, 5), '0')
        self.assertEqual(S.format_number('2.675', 3), '2.68')
        res = S.format_number('abc', 3)
        self.assertFalse(res['ok'])
        self.assertEqual(res['error']['code'], 'INVALID_INPUT')


class TestFormulaParsing(ResultAssertions):
    def test_groups_hydrates_states(self):
        self.assertEqual(self.assertOk(S.parse_formula('H2O'))['atoms'], {'H': 2, 'O': 1})
        self.assertEqual(self.assertOk(S.parse_formula('Ca(OH)2'))['atoms'], {'Ca': 1, 'O': 2, 'H': 2})
        self.assertEqual(self.assertOk(S.parse_formula('Al2(SO4)3'))['atoms'], {'Al': 2, 'S': 3, 'O': 12})
        hydrate = self.assertOk(S.parse_formula('CuSO4·5H2O'))
        self.assertEqual(hydrate['atoms'], {'Cu': 1, 'S': 1, 'O': 9, 'H': 10})
        self.assertEqual(self.assertOk(S.parse_formula('CuSO4.5H2O'))['atoms'], hydrate['atoms'])
        self.assertEqual(self.assertOk(S.parse_formula('Fe2(SO4)3'))['atoms'], {'Fe': 2, 'S': 3, 'O': 12})
        complex_ion = self.assertOk(S.parse_formula('[Fe(CN)6]^3-'))
        self.assertEqual(complex_ion['atoms'], {'Fe': 1, 'C': 6, 'N': 6})
        self.assertEqual(complex_ion['charge'], -3)
        two_water = self.assertOk(S.parse_formula('2H2O'))
        self.assertEqual(two_water['atoms'], {'H': 4, 'O': 2})
        self.assertEqual(two_water['coefficient'], 2)
        self.assertEqual(self.assertOk(S.parse_formula('NaCl(aq)'))['state'], 'aq')
        self.assertEqual(self.assertOk(S.parse_formula('H₂O'))['atoms'], {'H': 2, 'O': 1})
        ce = self.assertOk(S.parse_formula('\\ce{SO4^{2-}}'))
        self.assertEqual(ce['atoms'], {'S': 1, 'O': 4})
        self.assertEqual(ce['charge'], -2)

    def test_charge_notation(self):
        self.assertEqual(self.assertOk(S.parse_formula('Na+'))['charge'], 1)
        ca2 = self.assertOk(S.parse_formula('Ca2+'))
        self.assertEqual(ca2['atoms'], {'Ca': 1})
        self.assertEqual(ca2['charge'], 2)
        fe2 = self.assertOk(S.parse_formula('Fe2+'))
        self.assertEqual(fe2['atoms'], {'Fe': 1})
        self.assertEqual(fe2['charge'], 2)
        self.assertEqual(self.assertOk(S.parse_formula('Fe^3+'))['charge'], 3)
        self.assertEqual(self.assertOk(S.parse_formula('Fe^{2+}'))['charge'], 2)
        mno4 = self.assertOk(S.parse_formula('MnO4^-'))
        self.assertEqual(mno4['atoms'], {'Mn': 1, 'O': 4})
        self.assertEqual(mno4['charge'], -1)
        so4 = self.assertOk(S.parse_formula('SO4^2-'))
        self.assertEqual(so4['atoms'], {'S': 1, 'O': 4})
        self.assertEqual(so4['charge'], -2)
        so4plain = self.assertOk(S.parse_formula('SO42-'))
        self.assertEqual(so4plain['atoms'], {'S': 1, 'O': 4})
        self.assertEqual(so4plain['charge'], -2)
        nh4 = self.assertOk(S.parse_formula('NH4+'))
        self.assertEqual(nh4['atoms'], {'N': 1, 'H': 4})
        self.assertEqual(nh4['charge'], 1)
        acetate = self.assertOk(S.parse_formula('CH3COO-'))
        self.assertEqual(acetate['atoms'], {'C': 2, 'H': 3, 'O': 2})
        self.assertEqual(acetate['charge'], -1)
        superoxide = self.assertOk(S.parse_formula('O2^-'))
        self.assertEqual(superoxide['atoms'], {'O': 2})
        self.assertEqual(superoxide['charge'], -1)
        oxide = self.assertOk(S.parse_formula('O2-'))
        self.assertEqual(oxide['atoms'], {'O': 1})
        self.assertEqual(oxide['charge'], -2)
        unicode_fe = self.assertOk(S.parse_formula('Fe²⁺'))
        self.assertEqual(unicode_fe['atoms'], {'Fe': 1})
        self.assertEqual(unicode_fe['charge'], 2)
        unicode_so4 = self.assertOk(S.parse_formula('SO₄²⁻'))
        self.assertEqual(unicode_so4['atoms'], {'S': 1, 'O': 4})
        self.assertEqual(unicode_so4['charge'], -2)
        self.assertEqual(self.assertOk(S.parse_formula('MnO₄⁻'))['charge'], -1)
        self.assertEqual(self.assertOk(S.parse_formula('CuSO4*5H2O'))['atoms'], {'Cu': 1, 'S': 1, 'O': 9, 'H': 10})

    def test_errors(self):
        self.assertErr(S.parse_formula('Xx2'), 'UNKNOWN_ELEMENT')
        self.assertErr(S.parse_formula('Ca(OH2'), 'INVALID_INPUT')
        self.assertErr(S.parse_formula(''), 'INVALID_INPUT')
        self.assertErr(S.parse_formula('H2O..'), 'INVALID_INPUT')
        self.assertErr(S.parse_formula('H0'), 'INVALID_INPUT')


class TestMolarMassAndComposition(ResultAssertions):
    def test_core_molar_masses(self):
        water = self.assertOk(S.molar_mass('H2O'))
        self.assertEqual(water['value'], 18.015)
        self.assertEqual(water['formatted'], '18.015 g/mol')
        self.assertEqual(water['exact'], '18.015')
        self.assertEqual(water['atoms'], {'H': 2, 'O': 1})
        self.assertGreaterEqual(len(water['steps']), 2)

        salt = self.assertOk(S.molar_mass('NaCl'))
        self.assertEqual(salt['value'], 58.44)
        self.assertEqual(salt['formatted'], '58.44 g/mol')

        chalk = self.assertOk(S.molar_mass('CaCO3'))
        self.assertEqual(chalk['value'], 100.086)
        self.assertEqual(chalk['formatted'], '100.09 g/mol')
        self.assertEqual(chalk['exact'], '100.086')

        self.assertEqual(self.assertOk(S.molar_mass('CuSO4·5H2O'))['value'], 249.677)
        self.assertEqual(self.assertOk(S.molar_mass('CuSO4·5H2O'))['formatted'], '249.68 g/mol')
        self.assertEqual(self.assertOk(S.molar_mass('Ca(OH)2'))['value'], 74.092)
        self.assertEqual(self.assertOk(S.molar_mass('Al2(SO4)3'))['value'], 342.132)
        self.assertEqual(self.assertOk(S.molar_mass('H2SO4'))['value'], 98.072)
        self.assertEqual(self.assertOk(S.molar_mass('NaOH'))['value'], 39.997)
        self.assertEqual(self.assertOk(S.molar_mass('KMnO4'))['value'], 158.032)
        self.assertEqual(self.assertOk(S.molar_mass('KMnO4'))['formatted'], '158.03 g/mol')
        self.assertEqual(self.assertOk(S.molar_mass('Fe2(SO4)3'))['value'], 399.858)
        self.assertEqual(self.assertOk(S.molar_mass('C6H12O6'))['formatted'], '180.16 g/mol')
        self.assertEqual(self.assertOk(S.molar_mass('SO4^2-'))['value'], 96.056)
        self.assertEqual(self.assertOk(S.molar_mass('Na+'))['value'], 22.99)
        self.assertEqual(self.assertOk(S.molar_mass('H2O', {'sigFigs': 3}))['formatted'], '18.0 g/mol')
        self.assertEqual(self.assertOk(S.molar_mass('H2O', {'sig_figs': 4}))['formatted'], '18.02 g/mol')

        approx(self.assertOk(S.molar_mass('CuSO4'))['value'] + 5 * water['value'],
               self.assertOk(S.molar_mass('CuSO4·5H2O'))['value'], 1e-12)
        self.assertErr(S.molar_mass('Xx'), 'UNKNOWN_ELEMENT')
        self.assertErr(S.molar_mass('H2O', {'sigFigs': 0}), 'INVALID_INPUT')

    def test_core_percent_composition(self):
        water = self.assertOk(S.percent_composition('H2O'))
        self.assertEqual(water['formattedLines'], ['H 11.19%', 'O 88.81%'])
        self.assertEqual(len(water['composition']), 2)
        approx(water['composition'][0]['percent'], 11.19067443796836, 1e-12)
        approx(water['composition'][1]['percent'], 88.80932556203165, 1e-12)
        self.assertEqual(water['composition'][0]['formatted'], '11.19%')
        self.assertEqual(water['composition'][1]['formatted'], '88.81%')
        self.assertEqual(water['molarMassFormatted'], '18.015 g/mol')
        approx(sum(c['massFraction'] for c in water['composition']), 1.0, 1e-12)

        methane = self.assertOk(S.percent_composition('CH4'))
        self.assertEqual(methane['formattedLines'], ['C 74.87%', 'H 25.13%'])
        chalk = self.assertOk(S.percent_composition('CaCO3'))
        self.assertEqual([c['formatted'] for c in chalk['composition']], ['40.04%', '12.00%', '47.96%'])
        hydrate = self.assertOk(S.percent_composition('CuSO4·5H2O'))
        self.assertEqual(hydrate['composition'][0]['formatted'], '25.45%')
        h_entry = next(c for c in hydrate['composition'] if c['element'] == 'H')
        self.assertEqual(h_entry['formatted'], '4.037%')
        approx(sum(c['percent'] for c in hydrate['composition']), 100.0, 1e-9)


class TestSolutionBasics(ResultAssertions):
    def test_moles_and_molarity(self):
        approx(self.assertOk(S.moles_from_mass(mass_g=18.015, formula='H2O'))['value'], 1.0, 1e-12)
        approx(self.assertOk(S.moles_from_mass(mass='500 mg', molar_mass=100))['value'], 0.005, 1e-12)
        approx(self.assertOk(S.mass_from_moles(moles=0.5, formula='NaCl'))['value'], 29.22, 1e-12)

        m = self.assertOk(S.molarity(moles=0.5, volume_ml=250))
        self.assertEqual(m['value'], 2)
        self.assertEqual(m['formatted'], '2 M')
        approx(self.assertOk(S.molarity({'moles': 0.1, 'volume': '200 mL'}))['value'], 0.5, 1e-12)
        self.assertErr(S.molarity(moles=0.1, volume_l=0), 'DIVIDE_BY_ZERO')
        self.assertErr(S.molarity(moles=-0.1, volume_l=1), 'INVALID_INPUT')
        self.assertErr(S.molarity(moles=0.1), 'INVALID_INPUT')

        approx(self.assertOk(S.moles_from_molarity(molarity='0.500 M', volume_ml=50))['value'], 0.025, 1e-12)
        approx(self.assertOk(S.moles_from_molarity(molarity=0.5, volume_l=0.25))['value'], 0.125, 1e-12)
        approx(self.assertOk(S.moles_from_molarity(concentration='500 mM', volume_ml=100))['value'], 0.05, 1e-12)

        mfm = self.assertOk(S.molarity_from_mass(mass_g=11.688, formula='NaCl', volume_l=0.5))
        self.assertEqual(mfm['value'], 0.4)
        approx(self.assertOk(S.molarity_from_mass(mass_g=5.85, formula='NaCl', volume_ml=500))['value'], 0.2002053388090349, 1e-12)

        approx(self.assertOk(S.mass_of_solute(molarity=0.5, volume_l=0.5, formula='NaCl'))['value'], 14.61, 1e-12)
        approx(self.assertOk(S.mass_of_solute(concentration='0.100 M', volume_ml=250, molar_mass=100))['value'], 2.5, 1e-12)

        vfs = self.assertOk(S.volume_for_solution(mass_g=5.844, formula='NaCl', molarity=0.5))
        self.assertEqual(vfs['unit'], 'mL')
        approx(vfs['value'], 200.0, 1e-12)
        approx(self.assertOk(S.volume_for_solution(moles=0.01, concentration='20 mM', unit='L'))['value'], 0.5, 1e-12)
        self.assertErr(S.volume_for_solution(moles=0.01, molarity=0, unit='L'), 'DIVIDE_BY_ZERO')

    def test_molality(self):
        self.assertEqual(self.assertOk(S.molality(moles=0.5, solvent_mass_kg=2.0))['value'], 0.25)
        self.assertEqual(self.assertOk(S.molality(moles=0.2, solvent_mass='500 g'))['value'], 0.4)
        self.assertEqual(self.assertOk(S.molality(moles=0.1, solvent_mass_g=100))['formatted'], '1 mol/kg')
        approx(self.assertOk(S.moles_from_molality(molality=0.5, solvent_mass_g=500))['value'], 0.25, 1e-12)
        approx(self.assertOk(S.moles_from_molality(molality='500 mmol/kg', solvent_mass_kg=2))['value'], 1.0, 1e-12)
        self.assertEqual(self.assertOk(S.solvent_mass_for_molality(molality=0.25, moles=0.5))['value'], 2)
        self.assertEqual(self.assertOk(S.solvent_mass_for_molality(molality=0.25, moles=0.5, unit='g'))['value'], 2000)
        self.assertErr(S.molality(moles=0.5, solvent_mass_kg=0), 'DIVIDE_BY_ZERO')
        self.assertErr(S.solvent_mass_for_molality(molality=0, moles=1), 'INVALID_INPUT')

    def test_percent_mole_fraction_ppm(self):
        self.assertEqual(self.assertOk(S.mass_percent(solute_mass_g=10, solution_mass_g=100))['value'], 10)
        self.assertEqual(self.assertOk(S.mass_percent(solute_mass='5 g', solution_mass='50 g'))['value'], 10)
        self.assertEqual(self.assertOk(S.mass_percent(solute_mass_g=10, solution_mass_g=100))['formatted'], '10%')
        self.assertEqual(self.assertOk(S.solute_mass_from_percent(mass_percent=25, solution_mass_g=200))['value'], 50)
        self.assertEqual(self.assertOk(S.solution_mass_from_percent(percent='10%', solute_mass_g=5))['value'], 50)
        self.assertErr(S.mass_percent(solute_mass_g=110, solution_mass_g=100), 'INVALID_INPUT')
        self.assertErr(S.mass_percent(solute_mass_g=1, solution_mass_g=0), 'DIVIDE_BY_ZERO')
        self.assertErr(S.solution_mass_from_percent(percent=0, solute_mass_g=5), 'INVALID_INPUT')

        self.assertEqual(self.assertOk(S.volume_percent(solute_volume_ml=25, solution_volume_ml=100))['value'], 25)
        self.assertEqual(self.assertOk(S.volume_percent(solute_volume_ml=250, solution_volume='1 L'))['value'], 25)
        self.assertEqual(self.assertOk(S.mass_volume_percent(solute_mass_g=5, solution_volume_ml=100))['value'], 5)
        mvp = self.assertOk(S.mass_volume_percent(solute_mass_g=5, solution_volume_ml=250))
        self.assertEqual(mvp['value'], 2)
        self.assertEqual(mvp['gramsPerL'], 20)
        self.assertErr(S.volume_percent(solute_volume_ml=101, solution_volume_ml=100), 'INVALID_INPUT')

        mf = self.assertOk(S.mole_fraction(moles_a=1, moles_b=9))
        approx(mf['value'], 0.1, 1e-12)
        approx(mf['fractions'][0]['moleFraction'], 0.1, 1e-12)
        approx(mf['fractions'][1]['moleFraction'], 0.9, 1e-12)
        mf3 = self.assertOk(S.mole_fraction(components=[{'name': 'a', 'moles': 1}, {'name': 'b', 'moles': 2}, {'name': 'c', 'moles': 1}]))
        approx(mf3['fractions'][1]['moleFraction'], 0.5, 1e-12)
        self.assertErr(S.mole_fraction(moles_a=0, moles_b=0), 'DIVIDE_BY_ZERO')

        ppm = self.assertOk(S.ppm(solute_mass_g=0.001, solution_mass_g=1000))
        self.assertEqual(ppm['value'], 1)
        self.assertEqual(ppm['formatted'], '1 ppm')
        self.assertEqual(self.assertOk(S.ppb(solute_mass_g=0.001, solution_mass_g=1000))['value'], 1000)

    def test_density_and_interconversions(self):
        rho = self.assertOk(S.density(mass_g=50, volume_ml=25))
        self.assertEqual(rho['value'], 2)
        self.assertEqual(rho['kgPerM3'], 2000)
        approx(self.assertOk(S.density(mass='1.5 kg', volume='1.0 L'))['value'], 1.5, 1e-12)
        self.assertErr(S.density(mass_g=1, volume_ml=0), 'DIVIDE_BY_ZERO')

        hcl = self.assertOk(S.molarity_from_mass_percent(percent=37, density_g_per_ml=1.19, formula='HCl'))
        approx(hcl['value'], 12.076910417466674, 1e-12)
        self.assertEqual(hcl['formatted'], '12.077 M')
        nacl10 = self.assertOk(S.molarity_from_mass_percent(mass_percent=10, density='1.07 g/mL', formula='NaCl'))
        approx(nacl10['value'], 1.8309377138945928, 1e-12)

        w = self.assertOk(S.mass_percent_from_molarity(molarity=1.0, density_g_per_ml=1.04, formula='NaCl'))
        approx(w['value'], 5.619230769230769, 1e-12)
        m = self.assertOk(S.molality_from_molarity(molarity=1.0, density_g_per_ml=1.04, formula='NaCl'))
        approx(m['value'], 1.0187864216145728, 1e-12)
        back = self.assertOk(S.molarity_from_molality(molality=m['value'], density_g_per_ml=1.04, formula='NaCl'))
        approx(back['value'], 1.0, 1e-12)

        m10 = self.assertOk(S.molality_from_mass_percent(percent=10, formula='NaCl'))
        approx(m10['value'], 1.901285268841737, 1e-12)
        w10 = self.assertOk(S.mass_percent_from_molality(molality=m10['value'], formula='NaCl'))
        approx(w10['value'], 10.0, 1e-12)

        self.assertErr(S.molarity_from_mass_percent(percent=10, formula='NaCl'), 'MISSING_DATA')
        self.assertErr(S.mass_percent_from_molarity(molarity=1, formula='NaCl'), 'MISSING_DATA')
        self.assertErr(S.molality_from_mass_percent(percent=100, formula='NaCl'), 'INVALID_INPUT')
        self.assertErr(S.molality_from_molarity(molarity=20, density_g_per_ml=1.0, formula='NaCl'), 'INVALID_INPUT')

    def test_conversions(self):
        self.assertEqual(self.assertOk(S.convert_concentration(value=2, **{'from': 'M'}, to='mM'))['value'], 2000)
        self.assertEqual(self.assertOk(S.convert_concentration(value='2 M', to='µM'))['value'], 2000000)
        self.assertEqual(self.assertOk(S.convert_concentration(value=2, **{'from': 'M'}, to='g/L', formula='NaCl'))['value'], 116.88)
        approx(self.assertOk(S.convert_concentration(value=1, **{'from': 'g/L'}, to='M', formula='NaCl'))['value'], 1 / 58.44, 1e-12)
        approx(self.assertOk(S.convert_concentration(value=10, **{'from': '%'}, to='M', formula='NaCl', density_g_per_ml=1.07))['value'], 1.8309377138945928, 1e-12)
        self.assertEqual(self.assertOk(S.convert_concentration(value=10, **{'from': '%'}, to='g/L', density_g_per_ml=1.07))['value'], 107)
        self.assertEqual(self.assertOk(S.convert_concentration(value=1, **{'from': 'ppm'}, to='ppb'))['value'], 1000)
        self.assertEqual(self.assertOk(S.convert_concentration(value=1, **{'from': 'ppm'}, to='ppq'))['value'], 1000000000)
        approx(self.assertOk(S.convert_concentration(value=1, **{'from': 'mol/kg'}, to='%', formula='NaCl'))['value'], 5.5213332829447115, 1e-12)
        approx(self.assertOk(S.convert_concentration(value=1, **{'from': 'mol/kg'}, to='g/L', formula='NaCl', density_g_per_ml=1.04))['value'], 57.42186614262499, 1e-12)
        self.assertEqual(self.assertOk(S.convert_concentration(value=5, **{'from': '%w/v'}, to='g/L'))['value'], 50)
        self.assertEqual(self.assertOk(S.convert_concentration(value=25, **{'from': '%v/v'}, to='fraction'))['value'], 0.25)
        self.assertEqual(self.assertOk(S.convert_concentration(value=0.25, **{'from': 'fraction'}, to='%v/v'))['value'], 25)
        approx(self.assertOk(S.convert_concentration(value=25, **{'from': '%v/v'}, to='g/L', solute_density_g_per_ml=0.789))['value'], 197.25, 1e-12)
        self.assertErr(S.convert_concentration(value=2, **{'from': 'M'}, to='g/L'), 'MISSING_DATA')
        self.assertErr(S.convert_concentration(value=10, **{'from': '%'}, to='M', formula='NaCl'), 'MISSING_DATA')
        self.assertErr(S.convert_concentration(value=1, **{'from': 'furlongs'}, to='M'), 'UNKNOWN_UNIT')
        self.assertErr(S.convert_concentration(value=-1, **{'from': 'M'}, to='mM'), 'INVALID_INPUT')

        vol = self.assertOk(S.convert_volume(value='250 mL', to='L'))
        self.assertEqual(vol['value'], 0.25)
        self.assertEqual(vol['unit'], 'L')
        self.assertEqual(self.assertOk(S.convert_volume(value=2, **{'from': 'L'}, to='mL'))['value'], 2000)
        self.assertEqual(self.assertOk(S.convert_volume(value=1, **{'from': 'm³'}, to='L'))['value'], 1000)
        mass = self.assertOk(S.convert_mass(value=500, **{'from': 'g'}, to='kg'))
        self.assertEqual(mass['value'], 0.5)
        self.assertEqual(self.assertOk(S.convert_mass(value='2 mg', to='g'))['value'], 0.002)
        self.assertEqual(self.assertOk(S.convert_mass(value=1, **{'from': 'kg'}, to='g'))['value'], 1000)


class TestDilutionMixing(ResultAssertions):
    def test_core_dilution(self):
        d = self.assertOk(S.dilution(c1=2.0, v1=50, c2=0.50))
        self.assertEqual(d['value'], 200)
        self.assertEqual(d['unit'], 'mL')
        self.assertEqual(d['formatted'], '200 mL')
        self.assertEqual(d['exact'], '200')
        self.assertEqual(d['quantities']['v2']['formatted'], '200 mL')
        self.assertTrue(any('C1V1 = C2V2' in s for s in d['steps']))
        self.assertTrue(any('200 mL' in s for s in d['steps']))
        self.assertGreaterEqual(len(d['steps']), 3)

        approx(self.assertOk(S.dilution(c2=0.5, v2=200, v1=50))['value'], 2.0, 1e-12)
        approx(self.assertOk(S.dilution(c1=2, v1=50, v2=200))['value'], 0.5, 1e-12)
        approx(self.assertOk(S.dilution(c1=2, c2=0.5, v2=200))['value'], 50.0, 1e-12)
        self.assertEqual(self.assertOk(S.dilution(c1=2, v1='50 mL', c2=0.5, v_unit='L'))['value'], 0.2)
        self.assertEqual(self.assertOk(S.dilution(c1='2 M', v1=50, v2=200, c_unit='mM'))['value'], 500)
        approx(self.assertOk(S.dilution(c1=2.0, v1='50 mL', c2='500 mM'))['value'], 200.0, 1e-12)
        approx(self.assertOk(S.dilution(c1='12 M', c2='0.5 M', v2='1 L'))['value'], 41.666666666666664, 1e-12)
        d2 = self.assertOk(S.dilution(c1=12, v1=25, c2=0.5))
        approx(d2['quantities']['c1']['value'] * d2['quantities']['v1']['value'] / 1000,
               d2['quantities']['c2']['value'] * d2['quantities']['v2']['value'] / 1000, 1e-12)

        self.assertErr(S.dilution(c1=2, v1=50), 'INVALID_INPUT')
        self.assertErr(S.dilution(c1=2, v1=50, c2=0.5, v2=200), 'INVALID_INPUT')
        self.assertErr(S.dilution(c1=2, v1=50, c2=0), 'DIVIDE_BY_ZERO')

    def test_mixing(self):
        mix = self.assertOk(S.mix_solutions([{'concentration': '2 M', 'volume': '100 mL'}, {'concentration': '0 M', 'volume': '300 mL'}]))
        self.assertEqual(mix['value'], 0.5)
        self.assertEqual(mix['formatted'], '0.5 M')
        approx(mix['finalVolume']['value'], 400.0, 1e-12)
        self.assertEqual(mix['finalVolume']['unit'], 'mL')
        approx(mix['totalMoles'], 0.2, 1e-12)
        approx(mix['value'] * mix['finalVolume']['value'] / 1000, 2 * 0.1, 1e-12)

        mix2 = self.assertOk(S.mix_solutions({'solutions': [{'concentration': 1, 'volume': 100}, {'concentration': 3, 'volume': 100}], 'cUnit': 'mM'}))
        self.assertEqual(mix2['value'], 2)
        self.assertEqual(mix2['unit'], 'mM')
        mix3 = self.assertOk(S.mix_solutions([{'c': 1, 'v': 1}, {'c': 3, 'v': 1}]))
        self.assertEqual(mix3['value'], 2)
        self.assertErr(S.mix_solutions([]), 'INVALID_INPUT')
        self.assertErr(S.mix_solutions([{'concentration': 1, 'volume': 0}]), 'DIVIDE_BY_ZERO')

        mp = self.assertOk(S.mix_mass_percent(parts=[{'percent': 10, 'massG': 100}, {'percent': 30, 'mass': '200 g'}]))
        approx(mp['value'], 70 / 3, 1e-12)
        approx(mp['totalMassG'], 300.0, 1e-12)
        mp2 = self.assertOk(S.mix_mass_percent(parts=[{'massFraction': 0.1, 'massG': 100}, {'massFraction': 0.3, 'massG': 100}]))
        approx(mp2['value'], 20.0, 1e-12)
        self.assertErr(S.mix_mass_percent(parts=[]), 'INVALID_INPUT')

    def test_prepare_dilution(self):
        p = self.assertOk(S.prepare_dilution(stock_percent=37, stock_density_g_per_ml=1.19, formula='HCl', target_molarity=1.0, target_volume_ml=500))
        approx(p['stockMolarity'], 12.076910417466674, 1e-12)
        approx(p['stockVolumeML'], 41.401317283670224, 1e-12)
        approx(p['solventVolumeML'], 458.5986827163298, 1e-12)
        self.assertEqual(p['finalVolumeML'], 500)
        approx(p['stockVolumeML'] + p['solventVolumeML'], 500.0, 1e-12)
        self.assertEqual(p['unit'], 'mL')
        p2 = self.assertOk(S.prepare_dilution(stock_molarity=2.0, target_molarity=0.5, target_volume_ml=200))
        approx(p2['stockVolumeML'], 50.0, 1e-12)
        approx(p2['solventVolumeML'], 150.0, 1e-12)
        self.assertErr(S.prepare_dilution(stock_molarity=0.5, target_molarity=1, target_volume_ml=100), 'INVALID_INPUT')
        self.assertErr(S.prepare_dilution(stock_molarity=2, target_volume_ml=100), 'INVALID_INPUT')


class TestSolutionStoichiometry(ResultAssertions):
    def test_titration_and_solution_stoichiometry(self):
        eq = '2NaOH + H2SO4 -> Na2SO4 + 2H2O'
        r = self.assertOk(S.solution_stoichiometry(
            equation=eq,
            given={'species': 'H2SO4', 'concentration': '0.100 M', 'volume': '25.0 mL'},
            target={'species': 'NaOH', 'concentration': '0.200 M'},
        ))
        self.assertEqual(r['unit'], 'mL')
        approx(r['value'], 25.0, 1e-12)
        approx(r['molesGiven'], 0.0025, 1e-12)
        approx(r['molesTarget'], 0.005, 1e-12)
        approx(r['massTargetG'], 0.199985, 1e-12)
        approx(r['targetMolarity'], 0.2, 1e-12)
        approx(r['volumeTargetL'], 0.025, 1e-12)
        self.assertEqual(r['coefficientRatio'], 2)

        mass_res = self.assertOk(S.solution_stoichiometry(
            equation='HCl + NaOH -> NaCl + H2O',
            given={'species': 'HCl', 'molarity': 1.0, 'volumeL': 0.1},
            target={'species': 'NaOH', 'unit': 'g'},
        ))
        approx(mass_res['value'], 3.9997, 1e-12)
        self.assertEqual(mass_res['unit'], 'g')

        mmol_res = self.assertOk(S.solution_stoichiometry(
            equation='HCl + NaOH -> NaCl + H2O',
            given={'species': 'HCl', 'molarity': 0.1, 'volumeML': 20},
            target={'species': 'NaOH', 'unit': 'mmol'},
        ))
        approx(mmol_res['value'], 2.0, 1e-12)
        self.assertEqual(mmol_res['unit'], 'mmol')

        salt_res = self.assertOk(S.solution_stoichiometry(
            equation=eq,
            given={'species': 'H2SO4', 'molarity': 0.1, 'volumeML': 25},
            target={'species': 'Na2SO4', 'unit': 'g'},
        ))
        approx(salt_res['value'], 0.35509, 1e-12)

        ionic = self.assertOk(S.solution_stoichiometry(
            equation='Ag+ + Cl- -> AgCl',
            given={'species': 'Ag+', 'moles': 0.01},
            target={'species': 'AgCl', 'unit': 'g'},
        ))
        approx(ionic['value'], 1.4332, 1e-12)
        self.assertEqual(ionic['coefficientRatio'], 1)

        redox = self.assertOk(S.solution_stoichiometry(
            equation='Cu^2+ + 2e- -> Cu',
            given={'species': 'Cu^2+', 'moles': 0.1},
            target={'species': 'Cu', 'unit': 'g'},
        ))
        approx(redox['value'], 6.3546, 1e-12)

        ionic_state = self.assertOk(S.solution_stoichiometry(
            equation='Ag+(aq) + Cl-(aq) -> AgCl(s)',
            given={'species': 'Ag+', 'moles': 0.01},
            target={'species': 'AgCl', 'unit': 'g'},
        ))
        approx(ionic_state['value'], 1.4332, 1e-12)

        hydrate = self.assertOk(S.solution_stoichiometry(
            equation='CuSO4·5H2O -> CuSO4 + 5H2O',
            given={'species': 'CuSO4·5H2O', 'moles': 0.1},
            target={'species': 'H2O', 'unit': 'g'},
        ))
        approx(hydrate['value'], 9.0075, 1e-12)

        latex_arrow = self.assertOk(S.solution_stoichiometry(
            equation='\\ce{2NaOH + H2SO4 \\rightarrow Na2SO4 + 2H2O}',
            given={'species': 'H2SO4', 'molarity': 0.1, 'volumeML': 25},
            target={'species': 'NaOH', 'concentration': '0.200 M'},
        ))
        approx(latex_arrow['value'], 25.0, 1e-12)

        tit = self.assertOk(S.titration(
            equation=eq,
            analyte={'species': 'H2SO4', 'concentration': '0.100 M', 'volume': '25.0 mL'},
            titrant={'species': 'NaOH', 'concentration': '0.200 M'},
        ))
        self.assertEqual(tit['kind'], 'titration')
        approx(tit['value'], 25.0, 1e-12)

        bad = self.assertErr(S.solution_stoichiometry(
            equation='H2 + O2 -> H2O',
            given={'species': 'H2', 'moles': 1},
            target={'species': 'H2O'},
        ), 'UNBALANCED_EQUATION')
        self.assertIn('O has 2 on the left and 1 on the right', bad['message'])
        self.assertErr(S.solution_stoichiometry(
            equation='HCl + NaOH -> NaCl + H2O',
            given={'species': 'KCl', 'moles': 1},
            target={'species': 'NaOH'},
        ), 'UNKNOWN_SPECIES')
        self.assertErr(S.solution_stoichiometry(
            equation='HCl + NaOH -> NaCl + H2O',
            given={'species': 'HCl', 'moles': 1},
            target={'species': 'NaOH', 'unit': 'mL'},
        ), 'MISSING_DATA')
        self.assertErr(S.solution_stoichiometry(
            equation='HCl + NaOH -> NaCl + H2O',
            given={'species': 'HCl', 'moles': 1},
            target={'species': 'NaOH', 'unit': 'furlong'},
        ), 'UNKNOWN_UNIT')
        self.assertErr(S.solution_stoichiometry(
            equation='HCl + NaOH -> NaCl + H2O',
            given={'species': 'HCl'},
            target={'species': 'NaOH'},
        ), 'INVALID_INPUT')


class TestColligative(ResultAssertions):
    def test_van_t_hoff(self):
        self.assertEqual(self.assertOk(S.van_hoff_factor('NaCl'))['value'], 2)
        self.assertEqual(self.assertOk(S.van_hoff_factor('CaCl2'))['value'], 3)
        self.assertEqual(self.assertOk(S.van_hoff_factor('Al2(SO4)3'))['value'], 5)
        self.assertEqual(self.assertOk(S.van_hoff_factor('C6H12O6'))['value'], 1)
        self.assertEqual(self.assertOk(S.van_hoff_factor({'formula': 'Xx', 'i': 2}))['value'], 2)
        self.assertErr(S.van_hoff_factor('Na2SiO3'), 'UNKNOWN_SPECIES')
        self.assertErr(S.van_hoff_factor('Xx'), 'UNKNOWN_ELEMENT')
        self.assertErr(S.van_hoff_factor({}), 'INVALID_INPUT')

    def test_boiling_freezing_osmotic(self):
        bp = self.assertOk(S.boiling_point_elevation(molality=1.0, formula='NaCl'))
        approx(bp['value'], 1.024, 1e-12)
        approx(bp['boilingPointC'], 101.024, 1e-12)
        approx(self.assertOk(S.boiling_point_elevation(molality=1.0, formula='C6H12O6'))['value'], 0.512, 1e-12)
        approx(self.assertOk(S.boiling_point_elevation(molality=0.5, i=2, kb=0.52))['value'], 0.52, 1e-12)
        self.assertErr(S.boiling_point_elevation(molality=1.0), 'MISSING_DATA')

        fp = self.assertOk(S.freezing_point_depression(molality=1.0, formula='NaCl'))
        approx(fp['value'], 3.72, 1e-12)
        approx(fp['freezingPointC'], -3.72, 1e-12)
        approx(self.assertOk(S.freezing_point_depression(molality=0.5, i=1, kf=5.12))['value'], 2.56, 1e-12)

        osm = self.assertOk(S.osmotic_pressure(molarity=0.1, temperature_k=298.15, i=1))
        approx(osm['value'], 2.4465403697038224, 1e-12)
        approx(osm['kPa'], 247.89570296023982, 1e-9)
        approx(self.assertOk(S.osmotic_pressure(concentration='0.100 M', formula='NaCl', temperature_k=310))['value'], 5.08755669701952, 1e-12)
        self.assertErr(S.osmotic_pressure(molarity=0.1), 'MISSING_DATA')


class TestParityAndInvariants(ResultAssertions):
    def test_camel_case_aliases_exist(self):
        for name in ['molarMass', 'percentComposition', 'dilution', 'convertConcentration',
                     'solutionStoichiometry', 'boilingPointElevation', 'vanHoffFactor']:
            self.assertTrue(callable(getattr(S, name)), name)
        self.assertEqual(self.assertOk(S.molarMass('H2O'))['formatted'], '18.015 g/mol')

    def test_js_python_parity(self):
        node = shutil.which('node')
        if not node:
            local_node = os.path.join(ROOT, '.cache-node', 'bin', 'node')
            if os.path.exists(local_node):
                node = local_node
        if not node:
            self.skipTest('node is not available')
        cases_path = os.path.join(PARITY_DIR, 'parity_cases.json')
        with open(cases_path, encoding='utf-8') as fh:
            cases = json.load(fh)
        proc = subprocess.run([node, os.path.join(PARITY_DIR, 'parity_runner.mjs')],
                              cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True)
        js_out = json.loads(proc.stdout)
        py_out = [{'case': name, 'result': getattr(S, name)(*args)} for name, args in cases]
        self.assertEqual(len(js_out), len(py_out))
        for i, (js_val, py_val) in enumerate(zip(js_out, py_out)):
            self.assertEqual(js_val, py_val, f'parity mismatch in case {i}: {cases[i]}')

    def test_worked_steps_and_json_ready(self):
        results = [
            S.molar_mass('H2O'),
            S.percent_composition('H2O'),
            S.dilution(c1=2, v1=50, c2=0.5),
            S.molarity(moles=0.5, volume_ml=250),
            S.mass_percent(solute_mass_g=10, solution_mass_g=100),
            S.convert_concentration(value=2, **{'from': 'M'}, to='mM'),
            S.solution_stoichiometry(equation='HCl + NaOH -> NaCl + H2O',
                                     given={'species': 'HCl', 'molarity': 1, 'volumeL': 0.1},
                                     target={'species': 'NaOH', 'unit': 'g'}),
        ]
        for res in results:
            self.assertEqual(res['ok'], True)
            self.assertIsInstance(res['kind'], str)
            self.assertIsInstance(res['steps'], list)
            self.assertGreaterEqual(len(res['steps']), 1)
            json.dumps(res, ensure_ascii=False)
        self.assertGreaterEqual(len(results[2]['steps']), 3)

    def test_conservation_invariants(self):
        # Dilution conserves moles.
        d = self.assertOk(S.dilution(c1=1.5, v1=40, c2=0.25, v_unit='mL'))
        approx(d['quantities']['c1']['value'] * d['quantities']['v1']['value'],
               d['quantities']['c2']['value'] * d['quantities']['v2']['value'], 1e-12)
        # Mixing conserves total solute moles.
        mix = self.assertOk(S.mix_solutions([{'concentration': 0.2, 'volume': 50}, {'concentration': 0.8, 'volume': 25}]))
        approx(mix['value'] * mix['finalVolume']['value'], 0.2 * 50 + 0.8 * 25, 1e-12)
        # Stoichiometric mole ratio matches the equation coefficients.
        r = self.assertOk(S.solution_stoichiometry(
            equation='2NaOH + H2SO4 -> Na2SO4 + 2H2O',
            given={'species': 'NaOH', 'molarity': 0.2, 'volumeML': 50},
            target={'species': 'H2SO4', 'unit': 'g'},
        ))
        approx(r['molesTarget'], 0.2 * 0.05 / 2, 1e-12)
        approx(r['massTargetG'], 0.2 * 0.05 / 2 * 98.072, 1e-12)
        # Molar mass additivity.
        approx(self.assertOk(S.molar_mass('CaCO3'))['value'],
               self.assertOk(S.molar_mass('CaO'))['value'] + self.assertOk(S.molar_mass('CO2'))['value'], 1e-12)
        # Percent composition sums to 100.
        pc = self.assertOk(S.percent_composition('C6H12O6'))
        approx(sum(e['percent'] for e in pc['composition']), 100.0, 1e-9)
        # Molality/molarity round trip.
        m = self.assertOk(S.molality_from_molarity(molarity=2.0, density_g_per_ml=1.10, formula='KCl'))
        back = self.assertOk(S.molarity_from_molality(molality=m['value'], density_g_per_ml=1.10, formula='KCl'))
        approx(back['value'], 2.0, 1e-12)


if __name__ == '__main__':
    unittest.main()
