//! Write a small OpenDocument text file whose equations are Formularly
//! objects: EMF pictures with the canonical payload in their comment record
//! and in `meta.xml`.
//!
//! Run with `cargo run --example export_odt -- <output.odt>`.

use formularly_ooxml::docx::{EquationPicture, OwnEquation};
use formularly_ooxml::fixture;
use formularly_ooxml::object::{self, canonical_json, media_part_name, seal_payload};
use formularly_ooxml::odt::{Odt, OdtParagraph};
use serde_json::json;

fn equation(id: &str, kind: &str, latex: &str, depth_pt: f64) -> OwnEquation {
    let mut payload = json!({
        "format": "formularly-equation",
        "version": 1,
        "id": id,
        "rev": 1,
        "kind": kind,
        "source": "editor",
        "created": "2026-01-01T00:00:00Z",
        "updated": "2026-01-01T00:00:00Z",
        "ast": {"version": 1, "type": "math", "style": kind,
                "children": [{"type": "char", "value": "x", "role": "variable"}]},
        "latex": latex,
        "render": object::derive_render(96.3, 34.6, depth_pt, 12.0, 600, "#000000"),
    });
    payload["render"]["media"] = json!({"emf": media_part_name(id, "emf")});
    seal_payload(&mut payload).expect("seal payload");
    let canonical = canonical_json(&payload).expect("canonical JSON");
    let emf = fixture::minimal_emf(&canonical, 96.3, 34.6, depth_pt);
    OwnEquation::new(payload, EquationPicture::emf(emf)).expect("valid equation")
}

fn main() {
    let out = std::env::args().nth(1).unwrap_or_else(|| "sample.odt".to_string());
    let mut doc = Odt::new();
    doc.set_title("Formularly sample");
    doc.set_description("Equations written with Formularly's own objects");
    doc.add_heading(1, "Formularly sample");
    doc.add_paragraph(
        OdtParagraph::new()
            .text("The quadratic formula is ")
            .inline_equation(equation("eq_0123456789AB", "inline", "x=\\frac{-b\\pm\\sqrt{b^2-4ac}}{2a}", 8.0))
            .text(" for any a."),
    );
    doc.add_display_equation(equation(
        "eq_1123456789AB",
        "display",
        "\\int_{-\\infty}^{\\infty} e^{-x^2}\\,dx = \\sqrt{\\pi}",
        12.0,
    ));
    doc.add_numbered_equation(equation(
        "eq_2123456789AB",
        "display",
        "\\sum_{n=1}^{\\infty} \\frac{1}{n^2} = \\frac{\\pi^2}{6}",
        10.0,
    ));
    doc.write_to(&out).expect("write OpenDocument package");
    println!("{out}");
}
