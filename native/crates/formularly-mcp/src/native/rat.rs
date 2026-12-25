//! Exact rational arithmetic on 128-bit integers.

use std::fmt;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct Rat {
    pub n: i128,
    pub d: i128,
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

impl Rat {
    pub fn new(n: i128, d: i128) -> Rat {
        assert!(d != 0, "zero denominator");
        let sign = if d < 0 { -1 } else { 1 };
        let g = gcd_i128(n, d);
        Rat { n: sign * n / g, d: sign * d / g }
    }

    pub fn int(n: i128) -> Rat {
        Rat { n, d: 1 }
    }

    pub fn zero() -> Rat {
        Rat { n: 0, d: 1 }
    }

    pub fn one() -> Rat {
        Rat { n: 1, d: 1 }
    }

    pub fn is_zero(&self) -> bool {
        self.n == 0
    }

    pub fn is_int(&self) -> bool {
        self.d == 1
    }

    pub fn to_f64(&self) -> f64 {
        self.n as f64 / self.d as f64
    }

    pub fn add(self, o: Rat) -> Rat {
        Rat::new(self.n * o.d + o.n * self.d, self.d * o.d)
    }

    pub fn sub(self, o: Rat) -> Rat {
        Rat::new(self.n * o.d - o.n * self.d, self.d * o.d)
    }

    pub fn mul(self, o: Rat) -> Rat {
        Rat::new(self.n * o.n, self.d * o.d)
    }

    pub fn div(self, o: Rat) -> Option<Rat> {
        if o.n == 0 {
            None
        } else {
            Some(Rat::new(self.n * o.d, self.d * o.n))
        }
    }

    pub fn neg(self) -> Rat {
        Rat { n: -self.n, d: self.d }
    }

    pub fn abs(self) -> Rat {
        Rat { n: self.n.abs(), d: self.d }
    }

    pub fn pow_i32(self, exp: i32) -> Option<Rat> {
        if exp == 0 {
            return Some(Rat::one());
        }
        let mut e = exp.unsigned_abs();
        let mut base = if exp < 0 { Rat::one().div(self)? } else { self };
        let mut acc = Rat::one();
        while e > 0 {
            if e & 1 == 1 {
                acc = acc.mul(base);
            }
            e >>= 1;
            if e > 0 {
                base = base.mul(base);
            }
        }
        Some(acc)
    }

    /// Parse a decimal or scientific literal exactly (`0.1` -> 1/10).
    pub fn parse_decimal(text: &str) -> Option<Rat> {
        let s = text.trim();
        if s.is_empty() {
            return None;
        }
        let (mantissa, exp_part) = match s.find(['e', 'E']) {
            Some(pos) => (&s[..pos], s[pos + 1..].parse::<i32>().ok()?),
            None => (s, 0),
        };
        let (digits, frac_len) = match mantissa.split_once('.') {
            Some((a, b)) => {
                let joined = format!("{a}{b}");
                (joined, b.chars().count() as i32)
            }
            None => (mantissa.to_string(), 0),
        };
        let digits = digits.trim_start_matches('+');
        let negative = digits.starts_with('-');
        let digits = digits.trim_start_matches('-');
        if digits.is_empty() || !digits.chars().all(|c| c.is_ascii_digit()) {
            return None;
        }
        let mut value: i128 = digits.parse().ok()?;
        if negative {
            value = -value;
        }
        let scale = exp_part - frac_len;
        if scale >= 0 {
            let factor = 10i128.checked_pow(scale as u32)?;
            Some(Rat::new(value.checked_mul(factor)?, 1))
        } else {
            let factor = 10i128.checked_pow((-scale) as u32)?;
            Some(Rat::new(value, factor))
        }
    }

    /// Exact terminating decimal string when the denominator is 2^a 5^b.
    pub fn terminating_decimal(&self) -> Option<String> {
        let mut d = self.d;
        let mut twos = 0;
        let mut fives = 0;
        while d % 2 == 0 {
            d /= 2;
            twos += 1;
        }
        while d % 5 == 0 {
            d /= 5;
            fives += 1;
        }
        if d != 1 {
            return None;
        }
        let places = twos.max(fives) as usize;
        let negative = self.n < 0;
        let num = self.n.abs();
        // Long division for `places` decimal digits.
        let scale = 10i128.checked_pow(places as u32)?;
        let scaled = num.checked_mul(scale)? / self.d;
        let digits = scaled.to_string();
        let mut out = if places == 0 {
            digits
        } else {
            let padded = format!("{digits:0>width$}", width = places + 1);
            let split = padded.len() - places;
            let frac = padded[split..].trim_end_matches('0').to_string();
            if frac.is_empty() {
                padded[..split].to_string()
            } else {
                format!("{}.{frac}", &padded[..split])
            }
        };
        if negative && out != "0" {
            out = format!("-{out}");
        }
        Some(out)
    }

    /// Decimal expansion rounded to `precision` significant digits.
    pub fn to_decimal_string(&self, precision: usize, scientific: bool) -> String {
        let value = self.to_f64();
        if scientific {
            return format_scientific(value, precision);
        }
        if let Some(exact) = self.terminating_decimal() {
            return exact;
        }
        // Round to `precision` significant digits.
        let rounded = crate::tools::round_sig(value, precision);
        let exp = rounded.abs().log10().floor() as i32;
        if (-4..precision as i32 + 2).contains(&exp) {
            let decimals = (precision as i32 - 1 - exp).max(0) as usize;
            let text = format!("{:.*}", decimals, rounded);
            let text = text.trim_end_matches('0').trim_end_matches('.').to_string();
            if text.is_empty() || text == "-" { "0".into() } else { text }
        } else {
            format_scientific(rounded, precision)
        }
    }
}

/// `1.235e+05` style formatting with `precision` significant digits.
pub fn format_scientific(value: f64, precision: usize) -> String {
    if value == 0.0 {
        return "0".into();
    }
    let precision = precision.max(1);
    let exp = value.abs().log10().floor() as i32;
    let mantissa = value / 10f64.powi(exp);
    let mut text = format!("{:.*}", precision - 1, mantissa);
    if text.contains('.') {
        let trimmed = text.trim_end_matches('0').trim_end_matches('.').to_string();
        if !trimmed.is_empty() {
            text = trimmed;
        }
    }
    format!("{text}e{exp:+03}")
}

impl fmt::Display for Rat {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        if self.d == 1 {
            write!(f, "{}", self.n)
        } else {
            write!(f, "{}/{}", self.n, self.d)
        }
    }
}
