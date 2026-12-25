mod common;

use formularly_ole::embed::{
    baseline_position_half_points, format_pt, object_id_for, pptx_graphic_frame_xml,
    pt_to_emu, pt_to_twips, relative_target, rels_source_part, resolve_target,
    word_inline_run_xml, word_ole_object_xml, EmbeddedEquation, PptxFrameOptions,
    WordAnchorOptions, OBJ_INFO_URI, VML_SHAPETYPE,
};

fn contains(haystack: &str, needle: &str) -> bool {
    haystack.contains(needle)
}

fn attr(fragment: &str, name: &str) -> Option<String> {
    let needle = format!("{name}=\"");
    let start = fragment.find(&needle)? + needle.len();
    let rest = &fragment[start..];
    let end = rest.find('"')?;
    Some(rest[..end].to_string())
}

fn assert_well_formed(xml: &str) {
    let mut reader = quick_xml::Reader::from_str(xml);
    loop {
        match reader.read_event() {
            Ok(quick_xml::events::Event::Eof) => break,
            Ok(_) => {}
            Err(exc) => panic!("malformed XML: {exc}\n{xml}"),
        }
    }
}

fn sample_embedding() -> EmbeddedEquation {
    EmbeddedEquation {
        host: "docx".to_string(),
        index: 1,
        object_part: "word/embeddings/formularlyObject1.bin".to_string(),
        object_rid: "rId5".to_string(),
        preview_part: Some("word/media/formularlyEq1.png".to_string()),
        preview_rid: Some("rId4".to_string()),
        preview_ext: Some("png".to_string()),
        source_part: "word/document.xml".to_string(),
    }
}

#[test]
fn units_match_office_rounding() {
    assert_eq!(pt_to_emu(96.0), 1219200);
    assert_eq!(pt_to_twips(96.0), 1920);
    assert_eq!(pt_to_twips(34.6), 692);
    assert_eq!(baseline_position_half_points(12.0), -24);
    assert_eq!(baseline_position_half_points(2.0), -4);
    assert_eq!(baseline_position_half_points(0.0), 0);
    assert_eq!(baseline_position_half_points(12.25), -25);
    assert_eq!(baseline_position_half_points(12.24), -24);
    assert_eq!(format_pt(96.3), "96.3");
    assert_eq!(format_pt(96.0), "96");
    assert_eq!(format_pt(12.345), "12.345");
}

#[test]
fn relative_targets_and_resolution() {
    assert_eq!(relative_target("word/document.xml", "word/embeddings/formularlyObject1.bin"),
               "embeddings/formularlyObject1.bin");
    assert_eq!(relative_target("ppt/slides/slide1.xml", "ppt/embeddings/formularlyObject1.bin"),
               "../embeddings/formularlyObject1.bin");
    assert_eq!(relative_target("ppt/slides/slide1.xml", "ppt/media/formularlyEq1.png"),
               "../media/formularlyEq1.png");
    assert_eq!(resolve_target("ppt/slides/slide1.xml", "../media/formularlyEq1.png"),
               "ppt/media/formularlyEq1.png");
    assert_eq!(resolve_target("word/document.xml", "media/a.png"), "word/media/a.png");
    assert_eq!(resolve_target("", "media/a.png"), "media/a.png");
    assert_eq!(rels_source_part("word/_rels/document.xml.rels"),
               Some("word/document.xml".to_string()));
    assert_eq!(rels_source_part("_rels/.rels"), Some(String::new()));
    assert_eq!(rels_source_part("ppt/slides/_rels/slide1.xml.rels"),
               Some("ppt/slides/slide1.xml".to_string()));
    assert_eq!(rels_source_part("not-a-rels-part.xml"), None);
}

#[test]
fn object_id_is_stable_and_numeric() {
    let first = object_id_for("eq_ABC");
    assert_eq!(first, object_id_for("eq_ABC"));
    assert!(first.starts_with('_'));
    assert!(first[1..].chars().all(|c| c.is_ascii_digit()));
}

#[test]
fn word_inline_anchor_markup() {
    let embedding = sample_embedding();
    let xml = word_inline_run_xml(&embedding, 96.3, 34.6, 12.0, &WordAnchorOptions::default())
        .unwrap();
    assert_well_formed(&xml);
    assert!(xml.starts_with(&format!("<w:r xmlns:w=\"{}\">", "http://schemas.openxmlformats.org/wordprocessingml/2006/main")));
    assert!(contains(&xml, "<w:rPr><w:position w:val=\"-24\"/></w:rPr>"));
    assert!(contains(&xml, "w:dxaOrig=\"1926\""));
    assert!(contains(&xml, "w:dyaOrig=\"692\""));
    assert!(contains(&xml, &VML_SHAPETYPE));
    assert!(contains(&xml, "<v:shape id=\"_x0000_i1025\" type=\"#_x0000_t75\" style=\"width:96.3pt;height:34.6pt\" o:ole=\"\">"));
    assert!(contains(&xml, "<v:imagedata r:id=\"rId4\" o:title=\"\"/>"));
    assert!(contains(&xml, "<o:OLEObject Type=\"Embed\" ProgID=\"Formularly.Equation\" ShapeID=\"_x0000_i1025\" DrawAspect=\"Content\""));
    assert!(contains(&xml, "r:id=\"rId5\"/>"));
    let ole_fragment = xml.split("<o:OLEObject").nth(1).unwrap();
    let object_id = attr(ole_fragment, "ObjectID").unwrap();
    assert!(object_id.starts_with('_'));
    assert!(object_id[1..].chars().all(|c| c.is_ascii_digit()));

    let options = WordAnchorOptions {
        shape_id: Some("_x0000_i2000"),
        object_id: Some("_12345"),
        title: "Equation",
        include_shapetype: false,
    };
    let xml2 = word_ole_object_xml(&embedding, 96.3, 34.6, &options).unwrap();
    assert_well_formed(&xml2);
    assert!(!contains(&xml2, "v:shapetype"));
    assert!(contains(&xml2, "<v:shape id=\"_x0000_i2000\""));
    assert!(contains(&xml2, "ObjectID=\"_12345\""));
    assert!(contains(&xml2, "o:title=\"Equation\""));
}

#[test]
fn word_anchor_requires_a_preview_relationship() {
    let mut embedding = sample_embedding();
    embedding.preview_rid = None;
    assert!(word_ole_object_xml(&embedding, 10.0, 5.0, &WordAnchorOptions::default()).is_err());
    assert!(word_inline_run_xml(&embedding, 10.0, 5.0, 2.0, &WordAnchorOptions::default()).is_err());
}

#[test]
fn pptx_graphic_frame_markup() {
    let mut embedding = sample_embedding();
    embedding.host = "pptx".to_string();
    embedding.object_part = "ppt/embeddings/formularlyObject1.bin".to_string();
    embedding.preview_part = Some("ppt/media/formularlyEq1.png".to_string());
    embedding.preview_rid = Some("rId3".to_string());
    embedding.source_part = "ppt/slides/slide1.xml".to_string();
    let options = PptxFrameOptions { shape_id: 5, name: "Equation 5", ..Default::default() };
    let xml = pptx_graphic_frame_xml(&embedding, 100, 200, 300, 400, &options).unwrap();
    assert_well_formed(&xml);
    assert!(xml.starts_with(&format!("<p:graphicFrame xmlns:p=\"{}\"", "http://schemas.openxmlformats.org/presentationml/2006/main")));
    assert!(contains(&xml, "<p:cNvPr id=\"5\" name=\"Equation 5\"/>"));
    assert!(contains(&xml, "<p:xfrm><a:off x=\"100\" y=\"200\"/><a:ext cx=\"300\" cy=\"400\"/></p:xfrm>"));
    assert!(contains(&xml, &format!("<a:graphicData uri=\"{OBJ_INFO_URI}\">")));
    assert!(contains(&xml, "<mc:AlternateContent>"));
    assert!(contains(&xml, "<mc:Choice Requires=\"v\">"));
    assert!(contains(&xml, "<p:oleObj name=\"Equation 5\" r:id=\"rId5\" imgW=\"300\" imgH=\"400\" progId=\"Formularly.Equation\"><p:embed/></p:oleObj>"));
    assert!(contains(&xml, "<mc:Fallback>"));
    assert!(contains(&xml, "<p:pic>"));
    assert!(contains(&xml, "<p:blipFill><a:blip r:embed=\"rId3\"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>"));
    assert!(contains(&xml, "<p:spPr><a:xfrm><a:off x=\"100\" y=\"200\"/><a:ext cx=\"300\" cy=\"400\"/></a:xfrm>"));
    assert!(contains(&xml, "<a:prstGeom prst=\"rect\"><a:avLst/></a:prstGeom>"));
    assert_eq!(xml.matches("<p:oleObj").count(), 2);
    assert_eq!(xml.matches("progId=\"Formularly.Equation\"").count(), 2);
}

#[test]
fn pptx_frame_requires_preview_and_uses_image_extents() {
    let mut embedding = sample_embedding();
    embedding.preview_rid = None;
    assert!(pptx_graphic_frame_xml(&embedding, 0, 0, 1, 1, &PptxFrameOptions::default()).is_err());
    let mut embedding = sample_embedding();
    embedding.host = "pptx".to_string();
    let options = PptxFrameOptions {
        shape_id: 2, name: "Formularly Equation", img_w_emu: Some(111), img_h_emu: Some(222),
    };
    let xml = pptx_graphic_frame_xml(&embedding, 0, 0, 300, 400, &options).unwrap();
    assert!(contains(&xml, "imgW=\"111\" imgH=\"222\""));
}

#[test]
fn embedded_equation_json_summary() {
    let embedding = sample_embedding();
    let json = embedding.as_json();
    assert_eq!(json["host"], "docx");
    assert_eq!(json["object_part"], "word/embeddings/formularlyObject1.bin");
    assert_eq!(json["preview_ext"], "png");
    assert_eq!(json["source_part"], "word/document.xml");
}
