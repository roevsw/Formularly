"""Shared fixtures for the feqdoc test suite."""
from __future__ import annotations

import copy
import io
import json
import os
import sys
import zipfile
from pathlib import Path

from lxml import etree

PACKAGE_DIR = Path(__file__).resolve().parents[3]
REPO_ROOT = Path(__file__).resolve().parents[3]
for p in (str(PACKAGE_DIR), str(REPO_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from equation_editor.feqdoc import codec, numbering, ommlast, render, services  # noqa: E402
from equation_editor.feqdoc.contract import (A, M, MC, P, PIC, R, W, WP, clark, localname)  # noqa: E402
from equation_editor.feqdoc.ooxml import (Package, a as a_, m as m_, mc as mc_, p as p_, pic as pic_,  # noqa: E402
                          rq, w, w as w_, wp as wp_)
from equation_editor.feqdoc.payload import EquationPayload, canonical_json  # noqa: E402
from equation_editor.feqdoc.store import EquationStore  # noqa: E402

DOCX_TEMPLATE = REPO_ROOT / "equation_editor" / "eqbridge" / "templates" / "blank.docx"
PPTX_TEMPLATE = REPO_ROOT / "equation_editor" / "eqbridge" / "templates" / "blank.pptx"
SLIDE1 = "ppt/slides/slide1.xml"


def has_templates() -> bool:
    return DOCX_TEMPLATE.exists() and PPTX_TEMPLATE.exists()


def mtef_sample(name: str):
    """Return one of the measured reference sample documents, if present."""
    candidates = []
    env = os.environ.get("FORMULARLY_SAMPLE_DIR")
    if env:
        candidates.append(Path(env) / name)
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def blank_docx() -> Package:
    pkg = Package(DOCX_TEMPLATE.read_bytes())
    root = pkg.root("word/document.xml")
    body = root.find(w_("body"))
    for ch in list(body):
        if ch.tag != w_("sectPr"):
            body.remove(ch)
    pkg.touch("word/document.xml")
    return pkg


def blank_pptx() -> Package:
    pkg = Package(PPTX_TEMPLATE.read_bytes())
    root = pkg.root(SLIDE1)
    sp_tree = root.find(".//" + p_("spTree"))
    for ch in list(sp_tree):
        if isinstance(ch.tag, str) and localname(ch.tag) not in ("nvGrpSpPr", "grpSpPr"):
            sp_tree.remove(ch)
    pkg.touch(SLIDE1)
    return pkg


def run(text: str) -> etree._Element:
    r = etree.Element(w_("r"))
    t = etree.SubElement(r, w_("t"))
    t.text = text
    t.set(clark("http://www.w3.org/XML/1998/namespace", "space"), "preserve")
    return r


def tab_run() -> etree._Element:
    r = etree.Element(w_("r"))
    etree.SubElement(r, w_("tab"))
    return r


def add_paragraph(pkg: Package, *children: etree._Element) -> etree._Element:
    body = pkg.root("word/document.xml").find(w_("body"))
    p = etree.Element(w_("p"))
    for ch in children:
        p.append(ch)
    sect = body.find(w_("sectPr"))
    if sect is not None:
        body.insert(list(body).index(sect), p)
    else:
        body.append(p)
    pkg.touch("word/document.xml")
    return p


def frac_ast(num="a", den="b", prefix=None):
    nodes = []
    if prefix:
        nodes.extend(ommlast.char(ch) for ch in prefix)
    nodes.append(ommlast.template("frac", [
        [ommlast.char(ch) for ch in num],
        [ommlast.char(ch) for ch in den],
    ]))
    return ommlast.create_math(nodes)


def sample_payload(eq_id=None, *, kind="display", latex=r"\frac{a}{b}", ast=None,
                   size_pt=12.0, color="#000000") -> EquationPayload:
    p = EquationPayload(id=eq_id or codec.new_equation_id(), kind=kind,
                        latex=latex, ast=ast if ast is not None else frac_ast(),
                        style={"size_pt": size_pt, "color": color})
    p.recompute_hashes()
    return p


def _rand_id(seed: int) -> str:
    alphabet = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
    out = []
    n = seed
    for _ in range(12):
        out.append(alphabet[n % len(alphabet)])
        n //= len(alphabet)
    return "eq_" + "".join(reversed(out))


def add_own_display(pkg: Package, payload: EquationPayload, *, numbered: bool = False,
                    bookmark: str | None = None, sdt_id: int | None = None,
                    anchor: str = "drawing", wrap_sdt: bool = True) -> dict:
    """Insert a display own equation (centred tab paragraph) into the document."""
    part = "word/document.xml"
    store = EquationStore.open(pkg, "docx")
    root = pkg.root(part)
    payload = payload.clone()
    bm = None
    if numbered:
        bm = bookmark or numbering.number_bookmark_name(payload.id)
        payload.numbering = {"enabled": True, "seq": "Equation", "value": 0,
                             "chapter": None, "number": "", "display": "",
                             "bookmark": bm}
    picture = render.render_payload(payload)
    payload.rendered = picture.metrics()
    payload.recompute_hashes()
    picture = render.embed_in_picture(picture, payload)
    unit_run, refs = codec.make_word_own_element(
        pkg, part, payload, picture, kind="display", anchor=anchor, wrap_sdt=False)
    p = etree.Element(w_("p"))
    ppr = etree.SubElement(p, w_("pPr"))
    tabs = etree.SubElement(ppr, w_("tabs"))
    t1 = etree.SubElement(tabs, w_("tab"))
    t1.set(w_("val"), "center")
    t1.set(w_("pos"), "4320")
    t2 = etree.SubElement(tabs, w_("tab"))
    t2.set(w_("val"), "right")
    t2.set(w_("pos"), "8640")
    p.append(tab_run())
    p.append(unit_run)
    if numbered:
        p.append(tab_run())
        p.append(run("("))
        bs = etree.SubElement(p, w_("bookmarkStart"))
        bs.set(w_("id"), str(codec.next_bookmark_id(root)))
        bs.set(w_("name"), bm)
        bid = bs.get(w_("id"))
        for r in numbering.build_seq_field("Equation", "1"):
            p.append(r)
        be = etree.SubElement(p, w_("bookmarkEnd"))
        be.set(w_("id"), bid)
        p.append(run(")"))
    if wrap_sdt:
        sdt = codec.build_word_sdt(payload.id, [p], sdt_id=sdt_id or codec.next_sdt_id(root))
        body = root.find(w_("body"))
        sect = body.find(w_("sectPr"))
        if sect is not None:
            body.insert(list(body).index(sect), sdt)
        else:
            body.append(sdt)
    else:
        body = root.find(w_("body"))
        sect = body.find(w_("sectPr"))
        if sect is not None:
            body.insert(list(body).index(sect), p)
        else:
            body.append(p)
    pkg.touch(part)
    store.upsert(payload)
    store.save()
    from equation_editor.feqdoc.ooxml import ensure_settings_compat_mode
    ensure_settings_compat_mode(pkg, 15)
    return {"id": payload.id, "bookmark": bm, "refs": refs, "payload": payload}


def add_own_inline(pkg: Package, payload: EquationPayload, *,
                   before: str = "The value ", after: str = " follows.") -> dict:
    part = "word/document.xml"
    store = EquationStore.open(pkg, "docx")
    picture = render.render_payload(payload)
    payload = payload.clone()
    payload.kind = "inline"
    payload.rendered = picture.metrics()
    payload.recompute_hashes()
    picture = render.embed_in_picture(picture, payload)
    root = pkg.root(part)
    unit, refs = codec.make_word_own_element(
        pkg, part, payload, picture, kind="inline", wrap_sdt=True)
    p = etree.Element(w_("p"))
    if before:
        p.append(run(before))
    p.append(unit)
    if after:
        p.append(run(after))
    body = root.find(w_("body"))
    sect = body.find(w_("sectPr"))
    if sect is not None:
        body.insert(list(body).index(sect), p)
    else:
        body.append(p)
    pkg.touch(part)
    store.upsert(payload)
    store.save()
    from equation_editor.feqdoc.ooxml import ensure_settings_compat_mode
    ensure_settings_compat_mode(pkg, 15)
    return {"id": payload.id, "refs": refs, "payload": payload}


def add_omml_paragraph(pkg: Package, omml_el: etree._Element, *, before: str = "",
                       after: str = "", sdt_tag: str | None = None,
                       numbered: bool = False, bookmark: str | None = None) -> etree._Element:
    """Append a paragraph with legacy OMML (optionally inside an own-tagged control)."""
    part = "word/document.xml"
    root = pkg.root(part)
    p = etree.Element(w_("p"))
    if before:
        p.append(run(before))
    if numbered:
        ppr = etree.SubElement(p, w_("pPr"))
        tabs = etree.SubElement(ppr, w_("tabs"))
        t1 = etree.SubElement(tabs, w_("tab"))
        t1.set(w_("val"), "center")
        t1.set(w_("pos"), "4320")
        t2 = etree.SubElement(tabs, w_("tab"))
        t2.set(w_("val"), "right")
        t2.set(w_("pos"), "8640")
        p.append(tab_run())
    p.append(omml_el)
    if numbered:
        p.append(tab_run())
        p.append(run("("))
        bs = etree.SubElement(p, w_("bookmarkStart"))
        bs.set(w_("id"), str(codec.next_bookmark_id(root)))
        bs.set(w_("name"), bookmark or "meqnum_PLACEHOLDER")
        for r in numbering.build_seq_field("Equation", "1"):
            p.append(r)
        be = etree.SubElement(p, w_("bookmarkEnd"))
        be.set(w_("id"), bs.get(w_("id")))
        p.append(run(")"))
    if after:
        p.append(run(after))
    body = root.find(w_("body"))
    sect = body.find(w_("sectPr"))
    target = p
    if sdt_tag:
        sdt = codec.build_word_sdt("eq_PLACEHOLDER", [p], sdt_id=codec.next_sdt_id(root))
        tag = sdt.find(w_("sdtPr") + "/" + w_("tag"))
        tag.set(w_("val"), sdt_tag)
        lock = etree.SubElement(sdt.find(w_("sdtPr")), w_("lock"))
        lock.set(w_("val"), "sdtLocked")
        target = sdt
    if sect is not None:
        body.insert(list(body).index(sect), target)
    else:
        body.append(target)
    pkg.touch(part)
    return target


def add_pptx_own(pkg: Package, payload: EquationPayload, *, x: int = 914400,
                 y: int = 914400, anchor: str = "pic",
                 numbered: bool = False) -> etree._Element:
    slide = SLIDE1
    store = EquationStore.open(pkg, "pptx")
    picture = render.render_payload(payload)
    payload = payload.clone()
    payload.rendered = picture.metrics()
    if numbered:
        payload.numbering = {"enabled": True, "seq": "Equation", "value": 0,
                             "chapter": None, "number": "", "display": "",
                             "bookmark": numbering._companion_name(payload.id)}
    payload.recompute_hashes()
    picture = render.embed_in_picture(picture, payload)
    shape, refs = codec.make_pptx_own_shape(pkg, slide, payload, picture,
                                            x=x, y=y, anchor=anchor)
    sp_tree = pkg.root(slide).find(".//" + p_("spTree"))
    sp_tree.append(shape)
    pkg.touch(slide)
    store.upsert(payload)
    store.save()
    return shape


def add_pptx_legacy_shape(pkg: Package, ast, *, eq_id: str | None = None,
                          x: int = 914400, y: int = 914400,
                          cx: int = 5486400, cy: int = 914400,
                          numbered_display: str | None = None) -> etree._Element:
    slide = SLIDE1
    eq_id = eq_id or codec.new_equation_id()
    omml = ommlast.ast_to_omml(ast, display=True)
    root = pkg.root(slide)
    sp_tree = root.find(".//" + p_("spTree"))
    shape_id = codec.next_shape_id(root)
    sp = etree.Element(p_("sp"))
    nv = etree.SubElement(sp, p_("nvSpPr"))
    cnv = etree.SubElement(nv, p_("cNvPr"))
    cnv.set("id", str(shape_id))
    cnv.set("name", f"Equation {eq_id}")
    cnv.set("descr", "Equation legacy")
    cns = etree.SubElement(nv, p_("cNvSpPr"))
    cns.set("txBox", "1")
    etree.SubElement(nv, p_("nvPr"))
    sppr = etree.SubElement(sp, p_("spPr"))
    xfrm = etree.SubElement(sppr, a_("xfrm"))
    off = etree.SubElement(xfrm, a_("off"))
    off.set("x", str(x))
    off.set("y", str(y))
    ext = etree.SubElement(xfrm, a_("ext"))
    ext.set("cx", str(cx))
    ext.set("cy", str(cy))
    geom = etree.SubElement(sppr, a_("prstGeom"))
    geom.set("prst", "rect")
    etree.SubElement(geom, a_("avLst"))
    etree.SubElement(sppr, a_("noFill"))
    tx = etree.SubElement(sp, p_("txBody"))
    bp = etree.SubElement(tx, a_("bodyPr"))
    bp.set("wrap", "square")
    bp.set("anchor", "ctr")
    etree.SubElement(tx, a_("lstStyle"))
    para = etree.SubElement(tx, a_("p"))
    ppr = etree.SubElement(para, a_("pPr"))
    ppr.set("algn", "ctr")
    alt = etree.SubElement(para, mc_("AlternateContent"))
    choice = etree.SubElement(alt, mc_("Choice"))
    choice.set("Requires", "a14")
    a14m = etree.SubElement(choice, clark(codec.A14, "m"))
    a14m.append(omml)
    fallback = etree.SubElement(alt, mc_("Fallback"))
    r = etree.SubElement(fallback, a_("r"))
    etree.SubElement(r, a_("t")).text = "Equation"
    if numbered_display:
        er = etree.SubElement(para, a_("r"))
        etree.SubElement(er, a_("t")).text = "  " + numbered_display
        store = EquationStore.open(pkg, "pptx")
        store.upsert(EquationPayload(
            id=eq_id, kind="display",
            numbering={"enabled": True, "seq": "Equation", "value": 1,
                       "chapter": None, "number": "1", "display": numbered_display,
                       "bookmark": numbering._companion_name(eq_id)}))
        store.save()
    sp_tree.append(sp)
    pkg.touch(slide)
    return sp


def pack_bytes(pkg_or_bytes) -> bytes:
    if isinstance(pkg_or_bytes, (bytes, bytearray)):
        return bytes(pkg_or_bytes)
    return pkg_or_bytes.save()


def load_zip(data) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(pack_bytes(data)))


def reparse(data) -> Package:
    return Package(pack_bytes(data))


def paragraph_texts(pkg: Package, part: str = "word/document.xml") -> list:
    root = pkg.root(part)
    out = []
    for p in root.iter(w_("p")):
        out.append("".join(t.text or "" for t in p.iter(w_("t"))))
    return out


def python_docx_opens(data) -> bool:
    try:
        import docx  # type: ignore
    except Exception:  # noqa: BLE001
        return True
    docx.Document(io.BytesIO(pack_bytes(data)))
    return True


def python_pptx_opens(data) -> bool:
    try:
        import pptx  # type: ignore
    except Exception:  # noqa: BLE001
        return True
    pptx.Presentation(io.BytesIO(pack_bytes(data)))
    return True


def add_text_box(pkg: Package, text: str, *, x: int = 457200, y: int = 3657600,
                 cx: int = 4572000, cy: int = 457200) -> etree._Element:
    """Append a simple text box shape to the first slide and return its paragraph."""
    root = pkg.root(SLIDE1)
    sp_tree = root.find(".//" + p_("spTree"))
    shape_id = codec.next_shape_id(root)
    sp = etree.Element(p_("sp"))
    nv = etree.SubElement(sp, p_("nvSpPr"))
    cnv = etree.SubElement(nv, p_("cNvPr"))
    cnv.set("id", str(shape_id))
    cnv.set("name", f"TextBox {shape_id}")
    cns = etree.SubElement(nv, p_("cNvSpPr"))
    cns.set("txBox", "1")
    etree.SubElement(nv, p_("nvPr"))
    sppr = etree.SubElement(sp, p_("spPr"))
    xfrm = etree.SubElement(sppr, a_("xfrm"))
    off = etree.SubElement(xfrm, a_("off"))
    off.set("x", str(x))
    off.set("y", str(y))
    ext = etree.SubElement(xfrm, a_("ext"))
    ext.set("cx", str(cx))
    ext.set("cy", str(cy))
    geom = etree.SubElement(sppr, a_("prstGeom"))
    geom.set("prst", "rect")
    etree.SubElement(geom, a_("avLst"))
    tx = etree.SubElement(sp, p_("txBody"))
    bp = etree.SubElement(tx, a_("bodyPr"))
    bp.set("wrap", "square")
    etree.SubElement(tx, a_("lstStyle"))
    para = etree.SubElement(tx, a_("p"))
    r = etree.SubElement(para, a_("r"))
    etree.SubElement(r, a_("t")).text = text
    sp_tree.append(sp)
    pkg.touch(SLIDE1)
    return para


def _ensure_override(pkg: Package, part: str, content_type: str) -> None:
    pkg.content_types().ensure_default("xml", "application/xml")
    pkg.content_types().ensure_default("rels", "application/vnd.openxmlformats-package.relationships+xml")
    pkg.content_types().ensure_override("/" + part, content_type)
    if part not in pkg.files:
        pkg.files[part] = b""
    if part not in pkg.order:
        pkg.order.append(part)


def add_header_part(pkg: Package, name: str = "word/header1.xml") -> etree._Element:
    from equation_editor.feqdoc.ooxml import RT_HEADER
    root = etree.Element(w("hdr"), nsmap={"w": W})
    pkg.put_root(name, root)
    _ensure_override(pkg, name, "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml")
    rid = pkg.rels("word/document.xml").ensure_part_rel(RT_HEADER, name)
    sect = pkg.root("word/document.xml").find(".//" + w("sectPr"))
    ref = etree.Element(w("headerReference"))
    ref.set(w("type"), "default")
    ref.set(clark(R, "id"), rid)
    sect.insert(0, ref)
    pkg.touch("word/document.xml")
    return root


def add_footnotes_part(pkg: Package) -> etree._Element:
    from equation_editor.feqdoc.ooxml import RT_FOOTNOTES
    name = "word/footnotes.xml"
    root = etree.Element(w("footnotes"), nsmap={"w": W})
    pkg.put_root(name, root)
    _ensure_override(pkg, name, "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml")
    pkg.rels("word/document.xml").ensure_part_rel(RT_FOOTNOTES, name)
    return root


def add_footnote_with_equation(pkg: Package, payload: EquationPayload) -> etree._Element:
    root = add_footnotes_part(pkg)
    fn = etree.SubElement(root, w("footnote"))
    fn.set(w("id"), "1")
    p = etree.SubElement(fn, w("p"))
    store = EquationStore.open(pkg, "docx")
    picture = render.render_payload(payload)
    payload = payload.clone()
    payload.rendered = picture.metrics()
    payload.recompute_hashes()
    picture = render.embed_in_picture(picture, payload)
    unit, refs = codec.make_word_own_element(pkg, "word/footnotes.xml", payload, picture,
                                             kind="display", wrap_sdt=True)
    p.append(unit)
    store.upsert(payload)
    store.save()
    pkg.touch("word/footnotes.xml")
    return fn


def add_table_with_own(pkg: Package, payload: EquationPayload, *, numbered: bool = False) -> etree._Element:
    body = pkg.root("word/document.xml").find(w("body"))
    tbl = etree.Element(w("tbl"))
    tr = etree.SubElement(tbl, w("tr"))
    tc = etree.SubElement(tr, w("tc"))
    p = etree.SubElement(tc, w("p"))
    store = EquationStore.open(pkg, "docx")
    root = pkg.root("word/document.xml")
    payload = payload.clone()
    bm = None
    if numbered:
        bm = numbering.number_bookmark_name(payload.id)
        payload.numbering = {"enabled": True, "seq": "Equation", "value": 0,
                             "chapter": None, "number": "", "display": "",
                             "bookmark": bm}
    picture = render.render_payload(payload)
    payload.rendered = picture.metrics()
    payload.recompute_hashes()
    picture = render.embed_in_picture(picture, payload)
    unit, refs = codec.make_word_own_element(pkg, "word/document.xml", payload, picture,
                                             kind="display", wrap_sdt=False)
    p.append(unit)
    if numbered:
        p.append(tab_run())
        p.append(run("("))
        bs = etree.SubElement(p, w("bookmarkStart"))
        bs.set(w("id"), str(codec.next_bookmark_id(root)))
        bs.set(w("name"), bm)
        for r in numbering.build_seq_field("Equation", "1"):
            p.append(r)
        be = etree.SubElement(p, w("bookmarkEnd"))
        be.set(w("id"), bs.get(w("id")))
        p.append(run(")"))
    sdt = codec.build_word_sdt(payload.id, [p], sdt_id=codec.next_sdt_id(root))
    tc.append(sdt)
    sect = body.find(w("sectPr"))
    if sect is not None:
        body.insert(list(body).index(sect), tbl)
    else:
        body.append(tbl)
    pkg.touch("word/document.xml")
    store.upsert(payload)
    store.save()
    from equation_editor.feqdoc.ooxml import ensure_settings_compat_mode
    ensure_settings_compat_mode(pkg, 15)
    return tbl


def add_textbox_legacy_omml(pkg: Package, omml_el: etree._Element) -> etree._Element:
    """Append a paragraph containing a VML text box with a legacy equation."""
    para = add_paragraph(pkg, run("Box: "))
    pict = etree.SubElement(para, w("pict"))
    shape = etree.SubElement(pict, clark("urn:schemas-microsoft-com:vml", "shape"))
    shape.set("id", "feqTextbox1")
    shape.set("style", "width:200pt;height:40pt")
    tb = etree.SubElement(shape, clark("urn:schemas-microsoft-com:vml", "textbox"))
    content = etree.SubElement(tb, w("txbxContent"))
    inner_p = etree.SubElement(content, w("p"))
    inner_p.append(omml_el)
    pkg.touch("word/document.xml")
    return inner_p
