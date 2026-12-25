//! End-to-end checks for `formularly convert to-own` on PowerPoint decks.

use std::collections::BTreeSet;
use std::path::{Path, PathBuf};
use std::process::Command;

use formularly_cli::packages::Package;
use formularly_ooxml::pptx::PptxDeck;
use serde_json::Value;

fn bin() -> &'static str {
    env!("CARGO_BIN_EXE_formularly")
}

fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .nth(3)
        .expect("repository root")
        .to_path_buf()
}

fn temp_dir(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!(
        "formularly-pptx-convert-test-{}-{name}",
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

fn read_package(path: &Path) -> Package {
    let bytes = std::fs::read(path).unwrap_or_else(|error| panic!("read {}: {error}", path.display()));
    Package::from_bytes(&bytes).expect("package")
}

fn slide_names(package: &Package) -> Vec<String> {
    let mut names: Vec<String> = package
        .names()
        .into_iter()
        .filter(|name| {
            name.starts_with("ppt/slides/slide")
                && name.ends_with(".xml")
                && !name.contains("_rels")
        })
        .collect();
    names.sort();
    names
}

fn count(haystack: &str, needle: &str) -> usize {
    haystack.matches(needle).count()
}

fn assert_own_pptx_criteria(package: &Package, equations: usize, numbered: usize) {
    let names = package.names();
    let slides = slide_names(package);
    assert!(!slides.is_empty());
    let mut joined = String::new();
    let mut total_frames = 0usize;
    let mut total_ole = 0usize;
    let mut total_progid = 0usize;
    for name in &slides {
        let slide = package.get_str(name).expect("slide XML");
        assert!(!slide.contains("oMath"), "OMML left in {name}");
        assert!(!slide.contains("a14:m"), "a14:m left in {name}");
        assert!(slide.contains("mc:AlternateContent"), "AlternateContent missing in {name}");
        total_frames += count(&slide, "<p:graphicFrame>");
        total_ole += count(&slide, "<p:oleObj ");
        total_progid += count(&slide, "progId=\"Formularly.Equation\"");
        for text in slide.split("<a:t").skip(1) {
            if let Some(start) = text.find('>') {
                if let Some(end) = text[start + 1..].find("</a:t>") {
                    joined.push_str(&text[start + 1..start + 1 + end]);
                    joined.push(' ');
                }
            }
        }
    }
    assert!(total_frames >= equations, "graphicFrame {total_frames} < {equations}");
    assert_eq!(total_frames, equations);
    assert_eq!(total_ole, equations * 2, "choice + fallback oleObj per equation");
    assert_eq!(total_progid, equations * 2);
    let media: Vec<&String> = names
        .iter()
        .filter(|name| name.starts_with("ppt/media/"))
        .collect();
    let emf: Vec<&&String> = media.iter().filter(|name| name.ends_with(".emf")).collect();
    assert_eq!(emf.len(), equations, "EMF media: {media:?}");
    assert!(
        !media
            .iter()
            .any(|name| name.ends_with(".png") || name.ends_with(".svg")),
        "legacy picture media left behind: {media:?}"
    );
    let embeddings: Vec<&String> = names
        .iter()
        .filter(|name| name.starts_with("ppt/embeddings/"))
        .collect();
    assert_eq!(embeddings.len(), equations, "embeddings: {embeddings:?}");
    let store_name = names
        .iter()
        .find(|name| {
            name.starts_with("customXml/")
                && name.ends_with(".xml")
                && !name.contains("itemProps")
                && !name.contains("_rels")
        })
        .expect("customXml store part");
    let store = package.get_str(store_name).expect("store XML");
    assert!(store.contains("<feq:equations"), "store is canonical: {store_name}");
    assert_eq!(count(&store, "<feq:equation "), equations);
    let content_types = package.get_str("[Content_Types].xml").expect("content types");
    assert!(content_types.contains("oleObject"), "OLE content type");
    assert!(content_types.contains("image/x-emf"), "EMF content type");
    assert!(content_types.contains("customXml/itemProps"));
    if numbered > 0 {
        for number in 1..=numbered {
            assert!(
                joined.contains(&format!("({number})")),
                "missing number ({number}) in text: {joined}"
            );
        }
        assert!(!joined.contains("26"), "stale number 26 in text: {joined}");
        assert!(!joined.contains("Equation Number"), "internal shape name leaked");
    }
}

fn assert_valid_package(package: &Package) {
    for name in package.names() {
        if name.ends_with(".rels") || name.ends_with(".xml") {
            let text = package.get_str(&name).unwrap_or_default();
            assert!(
                text.contains('<') || name == "docProps/thumbnail.jpeg",
                "unexpected part {name}"
            );
        }
    }
}

#[test]
fn word_equations_pptx_converts_to_own_ole_frames() {
    let dir = temp_dir("omml");
    let latex1 = r"\frac{-b\pm\sqrt{b^2-4ac}}{2a}";
    let latex2 = r"\int_{-\infty}^{\infty} e^{-x^2}\,dx = \sqrt{\pi}";

    let output = run_in(
        &dir,
        &[
            "export",
            "--format",
            "pptx",
            "--word-equations",
            "--numbered",
            "--latex",
            latex1,
            "--latex",
            latex2,
            "--out",
            "word.pptx",
            "--json",
        ],
    );
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let export = stdout_json(&output);
    assert_eq!(export["ok"], true);
    assert_eq!(export["word_equations"], true);
    assert_eq!(export["validation"]["omml_count"], 2);
    let export_ids: BTreeSet<String> = export["equations"]
        .as_array()
        .expect("equations")
        .iter()
        .map(|item| item["id"].as_str().unwrap().to_string())
        .collect();
    assert_eq!(export_ids.len(), 2);

    let word_bytes = std::fs::read(dir.join("word.pptx")).unwrap();
    let legacy = formularly_ooxml::scan::scan_package(&word_bytes).expect("scan word deck");
    assert_eq!(legacy.legacy.len(), 2);
    let legacy_boxes: Vec<(i64, i64, i64, i64)> = legacy
        .legacy
        .iter()
        .map(|eq| {
            let off = eq.offset_emu.expect("offset");
            let ext = eq.extent_emu.expect("extent");
            (off[0], off[1], ext[0], ext[1])
        })
        .collect();

    let output = run_in(
        &dir,
        &["convert", "to-own", "word.pptx", "--out", "own.pptx", "--json"],
    );
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true, "{report:#}");
    assert_eq!(report["action"], "to-own");
    assert_eq!(report["format"], "pptx");
    assert_eq!(report["converted"], 2);
    assert!(report["warnings"].as_array().unwrap().is_empty());
    assert_eq!(report["validation"]["ok"], true);
    assert_eq!(report["validation"]["omml_count"], 0);
    assert_eq!(report["validation"]["equations"], 2);
    let equations = report["equations"].as_array().expect("equations");
    assert_eq!(equations.len(), 2);
    let converted_ids: BTreeSet<String> = equations
        .iter()
        .map(|item| item["id"].as_str().unwrap().to_string())
        .collect();
    assert_eq!(converted_ids, export_ids, "existing equation ids are preserved");
    assert_eq!(equations[0]["numbered"], true);
    assert_eq!(equations[0]["number"], "(1)");
    assert_eq!(equations[1]["numbered"], true);
    assert_eq!(equations[1]["number"], "(2)");
    assert!(equations[0]["source"] == "legacy-omml");
    for (index, eq) in equations.iter().enumerate() {
        let box_tuple = (
            eq["x_emu"].as_i64().unwrap(),
            eq["y_emu"].as_i64().unwrap(),
            eq["width_emu"].as_i64().unwrap(),
            eq["height_emu"].as_i64().unwrap(),
        );
        assert_eq!(box_tuple, legacy_boxes[index], "geometry preserved for equation {index}");
    }

    let own_bytes = std::fs::read(dir.join("own.pptx")).unwrap();
    let package = Package::from_bytes(&own_bytes).expect("own package");
    assert_valid_package(&package);
    assert_own_pptx_criteria(&package, 2, 2);
    let slide = package.get_str("ppt/slides/slide1.xml").unwrap();
    assert!(slide.contains(">Equation<"), "title text preserved");

    let found = PptxDeck::open(&own_bytes)
        .expect("open own deck")
        .find_equations()
        .expect("find own equations");
    assert_eq!(found.len(), 2);
    let found_ids: BTreeSet<String> = found.iter().map(|eq| eq.id.clone()).collect();
    assert_eq!(found_ids, export_ids);
    let numbers: BTreeSet<String> = found
        .iter()
        .filter_map(|eq| eq.number_text.clone())
        .collect();
    assert_eq!(
        numbers,
        BTreeSet::from(["(1)".to_string(), "(2)".to_string()])
    );

    let inspect = stdout_json(&run_in(&dir, &["inspect", "own.pptx"]));
    assert_eq!(inspect["ok"], true);
    assert_eq!(inspect["equations"], 2);
    assert_eq!(inspect["omml_count"], 0);

    // Convert back to Word equations and to own objects again.
    let output = run_in(
        &dir,
        &["convert", "to-word", "own.pptx", "--out", "back.pptx", "--json"],
    );
    assert!(output.status.success());
    let back = stdout_json(&output);
    assert_eq!(back["ok"], true, "{back:#}");
    assert_eq!(back["converted"], 2);
    assert!(back["validation"]["omml_count"].as_u64().unwrap() >= 2);
    let output = run_in(
        &dir,
        &["convert", "to-own", "back.pptx", "--out", "own2.pptx", "--json"],
    );
    assert!(output.status.success());
    let again = stdout_json(&output);
    assert_eq!(again["ok"], true, "{again:#}");
    assert_eq!(again["converted"], 2);
    assert_eq!(again["validation"]["omml_count"], 0);
    let again_ids: BTreeSet<String> = again["equations"]
        .as_array()
        .unwrap()
        .iter()
        .map(|item| item["id"].as_str().unwrap().to_string())
        .collect();
    assert_eq!(again_ids, export_ids);
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn legacy_picture_anchor_pptx_converts_to_ole_frames() {
    let dir = temp_dir("picture");
    let fixture = repo_root().join("native/crates/formularly-ooxml/tests/fixtures/own-slides.pptx");
    assert!(fixture.is_file(), "missing fixture {}", fixture.display());

    let output = run_in(
        &dir,
        &[
            "convert",
            "to-own",
            fixture.to_str().unwrap(),
            "--out",
            "own.pptx",
            "--json",
        ],
    );
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true, "{report:#}");
    assert_eq!(report["format"], "pptx");
    assert_eq!(report["converted"], 3);
    assert!(report["warnings"].as_array().unwrap().is_empty());
    assert_eq!(report["validation"]["ok"], true);
    assert_eq!(report["validation"]["omml_count"], 0);
    let equations = report["equations"].as_array().expect("equations");
    let by_id: std::collections::BTreeMap<String, &Value> = equations
        .iter()
        .map(|item| (item["id"].as_str().unwrap().to_string(), item))
        .collect();
    assert_eq!(by_id.len(), 3);
    assert_eq!(by_id["eq_5Q207Y2DRGHS"]["numbered"], true);
    assert_eq!(by_id["eq_5Q207Y2DRGHS"]["number"], "(1)");
    assert_eq!(by_id["eq_038ZCY3HQCCV"]["numbered"], false);
    assert_eq!(by_id["eq_CNC1BG9255WW"]["numbered"], true);
    assert_eq!(by_id["eq_CNC1BG9255WW"]["number"], "(2)");
    assert_eq!(
        (
            by_id["eq_5Q207Y2DRGHS"]["x_emu"].as_i64().unwrap(),
            by_id["eq_5Q207Y2DRGHS"]["y_emu"].as_i64().unwrap(),
            by_id["eq_5Q207Y2DRGHS"]["width_emu"].as_i64().unwrap(),
            by_id["eq_5Q207Y2DRGHS"]["height_emu"].as_i64().unwrap(),
        ),
        (1_794_301, 1_845_740, 1_319_852, 368_610)
    );
    assert_eq!(
        (
            by_id["eq_038ZCY3HQCCV"]["x_emu"].as_i64().unwrap(),
            by_id["eq_038ZCY3HQCCV"]["y_emu"].as_i64().unwrap(),
            by_id["eq_038ZCY3HQCCV"]["width_emu"].as_i64().unwrap(),
            by_id["eq_038ZCY3HQCCV"]["height_emu"].as_i64().unwrap(),
        ),
        (1_609_766, 3_115_656, 1_043_049, 323_484)
    );
    assert_eq!(
        (
            by_id["eq_CNC1BG9255WW"]["x_emu"].as_i64().unwrap(),
            by_id["eq_CNC1BG9255WW"]["y_emu"].as_i64().unwrap(),
            by_id["eq_CNC1BG9255WW"]["width_emu"].as_i64().unwrap(),
            by_id["eq_CNC1BG9255WW"]["height_emu"].as_i64().unwrap(),
        ),
        (1_448_844, 4_440_924, 801_666, 361_386)
    );
    assert!(by_id["eq_038ZCY3HQCCV"]["latex"]
        .as_str()
        .unwrap()
        .contains("\\int"));

    let own_bytes = std::fs::read(dir.join("own.pptx")).unwrap();
    let package = Package::from_bytes(&own_bytes).expect("own package");
    assert_valid_package(&package);
    assert_own_pptx_criteria(&package, 3, 2);
    let found = PptxDeck::open(&own_bytes)
        .expect("open own deck")
        .find_equations()
        .expect("find own equations");
    assert_eq!(found.len(), 3);
    let numbers: std::collections::BTreeMap<String, Option<String>> = found
        .iter()
        .map(|eq| (eq.id.clone(), eq.number_text.clone()))
        .collect();
    assert_eq!(numbers["eq_5Q207Y2DRGHS"].as_deref(), Some("(1)"));
    assert_eq!(numbers["eq_038ZCY3HQCCV"], None);
    assert_eq!(numbers["eq_CNC1BG9255WW"].as_deref(), Some("(2)"));

    let validate = stdout_json(&run_in(&dir, &["validate", "own.pptx", "--json"]));
    assert_eq!(validate["ok"], true, "{validate:#}");
    assert_eq!(validate["equations"], 3);
    assert_eq!(validate["omml_count"], 0);

    let output = run_in(
        &dir,
        &["convert", "to-word", "own.pptx", "--out", "back.pptx", "--json"],
    );
    assert!(output.status.success());
    let back = stdout_json(&output);
    assert_eq!(back["ok"], true, "{back:#}");
    assert_eq!(back["converted"], 3);
    assert!(back["validation"]["omml_count"].as_u64().unwrap() >= 3);
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn multi_slide_pptx_conversion_preserves_slides_and_renumbers() {
    let dir = temp_dir("multi");
    let output = run_in(
        &dir,
        &[
            "export",
            "--format",
            "pptx",
            "--word-equations",
            "--numbered",
            "--latex",
            "x^2+y^2=z^2",
            "--latex",
            r"\sum_{n=1}^{\infty}\frac{1}{n^2}=\frac{\pi^2}{6}",
            "--out",
            "word.pptx",
            "--json",
        ],
    );
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let export = stdout_json(&output);
    let export_ids: BTreeSet<String> = export["equations"]
        .as_array()
        .unwrap()
        .iter()
        .map(|item| item["id"].as_str().unwrap().to_string())
        .collect();

    // Duplicate the generated slide into a two-slide deck with its own title.
    let mut parts = read_package(&dir.join("word.pptx"));
    let slide1 = parts.get_str("ppt/slides/slide1.xml").expect("slide1");
    let slide2 = slide1.replace("<a:t>Equation</a:t>", "<a:t>Second Slide</a:t>");
    assert_ne!(slide1, slide2);
    let rels1 = parts
        .get_str("ppt/slides/_rels/slide1.xml.rels")
        .expect("slide1 rels");
    let mut presentation = parts.get_str("ppt/presentation.xml").expect("presentation");
    presentation = presentation.replace(
        "</p:sldIdLst>",
        "<p:sldId id=\"257\" r:id=\"rId9\"/></p:sldIdLst>",
    );
    let mut presentation_rels = parts
        .get_str("ppt/_rels/presentation.xml.rels")
        .expect("presentation rels");
    presentation_rels = presentation_rels.replace(
        "</Relationships>",
        "<Relationship Id=\"rId9\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide\" Target=\"slides/slide2.xml\"/></Relationships>",
    );
    let mut content_types = parts.get_str("[Content_Types].xml").expect("content types");
    content_types = content_types.replace(
        "</Types>",
        "<Override PartName=\"/ppt/slides/slide2.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.presentationml.slide+xml\"/></Types>",
    );
    parts.set_str("ppt/slides/slide2.xml", &slide2);
    parts.set_str("ppt/slides/_rels/slide2.xml.rels", &rels1);
    parts.set_str("ppt/presentation.xml", &presentation);
    parts.set_str("ppt/_rels/presentation.xml.rels", &presentation_rels);
    parts.set_str("[Content_Types].xml", &content_types);
    let multi_bytes = parts.to_bytes().expect("write multi deck");
    std::fs::write(dir.join("multi-word.pptx"), &multi_bytes).unwrap();

    let scan = formularly_ooxml::scan::scan_package(&multi_bytes).expect("scan multi deck");
    let legacy_boxes: Vec<(String, i64, i64, i64, i64)> = scan
        .legacy
        .iter()
        .map(|eq| {
            let off = eq.offset_emu.expect("offset");
            let ext = eq.extent_emu.expect("extent");
            (eq.part.clone(), off[0], off[1], ext[0], ext[1])
        })
        .collect();
    assert_eq!(legacy_boxes.len(), 4);

    let output = run_in(
        &dir,
        &["convert", "to-own", "multi-word.pptx", "--out", "multi-own.pptx", "--json"],
    );
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true, "{report:#}");
    assert_eq!(report["converted"], 4);
    assert!(report["warnings"].as_array().unwrap().is_empty());
    assert_eq!(report["validation"]["ok"], true);
    assert_eq!(report["validation"]["omml_count"], 0);
    let equations = report["equations"].as_array().unwrap();
    assert_eq!(equations.len(), 4);
    let slides: Vec<u64> = equations.iter().map(|eq| eq["slide"].as_u64().unwrap()).collect();
    assert_eq!(slides, vec![1, 1, 2, 2]);
    let numbers: Vec<&str> = equations
        .iter()
        .map(|eq| eq["number"].as_str().unwrap())
        .collect();
    assert_eq!(numbers, vec!["(1)", "(2)", "(3)", "(4)"]);
    for (index, eq) in equations.iter().enumerate() {
        let box_tuple = (
            eq["x_emu"].as_i64().unwrap(),
            eq["y_emu"].as_i64().unwrap(),
            eq["width_emu"].as_i64().unwrap(),
            eq["height_emu"].as_i64().unwrap(),
        );
        assert_eq!(
            (legacy_boxes[index].1, legacy_boxes[index].2, legacy_boxes[index].3, legacy_boxes[index].4),
            box_tuple,
            "geometry preserved on equation {index}"
        );
    }
    let ids_in_report: BTreeSet<String> = equations
        .iter()
        .map(|eq| eq["id"].as_str().unwrap().to_string())
        .collect();
    assert_eq!(ids_in_report, export_ids);

    let own_bytes = std::fs::read(dir.join("multi-own.pptx")).unwrap();
    let package = Package::from_bytes(&own_bytes).expect("own package");
    assert_valid_package(&package);
    let slide_names = slide_names(&package);
    assert_eq!(slide_names.len(), 2);
    let slide1_out = package.get_str("ppt/slides/slide1.xml").unwrap();
    let slide2_out = package.get_str("ppt/slides/slide2.xml").unwrap();
    assert!(slide1_out.contains(">Equation<"));
    assert!(slide2_out.contains(">Second Slide<"));
    for name in &slide_names {
        let slide = package.get_str(name).unwrap();
        assert_eq!(count(&slide, "<p:graphicFrame>"), 2, "{name}");
        assert_eq!(count(&slide, "progId=\"Formularly.Equation\""), 4, "{name}");
        assert!(!slide.contains("oMath"), "{name}");
        assert!(!slide.contains("a14:m"), "{name}");
    }
    let emfs = package
        .names()
        .into_iter()
        .filter(|name| name.starts_with("ppt/media/") && name.ends_with(".emf"))
        .count();
    assert_eq!(emfs, 4);
    let embeddings = package
        .names()
        .into_iter()
        .filter(|name| name.starts_with("ppt/embeddings/"))
        .count();
    assert_eq!(embeddings, 4);
    let found = PptxDeck::open(&own_bytes)
        .expect("open multi own")
        .find_equations()
        .expect("find own");
    assert_eq!(found.len(), 4);
    let found_numbers: BTreeSet<String> = found
        .iter()
        .filter_map(|eq| eq.number_text.clone())
        .collect();
    assert_eq!(
        found_numbers,
        BTreeSet::from([
            "(1)".to_string(),
            "(2)".to_string(),
            "(3)".to_string(),
            "(4)".to_string()
        ])
    );
    let validate = stdout_json(&run_in(&dir, &["validate", "multi-own.pptx", "--json"]));
    assert_eq!(validate["ok"], true, "{validate:#}");
    assert_eq!(validate["omml_count"], 0);
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn unnumbered_word_equations_pptx_converts_without_inventing_numbers() {
    let dir = temp_dir("unnumbered");
    let output = run_in(
        &dir,
        &[
            "export",
            "--format",
            "pptx",
            "--word-equations",
            "--latex",
            r"\int_{-\infty}^{\infty} e^{-x^2}\,dx = \sqrt{\pi}",
            "--out",
            "word.pptx",
            "--json",
        ],
    );
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let output = run_in(
        &dir,
        &["convert", "to-own", "word.pptx", "--out", "own.pptx", "--json"],
    );
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true, "{report:#}");
    assert_eq!(report["converted"], 1);
    assert_eq!(report["validation"]["ok"], true);
    assert_eq!(report["validation"]["omml_count"], 0);
    let eq = &report["equations"][0];
    assert_eq!(eq["numbered"], false);
    assert!(eq["number"].is_null());
    assert!(eq["latex"].as_str().unwrap().contains("\\int"));
    let bytes = std::fs::read(dir.join("own.pptx")).unwrap();
    let package = Package::from_bytes(&bytes).expect("own package");
    assert_valid_package(&package);
    assert_own_pptx_criteria(&package, 1, 0);
    let slide = package.get_str("ppt/slides/slide1.xml").unwrap();
    assert!(!slide.contains("(1)"), "unnumbered slide has no number text");
    let _ = std::fs::remove_dir_all(&dir);
}
