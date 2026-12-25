//! Error hierarchy for the streaming OOXML package layer.

use std::fmt;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ZipStreamError {
    /// The archive structure is malformed or unsupported.
    Format(String),
    /// A requested part does not exist in the package.
    NotFound(String),
    /// Two archive entries share a name.
    Duplicate(String),
    /// The entry uses a compression method we cannot decode.
    Unsupported(String),
    /// The entry is encrypted.
    Encrypted(String),
    /// Reading the entry would exceed a configured size limit.
    SizeLimit(String),
    /// A CRC, size or structural check failed.
    Integrity(String),
    /// An underlying I/O failure.
    Io(String),
    /// A caller passed an invalid argument.
    Invalid(String),
}

impl ZipStreamError {
    pub fn code(&self) -> &'static str {
        match self {
            ZipStreamError::Format(_) => "format",
            ZipStreamError::NotFound(_) => "not_found",
            ZipStreamError::Duplicate(_) => "duplicate",
            ZipStreamError::Unsupported(_) => "unsupported_compression",
            ZipStreamError::Encrypted(_) => "encrypted",
            ZipStreamError::SizeLimit(_) => "size_limit",
            ZipStreamError::Integrity(_) => "integrity",
            ZipStreamError::Io(_) => "io",
            ZipStreamError::Invalid(_) => "invalid",
        }
    }

    pub fn message(&self) -> &str {
        match self {
            ZipStreamError::Format(m)
            | ZipStreamError::NotFound(m)
            | ZipStreamError::Duplicate(m)
            | ZipStreamError::Unsupported(m)
            | ZipStreamError::Encrypted(m)
            | ZipStreamError::SizeLimit(m)
            | ZipStreamError::Integrity(m)
            | ZipStreamError::Io(m)
            | ZipStreamError::Invalid(m) => m,
        }
    }

    pub fn format(message: impl Into<String>) -> Self {
        ZipStreamError::Format(message.into())
    }

    pub fn not_found(name: &str) -> Self {
        ZipStreamError::NotFound(format!("no such part: {}", name))
    }

    pub fn integrity(message: impl Into<String>) -> Self {
        ZipStreamError::Integrity(message.into())
    }

    pub fn size_limit(message: impl Into<String>) -> Self {
        ZipStreamError::SizeLimit(message.into())
    }

    pub fn invalid(message: impl Into<String>) -> Self {
        ZipStreamError::Invalid(message.into())
    }
}

impl fmt::Display for ZipStreamError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}", self.message())
    }
}

impl std::error::Error for ZipStreamError {}

impl From<std::io::Error> for ZipStreamError {
    fn from(err: std::io::Error) -> Self {
        ZipStreamError::Io(err.to_string())
    }
}
