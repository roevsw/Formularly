from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

from equation_editor.eqguard.canonical import canonical_json, record_digest, seal_payload
from equation_editor.eqguard.errors import ArchiveError, XMLSecurityError


class EqbridgeIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = helpers.find_repo_root()
        if cls.root is None:
            raise unittest.SkipTest("equation_editor.eqbridge is not available")
        try:
            import lxml  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("lxml is not available")
        if str(cls.root) not in sys.path:
            sys.path.insert(0, str(cls.root))
        from equation_editor.eqbridge import guard as eqbridge_guard
        cls.guard = eqbridge_guard
        cls.guard.install(repo_root=cls.root)
        from equation_editor.eqbridge.opc import Package
        cls.Package = Package

    @classmethod
    def tearDownClass(cls):
        guard = getattr(cls, "guard", None)
        if guard is not None:
            guard.uninstall()

    def test_package_loads_and_validates_under_guard(self):
        record = helpers.sample_record()
        docx = helpers.make_docx(
            extra_parts={"customXml/item1.xml": helpers.customxml_equations_xml([record])},
            rels=[("rId1", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml",
                   "../customXml/item1.xml", None)])
        pkg = self.Package()
        pkg.load_bytes(docx)
        self.assertIn("word/document.xml", pkg.names())
        result = pkg.validate()
        self.assertEqual(result["errors"], [])
        self.assertTrue(hasattr(pkg, "guard_stats"))

    def test_package_load_rejects_zip_bomb_and_traversal(self):
        bomb = helpers.make_package({"word/document.xml": b"\x00" * (2 * 1024 * 1024)})
        from equation_editor.eqguard.limits import ArchiveLimits, IntakeLimits
        self.guard.install(limits=IntakeLimits(archive=ArchiveLimits(
            max_compression_ratio=50, ratio_check_min_bytes=1024)), repo_root=self.root)
        try:
            with self.assertRaises(ArchiveError) as ctx:
                self.Package().load_bytes(bomb)
            self.assertEqual(ctx.exception.code, "zip.compression_ratio")
        finally:
            self.guard.install(repo_root=self.root)
        bad = helpers.make_package({"../evil.txt": b"x"})
        with self.assertRaises(ArchiveError) as ctx:
            self.Package().load_bytes(bad)
        self.assertEqual(ctx.exception.code, "zip.unsafe_path")

    def test_parse_xml_gate_refuses_doctype(self):
        from equation_editor.eqbridge import xmlutil
        from equation_editor.eqbridge.opc import Package
        with self.assertRaises(XMLSecurityError) as ctx:
            xmlutil.parse_xml(b'<!DOCTYPE x [<!ENTITY a "b">]><x>&a;</x>')
        self.assertEqual(ctx.exception.code, "xml.doctype")
        pkg = self.Package()
        pkg.load_bytes(helpers.make_package({
            "[Content_Types].xml": helpers.content_types_xml(),
            "word/document.xml": b'<!DOCTYPE x><x/>',
        }))
        with self.assertRaises(XMLSecurityError) as ctx:
            pkg.root("word/document.xml")
        self.assertEqual(ctx.exception.code, "xml.doctype")
        root = xmlutil.parse_xml(b'<w:document xmlns:w="urn:w"/>')
        self.assertTrue(root.tag.endswith("document"))

    def test_read_customxml_equations_reports_verdicts(self):
        record = helpers.sample_record()
        good = helpers.make_docx(extra_parts={
            "customXml/item1.xml": helpers.customxml_equations_xml(
                [record], sha256_for={record["id"]: record_digest(record)}, include_sha=True)})
        pkg = self.Package()
        pkg.load_bytes(good)
        out = self.guard.read_customxml_equations(pkg)
        self.assertIn(record["id"], out["records"])
        self.assertEqual(out["verdicts"][0]["status"], "own")
        self.assertEqual(out["problems"], [])
        tampered = dict(record, rev=5)
        bad = helpers.make_docx(extra_parts={
            "customXml/item1.xml": helpers.customxml_equations_xml(
                [tampered], sha256_for={record["id"]: record_digest(record)}, include_sha=True)})
        pkg2 = self.Package()
        pkg2.load_bytes(bad)
        out2 = self.guard.read_customxml_equations(pkg2)
        self.assertEqual(out2["records"], {})
        self.assertEqual(out2["verdicts"][0]["status"], "tampered")

    def test_safe_extract_part_from_eqbridge_package(self):
        docx = helpers.make_docx(extra_parts={
            "word/media/image1.png": helpers.build_png(text_chunks=[
                ("Formularly", canonical_json(seal_payload(helpers.sample_record())).decode("utf-8"), "iTXt")])})
        pkg = self.Package()
        pkg.load_bytes(docx)
        with tempfile.TemporaryDirectory() as tmp:
            dest = self.guard.safe_extract_part(pkg, "word/media/image1.png", tmp)
            self.assertTrue(dest.is_file())
            self.assertTrue(dest.read_bytes().startswith(b"\x89PNG"))
            with self.assertRaises(Exception) as ctx:
                self.guard.safe_extract_part(pkg, "../escape", tmp)
            self.assertEqual(getattr(ctx.exception, "code", None), "zip.unsafe_path")

    def test_customxml_json_loader_is_guarded(self):
        from equation_editor.eqbridge import customxml
        self.assertEqual(customxml._loads('{"a": 1}'), {"a": 1})
        self.assertEqual(customxml._loads('{"a": NaN}'), {})
        self.assertEqual(customxml._loads('{"a": 1, "a": 2}'), {})

    def test_payload_helper_and_uninstall_restore(self):
        sealed = seal_payload(helpers.sample_record())
        verdict = self.guard.guarded_payload(canonical_json(sealed))
        self.assertEqual(verdict.status, "own")
        self.assertTrue(verdict.integrity == "verified")
        from equation_editor.eqbridge import opc
        patched = opc.Package.load_bytes
        self.guard.uninstall()
        try:
            self.assertNotEqual(opc.Package.load_bytes, patched)
            pkg = self.Package()
            pkg.load_bytes(helpers.make_docx())
            self.assertIn("word/document.xml", pkg.names())
        finally:
            self.guard.install(repo_root=self.root)


if __name__ == "__main__":
    unittest.main()
