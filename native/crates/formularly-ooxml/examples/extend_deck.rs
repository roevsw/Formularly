//! Append one Formularly equation to an existing presentation.
//!
//! Run with `cargo run --example extend_deck -- <input.pptx> <output.pptx>`.

use formularly_ooxml::pptx::{PptxDeck, PptxEquation, Picture, PictureFormat};

fn u32le(out: &mut Vec<u8>, value: u32) {
    out.extend_from_slice(&value.to_le_bytes());
}

fn i32le(out: &mut Vec<u8>, value: i32) {
    out.extend_from_slice(&value.to_le_bytes());
}

fn placeholder_emf(width_pt: f64, height_pt: f64) -> Vec<u8> {
    let width_px = (width_pt * 10.0).round() as i32;
    let height_px = (height_pt * 10.0).round() as i32;
    let mut out = Vec::new();
    u32le(&mut out, 1);
    u32le(&mut out, 88);
    for value in [0, 0, width_px, height_px] {
        i32le(&mut out, value);
    }
    for value in [0, 0, (width_pt * 100.0).round() as i32, (height_pt * 100.0).round() as i32] {
        i32le(&mut out, value);
    }
    out.extend_from_slice(b" EMF");
    u32le(&mut out, 0x0001_0000);
    u32le(&mut out, 108);
    u32le(&mut out, 2);
    out.extend_from_slice(&[0u8; 4]);
    u32le(&mut out, 0);
    u32le(&mut out, 0);
    u32le(&mut out, 0);
    i32le(&mut out, 1920);
    i32le(&mut out, 1080);
    i32le(&mut out, 508);
    i32le(&mut out, 286);
    u32le(&mut out, 14);
    u32le(&mut out, 20);
    u32le(&mut out, 0);
    u32le(&mut out, 0);
    u32le(&mut out, 20);
    out
}

fn main() {
    let mut args = std::env::args().skip(1);
    let input = args.next().expect("input path");
    let output = args.next().expect("output path");
    let bytes = std::fs::read(&input).expect("read input");
    let mut deck = PptxDeck::open(&bytes).expect("open deck");
    let latex = "\\frac{1}{2}";
    let payload = format!(
        "{{\"ast\":{{\"type\":\"row\",\"children\":[]}},\"format\":\"formularly-equation\",\"format_version\":1,\"id\":\"eq_APPENDED00001\",\"kind\":\"display\",\"latex\":\"{}\",\"render\":{{\"ascent_pt\":20.0,\"descent_pt\":8.0,\"height_pt\":28.0,\"width_pt\":70.0}},\"rev\":1}}",
        latex.replace('\\', "\\\\")
    );
    let eq = PptxEquation::new(
        "eq_APPENDED00001",
        latex,
        payload,
        Picture::new(PictureFormat::Emf, placeholder_emf(70.0, 28.0)),
        70.0,
        28.0,
        8.0,
    )
    .numbered();
    let placed = deck.add_equation(0, eq).expect("place equation");
    let saved = deck.save().expect("save deck");
    std::fs::write(&output, saved).expect("write output");
    println!(
        "added {} at ({}, {}) {} x {} with number {:?}",
        placed.id, placed.x_emu, placed.y_emu, placed.width_emu, placed.height_emu, placed.number_text
    );
}
