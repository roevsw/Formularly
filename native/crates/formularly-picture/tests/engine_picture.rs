use formularly_core::engine::MathEngine;
use formularly_js::JsEngine;
use formularly_picture::{has_equation_chunk, render_picture, PictureOptions};

fn engine() -> JsEngine {
    JsEngine::new().expect("js engine")
}

#[test]
fn renders_quadratic_formula_to_all_formats() {
    let engine = engine();
    let ast = engine.parse_latex(r"x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}").unwrap();
    let opts = PictureOptions {
        font_size_pt: 12.0,
        dpi: 300.0,
        color: "#111827".into(),
        payload: Some("{\"format\":\"formularly-equation\",\"version\":1,\"id\":\"eq_TEST00000001\"}".into()),
        sizes: None,
        spacing: None,
    };
    let pic = render_picture(&engine, &ast, &opts).unwrap();
    assert!(pic.width_pt > 20.0 && pic.width_pt < 300.0, "width {}", pic.width_pt);
    assert!(pic.height_pt > 8.0, "height {}", pic.height_pt);
    assert!(pic.depth_pt >= 0.0, "depth {}", pic.depth_pt);
    // EMF header signature and the Formularly comment record with the payload.
    assert_eq!(&pic.emf[..4], &[1, 0, 0, 0]);
    assert_eq!(u32::from_le_bytes(pic.emf[40..44].try_into().unwrap()), 0x464D_4520);
    assert!(pic.emf.windows(10).any(|w| w == b"Formularly"));
    assert!(pic.emf.windows(15).any(|w| w == b"eq_TEST00000001"));
    // WMF placeable header and comment.
    assert_eq!(&pic.wmf[..2], &[0xD7, 0xCD]);
    assert!(pic.wmf.windows(10).any(|w| w == b"Formularly"));
    // PNG signature with the equation chunk.
    assert_eq!(&pic.png[..8], b"\x89PNG\r\n\x1a\n");
    assert!(has_equation_chunk(&pic.png));
    // Deterministic output for the same input.
    let again = render_picture(&engine, &ast, &opts).unwrap();
    assert_eq!(pic.emf, again.emf);
    assert_eq!(pic.wmf, again.wmf);
    assert_eq!(pic.png, again.png);
}

#[test]
fn chemistry_equation_renders_with_comment_payload() {
    let engine = engine();
    let ast = engine.parse_latex(r"\ce{2H2 + O2 ->[ignition] 2H2O}").unwrap();
    let opts = PictureOptions { font_size_pt: 11.0, dpi: 200.0, color: "#000000".into(), payload: Some("{\"id\":\"eq_CHEM00000001\"}".into()), sizes: None, spacing: None };
    let pic = render_picture(&engine, &ast, &opts).unwrap();
    assert!(pic.width_pt > 30.0, "width {}", pic.width_pt);
    assert!(pic.emf.len() > 500);
    assert!(pic.wmf.len() > 300);
    assert!(has_equation_chunk(&pic.png));
}

#[test]
fn multi_outline_glyphs_render_as_valid_polypolygons() {
    let engine = engine();
    let ast = engine.parse_latex(r"b \pm = 4a \infty e d").unwrap();
    let opts = PictureOptions {
        font_size_pt: 24.0,
        dpi: 150.0,
        color: "#111827".into(),
        payload: Some("{\"id\":\"eq_GLYPHS000001\"}".into()),
        sizes: None,
        spacing: None,
    };
    let pic = render_picture(&engine, &ast, &opts).unwrap();
    let file = formularly_picture::EmfFile::parse(&pic.emf).unwrap();
    let poly = file.records_of(formularly_picture::emf::EMR_POLYPOLYGON);
    assert!(poly.len() >= 8, "multi-outline glyphs missing: {} polypolygon records", poly.len());
    let mut contours = 0usize;
    let mut points = 0usize;
    for rec in &poly {
        let n = rec.u32_at(16).unwrap() as usize;
        let count = rec.u32_at(20).unwrap() as usize;
        assert_eq!(rec.size as usize, 32 + 4 * n + 8 * count);
        let decoded = formularly_picture::emr_polypolygon_points(rec).unwrap();
        assert_eq!(decoded.len(), n);
        assert_eq!(decoded.iter().map(|c| c.len()).sum::<usize>(), count);
        contours += n;
        points += count;
    }
    // Every filled contour of the outlined renderer SVG is in the EMF.
    let svg_options = formularly_picture::SvgOptions {
        font_size_pt: Some(opts.font_size_pt),
        ..formularly_picture::SvgOptions::default()
    };
    let mut vector = formularly_picture::Picture::from_svg_with(&pic.svg, &svg_options).unwrap();
    vector.set_payload_json(&opts.payload.clone().unwrap());
    let fonts = formularly_picture::FontSet::new(formularly_picture::FontFace::new(
        formularly_picture::STIX_FONT.to_vec(),
    ));
    let outlined = vector.outline_text(&fonts).unwrap();
    let tolerance = 0.5 / formularly_picture::emf::EMF_UNITS_PER_PT as f64;
    let mut expected_contours = 0usize;
    let mut expected_points = 0usize;
    for op in &outlined.ops {
        if let formularly_picture::Op::Path { path, fill: Some(_), .. } = op {
            for subpath in path.to_subpaths() {
                let mut pts: Vec<(i32, i32)> = Vec::new();
                for p in subpath.flatten(tolerance) {
                    let q = (
                        formularly_picture::round_half_up(p.x * 32.0) as i32,
                        formularly_picture::round_half_up(p.y * 32.0) as i32,
                    );
                    if pts.last() != Some(&q) {
                        pts.push(q);
                    }
                }
                if pts.len() > 1 && pts.first() == pts.last() {
                    pts.pop();
                }
                if pts.len() >= 3 {
                    expected_contours += 1;
                    expected_points += pts.len();
                }
            }
        }
    }
    assert_eq!(contours, expected_contours, "contours in EMF");
    assert_eq!(points, expected_points, "points in EMF");
}

#[test]
fn picture_options_apply_spacing_and_size_preferences() {
    let engine = engine();
    let ast = engine.parse_latex(r"\int_{0}^{1} x^2\,dx").unwrap();
    let base_opts = PictureOptions {
        font_size_pt: 12.0,
        dpi: 300.0,
        color: "#111827".into(),
        payload: None,
        sizes: None,
        spacing: None,
    };
    let base = render_picture(&engine, &ast, &base_opts).unwrap();
    let spaced = render_picture(
        &engine,
        &ast,
        &PictureOptions {
            spacing: Some(serde_json::json!({
                "IntegralBodyGap": 0.4,
                "SuperscriptHeight": 80,
                "LimitAboveGap": 0.5
            })),
            ..base_opts.clone()
        },
    )
    .unwrap();
    assert!(
        spaced.width_pt > base.width_pt + 0.1,
        "spacing preferences widen the picture: {} -> {}",
        base.width_pt,
        spaced.width_pt
    );
    assert!(
        spaced.svg.contains("font-size") && spaced.svg != base.svg,
        "spacing preferences change the rendered SVG"
    );
    let sized = render_picture(
        &engine,
        &ast,
        &PictureOptions {
            sizes: Some(serde_json::json!({
                "Script": { "value": 80, "unit": "%" },
                "ScriptScript": { "value": 60, "unit": "%" },
                "Symbol": { "value": 200, "unit": "%" }
            })),
            ..base_opts
        },
    )
    .unwrap();
    assert!(
        sized.width_pt > base.width_pt + 0.1,
        "size preferences widen the picture: {} -> {}",
        base.width_pt,
        sized.width_pt
    );
}
