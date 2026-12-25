"""Formularly's own embedded equation object for Word and PowerPoint.

An equation is stored as a standard OLE compound file (``.bin`` part in
the package) whose root storage carries Formularly's class identifier.
The compound file holds the standard OLE plumbing streams and Formularly's
own data:

``\\x01CompObj``
    OLE class header: display name, clipboard format, programmatic
    identifier ``Formularly.Equation`` and the class identifier.
``\\x01Ole``
    OLE object stream (embedded object).
``\\x03ObjInfo``
    Word's ODT structure (persist flags and presentation format).
``Formularly Equation``
    UTF-8 JSON: the lossless equation record (AST, metadata, revision,
    hashes, timestamps, render measurements).
``Formularly Preview``
    Optional cached picture (PNG, SVG or metafile) matching the preview
    shown in the document.

The picture stored next to the object in the document is what Word and
PowerPoint display and print; this compound file is what Formularly reads
and writes when the equation is opened or updated.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import secrets
import struct
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Tuple

from . import cfb

FORMAT = "formularly-equation"
FORMAT_VERSION = 1

#: Programmatic identifier registered for the equation class.
PROGID = "Formularly.Equation"
#: Class identifier of the equation object (root storage CLSID).
CLSID = "{14209B92-0A1B-571E-AF61-84383679BB38}"
#: Human readable type shown in OLE dialogs and stored in CompObj.
USER_TYPE = "Formularly Equation"
#: Clipboard format name stored in CompObj.
CLIPBOARD_FORMAT = "Formularly Equation Data"

COMPOBJ_STREAM = "\x01CompObj"
OLE_STREAM = "\x01Ole"
OBJINFO_STREAM = "\x03ObjInfo"
EQUATION_STREAM = "Formularly Equation"
PREVIEW_STREAM = "Formularly Preview"

CORE_STREAMS = (COMPOBJ_STREAM, OLE_STREAM, OBJINFO_STREAM, EQUATION_STREAM, PREVIEW_STREAM)

#: Version stamp written into the ``\\x01Ole`` stream by Office.
OLE_VERSION = 0x02000001
#: Flags word of an embedded object as written by Word and PowerPoint.
OLE_FLAGS_EMBEDDED = 0x00000008
#: Bit 0 of the OLE flags marks a linked object.
OLE_FLAG_LINKED = 0x00000001

#: CompObj OS version for Windows (NT) writers.
COMPOBJ_OS_VERSION = 0x00000A03
#: Marker introducing the optional Unicode strings in CompObj.
COMPOBJ_UNICODE_MARKER = 0x71B239F4

#: ObjInfo/ODT presentation format: metafile (WMF/EMF).
ODT_CF_METAFILE = 0x0003
#: ObjInfo/ODT presentation format: bitmap.
ODT_CF_BITMAP = 0x0004
#: ObjInfo/ODT persist2: the application queried EMF support.
ODT_QUERIED_EMF = 0x0004

_FORMAT_FIELDS = ("format", "format_version")
_KNOWN_STREAMS = set(CORE_STREAMS)

_ID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


class EquationObjectError(ValueError):
    """Raised when an equation object is malformed or inconsistent."""


def new_equation_id() -> str:
    """Stable, URL-safe 12-character identifier: ``eq_`` plus 60 random bits."""
    return "eq_" + "".join(secrets.choice(_ID_ALPHABET) for _ in range(12))


# ---------------------------------------------------------------------------
# Canonical JSON
# ---------------------------------------------------------------------------

def canonical_json(value: Any) -> str:
    """Canonical JSON text: sorted keys, compact separators, UTF-8 friendly."""
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise EquationObjectError("payload is not valid JSON: %s" % (exc,)) from exc


def canonical_bytes(value: Any) -> bytes:
    return canonical_json(value).encode("utf-8")


# ---------------------------------------------------------------------------
# OLE plumbing streams
# ---------------------------------------------------------------------------

def _pack_ansi(text: str) -> bytes:
    raw = text.encode("cp1252", "replace") + b"\x00"
    return struct.pack("<I", len(raw)) + raw


def _pack_utf16(text: str) -> bytes:
    if not text:
        return struct.pack("<I", 0)
    raw = text.encode("utf-16-le") + b"\x00\x00"
    return struct.pack("<I", len(raw)) + raw


def _read_ansi(data: bytes, pos: int) -> Tuple[str, int]:
    if pos + 4 > len(data):
        raise EquationObjectError("CompObj stream is truncated")
    length = struct.unpack_from("<I", data, pos)[0]
    pos += 4
    if length == 0:
        return "", pos
    if length in (0xFFFFFFFE, 0xFFFFFFFF):
        return "", len(data)
    if pos + length > len(data):
        raise EquationObjectError("CompObj stream string runs past the end")
    raw = data[pos:pos + length]
    pos += length
    if raw.endswith(b"\x00"):
        raw = raw[:-1]
    return raw.decode("cp1252", "replace"), pos


def _read_utf16(data: bytes, pos: int) -> Tuple[str, int]:
    if pos + 4 > len(data):
        raise EquationObjectError("CompObj stream is truncated")
    length = struct.unpack_from("<I", data, pos)[0]
    pos += 4
    if length == 0:
        return "", pos
    if pos + length > len(data):
        raise EquationObjectError("CompObj stream string runs past the end")
    raw = data[pos:pos + length]
    pos += length
    if raw.endswith(b"\x00\x00"):
        raw = raw[:-2]
    try:
        return raw.decode("utf-16-le"), pos
    except UnicodeDecodeError as exc:
        raise EquationObjectError("CompObj Unicode string is invalid") from exc


@dataclass
class CompObjInfo:
    """Decoded ``\\x01CompObj`` stream."""

    version: int
    byte_order: int
    os_version: int
    clsid: bytes
    clsid_str: str
    user_type: str
    clipboard_format: str
    progid: str

    @property
    def is_formularly(self) -> bool:
        return self.progid == PROGID or self.progid.startswith(PROGID + ".") or \
            self.clsid == cfb.clsid_from_str(CLSID)


def encode_compobj(*, progid: str = PROGID, clsid: Any = CLSID,
                   user_type: str = USER_TYPE,
                   clipboard_format: str = CLIPBOARD_FORMAT,
                   os_version: int = COMPOBJ_OS_VERSION) -> bytes:
    """Build a ``\\x01CompObj`` stream in the layout Word accepts.

    The layout follows MS-OLEDS: 28-byte header, ANSI display name,
    ANSI clipboard format, the programmatic identifier in the reserved
    string slot, the Unicode marker and three empty Unicode strings.
    """
    clsid_raw = _clsid_bytes(clsid)
    out = bytearray()
    out += struct.pack("<HHII", 1, 0xFFFE, os_version & 0xFFFFFFFF, 0xFFFFFFFF)
    out += clsid_raw
    out += _pack_ansi(user_type)
    out += _pack_ansi(clipboard_format)
    out += _pack_ansi(progid)
    out += struct.pack("<I", COMPOBJ_UNICODE_MARKER)
    out += struct.pack("<I", 0)  # UnicodeUserType
    out += struct.pack("<I", 0)  # UnicodeClipboardFormat
    out += struct.pack("<I", 0)  # Reserved2
    return bytes(out)


def decode_compobj(data: bytes) -> CompObjInfo:
    """Parse a ``\\x01CompObj`` stream."""
    data = bytes(data)
    if len(data) < 28:
        raise EquationObjectError("CompObj stream is shorter than 28 bytes")
    version, byte_order, os_version, _reserved = struct.unpack_from("<HHII", data, 0)
    if version != 1:
        raise EquationObjectError("unsupported CompObj version %d" % version)
    if byte_order != 0xFFFE:
        raise EquationObjectError("unsupported CompObj byte order 0x%04X" % byte_order)
    clsid_raw = data[12:28]
    pos = 28
    user_type, pos = _read_ansi(data, pos)
    clipboard_format, pos = _read_ansi(data, pos)
    progid, pos = _read_ansi(data, pos)
    if pos + 4 <= len(data):
        marker = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        if marker == COMPOBJ_UNICODE_MARKER:
            try:
                unicode_user, pos = _read_utf16(data, pos)
                unicode_clip, pos = _read_utf16(data, pos)
                # Reserved2 is optional in practice.
                if pos + 4 <= len(data):
                    _read_utf16(data, pos)
            except EquationObjectError:
                unicode_user = unicode_clip = ""
            if unicode_user:
                user_type = unicode_user
            if unicode_clip:
                clipboard_format = unicode_clip
    return CompObjInfo(version=version, byte_order=byte_order, os_version=os_version,
                       clsid=clsid_raw, clsid_str=cfb.clsid_to_str(clsid_raw),
                       user_type=user_type, clipboard_format=clipboard_format,
                       progid=progid)


@dataclass
class OleInfo:
    """Decoded ``\\x01Ole`` stream."""

    version: int
    flags: int

    @property
    def linked(self) -> bool:
        return bool(self.flags & OLE_FLAG_LINKED)

    @property
    def embedded(self) -> bool:
        return not self.linked


def encode_ole(*, embedded: bool = True, flags: Optional[int] = None) -> bytes:
    """Build the 20-byte ``\\x01Ole`` stream."""
    if flags is None:
        flags = OLE_FLAGS_EMBEDDED if embedded else (OLE_FLAGS_EMBEDDED | OLE_FLAG_LINKED)
    return struct.pack("<II", OLE_VERSION, flags & 0xFFFFFFFF) + b"\x00" * 12


def decode_ole(data: bytes) -> OleInfo:
    data = bytes(data)
    if len(data) < 8:
        raise EquationObjectError("OLE stream is shorter than 8 bytes")
    version, flags = struct.unpack_from("<II", data, 0)
    if version != OLE_VERSION:
        raise EquationObjectError("unsupported OLE stream version 0x%08X" % version)
    return OleInfo(version=version, flags=flags)


@dataclass
class ObjInfo:
    """Decoded ``\\x03ObjInfo`` stream (Word's ODT structure)."""

    persist1: int
    cf: int
    persist2: int


def encode_objinfo(*, cf: int = ODT_CF_METAFILE, persist1: int = 0,
                   persist2: int = ODT_QUERIED_EMF) -> bytes:
    """Build the 6-byte ``\\x03ObjInfo`` stream (ODTPersist1, cf, ODTPersist2)."""
    return struct.pack("<HHH", persist1 & 0xFFFF, cf & 0xFFFF, persist2 & 0xFFFF)


def decode_objinfo(data: bytes) -> ObjInfo:
    data = bytes(data)
    if len(data) < 4:
        raise EquationObjectError("ObjInfo stream is shorter than 4 bytes")
    persist1, cf = struct.unpack_from("<HH", data, 0)
    persist2 = struct.unpack_from("<H", data, 4)[0] if len(data) >= 6 else 0
    return ObjInfo(persist1=persist1, cf=cf, persist2=persist2)


# ---------------------------------------------------------------------------
# Payload helpers
# ---------------------------------------------------------------------------

_ALLOWED_KINDS = ("inline", "display")


def _clsid_bytes(value: Any) -> bytes:
    if isinstance(value, (bytes, bytearray, memoryview)):
        raw = bytes(value)
        if len(raw) != 16:
            raise EquationObjectError("a CLSID must be 16 bytes")
        return raw
    try:
        return cfb.clsid_from_str(str(value))
    except ValueError as exc:
        raise EquationObjectError("invalid CLSID %r: %s" % (value, exc)) from exc


def sniff_preview_kind(data: Optional[bytes]) -> str:
    """Identify a preview picture from its leading bytes."""
    if not data:
        return ""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:2] == b"BM":
        return "bmp"
    if data[:4] == b"\xd7\xcd\xc6\x9a":
        return "wmf"
    if len(data) >= 44 and data[:4] == b"\x01\x00\x00\x00" and data[40:44] == b" EMF":
        return "emf"
    head = data[:512].lstrip()
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in data[:2048]):
        return "svg"
    return "bin"


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def render_baseline_pt(render: Any) -> Optional[float]:
    """Baseline distance above the picture bottom from a render block.

    Accepts ``baseline_pt`` or the equivalent ``depth_pt`` used by the
    picture payload, derives it from ``height_pt`` and
    ``baseline_from_top_pt``, or converts ``position_halfpoints``.
    """
    if not isinstance(render, Mapping):
        return None
    for key in ("baseline_pt", "depth_pt"):
        value = render.get(key)
        if _is_number(value):
            return float(value)
    height = render.get("height_pt")
    top = render.get("baseline_from_top_pt")
    if _is_number(height) and _is_number(top):
        return float(height) - float(top)
    position = render.get("position_halfpoints")
    if _is_number(position):
        return -float(position) / 2.0
    return None


def render_width_pt(render: Any) -> Optional[float]:
    if isinstance(render, Mapping) and _is_number(render.get("width_pt")):
        return float(render["width_pt"])
    return None


def render_height_pt(render: Any) -> Optional[float]:
    if isinstance(render, Mapping) and _is_number(render.get("height_pt")):
        return float(render["height_pt"])
    return None


def validate_payload(payload: Any) -> List[str]:
    """Return a list of problems with an equation payload (empty when valid)."""
    errors: List[str] = []
    if not isinstance(payload, dict):
        return ["payload must be a JSON object"]
    if payload.get("format") != FORMAT:
        errors.append("format must be %r" % FORMAT)
    if payload.get("format_version") != FORMAT_VERSION:
        errors.append("format_version must be %d" % FORMAT_VERSION)
    eq_id = payload.get("id")
    if not isinstance(eq_id, str) or not eq_id:
        errors.append("id must be a non-empty string")
    elif len(eq_id) > 128:
        errors.append("id must not exceed 128 characters")
    rev = payload.get("rev", 1)
    if not isinstance(rev, int) or isinstance(rev, bool) or rev < 1:
        errors.append("rev must be a positive integer")
    if payload.get("kind", "display") not in _ALLOWED_KINDS:
        errors.append("kind must be 'inline' or 'display'")
    if not isinstance(payload.get("ast", {}), dict):
        errors.append("ast must be an object")
    if payload.get("latex") is not None and not isinstance(payload.get("latex"), str):
        errors.append("latex must be a string or null")
    for key in ("source", "semantic_hash", "format_hash", "created", "updated"):
        value = payload.get(key)
        if value is not None and not isinstance(value, str):
            errors.append("%s must be a string" % key)
    for key in ("style", "anchor", "assets", "extra"):
        value = payload.get(key)
        if value is not None and not isinstance(value, dict):
            errors.append("%s must be an object" % key)
    if payload.get("numbering") is not None and not isinstance(payload.get("numbering"), dict):
        errors.append("numbering must be an object or null")
    render = payload.get("render")
    if render is not None:
        if not isinstance(render, dict):
            errors.append("render must be an object")
        else:
            for key in ("width_pt", "height_pt", "baseline_pt", "depth_pt",
                        "baseline_from_top_pt"):
                if key in render and not _is_number(render[key]):
                    errors.append("render.%s must be a finite number" % key)
                elif key in render and render[key] < 0:
                    errors.append("render.%s must not be negative" % key)
            if _is_number(render.get("baseline_pt")) and _is_number(render.get("depth_pt")):
                if abs(render["baseline_pt"] - render["depth_pt"]) > 0.01:
                    errors.append("render.baseline_pt and render.depth_pt disagree")
            baseline = render_baseline_pt(render)
            if baseline is not None and _is_number(render.get("height_pt")):
                if baseline > render["height_pt"] + 0.01:
                    errors.append("render baseline must not exceed render.height_pt")
            digest = render.get("preview_sha256")
            if digest is not None:
                if not isinstance(digest, str) or len(digest) != 64 or \
                        any(ch not in "0123456789abcdef" for ch in digest):
                    errors.append("render.preview_sha256 must be a lowercase SHA-256 hex digest")
            for key in ("width_px", "height_px", "preview_bytes", "px_width", "px_height"):
                value = render.get(key)
                if value is not None and (not isinstance(value, int) or isinstance(value, bool)
                                          or value < 0):
                    errors.append("render.%s must be a non-negative integer" % key)
            if "dpi" in render and (not _is_number(render["dpi"]) or render["dpi"] <= 0):
                errors.append("render.dpi must be a positive number")
    return errors


def normalise_payload(record: Any, *, render: Optional[Mapping[str, Any]] = None,
                      preview: Optional[bytes] = None,
                      preview_kind: Optional[str] = None) -> Dict[str, Any]:
    """Turn an equation record into the canonical stored payload.

    ``record`` may be a mapping or an object exposing ``to_dict()`` such as
    ``EquationRecord``.  The record's keys are kept as they are; the format
    stamp and the render block are added or updated.
    """
    if hasattr(record, "to_dict") and callable(record.to_dict):
        record = record.to_dict()
    if not isinstance(record, Mapping):
        raise EquationObjectError("equation record must be a mapping or provide to_dict()")
    payload: Dict[str, Any] = copy.deepcopy(dict(record))
    for key in _FORMAT_FIELDS:
        payload.pop(key, None)
    payload["format"] = FORMAT
    payload["format_version"] = FORMAT_VERSION
    if "id" not in payload:
        raise EquationObjectError("equation record has no id")
    payload.setdefault("kind", "display")
    if "ast" not in payload:
        payload["ast"] = {}
    payload.setdefault("rev", 1)

    render_block: Dict[str, Any] = {}
    if isinstance(payload.get("render"), Mapping):
        render_block.update(copy.deepcopy(dict(payload["render"])))
    if render:
        render_block.update(copy.deepcopy(dict(render)))
    if preview is not None:
        preview = bytes(preview)
        if preview_kind:
            render_block["preview"] = preview_kind
        elif not render_block.get("preview"):
            render_block["preview"] = sniff_preview_kind(preview)
        render_block["preview_sha256"] = hashlib.sha256(preview).hexdigest()
        render_block["preview_bytes"] = len(preview)
    elif preview_kind and "preview" not in render_block:
        render_block["preview"] = preview_kind
    if render_block:
        payload["render"] = render_block
    else:
        payload.pop("render", None)
    return payload


# ---------------------------------------------------------------------------
# Object build / parse
# ---------------------------------------------------------------------------

@dataclass
class FormularlyObject:
    """A parsed Formularly equation object."""

    payload: Dict[str, Any]
    preview: Optional[bytes] = None
    compobj: Optional[CompObjInfo] = None
    ole: Optional[OleInfo] = None
    objinfo: Optional[ObjInfo] = None
    stream_names: Tuple[str, ...] = ()
    extra_streams: Dict[str, bytes] = field(default_factory=dict)

    @property
    def id(self) -> str:
        return str(self.payload.get("id", ""))

    @property
    def rev(self) -> int:
        return int(self.payload.get("rev", 0))

    @property
    def kind(self) -> str:
        return str(self.payload.get("kind", "display"))

    @property
    def ast(self) -> Any:
        return self.payload.get("ast")

    @property
    def latex(self) -> Optional[str]:
        return self.payload.get("latex")

    @property
    def progid(self) -> str:
        return self.compobj.progid if self.compobj is not None else ""

    @property
    def clsid(self) -> str:
        if self.compobj is not None:
            return self.compobj.clsid_str
        return cfb.clsid_to_str(cfb.clsid_from_str(CLSID))

    @property
    def render(self) -> Dict[str, Any]:
        render = self.payload.get("render")
        return render if isinstance(render, dict) else {}

    @property
    def width_pt(self) -> Optional[float]:
        return render_width_pt(self.render)

    @property
    def height_pt(self) -> Optional[float]:
        return render_height_pt(self.render)

    @property
    def baseline_pt(self) -> Optional[float]:
        return render_baseline_pt(self.render)

    @property
    def preview_kind(self) -> str:
        render = self.payload.get("render") or {}
        kind = render.get("preview")
        if isinstance(kind, str) and kind:
            return kind
        return sniff_preview_kind(self.preview)

    def record_dict(self) -> Dict[str, Any]:
        """The record part of the payload (no format stamp and no render block)."""
        record = copy.deepcopy(self.payload)
        for key in _FORMAT_FIELDS:
            record.pop(key, None)
        record.pop("render", None)
        return record

    def to_bytes(self, *, version: int = 3) -> bytes:
        return _build_from_payload(self.payload, self.preview, version=version,
                                   compobj=self.compobj, ole=self.ole,
                                   objinfo=self.objinfo, extra_streams=self.extra_streams)


def _build_from_payload(payload: Dict[str, Any], preview: Optional[bytes], *,
                        version: int = 3,
                        compobj: Optional[CompObjInfo] = None,
                        ole: Optional[OleInfo] = None,
                        objinfo: Optional[ObjInfo] = None,
                        extra_streams: Optional[Mapping[str, bytes]] = None,
                        progid: str = PROGID, clsid: Any = CLSID,
                        user_type: str = USER_TYPE,
                        clipboard_format: str = CLIPBOARD_FORMAT) -> bytes:
    errors = validate_payload(payload)
    if errors:
        raise EquationObjectError("invalid equation payload: " + "; ".join(errors))
    if compobj is None:
        compobj_bytes = encode_compobj(progid=progid, clsid=clsid,
                                       user_type=user_type,
                                       clipboard_format=clipboard_format)
        clsid_raw = _clsid_bytes(clsid)
    else:
        compobj_bytes = encode_compobj(progid=compobj.progid or progid,
                                       clsid=compobj.clsid or _clsid_bytes(clsid),
                                       user_type=compobj.user_type or user_type,
                                       clipboard_format=compobj.clipboard_format or clipboard_format,
                                       os_version=compobj.os_version)
        clsid_raw = compobj.clsid
    if ole is None:
        ole_bytes = encode_ole(embedded=True)
    else:
        ole_bytes = encode_ole(flags=ole.flags)
    if objinfo is None:
        objinfo_bytes = encode_objinfo()
    else:
        objinfo_bytes = encode_objinfo(cf=objinfo.cf, persist1=objinfo.persist1,
                                       persist2=objinfo.persist2)
    root = cfb.Storage(name="Root Entry", clsid=clsid_raw)
    root.children[COMPOBJ_STREAM] = compobj_bytes
    root.children[OLE_STREAM] = ole_bytes
    root.children[OBJINFO_STREAM] = objinfo_bytes
    root.children[EQUATION_STREAM] = canonical_bytes(payload)
    if preview is not None:
        root.children[PREVIEW_STREAM] = bytes(preview)
    for name, data in (extra_streams or {}).items():
        if name not in root.children:
            root.children[name] = bytes(data)
    return cfb.write_cfb(root, version=version, root_clsid=clsid_raw)


def build_equation_object(record: Any, *, preview: Optional[bytes] = None,
                          render: Optional[Mapping[str, Any]] = None,
                          preview_kind: Optional[str] = None,
                          version: int = 3,
                          objinfo_cf: int = ODT_CF_METAFILE,
                          progid: str = PROGID, clsid: Any = CLSID,
                          user_type: str = USER_TYPE,
                          clipboard_format: str = CLIPBOARD_FORMAT) -> bytes:
    """Build the compound file for one Formularly equation.

    ``record`` is the equation record (a mapping or an object with
    ``to_dict()``); ``preview`` is the picture shown in the document;
    ``render`` carries the measured width, height and baseline in points.
    """
    payload = normalise_payload(record, render=render, preview=preview,
                                preview_kind=preview_kind)
    return _build_from_payload(payload, preview, version=version,
                               objinfo=ObjInfo(persist1=0, cf=objinfo_cf,
                                               persist2=ODT_QUERIED_EMF),
                               progid=progid, clsid=clsid, user_type=user_type,
                               clipboard_format=clipboard_format)


def parse_equation_object(data: bytes, *, verify_preview: bool = True) -> FormularlyObject:
    """Parse a compound file produced by :func:`build_equation_object`."""
    data = bytes(data)
    if not cfb.is_cfb(data):
        raise EquationObjectError("not a compound file")
    try:
        container = cfb.read_cfb(data)
    except cfb.CFBError as exc:
        raise EquationObjectError("malformed compound file: %s" % (exc,)) from exc
    names = tuple(container.list_streams())
    if EQUATION_STREAM not in names:
        raise EquationObjectError("compound file has no %r stream" % EQUATION_STREAM)
    raw = container.read_stream(EQUATION_STREAM)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise EquationObjectError("equation stream is not UTF-8") from exc
    except json.JSONDecodeError as exc:
        raise EquationObjectError("equation stream is not valid JSON: %s" % (exc,)) from exc
    errors = validate_payload(payload)
    if errors:
        raise EquationObjectError("invalid equation payload: " + "; ".join(errors))

    compobj = None
    if COMPOBJ_STREAM in names:
        compobj = decode_compobj(container.read_stream(COMPOBJ_STREAM))
        if compobj.progid and compobj.progid != PROGID and \
                not compobj.progid.startswith(PROGID + "."):
            raise EquationObjectError("unexpected ProgID %r in CompObj stream" % compobj.progid)
    ole = decode_ole(container.read_stream(OLE_STREAM)) if OLE_STREAM in names else None
    objinfo = (decode_objinfo(container.read_stream(OBJINFO_STREAM))
               if OBJINFO_STREAM in names else None)
    preview = container.read_stream(PREVIEW_STREAM) if PREVIEW_STREAM in names else None
    if verify_preview and preview is not None:
        expected = (payload.get("render") or {}).get("preview_sha256")
        if expected:
            actual = hashlib.sha256(preview).hexdigest()
            if actual != expected:
                raise EquationObjectError("preview picture does not match render.preview_sha256")
    extra = {name: container.read_stream(name) for name in names if name not in _KNOWN_STREAMS}
    return FormularlyObject(payload=payload, preview=preview, compobj=compobj, ole=ole,
                            objinfo=objinfo, stream_names=names, extra_streams=extra)


def is_formularly_object(data: bytes) -> bool:
    """Return True when ``data`` is a Formularly equation compound file."""
    try:
        parse_equation_object(data, verify_preview=False)
        return True
    except (EquationObjectError, cfb.CFBError, KeyError, ValueError, TypeError):
        return False


def probe_equation_object(data: bytes) -> Dict[str, Any]:
    """Return a compact summary of a Formularly equation object.

    Raises :class:`EquationObjectError` when ``data`` is not one.
    """
    obj = parse_equation_object(data, verify_preview=False)
    render = obj.payload.get("render") or {}
    return {
        "id": obj.id,
        "rev": obj.rev,
        "kind": obj.kind,
        "format": obj.payload.get("format"),
        "format_version": obj.payload.get("format_version"),
        "progid": obj.progid,
        "clsid": obj.clsid,
        "source": obj.payload.get("source"),
        "semantic_hash": obj.payload.get("semantic_hash"),
        "format_hash": obj.payload.get("format_hash"),
        "latex": obj.payload.get("latex"),
        "has_ast": isinstance(obj.payload.get("ast"), dict),
        "preview_kind": obj.preview_kind or None,
        "preview_bytes": len(obj.preview) if obj.preview is not None else 0,
        "width_pt": render_width_pt(render),
        "height_pt": render_height_pt(render),
        "baseline_pt": render_baseline_pt(render),
        "streams": list(obj.stream_names),
        "extra_streams": sorted(obj.extra_streams),
    }
