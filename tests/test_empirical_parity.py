"""Cross-language parity checks between the JS and Python empirical-formula engines."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor import empirical as E  # noqa: E402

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

EXTRA_CASES = [
    ('analyzeFormula', ['Ca3(PO4)2']),
    ('analyzeFormula', ['H2O', None]),
    ('formatFormula', [{'C': 1, 'H': 4}, None]),
    ('analyzeFormula', ['Na2CO3·10H2O']),
    ('analyzeFormula', ['Cu(NO3)2·3H2O']),
    ('analyzeFormula', ['Fe4[Fe(CN)6]3']),
    ('analyzeFormula', ['KAl(SO4)2·12H2O']),
    ('analyzeFormula', ['(NH4)3PO4']),
    ('analyzeFormula', ['Al2(SO4)3·18H2O']),
    ('analyzeFormula', ['Mg(OH)2']),
    ('analyzeFormula', ['NaHCO3']),
    ('analyzeFormula', ['K2Cr2O7']),
    ('analyzeFormula', ['C2H5OH']),
    ('analyzeFormula', ['CH3COONa']),
    ('analyzeFormula', ['C6H5COOH']),
    ('analyzeFormula', ['S2O3^2-']),
    ('analyzeFormula', ['C2O4^2-']),
    ('analyzeFormula', ['HPO4^2-']),
    ('analyzeFormula', ['H2PO4^-']),
    ('analyzeFormula', ['ClO3-']),
    ('analyzeFormula', ['BrO3-']),
    ('analyzeFormula', ['IO3-']),
    ('analyzeFormula', ['NO2-']),
    ('analyzeFormula', ['CrO4^2-']),
    ('analyzeFormula', ['N3^-']),
    ('analyzeFormula', ['^2H', {'isotopeMasses': {'2': 2.014102}}]),
    ('analyzeFormula', ['H2O(g)']),
    ('analyzeFormula', ['CaCO3(s)']),
    ('analyzeFormula', ['CuSO4·5H2O(s)']),
    ('analyzeFormula', ['D']),
    ('analyzeFormula', ['Al3+']),
    ('analyzeFormula', ['O^2-']),
    ('empiricalFormula', [{'C': 40.0, 'H': 6.7, 'O': 53.3}, {'tolerance': 0.05}]),
    ('empiricalFormula', [{'C': 40.0, 'H': 6.7, 'O': 53.3}, {'tolerance': 0.02}]),
    ('empiricalFormula', [{'C': 74.02, 'H': 8.47, 'N': 17.51}]),
    ('empiricalFormula', [{'C': 63.15, 'H': 5.30, 'O': 31.55}]),
    ('empiricalFormula', [{'K': 38.67, 'N': 13.86, 'O': 47.47}]),
    ('empiricalFormula', [{'C': 24.02, 'H': 4.04, 'Cl': 71.94}]),
    ('empiricalFormula', [{'C': 10.0, 'H': 0.84, 'Cl': 89.09}]),
    ('empiricalFormula', [{'C': 3.0, 'H': 0.25}]),
    ('empiricalFormula', [{'C': 3.0, 'H': 0.5}]),
    ('empiricalFormula', [{'C': 3.0, 'H': 0.75}]),
    ('empiricalFormula', [{'C': 3.0, 'H': 1.0}]),
    ('empiricalFormula', ['C 40.0%, H 6.7%, O 53.3%', {'unit': '%'}]),
    ('empiricalFormula', [{'C': 1.2, 'H': 0.2, 'O': 1.6}, {'unit': 'g', 'tolerance': 0.02}]),
    ('empiricalFormula', [{'C': 1.0, 'H': 0.1259}, {'tolerance': 0.05, 'max_multiplier': 2}]),
    ('empiricalFormula', [{'C': 1.0, 'H': 0.1259}, {'tolerance': 0.05, 'max_multiplier': 1}]),
    ('empiricalFormula', [{'C': 40.0, 'H': 6.7, 'O': 53.3}, {'unit': 'mol', 'tolerance': 0.05}]),
    ('empiricalFormula', [[['C', 40.0, '%'], ['H', 6.7, '%'], ['O', 53.3, '%']]]),
    ('molecularFormula', ['CH2O', 180.16, {'tolerance_percent': 2.0}]),
    ('molecularFormula', ['CH2O', '180.16']),
    ('molecularFormula', ['CH3', 60.14]),
    ('molecularFormula', ['C4H10', 58.12]),
    ('molecularFormula', ['C2H4O2', 60.052]),
    ('molecularFormula', ['CuSO4', 159.602]),
    ('molecularFormula', ['H2SO4', 98.072]),
    ('molecularFormula', ['CH2O', 180.16]),
    ('molecularFormula', ['CH2O', 179.0, {'allow_approximate': True}]),
    ('molecularFormula', ['C6H6', 78.114]),
    ('molecularFormula', ['P4', 123.895]),
    ('molecularFormula', [{'C': 52.14, 'H': 13.13, 'O': 34.73}, 46.069]),
    ('molecularFormula', [[['C', 52.14, '%'], ['H', 13.13, '%'], ['O', 34.73, '%']], 46.069]),
    ('combustionAnalysis', [{'sample': 0.2500, 'co2': 0.3664, 'h2o': 0.1500}]),
    ('combustionAnalysis', [{'sample': 0.2500, 'co2': 0.3664, 'h2o': 0.1500, 'molar_mass': 60.05}]),
    ('combustionAnalysis', [{'sample': 0.2000, 'co2': 0.2931, 'h2o': 0.1200, 'molar_mass': 180.16}]),
    ('combustionAnalysis', [{'sample': 0.1000, 'co2': 0.2743, 'h2o': 0.2246, 'o2': 0.3000}]),
    ('combustionAnalysis', [{'sample': 0.1000, 'co2': 0.1463, 'h2o': 0.0599, 'o2': 0.1000}]),
    ('combustionAnalysis', ['CO2 = 0.1463 g, H2O = 0.0599 g, sample = 0.1000 g']),
    ('combustionAnalysis', ['sample 100.0 mg; CO2 146.3 mg; H2O 59.9 mg']),
    ('combustionEquation', ['C3H8']),
    ('combustionEquation', ['C4H10']),
    ('combustionEquation', ['C2H6O']),
    ('combustionEquation', ['C6H12O6']),
    ('hydrateFormula', [{'anhydrous': 'Na2CO3', 'water_percent': 62.96}]),
    ('hydrateFormula', [{'anhydrous': 'CoCl2', 'water_percent': 45.44}]),
    ('hydrateFormula', [{'anhydrous': 'FeSO4', 'water_percent': 45.35}]),
    ('hydrateFormula', [{'anhydrous': 'CuSO4', 'anhydrous_mass': 0.8, 'water_mass': 0.45}]),
    ('hydrateFormula', [{'anhydrous': 'CuSO4', 'water_percent': 50.0}]),
    ('hydrateFormula', [{'anhydrous': 'CaSO4', 'water_percent': 6.2}]),
    ('hydrateWaterPercent', ['Al2(SO4)3·18H2O']),
    ('hydrateWaterPercent', ['Cu(NO3)2·3H2O']),
    ('hydrateWaterPercent', ['KAl(SO4)2·12H2O']),
    ('formatFormula', [{'C': 1, 'H': 2, 'O': 1}, {'order': 'preserve'}]),
    ('formatFormula', [{'C': 2, 'H': 6, 'O': 1}, {'order': 'empirical'}]),
    ('formatFormula', [{'Na': 1, 'Cl': 1}, {'order': 'hill'}]),
    ('formatFormulaUnicode', ['Al2(SO4)3·18H2O']),
    ('formatFormulaUnicode', ['[Fe(CN)6]^3-']),
    ('toLatex', ['Ca(OH)2']),
]


def _find_node():
    candidate = os.environ.get('NODE_BIN')
    if candidate and Path(candidate).exists():
        return candidate
    return shutil.which('node')


class ParityTests(unittest.TestCase):
    maxDiff = None

    def _assert_equivalent(self, js_value, py_value, where=''):
        if js_value is None or py_value is None:
            self.assertIs(js_value, py_value, where)
            return
        if isinstance(js_value, bool) or isinstance(py_value, bool):
            self.assertIs(js_value, py_value, where)
            return
        if isinstance(js_value, (int, float)) and isinstance(py_value, (int, float)):
            self.assertTrue(
                math.isclose(float(js_value), float(py_value), rel_tol=1e-7, abs_tol=1e-7),
                f'{where}: JS {js_value!r} != PY {py_value!r}',
            )
            return
        if isinstance(js_value, str) and isinstance(py_value, str):
            self.assertEqual(js_value, py_value, where)
            return
        if isinstance(js_value, list) and isinstance(py_value, list):
            self.assertEqual(len(js_value), len(py_value), f'{where}: length')
            for index, (a, b) in enumerate(zip(js_value, py_value)):
                self._assert_equivalent(a, b, f'{where}[{index}]')
            return
        if isinstance(js_value, dict) and isinstance(py_value, dict):
            js_keys = {k for k in js_value if k != 'input'}
            py_keys = {k for k in py_value if k != 'input'}
            self.assertEqual(js_keys, py_keys, f'{where}: keys')
            for key in sorted(js_keys):
                self._assert_equivalent(js_value[key], py_value[key], f'{where}.{key}')
            return
        self.fail(f'{where}: type mismatch JS {type(js_value).__name__} ({js_value!r}) vs PY {type(py_value).__name__} ({py_value!r})')

    def _run_js_cases(self, node, cases):
        runner = ROOT / 'tests' / 'parity_runner.mjs'
        proc = subprocess.run(
            [node, str(runner), '-'],
            input=json.dumps(cases),
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='strict',
            timeout=120,
        )
        if proc.returncode != 0:
            self.fail(f'node parity runner failed ({proc.returncode}): {proc.stderr}')
        return json.loads(proc.stdout)

    def test_js_and_python_results_match_on_fixtures(self):
        node = _find_node()
        if not node:
            self.skipTest('node executable not found; set NODE_BIN or add node to PATH')
        fixtures = json.loads((ROOT / 'tests' / 'fixtures.json').read_text(encoding='utf-8'))
        cases = fixtures['cases']
        js_results = self._run_js_cases(node, cases)
        self.assertEqual(len(js_results), len(cases))
        for index, (case, js_result) in enumerate(zip(cases, js_results)):
            label = f"{index}:{case.get('name') or case['fn']}"
            py_result = FN_MAP[case['fn']](*case['args'])
            self._assert_equivalent(js_result, py_result, label)

    def test_js_and_python_results_match_on_extra_cases(self):
        node = _find_node()
        if not node:
            self.skipTest('node executable not found; set NODE_BIN or add node to PATH')
        cases = [{'fn': fn, 'args': args} for fn, args in EXTRA_CASES]
        js_results = self._run_js_cases(node, cases)
        self.assertEqual(len(js_results), len(cases))
        for index, (case, js_result) in enumerate(zip(cases, js_results)):
            label = f"{index}:{case['fn']}{case['args']}"
            py_result = FN_MAP[case['fn']](*case['args'])
            self._assert_equivalent(js_result, py_result, label)

    def test_atomic_tables_match_between_js_and_python(self):
        node = _find_node()
        if not node:
            self.skipTest('node executable not found; set NODE_BIN or add node to PATH')
        module_url = (ROOT / 'app' / 'js' / 'core' / 'empirical.js').as_uri()
        script = (
            f"import * as E from '{module_url}';"
            "process.stdout.write(JSON.stringify({weights:E.ATOMIC_WEIGHTS,names:E.ELEMENT_NAMES,radioactive:E.RADIOACTIVE_ELEMENTS,source:E.DATA_SOURCE}));"
        )
        proc = subprocess.run([node, '--input-type=module', '-e', script], capture_output=True, text=True, encoding='utf-8', errors='strict', timeout=60)
        if proc.returncode != 0:
            self.fail(f'node metadata runner failed ({proc.returncode}): {proc.stderr}')
        data = json.loads(proc.stdout)
        self.assertEqual(set(data['weights'].keys()), set(E.ATOMIC_WEIGHTS.keys()))
        for symbol, weight in E.ATOMIC_WEIGHTS.items():
            self.assertAlmostEqual(data['weights'][symbol], weight, places=12, msg=symbol)
            self.assertEqual(data['names'][symbol], E.ELEMENT_NAMES[symbol], symbol)
        self.assertEqual(data['radioactive'], E.RADIOACTIVE_ELEMENTS)
        self.assertEqual(data['source']['url'], E.DATA_SOURCE['url'])
        self.assertEqual(data['source']['name'], E.DATA_SOURCE['name'])


if __name__ == '__main__':
    unittest.main()
