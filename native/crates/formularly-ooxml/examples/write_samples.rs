//! Write sample `.docx` documents with Formularly's own equations.
//!
//! Usage: `cargo run --example write_samples -- <output-directory>`
//!
//! The files are deterministic and are used to cross-check the writer with
//! independent OOXML readers and validators.

use std::path::PathBuf;

use formularly_ooxml::docx::{Docx, EquationPicture, OwnEquation, Paragraph};
use formularly_ooxml::fixture;
use formularly_ooxml::object::{self, canonical_json, media_part_name, seal_payload};
use serde_json::{json, Value};

fn make_payload(id: &str, kind: &str, depth_pt: f64, latex: &str, children: Value, numbering: bool) -> Value {
    let mut value = json!({
        "format": "formularly-equation",
        "version": 1,
        "id": id,
        "rev": 1,
        "kind": kind,
        "source": "editor",
        "created": "2026-01-01T00:00:00Z",
        "updated": "2026-01-01T00:00:00Z",
        "ast": {"version": 1, "type": "math", "style": kind, "children": children},
        "latex": latex,
        "render": object::derive_render(96.3, 34.6, depth_pt, 12.0, 600, "#000000"),
    });
    value["render"]["media"] = json!({"emf": media_part_name(id, "emf")});
    if numbering {
        value["numbering"] = json!({"enabled": true, "seq_name": "Equation", "template": "({n})"});
    }
    seal_payload(&mut value).unwrap();
    value
}

fn make_equation(value: Value) -> OwnEquation {
    let canonical = canonical_json(&value).unwrap();
    let emf = fixture::minimal_emf(&canonical, 96.3, 34.6, 12.0);
    OwnEquation::new(value, EquationPicture::emf(emf)).unwrap()
}

fn simple_children(ch: &str) -> Value {
    json!([{"type": "char", "value": ch, "role": "variable"},
           {"type": "char", "value": "=", "role": "relation"},
           {"type": "char", "value": "1", "role": "number"}])
}

fn main() {
    let out_dir: PathBuf = std::env::args()
        .nth(1)
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."));
    std::fs::create_dir_all(&out_dir).expect("output directory");

    // 1. Minimal package with inline + display + numbered equations.
    let inline = make_equation(make_payload(
        "eq_000000000001", "inline", 12.0, "x = 1", simple_children("x"), false,
    ));
    let display = make_equation(make_payload(
        "eq_000000000002", "display", 8.0, "\\int_{-\\infty}^{\\infty} e^{-x^2} dx = \\sqrt{\\pi}",
        simple_children("y"), false,
    ));
    let numbered = make_equation(make_payload(
        "eq_000000000003", "display", 8.0, "a^2 + b^2 = c^2", simple_children("z"), true,
    ));
    let mut doc = Docx::new();
    doc.add_paragraph(
        Paragraph::new()
            .text("The roots are ")
            .inline_equation(inline)
            .text(" for any a."),
    );
    doc.add_display_equation(display);
    doc.add_numbered_equation(numbered);
    doc.add_reference_paragraph("See ", "eq_000000000003");
    std::fs::write(out_dir.join("minimal.docx"), doc.to_bytes().unwrap()).unwrap();

    // 2. Bundled blank template with a chemistry equation.
    let chem = make_equation(make_payload(
        "eq_000000000004",
        "display",
        8.0,
        "\\ce{2H2 + O2 -> 2H2O}",
        json!([{"type": "template", "template": "chem-equation", "slots": [[
            {"type": "text", "text": "2H₂ + O₂ → 2H₂O", "role": "chem"}
        ]]}]),
        true,
    ));
    let mut template_doc = Docx::blank();
    template_doc.add_text("Chemische Reaktion");
    template_doc.add_display_equation(chem);
    std::fs::write(out_dir.join("template.docx"), template_doc.to_bytes().unwrap()).unwrap();

    // 3. Append to the first document.
    let extra = make_equation(make_payload(
        "eq_000000000005", "inline", 4.0, "E = mc^2", simple_children("E"), false,
    ));
    let first = std::fs::read(out_dir.join("minimal.docx")).unwrap();
    let mut reopened = Docx::open(&first).unwrap();
    reopened.add_paragraph(Paragraph::new().text("Energy: ").inline_equation(extra));
    std::fs::write(out_dir.join("appended.docx"), reopened.to_bytes().unwrap()).unwrap();

    // 4. Replace the first equation in place (revision 2, new size/baseline).
    let mut revised = make_payload(
        "eq_000000000001", "inline", 16.0, "x = 2", simple_children("x"), false,
    );
    revised["rev"] = json!(2);
    revised["updated"] = json!("2026-01-02T00:00:00Z");
    seal_payload(&mut revised).unwrap();
    let revised_canonical = canonical_json(&revised).unwrap();
    let revised_eq = OwnEquation::new(
        revised,
        EquationPicture::emf(fixture::minimal_emf(&revised_canonical, 120.0, 40.0, 16.0)),
    )
    .unwrap();
    let updated = formularly_ooxml::docx::replace_equation_in_place(&first, &revised_eq).unwrap();
    std::fs::write(out_dir.join("updated.docx"), updated).unwrap();
    println!(
        "wrote minimal.docx, template.docx, appended.docx, updated.docx to {}",
        out_dir.display()
    );
}
