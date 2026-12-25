mod common;

use serde_json::json;

use formularly_core::anchors::{
    anchor_numbers, baseline_half_points, bookmark_for, cell_text_width_twips, emu_to_pt,
    expected_anchor, format_pt, parse_bookmark, parse_shape_name, parse_tag, pt_to_emu,
    pt_to_twips, same_anchor_value, shape_name, tab_positions, tag_for, text_width_twips,
    twips_to_emu, vml_style,
};
use formularly_core::constants as C;

use common::make_object_with;

#[test]
fn tag_round_trip() {
    let eq_id = "eq_0123456789AB";
    let tag = tag_for(eq_id).unwrap();
    assert_eq!(tag, "eqe:v1:eq_0123456789AB");
    assert_eq!(parse_tag(&tag), Some((eq_id.to_string(), false)));
}

#[test]
fn legacy_tags_are_accepted() {
    let eq_id = "eq_0123456789AB";
    assert_eq!(parse_tag(&format!("meq:{eq_id}")), Some((eq_id.to_string(), true)));
    assert_eq!(parse_tag(&format!("eqe:{eq_id}")), Some((eq_id.to_string(), true)));
    assert!(parse_tag("eqe:v1:eq_bad").is_none());
    assert!(parse_tag(&format!("eqe:v2:{eq_id}")).is_none());
}

#[test]
fn invalid_ids_are_refused() {
    for bad in ["eq_short", "xx_0123456789AB", "eq_0123456789AI", "eq_0123456789AO"] {
        assert!(tag_for(bad).is_err(), "{bad}");
        assert!(shape_name(bad).is_err(), "{bad}");
        assert!(bookmark_for(bad, false).is_err(), "{bad}");
    }
}

#[test]
fn bookmarks_round_trip() {
    let eq_id = "eq_0123456789AB";
    let bm = bookmark_for(eq_id, false).unwrap();
    assert_eq!(bm, "meq_eq_0123456789AB");
    assert_eq!(parse_bookmark(&bm), Some((eq_id.to_string(), false)));
    let num = bookmark_for(eq_id, true).unwrap();
    assert_eq!(num, "meqnum_0123456789AB");
    assert_eq!(parse_bookmark(&num), Some((eq_id.to_string(), true)));
    assert!(num.len() <= C::MAX_BOOKMARK_LENGTH);
    assert!(parse_bookmark("other").is_none());
    assert!(parse_bookmark("meq_eq_bad").is_none());
}

#[test]
fn ole_identity_vocabulary_matches() {
    assert_eq!(C::PROGID, "Formularly.Equation");
    assert!(C::PROGID_ALIASES.contains(&"Formularly.Equation.1"));
    assert_eq!(C::REGISTERED_CLSID, "{14209B92-0A1B-571E-AF61-84383679BB38}");
    assert_eq!(C::OLE_STREAM_NAME, "Formularly Equation");
    assert_eq!(C::OLE_USER_TYPE, "Formularly Equation");
    assert_eq!(C::OLE_CLIPBOARD_FORMAT, "Formularly Equation Data");
    assert_eq!(C::GENERATOR, format!("Formularly {}", formularly_core::PRODUCT_VERSION));
}

#[test]
fn shape_names() {
    let eq_id = "eq_0123456789AB";
    let name = shape_name(eq_id).unwrap();
    assert_eq!(name, "Formularly Equation eq_0123456789AB");
    assert_eq!(parse_shape_name(&name), Some(eq_id.to_string()));
    assert!(parse_shape_name("Picture 1").is_none());
    assert!(parse_shape_name("Formularly Equation eq_bad").is_none());
}

#[test]
fn unit_conversions() {
    assert_eq!(pt_to_twips(96.3), 1926);
    assert_eq!(pt_to_emu(96.3), 1223010);
    assert_eq!(twips_to_emu(1926.0), 1223010);
    assert_eq!(baseline_half_points(12.0), -24);
    assert_eq!(baseline_half_points(0.0), 0);
    assert_eq!(baseline_half_points(2.25), -5);
    assert_eq!(format_pt(96.3), "96.3");
    assert_eq!(format_pt(96.0), "96");
    assert_eq!(format_pt(12.345), "12.35");
    assert_eq!(vml_style(96.3, 34.6), "width:96.3pt;height:34.6pt");
    assert!((emu_to_pt(609600.0) - 48.0).abs() < 1e-9);
}

#[test]
fn text_width_and_tabs() {
    assert_eq!(text_width_twips(None, None, None), 9360);
    assert_eq!(text_width_twips(Some(12240), Some(1440), Some(1440)), 9360);
    assert_eq!(text_width_twips(Some(12240), None, None), 9360);
    assert_eq!(text_width_twips(Some(3000), Some(1000), Some(1000)), C::MIN_TEXT_WIDTH_TWIPS);
    assert_eq!(tab_positions(9360), (4680, 9360));
    assert_eq!(tab_positions(8001), (4000, 8001));
}

#[test]
fn table_cell_width() {
    assert_eq!(cell_text_width_twips(4000, 108, 108), Some(4000 - 216));
    assert_eq!(cell_text_width_twips(800, 108, 108), None);
    assert_eq!(cell_text_width_twips(4000, 100, 100), Some(3800));
}

#[test]
fn anchor_numbers_match_small_render() {
    let payload = make_object_with(None, "inline", None, 1, None, None, None).to_payload();
    let numbers = anchor_numbers(&payload).unwrap();
    assert_eq!(numbers["position_half_points"], -12);
    assert_eq!(numbers["dxa_orig"], 960);
    assert_eq!(numbers["dya_orig"], 360);
    assert_eq!(numbers["extent_cx"], 609600);
    assert_eq!(numbers["extent_cy"], 228600);
    assert_eq!(numbers["vml_style"], "width:48pt;height:18pt");
}

#[test]
fn expected_inline_anchor() {
    let payload = make_object_with(None, "inline", None, 1, None, None, None).to_payload();
    let out = expected_anchor(&payload, "word.inline.ole", None).unwrap();
    assert_eq!(out["position_half_points"], -12);
    assert_eq!(out["tag"], format!("eqe:v1:{}", payload["id"].as_str().unwrap()));
    assert_eq!(out["bookmark"], bookmark_for(payload["id"].as_str().unwrap(), false).unwrap());
    let display = make_object_with(None, "display", None, 1, None, None, None).to_payload();
    assert!(expected_anchor(&display, "word.inline.drawing", None).is_err());
}

#[test]
fn expected_display_anchor_has_tabs_and_seq() {
    let numbering = json!({
        "enabled": true, "seq_name": "Equation", "template": "({n})",
        "bookmark": "meqnum_0123456789AB", "value": 1,
    });
    let payload = make_object_with(None, "display", Some("eq_0123456789AB"), 1, None,
                                   Some(numbering), None).to_payload();
    let out = expected_anchor(&payload, "word.display", None).unwrap();
    assert_eq!(out["position_half_points"], 0);
    assert_eq!(out["tab_center_twips"], 4680);
    assert_eq!(out["tab_right_twips"], 9360);
    assert_eq!(out["seq_name"], "Equation");
    assert_eq!(out["number_bookmark"], "meqnum_0123456789AB");
    let out = expected_anchor(&payload, "word.display", Some(4000)).unwrap();
    assert_eq!((out["tab_center_twips"].as_i64(), out["tab_right_twips"].as_i64()),
               (Some(2000), Some(4000)));
}

#[test]
fn expected_pptx_anchor() {
    let payload = make_object_with(None, "inline", Some("eq_0123456789AB"), 1, None, None, None)
        .to_payload();
    let out = expected_anchor(&payload, "powerpoint.picture", None).unwrap();
    assert_eq!(out["extent_cx"], 609600);
    assert_eq!(out["extent_cy"], 228600);
    assert_eq!(out["shape_name"], "Formularly Equation eq_0123456789AB");
}

#[test]
fn unknown_anchor_kind_is_refused() {
    let payload = make_object_with(None, "inline", None, 1, None, None, None).to_payload();
    assert!(expected_anchor(&payload, "word.magic", None).is_err());
}

#[test]
fn anchor_numbers_needs_render() {
    let mut payload = make_object_with(None, "inline", None, 1, None, None, None).to_payload();
    payload.as_object_mut().unwrap().remove("render");
    assert!(anchor_numbers(&payload).is_err());
}

#[test]
fn same_anchor_value_compares_with_tolerance() {
    assert!(same_anchor_value(None, None, 0));
    assert!(same_anchor_value(Some(1926), Some(1926), 0));
    assert!(same_anchor_value(Some(1920), Some(1926), 6));
    assert!(!same_anchor_value(Some(1920), Some(1926), 0));
    assert!(!same_anchor_value(Some(1), None, 0));
}

#[test]
fn part_names_follow_the_identity() {
    assert_eq!(C::media_part_name("word", "eq_0123456789AB", "png").unwrap(),
               "word/media/eqe_eq_0123456789AB.png");
    assert_eq!(C::media_part_name("powerpoint", "eq_0123456789AB", "svg").unwrap(),
               "ppt/media/eqe_eq_0123456789AB.svg");
    assert_eq!(C::embedding_part_name("word", "eq_0123456789AB").unwrap(),
               "word/embeddings/eqe_eq_0123456789AB.bin");
    assert_eq!(C::embedding_part_name("powerpoint", "eq_0123456789AB").unwrap(),
               "ppt/embeddings/eqe_eq_0123456789AB.bin");
    assert!(C::media_part_name("word", "eq_bad", "png").is_err());
    assert!(C::media_part_name("word", "eq_0123456789AB", "bmp").is_err());
    assert_eq!(C::part_name_id("word/media/eqe_eq_0123456789AB.png"),
               Some("eq_0123456789AB".to_string()));
    assert_eq!(C::part_name_id("ppt/embeddings/eqe_eq_0123456789AB.bin"),
               Some("eq_0123456789AB".to_string()));
    assert!(C::part_name_id("word/media/other.png").is_none());
}
