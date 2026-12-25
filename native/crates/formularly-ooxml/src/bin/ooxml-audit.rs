//! Command line front end for the OOXML equation audit.
//!
//! Usage:
//!     ooxml-audit FILE.docx [FILE.pptx ...] [--profile auto|own|legacy]
//!     ooxml-audit --profile own --require-store report.docx
//!     ooxml-audit --scan-tree DIR_OR_FILE [--delivery] [--exclude-dir NAME]
//!     ooxml-audit --write-fixtures DIR [--exclude-dir NAME]
//!     ooxml-audit --write-fixtures DIR
//!     ooxml-audit --selftest

use formularly_ooxml::audit::{audit_path, audit_tree, fixtures, AuditOptions, Profile};
use std::path::PathBuf;

fn print_help() {
    println!(
        "ooxml-audit - structural audit of equation-bearing .docx/.pptx packages\n\
         \n\
         Usage:\n\
         \x20 ooxml-audit FILE.docx [FILE.pptx ...] [options]\n\
         \x20 ooxml-audit --scan-tree PATH [--delivery] [options]\n\
         \x20 ooxml-audit --selftest\n\
         \n\
         Options:\n\
         \x20 --profile auto|own|legacy  audit profile (default auto)\n\
         \x20 --allow-omml              permit OMML in an own-equation package\n\
         \x20 --allow-mtef          report DSMT artefacts as information\n\
         \x20 --require-store           require a custom XML record for every anchor\n\
         \x20 --no-require-vector       do not require EMF/WMF media for own equations\n\
         \x20 --allow-empty             own profile may contain no equation\n\
         \x20 --strict                  treat warnings as failure\n\
         \x20 --json                    print JSON reports\n\
         \x20 --delivery                apply delivery layout rules with --scan-tree\n\
         \x20 --exclude-dir NAME        extra directory name rejected by --delivery\n\
         \x20 --write-fixtures DIR      write synthetic audit fixtures into DIR\n\
         \x20 --selftest                run built-in synthetic checks\n\
         \n\
         Exit status: 0 clean, 1 findings, 2 usage error."
    );
}

fn run() -> i32 {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mut options = AuditOptions::default();
    let mut json = false;
    let mut strict = false;
    let mut selftest = false;
    let mut delivery = false;
    let mut scan_tree: Option<PathBuf> = None;
    let mut write_fixtures: Option<PathBuf> = None;
    let mut paths: Vec<PathBuf> = Vec::new();
    let mut i = 0usize;
    while i < args.len() {
        match args[i].as_str() {
            "--profile" => {
                i += 1;
                let Some(value) = args.get(i) else {
                    eprintln!("--profile needs a value (auto, own or legacy)");
                    return 2;
                };
                match Profile::parse(value) {
                    Some(profile) => options.profile = profile,
                    None => {
                        eprintln!("unknown profile {value:?}; expected auto, own or legacy");
                        return 2;
                    }
                }
            }
            "--allow-omml" => options.allow_omml = true,
            "--allow-mtef" => options.allow_mtef = true,
            "--require-store" => options.require_store = true,
            "--no-require-vector" => options.require_vector = false,
            "--allow-empty" => options.allow_empty = true,
            "--strict" => strict = true,
            "--json" => json = true,
            "--selftest" => selftest = true,
            "--delivery" => delivery = true,
            "--scan-tree" => {
                i += 1;
                let Some(value) = args.get(i) else {
                    eprintln!("--scan-tree needs a path");
                    return 2;
                };
                scan_tree = Some(PathBuf::from(value));
            }
            "--exclude-dir" => {
                i += 1;
                let Some(value) = args.get(i) else {
                    eprintln!("--exclude-dir needs a directory name");
                    return 2;
                };
                options.excluded_dirs.push(value.clone());
            }
            "--write-fixtures" => {
                i += 1;
                let Some(value) = args.get(i) else {
                    eprintln!("--write-fixtures needs a directory");
                    return 2;
                };
                write_fixtures = Some(PathBuf::from(value));
            }
            "--help" | "-h" => {
                print_help();
                return 0;
            }
            other if other.starts_with('-') => {
                eprintln!("unknown option {other}");
                return 2;
            }
            other => paths.push(PathBuf::from(other)),
        }
        i += 1;
    }
    if let Some(dir) = write_fixtures {
        match fixtures::write_all(&dir) {
            Ok(names) => {
                for name in names {
                    println!("{}", dir.join(name).display());
                }
                return 0;
            }
            Err(err) => {
                eprintln!("cannot write fixtures: {err}");
                return 2;
            }
        }
    }
    if selftest {
        let failures = fixtures::selftest();
        if failures.is_empty() {
            println!("ok");
            return 0;
        }
        for failure in failures {
            println!("FAIL {failure}");
        }
        return 1;
    }
    let mut reports = Vec::new();
    if let Some(target) = scan_tree {
        reports.extend(audit_tree(&target, &options, delivery));
    }
    for path in paths {
        reports.push(audit_path(&path, &options));
    }
    if reports.is_empty() {
        print_help();
        return 2;
    }
    if json {
        let array: Vec<_> = reports.iter().map(|r| r.to_json()).collect();
        match serde_json::to_string_pretty(&array) {
            Ok(text) => println!("{text}"),
            Err(err) => {
                eprintln!("cannot serialise report: {err}");
                return 2;
            }
        }
    } else {
        for report in &reports {
            print!("{}", report.render_text(strict));
        }
    }
    let failed = reports
        .iter()
        .any(|r| !r.ok() || (strict && !r.warnings().is_empty()));
    if failed {
        1
    } else {
        0
    }
}

fn main() {
    std::process::exit(run());
}
