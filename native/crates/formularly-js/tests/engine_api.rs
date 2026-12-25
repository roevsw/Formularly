//! Integration tests for the JavaScript engine host API.
//!
//! The tests cover the QuickJS host, the Node.js host, determinism, the
//! equation-object payloads, batch calls, the render cache and structured
//! errors.

use base64::Engine as _;
use formularly_core::engine::MathEngine;
use formularly_core::PRODUCT_VERSION;
use formularly_js::{
    bundle_bytes, bundle_sha256, locate_node, EngineError, InvokeRequest, JsEngine, JsEnginePool,
    NodeEngine, RenderRequest,
};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};

const QUADRATIC: &str = r"x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}";
const QUADRATIC_LATEX: &str = r"x=\frac{-b\pm \sqrt{b^{2}-4ac}}{2a}";
const QUADRATIC_AST_HASH: &str = "ac413bc1d46ccb20bb71fe8b8c867b47951114e26f73f07250c54672b11e46e0";
const QUADRATIC_FORMAT_HASH: &str = "e50dfca393fb1b1762ef0874ed6b814eff8ea95ec3aeb4d67fd1923b71111127";
const FIXED_ID: &str = "eq_0123456789AB";
const FIXED_NOW: &str = "2026-01-02T03:04:05Z";

const CONSTRUCTS: &[&str] = &[
    r"\int_{-\infty}^{\infty} e^{-x^2} dx = \sqrt{\pi}",
    r"\sum_{n=1}^{\infty} \frac{1}{n^2} = \frac{\pi^2}{6}",
    r"\overset{ignition}{\to}",
    r"2H_2 + O_2 \overset{ignition}{\to} 2H_2O",
    r"\ce{2H2 + O2 -> 2H2O}",
    r"\begin{pmatrix} a & b \\ c & d \end{pmatrix}",
    r"\mathrm{det}(A)",
    r"\frac{1}{2}",
    r"x^2 + y^2 = z^2",
];

fn sha256_hex(bytes: &[u8]) -> String {
    let digest = Sha256::digest(bytes);
    let mut out = String::with_capacity(64);
    for byte in digest {
        out.push_str(&format!("{byte:02x}"));
    }
    out
}

fn fixed_object_options(render: bool) -> Value {
    let mut options = json!({
        "id": FIXED_ID,
        "now": FIXED_NOW,
        "title": "Quadratic formula",
        "description": "Roots of ax^2 + bx + c = 0",
    });
    if !render {
        options["render"] = json!(false);
    }
    options
}

#[test]
fn health_handshake_matches_product_version_and_bundle() {
    let engine = JsEngine::new().expect("engine");
    let health = engine.health().unwrap();
    assert!(health.ok);
    assert_eq!(health.engine, "formularly-js");
    assert_eq!(health.engine_version, PRODUCT_VERSION);
    assert_eq!(health.product_version, PRODUCT_VERSION);
    assert!(health.version_match);
    assert_eq!(health.runtime, "quickjs");
    assert_eq!(health.bundle_sha256, bundle_sha256());
    assert_eq!(health.bundle_bytes, bundle_bytes());
    assert!(health.bundle_bytes > 700_000, "bundle is {} bytes", health.bundle_bytes);
    assert_eq!(health.payload_format, "formularly-equation");
    assert_eq!(health.payload_version, 1);
    for method in [
        "renderEquation",
        "renderAst",
        "buildEquationObject",
        "parseEquationObject",
        "verifyEquationObject",
        "updateEquationObject",
        "embedEquationInSvg",
        "equationToOfficeMeta",
        "toWordOmml",
        "canonicalJson",
        "batch",
    ] {
        assert!(health.has_method(method), "missing method {method}");
    }
    let file = std::fs::read(concat!(env!("CARGO_MANIFEST_DIR"), "/src/engine_bundle.js")).unwrap();
    assert_eq!(sha256_hex(&file), bundle_sha256());
}

#[test]
fn renders_quadratic_with_golden_metrics_and_anchor() {
    let engine = JsEngine::new().unwrap();
    let rendered = engine.render_equation(QUADRATIC, &json!({})).unwrap();
    assert_eq!(rendered.latex, QUADRATIC_LATEX);
    assert_eq!(rendered.kind, "display");
    assert_eq!(rendered.ast["type"], "math");
    assert_eq!(rendered.ast["style"], "display");
    assert!(rendered.svg.starts_with("<svg "), "{}", &rendered.svg[..60.min(rendered.svg.len())]);
    assert!(rendered.svg.ends_with("</svg>"));
    assert!(rendered.svg.contains("viewBox="));
    assert!((rendered.width_pt() - 107.2265).abs() < 1e-4, "width {}", rendered.width_pt());
    assert!((rendered.height_pt() - 28.0704).abs() < 1e-4, "height {}", rendered.height_pt());
    assert!((rendered.depth_pt() - 8.712).abs() < 1e-4, "depth {}", rendered.depth_pt());
    assert_eq!(rendered.font_size_pt(), 12.0);
    assert_eq!(rendered.dpi(), 600);
    assert_eq!(rendered.ast_hash(), QUADRATIC_AST_HASH);
    assert_eq!(rendered.semantic_hash(), QUADRATIC_AST_HASH);
    assert_eq!(rendered.format_hash(), QUADRATIC_FORMAT_HASH);
    assert!((rendered.width_em - 8.9355).abs() < 1e-4, "width_em {}", rendered.width_em);
    assert!((rendered.depth_em - 0.726).abs() < 1e-4, "depth_em {}", rendered.depth_em);

    // Baseline anchor: depth is padded up to the next half-point so the
    // Word position is exact.
    assert!(rendered.exact_baseline());
    assert_eq!(rendered.baseline_16ths(), 144);
    assert_eq!(rendered.position_half_points(), -18);
    assert_eq!(rendered.position_half_points(), -rendered.baseline_16ths() / 8);
    let anchor_depth = rendered.anchor["depthPt"].as_f64().unwrap();
    let pad = rendered.pad_bottom_pt();
    assert!((pad - (9.0 - anchor_depth)).abs() < 1e-9, "pad {pad} depth {anchor_depth}");
    assert!((rendered.picture_height_pt() - (rendered.height_pt() + pad)).abs() < 1e-4);
    assert!((rendered.ascent_pt() + rendered.depth_pt() - rendered.height_pt()).abs() < 1e-3);
    assert!((rendered.ascent_pt() - rendered.anchor["heightPt"].as_f64().unwrap()).abs() < 1e-9);
    assert!((rendered.descent_pt() - 9.0).abs() < 1e-9);
    assert_eq!(rendered.dxa_orig(), (rendered.picture_width_pt() * 20.0).round() as i64);
    assert_eq!(rendered.dya_orig(), (rendered.picture_height_pt() * 20.0).round() as i64);
    assert!((rendered.width_emu() as f64 - rendered.width_pt() * 12700.0).abs() <= 1.0);
    assert!((rendered.height_emu() as f64 - rendered.height_pt() * 12700.0).abs() <= 1.0);
    assert!((rendered.anchor["widthEmu"].as_f64().unwrap() - rendered.picture_width_pt() * 12700.0).abs() <= 1.0);
    assert!((rendered.anchor["heightEmu"].as_f64().unwrap() - rendered.picture_height_pt() * 12700.0).abs() <= 1.0);
    let vml = rendered.vml_style();
    assert!(vml.starts_with("width:"), "{vml}");
    assert!(vml.contains("pt;height:"), "{vml}");
    assert!(vml.ends_with("pt"), "{vml}");
    assert_eq!(rendered.warnings.len(), 0);
}

#[test]
fn render_options_inline_font_size_colour_dpi() {
    let engine = JsEngine::new().unwrap();
    let display = engine.render_equation(QUADRATIC, &json!({})).unwrap();
    let inline = engine.render_equation(QUADRATIC, &json!({"style": "inline"})).unwrap();
    assert_eq!(inline.kind, "inline");
    assert_eq!(inline.ast["style"], "inline");
    assert_ne!(inline.ast_hash(), display.ast_hash());
    assert_ne!(inline.semantic_hash(), display.semantic_hash());

    let big = engine.render_equation(QUADRATIC, &json!({"fontSize": 18})).unwrap();
    assert_eq!(big.font_size_pt(), 18.0);
    assert!(((big.width_pt() / display.width_pt()) - 1.5).abs() < 1e-4);
    assert!(((big.depth_pt() / display.depth_pt()) - 1.5).abs() < 1e-4);

    let red = engine.render_equation(QUADRATIC, &json!({"color": "#ff0000"})).unwrap();
    assert_eq!(red.render["color"], "#ff0000");
    assert!(red.svg.contains("#ff0000"));
    assert_eq!(red.style["color"], "#ff0000");
    assert_ne!(red.format_hash(), display.format_hash());

    let low_dpi = engine.render_equation(QUADRATIC, &json!({"dpi": 300})).unwrap();
    assert_eq!(low_dpi.dpi(), 300);
    assert_eq!(low_dpi.width_pt(), display.width_pt());

    // Quantisation mode nearest keeps the residual within half a half-point.
    let nearest = engine.render_equation(QUADRATIC, &json!({"quantize": "nearest"})).unwrap();
    assert_eq!(nearest.anchor["quantize"], "nearest");
    let residual = nearest.anchor["residualPt"].as_f64().unwrap();
    assert!(residual.abs() <= 0.25 + 1e-9, "residual {residual}");
    assert!(!nearest.exact_baseline());
    assert!((nearest.picture_height_pt() - nearest.height_pt()).abs() < 1e-3);
    assert!((nearest.anchor["heightPt"].as_f64().unwrap() + nearest.anchor["depthPt"].as_f64().unwrap()
        - nearest.picture_height_pt()).abs() < 1e-9);

    // Padding grows the anchor box but not the ink metrics.
    let padded = engine
        .render_equation(QUADRATIC, &json!({"padding": {"left": 0.1, "right": 0.1, "top": 0.05, "bottom": 0.05}}))
        .unwrap();
    let anchor_width = padded.anchor["widthPt"].as_f64().unwrap();
    assert!((anchor_width - (display.width_pt() + 0.2 * 12.0)).abs() < 1e-3, "padded width {anchor_width}");
    assert!((padded.width_pt() - display.width_pt()).abs() < 1e-4);
}

#[test]
fn pictures_of_equations_with_empty_boxes_draw_no_placeholders() {
    // Word showed the editor's empty-box placeholders as black squares: a
    // picture is the finished equation, whichever route draws it.
    let engine = JsEngine::new().unwrap();
    let latex = r"x\left( \begin{matrix} & \\ & \end{matrix} \right)";
    let rendered = engine.render_equation(latex, &json!({})).unwrap();
    assert!(!rendered.svg.contains("eqe-placeholder-rect"), "render_equation");
    let ast = engine.parse_latex(latex).unwrap();
    let svg = engine.render_svg(&ast, &json!({"fontSize": 24})).unwrap();
    assert!(!svg["svg"].as_str().unwrap().contains("eqe-placeholder-rect"), "render_svg");
    let editing = engine.render_svg(&ast, &json!({"fontSize": 24, "editing": true})).unwrap();
    assert!(editing["svg"].as_str().unwrap().contains("eqe-placeholder-rect"), "the editing view still has them");
}

#[test]
fn renders_integrals_sums_labels_chemistry_matrices_and_det() {
    let engine = JsEngine::new().unwrap();

    for latex in CONSTRUCTS {
        let rendered = engine.render_equation(latex, &json!({})).unwrap();
        assert!(rendered.width_pt() > 0.0, "{latex}: width");
        assert!(rendered.height_pt() > 0.0, "{latex}: height");
        assert!(rendered.depth_em >= 0.0, "{latex}: depth");
        assert!(rendered.svg.starts_with("<svg "), "{latex}");
        assert_eq!(rendered.warnings.len(), 0, "{latex}");
    }

    let integral = engine
        .render_equation(r"\int_{-\infty}^{\infty} e^{-x^2} dx = \sqrt{\pi}", &json!({}))
        .unwrap();
    assert!(integral.svg.contains("∞"), "integral carries the infinity glyph");
    assert!(integral.svg.contains("−") || integral.svg.contains("-"));
    assert!(integral.latex.starts_with("\\int_"));
    // The relation after the integral stays outside the operator body.
    let top_level_eq = integral
        .ast["children"]
        .as_array()
        .unwrap()
        .iter()
        .any(|node| node["type"] == "char" && node["value"] == "=");
    assert!(top_level_eq, "relation is a top-level node: {}", integral.latex);

    let sum = engine
        .render_equation(r"\sum_{n=1}^{\infty} \frac{1}{n^2} = \frac{\pi^2}{6}", &json!({}))
        .unwrap();
    assert!(sum.latex.contains("\\sum_"));
    let sum_eq = sum.ast["children"]
        .as_array()
        .unwrap()
        .iter()
        .any(|node| node["type"] == "char" && node["value"] == "=");
    assert!(sum_eq, "relation is a top-level node: {}", sum.latex);

    let overset = engine.render_equation(r"\overset{ignition}{\to}", &json!({})).unwrap();
    assert!(overset.svg.contains("ignition"));
    assert!(overset.height_pt() > 12.0, "label adds height: {}", overset.height_pt());
    assert!(overset.depth_pt() < 3.5, "arrow keeps its baseline: {}", overset.depth_pt());

    let chem = engine.render_equation(r"\ce{2H2 + O2 -> 2H2O}", &json!({})).unwrap();
    assert!(chem.latex.contains("\\ce{"), "{}", chem.latex);
    assert!(chem.svg.contains("H") && chem.svg.contains("O"));
    let chem_states = engine.render_equation(r"\ce{Fe^2+ + 2OH^- -> Fe(OH)2(s)}", &json!({})).unwrap();
    assert!(chem_states.latex.contains("\\ce{"));

    let matrix = engine.render_equation(r"\begin{pmatrix} a & b \\ c & d \end{pmatrix}", &json!({})).unwrap();
    assert!(matrix.latex.contains("pmatrix"));
    assert!(matrix.height_pt() > 20.0, "two rows: {}", matrix.height_pt());
    // The matrix is centred on the maths axis: the second row reaches below
    // the baseline, and the axis lifts it so more of it stands above.
    assert!(matrix.depth_pt() > 6.0, "second row sits below the baseline: {}", matrix.depth_pt());
    assert!(matrix.height_pt() > matrix.depth_pt(), "centred on the axis: {} > {}", matrix.height_pt(), matrix.depth_pt());

    let det = engine.render_equation(r"\mathrm{det}(A)", &json!({})).unwrap();
    // Known function names serialise as their command form.
    assert_eq!(det.latex, r"\det(A)");
    assert!(det.svg.contains("det"));
    assert!(det.svg.contains("(A") || (det.svg.contains("(") && det.svg.contains("A")));
}

#[test]
fn rendering_is_deterministic_across_calls_and_instances() {
    let first = JsEngine::new().unwrap();
    let second = JsEngine::new().unwrap();
    for latex in [QUADRATIC, r"\int_{-\infty}^{\infty} e^{-x^2} dx = \sqrt{\pi}", r"\ce{H2O}"] {
        let a = first.render_equation(latex, &json!({})).unwrap();
        let b = first.render_equation(latex, &json!({})).unwrap();
        let c = second.render_equation(latex, &json!({})).unwrap();
        assert_eq!(a, b, "repeat call differs for {latex}");
        assert_eq!(a, c, "second engine differs for {latex}");
        assert_eq!(a.svg, c.svg);
        assert_eq!(a.hashes, c.hashes);
    }
    let ast = first.parse_latex(QUADRATIC).unwrap();
    let opts = fixed_object_options(false);
    let a = first.build_equation_object_from_ast(&ast, &opts).unwrap();
    let b = second.build_equation_object_from_ast(&ast, &opts).unwrap();
    assert_eq!(a, b);
    let value = json!({"b": 1, "a": [true, null, "x"]});
    assert_eq!(first.canonical_json(&value).unwrap(), "{\"a\":[true,null,\"x\"],\"b\":1}");
}

#[test]
fn builds_and_verifies_golden_equation_object() {
    let engine = JsEngine::new().unwrap();
    let ast = engine.parse_latex(QUADRATIC).unwrap();

    let bare = engine
        .build_equation_object_from_ast(&ast, &fixed_object_options(false))
        .unwrap();
    assert_eq!(bare.id(), FIXED_ID);
    assert_eq!(bare.rev(), 1);
    assert_eq!(bare.latex(), QUADRATIC_LATEX);
    assert!(bare.canonical.starts_with("{\"ast\":"));
    assert!(bare.canonical.contains("\"format\":\"formularly-equation\""));
    assert!(bare.canonical.contains("\"version\":1"));
    assert!(bare.canonical.contains("\"kind\":\"display\""));
    assert!(bare.canonical.contains(
        "\"payload\":\"8ed33608e2c4b4c0d66d8e32904e3c94e26f98235627bc0810e074244314e60f\""
    ));
    assert!(bare.canonical.contains(&format!("\"ast\":\"{QUADRATIC_AST_HASH}\"")));
    assert!(bare.object.get("render").is_none());

    let full = engine
        .build_equation_object_from_ast(&ast, &fixed_object_options(true))
        .unwrap();
    assert_eq!(full.object["render"]["width_pt"], 107.2265);
    assert_eq!(full.object["render"]["height_pt"], 28.0704);
    assert_eq!(full.object["render"]["depth_pt"], 8.712);
    assert_eq!(full.object["hashes"]["semantic"], QUADRATIC_AST_HASH);
    assert_eq!(
        full.object["hashes"]["payload"],
        "a0a6d99844f6cc3048767f3e3e7bca86180a4d726c55d5de217f291b072beac2"
    );
    assert_eq!(full.object["hashes"]["format"], QUADRATIC_FORMAT_HASH);

    let verification = engine.verify_equation_object(&full.canonical, &json!({})).unwrap();
    assert_eq!(verification["ok"], true, "{verification}");
    assert_eq!(verification["hash_valid"], true);
    assert_eq!(verification["hashes_present"], true);
    assert_eq!(verification["ast_match"], true);
    assert_eq!(verification["semantic_match"], true);
    assert_eq!(verification["format_match"], true);
    assert_eq!(verification["payload_match"], true);
    assert!(verification["errors"].as_array().unwrap().is_empty());

    // Tampering is detected.
    let tampered = full.canonical.replace("Quadratic formula", "Quadratic formula!");
    let bad = engine.verify_equation_object(&tampered, &json!({})).unwrap();
    assert_eq!(bad["ok"], false);
    assert_eq!(bad["payload_match"], false);

    let parsed = engine.parse_equation_object(&full.canonical, &json!({"render": false})).unwrap();
    assert_eq!(parsed.canonical, full.canonical);
    assert_eq!(parsed.id(), FIXED_ID);

    // LaTeX input works as well and produces the same hashes.
    let from_latex = engine
        .build_equation_object(
            QUADRATIC,
            &json!({"id": FIXED_ID, "now": FIXED_NOW, "title": "Quadratic formula",
                    "description": "Roots of ax^2 + bx + c = 0", "render": false}),
        )
        .unwrap();
    assert_eq!(from_latex.canonical, bare.canonical);

    assert_eq!(engine.canonical_json(&json!({"b": null, "a": "α"})).unwrap(), "{\"a\":\"α\",\"b\":null}");
    assert_eq!(engine.canonical_json(&json!(1.0)).unwrap(), "1");
    assert_eq!(engine.canonical_json(&json!(1e21)).unwrap(), "1e+21");
    assert_eq!(engine.canonical_json(&json!(1e-7)).unwrap(), "1e-7");
}

#[test]
fn updates_duplicates_embeds_and_office_metadata() {
    let engine = JsEngine::new().unwrap();
    let base = engine.build_equation_object(QUADRATIC, &fixed_object_options(false)).unwrap();

    let updated = engine
        .update_equation_object(&base.canonical, "x = 1", &json!({"now": "2026-01-03T00:00:00Z"}))
        .unwrap();
    assert!(updated.changed);
    assert!(updated.revision_bumped);
    assert_eq!(updated.previous_rev, 1);
    assert_eq!(updated.object["rev"], 2);
    assert_eq!(updated.object["id"], FIXED_ID);
    assert_eq!(updated.object["updated"], "2026-01-03T00:00:00Z");
    assert!(updated.object["render"]["width_pt"].as_f64().unwrap() > 0.0);
    let verified = engine.verify_equation_object(&updated.canonical, &json!({})).unwrap();
    assert_eq!(verified["ok"], true, "{verified}");

    let same = engine
        .update_equation_object(&updated.canonical, "x = 1", &json!({"now": "2026-01-04T00:00:00Z"}))
        .unwrap();
    assert!(!same.changed);
    assert!(!same.revision_bumped);
    assert_eq!(same.object["rev"], 2);
    assert_eq!(same.object["updated"], "2026-01-03T00:00:00Z");

    let duplicate = engine
        .duplicate_equation_object(&updated.canonical, &json!({"id": "eq_0123456789AC", "now": "2026-01-05T00:00:00Z"}))
        .unwrap();
    assert_eq!(duplicate.id(), "eq_0123456789AC");
    assert_eq!(duplicate.object["rev"], 1);
    assert_eq!(duplicate.object["latex"], "x=1");
    let duplicate_verify = engine.verify_equation_object(&duplicate.canonical, &json!({})).unwrap();
    assert_eq!(duplicate_verify["ok"], true, "{duplicate_verify}");

    let rendered = engine.render_equation(QUADRATIC, &json!({})).unwrap();
    let embedded = engine.embed_equation_in_svg(&rendered.svg, &base.canonical).unwrap();
    let svg = embedded["svg"].as_str().unwrap();
    assert!(svg.contains("<metadata id=\"formularly-equation\""));
    assert!(svg.contains("application/vnd.formularly.equation+json"));
    assert_eq!(embedded["extracted"]["id"], FIXED_ID);
    assert_eq!(embedded["fromText"]["id"], FIXED_ID);
    let extracted = engine.extract_equation_from_svg(svg).unwrap();
    assert_eq!(extracted["id"], FIXED_ID);
    let from_text = engine.extract_equation_from_text(svg).unwrap();
    assert_eq!(from_text["id"], FIXED_ID);
    let data_url = format!(
        "data:image/svg+xml;base64,{}",
        base64::engine::general_purpose::STANDARD.encode(svg.as_bytes())
    );
    let from_data_url = engine.extract_equation_from_text(&data_url).unwrap();
    assert_eq!(from_data_url["id"], FIXED_ID);
    assert!(engine.extract_equation_from_svg("<svg></svg>").unwrap().is_null());

    let meta = engine.equation_to_office_meta(&base.canonical, &json!({"host": "powerpoint"})).unwrap();
    assert_eq!(meta["id"], FIXED_ID);
    assert_eq!(meta["schema"], "eqe.equation/1");
    assert_eq!(meta["host"], "powerpoint");
    assert_eq!(meta["display"], true);
    assert_eq!(meta["sourceFormat"], "eqe-json/1");
    assert_eq!(meta["ommlSha256"].as_str().unwrap().len(), 64);

    let description = engine.describe_equation_object(&base.canonical).unwrap();
    assert_eq!(description["id"], FIXED_ID);
    assert_eq!(description["kind"], "display");
    assert_eq!(description["semantic_hash"], QUADRATIC_AST_HASH);
    assert_eq!(description["latex"], QUADRATIC_LATEX);
    assert!(description["nodeCount"].as_u64().unwrap() > 5);

    let parsed = engine.parse_latex_info(QUADRATIC, &json!({})).unwrap();
    assert_eq!(parsed["latex"], QUADRATIC_LATEX);
    assert_eq!(parsed["doc"]["type"], "math");
    assert_eq!(engine.plain_text(&parsed["doc"]).unwrap().contains('x'), true);
    assert!(engine.count_nodes(&parsed["doc"]).unwrap() > 5);

    let omml = engine.to_word_omml(QUADRATIC, &json!({})).unwrap();
    assert!(omml["omml"].as_str().unwrap().contains("oMath"));
    assert_eq!(omml["display"], true);
    assert!(omml["latex"].as_str().unwrap().contains("\\frac"));

    let ok = engine.try_parse_equation_object(&base.canonical, &json!({"render": false})).unwrap();
    assert_eq!(ok["ok"], true);
    assert_eq!(ok["canonical"], base.canonical);
    let bad = engine.try_parse_equation_object("{\"format\":\"bogus\"}", &json!({})).unwrap();
    assert_eq!(bad["ok"], false);
    assert_eq!(bad["error"]["code"], "unsupported-format");
}

#[test]
fn reports_structured_errors() {
    let engine = JsEngine::new().unwrap();

    let err: EngineError = engine.invoke("chemistry", &["no_such_action".into(), "[]".into()]).unwrap_err();
    assert_eq!(err.code.as_deref(), Some("unknown-chemistry-action"));
    assert_eq!(err.name, "EngineError");
    assert!(err.message.contains("unknown chemistry action: no_such_action"), "{}", err.message);
    assert_eq!(err.to_string(), format!("unknown-chemistry-action: {}", err.message));

    let err = engine.parse_equation_object("{\"format\":\"bogus\",\"version\":1}", &json!({})).unwrap_err();
    assert_eq!(err.code.as_deref(), Some("unsupported-format"));
    assert_eq!(err.name, "EquationObjectError");

    let err = engine.invoke("doesNotExist", &[]).unwrap_err();
    assert_eq!(err.code.as_deref(), Some("unknown-method"));
    assert!(err.message.contains("Unknown engine method: doesNotExist"));

    let err = engine.invoke("renderEquation", &["x".into(), "not json".into()]).unwrap_err();
    assert_eq!(err.name, "SyntaxError");
    assert!(err.code.is_none());

    let err = engine.render_equation("x", &json!("bad")).unwrap_err();
    assert_eq!(err.code.as_deref(), Some("invalid-options"));
    assert!(engine.render_equation("x", &Value::Null).is_ok());
}

#[test]
fn batch_calls_keep_order_and_report_per_item_errors() {
    let engine = JsEngine::new().unwrap();
    let requests = vec![
        RenderRequest { latex: QUADRATIC.to_string(), options: json!({}) },
        RenderRequest { latex: r"\frac{1}{2}".to_string(), options: json!({"fontSize": 18}) },
        RenderRequest { latex: "x^2 + y^2 = z^2".to_string(), options: Value::Null },
    ];
    let results = engine.render_batch(&requests);
    assert_eq!(results.len(), 3);
    for (index, result) in results.iter().enumerate() {
        let rendered = result.as_ref().unwrap_or_else(|err| panic!("item {index}: {err}"));
        let direct = engine.render_equation(&requests[index].latex, &requests[index].options).unwrap();
        assert_eq!(rendered, &direct);
    }
    assert_eq!(results[1].as_ref().unwrap().font_size_pt(), 18.0);
    assert!(engine.render_batch(&[]).is_empty());

    let calls = vec![
        InvokeRequest { method: "renderEquation".into(), args: vec![QUADRATIC.into(), "{}".into()] },
        InvokeRequest { method: "doesNotExist".into(), args: vec![] },
        InvokeRequest { method: "toLatex".into(), args: vec!["{\"type\":\"math\",\"version\":1,\"style\":\"display\",\"children\":[{\"type\":\"char\",\"value\":\"x\",\"role\":\"variable\"}]}".into()] },
    ];
    let items = engine.invoke_batch(&calls).unwrap();
    assert_eq!(items.len(), 3);
    assert_eq!(items[0].as_ref().unwrap()["latex"], QUADRATIC_LATEX);
    assert_eq!(items[1].as_ref().unwrap_err().code.as_deref(), Some("unknown-method"));
    assert_eq!(items[2].as_ref().unwrap(), "x");
}

#[test]
fn render_cache_serves_repeat_calls() {
    let engine = JsEngine::new().unwrap();
    engine.clear_cache();
    assert_eq!(engine.cache_stats().hits, 0);
    assert_eq!(engine.cache_stats().misses, 0);

    let first = engine.render_cached(QUADRATIC, &json!({})).unwrap();
    let second = engine.render_cached(QUADRATIC, &json!({})).unwrap();
    assert_eq!(first, second);
    let stats = engine.cache_stats();
    assert_eq!(stats.hits, 1);
    assert_eq!(stats.misses, 1);
    assert_eq!(stats.entries, 1);

    let other = engine.render_cached(QUADRATIC, &json!({"fontSize": 18})).unwrap();
    assert_eq!(other.font_size_pt(), 18.0);
    let stats = engine.cache_stats();
    assert_eq!(stats.hits, 1);
    assert_eq!(stats.misses, 2);
    assert_eq!(stats.entries, 2);

    engine.clear_cache();
    let stats = engine.cache_stats();
    assert_eq!(stats.hits, 0);
    assert_eq!(stats.misses, 0);
    assert_eq!(stats.entries, 0);

    let direct = engine.render_equation(QUADRATIC, &json!({})).unwrap();
    let cached = engine.render_cached(QUADRATIC, &json!({})).unwrap();
    assert_eq!(direct, cached);
}

#[test]
fn engine_pool_serves_concurrent_callers() {
    let pool = std::sync::Arc::new(JsEnginePool::new(2).unwrap());
    assert_eq!(pool.size(), 2);
    for health in pool.health_all() {
        let health = health.unwrap();
        assert!(health.ok, "worker unhealthy");
        assert_eq!(health.runtime, "quickjs");
    }
    let latexes = [
        QUADRATIC,
        r"\int_{-\infty}^{\infty} e^{-x^2} dx = \sqrt{\pi}",
        r"\ce{2H2 + O2 -> 2H2O}",
        r"\begin{pmatrix} a & b \\ c & d \end{pmatrix}",
    ];
    let expected: std::sync::Arc<Vec<_>> = std::sync::Arc::new(
        latexes
            .iter()
            .map(|latex| pool.render_equation(latex, &json!({})).unwrap())
            .collect(),
    );
    let mut handles = Vec::new();
    for worker in 0..4 {
        let pool = pool.clone();
        let latexes = latexes.to_vec();
        let expected = expected.clone();
        handles.push(std::thread::spawn(move || {
            for repeat in 0..3 {
                let index = (worker + repeat) % latexes.len();
                let rendered = pool.render_equation(&latexes[index], &json!({})).unwrap();
                assert_eq!(rendered, expected[index], "worker {worker} repeat {repeat}");
            }
        }));
    }
    for handle in handles {
        handle.join().unwrap();
    }
    for (index, latex) in latexes.iter().enumerate() {
        assert_eq!(pool.render_equation(latex, &json!({})).unwrap(), expected[index]);
    }
    assert_eq!(pool.cache_stats().len(), 2);
}

#[test]
fn node_engine_matches_quickjs_engine() {
    if locate_node().is_none() {
        eprintln!("skipping Node.js parity: node is not installed");
        return;
    }
    let js = JsEngine::new().unwrap();
    let node = NodeEngine::new().unwrap();
    let node_health = node.health().unwrap();
    assert!(node_health.ok);
    assert!(node_health.version_match);
    assert_eq!(node_health.runtime, "node");
    assert_eq!(node_health.engine_version, PRODUCT_VERSION);
    assert_eq!(node_health.bundle_sha256, js.health().unwrap().bundle_sha256);

    for latex in CONSTRUCTS {
        let a = js.render_equation(latex, &json!({})).unwrap();
        let b = node.render_equation(latex, &json!({})).unwrap();
        assert_eq!(a, b, "render mismatch for {latex}");
        let c = node.render_equation(latex, &json!({"fontSize": 16, "style": "inline"})).unwrap();
        let d = js.render_equation(latex, &json!({"fontSize": 16, "style": "inline"})).unwrap();
        assert_eq!(c, d, "styled render mismatch for {latex}");
    }

    let ast_js = js.parse_latex(QUADRATIC).unwrap();
    let ast_node = node.parse_latex(QUADRATIC).unwrap();
    assert_eq!(ast_js, ast_node);
    assert_eq!(js.to_latex(&ast_js).unwrap(), node.to_latex(&ast_node).unwrap());
    assert_eq!(
        js.render_svg(&ast_js, &json!({"fontSize": 24})).unwrap()["svg"],
        node.render_svg(&ast_node, &json!({"fontSize": 24})).unwrap()["svg"]
    );

    let opts = fixed_object_options(false);
    let object_js = js.build_equation_object_from_ast(&ast_js, &opts).unwrap();
    let object_node = node.build_equation_object_from_ast(&ast_node, &opts).unwrap();
    assert_eq!(object_js, object_node);
    assert!(object_js.canonical.contains("8ed33608e2c4b4c0d66d8e32904e3c94e26f98235627bc0810e074244314e60f"));
    let verify_node = node.verify_equation_object(&object_js.canonical, &json!({"render": false})).unwrap();
    let verify_js = js.verify_equation_object(&object_js.canonical, &json!({"render": false})).unwrap();
    assert_eq!(verify_node, verify_js);

    assert_eq!(
        js.ast_to_omml(&ast_js, true).unwrap(),
        node.ast_to_omml(&ast_node, true).unwrap()
    );
    assert_eq!(
        js.chemistry("empiricalFormula", &json!(["C6H12O6"])).unwrap(),
        node.chemistry("empiricalFormula", &json!(["C6H12O6"])).unwrap()
    );
    assert_eq!(js.evaluate("1/3 + 1/6").unwrap(), node.evaluate("1/3 + 1/6").unwrap());

    let err_js = js.invoke("chemistry", &["nope".into(), "[]".into()]).unwrap_err();
    let err_node = node.invoke("chemistry", &["nope".into(), "[]".into()]).unwrap_err();
    assert_eq!(err_js, err_node);
    let parse_js = js.parse_equation_object("{\"format\":\"bogus\"}", &json!({})).unwrap_err();
    let parse_node = node.parse_equation_object("{\"format\":\"bogus\"}", &json!({})).unwrap_err();
    assert_eq!(parse_js, parse_node);

    let batch_requests = vec![
        RenderRequest { latex: QUADRATIC.to_string(), options: json!({}) },
        RenderRequest { latex: r"\ce{H2O}".to_string(), options: Value::Null },
    ];
    let js_batch = js.render_batch(&batch_requests);
    let node_batch = node.render_batch(&batch_requests);
    assert_eq!(js_batch.len(), node_batch.len());
    for (a, b) in js_batch.iter().zip(node_batch.iter()) {
        assert_eq!(a.as_ref().unwrap(), b.as_ref().unwrap());
    }
}
