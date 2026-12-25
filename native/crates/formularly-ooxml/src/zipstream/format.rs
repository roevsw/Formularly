//! ZIP record structures and helpers shared by the reader and the patcher.
//!
//! The module works on classic ZIP records and ZIP64 extensions as used by
//! `.docx` and `.pptx` packages.

use crc32fast::Hasher;

use super::errors::ZipStreamError;

pub const SIG_LOCAL: u32 = 0x0403_4B50;
pub const SIG_CENTRAL: u32 = 0x0201_4B50;
pub const SIG_EOCD: u32 = 0x0605_4B50;
pub const SIG_ZIP64_EOCD: u32 = 0x0606_4B50;
pub const SIG_ZIP64_LOCATOR: u32 = 0x0706_4B50;
pub const SIG_DESCRIPTOR: u32 = 0x0807_4B50;

pub const FLAG_ENCRYPTED: u16 = 0x0001;
pub const FLAG_DATA_DESCRIPTOR: u16 = 0x0008;
pub const FLAG_UTF8: u16 = 0x0800;

pub const METHOD_STORED: u16 = 0;
pub const METHOD_DEFLATED: u16 = 8;
pub const SUPPORTED_METHODS: [u16; 2] = [METHOD_STORED, METHOD_DEFLATED];

/// Keep offsets and sizes below the signed 32-bit ceiling.
pub const ZIP64_LIMIT: u64 = (1u64 << 31) - 1;
pub const ZIP64_COUNT_LIMIT: usize = 0xFFFF;
pub const MAX_COMMENT: usize = 0xFFFF;
pub const MAX_NAME: usize = 0xFFFF;

pub const ZIP_EPOCH: (i32, u32, u32, u32, u32, u32) = (2020, 1, 1, 0, 0, 0);
pub const DEFAULT_EXTERNAL_ATTR: u32 = 0o600 << 16;
pub const UNIX_VERSION: u8 = 3;

pub const LOCAL_HEADER_SIZE: usize = 30;
pub const CENTRAL_HEADER_SIZE: usize = 46;
pub const EOCD_SIZE: usize = 22;
pub const ZIP64_EOCD_SIZE: usize = 56;
pub const ZIP64_LOCATOR_SIZE: usize = 20;

pub type DateTime = (i32, u32, u32, u32, u32, u32);

/// Convert `(year, month, day, hour, minute, second)` to DOS time/date words.
pub fn dos_datetime(date_time: DateTime) -> (u16, u16) {
    let (mut year, month, day, hour, minute, second) = date_time;
    if year < 1980 {
        year = 1980;
    }
    if year > 2107 {
        year = 2107;
    }
    let month = month.clamp(1, 12) as u16;
    let day = day.clamp(1, 31) as u16;
    let hour = hour.min(23) as u16;
    let minute = minute.min(59) as u16;
    let second = second.min(59) as u16;
    let dos_time = (hour << 11) | (minute << 5) | (second / 2);
    let dos_date = (((year - 1980) as u16) << 9) | (month << 5) | day;
    (dos_time, dos_date)
}

/// Convert DOS time/date words back to a tuple.
pub fn dos_to_datetime(dos_time: u16, dos_date: u16) -> DateTime {
    let second = ((dos_time & 0x1F) * 2) as u32;
    let minute = ((dos_time >> 5) & 0x3F) as u32;
    let hour = ((dos_time >> 11) & 0x1F) as u32;
    let day = (dos_date & 0x1F) as u32;
    let month = ((dos_date >> 5) & 0x0F) as u32;
    let year = (((dos_date >> 9) & 0x7F) as i32) + 1980;
    (year, month, day, hour, minute, second)
}

/// Split an extra-field blob into `(field_id, payload)` pairs.
pub fn iter_extra(extra: &[u8]) -> Result<Vec<(u16, Vec<u8>)>, ZipStreamError> {
    let mut out = Vec::new();
    let mut pos = 0usize;
    while pos < extra.len() {
        if pos + 4 > extra.len() {
            return Err(ZipStreamError::format("truncated extra field header"));
        }
        let field_id = u16::from_le_bytes([extra[pos], extra[pos + 1]]);
        let length = u16::from_le_bytes([extra[pos + 2], extra[pos + 3]]) as usize;
        pos += 4;
        if pos + length > extra.len() {
            return Err(ZipStreamError::format("truncated extra field payload"));
        }
        out.push((field_id, extra[pos..pos + length].to_vec()));
        pos += length;
    }
    Ok(out)
}

/// Rebuild `extra` without the given field ids, preserving order.
pub fn strip_extra(extra: &[u8], field_ids: &[u16]) -> Result<Vec<u8>, ZipStreamError> {
    if extra.is_empty() {
        return Ok(Vec::new());
    }
    let mut out = Vec::new();
    for (field_id, payload) in iter_extra(extra)? {
        if field_ids.contains(&field_id) {
            continue;
        }
        out.extend_from_slice(&field_id.to_le_bytes());
        out.extend_from_slice(&(payload.len() as u16).to_le_bytes());
        out.extend_from_slice(&payload);
    }
    Ok(out)
}

fn cp437_to_string(raw: &[u8]) -> String {
    // Code page 437: ASCII stays as is; the high half maps to the classic
    // box-drawing, accented and symbol glyphs used by DOS archives.
    const HIGH: [char; 128] = [
        '\u{00C7}', '\u{00FC}', '\u{00E9}', '\u{00E2}', '\u{00E4}', '\u{00E0}', '\u{00E5}', '\u{00E7}',
        '\u{00EA}', '\u{00EB}', '\u{00E8}', '\u{00EF}', '\u{00EE}', '\u{00EC}', '\u{00C4}', '\u{00C5}',
        '\u{00C9}', '\u{00E6}', '\u{00C6}', '\u{00F4}', '\u{00F6}', '\u{00F2}', '\u{00FB}', '\u{00F9}',
        '\u{00FF}', '\u{00D6}', '\u{00DC}', '\u{00A2}', '\u{00A3}', '\u{00A5}', '\u{20A7}', '\u{0192}',
        '\u{00E1}', '\u{00ED}', '\u{00F3}', '\u{00FA}', '\u{00F1}', '\u{00D1}', '\u{00AA}', '\u{00BA}',
        '\u{00BF}', '\u{2310}', '\u{00AC}', '\u{00BD}', '\u{00BC}', '\u{00A1}', '\u{00AB}', '\u{00BB}',
        '\u{2591}', '\u{2592}', '\u{2593}', '\u{2502}', '\u{2524}', '\u{2561}', '\u{2562}', '\u{2556}',
        '\u{2555}', '\u{2563}', '\u{2551}', '\u{2557}', '\u{255D}', '\u{255C}', '\u{255B}', '\u{2510}',
        '\u{2514}', '\u{2534}', '\u{252C}', '\u{251C}', '\u{2500}', '\u{253C}', '\u{255E}', '\u{255F}',
        '\u{255A}', '\u{2554}', '\u{2569}', '\u{2566}', '\u{2560}', '\u{2550}', '\u{256C}', '\u{2567}',
        '\u{2568}', '\u{2564}', '\u{2565}', '\u{2559}', '\u{2558}', '\u{2552}', '\u{2553}', '\u{256B}',
        '\u{256A}', '\u{2518}', '\u{250C}', '\u{2588}', '\u{2584}', '\u{258C}', '\u{2590}', '\u{2580}',
        '\u{03B1}', '\u{00DF}', '\u{0393}', '\u{03C0}', '\u{03A3}', '\u{03C3}', '\u{00B5}', '\u{03C4}',
        '\u{03A6}', '\u{0398}', '\u{03A9}', '\u{03B4}', '\u{221E}', '\u{03C6}', '\u{03B5}', '\u{2229}',
        '\u{2261}', '\u{00B1}', '\u{2265}', '\u{2264}', '\u{2320}', '\u{2321}', '\u{00F7}', '\u{2248}',
        '\u{00B0}', '\u{2219}', '\u{00B7}', '\u{221A}', '\u{207F}', '\u{00B2}', '\u{25A0}', '\u{00A0}',
    ];
    raw.iter()
        .map(|&b| {
            if b < 0x80 {
                b as char
            } else {
                HIGH[(b - 0x80) as usize]
            }
        })
        .collect()
}

/// Decode an entry name using the UTF-8 flag or the Info-ZIP Unicode path.
pub fn decode_name(raw: &[u8], flags: u16, extra: &[u8]) -> Result<String, ZipStreamError> {
    if flags & FLAG_UTF8 != 0 {
        return String::from_utf8(raw.to_vec())
            .map_err(|err| ZipStreamError::format(format!("invalid UTF-8 entry name: {}", err)));
    }
    let fields = if extra.is_empty() { Vec::new() } else { iter_extra(extra).unwrap_or_default() };
    let mut crc_hasher = Hasher::new();
    crc_hasher.update(raw);
    let name_crc = crc_hasher.finalize();
    for (field_id, payload) in fields {
        if field_id == 0x7075 && payload.len() >= 5 {
            let version = payload[0];
            let stored_crc = u32::from_le_bytes([payload[1], payload[2], payload[3], payload[4]]);
            if version == 1 && stored_crc == name_crc {
                if let Ok(text) = String::from_utf8(payload[5..].to_vec()) {
                    return Ok(text);
                }
                break;
            }
        }
    }
    Ok(cp437_to_string(raw))
}

/// Encode a new entry name; return `(bytes, utf8_flag)`.
pub fn encode_name(name: &str) -> Result<(Vec<u8>, u16), ZipStreamError> {
    if name.is_ascii() {
        if name.len() > MAX_NAME {
            return Err(ZipStreamError::invalid("entry name is too long for a ZIP record"));
        }
        return Ok((name.as_bytes().to_vec(), 0));
    }
    let raw = name.as_bytes().to_vec();
    if raw.len() > MAX_NAME {
        return Err(ZipStreamError::invalid("entry name is too long for a ZIP record"));
    }
    Ok((raw, FLAG_UTF8))
}

/// Check a part name for safe use as a new OOXML package part.
pub fn validate_part_name(name: &str) -> Result<String, ZipStreamError> {
    if name.is_empty() {
        return Err(ZipStreamError::invalid("part name must be a non-empty string"));
    }
    if name.contains('\0') {
        return Err(ZipStreamError::invalid("part name contains a NUL byte"));
    }
    if name.contains('\\') {
        return Err(ZipStreamError::invalid("part name must use forward slashes"));
    }
    if name.starts_with('/') || name.ends_with('/') {
        return Err(ZipStreamError::invalid("part name must be relative and must not end with '/'"));
    }
    for segment in name.split('/') {
        if matches!(segment, "" | "." | "..") {
            return Err(ZipStreamError::invalid(format!(
                "invalid segment {:?} in part name {:?}",
                segment, name
            )));
        }
    }
    if name.len() > MAX_NAME {
        return Err(ZipStreamError::invalid("part name is too long"));
    }
    Ok(name.to_string())
}

/// Metadata for one archive entry (central-directory view).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Entry {
    pub name: String,
    pub raw_name: Vec<u8>,
    pub flags: u16,
    pub compress_type: u16,
    pub date_time: DateTime,
    pub crc32: u32,
    pub compress_size: u64,
    pub file_size: u64,
    pub local_header_offset: u64,
    pub internal_attr: u16,
    pub external_attr: u32,
    pub version_made_by: u16,
    pub version_needed: u16,
    pub comment: Vec<u8>,
    pub extra: Vec<u8>,
    pub disk_start: u32,
    /// Derived from the local header; not stored in the central directory.
    pub data_offset: u64,
    pub local_record_length: u64,
    pub has_data_descriptor: bool,
    pub zip64_sizes: bool,
}

impl Entry {
    pub fn is_dir(&self) -> bool {
        self.name.ends_with('/')
    }

    pub fn with_offset(&self, offset: u64) -> Entry {
        let shift = offset as i64 - self.local_header_offset as i64;
        let mut out = self.clone();
        out.local_header_offset = offset;
        out.data_offset = (self.data_offset as i64 + shift) as u64;
        out
    }
}

/// Build a 30-byte local file header plus name and any extra field.
pub fn build_local_header(
    entry_name: &[u8],
    flags: u16,
    method: u16,
    dose: (u16, u16),
    crc: u32,
    compress_size: u64,
    file_size: u64,
    zip64: bool,
    version_needed: u16,
) -> Vec<u8> {
    let (dos_time, dos_date) = dose;
    let (extra, comp_field, size_field, version) = if zip64 {
        let mut extra = Vec::new();
        extra.extend_from_slice(&0x0001u16.to_le_bytes());
        extra.extend_from_slice(&16u16.to_le_bytes());
        extra.extend_from_slice(&file_size.to_le_bytes());
        extra.extend_from_slice(&compress_size.to_le_bytes());
        (extra, 0xFFFF_FFFFu32, 0xFFFF_FFFFu32, version_needed.max(45))
    } else {
        (Vec::new(), compress_size as u32, file_size as u32, version_needed)
    };
    let mut out = Vec::with_capacity(30 + entry_name.len() + extra.len());
    out.extend_from_slice(&SIG_LOCAL.to_le_bytes());
    out.extend_from_slice(&version.to_le_bytes());
    out.extend_from_slice(&flags.to_le_bytes());
    out.extend_from_slice(&method.to_le_bytes());
    out.extend_from_slice(&dos_time.to_le_bytes());
    out.extend_from_slice(&dos_date.to_le_bytes());
    out.extend_from_slice(&crc.to_le_bytes());
    out.extend_from_slice(&comp_field.to_le_bytes());
    out.extend_from_slice(&size_field.to_le_bytes());
    out.extend_from_slice(&(entry_name.len() as u16).to_le_bytes());
    out.extend_from_slice(&(extra.len() as u16).to_le_bytes());
    out.extend_from_slice(entry_name);
    out.extend_from_slice(&extra);
    out
}

/// Build one central-directory record for `entry` at a new offset.
pub fn build_central_header(entry: &Entry, offset: u64, zip64_limit: u64) -> Result<Vec<u8>, ZipStreamError> {
    let raw_name = if entry.raw_name.is_empty() {
        entry.name.as_bytes().to_vec()
    } else {
        entry.raw_name.clone()
    };
    let mut extra = if entry.extra.is_empty() {
        Vec::new()
    } else {
        strip_extra(&entry.extra, &[0x0001])?
    };
    let mut offset_field = offset;
    let mut size_field = entry.file_size;
    let mut comp_field = entry.compress_size;
    let needs_zip64 = entry.file_size >= zip64_limit
        || entry.compress_size >= zip64_limit
        || offset >= zip64_limit
        || entry.disk_start > 0xFFFF;
    let mut version_needed = entry.version_needed;
    if needs_zip64 {
        if entry.disk_start > 0xFFFF {
            return Err(ZipStreamError::format("multi-disk archives are not supported"));
        }
        let mut zip64_extra = Vec::new();
        zip64_extra.extend_from_slice(&0x0001u16.to_le_bytes());
        zip64_extra.extend_from_slice(&24u16.to_le_bytes());
        zip64_extra.extend_from_slice(&entry.file_size.to_le_bytes());
        zip64_extra.extend_from_slice(&entry.compress_size.to_le_bytes());
        zip64_extra.extend_from_slice(&offset.to_le_bytes());
        zip64_extra.extend_from_slice(&extra);
        extra = zip64_extra;
        size_field = 0xFFFF_FFFF;
        comp_field = 0xFFFF_FFFF;
        offset_field = 0xFFFF_FFFF;
        version_needed = version_needed.max(45);
    }
    if raw_name.len() > MAX_NAME {
        return Err(ZipStreamError::format(format!("entry name too long: {:?}", entry.name)));
    }
    if extra.len() > 0xFFFF {
        return Err(ZipStreamError::format(format!("extra field too long for {:?}", entry.name)));
    }
    if entry.comment.len() > MAX_COMMENT {
        return Err(ZipStreamError::format(format!("comment too long for {:?}", entry.name)));
    }
    let (dos_time, dos_date) = dos_datetime(entry.date_time);
    let version_made_by = if entry.version_made_by == 0 {
        ((UNIX_VERSION as u16) << 8) | 20
    } else {
        entry.version_made_by
    };
    let mut out = Vec::with_capacity(46 + raw_name.len() + extra.len() + entry.comment.len());
    out.extend_from_slice(&SIG_CENTRAL.to_le_bytes());
    out.extend_from_slice(&version_made_by.to_le_bytes());
    out.extend_from_slice(&version_needed.to_le_bytes());
    out.extend_from_slice(&(entry.flags & 0xFFFF).to_le_bytes());
    out.extend_from_slice(&(entry.compress_type & 0xFFFF).to_le_bytes());
    out.extend_from_slice(&dos_time.to_le_bytes());
    out.extend_from_slice(&dos_date.to_le_bytes());
    out.extend_from_slice(&(entry.crc32 & 0xFFFF_FFFF).to_le_bytes());
    out.extend_from_slice(&(comp_field as u32).to_le_bytes());
    out.extend_from_slice(&(size_field as u32).to_le_bytes());
    out.extend_from_slice(&(raw_name.len() as u16).to_le_bytes());
    out.extend_from_slice(&(extra.len() as u16).to_le_bytes());
    out.extend_from_slice(&(entry.comment.len() as u16).to_le_bytes());
    out.extend_from_slice(&0u16.to_le_bytes());
    out.extend_from_slice(&entry.internal_attr.to_le_bytes());
    out.extend_from_slice(&entry.external_attr.to_le_bytes());
    out.extend_from_slice(&(offset_field as u32).to_le_bytes());
    out.extend_from_slice(&raw_name);
    out.extend_from_slice(&extra);
    out.extend_from_slice(&entry.comment);
    Ok(out)
}

/// Raw-deflate a byte slice at the given compression level.
pub fn deflate_bytes(data: &[u8], level: u32) -> Result<Vec<u8>, ZipStreamError> {
    use std::io::Write;
    let mut encoder = flate2::write::DeflateEncoder::new(Vec::new(), flate2::Compression::new(level.min(9)));
    encoder.write_all(data).map_err(|err| ZipStreamError::integrity(format!("deflate error: {}", err)))?;
    encoder.finish().map_err(|err| ZipStreamError::integrity(format!("deflate error: {}", err)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dos_datetime_round_trip_and_clamping() {
        assert_eq!(dos_datetime((2020, 1, 1, 0, 0, 0)), (0, 20513));
        let (t, d) = dos_datetime((2024, 12, 31, 23, 59, 59));
        assert_eq!(dos_to_datetime(t, d), (2024, 12, 31, 23, 59, 58));
        let (t, d) = dos_datetime((1970, 13, 40, 30, 70, 70));
        assert_eq!(dos_to_datetime(t, d), (1980, 12, 31, 23, 59, 58));
    }

    #[test]
    fn extra_fields_round_trip() {
        let mut extra = Vec::new();
        extra.extend_from_slice(&0x0001u16.to_le_bytes());
        extra.extend_from_slice(&4u16.to_le_bytes());
        extra.extend_from_slice(b"abcd");
        extra.extend_from_slice(&0x7075u16.to_le_bytes());
        extra.extend_from_slice(&2u16.to_le_bytes());
        extra.extend_from_slice(b"xy");
        let fields = iter_extra(&extra).unwrap();
        assert_eq!(fields.len(), 2);
        assert_eq!(fields[0], (0x0001, b"abcd".to_vec()));
        let stripped = strip_extra(&extra, &[0x0001]).unwrap();
        assert_eq!(iter_extra(&stripped).unwrap(), vec![(0x7075, b"xy".to_vec())]);
        assert!(iter_extra(&[1, 2]).is_err());
    }

    #[test]
    fn name_decoding_and_validation() {
        assert_eq!(decode_name(b"word/document.xml", 0, &[]).unwrap(), "word/document.xml");
        assert_eq!(decode_name("é".as_bytes(), FLAG_UTF8, &[]).unwrap(), "é");
        let (raw, flags) = encode_name("word/é.xml").unwrap();
        assert_eq!(flags, FLAG_UTF8);
        assert_eq!(decode_name(&raw, flags, &[]).unwrap(), "word/é.xml");
        assert_eq!(decode_name(&[0x82], 0, &[]).unwrap(), "é");
        assert!(validate_part_name("word/document.xml").is_ok());
        for bad in ["", "/abs", "a/", "a\\b", "a//b", "../x", "a/./b", "a\0b"] {
            assert!(validate_part_name(bad).is_err(), "{:?}", bad);
        }
    }
}
