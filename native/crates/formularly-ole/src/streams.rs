//! The OLE plumbing streams and the mapping between a stream snapshot and an
//! equation object.
//!
//! The codecs follow the layouts written by Word and PowerPoint:
//!
//! * `\x01CompObj` — 28-byte class header, ANSI display name, clipboard
//!   format and programmatic identifier, the Unicode marker and the optional
//!   UTF-16 strings;
//! * `\x01Ole` — 20 bytes: version `0x02000001`, flags, twelve reserved bytes;
//! * `\x03ObjInfo` — six bytes: persist flags, presentation clipboard format
//!   and the second persist word;
//! * `Formularly Equation` — UTF-8 canonical JSON payload;
//! * `Formularly Preview` — the cached picture bytes.

use crate::document::{sha256_hex, validate_payload, DocumentError, EquationDocument};
use crate::protocol::{
    decode_cp1252, encode_cp1252, CLIPBOARD_FORMAT, CLSID_BYTES, CLSID_STR, COMPOBJ_OS_VERSION,
    COMPOBJ_STREAM, COMPOBJ_UNICODE_MARKER, EQUATION_STREAM, OBJINFO_STREAM, ODT_CF_METAFILE,
    ODT_QUERIED_EMF, OLE_FLAGS_EMBEDDED, OLE_FLAG_LINKED, OLE_STREAM, OLE_VERSION, PREVIEW_STREAM,
    PREVIEW_WMF_STREAM, PROGID, USER_TYPE,
};
use serde_json::Value;
use std::collections::BTreeMap;
use std::fmt;

/// Problems found while decoding streams or building an object.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum StreamError {
    MissingEquationStream,
    InvalidJson(String),
    InvalidPayload(Vec<String>),
    BadCompObj(String),
    BadOle(String),
    BadObjInfo(String),
    PreviewMismatch { expected: String, actual: String },
}

impl fmt::Display for StreamError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            StreamError::MissingEquationStream => {
                write!(f, "compound file has no {EQUATION_STREAM:?} stream")
            }
            StreamError::InvalidJson(message) => write!(f, "equation stream is not valid JSON: {message}"),
            StreamError::InvalidPayload(problems) => {
                write!(f, "invalid equation payload: {}", problems.join("; "))
            }
            StreamError::BadCompObj(message) => write!(f, "CompObj stream: {message}"),
            StreamError::BadOle(message) => write!(f, "OLE stream: {message}"),
            StreamError::BadObjInfo(message) => write!(f, "ObjInfo stream: {message}"),
            StreamError::PreviewMismatch { expected, actual } => write!(
                f,
                "preview picture does not match render.preview_sha256 ({actual} != {expected})"
            ),
        }
    }
}

impl std::error::Error for StreamError {}

impl From<DocumentError> for StreamError {
    fn from(error: DocumentError) -> Self {
        match error {
            DocumentError::NotJson(message) => StreamError::InvalidJson(message),
            DocumentError::NotObject => {
                StreamError::InvalidPayload(vec!["payload must be a JSON object".to_string()])
            }
            DocumentError::Invalid(problems) => StreamError::InvalidPayload(problems),
            DocumentError::PreviewMismatch { expected, actual } => {
                StreamError::PreviewMismatch { expected, actual }
            }
        }
    }
}

/// Decoded `\x01CompObj` stream.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CompObj {
    pub version: u16,
    pub byte_order: u16,
    pub os_version: u32,
    pub clsid: [u8; 16],
    pub user_type: String,
    pub clipboard_format: String,
    pub progid: String,
}

impl CompObj {
    /// The default class header for `Formularly.Equation`.
    pub fn formularly() -> Self {
        Self {
            version: 1,
            byte_order: 0xFFFE,
            os_version: COMPOBJ_OS_VERSION,
            clsid: CLSID_BYTES,
            user_type: USER_TYPE.to_string(),
            clipboard_format: CLIPBOARD_FORMAT.to_string(),
            progid: PROGID.to_string(),
        }
    }

    /// True when the header names the Formularly equation class.
    pub fn is_formularly(&self) -> bool {
        self.progid == PROGID
            || self.progid.starts_with(&format!("{PROGID}."))
            || self.clsid == CLSID_BYTES
    }
}

fn pack_ansi(text: &str, out: &mut Vec<u8>) {
    if text.is_empty() {
        out.extend_from_slice(&0u32.to_le_bytes());
        return;
    }
    let mut raw = encode_cp1252(text);
    raw.push(0);
    out.extend_from_slice(&(raw.len() as u32).to_le_bytes());
    out.extend_from_slice(&raw);
}

#[cfg(test)]
fn pack_utf16(text: &str, out: &mut Vec<u8>) {
    if text.is_empty() {
        out.extend_from_slice(&0u32.to_le_bytes());
        return;
    }
    let mut raw = Vec::with_capacity(text.len() * 2 + 2);
    for unit in text.encode_utf16() {
        raw.extend_from_slice(&unit.to_le_bytes());
    }
    raw.extend_from_slice(&0u16.to_le_bytes());
    out.extend_from_slice(&(raw.len() as u32).to_le_bytes());
    out.extend_from_slice(&raw);
}

/// Encode a `\x01CompObj` stream.
pub fn encode_compobj(info: &CompObj) -> Vec<u8> {
    let mut out = Vec::new();
    out.extend_from_slice(&info.version.to_le_bytes());
    out.extend_from_slice(&info.byte_order.to_le_bytes());
    out.extend_from_slice(&info.os_version.to_le_bytes());
    out.extend_from_slice(&0xFFFF_FFFFu32.to_le_bytes());
    out.extend_from_slice(&info.clsid);
    pack_ansi(&info.user_type, &mut out);
    pack_ansi(&info.clipboard_format, &mut out);
    pack_ansi(&info.progid, &mut out);
    out.extend_from_slice(&COMPOBJ_UNICODE_MARKER.to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes()); // UnicodeUserType
    out.extend_from_slice(&0u32.to_le_bytes()); // UnicodeClipboardFormat
    out.extend_from_slice(&0u32.to_le_bytes()); // Reserved2
    out
}

fn read_ansi(data: &[u8], mut pos: usize) -> Result<(String, usize), StreamError> {
    if pos + 4 > data.len() {
        return Err(StreamError::BadCompObj("stream is truncated".to_string()));
    }
    let length = u32::from_le_bytes([data[pos], data[pos + 1], data[pos + 2], data[pos + 3]]) as usize;
    pos += 4;
    if length == 0 {
        return Ok((String::new(), pos));
    }
    if length == 0xFFFF_FFFE || length == 0xFFFF_FFFF {
        return Ok((String::new(), data.len()));
    }
    if pos + length > data.len() {
        return Err(StreamError::BadCompObj(
            "string runs past the end of the stream".to_string(),
        ));
    }
    let mut raw = &data[pos..pos + length];
    pos += length;
    if raw.last() == Some(&0) {
        raw = &raw[..raw.len() - 1];
    }
    Ok((decode_cp1252(raw), pos))
}

fn read_utf16(data: &[u8], mut pos: usize) -> Result<(String, usize), StreamError> {
    if pos + 4 > data.len() {
        return Err(StreamError::BadCompObj("stream is truncated".to_string()));
    }
    let length = u32::from_le_bytes([data[pos], data[pos + 1], data[pos + 2], data[pos + 3]]) as usize;
    pos += 4;
    if length == 0 {
        return Ok((String::new(), pos));
    }
    if pos + length > data.len() {
        return Err(StreamError::BadCompObj(
            "Unicode string runs past the end of the stream".to_string(),
        ));
    }
    let mut raw = &data[pos..pos + length];
    pos += length;
    if raw.ends_with(&[0, 0]) {
        raw = &raw[..raw.len() - 2];
    }
    if raw.len() % 2 != 0 {
        return Err(StreamError::BadCompObj(
            "Unicode string has an odd byte length".to_string(),
        ));
    }
    let units: Vec<u16> = raw
        .chunks_exact(2)
        .map(|pair| u16::from_le_bytes([pair[0], pair[1]]))
        .collect();
    String::from_utf16(&units)
        .map(|text| (text, pos))
        .map_err(|_| StreamError::BadCompObj("Unicode string is invalid".to_string()))
}

/// Decode a `\x01CompObj` stream.
pub fn decode_compobj(data: &[u8]) -> Result<CompObj, StreamError> {
    if data.len() < 28 {
        return Err(StreamError::BadCompObj(
            "stream is shorter than 28 bytes".to_string(),
        ));
    }
    let version = u16::from_le_bytes([data[0], data[1]]);
    let byte_order = u16::from_le_bytes([data[2], data[3]]);
    if version != 1 {
        return Err(StreamError::BadCompObj(format!(
            "unsupported CompObj version {version}"
        )));
    }
    if byte_order != 0xFFFE {
        return Err(StreamError::BadCompObj(format!(
            "unsupported CompObj byte order 0x{byte_order:04X}"
        )));
    }
    let os_version = u32::from_le_bytes([data[4], data[5], data[6], data[7]]);
    let mut clsid = [0u8; 16];
    clsid.copy_from_slice(&data[12..28]);
    let mut pos = 28;
    let (mut user_type, next) = read_ansi(data, pos)?;
    pos = next;
    let (mut clipboard_format, next) = read_ansi(data, pos)?;
    pos = next;
    let (progid, next) = read_ansi(data, pos)?;
    pos = next;
    if pos + 4 <= data.len() {
        let marker = u32::from_le_bytes([data[pos], data[pos + 1], data[pos + 2], data[pos + 3]]);
        pos += 4;
        if marker == COMPOBJ_UNICODE_MARKER {
            if let Ok((unicode_user, next)) = read_utf16(data, pos) {
                pos = next;
                if !unicode_user.is_empty() {
                    user_type = unicode_user;
                }
            }
            if let Ok((unicode_clip, _next)) = read_utf16(data, pos) {
                if !unicode_clip.is_empty() {
                    clipboard_format = unicode_clip;
                }
            }
        }
    }
    Ok(CompObj {
        version,
        byte_order,
        os_version,
        clsid,
        user_type,
        clipboard_format,
        progid,
    })
}

/// Decoded `\x01Ole` stream.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct OleInfo {
    pub version: u32,
    pub flags: u32,
}

impl OleInfo {
    pub fn linked(&self) -> bool {
        self.flags & OLE_FLAG_LINKED != 0
    }

    pub fn embedded(&self) -> bool {
        !self.linked()
    }
}

/// Encode the 20-byte `\x01Ole` stream.
pub fn encode_ole(embedded: bool) -> Vec<u8> {
    let flags = if embedded {
        OLE_FLAGS_EMBEDDED
    } else {
        OLE_FLAGS_EMBEDDED | OLE_FLAG_LINKED
    };
    encode_ole_flags(flags)
}

/// Encode the `\x01Ole` stream with an explicit flags word.
pub fn encode_ole_flags(flags: u32) -> Vec<u8> {
    let mut out = Vec::with_capacity(20);
    out.extend_from_slice(&OLE_VERSION.to_le_bytes());
    out.extend_from_slice(&flags.to_le_bytes());
    out.resize(20, 0);
    out
}

/// Decode a `\x01Ole` stream.
pub fn decode_ole(data: &[u8]) -> Result<OleInfo, StreamError> {
    if data.len() < 8 {
        return Err(StreamError::BadOle("stream is shorter than 8 bytes".to_string()));
    }
    let version = u32::from_le_bytes([data[0], data[1], data[2], data[3]]);
    let flags = u32::from_le_bytes([data[4], data[5], data[6], data[7]]);
    if version != OLE_VERSION {
        return Err(StreamError::BadOle(format!(
            "unsupported OLE stream version 0x{version:08X}"
        )));
    }
    Ok(OleInfo { version, flags })
}

/// Decoded `\x03ObjInfo` stream (Word's ODT structure).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ObjInfo {
    pub persist1: u16,
    pub cf: u16,
    pub persist2: u16,
}

impl Default for ObjInfo {
    fn default() -> Self {
        Self { persist1: 0, cf: ODT_CF_METAFILE, persist2: ODT_QUERIED_EMF }
    }
}

/// Encode the six-byte `\x03ObjInfo` stream.
pub fn encode_objinfo(info: &ObjInfo) -> Vec<u8> {
    let mut out = Vec::with_capacity(6);
    out.extend_from_slice(&info.persist1.to_le_bytes());
    out.extend_from_slice(&info.cf.to_le_bytes());
    out.extend_from_slice(&info.persist2.to_le_bytes());
    out
}

/// Decode a `\x03ObjInfo` stream.
pub fn decode_objinfo(data: &[u8]) -> Result<ObjInfo, StreamError> {
    if data.len() < 4 {
        return Err(StreamError::BadObjInfo(
            "stream is shorter than 4 bytes".to_string(),
        ));
    }
    let persist1 = u16::from_le_bytes([data[0], data[1]]);
    let cf = u16::from_le_bytes([data[2], data[3]]);
    let persist2 = if data.len() >= 6 {
        u16::from_le_bytes([data[4], data[5]])
    } else {
        0
    };
    Ok(ObjInfo { persist1, cf, persist2 })
}

/// A snapshot of the streams of one equation object.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct StreamSet {
    streams: BTreeMap<String, Vec<u8>>,
}

impl StreamSet {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn insert(&mut self, name: &str, data: Vec<u8>) {
        self.streams.insert(name.to_string(), data);
    }

    pub fn get(&self, name: &str) -> Option<&[u8]> {
        self.streams.get(name).map(|v| v.as_slice())
    }

    pub fn remove(&mut self, name: &str) -> Option<Vec<u8>> {
        self.streams.remove(name)
    }

    pub fn contains(&self, name: &str) -> bool {
        self.streams.contains_key(name)
    }

    pub fn names(&self) -> Vec<&str> {
        self.streams.keys().map(|s| s.as_str()).collect()
    }

    pub fn iter(&self) -> impl Iterator<Item = (&str, &[u8])> {
        self.streams.iter().map(|(k, v)| (k.as_str(), v.as_slice()))
    }

    pub fn len(&self) -> usize {
        self.streams.len()
    }

    pub fn is_empty(&self) -> bool {
        self.streams.is_empty()
    }
}

/// An equation object decoded from its streams.
#[derive(Debug, Clone, PartialEq)]
pub struct EquationObject {
    pub document: EquationDocument,
    pub compobj: Option<CompObj>,
    pub ole: Option<OleInfo>,
    pub objinfo: Option<ObjInfo>,
    pub extra: BTreeMap<String, Vec<u8>>,
}

impl EquationObject {
    pub fn progid(&self) -> &str {
        self.compobj.as_ref().map(|c| c.progid.as_str()).unwrap_or("")
    }

    pub fn clsid(&self) -> String {
        match self.compobj.as_ref() {
            Some(compobj) => crate::protocol::format_clsid(&compobj.clsid),
            None => CLSID_STR.to_string(),
        }
    }

    pub fn to_streams(&self) -> StreamSet {
        write_object_with_extras(&self.document, &self.extra)
    }
}

/// Build the stream set of an equation document.
pub fn write_object(document: &EquationDocument) -> StreamSet {
    write_object_with_extras(document, &BTreeMap::new())
}

/// Build the stream set of an equation document, preserving unknown streams.
pub fn write_object_with_extras(
    document: &EquationDocument,
    extras: &BTreeMap<String, Vec<u8>>,
) -> StreamSet {
    let mut set = StreamSet::new();
    set.insert(COMPOBJ_STREAM, encode_compobj(&CompObj::formularly()));
    set.insert(OLE_STREAM, encode_ole(true));
    set.insert(OBJINFO_STREAM, encode_objinfo(&ObjInfo::default()));
    set.insert(EQUATION_STREAM, document.canonical_bytes());
    if let Some(preview) = document.preview() {
        set.insert(PREVIEW_STREAM, preview.to_vec());
    }
    if let Some(wmf) = document.wmf_preview() {
        set.insert(PREVIEW_WMF_STREAM, wmf.to_vec());
    }
    for (name, data) in extras {
        if !set.contains(name) {
            set.insert(name, data.clone());
        }
    }
    set
}

/// Decode an equation object from its streams.
///
/// When `verify_preview` is true and both a preview stream and a recorded
/// `render.preview_sha256` exist, the picture must match the digest.
pub fn read_object(set: &StreamSet, verify_preview: bool) -> Result<EquationObject, StreamError> {
    let raw = set.get(EQUATION_STREAM).ok_or(StreamError::MissingEquationStream)?;
    let payload: Value = serde_json::from_slice(raw)
        .map_err(|err| StreamError::InvalidJson(err.to_string()))?;
    let problems = validate_payload(&payload);
    if !problems.is_empty() {
        return Err(StreamError::InvalidPayload(problems));
    }
    let compobj = match set.get(COMPOBJ_STREAM) {
        Some(data) => {
            let decoded = decode_compobj(data)?;
            if !decoded.progid.is_empty()
                && decoded.progid != PROGID
                && !decoded.progid.starts_with(&format!("{PROGID}."))
                && decoded.clsid != CLSID_BYTES
            {
                return Err(StreamError::BadCompObj(format!(
                    "unexpected ProgID {:?}",
                    decoded.progid
                )));
            }
            Some(decoded)
        }
        None => None,
    };
    let ole = match set.get(OLE_STREAM) {
        Some(data) => Some(decode_ole(data)?),
        None => None,
    };
    let objinfo = match set.get(OBJINFO_STREAM) {
        Some(data) => Some(decode_objinfo(data)?),
        None => None,
    };
    let preview = set.get(PREVIEW_STREAM).map(|data| data.to_vec());
    let preview_wmf = set.get(PREVIEW_WMF_STREAM).map(|data| data.to_vec());
    if verify_preview {
        if let (Some(bytes), Some(expected)) = (
            preview.as_ref(),
            payload
                .get("render")
                .and_then(|r| r.get("preview_sha256"))
                .and_then(Value::as_str),
        ) {
            let actual = sha256_hex(bytes);
            if actual != expected {
                return Err(StreamError::PreviewMismatch {
                    expected: expected.to_string(),
                    actual,
                });
            }
        }
    }
    let mut document = EquationDocument::from_parts(payload, preview, false)?;
    document.set_wmf_preview(preview_wmf);
    let mut extra = BTreeMap::new();
    for (name, data) in set.iter() {
        if !matches!(
            name,
            COMPOBJ_STREAM
                | OLE_STREAM
                | OBJINFO_STREAM
                | EQUATION_STREAM
                | PREVIEW_STREAM
                | PREVIEW_WMF_STREAM
        ) {
            extra.insert(name.to_string(), data.to_vec());
        }
    }
    Ok(EquationObject { document, compobj, ole, objinfo, extra })
}

/// True when the streams hold a Formularly equation object.
pub fn is_formularly_object(set: &StreamSet) -> bool {
    read_object(set, false).is_ok()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::protocol::{format_clsid, PreviewKind};
    use serde_json::json;

    fn hex(bytes: &[u8]) -> String {
        bytes.iter().map(|b| format!("{b:02x}")).collect()
    }

    fn sample_document() -> EquationDocument {
        let payload = json!({
            "format": "formularly-equation",
            "format_version": 1,
            "id": "eq_0123456789AB",
            "rev": 2,
            "kind": "display",
            "ast": {"version": 1, "type": "math", "children": []},
            "latex": "E = mc^2",
            "source": "editor",
        });
        let preview = b"\x89PNG\r\n\x1a\nsmall".to_vec();
        EquationDocument::from_parts(payload, Some(preview), false).unwrap()
    }

    #[test]
    fn compobj_matches_the_documented_layout() {
        let bytes = encode_compobj(&CompObj::formularly());
        assert_eq!(bytes.len(), 121);
        assert_eq!(
            hex(&bytes),
            concat!(
                "0100feff030a0000ffffffff929b20141b0a1e57af6184383679bb38",
                "14000000466f726d756c61726c79204571756174696f6e00",
                "19000000466f726d756c61726c79204571756174696f6e204461746100",
                "14000000466f726d756c61726c792e4571756174696f6e00",
                "f439b271000000000000000000000000"
            )
        );
        let decoded = decode_compobj(&bytes).unwrap();
        assert_eq!(decoded, CompObj::formularly());
        assert!(decoded.is_formularly());
        assert_eq!(format_clsid(&decoded.clsid), CLSID_STR);
    }

    #[test]
    fn compobj_custom_values_round_trip() {
        let info = CompObj {
            version: 1,
            byte_order: 0xFFFE,
            os_version: 0x1122_3344,
            clsid: CLSID_BYTES,
            user_type: "T".to_string(),
            clipboard_format: "C".to_string(),
            progid: "P".to_string(),
        };
        let bytes = encode_compobj(&info);
        assert_eq!(
            hex(&bytes),
            concat!(
                "0100feff44332211ffffffff929b20141b0a1e57af6184383679bb38",
                "020000005400020000004300020000005000f439b271000000000000000000000000"
            )
        );
        assert_eq!(decode_compobj(&bytes).unwrap(), info);
    }

    #[test]
    fn compobj_rejects_bad_headers_and_accepts_unicode_strings() {
        assert!(matches!(
            decode_compobj(&[0u8; 10]),
            Err(StreamError::BadCompObj(_))
        ));
        let mut bad_version = encode_compobj(&CompObj::formularly());
        bad_version[0] = 2;
        assert!(decode_compobj(&bad_version).is_err());
        let mut bad_order = encode_compobj(&CompObj::formularly());
        bad_order[2] = 0;
        assert!(decode_compobj(&bad_order).is_err());

        // Build a header whose Unicode strings override the ANSI ones.
        let mut bytes = Vec::new();
        bytes.extend_from_slice(&1u16.to_le_bytes());
        bytes.extend_from_slice(&0xFFFEu16.to_le_bytes());
        bytes.extend_from_slice(&COMPOBJ_OS_VERSION.to_le_bytes());
        bytes.extend_from_slice(&0xFFFF_FFFFu32.to_le_bytes());
        bytes.extend_from_slice(&CLSID_BYTES);
        pack_ansi("AnsiName", &mut bytes);
        pack_ansi("AnsiClip", &mut bytes);
        pack_ansi(PROGID, &mut bytes);
        bytes.extend_from_slice(&COMPOBJ_UNICODE_MARKER.to_le_bytes());
        pack_utf16("Unicode Name", &mut bytes);
        pack_utf16("Unicode Clip", &mut bytes);
        pack_utf16("", &mut bytes);
        let decoded = decode_compobj(&bytes).unwrap();
        assert_eq!(decoded.user_type, "Unicode Name");
        assert_eq!(decoded.clipboard_format, "Unicode Clip");
        assert_eq!(decoded.progid, PROGID);
        assert!(decoded.is_formularly());
    }

    #[test]
    fn ole_stream_matches_the_documented_layout() {
        let bytes = encode_ole(true);
        assert_eq!(bytes.len(), 20);
        assert_eq!(hex(&bytes), "0100000208000000000000000000000000000000");
        let decoded = decode_ole(&bytes).unwrap();
        assert_eq!(decoded.version, OLE_VERSION);
        assert_eq!(decoded.flags, OLE_FLAGS_EMBEDDED);
        assert!(decoded.embedded());
        assert!(!decoded.linked());

        let linked = decode_ole(&encode_ole(false)).unwrap();
        assert!(linked.linked());
        assert!(!linked.embedded());

        // PowerPoint writes flags 0 for an embedded object; readers test bit 0.
        let ppt = decode_ole(&encode_ole_flags(0)).unwrap();
        assert!(ppt.embedded());

        assert!(decode_ole(&[1, 2, 3]).is_err());
        let mut wrong = encode_ole(true);
        wrong[0] = 9;
        assert!(decode_ole(&wrong).is_err());
    }

    #[test]
    fn objinfo_stream_matches_the_documented_layout() {
        let bytes = encode_objinfo(&ObjInfo::default());
        assert_eq!(hex(&bytes), "000003000400");
        let decoded = decode_objinfo(&bytes).unwrap();
        assert_eq!(decoded, ObjInfo { persist1: 0, cf: 3, persist2: 4 });
        assert_eq!(decode_objinfo(&[0, 0, 4, 0]).unwrap().persist2, 0);
        assert!(decode_objinfo(&[0, 0]).is_err());
    }

    #[test]
    fn object_round_trips_through_streams() {
        let doc = sample_document();
        let set = write_object(&doc);
        let mut names = set.names();
        names.sort();
        assert_eq!(
            names,
            vec![
                "\u{1}CompObj",
                "\u{1}Ole",
                "\u{3}ObjInfo",
                "Formularly Equation",
                "Formularly Preview"
            ]
        );
        let object = read_object(&set, true).unwrap();
        assert_eq!(object.document.canonical_json(), doc.canonical_json());
        assert_eq!(object.document.preview(), doc.preview());
        assert_eq!(object.progid(), PROGID);
        assert_eq!(object.clsid(), CLSID_STR);
        assert!(object.ole.unwrap().embedded());
        assert_eq!(object.objinfo.unwrap().cf, ODT_CF_METAFILE);
        assert!(object.extra.is_empty());
        assert!(is_formularly_object(&set));
        // Writing the decoded object again is byte-identical.
        assert_eq!(object.to_streams(), set);
    }

    #[test]
    fn preview_digest_is_checked_when_requested() {
        let mut doc = sample_document();
        doc.set_preview(Some(b"\x89PNG\r\n\x1a\nfirst".to_vec()));
        let mut set = write_object(&doc);
        assert!(read_object(&set, true).is_ok());
        set.insert(PREVIEW_STREAM, b"\x89PNG\r\n\x1a\nsecond".to_vec());
        assert!(matches!(
            read_object(&set, true),
            Err(StreamError::PreviewMismatch { .. })
        ));
        assert!(read_object(&set, false).is_ok());
    }

    #[test]
    fn missing_or_foreign_streams_are_rejected() {
        let empty = StreamSet::new();
        assert_eq!(read_object(&empty, false), Err(StreamError::MissingEquationStream));
        let mut set = StreamSet::new();
        set.insert(EQUATION_STREAM, b"not json".to_vec());
        assert!(matches!(read_object(&set, false), Err(StreamError::InvalidJson(_))));
        set.insert(EQUATION_STREAM, b"{\"format\":\"other\"}".to_vec());
        assert!(matches!(
            read_object(&set, false),
            Err(StreamError::InvalidPayload(_))
        ));
        assert!(!is_formularly_object(&set));

        let mut foreign = StreamSet::new();
        foreign.insert(COMPOBJ_STREAM, encode_compobj(&CompObj::formularly()));
        assert!(!is_formularly_object(&foreign));

        // A CompObj naming another class is refused.
        let mut set = write_object(&sample_document());
        let mut other = CompObj::formularly();
        other.progid = "Equation.DSMT4".to_string();
        other.clsid = [0u8; 16];
        set.insert(COMPOBJ_STREAM, encode_compobj(&other));
        assert!(matches!(read_object(&set, false), Err(StreamError::BadCompObj(_))));
    }

    #[test]
    fn unknown_streams_are_preserved() {
        let doc = sample_document();
        let mut extras = BTreeMap::new();
        extras.insert("Custom Stream".to_string(), vec![1, 2, 3]);
        let set = write_object_with_extras(&doc, &extras);
        assert_eq!(set.get("Custom Stream"), Some([1u8, 2, 3].as_slice()));
        let object = read_object(&set, true).unwrap();
        assert_eq!(object.extra.get("Custom Stream"), Some(&vec![1, 2, 3]));
        assert_eq!(object.to_streams().get("Custom Stream"), Some([1u8, 2, 3].as_slice()));
        // Known streams are not overwritten by extras.
        let mut names = set.names();
        names.sort();
        assert_eq!(names.len(), 6);
    }

    #[test]
    fn no_preview_means_no_preview_stream() {
        let payload = json!({
            "format": "formularly-equation",
            "format_version": 1,
            "id": "eq_0123456789AB",
            "rev": 1,
            "kind": "inline",
            "ast": {},
        });
        let doc = EquationDocument::from_parts(payload, None, false).unwrap();
        let set = write_object(&doc);
        assert!(!set.contains(PREVIEW_STREAM));
        let object = read_object(&set, true).unwrap();
        assert_eq!(object.document.preview(), None);
        assert_eq!(object.document.preview_kind(), None);
        assert_eq!(object.document.kind(), "inline");
    }

    #[test]
    fn preview_kind_sniffing_survives_the_round_trip() {
        let mut doc = sample_document();
        doc.set_preview(Some(vec![0xD7, 0xCD, 0xC6, 0x9A, 0, 0, 0, 0]));
        let set = write_object(&doc);
        let object = read_object(&set, true).unwrap();
        assert_eq!(object.document.preview_kind(), Some(PreviewKind::Wmf));
        assert_eq!(object.document.render().unwrap()["preview"], "wmf");
    }

    #[test]
    fn windows_metafile_rendering_round_trips_in_its_own_stream() {
        let mut doc = sample_document();
        let wmf = vec![0xD7, 0xCD, 0xC6, 0x9A, 8, 9, 10, 11];
        doc.set_wmf_preview(Some(wmf.clone()));
        let set = write_object(&doc);
        assert!(set.contains(PREVIEW_WMF_STREAM));
        assert_eq!(set.get(PREVIEW_WMF_STREAM), Some(wmf.as_slice()));
        // The main preview digest stays tied to the main picture only.
        let object = read_object(&set, true).unwrap();
        assert_eq!(object.document.wmf_preview(), Some(wmf.as_slice()));
        assert_eq!(object.document.preview(), doc.preview());
        assert!(!object.extra.contains_key(PREVIEW_WMF_STREAM));
        let rebuilt = object.to_streams();
        assert_eq!(rebuilt.get(PREVIEW_WMF_STREAM), Some(wmf.as_slice()));
    }
}
