//! End-to-end tests of `formularly renumber` on documents written by
//! `formularly export`.

use formularly_cli::packages::Package;
use formularly_ooxml::audit::{audit_package_bytes, AuditOptions, Severity};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::process::Command;

fn bin() -> &'static str {
    env!("CARGO_BIN_EXE_formularly")
}

fn temp_dir(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!(
        "formularly-renumber-test-{}-{name}",
        std::process::id()
    ));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).expect("create temp dir");
    dir
}

fn run_in(dir: &Path, args: &[&str]) -> std::process::Output {
    Command::new(bin())
        .current_dir(dir)
        .args(args)
        .output()
        .expect("run formularly")
}

fn stdout_json(output: &std::process::Output) -> Value {
    let text = String::from_utf8_lossy(&output.stdout);
    serde_json::from_str(&text).unwrap_or_else(|error| {
        panic!(
            "stdout is not JSON ({error}): {text}\nstderr: {}",
            String::from_utf8_lossy(&output.stderr)
        )
    })
}

fn export_ids(report: &Value) -> Vec<String> {
    report["equations"]
        .as_array()
        .expect("equations array")
        .iter()
        .map(|entry| entry["id"].as_str().expect("id").to_string())
        .collect()
}

fn bookmark_for(id: &str) -> String {
    format!("meqnum_{}", id.strip_prefix("eq_").unwrap_or(id))
}

fn store_payloads(package: &Package) -> Vec<Value> {
    let store = package
        .names()
        .into_iter()
        .find(|name| {
            name.starts_with("customXml/")
                && name.ends_with(".xml")
                && !name.contains("itemProps")
                && !name.contains("/_rels/")
                && package
                    .get_str(name)
                    .map(|text| formularly_ooxml::store::is_equation_store(&text))
                    .unwrap_or(false)
        })
        .expect("equation store part");
    let text = package.get_str(&store).unwrap();
    formularly_ooxml::store::parse_store_payloads(&text)
}

fn audit_errors(bytes: &[u8]) -> Vec<String> {
    let report = audit_package_bytes("document", bytes, &AuditOptions::default());
    report
        .findings
        .iter()
        .filter(|finding| finding.severity == Severity::Error)
        .map(|finding| format!("{}: {}", finding.code, finding.message))
        .collect()
}

#[test]
fn renumber_docx_numbers_display_equations_and_skips_inline() {
    let dir = temp_dir("docx");
    let input = json!([
        {"latex": "a^2+b^2=c^2", "numbered": true},
        {"latex": "x = y", "inline": true},
        {"latex": "E=mc^2", "numbered": true},
        {"latex": "z = 5"}
    ]);
    std::fs::write(
        dir.join("mixed.json"),
        serde_json::to_string(&input).unwrap(),
    )
    .unwrap();
    let export = run_in(
        &dir,
        &[
            "export",
            "--format",
            "docx",
            "--input",
            "mixed.json",
            "--out",
            "mixed.docx",
        ],
    );
    assert!(
        export.status.success(),
        "{}",
        String::from_utf8_lossy(&export.stderr)
    );
    let ids = export_ids(&stdout_json(&export));
    assert_eq!(ids.len(), 4);

    let output = run_in(&dir, &["renumber", "mixed.docx", "--out", "renumbered.docx"]);
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    assert_eq!(report["file"], "renumbered.docx");
    assert_eq!(report["format"], "docx");
    assert_eq!(report["template"], "({n})");
    assert_eq!(report["count"], 2);
    assert_eq!(report["skipped_inline"], 1);
    assert_eq!(report["skipped_unnumbered"], 1);
    let assigned = report["assigned"].as_array().unwrap();
    assert_eq!(assigned.len(), 2);
    assert_eq!(assigned[0]["id"], ids[0].as_str());
    assert_eq!(assigned[0]["number"], 1);
    assert_eq!(assigned[0]["display"], "(1)");
    assert_eq!(assigned[0]["bookmark"], bookmark_for(&ids[0]).as_str());
    assert_eq!(assigned[1]["id"], ids[2].as_str());
    assert_eq!(assigned[1]["number"], 2);
    assert_eq!(assigned[1]["display"], "(2)");
    assert_eq!(assigned[1]["bookmark"], bookmark_for(&ids[2]).as_str());
    assert_eq!(report["validation"]["ok"], true);
    assert_eq!(report["validation"]["errors"].as_array().unwrap().len(), 0);
    assert_eq!(report["validation"]["equations"], 4);

    let bytes = std::fs::read(dir.join("renumbered.docx")).unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    let document = package.get_str("word/document.xml").unwrap();
    assert_eq!(document.matches("SEQ Equation").count(), 2);
    assert!(document.contains(">1</w:t>"));
    assert!(document.contains(">2</w:t>"));
    assert!(!document.contains(">3</w:t>"));
    assert!(document.contains(&format!("w:name=\"{}\"", bookmark_for(&ids[0]))));
    assert!(document.contains(&format!("w:name=\"{}\"", bookmark_for(&ids[2]))));
    assert!(!document.contains(&bookmark_for(&ids[1])));
    assert!(!document.contains(&bookmark_for(&ids[3])));
    assert!(document.contains("<w:position w:val="));
    assert_eq!(
        document.matches("ProgID=\"Formularly.Equation\"").count(),
        4
    );
    // Look at the individual paragraphs: the inline and unnumbered display
    // equations must not carry a SEQ field or a number bookmark.
    let paragraphs: Vec<&str> = document.split("<w:p>").skip(1).collect();
    let paragraph_with = |id: &str| -> &str {
        paragraphs
            .iter()
            .copied()
            .find(|part| part.contains(&format!("Formularly equation {id} rev")))
            .unwrap_or_else(|| panic!("paragraph for {id}"))
    };
    let inline_paragraph = paragraph_with(&ids[1]);
    assert!(inline_paragraph.contains("<w:position"));
    assert!(!inline_paragraph.contains("SEQ "));
    assert!(!inline_paragraph.contains("meqnum_"));
    let unnumbered_paragraph = paragraph_with(&ids[3]);
    assert!(!unnumbered_paragraph.contains("SEQ "));
    assert!(!unnumbered_paragraph.contains("meqnum_"));
    let first_paragraph = paragraph_with(&ids[0]);
    assert!(first_paragraph.contains("SEQ Equation"));
    assert!(first_paragraph.contains(">1</w:t>"));

    // Store records carry the new numbering values and revision.
    let payloads = store_payloads(&package);
    assert_eq!(payloads.len(), 4);
    let payload_of = |id: &str| -> &Value {
        payloads
            .iter()
            .find(|payload| payload["id"] == id)
            .unwrap_or_else(|| panic!("payload {id}"))
    };
    for (id, value, display) in [(&ids[0], 1, "(1)"), (&ids[2], 2, "(2)")] {
        let payload = payload_of(id);
        assert_eq!(payload["rev"], 2);
        assert_eq!(payload["numbering"]["enabled"], true);
        assert_eq!(payload["numbering"]["value"], value);
        assert_eq!(payload["numbering"]["display"], display);
        assert_eq!(payload["numbering"]["template"], "({n})");
        assert_eq!(payload["numbering"]["seq_name"], "Equation");
        assert_eq!(payload["numbering"]["bookmark"], bookmark_for(id).as_str());
        assert_eq!(
            payload["hashes"]["payload"].as_str().unwrap(),
            formularly_core::canonical::payload_hash(payload).unwrap()
        );
        assert!(formularly_core::model::validate_payload(payload, true, None).ok());
    }
    let inline_payload = payload_of(&ids[1]);
    assert_eq!(inline_payload["rev"], 1);
    assert!(inline_payload.get("numbering").is_none());
    let unnumbered_payload = payload_of(&ids[3]);
    assert_eq!(unnumbered_payload["rev"], 1);
    assert!(unnumbered_payload.get("numbering").is_none());

    // The embedded objects carry the same updated payloads.
    for (id, value) in [(&ids[0], 1), (&ids[2], 2)] {
        let ole = package
            .get(&format!("word/embeddings/eqe_{id}.bin"))
            .unwrap();
        let text = formularly_ooxml::cfb::extract_equation_json(ole).expect("equation stream");
        let payload: Value = serde_json::from_str(&text).unwrap();
        assert_eq!(payload["id"], id.as_str());
        assert_eq!(payload["rev"], 2);
        assert_eq!(payload["numbering"]["value"], value);
    }

    let validate = run_in(&dir, &["validate", "renumbered.docx"]);
    assert!(validate.status.success());
    let validation = stdout_json(&validate);
    assert_eq!(validation["ok"], true);
    assert_eq!(validation["errors"].as_array().unwrap().len(), 0);
    assert_eq!(validation["equations"], 4);

    let inspect = run_in(&dir, &["inspect", "renumbered.docx"]);
    assert!(inspect.status.success());
    let inspected = stdout_json(&inspect);
    assert_eq!(inspected["ok"], true);
    assert_eq!(inspected["equations"], 4);
    assert_eq!(inspected["own_equations"].as_array().unwrap().len(), 4);

    let errors = audit_errors(&bytes);
    assert!(errors.is_empty(), "audit errors: {errors:?}");
    let audit = audit_package_bytes("renumbered.docx", &bytes, &AuditOptions::default());
    assert!(!audit
        .findings
        .iter()
        .any(|finding| finding.code == "docx.numbering"));
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn renumber_docx_applies_template_and_updates_references() {
    let dir = temp_dir("template");
    let export = run_in(
        &dir,
        &[
            "export",
            "--format",
            "docx",
            "--latex",
            "a^2+b^2=c^2",
            "--latex",
            "E=mc^2",
            "--numbered",
            "--out",
            "two.docx",
        ],
    );
    assert!(
        export.status.success(),
        "{}",
        String::from_utf8_lossy(&export.stderr)
    );
    let ids = export_ids(&stdout_json(&export));
    assert_eq!(ids.len(), 2);

    // Insert a paragraph with a REF field pointing at the first number
    // bookmark, carrying a stale cached result.
    let bytes = std::fs::read(dir.join("two.docx")).unwrap();
    let mut package = Package::from_bytes(&bytes).unwrap();
    let document = package.get_str("word/document.xml").unwrap();
    let bookmark = bookmark_for(&ids[0]);
    let reference = format!(
        "<w:p><w:r><w:t xml:space=\"preserve\">See </w:t></w:r>\
<w:r><w:fldChar w:fldCharType=\"begin\"/></w:r>\
<w:r><w:instrText xml:space=\"preserve\"> REF {bookmark} \\h </w:instrText></w:r>\
<w:r><w:fldChar w:fldCharType=\"separate\"/></w:r>\
<w:r><w:t>(9)</w:t></w:r>\
<w:r><w:fldChar w:fldCharType=\"end\"/></w:r></w:p>"
    );
    let updated = document.replacen("<w:sectPr", &format!("{reference}<w:sectPr"), 1);
    package.set_str("word/document.xml", &updated);
    std::fs::write(dir.join("ref.docx"), package.to_bytes().unwrap()).unwrap();

    let output = run_in(
        &dir,
        &[
            "renumber",
            "ref.docx",
            "--out",
            "templated.docx",
            "--template",
            "[{n}]",
        ],
    );
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    assert_eq!(report["template"], "[{n}]");
    assert_eq!(report["refs_updated"], 1);
    let assigned = report["assigned"].as_array().unwrap();
    assert_eq!(assigned.len(), 2);
    assert_eq!(assigned[0]["display"], "[1]");
    assert_eq!(assigned[1]["display"], "[2]");
    assert_eq!(assigned[0]["number"], 1);
    assert_eq!(assigned[1]["number"], 2);

    let out_bytes = std::fs::read(dir.join("templated.docx")).unwrap();
    let out_package = Package::from_bytes(&out_bytes).unwrap();
    let out_doc = out_package.get_str("word/document.xml").unwrap();
    assert_eq!(out_doc.matches("<w:t>[</w:t>").count(), 2);
    assert_eq!(out_doc.matches("<w:t>]</w:t>").count(), 2);
    assert!(!out_doc.contains("<w:t>(</w:t>"));
    assert!(!out_doc.contains(">(9)</w:t>"));
    assert!(out_doc.contains(&format!(" REF {bookmark} \\h ")));
    assert!(out_doc.contains("<w:t>[1]</w:t>"), "cached REF result updated");
    assert!(out_doc.contains(&format!("w:name=\"{bookmark}\"")));
    // Store numbering follows the template.
    let payloads = store_payloads(&out_package);
    let first = payloads
        .iter()
        .find(|payload| payload["id"] == ids[0].as_str())
        .unwrap();
    assert_eq!(first["numbering"]["display"], "[1]");
    assert_eq!(first["numbering"]["template"], "[{n}]");
    assert_eq!(first["numbering"]["value"], 1);
    // The structural check expects the default parenthesised form, so a
    // bracketed template only yields its number-format notice.
    let errors = audit_errors(&out_bytes);
    assert!(
        errors.iter().all(|error| error.starts_with("docx.number-format")),
        "unexpected audit errors: {errors:?}"
    );

    // Numeric REF results are available on request.
    let numeric = run_in(
        &dir,
        &[
            "renumber",
            "ref.docx",
            "--out",
            "numeric.docx",
            "--template",
            "[{n}]",
            "--ref-value",
            "number",
        ],
    );
    assert!(numeric.status.success());
    let numeric_doc = Package::from_bytes(&std::fs::read(dir.join("numeric.docx")).unwrap())
        .unwrap()
        .get_str("word/document.xml")
        .unwrap();
    assert!(numeric_doc.contains("<w:t>1</w:t>"));
    assert!(!numeric_doc.contains("<w:t>[1]</w:t>"));
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn renumber_docx_all_display_adds_numbering_to_plain_display_equations() {
    let dir = temp_dir("all-display");
    let input = json!([
        {"latex": "a^2", "numbered": true},
        {"latex": "b^2", "inline": true},
        {"latex": "c^2"}
    ]);
    std::fs::write(
        dir.join("mixed.json"),
        serde_json::to_string(&input).unwrap(),
    )
    .unwrap();
    let export = run_in(
        &dir,
        &[
            "export",
            "--format",
            "docx",
            "--input",
            "mixed.json",
            "--out",
            "mixed.docx",
        ],
    );
    assert!(export.status.success());
    let ids = export_ids(&stdout_json(&export));
    let output = run_in(
        &dir,
        &["renumber", "mixed.docx", "--all-display", "--out", "all.docx"],
    );
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    assert_eq!(report["count"], 2);
    assert_eq!(report["skipped_inline"], 1);
    let assigned = report["assigned"].as_array().unwrap();
    assert_eq!(assigned[0]["id"], ids[0].as_str());
    assert_eq!(assigned[0]["number"], 1);
    assert_eq!(assigned[1]["id"], ids[2].as_str());
    assert_eq!(assigned[1]["number"], 2);
    let bytes = std::fs::read(dir.join("all.docx")).unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    let document = package.get_str("word/document.xml").unwrap();
    assert_eq!(document.matches("SEQ Equation").count(), 2);
    assert_eq!(document.matches("<w:t>1</w:t>").count(), 1);
    assert_eq!(document.matches("<w:t>2</w:t>").count(), 1);
    assert_eq!(document.matches("<w:tab w:val=\"center\" w:pos=\"4320\"/>").count(), 2);
    assert_eq!(document.matches("<w:tab w:val=\"right\" w:pos=\"8640\"/>").count(), 2);
    let payloads = store_payloads(&package);
    let second = payloads
        .iter()
        .find(|payload| payload["id"] == ids[2].as_str())
        .unwrap();
    assert_eq!(second["rev"], 2);
    assert_eq!(second["numbering"]["value"], 2);
    assert_eq!(second["numbering"]["display"], "(2)");
    let errors = audit_errors(&bytes);
    assert!(errors.is_empty(), "audit errors: {errors:?}");
    let validate = run_in(&dir, &["validate", "all.docx"]);
    assert!(validate.status.success());
    assert_eq!(stdout_json(&validate)["ok"], true);
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn renumber_pptx_updates_number_text_boxes() {
    let dir = temp_dir("pptx");
    let export = run_in(
        &dir,
        &[
            "export",
            "--format",
            "pptx",
            "--title",
            "Slides",
            "--latex",
            "a^2+b^2=c^2",
            "--latex",
            "E=mc^2",
            "--numbered",
            "--out",
            "deck.pptx",
        ],
    );
    assert!(
        export.status.success(),
        "{}",
        String::from_utf8_lossy(&export.stderr)
    );
    let ids = export_ids(&stdout_json(&export));
    assert_eq!(ids.len(), 2);

    let output = run_in(
        &dir,
        &[
            "renumber",
            "deck.pptx",
            "--out",
            "renumbered.pptx",
            "--template",
            "[{n}]",
        ],
    );
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    assert_eq!(report["file"], "renumbered.pptx");
    assert_eq!(report["format"], "pptx");
    assert_eq!(report["template"], "[{n}]");
    assert_eq!(report["count"], 2);
    let assigned = report["assigned"].as_array().unwrap();
    assert_eq!(assigned.len(), 2);
    assert_eq!(assigned[0]["id"], ids[0].as_str());
    assert_eq!(assigned[0]["number"], 1);
    assert_eq!(assigned[0]["display"], "[1]");
    assert_eq!(assigned[1]["id"], ids[1].as_str());
    assert_eq!(assigned[1]["number"], 2);
    assert_eq!(assigned[1]["display"], "[2]");

    let bytes = std::fs::read(dir.join("renumbered.pptx")).unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    let slide_names: Vec<String> = package
        .names()
        .into_iter()
        .filter(|name| {
            name.starts_with("ppt/slides/slide")
                && name.ends_with(".xml")
                && !name.contains("_rels")
        })
        .collect();
    let slides: String = slide_names
        .iter()
        .map(|name| package.get_str(name).unwrap_or_default())
        .collect::<Vec<_>>()
        .join("\n");
    assert!(slides.contains(">[1]</a:t>"));
    assert!(slides.contains(">[2]</a:t>"));
    assert!(!slides.contains(">(1)</a:t>"));
    assert!(!slides.contains(">(2)</a:t>"));
    assert_eq!(slides.matches("<p:graphicFrame>").count(), 2);
    assert_eq!(
        slides.matches("Formularly Equation Number eq_").count(),
        2
    );
    assert!(slides.contains(&format!("Formularly Equation Number {}", ids[0])));
    assert!(slides.contains(&format!("Formularly Equation Number {}", ids[1])));
    assert!(slides.contains("descr=\"Equation number [1]\""));
    assert!(slides.contains("descr=\"Equation number [2]\""));

    // Embedded equation objects carry the updated numbering record.
    let mut payloads: Vec<Value> = Vec::new();
    for name in package.names() {
        if name.starts_with("ppt/embeddings/") && name.ends_with(".bin") {
            let ole = package.get(&name).unwrap();
            let parsed = formularly_ooxml::pptx::parse_equation_ole(ole)
                .unwrap_or_else(|error| panic!("{name}: {error}"));
            payloads.push(serde_json::from_str(&parsed.payload_json).unwrap());
        }
    }
    assert_eq!(payloads.len(), 2);
    for (id, value, display) in [(&ids[0], 1, "[1]"), (&ids[1], 2, "[2]")] {
        let payload = payloads
            .iter()
            .find(|payload| payload["id"] == id.as_str())
            .unwrap_or_else(|| panic!("payload {id}"));
        assert_eq!(payload["rev"], 2);
        assert_eq!(payload["numbering"]["enabled"], true);
        assert_eq!(payload["numbering"]["value"], value);
        assert_eq!(payload["numbering"]["display"], display);
        assert_eq!(payload["numbering"]["template"], "[{n}]");
        assert_eq!(
            payload["hashes"]["payload"].as_str().unwrap(),
            formularly_core::canonical::payload_hash(payload).unwrap()
        );
    }
    let validate = run_in(&dir, &["validate", "renumbered.pptx"]);
    assert!(validate.status.success());
    let validation = stdout_json(&validate);
    assert_eq!(validation["ok"], true);
    assert_eq!(validation["errors"].as_array().unwrap().len(), 0);
    assert_eq!(validation["equations"], 2);
    let inspect = run_in(&dir, &["inspect", "renumbered.pptx"]);
    assert!(inspect.status.success());
    assert_eq!(stdout_json(&inspect)["equations"], 2);
    assert!(audit_errors(&bytes).is_empty());

    // Default template renders parenthesised numbers, and renumbering without
    // --out rewrites the input file in place.
    std::fs::copy(dir.join("renumbered.pptx"), dir.join("inplace.pptx")).unwrap();
    let inplace = run_in(&dir, &["renumber", "inplace.pptx"]);
    assert!(
        inplace.status.success(),
        "{}",
        String::from_utf8_lossy(&inplace.stderr)
    );
    let inplace_report = stdout_json(&inplace);
    assert_eq!(inplace_report["ok"], true);
    assert_eq!(inplace_report["file"], "inplace.pptx");
    assert_eq!(inplace_report["template"], "({n})");
    assert_eq!(inplace_report["assigned"][0]["display"], "(1)");
    assert_eq!(inplace_report["assigned"][1]["display"], "(2)");
    let inplace_bytes = std::fs::read(dir.join("inplace.pptx")).unwrap();
    let inplace_package = Package::from_bytes(&inplace_bytes).unwrap();
    let inplace_slides: String = inplace_package
        .names()
        .into_iter()
        .filter(|name| {
            name.starts_with("ppt/slides/slide")
                && name.ends_with(".xml")
                && !name.contains("_rels")
        })
        .map(|name| inplace_package.get_str(&name).unwrap_or_default())
        .collect::<Vec<_>>()
        .join("\n");
    assert!(inplace_slides.contains(">(1)</a:t>"));
    assert!(inplace_slides.contains(">(2)</a:t>"));
    let audit = audit_package_bytes("inplace.pptx", &inplace_bytes, &AuditOptions::default());
    assert_eq!(audit.stats.get("numbered_values"), Some(&json!([1, 2])));
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn renumber_help_and_usage_errors() {
    let dir = temp_dir("usage");
    let help = run_in(&dir, &["renumber", "--help"]);
    assert!(help.status.success());
    let text = String::from_utf8_lossy(&help.stdout);
    assert!(text.contains("--template"));
    assert!(text.contains("--out"));
    assert!(text.contains("--all-display"));

    let missing = run_in(&dir, &["renumber"]);
    assert_eq!(missing.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&missing.stderr).contains("provide a document file"));

    let bad_template = run_in(&dir, &["renumber", "missing.docx", "--template", "nope"]);
    assert_eq!(bad_template.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&bad_template.stderr).contains("--template"));

    let bad_seq = run_in(&dir, &["renumber", "missing.docx", "--seq", "1bad"]);
    assert_eq!(bad_seq.status.code(), Some(2));

    let unknown = run_in(&dir, &["renumber", "missing.docx", "--bogus"]);
    assert_eq!(unknown.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&unknown.stderr).contains("unknown option"));

    std::fs::write(dir.join("plain.docx"), b"not a zip").unwrap();
    let not_a_package = run_in(&dir, &["renumber", "plain.docx"]);
    assert_eq!(not_a_package.status.code(), Some(1));

    let absent = run_in(&dir, &["renumber", "does-not-exist.docx"]);
    assert_eq!(absent.status.code(), Some(1));
    let _ = std::fs::remove_dir_all(&dir);
}
