import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from equation_editor.eqaccess import ast as A, cli, mathml as M
from . import ooxml_fixtures as fx

CHECKOUT = Path(__file__).resolve().parents[3]
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def run_cli(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.eqe = self.tmp / "equation.eqe"
        self.eqe.write_text(json.dumps({
            "format": "equation-editor", "version": 1,
            "ast": A.create_math([A.char("x"), A.char("="), A.frac([A.char("1")], [A.char("2")])]),
        }), encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_mathml_command(self):
        out = self.tmp / "eq.mathml"
        code, _, _ = run_cli(["mathml", str(self.eqe), "-o", str(out), "--alttext"])
        self.assertEqual(code, 0)
        text = out.read_text(encoding="utf-8")
        self.assertIn("application/x-equation-editor+json", text)
        self.assertIn('alttext="x equals 1 over 2."', text)
        code, stdout, _ = run_cli(["mathml", str(self.eqe), "--no-semantics", "--mode", "full"])
        self.assertEqual(code, 0)
        self.assertNotIn("annotation", stdout)
        self.assertIn("<mfrac>", stdout)

    def test_parse_mathml_command(self):
        out = self.tmp / "ast.json"
        code, _, _ = run_cli(["parse-mathml", str(FIXTURES / "plain.mathml"), "-o", str(out)])
        self.assertEqual(code, 0)
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["type"], "math")
        self.assertEqual(data["style"], "inline")
        self.assertEqual(A.to_plain_text(data), "(1)/(2)+x^2")
        code, stdout, _ = run_cli(["parse-mathml", str(FIXTURES / "plain.mathml"), "--inline"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout)["style"], "inline")

    def test_speak_command(self):
        code, stdout, _ = run_cli(["speak", str(self.eqe)])
        self.assertEqual(code, 0)
        self.assertEqual(stdout.strip(), "x equals 1 over 2.")
        code, stdout, _ = run_cli(["speak", str(self.eqe), "--style", "linear"])
        self.assertEqual(code, 0)
        self.assertEqual(stdout.strip(), "x = 1/2")
        code, stdout, _ = run_cli(["speak", str(self.eqe), "--no-period"])
        self.assertEqual(stdout.strip(), "x equals 1 over 2")
        tex = self.tmp / "formula.tex"
        tex.write_text(r"\frac{1}{2}+x^2", encoding="utf-8")
        code, stdout, _ = run_cli(["speak", str(tex), "--latex"])
        self.assertEqual(code, 0)
        self.assertEqual(stdout.strip(), "1 over 2 plus x squared.")
        with mock.patch("sys.stdin", io.StringIO("")):
            code, stdout, _ = run_cli(["speak", "-", "--latex"])
        # stdin empty -> empty output
        self.assertEqual(code, 0)

    def test_speak_stdin(self):
        with mock.patch("sys.stdin", io.StringIO(r"\frac{1}{2}")):
            code, stdout, _ = run_cli(["speak", "-", "--latex"])
        self.assertEqual(code, 0)
        self.assertEqual(stdout.strip(), "1 over 2.")

    def test_attrs_command(self):
        code, stdout, _ = run_cli(["attrs", str(self.eqe), "--index", "4", "--id", "eq_ABC"])
        self.assertEqual(code, 0)
        data = json.loads(stdout)
        self.assertEqual(data["ooxml"]["name"], "Formularly Equation eq_ABC")
        self.assertEqual(data["ooxml"]["descr"], "x equals 1 over 2.")
        self.assertEqual(data["svg"]["role"], "img")
        self.assertIn("<title", data["svg_markup"])
        self.assertEqual(data["html"]["role"], "math")

    def test_version_command(self):
        code, stdout, _ = run_cli(["version"])
        self.assertEqual(code, 0)
        self.assertIn("eqaccess 0.4.1.0", stdout)

    def test_audit_command(self):
        good = self.tmp / "good.docx"
        good.write_bytes(fx.make_docx(fx.drawing_run(), rels=fx.docx_rels()))
        code, stdout, _ = run_cli(["audit", str(good)])
        self.assertEqual(code, 0)
        self.assertIn("OK:", stdout)
        bad = self.tmp / "bad.docx"
        bad.write_bytes(fx.make_docx(fx.drawing_run(descr=""), rels=fx.docx_rels()))
        code, stdout, _ = run_cli(["audit", str(bad), "--json"])
        self.assertEqual(code, 1)
        payload = json.loads(stdout)
        self.assertFalse(payload[0]["ok"])
        self.assertEqual(payload[0]["findings"][0]["code"], "ooxml.missing-alt-text")

    def test_error_handling(self):
        bad = self.tmp / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        code, _, err = run_cli(["mathml", str(bad)])
        self.assertEqual(code, 2)
        self.assertIn("not a JSON equation document", err)
        code, _, err = run_cli(["mathml", str(self.tmp / "missing.json")])
        self.assertEqual(code, 2)
        self.assertIn("eqaccess:", err)

    def test_module_entry_point(self):
        env = os.environ.copy()
        env["PYTHONPATH"] = str(CHECKOUT) + os.pathsep + env.get("PYTHONPATH", "")
        proc = subprocess.run(
            [sys.executable, "-m", "equation_editor.eqaccess", "version"],
            cwd=str(CHECKOUT), env=env, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("0.4.1.0", proc.stdout)


if __name__ == "__main__":
    unittest.main()
