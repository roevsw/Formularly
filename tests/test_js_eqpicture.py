"""Browser checks for js/eqpicture.js against the Python eqpic package."""
from __future__ import annotations

import base64
import hashlib
import json
import sys
import unittest
from pathlib import Path

try:
    import pytest
except ImportError:  # pragma: no cover - only when the test requirements are missing
    pytest = None
if pytest is None:
    raise unittest.SkipTest(
        "pytest is not installed; install the development requirements (requirements-dev.txt) to run the picture suite"
    )

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from equation_editor.eqpic import (  # noqa: E402
    PNG_KEYWORD,
    PNG_METRICS_KEYWORD,
    PNG_SOFTWARE_KEYWORD,
    canonical_json,
    decode_rgba,
    encode_rgba_png,
    parse_png,
    payload_from_png,
    payload_from_svg,
    render_picture,
)
from equation_editor.eqpic.schema import RenderMetrics  # noqa: E402

JS_FILE = REPO_ROOT / "app" / "js" / "core" / "eqpicture.js"


def _record(ast):
    return {
        "id": "eq_JS0000000001", "kind": "display", "ast": ast,
        "latex": "x^2+1", "style": {"font_size": 12}, "numbering": None,
        "rev": 2, "source": "editor", "semantic_hash": "", "format_hash": "",
        "created": "2026-01-01T00:00:00Z", "updated": "2026-01-01T00:00:00Z",
        "anchor": {}, "assets": {}, "extra": {"title": "Sample"},
    }


def _ast():
    return {
        "version": 1, "type": "math", "style": "display",
        "children": [
            {"type": "char", "value": "x", "role": "variable"},
            {"type": "template", "template": "scripts", "slots": [
                [], [{"type": "char", "value": "2", "role": "number"}]]},
            {"type": "char", "value": "+", "role": "operator"},
            {"type": "char", "value": "1", "role": "number"},
        ],
    }


@pytest.fixture(scope="module")
def page():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        pg = browser.new_page()
        pg.set_content("<!doctype html><html><body></body></html>")
        source = JS_FILE.read_text(encoding="utf-8")
        pg.evaluate(
            """async (source) => {
                const url = URL.createObjectURL(new Blob([source], {type: 'text/javascript'}));
                window.__eqpic = await import(url);
            }""",
            source,
        )
        yield pg
        browser.close()


def test_js_canonical_json_matches_python(page):
    sample = {
        "b": 12.0, "a": [1.5, 0.0, -0.0, 1e-07, 103.9248], "c": "x±y",
        "nested": {"z": True, "m": None, "k": {"y": 0.0001, "x": 2.5}},
    }
    js = page.evaluate("(v) => window.__eqpic.canonicalJson(v)", sample)
    assert js == canonical_json(sample)


def test_js_metrics_match_python(page):
    py = RenderMetrics.from_box(96.0, 23.0, 12.0, font_size_pt=1.0, dpi=96).to_dict()
    js = page.evaluate("() => window.__eqpic.metricsFromBox(96, 23, 12, {fontSizePt: 1, dpi: 96})")
    assert js == py
    py2 = RenderMetrics.from_box(8.5, 2.2, 0.7, font_size_pt=12.0, dpi=300,
                                 padding_em=0.1, color="#123456").to_dict()
    js2 = page.evaluate(
        "() => window.__eqpic.metricsFromBox(8.5, 2.2, 0.7, "
        "{fontSizePt: 12, dpi: 300, paddingEm: 0.1, color: '#123456'})")
    assert js2 == py2


def test_js_sha256_and_payload_match_python(page):
    text = canonical_json({"a": [1, 2, 3], "b": "±"})
    js_hash = page.evaluate("(t) => window.__eqpic.sha256Hex(t)", text)
    assert js_hash == hashlib.sha256(text.encode("utf-8")).hexdigest()

    ast = _ast()
    rec = _record(ast)
    pic = render_picture(record=rec, dpi=150, metadata={"title": "Sample", "lang": "en"})
    py_payload = pic.payload.to_dict()
    js_payload = page.evaluate(
        """async ({rec, render, metadata}) => {
            const m = window.__eqpic;
            const payload = await m.buildPayload({
                id: rec.id, rev: rec.rev, kind: rec.kind, ast: rec.ast,
                latex: rec.latex, style: rec.style, numbering: rec.numbering,
                source: rec.source, created: rec.created, updated: rec.updated,
                semantic_hash: rec.semantic_hash, format_hash: rec.format_hash,
                anchor: rec.anchor, assets: rec.assets, extra: rec.extra,
                metadata, render,
            });
            await m.validatePayload(payload);
            return payload;
        }""",
        {"rec": rec, "render": py_payload["render"], "metadata": py_payload["metadata"]},
    )
    assert canonical_json(js_payload) == canonical_json(py_payload)
    assert js_payload["sha256"] == pic.payload.sha256

    bad = dict(js_payload)
    bad["rev"] = 9
    with pytest.raises(Exception):
        page.evaluate("(p) => window.__eqpic.validatePayload(p)", bad)


def test_js_svg_embedding_roundtrips_with_python(page):
    pic = render_picture(record=_record(_ast()), dpi=150)
    # Strip the metadata element and root attributes to make a bare SVG.
    bare = pic.svg.decode("utf-8")
    start = bare.index("  <metadata")
    end = bare.index("</metadata>") + len("</metadata>\n")
    bare = bare[:start] + bare[end:]
    payload = pic.payload.to_dict()
    embedded = page.evaluate(
        "({svg, payload}) => window.__eqpic.embedSvgPayload(svg, payload)",
        {"svg": bare, "payload": payload},
    )
    assert payload_from_svg(embedded).to_json() == pic.payload.to_json()
    js_read = page.evaluate("(svg) => window.__eqpic.readSvgPayload(svg)", embedded)
    assert canonical_json(js_read) == canonical_json(payload)
    # Embedding twice replaces rather than duplicates.
    again = page.evaluate(
        "({svg, payload}) => window.__eqpic.embedSvgPayload(svg, payload)",
        {"svg": embedded, "payload": payload},
    )
    assert again.count("<metadata id=\"formularly-equation\">") == 1


def test_js_png_chunks_match_python_bytes(page):
    pic = render_picture(record=_record(_ast()), dpi=150)
    payload = pic.payload.to_dict()
    w, h, rgba = decode_rgba(pic.png)
    plain = encode_rgba_png(w, h, bytes(rgba))
    raw_b64 = base64.b64encode(plain).decode("ascii")
    out_b64 = page.evaluate(
        """({raw, payload}) => {
            const m = window.__eqpic;
            const bin = atob(raw);
            const bytes = new Uint8Array(bin.length);
            for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
            const embedded = m.embedPayloadInPng(bytes, payload);
            const back = m.readPngPayload(embedded);
            if (m.canonicalJson(back) !== m.canonicalJson(payload)) throw new Error('payload mismatch');
            let text = '';
            for (const b of embedded) text += String.fromCharCode(b);
            return btoa(text);
        }""",
        {"raw": raw_b64, "payload": payload},
    )
    js_png = base64.b64decode(out_b64)
    py_png = encode_rgba_png(
        w, h, bytes(rgba),
        text=[(PNG_SOFTWARE_KEYWORD, "Formularly 0.4.1.0"),
              (PNG_METRICS_KEYWORD, RenderMetrics.from_dict(payload["render"]).metrics_chunk_text())],
        itxt=[(PNG_KEYWORD, canonical_json(payload))],
    )
    assert js_png == py_png
    assert payload_from_png(js_png, verify_image=True).sha256 == pic.payload.sha256
    info = parse_png(js_png)
    assert (info.width, info.height) == (pic.px_width, pic.px_height)
