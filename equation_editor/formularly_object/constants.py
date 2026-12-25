"""Names, identifiers, part names and limits for Formularly equation objects.

Everything in this module is the single place where the on-disk vocabulary of
the object format is written down.  Writers, readers and validators import
from here so that Word parts, PowerPoint parts and the payload agree.
"""
from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Payload identity
# ---------------------------------------------------------------------------

PAYLOAD_FORMAT = "formularly-equation"
PAYLOAD_VERSION = 1
PAYLOAD_SCHEMA_ID = "urn:formularly:equation:schema:1"
GENERATOR = "Formularly 0.4.1.0"

#: Crockford base32 (no I, L, O, U), 60 bits of entropy after the prefix.
ID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
ID_RE = re.compile(r"^eq_[0-9A-HJKMNP-TV-Z]{12}$")

#: Canonical identity tag used in Word content controls, HTML alt text and
#: picture descriptions.  The prefix is versioned so a future payload format
#: can be told apart without guessing.
TAG_PREFIX = "eqe:v1:"
TAG_RE = re.compile(r"^eqe:v1:(eq_[0-9A-HJKMNP-TV-Z]{12})$")

#: Earlier 0.2 builds wrote ``meq:<id>``.  Readers accept it and normalise to
#: the canonical id; writers never emit it.
LEGACY_TAG_PREFIXES = ("meq:", "eqe:")
LEGACY_TAG_RE = re.compile(r"^(?:meq:|eqe:)(eq_[0-9A-HJKMNP-TV-Z]{12})$")

BOOKMARK_PREFIX = "meq_eq_"
NUMBER_BOOKMARK_PREFIX = "meqnum_"
MAX_BOOKMARK_LENGTH = 40

#: PowerPoint shape names and tags.
SHAPE_NAME_PREFIX = "Formularly Equation "
PPT_TAG_ID = "FEQ_ID"
PPT_TAG_REV = "FEQ_REV"
PPT_TAG_HASH = "FEQ_HASH"
PPT_TAG_KIND = "FEQ_KIND"
LEGACY_PPT_TAG_IDS = ("MEQ_EQUATION", "eqe.id")

#: Windows OLE registration vocabulary.
PROGID = "Formularly.Equation"
PROGID_ALIASES = ("Formularly.Equation", "Formularly.Equation.1")
REGISTERED_CLSID = "{14209B92-0A1B-571E-AF61-84383679BB38}"
OLE_STREAM_NAME = "Formularly Equation"
OLE_USER_TYPE = "Formularly Equation"
OLE_CLIPBOARD_FORMAT = "Formularly Equation Data"

#: PNG / SVG carrier vocabulary.
PNG_TEXT_KEYWORD = "formularly.equation"
PNG_LEGACY_TEXT_KEYWORDS = ("Formularly",)
PNG_ID_KEYWORD = "Formularly-ID"
PNG_SOFTWARE_KEYWORD = "Software"
SVG_METADATA_ID = "formularly-equation"

# ---------------------------------------------------------------------------
# XML namespaces
# ---------------------------------------------------------------------------

FEO_NS = "urn:formularly:equation:1"
LEGACY_MEQ_NS = "urn:openmath:eq:1"

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
ASVG = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
A14 = "http://schemas.microsoft.com/office/drawing/2010/main"
V = "urn:schemas-microsoft-com:vml"
O = "urn:schemas-microsoft-com:office:office"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"
DS = "http://schemas.openxmlformats.org/officeDocument/2006/customXml"
XML_NS = "http://www.w3.org/XML/1998/namespace"
SVG_NS = "http://www.w3.org/2000/svg"

#: The SVG blip extension identifier PowerPoint and Word use for vector
#: previews alongside a raster fallback.
SVG_BLIP_EXT_URI = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"

# ---------------------------------------------------------------------------
# OPC content types and relationship types
# ---------------------------------------------------------------------------

CT_XML = "application/xml"
CT_CUSTOM_XML_PROPS = "application/vnd.openxmlformats-officedocument.customXmlProperties+xml"
CT_PNG = "image/png"
CT_SVG = "image/svg+xml"
CT_OLE = "application/vnd.openxmlformats-officedocument.oleObject"
CT_TAGS = "application/vnd.openxmlformats-officedocument.presentationml.tags+xml"
CT_RELS = "application/vnd.openxmlformats-package.relationships+xml"

RT_CUSTOM_XML = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml"
RT_CUSTOM_XML_PROPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXmlProps"
RT_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
RT_OLE_OBJECT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject"
RT_TAGS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/tags"
RT_OFFICE_DOCUMENT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"

#: Content type each owned part must resolve to.
PART_CONTENT_TYPES = {
    "png": CT_PNG,
    "svg": CT_SVG,
    "ole": CT_OLE,
    "tags": CT_TAGS,
    "store": CT_XML,
    "itemProps": CT_CUSTOM_XML_PROPS,
}

# ---------------------------------------------------------------------------
# Units and limits
# ---------------------------------------------------------------------------

EMU_PER_PT = 12700
TWIPS_PER_PT = 20
EMU_PER_TWIP = 635
HALF_POINTS_PER_PT = 2

MAX_PAYLOAD_BYTES = 2 * 1024 * 1024
MAX_AST_NODES = 100_000
MAX_AST_DEPTH = 128
MAX_STRING_LENGTH = 1_000_000

#: Word section defaults (US Letter, 1 inch margins) used when a document has
#: no explicit ``w:pgSz`` / ``w:pgMar`` values.
DEFAULT_PAGE_WIDTH_TWIPS = 12240
DEFAULT_MARGIN_TWIPS = 1440
MIN_TEXT_WIDTH_TWIPS = 2000

#: Allowed payload kind / source / host tokens.
KINDS = ("inline", "display")
SOURCES = ("editor", "word", "powerpoint", "import", "legacy-omml", "clipboard", "orphan")
HOSTS = ("word", "powerpoint", "editor")

#: Reconciliation states produced by :func:`formularly_object.model.reconcile`.
RECONCILE_IDENTICAL = "identical"
RECONCILE_FORMAT_ONLY = "format_only"
RECONCILE_EXTERNAL_EDIT = "external_edit"
RECONCILE_CORRUPT = "corrupt"
RECONCILE_MISSING = "missing"
RECONCILE_ORPHAN = "orphan"
RECONCILE_DUPLICATE = "duplicate"
RECONCILE_ERROR = "error"

# ---------------------------------------------------------------------------
# Editor AST vocabulary (mirrors app/js/core/ast.js and docs/FILE-FORMAT.md)
# ---------------------------------------------------------------------------

ROLES = (
    "variable", "function", "number", "text", "vector", "matrix", "tensor",
    "symbol", "operator", "relation", "open", "close", "punctuation", "space",
    "chem", "chem-state", "mono", "sans", "blackboard", "fraktur", "script",
)

NODE_TYPES = (
    "char", "text", "space", "template", "matrix", "pile", "row",
    "chem-structure", "orbital", "lewis",
    "accent", "overunder", "fence", "arrow", "box", "strike",
)

TEMPLATE_NAMES = (
    "frac", "mixed", "binom", "root", "longdiv", "scripts", "nary", "fence",
    "cases", "accent", "overunder", "arrow", "box", "strike", "space",
    "chem-formula", "chem-equation", "phantom",
    # \displaystyle, \textstyle, \scriptstyle, \scriptscriptstyle
    "style",
)

SLOT_NODE_TYPES = ("accent", "overunder", "fence", "arrow", "box", "strike")

SPACE_WIDTHS = ("thin", "medium", "thick", "quad", "negthin", "custom")

#: Node attributes that only change how an equation looks, never what it says.
PRESENTATION_NODE_KEYS = ("color",)
PRESENTATION_PROP_KEYS = (
    "fill", "stroke", "border", "color", "size", "font", "opacity",
    "lineWidth", "padding", "background", "alignMark",
)

# ---------------------------------------------------------------------------
# Part naming
# ---------------------------------------------------------------------------

_HOST_PREFIX = {"word": "word", "powerpoint": "ppt"}
_HOST_EMBEDDING_DIR = {"word": "word/embeddings", "powerpoint": "ppt/embeddings"}


def host_prefix(host: str) -> str:
    try:
        return _HOST_PREFIX[host]
    except KeyError:
        raise ValueError(f"unknown host {host!r}; expected one of {sorted(_HOST_PREFIX)}")


def media_part_name(host: str, eq_id: str, ext: str) -> str:
    """``word/media/eqe_<id>.png`` or ``ppt/media/eqe_<id>.svg``."""
    ext = ext.lower().lstrip(".")
    if ext not in ("png", "svg", "emf"):
        raise ValueError(f"unsupported media extension {ext!r}")
    if not ID_RE.match(eq_id):
        raise ValueError(f"invalid equation id {eq_id!r}")
    return f"{host_prefix(host)}/media/eqe_{eq_id}.{ext}"


def embedding_part_name(host: str, eq_id: str) -> str:
    """``word/embeddings/eqe_<id>.bin`` or the PowerPoint equivalent."""
    if not ID_RE.match(eq_id):
        raise ValueError(f"invalid equation id {eq_id!r}")
    return f"{_HOST_EMBEDDING_DIR[host]}/eqe_{eq_id}.bin"


MEDIA_PART_RE = re.compile(
    r"^(?P<prefix>word|ppt)/media/eqe_(?P<id>eq_[0-9A-HJKMNP-TV-Z]{12})\.(?P<ext>png|svg|emf)$"
)
EMBEDDING_PART_RE = re.compile(
    r"^(?P<prefix>word|ppt)/embeddings/eqe_(?P<id>eq_[0-9A-HJKMNP-TV-Z]{12})\.bin$"
)
