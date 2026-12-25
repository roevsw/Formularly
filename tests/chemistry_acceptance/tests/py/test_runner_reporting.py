"""Tests for the runner's Node.js summary parsing.

``node --test`` prints TAP totals (``# tests 12``) when asked for the tap
reporter and spec totals (``ℹ tests 12``) with Node 22's default reporter.
The runner must read both forms, with CRLF line endings, and must say so
instead of reporting empty numbers when neither form is present.
"""
import importlib.util
import sys
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PACK / 'src'))

SPEC = importlib.util.spec_from_file_location('chem_acceptance_runner', PACK / 'scripts' / 'run_acceptance.py')
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)

TAP = """TAP version 13
# Subtest: oracle
ok 1 - oracle
# tests 211
# suites 0
# pass 132
# fail 0
# cancelled 0
# skipped 79
# todo 0
# duration_ms 1201.5
"""

SPEC_OUTPUT = """ℹ tests 211
ℹ suites 0
ℹ pass 132
ℹ fail 0
ℹ cancelled 0
ℹ skipped 79
ℹ todo 0
ℹ duration_ms 1201.5
"""


class NodeSummaryTests(unittest.TestCase):
    def test_tap_totals(self):
        self.assertEqual(
            runner.parse_node_summary(TAP),
            {'tests': 211, 'passed': 132, 'failed': 0, 'skipped': 79},
        )

    def test_spec_totals(self):
        self.assertEqual(
            runner.parse_node_summary(SPEC_OUTPUT),
            {'tests': 211, 'passed': 132, 'failed': 0, 'skipped': 79},
        )

    def test_crlf_line_endings(self):
        self.assertEqual(
            runner.parse_node_summary(TAP.replace('\n', '\r\n')),
            {'tests': 211, 'passed': 132, 'failed': 0, 'skipped': 79},
        )

    def test_unreadable_output_reports_reason(self):
        summary = runner.parse_node_summary('something went wrong\n')
        self.assertIsNone(summary['tests'])
        self.assertIsNone(summary['passed'])
        self.assertIn('parse_error', summary)

    def test_node_suite_requests_tap_reporter(self):
        seen = {}

        class Proc:
            returncode = 0
            stdout = TAP
            stderr = ''

        def fake_run(cmd, env, timeout=600):
            seen['cmd'] = cmd
            return Proc()

        original = runner.run_command
        runner.run_command = fake_run
        try:
            result = runner.run_node_suite('/usr/bin/node', {})
        finally:
            runner.run_command = original
        self.assertIn('--test-reporter=tap', seen['cmd'])
        self.assertEqual(result['tests'], 211)
        self.assertEqual(result['passed'], 132)
        self.assertEqual(result['skipped'], 79)
        self.assertTrue(result['ok'])


if __name__ == '__main__':
    unittest.main()
