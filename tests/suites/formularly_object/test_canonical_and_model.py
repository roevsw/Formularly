"""Canonical serialisation, hashes, the object model and reconciliation."""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

import _support as S

from equation_editor.formularly_object import (CanonicalJSONError, EquationObject, adopt_live,
                               ast_hash, canonical_bytes, canonical_json,
                               derive_render, format_hash, format_projection,
                               is_valid_id, new_equation_id, parse_timestamp,
                               payload_hash, reconcile, render_derivations,
                               retarget_copy, semantic_hash, semantic_projection,
                               sha256_hex, validate_payload, validate_render)
from equation_editor.formularly_object import constants as C
from equation_editor.formularly_object.report import ValidationReport


class CanonicalJSONTests(unittest.TestCase):
    def test_sorted_keys_and_compact_separators(self):
        text = canonical_json({"b": 1.0, "a": [2.5, True, None, "é"], "c": {"z": 1, "y": 2}})
        self.assertEqual(text, '{"a":[2.5,true,null,"é"],"b":1,"c":{"y":2,"z":1}}')
        self.assertNotIn(" ", text)

    def test_numbers_are_normalised(self):
        self.assertEqual(canonical_json(1.0), "1")
        self.assertEqual(canonical_json(-0.0), "0")
        self.assertEqual(canonical_json(96.3), "96.3")
        self.assertEqual(canonical_json(0.0001), "0.0001")
        self.assertEqual(canonical_json(1e-07), "1e-7")
        self.assertEqual(canonical_json(1e21), "1e+21")

    def test_rejects_non_json_values(self):
        with self.assertRaises(CanonicalJSONError):
            canonical_json(float("nan"))
        with self.assertRaises(CanonicalJSONError):
            canonical_json(float("inf"))
        with self.assertRaises(CanonicalJSONError):
            canonical_json("a\x00b")
        with self.assertRaises(CanonicalJSONError):
            canonical_json({1: "x"})
        with self.assertRaises(CanonicalJSONError):
            canonical_json({1, 2})

    def test_unicode_is_not_escaped(self):
        text = canonical_json({"value": "\u2212\u00b1\u221a"})
        self.assertEqual(text, '{"value":"−±√"}')
        self.assertEqual(canonical_bytes({"a": 1}), b'{"a":1}')

    def test_sha256_hex_accepts_bytes_and_text(self):
        self.assertEqual(sha256_hex(b"abc"), sha256_hex("abc"))
        self.assertEqual(len(sha256_hex("abc")), 64)


class RenderMetricsTests(unittest.TestCase):
    def test_reference_quadratic_numbers(self):
        # 96.3 x 34.6 pt, baseline 12 pt above the picture bottom, 600 dpi.
        render = derive_render(96.3, 34.6, 12.0, font_size_pt=12.0, dpi=600)
        self.assertEqual(render["width_twips"], 1926)
        self.assertEqual(render["height_twips"], 692)
        self.assertEqual(render["depth_twips"], 240)
        self.assertEqual(render["width_emu"], 1223010)
        self.assertEqual(render["height_emu"], 439420)
        self.assertEqual(render["depth_emu"], 152400)
        self.assertEqual(render["baseline_half_points"], -24)
        # 96.3 / 72 * 600 = 802.5 rounds up, as Office does
        self.assertEqual(render["pixel_width"], 803)
        self.assertEqual(render["pixel_height"], 288)

    def test_whole_number_metrics(self):
        render = derive_render(48.0, 18.0, 6.0, dpi=96)
        self.assertEqual(render["width_twips"], 960)
        self.assertEqual(render["height_twips"], 360)
        self.assertEqual(render["depth_twips"], 120)
        self.assertEqual(render["width_emu"], 609600)
        self.assertEqual(render["height_emu"], 228600)
        self.assertEqual(render["depth_emu"], 76200)
        self.assertEqual(render["baseline_half_points"], -12)
        self.assertEqual((render["pixel_width"], render["pixel_height"]), (64, 24))

    def test_derivations_match_derive(self):
        render = derive_render(37.25, 13.5, 4.25, dpi=300)
        self.assertEqual(render_derivations(render), {
            k: render[k] for k in render_derivations(render)
        })

    def test_render_validation_catches_inconsistent_fields(self):
        render = S.small_render()
        rep = ValidationReport()
        validate_render(render, rep, strict=True, eq_id="eq_0123456789AB")
        self.assertTrue(rep.ok, rep.to_dict())

        bad = dict(render, baseline_half_points=-11)
        rep = ValidationReport()
        validate_render(bad, rep, strict=True)
        self.assertIn("render.derived_mismatch", rep.codes())

        bad = dict(render, depth_pt=20.0)
        rep = ValidationReport()
        validate_render(bad, rep, strict=True)
        self.assertIn("render.depth_exceeds_height", rep.codes())

        bad = dict(render, width_pt=0)
        rep = ValidationReport()
        validate_render(bad, rep, strict=True)
        self.assertIn("render.width_nonpositive", rep.codes())

        bad = {k: v for k, v in render.items() if k != "width_twips"}
        rep = ValidationReport()
        validate_render(bad, rep, strict=True)
        self.assertIn("render.derived_missing", rep.codes())


class ModelTests(unittest.TestCase):
    def test_new_id_shape(self):
        seen = set()
        for _ in range(50):
            eq_id = new_equation_id()
            self.assertTrue(is_valid_id(eq_id), eq_id)
            self.assertNotIn(eq_id, seen)
            seen.add(eq_id)

    def test_build_stamps_all_hashes(self):
        obj = S.make_object()
        payload = obj.to_payload()
        self.assertEqual(payload["format"], C.PAYLOAD_FORMAT)
        self.assertEqual(payload["version"], C.PAYLOAD_VERSION)
        self.assertEqual(payload["hashes"]["ast"], ast_hash(payload["ast"]))
        self.assertEqual(payload["hashes"]["semantic"], semantic_hash(payload["ast"]))
        self.assertEqual(payload["hashes"]["format"],
                         format_hash(payload["ast"], style=payload.get("style"),
                                     render=payload.get("render")))
        self.assertEqual(payload["hashes"]["payload"], payload_hash(payload))
        rep = validate_payload(payload)
        self.assertTrue(rep.ok, rep.to_dict())
        self.assertEqual(rep.warnings, [])

    def test_payload_round_trip_is_byte_identical(self):
        obj = S.make_object()
        payload = obj.to_payload()
        again = EquationObject.from_payload(json.loads(canonical_json(payload)))
        self.assertEqual(again.to_bytes(), obj.to_bytes())
        self.assertEqual(again.hashes, obj.hashes)

    def test_unknown_top_level_field_survives_round_trip(self):
        obj = S.make_object()
        payload = obj.to_payload()
        payload["x-future"] = {"kept": True}
        # A payload with an extra field must be re-stamped to be hash-valid.
        payload["hashes"]["payload"] = payload_hash(payload)
        rep = validate_payload(payload)
        self.assertTrue(rep.ok, rep.to_dict())
        self.assertIn("payload.unknown_field", rep.warning_codes())
        loaded = EquationObject.from_payload(payload)
        self.assertEqual(loaded.unknown, {"x-future": {"kept": True}})
        self.assertEqual(loaded.to_payload()["x-future"], {"kept": True})
        self.assertEqual(loaded.to_payload()["hashes"]["payload"], payload["hashes"]["payload"])

    def test_tampering_is_reported_by_each_hash(self):
        payload = S.make_object().to_payload()
        tampered = copy.deepcopy(payload)
        tampered["ast"]["children"][0]["value"] = "y"
        rep = validate_payload(tampered)
        self.assertFalse(rep.ok)
        for code in ("hash.ast_mismatch", "hash.semantic_mismatch", "hash.payload_mismatch"):
            self.assertIn(code, rep.codes())
        self.assertNotIn("hash.format_mismatch", rep.codes())

    def test_colour_change_is_format_only(self):
        obj = S.make_object()
        payload = obj.to_payload()
        live = copy.deepcopy(payload)
        live["ast"]["children"][0]["color"] = "#ff0000"
        live_obj = EquationObject.from_payload(live)
        live_obj.created = payload["created"]
        live_obj.updated = payload["updated"]
        live_obj.stamp()
        live = live_obj.to_payload()
        self.assertEqual(semantic_hash(live["ast"]), payload["hashes"]["semantic"])
        self.assertNotEqual(format_hash(live["ast"], render=live["render"]),
                            payload["hashes"]["format"])
        result = reconcile(payload, live)
        self.assertEqual(result["state"], C.RECONCILE_FORMAT_ONLY)

    def test_maths_change_is_external_edit(self):
        stored = S.make_object().to_payload()
        live_obj = EquationObject.from_payload(copy.deepcopy(stored))
        live_obj.ast["children"][0]["value"] = "z"
        live_obj.stamp()
        result = reconcile(stored, live_obj.to_payload())
        self.assertEqual(result["state"], C.RECONCILE_EXTERNAL_EDIT)

    def test_geometry_change_is_identical_with_different_bytes(self):
        stored = S.make_object().to_payload()
        live_obj = EquationObject.from_payload(copy.deepcopy(stored))
        live_obj.render = derive_render(50.0, 18.0, 6.0, dpi=96)
        live_obj.stamp()
        result = reconcile(stored, live_obj.to_payload())
        self.assertEqual(result["state"], C.RECONCILE_IDENTICAL)
        self.assertFalse(result["payload_equal"])

    def test_corrupt_payload_is_detected(self):
        payload = S.make_object().to_payload()
        broken = copy.deepcopy(payload)
        broken["rev"] = 9
        result = reconcile(payload, broken)
        self.assertEqual(result["state"], C.RECONCILE_CORRUPT)

    def test_missing_and_orphan_states(self):
        payload = S.make_object().to_payload()
        self.assertEqual(reconcile(payload, None)["state"], C.RECONCILE_MISSING)
        self.assertEqual(reconcile(None, payload)["state"], C.RECONCILE_ORPHAN)
        self.assertEqual(reconcile(None, None)["state"], C.RECONCILE_ERROR)

    def test_adopt_live_keeps_identity_and_bumps_revision(self):
        stored = S.make_object().to_payload()
        live_obj = EquationObject.from_payload(copy.deepcopy(stored))
        live_obj.ast["children"][0]["value"] = "t"
        live_obj.stamp()
        adopted = adopt_live(stored, live_obj.to_payload(), source="word",
                             now="2030-02-03T04:05:06Z")
        self.assertEqual(adopted["id"], stored["id"])
        self.assertEqual(adopted["rev"], stored["rev"] + 1)
        self.assertEqual(adopted["source"], "word")
        self.assertEqual(adopted["updated"], "2030-02-03T04:05:06Z")
        self.assertEqual(adopted["ast"]["children"][0]["value"], "t")
        rep = validate_payload(adopted)
        self.assertTrue(rep.ok, rep.to_dict())

    def test_bump_updates_hash_and_revision(self):
        obj = S.make_object()
        before = dict(obj.hashes)
        obj.bump(source="word", now="2030-02-03T04:05:06Z")
        self.assertEqual(obj.rev, 2)
        self.assertEqual(obj.updated, "2030-02-03T04:05:06Z")
        self.assertNotEqual(obj.hashes["payload"], before["payload"])
        self.assertEqual(obj.hashes["semantic"], before["semantic"])
        self.assertTrue(obj.validate().ok)

    def test_rekey_gives_fresh_identity_and_media_names(self):
        payload = S.make_object(media={
            "png": "word/media/eqe_eq_0123456789AB.png",
            "svg": "word/media/eqe_eq_0123456789AB.svg",
        }, eq_id="eq_0123456789AB").to_payload()
        copy_payload = retarget_copy(payload, host="powerpoint", now="2030-02-03T04:05:06Z")
        self.assertNotEqual(copy_payload["id"], payload["id"])
        self.assertEqual(copy_payload["rev"], 1)
        self.assertEqual(copy_payload["source"], "clipboard")
        self.assertEqual(copy_payload["created"], "2030-02-03T04:05:06Z")
        self.assertEqual(copy_payload["updated"], "2030-02-03T04:05:06Z")
        new_id = copy_payload["id"]
        self.assertEqual(copy_payload["render"]["media"]["png"], f"ppt/media/eqe_{new_id}.png")
        self.assertEqual(copy_payload["render"]["media"]["svg"], f"ppt/media/eqe_{new_id}.svg")
        self.assertEqual(copy_payload["hashes"]["semantic"], payload["hashes"]["semantic"])
        self.assertTrue(validate_payload(copy_payload).ok)

    def test_semantic_projection_drops_presentation_only_attributes(self):
        ast = {
            "version": 1, "type": "math", "style": "display",
            "metadata": {"title": "ignored", "generated": "now"},
            "children": [
                {"type": "char", "value": "x", "role": "variable",
                 "color": "#ff0000", "style": "double-struck"},
                {"type": "box", "props": {"shape": "rounded", "fill": "#ffeeaa",
                                          "stroke": "#000000", "padding": "2px"},
                 "slots": [[{"type": "char", "value": "y", "role": "variable",
                             "props": {"alignMark": True}}]]},
            ],
        }
        projected = semantic_projection(ast)
        self.assertNotIn("metadata", projected)
        first = projected["children"][0]
        self.assertNotIn("color", first)
        self.assertEqual(first["style"], "double-struck")
        box = projected["children"][1]
        self.assertEqual(box["props"], {"shape": "rounded"})
        self.assertNotIn("props", projected["children"][1]["slots"][0][0])

    def test_semantic_projection_keeps_partition_line_styles(self):
        ast = S.partition_matrix_ast()
        projected = semantic_projection(ast)
        matrix = projected["children"][0]
        self.assertEqual(matrix["props"]["colLines"], [{"after": 0, "style": "dash"}])
        self.assertEqual(matrix["props"]["rowLines"], [{"after": 0, "style": "solid"}])
        changed = copy.deepcopy(ast)
        changed["children"][0]["props"]["colLines"][0]["style"] = "dot"
        self.assertNotEqual(semantic_hash(ast), semantic_hash(changed))

    def test_format_projection_tracks_colour_and_font_size(self):
        ast = S.quadratic_ast()
        base = format_projection(ast, style={}, render={"font_size_pt": 12.0, "color": "#000000", "dpi": 600})
        self.assertEqual(base["nodes"], [])
        coloured = copy.deepcopy(ast)
        coloured["children"][0]["color"] = "#0000ff"
        after = format_projection(coloured, style={}, render={"font_size_pt": 12.0})
        self.assertEqual(len(after["nodes"]), 1)
        self.assertEqual(after["nodes"][0]["attrs"]["color"], "#0000ff")
        resized = format_projection(ast, style={}, render={"font_size_pt": 18.0})
        self.assertNotEqual(base, resized)

    def test_timestamps(self):
        self.assertIsNotNone(parse_timestamp("2026-01-02T03:04:05Z"))
        self.assertIsNone(parse_timestamp("2026-01-02 03:04:05"))
        self.assertIsNone(parse_timestamp("yesterday"))
        obj = S.make_object()
        payload = obj.to_payload()
        payload["updated"] = "2000-01-01T00:00:00Z"
        payload["hashes"]["payload"] = payload_hash(payload)
        rep = validate_payload(payload)
        self.assertIn("payload.updated_before_created", rep.codes())


class PayloadValidationTests(unittest.TestCase):
    def _codes(self, payload, **kw):
        return validate_payload(payload, **kw).codes()

    def test_bad_identity_fields(self):
        base = S.make_object().to_payload()
        for field, value, code in (
            ("id", "eq_bad", "payload.id"),
            ("rev", 0, "payload.rev"),
            ("kind", "floating", "payload.kind"),
            ("source", "magic", "payload.source"),
            ("format", "other", "payload.format"),
            ("version", 2, "payload.version"),
        ):
            bad = copy.deepcopy(base)
            bad[field] = value
            bad["hashes"]["payload"] = payload_hash(bad)
            self.assertIn(code, self._codes(bad), field)

    def test_missing_render_is_strict_error_but_a_warning_otherwise(self):
        payload = S.make_object().to_payload()
        del payload["render"]
        payload["hashes"]["format"] = format_hash(payload["ast"], style=payload.get("style"), render=None)
        payload["hashes"]["payload"] = payload_hash(payload)
        self.assertIn("render.missing", self._codes(payload))
        lenient = validate_payload(payload, strict=False)
        self.assertIn("render.missing", lenient.warning_codes())

    def test_kind_style_mismatch_is_a_warning(self):
        payload = S.make_object(kind="inline").to_payload()
        payload["kind"] = "display"
        payload["hashes"]["payload"] = payload_hash(payload)
        rep = validate_payload(payload)
        self.assertTrue(rep.ok, rep.to_dict())
        self.assertIn("payload.kind_style_mismatch", rep.warning_codes())

    def test_bad_numbering(self):
        payload = S.make_object(numbering={"enabled": True, "template": "{n} {n}",
                                           "seq_name": "1bad", "bookmark": "bad"}).to_payload()
        codes = self._codes(payload)
        self.assertIn("numbering.template_repeat", codes)
        self.assertIn("numbering.seq_name", codes)
        self.assertIn("numbering.bookmark", codes)

    def test_media_part_names(self):
        payload = S.make_object(eq_id="eq_0123456789AB").to_payload()
        payload["render"]["media"] = {"png": "word/media/eqe_eq_0123456789AB.png"}
        payload["hashes"]["payload"] = payload_hash(payload)
        self.assertTrue(validate_payload(payload).ok)
        payload["render"]["media"] = {"png": "word/media/other.png"}
        payload["hashes"]["payload"] = payload_hash(payload)
        self.assertIn("render.media_part_name", self._codes(payload))

    def test_oversized_payload_is_rejected(self):
        payload = S.make_object().to_payload()
        payload["extra"] = {"blob": "x" * (C.MAX_PAYLOAD_BYTES + 10)}
        payload["hashes"]["payload"] = payload_hash(payload)
        self.assertIn("payload.too_large", self._codes(payload))


class SchemaTests(unittest.TestCase):
    def test_schema_matches_a_built_payload(self):
        try:
            import jsonschema
        except ImportError:  # pragma: no cover - optional in a bare environment
            self.skipTest("jsonschema is not installed")
        schema_path = Path(__file__).resolve().parents[3] / "equation_editor" / "formularly_object" / "schemas" / "formularly-equation-1.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        payload = json.loads(S.make_object(numbering={
            "enabled": True, "seq_name": "Equation", "template": "({n})",
            "bookmark": "meqnum_0123456789AB", "value": 1,
        }).to_json())
        jsonschema.Draft202012Validator(schema).validate(payload)
        broken = copy.deepcopy(payload)
        broken["hashes"]["payload"] = "not-a-hash"
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.Draft202012Validator(schema).validate(broken)


if __name__ == "__main__":
    unittest.main()
