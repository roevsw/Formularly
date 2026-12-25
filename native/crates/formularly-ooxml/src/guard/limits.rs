//! Limit tables for guarded intake.
//!
//! All limits are expressed in bytes, characters or element counts.  The
//! defaults are sized for ordinary Word and PowerPoint files: large enough for
//! real documents, small enough that a hostile package cannot exhaust memory
//! or CPU.

pub const KIB: usize = 1024;
pub const MIB: usize = 1024 * 1024;

#[derive(Debug, Clone, PartialEq)]
pub struct ArchiveLimits {
    pub max_archive_bytes: usize,
    pub max_entries: usize,
    pub max_entry_bytes: usize,
    pub max_total_bytes: usize,
    pub max_compression_ratio: f64,
    pub ratio_check_min_bytes: usize,
    pub max_name_length: usize,
    pub max_path_depth: usize,
    pub allow_encrypted: bool,
    pub allow_unsupported_compression: bool,
}

impl Default for ArchiveLimits {
    fn default() -> Self {
        Self {
            max_archive_bytes: 192 * MIB,
            max_entries: 4096,
            max_entry_bytes: 64 * MIB,
            max_total_bytes: 192 * MIB,
            max_compression_ratio: 200.0,
            ratio_check_min_bytes: 64 * KIB,
            max_name_length: 512,
            max_path_depth: 16,
            allow_encrypted: false,
            allow_unsupported_compression: false,
        }
    }
}

pub const DEFAULT_ARCHIVE_LIMITS: ArchiveLimits = ArchiveLimits {
    max_archive_bytes: 192 * MIB,
    max_entries: 4096,
    max_entry_bytes: 64 * MIB,
    max_total_bytes: 192 * MIB,
    max_compression_ratio: 200.0,
    ratio_check_min_bytes: 64 * KIB,
    max_name_length: 512,
    max_path_depth: 16,
    allow_encrypted: false,
    allow_unsupported_compression: false,
};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct XMLLimits {
    pub max_bytes: usize,
    pub max_depth: usize,
    pub max_elements: usize,
    pub max_attributes_per_element: usize,
    pub max_attribute_length: usize,
    pub max_text_chunk: usize,
    pub max_total_text: usize,
    pub max_comment_bytes: usize,
    pub max_comments: usize,
}

impl Default for XMLLimits {
    fn default() -> Self {
        Self {
            max_bytes: 32 * MIB,
            max_depth: 128,
            max_elements: 2_000_000,
            max_attributes_per_element: 256,
            max_attribute_length: 64 * KIB,
            max_text_chunk: 8 * MIB,
            max_total_text: 64 * MIB,
            max_comment_bytes: 1 * MIB,
            max_comments: 4096,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PayloadLimits {
    pub max_bytes: usize,
    pub max_depth: usize,
    pub max_nodes: usize,
    pub max_string_length: usize,
    pub max_key_length: usize,
    pub max_keys_per_object: usize,
    pub max_array_items: usize,
    pub max_number_digits: usize,
    pub max_id_length: usize,
    pub max_rev: i64,
}

impl Default for PayloadLimits {
    fn default() -> Self {
        Self {
            max_bytes: 4 * MIB,
            max_depth: 64,
            max_nodes: 200_000,
            max_string_length: 1 * MIB,
            max_key_length: 256,
            max_keys_per_object: 1024,
            max_array_items: 100_000,
            max_number_digits: 64,
            max_id_length: 128,
            max_rev: 2_147_483_647,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PngLimits {
    pub max_bytes: usize,
    pub max_chunks: usize,
    pub max_chunk_bytes: usize,
    pub max_text_bytes: usize,
    pub max_total_text: usize,
    pub max_text_chunks: usize,
    pub max_width: u32,
    pub max_height: u32,
}

impl Default for PngLimits {
    fn default() -> Self {
        Self {
            max_bytes: 32 * MIB,
            max_chunks: 8192,
            max_chunk_bytes: 16 * MIB,
            max_text_bytes: 4 * MIB,
            max_total_text: 16 * MIB,
            max_text_chunks: 64,
            max_width: 32768,
            max_height: 32768,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SvgLimits {
    pub max_bytes: usize,
    pub max_elements: usize,
    pub max_depth: usize,
    pub max_attributes_per_element: usize,
    pub max_attribute_length: usize,
    pub max_text_chunk: usize,
    pub max_total_text: usize,
}

impl Default for SvgLimits {
    fn default() -> Self {
        Self {
            max_bytes: 8 * MIB,
            max_elements: 200_000,
            max_depth: 64,
            max_attributes_per_element: 256,
            max_attribute_length: 64 * KIB,
            max_text_chunk: 2 * MIB,
            max_total_text: 8 * MIB,
        }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct IntakeLimits {
    pub archive: ArchiveLimits,
    pub xml: XMLLimits,
    pub payload: PayloadLimits,
    pub png: PngLimits,
    pub svg: SvgLimits,
    pub max_customxml_bytes: usize,
    pub max_candidates: usize,
    pub max_anchors: usize,
}

impl Default for IntakeLimits {
    fn default() -> Self {
        Self {
            archive: ArchiveLimits::default(),
            xml: XMLLimits::default(),
            payload: PayloadLimits::default(),
            png: PngLimits::default(),
            svg: SvgLimits::default(),
            max_customxml_bytes: 16 * MIB,
            max_candidates: 8192,
            max_anchors: 8192,
        }
    }
}

/// Map SVG limits onto the XML parser limits used for the same document.
pub fn xml_limits_for_svg(svg: &SvgLimits) -> XMLLimits {
    XMLLimits {
        max_bytes: svg.max_bytes,
        max_depth: svg.max_depth,
        max_elements: svg.max_elements,
        max_attributes_per_element: svg.max_attributes_per_element,
        max_attribute_length: svg.max_attribute_length,
        max_text_chunk: svg.max_text_chunk,
        max_total_text: svg.max_total_text,
        max_comment_bytes: 256 * KIB,
        max_comments: 1024,
    }
}
