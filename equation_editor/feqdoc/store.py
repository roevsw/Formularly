"""Package-level equation store in a customXml part.

The store keeps one record per equation id: the canonical JSON payload plus
its anchor description.  Records written by 0.2 releases (``meq:equations``
with child elements for AST, LaTeX, numbering, ...) are read transparently
and upgraded on save.
"""
from __future__ import annotations

import json
import re
import uuid
from typing import Any, Dict, Iterable, Optional

from lxml import etree

from .contract import (CT_CUSTOM_XML_PROPS, CT_XML, DS, MEQ, PR, RT_CUSTOM_XML,
                       RT_CUSTOM_XML_PROPS, clark, localname, utcnow)
from .ooxml import Package, ensure_child_in_order, relative_target
from .payload import EquationPayload, canonical_json


def _q(local: str) -> str:
    return clark(MEQ, local)


def _cdata(el: etree._Element, text: str) -> None:
    el.text = etree.CDATA(text.replace("]]>", "]]]]><![CDATA[>"))


def _loads(text: Optional[str]) -> Any:
    if not text or not text.strip():
        return None
    try:
        return json.loads(text)
    except Exception:  # noqa: BLE001
        return None


class EquationStore:
    def __init__(self, package: Package, part_name: str):
        self.package = package
        self.part = part_name
        self.records: Dict[str, EquationPayload] = {}
        self.config: Dict[str, Any] = {}
        self.dirty = False
        self._load()

    # -- locating / creating -------------------------------------------------
    @classmethod
    def find(cls, package: Package) -> Optional[str]:
        candidates = [n for n in package.names()
                      if n.startswith("customXml/") and n.endswith(".xml")
                      and "/_rels/" not in n and "itemProps" not in n]
        # deterministic order: item1, item2, ...
        def key(name: str):
            m = re.search(r"(\d+)\.xml$", name)
            return (int(m.group(1)) if m else 10 ** 6, name)
        for name in sorted(candidates, key=key):
            try:
                root = package.root(name)
            except Exception:  # noqa: BLE001
                continue
            if localname(root.tag) == "equations":
                return name
        return None

    @classmethod
    def open(cls, package: Package, host: str) -> "EquationStore":
        existing = cls.find(package)
        if existing is not None:
            return cls(package, existing)
        return cls._create(package, host)

    @classmethod
    def _create(cls, package: Package, host: str) -> "EquationStore":
        used = set()
        for name in package.names():
            m = re.match(r"customXml/item(?:Props)?(\d+)\.xml$", name)
            if m:
                used.add(int(m.group(1)))
        n = 1
        while n in used:
            n += 1
        part = f"customXml/item{n}.xml"
        props = f"customXml/itemProps{n}.xml"
        rels = f"customXml/_rels/item{n}.xml.rels"
        root = etree.Element(_q("equations"), nsmap={"meq": MEQ})
        root.set("version", "1")
        root.set("generator", "feqdoc/1")
        package.put_root(part, root)
        ds_root = etree.Element(clark(DS, "datastoreItem"), nsmap={"ds": DS})
        ds_root.set(clark(DS, "itemID"), "{" + str(uuid.uuid4()).upper() + "}")
        srefs = etree.SubElement(ds_root, clark(DS, "schemaRefs"))
        sref = etree.SubElement(srefs, clark(DS, "schemaRef"))
        sref.set(clark(DS, "uri"), MEQ)
        package.put_root(props, ds_root)
        rels_root = etree.Element(clark(PR, "Relationships"), nsmap={None: PR})
        rel = etree.SubElement(rels_root, clark(PR, "Relationship"))
        rel.set("Id", "rId1")
        rel.set("Type", RT_CUSTOM_XML_PROPS)
        rel.set("Target", f"itemProps{n}.xml")
        package.put_root(rels, rels_root)
        ct = package.content_types()
        ct.ensure_default("xml", CT_XML)
        ct.ensure_default("rels", "application/vnd.openxmlformats-package.relationships+xml")
        ct.ensure_override("/" + part, CT_XML)
        ct.ensure_override("/" + props, CT_CUSTOM_XML_PROPS)
        if host == "docx":
            package.rels("word/document.xml").ensure_part_rel(RT_CUSTOM_XML, part)
        elif host == "pptx":
            rid = package.rels("ppt/presentation.xml").ensure_part_rel(RT_CUSTOM_XML, part)
            _add_pptx_cust_data(package, "ppt/presentation.xml", rid)
        else:
            raise ValueError(host)
        return cls(package, part)

    # -- load / save -----------------------------------------------------------
    def _load(self) -> None:
        root = self.package.root(self.part)
        cfg = root.find(_q("config"))
        if cfg is not None and (cfg.text or "").strip():
            data = _loads(cfg.text)
            if isinstance(data, dict):
                self.config = data
        for eq in root:
            if not isinstance(eq.tag, str) or localname(eq.tag) != "equation":
                continue
            rec = _record_from_element(eq)
            if rec is not None and rec.id:
                self.records[rec.id] = rec

    def save(self) -> None:
        root = self.package.root(self.part)
        for child in list(root):
            root.remove(child)
        if self.config:
            cfg = etree.SubElement(root, _q("config"))
            _cdata(cfg, canonical_json(self.config))
        for rec in sorted(self.records.values(), key=lambda r: r.id):
            root.append(_element_from_record(rec))
        self.package.touch(self.part)
        self.dirty = False

    # -- mapping ---------------------------------------------------------------
    def get(self, eq_id: str) -> Optional[EquationPayload]:
        rec = self.records.get(eq_id)
        return rec.clone() if rec is not None else None

    def upsert(self, rec: EquationPayload) -> EquationPayload:
        self.records[rec.id] = rec.clone()
        self.dirty = True
        return rec

    def remove(self, eq_id: str) -> Optional[EquationPayload]:
        rec = self.records.pop(eq_id, None)
        if rec is not None:
            self.dirty = True
        return rec

    def all(self) -> Iterable[EquationPayload]:
        return [r.clone() for r in self.records.values()]

    def __len__(self) -> int:
        return len(self.records)

    def __contains__(self, eq_id: str) -> bool:
        return eq_id in self.records


def _record_from_element(eq: etree._Element) -> Optional[EquationPayload]:
    attrs = dict(eq.attrib)
    payload_el = None
    children: Dict[str, str] = {}
    for child in eq:
        if not isinstance(child.tag, str):
            continue
        ln = localname(child.tag)
        if ln == "payload":
            payload_el = child
        elif ln == "hashes":
            continue
        else:
            children[ln] = child.text or ""
    data: Dict[str, Any] = {}
    if payload_el is not None and (payload_el.text or "").strip():
        raw = _loads(payload_el.text)
        if isinstance(raw, dict):
            data.update(raw)
    if "ast" in children:
        ast = _loads(children["ast"])
        if ast is not None:
            data.setdefault("ast", ast)
    if children.get("latex"):
        data.setdefault("latex", children["latex"])
    for key in ("style", "numbering", "rendered", "anchor", "assets"):
        if key in children and children[key].strip():
            val = _loads(children[key])
            if val is not None:
                data.setdefault(key, val)
    if children.get("legacy_omml"):
        data.setdefault("legacy_omml", children["legacy_omml"])
    for attr, key in (("id", "id"), ("kind", "kind"), ("source", "source"),
                      ("created", "created"), ("updated", "updated")):
        if attrs.get(attr):
            data[key] = attrs[attr]
    try:
        data["rev"] = int(attrs.get("rev", data.get("rev", 1)))
    except (TypeError, ValueError):
        data["rev"] = 1
    hashes = eq.find(clark(MEQ, "hashes"))
    if hashes is not None:
        data.setdefault("semantic_hash", hashes.get("semantic") or "")
        data.setdefault("format_hash", hashes.get("format") or "")
    if not data.get("id"):
        return None
    rec = EquationPayload.from_dict(data)
    if not rec.ast and not rec.latex and not rec.legacy_omml and not rec.rendered:
        return None
    return rec


def _element_from_record(rec: EquationPayload) -> etree._Element:
    eq = etree.Element(_q("equation"))
    eq.set("id", rec.id)
    eq.set("kind", rec.kind)
    eq.set("rev", str(int(rec.rev)))
    eq.set("source", rec.source or "editor")
    if rec.created:
        eq.set("created", rec.created)
    if rec.updated:
        eq.set("updated", rec.updated)
    hashes = etree.SubElement(eq, _q("hashes"))
    hashes.set("semantic", rec.semantic_hash)
    hashes.set("format", rec.format_hash)
    for name, text in (("ast", canonical_json(rec.ast or {})),
                       ("latex", rec.latex or ""),
                       ("style", canonical_json(rec.style or {})),
                       ("numbering", canonical_json(rec.numbering) if rec.numbering is not None else None),
                       ("rendered", canonical_json(rec.rendered or {})),
                       ("legacy_omml", rec.legacy_omml or None),
                       ("payload", rec.to_json())):
        if text is None:
            continue
        el = etree.SubElement(eq, _q(name))
        _cdata(el, text)
    return eq


def _add_pptx_cust_data(package: Package, presentation_part: str, rid: str) -> None:
    from .contract import P, R
    root = package.root(presentation_part)
    cd = root.find(clark(P, "custDataLst"))
    if cd is None:
        cd = etree.Element(clark(P, "custDataLst"))
        later = {"kinsoku", "defaultTextStyle", "modifyVerifier", "extLst"}
        insert_at = len(root)
        for i, child in enumerate(root):
            if isinstance(child.tag, str) and localname(child.tag) in later:
                insert_at = i
                break
        root.insert(insert_at, cd)
    for el in cd.findall(clark(P, "custData")):
        if el.get(clark(R, "id")) == rid:
            package.touch(presentation_part)
            return
    el = etree.SubElement(cd, clark(P, "custData"))
    el.set(clark(R, "id"), rid)
    package.touch(presentation_part)
