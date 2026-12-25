//! Three-way merge for Formularly equation ASTs.
//!
//! `merge3(base, ours, theirs)` combines two independent edits of the same
//! equation around their common ancestor.  Changes are merged node by node, so
//! an edit in a fraction numerator and an edit in an exponent both survive; a
//! change made identically on both sides is accepted once; genuinely
//! conflicting edits are reported with their JSON-pointer path, base value and
//! both proposed values.  `policy` selects what the merged tree keeps at a
//! conflict: `ours` (default), `theirs` or `base`.

use serde_json::{json, Map, Value};

use super::canonical::{canonical_hash, canonical_json, is_unary, json_pointer, normalize_ast};
use super::diffseq::{get_opcodes, Tag};

const POLICIES: [&str; 3] = ["ours", "theirs", "base"];

fn eq(left: &Value, right: &Value) -> bool {
    canonical_json(left) == canonical_json(right)
}

fn as_list(value: Option<&Value>) -> Vec<Value> {
    match value {
        Some(Value::Array(items)) => items.clone(),
        _ => Vec::new(),
    }
}

fn row_cells(row: &Value) -> Vec<Vec<Value>> {
    let cells = match row {
        Value::Object(map) => match map.get("cells") {
            Some(Value::Array(items)) => items.clone(),
            _ => Vec::new(),
        },
        Value::Array(items) => items.clone(),
        _ => Vec::new(),
    };
    cells
        .into_iter()
        .map(|cell| match cell {
            Value::Array(items) => items,
            _ => Vec::new(),
        })
        .collect()
}

/// Read a sidecar field from a mapping record.
pub fn record_field<'a>(record: &'a Value, key: &str) -> Option<&'a Value> {
    record.get(key)
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum ItemKind {
    Node,
    Slot,
    Cell,
    MatrixRow,
    PileRow,
    Json,
}

struct Merger {
    policy: String,
    conflicts: Vec<Value>,
    ours: usize,
    theirs: usize,
    both: usize,
}

impl Merger {
    fn new(policy: &str) -> Self {
        Self { policy: policy.to_string(), conflicts: Vec::new(), ours: 0, theirs: 0, both: 0 }
    }

    fn choose(&self, base: &Value, ours: &Value, theirs: &Value) -> Value {
        match self.policy.as_str() {
            "theirs" => theirs.clone(),
            "base" => base.clone(),
            _ => ours.clone(),
        }
    }

    fn conflict(&mut self, kind: &str, path: &[String], base: &Value, ours: &Value, theirs: &Value) -> Value {
        self.conflicts.push(json!({
            "kind": kind,
            "path": json_pointer(path),
            "base": base,
            "ours": ours,
            "theirs": theirs,
        }));
        self.choose(base, ours, theirs)
    }

    fn conflict_with(&mut self, kind: &str, path: &[String], base: &Value, ours: &Value, theirs: &Value, location: Map<String, Value>) -> Value {
        let mut entry = Map::new();
        entry.insert("kind".into(), Value::from(kind));
        entry.insert("path".into(), Value::from(json_pointer(path)));
        entry.insert("base".into(), base.clone());
        entry.insert("ours".into(), ours.clone());
        entry.insert("theirs".into(), theirs.clone());
        for (key, value) in location {
            entry.insert(key, value);
        }
        self.conflicts.push(Value::Object(entry));
        self.choose(base, ours, theirs)
    }

    fn missing_conflict(
        &mut self,
        kind: &str,
        path: &[String],
        base: Option<&Value>,
        ours: Option<&Value>,
        theirs: Option<&Value>,
    ) -> Option<Value> {
        self.conflicts.push(json!({
            "kind": kind,
            "path": json_pointer(path),
            "base": base,
            "ours": ours,
            "theirs": theirs,
        }));
        match self.policy.as_str() {
            "ours" => ours.cloned(),
            "theirs" => theirs.cloned(),
            _ => base.cloned(),
        }
    }

    fn merge_item(&mut self, kind: ItemKind, base: &Value, ours: &Value, theirs: &Value, path: &[String]) -> Value {
        match kind {
            ItemKind::Node => self.merge_node(base, ours, theirs, path),
            ItemKind::Slot => self.merge_slot(base, ours, theirs, path),
            ItemKind::Cell => self.merge_cell(base, ours, theirs, path),
            ItemKind::MatrixRow => self.merge_matrix_row(base, ours, theirs, path),
            ItemKind::PileRow => self.merge_pile_row(base, ours, theirs, path),
            ItemKind::Json => self.merge_value(base, ours, theirs, path),
        }
    }

    fn merge_value(&mut self, base: &Value, ours: &Value, theirs: &Value, path: &[String]) -> Value {
        if eq(ours, theirs) {
            if !eq(ours, base) {
                self.both += 1;
            }
            return ours.clone();
        }
        if eq(ours, base) {
            self.theirs += 1;
            return theirs.clone();
        }
        if eq(theirs, base) {
            self.ours += 1;
            return ours.clone();
        }
        if base.is_object() && ours.is_object() && theirs.is_object() {
            return self.merge_dict(base, ours, theirs, path);
        }
        if base.is_array() && ours.is_array() && theirs.is_array() {
            let b = as_list(Some(base));
            let o = as_list(Some(ours));
            let t = as_list(Some(theirs));
            return Value::Array(self.merge_sequence(&b, &o, &t, path, ItemKind::Json));
        }
        self.conflict("modify", path, base, ours, theirs)
    }

    fn merge_entry(
        &mut self,
        base: Option<&Value>,
        ours: Option<&Value>,
        theirs: Option<&Value>,
        path: &[String],
    ) -> Option<Value> {
        match (base, ours, theirs) {
            (None, None, None) => None,
            (None, None, Some(t)) => {
                self.theirs += 1;
                Some(t.clone())
            }
            (None, Some(o), None) => {
                self.ours += 1;
                Some(o.clone())
            }
            (None, Some(o), Some(t)) => {
                if eq(o, t) {
                    self.both += 1;
                    Some(o.clone())
                } else {
                    self.missing_conflict("add", path, None, Some(o), Some(t))
                }
            }
            (Some(b), None, None) => {
                let _ = b;
                None
            }
            (Some(b), None, Some(t)) => {
                if eq(t, b) {
                    None
                } else {
                    self.missing_conflict("delete", path, Some(b), None, Some(t))
                }
            }
            (Some(b), Some(o), None) => {
                if eq(o, b) {
                    None
                } else {
                    self.missing_conflict("delete", path, Some(b), Some(o), None)
                }
            }
            (Some(b), Some(o), Some(t)) => Some(self.merge_value(b, o, t, path)),
        }
    }

    fn merge_dict(&mut self, base: &Value, ours: &Value, theirs: &Value, path: &[String]) -> Value {
        if eq(ours, theirs) {
            if !eq(ours, base) {
                self.both += 1;
            }
            return ours.clone();
        }
        if eq(ours, base) {
            self.theirs += 1;
            return theirs.clone();
        }
        if eq(theirs, base) {
            self.ours += 1;
            return ours.clone();
        }
        let (b_map, o_map, t_map) = match (base, ours, theirs) {
            (Value::Object(b), Value::Object(o), Value::Object(t)) => (b, o, t),
            _ => return self.conflict("modify", path, base, ours, theirs),
        };
        let mut keys: Vec<String> = Vec::new();
        for key in b_map.keys().chain(o_map.keys()).chain(t_map.keys()) {
            if !keys.contains(key) {
                keys.push(key.clone());
            }
        }
        let mut out = Map::new();
        for key in keys {
            let mut child_path = path.to_vec();
            child_path.push(key.clone());
            if let Some(merged) = self.merge_entry(b_map.get(&key), o_map.get(&key), t_map.get(&key), &child_path) {
                out.insert(key, merged);
            }
        }
        Value::Object(out)
    }

    fn merge_node(&mut self, base: &Value, ours: &Value, theirs: &Value, path: &[String]) -> Value {
        if eq(ours, theirs) {
            if !eq(ours, base) {
                self.both += 1;
            }
            return ours.clone();
        }
        if eq(ours, base) {
            self.theirs += 1;
            return theirs.clone();
        }
        if eq(theirs, base) {
            self.ours += 1;
            return ours.clone();
        }
        let (Value::Object(b_map), Value::Object(o_map), Value::Object(t_map)) = (base, ours, theirs) else {
            return self.conflict("modify", path, base, ours, theirs);
        };
        let b_type = b_map.get("type").and_then(|v| v.as_str());
        let o_type = o_map.get("type").and_then(|v| v.as_str());
        let t_type = t_map.get("type").and_then(|v| v.as_str());
        let Some(b_type) = b_type else {
            return self.conflict("modify", path, base, ours, theirs);
        };
        if b_type != o_type.unwrap_or("") || b_type != t_type.unwrap_or("") {
            return self.conflict("modify", path, base, ours, theirs);
        }
        if b_type == "template" {
            let b_tpl = b_map.get("template").and_then(|v| v.as_str());
            let o_tpl = o_map.get("template").and_then(|v| v.as_str());
            let t_tpl = t_map.get("template").and_then(|v| v.as_str());
            if b_tpl != o_tpl || b_tpl != t_tpl {
                return self.conflict("modify", path, base, ours, theirs);
            }
        }
        let container_key: Option<&str> = if b_type == "math" || b_type == "row" {
            Some("children")
        } else if b_type == "template" || is_unary(b_type) {
            Some("slots")
        } else if b_type == "matrix" || b_type == "pile" {
            Some("rows")
        } else if b_type == "lines" {
            Some("lines")
        } else {
            None
        };
        let mut keys: Vec<String> = Vec::new();
        for key in b_map.keys().chain(o_map.keys()).chain(t_map.keys()) {
            if !keys.contains(key) {
                keys.push(key.clone());
            }
        }
        let mut out = Map::new();
        for key in keys {
            if key == "type" {
                out.insert("type".into(), Value::from(b_type));
                continue;
            }
            let mut child_path = path.to_vec();
            child_path.push(key.clone());
            if container_key == Some(key.as_str()) {
                let b_items = as_list(b_map.get(&key));
                let o_items = as_list(o_map.get(&key));
                let t_items = as_list(t_map.get(&key));
                let merged = if b_type == "math" || b_type == "row" {
                    self.merge_sequence(&b_items, &o_items, &t_items, &child_path, ItemKind::Node)
                } else if b_type == "template" || is_unary(b_type) {
                    self.merge_sequence(&b_items, &o_items, &t_items, &child_path, ItemKind::Slot)
                } else if b_type == "matrix" {
                    self.merge_sequence(&b_items, &o_items, &t_items, &child_path, ItemKind::MatrixRow)
                } else {
                    self.merge_sequence(&b_items, &o_items, &t_items, &child_path, ItemKind::PileRow)
                };
                out.insert(key, Value::Array(merged));
                continue;
            }
            if let Some(merged) = self.merge_entry(b_map.get(&key), o_map.get(&key), t_map.get(&key), &child_path) {
                out.insert(key, merged);
            }
        }
        Value::Object(out)
    }

    fn merge_slot(&mut self, base: &Value, ours: &Value, theirs: &Value, path: &[String]) -> Value {
        let b = as_list(Some(base));
        let o = as_list(Some(ours));
        let t = as_list(Some(theirs));
        Value::Array(self.merge_sequence(&b, &o, &t, path, ItemKind::Node))
    }

    fn merge_cell(&mut self, base: &Value, ours: &Value, theirs: &Value, path: &[String]) -> Value {
        let b = as_list(Some(base));
        let o = as_list(Some(ours));
        let t = as_list(Some(theirs));
        Value::Array(self.merge_sequence(&b, &o, &t, path, ItemKind::Node))
    }

    fn merge_matrix_row(&mut self, base: &Value, ours: &Value, theirs: &Value, path: &[String]) -> Value {
        if eq(ours, theirs) {
            if !eq(ours, base) {
                self.both += 1;
            }
            return ours.clone();
        }
        if eq(ours, base) {
            self.theirs += 1;
            return theirs.clone();
        }
        if eq(theirs, base) {
            self.ours += 1;
            return ours.clone();
        }
        let b = row_cells(base).into_iter().map(Value::Array).collect::<Vec<_>>();
        let o = row_cells(ours).into_iter().map(Value::Array).collect::<Vec<_>>();
        let t = row_cells(theirs).into_iter().map(Value::Array).collect::<Vec<_>>();
        let mut child_path = path.to_vec();
        child_path.push("cells".to_string());
        let cells = self.merge_sequence(&b, &o, &t, &child_path, ItemKind::Cell);
        json!({"cells": cells})
    }

    fn merge_pile_row(&mut self, base: &Value, ours: &Value, theirs: &Value, path: &[String]) -> Value {
        let b = as_list(Some(base));
        let o = as_list(Some(ours));
        let t = as_list(Some(theirs));
        Value::Array(self.merge_sequence(&b, &o, &t, path, ItemKind::Node))
    }

    fn edits(&self, base_keys: &[String], side_items: &[Value], side_keys: &[String]) -> Vec<(usize, usize, Vec<Value>)> {
        let mut edits = Vec::new();
        for (tag, i1, i2, j1, j2) in get_opcodes(base_keys, side_keys) {
            match tag {
                Tag::Equal => {}
                Tag::Replace if (i2 - i1) == (j2 - j1) => {
                    for k in 0..(i2 - i1) {
                        if base_keys[i1 + k] != side_keys[j1 + k] {
                            edits.push((i1 + k, i1 + k + 1, vec![side_items[j1 + k].clone()]));
                        }
                    }
                }
                _ => edits.push((i1, i2, side_items[j1..j2].to_vec())),
            }
        }
        edits
    }

    fn apply_region(
        &self,
        base_items: &[Value],
        edits: &[(usize, usize, Vec<Value>)],
        start_index: usize,
        start: usize,
        end: usize,
    ) -> Vec<Value> {
        let mut out = Vec::new();
        let mut pos = start;
        let mut index = start_index;
        while index < edits.len() && edits[index].0 < end {
            let (e_start, e_end, items) = &edits[index];
            let (e_start, e_end) = (*e_start, *e_end);
            if e_end <= start {
                index += 1;
                continue;
            }
            if e_start > pos {
                out.extend_from_slice(&base_items[pos..e_start.min(end)]);
                pos = e_start.min(end);
            }
            if e_start == e_end {
                if start <= e_start && e_start < end {
                    out.extend(items.iter().cloned());
                }
            } else {
                out.extend(items.iter().cloned());
                pos = pos.max(e_end.min(end));
            }
            index += 1;
        }
        if pos < end {
            out.extend_from_slice(&base_items[pos..end]);
        }
        out
    }

    fn merge_sequence(
        &mut self,
        base: &[Value],
        ours: &[Value],
        theirs: &[Value],
        path: &[String],
        kind: ItemKind,
    ) -> Vec<Value> {
        let base_keys: Vec<String> = base.iter().map(canonical_json).collect();
        let ours_keys: Vec<String> = ours.iter().map(canonical_json).collect();
        let theirs_keys: Vec<String> = theirs.iter().map(canonical_json).collect();
        if ours_keys == base_keys && theirs_keys == base_keys {
            return base.to_vec();
        }
        if ours_keys == theirs_keys {
            if ours_keys != base_keys {
                self.both += 1;
            }
            return ours.to_vec();
        }
        if ours_keys == base_keys {
            self.theirs += 1;
            return theirs.to_vec();
        }
        if theirs_keys == base_keys {
            self.ours += 1;
            return ours.to_vec();
        }
        let ours_edits = self.edits(&base_keys, ours, &ours_keys);
        let theirs_edits = self.edits(&base_keys, theirs, &theirs_keys);
        let mut out: Vec<Value> = Vec::new();
        let count = base.len();
        let mut oi = 0usize;
        let mut ti = 0usize;
        let mut index = 0usize;
        while index <= count {
            let mut o_ins: Vec<Value> = Vec::new();
            while oi < ours_edits.len() && ours_edits[oi].0 == index && ours_edits[oi].1 == index {
                o_ins.extend(ours_edits[oi].2.iter().cloned());
                oi += 1;
            }
            let mut t_ins: Vec<Value> = Vec::new();
            while ti < theirs_edits.len() && theirs_edits[ti].0 == index && theirs_edits[ti].1 == index {
                t_ins.extend(theirs_edits[ti].2.iter().cloned());
                ti += 1;
            }
            if !o_ins.is_empty() || !t_ins.is_empty() {
                if t_ins.is_empty() {
                    out.extend(o_ins.iter().cloned());
                    self.ours += 1;
                } else if o_ins.is_empty() {
                    out.extend(t_ins.iter().cloned());
                    self.theirs += 1;
                } else if ours_keys_of(&o_ins) == ours_keys_of(&t_ins) {
                    out.extend(o_ins.iter().cloned());
                    self.both += 1;
                } else {
                    let mut location = Map::new();
                    location.insert("at".into(), Value::from(index as i64));
                    let chosen = self.conflict_with(
                        "insert",
                        path,
                        &json!([]),
                        &Value::Array(o_ins),
                        &Value::Array(t_ins),
                        location,
                    );
                    if let Value::Array(items) = chosen {
                        out.extend(items);
                    }
                }
            }
            if index >= count {
                break;
            }
            let oe = if oi < ours_edits.len() && ours_edits[oi].0 == index && ours_edits[oi].1 > index {
                Some(ours_edits[oi].clone())
            } else {
                None
            };
            let te = if ti < theirs_edits.len() && theirs_edits[ti].0 == index && theirs_edits[ti].1 > index {
                Some(theirs_edits[ti].clone())
            } else {
                None
            };
            if oe.is_none() && te.is_none() {
                out.push(base[index].clone());
                index += 1;
                continue;
            }
            if let (Some(oe), Some(te)) = (oe.clone(), te.clone()) {
                let (o_start, o_end, o_items) = oe;
                let (_t_start, t_end, t_items) = te;
                if o_end == t_end && ours_keys_of(&o_items) == ours_keys_of(&t_items) {
                    out.extend(o_items);
                    self.both += 1;
                    oi += 1;
                    ti += 1;
                    index = o_end;
                    continue;
                }
                if o_end == t_end && o_end - o_start == 1 && o_items.len() == 1 && t_items.len() == 1 {
                    let mut child_path = path.to_vec();
                    child_path.push(o_start.to_string());
                    let merged = self.merge_item(kind, &base[o_start], &o_items[0], &t_items[0], &child_path);
                    out.push(merged);
                    oi += 1;
                    ti += 1;
                    index = o_end;
                    continue;
                }
                let end = o_end.max(t_end);
                let ours_region = self.apply_region(base, &ours_edits, oi, index, end);
                let theirs_region = self.apply_region(base, &theirs_edits, ti, index, end);
                if ours_keys_of(&ours_region) == ours_keys_of(&theirs_region) {
                    out.extend(ours_region);
                    self.both += 1;
                } else {
                    let mut location = Map::new();
                    location.insert("start".into(), Value::from(index as i64));
                    location.insert("end".into(), Value::from(end as i64));
                    let chosen = self.conflict_with(
                        "region",
                        path,
                        &Value::Array(base[index..end].to_vec()),
                        &Value::Array(ours_region),
                        &Value::Array(theirs_region),
                        location,
                    );
                    if let Value::Array(items) = chosen {
                        out.extend(items);
                    }
                }
                while oi < ours_edits.len() && ours_edits[oi].0 < end {
                    oi += 1;
                }
                while ti < theirs_edits.len() && theirs_edits[ti].0 < end {
                    ti += 1;
                }
                index = end;
                continue;
            }
            if let Some((_e_start, e_end, e_items)) = oe {
                let next_start = theirs_edits.get(ti).map(|e| e.0);
                if let Some(next_start) = next_start {
                    if next_start < e_end {
                        let end = e_end.max(theirs_edits[ti].1);
                        let ours_region = self.apply_region(base, &ours_edits, oi, index, end);
                        let theirs_region = self.apply_region(base, &theirs_edits, ti, index, end);
                        if ours_keys_of(&ours_region) == ours_keys_of(&theirs_region) {
                            out.extend(ours_region);
                            self.both += 1;
                        } else {
                            let mut location = Map::new();
                            location.insert("start".into(), Value::from(index as i64));
                            location.insert("end".into(), Value::from(end as i64));
                            let chosen = self.conflict_with(
                                "region",
                                path,
                                &Value::Array(base[index..end].to_vec()),
                                &Value::Array(ours_region),
                                &Value::Array(theirs_region),
                                location,
                            );
                            if let Value::Array(items) = chosen {
                                out.extend(items);
                            }
                        }
                        while oi < ours_edits.len() && ours_edits[oi].0 < end {
                            oi += 1;
                        }
                        while ti < theirs_edits.len() && theirs_edits[ti].0 < end {
                            ti += 1;
                        }
                        index = end;
                        continue;
                    }
                }
                out.extend(e_items);
                self.ours += 1;
                oi += 1;
                index = e_end;
                continue;
            }
            // theirs only
            let (_e_start, e_end, e_items) = te.unwrap();
            let next_start = ours_edits.get(oi).map(|e| e.0);
            if let Some(next_start) = next_start {
                if next_start < e_end {
                    let end = e_end.max(ours_edits[oi].1);
                    let ours_region = self.apply_region(base, &ours_edits, oi, index, end);
                    let theirs_region = self.apply_region(base, &theirs_edits, ti, index, end);
                    if ours_keys_of(&ours_region) == ours_keys_of(&theirs_region) {
                        out.extend(ours_region);
                        self.both += 1;
                    } else {
                        let mut location = Map::new();
                        location.insert("start".into(), Value::from(index as i64));
                        location.insert("end".into(), Value::from(end as i64));
                        let chosen = self.conflict_with(
                            "region",
                            path,
                            &Value::Array(base[index..end].to_vec()),
                            &Value::Array(ours_region),
                            &Value::Array(theirs_region),
                            location,
                        );
                        if let Value::Array(items) = chosen {
                            out.extend(items);
                        }
                    }
                    while oi < ours_edits.len() && ours_edits[oi].0 < end {
                        oi += 1;
                    }
                    while ti < theirs_edits.len() && theirs_edits[ti].0 < end {
                        ti += 1;
                    }
                    index = end;
                    continue;
                }
            }
            out.extend(e_items);
            self.theirs += 1;
            ti += 1;
            index = e_end;
        }
        out
    }
}

fn ours_keys_of(items: &[Value]) -> Vec<String> {
    items.iter().map(canonical_json).collect()
}

/// Three-way merge of three equation ASTs.
pub fn merge3(base: &Value, ours: &Value, theirs: &Value, policy: &str) -> Result<Value, String> {
    if !POLICIES.contains(&policy) {
        return Err(format!("policy must be one of {:?}, got {:?}", POLICIES, policy));
    }
    let base_ast = normalize_ast(base);
    let ours_ast = normalize_ast(ours);
    let theirs_ast = normalize_ast(theirs);
    let mut merger = Merger::new(policy);
    let merged = merger.merge_node(&base_ast, &ours_ast, &theirs_ast, &[]);
    let merged_ast = normalize_ast(&merged);
    Ok(json!({
        "ok": merger.conflicts.is_empty(),
        "ast": merged_ast,
        "conflicts": merger.conflicts,
        "policy": policy,
        "hashes": {
            "base": canonical_hash(&base_ast),
            "ours": canonical_hash(&ours_ast),
            "theirs": canonical_hash(&theirs_ast),
            "merged": canonical_hash(&merged_ast),
        },
        "stats": {
            "ours": merger.ours,
            "theirs": merger.theirs,
            "both": merger.both,
            "conflicts": merger.conflicts.len(),
        },
        "summary": {
            "conflicts": merger.conflicts.len(),
            "ours": merger.ours,
            "theirs": merger.theirs,
            "both": merger.both,
        },
    }))
}

fn record_int(record: &Value, key: &str, default: i64) -> i64 {
    match record.get(key) {
        Some(Value::Number(n)) => n.as_i64().unwrap_or(default),
        Some(Value::String(text)) => text.trim().parse().unwrap_or(default),
        _ => default,
    }
}

/// Merge the ASTs of three sidecar records and compute the next revision.
pub fn merge_equation_records(base: &Value, ours: &Value, theirs: &Value, policy: &str) -> Result<Value, String> {
    let empty = json!({});
    let base_ast = record_field(base, "ast").unwrap_or(&empty);
    let ours_ast = record_field(ours, "ast").unwrap_or(&empty);
    let theirs_ast = record_field(theirs, "ast").unwrap_or(&empty);
    let mut result = merge3(base_ast, ours_ast, theirs_ast, policy)?;
    let base_rev = record_int(base, "rev", 0);
    let ours_rev = record_int(ours, "rev", 0);
    let theirs_rev = record_int(theirs, "rev", 0);
    let merged_rev = ours_rev.max(theirs_rev) + 1;
    let mut parents: Vec<i64> = [ours_rev, theirs_rev].into_iter().filter(|r| *r > 0).collect();
    parents.sort();
    parents.dedup();
    let ident = record_field(ours, "id")
        .filter(|v| !v.is_null() && v.as_str() != Some(""))
        .or_else(|| record_field(theirs, "id").filter(|v| !v.is_null() && v.as_str() != Some("")))
        .or_else(|| record_field(base, "id"))
        .cloned()
        .unwrap_or(Value::Null);
    result["id"] = ident;
    result["lineage"] = json!({
        "base_rev": base_rev,
        "ours_rev": ours_rev,
        "theirs_rev": theirs_rev,
        "rev": merged_rev,
        "parents": parents,
    });
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::astmerge::canonical::{canonical_json, create_math};

    fn doc(children: Vec<Value>) -> Value {
        create_math(Some(&children), "display", None)
    }

    fn ch(value: &str, role: &str) -> Value {
        json!({"type": "char", "value": value, "role": role})
    }

    fn frac(num: Vec<Value>, den: Vec<Value>) -> Value {
        json!({"type": "template", "template": "frac", "slots": [num, den], "props": {}})
    }

    #[test]
    fn fast_paths() {
        let base = doc(vec![ch("x", "variable")]);
        let result = merge3(&base, &base.clone(), &base.clone(), "ours").unwrap();
        assert_eq!(result["ok"], true);
        assert_eq!(result["conflicts"], json!([]));
        assert_eq!(canonical_json(&result["ast"]), canonical_json(&base));

        let ours = doc(vec![ch("y", "variable")]);
        let result = merge3(&base, &ours, &base.clone(), "ours").unwrap();
        assert_eq!(result["ok"], true);
        assert_eq!(canonical_json(&result["ast"]), canonical_json(&ours));

        let theirs = doc(vec![ch("z", "variable")]);
        let result = merge3(&base, &base.clone(), &theirs, "ours").unwrap();
        assert_eq!(result["ok"], true);
        assert_eq!(canonical_json(&result["ast"]), canonical_json(&theirs));

        let edited = doc(vec![ch("w", "variable")]);
        let result = merge3(&base, &edited, &edited.clone(), "ours").unwrap();
        assert_eq!(result["ok"], true);
        assert_eq!(result["conflicts"], json!([]));
        assert_eq!(canonical_json(&result["ast"]), canonical_json(&edited));
        assert!(result["stats"]["both"].as_u64().unwrap() >= 1);
    }

    #[test]
    fn separate_root_children_merge() {
        let base = doc(vec![
            ch("x", "variable"), ch("+", "operator"), ch("y", "variable"), ch("=", "relation"), ch("1", "number"),
        ]);
        let mut ours = base.clone();
        ours["children"][0]["value"] = json!("a");
        let mut theirs = base.clone();
        theirs["children"][2]["value"] = json!("b");
        let result = merge3(&base, &ours, &theirs, "ours").unwrap();
        assert_eq!(result["ok"], true);
        let values: Vec<&str> = result["ast"]["children"]
            .as_array()
            .unwrap()
            .iter()
            .filter_map(|c| c.get("value").and_then(|v| v.as_str()))
            .collect();
        assert_eq!(values, vec!["a", "+", "b", "=", "1"]);
    }

    #[test]
    fn fraction_numerator_and_denominator_merge() {
        let base = doc(vec![frac(
            vec![ch("x", "variable"), ch("+", "operator"), ch("1", "number")],
            vec![ch("2", "number")],
        )]);
        let mut ours = base.clone();
        ours["children"][0]["slots"][0][0]["value"] = json!("a");
        let mut theirs = base.clone();
        theirs["children"][0]["slots"][1][0]["value"] = json!("3");
        let result = merge3(&base, &ours, &theirs, "ours").unwrap();
        assert_eq!(result["ok"], true);
        let merged = &result["ast"]["children"][0]["slots"];
        assert_eq!(merged[0][0]["value"], "a");
        assert_eq!(merged[1][0]["value"], "3");
    }

    #[test]
    fn conflicting_change_reports_path_and_policy() {
        let base = doc(vec![ch("x", "variable")]);
        let ours = doc(vec![ch("a", "variable")]);
        let theirs = doc(vec![ch("b", "variable")]);
        let result = merge3(&base, &ours, &theirs, "ours").unwrap();
        assert_eq!(result["ok"], false);
        assert_eq!(result["conflicts"].as_array().unwrap().len(), 1);
        let conflict = &result["conflicts"][0];
        assert_eq!(conflict["path"], "/children/0/value");
        assert_eq!(conflict["base"], "x");
        assert_eq!(conflict["ours"], "a");
        assert_eq!(conflict["theirs"], "b");
        assert_eq!(result["ast"]["children"][0]["value"], "a");
        let theirs_result = merge3(&base, &ours, &theirs, "theirs").unwrap();
        assert_eq!(theirs_result["ast"]["children"][0]["value"], "b");
        let base_result = merge3(&base, &ours, &theirs, "base").unwrap();
        assert_eq!(base_result["ast"]["children"][0]["value"], "x");
        assert!(merge3(&base, &ours, &theirs, "bogus").is_err());
    }

    #[test]
    fn insert_conflict_and_disjoint_inserts() {
        let base = doc(vec![ch("x", "variable")]);
        let mut ours = base.clone();
        ours["children"].as_array_mut().unwrap().push(ch("+", "operator"));
        let mut theirs = base.clone();
        theirs["children"].as_array_mut().unwrap().push(ch("-", "operator"));
        let result = merge3(&base, &ours, &theirs, "ours").unwrap();
        assert_eq!(result["ok"], false);
        assert_eq!(result["conflicts"][0]["kind"], "insert");
        let mut both = base.clone();
        both["children"].as_array_mut().unwrap().push(ch("+", "operator"));
        let result = merge3(&base, &both, &both.clone(), "ours").unwrap();
        assert_eq!(result["ok"], true);
        assert_eq!(result["ast"]["children"].as_array().unwrap().len(), 2);
    }

    #[test]
    fn merge_equation_records_lineage() {
        let base = json!({"id": "eq_1", "rev": 2, "ast": doc(vec![ch("x", "variable")])});
        let ours = json!({"id": "eq_1", "rev": 3, "ast": doc(vec![ch("a", "variable")])});
        let theirs = json!({"id": "eq_1", "rev": 4, "ast": doc(vec![ch("x", "variable"), ch("+", "operator")])});
        let result = merge_equation_records(&base, &ours, &theirs, "ours").unwrap();
        assert_eq!(result["id"], "eq_1");
        assert_eq!(result["lineage"]["rev"], 5);
        assert_eq!(result["lineage"]["parents"], json!([3, 4]));
        assert_eq!(result["lineage"]["base_rev"], 2);
    }
}
