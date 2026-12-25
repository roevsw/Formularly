import json

import pytest

from equation_editor.feqdoc import codec, pngmeta, render, services, svgpayload
from equation_editor.feqdoc.ooxml import Package, w, wp, a

import helpers as H

pytestmark = pytest.mark.skipif(not H.has_templates(), reason="blank templates missing")


def _own(pkg):
    return {o.id: o for o in codec.scan_docx(pkg) if not o.legacy}


def test_format_all_changes_style_metrics_and_extents():
    pkg = H.blank_docx()
    H.add_own_display(pkg, H.sample_payload("eq_AAAAAAAAAAAA"), numbered=True)
    H.add_own_inline(pkg, H.sample_payload("eq_BBBBBBBBBBBB", kind="inline"))
    before = _own(H.reparse(pkg))
    old_w = before["eq_AAAAAAAAAAAA"].payload.rendered["width_pt"]
    old_png = pkg.read_bytes(before["eq_AAAAAAAAAAAA"].refs["png"])
    report = services.format_all(pkg, size_pt=24, color="#ff0000", bold=True)
    assert report["equations"] == 2
    assert report["updated"] == 2 and report["re_rendered"] == 2
    pkg2 = H.reparse(pkg)
    after = _own(pkg2)
    pay = after["eq_AAAAAAAAAAAA"].payload
    assert pay.style["size_pt"] == 24.0
    assert pay.style["color"] == "#ff0000"
    assert pay.style["bold"] is True
    assert pay.rev == before["eq_AAAAAAAAAAAA"].payload.rev + 1
    assert pay.rendered["width_pt"] == pytest.approx(old_w * 2.0, rel=0.05)
    cx = int(round(pay.rendered["width_pt"] * 12700))
    extents = [int(e.get("cx")) for e in after["eq_AAAAAAAAAAAA"].unit.iter(wp("extent"))]
    assert extents and extents[0] == cx
    # picture bytes rebuilt with the new payload
    new_png = pkg2.read_bytes(after["eq_AAAAAAAAAAAA"].refs["png"])
    assert new_png != old_png
    embedded = json.loads(pngmeta.read_equation_payload(new_png))
    assert embedded["style"]["size_pt"] == 24.0
    assert embedded["rendered"]["width_pt"] == pay.rendered["width_pt"]
    # inline baseline lowering follows the new descent
    inline = after["eq_BBBBBBBBBBBB"]
    pos = inline.unit.find(".//" + w("position"))
    assert int(pos.get(w("val"))) == -int(round(inline.payload.rendered["descent_pt"] * 2))
    assert services.validate(pkg2)["ok"]


def test_format_all_is_idempotent_and_filters_ids():
    pkg = H.blank_docx()
    H.add_own_display(pkg, H.sample_payload("eq_AAAAAAAAAAAA"))
    H.add_own_display(pkg, H.sample_payload("eq_BBBBBBBBBBBB"))
    r1 = services.format_all(pkg, size_pt=16)
    assert r1["updated"] == 2
    pkg2 = H.reparse(pkg)
    revs = {k: v.payload.rev for k, v in _own(pkg2).items()}
    r2 = services.format_all(pkg2, size_pt=16)
    assert r2["updated"] == 0 and r2["re_rendered"] == 0
    pkg3 = H.reparse(pkg2)
    assert {k: v.payload.rev for k, v in _own(pkg3).items()} == revs
    r3 = services.format_all(pkg3, italic=True, ids=["eq_AAAAAAAAAAAA"])
    assert r3["updated"] == 1 and r3["ids"] == ["eq_AAAAAAAAAAAA"]
    pkg4 = H.reparse(pkg3)
    own = _own(pkg4)
    assert own["eq_AAAAAAAAAAAA"].payload.style.get("italic") is True
    assert "italic" not in own["eq_BBBBBBBBBBBB"].payload.style


def test_format_keeps_inline_position_consistent():
    pkg = H.blank_docx()
    H.add_own_inline(pkg, H.sample_payload("eq_BBBBBBBBBBBB", kind="inline"))
    services.format_all(pkg, size_pt=30)
    pkg2 = H.reparse(pkg)
    obj = _own(pkg2)["eq_BBBBBBBBBBBB"]
    pos = obj.unit.find(".//" + w("position"))
    expected = -int(round(obj.payload.rendered["descent_pt"] * 2))
    assert int(pos.get(w("val"))) == expected


def test_regenerate_fallbacks_repairs_corrupted_media():
    pkg = H.blank_docx()
    H.add_own_display(pkg, H.sample_payload("eq_AAAAAAAAAAAA"))
    obj = _own(pkg)["eq_AAAAAAAAAAAA"]
    png_part = obj.refs["png"]
    svg_part = obj.refs["svg"]
    pkg.write_bytes(png_part, pngmeta.encode_png(4, 4))
    pkg.write_bytes(svg_part, b"<svg xmlns='http://www.w3.org/2000/svg'/>")
    report = services.regenerate_fallbacks(pkg)
    assert report["regenerated"] == ["eq_AAAAAAAAAAAA"]
    pkg2 = H.reparse(pkg)
    obj2 = _own(pkg2)["eq_AAAAAAAAAAAA"]
    assert json.loads(pngmeta.read_equation_payload(pkg2.read_bytes(png_part)))["id"] == "eq_AAAAAAAAAAAA"
    raw, metrics = svgpayload.extract_svg_payload(pkg2.read_bytes(svg_part))
    assert raw["id"] == "eq_AAAAAAAAAAAA" and metrics["width_pt"] > 0
    assert obj2.payload.rev == obj.payload.rev + 1
    assert obj2.payload.rendered["width_pt"] > 0


def test_regenerate_skips_legacy_equations():
    pkg = H.blank_docx()
    H.add_omml_paragraph(pkg, H.ommlast.ast_to_omml(H.frac_ast(), display=False),
                         sdt_tag="meq:eq_LEGACY000001")
    report = services.regenerate_fallbacks(pkg)
    assert report["regenerated"] == []
