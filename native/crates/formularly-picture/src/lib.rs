//! Formularly equation pictures: vector EMF/WMF writers, the sealed picture
//! payload, SVG metadata, a deterministic PNG codec and rasterisation.

pub mod canonical;
pub mod color;
pub mod comment;
pub mod dash;
pub mod draw;
pub mod emf;
pub mod engine;
pub mod error;
pub mod geom;
pub mod outline;
pub mod path;
pub mod pipeline;
pub mod svg;
pub mod wmf;

pub use canonical::{canonical_json, canonical_number};
pub use color::Color;
pub use comment::{
    assemble_comment_chunks, encode_comment_chunks, encode_comment_record, is_formularly_comment,
    parse_comment_chunk, CommentChunk, FormularlyComment, COMMENT_CHUNK_SIZE,
    COMMENT_CONTINUATION_HEADER_LEN, COMMENT_CONTINUATION_MAGIC, COMMENT_HEADER_LEN,
    COMMENT_MAGIC, COMMENT_VERSION, MAX_SINGLE_PAYLOAD,
};
pub use draw::{LineCap, LineJoin, Op, Picture, DEFAULT_COLOR, DEFAULT_FONT};
pub use emf::{
    emr_exttextoutw, emr_polygon_points, emr_polypolygon_points, write_emf, EmfFile, EmfHeader,
    EmfRecord,
};
pub use engine::{
    add_png_metadata, has_equation_chunk, rasterize_svg, render_picture, Picture as EnginePicture,
    PictureOptions, LATIN_MODERN_FONT, STIX_FONT,
};
pub use error::PictureError;
pub use geom::{round_half_up, round_metric, Affine, Point, Rect};
pub use outline::{outline_text, FontFace, FontSet};
pub use path::{arc_to_cubics, Curve, Path, Segment, SubPath};
pub use svg::SvgOptions;
pub use wmf::{
    exttextout_string, write_wmf, write_wmf_with, PlaceableHeader, TextFallback, WmfFile, WmfHeader,
    WmfRecord, WmfOptions,
};
pub use formularly_core::PRODUCT_VERSION;

/// Crate semver version (three parts, as required by Cargo).
pub const VERSION: &str = env!("CARGO_PKG_VERSION");

/// Product version written into generated pictures and documents.
pub const FORMULARLY_VERSION: &str = formularly_core::PRODUCT_VERSION;

/// Value written into the PNG `Software` chunk.
pub fn software_text() -> String {
    format!("Formularly {FORMULARLY_VERSION}")
}
