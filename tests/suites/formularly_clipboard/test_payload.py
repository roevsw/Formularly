"""Payload model: canonical JSON, hashing, validation, revisions and conversions."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import copy
import json
import unittest

from support import FIXED_CREATED, FIXED_ID, FIXED_UPDATED, sample_ast, sample_payload

from equation_editor.formularly_clipboard import (
    EquationPayload,
    PayloadError,
    b64url_decode,
    b64url_encode,
    canonical_json,
    coerce_payload,
    content_hash,
    new_equation_id,
    normalise_size,
    reconcile_identity,
)
from equation_editor.formularly_clipboard import payload as payload_mod


class PayloadCreationTests(unittest.TestCase):
    def test_create_defaults_and_kind_from_ast(self):
        inline = EquationPayload.create(sample_ast("inline"))
        display = EquationPayload.create(sample_ast("display"))
        self.assertEqual(inline.kind, "inline")
        self.assertEqual(display.kind, "display")
        self.assertEqual(inline.rev, 1)
        self.assertRegex(inline.id, r"^eq_[0-9A-HJKMNP-TV-Z]{12}$")
        self.assertEqual(len(inline.sha256), 64)
        self.assertEqual(inline.sha256, content_hash(inline.ast, inline.kind))
        self.assertTrue(inline.verify_hash())
        self.assertEqual(inline.issues(), [])

    def test_new_id_is_valid_and_unique(self):
        ids = {new_equation_id() for _ in range(50)}
        self.assertEqual(len(ids), 50)
        for value in ids:
            self.assertTrue(payload_mod.is_valid_id(value))

    def test_ast_is_deep_copied(self):
        ast = sample_ast("inline")
        payload = EquationPayload.create(ast)
        ast["children"].append({"type": "char", "value": "z"})
        self.assertEqual(len(payload.ast["children"]), len(sample_ast("inline")["children"]))

    def test_canonical_json_is_deterministic_and_sorted(self):
        one = {"b": 1, "a": [1, 2, 3], "c": {"y": True, "x": None}}
        two = {"c": {"x": None, "y": True}, "a": [1, 2, 3], "b": 1}
        text = canonical_json(one)
        self.assertEqual(text, canonical_json(two))
        self.assertEqual(text, '{"a":[1,2,3],"b":1,"c":{"x":null,"y":true}}')
        self.assertNotIn(": ", text)

    def test_integral_floats_become_integers(self):
        self.assertEqual(canonical_json({"total": 2.0, "ratio": 1.5}), '{"ratio":1.5,"total":2}')

    def test_canonical_json_keeps_unicode(self):
        text = canonical_json({"label": "\u2264 \u222b \U0001d465"})
        self.assertIn("\u2264 \u222b \U0001d465", text)
        self.assertEqual(text.encode("utf-8").decode("utf-8"), text)

    def test_canonical_json_rejects_non_finite(self):
        with self.assertRaises(ValueError):
            canonical_json({"x": float("nan")})
        with self.assertRaises(ValueError):
            canonical_json({"x": float("inf")})

    def test_unknown_fields_are_preserved(self):
        data = sample_payload().to_dict()
        data["anchor"] = {"bookmark": "meq_eq_1"}
        data["customTool"] = {"flags": [1, 2], "name": "\u03b1"}
        payload = EquationPayload.from_dict(data)
        self.assertEqual(payload.extra["anchor"], {"bookmark": "meq_eq_1"})
        again = EquationPayload.from_json(payload.to_json())
        self.assertEqual(again.to_dict()["customTool"], {"flags": [1, 2], "name": "\u03b1"})
        self.assertEqual(again.to_json(), payload.to_json())

    def test_hashes_differ_by_kind_and_content(self):
        ast = sample_ast("inline")
        self.assertNotEqual(content_hash(ast, "inline"), content_hash(ast, "display"))
        changed = sample_ast("inline")
        changed["children"][0]["value"] = "y"
        self.assertNotEqual(content_hash(ast, "inline"), content_hash(changed, "inline"))


class PayloadValidationTests(unittest.TestCase):
    def test_bad_id_and_rev_are_repaired_or_flagged(self):
        data = sample_payload().to_dict()
        data["id"] = "not a valid id!"
        data["rev"] = 0
        payload = EquationPayload.from_dict(data)
        self.assertTrue(payload_mod.is_valid_id(payload.id))
        self.assertEqual(payload.rev, 1)
        with self.assertRaises(PayloadError) as ctx:
            EquationPayload.from_dict(data, strict=True)
        codes = {issue["code"] for issue in ctx.exception.issues}
        self.assertIn("bad_id", codes)
        self.assertIn("bad_rev", codes)

    def test_bad_kind_falls_back_to_ast_style(self):
        data = sample_payload("inline").to_dict()
        data["kind"] = "floating"
        payload = EquationPayload.from_dict(data)
        self.assertEqual(payload.kind, "inline")

    def test_size_aliases_and_validation(self):
        self.assertEqual(
            normalise_size({"w": 10, "h": 20, "depth": 3}),
            {"width": 10, "height": 20, "baseline": 3, "unit": "pt"})
        self.assertIsNone(normalise_size({"width": -1, "height": 2}))
        issues = []
        normalise_size({"width": 10, "height": 12, "baseline": 20}, issues)
        self.assertEqual([i["code"] for i in issues], ["baseline_exceeds_height"])
        issues = []
        normalise_size({"width": 10, "height": 12, "unit": "px"}, issues)
        self.assertEqual([i["code"] for i in issues], ["bad_unit"])

    def test_hash_mismatch_repairs_by_default(self):
        data = sample_payload().to_dict()
        data["sha256"] = "0" * 64
        repaired = EquationPayload.from_dict(data)
        self.assertTrue(repaired.verify_hash())
        kept = EquationPayload.from_dict(data, repair_hash=False)
        self.assertEqual(kept.sha256, "0" * 64)
        self.assertTrue(any(i["code"] == "hash_mismatch" for i in kept.issues()))
        with self.assertRaises(PayloadError):
            EquationPayload.from_dict(data, strict=True)

    def test_validate_strict_raises_with_codes(self):
        payload = sample_payload()
        payload.sha256 = "f" * 64
        with self.assertRaises(PayloadError) as ctx:
            payload.validate(strict=True)
        self.assertEqual([i["code"] for i in ctx.exception.issues], ["hash_mismatch"])

    def test_missing_ast_is_rejected(self):
        with self.assertRaises(PayloadError):
            EquationPayload.from_dict({"format": "formularly-equation", "id": FIXED_ID})
        with self.assertRaises(PayloadError):
            EquationPayload.from_dict({"format": "something-else", "ast": {"type": "math"}})

    def test_metadata_type_is_checked(self):
        data = sample_payload().to_dict()
        data["metadata"] = ["not", "an", "object"]
        payload = EquationPayload.from_dict(data)
        self.assertEqual(payload.metadata, {})
        with self.assertRaises(PayloadError) as ctx:
            EquationPayload.from_dict(data, strict=True)
        self.assertIn("bad_metadata", {i["code"] for i in ctx.exception.issues})


class PayloadRevisionTests(unittest.TestCase):
    def test_with_ast_bumps_revision_and_rehashes(self):
        payload = sample_payload()
        changed = copy.deepcopy(payload.ast)
        changed["children"][0]["value"] = "y"
        revised = payload.with_ast(changed, latex="y=\\frac{a \\le b}{2a}")
        self.assertEqual(revised.rev, payload.rev + 1)
        self.assertNotEqual(revised.sha256, payload.sha256)
        self.assertEqual(payload.ast["children"][0]["value"], "x")
        self.assertEqual(revised.latex, "y=\\frac{a \\le b}{2a}")
        self.assertNotEqual(revised.updated, "")

    def test_bump_and_with_size(self):
        payload = sample_payload()
        bumped = payload.bump()
        self.assertEqual(bumped.rev, payload.rev + 1)
        self.assertEqual(bumped.sha256, payload.sha256)
        resized = payload.with_size(96.3, 34.6, 12.0)
        self.assertEqual(resized.size, {"width": 96.3, "height": 34.6, "baseline": 12.0, "unit": "pt"})
        self.assertEqual(resized.sha256, payload.sha256)

    def test_duplicate_gets_new_identity_and_lineage(self):
        payload = sample_payload()
        copy_payload = payload.duplicate(document_id="doc_7")
        self.assertNotEqual(copy_payload.id, payload.id)
        self.assertEqual(copy_payload.rev, 1)
        self.assertEqual(copy_payload.sha256, payload.sha256)
        self.assertEqual(copy_payload.ast, payload.ast)
        self.assertEqual(copy_payload.extra["lineage"]["sourceId"], payload.id)
        self.assertEqual(copy_payload.extra["lineage"]["sourceRev"], payload.rev)
        self.assertEqual(copy_payload.extra["lineage"]["documentId"], "doc_7")
        self.assertNotIn("lineage", payload.extra)
        named = payload.duplicate("eq_ZZZZZZZZZZZZ")
        self.assertEqual(named.id, "eq_ZZZZZZZZZZZZ")

    def test_reconcile_identity_statuses(self):
        payload = sample_payload()
        edited_ast = copy.deepcopy(payload.ast)
        edited_ast["children"][0]["value"] = "y"
        edited = payload.with_ast(edited_ast)
        self.assertEqual(reconcile_identity(payload, payload)["status"], "unchanged")
        self.assertEqual(reconcile_identity(payload, edited)["status"], "incoming_newer")
        self.assertEqual(reconcile_identity(edited, payload)["status"], "local_newer")
        same_rev = edited.with_ast(edited_ast, bump=False)
        same_rev.ast = copy.deepcopy(edited_ast)
        same_rev.ast["children"][0]["value"] = "z"
        same_rev.sha256 = content_hash(same_rev.ast, same_rev.kind)
        local = payload.with_ast(edited_ast, bump=False)
        local.rev = edited.rev
        self.assertEqual(reconcile_identity(local, same_rev)["status"], "conflict")
        other = payload.duplicate()
        self.assertEqual(reconcile_identity(payload, other)["status"], "different_identity")


class PayloadConversionTests(unittest.TestCase):
    def test_eqe_roundtrip(self):
        doc = sample_payload().to_eqe()
        self.assertEqual(doc["format"], "equation-editor")
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["title"], "Quadratic formula")
        restored = EquationPayload.from_eqe(doc)
        self.assertEqual(restored.ast, sample_payload().ast)
        self.assertEqual(restored.kind, "inline")
        self.assertEqual(restored.latex, sample_payload().latex)
        self.assertEqual(restored.metadata["description"], "x equals a over b")
        self.assertTrue(payload_mod.is_valid_id(restored.id))

    def test_eqe_extra_fields_are_kept(self):
        doc = sample_payload().to_eqe()
        doc["preferences"] = {"styles": {"main": "Times"}}
        doc["custom"] = {"a": 1}
        restored = EquationPayload.from_eqe(doc)
        self.assertEqual(restored.extra["preferences"], {"styles": {"main": "Times"}})
        self.assertEqual(restored.extra["custom"], {"a": 1})
        again = restored.to_eqe()
        self.assertEqual(again["preferences"], {"styles": {"main": "Times"}})

    def test_record_roundtrip(self):
        payload = sample_payload()
        record = payload.to_record()
        for key in ("id", "kind", "ast", "latex", "style", "numbering", "rev", "source",
                    "semantic_hash", "format_hash", "created", "updated", "anchor", "assets", "extra"):
            self.assertIn(key, record)
        self.assertEqual(record["semantic_hash"], payload.sha256)
        self.assertEqual(record["assets"]["size"], payload.size)
        restored = EquationPayload.from_record(record)
        self.assertEqual(restored.id, payload.id)
        self.assertEqual(restored.rev, payload.rev)
        self.assertEqual(restored.ast, payload.ast)
        self.assertEqual(restored.kind, payload.kind)
        self.assertEqual(restored.size, payload.size)
        self.assertEqual(restored.metadata, payload.metadata)
        self.assertEqual(restored.sha256, payload.sha256)

    def test_record_from_external_writer(self):
        record = {
            "id": "eq_EXTERNAL0001",
            "kind": "display",
            "ast": sample_ast("display"),
            "latex": "x^2",
            "rev": 5,
            "source": "word",
            "semantic_hash": "not-the-real-hash",
            "created": FIXED_CREATED,
            "updated": FIXED_UPDATED,
            "anchor": {"bookmark": "meq_eq_1"},
            "assets": {"size": {"width": 30, "height": 14, "baseline": 3}},
            "extra": {"host": "word"},
        }
        payload = EquationPayload.from_record(record)
        self.assertEqual(payload.id, "eq_EXTERNAL0001")
        self.assertEqual(payload.rev, 5)
        self.assertEqual(payload.size, {"width": 30, "height": 14, "baseline": 3, "unit": "pt"})
        self.assertEqual(payload.extra["host"], "word")
        self.assertEqual(payload.extra["anchor"], {"bookmark": "meq_eq_1"})
        self.assertTrue(payload.verify_hash())

    def test_coerce_accepts_all_shapes(self):
        payload = sample_payload()
        text = payload.to_json()
        from_bytes = coerce_payload(b"\xef\xbb\xbf" + text.encode("utf-8"))
        self.assertEqual(from_bytes.to_json(), payload.to_json())
        from_str = coerce_payload(text)
        self.assertEqual(from_str.to_json(), payload.to_json())
        bare = coerce_payload(sample_ast("display"))
        self.assertEqual(bare.ast, sample_ast("display"))
        self.assertEqual(bare.kind, "display")
        eqe = coerce_payload(json.dumps(payload.to_eqe()))
        self.assertEqual(eqe.ast, payload.ast)
        with self.assertRaises(PayloadError):
            coerce_payload([1, 2, 3])
        with self.assertRaises(PayloadError):
            coerce_payload("not json at all")

    def test_base64url_roundtrip(self):
        for length in range(1, 12):
            raw = bytes(range(length))
            token = b64url_encode(raw)
            self.assertNotIn("=", token)
            self.assertEqual(b64url_decode(token), raw)
        standard = b64url_encode(b"\xfb\xff\xfe")
        self.assertEqual(b64url_decode(standard + "=="), b"\xfb\xff\xfe")
        with self.assertRaises(ValueError):
            b64url_decode("!!!not-base64!!!")


if __name__ == "__main__":
    unittest.main()
