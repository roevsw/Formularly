//! Static safety check for SVG pictures and extraction of embedded payloads.
//!
//! Formularly draws its own SVG, so the guard applies a strict policy: no
//! scripts, event handlers, foreign namespaces, external references, embedded
//! frames or animation elements, and no CSS that fetches resources.  Internal
//! `url(#id)` and `href="#id"` references used by gradients, clips and symbol
//! definitions stay allowed.

use std::cell::RefCell;
use std::collections::BTreeMap;

use super::canonical::{classify_bytes, PayloadVerdict};
use super::errors::EqGuardError;
use super::limits::{xml_limits_for_svg, PayloadLimits, SvgLimits};
use super::xmlsafe::{local_name, namespace_of, walk_xml};

pub const SVG_NS: &str = "http://www.w3.org/2000/svg";
pub const XLINK_NS: &str = "http://www.w3.org/1999/xlink";
pub const XML_NS: &str = "http://www.w3.org/XML/1998/namespace";

const FORBIDDEN_ELEMENTS: [&str; 20] = [
    "script", "foreignobject", "iframe", "frame", "frameset", "object", "embed", "applet",
    "audio", "video", "canvas", "handler", "listener", "link", "animate", "animatemotion",
    "animatetransform", "set", "discard", "form",
];
const ACTIVE_ATTRS: [&str; 8] = [
    "src", "srcset", "action", "formaction", "poster", "background", "dynsrc", "lowsrc",
];
const CAPTURE_ELEMENTS: [&str; 4] = ["style", "metadata", "desc", "title"];
const PAYLOAD_ELEMENTS: [&str; 3] = ["metadata", "desc", "title"];

#[derive(Debug, Clone, Default, PartialEq)]
pub struct SvgVerdict {
    pub ok: bool,
    pub reasons: Vec<String>,
    pub elements: usize,
    pub max_depth: usize,
    pub payloads: Vec<PayloadVerdict>,
}

impl SvgVerdict {
    pub fn to_json(&self) -> serde_json::Value {
        serde_json::json!({
            "ok": self.ok,
            "reasons": self.reasons,
            "elements": self.elements,
            "max_depth": self.max_depth,
            "payloads": self.payloads.iter().map(|p| p.to_json(false)).collect::<Vec<_>>(),
        })
    }
}

fn is_safe_fragment(target: &str) -> bool {
    let mut chars = target.chars();
    match chars.next() {
        Some('#') => {}
        _ => return false,
    }
    match chars.next() {
        Some(c) if c.is_ascii_alphabetic() || c == '_' => {}
        _ => return false,
    }
    chars.all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '.' | ':' | '-'))
}

fn find_url_targets(css: &str) -> Vec<String> {
    let mut out = Vec::new();
    let lower = css.to_lowercase();
    let bytes = lower.as_bytes();
    let mut index = 0;
    while let Some(found) = lower[index..].find("url(") {
        let start = index + found + 4;
        let Some(close_rel) = lower[start..].find(')') else { break };
        let inner = &css[start..start + close_rel];
        let trimmed = inner.trim();
        let unquoted = trimmed
            .strip_prefix('\'')
            .and_then(|s| s.strip_suffix('\''))
            .or_else(|| trimmed.strip_prefix('"').and_then(|s| s.strip_suffix('"')))
            .unwrap_or(trimmed);
        out.push(unquoted.trim().to_string());
        index = start + close_rel + 1;
        if index >= bytes.len() {
            break;
        }
    }
    out
}

fn style_problem(css: &str) -> Option<&'static str> {
    let low = css.to_lowercase();
    if low.contains("@import") {
        return Some("svg.unsafe_style");
    }
    if low.contains("expression(") || low.contains("javascript:") || low.contains("vbscript:") {
        return Some("svg.unsafe_style");
    }
    if low.contains("behavior:") || low.contains("-moz-binding") || low.contains("data:") {
        return Some("svg.unsafe_style");
    }
    for target in find_url_targets(css) {
        if !target.starts_with('#') {
            return Some("svg.unsafe_url");
        }
    }
    None
}

fn attribute_problem(ns: &str, local: &str, value: &str) -> Option<&'static str> {
    let low_local = local.to_lowercase();
    if low_local.starts_with("on") {
        return Some("svg.event_handler");
    }
    if ACTIVE_ATTRS.contains(&low_local.as_str()) {
        return Some("svg.unsafe_attribute");
    }
    let low = value.to_lowercase();
    if low.contains("javascript:") || low.contains("vbscript:") {
        return Some("svg.unsafe_href");
    }
    if low_local == "href" || (ns == XLINK_NS && low_local == "href") {
        let target = value.trim();
        if !is_safe_fragment(target) {
            return Some("svg.unsafe_href");
        }
    }
    if low_local == "style" || low.contains("url(") {
        if let Some(problem) = style_problem(value) {
            return Some(problem);
        }
    }
    if low.contains("expression(") || low.contains("@import") {
        return Some("svg.unsafe_style");
    }
    None
}

#[derive(Default)]
struct WalkState {
    stack: Vec<String>,
    captures: Vec<(usize, String, String)>,
    payload_texts: Vec<String>,
    reasons: Vec<String>,
    saw_root: bool,
    want_payloads: bool,
}

impl WalkState {
    fn add(&mut self, code: &str) {
        if !self.reasons.iter().any(|r| r == code) {
            self.reasons.push(code.to_string());
        }
    }

    fn on_start(&mut self, tag: &str, attrs: &BTreeMap<String, String>) {
        let ns = namespace_of(tag);
        let local = local_name(tag);
        let low = local.to_lowercase();
        let depth = self.stack.len() + 1;
        if !self.saw_root {
            self.saw_root = true;
            self.stack.push(local.to_string());
            if low != "svg" || (ns != SVG_NS && !ns.is_empty()) {
                self.add("svg.root_invalid");
            }
            if ns.is_empty() {
                self.add("svg.missing_namespace");
            }
        } else {
            self.stack.push(local.to_string());
            if ns != SVG_NS && !ns.is_empty() {
                self.add("svg.foreign_namespace");
            }
            if FORBIDDEN_ELEMENTS.contains(&low.as_str()) {
                self.add("svg.forbidden_element");
            }
        }
        for (attr_name, value) in attrs {
            let attr_ns = namespace_of(attr_name);
            let attr_local = local_name(attr_name);
            if attr_ns != SVG_NS && attr_ns != XLINK_NS && attr_ns != XML_NS && !attr_ns.is_empty() {
                self.add("svg.foreign_namespace");
            }
            if let Some(problem) = attribute_problem(attr_ns, attr_local, value) {
                self.add(problem);
            }
            if self.want_payloads
                && value.trim_start().starts_with('{')
                && value.chars().count() <= 4 * 1024 * 1024
            {
                self.payload_texts.push(value.clone());
            }
        }
        if CAPTURE_ELEMENTS.contains(&low.as_str()) {
            self.captures.push((depth, low, String::new()));
        }
    }

    fn on_end(&mut self, _tag: &str) {
        let depth = self.stack.len();
        if self.captures.last().map(|c| c.0) == Some(depth) {
            let (_, kind, text) = self.captures.pop().unwrap();
            if kind == "style" {
                if let Some(problem) = style_problem(&text) {
                    self.add(problem);
                }
            } else if self.want_payloads
                && PAYLOAD_ELEMENTS.contains(&kind.as_str())
                && !text.trim().is_empty()
            {
                self.payload_texts.push(text.trim().to_string());
            }
        }
        self.stack.pop();
    }

    fn on_text(&mut self, chunk: &str) {
        if let Some(last) = self.captures.last_mut() {
            last.2.push_str(chunk);
        }
    }
}

fn walk_svg(
    data: &[u8],
    limits: &SvgLimits,
    want_payloads: bool,
) -> (Vec<String>, Option<(usize, usize)>, Vec<String>) {
    let xlim = xml_limits_for_svg(limits);
    let state = RefCell::new(WalkState { want_payloads, ..Default::default() });
    let result = {
        let mut start = |tag: &str, attrs: &BTreeMap<String, String>| {
            state.borrow_mut().on_start(tag, attrs);
        };
        let mut end = |tag: &str| {
            state.borrow_mut().on_end(tag);
        };
        let mut text = |chunk: &str| {
            state.borrow_mut().on_text(chunk);
        };
        walk_xml(data, Some(&xlim), Some(&mut start), Some(&mut end), Some(&mut text))
    };
    let mut state = state.into_inner();
    match result {
        Ok(stats) => {
            if !state.saw_root {
                state.add("svg.root_invalid");
            }
            (state.reasons, Some((stats.elements, stats.max_depth)), state.payload_texts)
        }
        Err(err) => {
            state.add(err.code);
            (state.reasons, None, Vec::new())
        }
    }
}

/// Check one SVG document against the static SVG policy.
pub fn check_svg(data: &[u8], limits: Option<&SvgLimits>) -> SvgVerdict {
    let default = SvgLimits::default();
    let lim = limits.unwrap_or(&default);
    let (reasons, stats, _) = walk_svg(data, lim, false);
    let (elements, max_depth) = stats.unwrap_or((0, 0));
    SvgVerdict { ok: reasons.is_empty(), reasons, elements, max_depth, payloads: Vec::new() }
}

/// Check SVG safety and raise on the first problem.
pub fn assert_svg_safe(data: &[u8], limits: Option<&SvgLimits>) -> Result<SvgVerdict, EqGuardError> {
    let verdict = check_svg(data, limits);
    if !verdict.ok {
        let first = verdict.reasons.first().map(|s| s.as_str()).unwrap_or("svg.unsafe");
        let code: &'static str = match first {
            "svg.root_invalid" => "svg.root_invalid",
            "svg.missing_namespace" => "svg.missing_namespace",
            "svg.foreign_namespace" => "svg.foreign_namespace",
            "svg.forbidden_element" => "svg.forbidden_element",
            "svg.event_handler" => "svg.event_handler",
            "svg.unsafe_attribute" => "svg.unsafe_attribute",
            "svg.unsafe_href" => "svg.unsafe_href",
            "svg.unsafe_style" => "svg.unsafe_style",
            "svg.unsafe_url" => "svg.unsafe_url",
            "xml.doctype" => "xml.doctype",
            "xml.processing_instruction" => "xml.processing_instruction",
            "xml.malformed" => "xml.malformed",
            "xml.too_deep" => "xml.too_deep",
            "xml.too_many_elements" => "xml.too_many_elements",
            "xml.too_large" => "xml.too_large",
            _ => "svg.unsafe",
        };
        return Err(EqGuardError::svg(code, verdict.reasons.join(", ")));
    }
    Ok(verdict)
}

/// Check SVG safety and classify JSON payloads found in metadata, title, desc or attributes.
pub fn extract_svg_payloads(
    data: &[u8],
    limits: Option<&SvgLimits>,
    payload_limits: Option<&PayloadLimits>,
) -> (SvgVerdict, Vec<PayloadVerdict>) {
    let default = SvgLimits::default();
    let lim = limits.unwrap_or(&default);
    let default_payload = PayloadLimits::default();
    let plim = payload_limits.unwrap_or(&default_payload);
    let (reasons, stats, texts) = walk_svg(data, lim, true);
    let Some((elements, max_depth)) = stats else {
        return (
            SvgVerdict { ok: false, reasons, elements: 0, max_depth: 0, payloads: Vec::new() },
            Vec::new(),
        );
    };
    let mut payloads = Vec::new();
    for text in texts.iter().take(256) {
        let stripped = text.trim_start_matches(|c: char| c == '\u{feff}' || c.is_whitespace());
        if !stripped.starts_with('{') {
            continue;
        }
        payloads.push(classify_bytes(stripped.as_bytes(), Some(plim), None));
    }
    let verdict = SvgVerdict {
        ok: reasons.is_empty(),
        reasons,
        elements,
        max_depth,
        payloads: payloads.clone(),
    };
    (verdict, payloads)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::guard::canonical::{canonical_json, seal_payload};
    use serde_json::json;

    const SVG_OPEN: &str = "<svg xmlns=\"http://www.w3.org/2000/svg\" xmlns:xlink=\"http://www.w3.org/1999/xlink\" viewBox=\"0 0 10 10\">";

    fn svg(inner: &str) -> Vec<u8> {
        format!("{}{}</svg>", SVG_OPEN, inner).into_bytes()
    }

    fn sample_record() -> serde_json::Value {
        json!({
            "id": "eq_0123456789AB", "rev": 2, "kind": "inline", "source": "editor",
            "ast": {"version": 1, "type": "math", "style": "inline",
                    "children": [{"type": "char", "value": "x", "role": "variable"}]},
            "meta": {"width": 20.0, "height": 10.0, "baseline": 3.0},
        })
    }

    #[test]
    fn benign_formularly_style_svg() {
        let data = svg(
            "<defs><linearGradient id=\"g\"><stop offset=\"0\"/></linearGradient>\
             <clipPath id=\"c\"><rect width=\"10\" height=\"10\"/></clipPath></defs>\
             <style>.a{fill:url(#g);stroke:#111}</style>\
             <g clip-path=\"url(#c)\"><use href=\"#g\" xlink:href=\"#g\"/>\
             <path d=\"M0 0 L10 10\" fill=\"url(#g)\"/>\
             <text x=\"1\" y=\"5\" xml:space=\"preserve\">a &lt; b &amp; c</text></g>",
        );
        let verdict = check_svg(&data, None);
        assert!(verdict.ok, "{:?}", verdict.reasons);
        assert!(verdict.reasons.is_empty());
        assert!(verdict.elements > 5);
        assert!(assert_svg_safe(&data, None).is_ok());
    }

    #[test]
    fn forbidden_elements() {
        for inner in [
            "<script>alert(1)</script>",
            "<foreignObject><div/></foreignObject>",
            "<iframe src=\"x\"/>",
            "<object/>",
            "<embed/>",
            "<audio/>",
            "<video/>",
            "<canvas/>",
            "<animate attributeName=\"x\"/>",
            "<set attributeName=\"x\"/>",
            "<link rel=\"stylesheet\" href=\"x\"/>",
        ] {
            let verdict = check_svg(&svg(inner), None);
            assert!(!verdict.ok, "{}", inner);
            assert!(verdict.reasons.contains(&"svg.forbidden_element".to_string()), "{} -> {:?}", inner, verdict.reasons);
        }
    }

    #[test]
    fn event_handlers() {
        for attr in ["onclick=\"x()\"", "onMouseOver=\"x()\"", "ONLOAD=\"x()\""] {
            let verdict = check_svg(&svg(&format!("<path {}/>", attr)), None);
            assert!(!verdict.ok, "{}", attr);
            assert!(verdict.reasons.contains(&"svg.event_handler".to_string()), "{}", attr);
        }
    }

    #[test]
    fn external_and_active_references() {
        let cases = [
            ("<use href=\"http://evil.example/x.svg#a\"/>", false),
            ("<use xlink:href=\"https://evil.example/x.svg#a\"/>", false),
            ("<image href=\"file:///etc/passwd\"/>", false),
            ("<image href=\"data:image/png;base64,AAAA\"/>", false),
            ("<a href=\"javascript:alert(1)\"><text>x</text></a>", false),
            ("<use href=\"#ok\"/>", true),
        ];
        for (inner, ok) in cases {
            let verdict = check_svg(&svg(inner), None);
            if ok {
                assert!(verdict.ok, "{} -> {:?}", inner, verdict.reasons);
            } else {
                assert!(!verdict.ok, "{}", inner);
                assert!(verdict.reasons.contains(&"svg.unsafe_href".to_string()), "{} -> {:?}", inner, verdict.reasons);
            }
        }
    }

    #[test]
    fn active_attributes() {
        for inner in [
            "<image src=\"http://x/y.png\"/>",
            "<rect background=\"http://x\"/>",
            "<form action=\"http://x\"/>",
            "<video poster=\"http://x\"/>",
        ] {
            let verdict = check_svg(&svg(inner), None);
            assert!(!verdict.ok, "{}", inner);
            assert!(
                verdict.reasons.contains(&"svg.unsafe_attribute".to_string())
                    || verdict.reasons.contains(&"svg.forbidden_element".to_string()),
                "{} -> {:?}",
                inner,
                verdict.reasons
            );
        }
    }

    #[test]
    fn stylesheet_and_url_policy() {
        let cases: [(&str, Option<&str>); 7] = [
            ("<style>@import url(http://evil.example/a.css);</style>", Some("svg.unsafe_style")),
            ("<style>.a{fill:url(http://evil.example/x)}</style>", Some("svg.unsafe_url")),
            ("<style>.a{width:expression(alert(1))}</style>", Some("svg.unsafe_style")),
            ("<style>.a{background:url(data:image/png;base64,AA)}</style>", Some("svg.unsafe_style")),
            ("<path style=\"fill:url(#ok)\"/>", None),
            ("<path style=\"fill:url(http://evil.example/x)\"/>", Some("svg.unsafe_url")),
            ("<path style=\"behavior:url(x.htc)\"/>", Some("svg.unsafe_style")),
        ];
        for (inner, code) in cases {
            let verdict = check_svg(&svg(inner), None);
            match code {
                None => assert!(verdict.ok, "{} -> {:?}", inner, verdict.reasons),
                Some(code) => {
                    assert!(!verdict.ok, "{}", inner);
                    assert!(verdict.reasons.contains(&code.to_string()), "{} -> {:?}", inner, verdict.reasons);
                }
            }
        }
    }

    #[test]
    fn xml_level_attacks_are_reported() {
        let cases: [(&[u8], &str); 3] = [
            (b"<!DOCTYPE svg [<!ENTITY a \"b\">]><svg xmlns=\"http://www.w3.org/2000/svg\">&a;</svg>", "xml.doctype"),
            (b"<?xml-stylesheet href=\"http://x/y.css\"?><svg xmlns=\"http://www.w3.org/2000/svg\"/>", "xml.processing_instruction"),
            (b"<svg xmlns=\"http://www.w3.org/2000/svg\"><g></svg>", "xml.malformed"),
        ];
        for (data, code) in cases {
            let verdict = check_svg(data, None);
            assert!(!verdict.ok);
            assert!(verdict.reasons.contains(&code.to_string()), "{:?}", verdict.reasons);
        }
    }

    #[test]
    fn namespace_and_root_checks() {
        assert!(check_svg(b"<html/>", None).reasons.contains(&"svg.root_invalid".to_string()));
        assert!(check_svg(b"<svg><path/></svg>", None).reasons.contains(&"svg.missing_namespace".to_string()));
        let foreign = b"<svg xmlns=\"http://www.w3.org/2000/svg\" xmlns:x=\"urn:x\"><x:thing/></svg>";
        assert!(check_svg(foreign, None).reasons.contains(&"svg.foreign_namespace".to_string()));
    }

    #[test]
    fn limits() {
        let deep = svg(&format!("{}{}", "<g>".repeat(40), "</g>".repeat(40)));
        let verdict = check_svg(&deep, Some(&SvgLimits { max_depth: 10, ..Default::default() }));
        assert!(!verdict.ok);
        assert!(verdict.reasons.contains(&"xml.too_deep".to_string()));
        let many = svg(&"<path/>".repeat(50));
        let verdict = check_svg(&many, Some(&SvgLimits { max_elements: 10, ..Default::default() }));
        assert!(verdict.reasons.contains(&"xml.too_many_elements".to_string()));
        let verdict = check_svg(&svg("<path/>"), Some(&SvgLimits { max_bytes: 20, ..Default::default() }));
        assert!(verdict.reasons.contains(&"xml.too_large".to_string()));
    }

    #[test]
    fn assert_svg_safe_raises() {
        let err = assert_svg_safe(&svg("<script/>"), None).unwrap_err();
        assert_eq!(err.code, "svg.forbidden_element");
    }

    #[test]
    fn payload_from_metadata_desc_title_and_attribute() {
        let sealed = String::from_utf8(canonical_json(&seal_payload(&sample_record(), None).unwrap(), None).unwrap()).unwrap();
        let data = svg(&format!("<metadata>{}</metadata><desc>plain words</desc><path d=\"M0 0\"/>", sealed));
        let (verdict, payloads) = extract_svg_payloads(&data, None, None);
        assert!(verdict.ok);
        assert_eq!(payloads.iter().map(|p| p.status.as_str()).collect::<Vec<_>>(), vec!["own"]);
        assert_eq!(payloads[0].id.as_deref(), Some("eq_0123456789AB"));
        let data = svg(&format!("<title>{}</title>", sealed));
        let (_, payloads) = extract_svg_payloads(&data, None, None);
        assert_eq!(payloads.len(), 1);
        let escaped = sealed.replace('&', "&amp;").replace('"', "&quot;");
        let data = svg(&format!("<g data-eq=\"{}\"/>", escaped));
        let (_, payloads) = extract_svg_payloads(&data, None, None);
        assert_eq!(payloads.iter().map(|p| p.status.as_str()).collect::<Vec<_>>(), vec!["own"]);
    }

    #[test]
    fn tampered_payload_inside_svg() {
        let mut sealed = seal_payload(&sample_record(), None).unwrap();
        sealed["rev"] = json!(99);
        let text = String::from_utf8(canonical_json(&sealed, None).unwrap()).unwrap();
        let data = svg(&format!("<metadata>{}</metadata>", text));
        let (verdict, payloads) = extract_svg_payloads(&data, None, None);
        assert!(verdict.ok);
        assert_eq!(payloads.iter().map(|p| p.status.as_str()).collect::<Vec<_>>(), vec!["tampered"]);
    }

    #[test]
    fn unsafe_svg_still_reports_and_payloads() {
        let sealed = String::from_utf8(canonical_json(&seal_payload(&sample_record(), None).unwrap(), None).unwrap()).unwrap();
        let data = svg(&format!("<metadata>{}</metadata><script>x()</script>", sealed));
        let (verdict, payloads) = extract_svg_payloads(&data, None, None);
        assert!(!verdict.ok);
        assert!(verdict.reasons.contains(&"svg.forbidden_element".to_string()));
        assert_eq!(payloads.iter().map(|p| p.status.as_str()).collect::<Vec<_>>(), vec!["own"]);
    }
}
