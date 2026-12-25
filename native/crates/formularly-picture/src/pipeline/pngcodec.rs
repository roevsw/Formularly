//! Minimal, deterministic PNG writer and reader (standard library only).
//!
//! The encoder writes 8-bit RGBA (colour type 6) images with filter type 0 and
//! a single zlib-compressed `IDAT` chunk.  Text travels in standard PNG chunks:
//!
//! * `tEXt` - Latin-1 `keyword\0text` (used for short ASCII records such as
//!   `Software` and `formularly.metrics`);
//! * `iTXt` - UTF-8 `keyword\0<flag><method><language>\0<translated>\0<text>`
//!   (used for the JSON payload).  Payload chunks are written uncompressed so
//!   the embedded bytes are identical on every platform; readers accept both
//!   stored and zlib-compressed `iTXt`.
//!
//! Chunk CRCs, ordering and the decompressed image size are verified on read.

use std::collections::BTreeMap;
use std::io::{Read, Write};

use flate2::read::ZlibDecoder;
use flate2::write::ZlibEncoder;
use flate2::Compression;
use serde_json::Value;

use crate::pipeline::canonical::canonical_json;
use crate::pipeline::error::{PictureError, Result};
use crate::pipeline::metrics::RenderMetrics;
use crate::pipeline::payload::{
    validate_payload_value, PicturePayload, PNG_KEYWORD, PNG_METRICS_KEYWORD, PNG_SOFTWARE_KEYWORD,
};

/// PNG file signature.
pub const PNG_SIGNATURE: [u8; 8] = [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A];

const fn crc_table() -> [u32; 256] {
    let mut table = [0u32; 256];
    let mut n = 0usize;
    while n < 256 {
        let mut c = n as u32;
        let mut k = 0;
        while k < 8 {
            c = if c & 1 != 0 {
                0xEDB8_8320 ^ (c >> 1)
            } else {
                c >> 1
            };
            k += 1;
        }
        table[n] = c;
        n += 1;
    }
    table
}

const CRC_TABLE: [u32; 256] = crc_table();

/// CRC-32 (IEEE 802.3 polynomial, reflected) as used by PNG chunks.
pub fn crc32(data: &[u8]) -> u32 {
    let mut c = 0xFFFF_FFFFu32;
    for &byte in data {
        c = CRC_TABLE[((c ^ byte as u32) & 0xFF) as usize] ^ (c >> 8);
    }
    c ^ 0xFFFF_FFFF
}

fn zlib_compress(data: &[u8]) -> Result<Vec<u8>> {
    let mut encoder = ZlibEncoder::new(Vec::new(), Compression::new(9));
    encoder.write_all(data)?;
    encoder
        .finish()
        .map_err(|error| PictureError::png(format!("zlib compression failed: {error}")))
}

fn zlib_decompress(data: &[u8]) -> Result<Vec<u8>> {
    let mut decoder = ZlibDecoder::new(data);
    let mut out = Vec::new();
    decoder
        .read_to_end(&mut out)
        .map_err(|error| PictureError::png(format!("bad zlib stream: {error}")))?;
    Ok(out)
}

fn latin1_encode(text: &str) -> Result<Vec<u8>> {
    let mut out = Vec::with_capacity(text.len());
    for ch in text.chars() {
        let code = ch as u32;
        if code > 0xFF {
            return Err(PictureError::png(format!(
                "PNG text must be Latin-1: {text:?}"
            )));
        }
        out.push(code as u8);
    }
    Ok(out)
}

fn latin1_decode(bytes: &[u8]) -> String {
    bytes.iter().map(|&b| b as char).collect()
}

fn check_keyword(keyword: &str) -> Result<Vec<u8>> {
    let raw = latin1_encode(keyword)
        .map_err(|_| PictureError::png(format!("PNG text keyword must be Latin-1: {keyword:?}")))?;
    if raw.is_empty() || raw.len() > 79 {
        return Err(PictureError::png("PNG text keyword must be 1..79 bytes"));
    }
    if raw[0] == b' ' || raw[raw.len() - 1] == b' ' {
        return Err(PictureError::png("PNG text keyword has invalid spacing"));
    }
    if raw.windows(2).any(|pair| pair == [b' ', b' ']) {
        return Err(PictureError::png("PNG text keyword has invalid spacing"));
    }
    for &byte in &raw {
        if !(32..=126).contains(&byte) {
            return Err(PictureError::png(
                "PNG text keyword must be printable Latin-1",
            ));
        }
    }
    Ok(raw)
}

/// Build one PNG chunk (length, type, data, CRC).
pub fn make_chunk(chunk_type: &str, data: &[u8]) -> Result<Vec<u8>> {
    let type_bytes = chunk_type.as_bytes();
    if type_bytes.len() != 4
        || !type_bytes
            .iter()
            .all(|b| b.is_ascii_alphabetic())
    {
        return Err(PictureError::png("chunk type must be four ASCII letters"));
    }
    let mut out = Vec::with_capacity(12 + data.len());
    out.extend_from_slice(&(data.len() as u32).to_be_bytes());
    out.extend_from_slice(type_bytes);
    out.extend_from_slice(data);
    let mut crc_input = Vec::with_capacity(4 + data.len());
    crc_input.extend_from_slice(type_bytes);
    crc_input.extend_from_slice(data);
    out.extend_from_slice(&crc32(&crc_input).to_be_bytes());
    Ok(out)
}

/// Encode a `tEXt` chunk (Latin-1 text).
pub fn text_chunk(keyword: &str, text: &str) -> Result<Vec<u8>> {
    let key = check_keyword(keyword)?;
    let body = latin1_encode(text)?;
    let mut data = Vec::with_capacity(key.len() + 1 + body.len());
    data.extend_from_slice(&key);
    data.push(0);
    data.extend_from_slice(&body);
    make_chunk("tEXt", &data)
}

/// Encode an `iTXt` chunk (UTF-8 text, optionally zlib-compressed).
pub fn itxt_chunk(
    keyword: &str,
    text: &str,
    compressed: bool,
    language: &str,
    translated: &str,
) -> Result<Vec<u8>> {
    let key = check_keyword(keyword)?;
    if !language.is_ascii() || language.contains('\0') {
        return Err(PictureError::png(
            "iTXt language tag must be ASCII without NUL",
        ));
    }
    if translated.contains('\0') {
        return Err(PictureError::png(
            "iTXt translated keyword contains NUL",
        ));
    }
    let text_raw = text.as_bytes();
    let payload = if compressed {
        zlib_compress(text_raw)?
    } else {
        text_raw.to_vec()
    };
    let mut data = Vec::with_capacity(key.len() + 5 + language.len() + translated.len() + payload.len());
    data.extend_from_slice(&key);
    data.push(0);
    data.push(if compressed { 1 } else { 0 });
    data.push(0); // compression method: deflate
    data.extend_from_slice(language.as_bytes());
    data.push(0);
    data.extend_from_slice(translated.as_bytes());
    data.push(0);
    data.extend_from_slice(&payload);
    make_chunk("iTXt", &data)
}

/// Encode raw RGBA rows (top-to-bottom) as a deterministic PNG.
pub fn encode_rgba_png(
    width: u32,
    height: u32,
    rgba: &[u8],
    text: &[(&str, &str)],
    itxt: &[(&str, &str)],
) -> Result<Vec<u8>> {
    if width == 0 || height == 0 {
        return Err(PictureError::png("PNG width and height must be positive"));
    }
    let expected = width as usize * height as usize * 4;
    if rgba.len() != expected {
        return Err(PictureError::png(format!(
            "RGBA buffer is {} bytes, expected {expected}",
            rgba.len()
        )));
    }
    let mut ihdr = Vec::with_capacity(13);
    ihdr.extend_from_slice(&width.to_be_bytes());
    ihdr.extend_from_slice(&height.to_be_bytes());
    ihdr.extend_from_slice(&[8, 6, 0, 0, 0]);
    let stride = width as usize * 4;
    let mut raw = Vec::with_capacity((stride + 1) * height as usize);
    for y in 0..height as usize {
        raw.push(0); // filter type 0 (None)
        raw.extend_from_slice(&rgba[y * stride..(y + 1) * stride]);
    }
    let mut parts = Vec::new();
    parts.extend_from_slice(&PNG_SIGNATURE);
    parts.extend_from_slice(&make_chunk("IHDR", &ihdr)?);
    for (keyword, value) in text {
        parts.extend_from_slice(&text_chunk(keyword, value)?);
    }
    for (keyword, value) in itxt {
        parts.extend_from_slice(&itxt_chunk(keyword, value, false, "", "")?);
    }
    parts.extend_from_slice(&make_chunk("IDAT", &zlib_compress(&raw)?)?);
    parts.extend_from_slice(&make_chunk("IEND", &[])?);
    Ok(parts)
}

fn read_u32(data: &[u8], pos: usize, what: &str) -> Result<u32> {
    if pos + 4 > data.len() {
        return Err(PictureError::png(format!("truncated PNG while reading {what}")));
    }
    Ok(u32::from_be_bytes([
        data[pos],
        data[pos + 1],
        data[pos + 2],
        data[pos + 3],
    ]))
}

/// One parsed PNG chunk.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PngChunk {
    pub chunk_type: String,
    pub data: Vec<u8>,
    pub offset: usize,
}

/// Parse and CRC-check every chunk up to `IEND`.
pub fn iter_chunks(png: &[u8]) -> Result<Vec<PngChunk>> {
    if !png.starts_with(&PNG_SIGNATURE) {
        return Err(PictureError::png("missing PNG signature"));
    }
    let mut pos = PNG_SIGNATURE.len();
    let mut chunks = Vec::new();
    let mut seen_iend = false;
    while pos < png.len() {
        let start = pos;
        let length = read_u32(png, pos, "chunk length")? as usize;
        pos += 4;
        if pos + 4 > png.len() {
            return Err(PictureError::png("truncated PNG chunk type"));
        }
        let type_bytes = &png[pos..pos + 4];
        pos += 4;
        if pos + length + 4 > png.len() {
            return Err(PictureError::png("truncated PNG chunk body"));
        }
        let body = &png[pos..pos + length];
        pos += length;
        let crc_stored = read_u32(png, pos, "chunk CRC")?;
        pos += 4;
        let mut crc_input = Vec::with_capacity(4 + body.len());
        crc_input.extend_from_slice(type_bytes);
        crc_input.extend_from_slice(body);
        let crc_actual = crc32(&crc_input);
        let chunk_type = std::str::from_utf8(type_bytes)
            .ok()
            .filter(|name| name.len() == 4 && name.bytes().all(|b| b.is_ascii_alphabetic()))
            .ok_or_else(|| {
                PictureError::png(format!(
                    "invalid PNG chunk type {:?}",
                    String::from_utf8_lossy(type_bytes)
                ))
            })?
            .to_string();
        if crc_stored != crc_actual {
            return Err(PictureError::png(format!("CRC mismatch in {chunk_type} chunk")));
        }
        let is_iend = chunk_type == "IEND";
        chunks.push(PngChunk {
            chunk_type,
            data: body.to_vec(),
            offset: start,
        });
        if is_iend {
            seen_iend = true;
            break;
        }
    }
    if !seen_iend {
        return Err(PictureError::png("PNG has no IEND chunk"));
    }
    if chunks.is_empty() || chunks[0].chunk_type != "IHDR" {
        return Err(PictureError::png("PNG must start with IHDR"));
    }
    Ok(chunks)
}

fn decode_text_chunk(body: &[u8], chunk_type: &str) -> Result<(String, String)> {
    let sep = body
        .iter()
        .position(|&b| b == 0)
        .ok_or_else(|| PictureError::png(format!("{chunk_type} chunk has no keyword separator")))?;
    let keyword = latin1_decode(&body[..sep]);
    check_keyword(&keyword)?;
    let rest = &body[sep + 1..];
    if chunk_type == "tEXt" {
        return Ok((keyword, latin1_decode(rest)));
    }
    if rest.len() < 2 {
        return Err(PictureError::png("truncated iTXt chunk"));
    }
    let (flag, method) = (rest[0], rest[1]);
    if flag > 1 || method != 0 {
        return Err(PictureError::png("unsupported iTXt compression"));
    }
    let rest = &rest[2..];
    let sep1 = rest
        .iter()
        .position(|&b| b == 0)
        .ok_or_else(|| PictureError::png("truncated iTXt header"))?;
    let after_language = &rest[sep1 + 1..];
    let sep2 = after_language
        .iter()
        .position(|&b| b == 0)
        .ok_or_else(|| PictureError::png("truncated iTXt header"))?;
    let text_raw = &after_language[sep2 + 1..];
    let text_bytes = if flag == 1 {
        zlib_decompress(text_raw)?
    } else {
        text_raw.to_vec()
    };
    let text = String::from_utf8(text_bytes)
        .map_err(|_| PictureError::png("iTXt text is not UTF-8"))?;
    Ok((keyword, text))
}

/// Parsed PNG header, text records and chunks.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PngInfo {
    pub width: u32,
    pub height: u32,
    pub bit_depth: u8,
    pub color_type: u8,
    pub interlace: u8,
    pub chunks: Vec<PngChunk>,
    pub text: BTreeMap<String, String>,
    pub itxt: BTreeMap<String, String>,
}

/// Parse a PNG, verify chunk CRCs and (optionally) the image stream.
pub fn parse_png(png: &[u8], verify_image: bool) -> Result<PngInfo> {
    let chunks = iter_chunks(png)?;
    let ihdr = &chunks[0].data;
    if ihdr.len() != 13 {
        return Err(PictureError::png("IHDR must be 13 bytes"));
    }
    let width = u32::from_be_bytes([ihdr[0], ihdr[1], ihdr[2], ihdr[3]]);
    let height = u32::from_be_bytes([ihdr[4], ihdr[5], ihdr[6], ihdr[7]]);
    let bit_depth = ihdr[8];
    let color_type = ihdr[9];
    let compression = ihdr[10];
    let filter_method = ihdr[11];
    let interlace = ihdr[12];
    if width == 0 || height == 0 {
        return Err(PictureError::png("zero PNG dimension"));
    }
    if compression != 0 || filter_method != 0 || interlace != 0 {
        return Err(PictureError::png(
            "unsupported PNG compression/filter/interlace",
        ));
    }
    if bit_depth != 8 || !matches!(color_type, 0 | 2 | 4 | 6) {
        return Err(PictureError::png("unsupported PNG pixel format"));
    }
    let mut text = BTreeMap::new();
    let mut itxt = BTreeMap::new();
    let mut idat = Vec::new();
    let mut seen_idat = false;
    for chunk in &chunks[1..] {
        match chunk.chunk_type.as_str() {
            "IEND" => break,
            "IDAT" => {
                seen_idat = true;
                idat.extend_from_slice(&chunk.data);
            }
            "tEXt" => {
                let (key, value) = decode_text_chunk(&chunk.data, "tEXt")?;
                text.entry(key).or_insert(value);
            }
            "iTXt" => {
                let (key, value) = decode_text_chunk(&chunk.data, "iTXt")?;
                itxt.entry(key).or_insert(value);
            }
            "zTXt" => {
                let sep = chunk.data.iter().position(|&b| b == 0);
                if let Some(sep) = sep {
                    if chunk.data.len() > sep + 2 && chunk.data[sep + 1] == 0 {
                        let key = latin1_decode(&chunk.data[..sep]);
                        if let Ok(value) = zlib_decompress(&chunk.data[sep + 2..]) {
                            text.entry(key).or_insert_with(|| latin1_decode(&value));
                        }
                    }
                }
            }
            _ => {}
        }
    }
    if !seen_idat {
        return Err(PictureError::png("PNG has no IDAT chunk"));
    }
    if verify_image {
        let bpp: usize = match color_type {
            0 => 1,
            2 => 3,
            4 => 2,
            _ => 4,
        };
        let stride = width as usize * bpp;
        let raw = zlib_decompress(&idat)?;
        if raw.len() != (stride + 1) * height as usize {
            return Err(PictureError::png(
                "IDAT decompressed size does not match IHDR",
            ));
        }
    }
    Ok(PngInfo {
        width,
        height,
        bit_depth,
        color_type,
        interlace,
        chunks,
        text,
        itxt,
    })
}

/// Pixel size from the IHDR chunk.
pub fn png_size(png: &[u8]) -> Result<(u32, u32)> {
    let chunks = iter_chunks(png)?;
    let ihdr = &chunks[0].data;
    if ihdr.len() < 8 {
        return Err(PictureError::png("PNG IHDR chunk is too short"));
    }
    Ok((
        u32::from_be_bytes([ihdr[0], ihdr[1], ihdr[2], ihdr[3]]),
        u32::from_be_bytes([ihdr[4], ihdr[5], ihdr[6], ihdr[7]]),
    ))
}

/// Return every textual entry; `iTXt` entries override `tEXt`.
pub fn png_text_map(png: &[u8]) -> Result<BTreeMap<String, String>> {
    let info = parse_png(png, false)?;
    let mut merged = info.text;
    merged.extend(info.itxt);
    Ok(merged)
}

/// Read one text entry (iTXt wins over tEXt).
pub fn read_png_text(png: &[u8], keyword: &str) -> Result<Option<String>> {
    Ok(png_text_map(png)?.remove(keyword))
}

/// Decode an 8-bit PNG (colour type 6, or grey/RGB widened to RGBA).
pub fn decode_rgba(png: &[u8]) -> Result<(u32, u32, Vec<u8>)> {
    let info = parse_png(png, true)?;
    let mut idat = Vec::new();
    for chunk in &info.chunks {
        if chunk.chunk_type == "IDAT" {
            idat.extend_from_slice(&chunk.data);
        }
    }
    let raw = zlib_decompress(&idat)?;
    let bpp: usize = match info.color_type {
        0 => 1,
        2 => 3,
        4 => 2,
        _ => 4,
    };
    let stride = info.width as usize * bpp;
    let mut out = Vec::with_capacity(info.width as usize * info.height as usize * 4);
    let mut prev = vec![0u8; stride];
    let mut pos = 0usize;
    for _y in 0..info.height {
        let filter = raw[pos];
        pos += 1;
        let mut line = raw[pos..pos + stride].to_vec();
        pos += stride;
        match filter {
            1 => {
                for i in bpp..stride {
                    line[i] = line[i].wrapping_add(line[i - bpp]);
                }
            }
            2 => {
                for i in 0..stride {
                    line[i] = line[i].wrapping_add(prev[i]);
                }
            }
            3 => {
                for i in 0..stride {
                    let left = if i >= bpp { line[i - bpp] as u16 } else { 0 };
                    line[i] = line[i].wrapping_add(((left + prev[i] as u16) >> 1) as u8);
                }
            }
            4 => {
                for i in 0..stride {
                    let a = if i >= bpp { line[i - bpp] as i16 } else { 0 };
                    let b = prev[i] as i16;
                    let c = if i >= bpp { prev[i - bpp] as i16 } else { 0 };
                    let p = a + b - c;
                    let pa = (p - a).abs();
                    let pb = (p - b).abs();
                    let pc = (p - c).abs();
                    let pr = if pa <= pb && pa <= pc {
                        a
                    } else if pb <= pc {
                        b
                    } else {
                        c
                    };
                    line[i] = line[i].wrapping_add(pr as u8);
                }
            }
            0 => {}
            other => {
                return Err(PictureError::png(format!(
                    "unsupported PNG filter type {other}"
                )))
            }
        }
        prev = line.clone();
        match info.color_type {
            6 => out.extend_from_slice(&line),
            2 => {
                for i in (0..stride).step_by(3) {
                    out.extend_from_slice(&line[i..i + 3]);
                    out.push(255);
                }
            }
            0 => {
                for &v in &line {
                    out.extend_from_slice(&[v, v, v, 255]);
                }
            }
            4 => {
                for i in (0..stride).step_by(2) {
                    let v = line[i];
                    out.extend_from_slice(&[v, v, v, line[i + 1]]);
                }
            }
            _ => unreachable!(),
        }
    }
    Ok((info.width, info.height, out))
}

/// Insert (or replace) managed text chunks right after `IHDR`.
pub fn embed_text_chunks(
    png: &[u8],
    text: &[(String, String)],
    itxt: &[(String, String)],
) -> Result<Vec<u8>> {
    let chunks = iter_chunks(png)?;
    let managed_text: Vec<&str> = text.iter().map(|(key, _)| key.as_str()).collect();
    let managed_itxt: Vec<&str> = itxt.iter().map(|(key, _)| key.as_str()).collect();
    let mut out = Vec::with_capacity(png.len() + 1024);
    out.extend_from_slice(&PNG_SIGNATURE);
    let mut inserted = false;
    for chunk in &chunks {
        if chunk.chunk_type == "tEXt" {
            let sep = chunk.data.iter().position(|&b| b == 0);
            let key = sep.map(|index| latin1_decode(&chunk.data[..index]));
            if let Some(key) = key {
                if managed_text.contains(&key.as_str()) {
                    continue;
                }
            }
        } else if chunk.chunk_type == "iTXt" {
            let sep = chunk.data.iter().position(|&b| b == 0);
            let key = sep.map(|index| latin1_decode(&chunk.data[..index]));
            if let Some(key) = key {
                if managed_itxt.contains(&key.as_str()) {
                    continue;
                }
            }
        }
        out.extend_from_slice(&make_chunk(&chunk.chunk_type, &chunk.data)?);
        if chunk.chunk_type == "IHDR" && !inserted {
            for (keyword, value) in text {
                out.extend_from_slice(&text_chunk(keyword, value)?);
            }
            for (keyword, value) in itxt {
                out.extend_from_slice(&itxt_chunk(keyword, value, false, "", "")?);
            }
            inserted = true;
        }
    }
    Ok(out)
}

/// Insert or replace the payload chunks in an existing PNG, keeping its
/// pixels.  The PNG pixel size must agree with `render.px_width/px_height`.
pub fn embed_value_in_png(
    png: &[u8],
    payload: &Value,
    verify_hash: bool,
    include_metrics_chunk: bool,
) -> Result<Vec<u8>> {
    validate_payload_value(payload, verify_hash, false)?;
    let render = payload
        .get("render")
        .ok_or_else(|| PictureError::payload("render must be an object"))?;
    let metrics = RenderMetrics::from_value(render)?;
    let (width, height) = png_size(png)?;
    if (width, height) != (metrics.px_width, metrics.px_height) {
        return Err(PictureError::payload(
            "PNG pixel size disagrees with the payload render size",
        ));
    }
    let payload_text = canonical_json(payload)?;
    let mut text: Vec<(String, String)> = vec![(
        PNG_SOFTWARE_KEYWORD.to_string(),
        crate::pipeline::software_text(),
    )];
    if include_metrics_chunk {
        text.push((
            PNG_METRICS_KEYWORD.to_string(),
            metrics.metrics_chunk_text()?,
        ));
    }
    let itxt = vec![(PNG_KEYWORD.to_string(), payload_text)];
    embed_text_chunks(png, &text, &itxt)
}

/// Insert or replace the payload chunks in an existing PNG for a parsed
/// payload.
pub fn embed_payload_in_png(
    png: &[u8],
    payload: &PicturePayload,
    include_metrics_chunk: bool,
) -> Result<Vec<u8>> {
    let value = payload.to_value()?;
    embed_value_in_png(png, &value, true, include_metrics_chunk)
}

fn same_number(a: &Value, b: Option<&Value>) -> bool {
    match (a, b) {
        (Value::Number(x), Some(Value::Number(y))) => match (x.as_f64(), y.as_f64()) {
            (Some(x), Some(y)) => x == y,
            _ => false,
        },
        _ => false,
    }
}

/// Extract and validate the Formularly payload embedded in a PNG.
pub fn payload_from_png(png: &[u8], verify_hash: bool, require_ast: bool) -> Result<PicturePayload> {
    let info = parse_png(png, false)
        .map_err(|error| PictureError::payload(format!("invalid PNG: {error}")))?;
    let raw = info
        .itxt
        .get(PNG_KEYWORD)
        .or_else(|| info.text.get(PNG_KEYWORD))
        .ok_or_else(|| PictureError::payload("PNG carries no Formularly equation payload"))?;
    let payload = PicturePayload::from_json_bytes(raw.as_bytes(), verify_hash, require_ast)?;
    if let Some(metrics_text) = info
        .text
        .get(PNG_METRICS_KEYWORD)
        .or_else(|| info.itxt.get(PNG_METRICS_KEYWORD))
    {
        let stored: Value = serde_json::from_str(metrics_text)
            .map_err(|_| PictureError::payload("formularly.metrics chunk is not valid JSON"))?;
        if let Some(stored_map) = stored.as_object() {
            let render = payload
                .render
                .as_object()
                .ok_or_else(|| PictureError::payload("render must be an object"))?;
            for key in [
                "dpi",
                "px_width",
                "px_height",
                "width_pt",
                "height_pt",
                "depth_pt",
                "baseline_record_16ths",
                "position_halfpoints",
                "width_emu",
                "height_emu",
                "width_twips",
                "height_twips",
            ] {
                if let Some(stored_value) = stored_map.get(key) {
                    if !same_number(stored_value, render.get(key)) {
                        return Err(PictureError::payload(format!(
                            "PNG metrics chunk disagrees with payload render.{key}"
                        )));
                    }
                }
            }
        }
    }
    let render_width = payload
        .render
        .get("px_width")
        .and_then(Value::as_u64)
        .unwrap_or(0) as u32;
    let render_height = payload
        .render
        .get("px_height")
        .and_then(Value::as_u64)
        .unwrap_or(0) as u32;
    if info.width != render_width || info.height != render_height {
        return Err(PictureError::payload(
            "PNG pixel size disagrees with payload render size",
        ));
    }
    Ok(payload)
}

/// Like [`payload_from_png`] but returns `None` when the PNG carries no
/// payload keyword.
pub fn try_payload_from_png(
    png: &[u8],
    verify_hash: bool,
    require_ast: bool,
) -> Result<Option<PicturePayload>> {
    let info = parse_png(png, false)
        .map_err(|error| PictureError::payload(format!("invalid PNG: {error}")))?;
    let has = info.itxt.contains_key(PNG_KEYWORD) || info.text.contains_key(PNG_KEYWORD);
    if !has {
        return Ok(None);
    }
    payload_from_png(png, verify_hash, require_ast).map(Some)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn png_codec_roundtrip_chunks_and_validation() {
        let (w, h) = (7u32, 5u32);
        let pixels: Vec<u8> = (0..(w * h * 4)).map(|i| ((i * 7) % 256) as u8).collect();
        let png = encode_rgba_png(
            w,
            h,
            &pixels,
            &[
                ("Software", "Formularly 0.4.1.0"),
                (PNG_METRICS_KEYWORD, r#"{"dpi":96}"#),
            ],
            &[(PNG_KEYWORD, r#"{"value":"x±1"}"#)],
        )
        .unwrap();
        assert!(png.starts_with(&PNG_SIGNATURE));
        let info = parse_png(&png, true).unwrap();
        assert_eq!((info.width, info.height, info.color_type, info.bit_depth), (w, h, 6, 8));
        assert_eq!(info.text["Software"], "Formularly 0.4.1.0");
        assert_eq!(info.itxt[PNG_KEYWORD], r#"{"value":"x±1"}"#);
        let (dw, dh, decoded) = decode_rgba(&png).unwrap();
        assert_eq!((dw, dh), (w, h));
        assert_eq!(decoded, pixels);

        let mut broken = png.clone();
        broken[PNG_SIGNATURE.len() + 12] ^= 0xFF;
        assert!(parse_png(&broken, false).is_err());

        assert!(encode_rgba_png(2, 2, &[0u8; 3], &[], &[]).is_err());
    }

    #[test]
    fn png_codec_supports_compressed_itxt_and_ztxt_reads() {
        let png = encode_rgba_png(1, 1, &[0, 0, 0, 0], &[], &[]).unwrap();
        let compressed = itxt_chunk("formularly.equation", "{\"a\":\"±\"}", true, "en", "").unwrap();
        let ztxt = {
            let mut data = b"Comment".to_vec();
            data.push(0);
            data.push(0);
            data.extend_from_slice(&zlib_compress(b"hello").unwrap());
            make_chunk("zTXt", &data).unwrap()
        };
        // Insert both chunks right after IHDR.
        let chunks = iter_chunks(&png).unwrap();
        let mut out = PNG_SIGNATURE.to_vec();
        out.extend_from_slice(&make_chunk("IHDR", &chunks[0].data).unwrap());
        out.extend_from_slice(&compressed);
        out.extend_from_slice(&ztxt);
        for chunk in &chunks[1..] {
            out.extend_from_slice(&make_chunk(&chunk.chunk_type, &chunk.data).unwrap());
        }
        let info = parse_png(&out, false).unwrap();
        assert_eq!(info.itxt["formularly.equation"], "{\"a\":\"±\"}");
        assert_eq!(info.text["Comment"], "hello");
    }

    #[test]
    fn text_chunks_reject_invalid_keywords_and_non_latin1() {
        assert!(text_chunk("", "x").is_err());
        assert!(text_chunk(" two spaces", "x").is_err());
        assert!(text_chunk("double  space", "x").is_err());
        assert!(text_chunk("ok", "→").is_err());
        assert!(check_keyword("a".repeat(80).as_str()).is_err());
        assert!(text_chunk("Software", "plain").is_ok());
    }

    #[test]
    fn crc32_known_vector() {
        assert_eq!(crc32(b"123456789"), 0xCBF4_3926);
    }
}
