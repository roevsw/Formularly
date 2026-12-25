"""Cross-host contract vectors: identity, alt text, carriers and metadata XML.

The same vectors drive the Office.js add-in tests so the editor, the native
services and the add-ins read and write one representation.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from support import make_png, png_chunk

from equation_editor import equation_object as eo
from equation_editor.formularly_object import canonical as C
from equation_editor.formularly_object import constants as K
from equation_editor.formularly_object import containers as containers
from equation_editor.formularly_object import model as M
from equation_editor.formularly_word import payload as P

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "equation-contract.json"


def load_fixture():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


class TestIdentityVectors(unittest.TestCase):
    def test_id_vectors(self):
        fixture = load_fixture()
        for case in fixture["ids"]:
            eq_id = case["id"]
            with self.subTest(id=eq_id):
                self.assertEqual(P.is_canonical_equation_id(eq_id), case["canonical"])
                self.assertEqual(P.is_valid_equation_id(eq_id), case["accepted"])
                self.assertEqual(M.is_valid_id(eq_id), case["canonical"])
                self.assertEqual(eo.is_valid_equation_id(eq_id), case["accepted"])
                self.assertEqual(K.ID_RE.match(eq_id) is not None, case["canonical"])
                self.assertEqual(bool(P._UUID_RE.match(eq_id)), case["legacy"])

    def test_generated_ids_are_canonical(self):
        for generator in (P.new_equation_id, M.new_equation_id, eo.new_equation_id):
            value = generator()
            self.assertRegex(value, r"^eq_[0-9A-HJKMNP-TV-Z]{12}$")

    def test_python_sources_use_the_shared_alphabet(self):
        self.assertEqual(P.ID_ALPHABET, K.ID_ALPHABET)
        self.assertEqual(P.ID_ALPHABET, "0123456789ABCDEFGHJKMNPQRSTVWXYZ")

    def test_alt_text_vectors(self):
        fixture = load_fixture()
        for case in fixture["altText"]:
            with self.subTest(text=case["text"]):
                ref = P.parse_alt_text(case["text"])
                if case["id"] is None:
                    self.assertIsNone(ref)
                    continue
                self.assertIsNotNone(ref)
                self.assertEqual(ref.id, case["id"])
                self.assertEqual(ref.rev, case["rev"])
                self.assertEqual(ref.legacy, case["text"].startswith("[meq:") or "meq:" in case["text"])

    def test_canonical_json_and_hashes(self):
        fixture = load_fixture()
        payload = fixture["payload"]
        self.assertEqual(eo.canonical_json(payload), fixture["canonicalJson"])
        self.assertEqual(C.canonical_json(payload), fixture["canonicalJson"])
        self.assertEqual(eo.sha256_hex(eo.canonical_json(payload["ast"])), fixture["astSha256"])
        self.assertEqual(payload["hashes"]["payload"], fixture["payloadHash"])
        report = M.validate_payload(payload, strict=True)
        self.assertTrue(report.ok, report.codes())


class TestMetadataAndStoreVectors(unittest.TestCase):
    def setUp(self):
        self.fixture = load_fixture()
        self.payload = self.fixture["payload"]

    def test_automation_payload_roundtrips_canonical_payload(self):
        record = P.EquationPayload.from_json(self.fixture["canonicalJson"])
        self.assertEqual(record.id, self.payload["id"])
        self.assertEqual(record.rev, self.payload["rev"])
        self.assertEqual(record.latex, self.payload["latex"])
        self.assertEqual(record.display, True)
        self.assertEqual(record.language, self.payload["metadata"]["description"])
        self.assertEqual(record.to_canonical_payload(), self.payload)
        # The automation record keeps every canonical field in extra.
        for key in ("style", "render", "metadata", "hashes"):
            self.assertIn(key, record.extra)

    def test_meta_xml_vector(self):
        record = P.parse_meta_xml(self.fixture["metaXml"])
        self.assertEqual(record.id, self.payload["id"])
        self.assertEqual(record.rev, self.payload["rev"])
        self.assertEqual(record.ast, self.payload["ast"])
        self.assertEqual(record.latex, self.payload["latex"])
        self.assertEqual(record.language, self.payload["metadata"]["description"])
        self.assertEqual(record.metrics.width_pt, 96.0)
        self.assertEqual(record.metrics.position_half_points, -24)
        self.assertEqual(record.to_canonical_payload(), self.payload)

    def test_legacy_addin_meta_xml(self):
        record = P.parse_meta_xml(self.fixture["legacyMetaXml"])
        self.assertEqual(record.id, self.fixture["legacyUuid"])
        self.assertEqual(record.rev, 2)
        self.assertTrue(record.display)
        self.assertEqual(record.ast, self.payload["ast"])
        self.assertEqual(record.sha256, "a" * 64)

    def test_native_store_vector(self):
        records = P.parse_store_xml(self.fixture["nativeStoreXml"])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].id, self.payload["id"])
        self.assertEqual(records[0].to_canonical_payload(), self.payload)
        selected = P.parse_meta_xml(self.fixture["nativeStoreXml"], eq_id=self.payload["id"])
        self.assertEqual(selected.id, self.payload["id"])
        self.assertEqual(selected.to_canonical_payload(), self.payload)
        with self.assertRaises(P.PayloadError):
            P.parse_meta_xml(self.fixture["nativeStoreXml"], eq_id="eq_ZZZZZZZZZZZZ")

    def test_meta_xml_written_by_this_module_has_payload_child(self):
        record = P.EquationPayload.from_dict(self.payload)
        xml = P.build_meta_xml(record)
        self.assertIn('<eqe:payload format="formularly-equation/1">', xml)
        back = P.parse_meta_xml(xml)
        self.assertEqual(back.to_canonical_payload(), self.payload)


class TestPictureCarrierVectors(unittest.TestCase):
    def setUp(self):
        self.fixture = load_fixture()
        self.payload = self.fixture["payload"]

    def test_canonical_png_is_read_by_both_libraries(self):
        png = containers.embed_png_payload(make_png(), self.payload)
        raw = containers.extract_png_payload(png)
        self.assertEqual(raw["id"], self.payload["id"])
        record = P.extract_png_payload(png)
        self.assertIsNotNone(record)
        self.assertEqual(record.id, self.payload["id"])
        self.assertEqual(record.to_canonical_payload(), self.payload)

    def test_legacy_formularly_keyword_is_still_read(self):
        body = self.fixture["canonicalJson"].encode("utf-8")
        chunks = P.iter_png_chunks(make_png())
        blob = b"\x89PNG\r\n\x1a\n" + b"".join(
            png_chunk(k, d)
            for k, d in (
                chunks[0],
                (b"iTXt", b"Formularly\x00\x00\x00\x00\x00" + body),
                chunks[1],
                chunks[2],
            )
        )
        raw = containers.extract_png_payload(blob)
        self.assertEqual(raw["id"], self.payload["id"])
        record = P.extract_png_payload(blob)
        self.assertIsNotNone(record)
        self.assertEqual(record.to_canonical_payload(), self.payload)

    def test_embed_writes_the_canonical_keyword(self):
        record = P.EquationPayload.from_dict(self.payload)
        embedded = P.embed_png_payload(make_png(), record)
        texts = P.png_text_chunks(embedded)
        self.assertIn("formularly.equation", texts)
        self.assertNotIn("formularly", texts)
        self.assertEqual(P.extract_png_payload(embedded).id, self.payload["id"])


if __name__ == "__main__":
    unittest.main()
