//! Validation of the editor AST as it is stored inside a payload.
//!
//! The node vocabulary follows the editor's own AST.  Validation is
//! deliberately structural: it protects readers from crashes and from
//! payloads that would not survive a round trip, without second-guessing the
//! editor about which templates exist beyond the published catalogue.

use serde_json::Value;

use crate::constants as C;
use crate::report::ValidationReport;

fn is_number(value: &Value) -> Option<f64> {
    match value {
        Value::Number(number) => number.as_f64(),
        _ => None,
    }
}

fn check_json_value(value: &Value, path: &str, rep: &mut ValidationReport, depth: usize) {
    if depth > C::MAX_AST_DEPTH {
        rep.error("ast.props_too_deep", "property value is nested too deeply", path);
        return;
    }
    match value {
        Value::String(text) => {
            if text.contains('\0') {
                rep.error("ast.nul_string", "string contains a NUL character", path);
            }
            if text.chars().count() > C::MAX_STRING_LENGTH {
                rep.error("ast.string_too_long", "string is longer than the allowed limit", path);
            }
        }
        Value::Number(number) => {
            if let Some(float) = number.as_f64() {
                if !float.is_finite() {
                    rep.error("ast.non_finite_number", "numbers must be finite", path);
                }
            }
        }
        Value::Array(items) => {
            for (i, item) in items.iter().enumerate() {
                check_json_value(item, &format!("{path}.{i}"), rep, depth + 1);
            }
        }
        Value::Object(map) => {
            for (key, item) in map.iter() {
                check_json_value(item, &format!("{path}.{key}"), rep, depth + 1);
            }
        }
        _ => {}
    }
}

struct Walker<'a> {
    rep: &'a mut ValidationReport,
    strict: bool,
    nodes: usize,
    max_depth: usize,
}

impl<'a> Walker<'a> {
    fn sequence(&mut self, seq: Option<&Value>, path: &str, depth: usize) {
        let Some(seq) = seq else { return };
        let Some(items) = seq.as_array() else {
            self.rep.error("ast.sequence_not_list", "expected a list of nodes", path);
            return;
        };
        for (i, node) in items.iter().enumerate() {
            let child_path = if path.is_empty() { i.to_string() } else { format!("{path}.{i}") };
            self.node(node, &child_path, depth + 1);
        }
    }

    fn slots(&mut self, node: &Value, path: &str, depth: usize, required: bool) {
        let Some(slots) = node.get("slots") else {
            if required {
                self.rep.error("ast.slots_missing", "node has no slots list", path);
            }
            return;
        };
        let Some(slot_list) = slots.as_array() else {
            self.rep.error("ast.slots_not_list", "slots must be a list of node lists",
                           &format!("{path}.slots"));
            return;
        };
        for (i, slot) in slot_list.iter().enumerate() {
            let slot_path = format!("{path}.slots.{i}");
            if !slot.is_array() {
                self.rep.error("ast.slot_not_list", "each slot must be a list of nodes", &slot_path);
                continue;
            }
            self.sequence(Some(slot), &slot_path, depth);
        }
    }

    fn node(&mut self, node: &Value, path: &str, depth: usize) {
        if depth > C::MAX_AST_DEPTH {
            self.rep.error("ast.too_deep",
                           format!("AST is deeper than {} levels", C::MAX_AST_DEPTH), path);
            return;
        }
        self.max_depth = self.max_depth.max(depth);
        self.nodes += 1;
        if self.nodes > C::MAX_AST_NODES {
            if self.nodes == C::MAX_AST_NODES + 1 {
                self.rep.error("ast.too_many_nodes",
                               format!("AST has more than {} nodes", C::MAX_AST_NODES), path);
            }
            return;
        }
        let Some(map) = node.as_object() else {
            self.rep.error("ast.node_not_object", "node must be an object", path);
            return;
        };
        let Some(node_type) = map.get("type").and_then(Value::as_str).filter(|s| !s.is_empty())
        else {
            self.rep.error("ast.node_type_missing", "node has no type", path);
            return;
        };
        if !C::NODE_TYPES.contains(&node_type) {
            if self.strict {
                self.rep.error("ast.unknown_node_type",
                               format!("unknown node type {node_type:?}"), path);
            } else {
                self.rep.warn("ast.unknown_node_type",
                              format!("unknown node type {node_type:?}"), path);
            }
        }

        for key in ["color", "style"] {
            if let Some(value) = map.get(key) {
                if !value.is_null() && !value.is_string() {
                    self.rep.error(&format!("ast.{key}_not_string"),
                                   format!("{key} must be a string"), &format!("{path}.{key}"));
                }
            }
        }
        if let Some(props) = map.get("props") {
            if !props.is_null() {
                if !props.is_object() {
                    self.rep.error("ast.props_not_object", "props must be an object",
                                   &format!("{path}.props"));
                } else {
                    check_json_value(props, &format!("{path}.props"), self.rep, 0);
                }
            }
        }

        match node_type {
            "char" => {
                match map.get("value") {
                    Some(Value::String(value)) => {
                        if value.contains('\0') {
                            self.rep.error("ast.nul_string", "char value contains a NUL character",
                                           &format!("{path}.value"));
                        }
                    }
                    _ => {
                        self.rep.error("ast.char_value", "char node needs a string value",
                                       &format!("{path}.value"));
                    }
                }
                match map.get("role") {
                    None | Some(Value::Null) => {
                        self.rep.warn("ast.role_missing", "char node has no role",
                                      &format!("{path}.role"));
                    }
                    Some(Value::String(role)) => {
                        if !C::ROLES.contains(&role.as_str()) {
                            if self.strict {
                                self.rep.error("ast.role_unknown",
                                               format!("unknown role {role:?}"),
                                               &format!("{path}.role"));
                            } else {
                                self.rep.warn("ast.role_unknown",
                                              format!("unknown role {role:?}"),
                                              &format!("{path}.role"));
                            }
                        }
                    }
                    Some(_) => {
                        self.rep.error("ast.role_unknown", "unknown role", &format!("{path}.role"));
                    }
                }
            }
            "text" => {
                match map.get("text") {
                    Some(Value::String(text)) => {
                        if text.contains('\0') {
                            self.rep.error("ast.nul_string", "text contains a NUL character",
                                           &format!("{path}.text"));
                        }
                    }
                    _ => {
                        self.rep.error("ast.text_value", "text node needs a string text",
                                       &format!("{path}.text"));
                    }
                }
                if let Some(Value::String(role)) = map.get("role") {
                    if !C::ROLES.contains(&role.as_str()) {
                        if self.strict {
                            self.rep.error("ast.role_unknown", format!("unknown role {role:?}"),
                                           &format!("{path}.role"));
                        } else {
                            self.rep.warn("ast.role_unknown", format!("unknown role {role:?}"),
                                          &format!("{path}.role"));
                        }
                    }
                }
            }
            "space" => {
                if let Some(width) = map.get("width") {
                    if !width.is_null() {
                        let ok = width.as_str().map(|s| C::SPACE_WIDTHS.contains(&s)).unwrap_or(false);
                        if !ok {
                            if self.strict {
                                self.rep.error("ast.space_width_unknown",
                                               format!("unknown space width {width:?}"),
                                               &format!("{path}.width"));
                            } else {
                                self.rep.warn("ast.space_width_unknown",
                                              format!("unknown space width {width:?}"),
                                              &format!("{path}.width"));
                            }
                        }
                    }
                }
                if let Some(em) = map.get("em") {
                    if !em.is_null() {
                        let ok = is_number(em).map(|v| v.is_finite() && v >= 0.0).unwrap_or(false);
                        if !ok {
                            self.rep.error("ast.space_em_invalid",
                                           "em must be a non-negative number",
                                           &format!("{path}.em"));
                        }
                    }
                }
            }
            "template" => {
                match map.get("template") {
                    Some(Value::String(name)) if !name.is_empty() => {
                        if !C::TEMPLATE_NAMES.contains(&name.as_str()) {
                            if self.strict {
                                self.rep.error("ast.template_unknown",
                                               format!("unknown template {name:?}"),
                                               &format!("{path}.template"));
                            } else {
                                self.rep.warn("ast.template_unknown",
                                              format!("unknown template {name:?}"),
                                              &format!("{path}.template"));
                            }
                        }
                    }
                    _ => {
                        self.rep.error("ast.template_name_missing",
                                       "template node needs a template name",
                                       &format!("{path}.template"));
                    }
                }
                self.slots(node, path, depth, true);
            }
            "matrix" => {
                let Some(rows) = map.get("rows").and_then(Value::as_array) else {
                    self.rep.error("ast.matrix_rows_missing", "matrix needs a rows list",
                                   &format!("{path}.rows"));
                    return;
                };
                for (r, row) in rows.iter().enumerate() {
                    let rpath = format!("{path}.rows.{r}");
                    let cells = if let Some(row_obj) = row.as_object() {
                        match row_obj.get("cells").and_then(Value::as_array) {
                            Some(cells) => cells,
                            None => {
                                self.rep.error("ast.matrix_cells_missing",
                                               "matrix row needs a cells list", &rpath);
                                continue;
                            }
                        }
                    } else if row.is_array() && !self.strict {
                        self.rep.warn("ast.matrix_row_legacy",
                                      "matrix row should be an object with cells", &rpath);
                        row.as_array().unwrap()
                    } else {
                        self.rep.error("ast.matrix_row_invalid",
                                       "matrix row must be an object with cells", &rpath);
                        continue;
                    };
                    for (c, cell) in cells.iter().enumerate() {
                        let cpath = format!("{rpath}.cells.{c}");
                        let Some(cell_items) = cell.as_array() else {
                            self.rep.error("ast.matrix_cell_not_list",
                                           "matrix cell must be a list of nodes", &cpath);
                            continue;
                        };
                        for (i, item) in cell_items.iter().enumerate() {
                            let ipath = format!("{cpath}.{i}");
                            self.node(item, &ipath, depth + 1);
                        }
                    }
                }
            }
            "pile" => {
                let Some(rows) = map.get("rows").and_then(Value::as_array) else {
                    self.rep.error("ast.pile_rows_missing", "pile needs a rows list",
                                   &format!("{path}.rows"));
                    return;
                };
                for (r, row) in rows.iter().enumerate() {
                    let rpath = format!("{path}.rows.{r}");
                    if !row.is_array() {
                        self.rep.error("ast.pile_row_not_list", "pile row must be a list of nodes",
                                       &rpath);
                        continue;
                    }
                    self.sequence(Some(row), &rpath, depth);
                }
            }
            "lines" => {
                let Some(lines) = map.get("lines").and_then(Value::as_array) else {
                    self.rep.error("ast.lines_missing", "lines node needs a lines list",
                                   &format!("{path}.lines"));
                    return;
                };
                if lines.is_empty() {
                    self.rep.error("ast.lines_empty", "lines node needs at least one line",
                                   &format!("{path}.lines"));
                }
                for (r, line) in lines.iter().enumerate() {
                    let lpath = format!("{path}.lines.{r}");
                    if !line.is_array() {
                        self.rep.error("ast.line_not_list", "line must be a list of nodes", &lpath);
                        continue;
                    }
                    self.sequence(Some(line), &lpath, depth);
                }
                for key in ["align", "valign"] {
                    if let Some(value) = map.get(key) {
                        if !value.is_null() && !value.is_string() {
                            self.rep.error(&format!("ast.{key}_not_string"),
                                           format!("{key} must be a string"),
                                           &format!("{path}.{key}"));
                        }
                    }
                }
            }
            "row" => {
                let Some(children) = map.get("children") else {
                    self.rep.error("ast.row_children_missing", "row needs a children list",
                                   &format!("{path}.children"));
                    return;
                };
                if !children.is_array() {
                    self.rep.error("ast.row_children_missing", "row needs a children list",
                                   &format!("{path}.children"));
                    return;
                }
                self.sequence(Some(children), &format!("{path}.children"), depth);
            }
            t if C::SLOT_NODE_TYPES.contains(&t) => {
                self.slots(node, path, depth, true);
                if let Some(kind) = map.get("kind") {
                    if !kind.is_null() && !kind.is_string() {
                        self.rep.error("ast.kind_not_string", "kind must be a string",
                                       &format!("{path}.kind"));
                    }
                }
            }
            "chem-structure" => self.require_prop(map, path, "smiles", true),
            "orbital" => self.require_prop(map, path, "config", false),
            "lewis" => self.require_prop(map, path, "element", true),
            _ => {}
        }
    }

    fn require_prop(&mut self, node: &serde_json::Map<String, Value>, path: &str,
                    key: &str, must_be_string: bool) {
        let node_type = node.get("type").and_then(Value::as_str).unwrap_or("");
        let value = node.get("props").and_then(Value::as_object).and_then(|p| p.get(key));
        match value {
            None | Some(Value::Null) => {
                self.rep.error(&format!("ast.{key}_missing"),
                               format!("{node_type} node needs props.{key}"),
                               &format!("{path}.props.{key}"));
            }
            Some(Value::String(s)) if s.is_empty() => {
                self.rep.error(&format!("ast.{key}_missing"),
                               format!("{node_type} node needs props.{key}"),
                               &format!("{path}.props.{key}"));
            }
            Some(v) if must_be_string && !v.is_string() => {
                self.rep.error(&format!("ast.{key}_invalid"),
                               format!("props.{key} has the wrong type"),
                               &format!("{path}.props.{key}"));
            }
            _ => {}
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct AstStats {
    pub nodes: usize,
    pub depth: usize,
    pub characters: usize,
}

fn walk_stats(value: &Value, depth: usize, nodes: &mut usize, max_depth: &mut usize,
              chars: &mut usize) {
    match value {
        Value::Array(items) => {
            for item in items {
                walk_stats(item, depth, nodes, max_depth, chars);
            }
        }
        Value::Object(map) => {
            if map.get("type").map(Value::is_string).unwrap_or(false) {
                *nodes += 1;
                *max_depth = (*max_depth).max(depth + 1);
                match map.get("type").and_then(Value::as_str) {
                    Some("char") => {
                        if let Some(Value::String(text)) = map.get("value") {
                            *chars += text.chars().count();
                        }
                    }
                    Some("text") => {
                        if let Some(Value::String(text)) = map.get("text") {
                            *chars += text.chars().count();
                        }
                    }
                    _ => {}
                }
            }
            for key in ["children", "slots", "rows", "lines"] {
                if let Some(child) = map.get(key) {
                    walk_stats(child, depth + 1, nodes, max_depth, chars);
                }
            }
        }
        _ => {}
    }
}

pub fn ast_stats(ast: &Value) -> AstStats {
    let mut stats = AstStats { nodes: 0, depth: 0, characters: 0 };
    walk_stats(ast, 0, &mut stats.nodes, &mut stats.depth, &mut stats.characters);
    stats
}

/// Validate the root and every node reachable from it.
pub fn validate_ast(ast: &Value, strict: bool) -> ValidationReport {
    let mut rep = ValidationReport::new();
    let Some(map) = ast.as_object() else {
        rep.error("ast.root_not_object", "AST root must be an object", "ast");
        return rep;
    };
    if map.get("type").and_then(Value::as_str) != Some("math") {
        rep.error("ast.root_type", "AST root must have type \"math\"", "ast.type");
    }
    let version_ok = matches!(map.get("version"), Some(Value::Number(n)) if n.as_i64() == Some(1));
    if !version_ok {
        rep.error("ast.root_version", "AST root must have version 1", "ast.version");
    }
    let style_ok = matches!(map.get("style").and_then(Value::as_str), Some(s) if C::KINDS.contains(&s));
    if !style_ok {
        rep.error("ast.root_style", "AST root style must be \"display\" or \"inline\"", "ast.style");
    }
    let Some(children) = map.get("children") else {
        rep.error("ast.root_children", "AST root needs a children list", "ast.children");
        return rep;
    };
    if !children.is_array() {
        rep.error("ast.root_children", "AST root needs a children list", "ast.children");
        return rep;
    }
    let mut walker = Walker { rep: &mut rep, strict, nodes: 0, max_depth: 0 };
    walker.sequence(Some(children), "ast.children", 1);
    if let Some(metadata) = map.get("metadata") {
        if metadata.is_object() {
            check_json_value(metadata, "ast.metadata", &mut rep, 0);
        }
    }
    rep
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn lines_doc(lines: Value) -> Value {
        json!({
            "version": 1,
            "type": "math",
            "style": "display",
            "children": [{
                "type": "lines",
                "lines": lines,
                "align": "at=",
                "valign": "bottom",
                "props": {}
            }]
        })
    }

    #[test]
    fn lines_nodes_validate_and_count_their_lines() {
        let doc = lines_doc(json!([
            [{"type": "char", "value": "x", "role": "variable"},
             {"type": "char", "value": "=", "role": "relation"}],
            []
        ]));
        let report = validate_ast(&doc, true);
        assert!(report.ok(), "{:?}", report.codes());
        let stats = ast_stats(&doc);
        assert_eq!(stats.nodes, 4, "root + lines + two chars");
        assert_eq!(stats.characters, 2);
    }

    #[test]
    fn lines_nodes_reject_missing_and_malformed_lines() {
        let missing = json!({"version": 1, "type": "math", "style": "display",
            "children": [{"type": "lines", "align": "left"}]});
        assert!(!validate_ast(&missing, true).ok());
        let malformed = lines_doc(json!(["not a line"]));
        assert!(!validate_ast(&malformed, true).ok());
        let empty = lines_doc(json!([]));
        assert!(!validate_ast(&empty, true).ok());
    }
}
