from __future__ import annotations

import io
import json
import struct
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

from equation_editor.eqguard.canonical import canonical_json, record_digest, seal_payload
from equation_editor.eqguard.limits import ArchiveLimits, IntakeLimits, PngLimits
from equation_editor.eqguard.quarantine import QuarantineSink
from equation_editor.eqguard.scan import decode_customxml_records, scan_bytes, scan_file, scan_package


def sealed_png(record, kind="iTXt+"):
    sealed = canonical_json(seal_payload(record)).decode("utf-8")
    return helpers.build_png(text_chunks=[("Formularly", sealed, kind)])


class CleanPackageTests(unittest.TestCase):
    def test_docx_with_customxml_png_and_anchor(self):
        record = helpers.sample_record()
        custom = helpers.customxml_equations_xml([record],
                                                 sha256_for={record["id"]: record_digest(record)},
                                                 include_sha=True)
        png = sealed_png(record)
        docx = helpers.make_docx(
            body=('<w:p><w:r><w:t>Inline </w:t></w:r>'
                  '<w:sdt><w:sdtPr><w:tag w:val="eqe:v1:eq_0123456789AB"/></w:sdtPr></w:sdt>'
                  '<w:r><w:t> end</w:t></w:r></w:p>'),
            extra_parts={"customXml/item1.xml": custom, "word/media/image1.png": png},
            rels=[("rId1", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml",
                   "../customXml/item1.xml", None),
                  ("rId2", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
                   "media/image1.png", None),
                  ("rId3", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
                   "https://example.org/x", "External")],
        )
        report = scan_package(docx, name="clean.docx")
        self.assertTrue(report.ok, [f.to_dict() for f in report.errors()])
        self.assertEqual(report.counts()["own"], 2)
        self.assertEqual(report.anchors, ["eq_0123456789AB"])
        kinds = {(c.media_kind, c.status, c.integrity if hasattr(c, "integrity") else None)
                 for c in report.candidates}
        self.assertEqual({(c.media_kind, c.status) for c in report.candidates},
                         {("customXml", "own"), ("png", "own")})
        for cand in report.candidates:
            self.assertTrue(cand.trusted)
            self.assertEqual(cand.id, "eq_0123456789AB")
            self.assertEqual(cand.rev, 2)
            self.assertEqual(cand.digest, cand.stored_digest)
        self.assertTrue(any(f.code == "opc.external_relationship" for f in report.findings))
        data = json.loads(report.to_json())
        self.assertEqual(data["name"], "clean.docx")
        self.assertEqual(data["counts"]["own"], 2)
        self.assertEqual(data["anchors"], ["eq_0123456789AB"])
        self.assertEqual(report.to_json(), report.to_json())

    def test_pptx_with_png_payload_and_anchor(self):
        record = helpers.sample_record()
        png = sealed_png(record, kind="iTXt")
        pptx = helpers.make_pptx(
            slide_inner=('<p:sp><p:nvSpPr><p:cNvPr id="2" name="Equation" '
                         'descr="eqe:v1:eq_0123456789AB"/></p:nvSpPr></p:sp>'
                         '<p:graphicFrame><p:xfrm/><a:graphic><a:graphicData>'
                         '<p:oleObj progId="Equation.DSMT4"/></a:graphicData></a:graphic>'
                         '</p:graphicFrame>'),
            extra_parts={"ppt/media/equation1.png": png},
            rels=[("rId2", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
                   "../media/equation1.png", None)],
        )
        report = scan_package(pptx, name="deck.pptx")
        self.assertTrue(report.ok, [f.to_dict() for f in report.errors()])
        self.assertEqual(report.counts()["own"], 1)
        self.assertIn("eq_0123456789AB", report.anchors)
        self.assertTrue(any(f.code == "equation.progid" and f.severity == "info"
                            for f in report.findings))

    def test_unsigned_record_is_own(self):
        record = helpers.sample_record()
        custom = helpers.customxml_equations_xml([record])
        docx = helpers.make_docx(extra_parts={"customXml/item1.xml": custom})
        report = scan_package(docx)
        self.assertTrue(report.ok)
        self.assertEqual(report.candidates[0].status, "own")
        self.assertIsNone(report.candidates[0].stored_digest)

    def test_decode_customxml_records_helper(self):
        record = helpers.sample_record()
        custom = helpers.customxml_equations_xml(
            [record], sha256_for={record["id"]: record_digest(record)}, include_sha=True)
        decoded = decode_customxml_records(custom.encode("utf-8"))
        self.assertEqual(len(decoded), 1)
        safe, verdict = decoded[0]
        self.assertEqual(verdict.status, "own")
        self.assertEqual(safe["id"], record["id"])
        self.assertEqual(safe["meta"], record["meta"])

    def test_eqe_equation_root_and_registry(self):
        record = helpers.sample_record(id="eq_ABCDEFGHIJKL", rev=3)
        ast_json = json.dumps(record["ast"])
        eqe = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<eqe:equation xmlns:eqe="urn:eqe:equation:v1:eq_ABCDEFGHIJKL" id="eq_ABCDEFGHIJKL" '
               'rev="3" schema="eqe.equation/1" host="word" display="true" origin="editor">'
               f'<eqe:ast format="eqe-json/1">{ast_json}</eqe:ast>'
               f'<eqe:ommlSha256>{"a" * 64}</eqe:ommlSha256></eqe:equation>')
        registry = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<eqe:registry xmlns:eqe="urn:eqe:registry:v1" doc="d">'
                    '<eqe:eq id="eq_ABCDEFGHIJKL" rev="3" display="true"/></eqe:registry>')
        docx = helpers.make_docx(extra_parts={
            "customXml/item1.xml": eqe, "customXml/item2.xml": registry})
        report = scan_package(docx)
        self.assertTrue(report.ok, [f.to_dict() for f in report.errors()])
        by_kind = {c.media_kind: c for c in report.candidates}
        self.assertEqual(by_kind["customXml"].status, "own")
        self.assertEqual(by_kind["customXml"].kind, "display")
        self.assertEqual(by_kind["customXml"].rev, 3)
        self.assertEqual(by_kind["registry"].status, "reference")
        self.assertIn("eq_ABCDEFGHIJKL", report.anchors)

    def test_eqe_namespace_id_mismatch_is_damaged(self):
        ast_json = json.dumps(helpers.sample_ast())
        eqe = ('<eqe:equation xmlns:eqe="urn:eqe:equation:v1:eq_OTHER" id="eq_ABCDEFGHIJKL" '
               'rev="1" schema="eqe.equation/1" display="false">'
               f'<eqe:ast>{ast_json}</eqe:ast></eqe:equation>')
        docx = helpers.make_docx(extra_parts={"customXml/item1.xml": eqe})
        report = scan_package(docx)
        self.assertFalse(report.ok)
        self.assertEqual(report.candidates[0].status, "damaged")
        self.assertIn("payload.schema.id_namespace_mismatch", report.candidates[0].reasons)

    def test_duplicate_ids_produce_warning_only_within_one_carrier_kind(self):
        record = helpers.sample_record()
        png = sealed_png(record)
        docx = helpers.make_docx(extra_parts={
            "customXml/item1.xml": helpers.customxml_equations_xml([record]),
            "word/media/image1.png": png})
        report = scan_package(docx)
        self.assertTrue(report.ok)
        self.assertFalse(any(f.code == "equation.duplicate_id" for f in report.findings))
        docx = helpers.make_docx(extra_parts={
            "customXml/item1.xml": helpers.customxml_equations_xml([record, dict(record)])})
        report = scan_package(docx)
        self.assertTrue(report.ok)
        self.assertTrue(any(f.code == "equation.duplicate_id" and f.severity == "warning"
                            for f in report.findings))


class BlockedContentTests(unittest.TestCase):
    def test_tampered_customxml_and_png_are_blocked_and_quarantined(self):
        record = helpers.sample_record()
        good_sha = record_digest(record)
        changed = dict(record, rev=7)
        custom = helpers.customxml_equations_xml([changed], sha256_for={record["id"]: good_sha},
                                                 include_sha=True)
        sealed = seal_payload(record)
        sealed["ast"]["children"][0]["value"] = "z"
        png = helpers.build_png(text_chunks=[("Formularly", canonical_json(sealed).decode("utf-8"), "iTXt")])
        docx = helpers.make_docx(extra_parts={
            "customXml/item1.xml": custom, "word/media/image1.png": png})
        with tempfile.TemporaryDirectory() as tmp:
            sink = QuarantineSink(tmp)
            report = scan_package(docx, sink=sink)
            self.assertFalse(report.ok)
            self.assertEqual(report.counts()["tampered"], 2)
            errors = [f for f in report.errors() if f.code == "payload.tampered"]
            self.assertEqual(len(errors), 2)
            self.assertEqual(sink.entries, 2)
            manifest = [json.loads(line) for line in
                        (Path(tmp) / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(manifest), 2)
            for entry in manifest:
                self.assertIn("payload.digest_mismatch", entry["reasons"])
                self.assertTrue((Path(tmp) / entry["file"]).is_file())

    def test_damaged_json_records(self):
        bad_ast = ('<?xml version="1.0" encoding="UTF-8"?>'
                   '<meq:equations xmlns:meq="urn:openmath:eq:1">'
                   '<meq:equation id="eq_0123456789AB" kind="inline" rev="1">'
                   '<meq:ast><![CDATA[{"type": "math", "children": []]]></meq:ast>'
                   '</meq:equation></meq:equations>')
        docx = helpers.make_docx(extra_parts={"customXml/item1.xml": bad_ast})
        report = scan_package(docx)
        self.assertFalse(report.ok)
        self.assertEqual(report.candidates[0].status, "damaged")
        self.assertIn("payload.json.invalid", report.candidates[0].reasons)
        bad_png = helpers.build_png(text_chunks=[("Formularly", '{"ast": ', "tEXt")])
        docx = helpers.make_docx(extra_parts={"word/media/image1.png": bad_png})
        report = scan_package(docx)
        self.assertFalse(report.ok)
        self.assertEqual(report.candidates[0].status, "damaged")

    def test_legacy_omml_and_dsmt_are_foreign(self):
        ole_dsmt = helpers.OLE_MAGIC + "Equation.DSMT4".encode("utf-16le") + b"\x00" * 32
        ole_formularly = helpers.OLE_MAGIC + "Formularly.Equation".encode("utf-16le") + b"\x00" * 32
        ole_other = helpers.OLE_MAGIC + b"Package".decode().encode("utf-16le") + b"\x00" * 32
        wmf = b"\xd7\xcd\xc6\x9a" + b"\x00" * 40
        docx = helpers.make_docx(
            body=('<w:p><m:oMath><m:r><m:t>x</m:t></m:r></m:oMath>'
                  '<m:oMathPara><m:oMath/></m:oMathPara></w:p>'),
            extra_parts={
                "word/embeddings/oleObject1.bin": ole_dsmt,
                "word/embeddings/oleObject2.bin": ole_formularly,
                "word/embeddings/oleObject3.bin": ole_other,
                "word/media/image1.wmf": wmf,
            })
        report = scan_package(docx)
        self.assertTrue(report.ok, [f.to_dict() for f in report.errors()])
        self.assertEqual(report.counts()["foreign"], 4)
        self.assertEqual(report.counts()["own-container"], 1)
        omml = [c for c in report.candidates if c.media_kind == "omml"]
        self.assertEqual(len(omml), 1)
        self.assertEqual(omml[0].count, 2)
        kinds = sorted((c.media_kind, c.status, c.reasons[0]) for c in report.candidates)
        self.assertIn(("ole", "foreign", "foreign.dsmt_ole"), kinds)
        self.assertIn(("ole", "own-container", "ole.formularly_progid"), kinds)
        self.assertIn(("ole", "foreign", "foreign.ole_object"), kinds)
        self.assertIn(("metafile", "foreign", "foreign.metafile"), kinds)

    def test_relationship_traversal_and_unsafe_external_scheme(self):
        docx = helpers.make_docx(rels=[
            ("rId1", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
             "../../../etc/passwd", None),
            ("rId2", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
             "javascript:alert(1)", "External"),
        ])
        with tempfile.TemporaryDirectory() as tmp:
            sink = QuarantineSink(tmp)
            report = scan_package(docx, sink=sink)
            self.assertFalse(report.ok)
            codes = {f.code for f in report.errors()}
            self.assertIn("rel.path_traversal", codes)
            self.assertIn("opc.external_unsafe_scheme", codes)
            self.assertGreaterEqual(sink.entries, 1)

    def test_xml_bomb_in_document_and_customxml(self):
        bomb = ('<!DOCTYPE x [<!ENTITY a "lol"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]>'
                '<w:document xmlns:w="%s"><w:body>&b;</w:body></w:document>' % helpers.W_NS)
        parts = {
            "[Content_Types].xml": helpers.content_types_xml(),
            "_rels/.rels": helpers.rels_xml(),
            "word/document.xml": bomb,
            "customXml/item1.xml": '<!DOCTYPE x><x/>',
        }
        report = scan_package(helpers.make_package(parts))
        self.assertFalse(report.ok)
        self.assertEqual(sum(1 for f in report.errors() if f.code == "xml.doctype"), 2)

    def test_unsafe_svg_blocked_and_safe_svg_payload_extracted(self):
        bad = helpers.make_docx(extra_parts={
            "word/media/equation.svg": '<svg xmlns="http://www.w3.org/2000/svg"><script>x()</script></svg>'})
        report = scan_package(bad)
        self.assertFalse(report.ok)
        self.assertIn("svg.forbidden_element", {f.code for f in report.errors()})
        sealed = canonical_json(seal_payload(helpers.sample_record())).decode("utf-8")
        good = helpers.make_docx(extra_parts={
            "word/media/equation.svg": f'<svg xmlns="http://www.w3.org/2000/svg"><metadata>{sealed}</metadata><path d="M0 0"/></svg>'})
        report = scan_package(good)
        self.assertTrue(report.ok, [f.to_dict() for f in report.errors()])
        self.assertEqual(report.candidates[0].media_kind, "svg")
        self.assertEqual(report.candidates[0].status, "own")

    def test_archive_bomb_is_rejected_and_quarantined(self):
        bomb = helpers.make_package({"word/document.xml": b"\x00" * (2 * 1024 * 1024)})
        limits = IntakeLimits(archive=ArchiveLimits(max_compression_ratio=50,
                                                    ratio_check_min_bytes=1024))
        with tempfile.TemporaryDirectory() as tmp:
            sink = QuarantineSink(tmp)
            report = scan_package(bomb, limits, name="bomb.docx", sink=sink)
            self.assertFalse(report.ok)
            self.assertEqual(report.errors()[0].code, "zip.compression_ratio")
            self.assertEqual(report.archive, {"opened": False})
            self.assertEqual(sink.entries, 1)
            manifest = json.loads((Path(tmp) / "manifest.jsonl").read_text(encoding="utf-8"))
            self.assertEqual(manifest["original"], "bomb.docx")
            self.assertEqual(manifest["reasons"], ["zip.compression_ratio"])
        report = scan_package(b"not a zip at all")
        self.assertFalse(report.ok)
        self.assertEqual(report.errors()[0].code, "zip.invalid")

    def test_png_text_bomb_is_blocked(self):
        bomb = zlib.compress(b"A" * 200000)
        raw = (b"\x89PNG\r\n\x1a\n"
               + helpers.png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
               + helpers.png_chunk(b"zTXt", b"Formularly\x00\x00" + bomb)
               + helpers.png_chunk(b"IDAT", b"")
               + helpers.png_chunk(b"IEND", b""))
        docx = helpers.make_docx(extra_parts={"word/media/image1.png": raw})
        limits = IntakeLimits(png=PngLimits(max_text_bytes=100))
        report = scan_package(docx, limits)
        self.assertFalse(report.ok)
        self.assertEqual(report.errors()[0].code, "png.text_too_large")

    def test_invalid_png_is_warning_only(self):
        docx = helpers.make_docx(extra_parts={"word/media/image1.png": b"not png"})
        report = scan_package(docx)
        self.assertTrue(report.ok)
        self.assertTrue(any(f.code == "png.signature" and f.severity == "warning"
                            for f in report.findings))


class PackageHygieneTests(unittest.TestCase):
    def test_macros_embedded_archives_and_missing_entries(self):
        parts = {
            "[Content_Types].xml": helpers.content_types_xml(overrides={"/word/document.xml": helpers.CT_DOCX_MAIN}),
            "_rels/.rels": helpers.rels_xml(),
            "word/document.xml": helpers.docx_document_xml(),
            "word/vbaProject.bin": b"macro bytes",
            "word/media/extra.zip": b"PK\x03\x04rest",
            "word/embeddings/oleObject1.bin": b"PK\x03\x04inside",
            "word/orphan.bin": b"orphan",
        }
        report = scan_package(helpers.make_package(parts))
        self.assertTrue(report.ok, [f.to_dict() for f in report.errors()])
        codes = [f.code for f in report.findings]
        self.assertIn("macro.present", codes)
        self.assertIn("media.embedded_archive", codes)
        self.assertIn("opc.missing_content_type", codes)
        archive_findings = [f for f in report.findings if f.code == "media.embedded_archive"]
        self.assertGreaterEqual(len(archive_findings), 2)

    def test_missing_relationship_target_is_warning(self):
        docx = helpers.make_docx(rels=[
            ("rId1", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
             "media/missing.png", None)])
        report = scan_package(docx)
        self.assertTrue(report.ok)
        self.assertTrue(any(f.code == "opc.missing_target" for f in report.findings))

    def test_duplicate_relationship_ids_are_error(self):
        rels = ('<?xml version="1.0" encoding="UTF-8"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="urn:x" Target="media/a.png"/>'
                '<Relationship Id="rId1" Type="urn:x" Target="media/b.png"/>'
                '</Relationships>')
        docx = helpers.make_docx(rels=[], extra_parts={
            "word/_rels/document.xml.rels": rels,
            "word/media/a.png": helpers.build_png(), "word/media/b.png": helpers.build_png()})
        report = scan_package(docx)
        self.assertFalse(report.ok)
        self.assertIn("opc.duplicate_relationship", {f.code for f in report.errors()})

    def test_scan_file_and_bytes_names(self):
        docx = helpers.make_docx()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "doc.docx"
            path.write_bytes(docx)
            report = scan_file(path)
            self.assertEqual(report.name, "doc.docx")
            self.assertTrue(report.ok)
            self.assertEqual(scan_bytes(docx, name="x").name, "x")


class LegacyAnchorAndHygieneTests(unittest.TestCase):
    def test_legacy_meq_tags_and_bookmarks_are_anchors(self):
        docx = helpers.make_docx(body=(
            '<w:p><w:sdt><w:sdtPr><w:tag w:val="meq:eq_58TZT64EJSJ5"/></w:sdtPr>'
            '<w:bookmarkStart w:id="1" w:name="meqnum_58TZT64EJSJ5"/></w:sdt></w:p>'))
        report = scan_package(docx)
        self.assertTrue(report.ok)
        self.assertEqual(report.anchors, ["eq_58TZT64EJSJ5"])

    def test_unsafe_content_type_override_is_error(self):
        ct = helpers.content_types_xml(overrides={
            "/word/document.xml": helpers.CT_DOCX_MAIN,
            "/../escape.xml": "application/xml",
        })
        parts = {
            "[Content_Types].xml": ct,
            "_rels/.rels": helpers.rels_xml(),
            "word/document.xml": helpers.docx_document_xml(),
        }
        report = scan_package(helpers.make_package(parts))
        self.assertFalse(report.ok)
        self.assertIn("opc.unsafe_override", {f.code for f in report.errors()})

    def test_finding_list_is_capped(self):
        body = "".join('<w:r><w:t>x</w:t></w:r>' for _ in range(3))
        docx = helpers.make_docx(rels=[
            ("rId%d" % i, "urn:x", "media/missing%d.png" % i, None) for i in range(5)])
        report = scan_package(docx)
        report.max_findings = 2
        report.findings.clear()
        report.add_finding("warning", "a")
        report.add_finding("warning", "b")
        report.add_finding("error", "c")
        self.assertFalse(report.ok)
        self.assertEqual(len(report.findings), 3)
        self.assertEqual(report.findings[-1].code, "report.truncated")


class QuarantineSinkTests(unittest.TestCase):
    def test_collision_gets_suffix_and_keeps_existing_file(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            raw = b"payload"
            digest = hashlib.sha256(raw).hexdigest()
            pre = Path(tmp) / f"{digest[:16]}_blob.bin"
            pre.write_bytes(b"something else")
            sink = QuarantineSink(tmp)
            rec = sink.put("blob.bin", raw, ["reason"])
            self.assertEqual(rec["file"], f"{digest[:16]}-1_blob.bin")
            self.assertEqual(pre.read_bytes(), b"something else")
            self.assertEqual((Path(tmp) / rec["file"]).read_bytes(), raw)
            again = sink.put("blob.bin", raw, ["reason"])
            self.assertTrue(again.get("deduplicated"))

    def test_entry_and_byte_limits(self):
        from equation_editor.eqguard.errors import QuarantineError
        with tempfile.TemporaryDirectory() as tmp:
            sink = QuarantineSink(tmp, max_entries=1)
            sink.put("a.bin", b"one", ["x"])
            with self.assertRaises(QuarantineError) as ctx:
                sink.put("b.bin", b"two", ["x"])
            self.assertEqual(ctx.exception.code, "quarantine.full")
        with tempfile.TemporaryDirectory() as tmp:
            sink = QuarantineSink(tmp, max_bytes=4)
            with self.assertRaises(QuarantineError) as ctx:
                sink.put("big.bin", b"12345", ["x"])
            self.assertEqual(ctx.exception.code, "quarantine.full")


class CanonicalStoreTests(unittest.TestCase):
    def _payload(self):
        import test_canonical
        return test_canonical.editor_payload_d1()

    def _store_xml(self, payload, *, rev_attr=None, hash_attr=None):
        from equation_editor.eqguard.canonical import canonical_json_short
        text = canonical_json_short(payload).decode("utf-8")
        rev = rev_attr if rev_attr is not None else payload["rev"]
        digest = hash_attr if hash_attr is not None else payload["hashes"]["payload"]
        return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<feq:equations xmlns:feq="urn:formularly:equation:1" version="1">'
                f'<feq:equation id="{payload["id"]}" rev="{rev}" kind="{payload["kind"]}" '
                f'source="{payload["source"]}" hash="{digest}">'
                f'<feq:payload><![CDATA[{text}]]></feq:payload></feq:equation></feq:equations>')

    def test_fe_q_store_record_is_own_and_verified(self):
        payload = self._payload()
        docx = helpers.make_docx(extra_parts={"customXml/item1.xml": self._store_xml(payload)})
        report = scan_package(docx)
        self.assertTrue(report.ok, [f.to_dict() for f in report.errors()])
        self.assertEqual(len(report.candidates), 1)
        cand = report.candidates[0]
        self.assertEqual(cand.status, "own")
        self.assertEqual(cand.id, payload["id"])
        self.assertEqual(cand.media_kind, "customXml")
        self.assertEqual(cand.digest, payload["hashes"]["payload"])
        self.assertEqual(cand.stored_digest, payload["hashes"]["payload"])

    def test_fe_q_store_tampered_payload_and_attributes(self):
        payload = self._payload()
        tampered = json.loads(json.dumps(payload))
        tampered["rev"] = 5
        docx = helpers.make_docx(extra_parts={
            "customXml/item1.xml": self._store_xml(tampered, rev_attr=1)})
        report = scan_package(docx)
        self.assertFalse(report.ok)
        self.assertEqual(report.candidates[0].status, "tampered")
        self.assertIn("payload.digest_mismatch", report.candidates[0].reasons)
        docx = helpers.make_docx(extra_parts={
            "customXml/item1.xml": self._store_xml(payload, rev_attr=9)})
        report = scan_package(docx)
        self.assertFalse(report.ok)
        self.assertEqual(report.candidates[0].status, "damaged")
        self.assertIn("payload.schema.attribute_mismatch", report.candidates[0].reasons)
        docx = helpers.make_docx(extra_parts={
            "customXml/item1.xml": self._store_xml(payload, hash_attr="0" * 64)})
        report = scan_package(docx)
        self.assertFalse(report.ok)
        self.assertEqual(report.candidates[0].status, "tampered")
        self.assertIn("payload.digest_mismatch", report.candidates[0].reasons)

    def test_editor_payload_in_png_with_formularly_keyword(self):
        from equation_editor.eqguard.canonical import canonical_json_short
        payload = self._payload()
        png = helpers.build_png(text_chunks=[
            ("Formularly", canonical_json_short(payload).decode("utf-8"), "iTXt")])
        docx = helpers.make_docx(extra_parts={"word/media/image1.png": png})
        report = scan_package(docx)
        self.assertTrue(report.ok, [f.to_dict() for f in report.errors()])
        self.assertEqual(report.candidates[0].status, "own")
        self.assertEqual(report.candidates[0].id, payload["id"])
        self.assertEqual(report.candidates[0].digest, payload["hashes"]["payload"])


if __name__ == "__main__":
    unittest.main()
