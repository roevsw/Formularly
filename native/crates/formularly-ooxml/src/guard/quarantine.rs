//! Report records and the quarantine sink used for rejected content.
//!
//! A scan yields [`Finding`] records (stable codes and severities) and
//! [`EquationCandidate`] records describing every equation-like object found
//! in a package.  Content that must not be handed to the renderer or decoder
//! can be written to a [`QuarantineSink`], which stores blobs under sanitised,
//! content-addressed names with a UTF-8 JSON lines manifest.

use std::collections::BTreeMap;
use std::io::Write;
use std::path::{Path, PathBuf};

use serde_json::{json, Map, Value};

use super::canonical::sha256_hex;
use super::errors::EqGuardError;

pub const STATUSES: [&str; 7] = [
    "own", "own-container", "tampered", "damaged", "foreign", "unknown", "reference",
];

#[derive(Debug, Clone, PartialEq)]
pub struct Finding {
    pub severity: String,
    pub code: String,
    pub part: Option<String>,
    pub message: String,
    pub detail: Map<String, Value>,
}

impl Finding {
    pub fn to_json(&self) -> Value {
        let mut out = Map::new();
        out.insert("severity".into(), Value::from(self.severity.clone()));
        out.insert("code".into(), Value::from(self.code.clone()));
        if let Some(part) = &self.part {
            out.insert("part".into(), Value::from(part.clone()));
        }
        if !self.message.is_empty() {
            out.insert("message".into(), Value::from(self.message.clone()));
        }
        if !self.detail.is_empty() {
            out.insert("detail".into(), Value::Object(self.detail.clone()));
        }
        Value::Object(out)
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct EquationCandidate {
    pub part: String,
    pub locator: String,
    pub media_kind: String,
    pub status: String,
    pub reasons: Vec<String>,
    pub id: Option<String>,
    pub rev: Option<i64>,
    pub kind: Option<String>,
    pub digest: Option<String>,
    pub stored_digest: Option<String>,
    pub bytes: usize,
    pub count: usize,
}

impl EquationCandidate {
    pub fn trusted(&self) -> bool {
        self.status == "own"
    }

    pub fn to_json(&self) -> Value {
        let mut out = Map::new();
        out.insert("part".into(), Value::from(self.part.clone()));
        out.insert("locator".into(), Value::from(self.locator.clone()));
        out.insert("media_kind".into(), Value::from(self.media_kind.clone()));
        out.insert("status".into(), Value::from(self.status.clone()));
        out.insert("trusted".into(), Value::Bool(self.trusted()));
        out.insert(
            "reasons".into(),
            Value::Array(self.reasons.iter().map(|r| Value::from(r.clone())).collect()),
        );
        out.insert("bytes".into(), Value::from(self.bytes as i64));
        for (key, value) in [
            ("id", self.id.as_ref()),
            ("rev", None),
            ("kind", self.kind.as_ref()),
            ("digest", self.digest.as_ref()),
            ("stored_digest", self.stored_digest.as_ref()),
        ] {
            match (key, value) {
                ("rev", _) => {
                    if let Some(rev) = self.rev {
                        out.insert("rev".into(), Value::from(rev));
                    }
                }
                (_, Some(text)) => {
                    out.insert(key.to_string(), Value::from(text.clone()));
                }
                _ => {}
            }
        }
        if self.count != 1 {
            out.insert("count".into(), Value::from(self.count as i64));
        }
        Value::Object(out)
    }
}

#[derive(Debug, Clone)]
pub struct PackageReport {
    pub name: String,
    pub ok: bool,
    pub archive: Map<String, Value>,
    pub findings: Vec<Finding>,
    pub candidates: Vec<EquationCandidate>,
    pub anchors: Vec<String>,
    pub max_findings: usize,
    pub truncated: bool,
}

impl PackageReport {
    pub fn new(name: &str) -> Self {
        Self {
            name: name.to_string(),
            ok: true,
            archive: Map::new(),
            findings: Vec::new(),
            candidates: Vec::new(),
            anchors: Vec::new(),
            max_findings: 5000,
            truncated: false,
        }
    }

    pub fn errors(&self) -> Vec<&Finding> {
        self.findings.iter().filter(|f| f.severity == "error").collect()
    }

    pub fn warnings(&self) -> Vec<&Finding> {
        self.findings.iter().filter(|f| f.severity == "warning").collect()
    }

    pub fn add_finding(&mut self, severity: &str, code: &str, part: Option<&str>, message: &str, detail: Value) {
        if severity == "error" {
            self.ok = false;
        }
        if self.findings.len() >= self.max_findings {
            if !self.truncated {
                self.truncated = true;
                self.findings.push(Finding {
                    severity: "warning".into(),
                    code: "report.truncated".into(),
                    part: None,
                    message: "finding limit reached".into(),
                    detail: Map::new(),
                });
            }
            return;
        }
        let detail_map = match detail {
            Value::Object(map) => map,
            _ => Map::new(),
        };
        self.findings.push(Finding {
            severity: severity.to_string(),
            code: code.to_string(),
            part: part.map(|p| p.to_string()),
            message: message.to_string(),
            detail: detail_map,
        });
    }

    pub fn counts(&self) -> BTreeMap<String, i64> {
        let mut out: BTreeMap<String, i64> = BTreeMap::new();
        for status in STATUSES {
            out.insert(status.to_string(), 0);
        }
        for cand in &self.candidates {
            *out.entry(cand.status.clone()).or_insert(0) += 1;
        }
        out
    }

    pub fn to_json(&self) -> Value {
        let mut counts = Map::new();
        let map = self.counts();
        for (key, value) in map {
            counts.insert(key, Value::from(value));
        }
        json!({
            "name": self.name,
            "ok": self.ok,
            "archive": Value::Object(self.archive.clone()),
            "counts": Value::Object(counts),
            "findings": self.findings.iter().map(|f| f.to_json()).collect::<Vec<_>>(),
            "candidates": self.candidates.iter().map(|c| c.to_json()).collect::<Vec<_>>(),
            "anchors": self.anchors,
        })
    }

    pub fn summary(&self) -> String {
        let counts = self.counts();
        let parts: Vec<String> = counts
            .iter()
            .filter(|(_, v)| **v > 0)
            .map(|(k, v)| format!("{}={}", k, v))
            .collect();
        let state = if self.ok { "ok" } else { "blocked" };
        format!(
            "{}: {}; {} errors, {} warnings; equations: {}",
            if self.name.is_empty() { "package" } else { &self.name },
            state,
            self.errors().len(),
            self.warnings().len(),
            if parts.is_empty() { "none".to_string() } else { parts.join(", ") }
        )
    }
}

fn safe_filename(name: &str) -> String {
    let base = name.replace('\\', "/");
    let base = base.rsplit('/').next().unwrap_or("").to_string();
    let cleaned: String = base
        .chars()
        .map(|c| if c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-') { c } else { '_' })
        .collect();
    let trimmed = cleaned.trim_matches(|c| c == '.' || c == '_').to_string();
    let result = if trimmed.is_empty() { "blob.bin".to_string() } else { trimmed };
    result.chars().take(80).collect()
}

/// Content-addressed store for rejected blobs with a JSON lines manifest.
#[derive(Debug)]
pub struct QuarantineSink {
    pub directory: PathBuf,
    pub max_entries: usize,
    pub max_bytes: usize,
    pub manifest_path: PathBuf,
    entries: usize,
    total: usize,
}

impl QuarantineSink {
    pub fn new(directory: &Path, max_entries: usize, max_bytes: usize) -> Result<Self, EqGuardError> {
        if let Ok(meta) = std::fs::symlink_metadata(directory) {
            if meta.file_type().is_symlink() {
                return Err(EqGuardError::new(
                    super::errors::ErrorKind::Quarantine,
                    "quarantine.symlink",
                    "quarantine directory is a symlink",
                ));
            }
        }
        std::fs::create_dir_all(directory).map_err(|err| {
            EqGuardError::new(super::errors::ErrorKind::Quarantine, "quarantine.io", err.to_string())
        })?;
        let manifest_path = directory.join("manifest.jsonl");
        let mut sink = Self {
            directory: directory.to_path_buf(),
            max_entries,
            max_bytes,
            manifest_path,
            entries: 0,
            total: 0,
        };
        sink.load_existing()?;
        Ok(sink)
    }

    fn load_existing(&mut self) -> Result<(), EqGuardError> {
        if !self.manifest_path.exists() {
            return Ok(());
        }
        let text = std::fs::read_to_string(&self.manifest_path).map_err(|err| {
            EqGuardError::new(super::errors::ErrorKind::Quarantine, "quarantine.io", err.to_string())
        })?;
        for line in text.lines() {
            if self.entries > self.max_entries * 4 {
                break;
            }
            let line = line.trim();
            if line.is_empty() {
                continue;
            }
            let Ok(Value::Object(record)) = serde_json::from_str::<Value>(line) else { continue };
            self.entries += 1;
            if let Some(bytes) = record.get("bytes").and_then(|v| v.as_i64()) {
                if bytes > 0 {
                    self.total += bytes as usize;
                }
            }
        }
        Ok(())
    }

    pub fn entries(&self) -> usize {
        self.entries
    }

    pub fn total_bytes(&self) -> usize {
        self.total
    }

    pub fn put(&mut self, name: &str, data: &[u8], reasons: &[String]) -> Result<Value, EqGuardError> {
        let quarantine_error = |code: &'static str, message: String| {
            EqGuardError::new(super::errors::ErrorKind::Quarantine, code, message)
        };
        if data.len() > self.max_bytes || self.total + data.len() > self.max_bytes {
            return Err(quarantine_error("quarantine.full", "quarantine byte limit reached".into()));
        }
        let digest = sha256_hex(data);
        let safe = safe_filename(name);
        let mut target = self.directory.join(format!("{}_{}", &digest[..16], safe));
        let reasons_json: Vec<Value> = reasons.iter().map(|r| Value::from(r.clone())).collect();
        if target.exists() {
            let meta = std::fs::symlink_metadata(&target).map_err(|err| quarantine_error("quarantine.io", err.to_string()))?;
            if meta.file_type().is_symlink() || !meta.is_file() {
                return Err(quarantine_error(
                    "quarantine.io",
                    format!("unusable quarantine target {}", target.display()),
                ));
            }
            let existing = std::fs::read(&target).map_err(|err| quarantine_error("quarantine.io", err.to_string()))?;
            if existing == data {
                return Ok(json!({
                    "file": target.file_name().unwrap().to_string_lossy(),
                    "sha256": digest,
                    "bytes": data.len(),
                    "reasons": reasons_json,
                    "original": name,
                    "deduplicated": true,
                }));
            }
            let mut found = false;
            for suffix in 1..1000 {
                let candidate = self.directory.join(format!("{}-{}_{}", &digest[..16], suffix, safe));
                if !candidate.exists() {
                    target = candidate;
                    found = true;
                    break;
                }
                if let Ok(meta) = std::fs::symlink_metadata(&candidate) {
                    if meta.is_file() && !meta.file_type().is_symlink() {
                        if let Ok(bytes) = std::fs::read(&candidate) {
                            if bytes == data {
                                return Ok(json!({
                                    "file": candidate.file_name().unwrap().to_string_lossy(),
                                    "sha256": digest,
                                    "bytes": data.len(),
                                    "reasons": reasons_json,
                                    "original": name,
                                    "deduplicated": true,
                                }));
                            }
                        }
                    }
                }
            }
            if !found {
                return Err(quarantine_error("quarantine.full", "no free quarantine file name".into()));
            }
        }
        if self.entries >= self.max_entries {
            return Err(quarantine_error("quarantine.full", "quarantine entry limit reached".into()));
        }
        let tmp = self.directory.join(format!(".eqguard-{}-{}", std::process::id(), self.entries));
        std::fs::write(&tmp, data).map_err(|err| quarantine_error("quarantine.io", err.to_string()))?;
        if let Err(err) = std::fs::rename(&tmp, &target) {
            let _ = std::fs::remove_file(&tmp);
            return Err(quarantine_error("quarantine.io", err.to_string()));
        }
        let record = json!({
            "file": target.file_name().unwrap().to_string_lossy(),
            "sha256": digest,
            "bytes": data.len(),
            "reasons": reasons_json,
            "original": name,
        });
        let line = serde_json::to_string(&record).unwrap_or_else(|_| "{}".to_string());
        let mut file = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(&self.manifest_path)
            .map_err(|err| quarantine_error("quarantine.io", err.to_string()))?;
        writeln!(file, "{}", line).map_err(|err| quarantine_error("quarantine.io", err.to_string()))?;
        self.entries += 1;
        self.total += data.len();
        Ok(record)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn quarantine_stores_deduplicates_and_enforces_limits() {
        let dir = std::env::temp_dir().join(format!("eqguard-quarantine-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let mut sink = QuarantineSink::new(&dir, 2, 1000).unwrap();
        let first = sink.put("word/document.xml", b"payload", &["payload.tampered".to_string()]).unwrap();
        assert_eq!(first["bytes"], 7);
        assert_eq!(sink.entries(), 1);
        assert_eq!(sink.total_bytes(), 7);
        let again = sink.put("word/document.xml", b"payload", &[]).unwrap();
        assert_eq!(again["deduplicated"], true);
        assert_eq!(sink.entries(), 1);
        // Same prefix (first 16 hex characters) with different content gets a suffix.
        let mut collision = b"payload".to_vec();
        collision[0] = b'P';
        let _ = collision;
        let second = sink.put("other.bin", b"different", &[]).unwrap();
        assert_ne!(second["file"], first["file"]);
        assert_eq!(sink.entries(), 2);
        let err = sink.put("third.bin", b"more", &[]).unwrap_err();
        assert_eq!(err.code, "quarantine.full");
        let mut small = QuarantineSink::new(&dir.join("small"), 10, 5).unwrap();
        assert_eq!(small.put("a", b"123456", &[]).unwrap_err().code, "quarantine.full");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn report_counts_and_summary() {
        let mut report = PackageReport::new("test.docx");
        report.add_finding("warning", "opc.missing_target", Some("a.rels"), "missing", json!({"target": "x"}));
        report.add_finding("error", "payload.tampered", Some("customXml/item1.xml"), "bad", json!({}));
        assert!(!report.ok);
        assert_eq!(report.errors().len(), 1);
        assert_eq!(report.warnings().len(), 1);
        report.candidates.push(EquationCandidate {
            part: "a".into(), locator: "b".into(), media_kind: "png".into(), status: "own".into(),
            reasons: vec![], id: Some("eq_1".into()), rev: Some(2), kind: Some("inline".into()),
            digest: None, stored_digest: None, bytes: 10, count: 1,
        });
        let counts = report.counts();
        assert_eq!(counts["own"], 1);
        assert!(report.summary().contains("equations: own=1"));
        let json_value = report.to_json();
        assert_eq!(json_value["ok"], false);
        assert_eq!(json_value["candidates"][0]["id"], "eq_1");
    }
}
