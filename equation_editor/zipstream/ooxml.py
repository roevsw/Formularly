"""OOXML packaging helpers on top of :class:`zipstream.patcher.PackagePatcher`.

The helpers cover the package conventions shared by ``.docx`` and ``.pptx``
files: content types, relationships, part naming and structural validation.
Only the Python standard library is used.
"""
from __future__ import annotations

import posixpath
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional

from .errors import EntryNotFoundError, PackageFormatError
from .format import METHOD_DEFLATED, validate_part_name
from .patcher import PackagePatcher

CT_NAME = "[Content_Types].xml"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
PR_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

CT_RELS = "application/vnd.openxmlformats-package.relationships+xml"
CT_XML = "application/xml"


# ---------------------------------------------------------------------------
# path helpers
# ---------------------------------------------------------------------------

def rels_part_name(part: str) -> str:
    if not part:
        return "_rels/.rels"
    directory, base = posixpath.split(part)
    if directory:
        return posixpath.join(directory, "_rels", base + ".rels")
    return posixpath.join("_rels", base + ".rels")


def source_from_rels(rels_name: str) -> Optional[str]:
    if rels_name == "_rels/.rels":
        return ""
    directory, base = posixpath.split(rels_name)
    if posixpath.basename(directory) != "_rels" or not base.endswith(".rels"):
        return None
    parent = posixpath.dirname(directory)
    name = base[: -len(".rels")]
    return posixpath.join(parent, name) if parent else name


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


def _attr(value: str) -> str:
    text = str(value)
    text = (text.replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace('"', "&quot;")
                .replace("\r", "&#13;").replace("\n", "&#10;")
                .replace("\t", "&#9;"))
    return '"' + text + '"'


def parse_xml_bytes(data: bytes, *, part: str = "") -> ET.Element:
    """Parse a package XML part without DTD or entity expansion."""
    head = data[:4096]
    if b"<!DOCTYPE" in head or b"<!ENTITY" in head:
        raise PackageFormatError(f"DTD and entity declarations are not allowed: {part or 'XML part'}")
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise PackageFormatError(f"XML parse error in {part or 'XML part'}: {exc}") from exc


KNOWN_NAMESPACES = {
    "http://schemas.openxmlformats.org/wordprocessingml/2006/main": "w",
    "http://schemas.openxmlformats.org/officeDocument/2006/math": "m",
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships": "r",
    "http://schemas.openxmlformats.org/drawingml/2006/main": "a",
    "http://schemas.openxmlformats.org/drawingml/2006/picture": "pic",
    "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing": "wp",
    "http://schemas.openxmlformats.org/presentationml/2006/main": "p",
    "http://schemas.openxmlformats.org/markup-compatibility/2006": "mc",
    "urn:openmath:eq:1": "meq",
}
_NAMESPACES_REGISTERED = False


def _register_known_namespaces() -> None:
    global _NAMESPACES_REGISTERED
    if _NAMESPACES_REGISTERED:
        return
    for uri, prefix in KNOWN_NAMESPACES.items():
        try:
            ET.register_namespace(prefix, uri)
        except ValueError:
            pass
    _NAMESPACES_REGISTERED = True


def serialize_xml_bytes(root: ET.Element, *, xml_declaration: bool = True) -> bytes:
    _register_known_namespaces()
    return ET.tostring(root, encoding="UTF-8", xml_declaration=xml_declaration)


# ---------------------------------------------------------------------------
# [Content_Types].xml
# ---------------------------------------------------------------------------

class ContentTypes:
    """Read/write view of a package's ``[Content_Types].xml`` part."""

    def __init__(self, package: PackagePatcher):
        self.package = package
        self.name = CT_NAME
        self._defaults: Dict[str, str] = {}
        self._overrides: Dict[str, str] = {}
        self._load()

    def _load(self) -> None:
        if not self.package.has(CT_NAME):
            return
        data = self.package.read_bytes(CT_NAME)
        root = parse_xml_bytes(data, part=CT_NAME)
        if root.tag != f"{{{CT_NS}}}Types":
            raise PackageFormatError(f"{CT_NAME}: unexpected root element {root.tag!r}")
        for child in root:
            if child.tag == f"{{{CT_NS}}}Default":
                ext = (child.get("Extension") or "").lower()
                ctype = child.get("ContentType") or ""
                if ext:
                    self._defaults[ext] = ctype
            elif child.tag == f"{{{CT_NS}}}Override":
                part = child.get("PartName") or ""
                ctype = child.get("ContentType") or ""
                if part:
                    self._overrides[part] = ctype

    def _serialize(self) -> bytes:
        parts = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n',
                 f'<Types xmlns="{CT_NS}">']
        for ext, ctype in self._defaults.items():
            parts.append(f'<Default Extension={_attr(ext)} ContentType={_attr(ctype)}/>')
        for part, ctype in self._overrides.items():
            parts.append(f'<Override PartName={_attr(part)} ContentType={_attr(ctype)}/>')
        parts.append("</Types>")
        return "".join(parts).encode("utf-8")

    def _save(self) -> None:
        self.package.write_bytes(CT_NAME, self._serialize(), compress_type=METHOD_DEFLATED)

    def ensure_default(self, ext: str, content_type: str) -> None:
        ext = ext.lstrip(".").lower()
        if not ext:
            raise ValueError("extension must not be empty")
        current = self._defaults.get(ext)
        if current == content_type:
            return
        self._defaults[ext] = content_type
        self._save()

    def ensure_override(self, partname: str, content_type: str) -> None:
        if not partname.startswith("/"):
            partname = "/" + partname
        current = self._overrides.get(partname)
        if current == content_type:
            return
        self._overrides[partname] = content_type
        self._save()

    def remove_override(self, partname: str) -> bool:
        if not partname.startswith("/"):
            partname = "/" + partname
        if partname in self._overrides:
            del self._overrides[partname]
            self._save()
            return True
        return False

    def defaults(self) -> Dict[str, str]:
        return dict(self._defaults)

    def overrides(self) -> Dict[str, str]:
        return dict(self._overrides)

    def content_type(self, partname: str) -> Optional[str]:
        normalized = "/" + partname.lstrip("/")
        if normalized in self._overrides:
            return self._overrides[normalized]
        lowered = normalized.lower()
        for key, value in self._overrides.items():
            if key.lower() == lowered:
                return value
        ext = posixpath.splitext(normalized)[1].lstrip(".").lower()
        return self._defaults.get(ext)


# ---------------------------------------------------------------------------
# relationships
# ---------------------------------------------------------------------------

class Relationships:
    """Read/write view of one ``.rels`` part."""

    def __init__(self, package: PackagePatcher, source_part: str):
        self.package = package
        self.source_part = source_part
        self.name = rels_part_name(source_part)
        self._items: List[dict] = []
        self._load()

    def _load(self) -> None:
        if not self.package.has(self.name):
            return
        data = self.package.read_bytes(self.name)
        root = parse_xml_bytes(data, part=self.name)
        if root.tag != f"{{{PR_NS}}}Relationships":
            raise PackageFormatError(f"{self.name}: unexpected root element {root.tag!r}")
        for child in root:
            if child.tag != f"{{{PR_NS}}}Relationship":
                continue
            self._items.append({
                "id": child.get("Id") or "",
                "type": child.get("Type") or "",
                "target": child.get("Target") or "",
                "target_mode": child.get("TargetMode"),
            })

    def _serialize(self) -> bytes:
        parts = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n',
                 f'<Relationships xmlns="{PR_NS}">']
        for item in self._items:
            attrs = (f'Id={_attr(item["id"])} Type={_attr(item["type"])} '
                     f'Target={_attr(item["target"])}')
            if item.get("target_mode"):
                attrs += f' TargetMode={_attr(item["target_mode"])}'
            parts.append(f"<Relationship {attrs}/>")
        parts.append("</Relationships>")
        return "".join(parts).encode("utf-8")

    def _save(self) -> None:
        self.package.write_bytes(self.name, self._serialize(), compress_type=METHOD_DEFLATED)

    def items(self) -> List[dict]:
        return [dict(item) for item in self._items]

    def next_rid(self) -> str:
        used = {item["id"] for item in self._items if item.get("id")}
        n = 1
        while f"rId{n}" in used:
            n += 1
        return f"rId{n}"

    def add(self, type_: str, target: str, target_mode: Optional[str] = None,
            rid: Optional[str] = None) -> str:
        if rid is None:
            rid = self.next_rid()
        self._items.append({
            "id": rid,
            "type": type_,
            "target": target,
            "target_mode": target_mode,
        })
        self._save()
        return rid

    def find(self, type_: Optional[str] = None,
             target: Optional[str] = None) -> List[dict]:
        out = []
        for item in self._items:
            if type_ is not None and item["type"] != type_:
                continue
            if target is not None and item["target"] != target:
                continue
            out.append(dict(item))
        return out

    def ensure(self, type_: str, target: str,
               target_mode: Optional[str] = None) -> str:
        for item in self._items:
            if (item["type"] == type_ and item["target"] == target
                    and item.get("target_mode") == target_mode):
                return item["id"]
        return self.add(type_, target, target_mode)

    def ensure_part_rel(self, type_: str, target_part: str) -> str:
        return self.ensure(type_, relative_target(self.source_part, target_part))

    def resolve_part(self, rid: str) -> Optional[str]:
        for item in self._items:
            if item["id"] == rid:
                if item.get("target_mode") == "External":
                    return None
                return resolve_part_name(self.source_part, item["target"])
        return None

    def remove(self, rid: str) -> bool:
        keep = [item for item in self._items if item["id"] != rid]
        if len(keep) == len(self._items):
            return False
        self._items = keep
        self._save()
        return True

    def remove_target(self, target: str) -> int:
        keep = [item for item in self._items if item["target"] != target]
        removed = len(self._items) - len(keep)
        if removed:
            self._items = keep
            self._save()
        return removed


# ---------------------------------------------------------------------------
# package facade
# ---------------------------------------------------------------------------

class OoxmlPackage(PackagePatcher):
    """Streaming package patcher with OOXML content-type and rels helpers."""

    def content_types(self) -> ContentTypes:
        return ContentTypes(self)

    def rels(self, source_part: str) -> Relationships:
        return Relationships(self, source_part)

    def next_free_name(self, pattern: str, start: int = 1) -> str:
        used = set(self.names(include_dirs=True))
        n = start
        while True:
            candidate = pattern.format(n=n)
            if candidate not in used:
                return candidate
            n += 1

    def read_xml(self, name: str) -> ET.Element:
        if not self.has(name):
            raise EntryNotFoundError(name)
        return parse_xml_bytes(self.read_bytes(name), part=name)

    def write_xml(self, name: str, root: ET.Element, *,
                  xml_declaration: bool = True) -> bool:
        data = serialize_xml_bytes(root, xml_declaration=xml_declaration)
        return self.write_bytes(name, data)

    def add_part(self, name: str, data: bytes,
                 content_type: Optional[str] = None) -> bool:
        validate_part_name(name)
        changed = self.write_bytes(name, data)
        if content_type:
            self.content_types().ensure_override("/" + name.lstrip("/"), content_type)
        return changed

    def validate(self) -> dict:
        errors: List[str] = []
        warnings: List[str] = []
        if not self.has(CT_NAME):
            errors.append(f"missing {CT_NAME}")
        names = self.names(include_dirs=False)
        lowered: Dict[str, str] = {}
        for name in names:
            low = name.lower()
            if low in lowered and lowered[low] != name:
                errors.append(f"part names differ only by case: {lowered[low]!r} / {name!r}")
            lowered.setdefault(low, name)
            try:
                validate_part_name(name)
            except ValueError as exc:
                errors.append(f"invalid part name {name!r}: {exc}")
        ct = None
        if self.has(CT_NAME):
            try:
                ct = self.content_types()
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{CT_NAME}: {exc}")
        for name in names:
            if name == CT_NAME:
                continue
            if name.endswith(".xml") or name.endswith(".rels"):
                try:
                    parse_xml_bytes(self.read_bytes(name), part=name)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{name}: {exc}")
            if name.endswith(".rels"):
                source = source_from_rels(name)
                if source is None:
                    warnings.append(f"unusual relationships part name: {name}")
                    continue
                try:
                    rels = Relationships(self, source)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{name}: {exc}")
                    continue
                for item in rels.items():
                    if item.get("target_mode") == "External":
                        continue
                    resolved = resolve_part_name(source, item["target"])
                    if not self.has(resolved):
                        errors.append(
                            f"{name}: relationship {item['id']} -> {item['target']!r} "
                            f"points to missing part {resolved!r}")
                continue
            if ct is not None:
                try:
                    ctype = ct.content_type(name)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"content type lookup failed for {name}: {exc}")
                    continue
                if ctype is None:
                    errors.append(f"no content type for part /{name}")
        return {"errors": errors, "warnings": warnings}
