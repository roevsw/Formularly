//! Constants and pure helpers shared by every platform.
//!
//! Everything here is free of operating-system calls so the behaviour of the
//! OLE server (command line, verb table, clipboard formats, geometry units,
//! class identity) can be exercised on any host.

/// Programmatic identifier registered for the equation class.
pub const PROGID: &str = "Formularly.Equation";
/// Versioned programmatic identifier.
pub const VERSIONED_PROGID: &str = "Formularly.Equation.1";
/// Class identifier of the equation object (root storage CLSID).
pub const CLSID_STR: &str = "{14209B92-0A1B-571E-AF61-84383679BB38}";
/// The same CLSID in the 16-byte little-endian layout used by compound files.
pub const CLSID_BYTES: [u8; 16] = [
    0x92, 0x9B, 0x20, 0x14, 0x1B, 0x0A, 0x1E, 0x57, 0xAF, 0x61, 0x84, 0x38, 0x36, 0x79, 0xBB,
    0x38,
];
/// The same CLSID as the 128-bit value used to build a Windows `GUID`.
pub const CLSID_U128: u128 = 0x1420_9B92_0A1B_571E_AF61_8438_3679_BB38;
/// Human readable type shown in OLE dialogs and stored in CompObj.
pub const USER_TYPE: &str = "Formularly Equation";
/// Clipboard format name stored in the CompObj stream.
pub const CLIPBOARD_FORMAT: &str = "Formularly Equation Data";
/// Clipboard format alias carrying the same JSON payload.
pub const CLIPBOARD_FORMAT_ALIAS: &str = "Formularly Equation";
/// Clipboard format carrying the raw preview picture.
pub const PREVIEW_CLIPBOARD_FORMAT: &str = "Formularly Equation Preview";
/// Clipboard format carrying the LaTeX text.
pub const LATEX_CLIPBOARD_FORMAT: &str = "LaTeX";
/// Clipboard format carrying PNG bytes.
pub const PNG_CLIPBOARD_FORMAT: &str = "PNG";
/// Clipboard format carrying SVG text.
pub const SVG_CLIPBOARD_FORMAT: &str = "image/svg+xml";

/// Payload format stamp.
pub const FORMAT: &str = formularly_core::PAYLOAD_FORMAT;
/// Payload format version.
pub const FORMAT_VERSION: u32 = formularly_core::PAYLOAD_VERSION as u32;
/// Hand-off file format stamp.
pub const SESSION_FORMAT: &str = "formularly-ole-session";
/// Hand-off file format version.
pub const SESSION_VERSION: u32 = 1;

/// Stream holding Formularly's canonical JSON document.
pub const EQUATION_STREAM: &str = "Formularly Equation";
/// Stream holding the cached preview picture.
pub const PREVIEW_STREAM: &str = "Formularly Preview";
/// Stream holding the Windows metafile rendering of the cached preview, when
/// one has been produced next to the main picture. Containers that cache the
/// classic `CF_METAFILEPICT` presentation read this picture; the main preview
/// stream stays the authoritative picture covered by `render.preview_sha256`.
pub const PREVIEW_WMF_STREAM: &str = "Formularly Preview WMF";
/// OLE class header stream.
pub const COMPOBJ_STREAM: &str = "\u{1}CompObj";
/// OLE object stream (embedded flag).
pub const OLE_STREAM: &str = "\u{1}Ole";
/// Word's ODT structure stream.
pub const OBJINFO_STREAM: &str = "\u{3}ObjInfo";

/// Version stamp written into the `\x01Ole` stream by Office.
pub const OLE_VERSION: u32 = 0x0200_0001;
/// Flags word of an embedded object as written by Word.
pub const OLE_FLAGS_EMBEDDED: u32 = 0x0000_0008;
/// Bit 0 of the OLE flags marks a linked object.
pub const OLE_FLAG_LINKED: u32 = 0x0000_0001;
/// CompObj OS version for Windows writers.
pub const COMPOBJ_OS_VERSION: u32 = 0x0000_0A03;
/// Marker introducing the optional Unicode strings in CompObj.
pub const COMPOBJ_UNICODE_MARKER: u32 = 0x71B2_39F4;
/// ObjInfo/ODT presentation format: metafile (WMF/EMF).
pub const ODT_CF_METAFILE: u16 = 0x0003;
/// ObjInfo/ODT presentation format: bitmap.
pub const ODT_CF_BITMAP: u16 = 0x0004;
/// ObjInfo/ODT persist2: the application queried EMF support.
pub const ODT_QUERIED_EMF: u16 = 0x0004;

// Standard clipboard format numbers (Win32).
pub const CF_TEXT: u16 = 1;
pub const CF_BITMAP: u16 = 2;
pub const CF_METAFILEPICT: u16 = 3;
pub const CF_UNICODETEXT: u16 = 13;
pub const CF_ENHMETAFILE: u16 = 14;

// TYMED flags.
pub const TYMED_HGLOBAL: u32 = 1;
pub const TYMED_MFPICT: u32 = 32;
pub const TYMED_ENHMF: u32 = 64;

// DVASPECT values.
pub const DVASPECT_CONTENT: u32 = 1;
pub const DVASPECT_THUMBNAIL: u32 = 2;

/// Verb identifiers and their container-menu attributes.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Verb {
    pub id: i32,
    pub name: &'static str,
    pub flags: u32,
    pub attribs: u32,
}

/// `OLEVERBATTRIB_ONCONTAINERMENU`.
pub const OLEVERBATTRIB_ONCONTAINERMENU: u32 = 2;

/// The two verbs the class exposes: Open (primary, what a double-click runs)
/// and Edit.
pub const VERBS: [Verb; 2] = [
    Verb { id: 0, name: "&Open", flags: 0, attribs: OLEVERBATTRIB_ONCONTAINERMENU },
    Verb { id: 1, name: "&Edit", flags: 0, attribs: OLEVERBATTRIB_ONCONTAINERMENU },
];

// OLEIVERB values.
pub const OLEIVERB_PRIMARY: i32 = 0;
pub const OLEIVERB_SHOW: i32 = -1;
pub const OLEIVERB_OPEN: i32 = -2;
pub const OLEIVERB_HIDE: i32 = -3;
pub const OLEIVERB_UIACTIVATE: i32 = -4;
pub const OLEIVERB_INPLACEACTIVATE: i32 = -5;

/// What the server does for a verb.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum VerbAction {
    OpenEditor,
    Hide,
    Unsupported,
}

/// Classify a verb identifier.
pub fn verb_action(verb: i32) -> VerbAction {
    match verb {
        OLEIVERB_PRIMARY | OLEIVERB_SHOW | OLEIVERB_OPEN | 1 => VerbAction::OpenEditor,
        OLEIVERB_HIDE => VerbAction::Hide,
        _ => VerbAction::Unsupported,
    }
}

/// Look up a verb by identifier.
pub fn verb_for_id(id: i32) -> Option<Verb> {
    VERBS.iter().copied().find(|v| v.id == id)
}

/// How a process was started from the command line.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Invocation {
    /// COM local-server activation (`-Embedding`, `/Embedding`, `--ole-server`).
    Embedding { clsid: Option<String> },
    /// COM automation activation (`-Automation`, `/Automation`).
    Automation { clsid: Option<String> },
    /// Write the class registration and exit. `machine` selects the
    /// all-users `HKEY_LOCAL_MACHINE` registration instead of the per-user
    /// `HKEY_CURRENT_USER` one.
    RegisterServer { machine: bool },
    /// Remove the class registration and exit. `machine` selects the
    /// all-users `HKEY_LOCAL_MACHINE` registration instead of the per-user
    /// `HKEY_CURRENT_USER` one.
    UnregisterServer { machine: bool },
    /// Print the product version and exit.
    PrintVersion,
    /// Not an OLE server invocation.
    None,
}

fn switch_name(token: &str) -> Option<String> {
    let trimmed = token.trim();
    let rest = trimmed
        .strip_prefix("--")
        .or_else(|| trimmed.strip_prefix('-'))
        .or_else(|| trimmed.strip_prefix('/'))?;
    let lower = rest.trim().to_ascii_lowercase();
    if lower.is_empty() {
        None
    } else {
        Some(lower)
    }
}

/// Parse a CLSID string (`{XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX}` with optional
/// braces and dashes) into its 16-byte little-endian form.
pub fn parse_clsid(text: &str) -> Option<[u8; 16]> {
    let cleaned: String = text
        .trim()
        .trim_start_matches('{')
        .trim_end_matches('}')
        .chars()
        .filter(|c| *c != '-')
        .collect();
    if cleaned.len() != 32 || !cleaned.chars().all(|c| c.is_ascii_hexdigit()) {
        return None;
    }
    let raw = hex_bytes(&cleaned)?;
    let data1 = u32::from_be_bytes([raw[0], raw[1], raw[2], raw[3]]);
    let data2 = u16::from_be_bytes([raw[4], raw[5]]);
    let data3 = u16::from_be_bytes([raw[6], raw[7]]);
    let mut out = [0u8; 16];
    out[0..4].copy_from_slice(&data1.to_le_bytes());
    out[4..6].copy_from_slice(&data2.to_le_bytes());
    out[6..8].copy_from_slice(&data3.to_le_bytes());
    out[8..16].copy_from_slice(&raw[8..16]);
    Some(out)
}

fn hex_bytes(text: &str) -> Option<Vec<u8>> {
    let bytes = text.as_bytes();
    if bytes.len() % 2 != 0 {
        return None;
    }
    let mut out = Vec::with_capacity(bytes.len() / 2);
    for pair in bytes.chunks(2) {
        let hi = (pair[0] as char).to_digit(16)?;
        let lo = (pair[1] as char).to_digit(16)?;
        out.push(((hi << 4) | lo) as u8);
    }
    Some(out)
}

/// Format a 16-byte little-endian GUID as `{XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX}`.
pub fn format_clsid(raw: &[u8; 16]) -> String {
    let data1 = u32::from_le_bytes([raw[0], raw[1], raw[2], raw[3]]);
    let data2 = u16::from_le_bytes([raw[4], raw[5]]);
    let data3 = u16::from_le_bytes([raw[6], raw[7]]);
    let tail: String = raw[8..16].iter().map(|b| format!("{b:02X}")).collect();
    format!(
        "{{{data1:08X}-{data2:04X}-{data3:04X}-{}-{}}}",
        &tail[0..4],
        &tail[4..16]
    )
}

/// True when `text` names the Formularly equation class.
pub fn is_our_clsid(text: &str) -> bool {
    parse_clsid(text).map(|raw| raw == CLSID_BYTES).unwrap_or(false)
}

/// Classify the command line arguments (without the program name).
///
/// COM starts local servers with `-Embedding` or `/Embedding`; older
/// registrations use `--ole-server`; a multi-class server may receive the
/// CLSID as an additional argument.
pub fn classify_command_line<S: AsRef<str>>(args: &[S]) -> Invocation {
    let mut invocation = Invocation::None;
    let mut clsid: Option<String> = None;
    let mut machine = false;
    for arg in args {
        let text = arg.as_ref();
        if let Some(name) = switch_name(text) {
            match name.as_str() {
                "embedding" | "embed" | "ole-server" | "oleserver" | "ole_server" => {
                    if matches!(invocation, Invocation::None) {
                        invocation = Invocation::Embedding { clsid: None };
                    }
                }
                "automation" | "automate" => {
                    if matches!(invocation, Invocation::None | Invocation::Embedding { .. }) {
                        invocation = Invocation::Automation { clsid: None };
                    }
                }
                "regserver" | "register" | "registerserver" | "register-server" => {
                    invocation = Invocation::RegisterServer { machine: false };
                }
                "unregserver" | "unregister" | "unregisterserver" | "unregister-server" => {
                    invocation = Invocation::UnregisterServer { machine: false };
                }
                "machine" | "all-users" | "allusers" | "system" => {
                    machine = true;
                }
                "version" | "print-version" => {
                    if matches!(invocation, Invocation::None) {
                        invocation = Invocation::PrintVersion;
                    }
                }
                _ => {
                    // Unknown switch: ignore, a shell may append its own flags.
                }
            }
        } else if parse_clsid(text).is_some() && clsid.is_none() {
            clsid = parse_clsid(text).map(|raw| format_clsid(&raw));
        }
    }
    match invocation {
        Invocation::Embedding { .. } => Invocation::Embedding { clsid },
        Invocation::Automation { .. } => Invocation::Automation { clsid },
        Invocation::RegisterServer { .. } => Invocation::RegisterServer { machine },
        Invocation::UnregisterServer { .. } => Invocation::UnregisterServer { machine },
        other => {
            if matches!(other, Invocation::None) {
                if let Some(found) = clsid {
                    return Invocation::Embedding { clsid: Some(found) };
                }
            }
            other
        }
    }
}

/// The user's choice for how an equation opens.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum OpenMode {
    /// A Formularly panel beside the document.
    Panel,
    /// A separate Formularly window.
    Window,
}

impl OpenMode {
    pub fn as_str(self) -> &'static str {
        match self {
            OpenMode::Panel => "panel",
            OpenMode::Window => "window",
        }
    }

    pub fn parse(text: &str) -> Option<OpenMode> {
        match text.trim().to_ascii_lowercase().as_str() {
            "panel" | "browser" | "beside" => Some(OpenMode::Panel),
            "window" | "app" | "separate" => Some(OpenMode::Window),
            _ => None,
        }
    }
}

/// Default opening mode when the user has not chosen one.
///
/// On Windows desktop an equation opened from Word or PowerPoint uses its own
/// separate window; elsewhere the editor opens in the panel beside the
/// document by default.
pub fn default_open_mode() -> OpenMode {
    if cfg!(windows) {
        OpenMode::Window
    } else {
        OpenMode::Panel
    }
}

/// Read the open mode from the settings file text (`openMode` or `open_mode`).
/// Unknown values fall back to the platform default.
pub fn open_mode_from_settings_json(text: &str) -> OpenMode {
    let Ok(value) = serde_json::from_str::<serde_json::Value>(text) else {
        return default_open_mode();
    };
    let raw = value
        .get("openMode")
        .or_else(|| value.get("open_mode"))
        .and_then(|v| v.as_str());
    raw.and_then(OpenMode::parse).unwrap_or_else(default_open_mode)
}

// ---------------------------------------------------------------------------
// Geometry units
// ---------------------------------------------------------------------------

/// HIMETRIC units (0.01 mm) per inch; OLE extents are reported in these.
pub const HIMETRIC_PER_INCH: f64 = 2540.0;
/// Twips (1/20 pt) per inch.
pub const TWIPS_PER_INCH: f64 = 1440.0;
/// English Metric Units per inch.
pub const EMU_PER_INCH: f64 = 914_400.0;
/// Points per inch.
pub const POINTS_PER_INCH: f64 = 72.0;

/// Convert points (1/72 inch) to HIMETRIC units (0.01 mm).
pub fn pt_to_himetric(pt: f64) -> i32 {
    (pt * HIMETRIC_PER_INCH / POINTS_PER_INCH).round() as i32
}

/// Convert HIMETRIC units back to points.
pub fn himetric_to_pt(himetric: i32) -> f64 {
    himetric as f64 * POINTS_PER_INCH / HIMETRIC_PER_INCH
}

/// Convert points to twips (1/20 pt).
pub fn pt_to_twips(pt: f64) -> i32 {
    (pt * 20.0).round() as i32
}

/// Convert twips to points.
pub fn twips_to_pt(twips: i32) -> f64 {
    twips as f64 / 20.0
}

/// Convert points to half-points (`w:position` units).
pub fn pt_to_halfpoints(pt: f64) -> i32 {
    (pt * 2.0).round() as i32
}

/// Convert half-points to points.
pub fn halfpoints_to_pt(halfpoints: i32) -> f64 {
    halfpoints as f64 / 2.0
}

/// Convert points to sixteenths (the WMF comment baseline unit).
pub fn pt_to_sixteenths(pt: f64) -> i32 {
    (pt * 16.0).round() as i32
}

/// Convert sixteenths of a point to points.
pub fn sixteenths_to_pt(sixteenths: i32) -> f64 {
    sixteenths as f64 / 16.0
}

/// Convert points to English Metric Units (12700 per point).
pub fn pt_to_emu(pt: f64) -> i64 {
    (pt * EMU_PER_INCH / POINTS_PER_INCH).round() as i64
}

/// Convert EMU to points.
pub fn emu_to_pt(emu: i64) -> f64 {
    emu as f64 * POINTS_PER_INCH / EMU_PER_INCH
}

/// Convert points to 1/32 point units (WMF placeable bounds at 96 dpi).
pub fn pt_to_metafile_units(pt: f64) -> i32 {
    (pt * 32.0).round() as i32
}

// ---------------------------------------------------------------------------
// Clipboard formats
// ---------------------------------------------------------------------------

/// Preview picture kinds recognised from their leading bytes.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PreviewKind {
    Png,
    Jpeg,
    Gif,
    Bmp,
    Wmf,
    Emf,
    Svg,
    Unknown,
}

impl PreviewKind {
    /// Identify a preview picture from its leading bytes.
    pub fn sniff(data: &[u8]) -> PreviewKind {
        if data.is_empty() {
            return PreviewKind::Unknown;
        }
        if data.starts_with(b"\x89PNG\r\n\x1a\n") {
            return PreviewKind::Png;
        }
        if data.starts_with(&[0xFF, 0xD8, 0xFF]) {
            return PreviewKind::Jpeg;
        }
        if data.starts_with(b"GIF87a") || data.starts_with(b"GIF89a") {
            return PreviewKind::Gif;
        }
        if data.starts_with(b"BM") {
            return PreviewKind::Bmp;
        }
        if data.starts_with(&[0xD7, 0xCD, 0xC6, 0x9A]) {
            return PreviewKind::Wmf;
        }
        if data.len() >= 44
            && data[0..4] == [0x01, 0x00, 0x00, 0x00]
            && &data[40..44] == b" EMF"
        {
            return PreviewKind::Emf;
        }
        if data.len() >= 18 {
            let record_type = u16::from_le_bytes([data[0], data[1]]);
            let header_words = u16::from_le_bytes([data[2], data[3]]);
            if (record_type == 1 || record_type == 2) && header_words == 9 {
                return PreviewKind::Wmf;
            }
        }
        let head_len = data.len().min(512);
        let head = &data[..head_len];
        let first = head.iter().position(|b| !b.is_ascii_whitespace());
        if let Some(start) = first {
            let tail = &head[start..];
            if tail.starts_with(b"<svg") {
                return PreviewKind::Svg;
            }
            if tail.starts_with(b"<?xml") {
                let window_end = data.len().min(2048);
                if data[..window_end].windows(4).any(|w| w == b"<svg") {
                    return PreviewKind::Svg;
                }
            }
        }
        PreviewKind::Unknown
    }

    pub fn as_str(self) -> &'static str {
        match self {
            PreviewKind::Png => "png",
            PreviewKind::Jpeg => "jpeg",
            PreviewKind::Gif => "gif",
            PreviewKind::Bmp => "bmp",
            PreviewKind::Wmf => "wmf",
            PreviewKind::Emf => "emf",
            PreviewKind::Svg => "svg",
            PreviewKind::Unknown => "",
        }
    }

    pub fn mime_type(self) -> &'static str {
        match self {
            PreviewKind::Png => "image/png",
            PreviewKind::Jpeg => "image/jpeg",
            PreviewKind::Gif => "image/gif",
            PreviewKind::Bmp => "image/bmp",
            PreviewKind::Wmf => "image/x-wmf",
            PreviewKind::Emf => "image/x-emf",
            PreviewKind::Svg => "image/svg+xml",
            PreviewKind::Unknown => "application/octet-stream",
        }
    }

    pub fn is_metafile(self) -> bool {
        matches!(self, PreviewKind::Wmf | PreviewKind::Emf)
    }

    /// Parse a kind name (`png`, `svg`, `wmf`, `emf`, ...).
    pub fn from_name(name: &str) -> Option<PreviewKind> {
        match name.trim().to_ascii_lowercase().as_str() {
            "png" => Some(PreviewKind::Png),
            "jpeg" | "jpg" => Some(PreviewKind::Jpeg),
            "gif" => Some(PreviewKind::Gif),
            "bmp" | "bitmap" => Some(PreviewKind::Bmp),
            "wmf" | "metafile" => Some(PreviewKind::Wmf),
            "emf" | "enhmetafile" => Some(PreviewKind::Emf),
            "svg" => Some(PreviewKind::Svg),
            _ => None,
        }
    }
}

/// Numeric clipboard format identifiers registered for this process.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ClipboardFormats {
    pub equation: u16,
    pub equation_data: u16,
    pub preview: u16,
    pub latex: u16,
    pub png: u16,
    pub svg: u16,
}

impl ClipboardFormats {
    /// Placeholders used where the system registration is not available
    /// (pure tests, non-Windows hosts). The real server registers the names
    /// with `RegisterClipboardFormatW` and uses the returned identifiers.
    pub const fn sample() -> Self {
        Self {
            equation: 0xC000,
            equation_data: 0xC001,
            preview: 0xC002,
            latex: 0xC003,
            png: 0xC004,
            svg: 0xC005,
        }
    }
}

/// One entry of the object's data-object format table.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct FormatSpec {
    pub flavor: Flavor,
    pub cf: u16,
    pub tymed: u32,
    pub aspect: u32,
    pub lindex: i32,
}

/// Semantic data flavours offered to the container.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Flavor {
    /// `CF_METAFILEPICT` (WMF handle wrapped in a `METAFILEPICT`).
    MetafilePict,
    /// `CF_ENHMETAFILE` (EMF handle).
    EnhMetafile,
    /// Canonical JSON payload (`Formularly Equation Data`).
    EquationJson,
    /// Alias clipboard format (`Formularly Equation`).
    EquationJsonAlias,
    /// Raw preview picture bytes.
    PreviewPicture,
    /// LaTeX source (`LaTeX`, UTF-8 bytes).
    Latex,
    /// `CF_UNICODETEXT` (UTF-16LE, NUL terminated).
    UnicodeText,
    /// `CF_TEXT` (ANSI, NUL terminated).
    AnsiText,
    /// PNG picture bytes (`PNG`).
    Png,
    /// SVG text (`image/svg+xml`).
    Svg,
}

/// Formats offered for a document with the given preview picture.
///
/// The metafile formats depend on the picture kind: a WMF preview is published
/// as `CF_METAFILEPICT`, an EMF preview as `CF_ENHMETAFILE`, and raster or SVG
/// previews through their own registered clipboard formats. Every object also
/// exposes the lossless JSON payload and the LaTeX text.
pub fn format_table(preview: Option<PreviewKind>, ids: &ClipboardFormats) -> Vec<FormatSpec> {
    let mut out = vec![
        FormatSpec {
            flavor: Flavor::EquationJson,
            cf: ids.equation_data,
            tymed: TYMED_HGLOBAL,
            aspect: DVASPECT_CONTENT,
            lindex: -1,
        },
        FormatSpec {
            flavor: Flavor::EquationJsonAlias,
            cf: ids.equation,
            tymed: TYMED_HGLOBAL,
            aspect: DVASPECT_CONTENT,
            lindex: -1,
        },
        FormatSpec {
            flavor: Flavor::Latex,
            cf: ids.latex,
            tymed: TYMED_HGLOBAL,
            aspect: DVASPECT_CONTENT,
            lindex: -1,
        },
        FormatSpec {
            flavor: Flavor::UnicodeText,
            cf: CF_UNICODETEXT,
            tymed: TYMED_HGLOBAL,
            aspect: DVASPECT_CONTENT,
            lindex: -1,
        },
        FormatSpec {
            flavor: Flavor::AnsiText,
            cf: CF_TEXT,
            tymed: TYMED_HGLOBAL,
            aspect: DVASPECT_CONTENT,
            lindex: -1,
        },
    ];
    if let Some(kind) = preview {
        match kind {
            PreviewKind::Wmf => out.push(FormatSpec {
                flavor: Flavor::MetafilePict,
                cf: CF_METAFILEPICT,
                tymed: TYMED_MFPICT,
                aspect: DVASPECT_CONTENT,
                lindex: -1,
            }),
            PreviewKind::Emf => out.push(FormatSpec {
                flavor: Flavor::EnhMetafile,
                cf: CF_ENHMETAFILE,
                tymed: TYMED_ENHMF,
                aspect: DVASPECT_CONTENT,
                lindex: -1,
            }),
            PreviewKind::Png => out.push(FormatSpec {
                flavor: Flavor::Png,
                cf: ids.png,
                tymed: TYMED_HGLOBAL,
                aspect: DVASPECT_CONTENT,
                lindex: -1,
            }),
            PreviewKind::Svg => out.push(FormatSpec {
                flavor: Flavor::Svg,
                cf: ids.svg,
                tymed: TYMED_HGLOBAL,
                aspect: DVASPECT_CONTENT,
                lindex: -1,
            }),
            _ => {}
        }
        out.push(FormatSpec {
            flavor: Flavor::PreviewPicture,
            cf: ids.preview,
            tymed: TYMED_HGLOBAL,
            aspect: DVASPECT_CONTENT,
            lindex: -1,
        });
    }
    out
}

/// Formats offered for a document, including the classic `CF_METAFILEPICT`
/// presentation when a Windows metafile is available.
///
/// The classic picture goes first so a container that takes the first format it
/// recognises gets the vector picture.
pub fn format_table_with_wmf(
    preview: Option<PreviewKind>,
    wmf_available: bool,
    ids: &ClipboardFormats,
) -> Vec<FormatSpec> {
    let mut out = format_table(preview, ids);
    if preview.is_some() && wmf_available && !out.iter().any(|spec| spec.flavor == Flavor::MetafilePict) {
        out.insert(
            0,
            FormatSpec {
                flavor: Flavor::MetafilePict,
                cf: CF_METAFILEPICT,
                tymed: TYMED_MFPICT,
                aspect: DVASPECT_CONTENT,
                lindex: -1,
            },
        );
    }
    out
}

/// Every format the object can ever be asked to notify about, whether or not
/// the current picture can be rendered in it right now.
///
/// Data advisory connections are validated against this table so a container
/// can register for `CF_METAFILEPICT` or `CF_ENHMETAFILE` before an edit has
/// produced the matching picture.
pub fn potential_format_table(ids: &ClipboardFormats) -> Vec<FormatSpec> {
    let mut out = format_table(Some(PreviewKind::Emf), ids);
    if !out.iter().any(|spec| spec.flavor == Flavor::MetafilePict) {
        out.insert(
            0,
            FormatSpec {
                flavor: Flavor::MetafilePict,
                cf: CF_METAFILEPICT,
                tymed: TYMED_MFPICT,
                aspect: DVASPECT_CONTENT,
                lindex: -1,
            },
        );
    }
    if !out.iter().any(|spec| spec.flavor == Flavor::Png) {
        out.push(FormatSpec {
            flavor: Flavor::Png,
            cf: ids.png,
            tymed: TYMED_HGLOBAL,
            aspect: DVASPECT_CONTENT,
            lindex: -1,
        });
    }
    if !out.iter().any(|spec| spec.flavor == Flavor::Svg) {
        out.push(FormatSpec {
            flavor: Flavor::Svg,
            cf: ids.svg,
            tymed: TYMED_HGLOBAL,
            aspect: DVASPECT_CONTENT,
            lindex: -1,
        });
    }
    out
}

/// Why a `FORMATETC` request is not offered.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FormatQueryError {
    Format,
    Aspect,
    Index,
    Tymed,
}

/// Match a `FORMATETC` request against the format table.
pub fn check_format(
    specs: &[FormatSpec],
    cf: u16,
    aspect: u32,
    lindex: i32,
    tymed: u32,
) -> Result<FormatSpec, FormatQueryError> {
    let spec = specs
        .iter()
        .copied()
        .find(|s| s.cf == cf)
        .ok_or(FormatQueryError::Format)?;
    if aspect != spec.aspect {
        return Err(FormatQueryError::Aspect);
    }
    if lindex != spec.lindex {
        return Err(FormatQueryError::Index);
    }
    if tymed & spec.tymed == 0 {
        return Err(FormatQueryError::Tymed);
    }
    Ok(spec)
}

/// Look up the format entry for one flavour.
pub fn format_for_flavor(specs: &[FormatSpec], flavor: Flavor) -> Option<FormatSpec> {
    specs.iter().copied().find(|s| s.flavor == flavor)
}

/// Encode text in the Windows-1252 code page, replacing unencodable
/// characters with `?` (the same lossy conversion the stream writer applies).
pub fn encode_cp1252(text: &str) -> Vec<u8> {
    let mut out = Vec::with_capacity(text.len());
    for ch in text.chars() {
        let byte = match ch as u32 {
            0x00..=0x7F | 0xA0..=0xFF => ch as u8,
            0x20AC => 0x80,
            0x201A => 0x82,
            0x0192 => 0x83,
            0x201E => 0x84,
            0x2026 => 0x85,
            0x2020 => 0x86,
            0x2021 => 0x87,
            0x02C6 => 0x88,
            0x2030 => 0x89,
            0x0160 => 0x8A,
            0x2039 => 0x8B,
            0x0152 => 0x8C,
            0x017D => 0x8E,
            0x2018 => 0x91,
            0x2019 => 0x92,
            0x201C => 0x93,
            0x201D => 0x94,
            0x2022 => 0x95,
            0x2013 => 0x96,
            0x2014 => 0x97,
            0x02DC => 0x98,
            0x2122 => 0x99,
            0x0161 => 0x9A,
            0x203A => 0x9B,
            0x0153 => 0x9C,
            0x017E => 0x9E,
            0x0178 => 0x9F,
            _ => b'?',
        };
        out.push(byte);
    }
    out
}

/// Decode Windows-1252 bytes; unassigned bytes map to U+FFFD.
pub fn decode_cp1252(bytes: &[u8]) -> String {
    bytes
        .iter()
        .map(|&b| match b {
            0x80 => '\u{20AC}',
            0x82 => '\u{201A}',
            0x83 => '\u{0192}',
            0x84 => '\u{201E}',
            0x85 => '\u{2026}',
            0x86 => '\u{2020}',
            0x87 => '\u{2021}',
            0x88 => '\u{02C6}',
            0x89 => '\u{2030}',
            0x8A => '\u{0160}',
            0x8B => '\u{2039}',
            0x8C => '\u{0152}',
            0x8E => '\u{017D}',
            0x91 => '\u{2018}',
            0x92 => '\u{2019}',
            0x93 => '\u{201C}',
            0x94 => '\u{201D}',
            0x95 => '\u{2022}',
            0x96 => '\u{2013}',
            0x97 => '\u{2014}',
            0x98 => '\u{02DC}',
            0x99 => '\u{2122}',
            0x9A => '\u{0161}',
            0x9B => '\u{203A}',
            0x9C => '\u{0153}',
            0x9E => '\u{017E}',
            0x9F => '\u{0178}',
            0x81 | 0x8D | 0x8F | 0x90 | 0x9D => '\u{FFFD}',
            other => other as char,
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn clsid_bytes_match_the_documented_layout() {
        assert_eq!(parse_clsid(CLSID_STR).unwrap(), CLSID_BYTES);
        assert_eq!(format_clsid(&CLSID_BYTES), CLSID_STR);
        assert!(is_our_clsid(CLSID_STR));
        assert!(is_our_clsid("14209b92-0a1b-571e-af61-84383679bb38"));
        assert!(is_our_clsid("{14209B92-0A1B-571E-AF61-84383679BB38}"));
        assert!(!is_our_clsid("{0002CE03-0000-0000-C000-000000000046}"));
        assert!(parse_clsid("not a clsid").is_none());
        assert_eq!(
            format!("{:032X}", CLSID_U128),
            "14209B920A1B571EAF6184383679BB38"
        );
    }

    #[test]
    fn command_line_recognises_com_switches() {
        assert_eq!(
            classify_command_line(&["-Embedding"]),
            Invocation::Embedding { clsid: None }
        );
        assert_eq!(
            classify_command_line(&["/Embedding"]),
            Invocation::Embedding { clsid: None }
        );
        assert_eq!(
            classify_command_line(&["/EMBEDDING"]),
            Invocation::Embedding { clsid: None }
        );
        assert_eq!(
            classify_command_line(&["--ole-server"]),
            Invocation::Embedding { clsid: None }
        );
        assert_eq!(
            classify_command_line(&["-Embedding", CLSID_STR]),
            Invocation::Embedding {
                clsid: Some(CLSID_STR.to_string())
            }
        );
        assert_eq!(
            classify_command_line(&["-Automation"]),
            Invocation::Automation { clsid: None }
        );
        assert_eq!(
            classify_command_line(&["/RegServer"]),
            Invocation::RegisterServer { machine: false }
        );
        assert_eq!(
            classify_command_line(&["/RegServer", "/Machine"]),
            Invocation::RegisterServer { machine: true }
        );
        assert_eq!(
            classify_command_line(&["--register-server", "--all-users"]),
            Invocation::RegisterServer { machine: true }
        );
        assert_eq!(
            classify_command_line(&["/UnregServer"]),
            Invocation::UnregisterServer { machine: false }
        );
        assert_eq!(
            classify_command_line(&["--unregister", "--machine"]),
            Invocation::UnregisterServer { machine: true }
        );
        assert_eq!(
            classify_command_line(&["--version"]),
            Invocation::PrintVersion
        );
        assert_eq!(classify_command_line(&["--open-object", "x.eqe"]), Invocation::None);
        assert_eq!(classify_command_line::<&str>(&[]), Invocation::None);
        assert_eq!(
            classify_command_line(&[CLSID_STR]),
            Invocation::Embedding {
                clsid: Some(CLSID_STR.to_string())
            }
        );
    }

    #[test]
    fn open_mode_reads_settings() {
        assert_eq!(
            open_mode_from_settings_json(r#"{"openMode":"window"}"#),
            OpenMode::Window
        );
        assert_eq!(
            open_mode_from_settings_json(r#"{"open_mode":"panel"}"#),
            OpenMode::Panel
        );
        assert_eq!(
            open_mode_from_settings_json(r#"{"openMode":"browser"}"#),
            OpenMode::Panel
        );
        assert_eq!(
            open_mode_from_settings_json(r#"{"openMode":"nonsense"}"#),
            default_open_mode()
        );
        assert_eq!(open_mode_from_settings_json("not json"), default_open_mode());
        assert_eq!(default_open_mode() == OpenMode::Window, cfg!(windows));
        assert_eq!(OpenMode::parse("window"), Some(OpenMode::Window));
        assert_eq!(OpenMode::parse("PANEL"), Some(OpenMode::Panel));
        assert_eq!(OpenMode::parse("other"), None);
    }

    #[test]
    fn verbs_cover_open_and_edit() {
        assert_eq!(verb_action(0), VerbAction::OpenEditor);
        assert_eq!(verb_action(-2), VerbAction::OpenEditor);
        assert_eq!(verb_action(1), VerbAction::OpenEditor);
        assert_eq!(verb_action(-3), VerbAction::Hide);
        assert_eq!(verb_action(7), VerbAction::Unsupported);
        assert_eq!(verb_for_id(0).unwrap().name, "&Open");
        assert_eq!(verb_for_id(1).unwrap().name, "&Edit");
        assert_eq!(VERBS.len(), 2);
    }

    #[test]
    fn geometry_units_match_office_conventions() {
        // 96 pt x 35 pt -> 3072 x 1120 metafile units, 1920 x 700 twips,
        // 1219200 x 444500 EMU, baseline 12 pt = 192 sixteenths = 24 half-points.
        assert_eq!(pt_to_himetric(96.0), 3387);
        assert_eq!(pt_to_himetric(35.0), 1235);
        assert!((himetric_to_pt(3387) - 96.0).abs() < 0.01);
        assert_eq!(pt_to_twips(96.0), 1920);
        assert_eq!(pt_to_twips(35.0), 700);
        assert_eq!(twips_to_pt(1920), 96.0);
        assert_eq!(pt_to_halfpoints(12.0), 24);
        assert_eq!(halfpoints_to_pt(-24), -12.0);
        assert_eq!(pt_to_sixteenths(12.0), 192);
        assert_eq!(sixteenths_to_pt(32), 2.0);
        assert_eq!(pt_to_emu(96.0), 1_219_200);
        assert_eq!(pt_to_emu(35.0), 444_500);
        assert_eq!(emu_to_pt(1_219_200), 96.0);
        assert_eq!(pt_to_metafile_units(96.0), 3072);
        assert_eq!(pt_to_metafile_units(35.0), 1120);
    }

    #[test]
    fn preview_kinds_are_sniffed_from_bytes() {
        assert_eq!(PreviewKind::sniff(b"\x89PNG\r\n\x1a\nrest"), PreviewKind::Png);
        assert_eq!(PreviewKind::sniff(&[0xFF, 0xD8, 0xFF, 0xE0]), PreviewKind::Jpeg);
        assert_eq!(PreviewKind::sniff(b"GIF89a...."), PreviewKind::Gif);
        assert_eq!(PreviewKind::sniff(b"BM....."), PreviewKind::Bmp);
        assert_eq!(PreviewKind::sniff(&[0xD7, 0xCD, 0xC6, 0x9A, 0, 0]), PreviewKind::Wmf);
        let mut emf = vec![0u8; 60];
        emf[0] = 1;
        emf[40..44].copy_from_slice(b" EMF");
        assert_eq!(PreviewKind::sniff(&emf), PreviewKind::Emf);
        assert_eq!(PreviewKind::sniff(b"  <svg xmlns=\"x\"></svg>"), PreviewKind::Svg);
        assert_eq!(
            PreviewKind::sniff(b"<?xml version=\"1.0\"?><svg/>"),
            PreviewKind::Svg
        );
        assert_eq!(PreviewKind::sniff(b"plain text"), PreviewKind::Unknown);
        assert_eq!(PreviewKind::sniff(b""), PreviewKind::Unknown);
        assert_eq!(PreviewKind::Wmf.as_str(), "wmf");
        assert_eq!(PreviewKind::Emf.mime_type(), "image/x-emf");
        assert!(PreviewKind::Wmf.is_metafile());
        assert_eq!(PreviewKind::from_name("SVG"), Some(PreviewKind::Svg));
        assert_eq!(PreviewKind::from_name("bogus"), None);
    }

    #[test]
    fn format_table_tracks_the_preview_kind() {
        let ids = ClipboardFormats::sample();
        let none = format_table(None, &ids);
        assert!(format_for_flavor(&none, Flavor::MetafilePict).is_none());
        assert!(format_for_flavor(&none, Flavor::EquationJson).is_some());
        assert!(format_for_flavor(&none, Flavor::UnicodeText).is_some());

        let wmf = format_table(Some(PreviewKind::Wmf), &ids);
        let mf = format_for_flavor(&wmf, Flavor::MetafilePict).unwrap();
        assert_eq!(mf.cf, CF_METAFILEPICT);
        assert_eq!(mf.tymed, TYMED_MFPICT);
        assert!(format_for_flavor(&wmf, Flavor::EnhMetafile).is_none());

        let emf = format_table(Some(PreviewKind::Emf), &ids);
        let enh = format_for_flavor(&emf, Flavor::EnhMetafile).unwrap();
        assert_eq!(enh.cf, CF_ENHMETAFILE);
        assert_eq!(enh.tymed, TYMED_ENHMF);

        let png = format_table(Some(PreviewKind::Png), &ids);
        assert_eq!(format_for_flavor(&png, Flavor::Png).unwrap().cf, ids.png);
        assert!(format_for_flavor(&png, Flavor::MetafilePict).is_none());
    }

    #[test]
    fn format_checks_report_the_offending_field() {
        let ids = ClipboardFormats::sample();
        let specs = format_table(Some(PreviewKind::Wmf), &ids);
        assert_eq!(
            check_format(&specs, ids.equation_data, DVASPECT_CONTENT, -1, TYMED_HGLOBAL)
                .unwrap()
                .flavor,
            Flavor::EquationJson
        );
        assert_eq!(
            check_format(&specs, 0xFFFF, DVASPECT_CONTENT, -1, TYMED_HGLOBAL),
            Err(FormatQueryError::Format)
        );
        assert_eq!(
            check_format(&specs, ids.equation_data, DVASPECT_THUMBNAIL, -1, TYMED_HGLOBAL),
            Err(FormatQueryError::Aspect)
        );
        assert_eq!(
            check_format(&specs, ids.equation_data, DVASPECT_CONTENT, 0, TYMED_HGLOBAL),
            Err(FormatQueryError::Index)
        );
        assert_eq!(
            check_format(&specs, CF_METAFILEPICT, DVASPECT_CONTENT, -1, TYMED_HGLOBAL),
            Err(FormatQueryError::Tymed)
        );
        assert_eq!(
            check_format(&specs, CF_METAFILEPICT, DVASPECT_CONTENT, -1, TYMED_MFPICT)
                .unwrap()
                .flavor,
            Flavor::MetafilePict
        );
    }

    #[test]
    fn metafile_pict_is_added_when_a_windows_metafile_is_available() {
        let ids = ClipboardFormats::sample();
        // An EMF preview without a Windows metafile does not offer the classic format.
        let emf_only = format_table_with_wmf(Some(PreviewKind::Emf), false, &ids);
        assert!(format_for_flavor(&emf_only, Flavor::MetafilePict).is_none());
        assert!(format_for_flavor(&emf_only, Flavor::EnhMetafile).is_some());
        // With a Windows metafile the classic picture is offered first.
        let both = format_table_with_wmf(Some(PreviewKind::Emf), true, &ids);
        assert_eq!(both[0].flavor, Flavor::MetafilePict);
        assert_eq!(both[0].cf, CF_METAFILEPICT);
        assert_eq!(both[0].tymed, TYMED_MFPICT);
        assert!(format_for_flavor(&both, Flavor::EnhMetafile).is_some());
        // A WMF preview already carries it; it is not added twice.
        let wmf = format_table_with_wmf(Some(PreviewKind::Wmf), true, &ids);
        assert_eq!(
            wmf.iter().filter(|spec| spec.flavor == Flavor::MetafilePict).count(),
            1
        );
        // No preview means no picture format at all.
        let none = format_table_with_wmf(None, true, &ids);
        assert!(format_for_flavor(&none, Flavor::MetafilePict).is_none());
    }

    #[test]
    fn potential_formats_cover_every_presentation_and_carrier() {
        let ids = ClipboardFormats::sample();
        let potential = potential_format_table(&ids);
        for flavor in [
            Flavor::MetafilePict,
            Flavor::EnhMetafile,
            Flavor::EquationJson,
            Flavor::EquationJsonAlias,
            Flavor::Latex,
            Flavor::UnicodeText,
            Flavor::AnsiText,
            Flavor::PreviewPicture,
            Flavor::Png,
            Flavor::Svg,
        ] {
            assert!(format_for_flavor(&potential, flavor).is_some(), "{flavor:?}");
        }
        assert_eq!(
            format_for_flavor(&potential, Flavor::MetafilePict).unwrap().tymed,
            TYMED_MFPICT
        );
        assert_eq!(
            format_for_flavor(&potential, Flavor::EnhMetafile).unwrap().tymed,
            TYMED_ENHMF
        );
        assert_eq!(PREVIEW_WMF_STREAM, "Formularly Preview WMF");
    }

    #[test]
    fn cp1252_round_trips_ascii_and_latin_punctuation() {
        assert_eq!(encode_cp1252("Formularly Equation"), b"Formularly Equation");
        assert_eq!(encode_cp1252("€"), vec![0x80]);
        assert_eq!(decode_cp1252(&[0x80, 0x92, 0x97]), "€\u{2019}\u{2014}");
        assert_eq!(encode_cp1252("中"), vec![b'?']);
        let sample = "a – “quoted” €";
        assert_eq!(decode_cp1252(&encode_cp1252(sample)), sample);
        assert_eq!(decode_cp1252(&encode_cp1252("α ≤ β")), "? ? ?");
    }
}
