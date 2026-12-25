"""Bounds-checked PNG chunk reader and text-payload extractor.

Formularly pictures carry their lossless JSON payload in PNG text chunks
(``tEXt``/``iTXt``/``zTXt``).  This module walks the chunk stream without
decoding image data, verifies chunk CRCs, bounds every chunk and every
decompressed text block, and classifies text values as equation payloads.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Tuple

from .canonical import PayloadVerdict, classify_bytes
from .errors import ImageError
from .limits import PngLimits, PayloadLimits, DEFAULT_LIMITS

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_CRITICAL = frozenset({b"IHDR", b"PLTE", b"IDAT", b"IEND"})
_VALID_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
_TEXT_CHUNKS = {b"tEXt", b"iTXt", b"zTXt"}


@dataclass
class PngText:
    keyword: str
    text: str
    chunk: str
    encoding: str = "latin-1"


@dataclass
class PngInfo:
    width: int = 0
    height: int = 0
    bit_depth: int = 0
    color_type: int = 0
    interlace: int = 0
    dpi: Optional[int] = None
    chunks: int = 0
    texts: List[PngText] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "width": self.width,
            "height": self.height,
            "bit_depth": self.bit_depth,
            "color_type": self.color_type,
            "interlace": self.interlace,
            "dpi": self.dpi,
            "chunks": self.chunks,
            "texts": [{"keyword": t.keyword, "chunk": t.chunk, "bytes": len(t.text.encode("utf-8"))}
                      for t in self.texts],
        }


def _decompress_bounded(blob: bytes, limit: int, code: str = "png.text_too_large") -> bytes:
    dec = zlib.decompressobj()
    try:
        out = dec.decompress(blob, limit + 1)
    except zlib.error as exc:
        raise ImageError("png.zlib", str(exc)) from exc
    if len(out) > limit or dec.unconsumed_tail:
        raise ImageError(code, f"decompressed text exceeds {limit} bytes")
    try:
        tail = dec.flush()
    except zlib.error as exc:
        raise ImageError("png.zlib", str(exc)) from exc
    out += tail
    if len(out) > limit:
        raise ImageError(code, f"decompressed text exceeds {limit} bytes")
    if not dec.eof:
        raise ImageError("png.zlib", "truncated compressed text")
    return out


def _decode_keyword(raw: bytes) -> str:
    if not raw or len(raw) > 79:
        raise ImageError("png.invalid", "text keyword length is out of range")
    try:
        keyword = raw.decode("latin-1")
    except UnicodeDecodeError as exc:  # pragma: no cover - latin-1 never fails
        raise ImageError("png.invalid", "text keyword is not Latin-1") from exc
    if "\x00" in keyword or any(ord(c) < 0x20 or ord(c) == 0x7F for c in keyword):
        raise ImageError("png.invalid", "control character in text keyword")
    if keyword.startswith(" ") or keyword.endswith(" ") or "  " in keyword:
        raise ImageError("png.invalid", "invalid spacing in text keyword")
    return keyword


def _parse_text_chunk(ctype: bytes, data: bytes, lim: PngLimits) -> PngText:
    sep = data.find(b"\x00")
    if sep < 0:
        raise ImageError("png.invalid", "text chunk has no keyword separator")
    keyword = _decode_keyword(data[:sep])
    rest = data[sep + 1:]
    if ctype == b"tEXt":
        try:
            text = rest.decode("latin-1")
        except UnicodeDecodeError as exc:  # pragma: no cover
            raise ImageError("png.invalid", str(exc)) from exc
        encoding = "latin-1"
    elif ctype == b"zTXt":
        if not rest:
            raise ImageError("png.invalid", "zTXt chunk has no compression method")
        method = rest[0]
        if method != 0:
            raise ImageError("png.invalid", f"unsupported zTXt compression method {method}")
        text = _decompress_bounded(rest[1:], lim.max_text_bytes).decode("latin-1")
        encoding = "latin-1"
    else:  # iTXt
        if len(rest) < 2:
            raise ImageError("png.invalid", "iTXt chunk is truncated")
        comp_flag = rest[0]
        comp_method = rest[1]
        if comp_flag not in (0, 1):
            raise ImageError("png.invalid", "iTXt compression flag must be 0 or 1")
        if comp_method != 0:
            raise ImageError("png.invalid", f"unsupported iTXt compression method {comp_method}")
        body = rest[2:]
        parts = body.split(b"\x00", 2)
        if len(parts) != 3:
            raise ImageError("png.invalid", "iTXt chunk is missing separators")
        language, translated, payload = parts[0], parts[1], parts[2]
        if len(language) > 64 or len(translated) > 256:
            raise ImageError("png.invalid", "iTXt language or translated keyword is too long")
        if comp_flag == 1:
            payload = _decompress_bounded(payload, lim.max_text_bytes)
        try:
            text = payload.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ImageError("png.encoding", f"iTXt text is not UTF-8: {exc}") from exc
        encoding = "utf-8"
    if len(text) > lim.max_text_bytes:
        raise ImageError("png.text_too_large", "text chunk exceeds limit")
    return PngText(keyword=keyword, text=text, chunk=ctype.decode("ascii"), encoding=encoding)


def inspect_png(data: bytes, limits: Optional[PngLimits] = None) -> PngInfo:
    """Validate the PNG chunk stream and return image facts and text chunks."""
    lim = limits or DEFAULT_LIMITS.png
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ImageError("png.invalid_input", "PNG input must be bytes")
    raw = bytes(data)
    if len(raw) > lim.max_bytes:
        raise ImageError("png.too_large", f"PNG exceeds {lim.max_bytes} bytes")
    if not raw.startswith(PNG_SIGNATURE):
        raise ImageError("png.signature", "missing PNG signature")
    info = PngInfo()
    pos = len(PNG_SIGNATURE)
    seen_ihdr = False
    seen_iend = False
    seen_idat = False
    text_total = 0
    while pos < len(raw):
        if pos + 8 > len(raw):
            raise ImageError("png.truncated", "truncated chunk header")
        length, ctype = struct.unpack(">I4s", raw[pos:pos + 8])
        if any(b < 65 or b > 122 or not chr(b).isalpha() for b in ctype):
            raise ImageError("png.invalid", "chunk type is not four ASCII letters")
        if length > lim.max_chunk_bytes:
            raise ImageError("png.chunk_too_large", f"chunk length {length} exceeds limit")
        end = pos + 12 + length
        if end > len(raw):
            raise ImageError("png.truncated", f"chunk {ctype.decode('ascii')} is truncated")
        chunk_data = raw[pos + 8:pos + 8 + length]
        stored_crc = struct.unpack(">I", raw[pos + 8 + length:end])[0]
        actual_crc = zlib.crc32(ctype)
        actual_crc = zlib.crc32(chunk_data, actual_crc) & 0xFFFFFFFF
        if stored_crc != actual_crc:
            raise ImageError("png.crc", f"CRC mismatch in chunk {ctype.decode('ascii')}")
        info.chunks += 1
        if info.chunks > lim.max_chunks:
            raise ImageError("png.too_many_chunks", f"more than {lim.max_chunks} chunks")
        pos = end
        if not seen_ihdr and ctype != b"IHDR":
            raise ImageError("png.invalid", "first chunk is not IHDR")
        if ctype == b"IHDR":
            if seen_ihdr or length != 13:
                raise ImageError("png.invalid", "duplicate or malformed IHDR")
            seen_ihdr = True
            width, height, depth, color, comp, filt, interlace = struct.unpack(">IIBBBBB", chunk_data)
            if width == 0 or height == 0 or width > lim.max_width or height > lim.max_height:
                raise ImageError("png.dimensions", f"image size {width}x{height} is out of range")
            if color not in _VALID_DEPTHS or depth not in _VALID_DEPTHS[color]:
                raise ImageError("png.header_invalid", "invalid colour type or bit depth")
            if comp != 0 or filt != 0 or interlace not in (0, 1):
                raise ImageError("png.header_invalid", "invalid compression, filter or interlace")
            info.width, info.height = width, height
            info.bit_depth, info.color_type = depth, color
            info.interlace = interlace
        elif ctype == b"IDAT":
            if not seen_ihdr:
                raise ImageError("png.invalid", "IDAT before IHDR")
            seen_idat = True
        elif ctype == b"IEND":
            if length != 0:
                raise ImageError("png.invalid", "IEND chunk must be empty")
            seen_iend = True
            if pos != len(raw):
                raise ImageError("png.trailing_data", "bytes after IEND")
            break
        elif ctype in _TEXT_CHUNKS:
            if len(info.texts) >= lim.max_text_chunks:
                raise ImageError("png.too_many_text_chunks", "too many text chunks")
            text = _parse_text_chunk(ctype, chunk_data, lim)
            text_total += len(text.text)
            if text_total > lim.max_total_text:
                raise ImageError("png.text_too_large", "total text exceeds limit")
            info.texts.append(text)
        elif ctype == b"pHYs" and length == 9:
            ppx, ppy, unit = struct.unpack(">IIB", chunk_data)
            if unit == 1 and ppx > 0:
                info.dpi = int(round(ppx * 0.0254))
        elif ctype not in _CRITICAL and ctype[0:1].isupper():
            raise ImageError("png.unknown_critical_chunk",
                             f"unknown critical chunk {ctype.decode('ascii')}")
    if not seen_ihdr or not seen_idat or not seen_iend:
        raise ImageError("png.truncated", "missing IHDR, IDAT or IEND")
    return info


def extract_png_payloads(data: bytes, limits: Optional[PngLimits] = None, *,
                         payload_limits: Optional[PayloadLimits] = None,
                         keywords: Optional[Iterable[str]] = None
                         ) -> Tuple[PngInfo, List[Tuple[PngText, PayloadVerdict]]]:
    """Return PNG facts and every text chunk that looks like an equation payload."""
    lim = limits or DEFAULT_LIMITS.png
    plim = payload_limits or DEFAULT_LIMITS.payload
    info = inspect_png(data, lim)
    wanted = None if keywords is None else {k.casefold() for k in keywords}
    out: List[Tuple[PngText, PayloadVerdict]] = []
    for text in info.texts:
        key = text.keyword.casefold()
        stripped = text.text.lstrip("\ufeff \t\r\n")
        looks_json = stripped.startswith("{") or stripped.startswith("[")
        marked = wanted is not None and key in wanted
        if wanted is None and not looks_json and "formularly" not in text.text.casefold():
            continue
        if wanted is not None and not marked and not looks_json:
            continue
        verdict = classify_bytes(text.text.encode("utf-8"), limits=plim)
        if verdict.status == "unknown" and not marked:
            continue
        out.append((text, verdict))
    return info, out
