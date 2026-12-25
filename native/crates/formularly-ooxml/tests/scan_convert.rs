use std::collections::BTreeMap;

use formularly_ooxml::canonical::{
    ast_hash, canonical_json, format_hash, payload_hash, semantic_hash, verify_payload_hashes,
};
use formularly_ooxml::cfb::read_cfb;
use formularly_ooxml::convert::{
    convert_omml, convert_package, derive_id, roundtrip_payload_json, validate_payload_json,
    ConvertOptions,
};
use formularly_ooxml::scan::{
    extract_png_payload, extract_svg_payload, read_package, scan_package, scan_path, FORMULARLY_CLSID,
    OLE_STREAM_NAME,
};
use serde_json::{json, Value};

fn fixture(name: &str) -> String {
    format!("{}/tests/fixtures/{}", env!("CARGO_MANIFEST_DIR"), name)
}

const NS: &str = r#"xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main""#;

fn run(text: &str, upright: bool) -> String {
    if upright {
        format!(r#"<m:r><m:rPr><m:sty m:val="p"/></m:rPr><m:t xml:space="preserve">{}</m:t></m:r>"#, text)
    } else {
        format!(r#"<m:r><m:t xml:space="preserve">{}</m:t></m:r>"#, text)
    }
}

fn sup(base: &str, s: &str) -> String {
    format!(r#"<m:sSup><m:e>{}</m:e><m:sup>{}</m:sup></m:sSup>"#, base, s)
}

#[test]
fn canonical_json_and_hashes_match_writer() {
    let ast = json!({
        "version": 1,
        "type": "math",
        "style": "display",
        "children": [
            {"type": "char", "value": "x", "role": "variable", "color": "#ff0000", "props": {"alignMark": true}},
            {"type": "char", "value": "2", "role": "number"},
            {"type": "space", "width": "custom", "em": 0.25},
            {"type": "text", "text": "π", "role": "text"}
        ]
    });
    assert_eq!(
        canonical_json(&ast),
        r##"{"children":[{"color":"#ff0000","props":{"alignMark":true},"role":"variable","type":"char","value":"x"},{"role":"number","type":"char","value":"2"},{"em":0.25,"type":"space","width":"custom"},{"role":"text","text":"π","type":"text"}],"style":"display","type":"math","version":1}"##
    );
    assert_eq!(ast_hash(&ast), "5eb28c40f154113625d777376a4e1f2ff4d0b0e3f761d4017c4231cc940a1b7d");
    assert_eq!(semantic_hash(&ast), "ab7330c2b8673b417aee9b790e6130d21f68e2ff7a30df2ad7ba42a101e87eb2");
    assert_eq!(format_hash(&ast, None, None), "5285d0b94f4a95e6520fc5c5e8f9f404004fe8e2d44d67d9ef03fa480d97293b");
    let style = json!({"font": "A"});
    let render = json!({"font_size_pt": 12, "color": "#000000", "dpi": 300});
    assert_eq!(
        format_hash(&ast, Some(&style), Some(&render)),
        "31da312c9764fb5420ff3382dfa393f76f23bb24150713984587d98f724b44ae"
    );
    // Float formatting: integral floats stay integral, exponents follow repr().
    assert_eq!(canonical_json(&json!({"a": 12.0, "b": 1e-7, "c": 0.25})), r#"{"a":12,"b":1e-07,"c":0.25}"#);
    let payload = json!({"format": "formularly-equation", "ast": ast, "hashes": {"ast": "0"}});
    assert!(verify_payload_hashes(&payload).iter().any(|i| i == "hash.ast_mismatch"));
}

#[test]
fn compound_file_streams_are_read() {
    let bytes = std::fs::read(fixture("own-object.docx")).unwrap();
    let parts = read_package(&bytes).unwrap();
    let mut checked = 0;
    for (name, data) in &parts {
        if !name.starts_with("word/embeddings/") || !name.ends_with(".bin") {
            continue;
        }
        let cfb = read_cfb(data).unwrap_or_else(|e| panic!("{}: {}", name, e));
        assert_eq!(cfb.clsid_string(), FORMULARLY_CLSID, "{}", name);
        assert!(cfb.has_stream("\u{1}CompObj"), "{}", name);
        assert!(cfb.has_stream("\u{1}Ole"), "{}", name);
        assert!(cfb.has_stream("\u{3}ObjInfo"), "{}", name);
        let stream = cfb.stream(OLE_STREAM_NAME).expect("Formularly Equation stream");
        let text = String::from_utf8_lossy(stream);
        let value: Value = serde_json::from_str(text.trim()).unwrap();
        assert_eq!(value.get("ast").map(|v| v.is_object()), Some(true));
        checked += 1;
    }
    assert_eq!(checked, 5);
}

fn png_chunk(ctype: &[u8], data: &[u8]) -> Vec<u8> {
    let mut out = Vec::new();
    out.extend_from_slice(&(data.len() as u32).to_be_bytes());
    out.extend_from_slice(ctype);
    out.extend_from_slice(data);
    out.extend_from_slice(&[0, 0, 0, 0]);
    out
}

#[test]
fn png_and_svg_payload_carriers() {
    let payload = json!({"format": "formularly-equation", "version": 1, "id": "eq_0123456789AB", "ast": {"type": "math"}});
    let text = canonical_json(&payload);
    let mut png = b"\x89PNG\r\n\x1a\n".to_vec();
    png.extend_from_slice(&png_chunk(b"IHDR", &[0, 0, 0, 1, 0, 0, 0, 1, 8, 2, 0, 0, 0]));
    let mut itxt = b"Formularly\0\0\0\0\0".to_vec();
    itxt.extend_from_slice(text.as_bytes());
    png.extend_from_slice(&png_chunk(b"iTXt", &itxt));
    png.extend_from_slice(&png_chunk(b"IEND", &[]));
    assert_eq!(extract_png_payload(&png), Some(payload.clone()));

    // Earlier picture files in the sample document also carry the payload in iTXt.
    let bytes = std::fs::read(fixture("own-object.docx")).unwrap();
    let parts = read_package(&bytes).unwrap();
    let png_count = parts
        .iter()
        .filter(|(n, d)| n.starts_with("word/media/") && n.ends_with(".png") && extract_png_payload(d).is_some())
        .count();
    assert!(png_count >= 1, "expected at least one PNG with the payload chunk");

    let svg = format!(
        r#"<svg xmlns="http://www.w3.org/2000/svg" width="10pt" height="5pt"><metadata id="formularly-equation">{}</metadata><path d="M0 0"/></svg>"#,
        text.replace('"', "&quot;")
    );
    assert_eq!(extract_svg_payload(svg.as_bytes()), Some(payload));
}

#[test]
fn scan_own_object_docx() {
    let report = scan_path(fixture("own-object.docx")).unwrap();
    assert_eq!(report.format, "docx");
    assert_eq!(report.own_count, 5);
    assert_eq!(report.legacy_count, 0);
    assert_eq!(report.store_records, 5);
    assert!(report.parts_scanned.iter().any(|p| p == "word/document.xml"));
    let mut ids = Vec::new();
    let mut numbered = 0;
    for own in &report.own {
        assert_eq!(own.host, "word");
        assert_eq!(own.anchor, "object");
        assert_eq!(own.prog_id, "Formularly.Equation");
        let emb = own.embedding_part.as_deref().expect("embedding part");
        assert!(emb.starts_with("word/embeddings/") && emb.ends_with(".bin"), "{}", emb);
        assert!(own.image_part.as_deref().unwrap_or("").starts_with("word/media/"));
        assert_eq!(own.payload_carrier.as_deref(), Some("ole"));
        assert!(own.payload_valid, "{:?}", own.payload_issues);
        assert!(own.canonical_roundtrip);
        assert_eq!(own.payload_format.as_deref(), Some("formularly-equation/1"));
        let payload = own.payload.as_ref().expect("payload");
        assert!(payload.get("ast").map(|v| v.is_object()).unwrap_or(false));
        let canon = own.canonical_payload.clone().unwrap();
        assert_eq!(roundtrip_payload_json(&canon).unwrap(), canon);
        if own.numbered {
            numbered += 1;
        }
        ids.push(own.eq_id.clone().unwrap_or_default());
    }
    ids.sort();
    assert_eq!(
        ids,
        vec![
            "eq_231E2P3MQE12",
            "eq_MPAVWF2SZ3CW",
            "eq_NFVEZ9KG1D22",
            "eq_REJY7PG2YEYB",
            "eq_S9YAXP4K3B23"
        ]
    );
    assert!(numbered >= 1, "numbered display equation carries its SEQ field: {}", numbered);
}

#[test]
fn scan_legacy_omml_docx_and_convert() {
    let bytes = std::fs::read(fixture("legacy-omml.docx")).unwrap();
    let report = scan_package(&bytes).unwrap();
    assert_eq!(report.format, "docx");
    assert_eq!(report.legacy_count, 5);
    assert_eq!(report.own_count, 0);
    assert_eq!(report.store_records, 5);
    let display = report.legacy.iter().filter(|e| e.kind == "display").count();
    let inline = report.legacy.iter().filter(|e| e.kind == "inline").count();
    assert_eq!((display, inline), (4, 1));
    assert!(report.legacy.iter().all(|e| e.part == "word/document.xml"));
    assert!(report.legacy.iter().all(|e| e.sdt_tag.as_deref().map(|t| t.starts_with("meq:eq_")).unwrap_or(false)));
    assert!(report.legacy.iter().all(|e| e.eq_id.is_some()));
    assert!(report.legacy.iter().any(|e| e.numbered));
    assert!(report.legacy.iter().all(|e| e.paragraph_index.is_some()));

    let opts = ConvertOptions {
        timestamp: Some("2026-01-01T00:00:00Z".to_string()),
        ..Default::default()
    };
    let converted = convert_package(&bytes, &opts).unwrap();
    assert_eq!(converted.format, "docx");
    assert_eq!(converted.converted, 5);
    assert_eq!(converted.chemistry, 1);
    let by_id: BTreeMap<String, _> = converted
        .equations
        .iter()
        .map(|e| (e.id.clone(), e.clone()))
        .collect();
    let chem = &by_id["eq_231E2P3MQE12"];
    assert!(chem.chemistry);
    assert_eq!(chem.latex, r"\ce{2H_{2} + O_{2} ->[ignition] 2H_{2}O}");

    let integral = &by_id["eq_NFVEZ9KG1D22"];
    assert!(integral.latex.contains(r"dx=\sqrt{\pi }"), "{}", integral.latex);
    assert!(integral.latex.starts_with(r"\int_{-\infty }^{\infty }"), "{}", integral.latex);
    assert!(!integral.latex.contains("{e^{-x^{2}}"), "{}", integral.latex);
    let children = integral.ast.get("children").and_then(|v| v.as_array()).unwrap();
    assert_eq!(children[0].get("template").and_then(|v| v.as_str()), Some("nary"));
    assert_eq!(children[1].get("value").and_then(|v| v.as_str()), Some("="));
    let body = children[0].get("slots").unwrap()[0].as_array().unwrap();
    assert!(!body.iter().any(|n| n.get("value").and_then(|v| v.as_str()) == Some("=")));

    let sum = &by_id["eq_REJY7PG2YEYB"];
    assert!(sum.latex.contains(r"\frac{1}{n^{2}}=\frac{\pi ^{2}}{6}"), "{}", sum.latex);
    let sum_children = sum.ast.get("children").and_then(|v| v.as_array()).unwrap();
    assert_eq!(sum_children[1].get("value").and_then(|v| v.as_str()), Some("="));

    let det = &by_id["eq_MPAVWF2SZ3CW"];
    assert!(det.latex.contains(r"\det(A)=0"), "{}", det.latex);
    assert!(!det.latex.contains("{(}"), "{}", det.latex);

    for eq in &converted.equations {
        assert!(eq.id.starts_with("eq_") && eq.id.len() == 15);
        assert_eq!(eq.hashes.len(), 4);
        assert_eq!(validate_payload_json(&eq.payload_json).unwrap(), Vec::<String>::new());
        assert_eq!(roundtrip_payload_json(&eq.payload_json).unwrap(), eq.payload_json);
        assert_eq!(eq.payload.get("created").and_then(|v| v.as_str()), Some("2026-01-01T00:00:00Z"));
        let stored_payload_hash = eq.hashes["payload"].clone();
        let reparsed: Value = serde_json::from_str(&eq.payload_json).unwrap();
        assert_eq!(payload_hash(&reparsed), stored_payload_hash);
        assert!(verify_payload_hashes(&reparsed).is_empty());
    }
    // Deterministic: a second run produces identical canonical payloads.
    let again = convert_package(&bytes, &opts).unwrap();
    let first: Vec<String> = converted.equations.iter().map(|e| e.payload_json.clone()).collect();
    let second: Vec<String> = again.equations.iter().map(|e| e.payload_json.clone()).collect();
    assert_eq!(first, second);
}

#[test]
fn scan_ppt_fixtures() {
    let legacy = scan_path(fixture("legacy-omml.pptx")).unwrap();
    assert_eq!(legacy.format, "pptx");
    assert_eq!(legacy.own_count, 0);
    assert!(legacy.legacy_count >= 1);
    let eq = &legacy.legacy[0];
    assert_eq!(eq.part, "ppt/slides/slide1.xml");
    assert_eq!(eq.kind, "display");
    assert!(eq.xml.contains("oMathPara"));
    let bytes = std::fs::read(fixture("legacy-omml.pptx")).unwrap();
    let opts = ConvertOptions {
        timestamp: Some("2026-01-01T00:00:00Z".to_string()),
        ..Default::default()
    };
    let converted = convert_package(&bytes, &opts).unwrap();
    assert!(converted.converted >= 1);
    assert!(converted.equations[0].latex.contains(r"\frac{-b\pm \sqrt{b^{2}-4ac}}{2a}"), "{}", converted.equations[0].latex);

    let own_slides = scan_path(fixture("own-slides.pptx")).unwrap();
    assert_eq!(own_slides.format, "pptx");
    assert_eq!(own_slides.legacy_count, 0);
    // Plain vector pictures from the older picture-only export are not OLE objects.
    assert_eq!(own_slides.own_count, 0);
}

#[test]
fn convert_inline_omml_cases() {
    let integral = format!(
        r#"<m:oMath {NS}><m:nary><m:naryPr><m:chr m:val="∫"/></m:naryPr><m:sub>{}</m:sub><m:sup>{}</m:sup><m:e><m:sSup><m:e>{}</m:e><m:sup>{}<m:sSup><m:e>{}</m:e><m:sup>{}</m:sup></m:sSup></m:sup></m:sSup>{}{}{}<m:rad><m:radPr><m:degHide m:val="1"/></m:radPr><m:deg/><m:e>{}</m:e></m:rad></m:e></m:nary></m:oMath>"#,
        run("0", false),
        run("1", false),
        run("e", false),
        run("−", false),
        run("x", false),
        run("2", false),
        run("d", false),
        run("x", false),
        run("=", true),
        run("π", false)
    );
    let opts = ConvertOptions {
        timestamp: Some("2026-01-01T00:00:00Z".to_string()),
        ..Default::default()
    };
    let eq = convert_omml(&integral, &opts).unwrap();
    assert_eq!(eq.kind, "inline");
    assert!(!eq.display);
    assert!(!eq.chemistry);
    assert_eq!(eq.latex, r"\int_{0}^{1} e^{-x^{2}}dx=\sqrt{\pi }");
    let children = eq.ast.get("children").and_then(|v| v.as_array()).unwrap();
    assert_eq!(children.len(), 3);
    assert_eq!(children[0].get("template").and_then(|v| v.as_str()), Some("nary"));
    assert_eq!(children[1].get("value").and_then(|v| v.as_str()), Some("="));
    assert_eq!(children[2].get("template").and_then(|v| v.as_str()), Some("root"));
    assert_eq!(validate_payload_json(&eq.payload_json).unwrap(), Vec::<String>::new());
    // Deterministic id derived from content; explicitly forced kind overrides.
    let same = convert_omml(&integral, &opts).unwrap();
    assert_eq!(eq.id, same.id);
    assert_eq!(eq.id, derive_id(&format!("{}\n{}", canonical_json(&eq.ast), eq.latex)));
    let forced = convert_omml(&integral, &ConvertOptions { kind: Some("display".to_string()), ..opts.clone() }).unwrap();
    assert_eq!(forced.kind, "display");
    assert!(forced.display);
    assert_eq!(forced.ast.get("style").and_then(|v| v.as_str()), Some("display"));

    let sum = format!(
        r#"<m:oMath {NS}><m:nary><m:naryPr><m:chr m:val="∑"/><m:limLoc m:val="undOvr"/></m:naryPr><m:sub>{}<m:r><m:rPr><m:sty m:val="p"/></m:rPr><m:t>=</m:t></m:r>{}</m:sub><m:sup>{}</m:sup><m:e><m:f><m:num>{}</m:num><m:den>{}</m:den></m:f>{}<m:f><m:num>{}</m:num><m:den>{}</m:den></m:f></m:e></m:nary></m:oMath>"#,
        run("n", false),
        run("1", false),
        run("∞", false),
        run("1", false),
        sup(&run("n", false), &run("2", false)),
        run("=", true),
        sup(&run("π", false), &run("2", false)),
        run("6", false)
    );
    let sum_eq = convert_omml(&sum, &opts).unwrap();
    assert!(sum_eq.latex.contains(r"\frac{1}{n^{2}}=\frac{\pi ^{2}}{6}"), "{}", sum_eq.latex);
    let sum_children = sum_eq.ast.get("children").and_then(|v| v.as_array()).unwrap();
    assert_eq!(sum_children[0].get("template").and_then(|v| v.as_str()), Some("nary"));
    assert_eq!(sum_children[1].get("value").and_then(|v| v.as_str()), Some("="));

    let det = format!(
        r#"<m:oMath {NS}><m:func><m:fName>{}</m:fName><m:e>{}</m:e></m:func>{}{}</m:oMath>"#,
        run("det", true),
        run("(", true),
        run("A", false),
        run(")", true)
    );
    let det_eq = convert_omml(&det, &opts).unwrap();
    assert_eq!(det_eq.latex, r"\det(A)");
    let det_children = det_eq.ast.get("children").and_then(|v| v.as_array()).unwrap();
    assert_eq!(det_children[0].get("type").and_then(|v| v.as_str()), Some("text"));
    assert_eq!(det_children[0].get("text").and_then(|v| v.as_str()), Some("det"));

    let reaction = format!(
        r#"<m:oMath {NS}>{}<m:sSub><m:e>{}</m:e><m:sub>{}</m:sub></m:sSub>{}<m:sSub><m:e>{}</m:e><m:sub>{}</m:sub></m:sSub><m:limUpp><m:e>{}</m:e><m:lim>{}</m:lim></m:limUpp>{}<m:sSub><m:e>{}</m:e><m:sub>{}</m:sub></m:sSub>{}</m:oMath>"#,
        run("2", true),
        run("H", true),
        run("2", true),
        run("+", true),
        run("O", true),
        run("2", true),
        run("→", true),
        run("ignition", true),
        run("2", true),
        run("H", true),
        run("2", true),
        run("O", true)
    );
    let chem_eq = convert_omml(&reaction, &opts).unwrap();
    assert!(chem_eq.chemistry);
    assert_eq!(chem_eq.latex, r"\ce{2H_{2} + O_{2} ->[ignition] 2H_{2}O}");
    let chem_children = chem_eq.ast.get("children").and_then(|v| v.as_array()).unwrap();
    assert_eq!(chem_children[0].get("template").and_then(|v| v.as_str()), Some("chem-equation"));

    // Plain mathematics stays mathematics.
    let plain = format!(r#"<m:oMath {NS}>{}<m:sSub><m:e>{}</m:e><m:sub>{}</m:sub></m:sSub>{}{}<m:sSub><m:e>{}</m:e><m:sub>{}</m:sub></m:sSub>{}</m:oMath>"#,
        run("x", false), run("x", false), run("1", false), run("+", true), run("y", false), run("y", false), run("2", false), run("0", false));
    let plain_eq = convert_omml(&plain, &opts).unwrap();
    assert!(!plain_eq.chemistry);
    assert!(!plain_eq.ast.get("children").unwrap().as_array().unwrap().iter().any(|n| n.get("template").and_then(|v| v.as_str()).map(|t| t.starts_with("chem")).unwrap_or(false)));

    assert!(convert_omml("<not-xml", &opts).is_err());
    let empty = convert_omml(&format!(r#"<m:oMath {NS}></m:oMath>"#), &opts).unwrap();
    assert!(empty.ast.get("children").and_then(|v| v.as_array()).unwrap().is_empty());
    assert_eq!(empty.latex, "");
    assert!(roundtrip_payload_json("not json").is_err());
    assert_eq!(derive_id("hello").len(), 15);
    assert!(derive_id("hello").starts_with("eq_"));

    // Layout geometry from the picture pipeline travels into the payload.
    let render = json!({
        "width_pt": 100.0, "height_pt": 20.0, "depth_pt": 5.0, "font_size_pt": 12.0,
        "dpi": 300, "width_twips": 2000, "height_twips": 400, "depth_twips": 100,
        "width_emu": 1270000, "height_emu": 254000, "depth_emu": 63500,
        "baseline_half_points": -10, "pixel_width": 417, "pixel_height": 83
    });
    let with_render = convert_omml(&integral, &ConvertOptions {
        timestamp: Some("2026-01-01T00:00:00Z".to_string()),
        render: Some(render.clone()),
        ..Default::default()
    }).unwrap();
    assert_eq!(with_render.payload.get("render"), Some(&render));
    assert_eq!(validate_payload_json(&with_render.payload_json).unwrap(), Vec::<String>::new());
    assert_ne!(with_render.hashes["format"], eq.hashes["format"]);
    assert_eq!(with_render.hashes["ast"], eq.hashes["ast"]);
    assert_eq!(with_render.hashes["payload"], with_render.hashes["payload"]);
}

fn sample_own_parts() -> (String, Vec<u8>, Vec<u8>) {
    let bytes = std::fs::read(fixture("own-object.docx")).unwrap();
    let parts = read_package(&bytes).unwrap();
    let report = scan_package(&bytes).unwrap();
    let own = &report.own[0];
    let id = own.eq_id.clone().unwrap();
    let emb = parts.get(own.embedding_part.as_deref().unwrap()).unwrap().clone();
    let png = parts.get(own.image_part.as_deref().unwrap()).unwrap().clone();
    (id, emb, png)
}

fn build_zip(files: &[(&str, Vec<u8>)]) -> Vec<u8> {
    use std::io::Write;
    let mut zw = zip::ZipWriter::new(std::io::Cursor::new(Vec::new()));
    let opts = zip::write::SimpleFileOptions::default().compression_method(zip::CompressionMethod::Stored);
    for (name, data) in files {
        zw.start_file(*name, opts).unwrap();
        zw.write_all(data).unwrap();
    }
    zw.finish().unwrap().into_inner()
}

#[test]
fn synthetic_own_objects_in_word_and_powerpoint() {
    let (id, emb, png) = sample_own_parts();

    // Word: a w:object whose ProgID is empty is still recognised through the
    // embedded compound file (class id and stream name).
    let doc_xml = format!(
        r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body><w:p><w:r><w:object><v:shape id="{}" style="width:10pt;height:5pt"><v:imagedata r:id="rId2"/></v:shape><o:OLEObject Type="Embed" ProgID="" ShapeID="{}" DrawAspect="Content" ObjectID="_1" r:id="rId1"/></w:object></w:r></w:p></w:body></w:document>"#,
        id, id
    );
    let doc_rels = r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject" Target="embeddings/eqe_test.bin"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/eqe_test.png"/></Relationships>"#;
    let content_types = r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/><Default Extension="bin" ContentType="application/vnd.openxmlformats-officedocument.oleObject"/><Default Extension="png" ContentType="image/png"/></Types>"#;
    let root_rels = r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>"#;
    let docx = build_zip(&[
        ("[Content_Types].xml", content_types.as_bytes().to_vec()),
        ("_rels/.rels", root_rels.as_bytes().to_vec()),
        ("word/document.xml", doc_xml.into_bytes()),
        ("word/_rels/document.xml.rels", doc_rels.as_bytes().to_vec()),
        ("word/embeddings/eqe_test.bin", emb.clone()),
        ("word/media/eqe_test.png", png.clone()),
    ]);
    let report = scan_package(&docx).unwrap();
    assert_eq!(report.format, "docx");
    assert_eq!(report.own_count, 1);
    assert_eq!(report.legacy_count, 0);
    let own = &report.own[0];
    assert_eq!(own.host, "word");
    assert_eq!(own.prog_id, "");
    assert_eq!(own.eq_id.as_deref(), Some(id.as_str()));
    assert_eq!(own.embedding_part.as_deref(), Some("word/embeddings/eqe_test.bin"));
    assert_eq!(own.image_part.as_deref(), Some("word/media/eqe_test.png"));
    assert_eq!(own.payload_carrier.as_deref(), Some("ole"));
    assert!(own.payload_valid);
    assert!(own.canonical_roundtrip);

    // PowerPoint: AlternateContent Choice/Fallback must count as one object,
    // and the fallback picture relationships are recorded.
    let slide_xml = format!(
        r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/><p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="2" name="Formularly Equation {}"/><p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr><p:xfrm><a:off x="100" y="200"/><a:ext cx="300" cy="400"/></p:xfrm><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/presentationml/2006/ole"><mc:AlternateContent><mc:Choice Requires="v"><p:oleObj name="Equation" r:id="rId1" imgW="100" imgH="50" progId="Formularly.Equation"><p:embed/></p:oleObj></mc:Choice><mc:Fallback><p:oleObj name="Equation" r:id="rId1" imgW="100" imgH="50" progId="Formularly.Equation"><p:embed/><p:pic><p:nvPicPr><p:cNvPr id="3" name="pic"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr><p:blipFill><a:blip r:embed="rId2"/></p:blipFill><p:spPr/></p:pic></p:oleObj></mc:Fallback></mc:AlternateContent></a:graphicData></a:graphic></p:graphicFrame></p:spTree></p:cSld></p:sld>"#,
        id
    );
    let slide_rels = r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject" Target="../embeddings/eqe_test.bin"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/eqe_test.png"/></Relationships>"#;
    let presentation = r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"><p:sldIdLst/></p:presentation>"#;
    let pptx = build_zip(&[
        ("[Content_Types].xml", content_types.as_bytes().to_vec()),
        ("_rels/.rels", root_rels.as_bytes().to_vec()),
        ("ppt/presentation.xml", presentation.as_bytes().to_vec()),
        ("ppt/slides/slide1.xml", slide_xml.into_bytes()),
        ("ppt/slides/_rels/slide1.xml.rels", slide_rels.as_bytes().to_vec()),
        ("ppt/embeddings/eqe_test.bin", emb),
        ("ppt/media/eqe_test.png", png),
    ]);
    let report = scan_package(&pptx).unwrap();
    assert_eq!(report.format, "pptx");
    assert_eq!(report.own_count, 1, "Choice and Fallback are one object");
    let own = &report.own[0];
    assert_eq!(own.host, "powerpoint");
    assert_eq!(own.anchor, "oleObj");
    assert_eq!(own.prog_id, "Formularly.Equation");
    assert_eq!(own.part, "ppt/slides/slide1.xml");
    assert_eq!(own.eq_id.as_deref(), Some(id.as_str()));
    assert_eq!(own.embedding_part.as_deref(), Some("ppt/embeddings/eqe_test.bin"));
    assert_eq!(own.image_part.as_deref(), Some("ppt/media/eqe_test.png"));
    assert_eq!(own.display, Some(true));
    assert_eq!(own.shape_id.as_deref(), Some("2"));
    assert_eq!(own.payload_carrier.as_deref(), Some("ole"));
    assert!(own.payload_valid);
}
