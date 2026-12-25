"""Byte-level carriers for the equation payload.

Four containers hold the same canonical bytes:

* a PNG ``iTXt`` chunk with the keyword ``formularly.equation`` (the
  keyword every Formularly picture writer uses; the earlier ``Formularly``
  keyword is read too) plus small ``tEXt`` mirrors of the id, revision and
  baseline for cheap scanning;
* an SVG ``<metadata id="formularly-equation">`` element;
* the ``Formularly Equation`` stream of the embedded OLE object;
* the package's ``customXml`` store, one record per equation.

This module implements the first, second and fourth in full with the standard
library only, plus a generic JSON-object finder for the OLE stream (the
compound-file container itself is written by the OLE writer).  The PNG codec
works on chunks: it embeds and extracts metadata without encoding or decoding
pixels.
"""
from __future__ import annotations

import json
import re
import struct
import uuid
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple
from xml.sax.saxutils import escape as _xml_escape

from . import constants as C
from .canonical import canonical_bytes, canonical_json
from .model import EquationObject
from .report import Issue


class PayloadError(ValueError):
    """A carrier exists but its payload is malformed."""


def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


# ===========================================================================
# PNG chunks
# ===========================================================================

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_MANAGED_PNG_KEYWORDS = {
    C.PNG_TEXT_KEYWORD, *C.PNG_LEGACY_TEXT_KEYWORDS, C.PNG_ID_KEYWORD,
    "Formularly-Rev", "Formularly-Baseline", "Formularly-Hash", C.PNG_SOFTWARE_KEYWORD,
}


@dataclass
class PngChunk:
    type: bytes
    data: bytes
    crc_ok: bool

    @property
    def keyword(self) -> Optional[str]:
        if self.type in (b"tEXt", b"iTXt", b"zTXt"):
            raw = self.data.split(b"\x00", 1)[0]
            try:
                return raw.decode("latin-1")
            except UnicodeDecodeError:
                return None
        return None


def is_png(data: bytes) -> bool:
    return isinstance(data, (bytes, bytearray)) and bytes(data).startswith(PNG_SIGNATURE)


def iter_png_chunks(data: bytes) -> List[PngChunk]:
    if not is_png(data):
        raise PayloadError("not a PNG file (bad signature)")
    out: List[PngChunk] = []
    pos = len(PNG_SIGNATURE)
    n = len(data)
    while pos < n:
        if pos + 12 > n:
            raise PayloadError("truncated PNG chunk header")
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = bytes(data[pos + 4:pos + 8])
        end = pos + 8 + length
        if end + 4 > n:
            raise PayloadError(f"truncated PNG chunk {ctype!r}")
        payload = bytes(data[pos + 8:end])
        crc = struct.unpack(">I", data[end:end + 4])[0]
        crc_ok = (zlib.crc32(ctype + payload) & 0xFFFFFFFF) == crc
        out.append(PngChunk(type=ctype, data=payload, crc_ok=crc_ok))
        pos = end + 4
    return out


def _png_chunk(ctype: bytes, payload: bytes) -> bytes:
    return (struct.pack(">I", len(payload)) + ctype + payload
            + struct.pack(">I", zlib.crc32(ctype + payload) & 0xFFFFFFFF))


def _encode_itxt(keyword: str, text: str, *, compressed: bool = False) -> bytes:
    data = text.encode("utf-8")
    flag = 0
    if compressed:
        data = zlib.compress(data, 9)
        flag = 1
    return (keyword.encode("latin-1") + b"\x00" + bytes([flag, 0])
            + b"\x00" + b"\x00" + data)


def _encode_text(keyword: str, text: str) -> bytes:
    return keyword.encode("latin-1") + b"\x00" + text.encode("latin-1", "replace")


def _decode_text_chunk(ctype: bytes, data: bytes) -> Tuple[Optional[str], Optional[str]]:
    """Return ``(keyword, text)`` for tEXt/iTXt/zTXt chunks."""
    if b"\x00" not in data:
        return None, None
    raw_kw, rest = data.split(b"\x00", 1)
    keyword = raw_kw.decode("latin-1")
    try:
        if ctype == b"tEXt":
            return keyword, rest.decode("latin-1")
        if ctype == b"zTXt":
            if not rest:
                return keyword, None
            body = zlib.decompress(rest[1:])
            return keyword, body.decode("latin-1")
        if ctype == b"iTXt":
            if len(rest) < 2:
                return keyword, None
            flag, method = rest[0], rest[1]
            rest = rest[2:]
            # language tag and translated keyword are NUL terminated
            parts = rest.split(b"\x00", 2)
            if len(parts) < 3:
                return keyword, None
            text_bytes = parts[2]
            if flag == 1:
                if method != 0:
                    raise PayloadError(f"unsupported iTXt compression method {method}")
                text_bytes = zlib.decompress(text_bytes)
            return keyword, text_bytes.decode("utf-8")
    except (zlib.error, UnicodeDecodeError, ValueError) as exc:
        raise PayloadError(f"invalid {ctype.decode()} chunk: {exc}") from exc
    return keyword, None


def png_text_chunks(data: bytes) -> Dict[str, Dict[str, str]]:
    """Map keyword -> ``{"text", "chunk", "compressed"}`` for all text chunks."""
    out: Dict[str, Dict[str, str]] = {}
    for chunk in iter_png_chunks(data):
        if chunk.type not in (b"tEXt", b"iTXt", b"zTXt"):
            continue
        keyword, text = _decode_text_chunk(chunk.type, chunk.data)
        if keyword is None or text is None:
            continue
        out[keyword] = {
            "text": text,
            "chunk": chunk.type.decode("ascii"),
            "compressed": chunk.type == b"iTXt" and len(chunk.data) > 1 and chunk.data.split(b"\x00", 1)[1][0:1] == b"\x01",
        }
    return out


def png_size(data: bytes) -> Tuple[int, int]:
    for chunk in iter_png_chunks(data):
        if chunk.type == b"IHDR":
            if len(chunk.data) < 8:
                raise PayloadError("PNG IHDR chunk is too short")
            width, height = struct.unpack(">II", chunk.data[:8])
            return int(width), int(height)
    raise PayloadError("PNG has no IHDR chunk")


def embed_png_payload(png: bytes, payload: Any) -> bytes:
    """Return ``png`` with the payload written into its text chunks."""
    if isinstance(payload, dict):
        raw = canonical_bytes(payload)
        info = payload
    else:
        raw = bytes(payload)
        info = json.loads(raw.decode("utf-8"))
    if not isinstance(info, dict) or info.get("format") != C.PAYLOAD_FORMAT:
        raise PayloadError("payload does not carry the Formularly equation format marker")
    text = raw.decode("utf-8")
    eq_id = str(info.get("id", ""))
    rev = str(info.get("rev", ""))
    render = info.get("render") if isinstance(info.get("render"), dict) else {}
    baseline = render.get("baseline_half_points")

    managed_chunks = []
    managed_chunks.append(_png_chunk(b"iTXt", _encode_itxt(C.PNG_TEXT_KEYWORD, text)))
    if eq_id:
        managed_chunks.append(_png_chunk(b"tEXt", _encode_text(C.PNG_ID_KEYWORD, eq_id)))
    if rev:
        managed_chunks.append(_png_chunk(b"tEXt", _encode_text("Formularly-Rev", rev)))
    if baseline is not None:
        managed_chunks.append(_png_chunk(b"tEXt", _encode_text("Formularly-Baseline", str(int(baseline)))))
    if isinstance(info.get("hashes"), dict) and info["hashes"].get("payload"):
        managed_chunks.append(_png_chunk(b"tEXt", _encode_text("Formularly-Hash", str(info["hashes"]["payload"]))))
    managed_chunks.append(_png_chunk(b"tEXt", _encode_text(C.PNG_SOFTWARE_KEYWORD, C.GENERATOR)))

    out = bytearray(PNG_SIGNATURE)
    wrote = False
    for chunk in iter_png_chunks(png):
        if chunk.type in (b"tEXt", b"iTXt", b"zTXt") and chunk.keyword in _MANAGED_PNG_KEYWORDS:
            continue
        if chunk.type == b"IEND" and not wrote:
            for managed in managed_chunks:
                out.extend(managed)
            wrote = True
        out.extend(_png_chunk(chunk.type, chunk.data))
    if not wrote:
        raise PayloadError("PNG has no IEND chunk")
    return bytes(out)


def inspect_png(data: bytes) -> Dict[str, Any]:
    """Return payload, text mirrors and image size for a PNG carrier."""
    chunks = iter_png_chunks(data)
    bad_crc = [c.type.decode("ascii", "replace") for c in chunks if not c.crc_ok]
    texts = png_text_chunks(data)
    raw = None
    source_chunk = None
    for keyword in (C.PNG_TEXT_KEYWORD, *C.PNG_LEGACY_TEXT_KEYWORDS):
        if keyword in texts:
            raw = texts[keyword]["text"]
            source_chunk = texts[keyword]["chunk"]
            break
    payload = None
    if raw is not None:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise PayloadError(f"PNG payload is not valid JSON: {exc}") from exc
        if not isinstance(parsed, dict) or parsed.get("format") != C.PAYLOAD_FORMAT:
            raise PayloadError("PNG text chunk is not a Formularly equation payload")
        payload = parsed
    width, height = png_size(data)
    return {
        "payload": payload,
        "source_chunk": source_chunk,
        "id_mirror": texts.get(C.PNG_ID_KEYWORD, {}).get("text"),
        "rev_mirror": texts.get("Formularly-Rev", {}).get("text"),
        "baseline_mirror": texts.get("Formularly-Baseline", {}).get("text"),
        "hash_mirror": texts.get("Formularly-Hash", {}).get("text"),
        "software": texts.get(C.PNG_SOFTWARE_KEYWORD, {}).get("text"),
        "width_px": width,
        "height_px": height,
        "bad_crc": bad_crc,
        "texts": texts,
    }


def extract_png_payload(png: bytes) -> Optional[Dict[str, Any]]:
    return inspect_png(png)["payload"]


# ===========================================================================
# SVG metadata
# ===========================================================================

_METADATA_OPEN_RE = re.compile(
    r'<metadata\b[^>]*\bid\s*=\s*["\']%s["\'][^>]*>' % re.escape(C.SVG_METADATA_ID), re.IGNORECASE)
_METADATA_SELF_RE = re.compile(
    r'<metadata\b[^>]*\bid\s*=\s*["\']%s["\'][^>]*/>' % re.escape(C.SVG_METADATA_ID), re.IGNORECASE)
_SVG_OPEN_RE = re.compile(r"<svg\b[^>]*>", re.IGNORECASE)


def _new_metadata(payload_json: str) -> str:
    return (f'<metadata id="{C.SVG_METADATA_ID}" data-format="{C.PAYLOAD_FORMAT}">'
            f"{_xml_escape(payload_json)}</metadata>")


def embed_svg_payload(svg: Any, payload: Any) -> bytes:
    """Insert or replace the payload ``<metadata>`` element, leaving the drawing untouched."""
    if isinstance(svg, (bytes, bytearray)):
        text = bytes(svg).decode("utf-8")
    else:
        text = str(svg)
    if isinstance(payload, dict):
        payload_json = canonical_json(payload)
    else:
        payload_json = bytes(payload).decode("utf-8")
    meta = _new_metadata(payload_json)

    if _METADATA_OPEN_RE.search(text):
        # replace the element contents, or the whole self-closing element
        if _METADATA_SELF_RE.search(text):
            text = _METADATA_SELF_RE.sub(meta, text, count=1)
        else:
            pattern = re.compile(
                r'(<metadata\b[^>]*\bid\s*=\s*["\']%s["\'][^>]*>).*?(</metadata>)'
                % re.escape(C.SVG_METADATA_ID), re.DOTALL | re.IGNORECASE)
            text = pattern.sub(lambda m: m.group(1) + _xml_escape(payload_json) + m.group(2), text, count=1)
        return text.encode("utf-8")

    match = _SVG_OPEN_RE.search(text)
    if not match:
        raise PayloadError("not an SVG document (no <svg> root)")
    insert_at = match.end()
    text = text[:insert_at] + "\n  " + meta + text[insert_at:]
    return text.encode("utf-8")


def _parse_svg(svg: Any) -> ET.Element:
    if isinstance(svg, (bytes, bytearray)):
        data = bytes(svg)
    else:
        data = str(svg).encode("utf-8")
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise PayloadError(f"SVG is not well-formed XML: {exc}") from exc


def inspect_svg(svg: Any) -> Dict[str, Any]:
    root = _parse_svg(svg)
    payload = None
    metadata_found = False
    for el in root.iter():
        if _localname(el.tag) != "metadata":
            continue
        text = (el.text or "").strip()
        if not text:
            continue
        is_ours = el.get("id") == C.SVG_METADATA_ID
        parsed = None
        if text.startswith("{"):
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError as exc:
                if is_ours:
                    raise PayloadError(f"SVG metadata is not valid JSON: {exc}") from exc
        if isinstance(parsed, dict) and parsed.get("format") == C.PAYLOAD_FORMAT:
            metadata_found = True
            payload = parsed
            break
        if is_ours:
            raise PayloadError("SVG metadata element is not a Formularly equation payload")
    width = root.get("width")
    height = root.get("height")
    view_box = root.get("viewBox")
    return {
        "payload": payload,
        "metadata_found": metadata_found,
        "width": width,
        "height": height,
        "viewBox": view_box,
        "title": next((el.text or "" for el in root.iter() if _localname(el.tag) == "title" and el.text), None),
        "desc": next((el.text or "" for el in root.iter() if _localname(el.tag) == "desc" and el.text), None),
    }


def extract_svg_payload(svg: Any) -> Optional[Dict[str, Any]]:
    return inspect_svg(svg)["payload"]


def _dimension_pt(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    match = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(pt|px|mm|cm|in)?\s*$", str(value))
    if not match:
        return None
    number = float(match.group(1))
    unit = match.group(2) or "pt"
    return {
        "pt": number,
        "px": number * 72.0 / 96.0,
        "in": number * 72.0,
        "cm": number * 72.0 / 2.54,
        "mm": number * 72.0 / 25.4,
    }[unit]


def svg_size_pt(svg: Any) -> Tuple[Optional[float], Optional[float]]:
    info = inspect_svg(svg)
    return _dimension_pt(info["width"]), _dimension_pt(info["height"])


# ===========================================================================
# customXml store
# ===========================================================================

_CDATA_END = "]]>"


def _cdata(text: str) -> str:
    return "<![CDATA[" + text.replace(_CDATA_END, "]]]]><![CDATA[>") + "]]>"


def _xml_decl() -> str:
    return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


def _attr(value: Any) -> str:
    return _xml_escape(str(value), {'"': "&quot;"})


def build_store_xml(equations: Iterable[Any], *, config: Optional[Dict[str, Any]] = None,
                    generator: str = C.GENERATOR) -> str:
    """Serialise a ``<feq:equations>`` store with one record per equation."""
    payloads: List[Dict[str, Any]] = []
    for item in equations:
        if isinstance(item, EquationObject):
            payloads.append(item.to_payload())
        elif isinstance(item, dict):
            payloads.append(item)
        else:
            raise TypeError(f"expected EquationObject or dict, got {type(item).__name__}")
    payloads.sort(key=lambda p: str(p.get("id", "")))
    lines = [_xml_decl().rstrip("\n"),
             f'<feq:equations xmlns:feq="{C.FEO_NS}" version="{C.PAYLOAD_VERSION}" generator="{_attr(generator)}">']
    if config:
        lines.append(f"  <feq:config>{_cdata(canonical_json(config))}</feq:config>")
    for payload in payloads:
        text = canonical_json(payload)
        hashes = payload.get("hashes") or {}
        attrs = [
            f'id="{_attr(payload.get("id", ""))}"',
            f'rev="{_attr(payload.get("rev", ""))}"',
            f'kind="{_attr(payload.get("kind", ""))}"',
            f'source="{_attr(payload.get("source", ""))}"',
        ]
        if hashes.get("payload"):
            attrs.append(f'hash="{_attr(hashes["payload"])}"')
        lines.append("  <feq:equation " + " ".join(attrs) + ">")
        lines.append(f"    <feq:payload>{_cdata(text)}</feq:payload>")
        lines.append("  </feq:equation>")
    lines.append("</feq:equations>")
    return "\n".join(lines) + "\n"


@dataclass
class StoreData:
    equations: List[Dict[str, Any]] = field(default_factory=list)
    config: Dict[str, Any] = field(default_factory=dict)
    version: Optional[int] = None
    generator: Optional[str] = None
    legacy: bool = False
    issues: List[Issue] = field(default_factory=list)


def _loads_or_none(text: Optional[str]) -> Any:
    if text is None:
        return None
    text = text.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def parse_store_xml(xml: Any) -> StoreData:
    """Parse a canonical store, or upgrade the 0.2 ``meq`` store on read."""
    data = xml.encode("utf-8") if isinstance(xml, str) else bytes(xml)
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise PayloadError(f"customXml store is not well-formed XML: {exc}") from exc
    ns = root.tag[1:].split("}", 1)[0] if root.tag.startswith("{") else ""
    if _localname(root.tag) != "equations":
        raise PayloadError("customXml store root is not <equations>")
    out = StoreData(generator=root.get("generator"))
    try:
        out.version = int(root.get("version")) if root.get("version") else None
    except ValueError:
        out.version = None
    if ns == C.LEGACY_MEQ_NS:
        out.legacy = True
        return _parse_legacy_store(root, out)
    if ns != C.FEO_NS:
        raise PayloadError(f"unexpected customXml namespace {ns!r}")
    for child in root:
        local = _localname(child.tag)
        if local == "config":
            cfg = _loads_or_none(child.text)
            if isinstance(cfg, dict):
                out.config = cfg
        elif local == "equation":
            payload_el = next((c for c in child if _localname(c.tag) == "payload"), None)
            if payload_el is None or not (payload_el.text or "").strip():
                out.issues.append(Issue("store.payload_missing", "equation record has no payload element",
                                        child.get("id") or "", "error"))
                continue
            try:
                payload = json.loads(payload_el.text)
            except json.JSONDecodeError as exc:
                out.issues.append(Issue("store.payload_invalid", f"payload is not valid JSON: {exc}",
                                        child.get("id") or "", "error"))
                continue
            if not isinstance(payload, dict):
                out.issues.append(Issue("store.payload_invalid", "payload is not a JSON object",
                                        child.get("id") or "", "error"))
                continue
            for attr, key in (("id", "id"), ("rev", "rev"), ("kind", "kind"), ("source", "source")):
                if child.get(attr) is not None and str(payload.get(key)) != str(child.get(attr)):
                    out.issues.append(Issue("store.attribute_mismatch",
                                            f"record attribute {attr} disagrees with the payload",
                                            child.get("id") or "", "error"))
            hash_attr = child.get("hash")
            stored_hash = (payload.get("hashes") or {}).get("payload")
            if hash_attr and stored_hash and hash_attr != stored_hash:
                out.issues.append(Issue("store.hash_mismatch",
                                        "record hash attribute disagrees with the payload hash",
                                        child.get("id") or "", "error"))
            out.equations.append(payload)
    return out


def _parse_legacy_store(root: ET.Element, out: StoreData) -> StoreData:
    """Upgrade the 0.2 ``<meq:equations>`` record layout into payloads."""
    for child in root:
        local = _localname(child.tag)
        if local == "config":
            cfg = _loads_or_none(child.text)
            if isinstance(cfg, dict):
                out.config = cfg
            continue
        if local != "equation":
            continue
        eq_id = child.get("id") or ""
        fields: Dict[str, Any] = {}
        for sub in child:
            name = _localname(sub.tag)
            text = (sub.text or "").strip()
            if name == "hashes":
                continue
            if name in ("ast", "style", "numbering", "anchor", "assets", "extra"):
                fields[name] = _loads_or_none(text) if text else None
            elif name in ("latex",):
                fields[name] = text
        ast = fields.get("ast")
        if not isinstance(ast, dict) or not ast:
            out.issues.append(Issue("store.legacy_no_ast", "legacy record has no usable AST", eq_id, "warning"))
            continue
        source = child.get("source") or "import"
        source = {"pptx": "powerpoint", "word": "word", "editor": "editor"}.get(source, "import")
        obj = EquationObject(
            id=eq_id, rev=int(child.get("rev") or 1), kind=child.get("kind") or "display",
            source=source, ast=ast, latex=fields.get("latex"),
            style=fields.get("style") or {}, numbering=fields.get("numbering"),
            metadata={},
            created=child.get("created") or "1970-01-01T00:00:00Z",
            updated=child.get("updated") or child.get("created") or "1970-01-01T00:00:00Z",
            assets=fields.get("assets") or {},
            extra=fields.get("extra") or {},
        )
        payload = obj.to_payload()
        if fields.get("anchor"):
            payload["extra"] = dict(payload.get("extra") or {}, legacyAnchor=fields["anchor"])
        obj2 = EquationObject.from_payload(payload)
        obj2.stamp()
        out.equations.append(obj2.to_payload())
        out.issues.append(Issue("store.legacy_record", "upgraded a 0.2 customXml record", eq_id, "info"))
    return out


def build_item_props_xml(item_id: Optional[str] = None, *, namespace: str = C.FEO_NS) -> str:
    item = item_id or "{" + str(uuid.uuid4()).upper() + "}"
    return (
        _xml_decl()
        + f'<ds:datastoreItem xmlns:ds="{C.DS}" ds:itemID="{_attr(item)}">'
        + f'<ds:schemaRefs><ds:schemaRef ds:uri="{_attr(namespace)}"/></ds:schemaRefs>'
        + "</ds:datastoreItem>\n"
    )


def parse_item_props_xml(xml: Any) -> Dict[str, Any]:
    data = xml.encode("utf-8") if isinstance(xml, str) else bytes(xml)
    root = ET.fromstring(data)
    item_id = None
    for key, value in root.attrib.items():
        if _localname(key) == "itemID":
            item_id = value
    schemas = [el.get(f"{{{C.DS}}}uri") or el.get("uri") or ""
               for el in root.iter() if _localname(el.tag) == "schemaRef"]
    return {"item_id": item_id, "schemas": [s for s in schemas if s]}


# ===========================================================================
# Generic JSON payload finder (OLE stream, unknown carriers)
# ===========================================================================

_FORMAT_MARKER = b'"format":"formularly-equation"'


def _json_object_start_before(raw: bytes, pos: int) -> Optional[int]:
    """Walk backwards from ``pos`` inside a JSON object to its opening brace.

    Tracks string literals (a quote is escaped when preceded by an odd number
    of backslashes) so braces inside strings do not confuse the count.
    """
    depth = 0
    in_string = False
    i = pos - 1
    while i >= 0:
        ch = raw[i]
        if ch == 0x22:  # double quote
            j = i - 1
            backslashes = 0
            while j >= 0 and raw[j] == 0x5C:
                backslashes += 1
                j -= 1
            if backslashes % 2 == 0:
                in_string = not in_string
        elif not in_string:
            if ch == 0x7D:  # }
                depth += 1
            elif ch == 0x7B:  # {
                if depth == 0:
                    return i
                depth -= 1
        i -= 1
    return None


def _decode_object_at(raw: bytes, start: int) -> Optional[Dict[str, Any]]:
    text = raw[start:].decode("utf-8", "ignore")
    try:
        obj, _ = json.JSONDecoder().raw_decode(text)
    except json.JSONDecodeError:
        end = text.find("}")
        if end < 0:
            return None
        try:
            obj, _ = json.JSONDecoder().raw_decode(text[:end + 1])
        except json.JSONDecodeError:
            return None
    if (isinstance(obj, dict) and obj.get("format") == C.PAYLOAD_FORMAT
            and "id" in obj and "ast" in obj):
        return obj
    return None


def find_payload_blobs(data: bytes, *, limit: int = 254) -> List[Dict[str, Any]]:
    """Find canonical payload objects stored as UTF-8 JSON inside ``data``.

    Used for the ``Formularly Equation`` OLE stream, whose bytes are exactly
    the canonical payload, and as a last-resort reader for carriers produced
    by other tools.  The enclosing object is located by walking backwards
    from each format marker, which stays linear even when the AST nests
    hundreds of objects before the ``format`` field.  If that fails (for
    example because the bytes are truncated), nearby ``{"`` starts are tried
    in turn.
    """
    if not isinstance(data, (bytes, bytearray)):
        return []
    raw = bytes(data)
    found: List[Dict[str, Any]] = []
    seen = set()
    start = 0
    while True:
        marker = raw.find(_FORMAT_MARKER, start)
        if marker < 0:
            break
        start = marker + 1
        obj = None
        brace = _json_object_start_before(raw, marker)
        if brace is not None:
            obj = _decode_object_at(raw, brace)
        if obj is None:
            candidates = []
            pos = raw.rfind(b'{"', 0, marker)
            while pos >= 0 and len(candidates) < limit:
                candidates.append(pos)
                pos = raw.rfind(b'{"', 0, pos)
            for cand in candidates:
                obj = _decode_object_at(raw, cand)
                if obj is not None:
                    break
        if obj is not None:
            key = canonical_json(obj)
            if key not in seen:
                seen.add(key)
                found.append(obj)
    return found


def blob_has_progid(data: bytes) -> bool:
    """Cheap check that an embedded-object blob names the Formularly ProgID."""
    if not isinstance(data, (bytes, bytearray)):
        return False
    raw = bytes(data)
    return C.PROGID.encode("ascii") in raw or C.PROGID.encode("utf-16-le") in raw


# ===========================================================================
# Payload-only JSON (for clipboard / sidecar files)
# ===========================================================================

def parse_payload_bytes(data: bytes) -> Dict[str, Any]:
    try:
        payload = json.loads(bytes(data).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PayloadError(f"payload is not UTF-8 JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise PayloadError("payload is not a JSON object")
    return payload
