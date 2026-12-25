//! End-to-end tests of `formularly doctor` using synthetic snapshots.

use formularly_core::{PRODUCT_VERSION, PROGID, REGISTERED_CLSID};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::process::{Command, Output};
use std::sync::atomic::{AtomicU64, Ordering};

static NEXT: AtomicU64 = AtomicU64::new(0);

struct TempDir {
    path: PathBuf,
}

impl TempDir {
    fn new(name: &str) -> Self {
        let id = NEXT.fetch_add(1, Ordering::SeqCst);
        let path = std::env::temp_dir().join(format!(
            "formularly-cli-doctor-{}-{}-{}",
            std::process::id(),
            name,
            id
        ));
        let _ = std::fs::remove_dir_all(&path);
        std::fs::create_dir_all(&path).expect("create temp folder");
        TempDir { path }
    }

    fn path(&self) -> &Path {
        &self.path
    }

    fn write(&self, relative: &str, text: &str) -> PathBuf {
        let path = self.path.join(relative);
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent).expect("create parent folder");
        }
        std::fs::write(&path, text).expect("write file");
        path
    }

    fn write_bytes(&self, relative: &str, bytes: &[u8]) -> PathBuf {
        let path = self.path.join(relative);
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent).expect("create parent folder");
        }
        std::fs::write(&path, bytes).expect("write file");
        path
    }
}

fn utf16_bytes(text: &str, little_endian: bool) -> Vec<u8> {
    let mut bytes = if little_endian {
        vec![0xFF, 0xFE]
    } else {
        vec![0xFE, 0xFF]
    };
    for unit in text.encode_utf16() {
        if little_endian {
            bytes.extend_from_slice(&unit.to_le_bytes());
        } else {
            bytes.extend_from_slice(&unit.to_be_bytes());
        }
    }
    bytes
}

impl Drop for TempDir {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.path);
    }
}

fn run(args: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_formularly"))
        .env("FORMULARLY_NO_BROWSER", "1")
        .args(args)
        .output()
        .expect("run formularly")
}

fn stdout_json(output: &Output) -> Value {
    let text = String::from_utf8_lossy(&output.stdout);
    serde_json::from_str(&text).unwrap_or_else(|error| {
        panic!(
            "stdout is not JSON ({error}): {text}\nstderr: {}",
            String::from_utf8_lossy(&output.stderr)
        )
    })
}

fn quoted(path: &str) -> String {
    format!("\"{path}\"")
}

fn expected_class_values(exe: &str) -> Vec<(String, String)> {
    let quoted_exe = quoted(exe);
    let icon = format!("{quoted_exe},0");
    let clsid_key = format!("CLSID\\{REGISTERED_CLSID}");
    let formats = "Formularly Equation Data,Formularly Equation,CF_METAFILEPICT,CF_ENHMETAFILE,CF_UNICODETEXT";
    let mut values = vec![
        (PROGID.to_string(), "Formularly Equation".to_string()),
        (format!("{PROGID}\\CLSID"), REGISTERED_CLSID.to_string()),
        (format!("{PROGID}\\Insertable"), String::new()),
        (format!("{PROGID}\\DefaultIcon"), icon.clone()),
        (
            format!("{PROGID}\\shell\\open\\command"),
            format!("{quoted_exe} --open-object \"%1\""),
        ),
        (format!("{PROGID}\\Protocol\\StdFileEditing\\Server"), quoted_exe.clone()),
        (format!("{PROGID}\\Protocol\\StdFileEditing\\Verb\\0"), "&Open".to_string()),
        (format!("{PROGID}\\Protocol\\StdFileEditing\\RequestDataFormats"), formats.to_string()),
        (format!("{PROGID}\\Protocol\\StdFileEditing\\SetDataFormats"), formats.to_string()),
        (clsid_key.clone(), "Formularly Equation".to_string()),
        (format!("{clsid_key}\\DefaultIcon"), icon),
        (format!("{clsid_key}\\ProgID"), PROGID.to_string()),
        (format!("{clsid_key}\\VersionIndependentProgID"), PROGID.to_string()),
        (format!("{clsid_key}\\LocalServer32"), quoted_exe),
        (format!("{clsid_key}\\InProcHandler32"), "ole32.dll".to_string()),
        (format!("{clsid_key}\\Verb\\0"), "&Open,0,2".to_string()),
        (format!("{clsid_key}\\Verb\\1"), "&Edit,0,2".to_string()),
        (format!("{clsid_key}\\AuxUserType\\2"), "Equation".to_string()),
        (format!("{clsid_key}\\AuxUserType\\3"), "Formularly Equation".to_string()),
        (format!("{clsid_key}\\MiscStatus"), "0".to_string()),
    ];
    for (index, format_name) in [
        "Formularly Equation Data",
        "Formularly Equation",
        "CF_METAFILEPICT",
        "CF_ENHMETAFILE",
        "CF_UNICODETEXT",
        "LaTeX",
    ]
    .iter()
    .enumerate()
    {
        values.push((format!("{clsid_key}\\DataFormats\\GetSet\\{index}"), format_name.to_string()));
    }
    values
}

fn machine_registry(exe: &str) -> Vec<Value> {
    let quoted_exe = quoted(exe);
    let mut entries = Vec::new();
    for view in ["HKLM\\Software\\Classes", "HKLM\\Software\\Classes\\WOW6432Node"] {
        for (suffix, value) in expected_class_values(exe) {
            entries.push(json!({"Key": format!("{view}\\{suffix}"), "Name": "", "Value": value}));
        }
    }
    entries.push(json!({"Key": "HKLM\\Software\\Classes\\.eqe", "Name": "", "Value": PROGID}));
    entries.push(json!({"Key": "HKLM\\Software\\Classes\\formularly", "Name": "", "Value": "URL:Formularly Protocol"}));
    entries.push(json!({"Key": "HKLM\\Software\\Classes\\formularly", "Name": "URL Protocol", "Value": ""}));
    entries.push(json!({
        "Key": "HKLM\\Software\\Classes\\formularly\\shell\\open\\command",
        "Name": "",
        "Value": format!("{quoted_exe} \"%1\"")
    }));
    let arp = "HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Formularly";
    for (name, value) in [
        ("DisplayName", "Formularly".to_string()),
        ("DisplayVersion", PRODUCT_VERSION.to_string()),
        ("Publisher", "Formularly".to_string()),
        ("InstallLocation", "C:\\Program Files\\Formularly".to_string()),
        ("DisplayIcon", format!("{exe},0")),
        (
            "UninstallString",
            "powershell -NoProfile -ExecutionPolicy Bypass -File \"C:\\Program Files\\Formularly\\scripts\\windows\\uninstall.ps1\" -MachineWide".to_string(),
        ),
        ("NoModify", "1".to_string()),
        ("NoRepair", "1".to_string()),
    ] {
        entries.push(json!({"Key": arp, "Name": name, "Value": value}));
    }
    entries
}

fn healthy_files(exe: &str) -> Vec<Value> {
    let mut files = Vec::new();
    for relative in [
        "formularly.exe",
        "formularly-desktop.exe",
        "formularly-window.exe",
        "app/index.html",
        "scripts/windows/check-ole.ps1",
        "scripts/windows/uninstall.ps1",
        "scripts/windows/common.ps1",
        "scripts/windows/verify.ps1",
        "scripts/windows/install.ps1",
        "scripts/windows/install.cmd",
        "scripts/windows/uninstall.cmd",
        "formularly.ico",
        "LICENSE",
        "THIRD_PARTY_NOTICES.md",
    ] {
        files.push(json!({"Path": format!("C:\\Program Files\\Formularly\\{relative}"), "Kind": "file"}));
    }
    for relative in ["data", "office", "examples"] {
        files.push(json!({"Path": format!("C:\\Program Files\\Formularly\\{relative}"), "Kind": "directory"}));
    }
    files.push(json!({
        "Path": "C:\\Program Files\\Formularly\\VERSION",
        "Kind": "file",
        "Content": format!("{PRODUCT_VERSION}\r\n")
    }));
    let _ = exe;
    files
}

fn healthy_snapshot(exe: &str) -> Value {
    json!({
        "product": "Formularly",
        "version": PRODUCT_VERSION,
        "scope": "machine",
        "installDir": "C:\\Program Files\\Formularly",
        "executable": exe,
        "registry": machine_registry(exe),
        "files": healthy_files(exe),
        "shortcuts": [
            {
                "Location": "start-menu",
                "Path": "C:\\ProgramData\\Microsoft\\Windows\\Start Menu\\Programs\\Formularly.lnk",
                "Target": exe
            },
            {
                "Location": "desktop",
                "Path": "C:\\Users\\Public\\Desktop\\Formularly.lnk",
                "Target": exe
            }
        ],
        "data": {"oleSessions": 0, "runtime": true, "certificates": true},
        "activation": [
            {
                "process": "powershell",
                "is64BitProcess": true,
                "clsidFromProgId": REGISTERED_CLSID,
                "progIdFromClsid": PROGID,
                "getClassObject": "CoGetClassObject 00000000 10",
                "createInstance": "CoCreateInstance 00000000 11"
            },
            {
                "process": "powershell",
                "is64BitProcess": false,
                "clsidFromProgId": REGISTERED_CLSID,
                "progIdFromClsid": PROGID,
                "getClassObject": "CoGetClassObject 00000000 12",
                "createInstance": "CoCreateInstance 00000000 13"
            }
        ]
    })
}

#[test]
fn doctor_help_and_usage_errors() {
    let output = run(&["doctor", "--help"]);
    assert!(output.status.success());
    let text = String::from_utf8_lossy(&output.stdout);
    assert!(text.contains("Usage:"));
    assert!(text.contains("--snapshot"));

    let output = run(&["doctor", "--unknown-option"]);
    assert_eq!(output.status.code(), Some(2));

    let output = run(&["doctor", "--scope", "somewhere"]);
    assert_eq!(output.status.code(), Some(2));

    let output = run(&["doctor", "extra"]);
    assert_eq!(output.status.code(), Some(2));
}

#[cfg(not(windows))]
#[test]
fn doctor_without_inputs_is_a_usage_error_on_non_windows() {
    let output = run(&["doctor", "--json"]);
    assert_eq!(output.status.code(), Some(2));
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(stderr.contains("--snapshot"), "stderr: {stderr}");
}

#[test]
fn doctor_healthy_snapshot_exits_zero_in_text_and_json() {
    let temp = TempDir::new("healthy");
    let exe = "C:\\Program Files\\Formularly\\formularly.exe";
    let snapshot = temp.write("snapshot.json", &serde_json::to_string_pretty(&healthy_snapshot(exe)).unwrap());
    let snapshot_arg = snapshot.to_str().unwrap();

    let output = run(&["doctor", "--snapshot", snapshot_arg, "--json"]);
    assert_eq!(output.status.code(), Some(0), "stderr: {}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], true);
    assert_eq!(report["scope"], "machine");
    assert_eq!(report["registrySource"], "snapshot");
    assert_eq!(report["counts"]["fail"], 0);
    let checks = report["checks"].as_array().unwrap();
    assert!(checks.iter().any(|check| check["id"] == "registry.machine.classes.64" && check["status"] == "PASS"));
    assert!(checks.iter().any(|check| check["id"] == "registry.machine.classes.32" && check["status"] == "PASS"));
    assert!(checks.iter().any(|check| check["id"] == "registry.machine.uninstall-entry" && check["status"] == "PASS"));
    assert!(checks.iter().any(|check| check["id"] == "files.scripts-windows-check-ole-ps1" && check["status"] == "PASS"));
    assert!(checks.iter().any(|check| check["id"] == "activation.64.activation" && check["status"] == "PASS"));
    assert!(checks.iter().any(|check| check["id"] == "data.ole-sessions" && check["status"] == "PASS"));

    let output = run(&["doctor", "--snapshot", snapshot_arg]);
    assert_eq!(output.status.code(), Some(0));
    let text = String::from_utf8_lossy(&output.stdout);
    assert!(text.contains("Formularly installation doctor"));
    assert!(text.contains("[PASS] registry.machine.classes.64"));
    assert!(text.contains("0 failed"));
}

#[test]
fn doctor_reports_broken_registration_files_and_activation() {
    let temp = TempDir::new("broken");
    let exe = "C:\\Program Files\\Formularly\\formularly.exe";
    let mut snapshot = healthy_snapshot(exe);
    let registry = snapshot["registry"].as_array_mut().unwrap();
    registry.retain(|entry| !entry["Key"].as_str().unwrap_or("").contains("WOW6432Node"));
    for entry in registry.iter_mut() {
        if entry["Key"].as_str().unwrap_or("").ends_with("CLSID\\{14209B92-0A1B-571E-AF61-84383679BB38}\\LocalServer32") {
            entry["Value"] = json!("\"C:\\Old\\formularly.exe\"");
        }
    }
    let files = snapshot["files"].as_array_mut().unwrap();
    files.retain(|entry| !entry["Path"].as_str().unwrap_or("").contains("check-ole"));
    let shortcuts = snapshot["shortcuts"].as_array_mut().unwrap();
    shortcuts.retain(|entry| entry["Location"] != "desktop");
    snapshot["activation"] = json!([{
        "process": "powershell",
        "is64BitProcess": true,
        "clsidFromProgId": REGISTERED_CLSID,
        "progIdFromClsid": PROGID,
        "getClassObject": "CoGetClassObject 80040154 4",
        "createInstance": "CoCreateInstance 80040154 5"
    }]);
    snapshot["data"] = json!({"oleSessions": 4, "runtime": true, "certificates": true});
    let path = temp.write("snapshot.json", &serde_json::to_string_pretty(&snapshot).unwrap());

    let output = run(&["doctor", "--snapshot", path.to_str().unwrap(), "--json"]);
    assert_eq!(output.status.code(), Some(1), "stderr: {}", String::from_utf8_lossy(&output.stderr));
    let report = stdout_json(&output);
    assert_eq!(report["ok"], false);
    assert!(report["counts"]["fail"].as_u64().unwrap() >= 4);
    let checks = report["checks"].as_array().unwrap();
    let status_of = |id: &str| {
        checks
            .iter()
            .find(|check| check["id"] == id)
            .and_then(|check| check["status"].as_str())
            .unwrap_or("")
            .to_string()
    };
    assert_eq!(status_of("registry.machine.classes.32"), "FAIL");
    assert_eq!(status_of("registry.machine.local-server32"), "FAIL");
    assert_eq!(status_of("files.scripts-windows-check-ole-ps1"), "FAIL");
    assert_eq!(status_of("shortcuts.desktop"), "FAIL");
    assert_eq!(status_of("activation.64.activation"), "FAIL");
    assert_eq!(status_of("data.ole-sessions"), "WARN");
    assert_eq!(status_of("activation.32-bit"), "WARN");
}

#[test]
fn doctor_plan_comparison_and_local_install_folder() {
    let temp = TempDir::new("plan");
    let install = temp.path().join("Formularly");
    std::fs::create_dir_all(install.join("app")).unwrap();
    std::fs::create_dir_all(install.join("scripts").join("windows")).unwrap();
    std::fs::write(install.join("formularly.exe"), b"MZ").unwrap();
    std::fs::write(install.join("app").join("index.html"), "<html></html>").unwrap();
    std::fs::write(install.join("scripts").join("windows").join("check-ole.ps1"), "# probe").unwrap();
    std::fs::write(install.join("VERSION"), format!("{PRODUCT_VERSION}\r\n")).unwrap();
    let install_text = install.to_string_lossy().to_string();
    let exe = install.join("formularly.exe");
    let exe_text = exe.to_string_lossy().to_string();
    let quoted_exe = quoted(&exe_text);
    let mut registry = Vec::new();
    for view in ["HKLM\\Software\\Classes", "HKLM\\Software\\Classes\\WOW6432Node"] {
        for (suffix, value) in expected_class_values(&exe_text) {
            registry.push(json!({"Key": format!("{view}\\{suffix}"), "Name": "", "Value": value}));
        }
    }
    registry.push(json!({"Key": "HKLM\\Software\\Classes\\.eqe", "Name": "", "Value": PROGID}));
    registry.push(json!({"Key": "HKLM\\Software\\Classes\\formularly", "Name": "", "Value": "URL:Formularly Protocol"}));
    registry.push(json!({"Key": "HKLM\\Software\\Classes\\formularly", "Name": "URL Protocol", "Value": ""}));
    registry.push(json!({
        "Key": "HKLM\\Software\\Classes\\formularly\\shell\\open\\command",
        "Name": "",
        "Value": format!("{quoted_exe} \"%1\"")
    }));
    let arp = "HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Formularly";
    for (name, value) in [
        ("DisplayName", "Formularly".to_string()),
        ("DisplayVersion", PRODUCT_VERSION.to_string()),
        ("Publisher", "Formularly".to_string()),
        ("InstallLocation", install_text.clone()),
        ("DisplayIcon", format!("{exe_text},0")),
        (
            "UninstallString",
            format!(
                "powershell -NoProfile -ExecutionPolicy Bypass -File \"{}\" -MachineWide",
                install.join("scripts").join("windows").join("uninstall.ps1").display()
            ),
        ),
    ] {
        registry.push(json!({"Key": arp, "Name": name, "Value": value}));
    }
    // The local install has no scripts/windows/uninstall.ps1; the uninstall target check
    // therefore reports it, which is expected for this minimal folder.
    std::fs::write(
        install.join("scripts").join("windows").join("uninstall.ps1"),
        "# uninstall",
    )
    .unwrap();
    // The snapshot lists its own shortcuts, so the result does not depend on
    // whether Formularly is installed on the machine running the test.
    let snapshot = json!({
        "scope": "machine",
        "installDir": install_text,
        "registry": registry,
        "shortcuts": [
            {"Location": "start-menu", "Path": "Start Menu\\Programs\\Formularly.lnk", "Target": exe_text, "Exists": true},
            {"Location": "desktop", "Path": "Desktop\\Formularly.lnk", "Target": exe_text, "Exists": true}
        ],
        "data": {"oleSessions": 0}
    });
    let snapshot_path = temp.write("snapshot.json", &serde_json::to_string_pretty(&snapshot).unwrap());
    let mut plan = snapshot.clone();
    plan["files"] = json!([
        {"From": "formularly.exe", "To": exe_text, "Kind": "executable"},
        {"From": "app", "To": install.join("app").to_string_lossy(), "Kind": "directory"}
    ]);
    let plan_path = temp.write("plan.json", &serde_json::to_string_pretty(&plan).unwrap());

    let output = run(&[
        "doctor",
        "--snapshot",
        snapshot_path.to_str().unwrap(),
        "--plan",
        plan_path.to_str().unwrap(),
        "--install-dir",
        &install_text,
        "--json",
    ]);
    assert_eq!(output.status.code(), Some(0), "stdout: {}", String::from_utf8_lossy(&output.stdout));
    let report = stdout_json(&output);
    let checks = report["checks"].as_array().unwrap();
    let plan_registry = checks.iter().find(|check| check["id"] == "plan.registry").unwrap();
    assert_eq!(plan_registry["status"], "PASS", "plan check: {plan_registry}");
    let plan_files = checks.iter().find(|check| check["id"] == "plan.files").unwrap();
    assert_eq!(plan_files["status"], "PASS", "plan files: {plan_files}");
    assert_eq!(report["registrySource"], "snapshot");

    // A mismatching plan value and a missing planned file fail with exit code 1.
    let mut broken = plan.clone();
    broken["registry"][0]["Value"] = json!("wrong");
    broken["files"].as_array_mut().unwrap().push(json!({
        "From": "missing",
        "To": install.join("missing.txt").to_string_lossy(),
        "Kind": "file"
    }));
    let broken_path = temp.write("broken-plan.json", &serde_json::to_string_pretty(&broken).unwrap());
    let output = run(&[
        "doctor",
        "--snapshot",
        snapshot_path.to_str().unwrap(),
        "--plan",
        broken_path.to_str().unwrap(),
        "--install-dir",
        &install_text,
        "--json",
    ]);
    assert_eq!(output.status.code(), Some(1));
    let report = stdout_json(&output);
    let checks = report["checks"].as_array().unwrap();
    assert!(checks.iter().any(|check| check["id"] == "plan.registry" && check["status"] == "FAIL"));
    assert!(checks.iter().any(|check| check["id"] == "plan.files" && check["status"] == "FAIL"));
}

#[test]
fn doctor_check_ole_report_and_missing_files() {
    let temp = TempDir::new("check-ole");
    let exe = "C:\\Program Files\\Formularly\\formularly.exe";
    let mut snapshot = healthy_snapshot(exe);
    snapshot.as_object_mut().unwrap().remove("activation");
    let snapshot_path = temp.write("snapshot.json", &serde_json::to_string_pretty(&snapshot).unwrap());
    let report_value = json!([
        {
            "process": "powershell",
            "is64BitProcess": true,
            "clsidFromProgId": REGISTERED_CLSID,
            "progIdFromClsid": PROGID,
            "getClassObject": "CoGetClassObject 00000000 7",
            "createInstance": "CoCreateInstance 00000000 8"
        },
        {
            "process": "powershell",
            "is64BitProcess": false,
            "clsidFromProgId": REGISTERED_CLSID,
            "progIdFromClsid": PROGID,
            "getClassObject": "CoGetClassObject 80040154 2",
            "createInstance": "CoCreateInstance 80040154 3"
        }
    ]);
    let report_path = temp.write("check-ole.json", &serde_json::to_string_pretty(&report_value).unwrap());
    let output = run(&[
        "doctor",
        "--snapshot",
        snapshot_path.to_str().unwrap(),
        "--check-ole",
        report_path.to_str().unwrap(),
        "--json",
    ]);
    assert_eq!(output.status.code(), Some(1));
    let report = stdout_json(&output);
    let checks = report["checks"].as_array().unwrap();
    assert!(checks.iter().any(|check| check["id"] == "activation.64.activation" && check["status"] == "PASS"));
    assert!(checks.iter().any(|check| check["id"] == "activation.32.activation" && check["status"] == "FAIL"));

    let output = run(&["doctor", "--snapshot", temp.path().join("missing.json").to_str().unwrap()]);
    assert_eq!(output.status.code(), Some(1));
    assert!(String::from_utf8_lossy(&output.stderr).contains("cannot read"));
}

#[test]
fn doctor_check_ole_report_reads_utf8_and_utf16_encodings() {
    let temp = TempDir::new("check-ole-encodings");
    let exe = "C:\\Program Files\\Formularly\\formularly.exe";
    let mut snapshot = healthy_snapshot(exe);
    snapshot.as_object_mut().unwrap().remove("activation");
    let snapshot_path = temp.write("snapshot.json", &serde_json::to_string_pretty(&snapshot).unwrap());
    let report_value = json!([
        {
            "process": "powershell",
            "is64BitProcess": true,
            "clsidFromProgId": REGISTERED_CLSID,
            "progIdFromClsid": PROGID,
            "getClassObject": "CoGetClassObject 00000000 7",
            "createInstance": "CoCreateInstance 00000000 8"
        },
        {
            "process": "powershell",
            "is64BitProcess": false,
            "clsidFromProgId": REGISTERED_CLSID,
            "progIdFromClsid": PROGID,
            "getClassObject": "CoGetClassObject 00000000 9",
            "createInstance": "CoCreateInstance 00000000 10"
        }
    ]);
    let report_text = serde_json::to_string_pretty(&report_value).unwrap();
    let mut utf8_bom = vec![0xEF, 0xBB, 0xBF];
    utf8_bom.extend_from_slice(report_text.as_bytes());
    let encodings: [(&str, Vec<u8>); 4] = [
        ("check-ole-utf8.json", report_text.as_bytes().to_vec()),
        ("check-ole-utf8-bom.json", utf8_bom),
        ("check-ole-utf16le.json", utf16_bytes(&report_text, true)),
        ("check-ole-utf16be.json", utf16_bytes(&report_text, false)),
    ];
    for (name, bytes) in encodings {
        let path = temp.write_bytes(name, &bytes);
        let output = run(&[
            "doctor",
            "--snapshot",
            snapshot_path.to_str().unwrap(),
            "--check-ole",
            path.to_str().unwrap(),
            "--json",
        ]);
        assert_eq!(
            output.status.code(),
            Some(0),
            "{name}: stderr: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let report = stdout_json(&output);
        let checks = report["checks"].as_array().unwrap();
        assert!(
            checks.iter().any(|check| check["id"] == "activation.64.activation" && check["status"] == "PASS"),
            "{name}: {checks:?}"
        );
        assert!(
            checks.iter().any(|check| check["id"] == "activation.32.activation" && check["status"] == "PASS"),
            "{name}: {checks:?}"
        );
    }

    let bad_json = temp.write_bytes("check-ole-bad-utf16.json", &utf16_bytes("{ not json", true));
    let output = run(&[
        "doctor",
        "--snapshot",
        snapshot_path.to_str().unwrap(),
        "--check-ole",
        bad_json.to_str().unwrap(),
    ]);
    assert_eq!(output.status.code(), Some(1));
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(stderr.contains("invalid JSON"), "{stderr}");
    assert!(stderr.contains("line 1"), "{stderr}");

    let bad_utf8 = temp.write_bytes("check-ole-bad-utf8.json", &[0x7B, 0xFF, 0xFE]);
    let output = run(&[
        "doctor",
        "--snapshot",
        snapshot_path.to_str().unwrap(),
        "--check-ole",
        bad_utf8.to_str().unwrap(),
    ]);
    assert_eq!(output.status.code(), Some(1));
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(stderr.contains("cannot decode"), "{stderr}");
    assert!(stderr.contains("UTF-8") && stderr.contains("UTF-16"), "{stderr}");

    let snapshot_text = serde_json::to_string_pretty(&healthy_snapshot(exe)).unwrap();
    let snapshot_utf16 = temp.write_bytes("snapshot-utf16le.json", &utf16_bytes(&snapshot_text, true));
    let output = run(&["doctor", "--snapshot", snapshot_utf16.to_str().unwrap(), "--json"]);
    assert_eq!(
        output.status.code(),
        Some(0),
        "stderr: {}",
        String::from_utf8_lossy(&output.stderr)
    );
}

#[test]
fn doctor_skip_switches_leave_only_available_checks() {
    let temp = TempDir::new("skip");
    let exe = "C:\\Program Files\\Formularly\\formularly.exe";
    let snapshot = healthy_snapshot(exe);
    let snapshot_path = temp.write("snapshot.json", &serde_json::to_string_pretty(&snapshot).unwrap());
    let output = run(&[
        "doctor",
        "--snapshot",
        snapshot_path.to_str().unwrap(),
        "--skip-registry",
        "--skip-files",
        "--json",
    ]);
    // Shortcuts still come from the snapshot and pass; activation and data pass too.
    assert_eq!(output.status.code(), Some(0), "stdout: {}", String::from_utf8_lossy(&output.stdout));
    let report = stdout_json(&output);
    let checks = report["checks"].as_array().unwrap();
    assert!(checks.iter().any(|check| check["id"] == "registry.source" && check["status"] == "SKIP"));
    assert!(checks.iter().any(|check| check["id"] == "files.source" && check["status"] == "SKIP"));
    assert_eq!(report["registrySource"], "skipped");
}
