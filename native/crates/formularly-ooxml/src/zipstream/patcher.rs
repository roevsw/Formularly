//! Incremental, streaming patch writer for ZIP / OOXML packages.
//!
//! Untouched entries are copied from the source archive as raw compressed
//! bytes in bounded chunks; only rewritten or new entries are compressed.
//! Saving writes a temporary file next to the destination, verifies its
//! central directory and CRCs, and atomically replaces the destination.

use std::collections::{HashMap, HashSet};
use std::fs::File;
use std::io::Write;
use std::path::{Path, PathBuf};

use crc32fast::Hasher;

use super::archive::{ZipArchive, DEFAULT_CHUNK};
use super::errors::ZipStreamError;
use super::format::{
    build_central_header, build_local_header, deflate_bytes, dos_datetime, encode_name, validate_part_name,
    Entry, DEFAULT_EXTERNAL_ATTR, METHOD_DEFLATED, METHOD_STORED, SIG_EOCD, SIG_ZIP64_EOCD,
    SIG_ZIP64_LOCATOR, UNIX_VERSION, ZIP64_COUNT_LIMIT, ZIP64_LIMIT, ZIP_EPOCH,
};

/// Names that differ between the source archive and the current state.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct PackageDiff {
    pub added: Vec<String>,
    pub modified: Vec<String>,
    pub removed: Vec<String>,
    pub comment_changed: bool,
}

impl PackageDiff {
    pub fn is_empty(&self) -> bool {
        self.added.is_empty() && self.modified.is_empty() && self.removed.is_empty() && !self.comment_changed
    }

    pub fn as_json(&self) -> serde_json::Value {
        serde_json::json!({
            "added": self.added,
            "modified": self.modified,
            "removed": self.removed,
            "comment_changed": self.comment_changed,
        })
    }
}

#[derive(Debug, Clone)]
pub struct StagedPart {
    pub name: String,
    pub compress_type: u16,
    pub file_size: u64,
    pub crc32: u32,
    pub data: Option<Vec<u8>>,
    pub spill_path: Option<PathBuf>,
}

impl StagedPart {
    pub fn read_all(&self) -> Result<Vec<u8>, ZipStreamError> {
        if let Some(data) = &self.data {
            return Ok(data.clone());
        }
        match &self.spill_path {
            Some(path) => Ok(std::fs::read(path)?),
            None => Ok(Vec::new()),
        }
    }

    pub fn cleanup(&mut self) {
        if let Some(path) = self.spill_path.take() {
            let _ = std::fs::remove_file(path);
        }
        self.data = None;
    }
}

/// Options for opening a patcher.
#[derive(Debug, Clone)]
pub struct PatcherOptions {
    pub chunk_size: usize,
    pub spill_threshold: usize,
    pub temp_dir: Option<PathBuf>,
    pub zip64_limit: u64,
    pub zip64_count_limit: usize,
    pub compression_level: u32,
    pub max_entry_size: Option<u64>,
}

impl Default for PatcherOptions {
    fn default() -> Self {
        Self {
            chunk_size: DEFAULT_CHUNK,
            spill_threshold: 1 << 20,
            temp_dir: None,
            zip64_limit: ZIP64_LIMIT,
            zip64_count_limit: ZIP64_COUNT_LIMIT,
            compression_level: 6,
            max_entry_size: None,
        }
    }
}

static COUNTER: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

fn unique_suffix() -> String {
    let n = COUNTER.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
    format!("{}-{}", std::process::id(), n)
}

/// Open a package, stage part changes and commit them incrementally.
pub struct PackagePatcher {
    chunk_size: usize,
    spill_threshold: usize,
    temp_dir: Option<PathBuf>,
    zip64_limit: u64,
    zip64_count_limit: usize,
    compression_level: u32,
    max_entry_size: Option<u64>,
    source_path: Option<PathBuf>,
    source_bytes: Option<Vec<u8>>,
    archive: Option<ZipArchive>,
    original_entries: Vec<Entry>,
    original_by_name: HashMap<String, Entry>,
    order: Vec<String>,
    staged: HashMap<String, StagedPart>,
    removed: HashSet<String>,
    comment: Vec<u8>,
    original_comment: Vec<u8>,
    spill_dir: Option<PathBuf>,
    closed: bool,
}

impl PackagePatcher {
    pub fn open(source: Option<&Path>, options: PatcherOptions) -> Result<Self, ZipStreamError> {
        if options.compression_level > 9 {
            return Err(ZipStreamError::invalid("compression_level must be between 0 and 9"));
        }
        let mut patcher = Self {
            chunk_size: options.chunk_size.max(4096),
            spill_threshold: options.spill_threshold,
            temp_dir: options.temp_dir,
            zip64_limit: options.zip64_limit,
            zip64_count_limit: options.zip64_count_limit,
            compression_level: options.compression_level,
            max_entry_size: options.max_entry_size,
            source_path: source.map(|p| p.to_path_buf()),
            source_bytes: None,
            archive: None,
            original_entries: Vec::new(),
            original_by_name: HashMap::new(),
            order: Vec::new(),
            staged: HashMap::new(),
            removed: HashSet::new(),
            comment: Vec::new(),
            original_comment: Vec::new(),
            spill_dir: None,
            closed: false,
        };
        if source.is_some() {
            let archive = patcher.open_archive()?;
            patcher.adopt_archive(archive);
        }
        Ok(patcher)
    }

    pub fn from_bytes(data: &[u8], options: PatcherOptions) -> Result<Self, ZipStreamError> {
        if options.compression_level > 9 {
            return Err(ZipStreamError::invalid("compression_level must be between 0 and 9"));
        }
        let mut patcher = Self {
            chunk_size: options.chunk_size.max(4096),
            spill_threshold: options.spill_threshold,
            temp_dir: options.temp_dir,
            zip64_limit: options.zip64_limit,
            zip64_count_limit: options.zip64_count_limit,
            compression_level: options.compression_level,
            max_entry_size: options.max_entry_size,
            source_path: None,
            source_bytes: Some(data.to_vec()),
            archive: None,
            original_entries: Vec::new(),
            original_by_name: HashMap::new(),
            order: Vec::new(),
            staged: HashMap::new(),
            removed: HashSet::new(),
            comment: Vec::new(),
            original_comment: Vec::new(),
            spill_dir: None,
            closed: false,
        };
        let archive = patcher.open_archive()?;
        patcher.adopt_archive(archive);
        Ok(patcher)
    }

    fn open_archive(&self) -> Result<ZipArchive, ZipStreamError> {
        if let Some(path) = &self.source_path {
            return ZipArchive::open(path, self.chunk_size, self.max_entry_size, None, true);
        }
        if let Some(bytes) = &self.source_bytes {
            return ZipArchive::from_bytes(bytes, self.chunk_size, self.max_entry_size, None, true);
        }
        Err(ZipStreamError::format("package has no source archive"))
    }

    fn ensure_archive(&mut self) -> Result<&mut ZipArchive, ZipStreamError> {
        if self.archive.is_none() {
            let archive = self.open_archive()?;
            self.archive = Some(archive);
        }
        Ok(self.archive.as_mut().unwrap())
    }

    fn adopt_archive(&mut self, archive: ZipArchive) {
        self.original_entries = archive.entries.clone();
        self.original_by_name = archive
            .entries
            .iter()
            .map(|e| (e.name.clone(), e.clone()))
            .collect();
        self.order = archive.entries.iter().map(|e| e.name.clone()).collect();
        self.comment = archive.comment.clone();
        self.original_comment = archive.comment.clone();
        self.archive = Some(archive);
    }

    // -- state helpers -----------------------------------------------------

    fn spill_directory(&mut self) -> Result<PathBuf, ZipStreamError> {
        if self.spill_dir.is_none() {
            let base = match &self.temp_dir {
                Some(dir) => {
                    std::fs::create_dir_all(dir)?;
                    dir.clone()
                }
                None => std::env::temp_dir(),
            };
            let dir = base.join(format!("zipstream-{}", unique_suffix()));
            std::fs::create_dir_all(&dir)?;
            self.spill_dir = Some(dir);
        }
        Ok(self.spill_dir.clone().unwrap())
    }

    fn cleanup_spill_dir(&mut self) {
        if let Some(dir) = self.spill_dir.take() {
            let _ = std::fs::remove_dir_all(dir);
        }
    }

    // -- queries -----------------------------------------------------------

    pub fn names(&self, include_dirs: bool) -> Vec<String> {
        self.order
            .iter()
            .filter(|n| !self.removed.contains(*n) && (include_dirs || !n.ends_with('/')))
            .cloned()
            .collect()
    }

    pub fn has(&self, name: &str) -> bool {
        if self.removed.contains(name) {
            return false;
        }
        self.staged.contains_key(name) || self.original_by_name.contains_key(name)
    }

    pub fn stat(&self, name: &str) -> Result<serde_json::Value, ZipStreamError> {
        if !self.has(name) {
            return Err(ZipStreamError::not_found(name));
        }
        if let Some(part) = self.staged.get(name) {
            return Ok(serde_json::json!({
                "name": name,
                "file_size": part.file_size,
                "compress_size": serde_json::Value::Null,
                "compress_type": part.compress_type,
                "crc32": part.crc32,
                "date_time": ZIP_EPOCH,
                "modified": self.original_by_name.contains_key(name),
                "added": !self.original_by_name.contains_key(name),
            }));
        }
        let entry = &self.original_by_name[name];
        Ok(serde_json::json!({
            "name": name,
            "file_size": entry.file_size,
            "compress_size": entry.compress_size,
            "compress_type": entry.compress_type,
            "crc32": entry.crc32,
            "date_time": entry.date_time,
            "modified": false,
            "added": false,
        }))
    }

    pub fn changes(&self) -> PackageDiff {
        let mut added = Vec::new();
        let mut modified = Vec::new();
        for name in &self.order {
            if !self.staged.contains_key(name) {
                continue;
            }
            if self.original_by_name.contains_key(name) {
                modified.push(name.clone());
            } else {
                added.push(name.clone());
            }
        }
        let removed: Vec<String> = self
            .order
            .iter()
            .filter(|n| self.removed.contains(*n) && self.original_by_name.contains_key(*n))
            .cloned()
            .collect();
        PackageDiff {
            added,
            modified,
            removed,
            comment_changed: self.comment != self.original_comment,
        }
    }

    pub fn changed_names(&self) -> Vec<String> {
        let diff = self.changes();
        let mut out = diff.added;
        out.extend(diff.modified);
        out.extend(diff.removed);
        out
    }

    // -- reading -----------------------------------------------------------

    pub fn read_bytes(&mut self, name: &str, max_bytes: Option<u64>, verify_crc: bool) -> Result<Vec<u8>, ZipStreamError> {
        if !self.has(name) {
            return Err(ZipStreamError::not_found(name));
        }
        if let Some(part) = self.staged.get(name) {
            if let Some(limit) = max_bytes {
                if part.file_size > limit {
                    return Err(ZipStreamError::size_limit(format!(
                        "{}: size {} exceeds limit {}",
                        name, part.file_size, limit
                    )));
                }
            }
            return part.read_all();
        }
        self.ensure_archive()?.read_bytes(name, verify_crc, max_bytes)
    }

    pub fn iter_chunks(
        &mut self,
        name: &str,
        chunk_size: Option<usize>,
        verify_crc: bool,
        max_entry_size: Option<u64>,
    ) -> Result<Vec<Vec<u8>>, ZipStreamError> {
        if !self.has(name) {
            return Err(ZipStreamError::not_found(name));
        }
        let size = chunk_size.unwrap_or(self.chunk_size).max(1024);
        if let Some(part) = self.staged.get(name) {
            if let Some(limit) = max_entry_size {
                if part.file_size > limit {
                    return Err(ZipStreamError::size_limit(format!("{}: size exceeds limit", name)));
                }
            }
            let data = part.read_all()?;
            return Ok(data.chunks(size).map(|c| c.to_vec()).collect());
        }
        self.ensure_archive()?.iter_chunks(name, Some(size), verify_crc, max_entry_size)
    }

    pub fn read_file(&mut self, name: &str, dest: &Path, overwrite: bool) -> Result<PathBuf, ZipStreamError> {
        if !self.has(name) {
            return Err(ZipStreamError::not_found(name));
        }
        if dest.exists() && !overwrite {
            return Err(ZipStreamError::Io(format!("file exists: {}", dest.display())));
        }
        if let Some(parent) = dest.parent() {
            std::fs::create_dir_all(parent)?;
        }
        let data = self.read_bytes(name, None, true)?;
        std::fs::write(dest, data)?;
        Ok(dest.to_path_buf())
    }

    // -- writing -----------------------------------------------------------

    pub fn write_bytes(&mut self, name: &str, data: &[u8], compress_type: u16) -> Result<bool, ZipStreamError> {
        validate_part_name(name)?;
        let chunks = vec![data.to_vec()];
        let mut iter = chunks.into_iter();
        self.stage(name, &mut iter, compress_type)
    }

    pub fn write_chunks(
        &mut self,
        name: &str,
        chunks: &mut dyn Iterator<Item = Vec<u8>>,
        compress_type: u16,
    ) -> Result<bool, ZipStreamError> {
        validate_part_name(name)?;
        self.stage(name, chunks, compress_type)
    }

    pub fn write_file(&mut self, name: &str, source: &Path, compress_type: u16) -> Result<bool, ZipStreamError> {
        validate_part_name(name)?;
        let data = std::fs::read(source)?;
        self.write_bytes(name, &data, compress_type)
    }

    fn stage(&mut self, name: &str, chunks: &mut dyn Iterator<Item = Vec<u8>>, compress_type: u16) -> Result<bool, ZipStreamError> {
        if compress_type != METHOD_STORED && compress_type != METHOD_DEFLATED {
            return Err(ZipStreamError::invalid(format!("unsupported compression method: {}", compress_type)));
        }
        let mut crc = Hasher::new();
        let mut total: u64 = 0;
        let mut buffer: Vec<u8> = Vec::new();
        let mut spill_path: Option<PathBuf> = None;
        let mut spill_file: Option<File> = None;
        let result: Result<bool, ZipStreamError> = (|| {
            for chunk in chunks {
                crc.update(&chunk);
                total += chunk.len() as u64;
                if let Some(file) = spill_file.as_mut() {
                    file.write_all(&chunk)?;
                } else {
                    buffer.extend_from_slice(&chunk);
                    if buffer.len() > self.spill_threshold {
                        let dir = self.spill_directory()?;
                        let path = dir.join(format!("part-{}.raw", unique_suffix()));
                        let mut file = File::create(&path)?;
                        file.write_all(&buffer)?;
                        buffer.clear();
                        spill_path = Some(path);
                        spill_file = Some(file);
                    }
                }
            }
            if let Some(file) = spill_file.as_mut() {
                file.flush()?;
            }
            spill_file = None;
            let crc_value = crc.clone().finalize();
            if let Some(original) = self.original_by_name.get(name) {
                if !original.is_dir() && original.file_size == total && original.crc32 == crc_value {
                    if let Some(path) = &spill_path {
                        let _ = std::fs::remove_file(path);
                    }
                    if let Some(mut old) = self.staged.remove(name) {
                        old.cleanup();
                    }
                    self.removed.remove(name);
                    return Ok(false);
                }
            }
            let data = if spill_path.is_none() { Some(std::mem::take(&mut buffer)) } else { None };
            if let Some(mut old) = self.staged.remove(name) {
                old.cleanup();
            }
            self.staged.insert(
                name.to_string(),
                StagedPart {
                    name: name.to_string(),
                    compress_type,
                    file_size: total,
                    crc32: crc_value,
                    data,
                    spill_path: spill_path.clone(),
                },
            );
            if !self.order.contains(&name.to_string()) {
                self.order.push(name.to_string());
            }
            self.removed.remove(name);
            Ok(true)
        })();
        if result.is_err() {
            if let Some(file) = spill_file.take() {
                drop(file);
                if let Some(path) = &spill_path {
                    let _ = std::fs::remove_file(path);
                }
            }
        }
        result
    }

    pub fn delete(&mut self, name: &str) -> bool {
        if let Some(mut part) = self.staged.remove(name) {
            part.cleanup();
            if self.original_by_name.contains_key(name) {
                self.removed.insert(name.to_string());
            } else {
                self.order.retain(|n| n != name);
            }
            return true;
        }
        if self.original_by_name.contains_key(name) && !self.removed.contains(name) {
            self.removed.insert(name.to_string());
            return true;
        }
        false
    }

    pub fn set_comment(&mut self, comment: Option<&[u8]>) -> Result<(), ZipStreamError> {
        let bytes = comment.unwrap_or(&[]).to_vec();
        if bytes.len() > 0xFFFF {
            return Err(ZipStreamError::invalid("archive comment is too long"));
        }
        self.comment = bytes;
        Ok(())
    }

    fn write_staged(&mut self, out: &mut dyn Write, part: &StagedPart, offset: u64) -> Result<Entry, ZipStreamError> {
        let (raw_name, utf8_flag) = encode_name(&part.name)?;
        let flags = utf8_flag;
        let method = part.compress_type;
        let dose = dos_datetime(ZIP_EPOCH);
        let crc = part.crc32;
        let file_size = part.file_size;
        let (comp_bytes, comp_size) = if method == METHOD_STORED {
            (None, file_size)
        } else {
            let data = part.read_all()?;
            let compressed = deflate_bytes(&data, self.compression_level)?;
            let size = compressed.len() as u64;
            (Some(compressed), size)
        };
        let zip64 = file_size >= self.zip64_limit || comp_size >= self.zip64_limit;
        let version_made = ((UNIX_VERSION as u16) << 8) | if zip64 { 45 } else { 20 };
        let version_needed = if zip64 { 45 } else { 20 };
        let header = build_local_header(&raw_name, flags, method, dose, crc, comp_size, file_size, zip64, version_needed);
        out.write_all(&header)?;
        let data_offset = offset + header.len() as u64;
        if method == METHOD_STORED {
            let data = part.read_all()?;
            out.write_all(&data)?;
        } else if let Some(compressed) = comp_bytes {
            out.write_all(&compressed)?;
        }
        Ok(Entry {
            name: part.name.clone(),
            raw_name,
            flags,
            compress_type: method,
            date_time: ZIP_EPOCH,
            crc32: crc,
            compress_size: comp_size,
            file_size,
            local_header_offset: offset,
            internal_attr: 0,
            external_attr: DEFAULT_EXTERNAL_ATTR,
            version_made_by: version_made,
            version_needed,
            comment: Vec::new(),
            extra: Vec::new(),
            disk_start: 0,
            data_offset,
            local_record_length: header.len() as u64 + comp_size,
            has_data_descriptor: false,
            zip64_sizes: zip64,
        })
    }

    /// Write the package to `output` (or its source path) atomically.
    pub fn commit(
        &mut self,
        output: Option<&Path>,
        verify: bool,
        comment: Option<&[u8]>,
        fsync: bool,
    ) -> Result<PathBuf, ZipStreamError> {
        if self.closed {
            return Err(ZipStreamError::format("package is closed"));
        }
        let target = match output {
            Some(path) => path.to_path_buf(),
            None => self
                .source_path
                .clone()
                .ok_or_else(|| ZipStreamError::invalid("an output path is required for a new package"))?,
        };
        if let Some(comment) = comment {
            self.set_comment(Some(comment))?;
        }
        let same = match &self.source_path {
            Some(source) => source == &target
                || (target.exists() && source.canonicalize().ok() == target.canonicalize().ok()),
            None => false,
        };
        let diff = self.changes();
        if same && diff.is_empty() {
            return Ok(target);
        }
        if let Some(parent) = target.parent() {
            if !parent.as_os_str().is_empty() {
                std::fs::create_dir_all(parent)?;
            }
        }
        let parent = target
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .map(|p| p.to_path_buf())
            .unwrap_or_else(|| PathBuf::from("."));
        let file_name = target.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_else(|| "package".into());
        let tmp_path = parent.join(format!(".{}.{}.tmp", file_name, unique_suffix()));
        let result: Result<PathBuf, ZipStreamError> = (|| {
            let mut out = File::create(&tmp_path)?;
            let offset: u64 = 0;
            let _ = offset;
            let mut current_offset: u64 = 0;
            let mut new_entries: Vec<Entry> = Vec::new();
            let order = self.order.clone();
            for name in order {
                if self.removed.contains(&name) {
                    continue;
                }
                let entry = if let Some(part) = self.staged.get(&name).cloned() {
                    self.write_staged(&mut out, &part, current_offset)?
                } else {
                    let original = self.original_by_name.get(&name).cloned().unwrap();
                    if self.archive.is_none() {
                        let archive = self.open_archive()?;
                        self.archive = Some(archive);
                    }
                    let archive = self.archive.as_mut().unwrap();
                    archive.copy_range(&mut out, original.local_header_offset, original.local_record_length, Some(self.chunk_size))?;
                    let mut entry = original.with_offset(current_offset);
                    entry.local_record_length = original.local_record_length;
                    entry.data_offset = current_offset + (original.data_offset - original.local_header_offset);
                    entry
                };
                current_offset += entry.local_record_length;
                new_entries.push(entry);
            }
            let cd_offset = current_offset;
            let mut cd_size: u64 = 0;
            for entry in &new_entries {
                let record = build_central_header(entry, entry.local_header_offset, self.zip64_limit)?;
                out.write_all(&record)?;
                cd_size += record.len() as u64;
            }
            let count = new_entries.len();
            let needs_zip64 = count >= self.zip64_count_limit || cd_size >= self.zip64_limit || cd_offset >= self.zip64_limit;
            if needs_zip64 {
                let z64_offset = cd_offset + cd_size;
                let mut rec = Vec::new();
                rec.extend_from_slice(&SIG_ZIP64_EOCD.to_le_bytes());
                rec.extend_from_slice(&44u64.to_le_bytes());
                rec.extend_from_slice(&(((UNIX_VERSION as u16) << 8) | 45).to_le_bytes());
                rec.extend_from_slice(&45u16.to_le_bytes());
                rec.extend_from_slice(&0u32.to_le_bytes());
                rec.extend_from_slice(&0u32.to_le_bytes());
                rec.extend_from_slice(&(count as u64).to_le_bytes());
                rec.extend_from_slice(&(count as u64).to_le_bytes());
                rec.extend_from_slice(&cd_size.to_le_bytes());
                rec.extend_from_slice(&cd_offset.to_le_bytes());
                out.write_all(&rec)?;
                let mut loc = Vec::new();
                loc.extend_from_slice(&SIG_ZIP64_LOCATOR.to_le_bytes());
                loc.extend_from_slice(&0u32.to_le_bytes());
                loc.extend_from_slice(&z64_offset.to_le_bytes());
                loc.extend_from_slice(&1u32.to_le_bytes());
                out.write_all(&loc)?;
                let mut eocd = Vec::new();
                eocd.extend_from_slice(&SIG_EOCD.to_le_bytes());
                eocd.extend_from_slice(&0u16.to_le_bytes());
                eocd.extend_from_slice(&0u16.to_le_bytes());
                eocd.extend_from_slice(&0xFFFFu16.to_le_bytes());
                eocd.extend_from_slice(&0xFFFFu16.to_le_bytes());
                eocd.extend_from_slice(&0xFFFF_FFFFu32.to_le_bytes());
                eocd.extend_from_slice(&0xFFFF_FFFFu32.to_le_bytes());
                eocd.extend_from_slice(&(self.comment.len() as u16).to_le_bytes());
                out.write_all(&eocd)?;
            } else {
                let mut eocd = Vec::new();
                eocd.extend_from_slice(&SIG_EOCD.to_le_bytes());
                eocd.extend_from_slice(&0u16.to_le_bytes());
                eocd.extend_from_slice(&0u16.to_le_bytes());
                eocd.extend_from_slice(&(count as u16).to_le_bytes());
                eocd.extend_from_slice(&(count as u16).to_le_bytes());
                eocd.extend_from_slice(&(cd_size as u32).to_le_bytes());
                eocd.extend_from_slice(&(cd_offset as u32).to_le_bytes());
                eocd.extend_from_slice(&(self.comment.len() as u16).to_le_bytes());
                out.write_all(&eocd)?;
            }
            if !self.comment.is_empty() {
                out.write_all(&self.comment)?;
            }
            out.flush()?;
            if fsync {
                let _ = out.sync_all();
            }
            drop(out);
            self.archive = None;
            if verify {
                let mut check = ZipArchive::open(&tmp_path, self.chunk_size, self.max_entry_size, None, true)?;
                let report = check.verify(true, None);
                if report["ok"].as_bool() != Some(true) {
                    let errors: Vec<String> = report["errors"]
                        .as_array()
                        .map(|items| items.iter().filter_map(|v| v.as_str().map(|s| s.to_string())).collect())
                        .unwrap_or_default();
                    return Err(ZipStreamError::integrity(format!(
                        "written package failed verification: {}",
                        errors.into_iter().take(5).collect::<Vec<_>>().join("; ")
                    )));
                }
            }
            std::fs::rename(&tmp_path, &target)?;
            if fsync {
                if let Some(dir) = target.parent() {
                    if let Ok(handle) = File::open(dir) {
                        let _ = handle.sync_all();
                    }
                }
            }
            self.source_path = Some(target.clone());
            self.source_bytes = None;
            for part in self.staged.values_mut() {
                part.cleanup();
            }
            self.staged.clear();
            self.removed.clear();
            self.cleanup_spill_dir();
            let archive = self.open_archive()?;
            self.adopt_archive(archive);
            Ok(target)
        })();
        if result.is_err() {
            let _ = std::fs::remove_file(&tmp_path);
        }
        result
    }

    pub fn save(&mut self, output: Option<&Path>) -> Result<PathBuf, ZipStreamError> {
        self.commit(output, true, None, true)
    }

    pub fn close(&mut self) {
        if self.closed {
            return;
        }
        self.closed = true;
        for part in self.staged.values_mut() {
            part.cleanup();
        }
        self.staged.clear();
        self.cleanup_spill_dir();
        self.archive = None;
    }
}

impl Drop for PackagePatcher {
    fn drop(&mut self) {
        self.close();
    }
}
