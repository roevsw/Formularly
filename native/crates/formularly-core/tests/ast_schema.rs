mod common;

use serde_json::json;

use formularly_core::{ast_stats, validate_ast};

fn codes(report: &formularly_core::ValidationReport) -> (Vec<String>, Vec<String>) {
    (report.codes().iter().map(|s| s.to_string()).collect(),
     report.warning_codes().iter().map(|s| s.to_string()).collect())
}

#[test]
fn valid_quadratic_ast() {
    let rep = validate_ast(&common::quadratic_ast("display"), true);
    assert!(rep.ok(), "{:?}", rep.to_json());
    assert!(rep.warnings.is_empty());
}

#[test]
fn partition_matrix_and_chemistry_nodes_are_valid() {
    let rep = validate_ast(&common::partition_matrix_ast(), true);
    assert!(rep.ok(), "{:?}", rep.to_json());
}

#[test]
fn ast_stats_counts_nodes() {
    let stats = ast_stats(&common::quadratic_ast("display"));
    assert_eq!(stats.nodes, 18);
    assert!(stats.depth >= 3);
    assert!(stats.characters > 5);
}

#[test]
fn extra_node_fields_are_preserved_not_rejected() {
    let ast = json!({
        "version": 1, "type": "math", "style": "inline",
        "children": [{"type": "char", "value": "x", "role": "variable",
                      "props": {"custom": [1, 2, 3]}}],
    });
    assert!(validate_ast(&ast, true).ok());
}

#[test]
fn bad_root_is_reported() {
    let rep = validate_ast(&json!([]), true);
    assert!(rep.codes().contains(&"ast.root_not_object"));
    let rep = validate_ast(&json!({"type": "row", "children": []}), true);
    assert!(rep.codes().contains(&"ast.root_type"));
    let rep = validate_ast(&json!({"version": 2, "type": "math", "style": "display", "children": []}), true);
    assert!(rep.codes().contains(&"ast.root_version"));
    let rep = validate_ast(&json!({"version": 1, "type": "math", "style": "block", "children": []}), true);
    assert!(rep.codes().contains(&"ast.root_style"));
    let rep = validate_ast(&json!({"version": 1, "type": "math", "style": "display"}), true);
    assert!(rep.codes().contains(&"ast.root_children"));
}

#[test]
fn char_requires_string_value_and_known_role() {
    let ast = json!({"version": 1, "type": "math", "style": "display",
                     "children": [{"type": "char", "value": 5, "role": "variable"}]});
    let (errs, _) = codes(&validate_ast(&ast, true));
    assert!(errs.contains(&"ast.char_value".to_string()));
    let ast = json!({"version": 1, "type": "math", "style": "display",
                     "children": [{"type": "char", "value": "x", "role": "purple"}]});
    let (errs, _) = codes(&validate_ast(&ast, true));
    assert!(errs.contains(&"ast.role_unknown".to_string()));
    let (errs2, warns2) = codes(&validate_ast(&ast, false));
    assert!(errs2.is_empty());
    assert!(warns2.contains(&"ast.role_unknown".to_string()));
    let ast = json!({"version": 1, "type": "math", "style": "display",
                     "children": [{"type": "char", "value": "x"}]});
    let rep = validate_ast(&ast, true);
    assert!(rep.ok());
    assert!(rep.warning_codes().contains(&"ast.role_missing"));
}

#[test]
fn text_node() {
    let mut ast = json!({"version": 1, "type": "math", "style": "display",
                         "children": [{"type": "text", "text": 3, "role": "text"}]});
    assert!(validate_ast(&ast, true).codes().contains(&"ast.text_value"));
    ast["children"][0]["text"] = json!("hello");
    assert!(validate_ast(&ast, true).ok());
}

#[test]
fn space_width_and_em() {
    let ast = json!({"version": 1, "type": "math", "style": "display",
                     "children": [{"type": "space", "width": "huge", "em": -1}]});
    let (errs, _) = codes(&validate_ast(&ast, true));
    assert!(errs.contains(&"ast.space_width_unknown".to_string()));
    assert!(errs.contains(&"ast.space_em_invalid".to_string()));
    let ok = json!({"version": 1, "type": "math", "style": "display",
                    "children": [{"type": "space", "width": "custom", "em": 0.5}]});
    assert!(validate_ast(&ok, true).ok());
}

#[test]
fn template_slots() {
    let ast = json!({"version": 1, "type": "math", "style": "display",
                     "children": [{"type": "template", "template": "frac"}]});
    assert!(validate_ast(&ast, true).codes().contains(&"ast.slots_missing"));
    let ast = json!({"version": 1, "type": "math", "style": "display",
                     "children": [{"type": "template", "template": "mystery", "slots": [[], []]}]});
    assert!(validate_ast(&ast, true).codes().contains(&"ast.template_unknown"));
    let (errs, warns) = codes(&validate_ast(&ast, false));
    assert!(errs.is_empty());
    assert!(warns.contains(&"ast.template_unknown".to_string()));
    let ast = json!({"version": 1, "type": "math", "style": "display",
                     "children": [{"type": "template", "template": "frac",
                                   "slots": [[], "not-a-list"]}]});
    assert!(validate_ast(&ast, true).codes().contains(&"ast.slot_not_list"));
}

#[test]
fn matrix_rows_and_cells() {
    let ast = json!({"version": 1, "type": "math", "style": "display",
                     "children": [{"type": "matrix", "rows": [{"cells": [["bad"]]}]}]});
    assert!(validate_ast(&ast, true).codes().contains(&"ast.node_not_object"));
    let ast = json!({"version": 1, "type": "math", "style": "display",
                     "children": [{"type": "matrix", "rows": [[
                         [{"type": "char", "value": "a", "role": "variable"}]]]}]});
    assert!(validate_ast(&ast, true).codes().contains(&"ast.matrix_row_invalid"));
    let (errs, warns) = codes(&validate_ast(&ast, false));
    assert!(errs.is_empty());
    assert!(warns.contains(&"ast.matrix_row_legacy".to_string()));
    let ast = json!({"version": 1, "type": "math", "style": "display",
                     "children": [{"type": "matrix"}]});
    assert!(validate_ast(&ast, true).codes().contains(&"ast.matrix_rows_missing"));
}

#[test]
fn pile_rows() {
    let ast = json!({"version": 1, "type": "math", "style": "display",
                     "children": [{"type": "pile", "rows": [[
                         {"type": "char", "value": "1", "role": "number"}]]}]});
    assert!(validate_ast(&ast, true).ok());
    let mut bad = ast.clone();
    bad["children"][0]["rows"] = json!(["oops"]);
    assert!(validate_ast(&bad, true).codes().contains(&"ast.pile_row_not_list"));
}

#[test]
fn slot_nodes_and_chemistry() {
    let ast = json!({"version": 1, "type": "math", "style": "display",
                     "children": [{"type": "accent", "kind": "hat",
                                   "slots": [[{"type": "char", "value": "x", "role": "variable"}]]}]});
    assert!(validate_ast(&ast, true).ok());
    let ast = json!({"version": 1, "type": "math", "style": "display",
                     "children": [{"type": "chem-structure", "props": {}}]});
    assert!(validate_ast(&ast, true).codes().contains(&"ast.smiles_missing"));
    let ast = json!({"version": 1, "type": "math", "style": "display",
                     "children": [{"type": "orbital", "props": {"config": "[Ne] 3s2"}}]});
    assert!(validate_ast(&ast, true).ok());
}

#[test]
fn unknown_node_type_is_strict_error_but_lenient_warning() {
    let ast = json!({"version": 1, "type": "math", "style": "display",
                     "children": [{"type": "widget", "props": {"x": 1}}]});
    let rep = validate_ast(&ast, true);
    assert!(rep.codes().contains(&"ast.unknown_node_type"));
    let rep = validate_ast(&ast, false);
    assert!(rep.ok());
    assert!(rep.warning_codes().contains(&"ast.unknown_node_type"));
}

#[test]
fn nul_characters_are_reported() {
    let ast = json!({"version": 1, "type": "math", "style": "display",
                     "children": [{"type": "char", "value": "x\u{0}", "role": "variable"}]});
    assert!(validate_ast(&ast, true).codes().contains(&"ast.nul_string"));
}

#[test]
fn depth_limit_is_enforced() {
    let mut node = json!({"type": "char", "value": "x", "role": "variable"});
    for _ in 0..140 {
        node = json!({"type": "fence", "slots": [[node]], "props": {"left": "(", "right": ")"}});
    }
    let ast = json!({"version": 1, "type": "math", "style": "display", "children": [node]});
    assert!(validate_ast(&ast, true).codes().contains(&"ast.too_deep"));
}
