//! Exact matrix operations over the rationals.

use crate::engine::ToolError;
use crate::native::rat::Rat;
use crate::tools::arg_str;
use serde_json::{json, Map, Value};

type Matrix = Vec<Vec<Rat>>;

fn parse_rat(value: &Value) -> Option<Rat> {
    match value {
        Value::Number(n) => Rat::parse_decimal(&n.to_string()),
        Value::String(s) => {
            let t = s.trim();
            if let Some((a, b)) = t.split_once('/') {
                let num = a.trim().parse::<i128>().ok()?;
                let den = b.trim().parse::<i128>().ok()?;
                if den == 0 {
                    return None;
                }
                Some(Rat::new(num, den))
            } else {
                Rat::parse_decimal(t)
            }
        }
        _ => None,
    }
}

fn parse_matrix(value: &Value) -> Result<Matrix, ToolError> {
    let data: Value = match value {
        Value::String(s) => serde_json::from_str(s).map_err(|_| ToolError::new("parse_error", "Matrix string is not valid JSON"))?,
        other => other.clone(),
    };
    let rows = data.as_array().ok_or_else(|| ToolError::invalid("Matrix must be a 2D array"))?;
    if rows.is_empty() {
        return Err(ToolError::invalid("Matrix is empty"));
    }
    let mut out: Matrix = Vec::new();
    let mut width: Option<usize> = None;
    for row in rows {
        let cells = row.as_array().ok_or_else(|| ToolError::invalid("Matrix rows must be arrays"))?;
        let mut parsed = Vec::new();
        for cell in cells {
            parsed.push(parse_rat(cell).ok_or_else(|| ToolError::invalid("Matrix entries must be numbers or fractions"))?);
        }
        if let Some(w) = width {
            if parsed.len() != w {
                return Err(ToolError::invalid("Matrix rows have different lengths"));
            }
        } else {
            width = Some(parsed.len());
        }
        out.push(parsed);
    }
    Ok(out)
}

fn fmt_rat(r: Rat) -> String {
    if r.d == 1 {
        r.n.to_string()
    } else {
        format!("{}/{}", r.n, r.d)
    }
}

fn latex_rat(r: Rat) -> String {
    if r.d == 1 {
        r.n.to_string()
    } else if r.n < 0 {
        format!("- \\frac{{{}}}{{{}}}", -r.n, r.d)
    } else {
        format!("\\frac{{{}}}{{{}}}", r.n, r.d)
    }
}

fn matrix_json(m: &Matrix) -> Value {
    Value::Array(m.iter().map(|row| Value::Array(row.iter().map(|v| json!(fmt_rat(*v))).collect())).collect())
}

fn matrix_latex(m: &Matrix) -> String {
    let rows: Vec<String> = m
        .iter()
        .map(|row| row.iter().map(|v| latex_rat(*v)).collect::<Vec<_>>().join(" & "))
        .collect();
    format!("\\begin{{pmatrix}} {} \\end{{pmatrix}}", rows.join(" \\\\ "))
}

fn dims(m: &Matrix) -> (usize, usize) {
    (m.len(), m.first().map(|r| r.len()).unwrap_or(0))
}

fn identity(n: usize) -> Matrix {
    (0..n)
        .map(|i| (0..n).map(|j| if i == j { Rat::one() } else { Rat::zero() }).collect())
        .collect()
}

fn transpose(a: &Matrix) -> Matrix {
    let (r, c) = dims(a);
    (0..c).map(|j| (0..r).map(|i| a[i][j]).collect()).collect()
}

fn multiply(a: &Matrix, b: &Matrix) -> Result<Matrix, ToolError> {
    let (ar, ac) = dims(a);
    let (br, bc) = dims(b);
    if ac != br {
        return Err(ToolError::invalid(format!("Cannot multiply {ar}×{ac} by {br}×{bc}")));
    }
    let mut out = vec![vec![Rat::zero(); bc]; ar];
    for i in 0..ar {
        for j in 0..bc {
            let mut sum = Rat::zero();
            for k in 0..ac {
                sum = sum.add(a[i][k].mul(b[k][j]));
            }
            out[i][j] = sum;
        }
    }
    Ok(out)
}

fn determinant(a: &Matrix) -> Result<Rat, ToolError> {
    let (n, m) = dims(a);
    if n != m {
        return Err(ToolError::invalid("Determinant needs a square matrix"));
    }
    let mut mat = a.clone();
    let mut det = Rat::one();
    for col in 0..n {
        let mut pivot = None;
        for r in col..n {
            if !mat[r][col].is_zero() {
                pivot = Some(r);
                break;
            }
        }
        let Some(p) = pivot else { return Ok(Rat::zero()) };
        if p != col {
            mat.swap(p, col);
            det = det.neg();
        }
        let pv = mat[col][col];
        det = det.mul(pv);
        for r in (col + 1)..n {
            if mat[r][col].is_zero() {
                continue;
            }
            let factor = mat[r][col].div(pv).unwrap();
            for c in col..n {
                mat[r][c] = mat[r][c].sub(factor.mul(mat[col][c]));
            }
        }
    }
    Ok(det)
}

fn rref(a: &Matrix) -> (Matrix, Vec<usize>) {
    let (rows, cols) = dims(a);
    let mut mat = a.clone();
    let mut pivots = Vec::new();
    let mut row = 0;
    for col in 0..cols {
        if row >= rows {
            break;
        }
        let mut pivot = None;
        for r in row..rows {
            if !mat[r][col].is_zero() {
                pivot = Some(r);
                break;
            }
        }
        let Some(p) = pivot else { continue };
        mat.swap(row, p);
        let pv = mat[row][col];
        for c in 0..cols {
            mat[row][c] = mat[row][c].div(pv).unwrap();
        }
        for r in 0..rows {
            if r != row && !mat[r][col].is_zero() {
                let factor = mat[r][col];
                for c in 0..cols {
                    mat[r][c] = mat[r][c].sub(factor.mul(mat[row][c]));
                }
            }
        }
        pivots.push(col);
        row += 1;
    }
    (mat, pivots)
}

fn inverse(a: &Matrix) -> Result<Matrix, ToolError> {
    let (n, m) = dims(a);
    if n != m {
        return Err(ToolError::invalid("Inverse needs a square matrix"));
    }
    let mut aug: Matrix = Vec::new();
    for i in 0..n {
        let mut row = a[i].clone();
        row.extend((0..n).map(|j| if i == j { Rat::one() } else { Rat::zero() }));
        aug.push(row);
    }
    let (r, pivots) = rref(&aug);
    if pivots.len() < n || pivots.iter().take(n).any(|p| *p >= n) {
        return Err(ToolError::new("singular_matrix", "Matrix is singular and has no inverse"));
    }
    Ok(r.into_iter().map(|row| row[n..].to_vec()).collect())
}

fn adjugate(a: &Matrix) -> Result<Matrix, ToolError> {
    let (n, m) = dims(a);
    if n != m {
        return Err(ToolError::invalid("Adjugate needs a square matrix"));
    }
    if n == 1 {
        return Ok(vec![vec![Rat::one()]]);
    }
    let mut cof = vec![vec![Rat::zero(); n]; n];
    for i in 0..n {
        for j in 0..n {
            let minor: Matrix = (0..n)
                .filter(|r| *r != i)
                .map(|r| (0..n).filter(|c| *c != j).map(|c| a[r][c]).collect())
                .collect();
            let sign = if (i + j) % 2 == 0 { 1 } else { -1 };
            let d = determinant(&minor)?;
            cof[i][j] = if sign < 0 { d.neg() } else { d };
        }
    }
    Ok(transpose(&cof))
}

fn charpoly_coeffs(a: &Matrix) -> Result<Vec<Rat>, ToolError> {
    // Faddeev–LeVerrier: returns [c_n, ..., c_1, 1] (low to high powers of lambda).
    let (n, m) = dims(a);
    if n != m {
        return Err(ToolError::invalid("Characteristic polynomial needs a square matrix"));
    }
    let mut coeffs_high: Vec<Rat> = vec![Rat::one()]; // c_0 = 1 (leading)
    let mut b = identity(n);
    for k in 1..=n {
        let ab = multiply(a, &b)?;
        let tr = (0..n).fold(Rat::zero(), |acc, i| acc.add(ab[i][i]));
        let ck = tr.neg().div(Rat::int(k as i128)).unwrap();
        coeffs_high.push(ck);
        let mut bk = ab;
        for i in 0..n {
            bk[i][i] = bk[i][i].add(ck);
        }
        b = bk;
    }
    // coeffs_high = [1, c1, ..., cn] for lambda^n + c1 lambda^(n-1) + ... + cn
    let mut low: Vec<Rat> = coeffs_high[1..].iter().rev().cloned().collect();
    low.push(Rat::one());
    Ok(low)
}

fn poly_expr_plain(coeffs: &[Rat]) -> String {
    let mut parts: Vec<String> = Vec::new();
    let deg = coeffs.len() - 1;
    for (i, c) in coeffs.iter().enumerate().rev() {
        if c.is_zero() {
            continue;
        }
        let power = i;
        let (sign, abs) = if c.n < 0 { ("-", Rat { n: -c.n, d: c.d }) } else { ("+", *c) };
        let term = match power {
            0 => fmt_rat(abs),
            1 => {
                if abs == Rat::one() { "lambda".into() } else { format!("{}*lambda", fmt_rat(abs)) }
            }
            _ => {
                if abs == Rat::one() { format!("lambda**{power}") } else { format!("{}*lambda**{power}", fmt_rat(abs)) }
            }
        };
        if parts.is_empty() {
            if sign == "-" {
                parts.push(format!("-{term}"));
            } else {
                parts.push(term);
            }
        } else if sign == "-" {
            parts.push(format!("- {term}"));
        } else {
            parts.push(format!("+ {term}"));
        }
    }
    let _ = deg;
    if parts.is_empty() { "0".into() } else { parts.join(" ") }
}

fn poly_expr_latex(coeffs: &[Rat]) -> String {
    let mut parts: Vec<String> = Vec::new();
    for (i, c) in coeffs.iter().enumerate().rev() {
        if c.is_zero() {
            continue;
        }
        let (sign, abs) = if c.n < 0 { ("-", Rat { n: -c.n, d: c.d }) } else { ("+", *c) };
        let coeff_text = if abs == Rat::one() && i > 0 {
            String::new()
        } else if abs.d == 1 {
            format!("{} ", abs.n)
        } else {
            format!("\\frac{{{}}}{{{}}} ", abs.n, abs.d)
        };
        let term = match i {
            0 => format!("{coeff_text}{}", if coeff_text.is_empty() { "1" } else { "" }).trim().to_string(),
            1 => format!("{coeff_text}\\lambda"),
            _ => format!("{coeff_text}\\lambda^{{{i}}}"),
        };
        if parts.is_empty() {
            if sign == "-" {
                parts.push(format!("- {term}"));
            } else {
                parts.push(term);
            }
        } else if sign == "-" {
            parts.push(format!("- {term}"));
        } else {
            parts.push(format!("+ {term}"));
        }
    }
    if parts.is_empty() { "0".into() } else { parts.join(" ") }
}

fn eval_poly(coeffs: &[Rat], x: Rat) -> Rat {
    let mut acc = Rat::zero();
    for c in coeffs.iter().rev() {
        acc = acc.mul(x).add(*c);
    }
    acc
}

fn rational_roots(coeffs: &[Rat]) -> Vec<Rat> {
    // Clear denominators.
    fn gcd(mut a: i128, mut b: i128) -> i128 {
        a = a.abs();
        b = b.abs();
        while b != 0 {
            let t = a % b;
            a = b;
            b = t;
        }
        if a == 0 { 1 } else { a }
    }
    let mut clear = 1i128;
    for c in coeffs {
        clear = clear / gcd(clear, c.d) * c.d;
    }
    let ints: Vec<i128> = coeffs.iter().map(|c| c.n * (clear / c.d)).collect();
    let mut roots = Vec::new();
    let constant = ints.first().copied().unwrap_or(0);
    let lead = *ints.last().unwrap_or(&1);
    if constant == 0 {
        roots.push(Rat::zero());
    }
    let divisors = |n: i128| -> Vec<i128> {
        let n = n.abs();
        if n == 0 || n > 5000 {
            return Vec::new();
        }
        (1..=n).filter(|d| n % d == 0).collect()
    };
    for p in divisors(constant) {
        for q in divisors(lead) {
            for sign in [1i128, -1] {
                let r = Rat::new(sign * p, q);
                if eval_poly(coeffs, r).is_zero() && !roots.contains(&r) {
                    roots.push(r);
                }
            }
        }
    }
    roots
}

fn poly_div_linear(coeffs: &[Rat], root: Rat) -> Option<Vec<Rat>> {
    let n = coeffs.len();
    if n < 2 {
        return None;
    }
    let mut out = vec![Rat::zero(); n - 1];
    let mut carry = Rat::zero();
    for i in (1..n).rev() {
        carry = coeffs[i].add(carry.mul(root));
        out[i - 1] = carry;
    }
    let remainder = coeffs[0].add(carry.mul(root));
    if remainder.is_zero() { Some(out) } else { None }
}

fn eigenvalues(a: &Matrix) -> Result<Vec<(String, String, i64)>, ToolError> {
    let (n, m) = dims(a);
    if n != m {
        return Err(ToolError::invalid("Eigenvalues need a square matrix"));
    }
    let coeffs = charpoly_coeffs(a)?;
    let mut roots: Vec<Rat> = Vec::new();
    let mut remaining = coeffs.clone();
    loop {
        if remaining.len() <= 1 {
            break;
        }
        let r = rational_roots(&remaining);
        let mut found = false;
        for root in r {
            if let Some(q) = poly_div_linear(&remaining, root) {
                roots.push(root);
                remaining = q;
                found = true;
                break;
            }
        }
        if !found {
            break;
        }
    }
    if remaining.len() <= 1 {
        // All roots rational: count multiplicities.
        let mut counts: Vec<(Rat, i64)> = Vec::new();
        for r in roots {
            if let Some(entry) = counts.iter_mut().find(|(v, _)| *v == r) {
                entry.1 += 1;
            } else {
                counts.push((r, 1));
            }
        }
        counts.sort_by(|a, b| a.0.to_f64().partial_cmp(&b.0.to_f64()).unwrap_or(std::cmp::Ordering::Equal));
        return Ok(counts.into_iter().map(|(r, c)| (fmt_rat(r), latex_rat(r), c)).collect());
    }
    if n == 2 {
        let tr = a[0][0].add(a[1][1]);
        let det = a[0][0].mul(a[1][1]).sub(a[0][1].mul(a[1][0]));
        let disc = tr.mul(tr).sub(Rat::int(4).mul(det));
        if disc.n < 0 {
            let re = tr.to_f64() / 2.0;
            let im = (-disc.to_f64()).sqrt() / 2.0;
            let im_text = if (im - 1.0).abs() < 1e-9 { "i".to_string() } else { format!("{}i", trim_f(im)) };
            let (a, b) = if re.abs() < 1e-9 {
                (im_text.clone(), format!("-{im_text}"))
            } else {
                (format!("{} + {im_text}", trim_f(re)), format!("{} - {im_text}", trim_f(re)))
            };
            return Ok(vec![(a.clone(), a, 1), (b.clone(), b, 1)]);
        }
        let sq = (disc.to_f64()).sqrt();
        let r1 = (tr.to_f64() + sq) / 2.0;
        let r2 = (tr.to_f64() - sq) / 2.0;
        return Ok(vec![
            (trim_f(r1), trim_f(r1), 1),
            (trim_f(r2), trim_f(r2), 1),
        ]);
    }
    // Numeric Durand–Kerner for the remaining factor.
    let leading = *remaining.last().unwrap_or(&Rat::one());
    let monic: Vec<f64> = remaining.iter().map(|c| c.to_f64() / leading.to_f64()).collect();
    let degree = monic.len() - 1;
    let f = |z: (f64, f64)| -> (f64, f64) {
        let mut acc = (0.0, 0.0);
        for c in monic.iter().rev() {
            // acc = acc * z + c
            acc = (acc.0 * z.0 - acc.1 * z.1 + c, acc.0 * z.1 + acc.1 * z.0);
        }
        acc
    };
    let mut zs: Vec<(f64, f64)> = (0..degree)
        .map(|k| {
            let angle = 2.0 * std::f64::consts::PI * k as f64 / degree as f64 + 0.4;
            (1.5 * angle.cos(), 1.5 * angle.sin())
        })
        .collect();
    for _ in 0..500 {
        for i in 0..degree {
            let mut num = f(zs[i]);
            let mut den = (1.0, 0.0);
            for j in 0..degree {
                if i == j {
                    continue;
                }
                let d = (zs[i].0 - zs[j].0, zs[i].1 - zs[j].1);
                den = (den.0 * d.0 - den.1 * d.1, den.0 * d.1 + den.1 * d.0);
            }
            let denom = den.0 * den.0 + den.1 * den.1;
            if denom.abs() < 1e-18 {
                continue;
            }
            let q = ((num.0 * den.0 + num.1 * den.1) / denom, (num.1 * den.0 - num.0 * den.1) / denom);
            zs[i] = (zs[i].0 - q.0, zs[i].1 - q.1);
            let _ = &mut num;
        }
    }
    let mut out: Vec<(String, String, i64)> = Vec::new();
    for (re, im) in zs {
        let re = if re.abs() < 1e-7 { 0.0 } else { re };
        let im = if im.abs() < 1e-7 { 0.0 } else { im };
        let text = if im == 0.0 {
            trim_f(re)
        } else if im > 0.0 {
            format!("{} + {}i", trim_f(re), trim_f(im))
        } else {
            format!("{} - {}i", trim_f(re), trim_f(-im))
        };
        if let Some(entry) = out.iter_mut().find(|(v, _, _)| *v == text) {
            entry.2 += 1;
        } else {
            out.push((text.clone(), text, 1));
        }
    }
    Ok(out)
}

fn trim_f(v: f64) -> String {
    crate::tools::fmt_sig(v, 8)
}

fn nullspace(a: &Matrix) -> Result<Vec<Vec<Rat>>, ToolError> {
    let (_, cols) = dims(a);
    let (r, pivots) = rref(a);
    let free: Vec<usize> = (0..cols).filter(|c| !pivots.contains(c)).collect();
    let mut basis = Vec::new();
    for f in free {
        let mut v = vec![Rat::zero(); cols];
        v[f] = Rat::one();
        for (row, p) in pivots.iter().enumerate() {
            v[*p] = r[row][f].neg();
        }
        basis.push(v);
    }
    Ok(basis)
}

fn vector_from_value(value: &Value) -> Result<Vec<Rat>, ToolError> {
    let arr = value.as_array().ok_or_else(|| ToolError::invalid("Vector must be an array"))?;
    let mut out = Vec::new();
    for item in arr {
        if let Some(inner) = item.as_array() {
            if inner.len() == 1 {
                out.push(parse_rat(&inner[0]).ok_or_else(|| ToolError::invalid("Invalid entry in b"))?);
                continue;
            }
            return Err(ToolError::invalid("b must be a vector"));
        }
        out.push(parse_rat(item).ok_or_else(|| ToolError::invalid("Invalid entry in b"))?);
    }
    Ok(out)
}

#[allow(unused_assignments)]
pub fn matrix_operations(args: &Value) -> Result<Value, ToolError> {
    let op = arg_str(args, &["operation", "op"]).ok_or_else(|| ToolError::invalid("'operation' is required"))?.to_ascii_lowercase();
    let matrix_value = args.get("matrix").or_else(|| args.get("a")).ok_or_else(|| ToolError::invalid("'matrix' is required"))?;
    let a = parse_matrix(matrix_value)?;
    let (rows, cols) = dims(&a);
    let mut map = Map::new();
    map.insert("operation".into(), json!(op));
    map.insert("matrix_latex".into(), json!(matrix_latex(&a)));
    map.insert("dimensions".into(), json!([rows, cols]));
    let mut scalar: Option<String> = None;
    let mut result_matrix: Option<Matrix> = None;
    let mut result_other: Option<Value> = None;
    let mut rule = String::new();
    let mut detail = String::new();
    match op.as_str() {
        "determinant" | "det" => {
            if rows != cols {
                return Err(ToolError::invalid("Determinant needs a square matrix"));
            }
            let d = determinant(&a)?;
            scalar = Some(fmt_rat(d));
            rule = "Determinant".into();
            detail = format!("Evaluate det(A) for a {rows}×{cols} matrix.");
            map.insert("determinant".into(), json!(fmt_rat(d)));
        }
        "inverse" | "inv" => {
            let inv = inverse(&a)?;
            scalar = Some(fmt_rat(determinant(&a)?));
            map.insert("determinant".into(), json!(fmt_rat(determinant(&a)?)));
            result_matrix = Some(inv);
            rule = "Inverse".into();
            detail = "Gauss–Jordan elimination on [A | I].".into();
        }
        "transpose" | "t" => {
            result_matrix = Some(transpose(&a));
            rule = "Transpose".into();
            detail = "Swap rows and columns.".into();
        }
        "rank" => {
            let (_, pivots) = rref(&a);
            let r = pivots.len();
            scalar = Some(r.to_string());
            map.insert("rank".into(), json!(r));
            rule = "Rank".into();
            detail = "Count the pivots in the reduced row echelon form.".into();
        }
        "rref" | "reduced_row_echelon" => {
            let (r, _) = rref(&a);
            result_matrix = Some(r);
            rule = "Reduced row echelon form".into();
            detail = "Apply elementary row operations until every pivot is 1 and its column is cleared.".into();
        }
        "trace" => {
            if rows != cols {
                return Err(ToolError::invalid("Trace needs a square matrix"));
            }
            let tr = (0..rows).fold(Rat::zero(), |acc, i| acc.add(a[i][i]));
            scalar = Some(fmt_rat(tr));
            map.insert("trace".into(), json!(fmt_rat(tr)));
            rule = "Trace".into();
            detail = "Sum the diagonal entries.".into();
        }
        "adjugate" | "adj" => {
            result_matrix = Some(adjugate(&a)?);
            rule = "Adjugate".into();
            detail = "Transpose of the cofactor matrix.".into();
        }
        "multiply" | "mul" => {
            let b_value = args.get("b").or_else(|| args.get("matrix_b")).ok_or_else(|| ToolError::invalid("multiply needs 'b'"))?;
            let b = parse_matrix(b_value)?;
            let p = multiply(&a, &b)?;
            result_matrix = Some(p);
            rule = "Matrix product".into();
            detail = "Multiply rows of A by columns of B.".into();
        }
        "add" | "subtract" | "sub" => {
            let b_value = args.get("b").or_else(|| args.get("matrix_b")).ok_or_else(|| ToolError::invalid("add/subtract need 'b'"))?;
            let b = parse_matrix(b_value)?;
            if dims(&b) != (rows, cols) {
                return Err(ToolError::invalid("Matrices must have the same dimensions"));
            }
            let mut out = vec![vec![Rat::zero(); cols]; rows];
            for i in 0..rows {
                for j in 0..cols {
                    out[i][j] = if op == "add" { a[i][j].add(b[i][j]) } else { a[i][j].sub(b[i][j]) };
                }
            }
            result_matrix = Some(out);
            rule = if op == "add" { "Matrix sum".into() } else { "Matrix difference".into() };
            detail = "Combine entries element by element.".into();
        }
        "charpoly" | "characteristic_polynomial" => {
            let coeffs = charpoly_coeffs(&a)?;
            let plain = poly_expr_plain(&coeffs);
            let latex = poly_expr_latex(&coeffs);
            result_other = Some(json!(plain));
            map.insert("result_latex".into(), json!(latex));
            rule = "Characteristic polynomial".into();
            detail = "det(λI − A) from the Faddeev–LeVerrier algorithm.".into();
        }
        "eigenvalues" | "eigen" => {
            let eig = eigenvalues(&a)?;
            let list: Vec<Value> = eig.iter().map(|(v, l, m)| json!({"value": v, "latex": l, "multiplicity": m})).collect();
            let values: Vec<String> = eig.iter().map(|(v, _, _)| v.clone()).collect();
            let latex = eig.iter().map(|(_, l, _)| l.clone()).collect::<Vec<_>>().join(", ");
            map.insert("result".into(), json!(list));
            map.insert("result_latex".into(), json!(latex));
            map.insert("scalar".into(), json!(values));
            map.insert("value".into(), json!(values));
            map.insert("summary".into(), json!(format!("Eigenvalues: {}", values.join(", "))));
            map.insert("ok".into(), json!(true));
            map.insert("tool".into(), json!("matrix_operations"));
            return Ok(Value::Object(map));
        }
        "solve" | "linear_solve" => {
            let b_value = args.get("b").or_else(|| args.get("rhs")).ok_or_else(|| ToolError::invalid("solve needs 'b'"))?;
            let b = vector_from_value(b_value)?;
            if b.len() != rows {
                return Err(ToolError::invalid("b must have one entry per row of A"));
            }
            let mut aug: Matrix = a.clone();
            for (i, v) in b.iter().enumerate() {
                aug[i].push(*v);
            }
            let (r, pivots) = rref(&aug);
            if pivots.contains(&cols) || pivots.iter().any(|p| *p >= cols) {
                return Err(ToolError::new("no_solution", "The system has no solution"));
            }
            if pivots.len() < cols {
                return Err(ToolError::new("no_solution", "The system has infinitely many solutions"));
            }
            let mut sol: Matrix = Vec::new();
            for i in 0..cols {
                sol.push(vec![r[i][cols]]);
            }
            result_matrix = Some(sol);
            rule = "Solve A x = b".into();
            detail = "Gauss–Jordan elimination on the augmented matrix.".into();
        }
        "nullspace" | "kernel" => {
            let basis = nullspace(&a)?;
            let rows_json: Vec<Value> = basis.iter().map(|v| Value::Array(v.iter().map(|x| json!(fmt_rat(*x))).collect())).collect();
            map.insert("result".into(), json!(rows_json));
            map.insert("nullity".into(), json!(basis.len()));
            map.insert("result_latex".into(), Value::Null);
            map.insert("summary".into(), json!(format!("Nullspace dimension: {}", basis.len())));
            map.insert("ok".into(), json!(true));
            map.insert("tool".into(), json!("matrix_operations"));
            return Ok(Value::Object(map));
        }
        "power" | "pow" => {
            let exp = crate::tools::arg_i64(args, &["exponent", "power", "n"]).ok_or_else(|| ToolError::invalid("power needs 'exponent'"))?;
            if rows != cols {
                return Err(ToolError::invalid("Matrix power needs a square matrix"));
            }
            let base = if exp < 0 { inverse(&a)? } else { a.clone() };
            let mut acc = identity(rows);
            for _ in 0..exp.abs() {
                acc = multiply(&acc, &base)?;
            }
            result_matrix = Some(acc);
            rule = "Matrix power".into();
            detail = format!("Repeated multiplication for exponent {exp}.");
        }
        other => return Err(ToolError::invalid(format!("Unknown matrix operation: {other}"))),
    }
    let result_latex: String;
    if let Some(m) = &result_matrix {
        let (mr, mc) = dims(m);
        map.insert("result".into(), matrix_json(m));
        result_latex = matrix_latex(m);
        map.insert("result_latex".into(), json!(result_latex));
        map.insert("dimensions".into(), json!([mr, mc]));
        map.insert("summary".into(), json!(format!("{op}: {mr}×{mc} matrix")));
    } else if let Some(other) = &result_other {
        map.insert("result".into(), other.clone());
        result_latex = map.get("result_latex").and_then(Value::as_str).unwrap_or("").to_string();
        map.insert("summary".into(), json!(format!("{op}: {other}")));
    } else {
        let s = scalar.clone().unwrap_or_default();
        map.insert("result".into(), json!(s));
        result_latex = latex_rat(Rat::parse_decimal(&s).unwrap_or_else(|| Rat::int(0)));
        let latex = if s.contains('/') {
            let (a, b) = s.split_once('/').unwrap();
            format!("\\frac{{{a}}}{{{b}}}")
        } else {
            s.clone()
        };
        map.insert("result_latex".into(), json!(latex));
        map.insert("scalar".into(), json!(s));
        map.insert("value".into(), json!(s));
        map.insert("summary".into(), json!(format!("{op} = {s}")));
        let _ = result_latex;
    }
    let l = map.get("latex").cloned().unwrap_or_else(|| map.get("result_latex").cloned().unwrap_or(Value::Null));
    map.insert("latex".into(), l);
    map.insert("steps".into(), json!([{"rule": rule, "detail": detail, "latex": map.get("result_latex").cloned().unwrap_or(Value::Null)}]));
    map.insert("ok".into(), json!(true));
    map.insert("tool".into(), json!("matrix_operations"));
    Ok(Value::Object(map))
}
