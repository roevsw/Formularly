"""PNG, ICO and ICNS encoders and decoders.

Only the standard library is used, so the pipeline does not depend on
platform tools such as ``iconutil`` or ``icotool``.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _chunk(tag: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)


def encode_png(width: int, height: int, rgba: bytes, *, level: int = 9) -> bytes:
    """Encode straight (non-premultiplied) 8-bit RGBA rows as a PNG file.

    Each row uses the Sub filter when it pays for itself and no filter
    otherwise, which keeps gradients small without any third-party encoder.
    """
    if len(rgba) != width * height * 4:
        raise ValueError(f"expected {width * height * 4} bytes, got {len(rgba)}")
    stride = width * 4
    out = bytearray()
    for y in range(height):
        row = rgba[y * stride:(y + 1) * stride]
        sub = bytes((row[i] - (row[i - 4] if i >= 4 else 0)) & 0xFF for i in range(stride))
        raw_sum = sum(b if b < 128 else 256 - b for b in row)
        sub_sum = sum(b if b < 128 else 256 - b for b in sub)
        if sub_sum < raw_sum:
            out.append(1)
            out += sub
        else:
            out.append(0)
            out += row
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        PNG_SIGNATURE
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(out), level))
        + _chunk(b"IEND", b"")
    )


@dataclass(frozen=True)
class PngHeader:
    width: int
    height: int
    bit_depth: int
    color_type: int
    interlace: int


def read_png_header(data: bytes) -> PngHeader:
    """Return the IHDR fields of a PNG byte string, checking its signature."""
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("not a PNG file")
    if data[12:16] != b"IHDR":
        raise ValueError("PNG does not start with IHDR")
    width, height, depth, color, _comp, _filter, interlace = struct.unpack(">IIBBBBB", data[16:29])
    return PngHeader(width, height, depth, color, interlace)


def decode_png_size(data: bytes) -> tuple[int, int]:
    header = read_png_header(data)
    return header.width, header.height


# ---------------------------------------------------------------------------
# ICO


@dataclass(frozen=True)
class IcoEntry:
    width: int
    height: int
    bit_count: int
    planes: int
    length: int
    offset: int
    encoding: str  # "png" or "bmp"


def _bmp_entry(width: int, height: int, rgba: bytes) -> bytes:
    """A 32-bit bottom-up DIB with an empty AND mask, as stored inside .ico."""
    stride = width * 4
    pixels = bytearray()
    for y in range(height - 1, -1, -1):
        row = rgba[y * stride:(y + 1) * stride]
        for x in range(0, stride, 4):
            r, g, b, a = row[x:x + 4]
            pixels += bytes((b, g, r, a))
    mask_row = ((width + 31) // 32) * 4
    mask = bytes(mask_row * height)
    header = struct.pack(
        "<IiiHHIIiiII",
        40, width, height * 2, 1, 32, 0, len(pixels) + len(mask), 0, 0, 0, 0,
    )
    return header + bytes(pixels) + mask


def build_ico(images: list[tuple[int, bytes, str]]) -> bytes:
    """Assemble an .ico container from ``(size, data, encoding)`` items.

    ``data`` is PNG bytes when ``encoding`` is ``"png"`` and raw RGBA bytes
    when it is ``"bmp"``. Entries must be square.
    """
    prepared = []
    for size, data, encoding in images:
        if encoding == "png":
            payload = data
            w, h = decode_png_size(data)
            if (w, h) != (size, size):
                raise ValueError(f"PNG entry says {w}x{h}, expected {size}x{size}")
        elif encoding == "bmp":
            payload = _bmp_entry(size, size, data)
        else:
            raise ValueError(f"unknown icon encoding {encoding!r}")
        prepared.append((size, payload))
    prepared.sort(key=lambda item: item[0])

    header = struct.pack("<HHH", 0, 1, len(prepared))
    directory = bytearray()
    offset = 6 + 16 * len(prepared)
    for size, payload in prepared:
        directory += struct.pack(
            "<BBBBHHII",
            0 if size >= 256 else size,
            0 if size >= 256 else size,
            0,
            0,
            1,
            32,
            len(payload),
            offset,
        )
        offset += len(payload)
    body = b"".join(payload for _, payload in prepared)
    return header + bytes(directory) + body


def parse_ico(data: bytes) -> list[IcoEntry]:
    """Read the directory of an .ico file and validate every entry bounds."""
    if len(data) < 6:
        raise ValueError("ICO too short")
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    if reserved != 0 or kind != 1:
        raise ValueError("not an icon file")
    if count == 0:
        raise ValueError("icon file has no images")
    entries: list[IcoEntry] = []
    for index in range(count):
        start = 6 + 16 * index
        if start + 16 > len(data):
            raise ValueError("ICO directory is truncated")
        width, height, _colors, _reserved, planes, bit_count, length, offset = struct.unpack(
            "<BBBBHHII", data[start:start + 16]
        )
        width = width or 256
        height = height or 256
        if offset + length > len(data):
            raise ValueError(f"ICO entry {index} runs past the end of the file")
        payload = data[offset:offset + length]
        if payload.startswith(PNG_SIGNATURE):
            encoding = "png"
            if decode_png_size(payload) != (width, height):
                raise ValueError(f"ICO entry {index} PNG size disagrees with the directory")
        elif struct.unpack("<I", payload[:4])[0] == 40:
            encoding = "bmp"
            bi_width, bi_height = struct.unpack("<ii", payload[4:12])
            if bi_width != width or bi_height != height * 2:
                raise ValueError(f"ICO entry {index} DIB size disagrees with the directory")
        else:
            raise ValueError(f"ICO entry {index} is neither PNG nor DIB")
        entries.append(IcoEntry(width, height, bit_count, planes, length, offset, encoding))
    return entries


# ---------------------------------------------------------------------------
# ICNS

#: Container types Apple defines for PNG-encoded representations.  The
#: value is the pixel size each type stands for.
ICNS_TYPES: dict[str, int] = {
    "icp4": 16,
    "icp5": 32,
    "icp6": 64,
    "ic07": 128,
    "ic08": 256,
    "ic09": 512,
    "ic10": 1024,
    "ic11": 32,   # 16x16 @2x
    "ic12": 64,   # 32x32 @2x
    "ic13": 256,  # 128x128 @2x
    "ic14": 512,  # 256x256 @2x
}

#: The subset written for an application icon, in the order macOS expects.
ICNS_APP_TYPES = ("icp4", "icp5", "icp6", "ic07", "ic08", "ic09", "ic10", "ic11", "ic12", "ic13", "ic14")

#: Document icons cover the same pixel sizes with the smaller set of types.
ICNS_DOC_TYPES = ("icp4", "icp5", "icp6", "ic07", "ic08", "ic09")


def build_icns(chunks: list[tuple[str, bytes]]) -> bytes:
    """Assemble an .icns container from ``(type, png_bytes)`` pairs."""
    body = bytearray()
    for kind, payload in chunks:
        if kind not in ICNS_TYPES:
            raise ValueError(f"unsupported ICNS type {kind!r}")
        expected = ICNS_TYPES[kind]
        size = decode_png_size(payload)
        if size != (expected, expected):
            raise ValueError(f"ICNS chunk {kind} wants {expected}x{expected}, got {size[0]}x{size[1]}")
        body += kind.encode("ascii") + struct.pack(">I", len(payload) + 8) + payload
    total = 8 + len(body)
    return b"icns" + struct.pack(">I", total) + bytes(body)


def parse_icns(data: bytes) -> list[tuple[str, int, bytes]]:
    """Return ``(type, size, payload)`` for each chunk of an .icns file."""
    if len(data) < 8 or data[:4] != b"icns":
        raise ValueError("not an ICNS file")
    total = struct.unpack(">I", data[4:8])[0]
    if total != len(data):
        raise ValueError(f"ICNS header claims {total} bytes, file is {len(data)}")
    chunks = []
    offset = 8
    while offset < total:
        if offset + 8 > total:
            raise ValueError("ICNS chunk header runs past the end")
        kind = data[offset:offset + 4].decode("ascii", "replace")
        length = struct.unpack(">I", data[offset + 4:offset + 8])[0]
        if length < 8 or offset + length > total:
            raise ValueError(f"ICNS chunk {kind!r} has an invalid length")
        chunks.append((kind, length, data[offset + 8:offset + length]))
        offset += length
    return chunks
