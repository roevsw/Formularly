//! Random-access, bounded-memory reader for ZIP / OOXML packages.
//!
//! The reader parses the end-of-central-directory record (including ZIP64),
//! loads entry metadata without decompressing content, validates local headers
//! once, and streams entry content on demand in fixed-size chunks.

use std::collections::HashMap;
use std::fs::File;
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};

use crc32fast::Hasher;
use flate2::{Decompress, FlushDecompress, Status};

use super::errors::ZipStreamError;
use super::format::{
    decode_name, dos_to_datetime, iter_extra, Entry, CENTRAL_HEADER_SIZE, EOCD_SIZE, FLAG_DATA_DESCRIPTOR,
    FLAG_ENCRYPTED, LOCAL_HEADER_SIZE, METHOD_DEFLATED, METHOD_STORED, SIG_CENTRAL, SIG_DESCRIPTOR,
    SIG_EOCD, SIG_LOCAL, SIG_ZIP64_EOCD, SIG_ZIP64_LOCATOR, ZIP64_EOCD_SIZE, ZIP64_LOCATOR_SIZE,
};

pub const DEFAULT_CHUNK: usize = 64 * 1024;
pub const MAX_EOCD_SEARCH: usize = 22 + 0xFFFF;

#[derive(Debug)]
enum Source {
    File(File),
    Memory(std::io::Cursor<Vec<u8>>),
}

impl Source {
    fn seek(&mut self, offset: u64) -> Result<(), ZipStreamError> {
        match self {
            Source::File(file) => {
                file.seek(SeekFrom::Start(offset))?;
            }
            Source::Memory(cursor) => {
                cursor.seek(SeekFrom::Start(offset))?;
            }
        }
        Ok(())
    }

    fn read_exact(&mut self, buf: &mut [u8]) -> Result<(), ZipStreamError> {
        match self {
            Source::File(file) => file.read_exact(buf)?,
            Source::Memory(cursor) => cursor.read_exact(buf)?,
        }
        Ok(())
    }
}

fn le_u16(data: &[u8], offset: usize) -> u16 {
    u16::from_le_bytes([data[offset], data[offset + 1]])
}

fn le_u32(data: &[u8], offset: usize) -> u32 {
    u32::from_le_bytes([data[offset], data[offset + 1], data[offset + 2], data[offset + 3]])
}

fn le_u64(data: &[u8], offset: usize) -> u64 {
    u64::from_le_bytes([
        data[offset],
        data[offset + 1],
        data[offset + 2],
        data[offset + 3],
        data[offset + 4],
        data[offset + 5],
        data[offset + 6],
        data[offset + 7],
    ])
}

/// Read-only view of a ZIP file with random access and streaming reads.
#[derive(Debug)]
pub struct ZipArchive {
    source: Source,
    pub file_size: u64,
    pub entries: Vec<Entry>,
    by_name: HashMap<String, usize>,
    pub comment: Vec<u8>,
    pub chunk_size: usize,
    pub max_entry_size: Option<u64>,
    pub max_total_size: Option<u64>,
}

impl ZipArchive {
    pub fn open(
        path: &Path,
        chunk_size: usize,
        max_entry_size: Option<u64>,
        max_total_size: Option<u64>,
        verify_local_headers: bool,
    ) -> Result<Self, ZipStreamError> {
        let file = File::open(path)?;
        let source = Source::File(file);
        Self::from_source(source, chunk_size, max_entry_size, max_total_size, verify_local_headers)
    }

    pub fn from_bytes(
        data: &[u8],
        chunk_size: usize,
        max_entry_size: Option<u64>,
        max_total_size: Option<u64>,
        verify_local_headers: bool,
    ) -> Result<Self, ZipStreamError> {
        let source = Source::Memory(std::io::Cursor::new(data.to_vec()));
        Self::from_source(source, chunk_size, max_entry_size, max_total_size, verify_local_headers)
    }

    fn from_source(
        mut source: Source,
        chunk_size: usize,
        max_entry_size: Option<u64>,
        max_total_size: Option<u64>,
        verify_local_headers: bool,
    ) -> Result<Self, ZipStreamError> {
        let file_size = match &mut source {
            Source::File(file) => file.seek(SeekFrom::End(0))?,
            Source::Memory(cursor) => {
                cursor.seek(SeekFrom::End(0))?;
                cursor.position()
            }
        };
        source.seek(0)?;
        if (file_size as usize) < EOCD_SIZE {
            return Err(ZipStreamError::format("file is too small to be a ZIP archive"));
        }
        let mut archive = Self {
            source,
            file_size,
            entries: Vec::new(),
            by_name: HashMap::new(),
            comment: Vec::new(),
            chunk_size: chunk_size.max(1024),
            max_entry_size,
            max_total_size,
        };
        archive.parse_archive()?;
        if verify_local_headers {
            archive.validate_local_headers()?;
        }
        archive.check_duplicates()?;
        Ok(archive)
    }

    pub fn read_at(&mut self, offset: u64, length: usize) -> Result<Vec<u8>, ZipStreamError> {
        if offset + length as u64 > self.file_size {
            return Err(ZipStreamError::format(format!(
                "read out of bounds at {}+{} (file size {})",
                offset, length, self.file_size
            )));
        }
        self.source.seek(offset)?;
        let mut buf = vec![0u8; length];
        self.source
            .read_exact(&mut buf)
            .map_err(|_| ZipStreamError::format("truncated archive"))?;
        Ok(buf)
    }

    fn find_eocd_offset(&mut self) -> Result<u64, ZipStreamError> {
        let tail_len = (self.file_size as usize).min(MAX_EOCD_SEARCH);
        let start = self.file_size - tail_len as u64;
        let tail = self.read_at(start, tail_len)?;
        let sig = SIG_EOCD.to_le_bytes();
        let mut search_end = tail.len();
        loop {
            let pos = tail[..search_end]
                .windows(4)
                .rposition(|window| window == sig);
            let Some(pos) = pos else {
                return Err(ZipStreamError::format("missing end of central directory record"));
            };
            if pos + EOCD_SIZE <= tail.len() {
                let comment_len = le_u16(&tail, pos + 20) as usize;
                if pos + EOCD_SIZE + comment_len == tail.len() {
                    return Ok(start + pos as u64);
                }
            }
            if pos == 0 {
                return Err(ZipStreamError::format("missing end of central directory record"));
            }
            search_end = pos;
        }
    }

    fn parse_archive(&mut self) -> Result<(), ZipStreamError> {
        let eocd_offset = self.find_eocd_offset()?;
        let raw_eocd = self.read_at(eocd_offset, EOCD_SIZE)?;
        let sig = le_u32(&raw_eocd, 0);
        if sig != SIG_EOCD {
            return Err(ZipStreamError::format("bad end of central directory signature"));
        }
        let mut disk_no = le_u16(&raw_eocd, 4) as u32;
        let mut cd_disk = le_u16(&raw_eocd, 6) as u32;
        let mut entries_disk = le_u16(&raw_eocd, 8) as u64;
        let mut entries_total = le_u16(&raw_eocd, 10) as u64;
        let mut cd_size = le_u32(&raw_eocd, 12) as u64;
        let mut cd_offset = le_u32(&raw_eocd, 16) as u64;
        let comment_len = le_u16(&raw_eocd, 20) as usize;
        self.comment = self.read_at(eocd_offset + EOCD_SIZE as u64, comment_len)?;
        let mut z64: Option<(u32, u32, u64, u64, u64, u64)> = None;
        if eocd_offset >= ZIP64_LOCATOR_SIZE as u64 {
            let loc = self.read_at(eocd_offset - ZIP64_LOCATOR_SIZE as u64, ZIP64_LOCATOR_SIZE)?;
            let lsig = le_u32(&loc, 0);
            if lsig == SIG_ZIP64_LOCATOR {
                let z_disk = le_u32(&loc, 4);
                let z_off = le_u64(&loc, 8);
                let z_disks = le_u32(&loc, 16);
                if z_disk != 0 || (z_disks != 0 && z_disks != 1) {
                    return Err(ZipStreamError::format("multi-disk archives are not supported"));
                }
                if z_off + ZIP64_EOCD_SIZE as u64 > self.file_size {
                    return Err(ZipStreamError::format("ZIP64 end of central directory out of range"));
                }
                let rec = self.read_at(z_off, ZIP64_EOCD_SIZE)?;
                let zsig = le_u32(&rec, 0);
                if zsig != SIG_ZIP64_EOCD {
                    return Err(ZipStreamError::format("bad ZIP64 end of central directory signature"));
                }
                let zsize = le_u64(&rec, 4);
                if zsize < 44 || z_off + 12 + zsize > self.file_size {
                    return Err(ZipStreamError::format("invalid ZIP64 end of central directory size"));
                }
                z64 = Some((
                    le_u32(&rec, 16),
                    le_u32(&rec, 20),
                    le_u64(&rec, 24),
                    le_u64(&rec, 32),
                    le_u64(&rec, 40),
                    le_u64(&rec, 48),
                ));
            }
        }
        if let Some((z_disk_no, z_cd_disk, z_entries_disk, z_entries_total, z_cd_size, z_cd_offset)) = z64 {
            disk_no = z_disk_no;
            cd_disk = z_cd_disk;
            entries_disk = z_entries_disk;
            entries_total = z_entries_total;
            cd_size = z_cd_size;
            cd_offset = z_cd_offset;
        } else if entries_disk == 0xFFFF
            || entries_total == 0xFFFF
            || cd_size == 0xFFFF_FFFF
            || cd_offset == 0xFFFF_FFFF
        {
            return Err(ZipStreamError::format("ZIP64 archive is missing its locator record"));
        }
        if disk_no != 0 || cd_disk != 0 || entries_disk != entries_total {
            return Err(ZipStreamError::format("multi-disk archives are not supported"));
        }
        if entries_total > 10_000_000 {
            return Err(ZipStreamError::format("unreasonable central directory entry count"));
        }
        if cd_offset + cd_size > self.file_size {
            return Err(ZipStreamError::format("central directory out of range"));
        }
        let cd = self.read_at(cd_offset, cd_size as usize)?;
        let mut pos = 0usize;
        for _ in 0..entries_total {
            if pos + CENTRAL_HEADER_SIZE > cd.len() {
                return Err(ZipStreamError::format("truncated central directory"));
            }
            let header = &cd[pos..pos + CENTRAL_HEADER_SIZE];
            let csig = le_u32(header, 0);
            if csig != SIG_CENTRAL {
                return Err(ZipStreamError::format("bad central directory record signature"));
            }
            let version_made_by = le_u16(header, 4);
            let version_needed = le_u16(header, 6);
            let flags = le_u16(header, 8);
            let method = le_u16(header, 10);
            let dos_time = le_u16(header, 12);
            let dos_date = le_u16(header, 14);
            let crc = le_u32(header, 16);
            let mut comp_size = le_u32(header, 20) as u64;
            let mut uncomp_size = le_u32(header, 24) as u64;
            let name_len = le_u16(header, 28) as usize;
            let extra_len = le_u16(header, 30) as usize;
            let comment_len = le_u16(header, 32) as usize;
            let disk_start_field = le_u16(header, 34) as u32;
            let internal_attr = le_u16(header, 36);
            let external_attr = le_u32(header, 38);
            let mut local_offset = le_u32(header, 42) as u64;
            pos += CENTRAL_HEADER_SIZE;
            if pos + name_len + extra_len + comment_len > cd.len() {
                return Err(ZipStreamError::format("truncated central directory"));
            }
            let raw_name = cd[pos..pos + name_len].to_vec();
            let extra = cd[pos + name_len..pos + name_len + extra_len].to_vec();
            let comment = cd[pos + name_len + extra_len..pos + name_len + extra_len + comment_len].to_vec();
            pos += name_len + extra_len + comment_len;
            let name = decode_name(&raw_name, flags, &extra)?;
            let mut disk_start = disk_start_field;
            let mut zip64_sizes = false;
            if comp_size == 0xFFFF_FFFF
                || uncomp_size == 0xFFFF_FFFF
                || local_offset == 0xFFFF_FFFF
                || disk_start == 0xFFFF
            {
                let mut zdata: Option<Vec<u8>> = None;
                for (fid, payload) in iter_extra(&extra)? {
                    if fid == 0x0001 {
                        zdata = Some(payload);
                        break;
                    }
                }
                let zdata = zdata.ok_or_else(|| ZipStreamError::format(format!("{}: missing ZIP64 extra field", name)))?;
                let mut zp = 0usize;
                let take64 = |zp: &mut usize| -> Result<u64, ZipStreamError> {
                    if *zp + 8 > zdata.len() {
                        return Err(ZipStreamError::format(format!("{}: truncated ZIP64 extra field", name)));
                    }
                    let value = le_u64(&zdata, *zp);
                    *zp += 8;
                    Ok(value)
                };
                if uncomp_size == 0xFFFF_FFFF {
                    uncomp_size = take64(&mut zp)?;
                    zip64_sizes = true;
                }
                if comp_size == 0xFFFF_FFFF {
                    comp_size = take64(&mut zp)?;
                    zip64_sizes = true;
                }
                if local_offset == 0xFFFF_FFFF {
                    local_offset = take64(&mut zp)?;
                }
                if disk_start == 0xFFFF {
                    if zp + 4 > zdata.len() {
                        return Err(ZipStreamError::format(format!("{}: truncated ZIP64 disk field", name)));
                    }
                    disk_start = le_u32(&zdata, zp);
                }
            }
            if disk_start != 0 {
                return Err(ZipStreamError::format("multi-disk archives are not supported"));
            }
            if flags & FLAG_ENCRYPTED != 0 {
                return Err(ZipStreamError::Encrypted(format!("encrypted entry: {}", name)));
            }
            let entry = Entry {
                name,
                raw_name,
                flags,
                compress_type: method,
                date_time: dos_to_datetime(dos_time, dos_date),
                crc32: crc,
                compress_size: comp_size,
                file_size: uncomp_size,
                local_header_offset: local_offset,
                internal_attr,
                external_attr,
                version_made_by,
                version_needed,
                comment,
                extra,
                disk_start,
                data_offset: 0,
                local_record_length: 0,
                has_data_descriptor: false,
                zip64_sizes,
            };
            self.entries.push(entry);
        }
        Ok(())
    }

    fn validate_local_headers(&mut self) -> Result<(), ZipStreamError> {
        for index in 0..self.entries.len() {
            let entry = self.entries[index].clone();
            let off = entry.local_header_offset;
            if off + LOCAL_HEADER_SIZE as u64 > self.file_size {
                return Err(ZipStreamError::format(format!("{}: local header out of range", entry.name)));
            }
            let raw = self.read_at(off, LOCAL_HEADER_SIZE)?;
            let lsig = le_u32(&raw, 0);
            if lsig != SIG_LOCAL {
                return Err(ZipStreamError::format(format!("{}: bad local header signature", entry.name)));
            }
            let lmethod = le_u16(&raw, 8);
            let lname_len = le_u16(&raw, 26) as usize;
            let lextra_len = le_u16(&raw, 28) as usize;
            if lmethod != entry.compress_type {
                return Err(ZipStreamError::format(format!(
                    "{}: local compression method differs from central directory",
                    entry.name
                )));
            }
            let header_end = off + LOCAL_HEADER_SIZE as u64 + lname_len as u64 + lextra_len as u64;
            if header_end + entry.compress_size > self.file_size {
                return Err(ZipStreamError::format(format!("{}: local record out of range", entry.name)));
            }
            let local_name = self.read_at(off + LOCAL_HEADER_SIZE as u64, lname_len)?;
            if local_name != entry.raw_name {
                return Err(ZipStreamError::format(format!("{}: local and central names differ", entry.name)));
            }
            let mut desc_len = 0u64;
            let has_descriptor = entry.flags & FLAG_DATA_DESCRIPTOR != 0;
            if has_descriptor {
                let end = header_end + entry.compress_size;
                let avail = 28u64.min(self.file_size - end) as usize;
                let tail = if avail > 0 { self.read_at(end, avail)? } else { Vec::new() };
                let mut p = 0usize;
                if tail.len() >= 4 && le_u32(&tail, 0) == SIG_DESCRIPTOR {
                    p = 4;
                }
                let widths: [usize; 2] = if entry.zip64_sizes { [8, 4] } else { [4, 8] };
                let mut found: Option<usize> = None;
                for width in widths {
                    let need = p + 4 + 2 * width;
                    if need > tail.len() {
                        continue;
                    }
                    let crc = le_u32(&tail, p);
                    let (cs, us) = if width == 4 {
                        (le_u32(&tail, p + 4) as u64, le_u32(&tail, p + 8) as u64)
                    } else {
                        (le_u64(&tail, p + 4), le_u64(&tail, p + 12))
                    };
                    if crc == entry.crc32 && cs == entry.compress_size && us == entry.file_size {
                        found = Some(need);
                        break;
                    }
                }
                match found {
                    Some(length) => desc_len = length as u64,
                    None => {
                        return Err(ZipStreamError::format(format!(
                            "{}: data descriptor does not match central directory",
                            entry.name
                        )))
                    }
                }
            }
            let entry_mut = &mut self.entries[index];
            entry_mut.data_offset = header_end;
            entry_mut.has_data_descriptor = has_descriptor;
            entry_mut.local_record_length = header_end + entry.compress_size + desc_len - off;
        }
        Ok(())
    }

    fn check_duplicates(&mut self) -> Result<(), ZipStreamError> {
        let mut by_name = HashMap::new();
        for (index, entry) in self.entries.iter().enumerate() {
            if by_name.contains_key(&entry.name) {
                return Err(ZipStreamError::Duplicate(format!("duplicate archive entry: {}", entry.name)));
            }
            by_name.insert(entry.name.clone(), index);
        }
        self.by_name = by_name;
        Ok(())
    }

    // -- public API --------------------------------------------------------

    pub fn names(&self, include_dirs: bool) -> Vec<String> {
        self.entries
            .iter()
            .filter(|e| include_dirs || !e.is_dir())
            .map(|e| e.name.clone())
            .collect()
    }

    pub fn infos(&self, include_dirs: bool) -> Vec<Entry> {
        self.entries
            .iter()
            .filter(|e| include_dirs || !e.is_dir())
            .cloned()
            .collect()
    }

    pub fn has(&self, name: &str) -> bool {
        self.by_name.contains_key(name)
    }

    pub fn get(&self, name: &str) -> Result<&Entry, ZipStreamError> {
        self.by_name
            .get(name)
            .map(|&index| &self.entries[index])
            .ok_or_else(|| ZipStreamError::not_found(name))
    }

    /// Stream one entry to `emit` in bounded chunks, verifying size and CRC.
    pub fn for_each_chunk(
        &mut self,
        name: &str,
        verify_crc: bool,
        max_entry_size: Option<u64>,
        chunk_size: Option<usize>,
        emit: &mut dyn FnMut(&[u8]) -> Result<(), ZipStreamError>,
    ) -> Result<u64, ZipStreamError> {
        let entry = self.get(name)?.clone();
        let chunk_size = chunk_size.unwrap_or(self.chunk_size).max(1024);
        let limits: Vec<u64> = [self.max_entry_size, max_entry_size].into_iter().flatten().collect();
        let max_size = limits.into_iter().min();
        if entry.flags & FLAG_ENCRYPTED != 0 {
            return Err(ZipStreamError::Encrypted(format!("encrypted entry: {}", entry.name)));
        }
        if entry.compress_type != METHOD_STORED && entry.compress_type != METHOD_DEFLATED {
            return Err(ZipStreamError::Unsupported(format!(
                "{}: compression method {} is not supported",
                entry.name, entry.compress_type
            )));
        }
        if let Some(limit) = max_size {
            if entry.file_size > limit {
                return Err(ZipStreamError::size_limit(format!(
                    "{}: uncompressed size {} exceeds limit {}",
                    entry.name, entry.file_size, limit
                )));
            }
        }
        let mut total_out = 0u64;
        let mut crc = Hasher::new();
        let mut remaining = entry.compress_size;
        let mut pos = entry.data_offset;
        if remaining == 0 {
            if entry.file_size != 0 {
                return Err(ZipStreamError::integrity(format!(
                    "{}: empty data but size {}",
                    entry.name, entry.file_size
                )));
            }
            if verify_crc && entry.crc32 != 0 {
                return Err(ZipStreamError::integrity(format!("{}: empty data but non-zero CRC", entry.name)));
            }
            return Ok(0);
        }
        let check_limit = |total: u64| -> Result<(), ZipStreamError> {
            if let Some(limit) = max_size {
                if total > limit {
                    return Err(ZipStreamError::size_limit(format!("{}: expands past limit", entry.name)));
                }
            }
            Ok(())
        };
        if entry.compress_type == METHOD_STORED {
            while remaining > 0 {
                let take = (chunk_size as u64).min(remaining) as usize;
                let chunk = self.read_at(pos, take)?;
                pos += take as u64;
                remaining -= take as u64;
                total_out += chunk.len() as u64;
                check_limit(total_out)?;
                crc.update(&chunk);
                emit(&chunk)?;
            }
        } else {
            let mut dec = Decompress::new(false);
            let mut out_buf = vec![0u8; chunk_size];
            let mut stream_end = false;
            let mut trailing = false;
            while remaining > 0 && !stream_end {
                let take = (chunk_size as u64).min(remaining) as usize;
                let raw = self.read_at(pos, take)?;
                pos += take as u64;
                remaining -= take as u64;
                let mut in_pos = 0usize;
                while in_pos < raw.len() && !stream_end {
                    let before_in = dec.total_in();
                    let before_out = dec.total_out();
                    let status = dec.decompress(&raw[in_pos..], &mut out_buf, FlushDecompress::None).map_err(|err| {
                        ZipStreamError::integrity(format!("{}: deflate error: {}", entry.name, err))
                    })?;
                    let consumed = (dec.total_in() - before_in) as usize;
                    let produced = (dec.total_out() - before_out) as usize;
                    in_pos += consumed;
                    if produced > 0 {
                        total_out += produced as u64;
                        check_limit(total_out)?;
                        crc.update(&out_buf[..produced]);
                        emit(&out_buf[..produced])?;
                    }
                    if status == Status::StreamEnd {
                        stream_end = true;
                        if in_pos < raw.len() || remaining > 0 {
                            trailing = true;
                        }
                        break;
                    }
                    if consumed == 0 && produced == 0 {
                        break;
                    }
                }
            }
            if !stream_end && !trailing {
                loop {
                    let before_out = dec.total_out();
                    let status = dec.decompress(&[], &mut out_buf, FlushDecompress::Finish).map_err(|err| {
                        ZipStreamError::integrity(format!("{}: deflate error: {}", entry.name, err))
                    })?;
                    let produced = (dec.total_out() - before_out) as usize;
                    if produced > 0 {
                        total_out += produced as u64;
                        check_limit(total_out)?;
                        crc.update(&out_buf[..produced]);
                        emit(&out_buf[..produced])?;
                    }
                    if status == Status::StreamEnd {
                        stream_end = true;
                        break;
                    }
                    if produced == 0 {
                        break;
                    }
                }
            }
            if trailing {
                return Err(ZipStreamError::integrity(format!(
                    "{}: trailing bytes after deflate stream",
                    entry.name
                )));
            }
            if !stream_end {
                return Err(ZipStreamError::integrity(format!("{}: truncated deflate stream", entry.name)));
            }
        }
        if total_out != entry.file_size {
            return Err(ZipStreamError::integrity(format!(
                "{}: size mismatch (got {}, expected {})",
                entry.name, total_out, entry.file_size
            )));
        }
        if verify_crc && crc.finalize() != entry.crc32 {
            return Err(ZipStreamError::integrity(format!("{}: CRC mismatch", entry.name)));
        }
        Ok(total_out)
    }

    pub fn iter_chunks(
        &mut self,
        name: &str,
        chunk_size: Option<usize>,
        verify_crc: bool,
        max_entry_size: Option<u64>,
    ) -> Result<Vec<Vec<u8>>, ZipStreamError> {
        let mut chunks = Vec::new();
        self.for_each_chunk(name, verify_crc, max_entry_size, chunk_size, &mut |chunk| {
            chunks.push(chunk.to_vec());
            Ok(())
        })?;
        Ok(chunks)
    }

    pub fn read_bytes(
        &mut self,
        name: &str,
        verify_crc: bool,
        max_bytes: Option<u64>,
    ) -> Result<Vec<u8>, ZipStreamError> {
        let mut out = Vec::new();
        self.for_each_chunk(name, verify_crc, max_bytes, None, &mut |chunk| {
            out.extend_from_slice(chunk);
            Ok(())
        })?;
        Ok(out)
    }

    /// Copy raw bytes from the archive to `out` in bounded chunks.
    pub fn copy_range(
        &mut self,
        out: &mut dyn Write,
        offset: u64,
        length: u64,
        chunk_size: Option<usize>,
    ) -> Result<u64, ZipStreamError> {
        let size = chunk_size.unwrap_or(self.chunk_size).max(1) as u64;
        let mut pos = offset;
        let mut remaining = length;
        while remaining > 0 {
            let take = size.min(remaining) as usize;
            let data = self.read_at(pos, take)?;
            out.write_all(&data)?;
            pos += take as u64;
            remaining -= take as u64;
        }
        Ok(length)
    }

    fn safe_extract_path(root: &Path, name: &str) -> Result<PathBuf, ZipStreamError> {
        if name.is_empty() || name.starts_with('/') || name.contains('\\') || name.contains('\0') {
            return Err(ZipStreamError::invalid(format!("unsafe archive name: {:?}", name)));
        }
        let bytes = name.as_bytes();
        if bytes.len() >= 2 && bytes[1] == b':' {
            return Err(ZipStreamError::invalid(format!("unsafe archive name: {:?}", name)));
        }
        let trimmed = name.strip_suffix('/').unwrap_or(name);
        for part in trimmed.split('/') {
            if matches!(part, "" | "." | "..") {
                return Err(ZipStreamError::invalid(format!("unsafe archive name: {:?}", name)));
            }
        }
        let root_resolved = root.canonicalize().unwrap_or_else(|_| root.to_path_buf());
        let target = root_resolved.join(trimmed);
        if !target.starts_with(&root_resolved) {
            return Err(ZipStreamError::invalid(format!("archive entry escapes destination: {:?}", name)));
        }
        Ok(target)
    }

    pub fn extract(&mut self, name: &str, dest: &Path, overwrite: bool) -> Result<PathBuf, ZipStreamError> {
        let entry = self.get(name)?.clone();
        std::fs::create_dir_all(dest)?;
        let target = Self::safe_extract_path(dest, &entry.name)?;
        if entry.is_dir() {
            std::fs::create_dir_all(&target)?;
            return Ok(target);
        }
        if target.exists() && !overwrite {
            return Err(ZipStreamError::Io(format!("file exists: {}", target.display())));
        }
        if let Some(parent) = target.parent() {
            std::fs::create_dir_all(parent)?;
        }
        let mut file = File::create(&target)?;
        self.for_each_chunk(name, true, None, None, &mut |chunk| {
            file.write_all(chunk)?;
            Ok(())
        })?;
        Ok(target)
    }

    pub fn extract_all(
        &mut self,
        dest: &Path,
        overwrite: bool,
        max_total_size: Option<u64>,
    ) -> Result<Vec<PathBuf>, ZipStreamError> {
        std::fs::create_dir_all(dest)?;
        let limit = max_total_size.or(self.max_total_size);
        let mut total = 0u64;
        let mut out = Vec::new();
        let entries = self.entries.clone();
        for entry in entries {
            let target = Self::safe_extract_path(dest, &entry.name)?;
            if entry.is_dir() {
                std::fs::create_dir_all(&target)?;
                continue;
            }
            if target.exists() && !overwrite {
                return Err(ZipStreamError::Io(format!("file exists: {}", target.display())));
            }
            if let Some(parent) = target.parent() {
                std::fs::create_dir_all(parent)?;
            }
            let mut file = File::create(&target)?;
            self.for_each_chunk(&entry.name, true, None, None, &mut |chunk| {
                total += chunk.len() as u64;
                if let Some(limit) = limit {
                    if total > limit {
                        return Err(ZipStreamError::size_limit("archive expands past the configured total limit"));
                    }
                }
                file.write_all(chunk)?;
                Ok(())
            })?;
            out.push(target);
        }
        Ok(out)
    }

    pub fn verify(&mut self, check_crc: bool, max_total_size: Option<u64>) -> serde_json::Value {
        let mut errors: Vec<String> = Vec::new();
        let mut warnings: Vec<String> = Vec::new();
        let limit = max_total_size.or(self.max_total_size);
        let mut seen_lower: HashMap<String, String> = HashMap::new();
        for entry in &self.entries {
            let low = entry.name.to_lowercase();
            if let Some(previous) = seen_lower.get(&low) {
                if previous != &entry.name {
                    warnings.push(format!("part names differ only by case: {:?} / {:?}", previous, entry.name));
                }
            } else {
                seen_lower.insert(low, entry.name.clone());
            }
        }
        let mut ordered = self.entries.clone();
        ordered.sort_by_key(|e| e.local_header_offset);
        let mut prev: Option<Entry> = None;
        for entry in &ordered {
            if let Some(previous) = &prev {
                if entry.local_header_offset < previous.local_header_offset + previous.local_record_length {
                    errors.push(format!("overlapping records: {:?} and {:?}", previous.name, entry.name));
                }
            }
            prev = Some(entry.clone());
        }
        let mut total = 0u64;
        let mut files = 0usize;
        for entry in self.entries.clone() {
            if entry.is_dir() {
                continue;
            }
            files += 1;
            let result = self.for_each_chunk(&entry.name, check_crc, None, None, &mut |chunk| {
                total += chunk.len() as u64;
                if let Some(limit) = limit {
                    if total > limit {
                        return Err(ZipStreamError::size_limit("archive expands past the configured total limit"));
                    }
                }
                Ok(())
            });
            if let Err(err) = result {
                errors.push(format!("{}: {}", entry.name, err));
                if matches!(err, ZipStreamError::SizeLimit(_)) {
                    break;
                }
            }
        }
        serde_json::json!({
            "ok": errors.is_empty(),
            "entries": files,
            "bytes": total,
            "errors": errors,
            "warnings": warnings,
        })
    }
}
