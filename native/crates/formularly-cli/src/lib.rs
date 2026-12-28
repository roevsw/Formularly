//! Formularly native command line application.

pub mod args;
pub mod clipboard_macos;
pub mod owndocs;
pub mod convert;
pub mod convert_pptx;
pub mod documents;
pub mod doctor;
pub mod engine;
pub mod examples;
pub mod export;
pub mod renumber;
pub mod format;
pub mod handoff;
pub mod http;
pub mod install;
pub mod mcp;
pub mod office;
pub mod office_automation;
pub mod ole_session;
pub mod open;
pub mod packages;
pub mod paths;
pub mod reconcile;
pub mod payload;
pub mod selftest;
pub mod serve;
pub mod tls;
pub mod update;

use args::CliError;
use formularly_core::PRODUCT_VERSION;

pub const HELP: &str = "\
Formularly — mathematical and chemical equation editor

Usage:
  formularly [options] [file|formularly://address]   start the app and open a target
  formularly --open-object <session>/equation.eqe --ole-session <session> [--window]
  formularly <command> [options]

Commands:
  serve       Run the local web app and API server
  export      Export an equation to docx, pptx, odt, svg, png or latex
  convert     Convert equations between Formularly objects and Word equations
  format      Apply a font size and colour to every equation in a document
  renumber    Renumber display equations in a document
  reconcile   Sync the equation store with the equations in a document
  to-word-equations  Convert one Formularly equation back to a Word equation
  update      Edit an equation in a document and redraw its picture
  inspect     Inspect a document and list its equations
  validate    Validate a document package
  selftest    Run the built-in self-tests
  mcp         Run the MCP server on standard input/output or HTTP
  open        Open an equation or formularly:// address in a running window
  office      Office add-in tools: doctor, cert, sideload
  doctor      Check a Windows installation, class registration, shortcuts and data folders
  examples    Write the bundled example documents
  install     Install desktop integration files
  uninstall   Remove installed desktop integration files
  version     Print the version

Options:
  -V, --version     Print the version and exit
  -h, --help        Print this help and exit
  --app-dir DIR     Directory holding the application files (app/, office/, data/)
  --repo DIR        Project directory holding manifests and assets
";

pub fn version_line() -> String {
    format!("Formularly {PRODUCT_VERSION}")
}

pub fn run(args: &[String]) -> i32 {
    match dispatch(args) {
        Ok(code) => code,
        Err(error) => {
            eprintln!("formularly: {}", error.message);
            error.code
        }
    }
}

/// Seconds the application keeps running after its last window went quiet.
/// Open editor pages ask every two seconds (background tabs at least once a
/// minute).
const APP_IDLE_EXIT_SECS: u64 = 150;

fn dispatch(args: &[String]) -> Result<i32, CliError> {
    if args.is_empty() {
        // Started as the application (Start menu, desktop shortcut): open the
        // editor and end once no window has asked anything for a while, so
        // closing the last Formularly window also ends the program.
        let serve_args = vec![
            "--open".to_string(),
            "--app-window".to_string(),
            "--exit-when-idle".to_string(),
            APP_IDLE_EXIT_SECS.to_string(),
        ];
        return crate::serve::run(&serve_args);
    }
    let first = args[0].as_str();
    let rest = &args[1..];
    match first {
        "--version" | "-V" | "version" => {
            println!("{}", version_line());
            Ok(0)
        }
        "--help" | "-h" | "help" => {
            print!("{HELP}");
            Ok(0)
        }
        "serve" => crate::serve::run(rest),
        "export" => crate::export::run(rest),
        "convert" => crate::convert::run(rest),
        "format" => crate::format::run(rest),
        "renumber" => crate::renumber::run(rest),
        "reconcile" => crate::reconcile::run_reconcile(rest),
        "to-word-equations" => crate::reconcile::run_to_word_equations(rest),
        "update" => crate::update::run(rest),
        "inspect" => crate::documents::run_inspect(rest),
        "validate" => crate::documents::run_validate(rest),
        "selftest" => crate::selftest::run(rest),
        "mcp" => crate::mcp::run(rest),
        // The macOS launcher and its helper open documents with `open-file`.
        "open" | "open-file" => crate::open::run(rest),
        "office" => crate::office::run(rest),
        "doctor" => crate::doctor::run(rest),
        "examples" => crate::examples::run(rest),
        "install" => crate::install::run(rest, false),
        "uninstall" => crate::install::run(rest, true),
        "--open-object" | "--open-file" | "--open-url" => {
            let mut open_args = rest.to_vec();
            if open_args.is_empty() {
                eprintln!("formularly: {first} needs a file or formularly:// address");
                return Ok(2);
            }
            crate::open::run(&open_args)
        }
        "--ole-session" => crate::ole_session::run(args),
        _ if first.starts_with("--ole-session=") => crate::ole_session::run(args),
        _ if first.starts_with('-') => crate::serve::run(args),
        _ if first.contains("://") || std::path::Path::new(first).exists() => {
            let mut open_args = vec![first.to_string()];
            open_args.extend_from_slice(rest);
            crate::open::run(&open_args)
        }
        other => {
            eprintln!("formularly: unknown command: {other}");
            eprint!("{HELP}");
            Ok(2)
        }
    }
}