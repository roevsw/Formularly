"""Parity checks between the Python package and the browser module.

The JavaScript module is loaded into an embedded script engine when the
optional ``quickjs`` Python package is importable; otherwise these checks are
skipped and the rest of the suite still covers the Python implementation.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import base64
import hashlib
import json
import re
import unittest

from support import ROOT, make_png, make_svg, picture_payload, sample_ast, sample_payload

from equation_editor.formularly_clipboard import (
    EquationPayload,
    build_drag_flavours,
    build_flavours,
    canonical_json,
    content_hash,
    html_clip,
    pngmeta,
    rtf_clip,
    svgmeta,
)
from equation_editor.formularly_clipboard import formats, parse_flavours

try:  # optional: only needed to execute the JavaScript module
    import quickjs  # type: ignore
except Exception:  # pragma: no cover - depends on the environment
    quickjs = None


JS_BRIDGE = r"""
function __b64(u8) { return u8 === null || u8 === undefined ? null : base64Encode(u8); }
function __unb64(s) { return s === null || s === undefined ? null : base64Decode(s); }
function __sha(text) { return sha256Hex(utf8Encode(text)); }
function __canonical(jsonText) { return canonicalJson(JSON.parse(jsonText)); }
function __hash(astJson, kind) { return contentHash(JSON.parse(astJson), kind); }
function __normaliseCanonical(payloadJson) {
  return canonicalJson(toDict(normalisePayload(JSON.parse(payloadJson))));
}
function __build(payloadJson, pngB64, svgB64, optsJson) {
  const opts = JSON.parse(optsJson || '{}');
  if (pngB64) opts.pngBytes = base64Decode(pngB64);
  if (svgB64) opts.svgBytes = base64Decode(svgB64);
  const fl = buildFlavours(JSON.parse(payloadJson), opts);
  const out = {};
  for (const k of Object.keys(fl)) out[k] = base64Encode(fl[k]);
  return JSON.stringify(out);
}
function __parse(flavoursB64Json) {
  const obj = JSON.parse(flavoursB64Json);
  const fl = {};
  for (const k of Object.keys(obj)) fl[k] = base64Decode(obj[k]);
  const r = parseFlavours(fl);
  return JSON.stringify({
    source: r.source, lossless: r.lossless, carriers: r.carriers, issues: r.issues,
    legacy: r.legacy ? r.legacy.kind : null,
    canonical: r.payload ? canonicalJson(toDict(r.payload)) : null,
  });
}
function __pngAttach(pngB64, payloadB64) {
  return base64Encode(attachPngPayload(base64Decode(pngB64), base64Decode(payloadB64)));
}
function __pngExtract(pngB64) {
  const r = extractPngPayload(base64Decode(pngB64));
  return r ? base64Encode(r) : null;
}
function __pngStrip(pngB64) { return base64Encode(stripPngPayload(base64Decode(pngB64))); }
function __svgAttach(svgText, payloadB64, mode) {
  return utf8Decode(attachSvgPayload(utf8Encode(svgText), base64Decode(payloadB64), { mode: mode || 'metadata' }));
}
function __svgExtract(svgText) {
  const r = extractSvgPayload(utf8Encode(svgText));
  return r ? base64Encode(r) : null;
}
function __htmlFragment(payloadJson, payloadB64, pngB64, svgB64) {
  return buildHtmlFragment(JSON.parse(payloadJson), base64Decode(payloadB64), {
    pngBytes: pngB64 ? base64Decode(pngB64) : null,
    svgBytes: svgB64 ? base64Decode(svgB64) : null,
  });
}
function __htmlDocument(payloadJson, payloadB64, pngB64, svgB64, markers) {
  return buildHtmlDocument(JSON.parse(payloadJson), base64Decode(payloadB64), {
    pngBytes: pngB64 ? base64Decode(pngB64) : null,
    svgBytes: svgB64 ? base64Decode(svgB64) : null,
    markers: !!markers,
  });
}
function __cfHtml(htmlText, sourceUrl) { return base64Encode(buildCfHtml(htmlText, { sourceUrl: sourceUrl || null })); }
function __parseCfHtml(b64) { return parseCfHtml(base64Decode(b64)); }
function __extractHtml(htmlText) {
  const r = extractHtmlPayload(htmlText);
  return JSON.stringify({
    payload: r.payloadBytes ? base64Encode(r.payloadBytes) : null,
    source: r.source, legacy: r.legacy, candidates: r.candidates,
  });
}
function __rtfBuild(payloadJson, payloadB64, pngB64) {
  return base64Encode(buildRtf(JSON.parse(payloadJson), base64Decode(payloadB64),
    { pngBytes: pngB64 ? base64Decode(pngB64) : null }));
}
function __rtfExtract(b64) {
  const r = extractRtfPayload(base64Decode(b64));
  return JSON.stringify({
    payload: r.payloadBytes ? base64Encode(r.payloadBytes) : null,
    source: r.source, pictPng: r.pictPng ? base64Encode(r.pictPng) : null,
  });
}
function __rtfToText(rtfText) { return rtfToText(rtfText); }
function __dragBuild(payloadJson, intent, sourceJson) {
  const fl = buildDragFlavours(JSON.parse(payloadJson), {
    intent: intent, source: JSON.parse(sourceJson || '{}'),
  });
  const out = {};
  for (const k of Object.keys(fl)) out[k] = base64Encode(fl[k]);
  return JSON.stringify(out);
}
function __adopt(payloadJson, optsJson) {
  return canonicalJson(toDict(adoptForPaste(JSON.parse(payloadJson), JSON.parse(optsJson || '{}'))));
}
function __duplicate(payloadJson, documentId) {
  return canonicalJson(toDict(duplicatePayload(JSON.parse(payloadJson), { documentId: documentId || null })));
}
function __toWindows(flavoursB64Json) {
  const obj = JSON.parse(flavoursB64Json);
  const fl = {};
  for (const k of Object.keys(obj)) fl[k] = base64Decode(obj[k]);
  const win = toWindowsClipboard(fl);
  const out = {};
  for (const k of Object.keys(win)) out[k] = base64Encode(win[k]);
  return JSON.stringify(out);
}
function __fromWindows(objJson) {
  const obj = JSON.parse(objJson);
  const win = {};
  for (const k of Object.keys(obj)) win[k] = base64Decode(obj[k]);
  const fl = fromWindowsClipboard(win);
  const out = {};
  for (const k of Object.keys(fl)) out[k] = base64Encode(fl[k]);
  return JSON.stringify(out);
}
function __toMac(flavoursB64Json) {
  const obj = JSON.parse(flavoursB64Json);
  const fl = {};
  for (const k of Object.keys(obj)) fl[k] = base64Decode(obj[k]);
  const mac = toMacPasteboard(fl);
  const out = {};
  for (const k of Object.keys(mac)) out[k] = base64Encode(mac[k]);
  return JSON.stringify(out);
}
"""


@unittest.skipUnless(quickjs is not None, "optional JavaScript engine is not installed")
class JavaScriptParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = (ROOT / "js" / "formularly-clipboard.js").read_text(encoding="utf-8")
        source = source.replace("export default ", "const __defaultExport = ")
        source = re.sub(r"^export ", "", source, flags=re.M)
        cls.ctx = quickjs.Context()
        cls.ctx.eval(source)
        cls.ctx.eval(JS_BRIDGE)

    def js(self, call: str, *args):
        return self.ctx.eval(call)(*args)

    def setUp(self):
        self.payload = sample_payload(rich=True)
        self.payload_json = json.dumps(self.payload.to_dict(), ensure_ascii=False)
        self.payload_b64 = base64.b64encode(self.payload.to_json_bytes()).decode("ascii")
        self.png = make_png(3, 2)
        self.png_b64 = base64.b64encode(self.png).decode("ascii")
        self.svg = make_svg()
        self.svg_text = self.svg.decode("utf-8")
        self.svg_b64 = base64.b64encode(self.svg).decode("ascii")

    def test_sha256_matches_hashlib(self):
        for text in ("", "abc", "x=\\frac{a}{b}", "\u2264 \u222b \U0001d465", "a" * 1000):
            self.assertEqual(self.js("__sha", text), hashlib.sha256(text.encode("utf-8")).hexdigest(), text)

    def test_canonical_json_matches(self):
        samples = [
            {"b": 1, "a": [1, 2.5, True, None, "x"], "c": {"z": "\u2264"}},
            {"width": 42.5, "height": 22.0, "baseline": 0.125, "unit": "pt"},
            {"nested": {"unicode": "\U0001d465", "empty": {}, "list": []}},
        ]
        for sample in samples:
            self.assertEqual(self.js("__canonical", json.dumps(sample, ensure_ascii=False)),
                             canonical_json(sample))

    def test_content_hash_matches(self):
        ast = sample_ast("inline", rich=True)
        self.assertEqual(self.js("__hash", json.dumps(ast, ensure_ascii=False), "inline"),
                         content_hash(ast, "inline"))

    def test_payload_normalisation_matches(self):
        self.assertEqual(self.js("__normaliseCanonical", self.payload_json), self.payload.to_json())
        data = self.payload.to_dict()
        data["size"] = {"w": 10, "h": 20.0, "depth": 3.5}
        data["custom"] = {"a": [1, 2.0]}
        py = EquationPayload.from_dict(data)
        self.assertEqual(self.js("__normaliseCanonical", json.dumps(data, ensure_ascii=False)), py.to_json())

    def test_picture_payload_normalisation_matches(self):
        raw = picture_payload()
        py = EquationPayload.from_dict(raw)
        self.assertEqual(self.js("__normaliseCanonical", json.dumps(raw, ensure_ascii=False)), py.to_json())
        self.assertEqual(py.size, {"width": 96.3, "height": 34.6, "baseline": 12.0, "unit": "pt"})
        self.assertEqual(py.extra["pictureSeal"], "c" * 64)

    def test_build_flavours_bytes_match_python(self):
        for system in ("web", "windows"):
            py = build_flavours(self.payload, png=self.png, svg=self.svg, system=system)
            js = json.loads(self.js("__build", self.payload_json, self.png_b64, self.svg_b64,
                                    json.dumps({"system": system})))
            self.assertEqual(list(js), list(py), system)
            for flavour in py:
                self.assertEqual(base64.b64decode(js[flavour]), py[flavour], (system, flavour))

    def test_build_flavours_without_pictures_matches(self):
        py = build_flavours(self.payload)
        js = json.loads(self.js("__build", self.payload_json, "", "", json.dumps({"system": "web"})))
        self.assertEqual(list(js), list(py))
        for flavour in py:
            self.assertEqual(base64.b64decode(js[flavour]), py[flavour], flavour)

    def test_python_parses_javascript_flavours(self):
        js = json.loads(self.js("__build", self.payload_json, self.png_b64, self.svg_b64,
                                json.dumps({"system": "web"})))
        report = json.loads(self.js("__parse", json.dumps(js)))
        self.assertEqual(report["canonical"], self.payload.to_json())
        self.assertEqual(report["source"], "json")
        self.assertEqual(report["issues"], [])
        expected_sources = {
            "application/x-formularly-equation+json": "json",
            "text/html": "html-meta",
            "text/rtf": "rtf-destination",
            "image/svg+xml": "svg-metadata",
            "image/png": "png-itxt",
        }
        for flavour, source in expected_sources.items():
            single = json.loads(self.js("__parse", json.dumps({flavour: js[flavour]})))
            self.assertEqual(single["canonical"], self.payload.to_json(), flavour)
            self.assertEqual(single["source"], source, flavour)
            self.assertTrue(single["lossless"], flavour)
            # The JavaScript-produced bytes are also readable by the Python module.
            parsed = parse_flavours({flavour: base64.b64decode(js[flavour])})
            self.assertEqual(parsed.payload, self.payload, flavour)

    def test_javascript_parses_python_flavours(self):
        py = build_flavours(self.payload, png=self.png, svg=self.svg)
        encoded = {k: base64.b64encode(v).decode("ascii") for k, v in py.items()}
        report = json.loads(self.js("__parse", json.dumps(encoded)))
        self.assertEqual(report["canonical"], self.payload.to_json())
        self.assertEqual(report["source"], "json")
        self.assertEqual(report["lossless"], True)
        self.assertEqual(report["issues"], [])
        for flavour in ("application/x-formularly-equation+json", "text/html", "text/rtf",
                        "image/svg+xml", "image/png"):
            single = json.loads(self.js("__parse", json.dumps({flavour: encoded[flavour]})))
            self.assertEqual(single["canonical"], self.payload.to_json(), flavour)
            self.assertTrue(single["lossless"], flavour)

    def test_png_chunk_parity(self):
        py_attached = pngmeta.attach_png_payload(self.png, self.payload.to_json_bytes())
        js_attached = base64.b64decode(self.js("__pngAttach", self.png_b64, self.payload_b64))
        self.assertEqual(js_attached, py_attached)
        self.assertIsNone(self.js("__pngExtract", self.png_b64))
        self.assertEqual(base64.b64decode(self.js("__pngExtract", base64.b64encode(py_attached).decode())),
                         self.payload.to_json_bytes())
        self.assertEqual(base64.b64decode(self.js("__pngStrip", base64.b64encode(py_attached).decode())),
                         self.png)

    def test_svg_metadata_parity(self):
        py_attached = svgmeta.attach_svg_payload(self.svg, self.payload.to_json_bytes())
        js_attached = self.js("__svgAttach", self.svg_text, self.payload_b64, "metadata").encode("utf-8")
        self.assertEqual(js_attached, py_attached)
        self.assertEqual(base64.b64decode(self.js("__svgExtract", py_attached.decode("utf-8"))),
                         self.payload.to_json_bytes())
        py_attr = svgmeta.attach_svg_payload(self.svg, self.payload.to_json_bytes(), mode="attr")
        js_attr = self.js("__svgAttach", self.svg_text, self.payload_b64, "attr").encode("utf-8")
        self.assertEqual(js_attr, py_attr)
        self_closing = '<svg xmlns="http://www.w3.org/2000/svg" width="1pt" height="1pt"/>'
        self.assertEqual(
            self.js("__svgAttach", self_closing, self.payload_b64, "metadata"),
            svgmeta.attach_svg_payload(self_closing.encode("utf-8"),
                                       self.payload.to_json_bytes()).decode("utf-8"))

    def test_html_and_cf_html_parity(self):
        py_fragment = html_clip.build_html_fragment(
            self.payload.to_dict(), self.payload.to_json_bytes(), png_bytes=self.png, svg_bytes=self.svg)
        js_fragment = self.js("__htmlFragment", self.payload_json, self.payload_b64, self.png_b64, self.svg_b64)
        self.assertEqual(js_fragment, py_fragment)

        py_doc = html_clip.build_html_document(
            self.payload.to_dict(), self.payload.to_json_bytes(), png_bytes=self.png, markers=True)
        js_doc = self.js("__htmlDocument", self.payload_json, self.payload_b64, self.png_b64, "", "1")
        self.assertEqual(js_doc, py_doc)

        py_cf = html_clip.build_cf_html(py_doc, source_url="https://example.test/e")
        js_cf = base64.b64decode(self.js("__cfHtml", py_doc, "https://example.test/e"))
        self.assertEqual(js_cf, py_cf)
        self.assertEqual(self.js("__parseCfHtml", base64.b64encode(py_cf).decode()),
                         html_clip.parse_cf_html(py_cf))
        report = json.loads(self.js("__extractHtml", py_doc))
        self.assertEqual(base64.b64decode(report["payload"]), self.payload.to_json_bytes())
        self.assertEqual(report["source"], "html-meta")

    def test_html_extraction_parity_on_fragment(self):
        fragment = html_clip.build_html_fragment(
            self.payload.to_dict(), self.payload.to_json_bytes(), png_bytes=self.png)
        report = json.loads(self.js("__extractHtml", fragment))
        self.assertEqual(report["source"], "html-attr")
        self.assertEqual(base64.b64decode(report["payload"]), self.payload.to_json_bytes())

    def test_rtf_parity(self):
        py_rtf = rtf_clip.build_rtf(self.payload.to_dict(), self.payload.to_json_bytes(), png_bytes=self.png)
        js_rtf = base64.b64decode(self.js("__rtfBuild", self.payload_json, self.payload_b64, self.png_b64))
        self.assertEqual(js_rtf, py_rtf)
        report = json.loads(self.js("__rtfExtract", base64.b64encode(py_rtf).decode()))
        self.assertEqual(report["source"], "rtf-destination")
        self.assertEqual(base64.b64decode(report["payload"]), self.payload.to_json_bytes())
        self.assertEqual(base64.b64decode(report["pictPng"]), pngmeta.attach_png_payload(
            self.png, self.payload.to_json_bytes()))

    def test_rtf_to_text_parity(self):
        sample = r"{\rtf1\ansi\uc1 {\fonttbl{\f0 Times;}}\pard caf\'e9 \{x\} \par \u8804? \tab end}"
        self.assertEqual(self.js("__rtfToText", sample), rtf_clip.rtf_to_text(sample))

    def test_drag_and_identity_parity(self):
        py_drag = build_drag_flavours(self.payload, intent="move",
                                      source={"documentId": "doc_9", "app": "Formularly"})
        js_drag = json.loads(self.js("__dragBuild", self.payload_json, "move",
                                     json.dumps({"documentId": "doc_9", "app": "Formularly"})))
        for flavour in py_drag:
            self.assertEqual(base64.b64decode(js_drag[flavour]), py_drag[flavour], flavour)
        js_dup = json.loads(self.js("__duplicate", self.payload_json, "doc_9"))
        self.assertNotEqual(js_dup["id"], self.payload.id)
        self.assertEqual(js_dup["rev"], 1)
        self.assertEqual(js_dup["lineage"]["sourceId"], self.payload.id)
        py_dup = self.payload.duplicate(document_id="doc_9")
        self.assertEqual(js_dup["sha256"], py_dup.sha256)
        js_adopt = json.loads(self.js("__adopt", self.payload_json,
                                      json.dumps({"documentId": "doc_a", "mode": "copy"})))
        self.assertEqual(js_adopt["rev"], 1)
        self.assertNotEqual(js_adopt["id"], self.payload.id)
        self.assertEqual(js_adopt["lineage"]["sourceId"], self.payload.id)
        js_move = json.loads(self.js("__adopt", self.payload_json,
                                     json.dumps({"documentId": "doc_a", "mode": "move",
                                                 "sourceDocumentId": "doc_a"})))
        self.assertEqual(js_move["id"], self.payload.id)
        self.assertEqual(js_move["rev"], self.payload.rev)

    def test_platform_maps_parity(self):
        py = build_flavours(self.payload, png=self.png, svg=self.svg)
        encoded = {k: base64.b64encode(v).decode("ascii") for k, v in py.items()}
        win_py = formats.to_windows_clipboard(py)
        win_js = {k: base64.b64decode(v) for k, v in json.loads(self.js("__toWindows", json.dumps(encoded))).items()}
        self.assertEqual(set(win_js), set(win_py))
        for name in win_py:
            self.assertEqual(win_js[name], win_py[name], name)
        back_js = json.loads(self.js("__fromWindows", json.dumps(
            {k: base64.b64encode(v).decode("ascii") for k, v in win_py.items()})))
        self.assertIn(formats.MIME_JSON, {formats.normalise_flavour_name(k) for k in back_js})
        self.assertEqual(base64.b64decode(back_js[formats.MIME_JSON]), self.payload.to_json_bytes())
        mac_js = json.loads(self.js("__toMac", json.dumps(encoded)))
        mac_py = formats.to_macos_pasteboard(py)
        self.assertEqual(set(mac_js), set(mac_py))
        for name in mac_py:
            self.assertEqual(base64.b64decode(mac_js[name]), mac_py[name], name)


if __name__ == "__main__":
    unittest.main()
