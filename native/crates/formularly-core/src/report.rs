//! Small error/warning carrier shared by the validators and the command line.

use serde_json::{json, Value};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Severity {
    Error,
    Warning,
    Info,
}

impl Severity {
    pub fn as_str(self) -> &'static str {
        match self {
            Severity::Error => "error",
            Severity::Warning => "warning",
            Severity::Info => "info",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Issue {
    pub code: String,
    pub message: String,
    pub path: String,
    pub severity: Severity,
}

impl Issue {
    pub fn new(code: impl Into<String>, message: impl Into<String>, path: impl Into<String>,
               severity: Severity) -> Self {
        Issue { code: code.into(), message: message.into(), path: path.into(), severity }
    }

    pub fn to_json(&self) -> Value {
        let mut out = json!({
            "code": self.code,
            "message": self.message,
            "severity": self.severity.as_str(),
        });
        if !self.path.is_empty() {
            out["path"] = json!(self.path);
        }
        out
    }
}

impl std::fmt::Display for Issue {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        if self.path.is_empty() {
            write!(f, "{}: {}: {}", self.severity.as_str(), self.code, self.message)
        } else {
            write!(f, "{}: {} [{}]: {}", self.severity.as_str(), self.code, self.path, self.message)
        }
    }
}

/// Ordered collection of issues; [`ValidationReport::ok`] is true when no
/// error was added.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct ValidationReport {
    pub errors: Vec<Issue>,
    pub warnings: Vec<Issue>,
    pub info: Vec<Issue>,
}

impl ValidationReport {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn error(&mut self, code: &str, message: impl Into<String>, path: &str) -> Issue {
        let issue = Issue::new(code, message, path, Severity::Error);
        self.errors.push(issue.clone());
        issue
    }

    pub fn warn(&mut self, code: &str, message: impl Into<String>, path: &str) -> Issue {
        let issue = Issue::new(code, message, path, Severity::Warning);
        self.warnings.push(issue.clone());
        issue
    }

    pub fn note(&mut self, code: &str, message: impl Into<String>, path: &str) -> Issue {
        let issue = Issue::new(code, message, path, Severity::Info);
        self.info.push(issue.clone());
        issue
    }

    pub fn add(&mut self, issue: Issue) {
        match issue.severity {
            Severity::Error => self.errors.push(issue),
            Severity::Warning => self.warnings.push(issue),
            Severity::Info => self.info.push(issue),
        }
    }

    pub fn extend(&mut self, other: &ValidationReport) {
        self.errors.extend(other.errors.iter().cloned());
        self.warnings.extend(other.warnings.iter().cloned());
        self.info.extend(other.info.iter().cloned());
    }

    pub fn ok(&self) -> bool {
        self.errors.is_empty()
    }

    pub fn codes(&self) -> Vec<&str> {
        self.errors.iter().map(|i| i.code.as_str()).collect()
    }

    pub fn warning_codes(&self) -> Vec<&str> {
        self.warnings.iter().map(|i| i.code.as_str()).collect()
    }

    pub fn has(&self, code: &str) -> bool {
        self.errors.iter().chain(self.warnings.iter()).chain(self.info.iter())
            .any(|i| i.code == code)
    }

    pub fn raise_for_errors(&self) -> Result<(), String> {
        if let Some(first) = self.errors.first() {
            return Err(format!("{}: {}", first.code, first.message));
        }
        Ok(())
    }

    pub fn to_json(&self) -> Value {
        json!({
            "ok": self.ok(),
            "errors": self.errors.iter().map(Issue::to_json).collect::<Vec<_>>(),
            "warnings": self.warnings.iter().map(Issue::to_json).collect::<Vec<_>>(),
            "info": self.info.iter().map(Issue::to_json).collect::<Vec<_>>(),
        })
    }

    pub fn format_text(&self, include_warnings: bool) -> String {
        let mut lines: Vec<String> = self.errors.iter().map(|i| i.to_string()).collect();
        if include_warnings {
            lines.extend(self.warnings.iter().map(|i| i.to_string()));
        }
        if lines.is_empty() {
            "ok".to_string()
        } else {
            lines.join("\n")
        }
    }
}
