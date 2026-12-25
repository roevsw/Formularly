//! Write a small presentation whose equations use Formularly's own objects.
//!
//! Run with `cargo run --example export_sample -- <output.pptx>`.

use formularly_ooxml::pptx::{build_deck, Picture, PictureFormat, PptxEquation, SlideContent};

fn push_u32(out: &mut Vec<u8>, value: u32) {
    out.extend_from_slice(&value.to_le_bytes());
}

fn push_i32(out: &mut Vec<u8>, value: i32) {
    out.extend_from_slice(&value.to_le_bytes());
}

/// Minimal well-formed EMF envelope (header and end-of-file record) sized in
/// points; production builds replace it with the rendered vector picture.
fn placeholder_emf(width_pt: f64, height_pt: f64) -> Vec<u8> {
    let width_px = (width_pt * 10.0).round() as i32;
    let height_px = (height_pt * 10.0).round() as i32;
    let mut out = Vec::new();
    // EMR_HEADER
    push_u32(&mut out, 1);
    push_u32(&mut out, 88);
    for value in [0, 0, width_px, height_px] {
        push_i32(&mut out, value);
    }
    for value in [0, 0, (width_pt * 100.0).round() as i32, (height_pt * 100.0).round() as i32] {
        push_i32(&mut out, value);
    }
    out.extend_from_slice(b" EMF");
    push_u32(&mut out, 0x0001_0000);
    push_u32(&mut out, 108);
    push_u32(&mut out, 2);
    out.extend_from_slice(&[0u8; 4]);
    push_u32(&mut out, 0); // nDescription
    push_u32(&mut out, 0); // offDescription
    push_u32(&mut out, 0); // nPalEntries
    push_i32(&mut out, 1920);
    push_i32(&mut out, 1080);
    push_i32(&mut out, 508);
    push_i32(&mut out, 286);
    // EMR_EOF
    push_u32(&mut out, 14);
    push_u32(&mut out, 20);
    push_u32(&mut out, 0);
    push_u32(&mut out, 0);
    push_u32(&mut out, 20);
    out
}

fn payload(id: &str, kind: &str, latex: &str, width_pt: f64, height_pt: f64, baseline_pt: f64) -> String {
    let latex_json = latex.replace('\\', "\\\\").replace('"', "\\\"");
    let ascent_pt = height_pt - baseline_pt;
    format!(
        "{{\"ast\":{{\"type\":\"row\",\"children\":[]}},\"format\":\"formularly-equation\",\"format_version\":1,\"id\":\"{id}\",\"kind\":\"{kind}\",\"latex\":\"{latex_json}\",\"render\":{{\"ascent_pt\":{ascent_pt},\"descent_pt\":{baseline_pt},\"height_pt\":{height_pt},\"width_pt\":{width_pt}}},\"rev\":1}}"
    )
}

fn equation(id: &str, latex: &str, width_pt: f64, height_pt: f64, baseline_pt: f64, numbered: bool) -> PptxEquation {
    let picture = Picture::new(
        PictureFormat::Emf,
        placeholder_emf(width_pt, height_pt),
    );
    let mut eq = PptxEquation::new(
        id,
        latex,
        payload(id, "display", latex, width_pt, height_pt, baseline_pt),
        picture,
        width_pt,
        height_pt,
        baseline_pt,
    );
    if numbered {
        eq = eq.numbered();
    }
    eq
}

fn main() {
    let path = std::env::args().nth(1).unwrap_or_else(|| "formularly-sample.pptx".to_string());
    let slides = vec![
        SlideContent {
            title: Some("Formularly equations in PowerPoint".to_string()),
            text: Some(
                "Every equation is an embedded Formularly object with a vector picture."
                    .to_string(),
            ),
            equations: vec![
                equation(
                    "eq_7KQ2M4P9X1AB",
                    "x=\\frac{-b\\pm\\sqrt{b^2-4ac}}{2a}",
                    150.0,
                    42.0,
                    12.0,
                    true,
                ),
                equation(
                    "eq_3J8N5R2T6W0C",
                    "\\int_{-\\infty}^{\\infty} e^{-x^2}\\,dx = \\sqrt{\\pi}",
                    180.0,
                    48.0,
                    14.0,
                    true,
                ),
                equation(
                    "eq_9F4H6V1Y8Z2D",
                    "2\\mathrm{H}_2+\\mathrm{O}_2\\overset{\\mathrm{ignition}}{\\to}2\\mathrm{H}_2\\mathrm{O}",
                    220.0,
                    40.0,
                    10.0,
                    true,
                ),
            ],
        },
        SlideContent {
            title: Some("Second slide".to_string()),
            text: None,
            equations: vec![equation("eq_5D1S7B3L9M6N", "E=mc^2", 90.0, 32.0, 8.0, true)],
        },
    ];
    let bytes = build_deck(&slides).expect("build deck");
    std::fs::write(&path, &bytes).expect("write deck");
    println!("wrote {path} ({} bytes)", bytes.len());
}
