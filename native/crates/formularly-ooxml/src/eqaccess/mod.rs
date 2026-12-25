//! Accessibility conversions for Formularly equations.
//!
//! [`mathml`] serialises the equation AST as presentation MathML (Core or
//! MathML 3 attributes) with an optional lossless JSON annotation.

pub mod mathml;

pub use mathml::{
    char_variant, map_math_alnum, role_for_char, split_align, to_mathml, to_mathml_document,
    ANNOTATION_ENCODING, ALT_ANNOTATION_ENCODING, MATHML_NS,
};
