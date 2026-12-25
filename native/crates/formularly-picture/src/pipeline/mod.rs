//! Formularly equation pictures: sealed payloads, SVG metadata, a PNG codec
//! and vector rasterisation through resvg / tiny-skia.
//!
//! The crate is the native half of the picture pipeline.  The JavaScript
//! editor lays out an equation and draws an SVG; this crate wraps that SVG
//! with the sealed equation payload, rasterises it to a deterministic high-DPI
//! PNG and writes the same payload (plus the quick-scan metrics record and the
//! `Software` tag) into PNG text chunks.  Documents, clipboards and the OLE
//! object all carry these pictures, so anyone without Formularly still sees
//! and prints the equation exactly as drawn.

pub mod canonical;
pub mod error;
pub mod metrics;
pub mod payload;
pub mod picture;
pub mod pngcodec;
pub mod raster;
pub mod svg;

pub use canonical::{
    canonical_json, compute_ast_hash, compute_payload_hash, is_hex64, is_valid_equation_id,
    new_equation_id, round_half_up, round_metric, sha256_hex,
};
pub use error::PictureError;
pub use metrics::{LayoutBox, MetricsOptions, RenderMetrics};
pub use payload::{
    payload_to_record, record_to_payload_dict, seal_payload_value, validate_payload_value,
    PicturePayload, PICTURE_FORMAT, PICTURE_VERSION, PNG_KEYWORD, PNG_METRICS_KEYWORD,
    PNG_SOFTWARE_KEYWORD, SCHEMA_ID, SVG_METADATA_ID,
};
pub use picture::{
    metadata_for_record, render_picture as render_equation_picture, render_picture_from_record,
    render_picture_from_svg, render_picture_from_svg_with_fallback, rerender_picture,
    EquationPicture, PictureRenderOptions,
};
pub use pngcodec::{
    crc32, decode_rgba, embed_payload_in_png, embed_text_chunks, embed_value_in_png,
    encode_rgba_png, itxt_chunk, make_chunk, parse_png, payload_from_png, png_size, png_text_map,
    read_png_text, text_chunk, try_payload_from_png, PngChunk, PngInfo, PNG_SIGNATURE,
};
pub use raster::{
    placeholder_png, render_svg_to_png, render_svg_to_rgba, RasterImage, RasterOptions,
};
pub use svg::{
    attr_value, embed_payload_in_svg, embed_value_in_svg, payload_from_svg, payload_from_svg_str,
    svg_baseline_pt, svg_geometry, svg_size_pt, xml_escape_attr, xml_escape_text, xml_unescape,
    SvgGeometry,
};

/// Product version written into `Software` chunks and generated documents.
pub const FORMULARLY_VERSION: &str = formularly_core::PRODUCT_VERSION;

/// Value of the PNG `Software` text chunk.
pub fn software_text() -> String {
    format!("Formularly {FORMULARLY_VERSION}")
}

/// Extract a valid payload from PNG bytes, SVG bytes or bare payload JSON.
pub fn payload_from_bytes(
    data: &[u8],
    verify_hash: bool,
    require_ast: bool,
) -> error::Result<PicturePayload> {
    if data.starts_with(&PNG_SIGNATURE) {
        return payload_from_png(data, verify_hash, require_ast);
    }
    let prefix: &[u8] = &data[..data.len().min(1024)];
    let text = std::str::from_utf8(prefix).unwrap_or("");
    let trimmed = text.trim_start();
    if trimmed.starts_with("<?xml")
        || trimmed.starts_with("<svg")
        || trimmed[..trimmed.len().min(512)].contains("<svg")
    {
        return svg::payload_from_svg(data, verify_hash, require_ast);
    }
    if trimmed.starts_with('{') {
        return PicturePayload::from_json_bytes(data, verify_hash, require_ast);
    }
    Err(PictureError::payload("unrecognised picture format"))
}

/// True when the bytes carry a valid Formularly equation payload.
pub fn has_payload(data: &[u8]) -> bool {
    payload_from_bytes(data, true, false).is_ok()
}
