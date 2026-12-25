"""Tests for the element database, atomic weights and periodic-table helpers.

Run with:
    python3 -m unittest tests.test_elements -v
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from equation_editor import elements as E

CORES = {
    'He': ['1s2'],
    'Ne': ['1s2', '2s2', '2p6'],
    'Ar': ['1s2', '2s2', '2p6', '3s2', '3p6'],
    'Kr': ['1s2', '2s2', '2p6', '3s2', '3p6', '3d10', '4s2', '4p6'],
    'Xe': ['1s2', '2s2', '2p6', '3s2', '3p6', '3d10', '4s2', '4p6', '4d10', '5s2', '5p6'],
    'Rn': ['1s2', '2s2', '2p6', '3s2', '3p6', '3d10', '4s2', '4p6', '4d10', '5s2', '5p6',
           '4f14', '5d10', '6s2', '6p6'],
}


def electron_count(config: str) -> int:
    text = str(config).strip()
    total = 0
    m = re.match(r'^\[(He|Ne|Ar|Kr|Xe|Rn)\]\s*', text)
    if m:
        for part in CORES[m.group(1)]:
            total += int(re.search(r'\d+$', part).group(0))
        text = text[m.end():]
    for _, _, count in re.findall(r'(\d)([spdf])(\d+)', text):
        total += int(count)
    return total


class TestElementData(unittest.TestCase):
    def test_meta_and_counts(self):
        self.assertEqual(len(E.ELEMENTS), 118)
        self.assertEqual(E.DATA_META['elementCount'], 118)
        self.assertEqual(E.DATA_VERSION, E.DATA_META['version'])
        self.assertIn('CIAAW', E.DATA_META['atomicWeights']['standard'])
        self.assertIn('2021', E.DATA_META['atomicWeights']['standard'])
        self.assertIn('2024', E.DATA_META['atomicWeights']['standard'])
        self.assertIn('MIT', E.DATA_META['licence'])
        self.assertEqual([e['atomicNumber'] for e in E.ELEMENTS], list(range(1, 119)))
        self.assertEqual(E.ELEMENT_SYMBOLS[0], 'H')
        self.assertEqual(E.ELEMENT_SYMBOLS[-1], 'Og')
        self.assertEqual(len(set(E.ELEMENT_SYMBOLS)), 118)
        self.assertEqual(len({e['name'] for e in E.ELEMENTS}), 118)
        self.assertEqual(len(E.POLYATOMIC_IONS), 38)
        self.assertGreaterEqual(len(E.POLYATOMIC_IONS), 35)

    def test_validate_elements(self):
        result = E.validate_elements()
        self.assertEqual(result['errors'], [])
        self.assertTrue(result['ok'])

    def test_json_document_matches_module(self):
        path = ROOT / 'app' / 'data' / 'elements.json'
        self.assertTrue(path.exists(), path)
        doc = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(doc['elements'], E.ELEMENTS)
        self.assertEqual(doc['polyatomicIons'], E.POLYATOMIC_IONS)
        self.assertEqual(doc['meta'], E.META)
        self.assertEqual(doc['meta']['elementCount'], 118)

    def test_atomic_weights_reference_values(self):
        expected = {'H': 1.008, 'C': 12.011, 'O': 15.999, 'Na': 22.990, 'Cl': 35.45, 'Ca': 40.078}
        for symbol, weight in expected.items():
            self.assertEqual(E.atomic_weight(symbol), weight, symbol)
            self.assertEqual(E.atomic_weight(E.atomic_number(symbol)), weight, symbol)
            self.assertEqual(E.ATOMIC_WEIGHTS[symbol], weight)
        self.assertEqual(E.sum_atomic_weights({'H': 2, 'O': 1}), 18.015)
        self.assertEqual(round(E.sum_atomic_weights({'Na': 1, 'Cl': 1}), 2), 58.44)
        self.assertEqual(round(E.sum_atomic_weights({'Ca': 1, 'C': 1, 'O': 3}), 2), 100.09)
        water = E.sum_atomic_weights({'H': 2, 'O': 1})
        self.assertEqual(f"{2 * E.atomic_weight('H') / water * 100:.2f}", '11.19')
        self.assertEqual(f"{E.atomic_weight('O') / water * 100:.2f}", '88.81')
        info = E.atomic_weight_info('Na')
        self.assertEqual(info['kind'], 'standard')
        self.assertEqual(info['uncertainty'], 0.001)
        self.assertEqual(info['standard']['kind'], 'value')
        self.assertEqual(info['standard']['value'], 22.98976928)
        self.assertEqual(info['standard']['display'], '22.989 769 28(2)')
        o = E.atomic_weight_info('O')
        self.assertEqual(o['standard']['kind'], 'interval')
        self.assertEqual(o['standard']['interval'], [15.99903, 15.99977])
        self.assertEqual(o['display'], '15.999 \u00b1 0.001')
        tc = E.atomic_weight_info('Tc')
        self.assertEqual(tc['kind'], 'bracketed')
        self.assertEqual(tc['value'], 98)
        self.assertEqual(tc['standard']['kind'], 'radioactive')
        self.assertEqual(tc['standard']['massNumber'], 98)

    def test_lookups(self):
        self.assertEqual(E.get_element(8)['symbol'], 'O')
        self.assertEqual(E.get_element('8')['symbol'], 'O')
        self.assertEqual(E.get_element('O')['name'], 'Oxygen')
        self.assertEqual(E.get_element('oxygen')['symbol'], 'O')
        self.assertEqual(E.get_element('OXYGEN')['symbol'], 'O')
        self.assertEqual(E.get_element('fe')['symbol'], 'Fe')
        self.assertEqual(E.get_element('Aluminium')['symbol'], 'Al')
        self.assertEqual(E.get_element('Caesium')['symbol'], 'Cs')
        self.assertEqual(E.get_element('Sulphur')['symbol'], 'S')
        self.assertEqual(E.get_element('Iron')['atomicNumber'], 26)
        self.assertIsNone(E.get_element(0))
        self.assertIsNone(E.get_element(119))
        self.assertIsNone(E.get_element('Xx'))
        self.assertIsNone(E.get_element(''))
        self.assertIsNone(E.get_element(None))
        self.assertIsNone(E.get_element(True))
        self.assertEqual(E.by_atomic_number(79)['symbol'], 'Au')
        self.assertIsNone(E.by_atomic_number(1.5))
        self.assertEqual(E.by_symbol('Cl')['atomicNumber'], 17)
        self.assertEqual(E.by_symbol('CL')['atomicNumber'], 17)
        self.assertIsNone(E.by_symbol('Xx'))
        self.assertEqual(E.by_name('mercury')['symbol'], 'Hg')
        self.assertIsNone(E.by_name('unknown'))
        with self.assertRaises(KeyError):
            E.require_element('Xx')
        self.assertEqual(E.require_element('He')['atomicNumber'], 2)
        self.assertEqual(E.atomic_number('Fe'), 26)
        self.assertEqual(E.atomic_number('nope'), 0)
        self.assertEqual(E.element_name('Fe'), 'Iron')
        self.assertEqual(E.element_name('nope'), 'nope')
        self.assertTrue(E.is_element('Fe'))
        self.assertFalse(E.is_element('FE'))
        self.assertFalse(E.is_element('Xx'))
        self.assertFalse(E.is_element(26))
        self.assertEqual(E.ELEMENT_NAMES['Fe'], 'Iron')
        self.assertEqual(E.ATOMIC_NUMBER['Au'], 79)
        self.assertEqual(E.ELEMENTS_BY_Z[26]['symbol'], 'Fe')
        self.assertEqual(E.ELEMENTS_BY_SYMBOL['Hg']['atomicNumber'], 80)
        with self.assertRaises(ValueError):
            E.sum_atomic_weights({'H': float('nan')})
        with self.assertRaises(ValueError):
            E.sum_atomic_weights({'H': float('inf')})

    def test_atomic_weight_errors(self):
        with self.assertRaises(KeyError):
            E.atomic_weight('Xx')
        with self.assertRaises(KeyError):
            E.atomic_weight(200)
        with self.assertRaises(KeyError):
            E.sum_atomic_weights({'H': 2, 'Xx': 1})
        with self.assertRaises(ValueError):
            E.sum_atomic_weights({'H': -1})
        with self.assertRaises(ValueError):
            E.sum_atomic_weights({'H': '2'})
        with self.assertRaises(TypeError):
            E.sum_atomic_weights(None)
        self.assertEqual(E.sum_atomic_weights({}), 0.0)

    def test_groups_periods_blocks(self):
        group_counts = [7, 6, 2, 4, 4, 4, 4, 4, 4, 4, 4, 4, 6, 6, 6, 6, 6, 7]
        for g in range(1, 19):
            self.assertEqual(len(E.elements_in_group(g)), group_counts[g - 1], f'group {g}')
        self.assertEqual([e['symbol'] for e in E.elements_in_group(1)],
                         ['H', 'Li', 'Na', 'K', 'Rb', 'Cs', 'Fr'])
        self.assertEqual([e['symbol'] for e in E.elements_in_group(18)],
                         ['He', 'Ne', 'Ar', 'Kr', 'Xe', 'Rn', 'Og'])
        self.assertEqual([e['symbol'] for e in E.elements_in_period(1)], ['H', 'He'])
        self.assertEqual(len(E.elements_in_period(4)), 18)
        self.assertEqual(len(E.elements_in_period(6)), 32)
        self.assertEqual(len(E.elements_in_period(7)), 32)
        self.assertEqual(len(E.elements_in_block('s')), 14)
        self.assertEqual(len(E.elements_in_block('p')), 36)
        self.assertEqual(len(E.elements_in_block('d')), 38)
        self.assertEqual(len(E.elements_in_block('f')), 30)
        self.assertEqual(len(E.elements_in_series('lanthanide')), 15)
        self.assertEqual(len(E.elements_in_series('actinide')), 15)
        self.assertEqual(E.elements_in_series('unknown'), [])
        self.assertEqual(len(E.elements_by_category('noble gas')), 7)
        self.assertEqual(len(E.elements_by_category('alkali metal')), 6)
        self.assertEqual(len(E.elements_by_category('halogen')), 6)
        self.assertEqual(sum(len(E.elements_in_block(b)) for b in 'spdf'), 118)
        with self.assertRaises(ValueError):
            E.elements_in_group(0)
        with self.assertRaises(ValueError):
            E.elements_in_group(19)
        with self.assertRaises(ValueError):
            E.elements_in_period(8)
        with self.assertRaises(ValueError):
            E.elements_in_block('g')
        fe = E.require_element('Fe')
        self.assertEqual((fe['group'], fe['period'], fe['block'], fe['category']),
                         (8, 4, 'd', 'transition metal'))
        u = E.require_element('U')
        self.assertEqual((u['group'], u['period'], u['block'], u['series']), (None, 7, 'f', 'actinide'))
        self.assertEqual(E.require_element('La')['series'], 'lanthanide')
        self.assertEqual(E.require_element('Hf')['group'], 4)
        self.assertEqual(E.require_element('Og')['category'], 'noble gas')

    def test_search(self):
        self.assertEqual(E.search_elements(''), [])
        self.assertEqual(E.search_elements('   '), [])
        self.assertEqual(E.search_elements('zzz'), [])
        self.assertEqual(E.search_elements('iron')[0]['symbol'], 'Fe')
        self.assertEqual(E.search_elements('fe')[0]['symbol'], 'Fe')
        self.assertEqual([e['symbol'] for e in E.search_elements('26')], ['Fe'])
        self.assertEqual(E.search_elements('200'), [])
        self.assertEqual(E.search_elements('n')[0]['symbol'], 'N')
        self.assertEqual([e['symbol'] for e in E.search_elements('hydro')], ['H'])
        self.assertIn('Hg', [e['symbol'] for e in E.search_elements('mer')])
        self.assertIn('Al', [e['symbol'] for e in E.search_elements('alum')])
        self.assertIn('Cs', [e['symbol'] for e in E.search_elements('caesium')])
        self.assertEqual(len(E.search_elements('a', limit=3)), 3)
        all_a = E.search_elements('a')
        self.assertEqual(len({e['atomicNumber'] for e in all_a}), len(all_a))

    def test_electron_configurations(self):
        for el in E.ELEMENTS:
            self.assertEqual(electron_count(el['electronConfigurationFull']), el['atomicNumber'], el['symbol'])
            self.assertEqual(electron_count(el['electronConfiguration']), el['atomicNumber'], el['symbol'])
            self.assertTrue(el['electronConfigurationFull'].startswith(
                '1s1' if el['atomicNumber'] == 1 else '1s2'), el['symbol'])
        expected = {
            'H': '1s1', 'He': '1s2', 'Li': '[He] 2s1', 'C': '[He] 2s2 2p2', 'O': '[He] 2s2 2p4',
            'Cr': '[Ar] 3d5 4s1', 'Cu': '[Ar] 3d10 4s1', 'Nb': '[Kr] 4d4 5s1', 'Mo': '[Kr] 4d5 5s1',
            'Ru': '[Kr] 4d7 5s1', 'Rh': '[Kr] 4d8 5s1', 'Pd': '[Kr] 4d10', 'Ag': '[Kr] 4d10 5s1',
            'La': '[Xe] 5d1 6s2', 'Ce': '[Xe] 4f1 5d1 6s2', 'Gd': '[Xe] 4f7 5d1 6s2',
            'Lu': '[Xe] 4f14 5d1 6s2', 'Pt': '[Xe] 4f14 5d9 6s1', 'Au': '[Xe] 4f14 5d10 6s1',
            'Ac': '[Rn] 6d1 7s2', 'Th': '[Rn] 6d2 7s2', 'U': '[Rn] 5f3 6d1 7s2',
            'Lr': '[Rn] 5f14 7s2 7p1', 'Og': '[Rn] 5f14 6d10 7s2 7p6',
        }
        for symbol, config in expected.items():
            self.assertEqual(E.require_element(symbol)['electronConfiguration'], config, symbol)
        self.assertEqual(E.require_element('Cr')['electronConfigurationFull'],
                         '1s2 2s2 2p6 3s2 3p6 3d5 4s1')
        self.assertEqual(E.require_element('Pd')['electronConfigurationFull'],
                         '1s2 2s2 2p6 3s2 3p6 3d10 4s2 4p6 4d10')
        self.assertEqual(E.electron_configuration_for_z(26),
                         '1s2 2s2 2p6 3s2 3p6 3d6 4s2')
        self.assertEqual(E.electron_configuration_for_z(24),
                         '1s2 2s2 2p6 3s2 3p6 3d5 4s1')
        self.assertEqual(E.electron_configuration_for_z(0), '')
        self.assertEqual(E.electron_configuration_for_z(119), '')
        self.assertEqual(E.valence_electrons('H'), 1)
        self.assertEqual(E.valence_electrons('He'), 2)
        self.assertEqual(E.valence_electrons('Na'), 1)
        self.assertEqual(E.valence_electrons('O'), 6)
        self.assertEqual(E.valence_electrons('Cl'), 7)
        self.assertEqual(E.valence_electrons('Ne'), 8)
        self.assertEqual(E.valence_electrons('Fe'), 2)
        self.assertEqual(E.valence_electrons('Xx'), 0)
        self.assertFalse(E.require_element('Lr')['electronConfigurationPredicted'])
        self.assertTrue(E.require_element('Og')['electronConfigurationPredicted'])
        self.assertTrue(E.require_element('Lr').get('electronConfigurationNote'))

    def test_oxidation_states_and_ions(self):
        for el in E.ELEMENTS:
            ox = el['oxidationStates']
            self.assertIsInstance(ox, list, el['symbol'])
            self.assertEqual(len(set(ox)), len(ox), el['symbol'])
            self.assertEqual(ox, sorted(ox), el['symbol'])
            self.assertTrue(all(isinstance(v, int) and not isinstance(v, bool) for v in ox))
        self.assertIn(7, E.common_oxidation_states('Mn'))
        self.assertIn(6, E.common_oxidation_states('Cr'))
        self.assertTrue({-2, -1, 2}.issubset(set(E.common_oxidation_states('O'))))
        self.assertEqual(E.common_oxidation_states('Fe'), [2, 3])
        self.assertIn(7, E.common_oxidation_states('Cl'))
        self.assertIn(8, E.common_oxidation_states('Xe'))
        fe = E.common_ions('Fe')
        self.assertEqual([i['formula'] for i in fe], ['Fe^2+', 'Fe^3+'])
        self.assertEqual([i['charge'] for i in fe], [2, 3])
        self.assertEqual(fe[0]['display'], 'Fe\u00b2\u207a')
        self.assertEqual(E.common_ions('Na')[0],
                         {'formula': 'Na^+', 'charge': 1, 'name': 'sodium ion', 'display': 'Na\u207a'})
        self.assertEqual(E.common_ions('O')[0]['formula'], 'O^2-')
        self.assertEqual(E.common_ions('O')[0]['display'], 'O\u00b2\u207b')
        self.assertEqual(E.common_ions('Cl')[0]['formula'], 'Cl^-')
        for el in E.ELEMENTS:
            for ion in el['commonIons']:
                self.assertTrue(ion['formula'].startswith(el['symbol']), ion['formula'])
                m = re.search(r'\^(\d*)([+-])$', ion['formula'])
                self.assertIsNotNone(m, ion['formula'])
                mag = int(m.group(1)) if m.group(1) else 1
                self.assertEqual(ion['charge'], mag if m.group(2) == '+' else -mag, ion['formula'])
                self.assertGreater(len(ion['name']), 2)
                self.assertGreaterEqual(len(ion['display']), 2)
        mn = E.common_oxidation_states('Mn')
        mn.append(99)
        self.assertNotIn(99, E.common_oxidation_states('Mn'))
        ions = E.common_ions('Fe')
        ions[0]['charge'] = 99
        self.assertEqual(E.common_ions('Fe')[0]['charge'], 2)

    def test_polyatomic_ions(self):
        formulas = [p['formula'] for p in E.POLYATOMIC_IONS]
        self.assertEqual(len(formulas), len(set(formulas)))
        for p in E.POLYATOMIC_IONS:
            self.assertNotEqual(p['charge'], 0)
            self.assertEqual(p['category'], 'cation' if p['charge'] > 0 else 'anion')
            self.assertGreater(sum(p['composition'].values()), 0)
            self.assertTrue(p['display'])
            self.assertIs(E.polyatomic_ion(p['formula']), p)
            self.assertIs(E.polyatomic_ion(p['display']), p)
            self.assertIs(E.polyatomic_ion(p['name']), p)
        self.assertEqual(E.polyatomic_ion('SO4^2-')['name'], 'sulfate')
        self.assertEqual(E.polyatomic_ion('SO4\u00b2\u207b')['name'], 'sulfate')
        self.assertEqual(E.polyatomic_ion('sulfate')['formula'], 'SO4^2-')
        self.assertEqual(E.polyatomic_ion('bicarbonate')['formula'], 'HCO3^-')
        self.assertEqual(E.polyatomic_ion('hydrogen carbonate')['formula'], 'HCO3^-')
        self.assertEqual(E.polyatomic_ion('acetate')['formula'], 'CH3COO^-')
        self.assertEqual(E.polyatomic_ion('MnO4^-')['name'], 'permanganate')
        self.assertEqual(E.polyatomic_ion('MnO4^2-')['name'], 'manganate')
        self.assertEqual(E.polyatomic_ion('Cr2O7^2-')['name'], 'dichromate')
        self.assertEqual(E.polyatomic_ion('NH4^+')['name'], 'ammonium')
        self.assertEqual(E.polyatomic_ion('aluminate')['formula'], 'Al(OH)4^-')
        self.assertEqual(E.polyatomic_ion('SO4^2-')['composition'], {'S': 1, 'O': 4})
        self.assertEqual(E.polyatomic_ion('CH3COO^-')['composition'], {'C': 2, 'H': 3, 'O': 2})
        self.assertIsNone(E.polyatomic_ion('Xx^2+'))
        self.assertTrue(any(p['name'] == 'perchlorate' for p in E.find_polyatomic_ions('chlor')))
        self.assertGreaterEqual(len(E.find_polyatomic_ions('sulf')), 4)
        self.assertEqual(E.find_polyatomic_ions(''), [])

    def test_periodic_table_layout(self):
        layout = E.periodic_table_layout()
        self.assertEqual(len(layout), 118)
        self.assertEqual(len({(c['row'], c['column']) for c in layout}), 118)
        pos = {c['symbol']: (c['column'], c['row']) for c in layout}
        self.assertEqual(pos['H'], (1, 1))
        self.assertEqual(pos['He'], (18, 1))
        self.assertEqual(pos['Li'], (1, 2))
        self.assertEqual(pos['B'], (13, 2))
        self.assertEqual(pos['Ne'], (18, 2))
        self.assertEqual(pos['Sc'], (3, 4))
        self.assertEqual(pos['Zn'], (12, 4))
        self.assertEqual(pos['Hf'], (4, 6))
        self.assertEqual(pos['Rn'], (18, 6))
        self.assertEqual(pos['La'], (3, 9))
        self.assertEqual(pos['Lu'], (17, 9))
        self.assertEqual(pos['Ac'], (3, 10))
        self.assertEqual(pos['Lr'], (17, 10))
        self.assertEqual(pos['Rf'], (4, 7))
        self.assertEqual(pos['Og'], (18, 7))
        self.assertFalse(any(c['row'] == 8 for c in layout))
        for c in layout:
            self.assertTrue(1 <= c['column'] <= 18)
            self.assertTrue(1 <= c['row'] <= 10 and c['row'] != 8)

    def test_physical_properties(self):
        states = {e['symbol']: e['stateAtSTP'] for e in E.ELEMENTS}
        self.assertEqual(states['H'], 'gas')
        self.assertEqual(states['Br'], 'liquid')
        self.assertEqual(states['Hg'], 'liquid')
        self.assertEqual(states['Fe'], 'solid')
        self.assertEqual(states['Rn'], 'gas')
        self.assertEqual([e['symbol'] for e in E.ELEMENTS if e['stateAtSTP'] == 'liquid'], ['Br', 'Hg'])
        self.assertEqual(E.require_element('Fe')['meltingPointK'], 1811)
        self.assertEqual(E.require_element('Fe')['boilingPointK'], 3134)
        self.assertEqual(E.require_element('Fe')['densityGcm3'], 7.874)
        self.assertEqual(E.require_element('H')['meltingPointK'], 13.81)
        self.assertEqual(E.require_element('H')['boilingPointK'], 20.28)
        self.assertEqual(E.require_element('Hg')['meltingPointK'], 234.32)
        self.assertEqual(E.require_element('W')['meltingPointK'], 3695)
        self.assertEqual(E.require_element('F')['electronegativity'], 3.98)
        self.assertEqual(E.require_element('O')['electronegativity'], 3.44)
        self.assertEqual(E.require_element('H')['electronegativity'], 2.2)
        for el in E.ELEMENTS:
            for field in ('meltingPointK', 'boilingPointK', 'densityGcm3', 'atomicRadiusPm',
                          'ionizationEnergyEv', 'electronAffinityEv'):
                v = el[field]
                self.assertTrue(v is None or (isinstance(v, (int, float)) and v > 0),
                                f"{el['symbol']}.{field}={v!r}")
            self.assertIsInstance(el['statePredicted'], bool)
        for z in range(104, 119):
            el = E.by_atomic_number(z)
            self.assertTrue(el['statePredicted'], z)
            self.assertTrue(el['electronConfigurationPredicted'], z)
        self.assertFalse(E.require_element('Fe')['statePredicted'])
        self.assertEqual(E.require_element('Fe')['discoveryYear'], 'Ancient')
        self.assertEqual(E.require_element('H')['discoveryYear'], 1766)

    def test_generated_js_is_in_sync(self):
        script = ROOT / 'scripts' / 'build_elements_data.py'
        if not script.exists():
            self.skipTest('build script not present')
        proc = subprocess.run([sys.executable, str(script), '--check'],
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_js_python_parity(self):
        node = os.environ.get('NODE') or shutil.which('node') or shutil.which('nodejs')
        if not node:
            self.skipTest('node is not on PATH')
        mod_url = (ROOT / 'app' / 'js' / 'core' / 'elements.js').as_uri()
        script = f"""
import * as E from {json.dumps(mod_url)};
const fields = ['atomicNumber','symbol','name','nameIUPAC','aliases','atomicWeight',
  'atomicWeightDisplay','atomicWeightUncertainty','atomicWeightKind','standardAtomicWeight',
  'group','period','block','category','series','electronConfiguration',
  'electronConfigurationFull','electronConfigurationPredicted','electronConfigurationNote','electronegativity',
  'oxidationStates','commonIons','stateAtSTP','statePredicted','meltingPointK',
  'boilingPointK','densityGcm3','atomicRadiusPm','ionizationEnergyEv','electronAffinityEv',
  'discoveryYear'];
const elements = E.ELEMENTS.map(e => Object.fromEntries(fields.map(f => [f, e[f]])));
const out = {{
  elements,
  polyatomicIons: E.POLYATOMIC_IONS,
  layout: E.periodicTableLayout(),
  searchIron: E.searchElements('iron').map(e => e.symbol),
  searchA: E.searchElements('a').map(e => e.symbol),
  search26: E.searchElements('26').map(e => e.symbol),
  validate: E.validateElements(),
  weightInfoNa: E.atomicWeightInfo('Na'),
  weightInfoO: E.atomicWeightInfo('O'),
  weightInfoTc: E.atomicWeightInfo('Tc'),
  sums: {{
    water: E.sumAtomicWeights({{H: 2, O: 1}}),
    nacl: E.sumAtomicWeights({{Na: 1, Cl: 1}}),
    caco3: E.sumAtomicWeights({{Ca: 1, C: 1, O: 3}}),
  }},
  ion: E.polyatomicIon('SO4\\u00b2\\u207b'),
  commonIonsFe: E.commonIons('Fe'),
  oxMn: E.commonOxidationStates('Mn'),
  stateBr: E.bySymbol('Br').stateAtSTP,
}};
console.log(JSON.stringify(out));
"""
        proc = subprocess.run([node, '--input-type=module', '-e', script],
                              capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        js = json.loads(proc.stdout)
        self.assertEqual(js['elements'], E.ELEMENTS)
        self.assertEqual(js['polyatomicIons'], E.POLYATOMIC_IONS)
        self.assertEqual(js['layout'], E.periodic_table_layout())
        self.assertEqual(js['searchIron'], [e['symbol'] for e in E.search_elements('iron')])
        self.assertEqual(js['searchA'], [e['symbol'] for e in E.search_elements('a')])
        self.assertEqual(js['search26'], [e['symbol'] for e in E.search_elements('26')])
        self.assertEqual(js['validate'], E.validate_elements())
        self.assertEqual(js['weightInfoNa'], E.atomic_weight_info('Na'))
        self.assertEqual(js['weightInfoO'], E.atomic_weight_info('O'))
        self.assertEqual(js['weightInfoTc'], E.atomic_weight_info('Tc'))
        self.assertEqual(js['sums']['water'], E.sum_atomic_weights({'H': 2, 'O': 1}))
        self.assertEqual(js['sums']['nacl'], E.sum_atomic_weights({'Na': 1, 'Cl': 1}))
        self.assertEqual(js['sums']['caco3'], E.sum_atomic_weights({'Ca': 1, 'C': 1, 'O': 3}))
        self.assertEqual(js['ion'], E.polyatomic_ion('SO4\u00b2\u207b'))
        self.assertEqual(js['commonIonsFe'], E.common_ions('Fe'))
        self.assertEqual(js['oxMn'], E.common_oxidation_states('Mn'))
        self.assertEqual(js['stateBr'], 'liquid')


if __name__ == '__main__':
    unittest.main()
