//! Guarded intake for Formularly equation objects in OOXML packages.
//!
//! The module provides bounded ZIP handling, entity-free XML parsing, JSON
//! payload verification and sealing, PNG/SVG picture inspection and the
//! package scanner used when opening documents.

pub mod canonical;
pub mod errors;
pub mod limits;
pub mod pngsafe;
pub mod quarantine;
pub mod scan;
pub mod svgsafe;
pub mod xmlsafe;
pub mod ziputil;

pub use canonical::{
    ast_digest, ast_digest_short, canonical_json, canonical_json_short, canonicalize,
    classify_bytes, extract_digest, payload_hash_short, record_digest, seal_payload,
    seal_payload_bytes, sha256_hex, strip_digest, verify_payload, verify_record, PayloadVerdict,
    FORMAT_NAME, FORMAT_VERSION,
};
pub use errors::{EqGuardError, ErrorKind};
pub use pngsafe::{extract_png_payloads, inspect_png, PngInfo, PngText};
pub use quarantine::{EquationCandidate, Finding, PackageReport, QuarantineSink};
pub use scan::{decode_customxml_records, scan_bytes, scan_file};
pub use svgsafe::{assert_svg_safe, check_svg, extract_svg_payloads, SvgVerdict};
pub use limits::{
    xml_limits_for_svg, ArchiveLimits, IntakeLimits, PayloadLimits, PngLimits, SvgLimits,
    XMLLimits, KIB, MIB,
};
pub use xmlsafe::{
    check_xml, local_name, namespace_of, parse_xml, walk_xml, XmlElement, XmlIter, XmlStats,
};
pub use ziputil::{
    bounded_package_from_parts, extract_parts, open_package_bytes, open_package_path,
    rels_part_name, resolve_target, safe_extract, source_from_rels, validate_part_name,
    ArchiveStats, BoundedPackage, ZipEntry,
};
