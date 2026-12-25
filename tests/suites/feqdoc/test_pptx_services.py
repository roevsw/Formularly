import json

import pytest
from lxml import etree

from equation_editor.feqdoc import codec, numbering, ommlast, pngmeta, services, svgpayload
from equation_editor.feqdoc.ooxml import Package, a, p
from equation_editor.feqdoc.store import EquationStore

import helpers as H

pytestmark = pytest.mark.skipif(not H.has_templates(), reason="blank templates missing")


def _own(pkg):
    return {o.id: o for o in codec.scan_pptx(pkg) if not o.legacy}


def test_scan_own_picture_and_ole_frame():
    pkg = H.blank_pptx()
    H.add_pptx_own(pkg, H.sample_payload("eq_AAAAAAAAAAAA"), x=914400, y=914400)
    H.add_pptx_own(pkg, H.sample_payload("eq_BBBBBBBBBBBB"), x=2000000, y=2500000,
                   anchor="ole")
    pkg2 = H.reparse(pkg)
    own = _own(pkg2)
    assert set(own) == {"eq_AAAAAAAAAAAA", "eq_BBBBBBBBBBBB"}
    pic = own["eq_AAAAAAAAAAAA"]
    assert pic.anchor == "pic" and pic.kind == "display"
    assert set(pic.sources) >= {"customXml", "png", "svg"}
    assert pic.tags_part is not None and pic.tags["FEQ_REV"] == str(pic.payload.rev)
    assert pic.xfrm == {"x": 914400, "y": 914400,
                        "cx": round(pic.payload.rendered["width_pt"] * 12700),
                        "cy": round(pic.payload.rendered["height_pt"] * 12700)}
    assert pic.tags["FEQ_ID"] == "eq_AAAAAAAAAAAA"
    ole = own["eq_BBBBBBBBBBBB"]
    assert ole.anchor == "graphicFrame"
    assert "ole" in ole.sources and "ole" in ole.refs
    report = services.validate(pkg2)
    assert report["ok"], report["issues"]
    assert H.python_pptx_opens(pkg2)


def test_renumber_pptx_creates_companion_and_updates_refs():
    pkg = H.blank_pptx()
    H.add_pptx_own(pkg, H.sample_payload("eq_AAAAAAAAAAAA"), x=914400, y=914400,
                   numbered=True)
    H.add_pptx_own(pkg, H.sample_payload("eq_BBBBBBBBBBBB"), x=914400, y=2286000,
                   numbered=True)
    H.add_pptx_own(pkg, H.sample_payload("eq_CCCCCCCCCCCC"), x=914400, y=3657600)
    ref_para = H.add_text_box(pkg, "See ")
    numbering.renumber_pptx(pkg)  # creates numbers
    pkg2 = H.reparse(pkg)
    from equation_editor.feqdoc.ooxml import p as p_
    para2 = [ap for ap in pkg2.root(H.SLIDE1).iter() if isinstance(ap.tag, str) and ap.tag == "{http://schemas.openxmlformats.org/drawingml/2006/main}p"][-1]
    numbering.add_pptx_cross_reference(pkg2, H.SLIDE1, para2, "eq_BBBBBBBBBBBB",
                                       prefix="Eq. ", suffix="")
    report = numbering.renumber_pptx(pkg2, numbering.NumberingConfig(template="[{n}]"))
    assert [n["id"] for n in report["numbers"]] == ["eq_AAAAAAAAAAAA", "eq_BBBBBBBBBBBB"]
    assert [n["display"] for n in report["numbers"]] == ["[1]", "[2]"]
    sp_tree = pkg2.root(H.SLIDE1).find(".//" + p("spTree"))
    companions = {}
    for sp in sp_tree.iter(p("sp")):
        cnv = codec.cnvpr_of(sp)
        if cnv is not None and (cnv.get("name") or "").startswith("feqnum_"):
            companions[cnv.get("name")] = "".join(
                t.text or "" for t in sp.iter() if isinstance(t.tag, str) and t.tag.endswith("}t"))
    assert companions == {"feqnum_AAAAAAAAAAAA": "[1]", "feqnum_BBBBBBBBBBBB": "[2]"}
    # the cross-reference run was refreshed by the renumber pass
    para_after = [ap for ap in pkg2.root(H.SLIDE1).iter() if isinstance(ap.tag, str) and ap.tag == "{http://schemas.openxmlformats.org/drawingml/2006/main}p"][-1]
    ref_text = "".join(t.text or "" for t in para_after.iter() if isinstance(t.tag, str) and t.tag.endswith("}t"))
    assert ref_text.strip().endswith("[2]"), ref_text
    # idempotent: companion shapes are updated, not duplicated
    numbering.renumber_pptx(pkg2, numbering.NumberingConfig(template="[{n}]"))
    names = [codec.cnvpr_of(sp).get("name") for sp in sp_tree.iter(p("sp"))
             if codec.cnvpr_of(sp) is not None]
    assert names.count("feqnum_AAAAAAAAAAAA") == 1
    pkg3 = H.reparse(pkg2)
    own = _own(pkg3)
    assert own["eq_AAAAAAAAAAAA"].payload.numbering["display"] == "[1]"
    assert json.loads(pngmeta.read_equation_payload(pkg3.read_bytes(own["eq_AAAAAAAAAAAA"].refs["png"])))["numbering"]["display"] == "[1]"
    report_v = services.validate(pkg3)
    assert report_v["ok"], report_v["issues"]
    assert H.python_pptx_opens(pkg3)


def test_format_and_fallbacks_pptx_preserve_position():
    pkg = H.blank_pptx()
    H.add_pptx_own(pkg, H.sample_payload("eq_AAAAAAAAAAAA"), x=914400, y=914400)
    before = _own(H.reparse(pkg))["eq_AAAAAAAAAAAA"]
    old_cx = before.xfrm["cx"]
    report = services.format_all(pkg, size_pt=24, color="#00aa00")
    assert report["updated"] == 1 and report["re_rendered"] == 1
    pkg2 = H.reparse(pkg)
    after = _own(pkg2)["eq_AAAAAAAAAAAA"]
    assert after.xfrm["x"] == 914400 and after.xfrm["y"] == 914400
    assert after.xfrm["cx"] == pytest.approx(old_cx * 2.0, rel=0.05)
    assert after.payload.style["size_pt"] == 24.0
    assert after.payload.style["color"] == "#00aa00"
    assert json.loads(pngmeta.read_equation_payload(pkg2.read_bytes(after.refs["png"])))["style"]["color"] == "#00aa00"
    # corrupt the PNG then regenerate the fallback
    pkg2.write_bytes(after.refs["png"], pngmeta.encode_png(4, 4))
    regen = services.regenerate_fallbacks(pkg2)
    assert regen["regenerated"] == ["eq_AAAAAAAAAAAA"]
    pkg3 = H.reparse(pkg2)
    after3 = _own(pkg3)["eq_AAAAAAAAAAAA"]
    embedded = json.loads(pngmeta.read_equation_payload(pkg3.read_bytes(after3.refs["png"])))
    assert embedded["id"] == "eq_AAAAAAAAAAAA"
    assert svgpayload.extract_svg_payload(pkg3.read_bytes(after3.refs["svg"]))[0]["id"] == "eq_AAAAAAAAAAAA"
    assert services.validate(pkg3)["ok"]


def test_convert_legacy_pptx_to_own_and_back():
    pkg = H.blank_pptx()
    H.add_pptx_legacy_shape(pkg, H.frac_ast(), eq_id="eq_LEGACY000001",
                            numbered_display="(1)")
    objs = codec.scan_pptx(pkg)
    assert len(objs) == 1 and objs[0].legacy
    report = services.convert_legacy(pkg)
    assert report["count"] == 1
    assert report["converted"][0]["id"] == "eq_LEGACY000001"
    pkg2 = H.reparse(pkg)
    own = _own(pkg2)
    obj = own["eq_LEGACY000001"]
    assert obj.anchor == "pic"
    assert obj.payload.legacy_omml and obj.payload.ast.get("children")
    assert obj.payload.latex and obj.payload.rendered["width_pt"] > 0
    assert obj.tags["FEQ_ID"] == "eq_LEGACY000001"
    assert "png" in obj.refs and "svg" in obj.refs
    assert obj.payload.numbering["display"] == "(1)"
    sp_tree = pkg2.root(H.SLIDE1).find(".//" + p("spTree"))
    companion = [sp for sp in sp_tree.iter(p("sp"))
                 if codec.cnvpr_of(sp) is not None
                 and codec.cnvpr_of(sp).get("name") == "feqnum_LEGACY000001"]
    assert len(companion) == 1
    assert "(1)" in "".join(t.text or "" for t in companion[0].iter()
                            if isinstance(t.tag, str) and t.tag.endswith("}t"))
    report_v = services.validate(pkg2)
    assert report_v["ok"], report_v["issues"]
    assert H.python_pptx_opens(pkg2)
    # second pass is a no-op
    assert services.convert_legacy(H.reparse(pkg2))["count"] == 0
    # renumber keeps the converted equation counted
    r = numbering.renumber_pptx(pkg2)
    assert [n["id"] for n in r["numbers"]] == ["eq_LEGACY000001"]


def test_pptx_own_to_native_math_and_back():
    pkg = H.blank_pptx()
    H.add_pptx_own(pkg, H.sample_payload("eq_AAAAAAAAAAAA"))
    report = services.convert_to_word_equations(pkg)
    assert report["converted"] == ["eq_AAAAAAAAAAAA"]
    pkg2 = H.reparse(pkg)
    objs = codec.scan_pptx(pkg2)
    assert sum(1 for o in objs if o.legacy) == 1
    assert not any(not o.legacy for o in objs)
    slide = pkg2.root(H.SLIDE1)
    assert any(isinstance(el.tag, str) and el.tag.endswith("}oMathPara") for el in slide.iter())
    assert not [n for n in pkg2.names() if "/feq_" in n]
    store_part = EquationStore.find(pkg2)
    assert store_part is None or len(EquationStore(pkg2, store_part)) == 0
    assert services.validate(pkg2)["ok"], services.validate(pkg2)["issues"]
    assert H.python_pptx_opens(pkg2)
    # native math converts back to a Formularly object
    back = services.convert_legacy(pkg2)
    assert back["count"] == 1
    pkg3 = H.reparse(pkg2)
    own = _own(pkg3)
    assert len(own) == 1
    assert services.validate(pkg3)["ok"], services.validate(pkg3)["issues"]
