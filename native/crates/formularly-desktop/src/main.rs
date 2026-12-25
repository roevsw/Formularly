//! Formularly desktop application entry point.
#![cfg_attr(windows, windows_subsystem = "windows")]

use formularly_desktop::{signals, Context};
use std::io::Write;

fn main() {
    #[cfg(windows)]
    formularly_core::windows_console::attach_parent_console();
    signals::install();
    let argv: Vec<String> = std::env::args().skip(1).collect();
    let context = Context::system();
    let stdout = std::io::stdout();
    let stderr = std::io::stderr();
    let mut out = std::io::BufWriter::new(stdout.lock());
    let mut err = std::io::BufWriter::new(stderr.lock());
    let code = formularly_desktop::run(&argv, &context, &mut out, &mut err);
    let _ = out.flush();
    let _ = err.flush();
    std::process::exit(code);
}
