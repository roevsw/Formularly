"""Command line interface tests (subprocess, UTF-8 explicit)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import OMML_SIMPLE_DISPLAY, ROOT, legacy_example

from equation_editor.formularly_omml.astmodel import OwnEquationObject, create_math, char_node, template_node


def run_cli(args, cwd=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    proc = subprocess.run(
        [sys.executable, "-m", "equation_editor.formularly_omml", *args],
        cwd=str(cwd) if cwd else None,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    return proc


class TestCli(unittest.TestCase):
    def test_scan_json(self):
        p = legacy_example("equation-samples.docx")
        if p is None:
            self.skipTest("example unavailable")
        proc = run_cli(["scan", str(p), "--json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["count"], 5)
        self.assertEqual(data["format"], "docx")

    def test_scan_human_output(self):
        p = legacy_example("equation-samples.pptx")
        if p is None:
            self.skipTest("example unavailable")
        proc = run_cli(["scan", str(p)])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("legacy equation", proc.stdout)
        self.assertIn("eq_5Q207Y2DRGHS", proc.stdout)

    def test_convert_inspect_validate(self):
        p = legacy_example("equation-samples.docx")
        if p is None:
            self.skipTest("example unavailable")
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "converted.docx"
            proc = run_cli(["convert", str(p), "--out", str(out), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            self.assertTrue(report["ok"])
            self.assertEqual(report["converted"], 5)
            self.assertTrue(out.exists())
            self.assertNotIn("data", report)
            proc2 = run_cli(["validate", str(out)])
            self.assertEqual(proc2.returncode, 0, proc2.stdout + proc2.stderr)
            val = json.loads(proc2.stdout)
            self.assertTrue(val["ok"])
            self.assertEqual(val["own_objects"], 5)
            self.assertEqual(val["legacy_equations"], 0)
            proc3 = run_cli(["inspect", str(out)])
            self.assertEqual(proc3.returncode, 0, proc3.stderr)
            info = json.loads(proc3.stdout)
            self.assertEqual(len(info["own_objects"]), 5)
            self.assertEqual(info["legacy_equations"], 0)
            self.assertTrue(all(o["valid"] for o in info["own_objects"]))
            # Default output name when --out is omitted.
            copy = Path(td) / "copy.docx"
            copy.write_bytes(Path(p).read_bytes())
            proc4 = run_cli(["convert", str(copy)])
            self.assertEqual(proc4.returncode, 0, proc4.stderr)
            self.assertTrue((Path(td) / "copy.formularly.docx").exists())

    def test_from_omml_and_to_omml(self):
        with tempfile.TemporaryDirectory() as td:
            omml_path = Path(td) / "eq.xml"
            omml_path.write_text(OMML_SIMPLE_DISPLAY, encoding="utf-8")
            payload_path = Path(td) / "eq.json"
            proc = run_cli(["from-omml", str(omml_path), "--out", str(payload_path),
                            "--id", "eq_CLI000000000", "--json"])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            meta = json.loads(proc.stdout)
            self.assertEqual(meta["id"], "eq_CLI000000000")
            payload = json.loads(payload_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["format"], "formularly.equation")
            self.assertEqual(payload["id"], "eq_CLI000000000")
            self.assertEqual(payload["kind"], "display")
            self.assertTrue(payload["ast"]["children"])
            out_xml = Path(td) / "back.xml"
            proc2 = run_cli(["to-omml", str(payload_path), "--out", str(out_xml), "--json"])
            self.assertEqual(proc2.returncode, 0, proc2.stderr)
            rep = json.loads(proc2.stdout)
            self.assertTrue(rep["ok"], rep["validation"]["errors"])
            self.assertTrue(rep["round_trip_equivalent"])
            xml_text = out_xml.read_text(encoding="utf-8")
            self.assertIn("<m:oMathPara", xml_text)
            self.assertIn('xmlns:m="', xml_text)
            proc3 = run_cli(["validate", str(out_xml)])
            self.assertEqual(proc3.returncode, 0, proc3.stdout)

    def test_to_omml_from_inline_payload_argument(self):
        payload = {"id": "eq_INLINECLI001", "kind": "inline", "revision": 1,
                   "ast": create_math([char_node("x"), char_node("="),
                                       template_node("frac", [[char_node("1")], [char_node("2")]])],
                                      style="inline")}
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "inline.xml"
            proc = run_cli(["to-omml", "--payload", json.dumps(payload), "--out", str(out),
                            "--inline"])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            text = out.read_text(encoding="utf-8")
            self.assertIn("<m:oMath", text)
            self.assertNotIn("oMathPara", text)

    def test_invalid_omml_exit_code(self):
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "bad.xml"
            bad.write_text("<m:oMath><m:f><m:num/></m:f></m:oMath>", encoding="utf-8")
            proc = run_cli(["validate", str(bad)])
            self.assertEqual(proc.returncode, 1)
            result = json.loads(proc.stdout)
            self.assertFalse(result["ok"])


if __name__ == "__main__":
    unittest.main()
