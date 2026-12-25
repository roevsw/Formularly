"""Implicit curve extraction via marching squares with polyline linking.

The field ``F(x, y)`` is evaluated on a regular grid; zero-level cells emit
line segments whose endpoints lie on grid edges.  Endpoints are keyed by grid
edge so shared endpoints can be linked exactly into polylines/closed loops.

Saddle cells (cases 5 and 10) are disambiguated by the sign of the cell-centre
average of the four corner values.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable

from .sampling import Point, SampledCurve


@dataclass
class ImplicitResult:
    segments: list[list[Point]] = field(default_factory=list)
    closed_loops: int = 0
    eval_count: int = 0
    grid: tuple[int, int] = (0, 0)
    cells_crossed: int = 0

    def bounds(self) -> tuple[float, float, float, float] | None:
        xs = [p[0] for seg in self.segments for p in seg]
        ys = [p[1] for seg in self.segments for p in seg]
        if not xs:
            return None
        return min(xs), max(xs), min(ys), max(ys)


def _interp(va: float, vb: float) -> float:
    den = va - vb
    if den == 0.0 or not math.isfinite(den):
        return 0.5
    t = va / den
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    return t


def sample_implicit(
    fn: Callable[[float, float], float],
    xmin: float,
    xmax: float,
    ymin: float,
    ymax: float,
    *,
    nx: int = 161,
    ny: int | None = None,
    max_evals: int = 400000,
) -> ImplicitResult:
    """Extract the zero contour of ``fn(x, y)`` in the given rectangle."""
    if not all(math.isfinite(v) for v in (xmin, xmax, ymin, ymax)):
        raise ValueError("implicit domain bounds must be finite")
    if xmax <= xmin or ymax <= ymin:
        raise ValueError("implicit domain is empty")
    nx = max(16, min(int(nx), 601))
    if ny is None:
        aspect = (ymax - ymin) / (xmax - xmin)
        ny = int(round(nx * aspect))
    ny = max(16, min(int(ny), 601))

    dx = (xmax - xmin) / nx
    dy = (ymax - ymin) / ny
    xs = [xmin + i * dx for i in range(nx + 1)]
    ys = [ymin + j * dy for j in range(ny + 1)]

    evals = 0
    vals: list[list[float]] = []
    for j in range(ny + 1):
        y = ys[j]
        row: list[float] = []
        for i in range(nx + 1):
            evals += 1
            if evals > max_evals:
                raise ValueError("implicit curve evaluation budget exceeded")
            try:
                row.append(float(fn(xs[i], y)))
            except (ValueError, OverflowError, ZeroDivisionError):
                row.append(math.nan)
        vals.append(row)

    # Segment representation: (key_a, key_b, point_a, point_b)
    # Edge keys: ('h', i, j) horizontal edge from (i,j) to (i+1,j)
    #            ('v', i, j) vertical edge from (i,j) to (i,j+1)
    segments: list[tuple[tuple, tuple, Point, Point]] = []
    cells_crossed = 0

    def edge_point(edge: tuple, i: int, j: int) -> Point:
        kind = edge[0]
        if kind == "h":
            # bottom edge (i,j)-(i+1,j) or top edge (i,j)-(i+1,j)
            jj = edge[2]
            v0 = vals[jj][i]
            v1 = vals[jj][i + 1]
            t = _interp(v0, v1)
            return (xs[i] + t * dx, ys[jj])
        else:
            ii = edge[1]
            v0 = vals[j][ii]
            v1 = vals[j + 1][ii]
            t = _interp(v0, v1)
            return (xs[ii], ys[j] + t * dy)

    for j in range(ny):
        vrow0 = vals[j]
        vrow1 = vals[j + 1]
        for i in range(nx):
            v0 = vrow0[i]      # bottom-left
            v1 = vrow0[i + 1]  # bottom-right
            v2 = vrow1[i + 1]  # top-right
            v3 = vrow1[i]      # top-left
            if not (math.isfinite(v0) and math.isfinite(v1) and math.isfinite(v2) and math.isfinite(v3)):
                continue
            mask = (1 if v0 > 0 else 0) | (2 if v1 > 0 else 0) | (4 if v2 > 0 else 0) | (8 if v3 > 0 else 0)
            if mask == 0 or mask == 15:
                continue
            e0 = ("h", i, j)
            e1 = ("v", i + 1, j)
            e2 = ("h", i, j + 1)
            e3 = ("v", i, j)
            pairs: list[tuple[tuple, tuple]] = []
            if mask == 1 or mask == 14:
                pairs = [(e3, e0)]
            elif mask == 2 or mask == 13:
                pairs = [(e0, e1)]
            elif mask == 3 or mask == 12:
                pairs = [(e3, e1)]
            elif mask == 4 or mask == 11:
                pairs = [(e1, e2)]
            elif mask == 6 or mask == 9:
                pairs = [(e0, e2)]
            elif mask == 7 or mask == 8:
                pairs = [(e2, e3)]
            elif mask == 5:
                center_pos = (v0 + v1 + v2 + v3) > 0
                if center_pos:
                    pairs = [(e0, e1), (e2, e3)]
                else:
                    pairs = [(e3, e0), (e1, e2)]
            elif mask == 10:
                center_pos = (v0 + v1 + v2 + v3) > 0
                if center_pos:
                    pairs = [(e3, e0), (e1, e2)]
                else:
                    pairs = [(e0, e1), (e2, e3)]
            for ka, kb in pairs:
                pa = edge_point(ka, i, j)
                pb = edge_point(kb, i, j)
                if ka == kb:
                    continue
                if math.hypot(pb[0] - pa[0], pb[1] - pa[1]) <= 1e-14 * max(dx, dy, 1.0):
                    continue
                segments.append((ka, kb, pa, pb))
                cells_crossed += 1

    polylines, closed = _link_segments(segments)
    return ImplicitResult(
        segments=polylines,
        closed_loops=closed,
        eval_count=evals,
        grid=(nx, ny),
        cells_crossed=cells_crossed,
    )


def _link_segments(
    segments: list[tuple[tuple, tuple, Point, Point]]
) -> tuple[list[list[Point]], int]:
    """Link edge-keyed segments into maximal polylines; count closed loops."""
    n = len(segments)
    if n == 0:
        return [], 0
    point_of: dict[tuple, Point] = {}
    adj: dict[tuple, list[int]] = {}
    for idx, (ka, kb, pa, pb) in enumerate(segments):
        point_of.setdefault(ka, pa)
        point_of.setdefault(kb, pb)
        adj.setdefault(ka, []).append(idx)
        adj.setdefault(kb, []).append(idx)
    used = [False] * n
    polylines: list[list[Point]] = []
    closed = 0

    def other(seg_idx: int, key: tuple) -> tuple:
        ka, kb, _, _ = segments[seg_idx]
        return kb if ka == key else ka

    def next_unused(key: tuple) -> int | None:
        for si in adj.get(key, ()):
            if not used[si]:
                return si
        return None

    # Prefer starting from endpoints of degree 1 (open curves) to avoid
    # splitting them; then handle remaining cycles.
    starts = [k for k, lst in adj.items() if len(lst) == 1]
    order = starts + list(adj.keys())
    for start in order:
        si = next_unused(start)
        if si is None:
            continue
        # Trace forward from start.
        keys_fwd = [start]
        pts_fwd = [point_of[start]]
        cur_key = start
        cur_seg = si
        is_closed = False
        while True:
            used[cur_seg] = True
            nxt = other(cur_seg, cur_key)
            if nxt == start and len(keys_fwd) > 0:
                keys_fwd.append(nxt)
                pts_fwd.append(point_of[nxt])
                is_closed = True
                break
            keys_fwd.append(nxt)
            pts_fwd.append(point_of[nxt])
            nxt_seg = next_unused(nxt)
            if nxt_seg is None:
                break
            cur_key = nxt
            cur_seg = nxt_seg
        # Extend backward from start if the start key has another unused seg.
        cur_key = start
        back_pts: list[Point] = []
        while True:
            back_seg = next_unused(cur_key)
            if back_seg is None:
                break
            used[back_seg] = True
            nxt = other(back_seg, cur_key)
            if nxt == start:
                is_closed = True
                break
            back_pts.append(point_of[nxt])
            cur_key = nxt
        pts = list(reversed(back_pts)) + pts_fwd
        polylines.append(pts)
        if is_closed:
            closed += 1
    return polylines, closed


def implicit_to_sampled(result: ImplicitResult, label: str) -> SampledCurve:
    return SampledCurve(
        kind="implicit",
        label=label,
        segments=result.segments,
        closed_loops=result.closed_loops,
        eval_count=result.eval_count,
        meta={"grid": list(result.grid), "cells_crossed": result.cells_crossed},
    )
