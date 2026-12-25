"""Command line behaviour, run through a real interpreter with UTF-8 output."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import _support as S

from equation_editor.formularly_object import canonical_json, payload_hash

ROOT = Path(__file__).resolve().parents[3]
ARTIFACTS = Path(__file__).resolve().parent / "_artifacts"


def run_cli(*args: str):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "equation_editor.formularly_object", *args],
        cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        encoding="utf-8", timeout=120,
    )


class CliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ARTIFACTS.mkdir(exist_ok=True)
        cls.payload = S.make_object(kind="inline").to_payload()
        cls.docx = ARTIFACTS / "valid.docx"
        cls.docx.write_bytes(S.build_docx(cls.payload))
        cls.pptx = ARTIFACTS / "valid.pptx"
        cls.pptx.write_bytes(S.build_pptx(S.make_object(kind="display").to_payload()))
        cls.payload_file = ARTIFACTS / "payload.json"
        cls.payload_file.write_bytes(canonical_json(cls.payload).encode("utf-8"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(ARTIFACTS, ignore_errors=True)

    def test_validate_ok(self):
        proc = run_cli("validate", str(self.docx))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("ok", proc.stdout)
        self.assertIn("1 equations", proc.stdout)
        self.assertIn("1 anchors", proc.stdout)

    def test_validate_failed_package(self):
        bad = ARTIFACTS / "bad.docx"
        parts = S.build_docx(self.payload)
        import io
        import zipfile
        with zipfile.ZipFile(io.BytesIO(parts)) as zf:
            files = {n: zf.read(n) for n in zf.namelist()}
        files["word/document.xml"] = files["word/document.xml"].replace(b'w:val="-12"', b'w:val="-9"')
        bad.write_bytes(S.zip_bytes(files))
        proc = run_cli("validate", str(bad))
        self.assertEqual(proc.returncode, 1)
        self.assertIn("FAILED", proc.stdout)
        self.assertIn("anchor.baseline_mismatch", proc.stdout)

    def test_validate_json(self):
        proc = run_cli("validate", "--json", str(self.docx))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["kind"], "docx")
        self.assertEqual(data["stats"]["equations"], 1)
        self.assertEqual(data["payloads"][0]["id"], self.payload["id"])

    def test_inspect_json_and_text(self):
        proc = run_cli("inspect", str(self.pptx), "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["kind"], "pptx")
        self.assertTrue(data["ok"])
        self.assertEqual(data["anchors"][0]["anchor"], "ppt.picture")
        proc = run_cli("inspect", str(self.docx))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("anchor  word.drawing", proc.stdout)

    def test_payload_round_trip(self):
        proc = run_cli("payload", str(self.docx))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        extracted = json.loads(proc.stdout)
        self.assertEqual(extracted, self.payload)
        out = ARTIFACTS / "payload-out.json"
        proc = run_cli("payload", str(self.docx), "--out", str(out))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out.read_bytes().decode("utf-8").strip(), canonical_json(self.payload))

    def test_check_payload_file(self):
        proc = run_cli("check-payload", str(self.payload_file))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("ok=True", proc.stdout)
        tampered = dict(self.payload)
        tampered["rev"] = 5
        tampered_file = ARTIFACTS / "tampered.json"
        tampered_file.write_bytes(json.dumps(tampered).encode("utf-8"))
        proc = run_cli("check-payload", str(tampered_file), "--json")
        self.assertEqual(proc.returncode, 1)
        data = json.loads(proc.stdout)
        self.assertFalse(data["ok"])
        self.assertIn("hash.payload_mismatch", [e["code"] for e in data["errors"]])

    def test_warnings_as_errors(self):
        import io
        import zipfile
        with zipfile.ZipFile(io.BytesIO(S.build_docx(self.payload))) as zf:
            files = {n: zf.read(n) for n in zf.namelist()}
        files["word/document.xml"] = files["word/document.xml"].replace(
            f"eqe:v1:{self.payload['id']}".encode(), f"meq:{self.payload['id']}".encode())
        legacy = ARTIFACTS / "legacy-tag.docx"
        legacy.write_bytes(S.zip_bytes(files))
        self.assertEqual(run_cli("validate", str(legacy)).returncode, 0)
        proc = run_cli("validate", str(legacy), "--warnings-as-errors")
        self.assertEqual(proc.returncode, 1)

    def test_missing_file_is_an_error(self):
        proc = run_cli("validate", str(ARTIFACTS / "does-not-exist.docx"))
        self.assertNotEqual(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()
