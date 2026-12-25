"""Equation geometry, baseline anchors and OOXML size conversions.

Layout engines describe an equation in em units relative to the math
baseline: ``width``, ``height`` above the baseline and ``depth`` below it.
Word and PowerPoint need integer sizes in EMU and twips, and Word needs the
inline picture lowered by its depth so that the picture's internal baseline
lands on the text baseline.  ``w:position`` is expressed in half-points, so
the depth is first padded to an exact half-point and the padding is added to
the picture canvas.  That makes the baseline error zero instead of the up to
0.25 pt error of rounding the position alone.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .units import (
    halfpoints_to_pt,
    pt_to_emu,
    pt_to_twips,
    round_half_away,
    vml_size_style,
)

#: Largest magnitude Word accepts for ``w:position`` (signed half-points).
W_POSITION_LIMIT_HALFPOINTS = 3168

#: Tolerance, in half-points, used when deciding whether a depth is already
#: on the half-point grid.  Avoids adding padding for float noise such as
#: ``0.49999999999999994``.
HALF_POINT_EPS = 1e-9


def _finite_nonnegative(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite, got {value!r}")
    if value < 0:
        raise ValueError(f"{name} must be non-negative, got {value!r}")
    return value


@dataclass(frozen=True)
class EmBox:
    """Picture box in em units relative to the math baseline.

    ``height_em`` is the distance from the baseline to the top edge of the
    picture (including any top padding); ``depth_em`` is the distance from
    the baseline to the bottom edge (including any bottom padding).
    """

    width_em: float
    height_em: float
    depth_em: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "width_em", _finite_nonnegative("width_em", self.width_em))
        object.__setattr__(self, "height_em", _finite_nonnegative("height_em", self.height_em))
        object.__setattr__(self, "depth_em", _finite_nonnegative("depth_em", self.depth_em))

    @property
    def ink_height_em(self) -> float:
        return self.height_em + self.depth_em

    def padded(
        self,
        *,
        left_em: float = 0.0,
        right_em: float = 0.0,
        top_em: float = 0.0,
        bottom_em: float = 0.0,
    ) -> "EmBox":
        """Return a box with transparent padding added around the ink."""
        return EmBox(
            self.width_em + (float(left_em) + float(right_em)),
            self.height_em + float(top_em),
            self.depth_em + float(bottom_em),
        )


def _numbers_from_layout(layout: Any) -> Tuple[float, float, float]:
    """Extract ``(width_em, height_em, depth_em)`` from a layout result.

    Accepts an :class:`EmBox`; a mapping with ``w/h/d`` (the shape returned
    by the browser layout engine) or ``width/height/depth`` (the shape
    returned by the Python renderer); an object with those attributes; or a
    three-item sequence.
    """
    if isinstance(layout, EmBox):
        return layout.width_em, layout.height_em, layout.depth_em
    if isinstance(layout, Mapping):
        for keys in (("w", "h", "d"), ("width", "height", "depth"),
                     ("width_em", "height_em", "depth_em")):
            if all(k in layout for k in keys):
                return (float(layout[keys[0]]), float(layout[keys[1]]), float(layout[keys[2]]))
    for names in (("w", "h", "d"), ("width", "height", "depth")):
        if all(hasattr(layout, n) for n in names):
            return tuple(float(getattr(layout, n)) for n in names)  # type: ignore[return-value]
    if isinstance(layout, Sequence) and not isinstance(layout, (str, bytes)) and len(layout) == 3:
        return float(layout[0]), float(layout[1]), float(layout[2])
    raise TypeError(
        "layout must expose w/h/d, width/height/depth, or be an (w, h, d) sequence"
    )


def picture_box_from_layout(
    layout: Any,
    *,
    pad_em: float = 0.0,
    left_pad_em: float = 0.0,
    right_pad_em: float = 0.0,
    top_pad_em: float = 0.0,
    bottom_pad_em: float = 0.0,
) -> EmBox:
    """Convert a layout result (ink box) to the rendered picture box.

    The browser renderer pads the SVG viewBox symmetrically by default
    (0.2 em on every side); pass ``pad_em=0.2`` for a uniform pad, or the
    per-side values.  The baseline distance from the picture bottom becomes
    ``depth + bottom padding``.
    """
    w, h, d = _numbers_from_layout(layout)
    uniform = float(pad_em)
    return EmBox(w, h, d).padded(
        left_em=uniform + left_pad_em, right_em=uniform + right_pad_em,
        top_em=uniform + top_pad_em, bottom_em=uniform + bottom_pad_em,
    )


@dataclass(frozen=True)
class EquationMetrics:
    """Absolute metrics of an equation picture at a font size."""

    box: EmBox
    font_size_pt: float = 12.0

    def __post_init__(self) -> None:
        if not isinstance(self.box, EmBox):
            object.__setattr__(self, "box", EmBox(*_numbers_from_layout(self.box)))
        size = float(self.font_size_pt)
        if not math.isfinite(size) or size <= 0:
            raise ValueError(f"font_size_pt must be positive, got {self.font_size_pt!r}")
        object.__setattr__(self, "font_size_pt", size)

    # -- constructors -----------------------------------------------------
    @classmethod
    def from_em(cls, width_em: float, height_em: float, depth_em: float,
                font_size_pt: float = 12.0) -> "EquationMetrics":
        return cls(EmBox(width_em, height_em, depth_em), font_size_pt)

    @classmethod
    def from_layout(cls, layout: Any, font_size_pt: float = 12.0, *,
                    pad_em: float = 0.0,
                    left_pad_em: float = 0.0, right_pad_em: float = 0.0,
                    top_pad_em: float = 0.0, bottom_pad_em: float = 0.0) -> "EquationMetrics":
        return cls(picture_box_from_layout(
            layout, pad_em=pad_em, left_pad_em=left_pad_em, right_pad_em=right_pad_em,
            top_pad_em=top_pad_em, bottom_pad_em=bottom_pad_em,
        ), font_size_pt)

    @classmethod
    def from_points(cls, width_pt: float, height_pt: float, depth_pt: float,
                    font_size_pt: float = 12.0) -> "EquationMetrics":
        """Metrics from absolute points: width, ascent above baseline, depth."""
        size = float(font_size_pt)
        if size <= 0:
            raise ValueError("font_size_pt must be positive")
        return cls(EmBox(float(width_pt) / size, float(height_pt) / size,
                         float(depth_pt) / size), size)

    @classmethod
    def from_picture_points(cls, width_pt: float, picture_height_pt: float,
                            depth_pt: float, font_size_pt: float = 12.0) -> "EquationMetrics":
        """Metrics from a picture: width, total height, baseline-to-bottom."""
        return cls.from_points(width_pt, float(picture_height_pt) - float(depth_pt),
                               depth_pt, font_size_pt)

    # -- absolute sizes ---------------------------------------------------
    @property
    def width_pt(self) -> float:
        return self.box.width_em * self.font_size_pt

    @property
    def height_pt(self) -> float:
        """Distance from the math baseline to the picture top."""
        return self.box.height_em * self.font_size_pt

    @property
    def depth_pt(self) -> float:
        """Distance from the math baseline to the picture bottom."""
        return self.box.depth_em * self.font_size_pt

    @property
    def ink_height_pt(self) -> float:
        return self.height_pt + self.depth_pt

    @property
    def ink_baseline_16ths(self) -> int:
        """Ink baseline distance above the picture bottom in 1/16 pt units."""
        return round_half_away(self.depth_pt * 16)

    def at_font_size(self, font_size_pt: float) -> "EquationMetrics":
        """Recompute at another size from the scale-free em box (no drift)."""
        return replace(self, font_size_pt=float(font_size_pt))

    def with_padding(self, *, left_em: float = 0.0, right_em: float = 0.0,
                     top_em: float = 0.0, bottom_em: float = 0.0) -> "EquationMetrics":
        return replace(self, box=self.box.padded(
            left_em=left_em, right_em=right_em, top_em=top_em, bottom_em=bottom_em))

    def to_dict(self) -> Dict[str, float]:
        return {
            "width_em": self.box.width_em,
            "height_em": self.box.height_em,
            "depth_em": self.box.depth_em,
            "font_size_pt": self.font_size_pt,
            "width_pt": self.width_pt,
            "height_pt": self.height_pt,
            "depth_pt": self.depth_pt,
            "ink_height_pt": self.ink_height_pt,
            "ink_baseline_16ths": self.ink_baseline_16ths,
        }


@dataclass(frozen=True)
class EquationAnchor:
    """Everything Word or PowerPoint needs to place and size one picture.

    The picture must contain ``pad_bottom_pt`` of transparent space below the
    ink.  Word then lowers the run by ``position_halfpoints`` half-points:
    the picture's internal math baseline lands exactly on the text baseline
    and ``residual_pt`` is zero.
    """

    width_pt: float
    height_pt: float          # baseline to picture top (ascent)
    depth_pt: float           # ink depth below the baseline
    font_size_pt: float
    quantize: str             # "ceil" (padding) or "nearest" (no padding)
    pad_bottom_pt: float
    position_halfpoints: int
    picture_height_pt: float
    width_emu: int
    height_emu: int
    dxa_orig: int
    dya_orig: int
    baseline_16ths: int

    # -- derived line and placement values --------------------------------
    @property
    def width_twips(self) -> int:
        return self.dxa_orig

    @property
    def picture_height_twips(self) -> int:
        return self.dya_orig

    @property
    def cx_emu(self) -> int:
        return self.width_emu

    @property
    def cy_emu(self) -> int:
        return self.height_emu

    @property
    def baseline_offset_pt(self) -> float:
        """Distance from the math baseline to the picture bottom."""
        return self.depth_pt + self.pad_bottom_pt

    @property
    def pad_bottom_em(self) -> float:
        return self.pad_bottom_pt / self.font_size_pt

    @property
    def position_pt(self) -> float:
        return halfpoints_to_pt(self.position_halfpoints)

    @property
    def descent_pt(self) -> float:
        """Line descent contributed by the lowered picture."""
        return max(0.0, -halfpoints_to_pt(self.position_halfpoints))

    @property
    def ascent_pt(self) -> float:
        """Line ascent contributed by the picture."""
        return self.picture_height_pt - self.descent_pt

    @property
    def residual_pt(self) -> float:
        """Signed baseline error: positive raises the ink, negative lowers it.

        Zero for ``quantize="ceil"`` because the padding fills the half-point
        grid exactly; within +/-0.25 pt for ``quantize="nearest"``.
        """
        return self.baseline_offset_pt + halfpoints_to_pt(self.position_halfpoints)

    @property
    def exact_baseline(self) -> bool:
        return abs(self.residual_pt) <= 1e-9

    def extra_line_growth_pt(self, text_ascent_pt: float, text_descent_pt: float) -> float:
        """How much a text line grows when this picture sits in it."""
        return (max(0.0, self.ascent_pt - float(text_ascent_pt))
                + max(0.0, self.descent_pt - float(text_descent_pt)))

    def vml_style(self, places: int = 3) -> str:
        return vml_size_style(self.width_pt, self.picture_height_pt, places)

    def png_size_px(self, dpi: int) -> Tuple[int, int]:
        """Pixel size of a raster fallback that fills the picture extents."""
        w = max(1, round_half_away(self.width_pt / 72.0 * dpi))
        h = max(1, round_half_away(self.picture_height_pt / 72.0 * dpi))
        return w, h

    def w_attributes(self) -> Dict[str, str]:
        """Attribute values for ``w:object`` and ``w:rPr/w:position``."""
        return {
            "position": str(self.position_halfpoints),
            "dxaOrig": str(self.dxa_orig),
            "dyaOrig": str(self.dya_orig),
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "width_pt": self.width_pt,
            "height_pt": self.height_pt,
            "depth_pt": self.depth_pt,
            "font_size_pt": self.font_size_pt,
            "quantize": self.quantize,
            "pad_bottom_pt": self.pad_bottom_pt,
            "pad_bottom_em": self.pad_bottom_em,
            "position_halfpoints": self.position_halfpoints,
            "position_pt": self.position_pt,
            "picture_height_pt": self.picture_height_pt,
            "width_emu": self.width_emu,
            "height_emu": self.height_emu,
            "dxa_orig": self.dxa_orig,
            "dya_orig": self.dya_orig,
            "baseline_16ths": self.baseline_16ths,
            "baseline_offset_pt": self.baseline_offset_pt,
            "residual_pt": self.residual_pt,
            "ascent_pt": self.ascent_pt,
            "descent_pt": self.descent_pt,
            "exact_baseline": self.exact_baseline,
            "vml_style": self.vml_style(),
        }


def half_point_quantities(depth_pt: float, quantize: str = "ceil") -> Tuple[int, float]:
    """Return ``(k, pad_pt)`` with ``depth_pt + pad_pt == k / 2``.

    ``quantize="ceil"`` rounds the depth up to the next half-point and
    returns the bottom padding that fills the difference (zero when the
    depth already lies on the grid).  ``quantize="nearest"`` returns the
    nearest half-point with no padding; the caller then accepts a residual of
    up to 0.25 pt available from :attr:`EquationAnchor.residual_pt`.
    """
    depth_pt = _finite_nonnegative("depth_pt", depth_pt)
    doubled = depth_pt * 2.0
    if quantize == "ceil":
        k = int(math.ceil(doubled - HALF_POINT_EPS))
        k = max(0, k)
        pad = k / 2.0 - depth_pt
        if pad < 0:
            # Only possible within the float tolerance; treat as on-grid.
            pad = 0.0
        return k, pad
    if quantize == "nearest":
        k = round_half_away(doubled)
        return max(0, k), 0.0
    raise ValueError("quantize must be 'ceil' or 'nearest'")


def compute_anchor(metrics: EquationMetrics, *, quantize: str = "ceil") -> EquationAnchor:
    """Compute OOXML sizes and the inline baseline position for a picture."""
    if not isinstance(metrics, EquationMetrics):
        metrics = EquationMetrics(metrics)  # type: ignore[arg-type]
    depth_pt = metrics.depth_pt
    k, pad = half_point_quantities(depth_pt, quantize)
    position_halfpoints = -k
    picture_height_pt = metrics.height_pt + depth_pt + pad
    baseline_offset = depth_pt + pad
    baseline_16ths = round_half_away(baseline_offset * 16)
    return EquationAnchor(
        width_pt=metrics.width_pt,
        height_pt=metrics.height_pt,
        depth_pt=depth_pt,
        font_size_pt=metrics.font_size_pt,
        quantize=quantize,
        pad_bottom_pt=pad,
        position_halfpoints=position_halfpoints,
        picture_height_pt=picture_height_pt,
        width_emu=pt_to_emu(metrics.width_pt),
        height_emu=pt_to_emu(picture_height_pt),
        dxa_orig=pt_to_twips(metrics.width_pt),
        dya_orig=pt_to_twips(picture_height_pt),
        baseline_16ths=baseline_16ths,
    )


def anchor_from_layout(layout: Any, font_size_pt: float = 12.0, *,
                       pad_em: float = 0.0,
                       left_pad_em: float = 0.0, right_pad_em: float = 0.0,
                       top_pad_em: float = 0.0, bottom_pad_em: float = 0.0,
                       quantize: str = "ceil") -> EquationAnchor:
    """Convenience: layout result in em -> :class:`EquationAnchor`."""
    metrics = EquationMetrics.from_layout(
        layout, font_size_pt, pad_em=pad_em, left_pad_em=left_pad_em,
        right_pad_em=right_pad_em, top_pad_em=top_pad_em, bottom_pad_em=bottom_pad_em,
    )
    return compute_anchor(metrics, quantize=quantize)


def anchor_from_rendered_equation(rendered: Any, *, padding_em: float = 0.0,
                                  quantize: str = "ceil") -> EquationAnchor:
    """Anchor for an ``eqrender.render.RenderedEquation`` (or similar record).

    ``RenderedEquation`` stores the picture width in ``width_em`` and the
    total picture height (ascent + depth, including any vertical padding) in
    ``height_em``, while ``depth_em`` is the layout depth before padding.
    Passing the renderer's ``padding_em`` recovers the picture's baseline
    distance: ``depth_em + padding_em``.
    """
    font_size_pt = float(getattr(rendered, "font_size_pt"))
    width_em = float(getattr(rendered, "width_em"))
    total_height_em = float(getattr(rendered, "height_em"))
    depth_em = float(getattr(rendered, "depth_em")) + float(padding_em)
    height_em = total_height_em - depth_em
    if height_em < -1e-9:
        raise ValueError("rendered equation height is smaller than its depth")
    return compute_anchor(
        EquationMetrics(EmBox(width_em, max(0.0, height_em), depth_em), font_size_pt),
        quantize=quantize,
    )


def anchor_from_points(width_pt: float, height_pt: float, depth_pt: float,
                       font_size_pt: float = 12.0, *,
                       quantize: str = "ceil") -> EquationAnchor:
    """Convenience: absolute point sizes -> :class:`EquationAnchor`."""
    return compute_anchor(
        EquationMetrics.from_points(width_pt, height_pt, depth_pt, font_size_pt),
        quantize=quantize,
    )


def position_for_baseline(depth_pt: float) -> int:
    """Nearest ``w:position`` half-points for an unpadded picture depth."""
    k = round_half_away(float(depth_pt) * 2.0)
    return -max(0, k)


def validate_anchor(anchor: EquationAnchor, metrics: Optional[EquationMetrics] = None, *,
                    tolerance_pt: float = 1e-6) -> List[str]:
    """Return a list of consistency problems (empty when the anchor is sound)."""
    issues: List[str] = []
    if anchor.width_pt < 0 or anchor.height_pt < 0 or anchor.depth_pt < 0:
        issues.append("negative extent")
    if not math.isfinite(anchor.width_pt) or not math.isfinite(anchor.picture_height_pt):
        issues.append("non-finite extent")
    if anchor.font_size_pt <= 0:
        issues.append("font size must be positive")
    if anchor.pad_bottom_pt < 0:
        issues.append("negative bottom padding")
    if anchor.width_emu != pt_to_emu(anchor.width_pt):
        issues.append("width EMU does not match width points")
    if anchor.height_emu != pt_to_emu(anchor.picture_height_pt):
        issues.append("height EMU does not match picture height points")
    if anchor.dxa_orig != pt_to_twips(anchor.width_pt):
        issues.append("dxaOrig does not match width points")
    if anchor.dya_orig != pt_to_twips(anchor.picture_height_pt):
        issues.append("dyaOrig does not match picture height points")
    expected = round_half_away((anchor.depth_pt + anchor.pad_bottom_pt) * 16)
    if abs(anchor.baseline_16ths - expected) > 1:
        issues.append("baseline record does not match picture geometry")
    if not -W_POSITION_LIMIT_HALFPOINTS <= anchor.position_halfpoints <= W_POSITION_LIMIT_HALFPOINTS:
        issues.append("w:position outside the signed half-point range")
    if anchor.quantize == "ceil":
        if abs(anchor.residual_pt) > tolerance_pt:
            issues.append(f"baseline residual {anchor.residual_pt:.6f} pt is not zero")
        if abs(anchor.baseline_offset_pt + halfpoints_to_pt(anchor.position_halfpoints)) > tolerance_pt:
            issues.append("padded depth does not equal the lowered position")
    elif anchor.quantize == "nearest":
        if abs(anchor.residual_pt) > 0.25 + tolerance_pt:
            issues.append("baseline residual exceeds half a half-point")
    else:
        issues.append(f"unknown quantization mode {anchor.quantize!r}")
    if metrics is not None:
        if abs(anchor.width_pt - metrics.width_pt) > tolerance_pt:
            issues.append("width differs from metrics")
        if abs(anchor.height_pt - metrics.height_pt) > tolerance_pt:
            issues.append("ascent differs from metrics")
        if abs(anchor.depth_pt - metrics.depth_pt) > tolerance_pt:
            issues.append("depth differs from metrics")
        if abs(anchor.font_size_pt - metrics.font_size_pt) > tolerance_pt:
            issues.append("font size differs from metrics")
    return issues
