//! In-place conversion of legacy equations in `.docx` documents to
//! Formularly's own OLE equation objects.

use std::path::{Path, PathBuf};
use std::process::Command;

use formularly_ooxml::cfb::read_cfb;
use formularly_ooxml::opc::Package;
use formularly_ooxml::scan::{scan_package, OLE_STREAM_NAME};
use formularly_ooxml::store::parse_store_payloads;
use serde_json::Value;

fn bin() -> &'static str {
    env!("CARGO_BIN_EXE_formularly")
}

fn fixture(name: &str) -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures").join(name)
}

fn temp_dir(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!(
        "formularly-convert-own-{name}-{}-{}",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos()
    ));
    std::fs::create_dir_all(&dir).unwrap();
    dir
}

fn run_in(dir: &Path, args: &[&str]) -> std::process::Output {
    Command::new(bin())
        .args(args)
        .current_dir(dir)
        .output()
        .expect("run formularly")
}

fn stdout_json(output: &std::process::Output) -> Value {
    serde_json::from_slice(&output.stdout).unwrap_or_else(|error| {
        panic!(
            "stdout is not JSON: {error}\nstdout: {}\nstderr: {}",
            String::from_utf8_lossy(&output.stdout),
            String::from_utf8_lossy(&output.stderr)
        )
    })
}

struct OwnDocx {
    package: Package,
    document: String,
    payloads: Vec<Value>,
}

fn open_docx(bytes: &[u8]) -> OwnDocx {
    let package = Package::from_bytes(bytes).expect("docx package");
    let document = package.get_str("word/document.xml").unwrap_or_default().to_string();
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
    OwnDocx { package, document, payloads }
}

fn assert_emf(bytes: &[u8], what: &str) {
    assert!(bytes.len() >= 44, "{what}: EMF too short");
    assert_eq!(&bytes[0..4], &1u32.to_le_bytes(), "{what}: EMF record type");
    assert_eq!(&bytes[40..44], b" EMF", "{what}: EMF signature");
}

/// Check the own-equation package criteria for a converted `.docx`.
fn assert_own_docx(bytes: &[u8], expected: usize, expect_numbered: bool) -> OwnDocx {
    let doc = open_docx(bytes);
    let objects = doc.document.matches("<w:object").count();
    assert_eq!(objects, expected, "w:object count");
    assert_eq!(
        doc.document.matches("ProgID=\"Formularly.Equation\"").count(),
        expected,
        "every OLE object carries the Formularly class"
    );
    assert_eq!(doc.document.matches("<o:OLEObject").count(), expected, "OLEObject elements");
    assert!(!doc.document.contains("<m:oMath"), "no OMML left in document.xml");
    assert!(!doc.document.contains("m:oMathPara"), "no OMML paragraph left");
    assert!(!doc.document.contains("<w:sdt"), "no content controls left around equations");
    assert!(!doc.document.contains("sdtLocked"), "no locked content controls left");
    assert!(!doc.document.contains("meq:"), "no legacy meq: tags left");
    assert!(!doc.document.contains("feq:v1:"), "no legacy feq: tags left");
    assert!(
        !bytes.windows(b"<meq:equations".len()).any(|w| w == b"<meq:equations"),
        "no legacy meq store part left"
    );
    let content_types = doc.package.get_str("[Content_Types].xml").unwrap_or_default();
    assert!(content_types.to_ascii_lowercase().contains("oleobject"), "oleObject content type");
    assert!(content_types.to_ascii_lowercase().contains("emf"), "EMF content type");
    let settings = doc.package.get_str("word/settings.xml").unwrap_or_default();
    assert!(settings.contains("compatibilityMode"), "compatibility mode 15");

    let names = doc.package.names().to_vec();
    let mut emf_count = 0usize;
    let mut embedding_count = 0usize;
    for name in &names {
        if name.starts_with("word/media/") {
            let data = doc.package.get(name).unwrap();
            if name.ends_with(".emf") {
                assert_emf(data, name);
                emf_count += 1;
            } else if name.ends_with(".png") || name.ends_with(".svg") || name.ends_with(".wmf") {
                panic!("legacy picture part left behind: {name}");
            }
        }
        if name.starts_with("word/embeddings/") && name.ends_with(".bin") {
            let data = doc.package.get(name).unwrap();
            let cfb = read_cfb(data).unwrap_or_else(|e| panic!("{name}: {e}"));
            assert_eq!(cfb.clsid_string(), "{14209B92-0A1B-571E-AF61-84383679BB38}", "{name}");
            let stream = cfb.stream(OLE_STREAM_NAME).expect("Formularly Equation stream");
            let payload: Value = serde_json::from_slice(stream).expect("OLE payload JSON");
            assert!(payload.get("id").and_then(Value::as_str).unwrap().starts_with("eq_"));
            embedding_count += 1;
        }
    }
    assert!(emf_count >= expected, "EMF media for every equation ({emf_count} < {expected})");
    assert!(embedding_count >= expected, "OLE embeddings for every equation");

    assert_eq!(doc.payloads.len(), expected, "store payload count: {}", doc.payloads.len());
    for payload in &doc.payloads {
        assert_eq!(payload["format"], "formularly-equation");
        assert_eq!(payload["version"], 1);
        assert_eq!(payload["source"], payload["source"].as_str().unwrap());
        assert!(payload["ast"].is_object());
        assert!(payload["render"].is_object(), "payload render record");
        assert!(payload["render"]["width_pt"].as_f64().unwrap() > 0.0);
        assert!(payload["render"]["height_pt"].as_f64().unwrap() > 0.0);
        let issues = formularly_ooxml::canonical::verify_payload_hashes(payload);
        assert!(issues.is_empty(), "payload hashes: {issues:?}");
        let structural = formularly_ooxml::object::validate_payload(payload);
        assert!(
            structural.iter().all(|item| !item.is_error()),
            "payload validation: {structural:?}"
        );
        let strict = formularly_core::model::validate_payload(payload, true, None);
        assert!(strict.ok(), "strict payload validation: {:?}", strict.errors);
        let canonical = formularly_ooxml::canonical::canonical_json(payload);
        assert_eq!(formularly_ooxml::canonical::canonical_json(&serde_json::from_str::<Value>(&canonical).unwrap()), canonical);
        let id = payload["id"].as_str().unwrap();
        assert!(
            names.iter().any(|n| n.ends_with(&format!("eqe_{id}.emf"))),
            "EMF part for {id}"
        );
        assert!(
            names.iter().any(|n| n.ends_with(&format!("eqe_{id}.bin"))),
            "embedding part for {id}"
        );
        let emf_part = names.iter().find(|n| n.ends_with(&format!("eqe_{id}.emf"))).unwrap();
        let emf_bytes = doc.package.get(emf_part).unwrap();
        assert!(
            emf_bytes.windows(id.len()).any(|w| w == id.as_bytes()),
            "EMF comment carries the equation payload ({emf_part})"
        );
    }
    let report = scan_package(bytes).expect("scan converted document");
    assert_eq!(report.format, "docx");
    assert_eq!(report.own_count, expected, "scan finds own objects");
    assert_eq!(report.legacy_count, 0, "scan finds no legacy equations");
    assert!(report.own.iter().all(|o| o.payload_valid), "scan payload validity: {:?}", report.own.iter().map(|o| (&o.eq_id, &o.payload_issues)).collect::<Vec<_>>());

    if expect_numbered {
        assert!(doc.document.contains("SEQ"), "numbered display equation keeps its SEQ field");
        assert!(doc.document.contains("<w:tab "), "numbered display equation keeps its tab stops");
    }
    if doc.payloads.iter().any(|p| p["kind"] == "inline") {
        assert!(doc.document.contains("<w:position w:val=\"-"), "inline equation carries w:position");
    } else {
        assert!(doc.document.contains("<w:jc w:val=\"center\""), "display equations are centred");
    }
    doc
}

fn latex_of<'a>(payloads: &'a [Value], needle: &str) -> &'a Value {
    payloads
        .iter()
        .find(|p| p["latex"].as_str().unwrap_or("").contains(needle))
        .unwrap_or_else(|| panic!("no payload whose latex contains {needle:?}"))
}

fn assert_math_structure(payloads: &[Value], det_uses_command: bool) {
    // Integral: the right-hand side is outside the operator body.
    let integral = latex_of(payloads, "\\int");
    let latex = integral["latex"].as_str().unwrap();
    assert!(latex.starts_with("\\int_"), "integral latex: {latex}");
    assert!(latex.contains("dx="), "relation stays outside the integral body: {latex}");
    assert!(!latex.contains("{e^{-x^{2}}"), "no braced operator body: {latex}");
    let children = integral["ast"]["children"].as_array().unwrap();
    assert_eq!(children[0]["template"], "nary", "leading n-ary template");
    let body = children[0]["slots"][0].as_array().unwrap();
    assert!(
        !body.iter().any(|n| n["value"] == "=" || n["text"] == "="),
        "no '=' inside the integral body: {body:?}"
    );
    assert!(
        children.iter().any(|n| n["value"] == "=" || n["text"] == "="),
        "relation present at top level"
    );

    // Determinant: a function name, never \mathrm{det}{(}.
    let det = latex_of(payloads, "det");
    let det_latex = det["latex"].as_str().unwrap();
    assert!(det_latex.contains("=0"), "determinant relation: {det_latex}");
    assert!(!det_latex.contains("\\mathrm{det}{(}"), "det grouping: {det_latex}");
    if det_uses_command {
        assert!(det_latex.contains("\\det(A)=0"), "determinant command: {det_latex}");
    } else {
        assert!(
            det_latex.contains("\\det(A)") || det_latex.contains("\\text{det}(A)"),
            "determinant command: {det_latex}"
        );
    }

    // Chemistry stays chemistry.
    let chem = latex_of(payloads, "\\ce{");
    let chem_latex = chem["latex"].as_str().unwrap();
    assert!(chem_latex.starts_with("\\ce{"), "chemistry latex: {chem_latex}");
    assert!(chem_latex.contains("->[ignition]"), "reaction arrow label: {chem_latex}");
    let chem_children = chem["ast"]["children"].as_array().unwrap();
    assert!(
        chem_children.iter().any(|n| n["template"] == "chem-equation"),
        "chemistry template node"
    );
}

#[test]
fn omml_docx_from_export_converts_to_own_equations() {
    let dir = temp_dir("export-omml");
    let latex_integral = r"\int_{-\infty}^{\infty} e^{-x^2}\,dx = \sqrt{\pi}";
    let latex_det = r"\det(A)=0";
    let latex_chem = r"\ce{2H2 + O2 ->[ignition] 2H2O}";
    let output = run_in(
        &dir,
        &[
            "export", "--format", "docx", "--latex", latex_integral, "--latex", latex_det, "--latex",
            latex_chem, "--word-equations", "--out", "word.docx",
        ],
    );
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["validation"]["omml_count"], 3);
    let word = std::fs::read(dir.join("word.docx")).unwrap();
    let word_pkg = Package::from_bytes(&word).unwrap();
    assert!(word_pkg.get_str("word/document.xml").unwrap().contains("<m:oMath"));

    let output = run_in(&dir, &["convert", "to-own", "word.docx", "--out", "own.docx"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true, "report: {report}");
    assert_eq!(report["converted"], 3);
    assert_eq!(report["validation"]["ok"], true, "validation: {}", report["validation"]);
    assert_eq!(report["validation"]["omml_count"], 0);
    assert_eq!(report["validation"]["equations"], 3);
    assert_eq!(report["warnings"].as_array().unwrap().len(), 0);
    assert_eq!(report["equations"].as_array().unwrap().len(), 3);

    let own = std::fs::read(dir.join("own.docx")).unwrap();
    let doc = assert_own_docx(&own, 3, false);
    assert_math_structure(&doc.payloads, false);
    // The ids printed by the command are the ids stored in the payload.
    let command_ids: Vec<&str> = report["equations"]
        .as_array()
        .unwrap()
        .iter()
        .map(|e| e["id"].as_str().unwrap())
        .collect();
    for payload in &doc.payloads {
        assert!(command_ids.contains(&payload["id"].as_str().unwrap()));
    }

    // A second pass leaves the document unchanged.
    let output = run_in(&dir, &["convert", "to-own", "own.docx", "--out", "own2.docx"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    assert_eq!(report["converted"], 0);
    assert_eq!(std::fs::read(dir.join("own2.docx")).unwrap(), own);

    // The converted document converts back to Word equations.
    let output = run_in(&dir, &["convert", "to-word", "own.docx", "--out", "back.docx"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    assert_eq!(report["converted"], 3);
    assert!(report["validation"]["omml_count"].as_u64().unwrap() >= 3);
    assert_eq!(report["validation"]["equations"], 0);
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn legacy_locked_sdt_document_moves_to_own_objects() {
    let dir = temp_dir("legacy-sdt");
    let input = fixture("legacy-sdt-omml.docx");
    let output = run_in(
        &dir,
        &["convert", "to-own", input.to_str().unwrap(), "--out", "own.docx"],
    );
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true, "report: {report}");
    assert_eq!(report["converted"], 1);
    assert_eq!(report["validation"]["ok"], true, "validation: {}", report["validation"]);
    assert_eq!(report["validation"]["omml_count"], 0);
    assert_eq!(report["equations"][0]["source"], "omml");
    let own = std::fs::read(dir.join("own.docx")).unwrap();
    let doc = assert_own_docx(&own, 1, false);
    assert_eq!(doc.payloads[0]["id"], "eq_KKE4JCK828S6");
    assert_eq!(doc.payloads[0]["latex"], "\\frac{-b\\pm \\sqrt{b^{2}-4ac}}{2a}");
    assert_eq!(doc.payloads[0]["kind"], "display");
    // The bibliography customXml item stays, the legacy meq store is gone.
    assert!(doc.package.has("customXml/item1.xml"));
    assert!(doc.package.get_str("customXml/item1.xml").unwrap().contains("b:Sources"));
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn legacy_omml_samples_keep_structure_numbering_and_ids() {
    let dir = temp_dir("legacy-samples");
    let input = fixture("legacy-omml.docx");
    let output = run_in(
        &dir,
        &["convert", "to-own", input.to_str().unwrap(), "--out", "own.docx"],
    );
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true, "report: {report}");
    assert_eq!(report["converted"], 5);
    assert_eq!(report["validation"]["ok"], true, "validation: {}", report["validation"]);
    assert_eq!(report["validation"]["omml_count"], 0);
    assert_eq!(report["warnings"].as_array().unwrap().len(), 0);

    let own = std::fs::read(dir.join("own.docx")).unwrap();
    let doc = assert_own_docx(&own, 5, true);
    assert_math_structure(&doc.payloads, true);
    let ids: Vec<&str> = doc.payloads.iter().map(|p| p["id"].as_str().unwrap()).collect();
    for expected in [
        "eq_231E2P3MQE12",
        "eq_MPAVWF2SZ3CW",
        "eq_NFVEZ9KG1D22",
        "eq_REJY7PG2YEYB",
        "eq_S9YAXP4K3B23",
    ] {
        assert!(ids.contains(&expected), "legacy id preserved: {expected}");
    }
    let first = doc.payloads.iter().find(|p| p["id"] == "eq_S9YAXP4K3B23").unwrap();
    assert_eq!(first["kind"], "display");
    assert!(first["numbering"].is_object(), "numbered equation keeps numbering metadata");
    assert_eq!(first["numbering"]["value"], 1);
    assert_eq!(first["rev"], 3, "legacy revision preserved");
    // The numbered paragraph keeps its tab stops, SEQ field and bookmark.
    assert!(doc.document.contains("meqnum_S9YAXP4K3B23"));
    assert!(doc.document.contains("SEQ Equation"));
    assert!(doc.document.contains("<w:tab w:val=\"center\""));
    // Title paragraph text and order survive.
    let title = doc.document.find("Formularly — Equation Samples").unwrap();
    let first_obj = doc.document.find("<w:object").unwrap();
    assert!(title < first_obj, "headings stay before the equations");
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn legacy_picture_and_object_anchors_upgrade_to_ole_emf() {
    let dir = temp_dir("legacy-own");
    for (fixture_name, source) in [
        ("legacy-own-object.docx", "object"),
        ("legacy-own-drawing.docx", "picture"),
    ] {
        let input = fixture(fixture_name);
        let out_name = format!("{source}.own.docx");
        let output = run_in(
            &dir,
            &["convert", "to-own", input.to_str().unwrap(), "--out", &out_name],
        );
        assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
        let report = stdout_json(&output);
        assert_eq!(report["ok"], true, "{fixture_name}: {report}");
        assert_eq!(report["converted"], 5, "{fixture_name}");
        assert_eq!(report["validation"]["ok"], true, "{fixture_name}: {}", report["validation"]);
        assert_eq!(report["warnings"].as_array().unwrap().len(), 0, "{fixture_name}");
        for equation in report["equations"].as_array().unwrap() {
            assert_eq!(equation["source"], source, "{fixture_name}");
        }
        let own = std::fs::read(dir.join(&out_name)).unwrap();
        let doc = assert_own_docx(&own, 5, true);
        assert_math_structure(&doc.payloads, true);
        assert!(!doc.document.contains("<w:drawing"), "{fixture_name}: picture anchors replaced");
        let ids: Vec<&str> = doc.payloads.iter().map(|p| p["id"].as_str().unwrap()).collect();
        for expected in [
            "eq_231E2P3MQE12",
            "eq_MPAVWF2SZ3CW",
            "eq_NFVEZ9KG1D22",
            "eq_REJY7PG2YEYB",
            "eq_S9YAXP4K3B23",
        ] {
            assert!(ids.contains(&expected), "{fixture_name}: id preserved {expected}");
        }
        // The upgraded document is stable under a second conversion.
        let again = format!("{source}.own2.docx");
        let output = run_in(&dir, &["convert", "to-own", &out_name, "--out", &again]);
        assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
        let report = stdout_json(&output);
        assert_eq!(report["ok"], true);
        assert_eq!(report["converted"], 0);
        assert_eq!(std::fs::read(dir.join(&again)).unwrap(), own);
    }
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn inline_omml_equation_becomes_a_baseline_shifted_run() {
    let dir = temp_dir("inline");
    // Rewrite the integral sample into an inline equation inside a sentence.
    let source = std::fs::read(fixture("legacy-omml.docx")).unwrap();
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
    let bytes = package.to_bytes().unwrap();
    std::fs::write(dir.join("inline.docx"), &bytes).unwrap();

    let output = run_in(&dir, &["convert", "to-own", "inline.docx", "--out", "own.docx"]);
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true, "report: {report}");
    assert_eq!(report["converted"], 5);
    let inline = report["equations"]
        .as_array()
        .unwrap()
        .iter()
        .find(|e| e["id"] == "eq_NFVEZ9KG1D22")
        .unwrap();
    assert_eq!(inline["kind"], "inline");
    assert_eq!(inline["numbered"], false);

    let own = std::fs::read(dir.join("own.docx")).unwrap();
    let doc = assert_own_docx(&own, 5, true);
    let payload = doc.payloads.iter().find(|p| p["id"] == "eq_NFVEZ9KG1D22").unwrap();
    assert_eq!(payload["kind"], "inline");
    let baseline = payload["render"]["baseline_half_points"].as_i64().unwrap();
    assert!(baseline < 0, "inline baseline lowering: {baseline}");
    let position = format!("<w:position w:val=\"{baseline}\"/>");
    assert!(doc.document.contains(&position), "run lowered by {position}");
    // The surrounding sentence stays in order around the equation run.
    let before = doc.document.find("The integral ").unwrap();
    let object = doc.document.find("eq_NFVEZ9KG1D22").unwrap();
    let after = doc.document.find(" equals the Gaussian value.").unwrap();
    assert!(before < object && object < after, "text stays around the inline equation");
    // The inline paragraph is not turned into a centred display paragraph.
    let sentence_start = doc.document[..before].rfind("<w:p>").unwrap();
    let sentence_end = doc.document[after..].find("</w:p>").unwrap() + after;
    let sentence = &doc.document[sentence_start..sentence_end];
    assert!(!sentence.contains("w:jc"), "inline sentence keeps its alignment: {sentence}");
    let _ = std::fs::remove_dir_all(&dir);
}
