//! Placeable WMF writer and reader.

mod common;

use common::{empty_picture, sample_picture};
use formularly_picture::{
    exttextout_string, round_half_up, write_wmf, write_wmf_with, Color, FontFace, FontSet, Op,
    Picture, PictureError, PlaceableHeader, TextFallback, WmfFile, WmfOptions,
};
use formularly_picture::wmf::*;

#[test]
fn writes_a_placeable_header_and_standard_header() {
    let p = sample_picture();
    let bytes = write_wmf(&p).unwrap();
    // Placeable key is little-endian 0x9AC6CDD7.
    assert_eq!(&bytes[..4], &[0xD7, 0xCD, 0xC6, 0x9A]);
    let file = WmfFile::parse(&bytes).unwrap();
    let ph = file.placeable.as_ref().unwrap();
    assert_eq!((ph.left, ph.top, ph.right, ph.bottom), (0, 0, 3072, 1120));
    assert_eq!(ph.units_per_inch, 2304);
    assert_eq!(ph.units_per_pt(), 32);
    assert_eq!(ph.reserved, 0);
    assert!(ph.checksum_valid(), "checksum {:04x}", ph.checksum);
    assert_eq!(file.header.file_type, 1);
    assert_eq!(file.header.header_size, 9);
    assert_eq!(file.header.version, 0x0300);
    assert_eq!(file.header.size_words as usize * 2 + 22, bytes.len());
    assert!(file.header.objects >= 3);
    assert_eq!(file.header.params, 0);
    // Every record fits in the file and EOF is last with 3 words.
    let last = file.records.last().unwrap();
    assert_eq!(last.function, META_EOF);
    assert_eq!(last.params.len(), 0);
    let max = file
        .records
        .iter()
        .map(|r| 3 + r.params.len() / 2)
        .max()
        .unwrap() as u32;
    assert_eq!(file.header.max_record_words, max);
}

/// Plays the object records the way Windows does: each created object takes
/// the lowest free slot of the object table, counting from 0. Every select must
/// name an object that already exists, and pens, brushes and fonts must be
/// selected as what they are.
#[test]
fn select_records_name_existing_objects_counted_from_zero() {
    let p = sample_picture();
    let file = WmfFile::parse(&write_wmf(&p).unwrap()).unwrap();
    let mut table: Vec<Option<u16>> = Vec::new();
    let mut selects = 0;
    for record in &file.records {
        match record.function {
            META_CREATEPENINDIRECT | META_CREATEBRUSHINDIRECT | META_CREATEFONTINDIRECT => {
                match table.iter().position(Option::is_none) {
                    Some(slot) => table[slot] = Some(record.function),
                    None => table.push(Some(record.function)),
                }
            }
            META_DELETEOBJECT => {
                let index = record.u16_at(0).unwrap() as usize;
                assert!(index < table.len() && table[index].is_some(), "delete of a missing object {index}");
                table[index] = None;
            }
            META_SELECTOBJECT => {
                selects += 1;
                let index = record.u16_at(0).unwrap() as usize;
                assert!(
                    index < table.len() && table[index].is_some(),
                    "select of object {index} while only {} exist",
                    table.len()
                );
            }
            _ => {}
        }
    }
    assert!(selects > 0);
    assert_eq!(file.header.objects as usize, table.len());
    // The first object created is selected as index 0.
    let first_select = file.records.iter().find(|r| r.function == META_SELECTOBJECT).unwrap();
    let first_kind = file
        .records
        .iter()
        .find(|r| matches!(r.function, META_CREATEPENINDIRECT | META_CREATEBRUSHINDIRECT | META_CREATEFONTINDIRECT))
        .unwrap();
    assert_eq!(first_select.u16_at(0), Some(0), "first created object is {:#06x}", first_kind.function);
}

#[test]
fn comment_record_carries_baseline_and_payload() {
    let p = sample_picture();
    let file = WmfFile::parse(&write_wmf(&p).unwrap()).unwrap();
    let comment = file.formularly_comment().unwrap().unwrap();
    assert_eq!(comment.baseline_16ths, 192); // 12 pt × 16
    assert_eq!(comment.payload, br#"{"id":"eq_test","rev":1}"#);
    assert_eq!(p.baseline_16ths(), 192);
    assert_eq!(p.position_halfpoints(), -24);
    // The comment record is an MFCOMMENT escape before any drawing record.
    let first_escape = file.records.iter().position(|r| r.function == META_ESCAPE).unwrap();
    let first_draw = file
        .records
        .iter()
        .position(|r| matches!(r.function, META_POLYGON | META_POLYLINE | META_CREATEPENINDIRECT))
        .unwrap();
    assert!(first_escape < first_draw);
    let rec = &file.records[first_escape];
    assert_eq!(rec.u16_at(0), Some(MFCOMMENT));
    let len = rec.u16_at(2).unwrap() as usize;
    assert_eq!(len, 13 + p.payload.len());
    // Signature, NUL terminator, baseline word (192), then the JSON payload.
    assert_eq!(&rec.params[4..14], b"Formularly");
    assert_eq!(rec.params[14], 0);
    assert_eq!(rec.u16_at(15), Some(192));
    assert_eq!(&rec.params[17..17 + p.payload.len()], &p.payload[..]);
}

#[test]
fn window_extent_uses_y_before_x_and_points_use_x_before_y() {
    let p = sample_picture();
    let file = WmfFile::parse(&write_wmf(&p).unwrap()).unwrap();
    let ext = file.records_of(META_SETWINDOWEXT)[0];
    assert_eq!(ext.i16_at(0), Some(1120)); // y
    assert_eq!(ext.i16_at(2), Some(3072)); // x
    let org = file.records_of(META_SETWINDOWORG)[0];
    assert_eq!((org.i16_at(0), org.i16_at(2)), (Some(0), Some(0)));
    // Rectangle fill (4,5)–(14,11) pt → (128,160)–(448,352) units, PointS (x,y).
    let polys = file.records_of(META_POLYGON);
    assert_eq!(polys.len(), 2);
    let rect = polys
        .iter()
        .find(|r| r.u16_at(0) == Some(4))
        .expect("rectangle polygon");
    let pts = rect.points_x_y(2);
    assert_eq!(pts, vec![(128, 160), (448, 160), (448, 352), (128, 352)]);

    // The straight red stroke uses a polyline with the same point order.
    let lines = file.records_of(META_POLYLINE);
    assert!(lines.iter().any(|r| {
        let n = r.u16_at(0).unwrap() as usize;
        n >= 2 && r.points_x_y(2) == vec![(0, 640), (640, 640)]
    }));
}

#[test]
fn pens_and_brushes_are_selected_with_the_right_attributes() {
    let p = sample_picture();
    let file = WmfFile::parse(&write_wmf(&p).unwrap()).unwrap();
    let pens = file.records_of(META_CREATEPENINDIRECT);
    // Red 1 pt pen: style 0, width 32 units, colour 0x000000FF (BGR).
    assert!(pens.iter().any(|r| {
        r.u16_at(0) == Some(PS_SOLID)
            && r.i16_at(2) == Some(32)
            && r.u32_at(6) == Some(0x0000_00FF)
    }));
    // Blue 0.75 pt pen: width 24 units, colour 0x00FF0000.
    assert!(pens.iter().any(|r| {
        r.i16_at(2) == Some(24) && r.u32_at(6) == Some(0x00FF_0000)
    }));
    // Null pen for fills.
    assert!(pens.iter().any(|r| r.u16_at(0) == Some(PS_NULL)));
    let brushes = file.records_of(META_CREATEBRUSHINDIRECT);
    // Dark text colour #111827 → COLORREF 0x00271811, solid brush.
    assert!(brushes.iter().any(|r| {
        r.u16_at(0) == Some(BS_SOLID) && r.u32_at(2) == Some(0x0027_1811)
    }));
    // Green circle brush #008000 → 0x00008000.
    assert!(brushes.iter().any(|r| r.u32_at(2) == Some(0x0000_8000)));
    // Null brush for strokes.
    assert!(brushes.iter().any(|r| r.u16_at(0) == Some(BS_NULL)));
    assert!(!file.records_of(META_SELECTOBJECT).is_empty());
    // Fill mode is set to winding for the rectangle.
    assert_eq!(file.records_of(META_SETPOLYFILLMODE)[0].u16_at(0), Some(WINDING_FILL));
    // The dashed line pen carries butt caps and miter joins.
    assert!(pens.iter().any(|r| r.u16_at(0) == Some(PS_SOLID | PS_ENDCAP_FLAT | PS_JOIN_MITER)));
    // Text horizontal scaling multiplies the advance array.
    let mut q = empty_picture(b"");
    q.ops.push(formularly_picture::Op::Text {
        x: 2.0,
        y: 12.0,
        text: "a".into(),
        size: 12.0,
        color: formularly_picture::Color::BLACK,
        italic: false,
        bold: false,
        mono: false,
        sx: 1.5,
        sy: 1.0,
        dx: Some(vec![4.0]),
    });
    let file = WmfFile::parse(&write_wmf(&q).unwrap()).unwrap();
    let rec = file.records_of(META_EXTTEXTOUT)[0];
    assert_eq!(rec.i16_at(10), Some(192)); // 4 pt × 1.5 × 32
}

#[test]
fn text_record_has_y_x_order_and_advance_array() {
    let p = sample_picture();
    let file = WmfFile::parse(&write_wmf(&p).unwrap()).unwrap();
    let text = file.records_of(META_EXTTEXTOUT);
    assert_eq!(text.len(), 1);
    let rec = text[0];
    // x=10 pt, y=24 pt → 320, 768 units; META_EXTTEXTOUT stores y then x.
    assert_eq!(rec.i16_at(0), Some(768));
    assert_eq!(rec.i16_at(2), Some(320));
    assert_eq!(rec.i16_at(4), Some(1));
    assert_eq!(rec.u16_at(6), Some(0));
    assert_eq!(exttextout_string(&rec.params).as_deref(), Some("x"));
    // 1 character → one padding byte then the 16-bit advance (6 pt = 192).
    assert_eq!(rec.params[8], b'x');
    assert_eq!(rec.i16_at(10), Some(192));
    // A font was created: height -384 (12 pt), weight 400, face.
    let fonts = file.records_of(META_CREATEFONTINDIRECT);
    assert_eq!(fonts.len(), 1);
    assert_eq!(fonts[0].i16_at(0), Some(-384));
    assert_eq!(fonts[0].i16_at(8), Some(400));
    let face = &fonts[0].params[18..50];
    let name_end = face.iter().position(|b| *b == 0).unwrap_or(face.len());
    assert_eq!(&face[..name_end], b"Cambria Math");
}

#[test]
fn determinism_writing_twice_gives_identical_bytes() {
    let p = sample_picture();
    let a = write_wmf(&p).unwrap();
    let b = write_wmf(&p).unwrap();
    assert_eq!(a, b);
    let e1 = formularly_picture::write_emf(&p).unwrap();
    let e2 = formularly_picture::write_emf(&p).unwrap();
    assert_eq!(e1, e2);
}

#[test]
fn dashed_stroke_produces_multiple_polylines() {
    let p = sample_picture();
    let file = WmfFile::parse(&write_wmf(&p).unwrap()).unwrap();
    // The dashed line is 30 pt long with a 4/3 pt pattern → 5 runs.
    let runs: Vec<_> = file
        .records_of(META_POLYLINE)
        .into_iter()
        .filter(|r| {
            let pts = r.points_x_y(2);
            pts.len() >= 2 && pts.iter().all(|(_, y)| *y == 30 * 32)
        })
        .collect();
    assert!(runs.len() >= 4, "runs: {}", runs.len());
    // Each straight run stays horizontal and inside the source segment.
    for run in runs {
        for (x, _) in run.points_x_y(2) {
            assert!(x >= 10 * 32 - 1 && x <= 40 * 32 + 1);
        }
    }
}

#[test]
fn curves_are_flattened_into_polylines() {
    let p = sample_picture();
    let file = WmfFile::parse(&write_wmf(&p).unwrap()).unwrap();
    // The cubic curve spans x 30..50 pt at 32 units/pt.
    let curve = file
        .records_of(META_POLYLINE)
        .into_iter()
        .find(|r| {
            let pts = r.points_x_y(2);
            pts.len() > 5 && pts.iter().any(|(x, _)| *x == 50 * 32) && pts.iter().any(|(x, _)| *x == 30 * 32)
        })
        .expect("flattened cubic polyline");
    let pts = curve.points_x_y(2);
    assert!(pts.len() > 8);
    assert!(pts.iter().all(|(_, y)| *y >= 10 * 32 && *y <= 25 * 32 + 1));
}

#[test]
fn large_payload_is_chunked_across_comment_records() {
    // A 9 KB payload fits one comment record.
    let payload: Vec<u8> = (0..9000u32).map(|i| b'a' + (i % 26) as u8).collect();
    let p = empty_picture(&payload);
    let file = WmfFile::parse(&write_wmf(&p).unwrap()).unwrap();
    assert_eq!(file.comment_payloads().len(), 1);
    let out = file.formularly_comment().unwrap().unwrap();
    assert_eq!(out.payload, payload);
    assert_eq!(out.baseline_16ths, 32); // 2 pt × 16

    // A payload beyond the 16-bit comment limit is split into continuation
    // records and reassembles to the same bytes.
    let big: Vec<u8> = (0..140_000u32).map(|i| b'a' + (i % 26) as u8).collect();
    let p = empty_picture(&big);
    let file = WmfFile::parse(&write_wmf(&p).unwrap()).unwrap();
    let comments = file.comment_payloads();
    assert_eq!(comments.len(), 3);
    assert!(comments.iter().all(|c| c.len() <= u16::MAX as usize));
    assert_eq!(&comments[1][..11], b"Formularly+");
    let out = file.formularly_comment().unwrap().unwrap();
    assert_eq!(out.payload, big);
    assert_eq!(out.baseline_16ths, 32);
}

#[test]
fn empty_picture_still_has_comment_and_eof() {
    let p = empty_picture(b"{}");
    let file = WmfFile::parse(&write_wmf(&p).unwrap()).unwrap();
    let functions = file.functions();
    assert!(functions.contains(&META_ESCAPE));
    assert_eq!(*functions.last().unwrap(), META_EOF);
    let comment = file.formularly_comment().unwrap().unwrap();
    assert_eq!(comment.payload, b"{}");
    assert_eq!(comment.baseline_16ths, 32);
}

#[test]
fn units_shrink_for_very_large_pictures() {
    // 2000 pt × 32 would exceed the 16-bit range → 16 units/pt.
    let mut p = Picture::new(2000.0, 30.0, 5.0);
    p.payload = b"{}".to_vec();
    let file = WmfFile::parse(&write_wmf(&p).unwrap()).unwrap();
    let ph = file.placeable.as_ref().unwrap();
    assert_eq!(ph.units_per_inch, 72 * 16);
    assert_eq!(ph.right, 32000);
    // 10 000 pt → 2 units/pt.
    let mut p = Picture::new(10000.0, 30.0, 5.0);
    p.payload = b"{}".to_vec();
    let file = WmfFile::parse(&write_wmf(&p).unwrap()).unwrap();
    let ph = file.placeable.as_ref().unwrap();
    assert_eq!(ph.units_per_inch, 72 * 2);
    assert_eq!(ph.right, 20000);
    // Beyond the 16-bit range even at 1 unit/pt → explicit error.
    let mut p = Picture::new(40000.0, 30.0, 5.0);
    p.payload = b"{}".to_vec();
    assert!(matches!(write_wmf(&p), Err(PictureError::TooLarge(_))));
}

#[test]
fn non_ansi_text_errors_or_falls_back() {
    let mut p = Picture::new(40.0, 20.0, 4.0);
    p.ops.push(formularly_picture::Op::Text {
        x: 2.0,
        y: 12.0,
        text: "α∫".into(),
        size: 12.0,
        color: formularly_picture::Color::BLACK,
        italic: false,
        bold: false,
        mono: false,
        sx: 1.0,
        sy: 1.0,
        dx: None,
    });
    assert!(matches!(write_wmf(&p), Err(PictureError::UnsupportedText(_))));
    let replace = WmfOptions { text_fallback: TextFallback::Replace };
    let file = WmfFile::parse(&write_wmf_with(&p, &replace).unwrap()).unwrap();
    let rec = file.records_of(META_EXTTEXTOUT)[0];
    assert_eq!(exttextout_string(&rec.params).as_deref(), Some("??"));
    let skip = WmfOptions { text_fallback: TextFallback::Skip };
    let file = WmfFile::parse(&write_wmf_with(&p, &skip).unwrap()).unwrap();
    assert!(file.records_of(META_EXTTEXTOUT).is_empty());
    // Latin-1 and Windows-1252 characters encode directly (€ → 0x80).
    let mut q = Picture::new(40.0, 20.0, 4.0);
    q.ops.push(formularly_picture::Op::Text {
        x: 2.0,
        y: 12.0,
        text: "é±€".into(),
        size: 10.0,
        color: formularly_picture::Color::BLACK,
        italic: false,
        bold: false,
        mono: false,
        sx: 1.0,
        sy: 1.0,
        dx: None,
    });
    let file = WmfFile::parse(&write_wmf(&q).unwrap()).unwrap();
    let rec = file.records_of(META_EXTTEXTOUT)[0];
    assert_eq!(exttextout_string(&rec.params).as_deref(), Some("é±€"));
    assert_eq!(rec.params[8], 0xE9);
    assert_eq!(rec.params[10], 0x80);
}

#[test]
fn rejects_corrupt_files() {
    let bytes = write_wmf(&sample_picture()).unwrap();
    // Truncated placeable header.
    assert!(WmfFile::parse(&bytes[..10]).is_err());
    // Bad placeable key.
    let mut bad = bytes.clone();
    bad[0] = 0;
    assert!(WmfFile::parse(&bad).is_err());
    // Truncated body: header claims more than the file holds.
    assert!(WmfFile::parse(&bytes[..bytes.len() - 4]).is_err());
    // Corrupt record size.
    let mut bad = bytes.clone();
    bad[22 + 18] = 0;
    bad[22 + 19] = 0;
    bad[22 + 20] = 0;
    bad[22 + 21] = 0;
    assert!(WmfFile::parse(&bad).is_err());
    // Checksum helper rejects a modified header.
    let ph = PlaceableHeader::parse(&bytes).unwrap();
    assert!(ph.checksum_valid());
    let mut ph2 = ph.clone();
    ph2.right += 1;
    assert!(!ph2.checksum_valid());
}

#[test]
fn parse_rejects_invalid_picture_measurements() {
    let mut p = Picture::new(10.0, 5.0, 0.0);
    p.depth_pt = 6.0;
    assert!(write_wmf(&p).is_err());
    let mut p = Picture::new(0.0, 5.0, 0.0);
    p.width_pt = 0.0;
    assert!(write_wmf(&p).is_err());
    let mut p = Picture::new(10.0, 5.0, -1.0);
    p.depth_pt = -1.0;
    assert!(write_wmf(&p).is_err());
}

#[test]
fn multi_outline_glyphs_use_well_formed_polypolygon_layout() {
    let Some(font) = common::stix_font() else {
        eprintln!("bundled STIX font not found; skipping multi-outline glyph test");
        return;
    };
    let glyphs = "b±=4a∞ed";
    let mut p = Picture::new(240.0, 48.0, 12.0);
    p.ops.push(Op::Text {
        x: 2.0,
        y: 32.0,
        text: glyphs.into(),
        size: 24.0,
        color: Color::BLACK,
        italic: false,
        bold: false,
        mono: false,
        sx: 1.0,
        sy: 1.0,
        dx: None,
    });
    let outlined = p.outline_text(&FontSet::new(FontFace::new(font))).unwrap();
    // The 240 × 48 pt picture fits the 32 units/pt WMF grid.
    let units = 32u32;
    let tolerance_pt = 0.5 / units as f64;
    let mut expected = Vec::new();
    for op in &outlined.ops {
        let Op::Path { path, fill: Some(_), .. } = op else {
            continue;
        };
        let mut contours = Vec::new();
        for subpath in path.to_subpaths() {
            let mut pts: Vec<(i16, i16)> = Vec::new();
            for point in subpath.flatten(tolerance_pt) {
                let q = (
                    formularly_picture::geom::clamp_i16(round_half_up(point.x * units as f64)),
                    formularly_picture::geom::clamp_i16(round_half_up(point.y * units as f64)),
                );
                if pts.last() != Some(&q) {
                    pts.push(q);
                }
            }
            if pts.len() > 1 && pts.first() == pts.last() {
                pts.pop();
            }
            if pts.len() >= 3 {
                contours.push(pts);
            }
        }
        expected.push(contours);
    }
    assert_eq!(expected.len(), glyphs.chars().count(), "one filled path per glyph");
    for (ch, contours) in glyphs.chars().zip(&expected) {
        assert!(contours.len() >= 2, "{ch} should have more than one outline");
    }
    let file = WmfFile::parse(&write_wmf(&outlined).unwrap()).unwrap();
    let fills: Vec<&WmfRecord> = file
        .records
        .iter()
        .filter(|r| matches!(r.function, META_POLYGON | META_POLYPOLYGON))
        .collect();
    assert_eq!(fills.len(), expected.len(), "one fill record per glyph");
    for ((ch, contours), rec) in glyphs.chars().zip(&expected).zip(&fills) {
        assert_eq!(rec.function, META_POLYPOLYGON, "{ch}");
        let n = rec.u16_at(0).unwrap() as usize;
        assert_eq!(n, contours.len(), "{ch}: NumberOfPolygons");
        let mut total = 0usize;
        for (i, contour) in contours.iter().enumerate() {
            let c = rec.u16_at(2 + i * 2).unwrap() as usize;
            assert_eq!(c, contour.len(), "{ch}: PolygonPointCount[{i}]");
            total += c;
        }
        // WMF 2.3.2.16: NumberOfPolygons, PolygonPointCount[], aPoints[]
        // directly (no total-points field, unlike EMF).
        let points_at = 2 + 2 * n;
        assert_eq!(rec.params.len(), points_at + 4 * total, "{ch}: params length");
        assert_eq!(rec.points_x_y(points_at).len(), total);
        let mut at = points_at;
        for contour in contours {
            for &(x, y) in contour {
                assert_eq!(rec.i16_at(at), Some(x), "{ch}: x at {at}");
                assert_eq!(rec.i16_at(at + 2), Some(y), "{ch}: y at {at}");
                at += 4;
            }
        }
        assert_eq!(at, rec.params.len());
    }
}
