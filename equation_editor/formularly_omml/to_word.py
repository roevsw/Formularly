"""Convert Formularly own equation pictures back to native Word equations.

This is the document-level form of the optional "Convert to Word equation"
command: pictures carrying a Formularly equation payload are replaced by
``m:oMath``/``m:oMathPara`` elements rebuilt from the stored AST.  The
equation's record stays in the customXml store (so nothing is lost) and is
flagged ``plainWordEquation`` so the automatic legacy conversion leaves the
deliberately converted equation alone next time the document is opened.
"""
from __future__ import annotations

import copy
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple
import xml.etree.ElementTree as ET

from .anchors import next_pptx_shape_id, _shape_xfrm
from .astmodel import OwnEquationObject, clone
from .convert import cleanup_unused_relationships, _collect_outside_math_text
from .legacy import EQ_ID_RE
from .omml_emit import ast_to_omml_element
from .omml_parse import A14, M, M_STRICT, MC, P, W, W_URIS, local_name, ns_uri
from .opc import A_NS, R_NS, Package
from .png_meta import extract_png_payload, extract_svg_payload
from .store import parse_store, write_store

WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"


def _q(ns: str, local: str) -> str:
    return f"{{{ns}}}{local}"


def _effective_children(el: ET.Element) -> Iterable[ET.Element]:
    from .omml_parse import _effective_children as eff
    return eff(el)


def _id_in(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    m = EQ_ID_RE.search(text)
    return m.group(0) if m else None


def _resolve_object(pkg: Package, part: str, el: ET.Element,
                    store_records: Dict[str, Dict[str, Any]],
                    eq_id: Optional[str]) -> Optional[OwnEquationObject]:
    rec = store_records.get(eq_id) if eq_id else None
    if rec is None and eq_id is None:
        return None
    if rec is not None and (rec.get("ast") or {}).get("children"):
        obj = OwnEquationObject.from_dict(rec)
        if eq_id:
            obj.id = eq_id
        return obj
    # Fall back to the payload inside the picture media.
    rels = pkg.part_rels(part)
    rid = None
    for node in el.iter():
        if local_name(getattr(node, "tag", "")) == "blip":
            for k, v in node.attrib.items():
                if local_name(k) == "embed":
                    rid = v
                    break
        if rid:
            break
    if rid and rels is not None:
        for item in rels.items():
            if item["id"] != rid:
                continue
            if not pkg.has(item["part"]):
                continue
            data = pkg.read(item["part"])
            payload = extract_svg_payload(data) if item["part"].lower().endswith(".svg") else extract_png_payload(data)
            if payload:
                obj = OwnEquationObject.from_dict(payload)
                if eq_id:
                    obj.id = eq_id
                return obj
    if rec is not None:
        return OwnEquationObject.from_dict(rec)
    return None


def _placement(obj: OwnEquationObject, rec: Optional[Dict[str, Any]]) -> str:
    if rec:
        anchor = rec.get("anchor") or {}
        if anchor.get("placement") in ("inline", "display"):
            return anchor["placement"]
    return obj.kind


def _word_picture_nodes(root: ET.Element) -> List[Tuple[ET.Element, List[ET.Element], str, str]]:
    out: List[Tuple[ET.Element, List[ET.Element], str, str]] = []

    def walk(el: ET.Element, chain: List[ET.Element]) -> None:
        tag = getattr(el, "tag", None)
        if not isinstance(tag, str):
            return
        if ns_uri(tag) == W and local_name(tag) == "drawing":
            docpr = None
            for node in el.iter():
                if local_name(getattr(node, "tag", "")) == "docPr":
                    docpr = node
                    break
            name = descr = None
            if docpr is not None:
                for k, v in docpr.attrib.items():
                    if local_name(k) == "name":
                        name = v
                    elif local_name(k) == "descr":
                        descr = v
            if (name or "").startswith("Formularly Equation") or "Formularly equation" in (descr or ""):
                eq_id = _id_in(name) or _id_in(descr)
                if eq_id:
                    out.append((el, chain + [el], eq_id, name or ""))
            return
        for c in _effective_children(el):
            walk(c, chain + [el])

    walk(root, [])
    return out


def _word_convert_part(pkg: Package, part: str, store_records: Dict[str, Dict[str, Any]],
                       selected: Optional[set], report: Dict[str, Any],
                       updated: Dict[str, OwnEquationObject]) -> int:
    root = pkg.xml(part)
    count = 0
    nodes = _word_picture_nodes(root)
    for drawing, chain, eq_id, name in nodes:
        if selected is not None and eq_id not in selected:
            continue
        obj = _resolve_object(pkg, part, drawing, store_records, eq_id)
        if obj is None:
            report["warnings"].append(f"{eq_id}: payload not found in {part}")
            continue
        rec = store_records.get(eq_id)
        display = _placement(obj, rec) == "display"
        math_el = ast_to_omml_element(obj.ast, display=display)
        # Replace the run enclosing the drawing.
        run = None
        parent = None
        for cur in reversed(chain[:-1]):
            if ns_uri(cur.tag) in W_URIS and local_name(cur.tag) == "r":
                run = cur
                break
        if run is None:
            report["warnings"].append(f"{eq_id}: picture run not found in {part}")
            continue
        holder = None
        for cur in reversed(chain[:-1]):
            if run in list(cur):
                holder = cur
                break
        if holder is None:
            report["warnings"].append(f"{eq_id}: picture parent not found in {part}")
            continue
        idx = list(holder).index(run)
        holder.remove(run)
        # Wrap the equation in a bookmark so its identity survives later opens.
        used_names = set()
        max_bm = 0
        for node in root.iter():
            if local_name(getattr(node, "tag", "")) == "bookmarkStart":
                for k, v in node.attrib.items():
                    if local_name(k) == "name":
                        used_names.add(v)
                    elif local_name(k) == "id" and str(v).isdigit():
                        max_bm = max(max_bm, int(v))
        core = eq_id[3:] if eq_id.startswith("eq_") else eq_id
        bm_name = f"meq_eq_{core}"[:40]
        bm_end = None
        if bm_name not in used_names:
            bm_start = ET.Element(_q(W, "bookmarkStart"))
            bm_start.set(_q(W, "id"), str(max_bm + 1))
            bm_start.set(_q(W, "name"), bm_name)
            bm_end = ET.Element(_q(W, "bookmarkEnd"))
            bm_end.set(_q(W, "id"), str(max_bm + 1))
            holder.insert(idx, bm_start)
            idx += 1
        holder.insert(idx, math_el)
        if bm_end is not None:
            holder.insert(idx + 1, bm_end)
        obj.metadata["anchor"] = {**(obj.metadata.get("anchor") or {}), "type": "word-equation",
                                  "part": part, "placement": "display" if display else "inline",
                                  "bookmark": bm_name if bm_end is not None else None}
        obj.metadata["plainWordEquation"] = True
        updated[eq_id] = obj
        report["equations"].append({"id": eq_id, "part": part, "host": "word",
                                    "display": display})
        count += 1
    if count:
        pkg.set_xml(part, root)
    return count


def _pptx_picture_shapes(root: ET.Element) -> List[Tuple[ET.Element, ET.Element, str]]:
    """Return (shape, parent, eq_id) for own-object pictures and groups."""
    out: List[Tuple[ET.Element, ET.Element, str]] = []

    # Remember parents for direct replacement.
    def walk_parent(el: ET.Element) -> None:
        for c in list(el):
            if not isinstance(c.tag, str):
                continue
            if ns_uri(c.tag) == P and local_name(c.tag) in ("pic", "grpSp"):
                cnv = None
                for node in c.iter():
                    if local_name(getattr(node, "tag", "")) == "cNvPr":
                        cnv = node
                        break
                name = descr = ""
                if cnv is not None:
                    for k, v in cnv.attrib.items():
                        if local_name(k) == "name":
                            name = v
                        elif local_name(k) == "descr":
                            descr = v
                if (name or "").startswith("Formularly Equation") or "Formularly equation" in (descr or ""):
                    eq_id = _id_in(name) or _id_in(descr)
                    if eq_id:
                        out.append((c, el, eq_id))
                        continue
            walk_parent(c)

    out.clear()
    walk_parent(root)
    return out


def _legacy_pptx_shape(obj: OwnEquationObject, *, shape_id: int, frame: Tuple[int, int, int, int],
                       extra_text: str, inline: bool = False) -> ET.Element:
    fx, fy, fcx, fcy = frame
    sp = ET.Element(_q(P, "sp"))
    nv = ET.SubElement(sp, _q(P, "nvSpPr"))
    cnv = ET.SubElement(nv, _q(P, "cNvPr"))
    cnv.set("id", str(shape_id))
    cnv.set("name", f"Equation {obj.id}")
    cnv.set("descr", obj.linear_text())
    ET.SubElement(nv, _q(P, "cNvSpPr")).set("txBox", "1")
    ET.SubElement(nv, _q(P, "nvPr"))
    sppr = ET.SubElement(sp, _q(P, "spPr"))
    xfrm = ET.SubElement(sppr, _q(A_NS, "xfrm"))
    off = ET.SubElement(xfrm, _q(A_NS, "off"))
    off.set("x", str(int(fx)))
    off.set("y", str(int(fy)))
    ext = ET.SubElement(xfrm, _q(A_NS, "ext"))
    ext.set("cx", str(int(fcx)))
    ext.set("cy", str(int(fcy)))
    prst = ET.SubElement(sppr, _q(A_NS, "prstGeom"))
    prst.set("prst", "rect")
    ET.SubElement(prst, _q(A_NS, "avLst"))
    ET.SubElement(sppr, _q(A_NS, "noFill"))
    tx = ET.SubElement(sp, _q(P, "txBody"))
    body_pr = ET.SubElement(tx, _q(A_NS, "bodyPr"))
    for k, v in (("wrap", "square"), ("lIns", "0"), ("tIns", "0"), ("rIns", "0"),
                 ("bIns", "0"), ("anchor", "ctr")):
        body_pr.set(k, v)
    ET.SubElement(tx, _q(A_NS, "lstStyle"))
    p = ET.SubElement(tx, _q(A_NS, "p"))
    ppr = ET.SubElement(p, _q(A_NS, "pPr"))
    ppr.set("algn", "ctr")
    alt = ET.SubElement(p, _q(MC, "AlternateContent"))
    choice = ET.SubElement(alt, _q(MC, "Choice"))
    choice.set("Requires", "a14")
    a14m = ET.SubElement(choice, _q(A14, "m"))
    math_el = ast_to_omml_element(obj.ast, display=not inline)
    a14m.append(math_el)
    fallback = ET.SubElement(alt, _q(MC, "Fallback"))
    r = ET.SubElement(fallback, _q(A_NS, "r"))
    rpr = ET.SubElement(r, _q(A_NS, "rPr"))
    rpr.set("lang", "en-US")
    t = ET.SubElement(r, _q(A_NS, "t"))
    t.text = f"Equation: {obj.linear_text()}"
    if extra_text:
        r2 = ET.SubElement(p, _q(A_NS, "r"))
        t2 = ET.SubElement(r2, _q(A_NS, "t"))
        t2.text = extra_text
    return sp


def _pptx_convert_part(pkg: Package, part: str, store_records: Dict[str, Dict[str, Any]],
                       selected: Optional[set], report: Dict[str, Any],
                       updated: Dict[str, OwnEquationObject]) -> int:
    root = pkg.xml(part)
    shapes = _pptx_picture_shapes(root)
    if not shapes:
        return 0
    shape_alloc = {"next": next_pptx_shape_id(root)}
    count = 0
    for shape, parent, eq_id in shapes:
        if selected is not None and eq_id not in selected:
            continue
        obj = _resolve_object(pkg, part, shape, store_records, eq_id)
        if obj is None:
            report["warnings"].append(f"{eq_id}: payload not found in {part}")
            continue
        extra_text = ""
        inline = False
        if local_name(shape.tag) == "grpSp":
            # Keep the number that sat beside the equation picture.
            for c in shape:
                if ns_uri(c.tag) == P and local_name(c.tag) == "sp":
                    extra_text = _collect_outside_math_text(c)
                    break
        frame = _shape_xfrm(shape)
        sid = shape_alloc["next"]
        shape_alloc["next"] = sid + 1
        new_shape = _legacy_pptx_shape(obj, shape_id=sid, frame=frame, extra_text=extra_text,
                                       inline=inline)
        if parent is None:
            continue
        idx = list(parent).index(shape)
        parent.remove(shape)
        parent.insert(idx, new_shape)
        obj.metadata["anchor"] = {**(obj.metadata.get("anchor") or {}), "type": "word-equation",
                                  "part": part, "placement": "display"}
        obj.metadata["plainWordEquation"] = True
        updated[eq_id] = obj
        report["equations"].append({"id": eq_id, "part": part, "host": "powerpoint",
                                    "display": True})
        count += 1
    if count:
        pkg.set_xml(part, root)
    return count


def convert_own_document_to_omml(source: Any, output: Optional[str] = None, *,
                                 eq_ids: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """Replace Formularly equation pictures with native OMML equations."""
    pkg = source if isinstance(source, Package) else Package(source)
    kind = pkg.kind()
    if kind not in ("docx", "pptx"):
        raise ValueError("source is neither a .docx nor a .pptx package")
    store_info = parse_store(pkg)
    store_records = store_info["records"]
    selected = set(eq_ids) if eq_ids is not None else None
    report: Dict[str, Any] = {"ok": True, "format": kind, "converted": 0,
                              "equations": [], "warnings": []}
    updated: Dict[str, OwnEquationObject] = {}
    parts = []
    for name in pkg.names():
        if kind == "docx":
            if re.match(r"^word/(?:document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml$", name):
                parts.append(name)
        else:
            if re.match(r"^ppt/(?:slides/slide\d+|notesSlides/notesSlide\d+)\.xml$", name):
                parts.append(name)
    for part in parts:
        if kind == "docx":
            report["converted"] += _word_convert_part(pkg, part, store_records, selected,
                                                      report, updated)
        else:
            report["converted"] += _pptx_convert_part(pkg, part, store_records, selected,
                                                      report, updated)
    if updated:
        write_store(pkg, kind, list(updated.values()), config=store_info.get("config") or None)
    for part in parts:
        cleanup_unused_relationships(pkg, part)
    data = pkg.save()
    report["data"] = data
    report["bytes"] = len(data)
    if output:
        with open(str(output), "wb") as fh:
            fh.write(data)
        report["output"] = str(output)
    return report


__all__ = ["convert_own_document_to_omml"]
