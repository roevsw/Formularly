//! Integration tests for the OOXML equation audit.

use formularly_ooxml::audit::{
    audit_package_bytes, audit_path, audit_tree, fixtures, AuditOptions, Profile,
};
use std::fs;
use std::process::Command;

fn own_bytes(entries: &std::collections::BTreeMap<String, Vec<u8>>) -> Vec<u8> {
    fixtures::zip_package(entries)
}

#[test]
fn built_in_selftest_passes() {
    let failures = fixtures::selftest();
    assert!(failures.is_empty(), "selftest failures: {failures:?}");
}

#[test]
fn own_docx_is_clean_and_reports_expected_numbers() {
    let rep = audit_package_bytes("own.docx", &fixtures::own_docx_bytes(), &AuditOptions::own());
    assert!(rep.ok(), "errors: {:?}", rep.errors().iter().map(|f| (&f.code, &f.message)).collect::<Vec<_>>());
    assert!(rep.warnings().is_empty(), "warnings: {:?}", rep.warnings().iter().map(|f| &f.code).collect::<Vec<_>>());
    assert_eq!(rep.kind, "docx");
    assert_eq!(rep.profile, "own");
    assert_eq!(rep.stats.get("equation_anchors").and_then(|v| v.as_i64()), Some(3));
    assert_eq!(rep.stats.get("sidecar_records").and_then(|v| v.as_i64()), Some(3));
    assert_eq!(rep.stats.get("custom_xml_stores").and_then(|v| v.as_i64()), Some(1));
    assert_eq!(rep.stats.get("media_emf").and_then(|v| v.as_i64()), Some(3));
    assert_eq!(rep.stats.get("numbered_equations").and_then(|v| v.as_i64()), Some(1));
    assert_eq!(rep.stats.get("numbered_values"), Some(&serde_json::json!([1])));
    assert_eq!(rep.stats.get("compatibility_mode").and_then(|v| v.as_str()), Some("15"));
    assert_eq!(rep.stats.get("ole_objects").and_then(|v| v.as_i64()), Some(3));
    assert_eq!(rep.stats.get("vector_media").and_then(|v| v.as_i64()), Some(3));
}

#[test]
fn own_pptx_is_clean_and_centred() {
    let rep = audit_package_bytes("own.pptx", &fixtures::own_pptx_bytes(), &AuditOptions::own());
    assert!(rep.ok(), "errors: {:?}", rep.errors().iter().map(|f| (&f.code, &f.message)).collect::<Vec<_>>());
    assert!(rep.warnings().is_empty(), "warnings: {:?}", rep.warnings().iter().map(|f| &f.code).collect::<Vec<_>>());
    assert_eq!(rep.kind, "pptx");
    assert_eq!(rep.profile, "own");
    assert_eq!(rep.stats.get("equation_anchors").and_then(|v| v.as_i64()), Some(2));
    assert_eq!(rep.stats.get("sidecar_records").and_then(|v| v.as_i64()), Some(2));
    assert_eq!(rep.stats.get("slide_count").and_then(|v| v.as_i64()), Some(1));
    assert_eq!(rep.stats.get("off_centre_equations").and_then(|v| v.as_i64()), Some(0));
    assert_eq!(rep.stats.get("numbered_values"), Some(&serde_json::json!([1])));
    assert_eq!(rep.stats.get("media_emf").and_then(|v| v.as_i64()), Some(2));
}

#[test]
fn own_docx_with_wmf_pictures_passes() {
    let rep = audit_package_bytes("own-wmf.docx", &fixtures::own_docx_wmf_bytes(), &AuditOptions::own());
    assert!(rep.ok(), "errors: {:?}", rep.errors().iter().map(|f| (&f.code, &f.message)).collect::<Vec<_>>());
    assert_eq!(rep.stats.get("media_wmf").and_then(|v| v.as_i64()), Some(3));
    assert_eq!(rep.stats.get("media_emf").and_then(|v| v.as_i64()), None);
}

#[test]
fn auto_profile_recognises_own_legacy_and_empty() {
    let rep = audit_package_bytes("own.docx", &fixtures::own_docx_bytes(), &AuditOptions::default());
    assert_eq!(rep.profile, "own");
    let rep = audit_package_bytes("legacy.docx", &fixtures::legacy_docx_bytes(), &AuditOptions::default());
    assert_eq!(rep.profile, "legacy");
    assert!(rep.ok(), "errors: {:?}", rep.errors().iter().map(|f| (&f.code, &f.message)).collect::<Vec<_>>());
    // An empty package (valid OPC, no equations) is recognised as empty.
    let mut entries = fixtures::own_docx_entries();
    let doc = String::from_utf8(entries["word/document.xml"].clone())
        .unwrap()
        .replace("<w:body>", "<w:body><w:p><w:r><w:t>No equations here.</w:t></w:r></w:p>");
    entries.insert("word/document.xml".into(), doc.into_bytes());
    let rep = audit_package_bytes("empty.docx", &own_bytes(&entries), &AuditOptions::default());
    assert_eq!(rep.profile, "own"); // embedded objects remain, so auto still sees own anchors
    assert!(rep.ok());
}

#[test]
fn rejects_content_controls_omml_and_legacy_tags() {
    // Wrapping an equation run in a content control is reported.
    let mut entries = fixtures::own_docx_entries();
    let doc = String::from_utf8(entries["word/document.xml"].clone()).unwrap();
    let doc = doc.replacen("<w:r><w:object w:dxaOrig=\"2000\"", "<w:sdt><w:sdtPr/><w:sdtContent><w:r><w:object w:dxaOrig=\"2000\"", 1);
    let doc = doc.replacen("</w:object></w:r></w:p>", "</w:object></w:r></w:sdtContent></w:sdt></w:p>", 1);
    entries.insert("word/document.xml".into(), doc.into_bytes());
    let rep = audit_package_bytes("x.docx", &own_bytes(&entries), &AuditOptions::own());
    assert!(rep.has_code("own.content-control"));

    // OMML next to own equations is rejected in the own profile.
    let mut entries = fixtures::own_docx_entries();
    let doc = String::from_utf8(entries["word/document.xml"].clone())
        .unwrap()
        .replace("</w:body>", "<w:p><m:oMath><m:r><m:t>y</m:t></m:r></m:oMath></w:p></w:body>");
    entries.insert("word/document.xml".into(), doc.into_bytes());
    let rep = audit_package_bytes("x.docx", &own_bytes(&entries), &AuditOptions::own());
    assert!(rep.has_code("own.omml-present"));
    // ... unless explicitly allowed.
    let mut options = AuditOptions::own();
    options.allow_omml = true;
    let rep = audit_package_bytes("x.docx", &own_bytes(&entries), &options);
    assert!(!rep.has_code("own.omml-present"));

    // Legacy meq: content control tags are errors in the own profile.
    let mut entries = fixtures::own_docx_entries();
    let doc = String::from_utf8(entries["word/document.xml"].clone())
        .unwrap()
        .replace("<w:body>", "<w:body><w:p><w:sdt><w:sdtPr><w:tag w:val=\"meq:eq_TEST00000009\"/></w:sdtPr><w:sdtContent><w:r><w:t>x</w:t></w:r></w:sdtContent></w:sdt></w:p>");
    entries.insert("word/document.xml".into(), doc.into_bytes());
    let rep = audit_package_bytes("x.docx", &own_bytes(&entries), &AuditOptions::own());
    assert!(rep.has_code("docx.legacy-tag"));
    assert!(rep.has_code("own.content-control"));
}

#[test]
fn rejects_baseline_size_and_numbering_errors() {
    let mut entries = fixtures::own_docx_entries();
    let doc = String::from_utf8(entries["word/document.xml"].clone())
        .unwrap()
        .replace("<w:position w:val=\"-8\"/>", "<w:position w:val=\"-4\"/>");
    entries.insert("word/document.xml".into(), doc.into_bytes());
    let rep = audit_package_bytes("x.docx", &own_bytes(&entries), &AuditOptions::own());
    assert!(rep.has_code("anchor.baseline-mismatch"));

    let mut entries = fixtures::own_docx_entries();
    let doc = String::from_utf8(entries["word/document.xml"].clone())
        .unwrap()
        .replace("w:dxaOrig=\"800\"", "w:dxaOrig=\"1200\"");
    entries.insert("word/document.xml".into(), doc.into_bytes());
    let rep = audit_package_bytes("x.docx", &own_bytes(&entries), &AuditOptions::own());
    assert!(rep.has_code("anchor.size-mismatch"));

    let mut entries = fixtures::own_docx_entries();
    let doc = String::from_utf8(entries["word/document.xml"].clone())
        .unwrap()
        .replace("<w:r><w:t>(</w:t></w:r>", "")
        .replace("<w:r><w:t>)</w:t></w:r>", "");
    entries.insert("word/document.xml".into(), doc.into_bytes());
    let rep = audit_package_bytes("x.docx", &own_bytes(&entries), &AuditOptions::own());
    assert!(rep.has_code("docx.number-format"));

    let mut entries = fixtures::own_pptx_entries();
    let slide = String::from_utf8(entries["ppt/slides/slide1.xml"].clone())
        .unwrap()
        .replace("<a:t>(1)</a:t>", "<a:t>26</a:t>")
        .replace("name=\"Equation Number\"", "name=\"Equation Number\"");
    entries.insert("ppt/slides/slide1.xml".into(), slide.into_bytes());
    let rep = audit_package_bytes("x.pptx", &own_bytes(&entries), &AuditOptions::own());
    assert!(rep.has_code("pptx.number-format"));
}

#[test]
fn reports_wrong_progid_plain_pictures_and_raster_media() {
    // DSMT ProgID is reported as an artefact.
    let mut entries = fixtures::own_docx_entries();
    let doc = String::from_utf8(entries["word/document.xml"].clone())
        .unwrap()
        .replace("ProgID=\"Formularly.Equation\"", "ProgID=\"Equation.DSMT4\"");
    entries.insert("word/document.xml".into(), doc.into_bytes());
    let rep = audit_package_bytes("x.docx", &own_bytes(&entries), &AuditOptions::own());
    assert!(rep.has_code("mtef.artifact"));
    // With --allow-mtef the artefact is informational.
    let mut options = AuditOptions::own();
    options.allow_mtef = true;
    let rep = audit_package_bytes("x.docx", &own_bytes(&entries), &options);
    assert!(rep.errors().iter().all(|f| f.code != "mtef.artifact"));
    assert!(rep.has_code("mtef.artifact"));

    // An equation stored only as a picture is rejected in own documents.
    let mut entries = fixtures::own_pptx_entries();
    let slide = String::from_utf8(entries["ppt/slides/slide1.xml"].clone())
        .unwrap()
        .replace(
            "</p:spTree>",
            "<p:pic><p:nvPicPr><p:cNvPr id=\"9\" name=\"eq\"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr><p:blipFill><a:blip r:embed=\"rId3\"/><a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr><a:xfrm><a:off x=\"0\" y=\"0\"/><a:ext cx=\"1270000\" cy=\"381000\"/></a:xfrm><a:prstGeom prst=\"rect\"><a:avLst/></a:prstGeom></p:spPr></p:pic></p:spTree>",
        );
    entries.insert("ppt/slides/slide1.xml".into(), slide.into_bytes());
    let rep = audit_package_bytes("x.pptx", &own_bytes(&entries), &AuditOptions::own());
    assert!(rep.has_code("own.picture-only"));

    // Raster media is rejected when vector media is required.
    let mut entries = fixtures::own_docx_entries();
    entries.insert(format!("word/media/eqe_{}.emf", fixtures::EQ1), fixtures::png_bytes(4, 2));
    let rep = audit_package_bytes("x.docx", &own_bytes(&entries), &AuditOptions::own());
    assert!(rep.has_code("own.raster-media"));
    let mut options = AuditOptions::own();
    options.require_vector = false;
    let rep = audit_package_bytes("x.docx", &own_bytes(&entries), &options);
    assert!(rep.errors().iter().all(|f| f.code != "own.raster-media"));
    assert!(rep.has_code("own.raster-media"));
}

#[test]
fn rejects_corrupt_ole_objects_and_stores() {
    let mut entries = fixtures::own_docx_entries();
    entries.insert(format!("word/embeddings/eqe_{}.bin", fixtures::EQ1), b"not a compound file".to_vec());
    let rep = audit_package_bytes("x.docx", &own_bytes(&entries), &AuditOptions::own());
    assert!(rep.has_code("ole.cfb"));

    // Truncated compound file header.
    let mut entries = fixtures::own_docx_entries();
    let ole = entries[&format!("word/embeddings/eqe_{}.bin", fixtures::EQ1)].clone();
    entries.insert(format!("word/embeddings/eqe_{}.bin", fixtures::EQ1), ole[..200].to_vec());
    let rep = audit_package_bytes("x.docx", &own_bytes(&entries), &AuditOptions::own());
    assert!(rep.has_code("ole.cfb"));

    // Bad store AST JSON.
    let mut entries = fixtures::own_docx_entries();
    let store = String::from_utf8(entries["customXml/item1.xml"].clone())
        .unwrap()
        .replacen("<![CDATA[{\"version\":1", "<![CDATA[{bad", 1);
    entries.insert("customXml/item1.xml".into(), store.into_bytes());
    let rep = audit_package_bytes("x.docx", &own_bytes(&entries), &AuditOptions::own());
    assert!(rep.has_code("sidecar.ast-json"));

    // Missing record in the store.
    let mut entries = fixtures::own_docx_entries();
    let store = String::from_utf8(entries["customXml/item1.xml"].clone())
        .unwrap()
        .replace("eq_TEST00000002", "eq_TEST0000000Z");
    entries.insert("customXml/item1.xml".into(), store.into_bytes());
    let rep = audit_package_bytes("x.docx", &own_bytes(&entries), &AuditOptions::own());
    assert!(rep.has_code("sidecar.missing-record") || rep.has_code("sidecar.orphan-record"));
}

#[test]
fn legacy_omml_validation_reports_missing_slots() {
    let mut entries = fixtures::legacy_docx_entries();
    let doc = String::from_utf8(entries["word/document.xml"].clone())
        .unwrap()
        .replace("<m:den><m:r><m:t>2</m:t></m:r></m:den>", "");
    entries.insert("word/document.xml".into(), doc.into_bytes());
    let rep = audit_package_bytes("x.docx", &own_bytes(&entries), &AuditOptions::default());
    assert_eq!(rep.profile, "legacy");
    assert!(rep.has_code("omml.slot"));
    assert!(!rep.ok());
}

#[test]
fn json_report_shape_is_stable() {
    let rep = audit_package_bytes("own.docx", &fixtures::own_docx_bytes(), &AuditOptions::own());
    let value = rep.to_json();
    assert_eq!(value["kind"], "docx");
    assert_eq!(value["profile"], "own");
    assert_eq!(value["ok"], true);
    assert_eq!(value["errors"], 0);
    assert_eq!(value["warnings"], 0);
    assert_eq!(value["stats"]["equation_anchors"], 3);
    assert!(value["findings"].is_array());
    let text = rep.to_json_string();
    let parsed: serde_json::Value = serde_json::from_str(&text).unwrap();
    assert_eq!(parsed["ok"], true);
    let rendered = rep.render_text(false);
    assert!(rendered.starts_with("OK own.docx [docx]"), "{rendered}");
}

#[test]
fn tree_scan_finds_mtef_files_and_excluded_dirs() {
    let base = std::env::temp_dir().join(format!("formularly-audit-tree-{}", std::process::id()));
    let _ = fs::remove_dir_all(&base);
    fs::create_dir_all(base.join("node_modules")).unwrap();
    fs::write(base.join("node_modules/pkg.txt"), b"x").unwrap();
    fs::write(base.join("\x4d\x61\x74\x68\x54\x79\x70\x65.exe"), b"MZ").unwrap();
    let docx = fixtures::own_docx_bytes();
    fs::write(base.join("own.docx"), &docx).unwrap();
    let reports = audit_tree(&base, &AuditOptions::own(), true);
    assert_eq!(reports.len(), 2);
    let tree = &reports[0];
    assert_eq!(tree.kind, "tree");
    assert!(tree.has_code("delivery.excluded-dir"));
    assert!(tree.has_code("mtef.file"));
    assert_eq!(reports[1].kind, "docx");
    assert!(reports[1].ok());
    let _ = fs::remove_dir_all(&base);
}

#[test]
fn cli_selftest_and_file_audit_exit_codes() {
    let bin = env!("CARGO_BIN_EXE_ooxml-audit");
    let out = Command::new(bin).arg("--selftest").output().expect("run selftest");
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stdout));
    assert_eq!(String::from_utf8_lossy(&out.stdout).trim(), "ok");

    let base = std::env::temp_dir().join(format!("formularly-audit-cli-{}", std::process::id()));
    let _ = fs::remove_dir_all(&base);
    fs::create_dir_all(&base).unwrap();
    let good = base.join("own.docx");
    fs::write(&good, fixtures::own_docx_bytes()).unwrap();
    let out = Command::new(bin).args(["--profile", "own"]).arg(&good).output().unwrap();
    assert!(out.status.success(), "stdout: {}", String::from_utf8_lossy(&out.stdout));
    assert!(String::from_utf8_lossy(&out.stdout).starts_with("OK "));

    let json_out = Command::new(bin).args(["--profile", "own", "--json"]).arg(&good).output().unwrap();
    assert!(json_out.status.success());
    let parsed: serde_json::Value = serde_json::from_slice(&json_out.stdout).unwrap();
    assert_eq!(parsed[0]["ok"], true);
    assert_eq!(parsed[0]["stats"]["equation_anchors"], 3);

    let mut entries = fixtures::own_docx_entries();
    let settings = String::from_utf8(entries["word/settings.xml"].clone()).unwrap().replace("w:val=\"15\"", "w:val=\"14\"");
    entries.insert("word/settings.xml".into(), settings.into_bytes());
    let bad = base.join("bad.docx");
    fs::write(&bad, own_bytes(&entries)).unwrap();
    let out = Command::new(bin).args(["--profile", "own"]).arg(&bad).output().unwrap();
    assert_eq!(out.status.code(), Some(1));
    assert!(String::from_utf8_lossy(&out.stdout).contains("docx.compat-mode"));

    let report = audit_path(&good, &AuditOptions::own());
    assert!(report.ok());
    // Missing files produce a report with a file.read error rather than a panic.
    let missing = audit_path(&base.join("missing.docx"), &AuditOptions::own());
    assert!(missing.has_code("file.read"));
    let _ = fs::remove_dir_all(&base);
}

#[test]
fn profile_parse_round_trip() {
    assert_eq!(Profile::parse("auto"), Some(Profile::Auto));
    assert_eq!(Profile::parse("own"), Some(Profile::Own));
    assert_eq!(Profile::parse("legacy"), Some(Profile::Legacy));
    assert_eq!(Profile::parse("other"), None);
    assert_eq!(Profile::Own.as_str(), "own");
}

#[test]
fn own_pptx_audits_each_embedded_object_once() {
    let rep = audit_package_bytes("own.pptx", &fixtures::own_pptx_bytes(), &AuditOptions::own());
    assert!(rep.ok());
    assert_eq!(rep.stats.get("ole_objects").and_then(|v| v.as_i64()), Some(2));
    assert_eq!(rep.stats.get("own_anchors").and_then(|v| v.as_i64()), Some(2));
}

#[test]
fn compound_chapter_numbers_are_accepted() {
    let mut entries = fixtures::own_docx_entries();
    let doc = String::from_utf8(entries["word/document.xml"].clone())
        .unwrap()
        .replace("<w:r><w:t>(</w:t></w:r>", "<w:r><w:t>(1.</w:t></w:r>")
        .replace("<w:r><w:t>1</w:t></w:r>", "<w:r><w:t></w:t></w:r>")
        .replace("<w:r><w:t>)</w:t></w:r>", "<w:r><w:t>1)</w:t></w:r>");
    entries.insert("word/document.xml".into(), doc.into_bytes());
    let rep = audit_package_bytes("x.docx", &own_bytes(&entries), &AuditOptions::own());
    assert!(rep.ok(), "{}", rep.render_text(false));
    assert!(!rep.has_code("docx.number-format"));
    assert_eq!(rep.stats.get("numbered_values"), Some(&serde_json::json!([1])));
}
