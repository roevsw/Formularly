//! Command line of the desktop shell.

use crate::links;
use formularly_core::focus;
use std::fmt;
use std::path::PathBuf;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ArgError {
    pub message: String,
}

impl ArgError {
    fn new(message: impl Into<String>) -> Self {
        ArgError { message: message.into() }
    }
}

impl fmt::Display for ArgError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for ArgError {}

/// Parsed command line of `formularly-desktop`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DesktopArgs {
    pub version: bool,
    pub help: bool,
    pub port: Option<u16>,
    pub host: Option<String>,
    pub https: bool,
    pub mcp_port: Option<u16>,
    pub no_browser: bool,
    pub browser: bool,
    pub new_instance: bool,
    pub check: bool,
    pub dry_run: bool,
    pub verbose: bool,
    pub mode: Option<String>,
    pub server_bin: Option<PathBuf>,
    /// Tool whose focus window should open in its own window (`--focus`).
    pub focus: Option<String>,
    /// Optional identifier added to the focus address (`--focus-window`).
    pub focus_window: Option<String>,
    pub open_args: Vec<String>,
}

impl Default for DesktopArgs {
    fn default() -> Self {
        DesktopArgs {
            version: false,
            help: false,
            port: None,
            host: None,
            https: false,
            mcp_port: None,
            no_browser: false,
            browser: false,
            new_instance: false,
            check: false,
            dry_run: false,
            verbose: false,
            mode: None,
            server_bin: None,
            focus: None,
            focus_window: None,
            open_args: Vec::new(),
        }
    }
}

fn parse_port(value: &str) -> Result<u16, ArgError> {
    if value.is_empty() || !value.bytes().all(|b| b.is_ascii_digit()) {
        return Err(ArgError::new(format!("invalid port: '{value}'")));
    }
    match value.parse::<u32>() {
        Ok(port) if port <= 65535 => Ok(port as u16),
        _ => Err(ArgError::new("port must be between 0 and 65535")),
    }
}

fn take_value(args: &[String], index: &mut usize, option: &str, inline: Option<&str>) -> Result<String, ArgError> {
    if let Some(value) = inline {
        return Ok(value.to_string());
    }
    if *index + 1 < args.len() {
        *index += 1;
        Ok(args[*index].clone())
    } else {
        Err(ArgError::new(format!("option '{option}' needs a value")))
    }
}

/// Parse arguments (without the program name).
pub fn parse(argv: &[String]) -> Result<DesktopArgs, ArgError> {
    let mut parsed = DesktopArgs::default();
    let mut index = 0;
    let mut positional_only = false;
    while index < argv.len() {
        let arg = argv[index].clone();
        if positional_only {
            parsed.open_args.push(arg);
            index += 1;
            continue;
        }
        if arg == "--" {
            positional_only = true;
            index += 1;
            continue;
        }
        if !arg.starts_with('-') || arg == "-" {
            if links::looks_like_open_argument(&arg) {
                parsed.open_args.push(arg);
            } else {
                return Err(ArgError::new(format!("unexpected argument '{arg}'")));
            }
            index += 1;
            continue;
        }
        let (name, inline) = match arg.split_once('=') {
            Some((name, value)) if name.starts_with("--") => (name.to_string(), Some(value.to_string())),
            _ => (arg.clone(), None),
        };
        match name.as_str() {
            "--version" | "-V" => parsed.version = true,
            "--help" | "-h" => parsed.help = true,
            "--https" => parsed.https = true,
            "--no-browser" | "--no-window" => parsed.no_browser = true,
            "--browser" => parsed.browser = true,
            "--new-instance" => parsed.new_instance = true,
            "--check" => parsed.check = true,
            "--dry-run" => parsed.dry_run = true,
            "-v" | "--verbose" => parsed.verbose = true,
            "--port" => {
                let value = take_value(argv, &mut index, "--port", inline.as_deref())?;
                parsed.port = Some(parse_port(&value)?);
            }
            "--host" => {
                let value = take_value(argv, &mut index, "--host", inline.as_deref())?;
                if value.trim().is_empty() || value.chars().any(|c| c.is_whitespace()) {
                    return Err(ArgError::new("--host needs a host name or address"));
                }
                parsed.host = Some(value.trim().to_string());
            }
            "--mcp-port" => {
                let value = take_value(argv, &mut index, "--mcp-port", inline.as_deref())?;
                parsed.mcp_port = Some(parse_port(&value)?);
            }
            "--mode" => {
                let value = take_value(argv, &mut index, "--mode", inline.as_deref())?;
                if !links::MODES.contains(&value.as_str()) {
                    return Err(ArgError::new("--mode must be 'panel', 'window' or 'auto'"));
                }
                parsed.mode = Some(value);
            }
            "--server-bin" => {
                let value = take_value(argv, &mut index, "--server-bin", inline.as_deref())?;
                if value.trim().is_empty() {
                    return Err(ArgError::new("--server-bin needs a path"));
                }
                parsed.server_bin = Some(PathBuf::from(value));
            }
            "--open-url" | "--open-object" | "--open-file" => {
                let value = take_value(argv, &mut index, &name, inline.as_deref())?;
                if value.trim().is_empty() {
                    return Err(ArgError::new(format!("option '{name}' needs a value")));
                }
                parsed.open_args.push(value);
            }
            "--focus" => {
                let value = take_value(argv, &mut index, "--focus", inline.as_deref())?;
                if !focus::is_focus_tool(&value) {
                    return Err(ArgError::new(format!(
                        "--focus must be one of: {}",
                        focus::FOCUS_TOOLS.join(", ")
                    )));
                }
                parsed.focus = Some(value);
            }
            "--focus-window" => {
                let value = take_value(argv, &mut index, "--focus-window", inline.as_deref())?;
                focus::validate_focus_window_id(&value).map_err(ArgError::new)?;
                parsed.focus_window = Some(value);
            }
            other => return Err(ArgError::new(format!("unrecognized option '{other}'"))),
        }
        index += 1;
    }
    if parsed.focus_window.is_some() && parsed.focus.is_none() {
        return Err(ArgError::new("--focus-window needs --focus TOOL"));
    }
    Ok(parsed)
}

pub fn usage() -> String {
    format!(
        "Usage: formularly-desktop [options] [file.eqe | formularly://... | https://...#open=...]\n"
    )
}

pub fn help_text() -> String {
    format!(
        "Formularly {} - desktop application\n\
\n\
Starts the local Formularly service, reuses a running instance and opens the\n\
editor in Formularly's own native window. Links and .eqe equation files are\n\
handed to the already running window.\n\
\n\
{}\
\n\
Options:\n\
  --version            print the Formularly version and exit\n\
  -h, --help           show this help and exit\n\
  --port PORT          preferred server port (default: 8000, 8443 with --https; 0 picks any free port)\n\
  --host HOST          address to listen on (default: 127.0.0.1)\n\
  --https              serve HTTPS using the local development certificate\n\
  --mcp-port PORT      also expose the MCP HTTP endpoint on this port\n\
  --no-browser, --no-window\n\
                       do not open a window or browser\n\
  --browser            open the web app in the default browser instead of the native window\n\
  --new-instance       start a new server even if Formularly is already running\n\
  --mode MODE          opening mode stored with the request: panel, window or auto\n\
  --check              show folders, port and instance state without starting the server\n\
  --dry-run            print what would be started and opened, then exit\n\
  --server-bin PATH    use this formularly executable for the local service\n\
  -v, --verbose        forward request logging to the service\n\
  --open-url URL       open a formularly:// or web deep link\n\
  --open-object VALUE  open an equation object marker or file\n\
  --open-file PATH     open a .eqe equation file\n\
  --focus TOOL         open a tool in a native focus window of its own:\n\
                       equation, calculator, chemistry, solve, graph,\n\
                       handwriting, library, periodic or history\n\
  --focus-window ID    name the focus window in its address (&win=ID)\n",
        formularly_core::PRODUCT_VERSION,
        usage()
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    fn args(values: &[&str]) -> Result<DesktopArgs, ArgError> {
        parse(&values.iter().map(|s| s.to_string()).collect::<Vec<_>>())
    }

    #[test]
    fn defaults_and_flags() {
        let parsed = args(&[]).unwrap();
        assert_eq!(parsed, DesktopArgs::default());
        let parsed = args(&["--https", "--no-window", "--browser", "--new-instance", "--check", "--dry-run", "-v"]).unwrap();
        assert!(parsed.https);
        assert!(parsed.no_browser);
        assert!(parsed.browser);
        assert!(parsed.new_instance);
        assert!(parsed.check);
        assert!(parsed.dry_run);
        assert!(parsed.verbose);
        assert!(args(&["--version"]).unwrap().version);
        assert!(args(&["-h"]).unwrap().help);
        assert!(args(&["--help"]).unwrap().help);
    }

    #[test]
    fn parses_values_in_both_forms() {
        let parsed = args(&["--port", "8123", "--host=localhost", "--mcp-port", "8765", "--mode", "window"]).unwrap();
        assert_eq!(parsed.port, Some(8123));
        assert_eq!(parsed.host.as_deref(), Some("localhost"));
        assert_eq!(parsed.mcp_port, Some(8765));
        assert_eq!(parsed.mode.as_deref(), Some("window"));
        let inline = args(&["--port=0", "--server-bin=/opt/formularly"]).unwrap();
        assert_eq!(inline.port, Some(0));
        assert_eq!(inline.server_bin, Some(PathBuf::from("/opt/formularly")));
    }

    #[test]
    fn validates_ports_and_modes() {
        assert_eq!(args(&["--port", "abc"]).unwrap_err().message, "invalid port: 'abc'");
        assert_eq!(args(&["--port", "70000"]).unwrap_err().message, "port must be between 0 and 65535");
        assert_eq!(args(&["--port", "-1"]).unwrap_err().message, "invalid port: '-1'");
        assert_eq!(args(&["--mcp-port", "70000"]).unwrap_err().message, "port must be between 0 and 65535");
        assert_eq!(args(&["--mode", "fullscreen"]).unwrap_err().message, "--mode must be 'panel', 'window' or 'auto'");
        assert_eq!(args(&["--host", "a b"]).unwrap_err().message, "--host needs a host name or address");
        assert_eq!(args(&["--port"]).unwrap_err().message, "option '--port' needs a value");
    }

    #[test]
    fn collects_open_arguments() {
        let parsed = args(&[
            "--open-url",
            "formularly://open?token=fq1.a.b",
            "--open-file",
            "/tmp/eq.eqe",
            "--open-object=/tmp/other.eqe",
            "C:\\docs\\third.eqe",
        ])
        .unwrap();
        assert_eq!(
            parsed.open_args,
            vec![
                "formularly://open?token=fq1.a.b",
                "/tmp/eq.eqe",
                "/tmp/other.eqe",
                "C:\\docs\\third.eqe"
            ]
        );
        let after_marker = args(&["--", "--weird-name.eqe"]).unwrap();
        assert_eq!(after_marker.open_args, vec!["--weird-name.eqe"]);
    }

    #[test]
    fn parses_focus_requests() {
        let parsed = args(&["--focus", "calculator"]).unwrap();
        assert_eq!(parsed.focus.as_deref(), Some("calculator"));
        assert_eq!(parsed.focus_window, None);
        let named = args(&["--focus=periodic", "--focus-window", "w-1"]).unwrap();
        assert_eq!(named.focus.as_deref(), Some("periodic"));
        assert_eq!(named.focus_window.as_deref(), Some("w-1"));
        for tool in focus::FOCUS_TOOLS {
            assert_eq!(args(&["--focus", tool]).unwrap().focus.as_deref(), Some(tool));
        }
        assert_eq!(
            args(&["--focus", "catalog"]).unwrap_err().message,
            format!("--focus must be one of: {}", focus::FOCUS_TOOLS.join(", "))
        );
        assert_eq!(
            args(&["--focus", "solve", "--focus-window", "bad id"]).unwrap_err().message,
            "A focus window id may contain letters, digits, '_' and '-'"
        );
        assert_eq!(
            args(&["--focus-window", "w1"]).unwrap_err().message,
            "--focus-window needs --focus TOOL"
        );
        assert_eq!(args(&["--focus"]).unwrap_err().message, "option '--focus' needs a value");
    }

    #[test]
    fn rejects_unknown_options_and_stray_words() {
        assert_eq!(args(&["--colour", "red"]).unwrap_err().message, "unrecognized option '--colour'");
        assert_eq!(args(&["hello"]).unwrap_err().message, "unexpected argument 'hello'");
    }

    #[test]
    fn help_mentions_options_and_version() {
        let text = help_text();
        assert!(text.contains("Formularly "));
        assert!(text.contains("--open-file"));
        assert!(text.contains("--dry-run"));
        assert!(text.contains("--focus TOOL"));
        assert!(text.contains("calculator"));
        assert!(text.contains("formularly://"));
        assert!(usage().starts_with("Usage: formularly-desktop"));
    }
}
