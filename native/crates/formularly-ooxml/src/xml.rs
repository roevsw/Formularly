//! XML vocabulary and small serialisation helpers for OOXML packages.
//!
//! The writers in this crate produce XML by composing escaped strings in a
//! fixed, schema-ordered form so the output is byte-for-byte deterministic.
//! Readers only need to inspect a handful of attributes, so a small attribute
//! scanner is enough; there is no general DOM here.

/// WordprocessingML main namespace.
pub const W_NS: &str = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
/// Relationship references inside XML parts.
pub const R_NS: &str = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
/// VML (Vector Markup Language) used for the Word object frames.
pub const V_NS: &str = "urn:schemas-microsoft-com:vml";
/// Office extensions (OLE object attributes, locks).
pub const O_NS: &str = "urn:schemas-microsoft-com:office:office";
/// Office Math namespace (only referenced by legacy scanners).
pub const M_NS: &str = "http://schemas.openxmlformats.org/officeDocument/2006/math";
/// Markup Compatibility.
pub const MC_NS: &str = "http://schemas.openxmlformats.org/markup-compatibility/2006";
/// Wordprocessing drawing namespace.
pub const WP_NS: &str = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing";
/// DrawingML main namespace.
pub const A_NS: &str = "http://schemas.openxmlformats.org/drawingml/2006/main";
/// DrawingML picture namespace.
pub const PIC_NS: &str = "http://schemas.openxmlformats.org/drawingml/2006/picture";
/// Package content types namespace.
pub const CT_NS: &str = "http://schemas.openxmlformats.org/package/2006/content-types";
/// Package relationships namespace.
pub const PR_NS: &str = "http://schemas.openxmlformats.org/package/2006/relationships";
/// Custom XML data store namespace.
pub const DS_NS: &str = "http://schemas.openxmlformats.org/officeDocument/2006/customXml";
/// Formularly equation store namespace.
pub const FEO_NS: &str = "urn:formularly:equation:1";
/// Legacy Formularly equation store namespace (read-only upgrade path).
pub const LEGACY_MEQ_NS: &str = "urn:openmath:eq:1";
/// The `xml:space` attribute namespace.
pub const XML_NS: &str = "http://www.w3.org/XML/1998/namespace";

/// Escape text content for XML.
pub fn escape_text(value: &str) -> String {
    let mut out = String::with_capacity(value.len() + 8);
    for ch in value.chars() {
        match ch {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            _ => out.push(ch),
        }
    }
    out
}

/// Escape an attribute value (double-quoted attributes are always written).
pub fn escape_attr(value: &str) -> String {
    let mut out = String::with_capacity(value.len() + 8);
    for ch in value.chars() {
        match ch {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
            '\n' => out.push_str("&#10;"),
            '\r' => out.push_str("&#13;"),
            '\t' => out.push_str("&#9;"),
            _ => out.push(ch),
        }
    }
    out
}

/// Format a point value with at most two decimals and no trailing zeros.
pub fn format_pt(value: f64) -> String {
    if !value.is_finite() {
        return "0".to_string();
    }
    let text = format!("{:.2}", value);
    let trimmed = text.trim_end_matches('0').trim_end_matches('.');
    if trimmed.is_empty() || trimmed == "-0" {
        "0".to_string()
    } else {
        trimmed.to_string()
    }
}

/// Format a point value with at most four decimals and no trailing zeros.
pub fn format_pt4(value: f64) -> String {
    if !value.is_finite() {
        return "0".to_string();
    }
    let text = format!("{:.4}", value);
    let trimmed = text.trim_end_matches('0').trim_end_matches('.');
    if trimmed.is_empty() || trimmed == "-0" {
        "0".to_string()
    } else {
        trimmed.to_string()
    }
}

/// Unescape the predefined XML entities and numeric character references.
pub fn unescape(value: &str) -> String {
    if !value.contains('&') {
        return value.to_string();
    }
    let mut out = String::with_capacity(value.len());
    let bytes = value.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'&' {
            if let Some(end) = value[i..].find(';') {
                let entity = &value[i + 1..i + end];
                let replacement = match entity {
                    "amp" => Some('&'),
                    "lt" => Some('<'),
                    "gt" => Some('>'),
                    "quot" => Some('"'),
                    "apos" => Some('\''),
                    _ => {
                        if let Some(hex) = entity.strip_prefix("#x").or_else(|| entity.strip_prefix("#X")) {
                            u32::from_str_radix(hex, 16).ok().and_then(char::from_u32)
                        } else if let Some(dec) = entity.strip_prefix('#') {
                            dec.parse::<u32>().ok().and_then(char::from_u32)
                        } else {
                            None
                        }
                    }
                };
                if let Some(ch) = replacement {
                    out.push(ch);
                    i += end + 1;
                    continue;
                }
            }
        }
        let ch = value[i..].chars().next().unwrap_or('\u{fffd}');
        out.push(ch);
        i += ch.len_utf8();
    }
    out
}

/// Parse the attributes of one start tag (or a fragment inside a tag).
///
/// The input may start with `<name` and end with `>` or `/>`; both are
/// accepted and ignored. Attribute names keep their prefix (for example
/// `r:id`).
pub fn parse_attrs(tag: &str) -> Vec<(String, String)> {
    let mut out = Vec::new();
    let text = tag.trim_start_matches('<');
    let bytes = text.as_bytes();
    let mut i = 0usize;
    // Skip the element name.
    while i < bytes.len() && !bytes[i].is_ascii_whitespace() && bytes[i] != b'>' && bytes[i] != b'/' {
        i += 1;
    }
    while i < bytes.len() {
        while i < bytes.len() && (bytes[i].is_ascii_whitespace() || bytes[i] == b'/') {
            i += 1;
        }
        if i >= bytes.len() || bytes[i] == b'>' {
            break;
        }
        let name_start = i;
        while i < bytes.len() && bytes[i] != b'=' && !bytes[i].is_ascii_whitespace() && bytes[i] != b'>' {
            i += 1;
        }
        let name = text[name_start..i].to_string();
        while i < bytes.len() && bytes[i].is_ascii_whitespace() {
            i += 1;
        }
        if i >= bytes.len() || bytes[i] != b'=' {
            continue;
        }
        i += 1;
        while i < bytes.len() && bytes[i].is_ascii_whitespace() {
            i += 1;
        }
        if i >= bytes.len() {
            break;
        }
        let quote = bytes[i];
        if quote != b'"' && quote != b'\'' {
            break;
        }
        i += 1;
        let value_start = i;
        while i < bytes.len() && bytes[i] != quote {
            i += 1;
        }
        let raw = &text[value_start..i.min(text.len())];
        if i < bytes.len() {
            i += 1;
        }
        if !name.is_empty() {
            out.push((name, unescape(raw)));
        }
    }
    out
}

/// Look up one attribute by exact name (prefix included).
pub fn attr<'a>(attrs: &'a [(String, String)], name: &str) -> Option<&'a str> {
    attrs.iter().find(|(n, _)| n == name).map(|(_, v)| v.as_str())
}

/// Look up one attribute by local name, ignoring any namespace prefix.
pub fn attr_local<'a>(attrs: &'a [(String, String)], local: &str) -> Option<&'a str> {
    attrs
        .iter()
        .find(|(n, _)| n == local || n.rsplit(':').next() == Some(local))
        .map(|(_, v)| v.as_str())
}

/// Return every start or end tag with the given local name in document order.
///
/// A tag is the text from `<` up to and including the matching `>`. Comments
/// and processing instructions are ignored. The returned slice includes the
/// angle brackets, so callers can tell an opening tag from a closing one.
pub fn find_tags<'a>(xml: &'a str, local: &str) -> Vec<&'a str> {
    let mut out = Vec::new();
    let bytes = xml.as_bytes();
    let mut i = 0usize;
    while i < bytes.len() {
        if bytes[i] != b'<' {
            i += 1;
            continue;
        }
        if xml[i..].starts_with("<!--") {
            match xml[i + 4..].find("-->") {
                Some(end) => i += 4 + end + 3,
                None => break,
            }
            continue;
        }
        if xml[i..].starts_with("<?") {
            match xml[i + 2..].find("?>") {
                Some(end) => i += 2 + end + 2,
                None => break,
            }
            continue;
        }
        let start = i;
        let mut j = i + 1;
        let mut quote: Option<u8> = None;
        while j < bytes.len() {
            let b = bytes[j];
            if let Some(q) = quote {
                if b == q {
                    quote = None;
                }
            } else if b == b'"' || b == b'\'' {
                quote = Some(b);
            } else if b == b'>' {
                break;
            }
            j += 1;
        }
        if j >= bytes.len() {
            break;
        }
        let tag = &xml[start..=j];
        let mut inner = &tag[1..tag.len() - 1];
        if let Some(stripped) = inner.strip_suffix('/') {
            inner = stripped;
        }
        if let Some(stripped) = inner.strip_prefix('/') {
            inner = stripped;
        }
        let name = inner.split(|c: char| c.is_ascii_whitespace()).next().unwrap_or("");
        if local_name(name) == local {
            out.push(tag);
        }
        i = j + 1;
    }
    out
}

/// The local part of a qualified XML name (`w:p` -> `p`).
pub fn local_name(qname: &str) -> &str {
    qname.rsplit(':').next().unwrap_or(qname)
}

/// Whether a start tag is self-closing.
pub fn is_self_closing(tag: &str) -> bool {
    tag.trim_end().ends_with("/>")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn escapes_and_unescapes() {
        assert_eq!(escape_attr("a<b>&\"'"), "a&lt;b&gt;&amp;&quot;'");
        assert_eq!(unescape("a&lt;b&gt;&amp;&quot;&#65;&#x42;"), "a<b>&\"AB");
    }

    #[test]
    fn parses_attributes_with_prefixes() {
        let attrs = parse_attrs(r#"<o:OLEObject Type="Embed" ProgID="Formularly.Equation" r:id="rId7"/>"#);
        assert_eq!(attr(&attrs, "Type"), Some("Embed"));
        assert_eq!(attr(&attrs, "ProgID"), Some("Formularly.Equation"));
        assert_eq!(attr(&attrs, "r:id"), Some("rId7"));
        assert_eq!(attr_local(&attrs, "id"), Some("rId7"));
    }

    #[test]
    fn finds_tags_without_disturbing_quotes() {
        let xml = r#"<w:body><w:p><w:r><w:t>a &gt; b</w:t></w:r></w:p></w:body>"#;
        let tags = find_tags(xml, "w:p");
        // local name is "p"
        let tags2 = find_tags(xml, "p");
        assert_eq!(tags.len(), 0);
        assert_eq!(tags2.len(), 2);
        assert!(tags2[0].starts_with("<w:p>"));
        assert!(tags2[1].starts_with("</w:p>"));
    }

    #[test]
    fn formats_points() {
        assert_eq!(format_pt(96.3), "96.3");
        assert_eq!(format_pt(34.6), "34.6");
        assert_eq!(format_pt(96.0), "96");
        assert_eq!(format_pt(0.0), "0");
    }
}
