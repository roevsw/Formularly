//! Equation typography metrics for Formularly equation objects.
//!
//! Units and rounding live in [`units`], baseline anchors and picture sizing in
//! [`metrics`], display-equation centring and tab stops in [`display`].

pub mod display;
pub mod metrics;
pub mod units;

pub use display::{
    centre_offset_emu, centre_offset_twips, display_geometry, display_plan, fit_preserve_aspect,
    table_cell_geometry, DisplayGeometry, DisplayPlan, SectionGeometry,
    DEFAULT_CELL_MARGIN_TWIPS, MIN_TABLE_TAB_WIDTH_TWIPS,
};
pub use metrics::{
    anchor_from_layout, anchor_from_points, compute_anchor, half_point_quantities, picture_box_from_layout,
    position_for_baseline, validate_anchor, EmBox, EquationAnchor, EquationMetrics,
    HALF_POINT_EPS, W_POSITION_LIMIT_HALFPOINTS,
};
pub use units::{
    css_size_style, emu_to_pt, emu_to_twips, format_pt, halfpoints_to_pt, himetric_to_pt,
    pt_to_emu, pt_to_halfpoints, pt_to_himetric, pt_to_twips, round_half_away, twips_to_emu,
    twips_to_pt, vml_size_style, BASELINE_UNITS_PER_PT, EMU_PER_HIMETRIC, EMU_PER_INCH,
    EMU_PER_PT, EMU_PER_TWIP, HALFPOINTS_PER_PT, HIMETRIC_PER_INCH, POINTS_PER_INCH,
    TWIPS_PER_INCH, TWIPS_PER_PT, WMF_UNITS_PER_PT,
};
