"""Command line encode/decode/inspect/validate tests (run as a subprocess)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import ROOT, make_png, make_svg, sample_payload


def run_cli(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + existing if existing else "")
    return subprocess.run(
        [sys.executable, "-m", "equation_editor.formularly_clipboard", *args],
        cwd=str(cwd), env=env, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=120)


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.payload = sample_payload(rich=True)
        self.equation_file = self.tmp / "equation.json"
        self.equation_file.write_text(json.dumps(self.payload.to_dict(), ensure_ascii=False),
                                      encoding="utf-8")
        self.png_file = self.tmp / "picture.png"
        self.png_file.write_bytes(make_png(4, 3))
        self.svg_file = self.tmp / "picture.svg"
        self.svg_file.write_bytes(make_svg())

    def tearDown(self):
        self._tmp.cleanup()

    def _encode(self, out_name: str = "out", *extra: str) -> Path:
        out = self.tmp / out_name
        result = run_cli(
            "encode", str(self.equation_file), "--out", str(out),
            "--png", str(self.png_file), "--svg", str(self.svg_file), *extra, cwd=self.tmp)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertTrue(result.stdout.isascii())
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["id"], self.payload.id)
        return out

    def test_encode_writes_manifest_and_files(self):
        out = self._encode()
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["equation"]["id"], self.payload.id)
        self.assertEqual(manifest["equation"]["sha256"], self.payload.sha256)
        flavours = manifest["flavours"]
        for flavour in ("application/x-formularly-equation+json", "text/html", "text/rtf",
                        "image/png", "image/svg+xml", "text/plain"):
            self.assertIn(flavour, flavours)
            path = out / flavours[flavour]["file"]
            self.assertTrue(path.exists(), flavour)
            self.assertEqual(path.stat().st_size, flavours[flavour]["bytes"])
        self.assertEqual((out / "equation.formularly.json").read_bytes(), self.payload.to_json_bytes())
        self.assertTrue((out / "clipboard.html").read_text(encoding="utf-8").startswith("<!DOCTYPE html>"))

    def test_decode_directory_recovers_identical_payload(self):
        out = self._encode()
        recovered = self.tmp / "recovered.json"
        result = run_cli("decode", "--dir", str(out), "--payload-out", str(recovered), cwd=self.tmp)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["found"])
        self.assertTrue(report["lossless"])
        self.assertEqual(report["id"], self.payload.id)
        self.assertEqual(recovered.read_bytes(), self.payload.to_json_bytes())

    def test_decode_each_flavour_file(self):
        out = self._encode()
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        lossless = ["application/x-formularly-equation+json", "text/html", "text/rtf",
                    "image/png", "image/svg+xml"]
        for flavour in lossless:
            path = out / manifest["flavours"][flavour]["file"]
            result = run_cli("decode", "--flavour", "%s=%s" % (flavour, path), cwd=self.tmp)
            self.assertEqual(result.returncode, 0, flavour + " " + result.stdout)
            report = json.loads(result.stdout)
            self.assertEqual(report["id"], self.payload.id, flavour)
            self.assertTrue(report["lossless"], flavour)

    def test_decode_legacy_latex_reports_missing_payload(self):
        path = self.tmp / "eq.tex"
        path.write_text("x^2 + 1", encoding="utf-8")
        result = run_cli("decode", "--flavour", "application/x-latex=%s" % path, cwd=self.tmp)
        self.assertEqual(result.returncode, 1)
        report = json.loads(result.stdout)
        self.assertFalse(report["found"])
        self.assertEqual(report["legacy"]["kind"], "latex")

    def test_windows_system_writes_cfhtml(self):
        out = self._encode("win", "--system", "windows")
        self.assertTrue((out / "clipboard.cfhtml").read_bytes().startswith(b"Version:0.9"))
        self.assertFalse((out / "clipboard.html").read_bytes().startswith(b"Version:"))
        result = run_cli("decode", "--dir", str(out), cwd=self.tmp)
        self.assertEqual(result.returncode, 0, result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report["id"], self.payload.id)

    def test_drag_descriptor_is_written(self):
        out = self._encode("drag", "--drag", "--intent", "move",
                           "--drag-source", '{"documentId":"doc_5"}')
        self.assertTrue((out / "drag.formularly.json").exists())
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        self.assertIn("application/x-formularly-drag+json", manifest["flavours"])

    def test_inspect_containers(self):
        out = self._encode()
        png_report = run_cli("inspect", str(out / "equation.png"), cwd=self.tmp)
        self.assertEqual(png_report.returncode, 0, png_report.stdout)
        data = json.loads(png_report.stdout)
        self.assertEqual(data["id"], self.payload.id)
        self.assertEqual((data["png"]["width"], data["png"]["height"]), (4, 3))
        self.assertEqual(data["png"]["text_keywords"], ["Formularly"])

        svg_report = run_cli("inspect", str(out / "equation.svg"), cwd=self.tmp)
        self.assertEqual(svg_report.returncode, 0)
        svg_data = json.loads(svg_report.stdout)
        self.assertEqual(svg_data["id"], self.payload.id)
        self.assertEqual(svg_data["svg"]["width"], 42.5)

        rtf_report = run_cli("inspect", str(out / "clipboard.rtf"), cwd=self.tmp)
        self.assertEqual(rtf_report.returncode, 0)
        self.assertEqual(json.loads(rtf_report.stdout)["id"], self.payload.id)

        html_report = run_cli("inspect", str(out / "clipboard.html"), cwd=self.tmp)
        self.assertEqual(html_report.returncode, 0)
        self.assertEqual(json.loads(html_report.stdout)["id"], self.payload.id)

    def test_validate_command(self):
        good = run_cli("validate", str(self.equation_file), cwd=self.tmp)
        self.assertEqual(good.returncode, 0, good.stdout)
        self.assertTrue(json.loads(good.stdout)["ok"])

        bad_data = self.payload.to_dict()
        bad_data["sha256"] = "0" * 64
        bad_file = self.tmp / "bad.json"
        bad_file.write_text(json.dumps(bad_data), encoding="utf-8")
        bad = run_cli("validate", str(bad_file), cwd=self.tmp)
        self.assertEqual(bad.returncode, 1)
        report = json.loads(bad.stdout)
        self.assertFalse(report["ok"])
        self.assertTrue(any(issue["code"] == "hash_mismatch" for issue in report["issues"]))

    def test_unicode_round_trip_through_files(self):
        payload = sample_payload(rich=True)
        payload.metadata["description"] = "x \u2264 \u222b \U0001d465"
        path = self.tmp / "unicode.json"
        path.write_text(payload.to_json(), encoding="utf-8")
        out = self.tmp / "unicode_out"
        result = run_cli("encode", str(path), "--out", str(out), cwd=self.tmp)
        self.assertEqual(result.returncode, 0, result.stderr)
        recovered = self.tmp / "unicode_recovered.json"
        result = run_cli("decode", "--dir", str(out), "--payload-out", str(recovered), cwd=self.tmp)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(json.loads(recovered.read_text(encoding="utf-8"))["metadata"]["description"],
                         "x \u2264 \u222b \U0001d465")

    def test_missing_equation_file_is_reported(self):
        result = run_cli("encode", str(self.tmp / "missing.json"), "--out",
                         str(self.tmp / "oops"), cwd=self.tmp)
        self.assertEqual(result.returncode, 2)
        self.assertIn("cannot read equation", result.stderr)


if __name__ == "__main__":
    unittest.main()
