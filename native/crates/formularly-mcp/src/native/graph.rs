//! Offline function graphing: samples equations and draws a self-contained SVG
//! with numeric analysis (roots, intercepts, extrema, integral).

use crate::engine::ToolError;
use crate::native::cas::{self, Expr};
use crate::tools::{arg_f64, arg_i64, arg_str};
use serde_json::{json, Map, Value};

fn strip_y_equals(text: &str) -> String {
    let t = text.trim();
    if let Some(rest) = t.strip_prefix("y=") {
        return rest.trim().to_string();
    }
    if let Some(rest) = t.strip_prefix("y =") {
        return rest.trim().to_string();
    }
    if let Some(rest) = t.strip_prefix("f(x) =") {
        return rest.trim().to_string();
    }
    if let Some(rest) = t.strip_prefix("f(x)=") {
        return rest.trim().to_string();
    }
    t.to_string()
}

fn escape_xml(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
}

pub fn graph_equation(args: &Value) -> Result<Value, ToolError> {
    let equation_value = args.get("equation").or_else(|| args.get("equations")).ok_or_else(|| ToolError::invalid("'equation' is required"))?;
    let raw_list: Vec<String> = match equation_value {
        Value::String(s) => vec![s.clone()],
        Value::Array(items) => items.iter().filter_map(|v| v.as_str().map(|s| s.to_string())).collect(),
        Value::Object(map) => map.values().filter_map(|v| v.as_str().map(|s| s.to_string())).collect(),
        _ => return Err(ToolError::invalid("'equation' must be a string, list or object")),
    };
    if raw_list.is_empty() {
        return Err(ToolError::invalid("'equation' is required"));
    }
    let width = arg_i64(args, &["width"]).unwrap_or(640).clamp(120, 2400) as f64;
    let height = arg_i64(args, &["height"]).unwrap_or(480).clamp(120, 2400) as f64;
    let xmin = arg_f64(args, &["xmin", "x_min"]).unwrap_or(-10.0);
    let xmax = arg_f64(args, &["xmax", "x_max"]).unwrap_or(10.0);
    if xmax <= xmin {
        return Err(ToolError::invalid("xmax must be greater than xmin"));
    }
    let theme = arg_str(args, &["theme"]).unwrap_or_else(|| "light".into());
    let dark = theme == "dark";
    let bg = if dark { "#111827" } else { "#ffffff" };
    let fg = if dark { "#e5e7eb" } else { "#111827" };
    let grid_color = if dark { "#374151" } else { "#e5e7eb" };
    let curve_color = if dark { "#60a5fa" } else { "#2563eb" };

    let mut equations_meta = Vec::new();
    let mut curves: Vec<(Vec<(f64, f64)>, String, String)> = Vec::new();
    let mut implicit_fns: Vec<Expr> = Vec::new();
    let mut analysis = Map::new();
    let mut ymin_opt = arg_f64(args, &["ymin", "y_min"]);
    let mut ymax_opt = arg_f64(args, &["ymax", "y_max"]);

    for raw in &raw_list {
        let cleaned = strip_y_equals(&raw.replace("\\left", "").replace("\\right", ""));
        if raw.contains('=') && !raw.starts_with("y") && !cleaned.starts_with("y") && !raw.contains("y=") && !raw.contains("y =") {
            // Implicit relation F(x, y) = 0
            let (l, r) = cas::parse_equation(&cleaned)?;
            let diff = cas::simplify(&Expr::Add(vec![l.clone(), Expr::Mul(vec![Expr::int(-1), r.clone()])]));
            implicit_fns.push(diff.clone());
            equations_meta.push(json!({
                "source": raw, "kind": "implicit", "label": raw,
                "expressions": {"x": "", "y": ""},
                "variables": diff.free_symbols(),
            }));
            continue;
        }
        let expr = cas::parse_expr(&cleaned)?;
        let label = format!("y = {}", cas::to_plain(&expr));
        let mut points: Vec<(f64, f64)> = Vec::new();
        let samples = 480;
        for i in 0..=samples {
            let x = xmin + (xmax - xmin) * i as f64 / samples as f64;
            let y = expr.eval("x", x);
            if y.is_finite() && y.abs() < 1e9 {
                points.push((x, y));
            }
        }
        // Roots and extrema from the sample list.
        let mut roots: Vec<f64> = Vec::new();
        for pair in points.windows(2) {
            let (x1, y1) = pair[0];
            let (x2, y2) = pair[1];
            if y1 == 0.0 {
                roots.push(x1);
            } else if y1 * y2 < 0.0 {
                let (mut lo, mut hi) = (x1, x2);
                let (mut ylo, _) = (y1, y2);
                for _ in 0..60 {
                    let mid = (lo + hi) / 2.0;
                    let ym = expr.eval("x", mid);
                    if ylo * ym <= 0.0 {
                        hi = mid;
                    } else {
                        lo = mid;
                        ylo = ym;
                    }
                }
                roots.push((lo + hi) / 2.0);
            }
        }
        let mut extrema: Vec<Value> = Vec::new();
        for i in 1..points.len().saturating_sub(1) {
            let (_x0, y0) = points[i - 1];
            let (x1, y1) = points[i];
            let (_x2, y2) = points[i + 1];
            if (y1 > y0 && y1 > y2) || (y1 < y0 && y1 < y2) {
                extrema.push(json!({"x": round6(x1), "y": round6(y1), "kind": if y1 > y0 { "maximum" } else { "minimum" }}));
            }
        }
        let y_intercept = expr.eval("x", 0.0);
        // Simpson integral over the visible range.
        let n = 1000;
        let h = (xmax - xmin) / n as f64;
        let mut sum = 0.0;
        for i in 0..=n {
            let x = xmin + h * i as f64;
            let y = expr.eval("x", x);
            if y.is_finite() {
                let w = if i == 0 || i == n { 1.0 } else if i % 2 == 1 { 4.0 } else { 2.0 };
                sum += w * y;
            }
        }
        let integral = sum * h / 3.0;
        let ys: Vec<f64> = points.iter().map(|(_, y)| *y).collect();
        let data_min = ys.iter().cloned().fold(f64::INFINITY, f64::min);
        let data_max = ys.iter().cloned().fold(f64::NEG_INFINITY, f64::max);
        analysis.insert("roots".into(), json!(roots.iter().map(|r| round6(*r)).collect::<Vec<_>>()));
        analysis.insert("y_intercept".into(), if y_intercept.is_finite() { json!(round6(y_intercept)) } else { Value::Null });
        analysis.insert("extrema".into(), json!(extrema));
        analysis.insert("integral".into(), if integral.is_finite() { json!(round6(integral)) } else { Value::Null });
        analysis.insert("y_min".into(), if data_min.is_finite() { json!(round6(data_min)) } else { Value::Null });
        analysis.insert("y_max".into(), if data_max.is_finite() { json!(round6(data_max)) } else { Value::Null });
        let expression_text = cas::to_plain(&expr);
        equations_meta.push(json!({
            "source": raw, "kind": "explicit", "label": label, "normalized": expression_text,
            "expressions": {"y": expression_text},
            "variables": expr.free_symbols(),
        }));
        curves.push((points, label, raw.clone()));
    }

    let (ymin, ymax) = match (ymin_opt.take(), ymax_opt.take()) {
        (Some(a), Some(b)) if b > a => (a, b),
        _ => {
            let mut lo = f64::INFINITY;
            let mut hi = f64::NEG_INFINITY;
            for (points, _, _) in &curves {
                for (_, y) in points {
                    lo = lo.min(*y);
                    hi = hi.max(*y);
                }
            }
            if !lo.is_finite() || !hi.is_finite() {
                (-8.0, 8.0)
            } else if (hi - lo).abs() < 1e-9 {
                (lo - 1.0, hi + 1.0)
            } else {
                let pad = (hi - lo) * 0.08;
                (lo - pad, hi + pad)
            }
        }
    };

    let left = 56.0;
    let right = 18.0;
    let top = 18.0;
    let bottom = 42.0;
    let plot_w = width - left - right;
    let plot_h = height - top - bottom;
    let sx = |x: f64| left + (x - xmin) / (xmax - xmin) * plot_w;
    let sy = |y: f64| top + (ymax - y) / (ymax - ymin) * plot_h;

    let mut svg = String::new();
    svg.push_str("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n");
    svg.push_str(&format!(
        "<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"{width}\" height=\"{height}\" viewBox=\"0 0 {width} {height}\" role=\"img\" aria-labelledby=\"eqgraph-title eqgraph-desc\">\n"
    ));
    let first_label = curves.first().map(|(_, l, _)| l.clone()).unwrap_or_else(|| raw_list[0].clone());
    svg.push_str(&format!("<title id=\"eqgraph-title\">Function graph</title>\n"));
    svg.push_str(&format!(
        "<desc id=\"eqgraph-desc\">Graph of {} on x in [{}, {}], y in [{}, {}]</desc>\n",
        escape_xml(&first_label),
        fmt_axis(xmin),
        fmt_axis(xmax),
        fmt_axis(ymin),
        fmt_axis(ymax)
    ));
    let metadata = json!({
        "equations": equations_meta,
        "formats": ["svg"],
        "viewport": {"xmin": xmin, "xmax": xmax, "ymin": ymin, "ymax": ymax, "width": width, "height": height},
    });
    svg.push_str(&format!("<metadata id=\"eqgraph-metadata\">{}</metadata>\n", escape_xml(&metadata.to_string())));
    svg.push_str(&format!("<rect x=\"0\" y=\"0\" width=\"{width}\" height=\"{height}\" fill=\"{bg}\"/>\n"));
    // Grid lines and ticks.
    svg.push_str("<g stroke=\"#d1d5db\" stroke-width=\"0.5\" opacity=\"0.6\">\n");
    for k in 0..=10 {
        let x = xmin + (xmax - xmin) * k as f64 / 10.0;
        svg.push_str(&format!("<line x1=\"{:.2}\" y1=\"{:.2}\" x2=\"{:.2}\" y2=\"{:.2}\" stroke=\"{grid_color}\"/>\n", sx(x), top, sx(x), top + plot_h));
        let y = ymin + (ymax - ymin) * k as f64 / 10.0;
        svg.push_str(&format!("<line x1=\"{:.2}\" y1=\"{:.2}\" x2=\"{:.2}\" y2=\"{:.2}\" stroke=\"{grid_color}\"/>\n", left, sy(y), left + plot_w, sy(y)));
    }
    svg.push_str("</g>\n");
    // Axes.
    if ymin <= 0.0 && ymax >= 0.0 {
        svg.push_str(&format!("<line x1=\"{left}\" y1=\"{:.2}\" x2=\"{:.2}\" y2=\"{:.2}\" stroke=\"{fg}\" stroke-width=\"1.2\"/>\n", sy(0.0), left + plot_w, sy(0.0)));
    }
    if xmin <= 0.0 && xmax >= 0.0 {
        svg.push_str(&format!("<line x1=\"{:.2}\" y1=\"{top}\" x2=\"{:.2}\" y2=\"{:.2}\" stroke=\"{fg}\" stroke-width=\"1.2\"/>\n", sx(0.0), sx(0.0), top + plot_h));
    }
    // Tick labels.
    svg.push_str(&format!("<g font-family=\"system-ui, sans-serif\" font-size=\"11\" fill=\"{fg}\">\n"));
    for k in 0..=10 {
        let x = xmin + (xmax - xmin) * k as f64 / 10.0;
        svg.push_str(&format!("<text x=\"{:.2}\" y=\"{:.2}\" text-anchor=\"middle\">{}</text>\n", sx(x), top + plot_h + 16.0, fmt_axis(x)));
        let y = ymin + (ymax - ymin) * k as f64 / 10.0;
        svg.push_str(&format!("<text x=\"{:.2}\" y=\"{:.2}\" text-anchor=\"end\">{}</text>\n", left - 6.0, sy(y) + 4.0, fmt_axis(y)));
    }
    svg.push_str("</g>\n");
    // Curves.
    for (idx, (points, label, _)) in curves.iter().enumerate() {
        let color = if idx == 0 { curve_color.to_string() } else { format!("hsl({}, 70%, 45%)", (idx * 67) % 360) };
        let mut path = String::new();
        let mut pen_up = true;
        for (x, y) in points {
            let px = sx(*x);
            let py = sy(y.clamp(ymin - (ymax - ymin), ymax + (ymax - ymin)));
            if !px.is_finite() || !py.is_finite() || py.abs() > 1e6 {
                pen_up = true;
                continue;
            }
            if pen_up {
                path.push_str(&format!("M{px:.2} {py:.2}"));
                pen_up = false;
            } else {
                path.push_str(&format!("L{px:.2} {py:.2}"));
            }
        }
        svg.push_str(&format!(
            "<path d=\"{path}\" fill=\"none\" stroke=\"{color}\" stroke-width=\"2\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><title>{}</title></path>\n",
            escape_xml(label)
        ));
    }
    // Implicit curves drawn with a coarse marching-squares segment pass.
    for (idx, f) in implicit_fns.iter().enumerate() {
        let color = format!("hsl({}, 70%, 45%)", ((idx + 1) * 67) % 360);
        let nx = 90;
        let ny = 68;
        let mut path = String::new();
        for iy in 0..ny {
            for ix in 0..nx {
                let x0 = xmin + (xmax - xmin) * ix as f64 / nx as f64;
                let x1 = xmin + (xmax - xmin) * (ix + 1) as f64 / nx as f64;
                let y0 = ymin + (ymax - ymin) * iy as f64 / ny as f64;
                let y1 = ymin + (ymax - ymin) * (iy + 1) as f64 / ny as f64;
                let eval = |x: f64, y: f64| f.eval_multi(&[("x".to_string(), x), ("y".to_string(), y)]);
                let v00 = eval(x0, y0);
                let v10 = eval(x1, y0);
                let v01 = eval(x0, y1);
                let v11 = eval(x1, y1);
                let mut pts: Vec<(f64, f64)> = Vec::new();
                if v00 * v10 < 0.0 {
                    let t = v00 / (v00 - v10);
                    pts.push((x0 + t * (x1 - x0), y0));
                }
                if v10 * v11 < 0.0 {
                    let t = v10 / (v10 - v11);
                    pts.push((x1, y0 + t * (y1 - y0)));
                }
                if v11 * v01 < 0.0 {
                    let t = v11 / (v11 - v01);
                    pts.push((x1 - t * (x1 - x0), y1));
                }
                if v01 * v00 < 0.0 {
                    let t = v01 / (v01 - v00);
                    pts.push((x0, y1 - t * (y1 - y0)));
                }
                if pts.len() >= 2 {
                    path.push_str(&format!("M{:.2} {:.2}L{:.2} {:.2}", sx(pts[0].0), sy(pts[0].1), sx(pts[1].0), sy(pts[1].1)));
                }
            }
        }
        if !path.is_empty() {
            svg.push_str(&format!("<path d=\"{path}\" fill=\"none\" stroke=\"{color}\" stroke-width=\"1.8\"/>\n"));
        }
    }
    svg.push_str("</svg>\n");

    let summary = format!(
        "Graph of {} on x in [{}, {}], y in [{}, {}]",
        first_label,
        fmt_axis(xmin),
        fmt_axis(xmax),
        fmt_axis(ymin),
        fmt_axis(ymax)
    );
    let mut map = Map::new();
    map.insert("svg".into(), json!(svg));
    map.insert("metadata".into(), metadata);
    map.insert("viewport".into(), json!({"xmin": xmin, "xmax": xmax, "ymin": ymin, "ymax": ymax, "width": width, "height": height}));
    map.insert("analysis".into(), Value::Object(analysis));
    map.insert("equations".into(), json!(equations_meta));
    map.insert("width".into(), json!(width));
    map.insert("height".into(), json!(height));
    map.insert("formats".into(), json!(["svg"]));
    map.insert("summary".into(), json!(summary));
    map.insert("ok".into(), json!(true));
    map.insert("tool".into(), json!("graph_equation"));
    Ok(Value::Object(map))
}

fn round6(v: f64) -> f64 {
    (v * 1e6).round() / 1e6
}

fn fmt_axis(v: f64) -> String {
    let rounded = (v * 1e6).round() / 1e6;
    if (rounded - rounded.round()).abs() < 1e-9 {
        format!("{}", rounded.round() as i64)
    } else {
        format!("{rounded}")
    }
}
