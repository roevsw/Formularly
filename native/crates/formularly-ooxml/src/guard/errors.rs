//! Error type used by the guarded-intake services.
//!
//! Every error carries a stable `code` string (for example `zip.compression_ratio`)
//! so callers can classify failures without parsing human-readable text.

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ErrorKind {
    Archive,
    Xml,
    Payload,
    Image,
    Svg,
    Extraction,
    Quarantine,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EqGuardError {
    pub kind: ErrorKind,
    pub code: &'static str,
    pub message: String,
}

impl EqGuardError {
    pub fn new(kind: ErrorKind, code: &'static str, message: impl Into<String>) -> Self {
        Self { kind, code, message: message.into() }
    }

    pub fn archive(code: &'static str, message: impl Into<String>) -> Self {
        Self::new(ErrorKind::Archive, code, message)
    }

    pub fn xml(code: &'static str, message: impl Into<String>) -> Self {
        Self::new(ErrorKind::Xml, code, message)
    }

    pub fn payload(code: &'static str, message: impl Into<String>) -> Self {
        Self::new(ErrorKind::Payload, code, message)
    }

    pub fn image(code: &'static str, message: impl Into<String>) -> Self {
        Self::new(ErrorKind::Image, code, message)
    }

    pub fn svg(code: &'static str, message: impl Into<String>) -> Self {
        Self::new(ErrorKind::Svg, code, message)
    }

    pub fn extraction(code: &'static str, message: impl Into<String>) -> Self {
        Self::new(ErrorKind::Extraction, code, message)
    }
}

impl std::fmt::Display for EqGuardError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        if self.message.is_empty() {
            write!(f, "{}", self.code)
        } else {
            write!(f, "{}: {}", self.code, self.message)
        }
    }
}

impl std::error::Error for EqGuardError {}
