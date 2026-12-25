"""Pure-standard-library PNG rasterizer and encoder.

Implements:
* a byte-buffer RGB canvas with alpha blending,
* anti-aliased lines (distance-field coverage; fast paths for horizontal and
  vertical lines), circles and supersampled polygons,
* a compact embedded 5x9 bitmap font for tick labels, titles and legends,
* a minimal PNG encoder (IHDR/IDAT/IEND, zlib compression, CRC32).

No third-party package (not even PIL) is imported.  The output is a valid
8-bit truecolour PNG with deterministic bytes for a given scene.
"""

from __future__ import annotations

import math
import struct
import zlib
from typing import Iterable, Sequence

from .font import FONT_HEIGHT, FONT_WIDTH, GLYPHS, MISSING
from .scene import Scene, SeriesPlot, segment_is_closed
from .styles import Theme, hex_to_rgb
from .viewport import Layout

Point = tuple[float, float]
Rect = tuple[float, float, float, float]  # x0, y0, x1, y1 in pixels


# --------------------------------------------------------------------------
# PNG encoder
# --------------------------------------------------------------------------
def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def encode_png(width: int, height: int, rgb: bytes | bytearray, *, level: int = 9) -> bytes:
    """Encode tightly packed RGB bytes as an 8-bit truecolour PNG."""
    if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
        raise ValueError("PNG dimensions must be positive integers")
    if width > 16384 or height > 16384:
        raise ValueError("PNG dimensions exceed 16384 px")
    stride = width * 3
    if len(rgb) != stride * height:
        raise ValueError("RGB buffer size does not match dimensions")
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter type 0 (None)
        raw.extend(rgb[y * stride:(y + 1) * stride])
    compressed = zlib.compress(bytes(raw), level)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", compressed)
        + _png_chunk(b"IEND", b"")
    )


def decode_png(data: bytes) -> tuple[int, int, bytes]:
    """Minimal PNG decoder for tests/verification (8-bit RGB, filter 0-4)."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("not a PNG")
    pos = 8
    width = height = 0
    idat = bytearray()
    while pos + 8 <= len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        tag = data[pos + 4:pos + 8]
        payload = data[pos + 8:pos + 8 + length]
        (crc,) = struct.unpack(">I", data[pos + 8 + length:pos + 12 + length])
        if (zlib.crc32(tag + payload) & 0xFFFFFFFF) != crc:
            raise ValueError(f"CRC mismatch in chunk {tag!r}")
        pos += 12 + length
        if tag == b"IHDR":
            width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(">IIBBBBB", payload)
            if (bit_depth, color_type, comp, filt, interlace) != (8, 2, 0, 0, 0):
                raise ValueError("unsupported PNG format")
        elif tag == b"IDAT":
            idat.extend(payload)
        elif tag == b"IEND":
            break
    raw = zlib.decompress(bytes(idat))
    stride = width * 3
    if len(raw) != (stride + 1) * height:
        raise ValueError("unexpected decompressed size")
    out = bytearray(stride * height)
    prev = bytearray(stride)
    p = 0
    for y in range(height):
        ftype = raw[p]
        p += 1
        row = bytearray(raw[p:p + stride])
        p += stride
        if ftype == 1:  # Sub
            for i in range(3, stride):
                row[i] = (row[i] + row[i - 3]) & 0xFF
        elif ftype == 2:  # Up
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif ftype == 3:  # Average
            for i in range(stride):
                left = row[i - 3] if i >= 3 else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:  # Paeth
            for i in range(stride):
                a = row[i - 3] if i >= 3 else 0
                b = prev[i]
                c = prev[i - 3] if i >= 3 else 0
                pp = a + b - c
                pa, pb, pc = abs(pp - a), abs(pp - b), abs(pp - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 0xFF
        elif ftype != 0:
            raise ValueError(f"unsupported filter type {ftype}")
        out[y * stride:(y + 1) * stride] = row
        prev = row
    return width, height, bytes(out)


# --------------------------------------------------------------------------
# Text fallback
# --------------------------------------------------------------------------
_ASCII_MAP = {
    "π": "pi", "θ": "theta", "α": "alpha", "β": "beta", "γ": "gamma",
    "δ": "delta", "λ": "lambda", "μ": "mu", "ρ": "rho", "σ": "sigma",
    "τ": "tau", "φ": "phi", "ω": "omega", "²": "^2", "³": "^3",
    "−": "-", "–": "-", "×": "x", "·": "*", "÷": "/", "√": "sqrt",
    "≤": "<=", "≥": ">=", "≠": "!=", "∞": "inf", "…": "...",
}


def ascii_fallback(text: str) -> str:
    out: list[str] = []
    for ch in text:
        if ch in GLYPHS:
            out.append(ch)
        elif ch in _ASCII_MAP:
            out.append(_ASCII_MAP[ch])
        elif ord(ch) > 126:
            out.append("?")
        else:
            out.append(ch)
    return "".join(out)


def text_width(text: str, scale: int) -> int:
    if not text:
        return 0
    return len(text) * (FONT_WIDTH + 1) * scale - scale


# --------------------------------------------------------------------------
# Raster canvas
# --------------------------------------------------------------------------
def _clamp01(v: float) -> float:
    return 0.0 if v <= 0.0 else (1.0 if v >= 1.0 else v)


def clip_segment(x0: float, y0: float, x1: float, y1: float, rect: Rect) -> tuple[float, float, float, float] | None:
    """Liang-Barsky segment clipping against an axis-aligned rectangle."""
    rx0, ry0, rx1, ry1 = rect
    dx = x1 - x0
    dy = y1 - y0
    p = (-dx, dx, -dy, dy)
    q = (x0 - rx0, rx1 - x0, y0 - ry0, ry1 - y0)
    u0, u1 = 0.0, 1.0
    for pi, qi in zip(p, q):
        if pi == 0.0:
            if qi < 0.0:
                return None
            continue
        t = qi / pi
        if pi < 0.0:
            if t > u1:
                return None
            if t > u0:
                u0 = t
        else:
            if t < u0:
                return None
            if t < u1:
                u1 = t
    return x0 + u0 * dx, y0 + u0 * dy, x0 + u1 * dx, y0 + u1 * dy


class Raster:
    """An RGB pixel buffer with anti-aliased drawing primitives."""

    def __init__(self, width: int, height: int, background: tuple[int, int, int] = (255, 255, 255)):
        self.width = int(width)
        self.height = int(height)
        self.buf = bytearray(bytes(background) * (self.width * self.height))
        self._rgb_cache: dict[str, tuple[int, int, int]] = {}

    # -- helpers -----------------------------------------------------------
    def _rgb(self, color: str | tuple[int, int, int]) -> tuple[int, int, int]:
        if isinstance(color, tuple):
            return color
        rgb = self._rgb_cache.get(color)
        if rgb is None:
            rgb = hex_to_rgb(color)
            self._rgb_cache[color] = rgb
        return rgb

    def _blend(self, x: int, y: int, rgb: tuple[int, int, int], alpha: int) -> None:
        if x < 0 or y < 0 or x >= self.width or y >= self.height or alpha <= 0:
            return
        idx = (y * self.width + x) * 3
        buf = self.buf
        if alpha >= 255:
            buf[idx] = rgb[0]
            buf[idx + 1] = rgb[1]
            buf[idx + 2] = rgb[2]
            return
        inv = 255 - alpha
        buf[idx] = (rgb[0] * alpha + buf[idx] * inv + 127) // 255
        buf[idx + 1] = (rgb[1] * alpha + buf[idx + 1] * inv + 127) // 255
        buf[idx + 2] = (rgb[2] * alpha + buf[idx + 2] * inv + 127) // 255

    # -- primitives --------------------------------------------------------
    def fill_rect(self, x0: float, y0: float, x1: float, y1: float, color, alpha: int = 255) -> None:
        rgb = self._rgb(color)
        ix0 = max(0, int(round(min(x0, x1))))
        ix1 = min(self.width, int(round(max(x0, x1))))
        iy0 = max(0, int(round(min(y0, y1))))
        iy1 = min(self.height, int(round(max(y0, y1))))
        if ix1 <= ix0 or iy1 <= iy0:
            return
        if alpha >= 255:
            row = bytes(rgb) * (ix1 - ix0)
            for y in range(iy0, iy1):
                start = (y * self.width + ix0) * 3
                self.buf[start:start + len(row)] = row
        else:
            for y in range(iy0, iy1):
                base = y * self.width
                for x in range(ix0, ix1):
                    self._blend(x, y, rgb, alpha)

    def line(self, x0: float, y0: float, x1: float, y1: float, color, width: float = 1.0,
             alpha: int = 255) -> None:
        rgb = self._rgb(color)
        half = max(0.25, width * 0.5)
        radius = half + 0.5
        # Horizontal fast path.
        if abs(y1 - y0) <= 1e-9:
            xa, xb = (x0, x1) if x0 <= x1 else (x1, x0)
            ix0 = max(0, int(math.floor(xa - half)))
            ix1 = min(self.width - 1, int(math.ceil(xb + half)))
            iy0 = max(0, int(math.floor(y0 - radius)))
            iy1 = min(self.height - 1, int(math.ceil(y0 + radius)))
            for y in range(iy0, iy1 + 1):
                cov = _clamp01(radius - abs((y + 0.5) - y0))
                a = int(alpha * cov)
                if a <= 0:
                    continue
                for x in range(ix0, ix1 + 1):
                    self._blend(x, y, rgb, a)
            return
        # Vertical fast path.
        if abs(x1 - x0) <= 1e-9:
            ya, yb = (y0, y1) if y0 <= y1 else (y1, y0)
            iy0 = max(0, int(math.floor(ya - half)))
            iy1 = min(self.height - 1, int(math.ceil(yb + half)))
            ix0 = max(0, int(math.floor(x0 - radius)))
            ix1 = min(self.width - 1, int(math.ceil(x0 + radius)))
            for x in range(ix0, ix1 + 1):
                cov = _clamp01(radius - abs((x + 0.5) - x0))
                a = int(alpha * cov)
                if a <= 0:
                    continue
                for y in range(iy0, iy1 + 1):
                    self._blend(x, y, rgb, a)
            return
        dx = x1 - x0
        dy = y1 - y0
        seg2 = dx * dx + dy * dy
        bx0 = max(0, int(math.floor(min(x0, x1) - radius)))
        bx1 = min(self.width - 1, int(math.ceil(max(x0, x1) + radius)))
        by0 = max(0, int(math.floor(min(y0, y1) - radius)))
        by1 = min(self.height - 1, int(math.ceil(max(y0, y1) + radius)))
        if seg2 <= 1e-18:
            self.circle(x0, y0, half, fill=rgb, alpha=alpha)
            return
        for py in range(by0, by1 + 1):
            cy = py + 0.5
            for px in range(bx0, bx1 + 1):
                cx = px + 0.5
                t = ((cx - x0) * dx + (cy - y0) * dy) / seg2
                if t < 0.0:
                    t = 0.0
                elif t > 1.0:
                    t = 1.0
                ddx = cx - (x0 + t * dx)
                ddy = cy - (y0 + t * dy)
                dist = math.hypot(ddx, ddy)
                if dist < half:
                    cov = 1.0
                else:
                    cov = radius - dist
                    if cov <= 0.0:
                        continue
                a = int(alpha * cov)
                if a > 0:
                    self._blend(px, py, rgb, a)

    def polyline(self, points: Sequence[Point], color, width: float = 1.0, *,
                 closed: bool = False, alpha: int = 255, clip: Rect | None = None) -> None:
        if len(points) < 2:
            return
        seq = list(points)
        if closed:
            seq.append(seq[0])
        for (x0, y0), (x1, y1) in zip(seq, seq[1:]):
            seg = (x0, y0, x1, y1) if clip is None else clip_segment(x0, y0, x1, y1, clip)
            if seg is None:
                continue
            self.line(seg[0], seg[1], seg[2], seg[3], color, width=width, alpha=alpha)

    def circle(self, cx: float, cy: float, r: float, *, fill=None, stroke=None,
               stroke_width: float = 1.0, alpha: int = 255) -> None:
        radius = r + stroke_width
        x0 = max(0, int(math.floor(cx - radius - 1)))
        x1 = min(self.width - 1, int(math.ceil(cx + radius + 1)))
        y0 = max(0, int(math.floor(cy - radius - 1)))
        y1 = min(self.height - 1, int(math.ceil(cy + radius + 1)))
        fill_rgb = self._rgb(fill) if fill is not None else None
        stroke_rgb = self._rgb(stroke) if stroke is not None else None
        ring_center = max(0.0, r - stroke_width * 0.5)
        for py in range(y0, y1 + 1):
            dy = (py + 0.5) - cy
            for px in range(x0, x1 + 1):
                dx = (px + 0.5) - cx
                d = math.hypot(dx, dy)
                if fill_rgb is not None:
                    cov = _clamp01(r + 0.5 - d)
                    if cov > 0:
                        self._blend(px, py, fill_rgb, int(alpha * cov))
                if stroke_rgb is not None:
                    cov = _clamp01(stroke_width * 0.5 + 0.5 - abs(d - ring_center))
                    if cov > 0:
                        self._blend(px, py, stroke_rgb, int(alpha * cov))

    def polygon(self, points: Sequence[Point], *, fill=None, stroke=None, stroke_width: float = 1.0) -> None:
        if len(points) < 3:
            return
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        x0 = max(0, int(math.floor(min(xs))) - 1)
        x1 = min(self.width - 1, int(math.ceil(max(xs))) + 1)
        y0 = max(0, int(math.floor(min(ys))) - 1)
        y1 = min(self.height - 1, int(math.ceil(max(ys))) + 1)
        n = len(points)
        if fill is not None:
            rgb = self._rgb(fill)
            # Single polygon in these scenes: test the first triple winding-free
            # via crossing number at 4 subsamples for anti-aliasing.
            for py in range(y0, y1 + 1):
                for px in range(x0, x1 + 1):
                    hits = 0
                    for sy in (-0.25, 0.25):
                        for sx in (-0.25, 0.25):
                            x = px + 0.5 + sx
                            y = py + 0.5 + sy
                            inside = False
                            j = n - 1
                            for i in range(n):
                                xi, yi = points[i]
                                xj, yj = points[j]
                                if ((yi > y) != (yj > y)) and (
                                    x < (xj - xi) * (y - yi) / (yj - yi) + xi
                                ):
                                    inside = not inside
                                j = i
                            if inside:
                                hits += 1
                    if hits:
                        self._blend(px, py, rgb, int(255 * hits / 4))
        if stroke is not None:
            self.polyline(points, stroke, width=stroke_width, closed=True)

    def text(self, x: float, y: float, text: str, color, *, scale: int = 2,
             anchor: str = "start", bold: bool = False) -> None:
        """Draw *text* with the top-left of its cell at (x, y)."""
        rgb = self._rgb(color)
        s = ascii_fallback(text)
        if not s:
            return
        scale = max(1, int(scale))
        w = text_width(s, scale)
        if anchor == "middle":
            x = x - w / 2.0
        elif anchor == "end":
            x = x - w
        ix = int(round(x))
        iy = int(round(y))
        cell_w = FONT_WIDTH * scale
        advance = (FONT_WIDTH + 1) * scale
        for ci, ch in enumerate(s):
            glyph = GLYPHS.get(ch, MISSING)
            gx = ix + ci * advance
            for row_idx, row in enumerate(glyph):
                if "#" not in row:
                    continue
                for col_idx, bit in enumerate(row):
                    if bit != "#":
                        continue
                    px0 = gx + col_idx * scale
                    py0 = iy + row_idx * scale
                    self.fill_rect(px0, py0, px0 + scale, py0 + scale, rgb)
                    if bold:
                        self.fill_rect(px0 + max(1, scale // 2), py0,
                                       px0 + scale + max(1, scale // 2), py0 + scale, rgb)

    def to_png(self, level: int = 9) -> bytes:
        return encode_png(self.width, self.height, self.buf, level=level)


# --------------------------------------------------------------------------
# Scene renderer
# --------------------------------------------------------------------------
def _dashed(raster: Raster, x0: float, y0: float, x1: float, y1: float, color,
            width: float, dash: float = 6.0, gap: float = 4.0, clip: Rect | None = None) -> None:
    total = math.hypot(x1 - x0, y1 - y0)
    if total <= 0:
        return
    ux, uy = (x1 - x0) / total, (y1 - y0) / total
    pos = 0.0
    while pos < total:
        end = min(total, pos + dash)
        ax, ay = x0 + ux * pos, y0 + uy * pos
        bx, by = x0 + ux * end, y0 + uy * end
        seg = (ax, ay, bx, by) if clip is None else clip_segment(ax, ay, bx, by, clip)
        if seg is not None:
            raster.line(seg[0], seg[1], seg[2], seg[3], color, width=width)
        pos = end + gap


def render_png(scene: Scene, *, level: int = 9) -> bytes:
    """Render *scene* to PNG bytes using only the standard library."""
    th: Theme = scene.theme
    L: Layout = scene.layout
    W, H = scene.width, scene.height
    vp = L.viewport

    raster = Raster(W, H, hex_to_rgb(th.background))
    # Plot background.
    plot_rect: Rect = (L.left, L.top, L.left + L.plot_width, L.top + L.plot_height)
    raster.fill_rect(*plot_rect, th.plot_background)

    x0, y0 = L.left, L.top
    x1, y1 = plot_rect[2], plot_rect[3]

    # Grid.
    if scene.show_grid:
        if scene.show_minor_grid:
            for t in scene.x_minor:
                px, _ = L.to_px(t, vp.ymin)
                raster.line(px, y0, px, y1, th.grid_minor, width=1.0)
            for t in scene.y_minor:
                _, py = L.to_px(vp.xmin, t)
                raster.line(x0, py, x1, py, th.grid_minor, width=1.0)
        for t, _label in scene.x_ticks:
            px, _ = L.to_px(t, vp.ymin)
            raster.line(px, y0, px, y1, th.grid_major, width=1.0)
        for t, _label in scene.y_ticks:
            _, py = L.to_px(vp.xmin, t)
            raster.line(x0, py, x1, py, th.grid_major, width=1.0)

    # Asymptotes.
    for xv in scene.vlines:
        px, _ = L.to_px(xv, vp.ymin)
        _dashed(raster, px, y0, px, y1, th.asymptote, 1.3, clip=plot_rect)
    for yv in scene.hlines:
        _, py = L.to_px(vp.xmin, yv)
        _dashed(raster, x0, py, x1, py, th.asymptote, 1.3, clip=plot_rect)

    # Zero axes with arrowheads.
    if vp.ymin <= 0 <= vp.ymax:
        _, py0 = L.to_px(vp.xmin, 0.0)
        raster.line(x0, py0, x1, py0, th.axis, width=1.25)
        raster.polygon([(x1, py0), (x1 - 7, py0 - 3.5), (x1 - 7, py0 + 3.5)], fill=th.axis)
    if vp.xmin <= 0 <= vp.xmax:
        px0, _ = L.to_px(0.0, vp.ymin)
        raster.line(px0, y0, px0, y1, th.axis, width=1.25)
        raster.polygon([(px0, y0), (px0 - 3.5, y0 + 7), (px0 + 3.5, y0 + 7)], fill=th.axis)

    # Curves.
    for series in scene.series:
        for idx, seg in enumerate(series.segments):
            if not seg:
                continue
            pts = [L.to_px(x, y) for x, y in seg]
            closed = series.closed[idx] if idx < len(series.closed) else False
            if len(pts) == 1 or (len(pts) == 2 and pts[0] == pts[1]):
                raster.circle(pts[0][0], pts[0][1], 2.2, fill=series.color)
                continue
            raster.polyline(pts, series.color, width=2.2, closed=closed, clip=plot_rect)

    # Markers.
    for marker in scene.markers:
        px, py = L.to_px(marker.x, marker.y)
        if marker.kind == "root":
            raster.circle(px, py, 4.0, fill=th.root, stroke=th.marker_edge, stroke_width=1.5)
        elif marker.kind == "intersection":
            poly = [(px, py - 5), (px + 5, py), (px, py + 5), (px - 5, py)]
            raster.polygon(poly, fill=th.intersection, stroke=th.marker_edge, stroke_width=1.2)
        elif marker.kind == "maximum":
            poly = [(px, py - 5.5), (px + 5, py + 4), (px - 5, py + 4)]
            raster.polygon(poly, fill=th.extremum, stroke=th.marker_edge, stroke_width=1.2)
        else:
            poly = [(px, py + 5.5), (px + 5, py - 4), (px - 5, py - 4)]
            raster.polygon(poly, fill=th.extremum, stroke=th.marker_edge, stroke_width=1.2)

    # Border.
    raster.fill_rect(x0, y0, x1, y0 + 1, th.border)
    raster.fill_rect(x0, y1 - 1, x1, y1, th.border)
    raster.fill_rect(x0, y0, x0 + 1, y1, th.border)
    raster.fill_rect(x1 - 1, y0, x1, y1, th.border)

    # Tick marks + labels (bitmap text).
    tick_scale = 2 if min(W, H) >= 360 else 1
    label_h = FONT_HEIGHT * tick_scale
    for t, label in scene.x_ticks:
        px, _ = L.to_px(t, vp.ymin)
        raster.line(px, y1, px, y1 + 5, th.axis, width=1.2)
        raster.text(px, y1 + 10, label, th.text_muted, scale=tick_scale, anchor="middle")
    for t, label in scene.y_ticks:
        _, py = L.to_px(vp.xmin, t)
        raster.line(x0 - 5, py, x0, py, th.axis, width=1.2)
        raster.text(x0 - 9, py - label_h / 2.0, label, th.text_muted, scale=tick_scale, anchor="end")

    # Axis labels.
    if scene.x_label:
        raster.text(x0 + L.plot_width / 2.0, H - label_h - 6, scene.x_label, th.text,
                    scale=tick_scale, anchor="middle")
    if scene.y_label:
        raster.text(6, 6, scene.y_label, th.text, scale=tick_scale, anchor="start")

    # Title.
    if scene.title:
        raster.text(W / 2.0, 8, scene.title, th.text, scale=tick_scale, anchor="middle", bold=True)

    # Legend.
    if scene.show_legend and scene.series:
        _render_legend_png(raster, scene, L, tick_scale)

    return raster.to_png(level=level)


def _render_legend_png(raster: Raster, scene: Scene, L: Layout, scale: int) -> None:
    th = scene.theme
    entries = [s for s in scene.series if s.segments]
    if not entries:
        return
    row_h = FONT_HEIGHT * scale + 6
    max_chars = max(min(len(ascii_fallback(s.label)), 36) for s in entries)
    box_w = 36 + text_width("X" * max_chars, scale) + 12
    box_h = 10 + row_h * len(entries)
    px1 = L.left + L.plot_width - 10
    py0 = L.top + 10
    px0 = max(L.left + 4, px1 - box_w)
    if px0 >= px1 - 30 or py0 + box_h > L.top + L.plot_height:
        return
    raster.fill_rect(px0, py0, px1, py0 + box_h, th.legend_bg)
    raster.fill_rect(px0, py0, px1, py0 + 1, th.legend_border)
    raster.fill_rect(px0, py0 + box_h - 1, px1, py0 + box_h, th.legend_border)
    raster.fill_rect(px0, py0, px0 + 1, py0 + box_h, th.legend_border)
    raster.fill_rect(px1 - 1, py0, px1, py0 + box_h, th.legend_border)
    for i, s in enumerate(entries):
        cy = py0 + 8 + row_h * i + (FONT_HEIGHT * scale) / 2.0
        raster.line(px0 + 8, cy, px0 + 26, cy, s.color, width=2.4)
        label = ascii_fallback(s.label)
        if len(label) > 36:
            label = label[:33] + "..."
        raster.text(px0 + 32, cy - FONT_HEIGHT * scale / 2.0, label, th.text, scale=scale)
