//! Structural inspection of generated `.docx` packages.
//!
//! The package is parsed with an independent XML reader (`roxmltree`) and the
//! zip container is reopened through `opc::Package`, so the assertions check
//! the bytes on disk rather than the writer's internal state.

use formularly_ooxml::cfb;
use formularly_ooxml::docx::{
    Docx, EquationPicture, OwnEquation, Paragraph, PictureFormat,
};
use formularly_ooxml::fixture;
use formularly_ooxml::object::{self, canonical_json, media_part_name, seal_payload};
use formularly_ooxml::opc::{self, Package};
use formularly_ooxml::store;
use serde_json::{json, Value};

fn payload(id: &str, kind: &str, depth_pt: f64) -> Value {
    let mut value = json!({
        "format": "formularly-equation",
        "version": 1,
        "id": id,
        "rev": 1,
        "kind": kind,
        "source": "editor",
        "created": "2026-01-01T00:00:00Z",
        "updated": "2026-01-01T00:00:00Z",
        "ast": {"version": 1, "type": "math", "style": kind,
                "children": [{"type": "char", "value": "x", "role": "variable"}]},
        "latex": "x",
        "render": object::derive_render(96.3, 34.6, depth_pt, 12.0, 600, "#000000"),
    });
    value["render"]["media"] = json!({"emf": media_part_name(id, "emf")});
    seal_payload(&mut value).unwrap();
    value
}

fn equation(id: &str, kind: &str, depth_pt: f64) -> OwnEquation {
    let value = payload(id, kind, depth_pt);
    let canonical = canonical_json(&value).unwrap();
    let emf = fixture::minimal_emf(&canonical, 96.3, 34.6, depth_pt);
    OwnEquation::new(value, EquationPicture::emf(emf)).unwrap()
}

fn parsed(package: &Package, name: &str) -> String {
    package.get_str(name).unwrap_or_else(|| panic!("missing part {name}")).to_string()
}

fn attr_local<'a>(node: roxmltree::Node<'a, 'a>, local: &str) -> Option<&'a str> {
    node.attributes()
        .find(|a| a.name() == local)
        .map(|a| a.value())
}

fn elements<'a>(root: roxmltree::Node<'a, 'a>, local: &'static str) -> Vec<roxmltree::Node<'a, 'a>> {
    root.descendants().filter(|n| n.is_element() && n.tag_name().name() == local).collect()
}

fn assert_all_parts_well_formed(package: &Package) {
    for name in package.names() {
        if name.ends_with(".xml") || name.ends_with(".rels") {
            let text = package.get_str(name).unwrap_or_else(|| panic!("{name} is not UTF-8"));
            roxmltree::Document::parse(text).unwrap_or_else(|e| panic!("{name} is not well-formed XML: {e}"));
        }
    }
}

#[test]
fn inline_equation_is_a_vml_ole_object_on_the_baseline() {
    let eq = equation("eq_0123456789AB", "inline", 12.0);
    let canonical = eq.canonical_json().to_string();
    let mut doc = Docx::new();
    doc.add_paragraph(
        Paragraph::new()
            .text("The roots are ")
            .inline_equation(eq)
            .text(" for any a."),
    );
    let bytes = doc.to_bytes().unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    assert_all_parts_well_formed(&package);

    let document = parsed(&package, "word/document.xml");
    let tree = roxmltree::Document::parse(&document).unwrap();
    let root = tree.root_element();
    assert_eq!(root.tag_name().name(), "document");
    // No content controls and no native maths anywhere.
    assert!(elements(root, "sdt").is_empty());
    assert!(elements(root, "oMath").is_empty());
    assert!(elements(root, "oMathPara").is_empty());

    // One w:object with dxaOrig/dyaOrig twips from the render record.
    let objects = elements(root, "object");
    assert_eq!(objects.len(), 1);
    let obj = objects[0];
    assert_eq!(attr_local(obj, "dxaOrig"), Some("1926"));
    assert_eq!(attr_local(obj, "dyaOrig"), Some("692"));

    // VML shape type and shape.
    let shapetypes = elements(root, "shapetype");
    assert_eq!(shapetypes.len(), 1);
    assert_eq!(attr_local(shapetypes[0], "id"), Some("_x0000_t75"));
    assert_eq!(attr_local(shapetypes[0], "spt"), Some("75"));
    let shapes = elements(root, "shape");
    assert_eq!(shapes.len(), 1);
    let shape = shapes[0];
    assert_eq!(attr_local(shape, "id"), Some("_x0000_i1025"));
    assert_eq!(attr_local(shape, "type"), Some("#_x0000_t75"));
    assert_eq!(attr_local(shape, "style"), Some("width:96.3pt;height:34.6pt"));
    assert!(shape.attributes().any(|a| a.name() == "ole"));

    // Inline lowering: w:position in the run's properties.
    let runs = elements(root, "r");
    let eq_run = runs
        .iter()
        .find(|r| r.descendants().any(|n| n.tag_name().name() == "object"))
        .unwrap();
    let rpr = eq_run.children().find(|c| c.tag_name().name() == "rPr").unwrap();
    let position = rpr.children().find(|c| c.tag_name().name() == "position").unwrap();
    assert_eq!(attr_local(position, "val"), Some("-24"));

    // VML imagedata and OLEObject point at the right relationships.
    let imagedata = elements(root, "imagedata")[0];
    let image_rid = attr_local(imagedata, "id").unwrap();
    let ole = elements(root, "OLEObject")[0];
    assert_eq!(attr_local(ole, "Type"), Some("Embed"));
    assert_eq!(attr_local(ole, "ProgID"), Some("Formularly.Equation"));
    assert_eq!(attr_local(ole, "DrawAspect"), Some("Content"));
    assert_eq!(attr_local(ole, "ShapeID"), Some("_x0000_i1025"));
    let ole_rid = attr_local(ole, "id").unwrap();
    assert_ne!(image_rid, ole_rid);

    // Relationships resolve to existing media and embedding parts.
    let rels = package.relationships("word/document.xml").unwrap();
    let image_target = rels.items.iter().find(|r| r.id == image_rid).unwrap();
    assert_eq!(image_target.rel_type, opc::RT_IMAGE);
    assert_eq!(image_target.target, "media/eqe_eq_0123456789AB.emf");
    assert!(package.has("word/media/eqe_eq_0123456789AB.emf"));
    let ole_target = rels.items.iter().find(|r| r.id == ole_rid).unwrap();
    assert_eq!(ole_target.rel_type, opc::RT_OLE_OBJECT);
    assert_eq!(ole_target.target, "embeddings/eqe_eq_0123456789AB.bin");
    let ole_bytes = package.get("word/embeddings/eqe_eq_0123456789AB.bin").unwrap();

    // Every carrier holds the same canonical payload bytes.
    let emf_text = String::from_utf8_lossy(package.get("word/media/eqe_eq_0123456789AB.emf").unwrap()).into_owned();
    assert!(emf_text.contains(&canonical));
    assert_eq!(cfb::extract_equation_json(ole_bytes).as_deref(), Some(canonical.as_str()));
    let stored = store::parse_store_payloads(&parsed(&package, "customXml/item1.xml"));
    assert_eq!(canonical_json(&stored[0]).unwrap(), canonical);

    // OLE plumbing streams.
    let container = cfb::read_cfb(ole_bytes).unwrap();
    assert_eq!(container.root_clsid, object::CLSID_BYTES);
    for stream in ["\x01CompObj", "\x01Ole", "\x03ObjInfo", "Formularly Equation", "Formularly Preview"] {
        assert!(container.stream(stream).is_some(), "missing stream {stream:?}");
    }
    let compobj = cfb::decode_compobj(container.stream("\x01CompObj").unwrap()).unwrap();
    assert_eq!(compobj.progid, "Formularly.Equation");
    assert_eq!(compobj.user_type, "Formularly Equation");
    assert_eq!(compobj.clipboard_format, "Formularly Equation Data");
    assert_eq!(container.stream("\x01Ole").unwrap().len(), 20);
    assert_eq!(container.stream("\x03ObjInfo").unwrap(), &[0, 0, 3, 0, 4, 0]);
    assert_eq!(
        container.stream("Formularly Preview").unwrap(),
        package.get("word/media/eqe_eq_0123456789AB.emf").unwrap()
    );

    // Content types.
    assert_eq!(
        package.content_type_of("word/media/eqe_eq_0123456789AB.emf").as_deref(),
        Some("image/x-emf")
    );
    assert_eq!(
        package.content_type_of("word/embeddings/eqe_eq_0123456789AB.bin").as_deref(),
        Some("application/vnd.openxmlformats-officedocument.oleObject")
    );
    assert_eq!(
        package.content_type_of("customXml/itemProps1.xml").as_deref(),
        Some("application/vnd.openxmlformats-officedocument.customXmlProperties+xml")
    );
    // Store plumbing.
    assert_eq!(
        package.content_type_of("customXml/item1.xml").as_deref(),
        Some("application/xml")
    );
    let store_rels = package.relationships("customXml/item1.xml").unwrap();
    assert_eq!(store_rels.items[0].rel_type, opc::RT_CUSTOM_XML_PROPS);
    assert_eq!(store_rels.items[0].target, "itemProps1.xml");
    let props = parsed(&package, "customXml/itemProps1.xml");
    let props_tree = roxmltree::Document::parse(&props).unwrap();
    let item_id = attr_local(props_tree.root_element(), "itemID").unwrap();
    assert!(item_id.starts_with('{') && item_id.ends_with('}') && item_id.len() == 38);
    // Compatibility mode 15.
    let settings = parsed(&package, "word/settings.xml");
    let settings_tree = roxmltree::Document::parse(&settings).unwrap();
    let compat = elements(settings_tree.root_element(), "compatSetting")
        .into_iter()
        .find(|n| attr_local(*n, "name") == Some("compatibilityMode"))
        .unwrap();
    assert_eq!(attr_local(compat, "val"), Some("15"));
}

#[test]
fn display_equation_is_centred_in_its_own_paragraph() {
    let eq = equation("eq_AAAAAAAAAAAA", "display", 8.0);
    let mut doc = Docx::new();
    doc.add_text("Before");
    doc.add_display_equation(eq);
    doc.add_text("After");
    let bytes = doc.to_bytes().unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    let document = parsed(&package, "word/document.xml");
    let tree = roxmltree::Document::parse(&document).unwrap();
    let root = tree.root_element();
    let paragraphs = elements(root, "p");
    assert_eq!(paragraphs.len(), 3);
    let middle = paragraphs[1];
    let ppr = middle.children().find(|c| c.tag_name().name() == "pPr").unwrap();
    let jc = ppr.children().find(|c| c.tag_name().name() == "jc").unwrap();
    assert_eq!(attr_local(jc, "val"), Some("center"));
    // The equation run carries no baseline lowering.
    let eq_run = middle
        .children()
        .find(|c| c.tag_name().name() == "r")
        .unwrap();
    assert!(!eq_run.descendants().any(|n| n.tag_name().name() == "position"));
    assert!(middle.descendants().any(|n| n.tag_name().name() == "OLEObject"));
    assert!(elements(root, "sdt").is_empty());
}

#[test]
fn numbered_display_equations_use_tabs_seq_and_number_bookmarks() {
    let first = equation("eq_AAAAAAAAAAAA", "display", 8.0);
    let second = equation("eq_BBBBBBBBBBBB", "display", 8.0);
    let mut doc = Docx::new();
    doc.add_numbered_equation(first);
    doc.add_numbered_equation(second);
    doc.add_reference_paragraph("See ", "eq_AAAAAAAAAAAA");
    let bytes = doc.to_bytes().unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    let document = parsed(&package, "word/document.xml");
    let tree = roxmltree::Document::parse(&document).unwrap();
    let root = tree.root_element();
    let paragraphs = elements(root, "p");
    assert_eq!(paragraphs.len(), 3);

    for (index, paragraph) in paragraphs[..2].iter().enumerate() {
        let ppr = paragraph.children().find(|c| c.tag_name().name() == "pPr").unwrap();
        let tabs = ppr.children().find(|c| c.tag_name().name() == "tabs").unwrap();
        let stops: Vec<(String, String)> = tabs
            .children()
            .filter(|c| c.tag_name().name() == "tab")
            .map(|c| {
                (
                    attr_local(c, "val").unwrap().to_string(),
                    attr_local(c, "pos").unwrap().to_string(),
                )
            })
            .collect();
        assert_eq!(
            stops,
            vec![
                ("center".to_string(), "4320".to_string()),
                ("right".to_string(), "8640".to_string())
            ]
        );
        // Layout: tab, equation, tab, bookmark with SEQ field.
        let children: Vec<&str> = paragraph
            .children()
            .filter(|c| c.is_element())
            .map(|c| c.tag_name().name())
            .collect();
        assert_eq!(children[0], "pPr");
        assert_eq!(children[1], "r"); // tab
        assert_eq!(children[2], "r"); // equation
        // Depth 8 pt = 16 half-points: the picture is lowered by its baseline
        // depth so the equation and its number share one baseline.
        let eq_run = elements(*paragraph, "r")[1];
        let position = eq_run
            .descendants()
            .find(|n| n.tag_name().name() == "position")
            .expect("numbered equation is lowered by its baseline depth");
        assert_eq!(attr_local(position, "val"), Some("-16"));
        assert_eq!(children[3], "r"); // tab
        assert_eq!(children[4], "bookmarkStart");
        assert_eq!(*children.last().unwrap(), "bookmarkEnd");
        let instr: String = elements(*paragraph, "instrText")
            .iter()
            .map(|n| n.text().unwrap_or(""))
            .collect();
        assert!(instr.contains("SEQ Equation") && instr.contains("\\* ARABIC"), "{instr}");
        let bookmark = elements(*paragraph, "bookmarkStart")[0];
        let expected = format!("meqnum_{}", &["AAAAAAAAAAAA", "BBBBBBBBBBBB"][index]);
        assert_eq!(attr_local(bookmark, "name"), Some(expected.as_str()));
        // Cached counter value appears as its own text run.
        let texts: Vec<&str> = elements(*paragraph, "t")
            .iter()
            .map(|n| n.text().unwrap_or(""))
            .collect();
        let counter = (index + 1).to_string();
        assert!(texts.contains(&counter.as_str()), "{texts:?}");
        assert_eq!(texts.first().copied(), Some("("));
        assert_eq!(texts.last().copied(), Some(")"));
    }

    // Cross-reference paragraph: REF field against the number bookmark.
    let reference = paragraphs[2];
    let instr: String = elements(reference, "instrText")
        .iter()
        .map(|n| n.text().unwrap_or(""))
        .collect();
    assert!(instr.contains("REF meqnum_AAAAAAAAAAAA"), "{instr}");
    let texts: Vec<&str> = elements(reference, "t")
        .iter()
        .map(|n| n.text().unwrap_or(""))
        .collect();
    assert!(texts.contains(&"(1)"));
    // Bookmark ids are unique and closed.
    let starts: Vec<&str> = elements(root, "bookmarkStart")
        .iter()
        .filter_map(|n| attr_local(*n, "id"))
        .collect();
    let ends: Vec<&str> = elements(root, "bookmarkEnd")
        .iter()
        .filter_map(|n| attr_local(*n, "id"))
        .collect();
    assert_eq!(starts, ends);
    let unique: std::collections::BTreeSet<&str> = starts.iter().copied().collect();
    assert_eq!(unique.len(), starts.len());
}

#[test]
fn blank_template_keeps_styles_and_uses_next_store_index() {
    let eq = equation("eq_0123456789AB", "inline", 12.0);
    let mut doc = Docx::blank();
    doc.add_paragraph(Paragraph::new().text("Roots: ").inline_equation(eq));
    let bytes = doc.to_bytes().unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    assert_all_parts_well_formed(&package);
    assert!(package.has("word/styles.xml"));
    assert!(package.has("word/theme/theme1.xml"));
    let document = parsed(&package, "word/document.xml");
    assert!(!document.contains("Baseline template paragraph"));
    let tree = roxmltree::Document::parse(&document).unwrap();
    assert!(tree.root_element().descendants().any(|n| n.tag_name().name() == "object"));
    // The template's bibliography customXml item1 is untouched; the equation
    // store takes the next free slot.
    let store_xml = parsed(&package, "customXml/item2.xml");
    assert!(store_xml.contains("urn:formularly:equation:1"));
    assert_eq!(store::parse_store_payloads(&store_xml).len(), 1);
    assert!(parsed(&package, "customXml/item1.xml").contains("b:Sources"));
    assert!(package.has("customXml/itemProps2.xml"));
    assert!(package.has("customXml/_rels/item2.xml.rels"));
    let rels = package.relationships("word/document.xml").unwrap();
    assert!(rels.find(opc::RT_CUSTOM_XML, "../customXml/item2.xml").is_some());
}

#[test]
fn appended_document_keeps_existing_equations_and_ids_unique() {
    let first = equation("eq_AAAAAAAAAAAA", "inline", 12.0);
    let mut doc = Docx::new();
    doc.add_paragraph(Paragraph::new().text("One ").inline_equation(first));
    let first_bytes = doc.to_bytes().unwrap();

    let second = equation("eq_BBBBBBBBBBBB", "display", 8.0);
    let mut reopened = Docx::open(&first_bytes).unwrap();
    reopened.add_numbered_equation(second);
    let bytes = reopened.to_bytes().unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    assert_all_parts_well_formed(&package);
    let document = parsed(&package, "word/document.xml");
    let tree = roxmltree::Document::parse(&document).unwrap();
    let root = tree.root_element();
    assert_eq!(elements(root, "OLEObject").len(), 2);
    // Shape ids are distinct across the append.
    let shapes: Vec<&str> = elements(root, "shape")
        .iter()
        .filter_map(|n| attr_local(*n, "id"))
        .collect();
    assert_eq!(shapes.len(), 2);
    assert_ne!(shapes[0], shapes[1]);
    // Store holds both equations.
    let stored = store::parse_store_payloads(&parsed(&package, "customXml/item1.xml"));
    assert_eq!(stored.len(), 2);
    // Relationship ids are unique and the new media/embeddings exist.
    let rels = package.relationships("word/document.xml").unwrap();
    let ids: Vec<&str> = rels.items.iter().map(|r| r.id.as_str()).collect();
    let unique: std::collections::BTreeSet<&str> = ids.iter().copied().collect();
    assert_eq!(ids.len(), unique.len());
    for part in [
        "word/media/eqe_eq_AAAAAAAAAAAA.emf",
        "word/media/eqe_eq_BBBBBBBBBBBB.emf",
        "word/embeddings/eqe_eq_AAAAAAAAAAAA.bin",
        "word/embeddings/eqe_eq_BBBBBBBBBBBB.bin",
    ] {
        assert!(package.has(part), "missing {part}");
    }
    // Every media and embedding relationship is referenced by an r:id in XML.
    let referenced: std::collections::BTreeSet<&str> = tree
        .root_element()
        .descendants()
        .flat_map(|n| n.attributes())
        .filter(|a| a.name() == "id" || a.name() == "embed")
        .map(|a| a.value())
        .collect();
    for rel in &rels.items {
        if rel.rel_type == opc::RT_IMAGE || rel.rel_type == opc::RT_OLE_OBJECT {
            assert!(referenced.contains(rel.id.as_str()), "orphan relationship {}", rel.id);
        }
    }
}

#[test]
fn wmf_and_png_pictures_are_supported() {
    let wmf_value = payload("eq_CCCCCCCCCCCC", "inline", 4.0);
    let wmf_canonical = canonical_json(&wmf_value).unwrap();
    let wmf_eq = OwnEquation::new(
        wmf_value,
        EquationPicture::wmf(fixture::minimal_wmf(&wmf_canonical, 96.3, 34.6, 4.0)),
    )
    .unwrap();
    let png_value = payload("eq_DDDDDDDDDDDD", "display", 4.0);
    let png_eq = OwnEquation::new(
        png_value,
        EquationPicture::png(b"\x89PNG\r\n\x1a\nnot-really-a-png".to_vec()),
    )
    .unwrap();
    let mut doc = Docx::new();
    doc.add_paragraph(Paragraph::new().inline_equation(wmf_eq));
    doc.add_display_equation(png_eq);
    let bytes = doc.to_bytes().unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    assert!(package.has("word/media/eqe_eq_CCCCCCCCCCCC.wmf"));
    assert!(package.has("word/media/eqe_eq_DDDDDDDDDDDD.png"));
    assert_eq!(
        package.content_type_of("word/media/eqe_eq_CCCCCCCCCCCC.wmf").as_deref(),
        Some("image/x-wmf")
    );
    assert_eq!(
        package.content_type_of("word/media/eqe_eq_DDDDDDDDDDDD.png").as_deref(),
        Some("image/png")
    );
}

#[test]
fn a_document_holds_inline_display_numbered_and_chemistry_equations() {
    let inline = equation("eq_000000000001", "inline", 4.0);
    let display = equation("eq_000000000002", "display", 8.0);
    let numbered = equation("eq_000000000003", "display", 8.0);
    // Chemistry equation with a richer AST and LaTeX escapes.
    let mut chem = payload("eq_000000000004", "display", 8.0);
    chem["ast"] = json!({
        "version": 1, "type": "math", "style": "display",
        "children": [
            {"type": "template", "template": "chem-equation", "slots": [[
                {"type": "text", "text": "2H₂ + O₂ → 2H₂O", "role": "chem"}
            ]]},
            {"type": "char", "value": "Δ", "role": "symbol"}
        ]
    });
    chem["latex"] = json!("\\ce{2H2 + O2 -> 2H2O} \\quad \\Delta");
    chem["metadata"] = json!({"title": "Water formation", "alt": "2 H2 plus O2 gives 2 H2O"});
    seal_payload(&mut chem).unwrap();
    let chem_canonical = canonical_json(&chem).unwrap();
    let chem_eq = OwnEquation::new(
        chem,
        EquationPicture::emf(fixture::minimal_emf(&chem_canonical, 96.3, 34.6, 8.0)),
    )
    .unwrap();

    let mut doc = Docx::new();
    doc.add_paragraph(Paragraph::new().text("Inline: ").inline_equation(inline));
    doc.add_display_equation(display);
    doc.add_numbered_equation(numbered);
    doc.add_display_equation(chem_eq);
    let bytes = doc.to_bytes().unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    assert_all_parts_well_formed(&package);
    let document = parsed(&package, "word/document.xml");
    let tree = roxmltree::Document::parse(&document).unwrap();
    assert_eq!(elements(tree.root_element(), "object").len(), 4);
    assert!(elements(tree.root_element(), "sdt").is_empty());
    let stored = store::parse_store_payloads(&parsed(&package, "customXml/item1.xml"));
    assert_eq!(stored.len(), 4);
    let chem_stored = stored
        .iter()
        .find(|p| p["id"] == "eq_000000000004")
        .unwrap();
    assert_eq!(chem_stored["latex"], "\\ce{2H2 + O2 -> 2H2O} \\quad \\Delta");
    assert_eq!(chem_stored["metadata"]["title"], "Water formation");
    let chem_canonical_text = canonical_json(chem_stored).unwrap();
    assert!(chem_canonical_text.contains("Δ"));
    assert!(chem_canonical_text.contains("\\ce{2H2 + O2 -> 2H2O}"));
    // All relationships point at existing parts and IDs are unique.
    let rels = package.relationships("word/document.xml").unwrap();
    let mut seen = std::collections::BTreeSet::new();
    for rel in &rels.items {
        assert!(seen.insert(rel.id.clone()), "duplicate relationship id");
        let target = opc::resolve_target("word/document.xml", &rel.target);
        assert!(package.has(&target), "relationship target {target} is missing");
    }
}

#[test]
fn content_types_cover_every_part() {
    let eq = equation("eq_0123456789AB", "inline", 12.0);
    let mut doc = Docx::new();
    doc.add_paragraph(Paragraph::new().inline_equation(eq));
    let bytes = doc.to_bytes().unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    for name in package.names() {
        if name == "[Content_Types].xml" {
            continue;
        }
        assert!(
            package.content_type_of(name).is_some(),
            "part {name} has no content type"
        );
    }
}

#[test]
fn example_document_is_byte_deterministic() {
    let make = || {
        let eq = equation("eq_0123456789AB", "inline", 12.0);
        let mut doc = Docx::new();
        doc.add_text("Intro");
        doc.add_paragraph(Paragraph::new().text("x = ").inline_equation(eq));
        doc.to_bytes().unwrap()
    };
    assert_eq!(make(), make());
}

#[test]
fn picture_format_sniffing() {
    let canonical = canonical_json(&payload("eq_0123456789AB", "inline", 12.0)).unwrap();
    let emf = fixture::minimal_emf(&canonical, 96.3, 34.6, 12.0);
    let wmf = fixture::minimal_wmf(&canonical, 96.3, 34.6, 12.0);
    assert_eq!(PictureFormat::sniff(&emf), Some(PictureFormat::Emf));
    assert_eq!(PictureFormat::sniff(&wmf), Some(PictureFormat::Wmf));
    assert_eq!(PictureFormat::sniff(b"\x89PNG\r\n\x1a\n...."), Some(PictureFormat::Png));
    assert_eq!(PictureFormat::sniff(b"nope"), None);
}


fn payload_sized(id: &str, kind: &str, width_pt: f64, height_pt: f64, depth_pt: f64, rev: i64, latex: &str) -> Value {
    let mut value = json!({
        "format": "formularly-equation",
        "version": 1,
        "id": id,
        "rev": rev,
        "kind": kind,
        "source": "editor",
        "created": "2026-01-01T00:00:00Z",
        "updated": "2026-01-02T00:00:00Z",
        "ast": {"version": 1, "type": "math", "style": kind,
                "children": [{"type": "char", "value": "y", "role": "variable"}]},
        "latex": latex,
        "render": object::derive_render(width_pt, height_pt, depth_pt, 12.0, 600, "#000000"),
    });
    value["render"]["media"] = json!({"emf": media_part_name(id, "emf")});
    seal_payload(&mut value).unwrap();
    value
}

#[test]
fn replace_equation_in_place_updates_payload_picture_and_geometry() {
    use formularly_ooxml::docx::replace_equation_in_place;

    let inline = equation("eq_000000000001", "inline", 12.0);
    let numbered = equation("eq_000000000002", "display", 8.0);
    let mut doc = Docx::new();
    doc.add_paragraph(Paragraph::new().text("Inline: ").inline_equation(inline));
    doc.add_numbered_equation(numbered);
    let original = doc.to_bytes().unwrap();
    let before = Package::from_bytes(&original).unwrap();
    let before_rels = before.relationships("word/document.xml").unwrap();
    let image_rid = before_rels
        .items
        .iter()
        .find(|r| r.rel_type == opc::RT_IMAGE && r.target.contains("eq_000000000001"))
        .unwrap()
        .id
        .clone();
    let ole_rid = before_rels
        .items
        .iter()
        .find(|r| r.rel_type == opc::RT_OLE_OBJECT && r.target.contains("eq_000000000001"))
        .unwrap()
        .id
        .clone();

    // New geometry: 120 x 40 pt with a 16 pt depth and revision 2.
    let updated_value = payload_sized(
        "eq_000000000001", "inline", 120.0, 40.0, 16.0, 2, "y = 2",
    );
    let updated_canonical = canonical_json(&updated_value).unwrap();
    let updated = OwnEquation::new(
        updated_value,
        EquationPicture::emf(fixture::minimal_emf(&updated_canonical, 120.0, 40.0, 16.0)),
    )
    .unwrap();
    let bytes = replace_equation_in_place(&original, &updated).unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    assert_all_parts_well_formed(&package);
    let document = parsed(&package, "word/document.xml");
    let tree = roxmltree::Document::parse(&document).unwrap();
    let root = tree.root_element();

    // Geometry updated: 120 x 40 pt = 2400 x 800 twips, position -32.
    assert!(document.contains("w:dxaOrig=\"2400\" w:dyaOrig=\"800\""));
    assert!(document.contains("style=\"width:120pt;height:40pt\""));
    assert!(document.contains("<w:position w:val=\"-32\"/>"));
    // Relationship ids and shape ids are preserved (no new orphan links).
    assert!(document.contains(&format!("r:id=\"{}\"", image_rid)));
    assert!(document.contains(&format!("r:id=\"{}\"", ole_rid)));
    assert_eq!(document.matches("ProgID=\"Formularly.Equation\"").count(), 2);
    assert!(document.contains("w:name=\"meqnum_000000000002\""));
    let after_rels = package.relationships("word/document.xml").unwrap();
    assert_eq!(before_rels.items.len(), after_rels.items.len());

    // Media, embedding and store carry the new payload.
    let emf_bytes = package.get("word/media/eqe_eq_000000000001.emf").unwrap();
    assert!(String::from_utf8_lossy(emf_bytes).contains(&updated_canonical));
    let ole_bytes = package.get("word/embeddings/eqe_eq_000000000001.bin").unwrap();
    assert_eq!(cfb::extract_equation_json(ole_bytes).as_deref(), Some(updated_canonical.as_str()));
    let stored = store::parse_store_payloads(&parsed(&package, "customXml/item1.xml"));
    assert_eq!(stored.len(), 2);
    let record = stored.iter().find(|p| p["id"] == "eq_000000000001").unwrap();
    assert_eq!(record["rev"], json!(2));
    assert_eq!(record["latex"], json!("y = 2"));
    assert_eq!(canonical_json(record).unwrap(), updated_canonical);

    // The numbered equation is still numbered and unchanged.
    assert_eq!(elements(root, "OLEObject").len(), 2);
    assert!(document.contains(" SEQ Equation \\* ARABIC "));

    // Replacing an equation that is not present is an error.
    let missing = equation("eq_000000000009", "inline", 4.0);
    let err = replace_equation_in_place(&bytes, &missing).unwrap_err();
    assert!(err.0.contains("eq_000000000009"));
}

#[test]
fn replace_equation_in_place_switches_picture_format() {
    use formularly_ooxml::docx::replace_equation_in_place;

    let inline = equation("eq_000000000001", "inline", 12.0);
    let mut doc = Docx::new();
    doc.add_paragraph(Paragraph::new().inline_equation(inline));
    let original = doc.to_bytes().unwrap();

    let value = payload_sized("eq_000000000001", "inline", 96.3, 34.6, 12.0, 2, "y");
    let canonical = canonical_json(&value).unwrap();
    let updated = OwnEquation::new(
        value,
        EquationPicture::wmf(fixture::minimal_wmf(&canonical, 96.3, 34.6, 12.0)),
    )
    .unwrap();
    let bytes = replace_equation_in_place(&original, &updated).unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    assert_all_parts_well_formed(&package);
    assert!(package.has("word/media/eqe_eq_000000000001.wmf"));
    assert!(!package.has("word/media/eqe_eq_000000000001.emf"));
    assert_eq!(
        package.content_type_of("word/media/eqe_eq_000000000001.wmf").as_deref(),
        Some("image/x-wmf")
    );
    let rels = package.relationships("word/document.xml").unwrap();
    assert!(rels.find(opc::RT_IMAGE, "media/eqe_eq_000000000001.wmf").is_some());
    // No override or part is left behind for the removed EMF picture.
    let content_types = package.content_types().unwrap();
    assert!(!content_types.contains("PartName=\"/word/media/eqe_eq_000000000001.emf\""));
    assert!(!package.has("word/media/eqe_eq_000000000001.emf"));
}

#[test]
fn reopening_continues_numbering_and_resolves_existing_references() {
    let first = equation("eq_AAAAAAAAAAAA", "display", 8.0);
    let mut doc = Docx::new();
    doc.add_numbered_equation(first);
    let bytes = doc.to_bytes().unwrap();

    let second = equation("eq_BBBBBBBBBBBB", "display", 8.0);
    let mut reopened = Docx::open(&bytes).unwrap();
    assert_eq!(reopened.cached_number("eq_AAAAAAAAAAAA"), Some("(1)"));
    reopened.add_numbered_equation(second);
    reopened.add_reference_paragraph("Back to ", "eq_AAAAAAAAAAAA");
    let new_bytes = reopened.to_bytes().unwrap();
    let package = Package::from_bytes(&new_bytes).unwrap();
    let document = parsed(&package, "word/document.xml");
    let tree = roxmltree::Document::parse(&document).unwrap();
    let tree_root = tree.root_element();
    // Second equation continues at 2; reference to the first stays cached (1).
    let paragraphs = elements(tree_root, "p");
    let texts: Vec<Vec<&str>> = paragraphs
        .iter()
        .map(|p| {
            elements(*p, "t")
                .iter()
                .map(|t| t.text().unwrap_or(""))
                .collect()
        })
        .collect();
    assert!(texts[0].contains(&"1"));
    assert!(texts[1].contains(&"2"));
    assert!(texts[2].contains(&"(1)"));
    assert!(document.contains("REF meqnum_AAAAAAAAAAAA"));
    let stored = store::parse_store_payloads(&parsed(&package, "customXml/item1.xml"));
    assert_eq!(stored.len(), 2);
    let sequential: Vec<i64> = texts
        .iter()
        .flatten()
        .filter_map(|t| t.parse::<i64>().ok())
        .collect();
    assert!(sequential.contains(&1) && sequential.contains(&2));
}

#[test]
fn plain_text_document_has_no_equation_parts() {
    let mut doc = Docx::new();
    doc.add_text("a < b & c \"quoted\"");
    let bytes = doc.to_bytes().unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    assert_all_parts_well_formed(&package);
    let document = parsed(&package, "word/document.xml");
    assert!(document.contains("a &lt; b &amp; c \"quoted\""));
    assert!(!package.has("customXml/item1.xml"));
    assert!(!package.has("word/media/eqe_eq_000000000001.emf"));
    let tree = roxmltree::Document::parse(&document).unwrap();
    let text: String = elements(tree.root_element(), "t")
        .iter()
        .map(|t| t.text().unwrap_or(""))
        .collect();
    assert_eq!(text, "a < b & c \"quoted\"");
}

#[test]
fn display_equation_with_numbering_settings_is_numbered_automatically() {
    let mut value = payload_sized(
        "eq_000000000001", "display", 96.3, 34.6, 8.0, 1, "z = 1",
    );
    value["numbering"] = json!({"enabled": true, "seq_name": "Equation", "template": "({n})"});
    seal_payload(&mut value).unwrap();
    let canonical = canonical_json(&value).unwrap();
    let eq = OwnEquation::new(
        value,
        EquationPicture::emf(fixture::minimal_emf(&canonical, 96.3, 34.6, 8.0)),
    )
    .unwrap();
    let mut doc = Docx::new();
    doc.add_display_equation(eq);
    assert_eq!(doc.cached_number("eq_000000000001"), Some("(1)"));
    let bytes = doc.to_bytes().unwrap();
    let package = Package::from_bytes(&bytes).unwrap();
    let document = parsed(&package, "word/document.xml");
    assert!(document.contains("SEQ Equation"));
    assert!(document.contains("w:name=\"meqnum_000000000001\""));
    assert!(document.contains("<w:tab w:val=\"center\" w:pos=\"4320\"/>"));
}
