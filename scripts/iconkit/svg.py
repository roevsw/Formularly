"""A small SVG rasteriser for the subset the Formularly mark uses.

The icon sources are hand-sized vector files: a rounded rectangle filled with
a linear gradient, an optional highlight band, and glyph outlines exported as
paths.  Rendering that subset directly keeps the pipeline free of Cairo or
rsvg, which are exactly the libraries that are missing on a stock Windows or
macOS install.

Supported: ``<svg viewBox>``, ``<defs>`` with ``<linearGradient>`` and
``<clipPath>``, ``<g>`` with inherited ``fill`` / ``fill-opacity``,
``<rect>`` (including ``rx``), and ``<path>`` with the M, L, H, V, C, Q and Z
commands.  Fills are non-zero/even-odd interchangeable for these shapes:
contours are accumulated with the even-odd rule.
"""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageDraw

SVG_NS = "{http://www.w3.org/2000/svg}"

_NUMBER = re.compile(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")
_COMMAND = re.compile(r"[MmLlHhVvCcQqSsTtZz]")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


@dataclass
class Gradient:
    x1: float
    y1: float
    x2: float
    y2: float
    stops: list[tuple[float, tuple[float, float, float], float]] = field(default_factory=list)


@dataclass
class Shape:
    contours: list[list[tuple[float, float]]]
    fill: str | tuple[float, float, float] = "#000000"
    opacity: float = 1.0
    clip: str | None = None
    weight: str | None = None


#: Below this pixel size glyph outlines are thickened slightly so that the
#: strokes survive the rasteriser's 16 px grid (the same trick text engines
#: call stem darkening).
OPTICAL_THRESHOLD = 48
OPTICAL_GAMMA = 0.72


@dataclass
class Svg:
    viewbox: tuple[float, float, float, float]
    shapes: list[Shape]
    gradients: dict[str, Gradient]
    clips: dict[str, list[list[tuple[float, float]]]]


def _parse_colour(value: str) -> tuple[float, float, float]:
    text = value.strip()
    if text == "none":
        raise ValueError("'none' fills are not part of the supported subset")
    if text.startswith("#"):
        digits = text[1:]
        if len(digits) == 3:
            digits = "".join(ch * 2 for ch in digits)
        if len(digits) != 6:
            raise ValueError(f"unsupported colour {value!r}")
        return tuple(int(digits[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]
    raise ValueError(f"unsupported colour {value!r}")


def _rounded_rect(x: float, y: float, w: float, h: float, rx: float, ry: float, segments: int = 32):
    rx = min(rx, w / 2)
    ry = min(ry, h / 2)
    if rx <= 0 or ry <= 0:
        return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    points: list[tuple[float, float]] = []
    corners = (
        (x + w - rx, y + ry, -90.0, 0.0),
        (x + w - rx, y + h - ry, 0.0, 90.0),
        (x + rx, y + h - ry, 90.0, 180.0),
        (x + rx, y + ry, 180.0, 270.0),
    )
    for cx, cy, start, end in corners:
        for step in range(segments + 1):
            angle = math.radians(start + (end - start) * step / segments)
            points.append((cx + rx * math.cos(angle), cy + ry * math.sin(angle)))
    return points


def _flatten_cubic(p0, p1, p2, p3, tolerance, out, depth=0):
    # Flatness: distance of the control points from the chord.
    dx, dy = p3[0] - p0[0], p3[1] - p0[1]
    length_sq = dx * dx + dy * dy
    if length_sq < 1e-12:
        d1 = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        d2 = math.hypot(p2[0] - p0[0], p2[1] - p0[1])
    else:
        d1 = abs((p1[0] - p0[0]) * dy - (p1[1] - p0[1]) * dx) / math.hypot(dx, dy)
        d2 = abs((p2[0] - p0[0]) * dy - (p2[1] - p0[1]) * dx) / math.hypot(dx, dy)
    if depth >= 12 or max(d1, d2) <= tolerance:
        out.append(p3)
        return
    p01 = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
    p12 = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
    p23 = ((p2[0] + p3[0]) / 2, (p2[1] + p3[1]) / 2)
    p012 = ((p01[0] + p12[0]) / 2, (p01[1] + p12[1]) / 2)
    p123 = ((p12[0] + p23[0]) / 2, (p12[1] + p23[1]) / 2)
    mid = ((p012[0] + p123[0]) / 2, (p012[1] + p123[1]) / 2)
    _flatten_cubic(p0, p01, p012, mid, tolerance, out, depth + 1)
    _flatten_cubic(mid, p123, p23, p3, tolerance, out, depth + 1)


def _flatten_quadratic(p0, p1, p2, tolerance, out, depth=0):
    dx, dy = p2[0] - p0[0], p2[1] - p0[1]
    if math.hypot(dx, dy) < 1e-12:
        distance = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    else:
        distance = abs((p1[0] - p0[0]) * dy - (p1[1] - p0[1]) * dx) / math.hypot(dx, dy)
    if depth >= 12 or distance <= tolerance:
        out.append(p2)
        return
    p01 = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
    p12 = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
    mid = ((p01[0] + p12[0]) / 2, (p01[1] + p12[1]) / 2)
    _flatten_quadratic(p0, p01, mid, tolerance, out, depth + 1)
    _flatten_quadratic(mid, p12, p2, tolerance, out, depth + 1)


def parse_path(data: str, tolerance: float = 0.03) -> list[list[tuple[float, float]]]:
    """Parse SVG path data into flattened polygons."""
    tokens = re.findall(r"[MmLlHhVvCcQqSsTtZz]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?", data)
    contours: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []
    position = (0.0, 0.0)
    start = (0.0, 0.0)
    previous_command = ""
    previous_control: tuple[float, float] | None = None
    index = 0

    def number() -> float:
        nonlocal index
        value = float(tokens[index])
        index += 1
        return value

    command = ""
    while index < len(tokens):
        token = tokens[index]
        if _COMMAND.fullmatch(token):
            command = token
            index += 1
        elif not command:
            raise ValueError("path data starts with a number")
        relative = command.islower()
        kind = command.upper()
        if kind == "Z":
            if current:
                current.append(start)
                contours.append(current)
                current = []
            position = start
            previous_command = kind
            previous_control = None
            command = ""
            continue
        if kind == "M":
            x, y = number(), number()
            point = (position[0] + x, position[1] + y) if relative else (x, y)
            if current:
                contours.append(current)
            current = [point]
            position = start = point
            command = "l" if relative else "L"
            previous_command = "M"
            previous_control = None
            continue
        if kind == "L":
            x, y = number(), number()
            point = (position[0] + x, position[1] + y) if relative else (x, y)
            current.append(point)
            position = point
        elif kind == "H":
            x = number()
            point = (position[0] + x, position[1]) if relative else (x, position[1])
            current.append(point)
            position = point
        elif kind == "V":
            y = number()
            point = (position[0], position[1] + y) if relative else (position[0], y)
            current.append(point)
            position = point
        elif kind == "C":
            x1, y1, x2, y2, x, y = (number() for _ in range(6))
            if relative:
                p1 = (position[0] + x1, position[1] + y1)
                p2 = (position[0] + x2, position[1] + y2)
                p3 = (position[0] + x, position[1] + y)
            else:
                p1, p2, p3 = (x1, y1), (x2, y2), (x, y)
            _flatten_cubic(position, p1, p2, p3, tolerance, current)
            previous_control = p2
            position = p3
        elif kind == "S":
            x2, y2, x, y = (number() for _ in range(4))
            if previous_command in ("C", "S") and previous_control is not None:
                p1 = (2 * position[0] - previous_control[0], 2 * position[1] - previous_control[1])
            else:
                p1 = position
            if relative:
                p2 = (position[0] + x2, position[1] + y2)
                p3 = (position[0] + x, position[1] + y)
            else:
                p2, p3 = (x2, y2), (x, y)
            _flatten_cubic(position, p1, p2, p3, tolerance, current)
            previous_control = p2
            position = p3
        elif kind == "Q":
            x1, y1, x, y = (number() for _ in range(4))
            if relative:
                p1 = (position[0] + x1, position[1] + y1)
                p2 = (position[0] + x, position[1] + y)
            else:
                p1, p2 = (x1, y1), (x, y)
            _flatten_quadratic(position, p1, p2, tolerance, current)
            previous_control = p1
            position = p2
        elif kind == "T":
            x, y = number(), number()
            if previous_command in ("Q", "T") and previous_control is not None:
                p1 = (2 * position[0] - previous_control[0], 2 * position[1] - previous_control[1])
            else:
                p1 = position
            p2 = (position[0] + x, position[1] + y) if relative else (x, y)
            _flatten_quadratic(position, p1, p2, tolerance, current)
            previous_control = p1
            position = p2
        else:
            raise ValueError(f"unsupported path command {command!r}")
        previous_command = kind
        if kind not in ("C", "S", "Q", "T"):
            previous_control = None
    if current:
        contours.append(current)
    return contours


def parse_svg(text: str) -> Svg:
    root = ET.fromstring(text)
    if _local(root.tag) != "svg":
        raise ValueError("root element is not <svg>")
    viewbox_attr = root.get("viewBox") or root.get("viewbox")
    if not viewbox_attr:
        raise ValueError("<svg> needs a viewBox")
    values = [float(v) for v in _NUMBER.findall(viewbox_attr)]
    if len(values) != 4:
        raise ValueError("viewBox needs four numbers")
    viewbox = (values[0], values[1], values[2], values[3])

    gradients: dict[str, Gradient] = {}
    clips: dict[str, list[list[tuple[float, float]]]] = {}
    shapes: list[Shape] = []

    def collect_defs(element: ET.Element) -> None:
        for child in element:
            name = _local(child.tag)
            if name == "defs":
                collect_defs(child)
                continue
            if name == "linearGradient":
                stops = []
                for stop in child:
                    if _local(stop.tag) != "stop":
                        continue
                    offset = stop.get("offset", "0").strip()
                    value = float(offset[:-1]) / 100.0 if offset.endswith("%") else float(offset)
                    colour = _parse_colour(stop.get("stop-color", "#000000"))
                    opacity = float(stop.get("stop-opacity", "1"))
                    stops.append((value, colour, opacity))
                stops.sort(key=lambda item: item[0])
                gradients[child.get("id", "")] = Gradient(
                    float(child.get("x1", "0")), float(child.get("y1", "0")),
                    float(child.get("x2", "1")), float(child.get("y2", "0")),
                    stops,
                )
            elif name == "clipPath":
                contours: list[list[tuple[float, float]]] = []
                for shape in child:
                    if _local(shape.tag) == "rect":
                        contours.append(_rect_contour(shape))
                clips[child.get("id", "")] = contours

    def _rect_contour(element: ET.Element):
        x = float(element.get("x", "0"))
        y = float(element.get("y", "0"))
        w = float(element.get("width", "0"))
        h = float(element.get("height", "0"))
        rx = element.get("rx")
        ry = element.get("ry")
        rx_value = float(rx) if rx is not None else (float(ry) if ry is not None else 0.0)
        ry_value = float(ry) if ry is not None else rx_value
        return _rounded_rect(x, y, w, h, rx_value, ry_value)

    def walk(element: ET.Element, inherited_fill, inherited_opacity, clip, weight) -> None:
        for child in element:
            name = _local(child.tag)
            if name in ("defs", "title", "desc", "metadata"):
                continue
            fill = child.get("fill", inherited_fill)
            opacity = float(child.get("fill-opacity", inherited_opacity))
            child_clip = child.get("clip-path")
            if child_clip and child_clip.startswith("url(#"):
                clip = child_clip[5:-1]
            child_weight = child.get("data-weight", weight)
            if name == "g":
                collect_defs(child)
                walk(child, fill, opacity, clip, child_weight)
                continue
            if name == "rect":
                contours = [_rect_contour(child)]
            elif name == "path":
                contours = parse_path(child.get("d", ""))
            else:
                raise ValueError(f"unsupported element <{name}>")
            shapes.append(Shape(contours, fill, opacity, clip, child_weight))

    collect_defs(root)
    walk(root, "#000000", 1.0, None, None)
    return Svg(viewbox, shapes, gradients, clips)


def _gradient_colour(gradient: Gradient, size: int, viewbox: tuple[float, float, float, float]) -> np.ndarray:
    """Per-pixel colour for a user-space linear gradient, shape (size, size, 3)."""
    scale = size / viewbox[2]
    coords = (np.arange(size, dtype=np.float64) + 0.5) / scale + viewbox[0]
    ys = (np.arange(size, dtype=np.float64) + 0.5) / scale + viewbox[1]
    xs = coords
    dx, dy = gradient.x2 - gradient.x1, gradient.y2 - gradient.y1
    length_sq = dx * dx + dy * dy
    grid_x, grid_y = np.meshgrid(xs, ys)
    t = ((grid_x - gradient.x1) * dx + (grid_y - gradient.y1) * dy) / length_sq
    t = np.clip(t, 0.0, 1.0)
    stops = gradient.stops
    offsets = np.array([s[0] for s in stops])
    colours = np.array([s[1] for s in stops])
    return np.stack([np.interp(t, offsets, colours[:, channel]) for channel in range(3)], axis=-1)


def _coverage(contours: list[list[tuple[float, float]]], size: int, viewbox, supersample: int) -> np.ndarray:
    scale = size / viewbox[2]
    big = size * supersample
    mask = np.zeros((big, big), dtype=bool)
    for contour in contours:
        if len(contour) < 3:
            continue
        points = [((x - viewbox[0]) * scale * supersample, (y - viewbox[1]) * scale * supersample) for x, y in contour]
        canvas = Image.new("L", (big, big), 0)
        ImageDraw.Draw(canvas).polygon(points, fill=255)
        mask ^= np.asarray(canvas) > 0
    return mask.reshape(size, supersample, size, supersample).mean(axis=(1, 3))


def _supersample_for(size: int) -> int:
    if size <= 24:
        return 16
    if size <= 96:
        return 8
    if size <= 512:
        return 4
    return 2


def render(svg: Svg, size: int) -> bytes:
    """Rasterise ``svg`` to straight 8-bit RGBA bytes of ``size`` x ``size``."""
    supersample = _supersample_for(size)
    premultiplied = np.zeros((size, size, 4), dtype=np.float64)
    viewbox = svg.viewbox
    for shape in svg.shapes:
        coverage = _coverage(shape.contours, size, viewbox, supersample)
        if shape.clip is not None:
            if shape.clip not in svg.clips:
                raise ValueError(f"unknown clipPath {shape.clip!r}")
            coverage = coverage * _coverage(svg.clips[shape.clip], size, viewbox, supersample)
        if isinstance(shape.fill, str) and shape.fill.startswith("url(#"):
            gradient = svg.gradients[shape.fill[5:-1]]
            colour = _gradient_colour(gradient, size, viewbox)
        elif isinstance(shape.fill, str):
            colour = np.array(_parse_colour(shape.fill), dtype=np.float64)[None, None, :]
        else:
            colour = np.array(shape.fill, dtype=np.float64)[None, None, :]
        if shape.weight == "optical" and size < OPTICAL_THRESHOLD:
            coverage = coverage ** OPTICAL_GAMMA
        alpha = (coverage * shape.opacity)[..., None]
        premultiplied[..., :3] = premultiplied[..., :3] * (1.0 - alpha) + colour * alpha
        premultiplied[..., 3:4] = premultiplied[..., 3:4] * (1.0 - alpha) + alpha
    alpha = premultiplied[..., 3]
    with np.errstate(divide="ignore", invalid="ignore"):
        straight = np.where(alpha[..., None] > 1e-9, premultiplied[..., :3] / alpha[..., None], 0.0)
    out = np.zeros((size, size, 4), dtype=np.uint8)
    out[..., :3] = np.clip(np.round(straight * 255.0), 0, 255).astype(np.uint8)
    out[..., 3] = np.clip(np.round(alpha * 255.0), 0, 255).astype(np.uint8)
    return out.tobytes()
