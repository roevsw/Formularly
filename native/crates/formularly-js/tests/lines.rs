//! Stacked-line equations through the embedded QuickJS engine.

use formularly_core::engine::MathEngine;
use formularly_js::JsEngine;
use serde_json::json;

fn stacked_ast() -> serde_json::Value {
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
            "align": "at=",
            "valign": "bottom",
            "props": {}
        }]
    })
}

#[test]
fn embedded_engine_lays_out_renders_and_round_trips_stacked_lines() {
    let engine = JsEngine::new().expect("engine");
    let ast = stacked_ast();
    let normalized = engine.normalize_ast(&ast).unwrap();
    assert_eq!(normalized["children"][0]["type"], "lines");
    assert_eq!(normalized["children"][0]["align"], "at=");
    assert_eq!(normalized["children"][0]["valign"], "bottom");

    let layout = engine.layout(&normalized, &json!({"editing": true})).unwrap();
    assert!(layout["w"].as_f64().unwrap() > 0.0);
    let hits = layout["hits"].as_array().unwrap();
    let row_hits: Vec<_> = hits
        .iter()
        .filter(|h| h["path"].as_array().map(|p| p.len() == 1 && p[0]["row"].is_number()).unwrap_or(false))
        .collect();
    assert_eq!(row_hits.len(), 8, "4 boundaries per three-node line");
    let containers = layout["containers"].as_array().unwrap();
    let line_containers: Vec<_> = containers
        .iter()
        .filter(|c| c["path"].as_array().map(|p| p.len() == 1 && p[0]["row"].is_number()).unwrap_or(false))
        .collect();
    assert_eq!(line_containers.len(), 2);
    let ops = layout["ops"].as_array().unwrap();
    let equals_x: Vec<f64> = ops
        .iter()
        .filter(|o| o["t"] == "text" && o["text"] == "=")
        .map(|o| o["x"].as_f64().unwrap())
        .collect();
    assert_eq!(equals_x.len(), 2);
    assert!((equals_x[0] - equals_x[1]).abs() < 1e-6, "relation column {equals_x:?}");

    let rendered = engine.render_svg(&normalized, &json!({"fontSize": 24})).unwrap();
    let svg = rendered["svg"].as_str().unwrap();
    assert!(svg.starts_with("<svg ") && svg.contains("viewBox="));
    let rendered_metrics = engine.render_ast(&normalized, &json!({"fontSize": 14})).unwrap();
    assert!(rendered_metrics.height_pt() > 14.0);

    let omml = engine.ast_to_omml(&normalized, true).unwrap();
    let xml = omml["xml"].as_str().unwrap();
    assert!(xml.contains("<m:eqArr>"));
    assert!(xml.contains("&amp;"));
    assert!(xml.contains("<m:baseJc m:val=\"bottom\"/>"));
    let back = engine.omml_to_ast(xml).unwrap();
    let node = &back["children"][0];
    assert_eq!(node["type"], "lines");
    assert_eq!(node["align"], "at=");
    assert_eq!(node["valign"], "bottom");
    assert_eq!(node["lines"].as_array().unwrap().len(), 2);

    let latex = engine.to_latex(&normalized).unwrap();
    assert!(latex.starts_with("\\begin{aligned}"), "{latex}");
    let parsed = engine.parse_latex("\\begin{gathered} a=1 \\\\ b=2 \\end{gathered}").unwrap();
    assert_eq!(parsed["children"][0]["type"], "lines");
    assert_eq!(parsed["children"][0]["align"], "center");
    assert_eq!(
        engine.to_latex(&parsed).unwrap(),
        "\\begin{gathered} a=1 \\\\ b=2 \\end{gathered}"
    );

    let object = engine
        .build_equation_object_from_ast(
            &normalized,
            &json!({"id": "eq_0123456789AB", "now": "2026-01-02T03:04:05Z", "fontSize": 14}),
        )
        .unwrap();
    assert_eq!(object.object["ast"]["children"][0]["type"], "lines");
    assert_eq!(object.object["ast"]["children"][0]["align"], "at=");
    let payload = object.canonical.clone();
    let verified = engine.verify_equation_object(&payload, &json!({})).unwrap();
    assert_eq!(verified["ok"], true, "{verified}");
}
