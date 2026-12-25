//! Compound File Binary (OLE storage) writer and reader for embedded objects.
//!
//! Word and PowerPoint store an embedded object as a compound file inside the
//! package (`word/embeddings/eqe_<id>.bin`).  A Formularly equation object
//! keeps its canonical JSON payload in the `Formularly Equation` stream beside
//! the OLE plumbing streams (`\x01CompObj`, `\x01Ole`, `\x03ObjInfo`) and a
//! copy of the preview picture in `Formularly Preview`.
//!
//! The writer emits a compact version 3 file (512-byte sectors) with the
//! mini stream used for small streams.  The reader handles version 3 and 4
//! files so objects written by other producers can be inspected.

use std::collections::BTreeMap;

use crate::object::{
    CLSID_BYTES, CLIPBOARD_FORMAT, COMPOBJ_OS_VERSION, COMPOBJ_UNICODE_MARKER, OLE_FLAGS_EMBEDDED,
    OLE_VERSION, PROGID, USER_TYPE,
};

/// Compound file signature.
pub const SIGNATURE: [u8; 8] = [0xD0, 0xCF, 0x11, 0xE0, 0xA1, 0xB1, 0x1A, 0xE1];
/// Special sector numbers (MS-CFB 2.1).
pub const MAXREGSECT: u32 = 0xFFFF_FFFA;
pub const DIFSECT: u32 = 0xFFFF_FFFC;
pub const FATSECT: u32 = 0xFFFF_FFFD;
pub const ENDOFCHAIN: u32 = 0xFFFF_FFFE;
pub const FREESECT: u32 = 0xFFFF_FFFF;
pub const NOSTREAM: u32 = 0xFFFF_FFFF;
pub const MINI_CUTOFF: usize = 4096;
pub const MINI_SECTOR: usize = 64;
pub const V3_SECTOR_SIZE: usize = 512;

const OBJ_STORAGE: u8 = 1;
const OBJ_STREAM: u8 = 2;
const OBJ_ROOT: u8 = 5;
const COLOR_BLACK: u8 = 1;

/// Errors raised by the compound file encoder or decoder.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CfbError(pub String);

impl std::fmt::Display for CfbError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}
impl std::error::Error for CfbError {}

impl From<String> for CfbError {
    fn from(value: String) -> Self {
        CfbError(value)
    }
}

/// Whether `data` starts with the compound file signature.
pub fn is_cfb(data: &[u8]) -> bool {
    data.len() >= 8 && data[..8] == SIGNATURE
}

fn u16_at(data: &[u8], off: usize) -> u16 {
    u16::from_le_bytes([data[off], data[off + 1]])
}

fn u32_at(data: &[u8], off: usize) -> u32 {
    u32::from_le_bytes([data[off], data[off + 1], data[off + 2], data[off + 3]])
}

fn u64_at(data: &[u8], off: usize) -> u64 {
    let mut b = [0u8; 8];
    b.copy_from_slice(&data[off..off + 8]);
    u64::from_le_bytes(b)
}

/// Parse `{XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX}` into its 16-byte
/// little-endian form.
pub fn clsid_from_str(text: &str) -> Result<[u8; 16], CfbError> {
    let cleaned: String = text
        .trim()
        .trim_matches(|c| c == '{' || c == '}')
        .chars()
        .filter(|c| *c != '-')
        .collect();
    if cleaned.len() != 32 {
        return Err(CfbError("a CLSID string has 32 hexadecimal digits".to_string()));
    }
    let raw = hex_decode(&cleaned)?;
    let mut out = [0u8; 16];
    let d1 = u32::from_be_bytes([raw[0], raw[1], raw[2], raw[3]]);
    let d2 = u16::from_be_bytes([raw[4], raw[5]]);
    let d3 = u16::from_be_bytes([raw[6], raw[7]]);
    out[0..4].copy_from_slice(&d1.to_le_bytes());
    out[4..6].copy_from_slice(&d2.to_le_bytes());
    out[6..8].copy_from_slice(&d3.to_le_bytes());
    out[8..16].copy_from_slice(&raw[8..16]);
    Ok(out)
}

/// Format 16 little-endian GUID bytes as a braced upper-case string.
pub fn clsid_to_str(raw: &[u8]) -> Result<String, CfbError> {
    if raw.len() != 16 {
        return Err(CfbError("a CLSID is 16 bytes".to_string()));
    }
    let d1 = u32::from_le_bytes([raw[0], raw[1], raw[2], raw[3]]);
    let d2 = u16::from_le_bytes([raw[4], raw[5]]);
    let d3 = u16::from_le_bytes([raw[6], raw[7]]);
    let mut rest = String::new();
    for b in &raw[8..16] {
        rest.push_str(&format!("{:02X}", b));
    }
    Ok(format!(
        "{{{:08X}-{:04X}-{:04X}-{}-{}}}",
        d1,
        d2,
        d3,
        &rest[..4],
        &rest[4..]
    ))
}

fn hex_decode(text: &str) -> Result<Vec<u8>, CfbError> {
    let bytes = text.as_bytes();
    if bytes.len() % 2 != 0 {
        return Err(CfbError("odd number of hexadecimal digits".to_string()));
    }
    let mut out = Vec::with_capacity(bytes.len() / 2);
    for pair in bytes.chunks(2) {
        let hi = (pair[0] as char).to_digit(16);
        let lo = (pair[1] as char).to_digit(16);
        match (hi, lo) {
            (Some(h), Some(l)) => out.push((h * 16 + l) as u8),
            _ => return Err(CfbError("invalid hexadecimal digit".to_string())),
        }
    }
    Ok(out)
}

/// Sort key used by the directory red-black tree: name length in UTF-16 code
/// units first, then upper-cased UTF-16 code units.
pub fn name_sort_key(name: &str) -> (usize, Vec<u16>) {
    let units: Vec<u16> = name.encode_utf16().collect();
    let upper: Vec<u16> = units
        .iter()
        .map(|&u| {
            let ch = char::from_u32(u as u32).unwrap_or('\u{fffd}');
            let mut up = ch.to_uppercase();
            let first = up.next();
            match (first, up.next()) {
                (Some(c), None) if (c as u32) < 0x10000 => c as u16,
                _ => u,
            }
        })
        .collect();
    (units.len(), upper)
}

fn validate_name(name: &str) -> Result<(), CfbError> {
    if name.is_empty() {
        return Err(CfbError("directory entry name must not be empty".to_string()));
    }
    if name.encode_utf16().count() > 31 {
        return Err(CfbError(format!("directory entry name is too long: {name:?}")));
    }
    for ch in name.chars() {
        if ch == '\0' || matches!(ch, '/' | '\\' | ':' | '!') {
            return Err(CfbError(format!("directory entry name contains a forbidden character: {name:?}")));
        }
    }
    Ok(())
}

/// One stream to place in the root storage.
#[derive(Debug, Clone)]
pub struct Stream {
    pub name: String,
    pub data: Vec<u8>,
}

impl Stream {
    pub fn new(name: &str, data: impl Into<Vec<u8>>) -> Self {
        Stream {
            name: name.to_string(),
            data: data.into(),
        }
    }
}

/// Build a version 3 compound file holding `streams` at the root storage.
pub fn build_cfb(streams: &[Stream], root_clsid: &[u8; 16]) -> Result<Vec<u8>, CfbError> {
    let sector_size = V3_SECTOR_SIZE;
    let mut items: Vec<(&str, &[u8])> = Vec::new();
    for stream in streams {
        if stream.name.is_empty() {
            continue;
        }
        validate_name(&stream.name)?;
        items.push((stream.name.as_str(), stream.data.as_slice()));
    }
    let mini_size = MINI_SECTOR;

    // Mini stream and mini FAT for streams below the cutoff.
    let mut mini_fat: Vec<u32> = Vec::new();
    let mut mini_data: Vec<u8> = Vec::new();
    let mut mini_start: BTreeMap<&str, u32> = BTreeMap::new();
    for (name, data) in &items {
        if data.is_empty() || data.len() >= MINI_CUTOFF {
            continue;
        }
        let count = (data.len() + mini_size - 1) / mini_size;
        let start = mini_fat.len() as u32;
        mini_start.insert(*name, start);
        for i in 0..count {
            mini_fat.push(if i + 1 < count {
                start + i as u32 + 1
            } else {
                ENDOFCHAIN
            });
        }
        mini_data.extend_from_slice(data);
        mini_data.resize(mini_data.len() + (count * mini_size - data.len()), 0);
    }
    let mini_sectors = if mini_data.is_empty() {
        0
    } else {
        (mini_data.len() + sector_size - 1) / sector_size
    };
    let minifat_sectors = if mini_fat.is_empty() {
        0
    } else {
        (mini_fat.len() * 4 + sector_size - 1) / sector_size
    };

    let mut large_sectors: BTreeMap<&str, usize> = BTreeMap::new();
    for (name, data) in &items {
        if data.len() >= MINI_CUTOFF {
            large_sectors.insert(*name, (data.len() + sector_size - 1) / sector_size);
        }
    }
    let data_sector_count: usize =
        large_sectors.values().sum::<usize>() + mini_sectors;
    let dir_sectors = (128 * (1 + items.len()) + sector_size - 1) / sector_size;
    let mut fat_sectors = 1usize;
    loop {
        let total = data_sector_count + minifat_sectors + dir_sectors + fat_sectors;
        let needed = (total * 4 + sector_size - 1) / sector_size;
        if needed == fat_sectors {
            break;
        }
        fat_sectors = needed;
    }
    if fat_sectors > 109 {
        return Err(CfbError("compound file too large for the header DIFAT".to_string()));
    }
    let total_sectors = data_sector_count + minifat_sectors + dir_sectors + fat_sectors;
    let mut fat = vec![FREESECT; fat_sectors * (sector_size / 4)];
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
    let mut large_start: BTreeMap<&str, usize> = BTreeMap::new();
    for (name, data) in &items {
        if data.len() < MINI_CUTOFF {
            continue;
        }
        let count = large_sectors[*name];
        large_start.insert(*name, next_sector);
        allocate_chain(&mut fat, count, next_sector);
        next_sector += count;
    }
    let mini_stream_start = if mini_sectors > 0 {
        let s = next_sector;
        allocate_chain(&mut fat, mini_sectors, next_sector);
        next_sector += mini_sectors;
        s as u32
    } else {
        ENDOFCHAIN
    };
    let minifat_start = if minifat_sectors > 0 {
        let s = next_sector;
        allocate_chain(&mut fat, minifat_sectors, next_sector);
        next_sector += minifat_sectors;
        s as u32
    } else {
        ENDOFCHAIN
    };
    let dir_start = next_sector;
    allocate_chain(&mut fat, dir_sectors, dir_start);
    next_sector += dir_sectors;
    let fat_start = next_sector;
    for i in 0..fat_sectors {
        fat[fat_start + i] = FATSECT;
    }
    let _ = total_sectors;

    #[allow(clippy::too_many_arguments)]
    fn make_entry(
        name: &str,
        kind: u8,
        start: u32,
        size: u64,
        clsid: &[u8],
        left: u32,
        right: u32,
        child: u32,
    ) -> Vec<u8> {
        let mut raw = vec![0u8; 128];
        let enc: Vec<u16> = name.encode_utf16().collect();
        for (i, unit) in enc.iter().enumerate() {
            raw[i * 2..i * 2 + 2].copy_from_slice(&unit.to_le_bytes());
        }
        if enc.len() < 31 {
            // Terminating NUL is already zero.
        }
        let name_len = (enc.len() + 1) * 2;
        raw[64..66].copy_from_slice(&(name_len as u16).to_le_bytes());
        raw[66] = kind;
        raw[67] = COLOR_BLACK;
        raw[68..72].copy_from_slice(&left.to_le_bytes());
        raw[72..76].copy_from_slice(&right.to_le_bytes());
        raw[76..80].copy_from_slice(&child.to_le_bytes());
        let clsid_len = clsid.len().min(16);
        raw[80..80 + clsid_len].copy_from_slice(&clsid[..clsid_len]);
        raw[116..120].copy_from_slice(&start.to_le_bytes());
        raw[120..128].copy_from_slice(&(size as u64).to_le_bytes());
        raw
    }

    let names: Vec<&str> = items.iter().map(|(n, _)| *n).collect();
    let data_by_name: BTreeMap<&str, &[u8]> =
        items.iter().map(|(n, d)| (*n, *d)).collect();
    let mut order: Vec<usize> = (0..items.len()).collect();
    order.sort_by_key(|&i| name_sort_key(names[i]));
    // index_of maps an item's original position to its directory slot (1-based;
    // slot 0 is the root entry).
    let mut index_of: BTreeMap<usize, usize> = BTreeMap::new();
    for (pos, &orig) in order.iter().enumerate() {
        index_of.insert(orig, pos + 1);
    }
    let mut entries: Vec<Vec<u8>> = vec![vec![0u8; 128]; 1 + items.len()];

    fn fill(
        lo: usize,
        hi: usize,
        order: &[usize],
        index_of: &BTreeMap<usize, usize>,
        names: &[&str],
        data_by_name: &BTreeMap<&str, &[u8]>,
        mini_start: &BTreeMap<&str, u32>,
        large_start: &BTreeMap<&str, usize>,
        entries: &mut Vec<Vec<u8>>,
    ) -> u32 {
        if lo > hi {
            return NOSTREAM;
        }
        let mid = (lo + hi) / 2;
        let original = order[mid];
        let idx = index_of[&original];
        let name = names[original];
        let left_idx = if lo < mid {
            index_of[&order[(lo + mid - 1) / 2]]
        } else {
            NOSTREAM as usize
        };
        let right_idx = if mid < hi {
            index_of[&order[(mid + 1 + hi) / 2]]
        } else {
            NOSTREAM as usize
        };
        let data = data_by_name[name];
        let (start, size) = if data.is_empty() {
            (ENDOFCHAIN, 0u64)
        } else if data.len() < MINI_CUTOFF {
            (mini_start[name], data.len() as u64)
        } else {
            (large_start[name] as u32, data.len() as u64)
        };
        entries[idx] = make_entry(
            name,
            OBJ_STREAM,
            start,
            size,
            &[0u8; 16],
            left_idx as u32,
            right_idx as u32,
            NOSTREAM,
        );
        if lo < mid {
            fill(lo, mid - 1, order, index_of, names, data_by_name, mini_start, large_start, entries);
        }
        if mid < hi {
            fill(mid + 1, hi, order, index_of, names, data_by_name, mini_start, large_start, entries);
        }
        idx as u32
    }

    let root_child = if order.is_empty() {
        NOSTREAM
    } else {
        fill(
            0,
            order.len() - 1,
            &order,
            &index_of,
            &names,
            &data_by_name,
            &mini_start,
            &large_start,
            &mut entries,
        )
    };
    entries[0] = make_entry(
        "Root Entry",
        OBJ_ROOT,
        mini_stream_start,
        mini_data.len() as u64,
        root_clsid,
        NOSTREAM,
        NOSTREAM,
        root_child,
    );
    let _ = OBJ_STORAGE;

    let mut header = vec![0u8; 512];
    header[0..8].copy_from_slice(&SIGNATURE);
    header[24..26].copy_from_slice(&0x003Eu16.to_le_bytes());
    header[26..28].copy_from_slice(&0x0003u16.to_le_bytes());
    header[28..30].copy_from_slice(&0xFFFEu16.to_le_bytes());
    header[30..32].copy_from_slice(&9u16.to_le_bytes());
    header[32..34].copy_from_slice(&6u16.to_le_bytes());
    header[44..48].copy_from_slice(&(fat_sectors as u32).to_le_bytes());
    header[48..52].copy_from_slice(&(dir_start as u32).to_le_bytes());
    header[56..60].copy_from_slice(&(MINI_CUTOFF as u32).to_le_bytes());
    header[60..64].copy_from_slice(&minifat_start.to_le_bytes());
    header[64..68].copy_from_slice(&(minifat_sectors as u32).to_le_bytes());
    header[68..72].copy_from_slice(&ENDOFCHAIN.to_le_bytes());
    header[72..76].copy_from_slice(&0u32.to_le_bytes());
    for i in 0..109 {
        let value = if i < fat_sectors {
            (fat_start + i) as u32
        } else {
            FREESECT
        };
        header[76 + i * 4..80 + i * 4].copy_from_slice(&value.to_le_bytes());
    }

    let mut out = Vec::with_capacity(512 + total_sectors * sector_size);
    out.extend_from_slice(&header);
    for (name, data) in &items {
        if data.len() < MINI_CUTOFF {
            continue;
        }
        let count = large_sectors[*name];
        out.extend_from_slice(data);
        out.resize(out.len() + (count * sector_size - data.len()), 0);
    }
    if mini_sectors > 0 {
        out.extend_from_slice(&mini_data);
        out.resize(out.len() + (mini_sectors * sector_size - mini_data.len()), 0);
    }
    if minifat_sectors > 0 {
        let mut blob = Vec::with_capacity(mini_fat.len() * 4);
        for value in &mini_fat {
            blob.extend_from_slice(&value.to_le_bytes());
        }
        blob.resize(minifat_sectors * sector_size, 0);
        out.extend_from_slice(&blob);
    }
    let mut dir_blob = Vec::with_capacity(dir_sectors * sector_size);
    for entry in &entries {
        dir_blob.extend_from_slice(entry);
    }
    dir_blob.resize(dir_sectors * sector_size, 0);
    out.extend_from_slice(&dir_blob);
    let mut fat_blob = Vec::with_capacity(fat.len() * 4);
    for value in &fat {
        fat_blob.extend_from_slice(&value.to_le_bytes());
    }
    out.extend_from_slice(&fat_blob);
    Ok(out)
}

/// A parsed compound file.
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

    pub fn has_stream(&self, name: &str) -> bool {
        self.streams.contains_key(name)
    }

    pub fn clsid_string(&self) -> String {
        clsid_to_str(&self.root_clsid).unwrap_or_default()
    }
}

fn read_chain(fat: &[u32], start: u32, limit: usize) -> Result<Vec<u32>, CfbError> {
    let mut out = Vec::new();
    let mut seen = std::collections::BTreeSet::new();
    let mut cur = start;
    while cur != ENDOFCHAIN && cur != FREESECT && (cur as usize) < fat.len() {
        if !seen.insert(cur) || out.len() > limit {
            return Err(CfbError("cyclic or oversized sector chain".to_string()));
        }
        out.push(cur);
        cur = fat[cur as usize];
    }
    Ok(out)
}

/// Read a version 3 or 4 compound file into its streams.
pub fn read_cfb(data: &[u8]) -> Result<CfbFile, CfbError> {
    if data.len() < 512 || !is_cfb(data) {
        return Err(CfbError("not a compound file".to_string()));
    }
    let major = u16_at(data, 26);
    let sector_shift = u16_at(data, 30);
    let mini_shift = u16_at(data, 32);
    let sector_size = 1usize << sector_shift;
    let mini_size = 1usize << mini_shift;
    let header_size = if major >= 4 { sector_size } else { 512 };
    let num_fat = u32_at(data, 44) as usize;
    let first_dir = u32_at(data, 48);
    let cutoff = u32_at(data, 56) as usize;
    let cutoff = if cutoff == 0 { MINI_CUTOFF } else { cutoff };
    let first_minifat = u32_at(data, 60);
    let num_minifat = u32_at(data, 64) as usize;
    let first_difat = u32_at(data, 68);
    let num_difat = u32_at(data, 72) as usize;

    let sector = |sid: u32| -> &[u8] {
        if sid == ENDOFCHAIN || sid == FREESECT || sid == FATSECT || sid == DIFSECT {
            return &[];
        }
        let off = header_size + sid as usize * sector_size;
        if off >= data.len() {
            return &[];
        }
        &data[off..(off + sector_size).min(data.len())]
    };

    let mut fat_sectors: Vec<u32> = Vec::new();
    for i in 0..109 {
        let v = u32_at(data, 76 + i * 4);
        if v != FREESECT && v != ENDOFCHAIN {
            fat_sectors.push(v);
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
            let v = u32_at(buf, i * 4);
            if v != FREESECT && v != ENDOFCHAIN {
                fat_sectors.push(v);
            }
        }
        cur = u32_at(buf, per * 4);
    }
    fat_sectors.truncate(num_fat.max(fat_sectors.len()));
    let mut fat: Vec<u32> = Vec::new();
    for sid in fat_sectors {
        let buf = sector(sid);
        if buf.len() < sector_size {
            continue;
        }
        for chunk in buf.chunks_exact(4) {
            fat.push(u32::from_le_bytes([chunk[0], chunk[1], chunk[2], chunk[3]]));
        }
    }

    let mut dir_bytes = Vec::new();
    for sid in read_chain(&fat, first_dir, 1_000_000)? {
        dir_bytes.extend_from_slice(sector(sid));
    }
    struct Entry {
        name: String,
        kind: u8,
        left: u32,
        right: u32,
        child: u32,
        clsid: [u8; 16],
        start: u32,
        size: usize,
    }
    let mut entries: Vec<Entry> = Vec::new();
    for chunk in dir_bytes.chunks(128) {
        if chunk.len() < 128 {
            break;
        }
        let name_len = u16_at(chunk, 64) as usize;
        let name = if name_len < 2 || name_len > 64 {
            String::new()
        } else {
            let units: Vec<u16> = chunk[..name_len - 2]
                .chunks_exact(2)
                .map(|c| u16::from_le_bytes([c[0], c[1]]))
                .collect();
            String::from_utf16_lossy(&units)
        };
        let kind = chunk[66];
        let mut clsid = [0u8; 16];
        clsid.copy_from_slice(&chunk[80..96]);
        let mut size = u64_at(chunk, 120) as usize;
        if major == 3 {
            size &= 0xFFFF_FFFF;
        }
        entries.push(Entry {
            name,
            kind,
            left: u32_at(chunk, 68),
            right: u32_at(chunk, 72),
            child: u32_at(chunk, 76),
            clsid,
            start: u32_at(chunk, 116),
            size,
        });
    }
    let root = entries.iter().find(|e| e.kind == OBJ_ROOT);
    let mut mini_stream: Vec<u8> = Vec::new();
    if let Some(root) = root {
        if root.size > 0 {
            for sid in read_chain(&fat, root.start, 1_000_000)? {
                mini_stream.extend_from_slice(sector(sid));
            }
            mini_stream.truncate(root.size);
        }
    }
    let mut mini_fat: Vec<u32> = Vec::new();
    if first_minifat != ENDOFCHAIN && first_minifat != FREESECT && num_minifat > 0 {
        let mut mf_bytes = Vec::new();
        for sid in read_chain(&fat, first_minifat, 1_000_000)? {
            mf_bytes.extend_from_slice(sector(sid));
        }
        for chunk in mf_bytes.chunks_exact(4) {
            mini_fat.push(u32::from_le_bytes([chunk[0], chunk[1], chunk[2], chunk[3]]));
        }
    }
    let read_stream = |entry: &Entry| -> Result<Vec<u8>, CfbError> {
        if entry.size == 0 {
            return Ok(Vec::new());
        }
        if entry.size < cutoff && !mini_stream.is_empty() {
            let mut out = Vec::new();
            for sid in read_chain(&mini_fat, entry.start, 1_000_000)? {
                let off = sid as usize * mini_size;
                let end = (off + mini_size).min(mini_stream.len());
                if off < mini_stream.len() {
                    out.extend_from_slice(&mini_stream[off..end]);
                }
            }
            out.truncate(entry.size);
            return Ok(out);
        }
        let mut out = Vec::new();
        for sid in read_chain(&fat, entry.start, 1_000_000)? {
            out.extend_from_slice(sector(sid));
        }
        out.truncate(entry.size);
        Ok(out)
    };

    let mut streams: BTreeMap<String, Vec<u8>> = BTreeMap::new();
    fn walk(
        idx: u32,
        prefix: &str,
        entries: &[Entry],
        streams: &mut BTreeMap<String, Vec<u8>>,
        read_stream: &dyn Fn(&Entry) -> Result<Vec<u8>, CfbError>,
    ) -> Result<(), CfbError> {
        if idx == NOSTREAM || idx as usize >= entries.len() {
            return Ok(());
        }
        let e = &entries[idx as usize];
        if e.kind == 0 {
            return Ok(());
        }
        walk(e.left, prefix, entries, streams, read_stream)?;
        let path = format!("{prefix}{}", e.name);
        if e.kind == OBJ_STREAM {
            streams.insert(path, read_stream(e)?);
        } else if e.kind == OBJ_STORAGE {
            walk(e.child, &format!("{path}/"), entries, streams, read_stream)?;
        }
        walk(e.right, prefix, entries, streams, read_stream)?;
        Ok(())
    }
    if let Some(root) = root {
        walk(root.child, "", &entries, &mut streams, &read_stream)?;
        for e in &entries {
            if e.kind == OBJ_STREAM && !streams.contains_key(&e.name) {
                streams.entry(e.name.clone()).or_insert(read_stream(e)?);
            }
        }
    }
    Ok(CfbFile {
        streams,
        root_clsid: root.map(|r| r.clsid).unwrap_or([0u8; 16]),
        major_version: major,
    })
}

// ---------------------------------------------------------------------------
// OLE plumbing streams
// ---------------------------------------------------------------------------

fn pack_ansi(text: &str) -> Vec<u8> {
    let mut raw: Vec<u8> = text
        .chars()
        .map(|c| if (c as u32) < 256 { c as u8 } else { b'?' })
        .collect();
    raw.push(0);
    let mut out = Vec::with_capacity(4 + raw.len());
    out.extend_from_slice(&(raw.len() as u32).to_le_bytes());
    out.extend_from_slice(&raw);
    out
}

/// Encode the `\x01CompObj` stream in the layout Word accepts.
pub fn encode_compobj(user_type: &str, clipboard_format: &str, progid: &str, clsid: &[u8; 16]) -> Vec<u8> {
    let mut out = Vec::new();
    out.extend_from_slice(&1u16.to_le_bytes());
    out.extend_from_slice(&0xFFFEu16.to_le_bytes());
    out.extend_from_slice(&COMPOBJ_OS_VERSION.to_le_bytes());
    out.extend_from_slice(&0xFFFF_FFFFu32.to_le_bytes());
    out.extend_from_slice(clsid);
    out.extend_from_slice(&pack_ansi(user_type));
    out.extend_from_slice(&pack_ansi(clipboard_format));
    out.extend_from_slice(&pack_ansi(progid));
    out.extend_from_slice(&COMPOBJ_UNICODE_MARKER.to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out
}

/// The default Formularly CompObj stream.
pub fn formularly_compobj() -> Vec<u8> {
    encode_compobj(USER_TYPE, CLIPBOARD_FORMAT, PROGID, &CLSID_BYTES)
}

/// Encode the `\x01Ole` stream (embedded object, 20 bytes).
pub fn encode_ole(embedded: bool) -> Vec<u8> {
    let flags = if embedded { OLE_FLAGS_EMBEDDED } else { 0 };
    let mut out = Vec::with_capacity(20);
    out.extend_from_slice(&OLE_VERSION.to_le_bytes());
    out.extend_from_slice(&flags.to_le_bytes());
    out.extend_from_slice(&[0u8; 12]);
    out
}

/// Encode the `\x03ObjInfo` stream for a presentation format.
pub fn encode_objinfo(cf: u16) -> Vec<u8> {
    let mut out = Vec::with_capacity(6);
    out.extend_from_slice(&0u16.to_le_bytes());
    out.extend_from_slice(&cf.to_le_bytes());
    out.extend_from_slice(&crate::object::ODT_QUERIED_EMF.to_le_bytes());
    out
}

/// Decoded `\x01CompObj` stream.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CompObj {
    pub version: u16,
    pub byte_order: u16,
    pub os_version: u32,
    pub reserved: u32,
    pub clsid: [u8; 16],
    pub user_type: String,
    pub clipboard_format: String,
    pub progid: String,
}

fn read_ansi(data: &[u8], pos: &mut usize) -> Option<String> {
    if *pos + 4 > data.len() {
        return None;
    }
    let len = u32_at(data, *pos) as usize;
    *pos += 4;
    if len == 0 || len == 0xFFFF_FFFE || len == 0xFFFF_FFFF {
        return Some(String::new());
    }
    if *pos + len > data.len() {
        return None;
    }
    let raw = &data[*pos..*pos + len];
    *pos += len;
    let raw = raw.strip_suffix(&[0]).unwrap_or(raw);
    Some(raw.iter().map(|b| *b as char).collect())
}

/// Decode a `\x01CompObj` stream.
pub fn decode_compobj(data: &[u8]) -> Result<CompObj, CfbError> {
    if data.len() < 28 {
        return Err(CfbError("CompObj stream is shorter than 28 bytes".to_string()));
    }
    let mut clsid = [0u8; 16];
    clsid.copy_from_slice(&data[12..28]);
    let mut pos = 28usize;
    let user_type = read_ansi(data, &mut pos).ok_or_else(|| CfbError("truncated CompObj".to_string()))?;
    let clipboard_format = read_ansi(data, &mut pos).ok_or_else(|| CfbError("truncated CompObj".to_string()))?;
    let progid = read_ansi(data, &mut pos).ok_or_else(|| CfbError("truncated CompObj".to_string()))?;
    Ok(CompObj {
        version: u16_at(data, 0),
        byte_order: u16_at(data, 2),
        os_version: u32_at(data, 4),
        reserved: u32_at(data, 8),
        clsid,
        user_type,
        clipboard_format,
        progid,
    })
}

/// Build the compound file for one embedded Formularly equation object.
///
/// `preview` is the picture shown in the document (EMF, WMF or PNG); its
/// bytes are stored in the `Formularly Preview` stream so the object alone is
/// enough to redraw the equation.
pub fn build_equation_ole(payload_json: &str, preview: Option<&[u8]>) -> Result<Vec<u8>, CfbError> {
    let cf = match preview {
        Some(bytes) if bytes.len() >= 8 && &bytes[..8] == b"\xd0\xcf\x11\xe0" => crate::object::ODT_CF_METAFILE,
        Some(bytes) if bytes.len() >= 4 && bytes[0] == 0x01 && bytes[1] == 0x00 && bytes[2] == 0x00 && bytes[3] == 0x00 => crate::object::ODT_CF_METAFILE,
        Some(bytes) if bytes.len() >= 2 && &bytes[..2] == b"\x89P" => crate::object::ODT_CF_BITMAP,
        Some(_) => crate::object::ODT_CF_METAFILE,
        None => crate::object::ODT_CF_METAFILE,
    };
    let mut streams = vec![
        Stream::new("\x01CompObj", formularly_compobj()),
        Stream::new("\x01Ole", encode_ole(true)),
        Stream::new("\x03ObjInfo", encode_objinfo(cf)),
        Stream::new(crate::object::OLE_EQUATION_STREAM, payload_json.as_bytes().to_vec()),
    ];
    if let Some(preview) = preview {
        streams.push(Stream::new(crate::object::OLE_PREVIEW_STREAM, preview.to_vec()));
    }
    build_cfb(&streams, &CLSID_BYTES)
}

/// Extract the canonical payload text from a Formularly equation object.
pub fn extract_equation_json(data: &[u8]) -> Option<String> {
    let cfb = read_cfb(data).ok()?;
    let raw = cfb.stream(crate::object::OLE_EQUATION_STREAM)?;
    let text = String::from_utf8_lossy(raw).trim_matches(|c: char| c == '\0' || c.is_whitespace()).to_string();
    if text.starts_with('{') {
        Some(text)
    } else {
        None
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample_streams() -> Vec<Stream> {
        vec![
            Stream::new("\x01CompObj", formularly_compobj()),
            Stream::new("\x01Ole", encode_ole(true)),
            Stream::new("\x03ObjInfo", encode_objinfo(crate::object::ODT_CF_METAFILE)),
            Stream::new("Formularly Equation", b"{\"format\":\"formularly-equation\",\"id\":\"eq_0123456789AB\"}".to_vec()),
            Stream::new("Formularly Preview", b"\xd7\xcd\xc6\x9a".to_vec()),
            Stream::new("Big", vec![7u8; 9000]),
        ]
    }

    #[test]
    fn round_trips_streams() {
        let streams = sample_streams();
        let blob = build_cfb(&streams, &CLSID_BYTES).unwrap();
        assert!(is_cfb(&blob));
        let parsed = read_cfb(&blob).unwrap();
        assert_eq!(parsed.major_version, 3);
        assert_eq!(parsed.root_clsid, CLSID_BYTES);
        for stream in &streams {
            assert_eq!(parsed.stream(&stream.name), Some(stream.data.as_slice()), "{}", stream.name);
        }
    }

    #[test]
    fn equation_object_has_plumbing_and_payload() {
        let payload = "{\"format\":\"formularly-equation\",\"id\":\"eq_0123456789AB\"}";
        let preview = b"\x01\x00\x00\x00\x10\x00\x00\x00".to_vec();
        let blob = build_equation_ole(payload, Some(&preview)).unwrap();
        assert!(blob.windows(PROGID.len()).any(|w| w == PROGID.as_bytes()));
        assert_eq!(extract_equation_json(&blob).as_deref(), Some(payload));
        let parsed = read_cfb(&blob).unwrap();
        assert_eq!(parsed.stream("Formularly Preview"), Some(preview.as_slice()));
        let compobj = decode_compobj(parsed.stream("\x01CompObj").unwrap()).unwrap();
        assert_eq!(compobj.progid, PROGID);
        assert_eq!(compobj.user_type, USER_TYPE);
        assert_eq!(compobj.clipboard_format, CLIPBOARD_FORMAT);
        assert_eq!(compobj.version, 1);
        assert_eq!(compobj.byte_order, 0xFFFE);
        assert_eq!(compobj.os_version, COMPOBJ_OS_VERSION);
        assert_eq!(compobj.reserved, 0xFFFF_FFFF);
        assert_eq!(compobj.clsid, CLSID_BYTES);
        assert_eq!(parsed.stream("\x01CompObj").unwrap().len(), 121);
        assert_eq!(parsed.stream("\x01Ole").unwrap().len(), 20);
        assert_eq!(parsed.stream("\x03ObjInfo").unwrap(), &[0, 0, 3, 0, 4, 0]);
    }

    #[test]
    fn clsid_round_trips() {
        assert_eq!(clsid_from_str(crate::object::CLSID_TEXT).unwrap(), CLSID_BYTES);
        assert_eq!(clsid_to_str(&CLSID_BYTES).unwrap(), crate::object::CLSID_TEXT);
    }

    #[test]
    fn deterministic_bytes() {
        let a = build_equation_ole("{\"format\":\"formularly-equation\"}", Some(b"pic")).unwrap();
        let b = build_equation_ole("{\"format\":\"formularly-equation\"}", Some(b"pic")).unwrap();
        assert_eq!(a, b);
    }
}
