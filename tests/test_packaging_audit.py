"""Structural checks for generated .docx/.pptx packages and OOXML helpers."""
from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from lxml import etree

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from equation_editor import documents
from equation_editor.eqbridge.opc import Package
from equation_editor.eqbridge.render import render_png, render_svg
from equation_editor.eqbridge.docx import DocxEditor
from equation_editor.eqbridge.pptx import PptxEditor
from equation_editor.eqrender.package_check import check_package

_AUDIT = None


def audit_module():
    global _AUDIT
    if _AUDIT is None:
        spec = importlib.util.spec_from_file_location("ooxml_audit", ROOT / "scripts" / "ooxml_audit.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        _AUDIT = mod
    return _AUDIT


SAFE_LATEX = r"x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}"
SAFE_AST = {
    "version": 1, "type": "math", "style": "display",
    "children": [
        {"type": "char", "value": "x", "role": "variable"},
        {"type": "char", "value": "=", "role": "relation"},
        {"type": "template", "template": "frac", "slots": [
            [{"type": "char", "value": "1", "role": "number"}],
            [{"type": "char", "value": "2", "role": "number"}]], "props": {"variant": "bar"}},
    ],
}


class TestValidator(unittest.TestCase):
    def test_selftest_passes(self):
        self.assertEqual(audit_module().selftest(), [])

    def test_cli_selftest(self):
        import subprocess
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "ooxml_audit.py"), "--selftest"],
                              capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("ok", proc.stdout)


class TestGeneratedPackages(unittest.TestCase):
    def _write(self, td: str, name: str, data: bytes) -> Path:
        path = Path(td) / name
        path.write_bytes(data)
        return path

    def test_docx_packages_are_structurally_clean(self):
        audit = audit_module()
        with tempfile.TemporaryDirectory() as td:
            cases = [
                ("plain.docx", documents.build_docx("Plain", [{"latex": SAFE_LATEX, "ast": SAFE_AST}], {})),
                ("numbered.docx", documents.build_docx("Numbered", [{"latex": SAFE_LATEX, "ast": SAFE_AST}],
                                                       {"numbered": True})),
                ("fallback.docx", documents.build_docx("Fallback", [{"latex": SAFE_LATEX, "ast": SAFE_AST}],
                                                       {"render_fallback": True})),
            ]
            for name, res in cases:
                self.assertEqual(res["validation"]["errors"], [], name)
                path = self._write(td, name, res["bytes"])
                rep = audit.check_package(path)
                self.assertEqual([f.message for f in rep.errors], [], name)
                self.assertEqual(rep.stats.get("compatibility_mode"), "15", name)
                self.assertEqual(rep.profile, "legacy", name)
                self.assertEqual(check_package(path).errors, [], name)

    def test_docx_fallback_picture_is_referenced(self):
        audit = audit_module()
        res = documents.build_docx("Fallback", [{"latex": SAFE_LATEX}], {"render_fallback": True})
        with tempfile.TemporaryDirectory() as td:
            path = self._write(td, "fallback.docx", res["bytes"])
            rep = audit.check_package(path)
            self.assertEqual([f.message for f in rep.errors], [])
            self.assertGreaterEqual(rep.stats.get("drawings", 0), 1)
            self.assertNotIn("rel.orphan", {f.code for f in rep.findings})
            xml = Package(str(path)).root("word/document.xml")
            self.assertIn(b"mc:AlternateContent", etree.tostring(xml))
            self.assertNotIn("mc", (xml.get("{http://schemas.openxmlformats.org/markup-compatibility/2006}Ignorable") or "").split())

    def test_pptx_packages_are_structurally_clean(self):
        audit = audit_module()
        with tempfile.TemporaryDirectory() as td:
            cases = [
                ("native.pptx", documents.build_pptx("Native", [{"latex": SAFE_LATEX, "ast": SAFE_AST}],
                                                     {"numbered": True})),
                ("fallback.pptx", documents.build_pptx("Fallback", [{"latex": SAFE_LATEX, "ast": SAFE_AST}],
                                                       {"render_fallback": True, "numbered": True})),
                ("picture.pptx", documents.build_pptx("Picture", [{"latex": SAFE_LATEX, "ast": SAFE_AST}],
                                                      {"render_fallback": True, "picture_shape": True})),
            ]
            for name, res in cases:
                self.assertEqual(res["validation"]["errors"], [], name)
                path = self._write(td, name, res["bytes"])
                rep = audit.check_package(path)
                self.assertEqual([f.message for f in rep.errors], [], name)
                self.assertEqual([f.message for f in rep.warnings], [], name)
                self.assertEqual(check_package(path).errors, [], name)
            fallback_xml = etree.tostring(
                Package(str(Path(td) / "fallback.pptx")).root("ppt/slides/slide1.xml"), encoding="unicode")
            self.assertIn("mc:AlternateContent", fallback_xml)
            self.assertIn("mc:Fallback", fallback_xml)
            self.assertIn("a:blip", fallback_xml)
            self.assertIn("a14:m", fallback_xml)

    def test_powerpoint_format_all_uses_drawingml_run_properties(self):
        audit = audit_module()
        res = documents.build_pptx("Deck", [{"latex": SAFE_LATEX, "ast": SAFE_AST}], {"numbered": True})
        with tempfile.TemporaryDirectory() as td:
            path = self._write(td, "deck.pptx", res["bytes"])
            kind, ed = documents.open_document(str(path))
            report = ed.format_all(size_pt=20, color="#112233", bold=True)
            self.assertGreaterEqual(report["runs"], 1)
            data = ed.save()
            path.write_bytes(data)
            slide = Package(str(path)).root("ppt/slides/slide1.xml")
            xml = etree.tostring(slide, encoding="unicode")
            self.assertNotIn("<w:rPr", xml)
            self.assertIn('sz="2000"', xml)
            self.assertIn('val="112233"', xml)
            self.assertIn('<m:sty m:val="bi"/>', xml)
            rep = audit.check_package(path)
            self.assertEqual([f.message for f in rep.errors], [])
            self.assertEqual([f.message for f in rep.warnings], [])

    def test_eqrender_embed_modes_validate(self):
        audit = audit_module()
        from equation_editor.eqrender.embed import DocxEquationEmbedder, PptxEquationEmbedder
        from equation_editor.eqbridge.latex_simple import latex_to_omml
        omml = etree.tostring(latex_to_omml(SAFE_LATEX, display=True), encoding="unicode")
        blank_docx = ROOT / "equation_editor" / "eqbridge" / "templates" / "blank.docx"
        blank_pptx = ROOT / "equation_editor" / "eqbridge" / "templates" / "blank.pptx"
        with tempfile.TemporaryDirectory() as td:
            for mode in ("native", "native_fallback", "picture"):
                dpath = self._write(td, f"base-{mode}.docx", blank_docx.read_bytes())
                ed = DocxEquationEmbedder(dpath)
                ed.add_equation_paragraph(omml, display=True, mode=mode)
                out = Path(td) / f"embed-{mode}.docx"
                ed.save(out)
                rep = audit.check_package(out)
                self.assertEqual([f.message for f in rep.errors], [], f"docx {mode}")
                self.assertEqual(check_package(out).errors, [], f"docx {mode}")
                ppath = self._write(td, f"base-{mode}.pptx", blank_pptx.read_bytes())
                ped = PptxEquationEmbedder(ppath)
                ped.add_equation_shape(omml, x_emu=914400, y_emu=914400, display=True, mode=mode)
                pout = Path(td) / f"embed-{mode}.pptx"
                ped.save(pout)
                rep = audit.check_package(pout)
                self.assertEqual([f.message for f in rep.errors], [], f"pptx {mode}")
                self.assertEqual(check_package(pout).errors, [], f"pptx {mode}")


class TestTemplateAndRendering(unittest.TestCase):
    def test_blank_template_compatibility_mode(self):
        import zipfile
        with zipfile.ZipFile(ROOT / "equation_editor" / "eqbridge" / "templates" / "blank.docx") as z:
            xml = z.read("word/settings.xml").decode("utf-8")
        self.assertRegex(xml, r'name="compatibilityMode"[^>]*w:val="15"')

    def test_svg_fallback_is_accessible_and_deterministic(self):
        first = render_svg(SAFE_LATEX, fontsize=12)
        second = render_svg(SAFE_LATEX, fontsize=12)
        self.assertEqual(first.data, second.data)
        self.assertGreater(first.width_emu, 0)
        text = first.data.decode("utf-8")
        self.assertIn("<title", text)
        self.assertIn("<desc", text)
        self.assertIn("viewBox", text)
        self.assertIn('xml:lang="en"', text)
        root = etree.fromstring(first.data)
        self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")

    def test_placeholder_fallbacks_are_valid_images(self):
        from equation_editor.eqbridge.render import _placeholder_svg
        ph = _placeholder_svg(r"\frac{1}{2}", 12)
        root = etree.fromstring(ph.data)
        self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")
        self.assertIsNotNone(root.find("{http://www.w3.org/2000/svg}title"))
        self.assertIsNotNone(root.find("{http://www.w3.org/2000/svg}desc"))
        self.assertGreater(ph.width_emu, 0)
        png = render_png(SAFE_LATEX, fontsize=12)
        self.assertTrue(png.data.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreater(png.width_emu, 0)


class TestReconcile(unittest.TestCase):
    def _docx_bytes(self) -> bytes:
        return documents.build_docx("Reconcile", [{"latex": r"x = \frac{1}{2}"}], {})["bytes"]

    def test_word_formatting_rewrite_stays_clean(self):
        W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "rewrite.docx"
            path.write_bytes(self._docx_bytes())
            kind, ed = documents.open_document(str(path))
            root = ed.pkg.root("word/document.xml")
            for mr in root.iter("{%s}r" % M):
                mr.append(etree.Element("{%s}rPr" % W))
            for frac in root.iter("{%s}f" % M):
                ctrl = etree.SubElement(frac, "{%s}ctrlPr" % M)
                ctrl.append(etree.Element("{%s}rPr" % W))
            root.set("{%s}rsidR" % W, "00ABCDEF")
            ed.pkg.set_root("word/document.xml", root)
            path.write_bytes(ed.pkg.save())
            kind, ed2 = documents.open_document(str(path))
            report = ed2.reconcile()
            self.assertEqual(report["clean"], [ed2.list_equations()[0].eq_id])
            self.assertEqual(report["external_edit"], [])

    def test_external_edit_updates_stored_copy(self):
        M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "edit.docx"
            path.write_bytes(self._docx_bytes())
            kind, ed = documents.open_document(str(path))
            root = ed.pkg.root("word/document.xml")
            changed = False
            for t in root.iter("{%s}t" % M):
                if t.text == "x":
                    t.text = "y"
                    changed = True
                    break
            self.assertTrue(changed)
            ed.pkg.set_root("word/document.xml", root)
            path.write_bytes(ed.pkg.save())
            kind, ed2 = documents.open_document(str(path))
            report = ed2.reconcile()
            self.assertEqual(len(report["external_edit"]), 1)
            rec = ed2.store.get(ed2.list_equations()[0].eq_id)
            self.assertIsNotNone(rec)
            self.assertIn("y", rec.latex)
            saved = ed2.save()
            path.write_bytes(saved)
            kind, ed3 = documents.open_document(str(path))
            again = ed3.reconcile()
            self.assertEqual(again["external_edit"], [])
            self.assertEqual(len(again["clean"]), 1)


class TestOwnEquationPictures(unittest.TestCase):
    AST = {
        "version": 1, "type": "math", "style": "display",
        "children": [
            {"type": "char", "value": "x", "role": "variable"},
            {"type": "char", "value": "=", "role": "relation"},
            {"type": "template", "template": "frac", "slots": [
                [{"type": "char", "value": "1", "role": "number"}],
                [{"type": "char", "value": "2", "role": "number"}]], "props": {"variant": "bar"}},
        ],
    }

    def _picture(self):
        from equation_editor.eqpic import render_picture
        return render_picture(ast=self.AST, id="eq_OWN00000001", kind="display", font_size_pt=12, rev=1)

    def _build(self, td: str, kind: str, *, tamper_id: bool = False) -> Path:
        audit = audit_module()
        pic = self._picture()
        if kind == "docx":
            entries = audit._minimal_docx(own=True)
            entries["word/media/eq.svg"] = pic.svg
            entries["word/media/eq.png"] = pic.png
        else:
            entries = audit._minimal_pptx(own=True)
            entries["ppt/media/eq.svg"] = pic.svg
            entries["ppt/media/eq.png"] = pic.png
        out = {}
        for key, data in entries.items():
            if key.endswith((".xml", ".rels")):
                text = data.decode("utf-8")
                text = text.replace("eq_TEST00000001", "eq_OWN00000001")
                text = text.replace("406400", str(pic.width_emu)).replace("203200", str(pic.height_emu))
                if tamper_id and (key.startswith("word/document") or key.startswith("ppt/slides/slide")
                                  or key.startswith("ppt/tags/")):
                    text = text.replace("eq_OWN00000001", "eq_OTHER0000001")
                if key == "customXml/item1.xml":
                    text = text.replace('"ast":{}',
                                        '"ast":' + json.dumps(self.AST, separators=(",", ":")))
                    # replace the empty/legacy AST CDATA block with the payload AST
                    import re
                    text = re.sub(r"<meq:ast><!\[CDATA\[.*?\]\]></meq:ast>",
                                  "<meq:ast><![CDATA[" + json.dumps(self.AST, separators=(",", ":")) + "]]></meq:ast>",
                                  text, flags=re.S)
                data = text.encode("utf-8")
            out[key] = data
        path = Path(td) / f"own-{kind}.{kind}"
        path.write_bytes(audit._zip_bytes(out))
        return path

    def test_own_package_passes_audit_and_reconciles(self):
        from equation_editor.eqpic.extract import reconcile_package
        audit = audit_module()
        with tempfile.TemporaryDirectory() as td:
            for kind in ("docx", "pptx"):
                path = self._build(td, kind)
                rep = audit.check_package(path, profile="own")
                self.assertEqual([f.message for f in rep.errors], [], kind)
                self.assertEqual([f.message for f in rep.warnings], [], kind)
                self.assertEqual(rep.stats.get("own_payload_anchors"), 1, kind)
                report = reconcile_package(str(path))
                self.assertTrue(report.ok, kind)
                self.assertEqual(report.summary().get("in_sync"), 1, kind)

    def test_anchor_payload_id_mismatch_is_reported(self):
        audit = audit_module()
        with tempfile.TemporaryDirectory() as td:
            path = self._build(td, "docx", tamper_id=True)
            rep = audit.check_package(path, profile="own")
            self.assertIn("own.payload-id", {f.code for f in rep.findings})

    def test_corrupt_picture_payload_is_reported(self):
        audit = audit_module()
        with tempfile.TemporaryDirectory() as td:
            path = self._build(td, "pptx")
            entries = {name: zipfile.ZipFile(path).read(name) for name in zipfile.ZipFile(path).namelist()}
            entries["ppt/media/eq.svg"] = entries["ppt/media/eq.svg"].replace(
                b"formularly.equation.picture/1", b"formularly.equation.picture/9")
            bad = Path(td) / "bad.pptx"
            bad.write_bytes(audit._zip_bytes(entries))
            rep = audit.check_package(bad, profile="own")
            self.assertIn("own.picture-payload", {f.code for f in rep.findings})


if __name__ == "__main__":
    unittest.main()
