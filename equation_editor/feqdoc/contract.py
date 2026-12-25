"""Shared names, prefixes and small helpers for Formularly equation objects.

A Formularly equation object in a .docx or .pptx package is identified by an
``eq_`` id and carries a lossless JSON payload.  The package can hold several
copies of that payload (customXml record, PNG text chunk, SVG metadata, OLE
``Equation`` stream); this module fixes the canonical names and the tolerant
prefix aliases used when reading packages written by earlier releases.
"""
from __future__ import annotations

import datetime as _dt
import re
import secrets
from typing import Optional

PAYLOAD_FORMAT = "formularly-equation/1"

# --- element namespaces -----------------------------------------------------
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A14 = "http://schemas.microsoft.com/office/drawing/2010/main"
ASVG = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
V = "urn:schemas-microsoft-com:vml"
O = "urn:schemas-microsoft-com:office:office"
WPS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
WPG = "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"
XML = "http://www.w3.org/XML/1998/namespace"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"
DS = "http://schemas.openxmlformats.org/officeDocument/2006/customXml"

# Custom XML store namespace used by the document integration since 0.2.
MEQ = "urn:openmath:eq:1"
FEQ = "urn:formularly:equation:1"

PREFIX = {
    W: "w", M: "m", R: "r", WP: "wp", A: "a", PIC: "pic", MC: "mc", P: "p",
    A14: "a14", ASVG: "asvg", V: "v", O: "o", WPS: "wps", WPG: "wpg",
    XML: "xml", CT: "ct", PR: "pr", DS: "ds", MEQ: "meq", FEQ: "feq",
}

# mc:Choice Requires tokens this reader understands when walking content.
UNDERSTOOD_REQUIRES = {
    "w", "m", "r", "wp", "a", "pic", "p", "v", "o", "wps", "wpg",
    "a14", "asvg", "wp14", "w14", "w15", "p14", "p15",
}

# --- relationship + content types -------------------------------------------
RT_CUSTOM_XML = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml"
RT_CUSTOM_XML_PROPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXmlProps"
RT_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
RT_OLE_OBJECT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject"
RT_TAGS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/tags"
RT_HEADER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/header"
RT_FOOTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer"
RT_FOOTNOTES = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes"
RT_ENDNOTES = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/endnotes"
RT_COMMENTS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"
RT_SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
RT_NOTES_SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide"
RT_OFFICE_DOCUMENT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
RT_PRESENTATION = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"

CT_CUSTOM_XML_PROPS = "application/vnd.openxmlformats-officedocument.customXmlProperties+xml"
CT_TAGS = "application/vnd.openxmlformats-officedocument.presentationml.tags+xml"
CT_PNG = "image/png"
CT_SVG = "image/svg+xml"
CT_XML = "application/xml"
CT_RELS = "application/vnd.openxmlformats-package.relationships+xml"
CT_OLE_OBJECT = "application/vnd.openxmlformats-officedocument.oleObject"

# --- equation identity ------------------------------------------------------
_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32
EQ_ID_RE = re.compile(r"^eq_[0-9A-Za-z]{6,32}$")
EQ_ID_IN_TEXT_RE = re.compile(r"\beq_[0-9A-Za-z]{6,32}\b")

# Programme identifiers used by the embedded Formularly object server.
FORMULARLY_PROGIDS = {
    "formularly.equation",
    "formularly.equation.1",
    "formularly.equation.2",
}
LEGACY_PROGIDS = {"equation.dsmt4", "equation.3", "equation.2"}

# Content-control tags: canonical plus the tags written by 0.2 releases.
TAG_PREFIXES = ("feq:v1:", "eqe:v1:", "meq:", "feq:")
BOOKMARK_PREFIXES = ("feq_eq_", "meq_eq_", "eqe_eq_")
NUMBER_BOOKMARK_PREFIXES = ("feqnum_", "meqnum_", "eqenum_")

# PowerPoint shape tag names that hold the equation id / revision.
PPTX_TAG_ID = ("FEQ_ID", "MEQ_EQUATION", "EQE_ID")
PPTX_TAG_REV = ("FEQ_REV", "EQE_REV", "MEQ_REV")
PPTX_TAG_KIND = ("FEQ_KIND", "EQE_KIND", "MEQ_KIND")

PNG_PAYLOAD_KEYS = ("formularly.equation", "formularly:equation", "feq.equation")
PNG_PAYLOAD_ALIASES = PNG_PAYLOAD_KEYS + ("FormularlyEquation", "Description")
SVG_METADATA_ID = "formularly-equation"

ALT_TEXT_PREFIX = "Formularly equation "


def new_equation_id() -> str:
    return "eq_" + "".join(secrets.choice(_ALPHABET) for _ in range(12))


def new_bookmark_name(eq_id: str, *, prefix: str = "feq_eq_", max_len: int = 40) -> str:
    core = eq_id[3:] if eq_id.startswith("eq_") else eq_id
    return (prefix + core)[:max_len]


def number_bookmark_name(eq_id: str, *, prefix: str = "feqnum_", max_len: int = 40) -> str:
    core = eq_id[3:] if eq_id.startswith("eq_") else eq_id
    return (prefix + core)[:max_len]


def utcnow() -> str:
    return (_dt.datetime.now(_dt.timezone.utc).replace(microsecond=0)
            .isoformat().replace("+00:00", "Z"))


def eq_id_from_tag(tag: Optional[str]) -> Optional[str]:
    """Return the equation id carried by a content-control tag, if any."""
    if not tag:
        return None
    for pref in TAG_PREFIXES:
        if tag.startswith(pref):
            rest = tag[len(pref):]
            if rest.startswith("eq_"):
                return rest
    return None


def eq_id_from_bookmark(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    for pref in BOOKMARK_PREFIXES:
        if name.startswith(pref):
            return "eq_" + name[len(pref):]
    return None


def is_number_bookmark(name: Optional[str]) -> bool:
    return bool(name) and any(name.startswith(p) for p in NUMBER_BOOKMARK_PREFIXES)


def eq_id_from_text(text: Optional[str]) -> Optional[str]:
    """Find an ``eq_...`` id inside alt text, a shape name or a tag value."""
    if not text:
        return None
    m = EQ_ID_IN_TEXT_RE.search(text)
    return m.group(0) if m else None


def is_formularly_progid(progid: Optional[str]) -> bool:
    return bool(progid) and progid.strip().lower() in FORMULARLY_PROGIDS


def alt_text_for(eq_id: str, rev: int, title: str = "") -> str:
    base = f"{ALT_TEXT_PREFIX}{eq_id} rev {int(rev)}"
    return f"{base}: {title}" if title else base


def clark(ns: str, local: str) -> str:
    return "{%s}%s" % (ns, local)


def localname(tag) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag
