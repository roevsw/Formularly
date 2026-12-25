"""Document-level services over Formularly equation objects.

Every service opens a .docx or .pptx package, operates on the equation
objects it finds through :mod:`feqdoc.codec`, and writes the package back with
all stored copies (customXml, pictures, embedded object, tags) in agreement.
"""
from __future__ import annotations

import copy
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from lxml import etree

from . import codec, numbering, ommlast, render
from .contract import (A, A14, ALT_TEXT_PREFIX, ASVG, CT_OLE_OBJECT, FORMULARLY_PROGIDS,
                       M, MC, P, R, RT_IMAGE, RT_OLE_OBJECT, RT_TAGS, W, WP,
                       alt_text_for, clark, eq_id_from_bookmark, eq_id_from_tag,
                       is_formularly_progid, localname, new_bookmark_name,
                       new_equation_id, number_bookmark_name, utcnow)
from .ooxml import (Package, compatibility_mode, detect_host,
                    ensure_settings_compat_mode, nearest, p as p_, pic as pic_,
                    rq, w as w_, wp as wp_, a as a_, m as m_, mc as mc_,
                    iter_visible, pptx_slide_parts, word_story_parts)
from .payload import EquationPayload
from .store import EquationStore


def _load(source) -> Tuple[str, Package]:
    pkg = source if isinstance(source, Package) else Package(source)
    return detect_host(pkg), pkg


def _store_for(pkg: Package, host: str, *, create: bool = False) -> Optional[EquationStore]:
    part = EquationStore.find(pkg)
    if part is not None:
        return EquationStore(pkg, part)
    if create:
        return EquationStore.open(pkg, host)
    return None


def _norm_color(color: str) -> str:
    c = str(color).strip()
    if re.fullmatch(r"[0-9A-Fa-f]{6}", c):
        return "#" + c.lower()
    if re.fullmatch(r"[0-9A-Fa-f]{3}", c):
        return "#" + "".join(ch * 2 for ch in c.lower())
    return c


# --- inspection ----------------------------------------------------------------
def inspect(source) -> Dict[str, Any]:
    host, pkg = _load(source)
    store = _store_for(pkg, host)
    objs = codec.scan_docx(pkg, store=store) if host == "docx" else codec.scan_pptx(pkg, store=store)
    items = []
    for o in objs:
        p = o.payload
        items.append({
            "id": o.id, "rev": p.rev if o.has_payload else None,
            "kind": o.kind, "part": o.part, "anchor": o.anchor,
            "legacy": o.legacy, "sources": list(o.sources),
            "issues": list(o.issues), "has_payload": o.has_payload,
            "latex": p.latex if o.has_payload else None,
            "rendered": p.rendered if o.has_payload else {},
            "numbering": p.numbering if o.has_payload else None,
            "refs": dict(o.refs), "shape_id": o.shape_id, "xfrm": o.xfrm,
        })
    own = [i for i in items if not i["legacy"] and i["anchor"] != "orphan"]
    legacy = [i for i in items if i["legacy"]]
    orphans = [i for i in items if i["anchor"] == "orphan"]
    return {
        "host": host,
        "store": store.part if store is not None else None,
        "objects": items,
        "counts": {"own": len(own), "legacy": len(legacy), "orphan": len(orphans),
                   "total": len(items)},
        "issues": [{"id": i["id"], "issue": iss} for i in items for iss in i["issues"]],
    }


# --- geometry ------------------------------------------------------------------
def _find_run(el: etree._Element) -> Optional[etree._Element]:
    cur = el
    while cur is not None:
        if isinstance(cur.tag, str) and cur.tag == w_("r"):
            return cur
        cur = cur.getparent()
    return None


def _set_position(run: Optional[etree._Element], half_points: Optional[int]) -> None:
    if run is None:
        return
    rpr = run.find(w_("rPr"))
    if half_points is None or half_points == 0:
        if rpr is not None:
            pos = rpr.find(w_("position"))
            if pos is not None:
                rpr.remove(pos)
                if len(rpr) == 0:
                    run.remove(rpr)
        return
    if rpr is None:
        rpr = etree.Element(w_("rPr"))
        run.insert(0, rpr)
    pos = rpr.find(w_("position"))
    if pos is None:
        pos = etree.Element(w_("position"))
        rpr.append(pos)
    pos.set(w_("val"), str(int(half_points)))


def _apply_extents(pkg: Package, obj: codec.OwnObject, picture, *,
                   natural: bool = True) -> Dict[str, int]:
    """Resize the anchor to the rendered picture (or keep its displayed size)."""
    cx, cy = picture.extent_emu()
    if obj.host == "docx":
        unit = obj.unit
        if unit is None:
            return {}
        for ext in unit.iter(wp_("extent")):
            if natural:
                ext.set("cx", str(cx))
                ext.set("cy", str(cy))
        for ext in unit.iter(a_("ext")):
            if ext.getparent() is not None and localname(ext.getparent().tag) == "xfrm":
                if natural:
                    ext.set("cx", str(cx))
                    ext.set("cy", str(cy))
        for shape in unit.iter():
            if not isinstance(shape.tag, str):
                continue
            if localname(shape.tag) == "shape" and shape.get("style"):
                style = re.sub(r"width:[^;]+", f"width:{picture.width_pt:.2f}pt", shape.get("style"))
                style = re.sub(r"height:[^;]+", f"height:{picture.height_pt:.2f}pt", style)
                shape.set("style", style)
            if localname(shape.tag) == "object":
                shape.set(w_("dxaOrig"), str(int(round(picture.width_pt * 20))))
                shape.set(w_("dyaOrig"), str(int(round(picture.height_pt * 20))))
        drawing = next((e for e in unit.iter() if isinstance(e.tag, str) and e.tag == w_("drawing")), None)
        obj_el = next((e for e in unit.iter() if isinstance(e.tag, str) and e.tag == w_("object")), None)
        run = _find_run(drawing if drawing is not None else (obj_el if obj_el is not None else unit))
        if obj.kind == "display":
            _set_position(run, None)
        else:
            _set_position(run, -int(round(picture.descent_pt * 2)))
        pkg.touch(obj.part)
        return {"cx": cx, "cy": cy}
    if obj.shape is not None:
        tag = localname(obj.shape.tag)
        if tag == "graphicFrame":
            xfrm = obj.shape.find(p_("xfrm"))
        else:
            xfrm = obj.shape.find(p_("spPr") + "/" + a_("xfrm"))
        if xfrm is not None:
            ext = xfrm.find(a_("ext"))
            if ext is not None and natural:
                ext.set("cx", str(cx))
                ext.set("cy", str(cy))
        pkg.touch(obj.part)
        return {"cx": cx, "cy": cy}
    return {}


def _write_picture_parts(pkg: Package, obj: codec.OwnObject, picture) -> int:
    written = 0
    refs = obj.refs or {}
    png_part = refs.get("png") or refs.get("image_png")
    if png_part and pkg.has(png_part) and (pkg.read_bytes(png_part).startswith(codec.PNG_SIGNATURE)):
        pkg.write_bytes(png_part, picture.png)
        written += 1
    svg_part = refs.get("svg")
    if svg_part and pkg.has(svg_part):
        pkg.write_bytes(svg_part, picture.svg)
        written += 1
    return written


# --- formatting ------------------------------------------------------------------
def _style_changes(payload: EquationPayload, *, size_pt=None, color=None, font=None,
                   bold=None, italic=None) -> Tuple[EquationPayload, bool]:
    p = payload.clone()
    style = dict(p.style or {})
    before = dict(style)
    if size_pt is not None:
        style["size_pt"] = float(size_pt)
    if color is not None:
        style["color"] = _norm_color(color)
    if font is not None:
        style["font"] = str(font)
    if bold is not None:
        style["bold"] = bool(bold)
    if italic is not None:
        style["italic"] = bool(italic)
    p.style = style
    p.recompute_hashes()
    return p, style != before


def format_all(source, *, out: Optional[str] = None, size_pt: Optional[float] = None,
               color: Optional[str] = None, font: Optional[str] = None,
               bold: Optional[bool] = None, italic: Optional[bool] = None,
               regenerate: bool = False, dpi: int = render.DEFAULT_DPI,
               ids: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    host, pkg = _load(source)
    store = _store_for(pkg, host)
    objs = (codec.scan_docx(pkg, store=store) if host == "docx"
            else codec.scan_pptx(pkg, store=store))
    wanted = set(ids) if ids is not None else None
    if store is None and any(not o.legacy and o.anchor != "orphan" and o.id for o in objs):
        store = _store_for(pkg, host, create=True)
    processed = 0
    updated_ids: List[str] = []
    re_rendered = 0
    for obj in objs:
        if obj.legacy or obj.anchor == "orphan" or not obj.has_payload or obj.id is None:
            continue
        if wanted is not None and obj.id not in wanted:
            continue
        processed += 1
        payload, style_changed = _style_changes(
            obj.payload, size_pt=size_pt, color=color, font=font, bold=bold, italic=italic)
        needs_render = regenerate or style_changed or not payload.rendered
        if not needs_render and not style_changed:
            continue
        if needs_render:
            picture = render.render_payload(payload, dpi=dpi)
            payload.rendered = picture.metrics()
            picture = render.embed_in_picture(picture, payload)
            re_rendered += 1
            _write_picture_parts(pkg, obj, picture)
            _apply_extents(pkg, obj, picture, natural=True)
        elif style_changed:
            _apply_extents(pkg, obj, _picture_from_metrics(payload), natural=False)
        payload = payload.bump(source="editor")
        codec.sync_payload(pkg, obj, payload, store, save_store=False)
        updated_ids.append(obj.id or "")
    if host == "docx" and processed:
        ensure_settings_compat_mode(pkg, 15)
    if store is not None:
        store.save()
    data = pkg.save(out)
    return {"equations": processed, "updated": len(updated_ids),
            "re_rendered": re_rendered, "ids": updated_ids,
            "bytes": len(data)}


class _MetricsPicture:
    """Adapter exposing the extent/descent attributes from stored metrics."""

    def __init__(self, payload: EquationPayload):
        r = payload.rendered or {}
        self.width_pt = float(r.get("width_pt") or 12.0)
        self.height_pt = float(r.get("height_pt") or 12.0)
        self.ascent_pt = float(r.get("ascent_pt") or self.height_pt * 0.78)
        self.descent_pt = float(r.get("descent_pt") or (self.height_pt - self.ascent_pt))

    def extent_emu(self) -> Tuple[int, int]:
        return (max(1, int(round(self.width_pt * 12700))),
                max(1, int(round(self.height_pt * 12700))))


def _picture_from_metrics(payload: EquationPayload) -> _MetricsPicture:
    return _MetricsPicture(payload)


# --- fallback regeneration --------------------------------------------------------
def regenerate_fallbacks(source, *, out: Optional[str] = None,
                         dpi: int = render.DEFAULT_DPI,
                         ids: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    host, pkg = _load(source)
    store = _store_for(pkg, host)
    objs = (codec.scan_docx(pkg, store=store) if host == "docx"
            else codec.scan_pptx(pkg, store=store))
    wanted = set(ids) if ids is not None else None
    if store is None and any(not o.legacy and o.anchor != "orphan" and o.id for o in objs):
        store = _store_for(pkg, host, create=True)
    regenerated: List[str] = []
    skipped: List[Dict[str, str]] = []
    for obj in objs:
        if obj.legacy or obj.anchor == "orphan" or not obj.has_payload or obj.id is None:
            continue
        if wanted is not None and obj.id not in wanted:
            continue
        if not any(k in obj.refs for k in ("png", "svg", "image_png")):
            skipped.append({"id": obj.id, "reason": "no_picture_parts"})
            continue
        picture = render.render_payload(obj.payload, dpi=dpi)
        payload = obj.payload.clone()
        payload.rendered = picture.metrics()
        picture = render.embed_in_picture(picture, payload)
        written = _write_picture_parts(pkg, obj, picture)
        payload = payload.bump(source="editor")
        _apply_extents(pkg, obj, picture, natural=True)
        codec.sync_payload(pkg, obj, payload, store, save_store=False)
        regenerated.append(obj.id)
    if host == "docx" and regenerated:
        ensure_settings_compat_mode(pkg, 15)
    if store is not None:
        store.save()
    data = pkg.save(out)
    return {"regenerated": regenerated, "skipped": skipped, "bytes": len(data)}


# --- legacy OMML conversion --------------------------------------------------------
def _legacy_latex(el: etree._Element) -> Optional[str]:
    try:
        from equation_editor.eqbridge.omml import omml_to_latex  # type: ignore
        text = omml_to_latex(el)
        if text:
            return text
    except Exception:  # noqa: BLE001
        pass
    return None


def _legacy_payload(obj: codec.OwnObject, store: Optional[EquationStore],
                    kind: str) -> Tuple[EquationPayload, Any]:
    existing = store.get(obj.id) if (store is not None and obj.id) else None
    base = existing.clone() if existing is not None else EquationPayload(
        id=obj.id or new_equation_id(), kind=kind)
    el = obj.legacy_unit
    if el is None:
        raise ValueError("legacy object has no OMML unit")
    math_el = el.find(m_("oMath")) if el.tag == m_("oMathPara") else el
    ast = ommlast.omml_to_ast(math_el if math_el is not None else el, kind=kind)
    latex = _legacy_latex(el) or ommlast.ast_to_latex(ast)
    base.kind = kind
    if ast.get("children"):
        base.ast = ast
    if latex:
        base.latex = latex
    base.legacy_omml = etree.tostring(el, encoding="unicode")
    base.source = "omml"
    base.rev = int(base.rev) + 1 if existing is not None else max(1, int(base.rev))
    now = utcnow()
    base.updated = now
    base.created = base.created or now
    return base, el


def _retag_sdt(sdt: etree._Element, eq_id: str, *, alias: str = "Formularly Equation") -> None:
    sdtpr = sdt.find(w_("sdtPr"))
    if sdtpr is None:
        sdtpr = etree.SubElement(sdt, w_("sdtPr"))
        sdt.insert(0, sdtpr)
    lock = sdtpr.find(w_("lock"))
    if lock is not None:
        sdtpr.remove(lock)
    al = sdtpr.find(w_("alias"))
    if al is None:
        al = etree.Element(w_("alias"))
        sdtpr.insert(0, al)
    al.set(w_("val"), alias)
    tag = sdtpr.find(w_("tag"))
    if tag is None:
        tag = etree.Element(w_("tag"))
        sdtpr.insert(1, tag)
    tag.set(w_("val"), f"feq:v1:{eq_id}")


def _new_paragraph() -> etree._Element:
    return etree.Element(w_("p"))


def _ensure_display_centred(p: etree._Element) -> None:
    """Centre a display equation paragraph that has no tab-stop layout."""
    ppr = p.find(w_("pPr"))
    if ppr is not None and ppr.find(w_("tabs")) is not None:
        return
    if ppr is None:
        ppr = etree.Element(w_("pPr"))
        p.insert(0, ppr)
    from .ooxml import W_PPR_ORDER, ensure_child_in_order
    jc = ppr.find(w_("jc"))
    if jc is None:
        jc = etree.Element(w_("jc"))
        jc.set(w_("val"), "center")
        ensure_child_in_order(ppr, jc, W_PPR_ORDER)
    elif jc.get(w_("val")) not in ("center",):
        jc.set(w_("val"), "center")



def _wrap_paragraph_in_sdt(p: etree._Element, eq_id: str, sdt_id: int) -> etree._Element:
    parent = p.getparent()
    idx = list(parent).index(p)
    parent.remove(p)
    sdt = codec.build_word_sdt(eq_id, [p], sdt_id=sdt_id)
    parent.insert(idx, sdt)
    return sdt


def _insert_word_legacy_run(pkg: Package, obj: codec.OwnObject, payload: EquationPayload,
                            picture, run: etree._Element, refs: Dict[str, str]) -> None:
    unit = obj.legacy_unit
    sdt = obj.sdt
    if sdt is not None:
        parent = unit.getparent()
        if parent is None:
            raise ValueError("legacy equation has no parent")
        parent.replace(unit, run)
        _retag_sdt(sdt, payload.id)
        pkg.touch(obj.part)
        return
    parent = unit.getparent()
    if parent is None:
        raise ValueError("legacy equation has no parent")
    if obj.kind == "display":
        root = pkg.root(obj.part)
        if parent.tag == w_("p"):
            p = parent
            parent.replace(unit, run)
        else:
            p = _new_paragraph()
            parent.replace(unit, p)
            p.append(run)
        _ensure_display_centred(p)
        _wrap_paragraph_in_sdt(p, payload.id, codec.next_sdt_id(root))
    else:
        new_sdt = codec.build_word_sdt(payload.id, [run], sdt_id=codec.next_sdt_id(pkg.root(obj.part)))
        parent.replace(unit, new_sdt)
    pkg.touch(obj.part)


def convert_legacy(source, *, out: Optional[str] = None, anchor: str = "drawing",
                   dpi: int = render.DEFAULT_DPI, ids: Optional[Sequence[str]] = None,
                   compat_mode: Optional[int] = 15) -> Dict[str, Any]:
    """Turn legacy OMML equations into Formularly own equation objects."""
    host, pkg = _load(source)
    store = _store_for(pkg, host)
    objs = (codec.scan_docx(pkg, store=store) if host == "docx"
            else codec.scan_pptx(pkg, store=store))
    wanted = set(ids) if ids is not None else None
    if store is None and any(o.legacy for o in objs):
        store = _store_for(pkg, host, create=True)
    converted: List[Dict[str, Any]] = []
    skipped: List[Dict[str, str]] = []
    for obj in objs:
        if not obj.legacy or obj.legacy_unit is None:
            continue
        if wanted is not None and obj.id not in wanted:
            continue
        if obj.legacy_unit is not None and _in_deleted(obj.legacy_unit):
            skipped.append({"id": obj.id or "", "reason": "tracked_change_deletion"})
            continue
        try:
            payload, el = _legacy_payload(obj, store, obj.kind)
        except Exception as exc:  # noqa: BLE001
            skipped.append({"id": obj.id or "", "reason": f"unreadable:{exc}"})
            continue
        picture = render.render_payload(payload, dpi=dpi)
        payload.rendered = picture.metrics()
        payload.recompute_hashes()
        picture = render.embed_in_picture(picture, payload)
        if host == "docx":
            run, refs = codec.make_word_own_element(
                pkg, obj.part, payload, picture, kind=obj.kind, anchor=anchor,
                wrap_sdt=False)
            docpr = next((e for e in run.iter() if isinstance(e.tag, str) and localname(e.tag) == "docPr"), None)
            _insert_word_legacy_run(pkg, obj, payload, picture, run, refs)
            obj.docpr = docpr
        else:
            refs = _convert_pptx_legacy(pkg, obj, payload, picture)
        obj.refs = refs
        obj.has_payload = True
        payload = payload.bump(source="omml")
        codec.sync_payload(pkg, obj, payload, store, save_store=False)
        converted.append({"id": payload.id, "part": obj.part, "kind": obj.kind,
                          "anchor": obj.anchor, "rev": payload.rev})
    if compat_mode is not None and host == "docx" and converted:
        ensure_settings_compat_mode(pkg, compat_mode)
    if store is not None:
        store.save()
    data = pkg.save(out)
    return {"converted": converted, "count": len(converted), "skipped": skipped,
            "bytes": len(data)}


def _in_deleted(el: Optional[etree._Element]) -> bool:
    cur = el
    while cur is not None and isinstance(cur.tag, str):
        if cur.tag in (w_("del"), w_("moveFrom")):
            return True
        cur = cur.getparent()
    return False


def _convert_pptx_legacy(pkg: Package, obj: codec.OwnObject,
                         payload: EquationPayload, picture) -> Dict[str, str]:
    slide = obj.part
    root = pkg.root(slide)
    sp_tree = root.find(".//" + p_("spTree"))
    old_sp = obj.shape
    if sp_tree is None or old_sp is None:
        raise ValueError("legacy slide shape missing")
    container = old_sp
    while container.getparent() is not None and container.getparent() is not sp_tree:
        container = container.getparent()
    if container.getparent() is not sp_tree:
        raise ValueError("legacy slide shape missing")
    idx = list(sp_tree).index(container)
    xfrm = obj.xfrm or {"x": 914400, "y": 914400, "cx": 914400, "cy": 457200}
    cx, cy = picture.extent_emu()
    x = int(xfrm["x"] + max(0, (xfrm["cx"] - cx) // 2))
    y = int(xfrm["y"] + max(0, (xfrm["cy"] - cy) // 2))
    old_cnv = codec.cnvpr_of(old_sp)
    shape_id = int(old_cnv.get("id")) if (old_cnv is not None and old_cnv.get("id")) else codec.next_shape_id(root)
    old_nvpr = codec._nvpr_of(old_sp)
    old_tags_ref = None
    if old_nvpr is not None:
        cd = old_nvpr.find(p_("custDataLst"))
        if cd is not None:
            old_tags_ref = cd.find(p_("tags"))
    # read a visible number from the legacy text box before it goes away
    legacy_display = None
    if payload.numbering and payload.numbering.get("display"):
        legacy_display = str(payload.numbering["display"])
    else:
        text = "".join(t.text or "" for t in old_sp.iter() if isinstance(t.tag, str) and localname(t.tag) == "t")
        m = re.search(r"\(?\d+(?:[.\-]\d+)*\)?\s*$", text.strip())
        if m and text.strip() != m.group(0).strip():
            legacy_display = m.group(0).strip()
    media = codec.pptx_add_media(pkg, slide, payload, picture)
    pic = codec.build_pptx_picture(payload, picture, rid_png=media["rid_png"],
                                   rid_svg=media["rid_svg"], shape_id=shape_id,
                                   x=x, y=y, cx=cx, cy=cy)
    if old_tags_ref is not None:
        nvpr = pic.find(p_("nvPicPr") + "/" + p_("nvPr"))
        if nvpr is not None:
            cd = etree.SubElement(nvpr, p_("custDataLst"))
            cd.append(copy.deepcopy(old_tags_ref))
    sp_tree.remove(container)
    sp_tree.insert(idx, pic)
    refs = {"png": media["png"], "svg": media["svg"]}
    codec.ensure_shape_tags(pkg, slide, pic, {
        "FEQ_ID": payload.id, "FEQ_REV": str(payload.rev),
        "FEQ_KIND": payload.kind, "FEQ_HASH": payload.semantic_hash or "",
    })
    obj.shape = pic
    obj.shape_id = str(shape_id)
    obj.tags_part = codec.shape_tags(pkg, slide, pic)[1]
    if legacy_display:
        root2 = pkg.root(slide)
        sp_tree2 = root2.find(".//" + p_("spTree"))
        if sp_tree2 is not None:
            number_shape = numbering._companion_shape(
                codec.next_shape_id(root2), payload.id, legacy_display,
                int(x + cx + 91440), int(y), max(457200, 120000 * max(2, len(legacy_display)) + 91440), int(cy))
            sp_tree2.insert(list(sp_tree2).index(pic) + 1, number_shape)
            payload.numbering = dict(payload.numbering or {})
            payload.numbering.update({"enabled": True, "display": legacy_display,
                                      "shape": numbering._companion_name(payload.id)})
    pkg.touch(slide)
    return refs


# --- own object -> Word / PowerPoint native equation ---------------------------------
def _cleanup_media(pkg: Package, eq_id: str) -> int:
    core = eq_id[3:] if eq_id.startswith("eq_") else eq_id
    removed = 0
    candidates = [n for n in list(pkg.names())
                  if re.search(rf"(?:^|/)feq_{re.escape(core)}\.(?:png|svg|bin)$", n)]
    for part in candidates:
        # only drop the part when no relationship targets it any more
        referenced = False
        for rels_name in list(pkg.names()):
            if not rels_name.endswith(".rels"):
                continue
            for it in pkg.rels(_source_of_rels(rels_name)).items():
                if it["target_mode"] == "External":
                    continue
                from .ooxml import resolve_part
                if resolve_part(_source_of_rels(rels_name), it["target"]) == part:
                    referenced = True
                    break
            if referenced:
                break
        if not referenced:
            pkg.remove(part)
            pkg.content_types().remove_override("/" + part)
            removed += 1
    return removed


def _source_of_rels(name: str) -> str:
    from .ooxml import source_from_rels
    return source_from_rels(name) or ""


def _cleanup_refs_for(pkg: Package, eq_id: str) -> None:
    core = eq_id[3:] if eq_id.startswith("eq_") else eq_id
    pattern = re.compile(rf"(?:^|/)feq_{re.escape(core)}\.(?:png|svg|bin)$")
    for rels_name in list(pkg.names()):
        if not rels_name.endswith(".rels"):
            continue
        src = _source_of_rels(rels_name)
        rels = pkg.rels(src)
        for it in list(rels.items()):
            if it["target_mode"] == "External":
                continue
            from .ooxml import resolve_part
            target = resolve_part(src, it["target"])
            if pattern.search(target):
                rels.remove(it["id"])


def _omml_for_payload(payload: EquationPayload) -> etree._Element:
    if payload.legacy_omml:
        try:
            from .ooxml import parse_xml
            el = parse_xml(payload.legacy_omml)
            if el.tag in (m_("oMath"), m_("oMathPara")):
                return el
        except Exception:  # noqa: BLE001
            pass
    return ommlast.ast_to_omml(payload.ast or {}, display=False)


def _plain_math(el: etree._Element) -> etree._Element:
    """Return the ``m:oMath`` inside an element (unwrapping ``m:oMathPara``)."""
    if el.tag == m_("oMathPara"):
        inner = el.find(m_("oMath"))
        return copy.deepcopy(inner) if inner is not None else el
    return copy.deepcopy(el)


def convert_to_word_equations(source, *, out: Optional[str] = None,
                              ids: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """Replace Formularly own objects with native Word/PowerPoint equations."""
    host, pkg = _load(source)
    store = _store_for(pkg, host)
    objs = (codec.scan_docx(pkg, store=store) if host == "docx"
            else codec.scan_pptx(pkg, store=store))
    wanted = set(ids) if ids is not None else None
    converted: List[str] = []
    skipped: List[Dict[str, str]] = []
    for obj in objs:
        if obj.legacy or obj.anchor == "orphan" or obj.id is None:
            continue
        if wanted is not None and obj.id not in wanted:
            continue
        try:
            omml = _plain_math(_omml_for_payload(obj.payload))
            if host == "docx":
                _word_own_to_omml(pkg, obj, omml)
            else:
                _pptx_own_to_omml(pkg, obj, omml)
        except Exception as exc:  # noqa: BLE001
            skipped.append({"id": obj.id, "reason": str(exc)})
            continue
        _cleanup_refs_for(pkg, obj.id)
        _cleanup_media(pkg, obj.id)
        if store is not None:
            store.remove(obj.id)
        converted.append(obj.id)
    if store is not None and store.dirty:
        store.save()
    data = pkg.save(out)
    return {"converted": converted, "count": len(converted), "skipped": skipped,
            "bytes": len(data)}


def _word_own_to_omml(pkg: Package, obj: codec.OwnObject, omml: etree._Element) -> None:
    unit = obj.unit
    sdt = obj.sdt
    math_el = copy.deepcopy(omml)
    if sdt is not None:
        content = codec._sdt_content(sdt)
        inner_p = content.find(w_("p")) if content is not None else None
        if inner_p is not None:
            # block-level content control: unwrap and put the math in its paragraph
            run = _own_run_in(sdt)
            if run is None:
                raise ValueError("own run not found inside content control")
            run.addprevious(math_el)
            run.getparent().remove(run)
            parent = sdt.getparent()
            idx = list(parent).index(sdt)
            parent.remove(sdt)
            parent.insert(idx, inner_p)
            pkg.touch(obj.part)
            return
        run = _own_run_in(sdt)
        if run is None:
            raise ValueError("own run not found inside content control")
        # inline control sitting inside a paragraph
        parent = sdt.getparent()
        idx = list(parent).index(sdt)
        parent.remove(sdt)
        parent.insert(idx, math_el)
        pkg.touch(obj.part)
        return
    run = _own_run_in(unit)
    if run is None:
        raise ValueError("own run not found")
    run.addprevious(math_el)
    run.getparent().remove(run)
    pkg.touch(obj.part)


def _own_run_in(el: etree._Element) -> Optional[etree._Element]:
    for node in el.iter():
        if not isinstance(node.tag, str):
            continue
        if node.tag in (w_("drawing"), w_("object"), w_("pict")):
            run = _find_run(node)
            if run is not None:
                return run
    return None


def _pptx_own_to_omml(pkg: Package, obj: codec.OwnObject, omml: etree._Element) -> None:
    slide = obj.part
    root = pkg.root(slide)
    sp_tree = root.find(".//" + p_("spTree"))
    shape = obj.shape
    if sp_tree is None or shape is None:
        raise ValueError("own shape missing")
    idx = list(sp_tree).index(shape)
    xfrm = obj.xfrm or {"x": 914400, "y": 914400, "cx": 914400, "cy": 457200}
    cnv = codec.cnvpr_of(shape)
    shape_id = int(cnv.get("id")) if (cnv is not None and cnv.get("id")) else codec.next_shape_id(root)
    sp = etree.Element(p_("sp"))
    nv = etree.SubElement(sp, p_("nvSpPr"))
    c = etree.SubElement(nv, p_("cNvPr"))
    c.set("id", str(shape_id))
    c.set("name", f"Equation {obj.id}")
    c.set("descr", _alt_title(obj.payload))
    cs = etree.SubElement(nv, p_("cNvSpPr"))
    cs.set("txBox", "1")
    etree.SubElement(nv, p_("nvPr"))
    sppr = etree.SubElement(sp, p_("spPr"))
    xf = etree.SubElement(sppr, a_("xfrm"))
    off = etree.SubElement(xf, a_("off"))
    off.set("x", str(int(xfrm["x"])))
    off.set("y", str(int(xfrm["y"])))
    ext = etree.SubElement(xf, a_("ext"))
    ext.set("cx", str(int(xfrm["cx"])))
    ext.set("cy", str(int(xfrm["cy"])))
    geom = etree.SubElement(sppr, a_("prstGeom"))
    geom.set("prst", "rect")
    etree.SubElement(geom, a_("avLst"))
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
    a14m = etree.SubElement(choice, clark(A14, "m"))
    para_math = etree.SubElement(a14m, m_("oMathPara"))
    para_pr = etree.SubElement(para_math, m_("oMathParaPr"))
    jc = etree.SubElement(para_pr, m_("jc"))
    jc.set(m_("val"), "center")
    para_math.append(copy.deepcopy(omml))
    fallback = etree.SubElement(alt, mc_("Fallback"))
    r = etree.SubElement(fallback, a_("r"))
    rpr = etree.SubElement(r, a_("rPr"))
    rpr.set("lang", "en-US")
    t = etree.SubElement(r, a_("t"))
    t.text = "Equation: " + (obj.payload.latex or "")
    sp_tree.remove(shape)
    sp_tree.insert(idx, sp)
    pkg.touch(slide)


def _alt_title(payload: EquationPayload) -> str:
    return alt_text_for(payload.id, payload.rev)


# --- reconciliation ---------------------------------------------------------------
def reconcile(source, *, out: Optional[str] = None, fix: bool = True,
              prune_orphans: bool = False,
              dpi: int = render.DEFAULT_DPI) -> Dict[str, Any]:
    host, pkg = _load(source)
    store = _store_for(pkg, host)
    objs = (codec.scan_docx(pkg, store=store) if host == "docx"
            else codec.scan_pptx(pkg, store=store))
    if store is None and any(not o.legacy and o.anchor != "orphan" and o.id for o in objs):
        store = _store_for(pkg, host, create=True)
    report: Dict[str, Any] = {"rekeyed": [], "synced": [], "orphans_removed": [],
                              "issues": [], "legacy": 0}
    seen: set = set()
    for obj in objs:
        if obj.anchor == "orphan":
            if fix and prune_orphans and store is not None and obj.id:
                store.remove(obj.id)
                report["orphans_removed"].append(obj.id)
            else:
                report["issues"].append({"id": obj.id, "issue": "orphan_record"})
            continue
        if obj.legacy:
            report["legacy"] += 1
            continue
        if obj.id is None:
            report["issues"].append({"id": None, "issue": "unidentified_object", "part": obj.part})
            continue
        if obj.id in seen:
            if not fix:
                report["issues"].append({"id": obj.id, "issue": "duplicate_id", "part": obj.part})
                continue
            old_id = obj.id
            new_id = new_equation_id()
            _rekey_object(pkg, obj, new_id, store)
            report["rekeyed"].append({"from": old_id, "to": new_id, "part": obj.part})
            seen.add(new_id)
            continue
        seen.add(obj.id)
        for issue in obj.issues:
            if issue == "stale_store" and fix and obj.has_payload and store is not None:
                store.upsert(obj.payload)
                report["synced"].append({"id": obj.id, "source": "picture"})
            elif issue == "missing_payload":
                report["issues"].append({"id": obj.id, "issue": issue, "part": obj.part})
            elif issue.startswith("payload_conflict"):
                report["issues"].append({"id": obj.id, "issue": issue, "part": obj.part})
        # a store record newer than the pictures wins
        rec = store.get(obj.id) if store is not None else None
        if (rec is not None and obj.has_payload and int(rec.rev) > int(obj.payload.rev)):
            codec.sync_payload(pkg, obj, rec, store, save_store=False)
            report["synced"].append({"id": obj.id, "source": "package"})
    if fix and store is not None:
        store.save()
    data = pkg.save(out)
    report["bytes"] = len(data)
    return report


def _clone_media_for_rekey(pkg: Package, obj: codec.OwnObject, new_id: str) -> None:
    """Give a rekeyed object its own media parts so payloads stay unambiguous.

    Word and PowerPoint may share one image part between two copies of the
    same picture; the embedded payload can only name one equation id, so the
    rekeyed copy gets freshly named parts and updated relationships.
    """
    if not obj.part or obj.host not in ("docx", "pptx"):
        return
    prefix = "word/media" if obj.host == "docx" else "ppt/media"
    core = new_id[3:] if new_id.startswith("eq_") else new_id
    rels = pkg.rels(obj.part)
    old_rids = {it["id"]: it for it in rels.items() if it["target_mode"] != "External"}
    lookup = {}
    from .ooxml import resolve_part, relative_target
    for rid, it in old_rids.items():
        lookup[resolve_part(obj.part, it["target"])] = rid
    new_refs: Dict[str, str] = {}
    for key in list(obj.refs):
        old_part = obj.refs.get(key)
        if not old_part or not pkg.has(old_part):
            continue
        ext = old_part.rsplit(".", 1)[-1].lower()
        if ext not in ("png", "svg", "bin"):
            new_refs[key] = old_part
            continue
        new_part = f"{prefix}/feq_{core}.{ext}" if ext != "bin" else (
            f"{'word' if obj.host == 'docx' else 'ppt'}/embeddings/feq_{core}.bin")
        pkg.write_bytes(new_part, pkg.read_bytes(old_part))
        if ext == "png":
            pkg.content_types().ensure_default("png", "image/png")
        elif ext == "svg":
            pkg.content_types().ensure_default("svg", "image/svg+xml")
        else:
            pkg.content_types().ensure_override("/" + new_part, CT_OLE_OBJECT)
        rel_type = RT_OLE_OBJECT if ext == "bin" else RT_IMAGE
        new_rid = rels.add(rel_type, relative_target(obj.part, new_part))
        old_rid = lookup.get(old_part)
        if old_rid:
            for el in obj.unit.iter():
                if not isinstance(el.tag, str):
                    continue
                for attr in (rq("embed"), rq("id"), rq("link")):
                    if el.get(attr) == old_rid:
                        el.set(attr, new_rid)
        new_refs[key] = new_part
    obj.refs = new_refs
    pkg.touch(obj.part)


def _rekey_object(pkg: Package, obj: codec.OwnObject, new_id: str,
                  store: EquationStore) -> None:
    old_id = obj.id or ""
    payload = obj.payload.clone() if obj.has_payload else EquationPayload(id=new_id, kind=obj.kind)
    payload.id = new_id
    payload.rev = int(payload.rev) + 1
    payload.updated = utcnow()
    if obj.sdt is not None:
        _retag_sdt(obj.sdt, new_id)
        sdtpr = obj.sdt.find(w_("sdtPr"))
        if sdtpr is not None:
            idel = sdtpr.find(w_("id"))
            if idel is not None:
                idel.set(w_("val"), str(codec.next_sdt_id(pkg.root(obj.part))))
    if obj.host == "docx":
        # rename identity and number bookmarks in the paragraph
        old_core = old_id[3:] if old_id.startswith("eq_") else old_id
        new_core = new_id[3:]
        scopes = [obj.sdt] if obj.sdt is not None else []
        if obj.para is not None:
            scopes.append(obj.para)
        for scope in scopes:
            for b in scope.iter(w_("bookmarkStart")):
                name = b.get(w_("name")) or ""
                if name.endswith(old_core) and (name.startswith("feq_eq_") or name.startswith("meq_eq_")
                                                or name.startswith("feqnum_") or name.startswith("meqnum_")):
                    b.set(w_("name"), name[: len(name) - len(old_core)] + new_core)
    if obj.docpr is not None:
        obj.docpr.set("name", f"Formularly Equation {new_id}")
        obj.docpr.set("descr", alt_text_for(new_id, payload.rev))
    if obj.shape is not None:
        cnv = codec.cnvpr_of(obj.shape)
        if cnv is not None:
            cnv.set("descr", alt_text_for(new_id, payload.rev))
            if (cnv.get("name") or "").startswith("Formularly Equation"):
                cnv.set("name", f"Formularly Equation {new_id}")
    payload.recompute_hashes()
    _clone_media_for_rekey(pkg, obj, new_id)
    codec.sync_payload(pkg, obj, payload, store, save_store=False)
    obj.id = new_id
    obj.payload = payload


# --- validation ---------------------------------------------------------------------
def validate(source) -> Dict[str, Any]:
    host, pkg = _load(source)
    pkg_report = pkg.validate()
    issues: List[Dict[str, Any]] = []
    for msg in pkg_report["issues"]:
        issues.append({"code": "package", "detail": msg})
    store = _store_for(pkg, host)
    objs = (codec.scan_docx(pkg, store=store) if host == "docx"
            else codec.scan_pptx(pkg, store=store))
    seen_ids: Dict[str, str] = {}
    counts = {"own": 0, "legacy": 0, "orphan": 0}
    for obj in objs:
        if obj.anchor == "orphan":
            counts["orphan"] += 1
            issues.append({"code": "orphan_record", "detail": obj.id or ""})
            continue
        if obj.legacy:
            counts["legacy"] += 1
            continue
        counts["own"] += 1
        if obj.id is None:
            issues.append({"code": "unidentified", "detail": obj.part})
        elif obj.id in seen_ids:
            issues.append({"code": "duplicate_id", "detail": obj.id})
        else:
            seen_ids[obj.id] = obj.part
        for iss in obj.issues:
            issues.append({"code": iss.split(":")[0], "detail": obj.id or "", "part": obj.part})
        if obj.has_payload:
            for msg in obj.payload.validate():
                issues.append({"code": "payload", "detail": f"{obj.id}: {msg}"})
        # anchors must carry at least one stored copy
        if obj.has_payload and not obj.sources:
            issues.append({"code": "no_stored_copy", "detail": obj.id or ""})
    # duplicate bookmarks / sdt ids inside one part
    if host == "docx":
        for part in word_story_parts(pkg):
            if not pkg.has(part):
                continue
            root = pkg.root(part)
            names: Dict[str, int] = {}
            for b in root.iter(w_("bookmarkStart")):
                nm = b.get(w_("name")) or ""
                names[nm] = names.get(nm, 0) + 1
            for nm, n in names.items():
                if n > 1 and nm:
                    issues.append({"code": "duplicate_bookmark", "detail": f"{part}:{nm}"})
            sdt_ids: Dict[str, int] = {}
            for sdt in root.iter(w_("sdt")):
                idel = sdt.find(w_("sdtPr") + "/" + w_("id"))
                if idel is not None:
                    val = idel.get(w_("val")) or ""
                    sdt_ids[val] = sdt_ids.get(val, 0) + 1
            for val, n in sdt_ids.items():
                if n > 1 and val:
                    issues.append({"code": "duplicate_sdt_id", "detail": f"{part}:{val}"})
        mode = compatibility_mode(pkg)
        if counts["own"] and mode is not None and mode < 15:
            issues.append({"code": "compatibility_mode", "detail": str(mode)})
    return {"ok": not issues, "issues": issues, "counts": counts,
            "host": host, "store": store.part if store is not None else None}
