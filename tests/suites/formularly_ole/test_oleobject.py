"""Tests for the Formularly embedded equation object."""
from __future__ import annotations

import copy
import hashlib
import json
import struct
import unittest

import _support  # noqa: F401
from equation_editor.formularly_ole import cfb
from equation_editor.formularly_ole import oleobject as oo


def _build(record=None, preview=None, render=None, **kwargs):
    if record is None:
        record = _support.sample_record()
    if preview is None:
        preview = _support.tiny_png()
    if render is None:
        render = {"width_pt": 96.3, "height_pt": 34.6, "baseline_pt": 12.0}
    return oo.build_equation_object(record, preview=preview, render=render, **kwargs)


class RoundTripTests(unittest.TestCase):
    def test_build_and_parse_roundtrip(self):
        record = _support.sample_record()
        preview = _support.tiny_png()
        render = {"width_pt": 96.3, "height_pt": 34.6, "baseline_pt": 12.0}
        blob = oo.build_equation_object(record, preview=preview, render=render)
        obj = oo.parse_equation_object(blob)
        self.assertEqual(obj.id, record["id"])
        self.assertEqual(obj.rev, 3)
        self.assertEqual(obj.kind, "inline")
        self.assertEqual(obj.record_dict(), record)
        self.assertEqual(obj.preview, preview)
        self.assertEqual(obj.preview_kind, "png")
        self.assertEqual(obj.payload["format"], oo.FORMAT)
        self.assertEqual(obj.payload["format_version"], oo.FORMAT_VERSION)
        self.assertEqual(obj.payload["render"]["width_pt"], 96.3)
        self.assertEqual(obj.payload["render"]["baseline_pt"], 12.0)
        self.assertEqual(obj.payload["render"]["preview_sha256"],
                         hashlib.sha256(preview).hexdigest())
        self.assertEqual(obj.payload["render"]["preview_bytes"], len(preview))
        self.assertEqual(obj.progid, oo.PROGID)
        self.assertEqual(obj.clsid, oo.CLSID)

    def test_stream_layout(self):
        blob = _build()
        container = cfb.read_cfb(blob)
        self.assertEqual(container.list_streams(), [
            "\x01CompObj", "\x01Ole", "\x03ObjInfo",
            "Formularly Equation", "Formularly Preview"])
        self.assertEqual(cfb.clsid_to_str(container.root_clsid), oo.CLSID)
        self.assertEqual(container.validate(strict=True), {"errors": [], "warnings": []})
        self.assertEqual(container.read_stream("\x01Ole"), bytes.fromhex(
            "0100000208000000000000000000000000000000"))
        self.assertEqual(container.read_stream("\x03ObjInfo"), bytes.fromhex("000003000400"))
        compobj = container.read_stream("\x01CompObj")
        info = oo.decode_compobj(compobj)
        self.assertEqual(info.version, 1)
        self.assertEqual(info.byte_order, 0xFFFE)
        self.assertEqual(info.os_version, oo.COMPOBJ_OS_VERSION)
        self.assertEqual(info.progid, oo.PROGID)
        self.assertEqual(info.user_type, oo.USER_TYPE)
        self.assertEqual(info.clipboard_format, oo.CLIPBOARD_FORMAT)
        self.assertEqual(info.clsid_str, oo.CLSID)
        self.assertTrue(info.is_formularly)
        # The Unicode marker sits right after the three ANSI strings.
        marker_at = 28 + (4 + len(oo.USER_TYPE) + 1) + (4 + len(oo.CLIPBOARD_FORMAT) + 1) \
            + (4 + len(oo.PROGID) + 1)
        self.assertEqual(struct.unpack_from("<I", compobj, marker_at)[0],
                         oo.COMPOBJ_UNICODE_MARKER)
        self.assertEqual(len(compobj), marker_at + 16)

    def test_payload_is_canonical_json(self):
        blob = _build()
        container = cfb.read_cfb(blob)
        raw = container.read_stream(oo.EQUATION_STREAM)
        payload = json.loads(raw.decode("utf-8"))
        self.assertEqual(raw, oo.canonical_bytes(payload))
        text = raw.decode("utf-8")
        self.assertNotIn("\n", text)
        self.assertNotIn(": ", text)
        self.assertNotIn(", ", text)

    def test_lossless_unicode_and_nested_ast(self):
        record = _support.sample_record()
        record["ast"] = {
            "version": 1, "type": "math", "style": "display",
            "children": [
                {"type": "char", "value": "α", "role": "variable"},
                {"type": "char", "value": "→", "role": "relation"},
                {"type": "template", "template": "root",
                 "slots": [[{"type": "char", "value": "β"}], [{"type": "char", "value": "3"}]]},
                {"type": "chem-structure", "props": {"smiles": "C[C@H](N)C(=O)O"}},
                {"type": "space", "width": "custom", "em": 0.16666666666666666},
            ],
            "metadata": {"title": "Ünïcödé — 数学", "flags": [True, False, None]},
        }
        record["latex"] = "α → \\sqrt[3]{β}"
        blob = _build(record)
        obj = oo.parse_equation_object(blob)
        self.assertEqual(obj.payload["ast"], record["ast"])
        raw = cfb.read_cfb(blob).read_stream(oo.EQUATION_STREAM)
        self.assertIn("α".encode("utf-8"), raw)
        self.assertNotIn(b"\\u03b1", raw)

    def test_build_is_deterministic(self):
        record = _support.sample_record()
        preview = _support.tiny_png()
        render = {"width_pt": 50.0, "height_pt": 20.0, "baseline_pt": 5.0}
        self.assertEqual(oo.build_equation_object(record, preview=preview, render=render),
                         oo.build_equation_object(record, preview=preview, render=render))

    def test_record_object_with_to_dict(self):
        class Record:
            def __init__(self, data):
                self._data = data

            def to_dict(self):
                return copy.deepcopy(self._data)

        record = _support.sample_record()
        blob = oo.build_equation_object(Record(record), preview=_support.tiny_png())
        obj = oo.parse_equation_object(blob)
        self.assertEqual(obj.record_dict(), record)

    def test_equation_record_class_if_available(self):
        try:
            from equation_editor.eqbridge.model import EquationRecord
        except Exception:  # pragma: no cover - repository not importable
            self.skipTest("equation_editor.eqbridge is not importable")
        rec = EquationRecord(id="eq_TESTRECORD0001", kind="display",
                             ast={"version": 1, "type": "math", "children": []},
                             latex="x^2", style={"size_pt": 14}, rev=7,
                             source="word", semantic_hash="c" * 64,
                             format_hash="d" * 64)
        blob = oo.build_equation_object(rec, preview=_support.tiny_png(),
                                        render={"width_pt": 30.0, "height_pt": 12.0,
                                                "baseline_pt": 3.0})
        parsed = oo.parse_equation_object(blob)
        self.assertEqual(parsed.id, "eq_TESTRECORD0001")
        self.assertEqual(parsed.rev, 7)
        self.assertEqual(parsed.kind, "display")
        self.assertEqual(parsed.payload["source"], "word")
        self.assertEqual(parsed.payload["ast"], rec.ast)


class PreviewTests(unittest.TestCase):
    def test_preview_kinds_from_bytes(self):
        cases = {
            "png": _support.tiny_png(),
            "svg": b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="5"></svg>',
            "wmf": b"\xd7\xcd\xc6\x9a" + b"\x00" * 40,
            "emf": b"\x01\x00\x00\x00" + b"\x00" * 36 + b" EMF" + b"\x00" * 20,
        }
        for kind, data in cases.items():
            blob = oo.build_equation_object(_support.sample_record(), preview=data,
                                            render={"width_pt": 10.0, "height_pt": 5.0,
                                                    "baseline_pt": 1.0})
            obj = oo.parse_equation_object(blob)
            self.assertEqual(obj.preview_kind, kind, kind)
            self.assertEqual(obj.preview, data)

    def test_explicit_preview_kind_without_render(self):
        blob = oo.build_equation_object(_support.sample_record(), preview=b"raw-bytes",
                                        preview_kind="svg")
        obj = oo.parse_equation_object(blob)
        self.assertEqual(obj.preview_kind, "svg")
        self.assertEqual(obj.payload["render"]["preview"], "svg")

    def test_no_preview(self):
        blob = oo.build_equation_object(_support.sample_record())
        container = cfb.read_cfb(blob)
        self.assertNotIn(oo.PREVIEW_STREAM, container.list_streams())
        obj = oo.parse_equation_object(blob)
        self.assertIsNone(obj.preview)
        self.assertEqual(obj.preview_kind, "")
        self.assertNotIn("render", obj.payload)

    def test_preview_hash_mismatch_detected(self):
        blob = _build()
        container = cfb.read_cfb(blob)
        tree = container.as_tree()
        tree.children[oo.PREVIEW_STREAM] = b"\x89PNG\r\n\x1a\n" + b"tampered"
        tampered = cfb.write_cfb(tree)
        with self.assertRaises(oo.EquationObjectError):
            oo.parse_equation_object(tampered)
        obj = oo.parse_equation_object(tampered, verify_preview=False)
        self.assertEqual(obj.preview, b"\x89PNG\r\n\x1a\n" + b"tampered")

    def test_large_preview_uses_regular_sectors(self):
        preview = b"\x89PNG\r\n\x1a\n" + bytes((i * 13) & 0xFF for i in range(120000))
        blob = oo.build_equation_object(_support.sample_record(), preview=preview,
                                        render={"width_pt": 400.0, "height_pt": 100.0,
                                                "baseline_pt": 20.0})
        container = cfb.read_cfb(blob)
        self.assertEqual(container.stream_location(oo.PREVIEW_STREAM), "regular")
        obj = oo.parse_equation_object(blob)
        self.assertEqual(obj.preview, preview)


class PlumbingTests(unittest.TestCase):
    def test_compobj_custom_values(self):
        raw = oo.encode_compobj(progid="Formularly.Equation.Test",
                                clsid="{11111111-2222-3333-4444-555555555555}",
                                user_type="Formularly Test Equation",
                                clipboard_format="Formularly Test Data")
        info = oo.decode_compobj(raw)
        self.assertEqual(info.progid, "Formularly.Equation.Test")
        self.assertEqual(info.clsid_str, "{11111111-2222-3333-4444-555555555555}")
        self.assertEqual(info.user_type, "Formularly Test Equation")
        self.assertEqual(info.clipboard_format, "Formularly Test Data")

    def test_compobj_rejects_bad_header(self):
        good = oo.encode_compobj()
        with self.assertRaises(oo.EquationObjectError):
            oo.decode_compobj(good[:20])
        bad = bytearray(good)
        struct.pack_into("<H", bad, 2, 0x1234)
        with self.assertRaises(oo.EquationObjectError):
            oo.decode_compobj(bytes(bad))
        bad = bytearray(good)
        struct.pack_into("<H", bad, 0, 2)
        with self.assertRaises(oo.EquationObjectError):
            oo.decode_compobj(bytes(bad))

    def test_compobj_with_unicode_strings(self):
        raw = bytearray(oo.encode_compobj())
        # Replace the three empty Unicode strings with real UTF-16 values.
        raw = raw[:-12]
        raw += struct.pack("<I", 0)  # empty UnicodeUserType
        clip = "Formularly Ünïcödé".encode("utf-16-le") + b"\x00\x00"
        raw += struct.pack("<I", len(clip)) + clip
        raw += struct.pack("<I", 0)
        info = oo.decode_compobj(bytes(raw))
        self.assertEqual(info.clipboard_format, "Formularly Ünïcödé")
        self.assertEqual(info.user_type, oo.USER_TYPE)

    def test_ole_stream(self):
        embedded = oo.decode_ole(oo.encode_ole())
        self.assertTrue(embedded.embedded)
        self.assertFalse(embedded.linked)
        self.assertEqual(embedded.flags, oo.OLE_FLAGS_EMBEDDED)
        linked = oo.decode_ole(oo.encode_ole(embedded=False))
        self.assertTrue(linked.linked)
        self.assertFalse(linked.embedded)
        with self.assertRaises(oo.EquationObjectError):
            oo.decode_ole(b"\x00" * 4)
        bad = bytearray(oo.encode_ole())
        struct.pack_into("<I", bad, 0, 0x01000000)
        with self.assertRaises(oo.EquationObjectError):
            oo.decode_ole(bytes(bad))

    def test_objinfo_stream(self):
        info = oo.decode_objinfo(oo.encode_objinfo())
        self.assertEqual((info.persist1, info.cf, info.persist2),
                         (0, oo.ODT_CF_METAFILE, oo.ODT_QUERIED_EMF))
        bitmap = oo.decode_objinfo(oo.encode_objinfo(cf=oo.ODT_CF_BITMAP))
        self.assertEqual(bitmap.cf, oo.ODT_CF_BITMAP)
        with self.assertRaises(oo.EquationObjectError):
            oo.decode_objinfo(b"\x00\x00")

    def test_build_custom_progid(self):
        blob = oo.build_equation_object(_support.sample_record(),
                                        progid="Formularly.Equation.Next",
                                        clsid="{11111111-2222-3333-4444-555555555555}")
        obj = oo.parse_equation_object(blob)
        self.assertEqual(obj.progid, "Formularly.Equation.Next")
        self.assertEqual(obj.clsid, "{11111111-2222-3333-4444-555555555555}")


class ValidationTests(unittest.TestCase):
    def test_build_rejects_bad_records(self):
        cases = []
        record = _support.sample_record()
        record.pop("id")
        cases.append((record, {}))
        record = _support.sample_record()
        record["rev"] = 0
        cases.append((record, {}))
        record = _support.sample_record()
        record["rev"] = "3"
        cases.append((record, {}))
        record = _support.sample_record()
        record["kind"] = "block"
        cases.append((record, {}))
        record = _support.sample_record()
        record["ast"] = ["not", "an", "object"]
        cases.append((record, {}))
        record = _support.sample_record()
        cases.append((record, {"render": {"width_pt": -1.0, "height_pt": 4.0}}))
        record = _support.sample_record()
        cases.append((record, {"render": {"width_pt": 4.0, "height_pt": 4.0,
                                          "baseline_pt": 5.0}}))
        record = _support.sample_record()
        cases.append((record, {"render": {"width_pt": float("nan")}}))
        for record, extra in cases:
            with self.assertRaises(oo.EquationObjectError):
                oo.build_equation_object(record, preview=_support.tiny_png(), **extra)
        with self.assertRaises(oo.EquationObjectError):
            oo.build_equation_object(["not", "a", "record"])
        with self.assertRaises(oo.EquationObjectError):
            oo.build_equation_object(_support.sample_record(),
                                     clsid="{not-a-guid}")

    def test_validate_payload_reports_all_fields(self):
        payload = {"format": "wrong", "format_version": 2, "id": "", "rev": -1,
                   "kind": "x", "ast": [], "render": {"width_pt": "wide"}}
        errors = oo.validate_payload(payload)
        joined = "\n".join(errors)
        for needle in ("format", "format_version", "id", "rev", "kind", "ast", "width_pt"):
            self.assertIn(needle, joined)
        self.assertEqual(oo.validate_payload(oo.normalise_payload(
            _support.sample_record(), preview=_support.tiny_png())), [])

    def test_parse_rejects_foreign_inputs(self):
        with self.assertRaises(oo.EquationObjectError):
            oo.parse_equation_object(b"not a compound file")
        with self.assertRaises(oo.EquationObjectError):
            oo.parse_equation_object(_support.handcrafted_cfb())

        def cf_with(streams):
            return cfb.write_cfb(streams)

        with self.assertRaises(oo.EquationObjectError):
            oo.parse_equation_object(cf_with({oo.EQUATION_STREAM: b"{not json"}))
        with self.assertRaises(oo.EquationObjectError):
            oo.parse_equation_object(cf_with({oo.EQUATION_STREAM: b"\xff\xfe"}))
        bad_payload = oo.normalise_payload(_support.sample_record())
        bad_payload["rev"] = 0
        with self.assertRaises(oo.EquationObjectError):
            oo.parse_equation_object(cf_with({oo.EQUATION_STREAM: oo.canonical_bytes(bad_payload)}))
        foreign = cfb.Storage("Root Entry")
        foreign.children[oo.COMPOBJ_STREAM] = oo.encode_compobj(progid="Equation.DSMT4")
        foreign.children[oo.EQUATION_STREAM] = oo.canonical_bytes(bad_payload)
        with self.assertRaises(oo.EquationObjectError):
            oo.parse_equation_object(cfb.write_cfb(foreign))

    def test_is_formularly_object(self):
        self.assertTrue(oo.is_formularly_object(_build()))
        self.assertFalse(oo.is_formularly_object(_support.handcrafted_cfb()))
        self.assertFalse(oo.is_formularly_object(b"plain bytes"))
        self.assertFalse(oo.is_formularly_object(b""))

    def test_probe_equation_object(self):
        blob = _build()
        info = oo.probe_equation_object(blob)
        self.assertEqual(info["id"], _support.sample_record()["id"])
        self.assertEqual(info["rev"], 3)
        self.assertEqual(info["kind"], "inline")
        self.assertEqual(info["progid"], oo.PROGID)
        self.assertEqual(info["clsid"], oo.CLSID)
        self.assertEqual(info["preview_kind"], "png")
        self.assertEqual(info["width_pt"], 96.3)
        self.assertEqual(info["baseline_pt"], 12.0)
        self.assertTrue(info["has_ast"])
        self.assertIn(oo.EQUATION_STREAM, info["streams"])
        with self.assertRaises(oo.EquationObjectError):
            oo.probe_equation_object(_support.handcrafted_cfb())

    def test_canonical_json_rejects_nan(self):
        with self.assertRaises(oo.EquationObjectError):
            oo.canonical_json({"value": float("nan")})


class LifecycleTests(unittest.TestCase):
    def test_extra_streams_preserved(self):
        blob = _build()
        tree = cfb.read_cfb(blob).as_tree()
        tree.children["Formularly Tags"] = b'{"tags":["chapter1"]}'
        wrapped = cfb.write_cfb(tree)
        obj = oo.parse_equation_object(wrapped)
        self.assertEqual(obj.extra_streams, {"Formularly Tags": b'{"tags":["chapter1"]}'})
        again = oo.parse_equation_object(obj.to_bytes())
        self.assertEqual(again.extra_streams, obj.extra_streams)
        self.assertEqual(again.payload, obj.payload)
        self.assertEqual(again.preview, obj.preview)

    def test_to_bytes_matches_build(self):
        blob = _build()
        obj = oo.parse_equation_object(blob)
        self.assertEqual(obj.to_bytes(), blob)

    def test_revision_update_workflow(self):
        blob = _build()
        obj = oo.parse_equation_object(blob)
        record = obj.record_dict()
        record["rev"] = 4
        record["updated"] = "2026-02-03T04:05:06Z"
        new_preview = _support.tiny_png(width=16, height=8, rgb=(200, 30, 30))
        updated = oo.build_equation_object(
            record, preview=new_preview,
            render={"width_pt": 120.0, "height_pt": 40.0, "baseline_pt": 10.0})
        parsed = oo.parse_equation_object(updated)
        self.assertEqual(parsed.id, obj.id)
        self.assertEqual(parsed.rev, 4)
        self.assertEqual(parsed.preview, new_preview)
        self.assertEqual(parsed.payload["render"]["preview_sha256"],
                         hashlib.sha256(new_preview).hexdigest())
        self.assertNotEqual(updated, blob)

    def test_preview_kind_sniffing(self):
        self.assertEqual(oo.sniff_preview_kind(_support.tiny_png()), "png")
        self.assertEqual(oo.sniff_preview_kind(b"<svg></svg>"), "svg")
        self.assertEqual(oo.sniff_preview_kind(b"<?xml version='1.0'?><svg/>"), "svg")
        self.assertEqual(oo.sniff_preview_kind(b""), "")
        self.assertEqual(oo.sniff_preview_kind(b"plain"), "bin")


if __name__ == "__main__":
    unittest.main()


class PicturePayloadCompatibilityTests(unittest.TestCase):
    def _picture_style_record(self):
        record = _support.sample_record()
        record.update({
            "schema": "formularly.equation.picture/1",
            "version": 1,
            "metadata": {"title": "Quadratic formula", "alt": "x equals minus b"},
            "ast_sha256": "e" * 64,
            "sha256": "f" * 64,
        })
        record["render"] = {
            "engine": "formularly-eqrender",
            "width_pt": 96.0, "height_pt": 35.0, "depth_pt": 12.0,
            "baseline_from_top_pt": 23.0, "baseline_record_16ths": 192,
            "position_halfpoints": -24,
            "width_em": 8.0, "height_em": 2.9167, "depth_em": 1.0,
            "font_size_pt": 12.0, "dpi": 600,
            "px_width": 800, "px_height": 292,
            "width_twips": 1920, "height_twips": 700,
            "width_emu": 1219200, "height_emu": 444500,
        }
        return record

    def test_picture_style_payload_roundtrip(self):
        record = self._picture_style_record()
        blob = oo.build_equation_object(record, preview=_support.tiny_png())
        obj = oo.parse_equation_object(blob)
        self.assertEqual(obj.payload["schema"], "formularly.equation.picture/1")
        self.assertEqual(obj.width_pt, 96.0)
        self.assertEqual(obj.height_pt, 35.0)
        self.assertEqual(obj.baseline_pt, 12.0)
        self.assertEqual(obj.render["position_halfpoints"], -24)
        info = oo.probe_equation_object(blob)
        self.assertEqual(info["baseline_pt"], 12.0)
        self.assertEqual(info["width_pt"], 96.0)
        # The picture render fields survive the round trip untouched; the
        # embedded object adds its preview digest alongside them.
        for key, value in record["render"].items():
            self.assertEqual(obj.render[key], value, key)
        self.assertEqual(obj.render["preview"], "png")
        self.assertEqual(obj.render["preview_sha256"], hashlib.sha256(_support.tiny_png()).hexdigest())

    def test_baseline_derived_from_top_measurement(self):
        render = {"width_pt": 50.0, "height_pt": 20.0, "baseline_from_top_pt": 15.0}
        self.assertEqual(oo.render_baseline_pt(render), 5.0)
        self.assertIsNone(oo.render_baseline_pt({"width_pt": 1.0}))
        self.assertEqual(oo.render_baseline_pt({"baseline_pt": 3.0, "depth_pt": 3.0}), 3.0)
        self.assertEqual(oo.render_baseline_pt({"position_halfpoints": -24}), 12.0)

    def test_conflicting_baseline_fields_rejected(self):
        record = self._picture_style_record()
        record["render"]["baseline_pt"] = 10.0  # depth_pt is 12.0
        with self.assertRaises(oo.EquationObjectError):
            oo.build_equation_object(record, preview=_support.tiny_png())

    def test_anchor_position_from_picture_payload(self):
        from equation_editor.formularly_ole import embed
        record = self._picture_style_record()
        blob = oo.build_equation_object(record, preview=_support.tiny_png())
        obj = oo.parse_equation_object(blob)
        self.assertEqual(embed.baseline_position_half_points(obj.baseline_pt), -24)
        self.assertEqual(embed.pt_to_twips(obj.width_pt), 1920)
        self.assertEqual(embed.pt_to_twips(obj.height_pt), 700)
