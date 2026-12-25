"""Optional parity check between the Python and JavaScript UnicodeMath codecs.

The JavaScript module ships in ``app/js/core/unicodemath.js`` with its Node
test under ``tests/js/unicodemath.test.mjs``.  When Node is available and the
module has been installed in the project, this test runs that suite.  It is
skipped in standalone checkouts where only the Python modules are present.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
JS_MODULE = ROOT / 'app' / 'js' / 'core' / 'unicodemath.js'
JS_TEST = ROOT / 'tests' / 'js' / 'unicodemath.test.mjs'


class JsParityTests(unittest.TestCase):
    @unittest.skipUnless(JS_MODULE.exists() and JS_TEST.exists(), 'JavaScript module not installed in this tree')
    def test_node_suite(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('Node.js is not installed')
        proc = subprocess.run([node, '--test', str(JS_TEST)], cwd=str(ROOT),
                              capture_output=True, text=True, encoding='utf-8', errors='replace')
        self.assertEqual(proc.returncode, 0, msg=(proc.stdout or '') + (proc.stderr or ''))

    @unittest.skipUnless(shutil.which('node') and JS_MODULE.exists(), 'JavaScript module or Node not available')
    def test_python_matches_javascript(self):
        import json
        import unicodemath as U
        script = (
            "import { parseUnicodeMath, toUnicodeMath } from %s;\n"
            "const inputs = %s;\n"
            "const out = inputs.map(s => toUnicodeMath(parseUnicodeMath(s)));\n"
            "process.stdout.write(JSON.stringify(out));\n"
        )
        samples = ['a/(b+c)', 'x_1^2+y', '√(3&x)', '∑_(k=1)^n k^2',
                   r'\pmatrix(a&b@c&d)', r'\hat(x)+\\vec(v)', '"a"="b"']
        script = script % (json.dumps(JS_MODULE.as_uri()), json.dumps(samples))
        proc = subprocess.run([shutil.which('node'), '--input-type=module', '-e', script],
                              capture_output=True, text=True, encoding='utf-8', errors='replace')
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        js_out = json.loads(proc.stdout)
        py_out = [U.to_unicodemath(U.from_unicodemath(s)) for s in samples]
        self.assertEqual(js_out, py_out)


if __name__ == '__main__':
    unittest.main()
