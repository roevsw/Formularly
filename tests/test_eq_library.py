"""Unit tests for the local Formularly equation library."""
from __future__ import annotations

import calendar
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor.eq_library import (  # noqa: E402
    Conflict,
    EquationLibrary,
    InvalidEquation,
    InvalidId,
    InvalidRevision,
    LeaseHeld,
    LeaseInvalid,
    NotFound,
    PreconditionFailed,
    PreconditionRequired,
    PreviewCache,
    SNAPSHOT_FORMAT,
    ast_semantic_digest,
    canonical_json,
    content_digest,
    etag_for,
    etags_match,
    format_digest,
    normalize_snapshot,
    reference_for,
    to_equation_record,
    verify_snapshot,
)
from equation_editor.eq_library.locking import atomic_write_bytes, library_lock  # noqa: E402
from equation_editor.eq_library.store import ast_text, validate_id  # noqa: E402


class ManualClock:
    def __init__(self, now: str = "2026-01-01T00:00:00Z"):
        self.now = now

    def __call__(self) -> str:
        return self.now

    def advance(self, seconds: int) -> str:
        base = calendar.timegm(time.strptime(self.now, "%Y-%m-%dT%H:%M:%SZ"))
        self.now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(base + seconds))
        return self.now


class ManualTime:
    def __init__(self, value: float = 1_800_000_000.0):
        self.value = value

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> float:
        self.value += seconds
        return self.value


def temp_library(testcase: unittest.TestCase, **kwargs) -> EquationLibrary:
    tmp = tempfile.TemporaryDirectory()
    testcase.addCleanup(tmp.cleanup)
    return EquationLibrary(Path(tmp.name) / "lib", **kwargs)


def basic_record(**overrides):
    record = {
        "kind": "display",
        "ast": {"version": 1, "type": "math", "children": [{"type": "char", "value": "x"}]},
        "latex": "x",
        "title": "A variable",
        "category": "Algebra",
        "description": "Basic",
        "tags": ["Algebra", "Basics"],
    }
    record.update(overrides)
    return record


class TestCanonical(unittest.TestCase):
    def test_canonical_json_is_sorted_and_compact(self):
        text = canonical_json({"b": 1, "a": "é", "c": [3, 2, 1]})
        self.assertEqual(text, '{"a":"é","b":1,"c":[3,2,1]}')

    def test_canonical_json_rejects_nan_and_infinity(self):
        with self.assertRaises(ValueError):
            canonical_json({"value": float("nan")})
        with self.assertRaises(ValueError):
            canonical_json({"value": float("inf")})

    def test_content_digest_is_key_order_independent(self):
        self.assertEqual(content_digest({"a": 1, "b": 2}), content_digest({"b": 2, "a": 1}))
        self.assertTrue(content_digest({"a": 1}).startswith("sha256:"))
        self.assertNotEqual(content_digest({"a": 1}), content_digest({"a": 2}))

    def test_etag_helpers(self):
        snapshot = normalize_snapshot(basic_record())
        etag = etag_for(snapshot)
        self.assertTrue(etag.startswith('"1-'))
        self.assertTrue(etags_match(etag, etag))
        self.assertTrue(etags_match("W/" + etag, etag))
        self.assertTrue(etags_match('"nope", ' + etag, etag))
        self.assertTrue(etags_match("*", etag))
        self.assertFalse(etags_match('"other"', etag))
        self.assertFalse(etags_match(None, etag))

    def test_ast_digest_prefers_ast_over_latex(self):
        ast = basic_record()["ast"]
        self.assertEqual(ast_semantic_digest(ast, "x"), content_digest(ast))
        self.assertEqual(ast_semantic_digest({}, "x"), content_digest({"latex": "x"}))
        self.assertNotEqual(ast_semantic_digest({}, "x"), ast_semantic_digest({}, "y"))

    def test_format_digest_changes_with_style(self):
        ast = basic_record()["ast"]
        a = format_digest("display", ast, "x", {}, None)
        b = format_digest("display", ast, "x", {"size": 14}, None)
        self.assertNotEqual(a, b)

    def test_ast_text_flattens_values(self):
        text = ast_text({"type": "math", "children": [{"type": "template", "template": "frac", "slots": [[{"type": "char", "value": "α"}]]}]})
        self.assertIn("frac", text)
        self.assertIn("α", text)


class TestSnapshotNormalisation(unittest.TestCase):
    def test_normalize_fills_hashes_and_defaults(self):
        snapshot = normalize_snapshot({"latex": r"\frac{1}{2}"}, clock=lambda: "2026-01-01T00:00:00Z")
        self.assertEqual(snapshot["format"], SNAPSHOT_FORMAT)
        self.assertEqual(snapshot["rev"], 1)
        self.assertEqual(snapshot["kind"], "display")
        self.assertEqual(snapshot["source"], "editor")
        self.assertTrue(snapshot["id"].startswith("eq_"))
        self.assertEqual(snapshot["created"], "2026-01-01T00:00:00Z")
        for name in ("semantic_hash", "format_hash", "content_hash", "snapshot_hash"):
            self.assertTrue(snapshot[name].startswith("sha256:"), name)
        self.assertEqual(snapshot["content_hash"], snapshot["format_hash"])

    def test_normalize_rejects_bad_records(self):
        bad = [
            {},
            {"latex": "   "},
            {"latex": "x", "kind": "block"},
            {"latex": "x", "ast": ["not", "an", "object"]},
            {"latex": 12},
            {"latex": "x", "style": []},
            {"latex": "x", "numbering": "nope"},
            {"latex": "x", "tags": "Algebra"},
            {"latex": "x", "tags": [1]},
            {"latex": "x", "ast": {"value": float("nan")}},
        ]
        for record in bad:
            with self.subTest(record=record):
                with self.assertRaises(InvalidEquation):
                    normalize_snapshot(record)

    def test_normalize_keeps_unknown_fields_in_extra(self):
        snapshot = normalize_snapshot({"latex": "x", "future_field": {"a": 1}})
        self.assertEqual(snapshot["extra"]["unmapped"]["future_field"], {"a": 1})
        again = normalize_snapshot({"latex": "y"}, base=snapshot)
        self.assertEqual(again["extra"]["unmapped"]["future_field"], {"a": 1})

    def test_normalize_accepts_record_objects(self):
        class FakeRecord:
            def to_dict(self):
                return {"id": "eq_fake", "latex": "y", "kind": "inline"}

        snapshot = normalize_snapshot(FakeRecord())
        self.assertEqual(snapshot["id"], "eq_fake")
        self.assertEqual(snapshot["kind"], "inline")

    def test_normalize_id_mismatch(self):
        with self.assertRaises(InvalidEquation):
            normalize_snapshot({"id": "eq_a", "latex": "x"}, eq_id="eq_b")

    def test_validate_id_rules(self):
        self.assertEqual(validate_id("eq_ABC123"), "eq_ABC123")
        for bad in ("", "a/b", "../x", "a\\b", "x" * 65, " a", None, 7):
            with self.subTest(bad=bad):
                with self.assertRaises(InvalidId):
                    validate_id(bad)

    def test_to_equation_record_projection(self):
        snapshot = normalize_snapshot(basic_record())
        record = to_equation_record(snapshot)
        self.assertEqual(record["id"], snapshot["id"])
        self.assertEqual(record["rev"], 1)
        self.assertNotIn("title", record)
        self.assertNotIn("category", record)
        self.assertIn("semantic_hash", record)


class TestStoreCrud(unittest.TestCase):
    def test_create_get_list_roundtrip(self):
        lib = temp_library(self)
        created = lib.create(basic_record())
        self.assertEqual(created["rev"], 1)
        self.assertTrue(created["etag"].startswith('"1-'))
        fetched = lib.get(created["id"])
        self.assertEqual(fetched, created)
        full = lib.list(limit=10, full=True)
        self.assertEqual(full["total"], 1)
        self.assertEqual(full["equations"][0]["ast"], created["ast"])
        summary = lib.list(limit=10)
        self.assertNotIn("ast", summary["equations"][0])
        self.assertEqual(summary["equations"][0]["title"], "A variable")

    def test_create_with_explicit_id_and_duplicate_conflict(self):
        lib = temp_library(self)
        created = lib.create(basic_record(), eq_id="eq_custom01")
        self.assertEqual(created["id"], "eq_custom01")
        with self.assertRaises(Conflict) as ctx:
            lib.create({"latex": "y"}, eq_id="eq_custom01")
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(ctx.exception.code, "conflict")

    def test_create_invalid_id_and_record(self):
        lib = temp_library(self)
        with self.assertRaises(InvalidId):
            lib.create({"latex": "x"}, eq_id="../escape")
        with self.assertRaises(InvalidEquation):
            lib.create({})

    def test_get_missing_and_invalid_revision(self):
        lib = temp_library(self)
        with self.assertRaises(NotFound):
            lib.get("eq_missing")
        created = lib.create(basic_record())
        with self.assertRaises(InvalidRevision):
            lib.get(created["id"], rev=99)
        with self.assertRaises(InvalidRevision):
            lib.get(created["id"], rev=0)

    def test_update_with_if_match_and_history(self):
        clock = ManualClock()
        lib = temp_library(self, clock=clock)
        created = lib.create(basic_record())
        clock.advance(60)
        updated = lib.put(created["id"], {"latex": "y", "ast": {"type": "math", "children": [{"type": "char", "value": "y"}]}}, if_match=created["etag"])
        self.assertEqual(updated["rev"], 2)
        self.assertEqual(updated["created"], created["created"])
        self.assertEqual(updated["updated"], "2026-01-01T00:01:00Z")
        self.assertEqual(updated["title"], "A variable")
        history = lib.history(created["id"])
        self.assertEqual([item["rev"] for item in history], [1, 2])
        self.assertTrue(history[-1]["current"])
        self.assertFalse(history[0]["current"])
        old = lib.get(created["id"], rev=1)
        self.assertEqual(old["latex"], "x")
        self.assertEqual(old["etag"], created["etag"])

    def test_update_requires_matching_etag(self):
        lib = temp_library(self)
        created = lib.create(basic_record())
        with self.assertRaises(PreconditionRequired) as ctx:
            lib.put(created["id"], {"latex": "y"})
        self.assertEqual(ctx.exception.status, 428)
        self.assertEqual(ctx.exception.extra["current_etag"], created["etag"])
        with self.assertRaises(PreconditionFailed) as ctx:
            lib.put(created["id"], {"latex": "y"}, if_match='"9-deadbeef"')
        self.assertEqual(ctx.exception.status, 412)
        self.assertEqual(ctx.exception.extra["current_etag"], created["etag"])
        forced = lib.put(created["id"], {"latex": "y"}, force=True)
        self.assertEqual(forced["rev"], 2)

    def test_unchanged_save_does_not_bump_revision(self):
        lib = temp_library(self)
        created = lib.create(basic_record())
        same = lib.put(created["id"], created, if_match=created["etag"])
        self.assertEqual(same["rev"], created["rev"])
        self.assertEqual(same["etag"], created["etag"])

    def test_partial_update_preserves_metadata(self):
        lib = temp_library(self)
        created = lib.create(basic_record())
        updated = lib.put(created["id"], {"title": "Renamed"}, if_match=created["etag"])
        self.assertEqual(updated["rev"], 2)
        self.assertEqual(updated["title"], "Renamed")
        self.assertEqual(updated["latex"], "x")
        self.assertEqual(updated["tags"], ["Algebra", "Basics"])

    def test_put_missing_equation(self):
        lib = temp_library(self)
        with self.assertRaises(NotFound):
            lib.put("eq_missing", {"latex": "x"})

    def test_history_missing(self):
        lib = temp_library(self)
        with self.assertRaises(NotFound):
            lib.history("eq_missing")

    def test_delete_moves_to_trash_and_allows_recreate(self):
        lib = temp_library(self)
        created = lib.create(basic_record(), eq_id="eq_del01")
        with self.assertRaises(PreconditionRequired):
            lib.delete("eq_del01")
        with self.assertRaises(PreconditionFailed):
            lib.delete("eq_del01", if_match='"1-0000000000000000"')
        result = lib.delete("eq_del01", if_match=created["etag"])
        self.assertEqual(result["id"], "eq_del01")
        self.assertEqual(result["rev"], 1)
        self.assertTrue((lib.trash_dir / result["trash"]).is_dir())
        with self.assertRaises(NotFound):
            lib.get("eq_del01")
        self.assertEqual(lib.list(limit=10)["total"], 0)
        recreated = lib.create(basic_record(title="Fresh"), eq_id="eq_del01")
        self.assertEqual(recreated["rev"], 1)
        self.assertEqual(recreated["title"], "Fresh")
        with self.assertRaises(NotFound):
            lib.delete("eq_missing")

    def test_orphan_revision_file_is_ignored(self):
        lib = temp_library(self)
        created = lib.create(basic_record(), eq_id="eq_orphan")
        orphan = lib._rev_path("eq_orphan", 99)
        orphan.parent.mkdir(parents=True, exist_ok=True)
        orphan.write_text(json.dumps({"rev": 99, "id": "eq_orphan"}), encoding="utf-8")
        history = lib.history("eq_orphan")
        self.assertEqual([item["rev"] for item in history], [1])
        with self.assertRaises(InvalidRevision):
            lib.get("eq_orphan", rev=99)

    def test_reference_resolution_and_verify(self):
        lib = temp_library(self)
        created = lib.create(basic_record(), eq_id="eq_ref01")
        ref = reference_for(created)
        self.assertEqual(ref["id"], "eq_ref01")
        self.assertEqual(ref["rev"], 1)
        self.assertEqual(ref["etag"], created["etag"])
        self.assertEqual(lib.resolve(ref)["latex"], created["latex"])
        self.assertEqual(lib.resolve("eq_ref01")["id"], "eq_ref01")
        updated = lib.put("eq_ref01", {"latex": "changed"}, if_match=created["etag"])
        # A pinned reference still resolves its revision after a newer save.
        self.assertEqual(lib.resolve(ref)["latex"], created["latex"])
        self.assertEqual(lib.resolve(reference_for(updated))["latex"], "changed")
        unpinned = {"id": "eq_ref01", "etag": created["etag"]}
        with self.assertRaises(PreconditionFailed):
            lib.resolve(unpinned)
        stale_hash = {"id": "eq_ref01", "content_hash": "sha256:" + "0" * 64}
        with self.assertRaises(PreconditionFailed):
            lib.resolve(stale_hash)
        with self.assertRaises(InvalidEquation):
            lib.resolve({})
        report = lib.verify()
        self.assertTrue(report["ok"], report["problems"])
        self.assertEqual(report["checked"], 3)
        self.assertEqual(verify_snapshot(created), [])

        blob = lib.get_blob(created["snapshot_hash"])
        self.assertIsNotNone(blob)
        stored_snapshot = json.loads(blob.decode("utf-8"))
        self.assertEqual(stored_snapshot["id"], "eq_ref01")
        self.assertEqual(stored_snapshot["rev"], 1)
        self.assertNotIn("etag", stored_snapshot)
        self.assertIsNotNone(lib.get_blob(updated["snapshot_hash"]))
        self.assertIsNone(lib.get_blob("sha256:" + "0" * 64))
        with self.assertRaises(InvalidEquation):
            lib.get_blob("../escape")

        meta = lib._meta_path("eq_ref01")
        original = meta.read_text(encoding="utf-8")
        data = json.loads(original)
        data["title"] = "Tampered"
        meta.write_text(json.dumps(data), encoding="utf-8")
        bad = lib.verify("eq_ref01")
        self.assertFalse(bad["ok"])
        self.assertTrue(any("snapshot_hash" in item["problem"] for item in bad["problems"]))
        meta.write_text(original, encoding="utf-8")
        self.assertTrue(lib.verify("eq_ref01")["ok"])

        rev_file = lib._rev_path("eq_ref01", 1)
        rev_original = rev_file.read_text(encoding="utf-8")
        rev_data = json.loads(rev_original)
        rev_data["latex"] = "tampered"
        rev_file.write_text(json.dumps(rev_data), encoding="utf-8")
        bad_rev = lib.verify()
        self.assertFalse(bad_rev["ok"])
        self.assertTrue(any(item["rev"] == 1 for item in bad_rev["problems"]))
        rev_file.write_text(rev_original, encoding="utf-8")
        with self.assertRaises(NotFound):
            lib.verify("eq_missing")

    def test_eqbridge_record_roundtrip(self):
        try:
            from equation_editor.eqbridge.model import EquationRecord
        except Exception:
            self.skipTest("equation_editor.eqbridge is not importable")
        lib = temp_library(self)
        record = EquationRecord(
            id="eq_bridge01",
            kind="inline",
            ast={"version": 1, "type": "math", "children": []},
            latex="a+b",
            style={"size": 12},
            numbering={"format": "(1)"},
            source="word",
            semantic_hash="sha256:old",
            format_hash="sha256:old",
            anchor={"paragraph": 2},
            assets={"svg": "media/eq.svg"},
            extra={"title": "Sum", "description": "Two terms"},
        )
        created = lib.create(record.to_dict())
        self.assertEqual(created["id"], "eq_bridge01")
        self.assertEqual(created["semantic_hash"], "sha256:" + content_digest(record.ast)[7:])
        restored = EquationRecord.from_dict(to_equation_record(lib.get("eq_bridge01")))
        self.assertEqual(restored.id, "eq_bridge01")
        self.assertEqual(restored.kind, "inline")
        self.assertEqual(restored.latex, "a+b")
        self.assertEqual(restored.style, {"size": 12})
        self.assertEqual(restored.source, "word")
        self.assertEqual(restored.anchor, {"paragraph": 2})
        self.assertEqual(restored.assets, {"svg": "media/eq.svg"})
        self.assertEqual(restored.extra, {"title": "Sum", "description": "Two terms"})
        self.assertEqual(restored.semantic_hash, created["semantic_hash"])


class TestLeases(unittest.TestCase):
    def test_lease_blocks_other_writers_and_release_unblocks(self):
        lib = temp_library(self)
        created = lib.create(basic_record())
        lease = lib.acquire_lease(created["id"], "editor-a", ttl=60)
        self.assertEqual(lease["owner"], "editor-a")
        self.assertTrue(lease["token"])
        status = lib.lease_status(created["id"])
        self.assertTrue(status["active"])
        self.assertEqual(status["owner"], "editor-a")
        with self.assertRaises(LeaseHeld) as ctx:
            lib.acquire_lease(created["id"], "editor-b", ttl=60)
        self.assertEqual(ctx.exception.status, 423)
        self.assertEqual(ctx.exception.extra["owner"], "editor-a")
        with self.assertRaises(LeaseHeld):
            lib.put(created["id"], {"latex": "y"}, if_match=created["etag"])
        with self.assertRaises(LeaseHeld):
            lib.put(created["id"], {"latex": "y"}, if_match=created["etag"], lease="wrong-token")
        saved = lib.put(created["id"], {"latex": "y"}, if_match=created["etag"], lease=lease["token"])
        self.assertEqual(saved["rev"], 2)
        with self.assertRaises(LeaseInvalid):
            lib.release_lease(created["id"], token="wrong-token")
        released = lib.release_lease(created["id"], token=lease["token"])
        self.assertTrue(released["released"])
        self.assertFalse(lib.lease_status(created["id"])["active"])
        saved2 = lib.put(created["id"], {"latex": "z"}, if_match=saved["etag"])
        self.assertEqual(saved2["rev"], 3)

    def test_same_owner_reacquire_rotates_token(self):
        lib = temp_library(self)
        created = lib.create(basic_record())
        first = lib.acquire_lease(created["id"], "editor-a", ttl=60)
        second = lib.acquire_lease(created["id"], "editor-a", ttl=120)
        self.assertNotEqual(first["token"], second["token"])
        with self.assertRaises(LeaseInvalid):
            lib.renew_lease(created["id"], first["token"])
        renewed = lib.renew_lease(created["id"], second["token"], ttl=30)
        self.assertEqual(renewed["token"], second["token"])

    def test_lease_renew_and_expiry(self):
        wall = ManualTime()
        lib = temp_library(self, time_fn=wall)
        created = lib.create(basic_record())
        lease = lib.acquire_lease(created["id"], "editor-a", ttl=10)
        wall.advance(5)
        renewed = lib.renew_lease(created["id"], lease["token"], ttl=20)
        self.assertEqual(renewed["expires_at"], wall.value + 20)
        wall.advance(21)
        self.assertFalse(lib.lease_status(created["id"])["active"])
        with self.assertRaises(LeaseInvalid):
            lib.renew_lease(created["id"], lease["token"])
        other = lib.acquire_lease(created["id"], "editor-b", ttl=30)
        self.assertEqual(other["owner"], "editor-b")
        saved = lib.put(created["id"], {"latex": "after-expiry"}, if_match=created["etag"], lease=other["token"])
        self.assertEqual(saved["rev"], 2)

    def test_release_expired_lease_reports_false(self):
        wall = ManualTime()
        lib = temp_library(self, time_fn=wall)
        created = lib.create(basic_record())
        lease = lib.acquire_lease(created["id"], "editor-a", ttl=5)
        wall.advance(10)
        result = lib.release_lease(created["id"], token=lease["token"])
        self.assertFalse(result["released"])

    def test_lease_argument_validation(self):
        lib = temp_library(self)
        created = lib.create(basic_record())
        with self.assertRaises(NotFound):
            lib.acquire_lease("eq_missing", "editor-a")
        with self.assertRaises(InvalidEquation):
            lib.acquire_lease(created["id"], "")
        with self.assertRaises(InvalidEquation):
            lib.acquire_lease(created["id"], "editor-a", ttl=0)
        with self.assertRaises(InvalidEquation):
            lib.acquire_lease(created["id"], "editor-a", ttl=10**7)


class TestListSearch(unittest.TestCase):
    def setUp(self):
        self.clock = ManualClock()
        self.lib = temp_library(self, clock=self.clock)
        entries = [
            ("eq_a01", "Quadratic formula", "Algebra", ["formula", "roots"], "x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}", {}),
            ("eq_a02", "Energy", "Physics", ["energy"], "E = mc^2", {"children": [{"type": "char", "value": "α"}]}),
            ("eq_a03", "Énergie cinétique", "Physics", ["energy", "kinetic"], "E_k = \\frac{1}{2}mv^2", {}),
            ("eq_a04", "Integral", "Calculus", ["integral"], "\\int_0^1 x^2 dx", {}),
        ]
        for eq_id, title, category, tags, latex, ast in entries:
            self.lib.create(
                {"kind": "display", "latex": latex, "title": title, "category": category, "description": title + " equation", "tags": tags, "ast": ast},
                eq_id=eq_id,
            )
            self.clock.advance(60)

    def test_list_pagination_and_sorting(self):
        page = self.lib.list(limit=2, offset=0, sort="id", order="asc")
        self.assertEqual(page["total"], 4)
        self.assertEqual([item["id"] for item in page["equations"]], ["eq_a01", "eq_a02"])
        page2 = self.lib.list(limit=2, offset=2, sort="id", order="asc")
        self.assertEqual([item["id"] for item in page2["equations"]], ["eq_a03", "eq_a04"])
        by_title = self.lib.list(sort="title", order="asc", limit=10)
        titles = [item["title"].casefold() for item in by_title["equations"]]
        self.assertEqual(titles, sorted(titles))
        by_updated = self.lib.list(sort="updated", order="desc", limit=10)
        self.assertEqual(by_updated["equations"][0]["id"], "eq_a04")
        with self.assertRaises(InvalidEquation):
            self.lib.list(sort="nonsense")

    def test_list_filters(self):
        physics = self.lib.list(category="physics", limit=10)
        self.assertEqual(physics["total"], 2)
        energy = self.lib.list(tag="ENERGY", limit=10)
        self.assertEqual(energy["total"], 2)
        kinetic = self.lib.list(tag="kinetic", category="Physics", limit=10)
        self.assertEqual(kinetic["total"], 1)
        inline = self.lib.list(kind="inline", limit=10)
        self.assertEqual(inline["total"], 0)

    def test_search_ranking_and_terms(self):
        result = self.lib.search("formula")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["results"][0]["id"], "eq_a01")
        self.assertGreater(result["results"][0]["score"], 0)
        both = self.lib.search("energy physics")
        self.assertEqual({item["id"] for item in both["results"]}, {"eq_a02", "eq_a03"})
        phrase = self.lib.search('"quadratic formula"')
        self.assertEqual([item["id"] for item in phrase["results"]], ["eq_a01"])
        casefold = self.lib.search("ÉNERGIE")
        self.assertTrue(any(item["id"] == "eq_a03" for item in casefold["results"]))
        latex_hit = self.lib.search("frac")
        self.assertEqual({item["id"] for item in latex_hit["results"]}, {"eq_a01", "eq_a03"})
        ast_hit = self.lib.search("α")
        self.assertEqual([item["id"] for item in ast_hit["results"]], ["eq_a02"])
        self.assertEqual(self.lib.search("")["total"], 0)
        self.assertEqual(self.lib.search("zzzz-not-found")["total"], 0)

    def test_categories_tags_and_stats(self):
        categories = {item["name"]: item["count"] for item in self.lib.categories()}
        self.assertEqual(categories, {"Algebra": 1, "Calculus": 1, "Physics": 2})
        tags = {item["name"]: item["count"] for item in self.lib.tags()}
        self.assertEqual(tags["energy"], 2)
        stats = self.lib.stats()
        self.assertEqual(stats["equations"], 4)
        self.assertEqual(stats["revisions"], 4)
        self.assertEqual(stats["previews"]["files"], 0)

    def test_list_query_parameter(self):
        result = self.lib.list(q="energy", limit=10)
        self.assertEqual(result["total"], 2)


class TestPreviewCache(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = PreviewCache(Path(tmp.name) / "lib")

    def test_put_get_delete_roundtrip(self):
        svg = b"<svg xmlns='http://www.w3.org/2000/svg'></svg>"
        info = self.cache.put("sha256:abc", "svg", svg, params={"size": 24})
        self.assertEqual(info["format"], "svg")
        self.assertEqual(info["content_type"], "image/svg+xml")
        self.assertEqual(info["bytes"], len(svg))
        found = self.cache.get_with_info("sha256:abc", "svg", {"size": 24})
        self.assertIsNotNone(found)
        data, meta = found
        self.assertEqual(data, svg)
        self.assertEqual(meta["sha256"], info["sha256"])
        self.assertIsNone(self.cache.get("sha256:abc", "svg", {"size": 18}))
        self.assertTrue(self.cache.delete("sha256:abc", "svg", {"size": 24}))
        self.assertIsNone(self.cache.get("sha256:abc", "svg", {"size": 24}))
        self.assertFalse(self.cache.delete("sha256:abc", "svg", {"size": 24}))

    def test_params_change_key(self):
        p1 = self.cache.path_for("sha256:abc", "png", {"dpi": 96})
        p2 = self.cache.path_for("sha256:abc", "png", {"dpi": 300})
        self.assertNotEqual(p1, p2)
        self.assertEqual(p1, self.cache.path_for("sha256:abc", "png", {"dpi": 96}))

    def test_invalid_format_and_type(self):
        with self.assertRaises(ValueError):
            self.cache.put("sha256:abc", "../evil", b"x")
        with self.assertRaises(TypeError):
            self.cache.put("sha256:abc", "png", "text")  # type: ignore[arg-type]

    def test_stats_and_prune_by_size(self):
        for index in range(3):
            self.cache.put("sha256:eq%d" % index, "png", bytes([index]) * 100)
            path = self.cache.path_for("sha256:eq%d" % index, "png")
            base = 1_700_000_000 + index * 10
            os.utime(path, (base, base))
        stats = self.cache.stats()
        self.assertEqual(stats["files"], 3)
        self.assertEqual(stats["bytes"], 300)
        result = self.cache.prune(max_bytes=150)
        self.assertEqual(result["removed_files"], 2)
        self.assertEqual(result["bytes"], 100)
        self.assertIsNone(self.cache.get("sha256:eq0", "png"))
        self.assertIsNotNone(self.cache.get("sha256:eq2", "png"))

    def test_prune_by_age(self):
        self.cache.put("sha256:old", "svg", b"<svg/>")
        old_path = self.cache.path_for("sha256:old", "svg")
        os.utime(old_path, (1000, 1000))
        self.cache.put("sha256:new", "svg", b"<svg/>")
        result = self.cache.prune(max_age=60, now=time.time())
        self.assertEqual(result["removed_files"], 1)
        self.assertIsNone(self.cache.get("sha256:old", "svg"))
        self.assertIsNotNone(self.cache.get("sha256:new", "svg"))

    def test_get_refreshes_mtime(self):
        self.cache.put("sha256:touch", "png", b"pngbytes")
        path = self.cache.path_for("sha256:touch", "png")
        os.utime(path, (1000, 1000))
        self.assertIsNotNone(self.cache.get("sha256:touch", "png"))
        self.assertGreater(path.stat().st_mtime, 1000)


class TestImportExport(unittest.TestCase):
    def _write_source(self, directory: Path) -> Path:
        document = {
            "version": 1,
            "count": 3,
            "categories": ["Algebra", "Physics"],
            "equations": [
                {"id": "eq-00001", "title": "Quadratic formula", "latex": "x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}", "category": "Algebra", "description": "Solutions", "tags": ["Algebra"]},
                {"id": "eq-00002", "title": "Énergie", "latex": "E = mc^2", "category": "Physics", "description": "Mass-energy", "tags": ["Physics", "Energy"]},
                {"id": "eq-00003", "title": "Integral", "latex": "\\int_0^1 x^2 dx", "category": "Algebra", "description": "Area", "tags": ["Algebra"]},
            ],
        }
        path = directory / "equations.json"
        path.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def test_import_export_roundtrip(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        source = self._write_source(Path(tmp.name))
        lib = EquationLibrary(Path(tmp.name) / "lib")
        result = lib.import_equations_json(source)
        self.assertTrue(result["ok"])
        self.assertEqual(result["imported"], 3)
        self.assertEqual(result["skipped"], 0)
        again = lib.import_equations_json(source)
        self.assertEqual(again["skipped"], 3)
        self.assertEqual(again["imported"], 0)
        self.assertEqual(lib.get("eq-00002")["title"], "Énergie")
        self.assertEqual(lib.get("eq-00002")["source"], "library")

        changed = json.loads(source.read_text(encoding="utf-8"))
        changed["equations"][0]["title"] = "Quadratic formula (renamed)"
        source.write_text(json.dumps(changed, ensure_ascii=False), encoding="utf-8")
        replaced = lib.import_equations_json(source, replace=True)
        self.assertEqual(replaced["replaced"], 1)
        self.assertEqual(replaced["unchanged"], 2)
        self.assertEqual(lib.get("eq-00001")["title"], "Quadratic formula (renamed)")
        self.assertEqual(lib.get("eq-00001")["rev"], 2)

        exported = lib.export_equations_json()
        self.assertEqual(exported["count"], 3)
        self.assertEqual(exported["categories"], ["Algebra", "Physics"])
        by_id = {item["id"]: item for item in exported["equations"]}
        self.assertEqual(by_id["eq-00002"]["title"], "Énergie")
        self.assertEqual(by_id["eq-00002"]["tags"], ["Physics", "Energy"])
        self.assertEqual(by_id["eq-00001"]["title"], "Quadratic formula (renamed)")

        out_path = Path(tmp.name) / "export.json"
        lib.export_equations_json(out_path)
        written = json.loads(out_path.read_text(encoding="utf-8"))
        self.assertEqual(written["count"], 3)

    def test_import_reports_invalid_entries(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        source = Path(tmp.name) / "bad.json"
        source.write_text(
            json.dumps(
                {
                    "equations": [
                        {"id": "../escape", "latex": "x"},
                        {"id": "eq_ok", "latex": "y"},
                        {"id": "eq_empty"},
                        "not-an-object",
                    ]
                }
            ),
            encoding="utf-8",
        )
        lib = EquationLibrary(Path(tmp.name) / "lib")
        result = lib.import_equations_json(source)
        self.assertFalse(result["ok"])
        self.assertEqual(result["imported"], 1)
        self.assertEqual(len(result["errors"]), 3)
        self.assertTrue(lib.exists("eq_ok"))

    def test_import_rejects_non_list(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        source = Path(tmp.name) / "bad.json"
        source.write_text(json.dumps({"equations": {"id": "eq_a"}}), encoding="utf-8")
        lib = EquationLibrary(Path(tmp.name) / "lib")
        with self.assertRaises(InvalidEquation):
            lib.import_equations_json(source)

    def test_bundled_library_data(self):
        bundled = REPO / "app" / "data" / "equations.json"
        if not bundled.is_file():
            self.skipTest("bundled equation library data not present")
        source = json.loads(bundled.read_text(encoding="utf-8"))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        lib = EquationLibrary(Path(tmp.name) / "lib")
        result = lib.import_equations_json(bundled)
        self.assertTrue(result["ok"], result["errors"][:3])
        self.assertEqual(result["imported"], len(source["equations"]))
        self.assertEqual(lib.list(limit=0)["total"], len(source["equations"]))
        self.assertEqual(len(lib.categories()), len(source["categories"]))
        exported = lib.export_equations_json()
        original = sorted(source["equations"], key=lambda item: item["id"])
        self.assertEqual(exported["equations"], original)


class TestConcurrencyAndLocking(unittest.TestCase):
    def test_parallel_creates_all_succeed(self):
        lib = temp_library(self)
        results = []
        errors = []
        barrier = threading.Barrier(8)

        def worker(index: int):
            barrier.wait()
            try:
                results.append(lib.create({"latex": "x_%d" % index}, eq_id="eq_par%02d" % index))
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(15)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 8)
        self.assertEqual(lib.list(limit=0)["total"], 8)

    def test_concurrent_put_has_one_winner(self):
        lib = temp_library(self)
        created = lib.create(basic_record())
        barrier = threading.Barrier(2)
        outcomes = []
        lock = threading.Lock()

        def worker(latex: str):
            barrier.wait()
            try:
                snapshot = lib.put(created["id"], {"latex": latex}, if_match=created["etag"])
                outcome = ("ok", snapshot["rev"])
            except PreconditionFailed:
                outcome = ("conflict", None)
            with lock:
                outcomes.append(outcome)

        threads = [threading.Thread(target=worker, args=("a",)), threading.Thread(target=worker, args=("b",))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(15)
        self.assertEqual(sorted(kind for kind, _ in outcomes), ["conflict", "ok"])
        self.assertEqual(lib.get(created["id"])["rev"], 2)

    def test_lock_timeout_and_stale_recovery(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        lock_path = Path(tmp.name) / ".lock"
        with library_lock(lock_path):
            with self.assertRaises(TimeoutError):
                with library_lock(lock_path, timeout=0.05, poll=0.01):
                    pass
        self.assertFalse(lock_path.exists())
        lock_path.write_text("stale", encoding="utf-8")
        old = time.time() - 120
        os.utime(lock_path, (old, old))
        with library_lock(lock_path, timeout=0.5, stale_after=10):
            self.assertTrue(lock_path.exists())
        self.assertFalse(lock_path.exists())

    def test_atomic_write_replaces_content(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        target = Path(tmp.name) / "nested" / "value.txt"
        atomic_write_bytes(target, b"first")
        atomic_write_bytes(target, b"second")
        self.assertEqual(target.read_text(encoding="utf-8"), "second")
        leftovers = [p.name for p in target.parent.iterdir() if p.name != "value.txt"]
        self.assertEqual(leftovers, [])


class TestCLI(unittest.TestCase):
    def _run(self, library_dir: Path, *args: str, expect_ok: bool = True):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
        proc = subprocess.run(
            [sys.executable, "-m", "equation_editor.eq_library", "--library-dir", str(library_dir), *args],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        if expect_ok:
            self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc

    def test_cli_roundtrip(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        lib_dir = Path(tmp.name) / "lib"
        init = json.loads(self._run(lib_dir, "init").stdout)
        self.assertTrue(init["ok"])
        created = json.loads(
            self._run(
                lib_dir,
                "create",
                "--id",
                "eq_cli01",
                "--latex",
                "E = mc^2",
                "--title",
                "Énergie",
                "--category",
                "Physics",
                "--tag",
                "energy",
                "--tag",
                "mass",
            ).stdout
        )
        etag = created["etag"]
        self.assertEqual(created["equation"]["id"], "eq_cli01")

        shown = json.loads(self._run(lib_dir, "show", "eq_cli01").stdout)
        self.assertEqual(shown["equation"]["title"], "Énergie")
        record_view = json.loads(self._run(lib_dir, "show", "eq_cli01", "--record").stdout)
        self.assertNotIn("title", record_view["equation"])

        listing = json.loads(self._run(lib_dir, "list", "--category", "Physics", "--full").stdout)
        self.assertEqual(listing["total"], 1)
        found = json.loads(self._run(lib_dir, "search", "énergie").stdout)
        self.assertEqual(found["total"], 1)

        record_file = Path(tmp.name) / "update.json"
        record_file.write_text(json.dumps({"title": "Energy", "latex": "E = mc^2 updated"}, ensure_ascii=False), encoding="utf-8")
        updated = json.loads(self._run(lib_dir, "put", "eq_cli01", "--file", str(record_file), "--if-match", etag).stdout)
        self.assertEqual(updated["equation"]["rev"], 2)
        self.assertEqual(updated["equation"]["title"], "Energy")

        history = json.loads(self._run(lib_dir, "history", "eq_cli01").stdout)
        self.assertEqual([item["rev"] for item in history["revisions"]], [1, 2])

        restored = json.loads(
            self._run(lib_dir, "restore", "eq_cli01", "--rev", "1", "--if-match", updated["etag"]).stdout
        )
        self.assertEqual(restored["equation"]["rev"], 3)
        self.assertEqual(restored["equation"]["title"], "Énergie")

        export_path = Path(tmp.name) / "export.json"
        exported = json.loads(self._run(lib_dir, "export-json", "--output", str(export_path)).stdout)
        self.assertEqual(exported["count"], 1)
        imported_dir = Path(tmp.name) / "lib2"
        imported = json.loads(self._run(imported_dir, "import-json", str(export_path)).stdout)
        self.assertEqual(imported["imported"], 1)

        lease = json.loads(self._run(lib_dir, "lease-acquire", "eq_cli01", "--owner", "desk").stdout)
        self.assertEqual(lease["lease"]["owner"], "desk")
        status = json.loads(self._run(lib_dir, "lease-status", "eq_cli01").stdout)
        self.assertTrue(status["active"])
        released = json.loads(self._run(lib_dir, "lease-release", "eq_cli01", "--token", lease["token"]).stdout)
        self.assertTrue(released["released"])

        verified = json.loads(self._run(lib_dir, "verify", "eq_cli01").stdout)
        self.assertTrue(verified["ok"])
        resolved = json.loads(self._run(lib_dir, "resolve", "eq_cli01").stdout)
        self.assertEqual(resolved["equation"]["rev"], 3)
        resolved_direct = json.loads(self._run(lib_dir, "resolve", "eq_cli01", "--rev", "1").stdout)
        self.assertEqual(resolved_direct["equation"]["title"], "Énergie")
        bad_ref = self._run(lib_dir, "resolve", "eq_cli01", "--etag", '"9-0000000000000000"', expect_ok=False)
        self.assertEqual(json.loads(bad_ref.stderr)["code"], "precondition_failed")

        stats = json.loads(self._run(lib_dir, "stats").stdout)
        self.assertEqual(stats["library"]["equations"], 1)

    def test_cli_errors_are_json(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        lib_dir = Path(tmp.name) / "lib"
        proc = self._run(lib_dir, "show", "eq_missing", expect_ok=False)
        self.assertEqual(proc.returncode, 1)
        payload = json.loads(proc.stderr)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["code"], "not_found")
        proc2 = self._run(lib_dir, "create", "--latex", "", expect_ok=False)
        self.assertEqual(proc2.returncode, 1)
        self.assertEqual(json.loads(proc2.stderr)["code"], "invalid_equation")


if __name__ == "__main__":
    unittest.main()
