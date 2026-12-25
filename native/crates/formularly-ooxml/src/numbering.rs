//! Display equation numbering: tab stops, `SEQ` counters, `REF` references
//! and the bookmarks that connect them.
//!
//! Word does the counting with ordinary fields.  The writer emits the cached
//! result beside each field so viewers that do not recalculate fields still
//! show the right number, and wraps the visible number in a `meqnum_<core>`
//! bookmark so `REF` fields can point at it.

use serde_json::Value;

/// Default counter name used in `SEQ` fields.
pub const DEFAULT_SEQ_NAME: &str = "Equation";

/// Numbering settings read from the payload's `numbering` object.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct NumberingConfig {
    pub seq_name: String,
    pub template: String,
    pub bookmark: Option<String>,
    pub value: Option<u32>,
    pub chapter_style: Option<String>,
    pub chapter_sep: String,
}

impl Default for NumberingConfig {
    fn default() -> Self {
        NumberingConfig {
            seq_name: DEFAULT_SEQ_NAME.to_string(),
            template: "({n})".to_string(),
            bookmark: None,
            value: None,
            chapter_style: None,
            chapter_sep: "-".to_string(),
        }
    }
}

impl NumberingConfig {
    /// Read the settings from a payload; `None` when the payload carries no
    /// numbering object.
    pub fn from_payload(payload: &Value) -> Option<Self> {
        let obj = payload.get("numbering")?.as_object()?;
        let mut cfg = NumberingConfig::default();
        if let Some(name) = obj
            .get("seq_name")
            .or_else(|| obj.get("seq"))
            .and_then(|v| v.as_str())
            .filter(|s| !s.is_empty())
        {
            cfg.seq_name = name.to_string();
        }
        if let Some(template) = obj.get("template").and_then(|v| v.as_str()).filter(|s| !s.is_empty()) {
            cfg.template = template.to_string();
        }
        if let Some(bookmark) = obj.get("bookmark").and_then(|v| v.as_str()).filter(|s| !s.is_empty()) {
            cfg.bookmark = Some(bookmark.to_string());
        }
        if let Some(value) = obj.get("value").and_then(|v| v.as_u64()) {
            if value >= 1 && value <= u32::MAX as u64 {
                cfg.value = Some(value as u32);
            }
        }
        if let Some(style) = obj.get("chapter_style").and_then(|v| v.as_str()).filter(|s| !s.is_empty()) {
            cfg.chapter_style = Some(style.to_string());
        }
        if let Some(sep) = obj.get("chapter_sep").and_then(|v| v.as_str()) {
            cfg.chapter_sep = sep.to_string();
        }
        Some(cfg)
    }

    /// The bookmark wrapping the visible number.
    pub fn number_bookmark(&self, eq_id: &str) -> String {
        self.bookmark
            .clone()
            .unwrap_or_else(|| crate::object::bookmark_for(eq_id, true))
    }
}

/// Whether a payload requests a displayed equation number.
pub fn is_numbered(payload: &Value) -> bool {
    crate::object::is_numbered(payload)
}

/// Split a number template around its placeholder.
///
/// `({n})` becomes `("(", ")")`; `{chapter}.{counter}` becomes `("", "")`
/// with the chapter handled by a separate field.  Placeholders that cannot
/// be rendered as literal text are dropped from the prefix and suffix.
pub fn template_parts(template: &str) -> (String, String) {
    let (pre, suf) = if let Some((a, b)) = template.split_once("{n}") {
        (a, b)
    } else if let Some((a, b)) = template.split_once("{counter}") {
        (a, b)
    } else {
        (template, "")
    };
    let clean = |text: &str| {
        text.replace("{chapter}", "")
            .replace("{counter}", "")
            .replace("{n}", "")
    };
    (clean(pre), clean(suf))
}

/// Render the visible number text for a template and cached counter value.
pub fn format_display(template: &str, counter: u32, chapter: Option<&str>) -> String {
    let number = match chapter {
        Some(ch) if !ch.is_empty() => format!("{}{}{}", ch, "-", counter),
        _ => counter.to_string(),
    };
    template
        .replace("{n}", &number)
        .replace("{counter}", &counter.to_string())
        .replace("{chapter}", chapter.unwrap_or(""))
}

/// Round a point value to whole twips.
pub fn pt_to_twips(points: f64) -> i64 {
    crate::object::round_half_up(points * 20.0)
}

/// Centre and right tab stops for a display equation paragraph.
pub fn tab_positions(content_width_twips: i64) -> (i64, i64) {
    let width = content_width_twips.max(720);
    (width / 2, width)
}

// ---------------------------------------------------------------------------
// WordprocessingML field fragments
// ---------------------------------------------------------------------------

/// One run holding literal text.
pub fn text_run(text: &str) -> String {
    let space = if text.starts_with(' ') || text.ends_with(' ') || text.is_empty() {
        " xml:space=\"preserve\""
    } else {
        ""
    };
    format!(
        "<w:r><w:t{}>{}</w:t></w:r>",
        space,
        crate::xml::escape_text(text)
    )
}

/// One run holding a single tab character.
pub fn tab_run() -> String {
    "<w:r><w:tab/></w:r>".to_string()
}

fn fld_char(kind: &str) -> String {
    format!("<w:r><w:fldChar w:fldCharType=\"{kind}\"/></w:r>")
}

fn instr_run(instr: &str) -> String {
    format!(
        "<w:r><w:instrText xml:space=\"preserve\">{}</w:instrText></w:r>",
        crate::xml::escape_text(instr)
    )
}

/// A complex field (begin / instrText / separate / cached result / end).
pub fn complex_field(instr: &str, cached: &str) -> String {
    format!(
        "{}{}{}{}{}",
        fld_char("begin"),
        instr_run(instr),
        fld_char("separate"),
        text_run(cached),
        fld_char("end")
    )
}

/// A `SEQ` counter field for `seq_name`.
pub fn seq_field(seq_name: &str, cached: u32) -> String {
    complex_field(&format!(" SEQ {seq_name} \\* ARABIC "), &cached.to_string())
}

/// A `STYLEREF` field naming the current chapter.
pub fn styleref_field(style_name: &str, cached: &str) -> String {
    complex_field(&format!(" STYLEREF {style_name} \\s "), cached)
}

/// A `REF` field pointing at a number bookmark.
pub fn ref_field(bookmark: &str, cached: &str, hyperlink: bool) -> String {
    let switches = if hyperlink { " \\h " } else { " " };
    complex_field(&format!(" REF {bookmark}{switches}"), cached)
}

/// The runs that display a bordered number: prefix, SEQ field, suffix.
///
/// `counter` is the cached value written into the field result; `chapter`
/// adds a `STYLEREF` prefix and separator when the configuration asks for it.
pub fn number_runs(cfg: &NumberingConfig, counter: u32, chapter: Option<&str>) -> String {
    let (pre, suf) = template_parts(&cfg.template);
    let mut out = String::new();
    if !pre.is_empty() {
        out.push_str(&text_run(&pre));
    }
    if let (Some(style), Some(chapter)) = (&cfg.chapter_style, chapter) {
        if !chapter.is_empty() {
            out.push_str(&styleref_field(style, chapter));
            out.push_str(&text_run(&cfg.chapter_sep));
        }
    }
    out.push_str(&seq_field(&cfg.seq_name, counter));
    if !suf.is_empty() {
        out.push_str(&text_run(&suf));
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn templates_split_and_format() {
        assert_eq!(template_parts("({n})"), ("(".to_string(), ")".to_string()));
        assert_eq!(template_parts("[{counter}]"), ("[".to_string(), "]".to_string()));
        assert_eq!(template_parts("{chapter}.{n}"), (".".to_string(), String::new()));
        assert_eq!(format_display("({n})", 3, None), "(3)");
        assert_eq!(format_display("({n})", 3, Some("2")), "(2-3)");
        assert_eq!(format_display("{chapter}.{counter}", 3, Some("2")), "2.3");
    }

    #[test]
    fn payload_configuration_is_read() {
        let payload = json!({"numbering": {"enabled": true, "seq_name": "Eqn", "template": "({n})",
                                            "bookmark": "meqnum_AAAAAAAAAAAA"}});
        assert!(is_numbered(&payload));
        let cfg = NumberingConfig::from_payload(&payload).unwrap();
        assert_eq!(cfg.seq_name, "Eqn");
        assert_eq!(cfg.number_bookmark("eq_AAAAAAAAAAAA"), "meqnum_AAAAAAAAAAAA");
        assert_eq!(NumberingConfig::default().number_bookmark("eq_AAAAAAAAAAAA"), "meqnum_AAAAAAAAAAAA");
    }

    #[test]
    fn fields_are_balanced() {
        let runs = number_runs(&NumberingConfig::default(), 2, None);
        assert_eq!(runs.matches("w:fldCharType=\"begin\"").count(), 1);
        assert_eq!(runs.matches("w:fldCharType=\"separate\"").count(), 1);
        assert_eq!(runs.matches("w:fldCharType=\"end\"").count(), 1);
        assert!(runs.contains(" SEQ Equation \\* ARABIC "));
        assert!(runs.contains(">(</w:t>"));
        assert!(runs.contains(">2</w:t>"));
        assert!(runs.contains(">)</w:t>"));
    }

    #[test]
    fn tabs_are_centre_and_right() {
        assert_eq!(tab_positions(8640), (4320, 8640));
        assert_eq!(tab_positions(9360), (4680, 9360));
    }
}
