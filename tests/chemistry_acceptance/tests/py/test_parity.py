import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PACK / 'src'))
import oracle as O  # noqa: E402
from adapters import find_repo_root  # noqa: E402

FORMULAS = json.loads((PACK / 'acceptance' / 'formulas.json').read_text(encoding='utf-8'))['formulas']


def node_command():
    if os.environ.get('NODE'):
        return os.environ['NODE']
    found = shutil.which('node')
    if found:
        return found
    for candidate in (r'C:\Program Files\nodejs\node.exe', r'C:\Program Files (x86)\nodejs\node.exe'):
        if Path(candidate).is_file():
            return candidate
    return None


def compare_values(testcase, a, b, where):
    if isinstance(a, bool) or isinstance(b, bool):
        testcase.assertEqual(a, b, where)
        return
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        scale = max(1.0, abs(a), abs(b))
        testcase.assertLessEqual(abs(a - b), 1e-9 * scale, f'{where}: {a} vs {b}')
        return
    if isinstance(a, list) and isinstance(b, list):
        testcase.assertEqual(len(a), len(b), f'{where}: list length')
        for i, (x, y) in enumerate(zip(a, b)):
            compare_values(testcase, x, y, f'{where}[{i}]')
        return
    if isinstance(a, dict) and isinstance(b, dict):
        testcase.assertEqual(sorted(a.keys()), sorted(b.keys()), f'{where}: keys')
        for k in sorted(a.keys()):
            compare_values(testcase, a[k], b[k], f'{where}.{k}')
        return
    testcase.assertEqual(a, b, where)


def build_requests():
    reqs = []
    for f in FORMULAS:
        reqs.append({'op': 'parseFormula', 'formula': f})
        reqs.append({'op': 'molarMass', 'formula': f})
        reqs.append({'op': 'percentComposition', 'formula': f})
    reqs.extend([
        {'op': 'formatSig', 'value': 18.015, 'digits': 5},
        {'op': 'formatSig', 'value': 100.086, 'digits': 5},
        {'op': 'formatSig', 'value': 35.744, 'digits': 3},
        {'op': 'formatFixed', 'value': 11.1906744, 'decimals': 2},
        {'op': 'empirical', 'input': {'percent': {'C': 40.0, 'H': 6.7, 'O': 53.3}}},
        {'op': 'empirical', 'input': {'combustion': {'sampleMass': 0.1, 'co2Mass': 0.1466, 'h2oMass': 0.06}}},
        {'op': 'empirical', 'input': {'percent': {'C': 49.48, 'H': 5.19, 'N': 28.85, 'O': 16.48}}},
        {'op': 'molecular', 'empirical': 'CH2O', 'molarMass': 180.16},
        {'op': 'molecular', 'empirical': 'C4H5N2O', 'molarMass': 194.19},
        {'op': 'hydrate', 'anhydrousFormula': 'MgSO4', 'anhydrousMass': 0.48836, 'waterMass': 0.51164},
        {'op': 'stoichiometry', 'equation': '2H2 + O2 -> 2H2O', 'given': {'H2': 4.0}},
        {'op': 'stoichiometry', 'equation': '2H2 + O2 -> 2H2O', 'given': {'H2': 10.0, 'O2': 32.0}},
        {'op': 'stoichiometry', 'equation': 'CaCO3 -> CaO + CO2', 'given': {'CaCO3': 100.0}},
        {'op': 'percentYield', 'actual': 30.0, 'theoretical': 36.0},
        {'op': 'dilution', 'C1': 2.0, 'V1': 50, 'C2': 0.5},
        {'op': 'dilution', 'V1': 10, 'C2': 0.1, 'V2': 250},
        {'op': 'molarityFromMass', 'mass': 5.844, 'molarMass': 58.44, 'volumeL': 0.5},
        {'op': 'molarityFromMassPercent', 'massPercent': 98, 'density': 1.84, 'molarMass': 98.072},
        {'op': 'mixSolutions', 'solutions': [{'C': 1.0, 'V': 100.0}, {'C': 2.0, 'V': 150.0}]},
        {'op': 'idealGas', 'n': 1.0, 'T': 273.15, 'P': 1.0},
        {'op': 'idealGas', 'V': 10.0, 'n': 2.0, 'T': 300.0},
        {'op': 'idealGas', 'P': 1.0, 'V': 22.414, 'n': 1.0},
        {'op': 'molarVolume', 'T': 298.15, 'P': 1.0},
        {'op': 'combinedGasLaw', 'P1': 1, 'V1': 2, 'T1': 300, 'P2': 2, 'T2': 300},
        {'op': 'dalton', 'totalPressure': 1.0, 'moleFractions': {'N2': 0.78, 'O2': 0.21, 'Ar': 0.01}},
        {'op': 'gasDensity', 'molarMass': 44.009, 'T': 273.15, 'P': 1},
        {'op': 'molarMassFromDensity', 'density': 1.9635, 'T': 273.15, 'P': 1},
        {'op': 'graham', 'M1': 2.016, 'M2': 4.0026},
        {'op': 'vdwPressure', 'n': 1, 'V': 22.414, 'T': 273.15, 'a': 3.59, 'b': 0.0427},
        {'op': 'vdwVolume', 'n': 1, 'T': 273.15, 'P': 1, 'a': 3.59, 'b': 0.0427},
        {'op': 'convertPressure', 'value': 101325, 'unit': 'Pa'},
        {'op': 'convertPressure', 'value': 760, 'unit': 'torr'},
        {'op': 'convertVolume', 'value': 250, 'unit': 'mL'},
        {'op': 'convertTemperature', 'value': 25, 'unit': 'C'},
        {'op': 'strongAcidPH', 'C': 0.01},
        {'op': 'strongBasePH', 'C': 0.01},
        {'op': 'weakAcidPH', 'C': 0.1, 'Ka': 1.8e-5},
        {'op': 'weakBasePH', 'C': 0.1, 'Kb': 1.8e-5},
        {'op': 'bufferPH', 'acid': 0.1, 'base': 0.1, 'pKa': 4.7447},
        {'op': 'pKaFromKa', 'Ka': 1.8e-5},
        {'op': 'titrationStrong', 'Ca': 0.1, 'Va': 25, 'Cb': 0.1, 'Vb': 10},
        {'op': 'titrationStrong', 'Ca': 0.1, 'Va': 25, 'Cb': 0.1, 'Vb': 25},
        {'op': 'hess', 'products': [[1, -393.51], [2, -285.83]], 'reactants': [[1, -74.81], [2, 0]]},
        {'op': 'qCalorimetry', 'mass': 100, 'c': 4.184, 'deltaT': 10},
        {'op': 'gibbs', 'dH': 100, 'dS': 200, 'T': 298.15},
        {'op': 'equilibriumFromGibbs', 'dG': -50, 'T': 298.15},
        {'op': 'gibbsFromK', 'K': 1e5, 'T': 298.15},
        {'op': 'cellPotentialFromGibbs', 'dG': -212.3, 'n': 2},
        {'op': 'eCell', 'cathode': 'Cu2+/Cu', 'anode': 'Zn2+/Zn'},
        {'op': 'nernst', 'E0': 1.1, 'n': 2, 'Q': 10},
        {'op': 'faraday', 'current': 2, 'time': 1800, 'electrons': 2, 'molarMass': 63.546},
    ])
    return reqs


class OracleParityTests(unittest.TestCase):
    def test_javascript_oracle_agrees(self):
        node = node_command()
        if not node:
            self.skipTest('node executable not found')
        requests = build_requests()
        proc = subprocess.run(
            [node, str(PACK / 'src' / 'oracle.js'), '--batch'],
            input=json.dumps(requests), text=True, capture_output=True, check=False,
            encoding='utf-8',
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        js_results = json.loads(proc.stdout)
        self.assertEqual(len(js_results), len(requests))
        compared = 0
        for req, jr in zip(requests, js_results):
            try:
                py_value = O.run_op(req)
                py_ok = True
            except Exception as exc:  # noqa: BLE001
                py_ok = False
                py_value = str(exc)
            self.assertEqual(jr['ok'], py_ok, f"{req['op']} {req}: {jr.get('error')} / {py_value}")
            if py_ok:
                compare_values(self, py_value, jr['value'], f"{req['op']} {req}")
                compared += 1
        self.assertGreater(compared, 900)


class ProductionParityTests(unittest.TestCase):
    EQUATIONS = [
        'H2 + O2 -> H2O', 'CH4 + O2 -> CO2 + H2O', 'C3H8 + O2 -> CO2 + H2O',
        'Fe2O3 + CO -> Fe + CO2', 'KClO3 -> KCl + O2', 'N2 + H2 -> NH3',
        'Ca(OH)2 + H3PO4 -> Ca3(PO4)2 + H2O', 'MnO4- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O',
        'Cr2O7^2- + Fe2+ + H+ -> Cr3+ + Fe3+ + H2O', 'CuSO4·5H2O -> CuSO4 + H2O',
        'Na + H2O -> NaOH + H2', 'CaCO3 -> CaO + CO2', 'AgNO3 + NaCl -> AgCl + NaNO3',
        'Al2(SO4)3 + Ca(OH)2 -> Al(OH)3 + CaSO4', 'C2H5OH + O2 -> CO2 + H2O',
        'Cu + HNO3 -> Cu(NO3)2 + NO + H2O', 'NH3 + O2 -> NO + H2O',
        'H2O2 -> H2O + O2', 'Fe + CuSO4 -> FeSO4 + Cu', 'HCl + NaOH -> NaCl + H2O',
    ]

    def test_production_balancers_agree(self):
        node = node_command()
        if not node:
            self.skipTest('node executable not found')
        root = find_repo_root()
        if root is None:
            self.skipTest('application repository not found')
        script = (
            "import * as C from './app/js/core/chemistry.js';\n"
            "let buf = ''; for await (const c of process.stdin) buf += c;\n"
            "const eqs = JSON.parse(buf); const out = {};\n"
            "for (const e of eqs) { try { const r = C.balanceChemicalEquation(e);\n"
            "  out[e] = {coefs: r.coefficients, equation: r.equation, verified: r.verified};\n"
            "} catch (err) { out[e] = {error: err.message}; } }\n"
            "process.stdout.write(JSON.stringify(out));\n"
        )
        proc = subprocess.run(
            [node, '--input-type=module', '-e', script],
            input=json.dumps(self.EQUATIONS), text=True, capture_output=True, cwd=str(root),
            encoding='utf-8', check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        js_out = json.loads(proc.stdout)
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from equation_editor import chemistry as pyc  # noqa: E402
        for eq in self.EQUATIONS:
            pr = pyc.balance_equation(eq)
            jr = js_out[eq]
            self.assertTrue(pr['verified'], eq)
            self.assertTrue(jr['verified'], eq)
            self.assertEqual(pr['coefficients'], jr['coefs'], eq)
            self.assertEqual(pr['equation'], jr['equation'], eq)
            self.assertTrue(O.check_conservation(pr['equation'])['balanced'], eq)


if __name__ == '__main__':
    unittest.main()
