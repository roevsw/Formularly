import copy
import json

import pytest
from lxml import etree

from equation_editor.feqdoc import cfb, codec, numbering, ommlast, pngmeta, services
from equation_editor.feqdoc.ooxml import Package, w, m
from equation_editor.feqdoc.payload import EquationPayload
from equation_editor.feqdoc.store import EquationStore

import helpers as H

pytestmark = pytest.mark.skipif(not H.has_templates(), reason="blank templates missing")


def _legacy_docx():
    pkg = H.blank_docx()
    store = EquationStore.open(pkg, "docx")
    store.upsert(EquationPayload(
        id="eq_LEGACY000001", kind="display", latex=r"\frac{a}{b}", rev=2,
        numbering={"enabled": True, "seq": "Equation", "value": 1, "number": "1",
                   "display": "(1)", "bookmark": "meqnum_LEGACY000001"}))
    store.save()
    ast = H.frac_ast()
    omml = ommlast.ast_to_omml(ast, display=False)
    H.add_omml_paragraph(pkg, copy.deepcopy(omml), numbered=True,
                         bookmark="meqnum_LEGACY000001", sdt_tag="meq:eq_LEGACY000001")
    H.add_paragraph(pkg, H.run("Consider "), copy.deepcopy(omml), H.run(" here."))
    H.add_paragraph(pkg, ommlast.ast_to_omml(ast, display=True))
    H.add_paragraph(pkg, H.run("See "),
                    *numbering.build_ref_field("meqnum_LEGACY000001", "1"))
    deleted = etree.Element(w("del"))
    deleted.append(copy.deepcopy(omml))
    H.add_paragraph(pkg, H.run("Removed "), deleted)
    return pkg


def test_convert_legacy_display_inline_and_block():
    pkg = _legacy_docx()
    report = services.convert_legacy(pkg, anchor="drawing")
    assert report["count"] == 3, report
    assert report["skipped"] == []
    # the equation inside the deleted tracked change is left untouched
    p_del = [el for el in pkg.root("word/document.xml").iter(w("p"))][4]
    assert p_del.find(".//" + m("oMath")) is not None
    converted_ids = [c["id"] for c in report["converted"]]
    assert converted_ids[0] == "eq_LEGACY000001"
    assert len(set(converted_ids)) == 3
    pkg2 = H.reparse(pkg)
    objs = codec.scan_docx(pkg2)
    assert not any(o.legacy for o in objs)
    own = {o.id: o for o in objs if not o.legacy}
    assert set(own) == set(converted_ids)
    for o in own.values():
        assert o.has_payload and o.issues == []
        assert o.payload.legacy_omml
        assert o.payload.ast.get("children")
        assert o.payload.latex
        assert o.payload.rendered["width_pt"] > 0
        assert "png" in o.refs and "svg" in o.refs
        assert o.payload.source == "omml"
    # numbered equation kept its id, bookmark, SEQ field and number layout
    p_eq = [el for el in pkg2.root("word/document.xml").iter(w("p"))][0]
    text = "".join(t.text or "" for t in p_eq.iter(w("t")))
    assert "(1)" in text
    bms = [b.get(w("name")) for b in p_eq.iter(w("bookmarkStart"))]
    assert "meqnum_LEGACY000001" in bms
    spans = numbering._seq_spans(p_eq, "Equation")
    assert len(spans) == 1
    # content control retagged, lock removed
    sdt = pkg2.root("word/document.xml").find(".//" + w("sdt"))
    tag = sdt.find(w("sdtPr") + "/" + w("tag")).get(w("val"))
    assert tag == "feq:v1:eq_LEGACY000001"
    assert sdt.find(w("sdtPr") + "/" + w("lock")) is None
    # reference still targets the bookmark
    p_ref = [el for el in pkg2.root("word/document.xml").iter(w("p"))][3]
    refs = numbering._ref_spans(p_ref)
    assert refs and refs[0][1] == "meqnum_LEGACY000001"
    assert numbering.field_result_text(refs[0][0], p_ref) == "1"
    # the block display equation is centred on its own line
    block_p = [el for el in pkg2.root("word/document.xml").iter(w("p"))][2]
    jc = block_p.find(w("pPr") + "/" + w("jc"))
    tabs = block_p.find(w("pPr") + "/" + w("tabs"))
    assert (jc is not None and jc.get(w("val")) == "center") or tabs is not None
    # compatibility mode upgraded to 15 and validation clean
    from equation_editor.feqdoc.ooxml import compatibility_mode
    assert compatibility_mode(pkg2) == 15
    report_v = services.validate(pkg2)
    assert report_v["ok"], report_v["issues"]
    assert H.python_docx_opens(pkg2)
    # second pass converts nothing
    report2 = services.convert_legacy(pkg2)
    assert report2["count"] == 0


def test_converted_equation_renumbers_and_roundtrips():
    pkg = _legacy_docx()
    services.convert_legacy(pkg)
    pkg2 = H.reparse(pkg)
    cfg = numbering.NumberingConfig()
    report = numbering.renumber_docx(pkg2, cfg)
    ids = [n["id"] for n in report["numbers"]]
    assert ids and ids[0] == "eq_LEGACY000001"
    assert report["numbers"][0]["display"] == "(1)"
    pkg3 = H.reparse(pkg2)
    p_ref = [el for el in pkg3.root("word/document.xml").iter(w("p"))][3]
    refs = numbering._ref_spans(p_ref)
    assert numbering.field_result_text(refs[0][0], p_ref) == "1"
    assert services.validate(pkg3)["ok"]


def test_convert_legacy_with_ole_anchor():
    pkg = H.blank_docx()
    ast = H.frac_ast()
    H.add_omml_paragraph(pkg, ommlast.ast_to_omml(ast, display=False),
                         sdt_tag="meq:eq_OLEANCHOR001")
    report = services.convert_legacy(pkg, anchor="object")
    assert report["count"] == 1
    pkg2 = H.reparse(pkg)
    obj = [o for o in codec.scan_docx(pkg2) if not o.legacy][0]
    assert obj.id == "eq_OLEANCHOR001"
    assert "ole" in obj.sources and "ole" in obj.refs
    ole_bytes = pkg2.read_bytes(obj.refs["ole"])
    parsed = cfb.read_cfb(ole_bytes)
    assert cfb.parse_compobj(parsed.streams["\x01CompObj"])["progid"] == "Formularly.Equation"
    assert json.loads(cfb.extract_equation_json(ole_bytes))["id"] == "eq_OLEANCHOR001"
    assert services.validate(pkg2)["ok"], services.validate(pkg2)["issues"]
    assert H.python_docx_opens(pkg2)


def test_convert_only_selected_ids():
    pkg = _legacy_docx()
    report = services.convert_legacy(pkg, ids=["eq_LEGACY000001"])
    assert report["count"] == 1
    pkg2 = H.reparse(pkg)
    objs = codec.scan_docx(pkg2)
    assert sum(1 for o in objs if o.legacy) == 2
    assert sum(1 for o in objs if not o.legacy) == 1


def test_unicode_latex_survives_conversion():
    pkg = H.blank_docx()
    ast = ommlast.create_math([ommlast.char("α"), ommlast.char("="),
                               ommlast.char("β")])
    H.add_omml_paragraph(pkg, ommlast.ast_to_omml(ast, display=False))
    services.convert_legacy(pkg)
    pkg2 = H.reparse(pkg)
    obj = [o for o in codec.scan_docx(pkg2) if not o.legacy][0]
    assert ("α" in obj.payload.latex) or ("\\alpha" in obj.payload.latex)
    assert "α" in obj.payload.legacy_omml
    assert any(c.get("value") == "α" for c in obj.payload.ast["children"])
    png = pngmeta.read_equation_payload(pkg2.read_bytes(obj.refs["png"]))
    assert ("α" in json.loads(png)["latex"]) or ("\\alpha" in json.loads(png)["latex"])
