//! Stacked-line equations exported and opened again through the binary.

use formularly_ooxml::scan::scan_package;
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::process::Command;

fn bin() -> &'static str {
    env!("CARGO_BIN_EXE_formularly")
}

fn temp_dir(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("formularly-lines-test-{}-{name}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).expect("create temp dir");
    dir
}

fn run_in(dir: &Path, args: &[&str]) -> std::process::Output {
    Command::new(bin())
        .current_dir(dir)
        .env("FORMULARLY_NO_BROWSER", "1")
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

fn lines_ast() -> Value {
    json!({
        "version": 1,
        "type": "math",
        "style": "display",
        "children": [{
            "type": "lines",
            "lines": [
                [{"type": "char", "value": "x", "role": "variable"},
                 {"type": "char", "value": "=", "role": "relation"},
                 {"type": "char", "value": "1", "role": "number"}],
                [{"type": "char", "value": "y", "role": "variable"},
                 {"type": "char", "value": "+", "role": "operator"},
                 {"type": "char", "value": "2", "role": "number"},
                 {"type": "char", "value": "=", "role": "relation"},
                 {"type": "char", "value": "3", "role": "number"}],
                [{"type": "char", "value": "z", "role": "variable"},
                 {"type": "char", "value": "=", "role": "relation"},
                 {"type": "char", "value": "4", "role": "number"}]
            ],
            "align": "at=",
            "valign": "center",
            "props": {}
        }]
    })
}

fn single_line_ast() -> Value {
    json!({
        "version": 1,
        "type": "math",
        "style": "display",
        "children": [
            {"type": "char", "value": "x", "role": "variable"},
            {"type": "char", "value": "=", "role": "relation"},
            {"type": "char", "value": "1", "role": "number"}
        ]
    })
}

#[test]
fn exported_docx_and_pptx_hold_stacked_lines_as_one_equation_and_reopen() {
    let dir = temp_dir("docx-pptx");
    let eqe = dir.join("lines.eqe");
    std::fs::write(&eqe, serde_json::to_string(&lines_ast()).unwrap()).unwrap();
    let one = dir.join("one.eqe");
    std::fs::write(&one, serde_json::to_string(&single_line_ast()).unwrap()).unwrap();

    for format in ["docx", "pptx"] {
        let out = dir.join(format!("lines.{format}"));
        let export = run_in(
            &dir,
            &["export", "--format", format, "--input", eqe.to_str().unwrap(), "--out", out.to_str().unwrap()],
        );
        assert!(export.status.success(), "{format}: {}", String::from_utf8_lossy(&export.stderr));
        let result = stdout_json(&export);
        assert_eq!(result["ok"], true, "{format}: {result}");
        assert_eq!(result["count"], 1, "{format}");
        assert_eq!(result["validation"]["ok"], true, "{format}: {}", result["validation"]);
        assert_eq!(result["validation"]["equations"], 1, "{format}");

        let validate = run_in(&dir, &["validate", out.to_str().unwrap()]);
        assert!(validate.status.success(), "{format}: {}", String::from_utf8_lossy(&validate.stdout));

        // Opening the package reads the payload back out of the embedded object.
        let bytes = std::fs::read(&out).unwrap();
        let report = scan_package(&bytes).expect("scan exported package");
        assert_eq!(report.own.len(), 1, "{format}");
        let own = &report.own[0];
        assert!(own.payload_valid, "{format}: {:?}", own.payload_issues);
        assert!(own.canonical_roundtrip, "{format}: canonical payload round trip");
        let payload = own.payload.as_ref().expect("payload");
        assert_eq!(payload["format"], "formularly-equation");
        let node = &payload["ast"]["children"][0];
        assert_eq!(node["type"], "lines", "{format}");
        assert_eq!(node["align"], "at=", "{format}");
        assert_eq!(node["valign"], "center", "{format}");
        assert_eq!(node["lines"].as_array().unwrap().len(), 3, "{format}");
        assert_eq!(node["lines"][1].as_array().unwrap().len(), 5, "{format}");
        assert_eq!(payload["latex"], "\\begin{aligned} x & =1 \\\\ y+2 & =3 \\\\ z & =4 \\end{aligned}");

        // The equation is one object, not one per line.
        let document = if format == "docx" { "word/document.xml" } else { "ppt/slides/slide1.xml" };
        let data = std::fs::read(&out).unwrap();
        let mut archive = zip::ZipArchive::new(std::io::Cursor::new(data)).unwrap();
        let mut xml = String::new();
        use std::io::Read as _;
        archive.by_name(document).unwrap().read_to_string(&mut xml).unwrap();
        if format == "docx" {
            assert_eq!(xml.matches("<w:object").count(), 1, "one picture anchor");
            assert!(xml.contains("Formularly.Equation"));
        } else {
            assert_eq!(xml.matches("<p:graphicFrame").count(), 1, "one equation frame");
        }
    }

    // Exporting the Word-equation form writes a single m:eqArr with align marks.
    let word_doc = dir.join("lines-word.docx");
    let export = run_in(
        &dir,
        &[
            "export", "--format", "docx", "--word-equations", "--input", eqe.to_str().unwrap(),
            "--out", word_doc.to_str().unwrap(),
        ],
    );
    assert!(export.status.success(), "{}", String::from_utf8_lossy(&export.stderr));
    let result = stdout_json(&export);
    assert_eq!(result["validation"]["ok"], true, "{result}");
    let mut archive = zip::ZipArchive::new(std::io::Cursor::new(std::fs::read(&word_doc).unwrap())).unwrap();
    let mut document = String::new();
    use std::io::Read as _;
    archive.by_name("word/document.xml").unwrap().read_to_string(&mut document).unwrap();
    assert!(document.contains("<m:eqArr>"), "Word equation array");
    assert!(document.contains("&amp;"), "alignment mark in the Word equation");
    assert_eq!(document.matches("<m:eqArr>").count(), 1, "one equation array");

    // Pictures and LaTeX keep the stacked lines together.
    let latex = run_in(&dir, &["export", "--format", "latex", "--input", eqe.to_str().unwrap()]);
    assert!(latex.status.success(), "{}", String::from_utf8_lossy(&latex.stderr));
    let latex_text = String::from_utf8_lossy(&latex.stdout).trim().to_string();
    assert_eq!(latex_text, "\\begin{aligned} x & =1 \\\\ y+2 & =3 \\\\ z & =4 \\end{aligned}");

    let svg = dir.join("lines.svg");
    let export = run_in(&dir, &["export", "--format", "svg", "--input", eqe.to_str().unwrap(), "--out", svg.to_str().unwrap()]);
    assert!(export.status.success(), "{}", String::from_utf8_lossy(&export.stderr));
    let svg_text = std::fs::read_to_string(&svg).unwrap();
    assert!(svg_text.starts_with("<svg "), "{}", &svg_text[..60.min(svg_text.len())]);
    assert!(svg_text.contains("viewBox="));
    assert!(svg_text.contains("formularly-equation"));

    let png = dir.join("lines.png");
    let export = run_in(&dir, &["export", "--format", "png", "--input", eqe.to_str().unwrap(), "--out", png.to_str().unwrap(), "--fontsize", "24"]);
    assert!(export.status.success(), "{}", String::from_utf8_lossy(&export.stderr));
    let png_bytes = std::fs::read(&png).unwrap();
    assert_eq!(&png_bytes[..8], b"\x89PNG\r\n\x1a\n");
    assert!(png_bytes.windows(20).any(|window| window == b"formularly.equation\0"));
    let png_one = dir.join("one.png");
    let export_one = run_in(&dir, &["export", "--format", "png", "--input", one.to_str().unwrap(), "--out", png_one.to_str().unwrap(), "--fontsize", "24"]);
    assert!(export_one.status.success(), "{}", String::from_utf8_lossy(&export_one.stderr));
    let one_bytes = std::fs::read(&png_one).unwrap();
    let height = |bytes: &[u8]| u32::from_be_bytes([bytes[20], bytes[21], bytes[22], bytes[23]]);
    assert!(height(&png_bytes) > height(&one_bytes) * 2, "stacked picture {}", height(&png_bytes));
    let _ = std::fs::remove_dir_all(&dir);
}
