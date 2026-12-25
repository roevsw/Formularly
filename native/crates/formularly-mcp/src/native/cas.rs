//! Symbolic expression core: parsing, simplification, expansion, factoring,
//! differentiation, integration, equation solving, limits and series.
//!
//! Everything works on exact rational coefficients with a small expression
//! tree; no external process or interpreter is involved.

use crate::engine::ToolError;
use crate::native::rat::Rat;

#[derive(Clone, Debug, PartialEq)]
pub enum Expr {
    Rat(Rat),
    Sym(String),
    Add(Vec<Expr>),
    Mul(Vec<Expr>),
    Pow(Box<Expr>, Box<Expr>),
    Func(String, Vec<Expr>),
}

impl Expr {
    pub fn rat(n: i128, d: i128) -> Expr {
        Expr::Rat(Rat::new(n, d))
    }

    pub fn int(n: i128) -> Expr {
        Expr::Rat(Rat::int(n))
    }

    pub fn sym(name: &str) -> Expr {
        Expr::Sym(name.to_string())
    }

    pub fn add(terms: Vec<Expr>) -> Expr {
        Expr::Add(terms)
    }

    pub fn mul(factors: Vec<Expr>) -> Expr {
        Expr::Mul(factors)
    }

    pub fn pow(base: Expr, exp: Expr) -> Expr {
        Expr::Pow(Box::new(base), Box::new(exp))
    }

    pub fn func(name: &str, args: Vec<Expr>) -> Expr {
        Expr::Func(name.to_string(), args)
    }

    pub fn as_rat(&self) -> Option<Rat> {
        match self {
            Expr::Rat(r) => Some(*r),
            _ => None,
        }
    }

    pub fn is_zero(&self) -> bool {
        matches!(self, Expr::Rat(r) if r.is_zero())
    }

    pub fn is_one(&self) -> bool {
        matches!(self, Expr::Rat(r) if r.n == 1 && r.d == 1)
    }

    pub fn depends_on(&self, var: &str) -> bool {
        match self {
            Expr::Rat(_) => false,
            Expr::Sym(s) => s == var,
            Expr::Add(items) | Expr::Mul(items) => items.iter().any(|e| e.depends_on(var)),
            Expr::Pow(b, e) => b.depends_on(var) || e.depends_on(var),
            Expr::Func(_, args) => args.iter().any(|e| e.depends_on(var)),
        }
    }

    pub fn free_symbols(&self) -> Vec<String> {
        let mut out = Vec::new();
        self.collect_symbols(&mut out);
        out.sort();
        out.dedup();
        out.retain(|s| !matches!(s.as_str(), "pi" | "e" | "inf" | "tau"));
        out
    }

    fn collect_symbols(&self, out: &mut Vec<String>) {
        match self {
            Expr::Rat(_) => {}
            Expr::Sym(s) => out.push(s.clone()),
            Expr::Add(items) | Expr::Mul(items) => items.iter().for_each(|e| e.collect_symbols(out)),
            Expr::Pow(b, e) => {
                b.collect_symbols(out);
                e.collect_symbols(out);
            }
            Expr::Func(_, args) => args.iter().for_each(|e| e.collect_symbols(out)),
        }
    }

    /// Numeric evaluation with one variable and optional extra bindings.
    pub fn eval(&self, var: &str, value: f64) -> f64 {
        match self {
            Expr::Rat(r) => r.to_f64(),
            Expr::Sym(s) => match s.as_str() {
                "pi" => std::f64::consts::PI,
                "e" => std::f64::consts::E,
                "tau" => std::f64::consts::TAU,
                "inf" => f64::INFINITY,
                name if name == var => value,
                _ => f64::NAN,
            },
            Expr::Add(items) => items.iter().map(|e| e.eval(var, value)).sum(),
            Expr::Mul(items) => items.iter().map(|e| e.eval(var, value)).product(),
            Expr::Pow(b, e) => b.eval(var, value).powf(e.eval(var, value)),
            Expr::Func(name, args) => {
                let a: Vec<f64> = args.iter().map(|e| e.eval(var, value)).collect();
                eval_func_f64(name, &a)
            }
        }
    }

    pub fn eval_multi(&self, bindings: &[(String, f64)]) -> f64 {
        match self {
            Expr::Rat(r) => r.to_f64(),
            Expr::Sym(s) => match s.as_str() {
                "pi" => std::f64::consts::PI,
                "e" => std::f64::consts::E,
                "tau" => std::f64::consts::TAU,
                "inf" => f64::INFINITY,
                name => bindings.iter().find(|(k, _)| k == name).map(|(_, v)| *v).unwrap_or(f64::NAN),
            },
            Expr::Add(items) => items.iter().map(|e| e.eval_multi(bindings)).sum(),
            Expr::Mul(items) => items.iter().map(|e| e.eval_multi(bindings)).product(),
            Expr::Pow(b, e) => b.eval_multi(bindings).powf(e.eval_multi(bindings)),
            Expr::Func(name, args) => {
                let a: Vec<f64> = args.iter().map(|e| e.eval_multi(bindings)).collect();
                eval_func_f64(name, &a)
            }
        }
    }
}

pub fn eval_func_f64(name: &str, a: &[f64]) -> f64 {
    let x = a.first().copied().unwrap_or(f64::NAN);
    match name {
        "sin" => x.sin(),
        "cos" => x.cos(),
        "tan" => x.tan(),
        "cot" => 1.0 / x.tan(),
        "sec" => 1.0 / x.cos(),
        "csc" => 1.0 / x.sin(),
        "asin" | "arcsin" => x.asin(),
        "acos" | "arccos" => x.acos(),
        "atan" | "arctan" => x.atan(),
        "atan2" => a.first().copied().unwrap_or(0.0).atan2(a.get(1).copied().unwrap_or(0.0)),
        "sinh" => x.sinh(),
        "cosh" => x.cosh(),
        "tanh" => x.tanh(),
        "asinh" => x.asinh(),
        "acosh" => x.acosh(),
        "atanh" => x.atanh(),
        "exp" => x.exp(),
        "ln" => x.ln(),
        "log" => {
            if a.len() >= 2 {
                x.ln() / a[1].ln()
            } else {
                x.log10()
            }
        }
        "log10" => x.log10(),
        "log2" => x.log2(),
        "sqrt" => x.sqrt(),
        "cbrt" => x.cbrt(),
        "root" | "nthroot" => {
            let n = a.get(1).copied().unwrap_or(2.0);
            if x < 0.0 && n.fract() == 0.0 && (n as i64) % 2 == 1 {
                -(-x).powf(1.0 / n)
            } else {
                x.powf(1.0 / n)
            }
        }
        "abs" => x.abs(),
        "floor" => x.floor(),
        "ceil" | "ceiling" => x.ceil(),
        "round" => x.round(),
        "sign" => x.signum(),
        "trunc" => x.trunc(),
        "frac" => x.fract(),
        "gamma" => gamma_fn(x),
        "erf" => erf_fn(x),
        "erfc" => 1.0 - erf_fn(x),
        "re" => x,
        "im" => 0.0,
        _ => f64::NAN,
    }
}

fn gamma_fn(x: f64) -> f64 {
    // Lanczos approximation for real arguments.
    if x < 0.5 {
        std::f64::consts::PI / ((std::f64::consts::PI * x).sin() * gamma_fn(1.0 - x))
    } else {
        let g = 7.0;
        let c = [
            0.99999999999980993,
            676.5203681218851,
            -1259.1392167224028,
            771.32342877765313,
            -176.61502916214059,
            12.507343278686905,
            -0.13857109526572012,
            9.9843695780195716e-6,
            1.5056327351493116e-7,
        ];
        let x = x - 1.0;
        let mut a = c[0];
        let t = x + g + 0.5;
        for (i, coeff) in c.iter().enumerate().skip(1) {
            a += coeff / (x + i as f64);
        }
        (2.0 * std::f64::consts::PI).sqrt() * t.powf(x + 0.5) * (-t).exp() * a
    }
}

fn erf_fn(x: f64) -> f64 {
    // Abramowitz-Stegun 7.1.26, |error| < 1.5e-7.
    let sign = if x < 0.0 { -1.0 } else { 1.0 };
    let x = x.abs();
    let t = 1.0 / (1.0 + 0.3275911 * x);
    let y = 1.0
        - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592)
            * t
            * (-x * x).exp();
    sign * y
}

// ---------------------------------------------------------------------------
// Normalisation and parsing
// ---------------------------------------------------------------------------

/// Convert LaTeX/Unicode maths into the plain expression syntax.
pub fn normalize_math_input(text: &str) -> String {
    let mut s = text.trim().to_string();
    for (open, close) in [("$$", "$$"), ("$", "$"), ("\\(", "\\)"), ("\\[", "\\]")] {
        if s.starts_with(open) && s.ends_with(close) && s.len() >= open.len() + close.len() {
            s = s[open.len()..s.len() - close.len()].trim().to_string();
        }
    }
    // Replace LaTeX commands (with brace groups) first.
    let mut out = String::new();
    let chars: Vec<char> = s.chars().collect();
    let replaced = replace_latex_commands(&chars);
    out.push_str(&replaced);
    let s = out
        .replace("**", "^")
        .replace('×', "*")
        .replace('·', "*")
        .replace('⋅', "*")
        .replace('÷', "/")
        .replace('−', "-")
        .replace('–', "-")
        .replace('—', "-")
        .replace('π', "pi")
        .replace('τ', "tau")
        .replace('∞', "inf")
        .replace('√', "sqrt")
        .replace('∛', "cbrt")
        .replace('²', "^2")
        .replace('³', "^3")
        .replace('¹', "^1")
        .replace('⁰', "^0")
        .replace('⁴', "^4")
        .replace('⁵', "^5");
    s.replace('{', "(").replace('}', ")")
}

fn read_group(chars: &[char], pos: &mut usize) -> String {
    while *pos < chars.len() && chars[*pos].is_whitespace() {
        *pos += 1;
    }
    if *pos >= chars.len() {
        return String::new();
    }
    if chars[*pos] == '{' {
        *pos += 1;
        let mut depth = 1;
        let mut out = String::new();
        while *pos < chars.len() {
            let c = chars[*pos];
            if c == '{' {
                depth += 1;
                out.push(c);
            } else if c == '}' {
                depth -= 1;
                if depth == 0 {
                    *pos += 1;
                    break;
                }
                out.push(c);
            } else {
                out.push(c);
            }
            *pos += 1;
        }
        out
    } else {
        let c = chars[*pos];
        *pos += 1;
        c.to_string()
    }
}

fn replace_latex_commands(chars: &[char]) -> String {
    let mut out = String::new();
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        if c == '\\' {
            i += 1;
            let start = i;
            while i < chars.len() && chars[i].is_ascii_alphabetic() {
                i += 1;
            }
            let cmd: String = if i > start {
                chars[start..i].iter().collect()
            } else if i < chars.len() {
                let single = chars[i].to_string();
                i += 1;
                single
            } else {
                break;
            };
            match cmd.as_str() {
                "frac" | "dfrac" | "tfrac" => {
                    let num = read_group(chars, &mut i);
                    let den = read_group(chars, &mut i);
                    let num = replace_latex_commands(&num.chars().collect::<Vec<_>>());
                    let den = replace_latex_commands(&den.chars().collect::<Vec<_>>());
                    out.push_str(&format!("(({num})/({den}))"));
                }
                "sqrt" => {
                    let mut index = String::new();
                    if i < chars.len() && chars[i] == '[' {
                        let start = i + 1;
                        while i < chars.len() && chars[i] != ']' {
                            i += 1;
                        }
                        index = chars[start..i].iter().collect();
                        if i < chars.len() {
                            i += 1;
                        }
                    }
                    let arg = read_group(chars, &mut i);
                    let arg = replace_latex_commands(&arg.chars().collect::<Vec<_>>());
                    if index.is_empty() || index == "2" {
                        out.push_str(&format!("sqrt({arg})"));
                    } else {
                        out.push_str(&format!("root({arg},{index})"));
                    }
                }
                "left" | "right" | "big" | "Big" | "bigl" | "bigr" | "Bigl" | "Bigr" => {
                    if i < chars.len() && chars[i] == '\\' {
                        // escaped delimiter such as \{ follows; keep it as a plain char
                        i += 1;
                        if i < chars.len() {
                            out.push(chars[i]);
                            i += 1;
                        }
                    } else if i < chars.len() && matches!(chars[i], '(' | ')' | '[' | ']' | '.') {
                        if chars[i] != '.' {
                            out.push(chars[i]);
                        }
                        i += 1;
                    }
                }
                "cdot" | "times" => out.push('*'),
                "div" => out.push('/'),
                "pi" => out.push_str("pi"),
                "infty" => out.push_str("inf"),
                "e" => out.push('e'),
                "ln" | "log" | "exp" | "sin" | "cos" | "tan" | "cot" | "sec" | "csc" | "arcsin" | "arccos"
                | "arctan" | "sinh" | "cosh" | "tanh" | "asinh" | "acosh" | "atanh" | "min" | "max" | "abs"
                | "gcd" | "lcm" => {
                    out.push_str(match cmd.as_str() {
                        "arcsin" => "asin",
                        "arccos" => "acos",
                        "arctan" => "atan",
                        other => other,
                    });
                }
                "lvert" | "rvert" | "vert" | "mid" => out.push('|'),
                "leq" | "le" => out.push_str("<="),
                "geq" | "ge" => out.push_str(">="),
                "neq" | "ne" => out.push_str("!="),
                "," | ";" | " " | "!" | "quad" | "qquad" | "displaystyle" => out.push(' '),
                "mathrm" | "text" | "operatorname" | "mathbf" | "mathit" => {
                    let body = read_group(chars, &mut i);
                    out.push_str(&body);
                }
                other => {
                    if other == "{" {
                        out.push('{');
                    } else if other == "}" {
                        out.push('}');
                    } else {
                        out.push_str(other);
                    }
                }
            }
            continue;
        }
        if c == '^' && i + 1 < chars.len() && chars[i + 1] == '{' {
            let mut j = i + 1;
            let body = read_group(chars, &mut j);
            out.push_str(&format!("^({})", replace_latex_commands(&body.chars().collect::<Vec<_>>())));
            i = j;
            continue;
        }
        if c == '_' && i + 1 < chars.len() && chars[i + 1] == '{' {
            let mut j = i + 1;
            let body = read_group(chars, &mut j);
            out.push('_');
            out.push_str(&body);
            i = j;
            continue;
        }
        out.push(c);
        i += 1;
    }
    out
}

#[derive(Debug, Clone, PartialEq)]
enum Tok {
    Num(String),
    Ident(String),
    Op(char),
    LParen,
    RParen,
    Comma,
    End,
}

struct Lexer {
    toks: Vec<Tok>,
    pos: usize,
}

impl Lexer {
    fn new(text: &str) -> Result<Lexer, ToolError> {
        let chars: Vec<char> = text.chars().collect();
        let mut toks = Vec::new();
        let mut i = 0;
        while i < chars.len() {
            let c = chars[i];
            if c.is_whitespace() {
                i += 1;
                continue;
            }
            if c.is_ascii_digit() || (c == '.' && i + 1 < chars.len() && chars[i + 1].is_ascii_digit()) {
                let start = i;
                while i < chars.len() && (chars[i].is_ascii_digit() || chars[i] == '.') {
                    i += 1;
                }
                if i < chars.len() && (chars[i] == 'e' || chars[i] == 'E') {
                    let mut j = i + 1;
                    if j < chars.len() && (chars[j] == '+' || chars[j] == '-') {
                        j += 1;
                    }
                    if j < chars.len() && chars[j].is_ascii_digit() {
                        i = j;
                        while i < chars.len() && chars[i].is_ascii_digit() {
                            i += 1;
                        }
                    }
                }
                toks.push(Tok::Num(chars[start..i].iter().collect()));
                continue;
            }
            if c.is_alphabetic() || c == '_' {
                let start = i;
                while i < chars.len() && (chars[i].is_alphanumeric() || chars[i] == '_') {
                    i += 1;
                }
                toks.push(Tok::Ident(chars[start..i].iter().collect()));
                continue;
            }
            match c {
                '(' | '[' => toks.push(Tok::LParen),
                ')' | ']' => toks.push(Tok::RParen),
                ',' => toks.push(Tok::Comma),
                '+' | '-' | '*' | '/' | '^' | '!' | '|' => toks.push(Tok::Op(c)),
                _ => {
                    return Err(ToolError::parse(format!("Unexpected character '{c}' in expression")));
                }
            }
            i += 1;
        }
        toks.push(Tok::End);
        Ok(Lexer { toks, pos: 0 })
    }

    fn peek(&self) -> &Tok {
        &self.toks[self.pos]
    }

    fn next(&mut self) -> Tok {
        let t = self.toks[self.pos].clone();
        if self.pos < self.toks.len() - 1 {
            self.pos += 1;
        }
        t
    }

    fn eat_op(&mut self, op: char) -> bool {
        if matches!(self.peek(), Tok::Op(c) if *c == op) {
            self.next();
            true
        } else {
            false
        }
    }
}

fn parse_ident_expr(lx: &mut Lexer, name: &str) -> Result<Expr, ToolError> {
    if matches!(lx.peek(), Tok::LParen) {
        lx.next();
        let mut args = Vec::new();
        if matches!(lx.peek(), Tok::RParen) {
            lx.next();
        } else {
            loop {
                args.push(parse_expr_tokens(lx)?);
                if matches!(lx.peek(), Tok::Comma) {
                    lx.next();
                    continue;
                }
                break;
            }
            match lx.next() {
                Tok::RParen => {}
                _ => return Err(ToolError::parse("Missing closing parenthesis")),
            }
        }
        return Ok(Expr::Func(name.to_string(), args));
    }
    match name {
        "sin" | "cos" | "tan" | "cot" | "sec" | "csc" | "exp" | "ln" | "log" | "log10" | "log2" | "sqrt"
        | "cbrt" | "abs" | "floor" | "ceil" | "sign" | "arcsin" | "arccos" | "arctan" | "sinh" | "cosh"
        | "tanh" | "asinh" | "acosh" | "atanh" | "factorial" | "gamma" => {
            let arg = parse_unary(lx)?;
            let canon = match name {
                "arcsin" => "asin",
                "arccos" => "acos",
                "arctan" => "atan",
                other => other,
            };
            Ok(Expr::Func(canon.to_string(), vec![arg]))
        }
        _ => Ok(Expr::Sym(name.to_string())),
    }
}

fn parse_primary(lx: &mut Lexer) -> Result<Expr, ToolError> {
    match lx.next() {
        Tok::Num(text) => {
            let r = Rat::parse_decimal(&text)
                .ok_or_else(|| ToolError::parse(format!("Invalid number '{text}'")))?;
            Ok(Expr::Rat(r))
        }
        Tok::Ident(name) => parse_ident_expr(lx, &name),
        Tok::LParen => {
            let inner = parse_expr_tokens(lx)?;
            match lx.next() {
                Tok::RParen => Ok(inner),
                _ => Err(ToolError::parse("Missing closing parenthesis")),
            }
        }
        Tok::Op('-') => Ok(Expr::mul(vec![Expr::int(-1), parse_unary(lx)?])),
        Tok::Op('+') => parse_unary(lx),
        Tok::Op('|') => {
            let inner = parse_expr_tokens(lx)?;
            if !lx.eat_op('|') {
                return Err(ToolError::parse("Missing closing |"));
            }
            Ok(Expr::func("abs", vec![inner]))
        }
        other => Err(ToolError::parse(format!("Unexpected token {other:?}"))),
    }
}

fn parse_postfix(lx: &mut Lexer) -> Result<Expr, ToolError> {
    let mut e = parse_primary(lx)?;
    while lx.eat_op('!') {
        e = Expr::func("factorial", vec![e]);
    }
    Ok(e)
}

fn parse_power(lx: &mut Lexer) -> Result<Expr, ToolError> {
    let base = parse_postfix(lx)?;
    if lx.eat_op('^') {
        let exp = parse_unary(lx)?;
        return Ok(Expr::pow(base, exp));
    }
    Ok(base)
}

fn parse_unary(lx: &mut Lexer) -> Result<Expr, ToolError> {
    if lx.eat_op('-') {
        return Ok(Expr::mul(vec![Expr::int(-1), parse_unary(lx)?]));
    }
    if lx.eat_op('+') {
        return parse_unary(lx);
    }
    parse_power(lx)
}

fn starts_factor(tok: &Tok) -> bool {
    matches!(tok, Tok::Num(_) | Tok::Ident(_) | Tok::LParen | Tok::Op('|'))
}

fn parse_term(lx: &mut Lexer) -> Result<Expr, ToolError> {
    let mut factors = vec![parse_unary(lx)?];
    loop {
        if lx.eat_op('*') {
            factors.push(parse_unary(lx)?);
        } else if lx.eat_op('/') {
            let rhs = parse_unary(lx)?;
            factors.push(Expr::pow(rhs, Expr::int(-1)));
        } else if starts_factor(lx.peek()) {
            factors.push(parse_unary(lx)?);
        } else {
            break;
        }
    }
    if factors.len() == 1 {
        Ok(factors.pop().unwrap())
    } else {
        Ok(Expr::Mul(factors))
    }
}

fn parse_expr_tokens(lx: &mut Lexer) -> Result<Expr, ToolError> {
    let mut terms = Vec::new();
    let mut first = parse_term(lx)?;
    loop {
        if lx.eat_op('+') {
            terms.push(first);
            first = parse_term(lx)?;
        } else if lx.eat_op('-') {
            terms.push(first);
            first = Expr::mul(vec![Expr::int(-1), parse_term(lx)?]);
        } else {
            break;
        }
    }
    terms.push(first);
    if terms.len() == 1 {
        Ok(terms.pop().unwrap())
    } else {
        Ok(Expr::Add(terms))
    }
}

/// Parse a plain or LaTeX-style expression.
pub fn parse_expr(text: &str) -> Result<Expr, ToolError> {
    let normalized = normalize_math_input(text);
    if normalized.trim().is_empty() {
        return Err(ToolError::invalid("Empty expression"));
    }
    let mut lx = Lexer::new(&normalized)?;
    let expr = parse_expr_tokens(&mut lx)?;
    if !matches!(lx.peek(), Tok::End) {
        return Err(ToolError::parse(format!("Unexpected trailing input in {text:?}")));
    }
    Ok(expr)
}

/// Split an equation string on a single top-level `=` and parse both sides.
pub fn parse_equation(text: &str) -> Result<(Expr, Expr), ToolError> {
    let normalized = normalize_math_input(text);
    let chars: Vec<char> = normalized.chars().collect();
    let mut depth = 0i32;
    let mut eq_pos = None;
    for (i, c) in chars.iter().enumerate() {
        match c {
            '(' => depth += 1,
            ')' => depth -= 1,
            '=' if depth == 0 => {
                let prev = if i > 0 { Some(chars[i - 1]) } else { None };
                let next = chars.get(i + 1).copied();
                if prev != Some('<') && prev != Some('>') && prev != Some('!') && prev != Some('=') && next != Some('=') {
                    eq_pos = Some(i);
                    break;
                }
            }
            _ => {}
        }
    }
    match eq_pos {
        Some(pos) => {
            let lhs: String = chars[..pos].iter().collect();
            let rhs: String = chars[pos + 1..].iter().collect();
            if rhs.trim().is_empty() {
                return Err(ToolError::parse("Equation has no right-hand side"));
            }
            Ok((parse_expr(&lhs)?, parse_expr(&rhs)?))
        }
        None => Ok((parse_expr(&normalized)?, Expr::int(0))),
    }
}

// ---------------------------------------------------------------------------
// Simplification
// ---------------------------------------------------------------------------

pub fn simplify(e: &Expr) -> Expr {
    match e {
        Expr::Rat(_) | Expr::Sym(_) => e.clone(),
        Expr::Func(name, args) => {
            let args: Vec<Expr> = args.iter().map(simplify).collect();
            simplify_func(name, args)
        }
        Expr::Pow(b, x) => simplify_pow(simplify(b), simplify(x)),
        Expr::Add(items) => simplify_add(items.iter().map(simplify).collect()),
        Expr::Mul(items) => simplify_mul(items.iter().map(simplify).collect()),
    }
}

fn simplify_func(name: &str, args: Vec<Expr>) -> Expr {
    if args.is_empty() {
        return Expr::Func(name.to_string(), args);
    }
    if name == "factorial" {
        if let Some(r) = args[0].as_rat() {
            if r.is_int() && r.n >= 0 && r.n <= 20 {
                let mut acc: i128 = 1;
                for k in 2..=r.n {
                    acc *= k;
                }
                return Expr::int(acc);
            }
        }
    }
    if name == "sqrt" {
        if let Some(r) = args[0].as_rat() {
            if r.n >= 0 {
                if let Some(root) = rat_sqrt(r) {
                    return Expr::Rat(root);
                }
            }
        }
        if let Expr::Pow(b, e) = &args[0] {
            if let Some(er) = e.as_rat() {
                if er.is_int() && er.n % 2 == 0 {
                    return simplify_pow((**b).clone(), Expr::Rat(Rat::new(er.n, 2)));
                }
            }
        }
    }
    if name == "abs" {
        if let Some(r) = args[0].as_rat() {
            return Expr::Rat(r.abs());
        }
    }
    if name == "exp" {
        if args[0].is_zero() {
            return Expr::int(1);
        }
        if let Expr::Func(inner, inner_args) = &args[0] {
            if inner == "ln" && inner_args.len() == 1 {
                return inner_args[0].clone();
            }
        }
    }
    if name == "ln" {
        if args[0].is_one() {
            return Expr::int(0);
        }
        if matches!(&args[0], Expr::Sym(s) if s == "e") {
            return Expr::int(1);
        }
        if let Expr::Pow(b, e) = &args[0] {
            if matches!(&**b, Expr::Sym(s) if s == "e") {
                return (**e).clone();
            }
        }
    }
    if let Some(r) = args[0].as_rat() {
        let v = eval_func_f64(name, &[r.to_f64()]);
        if v.is_finite() {
            match name {
                "floor" | "ceil" | "sign" | "round" | "trunc" => {
                    if let Some(exact) = Rat::parse_decimal(&format!("{v}")) {
                        return Expr::Rat(exact);
                    }
                }
                "sin" | "cos" | "tan" | "asin" | "acos" | "atan" | "sinh" | "cosh" | "tanh" | "asinh"
                | "acosh" | "atanh" | "exp" | "ln" | "log10" | "log2" | "cbrt" if r.is_zero() || r.is_int() => {
                    if let Some(exact) = float_to_rat_exact(v) {
                        return Expr::Rat(exact);
                    }
                }
                _ => {}
            }
        }
    }
    // Exact trig values for rational multiples of pi.
    if matches!(name, "sin" | "cos" | "tan") {
        if let Some(value) = trig_of_pi_multiple(name, &args[0]) {
            return value;
        }
    }
    Expr::Func(name.to_string(), args)
}

fn float_to_rat_exact(v: f64) -> Option<Rat> {
    if !v.is_finite() {
        return None;
    }
    if v == v.round() && v.abs() < 1e15 {
        return Some(Rat::int(v as i128));
    }
    for den in [2i128, 3, 4, 6, 8, 12] {
        let scaled = v * den as f64;
        if (scaled - scaled.round()).abs() < 1e-12 {
            return Some(Rat::new(scaled.round() as i128, den));
        }
    }
    None
}

fn trig_of_pi_multiple(name: &str, arg: &Expr) -> Option<Expr> {
    // Express the argument as c*pi with rational c.
    let c = match arg {
        Expr::Sym(s) if s == "pi" => Rat::one(),
        Expr::Mul(factors) => {
            let mut coeff = Rat::one();
            let mut pi_count = 0;
            for f in factors {
                match f {
                    Expr::Rat(r) => coeff = coeff.mul(*r),
                    Expr::Sym(s) if s == "pi" => pi_count += 1,
                    _ => return None,
                }
            }
            if pi_count != 1 {
                return None;
            }
            coeff
        }
        _ => return None,
    };
    let reduced = Rat::new(c.n.rem_euclid(c.d * 2), c.d); // in [0, 2)
    let table: &[(Rat, &str, i128, i128)] = &[];
    let _ = table;
    let key = (reduced.n, reduced.d);
    let sin_val: Option<(i128, i128)> = match key {
        (0, 1) => Some((0, 1)),
        (1, 6) => Some((1, 2)),
        (1, 4) => None, // sqrt(2)/2 stays symbolic
        (1, 3) => None, // sqrt(3)/2 stays symbolic
        (1, 2) => Some((1, 1)),
        (2, 3) => None,
        (3, 4) => None,
        (5, 6) => Some((1, 2)),
        (1, 1) => Some((0, 1)),
        (7, 6) => Some((-1, 2)),
        (3, 2) => Some((-1, 1)),
        (11, 6) => Some((-1, 2)),
        _ => return None,
    };
    let cos_val: Option<(i128, i128)> = match key {
        (0, 1) => Some((1, 1)),
        (1, 6) => None,
        (1, 4) => None,
        (1, 3) => Some((1, 2)),
        (1, 2) => Some((0, 1)),
        (2, 3) => Some((-1, 2)),
        (1, 1) => Some((-1, 1)),
        (3, 2) => Some((0, 1)),
        _ => return None,
    };
    match name {
        "sin" => sin_val.map(|(n, d)| Expr::rat(n, d)),
        "cos" => cos_val.map(|(n, d)| Expr::rat(n, d)),
        "tan" => {
            if let (Some((sn, sd)), Some((cn, cd))) = (sin_val, cos_val) {
                if cn == 0 {
                    return None;
                }
                Some(Expr::rat(sn * cd, sd * cn))
            } else {
                None
            }
        }
        _ => None,
    }
}

fn rat_sqrt(r: Rat) -> Option<Rat> {
    if r.n < 0 {
        return None;
    }
    let n = isqrt(r.n)?;
    let d = isqrt(r.d)?;
    if n * n == r.n && d * d == r.d {
        Some(Rat::new(n, d))
    } else {
        None
    }
}

fn isqrt(n: i128) -> Option<i128> {
    if n < 0 {
        return None;
    }
    let mut x = (n as f64).sqrt() as i128;
    while (x + 1).checked_mul(x + 1).map(|v| v <= n).unwrap_or(false) {
        x += 1;
    }
    while x.checked_mul(x).map(|v| v > n).unwrap_or(true) {
        x -= 1;
    }
    Some(x)
}

/// Split a term into its rational coefficient and the remaining factor list.
fn split_coeff(term: &Expr) -> (Rat, Vec<Expr>) {
    match term {
        Expr::Rat(r) => (*r, vec![]),
        Expr::Mul(factors) => {
            let mut coeff = Rat::one();
            let mut rest = Vec::new();
            for f in factors {
                if let Expr::Rat(r) = f {
                    coeff = coeff.mul(*r);
                } else {
                    rest.push(f.clone());
                }
            }
            (coeff, rest)
        }
        other => (Rat::one(), vec![other.clone()]),
    }
}

fn rest_key(rest: &[Expr]) -> String {
    if rest.is_empty() {
        return "1".into();
    }
    let mut parts: Vec<String> = rest.iter().map(to_plain).collect();
    parts.sort();
    parts.join("*")
}

fn term_degree(rest: &[Expr]) -> i32 {
    let mut degree = 0.0;
    for f in rest {
        match f {
            Expr::Sym(_) => degree += 1.0,
            Expr::Pow(b, e) => {
                if let Some(r) = e.as_rat() {
                    if matches!(**b, Expr::Sym(_)) {
                        degree += r.to_f64();
                    } else if b.depends_on_any() {
                        degree += r.to_f64();
                    }
                }
            }
            Expr::Mul(items) => degree += term_degree(items) as f64,
            _ => {}
        }
    }
    degree.round() as i32
}

impl Expr {
    fn depends_on_any(&self) -> bool {
        !self.free_symbols().is_empty()
    }
}

fn simplify_add(terms: Vec<Expr>) -> Expr {
    let mut flat: Vec<Expr> = Vec::new();
    for t in terms {
        match t {
            Expr::Add(items) => flat.extend(items),
            other => flat.push(other),
        }
    }
    let mut groups: Vec<(String, Rat, Vec<Expr>)> = Vec::new();
    for term in flat {
        let (coeff, rest) = split_coeff(&term);
        if coeff.is_zero() {
            continue;
        }
        let key = rest_key(&rest);
        if let Some(group) = groups.iter_mut().find(|(k, _, _)| *k == key) {
            group.1 = group.1.add(coeff);
        } else {
            groups.push((key, coeff, rest));
        }
    }
    let mut out: Vec<(i32, String, Expr)> = Vec::new();
    for (key, coeff, rest) in groups {
        if coeff.is_zero() {
            continue;
        }
        let term = if rest.is_empty() {
            Expr::Rat(coeff)
        } else if coeff.n == 1 && coeff.d == 1 {
            Expr::Mul(rest.clone())
        } else {
            let mut factors = vec![Expr::Rat(coeff)];
            factors.extend(rest.clone());
            Expr::Mul(factors)
        };
        let degree = term_degree(&rest);
        out.push((degree, key, term));
    }
    if out.is_empty() {
        return Expr::int(0);
    }
    out.sort_by(|a, b| b.0.cmp(&a.0).then_with(|| a.1.cmp(&b.1)));
    let mut items: Vec<Expr> = out.into_iter().map(|(_, _, e)| e).collect();
    if items.len() == 1 {
        items.pop().unwrap()
    } else {
        Expr::Add(items)
    }
}

fn simplify_mul(factors: Vec<Expr>) -> Expr {
    let mut flat: Vec<Expr> = Vec::new();
    for f in factors {
        match f {
            Expr::Mul(items) => flat.extend(items),
            other => flat.push(other),
        }
    }
    let mut coeff = Rat::one();
    // base key -> (base, exponent)
    let mut powers: Vec<(String, Expr, Rat)> = Vec::new();
    for f in flat {
        match f {
            Expr::Rat(r) => coeff = coeff.mul(r),
            Expr::Pow(b, e) => {
                if let Some(er) = e.as_rat() {
                    add_power(&mut powers, *b, er);
                } else if let Expr::Mul(inner) = *b {
                    // (a*b)^e with symbolic e is left as a power
                    let key = format!("({})^({})", to_plain(&Expr::Mul(inner.clone())), to_plain(&e));
                    powers.push((key, Expr::Pow(Box::new(Expr::Mul(inner)), e), Rat::one()));
                } else {
                    let key = format!("({})^({})", to_plain(&b), to_plain(&e));
                    powers.push((key, Expr::Pow(b, e), Rat::one()));
                }
            }
            other => add_power(&mut powers, other, Rat::one()),
        }
    }
    if coeff.is_zero() {
        return Expr::int(0);
    }
    let mut items: Vec<Expr> = Vec::new();
    let has_other = !powers.is_empty();
    if !(coeff.n == 1 && coeff.d == 1 && has_other) {
        items.push(Expr::Rat(coeff));
    }
    powers.sort_by(|a, b| a.0.cmp(&b.0));
    for (_, base, exp) in powers {
        if exp.is_zero() {
            continue;
        }
        if exp.n == 1 && exp.d == 1 {
            items.push(base);
        } else {
            items.push(Expr::Pow(Box::new(base), Box::new(Expr::Rat(exp))));
        }
    }
    if items.is_empty() {
        return Expr::int(1);
    }
    if items.len() == 1 {
        items.pop().unwrap()
    } else {
        Expr::Mul(items)
    }
}

fn add_power(powers: &mut Vec<(String, Expr, Rat)>, base: Expr, exp: Rat) {
    let key = to_plain(&base);
    if let Some(entry) = powers.iter_mut().find(|(k, _, _)| *k == key) {
        entry.2 = entry.2.add(exp);
    } else {
        powers.push((key, base, exp));
    }
}

fn simplify_pow(base: Expr, exp: Expr) -> Expr {
    if exp.is_zero() {
        return Expr::int(1);
    }
    if exp.is_one() {
        return base;
    }
    if let (Expr::Rat(b), Expr::Rat(e)) = (&base, &exp) {
        if e.is_int() && e.n.abs() <= 64 {
            if let Some(v) = b.pow_i32(e.n as i32) {
                return Expr::Rat(v);
            }
        }
        if e.d == 2 {
            if let Some(root) = rat_sqrt(*b) {
                return simplify_pow(Expr::Rat(root), Expr::Rat(Rat::int(e.n)));
            }
        }
        if b.n == 1 && b.d == 1 {
            return Expr::int(1);
        }
        if b.is_zero() {
            if e.n > 0 {
                return Expr::int(0);
            }
        }
    }
    if base.is_zero() && exp.as_rat().map(|r| r.n > 0).unwrap_or(false) {
        return Expr::int(0);
    }
    if base.is_one() {
        return Expr::int(1);
    }
    if let Expr::Pow(inner_base, inner_exp) = &base {
        if let (Some(e1), Some(e2)) = (inner_exp.as_rat(), exp.as_rat()) {
            // (x^a)^b = x^(a*b) when b is an integer.
            if e2.is_int() {
                return simplify_pow((**inner_base).clone(), Expr::Rat(e1.mul(e2)));
            }
        }
    }
    if let Expr::Mul(factors) = &base {
        if let Some(e) = exp.as_rat() {
            if e.is_int() && e.n > 0 && e.n <= 8 {
                let mut out: Vec<Expr> = factors
                    .iter()
                    .map(|f| simplify_pow(f.clone(), Expr::Rat(e)))
                    .collect();
                // Combine and simplify the product of the powers.
                return simplify_mul(std::mem::take(&mut out));
            }
        }
    }
    if let Some(e) = exp.as_rat() {
        if e.d == 2 && e.n == 1 {
            return simplify_func("sqrt", vec![base]);
        }
        if e.d == 2 && e.n == 1 {
            return Expr::Func("sqrt".into(), vec![base]);
        }
    }
    Expr::Pow(Box::new(base), Box::new(exp))
}

// ---------------------------------------------------------------------------
// Expansion and factoring
// ---------------------------------------------------------------------------

pub fn expand(e: &Expr) -> Expr {
    match e {
        Expr::Rat(_) | Expr::Sym(_) => e.clone(),
        Expr::Func(name, args) => Expr::Func(name.clone(), args.iter().map(expand).collect()),
        Expr::Add(items) => simplify(&Expr::Add(items.iter().map(expand).collect())),
        Expr::Mul(items) => {
            let expanded: Vec<Expr> = items.iter().map(expand).collect();
            expand_product(&expanded)
        }
        Expr::Pow(b, x) => {
            let base = expand(b);
            let exp = expand(x);
            if let Some(r) = exp.as_rat() {
                if r.is_int() && r.n >= 0 && r.n <= 12 {
                    let mut acc = Expr::int(1);
                    for _ in 0..r.n {
                        acc = expand_product(&[acc, base.clone()]);
                    }
                    return acc;
                }
                if r.is_int() && r.n < 0 {
                    let positive = expand_product_power(&base, -r.n);
                    return simplify(&Expr::Pow(Box::new(positive), Box::new(Expr::int(-1))));
                }
            }
            simplify_pow(base, exp)
        }
    }
}

fn expand_product_power(base: &Expr, n: i128) -> Expr {
    let mut acc = Expr::int(1);
    for _ in 0..n {
        acc = expand_product(&[acc, base.clone()]);
    }
    acc
}

fn expand_product(factors: &[Expr]) -> Expr {
    // Each factor becomes a sum of terms; multiply the term lists out.
    let mut terms: Vec<Expr> = vec![Expr::int(1)];
    for factor in factors {
        let factor_terms: Vec<Expr> = match factor {
            Expr::Add(items) => items.clone(),
            other => vec![other.clone()],
        };
        let mut next = Vec::new();
        for a in &terms {
            for b in &factor_terms {
                next.push(simplify_mul(vec![a.clone(), b.clone()]));
            }
        }
        terms = next;
    }
    simplify_add(terms)
}

/// Degree and coefficients (low to high) of a univariate polynomial.
pub fn poly_coeffs(e: &Expr, var: &str) -> Option<Vec<Rat>> {
    let e = expand(e);
    let mut coeffs: Vec<Rat> = Vec::new();
    fn add_term(coeffs: &mut Vec<Rat>, index: usize, coeff: Rat) {
        if coeffs.len() <= index {
            coeffs.resize(index + 1, Rat::zero());
        }
        coeffs[index] = coeffs[index].add(coeff);
    }
    fn visit(e: &Expr, var: &str, coeffs: &mut Vec<Rat>) -> Option<()> {
        match e {
            Expr::Rat(r) => {
                add_term(coeffs, 0, *r);
                Some(())
            }
            Expr::Sym(s) if s == var => {
                add_term(coeffs, 1, Rat::one());
                Some(())
            }
            Expr::Sym(_) => None,
            Expr::Add(items) => {
                for item in items {
                    visit(item, var, coeffs)?;
                }
                Some(())
            }
            Expr::Mul(items) => {
                let mut acc = vec![Rat::one()];
                for item in items {
                    let mut sub = Vec::new();
                    visit(item, var, &mut sub)?;
                    let mut product = vec![Rat::zero(); acc.len() + sub.len() - 1];
                    for (i, a) in acc.iter().enumerate() {
                        for (j, b) in sub.iter().enumerate() {
                            product[i + j] = product[i + j].add(a.mul(*b));
                        }
                    }
                    acc = product;
                }
                for (i, c) in acc.iter().enumerate() {
                    add_term(coeffs, i, *c);
                }
                Some(())
            }
            Expr::Pow(b, x) => {
                let exp = x.as_rat()?;
                if !exp.is_int() || exp.n < 0 {
                    return None;
                }
                let mut sub = Vec::new();
                visit(b, var, &mut sub)?;
                let mut acc = vec![Rat::one()];
                for _ in 0..exp.n {
                    let mut product = vec![Rat::zero(); acc.len() + sub.len() - 1];
                    for (i, a) in acc.iter().enumerate() {
                        for (j, b) in sub.iter().enumerate() {
                            product[i + j] = product[i + j].add(a.mul(*b));
                        }
                    }
                    acc = product;
                }
                for (i, c) in acc.iter().enumerate() {
                    add_term(coeffs, i, *c);
                }
                Some(())
            }
            Expr::Func(_, _) => None,
        }
    }
    visit(&e, var, &mut coeffs)?;
    while coeffs.len() > 1 && coeffs.last().map(|r| r.is_zero()).unwrap_or(false) {
        coeffs.pop();
    }
    if coeffs.is_empty() {
        coeffs.push(Rat::zero());
    }
    Some(coeffs)
}

pub fn poly_to_expr(coeffs: &[Rat], var: &str) -> Expr {
    let mut terms = Vec::new();
    for (i, c) in coeffs.iter().enumerate().rev() {
        if c.is_zero() {
            continue;
        }
        let x_pow = match i {
            0 => None,
            1 => Some(Expr::sym(var)),
            n => Some(Expr::pow(Expr::sym(var), Expr::int(n as i128))),
        };
        let term = match x_pow {
            None => Expr::Rat(*c),
            Some(xp) => simplify_mul(vec![Expr::Rat(*c), xp]),
        };
        terms.push(term);
    }
    if terms.is_empty() {
        return Expr::int(0);
    }
    if terms.len() == 1 {
        terms.pop().unwrap()
    } else {
        Expr::Add(terms)
    }
}

fn rat_gcd(a: Rat, b: Rat) -> Rat {
    fn gcd(mut x: i128, mut y: i128) -> i128 {
        x = x.abs();
        y = y.abs();
        while y != 0 {
            let t = x % y;
            x = y;
            y = t;
        }
        x
    }
    let num = gcd(a.n, b.n);
    let den = a.d / gcd(a.d, b.d) * b.d;
    Rat::new(num, den)
}

fn int_roots_guess(coeffs: &[Rat]) -> Vec<Rat> {
    // Rational root theorem for the primitive integer polynomial.
    let mut clear = 1i128;
    for c in coeffs {
        clear = clear / gcd_i128(clear, c.d) * c.d;
    }
    let ints: Vec<i128> = coeffs.iter().map(|c| c.n * (clear / c.d)).collect();
    let mut roots = Vec::new();
    let lead = *ints.last().unwrap_or(&0);
    let constant = ints.first().copied().unwrap_or(0);
    if constant == 0 {
        roots.push(Rat::zero());
    }
    let divs = |n: i128| -> Vec<i128> {
        let n = n.abs();
        if n == 0 || n > 10_000 {
            return Vec::new();
        }
        (1..=n).filter(|d| n % d == 0).collect()
    };
    let p_divs = divs(constant);
    let q_divs = divs(lead);
    for p in &p_divs {
        for q in &q_divs {
            for sign in [1i128, -1] {
                let r = Rat::new(sign * p, *q);
                if eval_poly(&ints, r) == 0 && !roots.contains(&r) {
                    roots.push(r);
                }
            }
        }
    }
    roots
}

fn gcd_i128(mut a: i128, mut b: i128) -> i128 {
    a = a.abs();
    b = b.abs();
    while b != 0 {
        let t = a % b;
        a = b;
        b = t;
    }
    if a == 0 { 1 } else { a }
}

fn eval_poly(coeffs: &[i128], x: Rat) -> i128 {
    // Evaluate with exact integer powers; returns 0 when the root is exact.
    let mut acc = Rat::zero();
    for c in coeffs.iter().rev() {
        acc = acc.mul(x).add(Rat::int(*c));
    }
    if acc.is_zero() { 0 } else { 1 }
}

fn poly_div_linear(coeffs: &[Rat], root: Rat) -> Option<Vec<Rat>> {
    // Synthetic division by (x - root); requires exact zero remainder.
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
    if remainder.is_zero() {
        Some(out)
    } else {
        None
    }
}

/// Factor a univariate polynomial over the rationals.
pub fn factor(e: &Expr, var: &str) -> Expr {
    if let Some(coeffs) = poly_coeffs(e, var) {
        if coeffs.len() <= 1 {
            return Expr::Rat(coeffs[0]);
        }
        let mut content = Rat::zero();
        for c in &coeffs {
            content = if content.is_zero() { c.abs() } else { rat_gcd(content, c.abs()) };
        }
        // clear denominators to get a primitive integer polynomial
        let mut clear = 1i128;
        for c in &coeffs {
            clear = clear / gcd_i128(clear, c.d) * c.d;
        }
        let mut ints: Vec<i128> = coeffs.iter().map(|c| c.n * (clear / c.d)).collect();
        let g = ints.iter().fold(0i128, |acc, v| gcd_i128(acc, *v));
        if g > 1 {
            for v in ints.iter_mut() {
                *v /= g;
            }
        }
        let mut factors: Vec<Expr> = Vec::new();
        let mut current: Vec<Rat> = ints.iter().map(|v| Rat::int(*v)).collect();
        // Extract rational roots.
        loop {
            if current.len() <= 1 {
                break;
            }
            let roots = int_roots_guess(&current);
            let mut found = false;
            for root in roots {
                if let Some(quotient) = poly_div_linear(&current, root) {
                    // factor (x - root), clearing the leading coefficient later
                    let mut lin = vec![root.neg(), Rat::one()];
                    // Scale so the leading coefficient stays integral.
                    if !quotient.is_empty() {
                        let _ = &mut lin;
                    }
                    factors.push(poly_to_expr(&lin, var));
                    current = quotient;
                    found = true;
                    break;
                }
            }
            if !found {
                break;
            }
        }
        let lead = *current.last().unwrap_or(&Rat::one());
        let mut rest_expr = poly_to_expr(&current, var);
        if lead.n != 1 || lead.d != 1 {
            rest_expr = simplify_mul(vec![Expr::Rat(lead), rest_expr]);
        }
        let mut all = factors;
        if !(rest_expr.is_one()) {
            all.push(rest_expr);
        }
        if all.is_empty() {
            return Expr::int(1);
        }
        let product = simplify_mul(all);
        return product;
    }
    simplify(e)
}

// ---------------------------------------------------------------------------
// Differentiation
// ---------------------------------------------------------------------------

pub fn differentiate(e: &Expr, var: &str) -> Result<Expr, ToolError> {
    let d = diff(e, var);
    Ok(simplify(&d))
}

fn diff(e: &Expr, var: &str) -> Expr {
    match e {
        Expr::Rat(_) => Expr::int(0),
        Expr::Sym(s) => {
            if s == var {
                Expr::int(1)
            } else {
                Expr::int(0)
            }
        }
        Expr::Add(items) => Expr::Add(items.iter().map(|t| diff(t, var)).collect()),
        Expr::Mul(items) => {
            // Product rule over all factors.
            let mut terms = Vec::new();
            for (i, _factor) in items.iter().enumerate() {
                let mut product = Vec::new();
                for (j, other) in items.iter().enumerate() {
                    if i == j {
                        product.push(diff(other, var));
                    } else {
                        product.push(other.clone());
                    }
                }
                terms.push(Expr::Mul(product));
            }
            Expr::Add(terms)
        }
        Expr::Pow(base, exp) => {
            let b_has = base.depends_on(var);
            let e_has = exp.depends_on(var);
            if !e_has {
                // d/dx f^n = n f^(n-1) f'
                let mut factors = vec![exp.as_ref().clone(), Expr::pow(base.as_ref().clone(), Expr::Add(vec![exp.as_ref().clone(), Expr::int(-1)]))];
                factors.push(diff(base, var));
                Expr::Mul(factors)
            } else if !b_has {
                // d/dx a^g = a^g ln(a) g'
                let mut factors = vec![e.clone(), Expr::Func("ln".into(), vec![(**base).clone()]), diff(exp, var)];
                factors.push(Expr::pow(base.as_ref().clone(), exp.as_ref().clone()));
                Expr::Mul(factors)
            } else {
                // general: f^g (g' ln f + g f'/f)
                let mut inner = vec![
                    Expr::Mul(vec![diff(exp, var), Expr::Func("ln".into(), vec![(**base).clone()])]),
                    Expr::Mul(vec![exp.as_ref().clone(), Expr::Mul(vec![diff(base, var), Expr::pow((**base).clone(), Expr::int(-1))])]),
                ];
                let sum = Expr::Add(std::mem::take(&mut inner));
                Expr::Mul(vec![Expr::pow(base.as_ref().clone(), exp.as_ref().clone()), sum])
            }
        }
        Expr::Func(name, args) => {
            if args.len() != 1 {
                return Expr::int(0);
            }
            let inner = diff(&args[0], var);
            let u = args[0].clone();
            let outer = match name.as_str() {
                "sin" => Expr::Func("cos".into(), vec![u]),
                "cos" => Expr::Mul(vec![Expr::int(-1), Expr::Func("sin".into(), vec![u])]),
                "tan" => Expr::pow(Expr::Func("sec".into(), vec![u.clone()]), Expr::int(2)),
                "cot" => Expr::Mul(vec![Expr::int(-1), Expr::pow(Expr::Func("csc".into(), vec![u.clone()]), Expr::int(2))]),
                "sec" => Expr::Mul(vec![Expr::Func("sec".into(), vec![u.clone()]), Expr::Func("tan".into(), vec![u])]),
                "csc" => Expr::Mul(vec![Expr::int(-1), Expr::Func("csc".into(), vec![u.clone()]), Expr::Func("cot".into(), vec![u])]),
                "exp" => Expr::Func("exp".into(), vec![u]),
                "ln" | "log" if name == "ln" => Expr::pow(u, Expr::int(-1)),
                "log" => Expr::Mul(vec![Expr::pow(u, Expr::int(-1)), Expr::pow(Expr::Func("ln".into(), vec![Expr::int(10)]), Expr::int(-1))]),
                "sqrt" => Expr::Mul(vec![Expr::rat(1, 2), Expr::pow(u, Expr::rat(-1, 2))]),
                "asin" | "arcsin" => Expr::pow(Expr::Add(vec![Expr::int(1), Expr::Mul(vec![Expr::int(-1), Expr::pow(u.clone(), Expr::int(2))])]), Expr::rat(-1, 2)),
                "acos" | "arccos" => Expr::Mul(vec![Expr::int(-1), Expr::pow(Expr::Add(vec![Expr::int(1), Expr::Mul(vec![Expr::int(-1), Expr::pow(u.clone(), Expr::int(2))])]), Expr::rat(-1, 2))]),
                "atan" | "arctan" => Expr::pow(Expr::Add(vec![Expr::int(1), Expr::pow(u.clone(), Expr::int(2))]), Expr::int(-1)),
                "sinh" => Expr::Func("cosh".into(), vec![u]),
                "cosh" => Expr::Func("sinh".into(), vec![u]),
                "tanh" => Expr::pow(Expr::Func("sech".into(), vec![u]), Expr::int(2)),
                "abs" => Expr::Mul(vec![Expr::Func("sign".into(), vec![u]), Expr::int(1)]),
                _ => Expr::int(0),
            };
            Expr::Mul(vec![outer, inner])
        }
    }
}

// ---------------------------------------------------------------------------
// Integration
// ---------------------------------------------------------------------------

/// Indefinite integral `∫ e dx`, or `None` when no rule applies.
pub fn integrate(e: &Expr, var: &str) -> Option<Expr> {
    let e = expand_light(e);
    if !e.depends_on(var) {
        return Some(simplify_mul(vec![e, Expr::sym(var)]));
    }
    match &e {
        Expr::Add(items) => {
            let mut out = Vec::new();
            for item in items {
                out.push(integrate(item, var)?);
            }
            Some(simplify_add(out))
        }
        Expr::Mul(items) => {
            // Pull out constant factors.
            let mut consts = Vec::new();
            let mut rest = Vec::new();
            for f in items {
                if f.depends_on(var) {
                    rest.push(f.clone());
                } else {
                    consts.push(f.clone());
                }
            }
            if !consts.is_empty() {
                let inner = if rest.len() == 1 {
                    rest.pop().unwrap()
                } else {
                    Expr::Mul(rest)
                };
                let integrated = integrate(&inner, var)?;
                consts.push(integrated);
                return Some(simplify_mul(consts));
            }
            // One x-dependent factor: x^n or linear base.
            if items.len() == 2 {
                return integrate_by_parts(&e, var);
            }
            if items.len() == 1 {
                return integrate(&items[0], var);
            }
            None
        }
        Expr::Sym(s) if s == var => Some(Expr::mul(vec![Expr::rat(1, 2), Expr::pow(Expr::sym(var), Expr::int(2))])),
        Expr::Sym(_) => Some(simplify_mul(vec![e, Expr::sym(var)])),
        Expr::Pow(base, exp) => {
            let exp_r = exp.as_rat()?;
            if base.depends_on(var) {
                // x^n
                if matches!(**base, Expr::Sym(ref s) if s == var) {
                    if exp_r == Rat::new(-1, 1) {
                        return Some(Expr::Func("ln".into(), vec![Expr::func("abs", vec![Expr::sym(var)])]));
                    }
                    let new_exp = exp_r.add(Rat::one());
                    return Some(simplify_mul(vec![
                        Expr::Rat(Rat::new(new_exp.d, new_exp.n)),
                        Expr::pow(Expr::sym(var), Expr::Rat(new_exp)),
                    ]));
                }
                // Linear base (a x + b)^n
                let (a, b) = linear_form(base, var)?;
                let new_exp = exp_r.add(Rat::one());
                if new_exp.is_zero() {
                    return None;
                }
                let denom = new_exp.mul(a);
                return Some(simplify_mul(vec![
                    Expr::Rat(Rat::one().div(denom)?),
                    Expr::pow(Expr::Add(vec![Expr::Mul(vec![Expr::Rat(a), Expr::sym(var)]), Expr::Rat(b)]), Expr::Rat(new_exp)),
                ]));
            }
            // 1/(1+x^2) style handled via Func forms below if rewritten; constant case
            Some(simplify_mul(vec![e, Expr::sym(var)]))
        }
        Expr::Func(name, args) => {
            if args.len() != 1 {
                return None;
            }
            let (a, _b) = linear_form(&args[0], var)?;
            if a.is_zero() {
                return None;
            }
            let u = args[0].clone();
            let anti = match name.as_str() {
                "sin" => Expr::Mul(vec![Expr::int(-1), Expr::Func("cos".into(), vec![u])]),
                "cos" => Expr::Func("sin".into(), vec![u]),
                "sec" => Expr::Func("ln".into(), vec![Expr::func("abs", vec![Expr::Add(vec![Expr::Func("sec".into(), vec![u.clone()]), Expr::Func("tan".into(), vec![u])])])]),
                "tan" => Expr::Mul(vec![Expr::int(-1), Expr::Func("ln".into(), vec![Expr::func("abs", vec![Expr::Func("cos".into(), vec![u])])])]),
                "csc" => Expr::Mul(vec![Expr::int(-1), Expr::Func("ln".into(), vec![Expr::func("abs", vec![Expr::Add(vec![Expr::Func("csc".into(), vec![u.clone()]), Expr::Func("cot".into(), vec![u])])])])]),
                "exp" => Expr::Func("exp".into(), vec![u]),
                "ln" => Expr::Add(vec![
                    Expr::Mul(vec![u.clone(), Expr::Func("ln".into(), vec![u.clone()])]),
                    Expr::Mul(vec![Expr::int(-1), u]),
                ]),
                "sqrt" => Expr::Mul(vec![Expr::rat(2, 3), Expr::pow(u, Expr::rat(3, 2))]),
                "asin" | "arcsin" => Expr::Add(vec![
                    Expr::Mul(vec![u.clone(), Expr::Func("asin".into(), vec![u.clone()])]),
                    Expr::Func("sqrt".into(), vec![Expr::Add(vec![Expr::int(1), Expr::Mul(vec![Expr::int(-1), Expr::pow(u.clone(), Expr::int(2))])])]),
                ]),
                "atan" | "arctan" => Expr::Add(vec![
                    Expr::Mul(vec![u.clone(), Expr::Func("atan".into(), vec![u.clone()])]),
                    Expr::Mul(vec![Expr::rat(-1, 2), Expr::Func("ln".into(), vec![Expr::Add(vec![Expr::int(1), Expr::pow(u.clone(), Expr::int(2))])])]),
                ]),
                _ => return None,
            };
            Some(simplify_mul(vec![Expr::Rat(Rat::one().div(a)?), anti]))
        }
        _ => None,
    }
}

fn expand_light(e: &Expr) -> Expr {
    match e {
        Expr::Add(items) => Expr::Add(items.iter().map(expand_light).collect()),
        Expr::Mul(items) => simplify_mul(items.iter().map(expand_light).collect()),
        other => other.clone(),
    }
}

/// Express `e` as a*x + b; returns (a, b).
fn linear_form(e: &Expr, var: &str) -> Option<(Rat, Rat)> {
    let coeffs = poly_coeffs(e, var)?;
    if coeffs.len() > 2 {
        return None;
    }
    let a = coeffs.get(1).copied().unwrap_or(Rat::zero());
    let b = coeffs.first().copied().unwrap_or(Rat::zero());
    Some((a, b))
}

fn integrate_by_parts(e: &Expr, var: &str) -> Option<Expr> {
    // Handle x * f'(x) patterns for exp and trig, and x^n * exp/trig.
    let items = match e {
        Expr::Mul(items) => items.clone(),
        _ => return None,
    };
    if items.len() != 2 {
        return None;
    }
    // Identify polynomial factor and transcendental factor.
    let (poly, trans) = if poly_coeffs(&items[0], var).is_some() && poly_coeffs(&items[0], var)?.len() <= 3 && !is_trig_exp(&items[0]) {
        (items[0].clone(), items[1].clone())
    } else if poly_coeffs(&items[1], var).is_some() && poly_coeffs(&items[1], var)?.len() <= 3 && !is_trig_exp(&items[1]) {
        (items[1].clone(), items[0].clone())
    } else {
        return None;
    };
    // ∫ x * exp(x) = (x - 1) exp(x); ∫ x * sin(x) = -x cos(x) + sin(x); ∫ x cos(x) = x sin(x) + cos(x)
    let coeffs = poly_coeffs(&poly, var)?;
    if coeffs.len() != 2 {
        return None;
    }
    let (a, b) = (coeffs[1], coeffs[0]);
    let u = Expr::add(vec![Expr::Mul(vec![Expr::Rat(a), Expr::sym(var)]), Expr::Rat(b)]);
    let (trans_name, u_inner) = match &trans {
        Expr::Func(name, args) if args.len() == 1 => (name.clone(), args[0].clone()),
        Expr::Pow(base, exp) => {
            if matches!(**base, Expr::Sym(ref s) if s == "e") {
                ("exp".to_string(), (**exp).clone())
            } else {
                return None;
            }
        }
        _ => return None,
    };
    let (ua, _ub) = linear_form(&u_inner, var)?;
    if ua.is_zero() {
        return None;
    }
    let result = match trans_name.as_str() {
        "exp" => {
            simplify_add(vec![
                simplify_mul(vec![u.clone(), Expr::pow(Expr::pow(Expr::sym("e"), u_inner.clone()), Expr::int(1))]),
                Expr::Mul(vec![Expr::int(-1), Expr::Func("exp".into(), vec![u_inner])]),
            ])
        }
        "sin" => {
            let c = Expr::Func("cos".into(), vec![u_inner.clone()]);
            let s = Expr::Func("sin".into(), vec![u_inner.clone()]);
            simplify_add(vec![
                Expr::Mul(vec![Expr::int(-1), u.clone(), c]),
                Expr::Mul(vec![Expr::Rat(Rat::one().div(ua)?), s]),
            ])
        }
        "cos" => {
            let s = Expr::Func("sin".into(), vec![u_inner.clone()]);
            let c = Expr::Func("cos".into(), vec![u_inner.clone()]);
            simplify_add(vec![
                Expr::Mul(vec![u.clone(), s]),
                Expr::Mul(vec![Expr::Rat(Rat::one().div(ua)?), c]),
            ])
        }
        _ => return None,
    };
    // Guard: only valid when u's slope is 1 (x + b); otherwise return None.
    if ua != Rat::one() {
        return None;
    }
    Some(simplify(&result))
}

fn is_trig_exp(e: &Expr) -> bool {
    matches!(e, Expr::Func(name, _) if matches!(name.as_str(), "sin" | "cos" | "exp" | "tan" | "ln"))
        || matches!(e, Expr::Pow(base, _) if matches!(**base, Expr::Sym(ref s) if s == "e"))
}

// ---------------------------------------------------------------------------
// Equation solving
// ---------------------------------------------------------------------------

#[derive(Debug, Clone)]
pub struct Solution {
    pub text: String,
    pub latex: String,
}

/// Solve `lhs = rhs` for `var`.
pub fn solve_equation(lhs: &Expr, rhs: &Expr, var: &str) -> Result<(Vec<Solution>, Vec<(String, String)>), ToolError> {
    let diff_expr = simplify(&Expr::Add(vec![lhs.clone(), Expr::Mul(vec![Expr::int(-1), rhs.clone()])]));
    let mut steps: Vec<(String, String)> = Vec::new();
    if let Some(coeffs) = poly_coeffs(&diff_expr, var) {
        let mut c = coeffs.clone();
        while c.len() > 1 && c.last().map(|r| r.is_zero()).unwrap_or(false) {
            c.pop();
        }
        let degree = c.len() - 1;
        match degree {
            0 => {
                if c[0].is_zero() {
                    steps.push(("Identity".into(), "Every value of the variable satisfies the equation.".into()));
                    return Ok((vec![], steps));
                }
                return Ok((vec![], steps));
            }
            1 => {
                // a x + b = 0 -> x = -b/a
                let sol = c[0].neg().div(c[1]).ok_or_else(|| ToolError::new("math_error", "Equation is degenerate"))?;
                steps.push((
                    "Isolate the variable".into(),
                    format!("{var} = -({})/({}) = {}", c[0], c[1], sol),
                ));
                return Ok((vec![sol_to_solution(sol, var)], steps));
            }
            2 => {
                let (a, b, cc) = (c[2], c[1], c[0]);
                let disc = b.mul(b).sub(Rat::int(4).mul(a).mul(cc));
                steps.push((
                    "Identify coefficients".into(),
                    format!("a = {a}, b = {b}, c = {cc} for a{var}² + b{var} + c = 0"),
                ));
                steps.push((
                    "Compute the discriminant".into(),
                    format!("Δ = b² − 4ac = {disc}"),
                ));
                if disc.n < 0 {
                    // Complex pair.
                    let neg_b = b.neg();
                    let denom = Rat::int(2).mul(a);
                    let sqrt_abs = rat_sqrt(disc.neg());
                    let (re, im) = match sqrt_abs {
                        Some(s) => (neg_b.div(denom).unwrap(), s.div(denom).unwrap()),
                        None => {
                            let re_v = neg_b.to_f64() / denom.to_f64();
                            let im_v = (-disc.to_f64()).sqrt() / denom.to_f64();
                            return Ok((
                                vec![
                                    Solution { text: format!("{} + {}i", fmt_num(re_v), fmt_num(im_v)), latex: format!("{} + {}i", fmt_num(re_v), fmt_num(im_v)) },
                                    Solution { text: format!("{} - {}i", fmt_num(re_v), fmt_num(im_v)), latex: format!("{} - {}i", fmt_num(re_v), fmt_num(im_v)) },
                                ],
                                steps,
                            ));
                        }
                    };
                    let sols = vec![
                        Solution { text: complex_text(re, im), latex: complex_text(re, im) },
                        Solution { text: complex_text(re, im.neg()), latex: complex_text(re, im.neg()) },
                    ];
                    return Ok((sols, steps));
                }
                if let Some(root) = rat_sqrt(disc) {
                    let denom = Rat::int(2).mul(a);
                    let s1 = b.neg().add(root).div(denom).unwrap();
                    let s2 = b.neg().sub(root).div(denom).unwrap();
                    let mut sols = vec![sol_to_solution(s1, var)];
                    if s2 != s1 {
                        sols.push(sol_to_solution(s2, var));
                    }
                    sols.sort_by(|x, y| {
                        let fx: f64 = x.text.parse().unwrap_or(0.0);
                        let fy: f64 = y.text.parse().unwrap_or(0.0);
                        fx.partial_cmp(&fy).unwrap_or(std::cmp::Ordering::Equal)
                    });
                    return Ok((sols, steps));
                }
                // Irrational roots: (-b ± sqrt(d)) / 2a
                let denom = Rat::int(2).mul(a);
                let re = b.neg().div(denom).unwrap();
                let rad = simplify(&Expr::Func("sqrt".into(), vec![Expr::Rat(disc)]));
                let coeff = Rat::one().div(denom).unwrap();
                let term = simplify_mul(vec![Expr::Rat(coeff), rad]);
                let s1 = simplify_add(vec![Expr::Rat(re), term.clone()]);
                let s2 = simplify_add(vec![Expr::Rat(re), Expr::Mul(vec![Expr::int(-1), term])]);
                return Ok((
                    vec![
                        Solution { text: to_plain(&s1), latex: to_latex(&s1) },
                        Solution { text: to_plain(&s2), latex: to_latex(&s2) },
                    ],
                    steps,
                ));
            }
            _ => {
                // Factor out rational roots, then solve the remaining low-degree part.
                let mut remaining = c.clone();
                let mut solutions: Vec<Solution> = Vec::new();
                let mut found_any = true;
                while found_any && remaining.len() > 3 {
                    found_any = false;
                    for root in int_roots_guess(&remaining) {
                        if let Some(q) = poly_div_linear(&remaining, root) {
                            if !solutions.iter().any(|s| s.text == fmt_rat_solution(root)) {
                                solutions.push(sol_to_solution(root, var));
                            }
                            remaining = q;
                            found_any = true;
                            break;
                        }
                    }
                }
                if remaining.len() <= 3 {
                    let sub = poly_to_expr(&remaining, var);
                    if let Ok((more, _)) = solve_equation(&sub, &Expr::int(0), var) {
                        for s in more {
                            if !solutions.iter().any(|x| x.text == s.text) {
                                solutions.push(s);
                            }
                        }
                    }
                }
                if solutions.is_empty() {
                    // Numeric roots by sampling sign changes and refining.
                    let numeric = numeric_roots(&c);
                    for r in numeric {
                        solutions.push(Solution { text: fmt_num(r), latex: fmt_num(r) });
                    }
                }
                solutions.sort_by(|a, b| {
                    let fa: f64 = a.text.parse().unwrap_or(0.0);
                    let fb: f64 = b.text.parse().unwrap_or(0.0);
                    fa.partial_cmp(&fb).unwrap_or(std::cmp::Ordering::Equal)
                });
                if solutions.is_empty() {
                    return Err(ToolError::new("no_solution", "No exact rational or quadratic solution was found"));
                }
                return Ok((solutions, steps));
            }
        }
    }
    // Transcendental fallbacks of the form f(x) = c.
    if let Some(sol) = solve_simple_transcendental(&diff_expr, var) {
        return Ok((vec![sol_to_solution(sol, var)], steps));
    }
    Err(ToolError::new(
        "no_solution",
        "This equation type is not supported by the native solver",
    ))
}

fn numeric_roots(coeffs: &[Rat]) -> Vec<f64> {
    let f = |x: f64| -> f64 {
        let mut acc = 0.0;
        for c in coeffs.iter().rev() {
            acc = acc * x + c.to_f64();
        }
        acc
    };
    let degree = coeffs.len() - 1;
    let bound = 1.0 + coeffs[..degree].iter().map(|c| (c.to_f64() / coeffs[degree].to_f64()).abs()).fold(0.0, f64::max);
    let mut roots = Vec::new();
    let samples = 2000;
    let mut prev_x = -bound;
    let mut prev_y = f(prev_x);
    for i in 1..=samples {
        let x = -bound + 2.0 * bound * i as f64 / samples as f64;
        let y = f(x);
        if prev_y == 0.0 {
            roots.push(prev_x);
        } else if prev_y * y < 0.0 {
            let mut lo = prev_x;
            let mut hi = x;
            for _ in 0..80 {
                let mid = (lo + hi) / 2.0;
                let ym = f(mid);
                if prev_y * ym <= 0.0 {
                    hi = mid;
                } else {
                    lo = mid;
                }
            }
            roots.push((lo + hi) / 2.0);
        }
        prev_x = x;
        prev_y = y;
    }
    roots
}

fn solve_simple_transcendental(e: &Expr, var: &str) -> Option<Rat> {
    match e {
        Expr::Add(items) if items.len() == 2 => {
            // f(x) + c = 0 -> f(x) = -c
            let c = items.iter().find_map(|t| t.as_rat())?;
            let other = items.iter().find(|t| t.as_rat().is_none())?;
            let target = c.neg();
            match other {
                Expr::Func(name, args) if args.len() == 1 && args[0].depends_on(var) => {
                    let inner = linear_form(&args[0], var)?;
                    let value = match name.as_str() {
                        "ln" => rat_exp(target),
                        "exp" => target.n.checked_abs().and_then(|_| target.terminating_decimal()).and_then(|s| Rat::parse_decimal(&s).map(|_| s)).and_then(|_| {
                            // x = ln(target) is not rational in general
                            None
                        }),
                        "sin" | "cos" | "tan" => None,
                        _ => None,
                    }?;
                    return Rat::one().div(inner.0).map(|inv| inv.mul(value.sub(inner.1)));
                }
                Expr::Pow(base, exp) if matches!(**base, Expr::Sym(ref s) if s == "e") && exp.depends_on(var) => {
                    let inner = linear_form(exp, var)?;
                    if target.n <= 0 {
                        return None;
                    }
                    // x = (ln(target) - b)/a; only rational when target is 1 or e^k.
                    if target == Rat::one() {
                        return Rat::one().div(inner.0).map(|inv| inv.mul(inner.1.neg()));
                    }
                    None
                }
                _ => None,
            }
        }
        _ => None,
    }
}

fn rat_exp(target: Rat) -> Option<Rat> {
    // Return k when target == e^k for integer k, otherwise None.
    if target == Rat::one() {
        return Some(Rat::zero());
    }
    None
}

fn sol_to_solution(sol: Rat, _var: &str) -> Solution {
    let text = fmt_rat_solution(sol);
    Solution { latex: text.clone(), text }
}

pub fn fmt_rat_solution(sol: Rat) -> String {
    if sol.d == 1 {
        sol.n.to_string()
    } else {
        format!("{}/{}", sol.n, sol.d)
    }
}

fn complex_text(re: Rat, im: Rat) -> String {
    let im_abs = im.abs();
    let im_part = if im_abs == Rat::one() {
        "i".to_string()
    } else if im_abs.d == 1 {
        format!("{}i", im_abs.n)
    } else {
        format!("({})*i", im_abs)
    };
    if re.is_zero() {
        if im.n < 0 {
            format!("-{im_part}")
        } else {
            im_part
        }
    } else if im.n < 0 {
        format!("{re} - {im_part}")
    } else {
        format!("{re} + {im_part}")
    }
}

fn fmt_num(v: f64) -> String {
    crate::tools::fmt_sig(v, 10)
}

/// Solve a linear system given equations `lhs = rhs`; returns variable -> value.
pub fn solve_linear_system(equations: &[(Expr, Expr)]) -> Result<(Vec<String>, Vec<Solution>), ToolError> {
    let mut vars: Vec<String> = Vec::new();
    for (l, r) in equations {
        for s in l.free_symbols().into_iter().chain(r.free_symbols().into_iter()) {
            if !vars.contains(&s) {
                vars.push(s);
            }
        }
    }
    vars.sort();
    if vars.is_empty() {
        return Err(ToolError::invalid("No variables in the system"));
    }
    let n = vars.len();
    let m = equations.len();
    if m < n {
        return Err(ToolError::invalid("The system has fewer equations than variables"));
    }
    // Build the augmented matrix with exact rational entries.
    let mut mat: Vec<Vec<Rat>> = Vec::new();
    for (l, r) in equations {
        let expr = expand(&Expr::Add(vec![l.clone(), Expr::Mul(vec![Expr::int(-1), r.clone()])]));
        let mut row = Vec::with_capacity(n + 1);
        let mut constant = Rat::zero();
        let terms: Vec<Expr> = match &expr {
            Expr::Add(items) => items.clone(),
            other => vec![other.clone()],
        };
        for term in terms {
            let (coeff, rest) = split_coeff(&term);
            if rest.is_empty() {
                constant = constant.add(coeff);
            } else if rest.len() == 1 {
                if let Expr::Sym(s) = &rest[0] {
                    let idx = vars.iter().position(|v| v == s).ok_or_else(|| ToolError::invalid("Non-linear system"))?;
                    // fill later
                    row.resize(n + 1, Rat::zero());
                    row[idx] = row[idx].add(coeff);
                } else {
                    return Err(ToolError::invalid("System is not linear"));
                }
            } else {
                return Err(ToolError::invalid("System is not linear"));
            }
        }
        row.resize(n + 1, Rat::zero());
        row[n] = constant.neg();
        mat.push(row);
    }
    // Gaussian elimination to RREF.
    let mut pivot_row = 0;
    for col in 0..n {
        let mut pivot = None;
        for r in pivot_row..m {
            if !mat[r][col].is_zero() {
                pivot = Some(r);
                break;
            }
        }
        let pivot = match pivot {
            Some(p) => p,
            None => continue,
        };
        mat.swap(pivot_row, pivot);
        let pv = mat[pivot_row][col];
        for c in 0..=n {
            mat[pivot_row][c] = mat[pivot_row][c].div(pv).unwrap();
        }
        for r in 0..m {
            if r != pivot_row && !mat[r][col].is_zero() {
                let factor = mat[r][col];
                for c in 0..=n {
                    mat[r][c] = mat[r][c].sub(factor.mul(mat[pivot_row][c]));
                }
            }
        }
        pivot_row += 1;
    }
    for r in 0..m {
        if mat[r][..n].iter().all(|v| v.is_zero()) && !mat[r][n].is_zero() {
            return Err(ToolError::new("no_solution", "The system is inconsistent"));
        }
    }
    let mut sols = Vec::new();
    for (i, var) in vars.iter().enumerate() {
        let value = mat[i][n];
        sols.push(Solution { text: fmt_rat_solution(value), latex: fmt_rat_solution(value) });
        let _ = var;
    }
    Ok((vars, sols))
}

// ---------------------------------------------------------------------------
// Limits and series
// ---------------------------------------------------------------------------

fn parse_point(point: &str) -> Result<Expr, ToolError> {
    parse_expr(point)
}

/// Compute the limit of `e` as `var -> point`.
pub fn limit(e: &Expr, var: &str, point: &str, direction: &str) -> Result<Expr, ToolError> {
    let p_expr = parse_point(point)?;
    if let Some(r) = p_expr.as_rat() {
        let p = r.to_f64();
        // Direct substitution.
        let direct = e.eval(var, p);
        if direct.is_finite() {
            if let Some(exact) = eval_exact_at(e, var, r) {
                return Ok(Expr::Rat(exact));
            }
            return Ok(rat_from_float(direct));
        }
        // Indeterminate: apply l'Hôpital up to 4 times.
        let mut num_den = split_fraction(e);
        if let Some((mut num, mut den)) = num_den.take() {
            for _ in 0..4 {
                let n_val = num.eval(var, p);
                let d_val = den.eval(var, p);
                if n_val.is_finite() && d_val.is_finite() && d_val != 0.0 {
                    let v = n_val / d_val;
                    if v.is_finite() {
                        if let Some(exact) = eval_exact_at(&simplify(&Expr::Mul(vec![num, Expr::Pow(Box::new(den), Box::new(Expr::int(-1)))])), var, r) {
                            return Ok(Expr::Rat(exact));
                        }
                        return Ok(rat_from_float(v));
                    }
                }
                let dn = diff(&num, var);
                let dd = diff(&den, var);
                num = simplify(&dn);
                den = simplify(&dd);
            }
        }
        // Try numeric approach from both sides.
        let eps = 1e-7;
        let left = e.eval(var, p - eps);
        let right = e.eval(var, p + eps);
        if left.is_finite() && right.is_finite() && (left - right).abs() < 1e-4 {
            let v = (left + right) / 2.0;
            if v.abs() > 1e6 {
                return Ok(Expr::sym("inf"));
            }
            return Ok(rat_from_float(v));
        }
        let _ = direction;
        return Err(ToolError::new("no_limit", "The limit does not exist or could not be computed"));
    }
    let dir = normalize_direction(direction);
    if let Expr::Sym(s) = &p_expr {
        if s == "inf" || s == "-inf" {
            let sign = if s == "-inf" { -1.0 } else { 1.0 };
            // Rational functions: compare polynomial degrees.
            if let Some((num, den)) = split_fraction(e) {
                if let (Some(nc), Some(dc)) = (poly_coeffs(&num, var), poly_coeffs(&den, var)) {
                    let nd = nc.len() as i32 - 1;
                    let dd = dc.len() as i32 - 1;
                    if nd < dd {
                        return Ok(Expr::int(0));
                    }
                    if nd == dd {
                        let ratio = nc[nd as usize].div(dc[dd as usize]).unwrap();
                        return Ok(Expr::Rat(ratio));
                    }
                    return Ok(Expr::sym(if sign > 0.0 { "inf" } else { "-inf" }));
                }
            }
            // Exponential / logarithmic growth comparisons by numeric probing.
            for probe in [1e3f64, 1e5, 1e7] {
                let v = e.eval(var, sign * probe);
                if !v.is_finite() {
                    return Ok(Expr::sym(if v.is_sign_negative() { "-inf" } else { "inf" }));
                }
            }
            let v = e.eval(var, sign * 1e7);
            if v.abs() < 1e-6 {
                return Ok(Expr::int(0));
            }
            return Ok(rat_from_float(v));
        }
    }
    let _ = dir;
    Err(ToolError::new("no_limit", "Unsupported limit point"))
}

fn normalize_direction(direction: &str) -> i32 {
    match direction {
        "-" | "-1" | "left" => -1,
        "+" | "1" | "right" => 1,
        _ => 0,
    }
}

fn split_fraction(e: &Expr) -> Option<(Expr, Expr)> {
    match e {
        Expr::Mul(factors) => {
            let mut num = Vec::new();
            let mut den = Vec::new();
            for f in factors {
                if let Expr::Pow(base, exp) = f {
                    if exp.as_rat().map(|r| r.n < 0 && r.d == 1).unwrap_or(false) {
                        let power = -exp.as_rat().unwrap().n;
                        den.push(Expr::pow((**base).clone(), Expr::int(power)));
                        continue;
                    }
                }
                num.push(f.clone());
            }
            if den.is_empty() {
                None
            } else {
                Some((Expr::Mul(num), Expr::Mul(den)))
            }
        }
        Expr::Pow(base, exp) => {
            if exp.as_rat().map(|r| r.n < 0 && r.d == 1).unwrap_or(false) {
                let power = -exp.as_rat().unwrap().n;
                Some((Expr::int(1), Expr::pow((**base).clone(), Expr::int(power))))
            } else {
                None
            }
        }
        _ => None,
    }
}

fn rat_from_float(v: f64) -> Expr {
    if (v - v.round()).abs() < 1e-9 && v.abs() < 1e12 {
        return Expr::int(v.round() as i128);
    }
    for den in [2i128, 3, 4, 5, 6, 8, 10, 12, 100] {
        let scaled = v * den as f64;
        if (scaled - scaled.round()).abs() < 1e-7 {
            return Expr::rat(scaled.round() as i128, den);
        }
    }
    Expr::Rat(Rat::parse_decimal(&format!("{:.10}", v)).unwrap_or(Rat::int(0)))
}

/// Evaluate an expression exactly when every function value at the point is
/// rational (0, 1, -1 ...); returns `None` otherwise.
fn eval_exact_at(e: &Expr, var: &str, value: Rat) -> Option<Rat> {
    match e {
        Expr::Rat(r) => Some(*r),
        Expr::Sym(s) => match s.as_str() {
            "pi" | "e" | "tau" | "inf" => None,
            name if name == var => Some(value),
            _ => None,
        },
        Expr::Add(items) => {
            let mut sum = Rat::zero();
            for item in items {
                sum = sum.add(eval_exact_at(item, var, value)?);
            }
            Some(sum)
        }
        Expr::Mul(items) => {
            let mut prod = Rat::one();
            for item in items {
                prod = prod.mul(eval_exact_at(item, var, value)?);
            }
            Some(prod)
        }
        Expr::Pow(b, x) => {
            let bv = eval_exact_at(b, var, value)?;
            let xv = eval_exact_at(x, var, value)?;
            if xv.is_int() && xv.n.abs() < 64 {
                bv.pow_i32(xv.n as i32)
            } else if xv.d == 2 {
                rat_sqrt(bv)?.pow_i32(xv.n as i32)
            } else {
                None
            }
        }
        Expr::Func(name, args) => {
            if args.len() != 1 {
                return None;
            }
            let u = eval_exact_at(&args[0], var, value)?;
            let uf = u.to_f64();
            let v = eval_func_f64(name, &[uf]);
            if v.is_finite() && (v - v.round()).abs() < 1e-12 {
                // Only trust exact integer values from known identities.
                match name.as_str() {
                    "sin" | "tan" | "asin" | "atan" | "sinh" | "tanh" | "asinh" | "atanh" | "exp" | "ln" | "sqrt" | "cbrt" => {
                        if v == 0.0 || v == 1.0 || v == -1.0 {
                            return Some(Rat::int(v as i128));
                        }
                        return None;
                    }
                    "cos" | "cosh" | "abs" => {
                        if v == 0.0 || v == 1.0 || v == -1.0 {
                            return Some(Rat::int(v as i128));
                        }
                        return None;
                    }
                    _ => return None,
                }
            }
            None
        }
    }
}

/// Taylor series of `e` around `point` up to `order - 1`, plus the `O(...)`
/// remainder. Returns the polynomial expression and the coefficient list.
pub fn series(e: &Expr, var: &str, point: &str, order: usize) -> Result<(Expr, Vec<Rat>), ToolError> {
    let p_expr = parse_expr(point)?;
    let p = p_expr
        .as_rat()
        .ok_or_else(|| ToolError::invalid("Series point must be a rational number"))?;
    let order = order.clamp(1, 20);
    let mut coeffs: Vec<Rat> = Vec::new();
    let mut current = e.clone();
    let mut factorial: i128 = 1;
    for n in 0..order {
        if n > 0 {
            factorial *= n as i128;
        }
        let value = match eval_exact_at(&current, var, p) {
            Some(v) => v,
            None => {
                let approx = current.eval(var, p.to_f64());
                if !approx.is_finite() {
                    return Err(ToolError::new("math_error", "Series coefficient is undefined at the expansion point"));
                }
                Rat::parse_decimal(&format!("{:.12}", approx)).unwrap_or(Rat::zero())
            }
        };
        coeffs.push(value.div(Rat::int(factorial)).unwrap_or(Rat::zero()));
        current = simplify(&diff(&current, var));
    }
    // Build the polynomial in (x - p).
    let mut terms = Vec::new();
    for (n, c) in coeffs.iter().enumerate() {
        if c.is_zero() {
            continue;
        }
        let shifted = Expr::Add(vec![Expr::sym(var), Expr::int(-p.n)]);
        let power = if n == 0 {
            Expr::int(1)
        } else if p.is_zero() {
            Expr::pow(Expr::sym(var), Expr::int(n as i128))
        } else {
            Expr::pow(shifted, Expr::int(n as i128))
        };
        terms.push(simplify_mul(vec![Expr::Rat(*c), power]));
    }
    let poly = simplify_add(terms);
    Ok((poly, coeffs))
}

/// Series display string in the `1 + x + x**2/2 + O(x**4)` form.
pub fn series_display(poly: &Expr, var: &str, order: usize) -> String {
    let body = to_plain(poly);
    if order == 0 {
        return body;
    }
    format!("{body} + O({var}**{order})")
}

// ---------------------------------------------------------------------------
// Formatting
// ---------------------------------------------------------------------------

fn needs_parens_plain(e: &Expr) -> bool {
    match e {
        Expr::Add(_) => true,
        Expr::Mul(_) => true,
        Expr::Rat(r) => r.n < 0 || r.d != 1,
        _ => false,
    }
}

/// Plain SymPy-style text (`x**2 + 5*x`, `sin(x)`).
pub fn to_plain(e: &Expr) -> String {
    match e {
        Expr::Rat(r) => r.to_string(),
        Expr::Sym(s) => s.clone(),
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
        Expr::Mul(items) => format_mul_plain(items),
        Expr::Pow(b, x) => {
            let base = if matches!(**b, Expr::Add(_) | Expr::Mul(_) | Expr::Rat(_)) {
                format!("({})", to_plain(b))
            } else {
                to_plain(b)
            };
            let exp = if matches!(**x, Expr::Add(_) | Expr::Mul(_)) || x.as_rat().map(|r| r.d != 1 || r.n < 0).unwrap_or(false) {
                format!("({})", to_plain(x))
            } else {
                to_plain(x)
            };
            format!("{base}**{exp}")
        }
        Expr::Func(name, args) => {
            let inner: Vec<String> = args.iter().map(to_plain).collect();
            format!("{name}({})", inner.join(", "))
        }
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
                    return (true, format_mul_plain(&rest));
                }
            }
            (false, format_mul_plain(items))
        }
        other => (false, to_plain(other)),
    }
}

fn format_mul_plain(items: &[Expr]) -> String {
    let mut coeff = Rat::one();
    let mut rest: Vec<&Expr> = Vec::new();
    let mut first_rat = false;
    for (i, f) in items.iter().enumerate() {
        if let Expr::Rat(r) = f {
            coeff = coeff.mul(*r);
            if i == 0 {
                first_rat = true;
            }
        } else {
            rest.push(f);
        }
    }
    let _ = first_rat;
    if rest.is_empty() {
        return coeff.to_string();
    }
    if coeff.n == 1 && coeff.d == 1 {
        return rest
            .iter()
            .map(|f| {
                if needs_parens_plain(f) {
                    format!("({})", to_plain(f))
                } else {
                    to_plain(f)
                }
            })
            .collect::<Vec<_>>()
            .join("*");
    }
    let rest_text = rest
        .iter()
        .map(|f| {
            if needs_parens_plain(f) {
                format!("({})", to_plain(f))
            } else {
                to_plain(f)
            }
        })
        .collect::<Vec<_>>()
        .join("*");
    if coeff.d == 1 {
        if coeff.n == 1 {
            rest_text
        } else if coeff.n == -1 {
            format!("-{rest_text}")
        } else {
            format!("{}*{rest_text}", coeff.n)
        }
    } else if coeff.n == 1 {
        format!("{rest_text}/{}", coeff.d)
    } else if coeff.n == -1 {
        format!("-{rest_text}/{}", coeff.d)
    } else {
        format!("{}*{rest_text}/{}", coeff.n, coeff.d)
    }
}

fn needs_parens_latex(e: &Expr) -> bool {
    matches!(e, Expr::Add(_) | Expr::Mul(_) | Expr::Rat(_))
}

/// LaTeX rendering of an expression.
pub fn to_latex(e: &Expr) -> String {
    match e {
        Expr::Rat(r) => {
            if r.d == 1 {
                r.n.to_string()
            } else {
                format!("\\frac{{{}}}{{{}}}", r.n, r.d)
            }
        }
        Expr::Sym(s) => match s.as_str() {
            "pi" => "\\pi".to_string(),
            "tau" => "\\tau".to_string(),
            "inf" => "\\infty".to_string(),
            other => other.to_string(),
        },
        Expr::Add(items) => {
            let mut out = String::new();
            for (i, term) in items.iter().enumerate() {
                let (neg, body) = split_sign_latex(term);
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
        Expr::Mul(items) => format_mul_latex(items),
        Expr::Pow(b, x) => {
            let base = if needs_parens_latex(b) {
                format!("\\left({}\\right)", to_latex(b))
            } else {
                to_latex(b)
            };
            format!("{base}^{{{}}}", to_latex(x))
        }
        Expr::Func(name, args) => {
            let inner: Vec<String> = args.iter().map(|a| format!("\\left({} \\right)", to_latex(a))).collect();
            match name.as_str() {
                "sqrt" => format!("\\sqrt{{{}}}", args.iter().map(to_latex).collect::<Vec<_>>().join(", ")),
                "abs" => format!("\\left|{} \\right|", args.iter().map(to_latex).collect::<Vec<_>>().join(", ")),
                "exp" => format!("e^{{{}}}", args.iter().map(to_latex).collect::<Vec<_>>().join(", ")),
                "sin" | "cos" | "tan" | "cot" | "sec" | "csc" | "asin" | "acos" | "atan" | "sinh" | "cosh"
                | "tanh" | "ln" | "log" | "log10" | "log2" => {
                    format!("\\{}{}", name, inner.join(" "))
                }
                other => format!("\\mathrm{{{other}}}{}", inner.join(" ")),
            }
        }
    }
}

fn split_sign_latex(e: &Expr) -> (bool, String) {
    match e {
        Expr::Rat(r) if r.n < 0 => (true, Rat { n: -r.n, d: r.d }.to_latex_owned()),
        Expr::Mul(items) => {
            if let Some(Expr::Rat(r)) = items.first() {
                if r.n < 0 {
                    let mut rest = items.clone();
                    rest[0] = Expr::Rat(Rat { n: -r.n, d: r.d });
                    return (true, format_mul_latex(&rest));
                }
            }
            (false, format_mul_latex(items))
        }
        other => (false, to_latex(other)),
    }
}

trait RatLatexExt {
    fn to_latex_owned(&self) -> String;
}

impl RatLatexExt for Rat {
    fn to_latex_owned(&self) -> String {
        if self.d == 1 {
            self.n.to_string()
        } else {
            format!("\\frac{{{}}}{{{}}}", self.n, self.d)
        }
    }
}

fn format_mul_latex(items: &[Expr]) -> String {
    let mut coeff = Rat::one();
    let mut rest: Vec<&Expr> = Vec::new();
    for f in items {
        match f {
            Expr::Rat(r) => coeff = coeff.mul(*r),
            other => rest.push(other),
        }
    }
    if rest.is_empty() {
        return coeff.to_latex_owned();
    }
    let rest_text = rest
        .iter()
        .map(|f| {
            if needs_parens_latex(f) {
                format!("\\left({}\\right)", to_latex(f))
            } else {
                to_latex(f)
            }
        })
        .collect::<Vec<_>>()
        .join(" ");
    if coeff.n == 1 && coeff.d == 1 {
        rest_text
    } else if coeff.n == 1 {
        format!("\\frac{{{rest_text}}}{{{}}}", coeff.d)
    } else if coeff.n == -1 && coeff.d == 1 {
        format!("-{rest_text}")
    } else if coeff.d == 1 {
        format!("{} {rest_text}", coeff.n)
    } else if coeff.n == -1 {
        format!("-\\frac{{{rest_text}}}{{{}}}", coeff.d)
    } else {
        format!("\\frac{{{} {rest_text}}}{{{}}}", coeff.n, coeff.d)
    }
}
