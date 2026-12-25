"""Viewport fitting, nice tick generation, and pixel layout geometry."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Sequence

from .sampling import SampledCurve

DEFAULT_X_RANGE = (-10.0, 10.0)
DEFAULT_Y_RANGE = (-10.0, 10.0)


@dataclass(frozen=True)
class Viewport:
    xmin: float
    xmax: float
    ymin: float
    ymax: float

    def __post_init__(self) -> None:
        vals = (self.xmin, self.xmax, self.ymin, self.ymax)
        if not all(math.isfinite(v) for v in vals):
            raise ValueError("viewport bounds must be finite")
        if self.xmax <= self.xmin or self.ymax <= self.ymin:
            raise ValueError("viewport must have positive width and height")

    @property
    def xspan(self) -> float:
        return self.xmax - self.xmin

    @property
    def yspan(self) -> float:
        return self.ymax - self.ymin

    def to_dict(self) -> dict:
        return {
            "xmin": self.xmin, "xmax": self.xmax,
            "ymin": self.ymin, "ymax": self.ymax,
        }


@dataclass(frozen=True)
class Layout:
    """Pixel geometry of the plot area inside an image of width x height."""

    width: int
    height: int
    left: float
    right: float
    top: float
    bottom: float
    viewport: Viewport

    @property
    def plot_width(self) -> float:
        return self.width - self.left - self.right

    @property
    def plot_height(self) -> float:
        return self.height - self.top - self.bottom

    @property
    def pixel_aspect(self) -> float:
        return self.plot_width / self.plot_height

    def to_px(self, x: float, y: float) -> tuple[float, float]:
        vp = self.viewport
        px = self.left + (x - vp.xmin) / vp.xspan * self.plot_width
        py = self.top + (vp.ymax - y) / vp.yspan * self.plot_height
        return px, py

    def to_world(self, px: float, py: float) -> tuple[float, float]:
        vp = self.viewport
        x = vp.xmin + (px - self.left) / self.plot_width * vp.xspan
        y = vp.ymax - (py - self.top) / self.plot_height * vp.yspan
        return x, y


def make_layout(width: int, height: int, viewport: Viewport, *, title: bool = False,
                x_label: bool = False, y_label: bool = False) -> Layout:
    left = 64.0
    right = 28.0
    top = 48.0 if title else 28.0
    bottom = 50.0 if x_label else 44.0
    # Keep a usable plot area even for very small images.
    if width < 200:
        left, right = 34.0, 12.0
    if height < 160:
        top, bottom = 16.0, 28.0
    return Layout(
        width=width,
        height=height,
        left=left,
        right=right,
        top=top,
        bottom=bottom,
        viewport=viewport,
    )


# --------------------------------------------------------------------------
# Nice ticks
# --------------------------------------------------------------------------
def nice_step(span: float, target: int = 8) -> float:
    """Return a 1/2/5 * 10^k step that yields roughly *target* intervals."""
    if not math.isfinite(span) or span <= 0:
        return 1.0
    target = max(2, int(target))
    raw = span / target
    mag = 10.0 ** math.floor(math.log10(raw))
    norm = raw / mag
    if norm <= 1.0:
        step = 1.0
    elif norm <= 2.0:
        step = 2.0
    elif norm <= 5.0:
        step = 5.0
    else:
        step = 10.0
    return step * mag


def nice_ticks(vmin: float, vmax: float, target: int = 8) -> tuple[list[float], float]:
    """Return major tick positions within [vmin, vmax] and the step used."""
    if not (math.isfinite(vmin) and math.isfinite(vmax)) or vmax <= vmin:
        return [], 1.0
    step = nice_step(vmax - vmin, target)
    eps = step * 1e-9
    start = math.ceil((vmin - eps) / step)
    end = math.floor((vmax + eps) / step)
    if end - start > 200:  # safety against pathological floating-point ranges
        return [], step
    ticks: list[float] = []
    for k in range(start, end + 1):
        v = k * step
        if abs(v) < step * 1e-9:
            v = 0.0
        # Clamp tiny floating-point overshoot.
        if vmin - eps <= v <= vmax + eps:
            ticks.append(0.0 if v == 0 else v)
    return ticks, step


def format_tick(value: float, step: float) -> str:
    """Format a tick value compactly, avoiding '-0' and noisy decimals."""
    if value == 0:
        return "0"
    av = abs(value)
    if av >= 1e5 or av < 1e-3:
        # Scientific notation with minimal exponent, e.g. 1e-04, 2.5e+06.
        s = f"{value:.3g}"
        s = s.replace("e+0", "e+").replace("e-0", "e-")
        return s
    if step > 0 and math.isfinite(step):
        decimals = 0
        for d in range(0, 11):
            if abs(round(step, d) - step) <= abs(step) * 1e-9 + 1e-15:
                decimals = d
                break
        else:
            decimals = 10
        s = f"{value:.{decimals}f}"
        if "." in s:
            s = s.rstrip("0").rstrip(".")
        if s in ("-0", ""):
            return "0"
        return s
    return f"{value:g}"


def minor_ticks(vmin: float, vmax: float, step: float, subdivisions: int = 5) -> list[float]:
    """Positions of minor ticks between major ticks (excluding majors)."""
    if step <= 0 or not math.isfinite(step):
        return []
    sub = step / subdivisions
    if sub <= 0:
        return []
    eps = step * 1e-9
    start = math.ceil((vmin - eps) / sub)
    end = math.floor((vmax + eps) / sub)
    if end - start > 2000:
        return []
    out: list[float] = []
    for k in range(start, end + 1):
        if k % subdivisions == 0:
            continue
        v = k * sub
        if vmin <= v <= vmax:
            out.append(v)
    return out


# --------------------------------------------------------------------------
# Auto viewport
# --------------------------------------------------------------------------
def _quantile(sorted_vals: Sequence[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = q * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def robust_range(values: Iterable[float]) -> tuple[float, float] | None:
    """Robust (lo, hi) range: clips blow-up outliers that would flatten a plot."""
    vals = sorted(v for v in values if math.isfinite(v))
    if not vals:
        return None
    if len(vals) < 20:
        return vals[0], vals[-1]
    lo_q = _quantile(vals, 0.02)
    hi_q = _quantile(vals, 0.98)
    full_lo, full_hi = vals[0], vals[-1]
    robust_span = hi_q - lo_q
    full_span = full_hi - full_lo
    if full_span <= 0:
        return full_lo, full_hi
    # If the tails are extreme compared to the bulk, trust the quantiles.
    if robust_span <= 0:
        return full_lo, full_hi
    if full_span > 6.0 * robust_span:
        return lo_q, hi_q
    return full_lo, full_hi


def pad_range(lo: float, hi: float, frac: float = 0.08, *, include_zero: bool = True) -> tuple[float, float]:
    if not (math.isfinite(lo) and math.isfinite(hi)):
        return DEFAULT_Y_RANGE
    if hi < lo:
        lo, hi = hi, lo
    raw_lo, raw_hi = lo, hi
    span = hi - lo
    if span <= 0:
        delta = max(1.0, abs(lo) * 0.2 if lo != 0 else 1.0)
        raw_lo, raw_hi = lo - delta, hi + delta
        span = raw_hi - raw_lo
    pad = span * frac
    lo -= pad
    hi += pad
    span = hi - lo
    if include_zero:
        # If the *data* lies entirely on one side but comes close to zero,
        # snap the near edge to zero instead of padding past it.  Never clip
        # a range that genuinely crosses zero (that would cut off the curve,
        # e.g. x^2 - 4 whose minimum is -4 and would lose its roots).
        raw_span = raw_hi - raw_lo
        if raw_lo > 0 and raw_lo < 0.15 * raw_span:
            lo = 0.0
        elif raw_hi < 0 and -raw_hi < 0.15 * raw_span:
            hi = 0.0
    if hi <= lo:
        hi = lo + 1.0
    # Guard against overflow for astronomically large function values: scale
    # both bounds down so pixel transforms stay finite and meaningful.
    if (not math.isfinite(span)) or max(abs(lo), abs(hi)) > 1e150:
        m = max(abs(lo), abs(hi))
        if not math.isfinite(m) or m == 0:
            return -10.0, 10.0
        scale = 1e150 / m
        lo, hi = lo * scale, hi * scale
        if hi <= lo:
            return -10.0, 10.0
    return lo, hi


def _expand_to_aspect(xmin: float, xmax: float, ymin: float, ymax: float,
                      pixel_aspect: float) -> tuple[float, float, float, float]:
    """Expand the smaller axis so one data unit has equal length in x and y."""
    if pixel_aspect <= 0 or not math.isfinite(pixel_aspect):
        return xmin, xmax, ymin, ymax
    xspan = xmax - xmin
    yspan = ymax - ymin
    if xspan <= 0 or yspan <= 0:
        return xmin, xmax, ymin, ymax
    target_ratio = pixel_aspect  # xspan/yspan should equal plot pixel aspect
    current = xspan / yspan
    cx = 0.5 * (xmin + xmax)
    cy = 0.5 * (ymin + ymax)
    if current < target_ratio:
        xspan = yspan * target_ratio
        xmin, xmax = cx - 0.5 * xspan, cx + 0.5 * xspan
    elif current > target_ratio:
        yspan = xspan / target_ratio
        ymin, ymax = cy - 0.5 * yspan, cy + 0.5 * yspan
    return xmin, xmax, ymin, ymax


def auto_viewport(
    curves: Sequence[SampledCurve],
    *,
    x_range: tuple[float, float] | None = None,
    y_range: tuple[float, float] | None = None,
    pixel_aspect: float = 640.0 / 480.0,
    equal_aspect: bool | None = None,
) -> Viewport:
    """Choose a viewport from sampled curves and optional explicit ranges."""
    kinds = {c.kind for c in curves}
    if equal_aspect is None:
        equal_aspect = bool(kinds & {"implicit", "parametric", "polar"})

    # X range.
    if x_range is not None:
        xmin, xmax = float(x_range[0]), float(x_range[1])
    elif "implicit" in kinds:
        xmin, xmax = DEFAULT_X_RANGE
    elif kinds & {"parametric", "polar"}:
        xs = [p[0] for c in curves for seg in c.segments for p in seg]
        if xs:
            xmin, xmax = pad_range(min(xs), max(xs), 0.08, include_zero=False)
        else:
            xmin, xmax = DEFAULT_X_RANGE
    else:
        xmin, xmax = DEFAULT_X_RANGE
    if xmax <= xmin:
        raise ValueError("xmax must be greater than xmin")

    # Y range.
    if y_range is not None:
        ymin, ymax = float(y_range[0]), float(y_range[1])
    elif "explicit" in kinds and "implicit" not in kinds and "parametric" not in kinds and "polar" not in kinds:
        ys = [p[1] for c in curves for seg in c.segments for p in seg]
        rr = robust_range(ys)
        if rr is None:
            ymin, ymax = DEFAULT_Y_RANGE
        else:
            ymin, ymax = pad_range(rr[0], rr[1], 0.08)
    elif "implicit" in kinds:
        # Fit the contour bounding box when there is one; otherwise default.
        xs_all: list[float] = []
        ys_all: list[float] = []
        for c in curves:
            for seg in c.segments:
                for x, y in seg:
                    xs_all.append(x)
                    ys_all.append(y)
        if xs_all:
            # For implicit, keep x range from data only when x_range was not
            # explicitly supplied; the caller's x_range should be respected.
            if x_range is None:
                xmin, xmax = pad_range(min(xs_all), max(xs_all), 0.12, include_zero=False)
            ymin, ymax = pad_range(min(ys_all), max(ys_all), 0.12, include_zero=False)
        else:
            ymin, ymax = DEFAULT_Y_RANGE
    else:  # mixed parametric/polar
        ys = [p[1] for c in curves for seg in c.segments for p in seg]
        xs = [p[0] for c in curves for seg in c.segments for p in seg]
        if ys:
            if x_range is None and xs:
                xmin, xmax = pad_range(min(xs), max(xs), 0.08, include_zero=False)
            ymin, ymax = pad_range(min(ys), max(ys), 0.08, include_zero=False)
        else:
            ymin, ymax = DEFAULT_Y_RANGE

    if not (math.isfinite(xmin) and math.isfinite(xmax) and math.isfinite(ymin) and math.isfinite(ymax)):
        xmin, xmax, ymin, ymax = DEFAULT_X_RANGE + DEFAULT_Y_RANGE
    if xmax <= xmin:
        xmin, xmax = DEFAULT_X_RANGE
    if ymax <= ymin:
        ymin, ymax = DEFAULT_Y_RANGE

    if equal_aspect:
        xmin, xmax, ymin, ymax = _expand_to_aspect(xmin, xmax, ymin, ymax, pixel_aspect)
    return Viewport(xmin, xmax, ymin, ymax)
