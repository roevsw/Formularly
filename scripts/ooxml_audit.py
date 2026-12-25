#!/usr/bin/env python3
"""Independent structural audit of equation-bearing .docx and .pptx packages.

This module deliberately does not import the application.  It parses the
Open Packaging Conventions container and the WordprocessingML /
PresentationML payloads with only the standard library and lxml, so it can be
used to cross-check packages produced by any generator (including future
own-equation output).

What it checks
--------------
* ZIP integrity, duplicate or unsafe entry names, DTD/entity declarations.
* Content-type coverage for every part, overrides that point at missing parts,
  and content types that disagree with the part they describe.
* Relationship parts: source/target existence, unique ids, relative target
  resolution, external targets, references in XML (r:id/r:embed/r:link) and
  orphaned media/tags relationships.
* WordprocessingML: document body and section properties, content controls,
  equation tags and schemes, fields (SEQ/REF), bookmarks, tab stops, run
  positioning, drawing ids/alt text/extents, and compatibility mode.
* PresentationML: slide list and order, shape ids, transforms, AlternateContent
  choices/fallbacks, a14:m math wrappers, tags, picture fallbacks and media.
* OMML: required slots for every structural math element, nesting rules and
  whitespace preservation.
* Custom XML equation stores: item properties, schema references, record ids,
  JSON payloads, hashes and anchor cross-references.
* Images: PNG chunk/CRC/IHDR validation; SVG root/viewBox/content/script rules;
  aspect ratio against the drawing extent; placeholder detection.
* Profiles: ``legacy`` (0.2 OMML equations), ``own`` (picture equations with
  embedded Formularly data and no OMML) and ``auto``.
* DSMT artefacts: OLE Equation.DSMT4 objects, MTEF streams, DSMT WMF
  pictures and translator/font/program files.

Usage
-----
    python3 ooxml_audit.py FILE.docx [FILE.pptx ...] [--json] [--strict]
    python3 ooxml_audit.py --profile own FILE.docx
    python3 ooxml_audit.py --scan-tree DIR_OR_ZIP [--delivery]
    python3 ooxml_audit.py --selftest
"""
from __future__ import annotations

import argparse
import io
import json
import posixpath
import re
import struct
import sys
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import unquote

from lxml import etree

# ---------------------------------------------------------------------------
# Namespaces and fixed vocabulary
# ---------------------------------------------------------------------------

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
A14 = "http://schemas.microsoft.com/office/drawing/2010/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
ASVG = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"
DS = "http://schemas.openxmlformats.org/officeDocument/2006/customXml"
V = "urn:schemas-microsoft-com:vml"
O = "urn:schemas-microsoft-com:office:office"
MEQ = "urn:openmath:eq:1"
XML = "http://www.w3.org/XML/1998/namespace"

PREFIX_URIS = {
    "w": W, "m": M, "r": R, "wp": WP, "a": A, "pic": PIC, "mc": MC,
    "a14": A14, "p": P, "asvg": ASVG, "ct": CT, "pr": PR, "ds": DS,
    "v": V, "o": O, "meq": MEQ, "xml": XML,
}

CT_RELS = "application/vnd.openxmlformats-package.relationships+xml"
CT_CUSTOM_XML_PROPS = "application/vnd.openxmlformats-officedocument.customXmlProperties+xml"
CT_TAGS = "application/vnd.openxmlformats-officedocument.presentationml.tags+xml"
CT_DOCX_MAIN = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
CT_PPTX_MAIN = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
CT_SLIDE = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
CT_SLIDE_LAYOUT = "application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"
CT_SLIDE_MASTER = "application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"
CT_THEME = "application/vnd.openxmlformats-officedocument.theme+xml"
CT_SETTINGS = "application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"
CT_STYLES = "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"
CT_NUMBERING = "application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"

REL_OFFICE_DOCUMENT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
REL_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
REL_TAGS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/tags"
REL_CUSTOM_XML = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml"
REL_CUSTOM_XML_PROPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXmlProps"

# Relationship kinds that are attached by package metadata rather than an
# r:id attribute in the source XML part.
IMPLICIT_REL_KINDS = {
    "styles", "stylesWithEffects", "settings", "webSettings", "fontTable",
    "theme", "numbering", "footnotes", "endnotes", "comments", "customXmlProps",
    "customXml", "slideLayout", "slideMaster", "presProps", "viewProps",
    "tableStyles", "printerSettings", "core-properties", "extended-properties",
    "custom-properties", "thumbnail", "officeDocument",
}

# Relationship kinds whose targets must be referenced from the source XML.
EXPLICIT_REL_KINDS = {"image", "tags", "hyperlink", "oleObject"}

OMATH_SLOTS = {
    "f": ("num", "den"),
    "rad": ("deg", "e"),
    "sSub": ("e", "sub"),
    "sSup": ("e", "sup"),
    "sSubSup": ("e", "sub", "sup"),
    "sPre": ("sub", "sup", "e"),
    "nary": ("e",),
    "d": ("e",),
    "acc": ("e",),
    "bar": ("e",),
    "func": ("fName", "e"),
    "limLow": ("e", "lim"),
    "limUpp": ("e", "lim"),
    "eqArr": ("e",),
    "box": ("e",),
    "borderBox": ("e",),
    "groupChr": ("e",),
    "phant": ("e",),
    "m": ("mr",),
}

DSMT_MARKERS = (
    b"Equation.DSMT4", b"Equation Native", b"AppsMFCC", b"DSEquations",
    b"\x4d\x61\x74\x68\x54\x79\x70\x65", b"MTEF", b"DSMT",
)
FOREIGN_FILE_PATTERNS = (
    r"(?i)^\x6d\x61\x74\x68\x74\x79\x70\x65\.exe$", r"(?i)^mt6\d*\.dll$", r"(?i)^mathpage\.wll$",
    r"(?i)\.(tdl|ppam|ppamx|dotm|wll)$", r"(?i)^mt ?extra.*\.(ttf|otf)$",
    r"(?i)^dsequations", r"(?i)^\x6d\x61\x74\x68\x74\x79\x70\x65",
)
FORBIDDEN_DIRS = {"node_modules", "__pycache__", ".work", ".git"}
ALLOWED_HIDDEN_DIRS = {".github", ".gitlab", ".well-known", ".config"}

TAG_RE = re.compile(r"^(?P<scheme>eqe:v1|meq|eqe):(?P<id>.+)$")
GUID_RE = re.compile(r"^\{[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


# ---------------------------------------------------------------------------
# Report model
# ---------------------------------------------------------------------------

@dataclass
class Finding:
    severity: str          # "error" | "warning" | "info"
    code: str
    message: str
    part: str = ""

    def to_dict(self) -> dict:
        return {"severity": self.severity, "code": self.code,
                "message": self.message, "part": self.part}


@dataclass
class Report:
    path: str
    kind: str = ""
    profile: str = "auto"
    findings: List[Finding] = field(default_factory=list)
    stats: Dict[str, Any] = field(default_factory=dict)
    internal: Dict[str, Any] = field(default_factory=dict, repr=False)

    def add(self, severity: str, code: str, message: str, part: str = "") -> None:
        self.findings.append(Finding(severity, code, message, part))

    def error(self, code: str, message: str, part: str = "") -> None:
        self.add("error", code, message, part)

    def warn(self, code: str, message: str, part: str = "") -> None:
        self.add("warning", code, message, part)

    def info(self, code: str, message: str, part: str = "") -> None:
        self.add("info", code, message, part)

    @property
    def errors(self) -> List[Finding]:
        return [f for f in self.findings if f.severity == "error"]

    @property
    def warnings(self) -> List[Finding]:
        return [f for f in self.findings if f.severity == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "kind": self.kind,
            "profile": self.profile,
            "ok": self.ok,
            "errors": [f.to_dict() for f in self.errors],
            "warnings": [f.to_dict() for f in self.warnings],
            "stats": self.stats,
        }


def q(prefix: str, local: str) -> str:
    return "{%s}%s" % (PREFIX_URIS[prefix], local)


def localname(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def namespace(tag: Any) -> str:
    if not isinstance(tag, str) or not tag.startswith("{"):
        return ""
    return tag[1:].split("}", 1)[0]


# ---------------------------------------------------------------------------
# XML helpers
# ---------------------------------------------------------------------------

def parse_xml(data: bytes, *, allow_doctype: bool = False) -> etree._Element:
    parser = etree.XMLParser(resolve_entities=False, no_network=True,
                             load_dtd=False, recover=False, huge_tree=True)
    root = etree.fromstring(data, parser=parser)
    if not allow_doctype and root.getroottree().docinfo.doctype:
        raise ValueError("DTD declaration is not allowed in OOXML parts")
    for node in root.iter():
        if isinstance(node, etree._Entity):
            raise ValueError("entity reference is not allowed in OOXML parts")
    return root


# ---------------------------------------------------------------------------
# Container / OPC checks
# ---------------------------------------------------------------------------

def _rels_source(rels_name: str) -> Optional[str]:
    if rels_name == "_rels/.rels":
        return ""
    d, b = posixpath.split(rels_name)
    if posixpath.basename(d) != "_rels" or not b.endswith(".rels"):
        return None
    parent = posixpath.dirname(d)
    base = b[:-5]
    return posixpath.join(parent, base) if parent else base


def _rels_name(source: str) -> str:
    if not source:
        return "_rels/.rels"
    d, b = posixpath.split(source)
    return posixpath.join(d, "_rels", b + ".rels") if d else posixpath.join("_rels", b + ".rels")


def _resolve(source: str, target: str) -> str:
    if target.startswith("/"):
        return posixpath.normpath(target.lstrip("/"))
    base = posixpath.dirname(source) if source else ""
    return posixpath.normpath(posixpath.join(base, target))


def _read_zip(source) -> Tuple[Optional[zipfile.ZipFile], bytes, str]:
    if isinstance(source, (bytes, bytearray)):
        raw = bytes(source)
        label = "<bytes>"
    else:
        p = Path(source)
        raw = p.read_bytes()
        label = str(p)
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except Exception:  # noqa: BLE001
        return None, raw, label
    return zf, raw, label


def _load_parts(rep: Report, zf: zipfile.ZipFile) -> Tuple[Dict[str, bytes], Dict[str, etree._Element]]:
    parts: Dict[str, bytes] = {}
    roots: Dict[str, etree._Element] = {}
    names: List[str] = []
    seen: set = set()
    for info in zf.infolist():
        name = info.filename
        if info.is_dir():
            continue
        if name in seen:
            rep.error("zip.duplicate", f"duplicate zip entry {name!r}", name)
            continue
        seen.add(name)
        if name.startswith("/") or name.startswith("\\") or "\\" in name:
            rep.error("zip.unsafe-name", f"unsafe zip entry name {name!r}", name)
        if ".." in name.split("/"):
            rep.error("zip.unsafe-name", f"zip entry escapes the package root: {name!r}", name)
        if info.flag_bits & 0x1:
            rep.error("zip.encrypted", f"zip entry is encrypted: {name!r}", name)
        try:
            data = zf.read(name)
        except Exception as exc:  # noqa: BLE001
            rep.error("zip.read", f"cannot read {name}: {exc}", name)
            continue
        parts[name] = data
        names.append(name)
    bad = zf.testzip()
    if bad is not None:
        rep.error("zip.crc", f"CRC failure at {bad}", bad)
    rep.stats["part_count"] = len(names)
    rep.stats["xml_parts"] = 0
    for name in names:
        if name.endswith(".xml") or name.endswith(".rels"):
            try:
                roots[name] = parse_xml(parts[name])
                rep.stats["xml_parts"] += 1
            except Exception as exc:  # noqa: BLE001
                code = "xml.doctype" if ("DTD" in str(exc) or "entity" in str(exc).lower()) else "xml.parse"
                rep.error(code, f"XML parse error: {exc}", name)
    return parts, roots


def _check_content_types(rep: Report, parts: Dict[str, bytes],
                         roots: Dict[str, etree._Element]) -> Tuple[Dict[str, str], Dict[str, str]]:
    defaults: Dict[str, str] = {}
    overrides: Dict[str, str] = {}
    name = "[Content_Types].xml"
    if name not in parts:
        rep.error("ct.missing", "package has no [Content_Types].xml")
        return defaults, overrides
    root = roots.get(name)
    if root is None:
        return defaults, overrides
    if root.tag != q("ct", "Types"):
        rep.error("ct.root", f"[Content_Types].xml root is {root.tag!r}, expected ct:Types", name)
    for child in root:
        if not isinstance(child.tag, str):
            continue
        ln = localname(child.tag)
        if namespace(child.tag) != CT:
            rep.error("ct.namespace", f"unexpected element {child.tag!r}", name)
            continue
        if ln == "Default":
            ext = (child.get("Extension") or "")
            ctype = (child.get("ContentType") or "")
            if not ext or not ctype:
                rep.error("ct.default", "Default entry lacks Extension or ContentType", name)
                continue
            if ext.startswith("."):
                rep.error("ct.default", f"Default Extension {ext!r} must not start with a dot", name)
                ext = ext.lstrip(".")
            key = ext.lower()
            if key in defaults:
                rep.error("ct.default-duplicate", f"duplicate Default for extension {key!r}", name)
            defaults[key] = ctype
        elif ln == "Override":
            part = child.get("PartName") or ""
            ctype = child.get("ContentType") or ""
            if not part.startswith("/"):
                rep.error("ct.override", f"Override PartName {part!r} must start with '/'", name)
                continue
            key = part[1:]
            if key in overrides:
                rep.error("ct.override-duplicate", f"duplicate Override for /{key}", name)
            if not ctype:
                rep.error("ct.override", f"Override for /{key} lacks ContentType", name)
            overrides[key] = ctype
        else:
            rep.warn("ct.unknown-child", f"unexpected element <{ln}> in [Content_Types].xml", name)
    if "[Content_Types].xml" in overrides:
        rep.error("ct.override-self", "[Content_Types].xml must not have an Override entry", name)
    if "rels" not in defaults and any(n.endswith(".rels") for n in parts):
        rep.error("ct.rels-default", "missing Default for .rels relationships part", name)
    elif defaults.get("rels") and defaults["rels"] != CT_RELS:
        rep.error("ct.rels-type", f"Default .rels content type is {defaults['rels']!r}", name)
    for part in sorted(overrides):
        if part not in parts:
            rep.error("ct.override-missing", f"Override for missing part /{part}", name)
    for part in sorted(parts):
        if part == "[Content_Types].xml":
            continue
        ext = part.rsplit(".", 1)[-1].lower() if "." in posixpath.basename(part) else ""
        if part not in overrides and ext not in defaults:
            rep.error("ct.coverage", f"part /{part} has no content type", part)
    expected = {
        "word/document.xml": CT_DOCX_MAIN,
        "ppt/presentation.xml": CT_PPTX_MAIN,
        "word/settings.xml": CT_SETTINGS,
        "word/styles.xml": CT_STYLES,
        "word/numbering.xml": CT_NUMBERING,
    }
    for part, want in expected.items():
        if part in parts:
            got = overrides.get(part) or defaults.get(part.rsplit(".", 1)[-1].lower())
            if got and got != want:
                rep.error("ct.role", f"/{part} has content type {got!r}, expected {want!r}", part)
    for part in parts:
        if re.match(r"^ppt/slides/slide\d+\.xml$", part):
            got = overrides.get(part) or defaults.get("xml")
            if got and got != CT_SLIDE:
                rep.error("ct.role", f"/{part} content type is {got!r}, expected {CT_SLIDE!r}", part)
        elif re.match(r"^ppt/slideLayouts/slideLayout\d+\.xml$", part):
            got = overrides.get(part) or defaults.get("xml")
            if got and got != CT_SLIDE_LAYOUT:
                rep.error("ct.role", f"/{part} content type is {got!r}", part)
        elif re.match(r"^ppt/slideMasters/slideMaster\d+\.xml$", part):
            got = overrides.get(part) or defaults.get("xml")
            if got and got != CT_SLIDE_MASTER:
                rep.error("ct.role", f"/{part} content type is {got!r}", part)
        elif part.startswith("ppt/tags/") and part.endswith(".xml"):
            got = overrides.get(part) or defaults.get("xml")
            if got and got != CT_TAGS:
                rep.error("ct.role", f"/{part} content type is {got!r}, expected {CT_TAGS!r}", part)
        elif part.startswith("customXml/itemProps") and part.endswith(".xml"):
            got = overrides.get(part) or defaults.get("xml")
            if got and got != CT_CUSTOM_XML_PROPS:
                rep.error("ct.role", f"/{part} content type is {got!r}", part)
    return defaults, overrides


def _check_relationships(rep: Report, parts: Dict[str, bytes],
                         roots: Dict[str, etree._Element]) -> Dict[str, Dict[str, dict]]:
    rels: Dict[str, Dict[str, dict]] = {}
    for name in sorted(roots):
        if not name.endswith(".rels"):
            continue
        root = roots[name]
        source = _rels_source(name)
        if source is None:
            rep.error("rel.name", f"unusual relationship part name {name!r}", name)
            continue
        if source and source not in parts:
            rep.error("rel.source", f"relationships part {name} has no source part /{source}", name)
        if root.tag != q("pr", "Relationships"):
            rep.error("rel.root", f"root element is {root.tag!r}, expected pr:Relationships", name)
        ids: Dict[str, dict] = {}
        for rel in root:
            if not isinstance(rel.tag, str):
                continue
            if rel.tag != q("pr", "Relationship"):
                rep.error("rel.element", f"unexpected element {rel.tag!r}", name)
                continue
            rid = rel.get("Id") or ""
            rtype = rel.get("Type") or ""
            target = rel.get("Target") or ""
            mode = rel.get("TargetMode") or ""
            if not rid:
                rep.error("rel.id", "relationship without Id", name)
                continue
            if rid in ids:
                rep.error("rel.duplicate-id", f"duplicate relationship Id {rid!r}", name)
            if not rtype:
                rep.error("rel.type", f"{rid} has no Type", name)
            if not target:
                rep.error("rel.target", f"{rid} has an empty Target", name)
                continue
            if mode not in ("", "Internal", "External"):
                rep.error("rel.mode", f"{rid} has invalid TargetMode {mode!r}", name)
            resolved = ""
            if mode == "External":
                if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target):
                    rep.warn("rel.external", f"{rid} external target {target!r} has no URI scheme", name)
            else:
                resolved = _resolve(source, target)
                if resolved.startswith("../") or resolved == "..":
                    rep.error("rel.escape", f"{rid} target {target!r} escapes the package root", name)
                if resolved not in parts:
                    alt = _resolve(source, unquote(target))
                    if alt in parts:
                        resolved = alt
                    else:
                        rep.error("rel.dangling",
                                  f"{rid} ({rtype.rsplit('/', 1)[-1]}) target {target!r} resolves to missing part /{resolved}",
                                  name)
            ids[rid] = {"type": rtype, "target": target, "resolved": resolved, "mode": mode or "Internal"}
        rels[source] = ids
    return rels


def _check_references(rep: Report, parts: Dict[str, bytes], roots: Dict[str, etree._Element],
                      rels: Dict[str, Dict[str, dict]]) -> None:
    referenced: Dict[str, set] = {}
    for name, root in roots.items():
        if name.endswith(".rels"):
            continue
        src_rels = rels.get(name, {})
        used = set()
        for el in root.iter():
            if not isinstance(el.tag, str):
                continue
            for attr, val in el.attrib.items():
                if attr.startswith("{%s}" % R) and val:
                    used.add(val)
                    if val not in src_rels:
                        rep.error("rel.unresolved-ref",
                                  f"{localname(el.tag)} references {localname(attr)}={val!r} but the part has no such relationship",
                                  name)
        referenced[name] = used
    for source, ids in rels.items():
        used = referenced.get(source, set())
        for rid, info in ids.items():
            if rid in used:
                continue
            kind = info["type"].rsplit("/", 1)[-1]
            if kind in EXPLICIT_REL_KINDS:
                rep.error("rel.orphan",
                          f"relationship {rid} ({kind} -> {info['target']}) is not referenced from the source XML",
                          source or "_rels/.rels")
            elif kind not in IMPLICIT_REL_KINDS:
                rep.warn("rel.unused",
                         f"relationship {rid} ({kind} -> {info['target']}) is not referenced from the source XML",
                         source or "_rels/.rels")
    targets = set()
    for ids in rels.values():
        for info in ids.values():
            if info["mode"] != "External" and info["resolved"]:
                targets.add(info["resolved"])
    for name in sorted(parts):
        if name == "[Content_Types].xml" or name.endswith(".rels"):
            continue
        if name not in targets and name not in {"word/document.xml", "ppt/presentation.xml"}:
            rep.warn("part.orphan", f"part /{name} is not the target of any relationship", name)


# ---------------------------------------------------------------------------
# Image checks
# ---------------------------------------------------------------------------

def _png_info(data: bytes) -> Tuple[int, int, str]:
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("missing PNG signature")
    pos = 8
    width = height = 0
    colour = "?"
    seen_ihdr = seen_iend = False
    while pos + 8 <= len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        ctype = data[pos + 4:pos + 8]
        start = pos + 8
        end = start + length
        if end + 4 > len(data):
            raise ValueError(f"truncated chunk {ctype!r}")
        payload = data[start:end]
        (crc,) = struct.unpack(">I", data[end:end + 4])
        if zlib.crc32(ctype + payload) & 0xFFFFFFFF != crc:
            raise ValueError(f"bad CRC in chunk {ctype!r}")
        if ctype == b"IHDR":
            if length != 13:
                raise ValueError("IHDR length is not 13")
            width, height, bit_depth, colour_type = struct.unpack(">IIBB", payload[:10])
            colour = f"{colour_type}/{bit_depth}"
            seen_ihdr = True
        elif ctype == b"IEND":
            seen_iend = True
            break
        pos = end + 4
    if not seen_ihdr:
        raise ValueError("missing IHDR")
    if not seen_iend:
        raise ValueError("missing IEND")
    if width <= 0 or height <= 0:
        raise ValueError("non-positive PNG dimensions")
    return width, height, colour


def _svg_info(data: bytes) -> Tuple[float, float, int]:
    try:
        root = parse_xml(data, allow_doctype=True)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"not well-formed XML: {exc}") from exc
    if root.tag != "{http://www.w3.org/2000/svg}svg":
        raise ValueError(f"root element is {root.tag!r}, expected svg")
    vb = root.get("viewBox") or ""
    nums = re.split(r"[\s,]+", vb.strip()) if vb.strip() else []
    if len(nums) != 4:
        raise ValueError("missing or malformed viewBox")
    try:
        x, y, w, h = [float(n) for n in nums]
    except ValueError as exc:
        raise ValueError("viewBox is not numeric") from exc
    if w <= 0 or h <= 0:
        raise ValueError("non-positive viewBox")
    children = [c for c in root if isinstance(c.tag, str)]
    if not children:
        raise ValueError("empty SVG (no drawing elements)")
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        ln = localname(el.tag)
        if ln in ("script", "foreignObject", "iframe", "object", "embed"):
            raise ValueError(f"active content element <{ln}> in SVG")
        for k, v in el.attrib.items():
            if localname(k) in ("href", "src") and v and not v.startswith("#") and not v.startswith("data:"):
                raise ValueError(f"external reference {v!r} in SVG")
    return w, h, len(children)


def _check_image(rep: Report, part: str, data: bytes, cache: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    if part in cache:
        return cache[part]
    ext = part.rsplit(".", 1)[-1].lower() if "." in part else ""
    dims: Optional[Tuple[float, float]] = None
    try:
        if ext == "png" or data.startswith(b"\x89PNG"):
            w, h, colour = _png_info(data)
            dims = (float(w), float(h))
            if w <= 2 and h <= 2:
                rep.warn("img.placeholder", f"PNG is {w}x{h} (placeholder-sized)", part)
        elif ext == "svg" or data.lstrip().startswith(b"<svg"):
            w, h, n = _svg_info(data)
            dims = (w, h)
        elif ext in ("wmf", "emf"):
            if any(m in data for m in DSMT_MARKERS):
                rep.error("mtef.wmf", "WMF/EMF picture carries MTEF markers of another equation editor", part)
            else:
                rep.warn("img.vector-legacy", "WMF/EMF picture cannot be dimension-checked by this tool", part)
        else:
            rep.warn("img.unknown", f"unrecognised image part type .{ext}", part)
    except Exception as exc:  # noqa: BLE001
        rep.error("img.invalid", f"invalid image: {exc}", part)
    cache[part] = dims
    return dims


def _png_text_chunks(data: bytes) -> Dict[str, str]:
    """Read tEXt/iTXt keyword/text chunks from a PNG (uncompressed or zlib)."""
    out: Dict[str, str] = {}
    pos = 8
    while pos + 8 <= len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        ctype = data[pos + 4:pos + 8]
        start = pos + 8
        end = start + length
        if end + 4 > len(data):
            break
        payload = data[start:end]
        if ctype == b"tEXt":
            key, sep, val = payload.partition(b"\0")
            if sep:
                out[key.decode("latin-1", "replace")] = val.decode("latin-1", "replace")
        elif ctype == b"iTXt":
            key, sep, rest = payload.partition(b"\0")
            if sep and len(rest) >= 2:
                comp_flag = rest[0]
                rest = rest[2:]
                _lang, _sep1, rest = rest.partition(b"\0")
                _trans, _sep2, text = rest.partition(b"\0")
                if comp_flag == 1:
                    try:
                        text = zlib.decompress(text)
                    except Exception:  # noqa: BLE001
                        text = b""
                out[key.decode("latin-1", "replace")] = text.decode("utf-8", "replace")
        pos = end + 4
    return out


def _validate_picture_payload(payload: Any) -> dict:
    """Check the fields an equation payload must carry."""
    if not isinstance(payload, dict):
        raise ValueError("payload is not a JSON object")
    if payload.get("schema") != "formularly.equation.picture/1":
        raise ValueError(f"unexpected payload schema {payload.get('schema')!r}")
    if payload.get("version") != 1:
        raise ValueError(f"unexpected payload version {payload.get('version')!r}")
    for key in ("id", "rev", "kind"):
        if key not in payload:
            raise ValueError(f"payload lacks {key!r}")
    if not payload.get("id"):
        raise ValueError("payload id is empty")
    sha = payload.get("sha256") or ""
    if sha and not HEX64_RE.match(str(sha)):
        raise ValueError("payload sha256 is not 64 hex characters")
    render = payload.get("render")
    if render is not None and not isinstance(render, dict):
        raise ValueError("payload render is not an object")
    return payload


def _picture_payload(part: str, data: bytes) -> Optional[dict]:
    """Return the Formularly equation payload embedded in a picture, if any."""
    ext = part.rsplit(".", 1)[-1].lower() if "." in part else ""
    payload: Any = None
    if ext == "png" or data.startswith(b"\x89PNG\r\n\x1a\n"):
        text = _png_text_chunks(data)
        raw = text.get("formularly.equation")
        if raw:
            payload = json.loads(raw)
    elif ext == "svg" or data.lstrip().startswith(b"<svg"):
        try:
            root = parse_xml(data, allow_doctype=True)
        except Exception:  # noqa: BLE001
            return None
        ns = "{http://www.w3.org/2000/svg}"
        for meta in root.iter(ns + "metadata"):
            text = (meta.text or "").strip()
            if meta.get("id") == "formularly-equation" or "formularly.equation.picture" in text:
                if text.startswith("{"):
                    payload = json.loads(text)
                    break
    if payload is None:
        return None
    return _validate_picture_payload(payload)


def _scan_package_payloads(rep: Report, parts: Dict[str, bytes]) -> Dict[str, dict]:
    """Find equation payloads embedded in PNG/SVG parts; keyed by equation id."""
    found: Dict[str, dict] = {}
    cache: Dict[str, Optional[dict]] = {}
    for part, data in sorted(parts.items()):
        low = part.lower()
        if not (low.endswith(".png") or low.endswith(".svg")):
            continue
        try:
            payload = _picture_payload(part, data)
        except Exception as exc:  # noqa: BLE001
            rep.error("own.picture-payload", f"malformed equation payload: {exc}", part)
            cache[part] = None
            continue
        cache[part] = payload
        if payload is None:
            continue
        eid = str(payload["id"])
        entry = found.setdefault(eid, {"payload": payload, "parts": []})
        entry["parts"].append(part)
    rep.internal["payload_cache"] = cache
    rep.stats["payload_pictures"] = sum(len(v["parts"]) for v in found.values())
    return found


# ---------------------------------------------------------------------------
# OMML checks
# ---------------------------------------------------------------------------

def _check_omml(rep: Report, unit: etree._Element, part: str, *, pptx: bool = False) -> int:
    """Validate one m:oMath/m:oMathPara tree; return node count."""
    count = 0
    for el in unit.iter():
        if not isinstance(el.tag, str):
            continue
        ns = namespace(el.tag)
        ln = localname(el.tag)
        if ns != M:
            if pptx and ns == W and ln in ("rPr", "r", "t", "pPr"):
                rep.error("omml.pptx-w-rpr", f"PowerPoint math contains <w:{ln}>", part)
            continue
        count += 1
        if ln == "oMath":
            parent = el.getparent()
            if parent is not None and isinstance(parent.tag, str) and parent.tag == q("m", "oMath"):
                rep.error("omml.nested", "m:oMath is nested inside m:oMath", part)
            inner = [c for c in el if isinstance(c.tag, str)]
            if not inner:
                rep.error("omml.empty", "m:oMath is empty", part)
            if any(c.tag == q("m", "oMathPara") for c in inner):
                rep.error("omml.nested", "m:oMathPara is nested inside m:oMath", part)
            for c in inner:
                if namespace(c.tag) != M:
                    if namespace(c.tag) in (W, A) and localname(c.tag) in ("rPr", "r", "t"):
                        continue
                    if localname(c.tag) in ("bookmarkStart", "bookmarkEnd", "proofErr"):
                        continue
                    rep.warn("omml.foreign-child", f"non-math child <{localname(c.tag)}> inside m:oMath", part)
        elif ln == "oMathPara":
            maths = el.findall(q("m", "oMath"))
            if not maths:
                rep.error("omml.oMathPara", "m:oMathPara contains no m:oMath", part)
            elif len(maths) > 1:
                rep.warn("omml.oMathPara", f"m:oMathPara contains {len(maths)} m:oMath children", part)
        slots = OMATH_SLOTS.get(ln)
        if slots:
            for slot in slots:
                found = el.findall(q("m", slot))
                if not found:
                    rep.error("omml.slot", f"m:{ln} is missing required slot m:{slot}", part)
                elif len(found) > 1 and ln not in ("d", "eqArr", "m", "mr"):
                    rep.warn("omml.slot", f"m:{ln} has {len(found)} m:{slot} children", part)
        if ln == "m" and not el.findall(q("m", "mr")):
            rep.error("omml.slot", "m:m matrix has no m:mr rows", part)
        if ln == "r":
            ts = el.findall(q("m", "t"))
            if not ts:
                rep.error("omml.run", "m:r has no m:t text", part)
            for t in ts:
                text = t.text or ""
                if text != text.strip() and t.get("{%s}space" % XML) != "preserve":
                    rep.warn("omml.space", f"m:t {text!r} has edge whitespace without xml:space='preserve'", part)
            if pptx:
                if el.find(q("w", "rPr")) is not None:
                    rep.error("omml.pptx-w-rpr", "PowerPoint math run contains w:rPr; use a:rPr", part)
                if el.find(q("a", "rPr")) is None:
                    rep.warn("omml.pptx-arpr", "PowerPoint math run lacks a:rPr", part)
    return count


# ---------------------------------------------------------------------------
# Shared: MCE wrappers
# ---------------------------------------------------------------------------

def _check_ignorable(rep: Report, root: etree._Element, part: str) -> None:
    ign = root.get(q("mc", "Ignorable"))
    if not ign:
        return
    nsmap = root.nsmap or {}
    for token in ign.split():
        if token == "mc":
            rep.error("mce.ignorable", "mc:Ignorable lists the Markup Compatibility namespace prefix 'mc'", part)
        elif token not in nsmap:
            rep.error("mce.ignorable", f"mc:Ignorable prefix {token!r} is not declared in scope", part)


def _check_alternate_content(rep: Report, root: etree._Element, part: str) -> int:
    count = 0
    for ac in root.iter(q("mc", "AlternateContent")):
        count += 1
        choices = ac.findall(q("mc", "Choice"))
        fallbacks = ac.findall(q("mc", "Fallback"))
        if len(choices) != 1 or len(fallbacks) != 1:
            rep.error("mce.structure",
                      f"mc:AlternateContent has {len(choices)} Choice and {len(fallbacks)} Fallback children",
                      part)
            continue
        req = choices[0].get("Requires") or ""
        nsmap = choices[0].nsmap or {}
        for prefix in req.split():
            if prefix not in nsmap:
                rep.error("mce.requires", f"mc:Choice Requires={prefix!r} is not declared in scope", part)
            elif prefix in PREFIX_URIS and nsmap.get(prefix) != PREFIX_URIS[prefix]:
                rep.error("mce.requires", f"mc:Choice prefix {prefix!r} is bound to {nsmap.get(prefix)!r}", part)
        fb = fallbacks[0]
        if not [c for c in fb if isinstance(c.tag, str)] and not (fb.text or "").strip():
            rep.error("mce.fallback-empty", "mc:Fallback is empty", part)
    return count


# ---------------------------------------------------------------------------
# Docx-specific checks
# ---------------------------------------------------------------------------

def _docx_compat(rep: Report, roots: Dict[str, etree._Element]) -> None:
    settings = roots.get("word/settings.xml")
    if settings is None:
        rep.warn("docx.settings", "word/settings.xml is missing")
        return
    val = None
    for cs in settings.iter(q("w", "compatSetting")):
        if (cs.get(q("w", "name")) or "").lower() == "compatibilitymode":
            val = cs.get(q("w", "val"))
    rep.stats["compatibility_mode"] = val
    if val != "15":
        rep.error("docx.compat-mode",
                  f"compatibilityMode is {val!r}; Word opens the document in Compatibility Mode (expected 15)",
                  "word/settings.xml")


def _check_fields_and_bookmarks(rep: Report, root: etree._Element, part: str) -> List[str]:
    depth = 0
    seq_instrs: List[str] = []
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if el.tag == q("w", "fldChar"):
            kind = el.get(q("w", "fldCharType"))
            if kind == "begin":
                depth += 1
            elif kind == "separate":
                if depth <= 0:
                    rep.error("docx.field", "fldChar separate without a matching begin", part)
            elif kind == "end":
                depth -= 1
                if depth < 0:
                    rep.error("docx.field", "fldChar end without a matching begin", part)
                    depth = 0
        elif el.tag == q("w", "instrText"):
            text = el.text or ""
            if "SEQ" in text:
                seq_instrs.append(text)
        elif el.tag == q("w", "fldSimple"):
            instr = el.get(q("w", "instr")) or ""
            if "SEQ" in instr:
                seq_instrs.append(instr)
    if depth != 0:
        rep.error("docx.field", f"unbalanced field characters (final depth {depth})", part)
    starts: Dict[str, str] = {}
    names: set = set()
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if el.tag == q("w", "bookmarkStart"):
            bid = el.get(q("w", "id"))
            bname = el.get(q("w", "name")) or ""
            if bid is None:
                rep.error("docx.bookmark", "bookmarkStart without w:id", part)
            elif bid in starts:
                rep.error("docx.bookmark", f"duplicate bookmark id {bid!r}", part)
            else:
                starts[bid] = bname
            if bname:
                if bname in names:
                    rep.error("docx.bookmark", f"duplicate bookmark name {bname!r}", part)
                names.add(bname)
        elif el.tag == q("w", "bookmarkEnd"):
            bid = el.get(q("w", "id"))
            if bid not in starts:
                rep.error("docx.bookmark", f"bookmarkEnd without matching start (id {bid!r})", part)
            else:
                starts.pop(bid, None)
    for bid, bname in starts.items():
        rep.error("docx.bookmark", f"bookmarkStart {bname!r} (id {bid}) is never closed", part)
    return seq_instrs


def _tab_stops(p: etree._Element) -> List[Tuple[str, int]]:
    ppr = p.find(q("w", "pPr"))
    if ppr is None:
        return []
    tabs = ppr.find(q("w", "tabs"))
    if tabs is None:
        return []
    out = []
    for tab in tabs.findall(q("w", "tab")):
        try:
            pos = int(tab.get(q("w", "pos")) or "0")
        except ValueError:
            pos = 0
        out.append((tab.get(q("w", "val")) or "", pos))
    return out


def _docx_equation_tags(rep: Report, roots: Dict[str, etree._Element]) -> Dict[str, List[dict]]:
    anchors: Dict[str, List[dict]] = {}
    schemes: Dict[str, str] = {}
    for part, root in roots.items():
        if not (part.startswith("word/") and part.endswith(".xml")):
            continue
        if part.endswith(".rels") or part in ("word/settings.xml", "word/styles.xml",
                                              "word/stylesWithEffects.xml", "word/theme/theme1.xml",
                                              "word/fontTable.xml", "word/webSettings.xml",
                                              "word/numbering.xml"):
            continue
        for sdt in root.iter(q("w", "sdt")):
            pr = sdt.find(q("w", "sdtPr"))
            content = sdt.find(q("w", "sdtContent"))
            if pr is None or content is None:
                rep.error("docx.sdt", "w:sdt lacks sdtPr or sdtContent", part)
                continue
            tag_el = pr.find(q("w", "tag"))
            tag = (tag_el.get(q("w", "val")) if tag_el is not None else "") or ""
            has_math = content.find(".//" + q("m", "oMath")) is not None
            has_pic = content.find(".//" + q("a", "blip")) is not None
            if not tag and not (has_math or has_pic):
                continue
            m = TAG_RE.match(tag)
            if not m:
                if tag and ("eq" in tag.lower() or has_math or has_pic):
                    rep.warn("docx.tag-unknown", f"equation content control has unrecognised tag {tag!r}", part)
                continue
            scheme, eid = m.group("scheme"), m.group("id")
            schemes[scheme] = eid
            lock = pr.find(q("w", "lock"))
            if lock is not None and (lock.get(q("w", "val")) or "") in ("sdtLocked", "contentLocked"):
                rep.warn("docx.sdt-lock", f"equation content control {eid} is locked ({lock.get(q('w', 'val'))})", part)
            anchors.setdefault(eid, []).append({
                "part": part, "scheme": scheme, "tag": tag, "has_math": has_math,
                "has_picture": has_pic, "xpath": sdt.getroottree().getpath(sdt),
                "lock": (lock.get(q("w", "val")) if lock is not None else None),
            })
    if "meq" in schemes and "eqe:v1" in schemes:
        rep.error("docx.tag-mixed", "document mixes meq: and eqe:v1: equation tags")
    elif "eqe" in schemes and "eqe:v1" in schemes:
        rep.error("docx.tag-mixed", "document mixes eqe: and eqe:v1: equation tags")
    rep.stats["tag_schemes"] = sorted(schemes)
    return anchors


def _docx_story_parts(roots: Dict[str, etree._Element]) -> List[Tuple[str, etree._Element]]:
    out = []
    for part, root in roots.items():
        if not part.endswith(".xml") or part.endswith(".rels"):
            continue
        if localname(root.tag) in ("document", "hdr", "ftr", "footnotes", "endnotes", "comments"):
            if namespace(root.tag) == W:
                out.append((part, root))
    return out


def _docx_drawings(rep: Report, roots: Dict[str, etree._Element], rels: Dict[str, Dict[str, dict]],
                   parts: Dict[str, bytes], image_cache: Dict[str, Any]) -> int:
    total = 0
    for part, root in _docx_story_parts(roots):
        ids: Dict[str, int] = {}
        for drawing in root.iter(q("w", "drawing")):
            total += 1
            inline = drawing.find(q("wp", "inline"))
            anchor = drawing.find(q("wp", "anchor"))
            holder = inline if inline is not None else anchor
            if holder is None:
                rep.error("docx.drawing", "w:drawing has neither wp:inline nor wp:anchor", part)
                continue
            docpr = holder.find(q("wp", "docPr"))
            if docpr is None:
                rep.error("docx.drawing", "drawing lacks wp:docPr", part)
            else:
                did = docpr.get("id") or ""
                if not did.isdigit() or int(did) <= 0:
                    rep.error("docx.docpr-id", f"wp:docPr id {did!r} is not a positive integer", part)
                elif did in ids:
                    rep.error("docx.docpr-duplicate", f"duplicate wp:docPr id {did}", part)
                else:
                    ids[did] = 1
                descr = (docpr.get("descr") or "")
                if not descr.strip():
                    rep.error("docx.alt-text", f"wp:docPr {did} has no descr alt text", part)
                elif len(descr) > 255:
                    rep.warn("docx.alt-text", "wp:docPr descr exceeds 255 characters", part)
            ext = holder.find(q("wp", "extent"))
            cx = cy = 0
            if ext is None:
                rep.error("docx.extent", "drawing lacks wp:extent", part)
            else:
                try:
                    cx, cy = int(ext.get("cx") or "0"), int(ext.get("cy") or "0")
                    if cx <= 0 or cy <= 0:
                        rep.error("docx.extent", f"non-positive drawing extent {cx}x{cy}", part)
                except ValueError:
                    rep.error("docx.extent", f"drawing extent is not integral: {ext.get('cx')}x{ext.get('cy')}", part)
            blips = list(drawing.iter(q("a", "blip")))
            if not blips:
                rep.error("docx.drawing", "drawing contains no a:blip picture", part)
                continue
            png_rid = blips[0].get(q("r", "embed")) or ""
            src_rels = rels.get(part, {})
            for blip in blips:
                rid = blip.get(q("r", "embed")) or ""
                if rid and rid not in src_rels:
                    rep.error("docx.blip", f"a:blip r:embed {rid!r} is not in the part relationships", part)
            svg_rid = None
            for sb in drawing.iter(q("asvg", "svgBlip")):
                svg_rid = sb.get(q("r", "embed")) or ""
                if svg_rid and svg_rid not in src_rels:
                    rep.error("docx.svg-blip", f"asvg:svgBlip r:embed {svg_rid!r} is not in the part relationships", part)
            png_part = src_rels.get(png_rid, {}).get("resolved", "")
            if png_part and png_part in parts:
                dims = _check_image(rep, png_part, parts[png_part], image_cache)
                if dims and cx > 0 and cy > 0:
                    iw, ih = dims
                    if abs((iw / ih) - (cx / cy)) > 0.05 * (cx / cy):
                        rep.warn("img.aspect",
                                 f"drawing extent aspect {cx / cy:.3f} differs from image aspect {iw / ih:.3f}",
                                 png_part)
            if svg_rid:
                svg_part = src_rels.get(svg_rid, {}).get("resolved", "")
                if svg_part and svg_part in parts:
                    _check_image(rep, svg_part, parts[svg_part], image_cache)
        for r in root.iter(q("w", "r")):
            rpr = r.find(q("w", "rPr"))
            if rpr is None:
                continue
            pos = rpr.find(q("w", "position"))
            if pos is not None:
                try:
                    int(pos.get(q("w", "val")) or "")
                except ValueError:
                    rep.error("docx.position", f"w:position value {pos.get(q('w', 'val'))!r} is not an integer", part)
    return total


def _docx_paragraph_checks(rep: Report, roots: Dict[str, etree._Element]) -> None:
    for part, root in _docx_story_parts(roots):
        _check_fields_and_bookmarks(rep, root, part)
        for p in root.iter(q("w", "p")):
            maths = p.findall(q("m", "oMath"))
            paras = p.findall(q("m", "oMathPara"))
            tabs = p.findall(".//" + q("w", "tab"))
            stops = _tab_stops(p)
            inside_anchor = False
            parent = p.getparent()
            while parent is not None:
                if parent.tag == q("w", "sdt"):
                    inside_anchor = True
                    break
                parent = parent.getparent()
            if maths and not paras and inside_anchor:
                has_number = any("SEQ" in (t.text or "") for t in p.iter(q("w", "instrText")))
                if has_number or tabs:
                    rep.warn("docx.inline-display",
                             "display equation is stored as inline m:oMath (no m:oMathPara); "
                             "fraction/limit sizing and centring are lost", part)
            if stops:
                positions = [pos for _, pos in stops]
                if positions != sorted(positions):
                    rep.error("docx.tabs", f"tab stops are not in ascending order: {positions}", part)
                sect = root.find(".//" + q("w", "sectPr"))
                width = 12240
                left = right = 1440
                if sect is not None:
                    pg = sect.find(q("w", "pgSz"))
                    mar = sect.find(q("w", "pgMar"))
                    if pg is not None and (pg.get(q("w", "w")) or "").isdigit():
                        width = int(pg.get(q("w", "w")))
                    if mar is not None:
                        if (mar.get(q("w", "left")) or "").lstrip("-").isdigit():
                            left = int(mar.get(q("w", "left")))
                        if (mar.get(q("w", "right")) or "").lstrip("-").isdigit():
                            right = int(mar.get(q("w", "right")))
                content = width - left - right
                for val, pos in stops:
                    if pos <= 0 or pos > content:
                        rep.warn("docx.tabs", f"{val} tab stop at {pos} lies outside the {content}-twip text column", part)


def _docx_numbering_check(rep: Report, roots: Dict[str, etree._Element]) -> None:
    doc = roots.get("word/document.xml")
    if doc is None:
        return
    numbered = []
    for p in doc.iter(q("w", "p")):
        instr = "".join((t.text or "") for t in p.iter(q("w", "instrText")))
        simple = " ".join((f.get(q("w", "instr")) or "") for f in p.iter(q("w", "fldSimple")))
        text = instr + " " + simple
        if "SEQ" not in text:
            continue
        bms = [b.get(q("w", "name")) or "" for b in p.iter(q("w", "bookmarkStart"))]
        cached = [t.text or "" for t in p.iter(q("w", "t"))]
        numbered.append({"bookmarks": bms, "cached": cached, "instr": text.strip()})
    rep.stats["numbered_equations"] = len(numbered)
    values = []
    for entry in numbered:
        for piece in entry["cached"]:
            if piece.strip().isdigit():
                values.append(int(piece.strip()))
                break
    if values:
        rep.stats["numbered_values"] = values
        if values != list(range(1, len(values) + 1)):
            rep.warn("docx.numbering", f"cached equation numbers are not sequential: {values}")
    for p in doc.iter(q("w", "p")):
        instr = "".join((t.text or "") for t in p.iter(q("w", "instrText")))
        if "SEQ" not in instr:
            continue
        bms = [b.get(q("w", "name")) or "" for b in p.iter(q("w", "bookmarkStart"))]
        if not any(b.startswith(("meqnum_", "eqnum_", "eqe_")) for b in bms):
            rep.warn("docx.numbering", "numbered equation paragraph has no number bookmark")


def _check_docx(rep: Report, parts: Dict[str, bytes], roots: Dict[str, etree._Element],
                rels: Dict[str, Dict[str, dict]], image_cache: Dict[str, Any],
                *, allow_mtef: bool) -> None:
    main = None
    for info in rels.get("", {}).values():
        if info["type"] == REL_OFFICE_DOCUMENT and info["mode"] != "External":
            main = info["resolved"]
            break
    if main is None:
        main = "word/document.xml"
    rep.stats["main_part"] = main
    root = roots.get(main)
    if root is None:
        rep.error("docx.main", f"main document part /{main} is missing or not well-formed", main)
        return
    if root.tag != q("w", "document"):
        rep.error("docx.root", f"main document root is {root.tag!r}, expected w:document", main)
    body = root.find(q("w", "body"))
    if body is None:
        rep.error("docx.body", "w:document has no w:body", main)
        return
    children = [c for c in body if isinstance(c.tag, str)]
    if not children or children[-1].tag != q("w", "sectPr"):
        rep.error("docx.sectPr", "w:body does not end with w:sectPr", main)
    _docx_compat(rep, roots)
    _check_alternate_content(rep, root, main)
    _check_ignorable(rep, root, main)
    for part, r in _docx_story_parts(roots):
        if part != main:
            _check_ignorable(rep, r, part)
    anchors = _docx_equation_tags(rep, roots)
    rep.internal["anchors"] = anchors
    rep.stats["equation_anchors"] = sum(len(v) for v in anchors.values())
    _docx_paragraph_checks(rep, roots)
    _docx_numbering_check(rep, roots)
    rep.stats["drawings"] = _docx_drawings(rep, roots, rels, parts, image_cache)
    nodes = 0
    for part, r in _docx_story_parts(roots):
        for unit in list(r.iter(q("m", "oMathPara"))) + list(r.iter(q("m", "oMath"))):
            if unit.tag == q("m", "oMath") and unit.getparent() is not None \
                    and isinstance(unit.getparent().tag, str) and unit.getparent().tag == q("m", "oMathPara"):
                continue
            nodes += _check_omml(rep, unit, part, pptx=False)
    rep.stats["omml_nodes"] = nodes
    rep.stats["oMath_count"] = sum(len(list(r.iter(q("m", "oMath")))) for _, r in _docx_story_parts(roots))
    rep.stats["oMathPara_count"] = sum(len(list(r.iter(q("m", "oMathPara")))) for _, r in _docx_story_parts(roots))
    _mtef_scan_package(rep, parts, roots, allow_mtef=allow_mtef)


# ---------------------------------------------------------------------------
# Pptx-specific checks
# ---------------------------------------------------------------------------

def _slide_parts(rep: Report, parts: Dict[str, bytes], roots: Dict[str, etree._Element],
                 rels: Dict[str, Dict[str, dict]]) -> Tuple[str, List[str]]:
    main = None
    for info in rels.get("", {}).values():
        if info["type"] == REL_OFFICE_DOCUMENT and info["mode"] != "External":
            main = info["resolved"]
            break
    if main is None:
        main = "ppt/presentation.xml"
    root = roots.get(main)
    if root is None:
        rep.error("pptx.main", f"presentation part /{main} is missing or not well-formed", main)
        return main, []
    if root.tag != q("p", "presentation"):
        rep.error("pptx.root", f"presentation root is {root.tag!r}, expected p:presentation", main)
    lst = root.find(q("p", "sldIdLst"))
    order: List[str] = []
    seen_ids = set()
    if lst is None:
        rep.warn("pptx.slides", "presentation has no p:sldIdLst", main)
    else:
        pres_rels = rels.get(main, {})
        for sld in lst.findall(q("p", "sldId")):
            sid = sld.get("id") or ""
            if sid in seen_ids:
                rep.error("pptx.slide-id", f"duplicate slide id {sid!r}", main)
            seen_ids.add(sid)
            rid = sld.get(q("r", "id")) or ""
            if rid not in pres_rels:
                rep.error("pptx.slide-rel", f"slide id {sid} references missing relationship {rid!r}", main)
                continue
            target = pres_rels[rid]["resolved"]
            if target not in parts:
                rep.error("pptx.slide-missing", f"slide part /{target} does not exist", main)
                continue
            order.append(target)
    all_slides = sorted(n for n in parts if re.match(r"^ppt/slides/slide\d+\.xml$", n))
    for slide in all_slides:
        if slide not in order:
            rep.warn("pptx.slide-orphan", f"slide part /{slide} is not listed in p:sldIdLst", slide)
    rep.stats["slide_count"] = len(order)
    sz = root.find(q("p", "sldSz"))
    if sz is not None:
        try:
            if int(sz.get("cx") or "0") <= 0 or int(sz.get("cy") or "0") <= 0:
                rep.error("pptx.slide-size", "p:sldSz has non-positive dimensions", main)
        except ValueError:
            rep.error("pptx.slide-size", "p:sldSz dimensions are not integers", main)
    return main, order


def _pptx_math_wrapper_check(rep: Report, slide_root: etree._Element, part: str) -> Tuple[int, int]:
    math = 0
    a14m = 0
    for om in slide_root.iter(q("m", "oMath")):
        anc = om.getparent()
        inside = False
        while anc is not None:
            if anc.tag == q("a14", "m"):
                inside = True
                break
            anc = anc.getparent()
        if not inside:
            rep.error("pptx.math-outside-a14", "m:oMath appears outside a14:m on a slide", part)
    for el in slide_root.iter(q("a14", "m")):
        a14m += 1
        maths = list(el.iter(q("m", "oMath")))
        paras = list(el.iter(q("m", "oMathPara")))
        if not maths:
            rep.error("pptx.a14m", "a14:m contains no m:oMath", part)
        if len(paras) > 1:
            rep.warn("pptx.a14m", f"a14:m contains {len(paras)} m:oMathPara elements", part)
        for para in paras:
            if para.getparent() is not el:
                rep.warn("pptx.a14m", "m:oMathPara is not a direct child of a14:m", part)
        math += len(maths)
        for mr in el.iter(q("m", "r")):
            if mr.find(q("w", "rPr")) is not None:
                rep.error("pptx.math-run", "PowerPoint math run contains w:rPr; expected a:rPr", part)
    for para in slide_root.iter(q("m", "oMathPara")):
        anc = para.getparent()
        ok = False
        while anc is not None:
            if anc.tag == q("a14", "m"):
                ok = True
                break
            anc = anc.getparent()
        if not ok:
            rep.error("pptx.math-outside-a14", "m:oMathPara appears outside a14:m on a slide", part)
    for ac in slide_root.iter(q("mc", "AlternateContent")):
        choices = ac.findall(q("mc", "Choice"))
        fallbacks = ac.findall(q("mc", "Fallback"))
        if len(choices) == 1 and len(fallbacks) == 1:
            ch = choices[0]
            fb = fallbacks[0]
            has_math = ch.find(".//" + q("a14", "m")) is not None
            has_pic_fb = fb.find(".//" + q("a", "blip")) is not None
            if has_math:
                req = (ch.get("Requires") or "").split()
                if "a14" not in req:
                    rep.warn("pptx.mce-math", f"math Choice Requires={ch.get('Requires')!r} does not list a14", part)
                if not has_pic_fb and fb.find(".//" + q("a", "t")) is None:
                    rep.error("pptx.mce-fallback", "math AlternateContent fallback has neither picture nor text", part)
                if not has_pic_fb:
                    rep.warn("pptx.mce-text-fallback",
                             "math AlternateContent fallback is text only; no picture fallback in the slide", part)
    return math, a14m


def _pptx_slide_checks(rep: Report, parts: Dict[str, bytes], roots: Dict[str, etree._Element],
                       rels: Dict[str, Dict[str, dict]], slide: str,
                       image_cache: Dict[str, Any]) -> Tuple[int, int, int]:
    root = roots.get(slide)
    if root is None:
        rep.error("pptx.slide", f"slide /{slide} is missing or not well-formed", slide)
        return 0, 0, 0
    if root.tag != q("p", "sld"):
        rep.error("pptx.slide-root", f"slide root is {root.tag!r}, expected p:sld", slide)
    tree = root.find(".//" + q("p", "cSld") + "/" + q("p", "spTree"))
    if tree is None:
        tree = root.find(".//" + q("p", "spTree"))
    if tree is None:
        rep.error("pptx.spTree", "slide has no p:spTree", slide)
        return 0, 0, 0

    def in_fallback(el: etree._Element) -> bool:
        p = el.getparent()
        while p is not None:
            if p.tag == q("mc", "Fallback"):
                return True
            p = p.getparent()
        return False

    ids: Dict[str, str] = {}
    shapes = 0
    for el in tree.iter():
        if not isinstance(el.tag, str):
            continue
        if el.tag == q("p", "cNvPr"):
            if in_fallback(el):
                continue
            sid = el.get("id") or ""
            name = el.get("name") or ""
            if not sid.isdigit() or int(sid) <= 0:
                rep.error("pptx.shape-id", f"p:cNvPr id {sid!r} is not a positive integer", slide)
            elif sid in ids:
                rep.error("pptx.shape-id", f"duplicate shape id {sid} ({name!r} and {ids[sid]!r})", slide)
            else:
                ids[sid] = name
            if not name and el.getparent() is not None and el.getparent().tag != q("p", "nvGrpSpPr"):
                rep.warn("pptx.shape-name", f"shape id {sid} has an empty name", slide)
        if el.tag in (q("p", "sp"), q("p", "pic"), q("p", "graphicFrame"), q("p", "cxnSp"), q("p", "grpSp")):
            if not in_fallback(el):
                shapes += 1
    rep.stats["shapes"] = rep.stats.get("shapes", 0) + shapes
    for pic in tree.iter(q("p", "pic")):
        blips = list(pic.iter(q("a", "blip")))
        if not blips:
            rep.error("pptx.pic", "p:pic has no a:blip", slide)
            continue
        rid = blips[0].get(q("r", "embed")) or ""
        src_rels = rels.get(slide, {})
        if rid and rid not in src_rels:
            rep.error("pptx.blip", f"a:blip r:embed {rid!r} is not in slide relationships", slide)
        svg_rid = None
        for sb in pic.iter(q("asvg", "svgBlip")):
            svg_rid = sb.get(q("r", "embed")) or ""
            if svg_rid and svg_rid not in src_rels:
                rep.error("pptx.svg-blip", f"asvg:svgBlip r:embed {svg_rid!r} is not in slide relationships", slide)
        xfrm = pic.find("./" + q("p", "spPr") + "/" + q("a", "xfrm"))
        if xfrm is None:
            xfrm = pic.find("./" + q("p", "spPr") + "/" + q("a", "xfrm"))
        ext = xfrm.find(q("a", "ext")) if xfrm is not None else None
        cx = cy = 0
        if ext is not None:
            try:
                cx, cy = int(ext.get("cx") or "0"), int(ext.get("cy") or "0")
                if cx <= 0 or cy <= 0:
                    rep.error("pptx.extent", f"picture extent {cx}x{cy} is non-positive", slide)
            except ValueError:
                rep.error("pptx.extent", "picture extent is not integral", slide)
        target = src_rels.get(rid, {}).get("resolved", "")
        if target and target in parts:
            dims = _check_image(rep, target, parts[target], image_cache)
            if dims and cx > 0 and cy > 0:
                iw, ih = dims
                if abs((iw / ih) - (cx / cy)) > 0.05 * (cx / cy):
                    rep.warn("img.aspect",
                             f"picture extent aspect {cx / cy:.3f} differs from image aspect {iw / ih:.3f}", target)
        if svg_rid:
            svg_target = src_rels.get(svg_rid, {}).get("resolved", "")
            if svg_target and svg_target in parts:
                _check_image(rep, svg_target, parts[svg_target], image_cache)
    tags_parts_used = 0
    src_rels = rels.get(slide, {})
    for tags_ref in root.iter(q("p", "tags")):
        rid = tags_ref.get(q("r", "id")) or ""
        if rid not in src_rels:
            rep.error("pptx.tags", f"p:tags r:id={rid!r} is not in slide relationships", slide)
            continue
        tpart = src_rels[rid]["resolved"]
        troot = roots.get(tpart)
        if troot is None or troot.tag != q("p", "tagLst"):
            rep.error("pptx.tags", f"relationship {rid} does not point at a p:tagLst part", slide)
            continue
        tags_parts_used += 1
        names = [t.get("name") or "" for t in troot.findall(q("p", "tag"))]
        if not names:
            rep.warn("pptx.tags", f"tag list /{tpart} is empty", tpart)
    math, a14m = _pptx_math_wrapper_check(rep, root, slide)
    _check_ignorable(rep, root, slide)
    for unit in list(root.iter(q("m", "oMathPara"))) + list(root.iter(q("m", "oMath"))):
        if unit.tag == q("m", "oMath") and unit.getparent() is not None \
                and isinstance(unit.getparent().tag, str) and unit.getparent().tag == q("m", "oMathPara"):
            continue
        _check_omml(rep, unit, slide, pptx=True)
    return math, a14m, tags_parts_used


def _check_pptx(rep: Report, parts: Dict[str, bytes], roots: Dict[str, etree._Element],
                rels: Dict[str, Dict[str, dict]], image_cache: Dict[str, Any],
                *, allow_mtef: bool) -> None:
    main, slides = _slide_parts(rep, parts, roots, rels)
    rep.internal["slides"] = slides
    if main in roots:
        _check_alternate_content(rep, roots[main], main)
        _check_ignorable(rep, roots[main], main)
        # presentation-level customXml relationship should be referenced from custDataLst
        used = set()
        for el in roots[main].iter():
            if isinstance(el.tag, str):
                for attr, val in el.attrib.items():
                    if attr.startswith("{%s}" % R) and val:
                        used.add(val)
        for rid, info in rels.get(main, {}).items():
            if info["type"] == REL_CUSTOM_XML and rid not in used:
                rep.warn("pptx.custdata", f"presentation customXml relationship {rid} is not referenced from p:custDataLst", main)
    total_math = total_a14 = total_tags = 0
    for slide in slides:
        m, a, t = _pptx_slide_checks(rep, parts, roots, rels, slide, image_cache)
        total_math += m
        total_a14 += a
        total_tags += t
    rep.stats["a14_m_count"] = total_a14
    rep.stats["oMath_count"] = total_math
    rep.stats["tag_lists"] = total_tags
    for part, root in roots.items():
        if part.endswith(".xml") and part.startswith("ppt/") and part not in slides \
                and localname(root.tag) in ("sldLayout", "sldMaster", "notesSlide", "notesMaster"):
            _check_alternate_content(rep, root, part)
            for unit in list(root.iter(q("m", "oMathPara"))) + list(root.iter(q("m", "oMath"))):
                _check_omml(rep, unit, part, pptx=True)
            for mr in root.iter(q("m", "r")):
                if mr.find(q("w", "rPr")) is not None:
                    rep.error("pptx.math-run", "PowerPoint math run contains w:rPr; expected a:rPr", part)
    rep.internal["anchors"] = _pptx_equation_tags(rep, roots, slides, rels)
    _mtef_scan_package(rep, parts, roots, allow_mtef=allow_mtef)


def _pptx_equation_tags(rep: Report, roots: Dict[str, etree._Element], slides: List[str],
                        rels: Dict[str, Dict[str, dict]]) -> Dict[str, List[dict]]:
    anchors: Dict[str, List[dict]] = {}
    for slide in slides:
        root = roots.get(slide)
        if root is None:
            continue
        src_rels = rels.get(slide, {})
        for sp in root.iter():
            if not isinstance(sp.tag, str) or sp.tag not in (q("p", "sp"), q("p", "pic"), q("p", "graphicFrame")):
                continue
            cnv = sp.find(".//" + q("p", "cNvPr"))
            if cnv is None:
                continue
            name = cnv.get("name") or ""
            descr = cnv.get("descr") or ""
            tag_vals: Dict[str, str] = {}
            for ref in sp.iter(q("p", "tags")):
                rid = ref.get(q("r", "id")) or ""
                tpart = src_rels.get(rid, {}).get("resolved", "")
                troot = roots.get(tpart) if tpart else None
                if troot is not None:
                    for tag in troot.findall(q("p", "tag")):
                        tag_vals[tag.get("name") or ""] = tag.get("val") or ""
            is_eq = ("equation" in (name + " " + descr).lower()
                     or "MEQ_EQUATION" in tag_vals or any(k.startswith("eqe.") for k in tag_vals))
            if not is_eq:
                continue
            eq_id = tag_vals.get("MEQ_EQUATION") or tag_vals.get("eqe.id")
            if not eq_id:
                m = re.search(r"(eq_[A-Z0-9]+)", name + " " + descr)
                eq_id = m.group(1) if m else None
            if not eq_id:
                if tag_vals:
                    rep.warn("pptx.equation-id", f"equation shape {cnv.get('id')} carries tags but no equation id", slide)
                continue
            anchors.setdefault(eq_id, []).append({
                "part": slide, "shape_id": cnv.get("id") or "", "name": name,
                "descr": descr, "tags": tag_vals,
                "has_picture": sp.find(".//" + q("a", "blip")) is not None,
                "has_math": sp.find(".//" + q("a14", "m")) is not None,
            })
    rep.stats["equation_anchors"] = sum(len(v) for v in anchors.values())
    return anchors


# ---------------------------------------------------------------------------
# Custom XML equation stores
# ---------------------------------------------------------------------------

def _is_equation_store(root: etree._Element) -> bool:
    ns = namespace(root.tag)
    ln = localname(root.tag)
    if ns == MEQ and ln == "equations":
        return True
    if ns.startswith("urn:eqe:equation:v1") and ln in ("equations", "equation"):
        return True
    return False


def _store_records(root: etree._Element) -> List[etree._Element]:
    out = []
    for el in root.iter():
        if not isinstance(el.tag, str) or localname(el.tag) != "equation":
            continue
        ns = namespace(el.tag)
        if el is root or ns == MEQ or ns.startswith("urn:eqe:equation:v1"):
            out.append(el)
    return out


def _augment_picture_anchors(rep: Report, kind: str, parts: Dict[str, bytes],
                             roots: Dict[str, etree._Element], rels: Dict[str, Dict[str, dict]],
                             anchors: Dict[str, List[dict]],
                             payloads: Dict[str, dict]) -> None:
    """Register pictures carrying equation payloads as anchors by id."""
    part_to_id = {p: eid for eid, entry in payloads.items() for p in entry["parts"]}
    if not part_to_id:
        return
    added = 0
    if kind == "docx":
        for part, root in _docx_story_parts(roots):
            src_rels = rels.get(part, {})
            for drawing in root.iter(q("w", "drawing")):
                blips = list(drawing.iter(q("a", "blip")))
                if not blips:
                    continue
                rid = blips[0].get(q("r", "embed")) or ""
                target = src_rels.get(rid, {}).get("resolved", "")
                eid = part_to_id.get(target)
                if not eid:
                    continue
                if any(a["part"] == part for a in anchors.get(eid, [])):
                    continue
                docpr = drawing.find(".//" + q("wp", "docPr"))
                anchors.setdefault(eid, []).append({
                    "part": part, "scheme": "picture", "tag": "",
                    "has_math": False, "has_picture": True,
                    "xpath": drawing.getroottree().getpath(drawing),
                    "name": (docpr.get("name") if docpr is not None else "") or "",
                    "descr": (docpr.get("descr") if docpr is not None else "") or "",
                })
                added += 1
    else:
        slides = rep.internal.get("slides", [])
        for slide in slides:
            root = roots.get(slide)
            if root is None:
                continue
            src_rels = rels.get(slide, {})
            for el in root.iter():
                if not isinstance(el.tag, str) or el.tag not in (
                        q("p", "pic"), q("p", "sp"), q("p", "graphicFrame")):
                    continue
                p = el.getparent()
                in_fb = False
                while p is not None:
                    if p.tag == q("mc", "Fallback"):
                        in_fb = True
                        break
                    p = p.getparent()
                if in_fb:
                    continue
                blips = list(el.iter(q("a", "blip")))
                if not blips:
                    continue
                rid = blips[0].get(q("r", "embed")) or ""
                target = src_rels.get(rid, {}).get("resolved", "")
                eid = part_to_id.get(target)
                if not eid:
                    continue
                if any(a["part"] == slide for a in anchors.get(eid, [])):
                    continue
                cnv = el.find(".//" + q("p", "cNvPr"))
                anchors.setdefault(eid, []).append({
                    "part": slide, "scheme": "picture", "tag": "",
                    "has_math": False, "has_picture": True,
                    "xpath": el.getroottree().getpath(el),
                    "shape_id": (cnv.get("id") if cnv is not None else "") or "",
                    "name": (cnv.get("name") if cnv is not None else "") or "",
                    "descr": (cnv.get("descr") if cnv is not None else "") or "",
                    "tags": {},
                })
                added += 1
    if added:
        rep.stats["equation_anchors"] = sum(len(v) for v in anchors.values())


def _check_custom_xml(rep: Report, parts: Dict[str, bytes], roots: Dict[str, etree._Element],
                      rels: Dict[str, Dict[str, dict]], anchors: Dict[str, List[dict]],
                      *, profile: str, payload_ids: Optional[set] = None) -> Dict[str, dict]:
    records: Dict[str, dict] = {}
    store_parts: List[str] = []
    for part, root in sorted(roots.items()):
        if not part.startswith("customXml/") or part.endswith(".rels"):
            continue
        if _is_equation_store(root):
            store_parts.append(part)
    rep.stats["custom_xml_stores"] = len(store_parts)
    for part in store_parts:
        root = roots[part]
        rels_name = _rels_name(part)
        prop_part = None
        if rels_name in roots:
            for info in rels.get(part, {}).values():
                if info["type"] == REL_CUSTOM_XML_PROPS:
                    prop_part = info["resolved"]
                elif info["mode"] != "External":
                    rep.warn("sidecar.rels", f"unexpected relationship {info['type']} on equation store", part)
        else:
            rep.warn("sidecar.props", f"equation store /{part} has no item properties relationship", part)
        if prop_part and prop_part in roots:
            proot = roots[prop_part]
            if proot.tag != q("ds", "datastoreItem"):
                rep.error("sidecar.props", f"item properties root is {proot.tag!r}", prop_part)
            item_id = proot.get(q("ds", "itemID")) or ""
            if not GUID_RE.match(item_id):
                rep.error("sidecar.props", f"ds:itemID {item_id!r} is not a GUID", prop_part)
            srefs = proot.find(q("ds", "schemaRefs"))
            if srefs is None or not list(srefs.findall(q("ds", "schemaRef"))):
                rep.warn("sidecar.props", "item properties have no ds:schemaRef", prop_part)
        elif prop_part:
            rep.error("sidecar.props", f"item properties part /{prop_part} is missing", part)
        for eq in _store_records(root):
            eq_id = eq.get("id") or ""
            if not eq_id:
                rep.error("sidecar.record-id", "equation record has no id", part)
                continue
            if eq_id in records:
                rep.error("sidecar.duplicate-record", f"duplicate equation record id {eq_id!r}", part)
            payload: Dict[str, Any] = {"part": part}
            latex = ""
            for child in eq:
                if not isinstance(child.tag, str):
                    continue
                ln = localname(child.tag)
                text = child.text or ""
                if ln == "ast":
                    ast_text = text.strip()
                    if ast_text:
                        try:
                            payload["ast"] = json.loads(ast_text)
                        except Exception as exc:  # noqa: BLE001
                            rep.error("sidecar.ast-json", f"record {eq_id}: ast is not valid JSON: {exc}", part)
                    else:
                        payload["ast"] = {}
                elif ln == "latex":
                    latex = text
                    payload["latex"] = text
                elif ln in ("style", "numbering", "anchor", "assets", "extra"):
                    if text.strip():
                        try:
                            payload[ln] = json.loads(text)
                        except Exception as exc:  # noqa: BLE001
                            rep.error("sidecar.json", f"record {eq_id}: {ln} is not valid JSON: {exc}", part)
                elif ln == "hashes":
                    for key in ("semantic", "format"):
                        val = child.get(key) or ""
                        if val and not HEX64_RE.match(val):
                            rep.error("sidecar.hash", f"record {eq_id}: {key} hash is not 64 hex characters", part)
                    payload["hashes"] = {k: child.get(k) or "" for k in ("semantic", "format")}
            payload["id"] = eq_id
            payload["rev"] = eq.get("rev") or ""
            records[eq_id] = payload
            if profile == "own":
                ast = payload.get("ast")
                if not latex and not ast:
                    rep.error("sidecar.empty", f"record {eq_id} carries neither latex nor AST data", part)
                elif not ast:
                    rep.warn("sidecar.ast-missing", f"record {eq_id} has no AST payload (lossless editing needs it)", part)
    rep.stats["sidecar_records"] = len(records)
    payload_ids = payload_ids or set()
    for eid, lst in anchors.items():
        if eid not in records:
            if eid in payload_ids:
                rep.warn("sidecar.picture-only",
                         f"equation anchor {eid!r} is carried only by its picture payload",
                         lst[0]["part"] if lst else "")
            else:
                rep.error("sidecar.missing-record",
                          f"equation anchor {eid!r} has no record in customXml", lst[0]["part"] if lst else "")
    for eid, rec in records.items():
        if eid not in anchors:
            if profile == "own":
                rep.error("sidecar.orphan-record", f"customXml record {eid!r} has no equation anchor", rec["part"])
            else:
                rep.warn("sidecar.orphan-record", f"customXml record {eid!r} has no equation anchor", rec["part"])
    for eid, lst in anchors.items():
        rec = records.get(eid)
        if not rec:
            continue
        anchor_meta = rec.get("anchor") or {}
        declared_part = anchor_meta.get("part") if isinstance(anchor_meta, dict) else None
        for a in lst:
            if declared_part and declared_part != a["part"]:
                rep.warn("sidecar.anchor-part",
                         f"record {eid} anchor part {declared_part!r} differs from found part {a['part']!r}", a["part"])
        assets = rec.get("assets") or {}
        if isinstance(assets, dict):
            for key in ("png", "svg"):
                ap = assets.get(key)
                if ap and ap not in parts:
                    rep.error("sidecar.asset-missing", f"record {eid} asset /{ap} is missing", rec["part"])
    return records


# ---------------------------------------------------------------------------
# DSMT artefact scan inside a package
# ---------------------------------------------------------------------------

def _mtef_scan_package(rep: Report, parts: Dict[str, bytes],
                           roots: Dict[str, etree._Element], *, allow_mtef: bool) -> None:
    hits: List[str] = []
    for name, data in parts.items():
        low = name.lower()
        if low.endswith(".tdl") or "/embeddings/" in low or low.endswith((".wmf", ".emf", ".bin")):
            if any(marker in data for marker in DSMT_MARKERS):
                hits.append(name)
            elif "/embeddings/" in low or low.endswith(".tdl"):
                hits.append(name)
    for name, root in roots.items():
        if not name.endswith(".xml"):
            continue
        for el in root.iter():
            if not isinstance(el.tag, str):
                continue
            prog = el.get("ProgID") or el.get("progId") or ""
            if prog and ("Equation." in prog or "DSMT" in prog):
                hits.append(f"{name}:{localname(el.tag)}({prog})")
    hits = sorted(set(hits))
    rep.stats["mtef_artifacts"] = len(hits)
    if hits:
        sev = rep.info if allow_mtef else rep.error
        for hit in hits:
            sev("mtef.artifact", f"foreign equation artefact found: {hit}", hit)


# ---------------------------------------------------------------------------
# Own-equation profile checks
# ---------------------------------------------------------------------------

def _own_anchor_pictures(rep: Report, kind: str, parts: Dict[str, bytes],
                         roots: Dict[str, etree._Element], rels: Dict[str, Dict[str, dict]],
                         anchors: Dict[str, List[dict]], records: Dict[str, dict],
                         image_cache: Dict[str, Any]) -> None:
    picture_anchors = 0
    for eid, lst in anchors.items():
        rec = records.get(eid)
        for a in lst:
            part = a["part"]
            root = roots.get(part)
            if root is None:
                continue
            el = None
            if a.get("xpath"):
                try:
                    nsmap = {k: v for k, v in (root.nsmap or {}).items() if k}
                    found = root.xpath(a["xpath"], namespaces=nsmap)
                    el = found[0] if found else None
                except Exception:  # noqa: BLE001
                    el = None
            if el is None and a.get("shape_id"):
                for cnv in root.iter(q("p", "cNvPr")):
                    if cnv.get("id") == a["shape_id"]:
                        p = cnv.getparent()
                        while p is not None and p.tag not in (q("p", "sp"), q("p", "pic"), q("p", "graphicFrame")):
                            p = p.getparent()
                        el = p
                        break
            if el is None:
                rep.warn("own.anchor-missing", f"cannot locate anchor element for {eid}", part)
                continue
            blips = list(el.iter(q("a", "blip")))
            if not blips:
                rep.error("own.picture-missing", f"equation {eid} has no picture fallback in the document", part)
                continue
            src_rels = rels.get(part, {})
            rid = blips[0].get(q("r", "embed")) or ""
            if not rid or rid not in src_rels:
                rep.error("own.picture-missing", f"equation {eid} picture has no resolvable image relationship", part)
                continue
            picture_anchors += 1
            target = src_rels[rid]["resolved"]
            if not target or target not in parts:
                rep.error("own.picture-missing", f"equation {eid} picture target /{target} is missing", part)
                continue
            _check_image(rep, target, parts[target], image_cache)
            ext = target.rsplit(".", 1)[-1].lower()
            if ext == "png" and not list(el.iter(q("asvg", "svgBlip"))):
                rep.warn("own.raster-only",
                         f"equation {eid} fallback is raster PNG only; SVG/EMF/WMF keeps it sharp at every zoom",
                         part)
            payload = None
            try:
                payload_cache = rep.internal.setdefault("payload_cache", {})
                if target in payload_cache:
                    payload = payload_cache[target]
                else:
                    payload = _picture_payload(target, parts[target])
                    payload_cache[target] = payload
            except Exception as exc:  # noqa: BLE001
                rep.error("own.picture-payload", f"malformed equation payload: {exc}", target)
            if payload is not None:
                rep.stats["own_payload_anchors"] = rep.stats.get("own_payload_anchors", 0) + 1
                if str(payload.get("id")) != eid:
                    rep.error("own.payload-id",
                              f"picture payload id {payload.get('id')!r} differs from anchor id {eid!r}", target)
                if rec is not None and str(payload.get("rev")) != str(rec.get("rev") or ""):
                    rep.warn("own.payload-rev",
                             f"picture payload rev {payload.get('rev')!r} differs from stored rev {rec.get('rev')!r}",
                             target)
                if not payload.get("ast") and not payload.get("latex"):
                    rep.error("own.payload-empty", "picture payload carries neither ast nor latex", target)
            elif rec is None:
                rep.error("own.data-missing",
                          f"equation {eid} has no embedded picture payload or customXml record", part)
            else:
                rep.warn("own.picture-payload-missing",
                         f"equation {eid} picture does not carry its own payload; only the sidecar record does",
                         target)
            if kind == "docx":
                docpr = el.find(".//" + q("wp", "docPr"))
                alt = (docpr.get("descr") if docpr is not None else "") or ""
            else:
                cnv = el.find(".//" + q("p", "cNvPr"))
                alt = (cnv.get("descr") if cnv is not None else "") or ""
            if not alt.strip():
                rep.error("own.alt-text", f"equation {eid} picture has no alt text", part)
            if rec is not None:
                ast = rec.get("ast")
                latex = rec.get("latex") or ""
                if not latex and not ast:
                    rep.error("own.data-empty", f"equation {eid} record carries no equation data", part)
                elif not ast:
                    rep.warn("own.ast-missing", f"equation {eid} record has no AST (only LaTeX)", part)
    rep.stats["own_picture_anchors"] = picture_anchors


def _check_own_profile(rep: Report, kind: str, parts: Dict[str, bytes],
                       roots: Dict[str, etree._Element], rels: Dict[str, Dict[str, dict]],
                       anchors: Dict[str, List[dict]], records: Dict[str, dict],
                       image_cache: Dict[str, Any], *, allow_omml: Optional[bool]) -> None:
    math_units = 0
    parts_with_math: List[str] = []
    if kind == "docx":
        for part, root in _docx_story_parts(roots):
            n = len(list(root.iter(q("m", "oMath"))))
            if n:
                math_units += n
                parts_with_math.append(part)
    else:
        for part, root in roots.items():
            if re.match(r"^ppt/(slides|notesSlides)/[^/]+\.xml$", part):
                n = len(list(root.iter(q("m", "oMath"))))
                if n:
                    math_units += n
                    parts_with_math.append(part)
    rep.stats["own_omml_units"] = math_units
    if math_units and not allow_omml:
        rep.error("own.omml-present",
                  f"package contains {math_units} OMML equation unit(s); Word/PowerPoint would open their equation editor",
                  parts_with_math[0] if parts_with_math else "")
    if not anchors:
        rep.error("own.no-equations", "own-equation package contains no equation anchor")
        return
    _own_anchor_pictures(rep, kind, parts, roots, rels, anchors, records, image_cache)
    for eid, rec in records.items():
        ast = rec.get("ast")
        latex = rec.get("latex") or ""
        if not latex and not ast:
            rep.error("own.data-empty", f"record {eid} has no latex or AST payload", rec["part"])


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def check_package(source, *, profile: str = "auto", allow_mtef: bool = False,
                  allow_omml: Optional[bool] = None, path_label: Optional[str] = None) -> Report:
    """Audit one .docx/.pptx package path or bytes."""
    zf, raw, label = _read_zip(source)
    if path_label:
        label = path_label
    ext = label.rsplit(".", 1)[-1].lower() if "." in label else ""
    kind = "docx" if ext == "docx" else ("pptx" if ext == "pptx" else "")
    if zf is None:
        rep = Report(label, kind, profile)
        rep.error("zip.open", "not a readable ZIP archive")
        return rep
    rep = Report(label, kind, profile)
    rep.stats["bytes"] = len(raw)
    with zf:
        parts, roots = _load_parts(rep, zf)
    if not parts:
        return rep
    if not kind:
        if "word/document.xml" in parts:
            kind = "docx"
        elif "ppt/presentation.xml" in parts:
            kind = "pptx"
        rep.kind = kind
    if kind not in ("docx", "pptx"):
        rep.error("package.kind", "archive is neither a .docx nor a .pptx package")
        return rep
    _check_content_types(rep, parts, roots)
    rels = _check_relationships(rep, parts, roots)
    _check_references(rep, parts, roots, rels)
    payloads = _scan_package_payloads(rep, parts)
    image_cache: Dict[str, Any] = {}
    if kind == "docx":
        _check_docx(rep, parts, roots, rels, image_cache, allow_mtef=allow_mtef)
        anchors = rep.internal.get("anchors", {})
    else:
        _check_pptx(rep, parts, roots, rels, image_cache, allow_mtef=allow_mtef)
        anchors = rep.internal.get("anchors", {})
    _augment_picture_anchors(rep, kind, parts, roots, rels, anchors, payloads)
    effective = profile
    if profile == "auto":
        if rep.stats.get("oMath_count", 0) > 0:
            effective = "legacy"
        elif rep.stats.get("equation_anchors", 0) > 0:
            effective = "own"
        else:
            effective = "empty"
    rep.profile = effective
    records = _check_custom_xml(rep, parts, roots, rels, anchors, profile=effective,
                                payload_ids=set(payloads))
    if effective == "own" and allow_omml is not True:
        _check_own_profile(rep, kind, parts, roots, rels, anchors, records, image_cache,
                           allow_omml=allow_omml)
    return rep


# ---------------------------------------------------------------------------
# Tree / delivery scan
# ---------------------------------------------------------------------------

def scan_tree(target, *, delivery: bool = False, skip_dirs: Optional[set] = None) -> Report:
    target = Path(target)
    rep = Report(str(target), "tree")
    rep.stats.update({"files": 0, "artifacts": [], "excluded_dirs": []})
    skip = set() if delivery else set(skip_dirs or ())
    names: List[str] = []

    def inspect(rel: str, data: bytes) -> None:
        rep.stats["files"] += 1
        parts = rel.split("/")
        for d in parts[:-1]:
            hidden = d.startswith(".") and d not in ALLOWED_HIDDEN_DIRS
            if delivery and (d in FORBIDDEN_DIRS or hidden):
                if d not in rep.stats["excluded_dirs"]:
                    rep.stats["excluded_dirs"].append(d)
                rep.error("delivery.excluded-dir", f"excluded directory present: {d}/", rel)
                break
        base = parts[-1]
        if base == ".DS_Store" or base.endswith((".pyc", ".pyo")) or base.startswith("~$"):
            rep.warn("tree.cache", f"cache/temporary file present: {rel}", rel)
        flagged = any(re.search(pat, base) for pat in FOREIGN_FILE_PATTERNS)
        if flagged or base.lower().endswith((".tdl", ".wll", ".ppam", ".dotm")):
            rep.stats["artifacts"].append(rel)
            rep.error("mtef.file", f"foreign equation program or translator file present: {rel}", rel)
            return
        low = base.lower()
        if low.endswith((".bin", ".wmf", ".emf", ".exe", ".dll")) and any(m in data for m in DSMT_MARKERS):
            rep.stats["artifacts"].append(rel)
            rep.error("mtef.file", f"file carries foreign equation data: {rel}", rel)

    if target.is_file() and target.suffix.lower() == ".zip":
        with zipfile.ZipFile(target) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                rel = info.filename
                names.append(rel)
                try:
                    data = zf.read(rel)
                except Exception as exc:  # noqa: BLE001
                    rep.warn("tree.read", f"cannot read {rel}: {exc}", rel)
                    continue
                inspect(rel, data)
    else:
        root = target if target.is_dir() else target.parent
        for p in sorted(root.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(root).as_posix()
            if skip and any(part in skip for part in rel.split("/")[:-1]):
                continue
            names.append(rel)
            try:
                data = p.read_bytes()
            except OSError as exc:
                rep.warn("tree.read", f"cannot read {rel}: {exc}", rel)
                continue
            inspect(rel, data)
    if delivery:
        name_set = set(names)
        if "CHANGES-0.4.1.0.md" not in name_set:
            rep.error("delivery.changes", "delivery archive has no CHANGES-0.4.1.0.md at its root")
        tops = {rel.split("/", 1)[0] for rel in name_set}
        if "Formularly" not in tops:
            rep.error("delivery.layout", "delivery archive has no Formularly/ folder")
        allowed_roots = {"Formularly"}
        for top in sorted(tops - allowed_roots):
            if not re.match(r"^CHANGES-\d+(?:\.\d+)+\.md$", top):
                rep.error("delivery.layout", f"unexpected top-level entry in the delivery archive: {top}", top)
    return rep


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------

def _zip_bytes(entries: Dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _png_bytes(w: int = 40, h: int = 20) -> bytes:
    raw = b"".join(b"\x00" + b"\xff\xff\xff\xff" * w for _ in range(h))

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def _svg_bytes() -> bytes:
    return (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 20">'
            b'<rect width="40" height="20" fill="none"/><path d="M2 10 H38"/></svg>')


def _minimal_docx(*, own: bool = False, compat: str = "15") -> Dict[str, bytes]:
    ct_extra = (
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>'
        '<Override PartName="/customXml/item1.xml" ContentType="application/xml"/>'
        '<Override PartName="/customXml/itemProps1.xml" ContentType="application/vnd.openxmlformats-officedocument.customXmlProperties+xml"/>'
    )
    ct = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="%s">'
          '<Default Extension="rels" ContentType="%s"/><Default Extension="xml" ContentType="application/xml"/>'
          '%s</Types>') % (CT, CT_RELS, ct_extra)
    root_rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="%s">'
                 '<Relationship Id="rId1" Type="%s" Target="word/document.xml"/>'
                 '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
                 '</Relationships>') % (PR, REL_OFFICE_DOCUMENT)
    core = ('<?xml version="1.0" encoding="UTF-8"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Test</dc:title></cp:coreProperties>')
    settings = ('<?xml version="1.0" encoding="UTF-8"?><w:settings xmlns:w="%s"><w:compat>'
                '<w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="%s"/>'
                '</w:compat></w:settings>') % (W, compat)
    doc_rels = ['<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="%s">' % PR,
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>',
                '<Relationship Id="rId2" Type="%s" Target="../customXml/item1.xml"/>' % REL_CUSTOM_XML]
    media = {}
    if own:
        doc_rels.append('<Relationship Id="rId3" Type="%s" Target="media/eq.png"/>' % REL_IMAGE)
        doc_rels.append('<Relationship Id="rId4" Type="%s" Target="media/eq.svg"/>' % REL_IMAGE)
        doc_rels.append("</Relationships>")
        media["word/media/eq.png"] = _png_bytes()
        media["word/media/eq.svg"] = _svg_bytes()
        math_body = (
            '<w:p><w:sdt><w:sdtPr><w:tag w:val="eqe:v1:eq_TEST00000001"/><w:id w:val="1"/></w:sdtPr>'
            '<w:sdtContent><w:r><w:drawing><wp:inline><wp:extent cx="406400" cy="203200"/>'
            '<wp:docPr id="1" name="Equation eq_TEST00000001" descr="x squared"/>'
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
            '<pic:nvPicPr><pic:cNvPr id="0" name="eq.png"/><pic:cNvPicPr/></pic:nvPicPr>'
            '<pic:blipFill><a:blip r:embed="rId3"><a:extLst><a:ext uri="{96DAC541-7B7A-43D3-8B79-37D633B846F1}">'
            '<asvg:svgBlip r:embed="rId4"/></a:ext></a:extLst></a:blip><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="406400" cy="203200"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic>'
            '</wp:inline></w:drawing></w:r></w:sdtContent></w:sdt></w:p>'
        )
    else:
        doc_rels.append("</Relationships>")
        math_body = (
            '<w:p><w:sdt><w:sdtPr><w:tag w:val="meq:eq_TEST00000001"/><w:id w:val="1"/></w:sdtPr>'
            '<w:sdtContent><w:p><w:pPr><w:tabs><w:tab w:val="center" w:pos="4320"/><w:tab w:val="right" w:pos="8640"/></w:tabs></w:pPr>'
            '<w:r><w:tab/></w:r><m:oMathPara><m:oMathParaPr><m:jc m:val="center"/></m:oMathParaPr>'
            '<m:oMath><m:r><m:t>x</m:t></m:r><m:f><m:num><m:r><m:t>1</m:t></m:r></m:num><m:den><m:r><m:t>2</m:t></m:r></m:den></m:f></m:oMath>'
            '</m:oMathPara><w:r><w:tab/></w:r><w:bookmarkStart w:id="1" w:name="meqnum_TEST00000001"/>'
            '<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> SEQ Equation \\* ARABIC </w:instrText></w:r>'
            '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>1</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r>'
            '<w:bookmarkEnd w:id="1"/><w:r><w:t>(1)</w:t></w:r></w:p></w:sdtContent></w:sdt></w:p>'
        )
    document = ('<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="%s" xmlns:m="%s" xmlns:r="%s" xmlns:wp="%s" xmlns:a="%s" xmlns:pic="%s" xmlns:asvg="%s" xmlns:mc="%s">'
                '<w:body>%s<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1800" w:bottom="1440" w:left="1800"/></w:sectPr></w:body></w:document>'
                ) % (W, M, R, WP, A, PIC, ASVG, MC, math_body)
    payload = "x^2" if own else "x=\\frac{1}{2}"
    ast_json = json.dumps({"version": 1, "type": "math", "style": "display",
                           "children": [{"type": "char", "value": "x", "role": "variable"}]})
    store = ('<?xml version="1.0" encoding="UTF-8"?><meq:equations xmlns:meq="%s" version="1" generator="eqbridge/0.1">'
             '<meq:equation id="eq_TEST00000001" kind="display" rev="1" source="editor" created="2026-01-01T00:00:00Z" updated="2026-01-01T00:00:00Z">'
             '<meq:hashes semantic="%s" format="%s"/><meq:ast><![CDATA[%s]]></meq:ast><meq:latex><![CDATA[%s]]></meq:latex>'
             '<meq:anchor><![CDATA[{"part":"word/document.xml","type":"sdt","tag":"%s"}]]></meq:anchor>'
             '<meq:assets><![CDATA[%s]]></meq:assets></meq:equation></meq:equations>'
             ) % (MEQ, "a" * 64, "b" * 64, ast_json, payload,
                  "eqe:v1:eq_TEST00000001" if own else "meq:eq_TEST00000001",
                  '{"png":"word/media/eq.png","svg":"word/media/eq.svg"}' if own else "{}")
    props = ('<?xml version="1.0" encoding="UTF-8"?><ds:datastoreItem xmlns:ds="%s" ds:itemID="{11111111-2222-3333-4444-555555555555}">'
             '<ds:schemaRefs><ds:schemaRef ds:uri="%s"/></ds:schemaRefs></ds:datastoreItem>') % (DS, MEQ)
    store_rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="%s">'
                  '<Relationship Id="rId1" Type="%s" Target="itemProps1.xml"/></Relationships>') % (PR, REL_CUSTOM_XML_PROPS)
    entries = {
        "[Content_Types].xml": ct.encode(),
        "_rels/.rels": root_rels.encode(),
        "docProps/core.xml": core.encode(),
        "word/document.xml": document.encode(),
        "word/_rels/document.xml.rels": "".join(doc_rels).encode(),
        "word/settings.xml": settings.encode(),
        "customXml/item1.xml": store.encode(),
        "customXml/itemProps1.xml": props.encode(),
        "customXml/_rels/item1.xml.rels": store_rels.encode(),
    }
    entries.update(media)
    if own:
        entries["[Content_Types].xml"] = entries["[Content_Types].xml"].replace(
            b"</Types>", b'<Default Extension="png" ContentType="image/png"/><Default Extension="svg" ContentType="image/svg+xml"/></Types>')
    return entries


def _minimal_pptx(*, own: bool = False) -> Dict[str, bytes]:
    ct = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="%s">'
          '<Default Extension="rels" ContentType="%s"/><Default Extension="xml" ContentType="application/xml"/>'
          '<Default Extension="png" ContentType="image/png"/><Default Extension="svg" ContentType="image/svg+xml"/>'
          '<Override PartName="/ppt/presentation.xml" ContentType="%s"/>'
          '<Override PartName="/ppt/slides/slide1.xml" ContentType="%s"/>'
          '<Override PartName="/customXml/item1.xml" ContentType="application/xml"/>'
          '<Override PartName="/customXml/itemProps1.xml" ContentType="%s"/>'
          '<Override PartName="/ppt/tags/tag1.xml" ContentType="%s"/>'
          '</Types>') % (CT, CT_RELS, CT_PPTX_MAIN, CT_SLIDE, CT_CUSTOM_XML_PROPS, CT_TAGS)
    root_rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="%s">'
                 '<Relationship Id="rId1" Type="%s" Target="ppt/presentation.xml"/></Relationships>') % (PR, REL_OFFICE_DOCUMENT)
    pres = ('<?xml version="1.0" encoding="UTF-8"?><p:presentation xmlns:p="%s" xmlns:r="%s" xmlns:a="%s">'
            '<p:sldIdLst><p:sldId id="256" r:id="rId2"/></p:sldIdLst>'
            '<p:sldSz cx="9144000" cy="6858000"/>'
            '<p:custDataLst><p:custData r:id="rId1"/></p:custDataLst></p:presentation>') % (P, R, A)
    pres_rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="%s">'
                 '<Relationship Id="rId1" Type="%s" Target="../customXml/item1.xml"/>'
                 '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide1.xml"/>'
                 '</Relationships>') % (PR, REL_CUSTOM_XML)
    media = {}
    if own:
        slide_rels_extra = ('<Relationship Id="rId3" Type="%s" Target="../tags/tag1.xml"/>'
                            '<Relationship Id="rId4" Type="%s" Target="../media/eq.png"/>'
                            '<Relationship Id="rId5" Type="%s" Target="../media/eq.svg"/>') % (REL_TAGS, REL_IMAGE, REL_IMAGE)
        media["ppt/media/eq.png"] = _png_bytes()
        media["ppt/media/eq.svg"] = _svg_bytes()
        body = (
            '<p:pic><p:nvPicPr><p:cNvPr id="2" name="Equation eq_TEST00000001" descr="x squared"/>'
            '<p:cNvPicPr/><p:nvPr><p:custDataLst><p:tags r:id="rId3"/></p:custDataLst></p:nvPr></p:nvPicPr>'
            '<p:blipFill><a:blip r:embed="rId4"><a:extLst><a:ext uri="{96DAC541-7B7A-43D3-8B79-37D633B846F1}">'
            '<asvg:svgBlip xmlns:asvg="%s" r:embed="rId5"/></a:ext></a:extLst></a:blip><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
            '<p:spPr><a:xfrm><a:off x="914400" y="914400"/><a:ext cx="406400" cy="203200"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>'
        ) % ASVG
    else:
        slide_rels_extra = '<Relationship Id="rId3" Type="%s" Target="../tags/tag1.xml"/>' % REL_TAGS
        body = (
            '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Equation eq_TEST00000001" descr="x=1/2"/>'
            '<p:cNvSpPr txBox="1"/><p:nvPr><p:custDataLst><p:tags r:id="rId3"/></p:custDataLst></p:nvPr></p:nvSpPr>'
            '<p:spPr><a:xfrm><a:off x="914400" y="914400"/><a:ext cx="406400" cy="203200"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
            '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><mc:AlternateContent xmlns:mc="%s" xmlns:a14="%s" xmlns:m="%s">'
            '<mc:Choice Requires="a14"><a14:m><m:oMathPara><m:oMath><m:r><a:rPr lang="en-US"/><m:t>x</m:t></m:r>'
            '<m:f><m:num><m:r><a:rPr lang="en-US"/><m:t>1</m:t></m:r></m:num><m:den><m:r><a:rPr lang="en-US"/><m:t>2</m:t></m:r></m:den></m:f>'
            '</m:oMath></m:oMathPara></a14:m></mc:Choice><mc:Fallback><a:r><a:t>Equation</a:t></a:r></mc:Fallback></mc:AlternateContent>'
            '</a:p></p:txBody></p:sp>'
        ) % (MC, A14, M)
    slide = ('<?xml version="1.0" encoding="UTF-8"?><p:sld xmlns:p="%s" xmlns:a="%s" xmlns:r="%s" xmlns:m="%s" xmlns:a14="%s" xmlns:mc="%s" xmlns:w="%s">'
             '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
             '%s</p:spTree></p:cSld></p:sld>') % (P, A, R, M, A14, MC, W, body)
    slide_rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="%s">%s</Relationships>') % (PR, slide_rels_extra)
    tags = ('<?xml version="1.0" encoding="UTF-8"?><p:tagLst xmlns:p="%s">'
            '<p:tag name="MEQ_EQUATION" val="eq_TEST00000001"/></p:tagLst>') % P
    ast_json = json.dumps({"version": 1, "type": "math", "style": "display", "children": []})
    store = ('<?xml version="1.0" encoding="UTF-8"?><meq:equations xmlns:meq="%s" version="1" generator="eqbridge/0.1">'
             '<meq:equation id="eq_TEST00000001" kind="display" rev="1"><meq:hashes semantic="%s" format="%s"/>'
             '<meq:ast><![CDATA[%s]]></meq:ast><meq:latex><![CDATA[x=1/2]]></meq:latex>'
             '<meq:anchor><![CDATA[{"part":"ppt/slides/slide1.xml","shape_id":"2"}]]></meq:anchor>'
             '<meq:assets><![CDATA[%s]]></meq:assets></meq:equation></meq:equations>'
             ) % (MEQ, "a" * 64, "b" * 64, ast_json,
                  '{"png":"ppt/media/eq.png","svg":"ppt/media/eq.svg"}' if own else "{}")
    props = ('<?xml version="1.0" encoding="UTF-8"?><ds:datastoreItem xmlns:ds="%s" ds:itemID="{11111111-2222-3333-4444-555555555555}">'
             '<ds:schemaRefs><ds:schemaRef ds:uri="%s"/></ds:schemaRefs></ds:datastoreItem>') % (DS, MEQ)
    store_rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="%s">'
                  '<Relationship Id="rId1" Type="%s" Target="itemProps1.xml"/></Relationships>') % (PR, REL_CUSTOM_XML_PROPS)
    entries = {
        "[Content_Types].xml": ct.encode(),
        "_rels/.rels": root_rels.encode(),
        "ppt/presentation.xml": pres.encode(),
        "ppt/_rels/presentation.xml.rels": pres_rels.encode(),
        "ppt/slides/slide1.xml": slide.encode(),
        "ppt/slides/_rels/slide1.xml.rels": slide_rels.encode(),
        "ppt/tags/tag1.xml": tags.encode(),
        "customXml/item1.xml": store.encode(),
        "customXml/itemProps1.xml": props.encode(),
        "customXml/_rels/item1.xml.rels": store_rels.encode(),
    }
    entries.update(media)
    return entries


def _codes(rep: Report) -> set:
    return {f.code for f in rep.findings}


def selftest() -> List[str]:
    """Run the validator against synthetic good/broken packages."""
    failures: List[str] = []

    def expect(name: str, rep: Report, *, ok: Optional[bool] = None,
               must: Sequence[str] = (), must_not: Sequence[str] = ()) -> None:
        codes = _codes(rep)
        if ok is True and not rep.ok:
            failures.append(f"{name}: expected ok, got errors {sorted(codes)}")
        if ok is False and rep.ok:
            failures.append(f"{name}: expected errors, got none (warnings {sorted(codes)})")
        for code in must:
            if code not in codes:
                failures.append(f"{name}: missing expected finding {code} (got {sorted(codes)})")
        for code in must_not:
            if code in codes:
                failures.append(f"{name}: unexpected finding {code}")

    expect("legacy-docx-good", check_package(_zip_bytes(_minimal_docx(own=False)), path_label="good.docx"), ok=True)
    expect("own-docx-good", check_package(_zip_bytes(_minimal_docx(own=True)), path_label="own.docx", profile="own"), ok=True)
    expect("legacy-pptx-good", check_package(_zip_bytes(_minimal_pptx(own=False)), path_label="good.pptx"), ok=True)
    expect("own-pptx-good", check_package(_zip_bytes(_minimal_pptx(own=True)), path_label="own.pptx", profile="own"), ok=True)

    entries = _minimal_docx(own=False)
    entries.pop("[Content_Types].xml")
    expect("missing-ct", check_package(_zip_bytes(entries), path_label="x.docx"), ok=False, must=("ct.missing",))

    entries = _minimal_docx(own=False)
    entries["word/settings.xml"] = entries["word/settings.xml"].replace(b'w:val="15"', b'w:val="14"')
    expect("compat-14", check_package(_zip_bytes(entries), path_label="x.docx"), ok=False, must=("docx.compat-mode",))

    entries = _minimal_docx(own=False)
    entries["word/document.xml"] = entries["word/document.xml"].replace(b"<m:den><m:r><m:t>2</m:t></m:r></m:den>", b"")
    expect("omml-slot", check_package(_zip_bytes(entries), path_label="x.docx"), ok=False, must=("omml.slot",))

    entries = _minimal_docx(own=False)
    entries["word/document.xml"] = entries["word/document.xml"].replace(
        b'<m:oMathPara><m:oMathParaPr><m:jc m:val="center"/></m:oMathParaPr>', b"").replace(b"</m:oMathPara>", b"")
    expect("inline-display", check_package(_zip_bytes(entries), path_label="x.docx"), must=("docx.inline-display",))

    entries = _minimal_docx(own=False)
    entries["word/document.xml"] = entries["word/document.xml"].replace(b'<w:bookmarkEnd w:id="1"/>', b"")
    expect("bookmark", check_package(_zip_bytes(entries), path_label="x.docx"), ok=False, must=("docx.bookmark",))

    entries = _minimal_docx(own=True)
    entries["word/media/eq.svg"] = b"<svg xmlns='http://www.w3.org/2000/svg'/>"
    expect("empty-svg", check_package(_zip_bytes(entries), path_label="own.docx", profile="own"), ok=False, must=("img.invalid",))

    entries = _minimal_docx(own=True)
    entries["word/document.xml"] = entries["word/document.xml"].replace(b'r:embed="rId3"', b"").replace(b'r:embed="rId4"', b"")
    expect("orphan-image", check_package(_zip_bytes(entries), path_label="own.docx", profile="own"),
           must=("rel.orphan", "own.picture-missing"))

    entries = _minimal_docx(own=True)
    entries["word/embeddings/oleObject1.bin"] = b"\xd0\xcf\x11\xe0...Equation Native...\x4d\x61\x74\x68\x54\x79\x70\x65"
    entries["[Content_Types].xml"] = entries["[Content_Types].xml"].replace(
        b"</Types>", b'<Default Extension="bin" ContentType="application/vnd.openxmlformats-officedocument.oleObject"/></Types>')
    entries["word/_rels/document.xml.rels"] = entries["word/_rels/document.xml.rels"].replace(
        b"</Relationships>", b'<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject" Target="embeddings/oleObject1.bin"/></Relationships>')
    entries["word/document.xml"] = entries["word/document.xml"].replace(
        b"</w:body>", b'<w:p><w:r><w:object><o:OLEObject xmlns:o="urn:schemas-microsoft-com:office:office" ProgID="Equation.DSMT4"/></w:object></w:r></w:p></w:body>')
    expect("mtef", check_package(_zip_bytes(entries), path_label="own.docx", profile="own"), ok=False, must=("mtef.artifact",))

    entries = _minimal_docx(own=True)
    entries["word/document.xml"] = entries["word/document.xml"].replace(b'descr="x squared"', b'descr=""')
    expect("alt-text", check_package(_zip_bytes(entries), path_label="own.docx", profile="own"), ok=False, must=("own.alt-text",))

    entries = _minimal_docx(own=True)
    entries["customXml/item1.xml"] = entries["customXml/item1.xml"].replace(b"<meq:ast><![CDATA[", b"<meq:ast><![CDATA[{bad json")
    expect("bad-json", check_package(_zip_bytes(entries), path_label="own.docx", profile="own"), ok=False, must=("sidecar.ast-json",))

    entries = _minimal_docx(own=True)
    entries["word/document.xml"] = entries["word/document.xml"].replace(
        b"</w:sdtContent></w:sdt></w:p>",
        b'</w:sdtContent></w:sdt><m:oMathPara><m:oMath><m:r><m:t>y</m:t></m:r></m:oMath></m:oMathPara></w:p>')
    expect("own-omml", check_package(_zip_bytes(entries), path_label="own.docx", profile="own"), ok=False, must=("own.omml-present",))

    entries = _minimal_pptx(own=False)
    entries["ppt/slides/slide1.xml"] = entries["ppt/slides/slide1.xml"].replace(b'id="2"', b'id="1"')
    expect("pptx-shape-id", check_package(_zip_bytes(entries), path_label="x.pptx"), ok=False, must=("pptx.shape-id",))

    entries = _minimal_pptx(own=False)
    entries["ppt/slides/slide1.xml"] = entries["ppt/slides/slide1.xml"].replace(b'<a:rPr lang="en-US"/>', b"<w:rPr/>")
    expect("pptx-w-rpr", check_package(_zip_bytes(entries), path_label="x.pptx"), ok=False, must=("pptx.math-run",))

    entries = _minimal_pptx(own=True)
    entries["ppt/slides/slide1.xml"] = entries["ppt/slides/slide1.xml"].replace(b'r:embed="rId4"', b"")
    expect("pptx-orphan", check_package(_zip_bytes(entries), path_label="own.pptx", profile="own"),
           must=("own.picture-missing",))

    import tempfile
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "Formularly").mkdir()
        (root / "Formularly" / "README.md").write_text("ok", encoding="utf-8")
        (root / "CHANGES-0.4.1.0.md").write_text("ok", encoding="utf-8")
        (root / "Formularly" / "\x4d\x61\x74\x68\x54\x79\x70\x65.exe").write_bytes(b"MZ")
        expect("tree-scan", scan_tree(root, delivery=True), ok=False, must=("mtef.file",))
        (root / "Formularly" / ".github").mkdir()
        (root / "Formularly" / ".github" / "ci.yml").write_text("ok", encoding="utf-8")
        expect("tree-scan-allowed-hidden", scan_tree(root, delivery=True), ok=False,
               must=("mtef.file",), must_not=("delivery.excluded-dir",))
        (root / "Formularly" / ".hidden-tool").mkdir()
        (root / "Formularly" / ".hidden-tool" / "state.json").write_text("{}", encoding="utf-8")
        expect("tree-scan-hidden", scan_tree(root, delivery=True), ok=False, must=("delivery.excluded-dir",))
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "Formularly").mkdir()
        (root / "Formularly" / "README.md").write_text("ok", encoding="utf-8")
        (root / "CHANGES-0.3.0.0.md").write_text("ok", encoding="utf-8")
        (root / "extra").mkdir()
        (root / "extra" / "notes.md").write_text("ok", encoding="utf-8")
        expect("tree-scan-layout", scan_tree(root, delivery=True), ok=False, must=("delivery.layout",))
    return failures


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Independent structural audit of .docx/.pptx equation packages")
    ap.add_argument("paths", nargs="*", help=".docx/.pptx files to audit")
    ap.add_argument("--profile", choices=("auto", "legacy", "own"), default="auto")
    ap.add_argument("--allow-mtef", action="store_true", help="report foreign equation artefacts as info (sample documents)")
    ap.add_argument("--allow-omml", action="store_true", help="permit OMML in the own-equation profile")
    ap.add_argument("--strict", action="store_true", help="treat warnings as failure")
    ap.add_argument("--json", action="store_true", help="print JSON report(s)")
    ap.add_argument("--scan-tree", metavar="PATH", help="scan a directory or zip for artefacts/caches")
    ap.add_argument("--delivery", action="store_true", help="apply delivery layout rules (with --scan-tree)")
    ap.add_argument("--selftest", action="store_true", help="run built-in synthetic checks")
    args = ap.parse_args(argv)
    if args.selftest:
        failures = selftest()
        if failures:
            for f in failures:
                print("FAIL", f)
            return 1
        print("ok")
        return 0
    reports: List[Report] = []
    if args.scan_tree:
        reports.append(scan_tree(args.scan_tree, delivery=args.delivery))
    for path in args.paths:
        reports.append(check_package(path, profile=args.profile,
                                     allow_mtef=args.allow_mtef,
                                     allow_omml=True if args.allow_omml else None))
    if not reports:
        ap.print_help()
        return 2
    if args.json:
        print(json.dumps([r.to_dict() for r in reports], indent=2, ensure_ascii=False))
    else:
        for rep in reports:
            status = "OK" if rep.ok and not (args.strict and rep.warnings) else "FAIL"
            print(f"{status} {rep.path} [{rep.kind or rep.profile}] errors={len(rep.errors)} warnings={len(rep.warnings)}")
            for f in rep.findings:
                if f.severity == "info":
                    continue
                print(f"  {f.severity.upper():7s} {f.code}: {f.message}" + (f" ({f.part})" if f.part else ""))
    failed = any((not r.ok) or (args.strict and r.warnings) for r in reports)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
