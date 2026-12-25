import copy
import json

import pytest
from lxml import etree

from equation_editor.feqdoc import codec, ommlast, pngmeta, services, svgpayload
from equation_editor.feqdoc.ooxml import Package, w
from equation_editor.feqdoc.store import EquationStore

import helpers as H


pytestmark = pytest.mark.skipif(not H.has_templates(), reason="blank templates missing")


def test_build_display_and_inline_scan():
    pkg = H.blank_docx()
    p1 = H.sample_payload("eq_AAAAAAAAAAAA", kind="display")
    p2 = H.sample_payload("eq_BBBBBBBBBBBB", kind="inline", latex="x^2")
    d = H.add_own_display(pkg, p1, numbered=True)
    i = H.add_own_inline(pkg, p2)
    host, _, objs = codec.scan_package(pkg)
    assert host == "docx"
    own = [o for o in objs if not o.legacy]
    assert [o.id for o in own] == ["eq_AAAAAAAAAAAA", "eq_BBBBBBBBBBBB"]
    assert [o.kind for o in own] == ["display", "inline"]
    assert all(o.has_payload for o in own)
    assert all(o.issues == [] for o in own)
    assert set(own[0].sources) >= {"customXml", "png", "svg"}
    assert own[0].payload.latex == p1.latex
    assert own[1].payload.rendered["width_pt"] > 0
    # stored copies all agree
    png_bytes = pkg.read_bytes(own[0].refs["png"])
    txt = pngmeta.read_equation_payload(png_bytes)
    assert json.loads(txt)["id"] == "eq_AAAAAAAAAAAA"
    raw, metrics = svgpayload.extract_svg_payload(pkg.read_bytes(own[0].refs["svg"]))
    assert raw["id"] == "eq_AAAAAAAAAAAA"
    assert metrics["width_pt"] > 0
    store = EquationStore(pkg, EquationStore.find(pkg))
    assert store.get("eq_AAAAAAAAAAAA").rev == own[0].payload.rev
    assert store.get("eq_AAAAAAAAAAAA").rendered == own[0].payload.rendered
    report = services.validate(pkg)
    assert report["ok"], report["issues"]
    assert H.python_docx_opens(pkg)


def test_inline_baseline_position():
    pkg = H.blank_docx()
    p = H.sample_payload("eq_CCCCCCCCCCCC", kind="inline")
    H.add_own_inline(pkg, p)
    own = [o for o in codec.scan_docx(pkg) if not o.legacy][0]
    pos = own.unit.find(".//" + w("position"))
    assert pos is not None
    descent = own.payload.rendered["descent_pt"]
    assert int(pos.get(w("val"))) == -int(round(descent * 2))
    # display equations carry no baseline lowering
    pkg2 = H.blank_docx()
    H.add_own_display(pkg2, H.sample_payload("eq_DDDDDDDDDDDD"))
    own2 = [o for o in codec.scan_docx(pkg2) if not o.legacy][0]
    assert own2.unit.find(".//" + w("position")) is None


def test_ole_anchor_object_scan():
    pkg = H.blank_docx()
    p = H.sample_payload("eq_EEEEEEEEEEEE", kind="display")
    info = H.add_own_display(pkg, p, anchor="object")
    assert "ole" in info["refs"]
    own = [o for o in codec.scan_docx(pkg) if not o.legacy][0]
    assert own.anchor == "sdt"
    assert "ole" in own.sources
    assert own.payload.id == "eq_EEEEEEEEEEEE"
    assert own.issues == []
    assert services.validate(pkg)["ok"]


def test_sync_updates_every_stored_copy():
    pkg = H.blank_docx()
    p = H.sample_payload("eq_FFFFFFFFFFFF")
    H.add_own_display(pkg, p, numbered=False)
    own = [o for o in codec.scan_docx(pkg) if not o.legacy][0]
    store = EquationStore(pkg, EquationStore.find(pkg))
    updated = own.payload.clone()
    updated.latex = "z^3"
    updated.ast = ommlast.create_math([ommlast.char("z"), ommlast.char("="), ommlast.template(
        "scripts", [[ommlast.char("y")], [], [ommlast.char("3")]])])
    updated.rev = own.payload.rev + 1
    updated.recompute_hashes()
    codec.sync_payload(pkg, own, updated, store)
    store.save()
    pkg2 = H.reparse(pkg)
    own2 = [o for o in codec.scan_docx(pkg2) if not o.legacy][0]
    assert own2.payload.rev == updated.rev
    assert own2.payload.latex == "z^3"
    assert own2.issues == []
    assert store.get("eq_FFFFFFFFFFFF") is not None
    assert json.loads(pngmeta.read_equation_payload(pkg2.read_bytes(own2.refs["png"])))["latex"] == "z^3"
    assert json.loads(pngmeta.read_equation_payload(pkg2.read_bytes(own2.refs["png"])))["rev"] == updated.rev


def test_duplicate_id_detected_and_validated():
    pkg = H.blank_docx()
    p = H.sample_payload("eq_GGGGGGGGGGGG")
    H.add_own_display(pkg, p)
    body = pkg.root("word/document.xml").find(w("body"))
    sdt = body.find(w("sdt"))
    body.append(copy.deepcopy(sdt))
    pkg.touch("word/document.xml")
    objs = [o for o in codec.scan_docx(pkg) if not o.legacy]
    assert len(objs) == 2
    assert any("duplicate_id" in o.issues for o in objs)
    report = services.validate(pkg)
    assert not report["ok"]
    assert any(i["code"] == "duplicate_id" for i in report["issues"])


def test_legacy_omml_scan_and_kinds():
    pkg = H.blank_docx()
    ast = H.frac_ast()
    omml = ommlast.ast_to_omml(ast, display=False)
    # tagged display legacy equation with number bookmark
    H.add_omml_paragraph(pkg, copy.deepcopy(omml), numbered=True,
                         bookmark="meqnum_LEGACY000001",
                         sdt_tag="meq:eq_LEGACY000001")
    # inline legacy equation inside a sentence
    H.add_paragraph(pkg, H.run("Consider "), copy.deepcopy(omml), H.run(" here."))
    # block oMathPara
    para = ommlast.ast_to_omml(ast, display=True)
    H.add_paragraph(pkg, para)
    objs = codec.scan_docx(pkg)
    legacy = [o for o in objs if o.legacy]
    assert len(legacy) == 3
    assert legacy[0].id == "eq_LEGACY000001"
    assert legacy[0].kind == "display"
    assert legacy[1].id is None and legacy[1].kind == "inline"
    assert legacy[2].kind == "display"
    assert all(o.legacy_unit is not None for o in legacy)
    # legacy documents count as legacy, not own
    report = services.validate(pkg)
    assert report["counts"]["own"] == 0
    assert report["counts"]["legacy"] == 3


def test_orphan_record_listed():
    pkg = H.blank_docx()
    store = EquationStore.open(pkg, "docx")
    from equation_editor.feqdoc.payload import EquationPayload
    store.upsert(EquationPayload(id="eq_ORPHAN000001", latex="x"))
    store.save()
    pkg.touch(store.part)
    objs = codec.scan_docx(pkg)
    assert any(o.anchor == "orphan" and o.id == "eq_ORPHAN000001" for o in objs)
    report = services.validate(pkg)
    assert any(i["code"] == "orphan_record" for i in report["issues"])
