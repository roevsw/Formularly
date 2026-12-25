"""Numerical analysis of real functions: roots, extrema, integrals, asymptotes.

All routines use only the Python standard library and evaluate the compiled
function defensively (non-finite values never raise).  Results are
deterministic for a given input and sampling density.
"""

from __future__ import annotations

import math
from typing import Callable, Iterable, Sequence

Function = Callable[[float], float]


def _safe(fn: Function, x: float) -> float:
    try:
        v = float(fn(x))
    except (ValueError, OverflowError, ZeroDivisionError):
        return math.nan
    return v


def _dedupe(values: Iterable[float], tol: float) -> list[float]:
    out: list[float] = []
    for v in sorted(values):
        if not out or v - out[-1] > tol:
            out.append(v)
    return out


# --------------------------------------------------------------------------
# Root finding
# --------------------------------------------------------------------------
def _bisect_root(fn: Function, a: float, b: float, fa: float, fb: float) -> float | None:
    """Bisection on a sign-changing bracket; returns None if no genuine root."""
    if not (math.isfinite(fa) and math.isfinite(fb)):
        return None
    if fa == 0.0:
        return a
    if fb == 0.0:
        return b
    if (fa > 0) == (fb > 0):
        return None
    scale = max(1.0, abs(fa), abs(fb))
    lo, hi = a, b
    flo, fhi = fa, fb
    for _ in range(120):
        mid = 0.5 * (lo + hi)
        if mid <= lo or mid >= hi:
            break
        fm = _safe(fn, mid)
        if not math.isfinite(fm):
            return None
        if fm == 0.0:
            lo = hi = mid
            break
        if (flo > 0) == (fm > 0):
            lo, flo = mid, fm
        else:
            hi, fhi = mid, fm
        if hi - lo <= 1e-14 * max(1.0, abs(lo), abs(hi)):
            break
    root = 0.5 * (lo + hi)
    fr = _safe(fn, root)
    if not math.isfinite(fr):
        return None
    # Reject poles disguised as sign changes (tan, 1/x): the residual at a
    # true root is tiny relative to the bracket endpoint values.
    if abs(fr) > 1e-5 * scale + 1e-9:
        return None
    return root


def _golden_min_abs(fn: Function, a: float, b: float, max_iter: int = 100) -> tuple[float, float]:
    """Golden-section minimization of |f(x)| on [a, b]. Returns (x, |f(x)|)."""
    gr = (math.sqrt(5.0) - 1.0) / 2.0
    c = b - gr * (b - a)
    d = a + gr * (b - a)
    fc = abs(_safe(fn, c))
    fd = abs(_safe(fn, d))
    if not math.isfinite(fc):
        fc = math.inf
    if not math.isfinite(fd):
        fd = math.inf
    for _ in range(max_iter):
        if b - a <= 1e-14 * max(1.0, abs(a), abs(b)):
            break
        if fc < fd:
            b, d, fd = d, c, fc
            c = b - gr * (b - a)
            fc = abs(_safe(fn, c))
            if not math.isfinite(fc):
                fc = math.inf
        else:
            a, c, fc = c, d, fd
            d = a + gr * (b - a)
            fd = abs(_safe(fn, d))
            if not math.isfinite(fd):
                fd = math.inf
    x = 0.5 * (a + b)
    return x, abs(_safe(fn, x))


def find_roots(
    fn: Function,
    xmin: float,
    xmax: float,
    *,
    samples: int = 512,
    residual_tol: float = 1e-8,
) -> list[float]:
    """Find real roots of ``fn`` on ``[xmin, xmax]``.

    Uses sign-change bisection plus local |f| minima refinement to catch
    even-multiplicity (touch) roots.  Poles are rejected by residual checks.
    """
    if not (math.isfinite(xmin) and math.isfinite(xmax)) or xmax <= xmin:
        return []
    n = max(32, min(int(samples), 8192))
    xs = [xmin + (xmax - xmin) * i / n for i in range(n + 1)]
    ys = [_safe(fn, x) for x in xs]
    finite_ys = [abs(y) for y in ys if math.isfinite(y)]
    max_abs = max(finite_ys) if finite_ys else 1.0
    roots: list[float] = []
    tol_x = max(1e-9, (xmax - xmin) * 1e-8)

    # Endpoint zeros.
    for idx in (0, n):
        y = ys[idx]
        if math.isfinite(y) and abs(y) <= 1e-12 * max(1.0, max_abs):
            roots.append(xs[idx])

    # Sign-change brackets.
    for i in range(n):
        y0, y1 = ys[i], ys[i + 1]
        if not (math.isfinite(y0) and math.isfinite(y1)):
            continue
        if y0 == 0.0 or y1 == 0.0:
            continue
        if (y0 > 0) != (y1 > 0):
            r = _bisect_root(fn, xs[i], xs[i + 1], y0, y1)
            if r is not None:
                roots.append(r)

    # Touch (even-multiplicity) roots: refine local minima of |f|.
    threshold = 1e-3 * max(1.0, max_abs)
    for i in range(1, n):
        yi = ys[i]
        if not math.isfinite(yi) or abs(yi) > threshold:
            continue
        yl, yr = ys[i - 1], ys[i + 1]
        if not (math.isfinite(yl) and math.isfinite(yr)):
            continue
        if abs(yi) <= abs(yl) and abs(yi) <= abs(yr):
            xr, fr = _golden_min_abs(fn, xs[i - 1], xs[i + 1])
            if fr <= residual_tol * max(1.0, max_abs):
                roots.append(xr)

    # Domain-boundary roots (e.g. sqrt(x) at x = 0): localize the finite /
    # non-finite transition by bisection and accept it if f -> 0 there.
    span = xmax - xmin
    probe = max(1e-12, span * 1e-9)
    for i in range(n):
        f0 = math.isfinite(ys[i])
        f1 = math.isfinite(ys[i + 1])
        if f0 == f1:
            continue
        finite_x = xs[i + 1] if f1 else xs[i]
        nonfinite_x = xs[i] if f1 else xs[i + 1]
        lo, hi = nonfinite_x, finite_x
        for _ in range(80):
            mid = 0.5 * (lo + hi)
            if math.isfinite(_safe(fn, mid)):
                hi = mid
            else:
                lo = mid
            if abs(hi - lo) <= 1e-14 * max(1.0, abs(lo), abs(hi)):
                break
        direction = 1.0 if f1 else -1.0
        vb = _safe(fn, hi + direction * probe)
        vb2 = _safe(fn, hi + direction * min(1e-2, max(probe * 10.0, span * 1e-3)))
        if (math.isfinite(vb) and math.isfinite(vb2)
                and abs(vb) <= 1e-2
                and abs(vb) <= 0.05 * max(1.0, abs(vb2))):
            roots.append(hi)

    return _dedupe(roots, tol_x)


# --------------------------------------------------------------------------
# Extrema
# --------------------------------------------------------------------------
def _golden_extremum(fn: Function, a: float, b: float, maximize: bool) -> tuple[float, float]:
    gr = (math.sqrt(5.0) - 1.0) / 2.0
    sign = -1.0 if maximize else 1.0

    def obj(x: float) -> float:
        v = _safe(fn, x)
        return sign * v if math.isfinite(v) else math.inf

    c = b - gr * (b - a)
    d = a + gr * (b - a)
    fc, fd = obj(c), obj(d)
    for _ in range(110):
        if b - a <= 1e-14 * max(1.0, abs(a), abs(b)):
            break
        if fc < fd:
            b, d, fd = d, c, fc
            c = b - gr * (b - a)
            fc = obj(c)
        else:
            a, c, fc = c, d, fd
            d = a + gr * (b - a)
            fd = obj(d)
    x = 0.5 * (a + b)
    return x, _safe(fn, x)


def find_extrema(
    fn: Function,
    xmin: float,
    xmax: float,
    *,
    samples: int = 512,
    discontinuities: Sequence[float] | None = None,
) -> list[dict]:
    """Locate interior local maxima/minima of ``fn`` on ``[xmin, xmax]``."""
    if not (math.isfinite(xmin) and math.isfinite(xmax)) or xmax <= xmin:
        return []
    n = max(64, min(int(samples), 8192))
    span = xmax - xmin
    dx = span / n
    xs = [xmin + i * dx for i in range(n + 1)]
    ys = [_safe(fn, x) for x in xs]
    # Central-difference slopes.
    slopes: list[float] = []
    for i in range(1, n):
        y0, y1 = ys[i - 1], ys[i + 1]
        if math.isfinite(y0) and math.isfinite(y1):
            slopes.append((y1 - y0) / (2.0 * dx))
        else:
            slopes.append(math.nan)

    out: list[dict] = []
    jump_guard = None
    if discontinuities:
        jump_guard = list(discontinuities)
    # Scan nonzero slopes for sign changes; zero slopes at a flat/stationary
    # grid point (common for x^2 when a grid point lands on the extremum)
    # must not hide the change.
    prev_i: int | None = None
    prev_s: float | None = None
    for i, cur_s in enumerate(slopes):
        if not math.isfinite(cur_s):
            prev_i = None
            prev_s = None
            continue
        if cur_s == 0.0:
            continue
        if prev_s is None or prev_i is None:
            prev_i, prev_s = i, cur_s
            continue
        if (prev_s > 0) == (cur_s > 0):
            prev_i, prev_s = i, cur_s
            continue
        kind = "maximum" if prev_s > 0 else "minimum"
        # slopes[j] is the central-difference slope at xs[j+1].
        a = xs[max(0, prev_i)]
        b = xs[min(n, i + 2)]
        prev_i, prev_s = i, cur_s
        xr, yr = _golden_extremum(fn, a, b, maximize=(kind == "maximum"))
        if not math.isfinite(yr):
            continue
        if jump_guard and any(abs(xr - d) <= 2.0 * dx for d in jump_guard):
            continue
        # Continuity guard: reject sign flips caused by jumps/vertical cusps.
        h = max(1e-9, span * 1e-5)
        fl = _safe(fn, xr - h)
        fr = _safe(fn, xr + h)
        if not (math.isfinite(fl) and math.isfinite(fr)):
            continue
        local_scale = max(1.0, abs(yr), abs(fl), abs(fr))
        if abs(fl - yr) > 1e-2 * local_scale + abs(fr - fl) * 2.0:
            continue
        if abs(fr - yr) > 1e-2 * local_scale + abs(fr - fl) * 2.0:
            continue
        out.append({"x": xr, "y": yr, "kind": kind})

    # Deduplicate (keep first for same location).
    out.sort(key=lambda d: d["x"])
    deduped: list[dict] = []
    tol_x = max(1e-8, span * 1e-7)
    for item in out:
        if deduped and abs(item["x"] - deduped[-1]["x"]) <= tol_x:
            continue
        deduped.append(item)
    return deduped


# --------------------------------------------------------------------------
# Intersections
# --------------------------------------------------------------------------
def find_intersections(
    f: Function,
    g: Function,
    xmin: float,
    xmax: float,
    *,
    samples: int = 512,
) -> list[dict]:
    """Return points where ``f(x) == g(x)`` for finite values on [xmin, xmax]."""
    if not (math.isfinite(xmin) and math.isfinite(xmax)) or xmax <= xmin:
        return []
    n = max(64, min(int(samples), 8192))
    xs = [xmin + (xmax - xmin) * i / n for i in range(n + 1)]
    h_vals = []
    for x in xs:
        a, b = _safe(f, x), _safe(g, x)
        h_vals.append(a - b if math.isfinite(a) and math.isfinite(b) else math.nan)

    def diff(x: float) -> float:
        a, b = _safe(f, x), _safe(g, x)
        if math.isfinite(a) and math.isfinite(b):
            return a - b
        return math.nan

    finite_abs = [abs(v) for v in h_vals if math.isfinite(v)]
    scale = max(finite_abs) if finite_abs else 1.0
    roots: list[float] = []
    tol_x = max(1e-9, (xmax - xmin) * 1e-8)
    for i in range(n):
        y0, y1 = h_vals[i], h_vals[i + 1]
        if not (math.isfinite(y0) and math.isfinite(y1)):
            continue
        if y0 == 0.0:
            roots.append(xs[i])
        elif y1 == 0.0:
            roots.append(xs[i + 1])
        elif (y0 > 0) != (y1 > 0):
            r = _bisect_root(diff, xs[i], xs[i + 1], y0, y1)
            if r is not None:
                roots.append(r)
    # Touch intersections.
    threshold = 1e-3 * max(1.0, scale)
    for i in range(1, n):
        yi = h_vals[i]
        if not math.isfinite(yi) or abs(yi) > threshold:
            continue
        yl, yr = h_vals[i - 1], h_vals[i + 1]
        if not (math.isfinite(yl) and math.isfinite(yr)):
            continue
        if abs(yi) <= abs(yl) and abs(yi) <= abs(yr):
            xr, fr = _golden_min_abs(diff, xs[i - 1], xs[i + 1])
            if fr <= 1e-8 * max(1.0, scale):
                roots.append(xr)
    roots = _dedupe(roots, tol_x)
    out: list[dict] = []
    for r in roots:
        v = _safe(f, r)
        w = _safe(g, r)
        if math.isfinite(v) and math.isfinite(w) and abs(v - w) <= 1e-4 * max(1.0, abs(v), abs(w)):
            out.append({"x": r, "y": 0.5 * (v + w)})
    return out


# --------------------------------------------------------------------------
# Definite integral (adaptive Simpson)
# --------------------------------------------------------------------------
def definite_integral(
    fn: Function,
    a: float,
    b: float,
    *,
    tol: float = 1e-9,
    max_depth: int = 20,
) -> float | None:
    """Adaptive Simpson integration of ``fn`` over ``[a, b]``.

    Returns ``None`` if any required evaluation is non-finite (e.g. a pole or
    a domain violation inside the interval).
    """
    if not (math.isfinite(a) and math.isfinite(b)):
        return None
    if b == a:
        return 0.0
    if b < a:
        res = definite_integral(fn, b, a, tol=tol, max_depth=max_depth)
        return None if res is None else -res

    def safe_int(x: float) -> float:
        v = _safe(fn, x)
        # A finite but astronomically large value usually means a nearby pole
        # (e.g. tan(pi/2) evaluates to ~1.6e16 in floating point).
        if not math.isfinite(v) or abs(v) > 1e15:
            return math.nan
        return v

    fa, fb = safe_int(a), safe_int(b)
    m = 0.5 * (a + b)
    fm = safe_int(m)
    if not (math.isfinite(fa) and math.isfinite(fb) and math.isfinite(fm)):
        return None

    def rec(x0: float, x1: float, f0: float, f1: float, fm_: float, whole: float,
            eps: float, depth: int) -> float | None:
        mid = 0.5 * (x0 + x1)
        lm = 0.5 * (x0 + mid)
        rm = 0.5 * (mid + x1)
        flm = safe_int(lm)
        frm = safe_int(rm)
        if not (math.isfinite(flm) and math.isfinite(frm)):
            return None
        left = (mid - x0) / 6.0 * (f0 + 4.0 * flm + fm_)
        right = (x1 - mid) / 6.0 * (fm_ + 4.0 * frm + f1)
        delta = left + right - whole
        if depth <= 0 or abs(delta) <= 15.0 * eps:
            return left + right + delta / 15.0
        lres = rec(x0, mid, f0, fm_, flm, left, eps / 2.0, depth - 1)
        if lres is None:
            return None
        rres = rec(mid, x1, fm_, f1, frm, right, eps / 2.0, depth - 1)
        if rres is None:
            return None
        return lres + rres

    whole = (b - a) / 6.0 * (fa + 4.0 * fm + fb)
    try:
        return rec(a, b, fa, fb, fm, whole, tol, max_depth)
    except RecursionError:  # pragma: no cover - bounded depth
        return None


# --------------------------------------------------------------------------
# Asymptotes
# --------------------------------------------------------------------------
def vertical_asymptotes(
    fn: Function,
    discontinuities: Sequence[float],
    xmin: float,
    xmax: float,
) -> list[float]:
    """Identify which sampled break locations are genuine vertical asymptotes."""
    span = xmax - xmin
    if span <= 0:
        return []
    out: list[float] = []
    for xb in discontinuities:
        if not (xmin < xb < xmax):
            continue
        found = False
        for side in (-1.0, 1.0):
            mags: list[float] = []
            for rel in (1e-2, 1e-3, 1e-4, 1e-5):
                x = xb + side * rel * span
                if not (xmin <= x <= xmax):
                    continue
                v = _safe(fn, x)
                if math.isfinite(v):
                    mags.append(abs(v))
                else:
                    mags.append(math.inf)
            if len(mags) >= 2 and math.isinf(mags[-1]) or (
                len(mags) >= 3
                and mags[-1] > 1e3
                and mags[-1] > 10.0 * max(mags[0], 1.0)
                and mags[-1] > mags[1]
            ):
                found = True
                break
        if found:
            out.append(xb)
    return _dedupe(out, max(1e-9, span * 1e-6))


def horizontal_asymptotes(fn: Function, xmin: float, xmax: float) -> list[dict]:
    """Estimate horizontal asymptotes by evaluating at large |x|."""
    span = xmax - xmin
    unit = max(1.0, abs(xmin), abs(xmax), span)
    out: list[dict] = []
    for side in (1.0, -1.0):
        vals: list[float] = []
        for mult in (10.0, 100.0, 1000.0, 10000.0, 1e5, 1e6):
            v = _safe(fn, side * unit * mult)
            vals.append(v)
        # Require the last two evaluations to be finite and close.
        v1, v2 = vals[-2], vals[-1]
        if math.isfinite(v1) and math.isfinite(v2):
            if abs(v2 - v1) <= 1e-4 * max(1.0, abs(v2)):
                if abs(v2) < 1e-6:
                    v2 = 0.0
                out.append({"type": "horizontal", "y": v2, "side": "+infinity" if side > 0 else "-infinity"})
    return out


# --------------------------------------------------------------------------
# Aggregate analysis for explicit curves
# --------------------------------------------------------------------------
def analyze_explicit(
    fn: Function,
    xmin: float,
    xmax: float,
    *,
    discontinuities: Sequence[float] | None = None,
    samples: int = 512,
    compute_integral: bool = True,
) -> dict:
    """Run the full numeric analysis suite for ``y = fn(x)`` on [xmin, xmax]."""
    roots = find_roots(fn, xmin, xmax, samples=samples)
    extrema = find_extrema(fn, xmin, xmax, samples=samples, discontinuities=discontinuities)
    vert = vertical_asymptotes(fn, discontinuities or [], xmin, xmax)
    horiz = horizontal_asymptotes(fn, xmin, xmax)
    integral = definite_integral(fn, xmin, xmax) if compute_integral else None
    return {
        "roots": roots,
        "extrema": extrema,
        "vertical_asymptotes": vert,
        "horizontal_asymptotes": horiz,
        "integral": integral,
        "integral_interval": [xmin, xmax],
    }
