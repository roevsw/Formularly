#![allow(dead_code)]

use serde_json::{json, Value};

pub fn tiny_png(width: usize, height: usize, rgb: (u8, u8, u8)) -> Vec<u8> {
    // A small valid-looking PNG carrier: the signature is what the preview
    // sniffer inspects; the rest is deterministic filler whose length is
    // stable for the given dimensions.
    let mut out = vec![0x89, b'P', b'N', b'G', 0x0D, 0x0A, 0x1A, 0x0A];
    out.extend_from_slice(&(width as u32).to_be_bytes());
    out.extend_from_slice(&(height as u32).to_be_bytes());
    out.extend_from_slice(&[rgb.0, rgb.1, rgb.2, 0xFF]);
    for i in 0..64usize {
        out.push(((i * 13 + width + height) & 0xFF) as u8);
    }
    out
}

pub fn tiny_png_default() -> Vec<u8> {
    tiny_png(8, 4, (20, 60, 120))
}

pub fn sample_record(eq_id: &str, rev: i64, kind: &str) -> Value {
    json!({
        "id": eq_id,
        "kind": kind,
        "rev": rev,
        "ast": {
            "version": 1,
            "type": "math",
            "style": if kind == "inline" { "inline" } else { "display" },
            "children": [
                {"type": "char", "value": "x", "role": "variable"},
                {"type": "char", "value": "=", "role": "relation"},
                {
                    "type": "template", "template": "frac",
                    "slots": [
                        [{"type": "char", "value": "−b", "role": "operator"}],
                        [{"type": "char", "value": "2a", "role": "variable"}]
                    ]
                }
            ]
        },
        "latex": "x = \\frac{-b}{2a}",
        "style": {"size_pt": 12},
        "numbering": null,
        "source": "editor",
        "semantic_hash": "a".repeat(64),
        "format_hash": "b".repeat(64),
        "created": "2026-01-01T00:00:00Z",
        "updated": "2026-01-02T00:00:00Z",
        "anchor": {"paragraph": 0},
        "assets": {},
        "extra": {}
    })
}

pub fn sample_record_default() -> Value {
    sample_record("eq_01J9Z8K3M4N5P6Q7R8S9T0V1W2", 3, "inline")
}

/// Small version 3 compound file with one mini stream and one big stream.
///
/// Layout: root entry, stream "Beta" (5000 bytes, regular sectors) and
/// stream "Alpha" (5 bytes, mini stream).  The directory tree is
/// Beta (black) -> right Alpha (red), which is ordered by name length.
pub fn handcrafted_cfb() -> Vec<u8> {
    let sector = 512usize;
    let alpha = b"Hello".to_vec();
    let beta: Vec<u8> = (0..5000).map(|i| ((i * 7 + 3) & 0xFF) as u8).collect();

    fn dirent(name: &str, obj_type: u8, color: u8, left: u32, right: u32, child: u32,
              start: u32, size: u64, clsid: [u8; 16]) -> Vec<u8> {
        let mut units = Vec::new();
        for unit in name.encode_utf16() {
            units.extend_from_slice(&unit.to_le_bytes());
        }
        units.extend_from_slice(&[0, 0]);
        let mut buf = vec![0u8; 128];
        buf[..units.len()].copy_from_slice(&units);
        buf[64..66].copy_from_slice(&(units.len() as u16).to_le_bytes());
        buf[66] = obj_type;
        buf[67] = color;
        buf[68..72].copy_from_slice(&left.to_le_bytes());
        buf[72..76].copy_from_slice(&right.to_le_bytes());
        buf[76..80].copy_from_slice(&child.to_le_bytes());
        buf[80..96].copy_from_slice(&clsid);
        buf[116..120].copy_from_slice(&start.to_le_bytes());
        buf[120..128].copy_from_slice(&size.to_le_bytes());
        buf
    }

    const NOSTREAM: u32 = 0xFFFFFFFF;
    const ENDOFCHAIN: u32 = 0xFFFFFFFE;
    const FREESECT: u32 = 0xFFFFFFFF;
    const FATSECT: u32 = 0xFFFFFFFD;

    let mut root_clsid = [0u8; 16];
    root_clsid.copy_from_slice(&[0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88,
                                 0x99, 0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF, 0x00]);
    let root = dirent("Root Entry", 5, 0, NOSTREAM, NOSTREAM, 2, 2, 64, root_clsid);
    let alpha_entry = dirent("Alpha", 2, 0, NOSTREAM, NOSTREAM, NOSTREAM, 0, alpha.len() as u64,
                             [0u8; 16]);
    let beta_entry = dirent("Beta", 2, 1, NOSTREAM, 1, NOSTREAM, 4, beta.len() as u64,
                            [0u8; 16]);
    let mut directory = Vec::new();
    directory.extend_from_slice(&root);
    directory.extend_from_slice(&alpha_entry);
    directory.extend_from_slice(&beta_entry);
    directory.resize(sector, 0);

    let beta_sectors = (beta.len() + sector - 1) / sector;
    let mut fat: Vec<u32> = vec![FATSECT, ENDOFCHAIN, ENDOFCHAIN, ENDOFCHAIN];
    for i in 0..(beta_sectors - 1) {
        fat.push(4 + i as u32 + 1);
    }
    fat.push(ENDOFCHAIN);
    fat.resize(sector / 4, FREESECT);
    let mut minifat: Vec<u32> = vec![ENDOFCHAIN];
    minifat.resize(sector / 4, FREESECT);

    let mut mini_stream = alpha.clone();
    mini_stream.resize(64, 0);
    mini_stream.resize(sector, 0);
    let mut beta_data = beta.clone();
    beta_data.resize(beta_sectors * sector, 0);

    let mut header = vec![0u8; 512];
    header[0..8].copy_from_slice(&[0xD0, 0xCF, 0x11, 0xE0, 0xA1, 0xB1, 0x1A, 0xE1]);
    header[0x18..0x1A].copy_from_slice(&0x003Eu16.to_le_bytes());
    header[0x1A..0x1C].copy_from_slice(&3u16.to_le_bytes());
    header[0x1C..0x1E].copy_from_slice(&0xFFFEu16.to_le_bytes());
    header[0x1E..0x20].copy_from_slice(&9u16.to_le_bytes());
    header[0x20..0x22].copy_from_slice(&6u16.to_le_bytes());
    for (offset, value) in [
        (0x28usize, 0u32), (0x2C, 1), (0x30, 1), (0x34, 0), (0x38, 4096),
        (0x3C, 3), (0x40, 1), (0x44, 0xFFFFFFFE), (0x48, 0),
    ] {
        header[offset..offset + 4].copy_from_slice(&value.to_le_bytes());
    }
    for i in 0..109 {
        let value = if i == 0 { 0u32 } else { FREESECT };
        header[0x4C + i * 4..0x4C + i * 4 + 4].copy_from_slice(&value.to_le_bytes());
    }
    let mut out = header;
    for value in &fat {
        out.extend_from_slice(&value.to_le_bytes());
    }
    out.extend_from_slice(&directory);
    out.extend_from_slice(&mini_stream);
    for value in &minifat {
        out.extend_from_slice(&value.to_le_bytes());
    }
    out.extend_from_slice(&beta_data);
    out
}

pub fn stream_bytes(size: usize, seed: usize) -> Vec<u8> {
    (0..size).map(|i| ((i * 31 + seed * 17) & 0xFF) as u8).collect()
}
