//! Shared equation model, canonical payload, hashes, anchors and stores for
//! the Formularly native application.

pub mod anchors;
pub mod eqopen;
pub mod engine;
pub mod focus;
pub mod ast_schema;
pub mod canonical;
pub mod constants;
pub mod model;
pub mod own_page;
pub mod payload;
pub mod report;
pub mod store;
pub mod windows_console;

pub use engine::{CoreError, MathEngine, Result};

/// Product version printed by the CLI and written into documents.
pub const PRODUCT_VERSION: &str = "0.4.1.0";
/// Semver-compatible crate version (Cargo requires three numeric parts).
pub const VERSION: &str = env!("CARGO_PKG_VERSION");

pub fn product_version() -> &'static str {
    PRODUCT_VERSION
}

pub use anchors::{
    anchor_numbers, baseline_half_points, bookmark_for, cell_text_width_twips,
    emu_to_pt, expected_anchor, format_pt, parse_bookmark, parse_shape_name, parse_tag,
    pt_to_emu, pt_to_twips, same_anchor_value, shape_name, tab_positions, tag_for,
    text_width_twips, twips_to_emu, vml_style, ALL_ANCHOR_KINDS, PPT_OLE, PPT_PICTURE,
    WORD_DISPLAY, WORD_INLINE_DRAWING, WORD_INLINE_OLE,
};
pub use ast_schema::{ast_stats, validate_ast, AstStats};
pub use canonical::{
    ast_hash, canonical_bytes, canonical_json, canonicalise_numbers, format_float, format_hash,
    format_projection, payload_hash, semantic_hash, semantic_projection, sha256_hex,
    sha256_hex_str, CanonicalJsonError,
};
pub use constants::{
    embedding_part_name, host_prefix, is_valid_id, media_part_name, part_name_id, GENERATOR,
    PAYLOAD_FORMAT, PAYLOAD_VERSION, PROGID, REGISTERED_CLSID,
};
pub use payload::{
    canonicalise_version_field, has_current_version, is_current_payload, payload_version,
    reseal_hashes, validate_embedded_payload, FORMAT_FIELDS, VERSION_ALIAS_FIELD, VERSION_FIELD,
};
pub use model::{
    adopt_live, derive_render, new_equation_id, normalise_render, parse_timestamp, reconcile,
    render_derivations, retarget_copy, round_half_up, utcnow, validate_metadata,
    validate_numbering, validate_payload, validate_render, BuildOptions, EquationObject,
    RenderOptions, Timestamp, ValidationContext,
};
pub use report::{Issue, Severity, ValidationReport};
pub use store::{
    blob_has_progid, build_item_props_xml, build_store_xml, find_payload_blobs,
    parse_item_props_xml, parse_payload_bytes, parse_store_xml, ItemProps, PayloadError,
    StoreData,
};
