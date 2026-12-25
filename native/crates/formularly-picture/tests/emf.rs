//! Enhanced Metafile writer and reader.

mod common;

use common::{empty_picture, sample_picture};
use formularly_picture::emf::*;
use formularly_picture::{
    emr_exttextoutw, emr_polygon_points, emr_polypolygon_points, round_half_up, write_emf, Color,
    FontFace, FontSet, Op, Picture, PictureError,
};

#[test]
fn header_is_complete_and_self_consistent() {
    let p = sample_picture();
    let bytes = write_emf(&p).unwrap();
    let file = EmfFile::parse(&bytes).unwrap();
    let h = &file.header;
    assert_eq!(h.record_type, EMR_HEADER);
    assert_eq!(h.size, 108);
    assert_eq!(h.signature, EMF_SIGNATURE);
    assert_eq!(h.version, EMF_VERSION);
    assert_eq!(h.bytes as usize, bytes.len());
    assert_eq!(h.records as usize, file.records.len());
    // 96 × 35 pt at 32 units/pt.
    assert_eq!(h.bounds, [0, 0, 3072, 1120]);
    // 0.01 mm frame: pt × 2540 / 72.
    assert_eq!(h.frame, [0, 0, 3387, 1235]);
    assert_eq!(h.device, [3072, 1120]);
    assert_eq!(h.millimeters, [34, 12]);
    assert_eq!(h.micrometers, [33867, 12347]);
    assert_eq!(h.pal_entries, 0);
    assert_eq!(h.description, 0);
    assert!(h.handles >= 3);
    // Every record is 4-byte aligned and the sizes add up to the file length.
    let sum: u32 = file.records.iter().map(|r| r.size).sum();
    assert_eq!(sum as usize, bytes.len());
    assert_eq!(file.records[0].kind, EMR_HEADER);
    let last = file.records.last().unwrap();
    assert_eq!(last.kind, EMR_EOF);
    assert_eq!(last.size, 20);
}

#[test]
fn setup_records_map_logical_units_one_to_one() {
    let file = EmfFile::parse(&write_emf(&sample_picture()).unwrap()).unwrap();
    assert_eq!(file.records_of(EMR_SETMAPMODE)[0].u32_at(0), Some(MM_ANISOTROPIC));
    let wext = file.records_of(EMR_SETWINDOWEXTEX)[0];
    assert_eq!((wext.i32_at(0), wext.i32_at(4)), (Some(3072), Some(1120)));
    let vext = file.records_of(EMR_SETVIEWPORTEXTEX)[0];
    assert_eq!((vext.i32_at(0), vext.i32_at(4)), (Some(3072), Some(1120)));
    let worg = file.records_of(EMR_SETWINDOWORGEX)[0];
    assert_eq!((worg.i32_at(0), worg.i32_at(4)), (Some(0), Some(0)));
    assert_eq!(file.records_of(EMR_SETBKMODE)[0].u32_at(0), Some(TRANSPARENT));
    assert_eq!(file.records_of(EMR_SETTEXTALIGN)[0].u32_at(0), Some(TA_BASELINE_LEFT));
    assert_eq!(file.records_of(EMR_SETPOLYFILLMODE)[0].u32_at(0), Some(WINDING_FILL));
}

#[test]
fn comment_record_carries_baseline_and_payload() {
    let p = sample_picture();
    let file = EmfFile::parse(&write_emf(&p).unwrap()).unwrap();
    let comment = file.formularly_comment().unwrap().unwrap();
    assert_eq!(comment.baseline_16ths, 192);
    assert_eq!(comment.payload, br#"{"id":"eq_test","rev":1}"#);
    let comments = file.records_of(EMR_GDICOMMENT);
    assert_eq!(comments.len(), 1);
    // cbData excludes the alignment padding and equals 13 + payload length.
    assert_eq!(comments[0].u32_at(0), Some(13 + p.payload.len() as u32));
    assert_eq!(&comments[0].data[4..14], b"Formularly");
    assert_eq!(comments[0].data[14], 0);
    assert_eq!(comments[0].u16_at(15), Some(192));
    assert_eq!(&comments[0].data[17..17 + p.payload.len()], &p.payload[..]);
    // Comment sits before the first drawing record.
    let first_comment = file.records.iter().position(|r| r.kind == EMR_GDICOMMENT).unwrap();
    let first_draw = file
        .records
        .iter()
        .position(|r| matches!(r.kind, EMR_CREATEPEN | EMR_POLYGON | EMR_POLYLINE | EMR_EXTTEXTOUTW))
        .unwrap();
    assert!(first_comment < first_draw);
}

#[test]
fn filled_rectangle_becomes_polygon_with_device_bounds() {
    let file = EmfFile::parse(&write_emf(&sample_picture()).unwrap()).unwrap();
    let polys = file.records_of(EMR_POLYGON);
    assert_eq!(polys.len(), 2); // rectangle + circle
    let rect = polys
        .iter()
        .find(|r| emr_polygon_points(r).map(|p| p.len()) == Some(4))
        .expect("rectangle polygon");
    let pts = emr_polygon_points(rect).unwrap();
    assert_eq!(pts, vec![(128, 160), (448, 160), (448, 352), (128, 352)]);
    // Bounds: left 128, top 160, right 448, bottom 352.
    let bounds = [rect.i32_at(0).unwrap(), rect.i32_at(4).unwrap(), rect.i32_at(8).unwrap(), rect.i32_at(12).unwrap()];
    assert_eq!(bounds, [128, 160, 448, 352]);
    // Solid brush #111827 (COLORREF 0x00271811).
    let brushes = file.records_of(EMR_CREATEBRUSHINDIRECT);
    assert!(brushes.iter().any(|r| r.u32_at(4) == Some(BS_SOLID) && r.u32_at(8) == Some(0x0027_1811)));
}

#[test]
fn geometric_pens_carry_width_and_colour() {
    let file = EmfFile::parse(&write_emf(&sample_picture()).unwrap()).unwrap();
    let pens = file.records_of(EMR_CREATEPEN);
    // Red 1 pt pen: PS_GEOMETRIC | PS_SOLID, width 32, colour 0x000000FF.
    assert!(pens.iter().any(|r| {
        r.u32_at(4) == Some(PS_GEOMETRIC | PS_SOLID)
            && r.i32_at(8) == Some(32)
            && r.i32_at(12) == Some(0)
            && r.u32_at(16) == Some(0x0000_00FF)
    }));
    // Blue 0.75 pt pen → 24 units.
    assert!(pens.iter().any(|r| r.i32_at(8) == Some(24) && r.u32_at(16) == Some(0x00FF_0000)));
    // Null pen for fills.
    assert!(pens.iter().any(|r| r.u32_at(4) == Some(PS_NULL)));
    // The dashed line uses butt caps and miter joins.
    assert!(pens.iter().any(|r| r.u32_at(4) == Some(PS_GEOMETRIC | PS_SOLID | PS_ENDCAP_FLAT | PS_JOIN_MITER)));
}

#[test]
fn cubic_strokes_use_polybezier_to_records() {
    let file = EmfFile::parse(&write_emf(&sample_picture()).unwrap()).unwrap();
    // Straight red stroke: MOVETOEX (0,640) then LINETO (640,640).
    let moves = file.records_of(EMR_MOVETOEX);
    assert!(moves.iter().any(|r| (r.i32_at(0), r.i32_at(4)) == (Some(0), Some(640))));
    let lines = file.records_of(EMR_LINETO);
    assert!(lines.iter().any(|r| (r.i32_at(0), r.i32_at(4)) == (Some(640), Some(640))));
    // Cubic: MOVETOEX (960,800) then POLYBEZIERTO with 3 points.
    assert!(moves.iter().any(|r| (r.i32_at(0), r.i32_at(4)) == (Some(960), Some(800))));
    let beziers = file.records_of(EMR_POLYBEZIERTO);
    assert_eq!(beziers.len(), 1);
    let pts = emr_polygon_points(beziers[0]).unwrap();
    assert_eq!(pts.len(), 3);
    assert_eq!(pts[0], (35 * 32, 10 * 32));
    assert_eq!(pts[1], (45 * 32, 10 * 32));
    assert_eq!(pts[2], (50 * 32, 25 * 32));
    // Closed sub-path: closing LINETO back to the start point.
    assert!(lines.iter().any(|r| (r.i32_at(0), r.i32_at(4)) == (Some(960), Some(800))));
}

#[test]
fn text_uses_ext_text_out_w_with_utf16_and_advances() {
    let file = EmfFile::parse(&write_emf(&sample_picture()).unwrap()).unwrap();
    let texts = file.records_of(EMR_EXTTEXTOUTW);
    assert_eq!(texts.len(), 1);
    let (x, y, text, dx) = emr_exttextoutw(texts[0]).unwrap();
    assert_eq!((x, y), (320, 768));
    assert_eq!(text, "x");
    assert_eq!(dx, vec![192]);
    // Font record: height −384 (12 pt), weight 400, face "Cambria Math".
    let fonts = file.records_of(EMR_EXTCREATEFONTINDIRECTW);
    assert_eq!(fonts.len(), 1);
    assert_eq!(fonts[0].i32_at(4), Some(-384));
    assert_eq!(fonts[0].i32_at(20), Some(400));
    let face_units: Vec<u16> = (0..32)
        .map(|i| u16::from_le_bytes([fonts[0].data[4 + 28 + i * 2], fonts[0].data[4 + 28 + i * 2 + 1]]))
        .collect();
    let end = face_units.iter().position(|u| *u == 0).unwrap_or(32);
    let face = String::from_utf16(&face_units[..end]).unwrap();
    assert_eq!(face, "Cambria Math");
    // The string offset points at the UTF-16 data directly after the fixed part.
    assert_eq!(texts[0].u32_at(40), Some(76));
    assert_eq!(texts[0].data[68], b'x');
    assert_eq!(texts[0].data[69], 0);
}

#[test]
fn utf16_supplementary_characters_round_trip() {
    let mut p = Picture::new(40.0, 20.0, 4.0);
    p.ops.push(Op::Text {
        x: 2.0,
        y: 12.0,
        text: "x²+𝕏".into(),
        size: 12.0,
        color: Color::BLACK,
        italic: false,
        bold: false,
        mono: false,
        sx: 1.0,
        sy: 1.0,
        dx: Some(vec![6.0, 6.0, 6.0, 6.0, 6.0]),
    });
    let file = EmfFile::parse(&write_emf(&p).unwrap()).unwrap();
    let rec = file.records_of(EMR_EXTTEXTOUTW)[0];
    let (_, _, text, dx) = emr_exttextoutw(rec).unwrap();
    assert_eq!(text, "x²+𝕏");
    // "𝕏" is a surrogate pair → 5 UTF-16 code units.
    assert_eq!(rec.u32_at(36), Some(5));
    assert_eq!(dx.len(), 5);
    assert!(dx.iter().all(|v| *v == 192));
    // Horizontal text scaling multiplies the advances.
    p.ops.clear();
    p.ops.push(Op::Text {
        x: 2.0,
        y: 12.0,
        text: "a".into(),
        size: 12.0,
        color: Color::BLACK,
        italic: false,
        bold: false,
        mono: false,
        sx: 1.5,
        sy: 1.0,
        dx: Some(vec![4.0]),
    });
    let file = EmfFile::parse(&write_emf(&p).unwrap()).unwrap();
    let rec = file.records_of(EMR_EXTTEXTOUTW)[0];
    let (_, _, text, dx) = emr_exttextoutw(rec).unwrap();
    assert_eq!(text, "a");
    assert_eq!(dx, vec![192]); // 4 pt × 1.5 × 32
}

#[test]
fn multi_character_text_without_advances_uses_font_advances() {
    let mut p = Picture::new(80.0, 20.0, 4.0);
    p.ops.push(Op::Text {
        x: 2.0,
        y: 12.0,
        text: "ab".into(),
        size: 12.0,
        color: Color::BLACK,
        italic: false,
        bold: false,
        mono: false,
        sx: 1.0,
        sy: 1.0,
        dx: None,
    });
    let file = EmfFile::parse(&write_emf(&p).unwrap()).unwrap();
    let rec = file.records_of(EMR_EXTTEXTOUTW)[0];
    let (_, _, text, dx) = emr_exttextoutw(rec).unwrap();
    assert_eq!(text, "ab");
    assert!(dx.is_empty());
    assert_eq!(rec.u32_at(64), Some(0)); // offDx = 0
}

#[test]
fn multiple_contours_use_polypolygon() {
    let mut p = Picture::new(40.0, 20.0, 4.0);
    // Two disjoint squares in one filled path.
    let path = formularly_picture::Path::parse("M 2 2 H 8 V 8 H 2 Z M 12 2 H 18 V 8 H 12 Z").unwrap();
    p.ops.push(Op::Path {
        path,
        fill: Some(Color::BLACK),
        stroke: None,
        width: 0.0,
        linecap: formularly_picture::LineCap::Butt,
        linejoin: formularly_picture::LineJoin::Miter,
        dash: None,
        even_odd: true,
    });
    let file = EmfFile::parse(&write_emf(&p).unwrap()).unwrap();
    let poly = file.records_of(EMR_POLYPOLYGON);
    assert_eq!(poly.len(), 1);
    let rec = poly[0];
    // MS-EMF 2.3.5.28: Bounds, NumberOfPolygons, Count (total points),
    // PolygonPointCount[NumberOfPolygons], aPoints[Count].
    assert_eq!(rec.u32_at(16), Some(2)); // NumberOfPolygons
    assert_eq!(rec.u32_at(20), Some(8)); // Count: 4 + 4 points
    assert_eq!(rec.u32_at(24), Some(4)); // PolygonPointCount[0]
    assert_eq!(rec.u32_at(28), Some(4)); // PolygonPointCount[1]
    assert_eq!(
        rec.data.len(),
        16 + 4 + 4 + 2 * 4 + 8 * 8,
        "polypolygon body layout"
    );
    assert_eq!(rec.size as usize, 8 + rec.data.len());
    let contours = emr_polypolygon_points(rec).unwrap();
    assert_eq!(contours.len(), 2);
    assert_eq!(contours[0].len(), 4);
    assert_eq!(contours[1].len(), 4);
    assert_eq!(contours[0][0], (64, 64));
    assert_eq!(contours[1][0], (384, 64));
    // evenodd → alternate fill mode (after the initial winding setup record).
    let modes: Vec<_> = file.records_of(EMR_SETPOLYFILLMODE).iter().map(|r| r.u32_at(0).unwrap()).collect();
    assert!(modes.contains(&ALTERNATE_FILL));
}

/// Filled contours as the metafile writers see them: flattened with the
/// writer tolerance, rounded to 1/32 pt units, consecutive duplicates and the
/// closing point removed, and contours shorter than three points dropped.
fn expected_filled_contours(outlined: &Picture, units: u32) -> Vec<Vec<Vec<(i32, i32)>>> {
    let tolerance_pt = 0.5 / units as f64;
    let mut glyphs = Vec::new();
    for op in &outlined.ops {
        let Op::Path { path, fill: Some(_), .. } = op else {
            continue;
        };
        let mut contours = Vec::new();
        for subpath in path.to_subpaths() {
            let mut pts: Vec<(i32, i32)> = Vec::new();
            for point in subpath.flatten(tolerance_pt) {
                let p = (
                    round_half_up(point.x * units as f64) as i32,
                    round_half_up(point.y * units as f64) as i32,
                );
                if pts.last() != Some(&p) {
                    pts.push(p);
                }
            }
            if pts.len() > 1 && pts.first() == pts.last() {
                pts.pop();
            }
            if pts.len() >= 3 {
                contours.push(pts);
            }
        }
        glyphs.push(contours);
    }
    glyphs
}

/// Every one of these characters has more than one outline in the bundled
/// maths face, so it is written as an `EMR_POLYPOLYGON` record.
const MULTI_OUTLINE_GLYPHS: &str = "b±=4a∞ed";

fn multi_outline_picture(font: Vec<u8>) -> Picture {
    let mut p = Picture::new(240.0, 48.0, 12.0);
    p.ops.push(Op::Text {
        x: 2.0,
        y: 32.0,
        text: MULTI_OUTLINE_GLYPHS.into(),
        size: 24.0,
        color: Color::BLACK,
        italic: false,
        bold: false,
        mono: false,
        sx: 1.0,
        sy: 1.0,
        dx: None,
    });
    let fonts = FontSet::new(FontFace::new(font));
    p.outline_text(&fonts).unwrap()
}

#[test]
fn multi_outline_glyphs_produce_well_formed_polypolygons_with_full_coverage() {
    let Some(font) = common::stix_font() else {
        eprintln!("bundled STIX font not found; skipping multi-outline glyph test");
        return;
    };
    let outlined = multi_outline_picture(font);
    let expected = expected_filled_contours(&outlined, EMF_UNITS_PER_PT as u32);
    assert_eq!(expected.len(), MULTI_OUTLINE_GLYPHS.chars().count(), "one filled path per glyph");
    for (ch, contours) in MULTI_OUTLINE_GLYPHS.chars().zip(&expected) {
        assert!(
            contours.len() >= 2,
            "{ch} should have more than one outline, got {}",
            contours.len()
        );
    }

    let bytes = write_emf(&outlined).unwrap();
    let file = EmfFile::parse(&bytes).unwrap();
    assert!(file.records_of(EMR_EXTTEXTOUTW).is_empty(), "glyphs are outlines, not text");
    let fills: Vec<&EmfRecord> = file
        .records
        .iter()
        .filter(|r| matches!(r.kind, EMR_POLYGON | EMR_POLYPOLYGON))
        .collect();
    assert_eq!(fills.len(), expected.len(), "one fill record per glyph");

    for ((ch, contours), rec) in MULTI_OUTLINE_GLYPHS.chars().zip(&expected).zip(&fills) {
        if contours.len() == 1 {
            assert_eq!(rec.kind, EMR_POLYGON, "{ch}");
            assert_eq!(emr_polygon_points(rec).unwrap(), contours[0], "{ch}");
            continue;
        }
        assert_eq!(rec.kind, EMR_POLYPOLYGON, "{ch}");
        let n = contours.len() as u32;
        let count: u32 = contours.iter().map(|c| c.len() as u32).sum();
        assert_eq!(rec.u32_at(16), Some(n), "{ch}: NumberOfPolygons");
        assert_eq!(rec.u32_at(20), Some(count), "{ch}: Count");
        let mut sum = 0u32;
        for (i, contour) in contours.iter().enumerate() {
            let c = rec.u32_at(24 + i * 4).unwrap_or_else(|| panic!("{ch}: missing PolygonPointCount[{i}]"));
            assert_eq!(c as usize, contour.len(), "{ch}: PolygonPointCount[{i}]");
            sum += c;
        }
        assert_eq!(sum, count, "{ch}: PolygonPointCount adds up to Count");
        assert_eq!(
            rec.data.len(),
            24 + 4 * contours.len() + 8 * count as usize,
            "{ch}: body layout"
        );
        assert_eq!(rec.size as usize, 8 + rec.data.len(), "{ch}: record size");
        assert_eq!(rec.size % 4, 0, "{ch}: record alignment");
        let decoded = emr_polypolygon_points(rec).unwrap_or_else(|| panic!("{ch}: decode"));
        assert_eq!(decoded, *contours, "{ch}: every contour point survives");
        // Bounds enclose all points and are themselves ordered.
        let bounds = [
            rec.i32_at(0).unwrap(),
            rec.i32_at(4).unwrap(),
            rec.i32_at(8).unwrap(),
            rec.i32_at(12).unwrap(),
        ];
        assert!(bounds[0] <= bounds[2] && bounds[1] <= bounds[3], "{ch}: bounds {bounds:?}");
        for contour in &decoded {
            for &(x, y) in contour {
                assert!(
                    x >= bounds[0] && x <= bounds[2] && y >= bounds[1] && y <= bounds[3],
                    "{ch}: point ({x}, {y}) outside bounds {bounds:?}"
                );
            }
        }
    }
}

#[test]
fn polypolygon_reader_rejects_malformed_layouts() {
    // Start from a valid two-contour record.
    let mut p = Picture::new(40.0, 20.0, 4.0);
    p.ops.push(Op::Path {
        path: formularly_picture::Path::parse("M 2 2 H 8 V 8 H 2 Z M 12 2 H 18 V 8 H 12 Z").unwrap(),
        fill: Some(Color::BLACK),
        stroke: None,
        width: 0.0,
        linecap: formularly_picture::LineCap::Butt,
        linejoin: formularly_picture::LineJoin::Miter,
        dash: None,
        even_odd: false,
    });
    let file = EmfFile::parse(&write_emf(&p).unwrap()).unwrap();
    let valid = file.records_of(EMR_POLYPOLYGON)[0].clone();
    assert!(emr_polypolygon_points(&valid).is_some());

    // The old layout omitted the 4-byte Count field; removing it must make
    // the record invalid instead of shifting the counts into coordinates.
    let mut old_layout = valid.data.clone();
    old_layout.drain(20..24);
    let old = EmfRecord {
        kind: EMR_POLYPOLYGON,
        size: (8 + old_layout.len()) as u32,
        data: old_layout,
    };
    assert!(emr_polypolygon_points(&old).is_none(), "missing Count must be rejected");

    // Count must equal the sum of the per-polygon counts.
    let mut wrong_count = valid.data.clone();
    let count = u32::from_le_bytes(wrong_count[20..24].try_into().unwrap());
    wrong_count[20..24].copy_from_slice(&(count + 1).to_le_bytes());
    let rec = EmfRecord {
        kind: EMR_POLYPOLYGON,
        size: (8 + wrong_count.len()) as u32,
        data: wrong_count,
    };
    assert!(emr_polypolygon_points(&rec).is_none(), "Count mismatch must be rejected");

    // A truncated point array must be rejected.
    let mut truncated = valid.data.clone();
    truncated.truncate(truncated.len() - 8);
    let rec = EmfRecord {
        kind: EMR_POLYPOLYGON,
        size: (8 + truncated.len()) as u32,
        data: truncated,
    };
    assert!(emr_polypolygon_points(&rec).is_none(), "truncated points must be rejected");

    // Reject other record kinds.
    let other = EmfRecord { kind: EMR_POLYGON, size: valid.size, data: valid.data.clone() };
    assert!(emr_polypolygon_points(&other).is_none());
}

/// Strict body length in bytes for every record kind the writer emits,
/// following the MS-EMF record layouts.
fn expected_record_body_len(rec: &EmfRecord) -> Option<usize> {
    match rec.kind {
        EMR_HEADER => Some(100),
        EMR_POLYGON | EMR_POLYLINE | EMR_POLYBEZIERTO => {
            let count = rec.u32_at(16)? as usize;
            Some(20 + 8 * count)
        }
        EMR_POLYPOLYGON => {
            let polygons = rec.u32_at(16)? as usize;
            let count = rec.u32_at(20)? as usize;
            Some(24 + 4 * polygons + 8 * count)
        }
        EMR_SETWINDOWEXTEX | EMR_SETWINDOWORGEX | EMR_SETVIEWPORTEXTEX | EMR_SETVIEWPORTORGEX
        | EMR_MOVETOEX | EMR_LINETO => Some(8),
        EMR_SETMAPMODE | EMR_SETBKMODE | EMR_SETPOLYFILLMODE | EMR_SETTEXTALIGN
        | EMR_SETTEXTCOLOR | EMR_SETBKCOLOR | EMR_SELECTOBJECT => Some(4),
        EMR_CREATEPEN => Some(20),
        EMR_CREATEBRUSHINDIRECT => Some(16),
        EMR_EXTCREATEFONTINDIRECTW => Some(96),
        EMR_EXTTEXTOUTW => {
            let n_chars = rec.u32_at(36)? as usize;
            let off_string = rec.u32_at(40)? as usize;
            let off_dx = rec.u32_at(64)? as usize;
            if off_string != 76 || n_chars == 0 {
                return None;
            }
            let fixed = 68usize;
            let string_bytes = n_chars.checked_mul(2)?;
            let padded = fixed + (string_bytes + 3) / 4 * 4;
            if off_dx == 0 {
                Some(padded)
            } else if off_dx as usize == 8 + padded {
                Some(padded + n_chars * 4)
            } else {
                None
            }
        }
        EMR_GDICOMMENT => {
            let cb = rec.u32_at(0)? as usize;
            Some(4 + (cb + 3) / 4 * 4)
        }
        EMR_EOF => Some(12),
        _ => None,
    }
}

#[test]
fn record_layouts_match_the_metafile_format() {
    let mut pictures = vec![sample_picture()];
    if let Some(font) = common::stix_font() {
        pictures.push(multi_outline_picture(font));
    }
    for picture in &pictures {
        let bytes = write_emf(picture).unwrap();
        let file = EmfFile::parse(&bytes).unwrap();
        assert_eq!(file.header.bytes as usize, bytes.len());
        let mut sum = 0usize;
        for (index, rec) in file.records.iter().enumerate() {
            let expected = expected_record_body_len(rec)
                .unwrap_or_else(|| panic!("record {index}: unvalidated kind {}", rec.kind));
            assert_eq!(rec.data.len(), expected, "record {index}: kind {} body length", rec.kind);
            assert_eq!(rec.size as usize, 8 + expected, "record {index}: kind {} size", rec.kind);
            assert_eq!(rec.size % 4, 0, "record {index}: alignment");
            sum += rec.size as usize;
        }
        assert_eq!(sum, bytes.len());
        assert_eq!(file.header.records as usize, file.records.len());
        assert_eq!(file.records[0].kind, EMR_HEADER);
        assert_eq!(file.records.last().unwrap().kind, EMR_EOF);
    }
}

#[test]
fn dashed_stroke_is_split_into_polylines() {
    let file = EmfFile::parse(&write_emf(&sample_picture()).unwrap()).unwrap();
    let dashes: Vec<_> = file
        .records_of(EMR_POLYLINE)
        .into_iter()
        .filter(|r| {
            let pts = emr_polygon_points(r).unwrap();
            pts.len() >= 2 && pts.iter().all(|(_, y)| *y == 30 * 32)
        })
        .collect();
    assert!(dashes.len() >= 4, "dashes: {}", dashes.len());
    for d in dashes {
        let pts = emr_polygon_points(d).unwrap();
        for (x, _) in pts {
            assert!(x >= 10 * 32 - 1 && x <= 40 * 32 + 1);
        }
    }
}

#[test]
fn determinism_and_large_payload_comments() {
    let payload: Vec<u8> = (0..140_000u32).map(|i| b'a' + (i % 26) as u8).collect();
    let p = empty_picture(&payload);
    let a = write_emf(&p).unwrap();
    let b = write_emf(&p).unwrap();
    assert_eq!(a, b);
    let file = EmfFile::parse(&a).unwrap();
    // EMF comments have 32-bit lengths, so one record holds the whole payload.
    let comments = file.records_of(EMR_GDICOMMENT);
    assert_eq!(comments.len(), 1);
    assert_eq!(comments[0].u32_at(0), Some(13 + payload.len() as u32));
    let out = file.formularly_comment().unwrap().unwrap();
    assert_eq!(out.payload, payload);
    assert_eq!(out.baseline_16ths, 32);
}

#[test]
fn rejects_corrupt_files_and_bad_pictures() {
    let bytes = write_emf(&sample_picture()).unwrap();
    // Truncated header.
    assert!(EmfFile::parse(&bytes[..40]).is_err());
    // Bad signature.
    let mut bad = bytes.clone();
    bad[40] = 0;
    assert!(EmfFile::parse(&bad).is_err());
    // Declared length disagrees.
    let mut bad = bytes.clone();
    let len = (bytes.len() - 4) as u32;
    bad[48..52].copy_from_slice(&len.to_le_bytes());
    assert!(EmfFile::parse(&bad).is_err());
    // Truncated record stream.
    assert!(EmfFile::parse(&bytes[..bytes.len() - 4]).is_err());
    // Record size not a multiple of four.
    let mut bad = bytes.clone();
    bad[108 + 4] = 9;
    assert!(EmfFile::parse(&bad).is_err());

    let mut p = Picture::new(10.0, 5.0, 0.0);
    p.depth_pt = 6.0;
    assert!(write_emf(&p).is_err());
    let mut p = Picture::new(10.0, 5.0, -0.5);
    p.depth_pt = -0.5;
    assert!(write_emf(&p).is_err());
    let mut p = Picture::new(1e12, 5.0, 0.0);
    p.payload = b"{}".to_vec();
    assert!(matches!(write_emf(&p), Err(PictureError::TooLarge(_))));
}

#[test]
fn header_handle_count_covers_every_created_object() {
    let p = sample_picture();
    let bytes = write_emf(&p).unwrap();
    let file = EmfFile::parse(&bytes).unwrap();
    let mut created: Vec<u32> = Vec::new();
    let mut selected: Vec<u32> = Vec::new();
    for rec in &file.records {
        match rec.kind {
            EMR_CREATEPEN | EMR_CREATEBRUSHINDIRECT | EMR_EXTCREATEPEN | EMR_CREATEFONTINDIRECTW
            | EMR_EXTCREATEFONTINDIRECTW => created.push(rec.u32_at(0).unwrap()),
            EMR_SELECTOBJECT => selected.push(rec.u32_at(0).unwrap()),
            _ => {}
        }
    }
    let highest = *created.iter().max().unwrap();
    assert!(highest >= 2);
    assert_eq!(file.header.handles as u32, highest + 1);
    assert_eq!(created.len() as u32 + 1, file.header.handles as u32);
    for index in selected {
        assert!(index & 0x8000_0000 != 0 || index < file.header.handles as u32, "selected {index}");
    }
    // Wine's GDI allocates a table of exactly nHandles entries and only
    // accepts indexes below it; the bug was nHandles == highest.
    file.validate_handles().unwrap();
}

#[test]
fn parse_rejects_a_handle_count_one_too_small() {
    let mut bytes = write_emf(&sample_picture()).unwrap();
    let handles = u16::from_le_bytes([bytes[56], bytes[57]]);
    assert!(handles >= 3);
    bytes[56..58].copy_from_slice(&(handles - 1).to_le_bytes());
    let err = EmfFile::parse(&bytes).unwrap_err();
    assert!(matches!(err, PictureError::BadEmf(_)));
    assert!(format!("{err}").contains("handle table"), "{err}");
}

#[test]
fn empty_picture_still_reserves_the_metafile_handle() {
    let bytes = write_emf(&empty_picture(b"")).unwrap();
    let file = EmfFile::parse(&bytes).unwrap();
    assert_eq!(file.header.handles, 1);
    file.validate_handles().unwrap();
}
