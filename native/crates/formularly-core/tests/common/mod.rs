#![allow(dead_code)]

use serde_json::{json, Value};

use formularly_core::{
    derive_render, BuildOptions, EquationObject, RenderOptions,
};

pub fn quadratic_ast(style: &str) -> Value {
    json!({
        "version": 1,
        "type": "math",
        "style": style,
        "children": [
            {"type": "char", "value": "x", "role": "variable"},
            {"type": "char", "value": "=", "role": "relation"},
            {
                "type": "template", "template": "frac", "props": {},
                "slots": [
                    [
                        {"type": "char", "value": "-", "role": "operator"},
                        {"type": "char", "value": "b", "role": "variable"},
                        {"type": "char", "value": "±", "role": "operator"},
                        {
                            "type": "template", "template": "root", "props": {"index": false},
                            "slots": [[
                                {"type": "char", "value": "b", "role": "variable"},
                                {
                                    "type": "template", "template": "scripts",
                                    "props": {"hasSup": true, "hasSub": false},
                                    "slots": [
                                        [{"type": "char", "value": "b", "role": "variable"}],
                                        [],
                                        [{"type": "char", "value": "2", "role": "number"}]
                                    ]
                                },
                                {"type": "char", "value": "-", "role": "operator"},
                                {"type": "char", "value": "4", "role": "number"},
                                {"type": "char", "value": "a", "role": "variable"},
                                {"type": "char", "value": "c", "role": "variable"}
                            ]]
                        }
                    ],
                    [
                        {"type": "char", "value": "2", "role": "number"},
                        {"type": "char", "value": "a", "role": "variable"}
                    ]
                ]
            }
        ]
    })
}

pub fn partition_matrix_ast() -> Value {
    json!({
        "version": 1, "type": "math", "style": "display",
        "children": [
            {
                "type": "matrix",
                "props": {
                    "fence": "bracket",
                    "colLines": [{"after": 0, "style": "dash"}],
                    "rowLines": [{"after": 0, "style": "solid"}]
                },
                "rows": [
                    {"cells": [
                        [{"type": "char", "value": "a", "role": "variable"}],
                        [{"type": "char", "value": "b", "role": "variable"}]
                    ]},
                    {"cells": [
                        [{"type": "char", "value": "c", "role": "variable"}],
                        [{"type": "char", "value": "d", "role": "variable"}]
                    ]}
                ]
            },
            {"type": "chem-structure", "props": {"smiles": "CCO"}}
        ]
    })
}

pub fn small_render() -> Value {
    derive_render(48.0, 18.0, 6.0, &RenderOptions {
        font_size_pt: 12.0, dpi: 96, color: "#000000", media: None,
    })
}

pub fn make_object_with(ast: Option<Value>, kind: &str, eq_id: Option<&str>, rev: i64,
                        render: Option<Value>, numbering: Option<Value>, metadata: Option<Value>)
                        -> EquationObject {
    let ast = ast.unwrap_or_else(|| quadratic_ast(kind));
    let render = render.unwrap_or_else(small_render);
    let metadata = metadata.unwrap_or_else(|| json!({
        "title": "Quadratic formula",
        "generator": formularly_core::GENERATOR,
    }));
    EquationObject::build(ast, BuildOptions {
        id: eq_id.map(|s| s.to_string()),
        rev: Some(rev),
        kind: Some(kind.to_string()),
        source: Some("editor".to_string()),
        latex: Some(json!("x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}")),
        numbering,
        render: Some(render),
        metadata: Some(metadata),
        ..Default::default()
    }).expect("object builds")
}

pub fn make_object() -> EquationObject {
    make_object_with(None, "inline", None, 1, None, None, None)
}
