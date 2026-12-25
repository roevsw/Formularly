//! End-to-end tests of the picture pipeline: sealed payloads, SVG metadata,
//! PNG chunks, metrics and resvg rasterisation.

use std::path::PathBuf;

use formularly_picture::pipeline::*;
use serde_json::{json, Value};

const JS_SAMPLE: &str = include_str!("data/js-sample.json");

fn parse_json(text: &str) -> Value {
    serde_json::from_str(text).unwrap()
}

/// Locate the bundled maths font by walking up from the crate directory.
fn bundled_math_font() -> Option<Vec<u8>> {
    let mut dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    loop {
        let candidate = dir.join("app/assets/fonts/STIXTwoMath-Regular.ttf");
        if candidate.is_file() {
            return std::fs::read(candidate).ok();
        }
        if !dir.pop() {
            return None;
        }
    }
}

fn raster_with_font() -> RasterOptions {
    let mut opts = RasterOptions::default();
    if let Some(data) = bundled_math_font() {
        opts.font_data.push(data);
    }
    opts
}

/// Canonical payload produced by the Python picture writer for this record
/// and metrics; Rust must produce the same bytes and the same digest.
const PYTHON_FIXTURE_PAYLOAD: &str = r##"{"anchor":{"paragraph":2},"assets":{},"ast":{"children":[{"role":"variable","type":"char","value":"x"},{"slots":[[],[{"role":"number","type":"char","value":"2"}]],"template":"scripts","type":"template"},{"role":"operator","type":"char","value":"+"},{"role":"number","type":"char","value":"1"}],"style":"display","type":"math","version":1},"ast_sha256":"69d8647ac3685abc8dc0c2f4729ade04df53b7cfc3071a0bb0a86612fa6b92f9","created":"2026-01-01T00:00:00Z","extra":{"description":"x squared plus one","title":"Sample"},"format":"formularly-equation","format_hash":"fmt-2","id":"eq_FIXTURE00001","kind":"display","latex":"x^2+1","metadata":{"description":"x squared plus one","title":"Sample"},"numbering":null,"render":{"baseline_from_top_pt":48,"baseline_record_16ths":384,"color":"#000000","depth_em":2,"depth_pt":24,"dpi":150,"engine":"formularly-eqrender","engine_version":"1","font":"STIXGeneral","font_size_pt":12,"height_em":6,"height_emu":914400,"height_pt":72,"height_twips":1440,"padding_em":0,"position_halfpoints":-48,"px_height":150,"px_width":250,"width_em":10,"width_emu":1524000,"width_pt":120,"width_twips":2400},"rev":2,"schema":"formularly.equation.picture/1","semantic_hash":"sem-2","sha256":"3021be8d13366a002418db7eda95c7bfa3fcd6513343a4f3e0aeb9601bfa28e8","source":"editor","style":{"font_size":12},"updated":"2026-01-02T00:00:00Z","version":1}"##;

const PYTHON_FIXTURE_METRICS_CHUNK: &str = r#"{"baseline_record_16ths":384,"depth_pt":24,"dpi":150,"height_emu":914400,"height_pt":72,"height_twips":1440,"position_halfpoints":-48,"px_height":150,"px_width":250,"width_emu":1524000,"width_pt":120,"width_twips":2400}"#;

fn python_fixture_record() -> Value {
    json!({
        "id": "eq_FIXTURE00001",
        "rev": 2,
        "kind": "display",
        "source": "editor",
        "created": "2026-01-01T00:00:00Z",
        "updated": "2026-01-02T00:00:00Z",
        "latex": "x^2+1",
        "ast": {
            "version": 1,
            "type": "math",
            "style": "display",
            "children": [
                {"type": "char", "value": "x", "role": "variable"},
                {"type": "template", "template": "scripts", "slots": [[], [{"type": "char", "value": "2", "role": "number"}]]},
                {"type": "char", "value": "+", "role": "operator"},
                {"type": "char", "value": "1", "role": "number"}
            ]
        },
        "style": {"font_size": 12},
        "numbering": null,
        "semantic_hash": "sem-2",
        "format_hash": "fmt-2",
        "anchor": {"paragraph": 2},
        "assets": {},
        "extra": {"title": "Sample", "description": "x squared plus one"}
    })
}

#[test]
fn rust_payload_bytes_match_the_python_fixture() {
    let metrics = RenderMetrics::from_box(
        10.0,
        4.0,
        2.0,
        &MetricsOptions {
            font_size_pt: 12.0,
            dpi: 150,
            ..MetricsOptions::default()
        },
    )
    .unwrap();
    let metadata = json!({"title": "Sample", "description": "x squared plus one"});
    let payload =
        PicturePayload::from_record(&python_fixture_record(), &metrics, Some(&metadata)).unwrap();
    assert_eq!(payload.to_json().unwrap(), PYTHON_FIXTURE_PAYLOAD);
    assert_eq!(
        payload.sha256,
        "3021be8d13366a002418db7eda95c7bfa3fcd6513343a4f3e0aeb9601bfa28e8"
    );
    assert_eq!(
        payload.ast_sha256,
        "69d8647ac3685abc8dc0c2f4729ade04df53b7cfc3071a0bb0a86612fa6b92f9"
    );
    assert_eq!(
        metrics.metrics_chunk_text().unwrap(),
        PYTHON_FIXTURE_METRICS_CHUNK
    );
    // The sealed payload parses back and re-seals to the same bytes.
    let back = PicturePayload::from_json_str(PYTHON_FIXTURE_PAYLOAD, true, false).unwrap();
    assert_eq!(back.to_json().unwrap(), PYTHON_FIXTURE_PAYLOAD);
}

#[test]
fn rust_metrics_match_the_javascript_engine_sample() {
    let fixture = parse_json(JS_SAMPLE);
    let render = &fixture["render"];
    let layout = &fixture["layout"];
    let metrics = RenderMetrics::from_box(
        layout["w"].as_f64().unwrap(),
        layout["h"].as_f64().unwrap(),
        layout["d"].as_f64().unwrap(),
        &MetricsOptions {
            font_size_pt: 12.0,
            dpi: 150,
            color: "#111827".to_string(),
            ..MetricsOptions::default()
        },
    )
    .unwrap();
    assert_eq!(
        canonical_json(&metrics.to_value()).unwrap(),
        canonical_json(render).unwrap()
    );
    assert_eq!(RenderMetrics::from_value(render).unwrap(), metrics);
}

#[test]
fn rust_payload_bytes_match_the_javascript_engine_sample() {
    let fixture = parse_json(JS_SAMPLE);
    let record = &fixture["record"];
    let render = &fixture["render"];
    let metadata = &record["metadata"];
    let value = record_to_payload_dict(record, render, Some(metadata)).unwrap();
    let payload = PicturePayload::from_value(&value, true, false).unwrap();
    assert_eq!(payload.to_json().unwrap(), fixture["payloadJson"].as_str().unwrap());
    assert_eq!(payload.sha256, fixture["sha256"].as_str().unwrap());
    assert_eq!(payload.ast_sha256, fixture["astSha256"].as_str().unwrap());
    // Same bytes as Python's canonical encoder.
    assert_eq!(
        canonical_json(&value).unwrap(),
        fixture["payloadJson"].as_str().unwrap()
    );
}

#[test]
fn full_pipeline_embeds_payload_in_svg_and_png() {
    let fixture = parse_json(JS_SAMPLE);
    let record = &fixture["record"];
    let svg = fixture["svg"].as_str().unwrap();
    let opts = PictureRenderOptions {
        raster: raster_with_font(),
        ..PictureRenderOptions::default()
    };
    let picture = render_picture_from_record(record, svg, &opts).unwrap();
    let metrics = picture.metrics().unwrap();
    assert_eq!((metrics.px_width, metrics.px_height), (65, 25));
    assert_eq!(picture.payload.id, "eq_JSFIXTURE001");
    assert_eq!(picture.payload.rev, 2);
    assert_eq!(picture.payload.kind, "display");

    // SVG carries the sealed payload and metadata attributes.
    let svg_text = String::from_utf8(picture.svg.clone()).unwrap();
    assert!(svg_text.contains(
        r#"<metadata id="formularly-equation" data-format="formularly-equation">"#
    ));
    assert!(svg_text.contains(r#"data-formularly-id="eq_JSFIXTURE001""#));
    assert!(svg_text.contains(r#"data-formularly-rev="2""#));
    assert!(svg_text.contains(r#"data-formularly-kind="display""#));
    assert!(!svg_text.contains("<text>") && svg_text.contains("<text "));
    let from_svg = payload_from_svg(&picture.svg, true, false).unwrap();
    assert_eq!(from_svg.to_json().unwrap(), picture.payload.to_json().unwrap());

    // PNG carries both text chunks and the iTXt payload.
    let info = parse_png(&picture.png, true).unwrap();
    assert_eq!((info.width, info.height), (65, 25));
    assert_eq!(info.text["Software"], "Formularly 0.4.1.0");
    assert_eq!(
        info.text[PNG_METRICS_KEYWORD],
        metrics.metrics_chunk_text().unwrap()
    );
    assert_eq!(
        info.itxt[PNG_KEYWORD],
        picture.payload.to_json().unwrap()
    );
    let from_png = payload_from_png(&picture.png, true, false).unwrap();
    assert_eq!(
        from_png.to_json().unwrap(),
        picture.payload.to_json().unwrap()
    );
    let from_bytes = payload_from_bytes(&picture.png, true, false).unwrap();
    assert_eq!(from_bytes.sha256, picture.payload.sha256);
    let from_svg_bytes = payload_from_bytes(&picture.svg, true, false).unwrap();
    assert_eq!(from_svg_bytes.id, "eq_JSFIXTURE001");
    assert!(has_payload(&picture.png) && has_payload(&picture.svg));
    assert!(has_payload(picture.payload.to_json().unwrap().as_bytes()));

    // Geometry read back from the SVG.
    let geometry = svg_geometry(&svg_text).unwrap();
    assert_eq!(geometry.width_pt, metrics.width_pt);
    assert_eq!(geometry.height_pt, metrics.height_pt);
    assert_eq!(geometry.depth_pt, Some(metrics.depth_pt));
    assert_eq!(
        geometry.baseline_from_top_pt,
        Some(metrics.baseline_from_top_pt())
    );
    assert_eq!(svg_baseline_pt(&svg_text).unwrap(), Some(metrics.baseline_from_top_pt()));

    // Rasterised pixels exist when the bundled font is available.
    let (w, h, rgba) = decode_rgba(&picture.png).unwrap();
    assert_eq!((w, h), (65, 25));
    if bundled_math_font().is_some() {
        let ink: u64 = rgba.chunks_exact(4).map(|p| p[3] as u64).sum();
        assert!(ink > 0, "expected rendered glyph pixels");
    }

    // Summary numbers.
    let summary = picture.summary().unwrap();
    assert_eq!(summary["id"], json!("eq_JSFIXTURE001"));
    assert_eq!(summary["width_pt"], json!(31.1328));
    assert_eq!(summary["height_pt"], json!(12.096));
    assert_eq!(summary["depth_pt"], json!(1.92));
    assert_eq!(summary["position_halfpoints"], json!(-4));
    assert_eq!(summary["baseline_record_16ths"], json!(31));
    assert_eq!(summary["px_width"], json!(65));
    assert_eq!(summary["px_height"], json!(25));
    assert_eq!(summary["dpi"], json!(150));
    assert_eq!(summary["svg_bytes"], json!(picture.svg.len()));
    assert_eq!(summary["png_bytes"], json!(picture.png.len()));
}

#[test]
fn picture_pipeline_is_byte_deterministic() {
    let fixture = parse_json(JS_SAMPLE);
    let record = &fixture["record"];
    let svg = fixture["svg"].as_str().unwrap();
    let opts = PictureRenderOptions {
        raster: raster_with_font(),
        ..PictureRenderOptions::default()
    };
    let first = render_picture_from_record(record, svg, &opts).unwrap();
    let second = render_picture_from_record(record, svg, &opts).unwrap();
    assert_eq!(first.png, second.png);
    assert_eq!(first.svg, second.svg);
    assert_eq!(
        first.payload.to_json().unwrap(),
        second.payload.to_json().unwrap()
    );
}

#[test]
fn render_picture_from_layout_matches_record_render() {
    let fixture = parse_json(JS_SAMPLE);
    let record = &fixture["record"];
    let svg = fixture["svg"].as_str().unwrap();
    let layout_value = &fixture["layout"];
    let layout = LayoutBox::new(
        layout_value["w"].as_f64().unwrap(),
        layout_value["h"].as_f64().unwrap(),
        layout_value["d"].as_f64().unwrap(),
    );
    let opts = PictureRenderOptions {
        metrics: MetricsOptions {
            font_size_pt: 12.0,
            dpi: 150,
            color: "#111827".to_string(),
            ..MetricsOptions::default()
        },
        raster: raster_with_font(),
        metadata: Some(json!({"title": "Sample", "description": "x squared plus one", "lang": "en"})),
        ..PictureRenderOptions::default()
    };
    let picture = render_equation_picture(record, layout, svg, &opts).unwrap();
    assert_eq!(
        picture.payload.to_json().unwrap(),
        fixture["payloadJson"].as_str().unwrap()
    );
    assert_eq!(picture.payload.sha256, fixture["sha256"].as_str().unwrap());
}

#[test]
fn svg_wrapper_leaves_drawing_untouched_and_is_idempotent() {
    let fixture = parse_json(JS_SAMPLE);
    let record = &fixture["record"];
    let svg = fixture["svg"].as_str().unwrap();
    let opts = PictureRenderOptions {
        include_png: false,
        ..PictureRenderOptions::default()
    };
    let picture = render_picture_from_record(record, svg, &opts).unwrap();
    let wrapped = String::from_utf8(picture.svg.clone()).unwrap();
    let drawing_start = svg.find("<g ").unwrap();
    let drawing_end = svg.rfind("</g>").unwrap() + 4;
    assert!(wrapped.contains(&svg[drawing_start..drawing_end]));
    // Wrapping twice gives the same bytes.
    let again = embed_payload_in_svg(&wrapped, &picture.payload).unwrap();
    assert_eq!(again, picture.svg);
    // The metadata element sits before the drawing group.
    assert!(wrapped.find("<metadata").unwrap() < wrapped.find("<g ").unwrap());
}

#[test]
fn png_chunks_are_replaced_not_duplicated() {
    let fixture = parse_json(JS_SAMPLE);
    let record = &fixture["record"];
    let svg = fixture["svg"].as_str().unwrap();
    let opts = PictureRenderOptions {
        raster: raster_with_font(),
        ..PictureRenderOptions::default()
    };
    let picture = render_picture_from_record(record, svg, &opts).unwrap();
    let embedded_again = embed_payload_in_png(&picture.png, &picture.payload, true).unwrap();
    assert_eq!(embedded_again, picture.png);
    let info = parse_png(&embedded_again, false).unwrap();
    let software_chunks = info
        .chunks
        .iter()
        .filter(|chunk| {
            chunk.chunk_type == "tEXt" && chunk.data.starts_with(b"Software\0")
        })
        .count();
    assert_eq!(software_chunks, 1);
    let payload_chunks = info
        .chunks
        .iter()
        .filter(|chunk| {
            chunk.chunk_type == "iTXt" && chunk.data.starts_with(b"formularly.equation\0")
        })
        .count();
    assert_eq!(payload_chunks, 1);
}

#[test]
fn png_size_mismatch_is_rejected() {
    let png = encode_rgba_png(4, 4, &[0u8; 64], &[], &[]).unwrap();
    let metrics = RenderMetrics::from_box(10.0, 4.0, 2.0, &MetricsOptions::default()).unwrap();
    let record = python_fixture_record();
    let payload = PicturePayload::from_record(&record, &metrics, None).unwrap();
    let error = embed_payload_in_png(&png, &payload, true).unwrap_err();
    assert!(format!("{error}").contains("pixel size"));
}

#[test]
fn tampered_pictures_are_rejected() {
    let fixture = parse_json(JS_SAMPLE);
    let record = &fixture["record"];
    let svg = fixture["svg"].as_str().unwrap();
    let opts = PictureRenderOptions {
        raster: raster_with_font(),
        ..PictureRenderOptions::default()
    };
    let picture = render_picture_from_record(record, svg, &opts).unwrap();

    // Alter the SVG metadata payload without re-sealing.
    let svg_text = String::from_utf8(picture.svg.clone()).unwrap();
    let tampered_svg = svg_text.replacen("\"rev\":2", "\"rev\":9", 1);
    assert_ne!(tampered_svg, svg_text);
    assert!(payload_from_svg_str(&tampered_svg, true, false).is_err());

    // Alter the PNG iTXt payload with a valid chunk CRC.
    let info = parse_png(&picture.png, false).unwrap();
    let mut rebuilt = PNG_SIGNATURE.to_vec();
    for chunk in &info.chunks {
        let mut data = chunk.data.clone();
        if chunk.chunk_type == "iTXt" && data.starts_with(b"formularly.equation\0") {
            let text = String::from_utf8(data.clone()).unwrap();
            let altered = text.replacen("\"rev\":2", "\"rev\":9", 1);
            data = altered.into_bytes();
        }
        rebuilt.extend_from_slice(&make_chunk(&chunk.chunk_type, &data).unwrap());
    }
    assert!(payload_from_png(&rebuilt, true, false).is_err());

    // Alter the metrics chunk so it disagrees with the payload.
    let mut rebuilt = PNG_SIGNATURE.to_vec();
    for chunk in &info.chunks {
        let mut data = chunk.data.clone();
        if chunk.chunk_type == "tEXt" && data.starts_with(b"formularly.metrics\0") {
            let text = String::from_utf8(data.clone()).unwrap();
            let altered = text.replacen("\"position_halfpoints\":-4", "\"position_halfpoints\":-9", 1);
            data = altered.into_bytes();
        }
        rebuilt.extend_from_slice(&make_chunk(&chunk.chunk_type, &data).unwrap());
    }
    assert!(payload_from_png(&rebuilt, true, false).is_err());
}

#[test]
fn svg_without_payload_and_plain_png_report_absence() {
    let plain_svg = r#"<svg xmlns="http://www.w3.org/2000/svg" width="10pt" height="5pt"><rect width="1" height="1"/></svg>"#;
    assert!(payload_from_svg_str(plain_svg, true, false).is_err());
    let (w, h) = svg_size_pt(plain_svg).unwrap();
    assert_eq!((w, h), (10.0, 5.0));
    let geometry = svg_geometry(plain_svg).unwrap();
    assert_eq!(geometry.width_pt, 10.0);
    assert_eq!(geometry.baseline_from_top_pt, None);

    let png = encode_rgba_png(2, 2, &[0u8; 16], &[], &[]).unwrap();
    assert!(try_payload_from_png(&png, true, false).unwrap().is_none());
    assert!(payload_from_png(&png, true, false).is_err());
    assert!(!has_payload(&png));
    assert!(payload_from_bytes(b"not a picture", true, false).is_err());
}

#[test]
fn text_rendering_with_bundled_font_is_deterministic() {
    let Some(font) = bundled_math_font() else {
        return;
    };
    let svg = r##"<svg xmlns="http://www.w3.org/2000/svg" width="96pt" height="32pt" viewBox="0 0 96 32"><text x="2" y="22" font-family="'STIX Two Math', serif" font-size="24" fill="#111827">x+1</text></svg>"##;
    let opts = RasterOptions {
        font_data: vec![font],
        ..RasterOptions::with_size(192, 64)
    };
    let image = render_svg_to_rgba(svg, &opts).unwrap();
    assert_eq!((image.width, image.height), (192, 64));
    let ink: u64 = image.rgba.chunks_exact(4).map(|p| p[3] as u64).sum();
    assert!(ink > 500, "expected glyph ink, got {ink}");
    let png_a = render_svg_to_png(svg, &opts).unwrap();
    let png_b = render_svg_to_png(svg, &opts).unwrap();
    assert_eq!(png_a, png_b);
    // Without fonts no glyphs are drawn, so the font data really changed the
    // result.
    let empty = render_svg_to_rgba(svg, &RasterOptions::with_size(192, 64)).unwrap();
    let empty_ink: u64 = empty.rgba.chunks_exact(4).map(|p| p[3] as u64).sum();
    assert_eq!(empty_ink, 0);
}

#[test]
fn rerender_bumps_revision_and_keeps_identity() {
    let fixture = parse_json(JS_SAMPLE);
    let record = &fixture["record"];
    let svg = fixture["svg"].as_str().unwrap();
    let opts = PictureRenderOptions {
        raster: raster_with_font(),
        ..PictureRenderOptions::default()
    };
    let first = render_picture_from_record(record, svg, &opts).unwrap();
    let opts2 = PictureRenderOptions {
        raster: raster_with_font(),
        ..PictureRenderOptions::from_metrics(&first.metrics().unwrap())
    };
    // Force a DPI change to prove the render record is regenerated.
    let opts2 = PictureRenderOptions {
        metrics: MetricsOptions {
            dpi: 200,
            ..opts2.metrics
        },
        ..opts2
    };
    let second = rerender_picture(&first.payload, svg, true, &opts2).unwrap();
    assert_eq!(second.payload.id, first.payload.id);
    assert_eq!(second.payload.rev, first.payload.rev + 1);
    assert_eq!(second.payload.ast_sha256, first.payload.ast_sha256);
    assert_eq!(second.metrics().unwrap().dpi, 200);
    let back = payload_from_png(&second.png, true, false).unwrap();
    assert_eq!(back.rev, first.payload.rev + 1);
    // Rendering the payload from the first picture again gives the same bytes.
    let again = render_picture_from_svg(svg, &first.payload, &opts).unwrap();
    assert_eq!(again.png, first.png);
}

#[test]
fn version_constants_match_the_product_version() {
    assert_eq!(FORMULARLY_VERSION, "0.4.1.0");
    assert_eq!(software_text(), "Formularly 0.4.1.0");
}

#[test]
fn self_closing_svg_root_gets_metadata_and_attributes() {
    let fixture = parse_json(JS_SAMPLE);
    let record = &fixture["record"];
    let metrics = RenderMetrics::from_value(&fixture["render"]).unwrap();
    let payload = PicturePayload::from_record(record, &metrics, None).unwrap();
    let svg = r#"<svg xmlns="http://www.w3.org/2000/svg" width="31.1328pt" height="12.096pt"/>"#;
    let wrapped = String::from_utf8(embed_payload_in_svg(svg, &payload).unwrap()).unwrap();
    assert!(wrapped.starts_with("<svg "));
    assert!(wrapped.contains(
        "<metadata id=\"formularly-equation\" data-format=\"formularly-equation\">"
    ));
    assert!(wrapped.ends_with("</svg>"));
    assert!(wrapped.contains(r#"data-formularly-id="eq_JSFIXTURE001""#));
    let back = payload_from_svg_str(&wrapped, true, false).unwrap();
    assert_eq!(back.sha256, payload.sha256);
}

#[test]
fn broken_svg_falls_back_to_placeholder_picture_with_payload() {
    let fixture = parse_json(JS_SAMPLE);
    let record = &fixture["record"];
    let render = &fixture["render"];
    let value = record_to_payload_dict(record, render, record.get("metadata")).unwrap();
    let payload = PicturePayload::from_value(&value, true, false).unwrap();
    let opts = PictureRenderOptions::default();
    // An unclosed element: the payload wrapper works on the text, resvg
    // refuses to parse the document and the placeholder takes over.
    let broken = r#"<svg xmlns="http://www.w3.org/2000/svg" width="31.1328pt" height="12.096pt"><g><rect"#;
    let picture = render_picture_from_svg_with_fallback(broken, &payload, &opts).unwrap();
    let info = parse_png(&picture.png, true).unwrap();
    assert_eq!((info.width, info.height), (65, 25));
    assert_eq!(info.text["Software"], "Formularly 0.4.1.0");
    assert_eq!(
        info.text[PNG_METRICS_KEYWORD],
        picture.metrics().unwrap().metrics_chunk_text().unwrap()
    );
    let back = payload_from_png(&picture.png, true, false).unwrap();
    assert_eq!(back.sha256, payload.sha256);
    // The placeholder has ink on its frame and baseline.
    let (_, _, rgba) = decode_rgba(&picture.png).unwrap();
    let ink: u64 = rgba.chunks_exact(4).map(|p| p[3] as u64).sum();
    assert!(ink > 0);
}

#[test]
fn placeholder_png_is_deterministic_and_sized() {
    let a = placeholder_png(40, 16, 0.78);
    let b = placeholder_png(40, 16, 0.78);
    assert_eq!(a, b);
    let info = parse_png(&a, true).unwrap();
    assert_eq!((info.width, info.height), (40, 16));
    let c = placeholder_png(41, 16, 0.78);
    assert_ne!(a, c);
}

#[test]
fn svg_geometry_reads_loose_metadata_and_units() {
    let svg = r#"<svg xmlns="http://www.w3.org/2000/svg" width="72pt" height="24pt" viewBox="0 0 72 24"><metadata>{"generator":"feqdoc-fallback","width_pt":72.0,"height_pt":24.0,"baseline_pt":18.0,"depth_pt":6.0,"font_size_pt":12.0}</metadata><g/></svg>"#;
    let geometry = svg_geometry(svg).unwrap();
    assert_eq!(geometry.width_pt, 72.0);
    assert_eq!(geometry.height_pt, 24.0);
    assert_eq!(geometry.depth_pt, Some(6.0));
    assert_eq!(geometry.baseline_from_top_pt, Some(18.0));
    assert_eq!(geometry.font_size_pt, Some(12.0));
    assert_eq!(svg_baseline_pt(svg).unwrap(), Some(18.0));
}
