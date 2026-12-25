//! Bounded OPC container intake, relationship target checks and safe extraction.
//!
//! `open_package` reads a ZIP/.docx/.pptx archive once, enforcing entry count,
//! per-entry and total size limits, compression-ratio limits, duplicate-name
//! and unsafe-path checks, and capping every read while it happens.  A header
//! that lies about its size cannot make the reader allocate more than the
//! limits allow.

use std::collections::HashMap;
use std::io::Read;
use std::path::{Path, PathBuf};

use super::errors::EqGuardError;
use super::limits::ArchiveLimits;

const CHUNK: usize = 64 * 1024;

#[derive(Debug, Clone)]
pub struct ZipEntry {
    pub name: String,
    pub size: usize,
    pub compressed_size: usize,
    pub compress_type: u16,
    pub crc: u32,
    pub is_dir: bool,
    pub data: Vec<u8>,
}

#[derive(Debug, Clone, Default, PartialEq)]
pub struct ArchiveStats {
    pub entries: usize,
    pub files: usize,
    pub dirs: usize,
    pub archive_bytes: usize,
    pub compressed_bytes: usize,
    pub uncompressed_bytes: usize,
    pub max_ratio: f64,
}

impl ArchiveStats {
    pub fn to_json(&self) -> serde_json::Value {
        serde_json::json!({
            "entries": self.entries,
            "files": self.files,
            "dirs": self.dirs,
            "archive_bytes": self.archive_bytes,
            "compressed_bytes": self.compressed_bytes,
            "uncompressed_bytes": self.uncompressed_bytes,
            "max_ratio": (self.max_ratio * 1000.0).round() / 1000.0,
        })
    }
}

/// In-memory view of a validated OPC package.
#[derive(Debug, Clone)]
pub struct BoundedPackage {
    entries: Vec<ZipEntry>,
    index: HashMap<String, usize>,
    pub limits: ArchiveLimits,
    pub stats: ArchiveStats,
}

impl BoundedPackage {
    pub fn names(&self) -> Vec<String> {
        self.entries.iter().map(|e| e.name.clone()).collect()
    }

    pub fn name_refs(&self) -> Vec<&str> {
        self.entries.iter().map(|e| e.name.as_str()).collect()
    }

    pub fn has(&self, name: &str) -> bool {
        self.index.contains_key(name)
    }

    pub fn read(&self, name: &str) -> Result<&[u8], EqGuardError> {
        self.index
            .get(name)
            .map(|&i| self.entries[i].data.as_slice())
            .ok_or_else(|| EqGuardError::archive("zip.missing_part", format!("no such part: {}", name)))
    }

    pub fn entry(&self, name: &str) -> Option<&ZipEntry> {
        self.index.get(name).map(|&i| &self.entries[i])
    }

    pub fn size(&self, name: &str) -> Option<usize> {
        self.entry(name).map(|e| e.size)
    }

    pub fn entries(&self) -> &[ZipEntry] {
        &self.entries
    }

    pub fn parts(&self) -> HashMap<String, Vec<u8>> {
        self.entries.iter().map(|e| (e.name.clone(), e.data.clone())).collect()
    }
}

fn is_reserved_device(stem: &str) -> bool {
    matches!(stem, "CON" | "PRN" | "AUX" | "NUL")
        || (stem.len() == 4
            && (stem.starts_with("COM") || stem.starts_with("LPT"))
            && stem.as_bytes()[3].is_ascii_digit()
            && stem.as_bytes()[3] != b'0')
}

fn check_segment(segment: &str) -> Result<(), EqGuardError> {
    if segment.chars().count() > 255 {
        return Err(EqGuardError::archive("zip.name_too_long", "path segment exceeds 255 characters"));
    }
    if segment.ends_with('.') || segment.ends_with(' ') {
        return Err(EqGuardError::archive(
            "zip.unsafe_path",
            format!("segment ends with dot or space: {:?}", segment),
        ));
    }
    for ch in segment.chars() {
        let code = ch as u32;
        if code < 0x20 || code == 0x7f {
            return Err(EqGuardError::archive("zip.unsafe_path", "control character in part name"));
        }
        if matches!(ch, '<' | '>' | ':' | '"' | '|' | '?' | '*') {
            return Err(EqGuardError::archive(
                "zip.unsafe_path",
                format!("forbidden character {:?} in part name", ch),
            ));
        }
    }
    let stem = segment
        .split('.')
        .next()
        .unwrap_or("")
        .trim_end_matches(' ')
        .to_uppercase();
    if is_reserved_device(&stem) {
        return Err(EqGuardError::archive(
            "zip.unsafe_path",
            format!("reserved device name {:?}", segment),
        ));
    }
    Ok(())
}

fn has_scheme_prefix(text: &str) -> bool {
    let bytes = text.as_bytes();
    if bytes.is_empty() || !bytes[0].is_ascii_alphabetic() {
        return false;
    }
    for (index, &b) in bytes.iter().enumerate().skip(1) {
        if b == b':' {
            return index > 0;
        }
        if !(b.is_ascii_alphanumeric() || matches!(b, b'+' | b'.' | b'-')) {
            return false;
        }
    }
    false
}

fn percent_decode_strict(text: &str) -> Result<String, EqGuardError> {
    let bytes = text.as_bytes();
    let mut out: Vec<u8> = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' && i + 2 < bytes.len() {
            let hi = (bytes[i + 1] as char).to_digit(16);
            let lo = (bytes[i + 2] as char).to_digit(16);
            if let (Some(hi), Some(lo)) = (hi, lo) {
                out.push(((hi << 4) | lo) as u8);
                i += 3;
                continue;
            }
        }
        out.push(bytes[i]);
        i += 1;
    }
    String::from_utf8(out)
        .map_err(|_| EqGuardError::archive("zip.unsafe_path", "invalid percent encoding"))
}

/// Validate one ZIP/OPC part name; return it unchanged or an `ArchiveError`.
pub fn validate_part_name(name: &str, limits: Option<&ArchiveLimits>, allow_dir: bool) -> Result<String, EqGuardError> {
    let default = ArchiveLimits::default();
    let lim = limits.unwrap_or(&default);
    if name.is_empty() {
        return Err(EqGuardError::archive("zip.unsafe_path", "empty part name"));
    }
    if name.chars().count() > lim.max_name_length {
        return Err(EqGuardError::archive(
            "zip.name_too_long",
            format!("part name longer than {}", lim.max_name_length),
        ));
    }
    for ch in name.chars() {
        let code = ch as u32;
        if code < 0x20 || code == 0x7f {
            return Err(EqGuardError::archive("zip.unsafe_path", "control character in part name"));
        }
        if ch == '\\' {
            return Err(EqGuardError::archive("zip.unsafe_path", "backslash in part name"));
        }
    }
    if name.starts_with('/') {
        return Err(EqGuardError::archive("zip.unsafe_path", "absolute part name"));
    }
    let core: &str = if let Some(stripped) = name.strip_suffix('/') {
        if !allow_dir {
            return Err(EqGuardError::archive("zip.unsafe_path", "directory entry used as a part name"));
        }
        stripped
    } else {
        name
    };
    if core.is_empty() {
        return Err(EqGuardError::archive("zip.unsafe_path", "empty part name"));
    }
    let segments: Vec<&str> = core.split('/').collect();
    if segments.len() > lim.max_path_depth {
        return Err(EqGuardError::archive("zip.path_too_deep", "part name has too many segments"));
    }
    let decoded = if name.contains('%') {
        let decoded = percent_decode_strict(name)?;
        if decoded != name {
            if decoded.matches('/').count() != name.matches('/').count() || decoded.contains('\\') {
                return Err(EqGuardError::archive("zip.unsafe_path", "encoded path separator in part name"));
            }
        }
        decoded
    } else {
        name.to_string()
    };
    let core_decoded = decoded.strip_suffix('/').unwrap_or(&decoded);
    let decoded_segments: Vec<&str> = core_decoded.split('/').collect();
    if decoded_segments.len() != segments.len() {
        return Err(EqGuardError::archive("zip.unsafe_path", "encoded path separator in part name"));
    }
    for (raw_seg, seg) in segments.iter().zip(decoded_segments.iter()) {
        if matches!(*seg, "" | "." | "..") {
            return Err(EqGuardError::archive(
                "zip.unsafe_path",
                format!("unsafe path segment {:?}", seg),
            ));
        }
        let bytes = seg.as_bytes();
        if bytes.len() >= 2 && bytes[0].is_ascii_alphabetic() && bytes[1] == b':' {
            return Err(EqGuardError::archive("zip.unsafe_path", "drive or scheme prefix in part name"));
        }
        if has_scheme_prefix(seg) {
            return Err(EqGuardError::archive("zip.unsafe_path", "drive or scheme prefix in part name"));
        }
        check_segment(seg)?;
        if raw_seg != seg {
            check_segment(raw_seg)?;
        }
    }
    Ok(name.to_string())
}

/// Wrap an in-memory part map with the same validation as `open_package`.
pub fn bounded_package_from_parts(
    parts: &[(String, Vec<u8>)],
    limits: Option<&ArchiveLimits>,
) -> Result<BoundedPackage, EqGuardError> {
    let default = ArchiveLimits::default();
    let lim = limits.unwrap_or(&default).clone();
    let mut entries: Vec<ZipEntry> = Vec::new();
    let mut index: HashMap<String, usize> = HashMap::new();
    let mut seen: HashMap<String, String> = HashMap::new();
    let mut stats = ArchiveStats::default();
    let mut total = 0usize;
    for (name, data) in parts {
        validate_part_name(name, Some(&lim), false)?;
        let key = name.to_lowercase();
        if seen.contains_key(&key) {
            return Err(EqGuardError::archive(
                "zip.duplicate_entry",
                format!("duplicate entry {:?}", name),
            ));
        }
        seen.insert(key, name.clone());
        if data.len() > lim.max_entry_bytes {
            return Err(EqGuardError::archive(
                "zip.entry_too_large",
                format!("entry {:?} exceeds per-entry limit", name),
            ));
        }
        total += data.len();
        if total > lim.max_total_bytes {
            return Err(EqGuardError::archive("zip.package_too_large", "contents exceed limit"));
        }
        stats.files += 1;
        stats.uncompressed_bytes += data.len();
        let crc = crc32fast::hash(data);
        let entry = ZipEntry {
            name: name.clone(),
            size: data.len(),
            compressed_size: data.len(),
            compress_type: 0,
            crc,
            is_dir: false,
            data: data.clone(),
        };
        index.insert(name.clone(), entries.len());
        entries.push(entry);
    }
    stats.entries = stats.files;
    stats.archive_bytes = total;
    Ok(BoundedPackage { entries, index, limits: lim, stats })
}

enum Source<'a> {
    Bytes(&'a [u8]),
    Path(&'a Path),
}

fn read_source<'a>(source: &'a Source<'a>, lim: &ArchiveLimits) -> Result<Vec<u8>, EqGuardError> {
    let raw = match source {
        Source::Bytes(data) => data.to_vec(),
        Source::Path(path) => {
            let meta = std::fs::metadata(path)
                .map_err(|err| EqGuardError::archive("zip.unreadable", err.to_string()))?;
            if meta.len() as usize > lim.max_archive_bytes {
                return Err(EqGuardError::archive(
                    "zip.package_too_large",
                    format!("archive exceeds {} bytes", lim.max_archive_bytes),
                ));
            }
            std::fs::read(path).map_err(|err| EqGuardError::archive("zip.unreadable", err.to_string()))?
        }
    };
    if raw.len() > lim.max_archive_bytes {
        return Err(EqGuardError::archive(
            "zip.package_too_large",
            format!("archive exceeds {} bytes", lim.max_archive_bytes),
        ));
    }
    Ok(raw)
}

fn map_zip_error(name: &str, err: zip::result::ZipError) -> EqGuardError {
    let message = err.to_string();
    let lower = message.to_lowercase();
    let code = if lower.contains("password") || lower.contains("encrypt") {
        "zip.encrypted"
    } else if lower.contains("crc") {
        "zip.crc"
    } else {
        "zip.invalid"
    };
    EqGuardError::archive(code, format!("{:?}: {}", name, message))
}

/// Open a ZIP/OOXML package under bounded, defensive rules.
pub fn open_package_bytes(raw: &[u8], limits: Option<&ArchiveLimits>) -> Result<BoundedPackage, EqGuardError> {
    open_package_source(Source::Bytes(raw), limits)
}

/// Open a ZIP/OOXML package from a file path under bounded rules.
pub fn open_package_path(path: &Path, limits: Option<&ArchiveLimits>) -> Result<BoundedPackage, EqGuardError> {
    open_package_source(Source::Path(path), limits)
}

fn open_package_source(source: Source<'_>, limits: Option<&ArchiveLimits>) -> Result<BoundedPackage, EqGuardError> {
    let default = ArchiveLimits::default();
    let lim = limits.unwrap_or(&default).clone();
    let raw = read_source(&source, &lim)?;
    let cursor = std::io::Cursor::new(raw.as_slice());
    let mut archive = zip::ZipArchive::new(cursor)
        .map_err(|err| EqGuardError::archive("zip.invalid", err.to_string()))?;
    let count = archive.len();
    if count > lim.max_entries {
        return Err(EqGuardError::archive(
            "zip.too_many_entries",
            format!("archive has more than {} entries", lim.max_entries),
        ));
    }
    let mut entries: Vec<ZipEntry> = Vec::new();
    let mut index: HashMap<String, usize> = HashMap::new();
    let mut seen: HashMap<String, String> = HashMap::new();
    let mut stats = ArchiveStats { entries: count, archive_bytes: raw.len(), ..Default::default() };
    let mut total = 0usize;
    for i in 0..count {
        let (name, is_dir, is_encrypted, compression, size, compressed_size, crc, unix_mode, is_symlink) = {
            let file = archive
                .by_index_raw(i)
                .map_err(|err| map_zip_error("", err))?;
            (
                file.name().to_string(),
                file.is_dir(),
                file.encrypted(),
                file.compression(),
                file.size(),
                file.compressed_size(),
                file.crc32(),
                file.unix_mode(),
                file.is_symlink(),
            )
        };
        let is_dir = is_dir || name.ends_with('/');
        validate_part_name(&name, Some(&lim), is_dir)?;
        let key = name.to_lowercase();
        if seen.contains_key(&key) {
            return Err(EqGuardError::archive(
                "zip.duplicate_entry",
                format!("duplicate entry {:?}", name),
            ));
        }
        seen.insert(key, name.clone());
        if is_encrypted && !lim.allow_encrypted {
            return Err(EqGuardError::archive(
                "zip.encrypted",
                format!("encrypted entry {:?}", name),
            ));
        }
        let method = match compression {
            zip::CompressionMethod::Stored => 0u16,
            zip::CompressionMethod::Deflated => 8u16,
            other => {
                if !lim.allow_unsupported_compression {
                    return Err(EqGuardError::archive(
                        "zip.unsupported_compression",
                        format!("compression method {:?} for {:?}", other, name),
                    ));
                }
                // Unknown methods cannot be decompressed by this build; report
                // them as invalid rather than silently returning wrong bytes.
                return Err(EqGuardError::archive(
                    "zip.unsupported_compression",
                    format!("compression method {:?} for {:?} is not available", other, name),
                ));
            }
        };
        if let Some(mode) = unix_mode {
            if is_symlink || (mode & 0o170000) == 0o120000 {
                return Err(EqGuardError::archive("zip.symlink_entry", format!("symlink entry {:?}", name)));
            }
        }
        if is_dir {
            if size != 0 {
                return Err(EqGuardError::archive("zip.invalid", format!("directory entry with data: {:?}", name)));
            }
            stats.dirs += 1;
            continue;
        }
        if size as usize > lim.max_entry_bytes {
            return Err(EqGuardError::archive(
                "zip.entry_too_large",
                format!("entry {:?} declares {} bytes", name, size),
            ));
        }
        if total + size as usize > lim.max_total_bytes {
            return Err(EqGuardError::archive("zip.package_too_large", "declared contents exceed limit"));
        }
        if size as usize >= lim.ratio_check_min_bytes {
            if compressed_size == 0 {
                return Err(EqGuardError::archive(
                    "zip.compression_ratio",
                    format!("entry {:?} has no compressed bytes", name),
                ));
            }
            let ratio = size as f64 / compressed_size as f64;
            if ratio > lim.max_compression_ratio {
                return Err(EqGuardError::archive(
                    "zip.compression_ratio",
                    format!("entry {:?} ratio {:.1} exceeds limit", name, ratio),
                ));
            }
        }
        let allowed = lim.max_entry_bytes.min(lim.max_total_bytes - total);
        let mut data: Vec<u8> = Vec::new();
        {
            let mut file = archive
                .by_index(i)
                .map_err(|err| map_zip_error(&name, err))?;
            let mut buffer = vec![0u8; CHUNK.min(allowed + 1)];
            loop {
                let want = CHUNK.min(allowed - data.len() + 1);
                if want == 0 {
                    break;
                }
                let mut handle = (&mut file).take(want as u64);
                let read = handle
                    .read(&mut buffer[..want])
                    .map_err(|err| map_zip_error(&name, zip::result::ZipError::Io(err)))?;
                if read == 0 {
                    break;
                }
                data.extend_from_slice(&buffer[..read]);
                if data.len() > allowed {
                    if data.len() > lim.max_entry_bytes {
                        return Err(EqGuardError::archive(
                            "zip.entry_too_large",
                            format!("entry {:?} exceeds per-entry limit", name),
                        ));
                    }
                    return Err(EqGuardError::archive(
                        "zip.package_too_large",
                        "uncompressed contents exceed limit",
                    ));
                }
            }
        }
        if data.len() != size as usize {
            return Err(EqGuardError::archive(
                "zip.size_mismatch",
                format!("entry {:?} declared {} bytes, read {}", name, size, data.len()),
            ));
        }
        total += data.len();
        stats.files += 1;
        stats.compressed_bytes += compressed_size as usize;
        stats.uncompressed_bytes += data.len();
        if compressed_size > 0 {
            let ratio = data.len() as f64 / compressed_size as f64;
            if ratio > stats.max_ratio {
                stats.max_ratio = ratio;
            }
        }
        let entry = ZipEntry {
            name: name.clone(),
            size: data.len(),
            compressed_size: compressed_size as usize,
            compress_type: method,
            crc,
            is_dir: false,
            data,
        };
        index.insert(name, entries.len());
        entries.push(entry);
    }
    Ok(BoundedPackage { entries, index, limits: lim, stats })
}

// ---------------------------------------------------------------------------
// Relationship targets
// ---------------------------------------------------------------------------

fn posix_split(part: &str) -> (&str, &str) {
    match part.rfind('/') {
        Some(index) => (&part[..index], &part[index + 1..]),
        None => ("", part),
    }
}

fn posix_dirname(part: &str) -> &str {
    posix_split(part).0
}

fn posix_join(base: &str, name: &str) -> String {
    if base.is_empty() {
        name.to_string()
    } else if base.ends_with('/') {
        format!("{}{}", base, name)
    } else {
        format!("{}/{}", base, name)
    }
}

fn posix_normpath(path: &str) -> String {
    let absolute = path.starts_with('/');
    let mut stack: Vec<&str> = Vec::new();
    for segment in path.split('/') {
        match segment {
            "" | "." => {}
            ".." => {
                if let Some(last) = stack.last() {
                    if *last != ".." {
                        stack.pop();
                        continue;
                    }
                }
                stack.push("..");
            }
            other => stack.push(other),
        }
    }
    let joined = stack.join("/");
    if absolute {
        format!("/{}", joined)
    } else if joined.is_empty() {
        ".".to_string()
    } else {
        joined
    }
}

pub fn rels_part_name(part: &str) -> String {
    if part.is_empty() {
        return "_rels/.rels".to_string();
    }
    let (dir, base) = posix_split(part);
    let name = format!("{}.rels", base);
    if dir.is_empty() {
        format!("_rels/{}", name)
    } else {
        format!("{}/_rels/{}", dir, name)
    }
}

pub fn source_from_rels(rels_name: &str) -> Option<String> {
    if rels_name == "_rels/.rels" {
        return Some(String::new());
    }
    let (dir, base) = posix_split(rels_name);
    let dir_base = dir.rsplit('/').next().unwrap_or("");
    if dir_base != "_rels" || !base.ends_with(".rels") {
        return None;
    }
    let parent = dir.rsplit_once('/').map(|(p, _)| p).unwrap_or("");
    let name = &base[..base.len() - ".rels".len()];
    if parent.is_empty() {
        Some(name.to_string())
    } else {
        Some(format!("{}/{}", parent, name))
    }
}

/// Resolve one relationship target; returns the part name or `None` for external.
pub fn resolve_target(
    source_part: &str,
    target: &str,
    limits: Option<&ArchiveLimits>,
    allow_external: bool,
) -> Result<Option<String>, EqGuardError> {
    let default = ArchiveLimits::default();
    let lim = limits.unwrap_or(&default);
    if target.is_empty() {
        return Err(EqGuardError::archive("rel.empty_target", "relationship target is empty"));
    }
    if target.trim() != target || target.chars().count() > 4096 {
        return Err(EqGuardError::archive(
            "rel.invalid_target",
            "relationship target has whitespace or is too long",
        ));
    }
    if target.chars().any(|ch| (ch as u32) < 0x20 || ch == '\u{7f}') {
        return Err(EqGuardError::archive("rel.unsafe_target", "control character in relationship target"));
    }
    if target.contains('\\') {
        return Err(EqGuardError::archive("rel.unsafe_target", "backslash in relationship target"));
    }
    if target.starts_with("//") {
        return Err(EqGuardError::archive("rel.unsafe_target", "network path in relationship target"));
    }
    if has_scheme_prefix(target) && !target.starts_with('/') {
        let name = target.split(':').next().unwrap_or("").to_lowercase();
        if allow_external && matches!(name.as_str(), "http" | "https" | "mailto") {
            return Ok(None);
        }
        return Err(EqGuardError::archive(
            "rel.unsafe_scheme",
            format!("URI scheme {:?} in relationship target", name),
        ));
    }
    if target.contains('#') || target.contains('?') {
        return Err(EqGuardError::archive("rel.invalid_target", "query or fragment in relationship target"));
    }
    let decoded = percent_decode_strict(target)
        .map_err(|_| EqGuardError::archive("rel.unsafe_target", "invalid percent encoding"))?;
    if decoded != target {
        if decoded.matches('/').count() != target.matches('/').count() || decoded.contains('\\') {
            return Err(EqGuardError::archive("rel.unsafe_target", "encoded path separator in relationship target"));
        }
    }
    if decoded.chars().any(|ch| (ch as u32) < 0x20 || ch == '\u{7f}') {
        return Err(EqGuardError::archive("rel.unsafe_target", "control character in relationship target"));
    }
    let resolved = if let Some(stripped) = decoded.strip_prefix('/') {
        if stripped.starts_with('/') || stripped.is_empty() {
            return Err(EqGuardError::archive("rel.invalid_target", "invalid absolute part reference"));
        }
        stripped.to_string()
    } else {
        let base = posix_dirname(source_part);
        let joined = if base.is_empty() { decoded.clone() } else { posix_join(base, &decoded) };
        let normal = posix_normpath(&joined);
        if normal == "." || normal == ".." || normal.starts_with("../") || normal.starts_with('/') {
            return Err(EqGuardError::archive(
                "rel.path_traversal",
                format!("target {:?} escapes the package root", target),
            ));
        }
        normal
    };
    validate_part_name(&resolved, Some(lim), false)?;
    Ok(Some(resolved))
}

// ---------------------------------------------------------------------------
// Safe extraction
// ---------------------------------------------------------------------------

/// Write one package part below `dest_dir` without escaping it.
pub fn safe_extract(
    package: &BoundedPackage,
    part_name: &str,
    dest_dir: &Path,
    overwrite: bool,
) -> Result<PathBuf, EqGuardError> {
    validate_part_name(part_name, Some(&package.limits), false)?;
    if !package.has(part_name) {
        return Err(EqGuardError::extraction("extract.missing_part", format!("no such part: {}", part_name)));
    }
    let root = dest_dir;
    if let Ok(meta) = std::fs::symlink_metadata(root) {
        if meta.file_type().is_symlink() {
            return Err(EqGuardError::extraction("extract.symlink", "destination directory is a symlink"));
        }
    }
    std::fs::create_dir_all(root)
        .map_err(|err| EqGuardError::extraction("extract.io", err.to_string()))?;
    if let Ok(meta) = std::fs::symlink_metadata(root) {
        if meta.file_type().is_symlink() {
            return Err(EqGuardError::extraction("extract.symlink", "destination directory is a symlink"));
        }
    }
    let root_resolved = root
        .canonicalize()
        .map_err(|err| EqGuardError::extraction("extract.io", err.to_string()))?;
    let segments: Vec<&str> = part_name.split('/').collect();
    let mut current = root.to_path_buf();
    for seg in &segments[..segments.len() - 1] {
        let next = current.join(seg);
        if let Ok(meta) = std::fs::symlink_metadata(&next) {
            if meta.file_type().is_symlink() {
                return Err(EqGuardError::extraction("extract.symlink", format!("symlink in path: {}", next.display())));
            }
        }
        std::fs::create_dir_all(&next).map_err(|err| EqGuardError::extraction("extract.io", err.to_string()))?;
        let meta = std::fs::symlink_metadata(&next)
            .map_err(|err| EqGuardError::extraction("extract.io", err.to_string()))?;
        if !meta.is_dir() || meta.file_type().is_symlink() {
            return Err(EqGuardError::extraction("extract.unsafe_target", format!("not a directory: {}", next.display())));
        }
        current = next;
    }
    let target = current.join(segments[segments.len() - 1]);
    if let Ok(meta) = std::fs::symlink_metadata(&target) {
        if meta.file_type().is_symlink() {
            return Err(EqGuardError::extraction("extract.symlink", format!("refusing to replace symlink: {}", target.display())));
        }
        if meta.is_dir() {
            return Err(EqGuardError::extraction("extract.unsafe_target", format!("target is a directory: {}", target.display())));
        }
        if !overwrite {
            return Err(EqGuardError::extraction("extract.exists", format!("target already exists: {}", target.display())));
        }
    }
    let current_resolved = current
        .canonicalize()
        .map_err(|err| EqGuardError::extraction("extract.io", err.to_string()))?;
    if !current_resolved.starts_with(&root_resolved) {
        return Err(EqGuardError::extraction("extract.path_escape", "target escapes the destination directory"));
    }
    let data = package.read(part_name)?;
    let tmp_name = format!(".eqguard-{}-{}", std::process::id(), target.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default());
    let tmp = current.join(tmp_name);
    std::fs::write(&tmp, data).map_err(|err| EqGuardError::extraction("extract.io", err.to_string()))?;
    if let Err(err) = std::fs::rename(&tmp, &target) {
        let _ = std::fs::remove_file(&tmp);
        return Err(EqGuardError::extraction("extract.io", err.to_string()));
    }
    Ok(target)
}

/// Extract several parts below `dest_dir`.
pub fn extract_parts(
    package: &BoundedPackage,
    dest_dir: &Path,
    names: Option<&[&str]>,
    overwrite: bool,
) -> Result<Vec<PathBuf>, EqGuardError> {
    let chosen: Vec<String> = match names {
        Some(list) => list.iter().map(|s| s.to_string()).collect(),
        None => package.names(),
    };
    let mut out = Vec::new();
    for name in chosen {
        out.push(safe_extract(package, &name, dest_dir, overwrite)?);
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    fn zip_bytes(entries: &[(&str, &[u8])], method: zip::CompressionMethod) -> Vec<u8> {
        let mut cursor = std::io::Cursor::new(Vec::<u8>::new());
        {
            let mut writer = zip::ZipWriter::new(&mut cursor);
            let options = zip::write::SimpleFileOptions::default()
                .compression_method(method)
                .last_modified_time(zip::DateTime::from_date_and_time(2020, 1, 1, 0, 0, 0).unwrap());
            for (name, data) in entries {
                writer.start_file(*name, options).unwrap();
                writer.write_all(data).unwrap();
            }
            writer.finish().unwrap();
        }
        cursor.into_inner()
    }

    fn patch_flag(mut data: Vec<u8>, value: u16) -> Vec<u8> {
        let mut pos = 0;
        while let Some(idx) = data[pos..].windows(4).position(|w| w == b"PK\x03\x04") {
            let at = pos + idx;
            data[at + 6..at + 8].copy_from_slice(&value.to_le_bytes());
            pos = at + 4;
        }
        let mut pos = 0;
        while let Some(idx) = data[pos..].windows(4).position(|w| w == b"PK\x01\x02") {
            let at = pos + idx;
            data[at + 8..at + 10].copy_from_slice(&value.to_le_bytes());
            pos = at + 4;
        }
        data
    }

    fn patch_uncompressed_size(mut data: Vec<u8>, size: u32) -> Vec<u8> {
        let local = data.windows(4).position(|w| w == b"PK\x03\x04").unwrap();
        data[local + 22..local + 26].copy_from_slice(&size.to_le_bytes());
        let central = data.windows(4).position(|w| w == b"PK\x01\x02").unwrap();
        data[central + 24..central + 28].copy_from_slice(&size.to_le_bytes());
        data
    }

    #[test]
    fn reads_clean_package_in_order() {
        let raw = zip_bytes(&[("b.txt", b"bee"), ("a.txt", b"ay"), ("dir/c.txt", b"c")], zip::CompressionMethod::Deflated);
        let pkg = open_package_bytes(&raw, None).unwrap();
        assert_eq!(pkg.names(), vec!["b.txt", "a.txt", "dir/c.txt"]);
        assert_eq!(pkg.read("a.txt").unwrap(), b"ay");
        assert_eq!(pkg.read("dir/c.txt").unwrap(), b"c");
        assert!(pkg.has("b.txt"));
        assert!(!pkg.has("zzz"));
        assert_eq!(pkg.stats.files, 3);
        assert_eq!(pkg.stats.uncompressed_bytes, 6);
        assert!(pkg.read("missing").is_err());
    }

    #[test]
    fn reads_from_path() {
        let raw = zip_bytes(&[("a.txt", b"x")], zip::CompressionMethod::Deflated);
        let dir = std::env::temp_dir().join(format!("eqguard-zip-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("in.zip");
        std::fs::write(&path, &raw).unwrap();
        assert_eq!(open_package_path(&path, None).unwrap().read("a.txt").unwrap(), b"x");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn invalid_archive() {
        for data in [b"".as_slice(), b"not a zip", b"PK\x03\x04garbage"] {
            let err = open_package_bytes(data, None).unwrap_err();
            assert_eq!(err.code, "zip.invalid");
        }
    }

    #[test]
    fn entry_count_and_size_limits() {
        let raw = zip_bytes(&[("f0.txt", b"x"), ("f1.txt", b"x"), ("f2.txt", b"x"), ("f3.txt", b"x"), ("f4.txt", b"x")], zip::CompressionMethod::Deflated);
        let err = open_package_bytes(&raw, Some(&ArchiveLimits { max_entries: 3, ..Default::default() })).unwrap_err();
        assert_eq!(err.code, "zip.too_many_entries");
        let big = zip_bytes(&[("big.bin", &vec![b'A'; 5000])], zip::CompressionMethod::Deflated);
        let err = open_package_bytes(&big, Some(&ArchiveLimits { max_entry_bytes: 1000, ..Default::default() })).unwrap_err();
        assert_eq!(err.code, "zip.entry_too_large");
        let two = zip_bytes(&[("a.bin", &vec![b'A'; 800]), ("b.bin", &vec![b'B'; 800])], zip::CompressionMethod::Deflated);
        let err = open_package_bytes(&two, Some(&ArchiveLimits { max_total_bytes: 1000, ..Default::default() })).unwrap_err();
        assert_eq!(err.code, "zip.package_too_large");
        let err = open_package_bytes(&two, Some(&ArchiveLimits { max_archive_bytes: 10, ..Default::default() })).unwrap_err();
        assert_eq!(err.code, "zip.package_too_large");
    }

    #[test]
    fn compression_ratio_bomb() {
        let raw = zip_bytes(&[("bomb.bin", &vec![0u8; 2 * 1024 * 1024])], zip::CompressionMethod::Deflated);
        let err = open_package_bytes(
            &raw,
            Some(&ArchiveLimits { max_compression_ratio: 50.0, ratio_check_min_bytes: 1024, ..Default::default() }),
        )
        .unwrap_err();
        assert_eq!(err.code, "zip.compression_ratio");
    }

    #[test]
    fn lying_uncompressed_size_header() {
        let raw = zip_bytes(&[("a.txt", &vec![b'A'; 2000])], zip::CompressionMethod::Deflated);
        let larger = patch_uncompressed_size(raw.clone(), 5000);
        let err = open_package_bytes(&larger, None).unwrap_err();
        assert_eq!(err.code, "zip.size_mismatch");
        let smaller = patch_uncompressed_size(raw, 100);
        let err = open_package_bytes(&smaller, None).unwrap_err();
        assert!(
            matches!(err.code, "zip.crc" | "zip.invalid" | "zip.size_mismatch"),
            "{}",
            err.code
        );
    }

    #[test]
    fn encrypted_entry_is_refused() {
        let raw = patch_flag(zip_bytes(&[("a.txt", b"secret")], zip::CompressionMethod::Deflated), 1);
        let err = open_package_bytes(&raw, None).unwrap_err();
        assert_eq!(err.code, "zip.encrypted");
    }

    #[test]
    fn duplicate_entries_are_refused() {
        let raw = zip_bytes(&[("word/document.xml", b"<a/>"), ("Word/Document.xml", b"<b/>")], zip::CompressionMethod::Stored);
        let err = open_package_bytes(&raw, None).unwrap_err();
        assert_eq!(err.code, "zip.duplicate_entry");
    }

    #[test]
    fn part_name_validation() {
        for name in [
            "[Content_Types].xml",
            "_rels/.rels",
            "word/document.xml",
            "word/media/image1.png",
            "customXml/itemProps1.xml",
            "ppt/slides/_rels/slide1.xml.rels",
            "docProps/thumbnail.jpeg",
            "word/media/a b.svg",
        ] {
            assert_eq!(validate_part_name(name, None, false).unwrap(), name);
        }
        let bad = [
            "", "../evil.txt", "a/../../b", "/abs.txt", "a\\b", "C:/x", "a//b", "./a", "a/./b",
            "nul.txt", "NUL", "COM1", "lpt9.log", "a ", "a.", "a./b", "a:b", "a<b", "a>b",
            "a|b", "a?b", "a*b", "a\"b", "a\u{0}b", "a\u{1f}b", "a\u{7f}b", "%2e%2e/x", "a%2fb",
            "a%5cb", &"x".repeat(300), &vec!["d"; 20].join("/"),
        ];
        for name in bad {
            let err = validate_part_name(name, None, false).unwrap_err();
            assert!(
                matches!(err.code, "zip.unsafe_path" | "zip.name_too_long" | "zip.path_too_deep"),
                "{:?} -> {}",
                name,
                err.code
            );
        }
        assert_eq!(validate_part_name("word/", None, true).unwrap(), "word/");
        assert!(validate_part_name("word/", None, false).is_err());
        assert!(validate_part_name("../", None, true).is_err());
    }

    #[test]
    fn package_rejects_traversal_entry() {
        let raw = zip_bytes(&[("../evil.txt", b"x")], zip::CompressionMethod::Deflated);
        assert_eq!(open_package_bytes(&raw, None).unwrap_err().code, "zip.unsafe_path");
    }

    #[test]
    fn relationship_helpers() {
        assert_eq!(rels_part_name("word/document.xml"), "word/_rels/document.xml.rels");
        assert_eq!(rels_part_name(""), "_rels/.rels");
        assert_eq!(source_from_rels("word/_rels/document.xml.rels").as_deref(), Some("word/document.xml"));
        assert_eq!(source_from_rels("_rels/.rels").as_deref(), Some(""));
        assert_eq!(source_from_rels("word/_rels/bad.txt"), None);
        assert_eq!(resolve_target("word/document.xml", "media/image1.png", None, false).unwrap().as_deref(), Some("word/media/image1.png"));
        assert_eq!(resolve_target("word/document.xml", "/word/media/image1.png", None, false).unwrap().as_deref(), Some("word/media/image1.png"));
        assert_eq!(resolve_target("word/document.xml", "../customXml/item1.xml", None, false).unwrap().as_deref(), Some("customXml/item1.xml"));
        assert_eq!(resolve_target("", "word/document.xml", None, false).unwrap().as_deref(), Some("word/document.xml"));
        assert_eq!(resolve_target("word/document.xml", "https://example.org/x", None, true).unwrap(), None);
    }

    #[test]
    fn resolve_refuses_escapes_and_schemes() {
        let cases = [
            ("../../etc/passwd", "rel.path_traversal"),
            ("../..", "rel.path_traversal"),
            ("http://example.org/x", "rel.unsafe_scheme"),
            ("file:///etc/passwd", "rel.unsafe_scheme"),
            ("javascript:alert(1)", "rel.unsafe_scheme"),
            ("//server/share/x", "rel.unsafe_target"),
            ("a\\b", "rel.unsafe_target"),
            ("target?x=1", "rel.invalid_target"),
            ("target#frag", "rel.invalid_target"),
            ("", "rel.empty_target"),
            (" target", "rel.invalid_target"),
            ("%2e%2e/%2e%2e/etc/passwd", "rel.path_traversal"),
            ("a%5cb", "rel.unsafe_target"),
        ];
        for (target, code) in cases {
            let err = resolve_target("word/document.xml", target, None, false).unwrap_err();
            assert_eq!(err.code, code, "{:?}", target);
        }
    }

    #[test]
    fn extract_creates_dirs_and_respects_overwrite() {
        let parts = vec![
            ("word/document.xml".to_string(), b"<doc/>".to_vec()),
            ("word/media/image1.png".to_string(), b"PNGDATA".to_vec()),
        ];
        let pkg = bounded_package_from_parts(&parts, None).unwrap();
        let dir = std::env::temp_dir()
            .join(format!("eqguard-extract-test-{}", std::process::id()))
            .canonicalize()
            .unwrap_or_else(|_| std::env::temp_dir().join(format!("eqguard-extract-test-{}", std::process::id())));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let dir = dir.canonicalize().unwrap();
        let dest = safe_extract(&pkg, "word/media/image1.png", &dir, false).unwrap();
        assert_eq!(std::fs::read(&dest).unwrap(), b"PNGDATA");
        assert!(dest.starts_with(dir.canonicalize().unwrap()));
        let err = safe_extract(&pkg, "word/media/image1.png", &dir, false).unwrap_err();
        assert_eq!(err.code, "extract.exists");
        let dest2 = safe_extract(&pkg, "word/media/image1.png", &dir, true).unwrap();
        assert_eq!(std::fs::read(&dest2).unwrap(), b"PNGDATA");
        let err = safe_extract(&pkg, "word/nope.xml", &dir, false).unwrap_err();
        assert_eq!(err.code, "extract.missing_part");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[cfg(unix)]
    #[test]
    fn extract_refuses_symlink_escape() {
        let parts = vec![("word/document.xml".to_string(), b"<doc/>".to_vec())];
        let pkg = bounded_package_from_parts(&parts, None).unwrap();
        let dir = std::env::temp_dir().join(format!("eqguard-symlink-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let outside = dir.join("outside");
        let root = dir.join("root");
        std::fs::create_dir_all(&outside).unwrap();
        std::fs::create_dir_all(&root).unwrap();
        std::os::unix::fs::symlink(&outside, root.join("word")).unwrap();
        let err = safe_extract(&pkg, "word/document.xml", &root, false).unwrap_err();
        assert_eq!(err.code, "extract.symlink");
        assert!(!outside.join("document.xml").exists());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn bounded_package_from_parts_checks_limits() {
        let pkg = bounded_package_from_parts(&[("a/b.txt".to_string(), b"hello".to_vec())], None).unwrap();
        assert_eq!(pkg.read("a/b.txt").unwrap(), b"hello");
        assert!(bounded_package_from_parts(&[("../escape".to_string(), b"x".to_vec())], None).is_err());
        assert!(bounded_package_from_parts(
            &[("a".to_string(), vec![b'x'; 100])],
            Some(&ArchiveLimits { max_entry_bytes: 10, ..Default::default() })
        )
        .is_err());
    }
}
