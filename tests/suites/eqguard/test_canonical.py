from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402  (sets sys.path)

from equation_editor.eqguard.canonical import (
    ast_digest, canonical_json, classify_bytes, record_digest, seal_payload,
    seal_payload_bytes, verify_payload, verify_record,
)
from equation_editor.eqguard.errors import PayloadError
from equation_editor.eqguard.limits import PayloadLimits


class CanonicalJsonTests(unittest.TestCase):
    def test_key_order_and_compact_separators(self):
        a = canonical_json({"b": 1, "a": {"z": [1, 2], "y": "é"}})
        b = canonical_json({"a": {"y": "é", "z": [1, 2]}, "b": 1})
        self.assertEqual(a, b)
        self.assertEqual(a, '{"a":{"y":"é","z":[1,2]},"b":1}'.encode("utf-8"))

    def test_integral_floats_become_integers(self):
        self.assertEqual(canonical_json({"w": 42.0, "h": 18.5}), b'{"h":18.5,"w":42}')
        self.assertEqual(canonical_json({"n": -0.0}), b'{"n":0}')

    def test_rejects_non_finite_and_unsupported(self):
        with self.assertRaises(PayloadError) as ctx:
            canonical_json({"x": float("nan")})
        self.assertEqual(ctx.exception.code, "payload.json.non_finite")
        with self.assertRaises(PayloadError):
            canonical_json({"x": {1, 2}})

    def test_seal_verify_cycle(self):
        record = helpers.sample_record()
        sealed = seal_payload(record)
        self.assertEqual(sealed["format"], "formularly-equation")
        self.assertEqual(sealed["version"], 1)
        self.assertRegex(sealed["sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(seal_payload(record)["sha256"], sealed["sha256"])
        verdict = verify_payload(seal_payload_bytes(record))
        self.assertEqual(verdict.status, "own")
        self.assertEqual(verdict.integrity, "verified")
        self.assertEqual(verdict.id, "eq_0123456789AB")
        self.assertEqual(verdict.rev, 2)
        self.assertEqual(verdict.safe_record["ast"], record["ast"])

    def test_tampering_any_field_is_detected(self):
        sealed = seal_payload(helpers.sample_record())
        for mutate in (
            lambda r: r["ast"]["children"][0].__setitem__("value", "y"),
            lambda r: r.__setitem__("rev", 3),
            lambda r: r["meta"].__setitem__("width", 21),
            lambda r: r.__setitem__("id", "eq_AAAAAAAAAAAA"),
        ):
            bad = json.loads(json.dumps(sealed))
            mutate(bad)
            verdict = verify_payload(canonical_json(bad))
            self.assertEqual(verdict.status, "tampered")
            self.assertEqual(verdict.integrity, "mismatch")
            self.assertIn("payload.digest_mismatch", verdict.reasons)
            self.assertIsNone(verdict.safe_record)

    def test_unsigned_bare_record_is_own_with_absent_integrity(self):
        verdict = verify_payload(canonical_json(helpers.sample_record()))
        self.assertEqual(verdict.status, "own")
        self.assertEqual(verdict.integrity, "absent")
        self.assertEqual(verdict.safe_record["id"], "eq_0123456789AB")

    def test_expected_digest_verifies_unsigned_record(self):
        record = helpers.sample_record()
        digest = record_digest(record)
        verdict = verify_record(record, expected_digest=digest)
        self.assertEqual(verdict.status, "own")
        self.assertEqual(verdict.integrity, "verified")
        wrong = verify_record(record, expected_digest="0" * 64)
        self.assertEqual(wrong.status, "tampered")

    def test_integrity_object_form(self):
        record = helpers.sample_record()
        digest = record_digest(record)
        record["integrity"] = {"algorithm": "sha256", "digest": digest}
        verdict = verify_record(record)
        self.assertEqual(verdict.status, "own")
        self.assertEqual(verdict.integrity, "verified")
        record["integrity"] = {"algorithm": "md5", "digest": digest}
        self.assertEqual(verify_record(record).status, "damaged")
        self.assertIn("payload.digest_algorithm", verify_record(record).reasons)

    def test_digest_format_problems(self):
        record = helpers.sample_record(sha256="not-a-digest")
        verdict = verify_record(record)
        self.assertEqual(verdict.status, "damaged")
        self.assertIn("payload.digest_invalid", verdict.reasons)
        record = helpers.sample_record(sha256="a" * 64, integrity={"algorithm": "sha256", "digest": "b" * 64})
        verdict = verify_record(record)
        self.assertEqual(verdict.status, "damaged")
        self.assertIn("payload.digest_conflict", verdict.reasons)

    def test_wrapper_envelope(self):
        inner = helpers.sample_record()
        envelope = {"format": "formularly-equation", "version": 1, "payload": inner,
                    "sha256": record_digest({"format": "formularly-equation", "version": 1,
                                             "payload": inner})}
        verdict = verify_payload(canonical_json(envelope))
        self.assertEqual(verdict.status, "own")
        self.assertEqual(verdict.id, "eq_0123456789AB")
        envelope["payload"] = dict(inner, rev=9)
        verdict = verify_payload(canonical_json(envelope))
        self.assertEqual(verdict.status, "tampered")
        self.assertIn("envelope.digest_mismatch", verdict.reasons)

    def test_ast_digest_ignores_metadata(self):
        record = helpers.sample_record()
        self.assertEqual(ast_digest(record["ast"]),
                         ast_digest({"children": record["ast"]["children"],
                                     "type": "math", "version": 1, "style": "inline"}))


class SchemaTests(unittest.TestCase):
    def test_strict_envelope_requires_core_fields(self):
        record = seal_payload(helpers.sample_record())
        for field in ("id", "rev", "kind", "ast"):
            bad = dict(record)
            bad.pop(field)
            verdict = verify_record(bad)
            # Re-seal so only the structural rule fails.
            if field != "ast":
                bad = seal_payload(bad)
            verdict = verify_record(bad)
            self.assertEqual(verdict.status, "damaged", field)
            self.assertTrue(any(r.startswith("payload.schema.") for r in verdict.reasons), field)

    def test_invalid_field_values(self):
        cases = [
            ({"id": "bad id with spaces"}, "payload.schema.id"),
            ({"id": "x" * 300}, "payload.schema.id"),
            ({"id": "eq_1\n"}, "payload.schema.id"),
            ({"rev": -1}, "payload.schema.rev"),
            ({"rev": True}, "payload.schema.rev"),
            ({"rev": 2 ** 40}, "payload.schema.rev"),
            ({"kind": "float"}, "payload.schema.kind"),
            ({"ast": {"type": "text", "children": []}}, "payload.schema.ast_type"),
            ({"ast": {"type": "math", "children": {}}}, "payload.schema.ast_children"),
            ({"ast": []}, "payload.schema.ast"),
            ({"meta": "no"}, "payload.schema.meta"),
            ({"meta": {"width": -1}}, "payload.schema.size"),
            ({"meta": {"height": float("inf")}}, "payload.schema.size"),
            ({"source": 5}, "payload.schema.source"),
            ({"ommlSha256": "xyz"}, "payload.schema.hash"),
            ({"format": "other-format"}, "payload.format_unknown"),
        ]
        for change, code in cases:
            record = helpers.sample_record(**change)
            verdict = verify_record(record)
            self.assertEqual(verdict.status, "damaged", change)
            self.assertIn(code, verdict.reasons, change)

    def test_valid_uuid_style_id(self):
        record = helpers.sample_record(id="123e4567-e89b-12d3-a456-426614174000")
        self.assertEqual(verify_record(record).status, "own")

    def test_oversized_and_deep_json_are_damaged(self):
        lim = PayloadLimits(max_bytes=64, max_depth=8, max_nodes=50)
        big = helpers.sample_record()
        verdict = classify_bytes(canonical_json(big), limits=lim)
        self.assertEqual(verdict.status, "damaged")
        self.assertIn("payload.too_large", verdict.reasons)
        deep = "[" * 20 + "1" + "]" * 20
        verdict = classify_bytes(deep, limits=PayloadLimits(max_depth=8))
        self.assertEqual(verdict.status, "damaged")
        self.assertIn("payload.too_deep", verdict.reasons)

    def test_json_limit_limits(self):
        lim = PayloadLimits(max_bytes=10_000, max_depth=64, max_nodes=10_000,
                            max_string_length=20, max_key_length=8,
                            max_keys_per_object=4, max_array_items=5, max_number_digits=6)
        cases = [
            ('{"' + "k" * 12 + '": 1}', "payload.key_too_long"),
            ('{"a": 1, "b": 2, "c": 3, "d": 4, "e": 5}', "payload.too_many_keys"),
            ('{"s": "' + "x" * 30 + '"}', "payload.string_too_long"),
            ('{"a": [1,2,3,4,5,6]}', "payload.too_many_items"),
            ('{"a": 1234567}', "payload.number_too_large"),
            ('{"a": 1e400}', "payload.number_too_large"),
            ('{"a": NaN}', "payload.json.non_finite"),
        ]
        for text, code in cases:
            verdict = classify_bytes(text, limits=lim)
            self.assertEqual(verdict.status, "damaged", text)
            self.assertIn(code, verdict.reasons, text)

    def test_duplicate_keys_and_invalid_json(self):
        verdict = classify_bytes('{"ast": {"type": "math"}, "ast": {"type": "math"}}')
        self.assertEqual(verdict.status, "damaged")
        self.assertIn("payload.json.duplicate_key", verdict.reasons)
        self.assertIn("payload.json.invalid", classify_bytes('{"ast": ').reasons)

    def test_utf8_bom_and_bad_encoding(self):
        raw = b"\xef\xbb\xbf" + canonical_json(helpers.sample_record())
        self.assertEqual(verify_payload(raw).status, "own")
        self.assertIn("payload.encoding", verify_payload(b"\xff\xfe\x00bad").reasons)

    def test_foreign_formats_are_classified(self):
        omml = b"<m:oMath xmlns:m='http://schemas.openxmlformats.org/officeDocument/2006/math'><m:r/></m:oMath>"
        verdict = verify_payload(omml)
        self.assertEqual(verdict.status, "foreign")
        self.assertIn("payload.foreign.omml", verdict.reasons)
        cfb = helpers.OLE_MAGIC + "Equation.DSMT4".encode("utf-16le")
        verdict = verify_payload(cfb)
        self.assertEqual(verdict.status, "foreign")
        self.assertIn("payload.foreign.mtef", verdict.reasons)
        self.assertEqual(verify_payload(b"{\\rtf1\\ansi}").reasons, ("payload.foreign.rtf",))
        self.assertEqual(verify_payload(b"<html><body>x</body></html>").reasons,
                         ("payload.foreign.html",))
        self.assertEqual(verify_payload(b"PK\x03\x04rest").reasons, ("payload.foreign.zip",))
        self.assertEqual(verify_payload('{"format": "other", "data": 1}').status, "foreign")
        self.assertEqual(verify_payload("[1, 2, 3]").status, "unknown")


class PicturePayloadCompatibilityTests(unittest.TestCase):
    def test_canonical_number_format_matches_browser_serialiser(self):
        from equation_editor.eqguard.canonical import canonical_json
        self.assertEqual(canonical_json({"a": 1e-5}), b'{"a":0.00001}')
        self.assertEqual(canonical_json({"a": 0.0001}), b'{"a":0.0001}')
        self.assertEqual(canonical_json({"a": 1e20}), b'{"a":100000000000000000000}')
        self.assertEqual(canonical_json({"a": 1e-13}), b'{"a":0}')
        self.assertEqual(canonical_json({"a": -0.0}), b'{"a":0}')
        self.assertEqual(canonical_json({"a": 1.23456789012345}), b'{"a":1.234567890123}')

    def test_picture_schema_payload_verifies(self):
        payload = helpers.sample_record(
            schema="formularly.equation.picture/1",
            version=1, format="formularly-equation",
            latex=None, created="", updated="",
            semantic_hash="", format_hash="",
            anchor={}, assets={}, extra={},
            metadata={"title": "Quadratic", "alt": "x equals one", "lang": "en"},
            render={"width_pt": 20.0, "height_pt": 10.0, "depth_pt": 3.0,
                    "baseline_from_top_pt": 7.0, "baseline_record_16ths": 48,
                    "position_halfpoints": -6, "width_twips": 400, "height_twips": 200,
                    "width_emu": 254000, "height_emu": 127000, "dpi": 600,
                    "px_width": 167, "px_height": 83, "font_size_pt": 12.0,
                    "width_em": 1.6667, "height_em": 0.8333, "depth_em": 0.25,
                    "color": "#000000", "font": "STIXGeneral",
                    "engine": "formularly-eqrender", "engine_version": "1",
                    "padding_em": 0.0},
            pdf_extra="ignored")
        payload["ast_sha256"] = ast_digest(payload["ast"])
        sealed = seal_payload(payload)
        verdict = verify_payload(canonical_json(sealed))
        self.assertEqual(verdict.status, "own", verdict.reasons)
        self.assertEqual(verdict.integrity, "verified")
        bad = json.loads(json.dumps(sealed))
        bad["ast_sha256"] = "0" * 64
        verdict = verify_payload(canonical_json(bad))
        self.assertEqual(verdict.status, "tampered")
        self.assertIn("payload.ast_hash_mismatch", verdict.reasons)

    def test_utf16_omml_is_foreign(self):
        text = "<m:oMath xmlns:m='http://schemas.openxmlformats.org/officeDocument/2006/math'><m:r/></m:oMath>"
        for raw in (b"\xff\xfe" + text.encode("utf-16le"), b"\xfe\xff" + text.encode("utf-16be")):
            verdict = verify_payload(raw)
            self.assertEqual(verdict.status, "foreign")
            self.assertIn("payload.foreign.omml", verdict.reasons)


def editor_payload_d1():
    """A payload using the editor's canonical JSON and ``hashes`` object."""
    from equation_editor.eqguard.canonical import ast_digest_short, payload_hash_short
    payload = {
        "format": "formularly-equation", "version": 1,
        "id": "eq_01HQZ8XK7M4R", "rev": 1, "kind": "inline", "source": "editor",
        "created": "2026-03-14T09:26:53Z", "updated": "2026-03-14T09:26:53Z",
        "ast": helpers.sample_ast("x"), "latex": "x", "style": {},
        "numbering": None, "metadata": {"title": "x", "alt": "x"},
        "render": {"width_pt": 12.5, "height_pt": 7.25, "depth_pt": 2.125},
        "hashes": {},
    }
    payload["hashes"] = {"ast": ast_digest_short(payload["ast"]),
                         "semantic": "0" * 64, "format": "0" * 64}
    payload["hashes"]["payload"] = payload_hash_short(payload)
    return payload


class EditorPayloadCompatibilityTests(unittest.TestCase):
    def test_editor_canonical_payload_verifies(self):
        from equation_editor.eqguard.canonical import canonical_json_short, payload_hash_short
        payload = editor_payload_d1()
        self.assertEqual(payload_hash_short(payload), payload["hashes"]["payload"])
        verdict = verify_payload(canonical_json_short(payload))
        self.assertEqual(verdict.status, "own", verdict.reasons)
        self.assertEqual(verdict.integrity, "verified")
        self.assertEqual(verdict.digest, payload["hashes"]["payload"])
        self.assertEqual(verdict.stored_digest, payload["hashes"]["payload"])
        self.assertEqual(verdict.id, "eq_01HQZ8XK7M4R")

    def test_editor_payload_tamper_is_detected(self):
        from equation_editor.eqguard.canonical import canonical_json_short
        payload = editor_payload_d1()
        bad = json.loads(json.dumps(payload))
        bad["ast"]["children"][0]["value"] = "y"
        verdict = verify_payload(canonical_json_short(bad))
        self.assertEqual(verdict.status, "tampered")
        self.assertEqual(verdict.integrity, "mismatch")
        self.assertIn("payload.digest_mismatch", verdict.reasons)
        self.assertIn("payload.ast_hash_mismatch", verdict.reasons)
        bad = json.loads(json.dumps(payload))
        bad["hashes"]["payload"] = "0" * 64
        verdict = verify_payload(canonical_json_short(bad))
        self.assertEqual(verdict.status, "tampered")

    def test_editor_short_numbers(self):
        from equation_editor.eqguard.canonical import canonical_json_short
        self.assertEqual(canonical_json_short({"a": 1e-5}), b'{"a":1e-5}')
        self.assertEqual(canonical_json_short({"a": 1e20}), b'{"a":100000000000000000000}')
        self.assertEqual(canonical_json_short({"a": 0.1}), b'{"a":0.1}')
        self.assertEqual(canonical_json_short({"a": 1.5}), b'{"a":1.5}')
        self.assertEqual(canonical_json_short({"a": -0.0}), b'{"a":0}')


if __name__ == "__main__":
    unittest.main()
