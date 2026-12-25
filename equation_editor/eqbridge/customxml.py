"""Custom XML part persistence for equation metadata.

Both Word and PowerPoint expose package-level custom XML parts through their
object models, but PowerPoint (Office.js ``presentation.customXmlParts``) only
sees parts referenced from ``p:custDataLst`` in ``ppt/presentation.xml``.
This module handles the OPC plumbing for both hosts.
"""
from __future__ import annotations

import re
import uuid
from typing import Any, Dict, Iterable, Iterator, Optional

from lxml import etree

from . import namespaces as ns
from .model import EquationRecord, jdumps
from .opc import Package
from .xmlutil import clark

MEQ = ns.MEQ


def _q(local: str) -> str:
    return clark(MEQ, local)


def _cdata_escape(text: str) -> str:
    return text.replace("]]>", "]]]]><![CDATA[>")


class EquationStore:
    """The collection of :class:`EquationRecord` stored in one customXml part."""

    def __init__(self, package: Package, part_name: str):
        self.package = package
        self.part_name = part_name
        self.records: Dict[str, EquationRecord] = {}
        self.config: Dict[str, Any] = {}
        self._load()

    # -- locating / creating the part -------------------------------------
    @classmethod
    def find_existing(cls, package: Package) -> Optional[str]:
        for name in package.names():
            m = re.match(r"^customXml/item(\d+)\.xml$", name)
            if not m:
                continue
            try:
                root = package.root(name)
            except Exception:  # noqa: BLE001
                continue
            if root.tag == _q("equations"):
                return name
        return None

    @classmethod
    def open(cls, package: Package, host: str) -> "EquationStore":
        existing = cls.find_existing(package)
        if existing is not None:
            return cls(package, existing)
        return cls._create(package, host)

    @classmethod
    def _create(cls, package: Package, host: str) -> "EquationStore":
        # choose next free itemN / itemPropsN pair
        used_n = set()
        for name in package.names():
            m = re.match(r"^customXml/item(?:Props)?(\d+)\.xml$", name)
            if m:
                used_n.add(int(m.group(1)))
        n = 1
        while n in used_n:
            n += 1
        part = f"customXml/item{n}.xml"
        props = f"customXml/itemProps{n}.xml"
        rels = f"customXml/_rels/item{n}.xml.rels"

        root = etree.Element(_q("equations"), nsmap={"meq": MEQ})
        root.set("version", "1")
        root.set("generator", "eqbridge/0.1")
        package.create_xml(part, root)

        # datastore item properties (itemID GUID needed by Word)
        ds_root = etree.Element(clark(ns.DS, "datastoreItem"), nsmap={"ds": ns.DS})
        ds_root.set(clark(ns.DS, "itemID"), "{" + str(uuid.uuid4()).upper() + "}")
        srefs = etree.SubElement(ds_root, clark(ns.DS, "schemaRefs"))
        sref = etree.SubElement(srefs, clark(ns.DS, "schemaRef"))
        sref.set(clark(ns.DS, "uri"), MEQ)
        package.create_xml(props, ds_root)
        # itemN.xml -> itemPropsN.xml
        rels_root = etree.Element(clark(ns.PR, "Relationships"), nsmap={None: ns.PR})
        rel = etree.SubElement(rels_root, clark(ns.PR, "Relationship"))
        rel.set("Id", "rId1")
        rel.set("Type", ns.RT_CUSTOM_XML_PROPS)
        rel.set("Target", f"itemProps{n}.xml")
        package.create_xml(rels, rels_root)

        ct = package.content_types()
        ct.ensure_default("xml", ns.CT_XML)
        ct.ensure_default("rels", ns.CT_RELS)
        ct.ensure_override("/" + part, ns.CT_XML)
        ct.ensure_override("/" + props, ns.CT_CUSTOM_XML_PROPS)

        # host relationship + PowerPoint custDataLst
        if host == "docx":
            r = package.rels("word/document.xml")
            r.ensure_part_rel(ns.RT_CUSTOM_XML, part)
        elif host == "pptx":
            r = package.rels("ppt/presentation.xml")
            rid = r.ensure_part_rel(ns.RT_CUSTOM_XML, part)
            _add_pptx_cust_data(package, "ppt/presentation.xml", rid)
        else:
            raise ValueError(host)
        return cls(package, part)

    # -- serialisation -----------------------------------------------------
    def _load(self) -> None:
        root = self.package.root(self.part_name)
        cfg = root.find(_q("config"))
        if cfg is not None and (cfg.text or "").strip():
            self.config = _loads(cfg.text or "{}")
        for eq in root.findall(_q("equation")):
            rec = EquationRecord(id=eq.get("id") or "")
            rec.kind = eq.get("kind", "display")
            rec.rev = int(eq.get("rev", "1"))
            rec.source = eq.get("source", "editor")
            rec.created = eq.get("created", "")
            rec.updated = eq.get("updated", "")
            hashes = eq.find(_q("hashes"))
            if hashes is not None:
                rec.semantic_hash = hashes.get("semantic", "")
                rec.format_hash = hashes.get("format", "")
            for child in eq:
                if not isinstance(child.tag, str):
                    continue
                local = child.tag.rsplit("}", 1)[-1]
                text = child.text or ""
                if local == "ast" and text:
                    rec.ast = _loads(text)
                elif local == "latex":
                    rec.latex = text
                elif local == "style" and text:
                    rec.style = _loads(text)
                elif local == "numbering" and text:
                    rec.numbering = _loads(text)
                elif local == "anchor" and text:
                    rec.anchor = _loads(text)
                elif local == "assets" and text:
                    rec.assets = _loads(text)
                elif local == "extra" and text:
                    rec.extra = _loads(text)
            self.records[rec.id] = rec

    def save(self) -> None:
        root = self.package.root(self.part_name)
        for child in list(root):
            root.remove(child)
        if self.config:
            cfg = etree.SubElement(root, _q("config"))
            _set_text(cfg, jdumps(self.config))
        for rec in sorted(self.records.values(), key=lambda r: r.id):
            eq = etree.SubElement(root, _q("equation"))
            eq.set("id", rec.id)
            eq.set("kind", rec.kind)
            eq.set("rev", str(rec.rev))
            eq.set("source", rec.source)
            eq.set("created", rec.created)
            eq.set("updated", rec.updated)
            hashes = etree.SubElement(eq, _q("hashes"))
            hashes.set("semantic", rec.semantic_hash)
            hashes.set("format", rec.format_hash)
            for name, value in (
                ("ast", jdumps(rec.ast)),
                ("latex", rec.latex or ""),
                ("style", jdumps(rec.style)),
                ("numbering", jdumps(rec.numbering) if rec.numbering is not None else None),
                ("anchor", jdumps(rec.anchor)),
                ("assets", jdumps(rec.assets)),
                ("extra", jdumps(rec.extra) if rec.extra else None),
            ):
                if value is None:
                    continue
                el = etree.SubElement(eq, _q(name))
                _set_text(el, value)

    # -- dict-like API -----------------------------------------------------
    def get(self, eq_id: str) -> Optional[EquationRecord]:
        return self.records.get(eq_id)

    def upsert(self, rec: EquationRecord) -> EquationRecord:
        self.records[rec.id] = rec
        return rec

    def remove(self, eq_id: str) -> Optional[EquationRecord]:
        return self.records.pop(eq_id, None)

    def all(self) -> Iterable[EquationRecord]:
        return list(self.records.values())

    def __iter__(self) -> Iterator[EquationRecord]:
        return iter(self.records.values())

    def __len__(self) -> int:
        return len(self.records)


def _set_text(el: etree._Element, text: str) -> None:
    """Store text as CDATA (keeps JSON readable and avoids entity noise)."""
    el.text = etree.CDATA(_cdata_escape(text))


def _loads(text: str):
    import json
    try:
        return json.loads(text)
    except Exception:  # noqa: BLE001
        return {}


def _add_pptx_cust_data(package: Package, presentation_part: str, rid: str) -> None:
    """Add ``<p:custDataLst><p:custData r:id=.../></p:custDataLst>`` in schema order."""
    root = package.root(presentation_part)
    cd = root.find(clark(ns.P, "custDataLst"))
    if cd is None:
        cd = etree.Element(clark(ns.P, "custDataLst"))
        # CT_Presentation order: ... photoAlbum?, custDataLst?, kinsoku?, defaultTextStyle?, ...
        later = {
            "kinsoku", "defaultTextStyle", "modifyVerifier", "extLst",
        }
        inserted = False
        for i, child in enumerate(root):
            ln = child.tag.rsplit("}", 1)[-1]
            if ln in later:
                root.insert(i, cd)
                inserted = True
                break
        if not inserted:
            root.append(cd)
    # dedupe: drop any existing p:custData with same r:id
    for el in list(cd.findall(clark(ns.P, "custData"))):
        if el.get(clark(ns.R, "id")) == rid:
            return
    el = etree.SubElement(cd, clark(ns.P, "custData"))
    el.set(clark(ns.R, "id"), rid)
