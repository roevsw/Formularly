"""Lossless payload containers for PNG and SVG equation pictures.

PNG text chunks (``tEXt``, ``iTXt`` and ``zTXt``) and SVG ``<metadata>``
elements carry the canonical equation payload so a picture copied out of a
document still identifies and restores its Formularly equation.
"""
from __future__ import annotations

import base64
import json
import re
import struct
import zlib
from typing import Any, Dict, List, Optional, Tuple

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PAYLOAD_KEY = "formularly.equation"
PAYLOAD_KEYS = (PAYLOAD_KEY, "Formularly", "FormularlyEquation", "formularly", "eqe", "Equation")


# ---------------------------------------------------------------------------
# PNG chunk handling
# ---------------------------------------------------------------------------

def png_chunks(data: bytes) -> List[Tuple[bytes, bytes]]:
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("not a PNG file")
    pos = len(PNG_SIGNATURE)
    out: List[Tuple[bytes, bytes]] = []
    if len(data) < pos:
        raise ValueError("truncated PNG file")
    while pos < len(data):
        if pos + 8 > len(data):
            raise ValueError("truncated PNG chunk header")
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        data_start = pos + 8
        data_end = data_start + length
        if data_end + 4 > len(data):
            raise ValueError("truncated PNG chunk")
        out.append((ctype, data[data_start:data_end]))
        pos = data_end + 4
        if ctype == b"IEND":
            break
    if not out:
        raise ValueError("PNG has no chunks")
    return out


def _chunk(ctype: bytes, payload: bytes) -> bytes:
    return (struct.pack(">I", len(payload)) + ctype + payload
            + struct.pack(">I", zlib.crc32(ctype + payload) & 0xFFFFFFFF))


def build_png(chunks: List[Tuple[bytes, bytes]]) -> bytes:
    return PNG_SIGNATURE + b"".join(_chunk(t, d) for t, d in chunks)


def _decode_text_chunk(ctype: bytes, data: bytes) -> Optional[Tuple[str, str]]:
    try:
        if ctype == b"tEXt":
            key, _, value = data.partition(b"\x00")
            return key.decode("latin-1"), value.decode("latin-1")
        if ctype == b"zTXt":
            key, rest = data.split(b"\x00", 1)
            if not rest:
                return None
            comp_method = rest[0]
            if comp_method != 0:
                return None
            value = zlib.decompress(rest[1:]).decode("latin-1")
            return key.decode("latin-1"), value
        if ctype == b"iTXt":
            key, rest = data.split(b"\x00", 1)
            if len(rest) < 2:
                return None
            comp_flag = rest[0]
            comp_method = rest[1]
            rest = rest[2:]
            lang, _, rest = rest.partition(b"\x00")
            translated, _, text = rest.partition(b"\x00")
            if comp_flag == 1:
                if comp_method != 0:
                    return None
                text = zlib.decompress(text)
            return key.decode("utf-8", "replace"), text.decode("utf-8", "replace")
    except Exception:
        return None
    return None


def _text_chunk(ctype: bytes, key: str, text: str) -> bytes:
    if ctype == b"tEXt":
        return key.encode("latin-1") + b"\x00" + text.encode("latin-1")
    if ctype == b"iTXt":
        return (key.encode("utf-8") + b"\x00" + b"\x00\x00" + b"\x00" + b"\x00"
                + text.encode("utf-8"))
    if ctype == b"zTXt":
        return key.encode("latin-1") + b"\x00\x00" + zlib.compress(text.encode("latin-1"))
    raise ValueError(ctype)


def _looks_like_payload(text: str) -> bool:
    try:
        obj = json.loads(text)
    except Exception:
        return False
    return isinstance(obj, dict) and ("ast" in obj or obj.get("format") == "formularly.equation")


def extract_png_payload(data: bytes) -> Optional[Dict[str, Any]]:
    """Return the JSON payload stored in PNG text chunks, if any."""
    best: Optional[Dict[str, Any]] = None
    for ctype, cdata in png_chunks(data):
        if ctype not in (b"tEXt", b"iTXt", b"zTXt"):
            continue
        decoded = _decode_text_chunk(ctype, cdata)
        if not decoded:
            continue
        key, value = decoded
        if key in PAYLOAD_KEYS or _looks_like_payload(value):
            try:
                obj = json.loads(value)
            except Exception:
                continue
            if isinstance(obj, dict):
                if key in PAYLOAD_KEYS:
                    return obj
                best = obj
    return best


def embed_png_payload(png: bytes, payload_json: str, *, key: str = PAYLOAD_KEY,
                      itxt: bool = True) -> bytes:
    """Insert (or replace) a payload text chunk right after ``IHDR``."""
    chunks = png_chunks(png)
    kept: List[Tuple[bytes, bytes]] = []
    for ctype, cdata in chunks:
        if ctype in (b"tEXt", b"iTXt", b"zTXt"):
            decoded = _decode_text_chunk(ctype, cdata)
            if decoded and (decoded[0] == key or _looks_like_payload(decoded[1])):
                continue
        kept.append((ctype, cdata))
    chunk_type = b"iTXt" if itxt else b"tEXt"
    try:
        encoded = _text_chunk(chunk_type, key, payload_json)
    except UnicodeEncodeError:
        chunk_type = b"iTXt"
        encoded = _text_chunk(chunk_type, key, payload_json)
    new_chunk = (chunk_type, encoded)
    if kept and kept[0][0] == b"IHDR":
        kept.insert(1, new_chunk)
    else:
        kept.insert(0, new_chunk)
    return build_png(kept)


def make_solid_png(width: int, height: int, rgba: Tuple[int, int, int, int] = (255, 255, 255, 255)) -> bytes:
    """Pure-stdlib RGBA PNG filled with one colour."""
    width = max(1, int(width))
    height = max(1, int(height))
    row = b"\x00" + bytes(rgba) * width
    raw = row * height
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(raw, 9)
    return build_png([(b"IHDR", ihdr), (b"IDAT", idat), (b"IEND", b"")])


# ---------------------------------------------------------------------------
# SVG metadata
# ---------------------------------------------------------------------------

_META_RE = re.compile(r"<metadata\b[^>]*>(.*?)</metadata>", re.DOTALL | re.IGNORECASE)


def _xml_escape(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def _xml_unescape(text: str) -> str:
    return (text.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
            .replace("&apos;", "'").replace("&amp;", "&"))


def extract_svg_payload(svg: Any) -> Optional[Dict[str, Any]]:
    text = svg.decode("utf-8", "replace") if isinstance(svg, (bytes, bytearray)) else str(svg)
    for raw in _META_RE.findall(text):
        body = raw.strip()
        if body.startswith("<![CDATA[") and body.endswith("]]>"):
            body = body[9:-3]
        body = _xml_unescape(body).strip()
        if not body:
            continue
        try:
            obj = json.loads(body)
        except Exception:
            continue
        if isinstance(obj, dict) and ("ast" in obj or obj.get("format") == "formularly.equation"):
            return obj
    return None


def embed_svg_payload(svg: Any, payload_json: str,
                      key: str = "formularly-equation") -> bytes:
    """Insert or replace the ``<metadata>`` payload in an SVG document."""
    text = svg.decode("utf-8", "replace") if isinstance(svg, (bytes, bytearray)) else str(svg)
    meta = f'<metadata id="{key}">{_xml_escape(payload_json)}</metadata>'
    if _META_RE.search(text):
        text = _META_RE.sub(lambda _m: meta, text, count=1)
    else:
        m = re.search(r"<svg\b[^>]*>", text, re.IGNORECASE | re.DOTALL)
        if not m:
            raise ValueError("not an SVG document")
        text = text[:m.end()] + meta + text[m.end():]
    return text.encode("utf-8")


__all__ = [
    "PAYLOAD_KEY", "PAYLOAD_KEYS", "png_chunks", "build_png", "extract_png_payload",
    "embed_png_payload", "make_solid_png", "extract_svg_payload", "embed_svg_payload",
]
