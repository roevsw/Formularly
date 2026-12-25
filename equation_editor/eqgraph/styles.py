"""Colour themes for SVG and PNG rendering."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Theme:
    name: str
    background: str
    plot_background: str
    border: str
    grid_major: str
    grid_minor: str
    axis: str
    text: str
    text_muted: str
    legend_bg: str
    legend_border: str
    series: tuple[str, ...]
    root: str
    extremum: str
    intersection: str
    asymptote: str
    marker_edge: str


LIGHT = Theme(
    name="light",
    background="#ffffff",
    plot_background="#ffffff",
    border="#cbd5e1",
    grid_major="#e2e8f0",
    grid_minor="#f1f5f9",
    axis="#334155",
    text="#0f172a",
    text_muted="#475569",
    legend_bg="#ffffff",
    legend_border="#cbd5e1",
    series=(
        "#2563eb", "#dc2626", "#059669", "#d97706",
        "#7c3aed", "#0891b2", "#db2777", "#65a30d",
    ),
    root="#dc2626",
    extremum="#1d4ed8",
    intersection="#7c3aed",
    asymptote="#94a3b8",
    marker_edge="#ffffff",
)

DARK = Theme(
    name="dark",
    background="#0f172a",
    plot_background="#111c34",
    border="#334155",
    grid_major="#1e293b",
    grid_minor="#172033",
    axis="#cbd5e1",
    text="#f1f5f9",
    text_muted="#94a3b8",
    legend_bg="#0f172a",
    legend_border="#334155",
    series=(
        "#60a5fa", "#f87171", "#34d399", "#fbbf24",
        "#a78bfa", "#22d3ee", "#f472b6", "#a3e635",
    ),
    root="#f87171",
    extremum="#60a5fa",
    intersection="#a78bfa",
    asymptote="#64748b",
    marker_edge="#0f172a",
)

_THEMES = {"light": LIGHT, "dark": DARK}


def get_theme(name: str = "light") -> Theme:
    key = (name or "light").lower()
    if key not in _THEMES:
        raise ValueError(f"unknown theme '{name}' (available: light, dark)")
    return _THEMES[key]


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    s = value.lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        raise ValueError(f"invalid colour {value!r}")
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
