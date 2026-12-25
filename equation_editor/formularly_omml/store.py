"""Custom XML store for Formularly equation records.

Reads and writes the ``meq:equations`` customXml part used by Formularly
documents (one ``meq:equation`` element per equation) and recognises the
older ``eqe:`` custom XML shape.  New stores include the OPC plumbing Word
and PowerPoint require: datastore item properties, relationships, content
types and, for presentations, ``p:custDataLst``.
"""
from __future__ import annotations

import json
import re
import uuid
from typing import Any, Dict, List, Optional, Sequence
import xml.etree.ElementTree as ET

from .astmodel import OwnEquationObject, canonical_json, normalize_math
from . import opc
from .opc import (
    CT_CUSTOM_XML_PROPS, CT_XML, MEQ_NS, P_NS, PR, R, RT_CUSTOM_XML,
    RT_CUSTOM_XML_PROPS, Package, clark, rels_part_for,
)
from .png_meta import extract_png_payload, extract_svg_payload

MEQ = MEQ_NS
FEQ = "urn:formularly:equation:1"


def _q(local: str) -> str:
    return clark(MEQ, local)


def _local(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.split("}", 1)[1] if tag.startswith("{") else tag


def _ns(tag: Any) -> str:
    if isinstance(tag, str) and tag.startswith("{"):
        return tag[1:].split("}", 1)[0]
    return ""


def _loads(text: Optional[str]) -> Any:
    if not text:
        return None
    try:
        return json.loads(text)
    except Exception:
        return None


def _set_text(el: ET.Element, text: str) -> None:
    el.text = text


def _record_from_element(eq: ET.Element) -> Dict[str, Any]:
    rec: Dict[str, Any] = {
        "id": eq.get("id") or "",
        "kind": eq.get("kind") or "display",
        "rev": int(eq.get("rev") or 1),
        "source": eq.get("source") or "editor",
        "created": eq.get("created") or "",
        "updated": eq.get("updated") or "",
        "ast": {},
        "latex": None,
        "style": {},
        "numbering": None,
        "anchor": {},
        "assets": {},
        "extra": {},
        "semantic_hash": "",
        "format_hash": "",
    }
    for child in eq:
        name = _local(child.tag)
        text = child.text or ""
        if name == "hashes":
            rec["semantic_hash"] = child.get("semantic") or child.get("ast") or ""
            rec["format_hash"] = child.get("format") or ""
        elif name == "ast":
            parsed = _loads(text)
            rec["ast"] = parsed if isinstance(parsed, dict) else {}
        elif name == "latex":
            rec["latex"] = text
        elif name in ("style", "numbering", "anchor", "assets", "extra"):
            parsed = _loads(text)
            if name == "numbering":
                rec[name] = parsed if isinstance(parsed, dict) else None
            elif isinstance(parsed, dict):
                rec[name] = parsed
            elif parsed is not None and name == "extra":
                rec[name] = {"value": parsed}
        elif name == "payload":
            parsed = _loads(text)
            if isinstance(parsed, dict):
                rec["payload"] = parsed
    return rec


def parse_store(pkg: Package) -> Dict[str, Any]:
    """Return ``{"part", "namespace", "config", "records"}`` for the package store.

    Reads both the canonical ``feq:equations`` store (``urn:formularly:equation:1``,
    records holding a full payload JSON) and the legacy ``meq:equations`` store
    (``urn:openmath:eq:1``), plus ``eqe:`` records in any customXml item.
    """
    records: Dict[str, Dict[str, Any]] = {}
    config: Dict[str, Any] = {}
    part_name: Optional[str] = None
    store_ns: Optional[str] = None
    for name in pkg.names():
        if not re.match(r"^customXml/item\d+\.xml$", name):
            continue
        try:
            root = pkg.xml(name)
        except Exception:
            continue
        ns = _ns(root.tag)
        if _local(root.tag) == "equations" and ns in (MEQ, FEQ):
            if part_name is None:
                part_name = name
                store_ns = "feq" if ns == FEQ else "meq"
            for child in root:
                cname = _local(child.tag)
                if cname == "config":
                    parsed = _loads(child.text or "")
                    if isinstance(parsed, dict) and not config:
                        config = parsed
                elif cname == "equation":
                    if ns == FEQ:
                        payload_el = None
                        for c in child:
                            if _local(c.tag) == "payload":
                                payload_el = c
                                break
                        payload = _loads(payload_el.text or "") if payload_el is not None else None
                        if not isinstance(payload, dict):
                            continue
                        eq_id = child.get("id") or payload.get("id") or ""
                        if not eq_id:
                            continue
                        payload = dict(payload)
                        payload["id"] = eq_id
                        records.setdefault(eq_id, payload)
                    else:
                        rec = _record_from_element(child)
                        if rec["id"]:
                            records.setdefault(rec["id"], rec)
    if part_name is not None:
        return {"part": part_name, "namespace": store_ns, "config": config, "records": records}
    # Fallback: eqe:equation elements in any customXml item.
    for name in pkg.names():
        if not re.match(r"^customXml/item\d+\.xml$", name):
            continue
        try:
            root = pkg.xml(name)
        except Exception:
            continue
        for el in root.iter():
            if _local(el.tag) != "equation" or not el.get("id"):
                continue
            ast_text = None
            latex_text = None
            for c in el:
                if _local(c.tag) == "ast":
                    ast_text = c.text or ""
                elif _local(c.tag) == "latex":
                    latex_text = c.text or ""
            ast = _loads(ast_text) if ast_text else None
            if not isinstance(ast, dict):
                continue
            rec = {
                "id": el.get("id") or "",
                "kind": "inline" if (el.get("display") == "false" or el.get("kind") == "inline") else "display",
                "rev": int(el.get("rev") or 1),
                "source": el.get("source") or "editor",
                "created": el.get("created") or "",
                "updated": el.get("updated") or "",
                "ast": ast, "latex": latex_text, "style": {}, "numbering": None,
                "anchor": {}, "assets": {}, "extra": {}, "semantic_hash": "", "format_hash": "",
            }
            records.setdefault(rec["id"], rec)
            part_name = part_name or name
    return {"part": part_name, "namespace": "eqe" if part_name else None,
            "config": config, "records": records}


def _q_feq(local: str) -> str:
    return clark(FEQ, local)


def _serialize_feq_equation(obj: OwnEquationObject) -> ET.Element:
    payload = obj.to_dict()
    payload["format"] = "formularly-equation"
    payload["rev"] = payload.pop("revision", obj.revision)
    payload["render"] = payload.pop("rendered", {})
    eq = ET.Element(_q_feq("equation"))
    eq.set("id", str(payload.get("id") or obj.id))
    eq.set("rev", str(obj.revision))
    eq.set("kind", obj.kind)
    eq.set("source", obj.source)
    eq.set("hash", str((payload.get("hashes") or {}).get("payload") or ""))
    el = ET.SubElement(eq, _q_feq("payload"))
    el.text = canonical_json(payload)
    return eq


def _next_item_number(pkg: Package) -> int:
    used = set()
    for name in pkg.names():
        m = re.match(r"^customXml/item(?:Props)?(\d+)\.xml$", name)
        if m:
            used.add(int(m.group(1)))
    n = 1
    while n in used:
        n += 1
    return n


def _add_pptx_cust_data(pkg: Package, rid: str) -> None:
    part = "ppt/presentation.xml"
    if not pkg.has(part):
        return
    root = pkg.xml(part)
    ns_p = P_NS
    cd = None
    for c in root:
        if _local(c.tag) == "custDataLst" and _ns(c.tag) == ns_p:
            cd = c
            break
    if cd is None:
        cd = ET.Element(clark(ns_p, "custDataLst"))
        later = {"kinsoku", "defaultTextStyle", "modifyVerifier", "extLst"}
        inserted = False
        for i, child in enumerate(list(root)):
            if _local(child.tag) in later:
                root.insert(i, cd)
                inserted = True
                break
        if not inserted:
            root.append(cd)
    for el in list(cd):
        if _local(el.tag) == "custData" and el.get(clark(R, "id")) == rid:
            return
    el = ET.SubElement(cd, clark(ns_p, "custData"))
    el.set(clark(R, "id"), rid)


def _serialize_equation(obj: OwnEquationObject) -> ET.Element:
    rd = obj.to_record_dict()
    eq = ET.Element(_q("equation"))
    eq.set("id", rd["id"])
    eq.set("kind", rd["kind"])
    eq.set("rev", str(rd["rev"]))
    eq.set("source", rd["source"])
    eq.set("created", rd["created"])
    eq.set("updated", rd["updated"])
    hashes = ET.SubElement(eq, _q("hashes"))
    hashes.set("semantic", rd["semantic_hash"])
    hashes.set("format", rd["format_hash"])
    _set_text(ET.SubElement(eq, _q("ast")), canonical_json(normalize_math(rd["ast"])))
    _set_text(ET.SubElement(eq, _q("latex")), rd["latex"] or obj.latex_text())
    _set_text(ET.SubElement(eq, _q("style")), canonical_json(rd["style"] or {}))
    if rd["numbering"] is not None:
        _set_text(ET.SubElement(eq, _q("numbering")), canonical_json(rd["numbering"]))
    _set_text(ET.SubElement(eq, _q("anchor")), canonical_json(rd["anchor"] or {}))
    _set_text(ET.SubElement(eq, _q("assets")), canonical_json(rd["assets"] or {}))
    if rd["extra"]:
        _set_text(ET.SubElement(eq, _q("extra")), canonical_json(rd["extra"]))
    return eq


def write_store(pkg: Package, host: str, objects: Sequence[OwnEquationObject], *,
                config: Optional[Dict[str, Any]] = None,
                generator: str = "formularly-omml/1.0") -> Dict[str, Any]:
    """Create or update the package customXml store for ``objects``."""
    info = parse_store(pkg)
    part = info["part"]
    updated_ids: List[str] = []
    if part is not None and _ns(pkg.xml(part).tag) == FEQ:
        root = pkg.xml(part)
        existing = {el.get("id"): el for el in root if _local(el.tag) == "equation"}
        for obj in objects:
            new_el = _serialize_feq_equation(obj)
            old = existing.get(obj.id)
            if old is not None:
                idx = list(root).index(old)
                root.remove(old)
                root.insert(idx, new_el)
            else:
                root.append(new_el)
            existing[obj.id] = new_el
            updated_ids.append(obj.id)
        pkg.set_xml(part, root)
        return {"part": part, "created": False, "ids": updated_ids, "namespace": "feq"}
    if part is not None and _ns(pkg.xml(part).tag) == MEQ:
        root = pkg.xml(part)
        existing = {el.get("id"): el for el in root if _local(el.tag) == "equation"}
        for obj in objects:
            new_el = _serialize_equation(obj)
            old = existing.get(obj.id)
            if old is not None:
                idx = list(root).index(old)
                root.remove(old)
                root.insert(idx, new_el)
            else:
                root.append(new_el)
            existing[obj.id] = new_el
            updated_ids.append(obj.id)
        if config is not None:
            cfg = None
            for c in root:
                if _local(c.tag) == "config":
                    cfg = c
                    break
            if cfg is None:
                cfg = ET.Element(_q("config"))
                root.insert(0, cfg)
            cfg.text = canonical_json(config)
        pkg.set_xml(part, root)
        return {"part": part, "created": False, "ids": updated_ids}
    # Create a fresh customXml item with the usual OPC plumbing.
    n = _next_item_number(pkg)
    part = f"customXml/item{n}.xml"
    props = f"customXml/itemProps{n}.xml"
    rels = f"customXml/_rels/item{n}.xml.rels"
    root = ET.Element(_q("equations"), {"version": "1", "generator": generator})
    if config is None:
        config = info.get("config") or None
    if config:
        _set_text(ET.SubElement(root, _q("config")), canonical_json(config))
    seen_ids = set()
    for obj in objects:
        root.append(_serialize_equation(obj))
        updated_ids.append(obj.id)
        seen_ids.add(obj.id)
    # Carry over any existing records (for example from an older store format)
    # that are not part of this update.
    for rec_id, rec in (info.get("records") or {}).items():
        if rec_id in seen_ids or not rec_id:
            continue
        try:
            obj = OwnEquationObject.from_dict(rec)
        except Exception:
            continue
        obj.id = rec_id
        root.append(_serialize_equation(obj))
    pkg.create_xml(part, root)
    ds = ET.Element(clark(opc.DS_NS, "datastoreItem"))
    ds.set(clark(opc.DS_NS, "itemID"), "{" + str(uuid.uuid4()).upper() + "}")
    srefs = ET.SubElement(ds, clark(opc.DS_NS, "schemaRefs"))
    sref = ET.SubElement(srefs, clark(opc.DS_NS, "schemaRef"))
    sref.set(clark(opc.DS_NS, "uri"), MEQ)
    pkg.create_xml(props, ds)
    rels_root = ET.Element(clark(PR, "Relationships"))
    rel = ET.SubElement(rels_root, clark(PR, "Relationship"))
    rel.set("Id", "rId1")
    rel.set("Type", RT_CUSTOM_XML_PROPS)
    rel.set("Target", f"itemProps{n}.xml")
    pkg.create_xml(rels, rels_root)
    ct = pkg.content_types()
    ct.ensure_default("xml", CT_XML)
    ct.ensure_default("rels", opc.CT_RELS)
    ct.ensure_override(part, CT_XML)
    ct.ensure_override(props, CT_CUSTOM_XML_PROPS)
    ct.flush()
    if host == "docx":
        r = pkg.rels("word/document.xml")
        r.ensure(RT_CUSTOM_XML, part)
        r.flush()
    elif host == "pptx":
        r = pkg.rels("ppt/presentation.xml")
        rid = r.ensure(RT_CUSTOM_XML, part)
        r.flush()
        _add_pptx_cust_data(pkg, rid)
        pkg.set_xml("ppt/presentation.xml", pkg.xml("ppt/presentation.xml"))
    return {"part": part, "created": True, "ids": updated_ids}


def collect_own_objects(pkg: Package) -> List[OwnEquationObject]:
    """Collect own equation payloads from customXml, PNG and SVG parts."""
    found: Dict[str, OwnEquationObject] = {}
    info = parse_store(pkg)
    for rec in info["records"].values():
        try:
            obj = OwnEquationObject.from_dict(rec)
        except Exception:
            continue
        if obj.ast.get("children"):
            found[obj.id] = obj
    for name in pkg.names():
        lower = name.lower()
        if not (lower.endswith(".png") or lower.endswith(".svg")):
            continue
        try:
            data = pkg.read(name)
        except Exception:
            continue
        payload = extract_png_payload(data) if lower.endswith(".png") else extract_svg_payload(data)
        if not payload:
            continue
        try:
            obj = OwnEquationObject.from_dict(payload)
        except Exception:
            continue
        if obj.id not in found or obj.revision > found[obj.id].revision:
            found[obj.id] = obj
    return list(found.values())


__all__ = ["parse_store", "write_store", "collect_own_objects", "MEQ", "FEQ"]
