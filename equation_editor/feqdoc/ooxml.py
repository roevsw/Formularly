"""OPC package access, OOXML names and XML tree helpers.

Only the parts a document service needs are modelled: reading and rewriting
zip entries, content types, relationships, and walking document content in
the order Word and PowerPoint actually display it (``mc:AlternateContent``
branches resolved to the supported choice).
"""
from __future__ import annotations

import io
import os
import posixpath
import re
import zipfile
from typing import Dict, Iterable, Iterator, List, Optional, Tuple, Union

from lxml import etree

from .contract import (A, A14, ASVG, CT, CT_CUSTOM_XML_PROPS, CT_OLE_OBJECT,
                       CT_PNG, CT_RELS, CT_SVG, CT_TAGS, CT_XML, DS, FEQ, M,
                       MC, MEQ, O, P, PIC, PR, R, RT_COMMENTS, RT_CUSTOM_XML,
                       RT_CUSTOM_XML_PROPS, RT_ENDNOTES, RT_FOOTER, RT_FOOTNOTES,
                       RT_HEADER, RT_IMAGE, RT_NOTES_SLIDE, RT_OLE_OBJECT,
                       RT_SLIDE, RT_TAGS, UNDERSTOOD_REQUIRES, V, W, WP, WPG,
                       WPS, XML, clark, localname)

for _prefix, _uri in (
    ("w", W), ("m", M), ("r", R), ("wp", WP), ("a", A), ("pic", PIC),
    ("mc", MC), ("p", P), ("a14", A14), ("asvg", ASVG), ("v", V), ("o", O),
    ("wps", WPS), ("wpg", WPG), ("meq", MEQ), ("feq", FEQ), ("ds", DS),
):
    etree.register_namespace(_prefix, _uri)


class PackageError(ValueError):
    pass


def q(ns: str, name: str) -> str:
    return clark(ns, name)


def w(name: str) -> str:
    return clark(W, name)


def m(name: str) -> str:
    return clark(M, name)


def a(name: str) -> str:
    return clark(A, name)


def p(name: str) -> str:
    return clark(P, name)


def rq(name: str) -> str:
    return clark(R, name)


def wp(name: str) -> str:
    return clark(WP, name)


def pic(name: str) -> str:
    return clark(PIC, name)


def mc(name: str) -> str:
    return clark(MC, name)


def v_(name: str) -> str:
    return clark(V, name)


def o_(name: str) -> str:
    return clark(O, name)


def asvg(name: str) -> str:
    return clark(ASVG, name)


def wps(name: str) -> str:
    return clark(WPS, name)


def wpg(name: str) -> str:
    return clark(WPG, name)


def rels_part_name(part: str) -> str:
    if not part:
        return "_rels/.rels"
    d, base = posixpath.split(part)
    return posixpath.join(d, "_rels", base + ".rels")


def source_from_rels(rels_name: str) -> Optional[str]:
    if rels_name == "_rels/.rels":
        return ""
    if "/_rels/" not in rels_name or not rels_name.endswith(".rels"):
        return None
    d, base = rels_name.split("/_rels/", 1)
    return posixpath.join(d, base[:-5]) if d else base[:-5]


def resolve_part(source_part: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    base = posixpath.dirname(source_part) if source_part else ""
    return posixpath.normpath(posixpath.join(base, target)).lstrip("./")


def relative_target(source_part: str, target_part: str) -> str:
    base = posixpath.dirname(source_part) if source_part else ""
    return posixpath.relpath(target_part, base or ".")


# --- element order tables (schema sequence subsets we insert into) ----------
W_PPR_ORDER = [
    "pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr", "widowControl",
    "numPr", "suppressLineNumbers", "pBdr", "shd", "tabs", "suppressAutoHyphens",
    "kinsoku", "wordWrap", "overflowPunct", "topLinePunct", "autoSpaceDE",
    "autoSpaceDN", "bidi", "adjustRightInd", "snapToGrid", "spacing", "ind",
    "contextualSpacing", "mirrorIndents", "suppressOverlap", "jc", "textDirection",
    "textAlignment", "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr",
    "sectPr", "pPrChange",
]
W_RPR_ORDER = [
    "rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps", "strike",
    "dstrike", "outline", "shadow", "emboss", "imprint", "noProof", "snapToGrid",
    "vanish", "webHidden", "color", "spacing", "w", "kern", "position", "sz",
    "szCs", "highlight", "u", "effect", "bdr", "shd", "fitText", "vertAlign",
    "rtl", "cs", "em", "lang", "eastAsianLayout", "specVanish", "oMath",
    "rPrChange",
]
W_SETTINGS_ORDER = [
    "writeProtection", "view", "zoom", "removePersonalInformation",
    "removeDateAndTime", "doNotDisplayPageBoundaries", "displayBackgroundShape",
    "printPostScriptOverText", "printFractionalCharacterWidth", "printFormsData",
    "embedTrueTypeFonts", "embedSystemFonts", "saveSubsetFonts", "saveFormsData",
    "mirrorMargins", "alignBordersAndEdges", "bordersDoNotSurroundHeader",
    "bordersDoNotSurroundFooter", "gutterAtTop", "hideSpellingErrors",
    "hideGrammaticalErrors", "activeWritingStyle", "proofState", "formsDesign",
    "attachedTemplate", "linkStyles", "stylePaneFormatFilter",
    "stylePaneSortMethod", "documentType", "mailMerge", "revisionView",
    "trackRevisions", "doNotTrackMoves", "doNotTrackFormatting",
    "documentProtection", "autoFormatOverride", "styleLockTheme",
    "styleLockQFSet", "defaultTabStop", "autoHyphenation", "consecutiveHyphenLimit",
    "hyphenationZone", "doNotHyphenateCaps", "showEnvelope", "summaryLength",
    "clickAndTypeStyle", "defaultTableStyle", "evenAndOddHeaders",
    "bookFoldRevPrinting", "bookFoldPrinting", "bookFoldPrintingSheets",
    "drawingGridHorizontalSpacing", "drawingGridVerticalSpacing",
    "displayHorizontalDrawingGridEvery", "displayVerticalDrawingGridEvery",
    "doNotUseMarginsForDrawingGridOrigin", "drawingGridHorizontalOrigin",
    "drawingGridVerticalOrigin", "doNotShadeFormData", "noPunctuationKerning",
    "characterSpacingControl", "printTwoOnOne", "strictFirstAndLastChars",
    "noLineBreaksAfter", "noLineBreaksBefore", "savePreviewPicture",
    "doNotValidateAgainstSchema", "saveInvalidXml", "ignoreMixedContent",
    "alwaysShowPlaceholderText", "doNotDemarcateInvalidXml",
    "saveXmlDataOnly", "useXSLTWhenSaving", "saveThroughXslt",
    "showXMLTags", "alwaysMergeEmptyNamespace", "updateFields", "hdrShapeDefaults",
    "footnotePr", "endnotePr", "compat", "docVars", "rsids", "mathPr",
    "attachedSchema", "themeFontLang", "clrSchemeMapping",
    "doNotIncludeSubdocsInStats", "doNotAutoCompressPictures", "forceUpgrade",
    "captions", "readModeInkLockDown", "smartTagType", "schemaLibrary",
    "shapeDefaults", "doNotEmbedSmartTags", "decimalSymbol", "listSeparator",
]


def ensure_child_in_order(parent: etree._Element, child: etree._Element,
                          order: List[str], *, replace: bool = True) -> etree._Element:
    """Insert ``child`` into ``parent`` at its schema position."""
    name = localname(child.tag)
    existing = None
    for c in parent:
        if isinstance(c.tag, str) and c.tag == child.tag:
            existing = c
            break
    if existing is not None:
        if not replace:
            return existing
        parent.replace(existing, child)
        return child
    rank = {n: i for i, n in enumerate(order)}
    mine = rank.get(name, len(order))
    insert_at = len(parent)
    for i, c in enumerate(parent):
        if not isinstance(c.tag, str):
            continue
        ln = localname(c.tag)
        if ln in rank and rank[ln] > mine:
            insert_at = i
            break
    parent.insert(insert_at, child)
    return child


def parse_xml(data: Union[bytes, str]) -> etree._Element:
    parser = etree.XMLParser(remove_blank_text=False, resolve_entities=False,
                             huge_tree=True, recover=False)
    if isinstance(data, str):
        data = data.encode("utf-8")
    return etree.fromstring(data, parser)


def serialize_xml(root: etree._Element, *, declaration: bool = True) -> bytes:
    return etree.tostring(root, xml_declaration=declaration, encoding="UTF-8",
                          standalone=True)


# --- content types -----------------------------------------------------------
class ContentTypes:
    def __init__(self, package: "Package"):
        self.package = package
        self._root: Optional[etree._Element] = None
        self.dirty = False

    def root(self) -> etree._Element:
        if self._root is None:
            name = "[Content_Types].xml"
            if self.package.has(name):
                self._root = self.package.root_raw(name)
            else:
                self._root = etree.Element(clark(CT, "Types"), nsmap={None: CT})
                self.dirty = True
        return self._root

    def ensure_default(self, ext: str, content_type: str) -> None:
        ext = ext.lstrip(".").lower()
        root = self.root()
        for el in root.findall(clark(CT, "Default")):
            if (el.get("Extension") or "").lower() == ext:
                return
        el = etree.SubElement(root, clark(CT, "Default"))
        el.set("Extension", ext)
        el.set("ContentType", content_type)
        self.dirty = True

    def ensure_override(self, partname: str, content_type: str) -> None:
        partname = "/" + partname.lstrip("/")
        root = self.root()
        for el in root.findall(clark(CT, "Override")):
            if el.get("PartName") == partname:
                el.set("ContentType", content_type)
                self.dirty = True
                return
        el = etree.SubElement(root, clark(CT, "Override"))
        el.set("PartName", partname)
        el.set("ContentType", content_type)
        self.dirty = True

    def remove_override(self, partname: str) -> bool:
        partname = "/" + partname.lstrip("/")
        root = self.root()
        for el in list(root.findall(clark(CT, "Override"))):
            if el.get("PartName") == partname:
                root.remove(el)
                self.dirty = True
                return True
        return False

    def defaults(self) -> Dict[str, str]:
        return {(el.get("Extension") or "").lower(): el.get("ContentType") or ""
                for el in self.root().findall(clark(CT, "Default"))}

    def overrides(self) -> Dict[str, str]:
        return {el.get("PartName") or "": el.get("ContentType") or ""
                for el in self.root().findall(clark(CT, "Override"))}

    def content_type(self, partname: str) -> Optional[str]:
        key = "/" + partname.lstrip("/")
        ov = self.overrides()
        if key in ov:
            return ov[key]
        ext = posixpath.splitext(partname)[1].lstrip(".").lower()
        return self.defaults().get(ext)

    def flush(self) -> None:
        if self.dirty and self._root is not None:
            self.package.put_root_raw("[Content_Types].xml", self._root)
            self.dirty = False


# --- relationships -----------------------------------------------------------
class Relationships:
    def __init__(self, package: "Package", source_part: str):
        self.package = package
        self.source_part = source_part
        self.name = rels_part_name(source_part)
        self._root: Optional[etree._Element] = None
        self.dirty = False

    def root(self) -> etree._Element:
        if self._root is None:
            if self.package.has(self.name):
                self._root = self.package.root_raw(self.name)
            else:
                self._root = etree.Element(clark(PR, "Relationships"), nsmap={None: PR})
                self.dirty = True
        return self._root

    def items(self) -> List[Dict[str, str]]:
        out = []
        for el in self.root().findall(clark(PR, "Relationship")):
            out.append({
                "id": el.get("Id") or "",
                "type": el.get("Type") or "",
                "target": el.get("Target") or "",
                "target_mode": el.get("TargetMode") or "",
            })
        return out

    def next_rid(self) -> str:
        used = set()
        for it in self.items():
            m = re.fullmatch(r"rId(\d+)", it["id"])
            if m:
                used.add(int(m.group(1)))
        n = 1
        while n in used:
            n += 1
        return f"rId{n}"

    def add(self, type_: str, target: str, target_mode: Optional[str] = None,
            rid: Optional[str] = None) -> str:
        root = self.root()
        rid = rid or self.next_rid()
        el = etree.SubElement(root, clark(PR, "Relationship"))
        el.set("Id", rid)
        el.set("Type", type_)
        el.set("Target", target)
        if target_mode:
            el.set("TargetMode", target_mode)
        self.dirty = True
        return rid

    def ensure(self, type_: str, target: str, target_mode: Optional[str] = None) -> str:
        for it in self.items():
            if it["type"] == type_ and it["target"] == target and (it["target_mode"] or "") == (target_mode or ""):
                return it["id"]
        return self.add(type_, target, target_mode)

    def ensure_part_rel(self, type_: str, target_part: str) -> str:
        rel_target = relative_target(self.source_part, target_part)
        return self.ensure(type_, rel_target)

    def find(self, type_: Optional[str] = None, target: Optional[str] = None) -> List[Dict[str, str]]:
        out = []
        for it in self.items():
            if type_ is not None and it["type"] != type_:
                continue
            if target is not None and it["target"] != target:
                continue
            out.append(it)
        return out

    def resolve_part(self, rid: str) -> Optional[str]:
        for it in self.items():
            if it["id"] == rid:
                if it["target_mode"] == "External":
                    return None
                return resolve_part(self.source_part, it["target"])
        return None

    def part_target(self, part: str) -> Optional[Dict[str, str]]:
        for it in self.items():
            if it["target_mode"] == "External":
                continue
            if resolve_part(self.source_part, it["target"]) == part:
                return it
        return None

    def remove(self, rid: str) -> bool:
        root = self.root()
        for el in list(root.findall(clark(PR, "Relationship"))):
            if el.get("Id") == rid:
                root.remove(el)
                self.dirty = True
                return True
        return False

    def remove_part(self, target_part: str) -> int:
        root = self.root()
        removed = 0
        for el in list(root.findall(clark(PR, "Relationship"))):
            if el.get("TargetMode") == "External":
                continue
            if resolve_part(self.source_part, el.get("Target") or "") == target_part:
                root.remove(el)
                removed += 1
        if removed:
            self.dirty = True
        return removed

    def flush(self) -> None:
        if self.dirty and self._root is not None:
            self.package.put_root_raw(self.name, self._root)
            self.dirty = False


# --- package -----------------------------------------------------------------
class Package:
    def __init__(self, source: Optional[Union[str, bytes, "Package"]] = None):
        self.files: Dict[str, bytes] = {}
        self._trees: Dict[str, etree._Element] = {}
        self._dirty: set = set()
        self._content_types: Optional[ContentTypes] = None
        self._rels: Dict[str, Relationships] = {}
        self.order: List[str] = []
        if isinstance(source, Package):
            self.files = dict(source.files)
            self.order = list(source.order)
            for name, root in source._trees.items():
                self._trees[name] = etree.fromstring(etree.tostring(root))
            self._dirty = set(source._dirty)
        elif isinstance(source, (bytes, bytearray)):
            self.load_bytes(bytes(source))
        elif isinstance(source, (str, os.PathLike)):
            self.load(os.fspath(source))

    def load(self, path: str) -> "Package":
        with open(path, "rb") as fh:
            data = fh.read()
        return self.load_bytes(data)

    def load_bytes(self, data: bytes) -> "Package":
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                self.files[info.filename] = zf.read(info.filename)
                self.order.append(info.filename)
        return self

    def names(self) -> List[str]:
        return list(self.files)

    def has(self, name: str) -> bool:
        return name in self.files

    def read_bytes(self, name: str) -> bytes:
        if name in self._dirty and name in self._trees:
            return serialize_xml(self._trees[name])
        return self.files[name]

    def write_bytes(self, name: str, data: bytes) -> None:
        self.files[name] = bytes(data)
        self._trees.pop(name, None)
        self._dirty.discard(name)
        if name not in self.order:
            self.order.append(name)

    def remove(self, name: str) -> bool:
        if name not in self.files:
            return False
        del self.files[name]
        self._trees.pop(name, None)
        self._dirty.discard(name)
        if name in self.order:
            self.order.remove(name)
        return True

    def root_raw(self, name: str) -> etree._Element:
        """Parse a part without caching (used by ContentTypes/Relationships)."""
        return parse_xml(self.read_bytes(name))

    def put_root_raw(self, name: str, root: etree._Element) -> None:
        self._trees[name] = root
        self._dirty.add(name)
        if name not in self.files:
            self.files[name] = b""
        if name not in self.order:
            self.order.append(name)

    def root(self, name: str) -> etree._Element:
        if name not in self._trees:
            if name not in self.files:
                raise KeyError(name)
            self._trees[name] = parse_xml(self.files[name])
        return self._trees[name]

    def put_root(self, name: str, root: Optional[etree._Element] = None) -> None:
        if root is not None:
            self._trees[name] = root
        if name not in self.files:
            self.files[name] = b""
        self._dirty.add(name)
        if name not in self.order:
            self.order.append(name)

    def touch(self, name: str) -> None:
        if name in self._trees:
            self._dirty.add(name)

    def content_types(self) -> ContentTypes:
        if self._content_types is None:
            self._content_types = ContentTypes(self)
        return self._content_types

    def rels(self, source_part: str) -> Relationships:
        key = source_part or ""
        if key not in self._rels:
            self._rels[key] = Relationships(self, key)
        return self._rels[key]

    def next_free_name(self, pattern: str, start: int = 1) -> str:
        n = start
        while True:
            cand = pattern.format(n=n)
            if not self.has(cand):
                return cand
            n += 1

    def flush(self) -> None:
        for rel in self._rels.values():
            rel.flush()
        if self._content_types is not None:
            self._content_types.flush()
        for name in list(self._dirty):
            if name in self._trees:
                self.files[name] = serialize_xml(self._trees[name])
        self._dirty.clear()

    def save(self, path: Optional[str] = None) -> bytes:
        self.flush()
        names = list(self.order)
        for name in self.files:
            if name not in names:
                names.append(name)
        names = [n for n in names if n in self.files]
        if "[Content_Types].xml" in names:
            names.remove("[Content_Types].xml")
            names.insert(0, "[Content_Types].xml")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for name in names:
                info = zipfile.ZipInfo(name, date_time=(2000, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o600 << 16
                zf.writestr(info, self.files[name])
        data = buf.getvalue()
        if path:
            with open(path, "wb") as fh:
                fh.write(data)
        return data

    def validate(self) -> Dict[str, object]:
        issues: List[str] = []
        if "[Content_Types].xml" not in self.files:
            issues.append("missing [Content_Types].xml")
        ct = self.content_types()
        for partname in ct.overrides():
            if partname.lstrip("/") not in self.files:
                issues.append(f"content-type override for missing part {partname}")
        for name in self.files:
            if name.endswith(".rels"):
                try:
                    rels = Relationships(self, source_from_rels(name) or "")
                    for it in rels.items():
                        if it["target_mode"] == "External":
                            continue
                        target = resolve_part(source_from_rels(name) or "", it["target"])
                        if target not in self.files:
                            issues.append(f"{name}: relationship {it['id']} target missing: {it['target']}")
                except Exception as exc:  # noqa: BLE001
                    issues.append(f"{name}: unreadable relationships ({exc})")
            elif name.endswith(".xml") or name.endswith(".svg"):
                if name in self._trees:
                    continue
                try:
                    parse_xml(self.files[name])
                except Exception as exc:  # noqa: BLE001
                    issues.append(f"{name}: XML parse error ({exc})")
        return {"ok": not issues, "issues": issues}


def open_package(source: Union[str, bytes, Package]) -> Package:
    if isinstance(source, Package):
        return source
    if isinstance(source, bytes):
        return Package(source)
    return Package(source)


# --- content traversal -------------------------------------------------------
def choose_mce_branch(alt: etree._Element) -> Optional[etree._Element]:
    fallback = None
    for ch in alt:
        if not isinstance(ch.tag, str):
            continue
        ln = localname(ch.tag)
        if ln == "Choice":
            req = (ch.get("Requires") or "").split()
            if all(tok in UNDERSTOOD_REQUIRES for tok in req):
                return ch
        elif ln == "Fallback":
            fallback = ch
    return fallback


def _walk_visible(el: etree._Element) -> Iterator[etree._Element]:
    for ch in el:
        if not isinstance(ch.tag, str):
            continue
        if ch.tag == mc("AlternateContent"):
            branch = choose_mce_branch(ch)
            if branch is not None:
                yield branch
                yield from _walk_visible(branch)
            continue
        yield ch
        yield from _walk_visible(ch)


def iter_visible(root: etree._Element) -> Iterator[etree._Element]:
    """Iterate elements in display order, taking one mc:AlternateContent branch."""
    yield root
    yield from _walk_visible(root)


def iter_visible_descendants(root: etree._Element, tag: Optional[str] = None) -> Iterator[etree._Element]:
    for el in iter_visible(root):
        if el is root:
            continue
        if tag is None or el.tag == tag:
            yield el


def nearest(el: Optional[etree._Element], tag: str) -> Optional[etree._Element]:
    cur = el
    while cur is not None:
        if isinstance(cur.tag, str) and cur.tag == tag:
            return cur
        cur = cur.getparent()
    return None


def nearest_paragraph(el: Optional[etree._Element], host: str = "docx") -> Optional[etree._Element]:
    return nearest(el, w("p") if host == "docx" else a("p"))


def is_in_deleted(el: etree._Element) -> bool:
    cur = el.getparent()
    while cur is not None and isinstance(cur.tag, str):
        if cur.tag in (w("del"), w("moveFrom")):
            return True
        cur = cur.getparent()
    return False


def text_content(el: etree._Element) -> str:
    parts: List[str] = []
    for node in el.iter():
        if isinstance(node.tag, str) and localname(node.tag) in ("t",):
            parts.append(node.text or "")
    return "".join(parts)


def detect_host(pkg: Package) -> str:
    if pkg.has("word/document.xml"):
        return "docx"
    if pkg.has("ppt/presentation.xml"):
        return "pptx"
    raise PackageError("package has neither word/document.xml nor ppt/presentation.xml")


# --- story / slide order ----------------------------------------------------
def word_story_parts(pkg: Package) -> List[str]:
    """Word stories in the order used for numbering: body, headers/footers, notes."""
    parts: List[str] = []
    if pkg.has("word/document.xml"):
        parts.append("word/document.xml")
    def natural(name: str) -> Tuple[str, int, str]:
        m = re.search(r"(\d+)\.xml$", name)
        return (re.sub(r"\d+", "", posixpath.basename(name)), int(m.group(1)) if m else 0, name)
    for prefix in ("word/header", "word/footer"):
        cands = sorted((n for n in pkg.names()
                        if n.startswith(prefix) and n.endswith(".xml") and "/_rels/" not in n),
                       key=natural)
        parts.extend(cands)
    for name in ("word/footnotes.xml", "word/endnotes.xml", "word/comments.xml"):
        if pkg.has(name):
            parts.append(name)
    return parts


def pptx_slide_parts(pkg: Package, *, include_notes: bool = False) -> List[str]:
    """Slide parts in presentation order (falls back to name order)."""
    out: List[str] = []
    if pkg.has("ppt/presentation.xml"):
        pres = pkg.root("ppt/presentation.xml")
        rels = pkg.rels("ppt/presentation.xml")
        lst = pres.find(p("sldIdLst"))
        if lst is not None:
            for sld in lst.findall(p("sldId")):
                rid = sld.get(rq("id"))
                if not rid:
                    continue
                target = rels.resolve_part(rid)
                if target and pkg.has(target) and target not in out:
                    out.append(target)
    if not out:
        def natural(name: str) -> Tuple[int, str]:
            mm = re.search(r"(\d+)\.xml$", name)
            return (int(mm.group(1)) if mm else 0, name)
        out = sorted((n for n in pkg.names()
                      if n.startswith("ppt/slides/slide") and n.endswith(".xml")
                      and "/_rels/" not in n), key=natural)
    if include_notes:
        for slide in list(out):
            for it in pkg.rels(slide).items():
                if it["type"] == RT_NOTES_SLIDE:
                    target = pkg.rels(slide).resolve_part(it["id"])
                    if target and pkg.has(target) and target not in out:
                        out.append(target)
    return out


def word_media_rel(pkg: Package, part: str, rid: str) -> Optional[str]:
    return pkg.rels(part).resolve_part(rid)


def ensure_settings_compat_mode(pkg: Package, mode: int = 15) -> bool:
    """Set ``w:compatibilityMode`` in ``word/settings.xml``; returns True if changed."""
    name = "word/settings.xml"
    if not pkg.has(name):
        root = etree.Element(w("settings"), nsmap={"w": W})
        pkg.put_root(name, root)
        rels = pkg.rels("word/document.xml")
        rels.ensure_part_rel("http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings", name)
        ct = pkg.content_types()
        ct.ensure_override("/" + name, "application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml")
    root = pkg.root(name)
    compat = root.find(w("compat"))
    if compat is None:
        compat = etree.Element(w("compat"))
        ensure_child_in_order(root, compat, W_SETTINGS_ORDER)
    for setting in compat.findall(w("compatSetting")):
        if (setting.get(w("name")) or "").lower() == "compatibilitymode":
            if setting.get(w("val")) == str(mode):
                return False
            setting.set(w("val"), str(mode))
            pkg.touch(name)
            return True
    setting = etree.Element(w("compatSetting"))
    setting.set(w("name"), "compatibilityMode")
    setting.set(w("uri"), "http://schemas.microsoft.com/office/word")
    setting.set(w("val"), str(mode))
    compat.append(setting)
    pkg.touch(name)
    return True


def compatibility_mode(pkg: Package) -> Optional[int]:
    name = "word/settings.xml"
    if not pkg.has(name):
        return None
    root = pkg.root(name)
    compat = root.find(w("compat"))
    if compat is None:
        return None
    for setting in compat.findall(w("compatSetting")):
        if (setting.get(w("name")) or "").lower() == "compatibilitymode":
            try:
                return int(setting.get(w("val")) or "0")
            except ValueError:
                return None
    return None
