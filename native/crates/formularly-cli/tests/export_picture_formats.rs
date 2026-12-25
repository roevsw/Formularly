//! Picture carriers and geometry of exported own-equation documents.
//!
//! The slide frame, the emitted picture and the payload `render` record must
//! agree at the requested font size, and the PNG carrier must carry the sealed
//! equation payload for hosts that do not draw Windows metafiles.

use serde_json::Value;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::Command;

fn bin() -> &'static str {
    env!("CARGO_BIN_EXE_formularly")
}

fn temp_dir(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!(
        "formularly-picture-test-{}-{name}",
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

fn zip_entry(path: &Path, name: &str) -> Vec<u8> {
    let data = std::fs::read(path).expect("read package");
    let mut archive = zip::ZipArchive::new(std::io::Cursor::new(data)).expect("open package");
    let mut file = archive
        .by_name(name)
        .unwrap_or_else(|_| panic!("missing package part {name}"));
    let mut out = Vec::new();
    file.read_to_end(&mut out).expect("read package part");
    out
}

fn zip_names(path: &Path) -> Vec<String> {
    let data = std::fs::read(path).expect("read package");
    let mut archive = zip::ZipArchive::new(std::io::Cursor::new(data)).expect("open package");
    let mut names = Vec::new();
    for index in 0..archive.len() {
        let file = archive.by_index(index).expect("package part");
        if !file.is_dir() {
            names.push(file.name().to_string());
        }
    }
    names.sort();
    names
}

fn has_png_equation_chunk(bytes: &[u8]) -> bool {
    bytes.windows(20).any(|window| window == b"formularly.equation\0")
}

#[test]
fn powerpoint_equations_are_laid_out_at_the_export_font_size() {
    let dir = temp_dir("pptx-size");
    let out = run_in(
        &dir,
        &[
            "export",
            "--format",
            "pptx",
            "--latex",
            r"x=\frac{-b\pm\sqrt{b^2-4ac}}{2a}",
            "--out",
            "deck.pptx",
        ],
    );
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
    let report = stdout_json(&out);
    let id = report["equations"][0]["id"].as_str().expect("id").to_string();

    // The default slide equation size is 28 pt, the size the export reports.
    let inspected = stdout_json(&run_in(&dir, &["inspect", "deck.pptx"]));
    let render = &inspected["own_equations"][0]["render"];
    assert!(
        (render["font_size_pt"].as_f64().unwrap() - 28.0).abs() < 0.01,
        "export says 28 pt: {render}"
    );
    let payload_width = render["width_pt"].as_f64().unwrap();
    let payload_height = render["height_pt"].as_f64().unwrap();

    // The slide frame must match the payload's point size, not a smaller
    // default-size picture.
    let slide = String::from_utf8(zip_entry(&dir.join("deck.pptx"), "ppt/slides/slide1.xml")).unwrap();
    let frame_start = slide.find("<p:xfrm>").expect("graphicFrame transform");
    let frame = &slide[frame_start..];
    let ext_start = frame.find("<a:ext ").expect("extent");
    let ext_tag = &frame[ext_start..frame[ext_start..].find("/>").unwrap() + ext_start];
    let cx: f64 = ext_tag
        .split("cx=\"")
        .nth(1)
        .and_then(|rest| rest.split('"').next())
        .unwrap()
        .parse::<f64>()
        .unwrap();
    let cy: f64 = ext_tag
        .split("cy=\"")
        .nth(1)
        .and_then(|rest| rest.split('"').next())
        .unwrap()
        .parse::<f64>()
        .unwrap();
    assert!(
        (cx / 12700.0 - payload_width).abs() < 0.05,
        "frame width {} pt vs payload {} pt",
        cx / 12700.0,
        payload_width
    );
    assert!(
        (cy / 12700.0 - payload_height).abs() < 0.05,
        "frame height {} pt vs payload {} pt",
        cy / 12700.0,
        payload_height
    );

    // The EMF header bounds follow the same geometry.
    let emf = zip_entry(&dir.join("deck.pptx"), "ppt/media/image1.emf");
    let right = i32::from_le_bytes([emf[16], emf[17], emf[18], emf[19]]) as f64;
    let bottom = i32::from_le_bytes([emf[20], emf[21], emf[22], emf[23]]) as f64;
    assert!((right / 32.0 - payload_width).abs() < 0.05, "EMF width {}", right / 32.0);
    assert!((bottom / 32.0 - payload_height).abs() < 0.05, "EMF height {}", bottom / 32.0);
    assert!(!id.is_empty());

    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn powerpoint_png_picture_carries_the_payload_and_validates() {
    let dir = temp_dir("pptx-png");
    let out = run_in(
        &dir,
        &[
            "export",
            "--format",
            "pptx",
            "--picture",
            "png",
            "--latex",
            r"E=mc^2",
            "--out",
            "deck.pptx",
        ],
    );
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
    let report = stdout_json(&out);
    assert_eq!(report["picture"], "png");
    let validation = &report["validation"];
    assert_eq!(validation["ok"], true, "{validation}");
    let media = validation["media"].as_array().unwrap();
    assert!(media.iter().any(|value| value.as_str().unwrap().ends_with(".png")), "{media:?}");
    let names = zip_names(&dir.join("deck.pptx"));
    assert!(names.iter().any(|name| name == "ppt/media/image1.png"), "{names:?}");
    let png = zip_entry(&dir.join("deck.pptx"), "ppt/media/image1.png");
    assert_eq!(&png[..8], b"\x89PNG\r\n\x1a\n");
    assert!(has_png_equation_chunk(&png));
    let slide = String::from_utf8(zip_entry(&dir.join("deck.pptx"), "ppt/slides/slide1.xml")).unwrap();
    assert!(slide.contains("r:embed=\"rId3\""), "picture relationship kept");
    let rels = String::from_utf8(zip_entry(&dir.join("deck.pptx"), "ppt/slides/_rels/slide1.xml.rels")).unwrap();
    assert!(rels.contains("Target=\"../media/image1.png\""), "{rels}");
    let inspected = stdout_json(&run_in(&dir, &["inspect", "deck.pptx"]));
    assert_eq!(inspected["own_equations"][0]["payload_valid"], true);
    assert!(inspected["media"]
        .as_array()
        .unwrap()
        .iter()
        .any(|value| value.as_str().unwrap_or("").ends_with(".png")));

    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn word_png_picture_carries_the_payload_and_validates() {
    let dir = temp_dir("docx-png");
    let out = run_in(
        &dir,
        &[
            "export",
            "--format",
            "docx",
            "--picture",
            "png",
            "--latex",
            r"a^2+b^2=c^2",
            "--out",
            "eq.docx",
        ],
    );
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
    let report = stdout_json(&out);
    assert_eq!(report["picture"], "png");
    let id = report["equations"][0]["id"].as_str().unwrap().to_string();
    let validation = &report["validation"];
    assert_eq!(validation["ok"], true, "{validation}");
    let media = validation["media"].as_array().unwrap();
    assert!(media.iter().any(|value| value.as_str().unwrap().ends_with(".png")), "{media:?}");
    let names = zip_names(&dir.join("eq.docx"));
    let part = format!("word/media/eqe_{id}.png");
    assert!(names.iter().any(|name| name == &part), "{names:?}");
    let png = zip_entry(&dir.join("eq.docx"), &part);
    assert!(has_png_equation_chunk(&png));
    let types = String::from_utf8(zip_entry(&dir.join("eq.docx"), "[Content_Types].xml")).unwrap();
    assert!(types.contains("Extension=\"png\""), "{types}");
    assert!(types.contains("ContentType=\"image/png\""), "{types}");
    let rels = String::from_utf8(zip_entry(&dir.join("eq.docx"), "word/_rels/document.xml.rels")).unwrap();
    assert!(rels.contains(&format!("Target=\"media/eqe_{id}.png\"")), "{rels}");
    let inspected = stdout_json(&run_in(&dir, &["inspect", "eq.docx"]));
    assert_eq!(inspected["own_equations"][0]["payload_valid"], true);

    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn word_wmf_picture_is_written_with_its_type() {
    let dir = temp_dir("docx-wmf");
    let out = run_in(
        &dir,
        &[
            "export",
            "--format",
            "docx",
            "--picture",
            "wmf",
            "--latex",
            "y=1",
            "--out",
            "eq.docx",
        ],
    );
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
    let report = stdout_json(&out);
    let id = report["equations"][0]["id"].as_str().unwrap().to_string();
    let names = zip_names(&dir.join("eq.docx"));
    let part = format!("word/media/eqe_{id}.wmf");
    assert!(names.iter().any(|name| name == &part), "{names:?}");
    assert_eq!(&zip_entry(&dir.join("eq.docx"), &part)[..2], &[0xD7, 0xCD]);

    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn export_rejects_unknown_picture_formats() {
    let dir = temp_dir("bad-picture");
    let out = run_in(
        &dir,
        &["export", "--format", "docx", "--picture", "gif", "--latex", "x", "--out", "x.docx"],
    );
    assert_eq!(out.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&out.stderr).contains("--picture"));

    let _ = std::fs::remove_dir_all(&dir);
}
