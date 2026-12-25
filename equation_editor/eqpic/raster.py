"""Vector path parsing and a small anti-aliased scanline rasteriser.

The renderer draws two kinds of primitives: glyph outlines (cubic/quadratic
SVG paths from the bundled fonts) and axis-aligned rules.  Glyph contours are
flattened in pixel space, filled with the non-zero winding rule and sampled on
a supersampled vertical grid with exact horizontal span coverage; rules are
axis-aligned rectangles and are area-sampled exactly.  Nothing here depends on
an external rasteriser, so PNG output works the same way on every system.
"""
from __future__ import annotations

import math
import re
from functools import lru_cache
from typing import Dict, Iterable, List, Sequence, Tuple

Point = Tuple[float, float]
Matrix = Tuple[float, float, float, float, float, float]  # x'=a*x+c*y+e, y'=b*x+d*y+f
Contour = List[Point]

_TOKEN_RE = re.compile(
    r"[MmLlHhVvQqTtCcSsZz]|[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?"
)
_COMMANDS = set("MmLlHhVvQqTtCcSsZz")

_NAMED_COLORS: Dict[str, Tuple[int, int, int]] = {
    "black": (0, 0, 0),
    "white": (255, 255, 255),
    "red": (255, 0, 0),
    "green": (0, 128, 0),
    "blue": (0, 0, 255),
    "navy": (0, 0, 128),
    "gray": (128, 128, 128),
    "grey": (128, 128, 128),
    "silver": (192, 192, 192),
    "maroon": (128, 0, 0),
    "purple": (128, 0, 128),
    "teal": (0, 128, 128),
    "darkblue": (0, 0, 139),
    "darkred": (139, 0, 0),
}


def parse_color(color: str) -> Tuple[int, int, int]:
    """Parse ``#rgb``, ``#rrggbb`` or a small set of CSS colour names."""
    if not isinstance(color, str):
        raise ValueError("colour must be a string")
    text = color.strip().lower()
    if text in _NAMED_COLORS:
        return _NAMED_COLORS[text]
    if text.startswith("#"):
        hexpart = text[1:]
        if len(hexpart) == 3:
            hexpart = "".join(c * 2 for c in hexpart)
        if len(hexpart) == 8:
            hexpart = hexpart[:6]
        if len(hexpart) == 6:
            try:
                return (int(hexpart[0:2], 16), int(hexpart[2:4], 16), int(hexpart[4:6], 16))
            except ValueError:
                pass
    raise ValueError(f"unsupported colour: {color!r}")


@lru_cache(maxsize=8192)
def parse_path_commands(d: str) -> Tuple[Tuple[str, Tuple[float, ...]], ...]:
    """Parse an SVG path ``d`` string into absolute command tuples.

    Supported commands: ``M L H V Q T C S Z`` in absolute and relative form,
    including implicit repeated coordinate sets after a command letter.
    """
    tokens = _TOKEN_RE.findall(d or "")
    cmds: List[Tuple[str, Tuple[float, ...]]] = []
    i = 0
    n = len(tokens)
    cmd: str | None = None
    cx = cy = 0.0
    sx = sy = 0.0
    last_quad_ctrl: Point | None = None
    last_cubic_ctrl: Point | None = None
    prev_cmd = ""

    def take(count: int) -> List[float]:
        nonlocal i
        if i + count > n:
            raise ValueError("truncated SVG path data")
        out = []
        for _ in range(count):
            tok = tokens[i]
            if tok in _COMMANDS:
                raise ValueError("SVG path command in the middle of arguments")
            out.append(float(tok))
            i += 1
        return out

    while i < n:
        tok = tokens[i]
        if tok in _COMMANDS:
            cmd = tok
            i += 1
            if cmd in "Zz":
                cmds.append(("Z", ()))
                cx, cy = sx, sy
                last_quad_ctrl = None
                last_cubic_ctrl = None
                prev_cmd = cmd
                continue
        elif cmd is None:
            raise ValueError("SVG path data does not start with a command")
        assert cmd is not None
        rel = cmd.islower()
        upper = cmd.upper()
        if upper == "M":
            x, y = take(2)
            if rel:
                x += cx
                y += cy
            cmds.append(("M", (x, y)))
            cx, cy = x, y
            sx, sy = x, y
            # Subsequent coordinate pairs after a moveto are implicit linetos.
            cmd = "l" if rel else "L"
            last_quad_ctrl = last_cubic_ctrl = None
        elif upper == "L":
            x, y = take(2)
            if rel:
                x += cx
                y += cy
            cmds.append(("L", (x, y)))
            cx, cy = x, y
            last_quad_ctrl = last_cubic_ctrl = None
        elif upper == "H":
            (x,) = take(1)
            if rel:
                x += cx
            cmds.append(("L", (x, cy)))
            cx = x
            last_quad_ctrl = last_cubic_ctrl = None
        elif upper == "V":
            (y,) = take(1)
            if rel:
                y += cy
            cmds.append(("L", (cx, y)))
            cy = y
            last_quad_ctrl = last_cubic_ctrl = None
        elif upper == "Q":
            x1, y1, x, y = take(4)
            if rel:
                x1 += cx
                y1 += cy
                x += cx
                y += cy
            cmds.append(("Q", (x1, y1, x, y)))
            last_quad_ctrl = (x1, y1)
            last_cubic_ctrl = None
            cx, cy = x, y
        elif upper == "T":
            x, y = take(2)
            if rel:
                x += cx
                y += cy
            if prev_cmd.upper() in ("Q", "T") and last_quad_ctrl is not None:
                x1 = 2 * cx - last_quad_ctrl[0]
                y1 = 2 * cy - last_quad_ctrl[1]
            else:
                x1, y1 = cx, cy
            cmds.append(("Q", (x1, y1, x, y)))
            last_quad_ctrl = (x1, y1)
            last_cubic_ctrl = None
            cx, cy = x, y
        elif upper == "C":
            x1, y1, x2, y2, x, y = take(6)
            if rel:
                x1 += cx
                y1 += cy
                x2 += cx
                y2 += cy
                x += cx
                y += cy
            cmds.append(("C", (x1, y1, x2, y2, x, y)))
            last_cubic_ctrl = (x2, y2)
            last_quad_ctrl = None
            cx, cy = x, y
        elif upper == "S":
            x2, y2, x, y = take(4)
            if rel:
                x2 += cx
                y2 += cy
                x += cx
                y += cy
            if prev_cmd.upper() in ("C", "S") and last_cubic_ctrl is not None:
                x1 = 2 * cx - last_cubic_ctrl[0]
                y1 = 2 * cy - last_cubic_ctrl[1]
            else:
                x1, y1 = cx, cy
            cmds.append(("C", (x1, y1, x2, y2, x, y)))
            last_cubic_ctrl = (x2, y2)
            last_quad_ctrl = None
            cx, cy = x, y
        else:  # pragma: no cover - every tokenized command is handled above
            raise ValueError(f"unsupported SVG path command {cmd!r}")
        prev_cmd = cmd
    return tuple(cmds)


def _apply(m: Matrix, x: float, y: float) -> Point:
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


def _dist_to_line(p: Point, a: Point, b: Point) -> float:
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    denom = math.hypot(dx, dy)
    if denom < 1e-12:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    return abs((p[0] - a[0]) * dy - (p[1] - a[1]) * dx) / denom


def _flatten_quad(p0: Point, p1: Point, p2: Point, out: Contour,
                  tol: float, depth: int = 0) -> None:
    if depth >= 16 or _dist_to_line(p1, p0, p2) <= tol:
        out.append(p2)
        return
    m01 = ((p0[0] + p1[0]) / 2.0, (p0[1] + p1[1]) / 2.0)
    m12 = ((p1[0] + p2[0]) / 2.0, (p1[1] + p2[1]) / 2.0)
    mid = ((m01[0] + m12[0]) / 2.0, (m01[1] + m12[1]) / 2.0)
    _flatten_quad(p0, m01, mid, out, tol, depth + 1)
    _flatten_quad(mid, m12, p2, out, tol, depth + 1)


def _flatten_cubic(p0: Point, p1: Point, p2: Point, p3: Point, out: Contour,
                   tol: float, depth: int = 0) -> None:
    if depth >= 16 or max(_dist_to_line(p1, p0, p3), _dist_to_line(p2, p0, p3)) <= tol:
        out.append(p3)
        return
    m01 = ((p0[0] + p1[0]) / 2.0, (p0[1] + p1[1]) / 2.0)
    m12 = ((p1[0] + p2[0]) / 2.0, (p1[1] + p2[1]) / 2.0)
    m23 = ((p2[0] + p3[0]) / 2.0, (p2[1] + p3[1]) / 2.0)
    a = ((m01[0] + m12[0]) / 2.0, (m01[1] + m12[1]) / 2.0)
    b = ((m12[0] + m23[0]) / 2.0, (m12[1] + m23[1]) / 2.0)
    mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
    _flatten_cubic(p0, m01, a, mid, out, tol, depth + 1)
    _flatten_cubic(mid, b, m23, p3, out, tol, depth + 1)


def flatten_commands(commands: Sequence[Tuple[str, Tuple[float, ...]]],
                     matrix: Matrix, tol: float = 0.12) -> List[Contour]:
    """Transform absolute path commands by ``matrix`` and flatten curves."""
    contours: List[Contour] = []
    current: Contour | None = None
    start: Point = (0.0, 0.0)
    cur: Point = (0.0, 0.0)

    def ensure() -> Contour:
        nonlocal current
        if current is None:
            current = [cur]
            contours.append(current)
        return current

    for cmd, args in commands:
        if cmd == "M":
            cur = _apply(matrix, args[0], args[1])
            start = cur
            current = [cur]
            contours.append(current)
        elif cmd == "L":
            p = _apply(matrix, args[0], args[1])
            ensure().append(p)
            cur = p
        elif cmd == "Q":
            p1 = _apply(matrix, args[0], args[1])
            p2 = _apply(matrix, args[2], args[3])
            _flatten_quad(cur, p1, p2, ensure(), tol)
            cur = p2
        elif cmd == "C":
            p1 = _apply(matrix, args[0], args[1])
            p2 = _apply(matrix, args[2], args[3])
            p3 = _apply(matrix, args[4], args[5])
            _flatten_cubic(cur, p1, p2, p3, ensure(), tol)
            cur = p3
        elif cmd == "Z":
            if current is not None:
                current.append(start)
            cur = start
            current = None
    # Drop degenerate contours and remove duplicated closing points.
    cleaned: List[Contour] = []
    for contour in contours:
        pts: Contour = []
        for p in contour:
            if not pts or abs(p[0] - pts[-1][0]) > 1e-9 or abs(p[1] - pts[-1][1]) > 1e-9:
                pts.append(p)
        if len(pts) >= 3:
            cleaned.append(pts)
    return cleaned


def _build_edges(contours: Iterable[Contour]) -> List[Tuple[float, float, float, float, float, int]]:
    edges: List[Tuple[float, float, float, float, float, int]] = []
    for contour in contours:
        n = len(contour)
        if n < 2:
            continue
        for i in range(n):
            ax, ay = contour[i]
            bx, by = contour[(i + 1) % n]
            if ay == by:
                continue
            if ay < by:
                ymin, ymax, direction = ay, by, 1
            else:
                ymin, ymax, direction = by, ay, -1
            inv = (bx - ax) / (by - ay)
            edges.append((ymin, ymax, ax, ay, inv, direction))
    return edges


def rasterize_contours(contours: Sequence[Contour], x0: int, y0: int,
                       width: int, height: int, *, supersample: int = 4) -> List[float]:
    """Fill closed contours (global pixel coordinates) into a local coverage buffer.

    ``x0``/``y0`` is the global integer origin of the returned ``width`` x
    ``height`` buffer.  Coverage values are in ``[0, 1]`` using the non-zero
    winding rule with ``supersample`` vertical sub-scanlines.
    """
    if width <= 0 or height <= 0:
        return []
    ss = max(1, int(supersample))
    inv_ss = 1.0 / ss
    edges = _build_edges(contours)
    cov = [0.0] * (width * height)
    if not edges:
        return cov
    x_right = x0 + width
    for ly in range(height):
        row_base = ly * width
        row_touched = False
        for k in range(ss):
            y = y0 + ly + (k + 0.5) * inv_ss
            crossings: List[Tuple[float, int]] = []
            for (ymin, ymax, ax, ay, inv, direction) in edges:
                if ymin <= y < ymax:
                    crossings.append((ax + (y - ay) * inv, direction))
            if not crossings:
                continue
            crossings.sort(key=lambda item: item[0])
            winding = 0
            start_x = 0.0
            for x, direction in crossings:
                prev = winding
                winding += direction
                if prev == 0 and winding != 0:
                    start_x = x
                elif prev != 0 and winding == 0:
                    xa = max(start_x, float(x0))
                    xb = min(x, float(x_right))
                    if xb <= xa:
                        continue
                    row_touched = True
                    xa -= x0
                    xb -= x0
                    ia = int(xa)
                    ib = int(xb)
                    if ia >= width:
                        continue
                    if ia == ib:
                        cov[row_base + ia] += (xb - xa) * inv_ss
                    else:
                        cov[row_base + ia] += (ia + 1 - xa) * inv_ss
                        stop = min(ib, width)
                        for ix in range(ia + 1, stop):
                            cov[row_base + ix] += inv_ss
                        if ib < width:
                            cov[row_base + ib] += (xb - ib) * inv_ss
    return cov


def composite_coverage(alpha: bytearray, canvas_w: int, canvas_h: int,
                       x0: int, y0: int, local_w: int, local_h: int,
                       cov: Sequence[float]) -> None:
    """Merge a local coverage buffer into a global 8-bit alpha canvas (max)."""
    if not cov or local_w <= 0 or local_h <= 0:
        return
    for ly in range(local_h):
        gy = y0 + ly
        if gy < 0 or gy >= canvas_h:
            continue
        dst = gy * canvas_w
        src = ly * local_w
        for lx in range(local_w):
            c = cov[src + lx]
            if c <= 0.0:
                continue
            gx = x0 + lx
            if gx < 0 or gx >= canvas_w:
                continue
            a = 255 if c >= 1.0 else int(c * 255.0 + 0.5)
            idx = dst + gx
            if a > alpha[idx]:
                alpha[idx] = a


def fill_rect_alpha(alpha: bytearray, width: int, height: int,
                    x_left: float, y_top: float, x_right: float, y_bottom: float) -> None:
    """Area-sample an axis-aligned rectangle into the alpha canvas (max)."""
    x_left = max(0.0, x_left)
    y_top = max(0.0, y_top)
    x_right = min(float(width), x_right)
    y_bottom = min(float(height), y_bottom)
    if x_right <= x_left or y_bottom <= y_top:
        return
    px0 = int(math.floor(x_left))
    px1 = int(math.ceil(x_right))
    py0 = int(math.floor(y_top))
    py1 = int(math.ceil(y_bottom))
    for py in range(max(0, py0), min(height, py1)):
        oy = min(py + 1.0, y_bottom) - max(float(py), y_top)
        if oy <= 0:
            continue
        base = py * width
        for px in range(max(0, px0), min(width, px1)):
            ox = min(px + 1.0, x_right) - max(float(px), x_left)
            if ox <= 0:
                continue
            a = int(ox * oy * 255.0 + 0.5)
            if a > alpha[base + px]:
                alpha[base + px] = a


def alpha_to_rgba(alpha: bytes | bytearray, width: int, height: int, *,
                  foreground: Tuple[int, int, int] = (0, 0, 0),
                  background: Tuple[int, int, int] | None = None) -> bytes:
    """Expand an alpha canvas to straight-alpha RGBA bytes."""
    fr, fg, fb = foreground
    out = bytearray(width * height * 4)
    if background is None:
        for i in range(width * height):
            o = i * 4
            out[o] = fr
            out[o + 1] = fg
            out[o + 2] = fb
            out[o + 3] = alpha[i]
    else:
        br, bg, bb = background
        for i in range(width * height):
            a = alpha[i]
            inv = 255 - a
            o = i * 4
            out[o] = (fr * a + br * inv + 127) // 255
            out[o + 1] = (fg * a + bg * inv + 127) // 255
            out[o + 2] = (fb * a + bb * inv + 127) // 255
            out[o + 3] = 255
    return bytes(out)
