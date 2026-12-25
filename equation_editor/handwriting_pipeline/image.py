"""Dependency-free image decoding and binary segmentation.

Supported inputs (stdlib only):
  * PNG  (non-interlaced, bit depths 1/2/4/8/16, colour types 0/2/3/4/6)
  * PBM / PGM / PPM (ASCII P1-P3 and binary P4-P6)
  * BMP  (uncompressed 8/24/32-bit)
  * SVG  (basic shapes and paths -> polylines; goes straight to the stroke
          recognizer, preserving vector fidelity)

If Pillow happens to be installed it is used only as a fallback for formats
outside the stdlib set (JPEG/GIF/WebP); nothing in this module requires it.
"""
from __future__ import annotations

import io
import re
import struct
import zlib
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple
from xml.etree import ElementTree as ET

from .errors import InvalidInputError, UnsupportedInputError

MAX_IMAGE_PIXELS = 4_000_000
MAX_IMAGE_SIDE = 4000


@dataclass
class Bitmap:
    width: int
    height: int
    ink: List[List[int]]  # 1 = ink, 0 = background
    # Optional 8-bit luminance (0 black .. 255 white) kept alongside the
    # thresholded ink mask so the OCR preprocessing stage can correct uneven
    # lighting and skew before segmentation.  Binary PBM input has no
    # luminance channel and leaves this as ``None``.
    gray: Optional[List[List[int]]] = None

    def to_rows(self) -> List[List[int]]:
        return self.ink

    def ink_count(self) -> int:
        return sum(sum(row) for row in self.ink)


class ImageDecodeError(InvalidInputError):
    code = "invalid_image"


def _check_dimensions(width: int, height: int) -> None:
    if width <= 0 or height <= 0:
        raise ImageDecodeError("image has zero dimensions")
    if width > MAX_IMAGE_SIDE or height > MAX_IMAGE_SIDE or width * height > MAX_IMAGE_PIXELS:
        raise ImageDecodeError(
            f"image dimensions {width}x{height} exceed limit",
            details={"max_side": MAX_IMAGE_SIDE, "max_pixels": MAX_IMAGE_PIXELS})


def _otsu_threshold(hist: Sequence[int]) -> int:
    total = sum(hist)
    if total == 0:
        return 128
    sum_all = sum(i * h for i, h in enumerate(hist))
    sum_b = 0.0
    w_b = 0
    best_var = -1.0
    threshold = 127
    for t in range(256):
        w_b += hist[t]
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += t * hist[t]
        m_b = sum_b / w_b
        m_f = (sum_all - sum_b) / w_f
        var_between = w_b * w_f * (m_b - m_f) ** 2
        if var_between > best_var:
            best_var = var_between
            threshold = t
    return threshold


def _luminance_to_bitmap(gray: Sequence[Sequence[int]], width: int,
                         height: int, invert: bool = True) -> Bitmap:
    hist = [0] * 256
    for row in gray:
        for v in row:
            hist[v] += 1
    threshold = _otsu_threshold(hist)
    # If the image is virtually uniform, treat as blank.
    lo = min(min(row) for row in gray)
    hi = max(max(row) for row in gray)
    ink: List[List[int]] = []
    if hi - lo < 8:
        ink = [[1 if (v < 128) == invert else 0 for v in row] for row in gray]
    else:
        ink = [[1 if (v <= threshold) == invert else 0 for v in row] for row in gray]
    return Bitmap(width, height, ink, [list(row) for row in gray])


def _decode_png(data: bytes) -> Bitmap:
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ImageDecodeError("not a PNG file")
    pos = 8
    width = height = 0
    bit_depth = color_type = interlace = 0
    palette: List[Tuple[int, int, int]] = []
    idat = bytearray()
    seen_ihdr = False
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        chunk_start = pos + 8
        chunk_end = chunk_start + length
        if chunk_end + 4 > len(data):
            raise ImageDecodeError("truncated PNG chunk")
        chunk = data[chunk_start:chunk_end]
        if ctype == b"IHDR":
            if length < 13:
                raise ImageDecodeError("bad IHDR chunk")
            width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(
                ">IIBBBBB", chunk[:13])
            seen_ihdr = True
            _check_dimensions(width, height)
            if comp != 0 or filt != 0:
                raise ImageDecodeError("unsupported PNG compression/filter method")
            if interlace != 0:
                raise ImageDecodeError("interlaced PNG is not supported by the offline decoder")
        elif ctype == b"PLTE":
            palette = [tuple(chunk[i:i + 3]) for i in range(0, len(chunk) - 2, 3)]
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
        pos = chunk_end + 4
    if not seen_ihdr:
        raise ImageDecodeError("PNG missing IHDR")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color_type)
    if channels is None:
        raise ImageDecodeError(f"unsupported PNG colour type {color_type}")
    if bit_depth not in (1, 2, 4, 8, 16):
        raise ImageDecodeError(f"unsupported PNG bit depth {bit_depth}")
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as exc:
        raise ImageDecodeError(f"corrupt PNG data: {exc}") from exc
    if color_type == 3 and not palette:
        raise ImageDecodeError("palette PNG missing PLTE chunk")
    bits_per_pixel = channels * bit_depth
    bytes_per_pixel = max(1, bits_per_pixel // 8)
    stride = (width * bits_per_pixel + 7) // 8
    expected = height * (stride + 1)
    if len(raw) < expected:
        raise ImageDecodeError("truncated PNG scanlines")
    prev = bytearray(stride)
    rows: List[bytearray] = []
    p = 0
    for _ in range(height):
        ftype = raw[p]
        p += 1
        line = bytearray(raw[p:p + stride])
        p += stride
        bpp = bytes_per_pixel
        if ftype == 0:
            pass
        elif ftype == 1:  # Sub
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + left) & 0xFF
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
                pp = a + b - c
                pa = abs(pp - a)
                pb = abs(pp - b)
                pc = abs(pp - c)
                if pa <= pb and pa <= pc:
                    pr = a
                elif pb <= pc:
                    pr = b
                else:
                    pr = c
                line[i] = (line[i] + pr) & 0xFF
        else:
            raise ImageDecodeError(f"unknown PNG filter type {ftype}")
        rows.append(line)
        prev = line

    def unpack_row(line: bytearray) -> List[int]:
        if bit_depth == 8:
            return list(line[:width * channels])
        if bit_depth == 16:
            return [line[i] for i in range(0, width * channels * 2, 2)]
        samples: List[int] = []
        mask = (1 << bit_depth) - 1
        per_byte = 8 // bit_depth
        maxval = mask
        for byte in line:
            for k in range(per_byte):
                shift = 8 - bit_depth * (k + 1)
                samples.append((byte >> shift) & mask)
                if len(samples) >= width * channels:
                    break
            if len(samples) >= width * channels:
                break
        scale = 255 // maxval if maxval else 0
        return [s * scale for s in samples]

    gray: List[List[int]] = []
    for line in rows:
        samples = unpack_row(line)
        grow: List[int] = []
        if color_type == 0:
            for x in range(width):
                grow.append(samples[x])
        elif color_type == 4:
            for x in range(width):
                g = samples[2 * x]
                a = samples[2 * x + 1]
                grow.append((g * a + 255 * (255 - a)) // 255)
        elif color_type == 2:
            for x in range(width):
                r, g, b = samples[3 * x:3 * x + 3]
                grow.append((299 * r + 587 * g + 114 * b) // 1000)
        elif color_type == 6:
            for x in range(width):
                r, g, b, a = samples[4 * x:4 * x + 4]
                lum = (299 * r + 587 * g + 114 * b) // 1000
                grow.append((lum * a + 255 * (255 - a)) // 255)
        elif color_type == 3:
            for x in range(width):
                idx = samples[x]
                if idx >= len(palette):
                    raise ImageDecodeError("PNG palette index out of range")
                r, g, b = palette[idx]
                grow.append((299 * r + 587 * g + 114 * b) // 1000)
        gray.append(grow)
    return _luminance_to_bitmap(gray, width, height)


def _pnm_tokens(data: bytes) -> List[bytes]:
    # Used only for ASCII PNM variants
    tokens: List[bytes] = []
    for line in data.split(b"\n"):
        hash_pos = line.find(b"#")
        if hash_pos >= 0:
            line = line[:hash_pos]
        tokens.extend(line.split())
    return tokens


def _decode_pnm(data: bytes) -> Bitmap:
    if len(data) < 2 or data[0:1] != b"P":
        raise ImageDecodeError("not a PNM file")
    magic = data[0:2]
    if magic in (b"P1", b"P4"):
        # parse header tokens (width height), then bits
        pos = 2
        vals: List[int] = []
        n = len(data)
        while len(vals) < 2 and pos < n:
            ch = data[pos:pos + 1]
            if ch == b"#":
                while pos < n and data[pos:pos + 1] != b"\n":
                    pos += 1
            elif ch.isspace():
                pos += 1
            elif ch.isdigit():
                j = pos
                while j < n and data[j:j + 1].isdigit():
                    j += 1
                vals.append(int(data[pos:j]))
                pos = j
            else:
                raise ImageDecodeError("malformed PBM header")
        if len(vals) < 2:
            raise ImageDecodeError("malformed PBM header")
        width, height = vals
        _check_dimensions(width, height)
        ink = [[0] * width for _ in range(height)]
        if magic == b"P1":
            tokens = []
            rest = data[pos:]
            for line in rest.split(b"\n"):
                hp = line.find(b"#")
                if hp >= 0:
                    line = line[:hp]
                tokens.extend(line.split())
            idx = 0
            for y in range(height):
                for x in range(width):
                    if idx < len(tokens):
                        ink[y][x] = 1 if tokens[idx] == b"1" else 0
                    idx += 1
        else:
            row_bytes = (width + 7) // 8
            rest = data[pos:]
            # skip single whitespace after header
            if rest[:1] in (b"\n", b"\r", b" ", b"\t"):
                rest = rest[1:]
            for y in range(height):
                base = y * row_bytes
                if base + row_bytes > len(rest):
                    raise ImageDecodeError("truncated PBM data")
                for x in range(width):
                    byte = rest[base + x // 8]
                    bit = (byte >> (7 - (x % 8))) & 1
                    ink[y][x] = bit  # PBM: 1 = black
        return Bitmap(width, height, ink)
    if magic not in (b"P2", b"P3", b"P5", b"P6"):
        raise ImageDecodeError(f"unsupported PNM magic {magic!r}")
    # Parse header: width height maxval using a small scanner preserving binary offset
    pos = 2
    n = len(data)
    vals = []
    while len(vals) < 3:
        while pos < n and data[pos:pos + 1] in (b" ", b"\t", b"\r", b"\n"):
            pos += 1
        if pos < n and data[pos:pos + 1] == b"#":
            while pos < n and data[pos:pos + 1] != b"\n":
                pos += 1
            continue
        j = pos
        while j < n and data[j:j + 1].isdigit():
            j += 1
        if j == pos:
            raise ImageDecodeError("malformed PNM header")
        vals.append(int(data[pos:j]))
        pos = j
    width, height, maxval = vals
    _check_dimensions(width, height)
    if maxval <= 0:
        raise ImageDecodeError("invalid PNM maxval")
    channels = 3 if magic in (b"P3", b"P6") else 1
    if magic in (b"P2", b"P3"):
        toks = _pnm_tokens(data[pos:])
        need = width * height * channels
        if len(toks) < need:
            raise ImageDecodeError("truncated PNM data")
        nums = [int(t) for t in toks[:need]]
    else:
        if pos < n and data[pos:pos + 1] in (b" ", b"\t", b"\r", b"\n"):
            pos += 1
        need = width * height * channels
        if maxval < 256:
            raw = data[pos:pos + need]
            if len(raw) < need:
                raise ImageDecodeError("truncated PNM data")
            nums = list(raw)
        else:
            raw = data[pos:pos + need * 2]
            if len(raw) < need * 2:
                raise ImageDecodeError("truncated PNM data")
            nums = list(struct.unpack(">" + "H" * need, raw))
    gray: List[List[int]] = []
    idx = 0
    for y in range(height):
        row: List[int] = []
        for x in range(width):
            if channels == 1:
                v = nums[idx]
                idx += 1
            else:
                r, g, b = nums[idx], nums[idx + 1], nums[idx + 2]
                idx += 3
                v = (299 * r + 587 * g + 114 * b) // 1000
            row.append(min(255, max(0, v * 255 // maxval)))
        gray.append(row)
    return _luminance_to_bitmap(gray, width, height)


def _decode_bmp(data: bytes) -> Bitmap:
    if len(data) < 54 or data[0:2] != b"BM":
        raise ImageDecodeError("not a BMP file")
    pixel_offset = struct.unpack("<I", data[10:14])[0]
    header_size = struct.unpack("<I", data[14:18])[0]
    if header_size < 40:
        raise ImageDecodeError("unsupported BMP header")
    width, height, planes, bpp, compression = struct.unpack("<iiHHI", data[18:34])
    if width <= 0 or height == 0:
        raise ImageDecodeError("invalid BMP dimensions")
    top_down = height < 0
    height = abs(height)
    _check_dimensions(width, height)
    if compression != 0 or bpp not in (8, 24, 32):
        raise ImageDecodeError("only uncompressed 8/24/32-bit BMP is supported offline")
    palette: List[Tuple[int, int, int]] = []
    if bpp == 8:
        colors_used = struct.unpack("<I", data[46:50])[0] or 256
        pal_start = 14 + header_size
        for i in range(colors_used):
            base = pal_start + i * 4
            if base + 3 > len(data):
                break
            b, g, r = data[base], data[base + 1], data[base + 2]
            palette.append((r, g, b))
    row_size = ((width * bpp + 31) // 32) * 4
    gray: List[List[int]] = [[255] * width for _ in range(height)]
    for row_idx in range(height):
        y = row_idx if top_down else height - 1 - row_idx
        base = pixel_offset + row_idx * row_size
        if base + row_size > len(data):
            raise ImageDecodeError("truncated BMP pixel data")
        row = gray[y]
        for x in range(width):
            if bpp == 24:
                b, g, r = data[base + 3 * x:base + 3 * x + 3]
            elif bpp == 32:
                b, g, r = data[base + 4 * x:base + 4 * x + 3]
            else:
                idx = data[base + x]
                if idx >= len(palette):
                    r = g = b = 255
                else:
                    r, g, b = palette[idx]
            row[x] = (299 * r + 587 * g + 114 * b) // 1000
    return _luminance_to_bitmap(gray, width, height)


def decode_image(data: bytes, mime_type: Optional[str] = None) -> Bitmap:
    """Decode raster image bytes to a binary ink bitmap."""
    if not isinstance(data, (bytes, bytearray)):
        raise ImageDecodeError("image data must be bytes")
    if len(data) == 0:
        raise ImageDecodeError("empty image data")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return _decode_png(bytes(data))
    if data[:1] == b"P":
        return _decode_pnm(bytes(data))
    if data[:2] == b"BM":
        return _decode_bmp(bytes(data))
    # Optional Pillow fallback for JPEG/GIF/WebP; never required.
    try:
        from PIL import Image  # type: ignore
    except Exception:  # pragma: no cover - depends on environment
        raise UnsupportedInputError(
            "unsupported image format (offline decoders support PNG, PNM, BMP, SVG)",
            details={"mime_type": mime_type})
    try:  # pragma: no cover - depends on environment
        img = Image.open(io.BytesIO(bytes(data)))
        if img.width > MAX_IMAGE_SIDE or img.height > MAX_IMAGE_SIDE or img.width * img.height > MAX_IMAGE_PIXELS:
            raise ImageDecodeError("image too large")
        img = img.convert("L")
        gray = [list(img.crop((0, y, img.width, y + 1)).getdata()) for y in range(img.height)]
        return _luminance_to_bitmap(gray, img.width, img.height)
    except ImageDecodeError:
        raise
    except Exception as exc:  # pragma: no cover
        raise ImageDecodeError(f"could not decode image: {exc}") from exc


# ---------------------------------------------------------------------------
# SVG -> polylines
# ---------------------------------------------------------------------------

_NUM_RE = re.compile(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?")
_PATH_TOKEN_RE = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?")

Matrix = Tuple[float, float, float, float, float, float]


def _mat_mul(m: Matrix, n: Matrix) -> Matrix:
    a1, b1, c1, d1, e1, f1 = m
    a2, b2, c2, d2, e2, f2 = n
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def _apply_mat(m: Matrix, x: float, y: float) -> Tuple[float, float]:
    a, b, c, d, e, f = m
    return a * x + c * y + e, b * x + d * y + f


def _parse_transform(text: Optional[str]) -> Matrix:
    m: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    if not text:
        return m
    for name, args in re.findall(r"([A-Za-z]+)\s*\(([^)]*)\)", text):
        nums = [float(x) for x in _NUM_RE.findall(args)]
        t: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        if name == "translate" and nums:
            t = (1, 0, 0, 1, nums[0], nums[1] if len(nums) > 1 else 0.0)
        elif name == "scale" and nums:
            sx = nums[0]
            sy = nums[1] if len(nums) > 1 else sx
            t = (sx, 0, 0, sy, 0, 0)
        elif name == "matrix" and len(nums) >= 6:
            t = tuple(nums[:6])  # type: ignore[assignment]
        elif name == "rotate" and nums:
            import math as _m
            ang = _m.radians(nums[0])
            ca, sa = _m.cos(ang), _m.sin(ang)
            if len(nums) >= 3:
                cx, cy = nums[1], nums[2]
                t = _mat_mul((1, 0, 0, 1, cx, cy),
                             _mat_mul((ca, sa, -sa, ca, 0, 0),
                                      (1, 0, 0, 1, -cx, -cy)))
            else:
                t = (ca, sa, -sa, ca, 0, 0)
        elif name == "skewX" and nums:
            import math as _m
            t = (1, 0, _m.tan(_m.radians(nums[0])), 1, 0, 0)
        elif name == "skewY" and nums:
            import math as _m
            t = (1, _m.tan(_m.radians(nums[0])), 0, 1, 0, 0)
        m = _mat_mul(m, t)
    return m


def _sample_cubic(p0, p1, p2, p3, steps: int = 8) -> List[Tuple[float, float]]:
    pts = []
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1 - t
        x = mt ** 3 * p0[0] + 3 * mt ** 2 * t * p1[0] + 3 * mt * t ** 2 * p2[0] + t ** 3 * p3[0]
        y = mt ** 3 * p0[1] + 3 * mt ** 2 * t * p1[1] + 3 * mt * t ** 2 * p2[1] + t ** 3 * p3[1]
        pts.append((x, y))
    return pts


def _sample_quad(p0, p1, p2, steps: int = 8) -> List[Tuple[float, float]]:
    pts = []
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1 - t
        x = mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0]
        y = mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1]
        pts.append((x, y))
    return pts


def parse_svg_path(d: str) -> List[List[Tuple[float, float]]]:
    tokens = _PATH_TOKEN_RE.findall(d or "")
    strokes: List[List[Tuple[float, float]]] = []
    cur: Optional[List[Tuple[float, float]]] = None
    cx = cy = 0.0
    sx = sy = 0.0
    last_ctrl: Optional[Tuple[float, float]] = None
    last_cmd = ""
    i = 0

    def nums(k: int) -> List[float]:
        nonlocal i
        out = []
        for _ in range(k):
            if i >= len(tokens):
                break
            try:
                out.append(float(tokens[i]))
            except ValueError:
                break
            i += 1
        return out

    cmd = ""
    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
        elif not cmd:
            break
        if cmd in ("M", "m"):
            x, y = (nums(2) + [0, 0])[:2]
            if cmd == "m":
                x, y = cx + x, cy + y
            if cur is not None and len(cur) > 1:
                strokes.append(cur)
            cur = [(x, y)]
            cx, cy = x, y
            sx, sy = x, y
            cmd = "L" if cmd == "M" else "l"
            last_ctrl = None
        elif cmd in ("L", "l"):
            x, y = (nums(2) + [0, 0])[:2]
            if cmd == "l":
                x, y = cx + x, cy + y
            cur = cur if cur is not None else []
            cur.append((x, y))
            cx, cy = x, y
            last_ctrl = None
        elif cmd in ("H", "h"):
            x = (nums(1) or [0])[0]
            if cmd == "h":
                x = cx + x
            cur = cur if cur is not None else [(cx, cy)]
            cur.append((x, cy))
            cx = x
            last_ctrl = None
        elif cmd in ("V", "v"):
            y = (nums(1) or [0])[0]
            if cmd == "v":
                y = cy + y
            cur = cur if cur is not None else [(cx, cy)]
            cur.append((cx, y))
            cy = y
            last_ctrl = None
        elif cmd in ("C", "c"):
            vals = nums(6)
            if len(vals) < 6:
                break
            x1, y1, x2, y2, x, y = vals
            if cmd == "c":
                x1, y1, x2, y2, x, y = cx + x1, cy + y1, cx + x2, cy + y2, cx + x, cy + y
            cur = cur if cur is not None else [(cx, cy)]
            cur.extend(_sample_cubic((cx, cy), (x1, y1), (x2, y2), (x, y)))
            last_ctrl = (x2, y2)
            cx, cy = x, y
        elif cmd in ("S", "s"):
            vals = nums(4)
            if len(vals) < 4:
                break
            x2, y2, x, y = vals
            if cmd == "s":
                x2, y2, x, y = cx + x2, cy + y2, cx + x, cy + y
            if last_ctrl is not None:
                x1, y1 = 2 * cx - last_ctrl[0], 2 * cy - last_ctrl[1]
            else:
                x1, y1 = cx, cy
            cur = cur if cur is not None else [(cx, cy)]
            cur.extend(_sample_cubic((cx, cy), (x1, y1), (x2, y2), (x, y)))
            last_ctrl = (x2, y2)
            cx, cy = x, y
        elif cmd in ("Q", "q"):
            vals = nums(4)
            if len(vals) < 4:
                break
            x1, y1, x, y = vals
            if cmd == "q":
                x1, y1, x, y = cx + x1, cy + y1, cx + x, cy + y
            cur = cur if cur is not None else [(cx, cy)]
            cur.extend(_sample_quad((cx, cy), (x1, y1), (x, y)))
            last_ctrl = (x1, y1)
            cx, cy = x, y
        elif cmd in ("T", "t"):
            vals = nums(2)
            if len(vals) < 2:
                break
            x, y = vals
            if cmd == "t":
                x, y = cx + x, cy + y
            if last_ctrl is not None:
                x1, y1 = 2 * cx - last_ctrl[0], 2 * cy - last_ctrl[1]
            else:
                x1, y1 = cx, cy
            cur = cur if cur is not None else [(cx, cy)]
            cur.extend(_sample_quad((cx, cy), (x1, y1), (x, y)))
            last_ctrl = (x1, y1)
            cx, cy = x, y
        elif cmd in ("A", "a"):
            vals = nums(7)
            if len(vals) < 7:
                break
            _rx, _ry, _rot, _laf, _sf, x, y = vals
            if cmd == "a":
                x, y = cx + x, cy + y
            # Approximate arcs by a straight segment; handwriting SVGs rarely use arcs.
            cur = cur if cur is not None else [(cx, cy)]
            cur.append((x, y))
            cx, cy = x, y
            last_ctrl = None
        elif cmd in ("Z", "z"):
            cur = cur if cur is not None else [(sx, sy)]
            cur.append((sx, sy))
            cx, cy = sx, sy
            last_ctrl = None
            cmd = ""
        else:
            break
    if cur is not None and len(cur) > 1:
        strokes.append(cur)
    return strokes


def parse_svg_strokes(svg_text: str) -> List[List[Tuple[float, float]]]:
    """Extract polylines from a simple SVG (shapes + paths, transforms)."""
    if not isinstance(svg_text, str) or len(svg_text) > 2_000_000:
        raise InvalidInputError("SVG text is missing or too large")
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError as exc:
        raise ImageDecodeError(f"invalid SVG XML: {exc}") from exc

    def tag_name(elem) -> str:
        return elem.tag.rsplit("}", 1)[-1].lower()

    strokes: List[List[Tuple[float, float]]] = []

    def add(points: Iterable[Tuple[float, float]], mat: Matrix) -> None:
        pts = [_apply_mat(mat, x, y) for x, y in points]
        if len(pts) >= 2:
            strokes.append(pts)

    def walk(elem, mat: Matrix) -> None:
        mat = _mat_mul(mat, _parse_transform(elem.get("transform")))
        name = tag_name(elem)
        if name in ("defs", "metadata", "title", "desc", "style", "clippath", "mask"):
            return
        if name == "path":
            for poly in parse_svg_path(elem.get("d", "")):
                add(poly, mat)
        elif name == "line":
            try:
                x1, y1 = float(elem.get("x1", 0)), float(elem.get("y1", 0))
                x2, y2 = float(elem.get("x2", 0)), float(elem.get("y2", 0))
                add([(x1, y1), (x2, y2)], mat)
            except ValueError:
                pass
        elif name in ("polyline", "polygon"):
            nums = [float(v) for v in _NUM_RE.findall(elem.get("points", ""))]
            pts = list(zip(nums[0::2], nums[1::2]))
            if name == "polygon" and pts:
                pts.append(pts[0])
            add(pts, mat)
        elif name == "rect":
            try:
                x = float(elem.get("x", 0))
                y = float(elem.get("y", 0))
                w = float(elem.get("width", 0))
                h = float(elem.get("height", 0))
                add([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)], mat)
            except ValueError:
                pass
        elif name in ("circle", "ellipse"):
            try:
                cx = float(elem.get("cx", 0))
                cy = float(elem.get("cy", 0))
                rx = float(elem.get("r", elem.get("rx", 0)))
                ry = float(elem.get("r", elem.get("ry", 0)))
                if rx > 0 and ry > 0:
                    pts = []
                    for k in range(33):
                        ang = 2 * 3.141592653589793 * k / 32
                        import math as _m
                        pts.append((cx + rx * _m.cos(ang), cy + ry * _m.sin(ang)))
                    add(pts, mat)
            except ValueError:
                pass
        for child in list(elem):
            walk(child, mat)

    walk(root, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0))
    if not strokes:
        raise ImageDecodeError("SVG contains no drawable strokes")
    return strokes


# ---------------------------------------------------------------------------
# Connected components
# ---------------------------------------------------------------------------

@dataclass
class Component:
    x0: int
    y0: int
    x1: int
    y1: int
    pixels: List[Tuple[int, int]]
    area: int

    @property
    def width(self) -> int:
        return self.x1 - self.x0 + 1

    @property
    def height(self) -> int:
        return self.y1 - self.y0 + 1


def connected_components(bitmap: Bitmap, *, min_area: int = 2,
                         max_components: int = 20000) -> List[Component]:
    """8-connected components of ink pixels, sorted by position."""
    w, h = bitmap.width, bitmap.height
    ink = bitmap.ink
    seen = [[False] * w for _ in range(h)]
    comps: List[Component] = []
    for y in range(h):
        row = ink[y]
        for x in range(w):
            if not row[x] or seen[y][x]:
                continue
            stack = [(x, y)]
            seen[y][x] = True
            pixels: List[Tuple[int, int]] = []
            x0 = x1 = x
            y0 = y1 = y
            while stack:
                px, py = stack.pop()
                pixels.append((px, py))
                if px < x0:
                    x0 = px
                if px > x1:
                    x1 = px
                if py < y0:
                    y0 = py
                if py > y1:
                    y1 = py
                for dy in (-1, 0, 1):
                    ny = py + dy
                    if ny < 0 or ny >= h:
                        continue
                    for dx in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        nx = px + dx
                        if 0 <= nx < w and ink[ny][nx] and not seen[ny][nx]:
                            seen[ny][nx] = True
                            stack.append((nx, ny))
            if len(pixels) >= min_area:
                comps.append(Component(x0, y0, x1, y1, pixels, len(pixels)))
                if len(comps) > max_components:
                    raise InvalidInputError("too many connected components; image too complex")
    comps.sort(key=lambda c: (c.x0, c.y0))
    return comps


# ---------------------------------------------------------------------------
# PNG writer (fixtures / examples / tests)
# ---------------------------------------------------------------------------

def _png_chunk(ctype: bytes, payload: bytes) -> bytes:
    return (struct.pack(">I", len(payload)) + ctype + payload +
            struct.pack(">I", zlib.crc32(ctype + payload) & 0xFFFFFFFF))


def encode_png(ink: Sequence[Sequence[int]], *, scale: int = 1) -> bytes:
    """Encode a binary ink map (1 = black) as an 8-bit grayscale PNG."""
    h = len(ink)
    w = len(ink[0]) if h else 0
    if scale > 1:
        ink = [[ink[y // scale][x // scale] for x in range(w * scale)]
               for y in range(h * scale)]
        h, w = h * scale, w * scale
    raw = bytearray()
    for row in ink:
        raw.append(0)  # filter None
        raw.extend(0 if v else 255 for v in row)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) +
            _png_chunk(b"IDAT", zlib.compress(bytes(raw), 9)) +
            _png_chunk(b"IEND", b""))


def encode_pgm(ink: Sequence[Sequence[int]], *, scale: int = 1) -> bytes:
    """Encode a binary ink map as binary PGM (P5)."""
    h = len(ink)
    w = len(ink[0]) if h else 0
    if scale > 1:
        ink = [[ink[y // scale][x // scale] for x in range(w * scale)]
               for y in range(h * scale)]
        h, w = h * scale, w * scale
    header = f"P5\n{w} {h}\n255\n".encode("ascii")
    body = bytes(0 if v else 255 for row in ink for v in row)
    return header + body
