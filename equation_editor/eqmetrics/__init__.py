"""Equation typography metrics for Formularly equation objects.

Public API
----------
Units:
    ``EMU_PER_PT``, ``TWIPS_PER_PT``, ``HALFPOINTS_PER_PT``,
    ``round_half_away``, ``pt_to_emu``, ``pt_to_twips``, ``pt_to_halfpoints``,
    ``format_pt``, ``vml_size_style``
Geometry and baseline anchors:
    ``EmBox``, ``EquationMetrics``, ``EquationAnchor``,
    ``picture_box_from_layout``, ``compute_anchor``, ``anchor_from_layout``,
    ``anchor_from_points``, ``position_for_baseline``, ``validate_anchor``
Display layout:
    ``SectionGeometry``, ``DisplayGeometry``, ``DisplayPlan``,
    ``display_geometry``, ``table_cell_geometry``, ``display_plan``,
    ``centre_offset_twips``, ``centre_offset_emu``, ``fit_preserve_aspect``
WordprocessingML readers:
    ``ooxml.section_geometry_from_sectpr``, ``ooxml.display_geometry_from_document``,
    ``ooxml.paragraph_indents_twips``, ``ooxml.run_font_size_pt``,
    ``ooxml.inline_anchor_from_run``, ``ooxml.table_cell_width_twips``,
    ``ooxml.table_cell_geometry_from_xml``
"""
from .units import (  # noqa: F401
    BASELINE_UNITS_PER_PT,
    EMU_PER_HIMETRIC,
    EMU_PER_INCH,
    EMU_PER_PT,
    EMU_PER_TWIP,
    HALFPOINTS_PER_PT,
    HIMETRIC_PER_INCH,
    POINTS_PER_INCH,
    TWIPS_PER_INCH,
    TWIPS_PER_PT,
    WMF_UNITS_PER_PT,
    emu_to_pt,
    emu_to_twips,
    format_pt,
    halfpoints_to_pt,
    himetric_to_pt,
    pt_to_emu,
    pt_to_halfpoints,
    pt_to_himetric,
    pt_to_twips,
    round_half_away,
    twips_to_emu,
    twips_to_pt,
    vml_size_style,
)
from .metrics import (  # noqa: F401
    HALF_POINT_EPS,
    W_POSITION_LIMIT_HALFPOINTS,
    EmBox,
    EquationAnchor,
    EquationMetrics,
    anchor_from_layout,
    anchor_from_points,
    anchor_from_rendered_equation,
    compute_anchor,
    half_point_quantities,
    picture_box_from_layout,
    position_for_baseline,
    validate_anchor,
)
from .display import (  # noqa: F401
    DEFAULT_CELL_MARGIN_TWIPS,
    MIN_TABLE_TAB_WIDTH_TWIPS,
    DisplayGeometry,
    DisplayPlan,
    SectionGeometry,
    centre_offset_emu,
    centre_offset_twips,
    display_geometry,
    display_plan,
    fit_preserve_aspect,
    table_cell_geometry,
)
from . import ooxml  # noqa: F401

__version__ = "0.4.1.0"

__all__ = [
    "EmBox", "EquationMetrics", "EquationAnchor", "SectionGeometry",
    "DisplayGeometry", "DisplayPlan", "compute_anchor", "anchor_from_layout",
    "anchor_from_points", "anchor_from_rendered_equation",
    "picture_box_from_layout", "validate_anchor",
    "half_point_quantities", "position_for_baseline", "display_geometry",
    "table_cell_geometry", "display_plan", "centre_offset_twips",
    "centre_offset_emu", "fit_preserve_aspect", "ooxml",
]
