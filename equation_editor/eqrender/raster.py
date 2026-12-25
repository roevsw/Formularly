"""Pure-Python rasteriser for the SVG subset emitted by eqrender.

eqrender writes self-contained SVGs made of filled glyph outlines (``<path>``
elements with ``M``/``L``/``H``/``V``/``Q``/``C`` commands) and filled rules
(``<rect>`` elements).  This module renders that subset to an anti-aliased
8-bit RGBA bitmap and encodes it as a PNG using only the Python standard
library, so PNG export works on any operating system without an external SVG
renderer or a native graphics library.

The rasteriser fills shapes with the non-zero winding rule (needed for glyph
counters such as the hole in ``o`` or ``8``), samples four sub-scanlines per
pixel row and computes exact horizontal span coverage, which gives smooth
edges without a large supersampling buffer.
"""
from __future__ import annotations

import math
import re
import struct
import zlib
from typing import Dict, List, Optional, Sequence, Tuple
from xml.etree import ElementTree as ET

Point = Tuple[float, float]
Matrix = Tuple[float, float, float, float, float, float]
Contour = List[Point]

#: Sub-scanlines per pixel row used by :func:`rasterize_svg_python`.
DEFAULT_SAMPLES = 4

# ---------------------------------------------------------------------------
# PNG encoding / decoding
# ---------------------------------------------------------------------------


def _chunk(tag: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + tag
        + payload
        + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
    )


def encode_png(width: int, height: int, rgba: bytes | bytearray, *,
               dpi: Optional[float] = None, level: int = 6) -> bytes:
    """Encode tightly packed 8-bit RGBA pixels as a PNG.

    ``dpi`` adds a ``pHYs`` chunk so print and Office consumers know the
    intended physical size.  The output is deterministic for a given input.
    """
    if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
        raise ValueError("PNG dimensions must be positive integers")
    if width > 32768 or height > 32768:
        raise ValueError("PNG dimensions exceed 32768 px")
    stride = width * 4
    if len(rgba) != stride * height:
        raise ValueError("RGBA buffer size does not match dimensions")
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter type 0 (None)
        raw.extend(rgba[y * stride:(y + 1) * stride])
    compressed = zlib.compress(bytes(raw), level)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    parts = [
        b"\x89PNG\r\n\x1a\n",
        _chunk(b"IHDR", ihdr),
    ]
    if dpi:
        ppm = max(1, int(round(float(dpi) / 0.0254)))
        parts.append(_chunk(b"pHYs", struct.pack(">IIB", ppm, ppm, 1)))
    parts.append(_chunk(b"IDAT", compressed))
    parts.append(_chunk(b"IEND", b""))
    return b"".join(parts)


def decode_png(data: bytes) -> Tuple[int, int, int, bytes]:
    """Decode an 8-bit non-interlaced RGB or RGBA PNG.

    Returns ``(width, height, channels, pixels)`` where ``channels`` is 3 or
    4.  Used by verification code and tests to inspect rendered images
    without depending on an imaging library.
    """
    if not isinstance(data, (bytes, bytearray)) or not bytes(data).startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("not a PNG file")
    pos = 8
    width = height = channels = 0
    idat = bytearray()
    n = len(data)
    while pos + 8 <= n:
        (length,) = struct.unpack(">I", bytes(data[pos:pos + 4]))
        tag = bytes(data[pos + 4:pos + 8])
        payload = bytes(data[pos + 8:pos + 8 + length])
        (crc,) = struct.unpack(">I", bytes(data[pos + 8 + length:pos + 12 + length]))
        if (zlib.crc32(tag + payload) & 0xFFFFFFFF) != crc:
            raise ValueError(f"CRC mismatch in PNG chunk {tag!r}")
        pos += 12 + length
        if tag == b"IHDR":
            width, height, depth, color_type, comp, filt, interlace = struct.unpack(">IIBBBBB", payload)
            if depth != 8 or comp != 0 or filt != 0 or interlace != 0:
                raise ValueError("unsupported PNG format")
            if color_type == 2:
                channels = 3
            elif color_type == 6:
                channels = 4
            else:
                raise ValueError(f"unsupported PNG colour type {color_type}")
        elif tag == b"IDAT":
            idat.extend(payload)
        elif tag == b"IEND":
            break
    if width <= 0 or height <= 0:
        raise ValueError("PNG has no IHDR")
    raw = zlib.decompress(bytes(idat))
    stride = width * channels
    if len(raw) != (stride + 1) * height:
        raise ValueError("unexpected decompressed PNG size")
    out = bytearray(stride * height)
    prev = bytearray(stride)
    p = 0
    for y in range(height):
        ftype = raw[p]
        p += 1
        row = bytearray(raw[p:p + stride])
        p += stride
        if ftype == 1:  # Sub
            for i in range(channels, stride):
                row[i] = (row[i] + row[i - channels]) & 0xFF
        elif ftype == 2:  # Up
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif ftype == 3:  # Average
            for i in range(stride):
                left = row[i - channels] if i >= channels else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:  # Paeth
            for i in range(stride):
                a = row[i - channels] if i >= channels else 0
                b = prev[i]
                c = prev[i - channels] if i >= channels else 0
                pp = a + b - c
                pa, pb, pc = abs(pp - a), abs(pp - b), abs(pp - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 0xFF
        elif ftype != 0:
            raise ValueError(f"unsupported PNG filter type {ftype}")
        out[y * stride:(y + 1) * stride] = row
        prev = row
    return width, height, channels, bytes(out)


# ---------------------------------------------------------------------------
# Colour and transform parsing
# ---------------------------------------------------------------------------

_NAMED_COLORS: Dict[str, Tuple[int, int, int]] = {
    "black": (0, 0, 0),
    "white": (255, 255, 255),
    "red": (255, 0, 0),
    "green": (0, 128, 0),
    "blue": (0, 0, 255),
    "yellow": (255, 255, 0),
    "gray": (128, 128, 128),
    "grey": (128, 128, 128),
}

_NUMBER_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def parse_color(spec: Optional[str]) -> Optional[Tuple[int, int, int]]:
    """Parse a CSS colour value used by eqrender's SVG output.

    Returns ``None`` for ``none``/``transparent`` and a fallback black for
    unknown tokens so a rendering quirk never drops the whole image.
    """
    if spec is None:
        return (0, 0, 0)
    s = str(spec).strip().lower()
    if s in ("", "none", "transparent"):
        return None
    if s.startswith("#"):
        h = s[1:]
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        if len(h) == 6:
            try:
                return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
            except ValueError:
                return (0, 0, 0)
        return (0, 0, 0)
    if s.startswith("rgb"):
        nums = _NUMBER_RE.findall(s)
        if len(nums) >= 3:
            vals = []
            for token in nums[:3]:
                val = float(token)
                vals.append(max(0, min(255, int(round(val)))))
            return (vals[0], vals[1], vals[2])
    return _NAMED_COLORS.get(s, (0, 0, 0))


_TRANSFORM_RE = re.compile(r"(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^)]*)\)")


def _mat_mul(m1: Matrix, m2: Matrix) -> Matrix:
    """Compose two SVG matrices: the result applies ``m2`` then ``m1``."""
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def parse_transform(text: Optional[str]) -> Matrix:
    """Parse an SVG ``transform`` attribute into a 2x3 matrix."""
    m: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    for name, args in _TRANSFORM_RE.findall(text or ""):
        vals = [float(v) for v in _NUMBER_RE.findall(args)]
        t: Optional[Matrix] = None
        if name == "matrix" and len(vals) >= 6:
            t = (vals[0], vals[1], vals[2], vals[3], vals[4], vals[5])
        elif name == "translate" and vals:
            t = (1.0, 0.0, 0.0, 1.0, vals[0], vals[1] if len(vals) > 1 else 0.0)
        elif name == "scale" and vals:
            sx = vals[0]
            sy = vals[1] if len(vals) > 1 else sx
            t = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif name == "rotate" and vals:
            angle = math.radians(vals[0])
            cos_a, sin_a = math.cos(angle), math.sin(angle)
            rot: Matrix = (cos_a, sin_a, -sin_a, cos_a, 0.0, 0.0)
            if len(vals) >= 3:
                cx, cy = vals[1], vals[2]
                rot = _mat_mul(_mat_mul((1.0, 0.0, 0.0, 1.0, cx, cy), rot),
                               (1.0, 0.0, 0.0, 1.0, -cx, -cy))
            t = rot
        elif name == "skewX" and vals:
            t = (1.0, 0.0, math.tan(math.radians(vals[0])), 1.0, 0.0, 0.0)
        elif name == "skewY" and vals:
            t = (1.0, math.tan(math.radians(vals[0])), 0.0, 1.0, 0.0, 0.0)
        if t is not None:
            m = _mat_mul(m, t)
    return m


def _apply(m: Matrix, x: float, y: float) -> Point:
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


# ---------------------------------------------------------------------------
# Path parsing and curve flattening
# ---------------------------------------------------------------------------

_PATH_TOKEN_RE = re.compile(
    r"[MmZzLlHhVvCcSsQqTtAa]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
)


def _flatten_quad(p0: Point, p1: Point, p2: Point, tol: float,
                  out: List[Point], depth: int = 0) -> None:
    dx = p2[0] - p0[0]
    dy = p2[1] - p0[1]
    chord = math.hypot(dx, dy)
    if chord > 1e-12:
        cross = abs((p1[0] - p0[0]) * dy - (p1[1] - p0[1]) * dx)
        flat = cross <= tol * chord
    else:
        flat = math.hypot(p1[0] - p0[0], p1[1] - p0[1]) <= tol
    if flat or depth >= 10:
        out.append(p2)
        return
    m01 = ((p0[0] + p1[0]) * 0.5, (p0[1] + p1[1]) * 0.5)
    m12 = ((p1[0] + p2[0]) * 0.5, (p1[1] + p2[1]) * 0.5)
    mid = ((m01[0] + m12[0]) * 0.5, (m01[1] + m12[1]) * 0.5)
    _flatten_quad(p0, m01, mid, tol, out, depth + 1)
    _flatten_quad(mid, m12, p2, tol, out, depth + 1)


def _flatten_cubic(p0: Point, p1: Point, p2: Point, p3: Point, tol: float,
                   out: List[Point], depth: int = 0) -> None:
    dx = p3[0] - p0[0]
    dy = p3[1] - p0[1]
    chord = math.hypot(dx, dy)
    if chord > 1e-12:
        d1 = abs((p1[0] - p0[0]) * dy - (p1[1] - p0[1]) * dx)
        d2 = abs((p2[0] - p0[0]) * dy - (p2[1] - p0[1]) * dx)
        flat = max(d1, d2) <= tol * chord
    else:
        flat = (math.hypot(p1[0] - p0[0], p1[1] - p0[1]) <= tol
                and math.hypot(p2[0] - p0[0], p2[1] - p0[1]) <= tol)
    if flat or depth >= 10:
        out.append(p3)
        return
    m01 = ((p0[0] + p1[0]) * 0.5, (p0[1] + p1[1]) * 0.5)
    m12 = ((p1[0] + p2[0]) * 0.5, (p1[1] + p2[1]) * 0.5)
    m23 = ((p2[0] + p3[0]) * 0.5, (p2[1] + p3[1]) * 0.5)
    a = ((m01[0] + m12[0]) * 0.5, (m01[1] + m12[1]) * 0.5)
    b = ((m12[0] + m23[0]) * 0.5, (m12[1] + m23[1]) * 0.5)
    mid = ((a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5)
    _flatten_cubic(p0, m01, a, mid, tol, out, depth + 1)
    _flatten_cubic(mid, b, m23, p3, tol, out, depth + 1)


def parse_path(d: str, tol: float = 0.1) -> List[Contour]:
    """Parse an SVG path ``d`` string into closed, flattened contours.

    ``tol`` is the maximum curve flattening error in the same units as the
    path coordinates.  Every returned contour repeats its first point at the
    end so the fill code does not need to close it again.
    """
    tokens = _PATH_TOKEN_RE.findall(d or "")
    contours: List[Contour] = []
    pts: Contour = []
    cur: Point = (0.0, 0.0)
    start: Point = (0.0, 0.0)
    cmd: Optional[str] = None
    prev_cmd = ""
    prev_ctrl: Optional[Point] = None

    def close_current() -> None:
        nonlocal pts
        if pts:
            if pts[-1] != pts[0]:
                pts.append(pts[0])
            if len(pts) >= 2:
                contours.append(pts)
            pts = []

    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if tok.isalpha():
            cmd = tok
            i += 1
            if cmd in "Zz":
                close_current()
                cur = start
                prev_cmd = "Z"
                prev_ctrl = None
                continue
        if cmd is None:
            raise ValueError("path data must start with a command")
        C = cmd.upper()
        rel = cmd.islower()

        def num() -> float:
            nonlocal i
            if i >= n:
                raise ValueError(f"truncated path command {cmd!r}")
            val = float(tokens[i])
            i += 1
            return val

        if C == "M":
            x, y = num(), num()
            if rel:
                x += cur[0]
                y += cur[1]
            close_current()
            cur = start = (x, y)
            pts = [(x, y)]
            prev_cmd = "M"
            prev_ctrl = None
            cmd = "l" if rel else "L"
        elif C == "L":
            x, y = num(), num()
            if rel:
                x += cur[0]
                y += cur[1]
            cur = (x, y)
            pts.append(cur)
            prev_cmd = "L"
            prev_ctrl = None
        elif C == "H":
            x = num()
            if rel:
                x += cur[0]
            cur = (x, cur[1])
            pts.append(cur)
            prev_cmd = "H"
            prev_ctrl = None
        elif C == "V":
            y = num()
            if rel:
                y += cur[1]
            cur = (cur[0], y)
            pts.append(cur)
            prev_cmd = "V"
            prev_ctrl = None
        elif C == "Q":
            cx, cy, x, y = num(), num(), num(), num()
            if rel:
                cx += cur[0]; cy += cur[1]
                x += cur[0]; y += cur[1]
            ctrl = (cx, cy)
            end = (x, y)
            _flatten_quad(cur, ctrl, end, tol, pts)
            cur = end
            prev_cmd = "Q"
            prev_ctrl = ctrl
        elif C == "T":
            x, y = num(), num()
            if rel:
                x += cur[0]; y += cur[1]
            if prev_cmd in ("Q", "T") and prev_ctrl is not None:
                ctrl = (2 * cur[0] - prev_ctrl[0], 2 * cur[1] - prev_ctrl[1])
            else:
                ctrl = cur
            end = (x, y)
            _flatten_quad(cur, ctrl, end, tol, pts)
            cur = end
            prev_cmd = "T"
            prev_ctrl = ctrl
        elif C == "C":
            c1x, c1y, c2x, c2y, x, y = num(), num(), num(), num(), num(), num()
            if rel:
                c1x += cur[0]; c1y += cur[1]
                c2x += cur[0]; c2y += cur[1]
                x += cur[0]; y += cur[1]
            c1 = (c1x, c1y)
            c2 = (c2x, c2y)
            end = (x, y)
            _flatten_cubic(cur, c1, c2, end, tol, pts)
            cur = end
            prev_cmd = "C"
            prev_ctrl = c2
        elif C == "S":
            c2x, c2y, x, y = num(), num(), num(), num()
            if rel:
                c2x += cur[0]; c2y += cur[1]
                x += cur[0]; y += cur[1]
            if prev_cmd in ("C", "S") and prev_ctrl is not None:
                c1 = (2 * cur[0] - prev_ctrl[0], 2 * cur[1] - prev_ctrl[1])
            else:
                c1 = cur
            c2 = (c2x, c2y)
            end = (x, y)
            _flatten_cubic(cur, c1, c2, end, tol, pts)
            cur = end
            prev_cmd = "S"
            prev_ctrl = c2
        else:
            raise ValueError(f"unsupported SVG path command {cmd!r}")
    close_current()
    return contours


# ---------------------------------------------------------------------------
# Scanline fill
# ---------------------------------------------------------------------------


def _build_edges(contours: Sequence[Contour]):
    edges = []
    for pts in contours:
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            if y0 == y1:
                continue
            if y0 < y1:
                edges.append((y0, y1, x0, (x1 - x0) / (y1 - y0), 1))
            else:
                edges.append((y1, y0, x1, (x0 - x1) / (y0 - y1), -1))
    return edges


class _Canvas:
    """RGBA8 pixel buffer with source-over compositing."""

    __slots__ = ("width", "height", "buf")

    def __init__(self, width: int, height: int,
                 background: Optional[Tuple[int, int, int]] = None):
        self.width = width
        self.height = height
        if background is None:
            self.buf = bytearray(width * height * 4)
        else:
            r, g, b = background
            self.buf = bytearray(bytes((r, g, b, 255)) * (width * height))


def _flush_row(canvas: _Canvas, y: int, x_lo: int, cov: Sequence[float],
               rgb: Tuple[int, int, int], scale: float) -> None:
    buf = canvas.buf
    idx = (y * canvas.width + x_lo) * 4
    r, g, b = rgb
    for c in cov:
        if c > 0.0:
            a = c * scale
            if a > 1.0:
                a = 1.0
            sa = int(a * 255.0 + 0.5)
            if sa > 0:
                da = buf[idx + 3]
                if da == 0:
                    buf[idx] = r
                    buf[idx + 1] = g
                    buf[idx + 2] = b
                    buf[idx + 3] = sa
                elif sa == 255:
                    buf[idx] = r
                    buf[idx + 1] = g
                    buf[idx + 2] = b
                    buf[idx + 3] = 255
                else:
                    out_a255 = sa * 255 + da * (255 - sa)
                    inv = da * (255 - sa)
                    half = out_a255 // 2
                    buf[idx] = (r * sa * 255 + buf[idx] * inv + half) // out_a255
                    buf[idx + 1] = (g * sa * 255 + buf[idx + 1] * inv + half) // out_a255
                    buf[idx + 2] = (b * sa * 255 + buf[idx + 2] * inv + half) // out_a255
                    buf[idx + 3] = (out_a255 + 127) // 255
        idx += 4


def fill_contours(canvas: _Canvas, contours: Sequence[Contour],
                  rgb: Tuple[int, int, int], opacity: float = 1.0,
                  samples: int = DEFAULT_SAMPLES) -> None:
    """Fill pixel-space contours into ``canvas`` with anti-aliasing."""
    if not contours or opacity <= 0.0:
        return
    edges = _build_edges(contours)
    if not edges:
        return
    width, height = canvas.width, canvas.height
    xs: List[float] = []
    ys: List[float] = []
    for pts in contours:
        for x, y in pts:
            xs.append(x)
            ys.append(y)
    x_lo = max(0, int(math.floor(min(xs))))
    x_hi = min(width, int(math.ceil(max(xs))))
    y_lo = max(0, int(math.floor(min(ys))))
    y_hi = min(height, int(math.ceil(max(ys))))
    if x_hi <= x_lo or y_hi <= y_lo:
        return

    S = max(1, int(samples))
    t_lo = y_lo * S
    t_hi = min(height * S, y_hi * S)

    # Sort edges by their first active sub-scanline.
    prepared = []
    for (y0, y1, x0, dxdy, direction) in edges:
        t_start = int(math.ceil(y0 * S - 0.5))
        t_end = int(math.ceil(y1 * S - 0.5))
        if t_start < t_lo:
            t_start = t_lo
        if t_end > t_hi:
            t_end = t_hi
        if t_end > t_start:
            prepared.append((t_start, t_end, y0, x0, dxdy, direction))
    if not prepared:
        return
    prepared.sort(key=lambda e: e[0])

    active: List[Tuple[int, float, float, float, int]] = []
    ptr = 0
    n_prep = len(prepared)
    row = -1
    cov: List[float] = []
    inv_s = opacity / S

    for t in range(t_lo, t_hi):
        while ptr < n_prep and prepared[ptr][0] <= t:
            _t_start, t_end, y0, x0, dxdy, direction = prepared[ptr]
            active.append((t_end, y0, x0, dxdy, direction))
            ptr += 1
        if active:
            active = [e for e in active if e[0] > t]
        if not active:
            continue
        y = (t + 0.5) / S
        crossings = [(x0 + (y - y0) * dxdy, direction)
                     for (_t_end, y0, x0, dxdy, direction) in active]
        crossings.sort(key=lambda c: c[0])
        spans = []
        winding = 0
        start_x = 0.0
        for x, direction in crossings:
            prev = winding
            winding += direction
            if prev == 0 and winding != 0:
                start_x = x
            elif prev != 0 and winding == 0:
                if x > start_x:
                    spans.append((start_x, x))
        r = t // S
        if r != row:
            if row >= 0:
                _flush_row(canvas, row, x_lo, cov, rgb, inv_s)
            row = r
            cov = [0.0] * (x_hi - x_lo)
        for xa, xb in spans:
            if xa < x_lo:
                xa = float(x_lo)
            if xb > x_hi:
                xb = float(x_hi)
            if xb <= xa:
                continue
            ia = int(xa)
            ib = int(xb)
            if ia == ib:
                if ia < x_hi:
                    cov[ia - x_lo] += xb - xa
            else:
                if ia < x_hi:
                    cov[ia - x_lo] += (ia + 1 - xa)
                for px in range(ia + 1, min(ib, x_hi)):
                    cov[px - x_lo] += 1.0
                if ib < x_hi:
                    cov[ib - x_lo] += xb - ib
    if row >= 0:
        _flush_row(canvas, row, x_lo, cov, rgb, inv_s)


# ---------------------------------------------------------------------------
# SVG document rendering
# ---------------------------------------------------------------------------

_LENGTH_RE = re.compile(
    r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([a-zA-Z%]*)\s*$"
)


def _length_pt(value: Optional[str], default: float = 0.0) -> float:
    """Convert an SVG length to points (1px = 0.75pt)."""
    if value is None:
        return default
    m = _LENGTH_RE.match(str(value))
    if not m:
        return default
    v = float(m.group(1))
    unit = m.group(2).lower()
    if unit in ("", "pt", "user"):
        return v
    if unit == "px":
        return v * 0.75
    if unit == "in":
        return v * 72.0
    if unit == "cm":
        return v * 72.0 / 2.54
    if unit == "mm":
        return v * 72.0 / 25.4
    if unit == "pc":
        return v * 12.0
    return v


def _svg_size(root: ET.Element, dpi: float, width_px: Optional[int],
              height_px: Optional[int]):
    vb = root.get("viewBox")
    vx = vy = 0.0
    vw = vh = None
    if vb:
        parts = [float(v) for v in re.split(r"[\s,]+", vb.strip()) if v]
        if len(parts) == 4:
            vx, vy, vw, vh = parts
    w_pt = _length_pt(root.get("width"), vw if vw is not None else 0.0)
    h_pt = _length_pt(root.get("height"), vh if vh is not None else 0.0)
    if width_px is None:
        width_px = max(1, int(round(w_pt / 72.0 * dpi))) if w_pt > 0 else 1
    if height_px is None:
        height_px = max(1, int(round(h_pt / 72.0 * dpi))) if h_pt > 0 else 1
    width_px = max(1, int(width_px))
    height_px = max(1, int(height_px))
    if vw is None or vw <= 0:
        vw, vx = float(width_px), 0.0
    if vh is None or vh <= 0:
        vh, vy = float(height_px), 0.0
    sx = width_px / vw
    sy = height_px / vh
    base: Matrix = (sx, 0.0, 0.0, sy, -vx * sx, -vy * sy)
    return width_px, height_px, base


def _localname(el: ET.Element) -> str:
    tag = el.tag
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def _walk(el: ET.Element, ctm: Matrix, fill: Optional[str], opacity: float,
          canvas: _Canvas, samples: int) -> None:
    tag = _localname(el)
    if tag in ("defs", "clipPath", "mask", "title", "desc", "metadata", "style"):
        return
    transform = el.get("transform")
    if transform:
        ctm = _mat_mul(ctm, parse_transform(transform))
    fill_attr = el.get("fill")
    if fill_attr is not None:
        fill = fill_attr
    el_opacity = el.get("opacity")
    if el_opacity is not None:
        try:
            opacity *= float(el_opacity)
        except ValueError:
            pass
    if tag in ("svg", "g"):
        for child in el:
            _walk(child, ctm, fill, opacity, canvas, samples)
        return
    if tag not in ("path", "rect"):
        return
    rgb = parse_color(fill)
    if rgb is None:
        return
    fill_opacity = el.get("fill-opacity")
    if fill_opacity is not None:
        try:
            opacity *= float(fill_opacity)
        except ValueError:
            pass
    scale = max(math.hypot(ctm[0], ctm[1]), math.hypot(ctm[2], ctm[3]), 1e-9)
    if tag == "path":
        d = el.get("d") or ""
        tol = 0.1 / scale
        local = parse_path(d, tol)
        contours = [[_apply(ctm, x, y) for x, y in cont] for cont in local]
        fill_contours(canvas, contours, rgb, opacity, samples)
    else:  # rect
        x = _length_pt(el.get("x"), 0.0)
        y = _length_pt(el.get("y"), 0.0)
        w = _length_pt(el.get("width"), 0.0)
        h = _length_pt(el.get("height"), 0.0)
        if w <= 0 or h <= 0:
            return
        corners = [(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)]
        contours = [[_apply(ctm, px, py) for px, py in corners]]
        fill_contours(canvas, contours, rgb, opacity, samples)


def rasterize_svg_python(svg: bytes | str, dpi: float = 600,
                         width_px: Optional[int] = None,
                         height_px: Optional[int] = None,
                         *, background: Optional[str | Tuple[int, int, int]] = None,
                         samples: int = DEFAULT_SAMPLES) -> bytes:
    """Rasterise an eqrender SVG document to PNG bytes with pure Python.

    ``background`` is transparent when omitted (matching ``rsvg-convert``);
    pass ``"#ffffff"`` or an ``(r, g, b)`` tuple for an opaque image.
    """
    text = svg.decode("utf-8") if isinstance(svg, (bytes, bytearray)) else str(svg)
    root = ET.fromstring(text)
    width, height, base = _svg_size(root, float(dpi), width_px, height_px)
    bg: Optional[Tuple[int, int, int]]
    if background is None:
        bg = None
    elif isinstance(background, tuple):
        bg = background
    else:
        bg = parse_color(background)
    canvas = _Canvas(width, height, bg)
    _walk(root, base, root.get("fill") or "#000000", 1.0, canvas, samples)
    return encode_png(width, height, bytes(canvas.buf), dpi=dpi)


__all__ = [
    "DEFAULT_SAMPLES",
    "decode_png",
    "encode_png",
    "fill_contours",
    "parse_color",
    "parse_path",
    "parse_transform",
    "rasterize_svg_python",
]
