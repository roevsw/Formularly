//! In-place conversion of legacy equations in existing `.docx` documents.

use formularly_core::engine::{CoreError, MathEngine, Result as CoreResult};
use formularly_ooxml::cfb::read_cfb;
use formularly_ooxml::docx::{convert_in_place, InPlaceOptions};
use formularly_ooxml::opc::Package;
use formularly_ooxml::scan::OLE_STREAM_NAME;
use formularly_ooxml::store::parse_store_payloads;
use formularly_ooxml::{canonical, scan};
use serde_json::{json, Value};

/// Minimal engine double: every equation renders as a fixed 12pt rectangle.
struct StubEngine;

const STUB_SVG: &str = r##"<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" data-px-per-em="16"><rect x="0" y="0" width="16" height="16" fill="#111827"/></svg>"##;

impl MathEngine for StubEngine {
    fn parse_latex(&self, _latex: &str) -> CoreResult<Value> {
        Err(CoreError::new("parse_latex is not part of this test"))
    }
    fn to_latex(&self, _ast: &Value) -> CoreResult<String> {
        Err(CoreError::new("to_latex is not part of this test"))
    }
    fn normalize_ast(&self, ast: &Value) -> CoreResult<Value> {
        Ok(ast.clone())
    }
    fn render_svg(&self, _ast: &Value, _opts: &Value) -> CoreResult<Value> {
        Ok(json!({
            "svg": STUB_SVG,
            "width": 1.0,
            "height": 1.0,
            "depth": 0.25,
        }))
    }
    fn layout(&self, _ast: &Value, _opts: &Value) -> CoreResult<Value> {
        Err(CoreError::new("layout is not part of this test"))
    }
    fn omml_to_ast(&self, _omml: &str) -> CoreResult<Value> {
        Err(CoreError::new("omml_to_ast is not part of this test"))
    }
    fn ast_to_omml(&self, _ast: &Value, _display: bool) -> CoreResult<Value> {
        Err(CoreError::new("ast_to_omml is not part of this test"))
    }
    fn evaluate(&self, _expr: &str) -> CoreResult<Value> {
        Err(CoreError::new("evaluate is not part of this test"))
    }
    fn chemistry(&self, _action: &str, _args: &Value) -> CoreResult<Value> {
        Err(CoreError::new("chemistry is not part of this test"))
    }
    fn linear_text(&self, _ast: &Value) -> CoreResult<String> {
        Err(CoreError::new("linear_text is not part of this test"))
    }
    fn engine_version(&self) -> CoreResult<String> {
        Ok("test".to_string())
    }
}

fn fixture(name: &str) -> Vec<u8> {
    std::fs::read(format!("{}/tests/fixtures/{}", env!("CARGO_MANIFEST_DIR"), name)).unwrap()
}

fn options() -> InPlaceOptions {
    InPlaceOptions {
        timestamp: Some("2026-01-01T00:00:00Z".to_string()),
        ..InPlaceOptions::default()
    }
}

fn store_payloads(package: &Package) -> Vec<Value> {
    let mut payloads = Vec::new();
    for name in package.names() {
        if name.starts_with("customXml/item")
            && name.ends_with(".xml")
            && !name.contains("Props")
            && !name.contains("/_rels/")
        {
            if let Some(text) = package.get_str(name) {
                if text.contains("<feq:equations") {
                    payloads.extend(parse_store_payloads(&text));
                }
            }
        }
    }
    payloads
}

fn assert_converted_package(bytes: &[u8], expected: usize) -> (Package, String, Vec<Value>) {
    let package = Package::from_bytes(bytes).unwrap();
    let document = package.get_str("word/document.xml").unwrap().to_string();
    assert_eq!(document.matches("<w:object").count(), expected);
    assert_eq!(document.matches("ProgID=\"Formularly.Equation\"").count(), expected);
    assert!(!document.contains("<m:oMath"));
    assert!(!document.contains("<w:sdt"));
    assert!(!document.contains("sdtLocked"));
    assert!(!document.contains("meq:"));
    let content_types = package.get_str("[Content_Types].xml").unwrap();
    assert!(content_types.to_ascii_lowercase().contains("oleobject"));
    assert!(content_types.to_ascii_lowercase().contains("emf"));
    assert!(package.get_str("word/settings.xml").unwrap().contains("compatibilityMode"));

    let names = package.names().to_vec();
    assert!(names.iter().all(|n| !n.ends_with(".png") && !n.ends_with(".svg")), "legacy pictures removed: {names:?}");
    let emf_parts: Vec<&String> = names.iter().filter(|n| n.starts_with("word/media/") && n.ends_with(".emf")).collect();
    assert_eq!(emf_parts.len(), expected, "EMF media parts: {emf_parts:?}");
    for part in &emf_parts {
        let data = package.get(part).unwrap();
        assert_eq!(&data[0..4], &1u32.to_le_bytes(), "{part}");
        assert_eq!(&data[40..44], b" EMF", "{part}");
    }
    let embeddings: Vec<&String> = names.iter().filter(|n| n.starts_with("word/embeddings/") && n.ends_with(".bin")).collect();
    assert_eq!(embeddings.len(), expected, "OLE embeddings: {embeddings:?}");
    for part in &embeddings {
        let cfb = read_cfb(package.get(part).unwrap()).unwrap();
        let stream = cfb.stream(OLE_STREAM_NAME).expect("Formularly Equation stream");
        let payload: Value = serde_json::from_slice(stream).unwrap();
        assert!(payload["id"].as_str().unwrap().starts_with("eq_"));
    }

    let payloads = store_payloads(&package);
    assert_eq!(payloads.len(), expected, "store payloads");
    for payload in &payloads {
        assert_eq!(payload["format"], "formularly-equation");
        assert_eq!(payload["version"], 1);
        assert_eq!(payload["source"], "legacy-omml");
        assert!(payload["render"]["width_pt"].as_f64().unwrap() > 0.0);
        assert!(payload["render"]["height_pt"].as_f64().unwrap() > 0.0);
        assert!(payload["render"]["depth_pt"].as_f64().unwrap() > 0.0);
        assert!(canonical::verify_payload_hashes(payload).is_empty(), "{:?}", canonical::verify_payload_hashes(payload));
    }
    let report = scan::scan_package(bytes).unwrap();
    assert_eq!(report.own_count, expected);
    assert_eq!(report.legacy_count, 0);
    assert!(report.own.iter().all(|o| o.payload_valid), "{:?}", report.own.iter().map(|o| (&o.eq_id, &o.payload_issues)).collect::<Vec<_>>());
    (package, document, payloads)
}

#[test]
fn converts_legacy_omml_samples_in_place() {
    let input = fixture("legacy-omml.docx");
    let result = convert_in_place(&input, &StubEngine, &options()).expect("conversion");
    assert_eq!(result.report.converted, 5);
    assert!(result.report.warnings.is_empty(), "{:?}", result.report.warnings);
    let ids: Vec<&str> = result.report.equations.iter().map(|e| e.id.as_str()).collect();
    for expected in [
        "eq_231E2P3MQE12",
        "eq_MPAVWF2SZ3CW",
        "eq_NFVEZ9KG1D22",
        "eq_REJY7PG2YEYB",
        "eq_S9YAXP4K3B23",
    ] {
        assert!(ids.contains(&expected), "id preserved: {expected} ({ids:?})");
    }
    let numbered = result.report.equations.iter().find(|e| e.id == "eq_S9YAXP4K3B23").unwrap();
    assert_eq!(numbered.kind, "display");
    assert!(numbered.numbered);

    let (_package, document, payloads) = assert_converted_package(&result.bytes, 5);
    assert!(document.contains("SEQ"));
    assert!(document.contains("<w:tab w:val=\"center\""));
    assert!(document.contains("meqnum_S9YAXP4K3B23"));
    assert!(document.contains("<w:jc w:val=\"center\""));

    // Mathematical structure survives the conversion.
    let integral = payloads.iter().find(|p| p["latex"].as_str().unwrap().contains("\\int")).unwrap();
    let latex = integral["latex"].as_str().unwrap();
    assert!(latex.contains("dx="), "{latex}");
    assert!(!latex.contains("{e^{-x^{2}}"), "{latex}");
    let children = integral["ast"]["children"].as_array().unwrap();
    assert_eq!(children[0]["template"], "nary");
    let body = children[0]["slots"][0].as_array().unwrap();
    assert!(!body.iter().any(|n| n["value"] == "="), "no '=' inside the operator body: {body:?}");
    assert!(children.iter().any(|n| n["value"] == "="), "relation at top level");

    let det = payloads.iter().find(|p| p["latex"].as_str().unwrap().contains("det")).unwrap();
    let det_latex = det["latex"].as_str().unwrap();
    assert!(det_latex.contains("\\det(A)=0"), "{det_latex}");
    assert!(!det_latex.contains("\\mathrm{det}{(}"), "{det_latex}");

    let chem = payloads.iter().find(|p| p["latex"].as_str().unwrap().contains("\\ce{")).unwrap();
    let chem_latex = chem["latex"].as_str().unwrap();
    assert_eq!(chem_latex, "\\ce{2H_{2} + O_{2} ->[ignition] 2H_{2}O}");
    assert!(chem["ast"]["children"]
        .as_array()
        .unwrap()
        .iter()
        .any(|n| n["template"] == "chem-equation"));

    // Deterministic output and a no-op second pass.
    let again = convert_in_place(&input, &StubEngine, &options()).unwrap();
    assert_eq!(again.bytes, result.bytes);
    let second = convert_in_place(&result.bytes, &StubEngine, &options()).unwrap();
    assert_eq!(second.report.converted, 0);
    assert!(second.report.warnings.is_empty());
    assert_eq!(second.bytes, result.bytes);
}

#[test]
fn inline_equation_run_is_lowered_to_the_baseline() {
    let source = fixture("legacy-omml.docx");
    let mut package = Package::from_bytes(&source).unwrap();
    let document = package.get_str("word/document.xml").unwrap().to_string();
    let tag_pos = document.find("meq:eq_NFVEZ9KG1D22").unwrap();
    let sdt_start = document[..tag_pos].rfind("<w:sdt>").unwrap();
    let sdt_end = document[tag_pos..].find("</w:sdt>").unwrap() + tag_pos + "</w:sdt>".len();
    let block = &document[sdt_start..sdt_end];
    let para_start = block.find("<m:oMathPara>").unwrap();
    let para_end = block.find("</m:oMathPara>").unwrap() + "</m:oMathPara>".len();
    let omath_start = block[para_start..para_end].find("<m:oMath>").unwrap() + para_start;
    let omath_end = block[para_start..para_end].rfind("</m:oMath>").unwrap() + para_start + "</m:oMath>".len();
    let omath = &block[omath_start..omath_end];
    let replacement = format!(
        "<w:sdt><w:sdtPr><w:alias w:val=\"Equation\"/><w:tag w:val=\"meq:eq_NFVEZ9KG1D22\"/><w:id w:val=\"2\"/><w:lock w:val=\"sdtLocked\"/></w:sdtPr><w:sdtContent><w:p><w:r><w:t xml:space=\"preserve\">The integral </w:t></w:r>{omath}<w:r><w:t xml:space=\"preserve\"> equals the Gaussian value.</w:t></w:r></w:p></w:sdtContent></w:sdt>"
    );
    let updated = format!("{}{}{}", &document[..sdt_start], replacement, &document[sdt_end..]);
    package.set("word/document.xml", updated.into_bytes());
    let input = package.to_bytes().unwrap();

    let result = convert_in_place(&input, &StubEngine, &options()).unwrap();
    assert_eq!(result.report.converted, 5);
    let inline = result.report.equations.iter().find(|e| e.id == "eq_NFVEZ9KG1D22").unwrap();
    assert_eq!(inline.kind, "inline");
    assert!(!inline.numbered);
    let (_package, document, payloads) = assert_converted_package(&result.bytes, 5);
    let payload = payloads.iter().find(|p| p["id"] == "eq_NFVEZ9KG1D22").unwrap();
    assert_eq!(payload["kind"], "inline");
    let baseline = payload["render"]["baseline_half_points"].as_i64().unwrap();
    assert!(baseline < 0);
    assert!(document.contains(&format!("<w:position w:val=\"{baseline}\"/>")));
    let before = document.find("The integral ").unwrap();
    let object = document.find("eq_NFVEZ9KG1D22").unwrap();
    let after = document.find(" equals the Gaussian value.").unwrap();
    assert!(before < object && object < after);
    let sentence_start = document[..before].rfind("<w:p>").unwrap();
    let sentence_end = document[after..].find("</w:p>").unwrap() + after;
    assert!(!document[sentence_start..sentence_end].contains("w:jc"));
}
