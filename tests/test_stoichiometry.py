"""Unit and acceptance tests for the Python stoichiometry engine.

Run from the project directory with:

    python3 -m unittest discover -s tests -p 'test_*.py' -v
"""

from __future__ import annotations

import json
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor import stoichiometry as S  # noqa: E402

FIXTURE = json.loads((Path(__file__).resolve().parent / 'fixtures' / 'stoichiometry-parity-cases.json').read_text(encoding='utf-8'))
ATOMIC_JSON = json.loads((ROOT / 'data' / 'stoichiometry-atomic-weights.json').read_text(encoding='utf-8'))


class StoichTestCase(unittest.TestCase):
    def assertClose(self, actual, expected, rel=1e-9, msg=''):
        tolerance = rel * max(1.0, abs(expected))
        self.assertTrue(
            isinstance(actual, (int, float)) and math.isfinite(actual)
            and abs(actual - expected) <= tolerance,
            f'{msg}: expected {expected}, received {actual}',
        )


class TestDataAndConstants(StoichTestCase):
    def test_atomic_weight_table(self):
        self.assertEqual(len(S.ELEMENTS), 118)
        self.assertEqual(len(S.ATOMIC_WEIGHTS), 118)
        self.assertEqual(S.ELEMENTS[0]['symbol'], 'H')
        self.assertEqual(S.ELEMENTS[-1]['symbol'], 'Og')
        for i, el in enumerate(S.ELEMENTS):
            self.assertEqual(el['z'], i + 1)
            self.assertGreater(el['weight'], 0)
            self.assertEqual(S.ATOMIC_WEIGHTS[el['symbol']], el['weight'])
            self.assertEqual(S.ATOMIC_NUMBERS[el['symbol']], el['z'])
        self.assertEqual(S.ATOMIC_WEIGHTS['H'], 1.008)
        self.assertEqual(S.ATOMIC_WEIGHTS['C'], 12.011)
        self.assertEqual(S.ATOMIC_WEIGHTS['O'], 15.999)
        self.assertEqual(S.ATOMIC_WEIGHTS['Na'], 22.99)
        self.assertEqual(S.ATOMIC_WEIGHTS['Cl'], 35.45)
        self.assertEqual(S.ATOMIC_WEIGHTS['Ca'], 40.078)
        self.assertEqual(S.ATOMIC_WEIGHT_SOURCE['year'], 2024)
        self.assertIn('ciaaw.org', S.ATOMIC_WEIGHT_SOURCE['source'])
        self.assertEqual(len(ATOMIC_JSON['elements']), 118)
        self.assertEqual(ATOMIC_JSON['schema'], 'formularly.atomic-weights/1')
        for row in ATOMIC_JSON['elements']:
            self.assertEqual(S.ATOMIC_WEIGHTS[row['symbol']], float(row['weight']), row['symbol'])
            self.assertEqual(S.ELEMENT_NAMES[row['symbol']], row['name'], row['symbol'])
        self.assertEqual(S.AVOGADRO, 6.02214076e23)
        self.assertAlmostEqual(S.STP_MOLAR_VOLUME, 22.413969545014, places=9)
        self.assertAlmostEqual(S.SATP_MOLAR_VOLUME, 24.789570296024, places=9)
        with self.assertRaises(ValueError):
            S.atomic_weight('Xx')

    def test_atomic_weights_json_loader(self):
        data = S.atomic_weights_from_json(ROOT / 'data' / 'stoichiometry-atomic-weights.json')
        self.assertEqual(len(data['elements']), 118)
        self.assertEqual(data['elements'][0]['weight'], 1.008)
        self.assertTrue(data['elements'][0]['standard_atomic_weight'])
        self.assertEqual(data['meta']['schema'], 'formularly.atomic-weights/1')


class TestFormatting(StoichTestCase):
    def test_significant_figures(self):
        self.assertEqual(S.format_significant(35.744, 3), '35.7')
        self.assertEqual(S.format_significant(36.032, 3), '36.0')
        self.assertEqual(S.format_significant(22.41397, 3), '22.4')
        self.assertEqual(S.format_significant(200, 3), '200')
        self.assertEqual(S.format_significant(6.022e23, 3), '6.02×10^23')
        self.assertEqual(S.format_significant(0.0001234, 3), '0.000123')
        self.assertEqual(S.format_significant(1.234e-5, 3), '1.23×10^-5')
        self.assertEqual(S.format_significant(58.44, 5, trim=True), '58.44')
        self.assertEqual(S.format_significant(18.015, 5, trim=True), '18.015')
        self.assertEqual(S.format_significant(100.086, 5, trim=True), '100.09')
        self.assertEqual(S.format_significant(1234.5, 4), '1235')
        self.assertEqual(S.format_significant(9.9999, 3), '10.0')
        self.assertEqual(S.format_significant(0, 3), '0')
        self.assertEqual(S.format_percent(11.19067), '11.19 %')
        self.assertEqual(S.format_quantity(35.744, 'g', 3), '35.7 g')
        with self.assertRaises(ValueError):
            S.format_significant(float('nan'), 3)
        with self.assertRaises(ValueError):
            S.format_significant(1, 0)


class TestFormulaParsing(StoichTestCase):
    def test_formula_cases(self):
        cases = [
            ('H2O', {'H': 2, 'O': 1}, 0, 1, None),
            ('NaCl', {'Na': 1, 'Cl': 1}, 0, 1, None),
            ('CaCO3', {'Ca': 1, 'C': 1, 'O': 3}, 0, 1, None),
            ('Ca(OH)2', {'Ca': 1, 'O': 2, 'H': 2}, 0, 1, None),
            ('Al2(SO4)3', {'Al': 2, 'S': 3, 'O': 12}, 0, 1, None),
            ('K4[Fe(CN)6]', {'K': 4, 'Fe': 1, 'C': 6, 'N': 6}, 0, 1, None),
            ('CuSO4·5H2O', {'Cu': 1, 'S': 1, 'O': 9, 'H': 10}, 0, 1, None),
            ('CuSO4.5H2O', {'Cu': 1, 'S': 1, 'O': 9, 'H': 10}, 0, 1, None),
            ('CaSO4·2H2O', {'Ca': 1, 'S': 1, 'O': 6, 'H': 4}, 0, 1, None),
            ('Fe2(SO4)3', {'Fe': 2, 'S': 3, 'O': 12}, 0, 1, None),
            ('C6H12O6', {'C': 6, 'H': 12, 'O': 6}, 0, 1, None),
            ('CH3CH2OH', {'C': 2, 'H': 6, 'O': 1}, 0, 1, None),
            ('[Cu(NH3)4]SO4·H2O', {'Cu': 1, 'N': 4, 'H': 14, 'S': 1, 'O': 5}, 0, 1, None),
            ('NH4+', {'N': 1, 'H': 4}, 1, 1, None),
            ('Fe2+', {'Fe': 1}, 2, 1, None),
            ('Fe3+', {'Fe': 1}, 3, 1, None),
            ('Fe^2+', {'Fe': 1}, 2, 1, None),
            ('Fe^{2+}', {'Fe': 1}, 2, 1, None),
            ('MnO4^-', {'Mn': 1, 'O': 4}, -1, 1, None),
            ('MnO4-', {'Mn': 1, 'O': 4}, -1, 1, None),
            ('SO4^2-', {'S': 1, 'O': 4}, -2, 1, None),
            ('SO4^{2-}', {'S': 1, 'O': 4}, -2, 1, None),
            ('Cr2O7^2-', {'Cr': 2, 'O': 7}, -2, 1, None),
            ('[Fe(CN)6]3-', {'Fe': 1, 'C': 6, 'N': 6}, -3, 1, None),
            ('[Fe(CN)6]^3-', {'Fe': 1, 'C': 6, 'N': 6}, -3, 1, None),
            ('O2^2-', {'O': 2}, -2, 1, None),
            ('O2^-', {'O': 2}, -1, 1, None),
            ('H3O+', {'H': 3, 'O': 1}, 1, 1, None),
            ('OH-', {'O': 1, 'H': 1}, -1, 1, None),
            ('H+', {'H': 1}, 1, 1, None),
            ('^{238}_{92}U', {'U': 1}, 0, 1, None),
            ('^238U', {'U': 1}, 0, 1, None),
            ('[238U]', {'U': 1}, 0, 1, None),
            ('D2O', {'H': 2, 'O': 1}, 0, 1, None),
            ('^2H2O', {'H': 2, 'O': 1}, 0, 1, None),
            ('H₂O', {'H': 2, 'O': 1}, 0, 1, None),
            ('SO₄²⁻', {'S': 1, 'O': 4}, -2, 1, None),
            ('Fe²⁺', {'Fe': 1}, 2, 1, None),
            ('NH₄⁺', {'N': 1, 'H': 4}, 1, 1, None),
            ('\\ce{MnO4^-}', {'Mn': 1, 'O': 4}, -1, 1, None),
            ('\\mathrm{H_2O}', {'H': 2, 'O': 1}, 0, 1, None),
            ('2H2O', {'H': 2, 'O': 1}, 0, 2, None),
            ('CuSO4·5H2O(s)', {'Cu': 1, 'S': 1, 'O': 9, 'H': 10}, 0, 1, 's'),
            ('H2O(l)', {'H': 2, 'O': 1}, 0, 1, 'l'),
            ('e-', {}, -1, 1, None),
        ]
        for formula, elements, charge, coefficient, state in cases:
            parsed = S.parse_formula(formula)
            self.assertEqual(parsed['elements'], elements, formula)
            self.assertEqual(parsed['charge'], charge, formula)
            self.assertEqual(parsed['coefficient'], coefficient, formula)
            self.assertEqual(parsed['state'], state, formula)
        keys = {S.parse_formula(f)['key'] for f in ['Fe2+', 'Fe^2+', 'Fe^{2+}', 'Fe²⁺']}
        self.assertEqual(len(keys), 1)
        self.assertEqual(S.parse_formula('CuSO4·5H2O')['key'], S.parse_formula('CuSO4.5H2O')['key'])
        self.assertEqual(S.canonical_formula('C6H12O6'), 'C6H12O6')
        self.assertEqual(S.canonical_formula('Fe^2+'), 'Fe^2+')
        self.assertEqual(S.parse_formula('D2O')['isotopes'], [{'symbol': 'H', 'mass_number': 2, 'count': 2}])
        self.assertEqual(S.parse_formula('^{238}U')['isotopes'], [{'symbol': 'U', 'mass_number': 238, 'count': 1}])

    def test_invalid_formulas(self):
        for bad in ['Xx2', 'H2O(', 'H2O)', '2', '', 'NaCl)', 'Ca(OH', '2+']:
            with self.assertRaises(S.FormulaError, msg=bad) as ctx:
                S.parse_formula(bad)
            self.assertEqual(ctx.exception.code, 'FORMULA_ERROR')


class TestMolarMass(StoichTestCase):
    def test_acceptance_values(self):
        cases = [
            ('H2O', 18.015, '18.015'),
            ('NaCl', 58.44, '58.44'),
            ('CaCO3', 100.086, '100.09'),
            ('H2SO4', 98.072, '98.072'),
            ('C6H12O6', 180.156, '180.16'),
            ('CuSO4·5H2O', 249.677, '249.68'),
            ('Ca(OH)2', 74.092, '74.092'),
            ('KMnO4', 158.032, '158.03'),
            ('NH4NO3', 80.043, '80.043'),
            ('Fe2(SO4)3', 399.858, '399.86'),
            ('D2O', 19.999, '19.999'),
            ('^{238}U', 238, '238'),
        ]
        for formula, value, formatted in cases:
            mm = S.molar_mass(formula)
            self.assertClose(mm['value'], value, 1e-9, formula)
            self.assertEqual(mm['formatted'], formatted, formula)
            self.assertEqual(mm['unit'], 'g/mol')
            self.assertEqual(S.format_molar_mass(formula), f'{formatted} g/mol')
        self.assertClose(S.molar_mass('e-')['value'], 0.000548579909065, 1e-12)

    def test_percent_composition(self):
        water = S.percent_composition('H2O')
        self.assertClose(water['by_element']['H'], 11.19067443796836, 1e-9)
        self.assertClose(water['by_element']['O'], 88.80932556203163, 1e-9)
        self.assertEqual([c['percent_formatted'] for c in water['composition']], ['11.19 %', '88.81 %'])
        self.assertEqual(water['formatted'], 'H 11.19 %, O 88.81 %')
        self.assertClose(sum(c['percent'] for c in water['composition']), 100.0, 1e-9)
        for formula in ['H2O', 'CaCO3', 'CuSO4·5H2O', 'C6H12O6', 'Fe2(SO4)3']:
            pc = S.percent_composition(formula)
            self.assertClose(sum(c['percent'] for c in pc['composition']), 100.0, 1e-9, formula)

    def test_additivity(self):
        self.assertClose(
            S.molar_mass('CuSO4·5H2O')['value'],
            S.molar_mass('CuSO4')['value'] + 5 * S.molar_mass('H2O')['value'],
            1e-12,
        )
        self.assertClose(
            S.molar_mass('Al2(SO4)3')['value'],
            2 * S.ATOMIC_WEIGHTS['Al'] + 3 * S.molar_mass('SO4')['value'],
            1e-12,
        )


class TestEquations(StoichTestCase):
    def test_balancing_cases(self):
        cases = [
            ('H2 + O2 -> H2O', [2, 1, 2], '2H2 + O2 → 2H2O'),
            ('2H2 + O2 -> 2H2O', [2, 1, 2], '2H2 + O2 → 2H2O'),
            ('CH4 + O2 -> CO2 + H2O', [1, 2, 1, 2], 'CH4 + 2O2 → CO2 + 2H2O'),
            ('C3H8 + O2 -> CO2 + H2O', [1, 5, 3, 4], 'C3H8 + 5O2 → 3CO2 + 4H2O'),
            ('Fe + Cl2 -> FeCl3', [2, 3, 2], '2Fe + 3Cl2 → 2FeCl3'),
            ('MnO4- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O', [1, 5, 8, 1, 5, 4], 'MnO4- + 5Fe2+ + 8H+ → Mn2+ + 5Fe3+ + 4H2O'),
            ('CuSO4·5H2O -> CuSO4 + H2O', [1, 1, 5], 'CuSO4·5H2O → CuSO4 + 5H2O'),
            ('NH4+ + OH- -> NH3 + H2O', [1, 1, 1, 1], 'NH4+ + OH- → NH3 + H2O'),
            ('C6H12O6 + O2 -> CO2 + H2O', [1, 6, 6, 6], 'C6H12O6 + 6O2 → 6CO2 + 6H2O'),
            ('N2 + 3H2 <=> 2NH3', [1, 3, 2], 'N2 + 3H2 ⇌ 2NH3'),
            ('N2 + H2 ->[catalyst][heat] NH3', [1, 3, 2], 'N2 + 3H2 →[catalyst][heat] 2NH3'),
            ('Zn + CuSO4 -> ZnSO4 + Cu', [1, 1, 1, 1], 'Zn + CuSO4 → ZnSO4 + Cu'),
            ('AgNO3 + NaCl -> AgCl(s) + NaNO3', [1, 1, 1, 1], 'AgNO3 + NaCl → AgCl(s) + NaNO3'),
            ('Na + H2O -> NaOH + H2', [2, 2, 2, 1], '2Na + 2H2O → 2NaOH + H2'),
            ('Cu + HNO3 -> Cu(NO3)2 + NO + H2O', [3, 8, 3, 2, 4], '3Cu + 8HNO3 → 3Cu(NO3)2 + 2NO + 4H2O'),
            ('KMnO4 + HCl -> KCl + MnCl2 + Cl2 + H2O', [2, 16, 2, 2, 5, 8], '2KMnO4 + 16HCl → 2KCl + 2MnCl2 + 5Cl2 + 8H2O'),
            ('Cr2O7^2- + Fe^2+ + H^+ -> Cr^3+ + Fe^3+ + H2O', [1, 6, 14, 2, 6, 7], 'Cr2O7^2- + 6Fe^2+ + 14H^+ → 2Cr^3+ + 6Fe^3+ + 7H2O'),
            ('Ca3(PO4)2 + H2SO4 -> CaSO4 + H3PO4', [1, 3, 3, 2], 'Ca3(PO4)2 + 3H2SO4 → 3CaSO4 + 2H3PO4'),
            ('H2O2 -> H2O + O2', [2, 2, 1], '2H2O2 → 2H2O + O2'),
            ('KClO3 -> KCl + O2', [2, 2, 3], '2KClO3 → 2KCl + 3O2'),
            ('C2H5OH + O2 -> CO2 + H2O', [1, 3, 2, 3], 'C2H5OH + 3O2 → 2CO2 + 3H2O'),
            ('NH3 + O2 -> NO + H2O', [4, 5, 4, 6], '4NH3 + 5O2 → 4NO + 6H2O'),
            ('P4 + O2 -> P4O10', [1, 5, 1], 'P4 + 5O2 → P4O10'),
            ('C4H10 + O2 -> CO2 + H2O', [2, 13, 8, 10], '2C4H10 + 13O2 → 8CO2 + 10H2O'),
            ('Fe2O3 + CO -> Fe + CO2', [1, 3, 2, 3], 'Fe2O3 + 3CO → 2Fe + 3CO2'),
            ('CaCO3 ->[Δ] CaO + CO2', [1, 1, 1], 'CaCO3 →[Δ] CaO + CO2'),
            ('\\ce{2H2 + O2 -> 2H2O}', [2, 1, 2], '2H2 + O2 → 2H2O'),
            ('2H2 + O2 \\rightarrow 2H2O', [2, 1, 2], '2H2 + O2 → 2H2O'),
            ('H2 + O2 = H2O', [2, 1, 2], '2H2 + O2 → 2H2O'),
            ('CH4+O2->CO2+2H2O', [1, 2, 1, 2], 'CH4 + 2O2 → CO2 + 2H2O'),
            ('H₂ + O₂ → H₂O', [2, 1, 2], '2H2 + O2 → 2H2O'),
        ]
        for equation, coefficients, formatted in cases:
            result = S.balance_equation(equation)
            self.assertEqual(result['coefficients'], coefficients, equation)
            self.assertEqual(result['equation'], formatted, equation)
            self.assertTrue(result['verified'], equation)
            self.assertTrue(result['balanced'], equation)
            self.assertEqual(result['balance']['charge'], 0, equation)
            for residual in result['balance']['elements'].values():
                self.assertEqual(residual, 0, equation)
            expected_latex = '\\ce{' + formatted.replace('→', '->').replace('⇌', '<=>') + '}'
            self.assertEqual(result['latex'], expected_latex, equation)
            self.assertGreaterEqual(len(result['steps']), 4)

    def test_parse_equation_and_errors(self):
        with_states = S.parse_equation('AgNO3 + NaCl -> AgCl(s) + NaNO3')
        self.assertTrue(with_states['balanced'])
        self.assertEqual([t['state'] for t in with_states['terms']], [None, None, 's', None])
        self.assertEqual([t['side'] for t in with_states['terms']], ['reactant', 'reactant', 'product', 'product'])
        conditions = S.parse_equation('N2 + H2 ->[catalyst][heat] NH3')
        self.assertEqual(conditions['conditions'], {'above': 'catalyst', 'below': 'heat'})
        self.assertFalse(conditions['balanced'])
        self.assertFalse(S.parse_equation('H2 + O2 -> H2O')['balanced'])
        self.assertTrue(S.parse_equation('2H2 + O2 -> 2H2O')['balanced'])
        with self.assertRaises(S.EquationError):
            S.parse_equation('H2 + O2 -> H2O', {'require_balanced': True})
        for bad in ['NaCl + H2O -> NaOH + Cl2', 'H2 + O2 H2O', 'H2 + O2 ->', '-> H2O',
                    'H2 + O2 -> H2O + H2O', 'Xx2 + O2 -> XxO']:
            with self.assertRaises(S.ChemError, msg=bad):
                S.balance_equation(bad)
        with self.assertRaises(S.EquationError):
            S.parse_equation('')
        # Round-trip balanced equations.
        for equation, coefficients in [
            ('CH4 + O2 -> CO2 + H2O', [1, 2, 1, 2]),
            ('MnO4- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O', [1, 5, 8, 1, 5, 4]),
        ]:
            balanced = S.balance_equation(equation)
            reparsed = S.parse_equation(balanced['equation'])
            self.assertTrue(reparsed['balanced'])
            self.assertEqual(reparsed['coefficients'], coefficients)

    def test_conservation_invariants(self):
        equations = [
            'CH4 + 2O2 -> CO2 + 2H2O',
            '2Na + 2H2O -> 2NaOH + H2',
            'MnO4- + 5Fe2+ + 8H+ -> Mn2+ + 5Fe3+ + 4H2O',
            'Cr2O7^2- + 6Fe^2+ + 14H^+ -> 2Cr^3+ + 6Fe^3+ + 7H2O',
            '2KClO3 -> 2KCl + 3O2',
            'Ca3(PO4)2 + 3H2SO4 -> 3CaSO4 + 2H3PO4',
        ]
        for eq in equations:
            balanced = S.balance_equation(eq)
            left_mass = right_mass = 0.0
            atoms_left = {}
            atoms_right = {}
            charge_left = charge_right = 0
            for term in balanced['terms']:
                mm = S.molar_mass(term['formula'])['value']
                if term['side'] == 'reactant':
                    left_mass += term['coefficient'] * mm
                    charge_left += term['coefficient'] * term['charge']
                    for el, n in term['elements'].items():
                        atoms_left[el] = atoms_left.get(el, 0) + n * term['coefficient']
                else:
                    right_mass += term['coefficient'] * mm
                    charge_right += term['coefficient'] * term['charge']
                    for el, n in term['elements'].items():
                        atoms_right[el] = atoms_right.get(el, 0) + n * term['coefficient']
            self.assertClose(left_mass, right_mass, 1e-10, eq)
            self.assertEqual(atoms_left, atoms_right, eq)
            self.assertEqual(charge_left, charge_right, eq)


class TestStoichiometry(StoichTestCase):
    def test_section_6_checks(self):
        first = S.stoichiometry({
            'equation': '2H2 + O2 -> 2H2O',
            'given': {'species': 'H2', 'mass': 4.0},
            'find': 'H2O',
        })
        self.assertTrue(first['ok'])
        self.assertEqual(first['equation'], '2H2 + O2 → 2H2O')
        self.assertEqual(first['target']['formatted'], '35.7 g')
        self.assertClose(first['target']['mass'], 35.74404761904762, 1e-12)
        self.assertClose(first['target']['moles'], 1.9841269841269842, 1e-12)
        self.assertClose(first['given']['moles'], 1.9841269841269842, 1e-12)
        self.assertEqual(first['target']['unit'], 'g')
        self.assertEqual(first['result']['formatted'], '35.7 g')
        self.assertTrue(first['was_balanced'])
        self.assertGreaterEqual(len(first['steps']), 5)
        self.assertIn('2.016 g/mol', first['steps'][1]['detail'])
        self.assertIn('18.015 g/mol', first['steps'][1]['detail'])

        second = S.limiting_reagent({
            'equation': '2H2 + O2 -> 2H2O',
            'reactants': [{'species': 'H2', 'mass': 10.0}, {'species': 'O2', 'mass': 32.0}],
            'product': 'H2O',
        })
        self.assertEqual(second['limiting'], ['O2'])
        self.assertEqual(second['limiting_species'], 'O2')
        self.assertFalse(second['limiting_tied'])
        self.assertEqual(second['product']['formatted'], '36.0 g')
        self.assertClose(second['product']['quantity']['value'], 36.032252015750984, 1e-12)
        self.assertEqual(len(second['excess']), 1)
        self.assertEqual(second['excess'][0]['species'], 'H2')
        self.assertEqual(second['excess'][0]['formatted'], '5.97 g')
        self.assertClose(second['excess'][0]['remaining_mass'], 5.967747984249016, 1e-12)
        h2 = next(r for r in second['reactants'] if r['species'] == 'H2')
        o2 = next(r for r in second['reactants'] if r['species'] == 'O2')
        self.assertFalse(h2['limiting'])
        self.assertTrue(o2['limiting'])
        self.assertEqual(o2['remaining_moles'], 0)
        self.assertClose(h2['remaining_moles'], 2.9601924525044723, 1e-12)
        self.assertGreaterEqual(len(second['steps']), 6)

        yielded = S.limiting_reagent({
            'equation': '2H2 + O2 -> 2H2O',
            'reactants': {'H2': '10.0 g', 'O2': '32.0 g'},
            'product': 'H2O',
            'actualYield': '30.0 g',
        })
        self.assertClose(yielded['yield']['percent'], 83.25874271440466, 1e-12)
        self.assertEqual(yielded['yield']['percent_formatted'], '83.3 %')
        self.assertClose(yielded['yield']['actual']['mass'], 30.0, 1e-12)
        self.assertFalse(yielded['yield']['exceeds_theoretical'])

        from_percent = S.limiting_reagent({
            'equation': '2H2 + O2 -> 2H2O',
            'reactants': {'H2': '10.0 g', 'O2': '32.0 g'},
            'product': 'H2O',
            'percentYield': 85,
        })
        self.assertEqual(from_percent['yield']['percent'], 85)
        self.assertClose(from_percent['yield']['actual']['mass'], yielded['theoretical_yield']['mass'] * 0.85, 1e-10)

        over = S.percent_yield({'theoretical': 36.0, 'actual': 40.0})
        self.assertClose(over['percent'], 111.1111111111111, 1e-9)
        self.assertEqual(over['formatted'], '111 %')
        self.assertTrue(over['exceeds_theoretical'])

    def test_quantity_pathways_and_wrappers(self):
        base = {'equation': '2H2 + O2 -> 2H2O'}
        self.assertEqual(S.stoichiometry({**base, 'given': {'species': 'H2', 'moles': 2.0}, 'find': 'H2O'})['target']['formatted'], '36.0 g')
        self.assertEqual(
            S.stoichiometry({**base, 'given': {'species': 'H2', 'particles': S.AVOGADRO}, 'find': 'H2O'})['target']['formatted'],
            '18.0 g',
        )
        by_volume = S.stoichiometry({**base, 'given': {'species': 'O2', 'volume': 22.4, 'unit': 'L'}, 'find': 'H2O'})
        self.assertEqual(by_volume['target']['formatted'], '36.0 g')
        self.assertClose(by_volume['given']['moles'], 22.4 / S.STP_MOLAR_VOLUME, 1e-12)
        self.assertEqual(
            S.stoichiometry({**base, 'given': {'species': 'H2', 'mass': 4.0}, 'find': {'species': 'H2O', 'kind': 'moles'}})['target']['formatted'],
            '1.98 mol',
        )
        self.assertEqual(
            S.stoichiometry({**base, 'given': {'species': 'H2', 'mass': 4.0}, 'find': {'species': 'H2O', 'kind': 'particles'}})['target']['formatted'],
            '1.19×10^24 particles',
        )
        self.assertEqual(
            S.stoichiometry({**base, 'given': {'species': 'H2', 'mass': 4.0}, 'find': {'species': 'O2', 'kind': 'volume'}})['target']['formatted'],
            '22.2 L',
        )
        self.assertEqual(
            S.stoichiometry({**base, 'given': {'species': 'H2', 'mass': 4.0}, 'find': {'species': 'O2', 'unit': 'mL'}})['target']['formatted'],
            '22200 mL',
        )
        self.assertEqual(
            S.stoichiometry({**base, 'given': {'species': 'H2', 'mass': 4.0}, 'find': {'species': 'H2O', 'unit': 'kg'}})['target']['formatted'],
            '0.0357 kg',
        )
        self.assertEqual(S.stoichiometry({**base, 'given': '4.0 g H2', 'find': 'H2O'})['target']['formatted'], '35.7 g')
        self.assertEqual(S.stoichiometry({**base, 'given': 'H2: 4.0 g', 'find': 'H2O:mol'})['target']['formatted'], '1.98 mol')

        methane = S.stoichiometry({
            'equation': 'CH4 + O2 -> CO2 + H2O',
            'given': {'species': 'CH4', 'mass': 16.04},
            'find': 'H2O',
        })
        self.assertFalse(methane['was_balanced'])
        self.assertEqual(methane['equation'], 'CH4 + 2O2 → CO2 + 2H2O')
        self.assertEqual(methane['target']['formatted'], '36.0 g')
        with self.assertRaises(S.StoichiometryError):
            S.stoichiometry({'equation': 'H2 + O2 -> H2O', 'given': {'species': 'H2', 'mass': 4.0}, 'find': 'H2O', 'autoBalance': False})

        self.assertEqual(
            S.volume_mass({'equation': 'N2 + 3H2 -> 2NH3', 'given': {'species': 'N2', 'volume': 10.0, 'unit': 'L'}, 'find': 'NH3'})['target']['formatted'],
            '15.2 g',
        )
        self.assertEqual(
            S.volume_volume({'equation': 'N2 + 3H2 -> 2NH3', 'given': {'species': 'N2', 'volume': 10.0, 'unit': 'L'}, 'find': 'NH3'})['target']['formatted'],
            '20.0 L',
        )
        self.assertEqual(
            S.mass_volume({'equation': 'Zn + 2HCl -> ZnCl2 + H2', 'given': {'species': 'Zn', 'mass': 6.54}, 'find': 'H2'})['target']['formatted'],
            '2.24 L',
        )
        self.assertEqual(
            S.mass_mass({'equation': 'CaCO3 -> CaO + CO2', 'given': {'species': 'CaCO3', 'mass': 100.0}, 'find': 'CaO'})['target']['formatted'],
            '56.0 g',
        )
        self.assertEqual(
            S.mole_mass({'equation': '2H2 + O2 -> 2H2O', 'given': {'species': 'H2', 'moles': 2.0}, 'find': 'H2O'})['target']['formatted'],
            '36.0 g',
        )
        self.assertEqual(
            S.mass_mole({'equation': '2H2 + O2 -> 2H2O', 'given': {'species': 'H2', 'mass': 4.0}, 'find': 'H2O'})['target']['formatted'],
            '1.98 mol',
        )
        self.assertEqual(
            S.mole_mole({'equation': '2H2 + O2 -> 2H2O', 'given': {'species': 'H2', 'moles': 2.0}, 'find': 'H2O'})['target']['formatted'],
            '2.00 mol',
        )

    def test_extra_forms(self):
        self.assertEqual(S.balance_equation('CH3COOH + NaOH -> CH3COONa + H2O')['equation'], 'CH3COOH + NaOH → CH3COONa + H2O')
        self.assertEqual(S.balance_equation('2MnO4^- + 5C2O4^2- + 16H+ -> 2Mn2+ + 10CO2 + 8H2O')['coefficients'], [2, 5, 16, 2, 10, 8])
        self.assertEqual(S.balance_equation('2S2O3^2- + I2 -> S4O6^2- + 2I-')['coefficients'], [2, 1, 1, 2])
        self.assertEqual(S.balance_equation('4FeS2 + 11O2 -> 2Fe2O3 + 8SO2')['coefficients'], [4, 11, 2, 8])
        self.assertEqual(S.balance_equation('Al4C3 + 12H2O -> 4Al(OH)3 + 3CH4')['coefficients'], [1, 12, 4, 3])
        self.assertEqual(S.balance_equation('Fe3+ + 6CN- -> [Fe(CN)6]3-')['coefficients'], [1, 6, 1])
        self.assertEqual(S.balance_equation('N2 + H2 -> [catalyst][heat] NH3')['equation'], 'N2 + 3H2 →[catalyst][heat] 2NH3')
        self.assertEqual(S.balance_equation('CaCO3 -> [Δ] CaO + CO2')['equation'], 'CaCO3 →[Δ] CaO + CO2')
        self.assertEqual(S.balance_equation('Fe2+ + 2OH- -> Fe(OH)2(s)')['coefficients'], [1, 2, 1])
        self.assertEqual(S.balance_equation('NH3 + HCl -> NH4Cl')['coefficients'], [1, 1, 1])
        self.assertEqual(S.balance_equation('Cu + 2H2SO4 -> CuSO4 + SO2 + 2H2O')['coefficients'], [1, 2, 1, 1, 2])
        self.assertEqual(S.balance_equation('5Fe2+ + MnO4- + 8H+ -> 5Fe3+ + Mn2+ + 4H2O')['coefficients'], [5, 1, 8, 5, 1, 4])
        alias = S.stoichiometry({'equation': '2H2 + O2 -> 2H2O', 'given': {'species': 'H2', 'mass': 4.0}, 'target': 'H2O'})
        self.assertEqual(alias['target']['formatted'], '35.7 g')
        delegated = S.stoichiometry({
            'equation': '2H2 + O2 -> 2H2O',
            'given': [{'species': 'H2', 'mass': 10.0}, {'species': 'O2', 'mass': 32.0}],
            'find': 'H2O',
        })
        self.assertEqual(delegated['kind'], 'limiting-reagent')
        self.assertEqual(delegated['limiting'], ['O2'])
        self.assertEqual(delegated['product']['formatted'], '36.0 g')
        one = S.stoichiometry({'equation': '2H2 + O2 -> 2H2O', 'given': [{'species': 'H2', 'mass': 4.0}], 'find': 'H2O'})
        self.assertEqual(one['kind'], 'stoichiometry')
        self.assertEqual(one['target']['formatted'], '35.7 g')
        moles_yield = S.limiting_reagent({
            'equation': '2H2 + O2 -> 2H2O',
            'reactants': {'H2': '10.0 g', 'O2': '32.0 g'},
            'product': 'H2O',
            'actualYield': {'moles': 1.0},
        })
        self.assertClose(moles_yield['yield']['percent'], 1.0 / 2.0001250078 * 100, 1e-9)
        self.assertClose(moles_yield['yield']['actual']['mass'], 18.015, 1e-12)
        string_percent = S.limiting_reagent({
            'equation': '2H2 + O2 -> 2H2O',
            'reactants': {'H2': '10.0 g', 'O2': '32.0 g'},
            'product': 'H2O',
            'percentYield': '85%',
        })
        self.assertEqual(string_percent['yield']['percent'], 85)
        find_product = S.limiting_reagent({
            'equation': '2H2 + O2 -> 2H2O',
            'reactants': {'H2': '10.0 g', 'O2': '32.0 g'},
            'find': 'H2O',
        })
        self.assertEqual(find_product['product']['formatted'], '36.0 g')
        self.assertClose(S.molar_mass('H2O', {'weights': {'H': 1.0}})['value'], 17.999, 1e-12)
        self.assertClose(S.molar_mass('^2H2O')['value'], 19.999, 1e-12)
        self.assertAlmostEqual(S.resolve_temperature('25 °C'), 298.15, places=9)
        self.assertAlmostEqual(S.resolve_temperature('77 °F'), 298.15, places=9)
        self.assertAlmostEqual(S.resolve_pressure('760 mmHg'), 1.0, places=12)
        self.assertAlmostEqual(S.resolve_pressure('101.325 kPa'), 1.0, places=12)
        self.assertClose(S.molar_volume({'temperature': '25 °C'}), 24.465403697038127, 1e-12)
        self.assertEqual(S.moles_to_quantity(1.0, 'volume', 'O2')['value'], S.STP_MOLAR_VOLUME)
        self.assertClose(S.quantity_to_moles({'mass': 18.015}, 'H2O')['moles'], 1.0, 1e-12)
        self.assertClose(S.parse_quantity('1.2e24 molecules')['value'], 1.2e24, 1e-12)
        self.assertClose(S.parse_quantity('4.0 grams of H2')['value'], 4.0, 1e-12)
        self.assertEqual(S.parse_quantity('4.0 grams of H2')['species'], 'H2')
        self.assertEqual(S.parse_quantity('250 mL')['unit'], 'L')

    def test_limiting_details(self):
        tie = S.limiting_reagent({'equation': '2H2 + O2 -> 2H2O', 'reactants': {'H2': '4.032 g', 'O2': '31.998 g'}})
        self.assertEqual(tie['limiting'], ['H2', 'O2'])
        self.assertTrue(tie['limiting_tied'])
        self.assertIsNone(tie['limiting_species'])
        self.assertEqual(tie['excess'], [])
        self.assertEqual(tie['product']['formatted'], '36.0 g')
        single = S.limiting_reagent({'equation': '2H2 + O2 -> 2H2O', 'reactants': [{'species': 'H2', 'mass': 4.0}]})
        self.assertEqual(single['limiting'], ['H2'])
        self.assertEqual(single['assumed_excess'], ['O2'])
        self.assertEqual(single['product']['formatted'], '35.7 g')
        ammonia = S.limiting_reagent({
            'equation': 'N2 + 3H2 -> 2NH3',
            'reactants': {'N2': '28.0 g', 'H2': '6.0 g'},
            'product': 'NH3',
        })
        self.assertEqual(ammonia['limiting'], ['H2'])
        self.assertEqual(ammonia['product']['formatted'], '33.8 g')
        self.assertEqual(ammonia['excess'][0]['formatted'], '0.208 g')
        volume_product = S.limiting_reagent({
            'equation': '2H2 + O2 -> 2H2O',
            'reactants': {'H2': '10.0 g', 'O2': '32.0 g'},
            'product': {'species': 'H2O', 'kind': 'volume'},
        })
        self.assertEqual(volume_product['product']['formatted'], '44.8 L')

        # Independent extent invariant on another reaction.
        rust = S.limiting_reagent({
            'equation': 'Fe2O3 + 3CO -> 2Fe + 3CO2',
            'reactants': [{'species': 'Fe2O3', 'mass': 159.69}, {'species': 'CO', 'mass': 84.03}],
            'product': 'Fe',
        })
        extent_fe = (159.69 / S.molar_mass('Fe2O3')['value']) / 1
        extent_co = (84.03 / S.molar_mass('CO')['value']) / 3
        min_extent = min(extent_fe, extent_co)
        self.assertClose(rust['product']['quantity']['value'], 2 * min_extent * S.molar_mass('Fe')['value'], 1e-9)
        self.assertEqual(rust['limiting'][0], 'Fe2O3' if extent_fe <= extent_co else 'CO')
        for reactant in rust['reactants']:
            self.assertClose(reactant['consumed_moles'], reactant['coefficient'] * min_extent, 1e-12)
            self.assertGreaterEqual(reactant['remaining_moles'], 0)
            self.assertClose(reactant['remaining_mass'], reactant['remaining_moles'] * reactant['molar_mass'], 1e-12)

        with self.assertRaises(S.StoichiometryError):
            S.limiting_reagent({'equation': '2H2 + O2 -> 2H2O', 'reactants': [{'species': 'CH4', 'mass': 4.0}]})
        with self.assertRaises(S.StoichiometryError):
            S.limiting_reagent({'equation': '2H2 + O2 -> 2H2O', 'reactants': []})


class TestQuantities(StoichTestCase):
    def test_gas_volumes_and_conversions(self):
        self.assertAlmostEqual(S.molar_volume(), 22.413969545014133, places=12)
        self.assertAlmostEqual(S.molar_volume({'standard': 'SATP'}), 24.78957029602388, places=12)
        self.assertEqual(S.format_significant(S.moles_to_gas_volume(1.0), 3) + ' L', '22.4 L')
        self.assertEqual(S.convert_quantity({'formula': 'O2', 'value': 1.0, 'from': 'mol', 'to': 'L'})['formatted'], '22.4 L')
        self.assertEqual(
            S.convert_quantity({'formula': 'O2', 'value': 1.0, 'from': 'mol', 'to': 'L', 'standard': 'SATP'})['formatted'],
            '24.8 L',
        )
        self.assertEqual(
            S.convert_quantity({'formula': 'O2', 'value': 1.0, 'from': 'mol', 'to': 'L', 'temperature': 25, 'temperatureUnit': 'C'})['formatted'],
            '24.5 L',
        )
        self.assertEqual(
            S.convert_quantity({'formula': 'O2', 'value': 1.0, 'from': 'mol', 'to': 'L', 'pressure': 1, 'pressureUnit': 'bar'})['formatted'],
            '22.7 L',
        )
        self.assertEqual(S.convert_quantity('H2O', 18.015, 'g', 'mol')['formatted'], '1.00 mol')
        self.assertEqual(
            S.convert_quantity({'formula': 'H2O', 'value': 18.015, 'from': 'g', 'to': 'particles'})['formatted'],
            '6.02×10^23 particles',
        )
        self.assertEqual(
            S.convert_quantity({'formula': 'H2O', 'value': 3.011e23, 'from': 'particles', 'to': 'mol'})['formatted'],
            '0.500 mol',
        )
        self.assertEqual(S.convert_quantity({'formula': 'O2', 'value': 32.0, 'from': 'g', 'to': 'L'})['formatted'], '22.4 L')
        self.assertEqual(S.convert_quantity({'formula': 'CO2', 'value': 250, 'from': 'mL', 'to': 'mol'})['formatted'], '0.0112 mol')
        self.assertEqual(S.convert_quantity({'formula': 'NaCl', 'value': 2.5, 'from': 'kg', 'to': 'mol'})['formatted'], '42.8 mol')
        self.assertEqual(S.convert_quantity({'formula': 'H2O', 'value': 1.0, 'from': 'mol', 'to': 'mL'})['formatted'], '22400 mL')
        self.assertEqual(S.convert_quantity({'formula': 'H2O', 'value': 1.0, 'from': 'mol', 'to': 'kg'})['formatted'], '0.0180 kg')
        self.assertClose(S.grams_to_moles(18.015, 'H2O'), 1.0, 1e-12)
        self.assertClose(S.moles_to_grams(0.5, 'H2O'), 9.0075, 1e-12)
        self.assertClose(S.moles_to_particles(0.5), 0.5 * S.AVOGADRO, 1e-12)
        self.assertClose(S.particles_to_moles(S.moles_to_particles(0.5)), 0.5, 1e-12)
        self.assertClose(S.gas_volume_to_moles(S.moles_to_gas_volume(0.5)), 0.5, 1e-12)
        self.assertClose(S.molar_volume({'temperature': 298.15, 'pressure': 1}), 24.465403697038127, 1e-12)
        with self.assertRaises(S.StoichiometryError):
            S.convert_quantity({'formula': 'O2', 'value': 1, 'from': 'mol', 'to': 'bogus'})
        with self.assertRaises(S.StoichiometryError):
            S.grams_to_moles(-1, 'H2O')
        with self.assertRaises(S.StoichiometryError):
            S.molar_volume({'temperature': -10})

    def test_parse_quantity(self):
        g = S.parse_quantity('4.0 g')
        self.assertEqual((g['kind'], g['value'], g['original_unit']), ('mass', 4.0, 'g'))
        ml = S.parse_quantity('250 mL')
        self.assertEqual(ml['kind'], 'volume')
        self.assertClose(ml['value'], 0.25, 1e-12)
        self.assertEqual(ml['original_unit'], 'mL')
        mol = S.parse_quantity('0.50 mol')
        self.assertEqual((mol['kind'], mol['value']), ('moles', 0.5))
        particles = S.parse_quantity('6.022e23 particles')
        self.assertEqual(particles['kind'], 'particles')
        self.assertEqual(particles['value'], 6.022e23)
        self.assertEqual(S.parse_quantity('4.0 g H2')['species'], 'H2')
        kg = S.parse_quantity({'mass': 4.0, 'unit': 'kg'})
        self.assertEqual((kg['kind'], kg['value'], kg['original_unit']), ('mass', 4000.0, 'kg'))
        self.assertEqual(S.resolve_kind('moles'), 'moles')
        self.assertEqual(S.resolve_kind('mL'), 'volume')
        self.assertEqual(S.base_unit_for_kind('mass'), 'g')
        for bad in ['4.0 bananas', 'not a quantity']:
            with self.assertRaises(S.StoichiometryError):
                S.parse_quantity(bad)
        with self.assertRaises(S.StoichiometryError):
            S.parse_quantity({'mass': 4, 'unit': 'L'})
        with self.assertRaises(S.StoichiometryError):
            S.parse_quantity(-2)


class TestErrorsAndSerialisation(StoichTestCase):
    def test_error_codes(self):
        checks = [
            (lambda: S.parse_formula('Qq2'), 'FORMULA_ERROR'),
            (lambda: S.balance_equation('H2 + O2 H2O'), 'EQUATION_ERROR'),
            (lambda: S.stoichiometry({'equation': '2H2 + O2 -> 2H2O', 'given': {'species': 'CH4', 'mass': 4}, 'find': 'H2O'}), 'STOICHIOMETRY_ERROR'),
            (lambda: S.stoichiometry({'equation': '2H2 + O2 -> 2H2O', 'given': {'species': 'H2', 'mass': -1}, 'find': 'H2O'}), 'STOICHIOMETRY_ERROR'),
            (lambda: S.stoichiometry({'equation': '2H2 + O2 -> 2H2O', 'given': {'species': 'H2', 'mass': 4}}), 'STOICHIOMETRY_ERROR'),
            (lambda: S.convert_quantity({'formula': 'H2O', 'value': 1, 'from': 'mol', 'to': 'parsec'}), 'STOICHIOMETRY_ERROR'),
        ]
        for fn, code in checks:
            with self.assertRaises(S.ChemError) as ctx:
                fn()
            self.assertEqual(ctx.exception.code, code)

    def test_results_are_json_serialisable(self):
        results = [
            S.molar_mass('H2O'),
            S.percent_composition('H2O'),
            S.balance_equation('CH4 + O2 -> CO2 + H2O'),
            S.parse_equation('AgNO3 + NaCl -> AgCl(s) + NaNO3'),
            S.stoichiometry({'equation': '2H2 + O2 -> 2H2O', 'given': {'species': 'H2', 'mass': 4.0}, 'find': 'H2O'}),
            S.limiting_reagent({'equation': '2H2 + O2 -> 2H2O', 'reactants': {'H2': '10.0 g', 'O2': '32.0 g'}, 'product': 'H2O', 'actualYield': '30.0 g'}),
            S.convert_quantity({'formula': 'O2', 'value': 1.0, 'from': 'mol', 'to': 'L'}),
            S.percent_yield({'theoretical': 36.0, 'actual': 30.0}),
        ]
        for result in results:
            text = json.dumps(result, ensure_ascii=True)
            self.assertIsInstance(text, str)
            self.assertGreater(len(text), 20)


class TestParityFixture(StoichTestCase):
    def test_formula_cases(self):
        for item in FIXTURE['formulas']:
            parsed = S.parse_formula(item['input'])
            self.assertEqual(parsed['elements'], item['elements'], item['input'])
            self.assertEqual(parsed['charge'], item['charge'], item['input'])
            self.assertEqual(parsed['coefficient'], item['coefficient'], item['input'])
            self.assertEqual(parsed['atom_count'], item['atomCount'], item['input'])
            self.assertEqual(parsed['key'], item['key'], item['input'])
            self.assertEqual(parsed['state'], item['state'], item['input'])
        for bad in FIXTURE['formulaErrors']:
            with self.assertRaises(S.FormulaError):
                S.parse_formula(bad)

    def test_molar_masses(self):
        for item in FIXTURE['molarMasses']:
            mm = S.molar_mass(item['formula'])
            self.assertClose(mm['value'], item['value'], 1e-9, item['formula'])
            self.assertEqual(mm['formatted'], item['formatted'], item['formula'])
            self.assertEqual([c['percent_formatted'] for c in mm['composition']], item['percentFormatted'], item['formula'])
            for element, percent in item['percents'].items():
                self.assertClose(mm['percent_composition'][element], percent, 1e-9, item['formula'])

    def test_balancing(self):
        for item in FIXTURE['balancing']:
            result = S.balance_equation(item['input'])
            self.assertEqual(result['coefficients'], item['coefficients'], item['input'])
            self.assertEqual(result['equation'], item['equation'], item['input'])
            self.assertEqual(result['latex'], item['latex'], item['input'])
            self.assertEqual(result['elements'], item['elements'], item['input'])
            self.assertEqual(result['charged'], item['charged'], item['input'])
            self.assertEqual(result['verified'], item['verified'], item['input'])
        for bad in FIXTURE['balancingErrors']:
            with self.assertRaises(S.ChemError):
                S.balance_equation(bad)

    def test_parse_equations(self):
        for item in FIXTURE['parseEquations']:
            result = S.parse_equation(item['input'])
            self.assertEqual(result['equation'], item['equation'], item['input'])
            self.assertEqual(result['balanced'], item['balanced'], item['input'])
            self.assertEqual(result['coefficients'], item['coefficients'], item['input'])
            self.assertEqual(result['reactants'], item['reactants'], item['input'])
            self.assertEqual(result['products'], item['products'], item['input'])
            self.assertEqual([t['state'] for t in result['terms']], item['states'], item['input'])
            self.assertEqual(result['conditions'], item['conditions'], item['input'])

    def test_stoichiometry(self):
        for item in FIXTURE['stoichiometry']:
            result = S.stoichiometry(item['input'])
            label = json.dumps(item['input'])
            self.assertClose(result['target']['value'], item['value'], 1e-9, label)
            self.assertClose(result['target']['moles'], item['moles'], 1e-9, label)
            self.assertClose(result['target']['mass'], item['mass'], 1e-9, label)
            self.assertEqual(result['target']['unit'], item['unit'], label)
            self.assertEqual(result['target']['formatted'], item['formatted'], label)
            self.assertEqual(result['was_balanced'], item['wasBalanced'], label)
            self.assertEqual(result['equation'], item['equation'], label)
            self.assertEqual(len(result['steps']), item['steps'], label)

    def test_limiting(self):
        for item in FIXTURE['limiting']:
            result = S.limiting_reagent(item['input'])
            self.assertEqual(result['equation'], item['equation'])
            self.assertEqual(result['limiting'], item['limiting'])
            self.assertEqual(result['limiting_tied'], item['tied'])
            self.assertClose(result['product']['quantity']['value'], item['productValue'], 1e-9)
            self.assertEqual(result['product']['quantity']['unit'], item['productUnit'])
            self.assertEqual(result['product']['formatted'], item['productFormatted'])
            self.assertEqual(
                [(x['species'], x['formatted']) for x in result['excess']],
                [(x['species'], x['formatted']) for x in item['excess']],
            )
            self.assertEqual(result['assumed_excess'], item['assumedExcess'])
            if item['yieldPercent'] is None:
                self.assertIsNone(result['yield'])
            else:
                self.assertClose(result['yield']['percent'], item['yieldPercent'], 1e-9)
                self.assertEqual(result['yield']['percent_formatted'], item['yieldFormatted'])

    def test_conversions(self):
        for item in FIXTURE['conversions']:
            result = S.convert_quantity(item['input'])
            label = json.dumps(item['input'])
            self.assertClose(result['value'], item['value'], 1e-9, label)
            self.assertEqual(result['unit'], item['unit'], label)
            self.assertEqual(result['formatted'], item['formatted'], label)
            self.assertClose(result['moles'], item['moles'], 1e-9, label)

    def test_percent_yields(self):
        for item in FIXTURE['percentYields']:
            result = S.percent_yield(item['input'])
            self.assertClose(result['percent'], item['percent'], 1e-9)
            self.assertEqual(result['formatted'], item['formatted'])
            self.assertEqual(result['exceeds_theoretical'], item['exceedsTheoretical'])

    def test_formatting(self):
        for item in FIXTURE['formatting']:
            self.assertEqual(
                S.format_significant(item['value'], item['sigFigs'], trim=bool(item.get('trim'))),
                item['expected'],
                json.dumps(item),
            )


if __name__ == '__main__':
    unittest.main()
