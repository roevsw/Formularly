"""Stroke parsing, normalisation, rasterisation and spatial glyph grouping.

Input formats accepted for ``input_type="strokes"``::

    [[[x, y], ...], ...]                       # list of strokes
    [{"points": [[x, y], ...]}, ...]           # list of stroke objects
    {"strokes": [...], "width": 800, "height": 600}

Coordinates may be ints/floats or ``{"x": .., "y": ..}`` objects.  Timestamps
(``t``/``time``) are accepted and ignored.  The parser is strict about types,
finite values and size limits: malformed or hostile JSON is rejected with a
structured error before any recognition work happens.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .errors import InvalidInputError, LimitExceededError
from .models import (MAX_POINTS_PER_STROKE, MAX_STROKES, MAX_TOTAL_POINTS)

Point = Tuple[float, float]
BBox = Tuple[float, float, float, float]


@dataclass
class Stroke:
    points: List[Point]

    @property
    def bbox(self) -> BBox:
        xs = [p[0] for p in self.points]
        ys = [p[1] for p in self.points]
        return min(xs), min(ys), max(xs), max(ys)


@dataclass
class BoxItem:
    """A generic item (stroke or image component) with a bounding box."""

    x0: float
    y0: float
    x1: float
    y1: float
    payload: Any = None
    is_bar_candidate: bool = False
    source: str = "stroke"

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2.0

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2.0

    def padded(self, pad: float) -> "BoxItem":
        return BoxItem(self.x0 - pad, self.y0 - pad, self.x1 + pad, self.y1 + pad,
                       self.payload, self.is_bar_candidate, self.source)


@dataclass
class GlyphGroup:
    x0: float
    y0: float
    x1: float
    y1: float
    items: List[BoxItem] = field(default_factory=list)
    bar_hint: bool = False
    source: str = "stroke"

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2.0

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2.0


# ---------------------------------------------------------------------------
# Parsing & validation
# ---------------------------------------------------------------------------

def _parse_point(pt: Any, stroke_idx: int, point_idx: int) -> Point:
    if isinstance(pt, dict):
        if "x" not in pt or "y" not in pt:
            raise InvalidInputError(
                "stroke point object must contain 'x' and 'y'",
                details={"stroke": stroke_idx, "point": point_idx})
        x, y = pt["x"], pt["y"]
    elif isinstance(pt, (list, tuple)) and len(pt) >= 2:
        x, y = pt[0], pt[1]
    else:
        raise InvalidInputError(
            "stroke point must be [x, y] or {x, y}",
            details={"stroke": stroke_idx, "point": point_idx})
    if isinstance(x, bool) or isinstance(y, bool) or not isinstance(x, (int, float)) \
            or not isinstance(y, (int, float)):
        raise InvalidInputError(
            "stroke coordinates must be finite numbers",
            details={"stroke": stroke_idx, "point": point_idx})
    xf, yf = float(x), float(y)
    if not (math.isfinite(xf) and math.isfinite(yf)):
        raise InvalidInputError(
            "stroke coordinates must be finite numbers",
            details={"stroke": stroke_idx, "point": point_idx})
    limit = 1e9
    if abs(xf) > limit or abs(yf) > limit:
        raise LimitExceededError(
            "stroke coordinates out of range", details={"limit": limit})
    return xf, yf


def parse_strokes(payload: Any) -> List[Stroke]:
    """Validate and parse a stroke payload into ``Stroke`` objects."""
    raw_strokes: Any
    if isinstance(payload, dict):
        if "strokes" not in payload:
            raise InvalidInputError("stroke payload object must contain 'strokes'")
        raw_strokes = payload["strokes"]
    elif isinstance(payload, list):
        raw_strokes = payload
    else:
        raise InvalidInputError("strokes payload must be a list or an object with 'strokes'")
    if not isinstance(raw_strokes, list):
        raise InvalidInputError("'strokes' must be a list")
    if len(raw_strokes) == 0:
        raise InvalidInputError("stroke list is empty")
    if len(raw_strokes) > MAX_STROKES:
        raise LimitExceededError(
            f"too many strokes (limit {MAX_STROKES})",
            details={"count": len(raw_strokes), "limit": MAX_STROKES})
    strokes: List[Stroke] = []
    total_points = 0
    for si, raw in enumerate(raw_strokes):
        if isinstance(raw, dict):
            if "points" not in raw:
                raise InvalidInputError("stroke object must contain 'points'",
                                        details={"stroke": si})
            pts_raw = raw["points"]
        elif isinstance(raw, list):
            pts_raw = raw
        else:
            raise InvalidInputError("each stroke must be a list of points or an object",
                                    details={"stroke": si})
        if not isinstance(pts_raw, list) or len(pts_raw) == 0:
            raise InvalidInputError("each stroke needs at least one point",
                                    details={"stroke": si})
        if len(pts_raw) > MAX_POINTS_PER_STROKE:
            raise LimitExceededError(
                f"stroke has too many points (limit {MAX_POINTS_PER_STROKE})",
                details={"stroke": si, "limit": MAX_POINTS_PER_STROKE})
        total_points += len(pts_raw)
        if total_points > MAX_TOTAL_POINTS:
            raise LimitExceededError(
                f"total points exceed limit {MAX_TOTAL_POINTS}",
                details={"limit": MAX_TOTAL_POINTS})
        pts = [_parse_point(p, si, pi) for pi, p in enumerate(pts_raw)]
        # collapse consecutive duplicate points
        cleaned: List[Point] = [pts[0]]
        for p in pts[1:]:
            if abs(p[0] - cleaned[-1][0]) > 1e-9 or abs(p[1] - cleaned[-1][1]) > 1e-9:
                cleaned.append(p)
        strokes.append(Stroke(cleaned))
    return strokes


def normalize_strokes(strokes: Sequence[Stroke], canvas: float = 1000.0,
                      margin: float = 50.0) -> List[Stroke]:
    """Translate/scale strokes to a fixed canvas preserving aspect ratio."""
    xs = [p[0] for s in strokes for p in s.points]
    ys = [p[1] for s in strokes for p in s.points]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = max_x - min_x
    span_y = max_y - min_y
    span = max(span_x, span_y)
    if span <= 1e-9:
        # A single dot: place it at the canvas centre.
        cx = cy = canvas / 2.0
        return [Stroke([(cx, cy)]) for _ in strokes]
    usable = canvas - 2 * margin
    scale = usable / span
    out: List[Stroke] = []
    for s in strokes:
        out.append(Stroke([
            (margin + (x - min_x) * scale, margin + (y - min_y) * scale)
            for x, y in s.points
        ]))
    return out


# ---------------------------------------------------------------------------
# Rasterisation for classification
# ---------------------------------------------------------------------------

def _draw_disc(bitmap: List[List[float]], cx: int, cy: int, radius: int = 1) -> None:
    h = len(bitmap)
    w = len(bitmap[0]) if h else 0
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            x, y = cx + dx, cy + dy
            if 0 <= y < h and 0 <= x < w:
                bitmap[y][x] = 1.0


def _draw_line(bitmap: List[List[float]], x0: int, y0: int, x1: int, y1: int,
               thickness: int = 1) -> None:
    dx = abs(x1 - x0)
    dy = abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx - dy
    x, y = x0, y0
    guard = 0
    while True:
        _draw_disc(bitmap, x, y, thickness)
        if x == x1 and y == y1:
            break
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x += sx
        if e2 < dx:
            err += dx
            y += sy
        guard += 1
        if guard > 100000:
            break


def rasterize_glyph(strokes: Sequence[Sequence[Point]], size: int = 64,
                    padding: int = 4) -> List[List[float]]:
    """Rasterise a set of strokes (sharing one coordinate frame) to a bitmap."""
    pts = [p for s in strokes for p in s]
    if not pts:
        return [[0.0] * size for _ in range(size)]
    min_x = min(p[0] for p in pts)
    max_x = max(p[0] for p in pts)
    min_y = min(p[1] for p in pts)
    max_y = max(p[1] for p in pts)
    w = max(max_x - min_x, 1e-6)
    h = max(max_y - min_y, 1e-6)
    usable = size - 2 * padding
    scale = min(usable / w, usable / h)
    off_x = (size - w * scale) / 2.0
    off_y = (size - h * scale) / 2.0
    bitmap = [[0.0] * size for _ in range(size)]

    def tx(p: Point) -> Tuple[int, int]:
        return (int(round(off_x + (p[0] - min_x) * scale)),
                int(round(off_y + (p[1] - min_y) * scale)))

    thickness = 1 if size <= 48 else 2
    for s in strokes:
        if len(s) == 1:
            x, y = tx(s[0])
            _draw_disc(bitmap, x, y, 2)
            continue
        prev = tx(s[0])
        for p in s[1:]:
            cur = tx(p)
            _draw_line(bitmap, prev[0], prev[1], cur[0], cur[1], thickness)
            prev = cur
    return bitmap


# ---------------------------------------------------------------------------
# Spatial grouping into glyphs
# ---------------------------------------------------------------------------

def estimate_scale(items: Sequence[BoxItem]) -> float:
    """Estimate nominal glyph size from non-bar items."""
    sizes = sorted(max(it.width, it.height) for it in items if not it.is_bar_candidate)
    if not sizes:
        sizes = sorted(max(it.width, it.height) for it in items)
    if not sizes:
        return 100.0
    mid = len(sizes) // 2
    if len(sizes) % 2:
        s = sizes[mid]
    else:
        s = 0.5 * (sizes[mid - 1] + sizes[mid])
    return max(s, 1e-6)


def _intervals_overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return min(a1, b1) - max(a0, b0)


def group_items(items: Sequence[BoxItem], *, h_gap_ratio: float = 0.06,
                v_gap_ratio: float = 0.42, scale: Optional[float] = None
                ) -> List[GlyphGroup]:
    """Group strokes/components into glyph boxes.

    Rules (all relative to the nominal glyph size ``S``):

    * wide, thin items (fraction bars) never merge with other items;
    * items merge when their boxes are within ``0.06*S`` horizontally and
      overlap vertically (touching/crossing strokes of one glyph);
    * vertically stacked items merge when they overlap horizontally and the
      gap is at most ``0.42*S`` (``i``/``j`` dots, ``=``, ``÷``, ``:``),
      unless a fraction bar lies between them.
    """
    if not items:
        return []
    S = scale if scale is not None else estimate_scale(items)
    # Mark bar candidates (wide & thin) and keep them out of the union-find.
    # A compact fraction bar sits between glyph-sized parts above and below.
    def _covers_cx(bar: BoxItem, other: BoxItem) -> bool:
        cx = (other.x0 + other.x1) / 2.0
        return bar.x0 <= cx <= bar.x1

    def _glyph_sized(it: BoxItem) -> bool:
        return max(it.width, it.height) >= 0.35 * S

    bar_flags: List[bool] = []
    for it in items:
        thin = it.width >= 0.6 * S and it.height <= 0.3 * max(it.width, 1e-6)
        above = thin and any(
            o is not it and _glyph_sized(o) and _covers_cx(it, o)
            and o.y1 <= it.y0 + 0.1 * S for o in items)
        below = thin and any(
            o is not it and _glyph_sized(o) and _covers_cx(it, o)
            and o.y0 >= it.y1 - 0.1 * S for o in items)
        is_bar = it.is_bar_candidate or (
            it.width >= 1.9 * S and it.height <= 0.45 * it.width) or (above and below)
        bar_flags.append(is_bar)
    bars = [items[i] for i in range(len(items)) if bar_flags[i]]
    nonbar_idx = [i for i in range(len(items)) if not bar_flags[i]]
    parent = {i: i for i in nonbar_idx}

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    # Sort by x0 for a sweep over horizontal neighbours.
    order = sorted(nonbar_idx, key=lambda i: items[i].x0)
    h_tol = h_gap_ratio * S
    v_tol = v_gap_ratio * S
    for oi in range(len(order)):
        i = order[oi]
        a = items[i]
        for oj in range(oi + 1, len(order)):
            j = order[oj]
            b = items[j]
            if b.x0 > a.x1 + max(h_tol, v_tol):
                break
            if find(i) == find(j):
                continue
            # A dot above a stem (i, j) belongs to that glyph; a decimal point
            # sits low and is left alone.
            dot_i = max(a.width, a.height) <= 0.25 * S
            dot_j = max(b.width, b.height) <= 0.25 * S
            if dot_i != dot_j:
                dot, other = (a, b) if dot_i else (b, a)
                if (dot.cy < other.cy
                        and other.x0 - 0.15 * S <= dot.cx <= other.x1 + 0.15 * S):
                    union(i, j)
                    continue
            x_overlap = _intervals_overlap(a.x0, a.x1, b.x0, b.x1)
            y_overlap = _intervals_overlap(a.y0, a.y1, b.y0, b.y1)
            h_gap = max(0.0, -x_overlap)
            v_gap = max(0.0, -y_overlap)
            merge = False
            # touching or overlapping boxes (multi-stroke glyphs)
            if h_gap <= h_tol and v_gap <= h_tol:
                merge = True
            # vertically stacked parts (dot above i/j, = bars, division sign)
            elif v_gap <= v_tol and x_overlap >= 0.25 * min(a.width, b.width):
                upper, lower = (a, b) if a.cy <= b.cy else (b, a)
                blocked = False
                for bar in bars:
                    if (bar.cy > upper.cy and bar.cy < lower.cy
                            and _intervals_overlap(bar.x0, bar.x1,
                                                   min(a.x0, b.x0), max(a.x1, b.x1)) > 0):
                        blocked = True
                        break
                if not blocked:
                    merge = True
            if merge:
                union(i, j)

    clusters: Dict[int, List[BoxItem]] = {}
    for i in nonbar_idx:
        clusters.setdefault(find(i), []).append(items[i])
    groups: List[GlyphGroup] = []
    for cluster in clusters.values():
        x0 = min(it.x0 for it in cluster)
        y0 = min(it.y0 for it in cluster)
        x1 = max(it.x1 for it in cluster)
        y1 = max(it.y1 for it in cluster)
        groups.append(GlyphGroup(x0, y0, x1, y1, cluster, bar_hint=False,
                                 source=cluster[0].source))
    for bar in bars:
        groups.append(GlyphGroup(bar.x0, bar.y0, bar.x1, bar.y1, [bar],
                                 bar_hint=True, source=bar.source))
    groups.sort(key=lambda g: (g.x0, g.y0))
    return groups


def strokes_to_items(strokes: Sequence[Stroke]) -> List[BoxItem]:
    items: List[BoxItem] = []
    for s in strokes:
        x0, y0, x1, y1 = s.bbox
        items.append(BoxItem(x0, y0, x1, y1, payload=s.points,
                             is_bar_candidate=False, source="stroke"))
    return items


def median(values: Sequence[float], default: float = 0.0) -> float:
    if not values:
        return default
    vals = sorted(values)
    n = len(vals)
    if n % 2:
        return vals[n // 2]
    return 0.5 * (vals[n // 2 - 1] + vals[n // 2])
