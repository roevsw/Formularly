//! Draw-list JSON, SVG input, colours, transforms and metrics.

mod common;

use common::sample_picture;
use formularly_picture::{
    write_emf, write_wmf, Affine, Color, EmfFile, FontFace, FontSet, LineCap, LineJoin, Op, Path,
    Picture, PictureError, Point, Segment, SvgOptions, WmfFile,
};

#[test]
fn layout_json_maps_em_units_to_picture_points() {
    let json = r##"{
      "layout": {
        "w": 8.0, "h": 2.0, "d": 0.5,
        "ops": [
          { "t": "rule", "x": 0, "y": -0.1, "w": 8, "h": 0.06 },
          { "t": "text", "x": 1, "y": 0, "text": "x", "size": 1, "color": "#111827" },
          { "t": "group", "x": 2, "y": 0, "ops": [
              { "t": "rect", "x": 0, "y": -1, "w": 1, "h": 1, "fill": "#ff0000" }
          ]},
          { "t": "path", "d": "M 0 0 L 1 0", "stroke": "#00ff00", "width": 0.05 }
        ]
      },
      "font_size_pt": 12.0,
      "padding_em": 0.2,
      "payload": { "b": 1, "a": 2 }
    }"##;
    let p = Picture::from_layout_json(json).unwrap();
    assert!((p.width_pt - 100.8).abs() < 1e-9);
    assert!((p.height_pt - 34.8).abs() < 1e-9);
    assert!((p.depth_pt - 8.4).abs() < 1e-9);
    assert_eq!(p.baseline_16ths(), 134); // 8.4 × 16 = 134.4 → 134
    assert_eq!(p.position_halfpoints(), -17); // 8.4 × 2 = 16.8 → 17
    assert_eq!(p.payload, br#"{"a":2,"b":1}"#);
    assert_eq!(p.ops.len(), 4);
    match &p.ops[0] {
        Op::Rect { x, y, w, h, fill, .. } => {
            assert!((x - 2.4).abs() < 1e-9 && (y - 25.2).abs() < 1e-9);
            assert!((w - 96.0).abs() < 1e-9 && (h - 0.72).abs() < 1e-9);
            assert_eq!(*fill, Some(Color::rgb(0x11, 0x18, 0x27)));
        }
        other => panic!("unexpected {other:?}"),
    }
    match &p.ops[1] {
        Op::Text { x, y, text, size, .. } => {
            assert!((x - 14.4).abs() < 1e-9 && (y - 26.4).abs() < 1e-9);
            assert_eq!(text, "x");
            assert!((size - 12.0).abs() < 1e-9);
        }
        other => panic!("unexpected {other:?}"),
    }
    match &p.ops[2] {
        Op::Rect { x, y, w, h, fill, .. } => {
            assert!((x - 26.4).abs() < 1e-9 && (y - 14.4).abs() < 1e-9);
            assert!((w - 12.0).abs() < 1e-9 && (h - 12.0).abs() < 1e-9);
            assert_eq!(*fill, Some(Color::rgb(255, 0, 0)));
        }
        other => panic!("unexpected {other:?}"),
    }
    match &p.ops[3] {
        Op::Path { path, stroke, width, .. } => {
            let subs = path.to_subpaths();
            assert_eq!(subs.len(), 1);
            assert!((subs[0].start.x - 2.4).abs() < 1e-9);
            assert!((subs[0].start.y - 26.4).abs() < 1e-9);
            assert!((subs[0].curves[0].end().x - 14.4).abs() < 1e-9);
            assert_eq!(*stroke, Some(Color::rgb(0, 255, 0)));
            assert!((width - 0.6).abs() < 1e-9);
            assert_eq!(p.ops.len(), 4);
        }
        other => panic!("unexpected {other:?}"),
    }
    // The picture can be written without problems.
    assert!(!write_emf(&p).unwrap().is_empty());
    assert!(!write_wmf(&p).unwrap().is_empty());
}

#[test]
fn normalized_json_uses_point_coordinates() {
    let json = r##"{
      "width_pt": 50.0, "height_pt": 20.0, "depth_pt": 5.0,
      "payload_text": "{\"id\":\"eq_norm\"}",
      "ops": [
        { "t": "rect", "x": 1, "y": 2, "w": 10, "h": 4, "rx": 1, "fill": "#123456" },
        { "t": "circle", "x": 30, "y": 10, "r": 3, "fill": "none", "stroke": "#ff0000", "width": 0.5 },
        { "t": "vline", "x": 5, "y0": 1, "y1": 19, "width": 0.25, "dash": "dash" },
        { "t": "hline", "x0": 1, "x1": 49, "y": 18, "width": 0.2, "dash": "dot" },
        { "t": "placeholder", "x": 2, "y": 2, "w": 4, "h": 4 }
      ]
    }"##;
    let p = Picture::from_json(json).unwrap();
    assert_eq!((p.width_pt, p.height_pt, p.depth_pt), (50.0, 20.0, 5.0));
    assert_eq!(p.payload, br#"{"id":"eq_norm"}"#.to_vec());
    assert_eq!(p.ops.len(), 5);
    // Rounded rectangle becomes a path with curves.
    match &p.ops[0] {
        Op::Path { path, fill, .. } => {
            assert_eq!(*fill, Some(Color::rgb(0x12, 0x34, 0x56)));
            assert!(!path.to_subpaths()[0].curves.is_empty());
        }
        other => panic!("unexpected {other:?}"),
    }
    match &p.ops[1] {
        Op::Circle { cx, cy, r, fill, stroke, width } => {
            assert_eq!((*cx, *cy, *r), (30.0, 10.0, 3.0));
            assert_eq!(*fill, None);
            assert_eq!(*stroke, Some(Color::rgb(255, 0, 0)));
            assert_eq!(*width, 0.5);
        }
        other => panic!("unexpected {other:?}"),
    }
    match &p.ops[2] {
        Op::Path { dash, width, .. } => {
            assert_eq!(*width, 0.25);
            let d = dash.as_ref().unwrap();
            assert_eq!(d.len(), 2);
            assert!((d[0] - 0.18).abs() < 1e-9 && (d[1] - 0.12).abs() < 1e-9);
        }
        other => panic!("unexpected {other:?}"),
    }
    match &p.ops[3] {
        Op::Path { dash, .. } => {
            let d = dash.as_ref().unwrap();
            assert!((d[0] - 0.05).abs() < 1e-9 && (d[1] - 0.10).abs() < 1e-9);
        }
        other => panic!("unexpected {other:?}"),
    }
    match &p.ops[4] {
        Op::Rect { dash, stroke, fill, .. } => {
            assert!(dash.is_some());
            assert!(stroke.is_some());
            assert!(fill.is_none());
        }
        other => panic!("unexpected {other:?}"),
    }
}

#[test]
fn payload_json_is_canonicalised_like_the_editor() {
    use formularly_picture::{canonical_json, canonical_number};
    assert_eq!(canonical_number(0.0), "0");
    assert_eq!(canonical_number(-0.0), "0");
    assert_eq!(canonical_number(96.0), "96");
    assert_eq!(canonical_number(96.3), "96.3");
    assert_eq!(canonical_number(0.1234567890123), "0.123456789012");
    assert_eq!(canonical_number(-12.5), "-12.5");
    let v: serde_json::Value = serde_json::from_str(r#"{"b": [1, 2.5, true, null], "a": {"z": 1.0, "y": "x"}}"#).unwrap();
    assert_eq!(canonical_json(&v), r#"{"a":{"y":"x","z":1},"b":[1,2.5,true,null]}"#);
    // Payload values go through the canonical encoder.
    let p = Picture::from_json(r#"{"width_pt": 10, "height_pt": 10, "ops": [], "payload": {"w": 96.0, "id": "eq"}}"#).unwrap();
    assert_eq!(p.payload, br#"{"id":"eq","w":96}"#.to_vec());
}

#[test]
fn em_fields_are_converted_with_font_size() {
    let json = r##"{"width_em": 4.0, "height_em": 2.0, "depth_em": 0.5, "font_size_pt": 10.0, "ops": []}"##;
    let p = Picture::from_json(json).unwrap();
    assert_eq!((p.width_pt, p.height_pt, p.depth_pt), (40.0, 20.0, 5.0));
    assert_eq!(p.baseline_16ths(), 80);
}

#[test]
fn svg_renderer_output_is_parsed() {
    let svg = r##"<svg xmlns="http://www.w3.org/2000/svg" class="eqe-svg" viewBox="0 0 24 24" width="24" height="24" data-px-per-em="24" data-left-pad="0.2"><title>t</title><desc>x</desc><metadata id="formularly-equation">{"id":"eq_svg"}</metadata><g transform="translate(4.8 14.4)" fill="#111827" color="#111827"><text x="0" y="0" font-size="24" fill="#111827" font-family="'STIX Two Math', serif">x</text><rect x="2" y="-2" width="4" height="2" fill="#ff0000"/><path d="M 0 8 L 8 8" fill="none" stroke="#0000ff" stroke-width="2"/><circle cx="20" cy="4" r="2" fill="#00ff00"/><line x1="0" y1="0" x2="4" y2="0" stroke="#123456" stroke-width="1"/></g></svg>"##;
    let p = Picture::from_svg(svg).unwrap();
    assert!((p.width_pt - 12.0).abs() < 1e-9);
    assert!((p.height_pt - 12.0).abs() < 1e-9);
    assert!((p.depth_pt - 4.8).abs() < 1e-9);
    assert_eq!(p.payload, br#"{"id":"eq_svg"}"#.to_vec());
    assert_eq!(p.ops.len(), 5);
    match &p.ops[0] {
        Op::Text { x, y, text, size, .. } => {
            assert!((x - 2.4).abs() < 1e-9 && (y - 7.2).abs() < 1e-9);
            assert_eq!(text, "x");
            assert!((size - 12.0).abs() < 1e-9);
        }
        other => panic!("unexpected {other:?}"),
    }
    match &p.ops[1] {
        Op::Rect { x, y, w, h, fill, .. } => {
            assert!((x - 3.4).abs() < 1e-9 && (y - 6.2).abs() < 1e-9);
            assert!((w - 2.0).abs() < 1e-9 && (h - 1.0).abs() < 1e-9);
            assert_eq!(*fill, Some(Color::rgb(255, 0, 0)));
        }
        other => panic!("unexpected {other:?}"),
    }
    match &p.ops[2] {
        Op::Path { path, stroke, width, .. } => {
            let sp = &path.to_subpaths()[0];
            assert!((sp.start.x - 2.4).abs() < 1e-9 && (sp.start.y - 11.2).abs() < 1e-9);
            assert!((sp.curves[0].end().x - 6.4).abs() < 1e-9);
            assert_eq!(*stroke, Some(Color::rgb(0, 0, 255)));
            assert!((width - 1.0).abs() < 1e-9);
        }
        other => panic!("unexpected {other:?}"),
    }
    match &p.ops[3] {
        Op::Circle { cx, cy, r, fill, .. } => {
            assert!((cx - 12.4).abs() < 1e-9 && (cy - 9.2).abs() < 1e-9 && (r - 1.0).abs() < 1e-9);
            assert_eq!(*fill, Some(Color::rgb(0, 255, 0)));
        }
        other => panic!("unexpected {other:?}"),
    }
    match &p.ops[4] {
        Op::Path { stroke, width, .. } => {
            assert_eq!(*stroke, Some(Color::rgb(0x12, 0x34, 0x56)));
            assert!((width - 0.5).abs() < 1e-9);
        }
        other => panic!("unexpected {other:?}"),
    }
}

#[test]
fn svg_options_override_size_font_and_payload() {
    let svg = r##"<svg viewBox="0 0 24 12" data-px-per-em="24"><g transform="translate(0 8)"><text x="1" y="0" font-size="12">a</text></g></svg>"##;
    let opts = SvgOptions {
        font_size_pt: Some(24.0),
        width_pt: None,
        height_pt: None,
        depth_pt: Some(3.0),
        payload: Some(b"{\"id\":\"override\"}".to_vec()),
        font: Some("STIX Two Math".into()),
        color: Some(Color::rgb(1, 2, 3)),
    };
    let p = Picture::from_svg_with(svg, &opts).unwrap();
    assert_eq!((p.width_pt, p.height_pt, p.depth_pt), (24.0, 12.0, 3.0));
    assert_eq!(p.font, "STIX Two Math");
    assert_eq!(p.payload, br#"{"id":"override"}"#.to_vec());
    match &p.ops[0] {
        Op::Text { x, y, size, .. } => {
            assert!((x - 1.0).abs() < 1e-9 && (y - 8.0).abs() < 1e-9);
            assert!((size - 12.0).abs() < 1e-9);
        }
        other => panic!("unexpected {other:?}"),
    }
}

#[test]
fn colours_parse_css_forms() {
    let cur = Color::rgb(0x10, 0x20, 0x30);
    assert_eq!(Color::parse("#abc", cur), Some(Color::rgb(170, 187, 204)));
    assert_eq!(Color::parse("#112233", cur), Some(Color::rgb(0x11, 0x22, 0x33)));
    assert_eq!(Color::parse("#11223380", cur), Some(Color::rgba(0x11, 0x22, 0x33, 0x80)));
    assert_eq!(Color::parse("#1234", cur), Some(Color::rgba(0x11, 0x22, 0x33, 0x44)));
    assert_eq!(Color::parse("rgb(255, 128, 0)", cur), Some(Color::rgb(255, 128, 0)));
    assert_eq!(Color::parse("rgba(255, 0, 0, 0.5)", cur), Some(Color::rgba(255, 0, 0, 128)));
    assert_eq!(Color::parse("rgb(50%, 0%, 100%)", cur), Some(Color::rgb(128, 0, 255)));
    assert_eq!(Color::parse("currentColor", cur), Some(cur));
    assert_eq!(Color::parse("none", cur), None);
    assert_eq!(Color::parse("transparent", cur), None);
    assert_eq!(Color::parse("red", cur), Some(Color::rgb(255, 0, 0)));
    assert_eq!(Color::parse("bogus", cur), None);
    assert_eq!(Color::rgb(0x11, 0x18, 0x27).colorref(), 0x0027_1811);
    assert_eq!(Color::rgb(0x11, 0x18, 0x27).to_css(), "#111827");
}

#[test]
fn affine_parses_svg_transform_lists() {
    let t = Affine::parse_svg("translate(10 20) scale(2)").unwrap();
    let p = t.apply(Point::new(1.0, 1.0));
    assert!((p.x - 12.0).abs() < 1e-9 && (p.y - 22.0).abs() < 1e-9);
    let m = Affine::parse_svg("matrix(1 2 3 4 5 6)").unwrap();
    assert_eq!((m.a, m.b, m.c, m.d, m.e, m.f), (1.0, 2.0, 3.0, 4.0, 5.0, 6.0));
    let r = Affine::parse_svg("rotate(90)").unwrap();
    let p = r.apply(Point::new(1.0, 0.0));
    assert!(p.x.abs() < 1e-9 && (p.y - 1.0).abs() < 1e-9);
    assert!(Affine::parse_svg("bogus(1)").is_none());
    // Composition order: self ∘ other applies other first.
    let t = Affine::translate(5.0, 0.0).multiply(&Affine::scale(2.0, 2.0));
    assert_eq!(t.apply(Point::new(1.0, 0.0)), Point::new(7.0, 0.0));
    assert!((Affine::scale(2.0, 8.0).scale_factor() - 4.0).abs() < 1e-9);
}

#[test]
fn derived_metrics_match_document_units() {
    let p = Picture::new(96.3, 34.6, 12.0);
    assert_eq!(p.baseline_16ths(), 192);
    assert_eq!(p.position_halfpoints(), -24);
    assert_eq!(p.width_twips(), 1926);
    assert_eq!(p.height_twips(), 692);
    assert_eq!(p.width_emu(), 1_223_010);
    assert_eq!(p.height_emu(), 439_420);
    assert!((p.baseline_from_top_pt() - 22.6).abs() < 1e-9);
    // Half-up rounding for negative positions: 0.75 pt → 1.5 half-points → 2.
    let q = Picture::new(10.0, 10.0, 0.75);
    assert_eq!(q.position_halfpoints(), -2);
    assert_eq!(q.baseline_16ths(), 12);
}

#[test]
fn invalid_input_reports_errors() {
    assert!(Picture::from_json("{").is_err());
    assert!(Picture::from_json(r#"{"width_pt": 10, "height_pt": 10, "ops": []}"#).is_ok());
    assert!(Picture::from_json(r#"{"ops": []}"#).is_err());
    // depth larger than height
    let err = Picture::from_json(r#"{"width_pt": 10, "height_pt": 10, "depth_pt": 11, "ops": []}"#);
    assert!(err.is_err());
    // unknown colour
    let err = Picture::from_json(r#"{"width_pt": 10, "height_pt": 10, "ops": [], "color": "nope"}"#);
    assert!(matches!(err, Err(PictureError::Color(_))));
    // unknown op kinds are ignored
    let p = Picture::from_json(r#"{"width_pt": 10, "height_pt": 10, "ops": [{"t": "mystery", "x": 1}]}"#).unwrap();
    assert!(p.ops.is_empty());
    // missing t
    assert!(Picture::from_json(r#"{"width_pt": 10, "height_pt": 10, "ops": [{"x": 1}]}"#).is_err());
    // bad path data
    assert!(Picture::from_json(r#"{"width_pt": 10, "height_pt": 10, "ops": [{"t": "path", "d": "M 1"}]}"#).is_err());
    // negative padding
    let layout = r#"{"layout": {"w": 1, "h": 1, "d": 0.2, "ops": []}, "padding_em": -1}"#;
    assert!(Picture::from_layout_json(layout).is_err());
}

#[test]
fn outline_text_replaces_text_with_glyph_paths() {
    let Some(font) = common::stix_font() else {
        eprintln!("bundled STIX font not found; skipping outline test");
        return;
    };
    let mut p = Picture::new(70.0, 30.0, 6.0);
    p.ops.push(Op::Text {
        x: 4.0,
        y: 20.0,
        text: "x+∫".into(),
        size: 12.0,
        color: Color::BLACK,
        italic: false,
        bold: false,
        mono: false,
        sx: 1.0,
        sy: 1.0,
        dx: Some(vec![6.0, 8.0, 10.0]),
    });
    p.ops.push(Op::Rect {
        x: 1.0,
        y: 1.0,
        w: 2.0,
        h: 2.0,
        fill: Some(Color::BLACK),
        stroke: None,
        width: 0.0,
        dash: None,
    });
    let fonts = FontSet::new(FontFace::new(font));
    let outlined = p.outline_text(&fonts).unwrap();
    assert!(outlined.ops.iter().all(|op| !matches!(op, Op::Text { .. })));
    let glyph_ops: Vec<_> = outlined.ops.iter().filter(|op| matches!(op, Op::Path { .. })).collect();
    assert_eq!(glyph_ops.len(), 3);
    for op in &glyph_ops {
        match op {
            Op::Path { path, fill, stroke, .. } => {
                assert!(fill.is_some() && stroke.is_none());
                let b = path.bounds().unwrap();
                assert!(b.width() > 0.1 && b.height() > 0.1);
            }
            _ => unreachable!(),
        }
    }
    // The outlined picture writes to both formats with no text records left.
    let emf = EmfFile::parse(&write_emf(&outlined).unwrap()).unwrap();
    assert!(emf.records_of(formularly_picture::emf::EMR_EXTTEXTOUTW).is_empty());
    let wmf = WmfFile::parse(&write_wmf(&outlined).unwrap()).unwrap();
    assert!(wmf.records_of(formularly_picture::wmf::META_EXTTEXTOUT).is_empty());
    // The same picture with live text cannot be written to WMF (math symbols).
    assert!(matches!(write_wmf(&p), Err(PictureError::UnsupportedText(_))));
    // Glyph positions advance by the supplied dx values (6 pt for "x").
    let first = match &glyph_ops[0] {
        Op::Path { path, .. } => path.bounds().unwrap(),
        _ => unreachable!(),
    };
    let second = match &glyph_ops[1] {
        Op::Path { path, .. } => path.bounds().unwrap(),
        _ => unreachable!(),
    };
    assert!(first.left >= 3.5 && first.left < 5.0, "first left {}", first.left);
    assert!(second.left >= 9.5 && second.left < 12.0, "second left {}", second.left);
}

#[test]
fn outline_reports_missing_glyphs() {
    let Some(font) = common::stix_font() else {
        eprintln!("bundled STIX font not found; skipping outline test");
        return;
    };
    let mut p = Picture::new(40.0, 20.0, 4.0);
    p.ops.push(Op::Text {
        x: 2.0,
        y: 12.0,
        text: "\u{1F600}".into(),
        size: 12.0,
        color: Color::BLACK,
        italic: false,
        bold: false,
        mono: false,
        sx: 1.0,
        sy: 1.0,
        dx: None,
    });
    let fonts = FontSet::new(FontFace::new(font));
    assert!(matches!(p.outline_text(&fonts), Err(PictureError::MissingGlyph { .. })));
}

#[test]
fn picture_bounds_cover_drawing_ops() {
    let p = sample_picture();
    let b = p.bounds().unwrap();
    assert!(b.left <= 0.0 && b.top <= 5.0);
    assert!(b.right >= 74.0 && b.bottom >= 30.0);
    // A stroke extends the bounds by half its width.
    let mut q = Picture::new(100.0, 100.0, 0.0);
    q.ops.push(Op::Path {
        path: Path::from_segments(vec![Segment::MoveTo(Point::new(10.0, 10.0)), Segment::LineTo(Point::new(20.0, 10.0))]),
        fill: None,
        stroke: Some(Color::BLACK),
        width: 4.0,
        linecap: LineCap::Round,
        linejoin: LineJoin::Round,
        dash: None,
        even_odd: false,
    });
    let b = q.bounds().unwrap();
    assert_eq!((b.left, b.top, b.right, b.bottom), (8.0, 8.0, 22.0, 12.0));
}
