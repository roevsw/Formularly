"""PNG text-chunk metadata for Formularly equation pictures.

A PNG is a sequence of length/type/data/CRC chunks.  The equation payload
travels in an ``iTXt`` chunk whose keyword is ``Formularly``; the text is the
base64url form of the canonical payload JSON, stored uncompressed so every
language writes identical bytes (compressed iTXt/zTXt chunks are read too).
Only chunk framing is touched: ``IDAT`` and every other chunk stay byte for
byte the same, so the image is untouched and the result is deterministic.
"""
from __future__ import annotations

import struct
import zlib
from typing import Dict, Iterator, List, Optional, Tuple

from .payload import b64url_decode, b64url_encode

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
DEFAULT_KEYWORD = "Formularly"
_TEXT_CHUNKS = (b"tEXt", b"zTXt", b"iTXt")
_KEYWORD_MATCHES = ("formularly", "formularly equation", "formularly-equation",
                     "formularly.equation")


class PngFormatError(ValueError):
    """Raised when bytes are not a structurally valid PNG stream."""


class Chunk:
    __slots__ = ("type", "data", "raw", "offset")

    def __init__(self, type_: bytes, data: bytes, raw: bytes, offset: int):
        self.type = type_
        self.data = data
        self.raw = raw
        self.offset = offset

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return "Chunk(%r, %d bytes)" % (self.type, len(self.data))


def is_png(data: bytes) -> bool:
    return isinstance(data, (bytes, bytearray)) and bytes(data[:8]) == PNG_SIGNATURE


def parse_chunks(data: bytes, *, verify_crc: bool = True) -> List[Chunk]:
    """Split a PNG stream into chunks, checking framing and CRCs."""
    if not isinstance(data, (bytes, bytearray)):
        raise PngFormatError("PNG data must be bytes")
    data = bytes(data)
    if data[:8] != PNG_SIGNATURE:
        raise PngFormatError("missing PNG signature")
    chunks: List[Chunk] = []
    pos = 8
    total = len(data)
    while pos < total:
        if pos + 12 > total:
            raise PngFormatError("truncated PNG chunk header at byte %d" % pos)
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        end = pos + 12 + length
        if end > total:
            raise PngFormatError("truncated PNG chunk %r" % ctype)
        payload = data[pos + 8:pos + 8 + length]
        crc_stored = struct.unpack(">I", data[pos + 8 + length:end])[0]
        if verify_crc:
            crc_calc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
            if crc_calc != crc_stored:
                raise PngFormatError("CRC mismatch in PNG chunk %r" % ctype)
        chunks.append(Chunk(ctype, payload, data[pos:end], pos))
        pos = end
        if ctype == b"IEND":
            break
    if not chunks or chunks[0].type != b"IHDR" or len(chunks[0].data) != 13:
        raise PngFormatError("PNG does not start with a valid IHDR chunk")
    if chunks[-1].type != b"IEND":
        raise PngFormatError("PNG has no IEND chunk")
    return chunks


def make_chunk(ctype: bytes, data: bytes) -> bytes:
    if len(ctype) != 4:
        raise ValueError("PNG chunk type must be four bytes")
    crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)


def png_dimensions(data: bytes) -> Tuple[int, int]:
    """Return ``(width, height)`` in pixels from IHDR."""
    chunks = parse_chunks(data, verify_crc=False)
    ihdr = chunks[0].data
    width, height = struct.unpack(">II", ihdr[:8])
    return width, height


# ---------------------------------------------------------------------------
# Text chunk encoding
# ---------------------------------------------------------------------------

def _encode_itxt(keyword: str, text: bytes) -> bytes:
    kw = keyword.encode("latin-1")
    if not 1 <= len(kw) <= 79:
        raise ValueError("PNG keyword must be 1-79 Latin-1 characters")
    # keyword \0 compression-flag(0 = stored) compression-method language \0 translated \0 text
    return kw + b"\x00" + b"\x00\x00" + b"\x00" + b"\x00" + text


def _decode_text_chunk(ctype: bytes, data: bytes) -> Tuple[str, bytes]:
    """Return ``(keyword, text_bytes)`` for a tEXt/zTXt/iTXt chunk."""
    sep = data.find(b"\x00")
    if sep < 0:
        raise PngFormatError("malformed %s chunk (no keyword separator)" % ctype.decode("latin-1"))
    keyword = data[:sep].decode("latin-1")
    rest = data[sep + 1:]
    if ctype == b"tEXt":
        return keyword, rest
    if ctype == b"zTXt":
        if not rest:
            raise PngFormatError("malformed zTXt chunk")
        try:
            return keyword, zlib.decompress(rest[1:])
        except zlib.error as exc:
            raise PngFormatError("corrupt zTXt chunk") from exc
    # iTXt
    if len(rest) < 2:
        raise PngFormatError("malformed iTXt chunk")
    flag = rest[0]
    rest = rest[2:]  # compression flag + method
    lang_end = rest.find(b"\x00")
    if lang_end < 0:
        raise PngFormatError("malformed iTXt chunk (language tag)")
    rest = rest[lang_end + 1:]
    trans_end = rest.find(b"\x00")
    if trans_end < 0:
        raise PngFormatError("malformed iTXt chunk (translated keyword)")
    text = rest[trans_end + 1:]
    if flag == 1:
        try:
            text = zlib.decompress(text)
        except zlib.error as exc:
            raise PngFormatError("corrupt iTXt chunk") from exc
    return keyword, text


def _is_our_keyword(keyword: str, keyword_filter: Optional[str] = None) -> bool:
    low = keyword.strip().lower()
    if keyword_filter is not None:
        return low == keyword_filter.strip().lower()
    return any(low == candidate or low.startswith(candidate + " ") or low.startswith(candidate + "/")
               for candidate in _KEYWORD_MATCHES)


def png_text_chunks(data: bytes, *, verify_crc: bool = True) -> List[Tuple[str, bytes]]:
    """Every text chunk in the stream as ``(keyword, text_bytes)``."""
    out: List[Tuple[str, bytes]] = []
    for chunk in parse_chunks(data, verify_crc=verify_crc):
        if chunk.type in _TEXT_CHUNKS:
            out.append(_decode_text_chunk(chunk.type, chunk.data))
    return out


# ---------------------------------------------------------------------------
# Payload attach / extract
# ---------------------------------------------------------------------------

def attach_png_payload(png: bytes, payload_json: bytes, *, keyword: str = DEFAULT_KEYWORD) -> bytes:
    """Return a copy of ``png`` carrying ``payload_json`` in an iTXt chunk.

    Any earlier Formularly text chunk is replaced, so calling this twice with
    the same payload yields the same bytes.
    """
    if not isinstance(payload_json, (bytes, bytearray)):
        raise TypeError("payload_json must be bytes")
    payload_json = bytes(payload_json)
    chunks = parse_chunks(png)
    text = b64url_encode(payload_json).encode("ascii")
    new_chunk = make_chunk(b"iTXt", _encode_itxt(keyword, text))
    out = [PNG_SIGNATURE, chunks[0].raw, new_chunk]
    for chunk in chunks[1:]:
        if chunk.type in _TEXT_CHUNKS:
            try:
                kw, _ = _decode_text_chunk(chunk.type, chunk.data)
            except PngFormatError:
                out.append(chunk.raw)
                continue
            if _is_our_keyword(kw, keyword):
                continue
        out.append(chunk.raw)
    return b"".join(out)


def extract_png_payload(png: bytes, *, keyword: Optional[str] = None) -> Optional[bytes]:
    """Recover the payload JSON bytes from a PNG, or ``None`` when absent."""
    try:
        chunks = parse_chunks(png)
    except PngFormatError:
        return None
    for chunk in chunks:
        if chunk.type not in _TEXT_CHUNKS:
            continue
        try:
            kw, text = _decode_text_chunk(chunk.type, chunk.data)
        except PngFormatError:
            continue
        if not _is_our_keyword(kw, keyword):
            continue
        data = _decode_payload_text(text)
        if data is not None:
            return data
    return None


def has_png_payload(png: bytes) -> bool:
    return extract_png_payload(png) is not None


def _decode_payload_text(text: bytes) -> Optional[bytes]:
    raw = text.strip()
    if not raw:
        return None
    if raw.startswith(b"{"):
        return raw
    try:
        decoded = b64url_decode(raw.decode("ascii"))
    except (ValueError, UnicodeDecodeError):
        return None
    return decoded if decoded else None


def strip_png_payload(png: bytes, *, keyword: str = DEFAULT_KEYWORD) -> bytes:
    """Remove Formularly text chunks, leaving the picture unchanged."""
    chunks = parse_chunks(png)
    out = [PNG_SIGNATURE, chunks[0].raw]
    for chunk in chunks[1:]:
        if chunk.type in _TEXT_CHUNKS:
            try:
                kw, _ = _decode_text_chunk(chunk.type, chunk.data)
            except PngFormatError:
                out.append(chunk.raw)
                continue
            if _is_our_keyword(kw, keyword):
                continue
        out.append(chunk.raw)
    return b"".join(out)


def png_info(data: bytes) -> Dict[str, object]:
    """Summary of the IHDR fields and text keywords, for inspection output."""
    chunks = parse_chunks(data, verify_crc=False)
    ihdr = chunks[0].data
    width, height, depth, colour, comp, filt, interlace = struct.unpack(">IIBBBBB", ihdr)
    keywords = []
    for chunk in chunks:
        if chunk.type in _TEXT_CHUNKS:
            try:
                kw, _ = _decode_text_chunk(chunk.type, chunk.data)
            except PngFormatError:
                continue
            keywords.append(kw)
    return {
        "width": width, "height": height, "bit_depth": depth, "colour_type": colour,
        "compression": comp, "filter": filt, "interlace": interlace,
        "text_keywords": keywords, "chunks": [c.type.decode("latin-1") for c in chunks],
    }


def iter_text_chunks(data: bytes) -> Iterator[Tuple[str, bytes]]:
    for chunk in parse_chunks(data, verify_crc=False):
        if chunk.type in _TEXT_CHUNKS:
            try:
                yield _decode_text_chunk(chunk.type, chunk.data)
            except PngFormatError:
                continue
