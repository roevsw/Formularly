//! The package customXml equation store (`<feq:equations>`).
//!
//! Every equation written into a package is mirrored in one customXml item so
//! document services can list and reconcile equations without opening the
//! pictures.  The store is a list of records; each record carries the complete
//! canonical payload in a CDATA section.

use serde_json::Value;

use crate::object::{canonical_json, sha256_hex, ObjectError, GENERATOR, PAYLOAD_VERSION};
use crate::xml;

/// Namespace of the equation store.
pub const FEO_NS: &str = xml::FEO_NS;

fn cdata(text: &str) -> String {
    format!("<![CDATA[{}]]>", text.replace("]]>", "]]]]><![CDATA[>"))
}

/// Serialise the equations store, sorted by equation id.
pub fn build_store_xml(payloads: &[Value]) -> Result<String, ObjectError> {
    let mut records: Vec<(String, String, Value)> = Vec::new();
    for payload in payloads {
        let text = canonical_json(payload)?;
        let id = payload.get("id").and_then(|v| v.as_str()).unwrap_or("").to_string();
        records.push((id, text, payload.clone()));
    }
    records.sort_by(|a, b| a.0.cmp(&b.0));
    let mut out = String::new();
    out.push_str("<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n");
    out.push_str(&format!(
        "<feq:equations xmlns:feq=\"{}\" version=\"{}\" generator=\"{}\">\n",
        FEO_NS,
        PAYLOAD_VERSION,
        xml::escape_attr(GENERATOR)
    ));
    for (_, text, payload) in &records {
        let hashes = payload.get("hashes");
        let payload_hash = hashes
            .and_then(|h| h.get("payload"))
            .and_then(|v| v.as_str())
            .unwrap_or("");
        let mut attrs = vec![
            format!("id=\"{}\"", xml::escape_attr(payload.get("id").and_then(|v| v.as_str()).unwrap_or(""))),
            format!("rev=\"{}\"", payload.get("rev").and_then(|v| v.as_i64()).map(|v| v.to_string()).unwrap_or_default()),
            format!("kind=\"{}\"", xml::escape_attr(payload.get("kind").and_then(|v| v.as_str()).unwrap_or(""))),
            format!("source=\"{}\"", xml::escape_attr(payload.get("source").and_then(|v| v.as_str()).unwrap_or(""))),
        ];
        if !payload_hash.is_empty() {
            attrs.push(format!("hash=\"{}\"", xml::escape_attr(payload_hash)));
        }
        out.push_str(&format!("  <feq:equation {}>\n", attrs.join(" ")));
        out.push_str(&format!("    <feq:payload>{}</feq:payload>\n", cdata(text)));
        out.push_str("  </feq:equation>\n");
    }
    out.push_str("</feq:equations>\n");
    Ok(out)
}

/// Item properties document for a store part.
pub fn build_item_props_xml(item_id: &str) -> String {
    format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n<ds:datastoreItem xmlns:ds=\"{}\" ds:itemID=\"{}\"><ds:schemaRefs><ds:schemaRef ds:uri=\"{}\"/></ds:schemaRefs></ds:datastoreItem>\n",
        xml::DS_NS,
        xml::escape_attr(item_id),
        xml::escape_attr(FEO_NS)
    )
}

/// Relationships document for `customXml/itemN.xml` pointing at its props.
pub fn build_item_rels_xml(index: usize) -> String {
    format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n<Relationships xmlns=\"{}\"><Relationship Id=\"rId1\" Type=\"{}\" Target=\"itemProps{}.xml\"/></Relationships>",
        xml::PR_NS,
        crate::opc::RT_CUSTOM_XML_PROPS,
        index
    )
}

/// A deterministic GUID derived from the equation ids stored in the part.
pub fn deterministic_item_id(ids: &[&str]) -> String {
    let mut sorted: Vec<&str> = ids.to_vec();
    sorted.sort_unstable();
    let digest = sha256_hex(format!("formularly-store:{}", sorted.join(",")).as_bytes());
    let raw = match hex_to_bytes(&digest) {
        Some(bytes) => bytes,
        None => vec![0u8; 32],
    };
    format!(
        "{{{:02X}{:02X}{:02X}{:02X}-{:02X}{:02X}-{:02X}{:02X}-{:02X}{:02X}-{:02X}{:02X}{:02X}{:02X}{:02X}{:02X}}}",
        raw[0], raw[1], raw[2], raw[3], raw[4], raw[5], raw[6], raw[7],
        raw[8], raw[9], raw[10], raw[11], raw[12], raw[13], raw[14], raw[15]
    )
}

fn hex_to_bytes(text: &str) -> Option<Vec<u8>> {
    if text.len() % 2 != 0 {
        return None;
    }
    let bytes = text.as_bytes();
    let mut out = Vec::with_capacity(bytes.len() / 2);
    for pair in bytes.chunks(2) {
        let hi = (pair[0] as char).to_digit(16)?;
        let lo = (pair[1] as char).to_digit(16)?;
        out.push((hi * 16 + lo) as u8);
    }
    Some(out)
}

/// Extract the `<feq:payload>` JSON text blocks from a store document.
pub fn store_payload_texts(xml_text: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut pos = 0usize;
    while let Some(open_rel) = xml_text[pos..].find("<feq:payload") {
        let open = pos + open_rel;
        let Some(tag_end_rel) = xml_text[open..].find('>') else {
            break;
        };
        let tag_end = open + tag_end_rel + 1;
        if xml_text[open..tag_end].ends_with("/>") {
            pos = tag_end;
            continue;
        }
        let Some(close_rel) = xml_text[tag_end..].find("</feq:payload>") else {
            break;
        };
        let close = tag_end + close_rel;
        let raw = xml_text[tag_end..close].trim();
        let inner = raw
            .strip_prefix("<![CDATA[")
            .and_then(|s| s.strip_suffix("]]>"))
            .unwrap_or(raw);
        out.push(inner.replace("]]]]><![CDATA[>", "]]>"));
        pos = close + "</feq:payload>".len();
    }
    out
}

/// Parse every `<feq:payload>` JSON record from a store document.
pub fn parse_store_payloads(xml_text: &str) -> Vec<Value> {
    store_payload_texts(xml_text)
        .into_iter()
        .filter_map(|text| serde_json::from_str::<Value>(&text).ok())
        .filter(|v| v.is_object())
        .collect()
}

/// Whether a part's root element is a Formularly equation store.
pub fn is_equation_store(xml_text: &str) -> bool {
    for tag in xml::find_tags(xml_text, "feq:equations").into_iter().chain(xml::find_tags(xml_text, "equations")) {
        if tag.starts_with("</") {
            continue;
        }
        let attrs = xml::parse_attrs(tag);
        if let Some(ns) = xml::attr_local(&attrs, "xmlns:feq").or_else(|| xml::attr_local(&attrs, "xmlns")) {
            if ns == FEO_NS {
                return true;
            }
        }
        return xml_text.contains(FEO_NS);
    }
    false
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn store_round_trips_payloads() {
        let payloads = vec![
            json!({"format": "formularly-equation", "version": 1, "id": "eq_BBBBBBBBBBBB",
                   "rev": 2, "kind": "inline", "source": "editor",
                   "hashes": {"payload": "a".repeat(64)}}),
            json!({"format": "formularly-equation", "version": 1, "id": "eq_AAAAAAAAAAAA",
                   "rev": 1, "kind": "display", "source": "word", "latex": "x<y & z"}),
        ];
        let text = build_store_xml(&payloads).unwrap();
        assert!(text.contains("xmlns:feq=\"urn:formularly:equation:1\""));
        assert!(text.contains("generator=\"Formularly 0.4.1.0\""));
        // Sorted by id.
        let a = text.find("eq_AAAAAAAAAAAA").unwrap();
        let b = text.find("eq_BBBBBBBBBBBB").unwrap();
        assert!(a < b);
        let parsed = parse_store_payloads(&text);
        assert_eq!(parsed.len(), 2);
        assert_eq!(parsed[0]["id"], "eq_AAAAAAAAAAAA");
        assert_eq!(parsed[0]["latex"], "x<y & z");
        assert!(is_equation_store(&text));
    }

    #[test]
    fn item_props_and_rels_reference_the_store() {
        let props = build_item_props_xml("{11111111-2222-3333-4444-555555555555}");
        assert!(props.contains("ds:itemID=\"{11111111-2222-3333-4444-555555555555}\""));
        assert!(props.contains("urn:formularly:equation:1"));
        let rels = build_item_rels_xml(2);
        assert!(rels.contains("Target=\"itemProps2.xml\""));
        assert!(rels.contains(crate::opc::RT_CUSTOM_XML_PROPS));
    }

    #[test]
    fn deterministic_item_id_is_a_guid() {
        let id = deterministic_item_id(&["eq_AAAAAAAAAAAA"]);
        assert_eq!(id.len(), 38);
        assert!(id.starts_with('{') && id.ends_with('}'));
        assert_eq!(id, deterministic_item_id(&["eq_AAAAAAAAAAAA"]));
        assert_ne!(id, deterministic_item_id(&["eq_BBBBBBBBBBBB"]));
    }
}
