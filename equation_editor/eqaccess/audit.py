"""Accessibility and structural checks for Formularly equation output.

The checks cover the parts a screen reader depends on: MathML Core
conformance and ``alttext``, SVG name/description/ARIA wiring, HTML image
and MathML labelling, and the OOXML picture properties (``wp:docPr``,
``pic:cNvPr``, ``p:cNvPr``, VML ``alt``/``o:title``) of Word and PowerPoint
packages.  Every check returns a deterministic report.
"""
from __future__ import annotations

import io
import json
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from . import ast as A
from . import mathml as M
from . import speech as S
from .a11y import accessible_name

OOXML_ALT_LIMIT = 255

_CORE_GLOBAL_ATTRS = frozenset((
    "autofocus", "class", "dir", "displaystyle", "id", "mathbackground", "mathcolor",
    "mathsize", "nonce", "scriptlevel", "style", "tabindex",
))
_CORE_ELEMENT_ATTRS = {
    "math": frozenset(("display", "alttext")),
    "mfrac": frozenset(("linethickness",)),
    "mo": frozenset(("form", "fence", "separator", "lspace", "rspace", "stretchy",
                     "symmetric", "maxsize", "minsize", "largeop", "movablelimits")),
    "munder": frozenset(("accentunder",)),
    "mover": frozenset(("accent",)),
    "munderover": frozenset(("accent", "accentunder")),
    "mpadded": frozenset(("width", "height", "depth", "lspace", "voffset")),
    "mspace": frozenset(("width", "height", "depth")),
    "mtd": frozenset(("columnspan", "rowspan")),
    "annotation": frozenset(("encoding",)),
    "annotation-xml": frozenset(("encoding",)),
    "maction": frozenset(("actiontype", "selection")),
    "mi": frozenset(("mathvariant",)),
}

_DOCTYPE_RE = re.compile(r"<!\s*(DOCTYPE|ENTITY)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Finding:
    severity: str
    code: str
    message: str
    part: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"severity": self.severity, "code": self.code, "message": self.message}
        if self.part:
            out["part"] = self.part
        return out


@dataclass
class AuditReport:
    source: str = ""
    findings: List[Finding] = field(default_factory=list)
    stats: Dict[str, int] = field(default_factory=dict)

    def add(self, severity: str, code: str, message: str, part: Optional[str] = None) -> None:
        self.findings.append(Finding(severity, code, message, part))

    def error(self, code: str, message: str, part: Optional[str] = None) -> None:
        self.add("error", code, message, part)

    def warning(self, code: str, message: str, part: Optional[str] = None) -> None:
        self.add("warning", code, message, part)

    def bump(self, key: str, amount: int = 1) -> None:
        self.stats[key] = self.stats.get(key, 0) + amount

    @property
    def errors(self) -> List[Finding]:
        return [f for f in self.findings if f.severity == "error"]

    @property
    def warnings(self) -> List[Finding]:
        return [f for f in self.findings if f.severity == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def extend(self, other: "AuditReport") -> None:
        self.findings.extend(other.findings)
        for key, value in other.stats.items():
            self.bump(key, value)

    def to_dict(self) -> Dict[str, Any]:
        ordered = sorted(self.findings, key=lambda f: (f.part or "", f.code, f.message, f.severity))
        summary: Dict[str, Any] = {
            "errors": len(self.errors),
            "warnings": len(self.warnings),
        }
        summary.update({k: self.stats[k] for k in sorted(self.stats)})
        return {
            "ok": self.ok,
            "source": self.source,
            "summary": summary,
            "findings": [f.to_dict() for f in ordered],
        }

    def format_text(self) -> str:
        lines = []
        status = "OK" if self.ok else "FAILED"
        lines.append(f"{status}: {self.source or 'input'} "
                     f"({len(self.errors)} errors, {len(self.warnings)} warnings)")
        extra = ", ".join(f"{k}={self.stats[k]}" for k in sorted(self.stats))
        if extra:
            lines.append(f"  {extra}")
        for f in sorted(self.findings, key=lambda f: (f.part or "", f.code, f.message, f.severity)):
            part = f"{f.part}: " if f.part else ""
            lines.append(f"  [{f.severity}] {f.code}: {part}{f.message}")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# MathML
# ---------------------------------------------------------------------------

def _local(tag: Any) -> str:
    text = str(tag or "")
    if "}" in text:
        return text.rsplit("}", 1)[1]
    if ":" in text:
        return text.rsplit(":", 1)[1]
    return text


def _attr(el: ET.Element, name: str) -> Optional[str]:
    for key, value in el.attrib.items():
        if _local(key) == name:
            return value
    return None


def _parse_xml(data: Any, report: AuditReport, part: Optional[str] = None) -> Optional[ET.Element]:
    if isinstance(data, ET.Element):
        return data
    try:
        if isinstance(data, (bytes, bytearray)):
            text = bytes(data).decode("utf-8-sig")
        else:
            text = str(data)
    except Exception as exc:  # pragma: no cover - defensive
        report.error("xml.decode", f"cannot decode XML: {exc}", part)
        return None
    if _DOCTYPE_RE.search(text):
        report.error("xml.doctype", "DOCTYPE and ENTITY declarations are not accepted", part)
        return None
    try:
        return ET.fromstring(text)
    except ET.ParseError as exc:
        report.error("xml.parse", f"invalid XML: {exc}", part)
        return None


def audit_mathml(source: Any, *, require_alttext: bool = True,
                 require_semantics: bool = False) -> AuditReport:
    """Check a MathML document (or AST serialised to MathML Core)."""
    report = AuditReport(source="mathml")
    if isinstance(source, (dict, list)):
        doc = A.normalize_math(source)
        alt = accessible_name(doc, style="spoken", max_len=None)
        text = M.to_mathml(doc, mode="core", semantics=True, alttext=alt)
    elif isinstance(source, ET.Element):
        text = source
    else:
        text = source
    root = _parse_xml(text, report)
    if root is None:
        return report
    if _local(root.tag) != "math":
        report.error("mathml.root", f"root element is <{_local(root.tag)}>, expected <math>")
        return report
    if not str(root.tag).startswith("{" + M.MATHML_NS + "}"):
        report.warning("mathml.namespace", "root element has no MathML namespace declaration")
    display = _attr(root, "display")
    if display is None:
        report.warning("mathml.missing-display", "<math> has no display attribute")
    elif display.lower() not in ("block", "inline"):
        report.error("mathml.invalid-display", f"display must be block or inline, got {display!r}")
    alttext = (_attr(root, "alttext") or "").strip()
    if require_alttext and not alttext:
        report.error("mathml.missing-alttext", "<math> is missing a non-empty alttext attribute")
    report.stats["alttext_chars"] = len(alttext)
    ids: Dict[str, int] = {}
    elements = 0
    annotations = 0
    semantics_count = 0
    for el in root.iter():
        name = _local(el.tag)
        elements += 1
        if name not in M.CORE_ELEMENTS:
            report.error("mathml.unknown-element", f"<{name}> is not a MathML Core element")
        if name == "annotation":
            annotations += 1
            encoding = (_attr(el, "encoding") or "").strip()
            if not encoding:
                report.error("mathml.annotation-encoding", "<annotation> has no encoding attribute")
            elif "equation-editor+json" in encoding.lower() or "formularly" in encoding.lower():
                payload = "".join(el.itertext()).strip()
                try:
                    json.loads(payload)
                except ValueError as exc:
                    report.error("mathml.annotation-json", f"annotation payload is not valid JSON: {exc}")
        if name == "semantics":
            semantics_count += 1
            kids = [c for c in list(el) if isinstance(c.tag, str)]
            if not any(_local(c.tag) not in ("annotation", "annotation-xml") for c in kids):
                report.error("mathml.empty-semantics", "<semantics> has no presentation expression")
        allowed = set(_CORE_GLOBAL_ATTRS) | set(_CORE_ELEMENT_ATTRS.get(name, ()))
        for raw_key, raw_value in el.attrib.items():
            key = _local(raw_key)
            if key.startswith("data-") or key.startswith("aria-") or key == "role":
                continue
            if key == "xmlns" or raw_key.startswith("{"):
                continue
            if name == "mi" and key == "mathvariant":
                if (raw_value or "").strip().lower() != "normal":
                    report.error("mathml.legacy-mathvariant",
                                 f"mathvariant={raw_value!r} on <mi> is not MathML Core "
                                 "(use Unicode mathematical alphanumerics)")
                continue
            if key not in allowed:
                report.error("mathml.unknown-attribute",
                             f"attribute {key!r} is not allowed on <{name}> in MathML Core")
        if name in ("mi", "mn", "mo", "mtext", "ms"):
            if not "".join(el.itertext()).strip():
                report.warning("mathml.empty-token", f"empty <{name}> token")
        el_id = _attr(el, "id")
        if el_id:
            ids[el_id] = ids.get(el_id, 0) + 1
    for el_id, count in sorted(ids.items()):
        if count > 1:
            report.error("mathml.duplicate-id", f"id {el_id!r} is used {count} times")
    if require_semantics and semantics_count == 0:
        report.error("mathml.missing-semantics", "no <semantics> with a lossless annotation")
    report.stats["elements"] = elements
    report.stats["annotations"] = annotations
    return report


# ---------------------------------------------------------------------------
# SVG
# ---------------------------------------------------------------------------

def _itertext(el: ET.Element) -> str:
    return S.collapse("".join(el.itertext()))


def audit_svg(source: Any, *, require_description: bool = True,
              require_role: bool = True) -> AuditReport:
    report = AuditReport(source="svg")
    root = _parse_xml(source, report)
    if root is None:
        return report
    if _local(root.tag) != "svg":
        report.error("svg.root", f"root element is <{_local(root.tag)}>, expected <svg>")
        return report
    role = (_attr(root, "role") or "").strip()
    if not role:
        if require_role:
            report.error("svg.missing-role", "root <svg> has no role attribute (expected role=\"img\")")
    elif role not in ("img", "math"):
        report.error("svg.invalid-role", f"root <svg> role is {role!r}, expected img or math")
    if (_attr(root, "aria-hidden") or "").strip().lower() == "true":
        report.error("svg.aria-hidden", "equation <svg> is marked aria-hidden=\"true\"")
    ids: Dict[str, ET.Element] = {}
    duplicate_ids: Dict[str, int] = {}
    for el in root.iter():
        el_id = _attr(el, "id")
        if el_id:
            if el_id in ids:
                duplicate_ids[el_id] = duplicate_ids.get(el_id, 1) + 1
            else:
                ids[el_id] = el
    for el_id, count in sorted(duplicate_ids.items()):
        report.error("svg.duplicate-id", f"id {el_id!r} is used {count} times")
    title_els = [el for el in root.iter() if _local(el.tag) == "title"]
    desc_els = [el for el in root.iter() if _local(el.tag) == "desc"]
    title_text = next((_itertext(el) for el in title_els if _itertext(el)), "")
    desc_text = next((_itertext(el) for el in desc_els if _itertext(el)), "")
    aria_label = (_attr(root, "aria-label") or "").strip()
    labelledby = (_attr(root, "aria-labelledby") or "").strip()
    describedby = (_attr(root, "aria-describedby") or "").strip()

    def referenced_text(id_list: str) -> str:
        chunks = []
        for ref in id_list.split():
            el = ids.get(ref)
            if el is None:
                report.error("svg.aria-dangling", f"ARIA reference {ref!r} does not match an element id")
                continue
            text = _itertext(el)
            if not text and _local(el.tag) == "svg":
                text = (_attr(el, "aria-label") or "").strip()
            if not text:
                report.error("svg.aria-empty", f"ARIA reference {ref!r} points to an empty element")
            else:
                chunks.append(text)
        return " ".join(chunks).strip()

    labelled_text = referenced_text(labelledby) if labelledby else ""
    described_text = referenced_text(describedby) if describedby else ""
    name = title_text or aria_label or labelled_text
    description = desc_text or described_text
    if not name:
        report.error("svg.missing-name", "SVG has no non-empty <title>, aria-label or aria-labelledby")
    if require_description and not description:
        report.error("svg.missing-description", "SVG has no non-empty <desc> or aria-describedby")
    if not labelledby and not aria_label and title_text:
        report.warning("svg.no-aria-label", "SVG has a <title> but no aria-labelledby/aria-label")
    # <title>/<desc> should lead the SVG children
    kids = [c for c in list(root) if isinstance(c.tag, str)]
    if title_els:
        first_title_index = next((i for i, c in enumerate(kids) if _local(c.tag) == "title"), None)
        if first_title_index is not None and first_title_index > 1:
            report.warning("svg.title-order", "<title> should be among the first children of <svg>")
        if len(title_els) > 1:
            report.warning("svg.multiple-titles", "SVG has more than one <title>")
    report.stats["title_chars"] = len(title_text)
    report.stats["desc_chars"] = len(desc_text)
    return report


# ---------------------------------------------------------------------------
# HTML fragments
# ---------------------------------------------------------------------------

_VOID_TAGS = frozenset(("area", "base", "br", "col", "embed", "hr", "img", "input", "link",
                        "meta", "param", "source", "track", "wbr"))


class _FragmentParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.elements: List[Dict[str, Any]] = []
        self.stack: List[int] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        record = {"tag": tag.lower(), "attrs": {k.lower(): (v or "") for k, v in attrs},
                  "text": [], "parent": self.stack[-1] if self.stack else None}
        index = len(self.elements)
        self.elements.append(record)
        if tag.lower() not in _VOID_TAGS:
            self.stack.append(index)

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        record = {"tag": tag.lower(), "attrs": {k.lower(): (v or "") for k, v in attrs},
                  "text": [], "parent": self.stack[-1] if self.stack else None}
        self.elements.append(record)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        for pos in range(len(self.stack) - 1, -1, -1):
            if self.elements[self.stack[pos]]["tag"] == tag:
                del self.stack[pos:]
                break

    def handle_data(self, data: str) -> None:
        for index in self.stack:
            self.elements[index]["text"].append(data)


def audit_html(source: str, *, require_alttext: bool = True) -> AuditReport:
    report = AuditReport(source="html")
    parser = _FragmentParser()
    try:
        parser.feed(str(source))
        parser.close()
    except Exception as exc:  # pragma: no cover - html.parser is lenient
        report.error("html.parse", f"cannot parse HTML fragment: {exc}")
        return report
    elements = parser.elements

    def text_of(index: int) -> str:
        return S.collapse("".join(elements[index]["text"]))

    def descendants(index: int) -> Iterator[int]:
        for j, el in enumerate(elements):
            parent = el.get("parent")
            while parent is not None:
                if parent == index:
                    yield j
                    break
                parent = elements[parent].get("parent")

    for index, el in enumerate(elements):
        tag = el["tag"]
        attrs = el["attrs"]
        text = text_of(index)
        if tag == "img":
            role = (attrs.get("role") or "").lower()
            if (attrs.get("aria-hidden") or "").lower() == "true" or role == "presentation":
                continue
            alt = (attrs.get("alt") or "").strip()
            if "alt" not in attrs or not alt:
                report.error("html.img-missing-alt", "<img> has no non-empty alt attribute")
            if "src" not in attrs or not attrs.get("src", "").strip():
                report.error("html.img-missing-src", "<img> has no src attribute")
        if tag == "svg":
            title = ""
            desc = ""
            for child in descendants(index):
                if elements[child]["tag"] == "title" and not title:
                    title = text_of(child)
                elif elements[child]["tag"] == "desc" and not desc:
                    desc = text_of(child)
            aria_label = (attrs.get("aria-label") or "").strip()
            if not (title or aria_label):
                report.error("html.svg-missing-name", "<svg> has no <title> or aria-label")
            if not (desc or (attrs.get("aria-describedby") or "").strip()):
                report.error("html.svg-missing-description", "<svg> has no <desc>")
            if (attrs.get("aria-hidden") or "").lower() == "true":
                report.error("html.svg-aria-hidden", "equation <svg> is aria-hidden")
        if (attrs.get("role") or "").lower() == "math":
            has_math_child = any(elements[j]["tag"] == "math" for j in descendants(index))
            if not (attrs.get("aria-label") or "").strip() and not has_math_child:
                report.error("html.math-missing-name", "role=\"math\" element has no aria-label or MathML child")
        if tag == "math" and require_alttext:
            if not (attrs.get("alttext") or "").strip():
                report.warning("html.math-missing-alttext", "<math> has no alttext attribute")
        if tag in ("button", "a"):
            name = text or (attrs.get("aria-label") or "").strip() or (attrs.get("title") or "").strip()
            has_img_alt = any(elements[j]["tag"] == "img" and (elements[j]["attrs"].get("alt") or "").strip()
                              for j in descendants(index))
            if not name and not has_img_alt:
                report.error("html.control-missing-name", f"<{tag}> has no accessible name")
    report.stats["elements"] = len(elements)
    return report


# ---------------------------------------------------------------------------
# OOXML packages (.docx / .pptx)
# ---------------------------------------------------------------------------

def _descendants(el: ET.Element) -> Iterator[ET.Element]:
    for child in list(el):
        if isinstance(child.tag, str):
            yield child
            yield from _descendants(child)


def _first_descendant(el: ET.Element, name: str) -> Optional[ET.Element]:
    return next((c for c in _descendants(el) if _local(c.tag) == name), None)


def _all_descendants(el: ET.Element, name: str) -> List[ET.Element]:
    return [c for c in _descendants(el) if _local(c.tag) == name]


def _rels_part_for(part: str) -> str:
    directory, filename = posixpath.split(part)
    return posixpath.join(directory, "_rels", filename + ".rels")


def _load_rels(zf: zipfile.ZipFile, names: set, part: str, report: AuditReport) -> Dict[str, str]:
    rels_part = _rels_part_for(part)
    if rels_part not in names:
        return {}
    try:
        root = ET.fromstring(zf.read(rels_part))
    except ET.ParseError as exc:
        report.error("ooxml.invalid-rels", f"invalid relationships XML: {exc}", rels_part)
        return {}
    base = posixpath.dirname(part)
    out: Dict[str, str] = {}
    for rel in root:
        if _local(rel.tag) != "Relationship":
            continue
        rid = _attr(rel, "Id") or ""
        target = _attr(rel, "Target") or ""
        mode = (_attr(rel, "TargetMode") or "").lower()
        if mode == "external":
            out[rid] = target
            continue
        if target.startswith("/"):
            resolved = target.lstrip("/")
        else:
            resolved = posixpath.normpath(posixpath.join(base, target))
        out[rid] = resolved
    return out


def _resolve_ref(ref: Optional[str], rels: Dict[str, str], names: set, part: str,
                 report: AuditReport, what: str) -> None:
    if not ref:
        return
    target = rels.get(ref)
    if target is None:
        report.error("ooxml.missing-relationship", f"{what} references relationship {ref!r} that is not defined", part)
        return
    if target.startswith(("http://", "https://", "mailto:", "file:", "../")) or target.startswith("//"):
        return
    if target not in names:
        report.error("ooxml.dangling-relationship",
                     f"{what} relationship {ref!r} targets missing part {target!r}", part)


def _looks_like_equation_name(name: str, descr: str) -> bool:
    text = f"{name} {descr}".lower()
    return "formularly" in text or "equation" in text


def _is_equation_uri(uri: str) -> bool:
    return "formularly" in (uri or "").lower()


def _media_looks_equation(target: str) -> bool:
    text = (target or "").lower()
    if "formularly" in text or "equation" in text:
        return True
    return bool(re.search(r"(^|/)(eq|equation)[_-]", text))


def _audit_docx_part(part: str, root: ET.Element, rels: Dict[str, str], names: set,
                     report: AuditReport, all_pictures: bool) -> None:
    # Drawings (DrawingML) and VML objects.
    docpr_ids: Dict[str, int] = {}
    shape_seen = 0
    for el in root.iter():
        name = _local(el.tag)
        if name == "docPr":
            el_id = _attr(el, "id") or ""
            if el_id:
                docpr_ids[el_id] = docpr_ids.get(el_id, 0) + 1
        if name == "drawing":
            shape_seen += 1
            docpr = _first_descendant(el, "docPr")
            cnvpr = _first_descendant(el, "cNvPr")
            refs = []
            is_equation = False
            for node in _descendants(el):
                node_name = _local(node.tag)
                if node_name == "OLEObject":
                    prog = (_attr(node, "ProgID") or _attr(node, "progId") or "").lower()
                    if prog.startswith("formularly"):
                        is_equation = True
                    if _attr(node, "id"):
                        refs.append((_attr(node, "id"), "OLEObject"))
                if node_name in ("blip", "imagedata"):
                    ref = _attr(node, "embed") or _attr(node, "id") or _attr(node, "link")
                    if ref:
                        refs.append((ref, node_name))
                        if _media_looks_equation(rels.get(ref) or ""):
                            is_equation = True
                prog = (_attr(node, "progId") or _attr(node, "ProgID") or "").lower()
                if prog.startswith("formularly"):
                    is_equation = True
                uri = _attr(node, "uri") or ""
                if _is_equation_uri(uri):
                    is_equation = True
            d_name = (_attr(docpr, "name") or "") if docpr is not None else ""
            d_descr = (_attr(docpr, "descr") or "") if docpr is not None else ""
            c_name = (_attr(cnvpr, "name") or "") if cnvpr is not None else ""
            c_descr = (_attr(cnvpr, "descr") or "") if cnvpr is not None else ""
            display_name = d_name or c_name
            display_descr = d_descr or c_descr
            if _looks_like_equation_name(display_name, display_descr):
                is_equation = True
            for ref, what in refs:
                _resolve_ref(ref, rels, names, part, report, f"{part}:{what}")
            if not (is_equation or all_pictures):
                continue
            report.bump("equations" if is_equation else "pictures")
            if not display_name.strip():
                report.error("ooxml.missing-name", "equation drawing has no picture name", part)
            if not display_descr.strip():
                report.error("ooxml.missing-alt-text", "equation drawing has no alt text (wp:docPr/@descr)", part)
            elif len(display_descr) > OOXML_ALT_LIMIT:
                report.warning("ooxml.alt-text-long",
                               f"alt text is {len(display_descr)} characters (limit {OOXML_ALT_LIMIT})", part)
        elif name in ("object", "pict"):
            ole = _first_descendant(el, "OLEObject")
            imagedata = _first_descendant(el, "imagedata")
            if ole is None and imagedata is None:
                continue
            prog = (_attr(ole, "ProgID") or _attr(ole, "progId") or "") if ole is not None else ""
            is_equation = prog.lower().startswith("formularly")
            shape = _first_descendant(el, "shape")
            alt = ""
            if shape is not None:
                alt = _attr(shape, "alt") or ""
            title_attr = ""
            if imagedata is not None:
                title_attr = _attr(imagedata, "title") or ""
            name_attr = ""
            if ole is not None:
                name_attr = _attr(ole, "name") or ""
            if not is_equation and _looks_like_equation_name(name_attr, alt or title_attr):
                is_equation = True
            # Relationship checks for the embedded object and picture.
            if ole is not None and _attr(ole, "id"):
                _resolve_ref(_attr(ole, "id"), rels, names, part, report, f"{part}:OLEObject")
            if imagedata is not None and _attr(imagedata, "id"):
                _resolve_ref(_attr(imagedata, "id"), rels, names, part, report, f"{part}:imagedata")
            if not (is_equation or all_pictures):
                continue
            report.bump("equations" if is_equation else "pictures")
            if not (alt.strip() or title_attr.strip()):
                report.error("ooxml.missing-alt-text",
                             "VML equation object has no alt text (v:shape/@alt or v:imagedata/@o:title)", part)
            if alt and len(alt) > OOXML_ALT_LIMIT:
                report.warning("ooxml.alt-text-long",
                               f"alt text is {len(alt)} characters (limit {OOXML_ALT_LIMIT})", part)
    for el_id, count in sorted(docpr_ids.items()):
        if count > 1:
            report.error("ooxml.duplicate-docpr-id", f"wp:docPr id {el_id!r} is used {count} times", part)
    report.bump("drawings", shape_seen)


def _audit_pptx_part(part: str, root: ET.Element, rels: Dict[str, str], names: set,
                     report: AuditReport, all_pictures: bool) -> None:
    parents: Dict[ET.Element, ET.Element] = {}
    for parent in root.iter():
        for child in list(parent):
            if isinstance(child.tag, str):
                parents[child] = parent
    ids: Dict[str, int] = {}
    shapes = 0
    for el in root.iter():
        name = _local(el.tag)
        if name not in ("pic", "graphicFrame", "sp"):
            continue
        parent = parents.get(el)
        if parent is None or _local(parent.tag) not in ("spTree", "grpSp"):
            continue
        shapes += 1
        cnvpr = None
        for child in list(el):
            if isinstance(child.tag, str) and _local(child.tag).startswith("nv"):
                cnvpr = _first_descendant(child, "cNvPr")
                break
        cname = (_attr(cnvpr, "name") or "") if cnvpr is not None else ""
        cdescr = (_attr(cnvpr, "descr") or "") if cnvpr is not None else ""
        cid = (_attr(cnvpr, "id") or "") if cnvpr is not None else ""
        if cid:
            ids[cid] = ids.get(cid, 0) + 1
        is_equation = False
        refs: List[Tuple[str, str]] = []
        for node in _descendants(el):
            node_name = _local(node.tag)
            if node_name == "oleObj":
                prog = (_attr(node, "progId") or _attr(node, "ProgID") or "").lower()
                if prog.startswith("formularly"):
                    is_equation = True
                if _attr(node, "id"):
                    refs.append((_attr(node, "id"), "oleObj"))
            if node_name == "blip":
                ref = _attr(node, "embed") or _attr(node, "link")
                if ref:
                    refs.append((ref, "blip"))
                    if _media_looks_equation(rels.get(ref) or ""):
                        is_equation = True
            uri = _attr(node, "uri") or ""
            if _is_equation_uri(uri):
                is_equation = True
        if _looks_like_equation_name(cname, cdescr):
            is_equation = True
        for ref, what in refs:
            _resolve_ref(ref, rels, names, part, report, f"{part}:{what}")
        if not (is_equation or all_pictures):
            continue
        report.bump("equations" if is_equation else "pictures")
        if not cname.strip():
            report.error("ooxml.missing-name", "slide shape has no picture name (p:cNvPr/@name)", part)
        if not cdescr.strip():
            report.error("ooxml.missing-alt-text", "slide equation has no alt text (p:cNvPr/@descr)", part)
        elif len(cdescr) > OOXML_ALT_LIMIT:
            report.warning("ooxml.alt-text-long",
                           f"alt text is {len(cdescr)} characters (limit {OOXML_ALT_LIMIT})", part)
    for el_id, count in sorted(ids.items()):
        if count > 1:
            report.error("ooxml.duplicate-shape-id", f"p:cNvPr id {el_id!r} is used {count} times", part)
    report.bump("drawings", shapes)


def audit_ooxml(source: Any, *, all_pictures: bool = False,
                name: Optional[str] = None) -> AuditReport:
    """Audit a .docx or .pptx package (path or bytes) for equation accessibility."""
    label = name or (str(source) if isinstance(source, (str, Path)) else "package")
    report = AuditReport(source=label)
    if isinstance(source, (str, Path)):
        path = Path(source)
        try:
            data = path.read_bytes()
        except OSError as exc:
            report.error("ooxml.read", f"cannot read package: {exc}")
            return report
    else:
        data = bytes(source)
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        report.error("ooxml.zip", f"not a valid ZIP package: {exc}")
        return report
    with zf:
        names = set(zf.namelist())
        for entry in sorted(names):
            if entry.startswith("/") or "\\" in entry or ".." in entry.split("/"):
                report.error("ooxml.unsafe-path", f"unsafe package entry {entry!r}")
        docx_parts = [n for n in sorted(names) if n == "word/document.xml"
                      or re.match(r"word/(header|footer)\d*\.xml$", n)
                      or n in ("word/footnotes.xml", "word/endnotes.xml", "word/comments.xml")]
        pptx_parts = [n for n in sorted(names) if re.match(r"ppt/slides/slide\d+\.xml$", n)
                      or re.match(r"ppt/notesSlides/notesSlide\d+\.xml$", n)
                      or re.match(r"ppt/slideLayouts/slideLayout\d+\.xml$", n)
                      or re.match(r"ppt/slideMasters/slideMaster\d+\.xml$", n)]
        if not docx_parts and not pptx_parts:
            report.error("ooxml.kind", "package contains neither Word document nor PowerPoint slides")
            return report
        report.bump("docx_parts" if docx_parts else "pptx_parts",
                    len(docx_parts) if docx_parts else len(pptx_parts))
        for part in docx_parts + pptx_parts:
            try:
                raw = zf.read(part)
            except KeyError:
                continue
            root = _parse_xml(raw, report, part)
            if root is None:
                continue
            report.bump("parts_scanned")
            rels = _load_rels(zf, names, part, report)
            if part.startswith("word/"):
                _audit_docx_part(part, root, rels, names, report, all_pictures)
            else:
                _audit_pptx_part(part, root, rels, names, report, all_pictures)
    return report


def audit_file(path: Any, *, all_pictures: bool = False) -> AuditReport:
    """Audit a file by extension: Office package, SVG, HTML or MathML/JSON."""
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix in (".docx", ".pptx", ".docm", ".pptm"):
        return audit_ooxml(p, all_pictures=all_pictures)
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        report = AuditReport(source=str(p))
        report.error("file.read", f"cannot read file: {exc}")
        return report
    if suffix == ".svg":
        report = audit_svg(text)
    elif suffix in (".html", ".htm"):
        report = audit_html(text)
    elif suffix in (".json", ".eqe"):
        report = AuditReport(source=str(p))
        try:
            data = json.loads(text)
        except ValueError as exc:
            report.error("file.json", f"invalid JSON: {exc}")
            return report
        doc = data.get("ast") if isinstance(data, dict) and isinstance(data.get("ast"), dict) else data
        inner = audit_mathml(doc, require_alttext=False)
        report.extend(inner)
    else:
        report = audit_mathml(text)
    report.source = str(p)
    return report


__all__ = [
    "Finding", "AuditReport", "audit_mathml", "audit_svg", "audit_html",
    "audit_ooxml", "audit_file",
]
