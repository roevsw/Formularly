//! Streaming incremental OOXML package reader, patcher and helpers.
//!
//! Public API:
//!
//! * [`ZipArchive`] — random-access, bounded-memory reader.
//! * [`PackagePatcher`] — incremental patch writer that copies untouched
//!   entries verbatim and replaces only rewritten parts.
//! * [`OoxmlPackage`] — package facade with content-type and relationship
//!   helpers.

pub mod archive;
pub mod errors;
pub mod format;
pub mod ooxml;
pub mod patcher;

pub use archive::{ZipArchive, DEFAULT_CHUNK};
pub use errors::ZipStreamError;
pub use format::{
    build_central_header, build_local_header, decode_name, deflate_bytes, dos_datetime, dos_to_datetime,
    encode_name, iter_extra, strip_extra, validate_part_name, Entry, DEFAULT_EXTERNAL_ATTR, METHOD_DEFLATED,
    METHOD_STORED, ZIP64_COUNT_LIMIT, ZIP64_LIMIT, ZIP_EPOCH,
};
pub use ooxml::{
    parse_xml_bytes, relative_target, rels_part_name, resolve_part_name, serialize_xml_bytes,
    source_from_rels, ContentTypes, OoxmlPackage, PackageStore, Relationship, Relationships, CT_NAME,
    CT_NS, CT_RELS, CT_XML, PR_NS, REL_NS,
};
pub use patcher::{PackageDiff, PackagePatcher, PatcherOptions, StagedPart};
