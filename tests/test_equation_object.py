"""Tests for the server-side equation object mirror and HTTP routes."""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

from equation_editor import equation_object as eo
from equation_editor import object_routes as routes

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

FIXED_ID = "eq_0123456789AB"
FIXED_NOW = "2026-01-02T03:04:05Z"
QUADRATIC = r"x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}"
SUMMATION = r"\sum_{k=1}^{n} \frac{1}{k^2} = \frac{\pi^2}{6}"


def find_node():
    env = os.environ.get("NODE")
    if env and Path(env).exists():
        return env
    found = shutil.which("node")
    if found:
        return found
    home = Path.home()
    for candidate in (
        home / ".local" / "node" / "bin" / "node",
        home / ".local" / "node" / "bin" / "node.exe",
        home / "node" / "bin" / "node",
    ):
        if candidate.exists():
            return str(candidate)
    return None


def js_ops(ops):
    node = find_node()
    if not node:
        raise unittest.SkipTest("Node.js is not available for cross-language checks")
    proc = subprocess.run(
        [node, str(HERE / "parity_helper.mjs")],
        input=json.dumps({"ops": ops}),
        text=True,
        encoding="utf-8",
        capture_output=True,
        cwd=str(ROOT),
        timeout=180,
    )
    if proc.returncode != 0:
        raise AssertionError(f"parity helper failed: {proc.stderr}\n{proc.stdout}")
    results = json.loads(proc.stdout)["results"]
    for result in results:
        if not result.get("ok"):
            raise AssertionError(f"JavaScript helper operation failed: {result}")
    return results


def sample_ast(style="display"):
    return eo.normalize_math({
        "version": 1,
        "type": "math",
        "style": style,
        "children": [
            {"type": "char", "value": "x"},
            {"type": "char", "value": "="},
            {"type": "template", "template": "frac", "slots": [
                [{"type": "char", "value": "a"}],
                [{"type": "char", "value": "b"}],
            ]},
            {"type": "char", "value": "+"},
            {"type": "template", "template": "root", "slots": [[{"type": "char", "value": "y"}]]},
        ],
    })


def simple_ast(text="x=1", style="display"):
    return eo.normalize_math({
        "version": 1, "type": "math", "style": style,
        "children": [{"type": "char", "value": ch} for ch in text],
    })


def render_record(**overrides):
    values = {"width_pt": 96.0, "height_pt": 35.0, "depth_pt": 12.0,
              "font_size_pt": 12.0, "dpi": 600, "color": "#000000"}
    values.update(overrides)
    return eo.make_render_record(
        values["width_pt"], values["height_pt"], values["depth_pt"],
        font_size_pt=values["font_size_pt"], dpi=values["dpi"], color=values["color"],
    )


def fixture(latex=QUADRATIC, **kwargs):
    if find_node():
        style = kwargs.pop("style", "display")
        res = js_ops([{"op": "ast_from_latex", "latex": latex, "style": style}])[0]["value"]
        ast = res["ast"]
        js_latex = res["latex"]
    else:
        ast = sample_ast()
        js_latex = latex
    opts = {
        "id": FIXED_ID, "now": FIXED_NOW, "title": "Quadratic formula",
        "description": "Roots of ax^2 + bx + c = 0",
        "latex": js_latex, "render": render_record(),
    }
    opts.update(kwargs)
    return eo.build_equation_object(ast, **opts)


class TestCanonicalAndHashing(unittest.TestCase):
    def test_sha256_vectors(self):
        self.assertEqual(eo.sha256_hex(""), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")
        self.assertEqual(eo.sha256_hex("abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
        self.assertEqual(
            eo.sha256_hex("The quick brown fox jumps over the lazy dog"),
            "d7a8fbb307d7809469ca9abcb0082e4f8d5651e46d3cdb762d02d0bf37c9e592",
        )

    def test_canonical_json(self):
        self.assertEqual(eo.canonical_json({"b": 1, "a": [True, None, "x"]}), '{"a":[true,null,"x"],"b":1}')
        self.assertEqual(eo.canonical_json({"b": None, "a": "α"}), '{"a":"α","b":null}')
        self.assertEqual(eo.canonical_json(1.0), "1")
        self.assertEqual(eo.canonical_json(1.25), "1.25")
        self.assertEqual(eo.canonical_json(1e21), "1e+21")
        self.assertEqual(eo.canonical_json(1e-7), "1e-7")
        self.assertEqual(eo.canonical_json([1, {"z": 1, "a": 2}]), '[1,{"a":2,"z":1}]')
        with self.assertRaises(ValueError):
            eo.canonical_json("a\x00b")

    def test_style_normalisation(self):
        self.assertEqual(eo.normalize_style({}), {"fontSize": 12, "color": "#111827"})
        self.assertEqual(eo.normalize_style({"fontSize": 999, "color": "  "}), {"fontSize": 12, "color": "#111827"})
        self.assertEqual(
            eo.normalize_style({"fontSize": "14.5", "color": " #2563eb ", "bold": 1}),
            {"fontSize": 14.5, "color": "#2563eb", "bold": 1},
        )

    def test_role_classification_and_normalisation(self):
        self.assertEqual(eo.classify_role("5"), "number")
        self.assertEqual(eo.classify_role("+"), "operator")
        self.assertEqual(eo.classify_role("="), "relation")
        self.assertEqual(eo.classify_role("("), "open")
        self.assertEqual(eo.classify_role(")"), "close")
        self.assertEqual(eo.classify_role(","), "punctuation")
        self.assertEqual(eo.classify_role("α"), "variable")
        self.assertEqual(eo.classify_role("A"), "variable")
        self.assertEqual(eo.classify_role(" "), "space")
        self.assertEqual(eo.classify_role("∞"), "symbol")
        ast = eo.normalize_math({"type": "math", "style": "inline", "children": ["x", {"type": "mystery"}]})
        self.assertEqual(ast["style"], "inline")
        self.assertEqual(ast["children"][0], {"type": "char", "value": "x", "role": "variable"})
        self.assertEqual(ast["children"][1]["value"], "?")
        self.assertIn("unknownNode", ast["children"][1]["props"])
        row = eo.normalize_math({"type": "row", "children": ["a", "b"]})
        self.assertEqual(row["type"], "math")
        self.assertEqual(len(row["children"]), 2)
        with_meta = eo.normalize_math({"type": "math", "children": [], "metadata": {"k": 1}})
        self.assertEqual(with_meta["metadata"], {"k": 1})

    def test_hashes(self):
        base = sample_ast("display")
        colored = json.loads(json.dumps(base))
        colored["children"][0]["color"] = "#ff0000"
        self.assertEqual(eo.semantic_hash(colored), eo.semantic_hash(base))
        self.assertNotEqual(eo.format_hash(colored, {}, {}), eo.format_hash(base, {}, {}))
        self.assertNotIn("color", eo.semantic_projection(colored)["children"][0])
        meta = json.loads(json.dumps(base))
        meta["metadata"] = {"savedAt": "later"}
        self.assertEqual(eo.semantic_hash(meta), eo.semantic_hash(base))
        inline = sample_ast("inline")
        self.assertNotEqual(eo.semantic_hash(inline), eo.semantic_hash(base))
        self.assertEqual(eo.format_hash(inline, {}, {}), eo.format_hash(base, {}, {}))
        self.assertEqual(eo.ast_hash(base), eo.sha256_hex(eo.canonical_json(base)))
        payload = {"format": eo.PAYLOAD_FORMAT, "version": 1, "id": FIXED_ID, "ast": base,
                   "hashes": {"ast": "a" * 64, "semantic": "b" * 64, "format": "c" * 64}}
        self.assertEqual(eo.payload_hash(payload), eo.payload_hash({**payload, "hashes": {**payload["hashes"], "payload": "d" * 64}}))

    def test_render_metrics(self):
        self.assertEqual(eo.round_half_up(2.5), 3)
        self.assertEqual(eo.render_derivations({"width_pt": 96, "height_pt": 35, "depth_pt": 12, "dpi": 600}), {
            "width_twips": 1920, "height_twips": 700, "depth_twips": 240,
            "width_emu": 1219200, "height_emu": 444500, "depth_emu": 152400,
            "baseline_half_points": -24, "pixel_width": 800, "pixel_height": 292,
        })
        render = render_record()
        self.assertEqual(render["width_twips"], 1920)
        self.assertEqual(render["baseline_half_points"], -24)
        self.assertEqual(eo.validate_render_record(render), [])
        self.assertEqual(eo.validate_render_record(None), ["render.missing"])
        self.assertIn("render.width_twips_mismatch", eo.validate_render_record({**render, "width_twips": 1}))
        self.assertIn("render.depth_exceeds_height", eo.validate_render_record({**render, "depth_pt": 50.0}))


class TestPayloadLifecycle(unittest.TestCase):
    def test_build_payload(self):
        ast = sample_ast()
        obj = eo.build_equation_object(
            ast, id=FIXED_ID, now=FIXED_NOW, title="Sample", description="Fraction and root",
            render=render_record(),
        )
        self.assertEqual(obj["format"], eo.PAYLOAD_FORMAT)
        self.assertEqual(obj["version"], 1)
        self.assertEqual(obj["id"], FIXED_ID)
        self.assertEqual(obj["rev"], 1)
        self.assertEqual(obj["kind"], "display")
        self.assertEqual(obj["created"], FIXED_NOW)
        self.assertEqual(obj["updated"], FIXED_NOW)
        self.assertEqual(obj["metadata"]["title"], "Sample")
        self.assertEqual(obj["metadata"]["description"], "Fraction and root")
        self.assertEqual(obj["hashes"]["ast"], eo.ast_hash(ast))
        self.assertEqual(obj["hashes"]["semantic"], eo.semantic_hash(ast))
        self.assertEqual(obj["hashes"]["format"], eo.format_hash(ast, obj["style"], obj["render"]))
        self.assertEqual(obj["hashes"]["payload"], eo.payload_hash(obj))
        self.assertEqual(obj["style"], {"fontSize": 12, "color": "#111827"})
        self.assertNotIn("schema", obj)
        self.assertNotIn("anchor", obj)
        bare = eo.build_equation_object(ast, id=FIXED_ID, now=FIXED_NOW)
        self.assertNotIn("render", bare)
        inline = eo.build_equation_object(ast, id=FIXED_ID, now=FIXED_NOW, kind="inline", font_size=18,
                                          color="#ff0000", rev=3, render=render_record(font_size_pt=18.0, color="#ff0000"))
        self.assertEqual(inline["kind"], "inline")
        self.assertEqual(inline["ast"]["style"], "inline")
        self.assertEqual(inline["rev"], 3)
        self.assertEqual(inline["style"], {"fontSize": 18, "color": "#ff0000"})
        self.assertEqual(inline["render"]["font_size_pt"], 18.0)
        with self.assertRaises(eo.EquationObjectError) as cm:
            eo.build_equation_object(ast, id="bad-id")
        self.assertEqual(cm.exception.code, "invalid-id")
        strict_bad = {"type": "math", "version": 1, "style": "display",
                      "children": [{"type": "char", "value": 3}]}
        with self.assertRaises(eo.EquationObjectError) as cm:
            eo.build_equation_object(strict_bad, id=FIXED_ID, strict=True)
        self.assertEqual(cm.exception.code, "invalid-ast")
        self.assertEqual(eo.build_equation_object(strict_bad, id=FIXED_ID)["ast"]["children"][0]["value"], "3")
        self.assertTrue(eo.is_valid_equation_id(eo.new_equation_id()))
        self.assertFalse(eo.is_valid_equation_id("eq_0123456789ab"))
        self.assertTrue(eo.is_valid_equation_id("123e4567-e89b-12d3-a456-426614174000"))

    def test_parse_serialise_and_reload_and_wrappers(self):
        obj = fixture()
        parsed = eo.parse_equation_object(json.dumps(obj, ensure_ascii=False))
        self.assertEqual(eo.canonical_json(parsed), eo.canonical_json(obj))
        self.assertEqual(parsed["hashes"]["payload"], obj["hashes"]["payload"])
        extended = json.loads(json.dumps(obj))
        extended["future_field"] = {"keep": True}
        with_extra = eo.parse_equation_object(json.dumps(extended))
        self.assertEqual(with_extra["future_field"], {"keep": True})
        self.assertTrue(eo.verify_equation_object(with_extra)["ok"])
        self.assertNotEqual(with_extra["hashes"]["payload"], obj["hashes"]["payload"])
        legacy = json.loads(json.dumps(obj))
        del legacy["hashes"]
        restamped = eo.parse_equation_object(legacy)
        self.assertEqual(restamped["hashes"]["payload"], obj["hashes"]["payload"])

        wrapped = eo.parse_equation_object(json.dumps({"format": eo.PAYLOAD_FORMAT, "equation": obj}))
        self.assertEqual(wrapped["id"], FIXED_ID)
        eqe = eo.parse_equation_object(json.dumps({
            "format": "equation-editor", "version": 1, "title": "Saved", "latex": "x^2",
            "ast": simple_ast("x^2"), "savedAt": FIXED_NOW,
        }), now=FIXED_NOW)
        self.assertEqual(eqe["source"], "import")
        self.assertEqual(eqe["metadata"]["title"], "Saved")
        self.assertTrue(eo.is_valid_equation_id(eqe["id"]))

        picture = {
            "schema": eo.PICTURE_SCHEMA, "version": 1, "format": eo.PAYLOAD_FORMAT,
            "id": FIXED_ID, "rev": 3, "kind": "display", "source": "editor",
            "created": FIXED_NOW, "updated": FIXED_NOW,
            "ast": simple_ast("a+b"), "latex": "a+b",
            "style": {"fontSize": 12, "color": "#111827"},
            "metadata": {"title": "Picture title", "alt": "Picture alt"},
            "render": {"width_pt": 96, "height_pt": 35, "depth_pt": 12, "font_size_pt": 12,
                       "dpi": 600, "color": "#000000"},
            "sha256": "a" * 64, "ast_sha256": "b" * 64,
        }
        svg = f'<svg xmlns="http://www.w3.org/2000/svg"><metadata id="{eo.SVG_METADATA_ID}">' \
              f'{json.dumps(picture).replace("&", "&amp;").replace("<", "&lt;")}</metadata></svg>'
        from_picture = eo.parse_equation_object(svg)
        self.assertEqual(from_picture["id"], FIXED_ID)
        self.assertEqual(from_picture["rev"], 3)
        self.assertEqual(from_picture["metadata"]["title"], "Picture title")
        self.assertEqual(from_picture["metadata"]["alt"], "Picture alt")
        self.assertEqual(from_picture["hashes"]["semantic"], eo.semantic_hash(picture["ast"]))
        self.assertEqual(from_picture["render"]["baseline_half_points"], -24)
        self.assertNotIn("schema", from_picture)
        self.assertNotIn("sha256", from_picture)

        missing = json.loads(json.dumps(obj))
        del missing["id"]
        with self.assertRaises(eo.EquationObjectError) as cm:
            eo.parse_equation_object(missing)
        self.assertEqual(cm.exception.code, "invalid-id")
        assigned = eo.parse_equation_object(missing, assign_missing_id=True)
        self.assertTrue(eo.is_valid_equation_id(assigned["id"]))

    def test_parse_error_codes(self):
        cases = [
            ("{not json", "invalid-json"),
            (json.dumps({"format": "other/9", "ast": simple_ast()}), "unsupported-format"),
            (json.dumps({"format": eo.PAYLOAD_FORMAT, "version": 2, "id": FIXED_ID, "ast": simple_ast()}), "unsupported-version"),
            (json.dumps({"format": eo.PAYLOAD_FORMAT, "id": FIXED_ID}), "invalid-ast"),
            (json.dumps({"format": eo.PAYLOAD_FORMAT, "id": FIXED_ID, "ast": "x"}), "invalid-ast"),
            (json.dumps({"format": eo.PAYLOAD_FORMAT, "id": "bad", "ast": simple_ast()}), "invalid-id"),
        ]
        for payload, code in cases:
            result = eo.try_parse_equation_object(payload)
            self.assertFalse(result["ok"], code)
            self.assertEqual(result["error"]["code"], code)
        self.assertEqual(eo.try_parse_equation_object("")["error"]["code"], "invalid-json")
        strict_bad = json.dumps({
            "format": eo.PAYLOAD_FORMAT, "id": FIXED_ID,
            "ast": {"type": "math", "version": 1, "style": "display",
                    "children": [{"type": "char", "value": 1}]},
        })
        self.assertTrue(eo.try_parse_equation_object(strict_bad)["ok"])
        self.assertEqual(eo.try_parse_equation_object(strict_bad, strict=True)["error"]["code"], "invalid-ast")

    def test_verify_detects_tampering(self):
        obj = fixture()
        good = eo.verify_equation_object(obj)
        self.assertTrue(good["ok"])
        self.assertTrue(good["hash_valid"])
        self.assertTrue(good["hashes_present"])
        self.assertTrue(good["ast_match"] and good["semantic_match"] and good["format_match"] and good["payload_match"])
        tampered = json.loads(json.dumps(obj))
        tampered["ast"]["children"][0]["value"] = "z"
        bad = eo.verify_equation_object(tampered)
        self.assertFalse(bad["ok"])
        self.assertFalse(bad["semantic_match"])
        self.assertFalse(bad["payload_match"])
        self.assertTrue(any(e["code"] == "hash.semantic_mismatch" for e in bad["errors"]))
        restyled = json.loads(json.dumps(obj))
        restyled["style"]["color"] = "#000000"
        fmt = eo.verify_equation_object(restyled)
        self.assertFalse(fmt["ok"])
        self.assertTrue(fmt["semantic_match"])
        self.assertFalse(fmt["format_match"])
        no_render = json.loads(json.dumps(obj))
        del no_render["render"]
        self.assertTrue(any(e["code"] == "render.missing" for e in eo.verify_equation_object(no_render)["errors"]))
        bad_render = json.loads(json.dumps(obj))
        bad_render["render"]["width_twips"] += 1
        self.assertTrue(any(e["code"] == "render.invalid" for e in eo.verify_equation_object(bad_render)["errors"]))
        legacy = json.loads(json.dumps(obj))
        del legacy["hashes"]
        missing = eo.verify_equation_object(legacy)
        self.assertFalse(missing["ok"])
        self.assertFalse(missing["hashes_present"])
        self.assertTrue(any(e["code"] == "payload.hashes_missing" for e in missing["errors"]))

    def test_update_revision_rules(self):
        base = fixture()
        later = "2026-02-03T04:05:06Z"
        same = eo.update_equation_object(base, base["ast"], now=later)
        self.assertFalse(same["changed"])
        self.assertFalse(same["format_changed"])
        self.assertFalse(same["metadata_changed"])
        self.assertFalse(same["revision_bumped"])
        self.assertEqual(same["object"]["rev"], 1)
        self.assertEqual(same["object"]["updated"], FIXED_NOW)
        self.assertEqual(same["object"]["hashes"]["payload"], base["hashes"]["payload"])

        root_meta = json.loads(json.dumps(base["ast"]))
        root_meta["metadata"] = {"timestamp": "x"}
        meta_res = eo.update_equation_object(base, root_meta, now=later)
        self.assertFalse(meta_res["changed"])
        self.assertEqual(meta_res["object"]["rev"], 1)

        edited_ast = json.loads(json.dumps(base["ast"]))
        edited_ast["children"][0]["value"] = "y"
        edited = eo.update_equation_object(base, edited_ast, now=later, latex="y = 1")
        self.assertTrue(edited["changed"])
        self.assertTrue(edited["revision_bumped"])
        self.assertEqual(edited["previous_rev"], 1)
        self.assertEqual(edited["object"]["rev"], 2)
        self.assertEqual(edited["object"]["updated"], later)
        self.assertEqual(edited["object"]["created"], FIXED_NOW)
        self.assertEqual(edited["object"]["id"], FIXED_ID)
        self.assertEqual(edited["object"]["metadata"]["title"], "Quadratic formula")
        self.assertEqual(edited["object"]["latex"], "y = 1")
        self.assertTrue(eo.verify_equation_object(edited["object"])["ok"])

        colored_ast = json.loads(json.dumps(base["ast"]))
        colored_ast["children"][0]["color"] = "#00ff00"
        formatted = eo.update_equation_object(base, colored_ast, now=later)
        self.assertFalse(formatted["changed"])
        self.assertTrue(formatted["format_changed"])
        self.assertFalse(formatted["revision_bumped"])
        self.assertEqual(formatted["object"]["rev"], 1)
        self.assertEqual(formatted["object"]["updated"], later)
        self.assertTrue(eo.verify_equation_object(formatted["object"])["ok"])

        styled = eo.update_equation_object(base, base["ast"], now=later, style={"color": "#00ff00", "fontSize": 16})
        self.assertFalse(styled["changed"])
        self.assertTrue(styled["format_changed"])
        self.assertFalse(styled["revision_bumped"])
        self.assertEqual(styled["object"]["rev"], 1)
        self.assertEqual(styled["object"]["style"]["color"], "#00ff00")
        self.assertEqual(styled["object"]["style"]["fontSize"], 16)

        inlined = eo.update_equation_object(base, base["ast"], now=later, kind="inline")
        self.assertTrue(inlined["changed"])
        self.assertTrue(inlined["revision_bumped"])
        self.assertEqual(inlined["object"]["kind"], "inline")
        self.assertEqual(inlined["object"]["ast"]["style"], "inline")
        self.assertEqual(inlined["object"]["rev"], 2)

        retitled = eo.update_equation_object(base, base["ast"], now=later, title="Renamed", description="Desc")
        self.assertFalse(retitled["changed"])
        self.assertFalse(retitled["format_changed"])
        self.assertTrue(retitled["metadata_changed"])
        self.assertEqual(retitled["object"]["rev"], 1)
        self.assertEqual(retitled["object"]["updated"], later)
        self.assertEqual(retitled["object"]["metadata"]["title"], "Renamed")
        cleared = eo.update_equation_object(retitled["object"], base["ast"], now=later, title=None)
        self.assertNotIn("title", cleared["object"]["metadata"])

        forced = eo.update_equation_object(base, base["ast"], now=later, force=True)
        self.assertFalse(forced["changed"])
        self.assertTrue(forced["revision_bumped"])
        self.assertEqual(forced["object"]["rev"], 2)

        wrapped = eo.update_equation_object(base, {"ast": edited_ast}, now=later, latex="y = 1")
        self.assertEqual(wrapped["object"]["rev"], 2)
        with self.assertRaises(eo.EquationObjectError) as cm:
            eo.update_equation_object(base, None)
        self.assertEqual(cm.exception.code, "invalid-ast")
        with self.assertRaises(eo.EquationObjectError) as cm:
            eo.update_equation_object(base, {
                "type": "math", "version": 1, "style": "display",
                "children": [{"type": "char", "value": 5}],
            }, strict=True)
        self.assertEqual(cm.exception.code, "invalid-ast")

    def test_duplicate(self):
        base = fixture()
        base["rev"] = 5
        copy = eo.duplicate_equation_object(base, id="eq_FFFFFFFFFFFF", now="2026-03-04T05:06:07Z")
        self.assertEqual(copy["id"], "eq_FFFFFFFFFFFF")
        self.assertEqual(copy["rev"], 1)
        self.assertEqual(copy["hashes"]["semantic"], base["hashes"]["semantic"])
        self.assertEqual(copy["hashes"]["format"], base["hashes"]["format"])
        self.assertEqual(copy["metadata"]["title"], "Quadratic formula")
        self.assertEqual(copy["created"], "2026-03-04T05:06:07Z")
        self.assertEqual(copy["hashes"]["payload"], eo.payload_hash(copy))
        self.assertEqual(base["id"], FIXED_ID)
        self.assertEqual(base["rev"], 5)
        with_media = json.loads(json.dumps(base))
        with_media["render"]["media"] = {
            "png": f"word/media/eqe_{FIXED_ID}.png",
            "svg": f"word/media/eqe_{FIXED_ID}.svg",
        }
        moved = eo.duplicate_equation_object(with_media, id="eq_AAAAAAAAAAAA", now=FIXED_NOW, host="powerpoint")
        self.assertEqual(moved["render"]["media"]["png"], "ppt/media/eqe_eq_AAAAAAAAAAAA.png")
        self.assertEqual(moved["render"]["media"]["svg"], "ppt/media/eqe_eq_AAAAAAAAAAAA.svg")
        self.assertTrue(eo.verify_equation_object(moved)["ok"])

    def test_svg_and_text_transport(self):
        obj = fixture(title='A <b> & "quoted" title')
        svg = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><g/></svg>'
        embedded = eo.embed_equation_in_svg(svg, obj)
        self.assertIn(f'<metadata id="{eo.SVG_METADATA_ID}"', embedded)
        self.assertEqual(embedded.count("<metadata"), 1)
        extracted = eo.extract_equation_from_svg(embedded)
        self.assertEqual(extracted["id"], obj["id"])
        self.assertEqual(extracted["hashes"]["payload"], obj["hashes"]["payload"])
        self.assertEqual(extracted["metadata"]["title"], obj["metadata"]["title"])
        parsed = eo.parse_equation_object(embedded)
        self.assertEqual(parsed["id"], FIXED_ID)
        self.assertEqual(parsed["ast"], obj["ast"])
        self.assertEqual(parsed["hashes"]["payload"], obj["hashes"]["payload"])
        again = eo.embed_equation_in_svg(embedded, obj)
        self.assertEqual(again.count("<metadata"), 1)
        self.assertIsNone(eo.extract_equation_from_svg('<svg xmlns="http://www.w3.org/2000/svg"></svg>'))
        self.assertEqual(eo.extract_equation_from_text(json.dumps(obj))["id"], FIXED_ID)
        data_url = "data:image/svg+xml;base64," + base64.b64encode(embedded.encode("utf-8")).decode("ascii")
        self.assertEqual(eo.extract_equation_from_text(data_url)["id"], FIXED_ID)
        self.assertIsNone(eo.extract_equation_from_text("plain text"))
        with self.assertRaises(eo.EquationObjectError) as cm:
            eo.embed_equation_in_svg("<div>no svg</div>", obj)
        self.assertEqual(cm.exception.code, "invalid-svg")


class TestSettingsAndConversion(unittest.TestCase):
    def test_settings_validation_and_file_store(self):
        settings, warnings = eo.validate_object_settings({})
        self.assertEqual(settings, eo.DEFAULT_OBJECT_SETTINGS)
        self.assertEqual(warnings, [])
        settings, warnings = eo.validate_object_settings({
            "openMode": "window", "confirmConvertToWord": False, "defaultFontSize": 14.25,
        })
        self.assertEqual(settings["openMode"], "window")
        self.assertFalse(settings["confirmConvertToWord"])
        self.assertEqual(settings["defaultFontSize"], 14.25)
        self.assertEqual(warnings, [])
        settings, warnings = eo.validate_object_settings({
            "openMode": "floating", "defaultKind": "sideways", "defaultFontSize": 9000,
            "showRevisions": "yes", "mystery": 1,
        })
        self.assertEqual(settings["openMode"], "panel")
        self.assertEqual(settings["defaultKind"], "display")
        self.assertEqual(settings["defaultFontSize"], 12)
        self.assertFalse(settings["showRevisions"])
        self.assertEqual(len(warnings), 5)
        self.assertTrue(any("openMode" in w for w in warnings))
        self.assertTrue(any('Unknown setting "mystery"' in w for w in warnings))

        with tempfile.TemporaryDirectory(dir=str(Path.cwd())) as tmp:
            path = Path(tmp) / "object-settings.json"
            store = eo.ObjectSettingsStore(path=path)
            self.assertEqual(store.get()["openMode"], "panel")
            saved = store.save({"openMode": "window", "confirmConvertToWord": False})
            self.assertEqual(saved["openMode"], "window")
            self.assertTrue(path.exists())
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(raw["openMode"], "window")
            reloaded = eo.ObjectSettingsStore(path=path)
            self.assertEqual(reloaded.get()["openMode"], "window")
            self.assertFalse(reloaded.get()["confirmConvertToWord"])
            bad = reloaded.save({"openMode": "float", "defaultFontSize": 2})
            self.assertEqual(bad["openMode"], "window")
            self.assertEqual(bad["defaultFontSize"], 12)
            self.assertEqual(len(reloaded.warnings), 2)
            path.write_text("{broken", encoding="utf-8")
            broken = eo.ObjectSettingsStore(path=path)
            self.assertEqual(broken.get(), eo.DEFAULT_OBJECT_SETTINGS)
            self.assertEqual(len(broken.warnings), 1)
            store.reset()
            self.assertFalse(path.exists())

    def test_word_omml_conversion_and_meta(self):
        obj = fixture()
        display = eo.to_word_omml(obj)
        self.assertTrue(display["display"])
        self.assertIn("<m:oMathPara", display["omml"])
        self.assertIn("<m:oMath", display["omml"])
        self.assertIn("<m:f>", display["omml"])
        self.assertEqual(display["latex"], obj["latex"])
        inline = eo.to_word_omml(obj, display=False)
        self.assertFalse(inline["display"])
        self.assertTrue(inline["omml"].startswith("<m:oMath"))
        self.assertNotIn("oMathPara", inline["omml"])
        from_ast = eo.to_word_omml(simple_ast("x+1", "inline"))
        self.assertFalse(from_ast["display"])
        meta = eo.equation_to_office_meta(obj, host="pptx")
        self.assertEqual(meta["host"], "powerpoint")
        self.assertTrue(meta["display"])
        self.assertEqual(meta["schema"], "eqe.equation/1")
        self.assertRegex(meta["ommlSha256"], r"^[0-9a-f]{64}$")
        summary = eo.describe_equation_object(obj)
        self.assertEqual(summary["id"], FIXED_ID)
        self.assertEqual(summary["title"], "Quadratic formula")
        self.assertEqual(summary["semantic_hash"], obj["hashes"]["semantic"])
        self.assertEqual(summary["payload_hash"], obj["hashes"]["payload"])


class TestCrossLanguageParity(unittest.TestCase):
    LATEXES = [
        QUADRATIC,
        SUMMATION,
        r"\begin{pmatrix} a & b \\ c & d \end{pmatrix}",
        r"\ce{2H2 + O2 -> 2H2O}",
        r"\vec{F} = m\vec{a}",
        r"\sqrt[3]{x^2 + 1}",
        r"\left( \frac{a}{b} \right)^2",
        r"\begin{cases} x^2 & x \ge 0 \\ -x & x < 0 \end{cases}",
        r"f'(x) = \lim_{h \to 0} \frac{f(x+h)-f(x)}{h}",
        r"\overline{x} \pm \underline{y}",
    ]

    def test_hashes_and_normalised_ast_match_javascript(self):
        ast_ops = [{"op": "ast_from_latex", "latex": latex, "style": "display"} for latex in self.LATEXES]
        ast_results = js_ops(ast_ops)
        hash_ops = [{"op": "hash", "ast": r["value"]["ast"], "style": {}} for r in ast_results]
        hash_results = js_ops(hash_ops)
        for index, (ast_res, hash_res) in enumerate(zip(ast_results, hash_results)):
            ast = ast_res["value"]["ast"]
            self.assertEqual(eo.semantic_hash(ast), hash_res["value"]["semantic_hash"], self.LATEXES[index])
            self.assertEqual(eo.format_hash(ast, {}, {}), hash_res["value"]["format_hash"], self.LATEXES[index])
            self.assertEqual(eo.canonical_json(eo.normalize_math(ast)), hash_res["value"]["canonical_ast"], self.LATEXES[index])

    def test_build_parse_update_duplicate_match_javascript(self):
        ast_res = js_ops([{"op": "ast_from_latex", "latex": QUADRATIC, "style": "display"}])[0]["value"]
        ast = ast_res["ast"]
        js_latex = ast_res["latex"]
        render = render_record()
        build_op = {
            "op": "build", "ast": ast, "id": FIXED_ID, "now": FIXED_NOW,
            "title": "Quadratic", "description": "Roots", "source": "editor", "style": {},
            "render": render,
        }
        js_built = js_ops([build_op])[0]["value"]
        py_built = eo.build_equation_object(
            ast, id=FIXED_ID, now=FIXED_NOW, title="Quadratic", description="Roots",
            source="editor", latex=js_latex, render=render,
        )
        self.assertEqual(eo.canonical_json(py_built), js_built["canonical"])
        self.assertEqual(py_built["hashes"], js_built["object"]["hashes"])

        parse_op = {"op": "parse", "payload": py_built, "assignMissingId": False}
        js_parsed = js_ops([parse_op])[0]["value"]
        self.assertEqual(js_parsed["canonical"], eo.canonical_json(py_built))
        self.assertEqual(js_parsed["object"]["hashes"]["payload"], py_built["hashes"]["payload"])

        edited_ast = json.loads(json.dumps(ast))
        edited_ast["children"][0]["value"] = "y"
        update_opts = {"now": "2026-02-03T04:05:06Z", "latex": "y = 2"}
        js_updated = js_ops([{"op": "update", "existing": py_built, "ast": edited_ast, "opts": update_opts}])[0]["value"]
        py_updated = eo.update_equation_object(py_built, edited_ast, now=update_opts["now"], latex=update_opts["latex"])
        self.assertEqual(py_updated["object"]["rev"], 2)
        self.assertEqual(py_updated["changed"], js_updated["changed"])
        self.assertEqual(py_updated["format_changed"], js_updated["formatChanged"])
        self.assertEqual(py_updated["revision_bumped"], js_updated["revisionBumped"])
        self.assertEqual(eo.canonical_json(py_updated["object"]), js_updated["canonical"])

        color_opts = {"now": "2026-02-04T00:00:00Z", "style": {"color": "#ff0000"}}
        js_color = js_ops([{"op": "update", "existing": py_built, "ast": ast, "opts": color_opts}])[0]["value"]
        py_color = eo.update_equation_object(py_built, ast, now=color_opts["now"], style={"color": "#ff0000"})
        self.assertFalse(py_color["changed"])
        self.assertEqual(py_color["format_changed"], js_color["formatChanged"])
        self.assertEqual(eo.canonical_json(py_color["object"]), js_color["canonical"])

        dup_opts = {"id": "eq_FFFFFFFFFFFF", "now": "2026-03-04T05:06:07Z"}
        js_dup = js_ops([{"op": "duplicate", "existing": py_built, "opts": dup_opts}])[0]["value"]
        py_dup = eo.duplicate_equation_object(py_built, id=dup_opts["id"], now=dup_opts["now"])
        self.assertEqual(eo.canonical_json(py_dup), js_dup["canonical"])

        tampered = json.loads(json.dumps(py_built))
        tampered["ast"]["children"][0]["value"] = "z"
        js_verify = js_ops([{"op": "verify", "payload": tampered}])[0]["value"]
        py_verify = eo.verify_equation_object(tampered)
        self.assertEqual(js_verify["ok"], py_verify["ok"])
        self.assertEqual(js_verify["semantic_match"], py_verify["semantic_match"])
        self.assertEqual(js_verify["payload_match"], py_verify["payload_match"])
        self.assertFalse(py_verify["ok"])

    def test_omml_output_carries_the_same_math_elements(self):
        ast_res = js_ops([{"op": "ast_from_latex", "latex": QUADRATIC, "style": "display"}])[0]["value"]
        js_conv = js_ops([{"op": "convert", "payload": ast_res["ast"], "opts": {"display": True}}])[0]["value"]
        py_conv = eo.to_word_omml(ast_res["ast"], display=True)
        for tag in ("m:oMathPara", "m:oMath", "m:f", "m:num", "m:den", "m:rad", "m:sSup", "m:r", "m:t"):
            self.assertIn(f"<{tag}", py_conv["omml"])
            self.assertIn(f"<{tag}", js_conv["omml"])
        self.assertEqual(py_conv["display"], js_conv["display"])


class TestCanonicalInterop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compat = HERE.parent / "_compat"
        if compat.is_dir() and str(compat) not in sys.path:
            sys.path.insert(0, str(compat))
        try:
            import formularly_object as canonical  # type: ignore
        except Exception:  # noqa: BLE001
            raise unittest.SkipTest("canonical format package is not available")
        cls.canonical = canonical

    def test_hashes_and_canonical_json_match_canonical_format(self):
        c = self.canonical
        ast_res = js_ops([{"op": "ast_from_latex", "latex": QUADRATIC, "style": "display"}])[0]["value"]
        ast = ast_res["ast"]
        style = {"fontSize": 12, "color": "#111827"}
        render = render_record()
        self.assertEqual(eo.canonical_json(ast), c.canonical_json(ast))
        self.assertEqual(eo.ast_hash(ast), c.ast_hash(ast))
        self.assertEqual(eo.semantic_hash(ast), c.semantic_hash(ast))
        self.assertEqual(eo.format_hash(ast, style, render), c.format_hash(ast, style=style, render=render))
        payload_op = {"op": "build", "ast": ast, "id": FIXED_ID, "now": FIXED_NOW,
                      "title": "Interop", "source": "editor", "style": style, "render": render}
        payload = js_ops([payload_op])[0]["value"]["object"]
        self.assertEqual(eo.payload_hash(payload), c.payload_hash(payload))
        report = c.validate_payload(payload, strict=True)
        self.assertTrue(report.ok, [str(i) for i in report.errors])
        self.assertFalse(any(w.code == "payload.unknown_field" for w in report.warnings))
        obj = c.EquationObject.from_payload(payload)
        self.assertEqual(obj.id, FIXED_ID)
        self.assertEqual(obj.hashes, payload["hashes"])
        self.assertEqual(eo.canonical_json(json.loads(obj.to_json())), c.canonical_json(payload))

    def test_generated_payload_built_server_side_validates(self):
        c = self.canonical
        obj = eo.build_equation_object(
            sample_ast(), id=FIXED_ID, now=FIXED_NOW, title="Server", render=render_record(),
        )
        report = c.validate_payload(obj, strict=True)
        self.assertTrue(report.ok, [str(i) for i in report.errors])
        self.assertEqual(eo.semantic_hash(obj["ast"]), c.semantic_hash(obj["ast"]))
        self.assertEqual(eo.format_hash(obj["ast"], obj["style"], obj["render"]),
                         c.format_hash(obj["ast"], style=obj["style"], render=obj["render"]))


from equation_editor.server import EditorHandler as _EditorHandler


class ObjectHandler(_EditorHandler):
    """EditorHandler already mixes in the object routes; keep a quiet server."""
    pass


class TestObjectRoutes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(dir=str(Path.cwd()))
        cls.settings_path = Path(cls._tmp.name) / "object-settings.json"
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), ObjectHandler)
        cls.server.quiet = True
        cls.server.object_settings = eo.ObjectSettingsStore(path=cls.settings_path)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls._tmp.cleanup()

    def request(self, method, path, body=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=15)
        headers = {"Accept": "application/json", "X-Formularly-Client": "local"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=data, headers=headers)
        response = conn.getresponse()
        raw = response.read()
        conn.close()
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:  # noqa: BLE001
            payload = {"raw": raw.decode("utf-8", "replace")}
        return response.status, payload

    def test_info_and_settings_routes(self):
        status, info = self.request("GET", "/api/objects")
        self.assertEqual(status, 200)
        self.assertTrue(info["ok"])
        self.assertEqual(info["schema"], eo.PAYLOAD_FORMAT)
        self.assertIn("POST /api/objects/update", info["routes"])
        status, health = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(health["ok"])
        status, settings = self.request("GET", "/api/objects/settings")
        self.assertEqual(status, 200)
        self.assertEqual(settings["settings"]["openMode"], "panel")
        status, saved = self.request("POST", "/api/objects/settings", {"openMode": "window", "confirmConvertToWord": False})
        self.assertEqual(status, 200)
        self.assertEqual(saved["settings"]["openMode"], "window")
        self.assertFalse(saved["settings"]["confirmConvertToWord"])
        self.assertEqual(saved["warnings"], [])
        self.assertTrue(self.settings_path.exists())
        status, reloaded = self.request("GET", "/api/objects/settings")
        self.assertEqual(reloaded["settings"]["openMode"], "window")
        status, bad = self.request("POST", "/api/objects/settings", {"settings": {"openMode": "floating", "nonsense": 1}})
        self.assertEqual(status, 200)
        self.assertEqual(bad["settings"]["openMode"], "window")
        self.assertEqual(len(bad["warnings"]), 2)

    def test_parse_build_update_duplicate_verify_routes(self):
        obj = fixture()
        status, parsed = self.request("POST", "/api/objects/parse", {"payload": obj})
        self.assertEqual(status, 200)
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["object"]["id"], FIXED_ID)
        self.assertEqual(parsed["summary"]["semantic_hash"], obj["hashes"]["semantic"])
        status, bad = self.request("POST", "/api/objects/parse", {"payload": "{broken"})
        self.assertEqual(status, 400)
        self.assertEqual(bad["error"]["code"], "invalid-json")

        status, built = self.request("POST", "/api/objects/build", {
            "ast": sample_ast(), "id": FIXED_ID, "now": FIXED_NOW, "title": "Built",
            "render": render_record(),
        })
        self.assertEqual(status, 200)
        self.assertEqual(built["object"]["id"], FIXED_ID)
        self.assertEqual(built["object"]["metadata"]["title"], "Built")

        edited_ast = json.loads(json.dumps(obj["ast"]))
        edited_ast["children"][0]["value"] = "y"
        status, updated = self.request("POST", "/api/objects/update", {
            "object": obj, "ast": edited_ast, "now": "2026-02-03T04:05:06Z", "latex": "y = 1",
        })
        self.assertEqual(status, 200)
        self.assertTrue(updated["ok"])
        self.assertTrue(updated["changed"])
        self.assertEqual(updated["object"]["rev"], 2)
        self.assertEqual(updated["object"]["latex"], "y = 1")
        self.assertTrue(eo.verify_equation_object(updated["object"])["ok"])

        status, unchanged = self.request("POST", "/api/objects/update", {"object": obj, "ast": obj["ast"]})
        self.assertEqual(status, 200)
        self.assertFalse(unchanged["changed"])
        self.assertEqual(unchanged["object"]["rev"], 1)
        status, missing = self.request("POST", "/api/objects/update", {"object": obj})
        self.assertEqual(status, 400)
        self.assertEqual(missing["error"]["code"], "missing-ast")

        status, dup = self.request("POST", "/api/objects/duplicate", {"object": obj, "id": "eq_FFFFFFFFFFFF"})
        self.assertEqual(status, 200)
        self.assertEqual(dup["object"]["id"], "eq_FFFFFFFFFFFF")
        self.assertEqual(dup["object"]["rev"], 1)
        self.assertEqual(dup["object"]["hashes"]["semantic"], obj["hashes"]["semantic"])

        status, verified = self.request("POST", "/api/objects/verify", {"object": obj})
        self.assertEqual(status, 200)
        self.assertTrue(verified["ok"])
        tampered = json.loads(json.dumps(obj))
        tampered["ast"]["children"][0]["value"] = "z"
        status, verified_bad = self.request("POST", "/api/objects/verify", {"object": tampered})
        self.assertEqual(status, 200)
        self.assertFalse(verified_bad["ok"])
        self.assertFalse(verified_bad["semantic_match"])

        status, unknown = self.request("POST", "/api/objects/nope", {})
        self.assertEqual(status, 404)
        self.assertEqual(unknown["error"]["code"], "not-found")

    def test_convert_requires_confirmation(self):
        obj = fixture()
        status, blocked = self.request("POST", "/api/objects/convert-to-word", {"object": obj})
        self.assertEqual(status, 409)
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["error"]["code"], "confirm-required")
        self.assertTrue(blocked["confirmRequired"])
        status, converted = self.request("POST", "/api/objects/convert-to-word", {"object": obj, "confirmed": True})
        self.assertEqual(status, 200)
        self.assertTrue(converted["ok"])
        self.assertTrue(converted["display"])
        self.assertIn("<m:oMathPara", converted["omml"])
        self.assertIn("<m:oMath", converted["omml"])
        self.assertEqual(converted["latex"], obj["latex"])
        self.request("POST", "/api/objects/settings", {"confirmConvertToWord": False})
        status, direct = self.request("POST", "/api/objects/convert-to-word", {"object": obj, "display": False})
        self.assertEqual(status, 200)
        self.assertTrue(direct["ok"])
        self.assertFalse(direct["display"])
        self.assertNotIn("oMathPara", direct["omml"])
        self.request("POST", "/api/objects/settings", {"confirmConvertToWord": True})


if __name__ == "__main__":
    unittest.main()
