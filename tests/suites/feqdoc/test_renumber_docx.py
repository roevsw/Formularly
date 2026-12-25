import copy
import json

import pytest

from equation_editor.feqdoc import codec, numbering, pngmeta, services
from equation_editor.feqdoc.ooxml import Package, w
from equation_editor.feqdoc.payload import EquationPayload
from equation_editor.feqdoc.store import EquationStore

import helpers as H

pytestmark = pytest.mark.skipif(not H.has_templates(), reason="blank templates missing")


def _seq_fields(pkg, para_index=0):
    paras = [el for el in pkg.root("word/document.xml").iter(w("p"))]
    p = paras[para_index]
    return numbering._seq_spans(p, "Equation"), p


def test_renumber_updates_seq_fields_and_payload():
    pkg = H.blank_docx()
    H.add_own_display(pkg, H.sample_payload("eq_AAAAAAAAAAAA"), numbered=True)
    H.add_own_display(pkg, H.sample_payload("eq_BBBBBBBBBBBB"), numbered=True)
    H.add_own_display(pkg, H.sample_payload("eq_CCCCCCCCCCCC"), numbered=False)
    report = numbering.renumber_docx(pkg, numbering.NumberingConfig())
    assert [n["id"] for n in report["numbers"]] == ["eq_AAAAAAAAAAAA", "eq_BBBBBBBBBBBB"]
    assert [n["number"] for n in report["numbers"]] == ["1", "2"]
    assert [n["display"] for n in report["numbers"]] == ["(1)", "(2)"]
    assert report["changed"]
    # cached SEQ results updated
    pkg2 = H.reparse(pkg)
    spans0, p0 = _seq_fields(pkg2, 0)
    assert numbering.field_result_text(spans0[0], p0) == "1"
    spans1, p1 = _seq_fields(pkg2, 1)
    assert numbering.field_result_text(spans1[0], p1) == "2"
    # third paragraph still has no SEQ field
    spans2, _ = _seq_fields(pkg2, 2)
    assert spans2 == []
    # payload numbering updated and synced into the stored copies
    own = {o.id: o for o in codec.scan_docx(pkg2) if not o.legacy}
    assert own["eq_AAAAAAAAAAAA"].payload.numbering["display"] == "(1)"
    assert own["eq_BBBBBBBBBBBB"].payload.numbering["value"] == 2
    assert own["eq_CCCCCCCCCCCC"].payload.numbering is None
    png_txt = pngmeta.read_equation_payload(pkg2.read_bytes(own["eq_AAAAAAAAAAAA"].refs["png"]))
    assert json.loads(png_txt)["numbering"]["display"] == "(1)"
    report2 = services.validate(pkg2)
    assert report2["ok"], report2["issues"]
    # rerun is stable and leaves one SEQ field per numbered paragraph
    report3 = numbering.renumber_docx(pkg2, numbering.NumberingConfig())
    assert [n["number"] for n in report3["numbers"]] == ["1", "2"]
    spans0b, _ = _seq_fields(pkg2, 0)
    assert len(spans0b) == 1


def test_renumber_numbers_all_display_when_requested():
    pkg = H.blank_docx()
    for i, eq in enumerate(["eq_AAAAAAAAAAAA", "eq_BBBBBBBBBBBB", "eq_CCCCCCCCCCCC"]):
        H.add_own_display(pkg, H.sample_payload(eq), numbered=(i < 2))
    cfg = numbering.NumberingConfig(number_all_display=True)
    report = numbering.renumber_docx(pkg, cfg)
    assert [n["number"] for n in report["numbers"]] == ["1", "2", "3"]
    own = {o.id: o for o in codec.scan_docx(pkg) if not o.legacy}
    assert own["eq_CCCCCCCCCCCC"].payload.numbering["display"] == "(3)"
    assert own["eq_CCCCCCCCCCCC"].payload.numbering["bookmark"] == "feqnum_CCCCCCCCCCCC"
    p = [el for el in pkg.root("word/document.xml").iter(w("p"))][2]
    text = "".join(t.text or "" for t in p.iter(w("t")))
    assert "(3)" in text
    bm = [b.get(w("name")) for b in p.iter(w("bookmarkStart"))]
    assert "feqnum_CCCCCCCCCCCC" in bm
    # idempotent: no second SEQ field appears
    numbering.renumber_docx(pkg, cfg)
    spans = numbering._seq_spans(p, "Equation")
    assert len(spans) == 1
    assert services.validate(pkg)["ok"]


def test_renumber_updates_ref_fields_and_reports_stale():
    pkg = H.blank_docx()
    H.add_own_display(pkg, H.sample_payload("eq_AAAAAAAAAAAA"), numbered=True)
    H.add_own_display(pkg, H.sample_payload("eq_BBBBBBBBBBBB"), numbered=True)
    # reference paragraph with a stale cached REF target and an unknown bookmark
    ref_runs = [H.run("See ")] + numbering.build_ref_field("feqnum_BBBBBBBBBBBB", "99") + \
               [H.run(" and ")] + numbering.build_ref_field("feqnum_MISSING00000", "7") + \
               [H.run(".")]
    H.add_paragraph(pkg, *ref_runs)
    report = numbering.renumber_docx(pkg, numbering.NumberingConfig())
    assert report["refs_updated"] == 1
    assert [s["bookmark"] for s in report["stale_refs"]] == ["feqnum_MISSING00000"]
    p = [el for el in pkg.root("word/document.xml").iter(w("p"))][2]
    refs = numbering._ref_spans(p)
    assert numbering.field_result_text(refs[0][0], p) == "2"
    assert numbering.field_result_text(refs[1][0], p) == "7"  # left untouched
    # display reference values
    cfg = numbering.NumberingConfig(ref_value="display", template="[{n}]")
    numbering.renumber_docx(pkg, cfg)
    p = [el for el in pkg.root("word/document.xml").iter(w("p"))][2]
    refs = numbering._ref_spans(p)
    assert numbering.field_result_text(refs[0][0], p) == "[2]"


def test_add_cross_reference_uses_bookmark_and_cached_number():
    pkg = H.blank_docx()
    H.add_own_display(pkg, H.sample_payload("eq_AAAAAAAAAAAA"), numbered=True)
    numbering.renumber_docx(pkg, numbering.NumberingConfig())
    p = H.add_paragraph(pkg, H.run("As shown in "))
    res = numbering.add_cross_reference(pkg, "word/document.xml", p, "eq_AAAAAAAAAAAA",
                                        prefix="Eq. (", suffix=")")
    assert res["inserted"] and res["bookmark"] == "feqnum_AAAAAAAAAAAA"
    assert res["cached"] == "1"
    text = "".join(t.text or "" for t in p.iter(w("t")))
    assert text.startswith("As shown in Eq. (1)")
    # a REF field must be present
    spans = numbering._ref_spans(p)
    assert spans and spans[0][1] == "feqnum_AAAAAAAAAAAA"
    # unknown equation reports failure instead of writing a broken reference
    p2 = H.add_paragraph(pkg, H.run("x"))
    res2 = numbering.add_cross_reference(pkg, "word/document.xml", p2, "eq_ZZZZZZZZZZZZ")
    assert res2["inserted"] is False and res2["reason"] == "no_number_bookmark"


def test_chapter_numbering_inserts_styleref_and_restarts():
    pkg = H.blank_docx()
    # heading paragraphs use the Heading1 style
    from lxml import etree
    h1 = H.add_paragraph(pkg, H.run("1. Introduction"))
    ppr = etree.Element(w("pPr"))
    st = etree.SubElement(ppr, w("pStyle"))
    st.set(w("val"), "Heading1")
    h1.insert(0, ppr)
    H.add_own_display(pkg, H.sample_payload("eq_AAAAAAAAAAAA"), numbered=True)
    H.add_own_display(pkg, H.sample_payload("eq_BBBBBBBBBBBB"), numbered=True)
    h2 = H.add_paragraph(pkg, H.run("2. Method"))
    ppr2 = etree.Element(w("pPr"))
    st2 = etree.SubElement(ppr2, w("pStyle"))
    st2.set(w("val"), "Heading1")
    h2.insert(0, ppr2)
    H.add_own_display(pkg, H.sample_payload("eq_CCCCCCCCCCCC"), numbered=True)
    cfg = numbering.NumberingConfig(chapter_style="Heading1", template="({n})",
                                    chapter_sep="-", restart_per_chapter=True)
    report = numbering.renumber_docx(pkg, cfg)
    assert [n["number"] for n in report["numbers"]] == ["1-1", "1-2", "2-1"]
    assert [n["display"] for n in report["numbers"]] == ["(1-1)", "(1-2)", "(2-1)"]
    pkg2 = H.reparse(pkg)
    own = {o.id: o for o in codec.scan_docx(pkg2) if not o.legacy}
    assert own["eq_CCCCCCCCCCCC"].payload.numbering["chapter"] == "2"
    assert own["eq_CCCCCCCCCCCC"].payload.numbering["number"] == "2-1"
    # first chapter equation now carries a STYLEREF field ahead of its SEQ field
    paras = [el for el in pkg2.root("word/document.xml").iter(w("p"))]
    eq_para = paras[2]
    assert any("STYLEREF" in (sp.instr or "") for sp in numbering.iter_fields(eq_para))
    refs = numbering._ref_spans(eq_para)
    assert services.validate(pkg2)["ok"], services.validate(pkg2)["issues"]
