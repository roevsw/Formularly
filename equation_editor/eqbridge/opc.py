"""Open Packaging Conventions layer: zip parts, content types, relationships.

Only the Python standard library + lxml are required.  The package is kept
in memory as raw bytes per part plus a cached lxml tree for every part that
was parsed or created; saving rewrites the zip deterministically.
"""
from __future__ import annotations

import io
import posixpath
import re
import zipfile
from typing import Dict, Iterable, List, Optional

from lxml import etree

from . import namespaces as ns
from .xmlutil import PARSER, clark, parse_xml, serialize

ZIP_EPOCH = (2020, 1, 1, 0, 0, 0)
CT_NAME = "[Content_Types].xml"


# ---------------------------------------------------------------------------
# path helpers
# ---------------------------------------------------------------------------

def rels_part_name(part: str) -> str:
    if not part:
        return "_rels/.rels"
    d, b = posixpath.split(part)
    return posixpath.join(d, "_rels", b + ".rels") if d else posixpath.join("_rels", b + ".rels")


def source_from_rels(rels_name: str) -> Optional[str]:
    if rels_name == "_rels/.rels":
        return ""
    d, b = posixpath.split(rels_name)
    if posixpath.basename(d) != "_rels" or not b.endswith(".rels"):
        return None
    parent = posixpath.dirname(d)
    base = b[: -len(".rels")]
    return posixpath.join(parent, base) if parent else base


def resolve_part_name(source_part: str, target: str) -> str:
    if target.startswith("/"):
        return target[1:]
    base = posixpath.dirname(source_part) if source_part else ""
    return posixpath.normpath(posixpath.join(base, target))


def relative_target(source_part: str, target_part: str) -> str:
    base = posixpath.dirname(source_part) if source_part else ""
    if not base:
        return target_part
    return posixpath.relpath(target_part, base)


# ---------------------------------------------------------------------------
# Package
# ---------------------------------------------------------------------------

class Package:
    def __init__(self, path: Optional[str] = None):
        self._parts: Dict[str, bytes] = {}
        self._order: List[str] = []
        self._roots: Dict[str, etree._Element] = {}
        if path is not None:
            self.load(path)

    # -- io ---------------------------------------------------------------
    def load(self, path: str) -> "Package":
        with open(path, "rb") as fh:
            data = fh.read()
        return self.load_bytes(data)

    def load_bytes(self, data: bytes) -> "Package":
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                name = info.filename
                if name in self._parts:
                    raise ValueError(f"duplicate zip entry: {name}")
                self._parts[name] = zf.read(name)
                self._order.append(name)
        return self

    def save(self, path: Optional[str] = None) -> bytes:
        buf = io.BytesIO()
        names = list(self._order)
        for extra in self._roots:
            if extra not in self._parts:
                names.append(extra)
                self._order.append(extra)
                self._parts[extra] = b""
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
            for name in names:
                if name not in self._parts:
                    continue
                if name in self._roots:
                    data = serialize(self._roots[name])
                    self._parts[name] = data
                else:
                    data = self._parts[name]
                zi = zipfile.ZipInfo(name, date_time=ZIP_EPOCH)
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = 0o600 << 16
                zf.writestr(zi, data)
        out = buf.getvalue()
        if path is not None:
            with open(path, "wb") as fh:
                fh.write(out)
        return out

    # -- part access -------------------------------------------------------
    def names(self) -> List[str]:
        return [n for n in self._order if n in self._parts]

    def has(self, name: str) -> bool:
        return name in self._parts

    def read_bytes(self, name: str) -> bytes:
        if name in self._roots:
            return serialize(self._roots[name])
        return self._parts[name]

    def write_bytes(self, name: str, data: bytes) -> None:
        if name in self._roots:
            del self._roots[name]
        if name not in self._parts:
            self._order.append(name)
        self._parts[name] = data

    def remove(self, name: str) -> None:
        self._parts.pop(name, None)
        self._roots.pop(name, None)
        if name in self._order:
            self._order.remove(name)

    def root(self, name: str) -> etree._Element:
        if name in self._roots:
            return self._roots[name]
        if name not in self._parts:
            raise KeyError(f"no such part: {name}")
        root = parse_xml(self._parts[name])
        self._roots[name] = root
        return root

    def set_root(self, name: str, root: etree._Element) -> None:
        if name not in self._parts:
            self._order.append(name)
            self._parts[name] = b""
        self._roots[name] = root

    def xml(self, name: str) -> "XmlPart":
        return XmlPart(self, name)

    def create_xml(self, name: str, root: etree._Element) -> "XmlPart":
        self.set_root(name, root)
        return XmlPart(self, name)

    # -- typed helpers -----------------------------------------------------
    def content_types(self) -> "ContentTypes":
        return ContentTypes(self)

    def rels(self, source_part: str) -> "Relationships":
        return Relationships(self, source_part)

    def next_free_name(self, pattern: str, start: int = 1) -> str:
        """``pattern`` contains ``{n}``; returns first name not already used."""
        n = start
        used = set(self._parts) | set(self._roots)
        while True:
            cand = pattern.format(n=n)
            if cand not in used:
                return cand
            n += 1

    # -- validation --------------------------------------------------------
    def validate(self) -> dict:
        """Structural validation; returns {'errors': [...], 'warnings': [...]}."""
        errors: List[str] = []
        warnings: List[str] = []
        if CT_NAME not in self._parts:
            errors.append(f"missing {CT_NAME}")
        for name in self.names():
            if name.endswith(".xml") or name.endswith(".rels"):
                try:
                    self.root(name)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"XML parse error in {name}: {exc}")
        ct = self.content_types()
        for name in self.names():
            if name == CT_NAME or name.endswith(".rels"):
                continue
            if name == "/":
                continue
            try:
                ctype = ct.content_type(name)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"content type lookup failed for {name}: {exc}")
                continue
            if ctype is None:
                errors.append(f"no content type for part /{name}")
        for name in self.names():
            if not name.endswith(".rels"):
                continue
            source = source_from_rels(name)
            if source is None:
                warnings.append(f"unusual rels part name: {name}")
                continue
            try:
                root = self.root(name)
            except Exception:
                continue
            for rel in root.findall(clark(ns.PR, "Relationship")):
                if rel.get("TargetMode") == "External":
                    continue
                target = rel.get("Target", "")
                resolved = resolve_part_name(source, target)
                if resolved not in self._parts and resolved not in self._roots:
                    errors.append(f"{name}: relationship {rel.get('Id')} -> {target!r} points to missing part {resolved!r}")
        return {"errors": errors, "warnings": warnings}


class XmlPart:
    """Handle to one XML part inside a :class:`Package`."""

    def __init__(self, package: Package, name: str):
        self.package = package
        self.name = name

    @property
    def root(self) -> etree._Element:
        return self.package.root(self.name)

    def replace_root(self, root: etree._Element) -> None:
        self.package.set_root(self.name, root)

    def tostring(self, pretty: bool = False) -> bytes:
        return serialize(self.root, pretty=pretty)


# ---------------------------------------------------------------------------
# [Content_Types].xml
# ---------------------------------------------------------------------------

class ContentTypes:
    def __init__(self, package: Package):
        self.package = package
        self.name = CT_NAME
        if not package.has(CT_NAME):
            root = etree.Element(clark(ns.CT, "Types"), nsmap={None: ns.CT})
            package.set_root(CT_NAME, root)

    @property
    def root(self) -> etree._Element:
        return self.package.root(CT_NAME)

    def _reset_if_created(self):
        pass

    def ensure_default(self, ext: str, content_type: str) -> None:
        ext = ext.lstrip(".").lower()
        for el in self.root.findall(clark(ns.CT, "Default")):
            if el.get("Extension", "").lower() == ext:
                if el.get("ContentType") != content_type:
                    el.set("ContentType", content_type)
                return
        el = etree.SubElement(self.root, clark(ns.CT, "Default"))
        el.set("Extension", ext)
        el.set("ContentType", content_type)

    def ensure_override(self, partname: str, content_type: str) -> None:
        if not partname.startswith("/"):
            partname = "/" + partname
        for el in self.root.findall(clark(ns.CT, "Override")):
            if el.get("PartName") == partname:
                if el.get("ContentType") != content_type:
                    el.set("ContentType", content_type)
                return
        el = etree.SubElement(self.root, clark(ns.CT, "Override"))
        el.set("PartName", partname)
        el.set("ContentType", content_type)

    def remove_override(self, partname: str) -> None:
        if not partname.startswith("/"):
            partname = "/" + partname
        for el in list(self.root.findall(clark(ns.CT, "Override"))):
            if el.get("PartName") == partname:
                self.root.remove(el)

    def defaults(self) -> Dict[str, str]:
        return {el.get("Extension", "").lower(): el.get("ContentType", "")
                for el in self.root.findall(clark(ns.CT, "Default"))}

    def overrides(self) -> Dict[str, str]:
        return {el.get("PartName", ""): el.get("ContentType", "")
                for el in self.root.findall(clark(ns.CT, "Override"))}

    def content_type(self, partname: str) -> Optional[str]:
        pn = "/" + partname.lstrip("/")
        ov = self.overrides()
        if pn in ov:
            return ov[pn]
        ext = posixpath.splitext(pn)[1].lstrip(".").lower()
        return self.defaults().get(ext)


# ---------------------------------------------------------------------------
# Relationships
# ---------------------------------------------------------------------------

class Relationships:
    def __init__(self, package: Package, source_part: str):
        self.package = package
        self.source_part = source_part
        self.name = rels_part_name(source_part)
        if not package.has(self.name):
            root = etree.Element(clark(ns.PR, "Relationships"), nsmap={None: ns.PR})
            package.set_root(self.name, root)

    @property
    def root(self) -> etree._Element:
        return self.package.root(self.name)

    def items(self) -> List[dict]:
        out = []
        for el in self.root.findall(clark(ns.PR, "Relationship")):
            out.append({
                "id": el.get("Id"),
                "type": el.get("Type"),
                "target": el.get("Target"),
                "target_mode": el.get("TargetMode"),
            })
        return out

    def next_rid(self) -> str:
        used = {it["id"] for it in self.items() if it["id"]}
        n = 1
        while f"rId{n}" in used:
            n += 1
        return f"rId{n}"

    def add(self, type_: str, target: str, target_mode: Optional[str] = None,
            rid: Optional[str] = None) -> str:
        if rid is None:
            rid = self.next_rid()
        el = etree.SubElement(self.root, clark(ns.PR, "Relationship"))
        el.set("Id", rid)
        el.set("Type", type_)
        el.set("Target", target)
        if target_mode:
            el.set("TargetMode", target_mode)
        return rid

    def find(self, type_: Optional[str] = None, target: Optional[str] = None) -> List[dict]:
        out = []
        for it in self.items():
            if type_ is not None and it["type"] != type_:
                continue
            if target is not None and it["target"] != target:
                continue
            out.append(it)
        return out

    def ensure(self, type_: str, target: str, target_mode: Optional[str] = None) -> str:
        for it in self.items():
            if it["type"] == type_ and it["target"] == target and it["target_mode"] == target_mode:
                return it["id"]
        return self.add(type_, target, target_mode)

    def ensure_part_rel(self, type_: str, target_part: str) -> str:
        """Ensure a relationship from ``source_part`` to package part ``target_part``."""
        rel_target = relative_target(self.source_part, target_part)
        return self.ensure(type_, rel_target)

    def resolve_part(self, rid: str) -> Optional[str]:
        for it in self.items():
            if it["id"] == rid:
                if it["target_mode"] == "External":
                    return None
                return resolve_part_name(self.source_part, it["target"])
        return None

    def remove(self, rid: str) -> None:
        for el in list(self.root.findall(clark(ns.PR, "Relationship"))):
            if el.get("Id") == rid:
                self.root.remove(el)

    def remove_target(self, target: str) -> int:
        n = 0
        for el in list(self.root.findall(clark(ns.PR, "Relationship"))):
            if el.get("Target") == target:
                self.root.remove(el)
                n += 1
        return n
