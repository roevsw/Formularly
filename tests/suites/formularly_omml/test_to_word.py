"""Own object picture -> native Word equation conversion tests."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import REPO, ROOT, legacy_example, template_path

from equation_editor.formularly_omml.astmodel import ast_equivalent
from equation_editor.formularly_omml.convert import convert_document
from equation_editor.formularly_omml.legacy import scan_legacy
from equation_editor.formularly_omml.omml_emit import validate_omml
from equation_editor.formularly_omml.opc import Package
from equation_editor.formularly_omml.store import parse_store, collect_own_objects
from equation_editor.formularly_omml.to_word import convert_own_document_to_omml


class TestConvertToWord(unittest.TestCase):
    def test_docx_full_cycle(self):
        p = legacy_example("equation-samples.docx")
        if p is None:
            self.skipTest("example unavailable")
        conv = convert_document(str(p))
        before_records = parse_store(Package(conv["data"]))["records"]
        back = convert_own_document_to_omml(conv["data"])
        self.assertEqual(back["converted"], 5)
        self.assertEqual(back["warnings"], [])
        pkg = Package(back["data"])
        doc = pkg.read("word/document.xml").decode("utf-8")
        self.assertNotIn("w:drawing", doc)
        self.assertNotIn("Formularly Equation", doc)
        self.assertEqual(doc.count("<m:oMath>"), 5)
        # Inline/display placement is restored.
        eqs = scan_legacy(pkg)
        self.assertEqual([e.kind for e in eqs], ["inline", "display", "display", "display", "display"])
        self.assertEqual({e.eq_id for e in eqs}, set(before_records))
        for eq in eqs:
            ok, diff = ast_equivalent(eq.ast, before_records[eq.eq_id]["ast"])
            self.assertTrue(ok, f"{eq.eq_id}: {diff}")
            self.assertTrue(validate_omml(eq.omml_xml)["ok"])
            self.assertTrue((eq.record.get("extra") or {}).get("plainWordEquation"))
        # The picture media and relationships are gone.
        self.assertFalse(any("formularly_" in n for n in pkg.names()))
        # Reopening must leave the deliberately converted Word equations alone.
        again = convert_document(back["data"])
        self.assertTrue(again["ok"])
        self.assertEqual(again["converted"], 0)
        self.assertEqual(again["preserved_word_equations"], 5)
        self.assertEqual(len(again["remaining_omml"]), 5)
        # Converting the same equation back still works from the customXml record.
        self.assertEqual(collect_own_objects(pkg)[0].id in before_records, True)

    def test_docx_inline_picture_becomes_inline_math(self):
        p = legacy_example("quadratic-formula.docx")
        if p is None:
            self.skipTest("example unavailable")
        conv = convert_document(str(p))
        back = convert_own_document_to_omml(conv["data"])
        self.assertEqual(back["converted"], 1)
        pkg = Package(back["data"])
        doc = pkg.read("word/document.xml").decode("utf-8")
        self.assertIn("<m:oMath", doc)
        self.assertNotIn("<m:oMathPara", doc)
        eq = scan_legacy(pkg)[0]
        self.assertEqual(eq.kind, "inline")
        self.assertEqual(eq.eq_id, "eq_58TZT64EJSJ5")
        self.assertIn("SEQ Equation", doc)
        self.assertIn("meqnum_58TZT64EJSJ5", doc)

    def test_pptx_full_cycle_keeps_number(self):
        p = legacy_example("equation-samples.pptx")
        if p is None:
            self.skipTest("example unavailable")
        conv = convert_document(str(p))
        before_records = parse_store(Package(conv["data"]))["records"]
        back = convert_own_document_to_omml(conv["data"])
        self.assertEqual(back["converted"], 3)
        pkg = Package(back["data"])
        slide = pkg.read("ppt/slides/slide1.xml").decode("utf-8")
        self.assertNotIn("<p:pic>", slide)
        self.assertNotIn("Formularly Equation", slide)
        self.assertEqual(slide.count("<a14:m>"), 3)
        self.assertIn("(1)", slide)
        eqs = scan_legacy(pkg)
        self.assertEqual(len(eqs), 3)
        for eq in eqs:
            self.assertTrue(ast_equivalent(eq.ast, before_records[eq.eq_id]["ast"])[0])
            self.assertTrue(validate_omml(eq.omml_xml)["ok"])
        self.assertFalse(any("formularly_" in n for n in pkg.names()))
        again = convert_document(back["data"])
        self.assertTrue(again["ok"])
        self.assertEqual(again["converted"], 0)
        self.assertEqual(again["preserved_word_equations"], 3)
        try:
            import pptx  # type: ignore
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "word.pptx"
                out.write_bytes(back["data"])
                prs = pptx.Presentation(str(out))
                self.assertEqual(len(prs.slides[0].shapes), 3)
        except ImportError:
            pass

    def test_selective_conversion(self):
        p = legacy_example("equation-samples.docx")
        if p is None:
            self.skipTest("example unavailable")
        conv = convert_document(str(p))
        target = "eq_NFVEZ9KG1D22"
        back = convert_own_document_to_omml(conv["data"], eq_ids=[target])
        self.assertEqual(back["converted"], 1)
        pkg = Package(back["data"])
        eqs = scan_legacy(pkg)
        self.assertEqual(len(eqs), 1)
        self.assertEqual(eqs[0].eq_id, target)
        recs = parse_store(pkg)["records"]
        flagged = [k for k, v in recs.items() if (v.get("extra") or {}).get("plainWordEquation")]
        self.assertEqual(flagged, [target])
        # The four remaining pictures are own objects; the flagged Word equation stays.
        again = convert_document(back["data"])
        self.assertTrue(again["ok"])
        self.assertEqual(again["converted"], 0)
        self.assertEqual(again["preserved_word_equations"], 1)
        self.assertEqual(len(collect_own_objects(Package(again["data"]))), 5)

    def test_cli_convert_to_word(self):
        p = legacy_example("equation-samples.pptx")
        if p is None:
            self.skipTest("example unavailable")
        with tempfile.TemporaryDirectory() as td:
            own = Path(td) / "own.pptx"
            proc = subprocess.run(
                [sys.executable, "-m", "equation_editor.formularly_omml", "convert", str(p), "--out", str(own)],
                env={**os.environ, "PYTHONPATH": str(ROOT)},
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = Path(td) / "word.pptx"
            proc2 = subprocess.run(
                [sys.executable, "-m", "equation_editor.formularly_omml", "convert-to-word", str(own),
                 "--out", str(out), "--json"],
                env={**os.environ, "PYTHONPATH": str(ROOT)},
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                timeout=120)
            self.assertEqual(proc2.returncode, 0, proc2.stderr)
            report = json.loads(proc2.stdout)
            self.assertEqual(report["converted"], 3)
            self.assertEqual(len(scan_legacy(str(out))), 3)


if __name__ == "__main__":
    unittest.main()
