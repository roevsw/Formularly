//! Formularly comment record encoding and reassembly.

use formularly_picture::{
    assemble_comment_chunks, encode_comment_chunks, encode_comment_record, is_formularly_comment,
    parse_comment_chunk, COMMENT_CHUNK_SIZE, COMMENT_CONTINUATION_HEADER_LEN, COMMENT_HEADER_LEN,
    COMMENT_MAGIC, MAX_SINGLE_PAYLOAD,
};

#[test]
fn single_record_layout_is_signature_baseline_payload() {
    let rec = encode_comment_record(192, br#"{"id":"eq_1"}"#);
    assert_eq!(&rec[..10], COMMENT_MAGIC);
    assert_eq!(rec[10], 0);
    assert_eq!(u16::from_le_bytes([rec[11], rec[12]]), 192);
    assert_eq!(&rec[COMMENT_HEADER_LEN..], br#"{"id":"eq_1"}"#);
    assert_eq!(rec.len(), COMMENT_HEADER_LEN + 13);
    assert!(is_formularly_comment(&rec));
    let parsed = parse_comment_chunk(&rec).unwrap();
    assert_eq!(parsed.baseline_16ths, 192);
    assert_eq!(parsed.offset, 0);
    assert!(parsed.total_len.is_none());
    assert_eq!(parsed.data, br#"{"id":"eq_1"}"#);
    // A reader that knows only the signature and baseline can find the JSON.
    assert_eq!(rec[COMMENT_HEADER_LEN], b'{');
}

#[test]
fn empty_payload_still_records_the_baseline() {
    let chunks = encode_comment_chunks(77, b"");
    assert_eq!(chunks.len(), 1);
    assert_eq!(chunks[0].len(), COMMENT_HEADER_LEN);
    let parsed = parse_comment_chunk(&chunks[0]).unwrap();
    assert_eq!(parsed.baseline_16ths, 77);
    assert!(parsed.data.is_empty());
    let out = assemble_comment_chunks(chunks.iter().map(|c| c.as_slice())).unwrap().unwrap();
    assert_eq!(out.baseline_16ths, 77);
    assert!(out.payload.is_empty());
}

#[test]
fn payloads_up_to_the_record_limit_stay_in_one_chunk() {
    let payload = vec![b'x'; MAX_SINGLE_PAYLOAD];
    let chunks = encode_comment_chunks(200, &payload);
    assert_eq!(chunks.len(), 1);
    assert_eq!(chunks[0].len(), COMMENT_HEADER_LEN + MAX_SINGLE_PAYLOAD);
    assert!(chunks[0].len() <= u16::MAX as usize);
    let out = assemble_comment_chunks(chunks.iter().map(|c| c.as_slice())).unwrap().unwrap();
    assert_eq!(out.payload, payload);
}

#[test]
fn large_payload_uses_continuation_records_and_reassembles() {
    let payload: Vec<u8> = (0..140_000u32).map(|i| (i % 251) as u8).collect();
    let chunks = encode_comment_chunks(321, &payload);
    assert_eq!(chunks.len(), 3);
    assert_eq!(chunks[0].len(), COMMENT_HEADER_LEN + COMMENT_CHUNK_SIZE);
    assert_eq!(chunks[1].len(), COMMENT_CONTINUATION_HEADER_LEN + COMMENT_CHUNK_SIZE);
    assert_eq!(chunks[2].len(), COMMENT_CONTINUATION_HEADER_LEN + (140_000 - 2 * COMMENT_CHUNK_SIZE));
    assert_eq!(&chunks[0][..10], COMMENT_MAGIC);
    assert_eq!(&chunks[1][..11], b"Formularly+");
    assert!(chunks.iter().all(|c| c.len() <= u16::MAX as usize));
    // The first chunk still starts with the signature, NUL and baseline word.
    assert_eq!(chunks[0][10], 0);
    assert_eq!(u16::from_le_bytes([chunks[0][11], chunks[0][12]]), 321);
    let c1 = parse_comment_chunk(&chunks[1]).unwrap();
    assert_eq!(c1.offset as usize, COMMENT_CHUNK_SIZE);
    assert_eq!(c1.total_len, Some(140_000));
    assert_eq!(c1.baseline_16ths, 321);
    let out = assemble_comment_chunks(chunks.iter().map(|c| c.as_slice())).unwrap().unwrap();
    assert_eq!(out.baseline_16ths, 321);
    assert_eq!(out.payload, payload);
}

#[test]
fn chunks_may_arrive_out_of_order_and_mixed_with_foreign_comments() {
    let payload: Vec<u8> = (0..140_000u32).map(|i| (i % 97) as u8).collect();
    let chunks = encode_comment_chunks(15, &payload);
    let foreign = b"\x4d\x61\x74\x68\x54\x79\x70\x65\x00\xc0\x00".to_vec();
    let refs: Vec<&[u8]> = vec![
        chunks[2].as_slice(),
        foreign.as_slice(),
        chunks[0].as_slice(),
        chunks[1].as_slice(),
    ];
    let out = assemble_comment_chunks(refs).unwrap().unwrap();
    assert_eq!(out.payload, payload);
    assert_eq!(out.baseline_16ths, 15);
}

#[test]
fn no_formularly_comment_returns_none() {
    let foreign = b"\x4d\x61\x74\x68\x54\x79\x70\x65\x00\xc0\x00".to_vec();
    let out = assemble_comment_chunks([foreign.as_slice()]).unwrap();
    assert!(out.is_none());
    assert!(assemble_comment_chunks(std::iter::empty::<&[u8]>()).unwrap().is_none());
    assert!(!is_formularly_comment(b"Formular"));
}

#[test]
fn malformed_records_are_rejected() {
    let rec = encode_comment_record(1, b"hello");
    let mut bad = rec.clone();
    bad[0] = b'X';
    assert!(parse_comment_chunk(&bad).is_err());
    assert!(parse_comment_chunk(&rec[..10]).is_err());
    let mut bad = rec.clone();
    bad[10] = b'?';
    assert!(parse_comment_chunk(&bad).is_err());
    // Continuation record whose chunk runs past the declared total length.
    let mut cont = Vec::new();
    cont.extend_from_slice(b"Formularly+");
    cont.extend_from_slice(&1u16.to_le_bytes());
    cont.extend_from_slice(&0u32.to_le_bytes());
    cont.extend_from_slice(&2u32.to_le_bytes());
    cont.extend_from_slice(b"hello");
    assert!(parse_comment_chunk(&cont).is_err());
    // A continuation chunk without the first chunk leaves a gap at offset 0.
    let payload = vec![7u8; MAX_SINGLE_PAYLOAD + 2000];
    let chunks = encode_comment_chunks(1, &payload);
    assert_eq!(chunks.len(), 2);
    let err = assemble_comment_chunks([chunks[1].as_slice()]);
    assert!(err.is_err());
    // Two independent single-record comments for one picture are ambiguous.
    let a = encode_comment_record(1, b"{}");
    let b = encode_comment_record(1, b"{\"b\":1}");
    assert!(assemble_comment_chunks([a.as_slice(), b.as_slice()]).is_err());
}

#[test]
fn chunks_with_disagreeing_baselines_or_gaps_are_rejected() {
    let payload = vec![9u8; MAX_SINGLE_PAYLOAD + COMMENT_CHUNK_SIZE];
    let chunks = encode_comment_chunks(10, &payload);
    assert_eq!(chunks.len(), 3);
    // Baseline disagreement between first and continuation records.
    let other = encode_comment_chunks(11, &payload);
    let mixed = [chunks[0].as_slice(), other[1].as_slice(), chunks[2].as_slice()];
    assert!(assemble_comment_chunks(mixed).is_err());
    // Missing middle chunk creates an offset gap.
    let gapped = [chunks[0].as_slice(), chunks[2].as_slice()];
    assert!(assemble_comment_chunks(gapped).is_err());
}
