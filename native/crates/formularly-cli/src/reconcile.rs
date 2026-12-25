//! `formularly reconcile` and `formularly to-word-equations`.
//!
//! `reconcile` compares the payload records in the package customXml equation
//! store with the live equation objects: Word `w:object` OLE frames,
//! PowerPoint `p:graphicFrame` OLE frames and the picture-payload anchors
//! written by earlier versions.  Missing or outdated store records are rebuilt
//! from the object payload, pictures whose metadata or measurements disagree
//! with the stored payload are redrawn at the stored metrics, anchor geometry
//! is set from those metrics, and store records without an equation object in
//! the document are reported (and removed with `--prune`).
//!
//! `to-word-equations` converts the named Formularly equation objects back to
//! Word equations through the same conversion path as `formularly convert
//! to-word`, leaving every other equation untouched.

use std::collections::{BTreeMap, BTreeSet};

use crate::args::{wants_help, ArgReader, CliError, CliResult};
use crate::convert::convert_to_word_selected;
use crate::engine::{Engine, DEFAULT_COLOR, DEFAULT_DPI, DEFAULT_FONT_PT};
use crate::packages::{
    add_relationship, ensure_override_content_type, find_element, find_store_part,
    read_package_file, read_store, store_xml, validate_package, xml_attr, Package,
    CT_CUSTOM_XML_PROPS, RT_CUSTOM_XML,
};
use crate::payload::canonical_json;
use formularly_ooxml::docx::{replace_equation_in_place, EquationPicture, OwnEquation, PictureFormat};
use formularly_ooxml::object::{alt_text_for, is_numbered, round_half_up, RenderMetrics};
use formularly_ooxml::pptx::{
    Picture as PptxPicture, PictureFormat as PptxFormat, PptxDeck, PptxEquation,
};
use formularly_ooxml::scan::{
    extract_png_payload, extract_svg_payload, find_eq_id, scan_package, ScanReport,
};
use formularly_ooxml::xml::format_pt;
use formularly_picture::{render_picture, PictureOptions};
use serde_json::{json, Value};

pub const RECONCILE_HELP: &str = "\
Check and repair the equation records in a Word or PowerPoint document.

Usage:
  formularly reconcile <file.docx|pptx> [--out FILE] [--prune] [--no-fix] [--json]

Stored equation payloads in customXml are compared with the live equation
objects (and with picture payloads written by earlier versions).  Missing or
outdated store records are rebuilt from the object payload, pictures whose
payload or measurements disagree with the object are redrawn at the stored
metrics, and anchor geometry is set from the payload metrics.

Options:
  --out FILE   write the reconciled document to FILE (default: replace the input when repairs are made)
  --prune      remove store records that have no equation object in the document
  --no-fix     report the differences without changing the document
  --json       print the result as JSON
";

pub const TO_WORD_EQUATIONS_HELP: &str = "\
Convert one Formularly equation object to a Word equation (OMML).

Usage:
  formularly to-word-equations <file.docx|pptx> --id eq_… [--out FILE] [--json]

Only the named equation changes; every other equation keeps its Formularly
object and payload unchanged.

Options:
  --id ID       equation identifier to convert (may be repeated)
  --out FILE    output file (default: <name>.word.<ext>)
  --json        print the result as JSON
";

/// One live equation anchor found in the document.
#[derive(Debug, Clone)]
struct Anchor {
    id: Option<String>,
    part: String,
    /// `object` (Word), `oleObj` (PowerPoint) or `picture` (earlier writer).
    anchor: String,
    /// Where the authoritative payload was read from: `ole`, `png` or `svg`.
    source: Option<String>,
    payload: Option<Value>,
    payload_valid: bool,
    issues: Vec<String>,
    image_part: Option<String>,
    rel_id: Option<String>,
    numbered: bool,
}

/// State of a picture part against the payload's render metrics.
#[derive(Debug, Clone)]
enum PictureState {
    Current,
    Missing(String),
    Stale(String),
}

/// Collect every live equation anchor in document order: OLE objects from the
/// package scan followed by picture-payload anchors.
fn collect_anchors(package: &Package, scan: &ScanReport, format: &str) -> Vec<Anchor> {
    let mut anchors: Vec<Anchor> = Vec::new();
    for own in &scan.own {
        let carrier = own.payload_carrier.clone();
        let from_object = matches!(carrier.as_deref(), Some("ole") | Some("png") | Some("svg"));
        let mut issues = own.payload_issues.clone();
        let payload = if from_object { own.payload.clone() } else { None };
        if payload.is_none() && own.payload.is_some() {
            issues.push("the equation object has no payload in its own stream".to_string());
        }
        anchors.push(Anchor {
            id: own.eq_id.clone(),
            part: own.part.clone(),
            anchor: own.anchor.clone(),
            source: if from_object { carrier } else { None },
            payload,
            payload_valid: own.payload_valid && from_object,
            issues,
            image_part: own.image_part.clone(),
            rel_id: own.rel_id.clone(),
            numbered: own.numbered,
        });
    }
    anchors.extend(legacy_picture_anchors(package, format));
    anchors
}

/// Picture anchors written by earlier versions: a drawing or picture shape
/// named for the equation whose image carries the payload metadata.
fn legacy_picture_anchors(package: &Package, format: &str) -> Vec<Anchor> {
    let mut out = Vec::new();
    if format == "docx" {
        let Some(xml) = package.get_str("word/document.xml") else {
            return out;
        };
        let rels = package
            .get_str("word/_rels/document.xml.rels")
            .unwrap_or_default();
        let mut cursor = 0usize;
        while let Some((start, end)) = find_element(&xml, cursor, "w", "drawing") {
            cursor = end;
            let block = &xml[start..end];
            if block.contains("<w:object") || block.contains("o:OLEObject") {
                continue;
            }
            let Some((name, descr)) = legacy_identity(block) else {
                continue;
            };
            let id = find_eq_id(&descr).or_else(|| find_eq_id(&name));
            let rid = first_tag(block, "a:blip").and_then(|tag| xml_attr(&tag, "r:embed"));
            let image_part = rid
                .as_deref()
                .and_then(|rid| rel_target(&rels, rid, "word/document.xml"));
            let payload = image_part
                .as_deref()
                .and_then(|part| package.get(part).and_then(|bytes| picture_payload(part, bytes)));
            let source = payload
                .as_ref()
                .map(|_| picture_source(image_part.as_deref().unwrap_or("")));
            out.push(Anchor {
                id,
                part: "word/document.xml".to_string(),
                anchor: "picture".to_string(),
                source,
                payload,
                payload_valid: true,
                issues: Vec::new(),
                image_part,
                rel_id: rid,
                numbered: false,
            });
        }
    } else {
        let mut slide_names: Vec<String> = package
            .names()
            .into_iter()
            .filter(|name| {
                name.starts_with("ppt/slides/slide")
                    && name.ends_with(".xml")
                    && !name.contains("_rels")
            })
            .collect();
        slide_names.sort();
        for slide_name in slide_names {
            let Some(xml) = package.get_str(&slide_name) else {
                continue;
            };
            let rels = package
                .get_str(&rels_part_for(&slide_name))
                .unwrap_or_default();
            let mut cursor = 0usize;
            while let Some((start, end)) = find_element(&xml, cursor, "p", "pic") {
                cursor = end;
                let block = &xml[start..end];
                let Some((name, descr)) = legacy_identity(block) else {
                    continue;
                };
                let Some(id) = find_eq_id(&descr).or_else(|| find_eq_id(&name)) else {
                    continue;
                };
                let rid = first_tag(block, "a:blip").and_then(|tag| xml_attr(&tag, "r:embed"));
                let image_part = rid
                    .as_deref()
                    .and_then(|rid| rel_target(&rels, rid, &slide_name));
                let payload = image_part
                    .as_deref()
                    .and_then(|part| package.get(part).and_then(|bytes| picture_payload(part, bytes)));
                let source = payload
                    .as_ref()
                    .map(|_| picture_source(image_part.as_deref().unwrap_or("")));
                out.push(Anchor {
                    id: Some(id),
                    part: slide_name.clone(),
                    anchor: "picture".to_string(),
                    source,
                    payload,
                    payload_valid: true,
                    issues: Vec::new(),
                    image_part,
                    rel_id: rid,
                    numbered: false,
                });
            }
        }
    }
    out
}

/// Name and description of a Formularly picture anchor in a drawing block.
fn legacy_identity(block: &str) -> Option<(String, String)> {
    let cnv = first_tag(block, "wp:docPr")
        .or_else(|| first_tag(block, "p:cNvPr"))
        .or_else(|| first_tag(block, "pic:cNvPr"))?;
    let name = xml_attr(&cnv, "name").unwrap_or_default();
    let descr = xml_attr(&cnv, "descr").unwrap_or_default();
    let named = name.starts_with("Formularly Equation ") || name.starts_with("Formularly equation ");
    let described = descr.contains("Formularly equation ") || descr.contains("Formularly Equation ");
    if !named && !described {
        return None;
    }
    Some((name, descr))
}

fn picture_source(part: &str) -> String {
    if part.to_ascii_lowercase().ends_with(".svg") {
        "svg".to_string()
    } else {
        "png".to_string()
    }
}

fn picture_payload(part: &str, bytes: &[u8]) -> Option<Value> {
    let lower = part.to_ascii_lowercase();
    if bytes.starts_with(b"\x89PNG") || lower.ends_with(".png") {
        crate::payload::png_payload(bytes).or_else(|| extract_png_payload(bytes))
    } else if lower.ends_with(".svg") || bytes.starts_with(b"<svg") || bytes.starts_with(b"<?xml") {
        extract_svg_payload(bytes)
    } else {
        None
    }
}

/// Reconcile one document and return the JSON report.
pub fn reconcile_document(input: &str, out: Option<&str>, prune: bool, fix: bool) -> CliResult<Value> {
    let (mut package, format) = read_package_file(input)?;
    if format != "docx" && format != "pptx" {
        return Err(CliError::usage(format!(
            "reconcile: {input} is a {format} file; only .docx and .pptx documents are supported"
        )));
    }
    let original_bytes = std::fs::read(input)
        .map_err(|error| CliError::failure(format!("cannot read {input}: {error}")))?;
    let scan = scan_package(&original_bytes)
        .map_err(|error| CliError::failure(format!("scan: {error}")))?;
    let original_store = read_store(&package);
    let mut store: BTreeMap<String, Value> = BTreeMap::new();
    for payload in &original_store {
        if let Some(id) = payload.get("id").and_then(Value::as_str) {
            store.insert(id.to_string(), payload.clone());
        }
    }
    let store_part_before = find_store_part(&package);
    let anchors = collect_anchors(&package, &scan, &format);

    let mut actions: Vec<Value> = Vec::new();
    let mut issues: Vec<Value> = Vec::new();
    let mut orphans: Vec<String> = Vec::new();
    let mut orphans_removed: Vec<String> = Vec::new();
    let mut anchored_ids: BTreeSet<String> = BTreeSet::new();
    let mut seen_ids: BTreeSet<String> = BTreeSet::new();
    let mut engine: Option<Engine> = None;

    for anchor in &anchors {
        let Some(id) = anchor.id.clone() else {
            issues.push(json!({
                "id": Value::Null,
                "issue": "unidentified_anchor",
                "part": anchor.part,
                "anchor": anchor.anchor,
            }));
            continue;
        };
        anchored_ids.insert(id.clone());
        if !seen_ids.insert(id.clone()) {
            issues.push(json!({
                "id": id,
                "issue": "duplicate_id",
                "part": anchor.part,
            }));
            continue;
        }
        let Some(payload) = anchor.payload.clone() else {
            for issue in &anchor.issues {
                issues.push(json!({
                    "id": id,
                    "issue": "missing_payload",
                    "detail": issue,
                    "part": anchor.part,
                    "anchor": anchor.anchor,
                }));
            }
            if anchor.issues.is_empty() {
                issues.push(json!({
                    "id": id,
                    "issue": "missing_payload",
                    "part": anchor.part,
                    "anchor": anchor.anchor,
                }));
            }
            continue;
        };
        let report = formularly_core::model::validate_payload(&payload, false, None);
        if !anchor.payload_valid || !report.ok() {
            if anchor.issues.is_empty() {
                for error in &report.errors {
                    issues.push(json!({
                        "id": id,
                        "issue": "payload",
                        "detail": format!("{}: {}", error.code, error.message),
                        "part": anchor.part,
                    }));
                }
                if report.errors.is_empty() {
                    issues.push(json!({
                        "id": id,
                        "issue": "payload",
                        "detail": "the stored payload is not valid",
                        "part": anchor.part,
                    }));
                }
            } else {
                for issue in &anchor.issues {
                    issues.push(json!({
                        "id": id,
                        "issue": "payload",
                        "detail": issue,
                        "part": anchor.part,
                    }));
                }
            }
            continue;
        }
        let payload_json = canonical_json(&payload);

        // Store record: the equation object's own payload is authoritative.
        let source = anchor
            .source
            .clone()
            .unwrap_or_else(|| "object".to_string());
        match store.get(&id) {
            None => {
                store.insert(id.clone(), payload.clone());
                actions.push(json!({
                    "id": id,
                    "action": "store_added",
                    "detail": source,
                }));
            }
            Some(existing) => {
                if canonical_json(existing) != payload_json {
                    store.insert(id.clone(), payload.clone());
                    actions.push(json!({
                        "id": id,
                        "action": "store_updated",
                        "detail": source,
                    }));
                }
            }
        }

        let Some((width_pt, height_pt, depth_pt, metrics)) = render_facts(&payload) else {
            issues.push(json!({
                "id": id,
                "issue": "payload",
                "detail": "the payload has no render measurements",
                "part": anchor.part,
            }));
            continue;
        };
        if anchor.anchor == "picture" {
            let geometry_ok = legacy_geometry_matches(&package, &format, &id, &metrics).unwrap_or(false);
            if !geometry_ok {
                actions.push(json!({
                    "id": id,
                    "action": "geometry_updated",
                    "detail": "anchor",
                }));
                if fix {
                    if let Err(error) = patch_legacy_geometry(&mut package, &format, anchor, &id, &metrics) {
                        actions.pop();
                        issues.push(json!({
                            "id": id,
                            "issue": "repair_failed",
                            "detail": error.to_string(),
                            "part": anchor.part,
                        }));
                    }
                }
            }
            continue;
        }

        let picture_state = describe_picture(
            &package,
            anchor.image_part.as_deref(),
            &payload_json,
            width_pt,
            height_pt,
            depth_pt,
        );
        let geometry_ok = if format == "docx" {
            anchor
                .rel_id
                .as_deref()
                .and_then(|rel_id| {
                    package.get_str(&anchor.part).and_then(|xml| {
                        docx_geometry_matches(&xml, rel_id, width_pt, height_pt, &metrics)
                    })
                })
                .unwrap_or(false)
        } else {
            pptx_geometry_matches(&package, &anchor.part, &id, &metrics).unwrap_or(false)
        };
        let rewrite_picture = !matches!(picture_state, PictureState::Current);
        if !rewrite_picture && geometry_ok {
            continue;
        }
        if rewrite_picture {
            let detail = match &picture_state {
                PictureState::Missing(reason) | PictureState::Stale(reason) => reason.clone(),
                PictureState::Current => String::new(),
            };
            actions.push(json!({
                "id": id,
                "action": "picture_rewritten",
                "detail": detail,
            }));
        } else {
            actions.push(json!({
                "id": id,
                "action": "geometry_updated",
                "detail": "anchor",
            }));
        }
        if fix {
            let result = fix_ole_anchor(
                &mut package,
                &format,
                anchor,
                &id,
                &payload,
                &payload_json,
                width_pt,
                height_pt,
                depth_pt,
                &metrics,
                rewrite_picture,
                &mut engine,
                anchor.numbered,
            );
            if let Err(error) = result {
                let action_name = actions
                    .last()
                    .and_then(|value| value.get("action"))
                    .and_then(Value::as_str)
                    .unwrap_or("repair")
                    .to_string();
                actions.pop();
                issues.push(json!({
                    "id": id,
                    "issue": "repair_failed",
                    "action": action_name,
                    "detail": error.to_string(),
                    "part": anchor.part,
                }));
            }
        }
    }

    // Store records without a live anchor in the document.
    let mut original_ids: BTreeSet<String> = BTreeSet::new();
    for payload in &original_store {
        if let Some(id) = payload.get("id").and_then(Value::as_str) {
            original_ids.insert(id.to_string());
        }
    }
    for id in original_ids {
        if anchored_ids.contains(&id) {
            continue;
        }
        if prune {
            orphans_removed.push(id.clone());
            actions.push(json!({ "id": id, "action": "orphan_removed" }));
            store.remove(&id);
        } else if store.contains_key(&id) {
            orphans.push(id);
        }
    }

    let original_map: BTreeMap<String, String> = original_store
        .iter()
        .filter_map(|payload| {
            payload
                .get("id")
                .and_then(Value::as_str)
                .map(|id| (id.to_string(), canonical_json(payload)))
        })
        .collect();
    let final_map: BTreeMap<String, String> = store
        .iter()
        .map(|(id, payload)| (id.clone(), canonical_json(payload)))
        .collect();
    let store_dirty =
        original_map != final_map || (store_part_before.is_none() && !store.is_empty());
    let mut created_store = false;
    let mut store_part = store_part_before.clone();
    if store_dirty && fix {
        let payloads: Vec<Value> = store.values().cloned().collect();
        let written = write_store_into_package(&mut package, &format, &payloads)?;
        created_store = written.1;
        store_part = Some(written.0);
    }

    let final_bytes = if fix {
        package.to_bytes()?
    } else {
        original_bytes.clone()
    };
    let validation = validate_package(&final_bytes, &format)?;
    let validation_ok = validation
        .get("ok")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    let content_changed = actions.iter().any(|action| {
        matches!(
            action.get("action").and_then(Value::as_str),
            Some("store_added") | Some("store_updated") | Some("picture_rewritten") | Some("orphan_removed")
        )
    });
    let changed = fix && !actions.is_empty();
    let ok = issues.is_empty() && validation_ok && (fix || actions.is_empty());
    let out_path = out.map(str::to_string).unwrap_or_else(|| input.to_string());
    let mut wrote = false;
    if fix && (changed || out.is_some()) {
        write_bytes(&out_path, &final_bytes)?;
        wrote = true;
    }
    Ok(json!({
        "ok": ok,
        "file": input,
        "out": if wrote { Value::String(out_path) } else { Value::Null },
        "format": format,
        "applied": fix,
        "changed": changed,
        "content_changed": content_changed && fix,
        "equations": anchors.len(),
        "actions": actions,
        "orphans": orphans,
        "orphans_removed": orphans_removed,
        "issues": issues,
        "store": {
            "part": store_part,
            "created": created_store,
            "records": store.len(),
        },
        "validation": validation,
    }))
}

#[allow(clippy::too_many_arguments)]
fn fix_ole_anchor(
    package: &mut Package,
    format: &str,
    anchor: &Anchor,
    id: &str,
    payload: &Value,
    payload_json: &str,
    width_pt: f64,
    height_pt: f64,
    depth_pt: f64,
    metrics: &RenderMetrics,
    rewrite_picture: bool,
    engine: &mut Option<Engine>,
    numbered: bool,
) -> CliResult<()> {
    let existing_bytes: Option<Vec<u8>> = anchor
        .image_part
        .as_deref()
        .and_then(|part| package.get(part))
        .map(|bytes| bytes.to_vec());
    let rendered = if rewrite_picture {
        if engine.is_none() {
            *engine = Some(Engine::new()?);
        }
        Some(render_picture_for_payload(
            engine.as_ref().expect("engine"),
            payload,
            payload_json,
        )?)
    } else {
        None
    };
    if format == "docx" {
        let bytes = package.to_bytes()?;
        let picture = match &rendered {
            Some(rendered) => EquationPicture::emf(rendered.emf.clone()),
            None => match &existing_bytes {
                Some(existing) => EquationPicture::sniff(existing.clone())
                    .map_err(|error| CliError::failure(format!("picture: {error}")))?,
                None => return Err(CliError::failure("the equation has no picture to keep")),
            },
        };
        let updated = OwnEquation::from_json(payload_json, picture)
            .ok()
            .and_then(|equation| replace_equation_in_place(&bytes, &equation).ok());
        if let Some(updated_bytes) = updated {
            *package = Package::from_bytes(&updated_bytes)?;
            return Ok(());
        }
        patch_docx_anchor(
            package,
            anchor,
            id,
            payload,
            width_pt,
            height_pt,
            metrics,
            rendered.as_ref(),
        )?;
        return Ok(());
    }
    let bytes = package.to_bytes()?;
    let mut deck =
        PptxDeck::open(&bytes).map_err(|error| CliError::failure(format!("presentation: {error}")))?;
    let existing_numbered = deck
        .find_equations()
        .map(|list| list.iter().any(|entry| entry.id == id && entry.number_text.is_some()))
        .unwrap_or(false);
    let is_numbered = existing_numbered || numbered || is_numbered(payload);
    let picture = match &rendered {
        Some(rendered) => PptxPicture::new(PptxFormat::Emf, rendered.emf.clone()),
        None => match &existing_bytes {
            Some(existing) => PptxPicture::new(pptx_format_of(existing), existing.clone()),
            None => return Err(CliError::failure("the equation has no picture to keep")),
        },
    };
    let latex = payload
        .get("latex")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_string();
    let mut updated = PptxEquation::new(id, latex, payload_json, picture, width_pt, height_pt, depth_pt);
    if is_numbered {
        updated = updated.numbered();
    }
    match deck.update_equation(id, updated) {
        Ok(_) => {
            let saved = deck
                .save()
                .map_err(|error| CliError::failure(format!("presentation: {error}")))?;
            *package = Package::from_bytes(&saved)?;
            Ok(())
        }
        Err(error) => {
            if let (Some(part), Some(rendered)) = (anchor.image_part.as_deref(), &rendered) {
                let lower = part.to_ascii_lowercase();
                if lower.ends_with(".emf") || lower.ends_with(".wmf") {
                    let bytes = if lower.ends_with(".wmf") {
                        rendered.wmf.clone()
                    } else {
                        rendered.emf.clone()
                    };
                    package.set(part, bytes);
                }
            }
            if patch_pptx_frame_geometry(package, &anchor.part, id, metrics)? {
                Ok(())
            } else {
                Err(CliError::failure(format!(
                    "the equation frame could not be updated: {error}"
                )))
            }
        }
    }
}

fn render_picture_for_payload(
    engine: &Engine,
    payload: &Value,
    payload_json: &str,
) -> CliResult<formularly_picture::EnginePicture> {
    let ast = payload
        .get("ast")
        .filter(|value| value.is_object())
        .ok_or_else(|| CliError::failure("the stored equation has no AST"))?;
    let style = payload.get("style");
    let render = payload.get("render");
    let font_pt = style
        .and_then(|value| value.get("size_pt"))
        .and_then(Value::as_f64)
        .or_else(|| {
            render
                .and_then(|value| value.get("font_size_pt"))
                .and_then(Value::as_f64)
        })
        .unwrap_or(DEFAULT_FONT_PT);
    let dpi = render
        .and_then(|value| value.get("dpi"))
        .and_then(Value::as_u64)
        .filter(|dpi| *dpi > 0)
        .unwrap_or(DEFAULT_DPI as u64) as u32;
    let color = style
        .and_then(|value| value.get("color"))
        .and_then(Value::as_str)
        .unwrap_or(DEFAULT_COLOR);
    let options = PictureOptions {
        font_size_pt: font_pt,
        dpi: dpi as f64,
        color: color.to_string(),
        payload: Some(payload_json.to_string()),
        sizes: None,
        spacing: None,
    };
    render_picture(engine.inner(), ast, &options)
        .map_err(|error| CliError::failure(format!("picture: {error}")))
}

fn pptx_format_of(bytes: &[u8]) -> PptxFormat {
    match PictureFormat::sniff(bytes) {
        Some(PictureFormat::Emf) => PptxFormat::Emf,
        Some(PictureFormat::Wmf) => PptxFormat::Wmf,
        _ => PptxFormat::Png,
    }
}

fn render_facts(payload: &Value) -> Option<(f64, f64, f64, RenderMetrics)> {
    let render = payload.get("render")?;
    let width_pt = render.get("width_pt")?.as_f64()?;
    let height_pt = render.get("height_pt")?.as_f64()?;
    let depth_pt = render
        .get("depth_pt")
        .or_else(|| render.get("baseline_pt"))?
        .as_f64()?;
    let metrics = RenderMetrics::from_payload(payload).ok()?;
    Some((width_pt, height_pt, depth_pt, metrics))
}

fn payload_matches(text: &str, payload_json: &str) -> bool {
    let trimmed = text.trim();
    if trimmed == payload_json {
        return true;
    }
    serde_json::from_str::<Value>(trimmed)
        .map(|value| canonical_json(&value) == payload_json)
        .unwrap_or(false)
}

fn describe_picture(
    package: &Package,
    image_part: Option<&str>,
    payload_json: &str,
    width_pt: f64,
    height_pt: f64,
    depth_pt: f64,
) -> PictureState {
    let Some(part) = image_part else {
        return PictureState::Missing("no picture part is referenced".to_string());
    };
    let Some(bytes) = package.get(part) else {
        return PictureState::Missing(format!("picture part {part} is missing"));
    };
    let expected_baseline = round_half_up(depth_pt * 16.0);
    match PictureFormat::sniff(bytes) {
        Some(PictureFormat::Emf) => {
            let Ok(emf) = formularly_picture::EmfFile::parse(bytes) else {
                return PictureState::Stale("the EMF picture cannot be read".to_string());
            };
            let width = (emf.header.bounds[2] - emf.header.bounds[0]) as f64 / 32.0;
            let height = (emf.header.bounds[3] - emf.header.bounds[1]) as f64 / 32.0;
            if (width - width_pt).abs() > 0.1 || (height - height_pt).abs() > 0.1 {
                return PictureState::Stale(format!(
                    "picture size {width:.2}x{height:.2} pt differs from the stored {width_pt:.2}x{height_pt:.2} pt"
                ));
            }
            match emf.formularly_comment() {
                Ok(Some(comment)) => {
                    let text = String::from_utf8_lossy(&comment.payload).to_string();
                    if !payload_matches(&text, payload_json) {
                        return PictureState::Stale(
                            "picture payload differs from the equation object payload".to_string(),
                        );
                    }
                    if (comment.baseline_16ths as i64 - expected_baseline).abs() > 1 {
                        return PictureState::Stale(
                            "picture baseline differs from the stored render metrics".to_string(),
                        );
                    }
                    PictureState::Current
                }
                _ => PictureState::Stale("the EMF picture has no Formularly comment".to_string()),
            }
        }
        Some(PictureFormat::Wmf) => {
            let Ok(wmf) = formularly_picture::WmfFile::parse(bytes) else {
                return PictureState::Stale("the WMF picture cannot be read".to_string());
            };
            let Some(placeable) = &wmf.placeable else {
                return PictureState::Stale("the WMF picture has no placeable header".to_string());
            };
            let units = placeable.units_per_pt().max(1) as f64;
            let width = (placeable.right - placeable.left) as f64 / units;
            let height = (placeable.bottom - placeable.top) as f64 / units;
            if (width - width_pt).abs() > 0.1 || (height - height_pt).abs() > 0.1 {
                return PictureState::Stale(format!(
                    "picture size {width:.2}x{height:.2} pt differs from the stored {width_pt:.2}x{height_pt:.2} pt"
                ));
            }
            match wmf.formularly_comment() {
                Ok(Some(comment)) => {
                    let text = String::from_utf8_lossy(&comment.payload).to_string();
                    if !payload_matches(&text, payload_json) {
                        return PictureState::Stale(
                            "picture payload differs from the equation object payload".to_string(),
                        );
                    }
                    if (comment.baseline_16ths as i64 - expected_baseline).abs() > 1 {
                        return PictureState::Stale(
                            "picture baseline differs from the stored render metrics".to_string(),
                        );
                    }
                    PictureState::Current
                }
                _ => PictureState::Stale("the WMF picture has no Formularly comment".to_string()),
            }
        }
        Some(PictureFormat::Png) => {
            let Some(payload) =
                crate::payload::png_payload(bytes).or_else(|| extract_png_payload(bytes))
            else {
                return PictureState::Stale("the PNG picture has no equation payload".to_string());
            };
            if canonical_json(&payload) != payload_json {
                return PictureState::Stale(
                    "picture payload differs from the equation object payload".to_string(),
                );
            }
            for (key, text) in crate::payload::png_text_chunks(bytes) {
                if key != "formularly.metrics" {
                    continue;
                }
                if let Ok(metrics) = serde_json::from_str::<Value>(&text) {
                    let width = metrics.get("width_pt").and_then(Value::as_f64);
                    let height = metrics.get("height_pt").and_then(Value::as_f64);
                    if let (Some(width), Some(height)) = (width, height) {
                        if (width - width_pt).abs() > 0.1 || (height - height_pt).abs() > 0.1 {
                            return PictureState::Stale(format!(
                                "picture size {width:.2}x{height:.2} pt differs from the stored {width_pt:.2}x{height_pt:.2} pt"
                            ));
                        }
                    }
                }
            }
            PictureState::Current
        }
        None => PictureState::Stale("the picture format is not recognised".to_string()),
    }
}

// ---------------------------------------------------------------------------
// Geometry checks and patches
// ---------------------------------------------------------------------------

fn parse_pt(text: &str) -> Option<f64> {
    text.trim().trim_end_matches("pt").trim().parse::<f64>().ok()
}

fn parse_style_size(style: &str) -> (Option<f64>, Option<f64>) {
    let mut width = None;
    let mut height = None;
    for part in style.split(';') {
        let part = part.trim();
        if let Some(value) = part.strip_prefix("width:") {
            width = parse_pt(value);
        } else if let Some(value) = part.strip_prefix("height:") {
            height = parse_pt(value);
        }
    }
    (width, height)
}

fn patch_style_size(style: &str, width_pt: f64, height_pt: f64) -> String {
    let mut parts: Vec<String> = Vec::new();
    let mut saw_width = false;
    let mut saw_height = false;
    for part in style.split(';') {
        let trimmed = part.trim();
        if trimmed.is_empty() {
            continue;
        }
        if trimmed.starts_with("width:") {
            parts.push(format!("width:{}pt", format_pt(width_pt)));
            saw_width = true;
        } else if trimmed.starts_with("height:") {
            parts.push(format!("height:{}pt", format_pt(height_pt)));
            saw_height = true;
        } else {
            parts.push(trimmed.to_string());
        }
    }
    if !saw_width {
        parts.push(format!("width:{}pt", format_pt(width_pt)));
    }
    if !saw_height {
        parts.push(format!("height:{}pt", format_pt(height_pt)));
    }
    parts.join(";")
}

/// Replace or add an attribute on a start tag.
fn set_attribute(tag: &str, name: &str, value: &str) -> String {
    let needle = format!("{name}=\"");
    if let Some(start) = tag.find(&needle) {
        let value_start = start + needle.len();
        if let Some(end) = tag[value_start..].find('"') {
            let mut out = tag.to_string();
            out.replace_range(value_start..value_start + end, value);
            return out;
        }
    }
    let insert_at = tag
        .rfind("/>")
        .or_else(|| tag.rfind('>'))
        .unwrap_or(tag.len());
    let mut out = tag.to_string();
    out.insert_str(insert_at, &format!(" {name}=\"{value}\""));
    out
}

fn first_tag(xml: &str, name: &str) -> Option<String> {
    let needle = format!("<{name}");
    let start = xml.find(&needle)?;
    let after = xml.as_bytes().get(start + needle.len()).copied().unwrap_or(b' ');
    if !matches!(after, b'>' | b' ' | b'/' | b'\t' | b'\n' | b'\r') {
        return None;
    }
    let end = xml[start..].find('>')? + start + 1;
    Some(xml[start..end].to_string())
}

/// Byte ranges of every `<name ...>` start tag in `xml`.
fn tag_ranges(xml: &str, name: &str) -> Vec<(usize, usize)> {
    let needle = format!("<{name}");
    let mut out = Vec::new();
    let mut search = 0usize;
    while let Some(found) = xml[search..].find(&needle) {
        let start = search + found;
        let after = xml.as_bytes().get(start + needle.len()).copied().unwrap_or(b' ');
        if matches!(after, b'>' | b' ' | b'/' | b'\t' | b'\n' | b'\r') {
            if let Some(end) = xml[start..].find('>').map(|n| start + n + 1) {
                out.push((start, end));
                search = end;
                continue;
            }
        }
        search = start + needle.len();
    }
    out
}

fn patch_extent_tags(block: &str, names: &[&str], cx: i64, cy: i64) -> String {
    let mut replacements: Vec<(usize, usize, String)> = Vec::new();
    for name in names {
        for (start, end) in tag_ranges(block, name) {
            let tag = &block[start..end];
            let new_tag = set_attribute(
                &set_attribute(tag, "cx", &cx.to_string()),
                "cy",
                &cy.to_string(),
            );
            if new_tag != tag {
                replacements.push((start, end, new_tag));
            }
        }
    }
    replacements.sort_by(|a, b| b.0.cmp(&a.0));
    let mut out = block.to_string();
    for (start, end, text) in replacements {
        if start <= end && end <= out.len() {
            out.replace_range(start..end, &text);
        }
    }
    out
}

fn enclosing_element(xml: &str, pos: usize, open: &str, close: &str) -> Option<(usize, usize)> {
    let prefix = &xml[..pos];
    let open_pos = prefix.rfind(open)?;
    if let Some(close_before) = prefix.rfind(close) {
        if close_before > open_pos {
            return None;
        }
    }
    let close_rel = xml[pos..].find(close)?;
    Some((open_pos, pos + close_rel + close.len()))
}

/// Byte range of the `<w:object>` whose `o:OLEObject` uses `rel_id`.
fn find_docx_object(xml: &str, rel_id: &str) -> Option<(usize, usize)> {
    let needle = format!("r:id=\"{rel_id}\"");
    let mut search = 0usize;
    while let Some(found) = xml[search..].find(&needle) {
        let pos = search + found;
        let tag_start = xml[..pos].rfind('<')?;
        let tag_end = xml[pos..].find('>').map(|n| pos + n + 1)?;
        let tag = &xml[tag_start..tag_end];
        if tag.starts_with("<o:OLEObject") || tag.starts_with("<OLEObject") {
            let object_start = xml[..tag_start].rfind("<w:object")?;
            let object_end = xml[tag_end..]
                .find("</w:object>")
                .map(|n| tag_end + n + "</w:object>".len())?;
            return Some((object_start, object_end));
        }
        search = tag_end;
    }
    None
}

fn docx_geometry_matches(
    xml: &str,
    rel_id: &str,
    width_pt: f64,
    height_pt: f64,
    metrics: &RenderMetrics,
) -> Option<bool> {
    let (start, end) = find_docx_object(xml, rel_id)?;
    let block = &xml[start..end];
    let object_tag_end = block.find('>')? + 1;
    let object_tag = &block[..object_tag_end];
    let dxa: i64 = xml_attr(object_tag, "w:dxaOrig")?.parse().ok()?;
    let dya: i64 = xml_attr(object_tag, "w:dyaOrig")?.parse().ok()?;
    let shape_start = block.find("<v:shape ")?;
    let shape_end = block[shape_start..].find('>')? + shape_start + 1;
    let shape_tag = &block[shape_start..shape_end];
    let style = xml_attr(shape_tag, "style").unwrap_or_default();
    let (style_width, style_height) = parse_style_size(&style);
    let mut ok = (dxa - metrics.width_twips).abs() <= 1 && (dya - metrics.height_twips).abs() <= 1;
    if let Some(width) = style_width {
        if (width - width_pt).abs() > 0.02 {
            ok = false;
        }
    }
    if let Some(height) = style_height {
        if (height - height_pt).abs() > 0.02 {
            ok = false;
        }
    }
    Some(ok)
}

fn patch_docx_object_xml(
    xml: &str,
    start: usize,
    end: usize,
    width_pt: f64,
    height_pt: f64,
    metrics: &RenderMetrics,
    id: &str,
    rev: i64,
) -> String {
    let block = &xml[start..end];
    let mut replacements: Vec<(usize, usize, String)> = Vec::new();
    if let Some(tag_end) = block.find('>').map(|n| n + 1) {
        let tag = &block[..tag_end];
        let mut new_tag = set_attribute(tag, "w:dxaOrig", &metrics.width_twips.to_string());
        new_tag = set_attribute(&new_tag, "w:dyaOrig", &metrics.height_twips.to_string());
        if new_tag != tag {
            replacements.push((0, tag_end, new_tag));
        }
    }
    if let Some(shape_start) = block.find("<v:shape ") {
        if let Some(rel_end) = block[shape_start..].find('>') {
            let shape_end = shape_start + rel_end + 1;
            let tag = &block[shape_start..shape_end];
            let style = xml_attr(tag, "style").unwrap_or_default();
            let new_style = patch_style_size(&style, width_pt, height_pt);
            let new_tag = set_attribute(tag, "style", &new_style);
            if new_tag != tag {
                replacements.push((shape_start, shape_end, new_tag));
            }
        }
    }
    if let Some(image_start) = block.find("<v:imagedata") {
        if let Some(rel_end) = block[image_start..].find('>') {
            let image_end = image_start + rel_end + 1;
            let tag = &block[image_start..image_end];
            let new_tag = set_attribute(tag, "o:title", &alt_text_for(id, rev));
            if new_tag != tag {
                replacements.push((image_start, image_end, new_tag));
            }
        }
    }
    replacements.sort_by(|a, b| b.0.cmp(&a.0));
    let mut patched = block.to_string();
    for (start, end, text) in replacements {
        if start <= end && end <= patched.len() {
            patched.replace_range(start..end, &text);
        }
    }
    let mut out = String::with_capacity(xml.len());
    out.push_str(&xml[..start]);
    out.push_str(&patched);
    out.push_str(&xml[end..]);
    out
}

#[allow(clippy::too_many_arguments)]
fn patch_docx_anchor(
    package: &mut Package,
    anchor: &Anchor,
    id: &str,
    payload: &Value,
    width_pt: f64,
    height_pt: f64,
    metrics: &RenderMetrics,
    rendered: Option<&formularly_picture::EnginePicture>,
) -> CliResult<()> {
    let xml = package
        .get_str(&anchor.part)
        .ok_or_else(|| CliError::failure(format!("part {} is missing", anchor.part)))?;
    let Some(rel_id) = anchor.rel_id.as_deref() else {
        return Err(CliError::failure("the equation anchor has no OLE relationship"));
    };
    let Some((start, end)) = find_docx_object(&xml, rel_id) else {
        return Err(CliError::failure("the equation object anchor was not found"));
    };
    let rev = payload.get("rev").and_then(Value::as_i64).unwrap_or(1);
    let updated = patch_docx_object_xml(&xml, start, end, width_pt, height_pt, metrics, id, rev);
    package.set_str(&anchor.part, &updated);
    if let (Some(rendered), Some(part)) = (rendered, anchor.image_part.as_deref()) {
        let lower = part.to_ascii_lowercase();
        if lower.ends_with(".emf") {
            package.set(part, rendered.emf.clone());
        } else if lower.ends_with(".wmf") {
            package.set(part, rendered.wmf.clone());
        } else if lower.ends_with(".png") {
            package.set(part, rendered.png.clone());
        }
    }
    Ok(())
}

fn pptx_frame_range(xml: &str, id: &str) -> Option<(usize, usize)> {
    let needle = format!("name=\"Formularly Equation {id}\"");
    let pos = xml.find(&needle)?;
    enclosing_element(xml, pos, "<p:graphicFrame", "</p:graphicFrame>")
}

fn pptx_frame_geometry(xml: &str, id: &str) -> Option<(i64, i64)> {
    let (start, end) = pptx_frame_range(xml, id)?;
    let block = &xml[start..end];
    let xfrm_start = block.find("<p:xfrm")?;
    let xfrm_end = block[xfrm_start..].find("</p:xfrm>")? + xfrm_start;
    let xfrm = &block[xfrm_start..xfrm_end];
    let ext = first_tag(xfrm, "a:ext")?;
    let cx = xml_attr(&ext, "cx")?.parse().ok()?;
    let cy = xml_attr(&ext, "cy")?.parse().ok()?;
    Some((cx, cy))
}

fn pptx_geometry_matches(
    package: &Package,
    part: &str,
    id: &str,
    metrics: &RenderMetrics,
) -> Option<bool> {
    let xml = package.get_str(part)?;
    let (cx, cy) = pptx_frame_geometry(&xml, id)?;
    Some((cx - metrics.width_emu).abs() <= 3 && (cy - metrics.height_emu).abs() <= 3)
}

fn patch_pptx_frame_geometry(
    package: &mut Package,
    part: &str,
    id: &str,
    metrics: &RenderMetrics,
) -> CliResult<bool> {
    let Some(xml) = package.get_str(part) else {
        return Ok(false);
    };
    let Some((start, end)) = pptx_frame_range(&xml, id) else {
        return Ok(false);
    };
    let block = &xml[start..end];
    let mut patched = block.to_string();
    if let Some(xfrm_start) = patched.find("<p:xfrm") {
        if let Some(rel_end) = patched[xfrm_start..].find("</p:xfrm>") {
            let xfrm_end = xfrm_start + rel_end + "</p:xfrm>".len();
            let xfrm = patched[xfrm_start..xfrm_end].to_string();
            let new_xfrm = patch_extent_tags(&xfrm, &["a:ext"], metrics.width_emu, metrics.height_emu);
            patched.replace_range(xfrm_start..xfrm_end, &new_xfrm);
        }
    }
    let mut search = 0usize;
    while let Some(found) = patched[search..].find("<p:oleObj") {
        let tag_start = search + found;
        let Some(rel_end) = patched[tag_start..].find('>') else {
            break;
        };
        let tag_end = tag_start + rel_end + 1;
        let tag = patched[tag_start..tag_end].to_string();
        let new_tag = set_attribute(
            &set_attribute(&tag, "imgW", &metrics.width_emu.to_string()),
            "imgH",
            &metrics.height_emu.to_string(),
        );
        if new_tag != tag {
            patched.replace_range(tag_start..tag_end, &new_tag);
        }
        search = tag_end;
    }
    if let Some(pic_start) = patched.find("<p:pic") {
        let pic = patched[pic_start..].to_string();
        let new_pic = patch_extent_tags(&pic, &["a:ext"], metrics.width_emu, metrics.height_emu);
        patched.replace_range(pic_start.., &new_pic);
    }
    let mut updated = String::with_capacity(xml.len());
    updated.push_str(&xml[..start]);
    updated.push_str(&patched);
    updated.push_str(&xml[end..]);
    package.set_str(part, &updated);
    Ok(true)
}

fn find_legacy_block(xml: &str, format: &str, id: &str) -> Option<(usize, usize)> {
    let needle = format!("name=\"Formularly Equation {id}\"");
    let pos = xml.find(&needle)?;
    if format == "docx" {
        enclosing_element(xml, pos, "<w:drawing", "</w:drawing>")
    } else {
        enclosing_element(xml, pos, "<p:pic", "</p:pic>")
    }
}

fn legacy_geometry_matches(
    package: &Package,
    format: &str,
    id: &str,
    metrics: &RenderMetrics,
) -> Option<bool> {
    if format == "docx" {
        let xml = package.get_str("word/document.xml")?;
        let (start, end) = find_legacy_block(&xml, format, id)?;
        let block = &xml[start..end];
        let extent = first_tag(block, "wp:extent")?;
        let cx: i64 = xml_attr(&extent, "cx")?.parse().ok()?;
        let cy: i64 = xml_attr(&extent, "cy")?.parse().ok()?;
        return Some((cx - metrics.width_emu).abs() <= 3 && (cy - metrics.height_emu).abs() <= 3);
    }
    let mut slide_names: Vec<String> = package
        .names()
        .into_iter()
        .filter(|name| {
            name.starts_with("ppt/slides/slide") && name.ends_with(".xml") && !name.contains("_rels")
        })
        .collect();
    slide_names.sort();
    for slide_name in slide_names {
        let Some(xml) = package.get_str(&slide_name) else {
            continue;
        };
        let Some((start, end)) = find_legacy_block(&xml, format, id) else {
            continue;
        };
        let block = &xml[start..end];
        let extent = first_tag(block, "a:ext")?;
        let cx: i64 = xml_attr(&extent, "cx")?.parse().ok()?;
        let cy: i64 = xml_attr(&extent, "cy")?.parse().ok()?;
        return Some((cx - metrics.width_emu).abs() <= 3 && (cy - metrics.height_emu).abs() <= 3);
    }
    None
}

fn patch_legacy_geometry(
    package: &mut Package,
    format: &str,
    anchor: &Anchor,
    id: &str,
    metrics: &RenderMetrics,
) -> CliResult<()> {
    let xml = package
        .get_str(&anchor.part)
        .ok_or_else(|| CliError::failure(format!("part {} is missing", anchor.part)))?;
    let Some((start, end)) = find_legacy_block(&xml, format, id) else {
        return Err(CliError::failure(format!(
            "the picture anchor for {id} was not found"
        )));
    };
    let block = &xml[start..end];
    let patched = if format == "docx" {
        patch_extent_tags(block, &["wp:extent", "a:ext"], metrics.width_emu, metrics.height_emu)
    } else {
        patch_extent_tags(block, &["a:ext"], metrics.width_emu, metrics.height_emu)
    };
    let mut updated = String::with_capacity(xml.len());
    updated.push_str(&xml[..start]);
    updated.push_str(&patched);
    updated.push_str(&xml[end..]);
    package.set_str(&anchor.part, &updated);
    Ok(())
}

// ---------------------------------------------------------------------------
// Package helpers
// ---------------------------------------------------------------------------

fn rels_part_for(part: &str) -> String {
    match part.rsplit_once('/') {
        Some((dir, file)) => format!("{dir}/_rels/{file}.rels"),
        None => format!("_rels/{part}.rels"),
    }
}

fn resolve_target(source_part: &str, target: &str) -> String {
    if let Some(stripped) = target.strip_prefix('/') {
        return stripped.to_string();
    }
    let base = source_part.rsplit_once('/').map(|(dir, _)| dir).unwrap_or("");
    let mut parts: Vec<&str> = base.split('/').filter(|segment| !segment.is_empty()).collect();
    for segment in target.split('/') {
        match segment {
            "" | "." => {}
            ".." => {
                parts.pop();
            }
            other => parts.push(other),
        }
    }
    parts.join("/")
}

fn rel_target(rels: &str, rid: &str, source_part: &str) -> Option<String> {
    let needle = format!("Id=\"{rid}\"");
    let pos = rels.find(&needle)?;
    let start = rels[..pos].rfind("<Relationship ")?;
    let end = rels[start..].find("/>")? + start + 2;
    let element = &rels[start..end];
    if element.contains("TargetMode=\"External\"") {
        return None;
    }
    let target = xml_attr(element, "Target")?;
    Some(resolve_target(source_part, &target))
}

fn relationship_id_for_target(rels: &str, target: &str) -> Option<String> {
    let needle = format!("Target=\"{target}\"");
    let pos = rels.find(&needle)?;
    let start = rels[..pos].rfind("<Relationship ")?;
    let end = rels[start..].find("/>")? + start + 2;
    xml_attr(&rels[start..end], "Id")
}

fn next_store_index(package: &Package) -> usize {
    let mut used = BTreeSet::new();
    for name in package.names() {
        for prefix in ["customXml/item", "customXml/itemProps"] {
            if let Some(rest) = name.strip_prefix(prefix) {
                if let Some(index_text) = rest.strip_suffix(".xml") {
                    if let Ok(index) = index_text.parse::<usize>() {
                        used.insert(index);
                    }
                }
            }
        }
    }
    let mut index = 1usize;
    while used.contains(&index) {
        index += 1;
    }
    index
}

/// Write the equation store into the package, creating the customXml part and
/// its relationships when needed, and removing any duplicate equation store.
fn write_store_into_package(
    package: &mut Package,
    format: &str,
    payloads: &[Value],
) -> CliResult<(String, bool)> {
    let existing = find_store_part(package);
    let (store_part, index, created) = match existing {
        Some(part) => {
            let index = part
                .strip_prefix("customXml/item")
                .and_then(|rest| rest.strip_suffix(".xml"))
                .and_then(|text| text.parse::<usize>().ok())
                .unwrap_or(1);
            (part, index, false)
        }
        None => {
            let index = next_store_index(package);
            (format!("customXml/item{index}.xml"), index, true)
        }
    };
    package.set_str(&store_part, &store_xml(payloads));
    let item_ids: Vec<&str> = payloads
        .iter()
        .filter_map(|payload| payload.get("id").and_then(Value::as_str))
        .collect();
    package.set_str(
        &format!("customXml/itemProps{index}.xml"),
        &formularly_ooxml::store::build_item_props_xml(
            &formularly_ooxml::store::deterministic_item_id(&item_ids),
        ),
    );
    package.set_str(
        &format!("customXml/_rels/item{index}.xml.rels"),
        &formularly_ooxml::store::build_item_rels_xml(index),
    );
    let mut content_types = package.get_str("[Content_Types].xml").unwrap_or_default();
    ensure_override_content_type(&mut content_types, &store_part, "application/xml");
    ensure_override_content_type(
        &mut content_types,
        &format!("customXml/itemProps{index}.xml"),
        CT_CUSTOM_XML_PROPS,
    );
    package.set_str("[Content_Types].xml", &content_types);

    // Remove any other equation store part left behind by earlier edits.
    let names = package.names();
    for name in names {
        if name == store_part || !name.starts_with("customXml/item") || !name.ends_with(".xml") {
            continue;
        }
        let rest = name.trim_start_matches("customXml/item").trim_end_matches(".xml");
        if rest.is_empty() || !rest.chars().all(|ch| ch.is_ascii_digit()) {
            continue;
        }
        let is_store = package
            .get_str(&name)
            .map(|text| text.contains("<feq:equations") || text.contains("<meq:equations"))
            .unwrap_or(false);
        if is_store {
            package.remove(&name);
            package.remove(&format!("customXml/itemProps{rest}.xml"));
            package.remove(&format!("customXml/_rels/item{rest}.xml.rels"));
        }
    }

    if created {
        if format == "docx" {
            let mut rels = package
                .get_str("word/_rels/document.xml.rels")
                .unwrap_or_default();
            if !rels.contains(&store_part) {
                add_relationship(&mut rels, RT_CUSTOM_XML, &format!("../{store_part}"));
                package.set_str("word/_rels/document.xml.rels", &rels);
            }
        } else {
            let mut rels = package
                .get_str("ppt/_rels/presentation.xml.rels")
                .unwrap_or_default();
            let rel_id = if let Some(rel_id) =
                relationship_id_for_target(&rels, &format!("../{store_part}"))
            {
                rel_id
            } else {
                add_relationship(&mut rels, RT_CUSTOM_XML, &format!("../{store_part}"))
            };
            package.set_str("ppt/_rels/presentation.xml.rels", &rels);
            if let Some(mut presentation) = package.get_str("ppt/presentation.xml") {
                if !presentation.contains("<p:custDataLst") {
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
    }
    Ok((store_part, created))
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

// ---------------------------------------------------------------------------
// Command entry points
// ---------------------------------------------------------------------------

pub fn run_reconcile(args: &[String]) -> CliResult<i32> {
    if wants_help(args) {
        print!("{RECONCILE_HELP}");
        return Ok(0);
    }
    let mut reader = ArgReader::new("reconcile", args);
    let out = reader.value(&["--out", "-o"])?;
    let prune = reader.flag(&["--prune", "--prune-orphans"])?;
    let no_fix = reader.flag(&["--no-fix"])?;
    let _json = reader.flag(&["--json"])?;
    let positionals = reader.positionals()?;
    reader.finish()?;
    let input = positionals
        .first()
        .ok_or_else(|| CliError::usage("reconcile: provide a document file"))?;
    if positionals.len() > 1 {
        return Err(CliError::usage(format!(
            "reconcile: unexpected argument: {}",
            positionals[1]
        )));
    }
    let report = reconcile_document(input, out.as_deref(), prune, !no_fix)?;
    println!(
        "{}",
        serde_json::to_string_pretty(&report).unwrap_or_else(|_| "{}".to_string())
    );
    let ok = report.get("ok").and_then(Value::as_bool).unwrap_or(false);
    Ok(if ok { 0 } else { 1 })
}

pub fn run_to_word_equations(args: &[String]) -> CliResult<i32> {
    if wants_help(args) {
        print!("{TO_WORD_EQUATIONS_HELP}");
        return Ok(0);
    }
    let mut reader = ArgReader::new("to-word-equations", args);
    let out = reader.value(&["--out", "-o"])?;
    let ids = reader.values(&["--id", "--eq-id"])?;
    let _json = reader.flag(&["--json"])?;
    let positionals = reader.positionals()?;
    reader.finish()?;
    let input = positionals
        .first()
        .ok_or_else(|| CliError::usage("to-word-equations: provide a document file"))?;
    if positionals.len() > 1 {
        return Err(CliError::usage(format!(
            "to-word-equations: unexpected argument: {}",
            positionals[1]
        )));
    }
    if ids.is_empty() {
        return Err(CliError::usage(
            "to-word-equations: provide an equation id with --id",
        ));
    }
    let mut report = convert_to_word_selected(input, out.as_deref(), &ids)?;
    let converted_ids: Vec<String> = report
        .get("equations")
        .and_then(Value::as_array)
        .map(|items| {
            items
                .iter()
                .filter_map(|item| item.get("id").and_then(Value::as_str).map(str::to_string))
                .collect()
        })
        .unwrap_or_default();
    let missing: Vec<String> = ids
        .iter()
        .filter(|id| !converted_ids.contains(id))
        .cloned()
        .collect();
    if !missing.is_empty() {
        if let Some(object) = report.as_object_mut() {
            object.insert("ok".to_string(), json!(false));
            object.insert("missing".to_string(), json!(missing));
        }
    }
    let ok = report.get("ok").and_then(Value::as_bool).unwrap_or(false);
    println!(
        "{}",
        serde_json::to_string_pretty(&report).unwrap_or_else(|_| "{}".to_string())
    );
    Ok(if ok { 0 } else { 1 })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn attributes_and_style_sizes_patch_cleanly() {
        let tag = r#"<w:object w:dxaOrig="1" w:dyaOrig="2">"#;
        let patched = set_attribute(tag, "w:dxaOrig", "719");
        assert!(patched.contains("w:dxaOrig=\"719\""));
        assert!(patched.contains("w:dyaOrig=\"2\""));
        let style = "width:10pt;height:5pt";
        assert_eq!(patch_style_size(style, 35.9333, 16.656), "width:35.93pt;height:16.66pt");
        assert_eq!(parse_style_size("width:35.93pt;height:16.66pt"), (Some(35.93), Some(16.66)));
    }

    #[test]
    fn relative_targets_resolve_like_opc() {
        assert_eq!(resolve_target("word/document.xml", "media/a.emf"), "word/media/a.emf");
        assert_eq!(resolve_target("ppt/slides/slide2.xml", "../media/image1.emf"), "ppt/media/image1.emf");
        assert_eq!(resolve_target("word/document.xml", "../customXml/item1.xml"), "customXml/item1.xml");
    }

    #[test]
    fn extent_tags_are_rewritten_in_place() {
        let block = r#"<wp:extent cx="10" cy="20"/><a:ext cx="10" cy="20"/>"#;
        let patched = patch_extent_tags(block, &["wp:extent", "a:ext"], 700, 300);
        assert_eq!(patched.matches("cx=\"700\"").count(), 2);
        assert_eq!(patched.matches("cy=\"300\"").count(), 2);
    }
    fn build_legacy_document(path: &std::path::Path, format: &str) {
        let engine = Engine::new().unwrap();
        let request = crate::payload::EquationRequest {
            latex: Some("x^2+1".to_string()),
            source: "import".to_string(),
            ..crate::payload::EquationRequest::default()
        };
        let built = crate::payload::build_equation(
            &engine,
            &request,
            12.0,
            300,
            crate::engine::DEFAULT_COLOR,
        )
        .unwrap();
        let equation = crate::packages::ExportEquation { built, word_xml: None };
        let bytes = if format == "docx" {
            crate::packages::build_docx("Legacy", "", &[equation], false).unwrap()
        } else {
            crate::packages::build_pptx("Legacy", "", &[equation], false).unwrap()
        };
        std::fs::write(path, bytes).unwrap();
    }

    fn temp_dir(name: &str) -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "formularly-reconcile-{}-{name}",
            std::process::id()
        ));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn reconciles_legacy_picture_anchors_in_docx() {
        let dir = temp_dir("legacy-docx");
        let docx = dir.join("legacy.docx");
        build_legacy_document(&docx, "docx");
        let report = reconcile_document(docx.to_str().unwrap(), None, false, true).unwrap();
        assert_eq!(report["ok"], true, "{report}");
        assert!(report["actions"].as_array().unwrap().is_empty(), "{report}");
        assert_eq!(report["equations"], 1);

        // Stripping the store makes reconcile rebuild it from the PNG payload.
        let (package, _) = read_package_file(docx.to_str().unwrap()).unwrap();
        let mut package = package;
        let names: Vec<String> = package
            .names()
            .into_iter()
            .filter(|name| name.starts_with("customXml/"))
            .collect();
        for name in names {
            package.remove(&name);
        }
        let stripped = dir.join("stripped.docx");
        std::fs::write(&stripped, package.to_bytes().unwrap()).unwrap();
        let fixed = dir.join("fixed.docx");
        let report = reconcile_document(
            stripped.to_str().unwrap(),
            Some(fixed.to_str().unwrap()),
            false,
            true,
        )
        .unwrap();
        assert_eq!(report["ok"], true, "{report}");
        let actions = report["actions"].as_array().unwrap();
        assert!(
            actions
                .iter()
                .any(|action| action["action"] == "store_added" && action["detail"] == "png"),
            "{report}"
        );
        assert_eq!(report["store"]["created"], true, "{report}");
        let validation = validate_package(&std::fs::read(&fixed).unwrap(), "docx").unwrap();
        assert_eq!(validation["ok"], true, "{validation}");
        let again = reconcile_document(fixed.to_str().unwrap(), None, false, true).unwrap();
        assert!(again["actions"].as_array().unwrap().is_empty(), "{again}");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn reconciles_legacy_picture_anchors_in_pptx() {
        let dir = temp_dir("legacy-pptx");
        let pptx = dir.join("legacy.pptx");
        build_legacy_document(&pptx, "pptx");
        let report = reconcile_document(pptx.to_str().unwrap(), None, false, true).unwrap();
        assert_eq!(report["ok"], true, "{report}");
        assert!(report["actions"].as_array().unwrap().is_empty(), "{report}");
        assert_eq!(report["equations"], 1);

        let (package, _) = read_package_file(pptx.to_str().unwrap()).unwrap();
        let mut package = package;
        let names: Vec<String> = package
            .names()
            .into_iter()
            .filter(|name| name.starts_with("customXml/"))
            .collect();
        for name in names {
            package.remove(&name);
        }
        let stripped = dir.join("stripped.pptx");
        std::fs::write(&stripped, package.to_bytes().unwrap()).unwrap();
        let fixed = dir.join("fixed.pptx");
        let report = reconcile_document(
            stripped.to_str().unwrap(),
            Some(fixed.to_str().unwrap()),
            false,
            true,
        )
        .unwrap();
        assert_eq!(report["ok"], true, "{report}");
        let actions = report["actions"].as_array().unwrap();
        assert!(
            actions
                .iter()
                .any(|action| action["action"] == "store_added" && action["detail"] == "png"),
            "{report}"
        );
        assert_eq!(report["store"]["created"], true, "{report}");
        let validation = validate_package(&std::fs::read(&fixed).unwrap(), "pptx").unwrap();
        assert_eq!(validation["ok"], true, "{validation}");
        let again = reconcile_document(fixed.to_str().unwrap(), None, false, true).unwrap();
        assert!(again["actions"].as_array().unwrap().is_empty(), "{again}");
        let _ = std::fs::remove_dir_all(&dir);
    }

}
