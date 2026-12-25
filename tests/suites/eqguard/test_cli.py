from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

from equation_editor.eqguard.canonical import canonical_json, seal_payload


def run_cli(*args: str, stdin_bytes: bytes | None = None):
    env = os.environ.copy()
    env["PYTHONPATH"] = str(helpers.MODULE_DIR) + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-m", "equation_editor.eqguard", *args],
        cwd=str(helpers.MODULE_DIR), env=env,
        input=stdin_bytes.decode("utf-8") if stdin_bytes is not None else None,
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )


class CliTests(unittest.TestCase):
    def clean_package(self) -> bytes:
        record = helpers.sample_record()
        png = helpers.build_png(text_chunks=[
            ("Formularly", canonical_json(seal_payload(record)).decode("utf-8"), "iTXt+")])
        return helpers.make_docx(
            body='<w:p><w:sdt><w:sdtPr><w:tag w:val="eqe:v1:eq_0123456789AB"/></w:sdtPr></w:sdt></w:p>',
            extra_parts={"customXml/item1.xml": helpers.customxml_equations_xml([record]),
                         "word/media/image1.png": png},
        )

    def blocked_package(self) -> bytes:
        sealed = seal_payload(helpers.sample_record())
        sealed["rev"] = 99
        png = helpers.build_png(text_chunks=[
            ("Formularly", canonical_json(sealed).decode("utf-8"), "tEXt")])
        return helpers.make_docx(extra_parts={"word/media/image1.png": png})

    def test_scan_clean_writes_utf8_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "clean équation.docx"
            pkg.write_bytes(self.clean_package())
            report_path = Path(tmp) / "report.json"
            res = run_cli("scan", str(pkg), "--json", str(report_path))
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("ok", res.stdout)
            self.assertIn("own=2", res.stdout)
            data = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertTrue(data["ok"])
            self.assertEqual(data["name"], "clean équation.docx")
            self.assertEqual(data["counts"]["own"], 2)

    def test_scan_blocked_with_quarantine(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "bad.docx"
            pkg.write_bytes(self.blocked_package())
            qdir = Path(tmp) / "q"
            res = run_cli("scan", str(pkg), "--quarantine", str(qdir))
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            self.assertIn("payload.tampered", res.stdout)
            manifest = [json.loads(line) for line in
                        (qdir / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(manifest), 1)
            self.assertIn("payload.digest_mismatch", manifest[0]["reasons"])

    def test_scan_limits_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "clean.docx"
            pkg.write_bytes(self.clean_package())
            res = run_cli("scan", str(pkg), "--max-entries", "2")
            self.assertEqual(res.returncode, 2)
            self.assertIn("zip.too_many_entries", res.stdout)

    def test_scan_missing_file(self):
        res = run_cli("scan", "does-not-exist-12345.docx")
        self.assertEqual(res.returncode, 1)
        self.assertIn("no such file", res.stderr)

    def test_payload_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "good.json"
            good.write_bytes(canonical_json(seal_payload(helpers.sample_record())))
            res = run_cli("payload", str(good))
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("own", res.stdout)
            self.assertIn("verified", res.stdout)
            bad = Path(tmp) / "bad.json"
            sealed = seal_payload(helpers.sample_record())
            sealed["kind"] = "display"
            bad.write_bytes(canonical_json(sealed))
            res = run_cli("payload", str(bad), "--json")
            self.assertEqual(res.returncode, 2)
            data = json.loads(res.stdout)
            self.assertEqual(data["status"], "tampered")
            self.assertEqual(data["reasons"], ["payload.digest_mismatch"])
            res = run_cli("payload", "-", stdin_bytes=good.read_bytes())
            self.assertEqual(res.returncode, 0)
            digest = json.loads(run_cli("payload", str(good), "--json").stdout)["digest"]
            res = run_cli("payload", str(good), "--digest", "0" * 64)
            self.assertEqual(res.returncode, 2)
            res = run_cli("payload", str(good), "--digest", digest)
            self.assertEqual(res.returncode, 0)

    def test_extract_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "clean.docx"
            pkg.write_bytes(self.clean_package())
            dest = Path(tmp) / "out"
            res = run_cli("extract", str(pkg), "word/media/image1.png", str(dest))
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            extracted = Path(res.stdout.strip())
            self.assertTrue(extracted.is_file())
            self.assertTrue(extracted.read_bytes().startswith(b"\x89PNG"))
            res = run_cli("extract", str(pkg), "../evil.txt", str(dest))
            self.assertEqual(res.returncode, 2)
            self.assertIn("zip.unsafe_path", res.stderr)
            res = run_cli("extract", str(pkg), "word/missing.xml", str(dest))
            self.assertEqual(res.returncode, 2)
            self.assertIn("extract.missing_part", res.stderr)

    def test_check_svg_and_inspect_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            good_svg = Path(tmp) / "good.svg"
            good_svg.write_text('<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0"/></svg>',
                                encoding="utf-8")
            res = run_cli("check-svg", str(good_svg))
            self.assertEqual(res.returncode, 0)
            bad_svg = Path(tmp) / "bad.svg"
            bad_svg.write_text('<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>',
                               encoding="utf-8")
            res = run_cli("check-svg", str(bad_svg))
            self.assertEqual(res.returncode, 2)
            self.assertIn("svg.forbidden_element", res.stdout)
            png = Path(tmp) / "pic.png"
            png.write_bytes(helpers.build_png(width=4, height=3))
            res = run_cli("inspect-png", str(png))
            self.assertEqual(res.returncode, 0, res.stderr)
            info = json.loads(res.stdout)
            self.assertEqual((info["width"], info["height"]), (4, 3))
            png.write_bytes(b"broken")
            res = run_cli("inspect-png", str(png))
            self.assertEqual(res.returncode, 2)
            self.assertIn("png.signature", res.stderr)


if __name__ == "__main__":
    unittest.main()
