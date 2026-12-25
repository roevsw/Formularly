"""Renderer-neutral plot scene description shared by SVG and PNG backends."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .styles import Theme
from .viewport import Layout

Point = tuple[float, float]


@dataclass
class SeriesPlot:
    label: str
    kind: str
    color: str
    segments: list[list[Point]] = field(default_factory=list)
    closed: list[bool] = field(default_factory=list)
    point_count_raw: int = 0
    point_count_drawn: int = 0


@dataclass
class Marker:
    x: float
    y: float
    kind: str  # root | maximum | minimum | intersection
    label: str


@dataclass
class Scene:
    width: int
    height: int
    layout: Layout
    theme: Theme
    title: str | None = None
    x_label: str | None = None
    y_label: str | None = None
    series: list[SeriesPlot] = field(default_factory=list)
    markers: list[Marker] = field(default_factory=list)
    vlines: list[float] = field(default_factory=list)
    hlines: list[float] = field(default_factory=list)
    x_ticks: list[tuple[float, str]] = field(default_factory=list)
    y_ticks: list[tuple[float, str]] = field(default_factory=list)
    x_minor: list[float] = field(default_factory=list)
    y_minor: list[float] = field(default_factory=list)
    show_grid: bool = True
    show_minor_grid: bool = True
    show_legend: bool = True
    description: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


def segment_is_closed(points: list[Point], eps: float = 1e-12) -> bool:
    if len(points) < 4:
        return False
    x0, y0 = points[0]
    x1, y1 = points[-1]
    return abs(x1 - x0) <= eps and abs(y1 - y0) <= eps
