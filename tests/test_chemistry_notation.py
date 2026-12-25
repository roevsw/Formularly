"""Chemistry notation agreement across the Python parsers, balancer and document bridge.

The same fixture drives the browser tests, so every notation form is checked
against one shared set of expected element counts, charges and canonical
mhchem output.
"""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from equation_editor import chemistry, ast_bridge
from equation_editor.latexcodec import ast_nodes as latex_ast
from equation_editor.latexcodec import chem as latex_chem
from equation_editor.latexcodec import parser as latex_parser


def load_fixture(name: str) -> dict:
    return json.loads((ROOT / 'tests' / 'fixtures' / name).read_text(encoding='utf-8'))


FIXTURE = load_fixture('chemistry-notation-cases.json')
AST_FIXTURE = load_fixture('chemistry-ast.json')


def canonicalize_latex(src: str) -> str:
    parsed = latex_parser.parse_latex(src, strict=False)
    return latex_ast.canonicalize(parsed['ast'])['raw']


class TestFormulaNotation(unittest.TestCase):
    def test_fixture_formulas_match_both_parsers(self):
        self.assertGreaterEqual(len(FIXTURE['formulas']), 80)
        for case in FIXTURE['formulas']:
            inp = case['input']
            with self.subTest(formula=inp):
                parsed = chemistry.parse_formula(inp)
                self.assertEqual(parsed['elements'], case['elements'])
                self.assertEqual(parsed['charge'], case['charge'])
                self.assertEqual(parsed['latex'], case['latex'])

                doc = latex_chem.parse_chem(inp)
                self.assertEqual(doc.get('warnings'), [], inp)
                if doc['type'] == 'species':
                    species = doc['species'][0]
                    self.assertEqual(species['elements'], case['elements'])
                    self.assertEqual(species['charge'], case['charge'])
                    self.assertEqual(latex_chem.format_chem(doc), case['latex'])
                else:
                    # Mixtures split on '+', so recombine them for comparison.
                    elements = {}
                    charge = 0
                    for sp in doc['species']:
                        for el, n in sp['elements'].items():
                            elements[el] = elements.get(el, 0) + n * sp.get('coefficient', 1)
                        charge += sp['charge'] * sp.get('coefficient', 1)
                    self.assertEqual(elements, case['elements'])
                    self.assertEqual(charge, case['charge'])

    def test_canonical_latex_through_latexcodec(self):
        for case in FIXTURE['formulas']:
            src = r'\ce{' + case['input'] + '}'
            with self.subTest(formula=case['input']):
                self.assertEqual(canonicalize_latex(src), case['latex'])

    def test_charge_magnitude_is_not_a_subscript(self):
        # A leading coefficient must not turn Fe2+ into Fe with a subscript 2.
        r = chemistry.parse_formula('5Fe2+')
        self.assertEqual(r['elements'], {'Fe': 1})
        self.assertEqual(r['charge'], 2)
        self.assertEqual(r['latex'], '5Fe^{2+}')
        # Later atoms keep their subscripts and take a unit charge.
        r = chemistry.parse_formula('NH4+')
        self.assertEqual(r['elements'], {'N': 1, 'H': 4})
        self.assertEqual(r['charge'], 1)
        self.assertEqual(r['latex'], 'NH_{4}^{+}')
        r = chemistry.parse_formula('MnO4-')
        self.assertEqual(r['elements'], {'Mn': 1, 'O': 4})
        self.assertEqual(r['charge'], -1)
        self.assertEqual(r['latex'], 'MnO_{4}^{-}')

    def test_bracketed_complex_charge(self):
        for notation in ('[Fe(CN)6]3-', '[Fe(CN)6]^{3-}'):
            r = chemistry.parse_formula(notation)
            self.assertEqual(r['elements'], {'Fe': 1, 'C': 6, 'N': 6}, notation)
            self.assertEqual(r['charge'], -3, notation)
            self.assertEqual(r['latex'], '[Fe(CN)_{6}]^{3-}')
            sp = latex_chem.parse_chem(notation)['species'][0]
            self.assertEqual(sp['elements'], {'Fe': 1, 'C': 6, 'N': 6})
            self.assertEqual(sp['charge'], -3)
        r = chemistry.parse_formula('[Cu(NH3)4]^2+')
        self.assertEqual(r['elements'], {'Cu': 1, 'N': 4, 'H': 12})
        self.assertEqual(r['charge'], 2)
        self.assertEqual(r['latex'], '[Cu(NH_{3})_{4}]^{2+}')

    def test_oxygen_charge_forms(self):
        oxide = chemistry.parse_formula('O2-')
        superoxide = chemistry.parse_formula('O2^-')
        self.assertEqual(oxide['elements'], {'O': 1})
        self.assertEqual(oxide['charge'], -2)
        self.assertEqual(superoxide['elements'], {'O': 2})
        self.assertEqual(superoxide['charge'], -1)
        for parser in (chemistry.parse_formula, lambda s: latex_chem.parse_chem(s)['species'][0]):
            self.assertEqual(parser('O2-')['charge'], -2)
            self.assertEqual(parser('O2^-')['charge'], -1)

    def test_latexcodec_charge_forms_agree(self):
        cases = {
            'Fe2+': ({'Fe': 1}, 2, 'Fe^{2+}'),
            'Fe3+': ({'Fe': 1}, 3, 'Fe^{3+}'),
            'Fe^2+': ({'Fe': 1}, 2, 'Fe^{2+}'),
            'Fe^{2+}': ({'Fe': 1}, 2, 'Fe^{2+}'),
            'Fe++': ({'Fe': 1}, 2, 'Fe^{2+}'),
            'Ca2+': ({'Ca': 1}, 2, 'Ca^{2+}'),
            'Fe2+(aq)': ({'Fe': 1}, 2, 'Fe^{2+}(aq)'),
            'MnO4^-': ({'Mn': 1, 'O': 4}, -1, 'MnO_{4}^{-}'),
            'SO4^{2-}': ({'S': 1, 'O': 4}, -2, 'SO_{4}^{2-}'),
            'NH4^{ + }': ({'N': 1, 'H': 4}, 1, 'NH_{4}^{+}'),
            'CuSO4·5H2O': ({'Cu': 1, 'S': 1, 'O': 9, 'H': 10}, 0, 'CuSO_{4}·5H_{2}O'),
            '^227_90Th+': ({'Th': 1}, 1, '^{227}_{90}Th^{+}'),
            'e-': ({}, -1, 'e^{-}'),
            'H2 ^': ({'H': 2}, 0, 'H_{2}↑'),
            'Fe(OH)3 v': ({'Fe': 1, 'O': 3, 'H': 3}, 0, 'Fe(OH)_{3}↓'),
        }
        for notation, (elements, charge, latex) in cases.items():
            with self.subTest(notation=notation):
                sp = latex_chem.parse_chem(notation)['species'][0]
                self.assertEqual(sp['elements'], elements)
                self.assertEqual(sp['charge'], charge)
                self.assertEqual(latex_chem.format_species(sp), latex)
                chem = chemistry.parse_formula(notation)
                self.assertEqual(chem['elements'], elements)
                self.assertEqual(chem['charge'], charge)
                self.assertEqual(chem['latex'], latex)

    def test_isotopes_and_explicit_subscripts(self):
        for notation, elements, latex in (
            ('^{238}_{92}U', {'U': 1}, '^{238}_{92}U'),
            ('^{60}_{27}Co', {'Co': 1}, '^{60}_{27}Co'),
            ('^{14}C2H5', {'C': 2, 'H': 5}, '^{14}C_{2}H_{5}'),
            ('^{14}C_{2}H_{5}', {'C': 2, 'H': 5}, '^{14}C_{2}H_{5}'),
            ('^227_90Th+', {'Th': 1}, '^{227}_{90}Th^{+}'),
        ):
            with self.subTest(notation=notation):
                r = chemistry.parse_formula(notation)
                self.assertEqual(r['elements'], elements)
                self.assertEqual(r['latex'], latex)
                sp = latex_chem.parse_chem(notation)['species'][0]
                self.assertEqual(sp['elements'], elements)
                self.assertEqual(latex_chem.format_species(sp), latex)


class TestReactionNotation(unittest.TestCase):
    def test_balancing_fixture(self):
        self.assertGreaterEqual(len(FIXTURE['reactions']), 18)
        for case in FIXTURE['reactions']:
            inp = case['input']
            with self.subTest(reaction=inp):
                res = chemistry.balance_equation(inp)
                self.assertTrue(res['verified'])
                self.assertEqual(res['coefficients'], case['coefficients'])
                self.assertEqual(res['equation'], case['equation'])
                self.assertEqual(res['latex'], case['latex'])
                self.assertEqual(res['canonical_latex'], case['canonical_latex'])
                # Both the raw balanced LaTeX and the canonical form re-parse to
                # the same species composition and canonical output.
                for tex in (case['latex'], case['canonical_latex']):
                    doc = latex_chem.parse_chem(tex)
                    self.assertEqual(doc['type'], 'equation')
                    self.assertEqual(
                        '\\ce{' + latex_chem.format_chem(doc) + '}',
                        case['canonical_latex'],
                    )

    def test_display_fixture(self):
        for case in FIXTURE['displays']:
            with self.subTest(reaction=case['input']):
                doc = latex_chem.parse_chem(r'\ce{' + case['input'] + '}')
                self.assertEqual(latex_chem.format_chem(doc), case['display'])
                self.assertEqual(canonicalize_latex(r'\ce{' + case['input'] + '}'), case['display'])

    def test_split_side_keeps_charges_and_states(self):
        self.assertEqual(chemistry.split_side('Fe2+ + Cl-'), ['Fe2+', 'Cl-'])
        self.assertEqual(chemistry.split_side('H2+O2'), ['H2', 'O2'])
        self.assertEqual(chemistry.split_side('Fe2+(aq) + Cl-(aq)'), ['Fe2+(aq)', 'Cl-(aq)'])
        self.assertEqual(chemistry.split_side('NH4+ + OH-'), ['NH4+', 'OH-'])
        self.assertEqual(chemistry.split_side('H2 ^ + O2'), ['H2 ^', 'O2'])
        self.assertEqual(chemistry.split_side('H+ + OH-'), ['H+', 'OH-'])

    def test_balanced_redox_latex(self):
        res = chemistry.balance_equation('MnO4- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O')
        self.assertEqual(res['equation'], 'MnO4- + 5Fe2+ + 8H+ -> Mn2+ + 5Fe3+ + 4H2O')
        self.assertEqual(res['latex'], r'\ce{MnO4- + 5Fe2+ + 8H+ -> Mn2+ + 5Fe3+ + 4H2O}')
        self.assertEqual(
            res['canonical_latex'],
            r'\ce{MnO_{4}^{-} + 5Fe^{2+} + 8H^{+} -> Mn^{2+} + 5Fe^{3+} + 4H_{2}O}',
        )
        # Equivalent caret input produces identical canonical output.
        res2 = chemistry.balance_equation('MnO4^- + 5Fe^{2+} + 8H^+ -> Mn^{2+} + 5Fe^{3+} + 4H2O')
        self.assertEqual(res2['canonical_latex'], res['canonical_latex'])
        self.assertEqual(res2['coefficients'], res['coefficients'])

    def test_arrow_conditions(self):
        res = chemistry.balance_equation('N2 + H2 ->[catalyst][heat] NH3')
        self.assertEqual(res['conditions'], {'above': 'catalyst', 'below': 'heat'})
        self.assertIn('[catalyst][heat]', res['equation'])
        self.assertEqual(res['latex'], r'\ce{N2 + 3H2 ->[catalyst][heat] 2NH3}')
        self.assertEqual(res['canonical_latex'], r'\ce{N_{2} + 3H_{2} ->[catalyst][heat] 2NH_{3}}')
        spaced = chemistry.balance_equation('N2 + 3H2 <=>[Fe][400 K] 2NH3')
        self.assertEqual(spaced['canonical_latex'], r'\ce{N_{2} + 3H_{2} <=>[Fe][400 K] 2NH_{3}}')

    def test_invalid_reactions(self):
        with self.assertRaises(ValueError):
            chemistry.balance_equation('NaCl + H2O -> NaOH + Cl2')
        with self.assertRaisesRegex(ValueError, 'No reaction arrow'):
            chemistry.balance_equation('H2 + O2')


class TestDocumentBridge(unittest.TestCase):
    def test_ast_bridge_latex_and_omml(self):
        from lxml import etree

        for inp, entry in AST_FIXTURE['cases'].items():
            with self.subTest(notation=inp):
                ast = {'type': 'math', 'children': [entry['ast']]}
                latex = ast_bridge.js_ast_to_latex(ast)
                self.assertEqual(re.sub(r'\s*->\s*', ' -> ', latex), entry['latex'])
                omml = ast_bridge.js_ast_to_omml(ast)
                root = omml if hasattr(omml, 'tag') else etree.fromstring(omml)
                texts = [el.text or '' for el in root.iter() if etree.QName(el).localname == 't']
                joined = ''.join(texts)
                self.assertNotIn('^', joined)
                self.assertNotIn('_', joined)
                self.assertNotIn('{', joined)
                local_names = {etree.QName(el).localname for el in root.iter()}
                if '2+' in inp or 'Fe' in inp or 'NH4' in inp:
                    self.assertTrue(local_names & {'sSup', 'sSubSup'})
                if 'MnO4' in inp or 'NH4' in inp:
                    self.assertIn('sSubSup', local_names)
                if '^{238}_{92}U' in inp:
                    self.assertIn('sPre', local_names)


if __name__ == '__main__':
    unittest.main()
