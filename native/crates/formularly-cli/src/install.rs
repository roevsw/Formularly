//! `formularly install` and `formularly uninstall` — desktop integration helpers.

use crate::args::{wants_help, ArgReader, CliError, CliResult};
use crate::paths;
use formularly_core::PRODUCT_VERSION;
use serde_json::{json, Value};
use std::path::{Path, PathBuf};

pub const INSTALL_HELP: &str = "\
Install Formularly desktop integration files.

Usage:
  formularly install [--prefix DIR] [--user] [--bin FILE] [--dry-run]
  formularly uninstall [--prefix DIR] [--user]

Options:
  --prefix DIR   install under DIR (default: the per-user prefix ~/.local)
  --user         install under ~/.local
  --system       install under /usr/local
  --bin FILE     binary to install (default: the running formularly executable)
  --no-desktop   skip the desktop entry, MIME file and icons
  --no-examples  skip regenerating the example documents
  --dry-run      list the files that would be written without writing them
  --json         print the result as JSON
";

fn default_prefix(user: bool, system: bool) -> PathBuf {
    if system {
        PathBuf::from("/usr/local")
    } else if user {
        paths::home_dir().join(".local")
    } else {
        let home = paths::home_dir();
        if home.join(".local").exists() || cfg!(not(target_os = "linux")) {
            home.join(".local")
        } else {
            PathBuf::from("/usr/local")
        }
    }
}

fn copy_dir(source: &Path, target: &Path, files: &mut Vec<PathBuf>) -> CliResult<()> {
    if !source.is_dir() {
        return Ok(());
    }
    std::fs::create_dir_all(target)
        .map_err(|error| CliError::failure(format!("cannot create {}: {error}", target.display())))?;
    for entry in std::fs::read_dir(source)
        .map_err(|error| CliError::failure(format!("cannot read {}: {error}", source.display())))?
    {
        let entry = entry.map_err(|error| CliError::failure(format!("cannot read directory entry: {error}")))?;
        let path = entry.path();
        let name = entry.file_name();
        let dest = target.join(&name);
        if path.is_dir() {
            copy_dir(&path, &dest, files)?;
        } else if path.is_file() {
            std::fs::copy(&path, &dest)
                .map_err(|error| CliError::failure(format!("cannot copy {}: {error}", path.display())))?;
            files.push(dest);
        }
    }
    Ok(())
}

fn write_file(path: &Path, data: &[u8], files: &mut Vec<PathBuf>) -> CliResult<()> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)
            .map_err(|error| CliError::failure(format!("cannot create {}: {error}", parent.display())))?;
    }
    std::fs::write(path, data)
        .map_err(|error| CliError::failure(format!("cannot write {}: {error}", path.display())))?;
    files.push(path.to_path_buf());
    Ok(())
}

fn repo_file(repo: &Path, relative: &str) -> Option<PathBuf> {
    let path = repo.join(relative);
    if path.is_file() {
        Some(path)
    } else {
        None
    }
}

fn man_page() -> String {
    format!(
        ".TH FORMURLY 1 \"\" \"Formularly {version}\" \"User Commands\"\n.SH NAME\nformularly \\- mathematical and chemical equation editor\n.SH SYNOPSIS\n.B formularly\n[\\fIoptions\\fR] [\\fIfile\\fR]\n.br\n.B formularly\n\\fIcommand\\fR [\\fIoptions\\fR]\n.SH DESCRIPTION\nFormularly is a native equation editor with a local web application, Office add-ins and a command line interface.\n.SH COMMANDS\n.TP\n.B serve\nRun the local web app and API server.\n.TP\n.B export\nExport an equation to docx, pptx, odt, svg, png or latex.\n.TP\n.B convert\nConvert equations between Formularly objects and Word equations.\n.TP\n.B inspect\nInspect a document and list its equations.\n.TP\n.B validate\nValidate a document package.\n.TP\n.B selftest\nRun the built-in self-tests.\n.TP\n.B mcp\nRun the MCP server on standard input/output or HTTP.\n.TP\n.B open\nOpen an equation file or formularly:// address in a running window.\n.TP\n.B office\nOffice add-in tools: doctor, cert, sideload.\n.TP\n.B examples\nWrite the bundled example documents.\n.TP\n.B install\nInstall desktop integration files.\n.SH OPTIONS\n.TP\n.BR \\-V , \\-\\-version\nPrint the version and exit.\n.TP\n.BR \\-h , \\-\\-help\nPrint help and exit.\n.SH FILES\n.TP\n.I ~/.local/share/formularly\nApplication files and examples.\n.TP\n.I ~/.local/share/applications/formularly.desktop\nDesktop entry.\n",
        version = PRODUCT_VERSION
    )
}

fn desktop_entry(exec: &str) -> String {
    format!(
        "[Desktop Entry]\nType=Application\nVersion=1.0\nName=Formularly\nGenericName=Equation Editor\nComment=Create and edit mathematical and chemical equations\nExec={exec} open %u\nIcon=formularly\nTerminal=false\nCategories=Education;Science;Math;\nKeywords=equation;formula;mathematics;chemistry;latex;editor;\nStartupNotify=true\nStartupWMClass=Formularly\nMimeType=application/x-formularly-eqe;x-scheme-handler/formularly;\n"
    )
}

const MIME_XML: &str = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<mime-info xmlns=\"http://www.freedesktop.org/standards/shared-mime-info\">\n  <mime-type type=\"application/x-formularly-eqe\">\n    <comment>Formularly equation</comment>\n    <sub-class-of type=\"application/json\"/>\n    <glob pattern=\"*.eqe\"/>\n    <magic priority=\"50\">\n      <match type=\"string\" offset=\"0\" value=\"{\"/>\n    </magic>\n  </mime-type>\n</mime-info>\n";

fn install(args: &[String]) -> CliResult<i32> {
    let mut reader = ArgReader::new("install", args);
    let prefix_arg = reader.value(&["--prefix"])?;
    let user = reader.flag(&["--user"])?;
    let system = reader.flag(&["--system"])?;
    let bin_arg = reader.value(&["--bin"])?;
    let no_desktop = reader.flag(&["--no-desktop"])?;
    let no_examples = reader.flag(&["--no-examples"])?;
    let dry_run = reader.flag(&["--dry-run"])?;
    let as_json = reader.flag(&["--json"])?;
    let positionals = reader.positionals()?;
    if !positionals.is_empty() {
        return Err(CliError::usage(format!("install: unexpected argument: {}", positionals[0])));
    }
    reader.finish()?;
    let prefix = prefix_arg.map(PathBuf::from).unwrap_or_else(|| default_prefix(user, system));
    let repo = paths::repo_dir(None)
        .ok_or_else(|| CliError::failure("application files not found; run from the project directory or install a packaged build"))?;
    let source_bin = match bin_arg {
        Some(path) => PathBuf::from(path),
        None => std::env::current_exe()
            .map_err(|error| CliError::failure(format!("cannot locate the formularly executable: {error}")))?,
    };
    if !source_bin.is_file() {
        return Err(CliError::failure(format!("binary not found: {}", source_bin.display())));
    }
    let bin_target = prefix.join("bin").join("formularly");
    let mut planned: Vec<String> = Vec::new();
    planned.push(bin_target.to_string_lossy().to_string());
    let lib_dir = prefix.join("lib").join("formularly");
    for sub in ["app", "office", "data"] {
        planned.push(lib_dir.join(sub).to_string_lossy().to_string());
    }
    let share_dir = prefix.join("share");
    if !no_desktop {
        planned.push(share_dir.join("applications/formularly.desktop").to_string_lossy().to_string());
        planned.push(share_dir.join("mime/packages/formularly.xml").to_string_lossy().to_string());
        planned.push(share_dir.join("man/man1/formularly.1").to_string_lossy().to_string());
        planned.push(share_dir.join("metainfo/org.formularly.Formularly.metainfo.xml").to_string_lossy().to_string());
        planned.push(share_dir.join("icons/hicolor").to_string_lossy().to_string());
    }
    if dry_run {
        let report = json!({ "ok": true, "dry_run": true, "prefix": prefix.to_string_lossy(), "files": planned });
        if as_json {
            println!("{}", serde_json::to_string_pretty(&report).unwrap_or_default());
        } else {
            for item in &planned {
                println!("{item}");
            }
        }
        return Ok(0);
    }
    let mut files: Vec<PathBuf> = Vec::new();
    if let Some(parent) = bin_target.parent() {
        std::fs::create_dir_all(parent)
            .map_err(|error| CliError::failure(format!("cannot create {}: {error}", parent.display())))?;
    }
    std::fs::copy(&source_bin, &bin_target)
        .map_err(|error| CliError::failure(format!("cannot install binary: {error}")))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = std::fs::set_permissions(&bin_target, std::fs::Permissions::from_mode(0o755));
    }
    files.push(bin_target.clone());
    for sub in ["app", "office", "data"] {
        copy_dir(&repo.join(sub), &lib_dir.join(sub), &mut files)?;
    }
    if !no_examples {
        let report = crate::examples::write_examples(&lib_dir.join("examples"))?;
        for item in report["files"].as_array().cloned().unwrap_or_default() {
            if let Some(path) = item["path"].as_str() {
                files.push(PathBuf::from(path));
            }
        }
    }
    if !no_desktop {
        let exec = bin_target.to_string_lossy().to_string();
        write_file(
            &share_dir.join("applications/formularly.desktop"),
            desktop_entry(&exec).as_bytes(),
            &mut files,
        )?;
        write_file(&share_dir.join("mime/packages/formularly.xml"), MIME_XML.as_bytes(), &mut files)?;
        let man = match repo_file(&repo, "packaging/linux/formularly.1") {
            Some(path) => std::fs::read(&path).unwrap_or_else(|_| man_page().into_bytes()),
            None => man_page().into_bytes(),
        };
        write_file(&share_dir.join("man/man1/formularly.1"), &man, &mut files)?;
        let metainfo = match repo_file(&repo, "packaging/linux/org.formularly.Formularly.metainfo.xml.in") {
            Some(path) => std::fs::read_to_string(&path)
                .unwrap_or_default()
                .replace("@VERSION@", PRODUCT_VERSION)
                .into_bytes(),
            None => format!(
                "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<component type=\"desktop-application\"><id>org.formularly.Formularly</id><name>Formularly</name><summary>Mathematical and chemical equation editor</summary><metadata_license>MIT</metadata_license><project_license>MIT</project_license><developer_name>Formularly Contributors</developer_name><releases><release version=\"{PRODUCT_VERSION}\" date=\"2026-12-21\"/></releases></component>\n"
            )
            .into_bytes(),
        };
        write_file(&share_dir.join("metainfo/org.formularly.Formularly.metainfo.xml"), &metainfo, &mut files)?;
        let icons = repo.join("packaging/linux/hicolor");
        if icons.is_dir() {
            copy_dir(&icons, &share_dir.join("icons/hicolor"), &mut files)?;
        } else if let Some(png) = repo_file(&repo, "packaging/linux/formularly.png") {
            let data = std::fs::read(&png).unwrap_or_default();
            write_file(&share_dir.join("icons/hicolor/256x256/apps/formularly.png"), &data, &mut files)?;
        }
    }
    let relative: Vec<String> = files
        .iter()
        .filter_map(|path| path.strip_prefix(&prefix).ok().map(|rest| rest.to_string_lossy().to_string()))
        .collect();
    let manifest = json!({
        "format": "formularly-install-manifest/1",
        "version": PRODUCT_VERSION,
        "prefix": prefix.to_string_lossy(),
        "files": relative,
    });
    write_file(
        &lib_dir.join("installed.json"),
        format!("{}\n", serde_json::to_string_pretty(&manifest).unwrap_or_default()).as_bytes(),
        &mut files,
    )?;
    let report = json!({
        "ok": true,
        "prefix": prefix.to_string_lossy(),
        "binary": bin_target.to_string_lossy(),
        "files": files.len(),
        "manifest": lib_dir.join("installed.json").to_string_lossy(),
    });
    if as_json {
        println!("{}", serde_json::to_string_pretty(&report).unwrap_or_default());
    } else {
        println!("Installed Formularly {PRODUCT_VERSION} under {}", prefix.display());
        println!("  binary: {}", bin_target.display());
        println!("  files:  {}", files.len());
        println!("  manifest: {}", lib_dir.join("installed.json").display());
    }
    Ok(0)
}

fn uninstall(args: &[String]) -> CliResult<i32> {
    let mut reader = ArgReader::new("uninstall", args);
    let prefix_arg = reader.value(&["--prefix"])?;
    let user = reader.flag(&["--user"])?;
    let system = reader.flag(&["--system"])?;
    let as_json = reader.flag(&["--json"])?;
    let positionals = reader.positionals()?;
    if !positionals.is_empty() {
        return Err(CliError::usage(format!("uninstall: unexpected argument: {}", positionals[0])));
    }
    reader.finish()?;
    let prefix = prefix_arg.map(PathBuf::from).unwrap_or_else(|| default_prefix(user, system));
    let manifest_path = prefix.join("lib/formularly/installed.json");
    let text = std::fs::read_to_string(&manifest_path)
        .map_err(|error| CliError::failure(format!("no install manifest at {}: {error}", manifest_path.display())))?;
    let manifest: Value = serde_json::from_str(&text)
        .map_err(|error| CliError::failure(format!("invalid install manifest: {error}")))?;
    let mut removed = 0usize;
    for item in manifest.get("files").and_then(Value::as_array).cloned().unwrap_or_default() {
        if let Some(relative) = item.as_str() {
            let path = prefix.join(relative);
            if path.is_file() {
                if std::fs::remove_file(&path).is_ok() {
                    removed += 1;
                }
            }
        }
    }
    let _ = std::fs::remove_file(&manifest_path);
    // Remove directories that became empty.
    for dir in [
        prefix.join("lib/formularly/app"),
        prefix.join("lib/formularly/office"),
        prefix.join("lib/formularly/data"),
        prefix.join("lib/formularly/examples"),
        prefix.join("lib/formularly"),
        prefix.join("bin"),
    ] {
        let _ = std::fs::remove_dir(&dir);
    }
    let report = json!({ "ok": true, "prefix": prefix.to_string_lossy(), "removed": removed });
    if as_json {
        println!("{}", serde_json::to_string_pretty(&report).unwrap_or_default());
    } else {
        println!("Removed {removed} files from {}", prefix.display());
    }
    Ok(0)
}

pub fn run(args: &[String], uninstall_mode: bool) -> CliResult<i32> {
    if wants_help(args) {
        print!("{INSTALL_HELP}");
        return Ok(0);
    }
    if uninstall_mode {
        uninstall(args)
    } else {
        install(args)
    }
}
