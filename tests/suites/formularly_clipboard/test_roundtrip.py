"""Cross-flavour round trips, identity policy and legacy fallbacks."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import copy
import json
import unittest

from support import make_png, make_svg, sample_ast, sample_payload

from equation_editor.formularly_clipboard import (
    EquationPayload,
    adopt_for_paste,
    build_drag_flavours,
    build_flavours,
    build_windows_payload,
    fingerprints,
    flavours_from_wire,
    flavours_to_wire,
    formats,
    html_clip,
    merge_incoming,
    parse_drop,
    parse_flavours,
    pngmeta,
    rekey_duplicate,
    rtf_clip,
    svgmeta,
)


class FlavourRoundTripTests(unittest.TestCase):
    def setUp(self):
        self.payload = sample_payload(rich=True)
        self.png = make_png()
        self.svg = make_svg()
        self.flavours = build_flavours(self.payload, png=self.png, svg=self.svg)

    def test_every_lossless_flavour_roundtrips_alone(self):
        lossless = [
            formats.MIME_JSON, formats.MIME_HTML, formats.MIME_RTF,
            formats.MIME_SVG, formats.MIME_PNG,
        ]
        for flavour in lossless:
            self.assertIn(flavour, self.flavours)
            parsed = parse_flavours({flavour: self.flavours[flavour]})
            self.assertEqual(parsed.payload, self.payload, flavour)
            self.assertTrue(parsed.lossless, flavour)
            self.assertEqual(parsed.issues, [], flavour)

    def test_editor_alias_carries_the_ast(self):
        parsed = parse_flavours({formats.MIME_EDITOR_JSON: self.flavours[formats.MIME_EDITOR_JSON]})
        self.assertEqual(parsed.payload.ast, self.payload.ast)
        self.assertEqual(parsed.payload.kind, self.payload.kind)
        self.assertEqual(parsed.payload.sha256, self.payload.sha256)
        self.assertEqual(parsed.source, "editor-json")

    def test_plain_and_latex_are_legacy_flavours(self):
        latex = parse_flavours({formats.MIME_LATEX: self.flavours[formats.MIME_LATEX]})
        self.assertIsNone(latex.payload)
        self.assertEqual(latex.legacy["kind"], "latex")
        self.assertFalse(latex.lossless)
        plain = parse_flavours({formats.MIME_PLAIN: self.flavours[formats.MIME_PLAIN]})
        self.assertIsNone(plain.payload)
        self.assertIn(plain.legacy["kind"], ("latex", "text"))

    def test_all_flavours_together_pick_the_json_carrier(self):
        parsed = parse_flavours(self.flavours)
        self.assertEqual(parsed.payload, self.payload)
        self.assertEqual(parsed.source, "json")
        self.assertIn("json", parsed.carriers)
        self.assertIn("html-meta", parsed.carriers)
        self.assertIn("rtf-destination", parsed.carriers)
        self.assertIn("svg-metadata", parsed.carriers)
        self.assertIn("png-itxt", parsed.carriers)
        self.assertEqual(parsed.issues, [])

    def test_priority_when_higher_flavours_are_absent(self):
        cases = [
            (formats.MIME_JSON, "json"),
            (formats.MIME_HTML, "html-meta"),
            (formats.MIME_RTF, "rtf-destination"),
            (formats.MIME_SVG, "svg-metadata"),
            (formats.MIME_PNG, "png-itxt"),
        ]
        remaining = dict(self.flavours)
        for flavour, source in cases:
            parsed = parse_flavours(remaining)
            self.assertEqual(parsed.source, source)
            self.assertEqual(parsed.payload, self.payload)
            remaining.pop(flavour, None)

    def test_build_is_deterministic(self):
        again = build_flavours(self.payload, png=self.png, svg=self.svg)
        self.assertEqual(list(again), list(self.flavours))
        for flavour in self.flavours:
            self.assertEqual(again[flavour], self.flavours[flavour], flavour)

    def test_png_only_clipboard(self):
        only_png = {formats.MIME_PNG: self.flavours[formats.MIME_PNG]}
        self.assertEqual(parse_flavours(only_png).payload, self.payload)

    def test_display_equation_keeps_kind(self):
        display = sample_payload("display", rich=True)
        flavours = build_flavours(display, png=self.png, svg=self.svg)
        parsed = parse_flavours(flavours)
        self.assertEqual(parsed.payload.kind, "display")
        self.assertEqual(parsed.payload, display)
        html = flavours[formats.MIME_HTML].decode("utf-8")
        self.assertIn("formularly-equation-display", html)
        rtf = flavours[formats.MIME_RTF].decode("ascii")
        self.assertIn("\\pard\\plain\\qc", rtf)

    def test_unknown_payload_fields_survive_every_carrier(self):
        payload = sample_payload()
        payload.extra["customFlag"] = {"nested": [1, 2.5, "\u03b2"]}
        flavours = build_flavours(payload, png=self.png, svg=self.svg)
        for flavour in (formats.MIME_JSON, formats.MIME_HTML, formats.MIME_RTF,
                        formats.MIME_SVG, formats.MIME_PNG):
            parsed = parse_flavours({flavour: flavours[flavour]})
            self.assertEqual(parsed.payload.to_dict()["customFlag"], {"nested": [1, 2.5, "\u03b2"]})
            self.assertEqual(parsed.payload, payload)

    def test_html_from_a_browser_roundtrips(self):
        html = html_clip.build_html_document(
            self.payload.to_dict(), self.payload.to_json_bytes(), png_bytes=self.png)
        parsed = parse_flavours({formats.MIME_HTML: html.encode("utf-8")})
        self.assertEqual(parsed.payload, self.payload)

    def test_windows_platform_roundtrip(self):
        win = build_windows_payload(self.payload, png=self.png, svg=self.svg)
        parsed = parse_flavours(win, platform="windows")
        self.assertEqual(parsed.payload, self.payload)

    def test_drag_descriptor(self):
        flavours = build_drag_flavours(
            self.payload, intent="move", png=self.png,
            source={"app": "Formularly", "documentId": "doc_9", "elementId": "eq_ABC123456789"})
        parsed = parse_drop(flavours)
        self.assertEqual(parsed.payload, self.payload)
        self.assertEqual(parsed.intent, "move")
        self.assertEqual(parsed.drag_source["documentId"], "doc_9")
        self.assertIn("drag", parsed.carriers)

    def test_drag_descriptor_alone(self):
        flavours = build_drag_flavours(self.payload, intent="copy")
        parsed = parse_drop({formats.MIME_DRAG: flavours[formats.MIME_DRAG]})
        self.assertEqual(parsed.payload, self.payload)
        self.assertEqual(parsed.intent, "copy")
        self.assertEqual(parsed.source, "drag")

    def test_conflicting_carriers_are_reported(self):
        other = sample_payload().bump()
        other.metadata["title"] = "Different"
        conflicting = dict(self.flavours)
        conflicting[formats.MIME_HTML] = html_clip.build_html_document(
            other.to_dict(), other.to_json_bytes(), png_bytes=self.png).encode("utf-8")
        parsed = parse_flavours(conflicting)
        self.assertEqual(parsed.payload, self.payload)
        self.assertTrue(any(issue.startswith("conflicting payload in ") for issue in parsed.issues))

    def test_malformed_flavours_do_not_raise(self):
        parsed = parse_flavours({
            formats.MIME_JSON: b"{not json",
            formats.MIME_HTML: b"<html><body>plain</body></html>",
            formats.MIME_RTF: b"{\\rtf1 broken",
            formats.MIME_PNG: b"not a png",
            formats.MIME_SVG: b"<svg>",
        })
        self.assertIsNone(parsed.payload)
        self.assertTrue(parsed.issues)
        self.assertIsNone(parse_flavours({}).payload)

    def test_string_values_are_accepted(self):
        text = self.payload.to_json()
        parsed = parse_flavours({formats.MIME_JSON: text})
        self.assertEqual(parsed.payload, self.payload)

    def test_fingerprints(self):
        prints = fingerprints(self.flavours)
        for flavour in (formats.MIME_JSON, formats.MIME_HTML, formats.MIME_RTF,
                        formats.MIME_SVG, formats.MIME_PNG):
            self.assertEqual(prints[flavour], self.payload.sha256)

    def test_wire_transport_roundtrip(self):
        wire = flavours_to_wire(self.flavours)
        self.assertEqual(list(wire), list(self.flavours))
        for flavour, entry in wire.items():
            self.assertEqual(entry["bytes"], len(self.flavours[flavour]))
        restored = flavours_from_wire(wire)
        self.assertEqual(restored, dict(self.flavours))
        parsed = parse_flavours(restored)
        self.assertEqual(parsed.payload, self.payload)
        self.assertEqual(flavours_from_wire({"text/plain": "x^2"})[formats.MIME_PLAIN], b"x^2")


class PasteIdentityTests(unittest.TestCase):
    def setUp(self):
        self.payload = sample_payload()

    def test_copy_rekeys_with_lineage(self):
        pasted = adopt_for_paste(self.payload, document_id="doc_a", mode="copy")
        self.assertNotEqual(pasted.id, self.payload.id)
        self.assertEqual(pasted.rev, 1)
        self.assertEqual(pasted.sha256, self.payload.sha256)
        self.assertEqual(pasted.extra["lineage"]["sourceId"], self.payload.id)

    def test_move_within_same_document_keeps_identity(self):
        moved = adopt_for_paste(self.payload, document_id="doc_a", mode="move",
                                source_document_id="doc_a")
        self.assertEqual(moved.id, self.payload.id)
        self.assertEqual(moved.rev, self.payload.rev)
        self.assertNotIn("lineage", moved.extra)

    def test_move_between_documents_rekeys(self):
        moved = adopt_for_paste(self.payload, document_id="doc_b", mode="move",
                                source_document_id="doc_a")
        self.assertNotEqual(moved.id, self.payload.id)
        self.assertEqual(moved.extra["lineage"]["sourceId"], self.payload.id)

    def test_copy_within_same_document_rekeys_unless_identity_kept(self):
        pasted = adopt_for_paste(self.payload, document_id="doc_a", mode="copy",
                                 source_document_id="doc_a")
        self.assertNotEqual(pasted.id, self.payload.id)
        kept = adopt_for_paste(self.payload, document_id="doc_a", mode="copy", keep_identity=True)
        self.assertEqual(kept.id, self.payload.id)

    def test_invalid_mode_raises(self):
        with self.assertRaises(ValueError):
            adopt_for_paste(self.payload, document_id="doc_a", mode="teleport")

    def test_rekey_duplicate(self):
        dup = rekey_duplicate(self.payload, document_id="doc_a")
        self.assertNotEqual(dup.id, self.payload.id)
        self.assertEqual(dup.rev, 1)

    def test_merge_incoming(self):
        payload = self.payload
        edited_ast = copy.deepcopy(payload.ast)
        edited_ast["children"][0]["value"] = "y"
        newer = payload.with_ast(edited_ast)
        chosen, status = merge_incoming(payload, newer)
        self.assertEqual(status, "incoming_newer")
        self.assertEqual(chosen.sha256, newer.sha256)
        chosen, status = merge_incoming(newer, payload)
        self.assertEqual(status, "local_newer")
        self.assertEqual(chosen.sha256, newer.sha256)
        chosen, status = merge_incoming(payload, payload)
        self.assertEqual(status, "unchanged")
        local = payload.copy()
        local.rev = newer.rev
        local.ast = copy.deepcopy(edited_ast)
        local.ast["children"][0]["value"] = "z"
        local.sha256 = payload.with_ast(local.ast).sha256
        conflict, status = merge_incoming(local, newer, prefer_incoming=False)
        self.assertEqual(status, "conflict")
        self.assertEqual(conflict.sha256, local.sha256)
        conflict, status = merge_incoming(local, newer, prefer_incoming=True)
        self.assertEqual(conflict.sha256, newer.sha256)


class LegacyFallbackTests(unittest.TestCase):
    def test_omml_reported_without_converter(self):
        parsed = parse_flavours({formats.MIME_OMML: b"<m:oMath xmlns:m='x'><m:r/></m:oMath>"})
        self.assertIsNone(parsed.payload)
        self.assertFalse(parsed.lossless)
        self.assertEqual(parsed.legacy["kind"], "omml")
        self.assertIn(b"oMath", parsed.legacy["data"])

    def test_omml_converter_hook(self):
        def convert(raw):
            self.assertIn(b"oMath", raw)
            return sample_ast("display")

        parsed = parse_flavours(
            {formats.MIME_OMML: b"<m:oMath xmlns:m='x'><m:r/></m:oMath>"},
            converters={"omml": convert})
        self.assertIsNotNone(parsed.payload)
        self.assertFalse(parsed.lossless)
        self.assertEqual(parsed.source, "legacy-omml")
        self.assertEqual(parsed.payload.kind, "display")
        self.assertEqual(parsed.payload.metadata["convertedFrom"], "omml")
        self.assertTrue(any("converted from legacy omml" in issue for issue in parsed.issues))

    def test_latex_converter_receives_text(self):
        seen = {}

        def convert(text):
            seen["text"] = text
            return sample_ast("inline")

        parsed = parse_flavours({formats.MIME_LATEX: b"x^2 + y^2"}, converters={"latex": convert})
        self.assertEqual(seen["text"], "x^2 + y^2")
        self.assertEqual(parsed.source, "legacy-latex")
        self.assertEqual(parsed.payload.kind, "inline")

    def test_converter_failure_is_reported(self):
        def broken(raw):
            raise RuntimeError("bad equation")

        parsed = parse_flavours({formats.MIME_OMML: b"<m:oMath/>"}, converters={"omml": broken})
        self.assertIsNone(parsed.payload)
        self.assertEqual(parsed.legacy["kind"], "omml")
        self.assertTrue(any("converter failed" in issue for issue in parsed.issues))

    def test_html_mathml_is_legacy(self):
        parsed = parse_flavours({formats.MIME_HTML: b"<html><body><math><mi>x</mi></math></body></html>"})
        self.assertIsNone(parsed.payload)
        self.assertEqual(parsed.legacy["kind"], "mathml")

    def test_eqe_document_on_clipboard(self):
        doc = sample_payload().to_eqe()
        parsed = parse_flavours({formats.MIME_JSON: json.dumps(doc).encode("utf-8")})
        self.assertEqual(parsed.payload.ast, doc["ast"])
        self.assertEqual(parsed.payload.latex, doc["latex"])
        self.assertEqual(parsed.payload.metadata["title"], doc["title"])

    def test_bare_ast_on_clipboard(self):
        ast = sample_ast("display")
        parsed = parse_flavours({formats.MIME_JSON: json.dumps(ast).encode("utf-8")})
        self.assertEqual(parsed.payload.ast, ast)
        self.assertEqual(parsed.payload.kind, "display")

    def test_sidecar_record_on_clipboard(self):
        record = sample_payload().to_record()
        parsed = parse_flavours({formats.MIME_JSON: json.dumps(record).encode("utf-8")})
        self.assertEqual(parsed.payload.ast, record["ast"])
        self.assertEqual(parsed.payload.rev, record["rev"])


if __name__ == "__main__":
    unittest.main()
