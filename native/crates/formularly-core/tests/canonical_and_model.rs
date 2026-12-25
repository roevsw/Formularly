mod common;

use serde_json::{json, Value};

use formularly_core::canonical::{format_float, format_projection, semantic_projection};
use formularly_core::model::{
    adopt_live, derive_render, new_equation_id, parse_timestamp, reconcile, render_derivations,
    retarget_copy, round_half_up, utcnow, validate_payload, validate_render, RenderOptions,
    ValidationContext,
};
use formularly_core::report::ValidationReport;
use formularly_core::{
    ast_hash, canonical_bytes, canonical_json, format_hash, is_valid_id, payload_hash,
    semantic_hash, sha256_hex, sha256_hex_str, EquationObject,
};
use formularly_core::constants as C;

use common::{make_object, make_object_with, partition_matrix_ast, quadratic_ast, small_render};

#[test]
fn canonical_sorted_keys_and_compact_separators() {
    let text = canonical_json(&json!({
        "b": 1.0, "a": [2.5, true, null, "é"], "c": {"z": 1, "y": 2}
    })).unwrap();
    assert_eq!(text, "{\"a\":[2.5,true,null,\"é\"],\"b\":1,\"c\":{\"y\":2,\"z\":1}}");
    assert!(!text.contains(' '));
}

#[test]
fn canonical_numbers_are_normalised() {
    assert_eq!(format_float(1.0).unwrap(), "1");
    assert_eq!(format_float(-0.0).unwrap(), "0");
    assert_eq!(format_float(96.3).unwrap(), "96.3");
    assert_eq!(format_float(0.0001).unwrap(), "0.0001");
    assert_eq!(format_float(1e-7).unwrap(), "1e-7");
    assert_eq!(format_float(1e21).unwrap(), "1e+21");
    assert_eq!(format_float(1.5e-7).unwrap(), "1.5e-7");
    assert_eq!(format_float(1e20).unwrap(), "100000000000000000000");
    assert!(format_float(f64::NAN).is_err());
    assert!(format_float(f64::INFINITY).is_err());
    // Through serde_json values, integral floats print without a decimal point.
    assert_eq!(canonical_json(&json!(1.0)).unwrap(), "1");
}

#[test]
fn canonical_rejects_nul_and_matches_unicode() {
    assert!(canonical_json(&json!("a\u{0}b")).is_err());
    let text = canonical_json(&json!({"value": "−±√"})).unwrap();
    assert_eq!(text, "{\"value\":\"−±√\"}");
    assert_eq!(canonical_bytes(&json!({"a": 1})).unwrap(), b"{\"a\":1}");
}

#[test]
fn sha256_vectors() {
    assert_eq!(sha256_hex(b"abc"),
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
    assert_eq!(sha256_hex_str("abc"), sha256_hex(b"abc"));
    assert_eq!(sha256_hex(b""),
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
    assert_eq!(sha256_hex(b"The quick brown fox jumps over the lazy dog"),
        "d7a8fbb307d7809469ca9abcb0082e4f8d5651e46d3cdb762d02d0bf37c9e592");
}

#[test]
fn quadratic_render_numbers() {
    let render = derive_render(96.3, 34.6, 12.0, &RenderOptions::default());
    assert_eq!(render["width_twips"], 1926);
    assert_eq!(render["height_twips"], 692);
    assert_eq!(render["depth_twips"], 240);
    assert_eq!(render["width_emu"], 1223010);
    assert_eq!(render["height_emu"], 439420);
    assert_eq!(render["depth_emu"], 152400);
    assert_eq!(render["baseline_half_points"], -24);
    assert_eq!(render["pixel_width"], 803);
    assert_eq!(render["pixel_height"], 288);
    let dpi = derive_render(96.0, 35.0, 12.0,
        &RenderOptions { font_size_pt: 12.0, dpi: 600, color: "#000000", media: None });
    assert_eq!(dpi["width_twips"], 1920);
    assert_eq!(dpi["height_twips"], 700);
    assert_eq!(dpi["pixel_width"], 800);
    assert_eq!(dpi["pixel_height"], 292);
}

#[test]
fn whole_number_metrics_and_rounding() {
    let render = derive_render(48.0, 18.0, 6.0,
        &RenderOptions { font_size_pt: 12.0, dpi: 96, color: "#000000", media: None });
    assert_eq!(render["width_twips"], 960);
    assert_eq!(render["height_twips"], 360);
    assert_eq!(render["depth_twips"], 120);
    assert_eq!(render["width_emu"], 609600);
    assert_eq!(render["height_emu"], 228600);
    assert_eq!(render["depth_emu"], 76200);
    assert_eq!(render["baseline_half_points"], -12);
    assert_eq!((render["pixel_width"].as_i64(), render["pixel_height"].as_i64()), (Some(64), Some(24)));
    assert_eq!(round_half_up(2.5), 3);
    assert_eq!(round_half_up(2.4), 2);
    assert_eq!(round_half_up(-2.5), -3);
}

#[test]
fn derivations_match_derive() {
    let render = derive_render(37.25, 13.5, 4.25,
        &RenderOptions { font_size_pt: 12.0, dpi: 300, color: "#000000", media: None });
    let derived = render_derivations(&render);
    assert_eq!(derived.len(), 9);
    for (key, value) in &derived {
        assert_eq!(&render[key], value, "{key}");
    }
}

#[test]
fn render_validation_catches_inconsistent_fields() {
    let render = small_render();
    let mut rep = ValidationReport::new();
    validate_render(Some(&render), &mut rep, true, Some("eq_0123456789AB"), None);
    assert!(rep.ok(), "{:?}", rep.to_json());

    let mut bad = render.clone();
    bad["baseline_half_points"] = json!(-11);
    let mut rep = ValidationReport::new();
    validate_render(Some(&bad), &mut rep, true, None, None);
    assert!(rep.codes().contains(&"render.derived_mismatch"));

    let mut bad = render.clone();
    bad["depth_pt"] = json!(20.0);
    let mut rep = ValidationReport::new();
    validate_render(Some(&bad), &mut rep, true, None, None);
    assert!(rep.codes().contains(&"render.depth_exceeds_height"));

    let mut bad = render.clone();
    bad["width_pt"] = json!(0);
    let mut rep = ValidationReport::new();
    validate_render(Some(&bad), &mut rep, true, None, None);
    assert!(rep.codes().contains(&"render.width_nonpositive"));

    let mut bad = render.clone();
    bad.as_object_mut().unwrap().remove("width_twips");
    let mut rep = ValidationReport::new();
    validate_render(Some(&bad), &mut rep, true, None, None);
    assert!(rep.codes().contains(&"render.derived_missing"));
}

#[test]
fn new_id_shape_and_uniqueness() {
    let mut seen = std::collections::HashSet::new();
    for _ in 0..50 {
        let id = new_equation_id();
        assert!(is_valid_id(&id), "{id}");
        assert!(seen.insert(id));
    }
    for bad in ["eq_short", "xx_0123456789AB", "eq_0123456789AI", "eq_0123456789AO", ""] {
        assert!(!is_valid_id(bad), "{bad}");
    }
}

#[test]
fn build_stamps_all_hashes() {
    let obj = make_object();
    let payload = obj.to_payload();
    assert_eq!(payload["format"], C::PAYLOAD_FORMAT);
    assert_eq!(payload["version"], C::PAYLOAD_VERSION);
    assert_eq!(payload["hashes"]["ast"], json!(ast_hash(&payload["ast"]).unwrap()));
    assert_eq!(payload["hashes"]["semantic"], json!(semantic_hash(&payload["ast"]).unwrap()));
    assert_eq!(payload["hashes"]["format"],
               json!(format_hash(&payload["ast"], payload.get("style"),
                                 payload.get("render")).unwrap()));
    assert_eq!(payload["hashes"]["payload"], json!(payload_hash(&payload).unwrap()));
    let rep = validate_payload(&payload, true, None);
    assert!(rep.ok(), "{:?}", rep.to_json());
    assert!(rep.warnings.is_empty(), "{:?}", rep.to_json());
}

#[test]
fn payload_round_trip_is_byte_identical() {
    let obj = make_object();
    let payload = obj.to_payload();
    let text = canonical_json(&payload).unwrap();
    let again = EquationObject::from_payload(&serde_json::from_str(&text).unwrap()).unwrap();
    assert_eq!(again.to_bytes().unwrap(), obj.to_bytes().unwrap());
    assert_eq!(again.hashes, obj.hashes);
}

#[test]
fn unknown_top_level_field_survives_round_trip() {
    let obj = make_object();
    let mut payload = obj.to_payload();
    payload["x-future"] = json!({"kept": true});
    payload["hashes"]["payload"] = json!(payload_hash(&payload).unwrap());
    let rep = validate_payload(&payload, true, None);
    assert!(rep.ok(), "{:?}", rep.to_json());
    assert!(rep.warning_codes().contains(&"payload.unknown_field"));
    let loaded = EquationObject::from_payload(&payload).unwrap();
    assert_eq!(loaded.unknown.get("x-future"), Some(&json!({"kept": true})));
    assert_eq!(loaded.to_payload()["x-future"], json!({"kept": true}));
    assert_eq!(loaded.to_payload()["hashes"]["payload"], payload["hashes"]["payload"]);
}

#[test]
fn tampering_is_reported_by_each_hash() {
    let payload = make_object().to_payload();
    let mut tampered = payload.clone();
    tampered["ast"]["children"][0]["value"] = json!("y");
    let rep = validate_payload(&tampered, true, None);
    assert!(!rep.ok());
    for code in ["hash.ast_mismatch", "hash.semantic_mismatch", "hash.payload_mismatch"] {
        assert!(rep.codes().contains(&code), "{code}");
    }
    assert!(!rep.codes().contains(&"hash.format_mismatch"));
}

#[test]
fn colour_change_is_format_only() {
    let obj = make_object();
    let payload = obj.to_payload();
    let mut live = payload.clone();
    live["ast"]["children"][0]["color"] = json!("#ff0000");
    let mut live_obj = EquationObject::from_payload(&live).unwrap();
    live_obj.created = payload["created"].as_str().unwrap().to_string();
    live_obj.updated = payload["updated"].as_str().unwrap().to_string();
    live_obj.stamp().unwrap();
    let live = live_obj.to_payload();
    assert_eq!(semantic_hash(&live["ast"]).unwrap(), payload["hashes"]["semantic"].as_str().unwrap());
    assert_ne!(format_hash(&live["ast"], live.get("style"), live.get("render")).unwrap(),
               payload["hashes"]["format"].as_str().unwrap());
    let result = reconcile(Some(&payload), Some(&live));
    assert_eq!(result["state"], C::RECONCILE_FORMAT_ONLY);
}

#[test]
fn maths_change_is_external_edit() {
    let stored = make_object().to_payload();
    let mut live_obj = EquationObject::from_payload(&stored).unwrap();
    live_obj.ast["children"][0]["value"] = json!("z");
    live_obj.stamp().unwrap();
    let result = reconcile(Some(&stored), Some(&live_obj.to_payload()));
    assert_eq!(result["state"], C::RECONCILE_EXTERNAL_EDIT);
}

#[test]
fn geometry_change_is_identical_with_different_bytes() {
    let stored = make_object().to_payload();
    let mut live_obj = EquationObject::from_payload(&stored).unwrap();
    let render = derive_render(50.0, 18.0, 6.0,
        &RenderOptions { font_size_pt: 12.0, dpi: 96, color: "#000000", media: None });
    live_obj.render = render.as_object().unwrap().clone();
    live_obj.stamp().unwrap();
    let result = reconcile(Some(&stored), Some(&live_obj.to_payload()));
    assert_eq!(result["state"], C::RECONCILE_IDENTICAL);
    assert_eq!(result["payload_equal"], false);
}

#[test]
fn corrupt_payload_is_detected() {
    let payload = make_object().to_payload();
    let mut broken = payload.clone();
    broken["rev"] = json!(9);
    let result = reconcile(Some(&payload), Some(&broken));
    assert_eq!(result["state"], C::RECONCILE_CORRUPT);
}

#[test]
fn missing_and_orphan_states() {
    let payload = make_object().to_payload();
    assert_eq!(reconcile(Some(&payload), None)["state"], C::RECONCILE_MISSING);
    assert_eq!(reconcile(None, Some(&payload))["state"], C::RECONCILE_ORPHAN);
    assert_eq!(reconcile(None, None)["state"], C::RECONCILE_ERROR);
}

#[test]
fn adopt_live_keeps_identity_and_bumps_revision() {
    let stored = make_object().to_payload();
    let mut live_obj = EquationObject::from_payload(&stored).unwrap();
    live_obj.ast["children"][0]["value"] = json!("t");
    live_obj.stamp().unwrap();
    let adopted = adopt_live(&stored, &live_obj.to_payload(), "word",
                             Some("2030-02-03T04:05:06Z")).unwrap();
    assert_eq!(adopted["id"], stored["id"]);
    assert_eq!(adopted["rev"], stored["rev"].as_i64().unwrap() + 1);
    assert_eq!(adopted["source"], "word");
    assert_eq!(adopted["updated"], "2030-02-03T04:05:06Z");
    assert_eq!(adopted["ast"]["children"][0]["value"], "t");
    let rep = validate_payload(&adopted, true, None);
    assert!(rep.ok(), "{:?}", rep.to_json());
}

#[test]
fn bump_updates_hash_and_revision() {
    let mut obj = make_object();
    let before = obj.hashes.clone();
    obj.bump(Some("word"), Some("2030-02-03T04:05:06Z")).unwrap();
    assert_eq!(obj.rev, 2);
    assert_eq!(obj.updated, "2030-02-03T04:05:06Z");
    assert_ne!(obj.hashes["payload"], before["payload"]);
    assert_eq!(obj.hashes["semantic"], before["semantic"]);
    assert!(obj.validate(true, None).ok());
}

#[test]
fn rekey_gives_fresh_identity_and_media_names() {
    let obj = make_object_with(None, "inline", Some("eq_0123456789AB"), 1, None, None, None);
    let mut payload = obj.to_payload();
    payload["render"]["media"] = json!({
        "png": "word/media/eqe_eq_0123456789AB.png",
        "svg": "word/media/eqe_eq_0123456789AB.svg",
    });
    payload["hashes"]["format"] = json!(format_hash(&payload["ast"], payload.get("style"),
                                                     payload.get("render")).unwrap());
    payload["hashes"]["payload"] = json!(payload_hash(&payload).unwrap());
    let copy_payload = retarget_copy(&payload, "powerpoint", Some("2030-02-03T04:05:06Z")).unwrap();
    assert_ne!(copy_payload["id"], payload["id"]);
    assert_eq!(copy_payload["rev"], 1);
    assert_eq!(copy_payload["source"], "clipboard");
    assert_eq!(copy_payload["created"], "2030-02-03T04:05:06Z");
    assert_eq!(copy_payload["updated"], "2030-02-03T04:05:06Z");
    let new_id = copy_payload["id"].as_str().unwrap();
    assert_eq!(copy_payload["render"]["media"]["png"], format!("ppt/media/eqe_{new_id}.png"));
    assert_eq!(copy_payload["render"]["media"]["svg"], format!("ppt/media/eqe_{new_id}.svg"));
    assert_eq!(copy_payload["hashes"]["semantic"], payload["hashes"]["semantic"]);
    assert!(validate_payload(&copy_payload, true, None).ok());
}

#[test]
fn semantic_projection_drops_presentation_only_attributes() {
    let ast = json!({
        "version": 1, "type": "math", "style": "display",
        "metadata": {"title": "ignored", "generated": "now"},
        "children": [
            {"type": "char", "value": "x", "role": "variable",
             "color": "#ff0000", "style": "double-struck"},
            {"type": "box", "props": {"shape": "rounded", "fill": "#ffeeaa",
                                      "stroke": "#000000", "padding": "2px"},
             "slots": [[{"type": "char", "value": "y", "role": "variable",
                         "props": {"alignMark": true}}]]},
        ],
    });
    let projected = semantic_projection(&ast);
    assert!(projected.get("metadata").is_none());
    let first = &projected["children"][0];
    assert!(first.get("color").is_none());
    assert_eq!(first["style"], "double-struck");
    let box_node = &projected["children"][1];
    assert_eq!(box_node["props"], json!({"shape": "rounded"}));
    assert!(projected["children"][1]["slots"][0][0].get("props").is_none());
}

#[test]
fn semantic_projection_keeps_partition_line_styles() {
    let ast = partition_matrix_ast();
    let projected = semantic_projection(&ast);
    let matrix = &projected["children"][0];
    assert_eq!(matrix["props"]["colLines"], json!([{"after": 0, "style": "dash"}]));
    assert_eq!(matrix["props"]["rowLines"], json!([{"after": 0, "style": "solid"}]));
    let mut changed = ast.clone();
    changed["children"][0]["props"]["colLines"][0]["style"] = json!("dot");
    assert_ne!(semantic_hash(&ast).unwrap(), semantic_hash(&changed).unwrap());
}

#[test]
fn format_projection_tracks_colour_and_font_size() {
    let ast = quadratic_ast("display");
    let base = format_projection(&ast, Some(&json!({})),
                                 Some(&json!({"font_size_pt": 12.0, "color": "#000000", "dpi": 600})));
    assert_eq!(base["nodes"], json!([]));
    let mut coloured = ast.clone();
    coloured["children"][0]["color"] = json!("#0000ff");
    let after = format_projection(&coloured, Some(&json!({})),
                                  Some(&json!({"font_size_pt": 12.0})));
    assert_eq!(after["nodes"].as_array().unwrap().len(), 1);
    assert_eq!(after["nodes"][0]["attrs"]["color"], "#0000ff");
    let resized = format_projection(&ast, Some(&json!({})),
                                    Some(&json!({"font_size_pt": 18.0})));
    assert_ne!(base, resized);
}

#[test]
fn timestamps() {
    assert!(parse_timestamp("2026-01-02T03:04:05Z").is_some());
    assert!(parse_timestamp("2026-01-02 03:04:05").is_none());
    assert!(parse_timestamp("yesterday").is_none());
    assert!(parse_timestamp("2026-01-02T03:04:05+02:00").is_some());
    assert!(parse_timestamp("2026-13-02T03:04:05Z").is_none());
    let now = utcnow();
    assert!(now.ends_with('Z'), "{now}");
    assert!(parse_timestamp(&now).is_some(), "{now}");
    let mut payload = make_object().to_payload();
    payload["updated"] = json!("2000-01-01T00:00:00Z");
    payload["hashes"]["payload"] = json!(payload_hash(&payload).unwrap());
    let rep = validate_payload(&payload, true, None);
    assert!(rep.codes().contains(&"payload.updated_before_created"));
}

#[test]
fn bad_identity_fields_are_reported() {
    let base = make_object().to_payload();
    for (field, value, code) in [
        ("id", json!("eq_bad"), "payload.id"),
        ("rev", json!(0), "payload.rev"),
        ("kind", json!("floating"), "payload.kind"),
        ("source", json!("magic"), "payload.source"),
        ("format", json!("other"), "payload.format"),
        ("version", json!(2), "payload.version"),
    ] {
        let mut bad = base.clone();
        bad[field] = value;
        bad["hashes"]["payload"] = json!(payload_hash(&bad).unwrap());
        let rep = validate_payload(&bad, true, None);
        assert!(rep.codes().contains(&code), "{field}: {:?}", rep.to_json());
    }
}

#[test]
fn missing_render_is_strict_error_but_a_warning_otherwise() {
    let mut payload = make_object().to_payload();
    payload.as_object_mut().unwrap().remove("render");
    payload["hashes"]["format"] = json!(format_hash(&payload["ast"], payload.get("style"), None).unwrap());
    payload["hashes"]["payload"] = json!(payload_hash(&payload).unwrap());
    assert!(validate_payload(&payload, true, None).codes().contains(&"render.missing"));
    let lenient = validate_payload(&payload, false, None);
    assert!(lenient.warning_codes().contains(&"render.missing"));
}

#[test]
fn kind_style_mismatch_is_a_warning() {
    let obj = make_object_with(None, "inline", None, 1, None, None, None);
    let mut payload = obj.to_payload();
    payload["kind"] = json!("display");
    payload["hashes"]["payload"] = json!(payload_hash(&payload).unwrap());
    let rep = validate_payload(&payload, true, None);
    assert!(rep.ok(), "{:?}", rep.to_json());
    assert!(rep.warning_codes().contains(&"payload.kind_style_mismatch"));
}

#[test]
fn bad_numbering_is_reported() {
    let obj = make_object_with(None, "display", None, 1, None,
        Some(json!({"enabled": true, "template": "{n} {n}",
                    "seq_name": "1bad", "bookmark": "bad"})), None);
    let payload = obj.to_payload();
    let rep = validate_payload(&payload, true, None);
    for code in ["numbering.template_repeat", "numbering.seq_name", "numbering.bookmark"] {
        assert!(rep.codes().contains(&code), "{code}: {:?}", rep.to_json());
    }
}

#[test]
fn media_part_names_are_validated() {
    let obj = make_object_with(None, "inline", Some("eq_0123456789AB"), 1, None, None, None);
    let mut payload = obj.to_payload();
    payload["render"]["media"] = json!({"png": "word/media/eqe_eq_0123456789AB.png"});
    payload["hashes"]["format"] = json!(format_hash(&payload["ast"], payload.get("style"),
                                                     payload.get("render")).unwrap());
    payload["hashes"]["payload"] = json!(payload_hash(&payload).unwrap());
    assert!(validate_payload(&payload, true, None).ok());
    payload["render"]["media"] = json!({"png": "word/media/other.png"});
    payload["hashes"]["format"] = json!(format_hash(&payload["ast"], payload.get("style"),
                                                     payload.get("render")).unwrap());
    payload["hashes"]["payload"] = json!(payload_hash(&payload).unwrap());
    assert!(validate_payload(&payload, true, None).codes().contains(&"render.media_part_name"));
}

#[test]
fn oversized_payload_is_rejected() {
    let mut payload = make_object().to_payload();
    payload["extra"] = json!({"blob": "x".repeat(C::MAX_PAYLOAD_BYTES + 10)});
    payload["hashes"]["payload"] = json!(payload_hash(&payload).unwrap());
    assert!(validate_payload(&payload, true, None).codes().contains(&"payload.too_large"));
}

#[test]
fn payload_must_be_an_object() {
    let rep = validate_payload(&json!([1, 2]), true, None);
    assert!(rep.codes().contains(&"payload.not_object"));
}

#[test]
fn validation_context_warnings() {
    let obj = make_object_with(None, "inline", Some("eq_0123456789AB"), 1, None, None, None);
    let mut payload = obj.to_payload();
    payload["render"]["media"] = json!({"png": "ppt/media/eqe_eq_0123456789AB.png"});
    payload["hashes"]["format"] = json!(format_hash(&payload["ast"], payload.get("style"),
                                                     payload.get("render")).unwrap());
    payload["hashes"]["payload"] = json!(payload_hash(&payload).unwrap());
    let ctx = ValidationContext {
        host: Some("word".to_string()),
        carrier_part: Some("word/media/eqe_eq_0123456789AB.png".to_string()),
        media_parts: Some(vec!["word/media/other.png".to_string()]),
    };
    let rep = validate_payload(&payload, true, Some(&ctx));
    assert!(rep.warning_codes().contains(&"render.media_part_missing"));
    assert!(rep.warning_codes().contains(&"render.media_undeclared"));
    assert!(rep.warning_codes().contains(&"render.media_host_stale"));
}

#[test]
fn summary_reports_counts() {
    let obj = make_object();
    let summary = obj.summary();
    assert_eq!(summary["id"], obj.id);
    assert_eq!(summary["rev"], 1);
    assert_eq!(summary["nodes"], 18);
    assert!(summary["depth"].as_u64().unwrap() >= 3);
    assert!(summary["payload_hash"].is_string());
}

#[test]
fn build_rejects_invalid_ast() {
    let bad = json!({"version": 1, "type": "row", "style": "display", "children": []});
    let err = EquationObject::build(bad, Default::default()).unwrap_err();
    assert!(err.contains("ast.root_type"), "{err}");
}
