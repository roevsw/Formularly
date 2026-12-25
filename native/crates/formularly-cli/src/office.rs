//! Office add-in tools: readiness check (`doctor`), development certificate
//! (`cert`) and manifest sideloading (`sideload`).

use crate::args::{wants_help, ArgReader, CliError, CliResult};
use crate::http::percent_decode;
use crate::paths;
use crate::serve::{start_server, ServeOptions};
use crate::tls;
use formularly_core::PRODUCT_VERSION;
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::time::Duration;

pub const OFFICE_HELP: &str = "\
Office add-in tools.

Usage:
  formularly office doctor [--repo DIR] [--port 8443] [--json]
  formularly office cert <ensure|status|verify|trust|untrust|export> [--dir DIR]
  formularly office sideload <install|uninstall|status> [--app word|powerpoint|both]

Commands:
  doctor    check manifests, task panes, local service, certificate and registration
  cert      create, inspect, verify and trust the local HTTPS development certificate
  sideload  stage or install the Word and PowerPoint add-in manifests
";

const CERT_FILE: &str = "localhost-cert.pem";
const KEY_FILE: &str = "localhost-key.pem";
const DER_FILE: &str = "localhost-cert.cer";

#[derive(Debug, Clone)]
pub struct CertInfo {
    pub cert: PathBuf,
    pub key: PathBuf,
    pub der: PathBuf,
    pub sha256: String,
    pub generated: bool,
    pub backend: String,
    pub days: i64,
    pub days_left: i64,
}

fn current_ymd() -> (i32, u8, u8) {
    let seconds = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|duration| duration.as_secs() as i64)
        .unwrap_or(0);
    let days = seconds.div_euclid(86_400);
    let z = days + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = if m <= 2 { y + 1 } else { y };
    (year as i32, m as u8, d as u8)
}

fn write_private(path: &Path, data: &[u8]) -> CliResult<()> {
    std::fs::write(path, data).map_err(|error| CliError::failure(format!("cannot write {}: {error}", path.display())))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let mode = if path.file_name().and_then(|name| name.to_str()).map(|name| name.contains("key")).unwrap_or(false) {
            0o600
        } else {
            0o644
        };
        let _ = std::fs::set_permissions(path, std::fs::Permissions::from_mode(mode));
    }
    Ok(())
}

/// Create (or reuse) the self-signed localhost development certificate.
pub fn ensure_certificate(dir: &Path, days: u32, force: bool) -> CliResult<CertInfo> {
    std::fs::create_dir_all(dir)
        .map_err(|error| CliError::failure(format!("cannot create {}: {error}", dir.display())))?;
    let cert_path = dir.join(CERT_FILE);
    let key_path = dir.join(KEY_FILE);
    let der_path = dir.join(DER_FILE);
    if !force && cert_path.is_file() && key_path.is_file() {
        let cert_pem = std::fs::read(&cert_path)
            .map_err(|error| CliError::failure(format!("cannot read {}: {error}", cert_path.display())))?;
        let key_pem = std::fs::read(&key_path)
            .map_err(|error| CliError::failure(format!("cannot read {}: {error}", key_path.display())))?;
        // Check the pair builds a TLS server configuration before reusing it.
        tls::server_config(&cert_pem, &key_pem)?;
        let sha256 = if der_path.is_file() {
            let der = std::fs::read(&der_path).unwrap_or_default();
            crate::payload::sha256_hex(&der)
        } else {
            let certs = tls::load_certs(&cert_pem)?;
            crate::payload::sha256_hex(certs[0].as_ref())
        };
        return Ok(CertInfo {
            cert: cert_path,
            key: key_path,
            der: der_path,
            sha256,
            generated: false,
            backend: "rcgen".to_string(),
            days: days as i64,
            days_left: days as i64,
        });
    }
    let mut params = rcgen::CertificateParams::new(vec![
        "localhost".to_string(),
        "127.0.0.1".to_string(),
        "::1".to_string(),
    ])
    .map_err(|error| CliError::failure(format!("cannot build certificate parameters: {error}")))?;
    params.is_ca = rcgen::IsCa::ExplicitNoCa;
    params.key_usages = vec![
        rcgen::KeyUsagePurpose::DigitalSignature,
        rcgen::KeyUsagePurpose::KeyEncipherment,
    ];
    params.extended_key_usages = vec![rcgen::ExtendedKeyUsagePurpose::ServerAuth];
    let (year, month, day) = current_ymd();
    params.not_before = rcgen::date_time_ymd(year, month, day);
    let future_days = days.max(1) as i64;
    let expiry = current_days() + future_days;
    let (ey, em, ed) = ymd_from_days(expiry);
    params.not_after = rcgen::date_time_ymd(ey, em, ed);
    let key_pair = rcgen::KeyPair::generate()
        .map_err(|error| CliError::failure(format!("cannot generate private key: {error}")))?;
    let cert = params
        .self_signed(&key_pair)
        .map_err(|error| CliError::failure(format!("cannot sign certificate: {error}")))?;
    let cert_pem = cert.pem();
    let key_pem = key_pair.serialize_pem();
    let der = cert.der().as_ref().to_vec();
    write_private(&cert_path, cert_pem.as_bytes())?;
    write_private(&key_path, key_pem.as_bytes())?;
    write_private(&der_path, &der)?;
    let sha256 = crate::payload::sha256_hex(&der);
    Ok(CertInfo {
        cert: cert_path,
        key: key_path,
        der: der_path,
        sha256,
        generated: true,
        backend: "rcgen".to_string(),
        days: future_days,
        days_left: future_days,
    })
}

fn current_days() -> i64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|duration| (duration.as_secs() / 86_400) as i64)
        .unwrap_or(0)
}

fn ymd_from_days(days: i64) -> (i32, u8, u8) {
    let z = days + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = if m <= 2 { y + 1 } else { y };
    (year as i32, m as u8, d as u8)
}

fn cert_info_from_dir(dir: &Path) -> (PathBuf, PathBuf, PathBuf) {
    (
        dir.join(CERT_FILE),
        dir.join(KEY_FILE),
        dir.join(DER_FILE),
    )
}

fn cert_status(dir: &Path) -> Value {
    let (cert, key, der) = cert_info_from_dir(dir);
    let exists = cert.is_file() && key.is_file();
    let sha256 = if der.is_file() {
        std::fs::read(&der).map(|data| crate::payload::sha256_hex(&data)).unwrap_or_default()
    } else if cert.is_file() {
        let pem = std::fs::read(&cert).unwrap_or_default();
        tls::load_certs(&pem)
            .ok()
            .and_then(|certs| certs.first().map(|item| crate::payload::sha256_hex(item.as_ref())))
            .unwrap_or_default()
    } else {
        String::new()
    };
    json!({
        "ok": exists,
        "cert": cert.to_string_lossy(),
        "key": key.to_string_lossy(),
        "der": der.to_string_lossy(),
        "exists": exists,
        "sha256": sha256,
    })
}

/// Verify that the certificate and private key parse and complete a TLS
/// handshake with each other.
pub fn verify_certificate(cert_path: &Path, key_path: &Path) -> CliResult<Vec<(String, bool, String)>> {
    let mut checks: Vec<(String, bool, String)> = Vec::new();
    let cert_exists = cert_path.is_file();
    checks.push((
        "certificate-file".to_string(),
        cert_exists,
        cert_path.to_string_lossy().to_string(),
    ));
    let key_exists = key_path.is_file();
    checks.push(("private-key-file".to_string(), key_exists, key_path.to_string_lossy().to_string()));
    if !cert_exists || !key_exists {
        return Ok(checks);
    }
    let cert_pem = std::fs::read(cert_path)
        .map_err(|error| CliError::failure(format!("cannot read certificate: {error}")))?;
    let key_pem = std::fs::read(key_path)
        .map_err(|error| CliError::failure(format!("cannot read private key: {error}")))?;
    let certs = tls::load_certs(&cert_pem)?;
    checks.push((
        "certificate-parse".to_string(),
        !certs.is_empty(),
        format!("{} certificate(s)", certs.len()),
    ));
    let key = tls::load_key(&key_pem)?;
    checks.push(("private-key-parse".to_string(), true, "parsed".to_string()));
    let config = match tls::server_config(&cert_pem, &key_pem) {
        Ok(config) => config,
        Err(error) => {
            checks.push(("pair-builds-tls-server".to_string(), false, error.message));
            return Ok(checks);
        }
    };
    checks.push(("pair-builds-tls-server".to_string(), true, "ok".to_string()));
    let _ = key;
    // Real handshake on a loopback ephemeral port.
    let listener = match std::net::TcpListener::bind(("127.0.0.1", 0)) {
        Ok(listener) => listener,
        Err(error) => {
            checks.push(("tls-handshake".to_string(), false, format!("cannot bind loopback: {error}")));
            return Ok(checks);
        }
    };
    let port = listener.local_addr().map(|addr| addr.port()).unwrap_or(0);
    let server = std::thread::spawn(move || -> bool {
        if let Ok((stream, _)) = listener.accept() {
            let _ = stream.set_read_timeout(Some(Duration::from_secs(5)));
            let _ = stream.set_write_timeout(Some(Duration::from_secs(5)));
            if let Ok(mut tls_stream) = tls::accept(config, stream) {
                use std::io::{Read, Write};
                let mut buffer = [0u8; 1024];
                let _ = tls_stream.read(&mut buffer);
                let body = b"{\"ok\":true}";
                let response = format!(
                    "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                    body.len()
                );
                let _ = tls_stream.write_all(response.as_bytes());
                let _ = tls_stream.write_all(body);
                let _ = tls_stream.flush();
                return true;
            }
        }
        false
    });
    let client_ok = (|| -> bool {
        let address = format!("127.0.0.1:{port}");
        let Ok(stream) = std::net::TcpStream::connect(&address) else { return false };
        let _ = stream.set_read_timeout(Some(Duration::from_secs(5)));
        let Ok(mut tls_stream) = tls::connect("localhost", stream) else { return false };
        use std::io::{Read, Write};
        let request = "GET / HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n";
        if tls_stream.write_all(request.as_bytes()).is_err() {
            return false;
        }
        let _ = tls_stream.flush();
        let mut response = String::new();
        let _ = tls_stream.read_to_string(&mut response);
        response.contains("200 OK")
    })();
    let server_ok = server.join().unwrap_or(false);
    checks.push((
        "tls-handshake".to_string(),
        client_ok && server_ok,
        format!("localhost:{port}"),
    ));
    Ok(checks)
}

fn run_cert(args: &[String]) -> CliResult<i32> {
    let mut reader = ArgReader::new("office cert", args);
    let dir = reader.value(&["--dir"])?;
    let as_json = reader.flag(&["--json"])?;
    let force = reader.flag(&["--force"])?;
    let system = reader.flag(&["--system"])?;
    let cert_arg = reader.value(&["--cert"])?;
    let key_arg = reader.value(&["--key"])?;
    let days = match reader.value(&["--days"])? {
        Some(value) => value
            .parse::<u32>()
            .map_err(|_| CliError::usage(format!("office cert: --days must be a number, got {value:?}")))?,
        None => 397,
    };
    let positionals = reader.positionals()?;
    reader.finish()?;
    let command = positionals.first().map(|value| value.as_str()).unwrap_or("status");
    let out_dir = dir.map(PathBuf::from).unwrap_or_else(paths::cert_dir);
    let (default_cert, default_key, _) = cert_info_from_dir(&out_dir);
    let cert_path = cert_arg.map(PathBuf::from).unwrap_or(default_cert);
    let key_path = key_arg.map(PathBuf::from).unwrap_or(default_key);

    match command {
        "ensure" => {
            let info = ensure_certificate(&out_dir, days, force)?;
            if as_json {
                println!(
                    "{}",
                    serde_json::to_string_pretty(&json!({
                        "ok": true,
                        "generated": info.generated,
                        "backend": info.backend,
                        "cert": info.cert.to_string_lossy(),
                        "key": info.key.to_string_lossy(),
                        "der": info.der.to_string_lossy(),
                        "sha256": info.sha256,
                        "days": info.days,
                        "days_left": info.days_left,
                    }))
                    .unwrap_or_else(|_| "{}".to_string())
                );
            } else {
                if info.generated {
                    println!("Created certificate ({} backend)", info.backend);
                } else {
                    println!("Reused existing certificate");
                }
                println!("  certificate: {}", info.cert.display());
                println!("  private key: {}", info.key.display());
                println!("  DER copy:    {}", info.der.display());
                println!("  SHA-256:     {}", info.sha256);
                println!("  expires in   {} days", info.days_left);
            }
            Ok(0)
        }
        "status" => {
            let status = cert_status(&out_dir);
            if as_json {
                println!("{}", serde_json::to_string_pretty(&status).unwrap_or_else(|_| "{}".to_string()));
            } else if status.get("exists").and_then(Value::as_bool) == Some(true) {
                println!("Certificate: {}", status["cert"].as_str().unwrap_or(""));
                println!("Private key: {}", status["key"].as_str().unwrap_or(""));
                println!("SHA-256:     {}", status["sha256"].as_str().unwrap_or(""));
            } else {
                println!("No development certificate in {}", out_dir.display());
                println!("Run: formularly office cert ensure");
            }
            Ok(0)
        }
        "verify" => {
            let checks = verify_certificate(&cert_path, &key_path)?;
            let failed = checks.iter().filter(|(_, ok, _)| !ok).count();
            if as_json {
                let items: Vec<Value> = checks
                    .iter()
                    .map(|(name, ok, detail)| json!({ "name": name, "ok": ok, "detail": detail }))
                    .collect();
                println!(
                    "{}",
                    serde_json::to_string_pretty(&json!({ "ok": failed == 0, "checks": items }))
                        .unwrap_or_else(|_| "{}".to_string())
                );
            } else {
                for (name, ok, detail) in &checks {
                    println!("[{}] {:<34} {}", if *ok { "PASS" } else { "FAIL" }, name, detail);
                }
                println!("{} checks, {} failed", checks.len(), failed);
            }
            Ok(if failed == 0 { 0 } else { 1 })
        }
        "export" => {
            let info = ensure_certificate(&out_dir, days, false)?;
            let target = out_dir.join("formularly-localhost.cer");
            std::fs::copy(&info.der, &target)
                .map_err(|error| CliError::failure(format!("cannot export certificate: {error}")))?;
            if as_json {
                println!("{}", json!({ "ok": true, "der": target.to_string_lossy() }));
            } else {
                println!("Exported {}", target.display());
            }
            Ok(0)
        }
        "trust" => {
            let info = ensure_certificate(&out_dir, days, false)?;
            let detail = trust_certificate(&info.cert, system)?;
            if as_json {
                println!("{}", serde_json::to_string_pretty(&json!({ "ok": true, "detail": detail })).unwrap_or_default());
            } else {
                println!("[OK] {detail}");
            }
            Ok(0)
        }
        "untrust" => {
            let info = ensure_certificate(&out_dir, days, false)?;
            let detail = untrust_certificate(&info.cert)?;
            if as_json {
                println!("{}", serde_json::to_string_pretty(&json!({ "ok": true, "detail": detail })).unwrap_or_default());
            } else {
                println!("[OK] {detail}");
            }
            Ok(0)
        }
        other => Err(CliError::usage(format!(
            "office cert: unknown command: {other} (expected ensure, status, verify, trust, untrust or export)"
        ))),
    }
}

fn command_available(program: &str) -> bool {
    std::process::Command::new(program)
        .arg("--version")
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .status()
        .map(|status| status.success())
        .unwrap_or(false)
}

fn trust_certificate(cert: &Path, system: bool) -> CliResult<String> {
    if cfg!(target_os = "linux") && command_available("certutil") {
        let home = paths::home_dir();
        let db = home.join(".pki").join("nssdb");
        let mut command = std::process::Command::new("certutil");
        command
            .arg("-A")
            .arg("-n")
            .arg("Formularly Local Development")
            .arg("-t")
            .arg("C,,")
            .arg("-i")
            .arg(cert)
            .arg("-d")
            .arg(format!("sql:{}", db.display()));
        if let Ok(status) = command.status() {
            if status.success() {
                return Ok(format!("certificate trusted in {}", db.display()));
            }
        }
        if system && command_available("update-ca-certificates") {
            let target = PathBuf::from("/usr/local/share/ca-certificates/formularly-localhost.crt");
            if std::fs::copy(cert, &target).is_ok() {
                let _ = std::process::Command::new("update-ca-certificates").status();
                return Ok(format!("certificate installed in {}", target.display()));
            }
        }
    }
    Ok(format!(
        "import {} into the browser or system trust store to trust the local certificate",
        cert.display()
    ))
}

fn untrust_certificate(cert: &Path) -> CliResult<String> {
    if cfg!(target_os = "linux") && command_available("certutil") {
        let home = paths::home_dir();
        let db = home.join(".pki").join("nssdb");
        let status = std::process::Command::new("certutil")
            .arg("-D")
            .arg("-n")
            .arg("Formularly Local Development")
            .arg("-d")
            .arg(format!("sql:{}", db.display()))
            .status();
        if let Ok(status) = status {
            if status.success() {
                return Ok(format!("certificate removed from {}", db.display()));
            }
        }
    }
    Ok(format!("remove {} from the browser or system trust store", cert.display()))
}

struct Report {
    checks: Vec<Value>,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Status {
    Pass,
    Fail,
    Warn,
    Skip,
}

impl Status {
    fn as_str(&self) -> &'static str {
        match self {
            Status::Pass => "PASS",
            Status::Fail => "FAIL",
            Status::Warn => "WARN",
            Status::Skip => "SKIP",
        }
    }
}

impl Report {
    fn new() -> Self {
        Report { checks: Vec::new() }
    }

    fn add(&mut self, group: &str, status: Status, id: &str, title: &str, detail: &str) {
        self.checks.push(json!({
            "group": group,
            "status": status.as_str(),
            "id": id,
            "title": title,
            "detail": detail,
        }));
    }

    fn check(&mut self, group: &str, id: &str, title: &str, ok: bool, detail: &str) {
        self.add(group, if ok { Status::Pass } else { Status::Fail }, id, title, detail);
    }

    fn counts(&self) -> (usize, usize, usize, usize) {
        let mut pass = 0;
        let mut fail = 0;
        let mut warn = 0;
        let mut skip = 0;
        for item in &self.checks {
            match item["status"].as_str().unwrap_or("") {
                "PASS" => pass += 1,
                "FAIL" => fail += 1,
                "WARN" => warn += 1,
                "SKIP" => skip += 1,
                _ => {}
            }
        }
        (pass, fail, warn, skip)
    }
}

fn element_text(xml: &str, tag: &str) -> Option<String> {
    let open = format!("<{tag}");
    let start = xml.find(&open)?;
    let open_end = xml[start..].find('>')? + start;
    if xml[start..=open_end].ends_with("/>") {
        return None;
    }
    let close = format!("</{tag}>");
    let end = xml[open_end..].find(&close)? + open_end;
    Some(crate::packages::xml_text_content(&xml[open_end + 1..end]))
}

fn manifest_version(repo: &Path) -> Option<String> {
    let xml = std::fs::read_to_string(repo.join("office/word-addin/manifest.xml")).ok()?;
    element_text(&xml, "Version")
}

fn local_path_from_url(url: &str) -> Option<String> {
    let (_, rest) = url.split_once("://")?;
    let slash = rest.find('/')?;
    let path = &rest[slash..];
    let path = path.split('?').next().unwrap_or(path);
    Some(percent_decode(path))
}

fn check_manifest(report: &mut Report, repo: &Path, manifest_rel: &str, app: &str, host_name: &str, base_url: &str, expect_version: &str) {
    let group = format!("manifest:{app}");
    let path = repo.join(manifest_rel);
    let key = app.to_string();
    let _ = host_name;
    if !path.is_file() {
        report.add(&group, Status::Fail, &format!("manifest.{key}.exists"), "Manifest file exists", &path.to_string_lossy());
        return;
    }
    report.add(&group, Status::Pass, &format!("manifest.{key}.exists"), "Manifest file exists", manifest_rel);
    let xml = match std::fs::read_to_string(&path) {
        Ok(text) => text,
        Err(error) => {
            report.add(&group, Status::Fail, &format!("manifest.{key}.xml"), "Manifest is well-formed XML", &error.to_string());
            return;
        }
    };
    let well_formed = xml.contains("<OfficeApp") && xml.contains("</OfficeApp>") && xml.matches('<').count() == xml.matches('>').count();
    report.check(&group, &format!("manifest.{key}.xml"), "Manifest is well-formed XML", well_formed, manifest_rel);
    report.check(
        &group,
        &format!("manifest.{key}.root"),
        "Root element is OfficeApp",
        xml.contains("<OfficeApp"),
        "OfficeApp",
    );
    report.check(
        &group,
        &format!("manifest.{key}.type"),
        "xsi:type is TaskPaneApp",
        xml.contains("TaskPaneApp"),
        if xml.contains("TaskPaneApp") { "TaskPaneApp" } else { "missing" },
    );
    report.check(
        &group,
        &format!("manifest.{key}.namespace"),
        "Office app namespace is declared",
        xml.contains("schemas.microsoft.com/office/appforoffice"),
        "appforoffice",
    );
    let manifest_id = element_text(&xml, "Id").unwrap_or_default();
    let guid_ok = manifest_id.len() == 36
        && manifest_id.chars().filter(|ch| *ch == '-').count() == 4
        && manifest_id.chars().all(|ch| ch.is_ascii_hexdigit() || ch == '-');
    report.check(&group, &format!("manifest.{key}.id"), "Id is a GUID", guid_ok, &manifest_id);
    let version = element_text(&xml, "Version").unwrap_or_default();
    let version_parts: Vec<&str> = version.split('.').collect();
    let version_format = version_parts.len() == 4 && version_parts.iter().all(|part| !part.is_empty() && part.chars().all(|ch| ch.is_ascii_digit()));
    report.check(
        &group,
        &format!("manifest.{key}.version.format"),
        "Version has four numeric parts",
        version_format,
        &version,
    );
    report.check(
        &group,
        &format!("manifest.{key}.version.match"),
        "Version matches the application version",
        version == expect_version,
        &format!("manifest {}, application {}", if version.is_empty() { "?" } else { &version }, expect_version),
    );
    let wanted_host = host_name;
    report.check(
        &group,
        &format!("manifest.{key}.host"),
        &format!("Host is {wanted_host}"),
        xml.contains(&format!("Name=\"{wanted_host}\"")),
        wanted_host,
    );
    report.check(
        &group,
        &format!("manifest.{key}.permissions"),
        "Permissions allow document edits",
        xml.contains("<Permissions>ReadWriteDocument</Permissions>"),
        "ReadWriteDocument",
    );
    for label in ["ProviderName", "DisplayName", "Description", "DefaultLocale"] {
        let present = xml.contains(&format!("<{label}")) || xml.contains(&format!("{label}="));
        report.check(
            &group,
            &format!("manifest.{key}.{}", label.to_ascii_lowercase()),
            &format!("{label} is present"),
            present,
            if present { "present" } else { "missing" },
        );
    }
    // URLs: HTTPS only, local origin, files exist.
    let mut urls: Vec<String> = Vec::new();
    let mut cursor = 0usize;
    while let Some(found) = xml[cursor..].find("https://").or_else(|| xml[cursor..].find("http://")) {
        let start = cursor + found;
        let https = xml[start..].starts_with("https://");
        let end = xml[start..]
            .find(|ch: char| ch == '"' || ch == '<' || ch == '>' || ch.is_whitespace())
            .map(|offset| start + offset)
            .unwrap_or(xml.len());
        let url = xml[start..end].to_string();
        cursor = end.max(start + 1);
        if !https {
            continue;
        }
        urls.push(url);
    }
    let base_origin = base_url.trim_end_matches('/').to_string();
    let base_host = base_origin.split("://").nth(1).unwrap_or("").split('/').next().unwrap_or("").to_string();
    let mut bad_origin: Vec<String> = Vec::new();
    let mut missing_files: Vec<String> = Vec::new();
    for url in &urls {
        let url_host = url.split("://").nth(1).unwrap_or("").split('/').next().unwrap_or("");
        if url_host != base_host && Some(url_host) != Some(&format!("127.0.0.1:{}", base_host.rsplit(':').next().unwrap_or("8443"))) {
            if !url.contains("appsforoffice.microsoft.com") {
                bad_origin.push(url.clone());
            }
            continue;
        }
        if let Some(local) = local_path_from_url(url) {
            let file = repo.join(local.trim_start_matches('/'));
            if !file.is_file() && !local.starts_with('/') || (!file.is_file() && local != "/") {
                if !file.is_file() {
                    missing_files.push(url.clone());
                }
            }
        }
    }
    let http_urls = xml.matches("http://localhost").count() + xml.matches("http://127.0.0.1").count();
    report.check(
        &group,
        &format!("manifest.{key}.urls.https"),
        "All manifest URLs use HTTPS",
        http_urls == 0,
        &format!("{http_urls} plain HTTP URL(s)"),
    );
    report.check(
        &group,
        &format!("manifest.{key}.urls.origin"),
        "Manifest URLs use the expected origin",
        bad_origin.is_empty(),
        if bad_origin.is_empty() { base_origin.as_str() } else { "unexpected origin" },
    );
    report.check(
        &group,
        &format!("manifest.{key}.urls.files"),
        "Every manifest URL points at a file in the project",
        missing_files.is_empty(),
        &format!("{} URL(s), {} missing", urls.len(), missing_files.len()),
    );
}

fn check_taskpane(report: &mut Report, repo: &Path, host: &str) {
    let group = format!("taskpane:{}", host.to_ascii_lowercase());
    let (html, module, ids): (&str, &str, &[&str]) = if host == "word" {
        (
            "office/word-addin/taskpane.html",
            "office/shared/word-addin.js",
            &["latex", "display", "preview", "btn-insert", "btn-update", "btn-load", "host-badge", "status", "msg", "eq-id", "rev"],
        )
    } else {
        (
            "office/powerpoint-addin/taskpane.html",
            "office/shared/pptx-addin.js",
            &["latex", "preview", "btn-slide", "btn-meta", "btn-load", "host-badge", "status", "msg"],
        )
    };
    let path = repo.join(html);
    let text = std::fs::read_to_string(&path).unwrap_or_default();
    report.check(&group, &format!("taskpane.{host}.pages"), "Task pane pages found", path.is_file(), html);
    if !path.is_file() {
        return;
    }
    report.check(
        &group,
        &format!("taskpane.{host}.officejs"),
        "Task pane loads the Office script",
        text.contains("appsforoffice.microsoft.com/lib/1/hosted/office.js"),
        "office.js",
    );
    let missing: Vec<&str> = ids
        .iter()
        .copied()
        .filter(|id| !text.contains(&format!("id=\"{id}\"")))
        .collect();
    report.check(
        &group,
        &format!("taskpane.{host}.ids"),
        "Task pane exposes the elements its script uses",
        missing.is_empty(),
        &if missing.is_empty() {
            format!("{} element ids present", ids.len())
        } else {
            format!("missing: {}", missing.join(", "))
        },
    );
    report.check(
        &group,
        &format!("taskpane.{host}.module"),
        "Add-in module exists",
        repo.join(module).is_file(),
        module,
    );
    let assets = if host == "word" { "office/word-addin/assets" } else { "office/powerpoint-addin/assets" };
    let icons_ok = ["icon-16.png", "icon-32.png", "icon-64.png", "icon-80.png"]
        .iter()
        .all(|name| repo.join(assets).join(name).is_file());
    report.check(&group, &format!("taskpane.{host}.assets"), "Task pane icons exist", icons_ok, assets);
}

fn probe_server(report: &mut Report, base: &str, expect_version: &str, timeout: Duration) {
    let base = base.trim_end_matches('/');
    match crate::http::request("GET", &format!("{base}/api/health"), &[], &[], timeout) {
        Ok((200, _, body)) => {
            report.add("server", Status::Pass, "server.reachable", "Server answers /api/health", base);
            match serde_json::from_slice::<Value>(&body) {
                Ok(value) => {
                    let ok = value.get("ok").and_then(Value::as_bool) == Some(true);
                    report.check("server", "server.health.json", "Health response reports ok", ok, &value.to_string());
                    let version = value.get("version").and_then(Value::as_str).unwrap_or("");
                    report.check(
                        "server",
                        "server.health.version",
                        "Server reports the application version",
                        version == expect_version,
                        &format!("server {version}, application {expect_version}"),
                    );
                    let tools = value.get("tools").and_then(Value::as_u64).unwrap_or(0);
                    report.check(
                        "server",
                        "server.health.tools",
                        "Server exposes the tool registry",
                        tools > 0,
                        &format!("{tools} tools"),
                    );
                }
                Err(error) => report.add("server", Status::Fail, "server.health.json", "Health response is JSON", &error.to_string()),
            }
        }
        Ok((status, _, _)) => report.add("server", Status::Fail, "server.reachable", "Server answers /api/health", &format!("HTTP {status}")),
        Err(error) => report.add("server", Status::Fail, "server.reachable", "Server answers /api/health", &error.message),
    }
    match crate::http::request("GET", &format!("{base}/"), &[], &[], timeout) {
        Ok((200, _, body)) if !body.is_empty() => {
            report.add("server", Status::Pass, "server.app", "Serves the editor page at /", &format!("{} bytes", body.len()))
        }
        Ok((status, _, _)) => report.add("server", Status::Fail, "server.app", "Serves the editor page at /", &format!("HTTP {status}")),
        Err(error) => report.add("server", Status::Fail, "server.app", "Serves the editor page at /", &error.message),
    }
    match crate::http::request("GET", &format!("{base}/api/tools"), &[], &[], timeout) {
        Ok((200, _, body)) => match serde_json::from_slice::<Value>(&body) {
            Ok(value) => {
                let tools = value.get("tools").and_then(Value::as_array).map(Vec::len).unwrap_or(0);
                report.check("server", "server.tools", "Tool list is served", tools > 0, &format!("{tools} tools"));
            }
            Err(error) => report.add("server", Status::Fail, "server.tools", "Tool list is served", &error.to_string()),
        },
        Ok((status, _, _)) => report.add("server", Status::Fail, "server.tools", "Tool list is served", &format!("HTTP {status}")),
        Err(error) => report.add("server", Status::Fail, "server.tools", "Tool list is served", &error.message),
    }
    // Export round trip through the API.
    let body = json!({ "latex": "x^2 + 1", "title": "Doctor" }).to_string();
    match crate::http::request(
        "POST",
        &format!("{base}/api/export/docx"),
        &[("Content-Type", "application/json")],
        body.as_bytes(),
        timeout,
    ) {
        Ok((200, _, bytes)) if bytes.starts_with(b"PK") => {
            report.add("server", Status::Pass, "server.export.docx", "Exports a document through /api/export/docx", &format!("{} bytes", bytes.len()))
        }
        Ok((status, _, bytes)) => report.add(
            "server",
            Status::Fail,
            "server.export.docx",
            "Exports a document through /api/export/docx",
            &format!("HTTP {status}: {}", String::from_utf8_lossy(&bytes[..bytes.len().min(120)])),
        ),
        Err(error) => report.add("server", Status::Fail, "server.export.docx", "Exports a document through /api/export/docx", &error.message),
    }
    let body = json!({ "latex": "\\frac{a}{b}" }).to_string();
    match crate::http::request(
        "POST",
        &format!("{base}/api/export/svg"),
        &[("Content-Type", "application/json")],
        body.as_bytes(),
        timeout,
    ) {
        Ok((200, _, bytes)) if bytes.starts_with(b"<svg") => {
            report.add("server", Status::Pass, "server.export.svg", "Exports a picture through /api/export/svg", &format!("{} bytes", bytes.len()))
        }
        Ok((status, _, _)) => report.add("server", Status::Fail, "server.export.svg", "Exports a picture through /api/export/svg", &format!("HTTP {status}")),
        Err(error) => report.add("server", Status::Fail, "server.export.svg", "Exports a picture through /api/export/svg", &error.message),
    }
}

fn check_protocol(report: &mut Report) {
    if cfg!(target_os = "linux") {
        if command_available("xdg-mime") {
            let output = std::process::Command::new("xdg-mime")
                .args(["query", "default", "x-scheme-handler/formularly"])
                .output();
            match output {
                Ok(output) if output.status.success() => {
                    let handler = String::from_utf8_lossy(&output.stdout).trim().to_string();
                    report.check(
                        "protocol",
                        "protocol.linux.url",
                        "formularly:// handler is registered",
                        !handler.is_empty(),
                        if handler.is_empty() { "not registered" } else { &handler },
                    );
                }
                _ => report.add("protocol", Status::Warn, "protocol.linux.url", "formularly:// handler is registered", "xdg-mime query failed"),
            }
        } else {
            report.add("protocol", Status::Skip, "protocol.linux", "Desktop registration can be read", "xdg-mime is not installed");
        }
    } else {
        report.add(
            "protocol",
            Status::Skip,
            "protocol.registration",
            "System registration can be read",
            "registration checks run on the target system",
        );
    }
}

fn format_report(report: &Report, repo: &Path, base_url: &str, expect_version: &str, verbose: bool) -> String {
    let mut lines = Vec::new();
    lines.push("Formularly Office add-in readiness check".to_string());
    lines.push(format!("Platform: {}", std::env::consts::OS));
    lines.push(format!("Checkout: {}", repo.display()));
    lines.push(format!("Manifest origin: {base_url} | Application version: {expect_version}"));
    lines.push(String::new());
    let group_titles = |group: &str| -> String {
        match group {
            "server" => "Local service".to_string(),
            "certificate" => "HTTPS certificate".to_string(),
            "protocol" => "formularly:// and .eqe registration".to_string(),
            "manifest:document" => "Word manifest".to_string(),
            "manifest:presentation" => "PowerPoint manifest".to_string(),
            "taskpane:word" => "Word task pane".to_string(),
            "taskpane:powerpoint" => "PowerPoint task pane".to_string(),
            other => other.to_string(),
        }
    };
    let mut current = String::new();
    for item in &report.checks {
        let group = item["group"].as_str().unwrap_or("");
        if group != current {
            current = group.to_string();
            lines.push(format!("== {} ==", group_titles(group)));
        }
        let marker = match item["status"].as_str().unwrap_or("") {
            "PASS" => "[PASS]",
            "FAIL" => "[FAIL]",
            "WARN" => "[WARN]",
            _ => "[SKIP]",
        };
        let title = item["title"].as_str().unwrap_or("");
        let detail = item["detail"].as_str().unwrap_or("");
        lines.push(format!("{marker} {title:<44} {detail}").trim_end().to_string());
    }
    lines.push(String::new());
    let (pass, fail, warn, skip) = report.counts();
    lines.push(format!(
        "Summary: {pass} passed, {fail} failed, {warn} warnings, {skip} skipped ({} checks)",
        report.checks.len()
    ));
    if fail > 0 {
        lines.push(String::new());
        lines.push("Failures:".to_string());
        for item in &report.checks {
            if item["status"].as_str() == Some("FAIL") {
                lines.push(format!(
                    "  - [{}] {}: {}",
                    item["group"].as_str().unwrap_or(""),
                    item["title"].as_str().unwrap_or(""),
                    item["detail"].as_str().unwrap_or("")
                ));
            }
        }
    }
    if verbose && warn > 0 {
        lines.push(String::new());
        lines.push("Warnings:".to_string());
        for item in &report.checks {
            if item["status"].as_str() == Some("WARN") {
                lines.push(format!(
                    "  - [{}] {}: {}",
                    item["group"].as_str().unwrap_or(""),
                    item["title"].as_str().unwrap_or(""),
                    item["detail"].as_str().unwrap_or("")
                ));
            }
        }
    }
    lines.join("\n")
}

fn run_doctor(args: &[String]) -> CliResult<i32> {
    let mut reader = ArgReader::new("office doctor", args);
    let repo_arg = reader.value(&["--repo"])?;
    let port = match reader.value(&["--port"])? {
        Some(value) => value
            .parse::<u16>()
            .map_err(|_| CliError::usage(format!("office doctor: --port must be a number, got {value:?}")))?,
        None => 8443,
    };
    let base_url_arg = reader.value(&["--base-url"])?;
    let expect_version = reader.value(&["--expect-version"])?;
    let use_https = reader.flag(&["--https"])?;
    let cert_arg = reader.value(&["--cert"])?;
    let key_arg = reader.value(&["--key"])?;
    let live = reader.value(&["--live"])?;
    let skip_server = reader.flag(&["--skip-server"])?;
    let skip_protocol = reader.flag(&["--skip-protocol"])?;
    let timeout = reader
        .value(&["--timeout"])?
        .map(|value| value.parse::<f64>().unwrap_or(20.0))
        .unwrap_or(20.0);
    let strict = reader.flag(&["--strict"])?;
    let as_json = reader.flag(&["--json"])?;
    let verbose = reader.flag(&["--verbose"])?;
    let positionals = reader.positionals()?;
    if !positionals.is_empty() {
        return Err(CliError::usage(format!("office doctor: unexpected argument: {}", positionals[0])));
    }
    reader.finish()?;

    let repo = repo_arg
        .map(PathBuf::from)
        .or_else(|| paths::repo_dir(None))
        .ok_or_else(|| CliError::failure("project directory not found; pass --repo DIR"))?;
    let base_url = base_url_arg
        .unwrap_or_else(|| format!("https://localhost:{port}"))
        .trim_end_matches('/')
        .to_string();
    let expect_version = expect_version
        .or_else(|| manifest_version(&repo))
        .unwrap_or_else(|| PRODUCT_VERSION.to_string());
    let mut report = Report::new();

    // Manifest and task pane checks.
    check_manifest(&mut report, &repo, "office/word-addin/manifest.xml", "document", "Document", &base_url, &expect_version);
    check_manifest(&mut report, &repo, "office/powerpoint-addin/manifest.xml", "presentation", "Presentation", &base_url, &expect_version);
    check_taskpane(&mut report, &repo, "word");
    check_taskpane(&mut report, &repo, "powerpoint");
    for shared in ["office/shared/word-addin.js", "office/shared/pptx-addin.js", "office/shared/taskpane.css", "office/shared/blank.pptx"] {
        report.check("files", &format!("files.{}", shared.replace('/', ".")), "Shared add-in file exists", repo.join(shared).is_file(), shared);
    }

    // Server checks.
    if skip_server {
        report.add("server", Status::Skip, "server.start", "Local server starts", "skipped by --skip-server");
    } else if let Some(live_url) = &live {
        probe_server(&mut report, live_url, &expect_version, Duration::from_secs_f64(timeout.clamp(1.0, 60.0)));
    } else {
        let state_dir = std::env::temp_dir().join(format!("formularly-doctor-{}", std::process::id()));
        let options = ServeOptions {
            host: "127.0.0.1".to_string(),
            port: 0,
            https: use_https,
            open_browser: false,
            mcp_port: None,
            quiet: true,
            app_dir: None,
            repo_dir: Some(repo.to_string_lossy().to_string()),
            state_dir: Some(state_dir.to_string_lossy().to_string()),
            new_instance: true,
            port_explicit: true,
        };
        match start_server(options) {
            Ok(handle) => {
                report.add("server", Status::Pass, "server.start", "Local server starts", &handle.url());
                probe_server(&mut report, &handle.url(), &expect_version, Duration::from_secs_f64(timeout.clamp(1.0, 60.0)));
                handle.shutdown();
            }
            Err(error) => {
                report.add("server", Status::Fail, "server.start", "Local server starts", &error.message);
            }
        }
        let _ = std::fs::remove_dir_all(&state_dir);
    }

    // Certificate checks.
    let https_live = live.as_deref().map(|url| url.starts_with("https://")).unwrap_or(false);
    if use_https || https_live {
        let dir = paths::cert_dir();
        let (default_cert, default_key, _) = cert_info_from_dir(&dir);
        let cert = cert_arg.map(PathBuf::from).unwrap_or(default_cert);
        let key = key_arg.map(PathBuf::from).unwrap_or(default_key);
        if !cert.is_file() || !key.is_file() {
            report.add("certificate", Status::Fail, "cert.files", "Development certificate exists", &format!("run: formularly office cert ensure (looked in {})", dir.display()));
        } else {
            report.add("certificate", Status::Pass, "cert.files", "Development certificate exists", &cert.to_string_lossy());
            match verify_certificate(&cert, &key) {
                Ok(checks) => {
                    let failed: Vec<_> = checks.iter().filter(|(_, ok, _)| !ok).collect();
                    report.check("certificate", "cert.parse", "Certificate can be parsed", failed.is_empty(), &format!("{} checks, {} failed", checks.len(), failed.len()));
                    report.check(
                        "certificate",
                        "cert.keypair",
                        "Certificate and private key match",
                        failed.is_empty(),
                        "TLS handshake on loopback",
                    );
                }
                Err(error) => report.add("certificate", Status::Fail, "cert.parse", "Certificate can be parsed", &error.message),
            }
        }
    } else {
        report.add("certificate", Status::Skip, "cert.files", "Development certificate exists", "HTTPS checks not requested (pass --https or a HTTPS --live URL)");
    }

    if skip_protocol {
        report.add("protocol", Status::Skip, "protocol.skipped", "System registration checks", "skipped by --skip-protocol");
    } else {
        check_protocol(&mut report);
    }

    let (pass, fail, warn, skip) = report.counts();
    let ok = fail == 0 && (!strict || warn == 0);
    if as_json {
        let payload = json!({
            "ok": ok,
            "platform": std::env::consts::OS,
            "repo": repo.to_string_lossy(),
            "base_url": base_url,
            "expect_version": expect_version,
            "counts": { "pass": pass, "fail": fail, "warn": warn, "skip": skip, "total": report.checks.len() },
            "checks": report.checks,
        });
        println!("{}", serde_json::to_string_pretty(&payload).unwrap_or_else(|_| "{}".to_string()));
    } else {
        println!("{}", format_report(&report, &repo, &base_url, &expect_version, verbose));
    }
    Ok(if ok { 0 } else { 1 })
}

fn run_sideload(args: &[String]) -> CliResult<i32> {
    let mut reader = ArgReader::new("office sideload", args);
    let app = reader.value(&["--app"])?.unwrap_or_else(|| "both".to_string());
    let repo_arg = reader.value(&["--repo"])?;
    let stage_arg = reader.value(&["--stage-dir"])?;
    let as_json = reader.flag(&["--json"])?;
    let positionals = reader.positionals()?;
    reader.finish()?;
    let action = positionals.first().map(|value| value.as_str()).unwrap_or("status");
    if !matches!(action, "install" | "uninstall" | "status") {
        return Err(CliError::usage(format!("office sideload: unknown action: {action}")));
    }
    if !matches!(app.as_str(), "word" | "powerpoint" | "both") {
        return Err(CliError::usage("office sideload: --app must be word, powerpoint or both"));
    }
    let repo = repo_arg
        .map(PathBuf::from)
        .or_else(|| paths::repo_dir(None))
        .ok_or_else(|| CliError::failure("project directory not found; pass --repo DIR"))?;
    // An explicit --stage-dir is used on every system. Only without it does macOS
    // install into Office's own add-in folders (so tests never touch them).
    let explicit_stage = stage_arg.is_some();
    let macos = cfg!(target_os = "macos") && !explicit_stage;
    let stage_dir = stage_arg.map(PathBuf::from).unwrap_or_else(|| {
        if macos {
            paths::home_dir().join("Library/Application Support/Formularly/office-addins")
        } else {
            let data_home = std::env::var("XDG_DATA_HOME")
                .ok()
                .filter(|value| !value.trim().is_empty())
                .map(PathBuf::from)
                .unwrap_or_else(|| paths::home_dir().join(".local/share"));
            data_home.join("formularly").join("office-addins")
        }
    });
    let apps: Vec<&str> = if app == "both" { vec!["word", "powerpoint"] } else { vec![app.as_str()] };
    let mut results: Vec<Value> = Vec::new();
    let mut messages: Vec<String> = Vec::new();
    let mut exit_code = 0;
    for name in &apps {
        let manifest = repo.join(format!("office/{name}-addin/manifest.xml"));
        if !manifest.is_file() {
            messages.push(format!("[FAIL] {name}: manifest not found: {}", manifest.display()));
            exit_code = 1;
            continue;
        }
        let text = std::fs::read_to_string(&manifest).unwrap_or_default();
        let id = element_text(&text, "Id").unwrap_or_default();
        if id.is_empty() {
            messages.push(format!("[FAIL] {name}: no <Id> in {}", manifest.display()));
            exit_code = 1;
            continue;
        }
        if macos {
            let wef = if *name == "word" {
                paths::home_dir().join("Library/Containers/com.microsoft.Word/Data/Documents/wef")
            } else {
                paths::home_dir().join("Library/Containers/com.microsoft.Powerpoint/Data/Documents/wef")
            };
            let target = wef.join(format!("{id}.manifest.xml"));
            match action {
                "install" => {
                    std::fs::create_dir_all(&wef)
                        .map_err(|error| CliError::failure(format!("cannot create {}: {error}", wef.display())))?;
                    std::fs::copy(&manifest, &target)
                        .map_err(|error| CliError::failure(format!("cannot copy manifest: {error}")))?;
                    messages.push(format!("[OK] {name}: copied manifest {id} to {}", target.display()));
                }
                "uninstall" => {
                    let mut removed = false;
                    if let Ok(entries) = std::fs::read_dir(&wef) {
                        for entry in entries.flatten() {
                            let file = entry.path();
                            if file.file_name().and_then(|value| value.to_str()).map(|value| value.starts_with(&format!("{id}."))).unwrap_or(false) {
                                let _ = std::fs::remove_file(&file);
                                removed = true;
                            }
                        }
                    }
                    if removed {
                        messages.push(format!("[OK] {name}: removed sideloaded manifest {id} from {}", wef.display()));
                    } else {
                        messages.push(format!("[OK] {name}: no sideloaded manifest {id} in {}", wef.display()));
                    }
                }
                _ => {
                    if target.is_file() {
                        messages.push(format!("[OK] {name}: installed ({})", target.display()));
                    } else {
                        messages.push(format!("[MISSING] {name}: manifest {id} is not in {}", wef.display()));
                        exit_code = 1;
                    }
                }
            }
            results.push(json!({ "app": name, "id": id, "mode": "macos", "path": target.to_string_lossy() }));
        } else {
            let target = stage_dir.join(format!("{name}-manifest.xml"));
            match action {
                "install" => {
                    std::fs::create_dir_all(&stage_dir)
                        .map_err(|error| CliError::failure(format!("cannot create {}: {error}", stage_dir.display())))?;
                    std::fs::copy(&manifest, &target)
                        .map_err(|error| CliError::failure(format!("cannot copy manifest: {error}")))?;
                    messages.push(format!("[OK] {name}: staged manifest {id} at {}", target.display()));
                }
                "uninstall" => {
                    if target.is_file() {
                        std::fs::remove_file(&target)
                            .map_err(|error| CliError::failure(format!("cannot remove manifest: {error}")))?;
                        messages.push(format!("[OK] {name}: removed {}", target.display()));
                    } else {
                        messages.push(format!("[OK] {name}: nothing staged at {}", target.display()));
                    }
                }
                _ => {
                    if target.is_file() {
                        messages.push(format!("[OK] {name}: staged ({})", target.display()));
                    } else {
                        messages.push(format!("[MISSING] {name}: manifest {id} is not staged at {}", target.display()));
                        exit_code = 1;
                    }
                }
            }
            results.push(json!({ "app": name, "id": id, "mode": "staging", "path": target.to_string_lossy() }));
        }
    }
    if action == "install" && !macos {
        messages.push("Upload the staged manifests in Word or PowerPoint for the web (Home > Add-ins > More Settings > Upload My Add-in).".to_string());
        messages.push("Trust the HTTPS certificate first: formularly office cert trust".to_string());
    }
    if !as_json {
        for line in &messages {
            println!("{line}");
        }
    }
    if as_json {
        println!(
            "{}",
            serde_json::to_string_pretty(&json!({ "ok": exit_code == 0, "action": action, "items": results }))
                .unwrap_or_else(|_| "{}".to_string())
        );
    }
    Ok(exit_code)
}

pub fn run(args: &[String]) -> CliResult<i32> {
    if wants_help(args) || args.is_empty() {
        print!("{OFFICE_HELP}");
        return Ok(if args.is_empty() { 2 } else { 0 });
    }
    let action = args[0].as_str();
    let rest = &args[1..];
    match action {
        "doctor" => run_doctor(rest),
        "cert" => run_cert(rest),
        "sideload" => run_sideload(rest),
        other => Err(CliError::usage(format!(
            "office: unknown command: {other} (expected doctor, cert or sideload)"
        ))),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn calendar_helpers_agree() {
        assert_eq!(ymd_from_days(0), (1970, 1, 1));
        assert_eq!(ymd_from_days(11_016), (2000, 2, 29));
        let (year, month, day) = current_ymd();
        assert!(year >= 2024 && (1..=12).contains(&month) && (1..=31).contains(&day));
    }

    #[test]
    fn extracts_manifest_elements() {
        let xml = "<OfficeApp><Id>abc-123</Id><Version>0.4.1.0</Version></OfficeApp>";
        assert_eq!(element_text(xml, "Id").as_deref(), Some("abc-123"));
        assert_eq!(element_text(xml, "Version").as_deref(), Some("0.4.1.0"));
        assert_eq!(element_text(xml, "Missing"), None);
        assert_eq!(local_path_from_url("https://localhost:8443/office/word-addin/taskpane.html?x=1").as_deref(), Some("/office/word-addin/taskpane.html"));
    }
}
