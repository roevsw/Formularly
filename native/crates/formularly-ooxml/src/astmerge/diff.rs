//! Structural diff for Formularly equation ASTs.
//!
//! `diff_ast(before, after)` reports every meaningful difference between two
//! equations as JSON-serialisable hunks with JSON-pointer paths: `add`,
//! `remove`, `replace` and `set`.  Nodes of the same kind are paired in order
//! so a change inside a fraction numerator is reported as
//! `/children/2/slots/0/1/value` rather than replacing the whole fraction.

use serde_json::{json, Map, Value};

use super::canonical::{canonical_hash, canonical_json, is_unary, json_pointer, normalize_ast};
use super::diffseq::{get_opcodes, Tag};
use super::semantic::{semantic_form, semantic_hash};

fn coarse_key(node: &Value) -> String {
    match node {
        Value::Object(map) => {
            let ntype = map.get("type").and_then(|v| v.as_str()).unwrap_or("");
            if ntype == "template" {
                let name = map.get("template").and_then(|v| v.as_str()).unwrap_or("");
                return format!("template:{}", name);
            }
            if is_unary(ntype) {
                return format!("template:{}", ntype);
            }
            ntype.to_string()
        }
        Value::Null => "NoneType".to_string(),
        Value::Bool(_) => "bool".to_string(),
        Value::Number(_) => "int".to_string(),
        Value::String(_) => "str".to_string(),
        Value::Array(_) => "list".to_string(),
    }
}

fn as_list(value: Option<&Value>) -> Vec<Value> {
    match value {
        Some(Value::Array(items)) => items.clone(),
        _ => Vec::new(),
    }
}

fn row_cells(row: &Value) -> Vec<Value> {
    match row {
        Value::Object(map) => match map.get("cells") {
            Some(Value::Array(items)) => items.clone(),
            _ => Vec::new(),
        },
        Value::Array(items) => items.clone(),
        _ => Vec::new(),
    }
}

fn keys_of(items: &[Value]) -> Vec<String> {
    items.iter().map(canonical_json).collect()
}

struct Differ {
    changes: Vec<Value>,
}

impl Differ {
    fn new(_semantic: bool) -> Self {
        Self { changes: Vec::new() }
    }

    fn emit(&mut self, op: &str, path: &[String], extra: Map<String, Value>) {
        let mut item = Map::new();
        item.insert("op".into(), Value::from(op));
        item.insert("path".into(), Value::from(json_pointer(path)));
        for (key, value) in extra {
            item.insert(key, value);
        }
        self.changes.push(Value::Object(item));
    }

    fn emit_pair(&mut self, op: &str, path: &[String], before: &Value, after: &Value) {
        let mut extra = Map::new();
        extra.insert("before".into(), before.clone());
        extra.insert("after".into(), after.clone());
        self.emit(op, path, extra);
    }

    fn emit_node(&mut self, op: &str, path: &[String], node: &Value) {
        let mut extra = Map::new();
        extra.insert("node".into(), node.clone());
        self.emit(op, path, extra);
    }

    fn push_path(path: &[String], part: impl Into<String>) -> Vec<String> {
        let mut out = path.to_vec();
        out.push(part.into());
        out
    }

    fn diff_node(&mut self, before: &Value, after: &Value, path: &[String]) {
        if canonical_json(before) == canonical_json(after) {
            return;
        }
        let (Value::Object(b_map), Value::Object(a_map)) = (before, after) else {
            self.emit_pair("set", path, before, after);
            return;
        };
        let b_type = b_map.get("type").and_then(|v| v.as_str()).unwrap_or("");
        let a_type = a_map.get("type").and_then(|v| v.as_str()).unwrap_or("");
        let mut compatible = b_type == a_type;
        if compatible && b_type == "template" {
            compatible = b_map.get("template") == a_map.get("template");
        }
        if !compatible {
            self.emit_pair("replace", path, before, after);
            return;
        }
        match b_type {
            "math" | "row" => {
                let b_children = as_list(b_map.get("children"));
                let a_children = as_list(a_map.get("children"));
                self.diff_sequence(&b_children, &a_children, &Self::push_path(path, "children"));
                self.diff_mapping(before, after, path, &["children", "type"]);
            }
            "template" => {
                let b_slots = as_list(b_map.get("slots"));
                let a_slots = as_list(a_map.get("slots"));
                self.diff_slots(&b_slots, &a_slots, path);
                self.diff_mapping(before, after, path, &["slots", "template", "type"]);
            }
            t if is_unary(t) => {
                let b_slots = as_list(b_map.get("slots"));
                let a_slots = as_list(a_map.get("slots"));
                self.diff_slots(&b_slots, &a_slots, path);
                self.diff_mapping(before, after, path, &["slots", "type"]);
            }
            "matrix" => {
                let b_rows = as_list(b_map.get("rows"));
                let a_rows = as_list(a_map.get("rows"));
                self.diff_matrix_rows(&b_rows, &a_rows, path);
                self.diff_mapping(before, after, path, &["rows", "type"]);
            }
            "pile" => {
                let b_rows = as_list(b_map.get("rows"));
                let a_rows = as_list(a_map.get("rows"));
                self.diff_pile_rows(&b_rows, &a_rows, path, "rows");
                self.diff_mapping(before, after, path, &["rows", "type"]);
            }
            "lines" => {
                let b_lines = as_list(b_map.get("lines"));
                let a_lines = as_list(a_map.get("lines"));
                self.diff_pile_rows(&b_lines, &a_lines, path, "lines");
                self.diff_mapping(before, after, path, &["lines", "type"]);
            }
            _ => self.diff_mapping(before, after, path, &["type"]),
        }
    }

    fn diff_mapping(&mut self, before: &Value, after: &Value, path: &[String], skip: &[&str]) {
        let (Value::Object(b_map), Value::Object(a_map)) = (before, after) else { return };
        let mut keys: Vec<String> = b_map.keys().chain(a_map.keys()).cloned().collect();
        keys.sort();
        keys.dedup();
        for key in keys {
            if skip.contains(&key.as_str()) {
                continue;
            }
            let child_path = Self::push_path(path, &key);
            if !b_map.contains_key(&key) {
                self.emit_node("add", &child_path, &a_map[&key]);
            } else if !a_map.contains_key(&key) {
                self.emit_node("remove", &child_path, &b_map[&key]);
            } else {
                let b_val = &b_map[&key];
                let a_val = &a_map[&key];
                if canonical_json(b_val) == canonical_json(a_val) {
                    continue;
                }
                if b_val.is_object() && a_val.is_object() {
                    self.diff_dict(b_val, a_val, &child_path);
                } else {
                    self.emit_pair("set", &child_path, b_val, a_val);
                }
            }
        }
    }

    fn diff_dict(&mut self, before: &Value, after: &Value, path: &[String]) {
        let (Value::Object(b_map), Value::Object(a_map)) = (before, after) else { return };
        let mut keys: Vec<String> = b_map.keys().chain(a_map.keys()).cloned().collect();
        keys.sort();
        keys.dedup();
        for key in keys {
            let child_path = Self::push_path(path, &key);
            if !b_map.contains_key(&key) {
                self.emit_node("add", &child_path, &a_map[&key]);
            } else if !a_map.contains_key(&key) {
                self.emit_node("remove", &child_path, &b_map[&key]);
            } else {
                let b_val = &b_map[&key];
                let a_val = &a_map[&key];
                if canonical_json(b_val) == canonical_json(a_val) {
                    continue;
                }
                if b_val.is_object() && a_val.is_object() {
                    self.diff_dict(b_val, a_val, &child_path);
                } else {
                    self.emit_pair("set", &child_path, b_val, a_val);
                }
            }
        }
    }

    fn diff_slots(&mut self, before_slots: &[Value], after_slots: &[Value], path: &[String]) {
        let count = before_slots.len().max(after_slots.len());
        for index in 0..count {
            let b_slot = before_slots.get(index).map(|v| match v {
                Value::Array(items) => items.clone(),
                _ => Vec::new(),
            }).unwrap_or_default();
            let a_slot = after_slots.get(index).map(|v| match v {
                Value::Array(items) => items.clone(),
                _ => Vec::new(),
            }).unwrap_or_default();
            let mut slot_path = Self::push_path(path, "slots");
            slot_path.push(index.to_string());
            self.diff_sequence(&b_slot, &a_slot, &slot_path);
        }
    }

    fn diff_sequence(&mut self, before: &[Value], after: &[Value], path: &[String]) {
        let old_keys = keys_of(before);
        let new_keys = keys_of(after);
        for (tag, i1, i2, j1, j2) in get_opcodes(&old_keys, &new_keys) {
            match tag {
                Tag::Equal => {}
                Tag::Insert => {
                    for j in j1..j2 {
                        let mut p = path.to_vec();
                        p.push(j.to_string());
                        self.emit_node("add", &p, &after[j]);
                    }
                }
                Tag::Delete => {
                    for i in i1..i2 {
                        let mut p = path.to_vec();
                        p.push(i.to_string());
                        self.emit_node("remove", &p, &before[i]);
                    }
                }
                Tag::Replace => self.diff_block(&before[i1..i2], &after[j1..j2], path, i1, j1),
            }
        }
    }

    fn diff_block(&mut self, old_slice: &[Value], new_slice: &[Value], path: &[String], old_start: usize, new_start: usize) {
        if old_slice.len() == 1 && new_slice.len() == 1 {
            let mut p = path.to_vec();
            p.push(old_start.to_string());
            self.diff_node(&old_slice[0], &new_slice[0], &p);
            return;
        }
        if old_slice.is_empty() {
            for (offset, node) in new_slice.iter().enumerate() {
                let mut p = path.to_vec();
                p.push((new_start + offset).to_string());
                self.emit_node("add", &p, node);
            }
            return;
        }
        if new_slice.is_empty() {
            for (offset, node) in old_slice.iter().enumerate() {
                let mut p = path.to_vec();
                p.push((old_start + offset).to_string());
                self.emit_node("remove", &p, node);
            }
            return;
        }
        let old_coarse: Vec<String> = old_slice.iter().map(coarse_key).collect();
        let new_coarse: Vec<String> = new_slice.iter().map(coarse_key).collect();
        for (tag, i1, i2, j1, j2) in get_opcodes(&old_coarse, &new_coarse) {
            match tag {
                Tag::Equal => {
                    let paired = (i2 - i1).min(j2 - j1);
                    for k in 0..paired {
                        let mut p = path.to_vec();
                        p.push((old_start + i1 + k).to_string());
                        self.diff_node(&old_slice[i1 + k], &new_slice[j1 + k], &p);
                    }
                    for k in paired..(i2 - i1) {
                        let mut p = path.to_vec();
                        p.push((old_start + i1 + k).to_string());
                        self.emit_node("remove", &p, &old_slice[i1 + k]);
                    }
                    for k in paired..(j2 - j1) {
                        let mut p = path.to_vec();
                        p.push((new_start + j1 + k).to_string());
                        self.emit_node("add", &p, &new_slice[j1 + k]);
                    }
                }
                Tag::Insert => {
                    for k in j1..j2 {
                        let mut p = path.to_vec();
                        p.push((new_start + k).to_string());
                        self.emit_node("add", &p, &new_slice[k]);
                    }
                }
                Tag::Delete => {
                    for k in i1..i2 {
                        let mut p = path.to_vec();
                        p.push((old_start + k).to_string());
                        self.emit_node("remove", &p, &old_slice[k]);
                    }
                }
                Tag::Replace => {
                    let old_count = i2 - i1;
                    let new_count = j2 - j1;
                    let paired = old_count.min(new_count);
                    for k in 0..paired {
                        let mut p = path.to_vec();
                        p.push((old_start + i1 + k).to_string());
                        self.diff_node(&old_slice[i1 + k], &new_slice[j1 + k], &p);
                    }
                    for k in paired..old_count {
                        let mut p = path.to_vec();
                        p.push((old_start + i1 + k).to_string());
                        self.emit_node("remove", &p, &old_slice[i1 + k]);
                    }
                    for k in paired..new_count {
                        let mut p = path.to_vec();
                        p.push((new_start + j1 + k).to_string());
                        self.emit_node("add", &p, &new_slice[j1 + k]);
                    }
                }
            }
        }
    }

    fn diff_matrix_rows(&mut self, before_rows: &[Value], after_rows: &[Value], path: &[String]) {
        let old_keys: Vec<String> = before_rows.iter().map(|r| canonical_json(&Value::Array(row_cells(r)))).collect();
        let new_keys: Vec<String> = after_rows.iter().map(|r| canonical_json(&Value::Array(row_cells(r)))).collect();
        for (tag, i1, i2, j1, j2) in get_opcodes(&old_keys, &new_keys) {
            match tag {
                Tag::Equal => {}
                Tag::Insert => {
                    for j in j1..j2 {
                        let mut p = Self::push_path(path, "rows");
                        p.push(j.to_string());
                        self.emit_node("add", &p, &json!({"cells": row_cells(&after_rows[j])}));
                    }
                }
                Tag::Delete => {
                    for i in i1..i2 {
                        let mut p = Self::push_path(path, "rows");
                        p.push(i.to_string());
                        self.emit_node("remove", &p, &json!({"cells": row_cells(&before_rows[i])}));
                    }
                }
                Tag::Replace => {
                    let old_count = i2 - i1;
                    let new_count = j2 - j1;
                    let paired = old_count.min(new_count);
                    for k in 0..paired {
                        let b_row = row_cells(&before_rows[i1 + k]);
                        let a_row = row_cells(&after_rows[j1 + k]);
                        let count = b_row.len().max(a_row.len());
                        for c_index in 0..count {
                            let b_cell = b_row.get(c_index).map(|v| match v {
                                Value::Array(items) => items.clone(),
                                _ => Vec::new(),
                            }).unwrap_or_default();
                            let a_cell = a_row.get(c_index).map(|v| match v {
                                Value::Array(items) => items.clone(),
                                _ => Vec::new(),
                            }).unwrap_or_default();
                            let mut p = Self::push_path(path, "rows");
                            p.push((i1 + k).to_string());
                            p.push("cells".to_string());
                            p.push(c_index.to_string());
                            self.diff_sequence(&b_cell, &a_cell, &p);
                        }
                    }
                    for k in paired..old_count {
                        let mut p = Self::push_path(path, "rows");
                        p.push((i1 + k).to_string());
                        self.emit_node("remove", &p, &json!({"cells": row_cells(&before_rows[i1 + k])}));
                    }
                    for k in paired..new_count {
                        let mut p = Self::push_path(path, "rows");
                        p.push((j1 + k).to_string());
                        self.emit_node("add", &p, &json!({"cells": row_cells(&after_rows[j1 + k])}));
                    }
                }
            }
        }
    }

    fn diff_pile_rows(&mut self, before_rows: &[Value], after_rows: &[Value], path: &[String], key: &str) {
        let old_rows: Vec<Vec<Value>> = before_rows
            .iter()
            .map(|row| match row {
                Value::Array(items) => items.clone(),
                _ => Vec::new(),
            })
            .collect();
        let new_rows: Vec<Vec<Value>> = after_rows
            .iter()
            .map(|row| match row {
                Value::Array(items) => items.clone(),
                _ => Vec::new(),
            })
            .collect();
        let old_keys = keys_of(&old_rows.iter().map(|r| Value::Array(r.clone())).collect::<Vec<_>>());
        let new_keys = keys_of(&new_rows.iter().map(|r| Value::Array(r.clone())).collect::<Vec<_>>());
        for (tag, i1, i2, j1, j2) in get_opcodes(&old_keys, &new_keys) {
            match tag {
                Tag::Equal => {}
                Tag::Insert => {
                    for j in j1..j2 {
                        let mut p = Self::push_path(path, key);
                        p.push(j.to_string());
                        self.emit_node("add", &p, &Value::Array(new_rows[j].clone()));
                    }
                }
                Tag::Delete => {
                    for i in i1..i2 {
                        let mut p = Self::push_path(path, key);
                        p.push(i.to_string());
                        self.emit_node("remove", &p, &Value::Array(old_rows[i].clone()));
                    }
                }
                Tag::Replace => {
                    let old_count = i2 - i1;
                    let new_count = j2 - j1;
                    let paired = old_count.min(new_count);
                    for k in 0..paired {
                        let mut p = Self::push_path(path, key);
                        p.push((i1 + k).to_string());
                        self.diff_sequence(&old_rows[i1 + k], &new_rows[j1 + k], &p);
                    }
                    for k in paired..old_count {
                        let mut p = Self::push_path(path, key);
                        p.push((i1 + k).to_string());
                        self.emit_node("remove", &p, &Value::Array(old_rows[i1 + k].clone()));
                    }
                    for k in paired..new_count {
                        let mut p = Self::push_path(path, key);
                        p.push((j1 + k).to_string());
                        self.emit_node("add", &p, &Value::Array(new_rows[j1 + k].clone()));
                    }
                }
            }
        }
    }
}

fn summarise(changes: Vec<Value>, equal: bool, before_hash: &str, after_hash: &str, semantic: bool) -> Value {
    let mut counts = Map::new();
    for op in ["add", "remove", "replace", "set"] {
        counts.insert(op.to_string(), Value::from(0));
    }
    for change in &changes {
        if let Some(op) = change.get("op").and_then(|v| v.as_str()) {
            let current = counts.get(op).and_then(|v| v.as_i64()).unwrap_or(0);
            counts.insert(op.to_string(), Value::from(current + 1));
        }
    }
    json!({
        "equal": equal,
        "semantic": semantic,
        "before_hash": before_hash,
        "after_hash": after_hash,
        "count": changes.len(),
        "counts": Value::Object(counts),
        "changes": changes,
    })
}

/// Diff two equation ASTs.
pub fn diff_ast(before: &Value, after: &Value, semantic: bool, include_style: bool) -> Value {
    let (left, right, before_hash, after_hash) = if semantic {
        (
            semantic_form(before, include_style),
            semantic_form(after, include_style),
            semantic_hash(before, include_style),
            semantic_hash(after, include_style),
        )
    } else {
        (
            normalize_ast(before),
            normalize_ast(after),
            canonical_hash(before),
            canonical_hash(after),
        )
    };
    let mut differ = Differ::new(semantic);
    differ.diff_node(&left, &right, &[]);
    let changes = differ.changes;
    let equal = changes.is_empty();
    summarise(changes, equal, &before_hash, &after_hash, semantic)
}

/// Return just the JSON-pointer strings that differ between two ASTs.
pub fn changed_paths(before: &Value, after: &Value, semantic: bool, include_style: bool) -> Vec<String> {
    let report = diff_ast(before, after, semantic, include_style);
    report["changes"]
        .as_array()
        .map(|items| {
            items
                .iter()
                .filter_map(|c| c.get("path").and_then(|v| v.as_str()).map(|s| s.to_string()))
                .collect()
        })
        .unwrap_or_default()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::astmerge::canonical::{char_node, create_math};

    fn math(children: Vec<Value>) -> Value {
        create_math(Some(&children), "display", None)
    }

    fn ch(value: &str, role: &str) -> Value {
        json!({"type": "char", "value": value, "role": role})
    }

    fn frac(num: Vec<Value>, den: Vec<Value>) -> Value {
        json!({"type": "template", "template": "frac", "slots": [num, den], "props": {}})
    }

    #[test]
    fn identical_trees_have_no_changes() {
        let a = math(vec![ch("x", "variable")]);
        let report = diff_ast(&a, &a.clone(), true, false);
        assert_eq!(report["equal"], true);
        assert_eq!(report["count"], 0);
        assert_eq!(report["changes"], json!([]));
    }

    #[test]
    fn shorthand_equivalent_has_no_semantic_changes() {
        let canonical = math(vec![ch("x", "variable"), ch("+", "operator"), ch("y", "variable")]);
        let shorthand = json!({"type": "math", "children": [{"type": "row", "children": ["x", "+", "y"]}]});
        let report = diff_ast(&canonical, &shorthand, true, false);
        assert_eq!(report["equal"], true);
        let report = diff_ast(&canonical, &shorthand, false, false);
        assert_eq!(report["equal"], false);
    }

    #[test]
    fn formatting_only_is_equal_semantically_but_not_canonically() {
        let plain = math(vec![ch("x", "variable")]);
        let coloured = json!({"type": "math", "children": [{"type": "char", "value": "x", "role": "variable", "color": "red"}]});
        assert_eq!(diff_ast(&plain, &coloured, true, false)["equal"], true);
        let report = diff_ast(&plain, &coloured, false, false);
        assert_eq!(report["equal"], false);
        assert!(report["changes"].as_array().unwrap().iter().any(|c| c["path"] == "/children/0/color"));
    }

    #[test]
    fn char_value_change_reports_set() {
        let a = math(vec![ch("x", "variable")]);
        let b = math(vec![ch("y", "variable")]);
        let report = diff_ast(&a, &b, true, false);
        assert_eq!(report["equal"], false);
        assert_eq!(report["count"], 1);
        assert_eq!(
            report["changes"][0],
            json!({"op": "set", "path": "/children/0/value", "before": "x", "after": "y"})
        );
        assert_eq!(
            report["before_hash"],
            "768855b1a7231bea7bdd5b2c68d65c7ef9df47f32194893152cd04c75d9d787f"
        );
        assert_eq!(
            report["after_hash"],
            "90351f76872a926c7e37688bfa9c904e74d325ffefe0380980a61a01301336dc"
        );
    }

    #[test]
    fn fraction_numerator_change_and_nested_paths() {
        let a = math(vec![frac(vec![ch("x", "variable"), ch("+", "operator"), ch("1", "number")], vec![ch("2", "number")])]);
        let mut b = a.clone();
        b["children"][0]["slots"][0][0]["value"] = json!("a");
        let report = diff_ast(&a, &b, true, false);
        assert_eq!(report["count"], 1);
        assert_eq!(report["changes"][0]["path"], "/children/0/slots/0/0/value");
        assert_eq!(report["changes"][0]["op"], "set");
    }

    #[test]
    fn insert_and_remove_children() {
        let a = math(vec![ch("x", "variable"), ch("y", "variable")]);
        let b = math(vec![ch("x", "variable"), ch("+", "operator"), ch("y", "variable")]);
        let report = diff_ast(&a, &b, true, false);
        assert!(report["changes"].as_array().unwrap().iter().any(|c| c["op"] == "add" && c["path"] == "/children/1"));
        let report = diff_ast(&b, &a, true, false);
        assert!(report["changes"].as_array().unwrap().iter().any(|c| c["op"] == "remove" && c["path"] == "/children/1"));
    }

    #[test]
    fn type_change_is_replace_and_template_name_change_is_replace() {
        let a = math(vec![ch("x", "variable")]);
        let b = math(vec![json!({"type": "text", "text": "x", "role": "text"})]);
        let report = diff_ast(&a, &b, false, false);
        assert_eq!(report["changes"][0]["op"], "replace");
        let a = math(vec![json!({"type": "template", "template": "frac", "slots": [["1"], ["2"]]})]);
        let b = math(vec![json!({"type": "template", "template": "binom", "slots": [["1"], ["2"]]})]);
        let report = diff_ast(&a, &b, false, false);
        assert!(report["changes"].as_array().unwrap().iter().any(|c| c["op"] == "replace"));
    }

    #[test]
    fn matrix_cell_change() {
        let a = json!({"type": "math", "children": [{"type": "matrix", "rows": [[["a"], ["b"]], [["c"], ["d"]]]}]});
        let mut b = a.clone();
        b["children"][0]["rows"][1][0][0] = json!({"type": "char", "value": "z", "role": "variable"});
        let report = diff_ast(&a, &b, true, false);
        assert_eq!(report["count"], 1);
        assert_eq!(report["changes"][0]["path"], "/children/0/rows/1/cells/0/0/value");
    }

    #[test]
    fn changed_paths_and_summary_counts() {
        let a = math(vec![ch("x", "variable"), ch("+", "operator"), ch("y", "variable")]);
        let b = math(vec![ch("a", "variable"), ch("+", "operator"), ch("b", "variable")]);
        let paths = changed_paths(&a, &b, true, false);
        assert!(paths.contains(&"/children/0/value".to_string()));
        assert!(paths.contains(&"/children/2/value".to_string()));
        let report = diff_ast(&a, &b, true, false);
        assert_eq!(report["counts"]["set"], 2);
        assert_eq!(report["count"], 2);
        let _ = char_node("x", None);
    }
}
