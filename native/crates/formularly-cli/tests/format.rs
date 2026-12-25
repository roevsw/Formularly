//! End-to-end tests of the `formularly format` command.

use serde_json::Value;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::Command;

fn bin() -> &'static str {
    env!("CARGO_BIN_EXE_formularly")
}

fn temp_dir(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!(
        "formularly-format-test-{}-{name}",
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

fn zip_text(path: &Path, name: &str) -> String {
    String::from_utf8(zip_entry(path, name)).expect("utf-8 package part")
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

fn slides_xml(path: &Path) -> String {
    let mut out = String::new();
    for name in zip_names(path) {
        if name.starts_with("ppt/slides/slide")
            && name.ends_with(".xml")
            && !name.contains("_rels")
        {
            out.push_str(&zip_text(path, &name));
            out.push('\n');
        }
    }
    out
}

fn attr_in_tag(tag: &str, attr: &str) -> Option<String> {
    let needle = format!("{attr}=\"");
    let start = tag.find(&needle)? + needle.len();
    let rest = &tag[start..];
    let end = rest.find('"')?;
    Some(rest[..end].to_string())
}

fn attr_values(xml: &str, element: &str, attr: &str) -> Vec<String> {
    let open = format!("<{element}");
    let mut out = Vec::new();
    let mut cursor = 0usize;
    while let Some(position) = xml[cursor..].find(&open) {
        let start = cursor + position;
        let end = xml[start..]
            .find('>')
            .map(|offset| start + offset + 1)
            .unwrap_or(xml.len());
        if let Some(value) = attr_in_tag(&xml[start..end], attr) {
            out.push(value);
        }
        cursor = end;
    }
    out
}

fn element_texts(xml: &str, element: &str) -> Vec<String> {
    let open = format!("<{element}");
    let close = format!("</{element}>");
    let mut out = Vec::new();
    let mut cursor = 0usize;
    while let Some(position) = xml[cursor..].find(&open) {
        let tag_start = cursor + position;
        let after_name = tag_start + open.len();
        let Some(tag_end_rel) = xml[after_name..].find('>') else {
            break;
        };
        let tag_end = after_name + tag_end_rel;
        if xml[..tag_end].ends_with('/') {
            cursor = tag_end + 1;
            continue;
        }
        let start = tag_end + 1;
        let Some(relative_end) = xml[start..].find(&close) else {
            break;
        };
        out.push(xml[start..start + relative_end].to_string());
        cursor = start + relative_end + close.len();
    }
    out
}

fn own_payload(path: &Path, id: &str) -> Value {
    let bytes = std::fs::read(path).expect("read document");
    let report = formularly_ooxml::scan::scan_package(&bytes).expect("scan package");
    report
        .own
        .iter()
        .find(|entry| {
            entry.eq_id.as_deref() == Some(id)
                || entry
                    .payload
                    .as_ref()
                    .and_then(|payload| payload.get("id"))
                    .and_then(Value::as_str)
                    == Some(id)
        })
        .and_then(|entry| entry.payload.clone())
        .unwrap_or_else(|| panic!("equation {id} has no payload in {}", path.display()))
}

fn number(value: &Value) -> f64 {
    value.as_f64().unwrap_or_else(|| panic!("not a number: {value}"))
}

#[test]
fn format_rewrites_equations_in_docx_and_pptx() {
    let dir = temp_dir("format-main");
    std::fs::write(
        dir.join("equations.json"),
        r#"[{"latex":"x^2+1","inline":true},{"latex":"\\frac{a}{b}","inline":false}]"#,
    )
    .expect("write equation input");
    let out = run_in(
        &dir,
        &[
            "export",
            "--format",
            "docx",
            "--input",
            "equations.json",
            "--numbered",
            "--out",
            "equations.docx",
        ],
    );
    assert!(
        out.status.success(),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    let out = run_in(
        &dir,
        &[
            "export",
            "--format",
            "pptx",
            "--latex",
            "x^2+1=0",
            "--latex",
            "\\frac{a}{b}",
            "--numbered",
            "--out",
            "slides.pptx",
        ],
    );
    assert!(
        out.status.success(),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );

    for (format, source_name, target_name) in [
        ("docx", "equations.docx", "equations.formatted.docx"),
        ("pptx", "slides.pptx", "slides.formatted.pptx"),
    ] {
        let source = dir.join(source_name);
        let target = dir.join(target_name);
        let before = stdout_json(&run_in(&dir, &["inspect", source_name]));
        assert_eq!(before["ok"], true, "{format} before ok");
        let before_equations = before["own_equations"]
            .as_array()
            .expect("own equations")
            .clone();
        assert_eq!(before_equations.len(), 2, "{format} equation count");
        let ids: Vec<String> = before_equations
            .iter()
            .map(|entry| entry["id"].as_str().expect("equation id").to_string())
            .collect();
        let latex: Vec<String> = before_equations
            .iter()
            .map(|entry| entry["latex"].as_str().expect("equation latex").to_string())
            .collect();
        // PowerPoint slides use the readable minimum slide size (28 pt); Word
        // documents keep the 12 pt inline body size.
        let initial_size = if format == "pptx" { 28.0 } else { 12.0 };
        for entry in &before_equations {
            assert_eq!(entry["rev"], 1, "{format} initial revision");
            assert_eq!(
                number(&entry["render"]["font_size_pt"]),
                initial_size,
                "{format} initial font size"
            );
            assert_eq!(entry["render"]["color"], "#111827", "{format} initial colour");
        }

        // Structural details that must survive formatting.
        let (before_doc, before_slides) = if format == "docx" {
            (zip_text(&source, "word/document.xml"), String::new())
        } else {
            (String::new(), slides_xml(&source))
        };
        let before_emf: Vec<Vec<u8>> = ids
            .iter()
            .map(|id| {
                let part = if format == "docx" {
                    format!("word/media/eqe_{id}.emf")
                } else {
                    String::new()
                };
                if part.is_empty() {
                    Vec::new()
                } else {
                    zip_entry(&source, &part)
                }
            })
            .collect();
        let before_pptx_media: Vec<Vec<u8>> = if format == "pptx" {
            let media_names: Vec<String> = zip_names(&source)
                .into_iter()
                .filter(|name| name.starts_with("ppt/media/"))
                .collect();
            media_names
                .iter()
                .map(|name| zip_entry(&source, name))
                .collect()
        } else {
            Vec::new()
        };

        let out = run_in(
            &dir,
            &[
                "format",
                source_name,
                "--size",
                "18",
                "--color",
                "#FF0000",
                "--out",
                target_name,
                "--json",
            ],
        );
        assert!(
            out.status.success(),
            "{format} format failed: {}",
            String::from_utf8_lossy(&out.stderr)
        );
        let report = stdout_json(&out);
        assert_eq!(report["ok"], true, "{format} report ok");
        assert_eq!(report["file"], target_name, "{format} report file");
        assert_eq!(report["format"], format, "{format} report format");
        assert_eq!(report["validation"]["ok"], true, "{format} validation ok");
        let formatted = report["formatted"].as_array().expect("formatted list");
        assert_eq!(formatted.len(), 2, "{format} formatted count");

        let after = stdout_json(&run_in(&dir, &["inspect", target_name]));
        assert_eq!(after["ok"], true, "{format} after ok");
        assert_eq!(after["omml_count"], 0, "{format} no OMML");
        let after_equations = after["own_equations"].as_array().expect("own equations");
        assert_eq!(after_equations.len(), 2, "{format} after count");
        let before_by_id = |id: &str| -> Value {
            before_equations
                .iter()
                .find(|entry| entry["id"].as_str() == Some(id))
                .unwrap_or_else(|| panic!("{format}: missing source equation {id}"))
                .clone()
        };
        let formatted_by_id = |id: &str| -> Value {
            formatted
                .iter()
                .find(|entry| entry["id"].as_str() == Some(id))
                .unwrap_or_else(|| panic!("{format}: missing formatted report entry {id}"))
                .clone()
        };
        assert_eq!(after_equations.len(), before_equations.len());
        for entry in after_equations {
            let id = entry["id"].as_str().expect("equation id").to_string();
            assert!(ids.contains(&id), "{format} id preserved: {id}");
            let before_entry = before_by_id(&id);
            let formatted_entry = formatted_by_id(&id);
            assert_eq!(entry["latex"], before_entry["latex"], "{format} latex preserved");
            assert_eq!(entry["rev"], 2, "{format} revision bumped");
            assert_eq!(entry["payload_valid"], true, "{format} payload valid");
            assert_eq!(
                number(&entry["render"]["font_size_pt"]),
                18.0,
                "{format} render font size"
            );
            assert_eq!(entry["render"]["color"], "#ff0000", "{format} render colour");
            // The requested size is 18 pt: Word exports start at 12 pt and grow,
            // while PowerPoint slides start at the 28 pt slide minimum and shrink.
            if format == "docx" {
                assert!(
                    number(&entry["render"]["width_pt"])
                        > number(&before_entry["render"]["width_pt"]),
                    "{format} width grows with font size"
                );
                assert!(
                    number(&entry["render"]["height_pt"])
                        > number(&before_entry["render"]["height_pt"]),
                    "{format} height grows with font size"
                );
            } else {
                assert!(
                    number(&entry["render"]["width_pt"])
                        < number(&before_entry["render"]["width_pt"]),
                    "{format} width follows the requested smaller size"
                );
                assert!(
                    number(&entry["render"]["height_pt"])
                        < number(&before_entry["render"]["height_pt"]),
                    "{format} height follows the requested smaller size"
                );
            }
            assert_eq!(formatted_entry["id"], id.as_str());
            assert_eq!(number(&formatted_entry["size_pt"]), 18.0);
            assert_eq!(formatted_entry["color"], "#ff0000");
            assert_eq!(formatted_entry["rev"], 2);
            assert_eq!(
                number(&formatted_entry["width_pt"]),
                number(&entry["render"]["width_pt"]),
                "{format} reported width matches render record"
            );
            assert_eq!(
                number(&formatted_entry["height_pt"]),
                number(&entry["render"]["height_pt"]),
                "{format} reported height matches render record"
            );
            let payload = own_payload(&target, &id);
            let before_payload = own_payload(&source, &id);
            assert_eq!(payload["id"], id.as_str());
            assert_eq!(payload["latex"], before_payload["latex"]);
            assert_eq!(payload["kind"], before_payload["kind"]);
            assert_eq!(payload["ast"]["children"], before_payload["ast"]["children"]);
            assert_eq!(payload["rev"], 2);
            assert_eq!(number(&payload["style"]["fontSize"]), 18.0);
            assert_eq!(number(&payload["style"]["size_pt"]), 18.0);
            assert_eq!(payload["style"]["color"], "#ff0000");
            assert_eq!(number(&payload["render"]["font_size_pt"]), 18.0);
            assert_eq!(payload["render"]["color"], "#ff0000");
        }

        let validate = run_in(&dir, &["validate", target_name]);
        assert!(
            validate.status.success(),
            "{format} validate failed: {}",
            String::from_utf8_lossy(&validate.stderr)
        );
        assert_eq!(stdout_json(&validate)["ok"], true);

        if format == "docx" {
            let after_doc = zip_text(&target, "word/document.xml");
            assert_eq!(
                attr_values(&after_doc, "o:OLEObject", "ObjectID"),
                attr_values(&before_doc, "o:OLEObject", "ObjectID"),
                "docx object identifiers preserved"
            );
            assert_eq!(
                attr_values(&after_doc, "o:OLEObject", "ShapeID"),
                attr_values(&before_doc, "o:OLEObject", "ShapeID"),
                "docx shape identifiers preserved"
            );
            assert_eq!(
                attr_values(&after_doc, "o:OLEObject", "r:id"),
                attr_values(&before_doc, "o:OLEObject", "r:id"),
                "docx object relationships preserved"
            );
            assert_eq!(
                attr_values(&after_doc, "v:imagedata", "r:id"),
                attr_values(&before_doc, "v:imagedata", "r:id"),
                "docx picture relationships preserved"
            );
            assert_eq!(
                attr_values(&after_doc, "w:bookmarkStart", "w:name"),
                attr_values(&before_doc, "w:bookmarkStart", "w:name"),
                "docx numbering bookmarks preserved"
            );
            assert_eq!(
                before_doc.matches("SEQ ").count(),
                after_doc.matches("SEQ ").count(),
                "docx SEQ fields preserved"
            );
            assert_eq!(
                before_doc.matches("<w:object ").count(),
                2,
                "docx object anchors before"
            );
            assert_eq!(
                after_doc.matches("<w:object ").count(),
                2,
                "docx object anchors after"
            );
            assert!(after_doc.contains("<o:OLEObject"), "docx OLE object present");
            assert!(after_doc.contains("ProgID=\"Formularly.Equation\""));
            assert!(after_doc.contains("<w:position w:val=\""), "docx baseline");
            assert!(after_doc.contains("<w:tab "), "docx tab stops");
            assert!(!after_doc.contains("m:oMath"), "docx has no OMML");
            assert!(!after_doc.contains("sdtLocked"), "docx has no locked content controls");
            let content_types = zip_text(&target, "[Content_Types].xml");
            assert!(content_types.contains("oleObject"), "docx content type oleObject");
            assert!(content_types.contains("emf"), "docx content type emf");
            let settings = zip_text(&target, "word/settings.xml");
            assert!(settings.contains("compatibilityMode"), "docx compatibility mode");
            let names = zip_names(&target);
            assert!(
                names.iter().any(|name| name.starts_with("customXml/")),
                "docx customXml store present"
            );
            for (index, id) in ids.iter().enumerate() {
                let name = format!("word/embeddings/eqe_{id}.bin");
                assert!(names.contains(&name), "docx embedding {name}");
                let new_emf = zip_entry(&target, &format!("word/media/eqe_{id}.emf"));
                assert_eq!(&new_emf[..4], &[1, 0, 0, 0], "docx EMF signature");
                assert_ne!(new_emf, before_emf[index], "docx EMF redrawn");
            }
        } else {
            let after_slides = slides_xml(&target);
            assert_eq!(
                attr_values(&after_slides, "p:cNvPr", "name"),
                attr_values(&before_slides, "p:cNvPr", "name"),
                "pptx shape names preserved"
            );
            assert_eq!(
                attr_values(&after_slides, "p:cNvPr", "id"),
                attr_values(&before_slides, "p:cNvPr", "id"),
                "pptx shape identifiers preserved"
            );
            assert_eq!(
                attr_values(&after_slides, "a:off", "y"),
                attr_values(&before_slides, "a:off", "y"),
                "pptx vertical position preserved"
            );
            assert_eq!(
                attr_values(&after_slides, "p:oleObj", "r:id"),
                attr_values(&before_slides, "p:oleObj", "r:id"),
                "pptx object relationships preserved"
            );
            assert_eq!(
                attr_values(&after_slides, "a:blip", "r:embed"),
                attr_values(&before_slides, "a:blip", "r:embed"),
                "pptx picture relationships preserved"
            );
            assert_eq!(
                element_texts(&after_slides, "a:t"),
                element_texts(&before_slides, "a:t"),
                "pptx text including equation numbers preserved"
            );
            let texts = element_texts(&after_slides, "a:t");
            assert!(texts.iter().any(|text| text == "(1)"), "pptx number (1)");
            assert!(texts.iter().any(|text| text == "(2)"), "pptx number (2)");
            assert!(after_slides.contains("mc:AlternateContent"), "pptx AlternateContent");
            assert!(after_slides.contains("progId=\"Formularly.Equation\""));
            assert!(!after_slides.contains("a14:m"), "pptx has no a14:m maths");
            assert!(!after_slides.contains("oMath"), "pptx has no OMML");
            let names = zip_names(&target);
            assert_eq!(
                names,
                zip_names(&source),
                "pptx package part names preserved"
            );
            let new_media: Vec<Vec<u8>> = names
                .iter()
                .filter(|name| name.starts_with("ppt/media/"))
                .map(|name| zip_entry(&target, name))
                .collect();
            assert_eq!(new_media.len(), before_pptx_media.len());
            for (index, bytes) in new_media.iter().enumerate() {
                assert_eq!(&bytes[..4], &[1, 0, 0, 0], "pptx EMF signature");
                assert_ne!(bytes, &before_pptx_media[index], "pptx EMF redrawn");
            }
            for id in &ids {
                assert!(
                    names.iter().any(|name| name.starts_with("ppt/embeddings/") && !name.ends_with('/')),
                    "pptx embedding for {id}"
                );
            }
            let slide = zip_text(&target, "ppt/slides/slide1.xml");
            assert!(slide.contains("Formularly Equation"));
            // A presentation with only equations has a single slide: no empty
            // leading slide is added before the equations.
            let slide_count = names
                .iter()
                .filter(|name| name.starts_with("ppt/slides/slide") && name.ends_with(".xml"))
                .count();
            assert_eq!(slide_count, 1, "pptx slide count");
        }
    }
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn format_default_output_in_place_regenerate_and_quiet() {
    let dir = temp_dir("format-options");
    let out = run_in(
        &dir,
        &["export", "--format", "docx", "--latex", "x^2+1=0", "--out", "plain.docx"],
    );
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));

    // Default output name.
    let out = run_in(&dir, &["format", "plain.docx", "--size", "16"]);
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
    let report = stdout_json(&out);
    assert_eq!(report["ok"], true);
    assert_eq!(report["file"], "plain.formatted.docx");
    assert_eq!(report["format"], "docx");
    assert_eq!(report["formatted"].as_array().unwrap().len(), 1);
    assert_eq!(number(&report["formatted"][0]["size_pt"]), 16.0);
    assert_eq!(report["formatted"][0]["color"], "#111827");
    assert_eq!(report["formatted"][0]["rev"], 2);
    assert!(dir.join("plain.formatted.docx").exists());
    let formatted = stdout_json(&run_in(&dir, &["inspect", "plain.formatted.docx"]));
    assert_eq!(formatted["own_equations"][0]["rev"], 2);
    assert_eq!(
        number(&formatted["own_equations"][0]["render"]["font_size_pt"]),
        16.0
    );
    assert_eq!(formatted["own_equations"][0]["render"]["color"], "#111827");
    let width_after_first = number(&formatted["own_equations"][0]["render"]["width_pt"]);

    // In-place rewrite with a short hex colour.
    let out = run_in(
        &dir,
        &[
            "format",
            "plain.formatted.docx",
            "--in-place",
            "--color",
            "0A0",
            "--json",
        ],
    );
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
    let report = stdout_json(&out);
    assert_eq!(report["file"], "plain.formatted.docx");
    assert_eq!(report["formatted"][0]["color"], "#00aa00");
    assert_eq!(number(&report["formatted"][0]["size_pt"]), 16.0);
    assert_eq!(report["formatted"][0]["rev"], 3);
    let in_place = stdout_json(&run_in(&dir, &["inspect", "plain.formatted.docx"]));
    assert_eq!(in_place["own_equations"][0]["rev"], 3);
    assert_eq!(in_place["own_equations"][0]["render"]["color"], "#00aa00");
    assert_eq!(
        number(&in_place["own_equations"][0]["render"]["font_size_pt"]),
        16.0
    );

    // Regenerate redraws the picture with the stored presentation settings.
    let before_emf = zip_entry(&dir.join("plain.formatted.docx"), &{
        let id = in_place["own_equations"][0]["id"].as_str().unwrap();
        format!("word/media/eqe_{id}.emf")
    });
    let out = run_in(
        &dir,
        &[
            "format",
            "plain.formatted.docx",
            "--regenerate",
            "--out",
            "regen.docx",
        ],
    );
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
    let report = stdout_json(&out);
    assert_eq!(report["ok"], true);
    assert_eq!(report["file"], "regen.docx");
    assert_eq!(report["formatted"][0]["rev"], 4);
    assert_eq!(number(&report["formatted"][0]["size_pt"]), 16.0);
    assert_eq!(report["formatted"][0]["color"], "#00aa00");
    assert_eq!(
        number(&report["formatted"][0]["width_pt"]),
        width_after_first,
        "regenerate keeps the stored metrics"
    );
    let regen = stdout_json(&run_in(&dir, &["inspect", "regen.docx"]));
    assert_eq!(regen["own_equations"][0]["rev"], 4);
    assert_eq!(regen["own_equations"][0]["render"]["color"], "#00aa00");
    let after_emf = zip_entry(&dir.join("regen.docx"), &{
        let id = regen["own_equations"][0]["id"].as_str().unwrap();
        format!("word/media/eqe_{id}.emf")
    });
    assert_ne!(before_emf, after_emf, "regenerate redraws the EMF picture");
    assert_eq!(stdout_json(&run_in(&dir, &["validate", "regen.docx"]))["ok"], true);

    // Quiet mode writes the document without printing a report.
    let out = run_in(
        &dir,
        &["format", "regen.docx", "--size", "20", "--out", "quiet.docx", "--quiet"],
    );
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
    assert!(out.stdout.is_empty(), "quiet mode prints nothing");
    let quiet = stdout_json(&run_in(&dir, &["inspect", "quiet.docx"]));
    assert_eq!(quiet["own_equations"][0]["rev"], 5);
    assert_eq!(
        number(&quiet["own_equations"][0]["render"]["font_size_pt"]),
        20.0
    );

    // PowerPoint default output, in-place and regenerate.
    let out = run_in(
        &dir,
        &["export", "--format", "pptx", "--latex", "y=0", "--out", "deck.pptx"],
    );
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
    let out = run_in(&dir, &["format", "deck.pptx", "--size", "14", "--color", "#336699"]);
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
    let report = stdout_json(&out);
    assert_eq!(report["file"], "deck.formatted.pptx");
    assert_eq!(report["format"], "pptx");
    assert_eq!(number(&report["formatted"][0]["size_pt"]), 14.0);
    assert_eq!(report["formatted"][0]["color"], "#336699");
    assert_eq!(report["formatted"][0]["rev"], 2);
    assert!(dir.join("deck.formatted.pptx").exists());
    let out = run_in(
        &dir,
        &["format", "deck.formatted.pptx", "--regenerate", "--in-place", "--json"],
    );
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
    let report = stdout_json(&out);
    assert_eq!(report["file"], "deck.formatted.pptx");
    assert_eq!(report["formatted"][0]["rev"], 3);
    assert_eq!(number(&report["formatted"][0]["size_pt"]), 14.0);
    assert_eq!(report["formatted"][0]["color"], "#336699");
    let deck = stdout_json(&run_in(&dir, &["inspect", "deck.formatted.pptx"]));
    assert_eq!(deck["own_equations"][0]["rev"], 3);
    assert_eq!(stdout_json(&run_in(&dir, &["validate", "deck.formatted.pptx"]))["ok"], true);

    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn format_rejects_bad_options_and_handles_documents_without_own_equations() {
    let dir = temp_dir("format-errors");
    let help = run_in(&dir, &["format", "--help"]);
    assert!(help.status.success());
    let text = String::from_utf8_lossy(&help.stdout);
    for needle in ["formularly format", "--size", "--color", "--regenerate", "--out", "--in-place"] {
        assert!(text.contains(needle), "help mentions {needle}");
    }

    let out = run_in(&dir, &["format"]);
    assert_eq!(out.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&out.stderr).contains("provide a document file"));

    let out = run_in(&dir, &["format", "missing.docx"]);
    assert_eq!(out.status.code(), Some(1));
    assert!(String::from_utf8_lossy(&out.stderr).contains("cannot read"));

    let out = run_in(
        &dir,
        &["export", "--format", "docx", "--latex", "x^2", "--out", "eq.docx"],
    );
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));

    for args in [
        vec!["format", "eq.docx", "--size", "0"],
        vec!["format", "eq.docx", "--size", "200"],
        vec!["format", "eq.docx", "--size", "nope"],
        vec!["format", "eq.docx", "--color", "nope"],
        vec!["format", "eq.docx", "--color", "#12"],
        vec!["format", "eq.docx", "--out", "a.docx", "--in-place"],
        vec!["format", "eq.docx", "--bogus"],
        vec!["format", "eq.docx", "extra.docx"],
    ] {
        let out = run_in(&dir, &args);
        assert_eq!(
            out.status.code(),
            Some(2),
            "expected usage error for {args:?}: {}",
            String::from_utf8_lossy(&out.stderr)
        );
    }

    // Word equations without Formularly objects leave the document unchanged.
    let out = run_in(
        &dir,
        &[
            "export",
            "--format",
            "docx",
            "--word-equations",
            "--latex",
            "x",
            "--out",
            "word.docx",
        ],
    );
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
    let out = run_in(&dir, &["format", "word.docx", "--out", "word.formatted.docx"]);
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
    let report = stdout_json(&out);
    assert_eq!(report["ok"], true);
    assert_eq!(report["formatted"].as_array().unwrap().len(), 0);
    assert_eq!(report["validation"]["omml_count"], 1);
    assert_eq!(
        std::fs::read(dir.join("word.docx")).unwrap(),
        std::fs::read(dir.join("word.formatted.docx")).unwrap()
    );

    let _ = std::fs::remove_dir_all(&dir);
}
