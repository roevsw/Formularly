import json
import os
import sys
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PACK / 'src'))
import adapters  # noqa: E402

DATA = json.loads((PACK / 'acceptance' / 'cases.json').read_text(encoding='utf-8'))
PY_CASES = adapters.cases_for_language(DATA['cases'], 'py')


class MockEngineAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._old = os.environ.get('FORMULARLY_CHEM_PY')
        os.environ['FORMULARLY_CHEM_PY'] = str(PACK / 'tests' / 'fixtures' / 'mock_engine.py')
        adapters._reset_cache()

    @classmethod
    def tearDownClass(cls):
        if cls._old is None:
            os.environ.pop('FORMULARLY_CHEM_PY', None)
        else:
            os.environ['FORMULARLY_CHEM_PY'] = cls._old
        adapters._reset_cache()

    def test_mock_engine_satisfies_every_python_conformance_case(self):
        results = [adapters.run_case(c) for c in PY_CASES]
        bad = [r for r in results if r['status'] not in ('pass', 'xpass')]
        self.assertEqual(bad, [], json.dumps(bad[:5], indent=2))
        self.assertGreaterEqual(len(results), 160)
        strict_pass = [r for r in results if r['status'] == 'pass']
        self.assertGreaterEqual(len(strict_pass), 140)

    def test_wrong_expectation_fails(self):
        base = next(c for c in PY_CASES if c['id'] == 'core.molar-mass.H2O')
        wrong = dict(base, id='probe.wrong', expect={'value': 99.999, 'formatted': '99.999 g/mol'})
        result = adapters.run_case(wrong)
        self.assertEqual(result['status'], 'fail')
        self.assertIn('99.999', result['detail'])

    def test_unknown_capability_is_pending(self):
        result = adapters.run_case({'id': 'probe.unknown', 'capability': 'doesNotExist', 'input': {}, 'expect': {}})
        self.assertEqual(result['status'], 'pending')
        self.assertIn('no adapter', result['detail'])

    def test_known_fault_flag(self):
        base = next(c for c in PY_CASES if c['id'] == 'core.molar-mass.H2O')
        xfail_def = dict(base, id='probe.xfail', knownFault=True, expect={'value': 99.999})
        self.assertEqual(adapters.run_case(xfail_def)['status'], 'xfail')
        xpass_def = dict(base, id='probe.xpass', knownFault=True)
        self.assertEqual(adapters.run_case(xpass_def)['status'], 'xpass')
        lang_def = dict(base, id='probe.lang', knownFaultLanguages=['py'], expect={'value': 99.999})
        self.assertEqual(adapters.run_case(lang_def)['status'], 'xfail')
        other_def = dict(base, id='probe.other', knownFaultLanguages=['js'], expect={'value': 99.999})
        self.assertEqual(adapters.run_case(other_def)['status'], 'fail')


if __name__ == '__main__':
    unittest.main()
