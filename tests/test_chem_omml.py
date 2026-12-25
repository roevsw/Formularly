"""Tests for chemistry (\\ce{...}) export to Word/PowerPoint OMML.

The suite runs against the ``equation_editor`` package as it ships.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import unittest
import urllib.request
import zipfile
from pathlib import Path

_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))
from isolation_support import module_isolation  # noqa: E402

setUpModule, tearDownModule = module_isolation("formularly-chem-omml-test-")

import equation_editor
import equation_editor.ast_bridge as _ast_bridge
import equation_editor.documents as _documents
from equation_editor.eqbridge import chem_omml as _chem
from equation_editor.eqbridge import latex_simple as _latex_simple
from equation_editor.eqbridge import omml as _omml

_core = equation_editor


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
M_NS = 'http://schemas.openxmlformats.org/officeDocument/2006/math'


def _x(el) -> str:
    """Serialize an lxml element or return XML text with the conventional m: prefix."""
    if not hasattr(el, 'tag'):
        return el
    s = _omml.etree.tostring(el, encoding='unicode')
    s = re.sub(r'xmlns:ns\d+="([^"]+)"',
               lambda m: f'xmlns:m="{m.group(1)}"' if m.group(1) == M_NS else m.group(0), s)
    s = re.sub(r'<(/?)(?:ns\d+):', r'<\1m:', s)
    s = re.sub(r'\s(?:ns\d+):', ' m:', s)
    return s


def _m_t_texts(xml) -> list:
    if hasattr(xml, 'iter'):
        return [t.text or '' for t in xml.iter('{%s}t' % M_NS)]
    root = _omml.etree.fromstring(xml.encode('utf-8'))
    return [t.text or '' for t in root.iter('{%s}t' % M_NS)]


def _m_t_joined(xml) -> str:
    return ''.join(_m_t_texts(xml))


def _docx_xml(data: bytes) -> str:
    z = zipfile.ZipFile(io.BytesIO(data))
    return z.read('word/document.xml').decode('utf-8')


def _pptx_xmls(data: bytes):
    z = zipfile.ZipFile(io.BytesIO(data))
    return [z.read(n).decode('utf-8') for n in z.namelist() if re.match(r'ppt/slides/slide\d+\.xml$', n)]


def _browser_chem_ast(payload: str, template: str | None = None):
    """AST shaped exactly like the browser's latex.js -> chemistry.js output."""
    nodes = _chem.chem_nodes(payload)
    if template is None:
        template = 'chem-equation' if _chem.has_arrow(payload) else 'chem-formula'
    return {
        'version': 1, 'type': 'math', 'style': 'display',
        'children': [{'type': 'template', 'template': template, 'slots': [nodes],
                      'props': {'source': payload}}],
    }


# ---------------------------------------------------------------------------
# Parser + OMML emission
# ---------------------------------------------------------------------------
class TestChemParser(unittest.TestCase):
    def linear(self, payload: str) -> str:
        return _omml.linear_text(_chem.chem_to_omml(payload, display=True))

    def test_normalization(self):
        self.assertEqual(_chem.normalize_chem_input(r'\ce{Fe^{2+}}'), 'Fe^2+')
        self.assertEqual(_chem.normalize_chem_input(r'\pu{2H2 + O2 -> 2H2O}'), '2H2 + O2 -> 2H2O')
        self.assertEqual(_chem.normalize_chem_input('H₂O'), 'H2O')
        self.assertEqual(_chem.normalize_chem_input('Fe²⁺'), 'Fe^2+')
        self.assertEqual(_chem.normalize_chem_input(r'\ce{->[heat]}'), '->[heat]')

    def test_formula_subscripts(self):
        om = _chem.chem_to_omml('H2O')
        xml = _x(om)
        self.assertIn('sSub', xml)
        self.assertEqual(self.linear('H2O'), 'H_2O')
        res = _chem.parse_formula_nodes('H2O')
        self.assertEqual(res['elements'], {'H': 2, 'O': 1})
        self.assertEqual(res['charge'], 0)

    def test_charge_forms(self):
        cases = {
            'Fe^2+': ('Fe^2+', 2),
            'Fe^{2+}': ('Fe^2+', 2),
            'Fe2+': ('Fe^2+', 2),
            'Cu2+': ('Cu^2+', 2),
            'MnO4^-': ('MnO_4^−', -1),
            'MnO4-': ('MnO_4^−', -1),
            'SO4^2-': ('SO_4^2−', -2),
            'SO4^{2-}': ('SO_4^2−', -2),
            'NH4+': ('NH_4^+', 1),
            'OH-': ('OH^−', -1),
            'Cr2O7^2-': ('Cr_2O_7^2−', -2),
        }
        for payload, (expected, charge) in cases.items():
            with self.subTest(payload=payload):
                self.assertEqual(self.linear(payload), expected)
                self.assertEqual(_chem.parse_formula_nodes(payload)['charge'], charge)
                xml = _x(_chem.chem_to_omml(payload))
                self.assertNotIn('^', _m_t_joined(xml))
                self.assertNotIn('>ce<', xml)
                # Charges are superscripts, not subscripts.
                self.assertRegex(xml, r'sSup|sSubSup')

    def test_mno4_never_shows_caret(self):
        xml = _x(_chem.chem_to_omml(r'\ce{MnO4^-}'))
        texts = _m_t_texts(xml)
        self.assertNotIn('^', ''.join(texts))
        self.assertIn('−', texts)
        # Subscript 4 sits under O, superscript − is attached to the O4 group.
        self.assertRegex(xml, r'sSubSup|sSup')

    def test_groups_and_hydrates(self):
        self.assertEqual(self.linear('Ca(OH)2'), 'Ca(OH)_2')
        self.assertEqual(self.linear('Al2(SO4)3'), 'Al_2(SO_4)_3')
        self.assertEqual(self.linear('CuSO4·5H2O'), 'CuSO_4·5H_2O')
        self.assertEqual(_chem.parse_formula_nodes('CuSO4·5H2O')['elements'],
                         {'Cu': 1, 'S': 1, 'O': 9, 'H': 10})
        self.assertEqual(self.linear('[Fe(CN)6]^3-'), '[Fe(CN)_6]^3−')
        self.assertEqual(_chem.parse_formula_nodes('[Fe(CN)6]^3-')['charge'], -3)

    def test_hyphen_is_not_a_charge(self):
        res = _chem.parse_formula_nodes('HOOC-COOH')
        self.assertEqual(res['charge'], 0)
        self.assertEqual(res['elements'], {'H': 2, 'O': 4, 'C': 2})
        self.assertEqual(self.linear('HOOC-COOH'), 'HOOC-COOH')

    def test_isotope_and_electrons(self):
        xml = _x(_chem.chem_to_omml(r'\ce{^{14}_{6}C}'))
        self.assertIn('sPre', xml)
        self.assertEqual(self.linear(r'\ce{^{14}_{6}C}'), '_6^14C')
        self.assertEqual(self.linear(r'\ce{2e^-}'), '2e^−')
        self.assertEqual(self.linear(r'\ce{e^-}'), 'e^−')

    def test_gas_evolution_caret(self):
        lin = self.linear(r'\ce{CaCO3 ->[\Delta] CaO + CO2 ^}')
        self.assertIn('↑', lin)
        self.assertNotIn('^', lin)

    def test_states_and_conditions(self):
        om = _chem.chem_to_omml(r'\ce{2H2 + O2 ->[ignition] 2H2O(g)}')
        xml = _x(om)
        self.assertIn('limUpp', xml)
        self.assertIn('ignition', ''.join(_m_t_texts(xml)))
        self.assertIn('(g)', _m_t_texts(xml))
        self.assertEqual(self.linear(r'\ce{2H2 + O2 ->[ignition] 2H2O(g)}'),
                         '2H_2+O_2→[ignition]2H_2O(g)')
        # State labels are normal text (m:nor), chemistry symbols are upright maths (m:sty p).
        self.assertRegex(xml, r'<m:nor/>.*?<m:t>\(g\)</m:t>')
        self.assertEqual(xml.count('<m:nor/>'), 1)
        self.assertIn('<m:sty m:val="p"/>', xml)

    def test_two_sided_conditions(self):
        om = _chem.chem_to_omml(r'\ce{N2 + 3H2 <=>[Fe][400 K] 2NH3}')
        xml = _x(om)
        self.assertIn('limUpp', xml)
        self.assertIn('limLow', xml)
        self.assertIn('⇌', ''.join(_m_t_texts(xml)))
        self.assertEqual(self.linear(r'\ce{N2 + 3H2 <=>[Fe][400 K] 2NH3}'),
                         'N_2+3H_2⇌[Fe][400K]2NH_3')

    def test_arrow_kinds(self):
        for arrow, expected in [('<=>', '⇌'), ('<->', '↔'), ('-->', '⟶'), ('->', '→'), ('<-', '←')]:
            with self.subTest(arrow=arrow):
                self.assertIn(expected, self.linear(f'A {arrow} B'))
        self.assertIn('→', self.linear(r'A \to B'))
        self.assertIn('⇌', self.linear(r'A \rightleftharpoons B'))

    def test_equation_splits_compact_and_ionic(self):
        eq = _chem.parse_equation_nodes('H2+O2->H2O')
        linears = _omml.linear_text(_omml.o_math(*_chem.nodes_to_omml(eq['children'])))
        self.assertEqual(linears, 'H_2+O_2→H_2O')
        ionic = _chem.parse_equation_nodes('Fe^2+ + 2OH^- -> Fe(OH)2(s)')
        lin = _omml.linear_text(_omml.o_math(*_chem.nodes_to_omml(ionic['children'])))
        self.assertEqual(lin, 'Fe^2++2OH^−→Fe(OH)_2(s)')
        self.assertEqual(_chem.split_plus('Fe^2+ + Cl^-'), ['Fe^2+', 'Cl^-'])
        self.assertEqual(_chem.split_plus('CH4 + 2O2'), ['CH4', '2O2'])
        self.assertEqual(_chem.split_plus('H2+O2'), ['H2', 'O2'])

    def test_charge_before_state_label(self):
        """A charge directly followed by a state label stays a raised charge in Word/PowerPoint."""
        self.assertEqual(_chem.split_plus('Ag+(aq) + Cl-(aq)'), ['Ag+(aq)', 'Cl-(aq)'])
        self.assertEqual(_chem.split_plus('Ag^+(aq) + Cl^-(aq)'), ['Ag^+(aq)', 'Cl^-(aq)'])
        self.assertEqual(_chem.split_plus('Na+(aq)+Cl-(aq)'), ['Na+(aq)', 'Cl-(aq)'])
        for source in ('Ag+(aq) + Cl-(aq) -> AgCl(s)', 'Ag^+(aq) + Cl^-(aq) -> AgCl(s)'):
            eq = _chem.parse_equation_nodes(source)
            xml = _x(_omml.o_math(*_chem.nodes_to_omml(eq['children'])))
            self.assertEqual(xml.count('<m:sSup>'), 2, source)
            self.assertNotIn('\u2191', xml, source)
        eq = _chem.parse_equation_nodes('Fe^{3+}(aq) + 3OH-(aq) -> Fe(OH)3(s)')
        xml = _x(_omml.o_math(*_chem.nodes_to_omml(eq['children'])))
        self.assertEqual(xml.count('<m:sSup>'), 2)
        self.assertNotIn('\u2191', xml)

    def test_precipitate_marker(self):
        eq = _chem.parse_equation_nodes('Ba^2+ + SO4^2- -> BaSO4 v')
        lin = _omml.linear_text(_omml.o_math(*_chem.nodes_to_omml(eq['children'])))
        self.assertTrue(lin.endswith('BaSO_4↓'), lin)
        self.assertNotIn('↓', _omml.linear_text(_omml.o_math(*_chem.nodes_to_omml(_chem.parse_equation_nodes('V2O5')['children']))))

    def test_unicode_scripts(self):
        self.assertEqual(self.linear('H₂O'), 'H_2O')
        self.assertEqual(self.linear('Fe²⁺'), 'Fe^2+')
        self.assertEqual(self.linear('MnO₄⁻'), 'MnO_4^−')

    def test_omml_run_properties(self):
        xml = _x(_chem.chem_to_omml(r'\ce{H2O(l)}'))
        # Element symbol: upright math (m:sty p), not normal text.
        self.assertIn('<m:sty m:val="p"/>', xml)
        # State label is a normal-text run.
        self.assertRegex(xml, r'<m:nor/>.*?<m:t>\(l\)</m:t>')

    def test_corpus_has_no_unparsed_markup(self):
        corpus = [
            r'2H2 + O2 -> 2H2O',
            r'CH4 + 2O2 ->[heat] CO2 + 2H2O',
            r'Fe^2+ + 2OH^- -> Fe(OH)2(s)',
            r'SO4^2- + Ba^2+ -> BaSO4(s)',
            r'MnO4^- + 8H^+ + 5e^- -> Mn^2+ + 4H2O',
            r'Cr2O7^2- + 14H^+ + 6e^- -> 2Cr^3+ + 7H2O',
            r'N2 + 3H2 <=>[Fe][400 K] 2NH3',
            r'CuSO4·5H2O',
            r'CaCO3 ->[heat] CaO + CO2',
            r'2H2 + O2 ->[\text{ignition}] 2H2O(g)',
            r'NH4+ + OH- -> NH3 + H2O',
            r'AgNO3 + NaCl -> AgCl(s) + NaNO3',
        ]
        for payload in corpus:
            with self.subTest(payload=payload):
                xml = _x(_chem.chem_to_omml(payload))
                texts = _m_t_texts(xml)
                self.assertNotIn('ce', [t.strip() for t in texts])
                self.assertNotIn('^', ''.join(texts))
                self.assertNotIn('[ignition]', ''.join(texts))
                self.assertNotIn('->', ''.join(texts))


# ---------------------------------------------------------------------------
# latex_simple integration
# ---------------------------------------------------------------------------
class TestLatexSimple(unittest.TestCase):
    def test_ce_command(self):
        el = _latex_simple.latex_to_omml(r'\ce{2H2 + O2 -> 2H2O}', display=True)
        xml = _x(el)
        self.assertIn('oMathPara', xml)
        self.assertIn('sSub', xml)
        self.assertIn('→', ''.join(_m_t_texts(xml)))
        self.assertNotIn('ce', [t.strip() for t in _m_t_texts(xml)])
        self.assertEqual(_omml.linear_text(el), '2H_2+O_2→2H_2O')

    def test_pu_command(self):
        el = _latex_simple.latex_to_omml(r'\pu{1/2 O2}', display=False)
        self.assertIn('oMath', _x(el))

    def test_ce_inside_math_expression(self):
        el = _latex_simple.latex_to_omml(r'2\ce{H2O} + x^2', display=False)
        xml = _x(el)
        self.assertIn('sSub', xml)
        self.assertIn('sSup', xml)
        self.assertNotIn('ce', [t.strip() for t in _m_t_texts(xml)])

    def test_nested_braces(self):
        el = _latex_simple.latex_to_omml(r'\ce{Fe^{2+} + 2OH^{-} -> Fe(OH)2(s)}', display=False)
        xml = _x(el)
        joined = ''.join(_m_t_texts(xml))
        self.assertNotIn('^', joined)
        self.assertNotIn('{', joined)
        self.assertIn('2+', joined)
        self.assertIn('−', joined)

    def test_ce_inside_other_structures(self):
        el = _latex_simple.latex_to_omml(r'\frac{\ce{H2O}}{2}', display=True)
        self.assertEqual(_omml.linear_text(el), '(H_2O)/(2)')
        el2 = _latex_simple.latex_to_omml(r'\sqrt{\ce{SO4^2-}}', display=True)
        self.assertEqual(_omml.linear_text(el2), '√(SO_4^2−)')

    def test_regular_latex_unaffected(self):
        el = _latex_simple.latex_to_omml(r'\frac{1}{2}', display=False)
        xml = _x(el)
        self.assertIn('f>', xml)
        self.assertEqual(_omml.linear_text(el), '(1)/(2)')


# ---------------------------------------------------------------------------
# ast_bridge integration
# ---------------------------------------------------------------------------
class TestAstBridge(unittest.TestCase):
    def test_browser_ast_matches_latex_path(self):
        payload = '2H2 + O2 ->[ignition] 2H2O(g)'
        ast = _browser_chem_ast(payload)
        om_ast = _ast_bridge.js_ast_to_omml(ast)
        om_latex = _latex_simple.latex_to_omml(r'\ce{' + payload + '}', display=True)
        inner = om_latex.find('{%s}oMath' % M_NS)
        self.assertIsNotNone(inner)
        self.assertEqual(_omml.semantic_hash(om_ast), _omml.semantic_hash(inner))

    def test_chem_runs_are_upright_math(self):
        ast = _browser_chem_ast('Fe^2+')
        xml = _x(_ast_bridge.js_ast_to_omml(ast))
        self.assertIn('sSup', xml)
        self.assertIn('sty', xml)
        self.assertNotIn('nor', xml)

    def test_plain_text_slot_is_parsed(self):
        flat = {'version': 1, 'type': 'math', 'style': 'display', 'children': [
            {'type': 'template', 'template': 'chem-equation', 'props': {},
             'slots': [[{'type': 'text', 'text': '2H₂ + O₂ → 2H₂O', 'role': 'chem'}]]}]}
        om = _ast_bridge.js_ast_to_omml(flat)
        xml = _x(om)
        self.assertIn('sSub', xml)
        self.assertEqual(_omml.linear_text(om), '2H_2+O_2→2H_2O')

    def test_latex_round_trip(self):
        payload = '2H2 + O2 -> 2H2O'
        ast = _browser_chem_ast(payload)
        latex = _ast_bridge.js_ast_to_latex(ast)
        self.assertEqual(latex, r'\ce{2H_{2} + O_{2}->2H_{2}O}')
        back = _omml.linear_text(_chem.chem_to_omml(latex))
        self.assertEqual(back, '2H_2+O_2→2H_2O')
        fe = _ast_bridge.js_ast_to_latex(_browser_chem_ast('Fe^2+'))
        self.assertEqual(fe, r'\ce{Fe^{2+}}')

    def test_arrow_conditions_in_latex(self):
        ast = _browser_chem_ast('2H2 + O2 ->[ignition] 2H2O(g)')
        latex = _ast_bridge.js_ast_to_latex(ast)
        self.assertIn('[ignition]', latex)
        self.assertIn('(g)', latex)
        self.assertTrue(latex.startswith(r'\ce{') and latex.endswith('}'))


# ---------------------------------------------------------------------------
# Word (.docx) export
# ---------------------------------------------------------------------------
class TestDocxExport(unittest.TestCase):
    def build(self, item):
        return _documents.build_docx('Chemistry', [item], {})

    def test_docx_chem_equation(self):
        res = self.build({'latex': r'\ce{2H2 + O2 -> 2H2O}'})
        self.assertTrue(res['ok'])
        self.assertEqual(res['validation']['errors'], [])
        xml = _docx_xml(res['bytes'])
        texts = _m_t_texts(xml)
        self.assertNotIn('ce', [t.strip() for t in texts])
        self.assertNotIn('^', ''.join(texts))
        self.assertNotIn('->', ''.join(texts))
        self.assertIn('→', texts)
        self.assertGreaterEqual(xml.count('<m:sSub>'), 3)
        self.assertEqual(_m_t_joined(xml), '2H2+O2→2H2O')  # text runs in document order
        # python-docx opens the package
        from docx import Document
        doc = Document(io.BytesIO(res['bytes']))
        self.assertEqual(doc.paragraphs[0].text, 'Chemistry')

    def test_docx_charges_are_superscripts(self):
        res = self.build({'latex': r'\ce{MnO4^- + 8H^+ + 5e^- -> Mn^2+ + 4H2O}'})
        xml = _docx_xml(res['bytes'])
        texts = _m_t_texts(xml)
        joined = ''.join(texts)
        self.assertNotIn('^', joined)
        self.assertNotIn('ce', [t.strip() for t in texts])
        self.assertGreaterEqual(xml.count('<m:sSup>') + xml.count('<m:sSubSup>'), 4)
        # The superscript 2+ run pair exists for Mn^2+
        m = re.search(r'<m:sSup>.*?</m:sSup>', xml, re.DOTALL)
        self.assertIsNotNone(m)
        self.assertIn('sSup', xml)
        # Fe2+ plain form is also a superscript charge, never a subscript 2
        res2 = self.build({'latex': r'\ce{Fe2+}'})
        xml2 = _docx_xml(res2['bytes'])
        self.assertIn('<m:sSup>', xml2)
        self.assertNotIn('<m:sSub>', xml2)
        self.assertIn('2', ''.join(_m_t_texts(xml2)))
        self.assertIn('+', ''.join(_m_t_texts(xml2)))

    def test_docx_conditions_and_states(self):
        res = self.build({'latex': r'\ce{2H2 + O2 ->[ignition] 2H2O(g)}'})
        xml = _docx_xml(res['bytes'])
        self.assertIn('<m:limUpp>', xml)
        texts = _m_t_texts(xml)
        self.assertIn('ignition', ''.join(texts))
        self.assertIn('(g)', texts)
        self.assertNotIn('[', ''.join(texts))
        self.assertNotIn(']', ''.join(texts))
        self.assertRegex(xml, r'<m:nor/>.*?<m:t>\(g\)</m:t>')
        two = self.build({'latex': r'\ce{N2 + 3H2 <=>[Fe][400 K] 2NH3}'})
        xml2 = _docx_xml(two['bytes'])
        self.assertIn('<m:limLow>', xml2)
        self.assertIn('<m:limUpp>', xml2)
        joined = ''.join(_m_t_texts(xml2))
        self.assertIn('Fe', joined)
        self.assertIn('400', joined)

    def test_docx_ast_payload_matches_latex(self):
        payload = 'SO4^2- + Ba^2+ -> BaSO4(s)'
        res_latex = self.build({'latex': r'\ce{' + payload + '}'})
        res_ast = self.build({'ast': _browser_chem_ast(payload)})
        xml_latex = _docx_xml(res_latex['bytes'])
        xml_ast = _docx_xml(res_ast['bytes'])
        self.assertEqual(_m_t_joined(xml_latex), _m_t_joined(xml_ast))
        self.assertIn('sSup', xml_ast)
        self.assertIn('(s)', _m_t_texts(xml_ast))
        self.assertNotIn('^', _m_t_joined(xml_ast))

    def test_docx_flat_ast_fallback(self):
        flat = {'version': 1, 'type': 'math', 'style': 'display', 'children': [
            {'type': 'template', 'template': 'chem-formula', 'props': {},
             'slots': [[{'type': 'text', 'text': 'H₂SO₄', 'role': 'chem'}]]}]}
        res = self.build({'ast': flat})
        xml = _docx_xml(res['bytes'])
        self.assertIn('<m:sSub>', xml)
        self.assertNotIn('₂', ''.join(_m_t_texts(xml)))
        self.assertEqual(''.join(_m_t_texts(xml)), 'H2SO4')

    def test_docx_mixed_math_and_chem(self):
        res = self.build({'latex': r'\ce{2H2 + O2 -> 2H2O} \quad \Delta H = -572'})
        xml = _docx_xml(res['bytes'])
        self.assertIn('<m:sSub>', xml)
        texts = _m_t_texts(xml)
        self.assertIn('Δ', texts)
        self.assertIn('572', ''.join(texts))
        self.assertEqual(res['validation']['errors'], [])

    def test_docx_multi_equation_document_and_format(self):
        items = [
            {'latex': r'\ce{CH4 + 2O2 ->[heat] CO2 + 2H2O}', 'numbered': True},
            {'latex': r'\ce{Fe^2+ + 2OH^- -> Fe(OH)2(s)}'},
            {'latex': r'\frac{1}{2}'},
        ]
        res = _documents.build_docx('Reactions', items, {'numbered': True})
        self.assertEqual(res['count'], 3)
        self.assertEqual(res['validation']['errors'], [])
        xml = _docx_xml(res['bytes'])
        self.assertNotIn('^', _m_t_joined(xml))
        self.assertGreaterEqual(xml.count('<m:sSub>'), 5)
        with _tempdir() as td:
            path = td / 'reactions.docx'
            path.write_bytes(res['bytes'])
            info = _documents.inspect_document(str(path))
            self.assertEqual(info['format'], 'docx')
            self.assertEqual(info['store_records'], 3)
            self.assertFalse(info['validation']['errors'])
            self.assertTrue(any(r'\ce{' in r['latex'] for r in info['records']))
            fmt = _documents.format_document(str(path), str(path), {'size_pt': 14, 'color': 'black'})
            self.assertTrue(fmt['ok'])
            self.assertEqual(_documents.validate_document(str(path))['errors'], [])
            xml2 = _docx_xml(path.read_bytes())
            self.assertIn('<m:sSub>', xml2)
            self.assertNotIn('>ce<', xml2)

    def test_docx_render_fallback_picture(self):
        res = _documents.build_docx('Chem fallback', [{'latex': r'\ce{2H2 + O2 -> 2H2O}'}],
                                    {'render_fallback': True})
        self.assertEqual(res['validation']['errors'], [])
        xml = _docx_xml(res['bytes'])
        self.assertIn('<m:sSub>', xml)

    def test_docx_replace_equation_with_chem(self):
        res = self.build({'latex': r'x = 1'})
        with _tempdir() as td:
            path = td / 'replace.docx'
            path.write_bytes(res['bytes'])
            kind, ed = _documents.open_document(str(path))
            eq_id = ed.list_equations()[0].eq_id
            ed.replace_equation(eq_id, latex=r'\ce{2Na + 2H2O -> 2NaOH + H2}')
            ed.save(str(path))
            xml = _docx_xml(path.read_bytes())
            self.assertIn('<m:sSub>', xml)
            self.assertNotIn('>ce<', xml)
            self.assertNotIn('^', _m_t_joined(xml))
            self.assertEqual(_documents.validate_document(str(path))['errors'], [])


# ---------------------------------------------------------------------------
# PowerPoint (.pptx) export
# ---------------------------------------------------------------------------
class TestPptxExport(unittest.TestCase):
    def build(self, item):
        return _documents.build_pptx('Chemistry deck', [item], {})

    def test_pptx_chem_equation(self):
        res = self.build({'latex': r'\ce{2H2 + O2 ->[ignition] 2H2O(g)}'})
        self.assertTrue(res['ok'])
        self.assertEqual(res['validation']['errors'], [])
        slides = _pptx_xmls(res['bytes'])
        self.assertEqual(len(slides), 1)
        xml = slides[0]
        texts = _m_t_texts(xml)
        self.assertNotIn('ce', [t.strip() for t in texts])
        self.assertNotIn('^', ''.join(texts))
        self.assertIn('→', texts)
        self.assertIn('<m:limUpp>', xml)
        self.assertGreaterEqual(xml.count('<m:sSub>'), 3)
        # Native math is emitted directly; a text-only MCE fallback would not
        # show the equation in readers that lack the math namespace.
        self.assertIn('a14:m', xml)
        self.assertNotIn('<mc:Fallback>', xml)
        from pptx import Presentation
        prs = Presentation(io.BytesIO(res['bytes']))
        self.assertEqual(len(prs.slides), 1)

    def test_pptx_charges(self):
        res = self.build({'latex': r'\ce{Fe^2+ + 2OH^- -> Fe(OH)2(s)}'})
        xml = _pptx_xmls(res['bytes'])[0]
        self.assertIn('<m:sSup>', xml)
        joined = _m_t_joined(xml)
        self.assertNotIn('^', joined)
        self.assertIn('2+', joined)
        self.assertIn('−', joined)
        self.assertIn('(s)', _m_t_texts(xml))

    def test_pptx_ast_payload(self):
        payload = '2H2 + O2 -> 2H2O'
        res = self.build({'ast': _browser_chem_ast(payload)})
        xml = _pptx_xmls(res['bytes'])[0]
        self.assertEqual(_m_t_joined(xml), '2H2+O2→2H2O')
        self.assertIn('<m:sSub>', xml)
        self.assertEqual(res['validation']['errors'], [])

    def test_pptx_render_fallback(self):
        res = _documents.build_pptx('Chem fallback', [{'latex': r'\ce{2H2 + O2 -> 2H2O}'}],
                                    {'render_fallback': True})
        self.assertEqual(res['validation']['errors'], [])
        xml = _pptx_xmls(res['bytes'])[0]
        self.assertIn('<m:sSub>', xml)
        self.assertIn('mc:AlternateContent', xml)
        self.assertIn('<mc:Choice', xml)
        self.assertIn('<mc:Fallback>', xml)
        self.assertIn('a:blip', xml)
        self.assertNotIn('<a:t>Equation:', xml)

    def test_pptx_inspect_roundtrip(self):
        res = self.build({'latex': r'\ce{CuSO4·5H2O}'})
        with _tempdir() as td:
            path = td / 'chem.pptx'
            path.write_bytes(res['bytes'])
            info = _documents.inspect_document(str(path))
            self.assertEqual(info['format'], 'pptx')
            self.assertEqual(info['store_records'], 1)
            self.assertFalse(info['validation']['errors'])
            self.assertIn('CuSO', info['records'][0]['latex'])


# ---------------------------------------------------------------------------
# HTTP API (/api/export/...)
# ---------------------------------------------------------------------------
class TestHttpExport(unittest.TestCase):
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

    def post_raw(self, path, payload):
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(payload).encode('utf-8'),
            headers={'Content-Type': 'application/json', 'X-Formularly-Client': 'local'},
        )
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.read(), r.headers

    def test_export_docx_latex_only(self):
        data, headers = self.post_raw('/api/export/docx', {
            'title': 'Chem API', 'latex': r'\ce{2H2 + O2 ->[ignition] 2H2O(g)}'})
        self.assertTrue(data.startswith(b'PK'))
        self.assertIn('wordprocessingml', headers.get('Content-Type', ''))
        xml = _docx_xml(data)
        self.assertIn('<m:sSub>', xml)
        self.assertIn('<m:limUpp>', xml)
        self.assertNotIn('^', _m_t_joined(xml))
        self.assertNotIn('ce', [t.strip() for t in _m_t_texts(xml)])

    def test_export_docx_with_ast(self):
        ast = _browser_chem_ast('Fe^2+ + 2OH^- -> Fe(OH)2(s)')
        data, _ = self.post_raw('/api/export/docx', {
            'title': 'Chem API', 'latex': r'\ce{Fe^2+ + 2OH^- -> Fe(OH)2(s)}', 'ast': ast})
        xml = _docx_xml(data)
        self.assertIn('<m:sSup>', xml)
        self.assertNotIn('^', _m_t_joined(xml))
        self.assertIn('(s)', _m_t_texts(xml))

    def test_export_pptx(self):
        data, headers = self.post_raw('/api/export/pptx', {
            'title': 'Chem deck', 'latex': r'\ce{SO4^2- + Ba^2+ -> BaSO4(s)}'})
        self.assertTrue(data.startswith(b'PK'))
        self.assertIn('presentationml', headers.get('Content-Type', ''))
        xml = _pptx_xmls(data)[0]
        self.assertIn('<m:sSup>', xml)
        self.assertNotIn('^', _m_t_joined(xml))

    def test_export_svg(self):
        data, headers = self.post_raw('/api/export/svg', {'latex': r'\ce{2H2 + O2 -> 2H2O}'})
        svg = data.decode('utf-8')
        self.assertIn('<svg', svg)
        title = re.findall(r'<title[^>]*>(.*?)</title>', svg)
        self.assertTrue(title)
        self.assertNotIn('ce ', title[0])
        self.assertTrue('→' in title[0] or 'right arrow' in ''.join(re.findall(r'<desc[^>]*>(.*?)</desc>', svg)))


# ---------------------------------------------------------------------------
# Renderer + CLI
# ---------------------------------------------------------------------------
class TestRenderAndCli(unittest.TestCase):
    def test_render_equation_svg(self):
        res = _documents.render_equation_svg(latex=r'\ce{Fe^2+ + 2OH^- -> Fe(OH)2(s)}', font_size=20)
        self.assertTrue(res['ok'])
        svg = res['svg']
        self.assertIn('<svg', svg)
        self.assertGreater(res['width_pt'], 0)
        self.assertGreater(res['height_pt'], 0)
        self.assertNotIn('ce ', svg)

    def test_cli_export_docx(self):
        with _tempdir() as td:
            out = td / 'cli-chem.docx'
            with contextlib.redirect_stdout(io.StringIO()):
                rc = _documents.main('export', [
                    '--format', 'docx', '--title', 'CLI chem',
                    '--latex', r'\ce{CH4 + 2O2 ->[heat] CO2 + 2H2O}', '--out', str(out)])
            self.assertEqual(rc, 0)
            self.assertTrue(out.exists())
            info = _documents.inspect_document(str(out))
            self.assertEqual(info['format'], 'docx')
            self.assertFalse(info['validation']['errors'])
            xml = _docx_xml(out.read_bytes())
            self.assertIn('<m:sSub>', xml)
            self.assertNotIn('^', _m_t_joined(xml))
            self.assertNotIn('ce', [t.strip() for t in _m_t_texts(xml)])

    def test_cli_export_pptx(self):
        with _tempdir() as td:
            out = td / 'cli-chem.pptx'
            with contextlib.redirect_stdout(io.StringIO()):
                rc = _documents.main('export', [
                    '--format', 'pptx', '--title', 'CLI chem',
                    '--latex', r'\ce{2Na + 2H2O -> 2NaOH + H2}', '--out', str(out)])
            self.assertEqual(rc, 0)
            xml = _pptx_xmls(out.read_bytes())[0]
            self.assertIn('<m:sSub>', xml)
            self.assertNotIn('^', _m_t_joined(xml))


# ---------------------------------------------------------------------------
# Tiny temp-dir helper (keeps scratch files inside a scratch directory next to the tests)
# ---------------------------------------------------------------------------
class _tempdir:
    def __enter__(self):
        import tempfile
        self._td = tempfile.TemporaryDirectory()
        return Path(self._td.name)

    def __exit__(self, *exc):
        self._td.cleanup()
        return False


if __name__ == '__main__':
    unittest.main(verbosity=2)
