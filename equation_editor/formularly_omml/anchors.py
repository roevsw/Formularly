"""OOXML anchors for Formularly equation pictures in Word and PowerPoint.

Each anchor is a picture (``w:drawing/wp:inline`` in Word, ``p:pic`` or a
group with a number text box in PowerPoint) whose media parts carry the
lossless equation payload.  Inline Word pictures set ``w:position`` from the
picture baseline so they sit on the text baseline.
"""
from __future__ import annotations

import copy
import re
from typing import Any, Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET

from .astmodel import OwnEquationObject
from .opc import (
    A14_NS, A_NS, ASVG_NS, CT_PNG, CT_SVG, M_NS, MC_NS, P_NS, PIC_NS, R_NS,
    RT_IMAGE, W_NS, WP_NS, Package, clark,
)
from .picture import PictureAsset

EMU_PER_PT = 12700
SVG_EXT_URI = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"


def _q(ns: str, local: str) -> str:
    return f"{{{ns}}}{local}"


def _local(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.split("}", 1)[1] if tag.startswith("{") else tag


def _ns(tag: Any) -> str:
    if isinstance(tag, str) and tag.startswith("{"):
        return tag[1:].split("}", 1)[0]
    return ""


def _sub(parent: ET.Element, ns: str, local: str, **attrs: Any) -> ET.Element:
    el = ET.SubElement(parent, _q(ns, local))
    for k, v in attrs.items():
        if v is None:
            continue
        el.set(k if k.startswith("{") else k.replace("_", ":"), str(v))
    return el


def _alt_text(obj: OwnEquationObject) -> str:
    text = obj.linear_text().strip() or obj.latex_text().strip()
    return f"Formularly equation {obj.id}: {text}" if text else f"Formularly equation {obj.id}"


def _emu(pt: float) -> int:
    return int(round(float(pt) * EMU_PER_PT))


def _next_media_name(pkg: Package, folder: str, obj_id: str, ext: str, data: bytes) -> str:
    base = f"{folder}/formularly_{obj_id}.{ext}"
    if not pkg.has(base) or pkg.read(base) == data:
        return base
    n = 2
    while True:
        cand = f"{folder}/formularly_{obj_id}_{n}.{ext}"
        if not pkg.has(cand) or pkg.read(cand) == data:
            return cand
        n += 1


def add_picture_media(pkg: Package, folder: str, obj: OwnEquationObject,
                      asset: PictureAsset) -> Tuple[str, str]:
    """Store SVG/PNG media parts and register content types."""
    svg_name = _next_media_name(pkg, folder, obj.id, "svg", asset.svg)
    png_name = _next_media_name(pkg, folder, obj.id, "png", asset.png)
    pkg.set_bytes(svg_name, asset.svg)
    pkg.set_bytes(png_name, asset.png)
    ct = pkg.content_types()
    ct.ensure_default("svg", CT_SVG)
    ct.ensure_default("png", CT_PNG)
    ct.flush()
    return png_name, svg_name


# ---------------------------------------------------------------------------
# WordprocessingML
# ---------------------------------------------------------------------------

def _word_drawing(png_rid: str, svg_rid: str, obj: OwnEquationObject,
                  asset: PictureAsset, docpr_id: int) -> ET.Element:
    cx = _emu(asset.width_pt)
    cy = _emu(asset.height_pt)
    alt = _alt_text(obj)
    drawing = ET.Element(_q(W_NS, "drawing"))
    inline = _sub(drawing, WP_NS, "inline", distT="0", distB="0", distL="0", distR="0")
    _sub(inline, WP_NS, "extent", cx=str(cx), cy=str(cy))
    _sub(inline, WP_NS, "effectExtent", l="0", t="0", r="0", b="0")
    docpr = _sub(inline, WP_NS, "docPr", id=str(docpr_id), name=f"Formularly Equation {obj.id}",
                 descr=alt)
    cnv = _sub(inline, WP_NS, "cNvGraphicFramePr")
    _sub(cnv, A_NS, "graphicFrameLocks", noChangeAspect="1")
    graphic = _sub(inline, A_NS, "graphic")
    gdata = _sub(graphic, A_NS, "graphicData",
                 uri="http://schemas.openxmlformats.org/drawingml/2006/picture")
    pic = _sub(gdata, PIC_NS, "pic")
    nv = _sub(pic, PIC_NS, "nvPicPr")
    _sub(nv, PIC_NS, "cNvPr", id="0", name=f"formularly_{obj.id}.svg", descr=alt)
    _sub(nv, PIC_NS, "cNvPicPr")
    blipfill = _sub(pic, PIC_NS, "blipFill")
    blip = _sub(blipfill, A_NS, "blip")
    blip.set(_q(R_NS, "embed"), png_rid)
    extlst = _sub(blip, A_NS, "extLst")
    ext = _sub(extlst, A_NS, "ext", uri=SVG_EXT_URI)
    svgblip = _sub(ext, ASVG_NS, "svgBlip")
    svgblip.set(_q(R_NS, "embed"), svg_rid)
    stretch = _sub(blipfill, A_NS, "stretch")
    _sub(stretch, A_NS, "fillRect")
    sppr = _sub(pic, PIC_NS, "spPr")
    xfrm = _sub(sppr, A_NS, "xfrm")
    _sub(xfrm, A_NS, "off", x="0", y="0")
    _sub(xfrm, A_NS, "ext", cx=str(cx), cy=str(cy))
    prst = _sub(sppr, A_NS, "prstGeom", prst="rect")
    _sub(prst, A_NS, "avLst")
    return drawing


def word_picture_run(pkg: Package, doc_part: str, obj: OwnEquationObject,
                     asset: PictureAsset, *, inline: bool = True,
                     docpr_alloc: Optional[Dict[str, int]] = None) -> ET.Element:
    """Build a ``w:r`` containing the equation picture (SVG + PNG)."""
    folder = "word/media"
    png_name, svg_name = add_picture_media(pkg, folder, obj, asset)
    rels = pkg.rels(doc_part)
    png_rid = rels.ensure(RT_IMAGE, png_name)
    svg_rid = rels.ensure(RT_IMAGE, svg_name)
    rels.flush()
    if docpr_alloc is None:
        docpr_alloc = {"next": 1}
    docpr_id = docpr_alloc.get("next", 1)
    docpr_alloc["next"] = docpr_id + 1
    run = ET.Element(_q(W_NS, "r"))
    if inline and asset.baseline_pt:
        rpr = ET.SubElement(run, _q(W_NS, "rPr"))
        pos = ET.SubElement(rpr, _q(W_NS, "position"))
        pos.set(_q(W_NS, "val"), str(-int(round(asset.baseline_pt * 2))))
    run.append(_word_drawing(png_rid, svg_rid, obj, asset, docpr_id))
    return run


def ensure_centered_paragraph(paragraph: ET.Element) -> bool:
    """Centre a bare display paragraph that has no alignment or tab stops."""
    if _local(paragraph.tag) != "p" or _ns(paragraph.tag) != W_NS:
        return False
    ppr = None
    for c in paragraph:
        if _local(c.tag) == "pPr" and _ns(c.tag) == W_NS:
            ppr = c
            break
    if ppr is not None:
        if any(_local(c.tag) == "jc" for c in ppr):
            return False
        if any(_local(c.tag) == "tabs" for c in ppr):
            return False
    else:
        ppr = ET.Element(_q(W_NS, "pPr"))
        paragraph.insert(0, ppr)
    jc = ET.SubElement(ppr, _q(W_NS, "jc"))
    jc.set(_q(W_NS, "val"), "center")
    return True


def next_word_docpr_id(root: ET.Element) -> int:
    best = 0
    for el in root.iter():
        if _local(el.tag) == "docPr":
            try:
                best = max(best, int(el.get("id") or 0))
            except ValueError:
                pass
    return best + 1


# ---------------------------------------------------------------------------
# PresentationML
# ---------------------------------------------------------------------------

def _pptx_picture(png_rid: str, svg_rid: str, obj: OwnEquationObject,
                  x: int, y: int, cx: int, cy: int, shape_id: int,
                  name: Optional[str] = None) -> ET.Element:
    alt = _alt_text(obj)
    pic = ET.Element(_q(P_NS, "pic"))
    nv = _sub(pic, P_NS, "nvPicPr")
    _sub(nv, P_NS, "cNvPr", id=str(shape_id),
         name=name or f"Formularly Equation {obj.id}", descr=alt)
    cnvpic = _sub(nv, P_NS, "cNvPicPr")
    _sub(cnvpic, A_NS, "picLocks", noChangeAspect="1")
    _sub(nv, P_NS, "nvPr")
    blipfill = _sub(pic, P_NS, "blipFill")
    blip = _sub(blipfill, A_NS, "blip")
    blip.set(_q(R_NS, "embed"), png_rid)
    extlst = _sub(blip, A_NS, "extLst")
    ext = _sub(extlst, A_NS, "ext", uri=SVG_EXT_URI)
    svgblip = _sub(ext, ASVG_NS, "svgBlip")
    svgblip.set(_q(R_NS, "embed"), svg_rid)
    stretch = _sub(blipfill, A_NS, "stretch")
    _sub(stretch, A_NS, "fillRect")
    sppr = _sub(pic, P_NS, "spPr")
    xfrm = _sub(sppr, A_NS, "xfrm")
    _sub(xfrm, A_NS, "off", x=str(int(x)), y=str(int(y)))
    _sub(xfrm, A_NS, "ext", cx=str(int(cx)), cy=str(int(cy)))
    prst = _sub(sppr, A_NS, "prstGeom", prst="rect")
    _sub(prst, A_NS, "avLst")
    return pic


def _pptx_text_shape(obj: OwnEquationObject, text: str, x: int, y: int,
                     cx: int, cy: int, shape_id: int) -> ET.Element:
    sp = ET.Element(_q(P_NS, "sp"))
    nv = _sub(sp, P_NS, "nvSpPr")
    _sub(nv, P_NS, "cNvPr", id=str(shape_id), name=f"Equation number {obj.id}")
    _sub(nv, P_NS, "cNvSpPr", txBox="1")
    _sub(nv, P_NS, "nvPr")
    sppr = _sub(sp, P_NS, "spPr")
    xfrm = _sub(sppr, A_NS, "xfrm")
    _sub(xfrm, A_NS, "off", x=str(int(x)), y=str(int(y)))
    _sub(xfrm, A_NS, "ext", cx=str(int(cx)), cy=str(int(cy)))
    prst = _sub(sppr, A_NS, "prstGeom", prst="rect")
    _sub(prst, A_NS, "avLst")
    _sub(sppr, A_NS, "noFill")
    ln = _sub(sppr, A_NS, "ln")
    _sub(ln, A_NS, "noFill")
    tx = _sub(sp, P_NS, "txBody")
    _sub(tx, A_NS, "bodyPr", wrap="none", lIns="0", tIns="0", rIns="0", bIns="0",
         anchor="ctr")
    _sub(tx, A_NS, "lstStyle")
    p = _sub(tx, A_NS, "p")
    ppr = _sub(p, A_NS, "pPr", algn="r")
    r = _sub(p, A_NS, "r")
    _sub(r, A_NS, "rPr", lang="en-US")
    t = _sub(r, A_NS, "t")
    t.text = text
    return sp


def _shape_xfrm(shape: ET.Element) -> Tuple[int, int, int, int]:
    def find(el: ET.Element, ns: str, name: str) -> Optional[ET.Element]:
        for c in el:
            if _ns(c.tag) == ns and _local(c.tag) == name:
                return c
        return None

    sppr = find(shape, P_NS, "spPr")
    if sppr is not None:
        xfrm = find(sppr, A_NS, "xfrm")
        if xfrm is not None:
            off = find(xfrm, A_NS, "off")
            ext = find(xfrm, A_NS, "ext")
            if off is not None and ext is not None:
                try:
                    return (int(off.get("x") or 0), int(off.get("y") or 0),
                            int(ext.get("cx") or 0), int(ext.get("cy") or 0))
                except ValueError:
                    pass
    xfrm = find(shape, P_NS, "xfrm")
    if xfrm is not None:
        off = find(xfrm, A_NS, "off")
        ext = find(xfrm, A_NS, "ext")
        if off is not None and ext is not None:
            try:
                return (int(off.get("x") or 0), int(off.get("y") or 0),
                        int(ext.get("cx") or 0), int(ext.get("cy") or 0))
            except ValueError:
                pass
    return (0, 0, 0, 0)


def _fit_size(asset: PictureAsset, max_cx: int, max_cy: int) -> Tuple[int, int]:
    cx = max(1, _emu(asset.width_pt))
    cy = max(1, _emu(asset.height_pt))
    if max_cx and cx > max_cx:
        scale = max_cx / cx
        cx, cy = max_cx, max(1, int(cy * scale))
    if max_cy and cy > max_cy:
        scale = max_cy / cy
        cx, cy = max(1, int(cx * scale)), max_cy
    return cx, cy


def next_pptx_shape_id(root: ET.Element) -> int:
    best = 0
    for el in root.iter():
        if _local(el.tag) == "cNvPr":
            try:
                best = max(best, int(el.get("id") or 0))
            except ValueError:
                pass
    return best + 1


def pptx_picture_shape(pkg: Package, slide_part: str, obj: OwnEquationObject,
                       asset: PictureAsset, *, frame: Tuple[int, int, int, int],
                       shape_alloc: Dict[str, int],
                       extra_text: str = "") -> ET.Element:
    """Build a ``p:pic`` (or ``p:grpSp`` when a number stays beside it)."""
    png_name, svg_name = add_picture_media(pkg, "ppt/media", obj, asset)
    rels = pkg.rels(slide_part)
    png_rid = rels.ensure(RT_IMAGE, png_name)
    svg_rid = rels.ensure(RT_IMAGE, svg_name)
    rels.flush()
    fx, fy, fcx, fcy = frame
    if fcx <= 0:
        fcx = _emu(asset.width_pt)
    if fcy <= 0:
        fcy = _emu(asset.height_pt)
    if not extra_text:
        cx, cy = _fit_size(asset, fcx, fcy)
        x = fx + (fcx - cx) // 2
        y = fy + (fcy - cy) // 2
        sid = shape_alloc.get("next", 1)
        shape_alloc["next"] = sid + 1
        return _pptx_picture(png_rid, svg_rid, obj, x, y, cx, cy, sid)
    # Keep the trailing number in a group beside the equation picture.
    num_w = min(max(int(fcx * 0.14), 457200), 1828800)
    eq_area = max(1, fcx - num_w)
    cx, cy = _fit_size(asset, eq_area, fcy)
    px = (eq_area - cx) // 2
    py = (fcy - cy) // 2
    grp = ET.Element(_q(P_NS, "grpSp"))
    nv = _sub(grp, P_NS, "nvGrpSpPr")
    gid = shape_alloc.get("next", 1)
    shape_alloc["next"] = gid + 3
    _sub(nv, P_NS, "cNvPr", id=str(gid), name=f"Formularly Equation {obj.id}",
         descr=_alt_text(obj))
    _sub(nv, P_NS, "cNvGrpSpPr")
    _sub(nv, P_NS, "nvPr")
    gsppr = _sub(grp, P_NS, "grpSpPr")
    xfrm = _sub(gsppr, A_NS, "xfrm")
    _sub(xfrm, A_NS, "off", x=str(int(fx)), y=str(int(fy)))
    _sub(xfrm, A_NS, "ext", cx=str(int(fcx)), cy=str(int(fcy)))
    _sub(xfrm, A_NS, "chOff", x="0", y="0")
    _sub(xfrm, A_NS, "chExt", cx=str(int(fcx)), cy=str(int(fcy)))
    grp.append(_pptx_picture(png_rid, svg_rid, obj, px, py, cx, cy, gid + 1))
    grp.append(_pptx_text_shape(obj, extra_text, eq_area, 0, num_w, fcy, gid + 2))
    return grp


__all__ = [
    "add_picture_media", "word_picture_run", "ensure_centered_paragraph",
    "next_word_docpr_id", "pptx_picture_shape", "next_pptx_shape_id",
    "_fit_size", "_shape_xfrm",
]
