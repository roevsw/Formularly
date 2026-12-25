"""Command-line interface tests."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402


def run_cli(*args, stdin_text=None):
    return subprocess.run(
        [sys.executable, '-m', support.MODULE, *args],
        cwd=str(support.ROOT),
        input=stdin_text,
        capture_output=True,
        text=True,
        encoding='utf-8',
        check=False,
    )


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name, value):
        path = self.tmp / name
        path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
        return str(path)

    def test_hash_and_validate(self):
        path = self.write('eq.json', support.math_doc(support.ch('x', 'variable')))
        res = run_cli('hash', path)
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(res.stdout)
        self.assertEqual(len(payload['canonical_hash']), 64)
        self.assertEqual(len(payload['semantic_hash']), 64)

        res = run_cli('validate', path)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)['ok'])

    def test_validate_failure_exit_code(self):
        path = self.write('bad.json', {'type': 'math', 'children': [{'type': 'nope'}]})
        res = run_cli('validate', path)
        self.assertEqual(res.returncode, 1)
        self.assertFalse(json.loads(res.stdout)['ok'])

    def test_equal_ignores_colour(self):
        first = self.write('a.json', support.math_doc(support.ch('x', 'variable')))
        second = self.write('b.json', support.math_doc(support.ch('x', 'variable', color='red')))
        res = run_cli('equal', first, second)
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(res.stdout)
        self.assertTrue(payload['equal'])
        self.assertFalse(payload['canonical_equal'])

        different = self.write('c.json', support.math_doc(support.ch('y', 'variable')))
        res = run_cli('equal', first, different)
        self.assertEqual(res.returncode, 1)

    def test_diff_reports_changes(self):
        before = self.write('a.json', support.math_doc(support.ch('x', 'variable')))
        after = self.write('b.json', support.math_doc(support.ch('y', 'variable')))
        res = run_cli('diff', before, after)
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(res.stdout)
        self.assertFalse(payload['equal'])
        self.assertEqual(payload['changes'][0]['path'], '/children/0/value')

    def test_merge_clean_and_conflict_exit_codes(self):
        base = support.math_doc(support.ch('x', 'variable'), support.ch('+', 'operator'),
                                support.ch('1', 'number'))
        ours = support.math_doc(support.ch('x', 'variable'), support.ch('+', 'operator'),
                                support.ch('2', 'number'))
        theirs = support.math_doc(support.ch('y', 'variable'), support.ch('+', 'operator'),
                                  support.ch('1', 'number'))
        res = run_cli('merge', self.write('base.json', base), self.write('ours.json', ours),
                      self.write('theirs.json', theirs))
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(res.stdout)
        self.assertTrue(payload['ok'])
        values = [c.get('value') for c in payload['ast']['children']]
        self.assertEqual(values, ['y', '+', '2'])

        conflict_ours = self.write('ca.json', support.math_doc(support.ch('a', 'variable')))
        conflict_theirs = self.write('cb.json', support.math_doc(support.ch('b', 'variable')))
        res = run_cli('merge', self.write('cx.json', support.math_doc(support.ch('x', 'variable'))),
                      conflict_ours, conflict_theirs, '--policy', 'theirs')
        self.assertEqual(res.returncode, 1)
        payload = json.loads(res.stdout)
        self.assertEqual(payload['conflicts'][0]['path'], '/children/0/value')
        self.assertEqual(payload['ast']['children'][0]['value'], 'b')

    def test_eqe_wrapper_and_stdin(self):
        wrapper = {'format': 'equation-editor', 'version': 1, 'ast': support.math_doc(support.ch('x', 'variable'))}
        path = self.write('eq.eqe', wrapper)
        res = run_cli('hash', path)
        self.assertEqual(res.returncode, 0, res.stderr)
        res_stdin = run_cli('hash', '-', stdin_text=json.dumps(wrapper, ensure_ascii=False))
        self.assertEqual(res_stdin.returncode, 0, res_stdin.stderr)
        self.assertEqual(json.loads(res.stdout), json.loads(res_stdin.stdout))


if __name__ == '__main__':
    unittest.main()
