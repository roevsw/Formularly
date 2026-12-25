//! Focus windows: the tools that can be detached into a window of their own.
//!
//! Every tool has a short name used in the editor address: `?focus=<tool>`.
//! Formularly's native window host opens that address in another native
//! window and the web app opens it in a pop-up window when it runs in a
//! browser. An optional `win` parameter names the detached window so the
//! editor can keep per-window state; the theme and high-contrast controls of
//! a focus window apply to that window only.
//!
//! The tool names, labels, default window sizes and the address shape live
//! here so the desktop shell, the local service and the tests agree on one
//! list.

/// Tools that can be opened in a focus window.
pub const FOCUS_TOOLS: [&str; 9] = [
    "equation",
    "calculator",
    "chemistry",
    "solve",
    "graph",
    "handwriting",
    "library",
    "periodic",
    "history",
];

/// Display label of each tool, used for the native window title and menus.
pub const FOCUS_TOOL_LABELS: [(&str, &str); 9] = [
    ("equation", "Equation editor"),
    ("calculator", "Calculator"),
    ("chemistry", "Chemistry"),
    ("solve", "Solve & Steps"),
    ("graph", "Graph"),
    ("handwriting", "Handwriting"),
    ("library", "Library"),
    ("periodic", "Periodic table"),
    ("history", "History"),
];

/// Default initial window size (width, height, in logical pixels) for each
/// tool's focus window. Focus windows stay freely resizable after they open.
pub const FOCUS_WINDOW_SIZES: [(&str, u32, u32); 9] = [
    ("equation", 980, 760),
    ("calculator", 620, 820),
    ("chemistry", 920, 760),
    ("solve", 960, 760),
    ("graph", 960, 760),
    ("handwriting", 960, 760),
    ("library", 960, 760),
    ("periodic", 1240, 840),
    ("history", 760, 760),
];

/// Smallest size a focus window can be shrunk to; the contents fit any larger
/// size.
pub const FOCUS_MIN_WIDTH: u32 = 320;
pub const FOCUS_MIN_HEIGHT: u32 = 320;

/// Longest accepted focus window identifier.
pub const MAX_WINDOW_ID_LEN: usize = 48;

/// True when `name` is one of [`FOCUS_TOOLS`].
pub fn is_focus_tool(name: &str) -> bool {
    FOCUS_TOOLS.contains(&name)
}

/// Display label of `tool`, or `None` for an unknown tool.
pub fn focus_tool_label(tool: &str) -> Option<&'static str> {
    FOCUS_TOOL_LABELS
        .iter()
        .find(|(name, _)| *name == tool)
        .map(|(_, label)| *label)
}

/// Initial size of the focus window for `tool`, or `None` for an unknown tool.
pub fn focus_window_size(tool: &str) -> Option<(u32, u32)> {
    FOCUS_WINDOW_SIZES
        .iter()
        .find(|(name, _, _)| *name == tool)
        .map(|(_, width, height)| (*width, *height))
}

/// Window title of a focus window, for example `Calculator — Formularly`.
pub fn focus_window_title(tool: &str) -> String {
    match focus_tool_label(tool) {
        Some(label) => format!("{label} — Formularly"),
        None => "Formularly".to_string(),
    }
}

/// Check a focus window identifier. Identifiers are limited to letters,
/// digits, `_` and `-` so they can travel in an address without escaping.
pub fn validate_focus_window_id(id: &str) -> Result<(), String> {
    if id.is_empty() || id.len() > MAX_WINDOW_ID_LEN {
        return Err(format!(
            "A focus window id must be 1 to {MAX_WINDOW_ID_LEN} characters"
        ));
    }
    if !id
        .chars()
        .all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
    {
        return Err("A focus window id may contain letters, digits, '_' and '-'".to_string());
    }
    Ok(())
}

/// Address of the focus window for `tool` below `base_url`, for example
/// `http://127.0.0.1:8000/?focus=calculator`. `window_id` adds `&win=<id>`.
pub fn focus_url(base_url: &str, tool: &str, window_id: Option<&str>) -> Result<String, String> {
    if !is_focus_tool(tool) {
        return Err(format!(
            "Unknown tool '{tool}'; expected one of: {}",
            FOCUS_TOOLS.join(", ")
        ));
    }
    let base = base_url.trim_end_matches('/');
    let mut url = format!("{base}/?focus={tool}");
    if let Some(id) = window_id {
        validate_focus_window_id(id)?;
        url.push_str("&win=");
        url.push_str(id);
    }
    Ok(url)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn lists_every_tool_with_a_size_and_label() {
        assert_eq!(FOCUS_TOOLS.len(), 9);
        for tool in FOCUS_TOOLS {
            let (width, height) = focus_window_size(tool).expect("size for every tool");
            assert!(width >= 400 && height >= 400, "{tool}: {width}x{height}");
            assert!(width >= FOCUS_MIN_WIDTH && height >= FOCUS_MIN_HEIGHT);
            assert!(focus_tool_label(tool).is_some(), "label for {tool}");
            assert!(focus_window_title(tool).contains("Formularly"));
            assert!(is_focus_tool(tool));
        }
        assert!(!is_focus_tool("Catalog"));
        assert!(focus_window_size("Catalog").is_none());
        assert!(focus_tool_label("Catalog").is_none());
        assert_eq!(focus_window_title("Catalog"), "Formularly");
    }

    #[test]
    fn builds_focus_addresses() {
        assert_eq!(
            focus_url("http://127.0.0.1:8000/", "calculator", None).unwrap(),
            "http://127.0.0.1:8000/?focus=calculator"
        );
        assert_eq!(
            focus_url("http://127.0.0.1:8000", "equation", Some("w-1_2")).unwrap(),
            "http://127.0.0.1:8000/?focus=equation&win=w-1_2"
        );
        assert_eq!(
            focus_url("https://localhost:8443/", "history", None).unwrap(),
            "https://localhost:8443/?focus=history"
        );
        let error = focus_url("http://127.0.0.1:8000/", "Catalog", None).unwrap_err();
        assert!(error.contains("Unknown tool 'Catalog'"), "{error}");
        assert!(error.contains("calculator"), "{error}");
    }

    #[test]
    fn validates_window_ids() {
        assert!(validate_focus_window_id("calc-1").is_ok());
        assert!(validate_focus_window_id("").is_err());
        assert!(validate_focus_window_id(&"a".repeat(MAX_WINDOW_ID_LEN + 1)).is_err());
        assert!(validate_focus_window_id("bad id").is_err());
        assert!(validate_focus_window_id("bad&id=1").is_err());
        assert!(validate_focus_window_id("bad.id").is_err());
        let error = focus_url("http://127.0.0.1:8000/", "graph", Some("bad id")).unwrap_err();
        assert!(error.contains("focus window id"), "{error}");
    }
}
