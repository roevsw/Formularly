//! Clipboard flavour names and platform clipboard mappings.
//!
//! Canonical flavours are MIME types.  Windows, macOS and X11 each name the
//! same data differently; the helpers here convert a `{flavour: bytes}` map to
//! and from those platform names so an application can talk to the system
//! clipboard without handling the naming rules itself.

use std::collections::BTreeMap;

use super::b64::b64url_encode;

pub const MIME_JSON: &str = "application/x-formularly-equation+json";
pub const MIME_EDITOR_JSON: &str = "application/x-equation-editor+json";
pub const MIME_HTML: &str = "text/html";
pub const MIME_RTF: &str = "text/rtf";
pub const MIME_PNG: &str = "image/png";
pub const MIME_SVG: &str = "image/svg+xml";
pub const MIME_PLAIN: &str = "text/plain";
pub const MIME_LATEX: &str = "application/x-latex";
pub const MIME_DRAG: &str = "application/x-formularly-drag+json";
pub const MIME_MATHML: &str = "application/mathml+xml";
pub const MIME_OMML: &str = "application/x-omml";

/// Order in which incoming flavours are tried: lossless first, then pictures
/// that carry the payload, then text fallbacks.
pub const PRIORITY: [&str; 11] = [
    MIME_JSON,
    MIME_DRAG,
    MIME_HTML,
    MIME_RTF,
    MIME_SVG,
    MIME_PNG,
    MIME_EDITOR_JSON,
    MIME_OMML,
    MIME_MATHML,
    MIME_LATEX,
    MIME_PLAIN,
];

pub fn windows_format_name(canonical: &str) -> Option<&'static str> {
    match canonical {
        MIME_JSON => Some("Formularly Equation"),
        MIME_EDITOR_JSON => Some("application/x-equation-editor+json"),
        MIME_HTML => Some("HTML Format"),
        MIME_RTF => Some("Rich Text Format"),
        MIME_PNG => Some("PNG"),
        MIME_SVG => Some("image/svg+xml"),
        MIME_PLAIN => Some("Unicode Text"),
        MIME_LATEX => Some("application/x-latex"),
        MIME_DRAG => Some("Formularly Drag"),
        MIME_MATHML => Some("application/mathml+xml"),
        MIME_OMML => Some("application/x-omml"),
        _ => None,
    }
}

pub fn macos_pasteboard_type(canonical: &str) -> Option<&'static str> {
    match canonical {
        MIME_JSON => Some("org.formularly.equation"),
        MIME_EDITOR_JSON => Some("application/x-equation-editor+json"),
        MIME_HTML => Some("public.html"),
        MIME_RTF => Some("public.rtf"),
        MIME_PNG => Some("public.png"),
        MIME_SVG => Some("public.svg-image"),
        MIME_PLAIN => Some("public.utf8-plain-text"),
        MIME_LATEX => Some("org.formularly.latex"),
        MIME_DRAG => Some("org.formularly.equation-drag"),
        MIME_MATHML => Some("public.mathml"),
        _ => None,
    }
}

fn alias(name: &str) -> Option<&'static str> {
    match name {
        "html format" | "toolkit_html" | "public.html" => Some(MIME_HTML),
        "rich text format" | "application/rtf" | "public.rtf" => Some(MIME_RTF),
        "formularly equation"
        | "org.formularly.equation"
        | "application/x-formularly-equation"
        | "application/x-formularly-equation+json" => Some(MIME_JSON),
        "public.png" => Some(MIME_PNG),
        "public.svg-image" | "public.svg" => Some(MIME_SVG),
        "public.utf8-plain-text"
        | "public.plain-text"
        | "utf8_string"
        | "string"
        | "cf_unicode_text"
        | "unicode text" => Some(MIME_PLAIN),
        "formularly drag" | "org.formularly.equation-drag" => Some(MIME_DRAG),
        "public.mathml" => Some(MIME_MATHML),
        "org.formularly.latex" | "application/x-formularly-latex" => Some(MIME_LATEX),
        _ => None,
    }
}

/// Canonical MIME flavour for a platform name, or a cleaned lower-case name.
pub fn normalise_flavour_name(name: &str) -> String {
    let base = name.split(';').next().unwrap_or("").trim().to_lowercase();
    if base.is_empty() {
        return String::new();
    }
    if let Some(canonical) = alias(&base) {
        return canonical.to_string();
    }
    for canonical in [
        MIME_JSON, MIME_EDITOR_JSON, MIME_HTML, MIME_RTF, MIME_PNG, MIME_SVG, MIME_PLAIN,
        MIME_LATEX, MIME_DRAG, MIME_MATHML, MIME_OMML,
    ] {
        if let Some(platform) = windows_format_name(canonical) {
            if base == platform.to_lowercase() {
                return canonical.to_string();
            }
        }
        if let Some(platform) = macos_pasteboard_type(canonical) {
            if base == platform.to_lowercase() {
                return canonical.to_string();
            }
        }
    }
    base
}

pub fn is_utf16_name(name: &str) -> bool {
    let base = name.split(';').next().unwrap_or("").trim().to_lowercase();
    base == "unicode text" || base == "cf_unicode_text"
}

pub fn flavour_rank(name: &str) -> usize {
    let canonical = normalise_flavour_name(name);
    PRIORITY
        .iter()
        .position(|item| *item == canonical)
        .unwrap_or(PRIORITY.len())
}

/// Return the flavours ordered by priority (stable by name).
pub fn sort_flavours(flavours: &BTreeMap<String, Vec<u8>>) -> Vec<(String, Vec<u8>)> {
    let mut items: Vec<(String, Vec<u8>)> = flavours.iter().map(|(k, v)| (k.clone(), v.clone())).collect();
    items.sort_by(|a, b| (flavour_rank(&a.0), a.0.clone()).cmp(&(flavour_rank(&b.0), b.0.clone())));
    items
}

// ---------------------------------------------------------------------------
// CF_HTML (Windows "HTML Format")
// ---------------------------------------------------------------------------

const START_MARKER: &str = "<!--StartFragment-->";
const END_MARKER: &str = "<!--EndFragment-->";

fn cf_header(offsets: (usize, usize, usize, usize), source_url: Option<&str>) -> Vec<u8> {
    let (start_html, end_html, start_frag, end_frag) = offsets;
    let mut lines = vec![
        "Version:0.9".to_string(),
        format!("StartHTML:{:010}", start_html),
        format!("EndHTML:{:010}", end_html),
        format!("StartFragment:{:010}", start_frag),
        format!("EndFragment:{:010}", end_frag),
    ];
    if let Some(url) = source_url {
        let clean: String = url.chars().filter(|c| *c != '\r' && *c != '\n').collect();
        lines.push(format!("SourceURL:{}", clean));
    }
    let mut out = lines.join("\r\n").into_bytes();
    out.extend_from_slice(b"\r\n");
    out
}

/// Wrap an HTML document in the Windows `HTML Format` header.
pub fn build_cf_html(html_doc: &str, source_url: Option<&str>) -> Vec<u8> {
    let body = html_doc.as_bytes();
    let find = |needle: &[u8]| body.windows(needle.len()).position(|w| w == needle);
    let si = find(START_MARKER.as_bytes());
    let ei = find(END_MARKER.as_bytes());
    let (frag_start, frag_end) = match (si, ei) {
        (Some(s), Some(e)) if e > s => (s + START_MARKER.len(), e),
        _ => (0, body.len()),
    };
    let html_start = find(b"<html").unwrap_or(0);
    let html_end = match body.windows(7).rposition(|w| w == b"</html>") {
        Some(index) => index + 7,
        None => body.len(),
    };
    let base = cf_header((0, 0, 0, 0), source_url).len();
    let header = cf_header((base + html_start, base + html_end, base + frag_start, base + frag_end), source_url);
    let mut out = header;
    out.extend_from_slice(body);
    out
}

/// Read the HTML out of a CF_HTML payload; plain HTML passes through.
pub fn parse_cf_html(data: &[u8], fragment: bool) -> String {
    let raw = if data.starts_with(&[0xff, 0xfe]) || data.starts_with(&[0xfe, 0xff]) {
        let big_endian = data.starts_with(&[0xfe, 0xff]);
        let mut units = Vec::new();
        for pair in data[2..].chunks_exact(2) {
            units.push(if big_endian {
                u16::from_be_bytes([pair[0], pair[1]])
            } else {
                u16::from_le_bytes([pair[0], pair[1]])
            });
        }
        String::from_utf16_lossy(&units).into_bytes()
    } else {
        data.strip_prefix(&[0xef, 0xbb, 0xbf]).unwrap_or(data).to_vec()
    };
    let text = String::from_utf8_lossy(&raw).into_owned();
    if !text.trim_start().starts_with("Version:") || !text.chars().take(512).collect::<String>().contains("StartHTML:") {
        return text;
    }
    let mut fields: BTreeMap<String, String> = BTreeMap::new();
    let mut pos = 0usize;
    while pos < raw.len() {
        let Some(newline_rel) = raw[pos..].iter().position(|&b| b == b'\n') else { break };
        let newline = pos + newline_rel;
        let line = &raw[pos..newline];
        let line = line.strip_suffix(b"\r").unwrap_or(line);
        let Some(colon) = line.iter().position(|&b| b == b':') else { break };
        let name = String::from_utf8_lossy(&line[..colon]).trim().to_string();
        let value = String::from_utf8_lossy(&line[colon + 1..]).trim().to_string();
        if ![
            "Version", "StartHTML", "EndHTML", "StartFragment", "EndFragment", "SourceURL",
            "StartSelection", "EndSelection",
        ]
        .contains(&name.as_str())
        {
            break;
        }
        fields.insert(name, value);
        pos = newline + 1;
        if fields.len() > 12 {
            break;
        }
    }
    let num = |name: &str| -> Option<usize> { fields.get(name).and_then(|v| v.parse().ok()) };
    let start_frag = num("StartFragment");
    let end_frag = num("EndFragment");
    let start_html = num("StartHTML");
    let end_html = num("EndHTML");
    let chunk: Vec<u8> = if fragment {
        match (start_frag, end_frag) {
            (Some(s), Some(e)) if s <= e && e <= raw.len() => raw[s..e].to_vec(),
            _ => match (start_html, end_html) {
                (Some(s), Some(e)) if s <= e && e <= raw.len() => raw[s..e].to_vec(),
                _ => raw[pos..].to_vec(),
            },
        }
    } else {
        match (start_html, end_html) {
            (Some(s), Some(e)) if s <= e && e <= raw.len() => raw[s..e].to_vec(),
            _ => raw[pos..].to_vec(),
        }
    };
    let mut out = String::from_utf8_lossy(&chunk).into_owned();
    if fragment {
        out = out.replace(START_MARKER, "").replace(END_MARKER, "");
    }
    out
}

// ---------------------------------------------------------------------------
// Windows
// ---------------------------------------------------------------------------

/// Rename canonical flavours to Windows clipboard format names.
pub fn to_windows_clipboard(flavours: &BTreeMap<String, Vec<u8>>, ensure_cf_html: bool) -> BTreeMap<String, Vec<u8>> {
    let mut out = BTreeMap::new();
    for (name, value) in flavours {
        let canonical = normalise_flavour_name(name);
        let mut data = value.clone();
        let win_name = windows_format_name(&canonical).map(|s| s.to_string()).unwrap_or_else(|| name.clone());
        if canonical == MIME_PLAIN {
            let text = String::from_utf8_lossy(&data).into_owned();
            let mut encoded: Vec<u8> = text.encode_utf16().flat_map(|u| u.to_le_bytes()).collect();
            encoded.extend_from_slice(&[0, 0]);
            data = encoded;
        } else if canonical == MIME_HTML && ensure_cf_html && !data.trim_ascii_start().starts_with(b"Version:") {
            let text = String::from_utf8_lossy(&data).into_owned();
            data = build_cf_html(&text, None);
        }
        out.insert(win_name, data);
    }
    out
}

/// Convert Windows clipboard format names back to canonical MIME flavours.
pub fn from_windows_clipboard(formats: &BTreeMap<String, Vec<u8>>) -> BTreeMap<String, Vec<u8>> {
    let mut out = BTreeMap::new();
    for (name, value) in formats {
        let (canonical, data) = if is_utf16_name(name) {
            let raw = value.strip_prefix(&[0xff, 0xfe]).unwrap_or(value);
            let even = &raw[..raw.len() - (raw.len() % 2)];
            let mut units = Vec::new();
            for pair in even.chunks_exact(2) {
                units.push(u16::from_le_bytes([pair[0], pair[1]]));
            }
            let text = String::from_utf16_lossy(&units);
            let text = text.trim_end_matches('\0');
            (MIME_PLAIN.to_string(), text.as_bytes().to_vec())
        } else {
            (normalise_flavour_name(name), value.clone())
        };
        out.entry(canonical).or_insert(data);
    }
    out
}

// ---------------------------------------------------------------------------
// macOS
// ---------------------------------------------------------------------------

pub fn to_macos_pasteboard(flavours: &BTreeMap<String, Vec<u8>>) -> BTreeMap<String, Vec<u8>> {
    let mut out = BTreeMap::new();
    for (name, value) in flavours {
        let canonical = normalise_flavour_name(name);
        let key = macos_pasteboard_type(&canonical).map(|s| s.to_string()).unwrap_or_else(|| name.clone());
        out.insert(key, value.clone());
    }
    out
}

pub fn from_macos_pasteboard(types: &BTreeMap<String, Vec<u8>>) -> BTreeMap<String, Vec<u8>> {
    let mut out = BTreeMap::new();
    for (name, value) in types {
        let canonical = normalise_flavour_name(name);
        out.entry(canonical).or_insert_with(|| value.clone());
    }
    out
}

// ---------------------------------------------------------------------------
// Linux / X11 and the web
// ---------------------------------------------------------------------------

pub fn to_linux_targets(flavours: &BTreeMap<String, Vec<u8>>, legacy_text: bool) -> BTreeMap<String, Vec<u8>> {
    let mut out: BTreeMap<String, Vec<u8>> = BTreeMap::new();
    for (name, value) in flavours {
        let canonical = normalise_flavour_name(name);
        out.insert(canonical, value.clone());
    }
    if legacy_text {
        if let Some(plain) = out.get(MIME_PLAIN).cloned() {
            out.entry("UTF8_STRING".to_string()).or_insert(plain);
        }
    }
    out
}

pub fn from_linux_targets(targets: &BTreeMap<String, Vec<u8>>) -> BTreeMap<String, Vec<u8>> {
    let mut out = BTreeMap::new();
    for (name, value) in targets {
        let canonical = normalise_flavour_name(name);
        out.entry(canonical).or_insert_with(|| value.clone());
    }
    out
}

pub fn to_web_datatransfer(flavours: &BTreeMap<String, Vec<u8>>) -> BTreeMap<String, Vec<u8>> {
    let mut out = BTreeMap::new();
    for (name, value) in flavours {
        let canonical = normalise_flavour_name(name);
        let mut data = value.clone();
        if canonical == MIME_HTML && data.trim_ascii_start().starts_with(b"Version:") {
            data = parse_cf_html(&data, false).into_bytes();
        }
        out.insert(canonical, data);
    }
    out
}

/// Dispatch on `system`: windows, macos, linux/x11 or web/browser.
pub fn to_platform(
    flavours: &BTreeMap<String, Vec<u8>>,
    system: &str,
    ensure_cf_html: bool,
    legacy_text: bool,
) -> Result<BTreeMap<String, Vec<u8>>, String> {
    match system.to_lowercase().as_str() {
        "windows" | "win32" => Ok(to_windows_clipboard(flavours, ensure_cf_html)),
        "macos" | "darwin" | "mac" => Ok(to_macos_pasteboard(flavours)),
        "linux" | "x11" | "wayland" => Ok(to_linux_targets(flavours, legacy_text)),
        "web" | "browser" | "html5" | "" => Ok(to_web_datatransfer(flavours)),
        other => Err(format!("unknown clipboard system {:?}", other)),
    }
}

pub fn from_platform(formats: &BTreeMap<String, Vec<u8>>, system: &str) -> Result<BTreeMap<String, Vec<u8>>, String> {
    match system.to_lowercase().as_str() {
        "windows" | "win32" => Ok(from_windows_clipboard(formats)),
        "macos" | "darwin" | "mac" => Ok(from_macos_pasteboard(formats)),
        "linux" | "x11" | "wayland" => Ok(from_linux_targets(formats)),
        "web" | "browser" | "html5" | "" => {
            let mut out = BTreeMap::new();
            for (name, value) in formats {
                let canonical = normalise_flavour_name(name);
                out.entry(canonical).or_insert_with(|| value.clone());
            }
            Ok(out)
        }
        other => Err(format!("unknown clipboard system {:?}", other)),
    }
}

#[allow(dead_code)]
pub fn encode_token(data: &[u8]) -> String {
    b64url_encode(data)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn flavours() -> BTreeMap<String, Vec<u8>> {
        let mut map = BTreeMap::new();
        map.insert(MIME_JSON.to_string(), b"json".to_vec());
        map.insert(MIME_HTML.to_string(), b"<p>x</p>".to_vec());
        map.insert(MIME_RTF.to_string(), b"{\\rtf1}".to_vec());
        map.insert(MIME_PNG.to_string(), b"PNG".to_vec());
        map.insert(MIME_PLAIN.to_string(), "x²".as_bytes().to_vec());
        map
    }

    #[test]
    fn aliases_and_priority() {
        let cases = [
            ("HTML Format", MIME_HTML),
            ("html format", MIME_HTML),
            ("Rich Text Format", MIME_RTF),
            ("application/rtf", MIME_RTF),
            ("Unicode Text", MIME_PLAIN),
            ("Formularly Equation", MIME_JSON),
            ("org.formularly.equation", MIME_JSON),
            ("public.html", MIME_HTML),
            ("public.rtf", MIME_RTF),
            ("public.png", MIME_PNG),
            ("public.svg-image", MIME_SVG),
            ("public.utf8-plain-text", MIME_PLAIN),
            ("UTF8_STRING", MIME_PLAIN),
            ("text/html; charset=utf-8", MIME_HTML),
            ("application/x-formularly-equation", MIME_JSON),
        ];
        for (name, expected) in cases {
            assert_eq!(normalise_flavour_name(name), expected, "{}", name);
        }
        let mut shuffled = BTreeMap::new();
        shuffled.insert(MIME_PLAIN.to_string(), b"p".to_vec());
        shuffled.insert(MIME_PNG.to_string(), b"i".to_vec());
        shuffled.insert(MIME_JSON.to_string(), b"j".to_vec());
        shuffled.insert(MIME_HTML.to_string(), b"h".to_vec());
        let ordered: Vec<String> = sort_flavours(&shuffled).into_iter().map(|(k, _)| k).collect();
        assert_eq!(ordered, vec![MIME_JSON, MIME_HTML, MIME_PNG, MIME_PLAIN]);
        assert_eq!(flavour_rank(MIME_JSON), 0);
        assert!(flavour_rank("x-custom") > flavour_rank(MIME_PLAIN));
    }

    #[test]
    fn windows_names_utf16_and_round_trip() {
        let map = flavours();
        let win = to_windows_clipboard(&map, true);
        assert_eq!(win["Formularly Equation"], b"json");
        assert!(win["HTML Format"].starts_with(b"Version:0.9"));
        assert_eq!(win["Rich Text Format"], b"{\\rtf1}");
        assert_eq!(win["PNG"], b"PNG");
        let text = win["Unicode Text"].clone();
        let units: Vec<u16> = text.chunks_exact(2).map(|p| u16::from_le_bytes([p[0], p[1]])).collect();
        let decoded = String::from_utf16(&units).unwrap().trim_end_matches('\0').to_string();
        assert_eq!(decoded, "x²");
        let back = from_windows_clipboard(&win);
        let plain = back[MIME_PLAIN].clone();
        assert_eq!(String::from_utf8(plain).unwrap(), "x²");
        assert!(back.contains_key(MIME_HTML));
        // Referring to a Windows name without a platform works too.
        assert_eq!(normalise_flavour_name("Formularly Equation"), MIME_JSON);
        // Plain HTML is wrapped and unwrapped losslessly.
        let raw = "<p>hello</p>".as_bytes().to_vec();
        let mut only_html = BTreeMap::new();
        only_html.insert(MIME_HTML.to_string(), raw.clone());
        let wrapped = to_windows_clipboard(&only_html, true);
        assert_eq!(parse_cf_html(&wrapped["HTML Format"], true), "<p>hello</p>");
        let mut wrapped_map = BTreeMap::new();
        wrapped_map.insert("HTML Format".to_string(), wrapped["HTML Format"].clone());
        let web = to_web_datatransfer(&wrapped_map);
        assert_eq!(web[MIME_HTML], raw);
    }

    #[test]
    fn macos_linux_and_unknown_system() {
        let map = flavours();
        let mac = to_macos_pasteboard(&map);
        assert_eq!(mac["org.formularly.equation"], b"json");
        assert_eq!(mac["public.html"], b"<p>x</p>");
        let back = from_macos_pasteboard(&mac);
        assert_eq!(back[MIME_JSON], b"json");
        let linux = to_linux_targets(&map, true);
        assert_eq!(linux["UTF8_STRING"], "x²".as_bytes());
        assert_eq!(linux[MIME_JSON], b"json");
        let back = from_linux_targets(&linux);
        assert_eq!(back[MIME_PNG], b"PNG");
        assert!(to_platform(&map, "windows", true, true).unwrap().contains_key("Formularly Equation"));
        assert!(to_platform(&map, "macos", true, true).unwrap().contains_key("org.formularly.equation"));
        assert!(to_platform(&map, "linux", true, true).unwrap().contains_key("UTF8_STRING"));
        assert!(to_platform(&map, "web", true, true).unwrap().contains_key(MIME_JSON));
        assert!(to_platform(&map, "beos", true, true).is_err());
        assert!(from_platform(&map, "beos").is_err());
    }
}
