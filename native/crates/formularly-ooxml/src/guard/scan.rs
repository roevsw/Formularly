//! Scan a `.docx`/`.pptx` package for Formularly equation objects and unsafe content.
//!
//! The scanner never raises for hostile input: every failure becomes a
//! [`Finding`] with a stable code and, when a [`QuarantineSink`] is supplied,
//! the rejected bytes are copied into quarantine.  Valid own payloads become
//! trusted [`EquationCandidate`] records; foreign equation formats (legacy
//! OMML, DSMT OLE, metafiles) are reported but do not block the package.

use std::path::Path;
use std::sync::OnceLock;

use regex::Regex;
use serde_json::{json, Map, Value};

use super::canonical::{parse_json_payload, verify_record, PayloadVerdict};
use super::errors::EqGuardError;
use super::limits::{IntakeLimits, XMLLimits};
use super::pngsafe::extract_png_payloads;
use super::quarantine::{EquationCandidate, PackageReport, QuarantineSink};
use super::svgsafe::extract_svg_payloads;
use super::xmlsafe::{local_name, namespace_of, parse_xml, walk_xml, XmlElement};
use super::ziputil::{
    open_package_bytes, open_package_path, resolve_target, source_from_rels, validate_part_name,
    BoundedPackage,
};

pub const W_NS: &str = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
pub const M_NS: &str = "http://schemas.openxmlformats.org/officeDocument/2006/math";
pub const MEQ_NS: &str = "urn:openmath:eq:1";
pub const EQE_NS_PREFIX: &str = "urn:eqe:equation:v1:";
pub const OLE_CONTENT_TYPE: &str = "application/vnd.openxmlformats-officedocument.oleObject";

const OLE_MAGIC: [u8; 8] = [0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1];

fn flow_part_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r"^(word/(document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml|ppt/(slides/slide\d+|notesSlides/notesSlide\d+|slideLayouts/slideLayout\d+|slideMasters/slideMaster\d+|notesMasters/notesMaster\d+)\.xml)$").unwrap()
    })
}

fn customxml_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"(?i)^customxml/item\d+\.xml$").unwrap())
}

fn anchor_res() -> &'static [Regex; 5] {
    static RE: OnceLock<[Regex; 5]> = OnceLock::new();
    RE.get_or_init(|| {
        [
            Regex::new(r"eqe:v1:([A-Za-z0-9_.:-]+)").unwrap(),
            Regex::new(r"meq:(eq_[A-Za-z0-9]+)").unwrap(),
            Regex::new(r"urn:eqe:equation:v1:([A-Za-z0-9_.:-]+)").unwrap(),
            Regex::new(r"meq_eq_([0-9A-Za-z]+)").unwrap(),
            Regex::new(r"meqnum_([0-9A-Za-z]+)").unwrap(),
        ]
    })
}

fn scheme_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"^[A-Za-z][A-Za-z0-9+.\-]*:").unwrap())
}

fn quarantine(
    report: &mut PackageReport,
    sink: &mut Option<&mut QuarantineSink>,
    name: &str,
    data: &[u8],
    reasons: &[String],
) {
    if let Some(sink) = sink.as_deref_mut() {
        if let Err(err) = sink.put(name, data, reasons) {
            report.add_finding("warning", err.code, Some(name), &err.message, json!({}));
        }
    }
}

fn add_candidate(report: &mut PackageReport, lim: &IntakeLimits, candidate: EquationCandidate) {
    if report.candidates.len() >= lim.max_candidates {
        if !report.findings.iter().any(|f| f.code == "report.truncated") {
            report.add_finding("warning", "report.truncated", None, "candidate list reached its limit", json!({}));
        }
        return;
    }
    report.candidates.push(candidate);
}

fn add_anchor(report: &mut PackageReport, lim: &IntakeLimits, ident: &str) {
    if !ident.is_empty() && !report.anchors.iter().any(|a| a == ident) && report.anchors.len() < lim.max_anchors {
        report.anchors.push(ident.to_string());
    }
}

fn content_type(part: &str, defaults: &Map<String, Value>, overrides: &Map<String, Value>) -> Option<String> {
    let key = format!("/{}", part);
    if let Some(Value::String(value)) = overrides.get(&key) {
        return Some(value.clone());
    }
    let ext = match part.rsplit_once('.') {
        Some((_, ext)) => ext.to_lowercase(),
        None => String::new(),
    };
    defaults.get(&ext).and_then(|v| v.as_str()).map(|s| s.to_string())
}

fn parse_content_types(
    pkg: &BoundedPackage,
    report: &mut PackageReport,
    lim: &IntakeLimits,
    sink: &mut Option<&mut QuarantineSink>,
) -> (Map<String, Value>, Map<String, Value>) {
    let mut defaults = Map::new();
    let mut overrides = Map::new();
    if !pkg.has("[Content_Types].xml") {
        report.add_finding("error", "opc.content_types_missing", Some("[Content_Types].xml"), "package has no [Content_Types].xml", json!({}));
        return (defaults, overrides);
    }
    let data = pkg.read("[Content_Types].xml").unwrap_or(&[]).to_vec();
    let root = match parse_xml(&data, Some(&lim.xml)) {
        Ok(root) => root,
        Err(err) => {
            report.add_finding("error", err.code, Some("[Content_Types].xml"), &err.message, json!({}));
            quarantine(report, sink, "[Content_Types].xml", &data, &[err.code.to_string()]);
            return (defaults, overrides);
        }
    };
    for el in root.iter() {
        match local_name(&el.tag) {
            "Default" => {
                let ext = el.attrs.get("Extension").map(|s| s.trim().to_lowercase()).unwrap_or_default();
                let ctype = el.attrs.get("ContentType").map(|s| s.trim().to_string()).unwrap_or_default();
                if !ext.is_empty() && !ctype.is_empty() && ext.chars().all(|c| c.is_ascii_alphanumeric()) {
                    defaults.insert(ext, Value::from(ctype));
                }
            }
            "Override" => {
                let partname = el.attrs.get("PartName").map(|s| s.trim().to_string()).unwrap_or_default();
                let ctype = el.attrs.get("ContentType").map(|s| s.trim().to_string()).unwrap_or_default();
                if !partname.is_empty() && !ctype.is_empty() {
                    let ok = partname
                        .strip_prefix('/')
                        .map(|name| validate_part_name(name, Some(&lim.archive), false).is_ok())
                        .unwrap_or(false);
                    if ok {
                        overrides.insert(partname, Value::from(ctype));
                    } else {
                        report.add_finding(
                            "error",
                            "opc.unsafe_override",
                            Some("[Content_Types].xml"),
                            &format!("unsafe override part name {:?}", partname),
                            json!({}),
                        );
                    }
                }
            }
            _ => {}
        }
    }
    (defaults, overrides)
}

fn scan_relationships(
    pkg: &BoundedPackage,
    report: &mut PackageReport,
    lim: &IntakeLimits,
    sink: &mut Option<&mut QuarantineSink>,
) {
    let benign = ["http", "https", "mailto"];
    let unsafe_schemes = ["file", "javascript", "vbscript", "data", "ms-msdt", "search-ms", "shell", "cmd", "powershell"];
    for name in pkg.names() {
        if !name.ends_with(".rels") {
            continue;
        }
        let data = pkg.read(&name).unwrap_or(&[]).to_vec();
        let source = source_from_rels(&name);
        let Some(source) = source else {
            report.add_finding("warning", "opc.unusual_rels_name", Some(&name), "relationship part name has no source part", json!({}));
            if let Err(err) = super::xmlsafe::check_xml(&data, Some(&lim.xml)) {
                report.add_finding("error", err.code, Some(&name), &err.message, json!({}));
                quarantine(report, sink, &name, &data, &[err.code.to_string()]);
            }
            continue;
        };
        let root = match parse_xml(&data, Some(&lim.xml)) {
            Ok(root) => root,
            Err(err) => {
                report.add_finding("error", err.code, Some(&name), &err.message, json!({}));
                quarantine(report, sink, &name, &data, &[err.code.to_string()]);
                continue;
            }
        };
        let mut seen_ids: Vec<String> = Vec::new();
        let mut rel_count = 0usize;
        for el in root.iter() {
            if local_name(&el.tag) != "Relationship" {
                continue;
            }
            rel_count += 1;
            if rel_count > lim.archive.max_entries * 4 {
                report.add_finding("error", "opc.too_many_relationships", Some(&name), "relationship part is unreasonably large", json!({}));
                quarantine(report, sink, &name, &data, &["opc.too_many_relationships".to_string()]);
                break;
            }
            let rid = el.attrs.get("Id").cloned().unwrap_or_default();
            if rid.is_empty() {
                report.add_finding("warning", "opc.relationship_id_missing", Some(&name), "relationship without Id", json!({}));
            } else if seen_ids.contains(&rid) {
                report.add_finding("error", "opc.duplicate_relationship", Some(&name), &format!("duplicate relationship id {:?}", rid), json!({}));
            } else {
                seen_ids.push(rid);
            }
            let target = el.attrs.get("Target").cloned().unwrap_or_default();
            let mode = el.attrs.get("TargetMode").cloned().unwrap_or_default();
            if mode == "External" {
                let scheme = scheme_re()
                    .find(&target)
                    .map(|m| m.as_str().trim_end_matches(':').to_lowercase())
                    .unwrap_or_default();
                if benign.contains(&scheme.as_str()) {
                    let count = report.findings.iter().filter(|f| f.code == "opc.external_relationship").count();
                    if count < 256 {
                        report.add_finding("info", "opc.external_relationship", Some(&name), &format!("external {} relationship", scheme), json!({"target": target.chars().take(256).collect::<String>()}));
                    }
                } else if scheme.is_empty() || unsafe_schemes.contains(&scheme.as_str()) {
                    report.add_finding(
                        "error",
                        "opc.external_unsafe_scheme",
                        Some(&name),
                        &format!("unsafe external relationship scheme {:?}", if scheme.is_empty() { "(relative)" } else { &scheme }),
                        json!({"target": target.chars().take(256).collect::<String>()}),
                    );
                    quarantine(report, sink, &name, &data, &["opc.external_unsafe_scheme".to_string()]);
                } else {
                    report.add_finding("warning", "opc.external_relationship_other", Some(&name), &format!("external relationship scheme {:?}", scheme), json!({"target": target.chars().take(256).collect::<String>()}));
                }
                continue;
            }
            match resolve_target(&source, &target, Some(&lim.archive), false) {
                Ok(Some(resolved)) => {
                    if !pkg.has(&resolved) {
                        report.add_finding("warning", "opc.missing_target", Some(&name), &format!("relationship target {:?} is missing", target), json!({"resolved": resolved}));
                    }
                }
                Ok(None) => {}
                Err(err) => {
                    report.add_finding("error", err.code, Some(&name), &err.message, json!({"target": target.chars().take(256).collect::<String>()}));
                    quarantine(report, sink, &name, &data, &[err.code.to_string()]);
                }
            }
        }
    }
}

fn parse_int_attr(value: Option<&String>) -> Value {
    match value {
        None => Value::Null,
        Some(text) => match text.trim().parse::<i64>() {
            Ok(number) => Value::from(number),
            Err(_) => Value::from(text.clone()),
        },
    }
}

fn customxml_equation_record(el: &XmlElement, ns: &str, lim: &IntakeLimits) -> (Value, PayloadVerdict, Option<String>) {
    let mut children_by_local: Vec<(String, &XmlElement)> = Vec::new();
    for child in &el.children {
        let local = local_name(&child.tag).to_string();
        if !children_by_local.iter().any(|(name, _)| name == &local) {
            children_by_local.push((local, child));
        }
    }
    let child = |name: &str| -> Option<&XmlElement> {
        children_by_local.iter().find(|(local, _)| local == name).map(|(_, el)| *el)
    };
    let attrs = &el.attrs;
    if let Some(payload_el) = child("payload") {
        let payload_text = payload_el.text.clone();
        let bytes_in = payload_text.len();
        let fallback = json!({
            "id": attrs.get("id").cloned().unwrap_or_default(),
            "rev": parse_int_attr(attrs.get("rev")),
            "kind": attrs.get("kind").cloned().unwrap_or_else(|| "display".to_string()),
            "ast": {},
        });
        let payload = match parse_json_payload(payload_text.as_bytes(), Some(&lim.payload)) {
            Ok(payload) => payload,
            Err(err) => {
                let mut verdict = PayloadVerdict::new("damaged", vec![err.code.to_string()]);
                verdict.bytes_in = bytes_in;
                return (fallback, verdict, Some(payload_text));
            }
        };
        if !payload.is_object() {
            let mut verdict = PayloadVerdict::new("damaged", vec!["payload.schema.not_object".to_string()]);
            verdict.bytes_in = bytes_in;
            return (fallback, verdict, Some(payload_text));
        }
        let mut verdict = verify_record(&payload, Some(&lim.payload), None);
        let mut problems: Vec<String> = Vec::new();
        if let Value::Object(map) = &payload {
            for attr_key in ["id", "rev", "kind", "source"] {
                if let Some(attr_value) = attrs.get(attr_key) {
                    let payload_text = match map.get(attr_key) {
                        Some(Value::String(s)) => s.clone(),
                        Some(Value::Number(n)) => n.to_string(),
                        Some(Value::Null) | None => "None".to_string(),
                        Some(other) => other.to_string(),
                    };
                    if payload_text != *attr_value {
                        problems.push("payload.schema.attribute_mismatch".to_string());
                    }
                }
            }
        }
        if let Some(hash_attr) = attrs.get("hash") {
            if let Some(stored_hash) = payload.get("hashes").and_then(|h| h.get("payload")).and_then(|v| v.as_str()) {
                if hash_attr.trim().to_lowercase() != stored_hash.trim().to_lowercase() {
                    problems.push("payload.digest_mismatch".to_string());
                }
            }
        }
        if !problems.is_empty() {
            let mut reasons = verdict.reasons.clone();
            for problem in &problems {
                if !reasons.contains(problem) {
                    reasons.push(problem.clone());
                }
            }
            let status = if verdict.integrity == "mismatch" || problems.iter().any(|p| p == "payload.digest_mismatch") {
                "tampered"
            } else {
                "damaged"
            };
            let mut updated = PayloadVerdict::new(status, reasons);
            updated.integrity = verdict.integrity.clone();
            updated.digest = verdict.digest.clone();
            updated.stored_digest = verdict.stored_digest.clone();
            updated.id = verdict.id.clone();
            updated.rev = verdict.rev;
            updated.kind = verdict.kind.clone();
            updated.bytes_in = verdict.bytes_in;
            updated.record = verdict.record.clone();
            updated.details = verdict.details.clone();
            verdict = updated;
        }
        return (payload, verdict, Some(payload_text));
    }
    let mut record = Map::new();
    record.insert("id".into(), Value::from(attrs.get("id").cloned().unwrap_or_default()));
    record.insert("kind".into(), Value::from(attrs.get("kind").cloned().unwrap_or_else(|| "display".to_string())));
    record.insert("rev".into(), parse_int_attr(attrs.get("rev")));
    for key in ["source", "created", "updated"] {
        if let Some(value) = attrs.get(key) {
            record.insert(key.into(), Value::from(value.clone()));
        }
    }
    let mut ast_text: Option<String> = None;
    let mut json_errors: Vec<String> = Vec::new();
    if let Some(ast_el) = child("ast") {
        let text = ast_el.text.clone();
        ast_text = Some(text.clone());
        match parse_json_payload(text.as_bytes(), Some(&lim.payload)) {
            Ok(value) => {
                record.insert("ast".into(), value);
            }
            Err(err) => {
                json_errors.push(err.code.to_string());
                record.insert("ast".into(), json!({}));
            }
        }
    } else {
        record.insert("ast".into(), json!({}));
    }
    for key in ["meta", "metadata", "style", "numbering", "anchor", "assets", "extra"] {
        if let Some(el) = child(key) {
            let text = el.text.clone();
            if !text.trim().is_empty() {
                match parse_json_payload(text.as_bytes(), Some(&lim.payload)) {
                    Ok(value) => {
                        record.insert(key.into(), value);
                    }
                    Err(err) => json_errors.push(err.code.to_string()),
                }
            }
        }
    }
    if let Some(el) = child("latex") {
        record.insert("latex".into(), Value::from(el.text.clone()));
    }
    if let Some(hashes) = child("hashes") {
        for (attr, field) in [("semantic", "semantic_hash"), ("format", "format_hash")] {
            if let Some(value) = hashes.attrs.get(attr) {
                if !value.is_empty() {
                    record.insert(field.into(), Value::from(value.clone()));
                }
            }
        }
    }
    let mut expected: Option<String> = None;
    if let Some(el) = child("sha256") {
        let text = el.text.trim().to_string();
        if !text.is_empty() {
            expected = Some(text);
        }
    }
    if let Some(value) = attrs.get("sha256") {
        if !value.trim().is_empty() {
            expected = Some(value.trim().to_string());
        }
    }
    if let Some(expected) = expected {
        record.insert("sha256".into(), Value::from(expected));
    }
    if ns.starts_with(EQE_NS_PREFIX) || attrs.get("schema").map(|s| s.starts_with("eqe.")).unwrap_or(false) {
        record.insert("format".into(), Value::from("eqe.equation/1"));
        let ident = record.get("id").and_then(|v| v.as_str()).unwrap_or("").to_string();
        let suffix = &ns[EQE_NS_PREFIX.len().min(ns.len())..];
        if ns.starts_with(EQE_NS_PREFIX) && !suffix.is_empty() && suffix != ident {
            json_errors.push("payload.schema.id_namespace_mismatch".to_string());
        }
        if attrs.contains_key("display") && !attrs.contains_key("kind") {
            let display = attrs.get("display").map(|s| s.to_lowercase() != "false").unwrap_or(true);
            record.insert("kind".into(), Value::from(if display { "display" } else { "inline" }));
        }
        if let Some(el) = child("ommlSha256") {
            record.insert("ommlSha256".into(), Value::from(el.text.trim().to_string()));
        }
    }
    let record_value = Value::Object(record);
    let verdict = if !json_errors.is_empty() {
        let mut reasons: Vec<String> = Vec::new();
        for code in json_errors {
            if !reasons.contains(&code) {
                reasons.push(code);
            }
        }
        let mut verdict = PayloadVerdict::new("damaged", reasons);
        verdict.bytes_in = ast_text.as_ref().map(|s| s.len()).unwrap_or(0);
        verdict
    } else {
        verify_record(&record_value, Some(&lim.payload), None)
    };
    (record_value, verdict, ast_text)
}

fn scan_customxml_equation(
    el: &XmlElement,
    ns: &str,
    part: &str,
    index: usize,
    report: &mut PackageReport,
    lim: &IntakeLimits,
    sink: &mut Option<&mut QuarantineSink>,
) {
    let (record, verdict, ast_text) = customxml_equation_record(el, ns, lim);
    let ident = verdict
        .id
        .clone()
        .or_else(|| record.get("id").and_then(|v| v.as_str()).map(|s| s.to_string()));
    let locator = format!("{}#equation[{}]", part, index);
    let candidate = EquationCandidate {
        part: part.to_string(),
        locator: locator.clone(),
        media_kind: "customXml".into(),
        status: verdict.status.clone(),
        reasons: verdict.reasons.clone(),
        id: ident.clone(),
        rev: verdict.rev,
        kind: verdict.kind.clone(),
        digest: verdict.digest.clone(),
        stored_digest: verdict.stored_digest.clone(),
        bytes: ast_text.as_ref().map(|s| s.len()).unwrap_or(0),
        count: 1,
    };
    add_candidate(report, lim, candidate);
    if verdict.status == "tampered" || verdict.status == "damaged" {
        let (code, message) = if verdict.status == "tampered" {
            ("payload.tampered", format!("equation {} digest mismatch", ident.clone().unwrap_or_else(|| locator.clone())))
        } else {
            ("payload.damaged", format!("equation {} is damaged", ident.clone().unwrap_or_else(|| locator.clone())))
        };
        report.add_finding(
            "error",
            code,
            Some(part),
            &message,
            json!({"locator": locator, "reasons": verdict.reasons}),
        );
        let payload = ast_text.unwrap_or_default().into_bytes();
        quarantine(report, sink, &format!("{}.{}.json", part, index), &payload, &verdict.reasons);
    }
}

fn scan_registry(el: &XmlElement, part: &str, report: &mut PackageReport, lim: &IntakeLimits) {
    let mut index = 0;
    for child in &el.children {
        if local_name(&child.tag) != "eq" {
            continue;
        }
        index += 1;
        let ident = child.attrs.get("id").cloned().unwrap_or_default();
        if ident.is_empty() {
            continue;
        }
        add_anchor(report, lim, &ident);
        add_candidate(
            report,
            lim,
            EquationCandidate {
                part: part.to_string(),
                locator: format!("{}#registry[{}]", part, ident),
                media_kind: "registry".into(),
                status: "reference".into(),
                reasons: vec!["anchor.registry".into()],
                id: Some(ident),
                rev: child.attrs.get("rev").and_then(|v| v.trim().parse().ok()),
                kind: None,
                digest: None,
                stored_digest: None,
                bytes: 0,
                count: 1,
            },
        );
        let _ = index;
    }
}

fn scan_customxml_part(
    pkg: &BoundedPackage,
    report: &mut PackageReport,
    name: &str,
    lim: &IntakeLimits,
    sink: &mut Option<&mut QuarantineSink>,
) {
    let data = pkg.read(name).unwrap_or(&[]).to_vec();
    let xml_lim = XMLLimits {
        max_bytes: lim.max_customxml_bytes,
        max_depth: lim.xml.max_depth,
        max_elements: lim.xml.max_elements.min(500_000),
        max_attributes_per_element: lim.xml.max_attributes_per_element,
        max_attribute_length: lim.xml.max_attribute_length,
        max_text_chunk: lim.xml.max_text_chunk,
        max_total_text: lim.xml.max_total_text,
        ..lim.xml.clone()
    };
    let root = match parse_xml(&data, Some(&xml_lim)) {
        Ok(root) => root,
        Err(err) => {
            report.add_finding("error", err.code, Some(name), &err.message, json!({}));
            quarantine(report, sink, name, &data, &[err.code.to_string()]);
            return;
        }
    };
    let mut stack: Vec<&XmlElement> = vec![&root];
    let mut index = 0usize;
    while let Some(el) = stack.pop() {
        let local = local_name(&el.tag);
        let ns = namespace_of(&el.tag);
        if local == "equation" {
            index += 1;
            scan_customxml_equation(el, ns, name, index, report, lim, sink);
        } else if local == "registry" {
            scan_registry(el, name, report, lim);
        }
        for child in el.children.iter().rev() {
            stack.push(child);
        }
    }
}

/// Decode equation records from one customXml part under the guard rules.
pub fn decode_customxml_records(data: &[u8], limits: Option<&IntakeLimits>) -> Result<Vec<(Option<Value>, PayloadVerdict)>, EqGuardError> {
    let default = IntakeLimits::default();
    let lim = limits.unwrap_or(&default);
    let xml_lim = XMLLimits {
        max_bytes: lim.max_customxml_bytes,
        max_depth: lim.xml.max_depth,
        max_elements: lim.xml.max_elements.min(500_000),
        max_attributes_per_element: lim.xml.max_attributes_per_element,
        max_attribute_length: lim.xml.max_attribute_length,
        max_text_chunk: lim.xml.max_text_chunk,
        max_total_text: lim.xml.max_total_text,
        ..lim.xml.clone()
    };
    let root = parse_xml(data, Some(&xml_lim))?;
    let mut out = Vec::new();
    let mut stack: Vec<&XmlElement> = vec![&root];
    while let Some(el) = stack.pop() {
        if local_name(&el.tag) == "equation" {
            let (_, verdict, _) = customxml_equation_record(el, namespace_of(&el.tag), lim);
            out.push((verdict.safe_record().cloned(), verdict));
        }
        for child in el.children.iter().rev() {
            stack.push(child);
        }
    }
    Ok(out)
}

fn scan_flow_part(
    pkg: &BoundedPackage,
    report: &mut PackageReport,
    name: &str,
    lim: &IntakeLimits,
    sink: &mut Option<&mut QuarantineSink>,
) {
    let data = pkg.read(name).unwrap_or(&[]).to_vec();
    let anchors: std::cell::RefCell<Vec<String>> = std::cell::RefCell::new(Vec::new());
    let omml_cell = std::cell::Cell::new(0usize);
    let progids_cell = std::cell::RefCell::new(Vec::<(String, usize)>::new());
    {
        let mut start = |tag: &str, attrs: &std::collections::BTreeMap<String, String>| {
            let local = local_name(tag);
            let ns = namespace_of(tag);
            if ns == M_NS && local == "oMath" {
                omml_cell.set(omml_cell.get() + 1);
            }
            for (key, value) in attrs {
                if value.is_empty() {
                    continue;
                }
                if value.chars().count() <= 256 && anchors.borrow().len() < lim.max_anchors {
                    let mut found = anchors.borrow_mut();
                    for (index, re) in anchor_res().iter().enumerate() {
                        for caps in re.captures_iter(value) {
                            if let Some(m) = caps.get(1) {
                                let ident = if index >= 3 { format!("eq_{}", m.as_str()) } else { m.as_str().to_string() };
                                if found.len() < lim.max_anchors {
                                    found.push(ident);
                                }
                            }
                        }
                    }
                }
                let key_local = local_name(key);
                if key_local == "ProgID"
                    || key_local == "progId"
                    || (value.chars().count() <= 64
                        && matches!(value.as_str(), "Formularly.Equation" | "Equation.DSMT4" | "DSEquations"))
                {
                    if matches!(value.as_str(), "Formularly.Equation" | "Equation.DSMT4" | "DSEquations") {
                        let mut list = progids_cell.borrow_mut();
                        if let Some(entry) = list.iter_mut().find(|(p, _)| p == value) {
                            entry.1 += 1;
                        } else {
                            list.push((value.clone(), 1));
                        }
                    }
                }
            }
        };
        if let Err(err) = walk_xml(&data, Some(&lim.xml), Some(&mut start), None, None) {
            report.add_finding("error", err.code, Some(name), &err.message, json!({}));
            quarantine(report, sink, name, &data, &[err.code.to_string()]);
            return;
        }
    }
    let omml = omml_cell.get();
    let mut progids = progids_cell.into_inner();
    let anchors = anchors.into_inner();
    for ident in anchors {
        add_anchor(report, lim, &ident);
    }
    if omml > 0 {
        add_candidate(
            report,
            lim,
            EquationCandidate {
                part: name.to_string(),
                locator: format!("{}#omml", name),
                media_kind: "omml".into(),
                status: "foreign".into(),
                reasons: vec!["foreign.omml".into()],
                id: None,
                rev: None,
                kind: None,
                digest: None,
                stored_digest: None,
                bytes: 0,
                count: omml,
            },
        );
    }
    progids.sort_by(|a, b| a.0.cmp(&b.0));
    for (progid, count) in progids {
        report.add_finding(
            "info",
            "equation.progid",
            Some(name),
            &format!("{} reference(s) to {}", count, progid),
            json!({"progid": progid, "count": count}),
        );
    }
}

fn scan_png_part(
    pkg: &BoundedPackage,
    report: &mut PackageReport,
    name: &str,
    lim: &IntakeLimits,
    sink: &mut Option<&mut QuarantineSink>,
) {
    let data = pkg.read(name).unwrap_or(&[]).to_vec();
    let (_, payloads) = match extract_png_payloads(&data, Some(&lim.png), Some(&lim.payload), None) {
        Ok(result) => result,
        Err(err) => {
            let severe = matches!(
                err.code,
                "png.too_large" | "png.chunk_too_large" | "png.text_too_large" | "png.too_many_chunks"
                    | "png.zlib" | "png.encoding" | "png.too_many_text_chunks"
            );
            report.add_finding(if severe { "error" } else { "warning" }, err.code, Some(name), &err.message, json!({}));
            if severe {
                quarantine(report, sink, name, &data, &[err.code.to_string()]);
            }
            return;
        }
    };
    for (text, verdict) in payloads {
        if !matches!(verdict.status.as_str(), "own" | "tampered" | "damaged") {
            continue;
        }
        let payload_bytes = text.text.as_bytes().to_vec();
        let locator = format!("{}#{}:{}", name, text.chunk, text.keyword);
        add_candidate(
            report,
            lim,
            EquationCandidate {
                part: name.to_string(),
                locator: locator.clone(),
                media_kind: "png".into(),
                status: verdict.status.clone(),
                reasons: verdict.reasons.clone(),
                id: verdict.id.clone(),
                rev: verdict.rev,
                kind: verdict.kind.clone(),
                digest: verdict.digest.clone(),
                stored_digest: verdict.stored_digest.clone(),
                bytes: payload_bytes.len(),
                count: 1,
            },
        );
        if verdict.status == "tampered" || verdict.status == "damaged" {
            let code = if verdict.status == "tampered" { "payload.tampered" } else { "payload.damaged" };
            let message = if verdict.status == "tampered" {
                format!("PNG payload {} digest mismatch", locator)
            } else {
                format!("PNG payload {} is damaged", locator)
            };
            report.add_finding("error", code, Some(name), &message, json!({"locator": locator, "reasons": verdict.reasons}));
            quarantine(report, sink, &format!("{}.{}.json", name, text.keyword), &payload_bytes, &verdict.reasons);
        }
    }
}

fn scan_svg_part(
    pkg: &BoundedPackage,
    report: &mut PackageReport,
    name: &str,
    lim: &IntakeLimits,
    sink: &mut Option<&mut QuarantineSink>,
) {
    let data = pkg.read(name).unwrap_or(&[]).to_vec();
    let (verdict, payloads) = extract_svg_payloads(&data, Some(&lim.svg), Some(&lim.payload));
    if !verdict.ok {
        let code: &'static str = "svg.unsafe";
        report.add_finding("error", code, Some(name), &verdict.reasons.join(", "), json!({"reasons": verdict.reasons}));
        let reasons = if verdict.reasons.is_empty() { vec![code.to_string()] } else { verdict.reasons.clone() };
        quarantine(report, sink, name, &data, &reasons);
    }
    for (idx, payload) in payloads.iter().enumerate() {
        if !matches!(payload.status.as_str(), "own" | "tampered" | "damaged") {
            continue;
        }
        let locator = format!("{}#metadata[{}]", name, idx);
        add_candidate(
            report,
            lim,
            EquationCandidate {
                part: name.to_string(),
                locator: locator.clone(),
                media_kind: "svg".into(),
                status: payload.status.clone(),
                reasons: payload.reasons.clone(),
                id: payload.id.clone(),
                rev: payload.rev,
                kind: payload.kind.clone(),
                digest: payload.digest.clone(),
                stored_digest: payload.stored_digest.clone(),
                bytes: payload.bytes_in,
                count: 1,
            },
        );
        if payload.status == "tampered" || payload.status == "damaged" {
            report.add_finding(
                "error",
                &format!("payload.{}", payload.status),
                Some(name),
                &format!("SVG payload {} {}", locator, payload.status),
                json!({"locator": locator, "reasons": payload.reasons}),
            );
            quarantine(report, sink, name, &data, &payload.reasons);
        }
    }
}

fn find_progids(data: &[u8]) -> (bool, bool) {
    let contains = |needle: &[u8]| data.windows(needle.len()).any(|w| w == needle);
    let utf16 = |text: &str| -> Vec<u8> { text.encode_utf16().flat_map(|u| u.to_le_bytes()).collect() };
    let formularly = contains(b"Formularly.Equation")
        || contains(&utf16("Formularly.Equation"))
        || contains(&utf16("Formularly equation"))
        || contains(b"Formularly equation");
    let mtef = contains(b"Equation.DSMT4")
        || contains(&utf16("Equation.DSMT4"))
        || contains(b"DSEquations")
        || contains(b"Equation Native")
        || contains(b"\x4d\x61\x74\x68\x54\x79\x70\x65");
    (formularly, mtef)
}

fn scan_ole_part(
    pkg: &BoundedPackage,
    report: &mut PackageReport,
    name: &str,
    lim: &IntakeLimits,
    sink: &mut Option<&mut QuarantineSink>,
) {
    let data = pkg.read(name).unwrap_or(&[]).to_vec();
    if data.starts_with(b"PK\x03\x04") {
        report.add_finding("warning", "media.embedded_archive", Some(name), "embedded object is itself a ZIP archive", json!({}));
        quarantine(report, sink, name, &data, &["media.embedded_archive".to_string()]);
        add_candidate(
            report,
            lim,
            EquationCandidate {
                part: name.to_string(),
                locator: name.to_string(),
                media_kind: "ole".into(),
                status: "unknown".into(),
                reasons: vec!["media.embedded_archive".into()],
                id: None,
                rev: None,
                kind: None,
                digest: None,
                stored_digest: None,
                bytes: data.len(),
                count: 1,
            },
        );
        return;
    }
    if data.starts_with(&OLE_MAGIC) {
        let (formularly, mtef) = find_progids(&data);
        let (status, reason) = if formularly {
            ("own-container", "ole.formularly_progid")
        } else if mtef {
            ("foreign", "foreign.dsmt_ole")
        } else {
            ("foreign", "foreign.ole_object")
        };
        add_candidate(
            report,
            lim,
            EquationCandidate {
                part: name.to_string(),
                locator: name.to_string(),
                media_kind: "ole".into(),
                status: status.into(),
                reasons: vec![reason.into()],
                id: None,
                rev: None,
                kind: None,
                digest: None,
                stored_digest: None,
                bytes: data.len(),
                count: 1,
            },
        );
        return;
    }
    add_candidate(
        report,
        lim,
        EquationCandidate {
            part: name.to_string(),
            locator: name.to_string(),
            media_kind: "ole".into(),
            status: "unknown".into(),
            reasons: vec!["media.unrecognised_embedding".into()],
            id: None,
            rev: None,
            kind: None,
            digest: None,
            stored_digest: None,
            bytes: data.len(),
            count: 1,
        },
    );
}

fn image_signature_ok(ext: &str, data: &[u8]) -> bool {
    match ext {
        ".jpg" | ".jpeg" => data.starts_with(&[0xff, 0xd8, 0xff]),
        ".gif" => data.starts_with(b"GIF87a") || data.starts_with(b"GIF89a"),
        ".bmp" => data.starts_with(b"BM"),
        ".tif" | ".tiff" => data.starts_with(b"II*\x00") || data.starts_with(b"MM\x00*"),
        ".webp" => data.len() >= 12 && &data[..4] == b"RIFF" && &data[8..12] == b"WEBP",
        ".wmf" => data.starts_with(&[0xd7, 0xcd, 0xc6, 0x9a]) || data.starts_with(&[0x01, 0x00, 0x09, 0x00]),
        ".emf" => data.len() >= 44 && &data[..4] == b"\x01\x00\x00\x00" && &data[40..44] == b" EMF",
        _ => true,
    }
}

fn scan_package_inner(
    pkg: &BoundedPackage,
    report: &mut PackageReport,
    lim: &IntakeLimits,
    sink: &mut Option<&mut QuarantineSink>,
) {
    let (defaults, overrides) = parse_content_types(pkg, report, lim, sink);
    scan_relationships(pkg, report, lim, sink);
    for name in pkg.names() {
        if name == "[Content_Types].xml" || name.ends_with(".rels") {
            continue;
        }
        let ctype = content_type(&name, &defaults, &overrides);
        if ctype.is_none() {
            report.add_finding("warning", "opc.missing_content_type", Some(&name), "part has no content type entry", json!({}));
        }
        let lower = name.to_lowercase();
        let ext = if let Some((_, extension)) = lower.rsplit_once('.') {
            format!(".{}", extension)
        } else {
            String::new()
        };
        if lower.ends_with("vbaproject.bin")
            || ctype.as_ref().map(|c| c.to_lowercase().contains("macroenabled")).unwrap_or(false)
        {
            report.add_finding("warning", "macro.present", Some(&name), "macro-enabled content is present", json!({}));
        }
        if customxml_re().is_match(&name) {
            scan_customxml_part(pkg, report, &name, lim, sink);
            continue;
        }
        if flow_part_re().is_match(&lower) {
            scan_flow_part(pkg, report, &name, lim, sink);
            continue;
        }
        if ext == ".png" || ctype.as_deref() == Some("image/png") {
            scan_png_part(pkg, report, &name, lim, sink);
            continue;
        }
        if ext == ".svg" || ctype.as_deref() == Some("image/svg+xml") {
            scan_svg_part(pkg, report, &name, lim, sink);
            continue;
        }
        if ext == ".xml"
            || ctype
                .as_ref()
                .map(|c| c.ends_with("+xml") || c == "application/xml" || c == "text/xml")
                .unwrap_or(false)
        {
            let data = pkg.read(&name).unwrap_or(&[]).to_vec();
            if let Err(err) = super::xmlsafe::check_xml(&data, Some(&lim.xml)) {
                report.add_finding("error", err.code, Some(&name), &err.message, json!({}));
                quarantine(report, sink, &name, &data, &[err.code.to_string()]);
            }
            continue;
        }
        if ext == ".wmf"
            || ext == ".emf"
            || matches!(ctype.as_deref(), Some("image/x-wmf") | Some("image/x-emf") | Some("image/wmf") | Some("image/emf"))
        {
            let data = pkg.read(&name).unwrap_or(&[]).to_vec();
            if !image_signature_ok(&ext, &data) {
                report.add_finding("warning", "media.signature_mismatch", Some(&name), "metafile header does not match its extension", json!({}));
            }
            add_candidate(
                report,
                lim,
                EquationCandidate {
                    part: name.clone(),
                    locator: name.clone(),
                    media_kind: "metafile".into(),
                    status: "foreign".into(),
                    reasons: vec!["foreign.metafile".into()],
                    id: None,
                    rev: None,
                    kind: None,
                    digest: None,
                    stored_digest: None,
                    bytes: data.len(),
                    count: 1,
                },
            );
            continue;
        }
        if lower.contains("/embeddings/") || ctype.as_deref() == Some(OLE_CONTENT_TYPE) || lower.starts_with("embeddings/") {
            scan_ole_part(pkg, report, &name, lim, sink);
            continue;
        }
        if matches!(ext.as_str(), ".jpg" | ".jpeg" | ".gif" | ".bmp" | ".tif" | ".tiff" | ".webp") {
            let data = pkg.read(&name).unwrap_or(&[]).to_vec();
            if !image_signature_ok(&ext, &data) {
                report.add_finding("warning", "media.signature_mismatch", Some(&name), "image header does not match its extension", json!({}));
            }
            continue;
        }
        let data = pkg.read(&name).unwrap_or(&[]).to_vec();
        if data.starts_with(b"PK\x03\x04") {
            report.add_finding("warning", "media.embedded_archive", Some(&name), "part is a nested ZIP archive", json!({}));
            quarantine(report, sink, &name, &data, &["media.embedded_archive".to_string()]);
        }
    }
    report.candidates.sort_by(|a, b| (a.part.clone(), a.locator.clone()).cmp(&(b.part.clone(), b.locator.clone())));
    let mut seen_ids: Vec<((String, String), String)> = Vec::new();
    let candidates_snapshot = report.candidates.clone();
    for cand in candidates_snapshot {
        if cand.status == "own" {
            if let Some(ident) = &cand.id {
                let key = (ident.clone(), cand.media_kind.clone());
                if let Some((_, first)) = seen_ids.iter().find(|(k, _)| k == &key) {
                    report.add_finding(
                        "warning",
                        "equation.duplicate_id",
                        Some(&cand.part),
                        &format!("equation id {} appears more than once in {}", ident, cand.media_kind),
                        json!({"first": first, "locator": cand.locator}),
                    );
                } else {
                    seen_ids.push((key, cand.locator.clone()));
                }
            }
        }
    }
}

fn source_name_from_path(path: &Path) -> String {
    path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_else(|| "package".to_string())
}

/// Scan a package from bytes.
pub fn scan_bytes(
    data: &[u8],
    limits: Option<&IntakeLimits>,
    name: Option<&str>,
    sink: Option<&mut QuarantineSink>,
) -> PackageReport {
    let default = IntakeLimits::default();
    let lim = limits.unwrap_or(&default);
    let mut report = PackageReport::new(name.unwrap_or("package"));
    let mut sink = sink;
    let pkg = match open_package_bytes(data, Some(&lim.archive)) {
        Ok(pkg) => pkg,
        Err(err) => {
            report.ok = false;
            report.add_finding("error", err.code, None, &err.message, json!({}));
            report.archive.insert("opened".into(), Value::Bool(false));
            let report_name = report.name.clone();
            quarantine(&mut report, &mut sink, &report_name, data, &[err.code.to_string()]);
            return report;
        }
    };
    for (key, value) in pkg.stats.to_json().as_object().cloned().unwrap_or_default() {
        report.archive.insert(key, value);
    }
    report.archive.insert("opened".into(), Value::Bool(true));
    scan_package_inner(&pkg, &mut report, lim, &mut sink);
    report
}

/// Scan a package from a file path.
pub fn scan_file(path: &Path, limits: Option<&IntakeLimits>, sink: Option<&mut QuarantineSink>) -> PackageReport {
    let default = IntakeLimits::default();
    let lim = limits.unwrap_or(&default);
    let mut report = PackageReport::new(&source_name_from_path(path));
    let mut sink = sink;
    let pkg = match open_package_path(path, Some(&lim.archive)) {
        Ok(pkg) => pkg,
        Err(err) => {
            report.ok = false;
            report.add_finding("error", err.code, None, &err.message, json!({}));
            report.archive.insert("opened".into(), Value::Bool(false));
            if let Ok(bytes) = std::fs::read(path) {
                if bytes.len() <= lim.archive.max_archive_bytes {
                    let report_name = report.name.clone();
                    quarantine(&mut report, &mut sink, &report_name, &bytes, &[err.code.to_string()]);
                }
            }
            return report;
        }
    };
    for (key, value) in pkg.stats.to_json().as_object().cloned().unwrap_or_default() {
        report.archive.insert(key, value);
    }
    report.archive.insert("opened".into(), Value::Bool(true));
    scan_package_inner(&pkg, &mut report, lim, &mut sink);
    report
}
