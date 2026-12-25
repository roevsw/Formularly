"""PNG text-chunk metadata reader/writer and a small deterministic encoder.

The high-DPI fallback picture of a Formularly equation carries the same JSON
payload as the package copy, so a pasted or copied picture can be turned back
into an editable equation.  Text is stored in an ``iTXt`` chunk (UTF-8, no
compression) under the keyword ``formularly.equation`` and mirrored in an
ASCII ``tEXt`` chunk for readers that only understand ``tEXt``.
"""
from __future__ import annotations

import struct
import zlib
from typing import Callable, Dict, Iterator, List, Optional, Tuple

from .contract import PNG_PAYLOAD_ALIASES, PNG_PAYLOAD_KEYS

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
TEXT_CHUNKS = {b"tEXt", b"zTXt", b"iTXt"}


class PngError(ValueError):
    pass


def iter_chunks(data: bytes) -> Iterator[Tuple[bytes, bytes]]:
    if not data.startswith(PNG_SIGNATURE):
        raise PngError("not a PNG file")
    pos = len(PNG_SIGNATURE)
    n = len(data)
    while pos + 8 <= n:
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        ctype = data[pos + 4:pos + 8]
        start = pos + 8
        end = start + length
        if end + 4 > n:
            raise PngError("truncated PNG chunk")
        yield ctype, data[start:end]
        pos = end + 4
        if ctype == b"IEND":
            break


def split_chunks(data: bytes) -> List[Tuple[bytes, bytes]]:
    return list(iter_chunks(data))


def _chunk(ctype: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)


def png_size(data: bytes) -> Tuple[int, int]:
    for ctype, payload in iter_chunks(data):
        if ctype == b"IHDR" and len(payload) >= 8:
            w, h = struct.unpack(">II", payload[:8])
            return int(w), int(h)
    raise PngError("PNG has no IHDR chunk")


def _parse_text_chunk(ctype: bytes, payload: bytes) -> Optional[Tuple[str, str]]:
    try:
        if ctype == b"tEXt":
            kw, _, text = payload.partition(b"\x00")
            return kw.decode("latin-1"), text.decode("latin-1")
        if ctype == b"zTXt":
            kw, _, rest = payload.partition(b"\x00")
            if not rest:
                return None
            text = zlib.decompress(rest[1:]).decode("latin-1")
            return kw.decode("latin-1"), text
        if ctype == b"iTXt":
            kw, _, rest = payload.partition(b"\x00")
            if len(rest) < 2:
                return None
            comp_flag = rest[0]
            rest = rest[2:]
            _lang, _, rest = rest.partition(b"\x00")
            _trans, _, rest = rest.partition(b"\x00")
            raw = zlib.decompress(rest) if comp_flag else rest
            return kw.decode("latin-1"), raw.decode("utf-8")
    except Exception:  # noqa: BLE001
        return None
    return None


def read_png_text(data: bytes) -> Dict[str, str]:
    """Return all text chunks keyed by keyword; iTXt wins over tEXt."""
    out: Dict[str, str] = {}
    priority: Dict[str, int] = {}
    for ctype, payload in iter_chunks(data):
        if ctype not in TEXT_CHUNKS:
            continue
        parsed = _parse_text_chunk(ctype, payload)
        if parsed is None:
            continue
        kw, text = parsed
        rank = 2 if ctype == b"iTXt" else (1 if ctype == b"tEXt" else 0)
        if kw not in out or rank >= priority.get(kw, -1):
            out[kw] = text
            priority[kw] = rank
    return out


def read_equation_payload(data: bytes) -> Optional[str]:
    """Return the JSON payload text stored in a PNG, if any."""
    text = read_png_text(data)
    for key in PNG_PAYLOAD_KEYS:
        if key in text and text[key].strip():
            return text[key]
    lowered = {k.lower(): v for k, v in text.items()}
    for key in ("formularly.equation", "formularly:equation", "feq.equation",
                "formularlyequation"):
        if key in lowered and lowered[key].strip():
            return lowered[key]
    return None


def _iTXt(keyword: str, text: str) -> bytes:
    payload = (keyword.encode("latin-1") + b"\x00\x00\x00\x00\x00" +
               text.encode("utf-8"))
    return _chunk(b"iTXt", payload)


def _tEXt(keyword: str, text: str) -> bytes:
    try:
        raw = text.encode("latin-1")
    except UnicodeEncodeError:
        raw = text.encode("ascii", "backslashreplace")
    return _chunk(b"tEXt", keyword.encode("latin-1") + b"\x00" + raw)


def write_png_text(data: bytes, entries: Dict[str, str], *,
                   ascii_mirror: bool = True) -> bytes:
    """Insert UTF-8 iTXt chunks (and ASCII tEXt mirrors) before IEND.

    Existing text chunks with the same keywords are replaced so repeated
    updates do not grow the file.
    """
    keys = set(entries)
    out = bytearray(PNG_SIGNATURE)
    wrote = False
    for ctype, payload in iter_chunks(data):
        if ctype == b"IEND":
            if not wrote:
                for kw, text in entries.items():
                    out += _iTXt(kw, text)
                    if ascii_mirror and kw in PNG_PAYLOAD_KEYS:
                        ascii_text = text.encode("ascii", "backslashreplace").decode("ascii")
                        out += _tEXt("FormularlyEquation", ascii_text)
                wrote = True
            out += _chunk(ctype, payload)
            continue
        if ctype in TEXT_CHUNKS:
            parsed = _parse_text_chunk(ctype, payload)
            if parsed is not None and parsed[0] in keys:
                continue
            if parsed is not None and parsed[0] == "FormularlyEquation" and ascii_mirror:
                continue
        out += _chunk(ctype, payload)
    if not wrote:
        raise PngError("PNG has no IEND chunk")
    return bytes(out)


def strip_equation_payload(data: bytes) -> bytes:
    out = bytearray(PNG_SIGNATURE)
    for ctype, payload in iter_chunks(data):
        if ctype in TEXT_CHUNKS:
            parsed = _parse_text_chunk(ctype, payload)
            if parsed is not None and (parsed[0] in PNG_PAYLOAD_KEYS or
                                       parsed[0] == "FormularlyEquation"):
                continue
        out += _chunk(ctype, payload)
    return bytes(out)


# --- minimal encoder --------------------------------------------------------
def encode_png(width: int, height: int,
               pixel: Optional[Callable[[int, int], Tuple[int, int, int, int]]] = None
               ) -> bytes:
    """Encode an 8-bit RGBA PNG.  ``pixel(x, y)`` returns (r, g, b, a)."""
    width = max(1, int(width))
    height = max(1, int(height))
    bg = (0, 0, 0, 0)
    rows = bytearray()
    for y in range(height):
        rows.append(0)  # filter: None
        for x in range(width):
            r, g, b, a = pixel(x, y) if pixel is not None else bg
            rows += bytes((r & 255, g & 255, b & 255, a & 255))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (PNG_SIGNATURE + _chunk(b"IHDR", ihdr) +
            _chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + _chunk(b"IEND", b""))


def placeholder_png(width_px: int, height_px: int, *,
                    ascent_ratio: float = 0.78) -> bytes:
    """Deterministic last-resort picture: framed box with a baseline rule.

    Used only when no vector rasteriser is available; the SVG remains the
    authoritative picture and the PNG still carries the payload.
    """
    w = max(8, int(width_px))
    h = max(8, int(height_px))
    base_y = min(h - 2, max(1, int(round(h * ascent_ratio))))
    ink = (60, 60, 60, 255)
    faint = (60, 60, 60, 90)

    def pixel(x: int, y: int) -> Tuple[int, int, int, int]:
        if (x in (0, w - 1)) or (y in (0, h - 1)):
            return ink
        if y == base_y and 2 <= x < w - 2:
            return faint
        return (0, 0, 0, 0)

    return encode_png(w, h, pixel)
