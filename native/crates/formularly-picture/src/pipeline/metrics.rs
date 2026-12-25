//! Rendered geometry of an equation picture and its OOXML conversions.
//!
//! `RenderMetrics` is the single source of the numbers Word and PowerPoint
//! need: the picture size in points, the distance below the maths baseline
//! (`depth_pt`), Word's inline lowering (`position_halfpoints`), the baseline
//! comment record in sixteenths of a point and the integer twip/EMU sizes.
//! Every derived value is computed from the rounded point measurements, so
//! every producer arrives at the same integers.

use serde_json::{Map, Value};

use crate::pipeline::canonical::{canonical_json, round_half_up, round_metric};
use crate::pipeline::error::{PictureError, Result};

pub const EMU_PER_PT: i64 = 12700;
pub const TWIPS_PER_PT: i64 = 20;
pub const HALFPOINTS_PER_PT: i64 = 2;
pub const SIXTEENTHS_PER_PT: i64 = 16;

/// Options used when turning a layout box (in em units) into metrics.
#[derive(Clone, Debug, PartialEq)]
pub struct MetricsOptions {
    pub font_size_pt: f64,
    pub dpi: u32,
    pub padding_em: f64,
    pub color: String,
    pub font: String,
    pub engine: String,
    pub engine_version: String,
}

impl Default for MetricsOptions {
    fn default() -> Self {
        MetricsOptions {
            font_size_pt: 12.0,
            dpi: 600,
            padding_em: 0.0,
            color: "#000000".to_string(),
            font: "STIXGeneral".to_string(),
            engine: "formularly-eqrender".to_string(),
            engine_version: "1".to_string(),
        }
    }
}

/// Rendered geometry of one equation picture.
#[derive(Clone, Debug, PartialEq)]
pub struct RenderMetrics {
    pub engine: String,
    pub engine_version: String,
    pub font: String,
    pub font_size_pt: f64,
    pub dpi: u32,
    pub color: String,
    pub padding_em: f64,
    pub width_pt: f64,
    pub height_pt: f64,
    pub depth_pt: f64,
    pub width_em: f64,
    pub height_em: f64,
    pub depth_em: f64,
    pub px_width: u32,
    pub px_height: u32,
}

fn finite_number(data: &Map<String, Value>, key: &str) -> Result<f64> {
    match data.get(key) {
        Some(Value::Number(number)) => match number.as_f64() {
            Some(value) if value.is_finite() => Ok(value),
            _ => Err(PictureError::payload(format!(
                "render.{key} must be a finite number"
            ))),
        },
        _ => Err(PictureError::payload(format!(
            "render.{key} must be a number"
        ))),
    }
}

fn integer_value(data: &Map<String, Value>, key: &str) -> Result<i64> {
    match data.get(key) {
        Some(Value::Number(number)) => {
            if let Some(value) = number.as_i64() {
                Ok(value)
            } else if let Some(value) = number.as_u64() {
                i64::try_from(value)
                    .map_err(|_| PictureError::payload(format!("render.{key} is out of range")))
            } else {
                Err(PictureError::payload(format!(
                    "render.{key} must be an integer"
                )))
            }
        }
        _ => Err(PictureError::payload(format!(
            "render.{key} must be an integer"
        ))),
    }
}

fn number_value(value: f64) -> Value {
    match serde_json::Number::from_f64(value) {
        Some(number) => Value::Number(number),
        None => Value::Null,
    }
}

impl RenderMetrics {
    /// Build metrics from a layout box (em units, baseline at 0).
    ///
    /// `width_em`, `height_em` and `depth_em` are the content box extents;
    /// `padding_em` is added on every side.
    pub fn from_box(
        width_em: f64,
        height_em: f64,
        depth_em: f64,
        opts: &MetricsOptions,
    ) -> Result<Self> {
        for (name, value) in [
            ("width_em", width_em),
            ("height_em", height_em),
            ("depth_em", depth_em),
        ] {
            if !value.is_finite() {
                return Err(PictureError::payload(format!(
                    "render.{name} must be finite"
                )));
            }
            if value < 0.0 {
                return Err(PictureError::payload(format!(
                    "render.{name} must be non-negative"
                )));
            }
        }
        let font_size_pt = opts.font_size_pt;
        if !font_size_pt.is_finite() || font_size_pt <= 0.0 {
            return Err(PictureError::payload("font_size_pt must be positive"));
        }
        if opts.dpi == 0 || opts.dpi > 9600 {
            return Err(PictureError::payload("dpi is out of range"));
        }
        if !opts.padding_em.is_finite() || opts.padding_em < 0.0 {
            return Err(PictureError::payload("padding_em must be non-negative"));
        }
        let pad = opts.padding_em;
        let w_em = round_metric(width_em + 2.0 * pad, 4);
        let h_em = round_metric(height_em + depth_em + 2.0 * pad, 4);
        let d_em = round_metric(depth_em + pad, 4);
        if !(w_em > 0.0) || !(h_em > 0.0) {
            return Err(PictureError::payload(
                "render box width_em and height_em must be positive",
            ));
        }
        let font_size_pt = round_metric(font_size_pt, 4);
        let w_pt = round_metric(w_em * font_size_pt, 4);
        let h_pt = round_metric(h_em * font_size_pt, 4);
        let d_pt = round_metric(d_em * font_size_pt, 4);
        let dpi = opts.dpi;
        let px_width = std::cmp::max(1, round_half_up(w_pt / 72.0 * dpi as f64)) as u32;
        let px_height = std::cmp::max(1, round_half_up(h_pt / 72.0 * dpi as f64)) as u32;
        Ok(RenderMetrics {
            engine: opts.engine.clone(),
            engine_version: opts.engine_version.clone(),
            font: opts.font.clone(),
            font_size_pt,
            dpi,
            color: opts.color.clone(),
            padding_em: round_metric(pad, 4),
            width_pt: w_pt,
            height_pt: h_pt,
            depth_pt: d_pt,
            width_em: w_em,
            height_em: h_em,
            depth_em: d_em,
            px_width,
            px_height,
        })
    }

    /// Distance from the top edge down to the maths baseline, in points.
    pub fn baseline_from_top_pt(&self) -> f64 {
        round_metric(self.height_pt - self.depth_pt, 4)
    }

    /// Distance from the baseline to the bottom edge, in 1/16 pt.
    pub fn baseline_record_16ths(&self) -> i64 {
        round_half_up(self.depth_pt * SIXTEENTHS_PER_PT as f64)
    }

    /// Word `w:position` value in half-points; negative lowers the run.
    pub fn position_halfpoints(&self) -> i64 {
        -round_half_up(self.depth_pt * HALFPOINTS_PER_PT as f64)
    }

    pub fn width_twips(&self) -> i64 {
        round_half_up(self.width_pt * TWIPS_PER_PT as f64)
    }

    pub fn height_twips(&self) -> i64 {
        round_half_up(self.height_pt * TWIPS_PER_PT as f64)
    }

    pub fn width_emu(&self) -> i64 {
        round_half_up(self.width_pt * EMU_PER_PT as f64)
    }

    pub fn height_emu(&self) -> i64 {
        round_half_up(self.height_pt * EMU_PER_PT as f64)
    }

    /// Pixel size of the PNG picture at the stored DPI.
    pub fn pixel_size(&self) -> (u32, u32) {
        (self.px_width, self.px_height)
    }

    /// JSON object with every stored and derived measurement.
    pub fn to_value(&self) -> Value {
        let mut map = Map::new();
        map.insert("engine".into(), Value::String(self.engine.clone()));
        map.insert(
            "engine_version".into(),
            Value::String(self.engine_version.clone()),
        );
        map.insert("font".into(), Value::String(self.font.clone()));
        map.insert(
            "font_size_pt".into(),
            number_value(round_metric(self.font_size_pt, 4)),
        );
        map.insert("dpi".into(), Value::from(self.dpi));
        map.insert("color".into(), Value::String(self.color.clone()));
        map.insert(
            "padding_em".into(),
            number_value(round_metric(self.padding_em, 4)),
        );
        map.insert(
            "width_pt".into(),
            number_value(round_metric(self.width_pt, 4)),
        );
        map.insert(
            "height_pt".into(),
            number_value(round_metric(self.height_pt, 4)),
        );
        map.insert(
            "depth_pt".into(),
            number_value(round_metric(self.depth_pt, 4)),
        );
        map.insert(
            "baseline_from_top_pt".into(),
            number_value(self.baseline_from_top_pt()),
        );
        map.insert(
            "baseline_record_16ths".into(),
            Value::from(self.baseline_record_16ths()),
        );
        map.insert(
            "position_halfpoints".into(),
            Value::from(self.position_halfpoints()),
        );
        map.insert(
            "width_em".into(),
            number_value(round_metric(self.width_em, 4)),
        );
        map.insert(
            "height_em".into(),
            number_value(round_metric(self.height_em, 4)),
        );
        map.insert(
            "depth_em".into(),
            number_value(round_metric(self.depth_em, 4)),
        );
        map.insert("px_width".into(), Value::from(self.px_width));
        map.insert("px_height".into(), Value::from(self.px_height));
        map.insert("width_twips".into(), Value::from(self.width_twips()));
        map.insert("height_twips".into(), Value::from(self.height_twips()));
        map.insert("width_emu".into(), Value::from(self.width_emu()));
        map.insert("height_emu".into(), Value::from(self.height_emu()));
        Value::Object(map)
    }

    /// Parse and validate a stored `render` object, rejecting drift between
    /// the point sizes and their derived integers.
    pub fn from_value(data: &Value) -> Result<Self> {
        let map = data
            .as_object()
            .ok_or_else(|| PictureError::payload("render must be an object"))?;
        let width_pt = finite_number(map, "width_pt")?;
        let height_pt = finite_number(map, "height_pt")?;
        let depth_pt = finite_number(map, "depth_pt")?;
        let width_em = finite_number(map, "width_em")?;
        let height_em = finite_number(map, "height_em")?;
        let depth_em = finite_number(map, "depth_em")?;
        let font_size_pt = finite_number(map, "font_size_pt")?;
        let dpi = integer_value(map, "dpi")?;
        let px_width = integer_value(map, "px_width")?;
        let px_height = integer_value(map, "px_height")?;
        if width_pt <= 0.0 || height_pt <= 0.0 {
            return Err(PictureError::payload(
                "render width_pt and height_pt must be positive",
            ));
        }
        if depth_pt < 0.0 || depth_pt > height_pt + 1e-9 {
            return Err(PictureError::payload(
                "render depth_pt must lie between 0 and height_pt",
            ));
        }
        if width_em <= 0.0 || height_em <= 0.0 || depth_em < 0.0 {
            return Err(PictureError::payload("render em extents are invalid"));
        }
        if font_size_pt <= 0.0 {
            return Err(PictureError::payload("render.font_size_pt must be positive"));
        }
        if dpi <= 0 || dpi > 9600 {
            return Err(PictureError::payload("render.dpi is out of range"));
        }
        let expected_px_w = std::cmp::max(1, round_half_up(width_pt / 72.0 * dpi as f64));
        let expected_px_h = std::cmp::max(1, round_half_up(height_pt / 72.0 * dpi as f64));
        if px_width != expected_px_w || px_height != expected_px_h {
            return Err(PictureError::payload(
                "render pixel size does not match width_pt/height_pt at dpi",
            ));
        }
        let metrics = RenderMetrics {
            width_pt: round_metric(width_pt, 4),
            height_pt: round_metric(height_pt, 4),
            depth_pt: round_metric(depth_pt, 4),
            width_em: round_metric(width_em, 4),
            height_em: round_metric(height_em, 4),
            depth_em: round_metric(depth_em, 4),
            font_size_pt: round_metric(font_size_pt, 4),
            dpi: u32::try_from(dpi)
                .map_err(|_| PictureError::payload("render.dpi is out of range"))?,
            px_width: u32::try_from(px_width)
                .map_err(|_| PictureError::payload("render.px_width is out of range"))?,
            px_height: u32::try_from(px_height)
                .map_err(|_| PictureError::payload("render.px_height is out of range"))?,
            color: map
                .get("color")
                .and_then(Value::as_str)
                .unwrap_or("#000000")
                .to_string(),
            font: map
                .get("font")
                .and_then(Value::as_str)
                .unwrap_or("STIXGeneral")
                .to_string(),
            engine: map
                .get("engine")
                .and_then(Value::as_str)
                .unwrap_or("formularly-eqrender")
                .to_string(),
            engine_version: map
                .get("engine_version")
                .and_then(Value::as_str)
                .unwrap_or("1")
                .to_string(),
            padding_em: round_metric(
                map.get("padding_em")
                    .and_then(Value::as_f64)
                    .unwrap_or(0.0),
                4,
            ),
        };
        let derived: [(&str, f64); 7] = [
            ("baseline_from_top_pt", metrics.baseline_from_top_pt()),
            (
                "baseline_record_16ths",
                metrics.baseline_record_16ths() as f64,
            ),
            (
                "position_halfpoints",
                metrics.position_halfpoints() as f64,
            ),
            ("width_twips", metrics.width_twips() as f64),
            ("height_twips", metrics.height_twips() as f64),
            ("width_emu", metrics.width_emu() as f64),
            ("height_emu", metrics.height_emu() as f64),
        ];
        for (name, expected) in derived {
            let stored = match map.get(name) {
                Some(Value::Number(number)) => number.as_f64(),
                Some(_) => {
                    return Err(PictureError::payload(format!(
                        "render.{name} must be a number"
                    )))
                }
                None => {
                    return Err(PictureError::payload(format!(
                        "render.{name} is missing"
                    )))
                }
            };
            let stored = stored.ok_or_else(|| {
                PictureError::payload(format!("render.{name} must be a number"))
            })?;
            if (stored - expected).abs() > 1e-6 {
                return Err(PictureError::payload(format!(
                    "render.{name} is inconsistent ({stored} != {expected})"
                )));
            }
        }
        Ok(metrics)
    }

    /// Parse a `render` object from JSON text.
    pub fn from_json_str(text: &str) -> Result<Self> {
        let value: Value = serde_json::from_str(text)?;
        Self::from_value(&value)
    }

    /// Compact record stored in the `formularly.metrics` text chunk.
    pub fn metrics_chunk_value(&self) -> Value {
        let mut map = Map::new();
        map.insert("dpi".into(), Value::from(self.dpi));
        map.insert("px_width".into(), Value::from(self.px_width));
        map.insert("px_height".into(), Value::from(self.px_height));
        map.insert(
            "width_pt".into(),
            number_value(round_metric(self.width_pt, 4)),
        );
        map.insert(
            "height_pt".into(),
            number_value(round_metric(self.height_pt, 4)),
        );
        map.insert(
            "depth_pt".into(),
            number_value(round_metric(self.depth_pt, 4)),
        );
        map.insert(
            "baseline_record_16ths".into(),
            Value::from(self.baseline_record_16ths()),
        );
        map.insert(
            "position_halfpoints".into(),
            Value::from(self.position_halfpoints()),
        );
        map.insert("width_emu".into(), Value::from(self.width_emu()));
        map.insert("height_emu".into(), Value::from(self.height_emu()));
        map.insert("width_twips".into(), Value::from(self.width_twips()));
        map.insert("height_twips".into(), Value::from(self.height_twips()));
        Value::Object(map)
    }

    /// Canonical JSON text of the quick-scan metrics chunk.
    pub fn metrics_chunk_text(&self) -> Result<String> {
        canonical_json(&self.metrics_chunk_value())
    }
}

/// A layout box in em units (y-up, baseline at 0).
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct LayoutBox {
    pub width_em: f64,
    pub height_em: f64,
    pub depth_em: f64,
}

impl LayoutBox {
    pub fn new(width_em: f64, height_em: f64, depth_em: f64) -> Self {
        LayoutBox {
            width_em,
            height_em,
            depth_em,
        }
    }

    /// Read a layout box from `{w,h,d}` or `{width,height,depth}`.
    pub fn from_value(value: &Value) -> Result<Self> {
        let map = value
            .as_object()
            .ok_or_else(|| PictureError::payload("layout must be a JSON object"))?;
        let read = |a: &str, b: &str| -> Result<f64> {
            map.get(a)
                .or_else(|| map.get(b))
                .and_then(Value::as_f64)
                .filter(|v| v.is_finite())
                .ok_or_else(|| PictureError::payload(format!("layout.{a} must be a number")))
        };
        Ok(LayoutBox {
            width_em: read("w", "width")?,
            height_em: read("h", "height")?,
            depth_em: read("d", "depth")?,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn metrics_match_measured_reference_numbers() {
        let opts = MetricsOptions {
            font_size_pt: 1.0,
            dpi: 96,
            ..MetricsOptions::default()
        };
        let m = RenderMetrics::from_box(96.0, 23.0, 12.0, &opts).unwrap();
        assert_eq!(m.width_pt, 96.0);
        assert_eq!(m.height_pt, 35.0);
        assert_eq!(m.depth_pt, 12.0);
        assert_eq!(m.baseline_from_top_pt(), 23.0);
        assert_eq!(m.position_halfpoints(), -24);
        assert_eq!(m.baseline_record_16ths(), 192);
        assert_eq!((m.width_twips(), m.height_twips()), (1920, 700));
        assert_eq!((m.width_emu(), m.height_emu()), (1219200, 444500));
        assert_eq!((m.px_width, m.px_height), (128, 47));

        let blank = RenderMetrics::from_box(9.0, 12.0, 2.0, &opts).unwrap();
        assert_eq!(blank.position_halfpoints(), -4);
        assert_eq!(blank.baseline_record_16ths(), 32);
        assert_eq!(blank.width_emu(), 114300);
        assert_eq!(blank.height_emu(), 177800);
    }

    #[test]
    fn metrics_round_half_up_at_half_boundaries() {
        let opts = MetricsOptions {
            font_size_pt: 1.0,
            dpi: 72,
            ..MetricsOptions::default()
        };
        let half = RenderMetrics::from_box(10.0, 10.0, 12.25, &opts).unwrap();
        assert_eq!(half.position_halfpoints(), -25);
    }

    #[test]
    fn metrics_roundtrip_through_value() {
        let m = RenderMetrics::from_box(10.0, 4.0, 2.0, &MetricsOptions::default()).unwrap();
        let value = m.to_value();
        let back = RenderMetrics::from_value(&value).unwrap();
        assert_eq!(back.to_value(), value);
    }

    #[test]
    fn metrics_validation_rejects_inconsistent_values() {
        let m = RenderMetrics::from_box(10.0, 4.0, 2.0, &MetricsOptions::default()).unwrap();

        let mut data = m.to_value();
        data["position_halfpoints"] = Value::from(99);
        assert!(RenderMetrics::from_value(&data).is_err());

        let mut data = m.to_value();
        let px = data["px_width"].as_u64().unwrap();
        data["px_width"] = Value::from(px + 1);
        assert!(RenderMetrics::from_value(&data).is_err());

        let mut data = m.to_value();
        data["depth_pt"] = number_value(-1.0);
        assert!(RenderMetrics::from_value(&data).is_err());

        let mut data = m.to_value();
        data["dpi"] = Value::from(0);
        assert!(RenderMetrics::from_value(&data).is_err());
    }

    #[test]
    fn metrics_chunk_has_the_twelve_quick_scan_fields() {
        let m = RenderMetrics::from_box(10.0, 4.0, 2.0, &MetricsOptions::default()).unwrap();
        let text = m.metrics_chunk_text().unwrap();
        let value: Value = serde_json::from_str(&text).unwrap();
        let map = value.as_object().unwrap();
        assert_eq!(map.len(), 12);
        for key in [
            "dpi",
            "px_width",
            "px_height",
            "width_pt",
            "height_pt",
            "depth_pt",
            "baseline_record_16ths",
            "position_halfpoints",
            "width_emu",
            "height_emu",
            "width_twips",
            "height_twips",
        ] {
            assert!(map.contains_key(key), "missing {key}");
        }
        assert_eq!(map["dpi"].as_u64(), Some(600));
    }

    #[test]
    fn layout_box_reads_both_field_styles() {
        let a = LayoutBox::from_value(&serde_json::json!({"w": 1.5, "h": 0.8, "d": 0.2})).unwrap();
        let b =
            LayoutBox::from_value(&serde_json::json!({"width": 1.5, "height": 0.8, "depth": 0.2}))
                .unwrap();
        assert_eq!(a, b);
    }
}
