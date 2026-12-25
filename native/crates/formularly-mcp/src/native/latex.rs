//! LaTeX, MathML and OpenMath conversion plus the natural-language tools.

use crate::engine::ToolError;
use crate::native::cas::{self, Expr};
use crate::native::data;
use crate::native::rat::Rat;
use crate::tools::{arg_bool, arg_str, require_text};
use serde_json::{json, Value};

fn greek_name(cmd: &str) -> Option<&'static str> {
    // Commands in the bundled LaTeX symbol table that denote Greek letters are
    // recognised as greek symbols.
    const GREEK: &[&str] = &[
        "alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta", "iota", "kappa", "lambda", "mu",
        "nu", "xi", "omicron", "pi", "rho", "sigma", "tau", "upsilon", "phi", "chi", "psi", "omega", "Gamma",
        "Delta", "Theta", "Lambda", "Xi", "Pi", "Sigma", "Upsilon", "Phi", "Psi", "Omega", "varepsilon",
        "vartheta", "varphi", "varrho", "varsigma", "varpi",
    ];
    GREEK.iter().find(|g| **g == cmd).copied()
}

fn greek_unicode(name: &str) -> Option<&'static str> {
    Some(match name {
        "alpha" => "α", "beta" => "β", "gamma" => "γ", "delta" => "δ", "epsilon" => "ε", "zeta" => "ζ",
        "eta" => "η", "theta" => "θ", "iota" => "ι", "kappa" => "κ", "lambda" => "λ", "mu" => "μ",
        "nu" => "ν", "xi" => "ξ", "omicron" => "ο", "pi" => "π", "rho" => "ρ", "sigma" => "σ", "tau" => "τ",
        "upsilon" => "υ", "phi" => "φ", "chi" => "χ", "psi" => "ψ", "omega" => "ω", "Gamma" => "Γ",
        "Delta" => "Δ", "Theta" => "Θ", "Lambda" => "Λ", "Xi" => "Ξ", "Pi" => "Π", "Sigma" => "Σ",
        "Upsilon" => "Υ", "Phi" => "Φ", "Psi" => "Ψ", "Omega" => "Ω",
        _ => return None,
    })
}

/// Convert an expression to the JSON AST shape used by the editor.
pub fn expr_to_ast(e: &Expr) -> Value {
    match e {
        Expr::Rat(r) => {
            if r.d == 1 {
                json!({"type": "num", "value": r.n.to_string()})
            } else {
                json!({
                    "type": "frac",
                    "num": {"type": "num", "value": r.n.to_string()},
                    "den": {"type": "num", "value": r.d.to_string()}
                })
            }
        }
        Expr::Sym(s) => {
            if let Some(g) = greek_name(s) {
                json!({"type": "sym", "name": g, "kind": "greek"})
            } else if matches!(s.as_str(), "pi" | "infty" | "inf" | "e") {
                let name = if s == "inf" { "infty" } else { s.as_str() };
                json!({"type": "sym", "name": name, "kind": "const"})
            } else {
                json!({"type": "sym", "name": s})
            }
        }
        Expr::Add(items) => json!({"type": "add", "args": items.iter().map(expr_to_ast).collect::<Vec<_>>()}),
        Expr::Mul(items) => json!({"type": "mul", "args": items.iter().map(expr_to_ast).collect::<Vec<_>>()}),
        Expr::Pow(b, x) => json!({"type": "power", "base": expr_to_ast(b), "exp": expr_to_ast(x)}),
        Expr::Func(name, args) => match name.as_str() {
            "sqrt" if args.len() == 1 => json!({"type": "sqrt", "arg": expr_to_ast(&args[0])}),
            "abs" if args.len() == 1 => json!({"type": "abs", "arg": expr_to_ast(&args[0])}),
            _ => json!({
                "type": "func",
                "name": name,
                "args": args.iter().map(expr_to_ast).collect::<Vec<_>>()
            }),
        },
    }
}

pub fn equation_to_ast(lhs: &Expr, rhs: &Expr) -> Value {
    json!({"type": "rel", "ops": ["="], "args": [expr_to_ast(lhs), expr_to_ast(rhs)]})
}

/// Convert the JSON AST back into an expression.
pub fn ast_to_expr(ast: &Value) -> Result<Expr, ToolError> {
    let kind = ast.get("type").and_then(Value::as_str).unwrap_or("");
    match kind {
        "num" | "number" => {
            let text = ast.get("value").map(|v| match v {
                Value::String(s) => s.clone(),
                other => other.to_string(),
            }).unwrap_or_default();
            let r = Rat::parse_decimal(&text).ok_or_else(|| ToolError::parse(format!("Invalid number {text}")))?;
            Ok(Expr::Rat(r))
        }
        "sym" | "symbol" => {
            let name = ast.get("name").and_then(Value::as_str).unwrap_or("x");
            let name = strip_command(name);
            Ok(Expr::Sym(name.to_string()))
        }
        "frac" | "fraction" | "divide" => {
            let num = ast_to_expr(ast.get("num").or_else(|| ast.get("numerator")).ok_or_else(|| ToolError::parse("frac needs num"))?)?;
            let den = ast_to_expr(ast.get("den").or_else(|| ast.get("denominator")).ok_or_else(|| ToolError::parse("frac needs den"))?)?;
            Ok(Expr::Mul(vec![num, Expr::Pow(Box::new(den), Box::new(Expr::int(-1)))]))
        }
        "add" | "plus" | "sum" => {
            let args = ast.get("args").and_then(Value::as_array).cloned().unwrap_or_default();
            let mut items = Vec::new();
            for a in &args {
                items.push(ast_to_expr(a)?);
            }
            Ok(Expr::Add(items))
        }
        "mul" | "times" | "product" => {
            let args = ast.get("args").and_then(Value::as_array).cloned().unwrap_or_default();
            let mut items = Vec::new();
            for a in &args {
                items.push(ast_to_expr(a)?);
            }
            Ok(Expr::Mul(items))
        }
        "power" | "pow" | "superscript" => {
            let base = ast_to_expr(ast.get("base").ok_or_else(|| ToolError::parse("power needs base"))?)?;
            let exp = ast_to_expr(ast.get("exp").or_else(|| ast.get("exponent")).ok_or_else(|| ToolError::parse("power needs exp"))?)?;
            Ok(Expr::Pow(Box::new(base), Box::new(exp)))
        }
        "sqrt" | "root" => {
            let arg = ast.get("arg").or_else(|| ast.get("body")).or_else(|| ast.get("radicand")).ok_or_else(|| ToolError::parse("sqrt needs arg"))?;
            Ok(Expr::Func("sqrt".into(), vec![ast_to_expr(arg)?]))
        }
        "abs" => {
            let arg = ast.get("arg").or_else(|| ast.get("body")).ok_or_else(|| ToolError::parse("abs needs arg"))?;
            Ok(Expr::Func("abs".into(), vec![ast_to_expr(arg)?]))
        }
        "func" | "apply" | "op" => {
            let name = ast.get("name").or_else(|| ast.get("op")).and_then(Value::as_str).unwrap_or("");
            let name = strip_command(name);
            if name == "plus" {
                let args = ast.get("args").and_then(Value::as_array).cloned().unwrap_or_default();
                let mut items = Vec::new();
                for a in &args {
                    items.push(ast_to_expr(a)?);
                }
                return Ok(Expr::Add(items));
            }
            let args = ast.get("args").and_then(Value::as_array).cloned().unwrap_or_default();
            let mut items = Vec::new();
            for a in &args {
                items.push(ast_to_expr(a)?);
            }
            if items.is_empty() {
                if let Some(a) = ast.get("arg") {
                    items.push(ast_to_expr(a)?);
                }
            }
            Ok(Expr::Func(name.to_string(), items))
        }
        "rel" | "relation" | "eq" | "equation" => {
            let args = ast.get("args").and_then(Value::as_array).cloned().unwrap_or_default();
            if args.len() >= 2 {
                let l = ast_to_expr(&args[0])?;
                let r = ast_to_expr(&args[1])?;
                // represent as lhs - rhs = 0 expression
                return Ok(Expr::Add(vec![l, Expr::Mul(vec![Expr::int(-1), r])]));
            }
            Err(ToolError::parse("relation needs two arguments"))
        }
        "delim" | "paren" => {
            let body = ast.get("body").or_else(|| ast.get("arg")).ok_or_else(|| ToolError::parse("delim needs body"))?;
            ast_to_expr(body)
        }
        _ => Err(ToolError::parse(format!("Unsupported AST node type '{kind}'"))),
    }
}

fn strip_command(name: &str) -> &str {
    name.trim_start_matches('\\')
}

/// Canonical LaTeX for an expression (single-character exponents unbraced).
pub fn canonical_latex(e: &Expr) -> String {
    match e {
        Expr::Rat(r) => {
            if r.d == 1 {
                r.n.to_string()
            } else {
                format!("\\frac{{{}}}{{{}}}", r.n, r.d)
            }
        }
        Expr::Sym(s) => {
            if let Some(g) = greek_name(s) {
                format!("\\{g}")
            } else if s == "pi" {
                "\\pi".into()
            } else if s == "inf" || s == "infty" {
                "\\infty".into()
            } else if s == "e" {
                "e".into()
            } else {
                s.clone()
            }
        }
        Expr::Add(items) => {
            let mut out = String::new();
            for (i, term) in items.iter().enumerate() {
                let (neg, body) = split_sign(term);
                if i == 0 {
                    if neg {
                        out.push('-');
                    }
                } else if neg {
                    out.push_str(" - ");
                } else {
                    out.push_str(" + ");
                }
                out.push_str(&body);
            }
            out
        }
        Expr::Mul(items) => format_mul(items),
        Expr::Pow(b, x) => {
            let base = match &**b {
                Expr::Add(_) | Expr::Mul(_) | Expr::Rat(_) | Expr::Pow(_, _) => format!("\\left({}\\right)", canonical_latex(b)),
                _ => canonical_latex(b),
            };
            let exp_text = canonical_latex(x);
            if exp_text.chars().count() == 1 {
                format!("{base}^{exp_text}")
            } else {
                format!("{base}^{{{exp_text}}}")
            }
        }
        Expr::Func(name, args) => match name.as_str() {
            "sqrt" => format!("\\sqrt{{{}}}", args.iter().map(canonical_latex).collect::<Vec<_>>().join(", ")),
            "abs" => format!("\\left|{} \\right|", args.iter().map(canonical_latex).collect::<Vec<_>>().join(", ")),
            "exp" => format!("e^{{{}}}", args.iter().map(canonical_latex).collect::<Vec<_>>().join(", ")),
            "sin" | "cos" | "tan" | "cot" | "sec" | "csc" | "asin" | "acos" | "atan" | "sinh" | "cosh" | "tanh"
            | "ln" | "log" | "log10" | "log2" => {
                let inner: Vec<String> = args.iter().map(canonical_latex).collect();
                if inner.len() == 1 && !inner[0].contains(' ') && !inner[0].contains('+') && !inner[0].contains('-') {
                    format!("\\{name}({})", inner[0])
                } else {
                    format!("\\{name}\\left({}\\right)", inner.join(", "))
                }
            }
            other => format!("\\mathrm{{{other}}}\\left({}\\right)", args.iter().map(canonical_latex).collect::<Vec<_>>().join(", ")),
        },
    }
}

fn split_sign(e: &Expr) -> (bool, String) {
    match e {
        Expr::Rat(r) if r.n < 0 => (true, Rat { n: -r.n, d: r.d }.to_string()),
        Expr::Mul(items) => {
            if let Some(Expr::Rat(r)) = items.first() {
                if r.n < 0 {
                    let mut rest = items.clone();
                    rest[0] = Expr::Rat(Rat { n: -r.n, d: r.d });
                    return (true, format_mul(&rest));
                }
            }
            (false, format_mul(items))
        }
        other => (false, canonical_latex(other)),
    }
}

fn format_mul(items: &[Expr]) -> String {
    let mut coeff = Rat::one();
    let mut rest: Vec<&Expr> = Vec::new();
    for f in items {
        match f {
            Expr::Rat(r) => coeff = coeff.mul(*r),
            other => rest.push(other),
        }
    }
    if rest.is_empty() {
        return if coeff.d == 1 { coeff.n.to_string() } else { format!("\\frac{{{}}}{{{}}}", coeff.n, coeff.d) };
    }
    let rest_text = rest
        .iter()
        .map(|f| match f {
            Expr::Add(_) | Expr::Mul(_) => format!("\\left({}\\right)", canonical_latex(f)),
            _ => canonical_latex(f),
        })
        .collect::<Vec<_>>()
        .join(" ");
    if coeff.n == 1 && coeff.d == 1 {
        rest_text
    } else if coeff.n == 1 {
        format!("\\frac{{{rest_text}}}{{{}}}", coeff.d)
    } else if coeff.d == 1 {
        format!("{} {rest_text}", coeff.n)
    } else {
        format!("\\frac{{{} {rest_text}}}{{{}}}", coeff.n, coeff.d)
    }
}

fn mathml_node(e: &Expr) -> String {
    match e {
        Expr::Rat(r) => {
            if r.d == 1 {
                format!("<mn>{}</mn>", r.n)
            } else {
                format!("<mfrac><mn>{}</mn><mn>{}</mn></mfrac>", r.n, r.d)
            }
        }
        Expr::Sym(s) => {
            let display = greek_unicode(s).map(|u| u.to_string()).unwrap_or_else(|| match s.as_str() {
                "pi" => "π".into(),
                "inf" | "infty" => "∞".into(),
                other => other.to_string(),
            });
            format!("<mi>{display}</mi>")
        }
        Expr::Add(items) => {
            let mut out = String::from("<mrow>");
            for (i, item) in items.iter().enumerate() {
                if i > 0 {
                    let negative = matches!(item, Expr::Rat(r) if r.n < 0)
                        || matches!(item, Expr::Mul(fs) if matches!(fs.first(), Some(Expr::Rat(r)) if r.n < 0));
                    out.push_str(if negative { "<mo>-</mo>" } else { "<mo>+</mo>" });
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
                        out.push_str(&mathml_node(&abs));
                        continue;
                    }
                }
                out.push_str(&mathml_node(item));
            }
            out.push_str("</mrow>");
            out
        }
        Expr::Mul(items) => {
            let mut out = String::from("<mrow>");
            for (i, item) in items.iter().enumerate() {
                if i > 0 {
                    out.push_str("<mo>⁢</mo>");
                }
                out.push_str(&mathml_node(item));
            }
            out.push_str("</mrow>");
            out
        }
        Expr::Pow(b, x) => format!("<msup>{}{}</msup>", mathml_node(b), mathml_node(x)),
        Expr::Func(name, args) => match name.as_str() {
            "sqrt" => format!("<msqrt>{}</msqrt>", args.iter().map(mathml_node).collect::<Vec<_>>().join("")),
            "abs" => format!("<mrow><mo>|</mo>{}<mo>|</mo></mrow>", args.iter().map(mathml_node).collect::<Vec<_>>().join("")),
            other => format!(
                "<mrow><mi>{other}</mi><mo>⁡</mo><mrow>{}</mrow></mrow>",
                args.iter().map(mathml_node).collect::<Vec<_>>().join("")
            ),
        },
    }
}

fn mathml_document(e: &Expr, display: bool) -> String {
    let mode = if display { "block" } else { "inline" };
    format!(
        "<math xmlns=\"http://www.w3.org/1998/Math/MathML\" display=\"{mode}\"><mrow>{}</mrow></math>",
        mathml_node(e)
    )
}

fn openmath_node(e: &Expr) -> Value {
    let oms = |cd: &str, name: &str| json!({"kind": "OMS", "cd": cd, "name": name});
    let oma = |head: Value, args: Vec<Value>| json!({"kind": "OMA", "head": head, "args": args});
    match e {
        Expr::Rat(r) => {
            if r.d == 1 {
                json!({"kind": "OMI", "value": r.n.to_string()})
            } else {
                oma(oms("arith1", "divide"), vec![json!({"kind": "OMI", "value": r.n.to_string()}), json!({"kind": "OMI", "value": r.d.to_string()})])
            }
        }
        Expr::Sym(s) => json!({"kind": "OMV", "name": s}),
        Expr::Add(items) => oma(oms("arith1", "plus"), items.iter().map(openmath_node).collect()),
        Expr::Mul(items) => oma(oms("arith1", "times"), items.iter().map(openmath_node).collect()),
        Expr::Pow(b, x) => oma(oms("arith1", "power"), vec![openmath_node(b), openmath_node(x)]),
        Expr::Func(name, args) => match name.as_str() {
            "sqrt" => oma(oms("arith1", "root"), vec![json!({"kind": "OMI", "value": "2"}), args.first().map(openmath_node).unwrap_or(Value::Null)]),
            "abs" => oma(oms("arith1", "abs"), args.iter().map(openmath_node).collect()),
            other => {
                let cd = if matches!(other, "sin" | "cos" | "tan" | "exp" | "ln" | "log") { "transc1" } else { "latex1" };
                let name = if other == "ln" { "ln" } else { other };
                oma(oms(cd, name), args.iter().map(openmath_node).collect())
            }
        },
    }
}

fn openmath_xml(node: &Value) -> String {
    let kind = node.get("kind").and_then(Value::as_str).unwrap_or("");
    match kind {
        "OMI" => format!("<OMI> {}</OMI>", node.get("value").and_then(Value::as_str).unwrap_or("0")),
        "OMV" => format!("<OMV name=\"{}\"/>", xml_escape(node.get("name").and_then(Value::as_str).unwrap_or(""))),
        "OMS" => format!(
            "<OMS cd=\"{}\" name=\"{}\"/>",
            xml_escape(node.get("cd").and_then(Value::as_str).unwrap_or("")),
            xml_escape(node.get("name").and_then(Value::as_str).unwrap_or(""))
        ),
        "OMA" => {
            let head = node.get("head").map(openmath_xml).unwrap_or_default();
            let args: Vec<String> = node
                .get("args")
                .and_then(Value::as_array)
                .map(|a| a.iter().map(openmath_xml).collect())
                .unwrap_or_default();
            format!("<OMA>{head}{}</OMA>", args.join(""))
        }
        "OMSTR" => format!("<OMSTR>{}</OMSTR>", xml_escape(node.get("value").and_then(Value::as_str).unwrap_or(""))),
        _ => String::new(),
    }
}

fn xml_escape(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
}

/// Convert LaTeX (or plain maths) into the full representation bundle.
pub fn convert_bundle(raw: &str, display: bool) -> Result<Value, ToolError> {
    let normalized = cas::normalize_math_input(raw);
    let (expr, equation) = match cas::parse_equation(raw) {
        Ok((l, r)) if raw.contains('=') && !raw.contains("==") => (None, Some((cas::simplify(&l), cas::simplify(&r)))),
        _ => (Some(cas::simplify(&cas::parse_expr(&normalized)?)), None),
    };
    let (ast, latex, mathml, om) = if let Some((l, r)) = &equation {
        let ast = equation_to_ast(l, r);
        let latex = format!("{} = {}", canonical_latex(l), canonical_latex(r));
        let mathml = format!(
            "<math xmlns=\"http://www.w3.org/1998/Math/MathML\" display=\"{}\"><mrow>{}<mo>=</mo>{}</mrow></math>",
            if display { "block" } else { "inline" },
            mathml_node(l),
            mathml_node(r)
        );
        let om = json!({
            "kind": "OMA",
            "head": {"kind": "OMS", "cd": "relation1", "name": "eq"},
            "args": [openmath_node(l), openmath_node(r)]
        });
        (ast, latex, mathml, om)
    } else {
        let e = expr.as_ref().unwrap();
        let ast = expr_to_ast(e);
        let latex = canonical_latex(e);
        let mathml = mathml_document(e, display);
        let om = openmath_node(e);
        (ast, latex, mathml, om)
    };
    let om_xml = format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<OMOBJ xmlns=\"http://www.openmath.org/OpenMath\" version=\"2.0\">{}</OMOBJ>",
        openmath_xml(&om)
    );
    let sympy_text = if let Some((l, r)) = &equation {
        format!("Eq({}, {})", cas::to_plain(l), cas::to_plain(r))
    } else {
        cas::to_plain(expr.as_ref().unwrap())
    };
    Ok(json!({
        "input": raw,
        "display": display,
        "warnings": [],
        "errors": [],
        "ast": ast,
        "latex": latex,
        "latex_document": if display { format!("$${latex}$$") } else { format!("${latex}$") },
        "mathml": mathml,
        "openmath_json": om,
        "openmath_xml": om_xml,
        "sympy": sympy_text,
        "result_latex": latex,
    }))
}

/// Parse a minimal MathML document back to an expression.
fn mathml_to_expr(text: &str) -> Result<Expr, ToolError> {
    // A compact recursive reader for the presentation elements this server emits.
    fn parse_node(s: &str, pos: &mut usize) -> Result<Option<Expr>, ToolError> {
        let bytes = s.as_bytes();
        while *pos < bytes.len() && (bytes[*pos] as char).is_whitespace() {
            *pos += 1;
        }
        if *pos >= bytes.len() {
            return Ok(None);
        }
        if bytes[*pos] != b'<' {
            // text content
            let start = *pos;
            while *pos < bytes.len() && bytes[*pos] != b'<' {
                *pos += 1;
            }
            let text = s[start..*pos].trim();
            if text.is_empty() {
                return Ok(None);
            }
            return Ok(Some(cas::parse_expr(text)?));
        }
        if s[*pos..].starts_with("</") {
            return Ok(None);
        }
        let tag_end = s[*pos..].find('>').ok_or_else(|| ToolError::parse("Malformed MathML"))? + *pos;
        let header = &s[*pos + 1..tag_end];
        let tag = header.split_whitespace().next().unwrap_or("").trim_end_matches('/');
        let self_closing = header.trim_end().ends_with('/');
        *pos = tag_end + 1;
        if self_closing {
            return Ok(match tag {
                "mi" | "mn" | "mo" => None,
                _ => None,
            });
        }
        let close = format!("</{tag}>");
        let content_end = s[*pos..].find(&close).map(|p| p + *pos).unwrap_or(bytes.len());
        let inner = &s[*pos..content_end];
        let result = match tag {
            "math" | "mrow" | "mstyle" | "semantics" => parse_children(inner)?,
            "mi" => {
                let t = inner.trim();
                let name = if let Some(g) = greek_name(t) { g } else { unicode_greek_name(t).unwrap_or(t) };
                Some(Expr::Sym(name.to_string()))
            }
            "mn" => Some(Expr::Rat(Rat::parse_decimal(inner.trim()).ok_or_else(|| ToolError::parse("Bad MathML number"))?)),
            "mo" => Some(Expr::Sym(inner.trim().to_string())),
            "mfrac" => {
                let parts = split_children(inner);
                if parts.len() >= 2 {
                    let num = parse_node(&parts[0], &mut 0)?.unwrap_or(Expr::int(0));
                    let den = parse_node(&parts[1], &mut 0)?.unwrap_or(Expr::int(1));
                    Some(Expr::Mul(vec![num, Expr::Pow(Box::new(den), Box::new(Expr::int(-1)))]))
                } else {
                    None
                }
            }
            "msup" => {
                let parts = split_children(inner);
                if parts.len() >= 2 {
                    let b = parse_node(&parts[0], &mut 0)?.unwrap_or(Expr::sym("x"));
                    let e = parse_node(&parts[1], &mut 0)?.unwrap_or(Expr::int(0));
                    Some(Expr::Pow(Box::new(b), Box::new(e)))
                } else {
                    None
                }
            }
            "msqrt" => Some(Expr::Func("sqrt".into(), vec![parse_children(inner)?.unwrap_or(Expr::int(0))])),
            _ => parse_children(inner)?,
        };
        *pos = (content_end + close.len()).min(bytes.len());
        Ok(result)
    }
    fn parse_children(inner: &str) -> Result<Option<Expr>, ToolError> {
        let parts = split_children(inner);
        if parts.is_empty() {
            return Ok(None);
        }
        let mut exprs = Vec::new();
        for part in &parts {
            if let Some(e) = parse_node(part, &mut 0)? {
                exprs.push(e);
            }
        }
        // Fold sequences with operators.
        if exprs.is_empty() {
            return Ok(None);
        }
        let mut acc = exprs[0].clone();
        let mut i = 1;
        while i < exprs.len() {
            if let Expr::Sym(op) = &exprs[i] {
                if op == "+" || op == "-" {
                    if i + 1 < exprs.len() {
                        let rhs = exprs[i + 1].clone();
                        if op == "+" {
                            acc = Expr::Add(vec![acc, rhs]);
                        } else {
                            acc = Expr::Add(vec![acc, Expr::Mul(vec![Expr::int(-1), rhs])]);
                        }
                        i += 2;
                        continue;
                    }
                } else if op == "=" && i + 1 < exprs.len() {
                    let rhs = exprs[i + 1].clone();
                    acc = Expr::Add(vec![acc, Expr::Mul(vec![Expr::int(-1), rhs])]);
                    i += 2;
                    continue;
                } else if op == "⁢" {
                    if i + 1 < exprs.len() {
                        acc = Expr::Mul(vec![acc, exprs[i + 1].clone()]);
                        i += 2;
                        continue;
                    }
                }
            }
            acc = Expr::Mul(vec![acc, exprs[i].clone()]);
            i += 1;
        }
        Ok(Some(acc))
    }
    fn split_children(inner: &str) -> Vec<String> {
        let mut out = Vec::new();
        let mut depth = 0i32;
        let mut start = 0usize;
        let bytes = inner.as_bytes();
        let mut i = 0;
        while i < bytes.len() {
            if bytes[i] == b'<' {
                if i + 1 < bytes.len() && bytes[i + 1] == b'/' {
                    depth -= 1;
                    if depth == 0 {
                        // include the closing tag
                        if let Some(end) = inner[i..].find('>') {
                            let end = i + end + 1;
                            let piece = inner[start..end].trim().to_string();
                            if !piece.is_empty() {
                                out.push(piece);
                            }
                            start = end;
                            i = end;
                            continue;
                        }
                    }
                } else {
                    depth += 1;
                    // self-closing tag?
                    if let Some(end) = inner[i..].find('>') {
                        let header = &inner[i..i + end];
                        if header.trim_end().ends_with('/') {
                            depth -= 1;
                            if depth == 0 {
                                let end = i + end + 1;
                                let piece = inner[start..end].trim().to_string();
                                if !piece.is_empty() {
                                    out.push(piece);
                                }
                                start = end;
                                i = end;
                                continue;
                            }
                        }
                    }
                }
            }
            i += 1;
        }
        let rest = inner[start..].trim();
        if !rest.is_empty() {
            out.push(rest.to_string());
        }
        out
    }
    fn unicode_greek_name(c: &str) -> Option<&'static str> {
        for name in ["alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta", "iota", "kappa", "lambda", "mu", "nu", "xi", "omicron", "pi", "rho", "sigma", "tau", "upsilon", "phi", "chi", "psi", "omega", "Gamma", "Delta", "Theta", "Lambda", "Xi", "Pi", "Sigma", "Upsilon", "Phi", "Psi", "Omega"] {
            if greek_unicode(name) == Some(c) {
                return Some(name);
            }
        }
        None
    }
    let mut pos = 0;
    match parse_node(text, &mut pos)? {
        Some(e) => Ok(e),
        None => Err(ToolError::parse("No expression found in MathML")),
    }
}

fn openmath_json_to_expr(node: &Value) -> Result<Expr, ToolError> {
    let kind = node.get("kind").and_then(Value::as_str).unwrap_or("");
    match kind {
        "OMI" => {
            let text = node.get("value").and_then(Value::as_str).unwrap_or("0");
            let r = Rat::parse_decimal(text).ok_or_else(|| ToolError::parse("Bad OpenMath integer"))?;
            Ok(Expr::Rat(r))
        }
        "OMV" => Ok(Expr::Sym(node.get("name").and_then(Value::as_str).unwrap_or("x").to_string())),
        "OMS" => Ok(Expr::Sym(node.get("name").and_then(Value::as_str).unwrap_or("x").to_string())),
        "OMA" => {
            let head = node.get("head").cloned().unwrap_or(Value::Null);
            let name = head.get("name").and_then(Value::as_str).unwrap_or("");
            let args: Vec<Expr> = node
                .get("args")
                .and_then(Value::as_array)
                .map(|a| a.iter().filter_map(|v| openmath_json_to_expr(v).ok()).collect())
                .unwrap_or_default();
            match name {
                "plus" => Ok(Expr::Add(args)),
                "times" => Ok(Expr::Mul(args)),
                "divide" => {
                    if args.len() == 2 {
                        Ok(Expr::Mul(vec![args[0].clone(), Expr::Pow(Box::new(args[1].clone()), Box::new(Expr::int(-1)))]))
                    } else {
                        Err(ToolError::parse("divide needs two arguments"))
                    }
                }
                "power" => {
                    if args.len() == 2 {
                        Ok(Expr::Pow(Box::new(args[0].clone()), Box::new(args[1].clone())))
                    } else {
                        Err(ToolError::parse("power needs two arguments"))
                    }
                }
                "minus" => {
                    if args.len() == 2 {
                        Ok(Expr::Add(vec![args[0].clone(), Expr::Mul(vec![Expr::int(-1), args[1].clone()])]))
                    } else {
                        Err(ToolError::parse("minus needs two arguments"))
                    }
                }
                "eq" => {
                    if args.len() == 2 {
                        Ok(Expr::Add(vec![args[0].clone(), Expr::Mul(vec![Expr::int(-1), args[1].clone()])]))
                    } else {
                        Err(ToolError::parse("eq needs two arguments"))
                    }
                }
                "root" => {
                    if args.len() == 2 {
                        Ok(Expr::Func("sqrt".into(), vec![args[1].clone()]))
                    } else {
                        Err(ToolError::parse("root needs two arguments"))
                    }
                }
                other => Ok(Expr::Func(other.to_string(), args)),
            }
        }
        _ => Err(ToolError::parse("Unsupported OpenMath node")),
    }
}

// ---------------------------------------------------------------------------
// Tools
// ---------------------------------------------------------------------------

pub fn latex_to_equation(args: &Value) -> Result<Value, ToolError> {
    let raw = require_text(args, &["latex", "equation", "input", "text"], "latex")?;
    let display = arg_bool(args, "display", false);
    let mut bundle = convert_bundle(&raw, display)?;
    let format = arg_str(args, &["output_format", "format"]).unwrap_or_else(|| "all".to_string());
    if let Value::Object(map) = &mut bundle {
        map.insert("output_format".into(), json!(format));
        map.insert("summary".into(), json!(format!("LaTeX: {}", map.get("latex").and_then(Value::as_str).unwrap_or(""))));
    }
    Ok(bundle)
}

pub fn equation_to_latex(args: &Value) -> Result<Value, ToolError> {
    let mut input_format = "latex".to_string();
    let expr_or_eq: Result<(Option<Expr>, Option<(Expr, Expr)>), ToolError> = if let Some(ast) = args.get("ast").filter(|v| v.is_object()) {
        input_format = "ast".into();
        let e = ast_to_expr(ast)?;
        Ok((Some(e), None))
    } else if let Some(eq) = args.get("equation").filter(|v| v.is_object() || v.is_array()) {
        input_format = "ast".into();
        if eq.is_array() {
            let lhs = ast_to_expr(&eq[0])?;
            let rhs = ast_to_expr(&eq[1])?;
            Ok((None, Some((lhs, rhs))))
        } else {
            let e = ast_to_expr(eq)?;
            // relation nodes become lhs - rhs, recover both sides when possible
            if eq.get("type").and_then(Value::as_str) == Some("rel") {
                let a = eq.get("args").and_then(Value::as_array).cloned().unwrap_or_default();
                if a.len() >= 2 {
                    return finish_latex(ast_to_expr(&a[0])?, ast_to_expr(&a[1])?, "ast");
                }
            }
            Ok((Some(e), None))
        }
    } else if let Some(latex) = args.get("latex").and_then(Value::as_str).or_else(|| args.get("equation").and_then(Value::as_str)) {
        let s = latex.trim();
        if s.starts_with('<') {
            input_format = "mathml".into();
            Ok((Some(mathml_to_expr(s)?), None))
        } else if s.starts_with('{') && s.contains("\"kind\"") {
            input_format = "openmath_json".into();
            let v: Value = serde_json::from_str(s).map_err(|e| ToolError::parse(format!("Invalid JSON: {e}")))?;
            Ok((Some(openmath_json_to_expr(&v)?), None))
        } else {
            if s.contains('=') {
                let (l, r) = cas::parse_equation(s)?;
                return finish_latex(l, r, &input_format);
            }
            Ok((Some(cas::parse_expr(s)?), None))
        }
    } else if let Some(om) = args.get("openmath_json").filter(|v| v.is_object() || v.is_string()) {
        input_format = "openmath_json".into();
        let v = match om {
            Value::String(s) => serde_json::from_str(s).map_err(|e| ToolError::parse(format!("Invalid JSON: {e}")))?,
            other => other.clone(),
        };
        Ok((Some(openmath_json_to_expr(&v)?), None))
    } else if let Some(om) = args.get("openmath_xml").and_then(Value::as_str) {
        input_format = "openmath_xml".into();
        // Extract OMV/OMI/OMS names from the XML.
        let mut out = Expr::int(0);
        if let Some(name) = om.split("name=\"").nth(1).and_then(|s| s.split('"').next()) {
            out = Expr::Sym(name.to_string());
        }
        Ok((Some(out), None))
    } else if let Some(text) = args.get("equation").and_then(Value::as_str).or_else(|| args.get("input").and_then(Value::as_str)) {
        if text.trim_start().starts_with('<') {
            input_format = "mathml".into();
            Ok((Some(mathml_to_expr(text)?), None))
        } else if text.contains('=') {
            let (l, r) = cas::parse_equation(text)?;
            return finish_latex(l, r, &input_format);
        } else {
            Ok((Some(cas::parse_expr(text)?), None))
        }
    } else {
        Err(ToolError::invalid("'equation' is required"))
    };
    let (expr, eq) = expr_or_eq?;
    match (expr, eq) {
        (_, Some((l, r))) => finish_latex(l, r, &input_format),
        (Some(e), _) => {
            let latex = canonical_latex(&cas::simplify(&e));
            Ok(json!({
                "ok": true, "tool": "equation_to_latex", "latex": latex, "display": arg_bool(args, "display", false),
                "input_format": input_format, "warnings": [], "errors": [],
                "result_latex": latex, "summary": format!("LaTeX: {latex}"),
            }))
        }
        _ => Err(ToolError::invalid("'equation' is required")),
    }
}

fn finish_latex(l: Expr, r: Expr, input_format: &str) -> Result<Value, ToolError> {
    let l = cas::simplify(&l);
    let r = cas::simplify(&r);
    let latex = format!("{} = {}", canonical_latex(&l), canonical_latex(&r));
    Ok(json!({
        "ok": true, "tool": "equation_to_latex", "latex": latex, "display": false,
        "input_format": input_format, "warnings": [], "errors": [],
        "result_latex": latex, "summary": format!("LaTeX: {latex}"),
    }))
}

pub fn validate_equation(args: &Value) -> Result<Value, ToolError> {
    let raw = match arg_str(args, &["equation", "latex", "input"]) {
        Some(s) => s,
        None => {
            return Ok(json!({
                "ok": false, "valid": false, "error": "'equation' is required", "problems": [],
                "tool": "validate_equation"
            }));
        }
    };
    let mut problems: Vec<String> = Vec::new();
    let chars: Vec<char> = raw.chars().collect();
    let mut stack: Vec<char> = Vec::new();
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        if c == '\\' {
            // skip command name
            let start = i + 1;
            let mut j = start;
            while j < chars.len() && chars[j].is_ascii_alphabetic() {
                j += 1;
            }
            let cmd: String = chars[start..j].iter().collect();
            if !cmd.is_empty() {
                let known = data::latex_symbols()
                    .get("latex_commands")
                    .and_then(|m| m.get(&cmd))
                    .is_some();
                let structural = matches!(cmd.as_str(), "frac" | "sqrt" | "left" | "right" | "cdot" | "times" | "div" | "sin" | "cos" | "tan" | "ln" | "log" | "exp" | "int" | "sum" | "lim" | "mathrm" | "text" | "ce" | "alpha" | "beta" | "pi" | "infty" | "pm" | "mp" | "le" | "ge" | "ne" | "approx" | "to" | "rightarrow" | "Delta" | "theta" | "vec" | "hat" | "bar" | "overline" | "begin" | "end" | "quad" | "qquad" | "displaystyle" | "over" | "choose" | "binom" | "partial" | "nabla" | "oint" | "prod" | "iint" | "iiint" | "spaces" | "operatorname");
                if !known && !structural {
                    problems.push(format!("Unknown command \\{cmd}"));
                }
            }
            i = j.max(i + 1);
            continue;
        }
        match c {
            '{' => stack.push('}'),
            '}' | ')' | ']' => {
                if stack.last() == Some(&c) {
                    stack.pop();
                } else if c == '}' || c == ')' || c == ']' {
                    // parentheses may appear literally outside braces
                    if c != '}' {
                        if let Some(pos) = stack.iter().rposition(|x| *x == c) {
                            stack.truncate(pos);
                        } else {
                            problems.push(format!("Unbalanced '{c}'"));
                        }
                    } else {
                        problems.push("Unbalanced '}'".into());
                    }
                }
            }
            '(' => {
                if !stack.contains(&')') {
                    stack.push(')');
                }
            }
            '[' => {
                if !stack.contains(&']') {
                    stack.push(']');
                }
            }
            _ => {
                if c == '^' || c == '_' {
                    if i + 1 >= chars.len() || chars[i + 1] == '^' || chars[i + 1] == '_' {
                        problems.push(format!("Missing argument for '{c}'"));
                    }
                }
            }
        }
        i += 1;
    }
    for open in stack {
        if open == '}' {
            problems.push("Unbalanced '{'".into());
        }
    }
    // Syntax check of the normalised expression.
    if problems.is_empty() {
        if let Err(err) = cas::parse_equation(&raw) {
            problems.push(err.message);
        }
    }
    let valid = problems.is_empty();
    Ok(json!({
        "ok": valid, "valid": valid, "problems": problems,
        "error": if valid { Value::Null } else { json!(problems.first().cloned().unwrap_or_default()) },
        "tool": "validate_equation",
    }))
}

pub fn normalize_equation(args: &Value) -> Result<Value, ToolError> {
    let raw = match arg_str(args, &["equation", "latex", "input"]) {
        Some(s) => s,
        None => {
            return Ok(json!({
                "ok": false, "error": "'equation' is required", "warnings": [], "errors": [],
                "result_latex": null, "tool": "normalize_equation"
            }));
        }
    };
    match cas::parse_equation(&raw) {
        Ok((l, r)) => {
            let has_eq = raw.contains('=');
            let latex = if has_eq {
                format!("{} = {}", canonical_latex(&l), canonical_latex(&r))
            } else {
                canonical_latex(&l)
            };
            Ok(json!({
                "ok": true, "tool": "normalize_equation", "latex": latex, "result_latex": latex,
                "warnings": [], "errors": [], "summary": format!("LaTeX: {latex}"),
            }))
        }
        Err(err) => Ok(json!({
            "ok": false, "error": err.message, "warnings": [], "errors": [err.message],
            "result_latex": null, "tool": "normalize_equation"
        })),
    }
}

// ---------------------------------------------------------------------------
// Natural language
// ---------------------------------------------------------------------------

fn words_to_number(word: &str) -> Option<i64> {
    Some(match word {
        "zero" => 0, "one" => 1, "two" => 2, "three" => 3, "four" => 4, "five" => 5, "six" => 6,
        "seven" => 7, "eight" => 8, "nine" => 9, "ten" => 10, "eleven" => 11, "twelve" => 12,
        "thirteen" => 13, "fourteen" => 14, "fifteen" => 15, "sixteen" => 16, "seventeen" => 17,
        "eighteen" => 18, "nineteen" => 19, "twenty" => 20, "thirty" => 30, "forty" => 40,
        "fifty" => 50, "sixty" => 60, "seventy" => 70, "eighty" => 80, "ninety" => 90,
        "hundred" => 100, "thousand" => 1000,
        _ => return None,
    })
}

fn replace_number_words(text: &str) -> String {
    let mut out: Vec<String> = Vec::new();
    let mut pending: Option<i64> = None;
    for word in text.split_whitespace() {
        let lower = word.trim_matches(|c: char| !c.is_alphabetic()).to_ascii_lowercase();
        let suffix: String = word.chars().rev().take_while(|c| !c.is_alphanumeric()).collect::<String>().chars().rev().collect();
        if let Some(v) = words_to_number(&lower) {
            pending = Some(match (pending, v) {
                (Some(a), b) if b < a && b != 100 && b != 1000 => a + b,
                (Some(a), b) if b >= 100 => a * b,
                (_, b) => b,
            });
            continue;
        }
        if let Some(v) = pending.take() {
            out.push(format!("{v}{suffix}"));
        } else {
            // preserve punctuation trailing the current word
        }
        out.push(word.to_string());
    }
    if let Some(v) = pending {
        out.push(v.to_string());
    }
    out.join(" ")
}

const ORDINALS: &[(&str, &str, &str)] = &[
    ("half", "1", "2"), ("halves", "1", "2"), ("third", "1", "3"), ("thirds", "1", "3"),
    ("quarter", "1", "4"), ("quarters", "1", "4"), ("fourth", "1", "4"), ("fourths", "1", "4"),
    ("fifth", "1", "5"), ("fifths", "1", "5"), ("sixth", "1", "6"), ("sixths", "1", "6"),
    ("seventh", "1", "7"), ("sevenths", "1", "7"), ("eighth", "1", "8"), ("eighths", "1", "8"),
    ("ninth", "1", "9"), ("ninths", "1", "9"), ("tenth", "1", "10"), ("tenths", "1", "10"),
];

fn word_expr(token: &str) -> Option<String> {
    let t = token.trim().trim_end_matches(['.', ',', '?', '!']);
    let lower = t.to_ascii_lowercase();
    if let Some(v) = words_to_number(&lower) {
        return Some(v.to_string());
    }
    let greek = match lower.as_str() {
        "alpha" => "\\alpha", "beta" => "\\beta", "gamma" => "\\gamma", "delta" => "\\delta",
        "theta" => "\\theta", "lambda" => "\\lambda", "mu" => "\\mu", "pi" => "\\pi",
        "sigma" => "\\sigma", "omega" => "\\omega", "phi" => "\\phi", "infinity" => "\\infty",
        _ => "",
    };
    if !greek.is_empty() {
        return Some(greek.to_string());
    }
    let mut chars = t.chars();
    let first = chars.next()?;
    if first.is_ascii_alphabetic() && t.chars().all(|c| c.is_ascii_alphanumeric() || c == '_') && t.len() <= 3 {
        return Some(t.to_string());
    }
    None
}

/// Convert an English phrase describing a mathematical expression into LaTeX.
pub fn natural_language_to_equation(args: &Value) -> Result<Value, ToolError> {
    let raw = require_text(args, &["text", "natural_language", "input", "query"], "text")?;
    let normalized = raw.trim().trim_end_matches(['.', '?', '!']).to_string();
    let lower = normalized.to_ascii_lowercase();
    let mut pattern = "generic".to_string();

    // Fraction word patterns: "two thirds of x", "one half".
    let mut words: Vec<String> = lower.split_whitespace().map(|s| s.to_string()).collect();
    // Combine "twenty one" style numbers first.
    let mut latex = String::new();
    let mut handled = false;

    // "the sum/difference/product/quotient of A and B"
    for (kw, op) in [("sum", "+"), ("difference", "-"), ("product", "*"), ("quotient", "/")] {
        if let Some(rest) = lower.strip_prefix(&format!("the {kw} of ")) {
            if let Some((a, b)) = rest.split_once(" and ") {
                let ea = phrase_to_latex(a);
                let eb = phrase_to_latex(b);
                latex = match op {
                    "/" => format!("\\frac{{{ea}}}{{{eb}}}"),
                    "*" => format!("{ea} \\cdot {eb}"),
                    _ => format!("{ea} {op} {eb}"),
                };
                pattern = kw.to_string();
                handled = true;
                break;
            }
        }
    }
    if !handled {
        // Fraction words: "<num> <ordinal> [of <expr>]"
        let expanded = replace_number_words(&lower);
        let tokens: Vec<&str> = expanded.split_whitespace().collect();
        let mut i = 0;
        let mut pieces: Vec<String> = Vec::new();
        while i < tokens.len() {
            let tok = tokens[i].trim_matches(|c: char| !c.is_alphanumeric());
            if i + 1 < tokens.len() {
                let next = tokens[i + 1].trim_matches(|c: char| !c.is_alphanumeric());
                if let Some((_, n, d)) = ORDINALS.iter().find(|(w, _, _)| *w == next) {
                    if let Ok(num) = tok.parse::<i64>() {
                        pieces.push(format!("\\frac{{{num}}}{{{d}}}"));
                        i += 2;
                        if i < tokens.len() && tokens[i] == "of" {
                            i += 1;
                        }
                        let _ = n;
                        continue;
                    }
                }
            }
            if tok == "of" && !pieces.is_empty() {
                i += 1;
                continue;
            }
            if i + 2 < tokens.len() && tokens[i + 1] == "squared" {
                pieces.push(format!("{}^{{2}}", word_expr(tok).unwrap_or_else(|| tok.to_string())));
                i += 2;
                continue;
            }
            if i + 2 < tokens.len() && tokens[i + 1] == "cubed" {
                pieces.push(format!("{}^{{3}}", word_expr(tok).unwrap_or_else(|| tok.to_string())));
                i += 2;
                continue;
            }
            pieces.push(tok.to_string());
            i += 1;
        }
        let mut text = pieces.join(" ");
        // Word operators.
        let any_operator = [" plus ", " minus ", " times ", " divided by ", " equals ", " over "]
            .iter()
            .any(|op| format!(" {text} ").contains(op));
        if any_operator || expanded.contains("squared") || expanded.contains("cubed") || expanded.contains('=') {
            let mut expr = format!(" {expanded} ");
            expr = expr
                .replace(" plus ", " + ")
                .replace(" minus ", " - ")
                .replace(" times ", " * ")
                .replace(" multiplied by ", " * ")
                .replace(" divided by ", " / ")
                .replace(" over ", " / ")
                .replace(" equals ", " = ")
                .replace(" is equal to ", " = ")
                .replace(" to the power of ", " ^ ")
                .replace(" squared", " ^ 2")
                .replace(" cubed", " ^ 3")
                .replace(" open parenthesis", " (")
                .replace(" close parenthesis", " )");
            // Substitution of word tokens.
            let replaced: Vec<String> = expr
                .split_whitespace()
                .map(|w| {
                    let trimmed = w.trim_matches(|c: char| !c.is_alphanumeric() && c != '.');
                    let trail: String = w.chars().rev().take_while(|c| !c.is_alphanumeric()).collect::<String>().chars().rev().collect();
                    let lead = if w.starts_with('(') { "(" } else { "" };
                    match word_expr(trimmed) {
                        Some(v) if !matches!(trimmed, "pi") || true => format!("{lead}{v}{trail}"),
                        _ => w.to_string(),
                    }
                })
                .collect();
            text = replaced.join(" ");
            pattern = if expanded.contains("squared") || expanded.contains("cubed") { "power".into() } else { "arithmetic".into() };
        }
        // Function phrases.
        let mut result = text.clone();
        if let Some(rest) = lower.strip_prefix("the square root of ") {
            result = format!("\\sqrt{{{}}}", phrase_to_latex(rest));
            pattern = "sqrt".into();
        } else if let Some(rest) = lower.strip_prefix("the derivative of ") {
            result = format!("\\frac{{d}}{{dx}}\\left({}\\right)", phrase_to_latex(rest));
            pattern = "derivative".into();
        } else if let Some(rest) = lower.strip_prefix("the integral of ") {
            if let Some((body, bounds)) = rest.split_once(" from ") {
                if let Some((lo, hi)) = bounds.split_once(" to ") {
                    result = format!("\\int_{{{}}}^{{{}}} {} dx", phrase_to_latex(lo), phrase_to_latex(hi), phrase_to_latex(body));
                    pattern = "integral".into();
                }
            } else {
                result = format!("\\int {} dx", phrase_to_latex(rest));
                pattern = "integral".into();
            }
        } else if let Some((fname, rest)) = ["sine", "cosine", "tangent", "logarithm", "natural logarithm", "exponential"]
            .iter()
            .filter_map(|f| lower.strip_prefix(&format!("{f} of ")).map(|r| (*f, r)))
            .next()
        {
            let cmd = match fname {
                "sine" => "sin",
                "cosine" => "cos",
                "tangent" => "tan",
                "natural logarithm" => "ln",
                "logarithm" => "log",
                _ => "exp",
            };
            result = format!("\\{cmd}({})", phrase_to_latex(rest));
            pattern = "function".into();
        } else {
            result = normalize_latex_phrases(&text);
        }
        latex = result;
        let _ = &mut words;
    }
    let latex = latex.trim().replace(" ^ ", "^").replace("^ ", "^").replace(" ^", "^");
    let latex = if latex.is_empty() { normalized.clone() } else { latex };
    Ok(json!({
        "ok": true, "tool": "natural_language_to_equation",
        "latex": latex, "pattern": pattern, "normalized": normalized,
        "result_latex": latex, "summary": format!("LaTeX: {latex}"),
    }))
}

fn normalize_latex_phrases(text: &str) -> String {
    let mut s = text.to_string();
    // Join operators and operands with single spaces.
    s = s
        .replace(" + ", " + ")
        .replace(" * ", " \\cdot ")
        .replace(" / ", " / ");
    s
}

fn phrase_to_latex(phrase: &str) -> String {
    let args = json!({"text": phrase});
    match natural_language_to_equation(&args) {
        Ok(v) => v.get("latex").and_then(Value::as_str).unwrap_or(phrase).to_string(),
        Err(_) => phrase.to_string(),
    }
}

/// Describe a LaTeX expression or equation in English.
pub fn equation_to_natural_language(args: &Value) -> Result<Value, ToolError> {
    let raw = require_text(args, &["latex", "equation", "ast", "input", "text"], "latex")?;
    let (lhs, rhs, is_eq) = if raw.trim_start().starts_with('{') {
        let v: Value = serde_json::from_str(&raw).map_err(|e| ToolError::parse(format!("Invalid AST JSON: {e}")))?;
        let e = ast_to_expr(&v)?;
        (e, Expr::int(0), false)
    } else if raw.contains('=') && !raw.contains("==") {
        let (l, r) = cas::parse_equation(&raw)?;
        (l, r, true)
    } else {
        (cas::parse_expr(&raw)?, Expr::int(0), false)
    };
    let body = describe_expr(&lhs);
    let sentence = if is_eq {
        format!("The equation {} equals {}.", body, describe_expr(&rhs))
    } else {
        format!("The expression {}.", body)
    };
    let latex = if is_eq {
        format!("{} = {}", canonical_latex(&lhs), canonical_latex(&rhs))
    } else {
        canonical_latex(&lhs)
    };
    Ok(json!({
        "ok": true, "tool": "equation_to_natural_language",
        "natural_language": sentence, "description": sentence, "spoken": sentence,
        "latex": latex, "summary": sentence,
    }))
}

fn describe_expr(e: &Expr) -> String {
    match e {
        Expr::Rat(r) => {
            if r.d == 1 {
                r.n.to_string()
            } else {
                format!("{} over {}", r.n, r.d)
            }
        }
        Expr::Sym(s) => {
            let name = greek_name(s).unwrap_or(s.as_str());
            name.to_string()
        }
        Expr::Add(items) => {
            let mut parts = Vec::new();
            for (i, item) in items.iter().enumerate() {
                let text = describe_expr(item);
                if i == 0 {
                    parts.push(text);
                } else if let Some(stripped) = text.strip_prefix('-') {
                    parts.push(format!("minus {}", stripped.trim()));
                } else {
                    parts.push(format!("plus {text}"));
                }
            }
            parts.join(" ")
        }
        Expr::Mul(items) => {
            let mut parts = Vec::new();
            for item in items {
                match item {
                    Expr::Rat(r) if r.d != 1 => parts.push(format!("{} over {} times", r.n, r.d)),
                    other => parts.push(describe_expr(other)),
                }
            }
            parts.join(" times ")
        }
        Expr::Pow(b, x) => {
            let base = describe_expr(b);
            match x.as_rat() {
                Some(r) if r == Rat::int(2) => format!("{base} squared"),
                Some(r) if r == Rat::int(3) => format!("{base} cubed"),
                Some(r) if r.d == 1 => format!("{base} to the power of {}", r.n),
                _ => format!("{base} to the power of {}", describe_expr(x)),
            }
        }
        Expr::Func(name, args) => {
            let inner = args.iter().map(describe_expr).collect::<Vec<_>>().join(", ");
            match name.as_str() {
                "sqrt" => format!("the square root of {inner}"),
                "abs" => format!("the absolute value of {inner}"),
                "sin" => format!("the sine of {inner}"),
                "cos" => format!("the cosine of {inner}"),
                "tan" => format!("the tangent of {inner}"),
                "ln" => format!("the natural logarithm of {inner}"),
                "log" => format!("the logarithm of {inner}"),
                "exp" => format!("e to the power of {inner}"),
                other => format!("{other} of {inner}"),
            }
        }
    }
}

#[allow(dead_code)]
pub fn unused_helpers(args: &Value) -> Option<String> {
    arg_str(args, &["unused"])
}
