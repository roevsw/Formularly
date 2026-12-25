//! Convert the SVG produced by the editor's renderer into a [`Picture`].
//!
//! Only the element subset the renderer emits is interpreted: `svg`, `g`,
//! `text`, `rect`, `circle`, `line`, `path` and the Formularly `metadata`
//! element.  Coordinates are converted from CSS pixels (or em units when the
//! root carries `data-px-per-em`) into points.

use quick_xml::events::Event;
use quick_xml::Reader;

use crate::color::Color;
use crate::draw::{Op, Picture, DEFAULT_COLOR};
use crate::error::PictureError;
use crate::geom::{Affine, Point};
use crate::path::Path;

/// Options for [`Picture::from_svg_with`].
#[derive(Clone, Debug, Default)]
pub struct SvgOptions {
    /// Em size in points used to convert pixels (default 12 pt).
    pub font_size_pt: Option<f64>,
    /// Explicit picture size in points; overrides the SVG viewBox conversion.
    pub width_pt: Option<f64>,
    pub height_pt: Option<f64>,
    /// Explicit baseline depth in points; overrides the root group translation.
    pub depth_pt: Option<f64>,
    /// Payload override; when `None` the Formularly `<metadata>` element is used.
    pub payload: Option<Vec<u8>>,
    /// Override the text face written into metafile font records.
    pub font: Option<String>,
    /// Override the default paint colour.
    pub color: Option<Color>,
}

struct Attrs(Vec<(String, String)>);

impl Attrs {
    fn parse(e: &quick_xml::events::BytesStart<'_>) -> Result<Self, PictureError> {
        let mut out = Vec::new();
        for attr in e.attributes() {
            let attr = attr.map_err(|err| PictureError::Svg(err.to_string()))?;
            let key = String::from_utf8_lossy(attr.key.local_name().as_ref()).to_string();
            let value = attr
                .unescape_value()
                .map_err(|err| PictureError::Svg(err.to_string()))?
                .into_owned();
            out.push((key, value));
        }
        Ok(Attrs(out))
    }

    fn get(&self, key: &str) -> Option<&str> {
        self.0.iter().find(|(k, _)| k == key).map(|(_, v)| v.as_str())
    }

    fn num(&self, key: &str) -> Option<f64> {
        self.get(key).and_then(|v| v.trim().parse::<f64>().ok())
    }
}

fn parse_dasharray(value: Option<&str>, scale: f64) -> Option<Vec<f64>> {
    let raw = value?.trim();
    if raw.is_empty() || raw.eq_ignore_ascii_case("none") {
        return None;
    }
    let mut out = Vec::new();
    for part in raw.split(|c: char| c.is_ascii_whitespace() || c == ',') {
        if part.is_empty() {
            continue;
        }
        let v = part.parse::<f64>().ok()?;
        out.push(v * scale);
    }
    if out.is_empty() {
        None
    } else {
        Some(out)
    }
}

fn parse_cap(v: Option<&str>) -> crate::draw::LineCap {
    match v.unwrap_or("butt") {
        "round" => crate::draw::LineCap::Round,
        "square" => crate::draw::LineCap::Square,
        _ => crate::draw::LineCap::Butt,
    }
}

fn parse_join(v: Option<&str>) -> crate::draw::LineJoin {
    match v.unwrap_or("miter") {
        "round" => crate::draw::LineJoin::Round,
        "bevel" => crate::draw::LineJoin::Bevel,
        _ => crate::draw::LineJoin::Miter,
    }
}

fn paint(value: Option<&str>, default: Color) -> Result<Option<Color>, PictureError> {
    match value {
        None => Ok(None),
        Some(s) => {
            let t = s.trim();
            if t.eq_ignore_ascii_case("none") || t.eq_ignore_ascii_case("transparent") {
                Ok(None)
            } else {
                Color::parse(t, default)
                    .map(Some)
                    .ok_or_else(|| PictureError::Color(t.to_string()))
            }
        }
    }
}

struct TextAccum {
    attrs: Attrs,
    transform: Affine,
    text: String,
}

fn push_op(
    elem: &str,
    attrs: &Attrs,
    current: &Affine,
    default_color: Color,
    out: &mut Vec<Op>,
) -> Result<(), PictureError> {
    let scale = current.scale_factor();
    match elem {
        "path" => {
            let d = attrs.get("d").unwrap_or("");
            if d.trim().is_empty() {
                return Ok(());
            }
            let path = Path::parse(d)?;
            let local = current.multiply(&attrs_transform(attrs)?);
            let has_paint_attr = attrs.get("fill").is_some() || attrs.get("stroke").is_some();
            let fill = paint(attrs.get("fill"), default_color)?;
            let stroke = paint(attrs.get("stroke"), default_color)?;
            let (fill, stroke) = if !has_paint_attr {
                (Some(default_color), None)
            } else {
                (fill, stroke)
            };
            let width = attrs.num("stroke-width").unwrap_or(1.0) * scale;
            out.push(Op::Path {
                path: path.transform(&local),
                fill,
                stroke,
                width,
                linecap: parse_cap(attrs.get("stroke-linecap")),
                linejoin: parse_join(attrs.get("stroke-linejoin")),
                dash: parse_dasharray(attrs.get("stroke-dasharray"), scale),
                even_odd: attrs.get("fill-rule") == Some("evenodd"),
            });
        }
        "rect" => {
            let x = attrs.num("x").unwrap_or(0.0);
            let y = attrs.num("y").unwrap_or(0.0);
            let w = attrs.num("width").unwrap_or(0.0);
            let h = attrs.num("height").unwrap_or(0.0);
            if w <= 0.0 || h <= 0.0 {
                return Ok(());
            }
            let rx = attrs.num("rx").unwrap_or(0.0);
            let ry = attrs.num("ry").unwrap_or(rx);
            let local = current.multiply(&attrs_transform(attrs)?);
            let fill = paint(attrs.get("fill"), default_color)?;
            let stroke = paint(attrs.get("stroke"), default_color)?;
            let width = attrs.num("stroke-width").unwrap_or(1.0) * scale;
            let dash = parse_dasharray(attrs.get("stroke-dasharray"), scale);
            if rx > 0.0 || ry > 0.0 {
                let path = Path::rounded_rect(x, y, w, h, rx, ry).transform(&local);
                out.push(Op::Path {
                    path,
                    fill,
                    stroke,
                    width,
                    linecap: crate::draw::LineCap::Round,
                    linejoin: crate::draw::LineJoin::Round,
                    dash,
                    even_odd: false,
                });
            } else {
                let p0 = local.apply(Point::new(x, y));
                let p1 = local.apply(Point::new(x + w, y + h));
                out.push(Op::Rect {
                    x: p0.x.min(p1.x),
                    y: p0.y.min(p1.y),
                    w: (p1.x - p0.x).abs(),
                    h: (p1.y - p0.y).abs(),
                    fill,
                    stroke,
                    width,
                    dash,
                });
            }
        }
        "circle" => {
            let cx = attrs.num("cx").unwrap_or(0.0);
            let cy = attrs.num("cy").unwrap_or(0.0);
            let r = attrs.num("r").unwrap_or(0.0);
            if r <= 0.0 {
                return Ok(());
            }
            let local = current.multiply(&attrs_transform(attrs)?);
            let c = local.apply(Point::new(cx, cy));
            let fill = match attrs.get("fill") {
                None => Some(default_color),
                Some(_) => paint(attrs.get("fill"), default_color)?,
            };
            let stroke = paint(attrs.get("stroke"), default_color)?;
            let width = attrs.num("stroke-width").unwrap_or(1.0) * scale;
            out.push(Op::Circle { cx: c.x, cy: c.y, r: r * local.scale_factor(), fill, stroke, width });
        }
        "line" => {
            let x1 = attrs.num("x1").unwrap_or(0.0);
            let y1 = attrs.num("y1").unwrap_or(0.0);
            let x2 = attrs.num("x2").unwrap_or(0.0);
            let y2 = attrs.num("y2").unwrap_or(0.0);
            let local = current.multiply(&attrs_transform(attrs)?);
            let stroke = match paint(attrs.get("stroke"), default_color)? {
                Some(c) => Some(c),
                None if attrs.get("stroke").is_none() => Some(default_color),
                None => None,
            };
            let width = attrs.num("stroke-width").unwrap_or(1.0) * scale;
            if stroke.is_some() {
                let path = Path::from_segments(vec![
                    crate::path::Segment::MoveTo(local.apply(Point::new(x1, y1))),
                    crate::path::Segment::LineTo(local.apply(Point::new(x2, y2))),
                ]);
                out.push(Op::Path {
                    path,
                    fill: None,
                    stroke,
                    width,
                    linecap: parse_cap(attrs.get("stroke-linecap")),
                    linejoin: parse_join(attrs.get("stroke-linejoin")),
                    dash: parse_dasharray(attrs.get("stroke-dasharray"), scale),
                    even_odd: false,
                });
            }
        }
        _ => {}
    }
    Ok(())
}

fn attrs_transform(attrs: &Attrs) -> Result<Affine, PictureError> {
    match attrs.get("transform") {
        None => Ok(Affine::IDENTITY),
        Some(s) if s.trim().is_empty() => Ok(Affine::IDENTITY),
        Some(s) => Affine::parse_svg(s).ok_or_else(|| PictureError::Svg(format!("invalid transform {s:?}"))),
    }
}

fn parse_viewbox(value: &str) -> Option<(f64, f64, f64, f64)> {
    let parts: Vec<f64> = value
        .split(|c: char| c.is_ascii_whitespace() || c == ',')
        .filter(|p| !p.is_empty())
        .map(|p| p.parse::<f64>().ok())
        .collect::<Option<Vec<f64>>>()?;
    match parts.as_slice() {
        [x, y, w, h] => Some((*x, *y, *w, *h)),
        _ => None,
    }
}

impl Picture {
    /// Parse the editor renderer's SVG output with default options.
    pub fn from_svg(svg: &str) -> Result<Picture, PictureError> {
        Picture::from_svg_with(svg, &SvgOptions::default())
    }

    /// Parse an SVG document (the renderer's element subset) into a picture.
    pub fn from_svg_with(svg: &str, opts: &SvgOptions) -> Result<Picture, PictureError> {
        let mut reader = Reader::from_str(svg);
        reader.config_mut().trim_text(false);
        // Find the root <svg> element first.
        let mut root_attrs: Option<Attrs> = None;
        loop {
            match reader.read_event().map_err(|e| PictureError::Svg(e.to_string()))? {
                Event::Start(e) | Event::Empty(e) => {
                    if e.name().local_name().as_ref() == b"svg" {
                        root_attrs = Some(Attrs::parse(&e)?);
                    }
                    break;
                }
                Event::Eof => return Err(PictureError::Svg("missing <svg> element".into())),
                _ => {}
            }
        }
        let root = root_attrs.ok_or_else(|| PictureError::Svg("missing <svg> element".into()))?;
        let font_size_pt = opts.font_size_pt.unwrap_or(12.0);
        if !(font_size_pt.is_finite() && font_size_pt > 0.0) {
            return Err(PictureError::Svg("font_size_pt must be positive".into()));
        }
        let (vb_x, vb_y, vb_w, vb_h) = if let Some(vb) = root.get("viewBox").and_then(parse_viewbox) {
            vb
        } else {
            let w = root.num("width").unwrap_or(0.0);
            let h = root.num("height").unwrap_or(0.0);
            if w <= 0.0 || h <= 0.0 {
                return Err(PictureError::Svg("SVG has neither viewBox nor width/height".into()));
            }
            (0.0, 0.0, w, h)
        };
        if vb_w <= 0.0 || vb_h <= 0.0 {
            return Err(PictureError::Svg("SVG viewBox has zero size".into()));
        }
        let default_color = match opts.color {
            Some(c) => c,
            None => root
                .get("color")
                .or_else(|| root.get("fill"))
                .and_then(|s| Color::parse(s, DEFAULT_COLOR))
                .unwrap_or(DEFAULT_COLOR),
        };
        let (pt_per_px_x, pt_per_px_y) = match (root.get("data-px-per-em").and_then(|s| s.trim().parse::<f64>().ok()), root.num("data-px-per-em")) {
            (Some(s), _) if s > 0.0 => (font_size_pt / s, font_size_pt / s),
            _ => (0.75, 0.75),
        };
        let width_pt = opts.width_pt.unwrap_or(vb_w * pt_per_px_x);
        let height_pt = opts.height_pt.unwrap_or(vb_h * pt_per_px_y);
        if !(width_pt.is_finite() && width_pt > 0.0 && height_pt.is_finite() && height_pt > 0.0) {
            return Err(PictureError::Svg("computed picture size is invalid".into()));
        }
        let sx = width_pt / vb_w;
        let sy = height_pt / vb_h;
        let base = Affine::scale(sx, sy).multiply(&Affine::translate(-vb_x, -vb_y));

        let mut ops: Vec<Op> = Vec::new();
        let mut stack: Vec<Affine> = Vec::new();
        let mut current = base;
        let mut text_acc: Option<TextAccum> = None;
        let mut metadata: Option<String> = None;
        let mut in_metadata = false;
        let mut baseline_px: Option<f64> = None;
        let mut first_g_seen = false;
        let mut root_g_scale = (1.0f64, 1.0f64);
        loop {
            match reader.read_event().map_err(|e| PictureError::Svg(e.to_string()))? {
                Event::Start(e) => {
                    let name_bytes = e.name().local_name().as_ref().to_vec();
                    let name = String::from_utf8_lossy(&name_bytes).to_string();
                    match name.as_str() {
                        "g" => {
                            let attrs = Attrs::parse(&e)?;
                            let t = attrs_transform(&attrs)?;
                            if !first_g_seen {
                                first_g_seen = true;
                                if baseline_px.is_none() && t.b.abs() < 1e-9 && t.c.abs() < 1e-9 {
                                    baseline_px = Some(t.f + vb_y);
                                    root_g_scale = (t.a, t.d);
                                }
                            }
                            stack.push(current);
                            current = current.multiply(&t);
                        }
                        "text" => {
                            let attrs = Attrs::parse(&e)?;
                            let t = attrs_transform(&attrs)?;
                            text_acc = Some(TextAccum { attrs, transform: t, text: String::new() });
                        }
                        "metadata" => {
                            let attrs = Attrs::parse(&e)?;
                            in_metadata = attrs.get("id") == Some("formularly-equation");
                        }
                        "svg" => {
                            let attrs = Attrs::parse(&e)?;
                            if let Some(t) = Some(attrs_transform(&attrs)?) {
                                stack.push(current);
                                current = current.multiply(&t);
                            }
                        }
                        _ => {
                            if name == "style" || name == "title" || name == "desc" {
                                // Skipped text elements.
                            } else {
                                let attrs = Attrs::parse(&e)?;
                                push_op(&name, &attrs, &current, default_color, &mut ops)?;
                            }
                        }
                    }
                }
                Event::Empty(e) => {
                    let name_bytes = e.name().local_name().as_ref().to_vec();
                    let name = String::from_utf8_lossy(&name_bytes).to_string();
                    let attrs = Attrs::parse(&e)?;
                    if name == "g" {
                        let t = attrs_transform(&attrs)?;
                        if !first_g_seen {
                            first_g_seen = true;
                            if baseline_px.is_none() && t.b.abs() < 1e-9 && t.c.abs() < 1e-9 {
                                baseline_px = Some(t.f + vb_y);
                                root_g_scale = (t.a, t.d);
                            }
                        }
                        current = current.multiply(&t);
                    } else if name == "metadata" {
                        // empty metadata carries nothing
                    } else {
                        push_op(&name, &attrs, &current, default_color, &mut ops)?;
                    }
                }
                Event::End(e) => {
                    let name_bytes = e.name().local_name().as_ref().to_vec();
                    let name = String::from_utf8_lossy(&name_bytes).to_string();
                    match name.as_str() {
                        "g" => {
                            if let Some(prev) = stack.pop() {
                                current = prev;
                            }
                        }
                        "svg" => {
                            if let Some(prev) = stack.pop() {
                                current = prev;
                            }
                        }
                        "text" => {
                            if let Some(acc) = text_acc.take() {
                                let text = acc.text.trim_matches('\n').to_string();
                                if !text.is_empty() {
                                    let x = acc.attrs.num("x").unwrap_or(0.0);
                                    let y = acc.attrs.num("y").unwrap_or(0.0);
                                    let t = acc.transform;
                                    let local = t.apply(Point::new(x, y));
                                    let p = current.apply(local);
                                    let size_px = acc.attrs.num("font-size").unwrap_or(16.0);
                                    let scale = current.scale_factor();
                                    let size = size_px * scale;
                                    let sx = if t.a.abs() > 1e-12 { t.a.hypot(t.b) } else { 1.0 };
                                    let sy = if t.d.abs() > 1e-12 { t.c.hypot(t.d) } else { 1.0 };
                                    let fill = paint(acc.attrs.get("fill"), default_color)?
                                        .unwrap_or(default_color);
                                    let style = acc.attrs.get("font-style").unwrap_or("");
                                    let family = acc.attrs.get("font-family").unwrap_or("");
                                    ops.push(Op::Text {
                                        x: p.x,
                                        y: p.y,
                                        text,
                                        size,
                                        color: fill,
                                        italic: style.contains("italic"),
                                        bold: style.contains("bold"),
                                        mono: family.to_ascii_lowercase().contains("mono"),
                                        sx,
                                        sy,
                                        dx: None,
                                    });
                                }
                            }
                        }
                        "metadata" => {
                            in_metadata = false;
                        }
                        _ => {}
                    }
                }
                Event::Text(e) => {
                    let raw = e.unescape().map_err(|err| PictureError::Svg(err.to_string()))?;
                    if in_metadata {
                        metadata.get_or_insert_with(String::new).push_str(raw.as_ref());
                    } else if let Some(acc) = text_acc.as_mut() {
                        acc.text.push_str(raw.as_ref());
                    }
                }
                Event::CData(e) => {
                    let raw = String::from_utf8_lossy(e.as_ref()).to_string();
                    if in_metadata {
                        metadata.get_or_insert_with(String::new).push_str(&raw);
                    } else if let Some(acc) = text_acc.as_mut() {
                        acc.text.push_str(&raw);
                    }
                }
                Event::Eof => break,
                _ => {}
            }
        }
        let _ = root_g_scale;
        let depth_pt = match opts.depth_pt {
            Some(d) => d,
            None => match baseline_px {
                Some(b) => {
                    let depth_px = (vb_y + vb_h - b).max(0.0);
                    depth_px * sy
                }
                None => height_pt * 0.25,
            },
        };
        let payload = match &opts.payload {
            Some(p) => p.clone(),
            None => metadata
                .as_deref()
                .map(|s| s.trim().as_bytes().to_vec())
                .unwrap_or_default(),
        };
        let mut picture = Picture::new(width_pt, height_pt, depth_pt);
        picture.ops = ops;
        picture.color = default_color;
        picture.payload = payload;
        if let Some(font) = &opts.font {
            picture.font = font.clone();
        }
        picture.validate()?;
        Ok(picture)
    }
}
