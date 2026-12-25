//! MTEF conversion through the embedded engine host API.
//!
//! The synthetic cases always run.  The stored reference documents
//! (`quadratic-inline.docx`, `quadratic-slide.pptx`, `blank-equation.docx`)
//! are read from `FORMULARLY_MTEF_SAMPLES` or from a `reference-word-samples`
//! directory in the repository; the document cases skip when the sample
//! documents are not available.

use base64::Engine as _;
use formularly_js::JsEngine;
use serde_json::{json, Value};
use std::io::Read;
use std::path::{Path, PathBuf};

const QUADRATIC_LATEX: &str = r"x=\frac{-b\pm \sqrt{b^{2}-4ac}}{2a}";
const FIXED_ID: &str = "eq_0123456789AB";
const FIXED_NOW: &str = "2026-01-02T03:04:05Z";

fn b64(bytes: &[u8]) -> String {
    base64::engine::general_purpose::STANDARD.encode(bytes)
}

fn samples_dir() -> Option<PathBuf> {
    if let Ok(dir) = std::env::var("FORMULARLY_MTEF_SAMPLES") {
        let path = PathBuf::from(dir);
        if path.join("quadratic-inline.docx").is_file() {
            return Some(path);
        }
    }
    let manifest = Path::new(env!("CARGO_MANIFEST_DIR"));
    let candidates = [
        manifest.join("../../../tests/fixtures/mtef"),
        manifest.join("../../../reference-word-samples"),
    ];
    candidates
        .into_iter()
        .find(|dir| dir.join("quadratic-inline.docx").is_file())
}

fn read_zip_entry(path: &Path, name: &str) -> Option<Vec<u8>> {
    let file = std::fs::File::open(path).ok()?;
    let mut archive = zip::ZipArchive::new(file).ok()?;
    let mut entry = archive.by_name(name).ok()?;
    let mut data = Vec::new();
    entry.read_to_end(&mut data).ok()?;
    Some(data)
}

/// The 28-byte `Equation Native` header followed by the MTEF records.
fn equation_native_stream(ole: &[u8]) -> Vec<u8> {
    let compound = formularly_ole::read_cfb(ole).expect("compound file");
    compound.read_stream("Equation Native").expect("Equation Native stream")
}

/// The MTEF payload inside an `Equation Native` stream.
fn mtef_payload(native: &[u8]) -> Vec<u8> {
    if native.len() >= 28 && u16::from_le_bytes([native[0], native[1]]) == 28 {
        let size = u32::from_le_bytes([native[8], native[9], native[10], native[11]]) as usize;
        native[28..28 + size].to_vec()
    } else {
        native.to_vec()
    }
}

fn minimal_mtef_x() -> Vec<u8> {
    let mut bytes = vec![5, 1, 0, 6, 7];
    bytes.extend_from_slice(b"DSMT6\0");
    bytes.push(0); // options: display
    bytes.extend_from_slice(&[1, 0]); // LINE record, no options
    bytes.extend_from_slice(&[2, 0, 131, 0x78, 0]); // CHAR record: typeface 3, mtcode 'x'
    bytes.extend_from_slice(&[0, 0]); // end of LINE items, end of records
    bytes
}

#[test]
fn bundle_exposes_mtef_methods() {
    let engine = JsEngine::new().expect("engine");
    let health = engine.health().unwrap();
    for method in [
        "mtefParse",
        "mtefToAst",
        "mtefToLatex",
        "mtefExtractFromWmf",
        "mtefConvertObject",
        "mtefScanPackage",
        "mtefConvertPackage",
    ] {
        assert!(health.has_method(method), "missing method {method}");
    }
    let mtef = minimal_mtef_x();
    assert_eq!(engine.mtef_to_latex(&mtef, &json!({})).unwrap(), "x");
    let ast = engine.mtef_to_ast(&mtef, &json!({})).unwrap();
    assert_eq!(ast["type"], "math");
    let meta = engine.mtef_parse(&mtef).unwrap();
    assert_eq!(meta["header"]["applicationKey"], "DSMT6");
    assert_eq!(meta["header"]["version"], 5);
    assert!(meta["recordCount"].as_u64().unwrap() >= 1);
}

#[test]
fn reads_mtef_from_equation_native_and_wmf_in_word_sample() {
    let Some(dir) = samples_dir() else {
        eprintln!("Reference sample documents are not available; skipping");
        return;
    };
    let engine = JsEngine::new().expect("engine");
    let docx = dir.join("quadratic-inline.docx");
    let ole = read_zip_entry(&docx, "word/embeddings/oleObject1.bin").expect("oleObject1.bin");
    let wmf = read_zip_entry(&docx, "word/media/image1.wmf").expect("image1.wmf");

    let native = equation_native_stream(&ole);
    let mtef = mtef_payload(&native);
    let meta = engine.mtef_parse(&native).unwrap();
    assert_eq!(meta["header"]["applicationKey"], "DSMT6");
    assert_eq!(meta["header"]["inline"], true);
    assert_eq!(engine.mtef_to_latex(&native, &json!({})).unwrap(), QUADRATIC_LATEX);
    assert_eq!(engine.mtef_to_latex(&mtef, &json!({})).unwrap(), QUADRATIC_LATEX);

    let from_wmf = engine.mtef_extract_from_wmf(&wmf).unwrap().expect("AppsMFCC copy");
    assert_eq!(from_wmf, mtef);
    assert_eq!(engine.mtef_to_latex(&from_wmf, &json!({})).unwrap(), QUADRATIC_LATEX);
}

#[test]
fn converts_word_sample_object_to_own_payload() {
    let Some(dir) = samples_dir() else {
        eprintln!("Reference sample documents are not available; skipping");
        return;
    };
    let engine = JsEngine::new().expect("engine");
    let docx = dir.join("quadratic-inline.docx");
    let ole = read_zip_entry(&docx, "word/embeddings/oleObject1.bin").expect("oleObject1.bin");
    let wmf = read_zip_entry(&docx, "word/media/image1.wmf").expect("image1.wmf");
    let carrier = json!({
        "oleBase64": b64(&ole),
        "wmfBase64": b64(&wmf),
        "progId": "Equation.DSMT4",
    });
    let object = engine
        .mtef_convert_object(
            &carrier,
            &json!({ "id": FIXED_ID, "now": FIXED_NOW, "rev": 1 }),
        )
        .unwrap();
    assert_eq!(object["format"], "formularly-equation");
    assert_eq!(object["version"], 1);
    assert_eq!(object["id"], FIXED_ID);
    assert_eq!(object["rev"], 1);
    assert_eq!(object["kind"], "inline");
    assert_eq!(object["latex"], QUADRATIC_LATEX);
    assert_eq!(object["source"], "import");
    assert_eq!(object["extra"]["mtef"]["format"], "mtef");
    assert_eq!(object["extra"]["mtef"]["source"], "equation-native");
    assert_eq!(object["extra"]["mtef"]["progId"], "Equation.DSMT4");
    assert_eq!(object["extra"]["mtef"]["baseline16ths"], 192);
    assert_eq!(object["extra"]["mtef"]["widthPt"], 96);
    assert_eq!(object["extra"]["mtef"]["heightPt"], 35);
    assert_eq!(object["metadata"]["convertedFrom"], "mtef");
    let canonical = engine.canonical_json(&object).unwrap();
    let verified = engine.verify_equation_object(&canonical, &json!({})).unwrap();
    assert_eq!(verified["ok"], true, "{verified}");
}

#[test]
fn converts_powerpoint_sample_object_to_own_payload() {
    let Some(dir) = samples_dir() else {
        eprintln!("Reference sample documents are not available; skipping");
        return;
    };
    let engine = JsEngine::new().expect("engine");
    let pptx = dir.join("quadratic-slide.pptx");
    let ole = read_zip_entry(&pptx, "ppt/embeddings/oleObject1.bin").expect("oleObject1.bin");
    let wmf = read_zip_entry(&pptx, "ppt/media/image1.wmf").expect("image1.wmf");
    let carrier = json!({
        "oleBase64": b64(&ole),
        "wmfBase64": b64(&wmf),
        "progId": "Equation.DSMT4",
    });
    let object = engine
        .mtef_convert_object(
            &carrier,
            &json!({ "id": FIXED_ID, "now": FIXED_NOW, "kind": "display" }),
        )
        .unwrap();
    assert_eq!(object["latex"], QUADRATIC_LATEX);
    assert_eq!(object["kind"], "display");
    assert_eq!(object["extra"]["mtef"]["baseline16ths"], 192);
    assert_eq!(object["extra"]["mtef"]["widthPt"], 96);
    assert_eq!(object["extra"]["mtef"]["heightPt"], 35);
}

#[test]
fn converts_blank_sample_to_empty_display_payload() {
    let Some(dir) = samples_dir() else {
        eprintln!("Reference sample documents are not available; skipping");
        return;
    };
    let engine = JsEngine::new().expect("engine");
    let docx = dir.join("blank-equation.docx");
    let ole = read_zip_entry(&docx, "word/embeddings/oleObject1.bin").expect("oleObject1.bin");
    let wmf = read_zip_entry(&docx, "word/media/image1.wmf").expect("image1.wmf");
    let carrier = json!({
        "oleBase64": b64(&ole),
        "wmfBase64": b64(&wmf),
        "progId": "Equation.DSMT4",
    });
    let object = engine
        .mtef_convert_object(&carrier, &json!({ "id": FIXED_ID, "now": FIXED_NOW }))
        .unwrap();
    assert_eq!(object["latex"], "");
    assert_eq!(object["kind"], "display");
    assert_eq!(object["extra"]["mtef"]["baseline16ths"], 32);
    assert_eq!(object["extra"]["mtef"]["widthPt"], 9);
    assert_eq!(object["extra"]["mtef"]["heightPt"], 14);
}

#[test]
fn scans_and_converts_word_sample_package_entries() {
    let Some(dir) = samples_dir() else {
        eprintln!("Reference sample documents are not available; skipping");
        return;
    };
    let engine = JsEngine::new().expect("engine");
    let docx = dir.join("quadratic-inline.docx");
    let mut entries = serde_json::Map::new();
    for name in [
        "word/document.xml",
        "word/_rels/document.xml.rels",
        "word/embeddings/oleObject1.bin",
        "word/media/image1.wmf",
    ] {
        let data = read_zip_entry(&docx, name).unwrap_or_else(|| panic!("missing {name}"));
        entries.insert(name.to_string(), Value::String(b64(&data)));
    }
    let entries = Value::Object(entries);
    let found = engine.mtef_scan_package(&entries).unwrap();
    let items = found.as_array().expect("scan array");
    assert_eq!(items.len(), 1);
    assert_eq!(items[0]["progId"], "Equation.DSMT4");
    assert_eq!(items[0]["olePart"], "word/embeddings/oleObject1.bin");
    assert_eq!(items[0]["imagePart"], "word/media/image1.wmf");
    assert_eq!(items[0]["positionHalfPoints"], -24);

    let converted = engine
        .mtef_convert_package(&entries, &json!({ "id": FIXED_ID, "now": FIXED_NOW }))
        .unwrap();
    assert_eq!(converted["converted"], 1);
    assert_eq!(converted["skipped"].as_array().unwrap().len(), 0);
    let equation = &converted["equations"][0];
    assert_eq!(equation["id"], FIXED_ID);
    assert_eq!(equation["latex"], QUADRATIC_LATEX);
    assert_eq!(equation["kind"], "inline");
    assert_eq!(equation["baseline16ths"], 192);
    assert_eq!(equation["widthPt"], 96);
    assert_eq!(equation["heightPt"], 35);
    assert_eq!(equation["object"]["latex"], QUADRATIC_LATEX);
}
