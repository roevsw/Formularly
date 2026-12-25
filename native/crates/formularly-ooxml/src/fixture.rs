//! Minimal vector metafiles that carry the equation payload.
//!
//! The document writer only stores the picture bytes it is given; rendering
//! maths into a metafile belongs to the picture crate.  These builders write
//! the smallest valid EMF and placeable WMF files that carry the Formularly
//! comment record (baseline in 1/16 pt plus the canonical JSON payload), so
//! tests and small tools can exercise the full package without a renderer.

use crate::object::round_half_up;

const EMF_SIGNATURE: u32 = 0x464D_4520; // " EMF"
const EMF_COMMENT: u32 = 70;
const EMF_EOF: u32 = 14;
const EMF_SETMAPMODE: u32 = 17;

fn push_u16(out: &mut Vec<u8>, value: u16) {
    out.extend_from_slice(&value.to_le_bytes());
}
fn push_u32(out: &mut Vec<u8>, value: u32) {
    out.extend_from_slice(&value.to_le_bytes());
}
fn push_i32(out: &mut Vec<u8>, value: i32) {
    out.extend_from_slice(&value.to_le_bytes());
}

fn padded4(len: usize) -> usize {
    (len + 3) & !3
}

/// Build a minimal EMF with a Formularly comment record.
///
/// The comment data layout is `FQEM`, baseline in 1/16 pt (u16), version
/// (u16) and the UTF-8 canonical payload.  The EMF geometry uses 0.01 mm
/// frame units (35.2778 per point) and device pixels at 96 dpi.
pub fn minimal_emf(canonical_payload: &str, width_pt: f64, height_pt: f64, depth_pt: f64) -> Vec<u8> {
    let payload = canonical_payload.as_bytes();
    let data_len = 8 + payload.len();
    let record_size = 12 + padded4(data_len);
    let total = 88 + 16 + record_size + 20;

    let mut out = Vec::with_capacity(total);
    // EMR_HEADER (88 bytes, no description)
    push_u32(&mut out, 1);
    push_u32(&mut out, 88);
    let wpx = (width_pt * 96.0 / 72.0).round().max(1.0) as i32;
    let hpx = (height_pt * 96.0 / 72.0).round().max(1.0) as i32;
    let wmm = (width_pt / 72.0 * 1000.0).round().max(1.0) as i32; // 0.01 mm
    let hmm = (height_pt / 72.0 * 1000.0).round().max(1.0) as i32;
    for v in [0, 0, wpx, hpx] {
        push_i32(&mut out, v);
    }
    for v in [0, 0, wmm, hmm] {
        push_i32(&mut out, v);
    }
    push_u32(&mut out, EMF_SIGNATURE);
    push_u32(&mut out, 0x0001_0000);
    push_u32(&mut out, total as u32);
    push_u32(&mut out, 4);
    push_u16(&mut out, 1); // nHandles (index 0 is reserved for the metafile)
    push_u16(&mut out, 0); // sReserved
    push_u32(&mut out, 0); // nDescription
    push_u32(&mut out, 0); // offDescription
    push_u32(&mut out, 0); // nPalEntries
    push_i32(&mut out, wpx);
    push_i32(&mut out, hpx);
    push_i32(&mut out, wmm / 10);
    push_i32(&mut out, hmm / 10);
    debug_assert_eq!(out.len(), 88);

    // EMR_SETMAPMODE: MM_ANISOTROPIC = 8
    push_u32(&mut out, EMF_SETMAPMODE);
    push_u32(&mut out, 16);
    push_u32(&mut out, 8);

    // EMR_COMMENT with the Formularly record
    push_u32(&mut out, EMF_COMMENT);
    push_u32(&mut out, record_size as u32);
    push_u32(&mut out, data_len as u32);
    out.extend_from_slice(b"FQEM");
    push_u16(&mut out, round_half_up(depth_pt * 16.0).clamp(0, u16::MAX as i64) as u16);
    push_u16(&mut out, 1);
    out.extend_from_slice(payload);
    out.resize(88 + 16 + record_size, 0);

    // EMR_EOF (20 bytes)
    push_u32(&mut out, EMF_EOF);
    push_u32(&mut out, 20);
    push_u32(&mut out, 0);
    push_u32(&mut out, 0);
    push_u32(&mut out, 20);
    debug_assert_eq!(out.len(), total);
    out
}

/// Build a minimal placeable WMF with a Formularly comment record.
pub fn minimal_wmf(canonical_payload: &str, width_pt: f64, height_pt: f64, depth_pt: f64) -> Vec<u8> {
    let payload = canonical_payload.as_bytes();
    // MFCOMMENT data: magic, baseline 1/16 pt, version, payload (even length).
    let mut data = Vec::with_capacity(8 + payload.len() + 1);
    data.extend_from_slice(b"FQWM");
    push_u16(&mut data, round_half_up(depth_pt * 16.0).clamp(0, u16::MAX as i64) as u16);
    push_u16(&mut data, 1);
    data.extend_from_slice(payload);
    if data.len() % 2 == 1 {
        data.push(0);
    }
    let comment_words = 3 + 2 + data.len() / 2; // size, function, escape, count, data
    let eof_words = 3usize;
    let total_words = 9 + comment_words + eof_words;

    let mut out = Vec::new();
    // Placeable header (22 bytes)
    let bbox_w = (width_pt * 20.0).round().max(1.0) as i16;
    let bbox_h = (height_pt * 20.0).round().max(1.0) as i16;
    let mut placeable = Vec::new();
    push_u32(&mut placeable, 0x9AC6_CDD7);
    push_u16(&mut placeable, 0);
    for v in [0i16, 0, bbox_w, bbox_h] {
        placeable.extend_from_slice(&v.to_le_bytes());
    }
    push_u16(&mut placeable, 1440); // twips per inch
    push_u32(&mut placeable, 0); // reserved
    let mut checksum: u16 = 0;
    for chunk in placeable.chunks_exact(2) {
        checksum ^= u16::from_le_bytes([chunk[0], chunk[1]]);
    }
    push_u16(&mut placeable, checksum);
    debug_assert_eq!(placeable.len(), 22);
    out.extend_from_slice(&placeable);

    // Standard WMF header (18 bytes)
    push_u16(&mut out, 1); // memory metafile
    push_u16(&mut out, 9); // header words
    push_u16(&mut out, 0x0300);
    push_u32(&mut out, total_words as u32);
    push_u16(&mut out, 0); // objects
    push_u32(&mut out, comment_words.max(eof_words) as u32);
    push_u16(&mut out, 0);

    // META_ESCAPE / MFCOMMENT comment record
    push_u32(&mut out, comment_words as u32);
    push_u16(&mut out, 0x0626);
    push_u16(&mut out, 15); // MFCOMMENT
    push_u16(&mut out, data.len() as u16);
    out.extend_from_slice(&data);

    // META_EOF
    push_u32(&mut out, 3);
    push_u16(&mut out, 0);
    debug_assert_eq!(out.len(), 22 + total_words * 2);
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn emf_carries_payload_and_baseline() {
        let payload = "{\"format\":\"formularly-equation\",\"id\":\"eq_0123456789AB\"}";
        let emf = minimal_emf(payload, 96.3, 34.6, 12.0);
        assert_eq!(&emf[0..4], &1u32.to_le_bytes());
        assert_eq!(u32::from_le_bytes([emf[40], emf[41], emf[42], emf[43]]), EMF_SIGNATURE);
        let text = String::from_utf8_lossy(&emf);
        assert!(text.contains(payload));
        let pos = emf.windows(4).position(|w| w == b"FQEM").unwrap();
        let baseline = u16::from_le_bytes([emf[pos + 4], emf[pos + 5]]);
        assert_eq!(baseline, 192);
    }

    #[test]
    fn wmf_has_placeable_header_and_payload() {
        let payload = "{\"format\":\"formularly-equation\",\"id\":\"eq_0123456789AB\"}";
        let wmf = minimal_wmf(payload, 96.3, 34.6, 12.0);
        assert_eq!(&wmf[0..4], &0x9AC6_CDD7u32.to_le_bytes());
        let text = String::from_utf8_lossy(&wmf);
        assert!(text.contains(payload));
        assert_eq!(wmf.len() % 2, 0);
    }
}
