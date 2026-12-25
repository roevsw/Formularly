//! Exact calculator, number bases and physical constants.

use crate::engine::ToolError;
use crate::native::data;
use crate::native::rat::{format_scientific, Rat};
use crate::tools::{arg_f64, arg_i64, arg_str, fmt_sig, require_text};
use serde_json::{json, Map, Value};

// ---------------------------------------------------------------------------
// Exact values
// ---------------------------------------------------------------------------

#[derive(Clone, Debug)]
pub enum Val {
    Rat(Rat),
    /// Rational multiple of pi.
    Pi(Rat),
    /// e raised to a rational power.
    E(Rat),
    Float(f64),
    Complex(Rat, Rat),
}

impl Val {
    fn as_f64(&self) -> Option<f64> {
        match self {
            Val::Rat(r) => Some(r.to_f64()),
            Val::Pi(r) => Some(r.to_f64() * std::f64::consts::PI),
            Val::E(r) => Some(r.to_f64().exp()),
            Val::Float(f) => Some(*f),
            Val::Complex(_, _) => None,
        }
    }

    fn is_complex(&self) -> bool {
        matches!(self, Val::Complex(_, _))
    }

}

fn pi_of(r: Rat) -> Val {
    // Reduce modulo 2.
    let two = Rat::int(2);
    let q = Rat::new(r.n.div_euclid(r.d * 2), 1);
    let rem = r.sub(Rat::int(q.n).mul(two));
    Val::Pi(rem)
}

fn add(a: Val, b: Val) -> Result<Val, ToolError> {
    Ok(match (a, b) {
        (Val::Rat(x), Val::Rat(y)) => Val::Rat(x.add(y)),
        (Val::Pi(x), Val::Pi(y)) => pi_of(x.add(y)),
        (Val::E(x), Val::E(y)) => Val::E(x.add(y)),
        (Val::Complex(a, b), Val::Complex(c, d)) => Val::Complex(a.add(c), b.add(d)),
        (Val::Complex(a, b), Val::Rat(c)) => Val::Complex(a.add(c), b),
        (Val::Rat(c), Val::Complex(a, b)) => Val::Complex(a.add(c), b),
        (x, y) => Val::Float(x.as_f64().unwrap_or(f64::NAN) + y.as_f64().unwrap_or(f64::NAN)),
    })
}

fn mul(a: Val, b: Val) -> Result<Val, ToolError> {
    Ok(match (a, b) {
        (Val::Rat(x), Val::Rat(y)) => Val::Rat(x.mul(y)),
        (Val::Pi(x), Val::Rat(y)) | (Val::Rat(y), Val::Pi(x)) => pi_of(x.mul(y)),
        (Val::E(x), Val::Rat(y)) | (Val::Rat(y), Val::E(x)) => Val::E(x.mul(y)),
        (Val::E(x), Val::E(y)) => Val::E(x.add(y)),
        (Val::Complex(a, b), Val::Rat(c)) | (Val::Rat(c), Val::Complex(a, b)) => Val::Complex(a.mul(c), b.mul(c)),
        (Val::Complex(a, b), Val::Complex(c, d)) => Val::Complex(a.mul(c).sub(b.mul(d)), a.mul(d).add(b.mul(c))),
        (x, y) => Val::Float(x.as_f64().unwrap_or(f64::NAN) * y.as_f64().unwrap_or(f64::NAN)),
    })
}

fn div(a: Val, b: Val) -> Result<Val, ToolError> {
    let zero = match &b {
        Val::Rat(r) => r.is_zero(),
        Val::Float(f) => *f == 0.0,
        Val::Complex(r, i) => r.is_zero() && i.is_zero(),
        _ => false,
    };
    if zero {
        return Err(ToolError::new("division_by_zero", "Division by zero"));
    }
    Ok(match (a, b) {
        (Val::Rat(x), Val::Rat(y)) => Val::Rat(x.div(y).unwrap()),
        (Val::Pi(x), Val::Rat(y)) => Val::Pi(x.div(y).unwrap()),
        (Val::E(x), Val::Rat(y)) => Val::E(x.div(y).unwrap()),
        (Val::Complex(a, b), Val::Rat(c)) => Val::Complex(a.div(c).unwrap(), b.div(c).unwrap()),
        (Val::Rat(c), Val::Complex(a, b)) => {
            let denom = a.mul(a).add(b.mul(b));
            Val::Complex(c.mul(a).div(denom).unwrap(), c.mul(b).neg().div(denom).unwrap())
        }
        (Val::Complex(xa, xb), Val::Complex(ya, yb)) => {
            let denom = ya.mul(ya).add(yb.mul(yb));
            Val::Complex(
                xa.mul(ya).add(xb.mul(yb)).div(denom).unwrap(),
                xb.mul(ya).sub(xa.mul(yb)).div(denom).unwrap(),
            )
        }
        (x, y) => Val::Float(x.as_f64().unwrap_or(f64::NAN) / y.as_f64().unwrap_or(f64::NAN)),
    })
}

fn neg(a: Val) -> Val {
    match a {
        Val::Rat(r) => Val::Rat(r.neg()),
        Val::Pi(r) => Val::Pi(r.neg()),
        Val::E(r) => Val::E(r.neg()),
        Val::Float(f) => Val::Float(-f),
        Val::Complex(r, i) => Val::Complex(r.neg(), i.neg()),
    }
}

fn int_root(n: i128, k: i32) -> Option<i128> {
    if n < 0 {
        return None;
    }
    if k <= 0 {
        return None;
    }
    if k == 1 {
        return Some(n);
    }
    let mut lo = 0i128;
    let mut hi = n.min(1 << 62) + 1;
    while lo + 1 < hi {
        let mid = (lo + hi) / 2;
        match mid.checked_pow(k as u32) {
            Some(v) if v <= n => lo = mid,
            _ => hi = mid,
        }
    }
    if lo.checked_pow(k as u32) == Some(n) { Some(lo) } else { None }
}

fn rat_pow(base: Rat, exp: Rat) -> Result<Val, ToolError> {
    if exp.is_int() && exp.n.abs() <= 1000 {
        if base.is_zero() && exp.n < 0 {
            return Err(ToolError::new("division_by_zero", "Division by zero"));
        }
        return Ok(Val::Rat(base.pow_i32(exp.n as i32).unwrap_or(Rat::zero())));
    }
    // Rational exponent p/q: exact root when possible.
    if base.n >= 0 && exp.d.abs() <= 12 {
        if let (Some(nr), Some(dr)) = (int_root(base.n, exp.d as i32), int_root(base.d, exp.d as i32)) {
            let root = Rat::new(nr, dr);
            if let Some(v) = root.pow_i32(exp.n as i32) {
                return Ok(Val::Rat(v));
            }
        }
    }
    if base.n < 0 {
        // Odd roots of negative numbers.
        if exp.d % 2 == 1 && exp.d.abs() <= 12 {
            if let (Some(nr), Some(dr)) = (int_root(-base.n, exp.d as i32), int_root(base.d, exp.d as i32)) {
                let root = Rat::new(-nr, dr);
                if let Some(v) = root.pow_i32(exp.n as i32) {
                    return Ok(Val::Rat(v));
                }
            }
            return Ok(Val::Float(-((-base.to_f64()).powf(exp.to_f64()))));
        }
        // Even root of a negative number: complex result.
        if exp.d % 2 == 0 {
            let mag = (base.to_f64().abs()).powf(exp.to_f64());
            return Ok(Val::Complex(Rat::zero(), Rat::parse_decimal(&format!("{mag:.12}")).unwrap_or(Rat::int(0))));
        }
    }
    let v = base.to_f64().powf(exp.to_f64());
    Ok(Val::Float(v))
}

fn pow(a: Val, b: Val) -> Result<Val, ToolError> {
    match (a, b) {
        (Val::Rat(x), Val::Rat(y)) => rat_pow(x, y),
        (Val::E(x), Val::Rat(y)) => Ok(Val::E(x.mul(y))),
        (Val::E(x), Val::E(_)) => Ok(Val::Float(x.to_f64().exp().powf(std::f64::consts::E))),
        (x, y) => {
            let base = x.as_f64().unwrap_or(f64::NAN);
            let exp = y.as_f64().unwrap_or(f64::NAN);
            let v = base.powf(exp);
            if v.is_finite() {
                Ok(Val::Float(v))
            } else if base < 0.0 && exp.fract() != 0.0 {
                Ok(Val::Complex(Rat::zero(), Rat::parse_decimal(&format!("{:.12}", (-base).powf(exp))).unwrap_or(Rat::int(0))))
            } else {
                Err(ToolError::new("math_error", "Undefined or non-finite arithmetic result"))
            }
        }
    }
}

fn factorial(i: &Val) -> Result<Val, ToolError> {
    match i {
        Val::Rat(r) if r.is_int() && r.n >= 0 => {
            if r.n <= 33 {
                let mut acc: i128 = 1;
                for k in 2..=r.n {
                    acc *= k;
                }
                Ok(Val::Rat(Rat::int(acc)))
            } else {
                let v = (1..=r.n).map(|k| k as f64).product::<f64>();
                Ok(Val::Float(v))
            }
        }
        other => {
            let v = crate::native::cas::eval_func_f64("gamma", &[other.as_f64().unwrap_or(f64::NAN) + 1.0]);
            Ok(Val::Float(v))
        }
    }
}

fn to_rat(v: &Val) -> Option<Rat> {
    match v {
        Val::Rat(r) => Some(*r),
        _ => None,
    }
}

// ---------------------------------------------------------------------------
// Trigonometry tables
// ---------------------------------------------------------------------------

/// Exact sin/cos/tan for rational multiples of pi.
fn trig_pi(name: &str, c: Rat) -> Option<Val> {
    let reduced = pi_of(c);
    let Val::Pi(c) = reduced else { return None };
    // c in [0, 2): key = (numerator, denominator) in lowest terms
    let (n, d) = (c.n, c.d);
    let sin: Option<(i128, i128)> = match (n, d) {
        (0, 1) => Some((0, 1)),
        (1, 6) | (5, 6) => Some((1, 2)),
        (1, 2) => Some((1, 1)),
        (7, 6) | (11, 6) => Some((-1, 2)),
        (3, 2) => Some((-1, 1)),
        (1, 1) | (2, 1) => Some((0, 1)),
        _ => return None,
    };
    let cos: Option<(i128, i128)> = match (n, d) {
        (0, 1) => Some((1, 1)),
        (1, 3) | (5, 3) => Some((1, 2)),
        (2, 3) | (4, 3) => Some((-1, 2)),
        (1, 2) | (3, 2) => Some((0, 1)),
        (1, 1) | (2, 1) => Some((-1, 1)),
        _ => return None,
    };
    match name {
        "sin" => sin.map(|(a, b)| Val::Rat(Rat::new(a, b))),
        "cos" => cos.map(|(a, b)| Val::Rat(Rat::new(a, b))),
        "tan" => {
            let s = sin?;
            let cc = cos?;
            if cc.0 == 0 {
                None
            } else {
                Some(Val::Rat(Rat::new(s.0 * cc.1, s.1 * cc.0)))
            }
        }
        _ => None,
    }
}

fn inverse_exact_radians(v: f64, name: &str) -> Option<Val> {
    let deg = match name {
        "asin" | "arcsin" => v.to_degrees(),
        "acos" | "arccos" => v.to_degrees(),
        "atan" | "arctan" => v.to_degrees(),
        _ => return None,
    };
    let rounded = deg.round();
    if (deg - rounded).abs() < 1e-9 {
        // deg = k * 180 / pi * arg -> multiples of 30/45/60/90 are rational fractions of pi
        let c = Rat::new(rounded as i128, 180);
        if [1i128, 2, 3, 4, 6, 1, 5, 0].contains(&c.d) || c.d == 1 {
            return Some(Val::Pi(c));
        }
    }
    None
}

// ---------------------------------------------------------------------------
// Tokenizer and parser
// ---------------------------------------------------------------------------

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

#[derive(Clone, Copy, PartialEq)]
enum AngleMode {
    Rad,
    Deg,
    Grad,
}

struct Parser<'a> {
    toks: Vec<Tok>,
    pos: usize,
    angle: AngleMode,
    variables: &'a [(String, Val)],
    _complex_mode: bool,
    seed: &'a mut u64,
}

fn preprocess(text: &str) -> Result<String, ToolError> {
    let mut s = text.trim().to_string();
    if s.chars().count() > crate::tools::MAX_INPUT_CHARS {
        return Err(ToolError::new("input_too_long", format!("Input too long ({} > {} characters)", s.chars().count(), crate::tools::MAX_INPUT_CHARS)));
    }
    if s.starts_with("$$") && s.ends_with("$$") && s.len() >= 4 {
        s = s[2..s.len() - 2].to_string();
    } else if s.starts_with('$') && s.ends_with('$') && s.len() >= 2 {
        s = s[1..s.len() - 1].to_string();
    }
    let s = s.trim();
    if s.is_empty() {
        return Err(ToolError::invalid("Empty expression"));
    }
    // Superscript runs -> ^(...)
    let chars: Vec<char> = s.chars().collect();
    let mut out = String::new();
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        let digit = match c {
            '⁰' => Some('0'), '¹' => Some('1'), '²' => Some('2'), '³' => Some('3'), '⁴' => Some('4'),
            '⁵' => Some('5'), '⁶' => Some('6'), '⁷' => Some('7'), '⁸' => Some('8'), '⁹' => Some('9'),
            '⁻' => Some('-'), '⁺' => Some('+'),
            _ => None,
        };
        if let Some(d) = digit {
            let mut body = String::new();
            while i < chars.len() {
                let c = chars[i];
                let dd = match c {
                    '⁰' => Some('0'), '¹' => Some('1'), '²' => Some('2'), '³' => Some('3'), '⁴' => Some('4'),
                    '⁵' => Some('5'), '⁶' => Some('6'), '⁷' => Some('7'), '⁸' => Some('8'), '⁹' => Some('9'),
                    '⁻' => Some('-'), '⁺' => Some('+'),
                    _ => None,
                };
                match dd {
                    Some(x) => {
                        body.push(x);
                        i += 1;
                    }
                    None => break,
                }
            }
            out.push_str(&format!("^({body})"));
            if d == '+' || d == '-' {
                // sign was part of the run
            }
            continue;
        }
        let mapped = match c {
            '×' | '·' | '⋅' | '∙' => Some('*'),
            '÷' => Some('/'),
            '−' | '–' | '—' => Some('-'),
            '\u{a0}' | '\u{2009}' | '\u{200b}' => None,
            other => Some(other),
        };
        if let Some(m) = mapped {
            out.push(m);
        }
        i += 1;
    }
    let out = out
        .replace('π', "pi")
        .replace('τ', "tau")
        .replace('∞', "inf")
        .replace('√', "sqrt ")
        .replace('∛', "cbrt ")
        .replace('∜', "root4 ")
        .replace('°', "*(pi/180)")
        .replace("**", "^");
    Ok(out.trim().to_string())
}

fn lex(text: &str) -> Result<Vec<Tok>, ToolError> {
    let chars: Vec<char> = text.chars().collect();
    let mut toks = Vec::new();
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        if c.is_whitespace() {
            i += 1;
            continue;
        }
        if c == '0' && i + 1 < chars.len() && matches!(chars[i + 1], 'x' | 'X' | 'b' | 'B' | 'o' | 'O') {
            let base = match chars[i + 1].to_ascii_lowercase() {
                'x' => 16,
                'b' => 2,
                _ => 8,
            };
            let start = i + 2;
            let mut j = start;
            while j < chars.len() && chars[j].is_digit(base) {
                j += 1;
            }
            if j == start {
                return Err(ToolError::parse(format!("Invalid base-{base} literal at position {}", i + 1)));
            }
            let digits: String = chars[start..j].iter().collect();
            let value = i128::from_str_radix(&digits, base)
                .map_err(|_| ToolError::parse("Integer literal is too large"))?;
            toks.push(Tok::Num(value.to_string()));
            i = j;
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
            '+' | '-' | '*' | '/' | '^' | '!' | '%' => toks.push(Tok::Op(c)),
            '|' => toks.push(Tok::Op('|')),
            other => {
                return Err(ToolError::new("parse_error", format!("Unexpected character '{other}' at position {}", i + 1)));
            }
        }
        i += 1;
    }
    toks.push(Tok::End);
    Ok(toks)
}

impl<'a> Parser<'a> {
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

    fn parse_expr(&mut self) -> Result<Val, ToolError> {
        let mut left = self.parse_term()?;
        loop {
            if self.eat_op('+') {
                let right = self.parse_term()?;
                left = add(left, right)?;
            } else if self.eat_op('-') {
                let right = self.parse_term()?;
                left = add(left, neg(right))?;
            } else {
                break;
            }
        }
        Ok(left)
    }

    fn starts_primary(&self) -> bool {
        matches!(self.peek(), Tok::Num(_) | Tok::Ident(_) | Tok::LParen | Tok::Op('|'))
    }

    fn parse_term(&mut self) -> Result<Val, ToolError> {
        let mut left = self.parse_unary()?;
        loop {
            if self.eat_op('*') {
                let right = self.parse_unary()?;
                left = mul(left, right)?;
            } else if self.eat_op('/') {
                let right = self.parse_unary()?;
                left = div(left, right)?;
            } else if self.eat_op('%') {
                let right = self.parse_unary()?;
                left = modulo(left, right)?;
            } else if self.starts_primary() {
                let right = self.parse_unary()?;
                left = mul(left, right)?;
            } else {
                break;
            }
        }
        Ok(left)
    }

    fn parse_unary(&mut self) -> Result<Val, ToolError> {
        if self.eat_op('-') {
            return Ok(neg(self.parse_unary()?));
        }
        if self.eat_op('+') {
            return self.parse_unary();
        }
        self.parse_power()
    }

    fn parse_power(&mut self) -> Result<Val, ToolError> {
        let base = self.parse_postfix()?;
        if self.eat_op('^') {
            let exp = self.parse_unary()?;
            return pow(base, exp);
        }
        Ok(base)
    }

    fn parse_postfix(&mut self) -> Result<Val, ToolError> {
        let mut v = self.parse_primary()?;
        while self.eat_op('!') {
            v = factorial(&v)?;
        }
        Ok(v)
    }

    fn parse_primary(&mut self) -> Result<Val, ToolError> {
        match self.next() {
            Tok::Num(text) => {
                let r = Rat::parse_decimal(&text).ok_or_else(|| ToolError::parse(format!("Invalid number '{text}'")))?;
                Ok(Val::Rat(r))
            }
            Tok::Ident(name) => self.parse_ident(&name),
            Tok::LParen => {
                let v = self.parse_expr()?;
                match self.next() {
                    Tok::RParen => Ok(v),
                    _ => Err(ToolError::parse("Missing closing parenthesis")),
                }
            }
            Tok::Op('|') => {
                let v = self.parse_expr()?;
                if !self.eat_op('|') {
                    return Err(ToolError::parse("Missing closing |"));
                }
                abs_val(v)
            }
            other => Err(ToolError::parse(format!("Unexpected token {other:?}"))),
        }
    }

    fn parse_args(&mut self) -> Result<Vec<Val>, ToolError> {
        let mut args = Vec::new();
        if matches!(self.peek(), Tok::RParen) {
            self.next();
            return Ok(args);
        }
        loop {
            args.push(self.parse_expr()?);
            if matches!(self.peek(), Tok::Comma) {
                self.next();
                continue;
            }
            break;
        }
        match self.next() {
            Tok::RParen => Ok(args),
            _ => Err(ToolError::parse("Missing closing parenthesis")),
        }
    }

    fn parse_ident(&mut self, name: &str) -> Result<Val, ToolError> {
        let lower = name.to_ascii_lowercase();
        if matches!(self.peek(), Tok::LParen) {
            self.next();
            let args = self.parse_args()?;
            return self.call_function(&lower, args);
        }
        match lower.as_str() {
            "pi" => return Ok(Val::Pi(Rat::one())),
            "tau" => return Ok(Val::Pi(Rat::int(2))),
            "e" => return Ok(Val::E(Rat::one())),
            "i" => return Ok(Val::Complex(Rat::zero(), Rat::one())),
            "inf" | "infinity" | "oo" => return Ok(Val::Float(f64::INFINITY)),
            _ => {}
        }
        if let Some((_, v)) = self.variables.iter().find(|(k, _)| k == name || k.eq_ignore_ascii_case(name)) {
            return Ok(v.clone());
        }
        // Function without parentheses: sqrt 2, sin pi
        if is_function_name(&lower) {
            let arg = self.parse_unary()?;
            return self.call_function(&lower, vec![arg]);
        }
        Err(ToolError::new("parse_error", format!("Unknown symbol: {name}")))
    }

    fn call_function(&mut self, name: &str, args: Vec<Val>) -> Result<Val, ToolError> {
        let canonical = match name {
            "arcsin" => "asin",
            "arccos" => "acos",
            "arctan" => "atan",
            "arccot" => "acot",
            "arcsec" => "asec",
            "arccsc" => "acsc",
            "arcsinh" => "asinh",
            "arccosh" => "acosh",
            "arctanh" => "atanh",
            "ceiling" => "ceil",
            "nthroot" => "root",
            "binomial" | "combinations" => "ncr",
            "permutations" => "npr",
            "stddev" => "stdev",
            "normpdf" => "normalpdf",
            "normcdf" => "normalcdf",
            "conjugate" => "conj",
            "to_deg" => "to_degrees",
            "to_rad" => "to_radians",
            "to_grad" => "to_gradians",
            "random" => "rand",
            other => other,
        };
        let arity = |n: usize| -> Result<(), ToolError> {
            if args.len() != n {
                Err(ToolError::invalid(format!("{canonical} expects {n} argument(s)")))
            } else {
                Ok(())
            }
        };
        let first = || args.first().cloned().unwrap_or(Val::Rat(Rat::zero()));
        match canonical {
            "sin" | "cos" | "tan" | "cot" | "sec" | "csc" => {
                arity(1)?;
                let a = first();
                if let Val::Pi(c) = a {
                    if let Some(v) = trig_pi(canonical, c) {
                        return Ok(v);
                    }
                }
                // Convert the angle to radians numerically.
                let x = a.as_f64().unwrap_or(f64::NAN);
                let rad = match self.angle {
                    AngleMode::Rad => x,
                    AngleMode::Deg => x.to_radians(),
                    AngleMode::Grad => x * std::f64::consts::PI / 200.0,
                };
                // Exact values for degrees/grads that land on pi multiples.
                if matches!(self.angle, AngleMode::Deg | AngleMode::Grad) && a.rat_like() {
                    let r = a.to_rational().unwrap();
                    let c = match self.angle {
                        AngleMode::Deg => r.div(Rat::int(180)).unwrap(),
                        AngleMode::Grad => r.div(Rat::int(200)).unwrap(),
                        _ => r,
                    };
                    if let Some(v) = trig_pi(canonical, c) {
                        return Ok(v);
                    }
                }
                let v = match canonical {
                    "sin" => rad.sin(),
                    "cos" => rad.cos(),
                    "tan" => rad.tan(),
                    "cot" => 1.0 / rad.tan(),
                    "sec" => 1.0 / rad.cos(),
                    _ => 1.0 / rad.sin(),
                };
                if !v.is_finite() {
                    return Err(ToolError::new("math_error", "Undefined trigonometric value"));
                }
                // Snap to exact rationals when numerically exact.
                if let Some(r) = snap_rational(v) {
                    return Ok(Val::Rat(r));
                }
                Ok(Val::Float(v))
            }
            "asin" | "acos" | "atan" | "acot" | "asec" | "acsc" | "atan2" => {
                let vals: Vec<f64> = args.iter().map(|v| v.as_f64().unwrap_or(f64::NAN)).collect();
                let x = vals.first().copied().unwrap_or(f64::NAN);
                let raw = match canonical {
                    "asin" => x.asin(),
                    "acos" => x.acos(),
                    "atan" => x.atan(),
                    "acot" => (1.0 / x).atan(),
                    "asec" => (1.0 / x).acos(),
                    "acsc" => (1.0 / x).asin(),
                    _ => {
                        if vals.len() < 2 {
                            return Err(ToolError::invalid("atan2 expects 2 arguments"));
                        }
                        vals[0].atan2(vals[1])
                    }
                };
                if !raw.is_finite() {
                    return Err(ToolError::new("math_error", "Undefined inverse trigonometric value"));
                }
                match self.angle {
                    AngleMode::Deg | AngleMode::Grad => {
                        let deg = raw.to_degrees();
                        let out = if self.angle == AngleMode::Grad { deg * 200.0 / 180.0 } else { deg };
                        if (out - out.round()).abs() < 1e-9 && (out.round() as i64) % 15 == 0 {
                            return Ok(Val::Rat(Rat::int(out.round() as i128)));
                        }
                        Ok(Val::Float(out))
                    }
                    AngleMode::Rad => {
                        if let Some(v) = inverse_exact_radians(raw, canonical) {
                            return Ok(v);
                        }
                        Ok(Val::Float(raw))
                    }
                }
            }
            "sinh" | "cosh" | "tanh" => {
                arity(1)?;
                let x = first().as_f64().unwrap_or(f64::NAN);
                let v = match canonical {
                    "sinh" => x.sinh(),
                    "cosh" => x.cosh(),
                    _ => x.tanh(),
                };
                if let Some(r) = snap_rational(v) {
                    Ok(Val::Rat(r))
                } else {
                    Ok(Val::Float(v))
                }
            }
            "asinh" | "acosh" | "atanh" => {
                arity(1)?;
                let x = first().as_f64().unwrap_or(f64::NAN);
                let v = match canonical {
                    "asinh" => x.asinh(),
                    "acosh" => x.acosh(),
                    _ => x.atanh(),
                };
                Ok(Val::Float(v))
            }
            "exp" => {
                arity(1)?;
                match first() {
                    Val::Rat(r) => Ok(Val::E(r)),
                    other => Ok(Val::Float(other.as_f64().unwrap_or(f64::NAN).exp())),
                }
            }
            "ln" | "log" | "log10" | "log2" => {
                if canonical == "ln" {
                    arity(1)?;
                    match first() {
                        Val::E(r) => Ok(Val::Rat(r)),
                        Val::Rat(r) if r == Rat::one() => Ok(Val::Rat(Rat::zero())),
                        other => Ok(Val::Float(other.as_f64().unwrap_or(f64::NAN).ln())),
                    }
                } else if canonical == "log" && args.len() == 2 {
                    let x = args[0].as_f64().unwrap_or(f64::NAN);
                    let b = args[1].as_f64().unwrap_or(f64::NAN);
                    if let Some(r) = exact_log(x, b) {
                        return Ok(Val::Rat(r));
                    }
                    Ok(Val::Float(x.ln() / b.ln()))
                } else {
                    arity(1)?;
                    let x = first().as_f64().unwrap_or(f64::NAN);
                    let base = if canonical == "log2" { 2.0 } else { 10.0 };
                    if let Some(r) = exact_log(x, base) {
                        return Ok(Val::Rat(r));
                    }
                    Ok(Val::Float(if canonical == "log2" { x.log2() } else { x.log10() }))
                }
            }
            "sqrt" | "cbrt" | "root4" | "root" => {
                let x = first();
                let n = if canonical == "sqrt" {
                    2
                } else if canonical == "cbrt" {
                    3
                } else if canonical == "root4" {
                    4
                } else if args.len() == 2 {
                    args[1].as_f64().unwrap_or(2.0).round() as i32
                } else {
                    2
                };
                match x {
                    Val::Rat(r) => {
                        if r.n < 0 && n % 2 == 0 {
                            let mag = (-r.to_f64()).powf(1.0 / n as f64);
                            let im = snap_rational(mag).unwrap_or_else(|| Rat::parse_decimal(&format!("{mag:.12}")).unwrap_or(Rat::zero()));
                            Ok(Val::Complex(Rat::zero(), im))
                        } else {
                            let exp = Rat::new(1, n as i128);
                            rat_pow(r, exp)
                        }
                    }
                    other => {
                        let v = other.as_f64().unwrap_or(f64::NAN);
                        Ok(Val::Float(v.powf(1.0 / n as f64)))
                    }
                }
            }
            "abs" | "sign" | "floor" | "ceil" | "round" | "trunc" | "frac" => {
                arity(1)?;
                match first() {
                    Val::Rat(r) => {
                        let v = match canonical {
                            "abs" => Val::Rat(r.abs()),
                            "sign" => Val::Rat(Rat::int(if r.n > 0 { 1 } else if r.n < 0 { -1 } else { 0 })),
                            "floor" => Val::Rat(Rat::int(floor_rat(r))),
                            "ceil" => Val::Rat(Rat::int(ceil_rat(r))),
                            "trunc" => Val::Rat(Rat::int(if r.n < 0 { ceil_rat(r) } else { floor_rat(r) })),
                            "frac" => Val::Rat(r.sub(Rat::int(if r.n < 0 { ceil_rat(r) } else { floor_rat(r) }))),
                            _ => Val::Rat(r),
                        };
                        Ok(v)
                    }
                    Val::Complex(r, i) => Ok(Val::Rat(Rat::parse_decimal(&format!("{:.12}", (r.to_f64().powi(2) + i.to_f64().powi(2)).sqrt())).unwrap_or(Rat::zero()))),
                    other => {
                        let v = other.as_f64().unwrap_or(f64::NAN);
                        Ok(Val::Float(match canonical {
                            "abs" => v.abs(),
                            "sign" => v.signum(),
                            "floor" => v.floor(),
                            "ceil" => v.ceil(),
                            "round" => v.round(),
                            "trunc" => v.trunc(),
                            _ => v.fract(),
                        }))
                    }
                }
            }
            "factorial" => {
                arity(1)?;
                factorial(&first())
            }
            "ncr" | "npr" => {
                arity(2)?;
                let n = to_rat(&args[0]).and_then(|r| if r.is_int() { Some(r.n) } else { None }).ok_or_else(|| ToolError::invalid("nCr/nPr need integer arguments"))?;
                let k = to_rat(&args[1]).and_then(|r| if r.is_int() { Some(r.n) } else { None }).ok_or_else(|| ToolError::invalid("nCr/nPr need integer arguments"))?;
                if k < 0 || n < 0 || k > n {
                    return Err(ToolError::new("math_error", "nCr/nPr require 0 <= k <= n"));
                }
                let k = k.min(n - k);
                let mut acc: i128 = 1;
                if canonical == "ncr" {
                    for i in 1..=k {
                        acc = acc.checked_mul(n - k + i).ok_or_else(|| ToolError::new("result_too_large", "Result is too large"))? / i;
                    }
                } else {
                    for i in 0..k {
                        acc = acc.checked_mul(n - i).ok_or_else(|| ToolError::new("result_too_large", "Result is too large"))?;
                    }
                }
                Ok(Val::Rat(Rat::int(acc)))
            }
            "gcd" | "lcm" => {
                if args.len() < 2 {
                    return Err(ToolError::invalid(format!("{canonical} expects at least 2 arguments")));
                }
                let mut acc: i128 = 0;
                for (i, a) in args.iter().enumerate() {
                    let v = to_rat(a).and_then(|r| if r.is_int() { Some(r.n) } else { None }).ok_or_else(|| ToolError::invalid("gcd/lcm need integers"))?;
                    if i == 0 {
                        acc = v.abs();
                    } else if canonical == "gcd" {
                        acc = gcd_i128(acc, v.abs());
                    } else {
                        acc = if acc == 0 || v == 0 { 0 } else { (acc / gcd_i128(acc, v.abs())).abs() * v.abs() };
                    }
                }
                Ok(Val::Rat(Rat::int(acc)))
            }
            "mod" => {
                arity(2)?;
                modulo(args[0].clone(), args[1].clone())
            }
            "min" | "max" => {
                if args.is_empty() {
                    return Err(ToolError::invalid("min/max need at least one argument"));
                }
                let mut best = args[0].clone();
                for a in &args[1..] {
                    let bv = a.as_f64().unwrap_or(f64::NAN);
                    let bestv = best.as_f64().unwrap_or(f64::NAN);
                    if (canonical == "min" && bv < bestv) || (canonical == "max" && bv > bestv) {
                        best = a.clone();
                    }
                }
                Ok(best)
            }
            "sum" | "mean" | "median" | "mode" | "stdev" | "stdevp" | "variance" | "varp" => {
                statistics(canonical, &args)
            }
            "normalpdf" | "normalcdf" | "binompdf" | "binomcdf" | "poissonpdf" | "poissoncdf" => {
                distributions(canonical, &args)
            }
            "re" | "im" | "arg" | "conj" => {
                arity(1)?;
                match first() {
                    Val::Complex(r, i) => Ok(match canonical {
                        "re" => Val::Rat(r),
                        "im" => Val::Rat(i),
                        "arg" => Val::Float(i.to_f64().atan2(r.to_f64())),
                        _ => Val::Complex(r, i.neg()),
                    }),
                    other => Ok(match canonical {
                        "re" | "conj" => other,
                        "im" | "arg" => Val::Rat(Rat::zero()),
                        _ => other,
                    }),
                }
            }
            "to_degrees" | "to_radians" | "to_gradians" => {
                arity(1)?;
                let x = first().as_f64().unwrap_or(f64::NAN);
                let v = match canonical {
                    "to_degrees" => x.to_degrees(),
                    "to_radians" => x.to_radians(),
                    _ => x * 200.0 / std::f64::consts::PI,
                };
                Ok(Val::Float(v))
            }
            "rand" | "randint" => {
                *self.seed = self.seed.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
                let r = ((*self.seed >> 11) as f64) / ((1u64 << 53) as f64);
                if canonical == "rand" {
                    Ok(Val::Float(r))
                } else {
                    let lo = args.first().and_then(|v| v.as_f64()).unwrap_or(0.0) as i64;
                    let hi = args.get(1).and_then(|v| v.as_f64()).unwrap_or(100.0) as i64;
                    if hi < lo {
                        return Err(ToolError::invalid("randint needs min <= max"));
                    }
                    let v = lo + ((r * (hi - lo + 1) as f64).floor() as i64).min(hi - lo);
                    Ok(Val::Rat(Rat::int(v as i128)))
                }
            }
            "gamma" | "erf" | "erfc" => {
                arity(1)?;
                let x = first().as_f64().unwrap_or(f64::NAN);
                Ok(Val::Float(crate::native::cas::eval_func_f64(canonical, &[x])))
            }
            other => Err(ToolError::new("unknown_function", format!("Unknown function: {other}"))),
        }
    }
}

trait ValRatExt {
    fn to_rational(&self) -> Option<Rat>;
    fn rat_like(&self) -> bool;
}

impl ValRatExt for Val {
    fn to_rational(&self) -> Option<Rat> {
        match self {
            Val::Rat(r) => Some(*r),
            _ => None,
        }
    }
    fn rat_like(&self) -> bool {
        matches!(self, Val::Rat(_))
    }
}

fn is_function_name(name: &str) -> bool {
    matches!(
        name,
        "sin" | "cos" | "tan" | "cot" | "sec" | "csc" | "asin" | "acos" | "atan" | "arcsin" | "arccos"
            | "arctan" | "atan2" | "sinh" | "cosh" | "tanh" | "asinh" | "acosh" | "atanh" | "exp" | "ln"
            | "log" | "log10" | "log2" | "sqrt" | "cbrt" | "root" | "abs" | "floor" | "ceil" | "ceiling"
            | "round" | "sign" | "trunc" | "frac" | "factorial" | "gamma" | "erf" | "erfc" | "ncr" | "npr"
            | "binomial" | "permutations" | "combinations" | "gcd" | "lcm" | "mod" | "min" | "max" | "sum"
            | "mean" | "median" | "mode" | "stdev" | "stdevp" | "stddev" | "variance" | "varp" | "normalpdf"
            | "normpdf" | "normalcdf" | "normcdf" | "binompdf" | "binomcdf" | "poissonpdf" | "poissoncdf"
            | "re" | "im" | "arg" | "conj" | "conjugate" | "to_degrees" | "to_radians" | "to_gradians"
            | "rand" | "random" | "randint"
    )
}

fn snap_rational(v: f64) -> Option<Rat> {
    if !v.is_finite() {
        return None;
    }
    for den in [1i128, 2, 3, 4, 6] {
        let scaled = v * den as f64;
        if (scaled - scaled.round()).abs() < 1e-12 {
            return Some(Rat::new(scaled.round() as i128, den));
        }
    }
    None
}

fn exact_log(x: f64, base: f64) -> Option<Rat> {
    if x <= 0.0 || base <= 0.0 || base == 1.0 {
        return None;
    }
    // Check small integer powers: base^k == x.
    let mut v = 1.0f64;
    for k in 0..=64 {
        if (v - x).abs() <= 1e-12 * x.max(1.0) {
            return Some(Rat::int(k));
        }
        v *= base;
        if v > 1e300 {
            break;
        }
    }
    let mut v = 1.0f64;
    for k in 1..=64 {
        v /= base;
        if (v - x).abs() <= 1e-12 * x.max(1.0) {
            return Some(Rat::int(-k));
        }
        if v < 1e-300 {
            break;
        }
    }
    None
}

fn floor_rat(r: Rat) -> i128 {
    r.n.div_euclid(r.d)
}

fn ceil_rat(r: Rat) -> i128 {
    -((-r.n).div_euclid(r.d))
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

fn modulo(a: Val, b: Val) -> Result<Val, ToolError> {
    match (a, b) {
        (Val::Rat(x), Val::Rat(y)) => {
            if y.is_zero() {
                return Err(ToolError::new("division_by_zero", "Division by zero"));
            }
            let q = (x.n * y.d).div_euclid(x.d * y.n);
            Ok(Val::Rat(x.sub(y.mul(Rat::int(q)))))
        }
        (x, y) => {
            let a = x.as_f64().unwrap_or(f64::NAN);
            let b = y.as_f64().unwrap_or(f64::NAN);
            if b == 0.0 {
                return Err(ToolError::new("division_by_zero", "Division by zero"));
            }
            Ok(Val::Float(a.rem_euclid(b)))
        }
    }
}

fn abs_val(v: Val) -> Result<Val, ToolError> {
    Ok(match v {
        Val::Rat(r) => Val::Rat(r.abs()),
        Val::Complex(r, i) => Val::Rat(Rat::parse_decimal(&format!("{:.12}", (r.to_f64().powi(2) + i.to_f64().powi(2)).sqrt())).unwrap_or(Rat::zero())),
        other => Val::Float(other.as_f64().unwrap_or(f64::NAN).abs()),
    })
}

fn statistics(name: &str, args: &[Val]) -> Result<Val, ToolError> {
    if args.is_empty() {
        return Err(ToolError::invalid(format!("{name} expects at least one value")));
    }
    let vals: Vec<f64> = args.iter().map(|v| v.as_f64().unwrap_or(f64::NAN)).collect();
    let n = vals.len() as f64;
    match name {
        "sum" => {
            if args.iter().all(|v| matches!(v, Val::Rat(_))) {
                let mut acc = Rat::zero();
                for v in args {
                    acc = acc.add(to_rat(v).unwrap());
                }
                return Ok(Val::Rat(acc));
            }
            Ok(Val::Float(vals.iter().sum()))
        }
        "mean" => {
            if args.iter().all(|v| matches!(v, Val::Rat(_))) {
                let mut acc = Rat::zero();
                for v in args {
                    acc = acc.add(to_rat(v).unwrap());
                }
                return Ok(Val::Rat(acc.div(Rat::int(args.len() as i128)).unwrap()));
            }
            Ok(Val::Float(vals.iter().sum::<f64>() / n))
        }
        "median" => {
            let mut sorted = vals.clone();
            sorted.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
            let mid = sorted.len() / 2;
            let v = if sorted.len() % 2 == 1 { sorted[mid] } else { (sorted[mid - 1] + sorted[mid]) / 2.0 };
            Ok(snap_rational(v).map(Val::Rat).unwrap_or(Val::Float(v)))
        }
        "mode" => {
            let mut best = vals[0];
            let mut best_count = 0;
            for v in &vals {
                let count = vals.iter().filter(|x| (**x - *v).abs() < 1e-12).count();
                if count > best_count {
                    best_count = count;
                    best = *v;
                }
            }
            Ok(snap_rational(best).map(Val::Rat).unwrap_or(Val::Float(best)))
        }
        "variance" | "stdev" | "varp" | "stdevp" => {
            let mean = vals.iter().sum::<f64>() / n;
            let denom = if name.ends_with('p') { n } else { (n - 1.0).max(1.0) };
            let var = vals.iter().map(|v| (v - mean).powi(2)).sum::<f64>() / denom;
            let v = if name.starts_with("stdev") { var.sqrt() } else { var };
            Ok(Val::Float(v))
        }
        _ => Err(ToolError::invalid("Unknown statistic")),
    }
}

fn distributions(name: &str, args: &[Val]) -> Result<Val, ToolError> {
    let f = |i: usize, d: f64| args.get(i).and_then(|v| v.as_f64()).unwrap_or(d);
    let erf = |x: f64| crate::native::cas::eval_func_f64("erf", &[x]);
    let v = match name {
        "normalpdf" => {
            let (x, mu, sigma) = (f(0, 0.0), f(1, 0.0), f(2, 1.0));
            if sigma <= 0.0 {
                return Err(ToolError::invalid("sigma must be positive"));
            }
            (-0.5 * ((x - mu) / sigma).powi(2)).exp() / (sigma * (2.0 * std::f64::consts::PI).sqrt())
        }
        "normalcdf" => {
            let (x, mu, sigma) = (f(0, 0.0), f(1, 0.0), f(2, 1.0));
            if sigma <= 0.0 {
                return Err(ToolError::invalid("sigma must be positive"));
            }
            0.5 * (1.0 + erf((x - mu) / (sigma * std::f64::consts::SQRT_2)))
        }
        "binompdf" | "binomcdf" => {
            let n = f(0, 0.0).round() as i64;
            let p = f(1, 0.5);
            let k = f(2, 0.0).round() as i64;
            let pmf = |j: i64| -> f64 {
                if j < 0 || j > n {
                    return 0.0;
                }
                let mut c = 1.0f64;
                for i in 0..j {
                    c = c * (n - i) as f64 / (i + 1) as f64;
                }
                c * p.powi(j as i32) * (1.0 - p).powi((n - j) as i32)
            };
            if name == "binompdf" {
                pmf(k)
            } else {
                (0..=k.min(n)).map(pmf).sum()
            }
        }
        "poissonpdf" | "poissoncdf" => {
            let lambda = f(0, 1.0);
            let k = f(1, 0.0).round() as i64;
            let pmf = |j: i64| -> f64 {
                if j < 0 {
                    return 0.0;
                }
                (-lambda) * lambda.powi(j as i32) / (1..=j).map(|i| i as f64).product::<f64>().max(1.0)
            };
            if name == "poissonpdf" {
                pmf(k)
            } else {
                (0..=k).map(pmf).sum()
            }
        }
        _ => return Err(ToolError::invalid("Unknown distribution")),
    };
    Ok(Val::Float(v))
}

// ---------------------------------------------------------------------------
// Formatting and the calculate tool
// ---------------------------------------------------------------------------

fn format_rational_latex(r: Rat) -> String {
    if r.d == 1 {
        r.n.to_string()
    } else {
        format!("\\frac{{{}}}{{{}}}", r.n, r.d)
    }
}

fn format_complex_rationals(re: Rat, im: Rat) -> String {
    if im.is_zero() {
        return if re.is_int() { re.n.to_string() } else { format!("{}/{}", re.n, re.d) };
    }
    let mag = im.abs();
    let im_text = if mag == Rat::one() {
        "i".to_string()
    } else if mag.d == 1 {
        format!("{}i", mag.n)
    } else {
        format!("{}/{}i", mag.n, mag.d)
    };
    if re.is_zero() {
        if im.n < 0 {
            format!("-{im_text}")
        } else {
            im_text
        }
    } else {
        let re_text = if re.is_int() { re.n.to_string() } else { format!("{}/{}", re.n, re.d) };
        if im.n < 0 {
            format!("{re_text}-{im_text}")
        } else {
            format!("{re_text}+{im_text}")
        }
    }
}

fn format_pi(c: Rat) -> String {
    if c.is_zero() {
        return "0".into();
    }
    if c.n == 1 && c.d == 1 {
        return "pi".into();
    }
    if c.d == 1 {
        return format!("{}*pi", c.n);
    }
    if c.n == 1 {
        return format!("pi/{}", c.d);
    }
    format!("{}*pi/{}", c.n, c.d)
}

fn format_exact(v: &Val) -> (String, bool) {
    match v {
        Val::Rat(r) => {
            if r.is_int() {
                (r.n.to_string(), true)
            } else {
                (format!("{}/{}", r.n, r.d), true)
            }
        }
        Val::Pi(c) => (format_pi(*c), true),
        Val::E(c) => {
            if c.is_zero() {
                ("1".into(), true)
            } else if *c == Rat::one() {
                ("e".into(), true)
            } else {
                (format!("e**({})", c), true)
            }
        }
        Val::Complex(re, im) => (format_complex_rationals(*re, *im), true),
        Val::Float(f) => (fmt_sig(*f, 10), false),
    }
}

fn format_decimal(v: &Val, precision: usize, number_format: &str) -> (Option<String>, Option<f64>) {
    let scientific = number_format == "scientific";
    let engineering = number_format == "engineering";
    match v {
        Val::Rat(r) => {
            if engineering {
                let value = r.to_f64();
                let text = format_engineering(value, precision);
                return (Some(text), Some(value));
            }
            (Some(r.to_decimal_string(precision, scientific)), Some(r.to_f64()))
        }
        Val::Complex(re, im) => {
            let re_s = if re.is_zero() { String::new() } else { re.to_decimal_string(precision, scientific) };
            let im_s = if im.is_zero() {
                String::new()
            } else if im.abs() == Rat::one() {
                "i".to_string()
            } else if im.d == 1 {
                format!("{}i", im.n)
            } else {
                format!("{}i", im.to_decimal_string(precision, scientific))
            };
            let text = if re_s.is_empty() {
                im_s
            } else if im_s.is_empty() {
                re_s
            } else if im.n < 0 {
                format!("{re_s}-{im_s}")
            } else {
                format!("{re_s}+{im_s}")
            };
            (Some(text), None)
        }
        other => {
            let Some(f) = other.as_f64() else { return (None, None) };
            if engineering {
                (Some(format_engineering(f, precision)), Some(f))
            } else if scientific {
                (Some(format_scientific(f, precision)), Some(f))
            } else {
                (Some(fmt_sig(f, precision.min(15))), Some(f))
            }
        }
    }
}

fn format_engineering(value: f64, precision: usize) -> String {
    if value == 0.0 {
        return "0".into();
    }
    let exp = value.abs().log10().floor() as i32;
    let eng_exp = (exp.div_euclid(3)) * 3;
    let mantissa = value / 10f64.powi(eng_exp);
    let digits = precision.max(1);
    let _ = digits;
    let before = exp - eng_exp + 1;
    let decimals = (precision as i32 - before).max(0) as usize;
    let text = format!("{:.*}", decimals.min(10), mantissa);
    let text = if text.contains('.') { text.trim_end_matches('0').trim_end_matches('.').to_string() } else { text };
    format!("{text}e{eng_exp:+03}")
}

fn decimal_latex(text: &str) -> String {
    if let Some((mantissa, exp)) = text.split_once('e') {
        let exp_num: i32 = exp.parse().unwrap_or(0);
        format!("{mantissa} \\times 10^{{{exp_num}}}")
    } else {
        text.to_string()
    }
}

fn render_result(v: &Val, precision: usize, number_format: &str, input_has_decimal: bool) -> Map<String, Value> {
    let (exact, is_exact) = format_exact(v);
    let (decimal, numeric) = format_decimal(v, precision, number_format);
    let result = if input_has_decimal || !is_exact {
        decimal.clone().unwrap_or_else(|| exact.clone())
    } else {
        exact.clone()
    };
    let result_latex = match v {
        Val::Rat(r) => format_rational_latex(*r),
        Val::Complex(re, im) => format_complex_rationals(*re, *im),
        _ => {
            if is_exact {
                exact.replace('*', " \\cdot ")
            } else {
                decimal.as_deref().map(decimal_latex).unwrap_or_else(|| exact.clone())
            }
        }
    };
    let mut map = Map::new();
    map.insert("result".into(), json!(result));
    map.insert("exact".into(), json!(exact));
    map.insert("decimal".into(), json!(decimal));
    map.insert("result_latex".into(), json!(result_latex));
    map.insert("decimal_latex".into(), json!(decimal.as_deref().map(decimal_latex)));
    map.insert("numeric".into(), json!(numeric));
    map.insert("is_numeric".into(), json!(numeric.is_some() || v.is_complex()));
    map.insert("is_exact".into(), json!(is_exact));
    map.insert("complex".into(), json!(v.is_complex()));
    map
}

fn evaluate(text: &str, args: &Value) -> Result<Value, ToolError> {
    let raw = text.to_string();
    if raw.trim().is_empty() {
        return Err(ToolError::invalid("Empty expression"));
    }
    let angle_mode_str = arg_str(args, &["angle_mode", "angle", "mode"]).unwrap_or_else(|| "rad".to_string());
    let angle = match angle_mode_str.to_ascii_lowercase().as_str() {
        "rad" | "radian" | "radians" => AngleMode::Rad,
        "deg" | "degree" | "degrees" => AngleMode::Deg,
        "grad" | "gradian" | "gradians" => AngleMode::Grad,
        _ => return Err(ToolError::invalid("angle_mode must be rad, deg or grad")),
    };
    let number_format = arg_str(args, &["number_format", "format", "output_format"]).unwrap_or_else(|| "auto".to_string());
    let number_format = number_format.to_ascii_lowercase();
    if !matches!(number_format.as_str(), "auto" | "scientific" | "engineering") {
        return Err(ToolError::invalid("number_format must be auto, scientific or engineering"));
    }
    let precision = arg_i64(args, &["precision", "digits", "significant_digits"]).unwrap_or(10);
    if !(1..=50).contains(&precision) {
        return Err(ToolError::invalid("precision must be between 1 and 50 digits"));
    }
    let precision = precision as usize;
    let complex_mode = match args.get("complex_mode").or_else(|| args.get("complex")) {
        Some(Value::Bool(b)) => *b,
        Some(Value::String(s)) => !matches!(s.trim().to_ascii_lowercase().as_str(), "false" | "0" | "no" | "off"),
        _ => true,
    };
    let pre = preprocess(&raw)?;
    if pre.contains('=') && !pre.contains("==") && !pre.contains("<=") && !pre.contains(">=") && !pre.contains("!=") {
        return Err(ToolError::new("invalid_expression", "'=' is not valid inside calculate; use solve_equation for equations or '==' for a comparison"));
    }
    let mut variables: Vec<(String, Val)> = Vec::new();
    if let Some(Value::Object(map)) = args.get("variables") {
        for (k, v) in map {
            let val = match v {
                Value::Number(n) => n.as_f64().and_then(|f| Rat::parse_decimal(&v.to_string()).map(Val::Rat).or(Some(Val::Float(f)))).unwrap_or(Val::Rat(Rat::zero())),
                Value::String(s) => {
                    let t = parse_simple_value(s, angle)?;
                    t
                }
                _ => continue,
            };
            variables.push((k.clone(), val));
        }
    } else if let Some(Value::Object(_)) = args.get("variables") {
    }
    if let Some(Value::Object(map)) = args.get("variables") {
        let _ = map;
    }
    if let Some(Value::String(s)) = args.get("variables") {
        let _ = s;
    }
    if let Some(v) = args.get("variables").and_then(Value::as_object) {
        let _ = v;
    }
    // The `variables` object may also arrive as a JSON object of values; the
    // loop above already handled string and number entries.
    if let Some(ans) = args.get("ans") {
        let v = match ans {
            Value::Number(n) => n.as_f64().and_then(|f| Rat::parse_decimal(&ans.to_string()).map(Val::Rat).or(Some(Val::Float(f)))).unwrap_or(Val::Rat(Rat::zero())),
            Value::String(s) => parse_simple_value(s, angle)?,
            _ => Val::Rat(Rat::zero()),
        };
        variables.push(("ans".into(), v.clone()));
        variables.push(("Ans".into(), v));
    }
    let toks = lex(&pre)?;
    let mut seed = arg_i64(args, &["seed"]).unwrap_or(1) as u64 + 0x9E3779B97F4A7C15;
    let mut parser = Parser { toks, pos: 0, angle, variables: &variables, _complex_mode: complex_mode, seed: &mut seed };
    let value = parser.parse_expr()?;
    if !matches!(parser.peek(), Tok::End) {
        return Err(ToolError::parse("Unexpected trailing input"));
    }
    if value.is_complex() && !complex_mode {
        return Err(ToolError::new("complex_result", "The result is complex; enable complex mode to display it"));
    }
    if let Val::Float(f) = &value {
        if !f.is_finite() {
            return Err(ToolError::new("math_error", "Undefined or non-finite arithmetic result"));
        }
    }
    let input_has_decimal = raw.chars().any(|c| c == '.') || raw.contains('e') || raw.contains('E');
    let mut map = render_result(&value, precision, &number_format, input_has_decimal);
    let result_text = map.get("result").and_then(Value::as_str).unwrap_or("").to_string();
    map.insert("input".into(), json!(raw));
    map.insert("expression".into(), json!(pre));
    map.insert("angle_mode".into(), json!(angle_mode_str.to_ascii_lowercase()));
    map.insert("precision".into(), json!(precision));
    map.insert("number_format".into(), json!(number_format));
    let result_latex = map.get("result_latex").and_then(Value::as_str).unwrap_or("").to_string();
    map.insert(
        "steps".into(),
        json!([
            {"rule": "Parse expression", "detail": pre, "latex": result_latex},
            {"rule": "Evaluate exactly", "detail": map.get("exact").cloned().unwrap_or(Value::Null), "latex": result_latex},
            {"rule": "Decimal value", "detail": map.get("decimal").cloned().unwrap_or(Value::Null), "latex": map.get("decimal_latex").cloned().unwrap_or(Value::Null)},
        ]),
    );
    map.insert("summary".into(), json!(format!("{raw} = {result_text}")));
    map.insert("ok".into(), json!(true));
    map.insert("tool".into(), json!("calculate"));
    Ok(Value::Object(map))
}

fn parse_simple_value(text: &str, angle: AngleMode) -> Result<Val, ToolError> {
    let pre = preprocess(text)?;
    let toks = lex(&pre)?;
    let variables: Vec<(String, Val)> = Vec::new();
    let mut seed = 1u64;
    let mut parser = Parser { toks, pos: 0, angle, variables: &variables, _complex_mode: true, seed: &mut seed };
    parser.parse_expr()
}

pub fn calculate(args: &Value) -> Result<Value, ToolError> {
    if let Some(Value::Array(items)) = args.get("expressions") {
        if items.is_empty() {
            return Err(ToolError::invalid("'expressions' must contain at least one expression"));
        }
        let mut results = Vec::new();
        let mut all_ok = true;
        for item in items {
            let text = item.as_str().unwrap_or("").to_string();
            let mut item_args = args.clone();
            if let Value::Object(map) = &mut item_args {
                map.remove("expressions");
            }
            match evaluate(&text, &item_args) {
                Ok(v) => results.push(v),
                Err(err) => {
                    all_ok = false;
                    results.push(json!({"ok": false, "tool": "calculate", "input": text,
                        "error": {"code": err.code, "message": err.message}, "error_message": err.message}));
                }
            }
        }
        return Ok(json!({"ok": all_ok, "tool": "calculate", "results": results,
            "summary": format!("Evaluated {} expression(s)", results.len())}));
    }
    let text = require_text(args, &["expression", "input", "text", "query", "latex"], "expression")?;
    evaluate(&text, args)
}

// ---------------------------------------------------------------------------
// Arbitrary-precision base conversion
// ---------------------------------------------------------------------------

#[derive(Default, Clone)]
struct BigUint {
    /// Little-endian limbs in base 1e9.
    limbs: Vec<u32>,
}

impl BigUint {
    fn is_zero(&self) -> bool {
        self.limbs.iter().all(|v| *v == 0)
    }

    fn mul_add(&mut self, mul: u32, add: u32) {
        let mut carry = add as u64;
        for limb in self.limbs.iter_mut() {
            let v = *limb as u64 * mul as u64 + carry;
            *limb = (v % 1_000_000_000) as u32;
            carry = v / 1_000_000_000;
        }
        while carry > 0 {
            self.limbs.push((carry % 1_000_000_000) as u32);
            carry /= 1_000_000_000;
        }
    }

    fn div_rem(&mut self, divisor: u32) -> u32 {
        let mut rem: u64 = 0;
        for limb in self.limbs.iter_mut().rev() {
            let cur = rem * 1_000_000_000 + *limb as u64;
            *limb = (cur / divisor as u64) as u32;
            rem = cur % divisor as u64;
        }
        while self.limbs.last() == Some(&0) {
            self.limbs.pop();
        }
        rem as u32
    }
}

fn digits_of_base(_base: u32) -> &'static str {
    "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
}

fn parse_in_base(raw: &str, base: u32) -> Result<BigUint, ToolError> {
    let mut s = raw.trim().to_string();
    let mut negative = false;
    if let Some(rest) = s.strip_prefix('-') {
        negative = true;
        s = rest.to_string();
    }
    if let Some(rest) = s.strip_prefix('+') {
        s = rest.to_string();
    }
    let lower = s.to_ascii_lowercase();
    let (digits, explicit_base) = if let Some(rest) = lower.strip_prefix("0x") {
        (rest.to_string(), Some(16))
    } else if let Some(rest) = lower.strip_prefix("0b") {
        (rest.to_string(), Some(2))
    } else if let Some(rest) = lower.strip_prefix("0o") {
        (rest.to_string(), Some(8))
    } else {
        (lower, None)
    };
    if let Some(b) = explicit_base {
        if base != 10 && base != b {
            // explicit prefix wins
        }
    }
    let base = explicit_base.unwrap_or(base);
    if !(2..=36).contains(&base) {
        return Err(ToolError::invalid("Base must be between 2 and 36"));
    }
    let digits = digits.replace('_', "");
    if digits.is_empty() {
        return Err(ToolError::invalid("value is empty"));
    }
    let mut value = BigUint::default();
    for ch in digits.chars() {
        let d = digits_of_base(36).find(ch.to_ascii_uppercase()).ok_or_else(|| {
            ToolError::new("parse_error", format!("Digit '{ch}' is not valid in base {base}"))
        })? as u32;
        if d >= base {
            return Err(ToolError::new("parse_error", format!("Digit '{ch}' is not valid in base {base}")));
        }
        value.mul_add(base, d);
    }
    if negative {
        // Sign is tracked by the caller; store a flag through the summary only.
    }
    Ok(value)
}

fn to_base_string(mut value: BigUint, base: u32) -> String {
    if value.is_zero() {
        return "0".into();
    }
    let table = digits_of_base(base).as_bytes();
    let mut out = Vec::new();
    while !value.is_zero() {
        let rem = value.div_rem(base);
        out.push(table[rem as usize] as char);
    }
    out.iter().rev().collect()
}

pub fn base_convert(args: &Value) -> Result<Value, ToolError> {
    let value_arg = args.get("value").ok_or_else(|| ToolError::invalid("'value' is required"))?;
    let raw = match value_arg {
        Value::String(s) => s.clone(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                i.to_string()
            } else {
                n.to_string()
            }
        }
        _ => return Err(ToolError::invalid("value must be a number or string")),
    };
    let mut from_base = arg_i64(args, &["from_base", "base"]).unwrap_or(0);
    let lower = raw.trim().to_ascii_lowercase();
    if from_base == 0 {
        from_base = if lower.starts_with("0x") {
            16
        } else if lower.starts_with("0b") {
            2
        } else if lower.starts_with("0o") {
            8
        } else {
            10
        };
    }
    let to_base = arg_i64(args, &["to_base", "target_base"]).unwrap_or(10);
    if !(2..=36).contains(&from_base) || !(2..=36).contains(&to_base) {
        return Err(ToolError::invalid("Bases must be between 2 and 36"));
    }
    let negative = raw.trim().starts_with('-');
    let big = parse_in_base(&raw, from_base as u32)?;
    let decimal = to_base_string(big.clone(), 10);
    let binary = to_base_string(big.clone(), 2);
    let octal = to_base_string(big.clone(), 8);
    let hexadecimal = to_base_string(big.clone(), 16);
    let result_body = to_base_string(big.clone(), to_base as u32);
    let sign = if negative { "-" } else { "" };
    let result = format!("{sign}{result_body}");
    let prefixed = match to_base {
        16 => format!("{sign}0x{result_body}"),
        2 => format!("{sign}0b{result_body}"),
        8 => format!("{sign}0o{result_body}"),
        _ => result.clone(),
    };
    let decimal_value: Value = decimal.parse::<i64>().map(|v| json!(if negative { -v } else { v })).unwrap_or_else(|_| json!(format!("{sign}{decimal}")));
    Ok(json!({
        "ok": true, "tool": "base_convert",
        "value": decimal_value, "from_base": from_base, "to_base": to_base,
        "result": result, "prefixed": prefixed,
        "binary": format!("{sign}{binary}"), "octal": format!("{sign}{octal}"),
        "decimal": format!("{sign}{decimal}"), "hexadecimal": format!("{sign}{hexadecimal}"),
        "summary": format!("{raw} (base {from_base}) = {result} (base {to_base})"),
    }))
}

// ---------------------------------------------------------------------------
// Physical constants
// ---------------------------------------------------------------------------

pub fn physical_constants(args: &Value) -> Result<Value, ToolError> {
    let query = arg_str(args, &["query", "name", "q"]).unwrap_or_default().to_ascii_lowercase();
    let limit = arg_i64(args, &["limit"]).unwrap_or(40).clamp(1, 200) as usize;
    let edition = arg_str(args, &["edition"]).unwrap_or_else(|| "2018".to_string());
    let mut hits = Vec::new();
    for row in data::codata_rows() {
        let name = row.get("name").and_then(Value::as_str).unwrap_or("");
        let symbol = row.get("symbol").and_then(Value::as_str).unwrap_or("");
        let id = row.get("id").and_then(Value::as_str).unwrap_or("");
        let aliases: Vec<String> = row
            .get("aliases")
            .and_then(Value::as_array)
            .map(|a| a.iter().filter_map(|v| v.as_str().map(|s| s.to_string())).collect())
            .unwrap_or_default();
        let haystack = format!("{name} {symbol} {id} {}", aliases.join(" ")).to_ascii_lowercase();
        if !query.is_empty() && !query.split_whitespace().all(|token| haystack.contains(token)) {
            continue;
        }
        let values = row.get("values").cloned().unwrap_or(Value::Null);
        let entry = values.get(&edition).cloned().unwrap_or(Value::Null);
        let value_text = entry.get("value").and_then(Value::as_str).unwrap_or("0");
        let value: f64 = value_text.parse().unwrap_or(f64::NAN);
        let exact = entry.get("uncertainty").map(|u| u.is_null()).unwrap_or(false);
        let mut record = json!({
            "name": name, "symbol": symbol, "value": value, "unit": row.get("unit").cloned().unwrap_or(Value::Null),
            "exact": exact, "id": id, "category": row.get("category").cloned().unwrap_or(Value::Null),
            "uncertainty": entry.get("uncertainty").cloned().unwrap_or(Value::Null),
            "value_text": value_text,
        });
        let rank = if name.to_ascii_lowercase().starts_with(&query) || symbol.to_ascii_lowercase() == query { 0 } else { 1 };
        if let Value::Object(m) = &mut record {
            m.insert("_rank".into(), json!(rank));
        }
        hits.push(record);
    }
    hits.sort_by_key(|h| h.get("_rank").and_then(Value::as_u64).unwrap_or(1));
    for h in hits.iter_mut() {
        if let Value::Object(m) = h {
            m.remove("_rank");
        }
    }
    hits.truncate(limit);
    let count = hits.len();
    let query_display = query.clone();
    Ok(json!({
        "ok": true, "tool": "physical_constants", "query": query,
        "constants": hits, "count": count,
        "source": "CODATA 2018 / SI defining constants",
        "edition": edition,
        "summary": format!("{count} constant(s) matching '{query_display}'"),
    }))
}

#[allow(dead_code)]
pub fn unused_arg(args: &Value) -> Option<f64> {
    arg_f64(args, &["unused"])
}
