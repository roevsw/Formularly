//! DSMT (`Equation.DSMT4`) conversion through `formularly convert to-own`.
//!
//! The sample documents are read from `FORMULARLY_MTEF_SAMPLES` when that
//! directory is present; the tests do nothing when the samples are absent.

use serde_json::Value;
use std::path::{Path, PathBuf};
use std::process::Command;

fn bin() -> &'static str {
    env!("CARGO_BIN_EXE_formularly")
}

fn samples_dir() -> Option<PathBuf> {
    let dir = PathBuf::from(std::env::var("FORMULARLY_MTEF_SAMPLES").ok()?);
    if dir.join("quadratic-inline.docx").is_file() {
        Some(dir)
    } else {
        None
    }
}

fn temp_dir(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("formularly-mtef-test-{}-{name}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).expect("create temp dir");
    dir
}

fn convert(sample: &Path, out: &Path) -> Value {
    let output = Command::new(bin())
        .args([
            "convert",
            "to-own",
            sample.to_str().unwrap(),
            "--out",
            out.to_str().unwrap(),
        ])
        .output()
        .expect("run formularly");
    assert!(
        output.status.success(),
        "convert failed: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    serde_json::from_slice(&output.stdout).expect("json report")
}

#[test]
fn converts_mtef_equation_in_word_document() {
    let Some(samples) = samples_dir() else { return };
    let dir = temp_dir("docx");
    let sample = samples.join("quadratic-inline.docx");
    let out = dir.join("own.docx");
    let report = convert(&sample, &out);
    assert_eq!(report["ok"], true, "{report}");
    assert_eq!(report["converted"], 1);
    let equation = &report["equations"][0];
    assert_eq!(equation["source"], "mtef");
    assert_eq!(equation["kind"], "inline");
    assert!(equation["latex"].as_str().unwrap().contains("\\frac"));
    let bytes = std::fs::read(&out).unwrap();
    let text = String::from_utf8_lossy(&bytes);
    assert!(!text.contains("Equation.DSMT4"));
    let scan = formularly_ooxml::scan::scan_package(&bytes).expect("scan");
    assert_eq!(scan.own.len(), 1);
    assert!(scan
        .own
        .iter()
        .all(|entry| entry.embedding_part.as_deref().map(|p| p.contains("eqe_")).unwrap_or(false)));
    assert!(report["removed_parts"]
        .as_array()
        .unwrap()
        .iter()
        .any(|part| part.as_str().unwrap().contains("oleObject1.bin")));
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn converts_mtef_equation_in_presentation() {
    let Some(samples) = samples_dir() else { return };
    let dir = temp_dir("pptx");
    let sample = samples.join("quadratic-slide.pptx");
    let out = dir.join("own.pptx");
    let report = convert(&sample, &out);
    assert_eq!(report["ok"], true, "{report}");
    assert_eq!(report["converted"], 1);
    let equation = &report["equations"][0];
    assert_eq!(equation["source"], "mtef");
    assert!(equation["latex"].as_str().unwrap().contains("\\frac"));
    let bytes = std::fs::read(&out).unwrap();
    let scan = formularly_ooxml::scan::scan_package(&bytes).expect("scan");
    assert_eq!(scan.own.len(), 1);
    assert_eq!(scan.own[0].prog_id, "Formularly.Equation");
    assert!(scan.own[0].embedding_part.as_deref().unwrap_or("").ends_with(".bin"));
    let _ = std::fs::remove_dir_all(&dir);
}
