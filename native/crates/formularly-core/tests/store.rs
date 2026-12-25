mod common;

use serde_json::{json, Value};

use formularly_core::constants as C;
use formularly_core::store::{
    blob_has_progid, build_item_props_xml, build_store_xml, find_payload_blobs,
    parse_item_props_xml, parse_payload_bytes, parse_store_xml,
};
use formularly_core::{canonical_json, payload_hash, validate_payload, EquationObject};

use common::{make_object_with, partition_matrix_ast, quadratic_ast};

fn object_with_id(eq_id: &str, kind: &str) -> EquationObject {
    make_object_with(None, kind, Some(eq_id), 1, None, None, None)
}

#[test]
fn store_round_trip_and_ordering() {
    let one = object_with_id("eq_0123456789AB", "inline").to_payload();
    let two = object_with_id("eq_9ZZZZZZZZZZZ", "display").to_payload();
    let xml = build_store_xml(&[two.clone(), one.clone()],
                              Some(&json!({"numbering": {"template": "({n})"}})),
                              C::GENERATOR).unwrap();
    assert!(xml.contains("urn:formularly:equation:1"));
    assert!(xml.find("eq_0123456789AB").unwrap() < xml.find("eq_9ZZZZZZZZZZZ").unwrap());
    let store = parse_store_xml(&xml).unwrap();
    assert!(!store.legacy);
    assert_eq!(store.version, Some(1));
    assert_eq!(store.config, json!({"numbering": {"template": "({n})"}}));
    assert_eq!(store.equations.len(), 2);
    assert_eq!(store.equations[0], one);
    assert_eq!(store.equations[1], two);
    let errors: Vec<_> = store.issues.iter()
        .filter(|i| i.severity == formularly_core::Severity::Error).collect();
    assert!(errors.is_empty(), "{errors:?}");
}

#[test]
fn cdata_end_sequence_is_escaped() {
    let mut payload = object_with_id("eq_0123456789AB", "display").to_payload();
    payload["latex"] = json!("x ]]> y");
    let mut obj = EquationObject::from_payload(&payload).unwrap();
    obj.stamp().unwrap();
    let xml = build_store_xml(&[obj.to_payload()], None, C::GENERATOR).unwrap();
    assert!(xml.contains("]]]]><![CDATA[>"));
    let store = parse_store_xml(&xml).unwrap();
    assert_eq!(store.equations[0]["latex"], "x ]]> y");
}

#[test]
fn record_attribute_mismatch_is_reported() {
    let payload = object_with_id("eq_0123456789AB", "inline").to_payload();
    let xml = build_store_xml(&[payload.clone()], None, C::GENERATOR).unwrap();
    let broken = xml.replacen(&format!("rev=\"{}\"", payload["rev"]), "rev=\"99\"", 1);
    let store = parse_store_xml(&broken).unwrap();
    assert!(store.issues.iter().any(|i| i.code == "store.attribute_mismatch"));
}

#[test]
fn missing_payload_element_is_reported() {
    let xml = format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\
<feq:equations xmlns:feq=\"{}\" version=\"1\">\
<feq:equation id=\"eq_0123456789AB\" rev=\"1\"></feq:equation>\
</feq:equations>", C::FEO_NS);
    let store = parse_store_xml(&xml).unwrap();
    assert!(store.equations.is_empty());
    assert!(store.issues.iter().any(|i| i.code == "store.payload_missing"));
}

#[test]
fn wrong_root_is_rejected() {
    assert!(parse_store_xml("<foo xmlns=\"urn:other\"/>").is_err());
    assert!(parse_store_xml("<feq:equations").is_err());
}

#[test]
fn legacy_meq_store_is_upgraded() {
    let ast = quadratic_ast("display");
    let legacy = format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\
<meq:equations xmlns:meq=\"urn:openmath:eq:1\" version=\"1\" generator=\"eqbridge/0.1\">\
<meq:config><![CDATA[{{\"numbering\":{{\"template\":\"({{n}})\"}}}}]]></meq:config>\
<meq:equation id=\"eq_0123456789AB\" kind=\"display\" rev=\"3\" source=\"editor\" \
created=\"2026-01-01T00:00:00Z\" updated=\"2026-01-02T00:00:00Z\">\
<meq:hashes semantic=\"abc\" format=\"def\"/>\
<meq:ast><![CDATA[{}]]></meq:ast>\
<meq:latex>x = 1</meq:latex>\
<meq:style><![CDATA[{{}}]]></meq:style>\
<meq:numbering><![CDATA[{{\"enabled\":true}}]]></meq:numbering>\
</meq:equation>\
<meq:equation id=\"eq_9ZZZZZZZZZZZ\" kind=\"display\" rev=\"1\" source=\"editor\">\
<meq:latex>no ast</meq:latex>\
</meq:equation>\
</meq:equations>", canonical_json(&ast).unwrap());
    let store = parse_store_xml(&legacy).unwrap();
    assert!(store.legacy);
    assert_eq!(store.config, json!({"numbering": {"template": "({n})"}}));
    assert_eq!(store.equations.len(), 1);
    let payload = &store.equations[0];
    assert_eq!(payload["format"], C::PAYLOAD_FORMAT);
    assert_eq!(payload["id"], "eq_0123456789AB");
    assert_eq!(payload["rev"], 3);
    assert_eq!(payload["source"], "editor");
    assert_eq!(payload["numbering"], json!({"enabled": true}));
    assert_eq!(payload["latex"], "x = 1");
    assert_eq!(payload["hashes"]["payload"], json!(payload_hash(payload).unwrap()));
    let rep = validate_payload(payload, false, None);
    assert!(rep.ok(), "{:?}", rep.to_json());
    assert!(rep.warning_codes().contains(&"render.missing"));
    let codes: Vec<&str> = store.issues.iter().map(|i| i.code.as_str()).collect();
    assert!(codes.contains(&"store.legacy_record"));
    assert!(codes.contains(&"store.legacy_no_ast"));
}

#[test]
fn item_props_round_trip() {
    let xml = build_item_props_xml(Some("{AAAA1111-2222-3333-4444-555566667777}"), C::FEO_NS);
    let info = parse_item_props_xml(&xml).unwrap();
    assert_eq!(info.item_id.as_deref(), Some("{AAAA1111-2222-3333-4444-555566667777}"));
    assert_eq!(info.schemas, vec![C::FEO_NS.to_string()]);
    let generated = build_item_props_xml(None, C::FEO_NS);
    let info = parse_item_props_xml(&generated).unwrap();
    assert!(info.item_id.unwrap().starts_with('{'));
    assert_eq!(info.schemas, vec![C::FEO_NS.to_string()]);
}

#[test]
fn finds_payload_inside_opaque_bytes() {
    let payload = object_with_id("eq_0123456789AB", "inline").to_payload();
    let raw = canonical_json(&payload).unwrap().into_bytes();
    let mut blob = vec![0xD0, 0xCF, 0x11, 0xE0];
    blob.extend_from_slice(&[0u8; 32]);
    blob.extend_from_slice(&raw);
    blob.extend_from_slice(&[0u8; 16]);
    blob.extend_from_slice(&"Formularly.Equation".encode_utf16().flat_map(|u| u.to_le_bytes()).collect::<Vec<u8>>());
    let found = find_payload_blobs(&blob, 254);
    assert_eq!(found.len(), 1);
    assert_eq!(found[0], payload);
}

#[test]
fn finds_multiple_payloads_and_ignores_other_json() {
    let one = object_with_id("eq_0123456789AB", "inline").to_payload();
    let two = object_with_id("eq_9ZZZZZZZZZZZ", "display").to_payload();
    let mut blob = b"junk".to_vec();
    blob.extend_from_slice(canonical_json(&one).unwrap().as_bytes());
    blob.push(0);
    blob.extend_from_slice(b"{\"other\":1}");
    blob.extend_from_slice(canonical_json(&two).unwrap().as_bytes());
    let found = find_payload_blobs(&blob, 254);
    let ids: std::collections::HashSet<String> = found.iter()
        .map(|p| p["id"].as_str().unwrap().to_string()).collect();
    assert_eq!(ids.len(), 2);
    assert!(ids.contains("eq_0123456789AB"));
    assert!(ids.contains("eq_9ZZZZZZZZZZZ"));
    assert_eq!(find_payload_blobs(b"{\"format\":\"formularly-equation\"}", 254).len(), 0);
    assert_eq!(find_payload_blobs(b"nothing here", 254).len(), 0);
}

#[test]
fn finds_payload_with_many_objects() {
    let children: Vec<Value> = (0..300)
        .map(|_| json!({"type": "char", "value": "x", "role": "variable"}))
        .collect();
    let ast = json!({"version": 1, "type": "math", "style": "inline", "children": children});
    let payload = make_object_with(Some(ast), "inline", None, 1, None, None, None).to_payload();
    let raw = canonical_json(&payload).unwrap().into_bytes();
    assert!(raw.windows(2).filter(|w| *w == b"{\"").count() > 254);
    let mut blob = vec![0u8; 16];
    blob.extend_from_slice(&raw);
    blob.extend_from_slice(&[0u8; 8]);
    let found = find_payload_blobs(&blob, 254);
    assert_eq!(found.len(), 1);
    assert_eq!(found[0]["id"], payload["id"]);
}

#[test]
fn blob_has_progid_checks_both_encodings() {
    assert!(blob_has_progid(b"xxFormularly.Equationxx"));
    let utf16: Vec<u8> = "Formularly.Equation".encode_utf16().flat_map(|u| u.to_le_bytes()).collect();
    assert!(blob_has_progid(&utf16));
    assert!(!blob_has_progid(b"Equation.DSMT4"));
}

#[test]
fn parse_payload_bytes_requires_an_object() {
    let payload = object_with_id("eq_0123456789AB", "inline").to_payload();
    let bytes = canonical_json(&payload).unwrap().into_bytes();
    assert_eq!(parse_payload_bytes(&bytes).unwrap(), payload);
    assert!(parse_payload_bytes(b"[1,2,3]").is_err());
    assert!(parse_payload_bytes(b"{broken").is_err());
}

#[test]
fn partition_matrix_ast_round_trips_through_store() {
    let obj = make_object_with(Some(partition_matrix_ast()), "display", None, 2, None, None, None);
    let payload = obj.to_payload();
    let xml = build_store_xml(&[payload.clone()], None, C::GENERATOR).unwrap();
    let store = parse_store_xml(&xml).unwrap();
    assert_eq!(store.equations[0], payload);
}
