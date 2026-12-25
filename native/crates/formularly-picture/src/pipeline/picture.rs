//! High-level picture pipeline: record + layout + SVG -> sealed payload, SVG
//! bytes and a deterministic high-DPI PNG carrying the same payload.

use serde_json::{Map, Value};

use crate::pipeline::canonical::canonical_json;
use crate::pipeline::error::{PictureError, Result};
use crate::pipeline::metrics::{LayoutBox, MetricsOptions, RenderMetrics};
use crate::pipeline::payload::{
    payload_to_record, record_to_payload_dict, validate_payload_value, PicturePayload,
    PNG_KEYWORD, PNG_METRICS_KEYWORD, PNG_SOFTWARE_KEYWORD,
};
use crate::pipeline::pngcodec::{embed_value_in_png, encode_rgba_png};
use crate::pipeline::raster::{placeholder_png, render_svg_to_rgba, RasterOptions};
use crate::pipeline::svg::embed_value_in_svg;

/// Options for building and rasterising an equation picture.
#[derive(Clone, Debug)]
pub struct PictureRenderOptions {
    /// Geometry options used when the layout box is converted to metrics.
    pub metrics: MetricsOptions,
    /// Rasterisation options (fonts, background, DPI).
    pub raster: RasterOptions,
    /// Metadata overrides (title, alt, description, lang); record fields are
    /// used for anything not set here.
    pub metadata: Option<Value>,
    /// Return the SVG bytes in the result.
    pub include_svg: bool,
    /// Return the PNG bytes in the result.
    pub include_png: bool,
    /// Embed the payload in the SVG metadata and the PNG text chunks.
    pub embed: bool,
}

impl Default for PictureRenderOptions {
    fn default() -> Self {
        PictureRenderOptions {
            metrics: MetricsOptions::default(),
            raster: RasterOptions::default(),
            metadata: None,
            include_svg: true,
            include_png: true,
            embed: true,
        }
    }
}

impl PictureRenderOptions {
    /// Reuse the geometry/typography settings stored in an existing render
    /// record, so a re-render keeps its sizes unless changed explicitly.
    pub fn from_metrics(metrics: &RenderMetrics) -> Self {
        PictureRenderOptions {
            metrics: MetricsOptions {
                font_size_pt: metrics.font_size_pt,
                dpi: metrics.dpi,
                padding_em: 0.0,
                color: metrics.color.clone(),
                font: metrics.font.clone(),
                engine: metrics.engine.clone(),
                engine_version: metrics.engine_version.clone(),
            },
            ..PictureRenderOptions::default()
        }
    }
}

/// A rendered Formularly equation picture (SVG and/or PNG) with its payload.
#[derive(Clone, Debug, PartialEq)]
pub struct EquationPicture {
    pub payload: PicturePayload,
    pub svg: Vec<u8>,
    pub png: Vec<u8>,
}

impl EquationPicture {
    pub fn metrics(&self) -> Result<RenderMetrics> {
        self.payload.metrics()
    }

    pub fn width_pt(&self) -> Result<f64> {
        Ok(self.metrics()?.width_pt)
    }

    pub fn height_pt(&self) -> Result<f64> {
        Ok(self.metrics()?.height_pt)
    }

    pub fn depth_pt(&self) -> Result<f64> {
        Ok(self.metrics()?.depth_pt)
    }

    pub fn baseline_from_top_pt(&self) -> Result<f64> {
        Ok(self.metrics()?.baseline_from_top_pt())
    }

    pub fn position_halfpoints(&self) -> Result<i64> {
        Ok(self.metrics()?.position_halfpoints())
    }

    pub fn baseline_record_16ths(&self) -> Result<i64> {
        Ok(self.metrics()?.baseline_record_16ths())
    }

    pub fn width_emu(&self) -> Result<i64> {
        Ok(self.metrics()?.width_emu())
    }

    pub fn height_emu(&self) -> Result<i64> {
        Ok(self.metrics()?.height_emu())
    }

    pub fn width_twips(&self) -> Result<i64> {
        Ok(self.metrics()?.width_twips())
    }

    pub fn height_twips(&self) -> Result<i64> {
        Ok(self.metrics()?.height_twips())
    }

    pub fn px_width(&self) -> Result<u32> {
        Ok(self.metrics()?.px_width)
    }

    pub fn px_height(&self) -> Result<u32> {
        Ok(self.metrics()?.px_height)
    }

    pub fn dpi(&self) -> Result<u32> {
        Ok(self.metrics()?.dpi)
    }

    pub fn title(&self) -> String {
        let metadata = &self.payload.metadata;
        for key in ["title", "alt", "description"] {
            if let Some(text) = metadata.get(key).and_then(Value::as_str) {
                if !text.is_empty() {
                    return text.to_string();
                }
            }
        }
        String::new()
    }

    /// Compact summary used in reports and command output.
    pub fn summary(&self) -> Result<Value> {
        let metrics = self.metrics()?;
        let mut map = Map::new();
        map.insert("id".into(), Value::String(self.payload.id.clone()));
        map.insert("rev".into(), Value::from(self.payload.rev));
        map.insert("kind".into(), Value::String(self.payload.kind.clone()));
        map.insert("width_pt".into(), float_value(metrics.width_pt));
        map.insert("height_pt".into(), float_value(metrics.height_pt));
        map.insert("depth_pt".into(), float_value(metrics.depth_pt));
        map.insert(
            "baseline_from_top_pt".into(),
            float_value(metrics.baseline_from_top_pt()),
        );
        map.insert(
            "baseline_record_16ths".into(),
            Value::from(metrics.baseline_record_16ths()),
        );
        map.insert(
            "position_halfpoints".into(),
            Value::from(metrics.position_halfpoints()),
        );
        map.insert("width_emu".into(), Value::from(metrics.width_emu()));
        map.insert("height_emu".into(), Value::from(metrics.height_emu()));
        map.insert("width_twips".into(), Value::from(metrics.width_twips()));
        map.insert("height_twips".into(), Value::from(metrics.height_twips()));
        map.insert("px_width".into(), Value::from(metrics.px_width));
        map.insert("px_height".into(), Value::from(metrics.px_height));
        map.insert("dpi".into(), Value::from(metrics.dpi));
        map.insert("svg_bytes".into(), Value::from(self.svg.len()));
        map.insert("png_bytes".into(), Value::from(self.png.len()));
        Ok(Value::Object(map))
    }
}

fn float_value(value: f64) -> Value {
    match serde_json::Number::from_f64(value) {
        Some(number) => Value::Number(number),
        None => Value::Null,
    }
}

fn non_empty_string(value: Option<&Value>) -> Option<String> {
    match value {
        Some(Value::String(text)) if !text.is_empty() => Some(text.clone()),
        _ => None,
    }
}

/// Compose the metadata object for a picture from a record and overrides.
pub fn metadata_for_record(record: &Value, overrides: Option<&Value>) -> Value {
    let rec = record.as_object();
    let mut map: Map<String, Value> = Map::new();
    if let Some(Value::Object(existing)) = rec.and_then(|r| r.get("metadata")) {
        for (key, value) in existing {
            map.insert(key.clone(), value.clone());
        }
    }
    if let Some(Value::Object(extra)) = overrides {
        for (key, value) in extra {
            map.insert(key.clone(), value.clone());
        }
    }
    let extra = rec
        .and_then(|r| r.get("extra"))
        .and_then(Value::as_object);
    if !map.contains_key("title") || map.get("title").and_then(Value::as_str) == Some("") {
        if let Some(title) = extra.and_then(|e| non_empty_string(e.get("title"))) {
            map.insert("title".into(), Value::String(title));
        }
    }
    if !map.contains_key("alt") || map.get("alt").and_then(Value::as_str) == Some("") {
        if let Some(alt) = extra.and_then(|e| {
            non_empty_string(e.get("alt"))
                .or_else(|| non_empty_string(e.get("description")))
                .or_else(|| non_empty_string(e.get("title")))
        }) {
            map.insert("alt".into(), Value::String(alt));
        }
    }
    if !map.contains_key("description") {
        if let Some(description) = extra.and_then(|e| non_empty_string(e.get("description"))) {
            map.insert("description".into(), Value::String(description));
        }
    }
    if !map.contains_key("lang") {
        map.insert("lang".into(), Value::String("en".to_string()));
    }
    let latex = rec
        .and_then(|r| r.get("latex"))
        .and_then(Value::as_str)
        .map(|text| text.trim().to_string())
        .filter(|text| !text.is_empty());
    let fallback_title = latex.unwrap_or_else(|| "Equation".to_string());
    if !map.contains_key("title") || map.get("title").and_then(Value::as_str) == Some("") {
        map.insert("title".into(), Value::String(fallback_title.clone()));
    }
    if !map.contains_key("alt") || map.get("alt").and_then(Value::as_str) == Some("") {
        let title = map
            .get("title")
            .and_then(Value::as_str)
            .unwrap_or("Equation")
            .to_string();
        map.insert("alt".into(), Value::String(title));
    }
    if !map.contains_key("description") {
        let alt = map
            .get("alt")
            .and_then(Value::as_str)
            .unwrap_or("Equation")
            .to_string();
        map.insert("description".into(), Value::String(alt));
    }
    Value::Object(map)
}

/// Validate a payload and rasterise the SVG at the payload's pixel size,
/// embedding the payload into both pictures.
pub fn render_picture_from_svg(
    svg: &str,
    payload: &PicturePayload,
    opts: &PictureRenderOptions,
) -> Result<EquationPicture> {
    let raw_value = payload.to_value()?;
    validate_payload_value(&raw_value, true, false)?;
    let metrics = RenderMetrics::from_value(
        raw_value
            .get("render")
            .ok_or_else(|| PictureError::payload("render must be an object"))?,
    )?;

    let svg_bytes = if opts.embed {
        embed_value_in_svg(svg, &raw_value, true)?
    } else {
        svg.as_bytes().to_vec()
    };
    let svg_text = String::from_utf8(svg_bytes.clone())
        .map_err(|_| PictureError::svg("SVG output is not UTF-8"))?;

    let mut png = Vec::new();
    if opts.include_png {
        let mut raster_opts = opts.raster.clone();
        raster_opts.width = Some(metrics.px_width);
        raster_opts.height = Some(metrics.px_height);
        let image = render_svg_to_rgba(&svg_text, &raster_opts)?;
        if image.width != metrics.px_width || image.height != metrics.px_height {
            return Err(PictureError::render(
                "rasterised pixel size disagrees with the payload render size",
            ));
        }
        png = if opts.embed {
            let payload_json = canonical_json(&raw_value)?;
            let software = crate::pipeline::software_text();
            let metrics_chunk = metrics.metrics_chunk_text()?;
            encode_rgba_png(
                image.width,
                image.height,
                &image.rgba,
                &[
                    (PNG_SOFTWARE_KEYWORD, software.as_str()),
                    (PNG_METRICS_KEYWORD, metrics_chunk.as_str()),
                ],
                &[(PNG_KEYWORD, payload_json.as_str())],
            )?
        } else {
            encode_rgba_png(image.width, image.height, &image.rgba, &[], &[])?
        };
    }

    let payload = PicturePayload::from_value(&raw_value, true, false)?;
    Ok(EquationPicture {
        payload,
        svg: if opts.include_svg {
            svg_bytes
        } else {
            Vec::new()
        },
        png,
    })
}

/// Like [`render_picture_from_svg`], but falls back to a deterministic
/// placeholder picture when the SVG cannot be rasterised.  The payload is
/// still embedded in every picture.
pub fn render_picture_from_svg_with_fallback(
    svg: &str,
    payload: &PicturePayload,
    opts: &PictureRenderOptions,
) -> Result<EquationPicture> {
    match render_picture_from_svg(svg, payload, opts) {
        Ok(picture) => Ok(picture),
        Err(error) if !matches!(error, PictureError::Render(_)) => Err(error),
        Err(_) => {
            let raw_value = payload.to_value()?;
            validate_payload_value(&raw_value, true, false)?;
            let metrics = RenderMetrics::from_value(
                raw_value
                    .get("render")
                    .ok_or_else(|| PictureError::payload("render must be an object"))?,
            )?;
            let svg_bytes = if opts.embed {
                embed_value_in_svg(svg, &raw_value, true)?
            } else {
                svg.as_bytes().to_vec()
            };
            let mut png = Vec::new();
            if opts.include_png {
                let height = metrics.height_pt.max(1e-9);
                let ratio = (metrics.baseline_from_top_pt() / height).clamp(0.05, 0.95);
                let base = placeholder_png(metrics.px_width, metrics.px_height, ratio);
                png = if opts.embed {
                    embed_value_in_png(&base, &raw_value, true, true)?
                } else {
                    base
                };
            }
            let payload = PicturePayload::from_value(&raw_value, true, false)?;
            Ok(EquationPicture {
                payload,
                svg: if opts.include_svg {
                    svg_bytes
                } else {
                    Vec::new()
                },
                png,
            })
        }
    }
}

/// Build a sealed payload from a record and layout box, then render the
/// picture.
pub fn render_picture(
    record: &Value,
    layout: LayoutBox,
    svg: &str,
    opts: &PictureRenderOptions,
) -> Result<EquationPicture> {
    let metrics = RenderMetrics::from_box(
        layout.width_em,
        layout.height_em,
        layout.depth_em,
        &opts.metrics,
    )?;
    let metadata = metadata_for_record(record, opts.metadata.as_ref());
    let value = record_to_payload_dict(record, &metrics.to_value(), Some(&metadata))?;
    let payload = PicturePayload::from_value(&value, true, false)?;
    render_picture_from_svg(svg, &payload, opts)
}

/// Build a sealed payload from a record that already carries its `render`
/// metrics (as produced by the editor's renderer), then render the picture.
pub fn render_picture_from_record(
    record: &Value,
    svg: &str,
    opts: &PictureRenderOptions,
) -> Result<EquationPicture> {
    let render = record
        .get("render")
        .ok_or_else(|| PictureError::payload("record has no render metrics"))?;
    let metrics = RenderMetrics::from_value(render)?;
    let metadata = metadata_for_record(record, opts.metadata.as_ref());
    let value = record_to_payload_dict(record, &metrics.to_value(), Some(&metadata))?;
    let payload = PicturePayload::from_value(&value, true, false)?;
    render_picture_from_svg(svg, &payload, opts)
}

/// Re-render an existing payload from a fresh SVG drawing, keeping its
/// identity and metadata.
pub fn rerender_picture(
    payload: &PicturePayload,
    svg: &str,
    bump_revision: bool,
    opts: &PictureRenderOptions,
) -> Result<EquationPicture> {
    let metrics = payload.metrics()?;
    let mut record = payload_to_record(payload)?;
    if bump_revision {
        if let Some(map) = record.as_object_mut() {
            map.insert("rev".into(), Value::from(payload.rev + 1));
        }
    }
    let layout = LayoutBox::new(
        metrics.width_em,
        (metrics.height_em - metrics.depth_em).max(0.0),
        metrics.depth_em,
    );
    let new_metrics = RenderMetrics::from_box(
        layout.width_em,
        layout.height_em,
        layout.depth_em,
        &opts.metrics,
    )?;
    let metadata = opts
        .metadata
        .clone()
        .unwrap_or_else(|| payload.metadata.clone());
    let value = record_to_payload_dict(&record, &new_metrics.to_value(), Some(&metadata))?;
    let new_payload = PicturePayload::from_value(&value, true, false)?;
    render_picture_from_svg(svg, &new_payload, opts)
}
