//! RTF clipboard flavour for Formularly equations.
//!
//! The equation travels twice: as a picture (`\pict\pngblip` whose PNG carries
//! the payload in its text metadata) and in an ignorable RTF destination
//! `{\*\formularly <base64url>}`.  RTF readers that do not know the
//! destination show the picture; Formularly reads the destination first and
//! falls back to the picture metadata.  Picture goals are in twips
//! (1 pt = 20 twips).

use std::sync::OnceLock;

use regex::Regex;
use serde_json::Value;

use super::b64::{b64url_decode, b64url_encode};
use super::pngmeta;

pub const DESTINATION: &str = "formularly";
const TWIPS_PER_PT: f64 = 20.0;

/// Escape plain text for an RTF document (Unicode through `\uN?`).
pub fn rtf_escape_text(text: &str) -> String {
    let mut out = String::new();
    for ch in text.chars() {
        let code = ch as u32;
        match ch {
            '\\' | '{' | '}' => {
                out.push('\\');
                out.push(ch);
            }
            '\n' => out.push_str("\\line "),
            '\r' => {}
            '\t' => out.push_str("\\tab "),
            c if (32..127).contains(&(c as u32)) => out.push(c),
            _ if code <= 0xFFFF => {
                let signed = if code < 32768 { code as i64 } else { code as i64 - 65536 };
                out.push_str(&format!("\\u{}?", signed));
            }
            _ => {
                let cp = code - 0x10000;
                let hi = 0xD800 + (cp >> 10);
                let lo = 0xDC00 + (cp & 0x3FF);
                out.push_str(&format!("\\u{}?", hi as i64 - 65536));
                out.push_str(&format!("\\u{}?", lo as i64 - 65536));
            }
        }
    }
    out
}

fn wrap_token(token: &str, width: usize) -> String {
    let chars: Vec<char> = token.chars().collect();
    if chars.is_empty() {
        return String::new();
    }
    let mut lines = Vec::new();
    let mut index = 0;
    while index < chars.len() {
        let end = (index + width).min(chars.len());
        lines.push(chars[index..end].iter().collect::<String>());
        index = end;
    }
    lines.join("\r\n")
}

fn ensure_png_payload(png_bytes: Option<&[u8]>, payload_bytes: &[u8]) -> Option<Vec<u8>> {
    let png = png_bytes?;
    if pngmeta::extract_png_payload(png, None).is_none() {
        return pngmeta::attach_png_payload(png, payload_bytes, None).ok();
    }
    Some(png.to_vec())
}

/// Build an RTF document showing the equation and carrying its payload.
pub fn build_rtf(payload: &Value, payload_bytes: &[u8], png_bytes: Option<&[u8]>) -> Vec<u8> {
    let token = b64url_encode(payload_bytes);
    let kind = payload.get("kind").and_then(|v| v.as_str()).unwrap_or("display");
    let size = payload.get("size").filter(|v| v.is_object());
    let metadata = payload.get("metadata").and_then(|v| v.as_object());
    let alt = metadata
        .and_then(|m| m.get("description").or_else(|| m.get("title")))
        .and_then(|v| v.as_str())
        .filter(|s| !s.is_empty())
        .or_else(|| payload.get("latex").and_then(|v| v.as_str()).filter(|s| !s.is_empty()))
        .unwrap_or("Equation")
        .to_string();
    let png = ensure_png_payload(png_bytes, payload_bytes);
    let mut parts: Vec<String> = vec![
        "{\\rtf1\\ansi\\ansicpg1252\\deff0\\uc1".to_string(),
        "{\\fonttbl{\\f0\\fnil\\fcharset0 Cambria Math;}}".to_string(),
        format!("{{\\*\\{} {}}}", DESTINATION, wrap_token(&token, 120)),
    ];
    let para = format!("\\pard\\plain{}", if kind == "display" { "\\qc" } else { "" });
    if let Some(png) = png {
        let (png_w, png_h) = pngmeta::png_dimensions(&png).unwrap_or((0, 0));
        let (goal_w, goal_h) = if let Some(size) = size {
            let width = size.get("width").and_then(|v| v.as_f64()).unwrap_or(0.0);
            let height = size.get("height").and_then(|v| v.as_f64()).unwrap_or(0.0);
            ((width * TWIPS_PER_PT).round() as i64, (height * TWIPS_PER_PT).round() as i64)
        } else {
            ((png_w as f64 * 15.0).round() as i64, (png_h as f64 * 15.0).round() as i64)
        };
        let hexs: String = png.iter().map(|b| format!("{:02x}", b)).collect();
        let lines: Vec<String> = hexs
            .as_bytes()
            .chunks(120)
            .map(|chunk| String::from_utf8_lossy(chunk).into_owned())
            .collect();
        let pict_head = format!(
            "{{\\pict\\pngblip\\picw{}\\pich{}\\picwgoal{}\\pichgoal{}",
            png_w, png_h, goal_w, goal_h
        );
        parts.push(format!("{} {}\r\n{}}}", para, pict_head, lines.join("\r\n")));
    } else {
        parts.push(format!("{} {}", para, rtf_escape_text(&alt)));
    }
    parts.push("}".to_string());
    format!("{}\r\n", parts.join("\r\n")).into_bytes()
}

// ---------------------------------------------------------------------------
// Parsing
// ---------------------------------------------------------------------------

fn decode_rtf_bytes(data: &[u8]) -> String {
    if data.starts_with(&[0xff, 0xfe]) || data.starts_with(&[0xfe, 0xff]) {
        let big_endian = data.starts_with(&[0xfe, 0xff]);
        let mut units = Vec::new();
        for pair in data[2..].chunks_exact(2) {
            units.push(if big_endian {
                u16::from_be_bytes([pair[0], pair[1]])
            } else {
                u16::from_le_bytes([pair[0], pair[1]])
            });
        }
        return String::from_utf16_lossy(&units);
    }
    match String::from_utf8(data.to_vec()) {
        Ok(text) => text,
        Err(_) => data.iter().map(|&b| b as char).collect(),
    }
}

fn cp1252_char(byte: u8) -> char {
    const HIGH: [char; 32] = [
        '\u{20ac}', '\u{fffd}', '\u{201a}', '\u{0192}', '\u{201e}', '\u{2026}', '\u{2020}', '\u{2021}',
        '\u{02c6}', '\u{2030}', '\u{0160}', '\u{2039}', '\u{0152}', '\u{fffd}', '\u{017d}', '\u{fffd}',
        '\u{fffd}', '\u{2018}', '\u{2019}', '\u{201c}', '\u{201d}', '\u{2022}', '\u{2013}', '\u{2014}',
        '\u{02dc}', '\u{2122}', '\u{0161}', '\u{203a}', '\u{0153}', '\u{fffd}', '\u{017e}', '\u{0178}',
    ];
    if byte < 0x80 || byte >= 0xA0 {
        byte as char
    } else {
        HIGH[(byte - 0x80) as usize]
    }
}

fn skip_control(text: &str, i: usize) -> usize {
    let chars: Vec<char> = text.chars().collect();
    let n = chars.len();
    if i + 1 >= n {
        return n;
    }
    let nxt = chars[i + 1];
    if matches!(nxt, '\\' | '{' | '}') {
        return i + 2;
    }
    if nxt == '\'' {
        return (i + 4).min(n);
    }
    if nxt == '\r' || nxt == '\n' {
        let mut j = i + 2;
        if nxt == '\r' && j < n && chars[j] == '\n' {
            j += 1;
        }
        return j;
    }
    if nxt.is_alphabetic() {
        let mut j = i + 2;
        while j < n && chars[j].is_alphabetic() {
            j += 1;
        }
        if j < n && chars[j] == '-' {
            j += 1;
        }
        while j < n && chars[j].is_ascii_digit() {
            j += 1;
        }
        if j < n && chars[j] == ' ' {
            j += 1;
        }
        return j;
    }
    i + 2
}

fn group_end(chars: &[char], start: usize) -> Option<usize> {
    let mut depth = 0i32;
    let mut i = start;
    let n = chars.len();
    while i < n {
        let ch = chars[i];
        if ch == '\\' {
            let text: String = chars[i..].iter().collect();
            i = skip_control(&text, 0) + i;
            continue;
        }
        if ch == '{' {
            depth += 1;
        } else if ch == '}' {
            depth -= 1;
            if depth == 0 {
                return Some(i);
            }
        }
        i += 1;
    }
    None
}

fn group_spans(chars: &[char]) -> Vec<(usize, usize)> {
    let mut spans = Vec::new();
    let mut stack: Vec<usize> = Vec::new();
    let mut i = 0;
    let n = chars.len();
    while i < n {
        let ch = chars[i];
        if ch == '\\' {
            let text: String = chars[i..].iter().collect();
            i = skip_control(&text, 0) + i;
            continue;
        }
        if ch == '{' {
            stack.push(i);
        } else if ch == '}' {
            if let Some(start) = stack.pop() {
                spans.push((start, i));
            }
        }
        i += 1;
    }
    spans
}

fn destination_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"\{\\\*?\\formularly\b\s*").unwrap())
}

fn destination_groups(text: &str) -> Vec<String> {
    let chars: Vec<char> = text.chars().collect();
    let mut out = Vec::new();
    // Work on byte offsets for the regex, converting match boundaries to char indices.
    let mut char_offsets: Vec<usize> = text.char_indices().map(|(i, _)| i).collect();
    char_offsets.push(text.len());
    let byte_to_char = |byte: usize| -> usize {
        match char_offsets.binary_search(&byte) {
            Ok(index) => index,
            Err(index) => index,
        }
    };
    for matched in destination_re().find_iter(text) {
        let start_char = byte_to_char(matched.start());
        let content_start = byte_to_char(matched.end());
        if let Some(end) = group_end(&chars, start_char) {
            out.push(chars[content_start..end].iter().collect());
        }
    }
    out
}

fn decode_token_text(content: &str) -> Option<Vec<u8>> {
    let token: String = content.chars().filter(|c| !c.is_whitespace()).collect();
    if token.is_empty() {
        return None;
    }
    let raw = b64url_decode(&token).ok()?;
    let stripped = raw.strip_prefix(b" \t\r\n").unwrap_or(&raw);
    if stripped.starts_with(b"{") {
        Some(raw)
    } else {
        None
    }
}

fn pict_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"\\pict\b").unwrap())
}

fn pict_bytes(rtf: &str) -> Option<Vec<u8>> {
    let chars: Vec<char> = rtf.chars().collect();
    let spans = group_spans(&chars);
    let hex_re = Regex::new(r"[0-9a-fA-F]+").unwrap();
    let nested_re = Regex::new(r"\{\\\*[^{}]*\}").unwrap();
    let control_re = Regex::new(r"\\[a-zA-Z]+(-?\d+)? ?").unwrap();
    for matched in pict_re().find_iter(rtf) {
        let pos = rtf[..matched.start()].chars().count();
        let mut enclosing: Option<(usize, usize)> = None;
        for &(start, end) in &spans {
            if start < pos && pos < end && enclosing.map(|(s, _)| start > s).unwrap_or(true) {
                enclosing = Some((start, end));
            }
        }
        let Some((start, end)) = enclosing else { continue };
        let body: String = chars[start + 1..end].iter().collect();
        if !Regex::new(r"\\pngblip\b").unwrap().is_match(&body) {
            continue;
        }
        let cleaned = nested_re.replace_all(&body, " ");
        let cleaned = control_re.replace_all(&cleaned, " ");
        let cleaned = cleaned.replace('\\', " ");
        let hexs: String = hex_re.find_iter(&cleaned).map(|m| m.as_str()).collect();
        let hexs = if hexs.len() % 2 == 1 { &hexs[..hexs.len() - 1] } else { hexs.as_str() };
        if hexs.is_empty() {
            continue;
        }
        let mut bytes = Vec::with_capacity(hexs.len() / 2);
        let mut ok = true;
        let hex_bytes = hexs.as_bytes();
        for pair in hex_bytes.chunks_exact(2) {
            match u8::from_str_radix(std::str::from_utf8(pair).unwrap_or("zz"), 16) {
                Ok(value) => bytes.push(value),
                Err(_) => {
                    ok = false;
                    break;
                }
            }
        }
        if ok {
            return Some(bytes);
        }
    }
    None
}

#[derive(Debug, Clone, Default, PartialEq)]
pub struct RtfExtraction {
    pub payload_bytes: Option<Vec<u8>>,
    pub source: Option<String>,
    pub pict_png: Option<Vec<u8>>,
    pub text: String,
}

/// Recover an equation payload from the destination or the picture.
pub fn extract_rtf(data: &[u8]) -> RtfExtraction {
    let text = decode_rtf_bytes(data);
    let mut result = RtfExtraction::default();
    for content in destination_groups(&text) {
        if let Some(payload) = decode_token_text(&content) {
            result.payload_bytes = Some(payload);
            result.source = Some("rtf-destination".into());
            break;
        }
    }
    if let Some(png) = pict_bytes(&text) {
        if result.payload_bytes.is_none() {
            if let Some(payload) = pngmeta::extract_png_payload(&png, None) {
                result.payload_bytes = Some(payload);
                result.source = Some("rtf-png".into());
            }
        }
        result.pict_png = Some(png);
    }
    result
}

pub fn extract_rtf_payload(data: &[u8]) -> Option<Vec<u8>> {
    extract_rtf(data).payload_bytes
}

/// Plain text of an RTF stream, skipping destinations and pictures.
pub fn rtf_to_text(data: &[u8]) -> String {
    let text = decode_rtf_bytes(data);
    let skip_names = [
        "fonttbl", "colortbl", "stylesheet", "info", "pict", "formularly", "listtable",
        "listoverridetable", "rsidtbl", "generator", "xmlnstbl", "themedata",
        "colorschememapping", "latentstyles", "datastoreitem", "object", "objdata",
    ];
    let control_re = Regex::new(r"\\([a-zA-Z]+)(-?[0-9]+)? ?").unwrap();
    let chars: Vec<char> = text.chars().collect();
    let n = chars.len();
    let mut out = String::new();
    let mut stack: Vec<bool> = Vec::new();
    let mut ignorable = false;
    let mut uc = 1usize;
    let mut i = 0usize;
    while i < n {
        let ch = chars[i];
        if ch == '{' {
            stack.push(ignorable);
            let j = i + 1;
            if j < n && chars[j] == '\\' {
                if j + 1 < n && chars[j + 1] == '*' {
                    ignorable = true;
                } else {
                    let rest: String = chars[j..].iter().collect();
                    if let Some(m) = Regex::new(r"\\([a-zA-Z]+)").unwrap().captures(&rest) {
                        if skip_names.contains(&m.get(1).unwrap().as_str().to_lowercase().as_str()) {
                            ignorable = true;
                        }
                    }
                }
            }
            i += 1;
            continue;
        }
        if ch == '}' {
            if let Some(previous) = stack.pop() {
                ignorable = previous;
            }
            i += 1;
            continue;
        }
        if ch == '\\' {
            if i + 1 >= n {
                break;
            }
            let nxt = chars[i + 1];
            if matches!(nxt, '\\' | '{' | '}') {
                if !ignorable {
                    out.push(nxt);
                }
                i += 2;
                continue;
            }
            if nxt == '\'' {
                let hex2: String = chars[i + 2..(i + 4).min(n)].iter().collect();
                match u8::from_str_radix(&hex2, 16) {
                    Ok(byte) => {
                        if !ignorable {
                            out.push(cp1252_char(byte));
                        }
                        i += 4;
                    }
                    Err(_) => i += 2,
                }
                continue;
            }
            if nxt == '\r' || nxt == '\n' {
                i += 2;
                if nxt == '\r' && i < n && chars[i] == '\n' {
                    i += 1;
                }
                continue;
            }
            let rest: String = chars[i..].iter().collect();
            if let Some(caps) = control_re.captures(&rest) {
                let whole = caps.get(0).unwrap().as_str();
                let name = caps.get(1).unwrap().as_str().to_string();
                let param = caps.get(2).map(|m| m.as_str().to_string());
                i += whole.chars().count();
                if name == "u" && param.is_some() {
                    if let Ok(value) = param.unwrap().parse::<i64>() {
                        let code = (value & 0xFFFF) as u32;
                        if !ignorable {
                            if let Some(c) = char::from_u32(code) {
                                out.push(c);
                            } else {
                                out.push('\u{fffd}');
                            }
                        }
                    }
                    let mut skipped = 0usize;
                    while skipped < uc && i < n {
                        if chars[i] == '\\' {
                            let text_rest: String = chars[i..].iter().collect();
                            i += skip_control(&text_rest, 0);
                        } else if chars[i] == '{' || chars[i] == '}' {
                            break;
                        } else {
                            i += 1;
                        }
                        skipped += 1;
                    }
                    continue;
                }
                if name == "par" || name == "line" {
                    if !ignorable {
                        out.push('\n');
                    }
                } else if name == "tab" {
                    if !ignorable {
                        out.push('\t');
                    }
                } else if name == "uc" {
                    if let Some(param) = param {
                        if let Ok(value) = param.parse::<usize>() {
                            uc = value;
                        }
                    }
                }
                continue;
            }
            i += 2;
            continue;
        }
        if ch != '\r' && ch != '\n' && !ignorable {
            out.push(ch);
        }
        i += 1;
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn png_bytes() -> Vec<u8> {
        let mut ihdr = Vec::new();
        ihdr.extend_from_slice(&10u32.to_be_bytes());
        ihdr.extend_from_slice(&4u32.to_be_bytes());
        ihdr.extend_from_slice(&[8, 6, 0, 0, 0]);
        let mut out = pngmeta::PNG_SIGNATURE.to_vec();
        out.extend_from_slice(&pngmeta::make_chunk(b"IHDR", &ihdr).unwrap());
        let mut compress = flate2::write::ZlibEncoder::new(Vec::new(), flate2::Compression::default());
        use std::io::Write;
        compress.write_all(&[0, 0, 0, 0, 0]).unwrap();
        let idat = compress.finish().unwrap();
        out.extend_from_slice(&pngmeta::make_chunk(b"IDAT", &idat).unwrap());
        out.extend_from_slice(&pngmeta::make_chunk(b"IEND", &[]).unwrap());
        out
    }

    #[test]
    fn escape_and_build_round_trip() {
        assert_eq!(rtf_escape_text("a\\b{c}"), "a\\\\b\\{c\\}");
        assert_eq!(rtf_escape_text("x\ny\tz"), "x\\line y\\tab z");
        assert_eq!(rtf_escape_text("é"), "\\u233?");
        assert_eq!(rtf_escape_text("😀"), "\\u-10179?\\u-8704?");
        let payload = json!({"format": "formularly-equation", "version": 1,
                             "id": "eq_1", "rev": 1, "kind": "display", "latex": "x^2",
                             "ast": {"version": 1, "type": "math", "style": "display", "children": []},
                             "size": {"width": 96.3, "height": 34.6, "baseline": 12.0}});
        let payload_bytes = super::super::payload::canonical_json(&payload).unwrap().into_bytes();
        let png = png_bytes();
        let rtf = build_rtf(&payload, &payload_bytes, Some(&png));
        let text = String::from_utf8(rtf.clone()).unwrap();
        assert!(text.starts_with("{\\rtf1\\ansi\\ansicpg1252\\deff0\\uc1\r\n"));
        assert!(text.contains("{\\*\\formularly "));
        assert!(text.contains("\\pard\\plain\\qc"));
        assert!(text.contains("\\pict\\pngblip\\picw10\\pich4\\picwgoal1926\\pichgoal692"));
        let extraction = extract_rtf(&rtf);
        assert_eq!(extraction.payload_bytes.as_deref(), Some(payload_bytes.as_slice()));
        assert_eq!(extraction.source.as_deref(), Some("rtf-destination"));
        let pict = extraction.pict_png.as_ref().unwrap();
        assert!(pngmeta::is_png(pict));
        assert_eq!(pngmeta::extract_png_payload(pict, None).as_deref(), Some(payload_bytes.as_slice()));
        // Without the destination the picture metadata still carries the payload.
        let stripped = Regex::new(r"\{\\\*\\formularly[^}]*\}").unwrap().replace(&text, "").to_string();
        let extraction = extract_rtf(stripped.as_bytes());
        assert_eq!(extraction.source.as_deref(), Some("rtf-png"));
        assert_eq!(extraction.payload_bytes.as_deref(), Some(payload_bytes.as_slice()));
        // Without a picture the alternate text is shown.
        let text_only = build_rtf(&payload, &payload_bytes, None);
        assert!(String::from_utf8(text_only.clone()).unwrap().contains("x^2"));
        assert_eq!(extract_rtf_payload(&text_only).as_deref(), Some(payload_bytes.as_slice()));
    }

    #[test]
    fn rtf_to_text_reads_plain_text() {
        let raw = r"{\rtf1\ansi\deff0{\fonttbl{\f0 Arial;}}Hello \b world\b0!\par Second \'e9 line}";
        let text = rtf_to_text(raw.as_bytes());
        assert_eq!(text, "Hello world!\nSecond é line");
        assert_eq!(rtf_to_text(b"{\\rtf1 \\u233? }"), "é ");
        assert!(rtf_to_text(b"{\\rtf1{\\*\\formularly abc}visible}").contains("visible"));
        assert!(!rtf_to_text(b"{\\rtf1{\\*\\formularly abc}visible}").contains("abc"));
        let utf16: Vec<u8> = [0xff, 0xfe].iter().chain("hi".encode_utf16().flat_map(|u| u.to_le_bytes()).collect::<Vec<u8>>().iter()).copied().collect();
        assert_eq!(rtf_to_text(&utf16), "hi");
    }
}
