"""Display-equation geometry: centring, tab stops and cell widths.

The classic editor's display style puts a centre tab stop at the middle of the text
width and a right tab stop at the right text edge, then lays the line out as
``TAB equation`` (unnumbered), ``TAB equation TAB number`` (right-numbered)
or ``number TAB equation`` (left-numbered).  The same geometry is computed
here from a section's page size, margins, gutter, columns and paragraph
indents, and from a table cell's width and cell margins.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from .units import round_half_away

#: ECMA-376 default cell left/right margin in twips (0.075 in).
DEFAULT_CELL_MARGIN_TWIPS = 108

#: Inside a table cell, tab stops are only added when the text area is wider
#: than half an inch (720 twips).
MIN_TABLE_TAB_WIDTH_TWIPS = 720


@dataclass(frozen=True)
class SectionGeometry:
    """Page and column geometry of a Word section, in twips."""

    page_width_twips: int = 12240
    page_height_twips: int = 15840
    margin_left_twips: int = 1440
    margin_right_twips: int = 1440
    margin_top_twips: int = 1440
    margin_bottom_twips: int = 1440
    gutter_twips: int = 0
    columns: int = 1
    column_space_twips: int = 720

    @property
    def usable_width_twips(self) -> int:
        """Page width minus both margins and the binding gutter."""
        return max(0, self.page_width_twips - self.margin_left_twips
                   - self.margin_right_twips - self.gutter_twips)

    @property
    def column_width_twips(self) -> int:
        """Width of one text column; remainder twips go to the first columns."""
        usable = self.usable_width_twips
        n = max(1, int(self.columns))
        if n == 1:
            return usable
        return max(0, (usable - (n - 1) * self.column_space_twips) // n)


@dataclass(frozen=True)
class DisplayGeometry:
    """Horizontal geometry available to one display-equation paragraph."""

    column_width_twips: int
    content_width_twips: int
    indent_left_twips: int
    indent_right_twips: int
    centre_twips: int
    right_twips: int
    min_tab_width_twips: int = MIN_TABLE_TAB_WIDTH_TWIPS

    @property
    def has_room_for_tabs(self) -> bool:
        return self.content_width_twips >= self.min_tab_width_twips

    def tab_stops(self) -> Tuple[Tuple[str, int], ...]:
        """Explicit ``w:tab`` stops for a display paragraph (empty if narrow)."""
        if not self.has_room_for_tabs:
            return ()
        return (("center", self.centre_twips), ("right", self.right_twips))

    def centre_offset_twips(self, width_twips: float) -> int:
        """Horizontal offset from the text area's left edge to centre a box."""
        return round_half_away((self.content_width_twips - float(width_twips)) / 2.0)

    def centre_x_twips(self, width_twips: float) -> int:
        """Absolute x of a centred box, measured from the left text margin."""
        return self.indent_left_twips + self.centre_offset_twips(width_twips)

    def fit_scale(self, width_twips: float) -> float:
        """Scale factor that keeps a box inside the text width."""
        if width_twips <= 0:
            return 1.0
        return min(1.0, self.content_width_twips / float(width_twips))


@dataclass(frozen=True)
class DisplayPlan:
    """Run order and tab stops for one display-equation line.

    ``runs`` tokens are ``"tab"``, ``"equation"``, ``"number"`` and
    ``"space"``; the writer replaces them with a ``w:tab`` run, the equation
    picture run, the number's field/text runs, and a literal space.
    """

    kind: str
    runs: Tuple[str, ...]
    tabs: Tuple[Tuple[str, int], ...]
    jc: Optional[str] = None
    narrow: bool = False


def display_geometry(section: SectionGeometry, *, indent_left_twips: int = 0,
                     indent_right_twips: int = 0,
                     min_tab_width_twips: int = MIN_TABLE_TAB_WIDTH_TWIPS) -> DisplayGeometry:
    """Compute centre and right tab stops for a paragraph in a section."""
    column = section.column_width_twips
    content = max(0, column - int(indent_left_twips) - int(indent_right_twips))
    left = int(indent_left_twips)
    centre = left + round_half_away(content / 2.0)
    right = left + content
    return DisplayGeometry(
        column_width_twips=column,
        content_width_twips=content,
        indent_left_twips=left,
        indent_right_twips=int(indent_right_twips),
        centre_twips=centre,
        right_twips=right,
        min_tab_width_twips=min_tab_width_twips,
    )


def table_cell_geometry(cell_width_twips: int, *,
                        cell_margin_left_twips: int = DEFAULT_CELL_MARGIN_TWIPS,
                        cell_margin_right_twips: int = DEFAULT_CELL_MARGIN_TWIPS,
                        indent_left_twips: int = 0,
                        indent_right_twips: int = 0,
                        min_tab_width_twips: int = MIN_TABLE_TAB_WIDTH_TWIPS) -> DisplayGeometry:
    """Tab-stop geometry for a display equation inside a table cell."""
    column = max(0, int(cell_width_twips) - int(cell_margin_left_twips)
                 - int(cell_margin_right_twips))
    content = max(0, column - int(indent_left_twips) - int(indent_right_twips))
    left = int(indent_left_twips)
    centre = left + round_half_away(content / 2.0)
    return DisplayGeometry(
        column_width_twips=column,
        content_width_twips=content,
        indent_left_twips=left,
        indent_right_twips=int(indent_right_twips),
        centre_twips=centre,
        right_twips=left + content,
        min_tab_width_twips=min_tab_width_twips,
    )


def display_plan(geometry: DisplayGeometry, *, numbered: bool = False,
                 side: str = "right", method: str = "tabs") -> DisplayPlan:
    """Return the run order and tab stops for a display equation.

    ``method="tabs"`` follows the centre/right tab layout, which works for
    numbered and unnumbered equations alike.  ``method="center"`` uses
    paragraph centring for an unnumbered equation and falls back to tabs as
    soon as a number is present.  Narrow table cells drop the tab stops and
    separate the number with a space.
    """
    if method not in ("tabs", "center"):
        raise ValueError("method must be 'tabs' or 'center'")
    if side not in ("left", "right"):
        raise ValueError("side must be 'left' or 'right'")
    if not geometry.has_room_for_tabs:
        if numbered:
            if side == "left":
                runs: Tuple[str, ...] = ("number", "space", "equation")
            else:
                runs = ("equation", "space", "number")
            return DisplayPlan(kind=f"{side}_number", runs=runs, tabs=(), jc=None, narrow=True)
        return DisplayPlan(kind="centre", runs=("equation",), tabs=(), jc="center", narrow=True)
    if method == "center" and not numbered:
        return DisplayPlan(kind="centre", runs=("equation",), tabs=(), jc="center", narrow=False)
    tabs = geometry.tab_stops()
    if not numbered:
        return DisplayPlan(kind="centre", runs=("tab", "equation"),
                           tabs=(("center", geometry.centre_twips),), jc=None, narrow=False)
    if side == "left":
        return DisplayPlan(kind="left_number", runs=("number", "tab", "equation"),
                           tabs=tabs, jc=None, narrow=False)
    return DisplayPlan(kind="right_number", runs=("tab", "equation", "tab", "number"),
                       tabs=tabs, jc=None, narrow=False)


def centre_offset_twips(container_width_twips: int, content_width_twips: int) -> int:
    """Offset that centres content horizontally in a container (twips)."""
    return round_half_away((container_width_twips - content_width_twips) / 2.0)


def centre_offset_emu(container_width_emu: int, content_width_emu: int) -> int:
    """Offset that centres content horizontally in a container (EMU)."""
    return round_half_away((container_width_emu - content_width_emu) / 2.0)


def fit_preserve_aspect(natural_width: int, natural_height: int,
                        max_width: int, max_height: int, *,
                        allow_upscale: bool = True) -> Tuple[int, int]:
    """Largest integer size that fits a box without changing its aspect ratio."""
    if natural_width <= 0 or natural_height <= 0:
        raise ValueError("natural size must be positive")
    if max_width <= 0 or max_height <= 0:
        return max(1, int(max_width)), max(1, int(max_height))
    scale = min(max_width / float(natural_width), max_height / float(natural_height))
    if not allow_upscale:
        scale = min(scale, 1.0)
    width = max(1, round_half_away(natural_width * scale))
    height = max(1, round_half_away(natural_height * scale))
    return width, height
