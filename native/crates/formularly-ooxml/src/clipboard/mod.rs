//! Clipboard flavours and picture metadata carriers for Formularly equations.
//!
//! * [`formats`] maps canonical MIME flavours to Windows, macOS, X11 and web
//!   clipboard names, including the CF_HTML wrapper.
//! * [`pngmeta`] attaches and extracts the payload in PNG text chunks.
//! * [`svgmeta`] attaches and extracts the payload in SVG metadata, attributes
//!   or comments.
//! * [`b64`] holds the shared base64url helpers.

pub mod b64;
pub mod formats;
pub mod html_clip;
pub mod payload;
pub mod rtf_clip;
pub mod pngmeta;
pub mod svgmeta;

pub use b64::{b64url_decode, b64url_encode};
pub use formats::{
    build_cf_html, flavour_rank, from_linux_targets, from_macos_pasteboard, from_platform,
    from_windows_clipboard, is_utf16_name, macos_pasteboard_type, normalise_flavour_name,
    parse_cf_html, sort_flavours, to_linux_targets, to_macos_pasteboard, to_platform,
    to_web_datatransfer, to_windows_clipboard, windows_format_name, MIME_DRAG, MIME_EDITOR_JSON,
    MIME_HTML, MIME_JSON, MIME_LATEX, MIME_MATHML, MIME_OMML, MIME_PLAIN, MIME_PNG, MIME_RTF,
    MIME_SVG, PRIORITY,
};
pub use payload::{
    canonical_json, canonical_json_bytes, coerce_payload, coerce_payload_bytes, content_hash,
    is_valid_id, new_equation_id, normalise_size, reconcile_identity, same_content, utcnow,
    EquationPayload, PayloadError, EDITOR_MIME, FORMAT, KINDS, MIME as PAYLOAD_MIME, VERSION,
};
pub use pngmeta::{
    attach_png_payload, extract_png_payload, has_png_payload, is_png, make_chunk, parse_chunks,
    png_dimensions, png_info, png_text_chunks, strip_png_payload, Chunk, DEFAULT_KEYWORD,
    PNG_SIGNATURE,
};
pub use html_clip::{
    build_html_document, build_html_fragment, extract_html, extract_html_bytes,
    extract_html_payload, HtmlExtraction, COMMENT_PREFIX as HTML_COMMENT_PREFIX,
    END_MARKER, META_NAME, PAYLOAD_ATTR, PAYLOAD_ATTR_ALT, START_MARKER,
};
pub use rtf_clip::{
    build_rtf, extract_rtf, extract_rtf_payload, rtf_escape_text, rtf_to_text, RtfExtraction,
    DESTINATION as RTF_DESTINATION,
};
pub use svgmeta::{
    attach_svg_payload, extract_svg_payload, strip_svg_payload, svg_dimensions, ATTR,
    COMMENT_PREFIX, METADATA_ID,
};
