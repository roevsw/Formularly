"""Tests for the command line interface."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import _support
from equation_editor.formularly_ole import __main__ as cli
from equation_editor.formularly_ole import embed
from equation_editor.formularly_ole import oleobject as oo


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.record_path = self.tmp / "record.json"
        self.record_path.write_text(json.dumps(_support.sample_record()), encoding="utf-8")
        self.preview_path = self.tmp / "preview.png"
        self.preview_path.write_bytes(_support.tiny_png())
        self.bin_path = self.tmp / "equation.bin"

    def tearDown(self):
        self._tmp.cleanup()

    def test_build_inspect_verify_extract(self):
        code, out, err = _run(["build", str(self.record_path), "--preview",
                               str(self.preview_path), "--render", "96.3,34.6,12.0",
                               "--out", str(self.bin_path)])
        self.assertEqual(code, 0, err)
        built = json.loads(out)
        self.assertEqual(built["id"], _support.sample_record()["id"])
        self.assertTrue(self.bin_path.is_file())

        code, out, err = _run(["inspect", str(self.bin_path)])
        self.assertEqual(code, 0, err)
        info = json.loads(out)
        self.assertEqual(info["id"], _support.sample_record()["id"])
        self.assertEqual(info["baseline_pt"], 12.0)
        self.assertEqual(info["progid"], oo.PROGID)

        code, out, err = _run(["verify", str(self.bin_path)])
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["ok"])

        out_json = self.tmp / "record-out.json"
        out_png = self.tmp / "preview-out.png"
        code, out, err = _run(["extract", str(self.bin_path), "--json", str(out_json),
                               "--preview", str(out_png)])
        self.assertEqual(code, 0, err)
        payload = json.loads(out_json.read_text(encoding="utf-8"))
        self.assertEqual(payload["id"], _support.sample_record()["id"])
        self.assertEqual(payload["ast"], _support.sample_record()["ast"])
        self.assertEqual(out_png.read_bytes(), _support.tiny_png())

    def test_build_accepts_bare_ast_document(self):
        document = {"format": "equation-editor", "version": 1,
                    "latex": "x^2", "ast": {"version": 1, "type": "math",
                                             "style": "display", "children": []}}
        path = self.tmp / "doc.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        code, out, err = _run(["build", str(path), "--out", str(self.bin_path)])
        self.assertEqual(code, 0, err)
        obj = oo.parse_equation_object(self.bin_path.read_bytes())
        self.assertTrue(obj.id.startswith("eq_"))
        self.assertEqual(obj.kind, "display")
        self.assertEqual(obj.payload["ast"], document["ast"])

    def test_errors_return_non_zero(self):
        bad = self.tmp / "bad.bin"
        bad.write_bytes(b"not a compound file")
        code, out, err = _run(["inspect", str(bad)])
        self.assertEqual(code, 1)
        self.assertIn("error:", err)
        code, out, err = _run(["verify", str(bad)])
        self.assertEqual(code, 1)

    def test_scan_docx_and_pptx(self):
        try:
            from equation_editor.eqbridge.opc import Package
        except Exception:  # pragma: no cover
            self.skipTest("equation_editor.eqbridge is not importable")
        package = Package()
        package.load_bytes(_support.make_minimal_docx())
        obj = oo.build_equation_object(_support.sample_record(), preview=_support.tiny_png(),
                                       render={"width_pt": 96.3, "height_pt": 34.6,
                                               "baseline_pt": 12.0})
        embed.add_embedded_equation(package, "docx", obj)
        docx_path = self.tmp / "sample.docx"
        docx_path.write_bytes(package.save())
        code, out, err = _run(["scan", str(docx_path)])
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual(len(report["objects"]), 1)
        found = report["objects"][0]
        self.assertEqual(found["id"], _support.sample_record()["id"])
        self.assertEqual(found["part"], "word/embeddings/formularlyObject1.bin")
        self.assertEqual(found["referenced_by"], "word/document.xml")
        self.assertEqual(found["preview_kind"], "png")
        code, out, err = _run(["verify", str(docx_path)])
        self.assertEqual(code, 0, err)
        verified = json.loads(out)
        self.assertTrue(verified["ok"])
        self.assertEqual(verified["objects"][0]["part"],
                         "word/embeddings/formularlyObject1.bin")


if __name__ == "__main__":
    unittest.main()
