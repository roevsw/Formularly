//! Compound File Binary storage for embedded Formularly equation objects.
//!
//! The object stored next to an equation picture is a standard OLE compound
//! file whose root storage carries Formularly's class identifier and holds
//! the standard OLE streams plus Formularly's JSON payload and cached
//! picture.

use std::collections::BTreeMap;

use super::{PptxError, Result};

/// Magic number at the start of every compound file.
pub const SIGNATURE: [u8; 8] = [0xD0, 0xCF, 0x11, 0xE0, 0xA1, 0xB1, 0x1A, 0xE1];
const FREESECT: u32 = 0xFFFF_FFFF;
const ENDOFCHAIN: u32 = 0xFFFF_FFFE;
const FATSECT: u32 = 0xFFFF_FFFD;
const DIFSECT: u32 = 0xFFFF_FFFC;
const NOSTREAM: u32 = 0xFFFF_FFFF;
const MINI_CUTOFF: usize = 4096;
const MINI_SECTOR: usize = 64;
const SECTOR_SIZE: usize = 512;

/// Programmatic identifier of the equation class.
pub const PROGID: &str = "Formularly.Equation";
/// Class identifier of the equation object, in registry notation.
pub const CLSID_TEXT: &str = "{14209B92-0A1B-571E-AF61-84383679BB38}";
/// Class identifier bytes as stored in the root directory entry.
pub const CLSID_BYTES: [u8; 16] = [
    0x92, 0x9B, 0x20, 0x14, 0x1B, 0x0A, 0x1E, 0x57, 0xAF, 0x61, 0x84, 0x38, 0x36, 0x79, 0xBB,
    0x38,
];
/// Human-readable type name shown in OLE dialogs and stored in CompObj.
pub const USER_TYPE: &str = "Formularly Equation";
/// Clipboard format name stored in CompObj.
pub const CLIPBOARD_FORMAT: &str = "Formularly Equation Data";

pub const COMPOBJ_STREAM: &str = "\u{1}CompObj";
pub const OLE_STREAM: &str = "\u{1}Ole";
pub const OBJINFO_STREAM: &str = "\u{3}ObjInfo";
pub const EQUATION_STREAM: &str = "Formularly Equation";
pub const PREVIEW_STREAM: &str = "Formularly Preview";

pub const OLE_VERSION: u32 = 0x0200_0001;
pub const OLE_FLAGS_EMBEDDED: u32 = 0x0000_0008;
pub const COMPOBJ_OS_VERSION: u32 = 0x0000_0A03;
pub const COMPOBJ_UNICODE_MARKER: u32 = 0x71B2_39F4;

/// Text form of a 16-byte class identifier.
pub fn clsid_text(bytes: &[u8; 16]) -> String {
    format!(
        "{{{:08X}-{:04X}-{:04X}-{:02X}{:02X}-{:02X}{:02X}{:02X}{:02X}{:02X}{:02X}}}",
        u32::from_le_bytes([bytes[0], bytes[1], bytes[2], bytes[3]]),
        u16::from_le_bytes([bytes[4], bytes[5]]),
        u16::from_le_bytes([bytes[6], bytes[7]]),
        bytes[8],
        bytes[9],
        bytes[10],
        bytes[11],
        bytes[12],
        bytes[13],
        bytes[14],
        bytes[15],
    )
}

fn read_u16(data: &[u8], off: usize) -> Option<u16> {
    let raw = data.get(off..off + 2)?;
    Some(u16::from_le_bytes([raw[0], raw[1]]))
}

fn read_u32(data: &[u8], off: usize) -> Option<u32> {
    let raw = data.get(off..off + 4)?;
    Some(u32::from_le_bytes([raw[0], raw[1], raw[2], raw[3]]))
}

fn read_u64(data: &[u8], off: usize) -> Option<u64> {
    let raw = data.get(off..off + 8)?;
    let mut bytes = [0u8; 8];
    bytes.copy_from_slice(raw);
    Some(u64::from_le_bytes(bytes))
}

fn push_u32(out: &mut Vec<u8>, value: u32) {
    out.extend_from_slice(&value.to_le_bytes());
}

fn write_u16(out: &mut [u8], off: usize, value: u16) {
    out[off..off + 2].copy_from_slice(&value.to_le_bytes());
}

fn write_u32(out: &mut [u8], off: usize, value: u32) {
    out[off..off + 4].copy_from_slice(&value.to_le_bytes());
}

/// Build a version 3 compound file holding `streams` at the root storage.
///
/// Streams shorter than the mini-stream cutoff live in the mini stream with
/// their exact declared size; larger streams use regular 512-byte sectors.
pub fn build_cfb(streams: &[(String, Vec<u8>)], root_clsid: &[u8; 16]) -> Result<Vec<u8>> {
    let items: Vec<(String, Vec<u8>)> = streams
        .iter()
        .filter(|(name, _)| !name.is_empty())
        .map(|(name, data)| (name.clone(), data.clone()))
        .collect();
    for (name, _) in &items {
        if name.encode_utf16().count() * 2 > 62 {
            return Err(PptxError::Invalid(format!(
                "compound file stream name is too long: {name:?}"
            )));
        }
    }

    let mut small: Vec<usize> = Vec::new();
    let mut large: Vec<usize> = Vec::new();
    for (i, (_, data)) in items.iter().enumerate() {
        if data.is_empty() {
            continue;
        }
        if data.len() < MINI_CUTOFF {
            small.push(i);
        } else {
            large.push(i);
        }
    }

    // Mini stream and mini FAT.
    let mut mini_fat: Vec<u32> = Vec::new();
    let mut mini_data: Vec<u8> = Vec::new();
    let mut mini_start: BTreeMap<usize, u32> = BTreeMap::new();
    for &idx in &small {
        let data = &items[idx].1;
        let count = data.len().div_ceil(MINI_SECTOR);
        let start = mini_fat.len() as u32;
        mini_start.insert(idx, start);
        for i in 0..count {
            let next = if i + 1 < count {
                start + (i + 1) as u32
            } else {
                ENDOFCHAIN
            };
            mini_fat.push(next);
        }
        mini_data.extend_from_slice(data);
        mini_data.resize(mini_data.len() + count * MINI_SECTOR - data.len(), 0);
    }
    let mini_sectors = mini_data.len().div_ceil(SECTOR_SIZE);
    let minifat_sectors = (mini_fat.len() * 4).div_ceil(SECTOR_SIZE);

    let mut large_sectors: BTreeMap<usize, usize> = BTreeMap::new();
    for &idx in &large {
        large_sectors.insert(idx, items[idx].1.len().div_ceil(SECTOR_SIZE));
    }
    let data_sector_count: usize = large_sectors.values().sum::<usize>() + mini_sectors;
    let dir_sectors = (128 * (1 + items.len())).div_ceil(SECTOR_SIZE);
    let mut fat_sectors = 1usize;
    loop {
        let total = data_sector_count + minifat_sectors + dir_sectors + fat_sectors;
        let needed = (total * 4).div_ceil(SECTOR_SIZE);
        if needed == fat_sectors {
            break;
        }
        fat_sectors = needed;
    }
    if fat_sectors > 109 {
        return Err(PptxError::Invalid(
            "compound file needs more allocation sectors than the header can name".into(),
        ));
    }
    let total_sectors = data_sector_count + minifat_sectors + dir_sectors + fat_sectors;
    let mut fat = vec![FREESECT; fat_sectors * (SECTOR_SIZE / 4)];

    let allocate_chain = |fat: &mut Vec<u32>, count: usize, start: usize| {
        for i in 0..count {
            fat[start + i] = if i + 1 < count {
                (start + i + 1) as u32
            } else {
                ENDOFCHAIN
            };
        }
    };

    let mut next_sector = 0usize;
    let mut large_start: BTreeMap<usize, u32> = BTreeMap::new();
    for &idx in &large {
        let count = large_sectors[&idx];
        large_start.insert(idx, next_sector as u32);
        allocate_chain(&mut fat, count, next_sector);
        next_sector += count;
    }
    let mini_stream_start = if mini_sectors > 0 {
        let start = next_sector as u32;
        allocate_chain(&mut fat, mini_sectors, next_sector);
        next_sector += mini_sectors;
        start
    } else {
        ENDOFCHAIN
    };
    let minifat_start = if minifat_sectors > 0 {
        let start = next_sector as u32;
        allocate_chain(&mut fat, minifat_sectors, next_sector);
        next_sector += minifat_sectors;
        start
    } else {
        ENDOFCHAIN
    };
    let dir_start = next_sector as u32;
    allocate_chain(&mut fat, dir_sectors, next_sector);
    next_sector += dir_sectors;
    let fat_start = next_sector;
    for i in 0..fat_sectors {
        fat[fat_start + i] = FATSECT;
    }
    debug_assert_eq!(fat_start + fat_sectors, total_sectors);

    fn make_entry(
        name: &str,
        kind: u8,
        start: Option<u32>,
        size: u64,
        clsid: &[u8; 16],
        left: u32,
        right: u32,
        child: u32,
    ) -> [u8; 128] {
        let mut raw = [0u8; 128];
        let mut enc: Vec<u8> = Vec::new();
        for unit in name.encode_utf16() {
            enc.extend_from_slice(&unit.to_le_bytes());
        }
        enc.extend_from_slice(&0u16.to_le_bytes());
        let name_len = enc.len().min(64);
        raw[..name_len].copy_from_slice(&enc[..name_len]);
        write_u16(&mut raw, 64, name_len as u16);
        raw[66] = kind;
        raw[67] = 1; // black
        write_u32(&mut raw, 68, left);
        write_u32(&mut raw, 72, right);
        write_u32(&mut raw, 76, child);
        raw[80..96].copy_from_slice(clsid);
        write_u32(&mut raw, 116, start.unwrap_or(ENDOFCHAIN));
        write_u32(&mut raw, 120, (size & 0xFFFF_FFFF) as u32);
        write_u32(&mut raw, 124, (size >> 32) as u32);
        raw
    }

    let mut order: Vec<usize> = (0..items.len()).collect();
    order.sort_by(|&a, &b| {
        let ka = (items[a].0.chars().count(), items[a].0.to_uppercase());
        let kb = (items[b].0.chars().count(), items[b].0.to_uppercase());
        ka.cmp(&kb)
    });
    let index_of: BTreeMap<usize, u32> = order
        .iter()
        .enumerate()
        .map(|(j, &orig)| (orig, j as u32 + 1))
        .collect();
    let mut entries: Vec<[u8; 128]> = vec![[0u8; 128]; 1 + items.len()];

    fn entry_for(
        idx: usize,
        items: &[(String, Vec<u8>)],
        mini_start: &BTreeMap<usize, u32>,
        large_start: &BTreeMap<usize, u32>,
        left: u32,
        right: u32,
    ) -> [u8; 128] {
        let data = &items[idx].1;
        if data.is_empty() {
            make_entry(&items[idx].0, 2, None, 0, &[0u8; 16], left, right, NOSTREAM)
        } else if data.len() < MINI_CUTOFF {
            make_entry(
                &items[idx].0,
                2,
                Some(mini_start[&idx]),
                data.len() as u64,
                &[0u8; 16],
                left,
                right,
                NOSTREAM,
            )
        } else {
            make_entry(
                &items[idx].0,
                2,
                Some(large_start[&idx]),
                data.len() as u64,
                &[0u8; 16],
                left,
                right,
                NOSTREAM,
            )
        }
    }

    fn fill(
        lo: isize,
        hi: isize,
        order: &[usize],
        index_of: &BTreeMap<usize, u32>,
        entries: &mut Vec<[u8; 128]>,
        items: &[(String, Vec<u8>)],
        mini_start: &BTreeMap<usize, u32>,
        large_start: &BTreeMap<usize, u32>,
    ) -> u32 {
        if lo > hi {
            return NOSTREAM;
        }
        let mid = (lo + hi) / 2;
        let original = order[mid as usize];
        let idx = index_of[&original];
        let left_idx = if lo <= mid - 1 {
            index_of[&order[((lo + mid - 1) / 2) as usize]]
        } else {
            NOSTREAM
        };
        let right_idx = if mid + 1 <= hi {
            index_of[&order[((mid + 1 + hi) / 2) as usize]]
        } else {
            NOSTREAM
        };
        entries[idx as usize] = entry_for(
            original,
            items,
            mini_start,
            large_start,
            left_idx,
            right_idx,
        );
        fill(lo, mid - 1, order, index_of, entries, items, mini_start, large_start);
        fill(mid + 1, hi, order, index_of, entries, items, mini_start, large_start);
        idx
    }

    let root_child = if order.is_empty() {
        NOSTREAM
    } else {
        fill(
            0,
            order.len() as isize - 1,
            &order,
            &index_of,
            &mut entries,
            &items,
            &mini_start,
            &large_start,
        )
    };
    entries[0] = make_entry(
        "Root Entry",
        5,
        Some(mini_stream_start),
        mini_data.len() as u64,
        root_clsid,
        NOSTREAM,
        NOSTREAM,
        root_child,
    );

    let mut header = [0u8; 512];
    header[0..8].copy_from_slice(&SIGNATURE);
    write_u16(&mut header, 24, 0x003E);
    write_u16(&mut header, 26, 0x0003);
    write_u16(&mut header, 28, 0xFFFE);
    write_u16(&mut header, 30, 9);
    write_u16(&mut header, 32, 6);
    write_u32(&mut header, 40, 0);
    write_u32(&mut header, 44, fat_sectors as u32);
    write_u32(&mut header, 48, dir_start);
    write_u32(&mut header, 52, 0);
    write_u32(&mut header, 56, MINI_CUTOFF as u32);
    write_u32(&mut header, 60, minifat_start);
    write_u32(&mut header, 64, minifat_sectors as u32);
    write_u32(&mut header, 68, ENDOFCHAIN);
    write_u32(&mut header, 72, 0);
    for i in 0..109 {
        let value = if i < fat_sectors {
            (fat_start + i) as u32
        } else {
            FREESECT
        };
        write_u32(&mut header, 76 + i * 4, value);
    }

    let mut out = Vec::with_capacity(SECTOR_SIZE * (1 + total_sectors));
    out.extend_from_slice(&header);
    for &idx in &large {
        let data = &items[idx].1;
        out.extend_from_slice(data);
        let pad = large_sectors[&idx] * SECTOR_SIZE - data.len();
        out.resize(out.len() + pad, 0);
    }
    if mini_sectors > 0 {
        out.extend_from_slice(&mini_data);
        out.resize(out.len() + mini_sectors * SECTOR_SIZE - mini_data.len(), 0);
    }
    if minifat_sectors > 0 {
        for value in &mini_fat {
            push_u32(&mut out, *value);
        }
        out.resize(out.len() + minifat_sectors * SECTOR_SIZE - mini_fat.len() * 4, 0);
    }
    for entry in &entries {
        out.extend_from_slice(entry);
    }
    out.resize(out.len() + dir_sectors * SECTOR_SIZE - entries.len() * 128, 0);
    for value in &fat {
        push_u32(&mut out, *value);
    }
    Ok(out)
}

/// A compound file read back from bytes.
#[derive(Debug, Clone)]
pub struct CfbFile {
    pub streams: BTreeMap<String, Vec<u8>>,
    pub root_clsid: [u8; 16],
    pub major_version: u16,
}

impl CfbFile {
    pub fn stream(&self, name: &str) -> Option<&[u8]> {
        self.streams.get(name).map(|v| v.as_slice())
    }
}

fn read_chain(fat: &[u32], start: u32) -> Result<Vec<u32>> {
    let mut out = Vec::new();
    let mut seen = Vec::new();
    let mut cur = start;
    while cur != ENDOFCHAIN && cur != FREESECT {
        if cur as usize >= fat.len() {
            return Err(PptxError::Invalid("compound file sector chain is out of range".into()));
        }
        if seen.contains(&cur) {
            return Err(PptxError::Invalid("compound file sector chain loops".into()));
        }
        if out.len() > 1_000_000 {
            return Err(PptxError::Invalid("compound file sector chain is too long".into()));
        }
        seen.push(cur);
        out.push(cur);
        cur = fat[cur as usize];
    }
    Ok(out)
}

/// Read a compound file and expose its streams.
pub fn read_cfb(data: &[u8]) -> Result<CfbFile> {
    if data.len() < 512 || data[..8] != SIGNATURE {
        return Err(PptxError::Invalid("not a compound file".into()));
    }
    let major = read_u16(data, 26).unwrap_or(3);
    let sector_shift = read_u16(data, 30).unwrap_or(9) as usize;
    let mini_shift = read_u16(data, 32).unwrap_or(6) as usize;
    if sector_shift < 7 || sector_shift > 16 || mini_shift < 3 || mini_shift > sector_shift {
        return Err(PptxError::Invalid("compound file has an invalid sector size".into()));
    }
    let sector_size = 1usize << sector_shift;
    let mini_size = 1usize << mini_shift;
    let header_size = if major >= 4 { sector_size } else { 512 };
    let num_fat = read_u32(data, 44).unwrap_or(0) as usize;
    let first_dir = read_u32(data, 48).unwrap_or(ENDOFCHAIN);
    let cutoff = match read_u32(data, 56).unwrap_or(0) {
        0 => MINI_CUTOFF,
        v => v as usize,
    };
    let first_minifat = read_u32(data, 60).unwrap_or(ENDOFCHAIN);
    let num_minifat = read_u32(data, 64).unwrap_or(0) as usize;
    let first_difat = read_u32(data, 68).unwrap_or(ENDOFCHAIN);
    let num_difat = read_u32(data, 72).unwrap_or(0) as usize;

    let sector = |sid: u32| -> &[u8] {
        if sid == ENDOFCHAIN || sid == FREESECT || sid == FATSECT || sid == DIFSECT {
            return &[];
        }
        let off = header_size.saturating_add(sid as usize * sector_size);
        match data.get(off..off + sector_size) {
            Some(slice) => slice,
            None => &[],
        }
    };

    let mut fat_sectors: Vec<u32> = Vec::new();
    for i in 0..109 {
        if let Some(v) = read_u32(data, 76 + i * 4) {
            if v != FREESECT && v != ENDOFCHAIN {
                fat_sectors.push(v);
            }
        }
    }
    let per = sector_size / 4 - 1;
    let mut cur = first_difat;
    for _ in 0..num_difat {
        if cur == ENDOFCHAIN || cur == FREESECT {
            break;
        }
        let buf = sector(cur);
        if buf.len() < sector_size {
            break;
        }
        for i in 0..per {
            if let Some(v) = read_u32(buf, i * 4) {
                if v != FREESECT && v != ENDOFCHAIN {
                    fat_sectors.push(v);
                }
            }
        }
        cur = read_u32(buf, per * 4).unwrap_or(ENDOFCHAIN);
    }
    fat_sectors.truncate(num_fat.max(fat_sectors.len()));
    let mut fat: Vec<u32> = Vec::new();
    for sid in fat_sectors {
        let buf = sector(sid);
        if buf.len() < sector_size {
            continue;
        }
        for i in 0..sector_size / 4 {
            fat.push(read_u32(buf, i * 4).unwrap_or(FREESECT));
        }
    }

    let mut dir_bytes: Vec<u8> = Vec::new();
    for sid in read_chain(&fat, first_dir)? {
        dir_bytes.extend_from_slice(sector(sid));
    }
    struct DirEntry {
        name: String,
        kind: u8,
        left: u32,
        right: u32,
        child: u32,
        clsid: [u8; 16],
        start: u32,
        size: u64,
    }
    let mut entries: Vec<DirEntry> = Vec::new();
    for chunk in dir_bytes.chunks_exact(128) {
        let name_len = read_u16(chunk, 64).unwrap_or(0) as usize;
        let name = if (2..=64).contains(&name_len) && name_len % 2 == 0 {
            let raw = &chunk[..name_len - 2];
            let units: Vec<u16> = raw
                .chunks_exact(2)
                .map(|c| u16::from_le_bytes([c[0], c[1]]))
                .collect();
            String::from_utf16_lossy(&units)
        } else {
            String::new()
        };
        let kind = chunk[66];
        let mut clsid = [0u8; 16];
        clsid.copy_from_slice(&chunk[80..96]);
        let start = read_u32(chunk, 116).unwrap_or(ENDOFCHAIN);
        let mut size = read_u64(chunk, 120).unwrap_or(0);
        if major < 4 {
            size &= 0xFFFF_FFFF;
        }
        entries.push(DirEntry {
            name,
            kind,
            left: read_u32(chunk, 68).unwrap_or(NOSTREAM),
            right: read_u32(chunk, 72).unwrap_or(NOSTREAM),
            child: read_u32(chunk, 76).unwrap_or(NOSTREAM),
            clsid,
            start,
            size,
        });
    }
    let root = entries.iter().find(|e| e.kind == 5);
    let mut mini_stream: Vec<u8> = Vec::new();
    if let Some(root) = root {
        if root.size > 0 {
            for sid in read_chain(&fat, root.start)? {
                mini_stream.extend_from_slice(sector(sid));
            }
            mini_stream.truncate(root.size as usize);
        }
    }
    let mut mini_fat: Vec<u32> = Vec::new();
    if first_minifat != ENDOFCHAIN && first_minifat != FREESECT && num_minifat > 0 {
        for sid in read_chain(&fat, first_minifat)? {
            let buf = sector(sid);
            for i in 0..buf.len() / 4 {
                mini_fat.push(read_u32(buf, i * 4).unwrap_or(FREESECT));
            }
        }
    }

    let read_stream = |entry: &DirEntry| -> Result<Vec<u8>> {
        if entry.size == 0 {
            return Ok(Vec::new());
        }
        let mut out = Vec::new();
        if (entry.size as usize) < cutoff && !mini_stream.is_empty() {
            for sid in read_chain(&mini_fat, entry.start)? {
                let off = sid as usize * mini_size;
                if off + mini_size > mini_stream.len() {
                    return Err(PptxError::Invalid(
                        "compound file mini stream chain is out of range".into(),
                    ));
                }
                out.extend_from_slice(&mini_stream[off..off + mini_size]);
            }
        } else {
            for sid in read_chain(&fat, entry.start)? {
                out.extend_from_slice(sector(sid));
            }
        }
        out.truncate(entry.size as usize);
        Ok(out)
    };

    let mut streams: BTreeMap<String, Vec<u8>> = BTreeMap::new();
    fn walk(
        idx: u32,
        prefix: &str,
        entries: &[DirEntry],
        streams: &mut BTreeMap<String, Vec<u8>>,
        read_stream: &dyn Fn(&DirEntry) -> Result<Vec<u8>>,
    ) -> Result<()> {
        if idx == NOSTREAM || idx as usize >= entries.len() {
            return Ok(());
        }
        let e = &entries[idx as usize];
        walk(e.left, prefix, entries, streams, read_stream)?;
        let path = format!("{prefix}{}", e.name);
        if e.kind == 2 {
            streams.insert(path, read_stream(e)?);
        } else if e.kind == 1 {
            walk(e.child, &format!("{path}/"), entries, streams, read_stream)?;
        }
        walk(e.right, prefix, entries, streams, read_stream)?;
        Ok(())
    }
    if let Some(root) = root {
        walk(root.child, "", &entries, &mut streams, &read_stream)?;
    }
    Ok(CfbFile {
        streams,
        root_clsid: root.map(|r| r.clsid).unwrap_or([0u8; 16]),
        major_version: major,
    })
}

/// Build a `\x01CompObj` stream in the layout Word and PowerPoint accept.
pub fn encode_compobj() -> Vec<u8> {
    fn pack_ansi(out: &mut Vec<u8>, text: &str) {
        let mut raw: Vec<u8> = text
            .chars()
            .map(|c| if (c as u32) < 0x100 { c as u8 } else { b'?' })
            .collect();
        raw.push(0);
        push_u32(out, raw.len() as u32);
        out.extend_from_slice(&raw);
    }
    let mut out = Vec::new();
    out.extend_from_slice(&1u16.to_le_bytes());
    out.extend_from_slice(&0xFFFEu16.to_le_bytes());
    push_u32(&mut out, COMPOBJ_OS_VERSION);
    push_u32(&mut out, 0xFFFF_FFFF);
    out.extend_from_slice(&CLSID_BYTES);
    pack_ansi(&mut out, USER_TYPE);
    pack_ansi(&mut out, CLIPBOARD_FORMAT);
    pack_ansi(&mut out, PROGID);
    push_u32(&mut out, COMPOBJ_UNICODE_MARKER);
    push_u32(&mut out, 0);
    push_u32(&mut out, 0);
    push_u32(&mut out, 0);
    out
}

/// Decoded class information from a `\x01CompObj` stream.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CompObjInfo {
    pub clsid: [u8; 16],
    pub clsid_text: String,
    pub user_type: String,
    pub clipboard_format: String,
    pub progid: String,
}

fn read_ansi(data: &[u8], pos: &mut usize) -> String {
    let len = match read_u32(data, *pos) {
        Some(v) => v as usize,
        None => return String::new(),
    };
    *pos += 4;
    if len == 0 || len == 0xFFFF_FFFE || len == 0xFFFF_FFFF {
        return String::new();
    }
    let end = (*pos + len).min(data.len());
    let mut raw = &data[*pos..end];
    *pos = end;
    if raw.last() == Some(&0) {
        raw = &raw[..raw.len() - 1];
    }
    raw.iter().map(|&b| b as char).collect()
}

/// Parse a `\x01CompObj` stream.
pub fn decode_compobj(data: &[u8]) -> Result<CompObjInfo> {
    if data.len() < 28 {
        return Err(PptxError::Invalid("CompObj stream is truncated".into()));
    }
    let version = read_u16(data, 0).unwrap_or(0);
    let byte_order = read_u16(data, 2).unwrap_or(0);
    if version != 1 || byte_order != 0xFFFE {
        return Err(PptxError::Invalid("unsupported CompObj header".into()));
    }
    let mut clsid = [0u8; 16];
    clsid.copy_from_slice(&data[12..28]);
    let mut pos = 28usize;
    let user_type = read_ansi(data, &mut pos);
    let clipboard_format = read_ansi(data, &mut pos);
    let progid = read_ansi(data, &mut pos);
    Ok(CompObjInfo {
        clsid,
        clsid_text: clsid_text(&clsid),
        user_type,
        clipboard_format,
        progid,
    })
}

/// The 20-byte `\x01Ole` stream of an embedded object.
pub fn encode_ole() -> Vec<u8> {
    let mut out = Vec::with_capacity(20);
    push_u32(&mut out, OLE_VERSION);
    push_u32(&mut out, OLE_FLAGS_EMBEDDED);
    out.extend_from_slice(&[0u8; 12]);
    out
}

/// The 6-byte `\x03ObjInfo` stream: presentation format metafile, EMF queried.
pub fn encode_objinfo() -> Vec<u8> {
    vec![0x00, 0x00, 0x03, 0x00, 0x04, 0x00]
}

/// Build the compound file for one equation object.
///
/// `payload_json` is stored verbatim in the `Formularly Equation` stream and
/// `preview` (the cached picture, if any) in `Formularly Preview`.
pub fn build_equation_ole(payload_json: &str, preview: Option<&[u8]>) -> Result<Vec<u8>> {
    let mut streams: Vec<(String, Vec<u8>)> = vec![
        (COMPOBJ_STREAM.to_string(), encode_compobj()),
        (OLE_STREAM.to_string(), encode_ole()),
        (OBJINFO_STREAM.to_string(), encode_objinfo()),
        (
            EQUATION_STREAM.to_string(),
            payload_json.as_bytes().to_vec(),
        ),
    ];
    if let Some(preview) = preview {
        streams.push((PREVIEW_STREAM.to_string(), preview.to_vec()));
    }
    build_cfb(&streams, &CLSID_BYTES)
}

/// A parsed Formularly equation object.
#[derive(Debug, Clone)]
pub struct EquationObject {
    pub payload_json: String,
    pub preview: Option<Vec<u8>>,
    pub compobj: CompObjInfo,
    pub root_clsid: [u8; 16],
    pub streams: BTreeMap<String, Vec<u8>>,
}

/// Parse a compound file produced by [`build_equation_ole`].
pub fn parse_equation_ole(data: &[u8]) -> Result<EquationObject> {
    let cfb = read_cfb(data)?;
    let payload = cfb
        .stream(EQUATION_STREAM)
        .ok_or_else(|| PptxError::Invalid("equation object has no equation stream".into()))?;
    let payload_json = String::from_utf8(payload.to_vec())
        .map_err(|_| PptxError::Invalid("equation stream is not UTF-8".into()))?;
    let compobj_bytes = cfb
        .stream(COMPOBJ_STREAM)
        .ok_or_else(|| PptxError::Invalid("equation object has no CompObj stream".into()))?;
    let compobj = decode_compobj(compobj_bytes)?;
    Ok(EquationObject {
        payload_json,
        preview: cfb.stream(PREVIEW_STREAM).map(|v| v.to_vec()),
        compobj,
        root_clsid: cfb.root_clsid,
        streams: cfb.streams,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn clsid_text_matches_registry_form() {
        assert_eq!(clsid_text(&CLSID_BYTES), CLSID_TEXT);
    }

    #[test]
    fn compobj_round_trip() {
        let raw = encode_compobj();
        assert_eq!(&raw[..4], &[1, 0, 0xFE, 0xFF]);
        let info = decode_compobj(&raw).expect("decode");
        assert_eq!(info.progid, PROGID);
        assert_eq!(info.user_type, USER_TYPE);
        assert_eq!(info.clipboard_format, CLIPBOARD_FORMAT);
        assert_eq!(info.clsid, CLSID_BYTES);
        assert_eq!(info.clsid_text, CLSID_TEXT);
        assert_eq!(raw.len(), 121);
    }

    #[test]
    fn compound_file_round_trips_small_and_large_streams() {
        let small = b"small stream contents".to_vec();
        let large = vec![0xABu8; 9000];
        let empty: Vec<u8> = Vec::new();
        let streams = vec![
            ("\u{1}CompObj".to_string(), encode_compobj()),
            ("\u{1}Ole".to_string(), encode_ole()),
            ("\u{3}ObjInfo".to_string(), encode_objinfo()),
            ("Small".to_string(), small.clone()),
            ("Large".to_string(), large.clone()),
            ("Empty".to_string(), empty.clone()),
        ];
        let raw = build_cfb(&streams, &CLSID_BYTES).expect("build");
        assert_eq!(&raw[..8], &SIGNATURE);
        assert_eq!(raw.len() % 512, 0);
        let parsed = read_cfb(&raw).expect("read");
        assert_eq!(parsed.root_clsid, CLSID_BYTES);
        assert_eq!(parsed.major_version, 3);
        assert_eq!(parsed.stream("Small").unwrap(), small.as_slice());
        assert_eq!(parsed.stream("Large").unwrap(), large.as_slice());
        assert_eq!(parsed.stream("Empty").unwrap(), &[] as &[u8]);
    }

    #[test]
    fn equation_object_has_expected_streams() {
        let payload = r#"{"format":"formularly-equation","format_version":1,"id":"eq_AAAAAAAAAAAA","latex":"x^2+1"}"#;
        let preview = b"WMF-PREVIEW-BYTES";
        let raw = build_equation_ole(payload, Some(preview)).expect("build");
        let parsed = parse_equation_ole(&raw).expect("parse");
        assert_eq!(parsed.payload_json, payload);
        assert_eq!(parsed.preview.as_deref(), Some(preview.as_slice()));
        assert_eq!(parsed.compobj.progid, PROGID);
        assert_eq!(parsed.compobj.clsid_text, CLSID_TEXT);
        assert_eq!(parsed.root_clsid, CLSID_BYTES);
        assert_eq!(parsed.streams.len(), 5);
        assert_eq!(
            parsed.streams.get(OLE_STREAM).unwrap().as_slice(),
            &encode_ole()[..]
        );
        assert_eq!(
            parsed.streams.get(OBJINFO_STREAM).unwrap().as_slice(),
            &[0x00, 0x00, 0x03, 0x00, 0x04, 0x00]
        );
        assert_eq!(parsed.streams.get(OLE_STREAM).unwrap().len(), 20);
    }

    #[test]
    fn large_payload_uses_regular_sectors() {
        let payload = format!("{{\"id\":\"eq_AAAAAAAAAAAA\",\"blob\":\"{}\"}}", "x".repeat(7000));
        let raw = build_equation_ole(&payload, None).expect("build");
        let parsed = parse_equation_ole(&raw).expect("parse");
        assert_eq!(parsed.payload_json, payload);
        assert!(parsed.preview.is_none());
        assert_eq!(parsed.compobj.progid, PROGID);
    }
}
