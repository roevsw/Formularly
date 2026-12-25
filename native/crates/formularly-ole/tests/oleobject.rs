mod common;

use std::collections::BTreeMap;

use serde_json::{json, Value};

use formularly_ole::cfb::{self, Entry, Storage};
use formularly_ole::embed;
use formularly_ole::oleobject as oo;
use formularly_ole::oleobject::{BuildOptions, FormularlyObject};

use common::{handcrafted_cfb, sample_record, sample_record_default, tiny_png, tiny_png_default};

fn build_with(record: &Value, preview: Option<Vec<u8>>, render: Option<Value>) -> Vec<u8> {
    let options = BuildOptions {
        preview,
        render,
        ..Default::default()
    };
    oo::build_equation_object(record, &options).expect("object builds")
}

fn build_default() -> Vec<u8> {
    build_with(&sample_record_default(), Some(tiny_png_default()),
               Some(json!({"width_pt": 96.3, "height_pt": 34.6, "baseline_pt": 12.0})))
}

#[test]
fn build_and_parse_roundtrip() {
    let record = sample_record_default();
    let preview = tiny_png_default();
    let render = json!({"width_pt": 96.3, "height_pt": 34.6, "baseline_pt": 12.0});
    let blob = build_with(&record, Some(preview.clone()), Some(render));
    let obj = oo::parse_equation_object(&blob, true).unwrap();
    assert_eq!(obj.id(), record["id"].as_str().unwrap());
    assert_eq!(obj.rev(), 3);
    assert_eq!(obj.kind(), "inline");
    assert_eq!(obj.record_dict(), record);
    assert_eq!(obj.preview.as_deref(), Some(preview.as_slice()));
    assert_eq!(obj.preview_kind(), "png");
    assert_eq!(obj.payload["format"], oo::FORMAT);
    assert_eq!(obj.payload["version"], oo::FORMAT_VERSION);
    assert_eq!(obj.payload["render"]["width_pt"].as_f64(), Some(96.3));
    assert_eq!(obj.payload["render"]["baseline_pt"].as_f64(), Some(12.0));
    assert_eq!(obj.payload["render"]["preview_sha256"], json!(formularly_ole::oleobject::canonical_bytes(&json!({})).map(|_| formularly_core::sha256_hex(&preview)).unwrap()));
    assert_eq!(obj.payload["render"]["preview_bytes"], json!(preview.len()));
    assert_eq!(obj.progid(), oo::PROGID);
    assert_eq!(obj.clsid(), oo::CLSID);
}

#[test]
fn stream_layout_is_exact() {
    let blob = build_default();
    let container = cfb::read_cfb(&blob).unwrap();
    assert_eq!(container.list_streams(), vec![
        "\x01CompObj", "\x01Ole", "\x03ObjInfo",
        "Formularly Equation", "Formularly Preview"]);
    assert_eq!(cfb::clsid_to_str(&container.root_clsid), oo::CLSID);
    let report = container.validate(true);
    assert!(report.errors.is_empty(), "{:?}", report.errors);
    assert!(report.warnings.is_empty(), "{:?}", report.warnings);
    let ole_bytes = container.read_stream("\x01Ole").unwrap();
    assert_eq!(ole_bytes, hex("0100000208000000000000000000000000000000"));
    let objinfo = container.read_stream("\x03ObjInfo").unwrap();
    assert_eq!(objinfo, hex("000003000400"));
    let compobj = container.read_stream("\x01CompObj").unwrap();
    let info = oo::decode_compobj(&compobj).unwrap();
    assert_eq!(info.version, 1);
    assert_eq!(info.byte_order, 0xFFFE);
    assert_eq!(info.os_version, oo::COMPOBJ_OS_VERSION);
    assert_eq!(info.progid, oo::PROGID);
    assert_eq!(info.user_type, oo::USER_TYPE);
    assert_eq!(info.clipboard_format, oo::CLIPBOARD_FORMAT);
    assert_eq!(info.clsid_str, oo::CLSID);
    assert!(info.is_formularly());
    let marker_at = 28 + (4 + oo::USER_TYPE.len() + 1)
        + (4 + oo::CLIPBOARD_FORMAT.len() + 1)
        + (4 + oo::PROGID.len() + 1);
    let marker = u32::from_le_bytes([
        compobj[marker_at], compobj[marker_at + 1], compobj[marker_at + 2], compobj[marker_at + 3]]);
    assert_eq!(marker, oo::COMPOBJ_UNICODE_MARKER);
    assert_eq!(compobj.len(), marker_at + 16);
}

fn hex(text: &str) -> Vec<u8> {
    let bytes = text.as_bytes();
    (0..bytes.len() / 2)
        .map(|i| u8::from_str_radix(std::str::from_utf8(&bytes[i * 2..i * 2 + 2]).unwrap(), 16).unwrap())
        .collect()
}

#[test]
fn payload_stream_is_canonical_json() {
    let blob = build_default();
    let container = cfb::read_cfb(&blob).unwrap();
    let raw = container.read_stream(oo::EQUATION_STREAM).unwrap();
    let payload: Value = serde_json::from_slice(&raw).unwrap();
    assert_eq!(raw, oo::canonical_bytes(&payload).unwrap());
    let text = String::from_utf8(raw).unwrap();
    assert!(!text.contains('\n'));
    assert!(!text.contains(": "));
    assert!(!text.contains(", "));
}

#[test]
fn lossless_unicode_and_nested_ast() {
    let mut record = sample_record_default();
    record["ast"] = json!({
        "version": 1, "type": "math", "style": "display",
        "children": [
            {"type": "char", "value": "α", "role": "variable"},
            {"type": "char", "value": "→", "role": "relation"},
            {"type": "template", "template": "root",
             "slots": [[{"type": "char", "value": "β"}], [{"type": "char", "value": "3"}]]},
            {"type": "chem-structure", "props": {"smiles": "C[C@H](N)C(=O)O"}},
            {"type": "space", "width": "custom", "em": 0.16666666666666666}
        ],
        "metadata": {"title": "Ünïcödé — 数学", "flags": [true, false, null]}
    });
    record["latex"] = json!("α → \\sqrt[3]{β}");
    let blob = build_with(&record, Some(tiny_png_default()),
                          Some(json!({"width_pt": 96.3, "height_pt": 34.6, "baseline_pt": 12.0})));
    let obj = oo::parse_equation_object(&blob, true).unwrap();
    assert_eq!(obj.payload["ast"], record["ast"]);
    let raw = cfb::read_cfb(&blob).unwrap().read_stream(oo::EQUATION_STREAM).unwrap();
    assert!(find(&raw, "α".as_bytes()).is_some());
    assert!(find(&raw, b"\\u03b1").is_none());
}

fn find(haystack: &[u8], needle: &[u8]) -> Option<usize> {
    haystack.windows(needle.len()).position(|w| w == needle)
}

#[test]
fn build_is_deterministic() {
    let record = sample_record_default();
    let preview = tiny_png_default();
    let render = json!({"width_pt": 50.0, "height_pt": 20.0, "baseline_pt": 5.0});
    assert_eq!(build_with(&record, Some(preview.clone()), Some(render.clone())),
               build_with(&record, Some(preview), Some(render)));
}

#[test]
fn preview_kinds_are_sniffed() {
    let cases: Vec<(&str, Vec<u8>)> = vec![
        ("png", tiny_png_default()),
        ("svg", b"<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"10\" height=\"5\"></svg>".to_vec()),
        ("wmf", [vec![0xD7, 0xCD, 0xC6, 0x9A], vec![0u8; 40]].concat()),
        ("emf", [vec![1, 0, 0, 0], vec![0u8; 36], b" EMF".to_vec(), vec![0u8; 20]].concat()),
    ];
    for (kind, data) in cases {
        let blob = build_with(&sample_record_default(), Some(data.clone()),
                              Some(json!({"width_pt": 10.0, "height_pt": 5.0, "baseline_pt": 1.0})));
        let obj = oo::parse_equation_object(&blob, true).unwrap();
        assert_eq!(obj.preview_kind(), kind, "{kind}");
        assert_eq!(obj.preview.as_deref(), Some(data.as_slice()), "{kind}");
    }
}

#[test]
fn explicit_preview_kind_without_render() {
    let options = BuildOptions {
        preview: Some(b"raw-bytes".to_vec()),
        preview_kind: Some("svg".to_string()),
        ..Default::default()
    };
    let blob = oo::build_equation_object(&sample_record_default(), &options).unwrap();
    let obj = oo::parse_equation_object(&blob, true).unwrap();
    assert_eq!(obj.preview_kind(), "svg");
    assert_eq!(obj.payload["render"]["preview"], "svg");
}

#[test]
fn no_preview_omits_the_stream_and_render_block() {
    let blob = build_with(&sample_record_default(), None, None);
    let container = cfb::read_cfb(&blob).unwrap();
    assert!(!container.list_streams().iter().any(|n| n == oo::PREVIEW_STREAM));
    let obj = oo::parse_equation_object(&blob, true).unwrap();
    assert!(obj.preview.is_none());
    assert_eq!(obj.preview_kind(), "");
    assert!(obj.payload.get("render").is_none());
}

#[test]
fn preview_hash_mismatch_is_detected() {
    let blob = build_default();
    let container = cfb::read_cfb(&blob).unwrap();
    let mut tree = container.as_tree();
    let tampered_preview = [b"\x89PNG\r\n\x1a\n".as_slice(), b"tampered"].concat();
    tree.children.insert(oo::PREVIEW_STREAM.to_string(), Entry::Stream(tampered_preview.clone()));
    let tampered = cfb::write_cfb(&tree, 3, None).unwrap();
    assert!(oo::parse_equation_object(&tampered, true).is_err());
    let obj = oo::parse_equation_object(&tampered, false).unwrap();
    assert_eq!(obj.preview.as_deref(), Some(tampered_preview.as_slice()));
}

#[test]
fn large_preview_uses_regular_sectors() {
    let mut preview = b"\x89PNG\r\n\x1a\n".to_vec();
    preview.extend((0..120000usize).map(|i| ((i * 13) & 0xFF) as u8));
    let blob = build_with(&sample_record_default(), Some(preview.clone()),
                          Some(json!({"width_pt": 400.0, "height_pt": 100.0, "baseline_pt": 20.0})));
    let container = cfb::read_cfb(&blob).unwrap();
    assert_eq!(container.stream_location(oo::PREVIEW_STREAM).unwrap(), "regular");
    let obj = oo::parse_equation_object(&blob, true).unwrap();
    assert_eq!(obj.preview.as_deref(), Some(preview.as_slice()));
}

#[test]
fn compobj_custom_values() {
    let raw = oo::encode_compobj("Formularly.Equation.Test",
                                 "{11111111-2222-3333-4444-555555555555}",
                                 "Formularly Test Equation", "Formularly Test Data",
                                 oo::COMPOBJ_OS_VERSION).unwrap();
    let info = oo::decode_compobj(&raw).unwrap();
    assert_eq!(info.progid, "Formularly.Equation.Test");
    assert_eq!(info.clsid_str, "{11111111-2222-3333-4444-555555555555}");
    assert_eq!(info.user_type, "Formularly Test Equation");
    assert_eq!(info.clipboard_format, "Formularly Test Data");
}

#[test]
fn compobj_rejects_bad_header() {
    let good = oo::encode_compobj_default().unwrap();
    assert!(oo::decode_compobj(&good[..20]).is_err());
    let mut bad = good.clone();
    bad[2..4].copy_from_slice(&0x1234u16.to_le_bytes());
    assert!(oo::decode_compobj(&bad).is_err());
    let mut bad = good.clone();
    bad[0..2].copy_from_slice(&2u16.to_le_bytes());
    assert!(oo::decode_compobj(&bad).is_err());
}

#[test]
fn compobj_with_unicode_strings() {
    let mut raw = oo::encode_compobj_default().unwrap();
    raw.truncate(raw.len() - 12);
    raw.extend_from_slice(&0u32.to_le_bytes()); // empty UnicodeUserType
    let mut clip: Vec<u8> = Vec::new();
    for unit in "Formularly Ünïcödé".encode_utf16() {
        clip.extend_from_slice(&unit.to_le_bytes());
    }
    clip.extend_from_slice(&[0, 0]);
    raw.extend_from_slice(&(clip.len() as u32).to_le_bytes());
    raw.extend_from_slice(&clip);
    raw.extend_from_slice(&0u32.to_le_bytes());
    let info = oo::decode_compobj(&raw).unwrap();
    assert_eq!(info.clipboard_format, "Formularly Ünïcödé");
    assert_eq!(info.user_type, oo::USER_TYPE);
}

#[test]
fn ole_stream_encode_decode() {
    let embedded = oo::decode_ole(&oo::encode_ole(true, None)).unwrap();
    assert!(embedded.embedded());
    assert!(!embedded.linked());
    assert_eq!(embedded.flags, oo::OLE_FLAGS_EMBEDDED);
    let linked = oo::decode_ole(&oo::encode_ole(false, None)).unwrap();
    assert!(linked.linked());
    assert!(!linked.embedded());
    assert!(oo::decode_ole(&[0u8; 4]).is_err());
    let mut bad = oo::encode_ole(true, None);
    bad[0..4].copy_from_slice(&0x01000000u32.to_le_bytes());
    assert!(oo::decode_ole(&bad).is_err());
}

#[test]
fn objinfo_stream_encode_decode() {
    let info = oo::decode_objinfo(&oo::encode_objinfo_default()).unwrap();
    assert_eq!((info.persist1, info.cf, info.persist2),
               (0, oo::ODT_CF_METAFILE, oo::ODT_QUERIED_EMF));
    let bitmap = oo::decode_objinfo(&oo::encode_objinfo(oo::ODT_CF_BITMAP, 0, oo::ODT_QUERIED_EMF)).unwrap();
    assert_eq!(bitmap.cf, oo::ODT_CF_BITMAP);
    assert!(oo::decode_objinfo(&[0u8; 2]).is_err());
}

#[test]
fn build_custom_progid_and_clsid() {
    let options = BuildOptions {
        preview: Some(tiny_png_default()),
        progid: "Formularly.Equation.Next".to_string(),
        clsid: "{11111111-2222-3333-4444-555555555555}".to_string(),
        ..Default::default()
    };
    let blob = oo::build_equation_object(&sample_record_default(), &options).unwrap();
    let obj = oo::parse_equation_object(&blob, true).unwrap();
    assert_eq!(obj.progid(), "Formularly.Equation.Next");
    assert_eq!(obj.clsid(), "{11111111-2222-3333-4444-555555555555}");
}

#[test]
fn build_rejects_bad_records() {
    let mut cases: Vec<(Value, Option<Value>)> = Vec::new();
    let mut record = sample_record_default();
    record.as_object_mut().unwrap().remove("id");
    cases.push((record, None));
    let mut record = sample_record_default();
    record["rev"] = json!(0);
    cases.push((record, None));
    let mut record = sample_record_default();
    record["rev"] = json!("3");
    cases.push((record, None));
    let mut record = sample_record_default();
    record["kind"] = json!("block");
    cases.push((record, None));
    let mut record = sample_record_default();
    record["ast"] = json!(["not", "an", "object"]);
    cases.push((record, None));
    cases.push((sample_record_default(),
                Some(json!({"render": {"width_pt": -1.0, "height_pt": 4.0}}))));
    cases.push((sample_record_default(),
                Some(json!({"render": {"width_pt": 4.0, "height_pt": 4.0, "baseline_pt": 5.0}}))));
    for (record, extra) in cases {
        let mut options = BuildOptions { preview: Some(tiny_png_default()), ..Default::default() };
        if let Some(extra) = extra {
            options.render = extra.get("render").cloned();
        }
        assert!(oo::build_equation_object(&record, &options).is_err());
    }
    let options = BuildOptions { preview: Some(tiny_png_default()), ..Default::default() };
    assert!(oo::build_equation_object(&json!(["not", "a", "record"]), &options).is_err());
    let bad_clsid = BuildOptions {
        preview: Some(tiny_png_default()),
        clsid: "{not-a-guid}".to_string(),
        ..Default::default()
    };
    assert!(oo::build_equation_object(&sample_record_default(), &bad_clsid).is_err());
}

#[test]
fn validate_payload_reports_all_fields() {
    let payload = json!({"format": "wrong", "format_version": 2, "id": "", "rev": -1,
                         "kind": "x", "ast": [], "render": {"width_pt": "wide"}});
    let errors = oo::validate_payload(&payload);
    let joined = errors.join("\n");
    for needle in ["format", "version", "id", "rev", "kind", "ast", "width_pt"] {
        assert!(joined.contains(needle), "{needle}: {joined}");
    }
    let normalised = oo::normalise_payload(&sample_record_default(), None,
                                           Some(&tiny_png_default()), None).unwrap();
    assert!(oo::validate_payload(&normalised).is_empty(), "{:?}", oo::validate_payload(&normalised));
}

#[test]
fn parse_rejects_foreign_inputs() {
    assert!(oo::parse_equation_object(b"not a compound file", true).is_err());
    assert!(oo::parse_equation_object(&handcrafted_cfb(), true).is_err());

    fn cf_with(streams: &[(&str, Vec<u8>)]) -> Vec<u8> {
        let mut root = Storage::root();
        for (name, data) in streams {
            root.add_stream(name, data);
        }
        cfb::write_cfb(&root, 3, None).unwrap()
    }
    assert!(oo::parse_equation_object(
        &cf_with(&[(oo::EQUATION_STREAM, b"{not json".to_vec())]), true).is_err());
    assert!(oo::parse_equation_object(
        &cf_with(&[(oo::EQUATION_STREAM, vec![0xFF, 0xFE])]), true).is_err());
    let mut bad_payload = oo::normalise_payload(&sample_record_default(), None, None, None).unwrap();
    bad_payload["rev"] = json!(0);
    assert!(oo::parse_equation_object(
        &cf_with(&[(oo::EQUATION_STREAM, oo::canonical_bytes(&bad_payload).unwrap())]), true).is_err());
    let compobj = oo::encode_compobj("Equation.DSMT4", oo::CLSID, oo::USER_TYPE,
                                     oo::CLIPBOARD_FORMAT, oo::COMPOBJ_OS_VERSION).unwrap();
    assert!(oo::parse_equation_object(
        &cf_with(&[(oo::COMPOBJ_STREAM, compobj),
                   (oo::EQUATION_STREAM, oo::canonical_bytes(&bad_payload).unwrap())]), true).is_err());
}

#[test]
fn is_formularly_object_and_probe() {
    let blob = build_default();
    assert!(oo::is_formularly_object(&blob));
    assert!(!oo::is_formularly_object(&handcrafted_cfb()));
    assert!(!oo::is_formularly_object(b"plain bytes"));
    assert!(!oo::is_formularly_object(b""));
    let info = oo::probe_equation_object(&blob).unwrap();
    assert_eq!(info["id"], sample_record_default()["id"]);
    assert_eq!(info["rev"], 3);
    assert_eq!(info["kind"], "inline");
    assert_eq!(info["progid"], oo::PROGID);
    assert_eq!(info["clsid"], oo::CLSID);
    assert_eq!(info["preview_kind"], "png");
    assert_eq!(info["width_pt"].as_f64(), Some(96.3));
    assert_eq!(info["baseline_pt"].as_f64(), Some(12.0));
    assert_eq!(info["has_ast"], true);
    assert!(info["streams"].as_array().unwrap().iter().any(|v| v == oo::EQUATION_STREAM));
    assert!(oo::probe_equation_object(&handcrafted_cfb()).is_err());
}

#[test]
fn canonical_json_rejects_nul() {
    assert!(oo::canonical_json(&json!({"value": "a\u{0}b"})).is_err());
    assert!(oo::canonical_json(&json!({"b": 1, "a": [true, null, "x"]})).is_ok());
}

#[test]
fn extra_streams_are_preserved() {
    let blob = build_default();
    let mut tree = cfb::read_cfb(&blob).unwrap().as_tree();
    tree.children.insert("Formularly Tags".to_string(),
                         Entry::Stream(b"{\"tags\":[\"chapter1\"]}".to_vec()));
    let wrapped = cfb::write_cfb(&tree, 3, None).unwrap();
    let obj = oo::parse_equation_object(&wrapped, true).unwrap();
    assert_eq!(obj.extra_streams.get("Formularly Tags").map(|v| v.as_slice()),
               Some(b"{\"tags\":[\"chapter1\"]}".as_slice()));
    let again = oo::parse_equation_object(&obj.to_bytes(3).unwrap(), true).unwrap();
    assert_eq!(again.extra_streams, obj.extra_streams);
    assert_eq!(again.payload, obj.payload);
    assert_eq!(again.preview, obj.preview);
}

#[test]
fn to_bytes_matches_build() {
    let blob = build_default();
    let obj = oo::parse_equation_object(&blob, true).unwrap();
    assert_eq!(obj.to_bytes(3).unwrap(), blob);
}

#[test]
fn revision_update_workflow() {
    let blob = build_default();
    let obj = oo::parse_equation_object(&blob, true).unwrap();
    let mut record = obj.record_dict();
    record["rev"] = json!(4);
    record["updated"] = json!("2026-02-03T04:05:06Z");
    let new_preview = tiny_png(16, 8, (200, 30, 30));
    let mut render = obj.render();
    render.insert("width_pt".into(), json!(120.0));
    render.insert("height_pt".into(), json!(40.0));
    render.insert("baseline_pt".into(), json!(10.0));
    let updated = build_with(&record, Some(new_preview.clone()), Some(Value::Object(render)));
    let parsed = oo::parse_equation_object(&updated, true).unwrap();
    assert_eq!(parsed.id(), obj.id());
    assert_eq!(parsed.rev(), 4);
    assert_eq!(parsed.preview.as_deref(), Some(new_preview.as_slice()));
    assert_eq!(parsed.payload["render"]["preview_bytes"], json!(new_preview.len()));
    assert_ne!(updated, blob);
}

#[test]
fn preview_kind_sniffing_rules() {
    assert_eq!(oo::sniff_preview_kind(Some(&tiny_png_default())), "png");
    assert_eq!(oo::sniff_preview_kind(Some(b"<svg></svg>")), "svg");
    assert_eq!(oo::sniff_preview_kind(Some(b"<?xml version='1.0'?><svg/>")), "svg");
    assert_eq!(oo::sniff_preview_kind(Some(b"")), "");
    assert_eq!(oo::sniff_preview_kind(None), "");
    assert_eq!(oo::sniff_preview_kind(Some(b"plain")), "bin");
}

fn picture_style_record() -> Value {
    let mut record = sample_record_default();
    record["schema"] = json!("formularly.equation.picture/1");
    record["version"] = json!(1);
    record["metadata"] = json!({"title": "Quadratic formula", "alt": "x equals minus b"});
    record["ast_sha256"] = json!("e".repeat(64));
    record["sha256"] = json!("f".repeat(64));
    record["render"] = json!({
        "engine": "formularly-eqrender",
        "width_pt": 96.0, "height_pt": 35.0, "depth_pt": 12.0,
        "baseline_from_top_pt": 23.0, "baseline_record_16ths": 192,
        "position_halfpoints": -24,
        "width_em": 8.0, "height_em": 2.9167, "depth_em": 1.0,
        "font_size_pt": 12.0, "dpi": 600,
        "px_width": 800, "px_height": 292,
        "width_twips": 1920, "height_twips": 700,
        "width_emu": 1219200, "height_emu": 444500
    });
    record
}

#[test]
fn picture_style_payload_roundtrip() {
    let record = picture_style_record();
    let preview = tiny_png_default();
    let blob = build_with(&record, Some(preview.clone()), None);
    let obj = oo::parse_equation_object(&blob, true).unwrap();
    assert_eq!(obj.payload["schema"], "formularly.equation.picture/1");
    assert_eq!(obj.width_pt(), Some(96.0));
    assert_eq!(obj.height_pt(), Some(35.0));
    assert_eq!(obj.baseline_pt(), Some(12.0));
    assert_eq!(obj.render()["position_halfpoints"], -24);
    let info = oo::probe_equation_object(&blob).unwrap();
    assert_eq!(info["baseline_pt"].as_f64(), Some(12.0));
    assert_eq!(info["width_pt"].as_f64(), Some(96.0));
    let original_render = record["render"].as_object().unwrap();
    let parsed_render = obj.render();
    for (key, value) in original_render {
        let parsed = &parsed_render[key];
        if let (Some(a), Some(b)) = (value.as_f64(), parsed.as_f64()) {
            assert!((a - b).abs() < 1e-9, "{key}: {a} vs {b}");
        } else {
            assert_eq!(parsed, value, "{key}");
        }
    }
    assert_eq!(parsed_render["preview"], "png");
    assert_eq!(parsed_render["preview_sha256"],
               json!(formularly_core::sha256_hex(&preview)));
}

#[test]
fn baseline_derived_from_top_measurement() {
    let render = json!({"width_pt": 50.0, "height_pt": 20.0, "baseline_from_top_pt": 15.0});
    assert_eq!(oo::render_baseline_pt(&render), Some(5.0));
    assert_eq!(oo::render_baseline_pt(&json!({"width_pt": 1.0})), None);
    assert_eq!(oo::render_baseline_pt(&json!({"baseline_pt": 3.0, "depth_pt": 3.0})), Some(3.0));
    assert_eq!(oo::render_baseline_pt(&json!({"position_halfpoints": -24})), Some(12.0));
}

#[test]
fn conflicting_baseline_fields_are_rejected() {
    let mut record = picture_style_record();
    record["render"]["baseline_pt"] = json!(10.0);
    assert!(oo::build_equation_object(&record, &BuildOptions {
        preview: Some(tiny_png_default()), ..Default::default()
    }).is_err());
}

#[test]
fn anchor_position_from_picture_payload() {
    let record = picture_style_record();
    let blob = build_with(&record, Some(tiny_png_default()), None);
    let obj = oo::parse_equation_object(&blob, true).unwrap();
    assert_eq!(embed::baseline_position_half_points(obj.baseline_pt().unwrap()), -24);
    assert_eq!(embed::pt_to_twips(obj.width_pt().unwrap()), 1920);
    assert_eq!(embed::pt_to_twips(obj.height_pt().unwrap()), 700);
}

#[test]
fn canonical_core_payload_embeds_and_parses() {
    use formularly_core::{derive_render, BuildOptions as CoreBuildOptions, EquationObject, RenderOptions};
    let ast = json!({"version": 1, "type": "math", "style": "display",
                     "children": [{"type": "char", "value": "x", "role": "variable"}]});
    let render = derive_render(48.0, 18.0, 6.0, &RenderOptions::default());
    let obj = EquationObject::build(ast, CoreBuildOptions {
        id: Some("eq_0123456789AB".to_string()),
        kind: Some("display".to_string()),
        render: Some(render),
        ..Default::default()
    }).unwrap();
    let payload = obj.to_payload();
    let preview = tiny_png_default();
    let blob = oo::build_object_from_payload(&payload, Some(&preview), 3, &BTreeMap::new(),
                                             oo::ODT_CF_METAFILE).unwrap();
    let parsed = oo::parse_equation_object(&blob, true).unwrap();
    assert_eq!(parsed.id(), "eq_0123456789AB");
    assert_eq!(parsed.rev(), 1);
    assert_eq!(parsed.kind(), "display");
    assert_eq!(parsed.payload, payload);
    assert_eq!(parsed.preview.as_deref(), Some(preview.as_slice()));
    assert_eq!(parsed.progid(), oo::PROGID);
    assert_eq!(parsed.clsid(), oo::CLSID);
    assert!(oo::is_formularly_object(&blob));
    assert!(oo::probe_equation_object(&blob).is_ok());
}

#[test]
fn formularly_object_helpers_agree() {
    let blob = build_default();
    let obj: FormularlyObject = oo::parse_equation_object(&blob, true).unwrap();
    assert_eq!(obj.ast(), obj.payload.get("ast"));
    assert_eq!(obj.latex(), Some("x = \\frac{-b}{2a}"));
    assert!(obj.ole.is_some());
    assert!(obj.objinfo.is_some());
    assert!(obj.compobj.is_some());
    assert_eq!(obj.stream_names.len(), 5);
}

#[test]
fn version4_container_roundtrip() {
    let options = BuildOptions {
        preview: Some(tiny_png_default()),
        render: Some(json!({"width_pt": 40.0, "height_pt": 15.0, "baseline_pt": 4.0})),
        version: 4,
        ..Default::default()
    };
    let blob = oo::build_equation_object(&sample_record_default(), &options).unwrap();
    let container = cfb::read_cfb(&blob).unwrap();
    assert_eq!(container.major_version, 4);
    assert_eq!(container.sector_size, 4096);
    let report = container.validate(true);
    assert!(report.errors.is_empty(), "{:?}", report.errors);
    let obj = oo::parse_equation_object(&blob, true).unwrap();
    assert_eq!(obj.id(), sample_record_default()["id"].as_str().unwrap());
    assert_eq!(obj.preview.as_deref(), Some(tiny_png_default().as_slice()));
    assert_eq!(obj.payload["render"]["width_pt"].as_f64(), Some(40.0));
}
