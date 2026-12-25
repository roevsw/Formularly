"""Tests for the lossless payload record and its carriers."""
from __future__ import annotations

import copy
import json
import struct
import unittest
import zlib

from support import make_png, make_svg, png_chunk, sample_payload

from equation_editor.formularly_word import payload as P


class TestIdentity(unittest.TestCase):
    def test_new_id_is_canonical(self):
        eq_id = P.new_equation_id()
        self.assertTrue(P.is_valid_equation_id(eq_id))
        self.assertTrue(P.is_canonical_equation_id(eq_id))
        self.assertEqual(len(eq_id), 15)
        self.assertTrue(eq_id.startswith("eq_"))
        self.assertRegex(eq_id, r"^eq_[0-9A-HJKMNP-TV-Z]{12}$")
        self.assertNotEqual(eq_id, P.new_equation_id())
        self.assertTrue(P.is_valid_equation_id("0f0c4a3e-2a7b-4d2e-9a1b-7c9d1e2f3a4b"))
        self.assertFalse(P.is_canonical_equation_id("0f0c4a3e-2a7b-4d2e-9a1b-7c9d1e2f3a4b"))

    def test_short_legacy_id_accepted(self):
        self.assertTrue(P.is_valid_equation_id("eq_ABCDEFGHJKMN"))
        self.assertFalse(P.is_valid_equation_id("eq_short"))
        self.assertFalse(P.is_valid_equation_id("not-an-id"))
        self.assertFalse(P.is_valid_equation_id(None))

    def test_tags_roundtrip(self):
        eq_id = P.new_equation_id()
        self.assertEqual(P.id_from_tag(P.tag_for_id(eq_id)), eq_id)
        self.assertEqual(P.id_from_tag("meq:" + eq_id), eq_id)
        self.assertEqual(P.id_from_tag("meq:eq_ABCDEFGHJKMN"), "eq_ABCDEFGHJKMN")
        self.assertIsNone(P.id_from_tag("eqe:v1:garbage"))
        self.assertIsNone(P.id_from_tag("eqe:v2:" + eq_id))

    def test_bookmark_names_are_word_safe(self):
        eq_id = P.new_equation_id()
        name = P.bookmark_name(eq_id, number=True)
        self.assertTrue(name.startswith("meqnum_"))
        self.assertLessEqual(len(name), 40)
        self.assertRegex(name, r"^[A-Za-z][A-Za-z0-9_]*$")
        self.assertTrue(P.bookmark_name(eq_id).startswith("meq_eq_"))

    def test_canonical_json_and_hash(self):
        a = {"b": 1, "a": [1, 2, {"z": "\u03b1", "y": True}]}
        b = {"a": [1, 2, {"y": True, "z": "\u03b1"}], "b": 1}
        self.assertEqual(P.canonical_json(a), P.canonical_json(b))
        self.assertEqual(P.ast_sha256(a), P.ast_sha256(b))
        self.assertNotEqual(P.ast_sha256(a), P.ast_sha256({"a": 1}))
        self.assertIn("\u03b1", P.canonical_json(a))
        self.assertNotIn(" ", P.canonical_json(a))


class TestMetrics(unittest.TestCase):
    def test_conversions_and_position(self):
        m = P.Metrics(width_pt=96.3, height_pt=34.6, baseline_pt=12.0)
        self.assertEqual(m.width_emu, round(96.3 * 12700))
        self.assertEqual(m.height_emu, round(34.6 * 12700))
        self.assertEqual(m.position_half_points, -24)
        self.assertEqual(P.Metrics(10, 10, 0.0).position_half_points, 0)
        self.assertEqual(P.Metrics(10, 10, 2.25).position_half_points, -5)

    def test_aliases_and_validation(self):
        m = P.Metrics.from_dict({"width_pt": 10, "height_pt": 20, "depth_pt": 3})
        self.assertEqual(m.baseline_pt, 3)
        for bad in (
            {"width_pt": 0, "height_pt": 10},
            {"width_pt": 10, "height_pt": -1},
            {"width_pt": 10, "height_pt": 10, "baseline_pt": -1},
            {"width_pt": 10, "height_pt": 10, "baseline_pt": 11},
            {"width_pt": "NaN", "height_pt": 10},
        ):
            with self.assertRaises(P.PayloadError):
                P.Metrics.from_dict(bad)

    def test_roundtrip(self):
        m = P.Metrics(10.5, 20.25, 4.5, 11.0, 600)
        self.assertEqual(P.Metrics.from_dict(m.to_dict()), m)

    def test_measured_sample_numbers(self):
        m = P.Metrics(width_pt=96.0, height_pt=35.0, baseline_pt=12.0, font_size_pt=12.0, dpi=600)
        self.assertEqual(m.width_emu, 1219200)
        self.assertEqual(m.height_emu, 444500)
        self.assertEqual(m.width_twips, 1920)
        self.assertEqual(m.height_twips, 700)
        self.assertEqual(m.position_half_points, -24)
        self.assertEqual(m.baseline_record_16ths, 192)
        self.assertAlmostEqual(m.baseline_from_top_pt, 23.0)
        blank = P.Metrics(width_pt=9.0, height_pt=14.0, baseline_pt=2.0)
        self.assertEqual(blank.position_half_points, -4)
        self.assertEqual(blank.baseline_record_16ths, 32)
        self.assertEqual(P.Metrics(10.0, 20.0, 12.25).position_half_points, -25)


class TestEquationPayload(unittest.TestCase):
    def test_roundtrip_unicode_and_extra(self):
        payload = sample_payload()
        payload.extra = {"chemistry": {"state": "aq"}, "sourceFile": "notes.eqe"}
        text = payload.to_json()
        self.assertIn("\u03b1", text)
        back = P.EquationPayload.from_json(text)
        self.assertEqual(back.to_dict(), payload.to_dict())
        self.assertEqual(back.ast, payload.ast)
        self.assertEqual(back.metrics, payload.metrics)
        self.assertEqual(back.extra["chemistry"]["state"], "aq")
        self.assertTrue(back.verify())

    def test_hash_detects_tampering(self):
        payload = sample_payload()
        data = payload.to_dict()
        data["ast"] = copy.deepcopy(data["ast"])
        data["ast"]["children"][0]["value"] = "z"
        with self.assertRaises(P.PayloadError):
            P.EquationPayload.from_dict(data)

    def test_revision_bump_recomputes_hash(self):
        payload = sample_payload()
        changed = payload.with_revision(ast={"version": 1, "type": "math", "children": []})
        self.assertEqual(changed.rev, payload.rev + 1)
        self.assertNotEqual(changed.sha256, payload.sha256)
        self.assertEqual(changed.sha256, changed.computed_sha256())
        self.assertTrue(changed.verify())

    def test_from_dict_accepts_wrappers_and_kind(self):
        raw = {
            "format": "equation-editor",
            "version": 1,
            "title": "Demo",
            "latex": "a+b",
            "ast": {"version": 1, "type": "math", "children": []},
            "preferences": {},
        }
        payload = P.EquationPayload.from_dict(dict(raw, id=P.new_equation_id(), kind="display"))
        self.assertTrue(payload.display)
        self.assertEqual(payload.latex, "a+b")
        wrapped = {"id": payload.id, "rev": 3, "payload": {"ast": raw["ast"], "latex": "a+b"}}
        again = P.EquationPayload.from_dict(wrapped)
        self.assertEqual(again.id, payload.id)
        self.assertEqual(again.rev, 3)

    def test_invalid_records_rejected(self):
        with self.assertRaises(P.PayloadError):
            P.EquationPayload.from_dict({"id": "bad", "ast": {}})
        with self.assertRaises(P.PayloadError):
            P.EquationPayload.from_dict({"id": P.new_equation_id()})
        with self.assertRaises(P.PayloadError):
            P.EquationPayload.from_dict({"id": P.new_equation_id(), "ast": [], "rev": 1})
        with self.assertRaises(P.PayloadError):
            P.EquationPayload.from_dict({"id": P.new_equation_id(), "ast": {}, "rev": 0})
        with self.assertRaises(P.PayloadError):
            P.EquationPayload.from_dict("not json")

    def test_ast_json_string_accepted(self):
        eq_id = P.new_equation_id()
        ast = {"version": 1, "type": "math", "children": [{"type": "char", "value": "\u221e"}]}
        payload = P.EquationPayload.from_dict({"id": eq_id, "ast": json.dumps(ast, ensure_ascii=False)})
        self.assertEqual(payload.ast["children"][0]["value"], "\u221e")


class TestMetadataXml(unittest.TestCase):
    def test_xml_roundtrip(self):
        payload = sample_payload()
        payload.language = "x squared & <more>"
        xml = P.build_meta_xml(payload)
        self.assertIn(f'xmlns:eqe="{P.META_NS_PREFIX}{payload.id}"', xml)
        self.assertIn('format="eqe-json/1"', xml)
        self.assertIn("<eqe:sha256>", xml)
        back = P.parse_meta_xml(xml)
        self.assertEqual(back.id, payload.id)
        self.assertEqual(back.rev, payload.rev)
        self.assertEqual(back.ast, payload.ast)
        self.assertEqual(back.latex, payload.latex)
        self.assertEqual(back.language, payload.language)
        self.assertEqual(back.metrics, payload.metrics)
        self.assertTrue(back.verify())

    def test_editor_style_metadata_without_metrics(self):
        eq_id = P.new_equation_id()
        ast = {"version": 1, "type": "math", "children": [{"type": "char", "value": "e"}]}
        xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<eqe:equation xmlns:eqe="{P.META_NS_PREFIX}{eq_id}" id="{eq_id}" rev="7" '
            'schema="eqe.equation/1" host="word" display="true" origin="editor" updatedAt="2026-01-01T00:00:00Z">'
            '<eqe:ast format="eqe-json/1">' + P.canonical_json(ast).replace("&", "&amp;").replace("<", "&lt;") + "</eqe:ast>"
            "<eqe:ommlSha256>abc</eqe:ommlSha256></eqe:equation>"
        )
        payload = P.parse_meta_xml(xml)
        self.assertEqual(payload.rev, 7)
        self.assertTrue(payload.display)
        self.assertIsNone(payload.metrics)
        self.assertEqual(payload.sha256, "abc")
        self.assertEqual(payload.source, "editor")

    def test_namespace_only_id(self):
        eq_id = P.new_equation_id()
        ast = {"version": 1, "type": "math", "children": []}
        xml = (
            f'<eqe:equation xmlns:eqe="{P.META_NS_PREFIX}{eq_id}" rev="2" display="false">'
            f"<eqe:ast>{P.canonical_json(ast)}</eqe:ast></eqe:equation>"
        )
        payload = P.parse_meta_xml(xml)
        self.assertEqual(payload.id, eq_id)

    def test_legacy_store(self):
        eq1 = sample_payload()
        eq2 = sample_payload(display=True)
        xml = (
            f'<meq:equations xmlns:meq="{P.LEGACY_STORE_NS}" version="1">'
            f'<meq:equation id="{eq1.id}" kind="inline" rev="2" source="word" updated="2026-01-01T00:00:00Z">'
            f"<meq:ast>{P.canonical_json(eq1.ast)}</meq:ast><meq:latex>{eq1.latex}</meq:latex></meq:equation>"
            f'<meq:equation id="{eq2.id}" kind="display" rev="4" source="word">'
            f"<meq:ast>{P.canonical_json(eq2.ast)}</meq:ast>"
            '<meq:assets>{"width_emu": 1219200, "height_emu": 444500}</meq:assets></meq:equation>'
            "</meq:equations>"
        )
        records = P.parse_store_xml(xml)
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0].id, eq1.id)
        self.assertTrue(records[1].display)
        self.assertAlmostEqual(records[1].metrics.width_pt, 96.0)
        selected = P.parse_meta_xml(xml, eq_id=eq2.id)
        self.assertEqual(selected.id, eq2.id)
        with self.assertRaises(P.PayloadError):
            P.parse_meta_xml(xml, eq_id=P.new_equation_id())

    def test_invalid_metadata(self):
        with self.assertRaises(P.PayloadError):
            P.parse_meta_xml("<other/>")
        with self.assertRaises(P.PayloadError):
            P.parse_meta_xml("<eqe:equation xmlns:eqe='urn:x' id='" + P.new_equation_id() + "'/>")
        with self.assertRaises(P.PayloadError):
            P.parse_meta_xml("<broken")


class TestAltTextAndToken(unittest.TestCase):
    def test_alt_text_roundtrip(self):
        payload = sample_payload()
        alt = P.build_alt_text(payload)
        self.assertLessEqual(len(alt), 220)
        self.assertIn(f"[eqe:v1:{payload.id}#r{payload.rev}]", alt)
        self.assertIn("x squared", alt)
        ref = P.parse_alt_text(alt)
        self.assertEqual(ref.id, payload.id)
        self.assertEqual(ref.rev, payload.rev)
        self.assertFalse(ref.legacy)

    def test_legacy_alt_text(self):
        eq_id = "eq_ABCDEFGHJKMN"
        ref = P.parse_alt_text(f"formula [meq:{eq_id}#r4]")
        self.assertEqual(ref.id, eq_id)
        self.assertEqual(ref.rev, 4)
        self.assertTrue(ref.legacy)
        self.assertIsNone(P.parse_alt_text("plain picture"))

    def test_alt_text_truncates_long_spoken_text(self):
        payload = sample_payload()
        payload.language = "word " * 200
        alt = P.build_alt_text(payload)
        self.assertLessEqual(len(alt), 220)
        self.assertIsNotNone(P.parse_alt_text(alt))

    def test_payload_token(self):
        payload = sample_payload()
        token = P.encode_payload_token(payload)
        self.assertTrue(token.startswith(P.TOKEN_PREFIX))
        back = P.decode_payload_token(token)
        self.assertEqual(back.to_dict(), payload.to_dict())
        self.assertEqual(P.find_payload_token("see " + token + " end"), token)
        with self.assertRaises(P.PayloadError):
            P.decode_payload_token("eqe:p1:!!!")
        with self.assertRaises(P.PayloadError):
            P.decode_payload_token("nope")


class TestPictureCarriers(unittest.TestCase):
    def test_png_roundtrip(self):
        payload = sample_payload()
        png = make_png()
        embedded = P.embed_png_payload(png, payload)
        back = P.extract_png_payload(embedded)
        self.assertIsNotNone(back)
        self.assertEqual(back.to_dict(), payload.to_dict())
        # Embedding again replaces the chunk instead of duplicating it.
        again = P.embed_png_payload(embedded, payload)
        self.assertEqual(again, embedded)

    def test_png_text_chunk_variants(self):
        payload = sample_payload()
        body = P.canonical_json(payload.to_dict()).encode("utf-8")
        ihdr, idat, iend = P.iter_png_chunks(make_png())
        text_pair = (b"tEXt", b"Comment\x00hello")
        variants = (
            (b"zTXt", b"formularly\x00\x00" + zlib.compress(body)),
            (b"iTXt", b"formularly\x00\x00\x00\x00\x00" + body),
        )
        for meta_pair in variants:
            blob = b"\x89PNG\r\n\x1a\n" + b"".join(
                png_chunk(k, d) for k, d in (ihdr, text_pair, meta_pair, idat, iend)
            )
            found = P.extract_png_payload(blob)
            self.assertIsNotNone(found)
            self.assertEqual(found.id, payload.id)

    def test_png_without_payload(self):
        self.assertIsNone(P.extract_png_payload(make_png()))
        self.assertEqual(P.png_text_chunks(make_png()).get("formularly"), None)
        with self.assertRaises(P.PayloadError):
            P.iter_png_chunks(b"not a png")

    def test_svg_roundtrip_and_replacement(self):
        payload = sample_payload()
        svg = make_svg()
        embedded = P.embed_svg_payload(svg, payload)
        self.assertIn(b'id="formularly-eqe"', embedded)
        back = P.extract_svg_payload(embedded)
        self.assertEqual(back.to_dict(), payload.to_dict())
        replaced = P.embed_svg_payload(embedded, payload)
        self.assertEqual(replaced.count(b'id="formularly-eqe"'), 1)
        with self.assertRaises(P.PayloadError):
            P.embed_svg_payload(b"<html/>", payload)

    def test_svg_metadata_forms(self):
        payload = sample_payload()
        body = P.canonical_json({"generator": "eqrender", "ast": payload.ast})
        svg = f"<svg xmlns='http://www.w3.org/2000/svg'><metadata>{body}</metadata></svg>".encode()
        found = P.extract_svg_payload(svg, eq_id=payload.id)
        self.assertIsNotNone(found)
        self.assertEqual(found.ast, payload.ast)
        comment = ("<svg xmlns='http://www.w3.org/2000/svg'><!-- eqe:" +
                   P.canonical_json(payload.to_dict()) + " --></svg>").encode()
        self.assertEqual(P.extract_svg_payload(comment).id, payload.id)
        self.assertIsNone(P.extract_svg_payload(b"<svg xmlns='http://www.w3.org/2000/svg'/>"))

    def test_eqpic_picture_payload_mapping(self):
        eqpic = {
            "schema": "formularly.equation.picture/1",
            "version": 1,
            "format": "formularly-equation",
            "id": "eq_ABCDEFGHJKMN",
            "rev": 4,
            "kind": "display",
            "ast": {"version": 1, "type": "math", "children": [{"type": "char", "value": "x"}]},
            "latex": "x^2",
            "source": "editor",
            "updated": "2026-01-02T00:00:00Z",
            "metadata": {"title": "T", "alt": "x squared", "lang": "en"},
            "render": {"width_pt": 96.0, "height_pt": 35.0, "depth_pt": 12.0,
                       "font_size_pt": 12.0, "dpi": 600},
            "ast_sha256": P.ast_sha256({"version": 1, "type": "math", "children": [{"type": "char", "value": "x"}]}),
            "sha256": "0" * 64,
        }
        payload = P.EquationPayload.from_dict(eqpic)
        self.assertEqual(payload.id, "eq_ABCDEFGHJKMN")
        self.assertTrue(payload.display)
        self.assertEqual(payload.language, "x squared")
        self.assertEqual(payload.metrics.position_half_points, -24)
        self.assertEqual(payload.metrics.baseline_record_16ths, 192)
        self.assertEqual(payload.extra["picture_schema"], "formularly.equation.picture/1")
        # A PNG or SVG written by the picture renderer keeps its own carrier.
        body = P.canonical_json(eqpic).encode("utf-8")
        base = make_png()
        chunks = P.iter_png_chunks(base)
        blob = b"\x89PNG\r\n\x1a\n" + b"".join(
            png_chunk(k, d) for k, d in (chunks[0], (b"iTXt", b"formularly.equation\x00\x00\x00\x00\x00" + body),
                                         chunks[1], chunks[2])
        )
        found = P.extract_png_payload(blob)
        self.assertEqual(found.id, "eq_ABCDEFGHJKMN")
        svg = (b"<svg xmlns='http://www.w3.org/2000/svg'><metadata id='formularly-equation'>"
               + body + b"</metadata></svg>")
        self.assertEqual(P.extract_svg_payload(svg).id, "eq_ABCDEFGHJKMN")
        # Our own carrier is written beside the renderer metadata, never over it.
        mine = sample_payload()
        merged_svg = P.embed_svg_payload(svg, mine)
        self.assertEqual(P.extract_svg_payload(merged_svg).id, mine.id)
        self.assertIn(b"formularly-equation", merged_svg)
        self.assertIn(b'id="formularly-eqe"', merged_svg)
        merged_png = P.embed_png_payload(blob, mine)
        self.assertIn(P.extract_png_payload(merged_png).id, {mine.id, "eq_ABCDEFGHJKMN"})
        self.assertIn("formularly.equation", P.png_text_chunks(merged_png))

    def test_dispatch_and_any(self):
        payload = sample_payload()
        png = P.embed_png_payload(make_png(), payload)
        svg = P.embed_svg_payload(make_svg(), payload)
        self.assertEqual(P.extract_picture_payload(png).id, payload.id)
        self.assertEqual(P.extract_picture_payload(svg).id, payload.id)
        self.assertIsNone(P.extract_picture_payload(b"\x00\x01"))
        self.assertEqual(P.payload_from_any(png).id, payload.id)
        self.assertEqual(P.payload_from_any(P.build_meta_xml(payload)).id, payload.id)
        self.assertEqual(P.payload_from_any(payload.to_json()).id, payload.id)
        self.assertEqual(P.payload_from_any(payload).id, payload.id)
        coalesced = P.coalesce_payload(("alt", "no payload"), ("xml", P.build_meta_xml(payload)))
        self.assertEqual(coalesced.id, payload.id)
        self.assertIsNone(P.coalesce_payload(("alt", "none"), ("bad", "{")))
        with self.assertRaises(P.PayloadError):
            P.payload_from_any("<not-an-equation/>")


if __name__ == "__main__":
    unittest.main()
