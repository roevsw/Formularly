"""Exact unit conversions and rounding for Word and PowerPoint typography.

Every length used by an equation object is defined from the same exact ratios:

   1 inch = 72 pt = 1440 twips = 2 half-points per pt = 914400 EMU
   1 pt   = 20 twips = 2 half-points = 12700 EMU
   1 twip = 635 EMU
   1 WMF placeable unit = 1/32 pt (when the placeable header declares 2304 units/inch)
   1 baseline record unit = 1/16 pt
   1 HIMETRIC unit = 1/100 mm = 360 EMU = 2540 per inch

Conversions use :class:`decimal.Decimal` so a value such as ``96.3`` pt is
converted without binary floating-point drift, and rounding is half away from
zero so negative run positions (lowered pictures) round symmetrically.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Union

Number = Union[int, float]

EMU_PER_INCH = 914400
EMU_PER_PT = 12700
TWIPS_PER_INCH = 1440
TWIPS_PER_PT = 20
HALFPOINTS_PER_PT = 2
POINTS_PER_INCH = 72
WMF_UNITS_PER_PT = 32
BASELINE_UNITS_PER_PT = 16
HIMETRIC_PER_INCH = 2540
EMU_PER_HIMETRIC = 360
EMU_PER_TWIP = 635


def _dec(value: Number) -> Decimal:
    """Decimal for a number, via its shortest decimal representation."""
    return Decimal(str(value))


def round_half_away(value: Number) -> int:
    """Round to the nearest integer with ties away from zero.

    This is what Word's layout expects for signed, half-point quantities such
    as ``w:position``; it is deliberately not Python's round-half-to-even.
    """
    return int(_dec(value).to_integral_value(rounding=ROUND_HALF_UP))


def pt_to_emu(pt: Number) -> int:
    """Points to English Metric Units (12700 EMU per point)."""
    return round_half_away(_dec(pt) * EMU_PER_PT)


def pt_to_twips(pt: Number) -> int:
    """Points to twentieths of a point (twips, 20 per point)."""
    return round_half_away(_dec(pt) * TWIPS_PER_PT)


def pt_to_halfpoints(pt: Number) -> int:
    """Points to half-points (the unit of ``w:position`` and ``w:sz``)."""
    return round_half_away(_dec(pt) * HALFPOINTS_PER_PT)


def pt_to_himetric(pt: Number) -> int:
    """Points to HIMETRIC units (0.01 mm), rounded to nearest."""
    return round_half_away(_dec(pt) * HIMETRIC_PER_INCH / POINTS_PER_INCH)


def emu_to_pt(emu: Number) -> float:
    return float(_dec(emu) / EMU_PER_PT)


def twips_to_pt(twips: Number) -> float:
    return float(_dec(twips) / TWIPS_PER_PT)


def halfpoints_to_pt(halfpoints: Number) -> float:
    return float(_dec(halfpoints) / HALFPOINTS_PER_PT)


def twips_to_emu(twips: Number) -> int:
    return int(_dec(twips) * EMU_PER_TWIP)


def emu_to_twips(emu: Number) -> int:
    return round_half_away(_dec(emu) / EMU_PER_TWIP)


def himetric_to_pt(himetric: Number) -> float:
    return float(_dec(himetric) * POINTS_PER_INCH / HIMETRIC_PER_INCH)


def format_pt(value: Number, places: int = 3) -> str:
    """Format a point size with up to ``places`` decimals and no trailing zeros."""
    text = f"{float(value):.{places}f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def vml_size_style(width_pt: Number, height_pt: Number, places: int = 3) -> str:
    """VML ``style`` value for a picture shape (``width:96pt;height:35pt``)."""
    return f"width:{format_pt(width_pt, places)}pt;height:{format_pt(height_pt, places)}pt"


def css_size_style(width_pt: Number, height_pt: Number, places: int = 3) -> str:
    """CSS-in-VML equivalent used by some producers (``width:96pt;...``)."""
    return vml_size_style(width_pt, height_pt, places)
