//! `formularly renumber` — refresh display equation numbers in Word and
//! PowerPoint documents.
//!
//! Word documents count display equations with ordinary `SEQ` fields: the
//! field instruction names the sequence, the cached result beside it is the
//! number viewers without field recalculation show, and a `meqnum_<core>`
//! bookmark around the number lets `REF` fields point at it.  Renumbering
//! walks the paragraphs in document order, numbers every display equation
//! that carries a number, updates the field instructions and cached runs,
//! and rewrites the numbering record in the equation payload and customXml
//! store.
//!
//! PowerPoint has no fields: the number is a text box beside the equation
//! frame (`Formularly Equation Number <id>`), so renumbering rewrites that
//! text and the numbering record stored in the embedded equation object.
//! Inline equations are never counted.

use crate::args::{wants_help, ArgReader, CliError, CliResult};
use crate::packages::{
    add_relationship, ensure_override_content_type, validate_package, Package,
    CT_CUSTOM_XML_PROPS,
};
use formularly_core::model::{validate_payload, EquationObject};
use formularly_ooxml::cfb;
use formularly_ooxml::numbering::format_display;
use formularly_ooxml::object;
use formularly_ooxml::opc;
use formularly_ooxml::pptx;
use formularly_ooxml::store;
use formularly_ooxml::xml;
use serde_json::{json, Value};
use std::collections::BTreeMap;

pub const RENUMBER_HELP: &str = "\
Renumber display equations in a Word or PowerPoint document.

Usage:
  formularly renumber <file.docx|pptx> [--out FILE] [--template TEMPLATE]

Options:
  --out FILE          output file (default: rewrite the input file)
  --template TEXT     number template containing {n} (default: ({n}))
  --seq NAME          Word SEQ counter name (default: Equation)
  --all-display       number every display equation, not only numbered ones
  --ref-value MODE    cached REF result: display (default) or number
  --in-place          rewrite the input file (the default without --out)
  --json              print the result as JSON
";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RefValue {
    Display,
    Number,
}

#[derive(Debug, Clone)]
pub struct RenumberOptions {
    pub template: String,
    pub seq_name: String,
    pub all_display: bool,
    pub ref_value: RefValue,
}

impl Default for RenumberOptions {
    fn default() -> Self {
        RenumberOptions {
            template: "({n})".to_string(),
            seq_name: "Equation".to_string(),
            all_display: false,
            ref_value: RefValue::Display,
        }
    }
}

impl RenumberOptions {
    fn validate(&self) -> CliResult<()> {
        let template = &self.template;
        if !template.contains("{n}") && !template.contains("{counter}") {
            return Err(CliError::usage(
                "renumber: --template must contain {n} (for example \"({n})\")",
            ));
        }
        if template.matches("{n}").count() > 1 {
            return Err(CliError::usage(
                "renumber: --template may contain {n} only once",
            ));
        }
        let seq = &self.seq_name;
        let mut chars = seq.chars();
        let valid_seq = match chars.next() {
            Some(first) if first.is_alphabetic() => {
                seq.chars().count() <= 40
                    && chars.all(|c| c.is_alphanumeric() || c == '_')
            }
            _ => false,
        };
        if !valid_seq {
            return Err(CliError::usage(format!(
                "renumber: --seq must be a Word field name (letters, digits, underscore), got {seq:?}"
            )));
        }
        Ok(())
    }

    fn render(&self, counter: u32) -> String {
        format_display(&self.template, counter, None)
    }
}

// ---------------------------------------------------------------------------
// Command entry point
// ---------------------------------------------------------------------------

pub fn run(args: &[String]) -> CliResult<i32> {
    if wants_help(args) {
        print!("{RENUMBER_HELP}");
        return Ok(0);
    }
    let mut reader = ArgReader::new("renumber", args);
    let template = reader
        .value(&["--template"])?
        .unwrap_or_else(|| "({n})".to_string());
    let out = reader.value(&["--out", "-o"])?;
    let seq_name = reader
        .value(&["--seq"])?
        .unwrap_or_else(|| "Equation".to_string());
    let all_display = reader.flag(&["--all-display"])?;
    let _in_place = reader.flag(&["--in-place"])?;
    let _json = reader.flag(&["--json"])?;
    let ref_value = match reader.value(&["--ref-value"])?.as_deref() {
        None | Some("display") => RefValue::Display,
        Some("number") => RefValue::Number,
        Some(other) => {
            return Err(CliError::usage(format!(
                "renumber: --ref-value must be display or number, got {other:?}"
            )))
        }
    };
    let positionals = reader.positionals()?;
    reader.finish()?;
    let input = positionals
        .first()
        .cloned()
        .ok_or_else(|| CliError::usage("renumber: provide a document file"))?;
    if positionals.len() > 1 {
        return Err(CliError::usage(format!(
            "renumber: unexpected argument: {}",
            positionals[1]
        )));
    }
    let options = RenumberOptions {
        template,
        seq_name,
        all_display,
        ref_value,
    };
    options.validate()?;

    let bytes = std::fs::read(&input)
        .map_err(|error| CliError::failure(format!("cannot read {input}: {error}")))?;
    let mut package = Package::from_bytes(&bytes)?;
    let format = if package.contains("word/document.xml") {
        "docx".to_string()
    } else if package.contains("ppt/presentation.xml") {
        "pptx".to_string()
    } else {
        return Err(CliError::usage(format!(
            "{input}: not a Word or PowerPoint package"
        )));
    };
    let mut report = if format == "docx" {
        renumber_docx(&mut package, &options)?
    } else {
        renumber_pptx(&mut package, &options)?
    };
    let data = package.to_bytes()?;
    let validation = validate_package(&data, &format)?;
    let ok = validation
        .get("ok")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    let target = out.unwrap_or_else(|| input.clone());
    write_output(&target, &data)?;
    if let Some(map) = report.as_object_mut() {
        map.insert("ok".to_string(), json!(ok));
        map.insert("file".to_string(), json!(target));
        map.insert("format".to_string(), json!(format));
        map.insert("template".to_string(), json!(options.template));
        map.insert("bytes".to_string(), json!(data.len()));
        map.insert("validation".to_string(), validation);
    }
    println!(
        "{}",
        serde_json::to_string_pretty(&report).unwrap_or_else(|_| "{}".to_string())
    );
    Ok(if ok { 0 } else { 1 })
}

fn write_output(path: &str, data: &[u8]) -> CliResult<()> {
    if let Some(parent) = std::path::Path::new(path).parent() {
        if !parent.as_os_str().is_empty() {
            std::fs::create_dir_all(parent)
                .map_err(|error| CliError::failure(format!("cannot create {}: {error}", parent.display())))?;
        }
    }
    std::fs::write(path, data)
        .map_err(|error| CliError::failure(format!("cannot write {path}: {error}")))
}

// ---------------------------------------------------------------------------
// Byte-range edits
// ---------------------------------------------------------------------------

#[derive(Debug, Clone)]
struct Edit {
    start: usize,
    end: usize,
    text: String,
}

impl Edit {
    fn replace(start: usize, end: usize, text: impl Into<String>) -> Edit {
        Edit {
            start,
            end,
            text: text.into(),
        }
    }

    fn insert(at: usize, text: impl Into<String>) -> Edit {
        Edit {
            start: at,
            end: at,
            text: text.into(),
        }
    }
}

/// Apply non-overlapping edits expressed in offsets of the original text.
fn apply_edits(text: &str, mut edits: Vec<Edit>) -> String {
    if edits.is_empty() {
        return text.to_string();
    }
    edits.sort_by_key(|edit| (edit.start, edit.end));
    let mut out = String::with_capacity(text.len() + 128);
    let mut cursor = 0usize;
    for edit in edits {
        let start = edit.start.min(text.len()).max(cursor);
        if start > cursor {
            out.push_str(&text[cursor..start]);
        }
        out.push_str(&edit.text);
        cursor = edit.end.max(start).min(text.len());
    }
    if cursor < text.len() {
        out.push_str(&text[cursor..]);
    }
    out
}

// ---------------------------------------------------------------------------
// Small XML element tree over the original text
// ---------------------------------------------------------------------------

#[derive(Debug, Clone)]
struct Elem {
    qname: String,
    local: String,
    attrs: Vec<(String, String)>,
    start: usize,
    open_end: usize,
    close_start: usize,
    end: usize,
    parent: Option<usize>,
    children: Vec<usize>,
    self_closing: bool,
}

struct Dom<'a> {
    xml: &'a str,
    elems: Vec<Elem>,
}

impl<'a> Dom<'a> {
    fn parse(text: &'a str) -> Dom<'a> {
        let bytes = text.as_bytes();
        let mut elems: Vec<Elem> = Vec::new();
        let mut stack: Vec<usize> = Vec::new();
        let mut i = 0usize;
        while i < bytes.len() {
            if bytes[i] != b'<' {
                i += 1;
                continue;
            }
            if text[i..].starts_with("<!--") {
                i = match text[i + 4..].find("-->") {
                    Some(n) => i + 4 + n + 3,
                    None => break,
                };
                continue;
            }
            if text[i..].starts_with("<![CDATA[") {
                i = match text[i + 9..].find("]]>") {
                    Some(n) => i + 9 + n + 3,
                    None => break,
                };
                continue;
            }
            if text[i..].starts_with("<?") {
                i = match text[i + 2..].find("?>") {
                    Some(n) => i + 2 + n + 2,
                    None => break,
                };
                continue;
            }
            if text[i..].starts_with("<!") {
                i = match text[i..].find('>') {
                    Some(n) => i + n + 1,
                    None => break,
                };
                continue;
            }
            let start = i;
            let mut j = i + 1;
            let mut quote: Option<u8> = None;
            while j < bytes.len() {
                let b = bytes[j];
                if let Some(q) = quote {
                    if b == q {
                        quote = None;
                    }
                } else if b == b'"' || b == b'\'' {
                    quote = Some(b);
                } else if b == b'>' {
                    break;
                }
                j += 1;
            }
            if j >= bytes.len() {
                break;
            }
            let open_end = j + 1;
            let raw = &text[start..open_end];
            let inner = &raw[1..raw.len() - 1];
            if let Some(close_name) = inner.strip_prefix('/') {
                let qname = close_name.trim();
                let local = xml::local_name(qname);
                if let Some(pos) = stack
                    .iter()
                    .rposition(|&idx| elems[idx].qname == qname || elems[idx].local == local)
                {
                    while stack.len() > pos {
                        let idx = stack.pop().unwrap();
                        elems[idx].close_start = start;
                        elems[idx].end = open_end;
                    }
                }
                i = open_end;
                continue;
            }
            let self_closing = inner.trim_end().ends_with('/');
            let qname = inner
                .split(|c: char| c.is_ascii_whitespace() || c == '/')
                .next()
                .unwrap_or("")
                .to_string();
            let local = xml::local_name(&qname).to_string();
            let attrs = xml::parse_attrs(raw);
            let idx = elems.len();
            elems.push(Elem {
                qname,
                local,
                attrs,
                start,
                open_end,
                close_start: open_end,
                end: open_end,
                parent: stack.last().copied(),
                children: Vec::new(),
                self_closing,
            });
            if let Some(&parent) = stack.last() {
                elems[parent].children.push(idx);
            }
            if !self_closing {
                stack.push(idx);
            }
            i = open_end;
        }
        Dom { xml: text, elems }
    }

    fn attr(&self, idx: usize, name: &str) -> Option<&str> {
        self.elems[idx]
            .attrs
            .iter()
            .find(|(n, _)| n == name || n.rsplit(':').next() == Some(name))
            .map(|(_, v)| v.as_str())
    }

    fn text_of(&self, idx: usize) -> String {
        let elem = &self.elems[idx];
        if elem.self_closing {
            return String::new();
        }
        if elem.children.is_empty() {
            return xml::unescape(&self.xml[elem.open_end..elem.close_start]);
        }
        let mut out = String::new();
        let mut cursor = elem.open_end;
        for &child in &elem.children {
            let ce = &self.elems[child];
            if ce.start > cursor {
                out.push_str(&xml::unescape(&self.xml[cursor..ce.start]));
            }
            out.push_str(&self.text_of(child));
            cursor = ce.end;
        }
        if elem.close_start > cursor {
            out.push_str(&xml::unescape(&self.xml[cursor..elem.close_start]));
        }
        out
    }

    fn descendants(&self, idx: usize) -> Vec<usize> {
        let mut out = Vec::new();
        self.collect_descendants(idx, &mut out);
        out
    }

    fn collect_descendants(&self, idx: usize, out: &mut Vec<usize>) {
        for &child in &self.elems[idx].children {
            out.push(child);
            self.collect_descendants(child, out);
        }
    }

    fn elements_named(&self, idx: usize, local: &str) -> Vec<usize> {
        self.descendants(idx)
            .into_iter()
            .filter(|&c| self.elems[c].local == local)
            .collect()
    }

    fn child_named(&self, idx: usize, local: &str) -> Option<usize> {
        self.elems[idx]
            .children
            .iter()
            .copied()
            .find(|&c| self.elems[c].local == local)
    }

    fn nearest(&self, idx: usize, local: &str) -> Option<usize> {
        let mut cur = self.elems[idx].parent;
        while let Some(p) = cur {
            if self.elems[p].local == local {
                return Some(p);
            }
            cur = self.elems[p].parent;
        }
        None
    }
}

fn tag_xml(qname: &str, attrs: &[(String, String)], self_closing: bool) -> String {
    let mut out = format!("<{qname}");
    for (key, value) in attrs {
        out.push_str(&format!(" {key}=\"{}\"", xml::escape_attr(value)));
    }
    if self_closing {
        out.push_str("/>");
    } else {
        out.push('>');
    }
    out
}

fn tag_with_attr(dom: &Dom<'_>, elem: usize, attr: &str, value: &str) -> String {
    let e = &dom.elems[elem];
    let mut attrs = e.attrs.clone();
    let mut found = false;
    for (key, slot) in attrs.iter_mut() {
        if key == attr || key.rsplit(':').next() == Some(attr) {
            *slot = value.to_string();
            found = true;
        }
    }
    if !found {
        attrs.push((attr.to_string(), value.to_string()));
    }
    tag_xml(&e.qname, &attrs, e.self_closing)
}

// ---------------------------------------------------------------------------
// WordprocessingML field helpers
// ---------------------------------------------------------------------------

fn text_run(text: &str) -> String {
    let space = if text.starts_with(' ') || text.ends_with(' ') || text.is_empty() {
        " xml:space=\"preserve\""
    } else {
        ""
    };
    format!(
        "<w:r><w:t{space}>{}</w:t></w:r>",
        xml::escape_text(text)
    )
}

fn text_run_with_props(text: &str, props: Option<&str>) -> String {
    let space = if text.starts_with(' ') || text.ends_with(' ') || text.is_empty() {
        " xml:space=\"preserve\""
    } else {
        ""
    };
    match props {
        Some(rpr) => format!(
            "<w:r>{rpr}<w:t{space}>{}</w:t></w:r>",
            xml::escape_text(text)
        ),
        None => text_run(text),
    }
}

fn tab_run() -> String {
    "<w:r><w:tab/></w:r>".to_string()
}

fn seq_field(seq_name: &str, cached: u32) -> String {
    format!(
        "<w:r><w:fldChar w:fldCharType=\"begin\"/></w:r><w:r><w:instrText xml:space=\"preserve\"> SEQ {seq_name} \\* ARABIC </w:instrText></w:r><w:r><w:fldChar w:fldCharType=\"separate\"/></w:r><w:r><w:t>{cached}</w:t></w:r><w:r><w:fldChar w:fldCharType=\"end\"/></w:r>"
    )
}

fn paragraph_runs(dom: &Dom<'_>, paragraph: usize) -> Vec<usize> {
    fn walk(dom: &Dom<'_>, elem: usize, deleted: bool, out: &mut Vec<usize>) {
        for &child in &dom.elems[elem].children {
            let local = dom.elems[child].local.as_str();
            if local == "p" {
                continue;
            }
            let is_deleted = deleted || local == "del" || local == "moveFrom";
            if local == "r" {
                if !is_deleted {
                    out.push(child);
                }
                continue;
            }
            walk(dom, child, is_deleted, out);
        }
    }
    let mut out = Vec::new();
    walk(dom, paragraph, false, &mut out);
    out
}

#[derive(Debug, Clone)]
struct FieldSpan {
    simple: bool,
    elem: usize,
    instr: String,
    instr_elems: Vec<usize>,
    begin_elem: Option<usize>,
    separate_elem: Option<usize>,
    end_elem: Option<usize>,
    result_run_elems: Vec<usize>,
    begin_pos: Option<usize>,
    end_pos: Option<usize>,
}

struct FieldBuilder {
    begin_pos: usize,
    begin_elem: usize,
    separate_pos: Option<usize>,
    separate_elem: Option<usize>,
    instr: String,
    instr_elems: Vec<usize>,
}

fn paragraph_fields(dom: &Dom<'_>, runs: &[usize]) -> Vec<FieldSpan> {
    let mut spans: Vec<FieldSpan> = Vec::new();
    let mut stack: Vec<FieldBuilder> = Vec::new();
    for (pos, &run) in runs.iter().enumerate() {
        for &child in &dom.elems[run].children {
            match dom.elems[child].local.as_str() {
                "fldChar" => {
                    let kind = dom.attr(child, "fldCharType").unwrap_or("");
                    match kind {
                        "begin" => stack.push(FieldBuilder {
                            begin_pos: pos,
                            begin_elem: run,
                            separate_pos: None,
                            separate_elem: None,
                            instr: String::new(),
                            instr_elems: Vec::new(),
                        }),
                        "separate" => {
                            if let Some(top) = stack.last_mut() {
                                if top.separate_pos.is_none() {
                                    top.separate_pos = Some(pos);
                                    top.separate_elem = Some(run);
                                }
                            }
                        }
                        "end" => {
                            if let Some(top) = stack.pop() {
                                let result_run_elems = match top.separate_pos {
                                    Some(sep) if sep + 1 < pos => runs[sep + 1..pos].to_vec(),
                                    _ => Vec::new(),
                                };
                                spans.push(FieldSpan {
                                    simple: false,
                                    elem: top.begin_elem,
                                    instr: top.instr.clone(),
                                    instr_elems: top.instr_elems.clone(),
                                    begin_elem: Some(top.begin_elem),
                                    separate_elem: top.separate_elem,
                                    end_elem: Some(run),
                                    result_run_elems,
                                    begin_pos: Some(top.begin_pos),
                                    end_pos: Some(pos),
                                });
                            }
                        }
                        _ => {}
                    }
                }
                "instrText" => {
                    if let Some(top) = stack.last_mut() {
                        if top.separate_pos.is_none() {
                            top.instr.push_str(&dom.text_of(child));
                            top.instr_elems.push(child);
                        }
                    }
                }
                _ => {}
            }
        }
    }
    // Simple fields (`w:fldSimple w:instr="..."`).
    let scan_root = dom
        .elems
        .iter()
        .position(|e| e.local == "body")
        .unwrap_or(0);
    for elem in dom.descendants(scan_root) {
        if dom.elems[elem].local != "fldSimple" {
            continue;
        }
        if dom.nearest(elem, "p").is_none() {
            continue;
        }
        let instr = dom
            .attr(elem, "w:instr")
            .or_else(|| dom.attr(elem, "instr"))
            .unwrap_or("")
            .to_string();
        spans.push(FieldSpan {
            simple: true,
            elem,
            instr,
            instr_elems: Vec::new(),
            begin_elem: None,
            separate_elem: None,
            end_elem: None,
            result_run_elems: Vec::new(),
            begin_pos: None,
            end_pos: None,
        });
    }
    spans.sort_by_key(|span| match span.begin_pos {
        Some(pos) => pos,
        None => usize::MAX / 2 + dom.elems[span.elem].start,
    });
    spans
}

fn seq_name_of(instr: &str) -> Option<String> {
    let tokens: Vec<&str> = instr.split_whitespace().collect();
    for (i, token) in tokens.iter().enumerate() {
        if token.eq_ignore_ascii_case("SEQ") {
            if let Some(name) = tokens.get(i + 1) {
                if !name.starts_with('\\') {
                    let name = name.trim_matches('"');
                    if !name.is_empty() {
                        return Some(name.to_string());
                    }
                }
            }
        }
    }
    None
}

fn ref_target_of(instr: &str) -> Option<String> {
    let tokens: Vec<&str> = instr.split_whitespace().collect();
    for (i, token) in tokens.iter().enumerate() {
        if token.eq_ignore_ascii_case("REF") {
            if let Some(name) = tokens.get(i + 1) {
                let name = name.trim_matches('"');
                if !name.starts_with('\\') && !name.is_empty() {
                    return Some(name.to_string());
                }
            }
        }
    }
    None
}

fn replace_ref_target(instr: &str, new_target: &str) -> String {
    let tokens: Vec<&str> = instr.split_whitespace().collect();
    for (i, token) in tokens.iter().enumerate() {
        if token.eq_ignore_ascii_case("REF") && i + 1 < tokens.len() {
            let old = tokens[i + 1];
            if !old.starts_with('\\') {
                if let Some(pos) = instr.find(old) {
                    let mut out = String::with_capacity(instr.len() + new_target.len());
                    out.push_str(&instr[..pos]);
                    out.push_str(new_target);
                    out.push_str(&instr[pos + old.len()..]);
                    return out;
                }
            }
        }
    }
    instr.to_string()
}

fn run_props<'a>(dom: &'a Dom<'_>, run: usize) -> Option<&'a str> {
    let elem = &dom.elems[run];
    let child = elem
        .children
        .iter()
        .copied()
        .find(|&c| dom.elems[c].local == "rPr")?;
    Some(&dom.xml[dom.elems[child].start..dom.elems[child].end])
}

/// A run that holds only visible text (`w:t`), optionally with run properties.
fn plain_text_run(dom: &Dom<'_>, run: usize) -> Option<String> {
    let elem = &dom.elems[run];
    let mut text = String::new();
    let mut saw_text = false;
    for &child in &elem.children {
        match dom.elems[child].local.as_str() {
            "rPr" => {}
            "t" => {
                saw_text = true;
                text.push_str(&dom.text_of(child));
            }
            _ => return None,
        }
    }
    if saw_text {
        Some(text)
    } else {
        None
    }
}

/// Edit one field's cached result, and optionally rewrite its instruction.
fn update_field_edits(
    dom: &Dom<'_>,
    span: &FieldSpan,
    new_instr: Option<&str>,
    cached: &str,
    edits: &mut Vec<Edit>,
) {
    if let Some(instr) = new_instr {
        if span.simple {
            let e = &dom.elems[span.elem];
            let mut attrs = e.attrs.clone();
            let mut replaced = false;
            for (key, value) in attrs.iter_mut() {
                if key == "w:instr" || key == "instr" || key.rsplit(':').next() == Some("instr") {
                    *value = instr.to_string();
                    replaced = true;
                }
            }
            if !replaced {
                attrs.push(("w:instr".to_string(), instr.to_string()));
            }
            edits.push(Edit::replace(
                e.start,
                e.open_end,
                tag_xml(&e.qname, &attrs, e.self_closing),
            ));
        } else if let Some(&first) = span.instr_elems.first() {
            let e = &dom.elems[first];
            edits.push(Edit::replace(
                e.open_end,
                e.close_start,
                xml::escape_text(instr),
            ));
            for &extra in &span.instr_elems[1..] {
                let ee = &dom.elems[extra];
                edits.push(Edit::replace(ee.open_end, ee.close_start, String::new()));
            }
        } else if let Some(begin_elem) = span.begin_elem {
            let e = &dom.elems[begin_elem];
            edits.push(Edit::insert(
                e.end,
                format!(
                    "<w:r><w:instrText xml:space=\"preserve\">{}</w:instrText></w:r>",
                    xml::escape_text(instr)
                ),
            ));
        }
    }
    if span.simple {
        let e = &dom.elems[span.elem];
        if !e.self_closing {
            edits.push(Edit::replace(
                e.open_end,
                e.close_start,
                text_run(cached),
            ));
        }
        return;
    }
    let Some(end_elem) = span.end_elem else {
        return;
    };
    let end = &dom.elems[end_elem];
    if let Some(separate_elem) = span.separate_elem {
        if separate_elem == end_elem {
            // Compact field within one run: leave it alone rather than
            // cutting into the run's other children.
            return;
        }
        if !span.result_run_elems.is_empty() {
            let first = &dom.elems[*span.result_run_elems.first().unwrap()];
            let last = &dom.elems[*span.result_run_elems.last().unwrap()];
            let props = run_props(dom, span.result_run_elems[0]);
            edits.push(Edit::replace(
                first.start,
                last.end,
                text_run_with_props(cached, props),
            ));
        } else {
            let props = run_props(dom, separate_elem);
            edits.push(Edit::insert(end.start, text_run_with_props(cached, props)));
        }
    } else {
        edits.push(Edit::insert(
            end.start,
            format!(
                "<w:r><w:fldChar w:fldCharType=\"separate\"/></w:r>{}",
                text_run(cached)
            ),
        ));
    }
}

fn normalize_seq_instruction(instr: &str, seq_name: &str) -> Option<String> {
    match seq_name_of(instr) {
        Some(existing) if existing.eq_ignore_ascii_case(seq_name) => None,
        _ => Some(format!(" SEQ {seq_name} \\* ARABIC ")),
    }
}

// ---------------------------------------------------------------------------
// Equation payload updates
// ---------------------------------------------------------------------------

fn numbered_payload(
    payload: &Value,
    kind: &str,
    counter: u32,
    options: &RenumberOptions,
    bookmark: &str,
) -> CliResult<(Value, String, i64)> {
    let mut obj = EquationObject::from_payload(payload)
        .map_err(|error| CliError::failure(format!("equation payload: {error}")))?;
    let number_str = counter.to_string();
    let display = options.render(counter);
    obj.kind = kind.to_string();
    obj.numbering = Some(json!({
        "enabled": true,
        "seq_name": options.seq_name,
        "seq": options.seq_name,
        "template": options.template,
        "value": counter,
        "chapter": Value::Null,
        "number": number_str,
        "display": display,
        "bookmark": bookmark,
    }));
    obj.bump(None, None)
        .map_err(|error| CliError::failure(format!("equation payload: {error}")))?;
    let text = obj
        .to_json()
        .map_err(|error| CliError::failure(format!("equation payload: {error}")))?;
    let value: Value = serde_json::from_str(&text)
        .map_err(|error| CliError::failure(format!("equation payload: {error}")))?;
    let report = validate_payload(&value, true, None);
    if !report.ok() {
        let messages: Vec<String> = report
            .errors
            .iter()
            .map(|issue| format!("{}: {}", issue.code, issue.message))
            .collect();
        return Err(CliError::failure(format!(
            "renumbered equation {} is invalid: {}",
            obj.id,
            messages.join("; ")
        )));
    }
    let rev = obj.rev;
    Ok((value, text, rev))
}

fn store_part_for(package: &Package) -> Option<String> {
    for name in package.names() {
        if name.starts_with("customXml/")
            && name.ends_with(".xml")
            && !name.contains("/_rels/")
            && !name.contains("itemProps")
        {
            if let Some(text) = package.get_str(&name) {
                if store::is_equation_store(&text) {
                    return Some(name);
                }
            }
        }
    }
    None
}

fn update_store(
    package: &mut Package,
    updated: &BTreeMap<String, Value>,
    create_from: &BTreeMap<String, Value>,
    host: &str,
) -> CliResult<Option<String>> {
    if let Some(part) = store_part_for(package) {
        let text = package.get_str(&part).unwrap_or_default();
        let mut payloads = store::parse_store_payloads(&text);
        for (id, payload) in updated {
            if let Some(slot) = payloads
                .iter_mut()
                .find(|entry| entry.get("id").and_then(Value::as_str) == Some(id.as_str()))
            {
                *slot = payload.clone();
            } else {
                payloads.push(payload.clone());
            }
        }
        let xml_text = store::build_store_xml(&payloads)
            .map_err(|error| CliError::failure(format!("equation store: {error}")))?;
        package.set(&part, xml_text.into_bytes());
        return Ok(Some(part));
    }
    if create_from.is_empty() || host != "docx" {
        return Ok(None);
    }
    let payloads: Vec<Value> = create_from.values().cloned().collect();
    let xml_text = store::build_store_xml(&payloads)
        .map_err(|error| CliError::failure(format!("equation store: {error}")))?;
    let mut used = std::collections::BTreeSet::new();
    for name in package.names() {
        for prefix in ["customXml/item", "customXml/itemProps"] {
            if let Some(rest) = name.strip_prefix(prefix) {
                if let Some(index) = rest
                    .strip_suffix(".xml")
                    .and_then(|s| s.parse::<usize>().ok())
                {
                    used.insert(index);
                }
            }
        }
    }
    let mut index = 1usize;
    while used.contains(&index) {
        index += 1;
    }
    let part = format!("customXml/item{index}.xml");
    let props = format!("customXml/itemProps{index}.xml");
    let rels = format!("customXml/_rels/item{index}.xml.rels");
    package.set(&part, xml_text.into_bytes());
    let ids: Vec<&str> = payloads
        .iter()
        .filter_map(|payload| payload.get("id").and_then(Value::as_str))
        .collect();
    package.set(
        &props,
        store::build_item_props_xml(&store::deterministic_item_id(&ids)).into_bytes(),
    );
    package.set(&rels, store::build_item_rels_xml(index).into_bytes());
    let mut content_types = package.get_str("[Content_Types].xml").unwrap_or_default();
    ensure_override_content_type(&mut content_types, &part, "application/xml");
    ensure_override_content_type(&mut content_types, &props, CT_CUSTOM_XML_PROPS);
    package.set("[Content_Types].xml", content_types.into_bytes());
    let rels_part = "word/_rels/document.xml.rels".to_string();
    let mut doc_rels = package.get_str(&rels_part).unwrap_or_default();
    let target = format!("../{part}");
    let _ = add_relationship(&mut doc_rels, opc::RT_CUSTOM_XML, &target);
    package.set(&rels_part, doc_rels.into_bytes());
    Ok(Some(part))
}

// ---------------------------------------------------------------------------
// Relationship parts
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Default)]
struct Rel {
    #[allow(dead_code)]
    rel_type: String,
    target: String,
}

fn parse_rels(rels_xml: &str) -> BTreeMap<String, Rel> {
    let mut out = BTreeMap::new();
    for tag in xml::find_tags(rels_xml, "Relationship") {
        if tag.starts_with("</") {
            continue;
        }
        let attrs = xml::parse_attrs(tag);
        let Some(id) = xml::attr(&attrs, "Id") else {
            continue;
        };
        out.insert(
            id.to_string(),
            Rel {
                rel_type: xml::attr(&attrs, "Type").unwrap_or("").to_string(),
                target: xml::attr(&attrs, "Target").unwrap_or("").to_string(),
            },
        );
    }
    out
}

fn rels_part_name(part: &str) -> String {
    match part.rfind('/') {
        Some(pos) => format!("{}/_rels/{}.rels", &part[..pos], &part[pos + 1..]),
        None => format!("_rels/{part}.rels"),
    }
}

fn is_formularly_progid(progid: &str) -> bool {
    progid.eq_ignore_ascii_case(object::PROGID)
        || progid.eq_ignore_ascii_case("Formularly.Equation.1")
}

fn max_bookmark_id(dom: &Dom<'_>) -> u64 {
    let mut max = 0u64;
    for elem in &dom.elems {
        if elem.local != "bookmarkStart" {
            continue;
        }
        let id = elem
            .attrs
            .iter()
            .find(|(n, _)| n == "w:id" || n.rsplit(':').next() == Some("id"))
            .and_then(|(_, v)| v.parse::<u64>().ok());
        if let Some(id) = id {
            max = max.max(id);
        }
    }
    max
}

fn is_number_bookmark_name(name: &str) -> bool {
    ["meqnum_", "feqnum_", "eqenum_", "eqnum_", "eqe_"]
        .iter()
        .any(|prefix| name.starts_with(prefix))
}

/// Text column width in twips, read from the page setup properties.
fn content_width_twips(document_xml: &str) -> i64 {
    let mut page_width = 12240i64;
    let mut left = 1440i64;
    let mut right = 1440i64;
    for tag in xml::find_tags(document_xml, "pgSz") {
        if tag.starts_with("</") {
            continue;
        }
        let attrs = xml::parse_attrs(tag);
        if let Some(w) = xml::attr_local(&attrs, "w").and_then(|v| v.parse::<i64>().ok()) {
            page_width = w;
        }
    }
    for tag in xml::find_tags(document_xml, "pgMar") {
        if tag.starts_with("</") {
            continue;
        }
        let attrs = xml::parse_attrs(tag);
        if let Some(v) = xml::attr_local(&attrs, "left").and_then(|v| v.parse::<i64>().ok()) {
            left = v;
        }
        if let Some(v) = xml::attr_local(&attrs, "right").and_then(|v| v.parse::<i64>().ok()) {
            right = v;
        }
    }
    (page_width - left - right).max(2000)
}

// ---------------------------------------------------------------------------
// DOCX renumbering
// ---------------------------------------------------------------------------

fn renumber_docx(package: &mut Package, options: &RenumberOptions) -> CliResult<Value> {
    let document_xml = package
        .get_str("word/document.xml")
        .ok_or_else(|| CliError::failure("document has no word/document.xml".to_string()))?;
    let doc_rels_xml = package
        .get_str("word/_rels/document.xml.rels")
        .unwrap_or_default();
    let rels = parse_rels(&doc_rels_xml);
    let dom = Dom::parse(&document_xml);
    let mut next_bookmark_id = max_bookmark_id(&dom) + 1;

    let mut edits: Vec<Edit> = Vec::new();
    let mut updated_payloads: BTreeMap<String, Value> = BTreeMap::new();
    let mut all_payloads: BTreeMap<String, Value> = BTreeMap::new();
    let mut bookmark_values: BTreeMap<String, (String, String)> = BTreeMap::new();
    let mut bookmark_renames: BTreeMap<String, String> = BTreeMap::new();
    let mut assigned: Vec<Value> = Vec::new();
    let mut skipped: Vec<Value> = Vec::new();
    let mut skipped_inline = 0usize;
    let mut skipped_unnumbered = 0usize;
    let mut counter: u32 = 0;

    let paragraphs: Vec<usize> = (0..dom.elems.len())
        .filter(|&idx| dom.elems[idx].local == "p")
        .collect();

    for paragraph in paragraphs {
        let runs = paragraph_runs(&dom, paragraph);
        if runs.is_empty() {
            continue;
        }
        let fields = paragraph_fields(&dom, &runs);
        let seq_fields: Vec<&FieldSpan> = fields
            .iter()
            .filter(|span| {
                seq_name_of(&span.instr)
                    .map(|name| name.eq_ignore_ascii_case(&options.seq_name))
                    .unwrap_or(false)
            })
            .collect();
        let objects: Vec<usize> = dom
            .elements_named(paragraph, "object")
            .into_iter()
            .filter(|&object_elem| {
                dom.elements_named(object_elem, "OLEObject")
                    .iter()
                    .any(|&ole| {
                        let attrs = &dom.elems[ole].attrs;
                        let progid = attrs
                            .iter()
                            .find(|(n, _)| n.eq_ignore_ascii_case("ProgID"))
                            .map(|(_, v)| v.as_str())
                            .unwrap_or("");
                        is_formularly_progid(progid)
                    })
            })
            .collect();
        if objects.is_empty() {
            continue;
        }
        let mut seq_used = false;
        for object_elem in objects {
            let Some(ole_elem) = dom
                .elements_named(object_elem, "OLEObject")
                .into_iter()
                .find(|&ole| {
                    let attrs = &dom.elems[ole].attrs;
                    let progid = attrs
                        .iter()
                        .find(|(n, _)| n.eq_ignore_ascii_case("ProgID"))
                        .map(|(_, v)| v.as_str())
                        .unwrap_or("");
                    is_formularly_progid(progid)
                })
            else {
                continue;
            };
            let Some(rid) = dom.attr(ole_elem, "r:id").or_else(|| dom.attr(ole_elem, "id")) else {
                continue;
            };
            let Some(rel) = rels.get(rid) else {
                continue;
            };
            let ole_part = opc::resolve_target("word/document.xml", &rel.target);
            let Some(ole_bytes) = package.get(&ole_part).map(|b| b.to_vec()) else {
                continue;
            };
            let payload_json = cfb::extract_equation_json(&ole_bytes);
            let payload: Value = match payload_json
                .as_deref()
                .and_then(|text| serde_json::from_str::<Value>(text).ok())
            {
                Some(value) => value,
                None => continue,
            };
            let id = payload
                .get("id")
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_string();
            if id.is_empty() {
                continue;
            }
            let kind = payload
                .get("kind")
                .and_then(Value::as_str)
                .unwrap_or("display")
                .to_string();
            all_payloads.insert(id.clone(), payload.clone());
            if kind == "inline" {
                skipped_inline += 1;
                skipped.push(json!({ "id": id, "kind": kind, "reason": "inline" }));
                continue;
            }
            let numbered =
                !seq_fields.is_empty() || object::is_numbered(&payload) || options.all_display;
            if !numbered {
                skipped_unnumbered += 1;
                skipped.push(json!({ "id": id, "kind": kind, "reason": "not_numbered" }));
                continue;
            }
            counter += 1;
            let display = options.render(counter);
            let bookmark = payload
                .get("numbering")
                .and_then(|n| n.get("bookmark"))
                .and_then(Value::as_str)
                .filter(|name| name.starts_with("meqnum_") && name.chars().count() <= 40)
                .map(str::to_string)
                .unwrap_or_else(|| object::bookmark_for(&id, true));
            let number_str = counter.to_string();
            let (pre, suf) = formularly_ooxml::numbering::template_parts(&options.template);

            if !seq_used && !seq_fields.is_empty() {
                seq_used = true;
                for span in &seq_fields {
                    let new_instr = normalize_seq_instruction(&span.instr, &options.seq_name);
                    update_field_edits(&dom, span, new_instr.as_deref(), &number_str, &mut edits);
                }
                let primary = seq_fields[0];
                let begin_pos = primary.begin_pos.unwrap_or(0);
                let end_pos = primary.end_pos.unwrap_or(begin_pos);
                // Locate the number bookmark in this paragraph.
                let mut bookmark_start: Option<usize> = None;
                for elem in dom.elements_named(paragraph, "bookmarkStart") {
                    if let Some(name) = dom.attr(elem, "name") {
                        if name == bookmark || is_number_bookmark_name(name) {
                            bookmark_start = Some(elem);
                            break;
                        }
                    }
                }
                let mut bookmark_end: Option<usize> = None;
                if let Some(bs) = bookmark_start {
                    let bs_id = dom.attr(bs, "id").unwrap_or("").to_string();
                    bookmark_end = dom
                        .elements_named(paragraph, "bookmarkEnd")
                        .into_iter()
                        .find(|&be| dom.attr(be, "id").map(|id| id == bs_id).unwrap_or(false));
                }
                // Prefix run (immediately before the field) and suffix run
                // (immediately after) carry the template literals.
                let prev_plain = begin_pos
                    .checked_sub(1)
                    .and_then(|pos| runs.get(pos).copied())
                    .filter(|&run| plain_text_run(&dom, run).is_some());
                let next_plain = end_pos
                    .checked_add(1)
                    .and_then(|pos| runs.get(pos).copied())
                    .filter(|&run| plain_text_run(&dom, run).is_some());
                let begin_elem = primary.begin_elem.unwrap_or(paragraph);
                let end_elem = primary.end_elem.unwrap_or(begin_elem);

                // Rename an existing number bookmark when its name is stale.
                if let Some(bs) = bookmark_start {
                    let old_name = dom.attr(bs, "name").unwrap_or("").to_string();
                    if !old_name.is_empty() && old_name != bookmark {
                        edits.push(Edit::replace(
                            dom.elems[bs].start,
                            dom.elems[bs].open_end,
                            tag_with_attr(&dom, bs, "w:name", &bookmark),
                        ));
                        bookmark_renames.insert(old_name, bookmark.clone());
                    }
                }
                // Wrap the number in a bookmark when the paragraph has none.
                let creating_bookmark = bookmark_start.is_none() && bookmark_end.is_none();
                let start_at = prev_plain
                    .map(|run| dom.elems[run].start)
                    .unwrap_or(dom.elems[begin_elem].start);
                let end_at = next_plain
                    .map(|run| dom.elems[run].end)
                    .unwrap_or(dom.elems[end_elem].end);
                if creating_bookmark {
                    let id_value = next_bookmark_id;
                    next_bookmark_id += 1;
                    edits.push(Edit::insert(
                        start_at,
                        format!(
                            "<w:bookmarkStart w:id=\"{id_value}\" w:name=\"{}\"/>",
                            xml::escape_attr(&bookmark)
                        ),
                    ));
                }

                // Apply literal prefix and suffix around the field.
                if let Some(prev_run) = prev_plain {
                    let existing = plain_text_run(&dom, prev_run).unwrap_or_default();
                    if pre.is_empty() {
                        edits.push(Edit::replace(
                            dom.elems[prev_run].start,
                            dom.elems[prev_run].end,
                            String::new(),
                        ));
                    } else if existing != pre {
                        let t_elems = dom.elements_named(prev_run, "t");
                        if let Some(&t_elem) = t_elems.first() {
                            edits.push(Edit::replace(
                                dom.elems[t_elem].open_end,
                                dom.elems[t_elem].close_start,
                                xml::escape_text(&pre),
                            ));
                        }
                    }
                } else if !pre.is_empty() && bookmark_start.is_some() {
                    edits.push(Edit::insert(dom.elems[begin_elem].start, text_run(&pre)));
                } else if !pre.is_empty() {
                    edits.push(Edit::insert(dom.elems[begin_elem].start, text_run(&pre)));
                }
                if let Some(next_run) = next_plain {
                    let existing = plain_text_run(&dom, next_run).unwrap_or_default();
                    if suf.is_empty() {
                        edits.push(Edit::replace(
                            dom.elems[next_run].start,
                            dom.elems[next_run].end,
                            String::new(),
                        ));
                    } else if existing != suf {
                        let t_elems = dom.elements_named(next_run, "t");
                        if let Some(&t_elem) = t_elems.first() {
                            edits.push(Edit::replace(
                                dom.elems[t_elem].open_end,
                                dom.elems[t_elem].close_start,
                                xml::escape_text(&suf),
                            ));
                        }
                    }
                } else if !suf.is_empty() {
                    edits.push(Edit::insert(dom.elems[end_elem].end, text_run(&suf)));
                }
                if creating_bookmark {
                    let id_value = next_bookmark_id - 1;
                    edits.push(Edit::insert(
                        end_at,
                        format!("<w:bookmarkEnd w:id=\"{id_value}\"/>"),
                    ));
                }
            } else {
                // Numbered display equation without a SEQ field: give the
                // paragraph the centre/right tab stops and append the number
                // runs at the end of the paragraph.
                let id_value = next_bookmark_id;
                next_bookmark_id += 1;
                let width = content_width_twips(&document_xml);
                let (centre, right) = (width / 2, width);
                let tabs_xml = format!(
                    "<w:tabs><w:tab w:val=\"center\" w:pos=\"{centre}\"/><w:tab w:val=\"right\" w:pos=\"{right}\"/></w:tabs>"
                );
                let ppr = dom.child_named(paragraph, "pPr");
                let has_tabs = ppr
                    .map(|pr| dom.child_named(pr, "tabs").is_some())
                    .unwrap_or(false);
                if !has_tabs {
                    match ppr {
                        Some(pr) if dom.elems[pr].self_closing => edits.push(Edit::replace(
                            dom.elems[pr].start,
                            dom.elems[pr].end,
                            format!("<w:pPr>{tabs_xml}</w:pPr>"),
                        )),
                        Some(pr) => edits.push(Edit::insert(dom.elems[pr].open_end, tabs_xml)),
                        None => edits.push(Edit::insert(
                            dom.elems[paragraph].open_end,
                            format!("<w:pPr>{tabs_xml}</w:pPr>"),
                        )),
                    }
                }
                if let Some(pr) = ppr {
                    if let Some(jc) = dom.child_named(pr, "jc") {
                        if dom.attr(jc, "val") == Some("center") {
                            edits.push(Edit::replace(
                                dom.elems[jc].start,
                                dom.elems[jc].end,
                                String::new(),
                            ));
                        }
                    }
                }
                let has_tab_before = dom
                    .descendants(paragraph)
                    .into_iter()
                    .filter(|&c| dom.elems[c].local == "tab")
                    .any(|c| dom.elems[c].start < dom.elems[object_elem].start);
                if !has_tab_before {
                    let object_run = dom.nearest(object_elem, "r").unwrap_or(object_elem);
                    edits.push(Edit::insert(dom.elems[object_run].start, tab_run()));
                }
                let mut runs_xml = String::new();
                runs_xml.push_str(&tab_run());
                runs_xml.push_str(&format!(
                    "<w:bookmarkStart w:id=\"{id_value}\" w:name=\"{}\"/>",
                    xml::escape_attr(&bookmark)
                ));
                if !pre.is_empty() {
                    runs_xml.push_str(&text_run(&pre));
                }
                runs_xml.push_str(&seq_field(&options.seq_name, counter));
                if !suf.is_empty() {
                    runs_xml.push_str(&text_run(&suf));
                }
                runs_xml.push_str(&format!("<w:bookmarkEnd w:id=\"{id_value}\"/>"));
                if !dom.elems[paragraph].self_closing {
                    edits.push(Edit::insert(dom.elems[paragraph].close_start, runs_xml));
                }
            }

            // Update the payload record (revision, numbering, hashes).
            let (new_payload, new_json, new_rev) =
                numbered_payload(&payload, "display", counter, options, &bookmark)?;
            let old_rev = payload.get("rev").and_then(Value::as_i64).unwrap_or(1);
            // Rebuild the embedded compound file with the same preview.
            let preview = cfb::read_cfb(&ole_bytes)
                .ok()
                .and_then(|file| file.stream(object::OLE_PREVIEW_STREAM).map(|b| b.to_vec()));
            let new_ole = cfb::build_equation_ole(&new_json, preview.as_deref())
                .map_err(|error| CliError::failure(format!("equation object {id}: {error}")))?;
            package.set(&ole_part, new_ole);
            // Keep the picture title revision in step with the payload.
            if new_rev != old_rev {
                for image in dom.elements_named(object_elem, "imagedata") {
                    if let Some(title) = dom.attr(image, "o:title") {
                        if title == object::alt_text_for(&id, old_rev) {
                            edits.push(Edit::replace(
                                dom.elems[image].start,
                                dom.elems[image].open_end,
                                tag_with_attr(
                                    &dom,
                                    image,
                                    "o:title",
                                    &object::alt_text_for(&id, new_rev),
                                ),
                            ));
                        }
                    }
                }
            }
            updated_payloads.insert(id.clone(), new_payload.clone());
            all_payloads.insert(id.clone(), new_payload);
            bookmark_values.insert(bookmark.clone(), (number_str.clone(), display.clone()));
            assigned.push(json!({
                "id": id,
                "number": counter,
                "display": display,
                "bookmark": bookmark,
                "kind": "display",
                "rev": new_rev,
                "part": "word/document.xml",
            }));
        }
    }

    // Cross-references in the main document.
    let refs_updated = collect_ref_edits(
        &dom,
        &mut edits,
        &bookmark_values,
        &bookmark_renames,
        options.ref_value,
    );

    if !edits.is_empty() {
        let updated_xml = apply_edits(&document_xml, edits);
        package.set("word/document.xml", updated_xml.into_bytes());
    }

    // Cross-references in headers, footers and notes.
    let mut extra_parts = 0usize;
    let story_parts: Vec<String> = package
        .names()
        .into_iter()
        .filter(|name| {
            name != "word/document.xml"
                && (name == "word/footnotes.xml"
                    || name == "word/endnotes.xml"
                    || name == "word/comments.xml"
                    || (name.starts_with("word/header") && name.ends_with(".xml"))
                    || (name.starts_with("word/footer") && name.ends_with(".xml")))
        })
        .collect();
    let mut extra_refs = 0usize;
    for part in story_parts {
        let Some(text) = package.get_str(&part) else {
            continue;
        };
        let part_dom = Dom::parse(&text);
        let mut part_edits = Vec::new();
        let count = collect_ref_edits(
            &part_dom,
            &mut part_edits,
            &bookmark_values,
            &bookmark_renames,
            options.ref_value,
        );
        if !part_edits.is_empty() {
            let updated = apply_edits(&text, part_edits);
            package.set(&part, updated.into_bytes());
            extra_parts += 1;
            extra_refs += count;
        }
    }

    let store_part = update_store(package, &updated_payloads, &all_payloads, "docx")?;
    let changed = counter > 0 || refs_updated > 0 || extra_refs > 0;
    Ok(json!({
        "assigned": assigned,
        "count": assigned.len(),
        "changed": changed,
        "refs_updated": refs_updated + extra_refs,
        "skipped_inline": skipped_inline,
        "skipped_unnumbered": skipped_unnumbered,
        "skipped": skipped,
        "store": store_part,
        "extra_parts": extra_parts,
        "seq": options.seq_name,
    }))
}

fn collect_ref_edits(
    dom: &Dom<'_>,
    edits: &mut Vec<Edit>,
    bookmark_values: &BTreeMap<String, (String, String)>,
    bookmark_renames: &BTreeMap<String, String>,
    ref_value: RefValue,
) -> usize {
    let mut count = 0usize;
    let paragraphs: Vec<usize> = (0..dom.elems.len())
        .filter(|&idx| dom.elems[idx].local == "p")
        .collect();
    for paragraph in paragraphs {
        let runs = paragraph_runs(dom, paragraph);
        if runs.is_empty() {
            continue;
        }
        let fields = paragraph_fields(dom, &runs);
        for span in &fields {
            let Some(target) = ref_target_of(&span.instr) else {
                continue;
            };
            let renamed = bookmark_renames.get(&target).cloned();
            let final_target = renamed.clone().unwrap_or_else(|| target.clone());
            let Some((number_str, display)) = bookmark_values.get(&final_target) else {
                continue;
            };
            let new_instr = renamed
                .as_ref()
                .map(|name| replace_ref_target(&span.instr, name));
            let cached = match ref_value {
                RefValue::Display => display.clone(),
                RefValue::Number => number_str.clone(),
            };
            update_field_edits(dom, span, new_instr.as_deref(), &cached, edits);
            count += 1;
        }
    }
    count
}

// ---------------------------------------------------------------------------
// PPTX renumbering
// ---------------------------------------------------------------------------

fn pptx_slide_parts(package: &Package) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    let presentation = package.get_str("ppt/presentation.xml").unwrap_or_default();
    let rels = parse_rels(
        &package
            .get_str("ppt/_rels/presentation.xml.rels")
            .unwrap_or_default(),
    );
    let dom = Dom::parse(&presentation);
    if !dom.elems.is_empty() {
        for sld in dom.elements_named(0, "sldId") {
            if let Some(rid) = dom.attr(sld, "r:id") {
                if let Some(rel) = rels.get(rid) {
                    let part = opc::resolve_target("ppt/presentation.xml", &rel.target);
                    if package.contains(&part) && !out.contains(&part) {
                        out.push(part);
                    }
                }
            }
        }
    }
    if out.is_empty() {
        let mut slides: Vec<(usize, String)> = package
            .names()
            .into_iter()
            .filter_map(|name| {
                if name.starts_with("ppt/slides/_rels/") {
                    return None;
                }
                let rest = name.strip_prefix("ppt/slides/slide")?;
                let num = rest.strip_suffix(".xml")?.parse::<usize>().ok()?;
                Some((num, name))
            })
            .collect();
        slides.sort();
        out = slides.into_iter().map(|(_, name)| name).collect();
    }
    out
}

fn pptx_slide_size(package: &Package) -> (i64, i64) {
    let presentation = package.get_str("ppt/presentation.xml").unwrap_or_default();
    let dom = Dom::parse(&presentation);
    for elem in &dom.elems {
        if elem.local != "sldSz" {
            continue;
        }
        let get = |name: &str| -> Option<i64> {
            elem.attrs
                .iter()
                .find(|(k, _)| k == name)
                .and_then(|(_, v)| v.parse::<i64>().ok())
        };
        if let (Some(w), Some(h)) = (get("cx"), get("cy")) {
            if w > 0 && h > 0 {
                return (w, h);
            }
        }
    }
    (9_144_000, 6_858_000)
}

fn max_shape_id(dom: &Dom<'_>) -> u32 {
    let mut max = 1u32;
    for elem in &dom.elems {
        if elem.local != "cNvPr" {
            continue;
        }
        if let Some(id) = elem
            .attrs
            .iter()
            .find(|(k, _)| k == "id")
            .and_then(|(_, v)| v.parse::<u32>().ok())
        {
            max = max.max(id);
        }
    }
    max
}

fn pptx_number_box_xml(
    shape_id: u32,
    id: &str,
    display: &str,
    x: i64,
    y: i64,
    cx: i64,
    cy: i64,
) -> String {
    let id_attr = xml::escape_attr(id);
    let display_attr = xml::escape_attr(display);
    let display_text = xml::escape_text(display);
    format!(
        "<p:sp><p:nvSpPr><p:cNvPr id=\"{shape_id}\" name=\"Formularly Equation Number {id_attr}\" descr=\"Equation number {display_attr}\"/><p:cNvSpPr txBox=\"1\"/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x=\"{x}\" y=\"{y}\"/><a:ext cx=\"{cx}\" cy=\"{cy}\"/></a:xfrm><a:prstGeom prst=\"rect\"><a:avLst/></a:prstGeom><a:noFill/></p:spPr><p:txBody><a:bodyPr wrap=\"none\" lIns=\"0\" tIns=\"0\" rIns=\"0\" bIns=\"0\" anchor=\"ctr\"><a:noAutofit/></a:bodyPr><a:lstStyle/><a:p><a:pPr algn=\"r\"/><a:r><a:rPr lang=\"en-US\" sz=\"1800\" dirty=\"0\"/><a:t xml:space=\"preserve\">{display_text}</a:t></a:r></a:p></p:txBody></p:sp>"
    )
}

fn renumber_pptx(package: &mut Package, options: &RenumberOptions) -> CliResult<Value> {
    let slides = pptx_slide_parts(package);
    let (slide_width, _slide_height) = pptx_slide_size(package);
    let mut assigned: Vec<Value> = Vec::new();
    let mut skipped: Vec<Value> = Vec::new();
    let mut skipped_inline = 0usize;
    let mut skipped_unnumbered = 0usize;
    let mut updated_payloads: BTreeMap<String, Value> = BTreeMap::new();
    let mut counter: u32 = 0;

    for (slide_index, part) in slides.iter().enumerate() {
        let slide_xml = package.get_str(part).unwrap_or_default();
        if slide_xml.is_empty() {
            continue;
        }
        let dom = Dom::parse(&slide_xml);
        let rels = parse_rels(&package.get_str(&rels_part_name(part)).unwrap_or_default());
        let mut edits: Vec<Edit> = Vec::new();
        let mut next_shape_id = max_shape_id(&dom) + 1;
        let frames: Vec<usize> = (0..dom.elems.len())
            .filter(|&idx| dom.elems[idx].local == "graphicFrame")
            .collect();
        for frame in frames {
            let Some(cnv) = dom
                .descendants(frame)
                .into_iter()
                .find(|&c| dom.elems[c].local == "cNvPr")
            else {
                continue;
            };
            let name = dom.attr(cnv, "name").unwrap_or("").to_string();
            let Some(id) = name.strip_prefix("Formularly Equation ").map(str::to_string) else {
                continue;
            };
            if !id.starts_with("eq_") {
                continue;
            }
            let shape_id = dom
                .attr(cnv, "id")
                .and_then(|v| v.parse::<u32>().ok())
                .unwrap_or(0);
            let ole_rid = dom
                .descendants(frame)
                .into_iter()
                .find(|&c| dom.elems[c].local == "oleObj")
                .and_then(|ole| dom.attr(ole, "r:id").map(str::to_string));
            let Some(ole_rid) = ole_rid else {
                continue;
            };
            let Some(ole_rel) = rels.get(&ole_rid) else {
                continue;
            };
            let ole_part = opc::resolve_target(part, &ole_rel.target);
            let Some(ole_bytes) = package.get(&ole_part).map(|b| b.to_vec()) else {
                continue;
            };
            let Ok(parsed_ole) = pptx::parse_equation_ole(&ole_bytes) else {
                continue;
            };
            let Ok(payload) = serde_json::from_str::<Value>(&parsed_ole.payload_json) else {
                continue;
            };
            let kind = payload
                .get("kind")
                .and_then(Value::as_str)
                .unwrap_or("display")
                .to_string();
            if kind == "inline" {
                skipped_inline += 1;
                skipped.push(json!({ "id": id, "kind": kind, "reason": "inline", "slide": slide_index }));
                continue;
            }
            let companion_name = format!("Formularly Equation Number {id}");
            let legacy_name = format!("feqnum_{}", object::id_core(&id));
            let companion = (0..dom.elems.len())
                .filter(|&idx| dom.elems[idx].local == "sp")
                .find(|&sp| {
                    dom.descendants(sp)
                        .into_iter()
                        .find(|&c| dom.elems[c].local == "cNvPr")
                        .and_then(|c| dom.attr(c, "name"))
                        .map(|n| n == companion_name || n == legacy_name)
                        .unwrap_or(false)
                });
            let numbered =
                companion.is_some() || object::is_numbered(&payload) || options.all_display;
            if !numbered {
                skipped_unnumbered += 1;
                skipped.push(json!({ "id": id, "kind": kind, "reason": "not_numbered", "slide": slide_index }));
                continue;
            }
            counter += 1;
            let display = options.render(counter);
            let xfrm = dom.child_named(frame, "xfrm");
            let geometry = xfrm.and_then(|xfrm| {
                let off = dom.child_named(xfrm, "off");
                let ext = dom.child_named(xfrm, "ext");
                let get = |elem: Option<usize>, key: &str, default: i64| -> i64 {
                    elem.and_then(|e| dom.attr(e, key))
                        .and_then(|v| v.parse::<i64>().ok())
                        .unwrap_or(default)
                };
                Some((
                    get(off, "x", 0),
                    get(off, "y", 0),
                    get(ext, "cx", 1).max(1),
                    get(ext, "cy", 1).max(1),
                ))
            });
            let (x, y, cx, cy) = geometry.unwrap_or((914_400, 914_400, 914_400, 457_200));
            let _ = (x, cx);

            if let Some(companion) = companion {
                // Rewrite the text runs of the existing number box.
                let texts: Vec<usize> = dom.elements_named(companion, "t");
                if let Some(&first) = texts.first() {
                    edits.push(Edit::replace(
                        dom.elems[first].open_end,
                        dom.elems[first].close_start,
                        xml::escape_text(&display),
                    ));
                    for &extra in &texts[1..] {
                        edits.push(Edit::replace(
                            dom.elems[extra].open_end,
                            dom.elems[extra].close_start,
                            String::new(),
                        ));
                    }
                } else if !dom.elems[companion].self_closing {
                    let insert_at = dom.xml[dom.elems[companion].start..dom.elems[companion].end]
                        .find("</a:p>")
                        .map(|pos| dom.elems[companion].start + pos)
                        .unwrap_or(dom.elems[companion].close_start);
                    edits.push(Edit::insert(
                        insert_at,
                        format!(
                            "<a:r><a:rPr lang=\"en-US\"/><a:t xml:space=\"preserve\">{}</a:t></a:r>",
                            xml::escape_text(&display)
                        ),
                    ));
                }
                if let Some(cnv) = dom
                    .descendants(companion)
                    .into_iter()
                    .find(|&c| dom.elems[c].local == "cNvPr")
                {
                    if dom.attr(cnv, "descr").is_some() {
                        edits.push(Edit::replace(
                            dom.elems[cnv].start,
                            dom.elems[cnv].open_end,
                            tag_with_attr(&dom, cnv, "descr", &format!("Equation number {display}")),
                        ));
                    }
                }
            } else {
                let number_x = slide_width - 457_200 - 914_400;
                let number_box =
                    pptx_number_box_xml(next_shape_id, &id, &display, number_x, y, 914_400, cy);
                next_shape_id += 1;
                edits.push(Edit::insert(dom.elems[frame].end, number_box));
            }

            let bookmark = object::bookmark_for(&id, true);
            let (new_payload, new_json, new_rev) =
                numbered_payload(&payload, "display", counter, options, &bookmark)?;
            let preview = parsed_ole.preview.clone().or_else(|| {
                dom.descendants(frame)
                    .into_iter()
                    .find(|&c| dom.elems[c].local == "blip")
                    .and_then(|blip| dom.attr(blip, "r:embed").map(str::to_string))
                    .and_then(|rid| rels.get(&rid))
                    .map(|rel| opc::resolve_target(part, &rel.target))
                    .and_then(|media| package.get(&media).map(|b| b.to_vec()))
            });
            let new_ole = pptx::build_equation_ole(&new_json, preview.as_deref())
                .map_err(|error| CliError::failure(format!("equation object {id}: {error}")))?;
            package.set(&ole_part, new_ole);
            updated_payloads.insert(id.clone(), new_payload);
            assigned.push(json!({
                "id": id,
                "number": counter,
                "display": display,
                "slide": slide_index,
                "part": part,
                "shape_id": shape_id,
                "ole_part": ole_part,
                "rev": new_rev,
                "bookmark": bookmark,
                "kind": "display",
            }));
        }
        if !edits.is_empty() {
            let updated = apply_edits(&slide_xml, edits);
            package.set(part, updated.into_bytes());
        }
    }

    let store_part = update_store(package, &updated_payloads, &updated_payloads, "pptx")?;
    Ok(json!({
        "assigned": assigned,
        "count": assigned.len(),
        "changed": counter > 0,
        "refs_updated": 0,
        "skipped_inline": skipped_inline,
        "skipped_unnumbered": skipped_unnumbered,
        "skipped": skipped,
        "store": store_part,
        "slides": slides.len(),
        "seq": options.seq_name,
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn template_rendering_and_validation() {
        let options = RenumberOptions::default();
        assert_eq!(options.render(1), "(1)");
        assert_eq!(options.render(12), "(12)");
        let other = RenumberOptions {
            template: "[{n}]".to_string(),
            ..RenumberOptions::default()
        };
        assert_eq!(other.render(3), "[3]");
        assert!(other.validate().is_ok());
        let bad = RenumberOptions {
            template: "no placeholder".to_string(),
            ..RenumberOptions::default()
        };
        assert_eq!(bad.validate().unwrap_err().code, 2);
        let repeated = RenumberOptions {
            template: "{n}+{n}".to_string(),
            ..RenumberOptions::default()
        };
        assert_eq!(repeated.validate().unwrap_err().code, 2);
        let bad_seq = RenumberOptions {
            seq_name: "1bad".to_string(),
            ..RenumberOptions::default()
        };
        assert_eq!(bad_seq.validate().unwrap_err().code, 2);
    }

    #[test]
    fn edits_apply_in_original_coordinates() {
        let text = "abcdef";
        let edits = vec![
            Edit::replace(1, 3, "XY"),
            Edit::insert(4, "!"),
            Edit::insert(1, "["),
        ];
        assert_eq!(apply_edits(text, edits), "a[XYd!ef");
    }

    #[test]
    fn dom_parses_elements_and_text() {
        let xml_text = r#"<?xml version="1.0"?><w:p xmlns:w="W"><w:r><w:t>a &amp; b</w:t></w:r><w:r><w:tab/></w:r></w:p>"#;
        let dom = Dom::parse(xml_text);
        let paragraphs: Vec<usize> = (0..dom.elems.len())
            .filter(|&i| dom.elems[i].local == "p")
            .collect();
        assert_eq!(paragraphs.len(), 1);
        let runs = paragraph_runs(&dom, paragraphs[0]);
        assert_eq!(runs.len(), 2);
        assert_eq!(plain_text_run(&dom, runs[0]).as_deref(), Some("a & b"));
        assert_eq!(plain_text_run(&dom, runs[1]), None);
        assert_eq!(dom.text_of(paragraphs[0]), "a & b");
    }

    #[test]
    fn field_spans_detect_seq_and_ref_instructions() {
        let xml_text = concat!(
            r#"<w:p xmlns:w="W">"#,
            r#"<w:r><w:fldChar w:fldCharType="begin"/></w:r>"#,
            r#"<w:r><w:instrText xml:space="preserve"> SEQ Equation \* ARABIC </w:instrText></w:r>"#,
            r#"<w:r><w:fldChar w:fldCharType="separate"/></w:r>"#,
            r#"<w:r><w:t>7</w:t></w:r>"#,
            r#"<w:r><w:fldChar w:fldCharType="end"/></w:r>"#,
            r#"<w:r><w:fldChar w:fldCharType="begin"/></w:r>"#,
            r#"<w:r><w:instrText xml:space="preserve"> REF meqnum_ABC \h </w:instrText></w:r>"#,
            r#"<w:r><w:fldChar w:fldCharType="separate"/></w:r>"#,
            r#"<w:r><w:t>(7)</w:t></w:r>"#,
            r#"<w:r><w:fldChar w:fldCharType="end"/></w:r>"#,
            r#"</w:p>"#,
        );
        let dom = Dom::parse(xml_text);
        let runs = paragraph_runs(&dom, 0);
        let fields = paragraph_fields(&dom, &runs);
        assert_eq!(fields.len(), 2);
        assert_eq!(seq_name_of(&fields[0].instr).as_deref(), Some("Equation"));
        assert_eq!(ref_target_of(&fields[1].instr).as_deref(), Some("meqnum_ABC"));
        assert_eq!(fields[0].result_run_elems.len(), 1);
        assert_eq!(dom.text_of(fields[0].result_run_elems[0]), "7");
        assert_eq!(
            replace_ref_target(&fields[1].instr, "meqnum_NEW"),
            " REF meqnum_NEW \\h "
        );
    }

    #[test]
    fn seq_result_runs_are_rewritten() {
        let xml_text = concat!(
            r#"<w:p xmlns:w="W"><w:r><w:fldChar w:fldCharType="begin"/></w:r>"#,
            r#"<w:r><w:instrText xml:space="preserve"> SEQ Equation \* ARABIC </w:instrText></w:r>"#,
            r#"<w:r><w:fldChar w:fldCharType="separate"/></w:r>"#,
            r#"<w:r><w:t>1</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>"#,
        );
        let dom = Dom::parse(xml_text);
        let runs = paragraph_runs(&dom, 0);
        let fields = paragraph_fields(&dom, &runs);
        let mut edits = Vec::new();
        update_field_edits(&dom, &fields[0], None, "9", &mut edits);
        let updated = apply_edits(xml_text, edits);
        assert!(updated.contains(">9</w:t>"));
        assert!(!updated.contains(">1</w:t>"));
    }
}
