//! Self-contained SVG rendering of a LaTeX expression.
//!
//! The layout engine is a compact box model: every node produces a width,
//! ascent, descent and an SVG fragment positioned relative to its baseline
//! origin. Fractions stack numerator and denominator around a rule,
//! superscripts shrink and raise, roots get a radical sign and overline.

use crate::engine::ToolError;
use crate::native::cas::{self, Expr};
use crate::native::data;
use crate::native::rat::Rat;
use crate::tools::{arg_f64, arg_str, require_text};
use serde_json::{json, Map, Value};

#[derive(Clone)]
struct Box {
    width: f64,
    ascent: f64,
    descent: f64,
    body: String,
}

impl Box {
    fn empty() -> Box {
        Box { width: 0.0, ascent: 0.0, descent: 0.0, body: String::new() }
    }
}

fn escape(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;")
}

fn greek_unicode(name: &str) -> Option<&'static str> {
    Some(match name {
        "alpha" => "α", "beta" => "β", "gamma" => "γ", "delta" => "δ", "epsilon" => "ε", "zeta" => "ζ",
        "eta" => "η", "theta" => "θ", "iota" => "ι", "kappa" => "κ", "lambda" => "λ", "mu" => "μ",
        "nu" => "ν", "xi" => "ξ", "omicron" => "ο", "pi" => "π", "rho" => "ρ", "sigma" => "σ", "tau" => "τ",
        "upsilon" => "υ", "phi" => "φ", "chi" => "χ", "psi" => "ψ", "omega" => "ω", "Gamma" => "Γ",
        "Delta" => "Δ", "Theta" => "Θ", "Lambda" => "Λ", "Xi" => "Ξ", "Pi" => "Π", "Sigma" => "Σ",
        "Upsilon" => "Υ", "Phi" => "Φ", "Psi" => "Ψ", "Omega" => "Ω", "infty" => "∞",
        _ => return None,
    })
}

fn layout(e: &Expr, size: f64, color: &str) -> Box {
    let styled = |body: String, width: f64, ascent: f64, descent: f64| Box { width, ascent, descent, body: format!("<g fill=\"{color}\">{body}</g>") };
    match e {
        Expr::Rat(r) => {
            if r.d == 1 {
                layout(&Expr::sym(&r.n.to_string()), size, color)
            } else {
                let num = layout(&Expr::int(r.n), size * 0.92, color);
                let den = layout(&Expr::int(r.d), size * 0.92, color);
                let width = num.width.max(den.width) + size * 0.4;
                let axis = size * 0.32;
                let body = format!(
                    "<g transform=\"translate({:.2},{:.2})\">{}</g><line x1=\"{:.2}\" y1=\"{:.2}\" x2=\"{:.2}\" y2=\"{:.2}\" stroke=\"{color}\" stroke-width=\"{:.2}\"/><g transform=\"translate({:.2},{:.2})\">{}</g>",
                    (width - num.width) / 2.0,
                    -axis - num.descent - 1.0,
                    num.body,
                    1.0,
                    -axis,
                    width - 1.0,
                    -axis,
                    (size * 0.05).max(0.5),
                    (width - den.width) / 2.0,
                    -axis + den.ascent + 1.5,
                    den.body
                );
                styled(body, width, axis + num.ascent + num.descent + 2.0, axis + den.ascent + den.descent + 2.0)
            }
        }
        Expr::Sym(s) => {
            let display = greek_unicode(s).map(|u| u.to_string()).unwrap_or_else(|| match s.as_str() {
                "pi" => "π".into(),
                other => other.to_string(),
            });
            let digits = display.chars().all(|c| c.is_ascii_digit());
            let width = (display.chars().count() as f64 * size * 0.52).max(size * 0.25);
            let style = if digits { "normal" } else { "italic" };
            Box {
                width,
                ascent: size * 0.72,
                descent: size * 0.2,
                body: format!(
                    "<g fill=\"{color}\"><text x=\"0\" y=\"0\" font-size=\"{size:.2}\" font-style=\"{style}\" font-family=\"Latin Modern Math, STIX Two Math, Cambria Math, serif\">{}</text></g>",
                    escape(&display)
                ),
            }
        }
        Expr::Add(items) => {
            let mut parts: Vec<Box> = Vec::new();
            for (i, item) in items.iter().enumerate() {
                if i > 0 {
                    let negative = matches!(item, Expr::Rat(r) if r.n < 0)
                        || matches!(item, Expr::Mul(fs) if matches!(fs.first(), Some(Expr::Rat(r)) if r.n < 0));
                    parts.push(layout(&Expr::sym(if negative { "−" } else { "+" }), size, color));
                    if negative {
                        let abs = if let Expr::Rat(r) = item {
                            Expr::Rat(Rat { n: -r.n, d: r.d })
                        } else if let Expr::Mul(fs) = item {
                            let mut fs = fs.clone();
                            if let Expr::Rat(r) = fs[0] {
                                fs[0] = Expr::Rat(Rat { n: -r.n, d: r.d });
                            }
                            Expr::Mul(fs)
                        } else {
                            item.clone()
                        };
                        parts.push(layout(&abs, size, color));
                        continue;
                    }
                }
                parts.push(layout(item, size, color));
            }
            combine_horizontal(&parts, size * 0.14, color)
        }
        Expr::Mul(items) => {
            let mut parts: Vec<Box> = Vec::new();
            for (i, item) in items.iter().enumerate() {
                if i > 0 {
                    parts.push(layout(&Expr::sym("·"), size, color));
                }
                parts.push(layout(item, size, color));
            }
            combine_horizontal(&parts, size * 0.12, color)
        }
        Expr::Pow(base, exp) => {
            let b = layout(base, size, color);
            let e_expr = match &**exp {
                Expr::Sym(s) if s == "−" => Expr::int(-1),
                other => other.clone(),
            };
            let e = layout(&e_expr, size * 0.7, color);
            let shift = b.ascent * 0.55;
            let width = b.width + e.width + size * 0.04;
            let body = format!(
                "<g>{}</g><g transform=\"translate({:.2},{:.2})\">{}</g>",
                b.body,
                b.width + size * 0.04,
                -shift,
                e.body
            );
            styled(body, width, (b.ascent + shift).max(e.ascent + shift), b.descent.max(0.0))
        }
        Expr::Func(name, args) => match name.as_str() {
            "sqrt" => {
                let inner = args.first().map(|a| layout(a, size, color)).unwrap_or_else(Box::empty);
                let sign_w = size * 0.62;
                let width = sign_w + inner.width + size * 0.12;
                let body = format!(
                    "<path d=\"M0.5 {:.2} L{:.2} {:.2} L{:.2} {:.2} L{:.2} {:.2} L{:.2} {:.2}\" fill=\"none\" stroke=\"{color}\" stroke-width=\"{:.2}\"/><g transform=\"translate({:.2},0)\">{}</g><line x1=\"{:.2}\" y1=\"{:.2}\" x2=\"{:.2}\" y2=\"{:.2}\" stroke=\"{color}\" stroke-width=\"{:.2}\"/>",
                    -inner.ascent * 0.45,
                    sign_w * 0.35,
                    -inner.ascent * 0.1,
                    sign_w * 0.7,
                    -inner.ascent - 1.0,
                    sign_w * 0.98,
                    -inner.ascent * 0.45,
                    width,
                    -inner.ascent - 1.0,
                    (size * 0.06).max(0.5),
                    sign_w,
                    inner.body,
                    sign_w,
                    -inner.ascent - 1.0,
                    width,
                    -inner.ascent - 1.0,
                    (size * 0.06).max(0.5)
                );
                styled(body, width, inner.ascent + 1.5, inner.descent)
            }
            "exp" => {
                let inner = args.first().map(|a| layout(a, size * 0.8, color)).unwrap_or_else(Box::empty);
                let e = layout(&Expr::sym("e"), size, color);
                let body = format!("<g>{}</g><g transform=\"translate({:.2},{:.2})\">{}</g>", e.body, e.width, -e.ascent * 0.6, inner.body);
                styled(body, e.width + inner.width, e.ascent + e.ascent * 0.6 + inner.ascent, e.descent)
            }
            other => {
                let name_text = match other {
                    "asin" => "arcsin", "acos" => "arccos", "atan" => "arctan",
                    "sin" | "cos" | "tan" | "cot" | "sec" | "csc" | "ln" | "log" | "log10" | "log2" | "sinh" | "cosh" | "tanh" | "min" | "max" => other,
                    _ => other,
                };
                let label = Box {
                    width: name_text.chars().count() as f64 * size * 0.5,
                    ascent: size * 0.75,
                    descent: size * 0.1,
                    body: format!("<text x=\"0\" y=\"0\" font-size=\"{size:.2}\" font-style=\"italic\" font-family=\"Latin Modern Math, STIX Two Math, Cambria Math, serif\">{}</text>", escape(name_text)),
                };
                let open = layout(&Expr::sym("("), size, color);
                let close = layout(&Expr::sym(")"), size, color);
                let mut parts = vec![label, open];
                for (i, a) in args.iter().enumerate() {
                    if i > 0 {
                        parts.push(layout(&Expr::sym(","), size, color));
                    }
                    parts.push(layout(a, size, color));
                }
                parts.push(close);
                combine_horizontal(&parts, 0.0, color)
            }
        },
    }
}

fn combine_horizontal(parts: &[Box], gap: f64, color: &str) -> Box {
    let mut x = 0.0;
    let mut body = String::new();
    let mut ascent: f64 = 0.0;
    let mut descent: f64 = 0.0;
    for (i, part) in parts.iter().enumerate() {
        if i > 0 && gap > 0.0 {
            x += gap;
        }
        body.push_str(&format!("<g transform=\"translate({x:.2},0)\">{}</g>", part.body));
        x += part.width;
        ascent = ascent.max(part.ascent);
        descent = descent.max(part.descent);
    }
    Box { width: x, ascent, descent, body: format!("<g fill=\"{color}\">{body}</g>") }
}

pub fn render_equation(args: &Value) -> Result<Value, ToolError> {
    let raw = require_text(args, &["latex", "equation", "expression", "input"], "latex")?;
    let color = arg_str(args, &["color"]).unwrap_or_else(|| "currentColor".into());
    let font_size = arg_f64(args, &["font_size", "size"]).unwrap_or(12.0).clamp(4.0, 96.0);
    let (lhs, rhs, is_eq) = if raw.contains('=') && !raw.contains("==") {
        let (l, r) = cas::parse_equation(&raw)?;
        (l, r, true)
    } else {
        (cas::parse_expr(&raw)?, Expr::int(0), false)
    };
    let mut boxes = vec![layout(&lhs, font_size, &color)];
    if is_eq {
        boxes.push(layout(&Expr::sym("="), font_size, &color));
        boxes.push(layout(&rhs, font_size, &color));
    }
    let combined = combine_horizontal(&boxes, font_size * 0.28, &color);
    let pad = font_size * 0.25;
    let width_pt = combined.width + pad * 2.0;
    let ascent = combined.ascent.max(font_size * 0.8);
    let descent = combined.descent.max(font_size * 0.25);
    let height_pt = ascent + descent + pad * 2.0;
    let baseline = ascent + pad;
    let description = generate_description(&lhs, is_eq, &rhs);
    let title = if is_eq {
        format!("{} = {}", cas::to_plain(&lhs), cas::to_plain(&rhs))
    } else {
        cas::to_plain(&lhs)
    };
    let metadata = json!({
        "generator": "formularly-native",
        "width_pt": (width_pt * 1000.0).round() / 1000.0,
        "height_pt": (height_pt * 1000.0).round() / 1000.0,
        "baseline_pt": (baseline * 1000.0).round() / 1000.0,
        "depth_pt": (descent * 1000.0).round() / 1000.0,
        "font_size_pt": font_size,
        "y_axis": "down",
        "fonts": "Latin Modern Math, STIX Two Math, Cambria Math, serif",
    });
    let svg = format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"{:.4}pt\" height=\"{:.4}pt\" viewBox=\"0 0 {:.4} {:.4}\" role=\"img\" aria-labelledby=\"eqtitle eqdesc\" preserveAspectRatio=\"xMinYMin meet\">\n  <title id=\"eqtitle\">{}</title>\n  <desc id=\"eqdesc\">{}</desc>\n  <metadata>{}</metadata>\n  <g transform=\"translate({:.4},{:.4})\" fill=\"{}\">{}</g>\n</svg>\n",
        width_pt,
        height_pt,
        width_pt,
        height_pt,
        escape(&format!("{title}.")),
        escape(&description),
        escape(&metadata.to_string()),
        pad,
        baseline,
        color,
        combined.body
    );
    let mut map = Map::new();
    map.insert("svg".into(), json!(svg));
    map.insert("latex".into(), json!(raw));
    map.insert("metadata".into(), metadata);
    map.insert("width_pt".into(), json!((width_pt * 1000.0).round() / 1000.0));
    map.insert("height_pt".into(), json!((height_pt * 1000.0).round() / 1000.0));
    map.insert("summary".into(), json!(format!("Rendered {title} ({:.1}×{:.1} pt)", width_pt, height_pt)));
    map.insert("ok".into(), json!(true));
    map.insert("tool".into(), json!("render_equation"));
    Ok(Value::Object(map))
}

fn generate_description(lhs: &Expr, is_eq: bool, rhs: &Expr) -> String {
    // Reuse the natural-language wording without going through JSON.
    let l = describe(lhs);
    if is_eq {
        format!("{l} equals {}.", describe(rhs))
    } else {
        format!("{l}.")
    }
}

fn describe(e: &Expr) -> String {
    match e {
        Expr::Rat(r) => {
            if r.d == 1 {
                r.n.to_string()
            } else {
                format!("{} over {}", r.n, r.d)
            }
        }
        Expr::Sym(s) => greek_unicode(s).map(|g| match g {
            "α" => "alpha".into(), "β" => "beta".into(), "π" => "pi".into(), "θ" => "theta".into(),
            other => other.to_string(),
        }).unwrap_or_else(|| s.clone()),
        Expr::Add(items) => items.iter().map(describe).collect::<Vec<_>>().join(" plus "),
        Expr::Mul(items) => items.iter().map(describe).collect::<Vec<_>>().join(" times "),
        Expr::Pow(b, x) => match x.as_rat() {
            Some(r) if r == Rat::int(2) => format!("{} squared", describe(b)),
            Some(r) if r == Rat::int(3) => format!("{} cubed", describe(b)),
            _ => format!("{} to the power {}", describe(b), describe(x)),
        },
        Expr::Func(name, args) => match name.as_str() {
            "sqrt" => format!("square root of {}", args.iter().map(describe).collect::<Vec<_>>().join(", ")),
            "sin" => format!("sine of {}", args.iter().map(describe).collect::<Vec<_>>().join(", ")),
            "cos" => format!("cosine of {}", args.iter().map(describe).collect::<Vec<_>>().join(", ")),
            "tan" => format!("tangent of {}", args.iter().map(describe).collect::<Vec<_>>().join(", ")),
            other => format!("{other} of {}", args.iter().map(describe).collect::<Vec<_>>().join(", ")),
        },
    }
}

#[allow(dead_code)]
pub fn symbol_count() -> usize {
    data::symbols().len()
}
