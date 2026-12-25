use std::collections::{BTreeMap, BTreeSet};
use std::io::{Cursor, Read, Write};

use formularly_ooxml::pptx::{
    parse_equation_ole, Picture, PictureFormat, PptxDeck, PptxEquation, SlideAnchorKind,
};
use serde_json::json;

fn fixture(name: &str) -> Vec<u8> {
    std::fs::read(format!(
        "{}/tests/fixtures/{name}",
        env!("CARGO_MANIFEST_DIR")
    ))
    .unwrap_or_else(|error| panic!("read fixture {name}: {error}"))
}

fn emf_picture() -> Picture {
    let mut data = vec![0u8; 88];
    data[0..4].copy_from_slice(&1u32.to_le_bytes());
    data[4..8].copy_from_slice(&88u32.to_le_bytes());
    data[40..44].copy_from_slice(b" EMF");
    data[44..48].copy_from_slice(&0x0001_0000u32.to_le_bytes());
    Picture::new(PictureFormat::Emf, data)
}

fn make_equation(
    id: &str,
    latex: &str,
    width_pt: f64,
    height_pt: f64,
    baseline_pt: f64,
) -> PptxEquation {
    let payload = json!({
        "format": "formularly-equation",
        "version": 1,
        "id": id,
        "rev": 1,
        "kind": "display",
        "source": "legacy-omml",
        "ast": {"type": "math", "version": 1, "style": "display", "children": []},
        "latex": latex,
        "render": {
            "width_pt": width_pt,
            "height_pt": height_pt,
            "depth_pt": baseline_pt
        }
    });
    PptxEquation::new(
        id,
        latex,
        payload.to_string(),
        emf_picture(),
        width_pt,
        height_pt,
        baseline_pt,
    )
}

fn unzip(bytes: &[u8]) -> BTreeMap<String, Vec<u8>> {
    let mut archive = zip::ZipArchive::new(Cursor::new(bytes)).expect("zip archive");
    let mut out = BTreeMap::new();
    for index in 0..archive.len() {
        let mut file = archive.by_index(index).expect("zip entry");
        if file.is_dir() {
            continue;
        }
        let name = file.name().to_string();
        let mut data = Vec::new();
        file.read_to_end(&mut data).expect("read entry");
        out.insert(name, data);
    }
    out
}

fn zip_parts(parts: &BTreeMap<String, Vec<u8>>) -> Vec<u8> {
    let mut cursor = Cursor::new(Vec::new());
    {
        let mut writer = zip::ZipWriter::new(&mut cursor);
        let options = zip::write::SimpleFileOptions::default()
            .compression_method(zip::CompressionMethod::Deflated);
        for (name, data) in parts {
            writer.start_file(name.as_str(), options).expect("start entry");
            writer.write_all(data).expect("write entry");
        }
        writer.finish().expect("finish zip");
    }
    cursor.into_inner()
}

fn text_of(parts: &BTreeMap<String, Vec<u8>>, name: &str) -> String {
    String::from_utf8(
        parts
            .get(name)
            .unwrap_or_else(|| panic!("missing part {name}"))
            .clone(),
    )
    .expect("utf-8 part")
}

fn parse(text: &str) -> roxmltree::Document<'_> {
    roxmltree::Document::parse(text.trim_start_matches('\u{feff}')).expect("well-formed XML")
}

fn descendants<'a, 'input>(
    doc: &'a roxmltree::Document<'input>,
    local: &'a str,
) -> impl Iterator<Item = roxmltree::Node<'a, 'input>> + 'a {
    doc.descendants()
        .filter(move |node| node.is_element() && node.tag_name().name() == local)
}

fn assert_package_is_consistent(parts: &BTreeMap<String, Vec<u8>>) {
    for (name, data) in parts {
        if name.ends_with(".xml") || name.ends_with(".rels") {
            let text = String::from_utf8(data.clone()).expect("utf-8 XML part");
            parse(&text);
        }
    }
    for (name, data) in parts {
        if !name.ends_with(".rels") {
            continue;
        }
        let source = if name == "_rels/.rels" {
            String::new()
        } else {
            let stem = name.trim_end_matches(".rels");
            match stem.rsplit_once("/_rels/") {
                Some((dir, base)) => format!("{dir}/{base}"),
                None => stem.trim_start_matches("_rels/").to_string(),
            }
        };
        let text = String::from_utf8(data.clone()).unwrap();
        let doc = parse(&text);
        let mut ids = BTreeSet::new();
        for rel in descendants(&doc, "Relationship") {
            let id = rel.attribute("Id").expect("relationship id").to_string();
            assert!(ids.insert(id.clone()), "duplicate relationship {id} in {name}");
            let target = rel.attribute("Target").expect("relationship target");
            let resolved = if let Some(stripped) = target.strip_prefix('/') {
                stripped.to_string()
            } else {
                let base = source.rsplit_once('/').map(|(dir, _)| dir).unwrap_or("");
                let joined = if base.is_empty() {
                    target.to_string()
                } else {
                    format!("{base}/{target}")
                };
                let mut stack: Vec<&str> = Vec::new();
                for piece in joined.split('/') {
                    match piece {
                        "" | "." => {}
                        ".." => {
                            stack.pop();
                        }
                        other => stack.push(other),
                    }
                }
                stack.join("/")
            };
            assert!(
                parts.contains_key(&resolved),
                "relationship {id} in {name} points at missing part {resolved}"
            );
        }
    }
    let types = text_of(parts, "[Content_Types].xml");
    let doc = parse(&types);
    for node in descendants(&doc, "Override") {
        let part = node
            .attribute("PartName")
            .expect("PartName")
            .trim_start_matches('/');
        assert!(
            parts.contains_key(part),
            "content type override for missing part {part}"
        );
    }
}

fn frame_geometry(xml: &str) -> Vec<(i64, i64, i64, i64)> {
    let doc = parse(xml);
    let mut out = Vec::new();
    for node in descendants(&doc, "graphicFrame") {
        let xfrm = node
            .children()
            .find(|n| n.is_element() && n.tag_name().name() == "xfrm")
            .expect("graphicFrame xfrm");
        let off = xfrm
            .children()
            .find(|n| n.is_element() && n.tag_name().name() == "off")
            .expect("off");
        let ext = xfrm
            .children()
            .find(|n| n.is_element() && n.tag_name().name() == "ext")
            .expect("ext");
        out.push((
            off.attribute("x").unwrap().parse().unwrap(),
            off.attribute("y").unwrap().parse().unwrap(),
            ext.attribute("cx").unwrap().parse().unwrap(),
            ext.attribute("cy").unwrap().parse().unwrap(),
        ));
    }
    out
}

#[test]
fn legacy_picture_anchors_become_ole_frames_at_the_same_geometry() {
    let bytes = fixture("own-slides.pptx");
    let mut deck = PptxDeck::open(&bytes).expect("open deck");
    let legacy = deck.find_legacy_equations().expect("scan legacy");
    assert_eq!(legacy.len(), 3);
    assert!(legacy.iter().all(|eq| eq.anchor == SlideAnchorKind::Picture));
    let by_id: BTreeMap<String, _> = legacy
        .iter()
        .map(|eq| (eq.equation_id.clone().unwrap_or_default(), eq.clone()))
        .collect();
    assert_eq!(by_id.len(), 3);
    assert!(by_id["eq_5Q207Y2DRGHS"].numbered);
    assert_eq!(by_id["eq_5Q207Y2DRGHS"].display_number.as_deref(), Some("(1)"));
    assert!(!by_id["eq_038ZCY3HQCCV"].numbered);
    assert!(by_id["eq_CNC1BG9255WW"].numbered);
    assert_eq!(by_id["eq_CNC1BG9255WW"].display_number.as_deref(), Some("(2)"));
    assert_eq!(by_id["eq_5Q207Y2DRGHS"].x_emu, 1_794_301);
    assert_eq!(by_id["eq_5Q207Y2DRGHS"].y_emu, 1_845_740);
    assert_eq!(by_id["eq_5Q207Y2DRGHS"].width_emu, 1_319_852);
    assert_eq!(by_id["eq_5Q207Y2DRGHS"].height_emu, 368_610);
    assert!(by_id["eq_038ZCY3HQCCV"]
        .latex
        .as_deref()
        .unwrap_or_default()
        .contains("\\int"));
    assert!(by_id["eq_038ZCY3HQCCV"].legacy_omml.is_some());

    let results = deck
        .convert_legacy_equations(|legacy| {
            let id = legacy.equation_id.clone().expect("legacy id");
            let width_pt = legacy.width_emu as f64 / 12_700.0;
            let height_pt = legacy.height_emu as f64 / 12_700.0;
            let mut eq = make_equation(&id, "x^2", width_pt, height_pt, height_pt / 4.0);
            if legacy.numbered {
                eq = eq.numbered();
            }
            Ok(Some(eq))
        })
        .expect("convert");
    assert_eq!(results.len(), 3);
    let converted: BTreeMap<String, _> = results
        .iter()
        .map(|item| (item.id.clone(), item.clone()))
        .collect();
    assert_eq!(converted["eq_5Q207Y2DRGHS"].number_text.as_deref(), Some("(1)"));
    assert_eq!(converted["eq_CNC1BG9255WW"].number_text.as_deref(), Some("(2)"));
    assert_eq!(converted["eq_5Q207Y2DRGHS"].x_emu, 1_794_301);
    assert_eq!(converted["eq_5Q207Y2DRGHS"].y_emu, 1_845_740);
    assert_eq!(converted["eq_5Q207Y2DRGHS"].width_emu, 1_319_852);
    assert_eq!(converted["eq_5Q207Y2DRGHS"].height_emu, 368_610);
    assert_eq!(converted["eq_038ZCY3HQCCV"].x_emu, 1_609_766);
    assert_eq!(converted["eq_CNC1BG9255WW"].y_emu, 4_440_924);

    let out = deck.save().expect("save");
    let parts = unzip(&out);
    assert_package_is_consistent(&parts);
    let slide = text_of(&parts, "ppt/slides/slide1.xml");
    assert_eq!(slide.matches("<p:graphicFrame>").count(), 3);
    assert_eq!(slide.matches("progId=\"Formularly.Equation\"").count(), 6);
    assert_eq!(slide.matches("<p:oleObj ").count(), 6);
    assert!(!slide.contains("a14:m"));
    assert!(!slide.contains("oMath"));
    assert!(slide.contains(">（1）<") || slide.contains(">(1)<"));
    assert!(slide.contains(">(2)<"));
    assert!(!slide.contains(">26<"));
    assert!(slide.contains("mc:AlternateContent"));
    let media: Vec<&String> = parts
        .keys()
        .filter(|name| name.starts_with("ppt/media/"))
        .collect();
    assert_eq!(media.len(), 3, "legacy PNG/SVG media are dropped: {media:?}");
    assert!(media.iter().all(|name| name.ends_with(".emf")));
    let embeddings: Vec<&String> = parts
        .keys()
        .filter(|name| name.starts_with("ppt/embeddings/"))
        .collect();
    assert_eq!(embeddings.len(), 3);
    for part in embeddings {
        let ole = parse_equation_ole(&parts[part]).expect("compound file");
        assert_eq!(ole.compobj.progid, "Formularly.Equation");
        let payload: serde_json::Value =
            serde_json::from_str(&ole.payload_json).expect("payload JSON");
        assert!(payload.get("id").is_some());
    }
    let store = text_of(&parts, "customXml/item1.xml");
    assert!(store.contains("<feq:equations"));
    assert_eq!(store.matches("<feq:equation ").count(), 3);

    // The reopened deck finds the converted equations and can update them in place.
    let mut reopened = PptxDeck::open(&out).expect("reopen");
    let found = reopened.find_equations().expect("find own");
    assert_eq!(found.len(), 3);
    let found_map: BTreeMap<String, _> = found
        .iter()
        .map(|item| (item.id.clone(), item.clone()))
        .collect();
    assert_eq!(found_map["eq_5Q207Y2DRGHS"].x_emu, 1_794_301);
    assert_eq!(found_map["eq_5Q207Y2DRGHS"].number_text.as_deref(), Some("(1)"));
    assert_eq!(found_map["eq_CNC1BG9255WW"].number_text.as_deref(), Some("(2)"));
    let updated = make_equation("eq_5Q207Y2DRGHS", "x^2+1", 110.0, 40.0, 10.0).numbered();
    let updated_geometry = reopened
        .update_equation("eq_5Q207Y2DRGHS", updated)
        .expect("update");
    assert_eq!(updated_geometry.id, "eq_5Q207Y2DRGHS");
    assert_eq!(updated_geometry.number_text.as_deref(), Some("(1)"));
    let saved = reopened.save().expect("save updated");
    let parts = unzip(&saved);
    assert_package_is_consistent(&parts);
    let found_after = PptxDeck::open(&saved)
        .expect("reopen updated")
        .find_equations()
        .expect("find updated");
    assert_eq!(found_after.len(), 3);
    let updated_entry = found_after
        .iter()
        .find(|item| item.id == "eq_5Q207Y2DRGHS")
        .expect("updated equation");
    assert_eq!(updated_entry.width_emu, 110 * 12_700);
    let updated_ole = parse_equation_ole(&parts[&updated_entry.ole_part]).expect("updated OLE");
    let updated_payload: serde_json::Value =
        serde_json::from_str(&updated_ole.payload_json).unwrap();
    assert_eq!(updated_payload["latex"], "x^2+1");
}

#[test]
fn omml_slide_equation_becomes_ole_frame_and_preserves_other_content() {
    let bytes = fixture("legacy-omml.pptx");
    let mut deck = PptxDeck::open(&bytes).expect("open deck");
    let legacy = deck.find_legacy_equations().expect("scan legacy");
    assert_eq!(legacy.len(), 1);
    let eq = &legacy[0];
    assert_eq!(eq.anchor, SlideAnchorKind::Omml);
    assert_eq!(eq.equation_id.as_deref(), Some("eq_Y5APP1FRGN3S"));
    assert!(eq.display);
    assert!(!eq.numbered);
    assert!(eq.omml.as_deref().unwrap_or_default().contains("oMathPara"));
    assert_eq!((eq.x_emu, eq.y_emu), (914_400, 1_600_000));
    assert_eq!((eq.width_emu, eq.height_emu), (5_486_400, 914_400));

    let results = deck
        .convert_legacy_equations(|legacy| {
            let id = legacy.equation_id.clone().unwrap_or_else(|| "eq_AAAAAAAAAAAA".into());
            Ok(Some(make_equation(&id, "\\frac{-b\\pm\\sqrt{b^2-4ac}}{2a}", 96.3, 34.6, 8.0)))
        })
        .expect("convert");
    assert_eq!(results.len(), 1);
    assert_eq!(results[0].id, "eq_Y5APP1FRGN3S");
    // The generic 6x1in text box keeps its centre; the frame fits the picture.
    assert_eq!(results[0].width_emu, 1_223_010);
    assert_eq!(results[0].height_emu, 439_420);
    assert_eq!(results[0].x_emu, 914_400 + (5_486_400 - 1_223_010) / 2);
    assert_eq!(results[0].y_emu, 1_600_000 + (914_400 - 439_420) / 2);

    let out = deck.save().expect("save");
    let parts = unzip(&out);
    assert_package_is_consistent(&parts);
    let slide = text_of(&parts, "ppt/slides/slide1.xml");
    assert_eq!(slide.matches("<p:graphicFrame>").count(), 1);
    assert_eq!(slide.matches("progId=\"Formularly.Equation\"").count(), 2);
    assert!(!slide.contains("oMath"));
    assert!(!slide.contains("a14:m"));
    assert!(parts.contains_key("ppt/media/image1.emf"));
    assert!(parts.contains_key("ppt/embeddings/oleObject1.bin"));
    let store = text_of(&parts, "customXml/item1.xml");
    assert_eq!(store.matches("<feq:equation ").count(), 1);
}

#[test]
fn multiple_slides_on_omml_fixture_are_all_converted() {
    // Duplicate the single-slide OMML fixture into a two-slide deck.
    let bytes = fixture("legacy-omml.pptx");
    let mut parts = unzip(&bytes);
    let slide = text_of(&parts, "ppt/slides/slide1.xml");
    parts.insert("ppt/slides/slide2.xml".into(), slide.into_bytes());
    let rels = text_of(&parts, "ppt/slides/_rels/slide1.xml.rels");
    parts.insert("ppt/slides/_rels/slide2.xml.rels".into(), rels.into_bytes());
    let presentation = text_of(&parts, "ppt/presentation.xml")
        .replace("</p:sldIdLst>", "<p:sldId id=\"257\" r:id=\"rId9\"/></p:sldIdLst>");
    parts.insert("ppt/presentation.xml".into(), presentation.into_bytes());
    let presentation_rels = text_of(&parts, "ppt/_rels/presentation.xml.rels").replace(
        "</Relationships>",
        "<Relationship Id=\"rId9\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide\" Target=\"slides/slide2.xml\"/></Relationships>",
    );
    parts.insert(
        "ppt/_rels/presentation.xml.rels".into(),
        presentation_rels.into_bytes(),
    );
    let content_types = text_of(&parts, "[Content_Types].xml").replace(
        "</Types>",
        "<Override PartName=\"/ppt/slides/slide2.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.presentationml.slide+xml\"/></Types>",
    );
    parts.insert("[Content_Types].xml".into(), content_types.into_bytes());
    let multi = zip_parts(&parts);

    let mut deck = PptxDeck::open(&multi).expect("open multi-slide");
    assert_eq!(deck.slide_count(), 2);
    let legacy = deck.find_legacy_equations().expect("scan legacy");
    assert_eq!(legacy.len(), 2);
    assert_eq!(legacy[0].slide, 0);
    assert_eq!(legacy[1].slide, 1);
    let results = deck
        .convert_legacy_equations(|legacy| {
            let id = legacy.equation_id.clone().unwrap_or_else(|| "eq_AAAAAAAAAAAA".into());
            Ok(Some(make_equation(&id, "a^2+b^2=c^2", 80.0, 30.0, 6.0)))
        })
        .expect("convert");
    assert_eq!(results.len(), 2);
    let out = deck.save().expect("save");
    let parts = unzip(&out);
    assert_package_is_consistent(&parts);
    for name in ["ppt/slides/slide1.xml", "ppt/slides/slide2.xml"] {
        let slide = text_of(&parts, name);
        assert_eq!(slide.matches("<p:graphicFrame>").count(), 1, "{name}");
        assert!(!slide.contains("oMath"), "{name}");
        assert!(!slide.contains("a14:m"), "{name}");
    }
    let emfs = parts
        .keys()
        .filter(|name| name.starts_with("ppt/media/") && name.ends_with(".emf"))
        .count();
    assert_eq!(emfs, 2);
    let embeddings = parts
        .keys()
        .filter(|name| name.starts_with("ppt/embeddings/"))
        .count();
    assert_eq!(embeddings, 2);
    let geometry = frame_geometry(&text_of(&parts, "ppt/slides/slide1.xml"));
    assert_eq!(geometry.len(), 1);
    assert_eq!(
        geometry[0],
        (
            914_400 + (5_486_400 - 80 * 12_700) / 2,
            1_600_000 + (914_400 - 30 * 12_700) / 2,
            80 * 12_700,
            30 * 12_700
        )
    );
}

#[test]
fn numbered_omml_box_preserves_exact_geometry_and_adds_companion_number() {
    // The Rust exporter writes dedicated equation boxes named
    // `Formularly Equation eq_…` with the rendered size in the xfrm.
    let bytes = fixture("legacy-omml.pptx");
    let mut parts = unzip(&bytes);
    let slide = text_of(&parts, "ppt/slides/slide1.xml").replace(
        "name=\"Equation eq_Y5APP1FRGN3S\"",
        "name=\"Formularly Equation eq_Y5APP1FRGN3S\"",
    );
    // Give the shape a known box and append a number run after the math.
    let slide = slide
        .replace(
            "<a:off x=\"914400\" y=\"1600000\"/><a:ext cx=\"5486400\" cy=\"914400\"/>",
            "<a:off x=\"1000000\" y=\"2000000\"/><a:ext cx=\"3048000\" cy=\"609600\"/>",
        )
        .replace(
            "</a14:m></a:p>",
            "</a14:m><a:r><a:rPr lang=\"en-US\"/><a:t xml:space=\"preserve\">  (7)</a:t></a:r></a:p>",
        );
    parts.insert("ppt/slides/slide1.xml".into(), slide.into_bytes());
    let deck_bytes = zip_parts(&parts);

    let mut deck = PptxDeck::open(&deck_bytes).expect("open deck");
    let legacy = deck.find_legacy_equations().expect("scan legacy");
    assert_eq!(legacy.len(), 1);
    assert!(legacy[0].numbered, "trailing number run is recognised");
    assert_eq!(legacy[0].shape_id, 2);
    let results = deck
        .convert_legacy_equations(|legacy| {
            let id = legacy.equation_id.clone().unwrap();
            Ok(Some(make_equation(&id, "x^2", 240.0, 48.0, 8.0).numbered()))
        })
        .expect("convert");
    assert_eq!(results.len(), 1);
    assert_eq!(results[0].number_text.as_deref(), Some("(1)"));
    assert_eq!(results[0].x_emu, 1_000_000);
    assert_eq!(results[0].y_emu, 2_000_000);
    assert_eq!(results[0].width_emu, 3_048_000);
    assert_eq!(results[0].height_emu, 609_600);
    let out = deck.save().expect("save");
    let parts = unzip(&out);
    assert_package_is_consistent(&parts);
    let slide = text_of(&parts, "ppt/slides/slide1.xml");
    assert!(slide.contains(">(1)<"));
    assert!(!slide.contains("(7)"));
    assert!(!slide.contains("oMath"));
    assert!(!slide.contains("a14:m"));
    assert_eq!(slide.matches("<p:graphicFrame>").count(), 1);
    assert_eq!(slide.matches("Formularly Equation Number eq_Y5APP1FRGN3S").count(), 1);
    let found = PptxDeck::open(&out)
        .expect("reopen")
        .find_equations()
        .expect("find own");
    assert_eq!(found.len(), 1);
    assert_eq!(found[0].x_emu, 1_000_000);
    assert_eq!(found[0].width_emu, 3_048_000);
    assert_eq!(found[0].number_text.as_deref(), Some("(1)"));
}

#[test]
fn mixed_text_and_math_shape_keeps_its_text() {
    let bytes = fixture("legacy-omml.pptx");
    let mut parts = unzip(&bytes);
    let slide = text_of(&parts, "ppt/slides/slide1.xml")
        .replace(
            "<a:p><a:pPr algn=\"ctr\"/><a14:m>",
            "<a:p><a:pPr algn=\"ctr\"/><a:r><a:rPr lang=\"en-US\"/><a:t>Value: </a:t></a:r><a14:m>",
        )
        .replace(
            "</a14:m></a:p>",
            "</a14:m><a:r><a:rPr lang=\"en-US\"/><a:t> holds</a:t></a:r></a:p>",
        );
    parts.insert("ppt/slides/slide1.xml".into(), slide.into_bytes());
    let deck_bytes = zip_parts(&parts);
    let mut deck = PptxDeck::open(&deck_bytes).expect("open deck");
    let results = deck
        .convert_legacy_equations(|legacy| {
            let id = legacy.equation_id.clone().unwrap();
            Ok(Some(make_equation(&id, "x^2", 60.0, 24.0, 5.0)))
        })
        .expect("convert");
    assert_eq!(results.len(), 1);
    let out = deck.save().expect("save");
    let parts = unzip(&out);
    assert_package_is_consistent(&parts);
    let slide = text_of(&parts, "ppt/slides/slide1.xml");
    assert!(slide.contains("Value: "));
    assert!(slide.contains(" holds"));
    assert!(!slide.contains("oMath"));
    assert!(!slide.contains("a14:m"));
    assert_eq!(slide.matches("<p:graphicFrame>").count(), 1);
}

#[test]
fn malformed_content_types_prefix_is_tolerated_and_preserved() {
    // Older exports could place a <Default> before the <Types> root.  Opening
    // and rewriting the package must still work and keep that default entry.
    let bytes = fixture("legacy-omml.pptx");
    let mut parts = unzip(&bytes);
    let content_types = text_of(&parts, "[Content_Types].xml").replacen(
        "<Types ",
        "<Default Extension=\"png\" ContentType=\"image/png\"/><Types ",
        1,
    );
    // Move the declaration end so the stray element really precedes <Types>.
    let content_types = content_types.replacen(
        "?><Default Extension=\"png\" ContentType=\"image/png\"/><Types ",
        "?><Default Extension=\"png\" ContentType=\"image/png\"/>\n<Types ",
        1,
    );
    parts.insert("[Content_Types].xml".into(), content_types.into_bytes());
    let deck_bytes = zip_parts(&parts);
    let mut deck = PptxDeck::open(&deck_bytes).expect("open deck");
    let results = deck
        .convert_legacy_equations(|legacy| {
            let id = legacy.equation_id.clone().unwrap();
            Ok(Some(make_equation(&id, "x^2", 50.0, 20.0, 4.0)))
        })
        .expect("convert");
    assert_eq!(results.len(), 1);
    let out = deck.save().expect("save");
    let parts = unzip(&out);
    assert_package_is_consistent(&parts);
    let types = text_of(&parts, "[Content_Types].xml");
    assert!(types.starts_with("<?xml"));
    assert!(types.contains("Extension=\"png\""));
    assert!(types.contains("Extension=\"emf\""));
}
