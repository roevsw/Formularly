"""Minimal OPC (OOXML package) reader/writer built on :mod:`zipfile`.

Only the parts a conversion touches are parsed; every other ZIP entry keeps
its original compression, timestamps and attributes.  XML parts are parsed
with :mod:`xml.etree.ElementTree` and serialised with the original namespace
prefixes and root declarations so Word and PowerPoint see the same dialet
they wrote.
"""
from __future__ import annotations

import io
import posixpath
import re
import zipfile
from typing import Any, Dict, Iterable, List, Optional, Tuple
import xml.etree.ElementTree as ET

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
PIC_NS = "http://schemas.openxmlformats.org/drawingml/2006/picture"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
A14_NS = "http://schemas.microsoft.com/office/drawing/2010/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
ASVG_NS = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
WPS_NS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
WPG_NS = "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"
V_NS = "urn:schemas-microsoft-com:vml"
O_NS = "urn:schemas-microsoft-com:office:office"
W14_NS = "http://schemas.microsoft.com/office/word/2010/wordml"
W15_NS = "http://schemas.microsoft.com/office/word/2012/wordml"
P14_NS = "http://schemas.microsoft.com/office/powerpoint/2010/main"
DS_NS = "http://schemas.openxmlformats.org/officeDocument/2006/customXml"
XML_NS = "http://www.w3.org/XML/1998/namespace"
MEQ_NS = "urn:openmath:eq:1"
FEQ_NS = "urn:formularly:equation:1"

PREFIXES = {
    "w": W_NS, "m": M_NS, "r": R_NS, "wp": WP_NS, "a": A_NS, "pic": PIC_NS,
    "mc": MC_NS, "a14": A14_NS, "p": P_NS, "asvg": ASVG_NS, "wps": WPS_NS,
    "wpg": WPG_NS, "v": V_NS, "o": O_NS, "w14": W14_NS, "w15": W15_NS,
    "p14": P14_NS, "ds": DS_NS, "meq": MEQ_NS, "feq": FEQ_NS,
}

CT = "http://schemas.openxmlformats.org/package/2006/content-types"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

CT_RELS = "application/vnd.openxmlformats-package.relationships+xml"
CT_XML = "application/xml"

RT_IMAGE = R + "/image"
RT_CUSTOM_XML = R + "/customXml"
RT_CUSTOM_XML_PROPS = R + "/customXmlProps"
RT_OLE_OBJECT = R + "/oleObject"
RT_TAGS = R + "/tags"

for _pfx, _uri in PREFIXES.items():
    try:
        ET.register_namespace(_pfx, _uri)
    except ValueError:
        pass

CT_PNG = "image/png"
CT_SVG = "image/svg+xml"
CT_CUSTOM_XML_PROPS = "application/vnd.openxmlformats-officedocument.customXmlProperties+xml"
CT_OLE_OBJECT = "application/vnd.openxmlformats-officedocument.oleObject"


def _local(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.split("}", 1)[1] if tag.startswith("{") else tag


def _ns(tag: Any) -> str:
    if isinstance(tag, str) and tag.startswith("{"):
        return tag[1:].split("}", 1)[0]
    return ""


def clark(ns: str, local: str) -> str:
    return f"{{{ns}}}{local}"


def _split_part(name: str) -> Tuple[str, str]:
    if "/" not in name:
        return "", name
    d, b = name.rsplit("/", 1)
    return d, b


def rels_part_for(part: str) -> str:
    d, b = _split_part(part)
    return f"{d}/_rels/{b}.rels" if d else f"_rels/{b}.rels"


def resolve_target(source_part: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    d, _b = _split_part(source_part)
    return posixpath.normpath(posixpath.join(d, target)) if d else posixpath.normpath(target)


def relative_target(source_part: str, target_part: str) -> str:
    d, _b = _split_part(source_part)
    if not d:
        return target_part
    return posixpath.relpath(target_part, d)


_ROOT_DECL_RE = re.compile(r'xmlns(?::([A-Za-z_][\w.-]*))?\s*=\s*"([^"]*)"')


class Package:
    """An OOXML ZIP package held in memory."""

    def __init__(self, source: Any = None):
        self._entries: Dict[str, bytes] = {}
        self._infos: Dict[str, zipfile.ZipInfo] = {}
        self._order: List[str] = []
        self._xml_meta: Dict[str, Dict[str, Any]] = {}
        self._parsed: Dict[str, ET.Element] = {}
        if source is not None:
            self.load(source)

    # -- loading -----------------------------------------------------------
    def load(self, source: Any) -> "Package":
        try:
            if isinstance(source, (bytes, bytearray)):
                zf = zipfile.ZipFile(io.BytesIO(bytes(source)))
            elif hasattr(source, "read"):
                zf = zipfile.ZipFile(source)
            else:
                zf = zipfile.ZipFile(str(source))
        except zipfile.BadZipFile as exc:
            raise ValueError(f"not a valid OOXML package: {exc}") from exc
        with zf:
            for info in zf.infolist():
                name = info.filename
                self._order.append(name)
                self._entries[name] = zf.read(name)
                self._infos[name] = info
        return self

    @classmethod
    def from_bytes(cls, data: bytes) -> "Package":
        return cls(bytes(data))

    # -- basic access ------------------------------------------------------
    def names(self) -> List[str]:
        return list(self._order)

    def has(self, name: str) -> bool:
        return name in self._entries

    def read(self, name: str) -> bytes:
        return self._entries[name]

    def text(self, name: str) -> str:
        return self._entries[name].decode("utf-8")

    def kind(self) -> str:
        if "word/document.xml" in self._entries:
            return "docx"
        if "ppt/presentation.xml" in self._entries:
            return "pptx"
        return "unknown"

    def set_bytes(self, name: str, data: bytes, *, compress_type: Optional[int] = None) -> None:
        if name not in self._entries:
            self._order.append(name)
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = compress_type if compress_type is not None else zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            self._infos[name] = info
        elif compress_type is not None:
            self._infos[name].compress_type = compress_type
        self._entries[name] = bytes(data)
        self._xml_meta.pop(name, None)
        self._parsed.pop(name, None)

    def delete(self, name: str) -> bool:
        if name not in self._entries:
            return False
        del self._entries[name]
        self._infos.pop(name, None)
        self._parsed.pop(name, None)
        self._xml_meta.pop(name, None)
        self._order = [n for n in self._order if n != name]
        return True

    def rename(self, old: str, new: str) -> None:
        if old not in self._entries:
            raise KeyError(old)
        data = self._entries.pop(old)
        info = self._infos.pop(old)
        info.filename = new
        self._entries[new] = data
        self._infos[new] = info
        self._order = [new if n == old else n for n in self._order]
        if old in self._xml_meta:
            self._xml_meta[new] = self._xml_meta.pop(old)
        if old in self._parsed:
            self._parsed[new] = self._parsed.pop(old)

    # -- XML parts ---------------------------------------------------------
    def _read_xml_meta(self, data: bytes) -> Dict[str, Any]:
        ns_pairs: List[Tuple[str, str]] = []
        try:
            for event, pair in ET.iterparse(io.BytesIO(data), events=("start-ns",)):
                prefix, uri = pair
                ns_pairs.append((prefix or "", uri))
        except ET.ParseError:
            pass
        text = data.decode("utf-8", "replace")
        m = re.search(r"<\?xml[^>]*\?>", text)
        decl = m.group(0) if m else None
        body_start = text.find("?>")
        start = text.find("<", body_start + 2 if decl else 0)
        start_tag = ""
        if start >= 0:
            end = text.find(">", start)
            if end >= 0:
                start_tag = text[start:end + 1]
        root_decls: List[Tuple[str, str]] = []
        for pfx, uri in _ROOT_DECL_RE.findall(start_tag):
            root_decls.append((pfx or "", uri))
        return {"ns": ns_pairs, "root_decls": root_decls, "decl": decl}

    def xml(self, name: str) -> ET.Element:
        if name in self._parsed:
            return self._parsed[name]
        data = self._entries[name]
        self._xml_meta[name] = self._read_xml_meta(data)
        parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
        root = ET.fromstring(data, parser=parser)
        self._parsed[name] = root
        return root

    def root(self, name: str) -> ET.Element:
        return self.xml(name)

    def set_xml(self, name: str, root: ET.Element, *, meta: Optional[Dict[str, Any]] = None) -> None:
        info = meta if meta is not None else self._xml_meta.get(name) or self._read_xml_meta(self._entries.get(name, b""))
        self._parsed[name] = root
        self._xml_meta[name] = info
        self._entries[name] = self._serialize_xml(root, info)
        if name not in self._order:
            self._order.append(name)
            zi = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o600 << 16
            self._infos[name] = zi

    def create_xml(self, name: str, root: ET.Element,
                   meta: Optional[Dict[str, Any]] = None) -> ET.Element:
        if meta is None:
            uri = _ns(root.tag)
            if uri in (PR, CT):
                meta = {"ns": [("", uri)], "root_decls": [("", uri)], "decl": None}
            else:
                meta = {"ns": [], "root_decls": [], "decl": None}
        self._xml_meta[name] = meta
        self.set_xml(name, root, meta=meta)
        return root

    def _serialize_xml(self, root: ET.Element, meta: Dict[str, Any]) -> bytes:
        # Register the prefixes this part used, then anything used by the tree.
        seen: Dict[str, str] = {}
        for pfx, uri in (meta.get("dir_ns") or []) + (meta.get("ns") or []) + (meta.get("root_decls") or []):
            if not uri:
                continue
            if pfx in ("xml", "xmlns"):
                continue
            if pfx in seen and seen[pfx] != uri:
                continue
            seen[pfx] = uri
            try:
                ET.register_namespace(pfx, uri)
            except ValueError:
                continue
        body = ET.tostring(root, encoding="unicode", short_empty_elements=True)
        body = body.replace(" />", "/>")
        # Restore root namespace declarations that ElementTree omitted because
        # no element or attribute in the body used them (mc:Ignorable etc.).
        decls = list(meta.get("root_decls") or [])
        if decls:
            end = body.find(">")
            self_closing = end > 0 and body[end - 1] == "/"
            insert_at = end - 1 if self_closing else end
            head = body[:insert_at]
            extra = []
            for pfx, uri in decls:
                attr = f"xmlns:{pfx}" if pfx else "xmlns"
                if re.search(r"\s" + re.escape(attr) + r"\s*=\s*\"", head):
                    continue
                extra.append(f' {attr}="{uri}"')
            if extra:
                body = body[:insert_at] + "".join(extra) + body[insert_at:]
        decl = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        return (decl + body).encode("utf-8")

    # -- content types -----------------------------------------------------
    def content_types(self) -> "ContentTypes":
        return ContentTypes(self)

    # -- relationships -----------------------------------------------------
    def rels(self, part: str) -> "Relationships":
        return Relationships(self, part)

    def part_rels(self, part: str) -> Optional["Relationships"]:
        rp = rels_part_for(part)
        if not self.has(rp):
            return None
        return Relationships(self, part)

    # -- writing -----------------------------------------------------------
    def save(self, path: Optional[Any] = None) -> Optional[bytes]:
        # Modified XML parts are written through set_xml(); parts that were
        # only read keep their original bytes so untouched content is stable.
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
            ordered = list(self._order)
            if "[Content_Types].xml" in ordered:
                ordered.remove("[Content_Types].xml")
                ordered.insert(0, "[Content_Types].xml")
            for name in ordered:
                if name not in self._entries:
                    continue
                src = self._infos.get(name)
                zi = zipfile.ZipInfo(name, date_time=src.date_time if src else (1980, 1, 1, 0, 0, 0))
                zi.compress_type = src.compress_type if src else zipfile.ZIP_DEFLATED
                zi.external_attr = src.external_attr if src else (0o600 << 16)
                zi.create_system = src.create_system if src else 0
                zi.comment = src.comment if src and src.comment else b""
                zf.writestr(zi, self._entries[name])
        data = buf.getvalue()
        if path is not None:
            with open(str(path), "wb") as fh:
                fh.write(data)
            return None
        return data


class ContentTypes:
    def __init__(self, pkg: Package):
        self.pkg = pkg
        self.name = "[Content_Types].xml"
        self._root: Optional[ET.Element] = None

    def root(self) -> ET.Element:
        if self._root is None:
            if self.pkg.has(self.name):
                self._root = self.pkg.xml(self.name)
            else:
                self._root = ET.Element(clark(CT, "Types"))
        return self._root

    def _defaults(self) -> Dict[str, ET.Element]:
        out = {}
        for el in self.root():
            if _local(el.tag) == "Default":
                out[(el.get("Extension") or "").lower()] = el
        return out

    def _overrides(self) -> Dict[str, ET.Element]:
        out = {}
        for el in self.root():
            if _local(el.tag) == "Override":
                out[el.get("PartName") or ""] = el
        return out

    def ensure_default(self, ext: str, content_type: str) -> None:
        defaults = self._defaults()
        ext = ext.lstrip(".").lower()
        if ext in defaults:
            return
        el = ET.SubElement(self.root(), clark(CT, "Default"))
        el.set("Extension", ext)
        el.set("ContentType", content_type)

    def ensure_override(self, part: str, content_type: str) -> None:
        part = "/" + part.lstrip("/") if not part.startswith("/") else part
        overrides = self._overrides()
        if part in overrides:
            overrides[part].set("ContentType", content_type)
            return
        el = ET.SubElement(self.root(), clark(CT, "Override"))
        el.set("PartName", part)
        el.set("ContentType", content_type)

    def remove_override(self, part: str) -> None:
        part = "/" + part.lstrip("/") if not part.startswith("/") else part
        root = self.root()
        for el in list(root):
            if _local(el.tag) == "Override" and (el.get("PartName") or "") == part:
                root.remove(el)

    def flush(self) -> None:
        if self._root is not None:
            self.pkg.set_xml(self.name, self._root)


class Relationships:
    def __init__(self, pkg: Package, source_part: str):
        self.pkg = pkg
        self.source_part = source_part
        self.name = rels_part_for(source_part)
        self._root: Optional[ET.Element] = None

    def root(self) -> ET.Element:
        if self._root is None:
            if self.pkg.has(self.name):
                self._root = self.pkg.xml(self.name)
            else:
                self._root = ET.Element(clark(PR, "Relationships"))
                self._pkg_created = True
        return self._root

    def items(self) -> List[Dict[str, Any]]:
        out = []
        for el in self.root():
            if _local(el.tag) != "Relationship":
                continue
            out.append({
                "id": el.get("Id") or "",
                "type": el.get("Type") or "",
                "target": el.get("Target") or "",
                "mode": el.get("TargetMode"),
                "part": resolve_target(self.source_part, el.get("Target") or ""),
            })
        return out

    def next_id(self) -> str:
        used = {el.get("Id") for el in self.root() if _local(el.tag) == "Relationship"}
        n = 1
        while f"rId{n}" in used:
            n += 1
        return f"rId{n}"

    def ensure(self, rel_type: str, target_part: str, *, target_mode: Optional[str] = None) -> str:
        target = target_part if target_mode == "External" else relative_target(self.source_part, target_part)
        for el in self.root():
            if _local(el.tag) != "Relationship":
                continue
            if el.get("Type") == rel_type and el.get("Target") == target and el.get("TargetMode") == target_mode:
                return el.get("Id") or ""
        rid = self.next_id()
        el = ET.SubElement(self.root(), clark(PR, "Relationship"))
        el.set("Id", rid)
        el.set("Type", rel_type)
        el.set("Target", target)
        if target_mode:
            el.set("TargetMode", target_mode)
        return rid

    def remove_by_id(self, rid: str) -> None:
        root = self.root()
        for el in list(root):
            if _local(el.tag) == "Relationship" and el.get("Id") == rid:
                root.remove(el)

    def flush(self) -> None:
        if self._root is None:
            return
        meta = self.pkg._xml_meta.get(self.name)
        if not meta or (not meta.get("ns") and not meta.get("root_decls")):
            meta = {"ns": [("", PR)], "root_decls": [("", PR)], "decl": None}
            self.pkg._xml_meta[self.name] = meta
        self.pkg.set_xml(self.name, self._root, meta=meta)
        ct = self.pkg.content_types()
        ct.ensure_default("rels", CT_RELS)
        ct.flush()


__all__ = ["Package", "ContentTypes", "Relationships", "rels_part_for",
           "resolve_target", "relative_target", "clark", "CT", "PR", "R",
           "RT_IMAGE", "RT_CUSTOM_XML", "RT_CUSTOM_XML_PROPS", "RT_OLE_OBJECT",
           "RT_TAGS", "CT_PNG", "CT_SVG", "CT_XML", "CT_RELS",
           "CT_CUSTOM_XML_PROPS", "CT_OLE_OBJECT"]
