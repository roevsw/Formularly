//! Equation geometry, baseline anchors and OOXML size conversions.
//!
//! Layout engines describe an equation in em units relative to the math
//! baseline: `width`, `height` above the baseline and `depth` below it.  Word
//! and PowerPoint need integer sizes in EMU and twips, and Word needs the
//! inline picture lowered by its depth so that the picture's internal baseline
//! lands on the text baseline.  `w:position` is expressed in half-points, so
//! the depth is first padded to an exact half-point and the padding is added
//! to the picture canvas, making the baseline error zero.

use serde_json::{json, Value};

use super::units::{
    halfpoints_to_pt, pt_to_emu, pt_to_twips, round_half_away, vml_size_style,
};

/// Largest magnitude Word accepts for `w:position` (signed half-points).
pub const W_POSITION_LIMIT_HALFPOINTS: i64 = 3168;
/// Tolerance, in half-points, for deciding whether a depth is on the grid.
pub const HALF_POINT_EPS: f64 = 1e-9;

fn finite_nonnegative(name: &str, value: f64) -> Result<f64, String> {
    if !value.is_finite() {
        return Err(format!("{} must be finite, got {:?}", name, value));
    }
    if value < 0.0 {
        return Err(format!("{} must be non-negative, got {:?}", name, value));
    }
    Ok(value)
}

/// Picture box in em units relative to the math baseline.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct EmBox {
    pub width_em: f64,
    pub height_em: f64,
    pub depth_em: f64,
}

impl EmBox {
    pub fn new(width_em: f64, height_em: f64, depth_em: f64) -> Result<Self, String> {
        Ok(Self {
            width_em: finite_nonnegative("width_em", width_em)?,
            height_em: finite_nonnegative("height_em", height_em)?,
            depth_em: finite_nonnegative("depth_em", depth_em)?,
        })
    }

    pub fn ink_height_em(&self) -> f64 {
        self.height_em + self.depth_em
    }

    /// Return a box with transparent padding added around the ink.
    pub fn padded(&self, left_em: f64, right_em: f64, top_em: f64, bottom_em: f64) -> Result<Self, String> {
        Self::new(
            self.width_em + left_em + right_em,
            self.height_em + top_em,
            self.depth_em + bottom_em,
        )
    }
}

pub fn layout_numbers(layout: &Value) -> Result<(f64, f64, f64), String> {
    if let Value::Array(items) = layout {
        if items.len() == 3 {
            let w = items[0].as_f64().ok_or("layout width is not a number")?;
            let h = items[1].as_f64().ok_or("layout height is not a number")?;
            let d = items[2].as_f64().ok_or("layout depth is not a number")?;
            return Ok((w, h, d));
        }
    }
    if let Value::Object(map) = layout {
        for keys in [
            ["w", "h", "d"],
            ["width", "height", "depth"],
            ["width_em", "height_em", "depth_em"],
        ] {
            if keys.iter().all(|k| map.contains_key(*k)) {
                let get = |k: &str| map.get(k).and_then(|v| v.as_f64()).ok_or_else(|| format!("layout {} is not a number", k));
                return Ok((get(keys[0])?, get(keys[1])?, get(keys[2])?));
            }
        }
    }
    Err("layout must expose w/h/d, width/height/depth, or be an (w, h, d) sequence".to_string())
}

/// Convert a layout result (ink box) to the rendered picture box.
pub fn picture_box_from_layout(
    layout: &Value,
    pad_em: f64,
    left_pad_em: f64,
    right_pad_em: f64,
    top_pad_em: f64,
    bottom_pad_em: f64,
) -> Result<EmBox, String> {
    let (w, h, d) = layout_numbers(layout)?;
    let box_ = EmBox::new(w, h, d)?;
    box_.padded(
        pad_em + left_pad_em,
        pad_em + right_pad_em,
        pad_em + top_pad_em,
        pad_em + bottom_pad_em,
    )
}

/// Absolute metrics of an equation picture at a font size.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct EquationMetrics {
    pub box_: EmBox,
    pub font_size_pt: f64,
}

impl EquationMetrics {
    pub fn new(box_: EmBox, font_size_pt: f64) -> Result<Self, String> {
        if !font_size_pt.is_finite() || font_size_pt <= 0.0 {
            return Err(format!("font_size_pt must be positive, got {:?}", font_size_pt));
        }
        Ok(Self { box_, font_size_pt })
    }

    pub fn from_em(width_em: f64, height_em: f64, depth_em: f64, font_size_pt: f64) -> Result<Self, String> {
        Self::new(EmBox::new(width_em, height_em, depth_em)?, font_size_pt)
    }

    pub fn from_layout(
        layout: &Value,
        font_size_pt: f64,
        pad_em: f64,
        left_pad_em: f64,
        right_pad_em: f64,
        top_pad_em: f64,
        bottom_pad_em: f64,
    ) -> Result<Self, String> {
        Self::new(
            picture_box_from_layout(layout, pad_em, left_pad_em, right_pad_em, top_pad_em, bottom_pad_em)?,
            font_size_pt,
        )
    }

    /// Metrics from absolute points: width, ascent above baseline, depth.
    pub fn from_points(width_pt: f64, height_pt: f64, depth_pt: f64, font_size_pt: f64) -> Result<Self, String> {
        if font_size_pt <= 0.0 {
            return Err("font_size_pt must be positive".to_string());
        }
        Self::new(EmBox::new(width_pt / font_size_pt, height_pt / font_size_pt, depth_pt / font_size_pt)?, font_size_pt)
    }

    /// Metrics from a picture: width, total height, baseline-to-bottom.
    pub fn from_picture_points(width_pt: f64, picture_height_pt: f64, depth_pt: f64, font_size_pt: f64) -> Result<Self, String> {
        Self::from_points(width_pt, picture_height_pt - depth_pt, depth_pt, font_size_pt)
    }

    pub fn width_pt(&self) -> f64 {
        self.box_.width_em * self.font_size_pt
    }

    /// Distance from the math baseline to the picture top.
    pub fn height_pt(&self) -> f64 {
        self.box_.height_em * self.font_size_pt
    }

    /// Distance from the math baseline to the picture bottom.
    pub fn depth_pt(&self) -> f64 {
        self.box_.depth_em * self.font_size_pt
    }

    pub fn ink_height_pt(&self) -> f64 {
        self.height_pt() + self.depth_pt()
    }

    /// Ink baseline distance above the picture bottom in 1/16 pt units.
    pub fn ink_baseline_16ths(&self) -> i64 {
        round_half_away(self.depth_pt() * 16.0)
    }

    pub fn at_font_size(&self, font_size_pt: f64) -> Result<Self, String> {
        Self::new(self.box_, font_size_pt)
    }

    pub fn with_padding(&self, left_em: f64, right_em: f64, top_em: f64, bottom_em: f64) -> Result<Self, String> {
        Self::new(self.box_.padded(left_em, right_em, top_em, bottom_em)?, self.font_size_pt)
    }

    pub fn to_json(&self) -> Value {
        json!({
            "width_em": self.box_.width_em,
            "height_em": self.box_.height_em,
            "depth_em": self.box_.depth_em,
            "font_size_pt": self.font_size_pt,
            "width_pt": self.width_pt(),
            "height_pt": self.height_pt(),
            "depth_pt": self.depth_pt(),
            "ink_height_pt": self.ink_height_pt(),
            "ink_baseline_16ths": self.ink_baseline_16ths(),
        })
    }
}

/// Everything Word or PowerPoint needs to place and size one picture.
#[derive(Debug, Clone, PartialEq)]
pub struct EquationAnchor {
    pub width_pt: f64,
    pub height_pt: f64,
    pub depth_pt: f64,
    pub font_size_pt: f64,
    pub quantize: String,
    pub pad_bottom_pt: f64,
    pub position_halfpoints: i64,
    pub picture_height_pt: f64,
    pub width_emu: i64,
    pub height_emu: i64,
    pub dxa_orig: i64,
    pub dya_orig: i64,
    pub baseline_16ths: i64,
}

impl EquationAnchor {
    pub fn width_twips(&self) -> i64 {
        self.dxa_orig
    }

    pub fn picture_height_twips(&self) -> i64 {
        self.dya_orig
    }

    pub fn cx_emu(&self) -> i64 {
        self.width_emu
    }

    pub fn cy_emu(&self) -> i64 {
        self.height_emu
    }

    /// Distance from the math baseline to the picture bottom.
    pub fn baseline_offset_pt(&self) -> f64 {
        self.depth_pt + self.pad_bottom_pt
    }

    pub fn pad_bottom_em(&self) -> f64 {
        self.pad_bottom_pt / self.font_size_pt
    }

    pub fn position_pt(&self) -> f64 {
        halfpoints_to_pt(self.position_halfpoints as f64)
    }

    /// Line descent contributed by the lowered picture.
    pub fn descent_pt(&self) -> f64 {
        (-self.position_pt()).max(0.0)
    }

    /// Line ascent contributed by the picture.
    pub fn ascent_pt(&self) -> f64 {
        self.picture_height_pt - self.descent_pt()
    }

    /// Signed baseline error: zero for `quantize="ceil"`, within 0.25 pt for `nearest`.
    pub fn residual_pt(&self) -> f64 {
        self.baseline_offset_pt() + self.position_pt()
    }

    pub fn exact_baseline(&self) -> bool {
        self.residual_pt().abs() <= 1e-9
    }

    /// How much a text line grows when this picture sits in it.
    pub fn extra_line_growth_pt(&self, text_ascent_pt: f64, text_descent_pt: f64) -> f64 {
        (self.ascent_pt() - text_ascent_pt).max(0.0) + (self.descent_pt() - text_descent_pt).max(0.0)
    }

    pub fn vml_style(&self, places: usize) -> String {
        vml_size_style(self.width_pt, self.picture_height_pt, places)
    }

    /// Pixel size of a raster fallback that fills the picture extents.
    pub fn png_size_px(&self, dpi: i64) -> (i64, i64) {
        let w = round_half_away(self.width_pt / 72.0 * dpi as f64).max(1);
        let h = round_half_away(self.picture_height_pt / 72.0 * dpi as f64).max(1);
        (w, h)
    }

    /// Attribute values for `w:object` and `w:rPr/w:position`.
    pub fn w_attributes(&self) -> Value {
        json!({
            "position": self.position_halfpoints.to_string(),
            "dxaOrig": self.dxa_orig.to_string(),
            "dyaOrig": self.dya_orig.to_string(),
        })
    }

    pub fn to_json(&self) -> Value {
        json!({
            "width_pt": self.width_pt,
            "height_pt": self.height_pt,
            "depth_pt": self.depth_pt,
            "font_size_pt": self.font_size_pt,
            "quantize": self.quantize,
            "pad_bottom_pt": self.pad_bottom_pt,
            "pad_bottom_em": self.pad_bottom_em(),
            "position_halfpoints": self.position_halfpoints,
            "position_pt": self.position_pt(),
            "picture_height_pt": self.picture_height_pt,
            "width_emu": self.width_emu,
            "height_emu": self.height_emu,
            "dxa_orig": self.dxa_orig,
            "dya_orig": self.dya_orig,
            "baseline_16ths": self.baseline_16ths,
            "baseline_offset_pt": self.baseline_offset_pt(),
            "residual_pt": self.residual_pt(),
            "ascent_pt": self.ascent_pt(),
            "descent_pt": self.descent_pt(),
            "exact_baseline": self.exact_baseline(),
            "vml_style": self.vml_style(3),
        })
    }
}

/// Return `(k, pad_pt)` with `depth_pt + pad_pt == k / 2`.
pub fn half_point_quantities(depth_pt: f64, quantize: &str) -> Result<(i64, f64), String> {
    let depth_pt = finite_nonnegative("depth_pt", depth_pt)?;
    let doubled = depth_pt * 2.0;
    if quantize == "ceil" {
        let mut k = (doubled - HALF_POINT_EPS).ceil() as i64;
        k = k.max(0);
        let mut pad = k as f64 / 2.0 - depth_pt;
        if pad < 0.0 {
            pad = 0.0;
        }
        return Ok((k, pad));
    }
    if quantize == "nearest" {
        let k = round_half_away(doubled);
        return Ok((k.max(0), 0.0));
    }
    Err("quantize must be 'ceil' or 'nearest'".to_string())
}

/// Compute OOXML sizes and the inline baseline position for a picture.
pub fn compute_anchor(metrics: &EquationMetrics, quantize: &str) -> Result<EquationAnchor, String> {
    let depth_pt = metrics.depth_pt();
    let height_pt = metrics.height_pt();
    let width_pt = metrics.width_pt();
    let (k, pad) = half_point_quantities(depth_pt, quantize)?;
    let position_halfpoints = -k;
    let picture_height_pt = height_pt + depth_pt + pad;
    let baseline_offset = depth_pt + pad;
    let baseline_16ths = round_half_away(baseline_offset * 16.0);
    Ok(EquationAnchor {
        width_pt,
        height_pt,
        depth_pt,
        font_size_pt: metrics.font_size_pt,
        quantize: quantize.to_string(),
        pad_bottom_pt: pad,
        position_halfpoints,
        picture_height_pt,
        width_emu: pt_to_emu(width_pt),
        height_emu: pt_to_emu(picture_height_pt),
        dxa_orig: pt_to_twips(width_pt),
        dya_orig: pt_to_twips(picture_height_pt),
        baseline_16ths,
    })
}

/// Convenience: layout result in em -> [`EquationAnchor`].
pub fn anchor_from_layout(
    layout: &Value,
    font_size_pt: f64,
    pad_em: f64,
    left_pad_em: f64,
    right_pad_em: f64,
    top_pad_em: f64,
    bottom_pad_em: f64,
    quantize: &str,
) -> Result<EquationAnchor, String> {
    let metrics = EquationMetrics::from_layout(layout, font_size_pt, pad_em, left_pad_em, right_pad_em, top_pad_em, bottom_pad_em)?;
    compute_anchor(&metrics, quantize)
}

/// Convenience: absolute point sizes -> [`EquationAnchor`].
pub fn anchor_from_points(
    width_pt: f64,
    height_pt: f64,
    depth_pt: f64,
    font_size_pt: f64,
    quantize: &str,
) -> Result<EquationAnchor, String> {
    let metrics = EquationMetrics::from_points(width_pt, height_pt, depth_pt, font_size_pt)?;
    compute_anchor(&metrics, quantize)
}

/// Nearest `w:position` half-points for an unpadded picture depth.
pub fn position_for_baseline(depth_pt: f64) -> i64 {
    let k = round_half_away(depth_pt * 2.0);
    -k.max(0)
}

/// Return a list of consistency problems (empty when the anchor is sound).
pub fn validate_anchor(anchor: &EquationAnchor, metrics: Option<&EquationMetrics>, tolerance_pt: f64) -> Vec<String> {
    let mut issues: Vec<String> = Vec::new();
    if anchor.width_pt < 0.0 || anchor.height_pt < 0.0 || anchor.depth_pt < 0.0 {
        issues.push("negative extent".to_string());
    }
    if !anchor.width_pt.is_finite() || !anchor.picture_height_pt.is_finite() {
        issues.push("non-finite extent".to_string());
    }
    if anchor.font_size_pt <= 0.0 {
        issues.push("font size must be positive".to_string());
    }
    if anchor.pad_bottom_pt < 0.0 {
        issues.push("negative bottom padding".to_string());
    }
    if anchor.width_emu != pt_to_emu(anchor.width_pt) {
        issues.push("width EMU does not match width points".to_string());
    }
    if anchor.height_emu != pt_to_emu(anchor.picture_height_pt) {
        issues.push("height EMU does not match picture height points".to_string());
    }
    if anchor.dxa_orig != pt_to_twips(anchor.width_pt) {
        issues.push("dxaOrig does not match width points".to_string());
    }
    if anchor.dya_orig != pt_to_twips(anchor.picture_height_pt) {
        issues.push("dyaOrig does not match picture height points".to_string());
    }
    let expected = round_half_away((anchor.depth_pt + anchor.pad_bottom_pt) * 16.0);
    if (anchor.baseline_16ths - expected).abs() > 1 {
        issues.push("baseline record does not match picture geometry".to_string());
    }
    if !(-W_POSITION_LIMIT_HALFPOINTS..=W_POSITION_LIMIT_HALFPOINTS).contains(&anchor.position_halfpoints) {
        issues.push("w:position outside the signed half-point range".to_string());
    }
    if anchor.quantize == "ceil" {
        if anchor.residual_pt().abs() > tolerance_pt {
            issues.push(format!("baseline residual {:.6} pt is not zero", anchor.residual_pt()));
        }
        if (anchor.baseline_offset_pt() + halfpoints_to_pt(anchor.position_halfpoints as f64)).abs() > tolerance_pt {
            issues.push("padded depth does not equal the lowered position".to_string());
        }
    } else if anchor.quantize == "nearest" {
        if anchor.residual_pt().abs() > 0.25 + tolerance_pt {
            issues.push("baseline residual exceeds half a half-point".to_string());
        }
    } else {
        issues.push(format!("unknown quantization mode {:?}", anchor.quantize));
    }
    if let Some(metrics) = metrics {
        if (anchor.width_pt - metrics.width_pt()).abs() > tolerance_pt {
            issues.push("width differs from metrics".to_string());
        }
        if (anchor.height_pt - metrics.height_pt()).abs() > tolerance_pt {
            issues.push("ascent differs from metrics".to_string());
        }
        if (anchor.depth_pt - metrics.depth_pt()).abs() > tolerance_pt {
            issues.push("depth differs from metrics".to_string());
        }
        if (anchor.font_size_pt - metrics.font_size_pt).abs() > tolerance_pt {
            issues.push("font size differs from metrics".to_string());
        }
    }
    issues
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn quadratic_formula_anchor() {
        let metrics = EquationMetrics::from_points(96.0, 23.0, 12.0, 12.0).unwrap();
        let anchor = compute_anchor(&metrics, "ceil").unwrap();
        assert_eq!(anchor.position_halfpoints, -24);
        assert_eq!(anchor.pad_bottom_pt, 0.0);
        assert_eq!(anchor.width_emu, 1219200);
        assert_eq!(anchor.height_emu, 444500);
        assert_eq!(anchor.dxa_orig, 1920);
        assert_eq!(anchor.dya_orig, 700);
        assert_eq!(anchor.baseline_16ths, 192);
        assert!((anchor.residual_pt()).abs() < 1e-9);
        assert!((anchor.picture_height_pt - 35.0).abs() < 1e-9);
        assert_eq!(anchor.vml_style(3), "width:96pt;height:35pt");
        assert_eq!(anchor.w_attributes(), json!({"position": "-24", "dxaOrig": "1920", "dyaOrig": "700"}));
        assert!(validate_anchor(&anchor, Some(&metrics), 1e-6).is_empty());
    }

    #[test]
    fn blank_equation_anchor() {
        let anchor = anchor_from_points(9.0, 12.0, 2.0, 12.0, "ceil").unwrap();
        assert_eq!(anchor.position_halfpoints, -4);
        assert_eq!(anchor.width_emu, 114300);
        assert_eq!(anchor.height_emu, 177800);
        assert_eq!(anchor.dxa_orig, 180);
        assert_eq!(anchor.dya_orig, 280);
        assert_eq!(anchor.baseline_16ths, 32);
        assert_eq!(anchor.residual_pt(), 0.0);
        assert_eq!(anchor.ascent_pt(), 12.0);
        assert_eq!(anchor.descent_pt(), 2.0);
    }

    #[test]
    fn fractional_depth_is_padded_to_half_point() {
        let anchor = anchor_from_points(100.0, 20.0, 6.804, 12.0, "ceil").unwrap();
        assert_eq!(anchor.position_halfpoints, -14);
        assert!((anchor.pad_bottom_pt - 0.196).abs() < 1e-9);
        assert!((anchor.baseline_offset_pt() - 7.0).abs() < 1e-9);
        assert!((anchor.picture_height_pt - 27.0).abs() < 1e-9);
        assert!((anchor.residual_pt()).abs() < 1e-9);
        assert_eq!(anchor.baseline_16ths, 112);
        assert_eq!(anchor.descent_pt(), 7.0);
        assert_eq!(anchor.ascent_pt(), 20.0);
        assert!(anchor.exact_baseline());
    }

    #[test]
    fn depth_on_grid_adds_no_padding() {
        for (depth, expected) in [(0.0, 0i64), (0.5, -1), (2.0, -4), (12.0, -24)] {
            let (k, pad) = half_point_quantities(depth, "ceil").unwrap();
            assert_eq!(k, -expected);
            assert_eq!(pad, 0.0);
        }
    }

    #[test]
    fn float_noise_does_not_add_padding() {
        let (k, pad) = half_point_quantities(2.0 - 1e-12, "ceil").unwrap();
        assert_eq!(k, 4);
        assert!(pad < 1e-9);
    }

    #[test]
    fn padding_is_below_half_point() {
        for depth in [0.01, 0.3, 1.234, 6.804, 11.999] {
            let (k, pad) = half_point_quantities(depth, "ceil").unwrap();
            assert!(pad >= 0.0);
            assert!(pad < 0.5);
            assert!((depth + pad - k as f64 / 2.0).abs() < 1e-12);
        }
    }

    #[test]
    fn nearest_mode_reports_residual() {
        let anchor = anchor_from_points(100.0, 20.0, 6.804, 12.0, "nearest").unwrap();
        assert_eq!(anchor.position_halfpoints, -14);
        assert_eq!(anchor.pad_bottom_pt, 0.0);
        assert!((anchor.residual_pt() + 0.196).abs() < 1e-9);
        assert!((anchor.descent_pt() - 7.0).abs() < 1e-9);
        assert!((anchor.ascent_pt() - 19.804).abs() < 1e-9);
        let anchor2 = anchor_from_points(100.0, 20.0, 6.2, 12.0, "nearest").unwrap();
        assert_eq!(anchor2.position_halfpoints, -12);
        assert!((anchor2.residual_pt() - 0.2).abs() < 1e-9);
        assert!((anchor2.descent_pt() - 6.0).abs() < 1e-9);
        assert!((anchor2.ascent_pt() - 20.2).abs() < 1e-9);
    }

    #[test]
    fn invalid_quantize_mode() {
        assert!(half_point_quantities(1.0, "floor").is_err());
    }

    #[test]
    fn layout_mapping_and_padding() {
        let layout = json!({"w": 8.678444444444445, "h": 1.8517000000000001, "d": 0.5670000000000001});
        let anchor = anchor_from_layout(&layout, 12.0, 0.0, 0.0, 0.0, 0.0, 0.0, "ceil").unwrap();
        assert_eq!(anchor.position_halfpoints, -14);
        assert_eq!(anchor.width_emu, 1322595);
        assert_eq!(anchor.height_emu, 371099);
        assert_eq!(anchor.dxa_orig, 2083);
        assert_eq!(anchor.dya_orig, 584);
        assert_eq!(anchor.baseline_16ths, 112);
        assert!((anchor.residual_pt()).abs() < 1e-9);
        let tuple_layout = json!([8.678444444444445, 1.8517000000000001, 0.5670000000000001]);
        assert_eq!(anchor_from_layout(&tuple_layout, 12.0, 0.0, 0.0, 0.0, 0.0, 0.0, "ceil").unwrap(), anchor);
        let box_ = picture_box_from_layout(&json!({"w": 2.0, "h": 1.0, "d": 0.5}), 0.0, 0.2, 0.2, 0.2, 0.2).unwrap();
        assert!((box_.width_em - 2.4).abs() < 1e-12);
        assert!((box_.height_em - 1.2).abs() < 1e-12);
        assert!((box_.depth_em - 0.7).abs() < 1e-12);
    }

    #[test]
    fn position_and_png_helpers() {
        assert_eq!(position_for_baseline(2.0), -4);
        assert_eq!(position_for_baseline(6.804), -14);
        let anchor = anchor_from_points(96.0, 23.0, 12.0, 12.0, "ceil").unwrap();
        assert_eq!(anchor.png_size_px(300), (400, 146));
        assert!((anchor.extra_line_growth_pt(10.0, 2.0) - 23.0).abs() < 1e-9);
        assert!(anchor.to_json()["exact_baseline"].as_bool().unwrap());
    }
}
