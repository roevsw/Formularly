"""Identity grammar, unit conversion and anchor geometry for equation objects.

The numbers here are the ones written into the document XML:

* Word lowers an inline run with ``w:position`` in half-points (negative
  lowers), and records the original size in ``w:dxaOrig``/``w:dyaOrig`` twips
  and the displayed size in EMU (DrawingML) or points (VML);
* PowerPoint places a picture with ``a:off``/``a:ext`` in EMU;
* a numbered display equation uses a centre tab at half the text width and a
  right tab at the right margin (or the cell width inside a table).

Keeping the arithmetic in one module means writers and validators cannot drift
apart by a rounding step.
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from . import constants as C
from .model import render_derivations, round_half_up

# Anchor profiles a writer can choose.
WORD_INLINE_OLE = "word.inline.ole"
WORD_INLINE_DRAWING = "word.inline.drawing"
WORD_DISPLAY = "word.display"
PPT_PICTURE = "powerpoint.picture"
PPT_OLE = "powerpoint.ole"

ALL_ANCHOR_KINDS = (WORD_INLINE_OLE, WORD_INLINE_DRAWING, WORD_DISPLAY, PPT_PICTURE, PPT_OLE)


# ---------------------------------------------------------------------------
# Identity
# ---------------------------------------------------------------------------

def tag_for(eq_id: str) -> str:
    if not isinstance(eq_id, str) or not C.ID_RE.match(eq_id):
        raise ValueError(f"invalid equation id {eq_id!r}")
    return C.TAG_PREFIX + eq_id


def parse_tag(value: Optional[str]) -> Optional[Tuple[str, bool]]:
    """Return ``(id, is_legacy)`` for a content-control tag, else ``None``."""
    if not isinstance(value, str):
        return None
    match = C.TAG_RE.match(value)
    if match:
        return match.group(1), False
    match = C.LEGACY_TAG_RE.match(value)
    if match:
        return match.group(1), True
    return None


def bookmark_for(eq_id: str, *, numbered: bool = False) -> str:
    if not isinstance(eq_id, str) or not C.ID_RE.match(eq_id):
        raise ValueError(f"invalid equation id {eq_id!r}")
    prefix = C.NUMBER_BOOKMARK_PREFIX if numbered else C.BOOKMARK_PREFIX
    return (prefix + eq_id[3:])[:C.MAX_BOOKMARK_LENGTH]


def parse_bookmark(name: Optional[str]) -> Optional[Tuple[str, bool]]:
    """Return ``(id, numbered)`` for one of our bookmarks, else ``None``."""
    if not isinstance(name, str):
        return None
    for prefix, numbered in ((C.NUMBER_BOOKMARK_PREFIX, True), (C.BOOKMARK_PREFIX, False)):
        if name.startswith(prefix):
            core = name[len(prefix):]
            candidate = "eq_" + core
            if C.ID_RE.match(candidate):
                return candidate, numbered
    return None


def shape_name(eq_id: str) -> str:
    if not isinstance(eq_id, str) or not C.ID_RE.match(eq_id):
        raise ValueError(f"invalid equation id {eq_id!r}")
    return C.SHAPE_NAME_PREFIX + eq_id


def parse_shape_name(name: Optional[str]) -> Optional[str]:
    if isinstance(name, str) and name.startswith(C.SHAPE_NAME_PREFIX):
        candidate = name[len(C.SHAPE_NAME_PREFIX):].strip()
        if C.ID_RE.match(candidate):
            return candidate
    return None


# ---------------------------------------------------------------------------
# Units and formatting
# ---------------------------------------------------------------------------

def format_pt(value: float) -> str:
    """Format a point value with up to two decimals and no trailing zeros."""
    text = f"{float(value):.2f}".rstrip("0").rstrip(".")
    return text or "0"


def vml_style(width_pt: float, height_pt: float) -> str:
    return f"width:{format_pt(width_pt)}pt;height:{format_pt(height_pt)}pt"


def pt_to_twips(value_pt: float) -> int:
    return round_half_up(float(value_pt) * C.TWIPS_PER_PT)


def twips_to_emu(value_twips: float) -> int:
    return round_half_up(float(value_twips) * C.EMU_PER_TWIP)


def pt_to_emu(value_pt: float) -> int:
    return round_half_up(float(value_pt) * C.EMU_PER_PT)


def emu_to_pt(value_emu: float) -> float:
    return float(value_emu) / C.EMU_PER_PT


def baseline_half_points(depth_pt: float) -> int:
    """``w:position`` for an inline run whose picture has ``depth_pt`` below the baseline."""
    return -round_half_up(float(depth_pt) * C.HALF_POINTS_PER_PT)


# ---------------------------------------------------------------------------
# Display geometry
# ---------------------------------------------------------------------------

def text_width_twips(page_width_twips: Optional[int] = None,
                     margin_left_twips: Optional[int] = None,
                     margin_right_twips: Optional[int] = None) -> int:
    page = int(page_width_twips if page_width_twips is not None else C.DEFAULT_PAGE_WIDTH_TWIPS)
    left = int(margin_left_twips if margin_left_twips is not None else C.DEFAULT_MARGIN_TWIPS)
    right = int(margin_right_twips if margin_right_twips is not None else C.DEFAULT_MARGIN_TWIPS)
    return max(C.MIN_TEXT_WIDTH_TWIPS, page - left - right)


def tab_positions(content_width_twips: int) -> Tuple[int, int]:
    """Centre and right tab stops for a display equation paragraph."""
    width = int(content_width_twips)
    return width // 2, width


def cell_text_width_twips(cell_width_twips: int, margin_left_twips: int = 108,
                          margin_right_twips: int = 108) -> Optional[int]:
    """Usable width inside a table cell, or ``None`` when the cell is too narrow."""
    width = int(cell_width_twips) - int(margin_left_twips) - int(margin_right_twips)
    if width < 720:  # half an inch: a numbered equation cannot be laid out
        return None
    return width


# ---------------------------------------------------------------------------
# Anchor expectations
# ---------------------------------------------------------------------------

def anchor_numbers(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Every number an anchor must agree with for ``payload``."""
    render = payload.get("render") if isinstance(payload, dict) else None
    if not isinstance(render, dict):
        raise ValueError("payload has no render record")
    derived = render_derivations(render)
    if not derived:
        raise ValueError("payload render record lacks point measurements")
    width_pt = float(render["width_pt"])
    height_pt = float(render["height_pt"])
    depth_pt = float(render["depth_pt"])
    return {
        "width_pt": width_pt,
        "height_pt": height_pt,
        "depth_pt": depth_pt,
        "position_half_points": derived["baseline_half_points"],
        "dxa_orig": derived["width_twips"],
        "dya_orig": derived["height_twips"],
        "depth_twips": derived["depth_twips"],
        "extent_cx": derived["width_emu"],
        "extent_cy": derived["height_emu"],
        "depth_emu": derived["depth_emu"],
        "pixel_width": derived["pixel_width"],
        "pixel_height": derived["pixel_height"],
        "vml_style": vml_style(width_pt, height_pt),
    }


def expected_anchor(payload: Dict[str, Any], anchor_kind: str, *,
                    content_width_twips: Optional[int] = None) -> Dict[str, Any]:
    """Describe the XML values a writer must emit for one anchor profile."""
    if anchor_kind not in ALL_ANCHOR_KINDS:
        raise ValueError(f"unknown anchor kind {anchor_kind!r}")
    numbers = anchor_numbers(payload)
    kind = payload.get("kind", "display")
    out: Dict[str, Any] = {"anchor_kind": anchor_kind, "equation_kind": kind, **numbers}
    if anchor_kind in (WORD_INLINE_OLE, WORD_INLINE_DRAWING):
        if kind != "inline":
            raise ValueError("inline anchor profile used for a display equation")
        out["position_half_points"] = numbers["position_half_points"]
        out["tag"] = tag_for(payload["id"])
        out["bookmark"] = bookmark_for(payload["id"])
    elif anchor_kind == WORD_DISPLAY:
        out["position_half_points"] = 0
        out["tag"] = tag_for(payload["id"])
        out["bookmark"] = bookmark_for(payload["id"])
        numbering = payload.get("numbering") or {}
        if numbering.get("enabled") or numbering.get("template"):
            out["number_bookmark"] = numbering.get("bookmark") or bookmark_for(payload["id"], numbered=True)
            centre, right = tab_positions(content_width_twips or text_width_twips())
            out["tab_center_twips"] = centre
            out["tab_right_twips"] = right
            out["seq_name"] = numbering.get("seq_name") or numbering.get("seq") or "Equation"
    elif anchor_kind in (PPT_PICTURE, PPT_OLE):
        out["shape_name"] = shape_name(payload["id"])
        out["extent_cx"] = numbers["extent_cx"]
        out["extent_cy"] = numbers["extent_cy"]
        out["tag"] = tag_for(payload["id"])
    return out


def same_anchor_value(have: Optional[int], want: Optional[int], *, tolerance: int = 0) -> bool:
    if have is None or want is None:
        return have is None and want is None
    return abs(int(have) - int(want)) <= tolerance
