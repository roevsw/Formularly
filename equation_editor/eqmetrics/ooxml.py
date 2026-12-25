"""Read WordprocessingML geometry with the standard library only.

The helpers accept ``xml.etree.ElementTree`` elements produced from any
``document.xml``/``styles.xml`` and match elements and attributes by local
name, so the namespace prefix used by the producer does not matter.  They
never modify the tree; writers use the returned geometry and the attribute
dictionaries in :mod:`eqmetrics.metrics`.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Iterable, List, Optional, Tuple

from .display import (
    DEFAULT_CELL_MARGIN_TWIPS,
    MIN_TABLE_TAB_WIDTH_TWIPS,
    DisplayGeometry,
    SectionGeometry,
    display_geometry,
    table_cell_geometry,
)
from .metrics import EquationAnchor, anchor_from_layout


def local_name(tag: str) -> str:
    """Local part of a Clark-notation or prefixed tag name."""
    if not isinstance(tag, str):
        return ""
    if tag.startswith("{"):
        return tag.rsplit("}", 1)[-1]
    return tag.rsplit(":", 1)[-1]


def attr(element: Optional[ET.Element], name: str, default: Optional[str] = None) -> Optional[str]:
    """Attribute by local name, ignoring the namespace."""
    if element is None:
        return default
    for key, value in element.attrib.items():
        if local_name(key) == name:
            return value
    return default


def int_attr(element: Optional[ET.Element], name: str, default: Optional[int] = None) -> Optional[int]:
    raw = attr(element, name)
    if raw is None:
        return default
    try:
        return int(round(float(raw)))
    except (TypeError, ValueError):
        return default


def child(element: Optional[ET.Element], name: str) -> Optional[ET.Element]:
    if element is None:
        return None
    for item in element:
        if local_name(item.tag) == name:
            return item
    return None


def children(element: Optional[ET.Element], name: str) -> List[ET.Element]:
    if element is None:
        return []
    return [item for item in element if local_name(item.tag) == name]


def find_path(element: Optional[ET.Element], *names: str) -> Optional[ET.Element]:
    current = element
    for name in names:
        current = child(current, name)
        if current is None:
            return None
    return current


def iter_local(root: ET.Element, name: str) -> Iterable[ET.Element]:
    for item in root.iter():
        if local_name(item.tag) == name:
            yield item


def parse_xml(data) -> ET.Element:
    """Parse document XML bytes or text into an element tree root."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    return ET.fromstring(data)


# ---------------------------------------------------------------------------
# Sections and paragraphs
# ---------------------------------------------------------------------------
def section_geometry_from_sectpr(sectpr: Optional[ET.Element]) -> SectionGeometry:
    """Read page size, margins, gutter and columns from ``w:sectPr``."""
    defaults = SectionGeometry()
    if sectpr is None:
        return defaults
    pg_sz = child(sectpr, "pgSz")
    pg_mar = child(sectpr, "pgMar")
    cols = child(sectpr, "cols")
    page_w = int_attr(pg_sz, "w", defaults.page_width_twips) or defaults.page_width_twips
    page_h = int_attr(pg_sz, "h", defaults.page_height_twips) or defaults.page_height_twips
    left = int_attr(pg_mar, "left", defaults.margin_left_twips)
    right = int_attr(pg_mar, "right", defaults.margin_right_twips)
    top = int_attr(pg_mar, "top", defaults.margin_top_twips)
    bottom = int_attr(pg_mar, "bottom", defaults.margin_bottom_twips)
    gutter = int_attr(pg_mar, "gutter", defaults.gutter_twips)
    columns = int_attr(cols, "num", defaults.columns) or defaults.columns
    space = int_attr(cols, "space", defaults.column_space_twips)
    if space is None:
        space = defaults.column_space_twips
    return SectionGeometry(
        page_width_twips=page_w,
        page_height_twips=page_h,
        margin_left_twips=int(left if left is not None else defaults.margin_left_twips),
        margin_right_twips=int(right if right is not None else defaults.margin_right_twips),
        margin_top_twips=int(top if top is not None else defaults.margin_top_twips),
        margin_bottom_twips=int(bottom if bottom is not None else defaults.margin_bottom_twips),
        gutter_twips=int(gutter or 0),
        columns=max(1, columns),
        column_space_twips=int(space),
    )


def paragraph_indents_twips(paragraph: Optional[ET.Element]) -> Tuple[int, int]:
    """Left and right paragraph indents from ``w:pPr/w:ind`` in twips."""
    ind = find_path(paragraph, "pPr", "ind")
    left = int_attr(ind, "left")
    if left is None:
        left = int_attr(ind, "start")
    right = int_attr(ind, "right")
    if right is None:
        right = int_attr(ind, "end")
    return int(left or 0), int(right or 0)


def document_sectpr(root: ET.Element, paragraph: Optional[ET.Element] = None) -> Optional[ET.Element]:
    """Section properties for a paragraph, or the body's final section."""
    if paragraph is not None:
        own = find_path(paragraph, "pPr", "sectPr")
        if own is not None:
            return own
    # Body-level sectPr is the last direct child of w:body.
    body = child(root, "body")
    if body is None:
        body = root
    found = None
    for item in body:
        if local_name(item.tag) == "sectPr":
            found = item
    if found is not None:
        return found
    return next(iter_local(root, "sectPr"), None)


def display_geometry_from_document(root: ET.Element, *,
                                   paragraph: Optional[ET.Element] = None,
                                   min_tab_width_twips: int = MIN_TABLE_TAB_WIDTH_TWIPS
                                   ) -> DisplayGeometry:
    """Display-equation geometry for a paragraph in ``w:document``."""
    sectpr = document_sectpr(root, paragraph)
    section = section_geometry_from_sectpr(sectpr)
    left, right = paragraph_indents_twips(paragraph)
    return display_geometry(section, indent_left_twips=left, indent_right_twips=right,
                            min_tab_width_twips=min_tab_width_twips)


# ---------------------------------------------------------------------------
# Font size resolution
# ---------------------------------------------------------------------------
def resolve_font_size_pt(run_sz_halfpoints: Optional[int] = None,
                         paragraph_style_sz_halfpoints: Optional[int] = None,
                         default_sz_halfpoints: Optional[int] = None,
                         fallback_pt: float = 11.0) -> float:
    """First positive half-point size in run, style, document-default order."""
    for value in (run_sz_halfpoints, paragraph_style_sz_halfpoints, default_sz_halfpoints):
        if value is not None and int(value) > 0:
            return int(value) / 2.0
    return float(fallback_pt)


def _style_by_id(styles_root: Optional[ET.Element], style_id: Optional[str]) -> Optional[ET.Element]:
    if styles_root is None or not style_id:
        return None
    for style in children(styles_root, "style"):
        if attr(style, "styleId") == style_id:
            return style
    return None


def _default_paragraph_style(styles_root: Optional[ET.Element]) -> Optional[ET.Element]:
    for style in children(styles_root, "style"):
        if attr(style, "type") in (None, "paragraph") and attr(style, "default") in ("1", "true", "on"):
            return style
    return None


def _style_size_halfpoints(styles_root: Optional[ET.Element], style: Optional[ET.Element]) -> Optional[int]:
    """Font size defined by a style or its ``basedOn`` chain."""
    seen = set()
    current = style
    while current is not None:
        size = int_attr(find_path(current, "rPr", "sz"), "val")
        if size is not None and size > 0:
            return size
        style_id = attr(current, "styleId")
        if style_id in seen:
            break
        seen.add(style_id or "")
        based = attr(child(current, "basedOn"), "val")
        current = _style_by_id(styles_root, based) if based else None
    return None


def run_font_size_pt(run: Optional[ET.Element] = None,
                     paragraph: Optional[ET.Element] = None,
                     styles: Optional[ET.Element] = None,
                     doc_defaults: Optional[ET.Element] = None,
                     fallback_pt: float = 11.0) -> float:
    """Effective font size for a run, following the Word style cascade.

    Order: run ``w:sz`` -> paragraph mark/run properties ``w:sz`` ->
    paragraph style (following ``w:basedOn``) -> ``w:docDefaults`` ->
    ``fallback_pt``.
    """
    if run is not None:
        size = int_attr(find_path(run, "rPr", "sz"), "val")
        if size is not None and size > 0:
            return size / 2.0
    paragraph_style = None
    if paragraph is not None:
        size = int_attr(find_path(paragraph, "pPr", "rPr", "sz"), "val")
        if size is not None and size > 0:
            return size / 2.0
        style_id = attr(find_path(paragraph, "pPr", "pStyle"), "val")
        paragraph_style = _style_by_id(styles, style_id)
        if paragraph_style is None:
            paragraph_style = _default_paragraph_style(styles)
    elif styles is not None:
        paragraph_style = _default_paragraph_style(styles)
    style_size = _style_size_halfpoints(styles, paragraph_style)
    defaults_size = None
    if styles is not None and doc_defaults is None:
        doc_defaults = child(styles, "docDefaults")
    if doc_defaults is not None:
        defaults_size = int_attr(find_path(doc_defaults, "rPrDefault", "rPr", "sz"), "val")
    return resolve_font_size_pt(None, style_size, defaults_size, fallback_pt)


def inline_anchor_from_run(layout, run: Optional[ET.Element] = None,
                           paragraph: Optional[ET.Element] = None,
                           styles: Optional[ET.Element] = None,
                           doc_defaults: Optional[ET.Element] = None,
                           fallback_pt: float = 11.0, *,
                           quantize: str = "ceil",
                           **padding_em) -> EquationAnchor:
    """Anchor a layout box at the effective font size of a run.

    Combines :func:`run_font_size_pt` with :func:`anchor_from_layout`;
    ``padding_em`` keywords (``pad_em``, ``left_pad_em`` ...) are passed
    through as renderer padding.
    """
    size = run_font_size_pt(run=run, paragraph=paragraph, styles=styles,
                            doc_defaults=doc_defaults, fallback_pt=fallback_pt)
    return anchor_from_layout(layout, size, quantize=quantize, **padding_em)


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------
def table_cell_width_twips(tc: ET.Element, grid_cols: Optional[Iterable[int]] = None,
                           start_col: int = 0) -> int:
    """Width of a table cell in twips from ``w:tcW`` or the column grid."""
    tcpr = child(tc, "tcPr")
    tc_w = child(tcpr, "tcW")
    width_type = attr(tc_w, "type")
    value = int_attr(tc_w, "w")
    if value is not None and value > 0 and width_type in (None, "dxa"):
        return int(value)
    cols = [int(c) for c in (grid_cols or [])]
    span = int_attr(child(tcpr, "gridSpan"), "val", 1) or 1
    if cols:
        start = max(0, min(int(start_col), len(cols) - 1))
        total = sum(cols[start:start + span])
        if total > 0:
            return total
        return sum(cols[:span])
    return int(value or 0)


def _margin_pair(container: Optional[ET.Element]) -> Tuple[Optional[int], Optional[int]]:
    if container is None:
        return None, None
    left = int_attr(child(container, "left"), "w")
    if left is None:
        left = int_attr(child(container, "start"), "w")
    right = int_attr(child(container, "right"), "w")
    if right is None:
        right = int_attr(child(container, "end"), "w")
    return left, right


def table_cell_margins_twips(tc: Optional[ET.Element] = None,
                             tbl: Optional[ET.Element] = None) -> Tuple[int, int]:
    """Left/right cell margins: cell ``w:tcMar`` -> table ``w:tblCellMar`` -> 108."""
    left = right = None
    if tc is not None:
        left, right = _margin_pair(child(child(tc, "tcPr"), "tcMar"))
    if (left is None or right is None) and tbl is not None:
        tbl_left, tbl_right = _margin_pair(child(child(tbl, "tblPr"), "tblCellMar"))
        left = tbl_left if left is None else left
        right = tbl_right if right is None else right
    return (int(left) if left is not None else DEFAULT_CELL_MARGIN_TWIPS,
            int(right) if right is not None else DEFAULT_CELL_MARGIN_TWIPS)


def table_cell_geometry_from_xml(tc: ET.Element, tbl: Optional[ET.Element] = None,
                                 grid_cols: Optional[Iterable[int]] = None,
                                 start_col: int = 0,
                                 indent_left_twips: int = 0,
                                 indent_right_twips: int = 0,
                                 min_tab_width_twips: int = MIN_TABLE_TAB_WIDTH_TWIPS
                                 ) -> DisplayGeometry:
    """Display geometry for a paragraph inside a table cell."""
    width = table_cell_width_twips(tc, grid_cols, start_col)
    margin_left, margin_right = table_cell_margins_twips(tc, tbl)
    return table_cell_geometry(
        width,
        cell_margin_left_twips=margin_left,
        cell_margin_right_twips=margin_right,
        indent_left_twips=indent_left_twips,
        indent_right_twips=indent_right_twips,
        min_tab_width_twips=min_tab_width_twips,
    )


# ---------------------------------------------------------------------------
# Writer values
# ---------------------------------------------------------------------------
def w_position_val(anchor: EquationAnchor) -> str:
    """``w:position/@w:val`` for an inline equation run."""
    return str(anchor.position_halfpoints)


def w_object_attrs(anchor: EquationAnchor) -> dict:
    """``w:dxaOrig``/``w:dyaOrig`` for a ``w:object`` wrapper."""
    return {"dxaOrig": str(anchor.dxa_orig), "dyaOrig": str(anchor.dya_orig)}


def drawing_extent_attrs(anchor: EquationAnchor) -> dict:
    """``cx``/``cy`` for ``wp:extent`` or ``a:ext`` (EMU)."""
    return {"cx": str(anchor.width_emu), "cy": str(anchor.height_emu)}
