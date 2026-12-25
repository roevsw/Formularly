//! Error type shared by the scanner and the converter.

use std::fmt;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ConvertError(pub String);

impl fmt::Display for ConvertError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}", self.0)
    }
}

impl std::error::Error for ConvertError {}

impl ConvertError {
    pub fn new(message: impl Into<String>) -> Self {
        ConvertError(message.into())
    }
}
