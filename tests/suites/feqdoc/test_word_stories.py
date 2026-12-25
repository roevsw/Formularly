import copy

import pytest

from equation_editor.feqdoc import codec, numbering, ommlast, services
from equation_editor.feqdoc.ooxml import Package, w

import helpers as H

pytestmark = pytest.mark.skipif(not H.has_templates(), reason="blank templates missing")


def test_renumber_across_header_footnote_and_table():
    pkg = H.blank_docx()
    H.add_own_display(pkg, H.sample_payload("eq_AAAAAAAAAAAA"), numbered=True)
    header = H.add_header_part(pkg)
    # own object in the header
    payload = H.sample_payload("eq_BBBBBBBBBBBB")
    payload.numbering = {"enabled": True, "seq": "Equation", "value": 0,
                         "chapter": None, "number": "", "display": "",
                         "bookmark": "feqnum_BBBBBBBBBBBB"}
    from equation_editor.feqdoc import render
    picture = render.render_payload(payload)
    payload.rendered = picture.metrics()
    payload.recompute_hashes()
    picture = render.embed_in_picture(picture, payload)
    unit, refs = codec.make_word_own_element(pkg, "word/header1.xml", payload, picture)
    p = H.etree.SubElement(payload and header, w("p"))
    p.append(unit)
    p.append(H.tab_run())
    p.append(H.run("("))
    bs = H.etree.SubElement(p, w("bookmarkStart"))
    bs.set(w("id"), "1")
    bs.set(w("name"), "feqnum_BBBBBBBBBBBB")
    for r in numbering.build_seq_field("Equation", "1"):
        p.append(r)
    be = H.etree.SubElement(p, w("bookmarkEnd"))
    be.set(w("id"), "1")
    p.append(H.run(")"))
    pkg.touch("word/header1.xml")
    from equation_editor.feqdoc.store import EquationStore
    store = EquationStore.open(pkg, "docx")
    store.upsert(payload)
    store.save()
    H.add_table_with_own(pkg, H.sample_payload("eq_CCCCCCCCCCCC"), numbered=True)
    H.add_footnote_with_equation(pkg, H.sample_payload("eq_DDDDDDDDDDDD"))
    report = numbering.renumber_docx(pkg, numbering.NumberingConfig())
    ids = [n["id"] for n in report["numbers"]]
    assert ids == ["eq_AAAAAAAAAAAA", "eq_CCCCCCCCCCCC", "eq_BBBBBBBBBBBB"], report["numbers"]
    assert [n["number"] for n in report["numbers"]] == ["1", "2", "3"]
    pkg2 = H.reparse(pkg)
    header_p = pkg2.root("word/header1.xml").find(".//" + w("p"))
    spans = numbering._seq_spans(header_p, "Equation")
    assert spans and numbering.field_result_text(spans[0], header_p) == "3"
    # footnote equation is scanned but not numbered
    objs = codec.scan_docx(pkg2)
    fn_obj = [o for o in objs if o.part == "word/footnotes.xml"]
    assert len(fn_obj) == 1 and fn_obj[0].id == "eq_DDDDDDDDDDDD"
    assert services.validate(pkg2)["ok"], services.validate(pkg2)["issues"]
    assert H.python_docx_opens(pkg2)


def test_convert_legacy_inside_textbox():
    pkg = H.blank_docx()
    H.add_textbox_legacy_omml(pkg, ommlast.ast_to_omml(H.frac_ast(), display=False))
    H.add_paragraph(pkg, H.run("Outside text."))
    objs = codec.scan_docx(pkg)
    legacy = [o for o in objs if o.legacy]
    assert len(legacy) == 1 and legacy[0].kind == "display"
    report = services.convert_legacy(pkg)
    assert report["count"] == 1
    pkg2 = H.reparse(pkg)
    own = [o for o in codec.scan_docx(pkg2) if not o.legacy]
    assert len(own) == 1 and own[0].payload.rendered["width_pt"] > 0
    # the converted anchor lives inside the text box content
    txbx = pkg2.root("word/document.xml").find(".//" + w("txbxContent"))
    assert txbx is not None
    tags = [t.get(w("val")) for t in txbx.iter(w("tag"))]
    assert any((t or "").startswith("feq:v1:") for t in tags)
    assert services.validate(pkg2)["ok"], services.validate(pkg2)["issues"]


def test_convert_legacy_footnote_equation():
    pkg = H.blank_docx()
    root = H.add_footnotes_part(pkg)
    fn = H.etree.SubElement(root, w("footnote"))
    fn.set(w("id"), "1")
    p = H.etree.SubElement(fn, w("p"))
    p.append(ommlast.ast_to_omml(H.frac_ast(), display=False))
    pkg.touch("word/footnotes.xml")
    report = services.convert_legacy(pkg)
    assert report["count"] == 1
    pkg2 = H.reparse(pkg)
    own = [o for o in codec.scan_docx(pkg2) if not o.legacy]
    assert len(own) == 1 and own[0].part == "word/footnotes.xml"
    assert services.validate(pkg2)["ok"], services.validate(pkg2)["issues"]


def test_foreign_ole_objects_are_not_own_equations():
    from helpers import mtef_sample
    sample = mtef_sample("quadratic-inline.docx")
    if sample is None:
        pytest.skip("reference sample document is not present in this checkout")
    pkg = Package(str(sample))
    info = services.inspect(pkg)
    assert info["host"] == "docx"
    assert info["counts"]["own"] == 0 and info["counts"]["legacy"] == 0
    # converting leaves the foreign object alone
    report = services.convert_legacy(pkg)
    assert report["count"] == 0


def test_repo_examples_are_own_equations(tmp_path):
    from helpers import REPO_ROOT
    for name in ("quadratic-formula.docx", "equation-samples.docx"):
        src = REPO_ROOT / "examples" / name
        if not src.exists():
            pytest.skip("example documents not present")
        out = tmp_path / ("conv-" + name)
        report = services.convert_legacy(src, out=str(out))
        assert report["count"] == 0
        pkg = Package(str(out))
        if pkg.has("word/document.xml"):
            numbering.renumber_docx(pkg)
        v = services.validate(pkg)
        assert v["ok"], (name, v["issues"])
        assert H.python_docx_opens(pkg)
        objects = codec.scan_docx(pkg)
        assert objects and all(not o.legacy for o in objects)
    src = REPO_ROOT / "examples" / "equation-samples.pptx"
    if src.exists():
        out = tmp_path / "conv-samples.pptx"
        report = services.convert_legacy(src, out=str(out))
        assert report["count"] == 0
        pkg = Package(str(out))
        assert services.validate(pkg)["ok"]
        assert H.python_pptx_opens(pkg)


def test_convert_legacy_in_header_and_footer():
    pkg = H.blank_docx()
    header = H.add_header_part(pkg)
    p = H.etree.SubElement(header, w("p"))
    p.append(ommlast.ast_to_omml(H.frac_ast(), display=False))
    pkg.touch("word/header1.xml")
    from equation_editor.feqdoc.ooxml import RT_FOOTER
    footer_name = "word/footer1.xml"
    footer = H.etree.Element(w("ftr"), nsmap={"w": H.W})
    pkg.put_root(footer_name, footer)
    H._ensure_override(pkg, footer_name,
                       "application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml")
    rid = pkg.rels("word/document.xml").ensure_part_rel(RT_FOOTER, footer_name)
    sect = pkg.root("word/document.xml").find(".//" + w("sectPr"))
    ref = H.etree.Element(w("footerReference"))
    ref.set(w("type"), "default")
    ref.set(H.clark(H.R, "id"), rid)
    sect.insert(0, ref)
    fp = H.etree.SubElement(footer, w("p"))
    fp.append(ommlast.ast_to_omml(H.frac_ast(), display=False))
    pkg.touch("word/document.xml")
    pkg.touch(footer_name)
    report = services.convert_legacy(pkg)
    assert report["count"] == 2
    pkg2 = H.reparse(pkg)
    own = sorted((o.part for o in codec.scan_docx(pkg2) if not o.legacy))
    assert own == ["word/footer1.xml", "word/header1.xml"]
    assert services.validate(pkg2)["ok"], services.validate(pkg2)["issues"]
