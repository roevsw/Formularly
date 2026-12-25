"""Dependency-free preprocessing for photographed and printed equation images.

Photographs and scans rarely look like the clean binary bitmaps the glyph
matcher was designed for: lighting falls off across the page, the camera is
slightly rotated, and sensor noise leaves isolated specks.  The functions in
this module correct those problems before connected-component segmentation
while staying inside the Python standard library:

* uneven illumination: local paper brightness is estimated with a box blur
  and subtracted, then an Otsu threshold is applied to the contrast map;
* skew: the baseline angle is estimated from the bottoms of the tallest
  connected components and the image is rotated back with bilinear sampling;
* small images: very small bitmaps are upscaled with nearest-neighbour
  replication so stroke widths and gaps become measurable;
* impulse noise: isolated ink pixels are removed, single-pixel holes are
  filled, and a 3x3 majority filter is applied when strokes are at least two
  pixels wide.

All steps are deterministic and operate on the bounded images accepted by
:mod:`image` (``MAX_IMAGE_PIXELS``), so oversized payloads are rejected before
this module runs.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from .image import Bitmap, Component, _otsu_threshold, connected_components
from .strokes import BoxItem, estimate_scale

# Minimum contrast (0..255) required before a pixel counts as ink.  Faint
# pencil marks below this level are left for an external provider.
MIN_CONTRAST = 12


@dataclass
class PreprocessReport:
    """What the preprocessing stage changed, for warnings and diagnostics."""

    applied: List[str] = field(default_factory=list)
    skew_degrees: float = 0.0
    scale_factor: int = 1
    specks_found: int = 0

    def note(self, message: str) -> None:
        if message not in self.applied:
            self.applied.append(message)


# ---------------------------------------------------------------------------
# Small numeric helpers
# ---------------------------------------------------------------------------

def _median(values: Sequence[float]) -> float:
    vals = sorted(values)
    n = len(vals)
    if not n:
        return 0.0
    return float(vals[n // 2]) if n % 2 else 0.5 * (vals[n // 2 - 1] + vals[n // 2])


def _box_blur(gray: Sequence[Sequence[int]], radius: int) -> List[List[int]]:
    """Separable box blur using running prefix sums (O(width * height))."""
    h = len(gray)
    w = len(gray[0]) if h else 0
    if h == 0 or w == 0:
        return []
    radius = max(1, min(radius, max(h, w)))
    tmp: List[List[int]] = [[0] * w for _ in range(h)]
    for y in range(h):
        row = gray[y]
        prefix = [0] * (w + 1)
        acc = 0
        for x in range(w):
            acc += row[x]
            prefix[x + 1] = acc
        out_row = tmp[y]
        for x in range(w):
            x0 = x - radius
            if x0 < 0:
                x0 = 0
            x1 = x + radius + 1
            if x1 > w:
                x1 = w
            out_row[x] = (prefix[x1] - prefix[x0]) // (x1 - x0)
    out: List[List[int]] = [[0] * w for _ in range(h)]
    for x in range(w):
        prefix = [0] * (h + 1)
        acc = 0
        for y in range(h):
            acc += tmp[y][x]
            prefix[y + 1] = acc
        for y in range(h):
            y0 = y - radius
            if y0 < 0:
                y0 = 0
            y1 = y + radius + 1
            if y1 > h:
                y1 = h
            out[y][x] = (prefix[y1] - prefix[y0]) // (y1 - y0)
    return out


def binarize_adaptive(gray: Sequence[Sequence[int]]) -> List[List[int]]:
    """Threshold a luminance image against its local background.

    Returns an ink mask (1 = ink) where a pixel counts as ink when it is
    ``MIN_CONTRAST`` levels darker than the local paper brightness and above
    the Otsu threshold of the contrast map.  This keeps printed strokes on
    unevenly lit photographs instead of letting the global threshold swallow
    a whole side of the page.
    """
    h = len(gray)
    w = len(gray[0]) if h else 0
    if h == 0 or w == 0:
        return []
    radius = max(4, min(h, w) // 6)
    bg = _box_blur(gray, radius)
    diff: List[List[int]] = []
    hist = [0] * 256
    for y in range(h):
        grow = gray[y]
        brow = bg[y]
        row: List[int] = []
        for x in range(w):
            d = brow[x] - grow[x]
            if d < 0:
                d = 0
            elif d > 255:
                d = 255
            row.append(d)
            hist[d] += 1
        diff.append(row)
    threshold = max(_otsu_threshold(hist), MIN_CONTRAST)
    return [[1 if diff[y][x] > threshold else 0 for x in range(w)]
            for y in range(h)]


# ---------------------------------------------------------------------------
# Scaling and rotation
# ---------------------------------------------------------------------------

def _upscale_factor(width: int, height: int) -> int:
    short = min(width, height)
    if short >= 24:
        return 1
    return max(2, min(6, 48 // max(1, short)))


def _upscale_rows(rows: Sequence[Sequence[int]], factor: int) -> List[List[int]]:
    if factor <= 1:
        return [list(row) for row in rows]
    h = len(rows)
    w = len(rows[0]) if h else 0
    out: List[List[int]] = []
    for y in range(h * factor):
        src = rows[y // factor]
        line: List[int] = []
        for x in range(w * factor):
            line.append(src[x // factor])
        out.append(line)
    return out


def estimate_skew(ink: Sequence[Sequence[int]]) -> float:
    """Estimate the baseline angle of a text line in degrees, or 0.0.

    The bottoms of the tallest connected components (digits and ascenders)
    sit on the text baseline, so a weighted least-squares line through them
    gives the skew.  Short or symmetric ink clusters return 0.0 instead of a
    guess.
    """
    h = len(ink)
    w = len(ink[0]) if h else 0
    if h < 4 or w < 4:
        return 0.0
    comps = [c for c in connected_components(Bitmap(w, h, [list(r) for r in ink]),
                                             min_area=2) if c.area >= 4]
    if len(comps) < 2:
        return 0.0

    def fit(points: List[Tuple[float, float, float]]) -> Optional[float]:
        weight = sum(p[2] for p in points)
        if weight <= 0:
            return None
        mx = sum(p[0] * p[2] for p in points) / weight
        my = sum(p[1] * p[2] for p in points) / weight
        num = sum((p[0] - mx) * (p[1] - my) * p[2] for p in points)
        den = sum((p[0] - mx) ** 2 * p[2] for p in points)
        if den <= 1e-9:
            return None
        return math.degrees(math.atan(num / den))

    tallest = max(c.height for c in comps)
    tall = [c for c in comps if c.height >= 0.8 * tallest]
    if len(tall) < 2:
        return 0.0
    angle = fit([((c.x0 + c.x1) / 2.0, float(c.y1), float(c.area)) for c in tall])
    if angle is None or abs(angle) < 0.9 or abs(angle) > 12.0:
        return 0.0
    return round(float(angle), 2)


def rotate_gray(gray: Sequence[Sequence[int]], angle_deg: float,
                fill: int = 255) -> List[List[int]]:
    """Rotate a luminance image by ``angle_deg`` with bilinear sampling."""
    h = len(gray)
    w = len(gray[0]) if h else 0
    if h == 0 or w == 0 or abs(angle_deg) < 1e-6:
        return [list(row) for row in gray]
    rad = math.radians(angle_deg)
    c = math.cos(rad)
    s = math.sin(rad)
    nw = int(math.ceil(abs(w * c) + abs(h * s)))
    nh = int(math.ceil(abs(w * s) + abs(h * c)))
    cx = (w - 1) / 2.0
    cy = (h - 1) / 2.0
    ncx = (nw - 1) / 2.0
    ncy = (nh - 1) / 2.0
    out: List[List[int]] = [[fill] * nw for _ in range(nh)]
    for y in range(nh):
        dy = y - ncy
        row = out[y]
        for x in range(nw):
            dx = x - ncx
            sx = dx * c + dy * s + cx
            sy = -dx * s + dy * c + cy
            x0 = int(math.floor(sx))
            y0 = int(math.floor(sy))
            if x0 < -1 or y0 < -1 or x0 >= w or y0 >= h:
                continue
            fx = sx - x0
            fy = sy - y0
            xa = 0 if x0 < 0 else (w - 1 if x0 > w - 1 else x0)
            xb = 0 if x0 + 1 < 0 else (w - 1 if x0 + 1 > w - 1 else x0 + 1)
            ya = 0 if y0 < 0 else (h - 1 if y0 > h - 1 else y0)
            yb = 0 if y0 + 1 < 0 else (h - 1 if y0 + 1 > h - 1 else y0 + 1)
            v = (gray[ya][xa] * (1 - fx) * (1 - fy)
                 + gray[ya][xb] * fx * (1 - fy)
                 + gray[yb][xa] * (1 - fx) * fy
                 + gray[yb][xb] * fx * fy)
            row[x] = int(round(v))
    return out


def rotate_ink(ink: Sequence[Sequence[int]], angle_deg: float) -> List[List[int]]:
    """Nearest-neighbour rotation for binary ink masks without luminance."""
    h = len(ink)
    w = len(ink[0]) if h else 0
    if h == 0 or w == 0 or abs(angle_deg) < 1e-6:
        return [list(row) for row in ink]
    rad = math.radians(angle_deg)
    c = math.cos(rad)
    s = math.sin(rad)
    nw = int(math.ceil(abs(w * c) + abs(h * s)))
    nh = int(math.ceil(abs(w * s) + abs(h * c)))
    cx = (w - 1) / 2.0
    cy = (h - 1) / 2.0
    ncx = (nw - 1) / 2.0
    ncy = (nh - 1) / 2.0
    out: List[List[int]] = [[0] * nw for _ in range(nh)]
    for y in range(nh):
        dy = y - ncy
        row = out[y]
        for x in range(nw):
            dx = x - ncx
            sx = int(round(dx * c + dy * s + cx))
            sy = int(round(-dx * s + dy * c + cy))
            if 0 <= sx < w and 0 <= sy < h:
                row[x] = 1 if ink[sy][sx] else 0
    return out


# ---------------------------------------------------------------------------
# Noise removal
# ---------------------------------------------------------------------------

def despeckle_ink(ink: Sequence[Sequence[int]]) -> Tuple[List[List[int]], int]:
    """Remove isolated ink pixels and fill single-pixel holes.

    A pixel with at most one ink neighbour is an isolated speck (or a stroke
    end one pixel long); a background pixel with at least seven ink
    neighbours is a one-pixel hole inside a stroke.
    """
    h = len(ink)
    w = len(ink[0]) if h else 0
    if h < 3 or w < 3:
        return [list(row) for row in ink], 0
    out = [list(row) for row in ink]
    removed = 0
    for y in range(h):
        y0 = y - 1 if y > 0 else 0
        y1 = y + 1 if y + 1 < h else h - 1
        for x in range(w):
            x0 = x - 1 if x > 0 else 0
            x1 = x + 1 if x + 1 < w else w - 1
            neighbours = 0
            for yy in range(y0, y1 + 1):
                row = ink[yy]
                for xx in range(x0, x1 + 1):
                    if xx != x or yy != y:
                        neighbours += row[xx]
            if ink[y][x]:
                if neighbours <= 1:
                    out[y][x] = 0
                    removed += 1
            elif neighbours >= 7:
                out[y][x] = 1
    return out, removed


def majority_ink(ink: Sequence[Sequence[int]]) -> List[List[int]]:
    """3x3 majority filter for strokes at least two pixels wide."""
    h = len(ink)
    w = len(ink[0]) if h else 0
    out: List[List[int]] = [[0] * w for _ in range(h)]
    for y in range(h):
        y0 = y - 1 if y > 0 else 0
        y1 = y + 1 if y + 1 < h else h - 1
        for x in range(w):
            x0 = x - 1 if x > 0 else 0
            x1 = x + 1 if x + 1 < w else w - 1
            count = 0
            for yy in range(y0, y1 + 1):
                row = ink[yy]
                for xx in range(x0, x1 + 1):
                    count += row[xx]
            out[y][x] = 1 if count >= 5 else 0
    return out


def _quarter_run_lengths(ink: Sequence[Sequence[int]]) -> Tuple[int, int]:
    """Lower-quartile horizontal/vertical ink run lengths (stroke-width proxy)."""
    h = len(ink)
    w = len(ink[0]) if h else 0
    horizontal: List[int] = []
    for row in ink:
        run = 0
        for v in row:
            if v:
                run += 1
            elif run:
                horizontal.append(run)
                run = 0
        if run:
            horizontal.append(run)
    vertical: List[int] = []
    for x in range(w):
        run = 0
        for y in range(h):
            if ink[y][x]:
                run += 1
            elif run:
                vertical.append(run)
                run = 0
        if run:
            vertical.append(run)

    def quartile(values: List[int]) -> int:
        if not values:
            return 0
        values.sort()
        return values[len(values) // 4]

    return quartile(horizontal), quartile(vertical)


# ---------------------------------------------------------------------------
# Component filtering and text-line bands
# ---------------------------------------------------------------------------

def _box_gap(a: Tuple[float, float, float, float],
             b: Tuple[float, float, float, float]) -> float:
    dx = max(a[0] - b[2], b[0] - a[2], 0.0)
    dy = max(a[1] - b[3], b[1] - a[3], 0.0)
    return max(dx, dy)


def _reference_sizes(comps: Sequence[Component]) -> Tuple[float, float]:
    """Robust glyph area and height, ignoring a crowd of tiny noise specks."""
    max_area = max(c.area for c in comps)
    strong = [c for c in comps if c.area >= max(4, int(0.15 * max_area))]
    if not strong:
        strong = list(comps)
    return float(_median([c.area for c in strong])), float(
        _median([c.height for c in strong])) or 1.0


def _is_glyph_sized(c: Component, ref_area: float, ref_h: float) -> bool:
    min_area = max(2, int(0.02 * ref_area))
    if c.area < min_area:
        return False
    return max(c.width, c.height) >= 0.22 * ref_h or c.area >= 0.25 * ref_area


def count_specks(comps: Sequence[Component]) -> Tuple[int, int]:
    """Count isolated tiny components versus glyph-sized components."""
    if not comps:
        return 0, 0
    ref_area, ref_h = _reference_sizes(comps)
    big = [c for c in comps if _is_glyph_sized(c, ref_area, ref_h)]
    big_boxes = [(c.x0, c.y0, c.x1, c.y1) for c in big]
    big_ids = {id(c) for c in big}
    specks = 0
    for c in comps:
        if id(c) in big_ids:
            continue
        box = (c.x0, c.y0, c.x1, c.y1)
        if max(c.width, c.height) < 0.35 * ref_h and not any(
                _box_gap(box, bb) <= 0.45 * ref_h for bb in big_boxes):
            specks += 1
    return specks, len(big)


def filter_components(comps: Sequence[Component]) -> List[Component]:
    """Drop noise specks while keeping punctuation dots near their glyph.

    A small component is kept when it sits close to a glyph-sized component
    (decimal points between digits, the dot of an ``i``), and discarded when
    it is isolated.  The reference size comes from the largest components so
    a noisy photograph cannot drag the threshold down to the noise floor.
    """
    if not comps:
        return []
    ref_area, ref_h = _reference_sizes(comps)
    big: List[Component] = []
    small: List[Component] = []
    for c in comps:
        if _is_glyph_sized(c, ref_area, ref_h):
            big.append(c)
        else:
            small.append(c)
    big_boxes = [(c.x0, c.y0, c.x1, c.y1) for c in big]
    kept = list(big)
    for c in small:
        if c.area < 2:
            continue
        box = (c.x0, c.y0, c.x1, c.y1)
        if max(c.width, c.height) < 0.35 * ref_h and any(
                _box_gap(box, bb) <= 0.45 * ref_h for bb in big_boxes):
            kept.append(c)
    kept.sort(key=lambda c: (c.x0, c.y0))
    return kept


def group_line_bands(comps: Sequence[Component]) -> List[List[Component]]:
    """Split components into horizontal text lines.

    Vertically stacked pieces of one glyph or one fraction merge into a
    single band: ordinary glyphs join when their vertical gap is under
    ``0.28`` of the median glyph height, and wide thin fraction bars join the
    bands above and below them.  A page with two or more separate equations
    therefore yields one band per equation.
    """
    if not comps:
        return []
    items = [BoxItem(c.x0, c.y0, c.x1, c.y1, payload=c, source="image")
             for c in comps]
    scale = estimate_scale(items)
    bars: List[Component] = []
    non_bars: List[Component] = []
    for c in comps:
        if c.width >= 1.9 * scale and c.height <= 0.45 * c.width:
            bars.append(c)
        else:
            non_bars.append(c)
    if not non_bars:
        return [list(comps)]
    ref_h = _median([c.height for c in non_bars]) or 1.0
    gap_tol = 0.28 * ref_h
    bands: List[dict] = []
    for c in sorted(non_bars, key=lambda c: (c.y0, c.x0)):
        joined = None
        for band in bands:
            if c.y0 <= band["y1"] + gap_tol and c.y1 >= band["y0"] - gap_tol:
                joined = band
                break
        if joined is None:
            bands.append({"comps": [c], "y0": c.y0, "y1": c.y1,
                          "x0": c.x0, "x1": c.x1})
        else:
            joined["comps"].append(c)
            joined["y0"] = min(joined["y0"], c.y0)
            joined["y1"] = max(joined["y1"], c.y1)
            joined["x0"] = min(joined["x0"], c.x0)
            joined["x1"] = max(joined["x1"], c.x1)
    for bar in bars:
        def vertical_gap(band: dict) -> float:
            if bar.y1 < band["y0"]:
                return band["y0"] - bar.y1
            if bar.y0 > band["y1"]:
                return bar.y0 - band["y1"]
            return 0.0

        def horizontal_overlap(band: dict) -> float:
            return min(bar.x1, band["x1"]) - max(bar.x0, band["x0"])

        touching = [b for b in bands
                    if vertical_gap(b) <= 0.75 * ref_h and horizontal_overlap(b) > 0]
        if len(touching) >= 2:
            merged = {"comps": [bar], "y0": bar.y0, "y1": bar.y1,
                      "x0": bar.x0, "x1": bar.x1}
            for band in touching:
                merged["comps"].extend(band["comps"])
                merged["y0"] = min(merged["y0"], band["y0"])
                merged["y1"] = max(merged["y1"], band["y1"])
                merged["x0"] = min(merged["x0"], band["x0"])
                merged["x1"] = max(merged["x1"], band["x1"])
                bands.remove(band)
            bands.append(merged)
        elif len(touching) == 1:
            band = touching[0]
            band["comps"].append(bar)
            band["y0"] = min(band["y0"], bar.y0)
            band["y1"] = max(band["y1"], bar.y1)
            band["x0"] = min(band["x0"], bar.x0)
            band["x1"] = max(band["x1"], bar.x1)
        else:
            bands.append({"comps": [bar], "y0": bar.y0, "y1": bar.y1,
                          "x0": bar.x0, "x1": bar.x1})
    bands.sort(key=lambda b: (b["y0"], b["x0"]))
    return [b["comps"] for b in bands]


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def preprocess_bitmap(bitmap: Bitmap, *, correct_illumination: bool = True,
                      deskew: bool = True, denoise: bool = True,
                      upscale: bool = True) -> Tuple[Bitmap, PreprocessReport]:
    """Apply the preprocessing chain to a decoded bitmap.

    Returns the processed bitmap (with the same width/height contract as the
    input unless the image was upscaled or a small rotation grew the canvas)
    and a :class:`PreprocessReport` describing which corrections were needed.
    """
    report = PreprocessReport()
    ink = bitmap.ink
    gray = bitmap.gray
    h = len(ink)
    w = len(ink[0]) if h else 0
    if h == 0 or w == 0:
        return bitmap, report

    # 1. Very small images: enlarge so stroke widths and gaps are measurable.
    factor = _upscale_factor(w, h) if upscale else 1
    if factor > 1:
        ink = _upscale_rows(ink, factor)
        if gray is not None:
            gray = _upscale_rows(gray, factor)
        h *= factor
        w *= factor
        report.scale_factor = factor
        report.note(f"upscaled small image by {factor}x")

    # 2. Uneven lighting: compare the local-background threshold with the
    #    global one so clean images do not receive a misleading warning.
    if gray is not None and correct_illumination:
        adaptive = binarize_adaptive(gray)
        changed = 0
        for y in range(h):
            arow = adaptive[y]
            brow = ink[y]
            for x in range(w):
                if arow[x] != brow[x]:
                    changed += 1
        ink = adaptive
        total_ink = sum(sum(row) for row in ink)
        if changed > max(4, int(0.01 * max(1, total_ink))):
            report.note("corrected uneven lighting")

    # 3. Skew: rotate luminance (bilinear) or the binary mask back to level.
    if deskew:
        angle = estimate_skew(ink)
        if angle:
            if gray is not None:
                gray = rotate_gray(gray, -angle)
                ink = binarize_adaptive(gray)
            else:
                ink = rotate_ink(ink, -angle)
            h = len(ink)
            w = len(ink[0]) if h else 0
            report.skew_degrees = angle
            report.note(f"deskewed image by {abs(angle):.1f} degrees")

    # 4. Impulse noise: only when isolated specks dominate the components.
    if denoise:
        comps = connected_components(Bitmap(w, h, ink), min_area=1)
        specks, big = count_specks(comps)
        report.specks_found = specks
        if specks >= 3 and specks >= 0.15 * max(1, big):
            ink, removed = despeckle_ink(ink)
            horizontal, vertical = _quarter_run_lengths(ink)
            if min(horizontal, vertical) >= 2:
                ink = majority_ink(ink)
            if removed:
                report.note(f"removed {removed} isolated noise pixel(s)")
            else:
                report.note("reduced image noise")

    return Bitmap(w, h, ink, gray), report
