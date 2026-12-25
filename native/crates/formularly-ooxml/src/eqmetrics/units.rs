//! Exact unit conversions and rounding for Word and PowerPoint typography.
//!
//! Every length used by an equation object is defined from the same exact
//! ratios: 1 inch = 72 pt = 1440 twips = 2 half-points per pt = 914400 EMU;
//! 1 pt = 20 twips = 2 half-points = 12700 EMU; 1 twip = 635 EMU;
//! 1 WMF placeable unit = 1/32 pt; 1 baseline record unit = 1/16 pt;
//! 1 HIMETRIC unit = 1/100 mm = 360 EMU = 2540 per inch.
//!
//! Conversions parse the shortest decimal representation of the input and work
//! in integer decimal arithmetic, so a value such as `96.3` pt converts without
//! binary floating-point drift.  Rounding is half away from zero so negative
//! run positions (lowered pictures) round symmetrically.

pub const EMU_PER_INCH: i64 = 914400;
pub const EMU_PER_PT: i64 = 12700;
pub const TWIPS_PER_INCH: i64 = 1440;
pub const TWIPS_PER_PT: i64 = 20;
pub const HALFPOINTS_PER_PT: i64 = 2;
pub const POINTS_PER_INCH: i64 = 72;
pub const WMF_UNITS_PER_PT: i64 = 32;
pub const BASELINE_UNITS_PER_PT: i64 = 16;
pub const HIMETRIC_PER_INCH: i64 = 2540;
pub const EMU_PER_HIMETRIC: i64 = 360;
pub const EMU_PER_TWIP: i64 = 635;

/// Parse the shortest decimal representation of a number into
/// `(signed digits, decimal scale)` so conversions stay exact.
fn parse_decimal(value: f64) -> Option<(i128, u32)> {
    if !value.is_finite() {
        return None;
    }
    let text = format!("{}", value);
    let (negative, body) = match text.strip_prefix('-') {
        Some(rest) => (true, rest),
        None => (false, text.as_str()),
    };
    let (int_part, frac_part) = match body.split_once('.') {
        Some((i, f)) => (i, f),
        None => (body, ""),
    };
    if int_part.len() + frac_part.len() > 30 {
        return None;
    }
    let digits_text = format!("{}{}", int_part, frac_part);
    let mut digits: i128 = digits_text.parse().ok()?;
    if negative {
        digits = -digits;
    }
    Some((digits, frac_part.len() as u32))
}

fn round_ratio(numerator: i128, denominator: i128) -> Option<i128> {
    if denominator == 0 {
        return None;
    }
    let (num, den) = if denominator < 0 {
        (-numerator, -denominator)
    } else {
        (numerator, denominator)
    };
    let quotient = num / den;
    let remainder = num % den;
    let twice = remainder.abs().checked_mul(2)?;
    if twice >= den {
        if num >= 0 {
            quotient.checked_add(1)
        } else {
            quotient.checked_sub(1)
        }
    } else {
        Some(quotient)
    }
}

fn mul_div_round(value: f64, multiplier: i128, divisor: i128) -> i64 {
    if let Some((digits, scale)) = parse_decimal(value) {
        if let Some(numerator) = digits.checked_mul(multiplier) {
            if let Some(power) = 10i128.checked_pow(scale) {
                if let Some(denominator) = power.checked_mul(divisor) {
                    if let Some(result) = round_ratio(numerator, denominator) {
                        if let Ok(out) = i64::try_from(result) {
                            return out;
                        }
                    }
                }
            }
        }
    }
    (value * multiplier as f64 / divisor as f64).round() as i64
}

/// Round to the nearest integer with ties away from zero.
pub fn round_half_away(value: f64) -> i64 {
    if let Some((digits, scale)) = parse_decimal(value) {
        if let Some(power) = 10i128.checked_pow(scale) {
            if let Some(result) = round_ratio(digits, power) {
                if let Ok(out) = i64::try_from(result) {
                    return out;
                }
            }
        }
    }
    value.round() as i64
}

/// Points to English Metric Units (12700 EMU per point).
pub fn pt_to_emu(pt: f64) -> i64 {
    mul_div_round(pt, EMU_PER_PT as i128, 1)
}

/// Points to twentieths of a point (twips, 20 per point).
pub fn pt_to_twips(pt: f64) -> i64 {
    mul_div_round(pt, TWIPS_PER_PT as i128, 1)
}

/// Points to half-points (the unit of `w:position` and `w:sz`).
pub fn pt_to_halfpoints(pt: f64) -> i64 {
    mul_div_round(pt, HALFPOINTS_PER_PT as i128, 1)
}

/// Points to HIMETRIC units (0.01 mm), rounded to nearest.
pub fn pt_to_himetric(pt: f64) -> i64 {
    mul_div_round(pt, HIMETRIC_PER_INCH as i128, POINTS_PER_INCH as i128)
}

pub fn emu_to_pt(emu: f64) -> f64 {
    emu / EMU_PER_PT as f64
}

pub fn twips_to_pt(twips: f64) -> f64 {
    twips / TWIPS_PER_PT as f64
}

pub fn halfpoints_to_pt(halfpoints: f64) -> f64 {
    halfpoints / HALFPOINTS_PER_PT as f64
}

pub fn twips_to_emu(twips: f64) -> i64 {
    if let Some((digits, scale)) = parse_decimal(twips) {
        if let Some(numerator) = digits.checked_mul(EMU_PER_TWIP as i128) {
            if let Some(power) = 10i128.checked_pow(scale) {
                if let Some(result) = round_ratio(numerator, power) {
                    if let Ok(out) = i64::try_from(result) {
                        return out;
                    }
                }
            }
        }
    }
    (twips * EMU_PER_TWIP as f64) as i64
}

pub fn emu_to_twips(emu: f64) -> i64 {
    mul_div_round(emu, 1, EMU_PER_TWIP as i128)
}

pub fn himetric_to_pt(himetric: f64) -> f64 {
    himetric * POINTS_PER_INCH as f64 / HIMETRIC_PER_INCH as f64
}

/// Format a point size with up to `places` decimals and no trailing zeros.
pub fn format_pt(value: f64, places: usize) -> String {
    let mut text = format!("{:.*}", places, value);
    while text.ends_with('0') {
        text.pop();
    }
    if text.ends_with('.') {
        text.pop();
    }
    if text.is_empty() || text == "-0" {
        "0".to_string()
    } else {
        text
    }
}

/// VML `style` value for a picture shape (`width:96pt;height:35pt`).
pub fn vml_size_style(width_pt: f64, height_pt: f64, places: usize) -> String {
    format!("width:{}pt;height:{}pt", format_pt(width_pt, places), format_pt(height_pt, places))
}

/// CSS-in-VML equivalent used by some producers.
pub fn css_size_style(width_pt: f64, height_pt: f64, places: usize) -> String {
    vml_size_style(width_pt, height_pt, places)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn half_away_from_zero() {
        assert_eq!(round_half_away(0.5), 1);
        assert_eq!(round_half_away(1.5), 2);
        assert_eq!(round_half_away(2.5), 3);
        assert_eq!(round_half_away(-0.5), -1);
        assert_eq!(round_half_away(-2.5), -3);
        assert_eq!(round_half_away(0.49999999999999994), 0);
        assert_eq!(round_half_away(0.0), 0);
    }

    #[test]
    fn conversion_ratios() {
        assert_eq!(EMU_PER_PT * POINTS_PER_INCH, EMU_PER_INCH);
        assert_eq!(TWIPS_PER_PT * POINTS_PER_INCH, TWIPS_PER_INCH);
        assert_eq!(EMU_PER_TWIP, 635);
    }

    #[test]
    fn point_conversions() {
        assert_eq!(pt_to_emu(1.0), 12700);
        assert_eq!(pt_to_emu(96.3), 1223010);
        assert_eq!(pt_to_emu(35.0), 444500);
        assert_eq!(pt_to_emu(0.1), 1270);
        assert_eq!(pt_to_twips(96.3), 1926);
        assert_eq!(pt_to_twips(13.95), 279);
        assert_eq!(pt_to_twips(35.0), 700);
        assert_eq!(pt_to_halfpoints(6.804), 14);
        assert_eq!(pt_to_halfpoints(-6.804), -14);
        assert_eq!(pt_to_himetric(96.0), 3387);
    }

    #[test]
    fn inverse_conversions() {
        assert!((emu_to_pt(12700.0) - 1.0).abs() < 1e-9);
        assert!((emu_to_pt(1219200.0) - 96.0).abs() < 1e-9);
        assert!((twips_to_pt(700.0) - 35.0).abs() < 1e-9);
        assert!((halfpoints_to_pt(-24.0) + 12.0).abs() < 1e-9);
        assert!((himetric_to_pt(3386.0) - 95.9811).abs() < 1e-4);
        assert_eq!(twips_to_emu(700.0), 444500);
        assert_eq!(emu_to_twips(444500.0), 700);
    }

    #[test]
    fn formatting() {
        assert_eq!(format_pt(96.3, 3), "96.3");
        assert_eq!(format_pt(96.0, 3), "96");
        assert_eq!(format_pt(96.30000001, 3), "96.3");
        assert_eq!(format_pt(0.0, 3), "0");
        assert_eq!(vml_size_style(9.0, 14.0, 3), "width:9pt;height:14pt");
        assert_eq!(vml_size_style(96.3, 34.6, 3), "width:96.3pt;height:34.6pt");
    }
}
