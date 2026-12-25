"""Adaptive curve sampling with discontinuity and domain-gap detection.

Explicit functions ``y = f(x)`` are sampled by recursive interval subdivision:
an interval is refined while the midpoint deviates from the chord by more than
a relative tolerance.  Intervals that never become smooth before the depth
limit (jumps such as ``floor``, or poles such as ``tan`` near ``pi/2``) are
recorded as breaks so the renderer never draws a spurious vertical connector.
Non-finite values (``sqrt(x)`` for ``x < 0``) split the curve into segments and
localize domain boundaries by bisection.

Parametric curves reuse the same event machinery with chord-deviation error in
2D.  Polar curves are converted to parametric form.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Sequence

Point = tuple[float, float]


@dataclass
class SampledCurve:
    """Result of sampling a single curve."""

    kind: str
    label: str
    segments: list[list[Point]] = field(default_factory=list)
    discontinuities: list[float] = field(default_factory=list)
    domain_gaps: list[tuple[float, float]] = field(default_factory=list)
    closed_loops: int = 0
    eval_count: int = 0
    notes: list[str] = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    def all_points(self) -> list[Point]:
        out: list[Point] = []
        for seg in self.segments:
            out.extend(seg)
        return out

    def point_count(self) -> int:
        return sum(len(seg) for seg in self.segments)

    def bounds(self) -> tuple[float, float, float, float] | None:
        xs: list[float] = []
        ys: list[float] = []
        for seg in self.segments:
            for x, y in seg:
                if math.isfinite(x) and math.isfinite(y):
                    xs.append(x)
                    ys.append(y)
        if not xs:
            return None
        return min(xs), max(xs), min(ys), max(ys)

    def to_summary(self) -> dict:
        b = self.bounds()
        return {
            "kind": self.kind,
            "label": self.label,
            "segments": len(self.segments),
            "points": self.point_count(),
            "closed_loops": self.closed_loops,
            "discontinuities": [round(x, 6) for x in self.discontinuities],
            "domain_gaps": [[round(a, 6), round(b, 6)] for a, b in self.domain_gaps],
            "bounds": None if b is None else [round(v, 6) for v in b],
            "eval_count": self.eval_count,
        }


def _is_finite(v: float) -> bool:
    return isinstance(v, (int, float)) and math.isfinite(v)


# --------------------------------------------------------------------------
# Explicit y = f(x)
# --------------------------------------------------------------------------
def sample_explicit(
    fn: Callable[[float], float],
    xmin: float,
    xmax: float,
    *,
    label: str = "f(x)",
    base_intervals: int = 256,
    max_depth: int = 10,
    tol_rel: float = 1.5e-3,
    tol_abs: float = 1e-9,
    max_evals: int = 80000,
) -> SampledCurve:
    """Adaptively sample ``y = fn(x)`` on ``[xmin, xmax]``.

    Returns a :class:`SampledCurve` whose ``segments`` are continuous finite
    polylines.  ``discontinuities`` holds x-locations of detected breaks and
    ``domain_gaps`` approximates intervals where the function was undefined.
    """
    if not (math.isfinite(xmin) and math.isfinite(xmax)):
        raise ValueError("x range must be finite")
    if xmax <= xmin:
        raise ValueError("xmax must be greater than xmin")
    base_intervals = max(8, min(int(base_intervals), 4096))
    max_depth = max(1, min(int(max_depth), 16))

    events: list[tuple[str, float, float]] = []
    evals = 0
    budget = [max(1000, int(max_evals))]
    undefined_probes: list[float] = []

    def safe_eval(x: float) -> float:
        nonlocal evals
        evals += 1
        budget[0] -= 1
        try:
            v = float(fn(x))
        except (ValueError, OverflowError, ZeroDivisionError):
            v = math.nan
        if not math.isfinite(v):
            undefined_probes.append(x)
        return v

    def emit_point(x: float, y: float) -> None:
        if events and events[-1][0] == "p" and events[-1][1] == x:
            events[-1] = ("p", x, y)
        else:
            events.append(("p", x, y))

    def emit_break(x: float) -> None:
        events.append(("b", x, math.nan))

    def rec(x0: float, y0: float, x1: float, y1: float, depth: int) -> None:
        f0 = _is_finite(y0)
        f1 = _is_finite(y1)
        if budget[0] <= 0 or depth <= 0:
            if f0 and f1:
                emit_point(x1, y1)
            elif f1:
                emit_break(x0)
                emit_point(x1, y1)
            elif f0:
                emit_break(x1)
            return
        xm = 0.5 * (x0 + x1)
        ym = safe_eval(xm)
        fm = _is_finite(ym)
        if not f0 and not fm and not f1:
            # Entire interval appears to be outside the domain; probing its
            # midpoint is enough to localize the boundary in neighbouring
            # intervals without an exponential blow-up.
            return
        if not (f0 and fm and f1):
            rec(x0, y0, xm, ym, depth - 1)
            rec(xm, ym, x1, y1, depth - 1)
            return
        err = abs(ym - 0.5 * (y0 + y1))
        scale = max(1.0, abs(y0), abs(y1), abs(ym))
        tol = tol_abs + tol_rel * scale
        # Heuristic for a pole/blow-up: the midpoint dwarfs both endpoints.
        blow = abs(ym) > 1e3 * max(1.0, abs(y0), abs(y1)) and abs(ym) > 1e3
        if err > tol or blow:
            if depth <= 1:
                # Unresolved at the finest level: treat as a discontinuity.
                # Put the break on the side of the larger jump.
                if abs(ym - y0) >= abs(y1 - ym):
                    emit_break(xm)
                    emit_point(xm, ym)
                    emit_point(x1, y1)
                else:
                    emit_point(xm, ym)
                    emit_break(xm)
                    emit_point(x1, y1)
                return
            rec(x0, y0, xm, ym, depth - 1)
            rec(xm, ym, x1, y1, depth - 1)
            return
        emit_point(xm, ym)
        emit_point(x1, y1)

    # Seed with the left endpoint (or a break if undefined there).
    dx = (xmax - xmin) / base_intervals
    xs = [xmin + i * dx for i in range(base_intervals + 1)]
    ys = [safe_eval(x) for x in xs]
    if _is_finite(ys[0]):
        emit_point(xs[0], ys[0])
    else:
        emit_break(xs[0])
    for i in range(base_intervals):
        if budget[0] <= 0:
            if _is_finite(ys[i + 1]):
                emit_point(xs[i + 1], ys[i + 1])
            continue
        rec(xs[i], ys[i], xs[i + 1], ys[i + 1], max_depth)

    # Build segments from events.
    segments: list[list[Point]] = []
    breaks: list[float] = []
    current: list[Point] = []
    nonfinite_xs: list[float] = []

    for kind, x, y in events:
        if kind == "b":
            breaks.append(x)
            if len(current) >= 2:
                segments.append(current)
            current = []
        else:
            if not _is_finite(y):
                nonfinite_xs.append(x)
                if len(current) >= 2:
                    segments.append(current)
                current = []
                continue
            if current and x <= current[-1][0]:
                # Keep x strictly increasing; nudge if numerically identical.
                if x == current[-1][0]:
                    current[-1] = (x, y)
                    continue
            current.append((x, y))
    if len(current) >= 2:
        segments.append(current)
    elif len(current) == 1 and not segments:
        # Isolated finite point: keep as degenerate segment so it is visible.
        segments.append([current[0], current[0]])

    span = xmax - xmin
    # Drop tiny fragments produced while localizing poles/discontinuities.
    if len(segments) > 1:
        kept = [seg for seg in segments if len(seg) >= 3 and (seg[-1][0] - seg[0][0]) > span * 1e-9]
        if kept:
            segments = kept

    # Merge breaks that belong to the same singularity, and drop breaks that
    # merely mark the ends of the sampling domain.
    breaks = _cluster_sorted(breaks, tol=max(1e-9, span * 1e-3))
    edge_tol = span * 2e-3
    breaks = [0.0 if abs(b) < span * 1e-12 else b for b in breaks]
    breaks = [b for b in breaks if xmin + edge_tol < b < xmax - edge_tol]

    # Approximate domain gaps from non-finite probe locations.
    domain_gaps = _gaps_from_nonfinite(undefined_probes + nonfinite_xs, xmin, xmax)
    # A break at the edge of a domain gap is a domain boundary, not an
    # interior discontinuity (e.g. sqrt(x) starting at 0).
    gap_pad = span * 2e-3
    if domain_gaps:
        breaks = [
            b for b in breaks
            if not any(a - gap_pad <= b <= c + gap_pad for a, c in domain_gaps)
        ]

    return SampledCurve(
        kind="explicit",
        label=label,
        segments=segments,
        discontinuities=breaks,
        domain_gaps=domain_gaps,
        eval_count=evals,
        meta={"base_intervals": base_intervals, "max_depth": max_depth},
    )


def _dedupe_sorted(values: Sequence[float], tol: float) -> list[float]:
    out: list[float] = []
    for v in sorted(values):
        if not out or v - out[-1] > tol:
            out.append(v)
    return out


def _cluster_sorted(values: Sequence[float], tol: float) -> list[float]:
    """Cluster sorted values closer than *tol* and replace each by its median."""
    if not values:
        return []
    vals = sorted(values)
    out: list[float] = []
    cluster = [vals[0]]
    for v in vals[1:]:
        if v - cluster[-1] <= tol:
            cluster.append(v)
        else:
            out.append(cluster[len(cluster) // 2])
            cluster = [v]
    out.append(cluster[len(cluster) // 2])
    return out


def _gaps_from_nonfinite(xs: Sequence[float], xmin: float, xmax: float) -> list[tuple[float, float]]:
    if not xs:
        return []
    xs = sorted(xs)
    # Sizeable clusters of non-finite probes become reported gaps.
    gaps: list[tuple[float, float]] = []
    span = xmax - xmin
    cluster_tol = span * 0.02
    start = prev = xs[0]
    count = 1
    for x in xs[1:]:
        if x - prev <= cluster_tol:
            prev = x
            count += 1
        else:
            if count >= 2 or (prev - start) > 0:
                gaps.append((start, prev))
            start = prev = x
            count = 1
    if count >= 2:
        gaps.append((start, prev))
    # Merge overlapping.
    merged: list[tuple[float, float]] = []
    for g in gaps:
        if merged and g[0] <= merged[-1][1] + span * 1e-6:
            merged[-1] = (merged[-1][0], max(merged[-1][1], g[1]))
        else:
            merged.append(g)
    return merged


# --------------------------------------------------------------------------
# Parametric curves
# --------------------------------------------------------------------------
def sample_parametric(
    fx: Callable[[float], float],
    fy: Callable[[float], float],
    tmin: float,
    tmax: float,
    *,
    label: str = "parametric",
    base_intervals: int = 512,
    max_depth: int = 9,
    tol_rel: float = 1.0e-3,
    max_evals: int = 120000,
    kind: str = "parametric",
) -> SampledCurve:
    """Adaptively sample ``(fx(t), fy(t))`` on ``[tmin, tmax]``."""
    if not (math.isfinite(tmin) and math.isfinite(tmax)):
        raise ValueError("parameter range must be finite")
    if tmax <= tmin:
        raise ValueError("tmax must be greater than tmin")
    base_intervals = max(16, min(int(base_intervals), 4096))
    max_depth = max(1, min(int(max_depth), 14))

    events: list[tuple[str, float, float, float]] = []
    evals = 0
    budget = [max(2000, int(max_evals))]

    def safe_eval(t: float) -> tuple[float, float]:
        nonlocal evals
        evals += 1
        budget[0] -= 1
        try:
            x = float(fx(t))
            y = float(fy(t))
        except (ValueError, OverflowError, ZeroDivisionError):
            return math.nan, math.nan
        return x, y

    def emit_point(t: float, x: float, y: float) -> None:
        if events and events[-1][0] == "p" and events[-1][1] == t:
            events[-1] = ("p", t, x, y)
        else:
            events.append(("p", t, x, y))

    def emit_break(t: float) -> None:
        events.append(("b", t, math.nan, math.nan))

    # Pre-sample base grid to estimate geometric scale.
    dt = (tmax - tmin) / base_intervals
    ts = [tmin + i * dt for i in range(base_intervals + 1)]
    pts = [safe_eval(t) for t in ts]
    finite_pts = [(x, y) for x, y in pts if math.isfinite(x) and math.isfinite(y)]
    if len(finite_pts) >= 2:
        xs = [p[0] for p in finite_pts]
        ys = [p[1] for p in finite_pts]
        diag = math.hypot(max(xs) - min(xs), max(ys) - min(ys))
    else:
        diag = 1.0
    tol = tol_rel * max(diag, 1e-9)

    def chord_dev(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
        vx, vy = bx - ax, by - ay
        wx, wy = px - ax, py - ay
        seg2 = vx * vx + vy * vy
        if seg2 <= 1e-30:
            return math.hypot(wx, wy)
        t = max(0.0, min(1.0, (wx * vx + wy * vy) / seg2))
        return math.hypot(wx - t * vx, wy - t * vy)

    def rec(t0: float, x0: float, y0: float, t1: float, x1: float, y1: float, depth: int) -> None:
        f0 = math.isfinite(x0) and math.isfinite(y0)
        f1 = math.isfinite(x1) and math.isfinite(y1)
        if budget[0] <= 0 or depth <= 0:
            if f0 and f1:
                emit_point(t1, x1, y1)
            elif f1:
                emit_break(t0)
                emit_point(t1, x1, y1)
            elif f0:
                emit_break(t1)
            return
        tm = 0.5 * (t0 + t1)
        tm = 0.5 * (t0 + t1) if False else 0.5 * (t0 + t1)
        xm, ym = safe_eval(tm)
        fm = math.isfinite(xm) and math.isfinite(ym)
        if not f0 and not fm and not f1:
            return
        if not (f0 and fm and f1):
            rec(t0, x0, y0, tm, xm, ym, depth - 1)
            rec(tm, xm, ym, t1, x1, y1, depth - 1)
            return
        dev = chord_dev(xm, ym, x0, y0, x1, y1)
        # Also refine when the chord is huge relative to the feature (captures
        # large loops/arcs that are locally straight but under-sampled).
        chord = math.hypot(x1 - x0, y1 - y0)
        if dev > tol or (chord > 0.35 * max(diag, 1e-9) and depth > 1):
            if depth <= 1:
                emit_point(tm, xm, ym)
                emit_point(t1, x1, y1)
                return
            rec(t0, x0, y0, tm, xm, ym, depth - 1)
            rec(tm, xm, ym, t1, x1, y1, depth - 1)
            return
        emit_point(tm, xm, ym)
        emit_point(t1, x1, y1)

    x0, y0 = pts[0]
    if math.isfinite(x0) and math.isfinite(y0):
        emit_point(ts[0], x0, y0)
    else:
        emit_break(ts[0])
    for i in range(base_intervals):
        if budget[0] <= 0:
            x1, y1 = pts[i + 1]
            if math.isfinite(x1) and math.isfinite(y1):
                emit_point(ts[i + 1], x1, y1)
            continue
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        rec(ts[i], x0, y0, ts[i + 1], x1, y1, max_depth)

    segments: list[list[Point]] = []
    breaks: list[float] = []
    current: list[Point] = []
    for kind_e, t, x, y in events:
        if kind_e == "b":
            breaks.append(t)
            if len(current) >= 2:
                segments.append(current)
            current = []
        else:
            if not (math.isfinite(x) and math.isfinite(y)):
                if len(current) >= 2:
                    segments.append(current)
                current = []
                continue
            current.append((x, y))
    if len(current) >= 2:
        segments.append(current)
    elif len(current) == 1 and not segments:
        segments.append([current[0], current[0]])
    if len(segments) > 1:
        kept = [seg for seg in segments if len(seg) >= 3]
        if kept:
            segments = kept

    closed = 0
    for seg in segments:
        if len(seg) >= 4:
            x0, y0 = seg[0]
            x1, y1 = seg[-1]
            if math.hypot(x1 - x0, y1 - y0) <= max(1e-7, diag * 1e-6):
                closed += 1
    return SampledCurve(
        kind=kind,
        label=label,
        segments=segments,
        discontinuities=_cluster_sorted(breaks, max(1e-9, (tmax - tmin) * 1e-3)),
        domain_gaps=[],
        closed_loops=closed,
        eval_count=evals,
        meta={"base_intervals": base_intervals, "max_depth": max_depth},
    )


def sample_polar(
    r_fn: Callable[[float], float],
    theta_min: float,
    theta_max: float,
    *,
    label: str = "r(theta)",
    base_intervals: int = 512,
    max_depth: int = 9,
    tol_rel: float = 1.0e-3,
    max_evals: int = 120000,
) -> SampledCurve:
    """Sample ``r = r(theta)`` in polar coordinates (signed r is honoured)."""

    def fx(theta: float) -> float:
        return r_fn(theta) * math.cos(theta)

    def fy(theta: float) -> float:
        return r_fn(theta) * math.sin(theta)

    out = sample_parametric(
        fx,
        fy,
        theta_min,
        theta_max,
        label=label,
        base_intervals=base_intervals,
        max_depth=max_depth,
        tol_rel=tol_rel,
        max_evals=max_evals,
        kind="polar",
    )
    return out


# --------------------------------------------------------------------------
# Polyline utilities
# --------------------------------------------------------------------------
def polyline_length(points: Sequence[Point]) -> float:
    total = 0.0
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        total += math.hypot(x1 - x0, y1 - y0)
    return total


def simplify_polyline(points: Sequence[Point], tolerance: float) -> list[Point]:
    """Ramer-Douglas-Peucker simplification in world coordinates.

    Iterative implementation (no recursion limit issues on huge inputs).
    """
    n = len(points)
    if n <= 2 or tolerance <= 0:
        return list(points)
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack: list[tuple[int, int]] = [(0, n - 1)]
    while stack:
        start, end = stack.pop()
        if end <= start + 1:
            continue
        ax, ay = points[start]
        bx, by = points[end]
        vx, vy = bx - ax, by - ay
        seg2 = vx * vx + vy * vy
        max_d = -1.0
        max_i = -1
        for i in range(start + 1, end):
            px, py = points[i]
            wx, wy = px - ax, py - ay
            if seg2 <= 1e-30:
                d = math.hypot(wx, wy)
            else:
                t = (wx * vx + wy * vy) / seg2
                if t < 0.0:
                    t = 0.0
                elif t > 1.0:
                    t = 1.0
                d = math.hypot(wx - t * vx, wy - t * vy)
            if d > max_d:
                max_d = d
                max_i = i
        if max_d > tolerance and max_i != -1:
            keep[max_i] = True
            stack.append((start, max_i))
            stack.append((max_i, end))
    return [p for p, k in zip(points, keep) if k]
