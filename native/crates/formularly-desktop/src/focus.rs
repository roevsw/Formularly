//! Focus-window helpers of the desktop shell.
//!
//! Tool names, labels, default sizes and the `?focus=<tool>&win=<id>` address
//! shape live in [`formularly_core::focus`]. This module re-exports them and
//! builds the native-window request the shell sends to the window host.

pub use formularly_core::focus::{
    focus_tool_label, focus_url, focus_window_size, focus_window_title, is_focus_tool,
    validate_focus_window_id, FOCUS_MIN_HEIGHT, FOCUS_MIN_WIDTH, FOCUS_TOOLS, FOCUS_TOOL_LABELS,
    FOCUS_WINDOW_SIZES, MAX_WINDOW_ID_LEN,
};

use formularly_window_ipc::ControlRequest;

/// Control request that opens a new native window for `url`, sized and titled
/// for `tool`. The window host always creates a new window (`OpenNew`), keeps
/// the window resizable, and uses the tool's small minimum size so the window
/// can be shrunk freely.
pub fn focus_window_request(url: &str, tool: &str) -> ControlRequest {
    let (width, height) = focus_window_size(tool).unwrap_or((900, 700));
    ControlRequest::open(url, false)
        .with_size(width, height)
        .with_min_size(FOCUS_MIN_WIDTH, FOCUS_MIN_HEIGHT)
        .with_title(focus_window_title(tool))
}

#[cfg(test)]
mod tests {
    use super::*;
    use formularly_window_ipc::WindowAction;

    #[test]
    fn focus_request_opens_a_new_sized_window() {
        let request = focus_window_request("http://127.0.0.1:8000/?focus=calculator&win=w1", "calculator");
        assert_eq!(request.action, WindowAction::OpenNew);
        assert_eq!(request.url.as_deref(), Some("http://127.0.0.1:8000/?focus=calculator&win=w1"));
        assert_eq!(request.width, Some(620));
        assert_eq!(request.height, Some(820));
        assert_eq!(request.min_width, Some(FOCUS_MIN_WIDTH));
        assert_eq!(request.min_height, Some(FOCUS_MIN_HEIGHT));
        assert_eq!(request.title.as_deref(), Some("Calculator — Formularly"));
        for tool in FOCUS_TOOLS {
            let request = focus_window_request("http://127.0.0.1:8000/?focus=x", tool);
            let (width, height) = focus_window_size(tool).unwrap();
            assert_eq!(request.action, WindowAction::OpenNew);
            assert_eq!((request.width, request.height), (Some(width), Some(height)));
            assert!(request.title.as_deref().unwrap().contains("Formularly"));
        }
    }
}
