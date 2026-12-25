//! Shared fixtures for the picture writer tests.
#![allow(dead_code)]

use formularly_picture::{
    write_emf, write_wmf, Color, LineCap, LineJoin, Op, Path, Picture, Segment,
};

/// A picture that exercises fills, strokes, curves, dashes, circles and text:
/// 96 × 35 pt with the baseline 12 pt above the bottom (192 sixteenths).
pub fn sample_picture() -> Picture {
    let mut p = Picture::new(96.0, 35.0, 12.0);
    p.payload = br#"{"id":"eq_test","rev":1}"#.to_vec();
    // Filled rectangle at (4, 5) sized 10 × 6 pt.
    p.ops.push(Op::Rect {
        x: 4.0,
        y: 5.0,
        w: 10.0,
        h: 6.0,
        fill: Some(Color::rgb(0x11, 0x18, 0x27)),
        stroke: None,
        width: 0.0,
        dash: None,
    });
    // Straight stroke from (0, 20) to (20, 20) at 1 pt.
    p.ops.push(Op::Path {
        path: Path::from_segments(vec![
            Segment::MoveTo(formularly_picture::Point::new(0.0, 20.0)),
            Segment::LineTo(formularly_picture::Point::new(20.0, 20.0)),
        ]),
        fill: None,
        stroke: Some(Color::rgb(255, 0, 0)),
        width: 1.0,
        linecap: LineCap::Round,
        linejoin: LineJoin::Round,
        dash: None,
        even_odd: false,
    });
    // Cubic curve kept as a Bézier in EMF and flattened in WMF.
    p.ops.push(Op::Path {
        path: Path::from_segments(vec![
            Segment::MoveTo(formularly_picture::Point::new(30.0, 25.0)),
            Segment::CubicTo {
                c1: formularly_picture::Point::new(35.0, 10.0),
                c2: formularly_picture::Point::new(45.0, 10.0),
                to: formularly_picture::Point::new(50.0, 25.0),
            },
            Segment::Close,
        ]),
        fill: None,
        stroke: Some(Color::rgb(0, 0, 255)),
        width: 0.75,
        linecap: LineCap::Round,
        linejoin: LineJoin::Round,
        dash: None,
        even_odd: false,
    });
    // Dashed horizontal line (two runs at least).
    p.ops.push(Op::Path {
        path: Path::from_segments(vec![
            Segment::MoveTo(formularly_picture::Point::new(10.0, 30.0)),
            Segment::LineTo(formularly_picture::Point::new(40.0, 30.0)),
        ]),
        fill: None,
        stroke: Some(Color::BLACK),
        width: 0.5,
        linecap: LineCap::Butt,
        linejoin: LineJoin::Miter,
        dash: Some(vec![4.0, 3.0]),
        even_odd: false,
    });
    // Filled circle.
    p.ops.push(Op::Circle {
        cx: 70.0,
        cy: 10.0,
        r: 4.0,
        fill: Some(Color::rgb(0, 128, 0)),
        stroke: None,
        width: 0.0,
    });
    // Text on the baseline with an explicit advance.
    p.ops.push(Op::Text {
        x: 10.0,
        y: 24.0,
        text: "x".into(),
        size: 12.0,
        color: Color::rgb(0x11, 0x18, 0x27),
        italic: false,
        bold: false,
        mono: false,
        sx: 1.0,
        sy: 1.0,
        dx: Some(vec![6.0]),
    });
    p
}

/// A tiny picture with no drawing ops (baseline + payload only).
pub fn empty_picture(payload: &[u8]) -> Picture {
    let mut p = Picture::new(9.0, 14.0, 2.0);
    p.payload = payload.to_vec();
    p
}

/// Write both formats and return them, panicking with the error text.
pub fn both(picture: &Picture) -> (Vec<u8>, Vec<u8>) {
    (write_emf(picture).expect("emf"), write_wmf(picture).expect("wmf"))
}

/// Locate the bundled STIX Two Math font next to the workspace.
pub fn stix_font() -> Option<Vec<u8>> {
    let manifest = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
    let candidates = [
        manifest.join("../../../app/assets/fonts/STIXTwoMath-Regular.ttf"),
        manifest.join("../../../../../../app/assets/fonts/STIXTwoMath-Regular.ttf"),
        manifest.join("assets/STIXTwoMath-Regular.ttf"),
    ];
    candidates.iter().find_map(|p| std::fs::read(p).ok())
}
