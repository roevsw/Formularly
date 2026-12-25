//! Errors returned by the picture pipeline.

use std::fmt;

/// Result alias used across the picture crate.
pub type Result<T> = std::result::Result<T, PictureError>;

/// Everything that can go wrong while building, reading or rasterising a
/// Formularly equation picture.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum PictureError {
    /// A payload (JSON record, SVG metadata or PNG text chunk) is malformed or
    /// does not match its digest.
    Payload(String),
    /// PNG bytes are malformed or use an unsupported feature.
    Png(String),
    /// An SVG document is malformed or carries no payload.
    Svg(String),
    /// The vector renderer could not rasterise an SVG document.
    Render(String),
    /// A filesystem operation failed.
    Io(String),
}

impl PictureError {
    pub fn payload<T: Into<String>>(message: T) -> Self {
        PictureError::Payload(message.into())
    }

    pub fn png<T: Into<String>>(message: T) -> Self {
        PictureError::Png(message.into())
    }

    pub fn svg<T: Into<String>>(message: T) -> Self {
        PictureError::Svg(message.into())
    }

    pub fn render<T: Into<String>>(message: T) -> Self {
        PictureError::Render(message.into())
    }
}

impl fmt::Display for PictureError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            PictureError::Payload(message) => write!(f, "{message}"),
            PictureError::Png(message) => write!(f, "invalid PNG: {message}"),
            PictureError::Svg(message) => write!(f, "invalid SVG: {message}"),
            PictureError::Render(message) => write!(f, "render failed: {message}"),
            PictureError::Io(message) => write!(f, "I/O error: {message}"),
        }
    }
}

impl std::error::Error for PictureError {}

impl From<std::io::Error> for PictureError {
    fn from(error: std::io::Error) -> Self {
        PictureError::Io(error.to_string())
    }
}

impl From<serde_json::Error> for PictureError {
    fn from(error: serde_json::Error) -> Self {
        PictureError::Payload(format!("invalid JSON: {error}"))
    }
}
