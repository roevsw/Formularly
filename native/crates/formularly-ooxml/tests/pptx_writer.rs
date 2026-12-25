use std::collections::{BTreeMap, BTreeSet};
use std::io::Read;

use formularly_ooxml::pptx::{
    build_deck, build_equation_ole, parse_equation_ole, pt_to_emu, Picture, PictureFormat,
    PptxDeck, PptxEquation, SlideContent, CLSID_BYTES, CLSID_TEXT, EMU_PER_INCH, EMU_PER_POINT,
    NS_A, NS_P, NS_R, PROGID,
};

fn emf_picture() -> Picture {
    let mut data = vec![0u8; 88];
    data[0..4].copy_from_slice(&1u32.to_le_bytes());
    data[4..8].copy_from_slice(&88u32.to_le_bytes());
    data[40..44].copy_from_slice(b" EMF");
    data[44..48].copy_from_slice(&0x00010000u32.to_le_bytes());
    Picture::new(PictureFormat::Emf, data)
}

fn wmf_picture() -> Picture {
    let mut data = Vec::new();
    data.extend_from_slice(&[0xD7, 0xCD, 0xC6, 0x9A]);
    data.extend_from_slice(&0u16.to_le_bytes());
    data.extend_from_slice(&[0u8; 100]);
    Picture::new(PictureFormat::Wmf, data)
}

fn png_picture() -> Picture {
    Picture::new(
        PictureFormat::Png,
        b"\x89PNG\r\n\x1a\nfake-png-body".to_vec(),
    )
}

fn payload_json(id: &str, latex: &str, width_pt: f64, height_pt: f64, baseline_pt: f64) -> String {
    let ascent_pt = height_pt - baseline_pt;
    format!(
        "{{\"ast\":{{\"type\":\"row\",\"children\":[]}},\"format\":\"formularly-equation\",\"format_version\":1,\"id\":\"{id}\",\"kind\":\"display\",\"latex\":\"{}\",\"render\":{{\"ascent_pt\":{ascent_pt},\"descent_pt\":{baseline_pt},\"height_pt\":{height_pt},\"width_pt\":{width_pt}}}}}",
        latex.replace('\\', "\\\\").replace('"', "\\\"")
    )
}

fn equation(id: &str, latex: &str, width_pt: f64, height_pt: f64) -> PptxEquation {
    PptxEquation::new(
        id,
        latex,
        payload_json(id, latex, width_pt, height_pt, 12.0),
        emf_picture(),
        width_pt,
        height_pt,
        12.0,
    )
}

fn unzip(bytes: &[u8]) -> BTreeMap<String, Vec<u8>> {
    let mut archive = zip::ZipArchive::new(std::io::Cursor::new(bytes)).expect("zip archive");
    let mut out = BTreeMap::new();
    for i in 0..archive.len() {
        let mut file = archive.by_index(i).expect("entry");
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

fn text_of(parts: &BTreeMap<String, Vec<u8>>, name: &str) -> String {
    String::from_utf8(parts.get(name).unwrap_or_else(|| panic!("missing part {name}")).clone())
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
        .filter(move |n| n.is_element() && n.tag_name().name() == local)
}

fn slide_size(parts: &BTreeMap<String, Vec<u8>>) -> (i64, i64) {
    let xml = text_of(parts, "ppt/presentation.xml");
    let doc = parse(&xml);
    let node = descendants(&doc, "sldSz").next().expect("sldSz");
    (
        node.attribute("cx").unwrap().parse().unwrap(),
        node.attribute("cy").unwrap().parse().unwrap(),
    )
}

fn assert_package_is_consistent(parts: &BTreeMap<String, Vec<u8>>) {
    // Every XML part is well formed.
    for (name, data) in parts {
        if name.ends_with(".xml") || name.ends_with(".rels") {
            let text = String::from_utf8(data.clone()).expect("utf-8 XML part");
            parse(&text);
        }
    }
    // Every relationship target resolves to an existing part.
    for (name, data) in parts {
        if !name.ends_with(".rels") {
            continue;
        }
        let source = if name == "_rels/.rels" {
            String::new()
        } else {
            let dir = name.trim_end_matches(".rels");
            let (parent, base) = dir.rsplit_once('/').expect("rels directory");
            let parent = parent.trim_end_matches("/_rels");
            if parent.is_empty() {
                base.to_string()
            } else {
                format!("{parent}/{base}")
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
                let base = source.rsplit_once('/').map(|(d, _)| d).unwrap_or("");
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
    // Every content-type override names a part that exists.
    let types_xml = text_of(parts, "[Content_Types].xml");
    let doc = parse(&types_xml);
    for node in descendants(&doc, "Override") {
        let part = node.attribute("PartName").expect("PartName").trim_start_matches('/');
        assert!(
            parts.contains_key(part),
            "content type override for missing part {part}"
        );
    }
}

#[test]
fn single_display_equation_is_centred_and_embeds_ole_and_emf() {
    let mut deck = PptxDeck::new().expect("template");
    let eq = equation("eq_AAAAAAAAAAAA", "x^2+1", 96.3, 34.6);
    let placed = deck.add_equation(0, eq.clone()).expect("place equation");
    let (slide_w, _slide_h) = deck.slide_size_emu();
    let (cx, cy) = eq.size_emu();
    assert_eq!(cx, 1_223_010);
    assert_eq!(cy, 439_420);
    assert_eq!(placed.x_emu, (slide_w - cx) / 2);
    assert_eq!(placed.y_emu, 1_600_200);
    assert_eq!(placed.shape_id, 2);
    assert_eq!(placed.number_text, None);
    assert_eq!(placed.ole_part, "ppt/embeddings/oleObject1.bin");
    assert_eq!(placed.media_part, "ppt/media/image1.emf");

    let bytes = deck.save().expect("save");
    let parts = unzip(&bytes);
    assert_package_is_consistent(&parts);

    // Template parts survive unchanged.
    assert!(parts.contains_key("ppt/theme/theme1.xml"));
    assert!(parts.contains_key("ppt/slideMasters/slideMaster1.xml"));
    assert!(parts.contains_key("docProps/thumbnail.jpeg"));

    // Content types: OLE object override, EMF default, existing bin default untouched.
    let types_xml = text_of(&parts, "[Content_Types].xml");
    let types = parse(&types_xml);
    let defaults: BTreeMap<String, String> = descendants(&types, "Default")
        .map(|n| {
            (
                n.attribute("Extension").unwrap().to_ascii_lowercase(),
                n.attribute("ContentType").unwrap().to_string(),
            )
        })
        .collect();
    let overrides: BTreeMap<String, String> = descendants(&types, "Override")
        .map(|n| {
            (
                n.attribute("PartName").unwrap().to_string(),
                n.attribute("ContentType").unwrap().to_string(),
            )
        })
        .collect();
    assert_eq!(
        defaults.get("emf").map(String::as_str),
        Some("image/x-emf")
    );
    assert_eq!(
        defaults.get("bin").map(String::as_str),
        Some("application/vnd.openxmlformats-officedocument.presentationml.printerSettings")
    );
    assert_eq!(
        overrides
            .get("/ppt/embeddings/oleObject1.bin")
            .map(String::as_str),
        Some("application/vnd.openxmlformats-officedocument.oleObject")
    );
    assert_eq!(
        overrides.get("/ppt/slides/slide1.xml").map(String::as_str),
        Some("application/vnd.openxmlformats-officedocument.presentationml.slide+xml")
    );

    // Slide relationships: layout, OLE object, picture, tags.
    let rels_xml = text_of(&parts, "ppt/slides/_rels/slide1.xml.rels");
    let rels_doc = parse(&rels_xml);
    let rels: BTreeMap<String, (String, String)> = descendants(&rels_doc, "Relationship")
        .map(|n| {
            (
                n.attribute("Id").unwrap().to_string(),
                (
                    n.attribute("Type").unwrap().to_string(),
                    n.attribute("Target").unwrap().to_string(),
                ),
            )
        })
        .collect();
    assert_eq!(
        rels.get("rId1"),
        Some(&(
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout"
                .to_string(),
            "../slideLayouts/slideLayout7.xml".to_string()
        ))
    );
    assert_eq!(
        rels.get("rId2"),
        Some(&(
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject"
                .to_string(),
            "../embeddings/oleObject1.bin".to_string()
        ))
    );
    assert_eq!(
        rels.get("rId3"),
        Some(&(
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image".to_string(),
            "../media/image1.emf".to_string()
        ))
    );

    assert_eq!(
        rels.get("rId4").map(|(ty, target)| (ty.as_str(), target.as_str())),
        Some((
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/tags",
            "../tags/tag1.xml"
        ))
    );
    assert_eq!(
        overrides.get("/ppt/tags/tag1.xml").map(String::as_str),
        Some("application/vnd.openxmlformats-officedocument.presentationml.tags+xml")
    );
    let tags_xml = text_of(&parts, "ppt/tags/tag1.xml");
    let tags_doc = parse(&tags_xml);
    let tags_root = tags_doc.root_element();
    assert_eq!(tags_root.tag_name().name(), "tagLst");
    let tags: BTreeMap<String, String> = descendants(&tags_doc, "tag")
        .map(|n| {
            (
                n.attribute("name").unwrap_or("").to_string(),
                n.attribute("val").unwrap_or("").to_string(),
            )
        })
        .collect();
    assert_eq!(tags.get("FEQ_ID").map(String::as_str), Some("eq_AAAAAAAAAAAA"));
    assert_eq!(tags.get("FEQ_REV").map(String::as_str), Some("1"));
    assert_eq!(tags.get("FEQ_KIND").map(String::as_str), Some("display"));

    // Slide XML: graphicFrame with AlternateContent/oleObj/pic fallback.
    let slide_xml = text_of(&parts, "ppt/slides/slide1.xml");
    let slide = parse(&slide_xml);
    assert!(descendants(&slide, "oMath").next().is_none());
    assert!(descendants(&slide, "oMathPara").next().is_none());
    assert!(descendants(&slide, "m").next().is_none());
    assert!(descendants(&slide, "sdt").next().is_none());
    let frames: Vec<_> = descendants(&slide, "graphicFrame").collect();
    assert_eq!(frames.len(), 1);
    let frame = frames[0];
    let tags_ref = descendants_in(frame, "tags").next().expect("p:tags reference");
    assert_eq!(tags_ref.attribute((NS_R, "id")), Some("rId4"));
    let cnv = descendants_in(frame, "cNvPr").next().expect("cNvPr");
    assert_eq!(cnv.attribute("id"), Some("2"));
    assert_eq!(cnv.attribute("name"), Some("Formularly Equation eq_AAAAAAAAAAAA"));
    assert_eq!(cnv.attribute("descr"), Some("x^2+1"));
    let xfrm = descendants_in(frame, "xfrm").next().expect("xfrm");
    let off = descendants_in(xfrm, "off").next().unwrap();
    let ext = descendants_in(xfrm, "ext").next().unwrap();
    assert_eq!(off.attribute("x").unwrap().parse::<i64>().unwrap(), placed.x_emu);
    assert_eq!(off.attribute("y").unwrap().parse::<i64>().unwrap(), placed.y_emu);
    assert_eq!(ext.attribute("cx").unwrap().parse::<i64>().unwrap(), cx);
    assert_eq!(ext.attribute("cy").unwrap().parse::<i64>().unwrap(), cy);

    let gdata = descendants_in(frame, "graphicData").next().expect("graphicData");
    assert_eq!(
        gdata.attribute("uri"),
        Some("http://schemas.openxmlformats.org/presentationml/2006/ole")
    );
    let ac = descendants_in(gdata, "AlternateContent").next().expect("AlternateContent");
    let choice = ac
        .children()
        .find(|n| n.is_element() && n.tag_name().name() == "Choice")
        .expect("Choice");
    assert_eq!(choice.attribute("Requires"), Some("v"));
    let choice_ole = descendants_in(choice, "oleObj").next().expect("choice oleObj");
    assert_eq!(choice_ole.attribute("progId"), Some(PROGID));
    assert_eq!(choice_ole.attribute("name"), Some("Formularly Equation"));
    assert_eq!(choice_ole.attribute((NS_R, "id")), Some("rId2"));
    assert_eq!(choice_ole.attribute("imgW").unwrap().parse::<i64>().unwrap(), cx);
    assert_eq!(choice_ole.attribute("imgH").unwrap().parse::<i64>().unwrap(), cy);
    assert_eq!(
        choice_ole
            .children()
            .filter(|n| n.is_element() && n.tag_name().name() == "embed")
            .count(),
        1
    );
    assert!(descendants_in(choice_ole, "pic").next().is_none());

    let fallback = ac
        .children()
        .find(|n| n.is_element() && n.tag_name().name() == "Fallback")
        .expect("Fallback");
    let fb_ole = descendants_in(fallback, "oleObj").next().expect("fallback oleObj");
    assert_eq!(fb_ole.attribute("progId"), Some(PROGID));
    assert_eq!(fb_ole.attribute((NS_R, "id")), Some("rId2"));
    assert_eq!(
        fb_ole
            .children()
            .filter(|n| n.is_element() && n.tag_name().name() == "embed")
            .count(),
        1
    );
    let pic = descendants_in(fb_ole, "pic").next().expect("pic fallback");
    let blip = descendants_in(pic, "blip").next().expect("blip");
    assert_eq!(blip.attribute((NS_R, "embed")), Some("rId3"));
    let pic_xfrm = descendants_in(pic, "xfrm").next().expect("pic xfrm");
    let pic_off = descendants_in(pic_xfrm, "off").next().expect("pic off");
    let pic_ext = descendants_in(pic_xfrm, "ext").next().expect("pic ext");
    assert_eq!(pic_off.attribute("x").unwrap().parse::<i64>().unwrap(), placed.x_emu);
    assert_eq!(pic_off.attribute("y").unwrap().parse::<i64>().unwrap(), placed.y_emu);
    assert_eq!(pic_ext.attribute("cx").unwrap().parse::<i64>().unwrap(), cx);
    assert_eq!(pic_ext.attribute("cy").unwrap().parse::<i64>().unwrap(), cy);

    // Embedded compound file round trips.
    let ole = parts.get("ppt/embeddings/oleObject1.bin").expect("embedding part");
    assert_eq!(&ole[..8], &[0xD0, 0xCF, 0x11, 0xE0, 0xA1, 0xB1, 0x1A, 0xE1]);
    let object = parse_equation_ole(ole).expect("parse ole");
    assert_eq!(object.payload_json, eq.payload_json);
    assert_eq!(object.preview.as_deref(), Some(eq.picture.data.as_slice()));
    assert_eq!(object.compobj.progid, PROGID);
    assert_eq!(object.compobj.clsid_text, CLSID_TEXT);
    assert_eq!(object.root_clsid, CLSID_BYTES);
    assert_eq!(object.streams.len(), 5);
    assert_eq!(object.streams.get("\u{1}Ole").unwrap().len(), 20);
    assert_eq!(
        object.streams.get("\u{3}ObjInfo").unwrap().as_slice(),
        &[0x00, 0x00, 0x03, 0x00, 0x04, 0x00]
    );
    assert_eq!(parts.get("ppt/media/image1.emf").unwrap(), &eq.picture.data);

    // Document properties reflect the generated deck.
    let app_xml = text_of(&parts, "docProps/app.xml");
    assert!(app_xml.contains("<Slides>1</Slides>"));
    assert!(app_xml.contains(&format!(
        "<Application>Formularly {}</Application>",
        formularly_core::PRODUCT_VERSION
    )));
}


#[test]
fn shape_tags_carry_revision_hash_and_follow_in_place_updates() {
    let mut deck = PptxDeck::new().expect("template");
    let payload_v1 = r#"{"ast":{"type":"math","children":[]},"format":"formularly-equation","format_version":1,"hashes":{"payload":"hashone"},"id":"eq_TAGTEST00001","kind":"inline","latex":"a+b","render":{"height_pt":20.0,"width_pt":40.0},"rev":1}"#;
    let eq = PptxEquation::new(
        "eq_TAGTEST00001",
        "a+b",
        payload_v1,
        png_picture(),
        40.0,
        20.0,
        5.0,
    );
    deck.add_equation(0, eq).expect("place equation");
    let bytes = deck.save().expect("save");
    let parts = unzip(&bytes);
    assert_package_is_consistent(&parts);
    let tags = text_of(&parts, "ppt/tags/tag1.xml");
    assert!(tags.contains(r#"<p:tag name="FEQ_ID" val="eq_TAGTEST00001"/>"#));
    assert!(tags.contains(r#"<p:tag name="FEQ_REV" val="1"/>"#));
    assert!(tags.contains(r#"<p:tag name="FEQ_HASH" val="hashone"/>"#));
    assert!(tags.contains(r#"<p:tag name="FEQ_KIND" val="inline"/>"#));
    let slide = text_of(&parts, "ppt/slides/slide1.xml");
    assert!(slide.contains("<p:tags r:id=\"rId4\"/>"));

    let mut reopened = PptxDeck::open(&bytes).expect("open deck");
    let payload_v2 = r#"{"ast":{"type":"math","children":[]},"format":"formularly-equation","format_version":1,"hashes":{"payload":"hashtwo"},"id":"eq_TAGTEST00001","kind":"display","latex":"a-b","render":{"height_pt":22.0,"width_pt":44.0},"rev":2}"#;
    let updated = PptxEquation::new(
        "eq_TAGTEST00001",
        "a-b",
        payload_v2,
        png_picture(),
        44.0,
        22.0,
        6.0,
    );
    reopened
        .update_equation("eq_TAGTEST00001", updated)
        .expect("update equation");
    let bytes_v2 = reopened.save().expect("save updated");
    let parts_v2 = unzip(&bytes_v2);
    assert_package_is_consistent(&parts_v2);
    let tags_v2 = text_of(&parts_v2, "ppt/tags/tag1.xml");
    assert!(tags_v2.contains(r#"<p:tag name="FEQ_REV" val="2"/>"#));
    assert!(tags_v2.contains(r#"<p:tag name="FEQ_HASH" val="hashtwo"/>"#));
    assert!(tags_v2.contains(r#"<p:tag name="FEQ_KIND" val="display"/>"#));
    let slide_v2 = text_of(&parts_v2, "ppt/slides/slide1.xml");
    assert!(slide_v2.contains("<p:tags r:id=\"rId4\"/>"));
}

fn descendants_in<'a, 'input>(
    node: roxmltree::Node<'a, 'input>,
    local: &'a str,
) -> impl Iterator<Item = roxmltree::Node<'a, 'input>> + 'a {
    node.descendants()
        .filter(move |n| n.is_element() && n.tag_name().name() == local)
}

fn shapes_with_prefix<'a, 'input>(
    doc: &'a roxmltree::Document<'input>,
    prefix: &'a str,
) -> Vec<roxmltree::Node<'a, 'input>> {
    doc.descendants()
        .filter(|n| {
            n.is_element()
                && n.tag_name().name() == "cNvPr"
                && n.attribute("name")
                    .map(|name| name.starts_with(prefix))
                    .unwrap_or(false)
        })
        .filter_map(|n| n.parent().and_then(|p| p.parent()))
        .collect()
}

fn shape_text(shape: roxmltree::Node<'_, '_>) -> String {
    shape
        .descendants()
        .filter(|n| n.is_element() && n.tag_name().name() == "t")
        .filter_map(|n| n.text())
        .collect()
}

#[test]
fn numbered_equations_get_parenthesised_numbers() {
    let mut deck = PptxDeck::new().expect("template");
    assert_eq!(deck.numbering_template(), "({n})");
    let first = deck
        .add_equation(0, equation("eq_AAAAAAAAAAAA", "a+b", 100.0, 30.0).numbered())
        .unwrap();
    let second = deck
        .add_equation(0, equation("eq_BBBBBBBBBBBB", "c+d", 80.0, 30.0).numbered())
        .unwrap();
    let plain = deck
        .add_equation(0, equation("eq_CCCCCCCCCCCC", "e+f", 60.0, 30.0))
        .unwrap();
    let slide_two = deck.add_slide().unwrap();
    let third = deck
        .add_equation(slide_two, equation("eq_DDDDDDDDDDDD", "g+h", 70.0, 40.0).numbered())
        .unwrap();

    assert_eq!(first.number_text.as_deref(), Some("(1)"));
    assert_eq!(second.number_text.as_deref(), Some("(2)"));
    assert_eq!(plain.number_text, None);
    assert_eq!(third.number_text.as_deref(), Some("(3)"));

    let bytes = deck.save().expect("save");
    let parts = unzip(&bytes);
    assert_package_is_consistent(&parts);
    let (slide_w, _) = slide_size(&parts);

    for (part, expected) in [
        ("ppt/slides/slide1.xml", vec!["(1)", "(2)"]),
        ("ppt/slides/slide2.xml", vec!["(3)"]),
    ] {
        let xml = text_of(&parts, part);
        let doc = parse(&xml);
        // No placeholder shapes and no native maths anywhere.
        assert!(descendants(&doc, "ph").next().is_none());
        assert!(descendants(&doc, "oMath").next().is_none());
        assert!(descendants(&doc, "oMathPara").next().is_none());
        let companions = shapes_with_prefix(&doc, "Formularly Equation Number ");
        let texts: Vec<String> = companions.iter().map(|s| shape_text(*s)).collect();
        assert_eq!(texts, expected);
        for companion in &companions {
            let text = shape_text(*companion);
            assert_ne!(text, "26");
            assert!(text.starts_with('(') && text.ends_with(')'));
            let cnv = descendants_in(*companion, "cNvPr").next().unwrap();
            let id: u32 = cnv.attribute("id").unwrap().parse().unwrap();
            assert!(id >= 2);
            let txbox = descendants_in(*companion, "cNvSpPr").next().unwrap();
            assert_eq!(txbox.attribute("txBox"), Some("1"));
            let xfrm = descendants_in(*companion, "xfrm").next().unwrap();
            let off = descendants_in(xfrm, "off").next().unwrap();
            let ext = descendants_in(xfrm, "ext").next().unwrap();
            let x: i64 = off.attribute("x").unwrap().parse().unwrap();
            let cx: i64 = ext.attribute("cx").unwrap().parse().unwrap();
            assert_eq!(x + cx, slide_w - 457_200, "number sits at the right margin");
            let ppr = descendants_in(*companion, "pPr").next().unwrap();
            assert_eq!(ppr.attribute("algn"), Some("r"));
            let rpr = descendants_in(*companion, "rPr").next().unwrap();
            assert_eq!(rpr.attribute("sz"), Some("1800"));
            // The companion is not a slide-number placeholder.
            assert!(descendants_in(*companion, "ph").next().is_none());
        }
        // Every equation frame is centred horizontally on the slide.
        for frame in descendants(&doc, "graphicFrame") {
            let xfrm = descendants_in(frame, "xfrm").next().unwrap();
            let off = descendants_in(xfrm, "off").next().unwrap();
            let ext = descendants_in(xfrm, "ext").next().unwrap();
            let x: i64 = off.attribute("x").unwrap().parse().unwrap();
            let cx: i64 = ext.attribute("cx").unwrap().parse().unwrap();
            assert_eq!(x, (slide_w - cx) / 2);
        }
    }
}

#[test]
fn explicit_position_keeps_coordinates_and_wmf_type() {
    let mut deck = PptxDeck::new().unwrap();
    let eq = PptxEquation::new(
        "eq_WMWMWMWMWMWM",
        "\\frac{1}{2}",
        payload_json("eq_WMWMWMWMWMWM", "\\frac{1}{2}", 40.0, 50.0, 10.0),
        wmf_picture(),
        40.0,
        50.0,
        10.0,
    )
    .at_pt(9.72, 51.521);
    let placed = deck.add_equation(0, eq).unwrap();
    assert_eq!(placed.x_emu, pt_to_emu(9.72));
    assert_eq!(placed.y_emu, pt_to_emu(51.521));
    assert_eq!(placed.media_part, "ppt/media/image1.wmf");
    let bytes = deck.save().unwrap();
    let parts = unzip(&bytes);
    assert_package_is_consistent(&parts);
    let types_xml = text_of(&parts, "[Content_Types].xml");
    assert!(types_xml.contains("<Default Extension=\"wmf\" ContentType=\"image/x-wmf\"/>"));
    let slide = text_of(&parts, "ppt/slides/slide1.xml");
    let doc = parse(&slide);
    let xfrm = descendants(&doc, "xfrm").next().unwrap();
    let off = descendants_in(xfrm, "off").next().unwrap();
    assert_eq!(off.attribute("x").unwrap().parse::<i64>().unwrap(), pt_to_emu(9.72));
    assert_eq!(off.attribute("y").unwrap().parse::<i64>().unwrap(), pt_to_emu(51.521));
    let rels_xml = text_of(&parts, "ppt/slides/_rels/slide1.xml.rels");
    assert!(rels_xml.contains("Target=\"../media/image1.wmf\""));

    // A PNG picture uses the image/png default content type.
    let mut deck = PptxDeck::new().unwrap();
    let eq = PptxEquation::new(
        "eq_PNGPNGPNGPNG",
        "y",
        payload_json("eq_PNGPNGPNGPNG", "y", 20.0, 20.0, 5.0),
        png_picture(),
        20.0,
        20.0,
        5.0,
    );
    let placed = deck.add_equation(0, eq).unwrap();
    assert_eq!(placed.media_part, "ppt/media/image1.png");
    let parts = unzip(&deck.save().unwrap());
    assert_package_is_consistent(&parts);
    let types_xml = text_of(&parts, "[Content_Types].xml");
    assert!(types_xml.contains("<Default Extension=\"png\" ContentType=\"image/png\"/>"));
}

#[test]
fn multiple_slides_allocate_unique_parts_and_ids() {
    let mut deck = PptxDeck::new().unwrap();
    let slide2 = deck.add_slide().unwrap();
    assert_eq!(slide2, 1);
    assert_eq!(deck.slide_count(), 2);
    assert_eq!(deck.slide_part(0), Some("ppt/slides/slide1.xml"));
    assert_eq!(deck.slide_part(1), Some("ppt/slides/slide2.xml"));

    let a = deck
        .add_equation(0, equation("eq_AAAAAAAAAAAA", "a", 60.0, 25.0).numbered())
        .unwrap();
    let b = deck
        .add_equation(1, equation("eq_BBBBBBBBBBBB", "b", 70.0, 25.0).numbered())
        .unwrap();
    let c = deck
        .add_equation(1, equation("eq_CCCCCCCCCCCC", "c", 80.0, 25.0))
        .unwrap();
    assert_eq!(a.ole_part, "ppt/embeddings/oleObject1.bin");
    assert_eq!(b.ole_part, "ppt/embeddings/oleObject2.bin");
    assert_eq!(c.ole_part, "ppt/embeddings/oleObject3.bin");
    assert_eq!(a.media_part, "ppt/media/image1.emf");
    assert_eq!(b.media_part, "ppt/media/image2.emf");
    assert_eq!(c.media_part, "ppt/media/image3.emf");

    let bytes = deck.save().unwrap();
    let parts = unzip(&bytes);
    assert_package_is_consistent(&parts);
    // Presentation slide list has two entries with unique ids and relationship ids.
    let pres_xml = text_of(&parts, "ppt/presentation.xml");

    let pres = parse(&pres_xml);
    let sld_ids: Vec<_> = descendants(&pres, "sldId").collect();
    assert_eq!(sld_ids.len(), 2);
    let ids: BTreeSet<u32> = sld_ids
        .iter()
        .map(|n| n.attribute("id").unwrap().parse().unwrap())
        .collect();
    assert_eq!(ids, BTreeSet::from([256, 257]));
    let rids: BTreeSet<&str> = sld_ids
        .iter()
        .map(|n| n.attribute((NS_R, "id")).unwrap())
        .collect();
    assert_eq!(rids.len(), 2);
    let pres_rels_xml = text_of(&parts, "ppt/_rels/presentation.xml.rels");

    let pres_rels = parse(&pres_rels_xml);
    let targets: BTreeSet<String> = descendants(&pres_rels, "Relationship")
        .filter(|n| {
            n.attribute("Type")
                .unwrap()
                .ends_with("/slide")
        })
        .map(|n| n.attribute("Target").unwrap().to_string())
        .collect();
    assert_eq!(
        targets,
        BTreeSet::from(["slides/slide1.xml".to_string(), "slides/slide2.xml".to_string()])
    );
    // New slide has its own layout relationship and content type override.
    let slide2_rels = text_of(&parts, "ppt/slides/_rels/slide2.xml.rels");
    assert!(slide2_rels.contains("slideLayout"));
    let types_xml = text_of(&parts, "[Content_Types].xml");
    assert!(types_xml.contains("PartName=\"/ppt/slides/slide2.xml\""));
    assert!(types_xml.contains("PartName=\"/ppt/embeddings/oleObject3.bin\""));
    // Each slide references only its own media and embeddings.
    let slide1_xml = text_of(&parts, "ppt/slides/slide1.xml");
    assert!(slide1_xml.contains("rId2") && slide1_xml.contains("rId3"));
    assert!(!slide1_xml.contains("oleObject2"));
    // Second slide starts from the top flow position.
    let slide2_doc_xml = text_of(&parts, "ppt/slides/slide2.xml");

    let slide2_doc = parse(&slide2_doc_xml);
    assert_eq!(descendants(&slide2_doc, "graphicFrame").count(), 2);
    let app_xml = text_of(&parts, "docProps/app.xml");
    assert!(app_xml.contains("<Slides>2</Slides>"));
}

#[test]
fn output_is_deterministic() {
    let build = || {
        let mut deck = PptxDeck::new().unwrap();
        deck.add_title(0, "Quadratic formula").unwrap();
        deck.add_equation(0, equation("eq_AAAAAAAAAAAA", "x=\\frac{-b\\pm\\sqrt{D}}{2a}", 120.0, 40.0).numbered())
            .unwrap();
        deck.add_equation(0, equation("eq_BBBBBBBBBBBB", "a+b=c", 80.0, 30.0))
            .unwrap();
        deck.add_slide().unwrap();
        deck.add_equation(1, equation("eq_CCCCCCCCCCCC", "E=mc^2", 90.0, 30.0).numbered())
            .unwrap();
        deck
    };
    let deck_a = build();
    let deck_b = build();
    let first = deck_a.save().unwrap();
    let second = deck_a.save().unwrap();
    let third = deck_b.save().unwrap();
    assert_eq!(first, second);
    assert_eq!(first, third);
    assert!(!first.is_empty());
    // Timestamps in the archive are fixed so repeated runs agree.
    let parts = unzip(&first);
    assert!(parts.contains_key("ppt/slides/slide2.xml"));
}

#[test]
fn opening_an_existing_deck_preserves_content_and_appends() {
    let mut deck = PptxDeck::new().unwrap();
    deck.add_title(0, "Existing slide").unwrap();
    let first = deck
        .add_equation(0, equation("eq_AAAAAAAAAAAA", "x", 50.0, 25.0).numbered())
        .unwrap();
    let bytes = deck.save().unwrap();

    let mut reopened = PptxDeck::open(&bytes).unwrap();
    assert_eq!(reopened.slide_count(), 1);
    assert_eq!(reopened.slide_part(0), Some("ppt/slides/slide1.xml"));
    let second = reopened
        .add_equation(0, equation("eq_BBBBBBBBBBBB", "y", 60.0, 30.0).numbered())
        .unwrap();
    assert_eq!(second.shape_id, first.shape_id + 2);
    assert_eq!(second.number_text.as_deref(), Some("(2)"));
    assert_eq!(second.ole_part, "ppt/embeddings/oleObject2.bin");
    assert_eq!(second.media_part, "ppt/media/image2.emf");
    let new_slide = reopened.add_slide().unwrap();
    assert_eq!(new_slide, 1);
    reopened
        .add_equation(new_slide, equation("eq_CCCCCCCCCCCC", "z", 40.0, 20.0).numbered())
        .unwrap();

    let saved = reopened.save().unwrap();
    let parts = unzip(&saved);
    assert_package_is_consistent(&parts);
    let slide1_xml = text_of(&parts, "ppt/slides/slide1.xml");

    let slide1 = parse(&slide1_xml);
    assert_eq!(descendants(&slide1, "graphicFrame").count(), 2);
    let title_shape = shapes_with_prefix(&slide1, "Title");
    assert_eq!(title_shape.len(), 1);
    assert_eq!(shape_text(title_shape[0]), "Existing slide");
    let companions = shapes_with_prefix(&slide1, "Formularly Equation Number ");
    let texts: Vec<String> = companions.iter().map(|s| shape_text(*s)).collect();
    assert_eq!(texts, vec!["(1)", "(2)"]);
    let pres_xml = text_of(&parts, "ppt/presentation.xml");

    let pres = parse(&pres_xml);
    assert_eq!(descendants(&pres, "sldId").count(), 2);
    assert_eq!(text_of(&parts, "docProps/app.xml").contains("<Slides>2</Slides>"), true);
}

#[test]
fn build_deck_combines_titles_text_and_equations() {
    let slides = vec![
        SlideContent {
            title: Some("Energy & mass < 1".to_string()),
            text: Some("Einstein's relation:\nE = mc^2".to_string()),
            equations: vec![
                equation("eq_AAAAAAAAAAAA", "E=mc^2", 80.0, 30.0).numbered(),
                PptxEquation::new(
                    "eq_BBBBBBBBBBBB",
                    "a+b",
                    payload_json("eq_BBBBBBBBBBBB", "a+b", 50.0, 20.0, 6.0),
                    emf_picture(),
                    50.0,
                    20.0,
                    6.0,
                )
                .at(457_200, 4_000_000),
            ],
        },
        SlideContent {
            title: Some("Second slide".to_string()),
            text: None,
            equations: vec![equation("eq_CCCCCCCCCCCC", "\\int_0^1 x\\,dx", 100.0, 40.0).numbered()],
        },
    ];
    let bytes = build_deck(&slides).unwrap();
    let parts = unzip(&bytes);
    assert_package_is_consistent(&parts);
    let slide1_xml = text_of(&parts, "ppt/slides/slide1.xml");

    let slide1 = parse(&slide1_xml);
    let title = shapes_with_prefix(&slide1, "Title");
    assert_eq!(title.len(), 1);
    assert_eq!(shape_text(title[0]), "Energy & mass < 1");
    let text_shapes = shapes_with_prefix(&slide1, "Text");
    assert_eq!(text_shapes.len(), 1);
    assert_eq!(shape_text(text_shapes[0]), "Einstein's relation:E = mc^2");
    assert_eq!(descendants(&slide1, "graphicFrame").count(), 2);
    // Explicitly placed equation keeps its coordinates.
    let frames: Vec<_> = descendants(&slide1, "graphicFrame").collect();
    let second_xfrm = descendants_in(frames[1], "xfrm").next().unwrap();
    let second_off = descendants_in(second_xfrm, "off").next().unwrap();
    assert_eq!(second_off.attribute("x").unwrap(), "457200");
    assert_eq!(second_off.attribute("y").unwrap(), "4000000");
    let slide2_xml = text_of(&parts, "ppt/slides/slide2.xml");

    let slide2 = parse(&slide2_xml);
    let companions = shapes_with_prefix(&slide2, "Formularly Equation Number ");
    assert_eq!(companions.len(), 1);
    assert_eq!(shape_text(companions[0]), "(2)");
}

#[test]
fn custom_preview_and_prebuilt_ole_are_stored() {
    let mut deck = PptxDeck::new().unwrap();
    let mut eq = equation("eq_AAAAAAAAAAAA", "x", 50.0, 20.0);
    eq.preview = Some(b"PNG-PREVIEW".to_vec());
    let placed = deck.add_equation(0, eq).unwrap();
    let bytes = deck.save().unwrap();
    let parts = unzip(&bytes);
    let ole = parts.get(&placed.ole_part).unwrap();
    let object = parse_equation_ole(ole).unwrap();
    assert_eq!(object.preview.as_deref(), Some(&b"PNG-PREVIEW"[..]));

    // Supplying the compound file directly stores those exact bytes.
    let payload = payload_json("eq_BBBBBBBBBBBB", "y", 30.0, 15.0, 4.0);
    let prebuilt = build_equation_ole(&payload, Some(b"PREVIEW")).unwrap();
    let mut deck = PptxDeck::new().unwrap();
    let eq = PptxEquation::new(
        "eq_BBBBBBBBBBBB",
        "y",
        payload,
        emf_picture(),
        30.0,
        15.0,
        4.0,
    )
    .with_ole(prebuilt.clone());
    let placed = deck.add_equation(0, eq).unwrap();
    let parts = unzip(&deck.save().unwrap());
    assert_eq!(parts.get(&placed.ole_part).unwrap(), &prebuilt);
}

#[test]
fn invalid_inputs_are_rejected() {
    let mut deck = PptxDeck::new().unwrap();
    let mut bad = equation("eq_AAAAAAAAAAAA", "x", 10.0, 10.0);
    bad.width_pt = 0.0;
    assert!(deck.add_equation(0, bad).is_err());
    let mut bad = equation("eq_AAAAAAAAAAAA", "x", 10.0, 10.0);
    bad.height_pt = f64::NAN;
    assert!(deck.add_equation(0, bad).is_err());
    let mut bad = equation("", "x", 10.0, 10.0);
    bad.id = "  ".to_string();
    assert!(deck.add_equation(0, bad).is_err());
    let mut bad = equation("eq_AAAAAAAAAAAA", "x", 10.0, 10.0);
    bad.payload_json = "   ".to_string();
    assert!(deck.add_equation(0, bad).is_err());
    assert!(deck.add_equation(5, equation("eq_AAAAAAAAAAAA", "x", 10.0, 10.0)).is_err());
    let mut bad = equation("eq_AAAAAAAAAAAA", "x", 10.0, 10.0).with_ole(vec![0u8; 32]);
    bad.ole = Some(vec![0u8; 32]);
    assert!(deck.add_equation(0, bad).is_err());
    assert!(deck.set_numbering_template("(1)").is_err());
    assert!(deck.set_numbering_template("[{n}]").is_ok());
    assert_eq!(deck.numbering_template(), "[{n}]");
}

#[test]
fn constants_match_package_conventions() {
    assert_eq!(EMU_PER_POINT, 12_700);
    assert_eq!(EMU_PER_INCH, 914_400);
    assert_eq!(pt_to_emu(1.0), 12_700);
    assert_eq!(NS_A, "http://schemas.openxmlformats.org/drawingml/2006/main");
    assert_eq!(NS_P, "http://schemas.openxmlformats.org/presentationml/2006/main");
    assert_eq!(NS_R, "http://schemas.openxmlformats.org/officeDocument/2006/relationships");
}

#[test]
fn find_equations_lists_placed_objects() {
    let mut deck = PptxDeck::new().unwrap();
    let a = deck
        .add_equation(0, equation("eq_AAAAAAAAAAAA", "a", 100.0, 30.0).numbered())
        .unwrap();
    deck.add_equation(0, equation("eq_BBBBBBBBBBBB", "b", 60.0, 20.0))
        .unwrap();
    let found = deck.find_equations().unwrap();
    assert_eq!(found.len(), 2);
    assert_eq!(found[0].id, "eq_AAAAAAAAAAAA");
    assert_eq!(found[0].slide, 0);
    assert_eq!(found[0].shape_id, a.shape_id);
    assert_eq!(found[0].x_emu, a.x_emu);
    assert_eq!(found[0].number_text.as_deref(), Some("(1)"));
    assert_eq!(found[0].ole_part, "ppt/embeddings/oleObject1.bin");
    assert_eq!(found[0].media_part, "ppt/media/image1.emf");
    assert_eq!(found[1].id, "eq_BBBBBBBBBBBB");
    assert_eq!(found[1].number_text, None);
    assert_eq!(found[1].ole_part, "ppt/embeddings/oleObject2.bin");
}

#[test]
fn updating_an_equation_keeps_position_and_number() {
    let mut deck = PptxDeck::new().unwrap();
    let (slide_w, _) = deck.slide_size_emu();
    let first = deck
        .add_equation(0, equation("eq_AAAAAAAAAAAA", "a", 100.0, 30.0).numbered())
        .unwrap();
    let second = deck
        .add_equation(
            0,
            equation("eq_BBBBBBBBBBBB", "b", 60.0, 20.0).at(500_000, 3_000_000),
        )
        .unwrap();
    let bytes = deck.save().unwrap();

    let mut reopened = PptxDeck::open(&bytes).unwrap();
    // Centred display equation becomes wider: it stays centred.
    let replacement = PptxEquation::new(
        "eq_AAAAAAAAAAAA",
        "a+b",
        payload_json("eq_AAAAAAAAAAAA", "a+b", 200.0, 40.0, 10.0),
        emf_picture(),
        200.0,
        40.0,
        10.0,
    )
    .numbered();
    let updated = reopened
        .update_equation("eq_AAAAAAAAAAAA", replacement)
        .unwrap();
    assert_eq!(updated.shape_id, first.shape_id);
    assert_eq!(updated.width_emu, pt_to_emu(200.0));
    assert_eq!(updated.height_emu, pt_to_emu(40.0));
    assert_eq!(updated.x_emu, (slide_w - pt_to_emu(200.0)) / 2);
    assert_eq!(updated.y_emu, first.y_emu);
    assert_eq!(updated.number_text.as_deref(), Some("(1)"));
    assert_eq!(updated.ole_part, first.ole_part);
    assert_eq!(updated.media_part, first.media_part);

    // Explicitly positioned equation keeps its place; switching to a PNG
    // picture retargets the slide relationship and removes the old metafile.
    let mut png_eq = PptxEquation::new(
        "eq_BBBBBBBBBBBB",
        "b^2",
        payload_json("eq_BBBBBBBBBBBB", "b^2", 80.0, 35.0, 9.0),
        png_picture(),
        80.0,
        35.0,
        9.0,
    )
    .numbered();
    png_eq.x_emu = None;
    png_eq.y_emu = None;
    let updated2 = reopened.update_equation("eq_BBBBBBBBBBBB", png_eq).unwrap();
    assert_eq!(updated2.shape_id, second.shape_id);
    assert_eq!(updated2.x_emu, 500_000);
    assert_eq!(updated2.y_emu, 3_000_000);
    assert_eq!(updated2.number_text.as_deref(), Some("(2)"));
    assert_eq!(updated2.media_part, "ppt/media/image1.png");
    assert_eq!(updated2.ole_part, "ppt/embeddings/oleObject2.bin");

    // Turning numbering off removes the companion text box.
    let unnumbered = PptxEquation::new(
        "eq_AAAAAAAAAAAA",
        "a+b",
        payload_json("eq_AAAAAAAAAAAA", "a+b", 200.0, 40.0, 10.0),
        emf_picture(),
        200.0,
        40.0,
        10.0,
    );
    let updated3 = reopened
        .update_equation("eq_AAAAAAAAAAAA", unnumbered)
        .unwrap();
    assert_eq!(updated3.number_text, None);

    let saved = reopened.save().unwrap();
    let parts = unzip(&saved);
    assert_package_is_consistent(&parts);
    assert!(!parts.contains_key("ppt/media/image2.emf"));
    assert!(parts.contains_key("ppt/media/image1.png"));
    let slide1_xml = text_of(&parts, "ppt/slides/slide1.xml");
    let slide1 = parse(&slide1_xml);
    assert_eq!(descendants(&slide1, "graphicFrame").count(), 2);
    let companions = shapes_with_prefix(&slide1, "Formularly Equation Number ");
    let texts: Vec<String> = companions.iter().map(|s| shape_text(*s)).collect();
    assert_eq!(texts, vec!["(2)"]);
    let frames: Vec<_> = descendants(&slide1, "graphicFrame").collect();
    let first_ext = descendants_in(frames[0], "xfrm").next().unwrap();
    let first_ext = descendants_in(first_ext, "ext").next().unwrap();
    assert_eq!(
        first_ext.attribute("cx").unwrap().parse::<i64>().unwrap(),
        pt_to_emu(200.0)
    );
    // The updated payload is stored in the compound file.
    let object = parse_equation_ole(parts.get("ppt/embeddings/oleObject1.bin").unwrap()).unwrap();
    assert_eq!(object.payload_json, payload_json("eq_AAAAAAAAAAAA", "a+b", 200.0, 40.0, 10.0));
    assert!(object.preview.is_some());
    // Second equation now uses the PNG bytes.
    assert_eq!(
        parts.get("ppt/media/image1.png").unwrap(),
        &png_picture().data
    );
}

#[test]
fn custom_number_template_applies_to_new_numbers() {
    let mut deck = PptxDeck::new().unwrap();
    deck.set_numbering_template("[{n}]").unwrap();
    let placed = deck
        .add_equation(0, equation("eq_AAAAAAAAAAAA", "x", 60.0, 20.0).numbered())
        .unwrap();
    assert_eq!(placed.number_text.as_deref(), Some("[1]"));
    let bytes = deck.save().unwrap();
    let parts = unzip(&bytes);
    let slide1_xml = text_of(&parts, "ppt/slides/slide1.xml");
    let slide1 = parse(&slide1_xml);
    let companions = shapes_with_prefix(&slide1, "Formularly Equation Number ");
    assert_eq!(companions.len(), 1);
    assert_eq!(shape_text(companions[0]), "[1]");
}
