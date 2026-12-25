//! PNG text-chunk metadata for Formularly equation pictures.
//!
//! A PNG is a sequence of length/type/data/CRC chunks.  The equation payload
//! travels in an `iTXt` chunk whose keyword is `Formularly`; the text is the
//! base64url form of the canonical payload JSON, stored uncompressed so every
//! language writes identical bytes (compressed iTXt/zTXt chunks are read too).
//! Only chunk framing is touched: `IDAT` and every other chunk stay byte for
//! byte the same, so the image is untouched and the result is deterministic.

use std::io::Read;

use serde_json::{json, Value};

use super::b64::{b64url_decode, b64url_encode};

pub const PNG_SIGNATURE: [u8; 8] = [0x89, b'P', b'N', b'G', 0x0d, 0x0a, 0x1a, 0x0a];
pub const DEFAULT_KEYWORD: &str = "Formularly";
const KEYWORD_MATCHES: [&str; 4] = ["formularly", "formularly equation", "formularly-equation", "formularly.equation"];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Chunk {
    pub ctype: Vec<u8>,
    pub data: Vec<u8>,
    pub raw: Vec<u8>,
    pub offset: usize,
}

pub fn is_png(data: &[u8]) -> bool {
    data.len() >= 8 && data[..8] == PNG_SIGNATURE
}

/// Split a PNG stream into chunks, checking framing and CRCs.
pub fn parse_chunks(data: &[u8], verify_crc: bool) -> Result<Vec<Chunk>, String> {
    if data.len() < 8 || data[..8] != PNG_SIGNATURE {
        return Err("missing PNG signature".to_string());
    }
    let mut chunks = Vec::new();
    let mut pos = 8usize;
    let total = data.len();
    while pos < total {
        if pos + 12 > total {
            return Err(format!("truncated PNG chunk header at byte {}", pos));
        }
        let length = u32::from_be_bytes([data[pos], data[pos + 1], data[pos + 2], data[pos + 3]]) as usize;
        let ctype = data[pos + 4..pos + 8].to_vec();
        let end = pos + 12 + length;
        if end > total {
            return Err(format!("truncated PNG chunk {:?}", String::from_utf8_lossy(&ctype)));
        }
        let payload = data[pos + 8..pos + 8 + length].to_vec();
        let crc_stored = u32::from_be_bytes([
            data[pos + 8 + length],
            data[pos + 9 + length],
            data[pos + 10 + length],
            data[pos + 11 + length],
        ]);
        if verify_crc {
            let mut hasher = crc32fast::Hasher::new();
            hasher.update(&ctype);
            hasher.update(&payload);
            if hasher.finalize() != crc_stored {
                return Err(format!("CRC mismatch in PNG chunk {:?}", String::from_utf8_lossy(&ctype)));
            }
        }
        chunks.push(Chunk { ctype: ctype.clone(), data: payload, raw: data[pos..end].to_vec(), offset: pos });
        pos = end;
        if ctype == b"IEND" {
            break;
        }
    }
    if chunks.is_empty() || chunks[0].ctype != b"IHDR" || chunks[0].data.len() != 13 {
        return Err("PNG does not start with a valid IHDR chunk".to_string());
    }
    if chunks.last().unwrap().ctype != b"IEND" {
        return Err("PNG has no IEND chunk".to_string());
    }
    Ok(chunks)
}

pub fn make_chunk(ctype: &[u8], data: &[u8]) -> Result<Vec<u8>, String> {
    if ctype.len() != 4 {
        return Err("PNG chunk type must be four bytes".to_string());
    }
    let mut hasher = crc32fast::Hasher::new();
    hasher.update(ctype);
    hasher.update(data);
    let crc = hasher.finalize();
    let mut out = Vec::with_capacity(12 + data.len());
    out.extend_from_slice(&(data.len() as u32).to_be_bytes());
    out.extend_from_slice(ctype);
    out.extend_from_slice(data);
    out.extend_from_slice(&crc.to_be_bytes());
    Ok(out)
}

/// Return `(width, height)` in pixels from IHDR.
pub fn png_dimensions(data: &[u8]) -> Result<(u32, u32), String> {
    let chunks = parse_chunks(data, false)?;
    let ihdr = &chunks[0].data;
    let width = u32::from_be_bytes([ihdr[0], ihdr[1], ihdr[2], ihdr[3]]);
    let height = u32::from_be_bytes([ihdr[4], ihdr[5], ihdr[6], ihdr[7]]);
    Ok((width, height))
}

fn encode_itxt(keyword: &str, text: &[u8]) -> Result<Vec<u8>, String> {
    let kw = keyword.as_bytes();
    if kw.is_empty() || kw.len() > 79 || !keyword.is_ascii() {
        return Err("PNG keyword must be 1-79 Latin-1 characters".to_string());
    }
    let mut out = Vec::with_capacity(kw.len() + 5 + text.len());
    out.extend_from_slice(kw);
    out.push(0);
    out.extend_from_slice(&[0, 0]);
    out.push(0);
    out.push(0);
    out.extend_from_slice(text);
    Ok(out)
}

fn decompress_zlib(data: &[u8]) -> Result<Vec<u8>, String> {
    let mut decoder = flate2::read::ZlibDecoder::new(data);
    let mut out = Vec::new();
    decoder.read_to_end(&mut out).map_err(|err| format!("zlib error: {}", err))?;
    Ok(out)
}

fn decode_text_chunk(ctype: &[u8], data: &[u8]) -> Result<(String, Vec<u8>), String> {
    let sep = data
        .iter()
        .position(|&b| b == 0)
        .ok_or_else(|| format!("malformed {} chunk (no keyword separator)", String::from_utf8_lossy(ctype)))?;
    let keyword: String = data[..sep].iter().map(|&b| b as char).collect();
    let rest = &data[sep + 1..];
    if ctype == b"tEXt" {
        return Ok((keyword, rest.to_vec()));
    }
    if ctype == b"zTXt" {
        if rest.is_empty() {
            return Err("malformed zTXt chunk".to_string());
        }
        let text = decompress_zlib(&rest[1..]).map_err(|_| "corrupt zTXt chunk".to_string())?;
        return Ok((keyword, text));
    }
    if rest.len() < 2 {
        return Err("malformed iTXt chunk".to_string());
    }
    let flag = rest[0];
    let rest = &rest[2..];
    let lang_end = rest
        .iter()
        .position(|&b| b == 0)
        .ok_or_else(|| "malformed iTXt chunk (language tag)".to_string())?;
    let rest = &rest[lang_end + 1..];
    let trans_end = rest
        .iter()
        .position(|&b| b == 0)
        .ok_or_else(|| "malformed iTXt chunk (translated keyword)".to_string())?;
    let mut text = rest[trans_end + 1..].to_vec();
    if flag == 1 {
        text = decompress_zlib(&text).map_err(|_| "corrupt iTXt chunk".to_string())?;
    }
    Ok((keyword, text))
}

fn is_our_keyword(keyword: &str, keyword_filter: Option<&str>) -> bool {
    let low = keyword.trim().to_lowercase();
    if let Some(filter) = keyword_filter {
        return low == filter.trim().to_lowercase();
    }
    KEYWORD_MATCHES.iter().any(|candidate| {
        low == *candidate || low.starts_with(&format!("{} ", candidate)) || low.starts_with(&format!("{}/", candidate))
    })
}

/// Every text chunk in the stream as `(keyword, text_bytes)`.
pub fn png_text_chunks(data: &[u8], verify_crc: bool) -> Result<Vec<(String, Vec<u8>)>, String> {
    let mut out = Vec::new();
    for chunk in parse_chunks(data, verify_crc)? {
        if chunk.ctype == b"tEXt" || chunk.ctype == b"zTXt" || chunk.ctype == b"iTXt" {
            out.push(decode_text_chunk(&chunk.ctype, &chunk.data)?);
        }
    }
    Ok(out)
}

/// Return a copy of `png` carrying `payload_json` in an iTXt chunk.
pub fn attach_png_payload(png: &[u8], payload_json: &[u8], keyword: Option<&str>) -> Result<Vec<u8>, String> {
    let keyword = keyword.unwrap_or(DEFAULT_KEYWORD);
    let chunks = parse_chunks(png, true)?;
    let text = b64url_encode(payload_json);
    let new_chunk = make_chunk(b"iTXt", &encode_itxt(keyword, text.as_bytes())?)?;
    let mut out = Vec::new();
    out.extend_from_slice(&PNG_SIGNATURE);
    out.extend_from_slice(&chunks[0].raw);
    out.extend_from_slice(&new_chunk);
    for chunk in &chunks[1..] {
        if chunk.ctype == b"tEXt" || chunk.ctype == b"zTXt" || chunk.ctype == b"iTXt" {
            match decode_text_chunk(&chunk.ctype, &chunk.data) {
                Ok((kw, _)) => {
                    if is_our_keyword(&kw, Some(keyword)) {
                        continue;
                    }
                }
                Err(_) => {
                    out.extend_from_slice(&chunk.raw);
                    continue;
                }
            }
        }
        out.extend_from_slice(&chunk.raw);
    }
    Ok(out)
}

fn decode_payload_text(text: &[u8]) -> Option<Vec<u8>> {
    let raw = text.trim_ascii();
    if raw.is_empty() {
        return None;
    }
    if raw.starts_with(b"{") {
        return Some(raw.to_vec());
    }
    let ascii = std::str::from_utf8(raw).ok()?;
    let decoded = b64url_decode(ascii).ok()?;
    if decoded.is_empty() {
        None
    } else {
        Some(decoded)
    }
}

/// Recover the payload JSON bytes from a PNG, or `None` when absent.
pub fn extract_png_payload(png: &[u8], keyword: Option<&str>) -> Option<Vec<u8>> {
    let chunks = parse_chunks(png, true).ok()?;
    for chunk in &chunks {
        if chunk.ctype != b"tEXt" && chunk.ctype != b"zTXt" && chunk.ctype != b"iTXt" {
            continue;
        }
        let Ok((kw, text)) = decode_text_chunk(&chunk.ctype, &chunk.data) else { continue };
        let filter = keyword.unwrap_or(DEFAULT_KEYWORD);
        let matches = if keyword.is_some() {
            is_our_keyword(&kw, Some(filter))
        } else {
            is_our_keyword(&kw, None)
        };
        if !matches {
            continue;
        }
        if let Some(data) = decode_payload_text(&text) {
            return Some(data);
        }
    }
    None
}

pub fn has_png_payload(png: &[u8]) -> bool {
    extract_png_payload(png, None).is_some()
}

/// Remove Formularly text chunks, leaving the picture unchanged.
pub fn strip_png_payload(png: &[u8], keyword: Option<&str>) -> Result<Vec<u8>, String> {
    let keyword = keyword.unwrap_or(DEFAULT_KEYWORD);
    let chunks = parse_chunks(png, true)?;
    let mut out = Vec::new();
    out.extend_from_slice(&PNG_SIGNATURE);
    out.extend_from_slice(&chunks[0].raw);
    for chunk in &chunks[1..] {
        if chunk.ctype == b"tEXt" || chunk.ctype == b"zTXt" || chunk.ctype == b"iTXt" {
            match decode_text_chunk(&chunk.ctype, &chunk.data) {
                Ok((kw, _)) => {
                    if is_our_keyword(&kw, Some(keyword)) {
                        continue;
                    }
                }
                Err(_) => {
                    out.extend_from_slice(&chunk.raw);
                    continue;
                }
            }
        }
        out.extend_from_slice(&chunk.raw);
    }
    Ok(out)
}

/// Summary of the IHDR fields and text keywords, for inspection output.
pub fn png_info(data: &[u8]) -> Result<Value, String> {
    let chunks = parse_chunks(data, false)?;
    let ihdr = &chunks[0].data;
    let width = u32::from_be_bytes([ihdr[0], ihdr[1], ihdr[2], ihdr[3]]);
    let height = u32::from_be_bytes([ihdr[4], ihdr[5], ihdr[6], ihdr[7]]);
    let mut keywords = Vec::new();
    for chunk in &chunks {
        if chunk.ctype == b"tEXt" || chunk.ctype == b"zTXt" || chunk.ctype == b"iTXt" {
            if let Ok((kw, _)) = decode_text_chunk(&chunk.ctype, &chunk.data) {
                keywords.push(kw);
            }
        }
    }
    Ok(json!({
        "width": width,
        "height": height,
        "bit_depth": ihdr[8],
        "colour_type": ihdr[9],
        "compression": ihdr[10],
        "filter": ihdr[11],
        "interlace": ihdr[12],
        "text_keywords": keywords,
        "chunks": chunks.iter().map(|c| String::from_utf8_lossy(&c.ctype).into_owned()).collect::<Vec<_>>(),
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn png_chunk(ctype: &[u8], data: &[u8]) -> Vec<u8> {
        make_chunk(ctype, data).unwrap()
    }

    fn base_png() -> Vec<u8> {
        let mut ihdr = Vec::new();
        ihdr.extend_from_slice(&37u32.to_be_bytes());
        ihdr.extend_from_slice(&19u32.to_be_bytes());
        ihdr.extend_from_slice(&[8, 6, 0, 0, 0]);
        let mut out = PNG_SIGNATURE.to_vec();
        out.extend_from_slice(&png_chunk(b"IHDR", &ihdr));
        let mut compress = flate2::write::ZlibEncoder::new(Vec::new(), flate2::Compression::default());
        use std::io::Write;
        compress.write_all(&[0, 0, 0, 0, 0]).unwrap();
        let idat = compress.finish().unwrap();
        out.extend_from_slice(&png_chunk(b"IDAT", &idat));
        out.extend_from_slice(&png_chunk(b"IEND", &[]));
        out
    }

    #[test]
    fn attach_extract_strip_round_trip() {
        let png = base_png();
        assert!(!has_png_payload(&png));
        assert!(extract_png_payload(&png, None).is_none());
        let payload = br#"{"format":"formularly-equation","version":1}"#.to_vec();
        let attached = attach_png_payload(&png, &payload, None).unwrap();
        assert_eq!(extract_png_payload(&attached, None).unwrap(), payload);
        assert!(has_png_payload(&attached));
        // The picture chunks other than the carrier are untouched.
        let stripped = strip_png_payload(&attached, None).unwrap();
        assert_eq!(stripped, png);
        // Idempotent and replacing.
        let again = attach_png_payload(&attached, &payload, None).unwrap();
        assert_eq!(again, attached);
        let second = br#"{"second":true}"#.to_vec();
        let replaced = attach_png_payload(&attached, &second, None).unwrap();
        assert_eq!(extract_png_payload(&replaced, None).unwrap(), second);
        // The extracted payload bytes are valid JSON text; the chunk text is base64url.
        let chunks = png_text_chunks(&replaced, true).unwrap();
        assert_eq!(chunks.len(), 1);
        assert_eq!(chunks[0].0, "Formularly");
        assert!(std::str::from_utf8(&chunks[0].1).unwrap().starts_with("eyJ"));
        // PNG dimensions and info.
        assert_eq!(png_dimensions(&replaced).unwrap(), (37, 19));
        let info = png_info(&replaced).unwrap();
        assert_eq!(info["width"], 37);
        assert_eq!(info["text_keywords"][0], "Formularly");
    }

    #[test]
    fn keyword_variants_and_raw_json_text() {
        let png = base_png();
        let chunks = parse_chunks(&png, true).unwrap();
        // Raw JSON in a tEXt chunk with a Formularly keyword variant.
        let mut payload = b"Formularly Equation".to_vec();
        payload.push(0);
        payload.extend_from_slice(br#"{"raw":true}"#);
        let mut with_chunk = png[..8].to_vec();
        with_chunk.extend_from_slice(&chunks[0].raw);
        with_chunk.extend_from_slice(&png_chunk(b"tEXt", &payload));
        for chunk in &chunks[1..] {
            with_chunk.extend_from_slice(&chunk.raw);
        }
        assert_eq!(extract_png_payload(&with_chunk, None).unwrap(), br#"{"raw":true}"#.to_vec());
        // Explicit keyword filter overrides the default list.
        assert!(extract_png_payload(&with_chunk, Some("Other")).is_none());
        let attached = attach_png_payload(&png, b"{}", Some("Custom")).unwrap();
        let chunks = png_text_chunks(&attached, true).unwrap();
        assert_eq!(chunks[0].0, "Custom");
        assert_eq!(extract_png_payload(&attached, Some("custom")).unwrap(), b"{}".to_vec());
        assert!(extract_png_payload(&attached, None).is_none());
    }

    #[test]
    fn malformed_inputs_are_rejected() {
        assert!(parse_chunks(b"not a png", true).is_err());
        assert!(parse_chunks(&[0x89, b'P', b'N', b'G', 0x0d, 0x0a, 0x1a, 0x0a], true).is_err());
        let png = base_png();
        let mut bad = png.clone();
        bad[20] ^= 0xff;
        assert!(parse_chunks(&bad, true).is_err());
        assert!(parse_chunks(&bad[..png.len() - 6], false).is_err());
        assert!(attach_png_payload(b"junk", b"{}", None).is_err());
        assert!(make_chunk(b"ABC", b"").is_err());
    }
}
