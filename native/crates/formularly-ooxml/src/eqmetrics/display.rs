//! Display-equation geometry: centring, tab stops and cell widths.
//!
//! The display style puts a centre tab stop at the middle of the text width
//! and a right tab stop at the right text edge, then lays the line out as
//! `TAB equation` (unnumbered), `TAB equation TAB number` (right-numbered) or
//! `number TAB equation` (left-numbered).  The same geometry is computed here
//! from a section's page size, margins, gutter, columns and paragraph indents,
//! and from a table cell's width and cell margins.

use super::units::round_half_away;

/// ECMA-376 default cell left/right margin in twips (0.075 in).
pub const DEFAULT_CELL_MARGIN_TWIPS: i64 = 108;
/// Inside a table cell, tab stops are only added when the text area is wider
/// than half an inch (720 twips).
pub const MIN_TABLE_TAB_WIDTH_TWIPS: i64 = 720;

/// Page and column geometry of a Word section, in twips.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SectionGeometry {
    pub page_width_twips: i64,
    pub page_height_twips: i64,
    pub margin_left_twips: i64,
    pub margin_right_twips: i64,
    pub margin_top_twips: i64,
    pub margin_bottom_twips: i64,
    pub gutter_twips: i64,
    pub columns: i64,
    pub column_space_twips: i64,
}

impl Default for SectionGeometry {
    fn default() -> Self {
        Self {
            page_width_twips: 12240,
            page_height_twips: 15840,
            margin_left_twips: 1440,
            margin_right_twips: 1440,
            margin_top_twips: 1440,
            margin_bottom_twips: 1440,
            gutter_twips: 0,
            columns: 1,
            column_space_twips: 720,
        }
    }
}

impl SectionGeometry {
    /// Page width minus both margins and the binding gutter.
    pub fn usable_width_twips(&self) -> i64 {
        (self.page_width_twips - self.margin_left_twips - self.margin_right_twips - self.gutter_twips).max(0)
    }

    /// Width of one text column; remainder twips go to the first columns.
    pub fn column_width_twips(&self) -> i64 {
        let usable = self.usable_width_twips();
        let n = self.columns.max(1);
        if n == 1 {
            return usable;
        }
        (usable - (n - 1) * self.column_space_twips).max(0) / n
    }
}

/// Horizontal geometry available to one display-equation paragraph.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DisplayGeometry {
    pub column_width_twips: i64,
    pub content_width_twips: i64,
    pub indent_left_twips: i64,
    pub indent_right_twips: i64,
    pub centre_twips: i64,
    pub right_twips: i64,
    pub min_tab_width_twips: i64,
}

impl DisplayGeometry {
    pub fn has_room_for_tabs(&self) -> bool {
        self.content_width_twips >= self.min_tab_width_twips
    }

    /// Explicit `w:tab` stops for a display paragraph (empty if narrow).
    pub fn tab_stops(&self) -> Vec<(&'static str, i64)> {
        if !self.has_room_for_tabs() {
            return Vec::new();
        }
        vec![("center", self.centre_twips), ("right", self.right_twips)]
    }

    /// Horizontal offset from the text area's left edge to centre a box.
    pub fn centre_offset_twips(&self, width_twips: f64) -> i64 {
        round_half_away((self.content_width_twips as f64 - width_twips) / 2.0)
    }

    /// Absolute x of a centred box, measured from the left text margin.
    pub fn centre_x_twips(&self, width_twips: f64) -> i64 {
        self.indent_left_twips + self.centre_offset_twips(width_twips)
    }

    /// Scale factor that keeps a box inside the text width.
    pub fn fit_scale(&self, width_twips: f64) -> f64 {
        if width_twips <= 0.0 {
            return 1.0;
        }
        (self.content_width_twips as f64 / width_twips).min(1.0)
    }
}

/// Run order and tab stops for one display-equation line.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DisplayPlan {
    pub kind: String,
    pub runs: Vec<String>,
    pub tabs: Vec<(String, i64)>,
    pub jc: Option<String>,
    pub narrow: bool,
}

fn runs(values: &[&str]) -> Vec<String> {
    values.iter().map(|s| s.to_string()).collect()
}

/// Compute centre and right tab stops for a paragraph in a section.
pub fn display_geometry(
    section: &SectionGeometry,
    indent_left_twips: i64,
    indent_right_twips: i64,
    min_tab_width_twips: i64,
) -> DisplayGeometry {
    let column = section.column_width_twips();
    let content = (column - indent_left_twips - indent_right_twips).max(0);
    let left = indent_left_twips;
    let centre = left + round_half_away(content as f64 / 2.0);
    let right = left + content;
    DisplayGeometry {
        column_width_twips: column,
        content_width_twips: content,
        indent_left_twips: left,
        indent_right_twips,
        centre_twips: centre,
        right_twips: right,
        min_tab_width_twips,
    }
}

/// Tab-stop geometry for a display equation inside a table cell.
pub fn table_cell_geometry(
    cell_width_twips: i64,
    cell_margin_left_twips: i64,
    cell_margin_right_twips: i64,
    indent_left_twips: i64,
    indent_right_twips: i64,
    min_tab_width_twips: i64,
) -> DisplayGeometry {
    let column = (cell_width_twips - cell_margin_left_twips - cell_margin_right_twips).max(0);
    let content = (column - indent_left_twips - indent_right_twips).max(0);
    let left = indent_left_twips;
    let centre = left + round_half_away(content as f64 / 2.0);
    DisplayGeometry {
        column_width_twips: column,
        content_width_twips: content,
        indent_left_twips: left,
        indent_right_twips,
        centre_twips: centre,
        right_twips: left + content,
        min_tab_width_twips,
    }
}

/// Return the run order and tab stops for a display equation.
pub fn display_plan(geometry: &DisplayGeometry, numbered: bool, side: &str, method: &str) -> Result<DisplayPlan, String> {
    if method != "tabs" && method != "center" {
        return Err("method must be 'tabs' or 'center'".to_string());
    }
    if side != "left" && side != "right" {
        return Err("side must be 'left' or 'right'".to_string());
    }
    if !geometry.has_room_for_tabs() {
        if numbered {
            let run_list = if side == "left" {
                runs(&["number", "space", "equation"])
            } else {
                runs(&["equation", "space", "number"])
            };
            return Ok(DisplayPlan {
                kind: format!("{}_number", side),
                runs: run_list,
                tabs: Vec::new(),
                jc: None,
                narrow: true,
            });
        }
        return Ok(DisplayPlan {
            kind: "centre".to_string(),
            runs: runs(&["equation"]),
            tabs: Vec::new(),
            jc: Some("center".to_string()),
            narrow: true,
        });
    }
    if method == "center" && !numbered {
        return Ok(DisplayPlan {
            kind: "centre".to_string(),
            runs: runs(&["equation"]),
            tabs: Vec::new(),
            jc: Some("center".to_string()),
            narrow: false,
        });
    }
    let tabs: Vec<(String, i64)> = geometry.tab_stops().into_iter().map(|(k, v)| (k.to_string(), v)).collect();
    if !numbered {
        return Ok(DisplayPlan {
            kind: "centre".to_string(),
            runs: runs(&["tab", "equation"]),
            tabs: vec![("center".to_string(), geometry.centre_twips)],
            jc: None,
            narrow: false,
        });
    }
    if side == "left" {
        return Ok(DisplayPlan {
            kind: "left_number".to_string(),
            runs: runs(&["number", "tab", "equation"]),
            tabs,
            jc: None,
            narrow: false,
        });
    }
    Ok(DisplayPlan {
        kind: "right_number".to_string(),
        runs: runs(&["tab", "equation", "tab", "number"]),
        tabs,
        jc: None,
        narrow: false,
    })
}

/// Offset that centres content horizontally in a container (twips).
pub fn centre_offset_twips(container_width_twips: i64, content_width_twips: i64) -> i64 {
    round_half_away((container_width_twips - content_width_twips) as f64 / 2.0)
}

/// Offset that centres content horizontally in a container (EMU).
pub fn centre_offset_emu(container_width_emu: i64, content_width_emu: i64) -> i64 {
    round_half_away((container_width_emu - content_width_emu) as f64 / 2.0)
}

/// Largest integer size that fits a box without changing its aspect ratio.
pub fn fit_preserve_aspect(
    natural_width: i64,
    natural_height: i64,
    max_width: i64,
    max_height: i64,
    allow_upscale: bool,
) -> Result<(i64, i64), String> {
    if natural_width <= 0 || natural_height <= 0 {
        return Err("natural size must be positive".to_string());
    }
    if max_width <= 0 || max_height <= 0 {
        return Ok((max_width.max(1), max_height.max(1)));
    }
    let mut scale = (max_width as f64 / natural_width as f64).min(max_height as f64 / natural_height as f64);
    if !allow_upscale {
        scale = scale.min(1.0);
    }
    let width = round_half_away(natural_width as f64 * scale).max(1);
    let height = round_half_away(natural_height as f64 * scale).max(1);
    Ok((width, height))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn section_geometry_defaults_and_columns() {
        let section = SectionGeometry::default();
        assert_eq!(section.usable_width_twips(), 9360);
        assert_eq!(section.column_width_twips(), 9360);
        let section = SectionGeometry { gutter_twips: 720, columns: 2, column_space_twips: 720, ..Default::default() };
        assert_eq!(section.usable_width_twips(), 8640);
        assert_eq!(section.column_width_twips(), 3960);
        let section = SectionGeometry { page_width_twips: 12243, columns: 2, column_space_twips: 720, ..Default::default() };
        assert_eq!(section.column_width_twips(), 4321);
        let section = SectionGeometry { columns: 1, column_space_twips: 720, ..Default::default() };
        assert_eq!(section.column_width_twips(), 9360);
    }

    #[test]
    fn display_geometry_tabs_and_indents() {
        let geometry = display_geometry(&SectionGeometry::default(), 0, 0, MIN_TABLE_TAB_WIDTH_TWIPS);
        assert_eq!(geometry.content_width_twips, 9360);
        assert_eq!(geometry.centre_twips, 4680);
        assert_eq!(geometry.right_twips, 9360);
        assert_eq!(geometry.tab_stops(), vec![("center", 4680), ("right", 9360)]);
        assert!(geometry.has_room_for_tabs());
        let geometry = display_geometry(&SectionGeometry::default(), 360, 180, MIN_TABLE_TAB_WIDTH_TWIPS);
        assert_eq!(geometry.content_width_twips, 8820);
        assert_eq!(geometry.centre_twips, 360 + 4410);
        assert_eq!(geometry.right_twips, 360 + 8820);
        let section = SectionGeometry { page_width_twips: 12241, ..Default::default() };
        let geometry = display_geometry(&section, 0, 0, MIN_TABLE_TAB_WIDTH_TWIPS);
        assert_eq!(geometry.content_width_twips, 9361);
        assert_eq!(geometry.centre_twips, 4681);
        let section = SectionGeometry { gutter_twips: 720, columns: 2, column_space_twips: 720, ..Default::default() };
        let geometry = display_geometry(&section, 360, 180, MIN_TABLE_TAB_WIDTH_TWIPS);
        assert_eq!(geometry.content_width_twips, 3420);
        assert_eq!(geometry.centre_twips, 360 + 1710);
        assert_eq!(geometry.right_twips, 360 + 3420);
    }

    #[test]
    fn centre_offsets_and_fit() {
        let geometry = display_geometry(&SectionGeometry::default(), 0, 0, MIN_TABLE_TAB_WIDTH_TWIPS);
        assert_eq!(geometry.centre_offset_twips(3072.0), 3144);
        assert_eq!(geometry.centre_x_twips(3072.0), 3144);
        assert_eq!(centre_offset_twips(9360, 3072), 3144);
        assert_eq!(centre_offset_twips(1000, 1200), -100);
        assert_eq!(centre_offset_emu(12192000, 1219200), 5486400);
        assert_eq!(centre_offset_emu(1000, 1201), -101);
        assert_eq!(geometry.fit_scale(18720.0), 0.5);
        assert_eq!(geometry.fit_scale(1000.0), 1.0);
        assert_eq!(geometry.fit_scale(0.0), 1.0);
        assert_eq!(fit_preserve_aspect(200, 100, 100, 100, true).unwrap(), (100, 50));
        assert_eq!(fit_preserve_aspect(200, 100, 100, 100, false).unwrap(), (100, 50));
        assert_eq!(fit_preserve_aspect(50, 25, 100, 100, false).unwrap(), (50, 25));
        assert_eq!(fit_preserve_aspect(50, 25, 100, 100, true).unwrap(), (100, 50));
        assert!(fit_preserve_aspect(0, 10, 100, 100, true).is_err());
    }

    #[test]
    fn table_cell_geometry_and_plan() {
        let cell = table_cell_geometry(4000, DEFAULT_CELL_MARGIN_TWIPS, DEFAULT_CELL_MARGIN_TWIPS, 0, 0, MIN_TABLE_TAB_WIDTH_TWIPS);
        assert_eq!(cell.column_width_twips, 4000 - 216);
        assert_eq!(cell.centre_twips, round_half_away((4000 - 216) as f64 / 2.0));
        let narrow = table_cell_geometry(800, 108, 108, 0, 0, MIN_TABLE_TAB_WIDTH_TWIPS);
        assert!(!narrow.has_room_for_tabs());
        let plan = display_plan(&narrow, true, "right", "tabs").unwrap();
        assert!(plan.narrow);
        assert_eq!(plan.kind, "right_number");
        assert_eq!(plan.runs, vec!["equation", "space", "number"]);
        let plan = display_plan(&narrow, false, "right", "tabs").unwrap();
        assert_eq!(plan.kind, "centre");
        assert_eq!(plan.jc.as_deref(), Some("center"));
        let geometry = display_geometry(&SectionGeometry::default(), 0, 0, MIN_TABLE_TAB_WIDTH_TWIPS);
        let plan = display_plan(&geometry, false, "right", "tabs").unwrap();
        assert_eq!(plan.kind, "centre");
        assert_eq!(plan.runs, vec!["tab", "equation"]);
        assert_eq!(plan.tabs, vec![("center".to_string(), 4680)]);
        let plan = display_plan(&geometry, true, "right", "tabs").unwrap();
        assert_eq!(plan.runs, vec!["tab", "equation", "tab", "number"]);
        let plan = display_plan(&geometry, true, "left", "tabs").unwrap();
        assert_eq!(plan.runs, vec!["number", "tab", "equation"]);
        let plan = display_plan(&geometry, false, "right", "center").unwrap();
        assert_eq!(plan.jc.as_deref(), Some("center"));
        assert!(plan.tabs.is_empty());
        assert!(display_plan(&geometry, false, "right", "bogus").is_err());
        assert!(display_plan(&geometry, false, "middle", "tabs").is_err());
    }
}
