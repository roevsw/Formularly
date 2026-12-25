//! The Formularly metadata comment stored inside WMF and EMF pictures.
//!
//! A comment record carries the equation baseline (distance from the baseline
//! to the bottom edge, in 1/16 pt) and the UTF-8 JSON payload that describes
//! the equation.  The single-record layout is:
//!
//! | offset | size | field |
//! |--------|------|-------|
//! | 0      | 10   | ASCII signature `Formularly` |
//! | 10     | 1    | NUL terminator (`0`) |
//! | 11     | 2    | baseline in 1/16 pt (little-endian `u16`) |
//! | 13     | ...  | canonical JSON payload |
//!
//! This keeps the signature, the baseline word and the start of the JSON
//! payload at fixed offsets, so a reader can recover the baseline and parse
//! the payload without knowing about the chunking below.
//!
//! WMF `META_ESCAPE` comment lengths are 16-bit, so a payload longer than
//! [`MAX_SINGLE_PAYLOAD`] is split across several comment records.  The first
//! record keeps the layout above; continuation records use a `Formularly+`
//! signature followed by the baseline, the chunk offset (`u32`), the total
//! payload length (`u32`) and the chunk bytes.

use crate::error::PictureError;

pub const COMMENT_MAGIC: &[u8; 10] = b"Formularly";
/// Signature of a continuation chunk (used only for very large payloads).
pub const COMMENT_CONTINUATION_MAGIC: &[u8; 11] = b"Formularly+";
/// Layout revision of this comment record (documentation only; not stored).
pub const COMMENT_VERSION: u16 = 1;
/// Bytes before the payload in a first/single record: signature + NUL + baseline.
pub const COMMENT_HEADER_LEN: usize = 13;
/// Bytes before the chunk bytes in a continuation record.
pub const COMMENT_CONTINUATION_HEADER_LEN: usize = 21;
/// Largest payload stored in one record (fits the 16-bit WMF comment length).
pub const MAX_SINGLE_PAYLOAD: usize = u16::MAX as usize - COMMENT_HEADER_LEN;
/// Chunk size used when a payload must be split.
pub const COMMENT_CHUNK_SIZE: usize = 65_000;

/// A complete Formularly metadata record reconstructed from one or more chunks.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct FormularlyComment {
    /// Distance from the maths baseline to the bottom edge, in 1/16 pt.
    pub baseline_16ths: u16,
    /// UTF-8 JSON payload exactly as stored.
    pub payload: Vec<u8>,
}

/// One parsed comment chunk.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct CommentChunk {
    pub baseline_16ths: u16,
    /// Offset of this chunk within the payload.
    pub offset: u32,
    /// Total payload length; `None` for a single-record comment.
    pub total_len: Option<u32>,
    pub data: Vec<u8>,
}

/// Encode a single comment record (used by EMF, which has 32-bit comment
/// lengths, and by small WMF payloads).
pub fn encode_comment_record(baseline_16ths: u16, payload: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(COMMENT_HEADER_LEN + payload.len());
    out.extend_from_slice(COMMENT_MAGIC);
    out.push(0);
    out.extend_from_slice(&baseline_16ths.to_le_bytes());
    out.extend_from_slice(payload);
    out
}

/// Encode a payload into one or more comment chunks.  Payloads that fit in a
/// single WMF comment record produce exactly one record.
pub fn encode_comment_chunks(baseline_16ths: u16, payload: &[u8]) -> Vec<Vec<u8>> {
    if payload.len() <= MAX_SINGLE_PAYLOAD {
        return vec![encode_comment_record(baseline_16ths, payload)];
    }
    let total = payload.len();
    let mut chunks = Vec::new();
    let mut offset = 0usize;
    let first_end = COMMENT_CHUNK_SIZE.min(total);
    chunks.push(encode_comment_record(baseline_16ths, &payload[..first_end]));
    offset = first_end;
    while offset < total {
        let end = (offset + COMMENT_CHUNK_SIZE).min(total);
        let mut chunk = Vec::with_capacity(COMMENT_CONTINUATION_HEADER_LEN + (end - offset));
        chunk.extend_from_slice(COMMENT_CONTINUATION_MAGIC);
        chunk.extend_from_slice(&baseline_16ths.to_le_bytes());
        chunk.extend_from_slice(&(offset as u32).to_le_bytes());
        chunk.extend_from_slice(&(total as u32).to_le_bytes());
        chunk.extend_from_slice(&payload[offset..end]);
        chunks.push(chunk);
        offset = end;
    }
    chunks
}

/// True when `data` starts with a Formularly comment signature.
pub fn is_formularly_comment(data: &[u8]) -> bool {
    data.len() >= COMMENT_HEADER_LEN
        && (&data[..COMMENT_MAGIC.len()] == COMMENT_MAGIC)
        && (data[COMMENT_MAGIC.len()] == 0 || data[COMMENT_MAGIC.len()] == b'+')
}

/// Parse one comment chunk (single, first or continuation).
pub fn parse_comment_chunk(data: &[u8]) -> Result<CommentChunk, PictureError> {
    if data.len() >= COMMENT_CONTINUATION_HEADER_LEN && &data[..COMMENT_CONTINUATION_MAGIC.len()] == COMMENT_CONTINUATION_MAGIC {
        let baseline_16ths = u16::from_le_bytes([data[11], data[12]]);
        let offset = u32::from_le_bytes([data[13], data[14], data[15], data[16]]);
        let total_len = u32::from_le_bytes([data[17], data[18], data[19], data[20]]);
        let body = &data[COMMENT_CONTINUATION_HEADER_LEN..];
        let end = (offset as usize)
            .checked_add(body.len())
            .ok_or_else(|| PictureError::BadComment("chunk offset overflow".into()))?;
        if end > total_len as usize {
            return Err(PictureError::BadComment(format!(
                "chunk [{offset}, {end}) exceeds total payload length {total_len}"
            )));
        }
        return Ok(CommentChunk {
            baseline_16ths,
            offset,
            total_len: Some(total_len),
            data: body.to_vec(),
        });
    }
    if data.len() < COMMENT_HEADER_LEN {
        return Err(PictureError::BadComment(format!(
            "comment record is {} bytes, expected at least {COMMENT_HEADER_LEN}",
            data.len()
        )));
    }
    if &data[..COMMENT_MAGIC.len()] != COMMENT_MAGIC {
        return Err(PictureError::BadComment("comment signature is not Formularly".into()));
    }
    if data[10] != 0 {
        return Err(PictureError::BadComment(format!(
            "unexpected comment signature terminator {:#04x}",
            data[10]
        )));
    }
    let baseline_16ths = u16::from_le_bytes([data[11], data[12]]);
    Ok(CommentChunk {
        baseline_16ths,
        offset: 0,
        total_len: None,
        data: data[COMMENT_HEADER_LEN..].to_vec(),
    })
}

/// Reassemble the Formularly comment from the raw comment record payloads of a
/// picture.  Returns `Ok(None)` when none of the records is a Formularly
/// comment.
pub fn assemble_comment_chunks<'a, I>(chunks: I) -> Result<Option<FormularlyComment>, PictureError>
where
    I: IntoIterator<Item = &'a [u8]>,
{
    let mut parsed: Vec<CommentChunk> = Vec::new();
    for raw in chunks {
        if is_formularly_comment(raw) {
            parsed.push(parse_comment_chunk(raw)?);
        }
    }
    if parsed.is_empty() {
        return Ok(None);
    }
    let baseline = parsed[0].baseline_16ths;
    let has_continuation = parsed.iter().any(|c| c.total_len.is_some());
    if !has_continuation {
        if parsed.len() > 1 {
            return Err(PictureError::BadComment(
                "several single-record comments for one picture".into(),
            ));
        }
        let chunk = &parsed[0];
        return Ok(Some(FormularlyComment {
            baseline_16ths: chunk.baseline_16ths,
            payload: chunk.data.clone(),
        }));
    }
    parsed.sort_by_key(|c| c.offset);
    let total = parsed
        .iter()
        .find_map(|c| c.total_len)
        .ok_or_else(|| PictureError::BadComment("missing chunk total length".into()))? as usize;
    let mut payload = vec![0u8; total];
    let mut cursor = 0usize;
    for chunk in &parsed {
        if chunk.baseline_16ths != baseline {
            return Err(PictureError::BadComment("chunks disagree on the baseline".into()));
        }
        if let Some(t) = chunk.total_len {
            if t as usize != total {
                return Err(PictureError::BadComment("chunks disagree on the payload length".into()));
            }
        }
        let start = chunk.offset as usize;
        if start != cursor {
            return Err(PictureError::BadComment(format!(
                "chunk offset {start} does not continue at {cursor}"
            )));
        }
        let end = start + chunk.data.len();
        payload[start..end].copy_from_slice(&chunk.data);
        cursor = end;
    }
    if cursor != total {
        return Err(PictureError::BadComment(format!(
            "comment payload is incomplete: {cursor} of {total} bytes"
        )));
    }
    Ok(Some(FormularlyComment { baseline_16ths: baseline, payload }))
}
