import json
import re
import sys
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PACK / 'src'))
from adapters import run_case  # noqa: E402
from harness import summarize  # noqa: E402

DATA = json.loads((PACK / 'acceptance' / 'cases.json').read_text(encoding='utf-8'))
CASES = [c for c in DATA['cases'] if not c.get('languages') or 'py' in c['languages']]


def make_test(defn):
    def test(self):
        result = run_case(defn)
        if result['status'] == 'pending':
            self.skipTest(f"pending: {result['detail']}")
        if result['status'] == 'fail':
            self.fail(result['detail'] or 'conformance comparison failed')
        if result['status'] == 'xfail':
            self.skipTest(f"known fault: {result['detail']}")
        # pass and xpass both satisfy the suite
        self.assertIn(result['status'], ('pass', 'xpass'), result['detail'])
    return test


class ConformanceCaseFileTests(unittest.TestCase):
    def test_case_file_is_well_formed(self):
        ids = set()
        for c in DATA['cases']:
            self.assertNotIn(c['id'], ids)
            ids.add(c['id'])
            self.assertIn('capability', c)
            self.assertIn('expect', c)
        self.assertGreaterEqual(len([c for c in DATA['cases'] if c.get('section') == 'core']), 25)

    def test_core_ids_present(self):
        ids = {c['id'] for c in DATA['cases']}
        for required in ('core.molar-mass.H2O', 'core.molar-mass.NaCl', 'core.molar-mass.CaCO3',
                         'core.percent-composition.H2O', 'core.empirical.CH2O',
                         'core.pH.HCl', 'core.pH.acetic-acid', 'core.gas.STP',
                         'core.dilution', 'core.oxidation-state.KMnO4',
                         'core.electrochemistry.ZnCu', 'core.net-ionic.AgCl',
                         'core.predict.CH4', 'core.predict.CuHCl'):
            self.assertIn(required, ids)


class PythonConformanceTests(unittest.TestCase):
    pass


for _defn in CASES:
    _name = 'test_' + re.sub(r'[^0-9a-zA-Z_]', '_', _defn['id'])
    setattr(PythonConformanceTests, _name, make_test(_defn))


if __name__ == '__main__':
    unittest.main()
