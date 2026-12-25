use formularly_ooxml::astmerge::canonical::{canonical_json, iter_nodes, normalize_ast, validate_ast};
use formularly_ooxml::astmerge::semantic::semantically_equal;
use formularly_ooxml::latex::to_latex;
use formularly_ooxml::object::validate_ast as validate_payload_ast;
use formularly_ooxml::omml::omml_xml_to_ast_children;
use serde_json::{json, Value};

fn lines_doc(align: &str, valign: &str) -> Value {
    json!({
        "version": 1,
        "type": "math",
        "style": "display",
        "children": [{
            "type": "lines",
            "lines": [
                [{"type": "char", "value": "x", "role": "variable"},
                 {"type": "char", "value": "=", "role": "relation"},
                 {"type": "char", "value": "1", "role": "number"}],
                [{"type": "char", "value": "y", "role": "variable"},
                 {"type": "char", "value": "=", "role": "relation"},
                 {"type": "char", "value": "2", "role": "number"}]
            ],
            "align": align,
            "valign": valign,
            "props": {}
        }]
    })
}

#[test]
fn lines_canonical_form_is_lossless_and_validates() {
    let doc = lines_doc("at=", "bottom");
    let normalized = normalize_ast(&doc);
    let node = &normalized["children"][0];
    assert_eq!(node["type"], "lines");
    assert_eq!(node["align"], "at=");
    assert_eq!(node["valign"], "bottom");
    assert_eq!(node["lines"].as_array().unwrap().len(), 2);
    assert_eq!(node["lines"][0][1]["value"], "=");
    assert_eq!(node["props"], json!({}));
    assert_eq!(canonical_json(&normalize_ast(&normalized)), canonical_json(&normalized));
    assert_eq!(validate_ast(&normalized)["ok"], true);
    assert!(validate_payload_ast(&normalized).is_empty());
    let paths: Vec<String> = iter_nodes(&normalized)
        .into_iter()
        .map(|(path, _)| path.join("/"))
        .collect();
    assert!(paths.iter().any(|p| p == "children/0/lines/0/1"), "{paths:?}");
    assert!(paths.iter().any(|p| p == "children/0/lines/1/2"), "{paths:?}");
    // Aliases normalize to the canonical values and defaults fill in.
    let aliased = normalize_ast(&json!({
        "type": "math", "children": [{
            "type": "lines", "align": "c", "props": {"valign": "bottom", "extra": 1},
            "lines": []
        }]
    }));
    let node = &aliased["children"][0];
    assert_eq!(node["align"], "center");
    assert_eq!(node["valign"], "bottom");
    assert_eq!(node["lines"], json!([[]]));
    assert_eq!(node["props"], json!({"extra": 1}));
    // Missing lines fail validation.
    let bad = json!({"version": 1, "type": "math", "style": "display", "children": [{"type": "lines"}]});
    assert!(!validate_payload_ast(&bad).is_empty());
}

#[test]
fn lines_semantic_projection_ignores_colour_and_tracks_alignment() {
    let plain = lines_doc("left", "center");
    let mut coloured = plain.clone();
    coloured["children"][0]["color"] = json!("#ff0000");
    assert!(semantically_equal(&plain, &coloured, false));
    let right = lines_doc("right", "center");
    assert!(!semantically_equal(&plain, &right, false));
    let bottom = lines_doc("left", "bottom");
    assert!(!semantically_equal(&plain, &bottom, false));
}

#[test]
fn omml_equation_array_parses_to_lines_with_alignment_and_vertical_placement() {
    let xml = r#"<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
        <m:eqArr><m:eqArrPr><m:baseJc m:val="bottom"/></m:eqArrPr>
            <m:e><m:r><m:t>x</m:t></m:r><m:r><m:t>&amp;</m:t></m:r><m:r><m:t>=</m:t></m:r><m:r><m:t>1</m:t></m:r></m:e>
            <m:e><m:r><m:t>y</m:t></m:r><m:r><m:t>&amp;</m:t></m:r><m:r><m:t>=</m:t></m:r><m:r><m:t>2</m:t></m:r></m:e>
        </m:eqArr>
    </m:oMath>"#;
    let (children, display) = omml_xml_to_ast_children(xml).unwrap();
    assert!(!display);
    assert_eq!(children.len(), 1);
    let node = &children[0];
    assert_eq!(node["type"], "lines");
    assert_eq!(node["align"], "at=");
    assert_eq!(node["valign"], "bottom");
    assert_eq!(node["lines"][0].as_array().unwrap().len(), 3);
    assert_eq!(node["lines"][0][1]["value"], "=");

    let left = r#"<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"><m:eqArr>
        <m:e><m:r><m:t>&amp;</m:t></m:r><m:r><m:t>a</m:t></m:r></m:e>
        <m:e><m:r><m:t>&amp;</m:t></m:r><m:r><m:t>b</m:t></m:r></m:e>
    </m:eqArr></m:oMath>"#;
    let (children, _) = omml_xml_to_ast_children(left).unwrap();
    assert_eq!(children[0]["align"], "left");

    let centered = r#"<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"><m:eqArr>
        <m:e><m:r><m:t>a</m:t></m:r></m:e>
        <m:e><m:r><m:t>b</m:t></m:r></m:e>
    </m:eqArr></m:oMath>"#;
    let (children, _) = omml_xml_to_ast_children(centered).unwrap();
    assert_eq!(children[0]["type"], "lines");
    assert_eq!(children[0]["align"], "center");
    assert_eq!(children[0]["valign"], "center");
}

#[test]
fn rust_latex_serializer_matches_the_editor_for_stacked_lines() {
    assert_eq!(
        to_latex(&lines_doc("left", "center")),
        r"\begin{array}{l} x=1 \\ y=2 \end{array}"
    );
    assert_eq!(
        to_latex(&lines_doc("center", "top")),
        r"\begin{gathered} x=1 \\ y=2 \end{gathered}"
    );
    assert_eq!(
        to_latex(&lines_doc("right", "bottom")),
        r"\begin{array}{r} x=1 \\ y=2 \end{array}"
    );
    assert_eq!(
        to_latex(&lines_doc("at=", "center")),
        r"\begin{aligned} x & =1 \\ y & =2 \end{aligned}"
    );
}
