//! Bridge between AST comparison and the document reconcile workflow.
//!
//! Documents store a lossless AST sidecar next to each equation object.  When
//! a package is reopened the stored AST is compared with the AST recovered
//! from the live object.  A rewrite that only changes presentation attributes
//! must not be reported as an external edit; a real content change must be.

use serde_json::{json, Value};

use super::canonical::{canonical_hash, normalize_ast};
use super::diff::diff_ast;
use super::merge::{merge3, record_field};
use super::semantic::semantic_hash;

fn is_empty(ast: &Value) -> bool {
    let map = match ast {
        Value::Object(map) => map,
        _ => return true,
    };
    match map.get("type").and_then(|v| v.as_str()) {
        None | Some("math") | Some("row") => {}
        _ => return false,
    }
    match map.get("children") {
        Some(Value::Array(items)) => items.is_empty(),
        _ => true,
    }
}

/// Compare a stored sidecar AST with the AST recovered from the document.
pub fn compare_for_reconcile(stored_ast: &Value, live_ast: &Value, include_style: bool) -> Value {
    let stored = normalize_ast(stored_ast);
    let live = normalize_ast(live_ast);
    let stored_canonical = canonical_hash(&stored);
    let live_canonical = canonical_hash(&live);
    let stored_semantic = semantic_hash(&stored, include_style);
    let live_semantic = semantic_hash(&live, include_style);
    let mut report = json!({
        "stored_canonical_hash": stored_canonical,
        "live_canonical_hash": live_canonical,
        "stored_semantic_hash": stored_semantic,
        "live_semantic_hash": live_semantic,
        "canonical_equal": stored_canonical == live_canonical,
        "semantic_equal": stored_semantic == live_semantic,
    });
    if is_empty(&stored) && is_empty(&live) {
        report["clean"] = json!(true);
        report["reason"] = json!("empty");
        report["external_edit"] = json!(false);
        report["changes"] = json!([]);
        return report;
    }
    if is_empty(&stored) {
        report["clean"] = json!(false);
        report["reason"] = json!("empty_stored");
        report["external_edit"] = json!(true);
        report["changes"] = diff_ast(&stored, &live, false, include_style)["changes"].clone();
        return report;
    }
    if stored_semantic == live_semantic {
        let reason = if stored_canonical == live_canonical { "identical" } else { "formatting_only" };
        report["clean"] = json!(true);
        report["reason"] = json!(reason);
        report["external_edit"] = json!(false);
        report["changes"] = json!([]);
        return report;
    }
    let diff = diff_ast(&stored, &live, true, include_style);
    report["clean"] = json!(false);
    report["reason"] = json!("semantic_change");
    report["external_edit"] = json!(true);
    report["changes"] = diff["changes"].clone();
    report["diff"] = diff;
    report
}

/// Merge an editor save with a potentially newer live document copy.
pub fn reconcile_merge(stored_ast: &Value, live_ast: &Value, edited_ast: &Value, policy: &str) -> Result<Value, String> {
    let stored = normalize_ast(stored_ast);
    let live = normalize_ast(live_ast);
    let edited = normalize_ast(edited_ast);
    let mut result = merge3(&stored, &live, &edited, policy)?;
    result["base_unchanged"] = json!(semantic_hash(&live, false) == semantic_hash(&stored, false));
    Ok(result)
}

/// Compare a sidecar record with a live AST.
pub fn compare_record_for_reconcile(record: &Value, live_ast: &Value, include_style: bool) -> Value {
    let empty = json!({});
    compare_for_reconcile(record_field(record, "ast").unwrap_or(&empty), live_ast, include_style)
}

fn record_rev(record: &Value) -> i64 {
    match record.get("rev") {
        Some(Value::Number(n)) => n.as_i64().unwrap_or(1),
        Some(Value::String(text)) => text.trim().parse().unwrap_or(1),
        _ => 1,
    }
}

/// Record-level variant of [`reconcile_merge`] with revision lineage.
pub fn reconcile_record_merge(stored_record: &Value, live_ast: &Value, edited_ast: &Value, policy: &str) -> Result<Value, String> {
    let empty = json!({});
    let stored_ast = record_field(stored_record, "ast").unwrap_or(&empty);
    let mut result = reconcile_merge(stored_ast, live_ast, edited_ast, policy)?;
    let stored_rev = record_rev(stored_record);
    let base_unchanged = result.get("base_unchanged").and_then(|v| v.as_bool()).unwrap_or(false);
    let (ours_rev, theirs_rev, next_rev, parents) = if base_unchanged {
        (stored_rev, stored_rev + 1, stored_rev + 1, vec![stored_rev])
    } else {
        (stored_rev + 1, stored_rev + 1, stored_rev + 2, vec![stored_rev + 1])
    };
    result["id"] = record_field(stored_record, "id").cloned().unwrap_or(Value::Null);
    result["lineage"] = json!({
        "base_rev": stored_rev,
        "ours_rev": ours_rev,
        "theirs_rev": theirs_rev,
        "rev": next_rev,
        "parents": parents,
    });
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::astmerge::canonical::create_math;

    fn doc(children: Vec<Value>) -> Value {
        create_math(Some(&children), "display", None)
    }

    fn ch(value: &str, role: &str) -> Value {
        json!({"type": "char", "value": value, "role": role})
    }

    #[test]
    fn identical_and_formatting_only_are_clean() {
        let stored = doc(vec![ch("x", "variable")]);
        let report = compare_for_reconcile(&stored, &stored.clone(), false);
        assert_eq!(report["clean"], true);
        assert_eq!(report["reason"], "identical");
        assert_eq!(report["external_edit"], false);
        let coloured = json!({"type": "math", "children": [{"type": "char", "value": "x", "role": "variable", "color": "red"}]});
        let report = compare_for_reconcile(&stored, &coloured, false);
        assert_eq!(report["clean"], true);
        assert_eq!(report["reason"], "formatting_only");
        assert_eq!(report["canonical_equal"], false);
        assert_eq!(report["semantic_equal"], true);
    }

    #[test]
    fn semantic_change_is_external_edit() {
        let stored = doc(vec![ch("x", "variable")]);
        let live = doc(vec![ch("y", "variable")]);
        let report = compare_for_reconcile(&stored, &live, false);
        assert_eq!(report["clean"], false);
        assert_eq!(report["reason"], "semantic_change");
        assert_eq!(report["external_edit"], true);
        assert_eq!(report["changes"][0]["path"], "/children/0/value");
    }

    #[test]
    fn empty_cases() {
        let empty = json!({"type": "math", "children": []});
        let report = compare_for_reconcile(&empty, &empty.clone(), false);
        assert_eq!(report["reason"], "empty");
        assert_eq!(report["clean"], true);
        let live = doc(vec![ch("x", "variable")]);
        let report = compare_for_reconcile(&empty, &live, false);
        assert_eq!(report["reason"], "empty_stored");
        assert_eq!(report["clean"], false);
        assert_eq!(report["external_edit"], true);
    }

    #[test]
    fn reconcile_merge_and_record_lineage() {
        let stored = doc(vec![ch("x", "variable")]);
        let edited = doc(vec![ch("a", "variable")]);
        let result = reconcile_merge(&stored, &stored.clone(), &edited, "ours").unwrap();
        assert_eq!(result["ok"], true);
        assert_eq!(result["base_unchanged"], true);
        let record = json!({"id": "eq_1", "rev": 4, "ast": stored});
        let result = reconcile_record_merge(&record, &stored_for(&record), &edited, "ours").unwrap();
        assert_eq!(result["lineage"]["rev"], 5);
        assert_eq!(result["lineage"]["parents"], json!([4]));
        let live = doc(vec![ch("x", "variable"), ch("+", "operator")]);
        let result = reconcile_record_merge(&record, &live, &edited, "ours").unwrap();
        assert_eq!(result["lineage"]["rev"], 6);
        assert_eq!(result["lineage"]["parents"], json!([5]));
        let report = compare_record_for_reconcile(&record, &live, false);
        assert_eq!(report["reason"], "semantic_change");
    }

    fn stored_for(record: &Value) -> Value {
        record["ast"].clone()
    }
}
