//! Structural inspection of generated `.odt` packages.
//!
//! Every package is reopened through the zip container and parsed with the
//! independent `roxmltree` reader, so the assertions check bytes on disk
//! rather than the writer's internal state.

use formularly_ooxml::docx::{EquationPicture, OwnEquation};
use formularly_ooxml::fixture;
use formularly_ooxml::object::{self, canonical_json, check_payload, seal_payload};
use formularly_ooxml::odt::{
    build_odt, find_equations, picture_part_name, read_meta_payloads, validate_odt, Odt,
    OdtParagraph, ODT_MIMETYPE,
};

use formularly_ooxml::opc::Package;
use serde_json::{json, Value};
use std::io::{Cursor, Read, Write};

const ODX_TEXT: &str = "urn:oasis:names:tc:opendocument:xmlns:text:1.0";
const ODX_DRAW: &str = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0";
const ODX_STYLE: &str = "urn:oasis:names:tc:opendocument:xmlns:style:1.0";
const ODX_SVG: &str = "urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0";
const ODX_META: &str = "urn:oasis:names:tc:opendocument:xmlns:meta:1.0";
const ODX_MANIFEST: &str = "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0";
const ODX_XLINK: &str = "http://www.w3.org/1999/xlink";

fn payload(id: &str, kind: &str, depth_pt: f64) -> Value {
    let mut value = json!({
        "format": "formularly-equation",
        "version": 1,
        "id": id,
        "rev": 2,
        "kind": kind,
        "source": "editor",
        "created": "2026-01-01T00:00:00Z",
        "updated": "2026-01-01T00:00:00Z",
        "ast": {"version": 1, "type": "math", "style": kind,
                "children": [{"type": "char", "value": "x", "role": "variable"}]},
        "latex": "x^2+1",
        "render": object::derive_render(96.3, 34.6, depth_pt, 12.0, 600, "#000000"),
    });
    value["render"]["media"] = json!({"emf": object::media_part_name(id, "emf")});
    seal_payload(&mut value).unwrap();
    value
}

fn equation(id: &str, kind: &str, depth_pt: f64) -> OwnEquation {
    let value = payload(id, kind, depth_pt);
    let canonical = canonical_json(&value).unwrap();
    let emf = fixture::minimal_emf(&canonical, 96.3, 34.6, depth_pt);
    OwnEquation::new(value, EquationPicture::emf(emf)).unwrap()
}

fn equation_wmf(id: &str, kind: &str) -> OwnEquation {
    let value = payload(id, kind, 8.0);
    let canonical = canonical_json(&value).unwrap();
    let wmf = fixture::minimal_wmf(&canonical, 96.3, 34.6, 8.0);
    OwnEquation::new(value, EquationPicture::wmf(wmf)).unwrap()
}

fn numbered_payload(id: &str) -> OwnEquation {
    let mut value = payload(id, "display", 12.0);
    value["numbering"] = json!({"enabled": true, "seq_name": "Equation", "template": "({n})"});
    seal_payload(&mut value).unwrap();
    let canonical = canonical_json(&value).unwrap();
    let emf = fixture::minimal_emf(&canonical, 96.3, 34.6, 12.0);
    OwnEquation::new(value, EquationPicture::emf(emf)).unwrap()
}

fn sample_document() -> Odt {
    let mut doc = Odt::new();
    doc.set_title("Formularly sample");
    doc.set_description("Equations written by the OpenDocument writer");
    doc.add_heading(1, "Formularly sample");
    doc.add_paragraph(
        OdtParagraph::new()
            .text("The roots are ")
            .inline_equation(equation("eq_0123456789AB", "inline", 12.0))
            .text(" for any a."),
    );
    doc.add_display_equation(equation("eq_1123456789AB", "display", 12.0));
    doc.add_numbered_equation(equation("eq_2123456789AB", "display", 8.0));
    doc
}

fn parsed<'a>(package: &'a Package, name: &str) -> String {
    package
        .get_str(name)
        .unwrap_or_else(|| panic!("missing part {name}"))
        .to_string()
}

fn attr_local<'a>(node: roxmltree::Node<'a, 'a>, local: &str) -> Option<&'a str> {
    node.attributes()
        .find(|a| a.name() == local)
        .map(|a| a.value())
}

fn elements<'a>(root: roxmltree::Node<'a, 'a>, local: &'static str) -> Vec<roxmltree::Node<'a, 'a>> {
    root.descendants()
        .filter(|n| n.is_element() && n.tag_name().name() == local)
        .collect()
}

fn text_of(node: roxmltree::Node) -> String {
    let mut out = String::new();
    for child in node.children() {
        if child.is_text() {
            out.push_str(child.text().unwrap_or(""));
        } else if child.is_element() {
            match child.tag_name().name() {
                "s" => {
                    let count = child
                        .attributes()
                        .find(|a| a.name() == "c")
                        .and_then(|a| a.value().parse::<usize>().ok())
                        .unwrap_or(1);
                    out.push_str(&" ".repeat(count));
                }
                "tab" => out.push('\t'),
                "line-break" => out.push('\n'),
                "frame" => {}
                _ => out.push_str(&text_of(child)),
            }
        }
    }
    out
}

fn read_zip_entries(bytes: &[u8]) -> Vec<(String, Vec<u8>)> {
    let mut archive = zip::ZipArchive::new(Cursor::new(bytes)).unwrap();
    let mut entries = Vec::new();
    for i in 0..archive.len() {
        let mut file = archive.by_index(i).unwrap();
        let mut data = Vec::new();
        file.read_to_end(&mut data).unwrap();
        entries.push((file.name().to_string(), data));
    }
    entries
}

fn write_zip_entries(entries: &[(String, Vec<u8>)], store_mimetype: bool) -> Vec<u8> {
    let mut cursor = Cursor::new(Vec::new());
    {
        let mut writer = zip::ZipWriter::new(&mut cursor);
        for (name, data) in entries {
            let stored = name == "mimetype" && store_mimetype;
            let options = zip::write::SimpleFileOptions::default()
                .compression_method(if stored {
                    zip::CompressionMethod::Stored
                } else {
                    zip::CompressionMethod::Deflated
                })
                .last_modified_time(zip::DateTime::default());
            writer.start_file(name.as_str(), options).unwrap();
            writer.write_all(data).unwrap();
        }
        writer.finish().unwrap();
    }
    cursor.into_inner()
}

fn repack(bytes: &[u8], change: impl FnOnce(&mut Vec<(String, Vec<u8>)>)) -> Vec<u8> {
    let mut entries = read_zip_entries(bytes);
    change(&mut entries);
    write_zip_entries(&entries, true)
}

#[test]
fn mimetype_is_the_first_entry_and_stored_uncompressed() {
    let bytes = sample_document().to_bytes().unwrap();
    let mut archive = zip::ZipArchive::new(Cursor::new(&bytes)).unwrap();
    {
        let first = archive.by_index(0).unwrap();
        assert_eq!(first.name(), "mimetype");
        assert_eq!(first.compression(), zip::CompressionMethod::Stored);
    }
    let mut content = String::new();
    archive.by_index(0).unwrap().read_to_string(&mut content).unwrap();
    assert_eq!(content, ODT_MIMETYPE);
    assert_eq!(ODT_MIMETYPE, "application/vnd.oasis.opendocument.text");
}

#[test]
fn package_holds_the_expected_parts_as_well_formed_xml() {
    let bytes = sample_document().to_bytes().unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    for name in [
        "mimetype",
        "content.xml",
        "styles.xml",
        "meta.xml",
        "META-INF/manifest.xml",
        "Pictures/eqe_0123456789AB.emf",
        "Pictures/eqe_1123456789AB.emf",
        "Pictures/eqe_2123456789AB.emf",
    ] {
        assert!(package.has(name), "missing part {name}");
    }
    for name in package.names() {
        if name.ends_with(".xml") || name.ends_with(".rels") {
            let text = package.get_str(name).unwrap_or_else(|| panic!("{name} is not UTF-8"));
            roxmltree::Document::parse(text)
                .unwrap_or_else(|e| panic!("{name} is not well-formed XML: {e}"));
        }
    }
    assert_eq!(package.names()[0], "mimetype");
}

#[test]
fn content_xml_places_inline_display_and_numbered_equations() {
    let bytes = sample_document().to_bytes().unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    let content = parsed(&package, "content.xml");
    let tree = roxmltree::Document::parse(&content).unwrap();
    let root = tree.root_element();
    assert_eq!(root.tag_name().name(), "document-content");
    assert_eq!(root.tag_name().namespace(), Some("urn:oasis:names:tc:opendocument:xmlns:office:1.0"));

    // No native maths anywhere: own pictures only.
    assert!(elements(root, "oMath").is_empty());
    assert!(!content.contains("<m:oMath"));

    let paragraphs = elements(root, "p");
    assert_eq!(paragraphs.len(), 3, "inline paragraph and two display equations: {content}");
    // Heading is a text:h with the Heading_20_1 style.
    let headings = elements(root, "h");
    assert_eq!(headings.len(), 1);
    assert_eq!(attr_local(headings[0], "style-name"), Some("Heading_20_1"));
    assert_eq!(attr_local(headings[0], "outline-level"), Some("1"));
    assert_eq!(text_of(headings[0]), "Formularly sample");

    // Paragraph with inline equation: text runs around the anchored frame.
    let inline_p = paragraphs
        .iter()
        .find(|p| text_of(**p).contains("The roots are"))
        .expect("inline paragraph");
    let inline_text = text_of(*inline_p);
    assert_eq!(inline_text, "The roots are  for any a.");
    let inline_frame = elements(*inline_p, "frame");
    assert_eq!(inline_frame.len(), 1);
    let frame = inline_frame[0];
    assert_eq!(attr_local(frame, "name"), Some("Formularly Equation eq_0123456789AB"));
    assert_eq!(attr_local(frame, "anchor-type"), Some("as-char"));
    assert_eq!(attr_local(frame, "style-name"), Some("feqFrame"));
    assert_eq!(attr_local(frame, "width"), Some("96.3pt"));
    assert_eq!(attr_local(frame, "height"), Some("34.6pt"));
    let image = elements(frame, "image")[0];
    assert_eq!(attr_local(image, "href"), Some("Pictures/eqe_0123456789AB.emf"));
    assert_eq!(attr_local(image, "type"), Some("simple"));
    assert_eq!(attr_local(image, "show"), Some("embed"));
    assert!(attr_local(image, "href").unwrap().contains(ODX_XLINK) == false);
    let title = elements(frame, "title")[0];
    assert_eq!(text_of(title), "Formularly equation eq_0123456789AB rev 2");
    let desc = elements(frame, "desc")[0];
    assert_eq!(text_of(desc), "x^2+1");

    // Display equation paragraph is centred via the Formula style.
    let display_p = paragraphs
        .iter()
        .find(|p| attr_local(**p, "style-name") == Some("Formula"))
        .expect("Formula paragraph");
    let display_frame = elements(*display_p, "frame");
    assert_eq!(display_frame.len(), 1);
    assert_eq!(
        attr_local(display_frame[0], "name"),
        Some("Formularly Equation eq_1123456789AB")
    );
    assert_eq!(text_of(*display_p), "");

    // Numbered equation: FormulaNumbered paragraph with two tabs and the
    // literal number label after the frame.
    let numbered_p = paragraphs
        .iter()
        .find(|p| attr_local(**p, "style-name") == Some("FormulaNumbered"))
        .expect("FormulaNumbered paragraph");
    let tabs: Vec<_> = numbered_p
        .children()
        .filter(|c| c.is_element() && c.tag_name().name() == "tab")
        .collect();
    assert_eq!(tabs.len(), 2, "expected a tab before and after the equation frame");
    let numbered_frame = elements(*numbered_p, "frame");
    assert_eq!(numbered_frame.len(), 1);
    assert_eq!(
        attr_local(numbered_frame[0], "name"),
        Some("Formularly Equation eq_2123456789AB")
    );
    let label_text = text_of(*numbered_p);
    assert_eq!(label_text.replace('\t', ""), "(1)");
    // The frame comes between the two tabs.
    let children: Vec<String> = numbered_p
        .children()
        .filter(|c| c.is_element())
        .map(|c| c.tag_name().name().to_string())
        .collect();
    assert_eq!(children, vec!["tab", "frame", "tab"]);
}

#[test]
fn styles_define_formula_paragraphs_tab_stops_and_headings() {
    let bytes = sample_document().to_bytes().unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    let styles = parsed(&package, "styles.xml");
    let tree = roxmltree::Document::parse(&styles).unwrap();
    let root = tree.root_element();
    let style_by_name = |name: &str| -> roxmltree::Node<'_, '_> {
        elements(root, "style")
            .into_iter()
            .find(|s| attr_local(*s, "name") == Some(name))
            .unwrap_or_else(|| panic!("missing style {name} in {styles}"))
    };
    let formula = style_by_name("Formula");
    let formula_props = elements(formula, "paragraph-properties")[0];
    assert_eq!(attr_local(formula_props, "text-align"), Some("center"));
    let numbered = style_by_name("FormulaNumbered");
    let stops: Vec<_> = elements(numbered, "tab-stop");
    assert_eq!(stops.len(), 2);
    assert_eq!(attr_local(stops[0], "type"), Some("center"));
    assert_eq!(attr_local(stops[0], "position"), Some("8cm"));
    assert_eq!(attr_local(stops[1], "type"), Some("right"));
    assert_eq!(attr_local(stops[1], "position"), Some("16cm"));
    for name in ["Standard", "Title", "Subtitle", "Heading_20_1", "Heading_20_2", "Heading_20_3"] {
        style_by_name(name);
    }
    // The graphic style used by equation frames sits in content.xml automatic styles.
    let content = parsed(&package, "content.xml");
    assert!(content.contains("style:name=\"feqFrame\""));
    assert!(content.contains("style:vertical-rel=\"baseline\""));
}

#[test]
fn meta_xml_stores_canonical_payloads_and_generator() {
    let bytes = sample_document().to_bytes().unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    let meta = parsed(&package, "meta.xml");
    let tree = roxmltree::Document::parse(&meta).unwrap();
    let root = tree.root_element();
    assert_eq!(root.tag_name().name(), "document-meta");
    assert!(meta.contains("<meta:generator>Formularly 0.4.1.0</meta:generator>"), "{meta}");
    assert!(meta.contains("<dc:title>Formularly sample</dc:title>"), "{meta}");
    assert!(
        meta.contains("<dc:description>Equations written by the OpenDocument writer</dc:description>"),
        "{meta}"
    );
    let props: Vec<_> = elements(root, "user-defined");
    assert_eq!(props.len(), 3);
    let names: Vec<&str> = props.iter().map(|p| attr_local(*p, "name").unwrap()).collect();
    assert_eq!(
        names,
        vec![
            "formularly.equation.eq_0123456789AB",
            "formularly.equation.eq_1123456789AB",
            "formularly.equation.eq_2123456789AB"
        ]
    );
    for prop in &props {
        assert_eq!(attr_local(*prop, "value-type"), Some("string"));
        let text = text_of(*prop);
        let value: Value = serde_json::from_str(&text).expect("payload JSON");
        check_payload(&value).unwrap();
        let name = attr_local(*prop, "name").unwrap();
        assert_eq!(name, format!("formularly.equation.{}", value["id"].as_str().unwrap()));
        // Canonical JSON: compact and sorted, matching the sealed payload bytes.
        assert_eq!(text, canonical_json(&value).unwrap());
    }
    // The payloads parsed back through the reader equal the input payloads.
    let payloads = read_meta_payloads(&bytes).unwrap();
    assert_eq!(payloads.len(), 3);
    let expected = payload("eq_0123456789AB", "inline", 12.0);
    // Canonical JSON writes whole floats without a decimal part, so compare
    // the canonical forms rather than the parsed number representations.
    assert_eq!(
        canonical_json(&payloads["eq_0123456789AB"]).unwrap(),
        canonical_json(&expected).unwrap()
    );
}

#[test]
fn manifest_lists_every_part_with_media_types() {
    let bytes = sample_document().to_bytes().unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    let manifest = parsed(&package, "META-INF/manifest.xml");
    let tree = roxmltree::Document::parse(&manifest).unwrap();
    let root = tree.root_element();
    assert_eq!(root.tag_name().name(), "manifest");
    let entries: Vec<_> = elements(root, "file-entry");
    let find = |path: &str| -> roxmltree::Node<'_, '_> {
        entries
            .iter()
            .find(|e| attr_local(**e, "full-path") == Some(path))
            .copied()
            .unwrap_or_else(|| panic!("manifest missing {path}: {manifest}"))
    };
    let root_entry = find("/");
    assert_eq!(attr_local(root_entry, "media-type"), Some(ODT_MIMETYPE));
    assert_eq!(attr_local(root_entry, "version"), Some("1.2"));
    for name in ["content.xml", "styles.xml", "meta.xml"] {
        assert_eq!(attr_local(find(name), "media-type"), Some("text/xml"));
    }
    for name in [
        "Pictures/eqe_0123456789AB.emf",
        "Pictures/eqe_1123456789AB.emf",
        "Pictures/eqe_2123456789AB.emf",
    ] {
        assert_eq!(attr_local(find(name), "media-type"), Some("image/x-emf"));
    }
    // Every package part except mimetype and the manifest itself is listed.
    for name in package.names() {
        if name == "mimetype" || name == "META-INF/manifest.xml" {
            continue;
        }
        find(name);
    }
    // Every manifest entry points at a part that exists.
    for entry in &entries {
        let path = attr_local(*entry, "full-path").unwrap();
        if path != "/" {
            assert!(package.has(path), "manifest lists missing part {path}");
        }
    }
}

#[test]
fn pictures_are_the_given_metafiles_with_the_payload_comment() {
    let bytes = sample_document().to_bytes().unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    let eq = equation("eq_0123456789AB", "inline", 12.0);
    assert_eq!(picture_part_name("eq_0123456789AB", "EMF"), "Pictures/eqe_0123456789AB.emf");
    let stored = package.get("Pictures/eqe_0123456789AB.emf").unwrap();
    assert_eq!(stored, eq.picture().bytes.as_slice());
    let text = String::from_utf8_lossy(stored);
    assert!(text.contains("FQEM"), "EMF comment marker missing");
    assert!(text.contains(eq.canonical_json()), "EMF comment must carry the canonical payload");
    assert_eq!(text.matches("FQEM").count(), 1);
}

#[test]
fn wmf_picture_uses_wmf_media_type_and_part_extension() {
    let mut doc = Odt::new();
    doc.add_display_equation(equation_wmf("eq_3123456789AB", "display"));
    let bytes = doc.to_bytes().unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    assert!(package.has("Pictures/eqe_3123456789AB.wmf"));
    let manifest = parsed(&package, "META-INF/manifest.xml");
    assert!(manifest.contains("manifest:full-path=\"Pictures/eqe_3123456789AB.wmf\" manifest:media-type=\"image/x-wmf\""), "{manifest}");
    let content = parsed(&package, "content.xml");
    assert!(content.contains("xlink:href=\"Pictures/eqe_3123456789AB.wmf\""), "{content}");
    let refs = find_equations(&bytes).unwrap();
    assert_eq!(refs.len(), 1);
    assert_eq!(refs[0].format, "wmf");
    assert_eq!(refs[0].anchor, "display");
}

#[test]
fn find_equations_lists_frames_in_document_order() {
    let bytes = sample_document().to_bytes().unwrap();
    let refs = find_equations(&bytes).unwrap();
    assert_eq!(refs.len(), 3);
    assert_eq!(refs[0].id, "eq_0123456789AB");
    assert_eq!(refs[0].anchor, "inline");
    assert_eq!(refs[0].picture_part, "Pictures/eqe_0123456789AB.emf");
    assert_eq!(refs[0].format, "emf");
    assert_eq!(refs[0].number_text, None);
    assert_eq!(refs[1].id, "eq_1123456789AB");
    assert_eq!(refs[1].anchor, "display");
    assert_eq!(refs[1].number_text, None);
    assert_eq!(refs[2].id, "eq_2123456789AB");
    assert_eq!(refs[2].anchor, "display");
    assert_eq!(refs[2].number_text.as_deref(), Some("(1)"));
    assert!(refs[0].paragraph_index < refs[1].paragraph_index);
    assert!(refs[1].paragraph_index < refs[2].paragraph_index);
}

#[test]
fn validate_odt_accepts_writer_output() {
    let bytes = sample_document().to_bytes().unwrap();
    let errors = validate_odt(&bytes).unwrap();
    assert!(errors.is_empty(), "{errors:?}");
}

#[test]
fn validate_odt_reports_structural_problems() {
    let bytes = sample_document().to_bytes().unwrap();

    // Missing manifest.
    let broken = repack(&bytes, |entries| entries.retain(|(n, _)| n != "META-INF/manifest.xml"));
    let errors = validate_odt(&broken).unwrap();
    assert!(errors.iter().any(|e| e.contains("missing part META-INF/manifest.xml")), "{errors:?}");

    // Missing picture still listed in the manifest and used by content.
    let broken = repack(&bytes, |entries| {
        entries.retain(|(n, _)| n != "Pictures/eqe_1123456789AB.emf")
    });
    let errors = validate_odt(&broken).unwrap();
    assert!(errors.iter().any(|e| e.contains("Pictures/eqe_1123456789AB.emf")), "{errors:?}");

    // Compressed mimetype.
    let entries = read_zip_entries(&bytes);
    let compressed = write_zip_entries(&entries, false);
    let errors = validate_odt(&compressed).unwrap();
    assert!(errors.iter().any(|e| e.contains("mimetype is compressed")), "{errors:?}");

    // mimetype not first.
    let mut reordered = entries.clone();
    let mime = reordered.remove(0);
    reordered.push(mime);
    let reordered = write_zip_entries(&reordered, true);
    let errors = validate_odt(&reordered).unwrap();
    assert!(errors.iter().any(|e| e.contains("first entry")), "{errors:?}");

    // Unreadable payload JSON in meta.xml.
    let broken = repack(&bytes, |entries| {
        for (name, data) in entries.iter_mut() {
            if name == "meta.xml" {
                let text = String::from_utf8(data.clone()).unwrap();
                let start = text.find("{\"ast\"").unwrap();
                let end = text[start..].find("</meta:user-defined>").unwrap() + start;
                let mut corrupted = text.clone();
                corrupted.replace_range(start..end, "{not json");
                *data = corrupted.into_bytes();
            }
        }
    });
    let errors = validate_odt(&broken).unwrap();
    assert!(errors.iter().any(|e| e.contains("unreadable payload JSON")), "{errors:?}");

    // Payload id does not match the property name.
    let broken = repack(&bytes, |entries| {
        for (name, data) in entries.iter_mut() {
            if name == "meta.xml" {
                let text = String::from_utf8(data.clone()).unwrap();
                let replaced = text.replacen("formularly.equation.eq_0123456789AB", "formularly.equation.eq_ZZZZZZZZZZZZ", 1);
                *data = replaced.into_bytes();
            }
        }
    });
    let errors = validate_odt(&broken).unwrap();
    assert!(errors.iter().any(|e| e.contains("payload id")), "{errors:?}");

    // Native OMML in an own-equation package.
    let broken = repack(&bytes, |entries| {
        for (name, data) in entries.iter_mut() {
            if name == "content.xml" {
                let text = String::from_utf8(data.clone()).unwrap();
                let injected = text.replace("</office:text>", "<m:oMath/></office:text>");
                *data = injected.into_bytes();
            }
        }
    });
    let errors = validate_odt(&broken).unwrap();
    assert!(errors.iter().any(|e| e.contains("native OMML")), "{errors:?}");

    // A malformed part is reported as not well-formed XML.
    let broken = repack(&bytes, |entries| {
        for (name, data) in entries.iter_mut() {
            if name == "styles.xml" {
                *data = b"<office:document-styles".to_vec();
            }
        }
    });
    let errors = validate_odt(&broken).unwrap();
    assert!(errors.iter().any(|e| e.contains("not well-formed XML")), "{errors:?}");
}

#[test]
fn output_is_byte_for_byte_deterministic() {
    let a = sample_document().to_bytes().unwrap();
    let b = sample_document().to_bytes().unwrap();
    assert_eq!(a, b);
}

#[test]
fn open_and_append_preserves_content_and_continues_numbering() {
    let first = sample_document().to_bytes().unwrap();
    let mut doc = Odt::open(&first).unwrap();
    doc.add_text("Appended paragraph");
    doc.add_numbered_equation(equation("eq_4123456789AB", "display", 8.0));
    let updated = doc.to_bytes().unwrap();
    let errors = validate_odt(&updated).unwrap();
    assert!(errors.is_empty(), "{errors:?}");
    let package = Package::from_bytes(&updated).unwrap();
    let content = parsed(&package, "content.xml");
    assert!(content.contains("roots"), "existing paragraph text kept");
    assert!(content.contains("Appended"), "new paragraph added");
    assert!(content.matches("<office:body>").count() == 1, "body must not be duplicated");
    let refs = find_equations(&updated).unwrap();
    let ids: Vec<&str> = refs.iter().map(|r| r.id.as_str()).collect();
    assert_eq!(
        ids,
        vec![
            "eq_0123456789AB",
            "eq_1123456789AB",
            "eq_2123456789AB",
            "eq_4123456789AB"
        ]
    );
    let payloads = read_meta_payloads(&updated).unwrap();
    assert_eq!(payloads.len(), 4);
    // The appended numbered equation continues the counter: (1) existed, so it
    // is (2).
    assert_eq!(doc.cached_number("eq_4123456789AB").as_deref(), Some("(2)"));
    let last = refs.last().unwrap();
    assert_eq!(last.anchor, "display");
    assert_eq!(last.number_text.as_deref(), Some("(2)"));
    // Existing styles and meta properties were preserved, not duplicated.
    let styles = parsed(&package, "styles.xml");
    assert_eq!(styles.matches("style:name=\"Formula\"").count(), 1, "{styles}");
    let meta = parsed(&package, "meta.xml");
    assert_eq!(meta.matches("<dc:title>Formularly sample</dc:title>").count(), 1, "{meta}");
    assert_eq!(meta.matches("formularly.equation.eq_4123456789AB").count(), 1, "{meta}");
    // The manifest still lists every part.
    let manifest = parsed(&package, "META-INF/manifest.xml");
    assert!(manifest.contains("Pictures/eqe_4123456789AB.emf"), "{manifest}");
    assert!(manifest.contains("Pictures/eqe_0123456789AB.emf"), "{manifest}");
}

#[test]
fn build_odt_helper_writes_title_description_and_equations() {
    let bytes = build_odt(
        "Open Document",
        "Two equations",
        &[
            equation("eq_5123456789AB", "display", 12.0),
            numbered_payload("eq_6123456789AB"),
        ],
    )
    .unwrap();
    let errors = validate_odt(&bytes).unwrap();
    assert!(errors.is_empty(), "{errors:?}");
    let package = Package::from_bytes(&bytes).unwrap();
    let content = parsed(&package, "content.xml");
    let tree = roxmltree::Document::parse(&content).unwrap();
    let texts: Vec<String> = elements(tree.root_element(), "p")
        .into_iter()
        .map(text_of)
        .collect();
    assert!(texts.iter().any(|t| t == "Two equations"), "{texts:?}");
    let heading = elements(tree.root_element(), "h")[0];
    assert_eq!(text_of(heading), "Open Document");
    assert!(content.contains("text:style-name=\"Formula\""));
    assert!(content.contains("text:style-name=\"FormulaNumbered\""));
    assert!(content.contains("(1)"), "numbered payload renders its label");
    let meta = parsed(&package, "meta.xml");
    assert!(meta.contains("<dc:title>Open Document</dc:title>"), "{meta}");
    assert!(meta.contains("<dc:description>Two equations</dc:description>"), "{meta}");
    let refs = find_equations(&bytes).unwrap();
    assert_eq!(refs.len(), 2);
    assert_eq!(refs[1].number_text.as_deref(), Some("(1)"));
}

#[test]
fn special_characters_and_spaces_are_escaped_in_paragraph_text() {
    let mut doc = Odt::new();
    doc.add_paragraph(
        OdtParagraph::new()
            .text("a < b & c > d")
            .text("  two  spaces")
            .tab()
            .text("end\nline"),
    );
    doc.add_paragraph(OdtParagraph::new().text("centred").align("center"));
    let bytes = doc.to_bytes().unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    let content = parsed(&package, "content.xml");
    assert!(content.contains("&lt;") && content.contains("&amp;") && content.contains("&gt;"), "{content}");
    assert!(!content.contains("<b"), "the angle brackets must be escaped");
    assert!(content.contains("<text:s text:c=\"2\"/>"), "{content}");
    assert!(content.contains("<text:tab/>"), "{content}");
    assert!(content.contains("<text:line-break/>"), "{content}");
    let tree = roxmltree::Document::parse(&content).unwrap();
    let paragraphs: Vec<_> = elements(tree.root_element(), "p");
    let first = text_of(paragraphs[0]);
    assert_eq!(first, "a < b & c > d  two  spaces\tend\nline");
    // The centred paragraph uses an automatic style whose parent is Standard.
    let auto = elements(tree.root_element(), "style");
    let centred = auto
        .iter()
        .find(|s| {
            elements(**s, "paragraph-properties")
                .first()
                .and_then(|p| attr_local(*p, "text-align"))
                == Some("center")
        })
        .expect("auto paragraph style with centre alignment");
    assert_eq!(attr_local(*centred, "family"), Some("paragraph"));
    assert_eq!(attr_local(*centred, "parent-style-name"), Some("Standard"));
    let style_name = attr_local(*centred, "name").unwrap().to_string();
    assert_eq!(attr_local(paragraphs[1], "style-name"), Some(style_name.as_str()));
    let errors = validate_odt(&bytes).unwrap();
    assert!(errors.is_empty(), "{errors:?}");
}

#[test]
fn repeated_open_and_append_never_duplicates_styles_or_manifest_entries() {
    let first = sample_document().to_bytes().unwrap();
    let mut second = Odt::open(&first).unwrap();
    second.add_text("Second pass");
    second.add_display_equation(equation("eq_7123456789AB", "display", 8.0));
    let second = second.to_bytes().unwrap();
    let mut third = Odt::open(&second).unwrap();
    third.add_text("Third pass");
    let third = third.to_bytes().unwrap();
    assert!(validate_odt(&third).unwrap().is_empty());
    let package = Package::from_bytes(&third).unwrap();
    let content = parsed(&package, "content.xml");
    assert_eq!(content.matches("style:name=\"feqFrame\"").count(), 1, "{content}");
    let manifest = parsed(&package, "META-INF/manifest.xml");
    for name in [
        "Pictures/eqe_0123456789AB.emf",
        "Pictures/eqe_1123456789AB.emf",
        "Pictures/eqe_2123456789AB.emf",
        "Pictures/eqe_7123456789AB.emf",
    ] {
        assert_eq!(manifest.matches(name).count(), 1, "{name} listed more than once: {manifest}");
    }
    let refs = find_equations(&third).unwrap();
    assert_eq!(refs.len(), 4);
    assert!(content.contains("Second"));
    assert!(content.contains("Third"));
}

#[test]
fn unrelated_meta_properties_are_preserved_when_appending() {
    let first = sample_document().to_bytes().unwrap();
    let with_prop = repack(&first, |entries| {
        for (name, data) in entries.iter_mut() {
            if name == "meta.xml" {
                let text = String::from_utf8(data.clone()).unwrap();
                let injected = text.replace(
                    "</office:meta>",
                    "<meta:user-defined meta:name=\"custom.department\" meta:value-type=\"string\">Physics</meta:user-defined></office:meta>",
                );
                *data = injected.into_bytes();
            }
        }
    });
    let mut doc = Odt::open(&with_prop).unwrap();
    doc.add_text("More text");
    let updated = doc.to_bytes().unwrap();
    assert!(validate_odt(&updated).unwrap().is_empty());
    let package = Package::from_bytes(&updated).unwrap();
    let meta = parsed(&package, "meta.xml");
    assert!(meta.contains("meta:name=\"custom.department\""), "{meta}");
    assert!(meta.contains(">Physics</meta:user-defined>"), "{meta}");
    assert_eq!(meta.matches("formularly.equation.").count(), 3, "{meta}");
}

#[test]
fn open_rejects_non_packages() {
    assert!(Odt::open(b"not a zip").is_err());
    let mut package = Package::new();
    package.set("mimetype", ODT_MIMETYPE.as_bytes().to_vec());
    assert!(Odt::open(&package.to_bytes().unwrap()).is_err());
}
