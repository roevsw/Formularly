//! `formularly convert` — move documents between Word equations and
//! Formularly's own equation objects.

use crate::args::{wants_help, ArgReader, CliError, CliResult};
use crate::engine::{Engine, DEFAULT_COLOR, DEFAULT_DPI, DEFAULT_FONT_PT};
use crate::packages::{
    add_relationship, ensure_default_content_type, ensure_override_content_type, find_element,
    find_store_part, parse_store, pptx_picture_shape, read_package_file, read_store, store_xml,
    validate_package, xml_attr, ExportEquation, Package, CT_CUSTOM_XML_PROPS, RT_CUSTOM_XML,
    RT_IMAGE,
};
use crate::payload::{build_equation, EquationRequest};
use serde_json::{json, Value};

pub const CONVERT_HELP: &str = "\
Convert equations in a Word or PowerPoint document.

Usage:
  formularly convert <input.docx|pptx> [--out FILE]
  formularly convert to-own <input.docx|pptx> [--out FILE] [--anchor drawing|object]
  formularly convert to-word <input.docx|pptx> [--out FILE] [--id ID]

  without an action, convert Word equations to Formularly's own equation objects
  to-own   replace Word equations (OMML) and legacy picture equations with
           Formularly's own equation objects (OLE object and EMF picture)
  to-word  replace Formularly's own equation objects with Word equations (OMML)

Options:
  --out FILE          output file (default: <name>.own.<ext> or <name>.word.<ext>)
  --anchor MODE       accepted for compatibility; own equations always use an
                      OLE object with an EMF picture
  --id ID             equation to convert with to-word (default: all equations)
  --json              print the result as JSON
";

fn default_out(input: &str, suffix: &str) -> String {
    let path = std::path::Path::new(input);
    let stem = path.file_stem().and_then(|value| value.to_str()).unwrap_or("document");
    let ext = path.extension().and_then(|value| value.to_str()).unwrap_or("docx");
    let parent = path.parent().unwrap_or_else(|| std::path::Path::new(""));
    let name = format!("{stem}.{suffix}.{ext}");
    if parent.as_os_str().is_empty() {
        name
    } else {
        parent.join(name).to_string_lossy().to_string()
    }
}

fn write_bytes(path: &str, bytes: &[u8]) -> CliResult<()> {
    if let Some(parent) = std::path::Path::new(path).parent() {
        if !parent.as_os_str().is_empty() {
            std::fs::create_dir_all(parent)
                .map_err(|error| CliError::failure(format!("cannot create {}: {error}", parent.display())))?;
        }
    }
    std::fs::write(path, bytes).map_err(|error| CliError::failure(format!("cannot write {path}: {error}")))
}

/// Byte range of the `<w:r>…</w:r>` run containing the given span, when the
/// span sits inside a run.
fn enclosing_docx_run(xml: &str, start: usize, end: usize) -> Option<(usize, usize)> {
    let prefix = &xml[..start];
    let open_pos = prefix
        .rfind("<w:r>")
        .or_else(|| prefix.rfind("<w:r "))?;
    let close_before = prefix.rfind("</w:r>").unwrap_or(0);
    if close_before > open_pos {
        return None;
    }
    let close_rel = xml[end..].find("</w:r>")?;
    Some((open_pos, end + close_rel + "</w:r>".len()))
}

/// Byte range of the smallest `<p:sp>` shape containing the given span.
fn enclosing_pptx_shape(xml: &str, start: usize, end: usize) -> Option<(usize, usize)> {
    let prefix = &xml[..start];
    let open_pos = prefix
        .rfind("<p:sp>")
        .or_else(|| prefix.rfind("<p:sp "))?;
    let close_before = prefix.rfind("</p:sp>").unwrap_or(0);
    if close_before > open_pos {
        return None;
    }
    let close_rel = xml[end..].find("</p:sp>")?;
    Some((open_pos, end + close_rel + "</p:sp>".len()))
}

fn enclosing_pptx_picture(xml: &str, pos: usize) -> Option<(usize, usize)> {
    let open_pos = xml[..pos].rfind("<p:pic")?;
    let close_rel = xml[pos..].find("</p:pic>")?;
    Some((open_pos, pos + close_rel + "</p:pic>".len()))
}

fn apply_replacements(xml: &str, mut replacements: Vec<(usize, usize, String)>) -> String {
    replacements.sort_by(|a, b| b.0.cmp(&a.0));
    let mut out = xml.to_string();
    for (start, end, text) in replacements {
        if start <= end && end <= out.len() {
            out.replace_range(start..end, &text);
        }
    }
    out
}

fn remove_relationship_target(rels: &mut String, target_fragment: &str) {
    let mut out = String::with_capacity(rels.len());
    let mut cursor = 0usize;
    while let Some(found) = rels[cursor..].find("<Relationship ") {
        let start = cursor + found;
        let Some(end_rel) = rels[start..].find("/>") else { break };
        let end = start + end_rel + 2;
        if rels[start..end].contains(target_fragment) {
            out.push_str(&rels[cursor..start]);
        } else {
            out.push_str(&rels[cursor..end]);
        }
        cursor = end;
    }
    out.push_str(&rels[cursor..]);
    *rels = out;
}


/// Return the relationship whose Target contains `fragment` (Id, Target).
fn relationship_for_fragment(rels: &str, fragment: &str) -> Option<(String, String)> {
    let mut cursor = 0usize;
    while let Some(found) = rels[cursor..].find("<Relationship ") {
        let start = cursor + found;
        let end_rel = rels[start..].find("/>")?;
        let end = start + end_rel + 2;
        let element = &rels[start..end];
        if element.contains(fragment) {
            let id = element
                .split("Id=\"")
                .nth(1)
                .and_then(|rest| rest.split('"').next())
                .unwrap_or("")
                .to_string();
            let target = element
                .split("Target=\"")
                .nth(1)
                .and_then(|rest| rest.split('"').next())
                .unwrap_or("")
                .to_string();
            return Some((id, target));
        }
        cursor = end;
    }
    None
}

fn remove_package_parts(package: &mut Package, fragment: &str) {
    let names = package.names();
    for name in names {
        if name.contains(fragment) && !name.ends_with(".rels") {
            package.remove(&name);
        }
    }
}

fn enclosing_element(xml: &str, pos: usize, open: &str, close: &str) -> Option<(usize, usize)> {
    let prefix = &xml[..pos];
    let open_pos = prefix.rfind(open)?;
    let close_before = prefix.rfind(close).unwrap_or(0);
    if close_before > open_pos {
        return None;
    }
    let close_rel = xml[pos..].find(close)?;
    Some((open_pos, pos + close_rel + close.len()))
}

/// Convert DSMT equations in a package into sealed Formularly payloads,
/// keyed by their OLE embedding part name.
pub(crate) fn mtef_payloads(
    input_bytes: &[u8],
    engine: &Engine,
) -> std::collections::BTreeMap<String, Value> {
    use base64::Engine as _;
    let mut entries = serde_json::Map::new();
    if let Ok(mut archive) = zip::ZipArchive::new(std::io::Cursor::new(input_bytes)) {
        for index in 0..archive.len() {
            let Ok(mut file) = archive.by_index(index) else { continue };
            if !file.is_file() {
                continue;
            }
            let name = file.name().to_string();
            let mut data = Vec::new();
            if std::io::Read::read_to_end(&mut file, &mut data).is_ok() {
                entries.insert(
                    name,
                    json!(base64::engine::general_purpose::STANDARD.encode(&data)),
                );
            }
        }
    }
    let mut out = std::collections::BTreeMap::new();
    if entries.is_empty() {
        return out;
    }
    let options = json!({ "source": "import" });
    let Ok(report) = engine
        .inner()
        .mtef_convert_package(&Value::Object(entries), &options)
    else {
        return out;
    };
    if let Some(list) = report.get("equations").and_then(Value::as_array) {
        for item in list {
            if let (Some(ole), Some(object)) = (
                item.get("olePart").and_then(Value::as_str),
                item.get("object"),
            ) {
                if object.is_object() {
                    out.insert(ole.to_string(), object.clone());
                }
            }
        }
    }
    out
}

/// Convert Word equations in a document to Formularly's own equation objects.
pub fn convert_to_own(input: &str, out: Option<&str>, _anchor: &str) -> CliResult<Value> {
    let (mut package, format) = read_package_file(input)?;
    if format != "docx" && format != "pptx" {
        return Err(CliError::usage(format!(
            "convert: {input} is a {format} file; only .docx and .pptx documents hold Word equations"
        )));
    }
    let engine = Engine::new()?;
    if format == "pptx" {
        return crate::convert_pptx::convert_to_own(input, out, &engine);
    }
    if format == "docx" {
        let input_bytes = std::fs::read(input)
            .map_err(|error| CliError::failure(format!("cannot read {input}: {error}")))?;
        let options = formularly_ooxml::docx::InPlaceOptions {
            font_size_pt: DEFAULT_FONT_PT,
            dpi: DEFAULT_DPI as f64,
            color: DEFAULT_COLOR.to_string(),
            timestamp: None,
            rev: 1,
        };
        let mtef = mtef_payloads(&input_bytes, &engine);
        let result = formularly_ooxml::docx::convert_in_place_with_mtef(
            &input_bytes,
            engine.inner(),
            &options,
            &mtef,
        )
        .map_err(|error| CliError::failure(format!("convert: {error}")))?;
        let out_path = out
            .map(str::to_string)
            .unwrap_or_else(|| default_out(input, "own"));
        write_bytes(&out_path, &result.bytes)?;
        let validation = validate_package(&result.bytes, "docx")?;
        let ok = validation.get("ok").and_then(Value::as_bool).unwrap_or(false)
            && result.report.warnings.is_empty();
        let equations: Vec<Value> = result
            .report
            .equations
            .iter()
            .map(|eq| {
                json!({
                    "id": eq.id,
                    "latex": eq.latex,
                    "source": eq.source,
                    "kind": eq.kind,
                    "numbered": eq.numbered,
                    "rev": eq.rev,
                    "media": eq.media_part,
                    "embedding": eq.embedding_part,
                })
            })
            .collect();
        return Ok(json!({
            "ok": ok,
            "action": "to-own",
            "input": input,
            "out": out_path,
            "format": "docx",
            "converted": result.report.converted,
            "equations": equations,
            "warnings": result.report.warnings,
            "removed_parts": result.report.removed_parts,
            "bytes": result.bytes.len(),
            "validation": validation,
        }));
    }
    let mut payloads = read_store(&package);
    let mut content_types = package
        .get_str("[Content_Types].xml")
        .ok_or_else(|| CliError::failure("package has no content types part"))?;
    ensure_default_content_type(&mut content_types, "png", "image/png");
    ensure_override_content_type(&mut content_types, "customXml/itemProps1.xml", CT_CUSTOM_XML_PROPS);

    let mut converted: Vec<Value> = Vec::new();
    let mut warnings: Vec<String> = Vec::new();
    let mut docpr = 100u32;

    if format == "docx" {
        let mut xml = package
            .get_str("word/document.xml")
            .ok_or_else(|| CliError::failure("document has no word/document.xml"))?;
        let mut rels = package
            .get_str("word/_rels/document.xml.rels")
            .unwrap_or_else(|| "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\"></Relationships>".to_string());
        let mut replacements: Vec<(usize, usize, String)> = Vec::new();
        let mut cursor = 0usize;
        loop {
            let para = find_element(&xml, cursor, "m", "oMathPara");
            let math = find_element(&xml, cursor, "m", "oMath");
            let (start, end) = match (para, math) {
                (Some(a), Some(b)) => if a.0 <= b.0 { a } else { b },
                (Some(a), None) => a,
                (None, Some(b)) => b,
                (None, None) => break,
            };
            let block = xml[start..end].to_string();
            cursor = end;
            let ast = match engine.omml_to_ast(&block) {
                Ok(ast) => ast,
                Err(error) => {
                    warnings.push(format!("skipped unreadable equation: {error}"));
                    continue;
                }
            };
            let request = EquationRequest {
                ast: Some(ast),
                source: "legacy-omml".to_string(),
                ..EquationRequest::default()
            };
            let built = build_equation(&engine, &request, DEFAULT_FONT_PT, DEFAULT_DPI, DEFAULT_COLOR)?;
            package.set(&format!("word/media/equation_{}.png", built.id), built.png.clone());
            let rel_id = add_relationship(
                &mut rels,
                RT_IMAGE,
                &format!("media/equation_{}.png", built.id),
            );
            docpr += 1;
            let run = crate::packages::docx_anchor_run(
                &ExportEquation { built: built.clone(), word_xml: None },
                &rel_id,
                docpr,
            );
            let range = enclosing_docx_run(&xml, start, end).unwrap_or((start, end));
            replacements.push((range.0, range.1, run));
            payloads.push(built.payload.clone());
            converted.push(json!({ "id": built.id, "latex": built.latex, "source": "legacy-omml" }));
        }
        xml = apply_replacements(&xml, replacements);
        package.set_str("word/document.xml", &xml);
        package.set_str("word/_rels/document.xml.rels", &rels);
        if !rels.contains("customXml/item1.xml") {
            let mut rels2 = package.get_str("word/_rels/document.xml.rels").unwrap_or_default();
            add_relationship(&mut rels2, RT_CUSTOM_XML, "../customXml/item1.xml");
            package.set_str("word/_rels/document.xml.rels", &rels2);
        }
    } else {
        let mut slide_names: Vec<String> = package
            .names()
            .into_iter()
            .filter(|name| {
                name.starts_with("ppt/slides/slide") && name.ends_with(".xml") && !name.contains("_rels")
            })
            .collect();
        slide_names.sort();
        for slide_name in slide_names {
            let Some(mut xml) = package.get_str(&slide_name) else { continue };
            let base = std::path::Path::new(&slide_name)
                .file_name()
                .and_then(|value| value.to_str())
                .unwrap_or("slide1.xml")
                .to_string();
            let rels_name = format!("ppt/slides/_rels/{base}.rels");
            let mut rels = package
                .get_str(&rels_name)
                .unwrap_or_else(|| "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\"></Relationships>".to_string());
            let mut replacements: Vec<(usize, usize, String)> = Vec::new();
            let mut cursor = 0usize;
            loop {
                let Some((start, end)) = find_element(&xml, cursor, "a14", "m") else { break };
                let block = xml[start..end].to_string();
                cursor = end;
                let ast = match engine.omml_to_ast(&block) {
                    Ok(ast) => ast,
                    Err(error) => {
                        warnings.push(format!("skipped unreadable equation: {error}"));
                        continue;
                    }
                };
                let request = EquationRequest {
                    ast: Some(ast),
                    source: "legacy-omml".to_string(),
                    ..EquationRequest::default()
                };
                let built = build_equation(&engine, &request, DEFAULT_FONT_PT, DEFAULT_DPI, DEFAULT_COLOR)?;
                package.set(&format!("ppt/media/equation_{}.png", built.id), built.png.clone());
                let rel_id = add_relationship(
                    &mut rels,
                    RT_IMAGE,
                    &format!("../media/equation_{}.png", built.id),
                );
                let shape_range = enclosing_pptx_shape(&xml, start, end).unwrap_or((start, end));
                let shape_text = &xml[shape_range.0..shape_range.1];
                let off = find_self_closing(shape_text, "<a:off").unwrap_or_else(|| "<a:off x=\"457200\" y=\"1828800\"/>".to_string());
                let ext = find_self_closing(shape_text, "<a:ext").unwrap_or_else(|| "<a:ext cx=\"1000000\" cy=\"500000\"/>".to_string());
                let x = xml_attr(&off, "x").and_then(|v| v.parse::<i64>().ok()).unwrap_or(457200);
                let y = xml_attr(&off, "y").and_then(|v| v.parse::<i64>().ok()).unwrap_or(1828800);
                let cx = xml_attr(&ext, "cx").and_then(|v| v.parse::<i64>().ok()).unwrap_or(1000000);
                let cy = xml_attr(&ext, "cy").and_then(|v| v.parse::<i64>().ok()).unwrap_or(500000);
                docpr += 1;
                let picture = pptx_picture_shape(
                    &ExportEquation { built: built.clone(), word_xml: None },
                    &rel_id,
                    docpr,
                    x,
                    y,
                    cx,
                    cy,
                );
                replacements.push((shape_range.0, shape_range.1, picture));
                payloads.push(built.payload.clone());
                converted.push(json!({ "id": built.id, "latex": built.latex, "source": "legacy-omml" }));
            }
            xml = apply_replacements(&xml, replacements);
            package.set_str(&slide_name, &xml);
            package.set_str(&rels_name, &rels);
        }
        let mut presentation_rels = package.get_str("ppt/_rels/presentation.xml.rels").unwrap_or_default();
        if !presentation_rels.contains("customXml/item1.xml") {
            add_relationship(&mut presentation_rels, RT_CUSTOM_XML, "../customXml/item1.xml");
            package.set_str("ppt/_rels/presentation.xml.rels", &presentation_rels);
        }
        if let Some(mut presentation) = package.get_str("ppt/presentation.xml") {
            if !presentation.contains("<p:custDataLst") {
                let rel_id = presentation_rels
                    .split("<Relationship ")
                    .find(|chunk| chunk.contains("customXml/item1.xml"))
                    .and_then(|chunk| xml_attr(chunk, "Id"))
                    .unwrap_or_else(|| "rId8".to_string());
                let cust = format!("<p:custDataLst><p:custData r:id=\"{rel_id}\"/></p:custDataLst>");
                if let Some(pos) = presentation.find("<p:defaultTextStyle") {
                    presentation.insert_str(pos, &cust);
                } else if let Some(pos) = presentation.rfind("</p:presentation>") {
                    presentation.insert_str(pos, &cust);
                }
                package.set_str("ppt/presentation.xml", &presentation);
            }
        }
    }

    if !converted.is_empty() {
        package.set_str("customXml/item1.xml", &store_xml(&payloads));
        package.set_str(
            "customXml/itemProps1.xml",
            &crate::packages::item_props_xml(),
        );
        package.set_str("customXml/_rels/item1.xml.rels", &crate::packages::item_rels_xml());
    }
    package.set_str("[Content_Types].xml", &content_types);
    let bytes = package.to_bytes()?;
    let out_path = out
        .map(str::to_string)
        .unwrap_or_else(|| default_out(input, "own"));
    if out_path != input {
        write_bytes(&out_path, &bytes)?;
    } else {
        write_bytes(&out_path, &bytes)?;
    }
    let validation = validate_package(&bytes, &format)?;
    let ok = validation.get("ok").and_then(Value::as_bool).unwrap_or(false);
    Ok(json!({
        "ok": ok,
        "action": "to-own",
        "input": input,
        "out": out_path,
        "format": format,
        "converted": converted.len(),
        "equations": converted,
        "warnings": warnings,
        "bytes": bytes.len(),
        "validation": validation,
    }))
}

fn find_self_closing(xml: &str, start: &str) -> Option<String> {
    let pos = xml.find(start)?;
    let end = xml[pos..].find("/>")? + pos + 2;
    Some(xml[pos..end].to_string())
}

/// Convert Formularly's own equation objects back to Word equations (OMML).
pub fn convert_to_word(input: &str, out: Option<&str>) -> CliResult<Value> {
    convert_to_word_selected(input, out, &[])
}

/// Convert the named Formularly equation objects back to Word equations
/// (OMML); an empty selection converts every own equation in the document.
pub fn convert_to_word_selected(input: &str, out: Option<&str>, ids: &[String]) -> CliResult<Value> {
    let selected: Option<&[String]> = if ids.is_empty() { None } else { Some(ids) };
    let (mut package, format) = read_package_file(input)?;
    if format != "docx" && format != "pptx" {
        return Err(CliError::usage(format!(
            "convert: {input} is a {format} file; only .docx and .pptx documents hold own equation objects"
        )));
    }
    let engine = Engine::new()?;
    let bytes = package.to_bytes()?;
    let report = formularly_ooxml::scan::scan_package(&bytes)
        .map_err(|error| CliError::failure(format!("scan: {error}")))?;
    let mut converted: Vec<Value> = Vec::new();
    let mut warnings: Vec<String> = Vec::new();
    let mut remaining_ids: Vec<String> = Vec::new();
    let mut replacements_by_part: std::collections::BTreeMap<String, Vec<(usize, usize, String)>> =
        std::collections::BTreeMap::new();
    let mut removals: Vec<String> = Vec::new();

    for own in &report.own {
        let Some(payload) = own.payload.clone() else {
            warnings.push(format!("{}: own object carries no readable payload", own.part));
            continue;
        };
        let id = own
            .eq_id
            .clone()
            .or_else(|| payload.get("id").and_then(Value::as_str).map(str::to_string))
            .unwrap_or_default();
        if let Some(wanted) = selected {
            if !wanted.iter().any(|value| value == &id) {
                continue;
            }
        }
        let ast = match ast_of(&engine, &payload) {
            Ok(ast) => ast,
            Err(error) => {
                warnings.push(format!("{id}: {error}"));
                if !id.is_empty() {
                    remaining_ids.push(id);
                }
                continue;
            }
        };
        let display = payload.get("kind").and_then(Value::as_str) != Some("inline");
        let omml = match engine.ast_to_omml(&ast, display) {
            Ok(omml) => omml,
            Err(error) => {
                warnings.push(format!("{id}: {error}"));
                if !id.is_empty() {
                    remaining_ids.push(id);
                }
                continue;
            }
        };
        let host_part = own.part.clone();
        let rels_part = if host_part == "word/document.xml" {
            "word/_rels/document.xml.rels".to_string()
        } else {
            let base = host_part.rsplit('/').next().unwrap_or("slide1.xml");
            format!("ppt/slides/_rels/{base}.rels")
        };
        let mut rels = package.get_str(&rels_part).unwrap_or_default();
        let embed_file = own
            .embedding_part
            .as_deref()
            .map(|part| part.rsplit('/').next().unwrap_or(part).to_string());
        let image_file = own
            .image_part
            .as_deref()
            .map(|part| part.rsplit('/').next().unwrap_or(part).to_string());
        let Some(embed_file) = embed_file else {
            warnings.push(format!("{id}: own object has no embedding"));
            if !id.is_empty() {
                remaining_ids.push(id);
            }
            continue;
        };
        let Some((rid, _)) = relationship_for_fragment(&rels, &format!("Target=\"{embed_file}\"")).or_else(|| {
            relationship_for_fragment(&rels, &format!("/{embed_file}"))
        }) else {
            warnings.push(format!("{id}: no relationship for {embed_file}"));
            if !id.is_empty() {
                remaining_ids.push(id);
            }
            continue;
        };
        let Some(mut xml) = package.get_str(&host_part) else {
            continue;
        };
        let needle = format!("r:id=\"{rid}\"");
        let Some(pos) = xml.find(&needle) else {
            warnings.push(format!("{id}: anchor for {embed_file} not found"));
            if !id.is_empty() {
                remaining_ids.push(id);
            }
            continue;
        };
        if format == "docx" {
            let Some((obj_start, obj_end)) = enclosing_element(&xml, pos, "<w:object", "</w:object>") else {
                warnings.push(format!("{id}: w:object anchor not found"));
                continue;
            };
            let Some((run_start, run_end)) = enclosing_docx_run(&xml, obj_start, obj_end) else {
                warnings.push(format!("{id}: run for the equation not found"));
                continue;
            };
            replacements_by_part.entry(host_part.clone()).or_default().push((run_start, run_end, omml));
        } else {
            let Some((frame_start, frame_end)) = enclosing_element(&xml, pos, "<p:graphicFrame", "</p:graphicFrame>") else {
                warnings.push(format!("{id}: graphicFrame anchor not found"));
                continue;
            };
            let frame = xml[frame_start..frame_end].to_string();
            let off = find_self_closing(&frame, "<a:off").unwrap_or_else(|| "<a:off x=\"457200\" y=\"1828800\"/>".to_string());
            let ext = find_self_closing(&frame, "<a:ext").unwrap_or_else(|| "<a:ext cx=\"1000000\" cy=\"500000\"/>".to_string());
            let shape = format!(
                "<p:sp><p:nvSpPr><p:cNvPr id=\"{shape_id}\" name=\"Formularly Equation {id}\"/><p:cNvSpPr txBox=\"1\"/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm>{off}{ext}</a:xfrm><a:prstGeom prst=\"rect\"><a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr/><a:lstStyle/><a:p><a14:m xmlns:a14=\"http://schemas.microsoft.com/office/drawing/2010/main\">{omml}</a14:m></a:p></p:txBody></p:sp>",
                shape_id = frame_start % 900 + 100,
            );
            replacements_by_part.entry(host_part.clone()).or_default().push((frame_start, frame_end, shape));
        }
        converted.push(json!({
            "id": id,
            "latex": payload.get("latex").cloned().unwrap_or(Value::Null),
            "omml": true
        }));
        // Drop the relationships and parts of the embedded object and picture.
        for file in [Some(embed_file.clone()), image_file.clone()].into_iter().flatten() {
            remove_relationship_target(&mut rels, &format!("Target=\"{file}\""));
            remove_relationship_target(&mut rels, &format!("/{file}"));
            removals.push(file);
        }
        package.set_str(&rels_part, &rels);
        let _ = &mut xml;
    }
    for (part, reps) in &replacements_by_part {
        if let Some(xml) = package.get_str(part) {
            let updated = apply_replacements(&xml, reps.clone());
            package.set_str(part, &updated);
        }
    }
    for file in &removals {
        let names = package.names();
        for name in names {
            if name.rsplit('/').next() == Some(file.as_str()) && !name.ends_with(".rels") {
                package.remove(&name);
            }
        }
    }
    // Legacy picture anchors (documents converted by an earlier release use a
    // drawing named after the equation and the customXml store).
    for payload in read_store(&package) {
        let id = payload.get("id").and_then(Value::as_str).unwrap_or("").to_string();
        if id.is_empty()
            || converted.iter().any(|item| item.get("id").and_then(Value::as_str) == Some(id.as_str()))
        {
            continue;
        }
        if let Some(wanted) = selected {
            if !wanted.iter().any(|value| value == &id) {
                continue;
            }
        }
        let ast = match ast_of(&engine, &payload) {
            Ok(ast) => ast,
            Err(error) => {
                warnings.push(format!("{id}: {error}"));
                continue;
            }
        };
        let display = payload.get("kind").and_then(Value::as_str) != Some("inline");
        let omml = match engine.ast_to_omml(&ast, display) {
            Ok(omml) => omml,
            Err(error) => {
                warnings.push(format!("{id}: {error}"));
                continue;
            }
        };
        let needle = format!("descr=\"Formularly equation {id}\"");
        if format == "docx" {
            let mut done = false;
            if let Some(mut xml) = package.get_str("word/document.xml") {
                if let Some(pos) = xml.find(&needle) {
                    if let Some((run_start, run_end)) = enclosing_docx_run(&xml, pos, pos + needle.len()) {
                        xml.replace_range(run_start..run_end, &omml);
                        package.set_str("word/document.xml", &xml);
                        let mut rels = package.get_str("word/_rels/document.xml.rels").unwrap_or_default();
                        remove_relationship_target(&mut rels, &format!("equation_{id}.png"));
                        package.set_str("word/_rels/document.xml.rels", &rels);
                        package.remove(&format!("word/media/equation_{id}.png"));
                        done = true;
                    }
                }
            }
            if done {
                converted.push(json!({ "id": id, "latex": payload.get("latex").cloned().unwrap_or(Value::Null), "omml": true }));
            }
        } else {
            let mut slide_names: Vec<String> = package
                .names()
                .into_iter()
                .filter(|name| name.starts_with("ppt/slides/slide") && name.ends_with(".xml") && !name.contains("_rels"))
                .collect();
            slide_names.sort();
            for slide_name in slide_names {
                let Some(mut xml) = package.get_str(&slide_name) else { continue };
                let Some(pos) = xml.find(&needle) else { continue };
                let Some((pic_start, pic_end)) = enclosing_pptx_picture(&xml, pos) else { continue };
                let picture = xml[pic_start..pic_end].to_string();
                let off = find_self_closing(&picture, "<a:off").unwrap_or_else(|| "<a:off x=\"457200\" y=\"1828800\"/>".to_string());
                let ext = find_self_closing(&picture, "<a:ext").unwrap_or_else(|| "<a:ext cx=\"1000000\" cy=\"500000\"/>".to_string());
                let shape = format!(
                    "<p:sp><p:nvSpPr><p:cNvPr id=\"{shape_id}\" name=\"Formularly Equation {id}\"/><p:cNvSpPr txBox=\"1\"/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm>{off}{ext}</a:xfrm><a:prstGeom prst=\"rect\"><a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr/><a:lstStyle/><a:p><a14:m xmlns:a14=\"http://schemas.microsoft.com/office/drawing/2010/main\">{omml}</a14:m></a:p></p:txBody></p:sp>",
                    shape_id = pic_start % 900 + 100,
                );
                xml.replace_range(pic_start..pic_end, &shape);
                package.set_str(&slide_name, &xml);
                let base = slide_name.rsplit('/').next().unwrap_or("slide1.xml");
                let rels_name = format!("ppt/slides/_rels/{base}.rels");
                let mut rels = package.get_str(&rels_name).unwrap_or_default();
                remove_relationship_target(&mut rels, &format!("equation_{id}.png"));
                package.set_str(&rels_name, &rels);
                package.remove(&format!("ppt/media/equation_{id}.png"));
                converted.push(json!({ "id": id, "latex": payload.get("latex").cloned().unwrap_or(Value::Null), "omml": true }));
                break;
            }
        }
    }

    // Update or remove the customXml store records for converted equations.
    if let Some(store_part) = find_store_part(&package) {
        let records: Vec<Value> = read_store(&package)
            .into_iter()
            .filter(|payload| {
                let id = payload.get("id").and_then(Value::as_str).unwrap_or("");
                !converted.iter().any(|item| item.get("id").and_then(Value::as_str) == Some(id))
            })
            .collect();
        package.set_str(&store_part, &store_xml(&records));
    }
    let missing: Vec<String> = match selected {
        Some(wanted) => wanted
            .iter()
            .filter(|id| {
                !converted
                    .iter()
                    .any(|item| item.get("id").and_then(Value::as_str) == Some(id.as_str()))
            })
            .cloned()
            .collect(),
        None => Vec::new(),
    };
    let bytes = package.to_bytes()?;
    let out_path = out
        .map(str::to_string)
        .unwrap_or_else(|| default_out(input, "word"));
    write_bytes(&out_path, &bytes)?;
    let validation = validate_package(&bytes, &format)?;
    let ok = validation.get("ok").and_then(Value::as_bool).unwrap_or(false)
        && warnings.is_empty()
        && missing.is_empty();
    Ok(json!({
        "ok": ok,
        "action": "to-word",
        "input": input,
        "out": out_path,
        "format": format,
        "converted": converted.len(),
        "equations": converted,
        "missing": missing,
        "warnings": warnings,
        "bytes": bytes.len(),
        "validation": validation,
    }))
}

fn ast_of(engine: &Engine, payload: &Value) -> CliResult<Value> {
    if let Some(ast) = payload.get("ast") {
        if ast.is_object() && (ast.get("children").is_some() || ast.get("type").and_then(Value::as_str) == Some("math")) {
            return Ok(ast.clone());
        }
    }
    if let Some(latex) = payload.get("latex").and_then(Value::as_str) {
        return engine.parse_latex(latex);
    }
    Err(CliError::failure("stored equation has neither an AST nor LaTeX"))
}

pub fn run(args: &[String]) -> CliResult<i32> {
    if wants_help(args) {
        print!("{CONVERT_HELP}");
        return Ok(0);
    }
    let mut reader = ArgReader::new("convert", args);
    let out = reader.value(&["--out", "-o"])?;
    let anchor = reader.value(&["--anchor"])?.unwrap_or_else(|| "drawing".to_string());
    let ids = reader.values(&["--id", "--eq-id"])?;
    let as_json = reader.flag(&["--json"])?;
    let positionals = reader.positionals()?;
    reader.finish()?;
    let (action, input) = match positionals.as_slice() {
        [] => return Err(CliError::usage("convert: provide an input document")),
        [only] if matches!(
            only.as_str(),
            "to-own" | "to-own-equations" | "to-word" | "to-word-equations"
        ) => {
            return Err(CliError::usage(format!("convert: provide an input document for {only}")));
        }
        [only] => ("to-own", only.as_str()),
        [action, input] => (action.as_str(), input.as_str()),
        [_, _, extra, ..] => {
            return Err(CliError::usage(format!("convert: unexpected argument: {extra}")))
        }
    };
    if !matches!(anchor.as_str(), "drawing" | "object") {
        return Err(CliError::usage(format!(
            "convert: --anchor must be drawing or object, got {anchor:?}"
        )));
    }
    let result = match action {
        "to-own" | "to-own-equations" => convert_to_own(input, out.as_deref(), &anchor)?,
        "to-word" | "to-word-equations" => convert_to_word_selected(input, out.as_deref(), &ids)?,
        other => {
            return Err(CliError::usage(format!(
                "convert: unknown action: {other} (expected to-own or to-word)"
            )))
        }
    };
    let ok = result.get("ok").and_then(Value::as_bool).unwrap_or(false);
    let _ = as_json;
    println!(
        "{}",
        serde_json::to_string_pretty(&result).unwrap_or_else(|_| "{}".to_string())
    );
    Ok(if ok { 0 } else { 1 })
}

/// Parse a customXml store file and return its payloads (used by inspect).
pub fn store_payloads(package: &Package) -> Vec<Value> {
    if let Some(part) = find_store_part(package) {
        if let Some(text) = package.get_str(&part) {
            return parse_store(&text);
        }
    }
    Vec::new()
}
