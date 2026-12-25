//! Bounds-checked PNG chunk reader and text-payload extractor.
//!
//! Formularly pictures carry their lossless JSON payload in PNG text chunks
//! (`tEXt`/`iTXt`/`zTXt`).  This module walks the chunk stream without
//! decoding image data, verifies chunk CRCs, bounds every chunk and every
//! decompressed text block, and classifies text values as equation payloads.

use std::io::Read;

use super::canonical::{classify_bytes, PayloadVerdict};
use super::errors::EqGuardError;
use super::limits::{PayloadLimits, PngLimits};

pub const PNG_SIGNATURE: [u8; 8] = [0x89, b'P', b'N', b'G', 0x0d, 0x0a, 0x1a, 0x0a];

fn valid_depth(color: u8, depth: u8) -> bool {
    match color {
        0 => matches!(depth, 1 | 2 | 4 | 8 | 16),
        2 => matches!(depth, 8 | 16),
        3 => matches!(depth, 1 | 2 | 4 | 8),
        4 => matches!(depth, 8 | 16),
        6 => matches!(depth, 8 | 16),
        _ => false,
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PngText {
    pub keyword: String,
    pub text: String,
    pub chunk: String,
    pub encoding: String,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct PngInfo {
    pub width: u32,
    pub height: u32,
    pub bit_depth: u8,
    pub color_type: u8,
    pub interlace: u8,
    pub dpi: Option<u32>,
    pub chunks: usize,
    pub texts: Vec<PngText>,
}

impl PngInfo {
    pub fn to_json(&self) -> serde_json::Value {
        serde_json::json!({
            "width": self.width,
            "height": self.height,
            "bit_depth": self.bit_depth,
            "color_type": self.color_type,
            "interlace": self.interlace,
            "dpi": self.dpi,
            "chunks": self.chunks,
            "texts": self.texts.iter().map(|t| serde_json::json!({
                "keyword": t.keyword, "chunk": t.chunk, "bytes": t.text.len()
            })).collect::<Vec<_>>(),
        })
    }
}

fn decompress_bounded(blob: &[u8], limit: usize, code: &'static str) -> Result<Vec<u8>, EqGuardError> {
    let mut decoder = flate2::read::ZlibDecoder::new(blob);
    let mut out = Vec::new();
    let mut buffer = [0u8; 16 * 1024];
    loop {
        match decoder.read(&mut buffer) {
            Ok(0) => break,
            Ok(n) => {
                out.extend_from_slice(&buffer[..n]);
                if out.len() > limit {
                    return Err(EqGuardError::image(code, format!("decompressed text exceeds {} bytes", limit)));
                }
            }
            Err(err) => return Err(EqGuardError::image("png.zlib", err.to_string())),
        }
    }
    Ok(out)
}

fn decode_keyword(raw: &[u8]) -> Result<String, EqGuardError> {
    if raw.is_empty() || raw.len() > 79 {
        return Err(EqGuardError::image("png.invalid", "text keyword length is out of range"));
    }
    let keyword: String = raw.iter().map(|&b| b as char).collect();
    if keyword.contains('\0')
        || keyword.chars().any(|c| (c as u32) < 0x20 || c == '\u{7f}')
    {
        return Err(EqGuardError::image("png.invalid", "control character in text keyword"));
    }
    if keyword.starts_with(' ') || keyword.ends_with(' ') || keyword.contains("  ") {
        return Err(EqGuardError::image("png.invalid", "invalid spacing in text keyword"));
    }
    Ok(keyword)
}

fn parse_text_chunk(ctype: &[u8], data: &[u8], lim: &PngLimits) -> Result<PngText, EqGuardError> {
    let sep = data
        .iter()
        .position(|&b| b == 0)
        .ok_or_else(|| EqGuardError::image("png.invalid", "text chunk has no keyword separator"))?;
    let keyword = decode_keyword(&data[..sep])?;
    let rest = &data[sep + 1..];
    let (text, encoding) = if ctype == b"tEXt" {
        (rest.iter().map(|&b| b as char).collect::<String>(), "latin-1")
    } else if ctype == b"zTXt" {
        if rest.is_empty() {
            return Err(EqGuardError::image("png.invalid", "zTXt chunk has no compression method"));
        }
        if rest[0] != 0 {
            return Err(EqGuardError::image(
                "png.invalid",
                format!("unsupported zTXt compression method {}", rest[0]),
            ));
        }
        let decompressed = decompress_bounded(&rest[1..], lim.max_text_bytes, "png.text_too_large")?;
        (decompressed.iter().map(|&b| b as char).collect::<String>(), "latin-1")
    } else {
        if rest.len() < 2 {
            return Err(EqGuardError::image("png.invalid", "iTXt chunk is truncated"));
        }
        let comp_flag = rest[0];
        let comp_method = rest[1];
        if comp_flag != 0 && comp_flag != 1 {
            return Err(EqGuardError::image("png.invalid", "iTXt compression flag must be 0 or 1"));
        }
        if comp_method != 0 {
            return Err(EqGuardError::image(
                "png.invalid",
                format!("unsupported iTXt compression method {}", comp_method),
            ));
        }
        let body = &rest[2..];
        let mut parts = body.splitn(3, |&b| b == 0);
        let language = parts.next().unwrap_or(&[]);
        let translated = parts.next().ok_or_else(|| EqGuardError::image("png.invalid", "iTXt chunk is missing separators"))?;
        let payload = parts.next().ok_or_else(|| EqGuardError::image("png.invalid", "iTXt chunk is missing separators"))?;
        if language.len() > 64 || translated.len() > 256 {
            return Err(EqGuardError::image("png.invalid", "iTXt language or translated keyword is too long"));
        }
        let payload = if comp_flag == 1 {
            decompress_bounded(payload, lim.max_text_bytes, "png.text_too_large")?
        } else {
            payload.to_vec()
        };
        let text = String::from_utf8(payload)
            .map_err(|err| EqGuardError::image("png.encoding", format!("iTXt text is not UTF-8: {}", err)))?;
        (text, "utf-8")
    };
    if text.chars().count() > lim.max_text_bytes {
        return Err(EqGuardError::image("png.text_too_large", "text chunk exceeds limit"));
    }
    Ok(PngText {
        keyword,
        text,
        chunk: String::from_utf8_lossy(ctype).into_owned(),
        encoding: encoding.to_string(),
    })
}

fn read_u32(bytes: &[u8]) -> u32 {
    u32::from_be_bytes([bytes[0], bytes[1], bytes[2], bytes[3]])
}

/// Validate the PNG chunk stream and return image facts and text chunks.
pub fn inspect_png(data: &[u8], limits: Option<&PngLimits>) -> Result<PngInfo, EqGuardError> {
    let default = PngLimits::default();
    let lim = limits.unwrap_or(&default);
    if data.len() > lim.max_bytes {
        return Err(EqGuardError::image("png.too_large", format!("PNG exceeds {} bytes", lim.max_bytes)));
    }
    if !data.starts_with(&PNG_SIGNATURE) {
        return Err(EqGuardError::image("png.signature", "missing PNG signature"));
    }
    let mut info = PngInfo::default();
    let mut pos = PNG_SIGNATURE.len();
    let mut seen_ihdr = false;
    let mut seen_iend = false;
    let mut seen_idat = false;
    let mut text_total = 0usize;
    while pos < data.len() {
        if pos + 8 > data.len() {
            return Err(EqGuardError::image("png.truncated", "truncated chunk header"));
        }
        let length = read_u32(&data[pos..pos + 4]) as usize;
        let ctype = &data[pos + 4..pos + 8];
        if ctype
            .iter()
            .any(|&b| !(b.is_ascii_alphabetic()))
        {
            return Err(EqGuardError::image("png.invalid", "chunk type is not four ASCII letters"));
        }
        if length > lim.max_chunk_bytes {
            return Err(EqGuardError::image(
                "png.chunk_too_large",
                format!("chunk length {} exceeds limit", length),
            ));
        }
        let end = pos + 12 + length;
        if end > data.len() {
            return Err(EqGuardError::image(
                "png.truncated",
                format!("chunk {} is truncated", String::from_utf8_lossy(ctype)),
            ));
        }
        let chunk_data = &data[pos + 8..pos + 8 + length];
        let stored_crc = read_u32(&data[pos + 8 + length..end]);
        let mut hasher = crc32fast::Hasher::new();
        hasher.update(ctype);
        hasher.update(chunk_data);
        let actual_crc = hasher.finalize();
        if stored_crc != actual_crc {
            return Err(EqGuardError::image(
                "png.crc",
                format!("CRC mismatch in chunk {}", String::from_utf8_lossy(ctype)),
            ));
        }
        info.chunks += 1;
        if info.chunks > lim.max_chunks {
            return Err(EqGuardError::image(
                "png.too_many_chunks",
                format!("more than {} chunks", lim.max_chunks),
            ));
        }
        pos = end;
        if !seen_ihdr && ctype != b"IHDR" {
            return Err(EqGuardError::image("png.invalid", "first chunk is not IHDR"));
        }
        match ctype {
            b"IHDR" => {
                if seen_ihdr || length != 13 {
                    return Err(EqGuardError::image("png.invalid", "duplicate or malformed IHDR"));
                }
                seen_ihdr = true;
                let width = read_u32(&chunk_data[0..4]);
                let height = read_u32(&chunk_data[4..8]);
                let depth = chunk_data[8];
                let color = chunk_data[9];
                let comp = chunk_data[10];
                let filt = chunk_data[11];
                let interlace = chunk_data[12];
                if width == 0 || height == 0 || width > lim.max_width || height > lim.max_height {
                    return Err(EqGuardError::image(
                        "png.dimensions",
                        format!("image size {}x{} is out of range", width, height),
                    ));
                }
                if !valid_depth(color, depth) {
                    return Err(EqGuardError::image("png.header_invalid", "invalid colour type or bit depth"));
                }
                if comp != 0 || filt != 0 || (interlace != 0 && interlace != 1) {
                    return Err(EqGuardError::image(
                        "png.header_invalid",
                        "invalid compression, filter or interlace",
                    ));
                }
                info.width = width;
                info.height = height;
                info.bit_depth = depth;
                info.color_type = color;
                info.interlace = interlace;
            }
            b"IDAT" => {
                if !seen_ihdr {
                    return Err(EqGuardError::image("png.invalid", "IDAT before IHDR"));
                }
                seen_idat = true;
            }
            b"IEND" => {
                if length != 0 {
                    return Err(EqGuardError::image("png.invalid", "IEND chunk must be empty"));
                }
                seen_iend = true;
                if pos != data.len() {
                    return Err(EqGuardError::image("png.trailing_data", "bytes after IEND"));
                }
                break;
            }
            b"tEXt" | b"iTXt" | b"zTXt" => {
                if info.texts.len() >= lim.max_text_chunks {
                    return Err(EqGuardError::image("png.too_many_text_chunks", "too many text chunks"));
                }
                let text = parse_text_chunk(ctype, chunk_data, lim)?;
                text_total += text.text.chars().count();
                if text_total > lim.max_total_text {
                    return Err(EqGuardError::image("png.text_too_large", "total text exceeds limit"));
                }
                info.texts.push(text);
            }
            b"pHYs" if length == 9 => {
                let ppx = read_u32(&chunk_data[0..4]);
                let unit = chunk_data[8];
                if unit == 1 && ppx > 0 {
                    info.dpi = Some((ppx as f64 * 0.0254).round() as u32);
                }
            }
            other => {
                if other[0].is_ascii_uppercase()
                    && !matches!(other, b"PLTE")
                {
                    return Err(EqGuardError::image(
                        "png.unknown_critical_chunk",
                        format!("unknown critical chunk {}", String::from_utf8_lossy(other)),
                    ));
                }
            }
        }
    }
    if !seen_ihdr || !seen_idat || !seen_iend {
        return Err(EqGuardError::image("png.truncated", "missing IHDR, IDAT or IEND"));
    }
    Ok(info)
}

/// Return PNG facts and every text chunk that looks like an equation payload.
pub fn extract_png_payloads(
    data: &[u8],
    limits: Option<&PngLimits>,
    payload_limits: Option<&PayloadLimits>,
    keywords: Option<&[&str]>,
) -> Result<(PngInfo, Vec<(PngText, PayloadVerdict)>), EqGuardError> {
    let default_payload = PayloadLimits::default();
    let plim = payload_limits.unwrap_or(&default_payload);
    let info = inspect_png(data, limits)?;
    let wanted: Option<Vec<String>> = keywords.map(|list| list.iter().map(|k| k.to_lowercase()).collect());
    let mut out = Vec::new();
    for text in &info.texts {
        let key = text.keyword.to_lowercase();
        let stripped = text
            .text
            .trim_start_matches(|c: char| c == '\u{feff}' || c.is_whitespace());
        let looks_json = stripped.starts_with('{') || stripped.starts_with('[');
        let marked = wanted.as_ref().map(|list| list.contains(&key)).unwrap_or(false);
        if wanted.is_none() && !looks_json && !text.text.to_lowercase().contains("formularly") {
            continue;
        }
        if wanted.is_some() && !marked && !looks_json {
            continue;
        }
        let verdict = classify_bytes(text.text.as_bytes(), Some(plim), None);
        if verdict.status == "unknown" && !marked {
            continue;
        }
        out.push((text.clone(), verdict));
    }
    Ok((info, out))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::guard::canonical::{canonical_json, seal_payload};
    use serde_json::json;

    fn png_chunk(ctype: &[u8], data: &[u8]) -> Vec<u8> {
        let mut hasher = crc32fast::Hasher::new();
        hasher.update(ctype);
        hasher.update(data);
        let crc = hasher.finalize();
        let mut out = Vec::new();
        out.extend_from_slice(&(data.len() as u32).to_be_bytes());
        out.extend_from_slice(ctype);
        out.extend_from_slice(data);
        out.extend_from_slice(&crc.to_be_bytes());
        out
    }

    fn zlib_compress(data: &[u8]) -> Vec<u8> {
        use std::io::Write;
        let mut encoder = flate2::write::ZlibEncoder::new(Vec::new(), flate2::Compression::default());
        encoder.write_all(data).unwrap();
        encoder.finish().unwrap()
    }

    fn build_png(width: u32, height: u32, text_chunks: &[(&str, &str, &str)], extra: &[(&[u8], &[u8])]) -> Vec<u8> {
        let mut ihdr = Vec::new();
        ihdr.extend_from_slice(&width.to_be_bytes());
        ihdr.extend_from_slice(&height.to_be_bytes());
        ihdr.extend_from_slice(&[8, 6, 0, 0, 0]);
        let mut out = PNG_SIGNATURE.to_vec();
        out.extend_from_slice(&png_chunk(b"IHDR", &ihdr));
        for (keyword, text, kind) in text_chunks {
            let mut payload = keyword.as_bytes().to_vec();
            payload.push(0);
            let latin1: Vec<u8> = text.chars().map(|c| c as u8).collect();
            match *kind {
                "tEXt" => payload.extend_from_slice(&latin1),
                "zTXt" => {
                    payload.push(0);
                    payload.extend_from_slice(&zlib_compress(&latin1));
                }
                "iTXt" => {
                    payload.extend_from_slice(&[0, 0, 0, 0]);
                    payload.extend_from_slice(text.as_bytes());
                }
                "iTXt+" => {
                    payload.extend_from_slice(&[1, 0, 0, 0]);
                    payload.extend_from_slice(&zlib_compress(text.as_bytes()));
                }
                other => panic!("unknown kind {}", other),
            }
            let ctype = match *kind {
                "tEXt" => b"tEXt".as_slice(),
                "zTXt" => b"zTXt".as_slice(),
                _ => b"iTXt".as_slice(),
            };
            out.extend_from_slice(&png_chunk(ctype, &payload));
        }
        for (ctype, data) in extra {
            out.extend_from_slice(&png_chunk(ctype, data));
        }
        out.extend_from_slice(&png_chunk(b"IDAT", &zlib_compress(&[0, 0, 0, 0, 0])));
        out.extend_from_slice(&png_chunk(b"IEND", &[]));
        out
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
    fn plain_png_facts() {
        let data = build_png(37, 19, &[], &[]);
        let info = inspect_png(&data, None).unwrap();
        assert_eq!((info.width, info.height), (37, 19));
        assert_eq!((info.bit_depth, info.color_type), (8, 6));
        assert!(info.texts.is_empty());
        assert_eq!(info.chunks, 3);
    }

    #[test]
    fn dpi_from_phys_chunk() {
        let mut phys = Vec::new();
        phys.extend_from_slice(&11811u32.to_be_bytes());
        phys.extend_from_slice(&11811u32.to_be_bytes());
        phys.push(1);
        let data = build_png(1, 1, &[], &[(b"pHYs", &phys)]);
        assert_eq!(inspect_png(&data, None).unwrap().dpi, Some(300));
    }

    #[test]
    fn text_chunk_variants() {
        let data = build_png(
            1,
            1,
            &[
                ("Plain", "caf\u{e9}", "tEXt"),
                ("Zed", "compressed text", "zTXt"),
                ("ITxt", "unicode \u{3c0}", "iTXt"),
                ("ITxtZ", "zipped \u{221a}", "iTXt+"),
            ],
            &[],
        );
        let info = inspect_png(&data, None).unwrap();
        let keywords: Vec<&str> = info.texts.iter().map(|t| t.keyword.as_str()).collect();
        assert_eq!(keywords, vec!["Plain", "Zed", "ITxt", "ITxtZ"]);
        let chunks: Vec<&str> = info.texts.iter().map(|t| t.chunk.as_str()).collect();
        assert_eq!(chunks, vec!["tEXt", "zTXt", "iTXt", "iTXt"]);
        assert_eq!(info.texts[0].text, "café");
        assert_eq!(info.texts[3].text, "zipped √");
    }

    #[test]
    fn payload_extraction_text_variants() {
        let sealed = canonical_json(&seal_payload(&sample_record(), None).unwrap(), None).unwrap();
        let sealed_text = String::from_utf8(sealed).unwrap();
        for kind in ["tEXt", "zTXt", "iTXt", "iTXt+"] {
            let data = build_png(1, 1, &[("Formularly", &sealed_text, kind)], &[]);
            let (_, payloads) = extract_png_payloads(&data, None, None, None).unwrap();
            assert_eq!(payloads.len(), 1, "{}", kind);
            let (text, verdict) = &payloads[0];
            assert_eq!(text.keyword, "Formularly");
            assert_eq!(verdict.status, "own", "{}", kind);
            assert_eq!(verdict.integrity, "verified");
            assert_eq!(verdict.id.as_deref(), Some("eq_0123456789AB"));
        }
    }

    #[test]
    fn tampered_payload_is_reported() {
        let mut sealed = seal_payload(&sample_record(), None).unwrap();
        sealed["ast"]["children"][0]["value"] = json!("y");
        let text = String::from_utf8(canonical_json(&sealed, None).unwrap()).unwrap();
        let data = build_png(1, 1, &[("Formularly", &text, "iTXt")], &[]);
        let (_, payloads) = extract_png_payloads(&data, None, None, None).unwrap();
        assert_eq!(payloads[0].1.status, "tampered");
    }

    #[test]
    fn non_payload_text_is_ignored_by_default() {
        let data = build_png(1, 1, &[("Software", "Some editor", "tEXt")], &[]);
        let (_, payloads) = extract_png_payloads(&data, None, None, None).unwrap();
        assert!(payloads.is_empty());
        let (_, payloads) = extract_png_payloads(&data, None, None, Some(&["Formularly"])).unwrap();
        assert!(payloads.is_empty());
    }

    #[test]
    fn keyword_filter_marks_non_json_text() {
        let data = build_png(1, 1, &[("Formularly", "see attached", "tEXt")], &[]);
        let (_, payloads) = extract_png_payloads(&data, None, None, Some(&["formularly"])).unwrap();
        assert_eq!(payloads.len(), 1);
        assert_eq!(payloads[0].1.status, "unknown");
    }

    #[test]
    fn bad_signature_and_crc_and_truncation() {
        let err = inspect_png(b"not a png at all", None).unwrap_err();
        assert_eq!(err.code, "png.signature");
        let mut data = build_png(1, 1, &[], &[]);
        data[20] ^= 0xff;
        assert_eq!(inspect_png(&data, None).unwrap_err().code, "png.crc");
        let data = build_png(1, 1, &[], &[]);
        let err = inspect_png(&data[..data.len() - 8], None).unwrap_err();
        assert_eq!(err.code, "png.truncated");
    }

    #[test]
    fn missing_idat_or_iend() {
        let mut ihdr = Vec::new();
        ihdr.extend_from_slice(&1u32.to_be_bytes());
        ihdr.extend_from_slice(&1u32.to_be_bytes());
        ihdr.extend_from_slice(&[8, 6, 0, 0, 0]);
        let mut no_idat = PNG_SIGNATURE.to_vec();
        no_idat.extend_from_slice(&png_chunk(b"IHDR", &ihdr));
        no_idat.extend_from_slice(&png_chunk(b"IEND", &[]));
        assert_eq!(inspect_png(&no_idat, None).unwrap_err().code, "png.truncated");
    }

    #[test]
    fn dimensions_and_header_checks() {
        let big = build_png(40000, 1, &[], &[]);
        assert_eq!(inspect_png(&big, None).unwrap_err().code, "png.dimensions");
        let mut ihdr = Vec::new();
        ihdr.extend_from_slice(&1u32.to_be_bytes());
        ihdr.extend_from_slice(&1u32.to_be_bytes());
        ihdr.extend_from_slice(&[3, 6, 0, 0, 0]);
        let mut bad_header = PNG_SIGNATURE.to_vec();
        bad_header.extend_from_slice(&png_chunk(b"IHDR", &ihdr));
        assert_eq!(inspect_png(&bad_header, None).unwrap_err().code, "png.header_invalid");
    }

    #[test]
    fn chunk_limits() {
        let text = "x".repeat(500);
        let data = build_png(1, 1, &[("A", &text, "tEXt")], &[]);
        assert_eq!(
            inspect_png(&data, Some(&PngLimits { max_chunk_bytes: 100, ..Default::default() })).unwrap_err().code,
            "png.chunk_too_large"
        );
        assert_eq!(
            inspect_png(&data, Some(&PngLimits { max_chunks: 2, ..Default::default() })).unwrap_err().code,
            "png.too_many_chunks"
        );
        assert_eq!(
            inspect_png(&data, Some(&PngLimits { max_bytes: 50, ..Default::default() })).unwrap_err().code,
            "png.too_large"
        );
    }

    #[test]
    fn decompression_bombs_are_bounded() {
        let bomb = zlib_compress(&vec![b'A'; 200_000]);
        let mut ihdr = Vec::new();
        ihdr.extend_from_slice(&1u32.to_be_bytes());
        ihdr.extend_from_slice(&1u32.to_be_bytes());
        ihdr.extend_from_slice(&[8, 6, 0, 0, 0]);
        let mut ztxt_payload = b"K".to_vec();
        ztxt_payload.extend_from_slice(&[0, 0]);
        ztxt_payload.extend_from_slice(&bomb);
        let mut ztxt = PNG_SIGNATURE.to_vec();
        ztxt.extend_from_slice(&png_chunk(b"IHDR", &ihdr));
        ztxt.extend_from_slice(&png_chunk(b"zTXt", &ztxt_payload));
        ztxt.extend_from_slice(&png_chunk(b"IDAT", &[]));
        ztxt.extend_from_slice(&png_chunk(b"IEND", &[]));
        let err = inspect_png(&ztxt, Some(&PngLimits { max_text_bytes: 100, ..Default::default() })).unwrap_err();
        assert_eq!(err.code, "png.text_too_large");
        let mut itxt_payload = b"K".to_vec();
        itxt_payload.extend_from_slice(&[0, 1, 0, 0, 0]);
        itxt_payload.extend_from_slice(&bomb);
        let mut itxt = PNG_SIGNATURE.to_vec();
        itxt.extend_from_slice(&png_chunk(b"IHDR", &ihdr));
        itxt.extend_from_slice(&png_chunk(b"iTXt", &itxt_payload));
        itxt.extend_from_slice(&png_chunk(b"IDAT", &[]));
        itxt.extend_from_slice(&png_chunk(b"IEND", &[]));
        let err = inspect_png(&itxt, Some(&PngLimits { max_text_bytes: 100, ..Default::default() })).unwrap_err();
        assert_eq!(err.code, "png.text_too_large");
    }

    #[test]
    fn text_chunk_structure_errors() {
        let mut ihdr = Vec::new();
        ihdr.extend_from_slice(&1u32.to_be_bytes());
        ihdr.extend_from_slice(&1u32.to_be_bytes());
        ihdr.extend_from_slice(&[8, 6, 0, 0, 0]);
        let mut base = PNG_SIGNATURE.to_vec();
        base.extend_from_slice(&png_chunk(b"IHDR", &ihdr));
        let mut tail = png_chunk(b"IDAT", &zlib_compress(&[0]));
        tail.extend_from_slice(&png_chunk(b"IEND", &[]));
        let cases: Vec<(&[u8], &[u8], &str)> = vec![
            (b"tEXt", b"no-separator", "png.invalid"),
            (b"tEXt", b"\x00empty-keyword", "png.invalid"),
            (b"zTXt", b"K\x00\x01data", "png.invalid"),
            (b"iTXt", b"K\x00\x02\x00\x00\x00data", "png.invalid"),
            (b"iTXt", b"K\x00\x00\x00\x00\x00\xff\xfe", "png.encoding"),
        ];
        for (ctype, payload, code) in cases {
            let mut data = base.clone();
            data.extend_from_slice(&png_chunk(ctype, payload));
            data.extend_from_slice(&tail);
            let err = inspect_png(&data, None).unwrap_err();
            assert_eq!(err.code, code, "{:?}", ctype);
        }
    }

    #[test]
    fn too_many_text_chunks_and_trailing_and_critical_chunk() {
        let data = build_png(1, 1, &[("A", "1", "tEXt"), ("B", "2", "tEXt")], &[]);
        assert_eq!(
            inspect_png(&data, Some(&PngLimits { max_text_chunks: 1, ..Default::default() })).unwrap_err().code,
            "png.too_many_text_chunks"
        );
        let mut trailing = build_png(1, 1, &[], &[]);
        trailing.extend_from_slice(b"junk");
        assert_eq!(inspect_png(&trailing, None).unwrap_err().code, "png.trailing_data");
        let mut ihdr = Vec::new();
        ihdr.extend_from_slice(&1u32.to_be_bytes());
        ihdr.extend_from_slice(&1u32.to_be_bytes());
        ihdr.extend_from_slice(&[8, 6, 0, 0, 0]);
        let mut data = PNG_SIGNATURE.to_vec();
        data.extend_from_slice(&png_chunk(b"IHDR", &ihdr));
        data.extend_from_slice(&png_chunk(b"ABCD", &[]));
        data.extend_from_slice(&png_chunk(b"IEND", &[]));
        assert_eq!(inspect_png(&data, None).unwrap_err().code, "png.unknown_critical_chunk");
    }
}
