//! Colour parsing and Windows colour references.

/// An 8-bit RGB colour with an optional alpha channel (alpha is ignored by GDI).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct Color {
    pub r: u8,
    pub g: u8,
    pub b: u8,
    pub a: u8,
}

impl Default for Color {
    fn default() -> Self {
        Color::BLACK
    }
}

impl Color {
    pub const BLACK: Color = Color { r: 0, g: 0, b: 0, a: 255 };
    pub const WHITE: Color = Color { r: 255, g: 255, b: 255, a: 255 };

    pub const fn rgb(r: u8, g: u8, b: u8) -> Self {
        Self { r, g, b, a: 255 }
    }

    pub const fn rgba(r: u8, g: u8, b: u8, a: u8) -> Self {
        Self { r, g, b, a }
    }

    /// Windows `COLORREF`: `0x00BBGGRR`.
    pub fn colorref(&self) -> u32 {
        (self.r as u32) | ((self.g as u32) << 8) | ((self.b as u32) << 16)
    }

    pub fn to_css(&self) -> String {
        format!("#{:02x}{:02x}{:02x}", self.r, self.g, self.b)
    }

    /// Parse CSS colour syntax: `#rgb`, `#rgba`, `#rrggbb`, `#rrggbbaa`, `rgb()`,
    /// `rgba()`, a set of named colours, `currentColor`, `none` and `transparent`.
    pub fn parse(text: &str, current: Color) -> Option<Self> {
        let s = text.trim();
        if s.is_empty() {
            return None;
        }
        let lower = s.to_ascii_lowercase();
        match lower.as_str() {
            "currentcolor" => return Some(current),
            "none" | "transparent" => return None,
            "black" => return Some(Color::BLACK),
            "white" => return Some(Color::WHITE),
            "red" => return Some(Color::rgb(255, 0, 0)),
            "green" => return Some(Color::rgb(0, 128, 0)),
            "lime" => return Some(Color::rgb(0, 255, 0)),
            "blue" => return Some(Color::rgb(0, 0, 255)),
            "yellow" => return Some(Color::rgb(255, 255, 0)),
            "cyan" | "aqua" => return Some(Color::rgb(0, 255, 255)),
            "magenta" | "fuchsia" => return Some(Color::rgb(255, 0, 255)),
            "gray" | "grey" => return Some(Color::rgb(128, 128, 128)),
            "silver" => return Some(Color::rgb(192, 192, 192)),
            "maroon" => return Some(Color::rgb(128, 0, 0)),
            "olive" => return Some(Color::rgb(128, 128, 0)),
            "navy" => return Some(Color::rgb(0, 0, 128)),
            "purple" => return Some(Color::rgb(128, 0, 128)),
            "teal" => return Some(Color::rgb(0, 128, 128)),
            "orange" => return Some(Color::rgb(255, 165, 0)),
            "darkgray" | "darkgrey" => return Some(Color::rgb(169, 169, 169)),
            "lightgray" | "lightgrey" => return Some(Color::rgb(211, 211, 211)),
            _ => {}
        }
        if let Some(hex) = s.strip_prefix('#') {
            let bytes = hex.as_bytes();
            let nibble = |c: u8| -> Option<u8> {
                match c {
                    b'0'..=b'9' => Some(c - b'0'),
                    b'a'..=b'f' => Some(c - b'a' + 10),
                    b'A'..=b'F' => Some(c - b'A' + 10),
                    _ => None,
                }
            };
            match bytes.len() {
                3 => {
                    let r = nibble(bytes[0])?;
                    let g = nibble(bytes[1])?;
                    let b = nibble(bytes[2])?;
                    return Some(Color::rgb(r * 17, g * 17, b * 17));
                }
                4 => {
                    let r = nibble(bytes[0])?;
                    let g = nibble(bytes[1])?;
                    let b = nibble(bytes[2])?;
                    let a = nibble(bytes[3])?;
                    return Some(Color::rgba(r * 17, g * 17, b * 17, a * 17));
                }
                6 => {
                    let r = nibble(bytes[0])? * 16 + nibble(bytes[1])?;
                    let g = nibble(bytes[2])? * 16 + nibble(bytes[3])?;
                    let b = nibble(bytes[4])? * 16 + nibble(bytes[5])?;
                    return Some(Color::rgb(r, g, b));
                }
                8 => {
                    let r = nibble(bytes[0])? * 16 + nibble(bytes[1])?;
                    let g = nibble(bytes[2])? * 16 + nibble(bytes[3])?;
                    let b = nibble(bytes[4])? * 16 + nibble(bytes[5])?;
                    let a = nibble(bytes[6])? * 16 + nibble(bytes[7])?;
                    return Some(Color::rgba(r, g, b, a));
                }
                _ => return None,
            }
        }
        if let Some(rest) = lower.strip_prefix("rgb(").or_else(|| lower.strip_prefix("rgba(")) {
            let inner = rest.strip_suffix(')')?;
            let parts: Vec<&str> = inner.split(',').map(|p| p.trim()).collect();
            if parts.len() != 3 && parts.len() != 4 {
                return None;
            }
            let channel = |p: &str| -> Option<u8> {
                if let Some(pct) = p.strip_suffix('%') {
                    let v: f64 = pct.trim().parse().ok()?;
                    Some((v * 255.0 / 100.0).round().clamp(0.0, 255.0) as u8)
                } else {
                    let v: f64 = p.parse().ok()?;
                    Some(v.round().clamp(0.0, 255.0) as u8)
                }
            };
            let r = channel(parts[0])?;
            let g = channel(parts[1])?;
            let b = channel(parts[2])?;
            let a = if parts.len() == 4 {
                let v: f64 = parts[3].parse().ok()?;
                (v.clamp(0.0, 1.0) * 255.0).round() as u8
            } else {
                255
            };
            return Some(Color::rgba(r, g, b, a));
        }
        None
    }
}
