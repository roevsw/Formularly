//! Unit conversion with dimensional analysis.

use crate::engine::ToolError;
use crate::native::rat::Rat;
use crate::tools::{arg_f64, arg_str, fmt_sig, require_text};
use serde_json::{json, Map, Value};

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
struct Dim {
    l: i32,
    m: i32,
    t: i32,
    i: i32,
    k: i32,
    n: i32,
    j: i32,
    a: i32, // angle (dimensionless in SI, kept separate for labels)
    b: i32, // information
}

impl Dim {
    fn zero() -> Dim {
        Dim { l: 0, m: 0, t: 0, i: 0, k: 0, n: 0, j: 0, a: 0, b: 0 }
    }

    fn length() -> Dim { Dim { l: 1, ..Dim::zero() } }
    fn mass() -> Dim { Dim { m: 1, ..Dim::zero() } }
    fn time() -> Dim { Dim { t: 1, ..Dim::zero() } }

    fn add(self, o: Dim, sign: i32) -> Dim {
        Dim {
            l: self.l + sign * o.l,
            m: self.m + sign * o.m,
            t: self.t + sign * o.t,
            i: self.i + sign * o.i,
            k: self.k + sign * o.k,
            n: self.n + sign * o.n,
            j: self.j + sign * o.j,
            a: self.a + sign * o.a,
            b: self.b + sign * o.b,
        }
    }

    fn scale(self, p: i32) -> Dim {
        Dim { l: self.l * p, m: self.m * p, t: self.t * p, i: self.i * p, k: self.k * p, n: self.n * p, j: self.j * p, a: self.a * p, b: self.b * p }
    }

    fn map(&self) -> Value {
        let mut map = Map::new();
        for (name, v) in [("L", self.l), ("M", self.m), ("T", self.t), ("I", self.i), ("Θ", self.k), ("N", self.n), ("J", self.j), ("A", self.a), ("B", self.b)] {
            if v != 0 {
                map.insert(name.into(), json!(v));
            }
        }
        Value::Object(map)
    }

    fn label(&self) -> String {
        let key = (self.l, self.m, self.t, self.i, self.k, self.n, self.j, self.a, self.b);
        let name = match key {
            (0, 0, 0, 0, 0, 0, 0, 0, 0) => "dimensionless",
            (1, 0, 0, 0, 0, 0, 0, 0, 0) => "length",
            (2, 0, 0, 0, 0, 0, 0, 0, 0) => "area",
            (3, 0, 0, 0, 0, 0, 0, 0, 0) => "volume",
            (0, 1, 0, 0, 0, 0, 0, 0, 0) => "mass",
            (0, 0, 1, 0, 0, 0, 0, 0, 0) => "time",
            (0, 0, 0, 1, 0, 0, 0, 0, 0) => "electric current",
            (0, 0, 0, 0, 1, 0, 0, 0, 0) => "temperature",
            (0, 0, 0, 0, 0, 1, 0, 0, 0) => "amount of substance",
            (0, 0, 0, 0, 0, 0, 1, 0, 0) => "luminous intensity",
            (0, 0, 0, 0, 0, 0, 0, 1, 0) => "angle",
            (0, 0, 0, 0, 0, 0, 0, 0, 1) => "data",
            (1, 0, -1, 0, 0, 0, 0, 0, 0) => "speed",
            (1, 0, -2, 0, 0, 0, 0, 0, 0) => "acceleration",
            (1, 1, -2, 0, 0, 0, 0, 0, 0) => "force",
            (2, 1, -2, 0, 0, 0, 0, 0, 0) => "energy",
            (2, 1, -3, 0, 0, 0, 0, 0, 0) => "power",
            (-1, 1, -2, 0, 0, 0, 0, 0, 0) => "pressure",
            (-3, 1, 0, 0, 0, 0, 0, 0, 0) => "density",
            (0, 0, -1, 0, 0, 0, 0, 0, 0) => "frequency",
            (-3, 0, 0, 0, 0, 1, 0, 0, 0) => "molar concentration",
            _ => "derived",
        };
        name.to_string()
    }
}

struct UnitDef {
    factor: f64,
    dim: Dim,
    offset: f64,
}

fn def(factor: f64, dim: Dim) -> UnitDef {
    UnitDef { factor, dim, offset: 0.0 }
}

fn lookup(name: &str) -> Option<UnitDef> {
    let raw = name.trim();
    let lower = raw.to_ascii_lowercase();
    let l = lower.as_str();
    let length = Dim::length();
    let mass = Dim::mass();
    let time = Dim::time();
    let temp = Dim { k: 1, ..Dim::zero() };
    let amount = Dim { n: 1, ..Dim::zero() };
    let volume = Dim { l: 3, ..Dim::zero() };
    let area = Dim { l: 2, ..Dim::zero() };
    if raw == "mM" {
        return Some(def(1.0, Dim { l: -3, n: 1, ..Dim::zero() }));
    }
    // Temperature specials first (affine).
    if matches!(raw, "°C" | "℃") || matches!(l, "c" | "celsius" | "degc" | "degree celsius" | "degrees celsius") {
        return Some(UnitDef { factor: 1.0, dim: temp, offset: 273.15 });
    }
    if matches!(raw, "°F" | "℉") || matches!(l, "f" | "fahrenheit" | "degf" | "degree fahrenheit" | "degrees fahrenheit") {
        return Some(UnitDef { factor: 5.0 / 9.0, dim: temp, offset: 459.67 });
    }
    if matches!(l, "k" | "kelvin" | "kelvins") {
        return Some(def(1.0, temp));
    }
    let found: Option<(f64, Dim)> = match l {
        // length
        "m" | "meter" | "meters" | "metre" | "metres" => Some((1.0, length)),
        "km" | "kilometer" | "kilometers" | "kilometre" | "kilometres" => Some((1000.0, length)),
        "cm" | "centimeter" | "centimeters" => Some((0.01, length)),
        "mm" | "millimeter" | "millimeters" => Some((0.001, length)),
        "µm" | "μm" | "um" | "micrometer" | "micrometers" | "micron" => Some((1e-6, length)),
        "nm" | "nanometer" | "nanometers" => Some((1e-9, length)),
        "pm" | "picometer" => Some((1e-12, length)),
        "in" | "inch" | "inches" => Some((0.0254, length)),
        "ft" | "foot" | "feet" => Some((0.3048, length)),
        "yd" | "yard" | "yards" => Some((0.9144, length)),
        "mi" | "mile" | "miles" => Some((1609.344, length)),
        "nmi" | "nautical mile" | "nautical miles" => Some((1852.0, length)),
        "angstrom" | "å" => Some((1e-10, length)),
        "au" | "astronomical unit" => Some((1.495978707e11, length)),
        "ly" | "light year" | "light-year" => Some((9.4607304725808e15, length)),
        // mass
        "kg" | "kilogram" | "kilograms" => Some((1.0, mass)),
        "g" | "gram" | "grams" => Some((0.001, mass)),
        "mg" | "milligram" | "milligrams" => Some((1e-6, mass)),
        "µg" | "μg" | "ug" | "microgram" => Some((1e-9, mass)),
        "t" | "tonne" | "tonnes" | "metric ton" => Some((1000.0, mass)),
        "lb" | "lbs" | "pound" | "pounds" => Some((0.45359237, mass)),
        "oz" | "ounce" | "ounces" => Some((0.028349523125, mass)),
        "stone" => Some((6.35029318, mass)),
        "u" | "amu" | "dalton" | "da" => Some((1.66053906660e-27, mass)),
        "gr" | "grain" | "grains" => Some((6.479891e-5, mass)),
        // time
        "s" | "sec" | "second" | "seconds" => Some((1.0, time)),
        "ms" | "millisecond" | "milliseconds" => Some((0.001, time)),
        "µs" | "μs" | "us" | "microsecond" => Some((1e-6, time)),
        "ns" | "nanosecond" => Some((1e-9, time)),
        "min" | "minute" | "minutes" => Some((60.0, time)),
        "h" | "hr" | "hour" | "hours" => Some((3600.0, time)),
        "day" | "days" | "d" => Some((86400.0, time)),
        "week" | "weeks" => Some((604800.0, time)),
        "year" | "years" | "yr" => Some((31557600.0, time)),
        // amount
        "mol" | "mole" | "moles" => Some((1.0, amount)),
        "mmol" => Some((0.001, amount)),
        "kmol" => Some((1000.0, amount)),
        "µmol" | "umol" => Some((1e-6, amount)),
        // volume
        "l" | "liter" | "liters" | "litre" | "litres" => Some((0.001, volume)),
        "ml" | "milliliter" | "milliliters" | "millilitre" | "millilitres" => Some((1e-6, volume)),
        "cm3" | "cc" => Some((1e-6, volume)),
        "m3" => Some((1.0, volume)),
        "dm3" => Some((0.001, volume)),
        "dl" | "deciliter" => Some((1e-4, volume)),
        "gal" | "gallon" | "gallons" => Some((0.003785411784, volume)),
        "qt" | "quart" | "quarts" => Some((0.000946352946, volume)),
        "pt" | "pint" | "pints" => Some((0.000473176473, volume)),
        "fl_oz" | "floz" | "fluid ounce" => Some((2.95735295625e-5, volume)),
        "cup" | "cups" => Some((0.0002365882365, volume)),
        "in3" => Some((1.6387064e-5, volume)),
        "ft3" => Some((0.028316846592, volume)),
        // area
        "m2" | "m^2" | "square meter" | "square meters" => Some((1.0, area)),
        "km2" | "km^2" => Some((1e6, area)),
        "cm2" | "cm^2" => Some((1e-4, area)),
        "mm2" | "mm^2" => Some((1e-6, area)),
        "ha" | "hectare" | "hectares" => Some((1e4, area)),
        "acre" | "acres" => Some((4046.8564224, area)),
        "ft2" | "ft^2" => Some((0.09290304, area)),
        "in2" | "in^2" => Some((0.00064516, area)),
        "mi2" | "mi^2" => Some((2589988.110336, area)),
        // speed
        "m/s" | "mps" => Some((1.0, Dim { l: 1, t: -1, ..Dim::zero() })),
        "km/h" | "kmh" | "kph" => Some((1000.0 / 3600.0, Dim { l: 1, t: -1, ..Dim::zero() })),
        "mph" | "mi/h" => Some((0.44704, Dim { l: 1, t: -1, ..Dim::zero() })),
        "knot" | "knots" | "kn" => Some((0.5144444444444445, Dim { l: 1, t: -1, ..Dim::zero() })),
        "ft/s" => Some((0.3048, Dim { l: 1, t: -1, ..Dim::zero() })),
        "cm/s" => Some((0.01, Dim { l: 1, t: -1, ..Dim::zero() })),
        // force
        "n" | "newton" | "newtons" => Some((1.0, Dim { l: 1, m: 1, t: -2, ..Dim::zero() })),
        "kn-force" | "kilonewton" => Some((1000.0, Dim { l: 1, m: 1, t: -2, ..Dim::zero() })),
        "dyn" | "dyne" | "dynes" => Some((1e-5, Dim { l: 1, m: 1, t: -2, ..Dim::zero() })),
        "lbf" | "pound-force" => Some((4.4482216152605, Dim { l: 1, m: 1, t: -2, ..Dim::zero() })),
        "kgf" => Some((9.80665, Dim { l: 1, m: 1, t: -2, ..Dim::zero() })),
        // energy
        "j" | "joule" | "joules" => Some((1.0, Dim { l: 2, m: 1, t: -2, ..Dim::zero() })),
        "kj" | "kilojoule" | "kilojoules" => Some((1000.0, Dim { l: 2, m: 1, t: -2, ..Dim::zero() })),
        "mj" | "megajoule" => Some((1e6, Dim { l: 2, m: 1, t: -2, ..Dim::zero() })),
        "cal" | "calorie" | "calories" => Some((4.184, Dim { l: 2, m: 1, t: -2, ..Dim::zero() })),
        "kcal" | "kilocalorie" => Some((4184.0, Dim { l: 2, m: 1, t: -2, ..Dim::zero() })),
        "wh" | "watt-hour" => Some((3600.0, Dim { l: 2, m: 1, t: -2, ..Dim::zero() })),
        "kwh" => Some((3.6e6, Dim { l: 2, m: 1, t: -2, ..Dim::zero() })),
        "ev" | "electronvolt" => Some((1.602176634e-19, Dim { l: 2, m: 1, t: -2, ..Dim::zero() })),
        "kev" => Some((1.602176634e-16, Dim { l: 2, m: 1, t: -2, ..Dim::zero() })),
        "mev" => Some((1.602176634e-13, Dim { l: 2, m: 1, t: -2, ..Dim::zero() })),
        "btu" => Some((1055.05585262, Dim { l: 2, m: 1, t: -2, ..Dim::zero() })),
        "erg" => Some((1e-7, Dim { l: 2, m: 1, t: -2, ..Dim::zero() })),
        // power
        "w" | "watt" | "watts" => Some((1.0, Dim { l: 2, m: 1, t: -3, ..Dim::zero() })),
        "kw" | "kilowatt" => Some((1000.0, Dim { l: 2, m: 1, t: -3, ..Dim::zero() })),
        "mw" | "megawatt" => Some((1e6, Dim { l: 2, m: 1, t: -3, ..Dim::zero() })),
        "hp" | "horsepower" => Some((745.6998715822702, Dim { l: 2, m: 1, t: -3, ..Dim::zero() })),
        // pressure
        "pa" | "pascal" | "pascals" => Some((1.0, Dim { l: -1, m: 1, t: -2, ..Dim::zero() })),
        "kpa" | "kilopascal" => Some((1000.0, Dim { l: -1, m: 1, t: -2, ..Dim::zero() })),
        "mpa" | "megapascal" => Some((1e6, Dim { l: -1, m: 1, t: -2, ..Dim::zero() })),
        "bar" => Some((1e5, Dim { l: -1, m: 1, t: -2, ..Dim::zero() })),
        "mbar" => Some((100.0, Dim { l: -1, m: 1, t: -2, ..Dim::zero() })),
        "atm" | "atmosphere" | "atmospheres" => Some((101325.0, Dim { l: -1, m: 1, t: -2, ..Dim::zero() })),
        "mmhg" => Some((133.322387415, Dim { l: -1, m: 1, t: -2, ..Dim::zero() })),
        "torr" => Some((133.32236842105263, Dim { l: -1, m: 1, t: -2, ..Dim::zero() })),
        "psi" => Some((6894.757293168, Dim { l: -1, m: 1, t: -2, ..Dim::zero() })),
        // frequency
        "hz" | "hertz" => Some((1.0, Dim { t: -1, ..Dim::zero() })),
        "khz" => Some((1000.0, Dim { t: -1, ..Dim::zero() })),
        "mhz" => Some((1e6, Dim { t: -1, ..Dim::zero() })),
        "ghz" => Some((1e9, Dim { t: -1, ..Dim::zero() })),
        "thz" => Some((1e12, Dim { t: -1, ..Dim::zero() })),
        // angle
        "rad" | "radian" | "radians" => Some((1.0, Dim { a: 1, ..Dim::zero() })),
        "deg" | "degree" | "degrees" | "°" => Some((std::f64::consts::PI / 180.0, Dim { a: 1, ..Dim::zero() })),
        "grad" | "gradian" | "gradians" | "gon" => Some((std::f64::consts::PI / 200.0, Dim { a: 1, ..Dim::zero() })),
        "turn" | "turns" | "revolution" | "rev" => Some((2.0 * std::f64::consts::PI, Dim { a: 1, ..Dim::zero() })),
        "arcmin" | "arcminute" => Some((std::f64::consts::PI / 10800.0, Dim { a: 1, ..Dim::zero() })),
        "arcsec" | "arcsecond" => Some((std::f64::consts::PI / 648000.0, Dim { a: 1, ..Dim::zero() })),
        // data
        "bit" | "bits" | "b" => Some((1.0, Dim { b: 1, ..Dim::zero() })),
        "byte" | "bytes" => Some((8.0, Dim { b: 1, ..Dim::zero() })),
        "kb" => Some((8000.0, Dim { b: 1, ..Dim::zero() })),
        "mb" => Some((8e6, Dim { b: 1, ..Dim::zero() })),
        "gb" => Some((8e9, Dim { b: 1, ..Dim::zero() })),
        "tb" => Some((8e12, Dim { b: 1, ..Dim::zero() })),
        "kib" => Some((8192.0, Dim { b: 1, ..Dim::zero() })),
        "mib" => Some((8388608.0, Dim { b: 1, ..Dim::zero() })),
        "gib" => Some((8589934592.0, Dim { b: 1, ..Dim::zero() })),
        "tib" => Some((8796093022208.0, Dim { b: 1, ..Dim::zero() })),
        // concentration
        "molar" | "mol/l" => Some((1000.0, Dim { l: -3, n: 1, ..Dim::zero() })),
        // electric
        "coulomb" | "cb" => Some((1.0, Dim { i: 1, t: 1, ..Dim::zero() })),
        "ampere" | "amp" | "amperes" | "a" => Some((1.0, Dim { i: 1, ..Dim::zero() })),
        "volt" | "volts" | "v" => Some((1.0, Dim { l: 2, m: 1, t: -3, i: -1, ..Dim::zero() })),
        "ohm" | "ohms" | "ω" => Some((1.0, Dim { l: 2, m: 1, t: -3, i: -2, ..Dim::zero() })),
        _ => None,
    };
    if let Some((factor, dim)) = found {
        return Some(def(factor, dim));
    }
    if raw == "M" {
        return Some(def(1000.0, Dim { l: -3, n: 1, ..Dim::zero() }));
    }
    None
}

/// Parse a (possibly compound) unit expression into factor and dimension.
fn parse_unit(expr: &str) -> Result<(f64, Dim, f64), ToolError> {
    let trimmed = expr.trim();
    if let Some(single) = lookup(trimmed) {
        return Ok((single.factor, single.dim, single.offset));
    }
    // Compound expression parser.
    let chars: Vec<char> = trimmed.chars().collect();
    let mut pos = 0usize;
    fn parse_expr(chars: &[char], pos: &mut usize) -> Result<(f64, Dim), ToolError> {
        let (mut factor, mut dim) = parse_term(chars, pos)?;
        loop {
            skip_spaces(chars, pos);
            if *pos < chars.len() && (chars[*pos] == '*' || chars[*pos] == '·' || chars[*pos] == '.') {
                *pos += 1;
                let (f, d) = parse_term(chars, pos)?;
                factor *= f;
                dim = dim.add(d, 1);
            } else if *pos < chars.len() && chars[*pos] == '/' {
                *pos += 1;
                let (f, d) = parse_term(chars, pos)?;
                factor /= f;
                dim = dim.add(d, -1);
            } else if *pos < chars.len() && chars[*pos].is_whitespace() {
                // Implicit multiplication: "kg m/s^2"
                let (f, d) = parse_term(chars, pos)?;
                factor *= f;
                dim = dim.add(d, 1);
            } else {
                break;
            }
        }
        Ok((factor, dim))
    }
    fn parse_term(chars: &[char], pos: &mut usize) -> Result<(f64, Dim), ToolError> {
        skip_spaces(chars, pos);
        let (base_factor, base_dim) = if *pos < chars.len() && chars[*pos] == '(' {
            *pos += 1;
            let (f, d) = parse_expr(chars, pos)?;
            if *pos < chars.len() && chars[*pos] == ')' {
                *pos += 1;
            }
            (f, d)
        } else {
            let start = *pos;
            while *pos < chars.len() && (chars[*pos].is_alphanumeric() || matches!(chars[*pos], 'µ' | 'μ' | '°' | 'Ω' | 'ω' | 'å')) {
                *pos += 1;
            }
            let name: String = chars[start..*pos].iter().collect();
            if name.is_empty() {
                return Err(ToolError::new("parse_error", "Unknown unit in compound unit expression".to_string()));
            }
            let def = lookup(&name).ok_or_else(|| ToolError::invalid(format!("Unknown unit: {name}")))?;
            (def.factor, def.dim)
        };
        skip_spaces(chars, pos);
        if *pos < chars.len() && chars[*pos] == '^' {
            *pos += 1;
            let start = *pos;
            if *pos < chars.len() && chars[*pos] == '-' {
                *pos += 1;
            }
            while *pos < chars.len() && chars[*pos].is_ascii_digit() {
                *pos += 1;
            }
            let exp: i32 = chars[start..*pos].iter().collect::<String>().parse().unwrap_or(1);
            return Ok((base_factor.powi(exp), base_dim.scale(exp)));
        }
        Ok((base_factor, base_dim))
    }
    fn skip_spaces(chars: &[char], pos: &mut usize) {
        while *pos < chars.len() && chars[*pos].is_whitespace() {
            *pos += 1;
        }
    }
    let (factor, dim) = parse_expr(&chars, &mut pos)?;
    Ok((factor, dim, 0.0))
}

fn parse_number(text: &str) -> Option<f64> {
    let t = text.trim();
    if let Some((a, b)) = t.split_once('/') {
        let n: f64 = a.trim().parse().ok()?;
        let d: f64 = b.trim().parse().ok()?;
        if d != 0.0 {
            return Some(n / d);
        }
    }
    t.parse().ok()
}

pub fn convert_units(args: &Value) -> Result<Value, ToolError> {
    let mut query_text = String::new();
    let (value, from, to) = if let (Some(v), Some(f), Some(t)) = (
        arg_f64(args, &["value", "amount"]),
        arg_str(args, &["from_unit", "from"]),
        arg_str(args, &["to_unit", "to"]),
    ) {
        (v, f, t)
    } else {
        let query = require_text(args, &["query", "input", "text", "expression"], "query")?;
        query_text = query.clone();
        let (left, right) = if let Some((l, r)) = query.split_once(" to ") {
            (l.trim().to_string(), r.trim().to_string())
        } else if let Some((l, r)) = query.split_once("->") {
            (l.trim().to_string(), r.trim().to_string())
        } else if let Some((l, r)) = query.split_once(" into ") {
            (l.trim().to_string(), r.trim().to_string())
        } else if let Some((l, r)) = query.split_once(" in ") {
            (l.trim().to_string(), r.trim().to_string())
        } else {
            return Err(ToolError::invalid("Could not read the conversion; use e.g. '1 km to m'"));
        };
        // Split the left part into number + unit.
        let mut split_at = 0usize;
        let chars: Vec<char> = left.chars().collect();
        while split_at < chars.len() && (chars[split_at].is_ascii_digit() || matches!(chars[split_at], '.' | '/' | '-' | '+' | 'e' | 'E')) {
            split_at += 1;
        }
        let number_text: String = chars[..split_at].iter().collect();
        let unit_text: String = chars[split_at..].iter().collect();
        let value = parse_number(&number_text).ok_or_else(|| ToolError::invalid(format!("Could not read the number in {query:?}")))?;
        let unit_text = unit_text.trim().to_string();
        if unit_text.is_empty() {
            return Err(ToolError::invalid(format!("Could not read the source unit in {query:?}")));
        }
        (value, unit_text, right)
    };
    let (from_factor, from_dim, from_offset) = parse_unit(&from)?;
    let (to_factor, to_dim, to_offset) = parse_unit(&to)?;
    if from_dim != to_dim {
        return Err(ToolError::invalid(format!(
            "Cannot convert {from} ({}) to {to} ({}): incompatible dimensions",
            from_dim.label(),
            to_dim.label()
        )));
    }
    let base = (value + from_offset) * from_factor;
    let result = base / to_factor - to_offset;
    let exact_text = if (result - result.round()).abs() < 1e-9 && result.abs() < 1e15 {
        format!("{}", result.round() as i128)
    } else {
        let r = Rat::parse_decimal(&format!("{result:.12}")).unwrap_or(Rat::int(0));
        r.terminating_decimal().unwrap_or_else(|| fmt_sig(result, 10))
    };
    let formatted = format!("{} {to}", fmt_sig(result, 6));
    let mut map = Map::new();
    map.insert("input_value".into(), json!(value));
    map.insert("from_unit".into(), json!(from));
    map.insert("to_unit".into(), json!(to));
    map.insert("result".into(), json!((result * 1e10).round() / 1e10));
    map.insert("value".into(), json!((result * 1e10).round() / 1e10));
    map.insert("exact".into(), json!(exact_text));
    map.insert("exact_decimal".into(), json!(exact_text));
    map.insert("formatted".into(), json!(formatted));
    map.insert("expression".into(), json!(formatted));
    map.insert("dimensions".into(), from_dim.map());
    map.insert("dimension_label".into(), json!(from_dim.label()));
    map.insert("factor_from".into(), json!(from_factor));
    map.insert("factor_to".into(), json!(to_factor));
    map.insert("steps".into(), json!([
        format!("Identify dimensions: {} = {}", from_dim.label(), to_dim.label()),
        format!("Multiply by {from_factor} to SI base, then divide by {to_factor}."),
        format!("{value} {from} = {formatted}")
    ]));
    if !query_text.is_empty() {
        map.insert("query".into(), json!(query_text));
    }
    map.insert("latex".into(), json!(formatted));
    map.insert("result_latex".into(), json!(formatted));
    map.insert("summary".into(), json!(formatted));
    map.insert("ok".into(), json!(true));
    map.insert("tool".into(), json!("convert_units"));
    Ok(Value::Object(map))
}

