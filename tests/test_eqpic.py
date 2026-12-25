"""Tests for lossless Formularly equation pictures (SVG + payload PNG)."""
from __future__ import annotations

import io
import json
import os
import struct
import subprocess
import sys
import unittest
import zipfile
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
    PNG_SIGNATURE,
    PayloadError,
    PicturePayload,
    RenderMetrics,
    canonical_json,
    decode_rgba,
    encode_rgba_png,
    new_equation_id,
    parse_png,
    payload_from_svg,
    payload_to_record,
    render_picture,
    rerender_picture,
    round_half_up,
    validate_payload_dict,
)
from equation_editor.eqpic.extract import (  # noqa: E402
    payload_from_bytes,
    payload_from_png,
    reconcile_package,
    scan_package,
)
from equation_editor.eqpic.paint import render_box_alpha  # noqa: E402
from equation_editor.eqpic.pngcodec import PNGError, make_chunk, read_png_text  # noqa: E402
from equation_editor.eqpic import raster  # noqa: E402
from equation_editor.eqpic.svg import svg_size_pt  # noqa: E402

SAMPLE = REPO_ROOT / "examples" / "quadratic-formula.eqe"


def sample_ast() -> dict:
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    ast = data["ast"]

    def clean(node):
        if isinstance(node, dict):
            return {k: (v.replace("\u00c2\u00b1", "\u00b1") if isinstance(v, str) else clean(v))
                    for k, v in node.items()}
        if isinstance(node, list):
            return [clean(v) for v in node]
        return node

    return clean(ast)


def simple_ast(expr: str = "x^2+1") -> dict:
    """A small clean AST (superscript, plus, digits) independent of samples."""
    children = []
    i = 0
    while i < len(expr):
        ch = expr[i]
        if i + 2 < len(expr) and expr[i + 1] == "^":
            children.append({"type": "char", "value": ch, "role": "variable"})
            children.append({"type": "template", "template": "scripts", "slots": [
                [],
                [{"type": "char", "value": expr[i + 2], "role": "number"}],
            ]})
            i += 3
            continue
        role = "number" if ch.isdigit() else ("operator" if ch in "+-=" else "variable")
        children.append({"type": "char", "value": ch, "role": role})
        i += 1
    return {"version": 1, "type": "math", "style": "display", "children": children}


def base_record(eq_id: str = "eq_TEST00000001", rev: int = 1, ast: dict | None = None,
                kind: str = "display") -> dict:
    return {
        "id": eq_id, "kind": kind, "ast": ast if ast is not None else sample_ast(),
        "latex": "x^2+1", "style": {"font_size": 12}, "numbering": None,
        "rev": rev, "source": "editor", "semantic_hash": "sem-" + str(rev),
        "format_hash": "fmt-" + str(rev), "created": "2026-01-01T00:00:00Z",
        "updated": "2026-01-02T00:00:00Z", "anchor": {"paragraph": 2},
        "assets": {}, "extra": {"title": "Sample", "description": "x squared plus one"},
    }


def customxml_bytes(records: list[dict]) -> bytes:
    def esc(text: str) -> str:
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    parts = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
             '<meq:equations xmlns:meq="urn:openmath:eq:1" version="1" generator="eqbridge">']
    for rec in records:
        parts.append(
            f'<meq:equation id="{rec["id"]}" kind="{rec.get("kind", "display")}" '
            f'rev="{rec.get("rev", 1)}" source="{rec.get("source", "editor")}" '
            f'created="{rec.get("created", "")}" updated="{rec.get("updated", "")}">'
        )
        parts.append(
            f'<meq:hashes semantic="{rec.get("semantic_hash", "")}" '
            f'format="{rec.get("format_hash", "")}"/>'
        )
        parts.append(f'<meq:ast><![CDATA[{canonical_json(rec.get("ast") or {})}]]></meq:ast>')
        parts.append(f'<meq:latex>{esc(rec.get("latex") or "")}</meq:latex>')
        parts.append(f'<meq:style><![CDATA[{canonical_json(rec.get("style") or {})}]]></meq:style>')
        if rec.get("numbering") is not None:
            parts.append(f'<meq:numbering><![CDATA[{canonical_json(rec["numbering"])}]]></meq:numbering>')
        parts.append(f'<meq:anchor><![CDATA[{canonical_json(rec.get("anchor") or {})}]]></meq:anchor>')
        parts.append(f'<meq:extra><![CDATA[{canonical_json(rec.get("extra") or {})}]]></meq:extra>')
        parts.append("</meq:equation>")
    parts.append("</meq:equations>")
    return "".join(parts).encode("utf-8")


def make_package(tmp_path: Path, name: str, *, media: dict[str, bytes] | None = None,
                 records: list[dict] | None = None,
                 extra_media: dict[str, bytes] | None = None) -> Path:
    path = tmp_path / name
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                    '<Default Extension="png" ContentType="image/png"/>'
                    '<Default Extension="svg" ContentType="image/svg+xml"/>'
                    '<Default Extension="xml" ContentType="application/xml"/>'
                    '</Types>')
        zf.writestr("word/document.xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                    '<w:body/></w:document>')
        for part, data in (media or {}).items():
            zf.writestr(part, data)
        for part, data in (extra_media or {}).items():
            zf.writestr(part, data)
        if records:
            zf.writestr("customXml/item1.xml", customxml_bytes(records))
    return path


# ---------------------------------------------------------------------------
# Metrics and payload
# ---------------------------------------------------------------------------
def test_metrics_match_measured_reference_numbers():
    m = RenderMetrics.from_box(96.0, 23.0, 12.0, font_size_pt=1.0, dpi=96)
    assert m.width_pt == 96.0 and m.height_pt == 35.0 and m.depth_pt == 12.0
    assert m.baseline_from_top_pt == 23.0
    assert m.position_halfpoints == -24
    assert m.baseline_record_16ths == 192
    assert (m.width_twips, m.height_twips) == (1920, 700)
    assert (m.width_emu, m.height_emu) == (1219200, 444500)
    assert (m.px_width, m.px_height) == (128, 47)
    blank = RenderMetrics.from_box(9.0, 12.0, 2.0, font_size_pt=1.0, dpi=96)
    assert blank.position_halfpoints == -4
    assert blank.baseline_record_16ths == 32
    assert blank.width_emu == 114300 and blank.height_emu == 177800
    # Deterministic half-up rounding at .5 boundaries
    assert round_half_up(0.5) == 1 and round_half_up(2.5) == 3
    half = RenderMetrics.from_box(10.0, 10.0, 12.25, font_size_pt=1.0, dpi=72)
    assert half.position_halfpoints == -25
    assert RenderMetrics.from_dict(m.to_dict()).to_dict() == m.to_dict()


def test_metrics_validation_rejects_inconsistent_values():
    m = RenderMetrics.from_box(10.0, 4.0, 2.0, font_size_pt=12.0, dpi=96)
    data = m.to_dict()
    data["position_halfpoints"] = 99
    with pytest.raises(PayloadError):
        RenderMetrics.from_dict(data)
    data = m.to_dict()
    data["px_width"] += 1
    with pytest.raises(PayloadError):
        RenderMetrics.from_dict(data)
    data = m.to_dict()
    data["depth_pt"] = -1.0
    with pytest.raises(PayloadError):
        RenderMetrics.from_dict(data)


def test_payload_canonical_encoding_and_hash_validation():
    assert canonical_json({"b": 12.0, "a": [1.5, 0.0, -0.0, 1e-07], "c": "±"}) == (
        '{"a":[1.5,0,0,0.0000001],"b":12,"c":"±"}'
    )
    pic = render_picture(ast=sample_ast(), record=base_record(rev=3), dpi=150)
    payload = pic.payload
    data = payload.to_dict()
    assert data["schema"] == "formularly.equation.picture/1"
    assert data["format"] == "formularly-equation"
    assert data["rev"] == 3 and data["id"] == "eq_TEST00000001"
    assert data["ast_sha256"] == payload.ast_sha256 and len(data["ast_sha256"]) == 64
    validate_payload_dict(data)
    roundtrip = PicturePayload.from_json_bytes(payload.to_json_bytes())
    assert roundtrip.to_json() == payload.to_json()
    # Any content change without a new digest must be rejected.
    tampered = json.loads(payload.to_json())
    tampered["ast"]["children"][0]["value"] = "y"
    with pytest.raises(PayloadError):
        PicturePayload.from_dict(tampered)
    tampered = json.loads(payload.to_json())
    tampered["rev"] = 4
    with pytest.raises(PayloadError):
        PicturePayload.from_dict(tampered)
    tampered = json.loads(payload.to_json())
    tampered["schema"] = "formularly.equation.picture/2"
    with pytest.raises(PayloadError):
        PicturePayload.from_dict(tampered)


def test_payload_requires_ast_when_requested():
    pic = render_picture(latex="x+1", id="eq_LATEX0000001", dpi=120)
    assert pic.payload.ast is None and pic.payload.ast_sha256 == ""
    assert payload_from_png(pic.png).id == "eq_LATEX0000001"
    with pytest.raises(PayloadError):
        payload_from_png(pic.png, require_ast=True)


def test_record_payload_roundtrip_preserves_fields():
    rec = base_record(eq_id="eq_ROUND0000001", rev=7)
    rec["numbering"] = {"display": "(1)", "enabled": True, "seq": "Equation", "value": 1}
    rec["assets"] = {"png": "word/media/eq_1.png"}
    pic = render_picture(record=rec, dpi=120)
    back = payload_to_record(pic.payload)
    for key in ("id", "kind", "ast", "latex", "style", "numbering", "rev",
                "source", "semantic_hash", "format_hash", "created", "updated",
                "anchor", "assets", "extra"):
        assert back[key] == rec[key], key
    assert pic.payload.metadata["title"] == "Sample"
    assert pic.payload.metadata["description"] == "x squared plus one"


def test_rerender_bumps_revision_and_keeps_identity():
    first = render_picture(record=base_record(rev=2), dpi=120)
    second = rerender_picture(first.payload, bump_revision=True, dpi=150)
    assert second.payload.id == first.payload.id
    assert second.payload.rev == 3
    assert second.payload.ast_sha256 == first.payload.ast_sha256
    assert second.payload.metrics.dpi == 150
    assert payload_from_png(second.png).rev == 3


# ---------------------------------------------------------------------------
# PNG codec
# ---------------------------------------------------------------------------
def test_png_codec_roundtrip_chunks_and_validation():
    w, h = 7, 5
    pixels = bytes((i * 7) % 256 for i in range(w * h * 4))
    png = encode_rgba_png(w, h, pixels,
                          text=[("Software", "Formularly 0.4.1.0"),
                                (PNG_METRICS_KEYWORD, '{"dpi":96}')],
                          itxt=[(PNG_KEYWORD, '{"value":"x±1"}')])
    assert png.startswith(PNG_SIGNATURE)
    info = parse_png(png)
    assert (info.width, info.height, info.color_type, info.bit_depth) == (w, h, 6, 8)
    assert info.text["Software"] == "Formularly 0.4.1.0"
    assert info.itxt[PNG_KEYWORD] == '{"value":"x±1"}'
    dw, dh, decoded = decode_rgba(png)
    assert (dw, dh) == (w, h) and bytes(decoded) == pixels
    # CRC corruption is detected.
    broken = bytearray(png)
    broken[len(PNG_SIGNATURE) + 12] ^= 0xFF
    with pytest.raises(PNGError):
        parse_png(bytes(broken))
    with pytest.raises(PNGError):
        encode_rgba_png(2, 2, b"\x00" * 3)


def test_png_is_readable_by_pillow_when_installed():
    pil = pytest.importorskip("PIL.Image")
    pic = render_picture(ast=simple_ast(), id="eq_PIL000000001", dpi=150)
    im = pil.open(io.BytesIO(pic.png))
    im.load()
    assert im.size == (pic.px_width, pic.px_height)
    assert im.mode == "RGBA"
    assert im.getextrema()[3][0] == 0  # transparent background exists
    assert im.getextrema()[3][1] == 255


# ---------------------------------------------------------------------------
# Rendering: SVG + PNG + payload
# ---------------------------------------------------------------------------
def test_render_quadratic_svg_and_png_carry_same_payload():
    pic = render_picture(ast=sample_ast(), record=base_record(eq_id="eq_QUAD00000001", rev=4),
                         dpi=300, title="Quadratic formula")
    assert pic.width_pt > 10 and pic.height_pt > pic.depth_pt >= 0
    assert pic.payload.sha256 == payload_from_png(pic.png).sha256
    assert pic.payload.to_json() == payload_from_svg(pic.svg).to_json()
    assert payload_from_bytes(pic.png).id == "eq_QUAD00000001"
    assert payload_from_bytes(pic.svg).rev == 4
    info = parse_png(pic.png)
    assert (info.width, info.height) == (pic.px_width, pic.px_height)
    assert info.width == round_half_up(pic.width_pt / 72.0 * 300)
    # Metrics chunk carries the baseline record Word needs.
    metrics = json.loads(info.text[PNG_METRICS_KEYWORD])
    assert metrics["position_halfpoints"] == pic.position_halfpoints
    assert metrics["baseline_record_16ths"] == pic.baseline_record_16ths
    # SVG is self-contained: outlines only, no live text runs.
    svg_text = pic.svg.decode("utf-8")
    assert "<path" in svg_text and "<metadata" in svg_text
    assert "<text" not in svg_text
    assert svg_size_pt(pic.svg) == (pic.width_pt, pic.height_pt)


def test_render_is_byte_deterministic():
    kwargs = dict(ast=sample_ast(), id="eq_DETERM000001", rev=2, dpi=200,
                  font_size_pt=12.0, color="#111827")
    a = render_picture(**kwargs)
    b = render_picture(**kwargs)
    assert a.svg == b.svg
    assert a.png == b.png
    assert a.payload.to_json() == b.payload.to_json()


def test_render_inline_and_display_kinds_and_padding():
    display = render_picture(ast=simple_ast(), id="eq_KIND00000001", kind="display", dpi=150)
    inline = render_picture(ast=simple_ast(), id="eq_KIND00000002", kind="inline", dpi=150)
    assert display.payload.kind == "display"
    assert inline.payload.kind == "inline"
    padded = render_picture(ast=simple_ast(), id="eq_KIND00000003", kind="display",
                            dpi=150, padding_em=0.25, font_size_pt=12.0)
    assert padded.width_pt == pytest.approx(display.width_pt + 2 * 0.25 * 12.0, abs=1e-3)
    assert padded.height_pt == pytest.approx(display.height_pt + 2 * 0.25 * 12.0, abs=1e-3)
    assert padded.depth_pt == pytest.approx(display.depth_pt + 0.25 * 12.0, abs=1e-3)
    assert payload_from_svg(padded.svg).id == "eq_KIND00000003"


def test_render_colour_and_transparent_background():
    pic = render_picture(ast=simple_ast(), id="eq_COLOR0000001", dpi=150,
                         color="#1f2937", background=None)
    w, h, rgba = decode_rgba(pic.png)
    alphas = set(rgba[3::4])
    assert 0 in alphas and 255 in alphas
    opaque = [i for i in range(0, len(rgba), 4) if rgba[i + 3] == 255]
    assert opaque
    r, g, b = rgba[opaque[0] * 4:opaque[0] * 4 + 3]
    assert (r, g, b) == (0x1F, 0x29, 0x37)
    solid = render_picture(ast=simple_ast(), id="eq_COLOR0000002", dpi=150,
                           color="#000000", background="#ffffff")
    w2, h2, rgba2 = decode_rgba(solid.png)
    assert set(rgba2[3::4]) == {255}
    corner = tuple(rgba2[0:3])
    assert corner == (255, 255, 255)


def test_render_sources_latex_omml_mathml():
    latex_pic = render_picture(latex=r"x=\frac{-b\pm\sqrt{b^2-4ac}}{2a}",
                               id="eq_SRC000000001", dpi=120)
    assert latex_pic.payload.latex and latex_pic.payload.ast is None
    assert payload_from_png(latex_pic.png).latex.startswith("x=")
    mathml = (
        '<math xmlns="http://www.w3.org/1998/Math/MathML" display="block">'
        '<mfrac><mrow><mi>a</mi></mrow><mrow><mi>b</mi></mrow></mfrac></math>'
    )
    mml_pic = render_picture(mathml=mathml, id="eq_SRC000000002", dpi=120)
    assert payload_from_svg(mml_pic.svg).id == "eq_SRC000000002"
    # OMML produced from the editor AST renders through the same path.
    from equation_editor.eqpic._eqrender import load_editor
    omml = load_editor("ast_bridge").js_ast_to_omml(simple_ast())
    from lxml import etree
    omml_text = etree.tostring(omml, encoding="unicode")
    omml_pic = render_picture(omml=omml_text, id="eq_SRC000000003", dpi=120)
    assert omml_pic.width_pt > 1 and payload_from_png(omml_pic.png).id == "eq_SRC000000003"


def test_render_requires_a_source_and_valid_colour():
    with pytest.raises(ValueError):
        render_picture(id="eq_NONE00000001")
    with pytest.raises(ValueError):
        render_picture(ast=simple_ast(), color="not-a-colour", id="eq_BADCOLOR0001")


def test_render_ignores_missing_external_rasteriser(monkeypatch):
    monkeypatch.setenv("PATH", "")
    pic = render_picture(ast=simple_ast(), id="eq_NORASTER0001", dpi=150)
    assert pic.png.startswith(PNG_SIGNATURE)
    assert parse_png(pic.png).width == pic.px_width


# ---------------------------------------------------------------------------
# Rasteriser internals
# ---------------------------------------------------------------------------
def test_rasteriser_rect_area_and_fractional_coverage():
    alpha = bytearray(4 * 4)
    raster.fill_rect_alpha(alpha, 4, 4, 1.0, 1.0, 3.0, 3.0)
    assert alpha[0] == 0 and alpha[1 * 4 + 1] == 255 and alpha[3 * 4 + 3] == 0
    assert alpha[1 * 4 + 3] == 0
    alpha2 = bytearray(2 * 1)
    raster.fill_rect_alpha(alpha2, 2, 1, 0.5, 0.0, 1.5, 1.0)
    assert alpha2[0] == 128 and alpha2[1] == 128


def test_rasteriser_nonzero_winding_hole():
    outer = raster.flatten_commands(
        raster.parse_path_commands("M0 0 L10 0 L10 10 L0 10 Z"), (1, 0, 0, 1, 0, 0))
    hole_same = raster.flatten_commands(
        raster.parse_path_commands("M0 0 L10 0 L10 10 L0 10 Z M3 3 L7 3 L7 7 L3 7 Z"),
        (1, 0, 0, 1, 0, 0))
    hole_opposite = raster.flatten_commands(
        raster.parse_path_commands("M0 0 L10 0 L10 10 L0 10 Z M3 3 L3 7 L7 7 L7 3 Z"),
        (1, 0, 0, 1, 0, 0))
    filled_same = raster.rasterize_contours(hole_same, 0, 0, 12, 12)
    filled_hole = raster.rasterize_contours(hole_opposite, 0, 0, 12, 12)
    assert filled_same[5 * 12 + 5] == pytest.approx(1.0)
    assert filled_hole[5 * 12 + 5] == pytest.approx(0.0)
    assert filled_hole[5 * 12 + 1] == pytest.approx(1.0)
    assert outer


def test_rasteriser_curve_flattening_follows_tolerance():
    cmds = raster.parse_path_commands("M0 0 Q50 100 100 0 Z")
    coarse = raster.flatten_commands(cmds, (1, 0, 0, 1, 0, 0), tol=4.0)
    fine = raster.flatten_commands(cmds, (1, 0, 0, 1, 0, 0), tol=0.05)
    assert len(fine[0]) > len(coarse[0]) > 3


def test_rasteriser_renders_glyph_with_counter_hole():
    from equation_editor.eqpic._eqrender import load
    fm = load("fonts").default_font_manager()
    layout_mod = load("layout")
    metric = fm.metric("o", "regular")
    xmin, ymin, xmax, ymax = metric.bbox
    box = layout_mod.Box(width=metric.advance, height=max(0.0, ymax), depth=max(0.0, -ymin))
    box.items.append(layout_mod.GlyphItem(0.0, 0.0, metric, 1.0))
    metrics = RenderMetrics.from_box(box.width, box.height, box.depth,
                                     font_size_pt=48.0, dpi=96)
    alpha = render_box_alpha(box, metrics, fm=fm, supersample=4)
    w, h = metrics.px_width, metrics.px_height
    ink = sum(1 for v in alpha if v > 0)
    assert ink > w * h * 0.05
    # The centre of a lowercase o is a counter: background shows through.
    cx = int(metrics.px_width * 0.47)
    cy = int(metrics.px_height * 0.55)
    assert alpha[cy * w + cx] < 32
    assert max(alpha) > 200


def test_rasteriser_close_to_cairosvg_reference():
    cairosvg = pytest.importorskip("cairosvg")
    pil_image = pytest.importorskip("PIL.Image")
    pic = render_picture(ast=sample_ast(), record=base_record(), dpi=200)
    w, h, rgba = decode_rgba(pic.png)
    ref_bytes = cairosvg.svg2png(bytestring=pic.svg, output_width=w, output_height=h)
    ref = pil_image.open(io.BytesIO(ref_bytes)).convert("RGBA")
    ref_alpha = [p[3] for p in ref.getdata()]
    our_alpha = [rgba[i * 4 + 3] for i in range(w * h)]
    mean_diff = sum(abs(a - b) for a, b in zip(our_alpha, ref_alpha)) / (255.0 * w * h)
    assert mean_diff < 0.02
    ink_ours = sum(our_alpha)
    ink_ref = sum(ref_alpha)
    assert abs(ink_ours - ink_ref) / max(ink_ours, ink_ref) < 0.05


# ---------------------------------------------------------------------------
# Extraction and reconciliation
# ---------------------------------------------------------------------------
def test_svg_and_png_tamper_detection():
    pic = render_picture(ast=simple_ast(), id="eq_TAMPER000001", dpi=120)
    svg_bad = pic.svg.replace(b"formularly-equation", b"formularly-equation")
    # Alter a byte inside the metadata JSON without updating the digest.
    marker = b'"rev":1'
    assert marker in pic.svg
    svg_bad = pic.svg.replace(marker, b'"rev":2', 1)
    with pytest.raises(PayloadError):
        payload_from_svg(svg_bad)
    # Rebuild PNG chunks with an altered payload text and a valid chunk CRC.
    chunks = []
    for chunk in parse_png(pic.png, verify_image=False).chunks:
        chunks.append((chunk.type, chunk.data))
    rebuilt = bytearray(PNG_SIGNATURE)
    for ctype, data in chunks:
        if ctype == "iTXt" and data.startswith(PNG_KEYWORD.encode() + b"\x00"):
            head, sep, text = data.partition(b"\x00\x00\x00\x00\x00")
            assert sep
            payload = json.loads(text.decode("utf-8"))
            payload["rev"] = 9
            data = head + sep + json.dumps(payload, ensure_ascii=False,
                                           separators=(",", ":")).encode("utf-8")
        rebuilt.extend(make_chunk(ctype.encode(), data))
    with pytest.raises(PayloadError):
        payload_from_png(bytes(rebuilt))
    # Metrics chunk that disagrees with the payload is rejected.
    rebuilt = bytearray(PNG_SIGNATURE)
    for ctype, data in chunks:
        if ctype == "tEXt" and data.startswith(PNG_METRICS_KEYWORD.encode() + b"\x00"):
            length = len(data)
            key, _, value = data.partition(b"\x00")
            obj = json.loads(value.decode("latin-1"))
            obj["position_halfpoints"] += 5
            data = key + b"\x00" + json.dumps(obj).encode("latin-1")
        rebuilt.extend(make_chunk(ctype.encode(), data))
    with pytest.raises(PayloadError):
        payload_from_png(bytes(rebuilt))


def test_scan_package_collects_customxml_and_pictures(tmp_path):
    pic = render_picture(record=base_record(eq_id="eq_SCAN00000001", rev=2), dpi=120)
    pkg = make_package(tmp_path, "scan.docx",
                       media={"word/media/image1.png": pic.png,
                              "word/media/image2.svg": pic.svg,
                              "word/media/plain.png": encode_rgba_png(1, 1, b"\x00\x00\x00\x00")},
                       records=[base_record(eq_id="eq_SCAN00000001", rev=2)])
    scan = scan_package(pkg)
    assert scan.errors == [] or all("plain.png" in e for e in scan.errors)
    assert len(scan.pictures) == 2
    assert all(p.valid and p.payload.id == "eq_SCAN00000001" for p in scan.pictures)
    assert "word/media/plain.png" in scan.media_without_payload
    assert len(scan.custom_records) == 1
    rec = scan.custom_records[0]
    assert rec["id"] == "eq_SCAN00000001" and rec["rev"] == 2
    assert rec["ast"] == sample_ast()
    assert rec["semantic_hash"] == "sem-2" and rec["format_hash"] == "fmt-2"


def test_reconcile_in_sync_ignores_key_order_and_format_hash(tmp_path):
    ast_a = sample_ast()
    # Same meaning, differently ordered keys and different formatting hash.
    ast_b = json.loads(json.dumps(ast_a, sort_keys=False))
    rec = base_record(eq_id="eq_SYNC00000001", rev=3, ast=ast_a)
    pic = render_picture(record=rec, dpi=120)
    pkg = make_package(tmp_path, "sync.docx",
                       media={"word/media/eq.png": pic.png, "word/media/eq.svg": pic.svg},
                       records=[dict(rec, ast=ast_b, format_hash="fmt-rewritten")])
    report = reconcile_package(pkg)
    entry = report.by_id()["eq_SYNC00000001"]
    assert entry.status == "in_sync" and entry.action == "none"
    assert entry.comparison == "ast"
    assert sorted(entry.parts) == ["word/media/eq.png", "word/media/eq.svg"]
    assert report.ok and report.updates() == {} and report.render_ids() == []


def test_reconcile_picture_newer_updates_record(tmp_path):
    old = base_record(eq_id="eq_NEWER0000001", rev=3, ast=simple_ast("x+1"))
    new = base_record(eq_id="eq_NEWER0000001", rev=4, ast=simple_ast("x+2"))
    pic = render_picture(record=new, dpi=120)
    pkg = make_package(tmp_path, "newer.docx",
                       media={"word/media/eq.png": pic.png}, records=[old])
    report = reconcile_package(pkg)
    entry = report.by_id()["eq_NEWER0000001"]
    assert entry.status == "picture_newer" and entry.action == "use_picture"
    update = report.updates()["eq_NEWER0000001"]
    assert update["rev"] == 4 and update["ast"] == new["ast"]


def test_reconcile_package_newer_requests_picture(tmp_path):
    old_ast = simple_ast("x+1")
    new_ast = simple_ast("x+2")
    pic = render_picture(record=base_record(eq_id="eq_PKG000000001", rev=3, ast=old_ast), dpi=120)
    pkg = make_package(tmp_path, "pkgnewer.docx",
                       media={"word/media/eq.png": pic.png},
                       records=[base_record(eq_id="eq_PKG000000001", rev=5, ast=new_ast)])
    report = reconcile_package(pkg)
    entry = report.by_id()["eq_PKG000000001"]
    assert entry.status == "package_newer" and entry.action == "regenerate_picture"
    assert report.render_ids() == ["eq_PKG000000001"]


def test_reconcile_conflict_same_revision_different_ast(tmp_path):
    pic = render_picture(record=base_record(eq_id="eq_CONFLICT0001", rev=3, ast=simple_ast("x+1")), dpi=120)
    pkg = make_package(tmp_path, "conflict.docx",
                       media={"word/media/eq.png": pic.png},
                       records=[base_record(eq_id="eq_CONFLICT0001", rev=3, ast=simple_ast("x+9"))])
    report = reconcile_package(pkg)
    entry = report.by_id()["eq_CONFLICT0001"]
    assert entry.status == "conflict" and entry.action == "conflict"
    assert not report.ok


def test_reconcile_picture_only_and_package_only(tmp_path):
    pic = render_picture(record=base_record(eq_id="eq_ONLYPIC000001", rev=2), dpi=120)
    pkg = make_package(tmp_path, "onlypic.docx", media={"word/media/eq.png": pic.png})
    report = reconcile_package(pkg)
    entry = report.by_id()["eq_ONLYPIC000001"]
    assert entry.status == "picture_only" and entry.action == "adopt_picture"
    assert report.updates()["eq_ONLYPIC000001"]["ast"] == sample_ast()

    pkg2 = make_package(tmp_path, "onlyrec.docx",
                        records=[base_record(eq_id="eq_ONLYREC000001", rev=2)])
    report2 = reconcile_package(pkg2)
    entry2 = report2.by_id()["eq_ONLYREC000001"]
    assert entry2.status == "package_only" and entry2.action == "render_picture"
    assert report2.render_ids() == ["eq_ONLYREC000001"]


def test_reconcile_duplicate_and_stale_pictures(tmp_path):
    a = render_picture(record=base_record(eq_id="eq_DUP0000000001", rev=3, ast=simple_ast("x+1")), dpi=120)
    b = render_picture(record=base_record(eq_id="eq_DUP0000000001", rev=3, ast=simple_ast("x+2")), dpi=120)
    pkg = make_package(tmp_path, "dup.docx",
                       media={"word/media/one.png": a.png, "word/media/two.png": b.png},
                       records=[base_record(eq_id="eq_DUP0000000001", rev=3, ast=simple_ast("x+1"))])
    report = reconcile_package(pkg)
    entry = report.by_id()["eq_DUP0000000001"]
    assert entry.status == "duplicate_conflict" and entry.action == "manual_review"
    assert len(entry.candidates) == 2 and not report.ok

    newer = render_picture(record=base_record(eq_id="eq_DUP0000000002", rev=5, ast=simple_ast("x+5")), dpi=120)
    older = render_picture(record=base_record(eq_id="eq_DUP0000000002", rev=4, ast=simple_ast("x+4")), dpi=120)
    pkg2 = make_package(tmp_path, "stale.docx",
                        media={"word/media/new.png": newer.png, "word/media/old.png": older.png},
                        records=[base_record(eq_id="eq_DUP0000000002", rev=5, ast=simple_ast("x+5"))])
    report2 = reconcile_package(pkg2)
    entry2 = report2.by_id()["eq_DUP0000000002"]
    assert entry2.status == "in_sync"
    assert entry2.parts == ["word/media/new.png"]
    assert entry2.stale_parts == ["word/media/old.png"]


def test_cli_render_extract_reconcile(tmp_path):
    out_stem = tmp_path / "quadratic"
    rec_path = tmp_path / "record.json"
    rec_path.write_text(json.dumps(base_record(eq_id="eq_CLI000000001", rev=2,
                                               ast=simple_ast())), encoding="utf-8")
    cmd = [sys.executable, "-m", "equation_editor.eqpic", "render", "--record", str(rec_path),
           "-o", str(out_stem), "--dpi", "150", "--id", "eq_CLI000000001", "--rev", "2"]
    proc = subprocess.run(cmd, cwd=str(REPO_ROOT), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, encoding="utf-8")
    assert proc.returncode == 0, proc.stderr
    summary = json.loads(proc.stdout)
    assert summary["id"] == "eq_CLI000000001" and summary["rev"] == 2
    assert (tmp_path / "quadratic.svg").is_file()
    assert (tmp_path / "quadratic.png").is_file()
    assert len(summary["wrote"]) == 2

    proc2 = subprocess.run([sys.executable, "-m", "equation_editor.eqpic", "extract",
                            str(tmp_path / "quadratic.png")],
                           cwd=str(REPO_ROOT), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True, encoding="utf-8")
    assert proc2.returncode == 0, proc2.stderr
    payload = json.loads(proc2.stdout)
    assert payload["id"] == "eq_CLI000000001" and payload["rev"] == 2
    assert payload["render"]["dpi"] == 150

    pkg = make_package(tmp_path, "cli.docx",
                       media={"word/media/eq.png": (tmp_path / "quadratic.png").read_bytes()},
                       records=[base_record(eq_id="eq_CLI000000001", rev=2, ast=simple_ast())])
    proc3 = subprocess.run([sys.executable, "-m", "equation_editor.eqpic", "reconcile", str(pkg), "--check"],
                           cwd=str(REPO_ROOT), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True, encoding="utf-8")
    assert proc3.returncode == 0, proc3.stderr
    report = json.loads(proc3.stdout)
    assert report["ok"] and report["summary"].get("in_sync") == 1


def test_embed_payload_into_foreign_svg_and_png():
    from equation_editor.eqpic import embed_payload_in_png, embed_payload_in_svg
    pic = render_picture(ast=simple_ast(), id="eq_EMBED0000001", rev=2, dpi=120)
    payload = pic.payload
    # A browser-style SVG with a live text run and no metadata yet.
    foreign_svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="60" height="20" '
                   'viewBox="0 0 60 20"><title>x+1</title>'
                   '<text x="2" y="15" font-size="14">x+1</text></svg>')
    embedded = embed_payload_in_svg(foreign_svg, payload)
    assert payload_from_svg(embedded).to_json() == payload.to_json()
    assert b"<text" in embedded
    again = embed_payload_in_svg(embedded, payload)
    assert again.count(b'id="formularly-equation"') == 1
    # Re-embed into an existing renderer PNG without re-encoding pixels.
    w, h, rgba = decode_rgba(pic.png)
    plain = encode_rgba_png(w, h, bytes(rgba))
    embedded_png = embed_payload_in_png(plain, payload)
    assert payload_from_png(embedded_png, verify_image=True).sha256 == payload.sha256
    w2, h2, rgba2 = decode_rgba(embedded_png)
    assert bytes(rgba2) == bytes(rgba) and (w2, h2) == (w, h)
    # Embedding into the already rendered picture replaces rather than duplicates.
    replaced = embed_payload_in_png(pic.png, payload)
    info = parse_png(replaced)
    assert sum(1 for c in info.chunks if c.type == "iTXt" and c.data.startswith(PNG_KEYWORD.encode())) == 1
    # A payload whose rendered size differs from the image is rejected.
    other = render_picture(ast=simple_ast(), id="eq_EMBED0000002", dpi=300).payload
    with pytest.raises(PayloadError):
        embed_payload_in_png(plain, other)


def test_matrix_and_baseline_typography():
    cell = lambda s: [{"type": "char", "value": s, "role": "number"}]
    matrix = {
        "version": 1, "type": "math", "style": "display",
        "children": [{
            "type": "matrix",
            "rows": [{"cells": [cell("1"), cell("2")]},
                     {"cells": [cell("3"), cell("4")]}],
            "props": {"fence": "paren"},
        }],
    }
    pic = render_picture(ast=matrix, id="eq_MATRIX000001", dpi=150)
    assert pic.width_pt > 10 and pic.height_pt > 10
    assert payload_from_png(pic.png).ast == matrix
    w, h, rgba = decode_rgba(pic.png)
    assert sum(1 for i in range(3, len(rgba), 4) if rgba[i] > 0) > 200
    # Descenders lower the picture and therefore the Word baseline shift.
    y_ast = {"version": 1, "type": "math", "style": "inline",
             "children": [{"type": "char", "value": "y", "role": "variable"}]}
    x_ast = {"version": 1, "type": "math", "style": "inline",
             "children": [{"type": "char", "value": "x", "role": "variable"}]}
    ypic = render_picture(ast=y_ast, id="eq_DESC00000001", kind="inline", dpi=150)
    xpic = render_picture(ast=x_ast, id="eq_DESC00000002", kind="inline", dpi=150)
    assert ypic.depth_pt > xpic.depth_pt
    assert ypic.position_halfpoints < 0
    assert ypic.position_halfpoints == -round_half_up(ypic.depth_pt * 2)
    assert ypic.baseline_from_top_pt + ypic.depth_pt == pytest.approx(ypic.height_pt, abs=1e-4)


def test_repository_examples_scan_and_reconcile():
    sample_docx = REPO_ROOT / "examples" / "quadratic-formula.docx"
    sample_pptx = REPO_ROOT / "examples" / "equation-samples.pptx"
    if not sample_docx.exists() or not sample_pptx.exists():
        pytest.skip("repository example packages are not present")
    scan = scan_package(sample_docx)
    assert scan.errors == []
    assert scan.customxml_parts == ["customXml/item2.xml"]
    assert len(scan.custom_records) == 1
    rec = scan.custom_records[0]
    assert rec["id"].startswith("eq_") and rec["rev"] >= 1
    assert "\\frac" in (rec["latex"] or "")
    report = reconcile_package(sample_docx)
    assert report.summary().get("package_only") == 1
    assert report.ok
    scan2 = scan_package(sample_pptx)
    assert scan2.errors == []
    # The native example stores its equations as OLE objects with EMF pictures,
    # without a customXml store or PNG/SVG media.  The legacy package fixture
    # keeps the store/picture scan and reconcile coverage.
    assert scan2.custom_records == []
    assert scan2.media_without_payload == []
    assert reconcile_package(sample_pptx).ok
    legacy_pptx = REPO_ROOT / "tests" / "suites" / "formularly_omml" / "fixtures" / "equation-samples.pptx"
    legacy = scan_package(legacy_pptx)
    assert legacy.errors == []
    assert len(legacy.custom_records) == 3
    assert len(legacy.media_without_payload) == 6
    report2 = reconcile_package(legacy_pptx)
    assert report2.summary().get("package_only") == 3
    assert report2.ok


def test_scan_handles_corrupt_package_gracefully(tmp_path):
    bad = tmp_path / "broken.docx"
    bad.write_bytes(b"PK\x03\x04" + b"not really a zip file")
    scan = scan_package(bad)
    assert scan.errors and not scan.pictures
    report = reconcile_package(bad)
    assert report.errors and not report.entries


def test_picture_aliases_and_font_scaling():
    base = render_picture(ast=simple_ast(), id="eq_SCALE0000001", kind="inline",
                          font_size_pt=11.0, dpi=150)
    double = render_picture(ast=simple_ast(), id="eq_SCALE0000002", kind="inline",
                            font_size_pt=22.0, dpi=150)
    assert base.baseline_shift_halfpoints == base.position_halfpoints
    assert base.dxa_orig == base.width_twips and base.dya_orig == base.height_twips
    assert base.vml_style == f"width:{base.width_pt:.3f}".rstrip("0").rstrip(".") + \
        f"pt;height:{base.height_pt:.3f}".rstrip("0").rstrip(".") + "pt"
    assert base.display is False and double.display is False
    assert base.alt and base.title
    assert double.width_pt == pytest.approx(base.width_pt * 2, abs=0.01)
    assert double.height_pt == pytest.approx(base.height_pt * 2, abs=0.01)
    assert double.position_halfpoints == 2 * base.position_halfpoints or \
        abs(double.position_halfpoints - 2 * base.position_halfpoints) <= 1
    # A record's kind wins over an AST style hint when both are supplied.
    rec = base_record(eq_id="eq_KINDWIN00001", kind="inline", rev=1)
    rec["ast"] = simple_ast()
    rec["ast"]["style"] = "display"
    pic = render_picture(record=rec, dpi=120)
    assert pic.payload.kind == "inline"


def test_reconcile_merges_same_equation_at_different_resolutions(tmp_path):
    svg_pic = render_picture(record=base_record(eq_id="eq_RES000000001", rev=2), dpi=600)
    png_pic = render_picture(record=base_record(eq_id="eq_RES000000001", rev=2), dpi=300)
    assert svg_pic.payload.sha256 != png_pic.payload.sha256
    pkg = make_package(tmp_path, "res.docx",
                       media={"word/media/eq.svg": svg_pic.svg,
                              "word/media/eq.png": png_pic.png},
                       records=[base_record(eq_id="eq_RES000000001", rev=2)])
    report = reconcile_package(pkg)
    entry = report.by_id()["eq_RES000000001"]
    assert entry.status == "in_sync" and entry.action == "none"
    assert sorted(entry.parts) == ["word/media/eq.png", "word/media/eq.svg"]
    assert entry.stale_parts == []


def test_reconcile_adopts_ast_from_picture_only_package(tmp_path):
    pic = render_picture(record=base_record(eq_id="eq_ADOPT0000001", rev=4), dpi=150)
    pkg = make_package(tmp_path, "adopt.docx", media={"word/media/eq.png": pic.png})
    report = reconcile_package(pkg)
    update = report.updates()["eq_ADOPT0000001"]
    assert update["rev"] == 4 and update["ast"] == sample_ast()
    assert update["extra"].get("title") == "Sample"


def test_payload_validation_errors_are_clear():
    pic = render_picture(ast=simple_ast(), id="eq_VALID0000001", dpi=120)
    data = pic.payload.to_dict()
    for mutate in (
        lambda d: d.update({"rev": 0}),
        lambda d: d.update({"kind": "floating"}),
        lambda d: d.update({"id": "has space"}),
        lambda d: d.update({"render": {**d["render"], "depth_pt": -1}}),
        lambda d: d.pop("sha256"),
    ):
        broken = json.loads(pic.payload.to_json())
        mutate(broken)
        with pytest.raises(PayloadError):
            validate_payload_dict(broken)
    with pytest.raises(PayloadError):
        payload_from_bytes(b"not a picture")
    plain_png = encode_rgba_png(2, 2, b"\x00" * 16)
    with pytest.raises(PayloadError):
        payload_from_png(plain_png)
    with pytest.raises(PayloadError):
        payload_from_svg(b"<svg xmlns='http://www.w3.org/2000/svg'/>")
