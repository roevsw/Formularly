"""Minimal, deterministic PNG writer and reader (standard library only).

The encoder writes 8-bit RGBA (colour type 6) images with filter type 0 and a
single zlib-compressed ``IDAT`` chunk.  Text travels in standard PNG chunks:

* ``tEXt`` - Latin-1 ``keyword\\0text`` (used for short ASCII records such as
  ``Software`` and ``formularly.metrics``);
* ``iTXt`` - UTF-8 ``keyword\\0<flag><method><language>\\0<translated>\\0<text>``
  (used for the JSON payload).  Payload chunks are written uncompressed so the
  embedded bytes are identical on every platform; readers accept both stored
  and zlib-compressed ``iTXt``.

Chunk CRCs, ordering and the decompressed image size are verified on read.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class PNGError(ValueError):
    """Raised for malformed or unsupported PNG data."""


@dataclass(frozen=True)
class PNGChunk:
    type: str
    data: bytes
    offset: int


@dataclass(frozen=True)
class PNGInfo:
    width: int
    height: int
    bit_depth: int
    color_type: int
    interlace: int
    chunks: Tuple[PNGChunk, ...]
    text: Dict[str, str]
    itxt: Dict[str, str]


def _check_keyword(keyword: str) -> bytes:
    if not isinstance(keyword, str):
        raise PNGError("PNG text keyword must be a string")
    try:
        raw = keyword.encode("latin-1")
    except UnicodeEncodeError as exc:
        raise PNGError(f"PNG text keyword must be Latin-1: {keyword!r}") from exc
    if not (1 <= len(raw) <= 79):
        raise PNGError("PNG text keyword must be 1..79 bytes")
    if raw[0] == 32 or raw[-1] == 32 or b"  " in raw:
        raise PNGError("PNG text keyword has invalid spacing")
    for b in raw:
        if b < 32 or b > 126:
            raise PNGError("PNG text keyword must be printable Latin-1")
    return raw


def make_chunk(chunk_type: bytes, data: bytes) -> bytes:
    if len(chunk_type) != 4:
        raise PNGError("chunk type must be four ASCII letters")
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def text_chunk(keyword: str, text: str) -> bytes:
    """Encode a ``tEXt`` chunk (Latin-1 text)."""
    key = _check_keyword(keyword)
    try:
        body = text.encode("latin-1")
    except UnicodeEncodeError as exc:
        raise PNGError(f"tEXt value for {keyword!r} must be Latin-1") from exc
    return make_chunk(b"tEXt", key + b"\x00" + body)


def itxt_chunk(keyword: str, text: str, *, compressed: bool = False,
               language: str = "", translated: str = "") -> bytes:
    """Encode an ``iTXt`` chunk (UTF-8 text)."""
    key = _check_keyword(keyword)
    try:
        lang_raw = language.encode("ascii")
        translated_raw = translated.encode("utf-8")
        text_raw = text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise PNGError("invalid iTXt language or text encoding") from exc
    if b"\x00" in lang_raw or b"\x00" in translated_raw:
        raise PNGError("iTXt language/translated keyword contains NUL")
    flag = b"\x01" if compressed else b"\x00"
    method = b"\x00"
    payload = text_raw if not compressed else zlib.compress(text_raw, 9)
    data = key + b"\x00" + flag + method + lang_raw + b"\x00" + translated_raw + b"\x00" + payload
    return make_chunk(b"iTXt", data)


def encode_rgba_png(width: int, height: int, rgba: bytes, *,
                    text: Sequence[Tuple[str, str]] = (),
                    itxt: Sequence[Tuple[str, str]] = ()) -> bytes:
    """Encode raw RGBA rows (top-to-bottom) as a deterministic PNG."""
    if width <= 0 or height <= 0:
        raise PNGError("PNG width and height must be positive")
    expected = width * height * 4
    if len(rgba) != expected:
        raise PNGError(f"RGBA buffer is {len(rgba)} bytes, expected {expected}")
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)  # filter type 0 (None)
        raw.extend(rgba[y * stride:(y + 1) * stride])
    parts = [PNG_SIGNATURE, make_chunk(b"IHDR", ihdr)]
    for keyword, value in text:
        parts.append(text_chunk(keyword, value))
    for keyword, value in itxt:
        # Stored (uncompressed) iTXt keeps the payload bytes independent of zlib.
        parts.append(itxt_chunk(keyword, value, compressed=False))
    parts.append(make_chunk(b"IDAT", zlib.compress(bytes(raw), 9)))
    parts.append(make_chunk(b"IEND", b""))
    return b"".join(parts)


def _read_u32(data: bytes, pos: int, what: str) -> int:
    if pos + 4 > len(data):
        raise PNGError(f"truncated PNG while reading {what}")
    return struct.unpack(">I", data[pos:pos + 4])[0]


def iter_chunks(png: bytes) -> List[PNGChunk]:
    """Parse and CRC-check every chunk up to ``IEND``."""
    if not isinstance(png, (bytes, bytearray)):
        raise PNGError("PNG input must be bytes")
    data = bytes(png)
    if not data.startswith(PNG_SIGNATURE):
        raise PNGError("missing PNG signature")
    pos = len(PNG_SIGNATURE)
    chunks: List[PNGChunk] = []
    seen_iend = False
    while pos < len(data):
        start = pos
        length = _read_u32(data, pos, "chunk length")
        pos += 4
        if pos + 4 > len(data):
            raise PNGError("truncated PNG chunk type")
        ctype = data[pos:pos + 4]
        pos += 4
        if pos + length + 4 > len(data):
            raise PNGError("truncated PNG chunk body")
        body = data[pos:pos + length]
        pos += length
        crc_stored = _read_u32(data, pos, "chunk CRC")
        pos += 4
        crc_actual = zlib.crc32(ctype + body) & 0xFFFFFFFF
        if crc_stored != crc_actual:
            raise PNGError(f"CRC mismatch in {ctype.decode('latin-1', 'replace')} chunk")
        try:
            ctype_str = ctype.decode("ascii")
        except UnicodeDecodeError as exc:
            raise PNGError("non-ASCII PNG chunk type") from exc
        if len(ctype_str) != 4 or not all(
                ("A" <= c <= "Z") or ("a" <= c <= "z") for c in ctype_str):
            raise PNGError(f"invalid PNG chunk type {ctype_str!r}")
        chunks.append(PNGChunk(ctype_str, body, start))
        if ctype == b"IEND":
            seen_iend = True
            break
    if not seen_iend:
        raise PNGError("PNG has no IEND chunk")
    if not chunks or chunks[0].type != "IHDR":
        raise PNGError("PNG must start with IHDR")
    return chunks


def _decode_text_chunk(body: bytes, chunk_type: str) -> Tuple[str, str]:
    sep = body.find(b"\x00")
    if sep < 0:
        raise PNGError(f"{chunk_type} chunk has no keyword separator")
    keyword_raw = body[:sep]
    try:
        keyword = keyword_raw.decode("latin-1")
    except UnicodeDecodeError as exc:  # latin-1 never fails; kept for clarity
        raise PNGError("invalid text keyword") from exc
    _check_keyword(keyword)
    rest = body[sep + 1:]
    if chunk_type == "tEXt":
        return keyword, rest.decode("latin-1")
    # iTXt: flag, method, language\0translated\0text
    if len(rest) < 2:
        raise PNGError("truncated iTXt chunk")
    flag, method = rest[0], rest[1]
    if flag not in (0, 1) or method != 0:
        raise PNGError("unsupported iTXt compression")
    rest = rest[2:]
    sep1 = rest.find(b"\x00")
    sep2 = rest.find(b"\x00", sep1 + 1) if sep1 >= 0 else -1
    if sep1 < 0 or sep2 < 0:
        raise PNGError("truncated iTXt header")
    text_raw = rest[sep2 + 1:]
    if flag == 1:
        try:
            text_raw = zlib.decompress(text_raw)
        except zlib.error as exc:
            raise PNGError(f"bad compressed iTXt text: {exc}") from exc
    try:
        return keyword, text_raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PNGError("iTXt text is not UTF-8") from exc


def parse_png(png: bytes, *, verify_image: bool = True) -> PNGInfo:
    """Parse a PNG, verify chunk CRCs and (optionally) the image stream."""
    chunks = iter_chunks(png)
    ihdr = chunks[0].data
    if len(ihdr) != 13:
        raise PNGError("IHDR must be 13 bytes")
    width, height, bit_depth, color_type, compression, filter_method, interlace = struct.unpack(
        ">IIBBBBB", ihdr
    )
    if width == 0 or height == 0:
        raise PNGError("zero PNG dimension")
    if compression != 0 or filter_method != 0 or interlace != 0:
        raise PNGError("unsupported PNG compression/filter/interlace")
    if bit_depth != 8 or color_type not in (0, 2, 4, 6):
        raise PNGError("unsupported PNG pixel format")
    text: Dict[str, str] = {}
    itxt: Dict[str, str] = {}
    idat = bytearray()
    seen_idat = False
    for chunk in chunks[1:]:
        if chunk.type == "IEND":
            break
        if chunk.type == "IDAT":
            seen_idat = True
            idat.extend(chunk.data)
        elif chunk.type == "tEXt":
            k, v = _decode_text_chunk(chunk.data, "tEXt")
            text.setdefault(k, v)
        elif chunk.type == "iTXt":
            k, v = _decode_text_chunk(chunk.data, "iTXt")
            itxt.setdefault(k, v)
        elif chunk.type == "zTXt":
            sep = chunk.data.find(b"\x00")
            if sep > 0 and len(chunk.data) > sep + 2 and chunk.data[sep + 1] == 0:
                try:
                    k = chunk.data[:sep].decode("latin-1")
                    v = zlib.decompress(chunk.data[sep + 2:]).decode("latin-1")
                    text.setdefault(k, v)
                except Exception:  # noqa: BLE001 - unknown zTXt is ignored
                    pass
    if not seen_idat:
        raise PNGError("PNG has no IDAT chunk")
    if verify_image:
        bpp = {0: 1, 2: 3, 4: 2, 6: 4}[color_type]
        stride = width * bpp
        try:
            raw = zlib.decompress(bytes(idat))
        except zlib.error as exc:
            raise PNGError(f"bad IDAT stream: {exc}") from exc
        if len(raw) != (stride + 1) * height:
            raise PNGError("IDAT decompressed size does not match IHDR")
    return PNGInfo(width=width, height=height, bit_depth=bit_depth,
                   color_type=color_type, interlace=interlace,
                   chunks=tuple(chunks), text=text, itxt=itxt)


def png_text_map(png: bytes) -> Dict[str, str]:
    """Return every textual entry; ``iTXt`` entries override ``tEXt``."""
    info = parse_png(png, verify_image=False)
    merged = dict(info.text)
    merged.update(info.itxt)
    return merged


def read_png_text(png: bytes, keyword: str) -> Optional[str]:
    return png_text_map(png).get(keyword)


def decode_rgba(png: bytes) -> Tuple[int, int, bytearray]:
    """Decode 8-bit RGBA PNG (colour type 6, or grey/RGB widened to RGBA)."""
    info = parse_png(png, verify_image=True)
    idat = b"".join(c.data for c in info.chunks if c.type == "IDAT")
    raw = zlib.decompress(idat)
    bpp = {0: 1, 2: 3, 4: 2, 6: 4}[info.color_type]
    stride = info.width * bpp
    out = bytearray()
    prev = bytearray(stride)
    pos = 0
    for _y in range(info.height):
        ftype = raw[pos]
        pos += 1
        line = bytearray(raw[pos:pos + stride])
        pos += stride
        if ftype == 1:  # Sub
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif ftype == 2:  # Up
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ftype == 3:  # Average
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:  # Paeth
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 0xFF
        elif ftype != 0:
            raise PNGError(f"unsupported PNG filter type {ftype}")
        prev = line
        if info.color_type == 6:
            out.extend(line)
        elif info.color_type == 2:
            for i in range(0, stride, 3):
                out.extend(line[i:i + 3])
                out.append(255)
        elif info.color_type == 0:
            for i in range(stride):
                v = line[i]
                out.extend((v, v, v, 255))
        elif info.color_type == 4:
            for i in range(0, stride, 2):
                v = line[i]
                out.extend((v, v, v, line[i + 1]))
    return info.width, info.height, out
