"""Detect, read and update Formularly equation objects inside OOXML packages.

Word anchors are content controls tagged ``feq:v1:<id>`` (or the 0.2 tags),
``w:object`` frames whose OLE object names ``Formularly.Equation`` and inline
or floating DrawingML pictures whose image carries the payload.  PowerPoint
anchors are picture shapes and OLE graphic frames identified by shape tags,
alt text, embedded blips or the embedded object itself.  Legacy OMML is
listed as a convertible object with the same id where one is anchored.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple

from lxml import etree

from . import cfb, pngmeta, svgpayload
from .contract import (A, A14, ASVG, CT_OLE_OBJECT, CT_PNG, CT_SVG, CT_TAGS,
                       FORMULARLY_PROGIDS, M, MC, MEQ, O, P, PIC, R, RT_IMAGE,
                       RT_OLE_OBJECT, RT_TAGS, SVG_METADATA_ID, V, W, WP,
                       alt_text_for, clark, eq_id_from_bookmark, eq_id_from_tag,
                       eq_id_from_text, is_formularly_progid, is_number_bookmark,
                       localname, new_equation_id)
from .ooxml import (Package, choose_mce_branch, iter_visible, nearest, p as p_,
                    pic as pic_, rq, w as w_, wp as wp_, a as a_, v_ as v__,
                    o_ as o__, asvg as asvg_, mc as mc_, m as m_)
from .payload import EquationPayload, normalize_rendered
from .store import EquationStore

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


@dataclass
class OwnObject:
    id: Optional[str]
    kind: str
    host: str
    part: str
    anchor: str
    unit: etree._Element
    para: Optional[etree._Element] = None
    shape: Optional[etree._Element] = None
    payload: EquationPayload = field(default_factory=EquationPayload)
    sources: List[str] = field(default_factory=list)
    issues: List[str] = field(default_factory=list)
    legacy: bool = False
    legacy_unit: Optional[etree._Element] = None
    refs: Dict[str, str] = field(default_factory=dict)
    sdt: Optional[etree._Element] = None
    docpr: Optional[etree._Element] = None
    shape_id: Optional[str] = None
    xfrm: Optional[Dict[str, int]] = None
    tags_part: Optional[str] = None
    tags: Dict[str, str] = field(default_factory=dict)
    has_payload: bool = False
    duplicate: bool = False

    @property
    def has_own_payload(self) -> bool:
        return self.has_payload and not self.legacy


def parse_payload_text(text: Optional[str]) -> Optional[EquationPayload]:
    if not text or not text.strip():
        return None
    import json
    try:
        data = json.loads(text)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(data, dict):
        return None
    if not any(k in data for k in ("id", "ast", "latex", "rendered", "format")):
        return None
    return EquationPayload.from_dict(data)


def _payload_from_png(data: bytes) -> Optional[EquationPayload]:
    if not data.startswith(PNG_SIGNATURE):
        return None
    try:
        return parse_payload_text(pngmeta.read_equation_payload(data))
    except Exception:  # noqa: BLE001
        return None


def _payload_from_svg(data: bytes) -> Optional[EquationPayload]:
    try:
        raw, _metrics = svgpayload.extract_svg_payload(data)
    except Exception:  # noqa: BLE001
        return None
    if isinstance(raw, dict):
        return EquationPayload.from_dict(raw)
    return None


def _payload_from_ole(data: bytes) -> Optional[EquationPayload]:
    try:
        text = cfb.extract_equation_json(data)
    except Exception:  # noqa: BLE001
        return None
    return parse_payload_text(text)


def _image_payload(data: bytes) -> Optional[EquationPayload]:
    if data.startswith(PNG_SIGNATURE):
        return _payload_from_png(data)
    if b"<svg" in data[:512] or data.lstrip().startswith(b"<?xml"):
        return _payload_from_svg(data)
    return None


def _word_refs(pkg: Package, part: str, unit: etree._Element) -> Dict[str, str]:
    refs: Dict[str, str] = {}
    rels = pkg.rels(part)
    for blip in unit.iter(a_("blip")):
        rid = blip.get(rq("embed"))
        target = rels.resolve_part(rid) if rid else None
        if target:
            low = target.lower()
            if low.endswith(".svg"):
                refs.setdefault("svg", target)
            elif low.endswith(".png"):
                refs.setdefault("png", target)
            else:
                refs.setdefault("image", target)
        for ext in blip.iter():
            if isinstance(ext.tag, str) and localname(ext.tag) == "svgBlip":
                rid2 = ext.get(rq("embed"))
                t2 = rels.resolve_part(rid2) if rid2 else None
                if t2:
                    refs["svg"] = t2
    for img in unit.iter(v__("imagedata")):
        rid = img.get(rq("id"))
        t = rels.resolve_part(rid) if rid else None
        if t:
            low = t.lower()
            if low.endswith(".svg"):
                refs.setdefault("svg", t)
            elif low.endswith(".png"):
                refs.setdefault("image_png", t)
            else:
                refs.setdefault("image", t)
    for ole in unit.iter(o__("OLEObject")):
        rid = ole.get(rq("id"))
        t = rels.resolve_part(rid) if rid else None
        if t:
            refs["ole"] = t
    return refs


def _pptx_refs(pkg: Package, slide_part: str, shape: etree._Element) -> Dict[str, str]:
    refs: Dict[str, str] = {}
    rels = pkg.rels(slide_part)
    for blip in shape.iter(a_("blip")):
        rid = blip.get(rq("embed"))
        target = rels.resolve_part(rid) if rid else None
        if target:
            low = target.lower()
            if low.endswith(".svg"):
                refs.setdefault("svg", target)
            elif low.endswith(".png"):
                refs.setdefault("png", target)
            else:
                refs.setdefault("image", target)
        for ext in blip.iter():
            if isinstance(ext.tag, str) and localname(ext.tag) == "svgBlip":
                rid2 = ext.get(rq("embed"))
                t2 = rels.resolve_part(rid2) if rid2 else None
                if t2:
                    refs["svg"] = t2
    for ole in shape.iter():
        if not isinstance(ole.tag, str) or localname(ole.tag) != "oleObj":
            continue
        rid = ole.get(rq("id"))
        t = rels.resolve_part(rid) if rid else None
        if t:
            refs["ole"] = t
    return refs


def _collect_payloads(pkg: Package, refs: Dict[str, str]) -> Dict[str, EquationPayload]:
    out: Dict[str, EquationPayload] = {}
    cache: Dict[str, bytes] = {}

    def read(part: str) -> bytes:
        if part not in cache:
            cache[part] = pkg.read_bytes(part) if pkg.has(part) else b""
        return cache[part]

    for key in ("png", "image", "image_png"):
        part = refs.get(key)
        if not part:
            continue
        payload = _image_payload(read(part))
        if payload is not None:
            out["png" if key != "image" else "image"] = payload
            break
    if "svg" in refs:
        payload = _payload_from_svg(read(refs["svg"]))
        if payload is not None:
            out["svg"] = payload
    if "ole" in refs:
        payload = _payload_from_ole(read(refs["ole"]))
        if payload is not None:
            out["ole"] = payload
    return out


def _formularly_ole(el: etree._Element) -> Optional[etree._Element]:
    for ole in el.iter():
        if isinstance(ole.tag, str) and localname(ole.tag) == "OLEObject":
            if is_formularly_progid(ole.get("ProgID")):
                return ole
    return None


def _own_docpr(unit: etree._Element) -> Optional[etree._Element]:
    for el in unit.iter():
        if isinstance(el.tag, str) and localname(el.tag) == "docPr":
            return el
    return None


# --- Word scanning -----------------------------------------------------------
def _sdt_tag(sdt: etree._Element) -> Optional[str]:
    tag = sdt.find(w_("sdtPr") + "/" + w_("tag"))
    return tag.get(w_("val")) if tag is not None else None


def _sdt_content(sdt: etree._Element) -> Optional[etree._Element]:
    return sdt.find(w_("sdtContent"))


def _paragraph_has_only(para: etree._Element, unit: etree._Element) -> bool:
    """True when ``para`` holds nothing visible besides ``unit``.

    Tabs, field codes, bookmarks and an equation-number wrapper (digits and
    punctuation such as ``(1)``) are layout, not prose, so they do not stop a
    paragraph from being a display equation line.
    """
    if para is None:
        return True
    descendants = set(unit.iter())
    other_content = False
    text_parts: List[str] = []

    def walk(el: etree._Element) -> None:
        nonlocal other_content
        if el is unit or el in descendants:
            return
        tag = el.tag
        if tag in (w_("pPr"), w_("rPr"), w_("bookmarkStart"), w_("bookmarkEnd"),
                   w_("proofErr"), w_("commentRangeStart"), w_("commentRangeEnd"),
                   w_("permStart"), w_("permEnd"), w_("moveFromRangeStart"),
                   w_("moveFromRangeEnd"), w_("moveToRangeStart"), w_("moveToRangeEnd")):
            return
        if tag in (w_("tab"), w_("fldChar"), w_("instrText"), w_("fldSimple"), w_("delText")):
            return
        if tag == w_("t"):
            text_parts.append(el.text or "")
            return
        if tag in (w_("drawing"), w_("object"), w_("pict"), w_("sdt"),
                   m_("oMath"), m_("oMathPara")):
            other_content = True
            return
        for ch in el:
            if isinstance(ch.tag, str):
                walk(ch)

    walk(para)
    if other_content:
        return False
    text = "".join(text_parts).strip()
    if not text:
        return True
    return not any(ch.isalpha() for ch in text)


def _is_own_drawing(pkg: Package, part: str, drawing: etree._Element) -> bool:
    refs = _word_refs(pkg, part, drawing)
    if refs.get("ole") and pkg.has(refs["ole"]):
        if is_formularly_progid(_ole_progid(pkg, refs["ole"])) or _payload_from_ole(pkg.read_bytes(refs["ole"])) is not None:
            return True
    docpr = _own_docpr(drawing)
    if docpr is not None:
        blob = f"{docpr.get('name', '')} {docpr.get('descr', '')}"
        if "formularly" in blob.lower() or "feq:" in blob.lower():
            return True
    if _collect_payloads(pkg, refs):
        return True
    return False


_OLE_PROGID_CACHE: Dict[bytes, str] = {}


def _ole_progid(pkg: Package, part: str) -> Optional[str]:
    data = pkg.read_bytes(part) if pkg.has(part) else b""
    if data in _OLE_PROGID_CACHE:
        return _OLE_PROGID_CACHE[data] or None
    try:
        stream = cfb.read_cfb(data).streams.get("\x01CompObj", b"")
        progid = cfb.parse_compobj(stream).get("progid", "")
    except Exception:  # noqa: BLE001
        progid = ""
    _OLE_PROGID_CACHE[data] = progid
    return progid or None


def _word_kind(unit: etree._Element, para: Optional[etree._Element],
               sdt: Optional[etree._Element]) -> str:
    if sdt is not None:
        content = _sdt_content(sdt)
        if content is not None and content.find(w_("p")) is not None:
            return "display"
    if para is None:
        return "display"
    return "display" if _paragraph_has_only(para, unit) else "inline"


def _walk_word_anchor_units(pkg: Package, part: str, root: etree._Element):
    def rec(el: etree._Element):
        for ch in list(el):
            if not isinstance(ch.tag, str):
                continue
            if ch.tag == mc_("AlternateContent"):
                branch = choose_mce_branch(ch)
                if branch is not None:
                    yield from rec(branch)
                continue
            if ch.tag == w_("sdt"):
                tag = _sdt_tag(ch)
                content = _sdt_content(ch)
                own_tag = eq_id_from_tag(tag) is not None
                own_body = content is not None and (
                    _formularly_ole(content) is not None or
                    any(_is_own_drawing(pkg, part, d) for d in content.iter(w_("drawing"))) or
                    any((_formularly_ole(p) is not None or _collect_payloads(pkg, _word_refs(pkg, part, p)))
                        for p in content.iter(w_("pict"))))
                if own_tag or own_body:
                    yield ch, "sdt", ch
                    continue
                if content is not None:
                    yield from rec(content)
                continue
            if ch.tag == w_("object"):
                if _formularly_ole(ch) is not None:
                    yield ch, "object", None
                    continue
            if ch.tag == w_("drawing"):
                if _is_own_drawing(pkg, part, ch):
                    yield ch, "drawing", None
                    continue
            if ch.tag == w_("pict"):
                if _formularly_ole(ch) is not None or _collect_payloads(pkg, _word_refs(pkg, part, ch)):
                    yield ch, "vml", None
                    continue
            yield from rec(ch)
    yield from rec(root)


def _word_anchor_para(unit: etree._Element, sdt: Optional[etree._Element]) -> Optional[etree._Element]:
    if sdt is not None:
        content = _sdt_content(sdt)
        if content is not None:
            first_p = content.find(w_("p"))
            if first_p is not None:
                return first_p
    cur = unit.getparent()
    while cur is not None:
        if isinstance(cur.tag, str) and cur.tag == w_("p"):
            return cur
        cur = cur.getparent()
    return None


def _bookmark_eq_id(para: Optional[etree._Element]) -> Optional[str]:
    if para is None:
        return None
    for b in para.iter(w_("bookmarkStart")):
        name = b.get(w_("name"))
        eq_id = eq_id_from_bookmark(name)
        if eq_id:
            return eq_id
        if is_number_bookmark(name):
            core = re.sub(r"^(?:feqnum_|meqnum_|eqenum_)", "", name or "")
            if core:
                return "eq_" + core
    return None


def _merge_payloads(sources: Dict[str, EquationPayload], eq_id: Optional[str],
                    kind: str, issues: List[str]) -> Tuple[EquationPayload, bool]:
    if not sources:
        payload = EquationPayload(id=eq_id or new_equation_id(), kind=kind)
        issues.append("missing_payload")
        return payload, False
    order = {"customXml": 5, "png": 4, "image": 4, "svg": 3, "ole": 2}
    ranked = sorted(sources.items(),
                    key=lambda kv: (int(kv[1].rev), order.get(kv[0], 0)), reverse=True)
    best_source, best = ranked[0]
    payload = best.clone()
    for source, rec in ranked[1:]:
        if int(rec.rev) == int(best.rev) and rec.fingerprint() != best.fingerprint():
            issues.append(f"payload_conflict:{source}")
    store_rec = sources.get("customXml")
    if store_rec is not None and int(store_rec.rev) < int(best.rev):
        issues.append("stale_store")
    if eq_id:
        payload.id = eq_id
    if payload.kind not in ("display", "inline"):
        payload.kind = kind
    return payload, True


def scan_docx(pkg: Package, *, store: Optional[EquationStore] = None,
              include_legacy: bool = True) -> List[OwnObject]:
    store = store or (EquationStore(pkg, EquationStore.find(pkg)) if EquationStore.find(pkg) else None)
    out: List[OwnObject] = []
    seen_ids: Dict[str, int] = {}
    from .ooxml import word_story_parts
    for part in word_story_parts(pkg):
        if not pkg.has(part):
            continue
        root = pkg.root(part)
        claimed_units: List[etree._Element] = []
        for unit, anchor, sdt in _walk_word_anchor_units(pkg, part, root):
            claimed_units.append(unit)
            tag = _sdt_tag(sdt) if sdt is not None else None
            eq_id = eq_id_from_tag(tag)
            refs = _word_refs(pkg, part, unit)
            docpr = _own_docpr(unit)
            if docpr is None and sdt is not None:
                docpr = _own_docpr(sdt)
            if eq_id is None and docpr is not None:
                eq_id = eq_id_from_text(docpr.get("descr")) or eq_id_from_text(docpr.get("name"))
            para = _word_anchor_para(unit, sdt)
            if eq_id is None:
                eq_id = _bookmark_eq_id(para)
            payloads = _collect_payloads(pkg, refs)
            for rec in payloads.values():
                if eq_id is None and rec.id:
                    eq_id = rec.id
                    break
            store_rec = store.get(eq_id) if (store is not None and eq_id) else None
            sources = dict(payloads)
            if store_rec is not None:
                sources["customXml"] = store_rec
            kind_guess = _word_kind(unit, para, sdt)
            issues: List[str] = []
            # legacy OMML inside an own-tagged content control
            legacy_unit = _first_omml_in(unit)
            legacy = legacy_unit is not None and not payloads
            if legacy and not eq_id:
                eq_id = _bookmark_eq_id(para)
            payload, has_payload = _merge_payloads(sources, eq_id, kind_guess, issues)
            if eq_id is None:
                eq_id = payload.id if has_payload else None
            obj = OwnObject(
                id=eq_id, kind=kind_guess, host="docx", part=part, anchor=anchor,
                unit=unit, para=para, payload=payload,
                sources=list(sources.keys()), issues=issues, legacy=legacy,
                legacy_unit=legacy_unit, refs=refs, sdt=sdt, docpr=docpr,
                has_payload=has_payload,
            )
            if legacy and legacy_unit is not None:
                obj.kind = _word_kind(unit, para, sdt)
            _register_id(obj, seen_ids)
            out.append(obj)
        if include_legacy:
            claimed = set()
            for u in claimed_units:
                claimed.update(u.iter())
            for el in iter_visible(root):
                if not isinstance(el.tag, str):
                    continue
                if el.tag not in (m_("oMathPara"), m_("oMath")):
                    continue
                if el.tag == m_("oMath") and any(
                        isinstance(a.tag, str) and a.tag == m_("oMathPara")
                        for a in el.iterancestors()):
                    continue
                if el in claimed:
                    continue
                if any(a in claimed for a in el.iterancestors()):
                    continue
                if _in_deleted(el):
                    continue
                para = nearest(el, w_("p"))
                sdt_anc = nearest(el, w_("sdt"))
                tag = _sdt_tag(sdt_anc) if sdt_anc is not None else None
                eq_id = eq_id_from_tag(tag) or _bookmark_eq_id(para)
                kind = "display" if el.tag == m_("oMathPara") else (
                    "display" if _paragraph_has_only(para, el) else "inline")
                payload = EquationPayload(id=eq_id or new_equation_id(), kind=kind)
                obj = OwnObject(id=eq_id, kind=kind, host="docx", part=part,
                                anchor="omml", unit=el, para=para, payload=payload,
                                issues=["legacy_omml"], legacy=True, legacy_unit=el,
                                sdt=sdt_anc, has_payload=False)
                _register_id(obj, seen_ids)
                out.append(obj)
    # store records without an anchor are listed as orphans at the end
    if store is not None:
        anchored = {o.id for o in out if o.id}
        for rec in store.all():
            if rec.id not in anchored:
                out.append(OwnObject(id=rec.id, kind=rec.kind, host="docx", part=store.part,
                                     anchor="orphan", unit=None, payload=rec,
                                     sources=["customXml"], issues=["orphan_record"],
                                     has_payload=True))
    return out


def _in_deleted(el: Optional[etree._Element]) -> bool:
    cur = el
    while cur is not None and isinstance(cur.tag, str):
        if cur.tag in (w_("del"), w_("moveFrom")):
            return True
        cur = cur.getparent()
    return False


def _first_omml_in(unit: etree._Element) -> Optional[etree._Element]:
    for el in unit.iter():
        if isinstance(el.tag, str) and el.tag in (m_("oMathPara"), m_("oMath")):
            return el
    return None


def _register_id(obj: OwnObject, seen: Dict[str, int]) -> None:
    if not obj.id:
        return
    if obj.id in seen:
        obj.duplicate = True
        obj.issues.append("duplicate_id")
    seen[obj.id] = seen.get(obj.id, 0) + 1


# --- PowerPoint scanning -------------------------------------------------------
def _nvpr_of(shape: etree._Element) -> Optional[etree._Element]:
    tag = localname(shape.tag)
    if tag == "pic":
        return shape.find(p_("nvPicPr") + "/" + p_("nvPr"))
    if tag == "sp":
        return shape.find(p_("nvSpPr") + "/" + p_("nvPr"))
    if tag == "graphicFrame":
        return shape.find(p_("nvGraphicFramePr") + "/" + p_("nvPr"))
    if tag == "grpSp":
        return shape.find(p_("nvGrpSpPr") + "/" + p_("nvPr"))
    return None


def cnvpr_of(shape: etree._Element) -> Optional[etree._Element]:
    tag = localname(shape.tag)
    if tag == "pic":
        return shape.find(p_("nvPicPr") + "/" + p_("cNvPr"))
    if tag == "sp":
        return shape.find(p_("nvSpPr") + "/" + p_("cNvPr"))
    if tag == "graphicFrame":
        return shape.find(p_("nvGraphicFramePr") + "/" + p_("cNvPr"))
    if tag == "grpSp":
        return shape.find(p_("nvGrpSpPr") + "/" + p_("cNvPr"))
    return None


def shape_tags(pkg: Package, slide_part: str, shape: etree._Element) -> Tuple[Dict[str, str], Optional[str]]:
    nvpr = _nvpr_of(shape)
    if nvpr is None:
        return {}, None
    cd = nvpr.find(p_("custDataLst"))
    if cd is None:
        return {}, None
    tref = cd.find(p_("tags"))
    if tref is None:
        return {}, None
    rid = tref.get(rq("id"))
    target = pkg.rels(slide_part).resolve_part(rid) if rid else None
    if not target or not pkg.has(target):
        return {}, None
    root = pkg.root(target)
    out: Dict[str, str] = {}
    for t in root.findall(p_("tag")):
        name = t.get("name")
        if name:
            out[name.upper()] = t.get("val", "")
    return out, target


def shape_xfrm(shape: etree._Element) -> Optional[Dict[str, int]]:
    tag = localname(shape.tag)
    if tag == "graphicFrame":
        xfrm = shape.find(p_("xfrm"))
    elif tag == "pic" or tag == "sp":
        xfrm = shape.find(p_("spPr") + "/" + a_("xfrm"))
    elif tag == "grpSp":
        xfrm = shape.find(p_("grpSpPr") + "/" + a_("xfrm"))
    else:
        xfrm = None
    if xfrm is None:
        return None
    off = xfrm.find(a_("off"))
    ext = xfrm.find(a_("ext"))
    if off is None or ext is None:
        return None
    try:
        return {"x": int(off.get("x", "0")), "y": int(off.get("y", "0")),
                "cx": int(ext.get("cx", "0")), "cy": int(ext.get("cy", "0"))}
    except ValueError:
        return None


def _tag_id(tags: Dict[str, str]) -> Optional[str]:
    for key in ("FEQ_ID", "MEQ_EQUATION", "EQE_ID"):
        val = tags.get(key)
        if val:
            if val.startswith("eq_"):
                return val
            found = eq_id_from_text(val)
            if found:
                return found
    return None


def _tag_rev(tags: Dict[str, str]) -> Optional[int]:
    for key in ("FEQ_REV", "EQE_REV", "MEQ_REV"):
        val = tags.get(key)
        if val:
            try:
                return int(val)
            except ValueError:
                pass
    return None


def scan_pptx(pkg: Package, *, store: Optional[EquationStore] = None,
              include_notes: bool = False, include_legacy: bool = True) -> List[OwnObject]:
    from .ooxml import pptx_slide_parts
    store = store or (EquationStore(pkg, EquationStore.find(pkg)) if EquationStore.find(pkg) else None)
    out: List[OwnObject] = []
    seen_ids: Dict[str, int] = {}
    for part in pptx_slide_parts(pkg, include_notes=include_notes):
        if not pkg.has(part):
            continue
        root = pkg.root(part)
        collected: List[etree._Element] = []
        inner: List[etree._Element] = []
        for el in iter_visible(root):
            if not isinstance(el.tag, str):
                continue
            if localname(el.tag) in ("pic", "graphicFrame", "sp"):
                if any(a in collected for a in el.iterancestors()):
                    continue
                collected.append(el)
        for shape in collected:
            if not _in_sp_tree(shape):
                continue
            tag = localname(shape.tag)
            tags, tags_part = shape_tags(pkg, part, shape)
            cnv = cnvpr_of(shape)
            refs = _pptx_refs(pkg, part, shape)
            payloads = _collect_payloads(pkg, refs)
            progid_ole = None
            ole_el = None
            for el in shape.iter():
                if isinstance(el.tag, str) and localname(el.tag) == "oleObj":
                    ole_el = el
                    progid_ole = el.get("progId") or el.get("progid")
                    break
            is_own = bool(payloads) or is_formularly_progid(progid_ole)
            eq_id = _tag_id(tags)
            if eq_id is None and cnv is not None:
                eq_id = eq_id_from_text(cnv.get("descr")) or eq_id_from_text(cnv.get("name"))
            if eq_id is None:
                for rec in payloads.values():
                    if rec.id:
                        eq_id = rec.id
                        break
            has_omml = any(isinstance(e.tag, str) and e.tag in (m_("oMathPara"), m_("oMath"))
                           for e in shape.iter())
            if tag == "sp" and has_omml and not is_own:
                if not include_legacy:
                    continue
                math_el = _first_omml_in(shape)
                payload = EquationPayload(id=eq_id or new_equation_id(), kind="display")
                obj = OwnObject(id=eq_id, kind="display", host="pptx", part=part,
                                anchor="sp", unit=shape, shape=shape, payload=payload,
                                issues=["legacy_omml"], legacy=True, legacy_unit=math_el,
                                refs=refs, shape_id=cnv.get("id") if cnv is not None else None,
                                xfrm=shape_xfrm(shape), tags=tags, tags_part=tags_part,
                                docpr=cnv, has_payload=False)
                _register_id(obj, seen_ids)
                out.append(obj)
                continue
            if not is_own and not (tags and eq_id):
                continue
            if not is_own and tag != "pic":
                # a text shape carrying only tags is not an own object unless the store knows it
                if not (store is not None and eq_id and store.get(eq_id) is not None):
                    continue
            store_rec = store.get(eq_id) if (store is not None and eq_id) else None
            sources = dict(payloads)
            if store_rec is not None:
                sources["customXml"] = store_rec
            issues: List[str] = []
            kind = "display"
            payload, has_payload = _merge_payloads(sources, eq_id, kind, issues)
            if eq_id is None and has_payload:
                eq_id = payload.id
            if not has_payload and tags and eq_id:
                # tags carry identity and revision only
                rev = _tag_rev(tags) or 1
                payload = EquationPayload(id=eq_id, rev=rev, kind=kind)
                issues.append("missing_payload")
            obj = OwnObject(
                id=eq_id, kind=kind, host="pptx", part=part, anchor=tag, unit=shape,
                shape=shape, payload=payload, sources=list(sources.keys()),
                issues=issues, legacy=False, legacy_unit=None, refs=refs,
                docpr=cnv, shape_id=cnv.get("id") if cnv is not None else None,
                xfrm=shape_xfrm(shape), tags=tags, tags_part=tags_part,
                has_payload=has_payload,
            )
            _register_id(obj, seen_ids)
            out.append(obj)
    if store is not None:
        anchored = {o.id for o in out if o.id}
        for rec in store.all():
            if rec.id not in anchored:
                out.append(OwnObject(id=rec.id, kind=rec.kind, host="pptx", part=store.part,
                                     anchor="orphan", unit=None, payload=rec,
                                     sources=["customXml"], issues=["orphan_record"],
                                     has_payload=True))
    return out


def _in_sp_tree(shape: etree._Element) -> bool:
    cur = shape.getparent()
    while cur is not None:
        if isinstance(cur.tag, str) and localname(cur.tag) in ("spTree", "grpSp"):
            return True
        cur = cur.getparent()
    return False


def scan_package(source, *, include_notes: bool = False) -> Tuple[str, Package, List[OwnObject]]:
    pkg = source if isinstance(source, Package) else Package(source)
    from .ooxml import detect_host
    host = detect_host(pkg)
    if host == "docx":
        return host, pkg, scan_docx(pkg)
    return host, pkg, scan_pptx(pkg, include_notes=include_notes)


# --- counters -----------------------------------------------------------------
def next_docpr_id(root: etree._Element) -> int:
    mx = 0
    for el in root.iter():
        if isinstance(el.tag, str) and localname(el.tag) == "docPr":
            try:
                mx = max(mx, int(el.get("id", "0")))
            except ValueError:
                pass
    return mx + 1


def next_sdt_id(root: etree._Element) -> int:
    mx = 0
    for el in root.iter(w_("sdtPr")):
        idel = el.find(w_("id"))
        if idel is not None:
            try:
                mx = max(mx, int(idel.get(w_("val"), "0")))
            except ValueError:
                pass
    return mx + 1


def next_bookmark_id(root: etree._Element) -> int:
    mx = 0
    for el in root.iter(w_("bookmarkStart")):
        try:
            mx = max(mx, int(el.get(w_("id"), "0")))
        except ValueError:
            pass
    return mx + 1


def next_shape_id(root: etree._Element) -> int:
    mx = 1
    for el in root.iter():
        if isinstance(el.tag, str) and localname(el.tag) == "cNvPr":
            try:
                mx = max(mx, int(el.get("id", "0")))
            except ValueError:
                pass
    return mx + 1


def _core(eq_id: str) -> str:
    return eq_id[3:] if eq_id.startswith("eq_") else eq_id


def _ensure_image_types(pkg: Package) -> None:
    ct = pkg.content_types()
    ct.ensure_default("png", CT_PNG)
    ct.ensure_default("svg", CT_SVG)


# --- Word media + builders ------------------------------------------------------
def word_add_media(pkg: Package, part: str, payload: EquationPayload, picture) -> Dict[str, str]:
    core = _core(payload.id)
    png_part = f"word/media/feq_{core}.png"
    svg_part = f"word/media/feq_{core}.svg"
    pkg.write_bytes(png_part, picture.png)
    pkg.write_bytes(svg_part, picture.svg)
    _ensure_image_types(pkg)
    rels = pkg.rels(part)
    return {
        "png": png_part, "svg": svg_part,
        "rid_png": rels.ensure_part_rel(RT_IMAGE, png_part),
        "rid_svg": rels.ensure_part_rel(RT_IMAGE, svg_part),
    }


_WPDRAW = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
_SVG_EXT_URI = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"


def build_word_drawing(payload: EquationPayload, picture, *, rid_png: str,
                       rid_svg: Optional[str], docpr_id: int) -> etree._Element:
    cx, cy = picture.extent_emu()
    inline = etree.Element(wp_("inline"), nsmap={"wp": WP})
    for k in ("distT", "distB", "distL", "distR"):
        inline.set(k, "0")
    extent = etree.SubElement(inline, wp_("extent"))
    extent.set("cx", str(cx))
    extent.set("cy", str(cy))
    effect = etree.SubElement(inline, wp_("effectExtent"))
    for k in ("l", "t", "r", "b"):
        effect.set(k, "0")
    docpr = etree.SubElement(inline, wp_("docPr"))
    docpr.set("id", str(docpr_id))
    docpr.set("name", f"Formularly Equation {payload.id}")
    docpr.set("descr", alt_text_for(payload.id, payload.rev))
    cnv = etree.SubElement(inline, wp_("cNvGraphicFramePr"))
    locks = etree.SubElement(cnv, a_("graphicFrameLocks"))
    locks.set("noChangeAspect", "1")
    graphic = etree.SubElement(inline, a_("graphic"))
    gdata = etree.SubElement(graphic, a_("graphicData"))
    gdata.set("uri", "http://schemas.openxmlformats.org/drawingml/2006/picture")
    pic = etree.SubElement(gdata, pic_("pic"))
    nv = etree.SubElement(pic, pic_("nvPicPr"))
    cnvp = etree.SubElement(nv, pic_("cNvPr"))
    cnvp.set("id", "0")
    cnvp.set("name", f"feq_{_core(payload.id)}.png")
    cnvp.set("descr", alt_text_for(payload.id, payload.rev))
    etree.SubElement(nv, pic_("cNvPicPr"))
    fill = etree.SubElement(pic, pic_("blipFill"))
    blip = etree.SubElement(fill, a_("blip"))
    blip.set(rq("embed"), rid_png)
    if rid_svg:
        ext_lst = etree.SubElement(blip, a_("extLst"))
        ext = etree.SubElement(ext_lst, a_("ext"))
        ext.set("uri", _SVG_EXT_URI)
        svg_blip = etree.SubElement(ext, asvg_("svgBlip"), nsmap={"asvg": ASVG})
        svg_blip.set(rq("embed"), rid_svg)
    stretch = etree.SubElement(fill, a_("stretch"))
    etree.SubElement(stretch, a_("fillRect"))
    sppr = etree.SubElement(pic, pic_("spPr"))
    xfrm = etree.SubElement(sppr, a_("xfrm"))
    off = etree.SubElement(xfrm, a_("off"))
    off.set("x", "0")
    off.set("y", "0")
    aext = etree.SubElement(xfrm, a_("ext"))
    aext.set("cx", str(cx))
    aext.set("cy", str(cy))
    geom = etree.SubElement(sppr, a_("prstGeom"))
    geom.set("prst", "rect")
    etree.SubElement(geom, a_("avLst"))
    return inline


def _vml_picture_shape(payload: EquationPayload, picture, *, rid_png: str,
                       shape_id: str, ole: bool) -> etree._Element:
    w_pt, h_pt = picture.width_pt, picture.height_pt
    shape = etree.Element(v__("shape"), nsmap={"v": V})
    shape.set("id", shape_id)
    shape.set("type", "#_x0000_t75")
    shape.set("style", f"width:{w_pt:.2f}pt;height:{h_pt:.2f}pt")
    if ole:
        shape.set(o__("ole"), "")
    img = etree.SubElement(shape, v__("imagedata"))
    img.set(rq("id"), rid_png)
    img.set(o__("title"), "")
    return shape


def _vml_shapetype() -> etree._Element:
    st = etree.Element(v__("shapetype"), nsmap={"v": V, "o": O})
    st.set("id", "_x0000_t75")
    st.set("coordsize", "21600,21600")
    st.set(o__("spt"), "75")
    st.set(o__("preferrelative"), "t")
    st.set("path", "m@4@5l@4@11@9@11@9@5xe")
    st.set("filled", "f")
    st.set("stroked", "f")
    stroke = etree.SubElement(st, v__("stroke"))
    stroke.set("joinstyle", "miter")
    formulas = etree.SubElement(st, v__("formulas"))
    for f in ("if lineDrawn pixelLineWidth 0", "sum @0 1 0", "sum 0 0 @1",
              "prod @2 1 2", "prod @3 21600 pixelWidth", "prod @3 21600 pixelHeight",
              "sum @0 0 1", "prod @6 1 2", "prod @7 21600 pixelWidth",
              "sum @8 21600 0", "prod @7 21600 pixelHeight", "sum @10 21600 0"):
        fe = etree.SubElement(formulas, v__("f"))
        fe.set("eqn", f)
    path = etree.SubElement(st, v__("path"))
    path.set(o__("extrusionok"), "f")
    path.set("gradientshapeok", "t")
    path.set(o__("connecttype"), "rect")
    lock = etree.SubElement(st, o__("lock"))
    lock.set(v__("ext"), "edit")
    lock.set("aspectratio", "t")
    return st


def _object_id(eq_id: str) -> str:
    import hashlib
    digest = hashlib.sha1(eq_id.encode("utf-8")).digest()
    return "_" + str(int.from_bytes(digest[:4], "big") % 2_000_000_000 + 1)


def word_add_ole(pkg: Package, part: str, payload: EquationPayload) -> str:
    core = _core(payload.id)
    ole_part = f"word/embeddings/feq_{core}.bin"
    pkg.write_bytes(ole_part, cfb.build_equation_ole(payload.to_json()))
    ct = pkg.content_types()
    ct.ensure_override("/" + ole_part, CT_OLE_OBJECT)
    pkg.rels(part).ensure_part_rel(RT_OLE_OBJECT, ole_part)
    return ole_part


def make_word_own_element(pkg: Package, part: str, payload: EquationPayload, picture, *,
                          kind: str = "display", anchor: str = "drawing",
                          docpr_id: Optional[int] = None, sdt_id: Optional[int] = None,
                          wrap_sdt: bool = True, position: Optional[int] = None
                          ) -> Tuple[etree._Element, Dict[str, str]]:
    """Build a complete Word anchor (content control wrapping a picture run)."""
    root = pkg.root(part)
    if docpr_id is None:
        docpr_id = next_docpr_id(root)
    if sdt_id is None:
        sdt_id = next_sdt_id(root)
    refs: Dict[str, str] = {}
    run = etree.Element(w_("r"))
    if anchor == "object":
        media = word_add_media(pkg, part, payload, picture)
        ole_part = word_add_ole(pkg, part, payload)
        refs.update({"png": media["png"], "ole": ole_part})
        obj = etree.SubElement(run, w_("object"))
        obj.set(w_("dxaOrig"), str(int(round(picture.width_pt * 20))))
        obj.set(w_("dyaOrig"), str(int(round(picture.height_pt * 20))))
        obj.append(_vml_shapetype())
        shape_id = f"feq_{_core(payload.id)}"
        obj.append(_vml_picture_shape(payload, picture, rid_png=media["rid_png"],
                                      shape_id=shape_id, ole=True))
        ole = etree.SubElement(obj, o__("OLEObject"))
        ole.set("Type", "Embed")
        ole.set("ProgID", "Formularly.Equation")
        ole.set("ShapeID", shape_id)
        ole.set("DrawAspect", "Content")
        ole.set("ObjectID", _object_id(payload.id))
        ole.set(rq("id"), pkg.rels(part).part_target(ole_part)["id"])
    else:
        media = word_add_media(pkg, part, payload, picture)
        refs.update({"png": media["png"], "svg": media["svg"]})
        drawing = etree.SubElement(run, w_("drawing"))
        inline = build_word_drawing(payload, picture, rid_png=media["rid_png"],
                                    rid_svg=media["rid_svg"], docpr_id=docpr_id)
        drawing.append(inline)
    if kind != "display":
        if position is None:
            position = -int(round(picture.descent_pt * 2))
        if position:
            rpr = etree.Element(w_("rPr"))
            pos = etree.SubElement(rpr, w_("position"))
            pos.set(w_("val"), str(int(position)))
            run.insert(0, rpr)
    unit = run
    if wrap_sdt:
        unit = build_word_sdt(payload.id, [run], sdt_id=sdt_id)
    return unit, refs


def build_word_sdt(eq_id: str, content: List[etree._Element], *, sdt_id: int,
                   alias: str = "Formularly Equation") -> etree._Element:
    sdt = etree.Element(w_("sdt"))
    sdtpr = etree.SubElement(sdt, w_("sdtPr"))
    al = etree.SubElement(sdtpr, w_("alias"))
    al.set(w_("val"), alias)
    tag = etree.SubElement(sdtpr, w_("tag"))
    tag.set(w_("val"), f"feq:v1:{eq_id}")
    sid = etree.SubElement(sdtpr, w_("id"))
    sid.set(w_("val"), str(int(sdt_id)))
    body = etree.SubElement(sdt, w_("sdtContent"))
    for el in content:
        body.append(el)
    return sdt


# --- PowerPoint media + builders -------------------------------------------------
def pptx_add_media(pkg: Package, slide_part: str, payload: EquationPayload, picture) -> Dict[str, str]:
    core = _core(payload.id)
    png_part = f"ppt/media/feq_{core}.png"
    svg_part = f"ppt/media/feq_{core}.svg"
    pkg.write_bytes(png_part, picture.png)
    pkg.write_bytes(svg_part, picture.svg)
    _ensure_image_types(pkg)
    rels = pkg.rels(slide_part)
    return {
        "png": png_part, "svg": svg_part,
        "rid_png": rels.ensure_part_rel(RT_IMAGE, png_part),
        "rid_svg": rels.ensure_part_rel(RT_IMAGE, svg_part),
    }


def build_pptx_picture(payload: EquationPayload, picture, *, rid_png: str,
                       rid_svg: Optional[str], shape_id: int, x: int, y: int,
                       cx: Optional[int] = None, cy: Optional[int] = None,
                       name: Optional[str] = None) -> etree._Element:
    if cx is None or cy is None:
        ecx, ecy = picture.extent_emu()
        cx = cx if cx is not None else ecx
        cy = cy if cy is not None else ecy
    pic = etree.Element(p_("pic"))
    nv = etree.SubElement(pic, p_("nvPicPr"))
    cnv = etree.SubElement(nv, p_("cNvPr"))
    cnv.set("id", str(int(shape_id)))
    cnv.set("name", name or f"Formularly Equation {payload.id}")
    cnv.set("descr", alt_text_for(payload.id, payload.rev))
    cnp = etree.SubElement(nv, p_("cNvPicPr"))
    locks = etree.SubElement(cnp, a_("picLocks"))
    locks.set("noChangeAspect", "1")
    etree.SubElement(nv, p_("nvPr"))
    fill = etree.SubElement(pic, p_("blipFill"))
    blip = etree.SubElement(fill, a_("blip"))
    blip.set(rq("embed"), rid_png)
    if rid_svg:
        ext_lst = etree.SubElement(blip, a_("extLst"))
        ext = etree.SubElement(ext_lst, a_("ext"))
        ext.set("uri", _SVG_EXT_URI)
        svg_blip = etree.SubElement(ext, asvg_("svgBlip"), nsmap={"asvg": ASVG})
        svg_blip.set(rq("embed"), rid_svg)
    stretch = etree.SubElement(fill, a_("stretch"))
    etree.SubElement(stretch, a_("fillRect"))
    sppr = etree.SubElement(pic, p_("spPr"))
    xfrm = etree.SubElement(sppr, a_("xfrm"))
    off = etree.SubElement(xfrm, a_("off"))
    off.set("x", str(int(x)))
    off.set("y", str(int(y)))
    ext_el = etree.SubElement(xfrm, a_("ext"))
    ext_el.set("cx", str(int(cx)))
    ext_el.set("cy", str(int(cy)))
    geom = etree.SubElement(sppr, a_("prstGeom"))
    geom.set("prst", "rect")
    etree.SubElement(geom, a_("avLst"))
    return pic


def pptx_add_ole(pkg: Package, slide_part: str, payload: EquationPayload) -> str:
    core = _core(payload.id)
    ole_part = f"ppt/embeddings/feq_{core}.bin"
    pkg.write_bytes(ole_part, cfb.build_equation_ole(payload.to_json()))
    pkg.content_types().ensure_override("/" + ole_part, CT_OLE_OBJECT)
    pkg.rels(slide_part).ensure_part_rel(RT_OLE_OBJECT, ole_part)
    return ole_part


def build_pptx_ole_frame(payload: EquationPayload, picture, *, ole_rid: str,
                         rid_png: str, rid_svg: Optional[str], shape_id: int,
                         x: int, y: int, cx: Optional[int] = None,
                         cy: Optional[int] = None) -> etree._Element:
    ecx, ecy = picture.extent_emu()
    cx = cx if cx is not None else ecx
    cy = cy if cy is not None else ecy
    frame = etree.Element(p_("graphicFrame"))
    nv = etree.SubElement(frame, p_("nvGraphicFramePr"))
    cnv = etree.SubElement(nv, p_("cNvPr"))
    cnv.set("id", str(int(shape_id)))
    cnv.set("name", f"Formularly Equation {payload.id}")
    cnv.set("descr", alt_text_for(payload.id, payload.rev))
    cnvframe = etree.SubElement(nv, p_("cNvGraphicFramePr"))
    locks = etree.SubElement(cnvframe, a_("graphicFrameLocks"))
    locks.set("noGrp", "1")
    etree.SubElement(nv, p_("nvPr"))
    xfrm = etree.SubElement(frame, p_("xfrm"))
    off = etree.SubElement(xfrm, a_("off"))
    off.set("x", str(int(x)))
    off.set("y", str(int(y)))
    ext = etree.SubElement(xfrm, a_("ext"))
    ext.set("cx", str(int(cx)))
    ext.set("cy", str(int(cy)))
    graphic = etree.SubElement(frame, a_("graphic"))
    gdata = etree.SubElement(graphic, a_("graphicData"))
    gdata.set("uri", "http://schemas.openxmlformats.org/presentationml/2006/ole")
    alt = etree.SubElement(gdata, mc_("AlternateContent"), nsmap={"mc": MC})
    choice = etree.SubElement(alt, mc_("Choice"))
    choice.set("Requires", "v")
    for branch, with_pic in ((choice, False), (etree.SubElement(alt, mc_("Fallback")), True)):
        ole = etree.SubElement(branch, p_("oleObj"))
        ole.set("name", "Formularly Equation")
        ole.set(rq("id"), ole_rid)
        ole.set("imgW", str(int(ecx)))
        ole.set("imgH", str(int(ecy)))
        ole.set("progId", "Formularly.Equation")
        etree.SubElement(ole, p_("embed"))
        if with_pic:
            pic = etree.SubElement(ole, p_("pic"))
            nvp = etree.SubElement(pic, p_("nvPicPr"))
            cp = etree.SubElement(nvp, p_("cNvPr"))
            cp.set("id", "0")
            cp.set("name", f"feq_{_core(payload.id)}.png")
            etree.SubElement(nvp, p_("cNvPicPr"))
            etree.SubElement(nvp, p_("nvPr"))
            fill = etree.SubElement(pic, p_("blipFill"))
            blip = etree.SubElement(fill, a_("blip"))
            blip.set(rq("embed"), rid_png)
            if rid_svg:
                ext_lst = etree.SubElement(blip, a_("extLst"))
                ex = etree.SubElement(ext_lst, a_("ext"))
                ex.set("uri", _SVG_EXT_URI)
                sb = etree.SubElement(ex, asvg_("svgBlip"), nsmap={"asvg": ASVG})
                sb.set(rq("embed"), rid_svg)
            stretch = etree.SubElement(fill, a_("stretch"))
            etree.SubElement(stretch, a_("fillRect"))
            sppr = etree.SubElement(pic, p_("spPr"))
            xf = etree.SubElement(sppr, a_("xfrm"))
            o2 = etree.SubElement(xf, a_("off"))
            o2.set("x", "0")
            o2.set("y", "0")
            e2 = etree.SubElement(xf, a_("ext"))
            e2.set("cx", str(int(ecx)))
            e2.set("cy", str(int(ecy)))
            geom = etree.SubElement(sppr, a_("prstGeom"))
            geom.set("prst", "rect")
            etree.SubElement(geom, a_("avLst"))
    return frame


def ensure_shape_tags(pkg: Package, slide_part: str, shape: etree._Element,
                      values: Dict[str, str]) -> str:
    """Attach or update a private ``p:tags`` part on ``shape``; returns part name."""
    nvpr = _nvpr_of(shape)
    if nvpr is None:
        raise ValueError("shape has no non-visual properties")
    cd = nvpr.find(p_("custDataLst"))
    existing_part = None
    existing_rid = None
    if cd is not None:
        tref = cd.find(p_("tags"))
        if tref is not None:
            existing_rid = tref.get(rq("id"))
            existing_part = pkg.rels(slide_part).resolve_part(existing_rid) if existing_rid else None
    if existing_part and pkg.has(existing_part):
        # never share one tags part between shapes
        users = 0
        root = pkg.root(slide_part)
        for other in root.iter():
            if not isinstance(other.tag, str):
                continue
            onv = _nvpr_of(other) if localname(other.tag) in ("pic", "sp", "graphicFrame", "grpSp") else None
            if onv is None:
                continue
            ocd = onv.find(p_("custDataLst"))
            if ocd is None:
                continue
            otr = ocd.find(p_("tags"))
            if otr is not None and pkg.rels(slide_part).resolve_part(otr.get(rq("id")) or "") == existing_part:
                users += 1
        if users <= 1:
            troot = pkg.root(existing_part)
            _set_tags(troot, values)
            pkg.touch(existing_part)
            return existing_part
    new_part = pkg.next_free_name("ppt/tags/tag{n}.xml")
    troot = etree.Element(p_("tagLst"), nsmap={"p": P})
    _set_tags(troot, values)
    pkg.put_root(new_part, troot)
    pkg.content_types().ensure_default("xml", "application/xml")
    pkg.content_types().ensure_override("/" + new_part, CT_TAGS)
    rid = pkg.rels(slide_part).ensure_part_rel(RT_TAGS, new_part)
    if cd is None:
        cd = etree.SubElement(nvpr, p_("custDataLst"))
    tref = cd.find(p_("tags"))
    if tref is None:
        tref = etree.SubElement(cd, p_("tags"))
    tref.set(rq("id"), rid)
    pkg.touch(slide_part)
    return new_part


def _set_tags(tag_root: etree._Element, values: Dict[str, str]) -> None:
    existing = {}
    for t in tag_root.findall(p_("tag")):
        name = (t.get("name") or "").upper()
        if name:
            existing[name] = t
    for name, val in values.items():
        key = name.upper()
        if key in existing:
            existing[key].set("val", str(val))
        else:
            el = etree.SubElement(tag_root, p_("tag"))
            el.set("name", name)
            el.set("val", str(val))


def make_pptx_own_shape(pkg: Package, slide_part: str, payload: EquationPayload,
                        picture, *, x: int = 914400, y: int = 914400,
                        cx: Optional[int] = None, cy: Optional[int] = None,
                        shape_id: Optional[int] = None, anchor: str = "pic",
                        tags: bool = True) -> Tuple[etree._Element, Dict[str, str]]:
    root = pkg.root(slide_part)
    if shape_id is None:
        shape_id = next_shape_id(root)
    media = pptx_add_media(pkg, slide_part, payload, picture)
    refs = {"png": media["png"], "svg": media["svg"]}
    if anchor == "ole":
        ole_part = pptx_add_ole(pkg, slide_part, payload)
        refs["ole"] = ole_part
        ole_rid = pkg.rels(slide_part).part_target(ole_part)["id"]
        shape = build_pptx_ole_frame(payload, picture, ole_rid=ole_rid,
                                     rid_png=media["rid_png"], rid_svg=media["rid_svg"],
                                     shape_id=shape_id, x=x, y=y, cx=cx, cy=cy)
    else:
        shape = build_pptx_picture(payload, picture, rid_png=media["rid_png"],
                                   rid_svg=media["rid_svg"], shape_id=shape_id,
                                   x=x, y=y, cx=cx, cy=cy)
    if tags:
        values = {
            "FEQ_ID": payload.id, "FEQ_REV": str(payload.rev),
            "FEQ_KIND": payload.kind, "FEQ_HASH": payload.semantic_hash or "",
        }
        refs["tags"] = ensure_shape_tags(pkg, slide_part, shape, values)
    return shape, refs


# --- payload synchronisation ---------------------------------------------------
def sync_payload(pkg: Package, obj: OwnObject, payload: EquationPayload,
                 store: Optional[EquationStore] = None, *,
                 update_alt: bool = True, save_store: bool = False) -> EquationPayload:
    """Write ``payload`` into every stored copy of an object (package, pictures, OLE)."""
    payload = payload.clone()
    payload.recompute_hashes()
    if store is not None:
        store.upsert(payload)
        if save_store:
            store.save()
    text = payload.to_json()
    for key, part in obj.refs.items():
        if not part or not pkg.has(part):
            continue
        if key in ("png", "image", "image_png"):
            raw = pkg.read_bytes(part)
            if raw.startswith(PNG_SIGNATURE):
                pkg.write_bytes(part, pngmeta.write_png_text(raw, {"formularly.equation": text}))
        elif key == "svg":
            raw = pkg.read_bytes(part)
            try:
                pkg.write_bytes(part, svgpayload.embed_svg_payload(raw, text,
                                                                   eq_id=payload.id,
                                                                   rev=payload.rev))
            except Exception:  # noqa: BLE001
                pass
        elif key == "ole":
            raw = pkg.read_bytes(part)
            try:
                cfb_file = cfb.read_cfb(raw)
                streams = {k.rsplit("/", 1)[-1]: v for k, v in cfb_file.streams.items()}
                stream_names = {k for k in streams if k.lower().strip() in (
                    "equation", "formularly equation", "formularlyequation")}
                if not stream_names:
                    stream_names = {"Formularly Equation"}
                for name in stream_names:
                    streams[name] = text.encode("utf-8")
                streams.setdefault("\x01CompObj", cfb.build_compobj())
                streams.setdefault("\x01Ole", b"\x01\x00\x00\x02\x08\x00\x00\x00" + b"\x00" * 12)
                streams.setdefault("\x03ObjInfo", bytes.fromhex("000003000400"))
                pkg.write_bytes(part, cfb.build_cfb(streams, root_clsid=cfb.FORMULARLY_CLSID))
            except Exception:  # noqa: BLE001
                pass
    if update_alt:
        _update_alt_text(obj, payload)
    if obj.part and pkg.has(obj.part):
        pkg.touch(obj.part)
    # tags carry the revision
    if obj.tags_part and pkg.has(obj.tags_part) and obj.host == "pptx":
        troot = pkg.root(obj.tags_part)
        _set_tags(troot, {"FEQ_ID": payload.id, "FEQ_REV": str(payload.rev),
                          "FEQ_KIND": payload.kind})
        pkg.touch(obj.tags_part)
    return payload


def _update_alt_text(obj: OwnObject, payload: EquationPayload) -> None:
    descr = alt_text_for(payload.id, payload.rev)
    if obj.docpr is not None:
        obj.docpr.set("descr", descr)
        name = obj.docpr.get("name") or ""
        if obj.host == "docx" and name.startswith("Formularly Equation"):
            obj.docpr.set("name", f"Formularly Equation {payload.id}")
    # nested picture/shape non-visual properties carry the same description
    for scope in (obj.unit, obj.shape):
        if scope is None:
            continue
        for el in scope.iter():
            if not isinstance(el.tag, str) or localname(el.tag) != "cNvPr":
                continue
            if el is obj.docpr:
                continue
            el.set("descr", descr)
