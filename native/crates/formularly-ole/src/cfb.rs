//! Compound File Binary (OLE compound file) reader and writer.
//!
//! A pure implementation of the container format used for embedded OLE
//! objects in Word and PowerPoint packages.  It supports both version 3
//! (512-byte sectors) and version 4 (4096-byte sectors) files, the mini
//! stream and mini FAT, DIFAT chains for files with more than 109 FAT
//! sectors, nested storages, and the directory red-black tree.
//!
//! The public surface is small:
//!
//! ```ignore
//! let container = formularly_ole::cfb::read_cfb(&data)?;
//! let bytes = formularly_ole::cfb::write_cfb(&tree, 3, None)?;
//! assert!(formularly_ole::cfb::is_cfb(&bytes));
//! ```

use std::collections::{BTreeMap, HashMap, HashSet};

pub const CFB_SIGNATURE: [u8; 8] = [0xD0, 0xCF, 0x11, 0xE0, 0xA1, 0xB1, 0x1A, 0xE1];

/// Special sector numbers (MS-CFB 2.1).
pub const MAXREGSECT: u32 = 0xFFFFFFFA;
pub const DIFSECT: u32 = 0xFFFFFFFC;
pub const FATSECT: u32 = 0xFFFFFFFD;
pub const ENDOFCHAIN: u32 = 0xFFFFFFFE;
pub const FREESECT: u32 = 0xFFFFFFFF;
pub const NOSTREAM: u32 = 0xFFFFFFFF;

pub const HEADER_SIZE: usize = 512;
pub const MINI_SECTOR_SIZE: usize = 64;
pub const MINI_STREAM_CUTOFF: u32 = 4096;
pub const V3_SECTOR_SIZE: usize = 512;
pub const V4_SECTOR_SIZE: usize = 4096;

pub const OBJ_STORAGE: u8 = 1;
pub const OBJ_STREAM: u8 = 2;
pub const OBJ_ROOT: u8 = 5;

pub const COLOR_RED: u8 = 0;
pub const COLOR_BLACK: u8 = 1;

const NAME_MAX_UNITS: usize = 31;
const NAME_FORBIDDEN: &[char] = &['/', '\\', ':', '!'];
const MAX_V3_STREAM_SIZE: u64 = 0x80000000;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CfbError(pub String);

impl std::fmt::Display for CfbError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}", self.0)
    }
}

impl std::error::Error for CfbError {}

fn cfberr<T>(message: impl Into<String>) -> Result<T, CfbError> {
    Err(CfbError(message.into()))
}

// ---------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------

/// True when `data` starts with the compound file signature.
pub fn is_cfb(data: &[u8]) -> bool {
    data.len() >= 8 && data[..8] == CFB_SIGNATURE
}

/// Format a 16-byte little-endian GUID as `{XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX}`.
pub fn clsid_to_str(raw: &[u8; 16]) -> String {
    let data1 = u32::from_le_bytes([raw[0], raw[1], raw[2], raw[3]]);
    let data2 = u16::from_le_bytes([raw[4], raw[5]]);
    let data3 = u16::from_le_bytes([raw[6], raw[7]]);
    format!(
        "{{{:08X}-{:04X}-{:04X}-{:02X}{:02X}-{:02X}{:02X}{:02X}{:02X}{:02X}{:02X}}}",
        data1, data2, data3, raw[8], raw[9], raw[10], raw[11], raw[12], raw[13], raw[14], raw[15])
}

/// Parse `{XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX}` into its 16-byte little-endian form.
pub fn clsid_from_str(text: &str) -> Result<[u8; 16], CfbError> {
    let cleaned: String = text.trim().trim_matches(|c| c == '{' || c == '}').replace('-', "");
    if cleaned.len() != 32 {
        return cfberr("a CLSID string has 32 hexadecimal digits");
    }
    let mut raw = [0u8; 16];
    for i in 0..16 {
        let pair = &cleaned[i * 2..i * 2 + 2];
        raw[i] = u8::from_str_radix(pair, 16)
            .map_err(|_| CfbError("a CLSID string contains only hexadecimal digits".into()))?;
    }
    let data1 = u32::from_be_bytes([raw[0], raw[1], raw[2], raw[3]]);
    let data2 = u16::from_be_bytes([raw[4], raw[5]]);
    let data3 = u16::from_be_bytes([raw[6], raw[7]]);
    let mut out = [0u8; 16];
    out[0..4].copy_from_slice(&data1.to_le_bytes());
    out[4..6].copy_from_slice(&data2.to_le_bytes());
    out[6..8].copy_from_slice(&data3.to_le_bytes());
    out[8..16].copy_from_slice(&raw[8..16]);
    Ok(out)
}

/// Sort key used by the directory tree (MS-CFB 2.6.4).
///
/// Names compare first by length in UTF-16 code units and then by their
/// upper-cased UTF-16 code units.  Characters whose upper-case form is not
/// a single code unit compare as themselves.
pub fn cfb_name_key(name: &str) -> (usize, Vec<u16>) {
    let units: Vec<u16> = name.encode_utf16().collect();
    let mut upper = Vec::with_capacity(units.len());
    for &unit in &units {
        let mapped = char::from_u32(unit as u32).and_then(|ch| {
            let mut iter = ch.to_uppercase();
            let first = iter.next();
            if iter.next().is_none() {
                first.filter(|c| (*c as u32) < 0x10000)
            } else {
                None
            }
        });
        upper.push(mapped.map(|c| c as u16).unwrap_or(unit));
    }
    (units.len(), upper)
}

/// Check a directory entry name against the compound file restrictions.
pub fn validate_name(name: &str) -> Result<(), CfbError> {
    if name.is_empty() {
        return cfberr("directory entry name must not be empty");
    }
    if name.encode_utf16().count() > NAME_MAX_UNITS {
        return cfberr(format!("directory entry name exceeds {} UTF-16 code units: {name:?}",
                              NAME_MAX_UNITS));
    }
    for ch in name.chars() {
        if ch == '\0' || NAME_FORBIDDEN.contains(&ch) {
            return cfberr(format!("directory entry name contains a forbidden character {ch:?}: {name:?}"));
        }
    }
    Ok(())
}

// ---------------------------------------------------------------------------
// Public tree and entry types
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DirEntry {
    pub name: String,
    pub object_type: u8,
    pub color: u8,
    pub left: u32,
    pub right: u32,
    pub child: u32,
    pub clsid: [u8; 16],
    pub state_bits: u32,
    pub creation_time: u64,
    pub modified_time: u64,
    pub start_sector: u32,
    pub stream_size: u64,
}

impl Default for DirEntry {
    fn default() -> Self {
        DirEntry {
            name: String::new(),
            object_type: 0,
            color: COLOR_BLACK,
            left: NOSTREAM,
            right: NOSTREAM,
            child: NOSTREAM,
            clsid: [0u8; 16],
            state_bits: 0,
            creation_time: 0,
            modified_time: 0,
            start_sector: ENDOFCHAIN,
            stream_size: 0,
        }
    }
}

impl DirEntry {
    pub fn is_storage(&self) -> bool {
        self.object_type == OBJ_STORAGE || self.object_type == OBJ_ROOT
    }

    pub fn is_stream(&self) -> bool {
        self.object_type == OBJ_STREAM
    }
}

#[derive(Debug, Clone, PartialEq)]
pub enum Entry {
    Stream(Vec<u8>),
    Storage(Storage),
}

#[derive(Debug, Clone, PartialEq)]
pub struct Storage {
    pub name: String,
    pub clsid: [u8; 16],
    pub state_bits: u32,
    pub creation_time: u64,
    pub modified_time: u64,
    pub children: BTreeMap<String, Entry>,
}

impl Default for Storage {
    fn default() -> Self {
        Storage::new("Root Entry")
    }
}

impl Storage {
    pub fn new(name: &str) -> Self {
        Storage {
            name: name.to_string(),
            clsid: [0u8; 16],
            state_bits: 0,
            creation_time: 0,
            modified_time: 0,
            children: BTreeMap::new(),
        }
    }

    pub fn root() -> Self {
        Storage::new("Root Entry")
    }

    pub fn add_stream(&mut self, name: &str, data: &[u8]) -> &mut Self {
        self.children.insert(name.to_string(), Entry::Stream(data.to_vec()));
        self
    }

    pub fn add_storage(&mut self, name: &str, clsid: [u8; 16], state_bits: u32) -> &mut Storage {
        let entry = self.children.entry(name.to_string())
            .or_insert_with(|| Entry::Storage(Storage::new(name)));
        if !matches!(entry, Entry::Storage(_)) {
            *entry = Entry::Storage(Storage::new(name));
        }
        match entry {
            Entry::Storage(storage) => {
                storage.clsid = clsid;
                storage.state_bits = state_bits;
                storage
            }
            _ => unreachable!(),
        }
    }

    pub fn add_storage_node(&mut self, name: &str, storage: Storage) -> &mut Self {
        self.children.insert(name.to_string(), Entry::Storage(storage));
        self
    }
}

// ---------------------------------------------------------------------------
// Directory tree (red-black) construction and validation
// ---------------------------------------------------------------------------

struct BuildNode {
    name: String,
    key: (usize, Vec<u16>),
    is_storage: bool,
    data: Vec<u8>,
    clsid: [u8; 16],
    state_bits: u32,
    creation_time: u64,
    modified_time: u64,
    children: Vec<usize>,
    dir_index: usize,
    object_type: u8,
    left: Option<usize>,
    right: Option<usize>,
    parent: Option<usize>,
    color: u8,
    start_sector: u32,
    stream_size: u64,
}

impl BuildNode {
    fn new(name: &str, is_storage: bool) -> Self {
        BuildNode {
            name: name.to_string(),
            key: (0, Vec::new()),
            is_storage,
            data: Vec::new(),
            clsid: [0u8; 16],
            state_bits: 0,
            creation_time: 0,
            modified_time: 0,
            children: Vec::new(),
            dir_index: 0,
            object_type: if is_storage { OBJ_STORAGE } else { OBJ_STREAM },
            left: None,
            right: None,
            parent: None,
            color: COLOR_RED,
            start_sector: ENDOFCHAIN,
            stream_size: 0,
        }
    }
}

fn convert_entry(name: &str, entry: &Entry, nodes: &mut Vec<BuildNode>)
                 -> Result<usize, CfbError> {
    validate_name(name)?;
    let index = nodes.len();
    match entry {
        Entry::Stream(data) => {
            let mut node = BuildNode::new(name, false);
            node.data = data.clone();
            nodes.push(node);
            Ok(index)
        }
        Entry::Storage(storage) => {
            let mut node = BuildNode::new(name, true);
            node.clsid = storage.clsid;
            node.state_bits = storage.state_bits;
            node.creation_time = storage.creation_time;
            node.modified_time = storage.modified_time;
            nodes.push(node);
            let child_indices = convert_children(name, &storage.children, nodes)?;
            nodes[index].children = child_indices;
            Ok(index)
        }
    }
}

fn convert_children(parent_name: &str, mapping: &BTreeMap<String, Entry>,
                    nodes: &mut Vec<BuildNode>) -> Result<Vec<usize>, CfbError> {
    let mut seen: HashMap<(usize, Vec<u16>), String> = HashMap::new();
    let mut items: Vec<(String, usize)> = Vec::new();
    for (child_name, child_value) in mapping {
        let key = cfb_name_key(child_name);
        if let Some(previous) = seen.get(&key) {
            return cfberr(format!("duplicate entry name in {parent_name:?}: {previous:?} and {child_name:?}"));
        }
        seen.insert(key, child_name.clone());
        let index = convert_entry(child_name, child_value, nodes)?;
        nodes[index].key = cfb_name_key(child_name);
        items.push((child_name.clone(), index));
    }
    items.sort_by(|a, b| cfb_name_key(&a.0).cmp(&cfb_name_key(&b.0)));
    Ok(items.into_iter().map(|(_, index)| index).collect())
}

fn normalise_tree(tree: &Storage, root_clsid: Option<[u8; 16]>) -> Result<(Vec<BuildNode>, usize), CfbError> {
    let root_name = if tree.name.is_empty() || tree.name == "Root Entry" {
        "Root Entry"
    } else {
        tree.name.as_str()
    };
    let mut nodes: Vec<BuildNode> = Vec::new();
    let mut root = BuildNode::new(root_name, true);
    root.clsid = root_clsid.unwrap_or(tree.clsid);
    root.state_bits = tree.state_bits;
    root.creation_time = tree.creation_time;
    root.modified_time = tree.modified_time;
    nodes.push(root);
    let children = convert_children(root_name, &tree.children, &mut nodes)?;
    nodes[0].children = children;
    nodes[0].key = cfb_name_key(root_name);
    Ok((nodes, 0))
}

fn rb_rotate_left(nodes: &mut Vec<BuildNode>, root: Option<usize>, x: usize) -> Option<usize> {
    let y = nodes[x].right.expect("left rotation needs a right child");
    nodes[x].right = nodes[y].left;
    if let Some(left) = nodes[y].left {
        nodes[left].parent = Some(x);
    }
    nodes[y].parent = nodes[x].parent;
    let mut new_root = root;
    match nodes[x].parent {
        None => new_root = Some(y),
        Some(parent) => {
            if nodes[parent].left == Some(x) {
                nodes[parent].left = Some(y);
            } else {
                nodes[parent].right = Some(y);
            }
        }
    }
    nodes[y].left = Some(x);
    nodes[x].parent = Some(y);
    new_root
}

fn rb_rotate_right(nodes: &mut Vec<BuildNode>, root: Option<usize>, x: usize) -> Option<usize> {
    let y = nodes[x].left.expect("right rotation needs a left child");
    nodes[x].left = nodes[y].right;
    if let Some(right) = nodes[y].right {
        nodes[right].parent = Some(x);
    }
    nodes[y].parent = nodes[x].parent;
    let mut new_root = root;
    match nodes[x].parent {
        None => new_root = Some(y),
        Some(parent) => {
            if nodes[parent].right == Some(x) {
                nodes[parent].right = Some(y);
            } else {
                nodes[parent].left = Some(y);
            }
        }
    }
    nodes[y].right = Some(x);
    nodes[x].parent = Some(y);
    new_root
}

fn rb_insert(nodes: &mut Vec<BuildNode>, root: Option<usize>, node: usize) -> Option<usize> {
    nodes[node].left = None;
    nodes[node].right = None;
    nodes[node].parent = None;
    nodes[node].color = COLOR_RED;
    let mut parent: Option<usize> = None;
    let mut current = root;
    while let Some(idx) = current {
        parent = Some(idx);
        if nodes[node].key < nodes[idx].key {
            current = nodes[idx].left;
        } else {
            current = nodes[idx].right;
        }
    }
    nodes[node].parent = parent;
    let mut new_root = root;
    match parent {
        None => new_root = Some(node),
        Some(parent_idx) => {
            if nodes[node].key < nodes[parent_idx].key {
                nodes[parent_idx].left = Some(node);
            } else {
                nodes[parent_idx].right = Some(node);
            }
        }
    }
    rb_insert_fixup(nodes, new_root, node)
}

fn rb_insert_fixup(nodes: &mut Vec<BuildNode>, root: Option<usize>, z: usize) -> Option<usize> {
    let mut root = root;
    let mut z = z;
    while let Some(parent) = nodes[z].parent {
        if nodes[parent].color != COLOR_RED {
            break;
        }
        let Some(grand) = nodes[parent].parent else { break };
        if nodes[grand].left == Some(parent) {
            let uncle = nodes[grand].right;
            if let Some(uncle) = uncle {
                if nodes[uncle].color == COLOR_RED {
                    nodes[parent].color = COLOR_BLACK;
                    nodes[uncle].color = COLOR_BLACK;
                    nodes[grand].color = COLOR_RED;
                    z = grand;
                    continue;
                }
            }
            if nodes[parent].right == Some(z) {
                z = parent;
                root = rb_rotate_left(nodes, root, z);
                let Some(new_parent) = nodes[z].parent else { break };
                if nodes[new_parent].parent.is_none() {
                    // Parent is the root; the loop condition handles it.
                }
            }
            let Some(parent2) = nodes[z].parent else { break };
            let Some(grand2) = nodes[parent2].parent else { break };
            nodes[parent2].color = COLOR_BLACK;
            nodes[grand2].color = COLOR_RED;
            root = rb_rotate_right(nodes, root, grand2);
        } else {
            let uncle = nodes[grand].left;
            if let Some(uncle) = uncle {
                if nodes[uncle].color == COLOR_RED {
                    nodes[parent].color = COLOR_BLACK;
                    nodes[uncle].color = COLOR_BLACK;
                    nodes[grand].color = COLOR_RED;
                    z = grand;
                    continue;
                }
            }
            if nodes[parent].left == Some(z) {
                z = parent;
                root = rb_rotate_right(nodes, root, z);
            }
            let Some(parent2) = nodes[z].parent else { break };
            let Some(grand2) = nodes[parent2].parent else { break };
            nodes[parent2].color = COLOR_BLACK;
            nodes[grand2].color = COLOR_RED;
            root = rb_rotate_left(nodes, root, grand2);
        }
    }
    if let Some(root_idx) = root {
        nodes[root_idx].color = COLOR_BLACK;
    }
    root
}

fn build_sibling_tree(nodes: &mut Vec<BuildNode>, children: &[usize]) -> Option<usize> {
    let mut ordered: Vec<usize> = children.to_vec();
    ordered.sort_by(|a, b| nodes[*a].key.cmp(&nodes[*b].key));
    let mut root: Option<usize> = None;
    for node in ordered {
        root = rb_insert(nodes, root, node);
    }
    root
}

/// Validate ordering and red-black balance of one sibling tree.
pub fn validate_rb_tree(entries: &[Option<DirEntry>], root_index: u32, prefix: &str,
                    strict: bool) -> (Vec<String>, Vec<String>) {
    let mut errors: Vec<String> = Vec::new();
    let mut warnings: Vec<String> = Vec::new();
    if root_index == NOSTREAM {
        return (errors, warnings);
    }
    if root_index as usize >= entries.len() || entries[root_index as usize].is_none() {
        errors.push(format!("{prefix}: child index {root_index} is out of range"));
        return (errors, warnings);
    }
    let mut order: Vec<u32> = Vec::new();
    let mut stack: Vec<u32> = Vec::new();
    let mut current = root_index;
    let mut seen: HashSet<u32> = HashSet::new();
    while !stack.is_empty() || current != NOSTREAM {
        while current != NOSTREAM {
            if seen.contains(&current) {
                errors.push(format!("{prefix}: directory tree contains a cycle at index {current}"));
                return (errors, warnings);
            }
            seen.insert(current);
            if current as usize >= entries.len() || entries[current as usize].is_none() {
                errors.push(format!("{prefix}: directory tree points at missing entry {current}"));
                return (errors, warnings);
            }
            stack.push(current);
            current = entries[current as usize].as_ref().unwrap().left;
        }
        current = stack.pop().unwrap();
        order.push(current);
        current = entries[current as usize].as_ref().unwrap().right;
    }
    for pair in order.windows(2) {
        let left = entries[pair[0] as usize].as_ref().unwrap();
        let right = entries[pair[1] as usize].as_ref().unwrap();
        if !(cfb_name_key(&left.name) < cfb_name_key(&right.name)) {
            errors.push(format!("{prefix}: directory order is invalid: {:?} before {:?}",
                                left.name, right.name));
            break;
        }
    }
    let mut heights: HashMap<u32, i32> = HashMap::new();
    let mut post: Vec<(u32, bool)> = vec![(root_index, false)];
    while let Some((idx, expanded)) = post.pop() {
        let Some(entry) = entries[idx as usize].as_ref() else { continue };
        if !expanded {
            post.push((idx, true));
            if entry.right != NOSTREAM {
                post.push((entry.right, false));
            }
            if entry.left != NOSTREAM {
                post.push((entry.left, false));
            }
            continue;
        }
        let left = if entry.left != NOSTREAM && (entry.left as usize) < entries.len() {
            entries[entry.left as usize].as_ref()
        } else {
            None
        };
        let right = if entry.right != NOSTREAM && (entry.right as usize) < entries.len() {
            entries[entry.right as usize].as_ref()
        } else {
            None
        };
        if entry.color == COLOR_RED {
            if left.map(|e| e.color == COLOR_RED).unwrap_or(false)
                || right.map(|e| e.color == COLOR_RED).unwrap_or(false)
            {
                errors.push(format!("{prefix}: red directory entry {:?} has a red child", entry.name));
            }
        }
        let left_h = if entry.left == NOSTREAM { 1 } else { *heights.get(&entry.left).unwrap_or(&0) };
        let right_h = if entry.right == NOSTREAM { 1 } else { *heights.get(&entry.right).unwrap_or(&0) };
        if left_h != right_h {
            let message = format!("{prefix}: directory tree is unbalanced at {:?} ({left_h} vs {right_h} black nodes)",
                                  entry.name);
            if strict {
                errors.push(message);
            } else {
                warnings.push(message);
            }
            break;
        }
        heights.insert(idx, left_h + if entry.color == COLOR_BLACK { 1 } else { 0 });
    }
    let root_entry = entries[root_index as usize].as_ref().unwrap();
    if root_entry.color != COLOR_BLACK {
        let message = format!("{prefix}: directory tree root {:?} is not black", root_entry.name);
        if strict {
            errors.push(message);
        } else {
            warnings.push(message);
        }
    }
    (errors, warnings)
}

// ---------------------------------------------------------------------------
// Reader
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct CfbValidation {
    pub errors: Vec<String>,
    pub warnings: Vec<String>,
}

fn u16_at(data: &[u8], offset: usize) -> Option<u16> {
    data.get(offset..offset + 2).map(|s| u16::from_le_bytes([s[0], s[1]]))
}

fn u32_at(data: &[u8], offset: usize) -> Option<u32> {
    data.get(offset..offset + 4).map(|s| u32::from_le_bytes([s[0], s[1], s[2], s[3]]))
}

fn u64_at(data: &[u8], offset: usize) -> Option<u64> {
    data.get(offset..offset + 8).map(|s| {
        u64::from_le_bytes([s[0], s[1], s[2], s[3], s[4], s[5], s[6], s[7]])
    })
}

fn raw_sector(data: &[u8], sector_size: usize, num_sectors: usize, index: u32)
              -> Result<Vec<u8>, CfbError> {
    let index = index as usize;
    if index >= num_sectors {
        return cfberr(format!("sector {index} is outside the file ({num_sectors} sectors)"));
    }
    let start = sector_size * (index + 1);
    Ok(data[start..start + sector_size].to_vec())
}

fn chain(start: u32, table: &[u32], what: &str) -> Result<Vec<u32>, CfbError> {
    if start == ENDOFCHAIN || start == FREESECT {
        return Ok(Vec::new());
    }
    let mut chain_ids: Vec<u32> = Vec::new();
    let mut seen: HashSet<u32> = HashSet::new();
    let mut current = start;
    let limit = table.len() + 1;
    while current != ENDOFCHAIN {
        if current as usize >= table.len() || current >= MAXREGSECT {
            return cfberr(format!("{what} chain points to invalid sector 0x{current:08X}"));
        }
        if seen.contains(&current) || chain_ids.len() > limit {
            return cfberr(format!("{what} chain contains a cycle"));
        }
        seen.insert(current);
        chain_ids.push(current);
        current = table[current as usize];
    }
    Ok(chain_ids)
}

fn read_chain_bytes(data: &[u8], sector_size: usize, num_sectors: usize, start: u32,
                    table: &[u32], what: &str, size: Option<usize>) -> Result<Vec<u8>, CfbError> {
    let chain_ids = chain(start, table, what)?;
    let mut buffer: Vec<u8> = Vec::new();
    for sid in chain_ids {
        buffer.extend_from_slice(&raw_sector(data, sector_size, num_sectors, sid)?);
    }
    if let Some(size) = size {
        if buffer.len() < size {
            return cfberr(format!("{what} chain is shorter than its declared size {size}"));
        }
        buffer.truncate(size);
    }
    Ok(buffer)
}

#[derive(Debug, Clone)]
pub struct CompoundFile {
    pub data: Vec<u8>,
    pub major_version: u16,
    pub minor_version: u16,
    pub sector_size: usize,
    pub mini_sector_size: usize,
    pub mini_cutoff: u32,
    pub root_clsid: [u8; 16],
    pub entries: Vec<Option<DirEntry>>,
    paths: BTreeMap<String, usize>,
    index_paths: HashMap<usize, String>,
    children: HashMap<usize, Vec<usize>>,
    mini_stream: Vec<u8>,
    mini_fat: Vec<u32>,
    fat: Vec<u32>,
    num_dir_sectors: u32,
    num_fat: u32,
    num_sectors: usize,
}

impl CompoundFile {
    fn parse(data: Vec<u8>) -> Result<CompoundFile, CfbError> {
        if data.len() < HEADER_SIZE {
            return cfberr("compound file is shorter than its 512-byte header");
        }
        if data[..8] != CFB_SIGNATURE {
            return cfberr("not a compound file: bad signature");
        }
        let minor = u16_at(&data, 0x18).unwrap_or(0);
        let major = u16_at(&data, 0x1A).unwrap_or(0);
        let byte_order = u16_at(&data, 0x1C).unwrap_or(0);
        let sector_shift = u16_at(&data, 0x1E).unwrap_or(0);
        let mini_shift = u16_at(&data, 0x20).unwrap_or(0);
        if byte_order != 0xFFFE {
            return cfberr(format!("unsupported byte order 0x{byte_order:04X}"));
        }
        if major != 3 && major != 4 {
            return cfberr(format!("unsupported compound file version {major}"));
        }
        if minor != 0x003E {
            return cfberr(format!("unsupported minor version 0x{minor:04X}"));
        }
        let expected_shift = if major == 3 { 9 } else { 12 };
        if sector_shift != expected_shift {
            return cfberr(format!("sector shift {sector_shift} does not match version {major}"));
        }
        if mini_shift != 6 {
            return cfberr(format!("unsupported mini sector shift {mini_shift}"));
        }
        let sector_size = 1usize << sector_shift;
        let mini_sector_size = 1usize << mini_shift;

        let num_dir_sectors = u32_at(&data, 0x28).unwrap_or(0);
        let num_fat = u32_at(&data, 0x2C).unwrap_or(0);
        let first_dir = u32_at(&data, 0x30).unwrap_or(ENDOFCHAIN);
        let cutoff = u32_at(&data, 0x38).unwrap_or(MINI_STREAM_CUTOFF);
        let first_mfat = u32_at(&data, 0x3C).unwrap_or(ENDOFCHAIN);
        let num_mfat = u32_at(&data, 0x40).unwrap_or(0);
        let first_difat = u32_at(&data, 0x44).unwrap_or(ENDOFCHAIN);
        let num_difat = u32_at(&data, 0x48).unwrap_or(0);
        if cutoff != MINI_STREAM_CUTOFF {
            if cutoff < MINI_SECTOR_SIZE as u32 || cutoff > (1 << 20) {
                return cfberr(format!("invalid mini stream cutoff {cutoff}"));
            }
        }
        if data.len() % sector_size != 0 {
            return cfberr(format!("compound file length {} is not a multiple of the sector size {sector_size}",
                                  data.len()));
        }
        let num_sectors = data.len() / sector_size - 1;

        let mut difat: Vec<u32> = Vec::new();
        for i in 0..109 {
            difat.push(u32_at(&data, 0x4C + i * 4).unwrap_or(FREESECT));
        }
        let mut seen_difat: HashSet<u32> = HashSet::new();
        let mut next_difat = first_difat;
        let mut remaining = num_difat;
        let per_difat = sector_size / 4 - 1;
        let per_fat = sector_size / 4;
        let mut fat_sector_ids: Vec<u32> = Vec::new();
        while next_difat != ENDOFCHAIN && next_difat != FREESECT && remaining > 0 {
            if seen_difat.contains(&next_difat) {
                return cfberr("DIFAT chain contains a cycle");
            }
            seen_difat.insert(next_difat);
            let sector = raw_sector(&data, sector_size, num_sectors, next_difat)?;
            let mut values: Vec<u32> = Vec::with_capacity(per_fat);
            for i in 0..per_fat {
                values.push(u32::from_le_bytes([
                    sector[i * 4], sector[i * 4 + 1], sector[i * 4 + 2], sector[i * 4 + 3]]));
            }
            difat.extend_from_slice(&values[..per_difat]);
            next_difat = values[per_difat];
            remaining -= 1;
        }
        // Also include the ids from DIFAT sectors when the header count is 0
        // but the chain was followed; the loop already appended them.
        fat_sector_ids.extend(difat.iter().copied().filter(|&sid| sid != FREESECT));
        if fat_sector_ids.len() < num_fat as usize {
            return cfberr(format!("DIFAT lists {} FAT sectors, header declares {}",
                                  fat_sector_ids.len(), num_fat));
        }
        fat_sector_ids.truncate(num_fat as usize);

        let mut fat: Vec<u32> = Vec::new();
        for sid in &fat_sector_ids {
            let sector = raw_sector(&data, sector_size, num_sectors, *sid)?;
            for i in 0..per_fat {
                fat.push(u32::from_le_bytes([
                    sector[i * 4], sector[i * 4 + 1], sector[i * 4 + 2], sector[i * 4 + 3]]));
            }
        }

        let directory_bytes = read_chain_bytes(&data, sector_size, num_sectors, first_dir,
                                               &fat, "directory", None)?;
        let mut entries: Vec<Option<DirEntry>> = Vec::new();
        let mut offset = 0usize;
        while offset + 128 <= directory_bytes.len() {
            let chunk = &directory_bytes[offset..offset + 128];
            offset += 128;
            let name_len = u16::from_le_bytes([chunk[64], chunk[65]]) as usize;
            let obj_type = chunk[66];
            if obj_type == 0 {
                entries.push(None);
                continue;
            }
            let entry_index = entries.len();
            if name_len < 2 || name_len > 64 || name_len % 2 != 0 {
                return cfberr(format!("directory entry {entry_index} has an invalid name length {name_len}"));
            }
            let raw_name = &chunk[..name_len];
            if &raw_name[name_len - 2..] != [0, 0] {
                return cfberr(format!("directory entry {entry_index} name is not NUL-terminated"));
            }
            if raw_name[..name_len - 2].windows(2).any(|w| w == [0, 0]) {
                return cfberr(format!("directory entry {entry_index} name contains an embedded NUL"));
            }
            let units: Vec<u16> = raw_name[..name_len - 2].chunks(2)
                .map(|c| u16::from_le_bytes([c[0], c[1]])).collect();
            let name = String::from_utf16(&units)
                .map_err(|_| CfbError(format!("directory entry {entry_index} name is not valid UTF-16")))?;
            if obj_type != OBJ_STORAGE && obj_type != OBJ_STREAM && obj_type != OBJ_ROOT {
                return cfberr(format!("directory entry {entry_index} has an invalid object type {obj_type}"));
            }
            let color = chunk[67];
            if color != COLOR_RED && color != COLOR_BLACK {
                return cfberr(format!("directory entry {entry_index} has an invalid color flag {color}"));
            }
            let left = u32::from_le_bytes([chunk[68], chunk[69], chunk[70], chunk[71]]);
            let right = u32::from_le_bytes([chunk[72], chunk[73], chunk[74], chunk[75]]);
            let child = u32::from_le_bytes([chunk[76], chunk[77], chunk[78], chunk[79]]);
            let mut clsid = [0u8; 16];
            clsid.copy_from_slice(&chunk[80..96]);
            let state_bits = u32::from_le_bytes([chunk[96], chunk[97], chunk[98], chunk[99]]);
            let creation = u64_at(chunk, 100).unwrap_or(0);
            let modified = u64_at(chunk, 108).unwrap_or(0);
            let start = u32::from_le_bytes([chunk[116], chunk[117], chunk[118], chunk[119]]);
            let size = u64_at(chunk, 120).unwrap_or(0);
            entries.push(Some(DirEntry {
                name, object_type: obj_type, color, left, right, child, clsid,
                state_bits, creation_time: creation, modified_time: modified,
                start_sector: start, stream_size: size,
            }));
        }
        if entries.is_empty() || entries[0].is_none() {
            return cfberr("compound file has no root directory entry");
        }
        if entries[0].as_ref().unwrap().object_type != OBJ_ROOT {
            return cfberr("directory entry 0 is not a root storage");
        }
        let root_clsid = entries[0].as_ref().unwrap().clsid.clone();

        let mut mini_fat: Vec<u32> = Vec::new();
        if num_mfat > 0 {
            let mini_fat_bytes = read_chain_bytes(&data, sector_size, num_sectors, first_mfat,
                                                  &fat, "mini FAT", None)?;
            let count = mini_fat_bytes.len() / 4;
            for i in 0..count {
                mini_fat.push(u32::from_le_bytes([
                    mini_fat_bytes[i * 4], mini_fat_bytes[i * 4 + 1],
                    mini_fat_bytes[i * 4 + 2], mini_fat_bytes[i * 4 + 3]]));
            }
        }
        let root_entry = entries[0].as_ref().unwrap();
        let mini_stream = if root_entry.stream_size > 0 {
            read_chain_bytes(&data, sector_size, num_sectors, root_entry.start_sector,
                             &fat, "mini stream", Some(root_entry.stream_size as usize))?
        } else {
            Vec::new()
        };

        let mut cf = CompoundFile {
            data,
            major_version: major,
            minor_version: minor,
            sector_size,
            mini_sector_size,
            mini_cutoff: cutoff,
            root_clsid,
            entries,
            paths: BTreeMap::new(),
            index_paths: HashMap::new(),
            children: HashMap::new(),
            mini_stream,
            mini_fat,
            fat,
            num_dir_sectors,
            num_fat,
            num_sectors,
        };
        cf.collect_paths()?;
        Ok(cf)
    }

    fn collect_paths(&mut self) -> Result<(), CfbError> {
        let mut paths: BTreeMap<String, usize> = BTreeMap::new();
        let mut index_paths: HashMap<usize, String> = HashMap::new();
        let mut children_map: HashMap<usize, Vec<usize>> = HashMap::new();
        let mut visited: HashSet<usize> = HashSet::new();
        visited.insert(0);
        paths.insert(String::new(), 0);
        index_paths.insert(0, String::new());
        fn walk(cf: &CompoundFile, index: usize, prefix: &str,
                paths: &mut BTreeMap<String, usize>, index_paths: &mut HashMap<usize, String>,
                children_map: &mut HashMap<usize, Vec<usize>>, visited: &mut HashSet<usize>)
                -> Result<(), CfbError> {
            let entry = cf.entries[index].as_ref().unwrap();
            let mut children: Vec<usize> = Vec::new();
            let mut stack: Vec<u32> = Vec::new();
            let mut current = entry.child;
            let mut seen: HashSet<u32> = HashSet::new();
            while !stack.is_empty() || current != NOSTREAM {
                while current != NOSTREAM {
                    if seen.contains(&current) {
                        return cfberr(format!("directory tree contains a cycle at index {current}"));
                    }
                    seen.insert(current);
                    if current as usize >= cf.entries.len()
                        || cf.entries[current as usize].is_none()
                    {
                        return cfberr(format!("directory entry {index} points at missing child {current}"));
                    }
                    stack.push(current);
                    current = cf.entries[current as usize].as_ref().unwrap().left;
                }
                current = stack.pop().unwrap();
                children.push(current as usize);
                current = cf.entries[current as usize].as_ref().unwrap().right;
            }
            children_map.insert(index, children.clone());
            for child in children {
                if visited.contains(&child) {
                    return cfberr(format!("directory entry {child} appears more than once in the tree"));
                }
                visited.insert(child);
                let child_entry = cf.entries[child].as_ref().unwrap();
                if child_entry.name.is_empty() {
                    return cfberr(format!("directory entry {child} has an empty name"));
                }
                let path = if prefix.is_empty() {
                    child_entry.name.clone()
                } else {
                    format!("{prefix}/{}", child_entry.name)
                };
                paths.insert(path.clone(), child);
                index_paths.insert(child, path.clone());
                if child_entry.is_storage() {
                    walk(cf, child, &path, paths, index_paths, children_map, visited)?;
                }
            }
            Ok(())
        }
        walk(self, 0, "", &mut paths, &mut index_paths, &mut children_map, &mut visited)?;
        self.paths = paths;
        self.index_paths = index_paths;
        self.children = children_map;
        Ok(())
    }

    // -- public access ------------------------------------------------------

    pub fn num_fat(&self) -> u32 {
        self.num_fat
    }

    pub fn num_dir_sectors(&self) -> u32 {
        self.num_dir_sectors
    }

    /// Yield `(path, entry)` for every reachable entry, root included.
    pub fn walk(&self) -> Vec<(String, &DirEntry)> {
        let mut out: Vec<(String, &DirEntry)> = Vec::new();
        if let Some(root) = &self.entries[0] {
            out.push((String::new(), root));
        }
        for (path, index) in &self.paths {
            if !path.is_empty() {
                if let Some(entry) = &self.entries[*index] {
                    out.push((path.clone(), entry));
                }
            }
        }
        out
    }

    pub fn list_streams(&self) -> Vec<String> {
        self.paths.iter()
            .filter(|(path, index)| !path.is_empty()
                && self.entries[**index].as_ref().map(|e| e.is_stream()).unwrap_or(false))
            .map(|(path, _)| path.clone())
            .collect()
    }

    pub fn list_storages(&self) -> Vec<String> {
        self.paths.iter()
            .filter(|(path, index)| !path.is_empty()
                && self.entries[**index].as_ref().map(|e| e.is_storage()).unwrap_or(false))
            .map(|(path, _)| path.clone())
            .collect()
    }

    fn normalise_path(path: &str) -> String {
        path.replace('\\', "/").trim_matches('/').to_string()
    }

    pub fn exists(&self, path: &str) -> bool {
        self.paths.contains_key(&Self::normalise_path(path))
    }

    pub fn entry(&self, path: &str) -> Result<&DirEntry, CfbError> {
        let key = Self::normalise_path(path);
        match self.paths.get(&key) {
            Some(index) => Ok(self.entries[*index].as_ref().unwrap()),
            None => cfberr(format!("no such stream or storage: {path:?}")),
        }
    }

    pub fn get_clsid(&self, path: &str) -> Result<[u8; 16], CfbError> {
        Ok(self.entry(path)?.clsid)
    }

    pub fn stream_location(&self, path: &str) -> Result<&'static str, CfbError> {
        let entry = self.entry(path)?;
        if !entry.is_stream() {
            return cfberr(format!("{path:?} is not a stream"));
        }
        if entry.stream_size == 0 {
            return Ok("empty");
        }
        Ok(if entry.stream_size < self.mini_cutoff as u64 { "mini" } else { "regular" })
    }

    pub fn read_stream(&self, path: &str) -> Result<Vec<u8>, CfbError> {
        let key = Self::normalise_path(path);
        let Some(index) = self.paths.get(&key) else {
            return cfberr(format!("no such stream: {path:?}"));
        };
        let entry = self.entries[*index].as_ref().unwrap();
        if !entry.is_stream() {
            return cfberr(format!("{path:?} is not a stream"));
        }
        let size = entry.stream_size as usize;
        if size == 0 {
            return Ok(Vec::new());
        }
        if (entry.stream_size as u32) < self.mini_cutoff {
            self.read_mini_stream(entry)
        } else {
            read_chain_bytes(&self.data, self.sector_size, self.num_sectors, entry.start_sector,
                             &self.fat, &format!("stream {path:?}"), Some(size))
        }
    }

    fn read_mini_stream(&self, entry: &DirEntry) -> Result<Vec<u8>, CfbError> {
        let chain_ids = chain(entry.start_sector, &self.mini_fat,
                              &format!("mini stream {:?}", entry.name))?;
        let mut buffer: Vec<u8> = Vec::new();
        let msize = self.mini_sector_size;
        for sid in chain_ids {
            let offset = sid as usize * msize;
            let end = offset + msize;
            if end > self.mini_stream.len() {
                return cfberr(format!("mini sector {sid} is outside the mini stream"));
            }
            buffer.extend_from_slice(&self.mini_stream[offset..end]);
        }
        if buffer.len() < entry.stream_size as usize {
            return cfberr(format!("mini stream chain for {:?} is shorter than {} bytes",
                                  entry.name, entry.stream_size));
        }
        buffer.truncate(entry.stream_size as usize);
        Ok(buffer)
    }

    /// Return a [`Storage`] tree whose streams hold copies of the data.
    pub fn as_tree(&self) -> Storage {
        let root_entry = self.entries[0].as_ref().unwrap();
        let mut root = Storage::new(if root_entry.name.is_empty() { "Root Entry" } else { &root_entry.name });
        root.clsid = root_entry.clsid;
        root.state_bits = root_entry.state_bits;
        root.creation_time = root_entry.creation_time;
        root.modified_time = root_entry.modified_time;
        fn populate(cf: &CompoundFile, index: usize, storage: &mut Storage) {
            if let Some(children) = cf.children.get(&index) {
                for child_index in children {
                    let child = cf.entries[*child_index].as_ref().unwrap();
                    if child.is_storage() {
                        let mut sub = Storage::new(&child.name);
                        sub.clsid = child.clsid;
                        sub.state_bits = child.state_bits;
                        sub.creation_time = child.creation_time;
                        sub.modified_time = child.modified_time;
                        populate(cf, *child_index, &mut sub);
                        storage.children.insert(child.name.clone(), Entry::Storage(sub));
                    } else {
                        let path = cf.index_paths.get(child_index).cloned().unwrap_or_default();
                        let data = cf.read_stream(&path).unwrap_or_default();
                        storage.children.insert(child.name.clone(), Entry::Stream(data));
                    }
                }
            }
        }
        populate(self, 0, &mut root);
        root
    }

    /// Rewrite the file through [`write_cfb`] and return the new bytes.
    pub fn to_bytes(&self, version: Option<u16>) -> Result<Vec<u8>, CfbError> {
        let tree = self.as_tree();
        write_cfb(&tree, version.unwrap_or(self.major_version), Some(tree.clsid))
    }

    /// Check structural invariants.
    pub fn validate(&self, strict: bool) -> CfbValidation {
        let mut errors: Vec<String> = Vec::new();
        let mut warnings: Vec<String> = Vec::new();
        if self.major_version != 3 && self.major_version != 4 {
            errors.push(format!("unsupported version {}", self.major_version));
        }
        if self.mini_cutoff != MINI_STREAM_CUTOFF {
            warnings.push(format!("mini stream cutoff is {} instead of {}",
                                  self.mini_cutoff, MINI_STREAM_CUTOFF));
        }
        if self.major_version == 3 && self.num_dir_sectors != 0 && self.num_dir_sectors != 0xFFFFFFFF {
            warnings.push(format!("version 3 file records {} directory sectors", self.num_dir_sectors));
        }
        let root_child = self.entries[0].as_ref().map(|e| e.child).unwrap_or(NOSTREAM);
        let (mut tree_errors, mut tree_warnings) =
            validate_rb_tree(&self.entries, root_child, "root", strict);
        errors.append(&mut tree_errors);
        warnings.append(&mut tree_warnings);
        for (index, entry) in self.entries.iter().enumerate() {
            if let Some(entry) = entry {
                if entry.is_storage() && index != 0 {
                    let (mut e, mut w) = validate_rb_tree(
                        &self.entries, entry.child, &format!("storage {:?}", entry.name), strict);
                    errors.append(&mut e);
                    warnings.append(&mut w);
                }
            }
        }
        let reachable: HashSet<usize> = self.paths.values().copied().collect();
        for (index, entry) in self.entries.iter().enumerate() {
            if let Some(entry) = entry {
                if !reachable.contains(&index) {
                    errors.push(format!("directory entry {index} ({:?}) is not reachable from the root",
                                        entry.name));
                }
            }
        }
        for entry in self.entries.iter().flatten() {
            if entry.is_storage() && entry.child != NOSTREAM
                && ((entry.child as usize) >= self.entries.len()
                    || self.entries[entry.child as usize].is_none())
            {
                errors.push(format!("storage {:?} has an out-of-range child", entry.name));
            }
        }
        for (path, index) in &self.paths {
            if path.is_empty() {
                continue;
            }
            let Some(entry) = self.entries[*index].as_ref() else { continue };
            if !entry.is_stream() || entry.stream_size == 0 {
                continue;
            }
            let result = if (entry.stream_size as u32) < self.mini_cutoff {
                chain(entry.start_sector, &self.mini_fat, &format!("mini stream {path:?}"))
                    .map(|c| c.len() * self.mini_sector_size)
            } else {
                chain(entry.start_sector, &self.fat, &format!("stream {path:?}"))
                    .map(|c| c.len() * self.sector_size)
            };
            match result {
                Ok(capacity) => {
                    let size = entry.stream_size as usize;
                    if capacity < size {
                        errors.push(format!("stream {path:?} needs {size} bytes but its chain holds {capacity}"));
                    } else if capacity - size >= self.mini_cutoff as usize {
                        warnings.push(format!("stream {path:?} has a longer chain than its size requires"));
                    }
                }
                Err(exc) => errors.push(exc.0),
            }
        }
        CfbValidation { errors, warnings }
    }
}

/// Parse `data` as a compound file.
pub fn read_cfb(data: &[u8]) -> Result<CompoundFile, CfbError> {
    CompoundFile::parse(data.to_vec())
}

// ---------------------------------------------------------------------------
// Writer
// ---------------------------------------------------------------------------

fn serialise_dir_entry(entry: &DirEntry) -> Result<[u8; 128], CfbError> {
    let units: Vec<u16> = entry.name.encode_utf16().collect();
    let raw_len = (units.len() + 1) * 2;
    if raw_len > 64 {
        return cfberr(format!("directory entry name is too long: {:?}", entry.name));
    }
    let mut buffer = [0u8; 128];
    for (i, unit) in units.iter().enumerate() {
        buffer[i * 2..i * 2 + 2].copy_from_slice(&unit.to_le_bytes());
    }
    buffer[64..66].copy_from_slice(&(raw_len as u16).to_le_bytes());
    buffer[66] = entry.object_type;
    buffer[67] = entry.color;
    buffer[68..72].copy_from_slice(&entry.left.to_le_bytes());
    buffer[72..76].copy_from_slice(&entry.right.to_le_bytes());
    buffer[76..80].copy_from_slice(&entry.child.to_le_bytes());
    buffer[80..96].copy_from_slice(&entry.clsid);
    buffer[96..100].copy_from_slice(&entry.state_bits.to_le_bytes());
    buffer[100..108].copy_from_slice(&entry.creation_time.to_le_bytes());
    buffer[108..116].copy_from_slice(&entry.modified_time.to_le_bytes());
    buffer[116..120].copy_from_slice(&entry.start_sector.to_le_bytes());
    buffer[120..128].copy_from_slice(&entry.stream_size.to_le_bytes());
    Ok(buffer)
}

fn ceil_div(value: usize, divisor: usize) -> usize {
    if value == 0 {
        0
    } else {
        (value + divisor - 1) / divisor
    }
}

/// Serialise `tree` into compound file bytes.
///
/// `version` must be 3 (512-byte sectors) or 4 (4096-byte sectors).
/// `root_clsid` overrides the root storage CLSID; when omitted, the
/// storage's own CLSID is used.
pub fn write_cfb(tree: &Storage, version: u16, root_clsid: Option<[u8; 16]>) -> Result<Vec<u8>, CfbError> {
    if version != 3 && version != 4 {
        return cfberr(format!("unsupported compound file version {version}"));
    }
    let sector_size = if version == 3 { V3_SECTOR_SIZE } else { V4_SECTOR_SIZE };
    let per_fat = sector_size / 4;
    let entries_per_dir_sector = sector_size / 128;
    let mini_cutoff = MINI_STREAM_CUTOFF as usize;

    let (mut nodes, root_index) = normalise_tree(tree, root_clsid)?;
    nodes[root_index].object_type = OBJ_ROOT;

    // Assign directory indices in deterministic pre-order (sorted children).
    let mut entries: Vec<usize> = Vec::new();
    fn assign(index: usize, nodes: &mut Vec<BuildNode>, entries: &mut Vec<usize>, counter: &mut usize) {
        nodes[index].dir_index = *counter;
        *counter += 1;
        entries.push(index);
        let children = nodes[index].children.clone();
        for child in children {
            assign(child, nodes, entries, counter);
        }
    }
    let mut counter = 0usize;
    assign(root_index, &mut nodes, &mut entries, &mut counter);

    // Build the sibling red-black trees.
    let root_children = nodes[root_index].children.clone();
    let root_tree = build_sibling_tree(&mut nodes, &root_children);
    nodes[root_index].left = None;
    nodes[root_index].right = None;
    nodes[root_index].parent = None;
    nodes[root_index].color = COLOR_RED;
    let mut tree_roots: HashMap<usize, Option<usize>> = HashMap::new();
    tree_roots.insert(nodes[root_index].dir_index, root_tree);
    for &node_idx in &entries {
        if nodes[node_idx].is_storage && node_idx != root_index {
            let children = nodes[node_idx].children.clone();
            for &child in &children {
                nodes[child].left = None;
                nodes[child].right = None;
                nodes[child].parent = None;
            }
            let tree_root = build_sibling_tree(&mut nodes, &children);
            if let Some(tree_root_idx) = tree_root {
                nodes[tree_root_idx].color = COLOR_BLACK;
            }
            tree_roots.insert(nodes[node_idx].dir_index, tree_root);
        }
    }

    // Check stream sizes before layout.
    for &node_idx in &entries {
        if !nodes[node_idx].is_storage {
            let size = nodes[node_idx].data.len() as u64;
            nodes[node_idx].stream_size = size;
            if version == 3 && size > MAX_V3_STREAM_SIZE {
                return cfberr(format!("stream {:?} exceeds the version 3 size limit",
                                      nodes[node_idx].name));
            }
        }
    }

    // Lay out streams: regular sectors first, then the mini stream, mini FAT,
    // directory, FAT and DIFAT sectors.
    let mut next_sector: usize = 0;
    let mut regular_placements: Vec<(usize, Vec<u32>)> = Vec::new();
    let mut mini_buffer: Vec<u8> = Vec::new();
    let mut mini_fat: Vec<u32> = Vec::new();

    for &node_idx in &entries {
        if nodes[node_idx].is_storage {
            continue;
        }
        let size = nodes[node_idx].stream_size as usize;
        if size == 0 {
            nodes[node_idx].start_sector = ENDOFCHAIN;
            continue;
        }
        if size < mini_cutoff {
            let count = ceil_div(size, MINI_SECTOR_SIZE);
            let first_mini = mini_fat.len() as u32;
            for i in 0..count {
                mini_fat.push(if i + 1 < count { first_mini + i as u32 + 1 } else { ENDOFCHAIN });
            }
            mini_buffer.extend_from_slice(&nodes[node_idx].data);
            let target = first_mini as usize * MINI_SECTOR_SIZE + count * MINI_SECTOR_SIZE;
            if mini_buffer.len() < target {
                mini_buffer.resize(target, 0);
            }
            nodes[node_idx].start_sector = first_mini;
        } else {
            let count = ceil_div(size, sector_size);
            nodes[node_idx].start_sector = next_sector as u32;
            let sectors: Vec<u32> = (next_sector..next_sector + count).map(|s| s as u32).collect();
            next_sector += count;
            regular_placements.push((node_idx, sectors));
        }
    }

    let mini_total = mini_buffer.len();
    nodes[root_index].stream_size = mini_total as u64;
    let mini_stream_sectors: Vec<u32> = if mini_total > 0 {
        let count = ceil_div(mini_total, sector_size);
        nodes[root_index].start_sector = next_sector as u32;
        let sectors: Vec<u32> = (next_sector..next_sector + count).map(|s| s as u32).collect();
        next_sector += count;
        sectors
    } else {
        nodes[root_index].start_sector = ENDOFCHAIN;
        Vec::new()
    };

    let minifat_sector_count = ceil_div(mini_fat.len() * 4, sector_size);
    let (first_mfat, minifat_sectors): (u32, Vec<u32>) = if minifat_sector_count > 0 {
        let first = next_sector as u32;
        let sectors: Vec<u32> = (next_sector..next_sector + minifat_sector_count)
            .map(|s| s as u32).collect();
        next_sector += minifat_sector_count;
        (first, sectors)
    } else {
        (ENDOFCHAIN, Vec::new())
    };

    let dir_entry_count = entries.len();
    let dir_sector_count = ceil_div(dir_entry_count, entries_per_dir_sector);
    let first_dir = next_sector as u32;
    let dir_sectors: Vec<u32> = (next_sector..next_sector + dir_sector_count)
        .map(|s| s as u32).collect();
    next_sector += dir_sector_count;

    // Solve for the FAT and DIFAT sector counts.
    let mut fat_sector_count = 1usize;
    let mut difat_sector_count;
    loop {
        difat_sector_count = if fat_sector_count <= 109 {
            0
        } else {
            ceil_div(fat_sector_count - 109, per_fat - 1)
        };
        let total = next_sector + fat_sector_count + difat_sector_count;
        let needed = ceil_div(total, per_fat);
        if needed == fat_sector_count {
            break;
        }
        fat_sector_count = needed;
    }

    let mut fat_table = vec![FREESECT; fat_sector_count * per_fat];
    let mark_chain = |table: &mut Vec<u32>, sectors: &[u32]| {
        for (i, &sid) in sectors.iter().enumerate() {
            table[sid as usize] = if i + 1 < sectors.len() { sectors[i + 1] } else { ENDOFCHAIN };
        }
    };
    for (_node, sectors) in &regular_placements {
        mark_chain(&mut fat_table, sectors);
    }
    mark_chain(&mut fat_table, &mini_stream_sectors);
    mark_chain(&mut fat_table, &minifat_sectors);
    mark_chain(&mut fat_table, &dir_sectors);

    let first_fat = next_sector;
    let fat_ids: Vec<u32> = (first_fat..first_fat + fat_sector_count).map(|s| s as u32).collect();
    for &sid in &fat_ids {
        fat_table[sid as usize] = FATSECT;
    }
    let first_difat = if difat_sector_count > 0 {
        first_fat + fat_sector_count
    } else {
        ENDOFCHAIN as usize
    };
    let difat_ids: Vec<u32> = if difat_sector_count > 0 {
        ((first_fat + fat_sector_count)..(first_fat + fat_sector_count + difat_sector_count))
            .map(|s| s as u32).collect()
    } else {
        Vec::new()
    };
    for &sid in &difat_ids {
        fat_table[sid as usize] = DIFSECT;
    }

    let total_sectors = first_fat + fat_sector_count + difat_sector_count;
    if fat_table.len() < total_sectors {
        return cfberr("internal error: FAT is smaller than the file");
    }

    // Directory entries.
    let mut dir_bytes: Vec<u8> = Vec::new();
    for &node_idx in &entries {
        let node = &nodes[node_idx];
        let entry = if node_idx == root_index {
            let child = tree_roots.get(&node.dir_index).and_then(|t| *t)
                .map(|idx| nodes[idx].dir_index as u32).unwrap_or(NOSTREAM);
            DirEntry {
                name: node.name.clone(),
                object_type: OBJ_ROOT,
                color: COLOR_RED,
                left: NOSTREAM,
                right: NOSTREAM,
                child,
                clsid: node.clsid,
                state_bits: node.state_bits,
                creation_time: node.creation_time,
                modified_time: node.modified_time,
                start_sector: node.start_sector,
                stream_size: node.stream_size,
            }
        } else if node.is_storage {
            let child = tree_roots.get(&node.dir_index).and_then(|t| *t)
                .map(|idx| nodes[idx].dir_index as u32).unwrap_or(NOSTREAM);
            DirEntry {
                name: node.name.clone(),
                object_type: OBJ_STORAGE,
                color: node.color,
                left: node.left.map(|idx| nodes[idx].dir_index as u32).unwrap_or(NOSTREAM),
                right: node.right.map(|idx| nodes[idx].dir_index as u32).unwrap_or(NOSTREAM),
                child,
                clsid: node.clsid,
                state_bits: node.state_bits,
                creation_time: node.creation_time,
                modified_time: node.modified_time,
                start_sector: 0,
                stream_size: 0,
            }
        } else {
            DirEntry {
                name: node.name.clone(),
                object_type: OBJ_STREAM,
                color: node.color,
                left: node.left.map(|idx| nodes[idx].dir_index as u32).unwrap_or(NOSTREAM),
                right: node.right.map(|idx| nodes[idx].dir_index as u32).unwrap_or(NOSTREAM),
                child: NOSTREAM,
                clsid: [0u8; 16],
                state_bits: 0,
                creation_time: node.creation_time,
                modified_time: node.modified_time,
                start_sector: node.start_sector,
                stream_size: node.stream_size,
            }
        };
        dir_bytes.extend_from_slice(&serialise_dir_entry(&entry)?);
    }
    let padded_entries = dir_sector_count * entries_per_dir_sector;
    if dir_bytes.len() < padded_entries * 128 {
        dir_bytes.resize(padded_entries * 128, 0);
    }

    // Assemble the sector area.
    let mut sectors = vec![0u8; total_sectors * sector_size];
    fn put_sector(sectors: &mut [u8], sector_size: usize, sector_index: u32, payload: &[u8]) {
        let offset = sector_index as usize * sector_size;
        let end = offset + payload.len().min(sector_size);
        sectors[offset..end].copy_from_slice(&payload[..end - offset]);
    }
    for (node_idx, chain_ids) in &regular_placements {
        let data = &nodes[*node_idx].data;
        for (i, &sid) in chain_ids.iter().enumerate() {
            let start = i * sector_size;
            let end = (start + sector_size).min(data.len());
            let mut chunk = vec![0u8; sector_size];
            if start < data.len() {
                chunk[..end - start].copy_from_slice(&data[start..end]);
            }
            put_sector(&mut sectors, sector_size, sid, &chunk);
        }
    }
    for (i, &sid) in mini_stream_sectors.iter().enumerate() {
        let start = i * sector_size;
        let end = (start + sector_size).min(mini_buffer.len());
        let mut chunk = vec![0u8; sector_size];
        if start < mini_buffer.len() {
            chunk[..end - start].copy_from_slice(&mini_buffer[start..end]);
        }
        put_sector(&mut sectors, sector_size, sid, &chunk);
    }
    if !minifat_sectors.is_empty() {
        let mut mfat_bytes: Vec<u8> = Vec::with_capacity(mini_fat.len() * 4);
        for &value in &mini_fat {
            mfat_bytes.extend_from_slice(&value.to_le_bytes());
        }
        mfat_bytes.resize(minifat_sector_count * sector_size, 0xFF);
        for (i, &sid) in minifat_sectors.iter().enumerate() {
            let start = i * sector_size;
            put_sector(&mut sectors, sector_size, sid, &mfat_bytes[start..start + sector_size]);
        }
    }
    for (i, &sid) in dir_sectors.iter().enumerate() {
        let start = i * sector_size;
        put_sector(&mut sectors, sector_size, sid, &dir_bytes[start..start + sector_size]);
    }

    let mut fat_bytes: Vec<u8> = Vec::with_capacity(fat_table.len() * 4);
    for &value in &fat_table {
        fat_bytes.extend_from_slice(&value.to_le_bytes());
    }
    for (i, &sid) in fat_ids.iter().enumerate() {
        let start = i * sector_size;
        put_sector(&mut sectors, sector_size, sid, &fat_bytes[start..start + sector_size]);
    }

    // DIFAT sectors.
    if difat_sector_count > 0 {
        let entries_per_difat = per_fat - 1;
        let mut cursor = 109usize;
        for (i, &sid) in difat_ids.iter().enumerate() {
            let end = (cursor + entries_per_difat).min(fat_ids.len());
            let chunk = if cursor < fat_ids.len() { &fat_ids[cursor..end] } else { &[][..] };
            cursor += entries_per_difat;
            let mut values: Vec<u32> = chunk.to_vec();
            values.resize(entries_per_difat, FREESECT);
            let next_id = if i + 1 < difat_ids.len() { difat_ids[i + 1] } else { ENDOFCHAIN };
            values.push(next_id);
            let mut bytes: Vec<u8> = Vec::with_capacity(per_fat * 4);
            for value in values {
                bytes.extend_from_slice(&value.to_le_bytes());
            }
            put_sector(&mut sectors, sector_size, sid, &bytes);
        }
    }

    // Header.
    let mut header = vec![0u8; HEADER_SIZE];
    header[0..8].copy_from_slice(&CFB_SIGNATURE);
    header[0x18..0x1A].copy_from_slice(&0x003Eu16.to_le_bytes());
    header[0x1A..0x1C].copy_from_slice(&version.to_le_bytes());
    header[0x1C..0x1E].copy_from_slice(&0xFFFEu16.to_le_bytes());
    header[0x1E..0x20].copy_from_slice(&(if version == 3 { 9u16 } else { 12u16 }).to_le_bytes());
    header[0x20..0x22].copy_from_slice(&6u16.to_le_bytes());
    let dir_count_header = if version == 4 { dir_sector_count as u32 } else { 0 };
    header[0x28..0x2C].copy_from_slice(&dir_count_header.to_le_bytes());
    header[0x2C..0x30].copy_from_slice(&(fat_sector_count as u32).to_le_bytes());
    header[0x30..0x34].copy_from_slice(&first_dir.to_le_bytes());
    header[0x34..0x38].copy_from_slice(&0u32.to_le_bytes());
    header[0x38..0x3C].copy_from_slice(&(mini_cutoff as u32).to_le_bytes());
    header[0x3C..0x40].copy_from_slice(&first_mfat.to_le_bytes());
    header[0x40..0x44].copy_from_slice(&(minifat_sector_count as u32).to_le_bytes());
    header[0x44..0x48].copy_from_slice(&(first_difat as u32).to_le_bytes());
    header[0x48..0x4C].copy_from_slice(&(difat_sector_count as u32).to_le_bytes());
    for i in 0..109 {
        let value = fat_ids.get(i).copied().unwrap_or(FREESECT);
        header[0x4C + i * 4..0x4C + i * 4 + 4].copy_from_slice(&value.to_le_bytes());
    }

    let mut out: Vec<u8> = Vec::with_capacity(sector_size + total_sectors * sector_size);
    out.extend_from_slice(&header);
    if sector_size > HEADER_SIZE {
        out.resize(sector_size, 0);
    }
    out.extend_from_slice(&sectors);
    Ok(out)
}
