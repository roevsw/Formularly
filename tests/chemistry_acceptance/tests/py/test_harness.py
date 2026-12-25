import json
import sys
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PACK / 'src'))
from harness import (  # noqa: E402
    canonical_chem_text, normalize_type, is_no_reaction, close_to,
    compare_case, finalize_case, summarize,
)

CASES = json.loads((PACK / 'acceptance' / 'cases.json').read_text(encoding='utf-8'))['cases']
BY_ID = {c['id']: c for c in CASES}


class CanonicalTextTests(unittest.TestCase):
    def test_canonical_chem_text(self):
        self.assertEqual(canonical_chem_text('CH4 + 2O2 → CO2 + 2H2O'), 'CH4+2O2->CO2+2H2O')
        self.assertEqual(canonical_chem_text('CH4+2O2->CO2+2H2O'), 'CH4+2O2->CO2+2H2O')
        self.assertEqual(canonical_chem_text('\\ce{CH4 + 2O2 -> CO2 + 2H2O}'), 'CH4+2O2->CO2+2H2O')
        self.assertEqual(canonical_chem_text('Fe^{2+}'), canonical_chem_text('Fe2+'))
        self.assertEqual(canonical_chem_text('Fe²⁺'), canonical_chem_text('Fe2+'))
        self.assertEqual(canonical_chem_text('SO₄²⁻'), canonical_chem_text('SO4^2-'))
        self.assertEqual(canonical_chem_text('Ag⁺ + Cl⁻ → AgCl(s)'), canonical_chem_text('Ag+ + Cl- -> AgCl(s)'))
        self.assertEqual(canonical_chem_text('CuSO4·5H2O'), canonical_chem_text('CuSO4.5H2O'))
        self.assertNotEqual(canonical_chem_text('H2O'), canonical_chem_text('H2O2'))
        self.assertNotEqual(canonical_chem_text('2H2 + O2 -> 2H2O'), canonical_chem_text('H2 + O2 -> H2O'))

    def test_normalize_type(self):
        self.assertEqual(normalize_type('neutralization'), 'neutralisation')
        self.assertEqual(normalize_type('single displacement'), 'single replacement')
        self.assertEqual(normalize_type('double-displacement'), 'double replacement')
        self.assertEqual(normalize_type('precipitation'), 'double replacement')
        self.assertEqual(normalize_type('combination'), 'synthesis')
        self.assertNotEqual(normalize_type('combustion'), normalize_type('decomposition'))

    def test_no_reaction(self):
        self.assertTrue(is_no_reaction({'noReaction': True}))
        self.assertTrue(is_no_reaction({'reaction': 'no reaction'}))
        self.assertTrue(is_no_reaction({'products': []}))
        self.assertTrue(is_no_reaction('No reaction'))
        self.assertFalse(is_no_reaction({'equation': 'Cu + HCl -> CuCl + H'}))
        self.assertFalse(is_no_reaction(None))


class ComparatorTests(unittest.TestCase):
    def test_molar_mass_comparisons(self):
        case = BY_ID['core.molar-mass.H2O']
        self.assertTrue(compare_case(case, {'value': 18.015, 'formatted': '18.015 g/mol'})['pass'])
        self.assertFalse(compare_case(case, {'value': 18.015, 'formatted': '18.02 g/mol'})['pass'])
        self.assertFalse(compare_case(case, 18.015)['pass'])
        self.assertFalse(compare_case(case, {'value': 18.02, 'formatted': '18.015 g/mol'})['pass'])

    def test_parse_balance_composition(self):
        self.assertTrue(compare_case(BY_ID['core.parse.H2O'], {'elements': {'H': 2, 'O': 1}, 'charge': 0})['pass'])
        self.assertFalse(compare_case(BY_ID['core.parse.H2O'], {'elements': {'H': 2, 'O': 2}, 'charge': 0})['pass'])
        self.assertFalse(compare_case(BY_ID['core.parse.H2O'], {'elements': {'H': 2, 'O': 1}, 'charge': 1})['pass'])
        self.assertTrue(compare_case(BY_ID['core.balance.CH4'], {'equation': 'CH4 + 2O2 → CO2 + 2H2O'})['pass'])
        self.assertTrue(compare_case(BY_ID['core.balance.CH4'], 'CH4 + 2O2 -> CO2 + 2H2O')['pass'])
        self.assertFalse(compare_case(BY_ID['core.balance.CH4'], {'equation': 'CH4 + O2 -> CO2 + H2O'})['pass'])
        self.assertTrue(compare_case(BY_ID['core.percent-composition.H2O'], {'elements': {'H': 11.19, 'O': 88.81}})['pass'])
        self.assertFalse(compare_case(BY_ID['core.percent-composition.H2O'], {'elements': {'H': 11.2, 'O': 88.8}})['pass'])
        self.assertFalse(compare_case(BY_ID['core.percent-composition.H2O'], {'elements': {'H': 11.19}})['pass'])

    def test_formula_predictions_and_oxidation(self):
        self.assertTrue(compare_case(BY_ID['core.empirical.CH2O'], {'formula': 'CH2O'})['pass'])
        self.assertTrue(compare_case(BY_ID['core.empirical.CH2O'], 'CH2O')['pass'])
        self.assertFalse(compare_case(BY_ID['core.empirical.CH2O'], {'formula': 'C2H4O2'})['pass'])
        self.assertTrue(compare_case(BY_ID['core.predict.CH4'], {'equation': 'CH4 + 2O2 → CO2 + 2H2O', 'type': 'combustion'})['pass'])
        self.assertFalse(compare_case(BY_ID['core.predict.CH4'], {'equation': 'CH4 + 2O2 -> CO2 + 2H2O', 'type': 'burning'})['pass'])
        self.assertFalse(compare_case(BY_ID['core.predict.CH4'], {'equation': 'CH4 + O2 -> CO2 + H2O', 'type': 'combustion'})['pass'])
        self.assertTrue(compare_case(BY_ID['core.predict.CuHCl'], {'reaction': 'no reaction'})['pass'])
        self.assertFalse(compare_case(BY_ID['core.predict.CuHCl'], {'equation': 'Cu + 2HCl -> CuCl2 + H2'})['pass'])
        self.assertTrue(compare_case(BY_ID['core.net-ionic.AgCl'], {'equation': 'Ag⁺ + Cl⁻ → AgCl(s)'})['pass'])
        self.assertTrue(compare_case(BY_ID['core.net-ionic.AgCl'], 'Ag^+ + Cl^- -> AgCl(s)')['pass'])
        self.assertFalse(compare_case(BY_ID['core.net-ionic.AgCl'], {'equation': 'Ag+ + Cl- -> AgCl'})['pass'])
        self.assertTrue(compare_case(BY_ID['core.oxidation-state.KMnO4'], {'states': {'Mn': 7}})['pass'])
        self.assertTrue(compare_case(BY_ID['core.oxidation-state.KMnO4'], {'Mn': '+7'})['pass'])
        self.assertTrue(compare_case(BY_ID['core.oxidation-state.KMnO4'], [{'element': 'Mn', 'oxidationState': 7}])['pass'])
        self.assertFalse(compare_case(BY_ID['core.oxidation-state.KMnO4'], {'states': {'Mn': 6}})['pass'])
        self.assertFalse(compare_case(BY_ID['core.oxidation-state.KMnO4'], {'states': {'Fe': 7}})['pass'])

    def test_stoichiometry_solutions_gases_thermo(self):
        self.assertTrue(compare_case(BY_ID['core.stoichiometry.4g-H2'], {'products': [{'formula': 'H2O', 'mass': 35.744}]})['pass'])
        self.assertTrue(compare_case(BY_ID['core.stoichiometry.4g-H2'], {'products': {'H2O': 35.7}})['pass'])
        self.assertFalse(compare_case(BY_ID['core.stoichiometry.4g-H2'], {'products': {'H2O': 30.0}})['pass'])
        lim = BY_ID['core.stoichiometry.limiting']
        self.assertTrue(compare_case(lim, {
            'limitingReagent': 'O2', 'products': [{'formula': 'H2O', 'mass': 36.03}],
            'excess': [{'formula': 'H2', 'mass': 5.97}],
        })['pass'])
        self.assertFalse(compare_case(lim, {'limiting': 'H2', 'products': {'H2O': 36.0}, 'excess': {'H2': 5.97}})['pass'])
        self.assertFalse(compare_case(lim, {'limiting': 'O2', 'products': {'H2O': 36.0}, 'excess': {'H2': 2.0}})['pass'])
        self.assertTrue(compare_case(BY_ID['core.dilution'], {'C1': 2, 'V1': 50, 'C2': 0.5, 'V2': 200})['pass'])
        self.assertFalse(compare_case(BY_ID['core.dilution'], {'V2': 100})['pass'])
        self.assertTrue(compare_case(BY_ID['core.gas.STP'], {'P': 1, 'V': 22.414, 'n': 1, 'T': 273.15})['pass'])
        self.assertFalse(compare_case(BY_ID['core.gas.STP'], {'V': 30})['pass'])
        self.assertTrue(compare_case(BY_ID['core.pH.HCl'], {'pH': 2.001})['pass'])
        self.assertFalse(compare_case(BY_ID['core.pH.HCl'], {'pH': 2.02})['pass'])
        self.assertTrue(compare_case(BY_ID['core.pH.acetic-acid'], {'pH': 2.875277})['pass'])
        self.assertFalse(compare_case(BY_ID['core.pH.acetic-acid'], {'pH': 2.872364})['pass'])
        self.assertTrue(compare_case(BY_ID['core.electrochemistry.ZnCu'], {'value': 1.1})['pass'])
        self.assertFalse(compare_case(BY_ID['core.electrochemistry.ZnCu'], 1.56)['pass'])
        self.assertTrue(compare_case(BY_ID['thermo.hess-methane'], {'value': -890.36})['pass'])
        self.assertFalse(compare_case(BY_ID['thermo.hess-methane'], {'value': -800})['pass'])
        self.assertTrue(compare_case(BY_ID['gas.dalton'], {'partial': {'N2': 0.78, 'O2': 0.21, 'Ar': 0.01}})['pass'])
        self.assertFalse(compare_case(BY_ID['gas.dalton'], {'partial': {'N2': 0.8, 'O2': 0.2, 'Ar': 0.0}})['pass'])
        self.assertTrue(compare_case(BY_ID['solutions.dilution-V2'], {'V2': 600})['pass'])
        self.assertFalse(compare_case(BY_ID['solutions.dilution-V2'], {'V2': 300})['pass'])

    def test_notation_and_unknown(self):
        self.assertTrue(compare_case(BY_ID['notation.Fe2-charge-py'], {'charge': 2})['pass'])
        self.assertFalse(compare_case(BY_ID['notation.Fe2-charge-py'], {'charge': 1})['pass'])
        layout_case = {'capability': 'notation', 'input': {'kind': 'formulaLayout'}, 'expect': {
            'above': ['2'], 'below': ['4'], 'forbidText': ['^']}}
        good = {'ops': [{'text': 'S', 'y': 0}, {'text': '4', 'y': 0.35},
                        {'text': '2', 'y': -0.4}, {'text': '−', 'y': -0.4}]}
        bad = {'ops': [{'text': 'S', 'y': 0}, {'text': '4', 'y': 0.35}, {'text': '^', 'y': 0}, {'text': '2', 'y': 0}]}
        self.assertTrue(compare_case(layout_case, good)['pass'])
        self.assertFalse(compare_case(layout_case, bad)['pass'])
        self.assertFalse(compare_case({'capability': 'mystery', 'expect': {}}, 1)['pass'])

    def test_finalize_and_summarize(self):
        case = BY_ID['core.molar-mass.H2O']
        self.assertEqual(finalize_case(case, {'status': 'ok', 'value': {'value': 18.015, 'formatted': '18.015 g/mol'}})['status'], 'pass')
        self.assertEqual(finalize_case(case, {'status': 'ok', 'value': {'value': 1, 'formatted': '1 g/mol'}})['status'], 'fail')
        self.assertEqual(finalize_case(case, {'status': 'pending', 'reason': 'not wired'})['status'], 'pending')
        xf = dict(case, knownFault=True)
        self.assertEqual(finalize_case(xf, {'status': 'ok', 'value': {'value': 1, 'formatted': '1 g/mol'}})['status'], 'xfail')
        self.assertEqual(finalize_case(xf, {'status': 'ok', 'value': {'value': 18.015, 'formatted': '18.015 g/mol'}})['status'], 'xpass')
        lang = dict(case, knownFaultLanguages=['js'])
        self.assertEqual(finalize_case(lang, {'status': 'ok', 'value': {'value': 1}}, 'js')['status'], 'xfail')
        self.assertEqual(finalize_case(lang, {'status': 'ok', 'value': {'value': 1}}, 'py')['status'], 'fail')
        counts = summarize([
            {'status': 'pass'}, {'status': 'pass'}, {'status': 'fail'},
            {'status': 'pending'}, {'status': 'xfail'}, {'status': 'xpass'},
        ])
        self.assertEqual(counts, {'pass': 2, 'fail': 1, 'pending': 1, 'xfail': 1, 'xpass': 1, 'total': 6})
        self.assertTrue(close_to(1, 1.0000001, 1e-6))
        self.assertFalse(close_to(1, 1.1, 1e-6))
        self.assertTrue(close_to('18.015 g/mol', 18.015, 1e-6))


if __name__ == '__main__':
    unittest.main()
