import pytest

from equation_editor.feqdoc import codec, numbering, ommlast, services
from equation_editor.feqdoc.ooxml import Package, w, m
from equation_editor.feqdoc.store import EquationStore

import helpers as H

pytestmark = pytest.mark.skipif(not H.has_templates(), reason="blank templates missing")


def _own_docx():
    pkg = H.blank_docx()
    H.add_own_display(pkg, H.sample_payload("eq_AAAAAAAAAAAA"), numbered=True)
    H.add_own_inline(pkg, H.sample_payload("eq_BBBBBBBBBBBB", kind="inline", latex="x^2"))
    numbering.renumber_docx(pkg, numbering.NumberingConfig())
    return pkg


def test_convert_to_word_equations_replaces_anchors():
    pkg = _own_docx()
    before_store = EquationStore(pkg, EquationStore.find(pkg))
    assert len(before_store) == 2
    report = services.convert_to_word_equations(pkg)
    assert report["count"] == 2
    pkg2 = H.reparse(pkg)
    doc = pkg2.root("word/document.xml")
    tags = [t.get(w("val")) for t in doc.iter(w("tag"))]
    assert not any((t or "").startswith("feq:v1:") for t in tags)
    maths = [el for el in doc.iter() if isinstance(el.tag, str) and el.tag == m("oMath")]
    assert len(maths) == 2
    texts = H.paragraph_texts(pkg2)
    assert any("(1)" in t for t in texts)
    assert any("The value" in t and "follows." in t for t in texts)
    store = EquationStore(pkg2, EquationStore.find(pkg2))
    assert len(store) == 0
    # own media parts and their relationships are gone
    assert not [n for n in pkg2.names() if "/feq_" in n]
    report_v = services.validate(pkg2)
    assert report_v["ok"], report_v["issues"]
    assert report_v["counts"]["legacy"] == 2
    assert H.python_docx_opens(pkg2)


def test_convert_to_word_and_back_roundtrip():
    pkg = _own_docx()
    original = {o.id: o.payload for o in codec.scan_docx(pkg) if not o.legacy}
    services.convert_to_word_equations(pkg)
    pkg2 = H.reparse(pkg)
    report = services.convert_legacy(pkg2)
    assert report["count"] == 2
    pkg3 = H.reparse(pkg2)
    own = {o.id: o for o in codec.scan_docx(pkg3) if not o.legacy}
    assert len(own) == 2
    texts = sorted(ommlast.ast_plain_text(o.payload.ast) for o in own.values())
    orig_texts = sorted(ommlast.ast_plain_text(p.ast) for p in original.values())
    assert texts == orig_texts
    assert all(o.payload.latex for o in own.values())
    assert services.validate(pkg3)["ok"], services.validate(pkg3)["issues"]


def test_convert_to_word_selected_and_ole_anchor():
    pkg = H.blank_docx()
    H.add_own_display(pkg, H.sample_payload("eq_AAAAAAAAAAAA"), anchor="object")
    H.add_own_display(pkg, H.sample_payload("eq_BBBBBBBBBBBB"))
    report = services.convert_to_word_equations(pkg, ids=["eq_AAAAAAAAAAAA"])
    assert report["converted"] == ["eq_AAAAAAAAAAAA"]
    pkg2 = H.reparse(pkg)
    objs = codec.scan_docx(pkg2)
    assert sum(1 for o in objs if not o.legacy) == 1
    assert sum(1 for o in objs if o.legacy) == 1
    assert not [n for n in pkg2.names() if "AAAAAAAAAAAA" in n and "/feq_" in n]
    assert services.validate(pkg2)["ok"], services.validate(pkg2)["issues"]
