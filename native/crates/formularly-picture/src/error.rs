//! Error types for equation picture generation and inspection.

use std::fmt;

/// Everything that can go wrong while building, reading or writing a picture.
#[derive(Debug, Clone, PartialEq)]
pub enum PictureError {
    /// A picture description is inconsistent or missing required values.
    Invalid(String),
    /// A JSON draw list could not be decoded.
    Json(String),
    /// An SVG document could not be decoded.
    Svg(String),
    /// SVG path data is malformed.
    Path(String),
    /// A colour value could not be decoded.
    Color(String),
    /// The picture cannot be represented in the requested format.
    TooLarge(String),
    /// A text run uses characters the format cannot store.
    UnsupportedText(String),
    /// A WMF file is malformed.
    BadWmf(String),
    /// An EMF file is malformed.
    BadEmf(String),
    /// A Formularly metadata comment is malformed or incomplete.
    BadComment(String),
    /// A font face has no glyph for a character.
    MissingGlyph { ch: char, face: String },
}

impl fmt::Display for PictureError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            PictureError::Invalid(m) => write!(f, "invalid picture: {m}"),
            PictureError::Json(m) => write!(f, "invalid draw list JSON: {m}"),
            PictureError::Svg(m) => write!(f, "invalid SVG: {m}"),
            PictureError::Path(m) => write!(f, "invalid SVG path data: {m}"),
            PictureError::Color(m) => write!(f, "invalid colour: {m}"),
            PictureError::TooLarge(m) => write!(f, "picture too large: {m}"),
            PictureError::UnsupportedText(m) => write!(f, "unsupported text: {m}"),
            PictureError::BadWmf(m) => write!(f, "malformed WMF: {m}"),
            PictureError::BadEmf(m) => write!(f, "malformed EMF: {m}"),
            PictureError::BadComment(m) => write!(f, "malformed Formularly comment: {m}"),
            PictureError::MissingGlyph { ch, face } => {
                write!(f, "font {face:?} has no glyph for U+{:04X}", *ch as u32)
            }
        }
    }
}

impl std::error::Error for PictureError {}
